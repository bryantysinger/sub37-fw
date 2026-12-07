"""Compile the PWM-output diagnostic and write diag_pwm.json.

Usage:  TI_CGT_C2000=/path/to/ti-cgt-c2000_x.y.z python build.py

Needs hexscan (reclaimed space); placed after pgm_sources.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "diag_pwm"
BASE_VERSION = "1.2.0"
SETTER = 0x3DAF8F                      # stock parameter setter fn_3daf8f
LED_TICK = 0x3D9873                    # last output update in the tick, fn_3d9873
HOOKS = [
    ("GLIDE TIME knob", 0x3DB99C, SETTER, "diag_knob"),
    ("output tick, after fn_3d9873", 0x3DA869, LED_TICK, "diag_tick"),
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
         f"-I{cgt / 'include'}", f"{NAME}.c", "-z", f"{NAME}.cmd", "--entry_point=diag_tick",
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
        "short": "diag",
        "description": "DIAGNOSTIC: KNOB SHIFT + GLIDE TIME selects a PWM output (table 0x1500 entries "
                       "0-14, or 0x1520) and blinks it n+1 times; not for normal use",
        "base_version": BASE_VERSION,
        "blocks": [{"addr": f"{lo:#x}", "words": hexwords(words), "expect": "reclaimed:sscanf"}],
        "hooks": [{"label": label, "addr": f"{site:#x}", "old": hexwords(lcr(old)),
                   "new": hexwords(lcr(sym(entry)))} for label, site, old, entry in HOOKS],
    }
    out = HERE / f"{NAME}.json"
    out.write_text(json.dumps(spec, indent=2) + "\n")
    print(f"{out.name}: {len(words)} words at {lo:#x}-{hi:#x}, "
          f"knob {sym('diag_knob'):#x}, tick {sym('diag_tick'):#x}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
