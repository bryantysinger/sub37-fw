"""info's ARP RATE knob hook on the built code (needs TI's tools): the knob
snaps to whole BPM only with KNOB SHIFT on, as the other snaps."""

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
SETTER, UI, SHIFT = 0x3DAF8F, 0xD080, 0x35A5


@pytest.fixture(scope="module")
def emu_parts(tmp_path_factory):
    d = ROOT / "patches" / "info"
    subprocess.run([sys.executable, "build.py"], cwd=d, check=True, capture_output=True)
    dis = subprocess.run([f"{CGT}/bin/dis2000", str(d / "info.out")], check=True,
                         capture_output=True, text=True).stdout
    path = tmp_path_factory.mktemp("info") / "info.dis"
    path.write_text(dis)
    syms = {}
    for ln in dis.splitlines():
        p = ln.split()
        if len(p) == 2 and p[1].endswith(":") and not p[1].startswith("$"):
            syms[p[1][:-1]] = int(p[0], 16)
    return path, syms


@pytest.mark.parametrize("shift,expect", [(0, 5000), (1, 4321)])
def test_rate_knob_snaps_only_with_knob_shift(emu_parts, shift, expect):
    path, syms = emu_parts
    e = Emu(path)
    sets = []
    e.stub(SETTER, lambda e: sets.append((e.get("AL"), e.get("AH"))))
    e.stub(syms["whole_bpm"], lambda e: e.set("AL", 4321))     # the snap itself is host-tested
    e.mem[UI + SHIFT] = shift
    e.r["XAR4"] = UI
    e.set("AL", 3)
    e.set("AH", 5000)
    e.call(syms["info_rate_knob"])
    assert sets == [(3, expect)]


def test_other_parameters_pass_through(emu_parts):
    path, syms = emu_parts
    e = Emu(path)
    sets = []
    e.stub(SETTER, lambda e: sets.append((e.get("AL"), e.get("AH"))))
    e.mem[UI + SHIFT] = 1
    e.r["XAR4"] = UI
    e.set("AL", 13)                                             # CLOCK DIV (synced)
    e.set("AH", 7)
    e.call(syms["info_rate_knob"])
    assert sets == [(13, 7)]
