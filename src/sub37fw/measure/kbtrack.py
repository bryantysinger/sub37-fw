"""Measure filter keyboard tracking with the filter self-oscillating.

Firmware 1.2.0 (FILTER KB AMT, NRPN 504, callback 0x3D88CE → fn_3d88b4)
stores the ratio as value / 8192, with values from 16380 up forced to 2.0.
So 8192 (CC 22 = 64) is exactly 1:1, 4096 is 1:2, 0 is off. The manual says
1:1 tracking is centred on C3 (MIDI 48). This script checks how well the
analog filter follows: oscillators silent, resonance at maximum so the
filter sings, and its pitch measured across the keyboard for each amount.

usage:
  python -m sub37fw.measure.kbtrack --out runs/kbtrack
  python -m sub37fw.measure.kbtrack --amounts 8192,4096,16383 --out runs/kbtrack_all
  python -m sub37fw.measure.kbtrack --simulate --out runs/sim_kbtrack

The self-oscillating filter can be loud: start with the interface gain low.
Nothing is stored on the synth.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import sys
import time
from pathlib import Path

import numpy as np

from .freq import cents, estimate_f0, set_nrpn
from .sweep import SETUP_COMMON, Hardware, cc, list_devices

KB_AMT_NRPN = 504
CUTOFF_CC, RESONANCE_CC, DRIVE_CC = 19, 21, 18
SILENT = [(114, 0), (115, 0), (116, 0), (117, 0), (118, 0)]   # mixer all off


def ratio(v: int) -> float:
    return 2.0 if v >= 16380 else v / 8192


def setup(io, ch, cutoff):
    for num, val in SETUP_COMMON:
        cc(io, ch, num, val)
    for num, val in SILENT:
        cc(io, ch, num, val)
    cc(io, ch, CUTOFF_CC, cutoff)
    cc(io, ch, RESONANCE_CC, 127)
    cc(io, ch, DRIVE_CC, 0)


class SimFilter:
    """Stand-in synth: a sine at the filter frequency, tracking the note at
    the firmware ratio times (1 + scale_err), centred on C3."""

    def __init__(self, sr=48000, seed=0, scale_err=0.004):
        self.sr, self.rng, self.err = sr, np.random.default_rng(seed), scale_err
        self.amt, self.cutoff, self.nrpn, self.note = 0, 64, [0, 0], None
        self.midi_desc = self.audio_desc = "simulated"

    def send(self, msg):
        if msg.type == "control_change":
            c, v = msg.control, msg.value
            if c == CUTOFF_CC:
                self.cutoff = v
            elif c == 99:
                self.nrpn[0] = v
            elif c == 98:
                self.nrpn[1] = v
            elif c in (6, 38) and ((self.nrpn[0] << 7) | self.nrpn[1]) == KB_AMT_NRPN:
                self.amt = (v << 7) if c == 6 else (self.amt & ~0x7F) | v
        elif msg.type == "note_on" and msg.velocity:
            self.note = msg.note
        elif msg.type in ("note_off", "note_on"):
            self.note = None

    def record(self, n):
        t = np.arange(n) / self.sr
        x = np.zeros(n)
        if self.note is not None:
            fc = 20 * 2 ** (self.cutoff / 12.7)
            f = fc * 2 ** (ratio(self.amt) * (1 + self.err) * (self.note - 48) / 12)
            x = 0.3 * np.sin(2 * np.pi * f * t) + 0.01 * np.sin(4 * np.pi * f * t)
        return (x + self.rng.normal(0, 3e-4, n)).astype(np.float32)

    def close(self):
        pass


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="list MIDI outputs and audio inputs, then exit")
    ap.add_argument("--midi", default="Sub 37")
    ap.add_argument("--audio", default="SSL 12")
    ap.add_argument("--input", type=int, default=1)
    ap.add_argument("--midi-channel", type=int, default=1)
    ap.add_argument("--amounts", default="8192", help="KB AMT values (8192 = 1:1, 4096 = 1:2, 16383 = 2:1)")
    ap.add_argument("--notes", default="36:84:4", help="first:last:step MIDI notes")
    ap.add_argument("--cutoff", type=int, default=64, help="CUTOFF CC value")
    ap.add_argument("--dur", type=float, default=1.0)
    ap.add_argument("--settle", type=float, default=0.5)
    ap.add_argument("--sr", type=int, default=48000)
    ap.add_argument("--simulate", action="store_true")
    ap.add_argument("--out", default="runs/kbtrack")
    args = ap.parse_args(argv)
    if args.list:
        list_devices()
        return 0
    import mido

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    io = SimFilter(args.sr) if args.simulate else Hardware(args.midi, args.audio, args.input, args.sr)
    wait = (lambda s: None) if args.simulate else time.sleep
    ch = args.midi_channel - 1
    a, b, s = (int(x) for x in args.notes.split(":"))
    notes = list(range(a, b + 1, s))
    amounts = [int(v) for v in args.amounts.split(",")]
    started = dt.datetime.now().isoformat(timespec="seconds")
    rows, fits = [], []
    try:
        setup(io, ch, args.cutoff)
        def play(note):
            io.send(mido.Message("note_on", channel=ch, note=note, velocity=100))
            wait(args.settle)
            x = io.record(int(args.dur * args.sr))
            io.send(mido.Message("note_off", channel=ch, note=note))
            wait(0.15)
            peak = float(np.max(np.abs(x)))
            if peak > 0.95:
                sys.exit("clipping: lower the interface gain (the self-oscillating filter is loud)")
            f = estimate_f0(x, args.sr, 25, 12000, n_harm=3) if peak > 0.005 else float("nan")
            return peak, f

        for amt in amounts:
            set_nrpn(io, ch, KB_AMT_NRPN, amt)
            _, f48 = play(48)
            if np.isnan(f48):
                print(f"KB AMT {amt}: no filter tone at C3; raise --cutoff or the gain")
                continue
            # keep the filter between 40 Hz and 8 kHz
            use = [n for n in notes if 40 <= f48 * 2 ** (ratio(amt) * (n - 48) / 12) <= 8000]
            for note in use:
                peak, f = play(note)
                rows.append({"amount": amt, "note": note, "peak": round(peak, 4), "f_hz": round(f, 4)})
                print(f"\r  KB AMT {amt}: note {note}", end="", flush=True)
            print()
            rs = [r for r in rows if r["amount"] == amt and not np.isnan(r["f_hz"])]
            if len(rs) < 3:
                print(f"KB AMT {amt}: the filter did not sing on enough notes; raise --cutoff or the gain")
                continue
            n = np.array([r["note"] for r in rs], float)
            c = np.array([cents(r["f_hz"], rs[0]["f_hz"]) for r in rs])
            slope, icpt = np.polyfit(n, c, 1)
            resid = c - (slope * n + icpt)
            for r, cc_, e in zip(rs, c, resid):
                r["cents_re_first"] = round(float(cc_), 2)
                r["residual_cents"] = round(float(e), 2)
            steps = np.diff(c) / np.diff(n)
            f48 = float(2 ** ((slope * 48 + icpt) / 1200) * rs[0]["f_hz"])
            fits.append({"amount": amt, "firmware_ratio": ratio(amt),
                         "measured_ratio": round(slope / 100, 4),
                         "max_residual_cents": round(float(np.max(np.abs(resid))), 2),
                         "step_ratio_range": [round(float(steps.min()) / 100, 4), round(float(steps.max()) / 100, 4)],
                         "filter_hz_at_C3_fit": round(f48, 2), "notes_used": len(rs)})
    finally:
        cc(io, ch, 123, 0)
        cc(io, ch, RESONANCE_CC, 0)
        io.close()

    keys = ["amount", "note", "peak", "f_hz", "cents_re_first", "residual_cents"]
    with (out / "kbtrack.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows([{k: r.get(k, "") for k in keys} for r in rows])
    (out / "summary.json").write_text(json.dumps(
        {"started": started, "midi": io.midi_desc, "audio": io.audio_desc, "cutoff_cc": args.cutoff,
         "fits": fits}, indent=2) + "\n")
    for ft in fits:
        print(f"KB AMT {ft['amount']}: firmware ratio {ft['firmware_ratio']:.4f}, measured "
              f"{ft['measured_ratio']:.4f} (steps {ft['step_ratio_range'][0]:.3f} to "
              f"{ft['step_ratio_range'][1]:.3f}), worst deviation from a straight line "
              f"{ft['max_residual_cents']:.1f} cents, filter at C3 {ft['filter_hz_at_C3_fit']:.1f} Hz")
    print(f"results in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
