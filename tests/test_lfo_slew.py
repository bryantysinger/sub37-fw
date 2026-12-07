"""Host tests of the LFO slew patch (patches/lfo_slew/lfo_slew.c), compiled with
the system C compiler against a stub generator and setter. Generator words are
emulated as 16-bit units so the C28x field offsets carry over."""

import ctypes
import math
import shutil
import subprocess
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "patches" / "lfo_slew" / "lfo_slew.c"
SHIFT = 0x35A5
MOD1_RATE, MOD2_RATE = 0x17, 0x30
MOD1_SYNC, MOD2_SYNC = 0x1B, 0x34
KNOB_RAW = {MOD1_SYNC: 0x30A, MOD2_SYNC: 0x392}

HARNESS = r"""
#include <stdint.h>
#define U16 uint16_t
#define U32 uint32_t
#define RECIP(d) (1.0f / (d))
uint16_t *gen_mod1;
#define IS_MOD1(g) ((g) == gen_mod1)
unsigned char state_mem[64];
#define STATE_ADDR ((uintptr_t)state_mem)
unsigned int setter_calls, setter_index, setter_value;
void fn_3daf8f(unsigned int index, unsigned int value, void *obj)
{
    (void)obj; setter_calls++; setter_index = index; setter_value = value;
}
/* Square, saw or triangle from the generator's own phase fields. */
float fn_3e7e13(void *g)
{
    uint16_t *gen = g;
    uint32_t *ph = (uint32_t *)(gen + 0x16), inc = *(uint32_t *)(gen + 0x14),
             per = *(uint32_t *)(gen + 0x18);
    float t;
    *ph += inc;
    if (*ph >= per) *ph -= per;
    t = (float)*ph / (float)per;
    if (gen[2] == 5) return t < 0.5f ? 1.0f : 0.0f;
    if (gen[2] == 2) return t;
    return t < 0.5f ? 4.0f * t - 1.0f : 3.0f - 4.0f * t;
}
"""


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if not cc:
        pytest.skip("no C compiler")
    d = tmp_path_factory.mktemp("slew")
    (d / "harness.h").write_text(HARNESS)
    so = d / "slew.so"
    subprocess.run([cc, "-shared", "-fPIC", "-O1", "-include", str(d / "harness.h"), str(SRC),
                    "-o", str(so)], check=True)
    lib = ctypes.CDLL(str(so))
    lib.lfo_slew_tick.restype = ctypes.c_float
    return lib


class Rig:
    PERIOD = 100_000_000

    def __init__(self, lib):
        self.lib = lib
        self.obj = (ctypes.c_uint16 * (SHIFT + 1))()
        self.gens = [(ctypes.c_uint16 * 0x60)() for _ in range(2)]
        ctypes.c_void_p.in_dll(lib, "gen_mod1").value = ctypes.addressof(self.gens[0])
        ctypes.memset(ctypes.addressof((ctypes.c_ubyte * 64).in_dll(lib, "state_mem")), 0, 64)
        ctypes.c_uint.in_dll(lib, "setter_calls").value = 0
        for g in self.gens:
            self.set_lfo(g, code=5, ticks_per_cycle=200)

    def set_lfo(self, g, code, ticks_per_cycle):
        g[2] = code
        u32 = ctypes.cast(ctypes.addressof(g), ctypes.POINTER(ctypes.c_uint32))
        u32[0x14 // 2] = self.PERIOD // ticks_per_cycle
        u32[0x16 // 2] = 0
        u32[0x18 // 2] = self.PERIOD
        ctypes.cast(ctypes.addressof(g) + 0x48 * 2, ctypes.POINTER(ctypes.c_float))[0] = 0.0

    def knob(self, index, value, shift):
        self.obj[SHIFT] = 1 if shift else 0
        self.lib.lfo_slew_knob(index, value, self.obj)

    def run(self, g, n):
        out = []
        y = ctypes.cast(ctypes.addressof(g) + 0x48 * 2, ctypes.POINTER(ctypes.c_float))
        for _ in range(n):
            y[0] = self.lib.lfo_slew_tick(g)
            out.append(y[0])
        return out

    @property
    def setter(self):
        get = lambda n: ctypes.c_uint.in_dll(self.lib, n).value
        return get("setter_calls"), get("setter_index"), get("setter_value")


def test_rate_knob_is_stock_with_shift_off(lib):
    r = Rig(lib)
    r.knob(MOD1_RATE, 12345, shift=False)
    assert r.setter == (1, MOD1_RATE, 12345)


def test_rate_knob_sets_slew_not_rate_with_shift_on(lib):
    r = Rig(lib)
    r.knob(MOD1_RATE, 16383, shift=True)
    assert r.setter[0] == 0
    out = r.run(r.gens[0], 400)
    assert max(out) < 0.999 and min(out[100:]) > 0.001


def test_passthrough_before_any_shifted_turn_even_with_garbage_ram(lib):
    r = Rig(lib)
    (ctypes.c_ubyte * 64).in_dll(lib, "state_mem")[4] = 0x7F
    out = r.run(r.gens[0], 400)
    assert set(out) == {0.0, 1.0}


def test_bottom_of_knob_is_off(lib):
    r = Rig(lib)
    r.knob(MOD1_RATE, 16383, shift=True)
    r.knob(MOD1_RATE, 100, shift=True)
    assert set(r.run(r.gens[0], 400)) == {0.0, 1.0}


def test_triangle_is_not_slewed(lib):
    r = Rig(lib)
    r.knob(MOD1_RATE, 16383, shift=True)
    r.set_lfo(r.gens[0], code=6, ticks_per_cycle=200)
    out = r.run(r.gens[0], 400)
    assert max(out) == pytest.approx(1.0, abs=0.03) and min(out) == pytest.approx(-1.0, abs=0.03)


def test_lfos_are_independent(lib):
    r = Rig(lib)
    r.knob(MOD2_RATE, 16383, shift=True)
    assert set(r.run(r.gens[0], 400)) == {0.0, 1.0}
    assert max(r.run(r.gens[1], 400)) < 0.999


@pytest.mark.parametrize("ticks", [40, 200, 2000])
def test_time_constant_is_a_fraction_of_the_period(lib, ticks):
    """Half-knob gives s = 0.5 * u^2 periods; the step response of the square's
    first edge reaches 1 - 1/e after about s * period."""
    r = Rig(lib)
    value = 256 + (16383 - 256) // 2
    u = (value - 256) / (16383 - 256)
    s = 0.5 * u * u
    r.knob(MOD1_RATE, value, shift=True)
    r.set_lfo(r.gens[0], code=5, ticks_per_cycle=ticks)
    out = r.run(r.gens[0], ticks // 2)
    tau = s * ticks
    k = next(i for i, v in enumerate(out) if v >= 1 - math.exp(-1))
    assert k + 1 == pytest.approx(tau, rel=0.15, abs=1.5)


@pytest.mark.parametrize("index,lfo", [(MOD1_SYNC, 0), (MOD2_SYNC, 1)])
def test_sync_on_division_call_uses_the_raw_knob(lib, index, lfo):
    r = Rig(lib)
    r.knob(index, 77, shift=False)
    assert r.setter == (1, index, 77)
    r.obj[KNOB_RAW[index]] = 16383
    r.knob(index, 5, shift=True)
    assert r.setter[0] == 1
    assert max(r.run(r.gens[lfo], 400)) < 0.999
    assert set(r.run(r.gens[1 - lfo], 400)) == {0.0, 1.0}
    r.obj[KNOB_RAW[index]] = 0
    r.knob(index, 5, shift=True)
    r.set_lfo(r.gens[lfo], code=5, ticks_per_cycle=200)
    assert set(r.run(r.gens[lfo], 400)) == {0.0, 1.0}


# ---- variant with the slew in the reserved preset parameters (--preset) ----

PRESET_HARNESS = HARNESS.replace("unsigned char state_mem[64];", """unsigned char state_mem[64];
unsigned int preset_params[64];
#define SLEW_IN_PRESET 1
#define PARAM_VALUE(i) (preset_params[i])""")


@pytest.fixture(scope="module")
def plib(tmp_path_factory):
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if not cc:
        pytest.skip("no C compiler")
    d = tmp_path_factory.mktemp("slewp")
    (d / "harness.h").write_text(PRESET_HARNESS)
    so = d / "slewp.so"
    subprocess.run([cc, "-shared", "-fPIC", "-O1", "-include", str(d / "harness.h"), str(SRC),
                    "-o", str(so)], check=True)
    lib = ctypes.CDLL(str(so))
    lib.lfo_slew_tick.restype = ctypes.c_float
    return lib


def test_preset_variant_knob_writes_the_reserved_parameter(plib):
    r = Rig(plib)
    r.knob(MOD2_RATE, 9000, shift=True)
    assert r.setter == (1, 54, 9000)
    r.obj[KNOB_RAW[MOD1_SYNC]] = 12000
    r.knob(MOD1_SYNC, 3, shift=True)
    assert r.setter == (2, 34, 12000)
    r.knob(MOD1_RATE, 500, shift=False)
    assert r.setter == (3, MOD1_RATE, 500)


def test_preset_variant_slew_follows_the_parameter(plib):
    r = Rig(plib)
    params = (ctypes.c_uint * 64).in_dll(plib, "preset_params")
    params[34], params[54] = 0, 16383
    assert set(r.run(r.gens[0], 400)) == {0.0, 1.0}
    assert max(r.run(r.gens[1], 400)) < 0.999
    params[54] = 0                                    # e.g. a preset with no slew loaded
    r.set_lfo(r.gens[1], code=5, ticks_per_cycle=200)
    assert set(r.run(r.gens[1], 400)) == {0.0, 1.0}
