"""Build the arp rhythm patch: main (C28x) spec arp_rhythm.json, and the
panel-side ARP RHYTHM page as panel_edits.json (applied by sub37fw.panelpatch).

Usage:  TI_CGT_C2000=/path/to/ti-cgt-c2000_x.y.z python build.py

Needs hexscan (reclaimed space) in the same build; placed after pgm_sources.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "arp_rhythm"
BASE_VERSION = "1.2.0"
STEP_CALL, STOCK_STEP = 0x3DFDE5, 0x3DF596      # fn_3dfd53 -> fn_3df596 (arp step)
# fn_3df0fb's dispatch on the arp mode: MOVB XAR0,#0x58; MOV AL,*+XAR2[AR0]; CMPB AL,#3
MODE_SITE, MODE_WORDS = 0x3DF13C, [0xD058, 0x9292, 0x5203]
ON_PRESS_CALL, NEW_PRESS = 0x3DC117, 0x3ED721    # ARP ON handler -> fn_3ed721
UI_TICK_CALL, UI_TICK = 0x3EB246, 0x3DC895      # main loop -> UI tick

# Panel: a new ARP RHYTHM page, linked from line 7 of PRESET EDIT 1.
PARENT_PAGE = 0xBC84
ROWS = [
    {"label": "STEPS:", "options": [f"{n:3d}" for n in range(2, 17)], "param": 29},
    {"label": "HITS:", "options": [f"{n:2d}" for n in range(1, 17)], "param": 31},
    {"label": "ROTATE:", "options": [f"{n:2d}" for n in range(0, 16)], "param": 32},
    {"label": "RND LOOP:", "options": ["OFF"] + [f"{n:3d}" for n in range(2, 17)], "param": 56},
    {"label": "RND MUTATE:", "options": [f"{n:2d}" for n in range(0, 16)], "param": 57},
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
         f"-I{cgt / 'include'}", f"{NAME}.c", f"{NAME}_stubs.asm", "-z", f"{NAME}.cmd",
         "--entry_point=arp_rhythm_step", "--retain=arp_loop_hook", "--retain=arp_on_press", "--retain=arp_poll", "--rom_model", "--disable_auto_rts",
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
        "short": "arp",
        "description": "Euclidean rhythm and LOOP note order for the arpeggiator (STEPS/HITS/ROTATE, "
                       "LOOP/MUTATE per preset; "
                       "needs the matching panel image, see panel_edits.json)",
        "base_version": BASE_VERSION,
        "blocks": [{"addr": f"{s:#x}", "words": hexwords([mem[a] for a in range(s, e + 1)]),
                    "expect": "reclaimed:sscanf"} for s, e in runs],
        "hooks": [{"label": "arp step call (fn_3dfd53 -> fn_3df596)", "addr": f"{STEP_CALL:#x}",
                   "old": hexwords(lcr(STOCK_STEP)), "new": hexwords(lcr(sym("arp_rhythm_step")))},
                  {"label": "arp next note: mode dispatch in fn_3df0fb (LOOP order)",
                   "addr": f"{MODE_SITE:#x}", "old": hexwords(MODE_WORDS),
                   "new": hexwords(lcr(sym("arp_loop_hook")) + [0x7700])},
                  {"label": "ARP ON handler: new-press test (hold toggles the rhythm)",
                   "addr": f"{ON_PRESS_CALL:#x}", "old": hexwords(lcr(NEW_PRESS)),
                   "new": hexwords(lcr(sym("arp_on_press")))},
                  {"label": "main loop: UI tick call (ARP ON hold, LED blink)",
                   "addr": f"{UI_TICK_CALL:#x}", "old": hexwords(lcr(UI_TICK)),
                   "new": hexwords(lcr(sym("arp_poll")))}],
    }
    (HERE / f"{NAME}.json").write_text(json.dumps(spec, indent=2) + "\n")
    panel = {
        "name": NAME, "base_version": BASE_VERSION,
        "menu_pages": [{"title": "ARP RHY / RND", "rows": ROWS,
                        "link": {"page": f"{PARENT_PAGE:#x}", "line": 7, "label": "ARP RHY / RND >>"}}],
    }
    (HERE / "panel_edits.json").write_text(json.dumps(panel, indent=2) + "\n")
    print(f"{NAME}.json: {hi - lo + 1} words at {lo:#x}-{hi:#x}, step {sym('arp_rhythm_step'):#x}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
