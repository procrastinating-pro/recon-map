"""Import replayów innych graczy (np. pobranych ręcznie z wotreplays).

Każdy plik jest sprawdzany: musi mieć nagłówek, pozycje w formacie, który rozumiemy
(ta sama wersja pakietów co Twój klient) i co najmniej kilka pojazdów. Kopie trafiają do
data/replays_import/<md5[:16]>.wotreplay, więc ten sam replay nigdy nie liczy się dwa razy,
także jeśli jest już w archiwum Twoich bitew. Na koniec nowe bitwy są dokładane do heatmap.
Działający serwer sam to zauważy i odświeży stronę.
"""

from __future__ import annotations

import hashlib
import zipfile
from collections import Counter
from pathlib import Path

from .config import Config
from .heatmap import all_replays, build, format_ok, other_mode
from .replay import Replay, ReplayError, iter_positions, read_header

MIN_VEHICLES = 10        # mniejsze bitwy (trening, Onslaught 7v7) nie pasują do heatmap
MIN_KNOWN_SHARE = 0.5    # tyle pakietów pozycji musi mieć ID pojazdu z nagłówka


def check_replay(path: Path, cfg: Config) -> tuple[Replay | None, str | None]:
    """(replay, None) jeśli nadaje się do heatmap, inaczej (None, powód)."""
    try:
        r = read_header(path)
    except ReplayError as exc:
        return None, str(exc)
    if not r.map_name:
        return None, "brak nazwy mapy"
    if mode := other_mode(r):
        return None, f"inny tryb bitwy ({mode})"
    if len(r.vehicles) < MIN_VEHICLES:
        return None, f"za mało pojazdów ({len(r.vehicles)})"
    known = total = 0
    try:
        for _clock, vid, *_ in iter_positions(r, cfg.position_packet, cfg.position_offset):
            total += 1
            known += vid in r.vehicles
            if total >= 2000:
                break
    except ReplayError as exc:
        return None, str(exc)
    if total < 100 or known / total < MIN_KNOWN_SHARE:
        ver = r.header.get("clientVersionFromExe", "?")
        return None, f"nieobsługiwany format pakietów (wersja gry {ver})"
    return r, None


def _sources(paths: list[Path]):
    """(nazwa, bajty) dla każdego .wotreplay w plikach, folderach i archiwach .zip."""
    for p in paths:
        p = p.expanduser()
        if p.is_dir():
            yield from _sources(sorted(x for x in p.rglob("*") if x.suffix.lower() in (".wotreplay", ".zip")))
        elif p.suffix.lower() == ".zip":
            try:
                with zipfile.ZipFile(p) as z:
                    for info in z.infolist():
                        if info.filename.lower().endswith(".wotreplay") and info.file_size < 64 << 20:
                            yield f"{p.name}:{info.filename}", z.read(info)
            except zipfile.BadZipFile:
                yield p.name, b""
        elif p.suffix.lower() == ".wotreplay" and p.name != "temp.wotreplay":
            yield p.name, p.read_bytes()


def import_replays(paths: list[Path], cfg: Config, log=print) -> dict:
    dest_dir = cfg.import_dir
    dest_dir.mkdir(parents=True, exist_ok=True)
    have = {f.stem for d in (cfg.import_dir, cfg.archive_dir) if d.is_dir() for f in d.glob("*.wotreplay")}
    new: list[Path] = []
    dupes = 0
    rejected: Counter = Counter()
    for name, data in _sources(paths):
        digest = hashlib.md5(data).hexdigest()[:16]
        if digest in have:
            dupes += 1
            continue
        dest = dest_dir / f"{digest}.wotreplay"
        tmp = dest.with_suffix(".tmp")
        tmp.write_bytes(data)
        _, reason = check_replay(tmp, cfg)
        if reason:
            tmp.unlink()
            rejected[reason.split(":")[-1].strip()] += 1
            log(f"  odrzucam {name}: {reason}")
            continue
        tmp.rename(dest)
        have.add(digest)
        new.append(dest)

    log(f"Nowe replaye: {len(new)}, już były: {dupes}, odrzucone: {sum(rejected.values())}")
    for reason, n in rejected.most_common(5):
        log(f"  {n}× {reason}")
    summary = {"new": len(new), "duplicates": dupes, "rejected": sum(rejected.values())}
    if new and not format_ok(cfg):
        log("Heatmapy mają stary format – przebudowuję wszystko…")
        summary["build"] = build(all_replays(cfg), cfg, log=log, source="import")
    elif new:
        log("Dokładam do heatmap…")
        summary["build"] = build(new, cfg, append=True, log=log, source="import")
    return summary
