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
NAMES = ["  SHFTRG", "RND.WALK"]                     # values 13, 14
STOCK_COUNT = 13
RANGE_WORDS = {"MOD 1 PGM SRC range": 0x3EE84B, "MOD 2 PGM SRC range": 0x3EE945}

# Panel: the PGM SRC option string and the two menu items that point to it.
PANEL_OPTIONS = 0x9E34
PANEL_POINTERS = [0xB588, 0xB628]
# SHFTRG length rows on line 6 (empty) of the MOD 1 / MOD 2 EDIT pages,
# bound to the reserved preset parameters pgm_sources.c reads.
PANEL_PAGES = {0xBBD0: 33, 0xBBE8: 58}
LEN_OPTIONS = [f"{n:2d}" for n in range(2, 33)]


def run(cmd):
    r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"{' '.join(map(str, cmd))}\n{r.stdout}{r.stderr}")


def hexwords(ws):
    return " ".join(f"{w:04x}" for w in ws)


# Note-on calls to the LFO reset (fn_3eab81) made when KB RESET is on.
STOCK_RESET = 0x3EAB81
KB_RESET_CALLS = [("MOD 1", 0x3D9DE0, "pgm_kbr1"), ("MOD 2", 0x3D9DF2, "pgm_kbr2")]
# The LFO tick's call to its clock divider (fn_3eab53 -> fn_3e8bab).
DIVIDER, DIVIDER_CALL = 0x3E8BAB, 0x3EAB56


def lcr(addr: int) -> list[int]:
    return [0x7640 | ((addr >> 16) & 0x3F), addr & 0xFFFF]


def main() -> int:
    cgt = os.environ.get("TI_CGT_C2000")
    if not cgt:
        sys.exit("set TI_CGT_C2000 to the TI C2000 code generation tools directory")
    cgt = Path(cgt)
    run([str(cgt / "bin/cl2000"), "-v28", "--float_support=fpu32", "-O2", "--abi=eabi",
         f"-I{cgt / 'include'}", f"{NAME}.c", f"{NAME}_stubs.asm", "-z", f"{NAME}.cmd",
         "--entry_point=pgm_source", "--retain=pgm_table", "--retain=pgm_kbr1", "--retain=pgm_kbr2", "--retain=pgm_div", "--retain=pgm_kbr",
         "--rom_model", "--disable_auto_rts",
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
    runs, start = [], lo                       # contiguous runs (alignment can leave gaps)
    for a in range(lo, hi + 2):
        if a not in mem:
            if start is not None:
                runs.append((start, a - 1))
            start = None
        elif start is None:
            start = a
    table = sym("pgm_table")
    if table >> 16 != STOCK_TABLE >> 16:
        sys.exit("table must stay in the 0x3Exxxx page (MOVL XAR7 keeps its high bits)")
    count = STOCK_COUNT + len(NAMES)
    hooks = [
        {"label": f"source switch bound (values 1-{count - 1})", "addr": "0x3da08b",
         "old": "520b", "new": f"52{count - 2:02x}"},
        {"label": "source switch table address", "addr": "0x3da08e",
         "old": hexwords([0x76C0 | (STOCK_TABLE >> 16), STOCK_TABLE & 0xFFFF]),
         "new": hexwords([0x76C0 | (table >> 16), table & 0xFFFF])},
    ] + [{"label": k, "addr": f"{a:#x}", "old": f"{STOCK_COUNT:04x}", "new": f"{count:04x}"}
         for k, a in RANGE_WORDS.items()] + [
        {"label": f"KB RESET note-on call, {bus}", "addr": f"{site:#x}",
         "old": hexwords(lcr(STOCK_RESET)), "new": hexwords(lcr(sym(stub)))}
        for bus, site, stub in KB_RESET_CALLS] + [
        {"label": "LFO tick: clock divider call (fn_3eab53 -> fn_3e8bab)", "addr": f"{DIVIDER_CALL:#x}",
         "old": hexwords(lcr(DIVIDER)), "new": hexwords(lcr(sym("pgm_div")))}]
    spec = {
        "name": NAME,
        "short": "pgm",
        "description": "New PGM SRC mod sources: " + ", ".join(NAMES) +
                       " (needs the matching panel image, see panel_edits.json)",
        "base_version": BASE_VERSION,
        "blocks": [{"addr": f"{s:#x}", "words": hexwords([mem[a] for a in range(s, e + 1)]),
                    "expect": "reclaimed:sscanf"} for s, e in runs],
        "hooks": hooks,
    }
    (HERE / f"{NAME}.json").write_text(json.dumps(spec, indent=2) + "\n")
    panel = {
        "name": NAME, "base_version": BASE_VERSION,
        "option_string": {"stock_addr": f"{PANEL_OPTIONS:#x}", "append": NAMES},
        "pointers": [f"{p:#x}" for p in PANEL_POINTERS],
        "menu_rows": [{"page": f"{pg:#x}", "line": 6, "label": "SHFT LEN:", "options": LEN_OPTIONS,
                       "column": 14, "param": prm} for pg, prm in PANEL_PAGES.items()],
    }
    (HERE / "panel_edits.json").write_text(json.dumps(panel, indent=2) + "\n")
    print(f"{NAME}.json: {hi - lo + 1} words at {lo:#x}-{hi:#x}, table {table:#x}, "
          f"source {sym('pgm_source'):#x}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
