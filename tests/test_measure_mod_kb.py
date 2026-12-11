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


def test_cutoff_simulated_run_finds_in_tune_detents(tmp_path):
    from sub37fw.measure import cutoff
    assert cutoff.main(["--simulate", "--out", str(tmp_path)]) == 0
    s = json.loads((tmp_path / "summary.json").read_text())
    assert s["worst_target_cents"] <= 1.0 and s["targets"] > 80
    assert list(s["c_detents"]) == [f"C{k}" for k in range(2, 10)]
    v = list(s["c_detents"].values())
    assert all(b > a for a, b in zip(v, v[1:]))
    home = next(r for r in s["tracking"] if r["note"] == 60)
    assert abs(home["cents"]) <= 1.0
    c6 = next(r for r in s["tracking"] if r["note"] == 84)
    assert 50 < c6["cents"] < 65                     # the simulated 2.36% wide tracking


def test_cutoff_singing_run_skips_junk_at_the_ends():
    from sub37fw.measure.cutoff import singing_run
    rows = [{"value": v, "pitch_midi": p} for v, p in
            [(0, 30.0), (512, 25.0), (1024, float("nan")), (1536, 28.0), (2048, 31.5),
             (2560, 35.0), (3072, 38.4), (3584, 20.0)]]
    assert [r["value"] for r in singing_run(rows)] == [1536, 2048, 2560, 3072]


def test_cutoff_check_separates_tracking_from_drift(tmp_path):
    from sub37fw.measure import cutoff
    assert cutoff.main(["--simulate", "--check", "5983", "--amounts", "8192,8003",
                        "--out", str(tmp_path)]) == 0
    b = json.loads((tmp_path / "check.json").read_text())["by_amount"]
    assert abs(b["8192"]["ratio"] - 1.0236) < 0.0005 and abs(b["8192"]["kb_amt_for_1_to_1"] - 8003) <= 2
    assert abs(b["8003"]["cents_per_octave"]) < 1.0


def test_cutoff_as_is_sends_no_setup(tmp_path):
    from sub37fw.measure import cutoff
    sent = []
    real = cutoff.SimCutoff.send
    cutoff.SimCutoff.send = lambda self, m: (sent.append(m), real(self, m))[1]
    try:
        assert cutoff.main(["--simulate", "--as-is", "--out", str(tmp_path)]) == 0
    finally:
        cutoff.SimCutoff.send = real
    ccs = {m.control for m in sent if m.type == "control_change"}
    assert ccs <= {99, 98, 6, 38, 123}                      # CUTOFF NRPN and all-notes-off only
    assert len((tmp_path / "as_is.csv").read_text().splitlines()) > 1 + 30


def test_cutoff_as_is_targets(tmp_path):
    import csv
    from sub37fw.measure import cutoff
    assert cutoff.main(["--simulate", "--as-is", "--out", str(tmp_path)]) == 0
    rows = list(csv.DictReader((tmp_path / "as_is.csv").open()))
    want = {(r["stop"], r["note"]): float(r["want_hz"]) for r in rows}
    assert abs(want[("C4", "C4")] - 261.63) < 0.01
    assert abs(want[("C6", "C2")] - 261.63) < 0.01           # C2 on the C6 stop sings C4
    assert abs(want[("C2", "C4")] - 65.41) < 0.01
    assert rows[0]["cents"] == rows[-1]["cents"]             # first and last: C4 on C4, no drift in the sim
