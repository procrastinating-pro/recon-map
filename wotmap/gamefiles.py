"""Wyciąganie danych z plików gry (res/packages/*.pkg to zwykłe archiwa ZIP):
- klasy pojazdów z scripts/item_defs/vehicles/<nacja>/list.xml
- zasięg widzenia, zasięg działa i prędkość pocisku z plików pojazdów
  (scripts/item_defs/vehicles/<nacja>/<pojazd>.xml + components/guns.xml), nazwy z res/text/*.mo
- granice map, bazy i spawny z scripts/arena_defs/<mapa>.xml
- minimapy z spaces/<mapa>/mmap.dds (zapasowo gui/maps/icons/map/<mapa>.png)
"""

from __future__ import annotations

import gettext
import io
import json
import math
import re
import zipfile
from pathlib import Path

from . import packed_xml
from .classes import class_from_tags

# Zmiana tego, co wyciągamy z gry = ponowny extract (wot.sh porównuje z data/.extract_version).
EXTRACT_VERSION = 5

# Kolejność nacji w kliencie (nations.py); indeks wchodzi do compactDescr.
NATIONS = ("ussr", "germany", "usa", "china", "france", "uk", "japan", "czech", "sweden", "poland", "italy")

LIST_RE = re.compile(r"^scripts/item_defs/vehicles/([^/]+)/list\.xml$")
ARENA_RE = re.compile(r"^scripts/arena_defs/([^/_][^/]*)\.xml$")


class GameFiles:
    def __init__(self, game_dir: Path):
        self.game_dir = Path(game_dir)
        self.res = self.game_dir / "res"
        if not self.res.is_dir():
            raise FileNotFoundError(f"brak katalogu {self.res} – to nie wygląda na katalog WoT")
        self.index: dict[str, tuple[Path, str]] = {}  # ścieżka małymi literami -> (pkg, nazwa w zip)
        self._open: dict[Path, zipfile.ZipFile] = {}
        for pkg in sorted((self.res / "packages").glob("*.pkg")):
            try:
                with zipfile.ZipFile(pkg) as zf:
                    for name in zf.namelist():
                        self.index.setdefault(name.lower(), (pkg, name))
            except zipfile.BadZipFile:
                continue

    def paths(self):
        return self.index.keys()

    def read(self, path: str) -> bytes | None:
        loose = self.res / path
        if loose.is_file():
            return loose.read_bytes()
        hit = self.index.get(path.lower())
        if hit is None:
            return None
        pkg, name = hit
        if pkg not in self._open:  # otwarte archiwa trzymamy do końca extract
            self._open[pkg] = zipfile.ZipFile(pkg)
        return self._open[pkg].read(name)

    def close(self) -> None:
        for zf in self._open.values():
            zf.close()
        self._open.clear()


def _xy(value: str | None) -> list[float] | None:
    if not value:
        return None
    parts = value.split()
    if len(parts) < 2:
        return None
    return [float(parts[0]), float(parts[1])]


def _team_points(node: packed_xml.Node | None) -> dict[str, list[list[float]]]:
    out = {"1": [], "2": []}
    if node is None:
        return out
    for team in ("1", "2"):
        tnode = node.find(f"team{team}")
        if tnode is None:
            continue
        for child in tnode.children:
            pt = _xy(child.value)
            if pt:
                out[team].append(pt)
    return out


def parse_arena(root: packed_xml.Node) -> dict:
    bbox = next((n for n in root.walk() if n.name == "boundingBox"), None)
    if bbox is None:
        raise ValueError("brak boundingBox")
    bl, ur = _xy(bbox.text("bottomLeft")), _xy(bbox.text("upperRight"))
    if not bl or not ur:
        raise ValueError("niepełny boundingBox")
    # standardowa bitwa = 'ctf'; starszy format trzyma to w korzeniu
    scope = root.find("gameplayTypes/ctf") or root
    return {
        "bounds": [bl[0], bl[1], ur[0], ur[1]],  # minX, minZ, maxX, maxZ
        "bases": _team_points(scope.find("teamBasePositions")),
        "spawns": _team_points(scope.find("teamSpawnPoints")),
    }


def compact_descr(nation: str, vehicle_id: int) -> int | None:
    """compactDescr pojazdu = (id << 8) | (indeks_nacji << 4) | 1 (typ: pojazd)."""
    if nation not in NATIONS:
        return None
    return (vehicle_id << 8) | (NATIONS.index(nation) << 4) | 1


def extract_classes(gf: GameFiles, ids: dict[int, str] | None = None) -> dict[str, int]:
    classes: dict[str, int] = {}
    for path in list(gf.paths()):
        m = LIST_RE.match(path)
        if not m:
            continue
        nation = m.group(1)
        root = packed_xml.parse(gf.read(path))
        for veh in root.children:
            cls = class_from_tags(veh.text("tags", "") or "")
            if cls is not None:
                classes[f"{nation}:{veh.name}"] = cls
            vid = veh.text("id")
            if ids is not None and vid and vid.lstrip("-").isdigit():
                cd = compact_descr(nation, int(vid))
                if cd is not None:
                    ids[cd] = f"{nation}:{veh.name}"
    return classes


# ---------- parametry pojazdów ----------

def _num(node: packed_xml.Node | None, name: str) -> float | None:
    if node is None:
        return None
    v = node.text(name)
    try:
        return float(v.split()[0]) if v else None
    except ValueError:
        return None


def _elevation(gun: packed_xml.Node | None) -> float | None:
    """Maks. podniesienie lufy [°]. minPitch to "-45" albo pary "kąt_obrotu pitch …" (ujemny = w górę)."""
    v = gun.text("pitchLimits/minPitch") if gun is not None else None
    if not v:
        return None
    try:
        nums = [float(x) for x in v.split()]
    except ValueError:
        return None
    pitches = nums[1::2] if len(nums) > 1 else nums
    return -min(pitches) if pitches else None


def shell_range(speed: float, gravity: float, max_distance: float, elevation: float | None) -> float:
    """Zasięg pocisku na płaskim terenie: min(maxDistance, v²·sin(2θ)/g), θ ≤ 45°.
    Dla czołgów wychodzi maxDistance (zwykle 720 m), dla arty balistyka."""
    theta = math.radians(min(45.0, elevation if elevation is not None else 45.0))
    if gravity <= 0 or theta <= 0:
        return max_distance
    return min(max_distance, speed * speed * math.sin(2 * theta) / gravity)


class _Names:
    """Nazwy z plików lokalizacji gry (#germany_vehicles:G49_G_Panther → "G.W. Panther")."""

    def __init__(self, gf: GameFiles):
        self.gf = gf
        self.cache: dict[str, gettext.NullTranslations] = {}

    def get(self, ref: str | None, fallback: str) -> str:
        if not ref or not ref.startswith("#") or ":" not in ref:
            return fallback
        domain, key = ref[1:].split(":", 1)
        if domain not in self.cache:
            mo = self.gf.game_dir / "res" / "text" / "lc_messages" / f"{domain}.mo"
            try:
                with mo.open("rb") as f:
                    self.cache[domain] = gettext.GNUTranslations(f)
            except (OSError, gettext.error):
                self.cache[domain] = gettext.NullTranslations()
        name = self.cache[domain].gettext(key)
        return name if name != key else fallback


SHELL_KINDS = {
    "ARMOR_PIERCING": "AP", "ARMOR_PIERCING_CR": "APCR", "HOLLOW_CHARGE": "HEAT",
    "HIGH_EXPLOSIVE": "HE", "ARMOR_PIERCING_HE": "HESH",
}


def _primary_armor(part: packed_xml.Node | None) -> list[float] | None:
    """Nominalny pancerz [przód, bok, tył] w mm: primaryArmor wskazuje nazwy płyt z <armor>."""
    if part is None:
        return None
    refs = (part.text("primaryArmor") or "").split()
    armor = part.find("armor")
    if len(refs) < 3 or armor is None:
        return None
    vals = [_num(armor, r) for r in refs[:3]]
    return [round(v) for v in vals] if all(v is not None for v in vals) else None


def shell_index(shells_xml: packed_xml.Node | None) -> dict[str, dict]:
    """components/shells.xml: nazwa pocisku -> rodzaj, kaliber, obrażenia, czy premium (za złoto)."""
    out: dict[str, dict] = {}
    for sh in shells_xml.children if shells_xml is not None else []:
        kind = sh.text("kind")
        if not kind:
            continue
        out[sh.name] = {
            "kind": SHELL_KINDS.get(kind, kind),
            "caliber": _num(sh, "caliber"),
            "damage": _num(sh, "damage/armor"),
        }
    return out


def _vehicle_spec(veh_xml: packed_xml.Node, shared_guns: packed_xml.Node | None, names: _Names,
                  shells: dict[str, dict] | None = None) -> dict:
    """Parametry konfiguracji top: ostatnia wieża, najwyższy poziomem działo w niej."""
    spec: dict = {}
    shells = shells or {}
    turrets = veh_xml.find("turrets0")
    turret = turrets.children[-1] if turrets is not None and turrets.children else None
    if turret is None:
        return spec
    hull = veh_xml.find("hull")
    hp = (_num(hull, "maxHealth") or 0) + (_num(turret, "maxHealth") or 0)
    if hp:
        spec["hp"] = round(hp)
    armor = {"hull": _primary_armor(hull), "turret": _primary_armor(turret)}
    if armor["turret"] and not any(armor["turret"]):
        armor["turret"] = None  # kazamata (np. Strv 103): brak osobnej wieży
    if armor["hull"] or armor["turret"]:
        spec["armor"] = armor
    inv = veh_xml.find("invisibility")
    if inv is not None and _num(inv, "still") is not None:
        spec["camo"] = [_num(inv, "still"), _num(inv, "moving")]
    view = _num(turret, "circularVisionRadius")
    if view:
        spec["view"] = round(view)
    guns = turret.find("guns")
    best, best_level = None, -1.0
    for gun in guns.children if guns is not None else []:
        shared = shared_guns.find(gun.name) if shared_guns is not None else None
        level = _num(shared, "level") or _num(gun, "level") or 0
        if level >= best_level:
            best, best_level = (gun, shared), level
    if best is None:
        return spec
    gun, shared = best
    # pola z pliku pojazdu nadpisują wspólną definicję działa
    pick = lambda name: gun.find(name) if gun.find(name) is not None else (shared.find(name) if shared else None)
    shots = pick("shots")
    pitch_src = gun if gun.find("pitchLimits") is not None else shared
    elevation = _elevation(pitch_src)
    if shots is None or not shots.children:
        return spec
    shot = shots.children[0]  # podstawowy pocisk
    speed, gravity = _num(shot, "speed"), _num(shot, "gravity")
    max_dist = _num(shot, "maxDistance") or 720.0
    if not speed or gravity is None:
        return spec
    reload = _num(gun, "reloadTime") or _num(shared, "reloadTime")
    clip = pick("clip")
    shell_list = []
    for sh in shots.children:
        pen = [float(x) for x in (sh.text("piercingPower") or "").split()[:2] if x.replace(".", "", 1).isdigit()]
        info = shells.get(sh.name, {})
        shell_list.append({
            "kind": info.get("kind", "?"),
            "pen": [round(p) for p in (pen + pen)[:2]] if pen else None,
            "damage": round(info["damage"]) if info.get("damage") else None,
            "caliber": info.get("caliber"),
            "speed": round(_num(sh, "speed") or 0, 1),
        })
    spec.update({
        "reload": round(reload, 2) if reload else None,
        "clip": int(_num(clip, "count") or 0) if clip is not None else 0,
        "shells": shell_list,
        "gun": names.get((shared or gun).text("userString"), gun.name.strip("_")),
        "range": round(shell_range(speed, gravity, max_dist, elevation)),
        "shell_speed": round(speed, 1),
        "gravity": round(gravity, 2),
        "elevation": round(elevation, 1) if elevation is not None else None,
    })
    return spec


def vehicle_role(tags: str) -> dict:
    """Rola z <tags> w list.xml, np. role_ATSPG_sniper → {"role": "sniper"}; kołowe mają "wheeled".
    Pojazdy niskich poziomów często nie mają roli."""
    words = tags.split()
    out: dict = {}
    role = next((w for w in words if w.startswith("role_") and w.count("_") >= 2), None)
    if role:
        out["role"] = role.rsplit("_", 1)[1]
    if "wheeledVehicle" in words:
        out["wheeled"] = True
    return out


def extract_specs(gf: GameFiles, classes: dict[str, int], log=print) -> dict[str, dict]:
    names = _Names(gf)
    specs: dict[str, dict] = {}
    failed = 0
    for path in sorted(gf.paths()):
        m = LIST_RE.match(path)
        if not m:
            continue
        nation = m.group(1)
        base = f"scripts/item_defs/vehicles/{nation}"
        guns_raw = gf.read(f"{base}/components/guns.xml")
        shared_guns = packed_xml.parse(guns_raw).find("shared") if guns_raw else None
        shells_raw = gf.read(f"{base}/components/shells.xml")
        shells = shell_index(packed_xml.parse(shells_raw)) if shells_raw else {}
        for veh in packed_xml.parse(gf.read(path)).children:
            if ":" in veh.name:  # atrybuty przestrzeni nazw (xmlns:xmlref), nie pojazdy
                continue
            key = f"{nation}:{veh.name}"
            spec = {"name": names.get(veh.text("userString"), veh.name), "class": classes.get(key),
                    **vehicle_role(veh.text("tags", "") or "")}
            level = _num(veh, "level")
            if level:
                spec["level"] = int(level)
            raw = gf.read(f"{base}/{veh.name.lower()}.xml")
            try:
                if raw:
                    spec.update(_vehicle_spec(packed_xml.parse(raw), shared_guns, names, shells))
            except (packed_xml.PackedXmlError, ValueError, AttributeError):
                failed += 1
            specs[key] = spec
    with_range = sum(1 for s in specs.values() if "range" in s)
    log(f"Parametry pojazdów: {len(specs)} (z zasięgiem działa: {with_range}, błędy: {failed})")
    return specs


# ---------- teren ----------

TERRAIN_BORDER = 2   # kafel ma n+1 próbek na 100 m (n = 32 albo 64) + 2 próbki obramowania z każdej strony


def _chunk_heights(raw: bytes):
    """terrain2/heights z kafla .cdata_processed: nagłówek 'hmp\0' + PNG RGBA = int32 mm."""
    import numpy as np
    from PIL import Image

    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        data = z.read("terrain2/heights")
    if data[:3] != b"hmp":
        raise ValueError("nieznany format wysokości")
    png = data.index(b"\x89PNG")
    a = np.array(Image.open(io.BytesIO(data[png:])))
    if a.ndim != 3 or a.shape[2] != 4:
        raise ValueError("nieoczekiwany PNG wysokości")
    return np.ascontiguousarray(a).view("<i4").reshape(a.shape[:2]).astype(np.float32) / 1000.0


def extract_terrain(gf: GameFiles, map_name: str, bounds: list[float], margin: float = 30.0):
    """Mapa wysokości obszaru gry: (h[wiersz=z rosnąco, kolumna=x], x0, z0, krok) albo None.
    Kafel (X, Z) obejmuje x ∈ [100·X, 100·X+100], z analogicznie; nazwa pliku to XXXXZZZZ (hex int16)."""
    import numpy as np

    min_x, min_z, max_x, max_z = (b - margin if i < 2 else b + margin for i, b in enumerate(bounds))
    cx0, cx1 = math.floor(min_x / 100), math.ceil(max_x / 100) - 1
    cz0, cz1 = math.floor(min_z / 100), math.ceil(max_z / 100) - 1
    chunks = {}
    for cx in range(cx0, cx1 + 1):
        for cz in range(cz0, cz1 + 1):
            raw = gf.read(f"spaces/{map_name}/{cx & 0xFFFF:04x}{cz & 0xFFFF:04x}o.cdata_processed")
            if not raw:
                continue
            try:
                chunks[(cx, cz)] = _chunk_heights(raw)
            except (ValueError, KeyError, zipfile.BadZipFile, OSError):
                continue
    if not chunks:
        return None
    # rozdzielczość: najczęstszy rozmiar kafla (37 → co 3,125 m, 69 → co 1,5625 m)
    sizes = [a.shape[0] for a in chunks.values() if a.shape[0] == a.shape[1]]
    n = max(set(sizes), key=sizes.count) - 2 * TERRAIN_BORDER - 1
    b = TERRAIN_BORDER
    h = np.full(((cz1 - cz0 + 1) * n + 1, (cx1 - cx0 + 1) * n + 1), np.nan, np.float32)
    for (cx, cz), a in chunks.items():
        if a.shape != (n + 2 * b + 1, n + 2 * b + 1):
            continue
        r, c = (cz - cz0) * n, (cx - cx0) * n
        h[r : r + n + 1, c : c + n + 1] = a[b : b + n + 1, b : b + n + 1]  # wiersz = z rosnąco, kolumna = x
    if np.isnan(h).all():
        return None
    if np.isnan(h).any():
        h = np.where(np.isnan(h), np.nanmin(h), h)
    return h, cx0 * 100.0, cz0 * 100.0, 100.0 / n


# ---------- obiekty statyczne (budynki, skały) z space.bin ----------
#
# space.bin: "BWTB", u32 wersja, …, u32 liczba sekcji @0x14, od 0x18 wpisy po 24 B
# (nazwa 4 B, u32 wersja, u64 offset, u64 długość). Sekcje to ciągi tablic: u32 rozmiar
# elementu, u32 liczba, dane. Używamy (sprawdzone na kliencie 2.4):
#   BSMI[0] macierze 4×4 instancji (wiersz 3 = położenie), BSMI[3] u32 indeks modelu w BSMO,
#   BSMO[4] bbox modelu (min xyz, max xyz), BSMO[0] → BSMO[8] → BSMO[9]: zakres LOD → renderów,
#   render[4] / render[5] = klucze nazw w BWST (ścieżki .primitives, np. content/Buildings/…).

ROCK_WORDS = ("rock", "cliff", "stone", "boulder")
WALL_WORDS = ("stone", "wall", "concrete", "brick")
# Puste w środku: dachy hal, wnętrza i zawalone kamienice. Prostopadłościan wokół nich zasłania
# miejsca, przez które czołgi w replayach normalnie jeżdżą.
HOLLOW_WORDS = ("roof", "interior", "indoor", "028_coverright_crash")
HANGING_M = 2.0      # [m] bryła zaczynająca się wyżej nad gruntem (dach, piętro, suwnica) nie zasłania widoku z czołgu
OBSTACLE_STEP = 1.0  # [m] siatka przeszkód; na siatce terenu (do 3 m) budynki rosły w stronę ulic


def _sections(b: bytes) -> dict[str, tuple[int, int]]:
    import struct

    if b[:4] != b"BWTB":
        raise ValueError("space.bin: zły nagłówek")
    n = struct.unpack_from("<I", b, 0x14)[0]
    out = {}
    for i in range(n):
        name, _v, off, ln = struct.unpack_from("<4sIQQ", b, 0x18 + i * 24)
        out[name.decode("latin1")] = (off, ln)
    return out


def _tables(b: bytes, sec: tuple[int, int]) -> list[tuple[int, int, int]]:
    import struct

    off, ln = sec
    p, out = off, []
    while p + 8 <= off + ln:
        esz, cnt = struct.unpack_from("<II", b, p)
        if esz * cnt > off + ln - p - 8:
            break
        out.append((esz, cnt, p + 8))
        p += 8 + esz * cnt
    return out


def _strings(b: bytes, sec: tuple[int, int]) -> dict[int, str]:
    import struct
    import numpy as np

    off, _ = sec
    esz, cnt = struct.unpack_from("<II", b, off)
    ents = np.frombuffer(b, dtype="<u4", count=cnt * (esz // 4), offset=off + 8).reshape(cnt, esz // 4)
    base = off + 8 + esz * cnt + 4
    return {int(k): b[base + o : base + o + n].decode("utf8", "replace") for k, o, n in ents[:, :3]}


ROCK_SHRINK = 0.55   # skała to bryła nieregularna: podstawa z bbox mocno ją przeszacowuje


def _keep_model(name: str, size) -> str | None:
    """Rodzaj przeszkody: "b" (bryła prostopadła: budynek, mur, wagon, bunkier), "r" (skała), None = pomiń.
    Bez płotów, lamp i drobiazgów."""
    low = name.lower()
    w, h, d = float(size[0]), float(size[1]), float(size[2])
    if h < 2.0 or min(w, d) < 1.5 or w * d < 6:
        return None
    parts = low.split("/")
    cat = parts[1] if len(parts) > 2 and parts[0] == "content" else ""
    if cat == "buildings":
        return None if any(k in low for k in HOLLOW_WORDS) else "b"
    if cat == "environment":
        # skały pomijamy: wzgórza są już w mapie wysokości, a prostopadłościan wokół
        # nieregularnej bryły zasłaniałby dużo więcej niż w grze
        return None
    if cat == "gatesandfences":
        return "b" if any(k in low for k in WALL_WORDS) else None
    if cat in ("militaryenvironment", "railway"):
        return "b" if h >= 2.5 else None
    return None


def extract_obstacles(gf: GameFiles, map_name: str, h, x0: float, z0: float, step: float):
    """Wysokość wierzchu przeszkód [m n.p.m.] na siatce terenu zagęszczonej do OBSTACLE_STEP;
    NaN = brak przeszkody. h = wysokości gruntu."""
    import numpy as np
    from PIL import Image, ImageDraw
    from .terrain import Terrain

    ground = Terrain(h, x0, z0, step)
    dense = math.ceil(step / OBSTACLE_STEP)
    step /= dense
    shape = [(n - 1) * dense + 1 for n in h.shape]
    b = gf.read(f"spaces/{map_name}/space.bin")
    if not b:
        return None
    sec = _sections(b)
    if not all(k in sec for k in ("BSMI", "BSMO", "BWST")):
        return None
    names = _strings(b, sec["BWST"])
    mo = _tables(b, sec["BSMO"])
    mi = _tables(b, sec["BSMI"])
    arr = lambda t, dt="<u4": np.frombuffer(b, dtype=dt, count=t[1] * (t[0] // 4), offset=t[2]).reshape(t[1], t[0] // 4)
    if len(mo) < 10 or len(mi) < 4 or mo[4][0] != 24 or mi[0][0] != 64 or mi[3][0] != 8:
        raise ValueError("space.bin: nieznany układ tablic BSMI/BSMO")
    lods, bbox, lod_ren, ren = arr(mo[0]), arr(mo[4], "<f4"), arr(mo[8]), arr(mo[9])
    mats = np.frombuffer(b, dtype="<f4", count=mi[0][1] * 16, offset=mi[0][2]).reshape(-1, 4, 4)
    model_of = arr(mi[3])[:, 0]

    keep: list[str | None] = [None] * len(bbox)
    for m in range(len(bbox)):
        try:
            r0 = lod_ren[lods[m][0]][0]
            name = names.get(int(ren[r0][4])) or names.get(int(ren[r0][5])) or ""
        except IndexError:
            continue
        keep[m] = _keep_model(name, bbox[m][3:] - bbox[m][:3])

    polys = []
    for k, m in enumerate(model_of):
        if m >= len(bbox) or not keep[m]:
            continue
        lo, hi = bbox[m][:3].copy(), bbox[m][3:].copy()
        if keep[m] == "r":
            c, half = (lo + hi) / 2, (hi - lo) / 2 * ROCK_SHRINK
            lo[[0, 2]], hi[[0, 2]] = (c - half)[[0, 2]], (c + half)[[0, 2]]
        corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        world = corners @ mats[k][:3, :3] + mats[k][3, :3]
        top = float(world[:, 1].max())
        foot = world[[0, 1, 5, 4]][:, [0, 2]]  # dolne narożniki (indeks = 4·x + 2·y + z, y = lo), po obwodzie
        at = np.vstack([foot, foot.mean(axis=0)])
        if float(world[:, 1].min()) - float(ground.height(at[:, 0], at[:, 1]).max()) > HANGING_M:
            continue
        # siatka terenu: kolumna = x, wiersz = z rosnąco
        pts = [((x - x0) / step, (z - z0) / step) for x, z in foot]
        polys.append((top, pts))
    if not polys:
        return None
    img = Image.new("F", (shape[1], shape[0]), float("nan"))
    draw = ImageDraw.Draw(img)
    for top, pts in sorted(polys, key=lambda p: p[0]):  # wyższe nadpisują niższe = maksimum
        draw.polygon(pts, fill=top)
    return np.array(img, np.float32), len(polys)


def extract_minimap(gf: GameFiles, map_name: str, out: Path) -> bool:
    from PIL import Image

    for path in (f"spaces/{map_name}/mmap.dds", f"gui/maps/icons/map/{map_name}.png"):
        data = gf.read(path)
        if not data:
            continue
        try:
            Image.open(io.BytesIO(data)).convert("RGB").save(out)
            return True
        except OSError:
            continue
    return False


def extract_all(game_dir: Path, data_dir: Path, log=print) -> None:
    gf = GameFiles(game_dir)
    log(f"Zindeksowano {len(gf.index)} plików z {gf.res / 'packages'}")

    ids: dict[int, str] = {}
    classes = extract_classes(gf, ids)
    if not classes:
        log("UWAGA: nie znaleziono list.xml – klasy pojazdów nieznane")
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "vehicle_classes.json").write_text(json.dumps(classes, indent=0, sort_keys=True), encoding="utf-8")
    (data_dir / "vehicle_ids.json").write_text(json.dumps({str(k): v for k, v in sorted(ids.items())}, indent=0), encoding="utf-8")
    log(f"Klasy pojazdów: {len(classes)}, identyfikatory: {len(ids)}")
    specs = extract_specs(gf, classes, log)
    (data_dir / "vehicle_specs.json").write_text(json.dumps(specs, ensure_ascii=False, sort_keys=True, indent=0), encoding="utf-8")

    maps_dir = data_dir / "maps"
    ok = terrains = 0
    for path in sorted(gf.paths()):
        m = ARENA_RE.match(path)
        if not m:
            continue
        name = m.group(1)
        try:
            meta = parse_arena(packed_xml.parse(gf.read(path)))
        except (ValueError, packed_xml.PackedXmlError) as exc:
            log(f"  pomijam {name}: {exc}")
            continue
        mdir = maps_dir / name
        mdir.mkdir(parents=True, exist_ok=True)
        meta["name"] = name
        meta["has_minimap"] = extract_minimap(gf, name, mdir / "minimap.png")
        terrain = extract_terrain(gf, name, meta["bounds"])
        meta["has_terrain"] = terrain is not None
        if terrain is not None:
            import numpy as np
            h, x0, z0, step = terrain
            # decymetry w int16 (±3276 m, dokładność 10 cm): 2× mniej miejsca niż float32
            to_dm = lambda a: np.clip(np.round(np.nan_to_num(a, nan=-3276.7) * 10), -32767, 32767).astype(np.int16)
            extra = {}
            try:
                obs = extract_obstacles(gf, name, h, x0, z0, step)
            except (ValueError, IndexError, KeyError) as exc:
                log(f"  {name}: budynki pominięte ({exc})")
                obs = None
            if obs is not None:
                extra["obj_dm"] = to_dm(obs[0])
                meta["obstacles"] = obs[1]
            np.savez_compressed(mdir / "terrain.npz", h_dm=to_dm(h), origin=np.array([x0, z0, step]), **extra)
            terrains += 1
        (mdir / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
        ok += 1
    gf.close()
    (data_dir / ".extract_version").write_text(str(EXTRACT_VERSION), encoding="utf-8")
    log(f"Mapy: {ok}, z ukształtowaniem terenu: {terrains}")
