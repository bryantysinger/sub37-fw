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
            entry=("0x3ae0", "1e462846"), call=False) -> dict:
    code, relocs = assemble(asm)
    e = {"addr": entry[0], "old": entry[1]}
    if call:
        e["call"] = True
    return {"label": label, "bytes": code.hex(), "relocs": relocs, "entry": e}


# The TIMING page, linked from line 7 of PRESET EDIT 2.
PARENT_PAGE = 0xBC90
LINK_LABEL = "TIMING        >>"
# The info home screen. Hold MIDI to switch the home screen (UI mode 0)
# between the stock one and an info screen with the TIMING values; back on
# the stock one after a power cycle.
#
# The panel's button handler fn_112c (r4 = UI object, r6 = buttons down and
# not consumed, r8 = buttons released, bit 0x20 MIDI, 0x80 PRESET) opens a
# menu by setting the UI mode (+0x74); each mode keeps a menu stack at +0x78
# + 0x2C x mode, five (menu, cursor) entries. Mode 0 never goes past the
# first (its pages have no links), so its spare entries hold the switch
# (UI + 0x9C, INFO_ON when on) and a copy of the name's first 14 characters
# (UI + 0x80, NUL-terminated).
#
# The home page itself is not on the stack: fn_70e4 picks it from eight
# stock pages by the ARP/SEQ state (status 0x100: 0 none, 1-2 a status line,
# 3 EDIT) and PANEL (status 0x604, +4). With the switch on, the plain page
# and the status-line page give way to the info pages (0x7138). Their first
# records are the stock page's own bank, preset and category rows, in the
# same order, so the mode-0 cursor stays valid and the encoder edits them as
# on the stock page; the rest are display-only fields. The asterisks the
# panel draws while a preset is edited (5 pixels at each edge beside lines
# 0-3, when status 0x603 is 0) are kept clear: columns 1-14 only there.
INFO_ON = 0x4F464E49           # "INFO"
INFO_FLAG, NAME_COPY = 0x9C, 0x80
NAME_ID = 0x1020               # "_s" id: the name's first 14 characters
NAME_LEN = 14

# Hold MIDI (0.8-1.6 s window, the stock PRESET hold's, test at 0x1350):
# from the home screen, switch; from anywhere else, go home with the info
# screen on. MIDI is marked consumed, so its release does nothing.
MIDI_HOLD_ASM = [
    "cmp r6, #0x80",
    "bne {MIDI}",
    ("bw", "0x1356"),              # the stock PRESET hold
    ("label", "MIDI"),
    "cmp r6, #0x20",
    "beq {GO}",
    ("bw", "0x1526"),              # no hold: the press and release tests
    ("label", "GO"),
    ("adr", "r3", "ON"),
    "ldr r1, [r3]",
    f"ldr r2, [r4, #{INFO_FLAG:#x}]",
    "ldr r0, [r4, #0x74]",
    "cbnz r0, {SET}",              # not home: go home, info on
    "cmp r2, r1",
    "it eq; moveq r1, #0",                # home and on: off
    ("label", "SET"),
    f"str r1, [r4, #{INFO_FLAG:#x}]",
    "movs r0, #0",
    "str r0, [r4, #0x74]",         # mode 0, home
    "ldr r6, [r4, #0x3c]",
    "orr r6, r6, #0x20",
    ("bw", "0x15b0"),              # stores r6 as the consumed set
    ("align", 4),
    ("label", "ON"),
    ("word", f"{INFO_ON:#x}"),
]

# fn_70e4, mode 0: r0 = the stock page for index r4 (sp array), r5 = UI.
HOME_PICK_ASM = [
    "ldr.w r0, [sp, r4, lsl #2]",  # the stock pick, as replaced
    ("adr", "r3", "LIT"),
    f"ldr r2, [r5, #{INFO_FLAG:#x}]",
    "ldr r1, [r3]",
    "cmp r2, r1",
    "bne {OUT}",
    "cmp r4, #0",
    "it eq; ldreq r0, [r3, #4]",          # plain: info
    "beq {OUT}",
    "cmp r4, #2",
    "it ls; ldrls r0, [r3, #8]",          # ARP/SEQ status line: info with it
    ("label", "OUT"),
    ("bw", "0x713c"),
    ("align", 4),
    ("label", "LIT"),
    ("word", f"{INFO_ON:#x}"),
    ("page", {"key": "info_home"}),
    ("page", {"key": "info_home_status"}),
]

# The screen drawer (0x3330) draws the status line's extras (fn_6920) for
# the stock status page 0xBE60 among others; it sees the info pages as the
# stock pages they stand for. Called with BL in place of BL fn_70e4.
HOME_SAME_ASM = [
    "push {r4, lr}",
    ("bl", "0x70e4"),
    ("adr", "r3", "LIT"),
    "ldr r1, [r3]",
    "cmp r0, r1",
    "it eq; ldreq r0, [r3, #8]",
    "ldr r1, [r3, #4]",
    "cmp r0, r1",
    "it eq; ldreq r0, [r3, #12]",
    "pop {r4, pc}",
    ("align", 4),
    ("label", "LIT"),
    ("page", {"key": "info_home"}),
    ("page", {"key": "info_home_status"}),
    ("word", "0xbe38"),
    ("word", "0xbe60"),
]

# fn_9558(ui, id), the "_s" text getter (a "_s" field draws to the screen
# edge, not to its width, so each text is a NUL-terminated copy in mode 0's
# spare stack entries): NAME_ID the name's first 14 characters (UI + 0x80);
# BANK_ID and PRESET_ID the bank and preset numbers as two digits (UI + 0x90,
# UI + 0x94), from the getters the stock tall digits use (fn_8cd2, fn_8d00,
# 0-based), so they show in the normal font and cannot be selected.
BANK_ID, PRESET_ID = NAME_ID + 1, NAME_ID + 2
NAME_ASM = [
    f"movw r2, #{NAME_ID:#x}",
    "subs r3, r1, r2",
    "cmp r3, #2",
    "bhi {STOCK}",
    "push {r4, r5, lr}",
    "mov r4, r0",
    "mov r5, r3",
    "cbnz r5, {NUM}",
    "ldr r1, [r4, #0x68]",
    "add.w r1, r1, #0x1440",       # the name (fn_982c)
    f"add.w r0, r4, #{NAME_COPY:#x}",
    "movs r2, #0",
    ("label", "COPY"),
    "ldrb r3, [r1, r2]",
    "strb r3, [r0, r2]",
    "adds r2, #1",
    f"cmp r2, #{NAME_LEN}",
    "bne {COPY}",
    "movs r3, #0",
    "strb r3, [r0, r2]",
    "pop {r4, r5, pc}",
    ("label", "NUM"),
    "cmp r5, #1",
    "bne {PRE}",
    ("bl", "0x8cd2"),              # bank
    "b {CONV}",
    ("label", "PRE"),
    ("bl", "0x8d00"),              # preset
    ("label", "CONV"),
    "adds r0, #1",
    "movs r2, #0x30",              # tens digit
    ("label", "TENS"),
    "cmp r0, #10",
    "blo {ONES}",
    "subs r0, #10",
    "adds r2, #1",
    "b {TENS}",
    ("label", "ONES"),
    "adds r1, r0, #0x30",
    f"add.w r0, r4, #{NAME_COPY + 0xC:#x}",
    "add.w r0, r0, r5, lsl #2",    # UI + 0x90 (bank) or 0x94 (preset)
    "strb r2, [r0]",
    "strb r1, [r0, #1]",
    "movs r1, #0",
    "strb r1, [r0, #2]",
    "pop {r4, r5, pc}",
    ("label", "STOCK"),
    "movw r2, #0x1005",            # as replaced
    ("bw", "0x955c"),
]

CLOCK_OPTIONS = [" INT", " EXT"]
HOME_FIELDS = [
    {"line": 0, "column": 1, "width": NAME_LEN, "string": True, "id": NAME_ID},
    {"line": 1, "column": 1, "width": 5, "format": "%5.1f", "id": 0xF0},
    {"line": 1, "column": 11, "width": 4, "options": CLOCK_OPTIONS, "id": 0xF1},
    {"line": 2, "column": 9, "width": 6, "stock_options": "0x98bc", "id": 0xF2},
    {"line": 3, "column": 8, "width": 7, "format": "%7.3f", "id": 0xF3},
    {"line": 4, "column": 8, "width": 7, "format": "%7.3f", "id": 0xF4},
    {"line": 6, "column": 4, "width": 2, "string": True, "id": BANK_ID},
    {"line": 6, "column": 14, "width": 2, "string": True, "id": PRESET_ID},
]
HOME_TEMPLATE = [
    "",
    " _____ BPM ____",
    " ARP DIV ______",
    " LFO1   _______",
    " LFO2   _______",
    "",
    "BNK:__ PRESET:__",
]
# No rows: nothing on the info screen takes the cursor (the stock screen's
# bank, preset and category rows stay on the stock screen). The status-line
# page shows the stock status line's step fields and ARP/SEQ name as
# display-only copies of the stock records (4, 5 and 7 of 0xBCB4).
PAGES = [
    {"key": "info_home", "rows_from": "0xbcc0", "rows": 0, "fields": HOME_FIELDS,
     "template": HOME_TEMPLATE + [""]},
    {"key": "info_home_status", "rows_from": "0xbcb4", "rows": 0, "fields": HOME_FIELDS,
     "copy_fields": [4, 5, 7], "copy_as_display": True,
     "template": HOME_TEMPLATE + ["\\i   ____\\i __\\i/__\\i    "]},
]
# MIDI opened its menu on press (0x153C); on release now, as PRESET does,
# so a hold does not flash the MIDI menu first.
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
# --load: a test build that measures the control tick (timer-1 ISR) and
# shows it in place of TEMPO, LFO1 and LFO2 on the TIMING page. Written to
# load/; its extra code goes in the space diag_pwm uses (info_load.cmd).
LOAD_ROWS = {0xF0: {"label": "LOAD PCT:", "format": "%5.1f", "width": 5, "param": 0xF0},
             0xF3: {"label": "PEAK US:", "format": "%7.3f", "width": 7, "param": 0xF3},
             0xF4: {"label": "MAX US:", "format": "%7.3f", "width": 7, "param": 0xF4}}
ISR_CALL, STOCK_ETICK = 0x3ED5F9, 0x3DA84F         # tick ISR (timer 1) -> engine tick

ROWS = [
    {"label": "TEMPO:", "format": "%5.1f", "width": 5, "param": 0xF0},
    {"label": "CLOCK:", "options": CLOCK_OPTIONS, "param": 0xF1},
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
    load = "--load" in sys.argv[1:]
    out = HERE / "diag" if diag else HERE / "load" if load else HERE
    out.mkdir(exist_ok=True)
    cgt = os.environ.get("TI_CGT_C2000")
    if not cgt:
        sys.exit("set TI_CGT_C2000 to the TI C2000 code generation tools directory")
    cgt = Path(cgt)
    run([str(cgt / "bin/cl2000"), "-v28", "--float_support=fpu32", "-O2", "--gen_func_subsections=on", "--abi=eabi",
         f"-I{cgt / 'include'}"] + (["-DDIAG"] if diag else []) + (["-DLOAD"] if load else [])
        + [f"{NAME}.c", "-z", f"{NAME}_load.cmd" if load else f"{NAME}.cmd",
         "--entry_point=info_tick", "--retain=info_midi_tick", "--retain=info_rate_knob", "--retain=info_set", "--retain=info_rate_apply"] + (["--retain=info_btn"] if diag else []) + (["--retain=info_isr"] if load else []) + ["--rom_model", "--disable_auto_rts",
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
    if load:
        spec["description"] = ("DIAGNOSTIC: " + spec["description"] + "; TIMING shows the control tick's "
                               "load: LOAD PCT (average, % of the tick), PEAK US (worst this second), MAX US (worst since power-up)")
        spec["hooks"].append({"label": "tick ISR (timer 1) -> engine tick fn_3da84f (load diagnostic)",
                              "addr": f"{ISR_CALL:#x}", "old": hexwords(lcr(STOCK_ETICK)),
                              "new": hexwords(lcr(sym("info_isr")))})
    (out / f"{NAME}.json").write_text(json.dumps(spec, indent=2) + "\n")
    panel = {
        "name": NAME, "base_version": BASE_VERSION,
        "code": CODE,
        "routines": [routine(),
                     routine(DIV_ASM, "_f rows: division names for negative values, 4 significant digits on 7-wide rows",
                             ("0x2574", "21465046")),
                     routine(MIDI_HOLD_ASM, "hold MIDI: switch the info home screen", ("0x1350", "802e40f0")),
                     routine(MIDI_RELEASE_ASM, "MIDI menu on release (was on press)", ("0x153c", "a80980f0")),
                     routine(HOME_PICK_ASM, "home screen: the info pages when switched on", ("0x7138", "5df82400")),
                     routine(HOME_SAME_ASM, "screen drawer: info pages count as the stock home pages", ("0x3330", "03f0d8fe"), call=True),
                     routine(NAME_ASM, "_s text getter: name (14 characters), bank and preset", ("0x9558", "41f20502"))],
        "pages": PAGES,
        "menu_pages": [{"title": "TIMING", "rows": [DIAG_ROWS.get(r["param"], r) if diag else LOAD_ROWS.get(r["param"], r) if load else r
                                                for r in ROWS],
                        "link": {"page": f"{PARENT_PAGE:#x}", "line": 7, "label": LINK_LABEL}}],
    }
    (out / "panel_edits.json").write_text(json.dumps(panel, indent=2) + "\n")
    print(f"{NAME}.json: {hi - lo + 1} words at {lo:#x}-{hi:#x}, tick {sym('info_tick'):#x}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
