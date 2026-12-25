"""Analiza terenu z mapy wysokości (data/maps/<mapa>/terrain.npz, z `extract`).

Teren + przeszkody: budynki, mury, wagony, wraki (z space.bin, jako prostopadłościany z bbox
modelu). Skał, drzew i krzaków nie ma (skały to przybliżenie: wzgórza są w mapie wysokości).

- viewshed:   skąd z danego punktu jest linia wzroku (pole widzenia / ostrzału),
- arty_cover: gdzie teren zasłania tor pocisku wrogiej arty (martwe strefy),
- hull_down:  miejsca, w których grzbiet przed czołgiem chowa kadłub, a wieża ma widok na wroga.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np

EYE_H = 2.3         # [m] wysokość obserwatora/działa nad ziemią (typowy czołg)
TARGET_H = 1.6      # [m] cel: środek sylwetki
ARTY_GUN_H = 2.0
ARTY_AIM_H = 1.0    # arta celuje w kadłub
HULL_MIN, HULL_MAX = 0.8, 2.1   # [m] grzbiet przed czołgiem: zasłania kadłub, nie wieżę
TURRET_H = 2.6
HD_AHEAD = (4.0, 16.0)          # [m] gdzie szukamy grzbietu przed pojazdem


NEAR_ORIGIN = 10.0   # [m] wokół strzelca/obserwatora przeszkód nie liczymy
NEAR_TARGET = 4.0
BLOCKED_H = 1.0      # [m] przeszkoda wyższa niż tyle: w tym punkcie nie stanie czołg
FREE_MAX = 30.0      # [m] jak daleko szukamy wolnego miejsca obok
FREE_GAP = 3.0       # [m] tyle wolnego miejsca wokół, żeby zmieścił się czołg


class Terrain:
    """h = grunt, obs = wierzch przeszkody (−inf = brak) na tej samej albo gęstszej siatce."""

    def __init__(self, h: np.ndarray, x0: float, z0: float, step: float, obstacles: np.ndarray | None = None):
        self.h = h.astype(np.float32)
        self.x0, self.z0, self.step = float(x0), float(z0), float(step)
        self.has_obstacles = obstacles is not None
        self.obs, self.obs_step = None, self.step
        if obstacles is not None:
            self.obs = np.nan_to_num(obstacles.astype(np.float32), nan=-np.inf)
            self.obs_step = self.step * (self.h.shape[1] - 1) / (self.obs.shape[1] - 1)

    @classmethod
    def load(cls, path: Path) -> "Terrain | None":
        if not path.exists():
            return None
        with np.load(path) as f:
            x0, z0, step = f["origin"].tolist()
            h = f["h_dm"].astype(np.float32) / 10.0 if "h_dm" in f else f["h"]
            obs = None
            if "obj_dm" in f:
                raw = f["obj_dm"]
                obs = np.where(raw <= -32767, np.nan, raw.astype(np.float32) / 10.0)
            return cls(h, x0, z0, step, obs)

    def _obstacle(self, x, z):
        """Wierzch przeszkody w najbliższym oczku (bez interpolacji, żeby budynki nie rosły)."""
        c = np.clip(np.rint((np.asarray(x) - self.x0) / self.obs_step), 0, self.obs.shape[1] - 1).astype(np.int64)
        r = np.clip(np.rint((np.asarray(z) - self.z0) / self.obs_step), 0, self.obs.shape[0] - 1).astype(np.int64)
        return self.obs[r, c]

    def surface(self, x, z):
        """Wysokość tego, w co trafi pocisk / co zasłania widok: teren albo wierzch przeszkody."""
        h = self.height(x, z)
        return np.maximum(h, self._obstacle(x, z)) if self.has_obstacles else h

    def along(self, x, z, from_origin, to_target):
        """Wysokość przeszkody na torze: przy samym strzelcu i przy celu tylko grunt
        (czołg nie stoi w budynku; bbox modeli bywa większy niż ściany)."""
        h = self.height(x, z)
        if not self.has_obstacles:
            return h
        near = (from_origin < NEAR_ORIGIN) | (to_target < NEAR_TARGET)
        return np.where(near, h, np.maximum(h, self._obstacle(x, z)))

    def free_spot(self, x: float, z: float) -> tuple[float, float]:
        """Najbliższe miejsce, w którym zmieści się czołg. Pozycja z heatmapy to środek komórki,
        więc potrafi wypaść w środku budynku i nic z niej nie widać.
        Punkt poza przeszkodą albo bez wolnego miejsca w pobliżu zostaje bez zmian."""
        if not self.has_obstacles or float(self.surface(x, z) - self.height(x, z)) <= BLOCKED_H:
            return x, z
        step = self.obs_step
        gap, reach = math.ceil(FREE_GAP / step), math.ceil(FREE_MAX / step)
        r, c = round((z - self.z0) / step), round((x - self.x0) / step)
        rows = np.arange(max(0, r - reach - gap), min(self.obs.shape[0], r + reach + gap + 1))
        cols = np.arange(max(0, c - reach - gap), min(self.obs.shape[1], c + reach + gap + 1))
        if not rows.size or not cols.size:
            return x, z
        xs, zs = np.meshgrid(self.x0 + cols * step, self.z0 + rows * step)
        blocked = np.pad(self.surface(xs, zs) - self.height(xs, zs) > BLOCKED_H, gap, constant_values=True)
        tight = np.lib.stride_tricks.sliding_window_view(blocked, (2 * gap + 1,) * 2).any(axis=(2, 3))
        d = np.where(tight, np.inf, np.hypot(xs - x, zs - z))
        i = np.unravel_index(int(d.argmin()), d.shape)
        return (float(xs[i]), float(zs[i])) if d[i] <= FREE_MAX else (x, z)

    def height(self, x, z):
        """Wysokość gruntu (interpolacja dwuliniowa), działa na tablicach."""
        return self._sample(self.h, x, z)

    def _sample(self, h, x, z):
        x = np.asarray(x, np.float64)
        z = np.asarray(z, np.float64)
        fc = np.clip((x - self.x0) / self.step, 0, self.h.shape[1] - 1.001)
        fr = np.clip((z - self.z0) / self.step, 0, self.h.shape[0] - 1.001)
        c, r = fc.astype(np.int64), fr.astype(np.int64)
        dc, dr = fc - c, fr - r
        top = h[r, c] * (1 - dc) + h[r, c + 1] * dc
        bot = h[r + 1, c] * (1 - dc) + h[r + 1, c + 1] * dc
        return top * (1 - dr) + bot * dr


def cell_centers(bounds: list[float], n: int):
    """Środki komórek siatki n×n; wiersz 0 = północ (max z), jak w heatmapach."""
    min_x, min_z, max_x, max_z = bounds
    xs = min_x + (np.arange(n) + 0.5) * (max_x - min_x) / n
    zs = max_z - (np.arange(n) + 0.5) * (max_z - min_z) / n
    return np.meshgrid(xs, zs)


def _los_clear(t: Terrain, ox, oz, oy, tx, tz, ty, samples: int = 64, margin: float = 0.3):
    """Czy odcinek (o → t) nad terenem jest wolny. Tablice dowolnego (wspólnego) kształtu."""
    f = np.linspace(0.04, 0.96, samples).reshape((-1,) + (1,) * np.ndim(tx))
    xs = ox + (tx - ox) * f
    zs = oz + (tz - oz) * f
    line = oy + (ty - oy) * f
    dist = np.hypot(tx - ox, tz - oz)
    return np.all(t.along(xs, zs, dist * f, dist * (1 - f)) < line - margin, axis=0)


def viewshed(t: Terrain, bounds: list[float], x: float, z: float, radius: float, n: int = 128) -> np.ndarray:
    """Komórki (n×n), które widać z punktu (x, z) w promieniu `radius`."""
    x, z = t.free_spot(x, z)
    gx, gz = cell_centers(bounds, n)
    oy = float(t.height(x, z)) + EYE_H
    dist = np.hypot(gx - x, gz - z)
    inside = dist <= radius
    vis = np.zeros((n, n), bool)
    tx, tz = gx[inside], gz[inside]
    if tx.size:
        samples = int(min(96, max(16, radius / max(t.step, 2.0))))
        vis[inside] = _los_clear(t, x, z, oy, tx, tz, t.height(tx, tz) + TARGET_H, samples)
    return vis


def arty_cover(t: Terrain, bounds: list[float], sources: list[tuple[float, float, float]],
               speed: float, gravity: float, n: int = 64, samples: int = 40) -> np.ndarray:
    """Dla każdej komórki: udział (ważony) pozycji wrogiej arty, której tor zasłania teren
    albo która nie dosięga. Tor: niski łuk, jak w grze. 1 = pełna osłona."""
    gx, gz = cell_centers(bounds, n)
    ty = t.height(gx, gz) + ARTY_AIM_H
    blocked = np.zeros((n, n))
    total = sum(w for *_, w in sources) or 1.0
    v2 = speed * speed
    f = np.linspace(0.05, 0.95, samples).reshape(-1, 1, 1)
    for sx, sz, w in sources:
        sx, sz = t.free_spot(sx, sz)
        sy = float(t.height(sx, sz)) + ARTY_GUN_H
        dx, dz = gx - sx, gz - sz
        d = np.maximum(np.hypot(dx, dz), 1.0)
        dy = ty - sy
        disc = v2 * v2 - gravity * (gravity * d * d + 2 * dy * v2)
        reach = disc >= 0
        tan = (v2 - np.sqrt(np.where(reach, disc, 0))) / (gravity * d)
        s = d * f
        y = sy + s * tan - gravity * s * s * (1 + tan * tan) / (2 * v2)
        ground = t.along(sx + dx * f, sz + dz * f, s, d - s)
        clear = np.all(ground < y - 0.3, axis=0) & reach
        blocked += w * (~clear)
    return blocked / total


def enemy_directions(bounds: list[float], enemy: np.ndarray, lo: float = 80.0, hi: float = 500.0):
    """Dla każdej komórki: jednostkowy kierunek do miejsc, gdzie zwykle są wrogowie
    (ważony obecnością wroga w odległości lo–hi). (n, n, 2), 0 gdzie brak danych."""
    n = enemy.shape[0]
    gx, gz = cell_centers(bounds, n)
    w = enemy.ravel()
    idx = np.nonzero(w > 0.05 * (w.max() or 1))[0]
    out = np.zeros((n, n, 2))
    if idx.size == 0:
        return out
    ex, ez, ew = gx.ravel()[idx], gz.ravel()[idx], w[idx]
    px, pz = gx.reshape(-1, 1), gz.reshape(-1, 1)
    dx, dz = ex - px, ez - pz
    d = np.hypot(dx, dz)
    m = (d > lo) & (d < hi)
    wd = np.where(m, ew / np.maximum(d, 1.0), 0.0)
    vx, vz = (wd * dx / np.maximum(d, 1)).sum(1), (wd * dz / np.maximum(d, 1)).sum(1)
    norm = np.hypot(vx, vz)
    ok = norm > 0
    out.reshape(-1, 2)[ok, 0] = vx[ok] / norm[ok]
    out.reshape(-1, 2)[ok, 1] = vz[ok] / norm[ok]
    return out


def hull_down(t: Terrain, bounds: list[float], directions: np.ndarray, sub: int = 3) -> np.ndarray:
    """Ocena 0–1 dla każdej komórki: czy w kierunku wroga jest grzbiet 0,8–2,1 m nad
    gruntem tuż przed pojazdem, a z wysokości wieży widać teren 100–300 m dalej.
    Sprawdzamy kilka punktów w komórce i trzy kierunki (±20°)."""
    n = directions.shape[0]
    min_x, min_z, max_x, max_z = bounds
    cw, chh = (max_x - min_x) / n, (max_z - min_z) / n
    gx, gz = cell_centers(bounds, n)
    best = np.zeros((n, n))
    have = np.hypot(directions[..., 0], directions[..., 1]) > 0
    ahead = np.linspace(*HD_AHEAD, 7).reshape(-1, 1, 1)
    far = np.linspace(30.0, 300.0, 24).reshape(-1, 1, 1)
    for i in range(sub):
        for j in range(sub):
            px = gx + ((i + 0.5) / sub - 0.5) * cw
            pz = gz + ((j + 0.5) / sub - 0.5) * chh
            h0 = t.height(px, pz)
            votes = np.zeros((n, n))
            for ang in (-20.0, 0.0, 20.0):
                a = math.radians(ang)
                ux = directions[..., 0] * math.cos(a) - directions[..., 1] * math.sin(a)
                uz = directions[..., 0] * math.sin(a) + directions[..., 1] * math.cos(a)
                crest = t.height(px + ux * ahead, pz + uz * ahead).max(axis=0) - h0
                hidden = (crest >= HULL_MIN) & (crest <= HULL_MAX)
                # widok znad grzbietu: linia z wysokości wieży w dół do terenu dalej musi być wolna
                eye = h0 + TURRET_H
                ground = t.along(px + ux * far, pz + uz * far, far, 1e9)
                drop = (ground + TARGET_H - eye) / far          # nachylenie linii do celu
                peak = (t.height(px + ux * ahead, pz + uz * ahead) - eye) / ahead
                sees = (drop.max(axis=0) > peak.max(axis=0) + 0.002)
                votes += hidden & sees
            best = np.maximum(best, votes / 3.0)
    best[~have] = 0
    return best


def local_maxima(grid: np.ndarray, k: int, min_value: float, min_dist: int = 4) -> list[tuple[int, int, float]]:
    """k najwyższych lokalnych maksimów (wiersz, kolumna, wartość), oddalonych o ≥ min_dist komórek."""
    order = np.argsort(grid, axis=None)[::-1]
    out: list[tuple[int, int, float]] = []
    for flat in order:
        v = float(grid.flat[flat])
        if v < min_value or len(out) >= k:
            break
        r, c = divmod(int(flat), grid.shape[1])
        if all(max(abs(r - r2), abs(c - c2)) >= min_dist for r2, c2, _ in out):
            out.append((r, c, v))
    return out


def arty_reach(t: Terrain, bounds: list[float], x: float, z: float, speed: float, gravity: float,
               elevation: float = 45.0, n: int = 128, samples: int = 56) -> np.ndarray:
    """Dla arty stojącej w (x, z): 0 = poza zasięgiem, 1 = pocisk doleci, 2 = tor zasłania teren.
    Niski łuk jak w grze, z uwzględnieniem różnicy wysokości i maks. podniesienia lufy."""
    x, z = t.free_spot(x, z)
    gx, gz = cell_centers(bounds, n)
    sy = float(t.height(x, z)) + ARTY_GUN_H
    ty = t.height(gx, gz) + ARTY_AIM_H
    dx, dz = gx - x, gz - z
    d = np.maximum(np.hypot(dx, dz), 1.0)
    dy = ty - sy
    v2 = speed * speed
    disc = v2 * v2 - gravity * (gravity * d * d + 2 * dy * v2)
    tan = (v2 - np.sqrt(np.maximum(disc, 0))) / (gravity * d)
    reach = (disc >= 0) & (tan <= math.tan(math.radians(min(elevation, 89.0))))
    f = np.linspace(0.03, 0.97, samples).reshape(-1, 1, 1)
    s = d * f
    y = sy + s * tan - gravity * s * s * (1 + tan * tan) / (2 * v2)
    ground = t.along(x + dx * f, z + dz * f, s, d - s)
    clear = np.all(ground < y - 0.3, axis=0)
    out = np.zeros((n, n), np.uint8)
    out[reach & clear] = 1
    out[reach & ~clear] = 2
    return out
