"""The display probe's panel page: printf-format rows (`_D` value strings)."""

import json
import struct
from pathlib import Path

import pytest

from sub37fw import panelpatch

ROOT = Path(__file__).resolve().parents[1]
STOCK = ROOT / "work" / "extract" / "panel_arm_1.2.0_00000000.bin"


def test_probe_rows():
    if not STOCK.exists():
        pytest.skip("no extracted panel image")
    img = STOCK.read_bytes()
    spec = json.loads((ROOT / "patches" / "probe" / "panel_edits.json").read_text())
    out = panelpatch.apply(img, spec)

    def s(a):
        return out[a:out.index(b"\0", a)].decode("latin1")

    t, c, r = struct.unpack_from("<3I", out, 0xBB58)           # CLOCK OPTIONS
    assert c == 0x60006
    assert s(t).split("\n")[5:7] == ["RAW x10: " + "_" * 7, "BPMx10:  " + "_" * 7]
    recs = [struct.unpack_from("<5I", out, r + 20 * k) for k in range(6)]
    assert [f[2] for f in recs] == [0x433, 0x434, 0x43D, 0xF0, 0xF1, 0xFFFF]
    assert recs[5][0] == 0x172
    for f in recs[3:5]:
        lab_lay, lab, val_lay, val = struct.unpack_from("<4I", out, f[1])
        assert s(val) == "_D%7d" and val_lay >> 16 == 7 and (val_lay >> 8) & 0xFF == 9 * 8
    assert out[0xBC90:0xBC9C] == img[0xBC90:0xBC9C]            # PRESET EDIT 2 untouched


def test_format_row_checks():
    with pytest.raises(panelpatch.PanelPatchError):
        panelpatch._value_string({"format": "%d %d", "width": 4})
    with pytest.raises(panelpatch.PanelPatchError):
        panelpatch._value_string({"format": "%10d", "width": 10})
    assert panelpatch._value_string({"format": "%3d", "width": 3}) == (3, b"_D%3d")
    assert panelpatch._value_string({"options": ["A", "B"]}) == (1, b"_*A|B")


def test_edited_pages_keep_their_trailing_fields():
    """Every page an edit touches still has all its records valid, with the
    stock display-only fields (type 0x269) kept after the rows. Copying only
    the rows hung the panel: the menu code reads `records` entries, and the
    last one fell on whatever was appended next (PRESET EDIT 1, 2026-12-09)."""
    if not STOCK.exists():
        pytest.skip("no extracted panel image")
    img = STOCK.read_bytes()
    out = img
    for n in ("pgm_sources", "arp_rhythm", "probe"):
        out = panelpatch.apply(out, json.loads(
            (ROOT / "patches" / n / "panel_edits.json").read_text()))
    out += b"\x5a" * 64                     # anything appended later must not matter
    changed = 0
    for d in range(0xBB34, 0xBD50, 4):
        t0, c0, r0 = struct.unpack_from("<3I", img, d)
        t1, c1, r1 = struct.unpack_from("<3I", out, d)
        if not (0x9000 < t0 < len(img) and img[t0:t0 + 1] in (b"\\", b"\n")) or (c0, r0) == (c1, r1):
            continue
        changed += 1
        rows0, recs0, rows1, recs1 = c0 >> 16, c0 & 0xFFFF, c1 >> 16, c1 & 0xFFFF
        assert recs1 - rows1 == recs0 - rows0, hex(d)
        types = [struct.unpack_from("<I", out, r1 + 20 * k)[0] for k in range(recs1)]
        assert set(types) <= {0x16C, 0x172, 0x270, 0x269}, (hex(d), types)
        assert img[r0 + 20 * rows0:r0 + 20 * recs0] == out[r1 + 20 * rows1:r1 + 20 * recs1], hex(d)
    assert changed >= 4                     # PRESET EDIT 1, MOD BUS 1/2, CLOCK OPTIONS


# --- steady tempo (tempo_tick in patches/probe/probe.c, built for the host) ---

import ctypes
import random
import shutil
import subprocess

NR = 256


class Tempo(ctypes.Structure):
    _fields_ = [("magic", ctypes.c_ulong), ("last", ctypes.c_ulong), ("n", ctypes.c_uint),
                ("head", ctypes.c_uint), ("count", ctypes.c_uint), ("odd", ctypes.c_uint),
                ("shown", ctypes.c_ulong), ("est", ctypes.c_float), ("ring", ctypes.c_ulong * NR)]


@pytest.fixture(scope="module")
def tempo_lib(tmp_path_factory):
    cc = shutil.which("cc") or shutil.which("gcc")
    if not cc:
        pytest.skip("no C compiler")
    so = tmp_path_factory.mktemp("probe") / "probe.so"
    subprocess.run([cc, "-DHOST", "-shared", "-fPIC", "-O1", "-o", str(so),
                    str(ROOT / "patches" / "probe" / "probe.c")], check=True)
    lib = ctypes.CDLL(str(so))
    lib.tempo_tick.argtypes = [ctypes.POINTER(Tempo), ctypes.c_ulong]
    lib.tempo_steady.argtypes = [ctypes.POINTER(Tempo), ctypes.c_ulong]
    lib.tempo_steady.restype = ctypes.c_ulong
    return lib


def run_clock(lib, s, bpm, seconds, t0, jitter_us, rng):
    """Feed ticks for `seconds`; return the last time and (time, shown) after each tick."""
    tick = 60e6 / bpm / 24
    out, k, t = [], 0, t0
    while (k + 1) * tick <= seconds * 1e6:
        t = t0 + (k + 1) * tick
        lib.tempo_tick(ctypes.byref(s), int(round(t + rng.uniform(-jitter_us, jitter_us))))
        out.append((t - t0, s.shown))
        k += 1
    return t, out


def settled(out, after_s):
    return {v for dt, v in out if dt >= after_s * 1e6}


def test_steady_tempo_holds_under_jitter(tempo_lib):
    # +-400 us per tick timestamp is about what the stock estimate showed (+-1% at 60 BPM)
    rng = random.Random(1)
    for bpm in (2.0, 30.0, 60.0, 123.4, 180.0, 280.0):
        s = Tempo()
        beat = 60 / bpm
        _, out = run_clock(tempo_lib, s, bpm, max(60, 6 * beat), 1_000_000, 400, rng)
        settle = max(8, 2 * beat + 5)
        assert settled(out, settle) == {round(bpm * 10)}, bpm


def test_steady_tempo_follows_a_change(tempo_lib):
    rng = random.Random(3)
    s = Tempo()
    t, _ = run_clock(tempo_lib, s, 60.0, 20, 1_000_000, 400, rng)
    t, out = run_clock(tempo_lib, s, 120.0, 20, t, 400, rng)
    assert settled(out, 1.5) == {1200}                 # least-squares fit + change reset
    assert all(abs(v - 1200) <= 5 for dt, v in out if dt >= 0.5e6)


def test_steady_tempo_resets_after_a_gap(tempo_lib):
    rng = random.Random(2)
    s = Tempo()
    t, _ = run_clock(tempo_lib, s, 60.0, 10, 1_000_000, 0, rng)
    assert tempo_lib.tempo_steady(ctypes.byref(s), int(t) + 1000) == 600
    assert tempo_lib.tempo_steady(ctypes.byref(s), int(t) + 4_000_000) == 0   # clock stopped
    t2, out = run_clock(tempo_lib, s, 90.0, 6, t + 10_000_000, 0, rng)
    assert out[0][1] == 0                              # old beats not mixed in
    assert settled(out, 1.5) == {900}
