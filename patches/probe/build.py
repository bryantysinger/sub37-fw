"""Build the display probe: main (C28x) spec probe.json, and a panel-side PROBE
page as panel_edits.json (applied by sub37fw.panelpatch). Test build only.

Usage:  TI_CGT_C2000=/path/to/ti-cgt-c2000_x.y.z python build.py

Needs hexscan (reclaimed space) in the same build; uses the blocks at 0x3EADC8 and 0x3EB721.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "probe"
BASE_VERSION = "1.2.0"
TICK_CALL, STOCK_TICK = 0x3EB24D, 0x3DFD53      # main loop -> fn_3dfd53 (arp tick)
MIDI_CALL, STOCK_MIDI = 0x3E6B3E, 0x3E8A36      # MIDI clock tick -> fn_3e8a36 (master)

# Panel: rows on CLOCK OPTIONS.
CLOCK_OPTIONS = 0xBB58
# Two rows on the stock CLOCK OPTIONS page (free lines 5 and 6). A PROBE
# page linked from PRESET EDIT 2 hung the panel on entering the PRESET menu
# (even with 7-character rows), so the probe stays off that group for now.
ROWS = [
    {"label": "RAW x10:", "format": "%7d", "width": 7, "param": 0xF0, "line": 5},
    {"label": "BPMx10:", "format": "%7d", "width": 7, "param": 0xF1, "line": 6},
]


def run(cmd):
    r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"{' '.join(map(str, cmd))}\n{r.stdout}{r.stderr}")


def hexwords(ws):
    return " ".join(f"{w:04x}" for w in ws)


def lcr(addr: int) -> list[int]:
    return [0x7640 | ((addr >> 16) & 0x3F), addr & 0xFFFF]


def main() -> int:
    cgt = os.environ.get("TI_CGT_C2000")
    if not cgt:
        sys.exit("set TI_CGT_C2000 to the TI C2000 code generation tools directory")
    cgt = Path(cgt)
    run([str(cgt / "bin/cl2000"), "-v28", "--float_support=fpu32", "-O2", "--gen_func_subsections=on", "--abi=eabi",
         f"-I{cgt / 'include'}", f"{NAME}.c", "-z", f"{NAME}.cmd",
         "--entry_point=probe_tick", "--retain=probe_midi_tick", "--rom_model", "--disable_auto_rts",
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
    runs, start = [], None
    for a in range(lo, hi + 2):
        if a not in mem:
            if start is not None:
                runs.append((start, a - 1))
            start = None
        elif start is None:
            start = a
    spec = {
        "name": NAME,
        "short": "probe",
        "description": "Display probe (test only): pushes raw and steady BPM x 10 to "
                       "panel ids 0xF0-0xF1, shown on CLOCK OPTIONS (panel_edits.json)",
        "base_version": BASE_VERSION,
        "blocks": [{"addr": f"{s:#x}", "words": hexwords([mem[a] for a in range(s, e + 1)]),
                    "expect": "reclaimed:sscanf"} for s, e in runs],
        "hooks": [{"label": "arp tick call (main loop -> fn_3dfd53)", "addr": f"{TICK_CALL:#x}",
                   "old": hexwords(lcr(STOCK_TICK)), "new": hexwords(lcr(sym("probe_tick")))},
                  {"label": "MIDI clock tick (fn_3e6b1b -> fn_3e8a36)", "addr": f"{MIDI_CALL:#x}",
                   "old": hexwords(lcr(STOCK_MIDI)), "new": hexwords(lcr(sym("probe_midi_tick")))}],
    }
    (HERE / f"{NAME}.json").write_text(json.dumps(spec, indent=2) + "\n")
    panel = {
        "name": NAME, "base_version": BASE_VERSION,
        "menu_rows": [dict(r, page=f"{CLOCK_OPTIONS:#x}", column=9) for r in ROWS],
    }
    (HERE / "panel_edits.json").write_text(json.dumps(panel, indent=2) + "\n")
    print(f"{NAME}.json: {hi - lo + 1} words at {lo:#x}-{hi:#x}, tick {sym('probe_tick'):#x}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
