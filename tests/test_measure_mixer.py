"""measure.mixer's analysis on the simulated mixer: a linear mixer shows no
onset and a floor far below the thresholds; a soft-clipping one shows the
onsets in the expected order (more drive, earlier)."""

import argparse

import numpy as np
import pytest

from sub37fw.measure import mixer as M


def run(name, linear=False, **over):
    io = M.SimMixer(linear=linear)
    args = argparse.Namespace(midi_channel=1, dur=0.5, settle=0.0, sr=48000)
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as d:
        rows, summary = M.sweep(io, args, name, {**M.RUNS[name], **over}, Path(d))
    return rows, summary


def test_linear_mixer_has_no_onset():
    for name in ("osc1-saw", "osc1-tri", "pair", "probe"):
        rows, s = run(name, linear=True)
        assert all(v is None for k, v in s.items() if k.startswith("onset_")), (name, s)
        if "imd_db" in rows[-1]:
            assert rows[-1]["imd_db"] < -70


def test_soft_clip_onsets():
    s0 = run("osc1-saw")[1]["onset_shape"]
    s64 = run("osc1-saw-drive64")[1]["onset_shape"]
    s127 = run("osc1-saw-drive127")[1]["onset_shape"]
    assert s0 is not None and s127 < s64 < s0
    pair = run("pair")[1]
    lv = pair["imd_levels"]
    assert lv["-50"] < lv["-40"] < lv["-30"]
    probe = run("probe")[1]
    assert probe["onset_probe"] is not None and probe["onset_imd"] is not None


def test_imd_skips_harmonics():
    f1, f2 = 110.0, 110.0 * 2 ** (M.OSC2_UP / 12)
    sr, t = 48000, np.arange(48000) / 48000
    x = sum(np.sin(2 * np.pi * k * f1 * t) / k + np.sin(2 * np.pi * k * f2 * t) / k for k in range(1, 20))
    mag, fr = M.spectrum(x, sr)
    a1, a2 = M.tone(mag, fr, f1)[1][0], M.tone(mag, fr, f2)[1][0]
    assert M.imd(mag, fr, f1, f2, a1, a2) < -100
