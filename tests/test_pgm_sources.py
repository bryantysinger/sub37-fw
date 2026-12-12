"""Host tests of the new PGM SRC sources (patches/pgm_sources/pgm_sources.c)
and the panel option-string edit."""

import ctypes
import shutil
import struct
import subprocess
from pathlib import Path

import numpy as np
import pytest

from sub37fw import panelpatch

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "patches" / "pgm_sources" / "pgm_sources.c"
GEN = {0: 0x7EA + 0x24, 1: 0x858 + 0x24}

HARNESS = r"""
#include <stdint.h>
#define U16 uint16_t
#define U32 uint32_t
#define S32 int32_t
unsigned char state_mem[1024] __attribute__((aligned(8)));
uint16_t params[200];
#define PARAM_VALUE(i) params[i]
#define STATE_ADDR ((uintptr_t)state_mem)
struct { uint32_t magic; float s[2]; } slew_mem;
#define SLEW_ADDR ((uintptr_t)&slew_mem)
#define RECIP(d) (1.0f / (d))
uint16_t synced[2];
#define SYNCED(obj, bus) synced[bus]
uint16_t div_due;
#define DIVIDER(lfo) div_due
#define DIV_BUS(lfo) ((unsigned)(uintptr_t)(lfo))
int stock_resets;
#define STOCK_RESET(lfo) (stock_resets++)
"""


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if not cc:
        pytest.skip("no C compiler")
    d = tmp_path_factory.mktemp("pgm")
    (d / "h.h").write_text(HARNESS)
    so = d / "pgm.so"
    subprocess.run([cc, "-shared", "-fPIC", "-O1", "-include", str(d / "h.h"), str(SRC), "-o", str(so)],
                   check=True)
    lib = ctypes.CDLL(str(so))
    lib.pgm_source.restype = ctypes.c_float
    lib.pgm_div.restype = ctypes.c_uint16
    return lib


class Synth:
    def __init__(self, lib, ticks_per_cycle=40):
        self.lib = lib
        ctypes.memset(ctypes.addressof((ctypes.c_ubyte * 1024).in_dll(lib, "state_mem")), 0, 1024)
        self.params = (ctypes.c_uint16 * 200).in_dll(lib, "params")
        for i in range(200):
            self.params[i] = 0
        ctypes.memset(ctypes.addressof((ctypes.c_ubyte * 12).in_dll(lib, "slew_mem")), 0, 12)
        self.synced = (ctypes.c_uint16 * 2).in_dll(lib, "synced")
        self.synced[0] = self.synced[1] = 0
        ctypes.c_int.in_dll(lib, "stock_resets").value = 0
        self.obj = (ctypes.c_uint16 * 0x1000)()
        for b in (0, 1):
            self.set(b, 0x14, 100_000_000 // ticks_per_cycle)
            self.set(b, 0x18, 100_000_000)
            self.set(b, 0x16, 100_000_000)           # parked generator: phase saturated

    def set(self, bus, field, v):
        a = GEN[bus] + field
        self.obj[a], self.obj[a + 1] = v & 0xFFFF, v >> 16

    def slew(self, bus, s):
        mem = (ctypes.c_ubyte * 12).in_dll(self.lib, "slew_mem")
        struct.pack_into("<If", mem, 0, 0x534C4557, 0.0)
        struct.pack_into("<f", mem, 4 + 4 * bus, s)

    def length(self, bus, v):
        self.params[33 if bus == 0 else 58] = v

    def run(self, bus, which, n):
        return [self.lib.pgm_source(bus, which, self.obj) for _ in range(n)]

    def tick(self, bus, which, due=0):
        """One control tick as on the synth: the LFO tick's divider call,
        then the source."""
        ctypes.c_uint16.in_dll(self.lib, "div_due").value = due
        assert self.lib.pgm_div(ctypes.c_void_p(bus)) == due   # passed through
        return self.lib.pgm_source(bus, which, self.obj)

    def kb_reset(self, bus):
        self.lib.pgm_kbr(bus, ctypes.c_void_p(bus), self.obj)

    @property
    def stock_resets(self):
        return ctypes.c_int.in_dll(self.lib, "stock_resets").value


def steps(out):
    vals = [out[0]]
    for v in out[1:]:
        if v != vals[-1]:
            vals.append(v)
    return vals


@pytest.mark.parametrize("which", [13, 14])
def test_steps_once_per_lfo_cycle_and_stays_in_range(lib, which):
    s = Synth(lib, ticks_per_cycle=40)
    out = np.array(s.run(0, which, 40 * 50))
    changes = np.count_nonzero(np.diff(out))
    assert 40 <= changes <= 50
    assert np.all(np.abs(out) <= 1.0)


@pytest.mark.parametrize("length", [2, 3, 5, 8, 13, 16, 31, 32])
def test_shift_register_loop_repeats_with_occasional_changes(lib, length):
    s = Synth(lib, ticks_per_cycle=10)
    s.length(0, length - 2)                           # menu index
    out = np.array(s.run(0, 13, 10 * 600))[::10]
    same = np.mean(out[length:] == out[:-length])
    assert 0.80 <= same <= 0.95                       # 1/8 of steps replaced
    if length > 2:                                    # not a shorter period
        assert np.mean(out[1:] == out[:-1]) < 0.5


@pytest.mark.parametrize("value,length", [(0, 2), (30, 32), (31, 2), (16383, 32), (8192, 17)])
def test_length_from_menu_index_or_midi_value(lib, value, length):
    s = Synth(lib, ticks_per_cycle=10)
    s.length(1, value)
    out = np.array(s.run(1, 13, 10 * 600))[::10]
    assert np.mean(out[length:] == out[:-length]) >= 0.8


# Host layout of struct pgm_state: magic, seed, reset[2], then
# bus[0] (step[32], out, y, phase, pos, primed).
RESET, BUS0, BUS_SIZE, POS = 8, 12, 144, 140


def _state(lib):
    return ctypes.addressof((ctypes.c_ubyte * 1024).in_dll(lib, "state_mem"))


def test_kb_reset_restarts_the_loop_at_step_one(lib):
    s = Synth(lib, ticks_per_cycle=10)
    s.length(0, 3)                                    # 5 steps
    base = _state(lib)
    reset = ctypes.c_uint16.from_address(base + RESET)
    pos = ctypes.c_uint16.from_address(base + BUS0 + POS)
    steps = (ctypes.c_float * 32).from_address(base + BUS0)
    s.run(0, 13, 10 * 3 + 4)                          # part way into the loop
    assert pos.value != 0
    reset.value = 1
    out = s.run(0, 13, 1)
    assert reset.value == 0 and pos.value == 0
    assert out[-1] == steps[0]                        # stepped at once, slew off
    later = s.run(0, 13, 9)                           # then a full step period
    assert pos.value == 0 and later[-1] == steps[0]
    s.run(0, 13, 1)
    assert pos.value == 1


def test_kb_reset_only_touches_its_own_bus(lib):
    s = Synth(lib, ticks_per_cycle=10)
    base = _state(lib)
    s.run(0, 13, 10 * 3 + 4)
    s.run(1, 13, 10 * 3 + 4)
    p0 = ctypes.c_uint16.from_address(base + BUS0 + POS).value
    ctypes.c_uint16.from_address(base + RESET + 2).value = 1
    s.run(0, 13, 1)
    assert ctypes.c_uint16.from_address(base + BUS0 + POS).value == p0
    assert ctypes.c_uint16.from_address(base + RESET + 2).value == 1   # waits for bus 2
    s.run(1, 13, 1)
    assert ctypes.c_uint16.from_address(base + BUS0 + BUS_SIZE + POS).value == 0


def test_shortening_keeps_the_later_steps(lib):
    s = Synth(lib, ticks_per_cycle=10)
    s.length(0, 14)                                   # 16 steps
    s.run(0, 13, 10 * 17)
    st = (ctypes.c_float * 32).from_address(ctypes.addressof(
        (ctypes.c_ubyte * 1024).in_dll(lib, "state_mem")) + BUS0)
    tail = list(st)[8:16]
    s.length(0, 6)                                    # 8 steps
    s.run(0, 13, 10 * 200)
    assert list(st)[8:16] == tail


def test_random_walk_moves_at_most_a_quarter(lib):
    s = Synth(lib, ticks_per_cycle=5)
    out = np.array(s.run(1, 14, 5 * 500))[::5]
    assert np.max(np.abs(np.diff(out))) <= 0.25 + 1e-6


def test_buses_are_independent(lib):
    s = Synth(lib, ticks_per_cycle=20)
    s.set(1, 0x14, 100_000_000 // 1000)
    a = s.run(0, 13, 2000)
    b = s.run(1, 13, 2000)
    assert len(steps(a)) > 5 * len(steps(b))


def test_rate_changes_do_not_race(lib):
    """Turning RATE rewrites the generator's fields every update; the
    sequence must keep stepping once per (new) period, not once per update."""
    s = Synth(lib, ticks_per_cycle=400)
    out = []
    for k in range(4000):
        if k % 10 == 0:                               # a knob update every 10 ticks
            s.set(0, 0x14, 100_000_000 // (400 - k // 20))
            s.set(0, 0x16, (k * 7919) % 100_000_000)  # phase rewritten each time
        out += s.run(0, 13, 1)
    assert len(steps(out)) < 30


def test_slew_smooths_steps_and_scales_with_period(lib):
    for tpc in (50, 500):
        s = Synth(lib, ticks_per_cycle=tpc)
        s.slew(0, 0.5)
        out = np.array(s.run(0, 13, tpc * 60))
        d = np.abs(np.diff(out[tpc * 10:]))
        assert d.max() < 0.1 * 50 / tpc + 0.05         # no jumps
        assert np.ptp(out) > 0.3                        # still moving
    s = Synth(lib, ticks_per_cycle=50)
    s.slew(1, 0.5)                                       # other bus only
    assert np.max(np.abs(np.diff(s.run(0, 13, 3000)))) > 0.2


def test_panel_option_string_edit():
    img = bytearray(b"\xff" * 0x200)
    opts = b"_* FILT EG|  AMP EG|KB TRACK\0"
    img[0x40:0x40 + len(opts)] = opts
    struct.pack_into("<I", img, 0x100, 0x40)
    spec = {"option_string": {"stock_addr": "0x40", "append": ["SHFTRG 8", "RND.WALK"]},
            "pointers": ["0x100"]}
    out = panelpatch.apply(bytes(img), spec)
    assert out[:0x100] == img[:0x100]
    assert panelpatch.option_count(out, 0x100) == 5
    with pytest.raises(panelpatch.PanelPatchError):
        panelpatch.apply(bytes(img), {**spec, "option_string": {"stock_addr": "0x40", "append": ["TOO LONG!"]}})


def test_sets_the_bus_bipolar_flag_for_the_led(lib):
    s = Synth(lib)
    s.run(1, 13, 1)
    assert (s.obj[0x546], s.obj[0x547]) == (0, 1)


def _panel_page(img, base=0x400):
    """A tiny MOD-EDIT-like page: template, two rows plus BACK."""
    tmpl = b"\\iMOD BUS 1       \n\nPGM SRC:________\nPGM DST:________\n\n\n    \n\0"
    img[0x40:0x40 + len(tmpl)] = tmpl
    recs = base + 0x100
    for k, prm in enumerate([41, 43, 0xFFFF]):
        struct.pack_into("<5I", img, recs + 20 * k, 0x270 if prm != 0xFFFF else 0x172,
                         0x200 + 16 * k, prm, 0, 0x903600 if prm != 0xFFFF else 0)
    struct.pack_into("<3I", img, base, 0x40, 0x30003, recs)
    return recs


def test_panel_menu_row_edit():
    img = bytearray(b"\xff" * 0x600)
    old_recs = _panel_page(img)
    spec = {"menu_rows": [{"page": "0x400", "line": 4, "label": "SHFT LEN:",
                           "options": [f"{n:2d}" for n in range(2, 33)], "column": 14, "param": 33}]}
    out = panelpatch.apply(bytes(img), spec)
    assert out[:0x600] != img
    tmpl, counts, recs = struct.unpack_from("<3I", out, 0x400)
    assert counts == 0x40004 and recs >= 0x600 and tmpl >= 0x600
    text = out[tmpl:out.index(b"\0", tmpl)].decode()
    assert text.split("\n")[4] == "SHFT LEN:     __"
    params = [struct.unpack_from("<5I", out, recs + 20 * k)[2] for k in range(4)]
    assert params == [41, 43, 33, 0xFFFF]
    rec = struct.unpack_from("<5I", out, recs + 40)
    assert rec[0] == 0x270 and rec[4] == 0x903600
    lay, lab, vlay, opt = struct.unpack_from("<4I", out, rec[1])
    assert (lay, vlay) == (9 << 16 | 4, 2 << 16 | 0x70 << 8 | 4)
    assert out[lab:out.index(b"\0", lab)] == b"SHFT LEN:"
    o = out[opt:out.index(b"\0", opt)]
    assert o.startswith(b"_* 2| 3|") and o.endswith(b"|32") and o.count(b"|") == 30
    assert out[old_recs:old_recs + 60] == img[old_recs:old_recs + 60]   # stock records untouched
    with pytest.raises(panelpatch.PanelPatchError):                     # line in use
        panelpatch.apply(bytes(img), {"menu_rows": [{**spec["menu_rows"][0], "line": 2}]})


def test_panel_edits_on_the_real_image():
    """The committed panel_edits.json applies to the stock 1.2.0 panel image,
    and the PGM SRC list and both MOD EDIT pages come out as intended."""
    import json
    from sub37fw import images, release
    zips = sorted((ROOT / "firmware").glob("*1.2.0*.zip"))
    if not zips:
        pytest.skip("no 1.2.0 firmware zip")
    spec = json.loads((ROOT / "patches" / "pgm_sources" / "panel_edits.json").read_text())
    stock = (ROOT / "work" / "extract" / "panel_arm_1.2.0_00000000.bin")
    if not stock.exists():
        pytest.skip("no extracted panel image")
    img = stock.read_bytes()
    out = panelpatch.apply(img, spec)
    assert panelpatch.option_count(out, 0xB588) == 15
    for page, prm, bus in ((0xBBD0, 33, "1"), (0xBBE8, 58, "2")):
        tmpl, counts, recs = struct.unpack_from("<3I", out, page)
        assert counts == 0x60006
        lines = out[tmpl:out.index(b"\0", tmpl)].decode().split("\n")
        assert lines[0].startswith("\\iMOD BUS " + bus) and lines[6] == "SHFT LEN:     __"
        params = [struct.unpack_from("<5I", out, recs + 20 * k)[2] for k in range(6)]
        assert params[4:] == [prm, 0xFFFF]
    assert len(out) - len(img) < 1024


# Synced buses step on the clock divider's boundaries (the master grid).
FIRED, ACTIVE = BUS0 + 2 * BUS_SIZE, BUS0 + 2 * BUS_SIZE + 4


def test_synced_steps_only_on_divider_boundaries(lib):
    s = Synth(lib, ticks_per_cycle=7)                  # own phase would step every 7
    s.synced[0] = 1
    out = [s.tick(0, 13, due=(t % 10 == 3)) for t in range(200)]
    changes = [t for t in range(1, 200) if out[t] != out[t - 1]]
    assert changes and all(t % 10 == 3 for t in changes)
    assert len(changes) >= 15                         # nearly every boundary changes value


def test_synced_kb_reset_waits_for_the_next_boundary(lib):
    s = Synth(lib, ticks_per_cycle=10)
    s.synced[0] = 1
    s.length(0, 3)                                    # 5 steps
    base = _state(lib)
    pos = ctypes.c_uint16.from_address(base + BUS0 + POS)
    steps = (ctypes.c_float * 32).from_address(base + BUS0)
    for t in range(34):
        s.tick(0, 13, due=(t % 10 == 0))
    assert pos.value != 0
    p = pos.value
    s.kb_reset(0)                                     # key pressed between boundaries
    assert s.stock_resets == 0                        # divider left on the grid
    for _ in range(5):
        s.tick(0, 13)
        assert pos.value == p                         # nothing until the boundary
    out = s.tick(0, 13, due=1)
    assert pos.value == 0 and out == steps[0]         # loop restarts on the beat
    s.tick(0, 13, due=1)
    assert pos.value == 1


def test_free_running_kb_reset_is_unchanged(lib):
    s = Synth(lib, ticks_per_cycle=10)
    base = _state(lib)
    pos = ctypes.c_uint16.from_address(base + BUS0 + POS)
    for _ in range(34):
        s.tick(0, 13)
    s.kb_reset(0)
    assert s.stock_resets == 1                        # stock reset still runs
    s.tick(0, 13)
    assert pos.value == 0                             # and the loop restarts at once


def test_kb_reset_leaves_stock_lfos_alone(lib):
    s = Synth(lib, ticks_per_cycle=10)
    s.synced[1] = 1
    for _ in range(5):                                # bus 2 not on these sources
        s.lib.pgm_div(ctypes.c_void_p(1))
    s.kb_reset(1)
    assert s.stock_resets == 1                        # synced stock LFO: stock reset


def test_active_counts_down_when_the_source_stops(lib):
    s = Synth(lib, ticks_per_cycle=10)
    s.synced[0] = 1
    s.tick(0, 13)
    active = ctypes.c_uint16.from_address(_state(lib) + ACTIVE)
    assert active.value == 2
    s.lib.pgm_div(ctypes.c_void_p(0))
    s.lib.pgm_div(ctypes.c_void_p(0))                 # source switched away: no pgm_source
    assert active.value == 0
    s.kb_reset(0)
    assert s.stock_resets == 1


def test_divider_calls_for_other_objects_are_passed_through(lib):
    s = Synth(lib, ticks_per_cycle=10)
    s.tick(0, 13)
    ctypes.c_uint16.in_dll(lib, "div_due").value = 1
    assert lib.pgm_div(ctypes.c_void_p(7)) == 1
    fired = (ctypes.c_uint16 * 2).from_address(_state(lib) + FIRED)
    assert fired[0] == 0 and fired[1] == 0
