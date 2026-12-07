"""Sweep a Sub 37 oscillator's WAVE control and find the waveshape stops.

The script plays one held note, steps OSC 1 (or OSC 2) WAVE through its
range with CC 9 (14), records the synth through one input of the audio
interface at each step, and analyses the harmonics.

WAVE is sent as plain 7-bit CC, like a hardware controller, so the steps are
multiples of 128 on the 0-16383 parameter scale. Sending the 14-bit LSB
(CC 41/46) after the MSB does not work on the Sub 37: the firmware combines
the LSB with the parameter's previous high bits, which undoes the MSB.
`--fine nrpn` adds an experimental fine pass around saw and square using
NRPN 480/484, whose 14-bit handling has not been verified.

Before running:
  1. Connect the Sub 37 by USB and its audio output to interface input 1.
  2. On the synth, hold PANEL/INIT to load the init panel. The script then
     sets the controls it relies on over MIDI (mixer, filter open, no
     modulation, envelopes held).
  3. Set the interface input gain so the synth peaks well below clipping.

usage:
  python -m sub37fw.measure.sweep --list
  python -m sub37fw.measure.sweep --out runs/osc1
  python -m sub37fw.measure.sweep --fine nrpn --out runs/osc1_fine
  python -m sub37fw.measure.sweep --osc 2 --out runs/osc2
  python -m sub37fw.measure.sweep --simulate --out runs/sim

Outputs in --out: sweep.csv (one row per step), stops.json (proposed stops
plus run settings), audio.npz (every recording), and plots if matplotlib is
installed.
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

from . import analysis

FULL = 16383

# Controls set before the sweep: (CC, value). Bipolar amounts at 64 = centre
# = no effect. Mixer level 50 (about 4 of 10) keeps the filter input clean.
SETUP_COMMON = [
    (1, 0),                       # mod wheel down
    (65, 0), (73, 0),             # glide off, arpeggiator off
    (4, 64), (11, 64), (20, 64),  # MOD 1 pitch, filter, programmable amounts
    (15, 64), (16, 64), (17, 64), # MOD 2 pitch, filter, programmable amounts
    (19, 127), (21, 0), (18, 0),  # cutoff fully open, no resonance, no drive
    (22, 0), (27, 64),            # no filter key tracking, no filter EG
    (28, 0), (30, 127), (31, 0),  # amp EG: instant attack, full sustain
    (74, 32), (75, 32),           # both oscillators at 8'
    (77, 0), (81, 0), (110, 0),   # hard sync off, osc KB reset off, duo off
    (12, 64), (13, 64),           # OSC 2 frequency and beat centred
    (115, 0), (117, 0), (118, 0), # sub, noise, feedback/ext off
]
MIX_LEVEL = 50
WAVE_CC = {1: 9, 2: 14}
WAVE_NRPN = {1: 480, 2: 484}
CC_TOP = 127 << 7  # the highest WAVE value plain CC can reach
LEVEL_CC = {1: (114, 116), 2: (116, 114)}  # (this oscillator, the other one)


class Hardware:
    def __init__(self, midi_name: str, audio_name: str, channel: int, sr: int):
        import mido
        import sounddevice as sd
        self.sd = sd
        outs = mido.get_output_names()
        match = [n for n in outs if midi_name.lower() in n.lower()]
        if not match:
            sys.exit(f"no MIDI output matching {midi_name!r}; available: {outs}")
        self.port = mido.open_output(match[0])
        self.midi_desc = match[0]
        devs = sd.query_devices()
        idx = [i for i, d in enumerate(devs)
               if audio_name.lower() in d["name"].lower() and d["max_input_channels"] >= channel]
        if not idx:
            names = [d["name"] for d in devs if d["max_input_channels"] > 0]
            sys.exit(f"no audio input matching {audio_name!r} with {channel} channels; inputs: {names}")
        self.dev = idx[0]
        self.audio_desc = devs[self.dev]["name"]
        self.channel, self.sr = channel, sr
        self.gap = 0.0                  # seconds to wait after each message

    def send(self, msg):
        self.port.send(msg)
        if self.gap:
            time.sleep(self.gap)

    def record(self, n):
        x = self.sd.rec(n, samplerate=self.sr, channels=1, mapping=[self.channel],
                        device=self.dev, dtype="float32", blocking=True)
        return x[:, 0]

    def close(self):
        self.port.close()


class Simulated:
    def __init__(self, sr: int, osc: int):
        from .sim import SimSynth
        self.synth, self.osc, self.sr = SimSynth(sr), osc, sr
        self.midi_desc = self.audio_desc = "simulated"

    def send(self, msg):
        self.synth.send(msg)

    def record(self, n):
        return self.synth.record(n, self.osc)

    def close(self):
        pass


def cc(io, ch, num, val):
    import mido
    io.send(mido.Message("control_change", channel=ch, control=num, value=val))


def set_wave(io, ch, osc, v, mode="cc"):
    if mode == "cc":
        cc(io, ch, WAVE_CC[osc], v >> 7)
    else:
        n = WAVE_NRPN[osc]
        cc(io, ch, 99, n >> 7)
        cc(io, ch, 98, n & 0x7F)
        cc(io, ch, 6, v >> 7)
        cc(io, ch, 38, v & 0x7F)


def setup(io, ch, osc):
    for num, val in SETUP_COMMON:
        cc(io, ch, num, val)
    mine, other = LEVEL_CC[osc]
    cc(io, ch, mine, MIX_LEVEL)
    cc(io, ch, other, 0)


def list_devices():
    import mido
    import sounddevice as sd
    print("MIDI outputs:")
    for n in mido.get_output_names():
        print("  ", n)
    print("Audio inputs:")
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0:
            print(f"   {i}: {d['name']} ({d['max_input_channels']} in)")


def measure(io, args, ch, f0, v, mode="cc"):
    set_wave(io, ch, args.osc, v, mode)
    time.sleep(args.settle)
    x = io.record(int(args.dur * args.sr))
    return x, analysis.analyse(v, x, args.sr, f0)


def plots(out: Path, points, stops, audio, sr, f0):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib not installed; skipping plots")
        return
    pts = sorted(points, key=lambda p: p.value)
    v = [p.value for p in pts]
    fig, ax = plt.subplots(3, 1, figsize=(10, 9), sharex=True)
    for k in ("tri", "saw", "square", "pulse"):
        ax[0].plot(v, [p.scores[k] for p in pts], label=k)
    ax[0].set_ylabel("distance to shape (dB)")
    ax[0].legend()
    ax[1].plot(v, [p.scores["even_odd_db"] for p in pts], color="k")
    ax[1].set_ylabel("even/odd energy (dB)")
    ax[2].plot(v, [p.duty for p in pts], color="k")
    ax[2].set_ylabel("best-fit pulse duty")
    ax[2].set_xlabel("WAVE value (0-16383)")
    for s in stops:
        for a in ax:
            a.axvline(s.value, color="r", alpha=0.3)
    fig.tight_layout()
    fig.savefig(out / "scores.png", dpi=120)
    plt.close(fig)

    fig, ax = plt.subplots(1, len(stops), figsize=(4 * len(stops), 3))
    for a, s in zip(ax, stops):
        x = audio[s.value]
        per = sr / f0
        n = int(per * 3)
        a.plot(np.arange(n) / sr * 1000, x[len(x) // 2:len(x) // 2 + n])
        a.set_title(f"{s.name} @ {s.value}")
        a.set_xlabel("ms")
    fig.tight_layout()
    fig.savefig(out / "stop_waveforms.png", dpi=120)
    plt.close(fig)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="list MIDI outputs and audio inputs, then exit")
    ap.add_argument("--midi", default="Sub 37", help="MIDI output name (substring)")
    ap.add_argument("--audio", default="SSL 12", help="audio input device name (substring)")
    ap.add_argument("--input", type=int, default=1, help="input channel on the interface (1-based)")
    ap.add_argument("--midi-channel", type=int, default=1)
    ap.add_argument("--osc", type=int, choices=(1, 2), default=1)
    ap.add_argument("--note", type=int, default=57, help="MIDI note to hold (57 = A3, 220 Hz)")
    ap.add_argument("--sr", type=int, default=48000)
    ap.add_argument("--coarse-step", type=int, default=128, help="multiple of 128")
    ap.add_argument("--fine", choices=("none", "nrpn"), default="none",
                    help="extra 14-bit pass around saw and square via NRPN (unverified)")
    ap.add_argument("--fine-step", type=int, default=16)
    ap.add_argument("--fine-span", type=int, default=768, help="fine pass covers +/- this around saw and square")
    ap.add_argument("--settle", type=float, default=0.25, help="seconds to wait after each change")
    ap.add_argument("--dur", type=float, default=0.5, help="seconds recorded per step")
    ap.add_argument("--simulate", action="store_true", help="run against a simulated synth")
    ap.add_argument("--out", default="runs/wave")
    args = ap.parse_args(argv)

    if args.list:
        list_devices()
        return 0
    import mido
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    io = Simulated(args.sr, args.osc) if args.simulate else Hardware(args.midi, args.audio, args.input, args.sr)
    ch = args.midi_channel - 1
    f0 = 440 * 2 ** ((args.note - 69) / 12)
    points, audio = {}, {}
    started = dt.datetime.now().isoformat(timespec="seconds")
    try:
        setup(io, ch, args.osc)
        io.send(mido.Message("note_on", channel=ch, note=args.note, velocity=100))
        time.sleep(0.5)

        x, p = measure(io, args, ch, f0, 8192)
        peak = float(np.max(np.abs(x)))
        print(f"level check: peak {peak:.3f}, f0 {p.f0:.2f} Hz (expected {f0:.2f})")
        if peak < 0.01:
            sys.exit("signal too low or missing: check the cable, input channel and gain")
        if peak > 0.95:
            sys.exit("signal is clipping: lower the interface gain or the synth's volume")
        if abs(p.f0 / f0 - 1) > 0.05:
            print("warning: measured pitch is far from the expected note; check octave and tuning")

        step = max(128, args.coarse_step // 128 * 128)
        values = sorted(set(range(0, CC_TOP + 1, step)) | {CC_TOP})
        for i, v in enumerate(values):
            audio[v], points[v] = measure(io, args, ch, f0, v)
            print(f"\rcoarse {i + 1}/{len(values)}", end="", flush=True)
        print()
        spread = max(p.scores["tri"] for p in points.values()) - min(p.scores["tri"] for p in points.values())
        if spread < 1.0:
            sys.exit("WAVE had no audible effect during the sweep (spectrum unchanged). "
                     "Check that the synth responds to CC %d and that no knob was moved."
                     % WAVE_CC[args.osc])
        if args.fine == "nrpn":
            coarse = analysis.find_stops(points.values())
            ref = next(s for s in coarse if s.name == "saw").value
            _, check = measure(io, args, ch, f0, ref, "nrpn")
            diff = analysis.distance(check.a, points[ref].a)
            if diff > 1.0:
                print(f"NRPN check failed ({diff:.1f} dB from the CC recording at {ref}); skipping fine pass")
            else:
                fine = set()
                for s in coarse:
                    if s.name in ("saw", "square"):
                        lo, hi = max(0, s.value - args.fine_span), min(FULL, s.value + args.fine_span)
                        fine.update(range(lo, hi + 1, args.fine_step))
                fine = sorted(fine - set(points))
                for i, v in enumerate(fine):
                    audio[v], points[v] = measure(io, args, ch, f0, v, "nrpn")
                    print(f"\rfine {i + 1}/{len(fine)}", end="", flush=True)
                print()
    finally:
        io.send(mido.Message("note_off", channel=ch, note=args.note))
        cc(io, ch, 123, 0)
        io.close()

    stops = analysis.find_stops(points.values())
    rows = [points[v].row() for v in sorted(points)]
    with (out / "sweep.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    np.savez_compressed(out / "audio.npz", **{str(v): a for v, a in audio.items()}, sr=args.sr)
    f0s = [p.f0 for p in points.values()]
    meta = {
        "started": started, "osc": args.osc, "note": args.note, "expected_f0": round(f0, 3),
        "measured_f0_range": [round(min(f0s), 3), round(max(f0s), 3)],
        "midi": io.midi_desc, "audio": io.audio_desc, "input": args.input, "sr": args.sr,
        "steps": len(points), "coarse_mode": "cc7", "fine_mode": args.fine,
        "stops": [s.__dict__ for s in stops],
        "note_on_stops": "width = span of values within 1 dB of the best score (smaller is sharper)",
    }
    (out / "stops.json").write_text(json.dumps(meta, indent=2) + "\n")
    plots(out, list(points.values()), stops, audio, args.sr, float(np.median(f0s)))
    print("stops:")
    for s in stops:
        print(f"  {s.name:13s} {s.value:6d}  (CC {s.value >> 7:3d}/{s.value & 127:3d})  "
              f"score {s.score}  width {s.width}")
    print(f"pitch drift during run: {min(f0s):.2f} to {max(f0s):.2f} Hz")
    print(f"results in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
