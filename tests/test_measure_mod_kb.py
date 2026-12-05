import json

import pytest

from sub37fw.measure import kbtrack, modpitch


def test_pitch_amt_mapping():
    assert modpitch.depth_semitones(16383) == 60 and modpitch.depth_semitones(0) == -60
    for d in modpitch.DEPTHS:
        v = modpitch.value_for_depth(d)
        assert abs(modpitch.depth_semitones(v) - d) < 0.01
        assert abs(modpitch.depth_semitones(modpitch.value_for_depth(-d)) + d) < 0.01


@pytest.mark.parametrize("swing,expect", [("bipolar", 2.0), ("unipolar", 1.0)])
def test_modpitch_tells_swing_models_apart(tmp_path, swing, expect):
    assert modpitch.main(["--simulate", swing, "--depths", "2,7", "--dur", "2", "--out", str(tmp_path)]) == 0
    s = json.loads((tmp_path / "summary.json").read_text())
    assert abs(s["swing_over_depth"] - expect) < 0.02


def test_kbtrack_ratio_and_simulated_run(tmp_path):
    assert kbtrack.ratio(8192) == 1.0 and kbtrack.ratio(4096) == 0.5 and kbtrack.ratio(16380) == 2.0
    assert kbtrack.main(["--simulate", "--amounts", "8192,16383", "--out", str(tmp_path)]) == 0
    fits = json.loads((tmp_path / "summary.json").read_text())["fits"]
    for f in fits:
        assert abs(f["measured_ratio"] / f["firmware_ratio"] - 1.004) < 0.001


def test_waveshape_rise_fraction_on_skewed_triangle():
    import numpy as np
    from sub37fw.measure.waveshape import average_cycle, shape_stats
    sr, f = 48000, 220.0
    t = np.arange(sr) / sr
    ph = (t * f) % 1.0
    for rise in (0.5, 0.63, 0.9):
        x = np.where(ph < rise, ph / rise, (1 - ph) / (1 - rise)) * 2 - 1
        c, _ = average_cycle(x, sr, f)
        assert abs(shape_stats(c)["rise_fraction"] - rise) < 0.01
