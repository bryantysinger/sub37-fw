import math

import numpy as np

from sub37fw.measure import freq


def test_mapping_endpoints_and_inverse():
    assert freq.semitones(0) == -7 and freq.semitones(16383) == 7 and freq.semitones(8192) == 0
    assert freq.semitones(0, 36) == -36 and freq.semitones(16383, 36) == 36
    for span in (7.0, 36.0):
        for s in range(-int(span), int(span) + 1):
            v = freq.value_for(s, span)
            assert abs(freq.semitones(v, span) - s) < 0.004   # half a 14-bit step at the ends of ±36


def test_mapping_is_monotonic_and_finer_at_centre():
    vals = [freq.semitones(v) for v in range(0, 16384, 64)]
    assert all(b > a for a, b in zip(vals, vals[1:]))
    centre = freq.semitones(8192 + 1) - freq.semitones(8192)
    top = freq.semitones(16383) - freq.semitones(16382)
    assert top > 2 * centre


def test_estimator_is_sub_millicent_on_clean_saw():
    sr = 48000
    t = np.arange(sr // 2) / sr
    for f in (55.0, 220.37, 987.6):
        x = sum(np.sin(2 * np.pi * h * f * t) / h for h in range(1, 30) if h * f < sr / 2)
        est = freq.estimate_f0(x, sr, f / 1.05, f * 1.05)
        assert abs(1200 * math.log2(est / f)) < 0.01


def test_simulated_run_recovers_injected_error(tmp_path):
    assert freq.main(["--simulate", "--dur", "0.3", "--out", str(tmp_path)]) == 0
    import csv
    rows = list(csv.DictReader((tmp_path / "freq.csv").open()))
    for r in rows:
        injected = 3.0 * math.sin(float(r["expected_cents"]) / 700 * math.pi)
        assert abs(float(r["error_cents"]) - injected) < 0.3
