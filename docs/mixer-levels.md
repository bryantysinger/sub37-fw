# Mixer levels and distortion

Measured on one Subsequent 37 (firmware 1.2.0) on 2026-12-12 with
`sub37fw.measure.mixer`. Setup: a held A2 (110 Hz), filter fully open, no
resonance, amp envelope held, interface input 1 (SSL 12), mixer levels sent
as 7-bit CC (114 OSC 1, 115 SUB, 116 OSC 2, 117 NOISE). Runs are in
`measurements/2026-12-12/mixer*` (CSV and JSON).

## Summary

- **No knee.** The path from the mixer through the filter is gently
  nonlinear at every level. Distortion grows smoothly with level; there is no
  point where it suddenly starts. "Where it distorts" is a question of how
  much distortion counts.
- **It happens before the VCA.** At a lower MASTER VOLUME (about 4.4 dB
  less output) the triangle's shape change and the pair's intermodulation are
  unchanged, so the distortion is in the mixer/filter part of the path, not
  the VCA, the output stage or the interface.
- **Mostly third order.** In the upper half of the range the intermodulation
  between two oscillators rises about 2.2 dB per dB of level, the signature
  of a symmetric (tanh-like) nonlinearity, as in the ladder's input stage.
  At low levels it rises about 1 dB per dB: a small second-order part too.
- **DRIVE is the main lever.** DRIVE 64 moves the distortion down by 15 to
  30 mixer steps; full DRIVE overdrives a single saw from about CC 36.
- **INIT sets OSC 1 to CC 32** of 127 (25%, about 2.5 on the knob), matched
  by level against the INIT sound, the same at 0.15 s and 2.5 s into the note.

## The knob's law

The fundamental rises 7.1 to 7.4 dB each time the CC value doubles (16 to
32, 32 to 64, 64 to 127): amplitude goes roughly as CC^1.2, close to linear
in the knob, not an audio taper. Below CC 4 it drops into the noise floor.

## Intermodulation, two triangles at the same level

OSC 1 and OSC 2 triangles, OSC 2 3.5 semitones up (135 Hz), both levels
stepped together. IMD is the power at m f1 + n f2 (m, n non-zero, up to 4)
relative to the two fundamentals: a linear mixer gives none.

| IMD | CC (each) | at DRIVE 64 | at lower volume |
|---|---|---|---|
| -50 dB (0.3%) | 24 | 20 | 30 |
| -40 dB (1%) | 52 | 36 | 54 |
| -30 dB (3%) | 86 | 58 | 88 |

At full level both oscillators give -21 dB, at either volume. (The -50 dB
crossing at lower volume is later because the measurement floor is nearer
when the output is quieter.)

## One source

| Run | Change of waveform shape (harmonics 2-10) |
|---|---|
| OSC 1 triangle | 0.1 dB at CC 40, 0.5 dB at 74-76, 2.5 dB at 127 (same at lower volume) |
| OSC 1 square | 0.5 dB at 118 (a square hardly changes shape when clipped) |
| OSC 1 / OSC 2 saw, SUB | under 0.5 dB to 127 (a saw is so rich in harmonics that mild distortion hardly shows; not cleaner) |
| OSC 1 saw, DRIVE 64 | 0.5 dB at 96 |
| OSC 1 saw, DRIVE 127 | 0.5 dB at 36, heavy clipping above about 90 |

Probe: with OSC 2 held as a small triangle at level 40, raising OSC 1's saw
turns the probe down: 0.1 dB at CC 58, 0.5 dB at 108, 0.8 dB at 127. That is
gain compression of the shared stage, without needing the knob's law.

## Practical reading

For a clean sound, keep the sum of the sources modest: one source up to
about CC 70 changes the waveform by under half a dB, and two at CC 52 give
about 1% intermodulation. INIT's CC 32 is well inside the clean range.
Above that the Sub 37 thickens gradually rather than clipping, and DRIVE
does far more than the mixer levels.

## Method notes

- Shape change: harmonics 2-10 relative to the fundamental, against the same
  source at the first levels within 30 dB of its loudest, using only
  harmonics within 40 dB of the fundamental there.
- Spectra use a 4-term Blackman-Harris window (sidelobes below -92 dB); the
  pair's closest product is 11 Hz from a harmonic, so its runs record 1 s.
- One follow-up run recorded only the noise floor (a note that never
  started); the script now checks that the note sounds before each sweep.
- The simulated mixer (`--simulate`, tanh after an audio-taper law) is for
  dry runs of the analysis only; the real law is close to linear.
