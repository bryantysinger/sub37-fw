"""How much level does RESONANCE take away, and how much DRIVE gives it back?

For understanding, not a mod. One held A2 (110 Hz) from OSC 1 (saw, mixer
level 32, the INIT level, clean by docs/mixer-levels.md), filter key
tracking and envelope off, recording interface input 1.

  slopes     a check that FILTER SLOPE is set as intended: at a low cutoff
             (14-bit 9565, about 1 kHz) the harmonics above it fall by the
             slope's dB per octave against the open filter
  res        RESONANCE (CC 21) 0..127 at DRIVE 0, for each SLOPE (NRPN
             502), with the cutoff wide open (16383) and at about 2 kHz
             (11138): the 110 Hz fundamental, far below cutoff, shows the
             passband loss; energy away from the note's harmonics shows the
             filter starting to sing (with the cutoff open it sings out of
             the audio band)
  drive      DRIVE (CC 18) 0..127 at RESONANCE 0, cutoff open: the
             fundamental's gain and the waveform's shape change

From these: for every RESONANCE value, the DRIVE that restores the
fundamental's level (`compensation` in summary.json), or none when even full
DRIVE falls short. DRIVE also distorts, so this is the DRIVE that matches
the level, not the sound.

Before running: Sub 37 by USB (MIDI on USB), output to input 1, gain as for
the mixer runs, warmed up. Hold PANEL/INIT. The singing filter is loud:

  python -m sub37fw.measure.resonance --preflight
  python -m sub37fw.measure.resonance --out measurements/2026-12-12/resonance
  python -m sub37fw.measure.resonance --simulate --out runs/res_sim

About 8 minutes. Nothing is stored on the synth.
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

from .freq import estimate_f0, set_nrpn
from .mixer import MIX_CC, STOPS, WAVE_NRPN, base, db, note, spectrum, tone
from .sweep import Hardware, cc, list_devices

RES_CC, DRIVE_CC = 21, 18
CUTOFF_NRPN, SLOPE_NRPN = 499, 502
OPEN, MID, LOW = 16383, 11138, 9565     # cutoff: wide open, about 2 kHz, about 1 kHz
SLOPES = {0: 6, 1: 12, 2: 18, 3: 24}    # FILTER SLOPE index: dB per octave
LEVEL = 32
F0 = 110.0
STEPS = list(range(0, 128, 2)) + [127]


# ---------------------------------------------------------------- analysis

def nonharmonic_db(mag, freqs, f0):
    """Power away from the note's harmonics, relative to the total, dB."""
    keep = freqs > 30
    width = 5 * 4 * freqs[1]               # the window's main lobe (4x zero padding)
    near = np.abs(((freqs + f0 / 2) % f0) - f0 / 2) < width
    tot = np.sum(mag[keep] ** 2)
    off = np.sum(mag[keep & ~near] ** 2)
    return 10 * np.log10(max(off, 1e-20) / max(tot, 1e-20))


def rolloff(open_amps, low_amps, f0, fc):
    """dB per octave of the filtered/open harmonic ratio above 2 x cutoff."""
    k = np.arange(1, len(open_amps) + 1)
    f = k * f0
    use = (f > 2 * fc) & (open_amps > 1e-6) & (low_amps > 1e-9)
    if use.sum() < 3:
        return None
    att = 20 * np.log10(low_amps[use] / open_amps[use])
    return float(np.polyfit(np.log2(f[use]), att, 1)[0])


def compensation(res_rows, drive_rows):
    """For each resonance step, the DRIVE whose level gain matches the loss."""
    g0 = drive_rows[0]["h1_db"]
    gains = [(r["drive"], r["h1_db"] - g0) for r in drive_rows]
    out = []
    r0 = res_rows[0]["h1_db"]
    for r in res_rows:
        loss = r0 - r["h1_db"]
        d = None
        for (da, ga), (db_, gb) in zip(gains, gains[1:]):
            if ga <= loss <= gb and gb > ga:
                d = round(da + (loss - ga) * (db_ - da) / (gb - ga), 1)
                break
        if loss <= 0:
            d = 0.0
        out.append({"resonance": r["resonance"], "loss_db": round(loss, 2), "drive": d})
    return out


# ---------------------------------------------------------------- simulated synth

class SimFilter:
    """Additive saw through a resonant low-pass: H = G^n / (1 + k G^4),
    G = 1 / (1 + j f / fc), k = 4 r (sings near r = 1, then levels off);
    DRIVE a gain into tanh before it. For dry runs only."""

    def __init__(self, sr=48000, seed=0):
        self.sr, self.rng = sr, np.random.default_rng(seed)
        self.res = self.drive = 0
        self.cutoff, self.slope = OPEN, 3
        self.nrpn, self._msb, self.t = [0, 0], 0, 0
        self.midi_desc = self.audio_desc = "simulated"

    def send(self, msg):
        if msg.type != "control_change":
            return
        c, v = msg.control, msg.value
        if c == 99:
            self.nrpn[0] = v
        elif c == 98:
            self.nrpn[1] = v
        elif c == 6:
            self._msb = v
        elif c == 38:
            n, val = self.nrpn[0] << 7 | self.nrpn[1], self._msb << 7 | v
            if n == CUTOFF_NRPN:
                self.cutoff = val
            elif n == SLOPE_NRPN:
                self.slope = min(3, val * 4 // 16384)
        elif c == RES_CC:
            self.res = v
        elif c == DRIVE_CC:
            self.drive = v

    def record(self, n):
        t = (self.t + np.arange(n)) / self.sr
        self.t += n
        fc = 20 * 2 ** (self.cutoff / 16384 * 10.3)
        k = 3.9 * self.res / 127
        order = self.slope + 1
        g = 1 + 4 * self.drive / 127
        x = np.zeros(n)
        for h in range(1, int(self.sr / 2 / F0)):
            f = h * F0
            G = 1 / (1 + 1j * f / fc)
            H = G ** order / (1 + k * G ** 4)
            x += np.abs(H) * np.sin(2 * np.pi * f * t + np.angle(H)) / h
        y = np.tanh(0.15 * g * x) * 0.5
        return (y + 1e-4 * self.rng.standard_normal(n)).astype(np.float32)

    def close(self):
        pass


# ---------------------------------------------------------------- runs

def setup(io, ch):
    base(io, ch)
    set_nrpn(io, ch, WAVE_NRPN[1], STOPS["saw"][1])
    cc(io, ch, MIX_CC["osc1"], LEVEL)


def capture(io, args, dur=None):
    time.sleep(args.settle)
    return io.record(int((dur or args.dur) * args.sr))


def amps(x, sr, n=60):
    mag, freqs = spectrum(x, sr)
    f0, a = tone(mag, freqs, F0, n)
    return mag, freqs, a


def set_slope(io, ch, s, raw):
    set_nrpn(io, ch, SLOPE_NRPN, s if raw else s * 4096 + 2048)


def slope_check(io, args, ch, raw):
    out = {}
    cc(io, ch, RES_CC, 0)
    for s in SLOPES:
        set_slope(io, ch, s, raw)
        set_nrpn(io, ch, CUTOFF_NRPN, OPEN)
        _, _, a_open = amps(capture(io, args, 1.0), args.sr)
        set_nrpn(io, ch, CUTOFF_NRPN, LOW)
        _, _, a_low = amps(capture(io, args, 1.0), args.sr)
        r = rolloff(a_open, a_low, F0, 1000.0)
        out[s] = None if r is None else round(r, 1)
    return out


def res_sweep(io, args, ch, slope, cutoff, raw):
    set_slope(io, ch, slope, raw)
    set_nrpn(io, ch, CUTOFF_NRPN, cutoff)
    cc(io, ch, DRIVE_CC, 0)
    rows = []
    for r in STEPS:
        cc(io, ch, RES_CC, r)
        x = capture(io, args)
        mag, freqs = spectrum(x, args.sr)
        _, a = tone(mag, freqs, F0, 10)
        f0 = estimate_f0(x, args.sr, F0 * 0.95, F0 * 1.05)
        # the note's own harmonics must be masked at the measured pitch: OSC 1
        # plays 110.5 Hz, and at 110 the 20th harmonic sits outside the mask
        rows.append({"resonance": r, "f0": round(f0, 2), "h1_db": round(db(a[0]), 2),
                     "rms_db": round(db(float(np.sqrt(np.mean((x - x.mean()) ** 2)))), 2),
                     "sing_db": round(nonharmonic_db(mag, freqs, f0), 2)})
    cc(io, ch, RES_CC, 0)
    return rows


def drive_sweep(io, args, ch, raw):
    set_slope(io, ch, 3, raw)
    set_nrpn(io, ch, CUTOFF_NRPN, OPEN)
    cc(io, ch, RES_CC, 0)
    rows, profs = [], []
    for d in STEPS:
        cc(io, ch, DRIVE_CC, d)
        _, _, a = amps(capture(io, args), args.sr, 10)
        rows.append({"drive": d, "h1_db": round(db(a[0]), 2)})
        profs.append(np.array([db(a[k] / a[0]) for k in range(1, 10)]))
    cc(io, ch, DRIVE_CC, 0)
    ref, use = profs[0], profs[0] > -40
    for r, p in zip(rows, profs):
        r["shape_db"] = round(float(np.max(np.abs(p[use] - ref[use]))), 2)
    return rows


def onset_sing(rows, thr=-20.0):
    for r in rows:
        if r["sing_db"] > thr:
            return r["resonance"]
    return None


def write_csv(path, rows):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def plot(out, res, drive, comp):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return
    fig, ax = plt.subplots(3, 1, figsize=(9, 10))
    for (slope, cut), rows in res.items():
        r0 = rows[0]["h1_db"]
        ax[0].plot([r["resonance"] for r in rows], [r["h1_db"] - r0 for r in rows],
                   ls="-" if cut == OPEN else "--", label=f"{SLOPES[slope]} dB/oct, cutoff {'open' if cut == OPEN else '~2 kHz'}")
    ax[0].set_ylabel("110 Hz level vs RESONANCE 0, dB")
    ax[0].set_xlabel("RESONANCE (CC)")
    ax[0].legend(fontsize=7)
    d0 = drive[0]["h1_db"]
    ax[1].plot([r["drive"] for r in drive], [r["h1_db"] - d0 for r in drive], label="level gain")
    ax[1].plot([r["drive"] for r in drive], [r["shape_db"] for r in drive], label="shape change")
    ax[1].set_xlabel("DRIVE (CC)")
    ax[1].set_ylabel("dB")
    ax[1].legend(fontsize=7)
    for (slope, cut), rows in comp.items():
        ax[2].plot([r["resonance"] for r in rows], [np.nan if r["drive"] is None else r["drive"] for r in rows],
                   ls="-" if cut == OPEN else "--", label=f"{SLOPES[slope]} dB/oct, {'open' if cut == OPEN else '~2 kHz'}")
    ax[2].set_xlabel("RESONANCE (CC)")
    ax[2].set_ylabel("DRIVE that restores the level")
    ax[2].legend(fontsize=7)
    for a in ax:
        a.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(out / "resonance.png", dpi=120)


def preflight(io, args, ch):
    setup(io, ch)
    set_slope(io, ch, 3, False)
    set_nrpn(io, ch, CUTOFF_NRPN, MID)
    cc(io, ch, RES_CC, 127)
    cc(io, ch, DRIVE_CC, 127)
    note(io, ch, True)
    try:
        x = capture(io, args, 2.0)
    finally:
        note(io, ch, False)
        cc(io, ch, RES_CC, 0)
        cc(io, ch, DRIVE_CC, 0)
    p = db(float(np.max(np.abs(x))))
    print(f"loudest case (resonance and drive full, cutoff ~2 kHz): input peak {p:.1f} dBFS "
          + ("(ok)" if p < -6 else "(too hot: lower the interface gain and run --preflight again)"))
    return 0 if p < -6 else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--preflight", action="store_true")
    ap.add_argument("--simulate", action="store_true")
    ap.add_argument("--midi", default="Sub 37")
    ap.add_argument("--audio", default="SSL 12")
    ap.add_argument("--input", type=int, default=1)
    ap.add_argument("--midi-channel", type=int, default=1)
    ap.add_argument("--dur", type=float, default=0.5)
    ap.add_argument("--settle", type=float, default=0.2)
    ap.add_argument("--sr", type=int, default=48000)
    ap.add_argument("--out", default="runs/resonance")
    args = ap.parse_args(argv)
    if args.list:
        list_devices()
        return 0
    io = SimFilter(args.sr) if args.simulate else Hardware(args.midi, args.audio, args.input, args.sr)
    ch = args.midi_channel - 1
    try:
        if args.preflight:
            return preflight(io, args, ch)
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        setup(io, ch)
        note(io, ch, True)
        try:
            x = capture(io, args)
            if db(float(np.sqrt(np.mean((x - x.mean()) ** 2)))) < -80:
                raise SystemExit("no sound from the synth: check MIDI (USB), MASTER VOLUME and the cable")
            # FILTER SLOPE over NRPN: 14-bit value scaled to the 4 settings, or the raw index;
            # the rolloff says which the firmware takes
            raw = False
            slopes = slope_check(io, args, ch, raw)
            ok = all(v is not None for v in slopes.values()) and slopes[3] < slopes[0] - 9
            if not ok:
                raw = True
                slopes = slope_check(io, args, ch, raw)
                ok = all(v is not None for v in slopes.values()) and slopes[3] < slopes[0] - 9
            print("slope check, dB/octave above cutoff: "
                  + ", ".join(f"{SLOPES[s]}: {v}" for s, v in slopes.items())
                  + ("" if ok else "  (SLOPE did not change: the slope results below are all one slope)"))
            res = {}
            for s in SLOPES:
                for cut in (OPEN, MID):
                    print(f"resonance, {SLOPES[s]} dB/oct, cutoff {'open' if cut == OPEN else '~2 kHz'} ...",
                          end="", flush=True)
                    rows = res_sweep(io, args, ch, s, cut, raw)
                    res[(s, cut)] = rows
                    write_csv(out / f"res_{SLOPES[s]}db_{'open' if cut == OPEN else '2k'}.csv", rows)
                    print(f" loss at full {rows[0]['h1_db'] - rows[-1]['h1_db']:.1f} dB, sings from {onset_sing(rows)}")
            print("drive ...", end="", flush=True)
            drive = drive_sweep(io, args, ch, raw)
            write_csv(out / "drive.csv", drive)
            print(f" gain at full {drive[-1]['h1_db'] - drive[0]['h1_db']:.1f} dB")
        finally:
            note(io, ch, False)
        comp = {k: compensation(v, drive) for k, v in res.items()}
        summary = {
            "date": dt.datetime.now().isoformat(timespec="seconds"), "midi": io.midi_desc,
            "audio": io.audio_desc, "note_hz": F0, "osc1_level": LEVEL,
            "slope_nrpn": "raw index" if raw else "scaled", "slope_rolloff_db_per_oct": slopes,
            "slope_ok": ok,
            "res": [{"slope_db": SLOPES[s], "cutoff": cut,
                     "loss_full_db": round(rows[0]["h1_db"] - rows[-1]["h1_db"], 2),
                     "loss_half_db": round(rows[0]["h1_db"] - rows[len(rows) // 2]["h1_db"], 2),
                     "sings_from": onset_sing(rows)} for (s, cut), rows in res.items()],
            "drive_gain_full_db": round(drive[-1]["h1_db"] - drive[0]["h1_db"], 2),
            "compensation": {f"{SLOPES[s]}db_{'open' if cut == OPEN else '2k'}": c[::8] + ([c[-1]] if (len(c) - 1) % 8 else [])
                             for (s, cut), c in comp.items()},
            "seconds": round(time.time() - t0),
        }
        (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
        plot(out, res, drive, comp)
        print(f"wrote {out}/summary.json, CSVs and resonance.png ({summary['seconds']} s)")
    finally:
        io.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
