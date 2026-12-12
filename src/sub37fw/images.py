"""Convert between flash-data messages and flat firmware images.

main  = TI C2000 (C28x) image. Word-addressed; the update programs words
        from 0x3D8000 in 128-word pages.
panel = ARM Cortex-M4F (TI LM4F/TM4C123 family, by its peripherals) image.
        Byte-addressed from 0; carried as Intel HEX text, 32 data bytes
        per line.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List

from . import sysex
from .update import (HDR_MAIN, HDR_PANEL, HDR_PANEL_ANNOUNCE, RECORD_PAYLOAD, REC_MAIN, REC_PANEL,
                     FlashMessage, Header, Record, main_checksum, panel_checksum)

MAIN_BASE = 0x3D8000
MAIN_PAGE = 128
PANEL_LINE = 32


@dataclass
class MainImage:
    base: int
    words: List[int]

    def to_bytes(self) -> bytes:
        """Little-endian 16-bit words, the C28x's native byte order."""
        return b"".join(w.to_bytes(2, "little") for w in self.words)

    @classmethod
    def from_bytes(cls, data: bytes, base: int = MAIN_BASE) -> "MainImage":
        if len(data) % 2:
            raise ValueError("main image must be a whole number of words")
        return cls(base, [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)])


def main_image_from_message(fm: FlashMessage) -> MainImage:
    mem: Dict[int, int] = {}
    for r in fm.records:
        if r.type != REC_MAIN:
            raise ValueError("not a main (C28x) record")
        for k, w in enumerate(r.payload):
            mem[r.addr + k] = w
    lo, hi = min(mem), max(mem)
    if len(mem) != hi - lo + 1:
        raise ValueError("main image has holes")
    return MainImage(lo, [mem[a] for a in range(lo, hi + 1)])


def main_message_from_image(img: MainImage, rev: int, entry: int,
                            region_pages: int = 0x300) -> FlashMessage:
    """Build a main data message. ``entry`` (header words 12-13) is the C28x
    entry point, the address of _c_int00; keep it in step with the image."""
    recs = []
    for off in range(0, len(img.words), MAIN_PAGE):
        r = Record(REC_MAIN, img.base + off, img.words[off:off + MAIN_PAGE], 0)
        r.checksum = main_checksum(r)
        recs.append(r)
    return FlashMessage(Header(HDR_MAIN, region_pages, rev, entry), recs)


def panel_hex_from_message(fm: FlashMessage) -> str:
    lines = []
    for r in fm.records:
        if r.type != REC_PANEL:
            raise ValueError("not a panel (ARM) record")
        lines.append(bytes(r.payload).decode("ascii"))
    return "".join(lines)


def parse_ihex(text: str) -> Dict[int, int]:
    mem: Dict[int, int] = {}
    base = 0
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        b = bytes.fromhex(ln[1:])
        if ln[0] != ":" or sum(b) & 0xFF:
            raise ValueError(f"bad Intel HEX line: {ln}")
        n, addr, typ = b[0], (b[1] << 8) | b[2], b[3]
        if typ == 0:
            for k in range(n):
                mem[base + addr + k] = b[4 + k]
        elif typ == 1:
            break
        elif typ == 4:
            base = ((b[4] << 8) | b[5]) << 16
        else:
            raise ValueError(f"unsupported Intel HEX record type {typ}")
    return mem


def panel_image_from_message(fm: FlashMessage) -> bytes:
    mem = parse_ihex(panel_hex_from_message(fm))
    if min(mem) != 0 or len(mem) != max(mem) + 1:
        raise ValueError("panel image is not contiguous from address 0")
    return bytes(mem[a] for a in range(len(mem)))


PANEL_FLASH_MAX = 0x10000      # the panel processor's flash (see below)


def ihex_lines(image: bytes) -> List[str]:
    """Intel HEX lines of a panel image, data records only.

    The panel image cannot pass 64 KB. The main processor sends the panel's
    ROM boot loader one download command (address 0, the whole length from
    the announce header) and then streams each line's data in order; the
    boot loader refuses a download past its flash (hardware, 2026-12-12: a
    72 KB image was not taken, the MIDI LED kept the slow "waiting" blink, the
    panel kept its old image), so the part has 64 KB. Line addresses would
    wrap past 0xFFFF; a type 04 record must never be sent (its callback
    0x3E62E9 starts a new download from address 0). docs/notes.md, "Panel
    update path"."""
    if len(image) > PANEL_FLASH_MAX:
        raise ValueError(f"panel image of {len(image)} bytes exceeds the panel's {PANEL_FLASH_MAX} bytes of flash")
    out = []
    for off in range(0, len(image), PANEL_LINE):
        chunk = image[off:off + PANEL_LINE]
        a = off & 0xFFFF
        rec = bytes([len(chunk), a >> 8, a & 0xFF, 0]) + chunk
        out.append(":" + rec.hex().upper() + f"{(-sum(rec)) & 0xFF:02X}\n")
    out.append(":00000001FF\n")
    return out


def panel_message_from_image(image: bytes, rev: int) -> FlashMessage:
    lines = ihex_lines(image)
    recs = []
    buf = [0] * RECORD_PAYLOAD  # emulates Moog's reused, never-cleared line buffer
    for i, ln in enumerate(lines):
        text = list(ln.encode("ascii"))
        buf[:len(text)] = text
        # The EOF line's record carries the image length as its address.
        addr = i * PANEL_LINE if i < len(lines) - 1 else len(image)
        pad = buf[len(text):]
        r = Record(REC_PANEL, addr, text, 0, pad if any(pad) else None)
        r.checksum = panel_checksum(r)
        recs.append(r)
    return FlashMessage(Header(HDR_PANEL, len(lines) - 1, rev, len(image)), recs)


def panel_announce(image: bytes, rev: int, checksum: int) -> FlashMessage:
    """Header-only message sent at the end of step 3, ahead of the panel data.

    Its checksum rule is not known yet (it is not the plain header sum), so
    the caller must supply it. Only stock values are known to be valid.
    """
    return FlashMessage(Header(HDR_PANEL_ANNOUNCE, len(ihex_lines(image)) - 1, rev,
                               len(image), checksum), [])


def restamp_announce(step3: bytes, checksum: "int | None", image: "bytes | None" = None) -> bytes:
    """Step 3 with the panel announce header's checksum replaced.

    checksum=None uses the plain header sum (words 0-13), the rule every other
    header follows. The synth does not check this field (tested 2026-12-06,
    docs/notes.md). If image is given, the header's line count and length are
    set for that panel image. Everything else in step 3 is kept byte for byte.
    """
    out = []
    found = 0
    for m in sysex.parse_file(step3):
        try:
            fm = FlashMessage.from_message(m)
        except ValueError:
            out.append(m)
            continue
        if fm.header.type == HDR_PANEL_ANNOUNCE:
            if image is not None:
                fm.header.count = len(ihex_lines(image)) - 1
                fm.header.value = len(image)
            fm.header.checksum = checksum
            found += 1
            out.append(fm.to_message())
        else:
            out.append(m)
    if found != 1:
        raise ValueError(f"expected one announce header in step 3, found {found}")
    return sysex.serialize(out)
