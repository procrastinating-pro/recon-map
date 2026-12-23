"""Składa surowe heatmapy w warstwy zależne od klasy gracza, spawnu i fazy bitwy."""

from __future__ import annotations

import numpy as np

from .classes import CLASSES, HT, LT, MT, SPG, TD
from .heatmap import PHASES, MapGrid

OCC, STAT, GOOD = range(3)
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
            dict(id="positions", label="Pozycje arty, która przeżywa", color="#00e5ff",
                 kind=GOOD, team="own", weights={SPG: 1.0}),
            dict(id="counter", label="Gdzie stoi wroga arta (kontr-arta)", color="#bf5af2",
                 kind=OCC, team="enemy", weights={SPG: 1.0}),
        ]
    return [
        dict(id="positions", label="Dobre pozycje dla Twojej klasy (przeżywalność)", color="#00e5ff",
             kind=GOOD, team="own", weights={me: 1.0}),
        dict(id="enemies", label="Gdzie zwykle są wrogowie", color="#ff3b30",
             kind=OCC, team="enemy", weights={c: 1.0 for c in NON_SPG}),
        dict(id="td", label="Linie strzału wrogich TD", color="#ff9f0a",
             kind=STAT, team="enemy", weights={TD: 1.0}),
        dict(id="arty", label="Strefy ostrzału wrogiej arty (gdzie stoi Twoja drużyna)", color="#bf5af2",
             kind=STAT, team="own", weights={c: 1.0 for c in NON_SPG}),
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


def compose(grid: MapGrid, me: int, team: int, phase: str) -> dict:
    """team: 1 lub 2 (Twój spawn). phase: early/mid/late/all."""
    own, enemy = team - 1, 2 - team
    phases = list(range(len(PHASES))) if phase == "all" else [PHASES.index(phase)]
    layers = []
    for spec in layer_specs(me):
        t = own if spec["team"] == "own" else enemy
        acc = np.zeros(grid.data.shape[-2:], np.float64)
        for cls, w in spec["weights"].items():
            acc += w * grid.data[spec["kind"], t, cls][phases].sum(axis=0)
        seconds = float(acc.sum())
        norm = _normalize(_blur(acc))
        layers.append({
            "id": spec["id"],
            "label": spec["label"],
            "color": spec["color"],
            "seconds": round(seconds),
            "grid": np.round(norm, 3).tolist(),
        })
    return {"battles": grid.battles.tolist(), "layers": layers}
