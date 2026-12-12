"""arp_led: run the built code in the C28x text interpreter (needs TI's tools)."""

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


@pytest.fixture(scope="module")
def emu_factory(tmp_path_factory):
    d = ROOT / "patches" / "arp_led"
    subprocess.run([sys.executable, "build.py"], cwd=d, check=True, capture_output=True)
    dis = subprocess.run([f"{CGT}/bin/dis2000", str(d / "arp_led.out")], check=True,
                         capture_output=True, text=True).stdout
    path = tmp_path_factory.mktemp("arp_led") / "arp_led.dis"
    path.write_text(dis)
    syms = {}
    for ln in dis.splitlines():
        parts = ln.split()
        if len(parts) == 2 and parts[1].endswith(":") and not parts[1].startswith("$"):
            syms[parts[1][:-1]] = int(parts[0], 16)
    return lambda: (Emu(path), syms)


@pytest.mark.parametrize("period,expect", [
    (500000, 30000),        # 120 BPM: stock 250 ms, capped
    (60000, 30000),
    (50000, 25000),         # fast clocks keep half the period
    (2000, 1000),
    (0xFFFFFFFE, 30000),    # unsigned: no sign trouble at the top
])
def test_ontime_is_half_the_period_capped(emu_factory, period, expect):
    e, syms = emu_factory()
    e.r["ACC"] = period
    e.call(syms["arp_led_ontime"])
    assert e.rd32(0xA31C) == expect


@pytest.mark.parametrize("arp_on,held,calls", [(0, 0, []), (1, 0, []), (0, 1, []), (1, 1, [1])])
def test_beat_passes_on_only_while_playing(emu_factory, arp_on, held, calls):
    e, syms = emu_factory()
    e.mem[0xA357], e.mem[0xA349] = arp_on, held
    seen = []
    e.stub(0x3DF776, lambda e: seen.append(e.get("AL")))
    e.r["ACC"] = 1
    e.call(syms["arp_led_beat"])
    assert seen == calls
