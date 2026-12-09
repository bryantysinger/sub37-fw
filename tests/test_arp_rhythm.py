"""Host tests of the arp rhythm patch (patches/arp_rhythm/arp_rhythm.c) and
its panel page (sub37fw.panelpatch menu_pages)."""

import ctypes
import json
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from sub37fw import panelpatch

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "patches" / "arp_rhythm" / "arp_rhythm.c"

HARNESS = r"""
#include <stdint.h>
#define U16 uint16_t
#define U32 uint32_t
uint16_t state_mem[8];
uint16_t params[200];
int stock_calls;
#define PARAM_VALUE(i) params[i]
#define STATE_ADDR ((uintptr_t)state_mem)
#define STOCK_STEP(arp) (stock_calls++)
"""


def bjorklund(k, n):
    a, b = [[1]] * k, [[0]] * (n - k)
    while len(b) > 1:
        m = min(len(a), len(b))
        a, b = [a[i] + b[i] for i in range(m)], (a[m:] if len(a) > m else b[m:])
    return [x for g in a + b for x in g]


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if not cc:
        pytest.skip("no C compiler")
    d = tmp_path_factory.mktemp("arp")
    (d / "h.h").write_text(HARNESS)
    so = d / "arp.so"
    subprocess.run([cc, "-shared", "-fPIC", "-O1", "-include", str(d / "h.h"), str(SRC), "-o", str(so)],
                   check=True)
    lib = ctypes.CDLL(str(so))
    lib.euclid_mask.restype = ctypes.c_uint16
    lib.euclid_mask.argtypes = [ctypes.c_uint16, ctypes.c_uint16]
    return lib


def test_euclid_mask_matches_bjorklund_everywhere(lib):
    for n in range(2, 17):
        for k in range(1, n + 1):
            m = lib.euclid_mask(k, n)
            assert [(m >> i) & 1 for i in range(n)] == bjorklund(k, n), (k, n)
            assert m >> n == 0


@pytest.mark.parametrize("k,n,pattern", [
    (3, 8, "x..x..x."), (5, 8, "x.xx.xx."), (4, 16, "x...x...x...x..."),
    (5, 16, "x..x..x..x..x..."), (7, 12, "x.xx.x.xx.x."), (3, 7, "x.x.x.."),
])
def test_known_rhythms(lib, k, n, pattern):
    m = lib.euclid_mask(k, n)
    assert "".join("x" if (m >> i) & 1 else "." for i in range(n)) == pattern


class Arp:
    def __init__(self, lib):
        self.lib = lib
        self.params = (ctypes.c_uint16 * 200).in_dll(lib, "params")
        for i in range(200):
            self.params[i] = 0
        ctypes.memset(ctypes.addressof((ctypes.c_uint16 * 8).in_dll(lib, "state_mem")), 0, 16)
        self.calls = ctypes.c_int.in_dll(lib, "stock_calls")
        self.obj = (ctypes.c_uint16 * 0x300)()
        self.obj[0x57] = 1
        self.obj[0x49] = 1

    def set(self, steps, hits, rotate=0):
        self.params[29] = 0 if steps is None else steps - 1
        self.params[31] = hits - 1
        self.params[32] = rotate

    def run(self, n):
        out = ""
        for _ in range(n):
            before = self.calls.value
            self.lib.arp_rhythm_step(ctypes.byref(self.obj))
            out += "x" if self.calls.value > before else "."
        return out


def test_off_is_the_stock_arp(lib):
    a = Arp(lib)
    a.set(None, 3)
    assert a.run(20) == "x" * 20


def test_tresillo_repeats(lib):
    a = Arp(lib)
    a.set(8, 3)
    assert a.run(24) == "x..x..x." * 3


@pytest.mark.parametrize("r", range(8))
def test_rotation(lib, r):
    a = Arp(lib)
    a.set(8, 5, r)
    base = bjorklund(5, 8)
    want = "".join("x" if v else "." for v in base[r:] + base[:r])
    assert a.run(8) == want


def test_hits_clamped_and_rotation_wraps(lib):
    a = Arp(lib)
    a.set(4, 16, 13)                              # 16 hits on 4 steps: every step
    assert a.run(8) == "x" * 8


def test_restarts_when_the_arp_stops(lib):
    a = Arp(lib)
    a.set(8, 3)
    assert a.run(5) == "x..x."
    a.obj[0x49] = 0                               # keys released
    a.run(1)                                      # stock does nothing; position reset
    a.obj[0x49] = 1
    assert a.run(8) == "x..x..x."


def test_midi_values_scale_to_the_same_indices(lib):
    a = Arp(lib)
    a.params[29] = 7 * 1024 + 10                  # index 7 -> 8 steps
    a.params[31] = 2 * 1024 + 10                  # index 2 -> 3 hits
    assert a.run(8) == "x..x..x."


def test_panel_page_on_the_real_image():
    stock = ROOT / "work" / "extract" / "panel_arm_1.2.0_00000000.bin"
    if not stock.exists():
        pytest.skip("no extracted panel image")
    img = stock.read_bytes()
    spec = json.loads((ROOT / "patches" / "arp_rhythm" / "panel_edits.json").read_text())
    out = panelpatch.apply(img, spec)
    assert out[:len(img)] != img and len(out) - len(img) < 1024

    def s(a):
        return out[a:out.index(b"\0", a)].decode("latin1")

    t, c, r = struct.unpack_from("<3I", out, 0xBC84)          # PRESET EDIT 1
    assert c == 0x60007
    link = struct.unpack_from("<5I", out, r + 20 * 5)
    assert link[0] == 0x16C and link[2] == 0xFFFF
    lay, lab = struct.unpack_from("<2I", out, link[1])
    assert lay == 16 << 16 | 7 and s(lab) == "ARP RHYTHM    >>"
    one, page = struct.unpack_from("<2I", out, link[3])
    assert one == 1
    t, c, r = struct.unpack_from("<3I", out, page)
    assert c == 0x40004
    lines = s(t).split("\n")
    assert lines[0] == "\\iARP RHYTHM      " and lines[2:5] == [
        "STEPS:       ___", "HITS:         __", "ROTATE:       __"]
    recs = [struct.unpack_from("<5I", out, r + 20 * k) for k in range(4)]
    assert [f[2] for f in recs] == [29, 31, 32, 0xFFFF]
    assert recs[3][:2] == (0x172, 0xB0C4)
    opts = struct.unpack_from("<4I", out, recs[0][1])
    assert s(opts[3]).startswith("_*OFF|  2|") and s(opts[3]).endswith("| 16")
    for k in range(5):                                        # stock parent records kept
        assert struct.unpack_from("<5I", out, r and struct.unpack_from("<3I", out, 0xBC84)[2] + 20 * k) \
            == struct.unpack_from("<5I", img, 0xE360 + 20 * k)


def test_panel_page_refuses_a_used_line():
    stock = ROOT / "work" / "extract" / "panel_arm_1.2.0_00000000.bin"
    if not stock.exists():
        pytest.skip("no extracted panel image")
    spec = json.loads((ROOT / "patches" / "arp_rhythm" / "panel_edits.json").read_text())
    spec["menu_pages"][0]["link"]["line"] = 6
    with pytest.raises(panelpatch.PanelPatchError):
        panelpatch.apply(stock.read_bytes(), spec)
