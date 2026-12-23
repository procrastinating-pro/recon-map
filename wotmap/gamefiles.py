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


def _vehicle_spec(veh_xml: packed_xml.Node, shared_guns: packed_xml.Node | None, names: _Names) -> dict:
    """Parametry konfiguracji top: ostatnia wieża, najwyższy poziomem działo w niej."""
    spec: dict = {}
    turrets = veh_xml.find("turrets0")
    turret = turrets.children[-1] if turrets is not None and turrets.children else None
    if turret is None:
        return spec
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
    spec.update({
        "gun": names.get((shared or gun).text("userString"), gun.name.strip("_")),
        "range": round(shell_range(speed, gravity, max_dist, elevation)),
        "shell_speed": round(speed, 1),
        "gravity": round(gravity, 2),
        "elevation": round(elevation, 1) if elevation is not None else None,
    })
    return spec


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
        for veh in packed_xml.parse(gf.read(path)).children:
            if ":" in veh.name:  # atrybuty przestrzeni nazw (xmlns:xmlref), nie pojazdy
                continue
            key = f"{nation}:{veh.name}"
            spec = {"name": names.get(veh.text("userString"), veh.name), "class": classes.get(key)}
            level = _num(veh, "level")
            if level:
                spec["level"] = int(level)
            raw = gf.read(f"{base}/{veh.name.lower()}.xml")
            try:
                if raw:
                    spec.update(_vehicle_spec(packed_xml.parse(raw), shared_guns, names))
            except (packed_xml.PackedXmlError, ValueError, AttributeError):
                failed += 1
            specs[key] = spec
    with_range = sum(1 for s in specs.values() if "range" in s)
    log(f"Parametry pojazdów: {len(specs)} (z zasięgiem działa: {with_range}, błędy: {failed})")
    return specs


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
    (data_dir / "vehicle_classes.json").write_text(json.dumps(classes, indent=0, sort_keys=True))
    (data_dir / "vehicle_ids.json").write_text(json.dumps({str(k): v for k, v in sorted(ids.items())}, indent=0))
    log(f"Klasy pojazdów: {len(classes)}, identyfikatory: {len(ids)}")
    specs = extract_specs(gf, classes, log)
    (data_dir / "vehicle_specs.json").write_text(json.dumps(specs, ensure_ascii=False, sort_keys=True, indent=0))

    maps_dir = data_dir / "maps"
    ok = 0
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
        (mdir / "meta.json").write_text(json.dumps(meta, indent=1))
        ok += 1
    gf.close()
    log(f"Mapy: {ok}")
