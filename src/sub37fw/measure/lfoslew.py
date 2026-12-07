"""Check the lfo_slew patch on the unit: does the LFO output follow the model?

The patch runs y += a (x - y) on the LFO output once per control tick
(13.33 kHz), with a = 1 / (1 + s N) for N ticks per LFO cycle, s being the
time constant as a fraction of the period: 0 with the knob fully
counterclockwise, 0.5 fully clockwise. Triangle is never slewed.

The LFO goes to OSC 1 pitch, so the pitch track is a scaled copy of the LFO
output. The script records each shape stock (slew 0), then with the slew at
full, folds each recording into one averaged cycle, and fits s: the value
whose lag, applied to the stock cycle, best matches the slewed cycle. It
expects s = 0.5 for square, saw, ramp and S&H, 0 for triangle, and 0 on the
bus under test while only the other bus is slewed. S&H is random, so it is
fitted from the shape of each step instead (the decay rate within a step).

Slew can only be set from the panel, so the script stops and asks you to set
it (three times). Everything else it sets over MIDI.

usage:
  python -m sub37fw.measure.lfoslew --out runs/lfoslew
  python -m sub37fw.measure.lfoslew --bus 1 --out runs/lfoslew_mod1
  python -m sub37fw.measure.lfoslew --simulate --out runs/sim_lfoslew

Before running: init panel (hold PANEL/INIT), warm synth, input gain set as
for the other scripts, SYNC off on both MOD buses. Nothing is stored on the
synth.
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

from . import pitchtrack as pt
from .freq import CENTRE, set_nrpn, solo
from .modpitch import depth_semitones, value_for_depth
from .sweep import SETUP_COMMON, Hardware, cc, list_devices

TICK_HZ = 1e6 / 75                      # CPU timer 2, 75 us
SLEW_FULL = 0.5                         # lfo_slew.c SLEW_MAX
SAW_CC = 47
BUS = {                                 # source CC, rate NRPN, pitch amount NRPN, OSC SEL CC
    1: {"source": 71, "rate": 423, "amount": 445, "sel": 70},
    2: {"source": 72, "rate": 448, "amount": 470, "sel": 88},
}
SHAPE_CC = {"triangle": 0, "square": 21, "saw": 43, "ramp": 64, "sh": 85}


def a_of(s):
    """Per-tick coefficient for N ticks per cycle, as the patch computes it."""
    return lambda N: 1.0 / (1.0 + s * N)


# ---------------------------------------------------------------- analysis

def fit_slew(stock, slewed, T, s_max=1.0):
    """s whose lag of the stock cycle best matches the slewed cycle.
    Returns (s, rms residual in cents, prediction aligned to slewed)."""
    N = TICK_HZ * T
    ms = slewed - slewed.mean()

    def resid(s):
        p = pt.lag_cycle(stock, N, a_of(s)(N)) if s > 0 else stock.copy()
        p, _ = pt.align(ms, p - p.mean())
        return float(np.sqrt(np.mean((ms - p) ** 2))), p

    grid = np.linspace(0.0, s_max, 101)
    r = [resid(s)[0] for s in grid]
    k = int(np.argmin(r))
    lo, hi = grid[max(k - 1, 0)], grid[min(k + 1, len(grid) - 1)]
    g = (math.sqrt(5) - 1) / 2
    for _ in range(30):
        c, d = hi - g * (hi - lo), lo + g * (hi - lo)
        if resid(c)[0] < resid(d)[0]:
            hi = d
        else:
            lo = c
    s = (lo + hi) / 2
    if resid(0.0)[0] <= resid(s)[0]:
        s = 0.0
    rms, p = resid(s)
    return s, rms, p + slewed.mean()


def fit_sh(t, c, T, frame):
    """Time constant / period from an S&H track whose steps are slewed.

    Within each step the one-pole gives dc/dt = (target - c) / tau, so dc/dt
    against c is a line of slope -1/tau with its own intercept per step. The
    step boundaries are found by trying phase offsets and keeping the one
    whose pooled fit explains the most variance. Frames within a frame
    length of a boundary are left out."""
    c = pt._fill(c)
    dt = float(np.median(np.diff(t)))
    d = np.gradient(c, dt)
    guard = frame + 2 * dt
    best = None
    for phi in np.linspace(0, T, 60, endpoint=False):
        k = np.floor((t - t[0] - phi) / T)
        pos = (t - t[0] - phi) - k * T
        use = (pos > guard) & (pos < T - guard)
        sxx = sxy = syy = 0.0
        for seg in np.unique(k[use]):
            m = use & (k == seg)
            if m.sum() < 4:
                continue
            xc, yc = c[m] - c[m].mean(), d[m] - d[m].mean()
            sxx += float(xc @ xc)
            sxy += float(xc @ yc)
            syy += float(yc @ yc)
        if sxx <= 0 or syy <= 0:
            continue
        r2 = sxy * sxy / (sxx * syy)
        if best is None or r2 > best[0]:
            best = (r2, -sxy / sxx)
    if best is None or best[1] <= 0:
        return float("nan"), 0.0
    return 1.0 / best[1] / T, best[0]


def rough_period(tr, shape, depth):
    t, c = tr
    try:
        if shape == "sh":
            return pt.step_period(pt.step_times(t, c, 0.2 * 100 * depth))
        return pt.period(t, c, refine=False)
    except ValueError:
        return 0.0


# ---------------------------------------------------------------- simulator

class SimLfo:
    """Stand-in synth: OSC 1 saw whose pitch follows both LFOs as the patched
    firmware computes them (13.33 kHz ticks, one-pole slew per bus)."""

    SHAPES = {0: "triangle", 21: "square", 43: "saw", 64: "ramp", 85: "sh"}

    def __init__(self, sr=48000, seed=0, fault=None):
        self.sr, self.rng, self.fault = sr, np.random.default_rng(seed), fault
        self.nrpn, self.note, self.wheel = [0, 0], None, 0
        self.bus = {b: {"shape": "triangle", "rate": 8192, "amount": CENTRE, "phase": 0.0,
                        "y": 0.0, "held": 0.0, "slew": 0.0} for b in (1, 2)}
        self.midi_desc = self.audio_desc = "simulated"

    def set_slew(self, b, s):
        if self.fault == "noslew":
            s = 0.0
        elif self.fault == "swapped":
            b = 3 - b
        self.bus[b]["slew"] = s

    def send(self, msg):
        if msg.type == "control_change":
            c, v = msg.control, msg.value
            if c == 1:
                self.wheel = v
            for b, cfg in BUS.items():
                if c == cfg["source"]:
                    self.bus[b]["shape"] = self.SHAPES.get(v, "triangle")
            if c == 99:
                self.nrpn[0] = v
            elif c == 98:
                self.nrpn[1] = v
            elif c in (6, 38):
                n = (self.nrpn[0] << 7) | self.nrpn[1]
                for b, cfg in BUS.items():
                    for key in ("rate", "amount"):
                        if n == cfg[key]:
                            old = self.bus[b][key]
                            self.bus[b][key] = (v << 7) if c == 6 else (old & ~0x7F) | v
        elif msg.type == "note_on" and msg.velocity:
            self.note = msg.note
        elif msg.type in ("note_off", "note_on"):
            self.note = None

    def _lfo(self, b, n_ticks):
        st = self.bus[b]
        f = 0.1 * 1000 ** (st["rate"] / 16383)
        inc = f / TICK_HZ
        out = np.empty(n_ticks)
        a = 1.0 / (1.0 + st["slew"] / inc) if st["slew"] > 0 else 1.0
        ph, y, held = st["phase"], st["y"], st["held"]
        for i in range(n_ticks):
            ph += inc
            if ph >= 1.0:
                ph -= 1.0
                held = float(self.rng.uniform(-1, 1))
            sh = st["shape"]
            if sh == "square":
                x = 1.0 if ph < 0.5 else 0.0
            elif sh == "saw":
                x = 1.0 - ph
            elif sh == "ramp":
                x = ph
            elif sh == "sh":
                x = held
            else:
                x = 4 * ph - 1 if ph < 0.5 else 3 - 4 * ph
            y = x if sh == "triangle" or a >= 1.0 else y + a * (x - y)
            out[i] = y
        st["phase"], st["y"], st["held"] = ph, y, held
        return out

    def record(self, n):
        x = np.zeros(n)
        if self.note is None:
            return x.astype(np.float32)
        nt = int(n / self.sr * TICK_HZ) + 2
        c = np.zeros(nt)
        for b in (1, 2):
            d = depth_semitones(self.bus[b]["amount"]) * 100
            if b == 1:
                d *= self.wheel / 127
            c += d * self._lfo(b, nt)
        idx = np.minimum((np.arange(n) / self.sr * TICK_HZ).astype(int), nt - 1)
        f = 440 * 2 ** ((self.note - 69) / 12) * 2 ** (c[idx] / 1200)
        ph = 2 * np.pi * np.cumsum(f) / self.sr
        for h in range(1, 12):
            x += np.sin(h * ph) / h
        x = 0.3 * x / np.max(np.abs(x)) + self.rng.normal(0, 3e-4, n)
        return x.astype(np.float32)

    def close(self):
        pass


# ---------------------------------------------------------------- run

def setup(io, ch, bus, depth):
    for num, val in SETUP_COMMON:
        cc(io, ch, num, val)
    cc(io, ch, 9, SAW_CC)
    solo(io, ch, 1)
    cfg = BUS[bus]
    cc(io, ch, cfg["sel"], 0)
    set_nrpn(io, ch, cfg["amount"], value_for_depth(depth))
    if bus == 1:
        cc(io, ch, 1, 127)                  # MOD 1 depth follows the mod wheel


def measure(io, args, ch, shape, rate, dur, settle):
    import mido
    cfg = BUS[args.bus]
    cc(io, ch, cfg["source"], SHAPE_CC[shape])
    set_nrpn(io, ch, cfg["rate"], rate)
    io.send(mido.Message("note_on", channel=ch, note=args.note, velocity=100))
    try:
        args.wait(0.2)
        x = io.record(int((settle + dur) * args.sr))[int(settle * args.sr):]
    finally:
        io.send(mido.Message("note_off", channel=ch, note=args.note))
    base = 440 * 2 ** ((args.note - 69) / 12)
    return pt.track(x, args.sr, base, -args.depth, args.depth, frame=args.frame, hop=args.hop)


def ask(io, args, text, slew):
    """Hardware: wait for the user. Simulation: set the slews directly."""
    print()
    print(text)
    if args.simulate:
        for b, s in slew.items():
            io.set_slew(b, s)
    else:
        input("press Return when done ")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="list MIDI outputs and audio inputs, then exit")
    ap.add_argument("--midi", default="Sub 37")
    ap.add_argument("--audio", default="SSL 12")
    ap.add_argument("--input", type=int, default=1)
    ap.add_argument("--midi-channel", type=int, default=1)
    ap.add_argument("--bus", type=int, choices=(1, 2), default=2, help="MOD bus to test (1 uses the mod wheel at full)")
    ap.add_argument("--note", type=int, default=69, help="MIDI note to hold (69 = A4)")
    ap.add_argument("--depth", type=float, default=7.0, help="pitch amount in semitones")
    ap.add_argument("--rates", default="3584,5120,6656",
                    help="LFO RATE values (0-16383) for the square; the other shapes use the middle one")
    ap.add_argument("--dur", type=float, default=8.0, help="seconds recorded per measurement")
    ap.add_argument("--cycles", type=float, default=6.0, help="record at least this many LFO cycles")
    ap.add_argument("--frame", type=float, default=0.02, help="pitch frame length, seconds")
    ap.add_argument("--hop", type=float, default=0.005, help="pitch frame hop, seconds")
    ap.add_argument("--settle", type=float, default=1.0,
                    help="seconds discarded after each change (at least 1.5 LFO periods once the period is known)")
    ap.add_argument("--sr", type=int, default=48000)
    ap.add_argument("--simulate", action="store_true", help="run against a simulated synth with the patch")
    ap.add_argument("--fault", choices=("noslew", "swapped"),
                    help="with --simulate: a broken patch (no slew, or slew on the wrong bus), to check the checks")
    ap.add_argument("--out", default="runs/lfoslew")
    args = ap.parse_args(argv)
    if args.list:
        list_devices()
        return 0

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    io = SimLfo(args.sr, fault=args.fault) if args.simulate else Hardware(args.midi, args.audio, args.input, args.sr)
    args.wait = (lambda s: None) if args.simulate else time.sleep
    ch = args.midi_channel - 1
    b, o = args.bus, 3 - args.bus
    rates = [int(r) for r in args.rates.split(",")]
    mid = rates[len(rates) // 2]
    plan = {
        "stock": [("square", r) for r in rates] + [(s, mid) for s in ("saw", "ramp", "triangle", "sh")],
        "other": [("square", mid)],
        "slewed": [("square", r) for r in rates] + [(s, mid) for s in ("saw", "ramp", "triangle", "sh")],
    }
    prompts = {
        "stock": (f"Slew 0 on both buses: KNOB SHIFT on, turn MOD 1 RATE and MOD 2 RATE fully "
                  f"counterclockwise, KNOB SHIFT off. SYNC off on both.", {1: 0.0, 2: 0.0}),
        "other": (f"Slew full on MOD {o} only: KNOB SHIFT on, turn MOD {o} RATE fully clockwise, "
                  f"KNOB SHIFT off. Leave MOD {b} where it is.", {b: 0.0, o: SLEW_FULL}),
        "slewed": (f"Slew full on MOD {b}: KNOB SHIFT on, turn MOD {b} RATE fully clockwise, "
                   f"KNOB SHIFT off.", {b: SLEW_FULL, o: SLEW_FULL}),
    }
    expect = {"stock": 0.0, "other": 0.0, "slewed": SLEW_FULL}
    started = dt.datetime.now().isoformat(timespec="seconds")
    tracks, rows, periods = {}, [], {}
    try:
        setup(io, ch, b, args.depth)
        for phase, runs in plan.items():
            ask(io, args, prompts[phase][0], prompts[phase][1])
            for i, (shape, rate) in enumerate(runs):
                print(f"\r  {phase}: {shape} at rate {rate} ({i + 1}/{len(runs)})   ", end="", flush=True)
                T0 = periods.get((shape, rate), 0.0)
                dur = max(args.dur, args.cycles * T0)
                settle = max(args.settle, 3 * SLEW_FULL * T0)
                tr = measure(io, args, ch, shape, rate, dur, settle)
                if phase == "stock":
                    T = rough_period(tr, shape, args.depth)
                    if args.cycles * T > dur:
                        tr = measure(io, args, ch, shape, rate, args.cycles * T + 1.0, settle)
                    periods[(shape, rate)] = T
                tracks[(phase, shape, rate)] = tr
            print()
    finally:
        cc(io, ch, 123, 0)
        set_nrpn(io, ch, BUS[b]["amount"], CENTRE)
        if b == 1:
            cc(io, ch, 1, 0)
        io.close()

    np.savez_compressed(out / "tracks.npz", **{"/".join(map(str, k)): np.vstack(v) for k, v in tracks.items()})
    cycles = {}
    for (phase, shape, rate), (t, c) in tracks.items():
        row = {"phase": phase, "bus": b, "shape": shape, "rate": rate, "expected_s": expect[phase]}
        if shape == "triangle" and phase == "slewed":
            row["expected_s"] = 0.0
        st, sc = tracks[("stock", shape, rate)]
        if shape == "sh":
            T = pt.step_period(pt.step_times(st, sc, 0.2 * 100 * args.depth))
            row["period_s"] = round(T, 4)
            if phase == "stock":
                row.update(fitted_s="", fit="steps", note="reference")
            else:
                s, r2 = fit_sh(t, c, T, args.frame)
                row.update(fitted_s=round(s, 4), fit=f"step decay, r2 {r2:.3f}")
        else:
            T = pt.period(st, sc)
            row["period_s"] = round(T, 4)
            ref = pt.fold(st, sc, T)
            m = pt.fold(t, c, T)
            if phase == "stock":
                row.update(fitted_s="", fit="reference", swing_cents=round(float(np.ptp(ref)), 1))
            else:
                s, rms, pred = fit_slew(ref, m, T)
                exp_pred = pt.lag_cycle(ref, TICK_HZ * T, a_of(row["expected_s"])(TICK_HZ * T)) \
                    if row["expected_s"] > 0 else ref
                row.update(fitted_s=round(s, 4), fit=f"cycle, rms {rms:.1f} cents",
                           swing_cents=round(float(np.ptp(m)), 1),
                           swing_ratio=round(float(np.ptp(m) / np.ptp(ref)), 4),
                           expected_swing_ratio=round(float(np.ptp(exp_pred) / np.ptp(ref)), 4))
                pred, k = pt.align(m - m.mean(), exp_pred - exp_pred.mean())
                cycles[(phase, shape, rate)] = (np.roll(ref, k) - ref.mean() + m.mean(), m, pred + m.mean())
        if row["fitted_s"] != "":
            tol = 0.02 if row["expected_s"] == 0 else 0.1 * row["expected_s"]
            row["pass"] = bool(abs(row["fitted_s"] - row["expected_s"]) <= tol)
        rows.append(row)

    fields = ["phase", "bus", "shape", "rate", "period_s", "expected_s", "fitted_s", "pass", "swing_cents",
              "swing_ratio", "expected_swing_ratio", "fit", "note"]
    with (out / "lfoslew.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})
    checked = [r for r in rows if "pass" in r]
    summary = {"started": started, "midi": io.midi_desc, "audio": io.audio_desc, "bus": b,
               "note": args.note, "depth_semitones": args.depth, "rates": rates,
               "checks": len(checked), "passed": sum(r["pass"] for r in checked),
               "failed": [f"{r['phase']} {r['shape']} rate {r['rate']}: s {r['fitted_s']} "
                          f"(expected {r['expected_s']})" for r in checked if not r["pass"]]}
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    plot(out, cycles, tracks, args)

    print(f"{'phase':<7} {'shape':<9} {'rate':>5} {'period':>7} {'expect s':>8} {'fitted s':>8}  result")
    for r in rows:
        res = "" if "pass" not in r else ("ok" if r["pass"] else "FAIL")
        print(f"{r['phase']:<7} {r['shape']:<9} {r['rate']:>5} {r['period_s']:>7} {r['expected_s']:>8} "
              f"{str(r['fitted_s']):>8}  {res} {r.get('fit', '')}")
    print(f"{summary['passed']}/{summary['checks']} checks passed; results in {out}")
    return 0 if not summary["failed"] else 1


def plot(out, cycles, tracks, args):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib not installed; skipping plot")
        return
    keys = [k for k in cycles if k[0] == "slewed"] + [k for k in cycles if k[0] != "slewed"]
    sh = [k for k in tracks if k[1] == "sh"]
    n = len(keys) + (1 if sh else 0)
    cols = 3
    rows = math.ceil(n / cols)
    fig, axs = plt.subplots(rows, cols, figsize=(4.2 * cols, 3.0 * rows), squeeze=False)
    for ax, k in zip(axs.flat, keys):
        ref, m, pred = cycles[k]
        ph = np.arange(len(m)) / len(m)
        ax.plot(ph, ref, color="0.75", label="stock (model input)")
        ax.plot(ph, m, label="measured")
        ax.plot(ph, pred, "--", color="k", lw=1, label="model")
        ax.set_title(f"{k[0]}: {k[1]}, rate {k[2]}", fontsize=9)
        ax.set_xlabel("phase")
        ax.set_ylabel("cents")
    if sh:
        ax = axs.flat[len(keys)]
        for k in sh:
            t, c = tracks[k]
            m = t < t[0] + 4.0
            ax.plot(t[m] - t[0], c[m], label=k[0])
        ax.set_title("S&H tracks (first 4 s)", fontsize=9)
        ax.legend(fontsize=8)
        ax.set_xlabel("s")
    axs.flat[0].legend(fontsize=8)
    for ax in list(axs.flat)[n:]:
        ax.axis("off")
    fig.tight_layout()
    fig.savefig(out / "lfoslew.png", dpi=110)
    plt.close(fig)


if __name__ == "__main__":
    sys.exit(main())
