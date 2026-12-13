"""Host tests of the LFO delay/fade-in patch (patches/lfo_fade/lfo_fade.c),
compiled with the system C compiler against stubs for the button library,
the setter, the LED bitmap, the clock and the parameter values."""

import ctypes
import shutil
import subprocess
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "patches" / "lfo_fade" / "lfo_fade.c"
TICK_HZ = 1e6 / 75

HARNESS = r"""
#include <stdint.h>
#define HOST 1
#define U16 uint16_t
#define U32 uint32_t
unsigned char state_mem[256];
uint16_t params[200];
float lfo_out[2];
uint16_t kbr[2];
#define STATE_ADDR ((uintptr_t)state_mem)
#define LFO_OUT_ADDR(n) ((uintptr_t)&lfo_out[n])
#define KBR_ADDR(n) ((uintptr_t)&kbr[n])
#define PARAM_VALUE(i) (params[i])
#define UI_OBJ ((void *)0x1234)
uint32_t now_us;
int pressed_flag, released_flag, orig_calls;
int set_calls; unsigned set_index[16], set_value[16];
unsigned led_bits[64]; int led_calls;
#define PRESSED(b)      (pressed_flag ? (pressed_flag = 0, 1) : 0)
#define RELEASED(b)     (released_flag ? (released_flag = 0, 1) : 0)
#define ORIG(o)         (orig_calls++)
#define SETTER(i, v, o) (set_index[set_calls & 15] = (i), set_value[set_calls & 15] = (v), set_calls++, params[i] = (v))
#define LED(o, id, on)  (led_calls++, led_bits[id] = (on))
#define NOW()           (now_us)
#define RECIP(d)        (1.0f / (d))
"""


@pytest.fixture()
def lib(tmp_path):
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if not cc:
        pytest.skip("no C compiler")
    (tmp_path / "harness.h").write_text(HARNESS)
    so = tmp_path / "fade.so"
    subprocess.run([cc, "-shared", "-fPIC", "-O1", "-include", str(tmp_path / "harness.h"), str(SRC),
                    "-o", str(so)], check=True)
    lib = ctypes.CDLL(str(so))
    for f in ("fade_src1", "fade_src2"):
        getattr(lib, f).restype = ctypes.c_float
    for f in ("fade_press1", "fade_press2"):
        getattr(lib, f).argtypes = [ctypes.c_void_p]
        getattr(lib, f).restype = ctypes.c_uint16
    lib.fade_poll.argtypes = [ctypes.c_void_p]
    return lib


ON, DELAY, FADE = (73, 74), (59, 78), (75, 123)
TIMES = [0, .05, .1, .15, .2, .25, .3, .35, .4, .5, .6, .7, .8, .9, 1.0,
         1.2, 1.4, 1.6, 1.8, 2.0, 2.5, 3.0, 3.5, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]


class Synth:
    def __init__(self, lib):
        self.lib = lib
        self.p = (ctypes.c_uint16 * 200).in_dll(lib, "params")
        self.out = (ctypes.c_float * 2).in_dll(lib, "lfo_out")
        self.kbr = (ctypes.c_uint16 * 2).in_dll(lib, "kbr")
        self.leds = (ctypes.c_uint * 64).in_dll(lib, "led_bits")
        self.now = ctypes.c_uint32.in_dll(lib, "now_us")
        self.now.value = 1_000_000
        self.out[0] = self.out[1] = 1.0
        self.poll()

    def g(self, name):
        return ctypes.c_int.in_dll(self.lib, name)

    def poll(self):
        self.lib.fade_poll(None)

    def set(self, bus, on, delay, fade):
        self.p[ON[bus]], self.p[DELAY[bus]], self.p[FADE[bus]] = on, delay, fade
        self.poll()

    def src(self, bus):
        return (self.lib.fade_src1 if bus == 0 else self.lib.fade_src2)()

    def run(self, seconds, bus=0):
        """Tick for `seconds`; return the last output."""
        y = None
        for _ in range(int(round(seconds * TICK_HZ))):
            y = self.src(bus)
        return y

    def advance(self, us, step=10_000):
        for _ in range(us // step):
            self.now.value += step
            self.poll()

    def button(self, bus, down):
        self.g("pressed_flag" if down else "released_flag").value = 1
        return (self.lib.fade_press1 if bus == 0 else self.lib.fade_press2)(None)


def test_off_passes_the_lfo_through(lib):
    s = Synth(lib)
    s.out[0], s.out[1] = 0.37, -0.5
    assert s.src(0) == pytest.approx(0.37) and s.src(1) == pytest.approx(-0.5)
    lib.fade_restart()
    assert s.src(0) == pytest.approx(0.37)
    assert s.g("orig_calls").value == 1                 # the replaced call still runs


def test_delay_then_linear_ramp(lib):
    s = Synth(lib)
    s.set(0, 1, 9, 14)                                  # 0.5 s, 1.0 s
    lib.fade_restart()
    assert s.run(0.49) == 0.0
    assert s.run(0.02) == pytest.approx(0.01, abs=0.005)     # just past the delay
    assert s.run(0.49) == pytest.approx(0.5, abs=0.005)      # half way through the fade
    assert s.run(0.49) == pytest.approx(0.99, abs=0.005)
    assert s.run(0.02) == 1.0
    assert s.run(5.0) == 1.0
    assert s.src(1) == 1.0                              # MOD 2 is independent


def test_scales_whatever_the_lfo_outputs(lib):
    s = Synth(lib)
    s.set(1, 1, 0, 14)                                  # no delay, 1 s fade
    lib.fade_restart()
    s.out[1] = -0.8
    assert s.run(0.25, bus=1) == pytest.approx(-0.2, abs=0.005)


def test_restart_starts_over(lib):
    s = Synth(lib)
    s.set(0, 1, 2, 2)                                   # 0.1 s, 0.1 s
    lib.fade_restart()
    assert s.run(0.3) == 1.0
    lib.fade_restart()
    assert s.src(0) == 0.0


def test_zero_fade_is_a_switch(lib):
    s = Synth(lib)
    s.set(0, 1, 9, 0)                                   # 0.5 s, no ramp
    s.p[DELAY[0]] = 9
    lib.fade_restart()
    assert s.run(0.49) == 0.0
    assert s.run(0.02) == 1.0


def test_times_table(lib):
    s = Synth(lib)
    for i in (1, 9, 14, 19, 24, 29):
        s.set(0, 1, i, 1)
        lib.fade_restart()
        assert s.run(TIMES[i] - 0.002) == 0.0, i
        assert s.run(0.06) > 0.0, i


def test_midi_values_scale_onto_the_list(lib):
    s = Synth(lib)
    s.set(0, 1, 16383, 0)                               # top of the 14-bit range: 10 s
    lib.fade_restart()
    assert s.run(9.99) == 0.0 and s.run(0.02) == 1.0
    s.set(0, 1, 8192, 0)                                # half: index 15, 1.2 s
    lib.fade_restart()
    assert s.run(1.19) == 0.0 and s.run(0.02) == 1.0


def test_turning_on_with_zero_times_sets_defaults(lib):
    s = Synth(lib)
    s.set(0, 1, 0, 0)
    assert s.p[DELAY[0]] == 9 and s.p[FADE[0]] == 14
    s.set(0, 0, 0, 0)
    s.set(0, 1, 3, 0)                                   # a time set: left alone
    assert s.p[DELAY[0]] == 3 and s.p[FADE[0]] == 0


def test_short_press_is_stock_on_release(lib):
    s = Synth(lib)
    assert s.button(0, True) == 0
    s.advance(200_000)
    assert s.button(0, False) == 1
    assert s.g("set_calls").value == 0


def test_hold_toggles_fade_in(lib):
    s = Synth(lib)
    s.p[DELAY[1]], s.p[FADE[1]] = 5, 10
    s.button(1, True)
    s.advance(490_000)
    assert s.p[ON[1]] == 0
    s.advance(20_000)
    assert s.p[ON[1]] == 1
    assert s.button(1, False) == 0                      # the hold acted: no stock toggle
    s.button(1, True)
    s.advance(520_000)
    assert s.p[ON[1]] == 0
    assert s.button(1, False) == 0


def test_led_inverts_briefly_while_on(lib):
    s = Synth(lib)
    s.kbr[0] = 1
    s.poll()
    assert s.leds[0x14] == 1                            # off: shows KB RESET
    s.set(0, 1, 9, 14)
    seen = []
    for _ in range(140):                                # 1.4 s in 10 ms steps
        s.advance(10_000)
        seen.append(s.leds[0x14])
    assert seen.count(0) in range(18, 23)               # two 0.1 s inversions
    assert seen.count(1) > 110
    s.kbr[0] = 0
    seen = []
    for _ in range(140):
        s.advance(10_000)
        seen.append(s.leds[0x14])
    assert seen.count(1) in range(18, 23)               # KB RESET off: brief flashes on
    s.set(0, 0, 9, 14)
    assert s.leds[0x14] == 0                            # off again: stock state
