"""Build the PGM SRC sources patch: main (C28x) spec pgm_sources.json, and
the panel-side change as panel_edits.json (applied by sub37fw.panelpatch).

Usage:  TI_CGT_C2000=/path/to/ti-cgt-c2000_x.y.z python build.py

Needs hexscan (reclaimed space) and lfo_slew (placed after it) in the same
build.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "pgm_sources"
BASE_VERSION = "1.2.0"
STOCK_TABLE = 0x3EFAB4
NAMES = ["TURING 8", "TURING16", "RND.WALK"]           # values 13, 14, 15
STOCK_COUNT = 13
RANGE_WORDS = {"MOD 1 PGM SRC range": 0x3EE84B, "MOD 2 PGM SRC range": 0x3EE945}

# Panel: the PGM SRC option string and the two menu items that point to it.
PANEL_OPTIONS = 0x9E34
PANEL_POINTERS = [0xB588, 0xB628]


def run(cmd):
    r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"{' '.join(map(str, cmd))}\n{r.stdout}{r.stderr}")


def hexwords(ws):
    return " ".join(f"{w:04x}" for w in ws)


def main() -> int:
    cgt = os.environ.get("TI_CGT_C2000")
    if not cgt:
        sys.exit("set TI_CGT_C2000 to the TI C2000 code generation tools directory")
    cgt = Path(cgt)
    run([str(cgt / "bin/cl2000"), "-v28", "--float_support=fpu32", "-O2", "--abi=eabi",
         f"-I{cgt / 'include'}", f"{NAME}.c", f"{NAME}_stubs.asm", "-z", f"{NAME}.cmd",
         "--entry_point=pgm_source", "--retain=pgm_table", "--rom_model", "--disable_auto_rts",
         "-o", f"{NAME}.out", f"--map_file={NAME}.map"])
    mp = (HERE / f"{NAME}.map").read_text()

    def sym(name):
        return int(re.search(rf"^\S*\s+([0-9a-f]{{8}})\s+{name}\s*$", mp, re.M | re.I).group(1), 16)

    dis = subprocess.run([str(cgt / "bin/dis2000"), "--all", f"{NAME}.out"], cwd=HERE,
                         capture_output=True, text=True, check=True).stdout
    mem = {}
    for line in dis.splitlines():
        m = re.match(r"^([0-9a-f]{8})\s+([0-9a-f]{4})\b", line)
        if m:
            mem[int(m.group(1), 16)] = int(m.group(2), 16)
    lo, hi = min(mem), max(mem)
    if len(mem) != hi - lo + 1:
        sys.exit("patch sections are not contiguous")
    table = sym("pgm_table")
    if table >> 16 != STOCK_TABLE >> 16:
        sys.exit("table must stay in the 0x3Exxxx page (MOVL XAR7 keeps its high bits)")
    count = STOCK_COUNT + len(NAMES)
    hooks = [
        {"label": "source switch bound (values 1-15)", "addr": "0x3da08b",
         "old": "520b", "new": f"52{count - 2:02x}"},
        {"label": "source switch table address", "addr": "0x3da08e",
         "old": hexwords([0x76C0 | (STOCK_TABLE >> 16), STOCK_TABLE & 0xFFFF]),
         "new": hexwords([0x76C0 | (table >> 16), table & 0xFFFF])},
    ] + [{"label": k, "addr": f"{a:#x}", "old": f"{STOCK_COUNT:04x}", "new": f"{count:04x}"}
         for k, a in RANGE_WORDS.items()]
    spec = {
        "name": NAME,
        "short": "pgm",
        "description": "New PGM SRC mod sources: " + ", ".join(NAMES) +
                       " (needs the matching panel image, see panel_edits.json)",
        "base_version": BASE_VERSION,
        "blocks": [{"addr": f"{lo:#x}", "words": hexwords([mem[a] for a in range(lo, hi + 1)]),
                    "expect": "reclaimed:sscanf"}],
        "hooks": hooks,
    }
    (HERE / f"{NAME}.json").write_text(json.dumps(spec, indent=2) + "\n")
    panel = {
        "name": NAME, "base_version": BASE_VERSION,
        "option_string": {"stock_addr": f"{PANEL_OPTIONS:#x}", "append": NAMES},
        "pointers": [f"{p:#x}" for p in PANEL_POINTERS],
    }
    (HERE / "panel_edits.json").write_text(json.dumps(panel, indent=2) + "\n")
    print(f"{NAME}.json: {hi - lo + 1} words at {lo:#x}-{hi:#x}, table {table:#x}, "
          f"source {sym('pgm_source'):#x}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
