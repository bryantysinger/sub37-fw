"""lfo_fade on the built code (needs TI's tools): the note-on restart stub
with the stock KB RESET condition, the tick's gain, and the KB RESET hold,
run in the C28x text interpreter."""

import os
import re
import struct
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
from c28x_textemu import Emu

CGT = os.environ.get("TI_CGT_C2000")
pytestmark = pytest.mark.skipif(not CGT, reason="needs TI_CGT_C2000")

ENGINE, PARAMS = 0xC4C0, 0x11440
VARIANCE = 0x3D9D0B
PRESSED, RELEASED, SETTER, LED, NOW, ORIG = 0x3ED721, 0x3ED71E, 0x3DAF8F, 0x3DAD10, 0x3EAA37, 0x3EC6D7
LFO1, LFO2 = 0xCD16, 0xCD84
SLOTS = {73: 0x9300, 74: 0x9301, 59: 0x9302, 78: 0x9303, 75: 0x9304, 123: 0x9305}


def f2u(x):
    return struct.unpack("<I", struct.pack("<f", x))[0]


def u2f(u):
    return struct.unpack("<f", struct.pack("<I", u))[0]


@pytest.fixture(scope="module")
def listing(tmp_path_factory):
    d = ROOT / "patches" / "lfo_fade"
    subprocess.run([sys.executable, "build.py"], cwd=d, check=True, capture_output=True)
    dis = subprocess.run([f"{CGT}/bin/dis2000", str(d / "lfo_fade.out")], check=True,
                         capture_output=True, text=True).stdout
    path = tmp_path_factory.mktemp("fade") / "fade.dis"
    path.write_text(dis)
    syms = {}
    for ln in dis.splitlines():
        parts = ln.split()
        if len(parts) == 2 and parts[1].endswith(":") and not parts[1].startswith("$"):
            syms[parts[1][:-1]] = int(parts[0], 16)
    return path, syms


class Target:
    def __init__(self, listing, on=(1, 0), delay=(9, 0), fade=(14, 0)):
        path, self.syms = listing
        self.e = e = Emu(path)
        for ln in Path(path).read_text().splitlines():     # .const data (no flash image here)
            m = re.match(r"^([0-9a-f]{8})\s+([0-9a-f]{4})\s+\.word", ln)
            if m:
                e.mem[int(m.group(1), 16)] = int(m.group(2), 16)
        for idx, slot in SLOTS.items():
            e.wr32(PARAMS + 10 * idx + 4, slot)
        for k, (a, b) in enumerate((on, delay, fade)):
            e.mem[0x9300 + 2 * k], e.mem[0x9301 + 2 * k] = a, b
        e.wr32(LFO1, f2u(0.8))
        e.wr32(LFO2, f2u(-0.6))
        self.now, self.ev = 1_000_000, None
        self.sets, self.leds, self.variance = [], [], 0
        e.stub(NOW, lambda e: e.set("ACC", self.now))
        e.stub(ORIG, None)
        e.stub(PRESSED, lambda e: e.set("AL", 1 if self.ev == "press" else 0))
        e.stub(RELEASED, lambda e: e.set("AL", 1 if self.ev == "release" else 0))

        def setter(e):
            i, v = e.get("AL"), e.get("AH")
            self.sets.append((i, v))
            if i in SLOTS:
                e.mem[SLOTS[i]] = v
        e.stub(SETTER, setter)
        e.stub(LED, lambda e: self.leds.append((e.get("AL"), e.get("AH"))))

        def variance(e):
            assert e.r["XAR4"] == ENGINE              # the stock argument, restored
            self.variance += 1
        e.stub(VARIANCE, variance)
        self.poll()

    def poll(self):
        self.e.r["XAR4"] = 0x1234
        self.e.call(self.syms["fade_poll"])

    def note(self, ar3, multi=0):
        """fn_3d9d30 at 0x3D9DF8: XAR2 = XAR4 = engine, AR3 = first-note flag."""
        e = self.e
        e.mem[ENGINE + 0x59B] = multi
        e.r["XAR2"] = e.r["XAR4"] = ENGINE
        e.set("AR3", ar3)
        e.call(self.syms["fade_note"])
        assert e.r["XAR2"] == ENGINE and e.get("AR3") == ar3

    def src(self, bus):
        self.e.r["XAR2"] = ENGINE
        self.e.call(self.syms["fade_src1" if bus == 0 else "fade_src2"])
        return u2f(self.e.get("R0H"))

    def ticks(self, n, bus=0):
        y = None
        for _ in range(n):
            y = self.src(bus)
        return y


def test_note_restarts_on_the_first_note(listing):
    t = Target(listing, delay=(1, 0), fade=(0, 0))       # 0.05 s = 666 ticks, then on
    assert t.src(0) == pytest.approx(0.8)                 # not started: full depth
    t.note(ar3=1)
    assert t.variance == 1 and t.src(0) == 0.0


def test_legato_note_does_not_restart(listing):
    t = Target(listing, delay=(1, 0), fade=(0, 0))
    t.note(ar3=1)
    t.ticks(700)
    assert t.src(0) == pytest.approx(0.8)
    t.note(ar3=0)                                         # another key while one is held
    assert t.variance == 2 and t.src(0) == pytest.approx(0.8)


def test_multi_trig_restarts_every_note(listing):
    t = Target(listing, delay=(1, 0), fade=(0, 0))
    t.note(ar3=1)
    t.ticks(700)
    t.note(ar3=0, multi=1)
    assert t.src(0) == 0.0


def test_gain_ramps_on_the_target(listing):
    t = Target(listing, on=(0, 1), delay=(0, 0), fade=(0, 1))   # MOD 2: 0.05 s fade
    t.note(ar3=1)
    mid = t.ticks(333, bus=1)
    assert mid == pytest.approx(-0.3, abs=0.01)
    assert t.ticks(400, bus=1) == pytest.approx(-0.6)
    assert t.src(0) == pytest.approx(0.8)                 # MOD 1 off


def test_hold_toggles_and_short_press_is_stock(listing):
    t = Target(listing, on=(0, 0), delay=(5, 0), fade=(10, 0))

    def btn(ev):
        t.ev = ev
        t.e.r["XAR4"] = 0x301E
        t.e.call(t.syms["fade_press1"])
        t.ev = None
        return t.e.get("AL")
    assert btn("press") == 0
    t.now += 200_000
    t.poll()
    assert btn("release") == 1 and (73, 1) not in t.sets
    btn("press")
    t.now += 520_000
    t.poll()
    assert (73, 1) in t.sets
    assert btn("release") == 0
