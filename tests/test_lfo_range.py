"""Host tests of the LFO slow-range patch (patches/lfo_range/lfo_range.c),
compiled with the system C compiler against stubs for the button library,
the event queue, the parameter setter, the LED bitmap and the clock."""

import ctypes
import shutil
import subprocess
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "patches" / "lfo_range" / "lfo_range.c"

HARNESS = r"""
#include <stdint.h>
#define HOST 1
#define U16 uint16_t
#define U32 uint32_t
unsigned char state_mem[64];
uint16_t range_mem[2];
#define STATE_ADDR ((uintptr_t)state_mem)
#define RANGE_ADDR ((uintptr_t)range_mem)
#define UI_OBJ ((void *)0x1234)
uint32_t now_us;
int pressed_flag, released_flag, queue_calls;
int set_calls; unsigned set_index, set_value;
int led_calls; unsigned led_id, led_on;
#define PRESSED(b)      (pressed_flag ? (pressed_flag = 0, 1) : 0)
#define RELEASED(b)     (released_flag ? (released_flag = 0, 1) : 0)
#define QUEUE(o)        (queue_calls++)
#define SETTER(i, v, o) (set_calls++, set_index = (i), set_value = (v), range_mem[(i) == 0x18 ? 0 : 1] = (v))
#define LED(o, id, on)  (led_calls++, led_id = (id), led_on = (on))
#define NOW()           (now_us)
"""


@pytest.fixture()
def lib(tmp_path):
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if not cc:
        pytest.skip("no C compiler")
    (tmp_path / "harness.h").write_text(HARNESS)
    so = tmp_path / "range.so"
    subprocess.run([cc, "-shared", "-fPIC", "-O1", "-include", str(tmp_path / "harness.h"), str(SRC),
                    "-o", str(so)], check=True)
    lib = ctypes.CDLL(str(so))
    for f in ("range_press1", "range_press2"):
        getattr(lib, f).argtypes = [ctypes.c_void_p]
        getattr(lib, f).restype = ctypes.c_uint16
    lib.range_poll.argtypes = [ctypes.c_void_p]
    return lib


def g(lib, name, ctype=ctypes.c_int):
    return ctype.in_dll(lib, name)


class Synth:
    def __init__(self, lib):
        self.lib = lib
        self.now = g(lib, "now_us", ctypes.c_uint32)
        self.range = (ctypes.c_uint16 * 2).in_dll(lib, "range_mem")
        self.range[0] = self.range[1] = 1                       # normal
        self.now.value = 1_000_000
        self.lib.range_poll(None)

    def advance(self, us, step=10_000):
        """Run the UI task every `step` us for `us` us."""
        for _ in range(us // step):
            self.now.value += step
            self.lib.range_poll(None)

    def button(self, bus, down):
        g(self.lib, "pressed_flag" if down else "released_flag").value = 1
        f = self.lib.range_press1 if bus == 0 else self.lib.range_press2
        return f(None)


def test_short_press_toggles_on_release_only(lib):
    s = Synth(lib)
    assert s.button(0, True) == 0                                 # nothing on press
    s.advance(200_000)
    assert s.button(0, False) == 1                                # stock toggle on release
    assert g(lib, "set_calls").value == 0


def test_hold_turns_slow_on_while_held_then_off(lib):
    s = Synth(lib)
    s.button(1, True)
    s.advance(490_000)
    assert g(lib, "set_calls").value == 0
    s.advance(20_000)                                             # past 0.5 s, still held
    assert g(lib, "set_calls").value == 1
    assert (g(lib, "set_index").value, g(lib, "set_value").value) == (0x31, 0)
    s.advance(500_000)                                            # held longer: fires once
    assert g(lib, "set_calls").value == 1
    assert s.button(1, False) == 0                                # no stock toggle after a hold
    s.button(1, True)
    s.advance(600_000)
    assert (g(lib, "set_index").value, g(lib, "set_value").value) == (0x31, 1)   # slow off: normal
    assert s.button(1, False) == 0


def test_led_blinks_only_while_slow(lib):
    s = Synth(lib)
    s.advance(2_000_000)
    assert g(lib, "led_calls").value == 0                         # normal: stock LED untouched
    s.range[0] = 0                                                # MOD 1 slow (e.g. by CC 76)
    calls, ons = [], []
    for _ in range(12):
        before = g(lib, "led_calls").value
        s.advance(170_000)
        if g(lib, "led_calls").value > before:
            calls.append(g(lib, "led_id").value)
            ons.append(g(lib, "led_on").value)
    assert set(calls) == {0x12} and 5 <= len(calls) <= 7            # about every 333 ms
    assert ons[:4] in ([1, 0, 1, 0], [0, 1, 0, 1])
    s.range[0] = 2
    before = g(lib, "led_calls").value
    s.advance(1_000_000)
    assert g(lib, "led_calls").value == before                    # HI again: left to stock


def test_buses_are_independent(lib):
    s = Synth(lib)
    s.button(0, True)
    s.advance(100_000)
    s.button(1, True)
    s.advance(450_000)                                            # bus 0 at 0.55 s, bus 1 at 0.45 s
    assert (g(lib, "set_calls").value, g(lib, "set_index").value) == (1, 0x18)
    assert s.button(1, False) == 1                                # bus 1 was a short press
    assert s.button(0, False) == 0


def test_short_press_from_slow_goes_to_normal(lib):
    s = Synth(lib)
    s.range[0] = 0                                                # slow
    s.button(0, True)
    s.advance(200_000)
    assert s.button(0, False) == 0                                # not the stock toggle (to HI)
    assert (g(lib, "set_calls").value, g(lib, "set_index").value, g(lib, "set_value").value) == (1, 0x18, 1)
    s.button(0, True)
    s.advance(200_000)
    assert s.button(0, False) == 1                                # from normal: stock toggle as before


def test_arp_led_spec():
    """arp_led: the beat's LED-on call and the on-time store are hooked; the
    code itself runs in tests/test_arp_led.py."""
    import json
    spec = json.loads((SRC.parents[1] / "arp_led" / "arp_led.json").read_text())
    hooks = {h["addr"]: (h["old"], h["new"]) for h in spec["hooks"]}
    assert hooks["0x3dfdec"][0] == "767d f776"              # LCR fn_3df776 (LED on)
    assert hooks["0x3dfdf2"][0] == "d01c ff40 1e92"         # +0x1C = period >> 1
    assert hooks["0x3dfdf2"][1].endswith("7700")            # LCR + NOP fills 3 words
    words = spec["blocks"][0]["words"].split()
    assert len(words) <= 23                                 # the run at 0x3EBF4E
