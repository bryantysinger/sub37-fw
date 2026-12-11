"""Map FILTER CUTOFF to the pitch of the self-oscillating filter.

For KNOB SHIFT detents on CUTOFF: positions where the singing filter is in
tune. Setup as for playing the filter as a voice: oscillators, sub and
noise off in the mixer, RESONANCE full, KB TRACK 1:1 (KB AMT 8192), DRIVE
as set by --drive, no filter EG or modulation. A note (default MIDI 60,
C4) is held while CUTOFF (NRPN 499, 14-bit) moves.

Firmware 1.2.0: CUTOFF's callback (0x3D8A7F -> fn_3d8a5e) stores value/16384
as a float at engine +0x556, so the firmware is linear in the value; any
curve comes from the analog side, which is why this is measured.

Three passes:
  1. coarse: CUTOFF 0..16383 in steps of 512, pitch at each step
  2. targets: for every semitone the filter reaches (or only the Cs, with
     --targets c), the value that puts it in tune with the held note, by
     interpolation and then up to --iters secant refinements
  3. tracking: at the detent where the held note sounds as itself, play
     notes an octave apart and report how far the filter strays

usage:
  python -m sub37fw.measure.cutoff --out runs/cutoff
  python -m sub37fw.measure.cutoff --targets c --out runs/cutoff_c
  python -m sub37fw.measure.cutoff --simulate --out runs/sim_cutoff

Let the synth warm up (15-20 minutes) first. The self-oscillating filter is
loud: start with the interface gain low. Pitches are against A4 = 440 Hz,
so leave MASTER TUNE centred. Nothing is stored on the synth.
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

from .freq import cents, estimate_f0, set_nrpn
from .kbtrack import KB_AMT_NRPN, RESONANCE_CC, DRIVE_CC, SILENT
from .sweep import SETUP_COMMON, Hardware, cc, list_devices

CUTOFF_NRPN = 499
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
LO_HZ, HI_HZ = 25.0, 12000.0


def midi_hz(n: float) -> float:
    return 440.0 * 2 ** ((n - 69) / 12)


def name(n: int) -> str:
    return f"{NAMES[n % 12]}{n // 12 - 1}"


class SimCutoff:
    """Stand-in synth: a sine at an exponential cutoff with a little bow,
    tracking the note 2.36% wide around MIDI 60, as measured on one unit."""

    def __init__(self, sr=48000, seed=0):
        self.sr, self.rng = sr, np.random.default_rng(seed)
        self.v, self.amt, self.nrpn, self.note = 8192, 8192, [0, 0], None
        self.midi_desc = self.audio_desc = "simulated"

    def hz(self):
        u = self.v / 16384
        semis = 125.0 * u + 3.0 * math.sin(math.pi * u)            # ~10.4 octaves, bowed
        track = (self.amt / 8192) * 1.0236 * (self.note - 60)
        return 16.0 * 2 ** ((semis + track) / 12)

    def send(self, msg):
        if msg.type == "control_change":
            c, v = msg.control, msg.value
            if c == 99:
                self.nrpn[0] = v
            elif c == 98:
                self.nrpn[1] = v
            elif c in (6, 38):
                n = (self.nrpn[0] << 7) | self.nrpn[1]
                ref = {CUTOFF_NRPN: "v", KB_AMT_NRPN: "amt"}.get(n)
                if ref:
                    old = getattr(self, ref)
                    setattr(self, ref, (v << 7) if c == 6 else (old & ~0x7F) | v)
        elif msg.type == "note_on" and msg.velocity:
            self.note = msg.note
        elif msg.type in ("note_off", "note_on"):
            self.note = None

    def record(self, n):
        t = np.arange(n) / self.sr
        x = np.zeros(n)
        if self.note is not None:
            f = self.hz()
            if f < self.sr / 2:
                x = 0.3 * np.sin(2 * np.pi * f * t) + 0.01 * np.sin(4 * np.pi * f * t)
        return (x + self.rng.normal(0, 3e-4, n)).astype(np.float32)

    def close(self):
        pass


def singing_run(rows):
    """The longest stretch of coarse steps whose pitch rises steadily (by 1
    to 12 semitones a step). Outside it the filter is below or above the
    analysis band, or not singing, and the pitch estimates are junk."""
    best, cur = [], []
    for r in rows:
        p = r["pitch_midi"]
        if p == p and (not cur or 1.0 <= p - cur[-1]["pitch_midi"] <= 12.0):
            cur.append(r)
        else:
            cur = [r] if p == p else []
        if len(cur) > len(best):
            best = list(cur)
    return best


# The CUTOFF stops measured on 2026-12-10 (tried in knob_latch, then dropped:
# the filter drifted off them; docs/wave-stops.md).
STOPS = {"C2": 3177, "C3": 4808, "C4": 6408, "C5": 7991, "C6": 9565, "C7": 11138, "C8": 12713, "C9": 14308}


def as_is(args, io, wait, ch, out, started):
    """Tuning of the knob_latch CUTOFF stops with the panel as the player set
    it: nothing but CUTOFF and notes is sent. Every stop with every C from
    C2 to C6 (skipping pairs where the filter would sit below 30 Hz or above
    10 kHz), each note held --hold seconds and measured over its last 0.5 s.
    C4 on the C4 stop is played first and last, to show drift during the run."""
    import mido
    rows = []
    notes = list(range(args.note - 24, args.note + 25, 12))

    def play(note):
        io.send(mido.Message("note_on", channel=ch, note=note, velocity=100))
        wait(max(args.hold - 0.5, 0))
        x = io.record(int(0.5 * args.sr))
        io.send(mido.Message("note_off", channel=ch, note=note))
        wait(0.2)
        if np.max(np.abs(x)) > 0.95:
            sys.exit("clipping: lower the interface gain")
        if np.max(np.abs(x)) < 0.005:
            return float("nan")
        return estimate_f0(x, args.sr, LO_HZ, HI_HZ, n_harm=3)

    def one(stop, note):
        k = list(STOPS).index(stop)
        set_nrpn(io, ch, CUTOFF_NRPN, STOPS[stop])
        want = midi_hz(note + 12 * (k - 2) + (60 - args.note))
        f = play(note)
        c = round(cents(f, want), 1) if f == f else None
        rows.append({"stop": stop, "value": STOPS[stop], "note": name(note), "want_hz": round(want, 2),
                     "f_hz": round(f, 3), "cents": c})
        print(f"\r  {stop} stop, {name(note)}: {c} cents      ", end="", flush=True)
        return c

    try:
        first = one("C4", args.note)
        for k, stop in enumerate(STOPS):
            for n in notes:
                if 30 <= midi_hz(n + 12 * (k - 2) + (60 - args.note)) <= 10000:
                    one(stop, n)
        last = one("C4", args.note)
        set_nrpn(io, ch, CUTOFF_NRPN, STOPS["C4"])
    finally:
        cc(io, ch, 123, 0)
        io.close()
    print()
    with (out / "as_is.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    grid = {(r["stop"], r["note"]): r["cents"] for r in rows[1:-1]}
    print("cents from the target, stop (rows) by note played (columns):")
    print("      " + "".join(f"{name(n):>8}" for n in notes))
    for stop in STOPS:
        cells = [grid.get((stop, name(n))) for n in notes]
        print(f"  {stop:>3} " + "".join(f"{'' if c is None else f'{c:+.1f}':>8}" for c in cells))
    print(f"C4 on the C4 stop: {first:+.1f} at the start, {last:+.1f} at the end")
    print(f"CUTOFF left on the C4 stop; results in {out}")
    return 0


def check(args, io, wait, ch, out, started, measure_note=None):
    """Settling after a jump, then tracking with the held note re-measured
    between the others, so drift and tracking can be told apart."""
    import mido
    rows, settle, amounts = [], [], [int(v) for v in args.amounts.split(",")]

    def play(note, dur=None):
        io.send(mido.Message("note_on", channel=ch, note=note, velocity=100))
        wait(args.settle)
        x = io.record(int((dur or args.dur) * args.sr))
        io.send(mido.Message("note_off", channel=ch, note=note))
        wait(0.15)
        if np.max(np.abs(x)) > 0.95:
            sys.exit("clipping: lower the interface gain")
        if np.max(np.abs(x)) < 0.005:
            return float("nan")
        return estimate_f0(x, args.sr, LO_HZ, HI_HZ, n_harm=3)

    try:
        for num, val in SETUP_COMMON:
            cc(io, ch, num, val)
        for num, val in SILENT:
            cc(io, ch, num, val)
        cc(io, ch, RESONANCE_CC, 127)
        cc(io, ch, DRIVE_CC, args.drive)
        set_nrpn(io, ch, KB_AMT_NRPN, amounts[0])
        # settling: sit at the top of the range, jump to VALUE, hold the note
        set_nrpn(io, ch, CUTOFF_NRPN, 14700)
        io.send(mido.Message("note_on", channel=ch, note=args.note, velocity=100))
        wait(3.0)
        set_nrpn(io, ch, CUTOFF_NRPN, args.check)
        t0 = time.time()
        for k in range(20):
            x = io.record(int(0.5 * args.sr))
            f = estimate_f0(x, args.sr, LO_HZ, HI_HZ, n_harm=3)
            settle.append({"t_s": round(time.time() - t0, 2), "cents": round(cents(f, midi_hz(args.note)), 2)})
            print(f"\r  settling {settle[-1]['t_s']:5.1f} s: {settle[-1]['cents']:+7.2f} cents", end="", flush=True)
            wait(0.5)
        print()
        io.send(mido.Message("note_off", channel=ch, note=args.note))
        wait(0.15)
        others = [n for n in range(args.note - 24, args.note + 25, 12)
                  if n != args.note and LO_HZ * 1.1 < midi_hz(n) < HI_HZ * 0.9]
        for amt in amounts:
            set_nrpn(io, ch, KB_AMT_NRPN, amt)
            for rep in range(2):
                ref0 = play(args.note)
                for n in others:
                    f = play(n)
                    ref1 = play(args.note)
                    ref = math.sqrt(ref0 * ref1)
                    rows.append({"kb_amt": amt, "rep": rep, "note": n, "name": name(n),
                                 "cents_vs_ref": round(cents(f, ref) - 100 * (n - args.note), 2),
                                 "ref_cents": round(cents(ref, midi_hz(args.note)), 2),
                                 "ref_drift_cents": round(cents(ref1, ref0), 2)})
                    ref0 = ref1
                    print(f"\r  KB AMT {amt} pass {rep + 1}: {name(n)}", end="", flush=True)
            print()
    finally:
        cc(io, ch, 123, 0)
        cc(io, ch, RESONANCE_CC, 0)
        io.close()

    summary = {"started": started, "value": args.check, "note": args.note, "settling": settle, "by_amount": {}}
    for amt in amounts:
        rs = [r for r in rows if r["kb_amt"] == amt]
        per = {}
        for r in rs:
            per.setdefault(r["name"], []).append(r["cents_vs_ref"])
        oct_ = np.array([(r["note"] - args.note) / 12 for r in rs])
        c = np.array([r["cents_vs_ref"] for r in rs])
        slope = float(np.sum(oct_ * c) / np.sum(oct_ * oct_))       # line through the held note
        summary["by_amount"][str(amt)] = {
            "cents_per_octave": round(slope, 2),
            "ratio": round(1 + slope / 1200, 4),
            "kb_amt_for_1_to_1": round(amt / (1 + slope / 1200)),
            "per_note_mean": {k: round(float(np.mean(v)), 2) for k, v in per.items()},
            "per_note_spread": {k: round(float(np.ptp(v)), 2) for k, v in per.items()},
            "worst_ref_drift": round(float(max(abs(r["ref_drift_cents"]) for r in rs)), 2)}
    (out / "check.json").write_text(json.dumps(summary, indent=2) + "\n")
    with (out / "check.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    s0, s1 = settle[0]["cents"], settle[-1]["cents"]
    print(f"settling after the jump: {s0:+.1f} cents at {settle[0]['t_s']} s, {s1:+.1f} at {settle[-1]['t_s']} s")
    for amt, b in summary["by_amount"].items():
        print(f"KB AMT {amt}: {b['cents_per_octave']:+.1f} cents per octave (ratio {b['ratio']}), "
              f"1:1 would be about {b['kb_amt_for_1_to_1']}; per note {b['per_note_mean']}, "
              f"repeat spread {b['per_note_spread']}, worst drift of the reference {b['worst_ref_drift']}")
    print(f"results in {out}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="list MIDI outputs and audio inputs, then exit")
    ap.add_argument("--midi", default="Sub 37")
    ap.add_argument("--audio", default="SSL 12")
    ap.add_argument("--input", type=int, default=1)
    ap.add_argument("--midi-channel", type=int, default=1)
    ap.add_argument("--note", type=int, default=60, help="held MIDI note (60 = C4)")
    ap.add_argument("--kb-amt", type=int, default=8192, help="KB AMT (8192 = 1:1)")
    ap.add_argument("--drive", type=int, default=0, help="DRIVE CC value")
    ap.add_argument("--targets", choices=["semitones", "c"], default="semitones")
    ap.add_argument("--iters", type=int, default=3)
    ap.add_argument("--tol", type=float, default=1.0, help="cents; stop refining a target inside this")
    ap.add_argument("--dur", type=float, default=0.5)
    ap.add_argument("--settle", type=float, default=0.3)
    ap.add_argument("--sr", type=int, default=48000)
    ap.add_argument("--check", type=int, metavar="VALUE",
                    help="skip the sweep: hold CUTOFF at VALUE, time the settling after a jump, then "
                         "check tracking against an interleaved reference note, for each --amounts")
    ap.add_argument("--amounts", default="8192", help="KB AMT values for --check")
    ap.add_argument("--as-is", action="store_true",
                    help="tuning check with the panel as it is (no setup sent): C4 at each C stop, then "
                         "C2..C6 at the C4 stop; only CUTOFF and notes are sent")
    ap.add_argument("--hold", type=float, default=3.0, help="seconds each note is held in --as-is")
    ap.add_argument("--simulate", action="store_true")
    ap.add_argument("--out", default="runs/cutoff")
    args = ap.parse_args(argv)
    if args.list:
        list_devices()
        return 0
    import mido

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    io = SimCutoff(args.sr) if args.simulate else Hardware(args.midi, args.audio, args.input, args.sr)
    wait = (lambda s: None) if args.simulate else time.sleep
    ch = args.midi_channel - 1
    started = dt.datetime.now().isoformat(timespec="seconds")
    coarse, targets, tracking = [], [], []

    def measure(v):
        set_nrpn(io, ch, CUTOFF_NRPN, int(v))
        wait(args.settle)
        x = io.record(int(args.dur * args.sr))
        peak = float(np.max(np.abs(x)))
        if peak > 0.95:
            sys.exit("clipping: lower the interface gain (the self-oscillating filter is loud)")
        if peak < 0.005:
            return peak, float("nan")
        f = estimate_f0(x, args.sr, LO_HZ, HI_HZ, n_harm=3)
        return peak, (f if LO_HZ * 1.05 < f < HI_HZ * 0.95 else float("nan"))

    def hold(note):
        io.send(mido.Message("note_on", channel=ch, note=note, velocity=100))

    def release(note):
        io.send(mido.Message("note_off", channel=ch, note=note))
        wait(0.15)

    if args.as_is:
        return as_is(args, io, wait, ch, out, started)
    if args.check is not None:
        return check(args, io, wait, ch, out, started, measure_note=None)

    try:
        for num, val in SETUP_COMMON:
            cc(io, ch, num, val)
        for num, val in SILENT:
            cc(io, ch, num, val)
        cc(io, ch, RESONANCE_CC, 127)
        cc(io, ch, DRIVE_CC, args.drive)
        set_nrpn(io, ch, KB_AMT_NRPN, args.kb_amt)

        # 1. coarse sweep
        hold(args.note)
        for v in list(range(0, 16384, 512)) + [16383]:
            peak, f = measure(v)
            s = 12 * math.log2(f / 440.0) + 69 if f == f else float("nan")
            coarse.append({"value": v, "peak": round(peak, 4), "f_hz": round(f, 4), "pitch_midi": round(s, 3)})
            print(f"\r  coarse {v:5d}: {f:9.2f} Hz", end="", flush=True)
        print()
        good = singing_run(coarse)
        if len(good) < 4:
            sys.exit("the filter sang at fewer than 4 coarse steps: check RESONANCE, the mixer and the gain")
        print(f"  sings cleanly from CUTOFF {good[0]['value']} to {good[-1]['value']}")
        vv = np.array([r["value"] for r in good], float)
        pp = np.array([r["pitch_midi"] for r in good])
        slope, icpt = np.polyfit(vv, pp, 1)
        resid = pp - (slope * vv + icpt)

        # 2. targets, between the lowest and highest pitches the filter reached
        lo, hi = math.ceil(pp.min() + 0.5), math.floor(pp.max() - 0.5)
        want = [n for n in range(lo, hi + 1) if args.targets == "semitones" or n % 12 == 0]
        for n in want:
            v = float(np.interp(n, pp, vv))
            local = slope
            tries = []
            for _ in range(args.iters + 1):
                vi = int(round(min(max(v, 0), 16383)))
                _, f = measure(vi)
                if f != f:
                    break
                err = cents(f, midi_hz(n))
                tries.append((vi, err))
                if abs(err) <= args.tol:
                    break
                if len(tries) >= 2 and tries[-1][0] != tries[-2][0]:
                    d = (tries[-1][1] - tries[-2][1]) / (tries[-1][0] - tries[-2][0])
                    if d > 0:
                        local = d / 100
                v = vi - err / 100 / local
            if not tries:
                continue
            vi, err = min(tries, key=lambda t: abs(t[1]))
            if abs(err) > 50:                               # not a clean tone here
                continue
            targets.append({"midi": n, "name": name(n), "target_hz": round(midi_hz(n), 3),
                            "value": vi, "cents": round(err, 2), "tries": len(tries)})
            print(f"\r  target {name(n):>4}: value {vi:5d}, {err:+6.2f} cents", end="", flush=True)
        print()
        release(args.note)

        # 3. tracking at the detent where the held note sounds as itself
        home = next((t for t in targets if t["midi"] == args.note), None)
        if home:
            set_nrpn(io, ch, CUTOFF_NRPN, home["value"])
            for note in range(args.note - 24, args.note + 25, 12):
                if not LO_HZ * 1.1 < midi_hz(note) < HI_HZ * 0.9:
                    continue
                hold(note)
                wait(args.settle)
                x = io.record(int(args.dur * args.sr))
                release(note)
                f = estimate_f0(x, args.sr, LO_HZ, HI_HZ, n_harm=3) if np.max(np.abs(x)) > 0.005 else float("nan")
                tracking.append({"note": note, "name": name(note), "f_hz": round(f, 4),
                                 "cents": round(cents(f, midi_hz(note)), 2) if f == f else None})
    finally:
        cc(io, ch, 123, 0)
        cc(io, ch, RESONANCE_CC, 0)
        io.close()

    def write(fn, rows):
        if rows:
            with (out / fn).open("w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0]))
                w.writeheader()
                w.writerows(rows)

    write("coarse.csv", coarse)
    write("targets.csv", targets)
    write("tracking.csv", tracking)
    steps = np.diff([t["value"] for t in targets]) if len(targets) > 1 else np.array([])
    summary = {
        "started": started, "midi": io.midi_desc, "audio": io.audio_desc,
        "note": args.note, "kb_amt": args.kb_amt, "drive_cc": args.drive,
        "coarse_fit": {"semitones_per_16384": round(slope * 16384, 3),
                       "pitch_at_0": round(icpt, 3),
                       "max_residual_semitones": round(float(np.max(np.abs(resid))), 3)},
        "targets": len(targets), "worst_target_cents": max((abs(t["cents"]) for t in targets), default=None),
        "values_per_semitone": [int(steps.min()), int(steps.max())] if len(steps) else None,
        "c_detents": {t["name"]: t["value"] for t in targets if t["midi"] % 12 == 0},
        "tracking": tracking,
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    cf = summary["coarse_fit"]
    print(f"coarse: {cf['semitones_per_16384']:.1f} semitones over the knob, "
          f"worst bow from a straight line {cf['max_residual_semitones']:.2f} semitones")
    print(f"{len(targets)} targets, worst {summary['worst_target_cents']} cents; C detents: {summary['c_detents']}")
    for r in tracking:
        print(f"  tracking {r['name']:>4}: {r['cents']} cents")
    print(f"results in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
