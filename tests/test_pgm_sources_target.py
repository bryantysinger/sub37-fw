"""pgm_sources: run the built code in the C28x text interpreter (needs TI's
tools): stepping on the clock divider when synced, KB RESET on the grid."""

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

OBJ, LFO = 0xC4C0, {0: 0xCCAA, 1: 0xCD18}
STATE, BUS_WORDS = 0x13E00, 72
POS = STATE + 6 + 64 + 6                          # bus[0].pos
STOCK_RESET, DIVIDER = 0x3EAB81, 0x3E8BAB


@pytest.fixture(scope="module")
def listing(tmp_path_factory):
    d = ROOT / "patches" / "pgm_sources"
    subprocess.run([sys.executable, "build.py"], cwd=d, check=True, capture_output=True)
    dis = subprocess.run([f"{CGT}/bin/dis2000", str(d / "pgm_sources.out")], check=True,
                         capture_output=True, text=True).stdout
    path = tmp_path_factory.mktemp("pgm") / "pgm.dis"
    path.write_text(dis)
    syms = {}
    for ln in dis.splitlines():
        parts = ln.split()
        if len(parts) == 2 and parts[1].endswith(":") and not parts[1].startswith("$"):
            syms[parts[1][:-1]] = int(parts[0], 16)
    return path, syms


class Target:
    def __init__(self, listing, synced, ticks_per_cycle=7):
        path, self.syms = listing
        self.e = e = Emu(path)
        for bus, lfo in LFO.items():
            e.wr32(lfo + 0x5E, 0x9000 + bus)      # -> the bus's SYNC setting
            e.mem[0x9000 + bus] = synced
            e.wr32(lfo + 0x24 + 0x14, 100_000_000 // ticks_per_cycle)
            e.wr32(lfo + 0x24 + 0x18, 100_000_000)
        e.wr32(0x11440 + 10 * 33 + 4, 0x9100)     # MOD 1 SHFT LEN -> 5 steps
        e.mem[0x9100] = 3
        self.due = 0
        self.resets = []
        e.stub(DIVIDER, lambda e: e.set("AL", self.due))
        e.stub(STOCK_RESET, lambda e: self.resets.append(e.r["XAR4"]))

    def tick(self, due=0):
        e = self.e
        self.due = due
        e.r["XAR4"] = LFO[0]
        e.call(self.syms["pgm_div"])
        assert e.get("AL") == due
        e.set("AL", 0)
        e.set("AH", 13)
        e.r["XAR4"] = OBJ
        e.call(self.syms["pgm_source"])
        return self.e.f[0]

    def kb_reset(self):
        e = self.e
        e.r["XAR4"] = LFO[0]
        e.call(self.syms["pgm_kbr1"])

    @property
    def pos(self):
        return self.e.rd(POS)


def changes(out):
    return [t for t in range(1, len(out)) if out[t] != out[t - 1]]


def test_synced_steps_on_the_divider(listing):
    t = Target(listing, synced=1)
    out = [t.tick(due=(n % 10 == 3)) for n in range(120)]
    assert changes(out) and all(n % 10 == 3 for n in changes(out))


def test_free_running_steps_on_its_own_phase(listing):
    t = Target(listing, synced=0)
    out = [t.tick(due=(n % 10 == 3)) for n in range(120)]
    assert any(n % 10 != 3 for n in changes(out))  # every 7 ticks, not on the divider


def test_synced_kb_reset_keeps_the_grid(listing):
    t = Target(listing, synced=1)
    for n in range(24):                            # primed, then two steps
        t.tick(due=(n % 10 == 3))
    p = t.pos
    assert p != 0
    t.kb_reset()
    assert t.resets == []                          # divider not re-anchored
    for _ in range(5):
        t.tick()
        assert t.pos == p
    t.tick(due=1)
    assert t.pos == 0                              # restarted on the boundary


def test_free_running_kb_reset_calls_the_stock_reset(listing):
    t = Target(listing, synced=0)
    for _ in range(20):
        t.tick()
    t.kb_reset()
    assert t.resets == [LFO[0]]
    t.tick()
    assert t.pos == 0


def test_kb_reset_without_these_sources_is_stock(listing):
    t = Target(listing, synced=1)
    t.kb_reset()                                   # nothing has run pgm_source
    assert t.resets == [LFO[0]]
