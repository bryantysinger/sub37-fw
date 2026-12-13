# Resonance, level loss and DRIVE

Measured on one Subsequent 37 (firmware 1.2.0) on 2026-12-12 with
`sub37fw.measure.resonance`. Setup as for the mixer runs
([mixer-levels.md](mixer-levels.md)): a held A2, OSC 1 saw at INIT's level
(CC 32), amp envelope held, interface input 1. RESONANCE is CC 21, DRIVE
CC 18, CUTOFF NRPN 499, SLOPE NRPN 502. Each slope was swept with the
cutoff fully open and at about 2 kHz (NRPN value 11138). Runs are in
`measurements/2026-12-12/resonance`.

This was done to understand the level change, not for a mod: tying DRIVE
to RESONANCE automatically was judged more confusing than useful.

## Summary

- **Resonance costs passband level, the same for every slope.** At 110 Hz,
  cutoff open: 11.1 dB down at RESONANCE 64, 17.0 to 17.3 dB down at 127.
  With the cutoff near 2 kHz the loss is about 0.5 dB more (19.1 dB at full
  for 6 dB/oct, 17.9 dB for 24 dB/oct).
- **It follows ladder theory up to self-oscillation.** A four-pole ladder
  with feedback k has DC gain 1/(1+k) and oscillates at k = 4, which is
  14.0 dB down. The measured loss where the filter starts to sing is 13.7 to
  13.9 dB. Past that the loss keeps growing as the oscillation takes over
  the stage's headroom.
- **DRIVE adds up to 13.9 dB**, almost linearly in dB (about 0.09 dB per
  step at the bottom, 0.14 at the top), and stays clean at INIT's mixer
  level: the waveform's shape changes by under 0.4 dB even at full DRIVE.
- **So full DRIVE exactly offsets the resonance loss up to the point of
  self-oscillation**, and not beyond. That looks designed.
- **SLOPE** measured 5.1, 10.5, 15.6 and 17.9 dB/oct (nominal 6/12/18/24):
  the saw's harmonics above 2 kHz with the cutoff near 1 kHz, against the
  same harmonics with it open. The steeper slopes are still curving within
  an octave or two of the cutoff, so they read low.

## DRIVE that restores the level

Cutoff open (the 2 kHz column needs about 3 to 5 more):

| RESONANCE | Loss (dB) | DRIVE |
|---|---|---|
| 16 | 4.1 | 45 |
| 32 | 7.1 | 75 |
| 48 | 9.3 | 94 |
| 64 | 11.1 | 107 |
| 80 | 12.6 | 117 |
| ~94 | 13.9 | 127 |

Rule of thumb: DRIVE about 40 above RESONANCE through the middle of the range,
converging to both at full near the singing point. Above that no DRIVE
setting restores the passband.

## Where it starts to sing

Judged from the jump in total level over the note's own fundamental:

| Cutoff | Onset (RESONANCE) |
|---|---|
| open | 96 (all slopes) |
| ~2 kHz | 90 (all slopes) |

With the cutoff at 2 kHz the level also rises gradually from about 76, as
the resonant peak lifts the saw's harmonics near 2 kHz; that is emphasis,
not oscillation. The run's own `sings_from` field in `summary.json` is wrong
(0 to 32): it masked harmonics at 110.0 Hz while OSC 1 played 110.5 Hz, so
the upper harmonics fell outside the mask. The script now measures the
pitch first; the onsets above are read from the level jump instead.

## Method notes

- Passband loss is the fundamental's level against RESONANCE 0 at the same
  cutoff and slope; the 110 Hz note sits well below both cutoffs.
- SLOPE takes the plain index over NRPN (0-3), not a value scaled to
  0-16383 (see notes.md, "Settings with few values").
- DRIVE gain and shape were measured at RESONANCE 0, cutoff open.
