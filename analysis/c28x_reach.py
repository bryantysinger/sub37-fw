"""Instruction-level reachability for the C28x main image.

Finds code that is reachable only through a given function (by default the
scanf-style parser at 0x3ED534), i.e. code that could be reused if that
function were replaced.

Roots (every way code can be entered):
  - the entry point (_c_int00)
  - every immediate operand in the listing that lands in the code range
    (interrupt handlers registered at start-up, fast-call helpers, computed
    calls)
  - every 32-bit value in the flash image or the initial RAM image that lands
    in the code range (jump tables, C++ vtables, function-pointer tables)
False roots only keep more code, so the result is conservative.

Walk: fall-through, relative branches, LCR/FFC calls; returns (LRETR, LRET,
IRET, LB *XAR7) and unconditional branches end a path. The excluded function
is never entered from the other roots; a second walk from it gives the code it
alone reaches.

usage: python analysis/c28x_reach.py work/c28x/main_annotated.dis \
           work/extract/main_c28x_1.2.0_3d8000.bin work/cinit/ram_init.bin [--exclude 0x3ed534]
"""

from __future__ import annotations

import argparse
import json
import re
import struct
import sys

CODE_LO, CODE_HI = 0x3D8000, 0x3EFBFA
ENTRY = 0x3ED621
# Copied to RAM 0x50 at start-up (0x3ED1B7-0x3ED1BF) and run from there; its
# calls into flash are absolute, so every instruction in it is a root.
RAMFUNCS = (0x3EDAD1, 0x3EDD13)

HEAD = re.compile(r"^([0-9a-f]{8})\s+([0-9a-f]{4})\s+(\S.*)$")
CONT = re.compile(r"^([0-9a-f]{8})\s+([0-9a-f]{4})\s*$")
REL = re.compile(r"^(SBF?|BF?|BANZ|B)\s+(-?\d+)\s*,\s*(\S+)")
ABS = re.compile(r"(?:#0x|fn_|\b0x)([0-9a-f]{6})\b")


def load_listing(path):
    ins = {}          # addr -> mnemonic text
    order = []
    for line in open(path):
        line = line.rstrip("\n")
        m = HEAD.match(line)
        if m:
            a = int(m.group(1), 16)
            if CODE_LO <= a < CODE_HI:
                ins[a] = m.group(3).split(";")[0].strip()
                order.append(a)
    order.sort()
    size = {}
    for i, a in enumerate(order):
        nxt = order[i + 1] if i + 1 < len(order) else CODE_HI
        size[a] = max(1, min(nxt - a, 4))
    return ins, order, size


def successors(a, text, size):
    """(fallthrough?, [targets]) for the instruction at a."""
    op = text.split()[0] if text else ""
    targets = []
    nxt = a + size[a]
    if op in ("LRETR", "LRET", "IRET", "LRETE", "ESTOP0", "ESTOP1"):
        return False, []
    if op == "LB" and "*XAR7" in text:
        return False, []                      # return from FFC / computed jump
    if op in ("LCR", "LC") and "*XAR7" in text:
        return True, []                       # computed call: targets come from roots
    m = REL.match(text)
    if m:
        t = a + int(m.group(2))
        uncond = m.group(3).upper().startswith("UNC")
        return (not uncond), [t]
    if op in ("LCR", "LC", "FFC"):
        t = ABS.search(text)
        return True, ([int(t.group(1), 16)] if t else [])
    if op == "LB":
        t = ABS.search(text)
        return False, ([int(t.group(1), 16)] if t else [])
    return True, []


def walk(starts, ins, size, block=frozenset()):
    seen = set()
    stack = [s for s in starts if s in ins]
    while stack:
        a = stack.pop()
        if a in seen or a in block or a not in ins:
            continue
        seen.add(a)
        ft, ts = successors(a, ins[a], size)
        if ft:
            stack.append(a + size[a])
        stack.extend(t for t in ts if t in ins)
    return seen


def ram_roots(ins):
    return {a for a in ins if RAMFUNCS[0] <= a < RAMFUNCS[1]}


def pointer_roots(words, base, ins):
    out = set()
    for i in range(len(words) - 1):
        v = words[i] | (words[i + 1] << 16)
        if CODE_LO <= v < CODE_HI and v in ins:
            out.add(v)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("listing")
    ap.add_argument("image")
    ap.add_argument("ram_init")
    ap.add_argument("--exclude", default="0x3ed534")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    excl = int(a.exclude, 0)

    ins, order, size = load_listing(a.listing)
    img = open(a.image, "rb").read()
    w = struct.unpack("<%dH" % (len(img) // 2), img)
    r = open(a.ram_init, "rb").read()
    rw = struct.unpack("<%dH" % (len(r) // 2), r)

    # Address-loading immediates (not call or branch targets, which the walk
    # follows itself). Each counts as a root only once the instruction that
    # loads it is reachable.
    imm_src = []
    for addr, text in ins.items():
        op = text.split()[0] if text else ""
        if op in ("LCR", "LC", "FFC", "LB") or REL.match(text):
            continue
        for t in ABS.findall(text):
            v = int(t, 16)
            if CODE_LO <= v < CODE_HI and v in ins:
                imm_src.append((addr, v))
    imm_roots = {v for _, v in imm_src}
    ptr_roots = pointer_roots(w, CODE_LO, ins) | pointer_roots(rw, 0, ins)
    block = frozenset({excl})

    def closure(starts):
        reach = walk(starts, ins, size, block=block)
        while True:
            extra = {v for src, v in imm_src if src in reach and v not in reach and v != excl}
            if not extra:
                return reach
            reach |= walk(extra, ins, size, block=block)

    keep = closure(({ENTRY} | ptr_roots | ram_roots(ins)) - {excl})
    via = walk([excl], ins, size)
    free = sorted(via - keep)

    runs = []
    for x in free:
        end = x + size[x]
        if runs and x == runs[-1][1]:
            runs[-1][1] = end
        else:
            runs.append([x, end])
    total = sum(e - s for s, e in runs)
    print(f"roots: entry + {len(imm_roots)} immediates + {len(ptr_roots)} stored pointers")
    print(f"reachable without {excl:#x}: {sum(size[x] for x in keep)} words")
    print(f"reachable from {excl:#x}: {sum(size[x] for x in via)} words")
    print(f"reachable only through {excl:#x}: {total} words in {len(runs)} runs")
    for s, e in sorted(runs, key=lambda r: r[0] - r[1])[:25]:
        print(f"  {s:#08x}-{e - 1:#08x}  {e - s:5d} words")
    if a.json:
        json.dump({"exclude": excl, "total_words": total,
                   "runs": [[f"{s:#x}", f"{e:#x}", e - s] for s, e in runs]},
                  open(a.json, "w"), indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
