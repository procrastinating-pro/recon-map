"""Składa surowe heatmapy w warstwy zależne od klasy gracza, spawnu i fazy bitwy."""

from __future__ import annotations

import numpy as np

from .classes import CLASSES, HT, LT, MT, SPG, TD
from .heatmap import DEATH, DMG, GOOD, OCC, PHASES, STAT, MapGrid

LOW_N = 10   # poniżej tylu pojazdów w danych warstwa jest mało wiarygodna
ALL = list(range(len(CLASSES)))
NON_SPG = [LT, MT, HT, TD]

# Wagi celów dla arty: ciężkie i TD stoją długo i są priorytetem,
# lekkie są szybkie i trudne do trafienia, wroga arta to kontr-arta.
SPG_TARGET_WEIGHTS = {LT: 0.4, MT: 0.7, HT: 1.0, TD: 1.0, SPG: 0.6}


def layer_specs(me: int) -> list[dict]:
    """Definicje warstw: (rodzaj danych, drużyna 'own'/'enemy', klasy z wagami)."""
    if me == SPG:
        return [
            dict(id="targets", label="Najczęstsze cele (wróg stoi w miejscu)", color="#ff3b30",
                 kind=STAT, team="enemy", weights=SPG_TARGET_WEIGHTS),
            dict(id="positions", label="Pozycje arty: przeżywa i zadaje obrażenia", color="#00e5ff",
                 kind=GOOD, damage=True, team="own", weights={SPG: 1.0}),
            dict(id="counter", label="Gdzie stoi wroga arta (kontr-arta)", color="#bf5af2",
                 kind=OCC, team="enemy", weights={SPG: 1.0}, default=False),
            dict(id="deaths", label="Gdzie ginie arta", color="#ffffff", style="marks",
                 kind=DEATH, team="own", weights={SPG: 1.0}, default=False),
        ]
    return [
        dict(id="positions", label="Dobre pozycje: przeżywalność + zadane obrażenia", color="#00e5ff",
             kind=GOOD, damage=True, team="own", weights={me: 1.0}),
        dict(id="enemies", label="Gdzie zwykle są wrogowie", color="#ff3b30",
             kind=OCC, team="enemy", weights={c: 1.0 for c in NON_SPG}),
        dict(id="td", label="Linie strzału wrogich TD", color="#ffd60a",
             kind=STAT, team="enemy", weights={TD: 1.0}),
        dict(id="arty", label="Strefy ostrzału wrogiej arty (gdzie stoi Twoja drużyna)", color="#bf5af2",
             kind=STAT, team="own", weights={c: 1.0 for c in NON_SPG}),
        dict(id="deaths", label="Gdzie najczęściej ginie Twoja klasa", color="#ffffff", style="marks",
             kind=DEATH, team="own", weights={me: 1.0}, default=False),
    ]


def _blur(a: np.ndarray, sigma: float = 1.2) -> np.ndarray:
    radius = max(1, int(3 * sigma))
    x = np.arange(-radius, radius + 1)
    k = np.exp(-(x**2) / (2 * sigma**2))
    k /= k.sum()
    a = np.apply_along_axis(lambda r: np.convolve(r, k, mode="same"), 0, a)
    return np.apply_along_axis(lambda r: np.convolve(r, k, mode="same"), 1, a)


def _normalize(a: np.ndarray) -> np.ndarray:
    nz = a[a > 0]
    if nz.size == 0:
        return a
    top = np.percentile(nz, 98)
    return np.clip(a / top, 0, 1) if top > 0 else a


def _sum(grid: MapGrid, kind: int, team: int, weights: dict, phases: list[int]) -> np.ndarray:
    acc = np.zeros(grid.data.shape[-2:], np.float64)
    for cls, w in weights.items():
        acc += w * grid.data[kind, team, cls][phases].sum(axis=0)
    return acc


def _raw_total(grid: MapGrid, kind: int, team: int, weights: dict, phases: list[int]) -> float:
    """Suma na całej mapie bez wag bitew (do podpowiedzi w panelu)."""
    if grid.raw_totals is None:
        return float(_sum(grid, kind, team, weights, phases).sum())
    return float(sum(w * grid.raw_totals[kind, team, cls][phases].sum() for cls, w in weights.items()))


def _low(grid: MapGrid, team: int, classes) -> bool:
    """Mało danych: po zważeniu próba odpowiada mniej niż LOW_N pojazdom."""
    counts = grid.counts if grid.counts_eff is None else grid.counts_eff
    return bool(round(float(sum(counts[team, c] for c in classes)), 6) < LOW_N)


def compose(grid: MapGrid, me: int, team: int, phase: str, damage_share: float = 0.5) -> dict:
    """team: 1 lub 2 (Twój spawn). phase: early/mid/late/all."""
    own, enemy = team - 1, 2 - team
    phases = list(range(len(PHASES))) if phase == "all" else [PHASES.index(phase)]
    layers = []
    for spec in layer_specs(me):
        t = own if spec["team"] == "own" else enemy
        acc = _sum(grid, spec["kind"], t, spec["weights"], phases)
        total = float(acc.sum())
        marks = spec.get("style") == "marks"
        # znaczniki rysujemy w konkretnych komórkach, więc bez rozmycia
        norm = _normalize(acc if marks else _blur(acc))
        damage = 0.0
        if spec.get("damage"):
            # "dobre pozycje" = tam, gdzie się przeżywa, ale też tam, skąd się realnie zadaje obrażenia
            dmg = _sum(grid, DMG, t, spec["weights"], phases)
            damage = float(dmg.sum())
            if damage > 0 and total > 0:
                norm = _normalize((1 - damage_share) * norm + damage_share * _normalize(_blur(dmg)))
        n = int(sum(grid.counts[t, cls] for cls in spec["weights"]))
        layers.append({
            "id": spec["id"],
            "label": spec["label"],
            "color": spec["color"],
            "default": spec.get("default", True),
            "style": spec.get("style", "heat"),
            "unit": "count" if spec["kind"] == DEATH else "seconds",
            "total": round(_raw_total(grid, spec["kind"], t, spec["weights"], phases)),
            "damage": round(_raw_total(grid, DMG, t, spec["weights"], phases)) if damage else 0,
            "n": n,
            "low": _low(grid, t, spec["weights"]),
            "grid": np.round(norm, 3).tolist(),
        })
    return {"battles": grid.battles.tolist(), "layers": layers, "tier_info": grid.tier_info}


# ---------- warstwa taktyczna: czasy dotarcia, znaki, teren ----------

ARRIVE_Q = 0.2        # "najwcześniej typowo" = 20. percentyl czasów pierwszego dotarcia
ARRIVE_MIN_N = 2      # mniej pojazdów w komórce = brak danych
SYMBOL_K = {LT: 2, MT: 3, HT: 3, TD: 3, SPG: 2}


def arrival_seconds(grid: MapGrid, team: int, classes: list[int]) -> np.ndarray:
    """Typowy najwcześniejszy czas dotarcia [s] do każdej komórki; NaN = brak danych."""
    from .heatmap import ARRIVE_BIN

    counts = grid.arrive[team, classes].sum(axis=0).astype(np.float64)  # (bins, n, n)
    total = counts.sum(axis=0)
    seen = total if grid.arrive_cells is None else grid.arrive_cells[team, classes].sum(axis=0)
    cum = np.cumsum(counts, axis=0)
    first_bin = np.argmax(cum >= ARRIVE_Q * total * (1 - 1e-9), axis=0)
    out = (first_bin + 0.5) * ARRIVE_BIN
    out[seen < ARRIVE_MIN_N] = np.nan
    return out


def _cell_xy(grid: MapGrid, r: int, c: int) -> list[float]:
    min_x, min_z, max_x, max_z = grid.bounds
    n = grid.grid
    return [round(min_x + (c + 0.5) * (max_x - min_x) / n, 1), round(max_z - (r + 0.5) * (max_z - min_z) / n, 1)]


def _grid_list(a: np.ndarray, digits: int = 0) -> list:
    """NaN → -1 (JSON nie zna NaN)."""
    b = np.where(np.isnan(a), -1, np.round(a, digits))
    return b.astype(int if digits == 0 else float).tolist()


PLAN_RADIUS = 100.0   # [m] "wróg w pobliżu pozycji" = najwcześniejsze dotarcie w tym promieniu
PLAN_MARGIN = 5.0     # [s] zapas, żeby uznać, że zdążysz pierwszy


def _near_min(a: np.ndarray, r: int, c: int, cells: int) -> float | None:
    win = a[max(0, r - cells):r + cells + 1, max(0, c - cells):c + cells + 1]
    win = win[~np.isnan(win)]
    return float(win.min()) if win.size else None


def _start_plan(grid: MapGrid, me: int, own: int, enemy: int, picks: list[tuple[int, int, str]]) -> list[dict]:
    """Dla P1–P3: kiedy typowo dojeżdża tam Twoja klasa, a kiedy najwcześniej wróg (i jaki)."""
    mine = arrival_seconds(grid, own, [me]) if grid.arrive_n[own, me] >= 1 else arrival_seconds(grid, own, ALL)
    cell_m = (grid.bounds[2] - grid.bounds[0]) / grid.grid
    cells = max(1, int(round(PLAN_RADIUS / cell_m)))
    foes = {cls: arrival_seconds(grid, enemy, [cls]) for cls in range(len(CLASSES))
            if cls != SPG and grid.arrive_n[enemy, cls] >= 1}
    plan = []
    for r, c, label in picks:
        row: dict = {"label": label, "own": _near_min(mine, r, c, 1)}
        best = None
        for cls, a in foes.items():
            t = _near_min(a, r, c, cells)
            if t is not None and (best is None or t < best[0]):
                best = (t, cls)
        if best:
            row["enemy"], row["enemy_cls"] = round(best[0]), best[1]
        if row["own"] is not None:
            row["own"] = round(row["own"])
        if row["own"] is not None and best:
            row["first"] = row["own"] + PLAN_MARGIN <= best[0]
        plan.append(row)
    return plan


def tactical(grid: MapGrid, me: int, team: int, phase: str, terrain=None,
             arty: tuple[float, float] | None = (450.0, 150.0), positions: np.ndarray | None = None,
             targets: np.ndarray | None = None, own_gun: tuple[float, float, float] | None = None) -> dict:
    """Dane do znakowania taktycznego: linie fazowe, symbole jednostek, osłona, hull-down.
    `positions` = warstwa "dobre pozycje" po złożeniu (do symboli własnych).
    `arty` = balistyka wrogiej arty (None = w bitwie nie ma wrogiej arty).
    `targets` + `own_gun` (v, g, elewacja) = dla arty: pokrycie celów z P1–P3."""
    from . import terrain as tr
    from .heatmap import DIST_BIN

    own, enemy = team - 1, 2 - team
    phases = list(range(len(PHASES))) if phase == "all" else [PHASES.index(phase)]
    out: dict = {"arrival": {}, "symbols": [], "engage": None}

    # czasy dotarcia: wróg per klasa (podpowiedź) + najwcześniejszy dowolnej klasy (linie fazowe)
    per_cls = {}
    for cls in range(len(CLASSES)):
        if grid.arrive_n[enemy, cls] >= 1:
            per_cls[cls] = arrival_seconds(grid, enemy, [cls])
    if per_cls:
        stack = np.stack([per_cls[c] for c in per_cls if c != SPG] or list(per_cls.values()))
        with np.errstate(all="ignore"):
            earliest = np.nanmin(np.where(np.isnan(stack), np.inf, stack), axis=0)
        earliest[np.isinf(earliest)] = np.nan
        out["arrival"]["enemy"] = _grid_list(earliest)
        out["arrival"]["enemy_by_class"] = {str(c): _grid_list(a) for c, a in per_cls.items()}
        out["arrival"]["enemy_n"] = int(grid.arrive_n[enemy].sum())
    if grid.arrive_n[own].sum():
        out["arrival"]["own"] = _grid_list(arrival_seconds(grid, own, ALL))
        out["arrival"]["own_n"] = int(grid.arrive_n[own].sum())

    # symbole wroga: gdzie każda klasa zwykle stoi (lokalne maksima, ta sama faza)
    for cls, k in SYMBOL_K.items():
        if grid.counts[enemy, cls] < 2:
            continue
        a = _blur(grid.data[STAT, enemy, cls][phases].sum(axis=0))
        if a.max() <= 0:
            continue
        for r, c, v in tr.local_maxima(a / a.max(), k, 0.35):
            out["symbols"].append({"side": "hostile", "cls": cls, "xy": _cell_xy(grid, r, c), "v": round(v, 2)})

    # własne: najlepsze pozycje Twojej klasy
    picks = []
    if positions is not None and positions.max() > 0:
        for i, (r, c, v) in enumerate(tr.local_maxima(positions, 3, 0.5, 5), 1):
            out["symbols"].append({"side": "friend", "cls": me, "xy": _cell_xy(grid, r, c), "v": round(v, 2),
                                   "label": f"P{i}"})
            picks.append((r, c, f"P{i}"))
    if picks and (grid.arrive_n[own].sum() or grid.arrive_n[enemy].sum()):
        out["plan"] = _start_plan(grid, me, own, enemy, picks)

    # typowy dystans trafień Twojej klasy (obie drużyny)
    hist = grid.hit_dist[:, me].sum(axis=0)
    if hist.sum() >= 5:
        cum = np.cumsum(hist) / hist.sum()
        q = lambda p: int((np.searchsorted(cum, p) + 0.5) * DIST_BIN)
        out["engage"] = {"median": q(0.5), "p25": q(0.25), "p75": q(0.75), "n": int(hist.sum())}

    if terrain is None:
        return out
    own_presence = _normalize(_blur(grid.data[OCC, own][:, phases].sum(axis=(0, 1))))
    layers = []

    # arta: z każdej P1–P3 jaki procent typowych celów doleci (tor lotu nad terenem i budynkami)
    if me == SPG and picks and own_gun and targets is not None and targets.sum() > 0:
        v, g, elev = own_gun
        best = None
        for sym in out["symbols"]:
            if sym.get("side") != "friend" or not str(sym.get("label", "")).startswith("P"):
                continue
            reach = tr.arty_reach(terrain, grid.bounds, *sym["xy"], v, g, elev, n=grid.grid)
            ok = float((targets * (reach == 1)).sum() / targets.sum())
            blocked = float((targets * (reach == 2)).sum() / targets.sum())
            sym["cover"], sym["blocked"] = round(ok * 100), round(blocked * 100)
            if best is None or ok > best[0]:
                best = (ok, sym, reach)
        if best:
            out["auto_reach"] = {"label": best[1]["label"], "xy": best[1]["xy"], "n": int(best[2].shape[0]),
                                 "cells": "".join(map(str, best[2].ravel().tolist()))}
        for row in out.get("plan", []):
            sym = next((s_ for s_ in out["symbols"] if s_.get("label") == row["label"]), None)
            if sym and "cover" in sym:
                row["cover"] = sym["cover"]

    # martwe strefy arty: pozycje wrogiej arty = maksima jej obecności (cała bitwa)
    spg = _blur(grid.data[STAT, enemy, SPG].sum(axis=0))
    if arty is None:
        out["no_enemy_arty"] = True
    if arty is not None and spg.max() > 0:
        src = [(*_cell_xy(grid, r, c), v) for r, c, v in tr.local_maxima(spg / spg.max(), 10, 0.15, 3)]
        cover = tr.arty_cover(terrain, grid.bounds, src, *arty, n=grid.grid)
        cover = np.where(own_presence > 0.04, cover, 0) * (cover >= 0.5)
        layers.append({"id": "cover", "label": "Osłona terenu przed wrogą artą", "color": "#30d158",
                       "style": "hatch", "default": bool(me != SPG), "unit": "seconds", "total": int(cover.sum() > 0),
                       "damage": 0, "n": int(grid.counts[enemy, SPG]), "low": _low(grid, enemy, [SPG]),
                       "grid": np.round(cover, 2).tolist()})

    # hull-down: tylko tam, gdzie Twoja drużyna faktycznie jeździ
    if me != SPG:
        enemy_occ = _blur(grid.data[OCC, enemy][:, phases].sum(axis=(0, 1)))
        dirs = tr.enemy_directions(grid.bounds, enemy_occ)
        hd = tr.hull_down(terrain, grid.bounds, dirs)
        hd = np.where((hd >= 0.66) & (own_presence > 0.2), hd, 0)  # tylko pewne i tam, gdzie się jeździ
        score = hd * (0.3 + 0.7 * own_presence)
        for r, c, v in tr.local_maxima(score, 8, 0.3, 5):
            out["symbols"].append({"side": "friend", "cls": "hd", "xy": _cell_xy(grid, r, c), "v": round(v, 2),
                                   "label": "HD"})
    out["terrain_layers"] = layers
    return out
