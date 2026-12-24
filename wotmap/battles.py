"""Heatmapy jednej mapy z podziałem na bitwy (data/heatmaps/<mapa>.npz).

Każda bitwa ma własny, rzadki wkład (tylko niezerowe komórki MapGrid) i opis: tryb, poziomy
pojazdów, wynik, wersja gry, data, źródło. Heatmapę sumujemy dopiero na żądanie, z wagą dla każdej
bitwy, więc nowy filtr to nowa funkcja wag, a nie nowy format danych.

Bitwa dzieli się na części według poziomu pojazdów (część z poziomem 0: liczba bitew i pojazdy
o nieznanym poziomie), dzięki czemu czołgi Twojej klasy można ważyć osobno."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .heatmap import DMG, FORMAT, OCC, MapGrid
from .oscompat import replace

SPARSE = ("data", "arrive")                                 # duże tablice, prawie same zera
DENSE = ("battles", "counts", "arrive_n", "hit_dist")

# Waga według różnicy poziomów. Bitwa: o ile Twój czołg wypada poza poziomy pojazdów w tej bitwie.
# Pojazd Twojej klasy w Twojej drużynie: o ile różni się od Twojego (zastępuje wagę bitwy, nie mnoży).
TIER_WEIGHTS = (1.0, 0.5, 0.25)
TIER_FLOOR = 0.1         # dalej niż wyżej: nadal liczy się trochę, żeby mapa nie znikała
TIER_UNKNOWN = 0.5
STAY_S = 5.0             # tyle sekund w miejscu (3 × 3 pola) to pobyt, a nie sam przejazd


def gap_weight(gap: int) -> float:
    return TIER_WEIGHTS[gap] if gap < len(TIER_WEIGHTS) else TIER_FLOOR


def tier_weight(meta: dict, tier: int) -> float:
    lo, hi = meta.get("tier_min"), meta.get("tier_max")
    if not lo or not hi:
        return TIER_UNKNOWN
    return gap_weight(max(lo - tier, tier - hi, 0))


class BattleStore:
    def __init__(self, name: str, bounds: list[float], grid: int):
        self.name = name
        self.bounds = [float(b) for b in bounds]
        self.grid = grid
        self.meta: list[dict] = []
        self.parts: list[tuple[int, int]] = []      # (numer bitwy, poziom pojazdów; 0 = nieznany)
        self._sparse: dict[str, list[tuple[np.ndarray, np.ndarray]]] = {k: [] for k in SPARSE}
        self._dense: dict[str, list[np.ndarray]] = {k: [] for k in DENSE}

    def __len__(self) -> int:
        return len(self.meta)

    def empty(self) -> MapGrid:
        return MapGrid(self.name, self.bounds, self.grid)

    def add(self, battle: MapGrid, meta: dict, by_tier: dict[int, MapGrid] | None = None) -> None:
        """`battle` = MapGrid wypełniony jedną bitwą; `by_tier` = jej pojazdy o znanym poziomie
        (wtedy `battle` ma tylko resztę)."""
        for tier, part in [(0, battle), *sorted((by_tier or {}).items())]:
            for k in SPARSE:
                flat = getattr(part, k).ravel()
                idx = np.flatnonzero(flat)
                self._sparse[k].append((idx.astype(np.uint32), flat[idx]))
            for k in DENSE:
                self._dense[k].append(getattr(part, k).copy())
            self.parts.append((len(self.meta), tier))
        self.meta.append(meta)

    def total(self, weights=None, own: tuple[int, int, list[float]] | None = None) -> MapGrid:
        """Suma bitew. `weights` (po jednej na bitwę) skalują rozkłady na mapie; liczby pojazdów
        i bitew zostają prawdziwe, a `counts_eff` mówi, ilu równym pojazdom odpowiada ważona próba.
        `own` = (indeks drużyny, klasa, wagi po jednej na część): te pojazdy mają własne wagi."""
        out = self.empty()
        if not self.meta:
            return out
        w = np.ones(len(self)) if weights is None else np.asarray(weights, np.float64)
        w = w / w.max()  # liczą się proporcje: gdy wszystkie bitwy są "dalekie", ważą tyle samo
        w = w[[b for b, _ in self.parts]]
        counts = np.stack(self._dense["counts"]).astype(np.float64)     # [część, drużyna, klasa]
        by_group = np.broadcast_to(w[:, None, None], counts.shape).copy()
        if own is not None:
            team, cls, vw = own
            vw = np.asarray(vw, np.float64)
            present = vw[counts[:, team, cls] > 0]
            by_group[:, team, cls] = vw / (present.max() if present.size else vw.max())
        for k in SPARSE:
            shape = getattr(out, k).shape
            size = int(np.prod(shape))
            idx = np.concatenate([i for i, _ in self._sparse[k]])
            val = np.concatenate([v for _, v in self._sparse[k]]).astype(np.float64)
            part = np.repeat(np.arange(len(self.parts)), [len(i) for i, _ in self._sparse[k]])
            group = idx // int(np.prod(shape[-3:])) % (shape[-5] * shape[-4])      # drużyna i klasa
            ww = by_group.reshape(len(self.parts), -1)[part, group]
            setattr(out, k, np.bincount(idx, val * ww, size).reshape(shape).astype(np.float32))
            cells = shape[-1] * shape[-2]
            if k == "data":
                out.raw_totals = np.bincount(idx // cells, val, size // cells).reshape(shape[:-2])
            else:  # ile pojazdów naprawdę dotarło do komórki, bez wag i bez podziału na czasy
                groups = shape[2] * cells
                cell = idx // groups * cells + idx % cells
                out.arrive_cells = np.bincount(cell, val, size // shape[2]).reshape(
                    *shape[:2], *shape[-2:]).astype(np.uint32)
        for k in DENSE:
            setattr(out, k, np.sum(self._dense[k], axis=0))
        s1, s2 = (by_group * counts).sum(axis=0), (by_group ** 2 * counts).sum(axis=0)
        out.counts_eff = np.divide(s1 * s1, s2, out=np.zeros_like(s1), where=s2 > 0)
        return out

    def for_tier(self, tier: int, me: int | None = None, team: int | None = None) -> MapGrid:
        """Heatmapa dla czołgu poziomu `tier` (0 = bez ważenia). Z klasą `me` i drużyną `team` (1/2)
        pojazdy tej klasy w tej drużynie liczą się według własnego poziomu, a nie całej bitwy."""
        if not tier:
            return self.total()
        w = [tier_weight(m, tier) for m in self.meta]
        info = {"tier": tier, "same": sum(x == 1.0 for x in w), "battles": len(w)}
        own = None
        if me is not None and team is not None:
            own = (team - 1, me, [gap_weight(abs(t - tier)) if t else w[b] for b, t in self.parts])
            n = [int(c[team - 1, me]) for c in self._dense["counts"]]
            info["vehicles"] = sum(n)
            info["vehicles_same"] = sum(k for k, (_, t) in zip(n, self.parts) if t == tier)
        out = self.total(w, own)
        out.tier_info = info
        return out

    def battles_at(self, team: int, cls: int, phases: list[int], cells: list[tuple[int, int]]) -> list[int] | None:
        """Dla każdej komórki: w ilu bitwach pojazdy tej klasy i drużyny (1/2) spędziły tam (±1 pole)
        co najmniej STAY_S albo zadały stamtąd obrażenia. Prawdziwa liczba, bez wag.
        None = stary plik z jedną sumą na mapę, nie wiadomo."""
        if not all(self.meta):
            return None
        n = self.grid
        shape = self.empty().data.shape
        base = {k: [int(np.ravel_multi_index((k, team - 1, cls, ph, 0, 0), shape)) for ph in phases]
                for k in (OCC, DMG)}
        maps = {k: np.zeros((len(self), n * n)) for k in base}
        for (battle, _), (idx, val) in zip(self.parts, self._sparse["data"]):
            for k, starts in base.items():
                for start in starts:       # indeksy są rosnące (flatnonzero)
                    a, b = np.searchsorted(idx, (start, start + n * n))
                    maps[k][battle, idx[a:b].astype(np.int64) - start] += val[a:b]
        out = []
        for r, c in cells:
            near = {k: m.reshape(-1, n, n)[:, max(0, r - 1):r + 2, max(0, c - 1):c + 2].sum(axis=(1, 2))
                    for k, m in maps.items()}
            out.append(int(((near[OCC] >= STAY_S) | (near[DMG] > 0)).sum()))
        return out

    # ---------- plik ----------

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        arrays = {k: np.stack(v) if v else np.zeros(0) for k, v in self._dense.items()}
        for k, parts in self._sparse.items():
            arrays[f"{k}_idx"] = np.concatenate([i for i, _ in parts] or [np.zeros(0, np.uint32)])
            arrays[f"{k}_val"] = np.concatenate([v for _, v in parts] or [np.zeros(0, np.float32)])
            arrays[f"{k}_len"] = np.array([len(i) for i, _ in parts], np.int64)
        tmp = path.with_suffix(".tmp")
        with tmp.open("wb") as f:  # zapis atomowy: serwer może właśnie czytać ten plik
            np.savez_compressed(f, format=np.array(FORMAT), bounds=np.array(self.bounds),
                                grid=np.array(self.grid), meta=np.array(json.dumps(self.meta)),
                                parts=np.array(self.parts, np.int32).reshape(-1, 2), **arrays)
        replace(tmp, path)

    @classmethod
    def load(cls, name: str, path: Path) -> "BattleStore":
        with np.load(path) as f:
            if "meta" not in f:
                return cls._load_summed(name, f)
            s = cls(name, f["bounds"].tolist(), int(f["grid"]))
            s.meta = json.loads(str(f["meta"]))
            # format 4 nie miał podziału na poziomy: jedna część na bitwę
            s.parts = [tuple(p) for p in f["parts"].tolist()] if "parts" in f else [(i, 0) for i in range(len(s.meta))]
            if s.meta:
                for k in DENSE:
                    s._dense[k] = list(f[k])
                for k in SPARSE:
                    cuts = np.cumsum(f[f"{k}_len"])[:-1]
                    s._sparse[k] = list(zip(np.split(f[f"{k}_idx"], cuts), np.split(f[f"{k}_val"], cuts)))
        return s

    @classmethod
    def _load_summed(cls, name: str, f) -> "BattleStore":
        """Format ≤ 3 (jedna suma na mapę): wczytujemy jako jeden wpis, do czasu przebudowy."""
        g = MapGrid(name, f["bounds"].tolist(), f["data"].shape[-1])
        g.data[: f["data"].shape[0]] = f["data"]
        g.battles = f["battles"]
        for key in ("counts", "arrive", "arrive_n", "hit_dist"):
            if key in f and f[key].shape == getattr(g, key).shape:
                setattr(g, key, f[key])
        s = cls(name, g.bounds, g.grid)
        s.add(g, {})
        return s
