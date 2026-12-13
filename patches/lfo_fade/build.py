"""Build the LFO delay/fade-in patch: main (C28x) spec lfo_fade.json, and the
panel's FADE pages (second page of MOD 1/2 CONTROL) as panel_edits.json.

Usage:  TI_CGT_C2000=/path/to/ti-cgt-c2000_x.y.z python build.py

Needs hexscan (reclaimed space) in the same build.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "lfo_fade"
BASE_VERSION = "1.2.0"
NEW_PRESS = 0x3ED721
NOP = 0x7700
# control tick fn_3da3fc: MOVL XAR0,#LFO+0x6C ; MOV32 R0H,*+XAR2[AR0]
TICK1, TICK1_OLD = 0x3DA416, [0x8D00, 0x0856, 0xE2AF, 0x0092]
TICK2, TICK2_OLD = 0x3DA42B, [0x8D00, 0x08C4, 0xE2AF, 0x0092]
NOTE_CALL, VARIANCE = 0x3D9DF8, 0x3D9D0B         # fn_3d9d30 -> fn_3d9d0b
KBR1_CALL, KBR2_CALL = 0x3DC045, 0x3DC00B        # KB RESET handlers -> fn_3ed721
POLL_CALL, POLL_STOCK = 0x3EB24A, 0x3EC6D7       # main loop -> fn_3ec6d7

TIMES_CS = [0, 5, 10, 15, 20, 25, 30, 35, 40, 50, 60, 70, 80, 90, 100,
            120, 140, 160, 180, 200, 250, 300, 350, 400, 500, 600, 700, 800, 900, 1000]
TIMES = [f"{cs / 100:4.2f}s" if cs < 1000 else "10.0s" for cs in TIMES_CS]
MENUS = {1: (0xBDC0, 73, 59, 75), 2: (0xBDD0, 74, 78, 123)}   # menu pair, ON, DELAY, FADE


def run(cmd):
    r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"{' '.join(map(str, cmd))}\n{r.stdout}{r.stderr}")


def hexwords(ws):
    return " ".join(f"{w:04x}" for w in ws)


def lcr(addr: int) -> list[int]:
    return [0x7640 | ((addr >> 16) & 0x3F), addr & 0xFFFF]


def panel_spec() -> dict:
    pages = []
    for bus, (menu, on, delay, fade) in MENUS.items():
        pages.append({"menu": f"{menu:#x}", "title": f"MOD {bus} LFO FADE",
                      "rows": [{"label": "FADE IN:", "options": ["OFF", " ON"], "param": on},
                               {"label": "DELAY:", "options": TIMES, "param": delay},
                               {"label": "FADE TIME:", "options": TIMES, "param": fade}]})
    return {"name": NAME, "base_version": BASE_VERSION, "menu_extra_pages": pages}


def main() -> int:
    cgt = os.environ.get("TI_CGT_C2000")
    if not cgt:
        sys.exit("set TI_CGT_C2000 to the TI C2000 code generation tools directory")
    cgt = Path(cgt)
    run([str(cgt / "bin/cl2000"), "-v28", "--float_support=fpu32", "-O2", "--gen_func_subsections=on",
         "--abi=eabi", f"-I{cgt / 'include'}", f"{NAME}.c", f"{NAME}_stubs.asm", "-z", f"{NAME}.cmd",
         "--entry_point=fade_poll", "--retain=fade_src1", "--retain=fade_src2", "--retain=fade_note",
         "--retain=fade_press1", "--retain=fade_press2", "--rom_model", "--disable_auto_rts",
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
    runs, start = [], None
    for a in range(min(mem), max(mem) + 2):
        if a not in mem:
            if start is not None:
                runs.append((start, a - 1))
            start = None
        elif start is None:
            start = a
    hooks = [
        ("control tick: MOD 1 LFO into the bus (fade gain)", TICK1, TICK1_OLD,
         lcr(sym("fade_src1")) + [NOP, NOP]),
        ("control tick: MOD 2 LFO into the bus (fade gain)", TICK2, TICK2_OLD,
         lcr(sym("fade_src2")) + [NOP, NOP]),
        ("note-on: VARIANCE call (restart the fades as KB RESET would)", NOTE_CALL, lcr(VARIANCE),
         lcr(sym("fade_note"))),
        ("MOD 1 KB RESET handler (code 0x58) new-press test", KBR1_CALL, lcr(NEW_PRESS),
         lcr(sym("fade_press1"))),
        ("MOD 2 KB RESET handler (code 0x5B) new-press test", KBR2_CALL, lcr(NEW_PRESS),
         lcr(sym("fade_press2"))),
        ("main loop: fn_3ec6d7 call (holds, settings, LED)", POLL_CALL, lcr(POLL_STOCK),
         lcr(sym("fade_poll"))),
    ]
    spec = {
        "name": NAME,
        "short": "fade",
        "description": "LFO delay and fade-in per MOD bus (delayed vibrato): FADE IN, DELAY and FADE TIME "
                       "on a second MOD 1/2 CONTROL page, saved with presets; hold KB RESET to toggle "
                       "FADE IN (needs the matching panel image, see panel_edits.json)",
        "base_version": BASE_VERSION,
        "blocks": [{"addr": f"{s:#x}", "words": hexwords([mem[a] for a in range(s, e + 1)]),
                    "expect": "reclaimed:sscanf"} for s, e in runs],
        "hooks": [{"label": label, "addr": f"{site:#x}", "old": hexwords(old), "new": hexwords(new)}
                  for label, site, old, new in hooks],
    }
    (HERE / f"{NAME}.json").write_text(json.dumps(spec, indent=2) + "\n")
    (HERE / "panel_edits.json").write_text(json.dumps(panel_spec(), indent=2) + "\n")
    used = sum(e - s + 1 for s, e in runs)
    print(f"{NAME}.json: {used} words in {len(runs)} blocks: "
          + ", ".join(f"{s:#x}-{e:#x}" for s, e in runs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
