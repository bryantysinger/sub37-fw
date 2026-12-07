"""Panel (ARM) image edits described in a small JSON file.

Supported edit: append options to a menu option string. Panel menus take an
item's options from a string like "_* FILT EG|  AMP EG|...|KB TRACK" and
count them by the '|' separators, so a longer string gives the menu more
values. The string cannot grow in place, so the new one is written after the
end of the image (4-byte aligned) and the menu items' pointers to it are
updated.

    {"name": ..., "base_version": "1.2.0",
     "option_string": {"stock_addr": "0x9e34", "append": ["TURING 8", ...]},
     "pointers": ["0xb588", "0xb628"]}
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

NAME_LEN = 8


class PanelPatchError(Exception):
    pass


def load(path) -> dict:
    return json.loads(Path(path).read_text())


def _cstring(img: bytes, addr: int) -> bytes:
    end = img.index(b"\0", addr)
    return img[addr:end]


def apply(img: bytes, spec: dict) -> bytes:
    img = bytearray(img)
    opt = spec["option_string"]
    src = int(opt["stock_addr"], 0)
    old = _cstring(img, src)
    if not old.startswith(b"_*"):
        raise PanelPatchError(f"no option string at {src:#x}")
    names = opt["append"]
    for n in names:
        if len(n) != NAME_LEN or not n.isascii() or "|" in n:
            raise PanelPatchError(f"option name {n!r} must be {NAME_LEN} ASCII characters without '|'")
    new = old + b"".join(b"|" + n.encode() for n in names) + b"\0"
    while len(img) % 4:
        img.append(0xFF)
    dst = len(img)
    img += new
    for p in spec["pointers"]:
        a = int(p, 0)
        cur = struct.unpack_from("<I", img, a)[0]
        if cur != src:
            raise PanelPatchError(f"pointer at {a:#x} is {cur:#x}, expected {src:#x}")
        struct.pack_into("<I", img, a, dst)
    return bytes(img)


def option_count(img: bytes, pointer_addr: int) -> int:
    """Number of options in the string a menu item points to."""
    a = struct.unpack_from("<I", img, pointer_addr)[0]
    return _cstring(img, a).count(b"|") + 1
