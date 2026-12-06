"""Apply a word-level patch (JSON spec) to a main C28x image.

Spec format (see patches/*/build.py):
  {"name", "base_version",
   "provides": ["sscanf"],                       (optional)
   "blocks": [{"addr": "0x3efade", "words": "2901 be06 ...", "expect": "erased"}],
   "hooks":  [{"label", "addr", "old": "767d af8f", "new": "767e fae9"}]}

Addresses are hex strings; word lists are space-separated hex words.

A block's "expect" says what it may overwrite:
  "erased"            flash that is 0xFFFF in the stock image
  "reclaimed:<name>"  code retired by a patch that "provides" <name>, which
                      must be in the same build; the block must lie inside
                      that name's free-space map (docs/data/free_space_<name>_<version>.json)

Every write is checked against what the stock image holds, so a spec can only
be applied to the release it was built for, and apply_all() refuses two
patches that write the same word.
"""

from __future__ import annotations

import json
from pathlib import Path

from .images import MainImage

FREE_MAPS = Path(__file__).resolve().parents[2] / "docs" / "data"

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


def free_map(name: str, version: str) -> list[tuple[int, int]]:
    path = FREE_MAPS / f"free_space_{name}_{version}.json"
    if not path.is_file():
        raise PatchError(f"no free-space map for {name!r} ({path.name})")
    d = json.loads(path.read_text())
    return [(int(r["start"], 16), int(r["end_exclusive"], 16)) for r in d["runs"]]


def footprint(spec: dict) -> list[tuple[int, int, str]]:
    out = [(b["addr"], b["addr"] + len(b["words"]), f"block at {b['addr']:#x}") for b in spec.get("blocks", [])]
    out += [(h["addr"], h["addr"] + len(h["new"]), h.get("label", f"hook at {h['addr']:#x}"))
            for h in spec.get("hooks", [])]
    return out


def apply_all(img: MainImage, specs: list[dict], version: str) -> MainImage:
    """Apply several specs, refusing overlaps and unprovided reclaimed space."""
    provided = {p for s in specs for p in s.get("provides", [])}
    seen: list[tuple[int, int, str, str]] = []
    for s in specs:
        for lo, hi, what in footprint(s):
            for lo2, hi2, what2, name2 in seen:
                if lo < hi2 and lo2 < hi:
                    raise PatchError(f"{s['name']}: {what} overlaps {name2}: {what2}")
            seen.append((lo, hi, what, s["name"]))
        for b in s.get("blocks", []):
            exp = b.get("expect", "erased")
            if exp.startswith("reclaimed:"):
                name = exp.split(":", 1)[1]
                if name not in provided:
                    raise PatchError(f"{s['name']}: block at {b['addr']:#x} needs a patch providing {name!r} in the same build")
                lo, hi = b["addr"], b["addr"] + len(b["words"])
                if not any(a <= lo and hi <= e for a, e in free_map(name, version)):
                    raise PatchError(f"{s['name']}: block {lo:#x}-{hi:#x} is not inside the {name!r} free-space map")
    for s in specs:
        img = apply(img, s)
    return img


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

        def reclaimed(addr, cur):
            pass                                # checked against the free-space map in apply_all

        exp = b.get("expect", "erased")
        if exp != "erased" and not exp.startswith("reclaimed:"):
            raise PatchError(f"unknown block expectation {exp!r}")
        put(b["addr"], b["words"], erased if exp == "erased" else reclaimed)

    for h in spec.get("hooks", []):
        def stock(addr, cur, h=h):
            if cur != h["old"]:
                raise PatchError(f"{h.get('label', '')} at {addr:#x}: expected "
                                 f"{[hex(w) for w in h['old']]}, found {[hex(w) for w in cur]}")
        put(h["addr"], h["new"], stock)

    return MainImage(img.base, words)
