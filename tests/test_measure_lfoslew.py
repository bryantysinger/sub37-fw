"""Analysis behind measure.lfoslew and measure.pitchtrack, on synthetic data
(no audio): the lag model, period and fold, and both slew fits."""

import math

import numpy as np
import pytest

from sub37fw.measure import lfoslew as L
from sub37fw.measure import pitchtrack as pt


def square(nb=200):
    return np.r_[np.ones(nb // 2), np.zeros(nb // 2)] * 700.0


@pytest.mark.parametrize("N", [500, 13333, 200000])
def test_lag_of_square_at_half_period_swings_tanh_half(N):
    y = pt.lag_cycle(square(), N, L.a_of(0.5)(N))
    assert np.ptp(y) / 700 == pytest.approx(math.tanh(0.5), abs=0.01)


def test_lag_cycle_without_slew_is_the_input():
    x = square()
    assert np.array_equal(pt.lag_cycle(x, 1000, 1.0), x)


@pytest.mark.parametrize("s", [0.0, 0.1, 0.5, 0.8])
def test_fit_slew_recovers_s_whatever_the_phase(s):
    T = 1.3
    N = L.TICK_HZ * T
    ref = square()
    m = np.roll(pt.lag_cycle(ref, N, L.a_of(s)(N)) if s else ref, 37) + 12.0
    got, rms, _ = L.fit_slew(ref, m, T)
    assert got == pytest.approx(s, abs=0.01)
    assert rms < 1.0


def test_period_and_fold_of_a_sampled_track():
    T = 0.83
    t = np.arange(0, 7, 0.005)
    c = 300 * np.sin(2 * np.pi * t / T) ** 3
    assert pt.period(t, c) == pytest.approx(T, rel=1e-3)
    f = pt.fold(t, c, T, 100)
    assert np.ptp(f) == pytest.approx(600, rel=0.02)


def test_sh_fit_and_step_period():
    rng = np.random.default_rng(1)
    T, s, dt = 0.9, 0.5, 0.005
    t = np.arange(0, 12, dt)
    target = 700 * rng.uniform(-1, 1, int(12 / T) + 2)
    y, c = 0.0, []
    for ti in t:
        y += (target[int(ti / T)] - y) * dt / (s * T)
        c.append(y)
    got, r2 = L.fit_sh(t, np.array(c), T, 0.02)
    assert got == pytest.approx(s, rel=0.05) and r2 > 0.95
    steps = np.array([k * T + 0.31 for k in range(13) if k % 4 != 2])
    assert pt.step_period(steps) == pytest.approx(T, rel=1e-3)


def test_preset_scan_fit_ignores_depth_changes():
    from sub37fw.measure.presetslew import fit_with_gain, knob_for
    T = 0.6
    N = L.TICK_HZ * T
    ref = square()
    for s, gain in ((0.0, 0.7), (0.2, 1.3)):
        m = np.roll(pt.lag_cycle(ref, N, L.a_of(s)(N)) if s else ref, 11) * gain
        got, rms, g = fit_with_gain(ref, m, T)
        assert got == pytest.approx(s, abs=0.01) and g == pytest.approx(gain, rel=0.02)
    assert knob_for(0.5) == 16383 and knob_for(0.0) == 0
