"""A stand-in synth for dry runs and tests: answers MIDI like the Sub 37's
WAVE controls and returns a synthetic, AC-coupled, slightly noisy recording.

The morph runs triangle → saw → square → 5 % pulse, with the saw and square
stops at SAW and SQUARE (fractions of full scale).
"""

from __future__ import annotations

import numpy as np

SAW, SQUARE = 0.37, 0.68
FULL = 16383


def _wave(shape, t, f0, sr, duty=0.5, n_max=60):
    out = np.zeros_like(t)
    for n in range(1, n_max + 1):
        if n * f0 > sr / 2:
            break
        w = 2 * np.pi * n * f0 * t
        if shape == "tri" and n % 2:
            out += (-1) ** ((n - 1) // 2) * np.sin(w) / n ** 2
        elif shape == "saw":
            out += np.sin(w) / n
        elif shape == "pulse":
            out += np.sin(np.pi * n * duty) / n * np.cos(w - np.pi * n * duty)
    return out / np.max(np.abs(out))


def morph(v, t, f0, sr):
    if v <= SAW:
        k = v / SAW
        return (1 - k) * _wave("tri", t, f0, sr) + k * _wave("saw", t, f0, sr)
    if v <= SQUARE:
        k = (v - SAW) / (SQUARE - SAW)
        return (1 - k) * _wave("saw", t, f0, sr) + k * _wave("pulse", t, f0, sr, 0.5)
    k = (v - SQUARE) / (1 - SQUARE)
    return _wave("pulse", t, f0, sr, 0.5 - k * 0.45)


def ac_couple(x, sr, fc=5.0):
    a = np.exp(-2 * np.pi * fc / sr)
    y = np.empty_like(x)
    px = py = 0.0
    for i, xi in enumerate(x):
        py = a * (py + xi - px)
        px = xi
        y[i] = py
    return y


class SimSynth:
    """Implements the two calls the sweep needs: send(msg) and record(n)."""

    def __init__(self, sr=48000, detune=1.006, seed=0):
        self.sr = sr
        self.detune = detune
        self.rng = np.random.default_rng(seed)
        self.cc = {}
        self.note = None

    def send(self, msg):
        if msg.type == "control_change":
            self.cc[msg.control] = msg.value
        elif msg.type == "note_on" and msg.velocity:
            self.note = msg.note
        elif msg.type in ("note_off", "note_on"):
            self.note = None

    def wave_value(self, osc=1):
        msb, lsb = (9, 41) if osc == 1 else (14, 46)
        return (self.cc.get(msb, 0) << 7) | self.cc.get(lsb, 0)

    def record(self, n, osc=1):
        t = np.arange(n) / self.sr
        if self.note is None:
            x = np.zeros(n)
        else:
            f0 = 440 * 2 ** ((self.note - 69) / 12) * self.detune
            x = 0.3 * morph(self.wave_value(osc) / FULL, t, f0, self.sr)
        x = x + self.rng.normal(0, 3e-4, n)
        return ac_couple(x, self.sr).astype(np.float32)
