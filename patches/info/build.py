"""Build the INFO page: main (C28x) spec info.json, and the panel-side INFO page
(linked from PRESET EDIT 2) as panel_edits.json (applied by sub37fw.panelpatch).

Usage:  TI_CGT_C2000=/path/to/ti-cgt-c2000_x.y.z python build.py

Needs hexscan (reclaimed space) in the same build; uses the blocks at 0x3EADC8, 0x3EB721 and 0x3EBCBD.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "info"
BASE_VERSION = "1.2.0"
TICK_CALL, STOCK_TICK = 0x3EB24D, 0x3DFD53      # main loop -> fn_3dfd53 (arp tick)
MIDI_CALL, STOCK_MIDI = 0x3E6B3E, 0x3E8A36      # MIDI clock tick -> fn_3e8a36 (master)
RATE_CALL, STOCK_SETTER = 0x3DB98B, 0x3DAF8F    # RATE knob -> fn_3daf8f (param 3 or 13)
SET_CALL, STOCK_PSET = 0x3E516F, 0x3DCB7C       # panel int set -> fn_3dcb7c
APPLY_CALLS, STOCK_APPLY = (0x3D95C2, 0x3D95CA), 0x3DF7D4   # ARP RATE callback -> fn_3df7d4

# Panel code: float frames (kind 0x80) are decoded at 0x6144 by reassembling the
# 32 bits (fn_904e), converting to an unsigned int and back to float (fn_94a8,
# then vcvt.f32.u32), which drops any fraction; the stock main only sends whole
# numbers this way. Keep the bits as they are instead.
CODE = [
    {"label": "float frame: raw bits (bl fn_94a8 -> bl fn_904e)", "addr": "0x614e",
     "old": "03f0abf9", "new": "02f07eff"},
    {"label": "float frame: no u32 -> f32 conversion (vcvt.f32.u32 s0, s0 -> nop.w)",
     "addr": "0x615a", "old": "b8ee400a", "new": "aff30080"},
]

# Panel routine: an encoder turn on a menu row adds to the row's value and
# clamps it (0x3A82...): 0..16383 for `_D`, but `_f` falls into the default
# case with 0..127 (0x3AE0), so TEMPO could not be set above 127 BPM. The
# routine repeats that default case and widens the limit for `_f` rows only.
# Entered with r6 = the row's item (value string at +0xC), r3 = id, r5 = the
# UI object; r7 is free here (restored by the caller's pop). Assembled with
# keystone when this script runs; branch slots are filled by panelpatch.
ROUTINE_ASM = [
    "ldr r7, [r6, #0xc]",
    "ldrsb.w r7, [r7, #1]",       # value string's type character
    "mov r6, r3",
    "mov r0, r5",
    "mov r1, r3",
    ("bl", "0x986c"),              # the row's value as an int
    "movs r2, #0x7f",
    "cmp r7, #0x66",               # 'f'
    "it eq; movweq r2, #0x3fff",  # (keystone wants the IT block in one piece)
    ("bw", "0x3bac"),              # the stock clamp and send
]


def routine() -> dict:
    import keystone
    ks = keystone.Ks(keystone.KS_ARCH_ARM, keystone.KS_MODE_THUMB)
    code, relocs = bytearray(), []
    for line in ROUTINE_ASM:
        if isinstance(line, tuple):
            relocs.append({"at": len(code), "kind": line[0], "target": line[1]})
            code += b"\x00" * 4
        else:
            code += bytes(ks.asm(line, 0)[0])
    return {"label": "encoder on _f rows: 0..16383 (was 0..127)", "bytes": code.hex(),
            "relocs": relocs, "entry": {"addr": "0x3ae0", "old": "1e462846"}}


# The INFO page, linked from line 7 of PRESET EDIT 2.
PARENT_PAGE = 0xBC90
ROWS = [
    {"label": "TEMPO:", "format": "%5.1f", "width": 5, "param": 0xF0},
    {"label": "CLOCK:", "options": [" INT", "MIDI"], "param": 0xF1},
    {"label": "ARP DIV:", "stock_options": "0x98bc", "width": 6, "param": 0xF2},
    {"label": "LFO1 HZ:", "format": "%7.3f", "width": 7, "param": 0xF3},
    {"label": "LFO2 HZ:", "format": "%7.3f", "width": 7, "param": 0xF4},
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
         "--entry_point=info_tick", "--retain=info_midi_tick", "--retain=info_rate_knob", "--retain=info_set", "--retain=info_rate_apply", "--rom_model", "--disable_auto_rts",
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
        "short": "info",
        "description": "INFO page values: TEMPO (steady while following MIDI clock), clock source, "
                       "arp division (needs the matching panel image, see panel_edits.json)",
        "base_version": BASE_VERSION,
        "blocks": [{"addr": f"{s:#x}", "words": hexwords([mem[a] for a in range(s, e + 1)]),
                    "expect": "reclaimed:sscanf"} for s, e in runs],
        "hooks": [{"label": "arp tick call (main loop -> fn_3dfd53)", "addr": f"{TICK_CALL:#x}",
                   "old": hexwords(lcr(STOCK_TICK)), "new": hexwords(lcr(sym("info_tick")))},
                  {"label": "MIDI clock tick (fn_3e6b1b -> fn_3e8a36)", "addr": f"{MIDI_CALL:#x}",
                   "old": hexwords(lcr(STOCK_MIDI)), "new": hexwords(lcr(sym("info_midi_tick")))},
                  {"label": "ARP RATE knob (walker -> fn_3daf8f)", "addr": f"{RATE_CALL:#x}",
                   "old": hexwords(lcr(STOCK_SETTER)), "new": hexwords(lcr(sym("info_rate_knob")))},
                  {"label": "panel int set (dispatcher -> fn_3dcb7c)", "addr": f"{SET_CALL:#x}",
                   "old": hexwords(lcr(STOCK_PSET)), "new": hexwords(lcr(sym("info_set")))}]
                 + [{"label": f"ARP RATE callback (fn_3df7d4 call {k + 1})", "addr": f"{a:#x}",
                     "old": hexwords(lcr(STOCK_APPLY)), "new": hexwords(lcr(sym("info_rate_apply")))}
                    for k, a in enumerate(APPLY_CALLS)],
    }
    (HERE / f"{NAME}.json").write_text(json.dumps(spec, indent=2) + "\n")
    panel = {
        "name": NAME, "base_version": BASE_VERSION,
        "code": CODE,
        "routines": [routine()],
        "menu_pages": [{"title": "INFO", "rows": ROWS,
                        "link": {"page": f"{PARENT_PAGE:#x}", "line": 7, "label": "INFO          >>"}}],
    }
    (HERE / "panel_edits.json").write_text(json.dumps(panel, indent=2) + "\n")
    print(f"{NAME}.json: {hi - lo + 1} words at {lo:#x}-{hi:#x}, tick {sym('info_tick'):#x}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
