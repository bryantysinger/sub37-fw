"""Read the slew stored in each preset (lfo_slew --preset build).

With `lfo_slew --preset`, the slew amounts live in the reserved preset
parameters NRPN 434 (MOD 1) and 454 (MOD 2). This script finds out what the
presets hold there, without touching those two parameters: for each preset
it sends a program change, overrides only the parameters that make the sound
measurable (OSC 1 solo, the bus LFO as a square on pitch at a fixed rate),
records a few seconds, and fits the slew from the shape of the square with
the `measure.lfoslew` machinery. The reference square comes from setting the
slot to 0 over NRPN first (which also checks that the NRPN route works).

    fitted s 0        the preset stores 0 (no slew), as stock presets should
    fitted s > 0      the slot holds a value; knob value = 256 + 16127 * sqrt(s / 0.5)

A preset's own settings can still disturb the reading (anything else that
moves pitch); a high rms column flags those. MOD 2 is the reliable bus:
MOD 1's depth also follows the preset's mod-wheel amounts.

Nothing is saved to the synth: the overrides only change the edit buffer.
Turn MIDI program-change receive on (GLOBAL > MIDI) and set the input gain as
for the other scripts.

usage:
  python -m sub37fw.measure.presetslew --out runs/presetslew
  python -m sub37fw.measure.presetslew --presets 1-16 --out runs/presetslew_b1
  python -m sub37fw.measure.presetslew --simulate --out runs/sim_presetslew
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

from . import lfoslew as ls
from . import pitchtrack as pt
from .freq import set_nrpn
from .sweep import Hardware, cc, list_devices

SLOT = {1: 434, 2: 454}
PITCH_AMT = {1: 445, 2: 470}            # both zeroed (centre) except the bus measured
RANGE_CC = {1: 76, 2: 78}               # LFO RANGE: 0 low, 43 medium, 85 high
SYNC_NRPN = {1: 425, 2: 450}            # LFO SYNC off, so the LFO free-runs
KB_RESET_CC = {1: 93, 2: 95}
CENTRE = 8192
KNOB_OFF = 256


def knob_for(s):
    """Stored 14-bit value that gives slew s (lfo_slew's squared curve)."""
    if s <= 0:
        return 0
    return int(round(KNOB_OFF + (16383 - KNOB_OFF) * math.sqrt(min(s, 0.5) / 0.5)))


def fit_with_gain(ref, m, T, s_max=1.0):
    """Like lfoslew.fit_slew, but with a free gain, since a preset's own
    settings (velocity amount, for one) can change the square's depth.
    Returns (s, rms, gain)."""
    N = ls.TICK_HZ * T
    mm = m - m.mean()

    def resid(s):
        p = pt.lag_cycle(ref, N, ls.a_of(s)(N)) if s > 0 else ref.copy()
        p, _ = pt.align(mm, p - p.mean())
        g = float(mm @ p) / float(p @ p) if float(p @ p) > 0 else 0.0
        return float(np.sqrt(np.mean((mm - g * p) ** 2))), g

    grid = np.linspace(0.0, s_max, 101)
    r = [resid(x)[0] for x in grid]
    k = int(np.argmin(r))
    lo, hi = grid[max(k - 1, 0)], grid[min(k + 1, len(grid) - 1)]
    for _ in range(25):
        a, b = lo + (hi - lo) / 3, hi - (hi - lo) / 3
        if resid(a)[0] < resid(b)[0]:
            hi = b
        else:
            lo = a
    s = (lo + hi) / 2
    if resid(0.0)[0] <= resid(s)[0]:
        s = 0.0
    rms, g = resid(s)
    return s, rms, g


SKIP = set()


def neutralize(io, ch, bus, depth):
    """Override what a preset could add to pitch or change about the test
    LFO: the other bus's pitch amount to centre, this bus's to the test
    depth, and this bus's LFO to medium range, SYNC off, KB RESET off (a
    preset's own range or sync would change the period, and the fit
    assumes the reference's)."""
    ls.setup(io, ch, bus, depth)
    other = 3 - bus
    set_nrpn(io, ch, PITCH_AMT[other], CENTRE)
    if "range" not in SKIP:
        cc(io, ch, RANGE_CC[bus], 43)
    if "sync" not in SKIP:
        set_nrpn(io, ch, SYNC_NRPN[bus], 0)
    if "reset" not in SKIP:
        cc(io, ch, KB_RESET_CC[bus], 0)


def voiced(c):
    """At least half the frames have a pitch."""
    return np.count_nonzero(~np.isnan(c)) >= 0.5 * len(c)


def parse_presets(text):
    out = []
    for part in text.split(","):
        a, _, b = part.partition("-")
        out += list(range(int(a), int(b or a) + 1))
    if any(not 1 <= p <= 256 for p in out):
        raise SystemExit("presets are numbered 1-256")
    return out


def program(io, ch, preset):
    """Preset 1-256: bank select LSB 0 for banks 1-8, 1 for 9-16, then the
    program change."""
    import mido
    p = preset - 1
    cc(io, ch, 0, 0)
    cc(io, ch, 32, p // 128)
    io.send(mido.Message("program_change", channel=ch, program=p % 128))


class SimPresets(ls.SimLfo):
    """SimLfo plus presets whose reserved slots hold given slews, and NRPN
    434/454 setting the slew directly."""

    def __init__(self, sr=48000, slews=None):
        super().__init__(sr)
        self.slews = slews or {}
        self.bank = 0

    def send(self, msg):
        if msg.type == "program_change":
            p = self.bank * 128 + msg.program + 1
            s1, s2 = self.slews.get(p, (0.0, 0.0))
            self.set_slew(1, s1)
            self.set_slew(2, s2)
            return
        if msg.type == "control_change" and msg.control == 32:
            self.bank = msg.value
        if msg.type == "control_change" and msg.control in (6, 38):
            n = (self.nrpn[0] << 7) | self.nrpn[1]
            for b, slot in SLOT.items():
                if n == slot and msg.control == 6:
                    v = msg.value << 7
                    u = max(0.0, (v - KNOB_OFF) / (16383 - KNOB_OFF)) if v >= KNOB_OFF else 0.0
                    self.set_slew(b, 0.5 * u * u)
        super().send(msg)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--midi", default="Sub 37")
    ap.add_argument("--audio", default="SSL 12")
    ap.add_argument("--input", type=int, default=1)
    ap.add_argument("--midi-channel", type=int, default=1)
    ap.add_argument("--presets", default="1-256", help="e.g. 1-16 or 1,5,9-12")
    ap.add_argument("--buses", default="2",
                    help="slots to read: 2 (NRPN 454, default) and/or 1 (NRPN 434; MOD 1 depth also "
                         "depends on the preset's mod wheel amounts, so read it with care)")
    ap.add_argument("--load-wait", type=float, default=1.0,
                    help="seconds after a program change before the overrides (the synth may ignore "
                         "MIDI while it loads a preset); a silent reading is retried once")
    ap.add_argument("--rate", type=int, default=6656, help="LFO RATE value for the test square")
    ap.add_argument("--note", type=int, default=69)
    ap.add_argument("--depth", type=float, default=7.0)
    ap.add_argument("--dur", type=float, default=3.0, help="seconds recorded per bus and preset")
    ap.add_argument("--frame", type=float, default=0.02)
    ap.add_argument("--hop", type=float, default=0.005)
    ap.add_argument("--sr", type=int, default=48000)
    ap.add_argument("--midi-gap", type=float, default=0.004,
                    help="seconds between MIDI messages; the overrides are ~50 messages, and the synth "
                         "can drop some when they arrive back to back")
    ap.add_argument("--skip", default="", help="overrides to leave out, comma-separated: range, sync, reset")
    ap.add_argument("--simulate", action="store_true")
    ap.add_argument("--out", default="runs/presetslew")
    args = ap.parse_args(argv)
    if args.list:
        list_devices()
        return 0
    presets = parse_presets(args.presets)
    SKIP.update(x for x in args.skip.split(",") if x)
    buses = [int(b) for b in args.buses.split(",")]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if args.simulate:
        rng = np.random.default_rng(3)
        slews = {p: (0.0, 0.0) for p in presets}
        for p in rng.choice(presets, size=max(1, len(presets) // 8), replace=False):
            slews[int(p)] = (float(rng.choice([0.0, 0.1, 0.3])), float(rng.choice([0.05, 0.2, 0.5])))
        io = SimPresets(args.sr, slews)
    else:
        io = Hardware(args.midi, args.audio, args.input, args.sr)
        io.gap = args.midi_gap
    wait = (lambda s: None) if args.simulate else time.sleep
    args.wait = wait
    ch = args.midi_channel - 1
    rows = []
    try:
        refs = {}
        for b in buses:
            args.bus = b
            for attempt in range(3):
                neutralize(io, ch, b, args.depth)
                set_nrpn(io, ch, SLOT[b], 0)
                t, c = ls.measure(io, args, ch, "square", args.rate, max(args.dur, 4.0), 1.0)
                if voiced(c):
                    break
                wait(1.0)
            else:
                raise SystemExit("the reference recording is silent: check that a held note sounds "
                                 "and that the audio input is getting signal")
            T = pt.period(t, c)
            refs[b] = (T, pt.fold(t, c, T))
            print(f"MOD {b} reference: period {T:.3f} s, swing {np.ptp(refs[b][1]):.0f} cents")
        for k, p in enumerate(presets):
            row = {"preset": p}
            for b in buses:
                args.bus = b
                program(io, ch, p)
                T, ref = refs[b]
                for attempt in range(2):
                    wait(args.load_wait)
                    neutralize(io, ch, b, args.depth)
                    t, c = ls.measure(io, args, ch, "square", args.rate, args.dur, max(1.0, 1.5 * T))
                    if voiced(c):
                        break
                if not voiced(c):
                    row[f"mod{b}_note"] = "no signal"           # the preset stays silent
                    continue
                s, rms, g = fit_with_gain(ref, pt.fold(t, c, T), T)
                if g < 0.3:
                    row[f"mod{b}_note"] = f"unreadable (gain {g:.2f}, rms {rms:.0f})"
                    continue
                row[f"mod{b}_s"] = round(s, 3)
                row[f"mod{b}_value"] = knob_for(s) if s > 0.01 else 0
                row[f"mod{b}_gain"] = round(g, 3)
                row[f"mod{b}_rms"] = round(rms, 1)
            rows.append(row)
            flag = any(row.get(f"mod{b}_s", 0) > 0.01 for b in buses)
            notes = [row.get(f"mod{b}_note") for b in buses if row.get(f"mod{b}_note")]
            note = "  SLEW" if flag else ("  " + notes[0] if notes else "")
            print(f"  preset {p:3d} ({k + 1}/{len(presets)}){note}", flush=True)
        print()
    finally:
        cc(io, ch, 123, 0)
        io.close()

    fields = ["preset"] + [f"mod{b}_{x}" for b in buses for x in ("s", "value", "gain", "rms", "note")]
    with (out / "presetslew.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    nonzero = [r["preset"] for r in rows if any(r.get(f"mod{b}_s", 0) > 0.01 for b in buses)]
    silent = [r["preset"] for r in rows if any(r.get(f"mod{b}_note") for b in buses)]
    summary = {"presets": len(rows), "buses": buses, "with_slew": nonzero, "no_signal": silent}
    if args.simulate:
        summary["simulated_truth"] = sorted(p for p, v in io.slews.items() if any(x > 0 for x in v))
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(f"{len(rows)} presets read; {len(nonzero)} with slew stored: {nonzero[:40]}")
    if silent:
        print(f"{len(silent)} could not be read (check by hand): {silent[:40]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
