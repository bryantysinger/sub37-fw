"""Build the TIMING page (first called INFO): main (C28x) spec info.json, and the panel-side page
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


# Panel routine for `_f` rows, entered from the `_f` case of the row drawer
# fn_23dc (0x2574) with r4 = id, sl = context, r5 = display, r6 = the row's
# item from +8 (line, x, width, value string), r8 = the drawer's flag byte.
#
# - A negative value -(k + 1) shows clock division k by name. The main sends
#   that when an LFO is synced and following the clock, and its rate in Hz
#   otherwise, so one row per LFO shows whichever applies. The `_*` drawer
#   fn_6ffa draws it from a stack copy of the item pointing at DIV_NAMES,
#   Moog's 21 names (stock 0x98BC, 6 wide) and "8" and "4." for the
#   slow range's doubled 4 and 2., padded to the row's 7, so a name
#   covers the whole field: drawn 6 wide one column right, the template's
#   first '_' stayed on screen (seen on hardware).
# - A 7-wide row ("%7.3f": the LFO rates) shows at most 4 significant digits
#   and at most 3 decimals: 0.333, 6.847, 12.35, 123.5. The format is picked
#   by the integer part and printed the way the stock path does (fn_8850
#   to double, fn_7bb6 sprintf and draw into the drawer's buffer at sp+0x38).
# - Anything else (TEMPO) goes back to the stock path at 0x257C, float in s0.
#
# Both custom paths leave through the drawer's exit at 0x29C0, which restores
# r4-r10 from the stack, so r7 is free there. Data is reached PC-relative.
DIV_NAMES = ["4", "2.", "2", "1.", "1", "1/2.", "1T", "1/2", "1/4T.", "1/2T", "1/4", "1/8.",
             "1/4T", "1/8", "1/16.", "1/8T", "1/16", "1/16T", "1/32", "1/32T", "1/64T",
             "8", "4."]        # past Moog's 21: the slow range's doubled 4 and 2.
LAST_DIV = len(DIV_NAMES) - 1
DIV_ASM = [
    "mov r1, r4",
    "mov r0, sl",
    ("bl", "0x8af6"),              # the row's value as a float, in s0
    "vcmp.f32 s0, #0",
    "vmrs APSR_nzcv, fpscr",
    "blt {NEG}",                   # negative: a division
    "ldr r0, [r6, #4]",
    "ldrb r0, [r0, #3]",           # the field width in "_f%7.3f"
    "cmp r0, #0x37",               # '7'
    "beq {AUTO}",
    ("bw", "0x257c"),              # else the stock path
    ("label", "AUTO"),
    "vcvt.u32.f32 s1, s0",
    "vmov r0, s1",                 # integer part
    ("adr", "r7", "FMT"),
    "cmp r0, #10",
    "it hs; addhs r7, #6",
    "cmp r0, #100",
    "it hs; addhs r7, #6",
    "vmov r0, s0",
    ("bl", "0x8850"),              # float -> double in r0:r1
    "mov r2, r7",
    "stm.w sp, {r0, r1}",
    "mov r0, r5",
    "add r1, sp, #0x38",
    ("bl", "0x7bb6"),
    ("bw", "0x29c0"),
    ("label", "NEG"),
    "vneg.f32 s0, s0",
    "vcvt.u32.f32 s0, s0",
    "vmov r3, s0",
    "subs r3, #1",
    f"cmp r3, #{LAST_DIV}",
    f"it hi; movhi r3, #{LAST_DIV}",
    "sub sp, #16",
    "str.w r8, [sp]",              # fn_6ffa's fifth argument
    "ldr r0, [r6]",
    "str r0, [sp, #8]",            # line, x and width as the row's
    ("adr", "r0", "NAMES"),
    "str r0, [sp, #12]",           # the 21 division names, 7 wide
    "add r2, sp, #8",
    "mov r1, r5",
    "mov r0, r3",
    ("bl", "0x6ffa"),
    "add sp, #16",
    ("bw", "0x29c0"),
    ("align", 4),
    ("label", "FMT"),
    ("data", b"%7.3f\0%7.2f\0%7.1f\0"),
    ("align", 4),
    ("label", "NAMES"),
    ("data", b"_*" + b"|".join(n.rjust(7).encode() for n in DIV_NAMES) + b"\0"),
]


def assemble(asm):
    """Assemble a routine: instruction strings (local branch targets as
    {LABEL}), ("label", name), ("bl" | "bw", external address) slots that
    panelpatch fills, ("word" | "link" | "cursor", fields) data slots that
    panelpatch fills, ("adr", reg, label), ("align", n) and ("data", bytes).
    Passes repeat until every label's address is stable."""
    import keystone
    ks = keystone.Ks(keystone.KS_ARCH_ARM, keystone.KS_MODE_THUMB)
    labels: dict[str, int] = {}
    for _ in range(4):
        code, relocs, seen = bytearray(), [], {}
        for line in asm:
            at = len(code)
            if isinstance(line, str):
                # branch operands are addresses; before a label is known, guess near
                text = re.sub(r"\{(\w+)\}", lambda m: f"#{labels.get(m.group(1), at + 4)}", line)
                code += bytes(ks.asm(text, at)[0])
            elif line[0] == "label":
                seen[line[1]] = at
            elif line[0] == "adr":
                # keystone takes adr's operand as the offset from Align(PC, 4)
                target = labels.get(line[2], ((at + 4) & ~3))
                code += bytes(ks.asm(f"adr {line[1]}, #{target - ((at + 4) & ~3)}", at)[0])
            elif line[0] == "align":
                code += b"\x00" * (-len(code) % line[1])
            elif line[0] == "data":
                code += line[1]
            else:
                fields = line[1] if isinstance(line[1], dict) else {"target": line[1]}
                relocs.append({"at": at, "kind": line[0], **fields})
                code += b"\x00" * 4
        if seen == labels:
            return bytes(code), relocs
        labels = seen
    raise SystemExit("routine labels did not settle")


def routine(asm=ROUTINE_ASM, label="encoder on _f rows: 0..16383 (was 0..127)",
            entry=("0x3ae0", "1e462846")) -> dict:
    code, relocs = assemble(asm)
    return {"label": label, "bytes": code.hex(), "relocs": relocs,
            "entry": {"addr": entry[0], "old": entry[1]}}


# The TIMING page, linked from line 7 of PRESET EDIT 2.
PARENT_PAGE = 0xBC90
LINK_LABEL = "TIMING        >>"
PRESET_EDIT = 0xBE40           # the (2 pages, PRESET EDIT 1) menu, mode 2's first menu

# Hold MIDI to open the TIMING page. The panel's button handler fn_112c
# (r4 = UI object, r6 = buttons down and not consumed, r8 = buttons released,
# bit 0x20 MIDI, 0x80 PRESET) opens a menu by setting the UI mode (+0x74);
# each mode keeps its own menu stack at +0x78 + 0x2C x mode (five (menu,
# cursor) entries, depth at +0x28; cursor = page, record, 0). PRESET opens
# PRESET EDIT (mode 2) when held 0.8 to 1.6 s (0x1350) and acts on release
# otherwise; MIDI opened the MIDI menu (mode 3) on press (0x153C).
#
# - MIDI_HOLD_ASM replaces the PRESET test at 0x1350, inside that 0.8-1.6 s
#   window: with MIDI alone held it sets mode 2 with the stack PRESET EDIT 2
#   (cursor on the TIMING link) under TIMING, as if reached by hand, so BACK
#   goes to PRESET EDIT 2 and PRESET leaves; and marks MIDI consumed (+0x3C),
#   so its release does nothing (the stock PRESET hold does the same).
# - MIDI_RELEASE_ASM moves the MIDI menu from the press to the release, as
#   PRESET does, so a hold does not flash the MIDI menu first.
MIDI_HOLD_ASM = [
    "cmp r6, #0x80",
    "bne {MIDI}",
    ("bw", "0x1356"),              # the stock PRESET hold
    ("label", "MIDI"),
    "cmp r6, #0x20",
    "beq {GO}",
    ("bw", "0x1526"),              # no hold: the press and release tests
    ("label", "GO"),
    "movs r0, #2",
    "str r0, [r4, #0x74]",         # mode 2, PRESET EDIT
    ("adr", "r3", "STACK"),
    "ldm r3, {r0, r1, r2}",
    "add.w r3, r4, #0xd0",         # mode 2's stack
    "str r0, [r3]",
    "str r1, [r3, #4]",
    "str r2, [r3, #8]",
    "movs r0, #0",
    "str r0, [r3, #12]",           # TIMING from its first row
    "movs r0, #1",
    "str r0, [r3, #0x28]",         # depth 1: TIMING on top
    "ldr r6, [r4, #0x3c]",
    "orr r6, r6, #0x20",
    ("bw", "0x15b0"),              # stores r6 as the consumed set
    ("align", 4),
    ("label", "STACK"),
    ("word", f"{PRESET_EDIT:#x}"),
    ("cursor", {"menu": f"{PRESET_EDIT:#x}", "page": f"{PARENT_PAGE:#x}", "label": LINK_LABEL}),
    ("link", {"page": f"{PARENT_PAGE:#x}", "label": LINK_LABEL}),
]
MIDI_RELEASE_ASM = [
    "tst.w r8, #0x20",
    "beq {NO}",
    ("bw", "0x16ca"),              # the stock MIDI menu (mode 3)
    ("label", "NO"),
    ("bw", "0x1542"),              # the next stock test
]
# --diag: a test build that shows the last button event code and the number
# of events in place of CLOCK and ARP DIV, to map codes to buttons. Written
# to diag/ so the normal build is untouched.
DIAG_ROWS = {0xF1: {"label": "BUTTON:", "format": "%4d", "width": 4, "param": 0xF1},
             0xF2: {"label": "EVENTS:", "format": "%5d", "width": 5, "param": 0xF2}}
BTN_CALL, STOCK_BTN = 0x3DC58F, 0x3DBE1B          # event queue -> button dispatcher

ROWS = [
    {"label": "TEMPO:", "format": "%5.1f", "width": 5, "param": 0xF0},
    {"label": "CLOCK:", "options": [" INT", "MIDI"], "param": 0xF1},
    {"label": "ARP DIV:", "stock_options": "0x98bc", "width": 6, "param": 0xF2},
    {"label": "LFO1:", "format": "%7.3f", "width": 7, "param": 0xF3},
    {"label": "LFO2:", "format": "%7.3f", "width": 7, "param": 0xF4},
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
    diag = "--diag" in sys.argv[1:]
    out = HERE / "diag" if diag else HERE
    out.mkdir(exist_ok=True)
    cgt = os.environ.get("TI_CGT_C2000")
    if not cgt:
        sys.exit("set TI_CGT_C2000 to the TI C2000 code generation tools directory")
    cgt = Path(cgt)
    run([str(cgt / "bin/cl2000"), "-v28", "--float_support=fpu32", "-O2", "--gen_func_subsections=on", "--abi=eabi",
         f"-I{cgt / 'include'}"] + (["-DDIAG"] if diag else []) + [f"{NAME}.c", "-z", f"{NAME}.cmd",
         "--entry_point=info_tick", "--retain=info_midi_tick", "--retain=info_rate_knob", "--retain=info_set", "--retain=info_rate_apply"] + (["--retain=info_btn"] if diag else []) + ["--rom_model", "--disable_auto_rts",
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
        "description": "TIMING page values: TEMPO (steady while following MIDI clock), clock source, "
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
    if diag:
        spec["description"] = "DIAGNOSTIC: " + spec["description"] + "; CLOCK and ARP DIV show the last button event"
        spec["hooks"].append({"label": "button event queue -> dispatcher fn_3dbe1b (diagnostic)",
                              "addr": f"{BTN_CALL:#x}", "old": hexwords(lcr(STOCK_BTN)),
                              "new": hexwords(lcr(sym("info_btn")))})
    (out / f"{NAME}.json").write_text(json.dumps(spec, indent=2) + "\n")
    panel = {
        "name": NAME, "base_version": BASE_VERSION,
        "code": CODE,
        "routines": [routine(),
                     routine(DIV_ASM, "_f rows: division names for negative values, 4 significant digits on 7-wide rows",
                             ("0x2574", "21465046")),
                     routine(MIDI_HOLD_ASM, "hold MIDI: open TIMING (under PRESET EDIT 2)", ("0x1350", "802e40f0")),
                     routine(MIDI_RELEASE_ASM, "MIDI menu on release (was on press)", ("0x153c", "a80980f0"))],
        "menu_pages": [{"title": "TIMING", "rows": [DIAG_ROWS.get(r["param"], r) if diag else r for r in ROWS],
                        "link": {"page": f"{PARENT_PAGE:#x}", "line": 7, "label": LINK_LABEL}}],
    }
    (out / "panel_edits.json").write_text(json.dumps(panel, indent=2) + "\n")
    print(f"{NAME}.json: {hi - lo + 1} words at {lo:#x}-{hi:#x}, tick {sym('info_tick'):#x}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
