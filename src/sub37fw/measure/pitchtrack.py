"""Pitch over time, and tools for periodic modulation measured through it.

The Sub 37 has no CV or audio output for its modulation sources, so the way
to see an LFO, envelope or any other modulation on the unit is to put it on
oscillator pitch and track the pitch of the audio. Pitch is linear in the
modulation (the pitch amounts are in semitones), so the track in cents is a
scaled copy of the source.

    track()          pitch in cents relative to a reference, in short frames
    period()         period of a periodic track
    fold()           one averaged cycle of a periodic track
    align()          circular shift of one cycle onto another
    lag_cycle()      steady-state cycle of a one-pole lag driven by a cycle
    step_times()     times of sudden jumps (S&H steps, square edges)
    step_period()    period of a train of steps that need not all be present

Frame length sets the time resolution: a 20 ms frame smears anything
shorter than about 20 ms. Use slow modulation (or a high note) when the
detail matters.
"""

from __future__ import annotations

import numpy as np

from .freq import cents, estimate_f0


def track(x, sr, base, lo_semis, hi_semis, frame=0.02, hop=0.005, n_harm=4, floor=1e-3):
    """Pitch of each frame in cents relative to `base` Hz, searched between
    lo_semis and hi_semis semitones from it (lo may be negative).

    Returns (t, c): frame centre times in seconds and cents; NaN where the
    frame is silent."""
    x = np.asarray(x, float)
    n, h = int(frame * sr), int(hop * sr)
    lo = base * 2 ** ((lo_semis - 1) / 12)
    hi = base * 2 ** ((hi_semis + 1) / 12)
    starts = range(0, len(x) - n + 1, h)
    t = np.array([(i + n / 2) / sr for i in starts])
    c = np.full(len(t), np.nan)
    for k, i in enumerate(starts):
        seg = x[i:i + n]
        if np.max(np.abs(seg)) >= floor:
            c[k] = cents(estimate_f0(seg, sr, lo, hi, n_harm=n_harm), base)
    return t, c


def _fill(c):
    c = np.asarray(c, float).copy()
    bad = np.isnan(c)
    if bad.all():
        raise ValueError("no pitch frames")
    if bad.any():
        i = np.arange(len(c))
        c[bad] = np.interp(i[bad], i[~bad], c[~bad])
    return c


def period(t, c, lo=0.02, hi=60.0, refine=True):
    """Period in seconds of a periodic track: the strongest spectral peak
    between 1/hi and 1/lo Hz, refined by choosing the period whose fold has
    the least cycle-to-cycle spread."""
    c = _fill(c)
    dt = float(np.median(np.diff(t)))
    y = c - c.mean()
    nfft = 16 * len(y)
    spec = np.abs(np.fft.rfft(y * np.hanning(len(y)), nfft))
    f = np.fft.rfftfreq(nfft, dt)
    band = (f >= 1 / hi) & (f <= 1 / lo)
    if not band.any():
        raise ValueError("no frequencies in range")
    T = 1 / float(f[band][np.argmax(spec[band])])
    if not refine or (t[-1] - t[0]) < 2 * T:
        return T

    def spread(Tc):
        ph = ((t - t[0]) / Tc) % 1.0
        b = np.minimum((ph * 64).astype(int), 63)
        s = 0.0
        for k in range(64):
            v = c[b == k]
            if len(v) > 1:
                s += float(np.sum((v - v.mean()) ** 2))
        return s

    cand = T * np.linspace(0.97, 1.03, 121)
    T = float(cand[np.argmin([spread(x) for x in cand])])
    cand = T * np.linspace(0.999, 1.001, 41)
    return float(cand[np.argmin([spread(x) for x in cand])])


def fold(t, c, T, n_bins=200):
    """Average cycle of a periodic track, n_bins long, phase 0 at t[0]."""
    c = _fill(c)
    ph = ((t - t[0]) / T) % 1.0
    b = np.minimum((ph * n_bins).astype(int), n_bins - 1)
    s = np.bincount(b, c, n_bins)
    k = np.bincount(b, None, n_bins)
    out = np.full(n_bins, np.nan)
    out[k > 0] = s[k > 0] / k[k > 0]
    return _fill(out)


def align(ref, y):
    """y circularly shifted to best match ref (least squares on the shape,
    offsets removed). Returns (shifted y, shift in bins)."""
    a, b = ref - ref.mean(), y - y.mean()
    xc = np.fft.irfft(np.fft.rfft(a) * np.conj(np.fft.rfft(b)), len(a))
    k = int(np.argmax(xc))
    return np.roll(y, k), k


def lag_cycle(cycle, ticks_per_cycle, a, steps=800):
    """Steady-state output cycle of the one-pole y += a (x - y), run once per
    tick, driven by a periodic input given as one cycle (any number of bins).
    The input is held over each of `steps` equal steps per cycle and the
    recursion is applied exactly over each step, so this is fast for any
    number of ticks per cycle. Returns the same bins as the input."""
    cycle = np.asarray(cycle, float)
    nb = len(cycle)
    if a >= 1.0:
        return cycle.copy()
    x = np.interp(np.arange(steps) * nb / steps, np.arange(nb + 1), np.append(cycle, cycle[0]))
    keep = (1.0 - a) ** (ticks_per_cycle / steps)
    out = np.empty(steps)

    def run(y):
        for i in range(steps):
            y = x[i] + keep * (y - x[i])
            out[i] = y
        return y

    end = run(0.0)
    r = keep ** steps
    run(end / (1.0 - r) if r < 1.0 else float(x.mean()))
    return np.interp(np.arange(nb) * steps / nb, np.arange(steps + 1), np.append(out, out[0]))


def step_times(t, c, min_jump):
    """Times where the track jumps by at least min_jump cents within a frame
    or two (one time per jump)."""
    c = _fill(c)
    d = c[2:] - c[:-2]
    big = np.abs(d) >= min_jump
    times = []
    i = 0
    while i < len(d):
        if big[i]:
            j = i
            while j + 1 < len(d) and big[j + 1]:
                j += 1
            times.append(float(t[1 + (i + j) // 2]))
            i = j + 1
        else:
            i += 1
    return np.array(times)


def step_period(times, T_hint=None):
    """Period of a step train with some steps missing (S&H steps between
    nearly equal values are invisible). Uses the smallest common spacing:
    the candidate that puts the step times closest to whole multiples."""
    times = np.asarray(times, float)
    if len(times) < 3:
        raise ValueError("too few steps")
    gaps = np.diff(times)
    T0 = T_hint or float(np.percentile(gaps, 20))
    cand = T0 * np.linspace(0.8, 1.25, 451)
    score = [abs(np.mean(np.exp(2j * np.pi * times / T))) for T in cand]
    return float(cand[int(np.argmax(score))])
