"""The TIMING page (patches/info, first called INFO): panel page, row value strings, and the steady
tempo logic built for the host."""

import json
import struct
from pathlib import Path

import pytest

from sub37fw import panelpatch

ROOT = Path(__file__).resolve().parents[1]
STOCK = ROOT / "work" / "extract" / "panel_arm_1.2.0_00000000.bin"


def test_info_page():
    if not STOCK.exists():
        pytest.skip("no extracted panel image")
    img = STOCK.read_bytes()
    spec = json.loads((ROOT / "patches" / "info" / "panel_edits.json").read_text())
    out = panelpatch.apply(img, spec)

    def s(a):
        return out[a:out.index(b"\0", a)].decode("latin1")

    t, c, r = struct.unpack_from("<3I", out, 0xBC90)           # PRESET EDIT 2
    assert c == 0x60007                                       # 6 rows, 7 records
    recs = [struct.unpack_from("<5I", out, r + 20 * k) for k in range(7)]
    assert [f[0] for f in recs] == [0x270] * 5 + [0x16C, 0x269]  # link before the page number
    lay, lab = struct.unpack_from("<2I", out, recs[5][1])
    assert lay & 0xFF == 7 and s(lab) == "TIMING        >>"
    page = struct.unpack_from("<2I", out, recs[5][3])[1]
    t, c, r = struct.unpack_from("<3I", out, page)
    assert c == 0x60006
    assert s(t).split("\n")[:7] == ["\\iTIMING          ", "", "TEMPO:     _____",
                                    "CLOCK:      ____", "ARP DIV:  ______",
                                    "LFO1:    _______", "LFO2:    _______"]
    recs = [struct.unpack_from("<5I", out, r + 20 * k) for k in range(6)]
    assert [f[2] for f in recs] == [0xF0, 0xF1, 0xF2, 0xF3, 0xF4, 0xFFFF]
    vals = [s(struct.unpack_from("<4I", out, f[1])[3]) for f in recs[:3]]
    assert vals[0] == "_f%5.1f" and vals[1] == "_* INT| EXT"
    assert struct.unpack_from("<4I", out, recs[2][1])[3] == 0x98BC   # Moog's division names
    assert vals[2].count("|") == 20 and "1/16T" in vals[2]
    assert [s(struct.unpack_from("<4I", out, f[1])[3]) for f in recs[3:5]] == ["_f%7.3f"] * 2


def test_format_row_checks():
    with pytest.raises(panelpatch.PanelPatchError):
        panelpatch._value_string({"format": "%d %d", "width": 4})
    with pytest.raises(panelpatch.PanelPatchError):
        panelpatch._value_string({"format": "%10d", "width": 10})
    with pytest.raises(panelpatch.PanelPatchError):
        panelpatch._value_string({"format": "%8.1f", "width": 8})
    assert panelpatch._value_string({"format": "%5.1f", "width": 5}) == (5, b"_f%5.1f")
    assert panelpatch._value_string({"stock_options": "0x98bc", "width": 6}) == (6, 0x98BC)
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
    for n in ("pgm_sources", "arp_rhythm", "info", "lfo_fade"):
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
    assert changed >= 4                     # PRESET EDIT 1 and 2, MOD BUS 1 and 2


# --- steady tempo (tempo_tick in patches/info/info.c, built for the host) ---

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
    so = tmp_path_factory.mktemp("info") / "info.so"
    subprocess.run([cc, "-DHOST", "-shared", "-fPIC", "-O1", "-o", str(so),
                    str(ROOT / "patches" / "info" / "info.c")], check=True)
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


def test_float_frames_keep_their_fraction():
    """The stock panel truncates float frames to whole numbers (154.6 showed as
    154.0 on hardware); info's code edit keeps the 32 bits as sent."""
    if not STOCK.exists():
        pytest.skip("no extracted panel image")
    import capstone
    img = STOCK.read_bytes()
    out = panelpatch.apply(img, json.loads((ROOT / "patches" / "info" / "panel_edits.json").read_text()))
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    dis = [f"{i.mnemonic} {i.op_str}".strip() for i in md.disasm(out[0x6144:0x6162], 0x6144)]
    assert "bl #0x904e" in dis and "bl #0x94a8" not in dis
    assert "nop.w" in dis and not any(d.startswith("vcvt") for d in dis)
    bad = json.loads((ROOT / "patches" / "info" / "panel_edits.json").read_text())
    bad["code"][0]["old"] = "00000000"
    with pytest.raises(panelpatch.PanelPatchError):
        panelpatch.apply(img, bad)


# --- whole-BPM ARP RATE (rate_bpm / rate_value / whole_bpm in info.c) ---

@pytest.fixture(scope="module")
def rate_lib(tempo_lib):
    lib = tempo_lib
    lib.rate_bpm.argtypes = [ctypes.c_uint]
    lib.rate_bpm.restype = ctypes.c_float
    lib.rate_value.argtypes = [ctypes.c_float]
    lib.rate_value.restype = ctypes.c_uint
    lib.whole_bpm.argtypes = [ctypes.c_uint, ctypes.POINTER(ctypes.c_uint)]
    lib.whole_bpm.restype = ctypes.c_uint
    lib.tenths.argtypes = [ctypes.c_float]
    lib.tenths.restype = ctypes.c_float
    lib.exact_bpm.argtypes = [ctypes.c_uint]
    lib.exact_bpm.restype = ctypes.c_uint
    return lib


def test_rate_mapping_matches_the_stock_table(rate_lib):
    # the panel's RATE markings: one knot every 2048 steps
    for v, bpm in ((0, 2), (2048, 10), (4096, 30), (6144, 60), (8192, 120),
                   (10240, 150), (12288, 180), (14336, 220)):
        assert abs(rate_lib.rate_bpm(v) - bpm) < 1e-3
    assert 279.9 < rate_lib.rate_bpm(16383) < 280.0


def test_every_whole_bpm_has_a_value(rate_lib):
    for b in range(2, 281):
        v = rate_lib.rate_value(b)
        assert v <= 16383
        got = rate_lib.rate_bpm(v)
        assert abs(got - b) < 0.04, (b, v, got)          # half a step; 280 sits past the last value
        assert f"{got:5.1f}" == f"{b:5.1f}"              # what TEMPO shows
        assert rate_lib.exact_bpm(v) == b                # ... and applied exactly


def test_knob_sweep_snaps_to_each_whole_bpm(rate_lib):
    cur = ctypes.c_uint(0)
    seen = []
    for v in range(0, 16384):
        out = rate_lib.whole_bpm(v, ctypes.byref(cur))
        b = round(rate_lib.rate_bpm(out))
        if not seen or seen[-1] != b:
            seen.append(b)
        assert out == rate_lib.rate_value(b)             # stored value is exact
    assert seen == list(range(2, 281))                   # in order, none skipped


def test_noisy_knob_does_not_flicker(rate_lib):
    rng = random.Random(4)
    for b in (2, 45, 119, 120, 121, 150, 222, 279):
        edge = (rate_lib.rate_value(b) + rate_lib.rate_value(b + 0.999)) // 2
        cur = ctypes.c_uint(0)
        outs = set()
        rate_lib.whole_bpm(edge, ctypes.byref(cur))
        for _ in range(500):                             # +-8 steps of pot noise
            outs.add(rate_lib.whole_bpm(edge + rng.randint(-8, 8), ctypes.byref(cur)))
        assert len(outs) == 1, (b, outs)


def test_only_snapped_values_get_the_exact_period(rate_lib):
    snapped = {rate_lib.rate_value(b) for b in range(2, 281)}
    others = [v for v in range(0, 16384, 7) if v not in snapped]
    assert all(rate_lib.exact_bpm(v) == 0 for v in others)   # stock interpolation
    # exact period: 60e6 / BPM in whole microseconds is within 0.0002% of BPM
    for b in (2, 106, 120, 133, 280):
        p = round(60e6 / b)
        assert abs(60e6 / p - b) / b < 2e-6


def test_tempo_readout_truncates_to_the_set_bpm(rate_lib):
    """The panel's encoder edit truncates the shown TEMPO; a whole BPM read
    back from its exact period (60e6/133 us gives 132.99995) must stay 133."""
    f32 = lambda x: struct.unpack("f", struct.pack("f", x))[0]
    raw = [f32(6e7 / f32(round(6e7 / b))) for b in range(2, 281)]
    assert sum(int(r) != b for r, b in zip(raw, range(2, 281))) > 100   # the bug
    for b, r in zip(range(2, 281), raw):
        assert int(rate_lib.tenths(r)) == b and rate_lib.tenths(r) == b
    for r in (154.6, 99.95, 120.04, 0.0, 999.9):
        assert f"{rate_lib.tenths(r):5.1f}" == f"{r:5.1f}" or abs(rate_lib.tenths(r) - r) <= 0.05


# --- LFO rows: Hz when free, division name when synced ---

def test_div_code_names_exact_divisions(rate_lib):
    lib = rate_lib
    lib.div_code.argtypes = [ctypes.c_uint]
    lib.div_code.restype = ctypes.c_int
    ticks = [384, 288, 192, 144, 96, 72, 64, 48, 36, 32, 24, 18, 16, 12, 9, 8, 6, 4, 3, 2, 1]
    for k, t in enumerate(ticks):
        assert lib.div_code(t) == -(k + 1)
    assert lib.div_code(768) == -22 and lib.div_code(576) == -23     # slow range: 8, 4.
    for t in (5, 0, 1000, 1536):
        assert lib.div_code(t) == 0
    names = "     4|    2.|     2|    1.|     1|  1/2.|    1T|   1/2| 1/4T.|  1/2T|   1/4".split("|")
    assert names[-lib.div_code(24) - 1].strip() == "1/4"


STOCK_NAMES = ["4", "2.", "2", "1.", "1", "1/2.", "1T", "1/2", "1/4T.", "1/2T", "1/4", "1/8.",
               "1/4T", "1/8", "1/16.", "1/8T", "1/16", "1/16T", "1/32", "1/32T", "1/64T"]


def test_routine_names_match_the_stock_list():
    if not STOCK.exists():
        pytest.skip("no extracted panel image")
    img = STOCK.read_bytes()
    stock = img[0x98BC:img.index(b"\0", 0x98BC)].decode()
    assert [n.strip() for n in stock[2:].split("|")] == STOCK_NAMES


def test_lfo_row_routine():
    """Emulates the panel routine at 0x2574 (unicorn). On a 7-wide `_f` row
    (the LFOs): a negative value calls the `_*` drawer fn_6ffa with division
    k = -value - 1 (clamped to 20), the row's own line, x and width, names
    padded to 7, and the drawer's flag byte as fifth argument; a value >= 0
    is printed through fn_7bb6 with a format giving at most 4 significant
    digits and 3 decimals, the double from the stock fn_8850 on the stack.
    On other `_f` rows (TEMPO) a value goes on to the stock path at 0x257C
    with s0 intact. Every path leaves the stack as it found it."""
    if not STOCK.exists():
        pytest.skip("no extracted panel image")
    unicorn = pytest.importorskip("unicorn")
    keystone = pytest.importorskip("keystone")
    from unicorn import arm_const as A
    out = bytearray(panelpatch.apply(STOCK.read_bytes(),
                    json.loads((ROOT / "patches" / "info" / "panel_edits.json").read_text())))
    ks = keystone.Ks(keystone.KS_ARCH_ARM, keystone.KS_MODE_THUMB)
    stub = bytes(ks.asm("vmov s0, r12; bx lr", 0x8AF6)[0])     # float getter: returns r12
    out[0x8AF6:0x8AF6 + len(stub)] = stub

    def run(val, fmt):
        mu = unicorn.Uc(unicorn.UC_ARCH_ARM, unicorn.UC_MODE_THUMB)
        mu.mem_map(0, (len(out) + 0xFFF) & ~0xFFF)
        mu.mem_write(0, bytes(out))
        mu.mem_map(0x20000000, 0x10000)
        mu.reg_write(A.UC_ARM_REG_C1_C0_2, mu.reg_read(A.UC_ARM_REG_C1_C0_2) | (0xF << 20))
        mu.reg_write(A.UC_ARM_REG_FPEXC, 0x40000000)
        sp, item, vstr = 0x20008000, 0x20001000, 0x20001100
        mu.mem_write(vstr, fmt.encode() + b"\0")
        mu.mem_write(item, struct.pack("<BBHI", 5, 72, 7, vstr))
        for r, v in ((A.UC_ARM_REG_SP, sp), (A.UC_ARM_REG_R4, 0xF3), (A.UC_ARM_REG_R10, 0x20002000),
                     (A.UC_ARM_REG_R5, 0x20003000), (A.UC_ARM_REG_R6, item), (A.UC_ARM_REG_R8, 0x55),
                     (A.UC_ARM_REG_R12, struct.unpack("<I", struct.pack("<f", val))[0])):
            mu.reg_write(r, v)
        got = {}

        def cstr(uc, a):
            return bytes(uc.mem_read(a, 200)).split(b"\0")[0].decode()

        def hook(uc, addr, size, ud):
            r = lambda n: uc.reg_read(getattr(A, f"UC_ARM_REG_{n}"))
            if addr == 0x6FFA:
                it = struct.unpack("<BBHI", uc.mem_read(r("R2"), 8))
                got["names"] = (r("R0"), r("R1"), r("R3"), struct.unpack("<I", uc.mem_read(r("SP"), 4))[0],
                                it[:3], cstr(uc, it[3]))
                uc.reg_write(A.UC_ARM_REG_PC, r("LR"))
            elif addr == 0x7BB6:
                d = struct.unpack("<d", uc.mem_read(r("SP"), 8))[0]
                got["printf"] = (r("R0"), r("R1") - r("SP"), cstr(uc, r("R2")), d)
                uc.reg_write(A.UC_ARM_REG_PC, r("LR"))
            elif addr in (0x257C, 0x29C0):
                got["exit"], got["sp"] = addr, r("SP")
                got["s0"] = struct.unpack("<f", struct.pack("<I", r("S0")))[0]
                uc.emu_stop()
        mu.hook_add(unicorn.UC_HOOK_CODE, hook)
        mu.emu_start(0x2574 | 1, 0xFFFFFF, count=2000)
        assert got.get("sp") == sp
        return got

    for v in (0.0, 120.4, 999.9):                                     # TEMPO: stock path
        g = run(v, "_f%5.1f")
        assert g["exit"] == 0x257C and g["s0"] == pytest.approx(v) and len(g) == 3
    for v, f in ((0.333, "%7.3f"), (6.847, "%7.3f"), (9.9996, "%7.3f"), (10.0, "%7.2f"),
                 (12.345, "%7.2f"), (99.99, "%7.2f"), (100.0, "%7.1f"), (123.456, "%7.1f"),
                 (999.999, "%7.1f")):
        g = run(v, "_f%7.3f")
        assert g["exit"] == 0x29C0 and "names" not in g
        assert g["printf"][:3] == (0x20003000, 0x38, f) and g["printf"][3] == pytest.approx(v, rel=1e-6)
        assert len(f % v) <= 7
    for v, k in ((-1.0, 0), (-14.0, 13), (-21.0, 20), (-22.0, 21), (-23.0, 22), (-30.0, 22)):
        g = run(v, "_f%7.3f")
        assert g["exit"] == 0x29C0 and "printf" not in g
        assert g["names"][:5] == (k, 0x20003000, k, 0x55, (5, 72, 7))   # the row's own line, x, width
        names = g["names"][5]
        assert names.startswith("_*") and names[2:].split("|")[k].strip() == (STOCK_NAMES + ["8", "4."])[k]
        assert all(len(n) == 7 for n in names[2:].split("|"))           # fills the 7-wide field
