"""Automatyczna aktualizacja heatmap po każdej bitwie.

Po powrocie do garażu (sygnał z LiveWatcher) oraz co minutę na wszelki wypadek:
1. kopiuje nowe replaye z <game_dir>/replays do data/replays_archive/
   (nazwa = pierwsze 16 znaków md5, tak samo jak w wot.sh, więc bez duplikatów),
2. dokłada tylko te nowe bitwy do heatmap ich map (append),
3. podbija `version`, po czym strona sama przeładowuje widok.
"""

from __future__ import annotations

import hashlib
import shutil
import threading
import time
from pathlib import Path

from .config import Config
from .heatmap import build
from .replay import ReplayError, read_header

SETTLE_S = 3.0      # plik replaya musi być niezmieniony tak długo (gra mogła jeszcze pisać)
FALLBACK_S = 60.0   # dodatkowe sprawdzenie, nawet bez sygnału końca bitwy


def file_md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class AutoUpdater(threading.Thread):
    def __init__(self, cfg: Config, on_update=None, log=print):
        super().__init__(daemon=True)
        self.cfg = cfg
        self.archive = cfg.data_dir / "replays_archive"
        self.on_update = on_update
        self.log = log
        self.version = 0
        self.last: dict = {}
        self._wake = threading.Event()
        self._seen: dict[Path, tuple[float, int]] = {}  # plik -> (mtime, rozmiar) już obsłużony
        self._lock = threading.Lock()

    def notify_battle_end(self) -> None:
        self._wake.set()

    # ---------- archiwizacja ----------

    def _new_replays(self) -> tuple[list[Path], bool]:
        """Zwraca (nowe pliki w archiwum, czy coś jeszcze się zapisuje)."""
        src = self.cfg.live_replays_dir
        if src is None or not src.is_dir():
            return [], False
        self.archive.mkdir(parents=True, exist_ok=True)
        new, pending = [], False
        now = time.time()
        for path in src.glob("*.wotreplay"):
            if path.name == "temp.wotreplay":
                continue
            try:
                st = path.stat()
            except FileNotFoundError:
                continue
            sig = (st.st_mtime, st.st_size)
            if self._seen.get(path) == sig:
                continue
            if now - st.st_mtime < SETTLE_S:
                pending = True  # gra właśnie zapisuje – wrócimy za chwilę
                continue
            try:
                read_header(path)  # pomijamy uszkodzone/urwane pliki
            except (ReplayError, OSError):
                self._seen[path] = sig
                continue
            dest = self.archive / f"{file_md5(path)[:16]}.wotreplay"
            if not dest.exists():
                shutil.copy2(path, dest)
                new.append(dest)
            self._seen[path] = sig
        return new, pending

    # ---------- aktualizacja ----------

    def check(self) -> list[Path]:
        with self._lock:
            new, pending = self._new_replays()
            if pending:
                self._wake.set()
            if not new:
                return []
            if not self.cfg.classes_file.exists():
                self.log("auto-update: brak danych z gry (uruchom ./wot.sh update)")
                return []
            maps = []
            for f in new:
                try:
                    maps.append(read_header(f).map_display_name)
                except ReplayError:
                    pass
            build(new, self.cfg, append=True, log=lambda m: self.log(f"auto-update: {m}"))
            (self.cfg.data_dir / ".last_build").touch()
            self.version += 1
            self.last = {"time": time.time(), "battles": len(new), "maps": maps}
            if self.on_update:
                self.on_update()
            return new

    def run(self) -> None:
        # przy starcie serwera: jednorazowo zapamiętaj stan (wot.sh już zrobił pełny build),
        # potem obsługuj tylko to, co pojawi się później
        try:
            self.check()
        except Exception as exc:
            self.log(f"auto-update: błąd: {exc}")
        while True:
            fired = self._wake.wait(FALLBACK_S)
            self._wake.clear()
            if fired:
                time.sleep(SETTLE_S)
            try:
                self.check()
            except Exception as exc:  # wątek nie może umrzeć po cichu
                self.log(f"auto-update: błąd: {exc}")
