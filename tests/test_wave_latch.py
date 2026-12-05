"""Host tests of the WAVE latch logic: compiles patches/wave_latch/wave_latch.c
with the system C compiler against a stub setter. Skipped without a compiler."""

import ctypes
import shutil
import subprocess
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "patches" / "wave_latch" / "wave_latch.c"
STOPS1 = [384, 6240, 11368, 14080, 15450, 16383]
STOPS2 = [384, 6112, 11248, 13952, 15320, 16383]
SHIFT = 0x35A5

HARNESS = r"""
unsigned int cur1, cur2, ncalls, last_index, last_value;
void fn_3daf8f(unsigned int index, unsigned int value, void *obj)
{
    (void)obj;
    ncalls++; last_index = index; last_value = value;
    if (index == 80u) cur1 = value; else cur2 = value;   /* the setter stores it */
}
"""


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if not cc:
        pytest.skip("no C compiler")
    d = tmp_path_factory.mktemp("latch")
    (d / "harness.c").write_text(HARNESS)
    so = d / "latch.so"
    subprocess.run([cc, "-shared", "-fPIC", "-O1", "-DCUR_OSC1_WAVE=cur1", "-DCUR_OSC2_WAVE=cur2",
                    "-include", str(d / "harness.c"), str(SRC), "-o", str(so)], check=True)
    return ctypes.CDLL(str(so))


class Synth:
    def __init__(self, lib, cur=0):
        self.lib = lib
        self.obj = (ctypes.c_uint * (SHIFT + 1))()
        for n in ("cur1", "cur2", "ncalls"):
            ctypes.c_uint.in_dll(lib, n).value = cur if n != "ncalls" else 0

    def shift(self, on):
        self.obj[SHIFT] = 1 if on else 0

    def knob(self, index, value):
        self.lib.wave_latch(index, value, self.obj)

    def cur(self, osc):
        return ctypes.c_uint.in_dll(self.lib, f"cur{osc}").value

    @property
    def calls(self):
        return ctypes.c_uint.in_dll(self.lib, "ncalls").value


def test_shift_off_is_stock(lib):
    s = Synth(lib)
    for v in (0, 1, 5000, 12345, 16383):
        s.knob(80, v)
        assert s.cur(1) == v
    assert s.calls == 5


@pytest.mark.parametrize("osc,index,stops", [(1, 80, STOPS1), (2, 84, STOPS2)])
def test_zone_centres_snap(lib, osc, index, stops):
    s = Synth(lib)
    s.shift(True)
    for z, stop in enumerate(stops):
        s.knob(index, int((z + 0.5) * 16384 / 6))
        assert s.cur(osc) == stop


def test_full_sweep_six_steps_and_hysteresis(lib):
    s = Synth(lib)
    s.shift(True)
    seen = []
    for v in range(0, 16384, 16):
        s.knob(80, v)
        if not seen or seen[-1] != s.cur(1):
            seen.append(s.cur(1))
    assert seen == STOPS1                      # one event per step, in order
    assert s.calls == 6
    # back down: the switch points sit lower than on the way up
    up_edge = 16384 // 6                       # tri -> saw
    s.knob(80, up_edge + 100)                  # inside hysteresis above the edge
    assert s.cur(1) == STOPS1[1]
    s.knob(80, up_edge - 100)                  # still saw: within 256 of the edge
    assert s.cur(1) == STOPS1[1]
    s.knob(80, up_edge - 300)
    assert s.cur(1) == STOPS1[0]


def test_jitter_at_boundary_does_not_chatter(lib):
    s = Synth(lib)
    s.shift(True)
    edge = 2 * 16384 // 6
    s.knob(80, edge + 300)                     # clearly square
    n = s.calls
    for v in (edge + 5, edge - 5, edge + 3, edge - 8, edge):
        s.knob(80, v)
    assert s.cur(1) == STOPS1[2] and s.calls == n


def test_from_non_stop_value_snaps_directly(lib):
    s = Synth(lib, cur=9000)                   # e.g. set over MIDI
    s.shift(True)
    s.knob(80, 2 * 16384 // 6 + 10)            # just past an edge, no hysteresis applies
    assert s.cur(1) == STOPS1[2]


def test_turning_shift_off_restores_continuous(lib):
    s = Synth(lib)
    s.shift(True)
    s.knob(80, 9000)
    assert s.cur(1) == STOPS1[3]             # 9000 is in zone 3 (8192-10922)
    s.shift(False)
    s.knob(80, 9001)
    assert s.cur(1) == 9001
