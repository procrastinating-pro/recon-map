"""Automatyczna aktualizacja heatmap po każdej bitwie.

Po powrocie do garażu (sygnał z LiveWatcher) oraz co minutę na wszelki wypadek:
1. kopiuje nowe replaye z <game_dir>/replays do data/replays_archive/
   (nazwa = pierwsze 16 znaków md5, tak samo jak w wot.sh, więc bez duplikatów),
2. dokłada tylko te nowe bitwy do heatmap ich map (append),
3. podbija `version`, po czym strona sama przeładowuje widok.

Każdy build (też `./wot.sh import` z terminala) zapisuje data/.last_build;
serwer patrzy na ten plik, więc import działa bez restartu. Tak samo `extract`
zapisuje data/.extract_version, po czym serwer wczytuje nowe pojazdy i teren.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import threading
import time
from pathlib import Path

from .config import Config
from .heatmap import build
from .replay import ReplayError, read_header

SETTLE_S = 3.0      # plik replaya musi być niezmieniony tak długo (gra mogła jeszcze pisać)
FALLBACK_S = 60.0   # dodatkowe sprawdzenie, nawet bez sygnału końca bitwy
STAMP_POLL_S = 5.0  # jak często sprawdzamy, czy ktoś inny (import) przebudował heatmapy


def file_md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class AutoUpdater(threading.Thread):
    def __init__(self, cfg: Config, on_update=None, log=print, on_extract=None):
        super().__init__(daemon=True)
        self.cfg = cfg
        self.archive = cfg.archive_dir
        self.on_update = on_update
        self.on_extract = on_extract
        self.log = log
        self.version = 0
        self.last: dict = {}
        self._wake = threading.Event()
        self._seen: dict[Path, tuple[float, int]] = {}  # plik -> (mtime, rozmiar) już obsłużony
        self._lock = threading.Lock()
        self._stamp = self._mtime(cfg.build_stamp)
        self._extract_stamp = self._mtime(cfg.extract_stamp)

    @staticmethod
    def _mtime(path: Path) -> float:
        try:
            return path.stat().st_mtime
        except FileNotFoundError:
            return 0.0

    def poll_stamp(self) -> bool:
        """Dane zmieniły się na dysku (nasz build, import albo extract) → odśwież serwer i stronę."""
        built, extracted = self._mtime(self.cfg.build_stamp), self._mtime(self.cfg.extract_stamp)
        new_build, new_extract = built != self._stamp, extracted != self._extract_stamp
        if not new_build and not new_extract:
            return False
        if new_extract:
            if self.on_extract:
                self.on_extract()  # wyjątek = spróbujemy ponownie przy następnym sprawdzeniu
            self._extract_stamp = extracted
        self._stamp = built
        info = {"source": "extract"}
        if new_build:
            try:
                info = json.loads(self.cfg.build_stamp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                info = {}
        self.last = {"time": info.get("time", time.time()), "battles": info.get("battles", 0),
                     "maps": info.get("maps", []), "source": info.get("source", "")}
        if self.on_update:
            self.on_update()
        self.version += 1  # dopiero teraz: strona nie może dostać nowej wersji ze starymi danymi
        return True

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

    def archive_new(self) -> list[Path]:
        """Tylko archiwizacja (przed pełną przebudową)."""
        with self._lock:
            return self._new_replays()[0]

    # ---------- aktualizacja ----------

    def check(self) -> list[Path]:
        with self._lock:
            new, pending = self._new_replays()
            if pending:
                self._wake.set()
            if not new:
                return []
            if not self.cfg.classes_file.exists():
                self.log("auto-update: brak danych z gry (uruchom program od nowa)")
                return []
            build(new, self.cfg, append=True, log=lambda m: self.log(f"auto-update: {m}"), source="battle")
            self.poll_stamp()
            return new

    def run(self) -> None:
        # przy starcie serwera: jednorazowo zapamiętaj stan (wot.sh już zrobił pełny build),
        # potem obsługuj tylko to, co pojawi się później
        try:
            self.check()
        except Exception as exc:
            self.log(f"auto-update: błąd: {exc}")
        last_scan = time.monotonic()
        while True:
            fired = self._wake.wait(STAMP_POLL_S)
            self._wake.clear()
            try:
                if fired or time.monotonic() - last_scan >= FALLBACK_S:
                    if fired:
                        time.sleep(SETTLE_S)
                    last_scan = time.monotonic()
                    self.check()
                if self.poll_stamp():
                    self.log(f"dane przeładowane ({self.last.get('battles', 0)} bitew, "
                             f"{self.last.get('source') or 'build'})")
            except Exception as exc:  # wątek nie może umrzeć po cichu
                self.log(f"auto-update: błąd: {exc}")
