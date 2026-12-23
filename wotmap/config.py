"""Konfiguracja: config.toml w katalogu projektu (opcjonalny) + argumenty CLI."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent


@dataclass
class Config:
    game_dir: Path | None = None
    replays_dirs: list[Path] = field(default_factory=list)
    data_dir: Path = PROJECT_DIR / "data"
    port: int = 8765
    grid: int = 64
    # fazy bitwy w sekundach od startu (koniec odliczania)
    phase_early: float = 120.0
    phase_mid: float = 360.0
    # wykrywanie "stoi w miejscu"
    stationary_window: float = 6.0
    stationary_radius: float = 4.0
    # waga czasu pojazdu, który zginął, w warstwie "dobre pozycje"
    dead_weight: float = 0.25
    position_packet: int = 0x0A
    position_offset: int = 8
    damage_method: int = 4
    # udział zadanych obrażeń (0–1) w warstwie "dobre pozycje"; reszta to przeżywalność
    damage_share: float = 0.5

    @property
    def live_replays_dir(self) -> Path | None:
        return self.game_dir / "replays" if self.game_dir else None

    @property
    def maps_dir(self) -> Path:
        return self.data_dir / "maps"

    @property
    def heatmaps_dir(self) -> Path:
        return self.data_dir / "heatmaps"

    @property
    def import_dir(self) -> Path:
        """Replaye innych graczy dodane przez `import`."""
        return self.data_dir / "replays_import"

    @property
    def archive_dir(self) -> Path:
        """Kopie Twoich replayów (gra trzyma tylko ostatnią bitwę)."""
        return self.data_dir / "replays_archive"

    @property
    def build_stamp(self) -> Path:
        return self.data_dir / ".last_build"

    @property
    def classes_file(self) -> Path:
        return self.data_dir / "vehicle_classes.json"

    @property
    def vehicle_ids_file(self) -> Path:
        return self.data_dir / "vehicle_ids.json"

    @property
    def specs_file(self) -> Path:
        return self.data_dir / "vehicle_specs.json"

    @property
    def names_file(self) -> Path:
        return self.data_dir / "map_names.json"


def load(path: Path | None = None) -> Config:
    path = path or PROJECT_DIR / "config.toml"
    cfg = Config()
    if not path.exists():
        return cfg
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    for key, value in raw.items():
        if not hasattr(cfg, key):
            raise ValueError(f"{path.name}: nieznany klucz '{key}'")
        if key == "game_dir":
            value = Path(os.path.expanduser(value)) if value else None
        elif key == "replays_dirs":
            value = [Path(os.path.expanduser(v)) for v in value]
        elif key == "data_dir":
            value = (PROJECT_DIR / os.path.expanduser(value)).resolve()
        setattr(cfg, key, value)
    return cfg


SEARCH_ROOTS = (
    "~/.wine/drive_c",
    "~/Games",
    "~/.local/share/lutris",
    "~/.local/share/Steam/steamapps",
    "~/.steam/steam/steamapps",
    "~/snap/steam/common/.local/share/Steam/steamapps",
    "~/.var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps",
    "~/.var/app/com.usebottles.bottles/data/bottles",
)


def locate_game_dirs(max_depth: int = 7) -> list[Path]:
    """Szuka WorldOfTanks.exe w typowych miejscach Wine/Lutris/Steam/Bottles."""
    found = []
    for root in SEARCH_ROOTS:
        root = Path(os.path.expanduser(root))
        if not root.is_dir():
            continue
        base_depth = len(root.parts)
        for dirpath, dirnames, filenames in os.walk(root):
            if len(Path(dirpath).parts) - base_depth >= max_depth:
                dirnames.clear()
            if "WorldOfTanks.exe" in filenames:
                found.append(Path(dirpath))
                dirnames.clear()
    return found
