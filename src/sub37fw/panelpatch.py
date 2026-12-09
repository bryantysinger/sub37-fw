"""Panel (ARM) image edits described in a small JSON file.

Two kinds of edit, both optional in one spec:

1. Append options to a menu option string. Panel menus take an
item's options from a string like "_* FILT EG|  AMP EG|...|KB TRACK" and
count them by the '|' separators, so a longer string gives the menu more
values. The string cannot grow in place, so the new one is written after the
end of the image (4-byte aligned) and the menu items' pointers to it are
updated.

    {"name": ..., "base_version": "1.2.0",
     "option_string": {"stock_addr": "0x9e34", "append": ["  SHFTRG", ...]},
     "pointers": ["0xb588", "0xb628"]}

2. Add a row to a menu page (`menu_rows`), bound to a parameter, with an
   option list as its value. A page is a 12-byte descriptor (template
   string, record count << 16 | line count, record list); each record is
   20 bytes (type, label item, parameter, link, handler) and each item a
   (layout, string) pair, label then value, with layout = width << 16 |
   x << 8 | line (docs/notes.md, "Panel menu structure"). The row is put on
   an empty template line, its record goes before the page's last record
   (BACK), and the new template, items, strings and record list are
   appended to the image; the descriptor is updated to point at them.

    "menu_rows": [{"page": "0xbbd0", "line": 6, "label": "SHFT LEN:",
                   "options": [" 2", " 3", ...], "column": 14, "param": 33}]

3. Add a whole page (`menu_pages`): a title, rows like (2) on lines 2 on,
   BACK on line 7, and a submenu link ("... >>") on an empty line of an
   existing page, appended after that page's records. A link record is
   (0x16C, item, 0xFFFF, link, 0), where link points to a (1, page) pair.

    "menu_pages": [{"title": "ARP RHYTHM",
                    "rows": [{"label": "STEPS:", "options": ["OFF", "  2", ...],
                              "param": 29}, ...],
                    "link": {"page": "0xbc84", "line": 7, "label": "ARP RHYTHM    >>"}}]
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


REC_SIZE = 20
REC_VALUE = 0x270                       # record type of an editable value
REC_HANDLER = 0x903600
REC_LINK = 0x16C                        # record type of a submenu link
REC_BACK = 0x172                        # record type of (BACK)<<
NO_PARAM = 0xFFFF
BACK_ITEM = 0xB0C4                      # stock "(BACK)<<" item (1.2.0), line 7


def _append(img: bytearray, data: bytes) -> int:
    while len(img) % 4:
        img.append(0xFF)
    a = len(img)
    img += data
    return a


def _add_menu_row(img: bytearray, row: dict, strings: dict) -> None:
    page = int(row["page"], 0)
    tmpl, counts, recs = struct.unpack_from("<3I", img, page)
    n = counts >> 16
    if n < 1 or n > 15 or (counts & 0xFFFF) < n:
        raise PanelPatchError(f"no menu page descriptor at {page:#x}")
    last = struct.unpack_from("<5I", img, recs + REC_SIZE * (n - 1))
    if last[2] != NO_PARAM:
        raise PanelPatchError(f"page {page:#x}: last record is not BACK")

    label, options, line = row["label"], row["options"], int(row["line"])
    col, param = int(row["column"]), int(row["param"])
    width = len(options[0])
    if any(len(o) != width or "|" in o or not o.isascii() for o in options):
        raise PanelPatchError("options must be ASCII, without '|', all the same width")
    if col < len(label) or col + width > 16:
        raise PanelPatchError("row does not fit in 16 columns")

    lines = _cstring(img, tmpl).decode("latin1").split("\n")
    if line >= len(lines) or lines[line].strip():
        raise PanelPatchError(f"page {page:#x}: template line {line} is not empty")
    lines[line] = label.ljust(col) + "_" * width
    new_tmpl = _append(img, "\n".join(lines).encode("latin1") + b"\0")

    def string(s: bytes) -> int:
        if s not in strings:
            strings[s] = _append(img, s + b"\0")
        return strings[s]

    lab = string(label.encode())
    opt = string(b"_*" + b"|".join(o.encode() for o in options))
    item = _append(img, struct.pack("<4I", len(label) << 16 | line, lab,
                                    width << 16 | (col * 8) << 8 | line, opt))
    old = bytes(img[recs:recs + REC_SIZE * n])
    new = struct.pack("<5I", REC_VALUE, item, param, 0, REC_HANDLER)
    new_recs = _append(img, old[:-REC_SIZE] + new + old[-REC_SIZE:])
    struct.pack_into("<3I", img, page, new_tmpl, counts + 0x10001, new_recs)


def _add_menu_page(img: bytearray, page: dict, strings: dict) -> None:
    def string(s: bytes) -> int:
        if s not in strings:
            strings[s] = _append(img, s + b"\0")
        return strings[s]

    back_lay, back_str = struct.unpack_from("<2I", img, BACK_ITEM)
    if _cstring(img, back_str) != b"(BACK)<<":
        raise PanelPatchError(f"no (BACK)<< item at {BACK_ITEM:#x}")
    rows = page["rows"]
    if not 1 <= len(rows) <= 5:
        raise PanelPatchError("a page holds 1-5 rows (lines 2-6)")
    lines = ["\\i" + page["title"].ljust(16)[:16], ""]
    recs = b""
    for n, row in enumerate(rows):
        line, label, options = 2 + n, row["label"], row["options"]
        width = len(options[0])
        col = int(row.get("column", 16 - width))
        if any(len(o) != width or "|" in o or not o.isascii() for o in options):
            raise PanelPatchError("options must be ASCII, without '|', all the same width")
        if col < len(label) or col + width > 16:
            raise PanelPatchError(f"row {label!r} does not fit in 16 columns")
        lines.append(label.ljust(col) + "_" * width)
        lab = string(label.encode())
        opt = string(b"_*" + b"|".join(o.encode() for o in options))
        item = _append(img, struct.pack("<4I", len(label) << 16 | line, lab,
                                        width << 16 | (col * 8) << 8 | line, opt))
        recs += struct.pack("<5I", REC_VALUE, item, int(row["param"]), 0, REC_HANDLER)
    recs += struct.pack("<5I", REC_BACK, BACK_ITEM, NO_PARAM, 0, 0)
    while len(lines) < 7:
        lines.append("")
    lines += ["    ", ""]
    tmpl = string("\n".join(lines).encode("latin1"))
    rec_addr = _append(img, recs)
    n = len(rows) + 1
    desc = _append(img, struct.pack("<3I", tmpl, n << 16 | n, rec_addr))

    link = page["link"]
    parent, line = int(link["page"], 0), int(link["line"])
    ptmpl, pcounts, precs = struct.unpack_from("<3I", img, parent)
    pn = pcounts >> 16
    if pn < 1 or pn > 15:
        raise PanelPatchError(f"no menu page descriptor at {parent:#x}")
    for k in range(pn):
        f = struct.unpack_from("<5I", img, precs + REC_SIZE * k)
        if struct.unpack_from("<I", img, f[1])[0] & 0xFF == line:
            raise PanelPatchError(f"page {parent:#x}: line {line} is in use")
        if f[0] == REC_BACK:
            raise PanelPatchError(f"page {parent:#x} has BACK; links go on pages without it")
    label = link["label"].encode()
    if len(label) > 16:
        raise PanelPatchError("link label is longer than 16 characters")
    item = _append(img, struct.pack("<2I", 16 << 16 | line, string(label)))
    pair = _append(img, struct.pack("<2I", 1, desc))
    old = bytes(img[precs:precs + REC_SIZE * pn])
    new_recs = _append(img, old + struct.pack("<5I", REC_LINK, item, NO_PARAM, pair, 0))
    struct.pack_into("<3I", img, parent, ptmpl, pcounts + 0x10001, new_recs)


def apply(img: bytes, spec: dict) -> bytes:
    img = bytearray(img)
    if "option_string" in spec:
        img = bytearray(_append_options(img, spec))
    strings: dict = {}
    for row in spec.get("menu_rows", []):
        _add_menu_row(img, row, strings)
    for page in spec.get("menu_pages", []):
        _add_menu_page(img, page, strings)
    return bytes(img)


def _append_options(img: bytearray, spec: dict) -> bytes:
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
