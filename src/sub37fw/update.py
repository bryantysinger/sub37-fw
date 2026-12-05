"""Flash-data messages: the 16-word file header and 136-word records.

Layout as recovered from the 1.1.0 and 1.2.0 update files (field names are
working labels; anything marked "unknown" has only been observed, not
explained).

File header, 16 words::

    0   type        0x12 main (C28x) data, 0x32 panel (ARM) data,
                    0x31 panel announce (header only, sent in step 3)
    1   0x0010      header length in words
    2   count       main: 128-word pages in the programmed region (0x300);
                    panel: number of Intel HEX data lines (EOF line excluded)
    3   0
    4   0x0037      product ("37")
    5   1           unknown
    6   1           unknown
    7   rev         1 in 1.1.0, 2 in 1.2.0 (unknown meaning)
    8   0
    9   0
    10  0xFFFF
    11  0
    12  value lo    panel: image length in bytes
    13  value hi    main: C28x entry point. 0x3ED621 in 1.2.0 and 0x3ED401
                    in 1.1.0; both point at identical code that matches the
                    opening of TI's _c_int00 (MOV SP,#0x400; SPM 0; SETC
                    OBJMODE; CLRC AMODE; SETC M0M1MAP)
    14  checksum    sum of words 0..13, mod 2**16
    15  0

Record, 136 words::

    0   type        0x13 main, 0x33 panel
    1   0x0088      record length in words (136)
    2   n           payload words used
    3   0
    4   addr lo     main: C28x word address; panel: Intel HEX line address
    5   addr hi
    6   checksum    sum of words 0..5 plus the payload, mod 2**16
                    (panel records have a quirk, see panel_checksum())
    7.. payload     main: raw 16-bit program words;
                    panel: one ASCII Intel HEX line, one char per word
        padding     zero words up to 136
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from .sysex import Gap, Message, Words

HEADER_WORDS = 16
RECORD_WORDS = 136
RECORD_PAYLOAD = RECORD_WORDS - 7

HDR_MAIN = 0x12
HDR_PANEL_ANNOUNCE = 0x31
HDR_PANEL = 0x32
REC_MAIN = 0x13
REC_PANEL = 0x33

# Gap byte patterns, copied from Moog's files.
_PACE = bytes(64) + b"\x01"
PREAMBLE = bytes([0x00]) + bytes(9) + b"\x02" + bytes(66) + b"\x01" + _PACE
assert len(PREAMBLE) == 143
GAP_BEFORE_RECORD = {REC_MAIN: _PACE, REC_PANEL: _PACE * 3}
GAP_TRAILER = _PACE


def wsum(words: Sequence[int]) -> int:
    return sum(words) & 0xFFFF


@dataclass
class Header:
    type: int
    count: int
    rev: int
    value: int
    # None means "sum of words 0..13", which holds for main and panel data
    # headers. The panel announce header (type 0x31) uses some other rule
    # that is not yet known, so its stock checksum is carried explicitly.
    checksum: Optional[int] = None

    def to_words(self) -> List[int]:
        w = [self.type, HEADER_WORDS, self.count, 0, 0x37, 1, 1, self.rev,
             0, 0, 0xFFFF, 0, self.value & 0xFFFF, self.value >> 16]
        return w + [wsum(w) if self.checksum is None else self.checksum, 0]

    @classmethod
    def from_words(cls, w: List[int]) -> "Header":
        if len(w) != HEADER_WORDS:
            raise ValueError(f"header has {len(w)} words")
        h = cls(type=w[0], count=w[2], rev=w[7], value=w[12] | (w[13] << 16))
        if w[14] != wsum(w[:14]):
            h.checksum = w[14]
        if h.to_words() != list(w):
            raise ValueError("header does not match the known layout: "
                             + " ".join(f"{x:04x}" for x in w))
        return h


@dataclass
class Record:
    type: int
    addr: int
    payload: List[int]
    checksum: int
    # Words after the payload. Zero in main records; in panel records Moog's
    # encoder left stale line-buffer text here (see panel_checksum()).
    padding: Optional[List[int]] = None

    def to_words(self) -> List[int]:
        n = len(self.payload)
        if n > RECORD_PAYLOAD:
            raise ValueError(f"record payload too long: {n}")
        w = [self.type, RECORD_WORDS, n, 0, self.addr & 0xFFFF, self.addr >> 16,
             self.checksum] + list(self.payload)
        pad = self.padding if self.padding is not None else [0] * (RECORD_WORDS - len(w))
        if len(w) + len(pad) != RECORD_WORDS:
            raise ValueError("bad padding length")
        return w + list(pad)

    def head(self) -> List[int]:
        return self.to_words()[:6]

    @classmethod
    def from_words(cls, w: List[int]) -> "Record":
        if len(w) != RECORD_WORDS or w[1] != RECORD_WORDS or w[3] != 0:
            raise ValueError("record does not match the known layout")
        n = w[2]
        pad = list(w[7 + n:])
        return cls(type=w[0], addr=w[4] | (w[5] << 16), payload=list(w[7:7 + n]),
                   checksum=w[6], padding=pad if any(pad) else None)


def main_checksum(rec: Record) -> int:
    return wsum(rec.head() + rec.payload)


def panel_checksum(rec: Record) -> int:
    """Checksum as Moog's encoder computed it for panel records.

    The encoder kept each Intel HEX line in a 129-word buffer that it reused
    without clearing, sent the whole buffer, and summed n+1 of its words. So
    after a short line the record carries stale text from earlier, longer
    lines in its padding, and the checksum includes the first stale word.
    Only the last two lines of a panel file (the short final data line and
    the EOF line) are affected. Whether the unit checks this word at all is
    unknown; rebuilt files reproduce it so they match Moog's byte for byte.
    """
    stale = rec.padding[0] if rec.padding else 0
    return wsum(rec.head() + rec.payload + [stale])


@dataclass
class FlashMessage:
    header: Header
    records: List[Record]

    def to_message(self) -> Message:
        segs = [Gap(PREAMBLE), Words(self.header.to_words())]
        for r in self.records:
            segs += [Gap(GAP_BEFORE_RECORD[r.type]), Words(r.to_words())]
        segs.append(Gap(GAP_TRAILER))
        return Message(segs)

    def checksum_report(self) -> Tuple[int, int]:
        """(records checked, records whose checksum matched the expected rule)."""
        ok = 0
        for r in self.records:
            want = main_checksum(r) if r.type == REC_MAIN else panel_checksum(r)
            ok += want == r.checksum
        return len(self.records), ok

    @classmethod
    def from_message(cls, msg: Message) -> "FlashMessage":
        segs = msg.segments
        if not segs or not isinstance(segs[0], Gap) or segs[0].data != PREAMBLE:
            raise ValueError("unexpected preamble")
        header = Header.from_words(segs[1].words)
        records: List[Record] = []
        i = 2
        while i + 1 < len(segs):
            gap, words = segs[i], segs[i + 1]
            rec = Record.from_words(words.words)
            if gap.data != GAP_BEFORE_RECORD.get(rec.type):
                raise ValueError(f"unexpected gap before record {len(records)}")
            records.append(rec)
            i += 2
        if i != len(segs) - 1 or segs[i].data != GAP_TRAILER:
            raise ValueError("unexpected trailer")
        return cls(header, records)


ENTER_UPDATE = Message([Gap(b"\x11")])
