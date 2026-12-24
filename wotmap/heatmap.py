"""Budowanie heatmap z replayów.

Dla każdej mapy (na dysku: osobno dla każdej bitwy, patrz battles.py) liczymy tablicę:
  data[kind, team, class, phase, row, col]
  kind:  0 = obecność [s], 1 = stoi w miejscu [s], 2 = obecność ważona przeżyciem [s],
         3 = obrażenia zadane z tej komórki [HP], 4 = zniszczenia w tej komórce [szt.]
  team:  0 = drużyna 1 (spawn 1), 1 = drużyna 2
  row 0 = północ (góra minimapy)
oraz counts[team, class] = ile pojazdów danej klasy jest w danych (wiarygodność),
  arrive[team, class, przedział 10 s, row, col] = ilu pojazdów pierwszy raz dotarło do komórki
      w danym czasie od startu (tylko drużyna nagrywającego: sojuszników widać zawsze, wrogów nie),
  arrive_n[team, class] = ilu pojazdów dotyczą te czasy,
  hit_dist[team, class, przedział 25 m] = dystanse, z których dana klasa trafiała.

Uwaga: wrogów widać w replayu tylko, gdy byli wykryci, więc dane o wrogach
pokazują "gdzie zwykle się ich wykrywa". Dla celów arty to właściwie to samo.
"""

from __future__ import annotations

import json
import math
import os
import time
from bisect import bisect_left
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from .classes import CLASSES
from .config import Config
from .oscompat import lock, replace, unlock
from .replay import Hit, Replay, ReplayError, read_battle, read_header

FORMAT = 5          # zmiana układu danych = pełna przebudowa (wot.sh robi to sam)
# Tryby, z których budujemy heatmapy. Spotkaniowa, szturm i Natarcie używają tych samych
# map z innymi bazami i spawnami, więc zepsułyby pozycje i czasy dotarcia.
STANDARD_MODES = ("ctf", "ctf30x30")
MODE_NAMES = {"domination": "bitwa spotkaniowa", "assault": "szturm", "assault2": "szturm (wariant 2)",
              "epic": "linia frontu", "comp7": "Natarcie 7 na 7", "maps_training": "trening map"}
PHASES = ("early", "mid", "late")
KINDS = ("occ", "stat", "good", "dmg", "death")
OCC, STAT, GOOD, DMG, DEATH = range(len(KINDS))
MAX_GAP = 2.0       # maks. sekundy przypisane jednej próbce (wróg znika z widoku)
START_MOVE = 5.0    # ruch (m), który uznajemy za koniec odliczania
HIT_POS_S = 3       # pozycja strzelca/ofiary: najbliższa próbka w tym oknie [s]
PARALLEL_MIN = 12   # od tylu replayów czytamy je równolegle
ARRIVE_BIN = 10     # [s] przedział czasów dotarcia
ARRIVE_MAX = 300    # [s] dalej nie liczymy (po 5 min to już nie jest "dojazd")
ARRIVE_GAP = 10     # [s] dziurę w próbkach do tylu sekund wypełniamy linią prostą
DIST_BIN = 25       # [m] przedział dystansu trafień
DIST_BINS = 40      # do 1000 m


class MapGrid:
    def __init__(self, name: str, bounds: list[float], grid: int):
        self.name = name
        self.bounds = [float(b) for b in bounds]
        self.grid = grid
        self.data = np.zeros((len(KINDS), 2, len(CLASSES), len(PHASES), grid, grid), np.float32)
        self.battles = np.zeros(2, np.int32)  # ile replayów nagrano z każdego spawnu
        self.counts = np.zeros((2, len(CLASSES)), np.int32)  # ile pojazdów każdej klasy w danych
        self.arrive = np.zeros((2, len(CLASSES), ARRIVE_MAX // ARRIVE_BIN, grid, grid), np.uint32)
        self.arrive_n = np.zeros((2, len(CLASSES)), np.int32)
        self.hit_dist = np.zeros((2, len(CLASSES), DIST_BINS), np.int32)
        # wypełnia BattleStore.total(), gdy bitwy mają różne wagi
        self.raw_totals = None     # [kind, team, class, phase]: sumy bez wag
        self.arrive_cells = None   # [team, class, row, col]: ile pojazdów dotarło, bez wag
        self.counts_eff = None     # [team, class]: efektywna liczba pojazdów po zważeniu
        self.tier_info: dict | None = None

    def cell(self, x: float, z: float) -> tuple[int, int] | None:
        min_x, min_z, max_x, max_z = self.bounds
        col = int((x - min_x) / (max_x - min_x) * self.grid)
        row = int((max_z - z) / (max_z - min_z) * self.grid)
        if 0 <= col < self.grid and 0 <= row < self.grid:
            return row, col
        return None

    @classmethod
    def load(cls, name: str, path: Path) -> "MapGrid":
        """Suma wszystkich bitew z pliku, bez wag."""
        from .battles import BattleStore
        return BattleStore.load(name, path).total()


def format_ok(cfg: Config) -> bool:
    """Czy heatmapy na dysku mają aktualny układ (inaczej trzeba pełnej przebudowy)."""
    marker = cfg.heatmaps_dir / ".format"
    return marker.exists() and marker.read_text(encoding="utf-8").strip() == str(FORMAT)


def replay_sources(cfg: Config) -> list[Path]:
    """Katalogi z replayami do pełnej przebudowy: Twoje archiwum, importy, replays_dirs."""
    return [cfg.archive_dir, cfg.import_dir, *cfg.replays_dirs]


def all_replays(cfg: Config, sources: list[Path] | None = None) -> list[Path]:
    files: set[Path] = set()
    for src in replay_sources(cfg) if sources is None else sources:
        src = src.expanduser()
        if src.is_file():
            files.add(src)
        elif src.is_dir():
            files |= {f for f in src.rglob("*.wotreplay") if f.name != "temp.wotreplay"}
    return sorted(files)


@contextmanager
def build_lock(cfg: Config):
    """Serwer (auto-update) i `import`/`build` z terminala nie mogą pisać naraz."""
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    with (cfg.data_dir / ".build.lock").open("w") as f:
        lock(f)
        try:
            yield
        finally:
            unlock(f)


def other_mode(replay: Replay) -> str | None:
    """Nazwa trybu, którego nie bierzemy do heatmap; None = tryb standardowy (albo nieznany)."""
    mode = replay.header.get("gameplayID")
    if not mode or mode in STANDARD_MODES:
        return None
    return MODE_NAMES.get(mode, str(mode))


def battle_meta(path: Path, replay: Replay, specs: dict, cfg: Config) -> dict:
    """Opis bitwy zapisywany obok jej danych (do ważenia i przyszłych filtrów)."""
    tiers = [t for v in replay.vehicles.values()
             if (t := (specs.get(v.get("vehicleType")) or {}).get("level"))]
    won = None
    try:
        winner = replay.blocks[1][0]["common"]["winnerTeam"]   # 0 = remis
        won = winner == replay.player_team
    except (IndexError, KeyError, TypeError):
        pass  # wyjście przed końcem bitwy: brak wyników
    h = replay.header
    return {"file": path.stem, "source": "import" if path.parent == cfg.import_dir else "own",
            "mode": h.get("gameplayID"), "battle_type": h.get("battleType"),
            "version": h.get("clientVersionFromExe"), "date": h.get("dateTime"), "won": won,
            "tier_min": min(tiers, default=None), "tier_max": max(tiers, default=None)}


def _phase(t: float, cfg: Config) -> int:
    return 0 if t < cfg.phase_early else 1 if t < cfg.phase_mid else 2


def _fallback_bounds(tracks) -> list[float]:
    m = max((max(abs(x), abs(z)) for tr in tracks.values() for x, z in tr.values()), default=500)
    half = math.ceil(m / 100) * 100
    return [-half, -half, half, half]


def collect(replay: Replay, cfg: Config) -> tuple[dict, list[Hit]]:
    """(vehicle_id -> {sekunda: (x, z)}, lista trafień)"""
    battle = read_battle(replay, cfg.position_packet, cfg.position_offset, cfg.damage_method)
    tracks: dict[int, dict[int, tuple[float, float]]] = defaultdict(dict)
    for clock, vid, x, z in battle.positions:
        tracks[vid][int(clock)] = (x, z)
    return dict(tracks), battle.hits


def collect_tracks(replay: Replay, cfg: Config) -> dict[int, dict[int, tuple[float, float]]]:
    return collect(replay, cfg)[0]


def _position_at(track: dict, clock: float):
    """Pozycja pojazdu najbliższa chwili `clock` (±HIT_POS_S), albo None."""
    s = int(clock)
    for d in range(HIT_POS_S + 1):
        for t in ((s - d, s + d) if d else (s,)):
            if t in track:
                return track[t]
    return None


def battle_start(tracks) -> float:
    """Pierwsza sekunda, w której jakiś pojazd ruszył się ze spawnu."""
    best = math.inf
    for tr in tracks.values():
        secs = sorted(tr)
        if not secs:
            continue
        x0, z0 = tr[secs[0]]
        for s in secs:
            x, z = tr[s]
            if math.hypot(x - x0, z - z0) > START_MOVE:
                best = min(best, s)
                break
    return 0.0 if best is math.inf else float(best)


def _add_arrival(grid: MapGrid, team: int, cls: int, secs: list[int], pts: list, t0: float) -> None:
    """Pierwsza chwila, w której pojazd był w każdej komórce (z wypełnianiem krótkich dziur)."""
    first: dict[tuple[int, int], float] = {}
    min_x, min_z, max_x, max_z = grid.bounds
    step = 0.5 * min(max_x - min_x, max_z - min_z) / grid.grid  # pół komórki
    prev = None
    for s, (x, z) in zip(secs, pts):
        t = s - t0
        if t < 0:
            prev = (t, x, z)
            continue
        if t > ARRIVE_MAX:
            break
        if prev is not None and prev[0] >= 0 and t - prev[0] <= ARRIVE_GAP:
            pt, px, pz = prev
            n = max(1, int(math.hypot(x - px, z - pz) / step))
            for i in range(1, n):
                f = i / n
                cell = grid.cell(px + (x - px) * f, pz + (z - pz) * f)
                if cell and cell not in first:
                    first[cell] = pt + (t - pt) * f
        cell = grid.cell(x, z)
        if cell and cell not in first:
            first[cell] = t
        prev = (t, x, z)
    if not first:
        return
    grid.arrive_n[team, cls] += 1
    nb = grid.arrive.shape[2]
    for (r, c), t in first.items():
        grid.arrive[team, cls, min(int(t // ARRIVE_BIN), nb - 1), r, c] += 1


def add_replay(grid: MapGrid, replay: Replay, tracks, classes: dict[str, int], cfg: Config,
               hits: list[Hit] = (), part_of=None) -> dict:
    """`part_of(vehicle_id)` zwraca MapGrid, do którego trafiają dane pojazdu (podział na poziomy);
    bez niego wszystko idzie do `grid`."""
    part_of = part_of or (lambda vid: grid)
    stats = {"vehicles": 0, "unknown_class": 0, "samples": 0, "hits": 0, "kills": 0}
    if not tracks:
        return stats
    t0 = battle_start(tracks)
    last = max(max(tr) for tr in tracks.values() if tr)
    alive = replay.alive_at_end()
    vehicles = replay.vehicles
    killed = {h.victim for h in hits if h.new_health <= 0}

    def team_cls(vid):
        info = vehicles.get(vid) or {}
        cls = classes.get(info.get("vehicleType", ""))
        team = info.get("team", 0) - 1
        return (team, cls) if cls is not None and team in (0, 1) else (None, None)

    recorder_team = (replay.player_team or 0) - 1
    for vid, tr in tracks.items():
        team, cls = team_cls(vid)
        if cls is None:
            stats["unknown_class"] += 1
            continue
        stats["vehicles"] += 1
        part = part_of(vid)
        part.counts[team, cls] += 1
        secs = sorted(tr)
        pts = [tr[s] for s in secs]
        if team == recorder_team:
            _add_arrival(part, team, cls, secs, pts, t0)
        survived = alive.get(vid) if alive else None
        if survived is None:
            survived = secs[-1] >= last - 10
        if vid in killed:
            survived = False
        w_good = 1.0 if survived else cfg.dead_weight

        for i, s in enumerate(secs):
            if s < t0:
                continue
            cell = grid.cell(*pts[i])
            if cell is None:
                continue
            dt = min(s - secs[i - 1], MAX_GAP) if i else 1.0
            k = bisect_left(secs, s - cfg.stationary_window)
            x, z = pts[i]
            stationary = (
                s - secs[k] >= cfg.stationary_window * 0.6
                and all(math.hypot(px - x, pz - z) < cfg.stationary_radius for px, pz in pts[k:i])
            )
            ph = _phase(s - t0, cfg)
            r, c = cell
            part.data[0, team, cls, ph, r, c] += dt
            if stationary:
                part.data[1, team, cls, ph, r, c] += dt
            part.data[2, team, cls, ph, r, c] += dt * w_good
            stats["samples"] += 1

    # trafienia: obrażenia liczą się w miejscu strzelca, zniszczenie w miejscu ofiary
    for h in hits:
        if h.clock < t0:
            continue
        ph = _phase(h.clock - t0, cfg)
        team, cls = team_cls(h.attacker)
        pos = _position_at(tracks.get(h.attacker, {}), h.clock) if cls is not None else None
        cell = grid.cell(*pos) if pos else None
        if cell:
            part = part_of(h.attacker)
            part.data[DMG, team, cls, ph, cell[0], cell[1]] += h.damage
            stats["hits"] += 1
            vpos = _position_at(tracks.get(h.victim, {}), h.clock)
            if vpos:
                b = int(math.hypot(pos[0] - vpos[0], pos[1] - vpos[1]) // DIST_BIN)
                part.hit_dist[team, cls, min(b, DIST_BINS - 1)] += 1
        if h.new_health <= 0:
            team, cls = team_cls(h.victim)
            pos = _position_at(tracks.get(h.victim, {}), h.clock) if cls is not None else None
            cell = grid.cell(*pos) if pos else None
            if cell:
                part_of(h.victim).data[DEATH, team, cls, ph, cell[0], cell[1]] += 1
                stats["kills"] += 1

    team = replay.player_team
    if team in (1, 2):
        grid.battles[team - 1] += 1
    return stats


def _parse(path: Path, cfg: Config):
    """Czyta jeden replay (też w osobnym procesie). Zwraca (replay, tracks, hits) albo błąd."""
    try:
        replay = read_header(path)
        if not replay.map_name:
            raise ReplayError("brak nazwy mapy")
        tracks, hits = collect(replay, cfg)
        return replay, tracks, hits
    except ReplayError as exc:
        return str(exc)
    except Exception as exc:  # uszkodzony plik nie może przerwać przebudowy
        return f"{type(exc).__name__}: {exc}"


def _parsed(files: list[Path], cfg: Config):
    if len(files) < PARALLEL_MIN:
        for f in files:
            yield f, _parse(f, cfg)
        return
    workers = max(1, min(8, (os.cpu_count() or 2) - 1))
    with ProcessPoolExecutor(workers) as pool:
        yield from zip(files, pool.map(_parse, files, [cfg] * len(files), chunksize=4))


def build(replay_files: list[Path], cfg: Config, append: bool = False, log=print, source: str = "") -> dict:
    """Domyślnie liczy od zera. append=True dokłada do istniejących heatmap
    (nie podawaj wtedy tych samych replayów drugi raz). Zwraca podsumowanie."""
    if not cfg.classes_file.exists():
        raise FileNotFoundError("brak data/vehicle_classes.json – najpierw uruchom `extract`")
    with build_lock(cfg):
        return _build(replay_files, cfg, append, log, source)


def _build(replay_files, cfg, append, log, source) -> dict:
    from .battles import BattleStore

    classes = json.loads(cfg.classes_file.read_text(encoding="utf-8"))
    specs = json.loads(cfg.specs_file.read_text(encoding="utf-8")) if cfg.specs_file.exists() else {}
    names = json.loads(cfg.names_file.read_text(encoding="utf-8")) if cfg.names_file.exists() else {}
    seen_file = cfg.data_dir / "vehicle_seen.json"
    # jak często dany pojazd trafia się w bitwach (do macierzy starć: typowi przeciwnicy)
    seen: dict[str, int] = json.loads(seen_file.read_text(encoding="utf-8")) if append and seen_file.exists() else {}
    grids: dict[str, BattleStore] = {}
    modes: Counter = Counter()
    used = skipped = no_pos = hits = 0
    maps_used: list[str] = []
    started = time.time()

    for n, (path, res) in enumerate(_parsed(list(replay_files), cfg), 1):
        if n % 200 == 0:
            log(f"  {n}/{len(replay_files)}…")
        if isinstance(res, str):
            skipped += 1
            log(f"  pomijam {path.name}: {res}")
            continue
        replay, tracks, battle_hits = res
        mode = other_mode(replay)
        if mode:
            modes[mode] += 1
            continue
        if not tracks:
            no_pos += 1
            continue
        name = replay.map_name
        names.setdefault(name, replay.map_display_name)
        if name not in grids:
            hm = cfg.heatmaps_dir / f"{name}.npz"
            meta = cfg.maps_dir / name / "meta.json"
            if append and hm.exists():
                grids[name] = BattleStore.load(name, hm)
            else:
                if meta.exists():
                    bounds = json.loads(meta.read_text(encoding="utf-8"))["bounds"]
                else:
                    bounds = _fallback_bounds(tracks)
                    log(f"  UWAGA: brak meta dla {name}, granice zgadnięte: {bounds}")
                grids[name] = BattleStore(name, bounds, cfg.grid)
        store = grids[name]
        battle, by_tier = store.empty(), {}

        def part_of(vid):
            tier = (specs.get((replay.vehicles.get(vid) or {}).get("vehicleType")) or {}).get("level")
            if not tier:
                return battle
            if tier not in by_tier:
                by_tier[tier] = store.empty()
            return by_tier[tier]

        st = add_replay(battle, replay, tracks, classes, cfg, battle_hits, part_of)
        store.add(battle, battle_meta(path, replay, specs, cfg), by_tier)
        for info in replay.vehicles.values():
            vt = info.get("vehicleType")
            if vt:
                seen[vt] = seen.get(vt, 0) + 1
        hits += st["hits"]
        used += 1
        maps_used.append(names.get(name, name))

    cfg.heatmaps_dir.mkdir(parents=True, exist_ok=True)
    for name, grid in grids.items():
        grid.save(cfg.heatmaps_dir / f"{name}.npz")
    if not append:
        # pełna przebudowa: usuń heatmapy map, których nie ma już w danych
        for old in cfg.heatmaps_dir.glob("*.npz"):
            if old.stem not in grids:
                old.unlink()
        (cfg.heatmaps_dir / ".format").write_text(str(FORMAT), encoding="utf-8")
    cfg.names_file.parent.mkdir(parents=True, exist_ok=True)
    cfg.names_file.write_text(json.dumps(names, indent=1, ensure_ascii=False), encoding="utf-8")
    seen_file.write_text(json.dumps(seen, sort_keys=True), encoding="utf-8")

    summary = {"time": time.time(), "battles": used, "maps": sorted(set(maps_used)),
               "source": source, "full": not append}
    if used or not append:
        # serwer patrzy na ten plik: po zmianie przeładowuje heatmapy i pokazuje komunikat
        tmp = cfg.build_stamp.with_suffix(".tmp")
        tmp.write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
        replace(tmp, cfg.build_stamp)

    log(f"Użyte replaye: {used}, błędne: {skipped}, bez pozycji: {no_pos}, mapy: {len(grids)}, "
        f"trafienia z pozycją strzelca: {hits} ({time.time() - started:.1f} s)")
    if modes:
        log("Pominięte, bo to nie tryb standardowy: " + ", ".join(f"{m} ({n})" for m, n in modes.most_common()))
    if no_pos and not used:
        log("Żaden replay nie dał pozycji: format pakietów pewnie się zmienił.\n"
            "Uruchom `python -m wotmap inspect <replay>` i ustaw position_packet/position_offset w config.toml.")
    return summary
