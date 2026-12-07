"""Compile the LFO slew patch with TI's C2000 compiler and write lfo_slew.json.

Usage:  TI_CGT_C2000=/path/to/ti-cgt-c2000_x.y.z python build.py [--ram]

The default build keeps the slew amounts in the reserved preset parameters
34 and 54 (NRPN 434 / 454), so they are saved with presets and settable over
MIDI. --ram builds the earlier variant that keeps them in RAM only (global,
not saved, 0 at power-up) and writes lfo_slew_ram.json.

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
NAME = "lfo_slew"
BASE_VERSION = "1.2.0"
SETTER = 0x3DAF8F                      # stock parameter setter fn_3daf8f
GENERATOR = 0x3E7E13                   # LFO waveform generator fn_3e7e13
HOOKS = [                              # (label, call site, stock target, entry symbol)
    ("MOD 1 RATE knob", 0x3DB9D2, SETTER, "lfo_slew_knob"),
    ("MOD 2 RATE knob", 0x3DBA3B, SETTER, "lfo_slew_knob"),
    ("MOD 1 RATE knob, SYNC on", 0x3DB9C3, SETTER, "lfo_slew_knob"),
    ("MOD 2 RATE knob, SYNC on", 0x3DBA2C, SETTER, "lfo_slew_knob"),
    ("LFO tick generator call", 0x3EAB79, GENERATOR, "lfo_slew_tick"),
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
    preset = "--ram" not in sys.argv[1:]
    out_name = NAME + ("" if preset else "_ram")
    cgt = os.environ.get("TI_CGT_C2000")
    if not cgt:
        sys.exit("set TI_CGT_C2000 to the TI C2000 code generation tools directory")
    cgt = Path(cgt)
    run([str(cgt / "bin/cl2000"), "-v28", *(["-DSLEW_IN_PRESET"] if preset else []), "--float_support=fpu32", "-O2", "--abi=eabi",
         f"-I{cgt / 'include'}", f"{NAME}.c", "-z", f"{NAME}.cmd", "--entry_point=lfo_slew_tick",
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
        "name": out_name,
        "short": "slew" if preset else "slewr",
        "description": "With KNOB SHIFT on, MOD 1/2 RATE set a slew (lag) on that LFO's square, saw, ramp "
                       "and S&H, as a fraction of the LFO period; saved with presets as NRPN 434/454",
        "base_version": BASE_VERSION,
        "blocks": [{"addr": f"{lo:#x}", "words": hexwords(words), "expect": "reclaimed:sscanf"}],
        "hooks": [{"label": label, "addr": f"{site:#x}", "old": hexwords(lcr(old)),
                   "new": hexwords(lcr(sym(entry)))} for label, site, old, entry in HOOKS],
    }
    if not preset:
        spec["description"] = ("lfo_slew with the slew amounts in RAM only: global, not saved in presets, "
                               "0 at power-up")
    out = HERE / f"{out_name}.json"
    out.write_text(json.dumps(spec, indent=2) + "\n")
    print(f"{out.name}: {len(words)} words at {lo:#x}-{hi:#x}, "
          f"knob {sym('lfo_slew_knob'):#x}, tick {sym('lfo_slew_tick'):#x}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
