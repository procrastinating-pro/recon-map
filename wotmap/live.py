"""Wykrywanie trwającej bitwy z dwóch plików, które gra sama zapisuje:

1. game.log (katalog gry): przy ładowaniu bitwy pojawia się linia
   "[SPACE] Loading space: spaces/<mapa>", a po wyjściu "leave space spaces/<mapa>".
   Daje mapę od razu, na ekranie ładowania.
2. replays/temp.wotreplay: pierwszy blok JSON zawiera mapę, Twoją drużynę i czołg.
   Używamy go do uzupełnienia drużyny/klasy, gdy tylko gra go zapisze
   (wymaga włączonego nagrywania replayów).

Nie czytamy pamięci gry i nie modyfikujemy klienta.
"""

from __future__ import annotations

import json
import math
import re
import threading
import time
from pathlib import Path

from .oscompat import open_shared
from .replay import POSITION_OFFSET, POSITION_PACKET, LiveTail, ReplayError, read_header

TEMP_NAME = "temp.wotreplay"
LOG_NAME = "game.log"
LOG_INITIAL_READ = 4 * 1024 * 1024   # przy starcie czytamy koniec logu (bitwa mogła już trwać)
LOG_STALE_S = 20 * 60                 # log bez zmian tak długo = gra raczej nie działa

SPACE_RE = re.compile(r"\[SPACE\] Loading space: spaces/([A-Za-z0-9_\-]+)")
LEAVE_RE = re.compile(r"Statistics: leave space spaces/([A-Za-z0-9_\-]+)")
TS_RE = re.compile(r"^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)")
VID_RE = re.compile(r"Avatar\.set_playerVehicleID (\d+)")
TIPS_RE = re.compile(r"Tips context for battle: .*compactDescr = (\d+)")
HANGAR_RE = re.compile(r"^(h\d+_|hangar)", re.IGNORECASE)


def is_hangar(space: str) -> bool:
    return bool(HANGAR_RE.match(space))


class LiveWatcher(threading.Thread):
    def __init__(self, game_dir: Path | None, classes: dict[str, int],
                 names: dict[str, str] | None = None, vehicle_ids: dict[int, str] | None = None,
                 maps_dir: Path | None = None, interval: float = 1.0, on_battle_end=None,
                 position_packet: int = POSITION_PACKET, position_offset: int = POSITION_OFFSET):
        super().__init__(daemon=True)
        self.game_dir = Path(game_dir) if game_dir else None
        self.classes = classes
        self.names = names or {}
        self.vehicle_ids = vehicle_ids or {}
        self.maps_dir = Path(maps_dir) if maps_dir else None
        self.on_battle_end = on_battle_end
        self.interval = interval
        self._lock = threading.Lock()
        self._state: dict = {"status": "off" if game_dir is None else "idle"}
        # stan z game.log
        self._log_pos: int | None = None
        self._log_map: str | None = None
        self._log_started: float | None = None
        self._log_vehicle: str | None = None
        self._log_vid: int | None = None
        self._spawn_team: dict[tuple, int | None] = {}
        # trwające nagranie: skład, spawn, (opcjonalnie) Twoja pozycja
        self._tail = LiveTail(self.game_dir / "replays" / TEMP_NAME, set(self.vehicle_ids) or None,
                              position_packet, position_offset) \
            if self.game_dir else None
        self.track_until = 0.0   # do kiedy klient prosi o Twoją bieżącą pozycję (opcja w panelu)
        # stan z temp.wotreplay
        self._replay_key: tuple | None = None
        self._replay_started: float | None = None

    def update_vehicles(self, classes: dict[str, int], vehicle_ids: dict[int, str]) -> None:
        """Nowe dane z gry (extract przy działającym serwerze)."""
        self.classes = classes
        self.vehicle_ids = vehicle_ids
        self._spawn_team = {}  # bazy w meta.json też mogły się zmienić
        if self._tail is not None:
            self._tail.known_types = set(vehicle_ids) or None

    @property
    def state(self) -> dict:
        with self._lock:
            return dict(self._state)

    def _set(self, **kw) -> None:
        with self._lock:
            self._state = kw

    # ---------- game.log ----------

    @property
    def log_path(self) -> Path:
        return self.game_dir / LOG_NAME

    def _scan_log(self) -> bool:
        """Czyta nowe linie game.log. Zwraca False, jeśli logu nie ma albo jest nieaktualny."""
        try:
            st = self.log_path.stat()
        except FileNotFoundError:
            return False
        size = st.st_size
        if self._log_pos is None:
            start = max(0, size - LOG_INITIAL_READ)
        elif size < self._log_pos:  # nowy log po restarcie gry
            start = 0
            self._log_map = None
        else:
            start = self._log_pos
        if size > start:
            with open_shared(self.log_path) as f:
                f.seek(start)
                chunk = f.read(size - start)
            end = chunk.rfind(b"\n")
            if end >= 0:
                self._log_pos = start + end + 1
                for line in chunk[: end + 1].decode("utf-8", "replace").splitlines():
                    self._log_line(line)
            elif self._log_pos is None:
                self._log_pos = start
        elif self._log_pos is None:
            self._log_pos = size
        return time.time() - st.st_mtime < LOG_STALE_S

    def _log_line(self, line: str) -> None:
        m = SPACE_RE.search(line)
        if m:
            space = m.group(1)
            if is_hangar(space):
                self._log_map = None
                self._log_vehicle = None
                self._log_vid = None
            else:
                self._log_map = space
                self._log_started = _line_time(line)
            return
        m = VID_RE.search(line)
        if m:
            self._log_vid = int(m.group(1))
            return
        # podpowiedzi na ekranie ładowania zawierają compactDescr Twojego czołgu
        m = TIPS_RE.search(line)
        if m:
            self._log_vehicle = self.vehicle_ids.get(int(m.group(1)))
            return
        m = LEAVE_RE.search(line)
        if m and m.group(1) == self._log_map:
            self._log_map = None

    # ---------- temp.wotreplay ----------

    def _read_replay(self):
        path = self.game_dir / "replays" / TEMP_NAME
        try:
            if path.stat().st_size == 0:  # gra tworzy pusty plik zaraz po bitwie
                return None
            r = read_header(path)
        except (FileNotFoundError, ReplayError, OSError):
            return None
        key = (r.header.get("dateTime"), r.map_name, r.header.get("playerVehicle"))
        if key != self._replay_key:
            self._replay_key = key
            self._replay_started = time.time()
        return r

    # ---------- drużyna z pozycji startowej ----------

    def _bases(self, map_name: str) -> dict[str, list]:
        if self.maps_dir is None:
            return {}
        try:
            return json.loads((self.maps_dir / map_name / "meta.json").read_text(encoding="utf-8")).get("bases", {})
        except (OSError, ValueError):
            return {}

    def _team_from_spawn(self, map_name: str) -> int | None:
        """Drużyna = ta, której baza jest wyraźnie bliżej Twojej pozycji startowej."""
        if self._log_vid is None:
            return None
        key = (map_name, self._log_vid)
        if key in self._spawn_team:
            return self._spawn_team[key]
        bases = self._bases(map_name)
        if not bases.get("1") or not bases.get("2"):
            self._spawn_team[key] = None  # tryb bez baz (np. szturm), nie zgadujemy
            return None
        pos = self._tail.start if self._tail is not None else None
        if pos is None:
            return None  # spróbujemy za sekundę
        dist = {int(t): min(math.hypot(pos[0] - bx, pos[1] - bz) for bx, bz in pts)
                for t, pts in bases.items() if t in ("1", "2") and pts}
        near, far = sorted(dist, key=dist.get)
        team = near if dist[near] * 1.2 < dist[far] else None
        self._spawn_team[key] = team
        return team

    # ---------- łączenie ----------

    def poll_once(self) -> None:
        log_ok = self._scan_log()
        r = self._read_replay()

        if log_ok:
            battle_map = self._log_map
            started = self._log_started
            if battle_map and r is not None and r.map_name != battle_map:
                r = None  # stary replay z poprzedniej bitwy
        else:
            # bez logu: tylko temp.wotreplay
            battle_map = r.map_name if r is not None else None
            started = self._replay_started

        tail_ok = False
        if battle_map and self._tail is not None and log_ok:
            try:
                tail_ok = self._tail.poll(self._log_vid, track=time.time() < self.track_until)
            except OSError:
                tail_ok = False

        if not battle_map:
            if self._state.get("status") == "battle":
                last = {k: v for k, v in self._state.items() if k != "status"}
                self._set(status="idle", last=last)
                if self.on_battle_end:
                    self.on_battle_end()
            elif self._state.get("status") != "idle":
                self._set(status="idle")
            return

        vtype = r.player_vehicle_type if r is not None else None
        team = r.player_team if r is not None else None
        source = "replay" if r is not None else "log"
        if log_ok:
            vtype = vtype or self._log_vehicle
            if team is None:
                team = self._team_from_spawn(battle_map)
                if team is not None:
                    source = "log+spawn"
        state = dict(
            status="battle",
            map=battle_map,
            map_display=(r.map_display_name if r is not None else None) or self.names.get(battle_map, battle_map),
            team=team,
            vehicle=vtype,
            vehicle_class=self.classes.get(vtype or ""),
            started=started or time.time(),
            source=source,
        )
        if tail_ok:
            t = self._tail
            if t.start is not None:
                state["spawn"] = [round(t.start[0], 1), round(t.start[1], 1)]
            if t.pos is not None:
                state["position"] = [round(t.pos[0], 1), round(t.pos[1], 1)]
                state["battle_time"] = round(t.pos[2], 1)
            if t.roster:
                state["roster"] = self._roster(t.roster, team)
        if state != self._state:
            self._set(**state)

    def _roster(self, entries, team: int | None) -> dict:
        """Skład obu drużyn (jak na ekranie ładowania). Bez znanej drużyny: tylko podział 1/2."""
        rows = []
        for e in entries:
            tag = self.vehicle_ids.get(e.vehicle_type)
            rows.append({"name": e.name, "vehicle": tag, "class": self.classes.get(tag or ""), "team": e.team})
        if team is None:
            return {"team": None, "allies": [], "enemies": [],
                    "teams": {str(t): [r for r in rows if r["team"] == t] for t in (1, 2)}}
        return {"team": team, "allies": [r for r in rows if r["team"] == team],
                "enemies": [r for r in rows if r["team"] != team]}

    def run(self) -> None:
        if self.game_dir is None:
            return
        while True:
            try:
                self.poll_once()
            except Exception as exc:  # wątek nie może umrzeć po cichu
                self._set(status="error", error=str(exc))
            time.sleep(self.interval)


def _line_time(line: str) -> float:
    m = TS_RE.match(line)
    if m:
        try:
            return time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
        except ValueError:
            pass
    return time.time()
