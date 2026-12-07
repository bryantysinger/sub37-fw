"""Host tests of the combined KNOB SHIFT latch (patches/knob_latch/knob_latch.c),
compiled with the system C compiler against a stub setter."""

import ctypes
import shutil
import subprocess
from pathlib import Path

import pytest

from sub37fw.measure import freq, modpitch

SRC = Path(__file__).resolve().parents[1] / "patches" / "knob_latch" / "knob_latch.c"
SHIFT = 0x35A5

STOPS = {
    80: [384, 2048, 6240, 11368, 14080, 15450, 16383],
    84: [384, 2016, 6112, 11248, 13952, 15320, 16383],
    87: [freq.value_for(s) for s in range(-7, 8)],
    45: [modpitch.value_for_depth(s) for s in (-24, -19, -12, -7, -5, -4, -3, -2, -1, 0, 1, 2, 3, 4, 5, 7, 12, 19, 24)],
    104: [0, 4096, 8192, 16383],
}
STOPS[70] = STOPS[45]
NEAREST = {80, 84, 104}


def edges(index):
    """Lower edge of each zone after the first, as the patch computes them."""
    st, n = STOPS[index], len(STOPS[index])
    if index in NEAREST:
        return [(st[z - 1] + st[z]) >> 1 for z in range(1, n)]
    return [(z << 14) // n for z in range(1, n)]

HARNESS = r"""
unsigned int curvals[200], ncalls;
#define PARAM_CUR(i) curvals[i]
void fn_3daf8f(unsigned int index, unsigned int value, void *obj)
{
    (void)obj; ncalls++; curvals[index] = value;
}
"""


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if not cc:
        pytest.skip("no C compiler")
    d = tmp_path_factory.mktemp("knob")
    (d / "harness.h").write_text(HARNESS)
    so = d / "knob.so"
    subprocess.run([cc, "-shared", "-fPIC", "-O1", "-include", str(d / "harness.h"), str(SRC),
                    "-o", str(so)], check=True)
    return ctypes.CDLL(str(so))


class Synth:
    def __init__(self, lib):
        self.lib = lib
        self.obj = (ctypes.c_uint * (SHIFT + 1))()
        self.cur = (ctypes.c_uint * 200).in_dll(lib, "curvals")
        for i in range(200):
            self.cur[i] = 0
        ctypes.c_uint.in_dll(lib, "ncalls").value = 0

    def shift(self, on):
        self.obj[SHIFT] = 1 if on else 0

    def knob(self, index, value):
        self.lib.knob_latch(index, value, self.obj)

    @property
    def calls(self):
        return ctypes.c_uint.in_dll(self.lib, "ncalls").value


def test_table_matches_the_documented_stops():
    text = SRC.read_text()
    for idx, stops in STOPS.items():
        assert ", ".join(str(v) for v in stops[:4]) in text.replace("\n        ", " "), idx


@pytest.mark.parametrize("index", sorted(STOPS))
def test_sweep_gives_each_stop_once_in_order(lib, index):
    s = Synth(lib)
    s.shift(True)
    seen = []
    for v in range(0, 16384, 8):
        s.knob(index, v)
        if not seen or seen[-1] != s.cur[index]:
            seen.append(s.cur[index])
    assert seen == STOPS[index]
    assert s.calls == len(STOPS[index]) - (1 if STOPS[index][0] == 0 else 0)


@pytest.mark.parametrize("index", sorted(STOPS))
def test_shift_off_is_stock(lib, index):
    s = Synth(lib)
    for v in (0, 1, 777, 8191, 12345, 16383):
        s.knob(index, v)
        assert s.cur[index] == v


def test_unlisted_parameter_passes_through_with_shift_on(lib):
    s = Synth(lib)
    s.shift(True)
    s.knob(44, 5000)                      # MOD 1 PGM AMT: not latched
    assert s.cur[44] == 5000


@pytest.mark.parametrize("index", sorted(STOPS))
def test_no_chatter_at_zone_edges(lib, index):
    s = Synth(lib)
    s.shift(True)
    edge = edges(index)[0]
    s.knob(index, edge + 400)             # well inside zone 1
    before = (s.cur[index], s.calls)
    for d in (5, -5, 3, -8, 0, 20, -20):
        s.knob(index, edge + d)
    assert (s.cur[index], s.calls) == before


@pytest.mark.parametrize("index", sorted(NEAREST))
def test_nearest_stop_zones_snap_to_the_closest_stop(lib, index):
    s = Synth(lib)
    s.shift(True)
    st = STOPS[index]
    for v in range(0, 16384, 97):
        s.cur[index] = 12345             # not a stop, so no hysteresis
        s.knob(index, v)
        assert s.cur[index] == min(st, key=lambda x: (abs(x - v), x)), v


@pytest.mark.parametrize("index", sorted(STOPS))
def test_every_stop_reachable_from_both_ends(lib, index):
    s = Synth(lib)
    s.shift(True)
    st, e = STOPS[index], [0] + edges(index) + [16384]
    for z in range(len(st)):
        for start in (0, 16383):
            s.knob(index, start)
            s.knob(index, (e[z] + e[z + 1]) // 2)
            assert s.cur[index] == st[z], (z, start)
