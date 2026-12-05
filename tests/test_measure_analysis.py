"""Check the stop finder on a synthetic waveshape morph with known stops.

The morph mimics the Sub 37 WAVE knob: triangle at 0, crossfade to saw at
SAW, crossfade to square at SQUARE, then the pulse narrows to 5% at the top.
The recording is detuned, AC-coupled and noisy, like a real interface input.
"""

import numpy as np
import pytest

from sub37fw.measure import analysis, sim

SR = 48000
F0 = 221.3          # deliberately not the 220 Hz the analysis is told
SAW, SQUARE, FULL = sim.SAW, sim.SQUARE, sim.FULL


def record(v, rng):
    t = np.arange(int(0.5 * SR)) / SR
    x = 0.3 * sim.morph(v, t, F0, SR) + rng.normal(0, 3e-4, len(t))
    return sim.ac_couple(x, SR)


@pytest.fixture(scope="module")
def points():
    rng = np.random.default_rng(1)
    values = list(range(0, FULL + 1, 256)) + [FULL]
    return [analysis.analyse(v, record(v / FULL, rng), SR, 220.0) for v in values]


def test_f0_tracking(points):
    assert all(abs(p.f0 - F0) < 0.5 for p in points)


def test_stops_found(points):
    stops = {s.name: s for s in analysis.find_stops(points)}
    assert stops["triangle"].value <= 256
    assert abs(stops["saw"].value - SAW * FULL) <= 256
    assert abs(stops["square"].value - SQUARE * FULL) <= 256
    assert stops["narrow_pulse"].value == FULL


def test_duty_fit_tracks_pulse(points):
    top = max(points, key=lambda p: p.value)
    assert abs(top.duty - 0.05) < 0.02


def test_sweep_stops_when_wave_has_no_effect(tmp_path, monkeypatch):
    from sub37fw.measure import sweep
    orig = sim.SimSynth.send

    def deaf(self, msg):  # a synth that ignores the WAVE CC, like the first real run
        if msg.type == "control_change" and msg.control in (9, 14):
            return
        orig(self, msg)

    monkeypatch.setattr(sim.SimSynth, "send", deaf)
    with pytest.raises(SystemExit) as e:
        sweep.main(["--simulate", "--settle", "0", "--coarse-step", "2048", "--out", str(tmp_path)])
    assert "no audible effect" in str(e.value)


def test_sweep_cc_mode_finds_stops(tmp_path):
    import json
    from sub37fw.measure import sweep
    sweep.main(["--simulate", "--settle", "0", "--coarse-step", "512", "--out", str(tmp_path)])
    stops = {s["name"]: s["value"] for s in json.loads((tmp_path / "stops.json").read_text())["stops"]}
    assert abs(stops["saw"] - sim.SAW * sim.FULL) <= 512
    assert abs(stops["square"] - sim.SQUARE * sim.FULL) <= 512
