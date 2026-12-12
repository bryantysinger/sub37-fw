"""arp_rhythm's LOOP order: run the built hook and pick in the C28x text
interpreter (needs TI's tools), with a held-note list laid out as the note
manager's."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
from c28x_textemu import Emu

CGT = os.environ.get("TI_CGT_C2000")
pytestmark = pytest.mark.skipif(not CGT, reason="needs TI_CGT_C2000")

ARP = 0xA300
HEAD = 0xB0C0 + 0x52C
EPILOGUE, ELIGIBLE = 0x3DF2C0, 0x3E53BA
PARAMS = 0x11440


@pytest.fixture(scope="module")
def listing(tmp_path_factory):
    d = ROOT / "patches" / "arp_rhythm"
    subprocess.run([sys.executable, "build.py"], cwd=d, check=True, capture_output=True)
    dis = subprocess.run([f"{CGT}/bin/dis2000", str(d / "arp_rhythm.out")], check=True,
                         capture_output=True, text=True).stdout
    path = tmp_path_factory.mktemp("arp") / "arp.dis"
    path.write_text(dis)
    syms = {}
    for ln in dis.splitlines():
        parts = ln.split()
        if len(parts) == 2 and parts[1].endswith(":") and not parts[1].startswith("$"):
            syms[parts[1][:-1]] = int(parts[0], 16)
    return path, syms


class Target:
    def __init__(self, listing, notes, loop, mutate=0, octs=1, mode=3):
        path, self.syms = listing
        self.e = e = Emu(path)
        for idx, slot in ((56, 0x9200), (57, 0x9201)):
            e.wr32(PARAMS + 10 * idx + 4, slot)
        e.mem[0x9200] = 0 if loop is None else loop - 1
        e.mem[0x9201] = mutate
        e.mem[ARP + 0x58] = mode
        e.mem[ARP + 0x4E] = octs - 1
        e.mem[ARP + 0x59] = 3
        for i, v in enumerate((0, 12, 24)):
            e.mem[0x123E3 + i] = v
        prev = None                               # records at 0x9000 + 16 k, played order
        for k, (note, ok) in enumerate(reversed(notes)):
            r = 0x9000 + 16 * k
            e.wr32(r, prev or 0)
            e.mem[r + 4], e.mem[r + 9] = note, ok
            prev = r
        e.wr32(HEAD, prev or 0)
        e.stub(ELIGIBLE, lambda e: e.set("AL", 1 if e.get("AL") else 0))
        self.left = []
        e.stub(EPILOGUE, lambda e: self.left.append(e.r["XAR4"]))   # then returns

    def hook(self):
        """As fn_3df0fb reaches 0x3DF13C (XAR2 = arp). The interpreter keeps
        return addresses on the stack, so fn_3df0fb's own return (to its
        caller) sits under the hook's: the epilogue returns through it when
        the hook takes the note; otherwise the hook returns into fn_3df0fb
        and that frame stays."""
        e = self.e
        e.r["XAR2"] = ARP
        sp = e.r["SP"]
        e.r["SP"] += 2
        e.wr32(sp, 0xDEAD00)                      # fn_3df0fb's return
        self.left.clear()
        e.call(self.syms["arp_loop_hook"])
        if self.left:
            assert e.r["SP"] == sp                # out of fn_3df0fb, balanced
            r = self.left[0]
            return e.rd(r + 4) + e.mem.get(ARP + 0x4F, 0), e.rd(ARP + 0x4D)
        assert e.r["SP"] == sp + 2                # back inside fn_3df0fb
        e.r["SP"] = sp
        return None


def test_off_redoes_the_mode_dispatch(listing):
    t = Target(listing, [(60, 1), (64, 1)], loop=None, mode=3)
    assert t.hook() is None
    assert t.e.get("AL") == 3 and t.e.cmp[0] == 0   # CMPB AL,#3 -> EQ for the stock code


def test_off_with_another_mode_compares_unequal(listing):
    t = Target(listing, [(60, 1)], loop=None, mode=1)
    assert t.hook() is None and t.e.cmp[0] != 0


@pytest.mark.parametrize("mode", [0, 1, 2])
def test_loop_set_but_pattern_not_rnd_is_stock(listing, mode):
    t = Target(listing, [(60, 1), (64, 1)], loop=8, mode=mode)
    assert t.hook() is None and t.e.get("AL") == mode


def test_loop_leaves_through_the_epilogue_and_repeats(listing):
    t = Target(listing, [(67, 1), (60, 1), (64, 1)], loop=4)
    got = [t.hook() for _ in range(12)]
    assert all(g is not None for g in got)
    assert got[:4] == got[4:8] == got[8:]
    assert {n for n, _ in got} <= {60, 64, 67}


def test_loop_skips_ineligible_notes(listing):
    t = Target(listing, [(60, 1), (64, 0), (67, 1)], loop=16)
    assert {t.hook()[0] for _ in range(32)} <= {60, 67}


def test_loop_with_nothing_eligible_is_stock(listing):
    t = Target(listing, [(60, 0)], loop=8, mode=3)
    assert t.hook() is None and t.e.get("AL") == 3


def test_loop_octaves(listing):
    t = Target(listing, [(60, 1), (64, 1)], loop=16, octs=3)
    got = [t.hook() for _ in range(16)]
    for n, o in got:
        assert o in (0, 1, 2) and n - 12 * o in (60, 64)


# Holding ARP ON, on the built code -----------------------------------------

PRESSED, RELEASED, SETTER, LED, NOW = 0x3ED721, 0x3ED71E, 0x3DAF8F, 0x3DAD10, 0x3EAA37
SEQ_PLAY, SEQ_REC, UI_TICK = 0x3DEE03, 0x3DEDFC, 0x3DC895


class Button:
    def __init__(self, listing, arp_on=1, rhythm=0, step_sel=-1):
        path, self.syms = listing
        self.e = e = Emu(path)
        e.wr32(PARAMS + 10 * 14 + 4, 0x9210)      # parameter 14 -> 0x9210
        e.mem[0x9210] = rhythm
        e.mem[0xCA62] = arp_on
        e.mem[0xD080 + 0x35BF] = step_sel & 0xFFFF
        self.now = 0
        self.ev = None                            # "press" / "release"
        self.sets, self.leds, self.ticks = [], [], 0
        e.stub(NOW, lambda e: e.set("ACC", self.now))
        e.stub(PRESSED, lambda e: e.set("AL", 1 if self.ev == "press" else 0))
        e.stub(RELEASED, lambda e: e.set("AL", 1 if self.ev == "release" else 0))
        e.stub(SEQ_PLAY, lambda e: e.set("AL", 0))
        e.stub(SEQ_REC, lambda e: e.set("AL", 0))

        def setter(e):
            i, v = e.get("AL"), e.get("AH")
            self.sets.append((i, v))
            if i == 14:
                e.mem[0x9210] = v
            if i == 10:
                e.mem[0xCA62] = v
        e.stub(SETTER, setter)
        e.stub(LED, lambda e: self.leds.append((e.get("AL"), e.get("AH"))))

        def tick(e):
            self.ticks += 1
        e.stub(UI_TICK, tick)

    def event(self, ev):
        self.ev = ev
        self.e.r["XAR4"] = 0x2DEE
        self.e.call(self.syms["arp_on_press"])
        self.ev = None
        return self.e.get("AL")

    def wait(self, us, step=10000):
        for _ in range(us // step):
            self.now += step
            self.e.r["XAR4"] = 0xD080
            self.e.call(self.syms["arp_poll"])


def test_target_short_press_is_stock_on_release(listing):
    b = Button(listing)
    assert b.event("press") == 0
    b.wait(200000)
    assert b.event("release") == 1 and b.sets == []


def test_target_hold_toggles_the_rhythm(listing):
    b = Button(listing)
    b.event("press")
    b.wait(520000)
    assert b.sets == [(14, 1)]
    assert b.event("release") == 0


def test_target_hold_from_off_starts_the_arp(listing):
    b = Button(listing, arp_on=0, rhythm=1)
    b.event("press")
    b.wait(520000)
    assert b.sets == [(14, 1), (10, 1)]


def test_target_step_edit_is_stock(listing):
    b = Button(listing, step_sel=4)
    assert b.event("press") == 1
    b.wait(800000)
    assert b.sets == []


def test_target_led_blinks_and_is_put_back(listing):
    b = Button(listing, arp_on=1, rhythm=1)
    b.wait(1000000)
    assert {i for i, _ in b.leds} == {8} and {v for _, v in b.leds} == {0, 1}
    b.leds.clear()
    b.e.mem[0x9210] = 0                           # rhythm off
    b.wait(20000)
    assert b.leds == [(8, 1)]                     # steady on again
    assert b.ticks == 102                         # the UI tick ran every pass
