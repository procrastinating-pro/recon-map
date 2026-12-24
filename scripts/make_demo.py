"""Generuje syntetyczną mapę "demo" z ~40 bitwami, żeby obejrzeć UI bez gry.

    python scripts/make_demo.py && python -m wotmap --config data-demo/config.toml serve
Wszystko trafia do data-demo/ (z własnym config.toml), więc prawdziwe data/ zostaje nietknięte.
Dane są losowe – nic nie mówią o prawdziwych mapach."""

import json
import random
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image, ImageDraw, ImageFilter  # noqa: E402

from tests.fakes import position_packet, write_replay  # noqa: E402
from wotmap.config import PROJECT_DIR, load  # noqa: E402
from wotmap.heatmap import build  # noqa: E402

DEMO_DIR = PROJECT_DIR / "data-demo"
DEMO_PORT = 8766  # inny niż domyślny: zwykły serwer może działać obok

CLS = {"demo:LT": 0, "demo:MT": 1, "demo:HT": 2, "demo:TD": 3, "demo:SPG": 4}
# punkty "zainteresowania" dla drużyny 1 (spawn na południowym zachodzie); drużyna 2 = lustro
HOTSPOTS = {0: [(-50, -150), (150, -250)], 1: [(-250, 100), (-150, 0)], 2: [(250, -100), (300, 50)],
            3: [(-200, -250), (100, -350)], 4: [(-420, -430), (-380, -300)]}
LINEUP = [0, 1, 1, 1, 2, 2, 2, 3, 3, 4]  # skład 10 pojazdów


def main():
    DEMO_DIR.mkdir(exist_ok=True)
    demo_config = DEMO_DIR / "config.toml"
    demo_config.write_text(f'data_dir = "{DEMO_DIR.name}"\nport = {DEMO_PORT}\n', encoding="utf-8")
    cfg = load(demo_config)
    rng = random.Random(7)
    mdir = cfg.maps_dir / "demo"
    mdir.mkdir(parents=True, exist_ok=True)
    meta = {"name": "demo", "bounds": [-500, -500, 500, 500], "has_minimap": True,
            "bases": {"1": [[-350, -350]], "2": [[350, 350]]},
            "spawns": {"1": [[-380, -350], [-350, -390]], "2": [[380, 350], [350, 390]]}}
    (mdir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    img = Image.new("RGB", (512, 512), (58, 74, 52))
    d = ImageDraw.Draw(img)
    for _ in range(60):
        x, y, r = rng.randint(0, 512), rng.randint(0, 512), rng.randint(10, 40)
        d.ellipse((x - r, y - r, x + r, y + r), fill=(rng.randint(40, 90), rng.randint(70, 110), 50))
    d.line((0, 300, 512, 220), fill=(90, 110, 140), width=18)
    img.filter(ImageFilter.GaussianBlur(4)).save(mdir / "minimap.png")
    cfg.classes_file.write_text(json.dumps(CLS), encoding="utf-8")

    tmp = Path(tempfile.mkdtemp())
    files = []
    for b in range(40):
        vehicles, packets = {}, []
        for team in (1, 2):
            for i, cls in enumerate(LINEUP):
                vid = team * 100 + i
                vehicles[str(vid)] = {"name": f"p{vid}", "team": team, "vehicleType": list(CLS)[cls]}
                hx, hz = rng.choice(HOTSPOTS[cls])
                sign = 1 if team == 1 else -1
                hx, hz = sign * (hx + rng.gauss(0, 25)), sign * (hz + rng.gauss(0, 25))
                sx, sz = sign * -370, sign * -370
                die = rng.randint(150, 700)
                for t in range(min(die, 600)):
                    a = min(1, max(0, (t - 30) / 90))
                    x, z = sx + (hx - sx) * a, sz + (hz - sz) * a
                    if t > 300:  # druga pozycja w późnej fazie
                        x, z = x * 0.6, z * 0.6
                    packets.append(position_packet(t + 0.1, vid, x + rng.gauss(0, 0.5), z + rng.gauss(0, 0.5)))
                vehicles[str(vid)]["_alive"] = die >= 600
        results = [{}, {k: {"isAlive": v.pop("_alive")} for k, v in vehicles.items()}]
        header = {"mapName": "demo", "mapDisplayName": "Demo (dane losowe)", "playerName": f"p{100 if b % 2 else 200}",
                  "vehicles": vehicles, "dateTime": f"{b}"}
        files.append(write_replay(tmp / f"{b}.wotreplay", header, packets, results))
    build(files, cfg)


if __name__ == "__main__":
    main()
