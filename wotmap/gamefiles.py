"""Wyciąganie danych z plików gry (res/packages/*.pkg to zwykłe archiwa ZIP):
- klasy pojazdów z scripts/item_defs/vehicles/<nacja>/list.xml
- granice map, bazy i spawny z scripts/arena_defs/<mapa>.xml
- minimapy z spaces/<mapa>/mmap.dds (zapasowo gui/maps/icons/map/<mapa>.png)
"""

from __future__ import annotations

import io
import json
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
        self.index: dict[str, Path] = {}
        for pkg in sorted((self.res / "packages").glob("*.pkg")):
            try:
                with zipfile.ZipFile(pkg) as zf:
                    for name in zf.namelist():
                        self.index.setdefault(name.lower(), pkg)
            except zipfile.BadZipFile:
                continue

    def paths(self):
        return self.index.keys()

    def read(self, path: str) -> bytes | None:
        loose = self.res / path
        if loose.is_file():
            return loose.read_bytes()
        pkg = self.index.get(path.lower())
        if pkg is None:
            return None
        with zipfile.ZipFile(pkg) as zf:
            for info in zf.infolist():
                if info.filename.lower() == path.lower():
                    return zf.read(info)
        return None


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
    log(f"Mapy: {ok}")
