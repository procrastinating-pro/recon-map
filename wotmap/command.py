"""Widok dowódcy dla arty: gdzie warto widzieć sojuszników danego typu.

- MT, HT, TD: miejsca wybierają replaye (warstwa "dobre pozycje" danej klasy), a teren tylko je opisuje.
  Rola z plików gry (snajper, szturm…) przesuwa wybór w stronę otwartych albo osłoniętych miejsc.
- LT: rozpoznanie, nie obrażenia. Gąsienicowy dostaje stanowisko z widokiem na typowe pozycje wroga,
  kołowy trasę, z której po drodze widać ich jak najwięcej.
- Wszędzie liczy się wsparcie: czy pocisk arty z jej miejsca doleci do celów przy danej pozycji.

Chodzi o pierwsze starcie: liczą się pierwsze 2 minuty (faza "early") i tylko własna połowa, czyli
pola, do których drużyna ma bliżej niż wróg.

Wejściem są zakończone bitwy, teren, skład drużyny z ekranu ładowania i miejsce arty gracza.
Pozycji sojuszników z trwającej bitwy tu nie ma i nie wolno ich dodawać (zasady gry).
Krzaków nie ma w danych: wiadomo, skąd widać, ale nie, gdzie LT się schowa.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass

import numpy as np

from . import terrain as tr
from .classes import HT, LT, MT, SPG, TD
from .compose import NON_SPG, _blur, _cell_xy, _near_min, _normalize, arrival_seconds, compose
from .heatmap import OCC, PHASES, MapGrid

# > 0: rola woli otwarte linie strzału, < 0: zabudowę i skarpy po bokach. Tylko tam, gdzie widać to
# w replayach (dystans trafień, osłona po bokach); u HT różnice są słabe, więc i waga mniejsza.
ROLE_PREF = {
    (MT, "sniper"): 0.5, (MT, "assault"): -0.5,
    (TD, "sniper"): 0.5, (TD, "support"): 0.5, (TD, "assault"): -0.5,
    (HT, "support"): 0.25, (HT, "assault"): -0.25, (HT, "break"): -0.25,
}
WHEELED = "wheeled"
# bez trwającej bitwy: typowe rodzaje czołgów
DEFAULT_GROUPS = [(LT, ""), (LT, WHEELED), (MT, ""), (HT, ""), (TD, "sniper"), (TD, "assault")]

VIEW_CAP = 445.0       # [m] dalej gra nie pokazuje wrogów
VIEW_DEFAULT = 390.0
VIEW_BONUS = 1.1       # wyszkolona załoga, jak domyślnie w UI
DANGER_M = 150.0       # [m] bliżej typowych pozycji wroga LT raczej ginie, niż rozpoznaje
SUPPORT_M = (50.0, 400.0)   # [m] cele "przy pozycji", które arta ma wspierać
TARGET_MIN = 0.1       # komórki celów słabsze niż ten ułamek maksimum pomijamy
DRIVEN_MIN = 0.04      # obecność drużyny, od której uznajemy, że się tam jeździ
MAX_VIEWPOINTS = 300
LOS_CHUNK = 1500       # par naraz: tyle mieści się w pamięci podręcznej procesora (większe porcje są wolniejsze)
BIG_GROUP = 3          # od tylu czołgów tego samego typu pokazujemy drugie miejsce
PHASE = "early"        # pierwsze starcie
CLASH_M = 500.0        # [m] dalej od typowych celów to nie jest miejsce na starcie
SPACING = 3            # [komórki] odstęp między miejscami różnych grup


@dataclass
class Scouting:
    """Co widać z miejsc, do których drużyna dojeżdża. Nie zależy od miejsca arty."""
    cells: np.ndarray     # (P, 2) wiersz, kolumna punktu obserwacji
    targets: np.ndarray   # (T, 2) wiersz, kolumna celu
    weight: np.ndarray    # (T,) udział celu, suma 1
    dist: np.ndarray      # (P, T) [m]
    clear: np.ndarray     # (P, T) wolna linia wzroku (do VIEW_CAP)


@dataclass
class Front:
    """Własna połowa: pola bliższe (drogą) spawnowi drużyny niż spawnowi wroga."""
    half: np.ndarray      # (n, n) bool
    cost: dict            # pole -> długość drogi ze spawnu drużyny [komórki]
    prev: dict            # pole -> poprzednie pole na tej drodze


def allies_groups(allies: list[str], specs: dict[str, dict]) -> list[dict]:
    """Sojusznicy (bez arty) według klasy i roli; bez składu bitwy typowe rodzaje."""
    if not allies:
        return [{"cls": c, "role": r, "vehicles": []} for c, r in DEFAULT_GROUPS]
    groups: dict[tuple[int, str], list[str]] = {}
    for tag in allies:
        spec = specs.get(tag) or {}
        cls = spec.get("class")
        if cls not in NON_SPG:
            continue
        role = (WHEELED if spec.get("wheeled") else "") if cls == LT else spec.get("role", "")
        groups.setdefault((cls, role), []).append(tag)
    return [{"cls": c, "role": r, "vehicles": v} for (c, r), v in sorted(groups.items())]


def scouting(grid: MapGrid, team: int, terrain: tr.Terrain, targets: np.ndarray,
             half: np.ndarray | None = None) -> Scouting | None:
    """Linia wzroku z każdego miejsca na własnej połowie, w którym drużyna bywa, do typowych pozycji wroga."""
    if targets.max() <= 0:
        return None
    presence = _normalize(_blur(grid.data[OCC, team - 1, NON_SPG].sum(axis=(0, 1))))
    driven = presence > DRIVEN_MIN
    cells = np.argwhere(driven if half is None else driven & half)
    if len(cells) > MAX_VIEWPOINTS:
        cells = cells[(cells.sum(axis=1) % 2) == 0]   # szachownica: sąsiednie pola widzą prawie to samo
    if len(cells) > MAX_VIEWPOINTS:
        cells = cells[np.linspace(0, len(cells) - 1, MAX_VIEWPOINTS).astype(int)]
    aim = np.argwhere(targets > TARGET_MIN * targets.max())
    if not len(cells) or not len(aim):
        return None
    weight = targets[aim[:, 0], aim[:, 1]].astype(np.float64)
    gx, gz = tr.cell_centers(grid.bounds, grid.grid)
    ox, oz = gx[cells[:, 0], cells[:, 1]], gz[cells[:, 0], cells[:, 1]]
    tx, tz = gx[aim[:, 0], aim[:, 1]], gz[aim[:, 0], aim[:, 1]]
    dist = np.hypot(tx - ox[:, None], tz - oz[:, None])
    clear = np.zeros(dist.shape, bool)
    p, t = np.nonzero(dist <= VIEW_CAP)
    oy, ty = terrain.height(ox, oz) + tr.EYE_H, terrain.height(tx, tz) + tr.TARGET_H
    for i in range(0, len(p), LOS_CHUNK):
        a, b = p[i:i + LOS_CHUNK], t[i:i + LOS_CHUNK]
        for samples in (12, 64):         # zgrubnie odpada większość, dokładnie liczymy tylko resztę
            ok = tr._los_clear(terrain, ox[a], oz[a], oy[a], tx[b], tz[b], ty[b], samples)
            a, b = a[ok], b[ok]
        clear[a, b] = True
    return Scouting(cells, aim, weight / weight.sum(), dist, clear)


def hull_down_spots(grid: MapGrid, team: int, terrain: tr.Terrain) -> np.ndarray:
    """Ocena hull-down 0–1 dla każdej komórki, w stronę typowych pozycji wroga na początku bitwy."""
    enemy = _blur(grid.data[OCC, 2 - team][:, PHASES.index(PHASE)].sum(axis=0))
    return tr.hull_down(terrain, grid.bounds, tr.enemy_directions(grid.bounds, enemy))


def _spawn_cell(grid: MapGrid, team: int, base) -> tuple[int, int] | None:
    """Skąd drużyna rusza: gdzie w pierwszych 10 s jest jej najwięcej (nie średnia, bo spawn bywa
    w dwóch miejscach), a bez czasów dotarcia jej baza."""
    first = grid.arrive[team - 1, :, 0].sum(axis=0)
    if first.sum() > 0:
        r, c = divmod(int(_blur(first).argmax()), first.shape[1])
        return r, c
    return grid.cell(*base) if base else None


def _paths(driven: np.ndarray, start: tuple[int, int]):
    """Najkrótsze drogi (Dijkstra) po polach, którymi w replayach ktoś jechał; tuż obok nich drożej."""
    n = driven.shape[0]
    pad = np.pad(driven, 1)
    near = np.zeros_like(driven)
    for dr in (0, 1, 2):
        for dc in (0, 1, 2):
            near |= pad[dr:dr + n, dc:dc + n]
    open_cells = np.argwhere(near)
    if not len(open_cells):
        return {}, {}
    start = tuple(int(v) for v in open_cells[np.abs(open_cells - np.array(start)).max(axis=1).argmin()])
    cost, prev, heap = {start: 0.0}, {}, [(0.0, start)]
    while heap:
        d, cell = heapq.heappop(heap)
        if d > cost[cell]:
            continue
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                nxt = (cell[0] + dr, cell[1] + dc)
                if nxt == cell or not (0 <= nxt[0] < n and 0 <= nxt[1] < n) or not near[nxt]:
                    continue
                nd = d + math.hypot(dr, dc) * (1.0 if driven[nxt] else 3.0)
                if nd < cost.get(nxt, math.inf):
                    cost[nxt], prev[nxt] = nd, cell
                    heapq.heappush(heap, (nd, nxt))
    return cost, prev


def front(grid: MapGrid, team: int, bases: dict) -> Front | None:
    """Podział mapy na połowy. None = nie wiadomo, skąd ruszają obie drużyny."""
    base = {t: next(iter(bases.get(str(t)) or []), None) for t in (1, 2)}
    timed = all(grid.arrive[t - 1, :, 0].sum() > 0 for t in (1, 2))
    # dla obu drużyn ta sama miara: spawny z replayów albo bazy, bo baza bywa daleko od spawnu
    start = {t: _spawn_cell(grid, t, base[t]) if timed or not base[t] else grid.cell(*base[t]) for t in (1, 2)}
    if not all(start.values()):
        return None
    driven = grid.data[OCC].sum(axis=(0, 1, 2)) > 0
    cost, prev = _paths(driven, start[team])
    enemy, _ = _paths(driven, start[3 - team])
    half = np.zeros(driven.shape, bool)
    for cell, d in cost.items():
        if timed and cell in enemy:
            half[cell] = d <= enemy[cell]
        else:   # bitwy tylko z jednego spawnu (drogi wroga nieznane, więc za długie) albo brak połączenia
            half[cell] = math.dist(cell, start[team]) <= math.dist(cell, start[3 - team])
    return Front(half, cost, prev)


def _corners(path: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Trasa bez punktów pośrednich na prostych odcinkach."""
    out = path[:1]
    for a, b, c in zip(path, path[1:], path[2:]):
        if (b[0] - a[0], b[1] - a[1]) != (c[0] - b[0], c[1] - b[1]):
            out.append(b)
    return out + path[-1:] if len(path) > 1 else out


class _Scout:
    """Ocena miejsc LT dla danego zasięgu widzenia i ognia arty."""

    def __init__(self, sc: Scouting, view: float, reach: np.ndarray | None):
        self.sc = sc
        self.seen = sc.clear & (sc.dist <= view)
        self.hit = np.ones(len(sc.weight), bool) if reach is None else reach[sc.targets[:, 0], sc.targets[:, 1]] == 1
        self.danger = (sc.dist < DANGER_M) @ sc.weight
        # liczy się to, co widać z bezpiecznej odległości i co arta może trafić
        useful = (self.seen & (sc.dist >= DANGER_M))[:, self.hit] @ sc.weight[self.hit]
        self.score = useful - self.danger

    def share(self, seen: np.ndarray) -> dict:
        return {"see": round(100 * float(self.sc.weight[seen].sum())),
                "joint": round(100 * float(self.sc.weight[seen & self.hit].sum()))}

    def best(self, k: int, taken: list[tuple[int, int]], spacing: int = SPACING) -> list[int]:
        out: list[int] = []
        used = list(taken)
        for i in np.argsort(-self.score, kind="stable"):
            if self.score[i] <= 0 or len(out) >= k:
                break
            cell = tuple(int(v) for v in self.sc.cells[i])
            if _free(cell, used, spacing):
                out.append(int(i))
                used.append(cell)
        return out

    def route(self, cost: dict, prev: dict, taken: list[tuple[int, int]]) -> tuple[list[tuple[int, int]], np.ndarray] | None:
        """Droga ze spawnu do punktu zwrotu, z której po drodze widać najwięcej użytecznych celów."""
        cells = self.sc.cells
        best = None
        for end in self.best(15, taken, 4):
            cell = tuple(int(v) for v in cells[end])
            if cell not in cost:
                continue
            path = [cell]
            while path[-1] in prev:
                path.append(prev[path[-1]])
            path.reverse()
            if len(path) < 4:
                continue
            gap = np.abs(np.array(path)[:, None] - cells[None]).max(axis=2)
            on_way = np.unique(np.append(gap.argmin(axis=1)[gap.min(axis=1) <= 1], end))
            seen = self.seen[on_way].any(axis=0)
            score = float(self.sc.weight[seen & self.hit].sum()) - float(self.danger[on_way].max())
            if best is None or score > best[0]:
                best = (score, path, seen)
        return best[1:] if best and best[0] > 0 else None


def _free(cell, taken, spacing: int = SPACING) -> bool:
    return all(max(abs(cell[0] - r), abs(cell[1] - c)) >= spacing for r, c in taken)


def site(terrain: tr.Terrain, x: float, z: float, direction: tuple[float, float]) -> tuple[float, float]:
    """(widok, osłona) 0–1 dla miejsca: jaką część terenu 50–400 m w stronę wroga (±45°) widać i na ilu
    kierunkach po bokach (60–120°) do 40 m stoi coś wyższego o ≥ 3 m (budynek, skarpa)."""
    ux, uz = direction
    x, z = terrain.free_spot(x, z)

    def rays(deg, d):
        a = np.radians(deg)[:, None]
        return (x + (ux * np.cos(a) - uz * np.sin(a)) * d, z + (ux * np.sin(a) + uz * np.cos(a)) * d)

    h0 = float(terrain.height(x, z))
    tx, tz = rays(np.linspace(-45, 45, 13), np.linspace(50, 400, 15)[None])
    rows, cols = terrain.h.shape
    inside = ((tx > terrain.x0) & (tx < terrain.x0 + terrain.step * (cols - 1))
              & (tz > terrain.z0) & (tz < terrain.z0 + terrain.step * (rows - 1)))
    view = 0.0
    if inside.any():
        tx, tz = tx[inside], tz[inside]
        view = float(tr._los_clear(terrain, x, z, h0 + tr.EYE_H, tx, tz, terrain.height(tx, tz) + tr.TARGET_H).mean())
    wx, wz = rays(np.r_[np.linspace(-120, -60, 9), np.linspace(60, 120, 9)], np.linspace(6, 40, 12)[None])
    return view, float((terrain.surface(wx, wz) - h0 >= 3.0).any(axis=1).mean())


def _site_name(view: float, walls: float) -> str:
    return "closed" if walls >= 0.5 and walls > view else "open" if view >= 0.25 else "mixed"


def _direction(xy, enemy_base, enemy_center) -> tuple[float, float]:
    ex, ez = enemy_base or enemy_center
    d = math.hypot(ex - xy[0], ez - xy[1]) or 1.0
    return (ex - xy[0]) / d, (ez - xy[1]) / d


def _around(a: np.ndarray | None, r: int, c: int) -> float:
    return 0.0 if a is None else float(a[max(0, r - 1):r + 2, max(0, c - 1):c + 2].max())


def _view_range(group: dict, specs: dict[str, dict]) -> float:
    views = sorted(v for t in group["vehicles"] if (v := (specs.get(t) or {}).get("view")))
    return min(VIEW_CAP, (views[len(views) // 2] if views else VIEW_DEFAULT) * VIEW_BONUS)


def command_plan(grid: MapGrid, team: int, terrain: tr.Terrain | None, targets: np.ndarray,
                 groups: list[dict], specs: dict[str, dict], sc: Scouting | None = None,
                 hull: np.ndarray | None = None, line: Front | None = None, reach: np.ndarray | None = None,
                 cover: np.ndarray | None = None, bases: dict | None = None, damage_share: float = 0.5) -> list[dict]:
    """Miejsca dla grup sojuszników na pierwsze starcie. `line` = podział na połowy, `targets` = warstwa typowych celów, `reach` = zasięg arty z jej miejsca
    (arty_reach na siatce heatmapy; None = miejsce nieznane), `cover` = osłona przed wrogą artą."""
    own, n = team - 1, grid.grid
    gx, gz = tr.cell_centers(grid.bounds, n)
    bases = bases or {}
    enemy_base = next(iter(bases.get(str(3 - team)) or []), None)
    total = float(targets.sum())
    center = (float((gx * targets).sum() / total), float((gz * targets).sum() / total)) if total else (0.0, 0.0)

    # pola, na których drużyna stoi w pierwszych 10 s: to spawn, a nie pozycja
    spawn_area = grid.arrive[own, :, 0].sum(axis=0)
    taken: list[tuple[int, int]] = []
    rows: list[dict] = []

    def add(group: dict, kind: str, cell: tuple[int, int], **extra) -> None:
        taken.append(cell)
        when = arrival_seconds(grid, own, [group["cls"]])
        t = _near_min(when, *cell, 1)
        rows.append({"cls": group["cls"], "role": group["role"], "vehicles": group["vehicles"], "kind": kind,
                     "xy": _cell_xy(grid, *cell), "cell": cell, "own": None if t is None else round(t),
                     "cover": _around(cover, *cell) >= 0.5, **extra})

    def support(cell) -> int | None:
        if reach is None:
            return None
        d = np.hypot(gx - gx[cell], gz - gz[cell])
        near = np.where((d >= SUPPORT_M[0]) & (d <= SUPPORT_M[1]), targets, 0.0)
        return round(100 * float(near[reach == 1].sum() / near.sum())) if near.sum() > 0 else None

    # najpierw role z wyraźną preferencją terenu, żeby uniwersalne nie zajęły im miejsc
    for group in sorted((g for g in groups if g["cls"] != LT),
                        key=lambda g: -abs(ROLE_PREF.get((g["cls"], g["role"]), 0.0))):
        cls = group["cls"]
        layer = next(l for l in compose(grid, cls, team, PHASE, damage_share)["layers"] if l["id"] == "positions")
        found = []
        positions = np.array(layer["grid"])
        if line is not None:
            positions = np.where(line.half, positions, 0.0)
        top = positions.max()
        for r, c, v in tr.local_maxima(positions / top, 12, 0.3, 4) if top > 0 else []:
            near = np.hypot(gx - gx[r, c], gz - gz[r, c]) <= CLASH_M
            if _around(spawn_area, r, c) > 0 or not (targets * near).any():
                continue
            name = None
            if terrain is not None:
                xy = _cell_xy(grid, r, c)
                view, walls = site(terrain, *xy, _direction(xy, enemy_base, center))
                name = _site_name(view, walls)
                v *= 1 + ROLE_PREF.get((cls, group["role"]), 0.0) * (min(1.0, 2 * view) - walls)
            found.append((v, (r, c), name))
        found.sort(key=lambda f: -f[0])
        want = 2 if len(group["vehicles"]) >= BIG_GROUP else 1
        for _, cell, name in [f for f in found if _free(f[1], taken)][:want]:
            add(group, "fire", cell, site=name, hd=_around(hull, *cell) >= 0.66, support=support(cell))

    if sc is not None:
        for group in (g for g in groups if g["cls"] == LT):
            scout = _Scout(sc, _view_range(group, specs), reach)
            if group["role"] == WHEELED:
                found = scout.route(line.cost, line.prev, taken) if line else None
                if found:
                    path, seen = found
                    cell_m = (grid.bounds[2] - grid.bounds[0]) / n
                    add(group, "route", path[-1], path=[_cell_xy(grid, *p) for p in _corners(path)],
                        length=round(sum(math.dist(a, b) for a, b in zip(path, path[1:])) * cell_m), **scout.share(seen))
                    continue
            want = 2 if len(group["vehicles"]) >= BIG_GROUP else 1
            for i in scout.best(want, taken):
                add(group, "spot", tuple(int(v) for v in sc.cells[i]), **scout.share(scout.seen[i]))

    rows.sort(key=lambda r: r["cls"])
    for i, row in enumerate(rows, 1):
        row["label"] = f"D{i}"
    return rows
