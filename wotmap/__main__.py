"""CLI: python -m wotmap {start,locate,extract,inspect,build,serve}"""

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

    p_start = sub.add_parser("start", help="zrób wszystko: znajdź grę, odśwież dane, uruchom serwer i przeglądarkę")
    p_start.add_argument("--game-dir", type=Path, default=argparse.SUPPRESS, help="katalog gry (z WorldOfTanks.exe)")
    p_start.add_argument("--port", type=int)
    p_start.add_argument("--lan", action="store_true", help="dostęp z telefonu w sieci lokalnej")
    p_start.add_argument("--no-browser", action="store_true")
    p_start.add_argument("--pause", action="store_true", help="po błędzie czekaj na Enter (skrót w menu)")
    sub.add_parser("locate", help="znajdź instalację WoT (Wine/Lutris/Steam/Bottles)")
    sub.add_parser("extract", help="wyciągnij mapy, minimapy i klasy pojazdów z plików gry")
    p_insp = sub.add_parser("inspect", help="pokaż nagłówek i typy pakietów replaya")
    p_insp.add_argument("replay", type=Path)
    p_build = sub.add_parser("build", help="zbuduj heatmapy z replayów")
    p_build.add_argument("dirs", nargs="*", type=Path,
                         help="katalogi lub pliki .wotreplay (domyślnie: archiwum + importy + replays_dirs)")
    p_build.add_argument("--append", action="store_true", help="dołóż do istniejących heatmap")
    p_build.add_argument("--check", action="store_true",
                         help="tylko sprawdź, czy heatmapy mają aktualny format (kod wyjścia 1 = przebuduj)")
    p_imp = sub.add_parser("import", help="dodaj replaye innych graczy (pliki, foldery, .zip)")
    p_imp.add_argument("paths", nargs="+", type=Path)
    p_serve = sub.add_parser("serve", help="uruchom serwer z mapą")
    p_serve.add_argument("--host", default="127.0.0.1", help="0.0.0.0 = dostęp z telefonu w LAN")
    p_serve.add_argument("--port", type=int)

    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")  # konsola Windows bez polskich znaków
    if args.cmd == "start":
        from .launcher import run
        return run(pause=args.pause, config=args.config, game_dir=args.game_dir, port=args.port,
                   lan=args.lan, browser=not args.no_browser)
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
        from .heatmap import all_replays, build, format_ok
        if args.check:
            return 0 if format_ok(cfg) else 1
        files = all_replays(cfg, args.dirs or None)
        if not files:
            print("Brak replayów (archiwum, importy i replays_dirs są puste)", file=sys.stderr)
            return 2
        print(f"Replayów do przetworzenia: {len(files)}")
        build(files, cfg, append=args.append, source="build")
        return 0

    if args.cmd == "import":
        from .importer import import_replays
        if not cfg.classes_file.exists():
            print("Brak danych z gry – najpierw uruchom program (start albo ./wot.sh)", file=sys.stderr)
            return 2
        missing = [p for p in args.paths if not p.expanduser().exists()]
        if missing:
            print("Nie ma takiej ścieżki: " + ", ".join(map(str, missing)), file=sys.stderr)
            return 2
        res = import_replays(args.paths, cfg)
        return 0 if res["new"] or res["duplicates"] else 1

    if args.cmd == "serve":
        from .server import serve
        if args.port:
            cfg.port = args.port
        serve(cfg, args.host)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
