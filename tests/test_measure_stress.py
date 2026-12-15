"""measure.stress: the setup sends what it says, and the run's timing."""

import pytest

mido = pytest.importorskip("mido")
from sub37fw.measure import stress as S


class Rec:
    def __init__(self):
        self.msgs = []

    def send(self, m):
        self.msgs.append(m)


def nrpns(msgs):
    """Decode NRPN writes (CC 99, 98, 6, 38) into (number, value) pairs."""
    out, cur = [], {}
    for m in msgs:
        if m.type == "control_change" and m.control in (99, 98, 6, 38):
            cur[m.control] = m.value
            if m.control == 38:
                out.append(((cur[99] << 7) | cur[98], (cur[6] << 7) | cur[38]))
    return out


def test_setup_and_swap():
    r = Rec()
    S.setup(r, 0, swap=False)
    a = dict(nrpns(r.msgs))
    assert a[440] == S.SQUARE and a[473] == 1 and a[475] == 29          # MOD 1: LFO, fade 10 s
    assert a[465] == S.PGM and a[466] == S.RND_WALK and a[474] == 0     # MOD 2: RND.WALK
    assert a[434] == a[454] == 16383 and a[458] == 30 and a[410] == 1
    r = Rec()
    S.setup(r, 0, swap=True)
    b = dict(nrpns(r.msgs))
    assert b[440] == S.PGM and b[441] == S.SHFTRG and b[465] == S.SQUARE and b[474] == 1


def test_run_rates():
    r = Rec()
    t = [0.0]
    S.run(r, 0, 10.0, True, sleep=lambda s: t.__setitem__(0, t[0] + max(s, 1e-4)), now=lambda: t[0])
    clocks = sum(m.type == "clock" for m in r.msgs)
    assert abs(clocks - 10 * S.CLOCK_BPM * 24 / 60) <= 2
    ons = sum(m.type == "note_on" for m in r.msgs)
    assert ons == len(S.CHORD) * 2                                       # start, one re-press at 8 s
    cut = [v for n, v in nrpns(r.msgs) if n == S.CUTOFF]
    assert abs(len(cut) - 10 * S.KNOB_HZ) <= 2
    assert r.msgs[-1].type == "control_change" and r.msgs[-1].control == 123
