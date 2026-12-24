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
import re
import struct
import zlib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .oscompat import open_shared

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
    with open_shared(path) as f:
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


# ---------- skład drużyn (lista pojazdów areny) ----------

ARENA_PACKET = 0x32       # lista pojazdów areny, wysyłana na starcie (ekran ładowania)
NAME_RE = re.compile(rb"[A-Za-z0-9_]{2,24}")


@dataclass
class RosterEntry:
    name: str
    vehicle_type: int    # compactDescr pojazdu (bez modułów): (id << 8) | (nacja << 4) | 1
    team: int


def parse_arena_roster(payload: bytes, known_types=None) -> list[RosterEntry]:
    """Pojazdy z listy areny. Każdy wpis zawiera po kolei:
    u8 długość + compact descriptor, u8 + nick, u8 + nick widoczny (fakeName), u8 drużyna.

    Descriptor zaczyna się bajtem (nacja << 4) | 1 i 1-bajtowym id pojazdu, albo
    (nacja << 4) | 3 i 2-bajtowym id (little-endian) dla id > 255, dalej 6 modułów po u16.
    Sprawdzone na kliencie 2.4 na wszystkich pojazdach replayów (zgodne z nagłówkiem JSON)."""
    out: dict[str, tuple[int, RosterEntry]] = {}
    n = len(payload)
    for i in range(n - 8):
        cd_len = payload[i]
        if not 3 <= cd_len <= 64:
            continue
        head = payload[i + 1]
        if head & 0x0F == 1:
            veh, size = payload[i + 2], 2
        elif head & 0x0F == 3:
            veh, size = payload[i + 2] | (payload[i + 3] << 8), 3
        else:
            continue
        # za nagłówkiem: podwozie, silnik, zbiornik, radio, wieża, działo (u16) + bajt flag
        if cd_len < size + 13:
            continue
        code = (veh << 8) | (head & 0xF0) | 1
        if known_types is not None and code not in known_types:
            continue
        j = i + 1 + cd_len
        if j >= n or not 2 <= payload[j] <= 24:
            continue
        name = payload[j + 1:j + 1 + payload[j]]
        k = j + 1 + payload[j]
        if k >= n or not NAME_RE.fullmatch(name) or not 2 <= payload[k] <= 24:
            continue
        shown = payload[k + 1:k + 1 + payload[k]]
        t = k + 1 + payload[k]
        if t >= n or not NAME_RE.fullmatch(shown) or payload[t] not in (1, 2):
            continue
        # ten sam wpis może pasować do kilku "długości" przed nickiem: właściwa jest najkrótsza
        # (pętla idzie od lewej, więc późniejszy kandydat z tym samym końcem ją nadpisuje)
        prev = out.get(shown.decode("ascii"))
        if prev is None or prev[0] == j:
            out[shown.decode("ascii")] = (j, RosterEntry(shown.decode("ascii"), code, payload[t]))
    return [e for _, e in out.values()]


def read_roster(packets, known_types=None, until_s: float = 30.0) -> list[RosterEntry]:
    """Skład obu drużyn: pierwsza (największa) lista areny z początku nagrania."""
    best: list[RosterEntry] = []
    for ptype, clock, payload in packets:
        if clock > until_s:
            break
        if ptype == ARENA_PACKET and len(payload) > 200:
            got = parse_arena_roster(payload, known_types)
            if len(got) > len(best):
                best = got
            if len(best) >= 30:
                break
    return best


def live_roster(path: Path, known_types=None, max_bytes: int = 8 * 1024 * 1024) -> list[RosterEntry]:
    """Skład z trwającego nagrania: to samo, co gra pokazuje na ekranie ładowania i w panelach drużyn."""
    with open_shared(path) as f:
        data = f.read(max_bytes)
    if len(data) < 12 or struct.unpack_from("<I", data)[0] == REPLAY_MAGIC:
        return []
    return read_roster(iter_raw_packets(data), known_types)


class LiveTail:
    """Przyrostowe czytanie trwającego nagrania (temp.wotreplay): co sekundę tylko nowe bajty.

    Zbiera wyłącznie: skład drużyn (lista areny, jawna na ekranie ładowania), pierwszą pozycję
    Twojego pojazdu (spawn) i jego bieżącą pozycję, udostępnianą tylko gdy `track` = True.
    Pozycji innych pojazdów nie zapamiętuje."""

    READ_MAX = 32 * 1024 * 1024

    def __init__(self, path: Path, known_types=None, packet_type: int = POSITION_PACKET,
                 offset: int = POSITION_OFFSET):
        self.path = Path(path)
        self.known_types = known_types
        self.packet_type = packet_type
        self.offset = offset
        self.reset()

    def reset(self) -> None:
        self._off = 0
        self._ident = None
        self.vehicle_id: int | None = None
        self.roster: list[RosterEntry] = []
        self.start: tuple[float, float] | None = None
        self._last: tuple[float, float, float] | None = None
        self.pos: tuple[float, float, float] | None = None   # x, z, czas bitwy [s]; tylko przy track

    def poll(self, vehicle_id: int | None, track: bool = False) -> bool:
        """Czyta nowe pakiety. False = brak trwającego nagrania."""
        try:
            st = self.path.stat()
        except OSError:
            self.reset()
            return False
        ident = (st.st_ino, st.st_dev)
        if ident != self._ident or st.st_size < self._off or vehicle_id != self.vehicle_id:
            self.reset()
            self._ident, self.vehicle_id = ident, vehicle_id
        if st.st_size <= self._off:
            self.pos = self._last if track else None
            return st.st_size > 0
        with open_shared(self.path) as f:
            if self._off == 0:
                head = f.read(4)
                if len(head) < 4 or struct.unpack("<I", head)[0] == REPLAY_MAGIC:
                    return False  # gotowy replay (nagłówek + szyfrowanie) = bitwa się skończyła
                f.seek(0)
            else:
                f.seek(self._off)
            data = f.read(min(st.st_size - self._off, self.READ_MAX))
        off, n = 0, len(data)
        need = self.offset + 12
        while off + 12 <= n:
            size, ptype, clock = struct.unpack_from("<IIf", data, off)
            if off + 12 + size > n:
                break
            payload = data[off + 12: off + 12 + size]
            off += 12 + size
            if ptype == self.packet_type and vehicle_id is not None and len(payload) >= need:
                if struct.unpack_from("<I", payload, 0)[0] == vehicle_id:
                    p = _position(payload, self.offset)
                    if p is not None:
                        if self.start is None:
                            self.start = (p[0], p[2])
                        self._last = (p[0], p[2], clock)
            elif ptype == ARENA_PACKET and len(payload) > 200 and len(self.roster) < 30:
                got = parse_arena_roster(payload, self.known_types)
                if len(got) > len(self.roster):
                    self.roster = got
        self._off += off
        self.pos = self._last if track else None
        return True


def packet_histogram(replay: Replay) -> Counter:
    return Counter(ptype for ptype, _, _ in iter_packets(replay))
