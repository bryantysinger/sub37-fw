"""Rebuild and print the CLA modulation graph of the 1.2.0 main image.

The main processor's CLA runs a small graph interpreter (task 7 at 0x901E):
a ring of chains headed at 0x81E0, each a linked list of nodes in CLA data
RAM (0x8000-0x8FFF). Node layout: [next, MSTF (2 words, handler address in
bits 12-27), operands...]. The graph is wired at start-up by fn_3e2ae0, which
this script runs in analysis/c28x_textemu.py on the cinit RAM image.

With --cla-dis OUT it also writes a disassembly of the CLA program (copied
from flash 0x3EDD14-0x3EE67F to 0x9000 by fn_3e30e7), using TI's dis2000
from $TI_CGT_C2000.

usage: python analysis/cla_graph.py work/c28x/main_annotated.dis \
           work/cinit/ram_init.bin work/extract/main_c28x_1.2.0_3d8000.bin \
           [--cla-dis OUT]
"""

import argparse
import os
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from c28x_textemu import Emu, f2u, u2f

CLA_SRC, CLA_END, CLA_BASE = 0x3EDD14, 0x3EE680, 0x9000
HANDLERS = {
    0x9090: "mul      out = *a * *b",
    0x9196: "ctl      out = *k + (*v - *k) * *amt",
}


def build(dis, ram, flash):
    e = Emu(dis, ram, flash)
    e.stub(0x3E2A15)          # EPWM/GPIO setup
    e.stub(0x3E2A76)          # GPIO mux setup

    def div(e):
        a, b = u2f(e.f[0]), u2f(e.f[1])
        e.f[0] = f2u(a / b if b else 0.0)
    e.stub(0x3ECF84, div)     # float divide (library)
    e.call(0x3E2AE0)
    return e.mem


def walk(mem):
    rd = lambda a: mem.get(a, 0)
    rd32 = lambda a: rd(a) | rd(a + 1) << 16
    chains, c = [], rd(0x81E0)
    while c not in chains:
        chains.append(c)
        c = rd(c + 4)
    out = []
    for c in chains:
        n, nodes = rd(c), []
        while n and n not in [x for x, _ in nodes] and len(nodes) < 200:
            nodes.append((n, rd32(n + 2) >> 12 & 0xFFFF))
            n = rd(n)
        out.append((c, nodes))
    return out, rd, rd32


def cla_dis(flash, out):
    b = os.environ.get("TI_CGT_C2000")
    if not b:
        sys.exit("set TI_CGT_C2000 for --cla-dis")
    img = Path(flash).read_bytes()
    lo, hi = (CLA_SRC - 0x3D8000) * 2, (CLA_END - 0x3D8000) * 2
    w = struct.unpack(f"<{(hi - lo) // 2}H", img[lo:hi])
    with tempfile.TemporaryDirectory() as d:
        src = Path(d, "cla.asm")
        lines = ['\t.sect "Cla1Prog"', "\tMNOP"]
        lines += ["\t.word " + ",".join(f"0x{x:04x}" for x in w[i:i + 8]) for i in range(0, len(w), 8)]
        src.write_text("\n".join(lines) + "\n")
        subprocess.run([f"{b}/bin/cl2000", "-v28", "--float_support=fpu32", "--cla_support=cla0",
                        "-c", str(src), f"--output_file={d}/cla.obj"], check=True, capture_output=True)
        raw = subprocess.run([f"{b}/bin/dis2000", f"{d}/cla.obj"], check=True,
                             capture_output=True, text=True).stdout
    res = []
    for ln in raw.splitlines():
        m = re.match(r"([0-9a-f]{8})(\s+.*)", ln)
        if m and int(m.group(1), 16) >= 2:
            res.append(f"{int(m.group(1), 16) - 2 + CLA_BASE:05x}{m.group(2)}")
    Path(out).write_text("\n".join(res) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dis")
    ap.add_argument("ram")
    ap.add_argument("flash")
    ap.add_argument("--cla-dis")
    a = ap.parse_args()
    mem = build(a.dis, a.ram, a.flash)
    chains, rd, _ = walk(mem)
    for c, nodes in chains:
        print(f"chain {c:04x}: " + " ".join(f"{n:04x}:{h:04x}" for n, h in nodes))
    seen = sorted({n for _, ns in chains for n, h in ns if h == 0x9090})
    print("\nmultiply nodes (out at node+8):")
    for n in seen:
        print(f"  {n:04x}: {rd(n + 4):04x} x {rd(n + 6):04x} -> {n + 8:04x}")
    seen = sorted({n for _, ns in chains for n, h in ns if h == 0x9196})
    print("\ncontrol factors (out at node+10):")
    for n in seen:
        print(f"  {n:04x}: k={rd(n + 4):04x} v={rd(n + 6):04x} amt={rd(n + 8):04x} -> {n + 10:04x}")
    if a.cla_dis:
        cla_dis(a.flash, a.cla_dis)


if __name__ == "__main__":
    main()
