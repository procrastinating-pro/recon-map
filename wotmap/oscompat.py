"""Różnice między Linuksem a Windowsem: blokada pliku, podmiana pliku i czytanie plików gry."""

from __future__ import annotations

import os
import time
from pathlib import Path

if os.name == "nt":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                 wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    _k32.CreateFileW.restype = wintypes.HANDLE
    _GENERIC_READ = 0x80000000
    _SHARE_ALL = 0x1 | 0x2 | 0x4      # odczyt, zapis i USUWANIE przez inne procesy
    _OPEN_EXISTING = 3
    _INVALID = wintypes.HANDLE(-1).value

    def open_shared(path: Path):
        """Zwykłe open() na Windowsie blokuje usunięcie i zmianę nazwy pliku. Gra robi to
        z temp.wotreplay po bitwie, więc jej pliki otwieramy z FILE_SHARE_DELETE."""
        h = _k32.CreateFileW(str(path), _GENERIC_READ, _SHARE_ALL, None, _OPEN_EXISTING, 0x80, None)
        if h is None or h == _INVALID:
            raise ctypes.WinError(ctypes.get_last_error())
        return os.fdopen(msvcrt.open_osfhandle(h, os.O_RDONLY | os.O_BINARY), "rb")

    def lock(f) -> None:
        while True:
            try:
                f.seek(0)
                return msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                time.sleep(0.2)

    def unlock(f) -> None:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def open_shared(path: Path):
        return Path(path).open("rb")

    def lock(f) -> None:
        fcntl.flock(f, fcntl.LOCK_EX)

    def unlock(f) -> None:
        fcntl.flock(f, fcntl.LOCK_UN)


def replace(src: Path, dst: Path) -> None:
    """os.replace; na Windowsie ponawia, gdy serwer akurat czyta plik docelowy."""
    for _ in range(50):
        try:
            return os.replace(src, dst)
        except PermissionError:
            if os.name != "nt":
                raise
            time.sleep(0.1)
    os.replace(src, dst)
