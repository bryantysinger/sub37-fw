"""Compile the WAVE latch with TI's C2000 compiler and write knob_latch.json.

Usage:  TI_CGT_C2000=/path/to/ti-cgt-c2000_x.y.z python build.py

The JSON holds only this patch's own code and the two hook sites (with the
stock words they replace), so it can be committed and applied without the TI
tools: `sub37fw patch FIRMWARE.zip --version 1.2.0 --patch knob_latch.json`.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "knob_latch"
BASE_VERSION = "1.2.0"
SETTER = 0x3DAF8F                      # stock parameter setter fn_3daf8f
HOOKS = {                              # knob walker fn_3db90a call sites
    "MOD 1 PITCH AMT knob": 0x3DB9F4,
    "MOD 2 PITCH AMT knob": 0x3DBA5D,
    "OSC 2 FREQUENCY knob": 0x3DBA7F,
    "OSC 1 WAVE knob": 0x3DBAA7,
    "OSC 2 WAVE knob": 0x3DBACF,
    "FILTER KB TRACK knob": 0x3DBB8E,
}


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
         f"-I{cgt / 'include'}", f"{NAME}.c", "-z", f"{NAME}.cmd", f"--entry_point={NAME}",
         "--rom_model", "--disable_auto_rts", "-o", f"{NAME}.out", f"--map_file={NAME}.map"])

    # Symbol and section addresses from the map file.
    mp = (HERE / f"{NAME}.map").read_text()
    entry = int(re.search(rf"^\S*\s+([0-9a-f]{{8}})\s+{NAME}\s*$", mp, re.M | re.I).group(1), 16)

    # Words of every loaded section, from the disassembler's listing.
    dis = subprocess.run([str(cgt / "bin/dis2000"), "--all", f"{NAME}.out"], cwd=HERE,
                         capture_output=True, text=True, check=True).stdout
    mem: dict[int, int] = {}
    for line in dis.splitlines():
        m = re.match(r"^([0-9a-f]{8})\s+([0-9a-f]{4})\b", line)
        if m:
            mem[int(m.group(1), 16)] = int(m.group(2), 16)
    lo, hi = min(mem), max(mem)
    if hi > 0x3EFBF9:
        sys.exit(f"patch ends at {hi:#x}, past the last programmable word 0x3EFBF9")
    if len(mem) != hi - lo + 1:
        sys.exit("patch sections are not contiguous")
    words = [mem[a] for a in range(lo, hi + 1)]

    spec = {
        "name": NAME,
        "short": "kl",
        "description": "With KNOB SHIFT on, OSC 1/2 WAVE, OSC 2 FREQUENCY, MOD 1/2 PITCH AMT and KB TRACK snap to musical stops",
        "base_version": BASE_VERSION,
        "blocks": [{"addr": f"{lo:#x}", "words": hexwords(words), "expect": "erased"}],
        "hooks": [{"label": k, "addr": f"{a:#x}", "old": hexwords(lcr(SETTER)),
                   "new": hexwords(lcr(entry))} for k, a in HOOKS.items()],
    }
    out = HERE / f"{NAME}.json"
    out.write_text(json.dumps(spec, indent=2) + "\n")
    print(f"{out.name}: {len(words)} words at {lo:#x}-{hi:#x}, entry {entry:#x}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
