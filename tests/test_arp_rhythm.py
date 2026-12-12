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
uint16_t loop_mem[24];
#define LOOP_ADDR ((uintptr_t)loop_mem)
typedef struct rec { struct rec *next; uint16_t note; uint16_t field; } rec_t;
rec_t *note_head;
int octtab[3] = {0, 12, 24};
#define NOTE_HEAD()   ((volatile U16 *)note_head)
#define REC_NEXT(r)   ((volatile U16 *)((rec_t *)(r))->next)
#define REC_NOTE(r)   (((rec_t *)(r))->note)
#define ELIGIBLE(r)   (((rec_t *)(r))->field != 0)
#define OCT_TABLE(i)  octtab[i]
/* ARP ON hold */
uint16_t btn_mem[12];
#define BTN_ADDR ((uintptr_t)btn_mem)
uint32_t now_us;
int new_press, new_release, step_sel = -1, seq_play, seq_rec, ui_ticks;
uint16_t arp_on_now;
int led_log[64], led_n;
#define PRESSED(b)      (new_press ? (new_press = 0, 1) : 0)
#define RELEASED(b)     (new_release ? (new_release = 0, 1) : 0)
#define SETTER(i, v, o) (params[i] = (v), (i) == 10 ? (arp_on_now = (v)) : 0)
#define LED(o, id, on)  (led_n < 64 ? led_log[led_n++] = (id) * 10 + (on) : 0)
#define NOW()           now_us
#define SEQ_PLAY()      seq_play
#define SEQ_REC()       seq_rec
#define UI_TICK(o)      (ui_ticks++)
#define UI_OBJ          ((void *)0)
#define STEP_SEL        step_sel
#define ARP_ON_NOW      arp_on_now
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
        ctypes.memset(ctypes.addressof((ctypes.c_uint16 * 24).in_dll(lib, "loop_mem")), 0, 48)
        self.calls = ctypes.c_int.in_dll(lib, "stock_calls")
        self.obj = (ctypes.c_uint16 * 0x300)()
        self.obj[0x57] = 1
        self.obj[0x49] = 1

    def set(self, steps, hits, rotate=0):
        self.params[14] = 0 if steps is None else 1    # rhythm on/off
        self.params[29] = 0 if steps is None else steps - 2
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


def test_off_keeps_the_pattern(lib):
    a = Arp(lib)
    a.set(8, 3)
    a.params[14] = 0                              # toggled off: stock, settings kept
    assert a.run(8) == "x" * 8
    a.params[14] = 1
    assert a.run(8) == "x..x..x."


def test_steps_index_clamps_at_16(lib):
    a = Arp(lib)
    a.params[14] = 1
    a.params[29] = 16383                          # MIDI max -> index 15 -> clamp 16 steps
    a.params[31] = 0                              # 1 hit
    assert a.run(16) == "x" + "." * 15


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
    a.params[14] = 1
    a.params[29] = 6 * 1024 + 10                  # index 6 -> 8 steps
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
    assert lay == 16 << 16 | 7 and s(lab) == "ARP RHY / RND >>"
    one, page = struct.unpack_from("<2I", out, link[3])
    assert one == 1
    t, c, r = struct.unpack_from("<3I", out, page)
    assert c == 0x60006
    lines = s(t).split("\n")
    assert lines[0] == "\\iARP RHY / RND   " and lines[2:7] == [
        "STEPS:       ___", "HITS:         __", "ROTATE:       __",
        "RND LOOP:    ___", "RND MUTATE:   __"]
    recs = [struct.unpack_from("<5I", out, r + 20 * k) for k in range(6)]
    assert [f[2] for f in recs] == [29, 31, 32, 56, 57, 0xFFFF]
    assert recs[5][:2] == (0x172, 0xB0C4)
    opts = struct.unpack_from("<4I", out, recs[0][1])
    assert s(opts[3]).startswith("_*  2|  3|") and s(opts[3]).endswith("| 16")
    opts = struct.unpack_from("<4I", out, recs[3][1])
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


# LOOP note order -------------------------------------------------------

class Rec(ctypes.Structure):
    pass


Rec._fields_ = [("next", ctypes.POINTER(Rec)), ("note", ctypes.c_uint16), ("field", ctypes.c_uint16)]
LOOP_V = 4                                         # loop_state: magic, pos, seed(2), v[16]


class Loop(Arp):
    def __init__(self, lib, notes, length=4, mutate=0, octs=1, octdir=3):
        super().__init__(lib)
        lib.arp_loop_pick.restype = ctypes.c_void_p
        self.params[56] = 0 if length is None else length - 1
        self.params[57] = mutate
        self.obj[0x4E] = octs - 1
        self.obj[0x59] = octdir
        self.obj[0x58] = 3                        # PATTERN on RND
        self.hold(notes)

    def hold(self, notes, ineligible=()):
        """Held notes in played order, as the note manager's list."""
        self.recs = [Rec(note=n, field=0 if n in ineligible else 1) for n in notes]
        for a, b in zip(self.recs, self.recs[1:]):
            a.next = ctypes.pointer(b)
        head = ctypes.c_void_p.in_dll(self.lib, "note_head")
        head.value = ctypes.addressof(self.recs[0]) if self.recs else None

    @property
    def mem(self):
        return (ctypes.c_uint16 * 24).in_dll(self.lib, "loop_mem")

    def pick(self):
        r = self.lib.arp_loop_pick(ctypes.byref(self.obj))
        if r is None:
            return None
        rec = Rec.from_address(r)
        off = ctypes.c_int16(self.obj[0x4F]).value
        return rec.note + off, self.obj[0x4D]

    def notes(self, n):
        return [self.pick()[0] for _ in range(n)]


def test_loop_off_leaves_the_stock_modes(lib):
    lp = Loop(lib, [60, 64, 67], length=None)
    assert lp.pick() is None


@pytest.mark.parametrize("pattern", [0, 1, 2, 4, 5])
def test_loop_only_on_rnd(lib, pattern):
    lp = Loop(lib, [60, 64, 67], length=8)
    lp.obj[0x58] = pattern                        # UP, DWN, ORDR, SEQ, REC
    assert lp.pick() is None


def test_no_eligible_notes_leaves_the_stock_modes(lib):
    lp = Loop(lib, [60, 64])
    lp.hold([60, 64], ineligible=(60, 64))
    assert lp.pick() is None


def test_locked_loop_repeats(lib):
    lp = Loop(lib, [60, 63, 67, 70], length=5)
    first = lp.notes(5)
    assert lp.notes(15) == first * 3
    assert set(first) <= {60, 63, 67, 70}


def test_values_map_onto_pitch_order(lib):
    lp = Loop(lib, [67, 60, 72, 64], length=4)    # played out of order
    lp.pick()                                     # initialises the loop
    for i, v in enumerate([0, 20000, 40000, 65535]):
        lp.mem[LOOP_V + i] = v
    lp.mem[1] = 0
    assert lp.notes(4) == [60, 64, 67, 72]        # low value, low note


def test_contour_survives_a_chord_change(lib):
    lp = Loop(lib, [60, 64, 67], length=6)
    a = lp.notes(6)
    lp.hold([62, 65, 69])                         # next chord, same shape
    b = lp.notes(6)
    rank = lambda xs, ch: [sorted(ch).index(x) for x in xs]
    assert rank(a, [60, 64, 67]) == rank(b, [62, 65, 69])


def test_ineligible_notes_are_skipped(lib):
    lp = Loop(lib, [60, 64, 67], length=16)
    lp.hold([60, 64, 67], ineligible=(64,))
    assert set(lp.notes(32)) <= {60, 67}


def test_octaves_across_arp_range(lib):
    lp = Loop(lib, [60, 64], length=4, octs=2, octdir=3)
    lp.pick()
    for i, v in enumerate([0, 30000, 40000, 65535]):
        lp.mem[LOOP_V + i] = v
    lp.mem[1] = 0
    got = [lp.pick() for _ in range(4)]
    assert got == [(60, 0), (64, 0), (72, 1), (76, 1)]


def test_octave_offset_sign_follows_the_arp(lib):
    lp = Loop(lib, [60], length=2, octs=2, octdir=0)  # +0x59 < 3: stock negates
    lp.pick()
    lp.mem[LOOP_V], lp.mem[LOOP_V + 1] = 65535, 65535
    lp.mem[1] = 0
    assert lp.pick() == (48, 1)


def test_mutate_zero_locks_and_fifteen_changes(lib):
    locked = Loop(lib, [60, 62, 64, 65, 67, 69, 71, 72], length=8, mutate=0)
    locked.pick()
    before = list(locked.mem[LOOP_V:LOOP_V + 8])
    locked.notes(800)
    assert list(locked.mem[LOOP_V:LOOP_V + 8]) == before
    wild = Loop(lib, [60, 62, 64, 65, 67, 69, 71, 72], length=8, mutate=15)
    wild.pick()
    before = list(wild.mem[LOOP_V:LOOP_V + 8])
    wild.notes(8)
    changed = sum(a != b for a, b in zip(before, wild.mem[LOOP_V:LOOP_V + 8]))
    assert changed >= 6


def test_mutation_rate_follows_m_squared(lib):
    lp = Loop(lib, [60, 62, 64, 65, 67, 69, 71, 72], length=16, mutate=5)
    lp.pick()
    changes, prev = 0, list(lp.mem[LOOP_V:LOOP_V + 16])
    for _ in range(4000):
        lp.pick()
        cur = list(lp.mem[LOOP_V:LOOP_V + 16])
        changes += prev != cur
        prev = cur
    assert 0.08 < changes / 4000 < 0.14              # 25/225 = 0.111


def test_loop_restarts_with_a_new_phrase(lib):
    lp = Loop(lib, [60, 64, 67, 71], length=8)
    first = lp.notes(3)
    lp.obj[0x49] = 0                              # keys released
    lp.lib.arp_rhythm_step(ctypes.byref(lp.obj))
    lp.obj[0x49] = 1
    assert lp.notes(3) == first


# Holding ARP ON ----------------------------------------------------------

class On:
    def __init__(self, lib, arp_on=1, rhythm=0):
        self.lib = lib
        lib.arp_on_press.restype = ctypes.c_uint16
        ctypes.memset(ctypes.addressof((ctypes.c_uint16 * 12).in_dll(lib, "btn_mem")), 0, 24)
        self.params = (ctypes.c_uint16 * 200).in_dll(lib, "params")
        for i in range(200):
            self.params[i] = 0
        for name, v in (("now_us", 0), ("new_press", 0), ("new_release", 0), ("step_sel", -1),
                        ("seq_play", 0), ("seq_rec", 0), ("led_n", 0)):
            self.var(name).value = v
        ctypes.c_uint16.in_dll(lib, "arp_on_now").value = arp_on
        self.params[10] = arp_on
        self.params[14] = rhythm

    def var(self, name):
        t = ctypes.c_uint32 if name == "now_us" else ctypes.c_int
        return t.in_dll(self.lib, name)

    @property
    def arp_on(self):
        return ctypes.c_uint16.in_dll(self.lib, "arp_on_now").value

    def press(self):
        """A press event: returns what the handler gets (1 = act now)."""
        self.var("new_press").value = 1
        return self.lib.arp_on_press(None)

    def release(self):
        self.var("new_release").value = 1
        return self.lib.arp_on_press(None)

    def wait(self, us, step=10000):
        for _ in range(us // step):
            self.var("now_us").value += step
            self.lib.arp_poll(None)

    def leds(self):
        n = self.var("led_n").value
        return list((ctypes.c_int * 64).in_dll(self.lib, "led_log")[:n])


def test_short_press_is_the_stock_toggle_on_release(lib):
    o = On(lib)
    assert o.press() == 0                         # deferred
    o.wait(200000)
    assert o.release() == 1                       # stock toggles now
    assert o.params[14] == 0


def test_hold_toggles_the_rhythm_while_held(lib):
    o = On(lib)
    o.press()
    o.wait(490000)
    assert o.params[14] == 0
    o.wait(20000)
    assert o.params[14] == 1                      # fired at 0.5 s, still held
    assert o.release() == 0                       # no stock toggle after a hold
    assert o.arp_on == 1
    o.press()
    o.wait(600000)
    o.release()
    assert o.params[14] == 0                      # second hold: off again


def test_hold_from_off_starts_the_arp_with_the_rhythm(lib):
    for rhythm in (0, 1):                         # whatever the stored setting
        o = On(lib, arp_on=0, rhythm=rhythm)
        o.press()
        o.wait(600000)
        assert o.release() == 0
        assert o.arp_on == 1 and o.params[14] == 1


def test_step_edit_and_rest_stay_stock(lib):
    for setup in ("step_sel", "seq_play", "seq_rec"):
        o = On(lib)
        o.var(setup).value = 3 if setup == "step_sel" else 1
        assert o.press() == 1                     # on the press, as stock
        o.wait(800000)
        assert o.release() == 0 and o.params[14] == 0


def test_led_blinks_while_playing_with_the_rhythm(lib):
    o = On(lib, arp_on=1, rhythm=1)
    o.wait(1000000)
    log = o.leds()
    assert log and set(log) == {80, 81}           # LED 8, toggling
    assert 3 <= len(log) <= 5                     # every 333 ms over 1 s


def test_led_put_back_when_the_rhythm_goes_off(lib):
    o = On(lib, arp_on=1, rhythm=1)
    o.wait(400000)
    o.params[14] = 0
    o.var("led_n").value = 0
    o.wait(50000)
    assert o.leds() == [81]                       # arp on: LED steady on
    o.wait(1000000)
    assert o.leds() == [81]                       # and left alone


def test_led_untouched_in_step_edit(lib):
    o = On(lib, arp_on=1, rhythm=1)
    o.var("step_sel").value = 0
    o.wait(1000000)
    assert o.leds() == []


def test_ui_tick_still_runs(lib):
    o = On(lib)
    before = o.var("ui_ticks").value
    o.wait(100000)
    assert o.var("ui_ticks").value == before + 10
