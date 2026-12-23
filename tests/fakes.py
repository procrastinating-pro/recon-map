"""Generatory syntetycznych danych do testów: replay i packed XML.

Uwaga: to testuje spójność naszego parsera z opisanym formatem, a nie zgodność
z prawdziwym klientem – to trzeba sprawdzić `inspect` na prawdziwym replayu."""

from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path

import numpy as np
from Cryptodome.Cipher import Blowfish

from wotmap.packed_xml import PACKED_MAGIC, Node
from wotmap.replay import BF_KEY, POSITION_PACKET, REPLAY_MAGIC


def write_replay(path: Path, header: dict, packets: list[tuple[int, float, bytes]], results=None) -> Path:
    stream = b"".join(struct.pack("<IIf", len(p), t, c) + p for t, c, p in packets)
    comp = zlib.compress(stream)
    comp += b"\0" * (-len(comp) % 8)
    plain = np.frombuffer(comp, dtype="<u8")
    prev = np.concatenate(([np.uint64(0)], plain[:-1]))
    enc = Blowfish.new(BF_KEY, Blowfish.MODE_ECB).encrypt((plain ^ prev).tobytes())

    blocks = [header] + ([results] if results is not None else [])
    out = struct.pack("<II", REPLAY_MAGIC, len(blocks))
    for b in blocks:
        raw = json.dumps(b).encode()
        out += struct.pack("<I", len(raw)) + raw
    out += struct.pack("<II", len(stream), len(comp)) + enc
    path.write_bytes(out)
    return path


def position_packet(clock: float, vid: int, x: float, z: float, y: float = 50.0):
    # układ z klienta 2.4: vehicle_id, space_id, pozycja, prędkość, yaw/pitch/roll, flaga
    payload = struct.pack("<II3f3f3fB", vid, 0, x, y, z, 0, 0, 0, 0, 0, 0, 1)
    return POSITION_PACKET, clock, payload


def pack_xml(root: Node, typed: dict[str, object] | None = None) -> bytes:
    """Kodowanie packed XML. `typed` pozwala zapisać wartość jako int/float/bool."""
    typed = typed or {}
    names: list[str] = []
    for n in root.walk():
        if n is not root and n.name not in names:
            names.append(n.name)

    def enc_value(node: Node):
        v = typed.get(node.name, node.value)
        if isinstance(v, bool):
            return (b"\x01" if v else b""), 4
        if isinstance(v, int):
            return struct.pack("<i", v), 2
        if isinstance(v, list):
            return struct.pack(f"<{len(v)}f", *v), 3
        return str(v).encode(), 1

    def enc_el(node: Node) -> bytes:
        self_bytes, self_type = enc_value(node) if node.value else (b"", 1)
        data = bytearray(self_bytes)
        descs = []
        for c in node.children:
            b, t = (enc_el(c), 0) if c.children else enc_value(c)
            data += b
            descs.append(struct.pack("<HI", names.index(c.name), len(data) | (t << 28)))
        head = struct.pack("<HI", len(node.children), len(self_bytes) | (self_type << 28))
        return head + b"".join(descs) + bytes(data)

    dictionary = b"".join(n.encode() + b"\0" for n in names) + b"\0"
    return struct.pack("<I", PACKED_MAGIC) + b"\0" + dictionary + enc_el(root)


def damage_packet(clock: float, victim: int, attacker: int, old: int, new: int, method: int = 4):
    # Vehicle.onHealthChanged z klienta 2.4: i16 nowe_hp, i16 stare_hp, u32 atakujący, u8 powód, u8
    args = struct.pack("<hhIBB", new, old, attacker, 0, 0xFF)
    return 0x08, clock, struct.pack("<III", victim, method, len(args)) + args
