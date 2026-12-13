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

4. Add a page to a menu (`menu_extra_pages`): a title and rows like (3), no
   BACK and no link, appended as the menu's next page. A menu is a (pages,
   first descriptor) pair and its descriptors are consecutive, so the
   descriptors are copied with the new one after them and the pair updated
   in place. The cursor moves on to the new page past the last row, as
   between PRESET EDIT 1 and 2. Edits that address the menu's existing
   descriptors by address must come before this one.

    "menu_extra_pages": [{"menu": "0xbdc0", "title": "MOD 1 LFO FADE",
                          "rows": [{"label": "FADE IN:", "options": ["OFF", " ON"],
                                    "param": 73}, ...]}]
"""

from __future__ import annotations

import hashlib
import json
import re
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
REC_DISPLAY = 0x269                     # record type of a display-only field
# A page descriptor is (template, rows << 16 | records, record list). The
# first `rows` records are the page's rows (BACK last, if any); the remaining
# `records - rows` are display-only fields (type 0x269, e.g. the page number
# in "PRESET EDIT 1._", id 0x1011), and the menu code reads all `records`.
# An edit must copy them all and insert new rows before them.
NO_PARAM = 0xFFFF
BACK_ITEM = 0xB0C4                      # stock "(BACK)<<" item (1.2.0), line 7


class Space:
    """Where new panel data goes: first fit, 4-byte aligned, in free regions
    (unused stock code and data, and copies this tool has superseded), else
    appended at the end of the image. Regions are half-open (start, end)."""

    def __init__(self, free=()):
        self.free: list[list[int]] = sorted([list(r) for r in free])
        self.used: list[tuple[int, int]] = []    # placed inside free regions

    def place(self, img: bytearray, n: int) -> int:
        for r in self.free:
            a = (r[0] + 3) & ~3
            if a + n <= r[1]:
                if a + n == r[1]:
                    self.free.remove(r)
                else:
                    r[0] = a + n
                self.used.append((a, a + n))
                return a
        while len(img) % 4:
            img.append(0xFF)
        a = len(img)
        img += bytes(n)
        return a

    def release(self, start: int, end: int) -> None:
        if end - start >= 4:
            self.free.append([start, end])
            self.free.sort()
            merged = []
            for r in self.free:
                if merged and r[0] <= merged[-1][1]:
                    merged[-1][1] = max(merged[-1][1], r[1])
                else:
                    merged.append(r)
            self.free = merged


class Image(bytearray):
    """The image being edited, with the Space its edits draw on."""
    space: "Space | None" = None


def _append(img: bytearray, data: bytes) -> int:
    space = getattr(img, "space", None)
    if space is None:                         # plain append (single specs, tests)
        while len(img) % 4:
            img.append(0xFF)
        a = len(img)
        img += data
        return a
    a = space.place(img, len(data))
    img[a:a + len(data)] = data
    return a


def _release(img: bytearray, start: int, length: int) -> None:
    """Free a copy this tool has superseded, if nothing still points at it."""
    space = getattr(img, "space", None)
    if space is None or length < 4:
        return
    for a in range(0, len(img) - 3, 4):
        if struct.unpack_from("<I", img, a)[0] == start:
            return
    space.release(start, start + length)


def thumb_branch(src: int, dst: int, link: bool) -> bytes:
    """Thumb-2 BL (link) or B.W at src to dst (both halfword aligned)."""
    off = dst - (src + 4)
    if off % 2 or not -(1 << 24) <= off < (1 << 24):
        raise PanelPatchError(f"branch {src:#x} -> {dst:#x} out of range")
    o = off & 0x1FFFFFF
    s, i1, i2 = (o >> 24) & 1, (o >> 23) & 1, (o >> 22) & 1
    j1, j2 = (~(i1 ^ s)) & 1, (~(i2 ^ s)) & 1
    h1 = 0xF000 | (s << 10) | ((o >> 12) & 0x3FF)
    h2 = (0xD000 if link else 0x9000) | (j1 << 13) | (j2 << 11) | ((o >> 1) & 0x7FF)
    return struct.pack("<HH", h1, h2)


def find_link(img: bytes, page: int, label: str) -> tuple[int, int]:
    """(record index, target menu) of the submenu link labelled `label` on the
    page descriptor at `page`."""
    _, counts, recs = struct.unpack_from("<3I", img, page)
    for k in range(counts & 0xFFFF):
        typ, item, _, target, _ = struct.unpack_from("<5I", img, recs + REC_SIZE * k)
        if typ == REC_LINK:
            s = struct.unpack_from("<I", img, item + 4)[0]
            if _cstring(img, s) == label.encode():
                return k, target
    raise PanelPatchError(f"page {page:#x}: no link labelled {label!r}")


def _reloc_word(img: bytes, rel: dict, pages: dict) -> int:
    """Value of a data reloc: "word" (target as is), "page" (the (1, page)
    menu of a page from `pages` in this spec), "link" (the menu a link
    opens) or "cursor" (a menu cursor on that link: page index in byte 0,
    record index in byte 1; the page's index in `menu`, a (pages, first page)
    pair)."""
    if rel["kind"] == "word":
        return int(rel["target"], 0)
    if rel["kind"] == "page":
        return pages[rel["key"]]
    page = int(rel["page"], 0)
    k, target = find_link(img, page, rel["label"])
    if rel["kind"] == "link":
        return target
    count, first = struct.unpack_from("<2I", img, int(rel["menu"], 0))
    p, r = divmod(page - first, 12)
    if r or not 0 <= p < count:
        raise PanelPatchError(f"page {page:#x} is not in menu {rel['menu']}")
    return p | k << 8


def _add_routine(img: bytearray, r: dict, pages: dict) -> None:
    """Append a Thumb routine and divert a stock spot into it. `bytes` is the
    routine with its branch and data slots zeroed; each reloc fills one slot:
    a BL or B.W to a fixed address, or a data word (`_reloc_word`); `entry`
    replaces 4 checked bytes at a stock address with a B.W to the routine, or
    a BL with "call": true (the routine then returns to the stock code)."""
    code = bytearray.fromhex(r["bytes"])
    at = _append(img, bytes(len(code)))
    for rel in r.get("relocs", []):
        k = int(rel["at"])
        if rel["kind"] in ("bl", "bw"):
            code[k:k + 4] = thumb_branch(at + k, int(rel["target"], 0), rel["kind"] == "bl")
        else:
            struct.pack_into("<I", code, k, _reloc_word(img, rel, pages))
    img[at:at + len(code)] = code
    e = r["entry"]
    addr, old = int(e["addr"], 0), bytes.fromhex(e["old"])
    if len(old) != 4 or bytes(img[addr:addr + 4]) != old:
        raise PanelPatchError(f"routine entry at {addr:#x} ({r.get('label', '')}): "
                              f"found {img[addr:addr + 4].hex()}, expected {old.hex()}")
    img[addr:addr + 4] = thumb_branch(addr, at, bool(e.get("call")))


def _value_string(row: dict) -> tuple[int, "bytes | int"]:
    """(field width, value string) for a row. The value string is one of:
    - an option list, "_*" + names joined by '|' (from "options"), shown by
      index: the cached value is the index, without scaling;
    - a stock option string already in the image ("stock_options": its
      address; returned as an int), e.g. 0x98BC, the 21 clock divisions;
    - a printf format ("format"): "%Nd" gives "_D" (the cached value as an
      integer), "%N.Mf" gives "_f" (as a float; the panel converts an int).
    The row drawer sprintf()s into an 8-byte stack buffer (sp+0x38 in the
    drawer near 0x25A0) with live locals right after it, so N <= 7, and the
    sender must keep values within N characters. Stock rows use "%5d"."""
    if "format" in row:
        fmt, width = row["format"], int(row["width"])
        m = re.fullmatch(r"%([1-7])(?:d|\.([0-5])f)", fmt)
        if not m or width != int(m.group(1)):
            raise PanelPatchError(
                f"format {fmt!r} must be %Nd or %N.Mf with N = width <= 7 (8-byte panel buffer)")
        return width, (b"_f" if fmt.endswith("f") else b"_D") + fmt.encode()
    if "stock_options" in row:
        return int(row["width"]), int(row["stock_options"], 0)
    if "string" in row:                     # "_s": a text the drawer gets by id (fn_9558)
        return int(row["width"]), b"_s"
    options = row["options"]
    width = len(options[0])
    if any(len(o) != width or "|" in o or not o.isascii() for o in options):
        raise PanelPatchError("options must be ASCII, without '|', all the same width")
    return width, b"_*" + b"|".join(o.encode() for o in options)

def _add_menu_row(img: bytearray, row: dict, strings: dict) -> None:
    page = int(row["page"], 0)
    tmpl, counts, recs = struct.unpack_from("<3I", img, page)
    n = counts >> 16
    if n < 1 or n > 15 or (counts & 0xFFFF) < n:
        raise PanelPatchError(f"no menu page descriptor at {page:#x}")
    last = struct.unpack_from("<5I", img, recs + REC_SIZE * (n - 1))
    if last[2] != NO_PARAM:
        raise PanelPatchError(f"page {page:#x}: last record is not BACK")

    label, line = row["label"], int(row["line"])
    col, param = int(row["column"]), int(row["param"])
    width, value = _value_string(row)
    if col < len(label) or col + width > 16:
        raise PanelPatchError("row does not fit in 16 columns")

    lines = _cstring(img, tmpl).decode("latin1").split("\n")
    if line >= len(lines) or lines[line].strip():
        raise PanelPatchError(f"page {page:#x}: template line {line} is not empty")
    lines[line] = label.ljust(col) + "_" * width
    new_tmpl = _append(img, "\n".join(lines).encode("latin1") + b"\0")

    def string(s: "bytes | int") -> int:
        if isinstance(s, int):              # already in the image
            return s
        if s not in strings:
            strings[s] = _append(img, s + b"\0")
        return strings[s]

    lab = string(label.encode())
    opt = string(value)
    item = _append(img, struct.pack("<4I", len(label) << 16 | line, lab,
                                    width << 16 | (col * 8) << 8 | line, opt))
    old = bytes(img[recs:recs + REC_SIZE * (counts & 0xFFFF)])
    new = struct.pack("<5I", REC_VALUE, item, param, 0, REC_HANDLER)
    k = REC_SIZE * (n - 1)                  # before BACK; trailing fields kept
    new_recs = _append(img, old[:k] + new + old[k:])
    old_tmpl_len = len(_cstring(img, tmpl)) + 1
    struct.pack_into("<3I", img, page, new_tmpl, counts + 0x10001, new_recs)
    _release(img, recs, len(old))
    _release(img, tmpl, old_tmpl_len)


def _page_descriptor(img: bytearray, page: dict, string, back: bool) -> int:
    """A page's template, items, records and descriptor: the title, rows on
    lines 2-6, and BACK on line 7 when `back`. Returns the descriptor."""
    rows = page["rows"]
    if not 1 <= len(rows) <= 5:
        raise PanelPatchError("a page holds 1-5 rows (lines 2-6)")
    lines = ["\\i" + page["title"].ljust(16)[:16], ""]
    recs = b""
    for n, row in enumerate(rows):
        line, label = 2 + n, row["label"]
        width, value = _value_string(row)
        col = int(row.get("column", 16 - width))
        if col < len(label) or col + width > 16:
            raise PanelPatchError(f"row {label!r} does not fit in 16 columns")
        lines.append(label.ljust(col) + "_" * width)
        lab = string(label.encode())
        opt = string(value)
        item = _append(img, struct.pack("<4I", len(label) << 16 | line, lab,
                                        width << 16 | (col * 8) << 8 | line, opt))
        recs += struct.pack("<5I", REC_VALUE, item, int(row["param"]), 0, REC_HANDLER)
    if back:
        recs += struct.pack("<5I", REC_BACK, BACK_ITEM, NO_PARAM, 0, 0)
    while len(lines) < 7:
        lines.append("")
    lines += ["    " if back else "", ""]
    tmpl = string("\n".join(lines).encode("latin1"))
    rec_addr = _append(img, recs)
    n = len(recs) // REC_SIZE
    return _append(img, struct.pack("<3I", tmpl, n << 16 | n, rec_addr))


def _add_menu_extra_page(img: bytearray, page: dict, strings: dict) -> None:
    def string(s: "bytes | int") -> int:
        if isinstance(s, int):
            return s
        if s not in strings:
            strings[s] = _append(img, s + b"\0")
        return strings[s]

    menu = int(page["menu"], 0)
    n, first = struct.unpack_from("<2I", img, menu)
    if not 1 <= n <= 8:
        raise PanelPatchError(f"no menu (pages, first page) pair at {menu:#x}")
    for k in range(n):
        _, counts, _ = struct.unpack_from("<3I", img, first + 12 * k)
        if not 1 <= counts >> 16 <= 15:
            raise PanelPatchError(f"menu {menu:#x}: no page descriptor at {first + 12 * k:#x}")
    desc = _page_descriptor(img, page, string, back=False)
    descs = bytes(img[first:first + 12 * n]) + bytes(img[desc:desc + 12])
    _release(img, desc, 12)
    struct.pack_into("<2I", img, menu, n + 1, _append(img, descs))


def _add_menu_page(img: bytearray, page: dict, strings: dict) -> None:
    def string(s: "bytes | int") -> int:
        if isinstance(s, int):              # already in the image
            return s
        if s not in strings:
            strings[s] = _append(img, s + b"\0")
        return strings[s]

    back_lay, back_str = struct.unpack_from("<2I", img, BACK_ITEM)
    if _cstring(img, back_str) != b"(BACK)<<":
        raise PanelPatchError(f"no (BACK)<< item at {BACK_ITEM:#x}")
    desc = _page_descriptor(img, page, string, back=True)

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
    # The row drawer reads an item's value half (+8, +12) for every record; a
    # null value string ends it there (0x250C). Stock link items are two words
    # that overlap the next item, whose label then reads as the value.
    item = _append(img, struct.pack("<4I", 16 << 16 | line, string(label), 0, 0))
    pair = _append(img, struct.pack("<2I", 1, desc))
    old = bytes(img[precs:precs + REC_SIZE * (pcounts & 0xFFFF)])
    k = REC_SIZE * pn                       # after the rows; trailing fields kept
    new_recs = _append(img, old[:k] + struct.pack("<5I", REC_LINK, item, NO_PARAM, pair, 0)
                       + old[k:])
    struct.pack_into("<3I", img, parent, ptmpl, pcounts + 0x10001, new_recs)
    _release(img, precs, len(old))


def _add_page(img: bytearray, page: dict, strings: dict) -> int:
    """A free-standing page (not linked from a menu; routines reach it through
    "page" relocs): the first `rows` records of a stock page copied as they
    are (same items, so they draw and edit as on that page), then display-only
    fields (type 0x269, the encoder never selects them): `fields`, each at a
    line, column and width with a value as for menu rows, and `copy_fields`,
    stock records of the same page by index. `template` is the eight lines of
    fixed text (field positions are '_', which the panel does not draw).
    Returns the address of a (1, page) menu pair."""
    def string(s: "bytes | int") -> int:
        if isinstance(s, int):
            return s
        if s not in strings:
            strings[s] = _append(img, s + b"\0")
        return strings[s]

    lines = page["template"]
    if len(lines) != 8 or any(len(t) > 16 for t in lines if "\\" not in t):  # (stock escaped lines as they are)
        raise PanelPatchError(f"page {page['key']}: template must be 8 lines of at most 16 characters")
    src = int(page["rows_from"], 0)
    _, counts, recs = struct.unpack_from("<3I", img, src)
    rows = int(page["rows"])
    if not 0 <= rows <= counts >> 16:
        raise PanelPatchError(f"page {src:#x} has only {counts >> 16} rows")
    out = bytes(img[recs:recs + REC_SIZE * rows])
    for f in page.get("fields", []):
        width, value = _value_string(f)
        line, col = int(f["line"]), int(f["column"])
        if not 1 <= col or col + width > 16:          # column 0 drops a "_s" text's first character
            raise PanelPatchError(f"field {f} does not fit (columns 1-15)")
        data = struct.pack("<4I", line, string(b""), width << 16 | (col * 8) << 8 | line, string(value))
        if ("item", data) not in strings:        # pages sharing fields share their items
            strings[("item", data)] = _append(img, data)
        out += struct.pack("<5I", REC_DISPLAY, strings[("item", data)], int(f["id"]), 0, REC_HANDLER)
    for k in page.get("copy_fields", []):
        rec = bytearray(img[recs + REC_SIZE * k:recs + REC_SIZE * (k + 1)])
        if page.get("copy_as_display"):          # a stock row, shown but not selectable
            struct.pack_into("<I", rec, 0, REC_DISPLAY)
        out += rec
    tmpl = string("\n".join(lines).encode("latin1"))
    rec_addr = _append(img, out)
    desc = _append(img, struct.pack("<3I", tmpl, rows << 16 | len(out) // REC_SIZE, rec_addr))
    return _append(img, struct.pack("<2I", 1, desc))


FREE_LIST = Path(__file__).resolve().parents[2] / "docs" / "data" / "panel_free_1.2.0.json"
UDF = b"\xde\xde"                         # Thumb UDF #0xDE: faults if executed


def dead_regions(img: bytes, path=FREE_LIST) -> list[tuple[int, int]]:
    """Stock code nothing reaches (analysis/panel_reach.py, checked under
    emulation), each region's bytes checked against the stock image's."""
    spec = json.loads(Path(path).read_text())
    out = []
    for r in spec["regions"]:
        a, b = int(r["start"], 0), int(r["end"], 0)
        if hashlib.sha256(bytes(img[a:b])).hexdigest() != r["sha256"]:
            raise PanelPatchError(f"free region {a:#x}-{b:#x} does not hold the stock bytes")
        out.append((a, b))
    return out


def apply_all(img: bytes, specs, reuse: bool = True, fill_free: bool = False) -> bytes:
    """Apply panel specs in order, drawing on one Space: with `reuse`, the
    unused stock regions and whatever the edits supersede take new data
    before the image grows. `fill_free` (test images) fills what is still
    free with UDF, so any jump into it faults."""
    out = Image(img)
    out.space = Space(dead_regions(img) if reuse else ())
    for spec in specs:
        out = _apply(out, spec)
    if fill_free:
        for a, b in out.space.free:
            out[a:b] = (UDF * ((b - a) // 2 + 1))[:b - a]
    return bytes(out)


def apply(img: bytes, spec: dict) -> bytes:
    """One spec, appending at the end (no free-space reuse)."""
    return bytes(_apply(bytearray(img), spec))


def _apply(img: bytearray, spec: dict) -> bytearray:
    for c in spec.get("code", []):          # in-place code edits, stock bytes checked
        addr, old, new = int(c["addr"], 0), bytes.fromhex(c["old"]), bytes.fromhex(c["new"])
        if len(old) != len(new):
            raise PanelPatchError(f"code edit at {addr:#x}: old and new differ in length")
        if bytes(img[addr:addr + len(old)]) != old:
            raise PanelPatchError(f"code edit at {addr:#x} ({c.get('label', '')}): "
                                  f"found {img[addr:addr + len(old)].hex()}, expected {old.hex()}")
        img[addr:addr + len(new)] = new
    if "option_string" in spec:
        _append_options(img, spec)
    strings: dict = {}
    for row in spec.get("menu_rows", []):
        _add_menu_row(img, row, strings)
    for page in spec.get("menu_pages", []):
        _add_menu_page(img, page, strings)
    for page in spec.get("menu_extra_pages", []):
        _add_menu_extra_page(img, page, strings)
    pages: dict = {}
    for page in spec.get("pages", []):
        pages[page["key"]] = _add_page(img, page, strings)
    for r in spec.get("routines", []):
        _add_routine(img, r, pages)
    return img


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
    dst = _append(img, new)
    for p in spec["pointers"]:
        a = int(p, 0)
        cur = struct.unpack_from("<I", img, a)[0]
        if cur != src:
            raise PanelPatchError(f"pointer at {a:#x} is {cur:#x}, expected {src:#x}")
        struct.pack_into("<I", img, a, dst)
    _release(img, src, len(old) + 1)
    return img


def option_count(img: bytes, pointer_addr: int) -> int:
    """Number of options in the string a menu item points to."""
    a = struct.unpack_from("<I", img, pointer_addr)[0]
    return _cstring(img, a).count(b"|") + 1
