"""Measure MOD 2 PITCH AMT: how far a square LFO moves the pitch at each depth.

Firmware 1.2.0 maps the 14-bit PITCH AMT value through the shared bipolar
curve (fn_3d8b8c, k = 0.25) and multiplies by 60.0 (callback 0x3D9180 for
MOD 1, 0x3D8D66 for MOD 2), so the depth looks like ±60 semitones at the ends
and very fine near centre. The firmware cannot tell us how the LFO applies
that depth: whether a square LFO swings ±depth or 0..+depth, and whether the
unit really is semitones. This script finds out.

Setup: OSC 1 alone (saw), MOD 2 source = square LFO, MOD 2 pitch to both
oscillators, every other modulation off. MOD 2 is used because MOD 1's depth
is scaled by the mod wheel by default. For each depth it records a few
seconds, estimates the pitch in short frames, splits the frames into the two
square-wave states, and reports each against the unmodulated pitch.

usage:
  python -m sub37fw.measure.modpitch --out runs/mod2_pitch
  python -m sub37fw.measure.modpitch --simulate --out runs/sim_mod2_pitch

Same preparation as the other scripts: init panel, warm synth, input gain
set. Nothing is stored on the synth.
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

from .freq import CENTRE, bipolar, bipolar_inverse, cents, estimate_f0, set_nrpn, solo
from .sweep import SETUP_COMMON, Hardware, cc, list_devices

PITCH_AMT_NRPN = 470        # MOD 2 PITCH AMT
K, SPAN = 0.25, 60.0
SOURCE_CC, SQUARE = 72, 21  # MOD 2 SOURCE: 21 = square LFO
RATE_CC = 8                 # LFO 2 RATE
DEST_CC = 88                # MOD 2 OSC 1/2 SEL: 0 = both
SAW_CC = 47
DEPTHS = [0.5, 1, 2, 3, 4, 5, 7, 12, 24]


def depth_semitones(v: int) -> float:
    return SPAN * bipolar(v, K)


def value_for_depth(s: float) -> int:
    return bipolar_inverse(s / SPAN, K)


# ---------------------------------------------------------------- analysis

def frame_pitches(x, sr, base, max_semis, frame=0.08):
    """Pitch (cents re base) of each frame; NaN where no clear peak."""
    n = int(frame * sr)
    lo = base * 2 ** (-(max_semis + 1) / 12)
    hi = base * 2 ** ((max_semis + 1) / 12)
    out = []
    for i in range(0, len(x) - n + 1, n):
        seg = x[i:i + n]
        if np.max(np.abs(seg)) < 1e-3:
            out.append(np.nan)
            continue
        out.append(cents(estimate_f0(seg, sr, lo, hi, n_harm=4), base))
    return np.array(out)


def two_states(c):
    """Split frame pitches into the square wave's two states.

    Returns (high, low, transitions, n_high, n_low): the median of each state
    from frames whose neighbours are in the same state (frames that straddle
    a flip are dropped), and the number of flips seen."""
    c = c[~np.isnan(c)]
    if len(c) < 6:
        return None
    s = np.sort(c)
    gaps = np.diff(s)
    cut = s[np.argmax(gaps)] + gaps.max() / 2
    if gaps.max() < 3:                      # one state only: no modulation seen
        m = float(np.median(c))
        return m, m, 0, len(c), 0
    state = c > cut
    flips = int(np.sum(state[1:] != state[:-1]))
    steady = np.ones(len(c), bool)
    steady[1:] &= state[1:] == state[:-1]
    steady[:-1] &= state[:-1] == state[1:]
    hi = c[steady & state]
    lo = c[steady & ~state]
    if len(hi) < 2 or len(lo) < 2:
        return None
    return float(np.median(hi)), float(np.median(lo)), flips, len(hi), len(lo)


# ---------------------------------------------------------------- synth I/O

def setup(io, ch, rate):
    for num, val in SETUP_COMMON:
        cc(io, ch, num, val)
    cc(io, ch, 9, SAW_CC)
    cc(io, ch, SOURCE_CC, SQUARE)
    cc(io, ch, DEST_CC, 0)
    cc(io, ch, RATE_CC, rate)
    solo(io, ch, 1)


class SimMod:
    """Stand-in synth: OSC 1 saw, square LFO on pitch. `swing` is how the
    square applies the depth: 'bipolar' (±d) or 'unipolar' (0..+d)."""

    def __init__(self, sr=48000, seed=0, swing="bipolar", err_cents=1.0):
        self.sr, self.rng, self.swing, self.err = sr, np.random.default_rng(seed), swing, err_cents
        self.amt, self.rate, self.nrpn, self.note = CENTRE, 40, [0, 0], None
        self.level, self.phase = 0, 0.0
        self.midi_desc = self.audio_desc = "simulated"

    def send(self, msg):
        if msg.type == "control_change":
            c, v = msg.control, msg.value
            if c == 114:
                self.level = v
            elif c == RATE_CC:
                self.rate = v
            elif c == 99:
                self.nrpn[0] = v
            elif c == 98:
                self.nrpn[1] = v
            elif c in (6, 38) and ((self.nrpn[0] << 7) | self.nrpn[1]) == PITCH_AMT_NRPN:
                self.amt = (v << 7) if c == 6 else (self.amt & ~0x7F) | v
        elif msg.type == "note_on" and msg.velocity:
            self.note = msg.note
        elif msg.type in ("note_off", "note_on"):
            self.note = None

    def record(self, n):
        x = np.zeros(n)
        if self.note is None or not self.level:
            return x.astype(np.float32)
        f_lfo = 0.02 * 2 ** (self.rate / 12)
        t = np.arange(n) / self.sr
        sq = np.where(np.sin(2 * np.pi * (f_lfo * t + self.phase)) >= 0, 1.0, -1.0)
        self.phase += f_lfo * n / self.sr + 0.137
        d = depth_semitones(self.amt) * 100 * (1 + self.err / 1000)
        c = sq * d if self.swing == "bipolar" else (sq + 1) / 2 * d
        f = 440 * 2 ** ((self.note - 69) / 12) * 2 ** (c / 1200)
        ph = 2 * np.pi * np.cumsum(f) / self.sr
        for h in range(1, 30):
            x += np.sin(h * ph) / h
        x = 0.3 * x / np.max(np.abs(x)) + self.rng.normal(0, 3e-4, n)
        return x.astype(np.float32)

    def close(self):
        pass


# ---------------------------------------------------------------- run

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="list MIDI outputs and audio inputs, then exit")
    ap.add_argument("--midi", default="Sub 37")
    ap.add_argument("--audio", default="SSL 12")
    ap.add_argument("--input", type=int, default=1)
    ap.add_argument("--midi-channel", type=int, default=1)
    ap.add_argument("--note", type=int, default=57, help="MIDI note to hold (57 = A3)")
    ap.add_argument("--depths", default=",".join(str(d) for d in DEPTHS),
                    help="depths in semitones to test, each also tested negative")
    ap.add_argument("--rate", type=int, default=40, help="starting LFO 2 RATE CC value (adjusted automatically)")
    ap.add_argument("--dur", type=float, default=4.0, help="seconds recorded per depth")
    ap.add_argument("--settle", type=float, default=0.3)
    ap.add_argument("--sr", type=int, default=48000)
    ap.add_argument("--simulate", choices=("bipolar", "unipolar"), help="run against a simulated synth")
    ap.add_argument("--out", default="runs/mod2_pitch")
    args = ap.parse_args(argv)
    if args.list:
        list_devices()
        return 0
    import mido

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    io = SimMod(args.sr, swing=args.simulate) if args.simulate else \
        Hardware(args.midi, args.audio, args.input, args.sr)
    wait = (lambda s: None) if args.simulate else time.sleep
    ch = args.midi_channel - 1
    nominal = 440 * 2 ** ((args.note - 69) / 12)
    n = int(args.dur * args.sr)
    depths = [float(d) for d in args.depths.split(",")]
    depths = sorted({d for d in depths} | {-d for d in depths})
    started = dt.datetime.now().isoformat(timespec="seconds")
    rows = []
    rate = args.rate
    try:
        setup(io, ch, rate)
        set_nrpn(io, ch, PITCH_AMT_NRPN, CENTRE)
        io.send(mido.Message("note_on", channel=ch, note=args.note, velocity=100))
        wait(0.5)
        base = estimate_f0(io.record(n), args.sr, nominal / 1.1, nominal * 1.1)
        print(f"unmodulated pitch {base:.3f} Hz ({cents(base, nominal):+.1f} cents from note {args.note})")

        # Find an LFO rate giving roughly 1-3 flips per second.
        set_nrpn(io, ch, PITCH_AMT_NRPN, value_for_depth(7))
        for _ in range(8):
            wait(args.settle)
            r = two_states(frame_pitches(io.record(n), args.sr, base, 16))
            flips = r[2] if r else 0
            per_s = flips / args.dur
            if 1.0 <= per_s <= 3.0:
                break
            rate = max(0, min(127, rate + (8 if per_s < 1.0 else -8)))
            cc(io, ch, RATE_CC, rate)
        print(f"LFO 2 RATE CC {rate}: {per_s:.1f} flips per second")
        if per_s < 0.5:
            sys.exit("the square LFO is not switching the pitch; check MOD 2 source and destination on the synth")

        for i, d in enumerate(depths):
            v = value_for_depth(d)
            set_nrpn(io, ch, PITCH_AMT_NRPN, v)
            wait(args.settle)
            fp = frame_pitches(io.record(n), args.sr, base, 2 * abs(d) + 2)
            r = two_states(fp)
            exp = 100 * depth_semitones(v)
            if r is None:
                rows.append({"depth": d, "value": v, "expected_cents": round(exp, 3), "high_cents": "",
                             "low_cents": "", "swing_cents": "", "flips": 0})
            else:
                hi, lo, flips, nh, nl = r
                rows.append({"depth": d, "value": v, "expected_cents": round(exp, 3),
                             "high_cents": round(hi, 3), "low_cents": round(lo, 3),
                             "swing_cents": round(hi - lo, 3), "flips": flips})
            print(f"\r  {i + 1}/{len(depths)}", end="", flush=True)
        print()
    finally:
        io.send(mido.Message("note_off", channel=ch, note=args.note))
        set_nrpn(io, ch, PITCH_AMT_NRPN, CENTRE)
        cc(io, ch, 123, 0)
        io.close()

    with (out / "modpitch.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    good = [r for r in rows if r["swing_cents"] != "" and abs(r["expected_cents"]) >= 100]
    ratio = float(np.median([r["swing_cents"] / abs(r["expected_cents"]) for r in good])) if good else float("nan")
    centre = float(np.median([(r["high_cents"] + r["low_cents"]) / 2 / abs(r["expected_cents"])
                              for r in good])) if good else float("nan")
    summary = {"started": started, "midi": io.midi_desc, "audio": io.audio_desc, "note": args.note,
               "base_hz": round(base, 4), "lfo_rate_cc": rate,
               "swing_over_depth": round(ratio, 4), "midpoint_over_depth": round(centre, 4),
               "reading": ("square swings +/- depth" if abs(ratio - 2) < 0.15 else
                           "square swings 0..depth" if abs(ratio - 1) < 0.15 else "neither model fits"),
               "stop_values": {str(d): value_for_depth(d) for d in DEPTHS}}
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(f"{'depth':>6} {'value':>6} {'expected':>9} {'high':>9} {'low':>9} {'swing':>9}")
    for r in rows:
        print(f"{r['depth']:>6} {r['value']:>6} {r['expected_cents']:>9} {r['high_cents']:>9} "
              f"{r['low_cents']:>9} {r['swing_cents']:>9}")
    print(f"swing / depth = {ratio:.3f}, midpoint / depth = {centre:+.3f}: {summary['reading']}")
    print(f"results in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
