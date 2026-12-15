"""Whole-image sizing of space in the C28x main image that nothing reaches.

Uses c28x_reach's walk (same roots: entry point, stored code pointers in
flash and the initial RAM image, address immediates in reachable code). On
top of that, every word of the image is classed:

  reached     an instruction the walk reaches
  freed       reachable only through the parser hexscan replaces
  referenced  not executed, but some reachable instruction loads an address
              in it, or a stored 32-bit value in flash or RAM points into it
              (tables, strings, data)
  orphan      neither: candidate free space, code or data

Referenced runs are attributed to the first word an address points at; a
run is referenced if any address lands inside it. Erased words (0xFFFF) at
the end are reported apart.

usage: python analysis/c28x_space.py work/c28x/main_annotated.dis \
           work/extract/main_c28x_1.2.0_3d8000.bin work/cinit/ram_init.bin [--json out.json]
"""

from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import c28x_reach as R

IMG_END = 0x3EFADE           # 1.2.0's code and data end (notes.md, "Flash use")
ADDR = re.compile(r"\b(?:0x)?(3[def][0-9a-f]{4})\b")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("listing")
    ap.add_argument("image")
    ap.add_argument("ram_init")
    ap.add_argument("--json")
    ap.add_argument("--min", type=int, default=8, help="smallest orphan run to list")
    a = ap.parse_args(argv)
    ins, order, size = R.load_listing(a.listing)
    img = open(a.image, "rb").read()
    w = struct.unpack("<%dH" % (len(img) // 2), img)
    rw = struct.unpack("<%dH" % (len(open(a.ram_init, "rb").read()) // 2), open(a.ram_init, "rb").read())
    excl = 0x3ED534

    imm_src = []
    for addr, text in ins.items():
        op = text.split()[0] if text else ""
        if op in ("LCR", "LC", "FFC", "LB") or R.REL.match(text):
            continue
        for t in R.ABS.findall(text):
            v = int(t, 16)
            if R.CODE_LO <= v < R.CODE_HI and v in ins:
                imm_src.append((addr, v))
    ptr_roots = R.pointer_roots(w, R.CODE_LO, ins) | R.pointer_roots(rw, 0, ins)
    block = frozenset({excl})

    def closure(starts):
        reach = R.walk(starts, ins, size, block=block)
        while True:
            extra = {v for s, v in imm_src if s in reach and v not in reach and v != excl}
            if not extra:
                return reach
            reach |= R.walk(extra, ins, size, block=block)

    keep = closure(({R.ENTRY} | ptr_roots | R.ram_roots(ins)) - {excl})
    via = R.walk([excl], ins, size) - keep

    n = IMG_END - R.CODE_LO
    cls = ["orphan"] * n
    for x in keep:
        for k in range(size[x]):
            if x + k < IMG_END:
                cls[x + k - R.CODE_LO] = "reached"
    for x in via:
        for k in range(size[x]):
            if x + k < IMG_END:
                cls[x + k - R.CODE_LO] = "freed"

    # Addresses any reachable code or stored data points at (data, not calls).
    targets = set()
    for x in keep:
        for t in ADDR.findall(ins[x]):
            v = int(t, 16)
            if R.CODE_LO <= v < IMG_END:
                targets.add(v)
    for words in (w, rw):
        for i in range(len(words) - 1):
            v = words[i] | (words[i + 1] << 16)
            if R.CODE_LO <= v < IMG_END:
                targets.add(v)
    # Runs of non-reached, non-freed words.
    runs = []
    i = 0
    while i < n:
        if cls[i] in ("reached", "freed"):
            i += 1
            continue
        j = i
        while j < n and cls[j] not in ("reached", "freed"):
            j += 1
        runs.append([R.CODE_LO + i, R.CODE_LO + j])
        i = j
    out = []
    for s, e in runs:
        hits = sorted(t for t in targets if s <= t < e)
        erased = all(w[k - R.CODE_LO] == 0xFFFF for k in range(s, e))
        kind = "erased" if erased else ("referenced" if hits else "orphan")
        code = sum(1 for k in range(s, e) if k in ins and ins[k].split()[0] in ("LRETR", "LCR", "MOVL", "MOV"))
        out.append({"start": s, "end": e, "words": e - s, "kind": kind, "refs": len(hits),
                    "first_ref": hits[0] if hits else None, "codelike": code})
    tot = {}
    for r in out:
        tot[r["kind"]] = tot.get(r["kind"], 0) + r["words"]
    print(f"image {n} words: reached {cls.count('reached')}, freed (parser) {cls.count('freed')}, "
          + ", ".join(f"{k} {v}" for k, v in sorted(tot.items())))
    orph = [r for r in out if r["kind"] == "orphan" and r["words"] >= a.min]
    print(f"orphan runs >= {a.min} words: {len(orph)}, {sum(r['words'] for r in orph)} words")
    for r in sorted(orph, key=lambda r: -r["words"])[:40]:
        print(f"  {r['start']:#08x}-{r['end'] - 1:#08x} {r['words']:5d} words, code-like {r['codelike']}")
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())


def functions_report(listing, runs_json, out=None):
    """Unreached functions: a function start (fn_ label) inside an orphan run,
    its extent up to the next label or the run's end, its callers and which
    of them are themselves unreached. Groups chains whose callers are all
    unreached; a chain whose head nobody calls or points at is dead code."""
    import re as _re
    runs = json.load(open(runs_json))
    orphan = [(r["start"], r["end"]) for r in runs if r["kind"] == "orphan"]

    def in_orphan(a):
        return any(s <= a < e for s, e in orphan)
    labels, calls = [], {}
    cur = None
    for line in open(listing):
        m = _re.match(r"^fn_([0-9a-f]{6}):", line)
        if m:
            cur = int(m.group(1), 16)
            labels.append(cur)
            continue
        m = _re.match(r"^([0-9a-f]{8})\s+[0-9a-f]{4}\s+(LCR|LB|LC|FFC)\s+fn_([0-9a-f]{6})", line)
        if m:
            calls.setdefault(int(m.group(3), 16), []).append(int(m.group(1), 16))
    labels.sort()
    rows = []
    for i, f in enumerate(labels):
        if not in_orphan(f):
            continue
        end = labels[i + 1] if i + 1 < len(labels) else IMG_END
        end = min(end, next(e for s, e in orphan if s <= f < e))
        cs = calls.get(f, [])
        rows.append({"fn": f, "words": end - f, "callers": len(cs),
                     "reached_callers": sum(1 for c in cs if not in_orphan(c))})
    return rows
