"""Dekoder binarnego XML-a BigWorld ("packed XML"), w którym WoT trzyma pliki
konfiguracyjne (arena_defs, item_defs). Obsługuje też zwykły tekstowy XML."""

from __future__ import annotations

import base64
import struct
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

PACKED_MAGIC = 0x62A14E45

T_ELEMENT, T_STRING, T_INT, T_FLOAT, T_BOOL, T_BLOB = range(6)


@dataclass
class Node:
    name: str
    value: str = ""
    children: list["Node"] = field(default_factory=list)

    def find(self, path: str) -> "Node | None":
        node: Node | None = self
        for part in path.strip("/").split("/"):
            node = next((c for c in node.children if c.name == part), None)
            if node is None:
                return None
        return node

    def findall(self, name: str) -> list["Node"]:
        return [c for c in self.children if c.name == name]

    def text(self, path: str, default: str | None = None) -> str | None:
        node = self.find(path)
        return node.value.strip() if node is not None else default

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()


class PackedXmlError(ValueError):
    pass


def is_packed(data: bytes) -> bool:
    return len(data) >= 4 and struct.unpack_from("<I", data)[0] == PACKED_MAGIC


def parse(data: bytes, root_name: str = "root") -> Node:
    if not is_packed(data):
        return _parse_text(data, root_name)
    try:
        off = 5  # magic (4) + wersja (1)
        names: list[str] = []
        while True:
            end = data.index(b"\0", off)
            name = data[off:end].decode("latin-1")
            off = end + 1
            if not name:
                break
            names.append(name)
        node, _ = _read_element(data, off, names, root_name)
        return node
    except (struct.error, IndexError, ValueError) as exc:
        raise PackedXmlError(f"uszkodzony packed XML: {exc}") from exc


def _split(desc: int) -> tuple[int, int]:
    return desc & 0x0FFFFFFF, desc >> 28


def _read_element(data: bytes, off: int, names: list[str], name: str) -> tuple[Node, int]:
    (n_children,) = struct.unpack_from("<H", data, off)
    off += 2
    (self_desc,) = struct.unpack_from("<I", data, off)
    off += 4
    self_end, self_type = _split(self_desc)
    kids = []
    for _ in range(n_children):
        idx, desc = struct.unpack_from("<HI", data, off)
        off += 6
        kids.append((names[idx], *_split(desc)))

    base = off
    node = Node(name, _value(data[base : base + self_end], self_type))
    pos = self_end
    for kname, kend, ktype in kids:
        if ktype == T_ELEMENT:
            child, _ = _read_element(data, base + pos, names, kname)
        else:
            child = Node(kname, _value(data[base + pos : base + kend], ktype))
        node.children.append(child)
        pos = kend
    return node, base + pos


def _value(raw: bytes, vtype: int) -> str:
    if vtype in (T_ELEMENT, T_STRING):
        return raw.decode("utf-8", "replace")
    if vtype == T_INT:
        return str(int.from_bytes(raw, "little", signed=True)) if raw else "0"
    if vtype == T_FLOAT:
        n = len(raw) // 4
        return " ".join(f"{f:.6f}" for f in struct.unpack(f"<{n}f", raw[: n * 4]))
    if vtype == T_BOOL:
        return "true" if raw == b"\x01" else "false"
    if vtype == T_BLOB:
        return base64.b64encode(raw).decode()
    return raw.hex()


def _parse_text(data: bytes, root_name: str) -> Node:
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise PackedXmlError(f"to nie jest ani packed, ani tekstowy XML: {exc}") from exc

    def conv(el: ET.Element, name: str | None = None) -> Node:
        return Node(name or el.tag, (el.text or "").strip(), [conv(c) for c in el])

    return conv(root, root_name)
