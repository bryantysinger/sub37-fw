"""Code reachability in the panel (ARM Thumb-2) image.

Walks the code from every way in: the 155 vector table entries, and every
32-bit word anywhere in the image (or in the RAM init image) that is a Thumb
code address (odd, inside the image) and lands on a decodable instruction,
i.e. any function pointer. Follows direct branches, calls and TBB/TBH switch
tables (entry count from the bounds check before them). Then lists the
regions no walk reached, with what they look like (code with a prologue,
literal data, padding) and whether anything in the image points into them.

    python analysis/panel_reach.py [image.bin] [--json out.json]

Conservative by construction: any odd word that happens to equal a code
address counts as a pointer, so some dead code may be kept, but nothing
reachable is reported free unless something jumps to it in a way this walk
does not follow (computed jumps other than TBB/TBH, or code addresses built
in registers with arithmetic). Regions are reported, not freed.
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path

from capstone import CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB, Cs
from capstone import arm_const as C

ROOT = Path(__file__).resolve().parents[1]
STOCK = ROOT / "work" / "extract" / "panel_arm_1.2.0_00000000.bin"
VECTORS = 155


class Walk:
    def __init__(self, img: bytes, ram_init: bytes = b""):
        self.img = img
        self.md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
        self.md.detail = True
        self.code: dict[int, int] = {}        # instruction address -> size
        self.data: set[int] = set()           # bytes read as literals / tables
        self.calls: set[int] = set()          # function entries
        self.ram_init = ram_init

    def insn(self, a):
        return next(self.md.disasm(self.img[a:a + 4], a), None)

    def roots(self):
        out = set()
        for k in range(1, VECTORS):
            v = struct.unpack_from("<I", self.img, 4 * k)[0]
            if v & 1 and v < len(self.img):
                out.add(v & ~1)
        for blob in (self.img, self.ram_init):
            for a in range(0, len(blob) - 3, 2):
                v = struct.unpack_from("<I", blob, a)[0]
                if v & 1 and 0x26C <= v < len(self.img) and self.insn(v & ~1) is not None:
                    out.add(v & ~1)
        return out

    def run(self):
        todo = list(self.roots())
        self.calls |= set(todo)
        for a in range(0, 4 * VECTORS):
            self.data.add(a)
        while todo:
            a = todo.pop()
            it_left = 0
            while a not in self.code and a < len(self.img):
                i = self.insn(a)
                if i is None:
                    break
                self.code[a] = i.size
                m, ops = i.mnemonic, i.operands
                cond = it_left > 0                 # inside an IT block: conditional
                if it_left:
                    it_left -= 1
                if m.startswith("it") and len(m) <= 5 and set(m[2:]) <= {"t", "e"}:
                    it_left = len(m) - 1
                # literal loads and adr: data
                for op in ops:
                    if op.type == C.ARM_OP_MEM and op.mem.base == C.ARM_REG_PC:
                        t = ((a + 4) & ~3) + op.mem.disp
                        self.data.update(range(t, t + 8))
                if m.startswith("adr"):
                    t = ((a + 4) & ~3) + ops[1].imm if ops[1].type == C.ARM_OP_IMM else None
                    if t is not None:
                        self.data.add(t)
                if m in ("tbb", "tbh"):
                    n = self._switch_count(a)
                    w = 1 if m == "tbb" else 2
                    base = a + 4
                    for k in range(n):
                        off = self.img[base + k] if w == 1 else struct.unpack_from("<H", self.img, base + 2 * k)[0]
                        self.data.update(range(base + w * k, base + w * k + w))
                        todo.append(base + 2 * off)
                    break
                tgt = None
                if m in ("b", "b.w", "bl", "cbz", "cbnz") or (m.startswith("b") and len(m) <= 5
                                                               and m not in ("bx", "blx", "bic", "bics", "bfi", "bfc")
                                                               and ops and ops[-1].type == C.ARM_OP_IMM):
                    if ops and ops[-1].type == C.ARM_OP_IMM:
                        tgt = ops[-1].imm
                if tgt is not None:
                    todo.append(tgt)
                    if m == "bl":
                        self.calls.add(tgt)
                if not cond and (m in ("b", "b.w", "bx")
                                 or (m.startswith("pop") and "pc" in i.op_str)
                                 or (m.startswith("ldm") and "pc" in i.op_str)
                                 or (m.startswith("ldr") and i.op_str.startswith("pc"))
                                 or (m in ("mov",) and i.op_str.startswith("pc"))):
                    break
                a += i.size
        return self

    def _switch_count(self, a):
        # look back for "cmp rX, #N" followed by a bhi/bhs: N + 1 entries
        b = a
        for _ in range(8):
            b -= 2
            i = self.insn(b)
            if i is None:
                continue
            if i.mnemonic.startswith("cmp") and i.operands[-1].type == C.ARM_OP_IMM:
                return i.operands[-1].imm + 1
        raise RuntimeError(f"switch at {a:#x}: no bound found")

    def covered(self) -> bytearray:
        cov = bytearray(len(self.img))
        for a, n in self.code.items():
            cov[a:a + n] = b"\1" * n
        for a in self.data:
            if a < len(cov):
                cov[a] = 1
        return cov


def gaps(img, cov, min_len=16):
    out, a = [], 0
    while a < len(img):
        if cov[a]:
            a += 1
            continue
        b = a
        while b < len(img) and not cov[b]:
            b += 1
        if b - a >= min_len:
            out.append((a, b))
        a = b
    return out


def describe(w: Walk, a, b):
    blob = w.img[a:b]
    if set(blob) <= {0, 0xFF}:
        return "padding"
    pro = 0
    for k in range(a, b - 1, 2):
        i = w.insn(k)
        if i is not None and i.mnemonic.startswith("push") and "lr" in i.op_str:
            pro += 1
    txt = sum(32 <= c < 127 for c in blob) / len(blob)
    refs = [r for r in range(0, len(w.img) - 3, 2)
            if a <= (struct.unpack_from("<I", w.img, r)[0] & ~1) < b and not (a <= r < b)]
    kind = "text" if txt > 0.8 else ("code?" if pro else "data?")
    return kind, pro, refs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image", nargs="?", default=str(STOCK))
    ap.add_argument("--json")
    ap.add_argument("--min", type=int, default=32)
    a = ap.parse_args()
    img = Path(a.image).read_bytes()
    w = Walk(img).run()
    cov = w.covered()
    total = 0
    rows = []
    for s, e in gaps(img, cov, a.min):
        d = describe(w, s, e)
        if d == "padding":
            continue
        kind, pro, refs = d
        rows.append({"start": s, "end": e, "len": e - s, "kind": kind, "prologues": pro,
                     "pointers_in": [hex(r) for r in refs[:6]]})
        total += e - s
    for r in rows:
        print(f"{r['start']:#07x}-{r['end']:#07x} {r['len']:6d} {r['kind']:6s} "
              f"push*{r['prologues']:<3d} refs {r['pointers_in']}")
    print(f"code {sum(w.code.values())} bytes reached, {len(w.calls)} functions; "
          f"unreached regions >= {a.min} bytes: {len(rows)}, {total} bytes")
    if a.json:
        Path(a.json).write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    sys.exit(main())


# Regions of stock 1.2.0 code nothing reaches, reviewed by hand (2026-12-12)
# and checked under emulation (filled with UDF: boot, every UI mode drawn,
# the display and menu buttons pressed and held, no fault). What they are:
DEAD_1_2_0 = [
    (0x3086, 0x3180, "heap: realloc (calls the allocator 0x2F64 for a null pointer)"),
    (0x3190, 0x31D4, "heap: same family as realloc (aligned allocation)"),
    (0x31E0, 0x32A4, "heap: same family, continued"),
    (0x36B8, 0x3840, "display: unused text-drawing wrappers (8 functions)"),
    (0x3864, 0x39C4, "display: unused text-drawing wrappers (13 functions)"),
    (0x5682, 0x5694, "unused stub (b.w to 0x56D8) and a caller of it"),
    (0x56D8, 0x571C, "unused function (allocates 16 bytes through a hook)"),
    (0x5DFC, 0x5E52, "unused one-line methods"),
    (0x5E5C, 0x5E66, "unused one-line method"),
    (0x5E70, 0x5E7A, "unused one-line method"),
    (0x5E84, 0x5E8E, "unused one-line method"),
    (0x5E98, 0x5EB4, "unused one-line methods"),
    (0x69EA, 0x6A30, "unused function after the C++ constructor loop"),
]


def write_free_list(img: bytes, path):
    """docs/data/panel_free_1.2.0.json: the regions, checked here to be
    unreached and unreferenced, with their stock bytes' SHA-256."""
    import hashlib
    w = Walk(img).run()
    cov = w.covered()
    regions = []
    for a, b, what in DEAD_1_2_0:
        if any(cov[a:b]):
            raise SystemExit(f"{a:#x}-{b:#x} is reached")
        refs = [r for r in range(0, len(img) - 3, 2)
                if a <= (struct.unpack_from("<I", img, r)[0] & ~1) < b and not (a <= r < b)]
        if refs:
            raise SystemExit(f"{a:#x}-{b:#x} is pointed to from {refs[:4]}")
        regions.append({"start": f"{a:#x}", "end": f"{b:#x}", "bytes": b - a, "what": what,
                        "sha256": hashlib.sha256(img[a:b]).hexdigest()})
    Path(path).write_text(json.dumps({"image": "panel 1.2.0 (stock)", "tool": "analysis/panel_reach.py",
                                      "total": sum(r["bytes"] for r in regions),
                                      "regions": regions}, indent=1) + "\n")
