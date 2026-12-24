"""Heatmapy jednej mapy z podziałem na bitwy (data/heatmaps/<mapa>.npz).

Każda bitwa ma własny, rzadki wkład (tylko niezerowe komórki MapGrid) i opis: tryb, poziomy
pojazdów, wynik, wersja gry, data, źródło. Heatmapę sumujemy dopiero na żądanie, z wagą dla każdej
bitwy, więc nowy filtr to nowa funkcja wag, a nie nowy format danych."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .heatmap import FORMAT, MapGrid
from .oscompat import replace

SPARSE = ("data", "arrive")                                 # duże tablice, prawie same zera
DENSE = ("battles", "counts", "arrive_n", "hit_dist")

# Waga bitwy zależnie od tego, o ile poziomów Twój czołg wypada poza poziomy pojazdów w tej bitwie.
TIER_WEIGHTS = (1.0, 0.5, 0.25)
TIER_FLOOR = 0.1         # dalej niż wyżej: nadal liczy się trochę, żeby mapa nie znikała
TIER_UNKNOWN = 0.5


def tier_weight(meta: dict, tier: int) -> float:
    lo, hi = meta.get("tier_min"), meta.get("tier_max")
    if not lo or not hi:
        return TIER_UNKNOWN
    gap = max(lo - tier, tier - hi, 0)
    return TIER_WEIGHTS[gap] if gap < len(TIER_WEIGHTS) else TIER_FLOOR


class BattleStore:
    def __init__(self, name: str, bounds: list[float], grid: int):
        self.name = name
        self.bounds = [float(b) for b in bounds]
        self.grid = grid
        self.meta: list[dict] = []
        self._sparse: dict[str, list[tuple[np.ndarray, np.ndarray]]] = {k: [] for k in SPARSE}
        self._dense: dict[str, list[np.ndarray]] = {k: [] for k in DENSE}

    def __len__(self) -> int:
        return len(self.meta)

    def empty(self) -> MapGrid:
        return MapGrid(self.name, self.bounds, self.grid)

    def add(self, battle: MapGrid, meta: dict) -> None:
        """`battle` = MapGrid wypełniony jedną bitwą."""
        for k in SPARSE:
            flat = getattr(battle, k).ravel()
            idx = np.flatnonzero(flat)
            self._sparse[k].append((idx.astype(np.uint32), flat[idx]))
        for k in DENSE:
            self._dense[k].append(getattr(battle, k).copy())
        self.meta.append(meta)

    def total(self, weights=None) -> MapGrid:
        """Suma bitew. `weights` (po jednej na bitwę) skalują rozkłady na mapie; liczby pojazdów
        i bitew zostają prawdziwe, a `counts_eff` mówi, ilu równym pojazdom odpowiada ważona próba."""
        out = self.empty()
        if not self.meta:
            return out
        w = np.ones(len(self)) if weights is None else np.asarray(weights, np.float64)
        w = w / w.max()  # liczą się proporcje: gdy wszystkie bitwy są "dalekie", ważą tyle samo
        for k in SPARSE:
            shape = getattr(out, k).shape
            size = int(np.prod(shape))
            idx = np.concatenate([i for i, _ in self._sparse[k]])
            val = np.concatenate([v for _, v in self._sparse[k]]).astype(np.float64)
            ww = np.repeat(w, [len(i) for i, _ in self._sparse[k]])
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
        counts = np.stack(self._dense["counts"]).astype(np.float64)
        s1, s2 = np.tensordot(w, counts, 1), np.tensordot(w * w, counts, 1)
        out.counts_eff = np.divide(s1 * s1, s2, out=np.zeros_like(s1), where=s2 > 0)
        return out

    def for_tier(self, tier: int) -> MapGrid:
        """Heatmapa dla czołgu poziomu `tier` (0 = bez ważenia)."""
        if not tier:
            return self.total()
        w = [tier_weight(m, tier) for m in self.meta]
        out = self.total(w)
        out.tier_info = {"tier": tier, "same": sum(x == 1.0 for x in w), "battles": len(w)}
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
                                grid=np.array(self.grid), meta=np.array(json.dumps(self.meta)), **arrays)
        replace(tmp, path)

    @classmethod
    def load(cls, name: str, path: Path) -> "BattleStore":
        with np.load(path) as f:
            if "meta" not in f:
                return cls._load_summed(name, f)
            s = cls(name, f["bounds"].tolist(), int(f["grid"]))
            s.meta = json.loads(str(f["meta"]))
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
