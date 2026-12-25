"""Lokalny serwer HTTP (tylko biblioteka standardowa). Otwórz http://127.0.0.1:8765
w przeglądarce na drugim monitorze albo na telefonie w tej samej sieci."""

from __future__ import annotations

import json

import numpy as np
import re
import time
from functools import lru_cache
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .classes import CLASSES, LABELS, SHORT, SPG
from .battles import BattleStore
from .command import PHASE, allies_groups, command_plan, front, hull_down_spots, scouting
from .compose import compose, tactical
from .terrain import Terrain, arty_reach, viewshed
from .config import Config
from .heatmap import PHASES, MapGrid
from .autoupdate import AutoUpdater
from .live import LiveWatcher

# na stałe, bo mimetypes na Windowsie czyta rejestr, a tam .js/.css bywają zepsute
CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8", ".png": "image/png"}
WEB_DIR = Path(__file__).parent / "web"
SAFE_NAME = re.compile(r"^[A-Za-z0-9_\-]+$")
TAG_OK = re.compile(r"^[a-z]+:[A-Za-z0-9_\-]+$")
MAX_COORD = 2000.0   # [m] mapy mają najwyżej ok. 1,5 km


class App:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.names = json.loads(cfg.names_file.read_text(encoding="utf-8")) if cfg.names_file.exists() else {}
        ids = self._load_vehicles()
        self.updater = AutoUpdater(cfg, on_update=self._data_changed, on_extract=self._extract_changed,
                                   log=lambda m: print(time.strftime("%H:%M:%S"), m, flush=True))
        self.watcher = LiveWatcher(cfg.game_dir, self.classes, self.names, ids,
                                   cfg.maps_dir, on_battle_end=self.updater.notify_battle_end,
                                   position_packet=cfg.position_packet, position_offset=cfg.position_offset)

    def _load_vehicles(self) -> dict[int, str]:
        """Wczytuje klasy i parametry pojazdów; zwraca identyfikatory (dla LiveWatcher)."""
        def read(path: Path) -> dict:
            return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        classes, specs, ids = (read(p) for p in (self.cfg.classes_file, self.cfg.specs_file,
                                                 self.cfg.vehicle_ids_file))
        self.classes, self.specs = classes, specs
        return {int(k): v for k, v in ids.items()}

    def _extract_changed(self) -> None:
        """Po `extract` (np. import po patchu gry): nowe pojazdy i teren bez restartu serwera."""
        ids = self._load_vehicles()
        self.watcher.update_vehicles(self.classes, ids)
        App.terrain.cache_clear()
        App.scouting.cache_clear()
        App.command.cache_clear()

    def _data_changed(self) -> None:
        """Po auto-update: nowe nazwy map i świeże heatmapy bez restartu serwera."""
        if self.cfg.names_file.exists():
            self.names.update(json.loads(self.cfg.names_file.read_text(encoding="utf-8")))
        App.store.cache_clear()
        App.grid.cache_clear()
        App.map_view.cache_clear()
        App.scouting.cache_clear()
        App.command.cache_clear()

    last_client = 0.0  # kiedy strona ostatnio pytała o stan (wot.sh nie otwiera wtedy drugiej karty)

    def state(self) -> dict:
        s = self.watcher.state
        s["data_version"] = self.updater.version
        s["last_update"] = self.updater.last
        return s

    def maps(self) -> list[dict]:
        names = {p.stem for p in self.cfg.heatmaps_dir.glob("*.npz")}
        names |= {p.name for p in self.cfg.maps_dir.glob("*") if p.is_dir()}
        out = []
        for name in sorted(names):
            out.append({
                "name": name,
                "display": self.names.get(name, name),
                "has_heatmap": (self.cfg.heatmaps_dir / f"{name}.npz").exists(),
            })
        return sorted(out, key=lambda m: (not m["has_heatmap"], m["display"]))

    def meta(self, name: str) -> dict:
        path = self.cfg.maps_dir / name / "meta.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    @lru_cache(maxsize=16)
    def store(self, name: str) -> BattleStore | None:
        path = self.cfg.heatmaps_dir / f"{name}.npz"
        return BattleStore.load(name, path) if path.exists() else None

    @lru_cache(maxsize=16)
    def grid(self, name: str, tier: int = 0, me: int | None = None, team: int | None = None) -> MapGrid | None:
        """Heatmapa mapy; `tier` = wagi bitew i czołgów Twojej klasy według poziomu Twojego czołgu
        (0 = wszystkie równo, wtedy `me` i `team` nie mają znaczenia)."""
        store = self.store(name)
        return store.for_tier(tier, me, team) if store else None

    @lru_cache(maxsize=16)
    def terrain(self, name: str) -> Terrain | None:
        return Terrain.load(self.cfg.maps_dir / name / "terrain.npz")

    def arty_ballistics(self, tier: int | None, tags: tuple[str, ...] = ()) -> tuple[float, float]:
        """Wroga arta: mediana prędkości i grawitacji pocisku. `tags` = arty z bieżącej bitwy
        (skład z ekranu ładowania); bez nich typowa SPG z poziomów tier±1."""
        spg = [v for v in self.specs.values() if v.get("class") == 4 and v.get("shell_speed") and v.get("gravity")]
        real = [self.specs[t] for t in tags if t in self.specs and self.specs[t].get("shell_speed")]
        if real:
            spg = real
        elif tier:
            near = [v for v in spg if abs(v.get("level", 0) - tier) <= 1]
            spg = near or spg
        if not spg:
            return 450.0, 150.0
        speeds = sorted(v["shell_speed"] for v in spg)
        gravs = sorted(v["gravity"] for v in spg)
        return speeds[len(speeds) // 2], gravs[len(gravs) // 2]

    def seen(self) -> dict:
        path = self.cfg.data_dir / "vehicle_seen.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def los(self, name: str, x: float, z: float, radius: float) -> dict:
        t = self.terrain(name)
        bounds = self.meta(name).get("bounds")
        if t is None or not bounds:
            return {"n": 0, "vis": ""}
        vis = viewshed(t, bounds, x, z, radius)
        return {"n": vis.shape[0], "vis": "".join("1" if v else "0" for v in vis.ravel())}

    def reach(self, name: str, x: float, z: float, speed: float, gravity: float, elevation: float) -> dict:
        t = self.terrain(name)
        bounds = self.meta(name).get("bounds")
        if t is None or not bounds:
            return {"n": 0, "cells": ""}
        g = arty_reach(t, bounds, x, z, speed, gravity, elevation)
        return {"n": g.shape[0], "cells": "".join(map(str, g.ravel().tolist()))}

    def own_gun(self, vehicle: str, tier: int) -> tuple[float, float, float] | None:
        """Balistyka Twojej arty: wybrany pojazd albo mediana SPG Twojego poziomu."""
        v = self.specs.get(vehicle)
        if v and v.get("class") == 4 and v.get("shell_speed") and v.get("gravity"):
            return v["shell_speed"], v["gravity"], v.get("elevation") or 45.0
        speed, grav = self.arty_ballistics(tier or None)
        return speed, grav, 45.0

    def _count_battles(self, name: str, grid: MapGrid, me: int, team: int, phase: str, tac: dict) -> None:
        """Dopisuje do P1–P3 (znaki i plan), z ilu bitew wynika dana pozycja."""
        picks = [s for s in tac["symbols"] if s["side"] == "friend" and s["cls"] == me]
        phases = list(range(len(PHASES))) if phase == "all" else [PHASES.index(phase)]
        found = self.store(name).battles_at(team, me, phases, [grid.cell(*s["xy"]) for s in picks])
        for sym, n in zip(picks, found or []):
            n = max(n, 1)   # pozycja z samych krótkich przejazdów też wzięła się z jakiejś bitwy
            sym["battles"] = n
            for row in tac.get("plan", []):
                if row["label"] == sym["label"]:
                    row["battles"] = n

    @lru_cache(maxsize=48)
    def map_view(self, name: str, me: int, team: int, phase: str, tier: int = 0,
                 vehicle: str = "", enemy_spg: str | None = None, tier_weight: bool = True) -> dict:
        """`enemy_spg`: None = skład nieznany, "" = w bitwie nie ma wrogiej arty, inaczej tagi po przecinku."""
        meta = self.meta(name)
        grid = self.grid(name, tier, me, team) if tier_weight and tier else self.grid(name)
        view = {
            "name": name,
            "display": self.names.get(name, name),
            "bounds": (grid.bounds if grid else None) or meta.get("bounds"),
            "bases": meta.get("bases", {}),
            "spawns": meta.get("spawns", {}),
            "minimap": f"/minimap/{name}.png" if meta.get("has_minimap") else None,
            "battles": [0, 0],
            "layers": [],
        }
        view["has_terrain"] = bool(meta.get("has_terrain"))
        if grid is not None:
            view.update(compose(grid, me, team, phase, self.cfg.damage_share))
            pos = next((l for l in view["layers"] if l["id"] == "positions"), None)
            tgt = next((l for l in view["layers"] if l["id"] == "targets"), None)
            if enemy_spg == "":
                arty = None
            else:
                arty = self.arty_ballistics(tier or None, tuple(enemy_spg.split(",")) if enemy_spg else ())
            tac = tactical(grid, me, team, phase, self.terrain(name), arty,
                           np.array(pos["grid"]) if pos else None,
                           np.array(tgt["grid"]) if tgt else None,
                           self.own_gun(vehicle, tier) if me == 4 else None)
            view["layers"] += tac.pop("terrain_layers", [])
            self._count_battles(name, grid, me, team, phase, tac)
            view["tactical"] = tac
        return view

    def _layer(self, view: dict, layer_id: str) -> np.ndarray | None:
        layer = next((l for l in view["layers"] if l["id"] == layer_id), None)
        return np.array(layer["grid"]) if layer else None

    @lru_cache(maxsize=16)
    def scouting(self, name: str, team: int, tier: int, tier_weight: bool) -> tuple:
        """(co widać z miejsc, w których drużyna bywa, ocena hull-down, podział na połowy) dla widoku dowódcy. Najdroższa część,
        a nie zależy od miejsca arty, więc ma osobną pamięć podręczną."""
        view = self.map_view(name, SPG, team, PHASE, tier, tier_weight=tier_weight)
        grid = self.grid(name, tier, SPG, team) if tier_weight and tier else self.grid(name)
        terrain, targets = self.terrain(name), self._layer(view, "targets")
        if grid is None or targets is None:
            return None, None, None
        line = front(grid, team, view["bases"])
        if terrain is None:
            return None, None, line
        return (scouting(grid, team, terrain, targets, line.half if line else None),
                hull_down_spots(grid, team, terrain), line)

    @lru_cache(maxsize=48)
    def command(self, name: str, team: int, tier: int = 0, vehicle: str = "",
                enemy_spg: str | None = None, tier_weight: bool = True, allies: tuple[str, ...] = (),
                origin: tuple[float, float] | None = None) -> dict:
        """Widok dowódcy: miejsca dla sojuszników (`allies` = tagi z ekranu ładowania, () = typowe rodzaje)
        na pierwsze starcie, widziane z arty stojącej w `origin`."""
        view = self.map_view(name, SPG, team, PHASE, tier, vehicle, enemy_spg, tier_weight)
        grid = self.grid(name, tier, SPG, team) if tier_weight and tier else self.grid(name)
        targets = self._layer(view, "targets")
        if grid is None or targets is None:
            return {"rows": [], "missing": []}
        terrain, reach = self.terrain(name), None
        if terrain is not None and origin is not None:
            reach = arty_reach(terrain, grid.bounds, *origin, *self.own_gun(vehicle, tier), n=grid.grid)
        groups = allies_groups(list(allies), self.specs)
        rows = command_plan(grid, team, terrain, targets, groups, self.specs,
                            *self.scouting(name, team, tier, tier_weight), reach,
                            self._layer(view, "cover"), view["bases"], self.cfg.damage_share)
        for row in rows:
            cell = row.pop("cell")
            if row["kind"] == "fire":
                found = self.store(name).battles_at(team, row["cls"], [PHASES.index(PHASE)], [cell])
                row["battles"] = max(1, found[0]) if found else None
        placed = {(row["cls"], row["role"]) for row in rows}
        return {"rows": rows, "missing": [g for g in groups if (g["cls"], g["role"]) not in placed]}


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # cisza w konsoli
            pass

        def _json(self, obj, status=HTTPStatus.OK):
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _file(self, path: Path):
            if not path.is_file():
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            body = path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", CONTENT_TYPES.get(path.suffix, "application/octet-stream"))
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            url = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query, keep_blank_values=True).items()}
            p = url.path

            if p == "/api/state":
                if q.get("client") == "1":
                    app.last_client = time.time()
                if q.get("pos") == "1":  # opcja "moja pozycja na żywo": tylko gdy klient o nią prosi
                    app.watcher.track_until = time.time() + 10
                return self._json(app.state())
            if p == "/api/clients":
                return self._json({"seconds_since_poll": round(time.time() - app.last_client, 1)
                                   if app.last_client else None})
            if p == "/api/meta":
                return self._json({
                    "classes": [{"id": i, "short": SHORT[i], "label": LABELS[i]} for i in range(len(CLASSES))],
                    "phases": list(PHASES) + ["all"],
                    "phase_bounds": [app.cfg.phase_early, app.cfg.phase_mid],
                    "maps": app.maps(),
                })
            if p == "/api/seen":
                return self._json(app.seen())
            if p == "/api/los":
                name = q.get("name", "")
                try:
                    x, z, r = float(q.get("x", "")), float(q.get("z", "")), float(q.get("r", "445"))
                except ValueError:
                    return self._json({"error": "zły parametr"}, HTTPStatus.BAD_REQUEST)
                if not SAFE_NAME.match(name) or not (0 < r <= 1500):
                    return self._json({"error": "zły parametr"}, HTTPStatus.BAD_REQUEST)
                return self._json(app.los(name, x, z, r))
            if p == "/api/reach":
                # arta: gdzie pocisk z danej pozycji doleci (tor lotu nad terenem)
                name = q.get("name", "")
                try:
                    x, z = float(q.get("x", "")), float(q.get("z", ""))
                    v, g, el = float(q.get("v", "")), float(q.get("g", "")), float(q.get("elev", "45"))
                except ValueError:
                    return self._json({"error": "zły parametr"}, HTTPStatus.BAD_REQUEST)
                if not SAFE_NAME.match(name) or not (50 <= v <= 3000 and 1 <= g <= 500 and 1 <= el <= 90):
                    return self._json({"error": "zły parametr"}, HTTPStatus.BAD_REQUEST)
                return self._json(app.reach(name, x, z, v, g, el))
            if p == "/api/vehicles":
                # parametry z plików gry: zasięg widzenia, zasięg działa, prędkość pocisku
                return self._json(app.specs)
            if p == "/api/map":
                name = q.get("name", "")
                try:
                    me, team = int(q.get("cls", "1")), int(q.get("team", "1"))
                except ValueError:
                    return self._json({"error": "zły parametr"}, HTTPStatus.BAD_REQUEST)
                phase = q.get("phase", "all")
                if (not SAFE_NAME.match(name) or me not in range(len(CLASSES))
                        or team not in (1, 2) or phase not in (*PHASES, "all")):
                    return self._json({"error": "zły parametr"}, HTTPStatus.BAD_REQUEST)
                try:
                    tier = int(q.get("tier", "0"))
                except ValueError:
                    tier = 0
                vehicle = q.get("veh", "")
                espg = q.get("espg")
                if vehicle and not TAG_OK.match(vehicle):
                    vehicle = ""
                if espg is not None:
                    tags = sorted({t for t in espg.split(",") if TAG_OK.match(t)})
                    espg = ",".join(tags[:15])
                return self._json(app.map_view(name, me, team, phase, max(0, min(11, tier)), vehicle, espg,
                                               q.get("tw") != "0"))
            if p == "/api/command":
                # widok dowódcy: gdzie warto widzieć sojuszników danego typu, gdy arta stoi w (x, z)
                name = q.get("name", "")
                try:
                    team, tier = int(q.get("team", "1")), int(q.get("tier", "0"))
                    origin = (float(q["x"]), float(q["z"])) if "x" in q and "z" in q else None
                except ValueError:
                    return self._json({"error": "zły parametr"}, HTTPStatus.BAD_REQUEST)
                if (not SAFE_NAME.match(name) or team not in (1, 2)
                        or (origin and not all(abs(v) <= MAX_COORD for v in origin))):
                    return self._json({"error": "zły parametr"}, HTTPStatus.BAD_REQUEST)
                tags = lambda key: sorted(t for t in q.get(key, "").split(",") if TAG_OK.match(t))[:15]
                return self._json(app.command(
                    name, team, max(0, min(11, tier)), next(iter(tags("veh")), ""),
                    ",".join(sorted(set(tags("espg")))) if "espg" in q else None, q.get("tw") != "0",
                    tuple(tags("allies")), origin))
            m = re.match(r"^/minimap/([A-Za-z0-9_\-]+)\.png$", p)
            if m:
                return self._file(app.cfg.maps_dir / m.group(1) / "minimap.png")
            if p == "/":
                return self._file(WEB_DIR / "index.html")
            if re.match(r"^/[a-z]+\.(js|css)$", p):
                return self._file(WEB_DIR / p.lstrip("/"))
            return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    return Handler


def serve(cfg: Config, host: str = "127.0.0.1", on_ready=None) -> None:
    app = App(cfg)
    httpd = ThreadingHTTPServer((host, cfg.port), make_handler(app))
    app.watcher.start()
    app.updater.start()  # auto-update po bitwie (gdy jest game_dir) + przeładowanie po imporcie
    live = (f"{cfg.game_dir}/game.log + replays/temp.wotreplay" if cfg.game_dir
            else "wyłączone (ustaw game_dir w config.toml)")
    print(f"Serwer: http://{host}:{cfg.port}\nWykrywanie bitwy: {live}", flush=True)
    if cfg.live_replays_dir:
        print("Auto-update heatmap po każdej bitwie: włączony", flush=True)
    if on_ready:
        on_ready()  # gniazdo już nasłuchuje
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
