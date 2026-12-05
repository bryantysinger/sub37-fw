"""Harmonic analysis of oscillator recordings, for placing waveshape stops.

For each recording: estimate the fundamental, measure harmonic magnitudes
a_1..a_N (relative to a_1), and score how close the spectrum is to each
reference shape:

  triangle  odd harmonics falling as 1/n^2, no even harmonics
  saw       all harmonics falling as 1/n
  square    odd harmonics falling as 1/n, no even harmonics
  pulse     |sin(pi n d)| / n for duty d (square is d = 0.5)

Scores are mean absolute dB differences over harmonics 2..N, with both sides
floored at FLOOR_DB, so a missing harmonic and a very weak one count alike.
Only magnitudes are used: the interface's AC coupling and any phase shift do
not matter.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Sequence

import numpy as np

N_HARM = 16
FLOOR_DB = -50.0


def _peak(mag: np.ndarray, freqs: np.ndarray, lo: float, hi: float):
    i0, i1 = np.searchsorted(freqs, [lo, hi])
    i1 = max(i1, i0 + 1)
    k = i0 + int(np.argmax(mag[i0:i1]))
    if 0 < k < len(mag) - 1:
        a, b, c = np.log(mag[k - 1:k + 2] + 1e-30)
        p = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
        p = float(np.clip(p, -0.5, 0.5))
        f = freqs[k] + p * (freqs[1] - freqs[0])
        m = float(np.exp(b - 0.25 * (a - c) * p))
    else:
        f, m = freqs[k], float(mag[k])
    return f, m


def harmonics(x: np.ndarray, sr: float, f0_guess: float, n_harm: int = N_HARM):
    """Return (f0, a) where a[n-1] is the magnitude of harmonic n over a_1."""
    x = np.asarray(x, dtype=float)
    x = x - x.mean()
    w = np.hanning(len(x))
    mag = np.abs(np.fft.rfft(x * w))
    freqs = np.fft.rfftfreq(len(x), 1 / sr)
    f0, _ = _peak(mag, freqs, f0_guess * 0.9, f0_guess * 1.1)
    a = []
    for n in range(1, n_harm + 1):
        fn = n * f0
        if fn > sr / 2 * 0.95:
            a.append(0.0)
            continue
        _, m = _peak(mag, freqs, fn * 0.985, fn * 1.015)
        a.append(m)
    a = np.array(a)
    return f0, a / a[0] if a[0] > 0 else a


def _db(v):
    return np.maximum(20 * np.log10(np.maximum(v, 1e-12)), FLOOR_DB)


def template(shape: str, n_harm: int = N_HARM, duty: float = 0.5) -> np.ndarray:
    n = np.arange(1, n_harm + 1)
    odd = n % 2 == 1
    if shape == "tri":
        t = np.where(odd, 1.0 / n ** 2, 0.0)
    elif shape == "saw":
        t = 1.0 / n
    elif shape == "square":
        t = np.where(odd, 1.0 / n, 0.0)
    elif shape == "pulse":
        t = np.abs(np.sin(np.pi * n * duty)) / n
    else:
        raise ValueError(shape)
    return t / t[0] if t[0] > 0 else t


def distance(a: np.ndarray, t: np.ndarray) -> float:
    return float(np.mean(np.abs(_db(a[1:]) - _db(t[1:]))))


DUTIES = np.linspace(0.02, 0.5, 97)


def fit_duty(a: np.ndarray):
    """Best pulse duty for this spectrum, and its distance."""
    d = [distance(a, template("pulse", len(a), duty=u)) for u in DUTIES]
    k = int(np.argmin(d))
    return float(DUTIES[k]), float(d[k])


@dataclass
class Point:
    value: int
    f0: float
    a: np.ndarray
    rms: float
    scores: Dict[str, float] = field(default_factory=dict)
    duty: float = 0.0

    def row(self) -> Dict[str, float]:
        r = {"value": self.value, "f0": round(self.f0, 3), "rms": self.rms, "duty": self.duty}
        r.update({k: round(v, 3) for k, v in self.scores.items()})
        r.update({f"h{n + 1}_db": round(float(_db(x)), 2) for n, x in enumerate(self.a)})
        return r


def analyse(value: int, x: np.ndarray, sr: float, f0_guess: float) -> Point:
    f0, a = harmonics(x, sr, f0_guess)
    p = Point(value, f0, a, float(np.sqrt(np.mean((x - np.mean(x)) ** 2))))
    for s in ("tri", "saw", "square"):
        p.scores[s] = distance(a, template(s, len(a)))
    even = a[1::2]
    odd = a[2::2]
    p.scores["even_odd_db"] = float(10 * np.log10((np.sum(even ** 2) + 1e-12) / (np.sum(odd ** 2) + 1e-12)))
    p.duty, p.scores["pulse"] = fit_duty(a)
    return p


@dataclass
class Stop:
    name: str
    value: int
    score: float
    width: int  # span of values within 1 dB of the best score: how sharp the stop is


def _stop(points: Sequence[Point], key: str, name: str, lo: int = 0, hi: int = 1 << 14) -> Stop:
    cand = [p for p in points if lo <= p.value <= hi]
    best = min(cand, key=lambda p: p.scores[key])
    near = [p.value for p in cand if p.scores[key] <= best.scores[key] + 1.0]
    return Stop(name, best.value, round(best.scores[key], 3), max(near) - min(near))


def find_stops(points: Sequence[Point]) -> List[Stop]:
    """Triangle and saw by template distance; square as the point with the
    least even-harmonic energy after the saw; narrow pulse is the top end."""
    pts = sorted(points, key=lambda p: p.value)
    tri = _stop(pts, "tri", "triangle")
    saw = _stop(pts, "saw", "saw", lo=tri.value)
    sq = _stop(pts, "even_odd_db", "square", lo=saw.value)
    top = pts[-1]
    pulse = Stop("narrow_pulse", top.value, round(top.scores["pulse"], 3), 0)
    return [tri, saw, sq, pulse]
