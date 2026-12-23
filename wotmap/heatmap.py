"""Budowanie heatmap z replayów.

Dla każdej mapy trzymamy tablicę:
  data[kind, team, class, phase, row, col]  (sekundy spędzone w komórce)
  kind:  0 = obecność, 1 = stoi w miejscu, 2 = obecność ważona przeżyciem
  team:  0 = drużyna 1 (spawn 1), 1 = drużyna 2
  row 0 = północ (góra minimapy)

Uwaga: wrogów widać w replayu tylko, gdy byli wykryci, więc dane o wrogach
pokazują "gdzie zwykle się ich wykrywa". Dla celów arty to właściwie to samo.
"""

from __future__ import annotations

import json
import math
import os
from bisect import bisect_left
from collections import defaultdict
from pathlib import Path

import numpy as np

from .classes import CLASSES
from .config import Config
from .replay import Replay, ReplayError, iter_positions, read_header

PHASES = ("early", "mid", "late")
KINDS = ("occ", "stat", "good")
MAX_GAP = 2.0       # maks. sekundy przypisane jednej próbce (wróg znika z widoku)
START_MOVE = 5.0    # ruch (m), który uznajemy za koniec odliczania


class MapGrid:
    def __init__(self, name: str, bounds: list[float], grid: int):
        self.name = name
        self.bounds = [float(b) for b in bounds]
        self.grid = grid
        self.data = np.zeros((len(KINDS), 2, len(CLASSES), len(PHASES), grid, grid), np.float32)
        self.battles = np.zeros(2, np.int32)  # ile replayów nagrano z każdego spawnu

    def cell(self, x: float, z: float) -> tuple[int, int] | None:
        min_x, min_z, max_x, max_z = self.bounds
        col = int((x - min_x) / (max_x - min_x) * self.grid)
        row = int((max_z - z) / (max_z - min_z) * self.grid)
        if 0 <= col < self.grid and 0 <= row < self.grid:
            return row, col
        return None

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        with tmp.open("wb") as f:  # zapis atomowy: serwer może właśnie czytać ten plik
            np.savez_compressed(f, data=self.data, bounds=np.array(self.bounds), battles=self.battles)
        os.replace(tmp, path)

    @classmethod
    def load(cls, name: str, path: Path) -> "MapGrid":
        with np.load(path) as f:
            g = cls(name, f["bounds"].tolist(), f["data"].shape[-1])
            g.data = f["data"]
            g.battles = f["battles"]
        return g


def _phase(t: float, cfg: Config) -> int:
    return 0 if t < cfg.phase_early else 1 if t < cfg.phase_mid else 2


def _fallback_bounds(tracks) -> list[float]:
    m = max((max(abs(x), abs(z)) for tr in tracks.values() for x, z in tr.values()), default=500)
    half = math.ceil(m / 100) * 100
    return [-half, -half, half, half]


def collect_tracks(replay: Replay, cfg: Config) -> dict[int, dict[int, tuple[float, float]]]:
    """vehicle_id -> {sekunda: (x, z)}"""
    tracks: dict[int, dict[int, tuple[float, float]]] = defaultdict(dict)
    known = replay.vehicles
    for clock, vid, x, _y, z in iter_positions(replay, cfg.position_packet, cfg.position_offset):
        if vid in known:
            tracks[vid][int(clock)] = (x, z)
    return tracks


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


def add_replay(grid: MapGrid, replay: Replay, tracks, classes: dict[str, int], cfg: Config) -> dict:
    stats = {"vehicles": 0, "unknown_class": 0, "samples": 0}
    if not tracks:
        return stats
    t0 = battle_start(tracks)
    last = max(max(tr) for tr in tracks.values() if tr)
    alive = replay.alive_at_end()
    vehicles = replay.vehicles

    for vid, tr in tracks.items():
        info = vehicles[vid]
        cls = classes.get(info.get("vehicleType", ""))
        team = info.get("team", 0) - 1
        if cls is None or team not in (0, 1):
            stats["unknown_class"] += 1
            continue
        stats["vehicles"] += 1
        secs = sorted(tr)
        pts = [tr[s] for s in secs]
        survived = alive.get(vid) if alive else None
        if survived is None:
            survived = secs[-1] >= last - 10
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
            grid.data[0, team, cls, ph, r, c] += dt
            if stationary:
                grid.data[1, team, cls, ph, r, c] += dt
            grid.data[2, team, cls, ph, r, c] += dt * w_good
            stats["samples"] += 1

    team = replay.player_team
    if team in (1, 2):
        grid.battles[team - 1] += 1
    return stats


def build(replay_files: list[Path], cfg: Config, append: bool = False, log=print) -> None:
    """Domyślnie liczy od zera. append=True dokłada do istniejących heatmap
    (nie podawaj wtedy tych samych replayów drugi raz)."""
    if not cfg.classes_file.exists():
        raise FileNotFoundError("brak data/vehicle_classes.json – najpierw uruchom `extract`")
    classes = json.loads(cfg.classes_file.read_text())
    names = json.loads(cfg.names_file.read_text()) if cfg.names_file.exists() else {}
    grids: dict[str, MapGrid] = {}
    used = skipped = no_pos = 0

    for path in replay_files:
        try:
            replay = read_header(path)
            if not replay.map_name:
                raise ReplayError("brak nazwy mapy")
            tracks = collect_tracks(replay, cfg)
        except ReplayError as exc:
            skipped += 1
            log(f"  pomijam {path.name}: {exc}")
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
                grids[name] = MapGrid.load(name, hm)
            else:
                if meta.exists():
                    bounds = json.loads(meta.read_text())["bounds"]
                else:
                    bounds = _fallback_bounds(tracks)
                    log(f"  UWAGA: brak meta dla {name}, granice zgadnięte: {bounds}")
                grids[name] = MapGrid(name, bounds, cfg.grid)
        add_replay(grids[name], replay, tracks, classes, cfg)
        used += 1

    for name, grid in grids.items():
        grid.save(cfg.heatmaps_dir / f"{name}.npz")
    cfg.names_file.parent.mkdir(parents=True, exist_ok=True)
    cfg.names_file.write_text(json.dumps(names, indent=1, ensure_ascii=False))

    log(f"Użyte replaye: {used}, błędne: {skipped}, bez pozycji: {no_pos}, mapy: {len(grids)}")
    if no_pos and not used:
        log("Żaden replay nie dał pozycji: format pakietów pewnie się zmienił.\n"
            "Uruchom `python -m wotmap inspect <replay>` i ustaw position_packet/position_offset w config.toml.")
