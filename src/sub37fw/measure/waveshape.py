"""Measure the shape of OSC 1 / OSC 2 WAVE at chosen values.

For each value it records a steady tone, averages it into one cycle, and
reports the rise fraction: how much of the cycle the waveform spends rising
from its minimum to its maximum. Triangle is 0.50, saw about 0.96 on the
Sub 37, and the sharktooth stops (2048 on OSC 1, 2016 on OSC 2) were chosen
to be about 0.63. Also reports the 2nd and 3rd harmonics relative to the
fundamental, and saves a plot of the averaged cycles.

The rise fraction only says where the peak sits. In this region the Sub 37
also ends each cycle with a vertical drop that grows from triangle to saw,
so look at the plot as well as the numbers.

usage:
  python -m sub37fw.measure.waveshape --out runs/sharktooth
  python -m sub37fw.measure.waveshape --values 1536,2048,2560 --out runs/shape

Init panel, warm synth, input gain set as for the other scripts. Nothing is
stored on the synth.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

from .freq import estimate_f0, set_nrpn, solo
from .sweep import SETUP_COMMON, Hardware, cc, list_devices

WAVE_NRPN = {1: 480, 2: 484}
SHARK = {1: 2048, 2: 2016}


def average_cycle(x, sr, f_guess, n_points=512):
    """One averaged cycle, rotated to start at its minimum, scaled to ±1."""
    x = np.asarray(x, float) - np.mean(x)
    f = estimate_f0(x, sr, f_guess / 1.1, f_guess * 1.1)
    period = sr / f
    n = int(len(x) / period) - 1
    t = np.arange(n_points) / n_points
    grid = np.arange(len(x))
    c = sum(np.interp((k + t) * period, grid, x) for k in range(n)) / n
    c = np.roll(c, -int(np.argmin(c)))
    return c / np.max(np.abs(c)), f


def shape_stats(c):
    rise = int(np.argmax(c)) / len(c)
    h = np.abs(np.fft.rfft(c))[1:4]
    return {"rise_fraction": round(rise, 3), "h2_over_h1": round(float(h[1] / h[0]), 3),
            "h3_over_h1": round(float(h[2] / h[0]), 3)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--midi", default="Sub 37")
    ap.add_argument("--audio", default="SSL 12")
    ap.add_argument("--input", type=int, default=1)
    ap.add_argument("--midi-channel", type=int, default=1)
    ap.add_argument("--note", type=int, default=57)
    ap.add_argument("--values", default="", help="WAVE values to measure on both oscillators "
                    "(default: triangle, sharktooth +/-256, saw)")
    ap.add_argument("--dur", type=float, default=1.0)
    ap.add_argument("--settle", type=float, default=0.3)
    ap.add_argument("--sr", type=int, default=48000)
    ap.add_argument("--out", default="runs/sharktooth")
    args = ap.parse_args(argv)
    if args.list:
        list_devices()
        return 0
    import mido

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    io = Hardware(args.midi, args.audio, args.input, args.sr)
    ch = args.midi_channel - 1
    f0 = 440 * 2 ** ((args.note - 69) / 12)
    results, cycles = [], {}
    try:
        for num, val in SETUP_COMMON:
            cc(io, ch, num, val)
        io.send(mido.Message("note_on", channel=ch, note=args.note, velocity=100))
        time.sleep(0.5)
        for osc in (1, 2):
            solo(io, ch, osc)
            if args.values:
                vals = [int(v) for v in args.values.split(",")]
            else:
                s = SHARK[osc]
                vals = [384, s - 256, s, s + 256, 6240 if osc == 1 else 6112]
            for v in vals:
                set_nrpn(io, ch, WAVE_NRPN[osc], v)
                time.sleep(args.settle)
                c, f = average_cycle(io.record(int(args.dur * args.sr)), args.sr, f0)
                r = {"osc": osc, "value": v, "f_hz": round(f, 3), **shape_stats(c)}
                results.append(r)
                cycles[(osc, v)] = c
                print(f"OSC {osc} WAVE {v:5d}: rise {r['rise_fraction']:.3f}, "
                      f"H2/H1 {r['h2_over_h1']:.3f}, H3/H1 {r['h3_over_h1']:.3f}")
    finally:
        io.send(mido.Message("note_off", channel=ch, note=args.note))
        cc(io, ch, 123, 0)
        io.close()

    (out / "waveshape.json").write_text(json.dumps(results, indent=2) + "\n")
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(1, 2, figsize=(11, 4), sharey=True)
        for (osc, v), c in cycles.items():
            ax[osc - 1].plot(np.arange(len(c)) / len(c), c, label=str(v),
                             lw=2.5 if v == SHARK[osc] else 1)
        for osc in (1, 2):
            ax[osc - 1].set_title(f"OSC {osc} (sharktooth {SHARK[osc]} in bold)")
            ax[osc - 1].set_xlabel("fraction of cycle")
            ax[osc - 1].legend(title="WAVE")
        fig.tight_layout()
        fig.savefig(out / "waveshape.png", dpi=120)
    except ImportError:
        pass
    print(f"results in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
