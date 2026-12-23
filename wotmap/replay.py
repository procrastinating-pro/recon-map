"""Czytanie plików .wotreplay.

Budowa pliku:
  uint32 magic, uint32 liczba_bloków,
  dla każdego bloku: uint32 długość + JSON
    blok 0: informacje o bitwie (mapa, gracz, lista pojazdów z drużynami),
    blok 1: wyniki bitwy (tylko w zakończonych replayach),
  potem 8 bajtów nagłówka i strumień pakietów: Blowfish-ECB (z XOR-owaniem
  kolejnych bloków) + zlib.

Nagłówek (blok 0) jest stabilny między wersjami gry. Format pakietów zmienia się
z patchami, dlatego typ i offset pakietu pozycji są konfigurowalne. Jeśli build
nic nie znajduje, uruchom `python -m wotmap inspect <replay>` i dopasuj je.
"""

from __future__ import annotations

import json
import struct
import zlib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

BF_KEY = bytes.fromhex("DE72BEA0DE04BEB1DEFEBEEFDEADBEEF")
REPLAY_MAGIC = 0x11343212

POSITION_PACKET = 0x0A   # typ pakietu z pozycją pojazdu
POSITION_OFFSET = 8      # offset (x, y, z) w payloadzie; vehicle_id na offsecie 0
# Pakiet 0x0A w kliencie 2.4 (45 B): u32 vehicle_id, u32 space_id, 3f pozycja,
# 3f prędkość/błąd, 3f yaw/pitch/roll, u8 flaga. Sprawdzone na replayu z v.2.4.2.2.
MAX_COORD = 2000.0       # sanity check: mapy WoT mają max ~1.5 km

ENTITY_METHOD = 0x08     # wywołanie metody encji: u32 entity_id, u32 metoda, u32 długość, argumenty
DAMAGE_METHOD = 4        # Vehicle.onHealthChanged w kliencie 2.4 (wywołane na trafionym pojeździe)
# Argumenty (10 B): i16 nowe_hp, i16 stare_hp, u32 atakujący, u8 powód, u8 ...
# Sprawdzone na 49 replayach z v.2.4.2.2: zgony i suma obrażeń zgadzają się z bitwą.


class ReplayError(ValueError):
    pass


@dataclass
class Replay:
    path: Path
    blocks: list = field(default_factory=list)
    data_offset: int = 0

    @property
    def header(self) -> dict:
        return self.blocks[0]

    @property
    def map_name(self) -> str:
        return self.header.get("mapName", "")

    @property
    def map_display_name(self) -> str:
        return self.header.get("mapDisplayName", self.map_name)

    @property
    def player_name(self) -> str:
        return self.header.get("playerName", "")

    @property
    def vehicles(self) -> dict[int, dict]:
        out = {}
        for key, info in (self.header.get("vehicles") or {}).items():
            try:
                out[int(key)] = info
            except (TypeError, ValueError):
                continue
        return out

    @property
    def player_entry(self) -> dict | None:
        for info in self.vehicles.values():
            if info.get("name") == self.player_name:
                return info
        return None

    @property
    def player_team(self) -> int | None:
        entry = self.player_entry
        return entry.get("team") if entry else None

    @property
    def player_vehicle_type(self) -> str | None:
        entry = self.player_entry
        if entry and entry.get("vehicleType"):
            return entry["vehicleType"]
        pv = self.header.get("playerVehicle")  # format "ussr-R04_T-34"
        return pv.replace("-", ":", 1) if pv else None

    def alive_at_end(self) -> dict[int, bool] | None:
        """vehicle_id -> czy przeżył, na podstawie bloku z wynikami (jeśli jest)."""
        if len(self.blocks) < 2:
            return None
        results = self.blocks[1]
        candidates = results if isinstance(results, list) else [results]
        for part in candidates:
            if not isinstance(part, dict):
                continue
            out = {}
            for key, info in part.items():
                if isinstance(info, dict) and "isAlive" in info:
                    try:
                        out[int(key)] = bool(info["isAlive"])
                    except ValueError:
                        pass
            if out:
                return out
        return None


def read_header(path: str | Path) -> Replay:
    path = Path(path)
    with path.open("rb") as f:
        head = f.read(8)
        if len(head) < 8:
            raise ReplayError(f"{path.name}: plik za krótki")
        magic, n_blocks = struct.unpack("<II", head)
        if n_blocks < 1 or n_blocks > 16:
            raise ReplayError(f"{path.name}: dziwna liczba bloków ({n_blocks}), magic={magic:#x}")
        blocks = []
        for i in range(n_blocks):
            raw = f.read(4)
            if len(raw) < 4:
                raise ReplayError(f"{path.name}: urwany blok {i}")
            (size,) = struct.unpack("<I", raw)
            body = f.read(size)
            if len(body) < size:
                raise ReplayError(f"{path.name}: urwany blok {i}")
            try:
                blocks.append(json.loads(body.decode("utf-8")))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ReplayError(f"{path.name}: blok {i} to nie JSON ({exc})") from exc
        return Replay(path, blocks, f.tell())


def decrypt_stream(replay: Replay) -> bytes:
    from Cryptodome.Cipher import Blowfish

    raw = replay.path.read_bytes()[replay.data_offset + 8 :]
    raw = raw[: len(raw) - len(raw) % 8]
    if not raw:
        raise ReplayError(f"{replay.path.name}: brak danych pakietów (replay niezakończony?)")
    dec = Blowfish.new(BF_KEY, Blowfish.MODE_ECB).decrypt(raw)
    # out[i] = dec[i] ^ out[i-1]  ==  skumulowany XOR bloków
    chained = np.bitwise_xor.accumulate(np.frombuffer(dec, dtype="<u8")).tobytes()
    try:
        return zlib.decompressobj().decompress(chained)
    except zlib.error as exc:
        raise ReplayError(f"{replay.path.name}: nie udało się rozpakować pakietów ({exc})") from exc


def iter_packets(replay: Replay):
    """Zwraca (typ, czas_s, payload) dla każdego pakietu zakończonego replaya."""
    yield from iter_raw_packets(decrypt_stream(replay))


def iter_raw_packets(data: bytes):
    off, n = 0, len(data)
    while off + 12 <= n:
        size, ptype, clock = struct.unpack_from("<IIf", data, off)
        start = off + 12
        if start + size > n:
            break
        yield ptype, clock, data[start : start + size]
        off = start + size


def iter_positions(replay: Replay, packet_type: int = POSITION_PACKET, offset: int = POSITION_OFFSET):
    """Zwraca (czas_s, vehicle_id, x, y, z). y = wysokość, mapa 2D to (x, z)."""
    need = offset + 12
    for ptype, clock, payload in iter_packets(replay):
        if ptype != packet_type or len(payload) < need:
            continue
        (vid,) = struct.unpack_from("<I", payload, 0)
        pos = _position(payload, offset)
        if pos:
            yield clock, vid, *pos


@dataclass
class Hit:
    clock: float
    victim: int
    attacker: int     # 0 = nieznany (np. upadek, mapa)
    damage: int
    new_health: int   # <= 0 oznacza zniszczenie


@dataclass
class Battle:
    positions: list   # (czas, vehicle_id, x, z)
    hits: list[Hit]


def _position(payload: bytes, offset: int):
    x, y, z = struct.unpack_from("<fff", payload, offset)
    if not (np.isfinite(x) and np.isfinite(y) and np.isfinite(z)) or abs(x) > MAX_COORD or abs(z) > MAX_COORD:
        return None
    if x == 0.0 and y == 0.0 and z == 0.0:  # pojazd jeszcze nie umieszczony na mapie
        return None
    return x, y, z


def read_battle(replay: Replay, packet_type: int = POSITION_PACKET, offset: int = POSITION_OFFSET,
                damage_method: int = DAMAGE_METHOD) -> Battle:
    """Jedno przejście po pakietach: pozycje pojazdów i trafienia (kto, kogo, ile HP)."""
    known = replay.vehicles
    need = offset + 12
    positions, hits = [], []
    for ptype, clock, payload in iter_packets(replay):
        if ptype == packet_type:
            if len(payload) < need:
                continue
            (vid,) = struct.unpack_from("<I", payload, 0)
            pos = _position(payload, offset)
            if pos and vid in known:
                positions.append((clock, vid, pos[0], pos[2]))
        elif ptype == ENTITY_METHOD and len(payload) == 22:
            eid, method, size = struct.unpack_from("<III", payload)
            if method != damage_method or size != 10 or eid not in known:
                continue
            new, old, attacker = struct.unpack_from("<hhI", payload, 12)
            if new >= old or old <= 0 or (attacker and attacker not in known):
                continue  # to nie wygląda na trafienie (inna wersja formatu?)
            hits.append(Hit(clock, eid, attacker, old - max(new, 0), new))
    return Battle(positions, hits)


def live_start_position(path: Path, vehicle_id: int, max_bytes: int = 16 * 1024 * 1024):
    """Pierwsza pozycja (x, z) pojazdu z trwającego nagrania.

    W trakcie bitwy temp.wotreplay to surowy, nieszyfrowany strumień pakietów bez
    nagłówka JSON (nagłówek i szyfrowanie gra dopisuje na końcu bitwy).
    Sprawdzone na kliencie 2.4.2."""
    with Path(path).open("rb") as f:
        data = f.read(max_bytes)
    if len(data) < 12 or struct.unpack_from("<I", data)[0] == REPLAY_MAGIC:
        return None
    need = POSITION_OFFSET + 12
    for ptype, _clock, payload in iter_raw_packets(data):
        if ptype != POSITION_PACKET or len(payload) < need:
            continue
        if struct.unpack_from("<I", payload, 0)[0] != vehicle_id:
            continue
        x, y, z = struct.unpack_from("<fff", payload, POSITION_OFFSET)
        if (x, y, z) != (0.0, 0.0, 0.0) and abs(x) < MAX_COORD and abs(z) < MAX_COORD:
            return x, z
    return None


def packet_histogram(replay: Replay) -> Counter:
    return Counter(ptype for ptype, _, _ in iter_packets(replay))
