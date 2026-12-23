"""CLI: python -m wotmap {locate,extract,inspect,build,serve}"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import config as config_mod


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="wotmap", description="Heatmapy pozycji WoT dla każdej klasy czołgów")
    ap.add_argument("--config", type=Path, help="ścieżka do config.toml")
    ap.add_argument("--game-dir", type=Path, help="katalog gry (z WorldOfTanks.exe)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("locate", help="znajdź instalację WoT (Wine/Lutris/Steam/Bottles)")
    sub.add_parser("extract", help="wyciągnij mapy, minimapy i klasy pojazdów z plików gry")
    p_insp = sub.add_parser("inspect", help="pokaż nagłówek i typy pakietów replaya")
    p_insp.add_argument("replay", type=Path)
    p_build = sub.add_parser("build", help="zbuduj heatmapy z replayów")
    p_build.add_argument("dirs", nargs="*", type=Path, help="katalogi lub pliki .wotreplay")
    p_build.add_argument("--append", action="store_true", help="dołóż do istniejących heatmap")
    p_serve = sub.add_parser("serve", help="uruchom serwer z mapą")
    p_serve.add_argument("--host", default="127.0.0.1", help="0.0.0.0 = dostęp z telefonu w LAN")
    p_serve.add_argument("--port", type=int)

    args = ap.parse_args(argv)
    cfg = config_mod.load(args.config)
    if args.game_dir:
        cfg.game_dir = args.game_dir.expanduser()

    if args.cmd == "locate":
        found = config_mod.locate_game_dirs()
        if not found:
            print("Nie znaleziono WorldOfTanks.exe. Podaj ścieżkę ręcznie w config.toml (game_dir).")
            return 1
        for d in found:
            print(d)
        return 0

    if args.cmd == "extract":
        if not cfg.game_dir:
            print("Ustaw game_dir w config.toml albo podaj --game-dir", file=sys.stderr)
            return 2
        from .gamefiles import extract_all
        extract_all(cfg.game_dir, cfg.data_dir)
        return 0

    if args.cmd == "inspect":
        from .replay import ReplayError, iter_positions, packet_histogram, read_header
        r = read_header(args.replay)
        print(f"Mapa: {r.map_name} ({r.map_display_name})  gracz: {r.player_name}  "
              f"drużyna: {r.player_team}  pojazd: {r.player_vehicle_type}")
        print(f"Bloki JSON: {len(r.blocks)}  pojazdów w nagłówku: {len(r.vehicles)}")
        print("Klucze nagłówka:", ", ".join(sorted(r.header)))
        try:
            hist = packet_histogram(r)
        except ReplayError as exc:
            print(f"Pakiety: {exc}")
            return 1
        print("Typy pakietów (typ: liczba):")
        for ptype, n in hist.most_common(25):
            print(f"  {ptype:#06x}: {n}")
        pos = list(iter_positions(r, cfg.position_packet, cfg.position_offset))
        known = sum(1 for _, vid, *_ in pos if vid in r.vehicles)
        print(f"Pozycje (typ {cfg.position_packet:#x}, offset {cfg.position_offset}): "
              f"{len(pos)}, z rozpoznanym pojazdem: {known}")
        for clock, vid, x, y, z in pos[:5]:
            print(f"  t={clock:7.2f} vid={vid} x={x:8.1f} y={y:6.1f} z={z:8.1f}")
        if pos and not known:
            print("Pozycje są, ale ID pojazdów nie pasują: offset jest pewnie zły.")
        return 0

    if args.cmd == "build":
        from .heatmap import build
        sources = args.dirs or cfg.replays_dirs or ([cfg.live_replays_dir] if cfg.live_replays_dir else [])
        if not sources:
            print("Podaj katalog z replayami albo ustaw replays_dirs / game_dir w config.toml", file=sys.stderr)
            return 2
        files: list[Path] = []
        for src in sources:
            src = src.expanduser()
            if src.is_file():
                files.append(src)
            else:
                files += [f for f in src.rglob("*.wotreplay") if f.name != "temp.wotreplay"]
        print(f"Replayów do przetworzenia: {len(files)}")
        build(sorted(files), cfg, append=args.append)
        return 0

    if args.cmd == "serve":
        from .server import serve
        if args.port:
            cfg.port = args.port
        serve(cfg, args.host)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
