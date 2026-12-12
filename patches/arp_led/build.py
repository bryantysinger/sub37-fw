"""Compile the arp RATE LED patch with TI's C2000 compiler and write arp_led.json.

Usage:  TI_CGT_C2000=/path/to/ti-cgt-c2000_x.y.z python build.py

Needs hexscan in the same build: the code sits in flash that hexscan frees.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "arp_led"
BASE_VERSION = "1.2.0"
HOOKS = [                              # (label, call site, stock words, entry symbol, padding)
    ("arp tick: ARP RATE LED on at each beat (fn_3dfd53 -> fn_3df776)", 0x3DFDEC,
     [0x767D, 0xF776], "arp_led_beat", []),
    ("arp tick: LED on-time = beat period / 2 (MOVB XAR0,#0x1C; SFR ACC,1; MOVL *+XAR2[AR0],ACC)",
     0x3DFDF2, [0xD01C, 0xFF40, 0x1E92], "arp_led_ontime", [0x7700]),
]


def lcr(addr: int) -> list[int]:
    """C28x LCR #22-bit: 0x7640 | addr[21:16], addr[15:0]."""
    return [0x7640 | ((addr >> 16) & 0x3F), addr & 0xFFFF]


def hexwords(ws: list[int]) -> str:
    return " ".join(f"{w:04x}" for w in ws)


def run(cmd: list[str]) -> None:
    r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"{' '.join(cmd)}\n{r.stdout}{r.stderr}")


def main() -> int:
    cgt = os.environ.get("TI_CGT_C2000")
    if not cgt:
        sys.exit("set TI_CGT_C2000 to the TI C2000 code generation tools directory")
    cgt = Path(cgt)
    run([str(cgt / "bin/cl2000"), "-v28", "--float_support=fpu32", "-O2", "--abi=eabi",
         f"-I{cgt / 'include'}", f"{NAME}.c", "-z", f"{NAME}.cmd", "--entry_point=arp_led_beat",
         "--rom_model", "--disable_auto_rts", "-o", f"{NAME}.out", f"--map_file={NAME}.map"])
    mp = (HERE / f"{NAME}.map").read_text()

    def sym(name: str) -> int:
        return int(re.search(rf"^\S*\s+([0-9a-f]{{8}})\s+{name}\s*$", mp, re.M | re.I).group(1), 16)

    dis = subprocess.run([str(cgt / "bin/dis2000"), "--all", f"{NAME}.out"], cwd=HERE,
                         capture_output=True, text=True, check=True).stdout
    mem: dict[int, int] = {}
    for line in dis.splitlines():
        m = re.match(r"^([0-9a-f]{8})\s+([0-9a-f]{4})\b", line)
        if m:
            mem[int(m.group(1), 16)] = int(m.group(2), 16)
    lo, hi = min(mem), max(mem)
    if len(mem) != hi - lo + 1:
        sys.exit("patch sections are not contiguous")
    words = [mem[a] for a in range(lo, hi + 1)]
    spec = {
        "name": NAME,
        "short": "led",
        "description": "ARP RATE LED blinks only while the arp or sequencer is playing (on, with notes held "
                       "or latched), in short flashes; stock blinks it at the tempo even with the arp off, "
                       "on for half of each beat",
        "base_version": BASE_VERSION,
        "blocks": [{"addr": f"{lo:#x}", "words": hexwords(words), "expect": "reclaimed:sscanf"}],
        "hooks": [{"label": label, "addr": f"{site:#x}", "old": hexwords(old),
                   "new": hexwords(lcr(sym(entry)) + pad)} for label, site, old, entry, pad in HOOKS],
    }
    (HERE / f"{NAME}.json").write_text(json.dumps(spec, indent=2) + "\n")
    print(f"{NAME}.json: {len(words)} words at {lo:#x}-{hi:#x}, entry {sym('arp_led_beat'):#x}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
