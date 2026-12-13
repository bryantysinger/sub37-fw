"""measure.resonance's analysis on the simulated filter: the slope check
reads the four slopes apart, the passband loss of the model (1 / (1 + k),
k = 3.9 at full resonance, -13.8 dB) is recovered, and the compensation
finds the DRIVE whose gain matches it."""

import argparse

import numpy as np

from sub37fw.measure import resonance as R


def args():
    return argparse.Namespace(dur=0.5, settle=0.0, sr=48000)


def test_slope_check_and_passband_loss():
    io = R.SimFilter()
    R.setup(io, 0)
    s = R.slope_check(io, args(), 0, False)
    assert s[0] > -8 and s[3] < -16 and s[0] > s[1] > s[2] > s[3]
    rows = R.res_sweep(io, args(), 0, 3, R.OPEN, False)
    loss = rows[0]["h1_db"] - rows[-1]["h1_db"]
    assert abs(loss - 20 * np.log10(1 + 3.9)) < 0.5
    drive = R.drive_sweep(io, args(), 0, False)
    comp = R.compensation(rows, drive)
    assert comp[0]["drive"] == 0.0
    d = [c["drive"] for c in comp if c["drive"] is not None]
    assert d == sorted(d)
