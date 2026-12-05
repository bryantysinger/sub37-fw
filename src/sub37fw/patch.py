"""Apply a word-level patch (JSON spec) to a main C28x image.

Spec format (see patches/*/build.py):
  {"name", "base_version",
   "blocks": [{"addr": "0x3efade", "words": "2901 be06 ...", "expect": "erased"}],
   "hooks":  [{"label", "addr", "old": "767d af8f", "new": "767e fae9"}]}

Addresses are hex strings; word lists are space-separated hex words.

Every write is checked against what the stock image holds, so a spec can only
be applied to the release it was built for.
"""

from __future__ import annotations

import json
from pathlib import Path

from .images import MainImage

# The update handler only accepts records in this range; 0x3EFBFA-0x3EFBFF
# hold the image checksum and valid flag, which the synth writes itself.
WRITABLE_END = 0x3EFBFA


class PatchError(ValueError):
    pass


def _words(s: str) -> list[int]:
    return [int(w, 16) for w in s.split()]


def load(path: str | Path) -> dict:
    spec = json.loads(Path(path).read_text())
    for b in spec.get("blocks", []):
        b["addr"], b["words"] = int(b["addr"], 16), _words(b["words"])
    for h in spec.get("hooks", []):
        h["addr"], h["old"], h["new"] = int(h["addr"], 16), _words(h["old"]), _words(h["new"])
    return spec


def apply(img: MainImage, spec: dict) -> MainImage:
    words = list(img.words)

    def put(addr: int, new: list[int], check) -> None:
        if addr < img.base or addr + len(new) > WRITABLE_END:
            raise PatchError(f"{addr:#x}+{len(new)} is outside the updatable range")
        off = addr - img.base
        if off + len(new) > len(words):
            raise PatchError(f"{addr:#x}+{len(new)} is past the end of the image")
        check(addr, words[off:off + len(new)])
        words[off:off + len(new)] = new

    for b in spec.get("blocks", []):
        def erased(addr, cur):
            if any(w != 0xFFFF for w in cur):
                raise PatchError(f"block at {addr:#x} is not erased in this image")
        put(b["addr"], b["words"], erased)

    for h in spec.get("hooks", []):
        def stock(addr, cur, h=h):
            if cur != h["old"]:
                raise PatchError(f"{h.get('label', '')} at {addr:#x}: expected "
                                 f"{[hex(w) for w in h['old']]}, found {[hex(w) for w in cur]}")
        put(h["addr"], h["new"], stock)

    return MainImage(img.base, words)
