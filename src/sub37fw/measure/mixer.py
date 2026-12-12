"""Where do the Sub 37's mixer levels start to distort?

Holds one note and steps mixer levels (CC 114 OSC 1, 115 SUB, 116 OSC 2,
117 NOISE, 7-bit) with the filter wide open, no resonance and the amp
envelope held, recording interface input 1 at each step. Per step:

  level   fundamental level (dBFS) of each oscillator in the mix
  probe   (probe run) the fixed OSC 2 tone's level change, dB
  shape   change of the harmonic profile (harmonics 2-10 relative to the
          fundamental, dB) from the same source at low level: a linear stage
          keeps the waveform's shape at any level
  imd     (two oscillators) power at the intermodulation products
          m f1 + n f2 (m, n != 0, |m|, |n| <= 4) relative to the two
          fundamentals: a linear mixer produces none

The onset of a sweep is the first level after which `shape` stays above
0.5 dB (or `imd` above -60 dB). NOISE gets the level curve only.

Runs (each a sweep of the mixer level, 65 steps, 45-75 s):

  osc1-tri, osc1-saw, osc1-square   OSC 1 alone (WAVE at the measured stops)
  osc2-saw                          OSC 2 alone
  sub                               SUB alone (square, one octave down)
  noise                             NOISE alone (level only)
  pair                              OSC 1 + OSC 2 triangles, OSC 2 3.5
                                    semitones up, both levels together
  probe                             OSC 1 saw swept with OSC 2 (triangle,
                                    3.5 semitones up) fixed at level 40 as a
                                    probe: a compressing stage turns the
                                    probe down as OSC 1 rises (no need to
                                    know the knob's law); onset at 0.5 dB
  osc1-saw-drive64, -drive127       OSC 1 saw with FILTER DRIVE (CC 18)
  osc1-saw-vol, osc1-tri-vol,       again at lower MASTER VOLUME (CC 7): if
  pair-vol                          the curves do not move, the distortion is
                                    upstream of the VCA and output stage (and
                                    not the interface)
  pair-drive64                      the pair at FILTER DRIVE 64

The pair runs also report the levels where IMD crosses -50, -40 and -30 dB
(the Sub 37's path turns out to be smoothly nonlinear, with no knee).
--followup runs only osc1-tri-vol, pair-vol and pair-drive64.

Also: `--init` finds the level the INIT panel gives OSC 1. It records the
INIT sound, then steps only the OSC 1 level and reports the CC value whose
fundamental matches.

Before running: Sub 37 by USB, its output to interface input 1, gain as for
the other scripts. Hold PANEL/INIT on the synth. Then:

  python -m sub37fw.measure.mixer --preflight
  python -m sub37fw.measure.mixer --out runs/mixer
  python -m sub37fw.measure.mixer --init --out runs/mixer_init
  python -m sub37fw.measure.mixer --simulate --out runs/mixer_sim

--preflight plays the loudest case (OSC 1, OSC 2 and SUB saws at full
level, drive full) for two seconds and reports the input peak: keep it
below -6 dBFS. Nothing is stored on the synth.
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

from .freq import set_nrpn, value_for
from .sweep import SETUP_COMMON, Hardware, cc, list_devices

MIX_CC = {"osc1": 114, "sub": 115, "osc2": 116, "noise": 117}
WAVE_NRPN = {1: 480, 2: 484}
STOPS = {"tri": {1: 384, 2: 384}, "saw": {1: 6240, 2: 6112}, "square": {1: 11368, 2: 11248}}
FREQ_NRPN, OSC2_UP = 487, 3.5          # OSC 2 FREQUENCY, semitones up for the pair
DRIVE_CC, VOLUME_CC = 18, 7
NOTE = 45                              # A2, 110 Hz
LEVELS = list(range(0, 128, 2)) + [127]
SHAPE_DB, IMD_DB = 0.5, -60.0
N_PROFILE = 10


# ---------------------------------------------------------------- analysis

def bh4(n):
    """4-term Blackman-Harris window: sidelobes below -92 dB, so a strong
    harmonic 11 Hz from an intermodulation product (the pair's closest) does
    not leak into it at 1 Hz resolution."""
    k = np.arange(n) / (n - 1)
    return (0.35875 - 0.48829 * np.cos(2 * np.pi * k) + 0.14128 * np.cos(4 * np.pi * k)
            - 0.01168 * np.cos(6 * np.pi * k))


def spectrum(x, sr):
    x = np.asarray(x, float) - np.mean(x)
    w = bh4(len(x))
    mag = np.abs(np.fft.rfft(x * w, 4 * len(x))) / (np.sum(w) / 2)
    return mag, np.fft.rfftfreq(4 * len(x), 1 / sr)


def peak(mag, freqs, f, tol):
    i0, i1 = np.searchsorted(freqs, [f - tol, f + tol])
    i1 = max(i1, i0 + 1)
    k = i0 + int(np.argmax(mag[i0:i1]))
    return float(freqs[k]), float(mag[k])


def db(v):
    return 20 * np.log10(max(v, 1e-9))


def tone(mag, freqs, f_guess, n=N_PROFILE):
    """Refined fundamental and harmonic amplitudes 1..n (linear)."""
    f0, _ = peak(mag, freqs, f_guess, f_guess * 0.03)
    amps = []
    for k in range(1, n + 1):
        fk, a = peak(mag, freqs, k * f0, max(2.0, k * f0 * 0.004))
        if k == 1:
            f0 = fk
        amps.append(a)
    return f0, np.array(amps)


def imd(mag, freqs, f1, f2, a1, a2, m_max=4):
    """Intermodulation power relative to the two fundamentals, dB."""
    nyq = freqs[-1]
    harmonics = [k * f1 for k in range(1, 40)] + [k * f2 for k in range(1, 40)]
    p = 0.0
    seen = set()
    for m in range(-m_max, m_max + 1):
        for n in range(-m_max, m_max + 1):
            if m == 0 or n == 0:
                continue
            f = abs(m * f1 + n * f2)
            if f < 20 or f > nyq * 0.9 or round(f, 1) in seen:
                continue
            if min(abs(f - h) for h in harmonics) < 3.0:
                continue
            seen.add(round(f, 1))
            p += peak(mag, freqs, f, 1.0)[1] ** 2
    return 10 * np.log10(max(p, 1e-18) / (a1 ** 2 + a2 ** 2))


def onset(levels, values, threshold, above=True):
    """First level from which every later value is beyond the threshold."""
    bad = [(v > threshold) if above else (v < threshold) for v in values]
    for i in range(len(levels)):
        if all(bad[i:]) and bad[i]:
            return levels[i]
    return None


# ---------------------------------------------------------------- simulated synth

class SimMixer:
    """Sources into a soft-clipping filter input: tanh(g * sum), with an
    audio-taper level law. For dry runs of the analysis."""

    def __init__(self, sr=48000, seed=0, linear=False):
        self.sr, self.rng, self.linear = sr, np.random.default_rng(seed), linear
        self.cc = {v: 0 for v in MIX_CC.values()}
        self.cc[DRIVE_CC], self.cc[VOLUME_CC] = 0, 100
        self.wave = {1: 6240, 2: 6112}
        self.up = 0.0
        self.nrpn = [0, 0]
        self.t = 0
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
            if n in (480, 484):
                self.wave[1 if n == 480 else 2] = val
            elif n == FREQ_NRPN:
                self.up = OSC2_UP if val != 8192 else 0.0
        else:
            self.cc[c] = v

    def _shape(self, v, f, t):
        """Band-limited (additive) triangle, saw or square: a naive one
        aliases, which would read as intermodulation."""
        out = np.zeros_like(t)
        for k in range(1, int(self.sr / 2 / f)):
            w = 2 * np.pi * k * f * t
            if v < 3000:
                if k % 2:
                    out += (-1) ** ((k - 1) // 2) * np.sin(w) * 8 / (np.pi * k) ** 2
            elif v < 9000:
                out += -2 / np.pi * (-1) ** k * np.sin(w) / k
            elif k % 2:
                out += 4 / np.pi * np.sin(w) / k
        return out

    def record(self, n):
        t = (self.t + np.arange(n)) / self.sr
        self.t += n
        f1 = 110.0
        f2 = f1 * 2 ** (self.up / 12) if self.up else f1 * 1.0007
        law = lambda c: (c / 127) ** 2.5
        s = (law(self.cc[114]) * self._shape(self.wave[1], f1, t)
             + law(self.cc[116]) * self._shape(self.wave[2], f2, t)
             + law(self.cc[115]) * self._shape(11368, f1 / 2, t)
             + law(self.cc[117]) * self.rng.standard_normal(n) * 0.5)
        g = 1.2 * (1 + 3 * self.cc[DRIVE_CC] / 127)
        y = (g * s / 4 if self.linear else np.tanh(g * s)) * 0.25 * (self.cc[VOLUME_CC] / 100)
        return (y + 1e-4 * self.rng.standard_normal(n)).astype(np.float32)

    def close(self):
        pass


# ---------------------------------------------------------------- runs

def note(io, ch, on):
    import mido
    io.send(mido.Message("note_on" if on else "note_off", channel=ch, note=NOTE, velocity=100 if on else 0))


def base(io, ch):
    for num, val in SETUP_COMMON:
        cc(io, ch, num, val)
    for c in MIX_CC.values():
        cc(io, ch, c, 0)
    cc(io, ch, DRIVE_CC, 0)


RUNS = {
    "osc1-tri": {"sources": ["osc1"], "wave": "tri"},
    "osc1-saw": {"sources": ["osc1"], "wave": "saw"},
    "osc1-square": {"sources": ["osc1"], "wave": "square"},
    "osc2-saw": {"sources": ["osc2"], "wave": "saw"},
    "sub": {"sources": ["sub"], "wave": "saw"},
    "noise": {"sources": ["noise"], "wave": "saw"},
    "pair": {"sources": ["osc1", "osc2"], "wave": "tri", "pair": True, "dur": 1.0},
    "probe": {"sources": ["osc1"], "wave": "saw", "pair": True, "probe": 40, "dur": 1.0},
    "osc1-saw-drive64": {"sources": ["osc1"], "wave": "saw", "drive": 64},
    "osc1-saw-drive127": {"sources": ["osc1"], "wave": "saw", "drive": 127},
    "osc1-saw-vol": {"sources": ["osc1"], "wave": "saw", "volume": 64},
    "osc1-tri-vol": {"sources": ["osc1"], "wave": "tri", "volume": 64},
    "pair-vol": {"sources": ["osc1", "osc2"], "wave": "tri", "pair": True, "dur": 1.0, "volume": 64},
    "pair-drive64": {"sources": ["osc1", "osc2"], "wave": "tri", "pair": True, "dur": 1.0, "drive": 64},
}
FOLLOWUP = "osc1-tri-vol,pair-vol,pair-drive64"
IMD_CONTOURS = (-50.0, -40.0, -30.0)


def configure(io, ch, run):
    base(io, ch)
    for o in (1, 2):
        set_nrpn(io, ch, WAVE_NRPN[o], STOPS[run["wave"]][o])
    set_nrpn(io, ch, FREQ_NRPN, value_for(OSC2_UP) if run.get("pair") else 8192)
    if "probe" in run:                 # OSC 2 as a fixed small probe tone
        set_nrpn(io, ch, WAVE_NRPN[2], STOPS["tri"][2])
        cc(io, ch, MIX_CC["osc2"], run["probe"])
    cc(io, ch, DRIVE_CC, run.get("drive", 0))
    if "volume" in run:
        cc(io, ch, VOLUME_CC, run["volume"])


def capture(io, args, dur=None):
    time.sleep(args.settle)
    return io.record(int((dur or args.dur) * args.sr))


def analyse_step(x, sr, run):
    mag, freqs = spectrum(x, sr)
    rms = float(np.sqrt(np.mean((x - np.mean(x)) ** 2)))
    row = {"rms_db": round(db(rms), 2), "peak_db": round(db(float(np.max(np.abs(x)))), 2)}
    src = run["sources"]
    if src == ["noise"]:
        return row, None
    f_guess = 110.0 / 2 if src == ["sub"] else 110.0
    f1, a = tone(mag, freqs, f_guess)
    row.update(f1=round(f1, 3), h1_db=round(db(a[0]), 2))
    profile = np.array([db(a[k] / a[0]) for k in range(1, N_PROFILE)])
    if run.get("pair"):
        f2, b = tone(mag, freqs, 110.0 * 2 ** (OSC2_UP / 12))
        row.update(f2=round(f2, 3), h1b_db=round(db(b[0]), 2),
                   imd_db=round(imd(mag, freqs, f1, f2, a[0], b[0]), 2))
    return row, profile


def sound_check(io, args, ch, run, tries=3):
    """Make sure the held note sounds before sweeping: one follow-up run
    (2026-12-12, pair-vol) recorded only the input's noise floor (-110 dBFS
    RMS) at every step, a note that never started. Plays the sources at level
    64; if the recording stays near the floor, sends the note again."""
    for k in range(tries):
        for s in run["sources"]:
            cc(io, ch, MIX_CC[s], 64)
        x = capture(io, args)
        rms = db(float(np.sqrt(np.mean((x - np.mean(x)) ** 2))))
        if rms > -80:
            return
        note(io, ch, False)
        time.sleep(0.2)
        note(io, ch, True)
    raise SystemExit(f"no sound from the synth (input RMS {rms:.1f} dBFS after {tries} tries): "
                     "check MIDI (USB), MASTER VOLUME and the audio cable, then run again")


def sweep(io, args, name, run, out):
    ch = args.midi_channel - 1
    configure(io, ch, run)
    note(io, ch, True)
    rows, profiles = [], []
    try:
        sound_check(io, args, ch, run)
        for lv in LEVELS:
            for s in run["sources"]:
                cc(io, ch, MIX_CC[s], lv)
            x = capture(io, args, run.get("dur"))
            row, prof = analyse_step(x, args.sr, run)
            row["level"] = lv
            rows.append(row)
            profiles.append(prof)
    finally:
        note(io, ch, False)
        if "volume" in run:
            cc(io, ch, VOLUME_CC, 100)
    if profiles[0] is not None:
        # Reference shape: the first steps within 30 dB of the loudest
        # fundamental (well above the noise floor, still far below the top);
        # only harmonics within 40 dB of the fundamental there take part (a
        # triangle's or square's missing harmonics are noise in dB).
        top = max(r["h1_db"] for r in rows)
        ok = [i for i, r in enumerate(rows) if r["h1_db"] >= top - 30]
        ref = np.mean([profiles[i] for i in ok[:3]], axis=0)
        use = ref > -40
        for r, p in zip(rows, profiles):
            r["shape_db"] = (round(float(np.max(np.abs(p[use] - ref[use]))), 2)
                             if r["h1_db"] >= top - 30 else None)
    summary = {"run": name, **run}
    lv = [r["level"] for r in rows]
    if profiles[0] is not None:
        sh = [r["shape_db"] if r["shape_db"] is not None else 0.0 for r in rows]
        summary["onset_shape"] = onset(lv, sh, SHAPE_DB)
    if "probe" in run:
        quiet = [r["h1b_db"] for r in rows[:4]]
        for r in rows:
            r["probe_db"] = round(r["h1b_db"] - float(np.mean(quiet)), 2)
        summary["onset_probe"] = onset(lv, [-r["probe_db"] for r in rows], 0.5)
    if run.get("pair"):
        top = max(r["h1_db"] for r in rows)
        summary["onset_imd"] = onset(lv, [r["imd_db"] if r["h1_db"] >= top - 40 else -200 for r in rows], IMD_DB)
        # the path is smoothly nonlinear (no knee): the levels where IMD
        # crosses fixed amounts say more than one onset
        summary["imd_levels"] = {f"{c:g}": onset(lv, [r["imd_db"] if r["h1_db"] >= top - 40 else -200
                                                    for r in rows], c) for c in IMD_CONTOURS}
    with open(out / f"{name}.csv", "w", newline="") as f:
        keys = sorted({k for r in rows for k in r}, key=lambda k: (k != "level", k))
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    return rows, summary


def plot(out, results):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return
    fig, ax = plt.subplots(3, 1, figsize=(9, 10), sharex=True)
    for name, (rows, _) in results.items():
        lv = [r["level"] for r in rows]
        y = [r.get("h1_db", r["rms_db"]) for r in rows]
        ax[0].plot(lv, y, label=name)
        if "shape_db" in rows[0]:
            ax[1].plot(lv, [r["shape_db"] if r["shape_db"] is not None else np.nan for r in rows], label=name)
        if "imd_db" in rows[0]:
            ax[2].plot(lv, [r["imd_db"] for r in rows], label=name)
        if "probe_db" in rows[0]:
            ax[1].plot(lv, [-r["probe_db"] for r in rows], "--", label=name + " (probe drop)")
    ax[0].set_ylabel("fundamental (noise: RMS), dBFS")
    ax[1].set_ylabel("shape change / probe drop, dB")
    ax[1].axhline(SHAPE_DB, color="k", lw=0.5)
    ax[2].set_ylabel("IMD, dB re fundamentals")
    ax[2].axhline(IMD_DB, color="k", lw=0.5)
    ax[2].set_xlabel("mixer level (CC value)")
    for a in ax:
        a.grid(alpha=0.3)
    ax[0].legend(fontsize=7, ncol=2)
    fig.tight_layout()
    fig.savefig(out / "mixer.png", dpi=120)


def preflight(io, args):
    ch = args.midi_channel - 1
    configure(io, ch, {"sources": [], "wave": "saw", "drive": 127})
    for s in ("osc1", "osc2", "sub"):
        cc(io, ch, MIX_CC[s], 127)
    note(io, ch, True)
    try:
        x = capture(io, argparse.Namespace(settle=0.3, dur=2.0, sr=args.sr))
    finally:
        note(io, ch, False)
        for s in MIX_CC:
            cc(io, ch, MIX_CC[s], 0)
    p = db(float(np.max(np.abs(x))))
    print(f"loudest case: input peak {p:.1f} dBFS "
          + ("(ok)" if p < -6 else "(too hot: lower the interface gain and run --preflight again)"))
    return 0 if p < -6 else 1


def init_level(io, args, out):
    ch = args.midi_channel - 1
    input("Hold PANEL/INIT on the synth, then press Enter here.")
    note(io, ch, True)
    try:
        ref_early = capture(io, args)              # as the first run took it
        time.sleep(2.0)                            # past any INIT attack and decay
        ref = capture(io, args)
        mag, freqs = spectrum(ref_early, args.sr)
        early = db(tone(mag, freqs, 110.0)[1][0])
        mag, freqs = spectrum(ref, args.sr)
        _, a = tone(mag, freqs, 110.0)
        target = db(a[0])
        rows = []
        for lv in range(0, 128):
            cc(io, ch, MIX_CC["osc1"], lv)
            mag, freqs = spectrum(capture(io, args), args.sr)
            rows.append((lv, db(tone(mag, freqs, 110.0)[1][0])))
    finally:
        note(io, ch, False)
    lv, h = np.array([r[0] for r in rows]), np.array([r[1] for r in rows])
    i = int(np.argmin(np.abs(h - target)))
    j = i + 1 if (i + 1 < len(h) and (h[i] - target) * (h[i + 1] - target) <= 0) else i - 1
    est = float(lv[i]) if j < 0 or h[j] == h[i] else float(lv[i] + (target - h[i]) * (lv[j] - lv[i]) / (h[j] - h[i]))
    res = {"init_h1_db": round(target, 2), "init_h1_db_at_0.15s": round(early, 2), "osc1_level_cc": round(est, 1),
           "osc1_level_14bit": round(est / 127 * 16383), "curve": rows}
    (out / "init.json").write_text(json.dumps(res, indent=1) + "\n")
    print(f"INIT: fundamental {early:.1f} dBFS at 0.15 s, {target:.1f} dBFS after 2.5 s; the latter matched by OSC 1 level CC {est:.1f} "
          f"(about {est / 127 * 100:.0f}% of the knob)")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--preflight", action="store_true")
    ap.add_argument("--init", action="store_true")
    ap.add_argument("--simulate", action="store_true")
    ap.add_argument("--followup", action="store_true", help="only " + FOLLOWUP)
    ap.add_argument("--runs", default=",".join(RUNS), help="comma-separated subset of: " + ", ".join(RUNS))
    ap.add_argument("--midi", default="Sub 37")
    ap.add_argument("--audio", default="SSL 12")
    ap.add_argument("--input", type=int, default=1)
    ap.add_argument("--midi-channel", type=int, default=1)
    ap.add_argument("--dur", type=float, default=0.5)
    ap.add_argument("--settle", type=float, default=0.15)
    ap.add_argument("--sr", type=int, default=48000)
    ap.add_argument("--out", default="runs/mixer")
    args = ap.parse_args(argv)
    if args.list:
        list_devices()
        return 0
    io = SimMixer(args.sr) if args.simulate else Hardware(args.midi, args.audio, args.input, args.sr)
    try:
        if args.preflight:
            return preflight(io, args)
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        if args.init:
            return init_level(io, args, out)
        names = [n for n in (FOLLOWUP if args.followup else args.runs).split(",") if n]
        t0 = time.time()
        results = {}
        for name in names:
            print(f"{name} ...", end="", flush=True)
            results[name] = sweep(io, args, name, RUNS[name], out)
            s = results[name][1]
            print(" onset: " + ", ".join(f"{k[6:]} {v}" for k, v in s.items() if k.startswith("onset_"))
                  + (f"; IMD -50/-40/-30 dB at {'/'.join(str(v) for v in s['imd_levels'].values())}"
                     if "imd_levels" in s else ""))
        summary = {"date": dt.datetime.now().isoformat(timespec="seconds"), "midi": io.midi_desc,
                   "audio": io.audio_desc, "note": NOTE, "levels": LEVELS,
                   "thresholds": {"shape_db": SHAPE_DB, "imd_db": IMD_DB},
                   "runs": [r[1] for r in results.values()], "seconds": round(time.time() - t0)}
        (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
        plot(out, results)
        print(f"wrote {out}/summary.json, CSVs and mixer.png ({summary['seconds']} s)")
    finally:
        io.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
