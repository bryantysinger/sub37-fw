"""Check OSC 2 FREQUENCY against the firmware's own mapping.

The FREQUENCY callback (0x3D8BE9 → fn_3d8bbe → fn_3d8b8c, firmware 1.2.0)
turns the 14-bit value v into a semitone offset:

    t = (v - 8192) / 8191 above centre, (8192 - v) / 8192 below
    semitones = ±R * 2t / (3 - t),   R = 7 (normal) or 36 (KB CTRL off)

so the knob is finer near centre. That gives the exact value for every
semitone. What it cannot tell us is whether the oscillator lands there: the
analog tuning and tracking. This script sets OSC 2 FREQUENCY over NRPN 487
to each semitone and half-semitone, measures OSC 2 against OSC 1 (which
nothing here changes, so it is the drift reference), and reports the error.

Before running: Sub 37 on USB, audio out to interface input 1, init panel
loaded (hold PANEL/INIT), let the synth warm up for at least 10 minutes. The
script sets everything else it needs over MIDI. Nothing is stored on the
synth; load a preset afterwards to get your sound back.

usage:
  python -m sub37fw.measure.freq --out runs/osc2_freq
  python -m sub37fw.measure.freq --notes 45,57,69 --out runs/osc2_freq_pitches
  python -m sub37fw.measure.freq --kb-off --out runs/osc2_freq_kboff
  python -m sub37fw.measure.freq --simulate --out runs/sim_freq

--kb-off (experimental) turns DUO MODE on and KB CTRL to neither, where the
manual says FREQUENCY covers ±3 octaves; there, results are relative to OSC 2
at centre, since OSC 2 no longer follows the note.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

from .sweep import SETUP_COMMON, Hardware, cc, list_devices

FREQ_NRPN = 487
CENTRE = 8192
LEVEL = {1: 114, 2: 116}
MIX_LEVEL = 50
SAW_CC = 47                      # WAVE CC value just below the saw edge, both oscillators


# ---------------------------------------------------------------- mapping

def bipolar(v: int, k: float) -> float:
    """fn_3d8b8c: the firmware's shared bipolar curve, -1..+1, finer near centre
    for small k (FREQUENCY uses k = 2, the MOD amounts k = 0.25)."""
    if v == CENTRE:
        return 0.0
    if v >= 16383:
        return 1.0
    t = (v - CENTRE) / 8191 if v > CENTRE else (CENTRE - v) / 8192
    f = k * t / (k + 1 - t)
    return f if v > CENTRE else -f


def bipolar_inverse(y: float, k: float) -> int:
    """The 14-bit value nearest to bipolar(v, k) == y."""
    a = min(abs(y), 1.0)
    t = a * (k + 1) / (k + a)
    return round(CENTRE + 8191 * t) if y >= 0 else round(CENTRE - 8192 * t)


def semitones(v: int, span: float = 7.0) -> float:
    """Firmware mapping from the 14-bit FREQUENCY value to a semitone offset."""
    return span * bipolar(v, 2.0)


def value_for(s: float, span: float = 7.0) -> int:
    """Inverse of semitones(): the 14-bit value nearest to s semitones."""
    return bipolar_inverse(s / span, 2.0)


# ---------------------------------------------------------------- pitch

def estimate_f0(x: np.ndarray, sr: float, lo: float, hi: float, n_harm: int = 8) -> float:
    """Fundamental of a harmonic tone, to a small fraction of a cent.

    Coarse: strongest FFT peak in [lo, hi]. Fine: the frequency that
    maximises the summed power of the first n_harm harmonics of the
    Hann-windowed signal, found by golden-section search within one bin.
    """
    x = np.asarray(x, dtype=np.float64)
    x = x - x.mean()
    n = len(x)
    w = np.hanning(n)
    xw = x * w
    spec = np.abs(np.fft.rfft(xw, 4 * n))
    freqs = np.fft.rfftfreq(4 * n, 1 / sr)
    band = (freqs >= lo) & (freqs <= hi)
    if not band.any():
        raise ValueError("search band is empty")
    f = float(freqs[band][np.argmax(spec[band])])
    t = np.arange(n) / sr
    k = np.arange(1, n_harm + 1)[:, None]
    k = k[(k[:, 0] * f) < sr / 2]

    def power(fr):
        ph = np.exp(-2j * np.pi * fr * k * t[None, :])
        return float(np.sum(np.abs(ph @ xw) ** 2))

    a, b = f - sr / n, f + sr / n
    g = (math.sqrt(5) - 1) / 2
    c, d = b - g * (b - a), a + g * (b - a)
    pc, pd = power(c), power(d)
    for _ in range(40):
        if pc > pd:
            b, d, pd = d, c, pc
            c = b - g * (b - a)
            pc = power(c)
        else:
            a, c, pc = c, d, pd
            d = a + g * (b - a)
            pd = power(d)
    return (a + b) / 2


def cents(f, ref):
    return 1200 * math.log2(f / ref)


# ---------------------------------------------------------------- synth I/O

def set_nrpn(io, ch, n, v):
    """14-bit parameter write: NRPN n, data entry MSB then LSB."""
    cc(io, ch, 99, n >> 7)
    cc(io, ch, 98, n & 0x7F)
    cc(io, ch, 6, v >> 7)
    cc(io, ch, 38, v & 0x7F)


def set_freq(io, ch, v):
    set_nrpn(io, ch, FREQ_NRPN, v)


def solo(io, ch, osc):
    cc(io, ch, LEVEL[osc], MIX_LEVEL)
    cc(io, ch, LEVEL[3 - osc], 0)


def setup(io, ch, kb_off):
    for num, val in SETUP_COMMON:
        cc(io, ch, num, val)
    cc(io, ch, 9, SAW_CC)
    cc(io, ch, 14, SAW_CC)
    if kb_off:
        cc(io, ch, 110, 64)
        cc(io, ch, 111, 0)


class SimFreq:
    """Stand-in synth: two saws, OSC 2 offset by the firmware mapping plus a
    small smooth tracking error, both drifting slowly together."""

    def __init__(self, sr=48000, seed=0, err_cents=3.0, offset_cents=4.0):
        self.sr, self.rng = sr, np.random.default_rng(seed)
        self.err, self.offset = err_cents, offset_cents
        self.level = {1: 0, 2: 0}
        self.freq = CENTRE
        self.nrpn = [0, 0]
        self.note = None
        self.duo = self.kb = 0
        self.clock = 0.0
        self.midi_desc = self.audio_desc = "simulated"

    def send(self, msg):
        if msg.type == "control_change":
            c, v = msg.control, msg.value
            if c == 114:
                self.level[1] = v
            elif c == 116:
                self.level[2] = v
            elif c == 12:
                self.freq = v << 7
            elif c == 110:
                self.duo = v
            elif c == 111:
                self.kb = v
            elif c == 99:
                self.nrpn[0] = v
            elif c == 98:
                self.nrpn[1] = v
            elif c in (6, 38) and ((self.nrpn[0] << 7) | self.nrpn[1]) == FREQ_NRPN:
                self.freq = (v << 7) if c == 6 else (self.freq & ~0x7F) | v
        elif msg.type == "note_on" and msg.velocity:
            self.note = msg.note
        elif msg.type in ("note_off", "note_on"):
            self.note = None

    def record(self, n):
        t = np.arange(n) / self.sr
        self.clock += n / self.sr + 0.3
        x = np.zeros(n)
        if self.note is not None:
            drift = 2 ** (0.02 * math.sin(self.clock / 60) / 12)
            span = 36.0 if (self.duo >= 64 and self.kb == 0) else 7.0
            base = 440 * 2 ** ((self.note - 69) / 12) * drift
            s = semitones(self.freq, span)
            c2 = 100 * s + self.offset + self.err * math.sin(s / span * math.pi)
            for osc, f in ((1, base), (2, base * 2 ** (c2 / 1200))):
                if self.level[osc]:
                    for h in range(1, 40):
                        if h * f < self.sr / 2:
                            x += 0.3 * self.level[osc] / 127 * np.sin(2 * np.pi * h * f * t + h) / h
        x += self.rng.normal(0, 3e-4, n)
        return x.astype(np.float32)

    def close(self):
        pass


# ---------------------------------------------------------------- run

def targets(span: float, kb_off: bool):
    if kb_off:
        semis = [s / 2 for s in range(-6, 7)] + list(range(-36, 37, 3))
    else:
        semis = [s / 2 for s in range(-14, 15)]
    vals = sorted({value_for(s, span) for s in semis})
    return vals


def run_note(io, args, ch, note, span):
    import mido
    nominal = 440 * 2 ** ((note - 69) / 12)
    dur_n = int(args.dur * args.sr)
    io.send(mido.Message("note_on", channel=ch, note=note, velocity=100))
    args.wait(0.5)
    rows, refs = [], []

    def ref():
        solo(io, ch, 1)
        args.wait(args.settle)
        f1 = estimate_f0(io.record(dur_n), args.sr, nominal / 1.1, nominal * 1.1)
        refs.append((len(rows), f1))
        return f1

    def osc2(v, guess):
        set_freq(io, ch, v)
        solo(io, ch, 2)
        args.wait(args.settle)
        lo, hi = (20, 5000) if guess is None else (guess / 1.03, guess * 1.03)
        return estimate_f0(io.record(dur_n), args.sr, lo, hi)

    try:
        f1 = ref()
        if abs(cents(f1, nominal)) > 100:
            print(f"  warning: OSC 1 at {f1:.2f} Hz, {cents(f1, nominal):+.0f} cents from {nominal:.2f}")
        guess0 = None if args.kb_off else f1
        f2c = osc2(CENTRE, guess0)
        cc(io, ch, 12, 64)
        args.wait(args.settle)
        x = io.record(dur_n)
        f2cc = estimate_f0(x, args.sr, f2c / 1.03, f2c * 1.03)
        if abs(cents(f2cc, f2c)) > 0.5:
            print(f"  warning: CC 12=64 and NRPN 8192 differ by {cents(f2cc, f2c):+.2f} cents")
        vals = targets(span, args.kb_off)
        for i, v in enumerate(vals):
            if i and i % args.ref_every == 0:
                ref()
            exp = 100 * semitones(v, span)
            f2 = osc2(v, f2c * 2 ** (exp / 1200))
            rows.append({"note": note, "value": v, "cc": v >> 7, "expected_cents": exp,
                         "f2": f2, "i": len(rows)})
            print(f"\r  note {note}: {i + 1}/{len(vals)}", end="", flush=True)
        ref()
        print()
    finally:
        io.send(mido.Message("note_off", channel=ch, note=note))

    # OSC 1 reference interpolated over the run, so slow drift cancels.
    ri = np.array([r[0] for r in refs], float)
    rf = np.array([r[1] for r in refs], float)
    f1c = refs[0][1]
    for r in rows:
        f1 = float(np.interp(r["i"], ri, rf))
        rel = cents(r["f2"], f1) - cents(f2c, f1c)
        r.update(f1=round(f1, 4), f2=round(r["f2"], 4),
                 expected_cents=round(r["expected_cents"], 3),
                 measured_cents=round(rel, 3), error_cents=round(rel - r["expected_cents"], 3))
        del r["i"]
    return rows, {"note": note, "osc2_minus_osc1_at_centre_cents": round(cents(f2c, f1c), 3),
                  "osc1_drift_cents": round(cents(rf.max(), rf.min()), 3)}


def plot(out: Path, rows, span):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib not installed; skipping plot")
        return
    fig, ax = plt.subplots(2, 1, figsize=(10, 7), sharex=True)
    vv = np.arange(0, 16384, 32)
    ax[0].plot(vv, [semitones(int(v), span) for v in vv], color="0.7", label="firmware mapping")
    for note in sorted({r["note"] for r in rows}):
        rs = [r for r in rows if r["note"] == note]
        ax[0].plot([r["value"] for r in rs], [r["measured_cents"] / 100 for r in rs], ".", label=f"note {note}")
        ax[1].plot([r["value"] for r in rs], [r["error_cents"] for r in rs], ".-", label=f"note {note}")
    ax[0].set_ylabel("semitones")
    ax[0].legend()
    ax[1].axhline(0, color="0.7")
    ax[1].set_ylabel("measured − expected (cents)")
    ax[1].set_xlabel("OSC 2 FREQUENCY value (0-16383)")
    ax[1].legend()
    fig.tight_layout()
    fig.savefig(out / "freq.png", dpi=120)
    plt.close(fig)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="list MIDI outputs and audio inputs, then exit")
    ap.add_argument("--midi", default="Sub 37", help="MIDI output name (substring)")
    ap.add_argument("--audio", default="SSL 12", help="audio input device name (substring)")
    ap.add_argument("--input", type=int, default=1, help="input channel on the interface (1-based)")
    ap.add_argument("--midi-channel", type=int, default=1)
    ap.add_argument("--notes", default="57", help="comma-separated MIDI notes (57 = A3)")
    ap.add_argument("--kb-off", action="store_true", help="DUO MODE on, KB CTRL neither: ±36 semitone range")
    ap.add_argument("--sr", type=int, default=48000)
    ap.add_argument("--settle", type=float, default=0.3, help="seconds to wait after each change")
    ap.add_argument("--dur", type=float, default=1.0, help="seconds recorded per measurement")
    ap.add_argument("--ref-every", type=int, default=5, help="re-measure OSC 1 after this many points")
    ap.add_argument("--simulate", action="store_true", help="run against a simulated synth")
    ap.add_argument("--out", default="runs/osc2_freq")
    args = ap.parse_args(argv)
    if args.list:
        list_devices()
        return 0
    import mido

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    io = SimFreq(args.sr) if args.simulate else Hardware(args.midi, args.audio, args.input, args.sr)
    args.wait = (lambda s: None) if args.simulate else time.sleep
    ch = args.midi_channel - 1
    span = 36.0 if args.kb_off else 7.0
    started = dt.datetime.now().isoformat(timespec="seconds")
    rows, per_note = [], []
    try:
        setup(io, ch, args.kb_off)
        for note in (int(n) for n in args.notes.split(",")):
            r, info = run_note(io, args, ch, note, span)
            rows += r
            per_note.append(info)
    finally:
        cc(io, ch, 123, 0)
        io.close()

    with (out / "freq.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    err = np.array([r["error_cents"] for r in rows])
    summary = {
        "started": started, "midi": io.midi_desc, "audio": io.audio_desc, "input": args.input,
        "kb_off": args.kb_off, "span_semitones": span, "points": len(rows),
        "max_abs_error_cents": round(float(np.max(np.abs(err))), 3),
        "rms_error_cents": round(float(np.sqrt(np.mean(err ** 2))), 3),
        "per_note": per_note,
        "semitone_values": {str(s): value_for(s, span) for s in range(-int(span), int(span) + 1)},
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    plot(out, rows, span)
    for info in per_note:
        print(f"note {info['note']}: OSC 2 − OSC 1 at centre {info['osc2_minus_osc1_at_centre_cents']:+.2f} "
              f"cents, OSC 1 drift {info['osc1_drift_cents']:.2f} cents")
    print(f"error vs firmware mapping: max {summary['max_abs_error_cents']:.2f} cents, "
          f"rms {summary['rms_error_cents']:.2f} cents over {len(rows)} points")
    print(f"results in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
