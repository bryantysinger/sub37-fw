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
    return lib


class Synth:
    def __init__(self, lib, ticks_per_cycle=40):
        self.lib = lib
        ctypes.memset(ctypes.addressof((ctypes.c_ubyte * 1024).in_dll(lib, "state_mem")), 0, 1024)
        self.params = (ctypes.c_uint16 * 200).in_dll(lib, "params")
        for i in range(200):
            self.params[i] = 0
        ctypes.memset(ctypes.addressof((ctypes.c_ubyte * 12).in_dll(lib, "slew_mem")), 0, 12)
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


# Host layout of struct pgm_state: magic, seed, reset[2], ping[2], then
# bus[0] (step[32], out, y, phase, pos, primed, ping_target, ping_rise).
RESET, PING, BUS0, BUS_SIZE, POS = 8, 12, 16, 152, 140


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
    assert panelpatch.option_count(out, 0xB588) == 16
    for page, prm, bus in ((0xBBD0, 33, "1"), (0xBBE8, 58, "2")):
        tmpl, counts, recs = struct.unpack_from("<3I", out, page)
        assert counts == 0x60006
        lines = out[tmpl:out.index(b"\0", tmpl)].decode().split("\n")
        assert lines[0].startswith("\\iMOD BUS " + bus) and lines[6] == "SHFT LEN:     __"
        params = [struct.unpack_from("<5I", out, recs + 20 * k)[2] for k in range(6)]
        assert params[4:] == [prm, 0xFFFF]
    assert len(out) - len(img) < 1024


def _ping(s, lib, bus=0, velocity=1.0):
    s.run(bus, 15, 1)                                     # state initialised, as on the synth
    base = _state(lib)
    ctypes.c_float.from_address(ctypes.addressof(s.obj) + 2 * 0xA6E).value = velocity
    ctypes.c_uint16.from_address(base + PING + 2 * bus).value = 1


def test_ping_strikes_then_decays_to_a_tenth_in_one_period(lib):
    s = Synth(lib, ticks_per_cycle=2000)
    assert max(s.run(0, 15, 100)) == 0.0                 # silent until a note
    _ping(s, lib)
    out = s.run(0, 15, 100)
    assert out[0] > 0.05 and max(out) == pytest.approx(1.0, abs=0.003)
    peak = out.index(max(out))
    assert 40 <= peak <= 100                              # a few ms of rise
    out = s.run(0, 15, 2000 - (100 - peak))
    assert out[-1] == pytest.approx(0.1, rel=0.05)        # one RATE period
    assert all(b <= a for a, b in zip(out, out[1:]))
    half = next(i for i, v in enumerate(out) if v < 0.5)
    tenth = len(out)
    assert half < tenth / 5                               # fast, then a long tail


def test_ping_is_unipolar_and_flags_the_led(lib):
    s = Synth(lib, ticks_per_cycle=500)
    _ping(s, lib, bus=1, velocity=0.7)
    out = s.run(1, 15, 3000)
    assert min(out) >= 0.0 and max(out) <= 1.0
    assert s.obj[0x546 + 1] == 0


def test_harder_strikes_ring_longer(lib):
    times = {}
    for v in (0.3, 1.0):
        s = Synth(lib, ticks_per_cycle=1000)
        _ping(s, lib, velocity=v)
        out = s.run(0, 15, 5000)
        times[v] = next(i for i, x in enumerate(out) if i > 100 and x < 0.05)
    assert times[1.0] > times[0.3]


def test_restrike_adds_to_what_is_left(lib):
    s = Synth(lib, ticks_per_cycle=1000)
    _ping(s, lib, velocity=0.5)
    left = s.run(0, 15, 400)[-1]
    _ping(s, lib, velocity=0.5)
    peak = max(s.run(0, 15, 100))
    assert peak == pytest.approx(left + 0.5 * (1 - left), abs=0.003)
    assert peak > 0.5

