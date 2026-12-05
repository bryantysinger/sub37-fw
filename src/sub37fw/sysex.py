"""Low-level codec for Moog Sub 37 / Subsequent 37 update SysEx.

Every update message starts with ``F0 04 0C`` (Moog manufacturer ID, Sub 37
device ID) and ends with ``F7``. Between those, the body is a sequence of

* **word runs**: 16-bit words, each sent as three bytes
  ``0x40 | w[15:12], w[11:6], w[5:0]``
* **gaps**: any other 7-bit bytes (mostly ``00`` with an occasional
  ``01``/``02``). These look like pacing/sync padding that gives the unit time
  to erase and program flash between records.

The segment model here is lossless: parsing then re-serialising any message
reproduces it byte for byte.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterator, List, Union

SYSEX_START = 0xF0
SYSEX_END = 0xF7
MOOG_PREFIX = bytes([0xF0, 0x04, 0x0C])


def encode_word(w: int) -> bytes:
    if not 0 <= w <= 0xFFFF:
        raise ValueError(f"word out of range: {w:#x}")
    return bytes([0x40 | (w >> 12), (w >> 6) & 0x3F, w & 0x3F])


def decode_word(b0: int, b1: int, b2: int) -> int:
    if b0 & 0xF0 != 0x40 or b1 > 0x3F or b2 > 0x3F:
        raise ValueError(f"not an encoded word: {b0:02x} {b1:02x} {b2:02x}")
    return ((b0 & 0x0F) << 12) | (b1 << 6) | b2


@dataclass
class Gap:
    data: bytes

    def to_bytes(self) -> bytes:
        return self.data


@dataclass
class Words:
    words: List[int] = field(default_factory=list)

    def to_bytes(self) -> bytes:
        return b"".join(encode_word(w) for w in self.words)


Segment = Union[Gap, Words]


@dataclass
class Message:
    """One SysEx message: ``F0 04 0C`` + segments + ``F7``."""

    segments: List[Segment]

    @property
    def command(self) -> int:
        """First body byte. 0x00 for flash data, 0x11 to enter update mode,
        0x09 for the preset-sized block in the 1.2.0 step-3 file."""
        first = self.segments[0]
        if isinstance(first, Gap) and first.data:
            return first.data[0]
        raise ValueError("message does not start with a command byte")

    def word_runs(self) -> List[List[int]]:
        return [s.words for s in self.segments if isinstance(s, Words)]

    def to_bytes(self) -> bytes:
        return MOOG_PREFIX + b"".join(s.to_bytes() for s in self.segments) + bytes([SYSEX_END])

    @classmethod
    def from_bytes(cls, msg: bytes) -> "Message":
        if not msg.startswith(MOOG_PREFIX) or msg[-1] != SYSEX_END:
            raise ValueError("not a Moog Sub 37 SysEx message")
        body = msg[len(MOOG_PREFIX):-1]
        segs: List[Segment] = []
        i = 0
        while i < len(body):
            b = body[i]
            if b & 0xF0 == 0x40:
                if i + 2 >= len(body):
                    raise ValueError(f"truncated word at body offset {i}")
                w = decode_word(body[i], body[i + 1], body[i + 2])
                if segs and isinstance(segs[-1], Words):
                    segs[-1].words.append(w)
                else:
                    segs.append(Words([w]))
                i += 3
            elif b < 0x80:
                if segs and isinstance(segs[-1], Gap):
                    segs[-1] = Gap(segs[-1].data + bytes([b]))
                else:
                    segs.append(Gap(bytes([b])))
                i += 1
            else:
                raise ValueError(f"unexpected byte {b:#04x} at body offset {i}")
        return cls(segs)


def split_messages(data: bytes) -> Iterator[bytes]:
    i = 0
    while True:
        s = data.find(bytes([SYSEX_START]), i)
        if s < 0:
            return
        e = data.find(bytes([SYSEX_END]), s)
        if e < 0:
            raise ValueError("unterminated SysEx message")
        yield data[s:e + 1]
        i = e + 1


def parse_file(data: bytes) -> List[Message]:
    return [Message.from_bytes(m) for m in split_messages(data)]


def serialize(messages: List[Message]) -> bytes:
    return b"".join(m.to_bytes() for m in messages)
