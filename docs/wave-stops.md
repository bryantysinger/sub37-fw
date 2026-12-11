# WAVE stops: measurements and latch design

Measured on one Subsequent 37 (firmware 1.2.0) on 2026-12-04 with
`sub37fw.measure.sweep`: OSC 1 or OSC 2 alone, filter open, no modulation,
held note, SSL 12 input 1. Raw runs live in `measurements/` (CSV and
summary JSON only; audio is not committed).

## How the WAVE control behaves

Averaged cycles across the range (OSC 1, A3):

- 0: rounded, almost sine-like triangle; 128 to 384: crisp triangle.
- Rising values blend in a saw; a clean saw by about 6300.
- **Saw edge** (OSC 1 ≈ 6330, OSC 2 ≈ 6210): a narrow pulse notch switches
  on just after the saw reset, with a small but nonzero width, so the
  spectrum jumps between two adjacent 16-value steps.
- The notch widens while the ramp flattens, reaching a square.
- Above the square, plain PWM narrowing to about 4 to 5 % duty at the top,
  close to linear (about 10,800 values per unit of duty).

## Stops

Square and pulse stops sit on spectral nulls (a pulse of duty 1/n has no
energy at multiples of n), so they are the most precise. The saw stop is
placed about 90 below the edge so drift cannot tip it over.

| Stop | OSC 1 | OSC 2 | Evidence |
|---|---|---|---|
| Triangle | 384 | 384 | best triangle match, even harmonics about −45 dB |
| Saw | 6240 | 6112 | within 0.1 dB of the best saw, 90 below the edge |
| Square (1/2) | 11368 | 11248 | even-harmonic null −26 dB |
| Pulse 1/3 | 13184 | 13056 | harmonics 3, 6, 9… at the −50 dB floor |
| 1/4 (reference) | 14080 | 13952 | harmonics 4, 8, 12, 16 at the floor |
| Pulse 1/6 | 14976 | 14848 | harmonic 6 at about −47 dB |
| 1/8 (reference) | ≈15450 | ≈15320 | harmonic-8 null, ±40 |
| Narrowest (reference) | 16383 | 16383 | top of range |

`knob_latch` uses the Minimoog's set: its switch has square, a wide pulse
and a narrow pulse, nominally 35% and 15% (Moog's own matching notes for
the Phatty and Voyager), so the stops are the 1/3 and 1/6 nulls, the
nearest precisely measurable points.

OSC 2 sits a near-constant 120 to 128 below OSC 1 from the saw edge up, and
equal at the triangle and top: one shaper's threshold is offset, the shape
is the same.

**Pitch:** coarse sweeps at A2, A3 and A4 put triangle (384) and the square
null (CC 89) on the same step at all three pitches. The best saw is 6272,
6272 and 6400, so the edge never falls below the 6240 stop. The square null
gets shallower with pitch (−26.7, −23.7, −19.6 dB), as finite edge times take
a larger share of the cycle.

**Still to check:** a cold-start rerun for temperature drift; the pulse
nulls at A4.

## MIDI notes from the measurement work

- Plain 7-bit CC 9/14 works (value × 128).
- CC 41/46 (14-bit LSB) after the MSB **undoes** the MSB: the firmware
  combines the LSB with the parameter's previous stored high bits. LSB
  before MSB behaves like 7-bit.
- NRPN 480/484 with data entry (CC 6 then CC 38) gives true 14-bit control:
  the fine passes landed between CC steps with deeper nulls than any CC step.
- After PANEL/INIT, the synth's MIDI settings had to be corrected before it
  responded; check MIDI IN channel and ports if a sweep shows no change.

## Latch design

Implemented in `patches/knob_latch/` (all six knobs) and `patches/wave_latch/`
(WAVE only), firmware 1.2.0. The other knobs' stops come from the firmware's
own mappings (docs/notes.md), checked on the synth on 2026-12-05:

- **OSC 2 FREQUENCY:** after NOTE CAL, OSC 2 lands within 2 cents of the
  firmware's target over ±7 semitones at A3 and A4 (integer semitones within
  about 0.3 cents; half-semitones read about 0.7 cents sharp, consistent with
  linear interpolation between per-note calibration entries). Before NOTE CAL
  this unit had a 6.5 cent step at C5 shared by both oscillators.
- **MOD 2 PITCH AMT:** a square LFO moves the pitch from the note to
  note + depth (not ±depth); the depth is in semitones as the firmware's ×60
  suggests, within about 1 cent up to 12 semitones.
- **FILTER KB TRACK:** firmware ratio is exactly value/8192; this unit's
  self-oscillating filter tracks about 2.3% wide at every amount (1.0236 at
  1:1), with up to 14 cents of curvature over C2-C6, and the amounts pivot near
  MIDI 60 rather than the manual's MIDI 48. The latch uses the nominal values.

- **FILTER CUTOFF (2026-12-10, `measure.cutoff`; stops tried and dropped):** the firmware stores
  value/16384 (callback 0x3D8A7F -> `fn_3d8a5e`, engine +0x556), so the curve
  is analog. Self-oscillating, mixer off, RESONANCE full, KB AMT 8192, DRIVE
  0, C4 held, warmed up: 123.4 semitones over the knob, within 1.5 semitones
  of a straight line, singing cleanly from 1536 to 14848; every semitone
  refined to within 1.4 cents. C stops: C2 3177, C3 4808, C4 6408, C5 7991,
  C6 9565, C7 11138, C8 12713, C9 14308 (about 1,590 per octave). Thermal
  memory: after 3 s near the top, a jump to the C4 stop read +51 cents at 1 s
  and +10 at 30 s; during the later tracking checks the same stop read +10 to
  +15. The stops come from an upward sweep, so they may sit a few cents flat
  of a long-settled filter. Tracking at the C4 stop, against an interleaved
  C4 (repeat spread under 0.6 cents), cents from C4: KB AMT 8192: C2 -21,
  C3 -23, C5 +36, C6 +78; 8003: +34, +5, +7, +20; 7900: +64, +21, -9, -12.
  The best single ratio is about 8021, but the tracking is bowed, not just
  wide, so the ends stay 25-30 cents off at any ratio.
  A `knob_latch` build with these as CUTOFF stops (C2..C9, nearest-stop,
  hook at 0x3DBB46) worked as designed, but the filter would not stay on
  them: 25 minutes later C4 on the C4 stop read +40 cents (confirmed with a
  tuner), and a grid of every stop with C2..C6 played (`--as-is`) showed
  tracking 35-40 cents per octave wide (18-26 earlier the same evening),
  +10 cents of drift within a 2-minute run, and about 12 cents RMS (30
  worst) left after removing per-stop and per-key offsets. Worst cells:
  C2 played on the C8 stop -74, C6 on the C4 stop +108. Likely the
  exponential converter's temperature, after an hour of continuous
  self-oscillation. Fixed stops could not keep the filter in tune, so they
  were removed.
- **Sharktooth (WAVE):** the Sub 37's triangle-to-saw morph blends a
  triangle into a saw. As the value rises, the peak moves later in the cycle
  (rise fraction 0.51 at the triangle stop, about 0.96 at saw) and a vertical
  drop back to the minimum at the end of each cycle grows (about 0.1 of the
  full height at triangle, nearly all of it at saw). An earlier version of
  this note called it a skewed triangle with no jump; the averaged cycles in
  `measurements/2026-12-05/sharktooth/waveshape.png` show the drop. A Model D
  vs Voyager oscilloscope comparison on the Moog forum puts the Model D's
  tri-saw at 25 on the Voyager's 0 (tri) to 88 (saw) scale, 28% of the way;
  mapped onto our measured stops that is 2048 for OSC 1 and 2016 for OSC 2.
  Measured on 2026-12-05: rise fraction 0.629 and 0.631, second harmonic
  0.149 and 0.146 of the fundamental, and the same shape on both: a rise to
  the peak at 63% of the cycle, a linear fall to about -0.27, then a drop to
  -1, the "shark fin" look. A Phatty document places the sharktooth nearer
  the triangle (about 14% of the way); the Voyager figure was chosen because
  it came from a side-by-side comparison with a real Model D.

Common to all six:

- **KNOB SHIFT selects the mode.** Off (the default): stock, continuous.
  On (blinking): the latched knobs snap. The envelope knobs keep
  their usual shifted meanings, so shift does both jobs while it is on.
- **Knob only.** The hook replaces the knob walker's two calls to the
  parameter setter, so MIDI CC/NRPN, preset recall and MOD-bus modulation
  never pass through it and stay continuous. Note calibration's knob path is
  a separate branch and is left stock.
- **Zones per knob.** OSC 2 FREQUENCY (15 stops) and PITCH AMT (19) split
  the knob's travel into equal zones, so the knob feels like a switch. WAVE
  (6) and KB TRACK (4) use nearest-stop zones, whose edges are the midpoints
  between neighbouring stops, so each stop sits where the stock knob puts
  it. A flag bit (0x8000) in the table's hysteresis word selects the mode.
  WAVE's narrowest zone, the triangle, is 7.4% of the travel.
- **Hysteresis without extra RAM.** If the stored value is one of this
  knob's stops, the knob must move past that zone's edges (256 for WAVE, 160
  for FREQUENCY and PITCH AMT, 384 for KB TRACK) to change it; otherwise it snaps
  straight to its zone. The stored value is read through the parameter
  table, so no extra state is kept.
- **One event per step.** The setter is called only when the stop changes,
  so MIDI out and the display see one message per step.
- `knob_latch`: 277 of the 284 free words at 0x3EFADE, one packed stop table,
  hooks at 0x3DB9F4 (MOD 1 PITCH), 0x3DBA5D (MOD 2 PITCH), 0x3DBA7F (OSC 2
  FREQ), 0x3DBAA7 / 0x3DBACF (WAVE) and 0x3DBB8E (KB TRACK; its alternate
  branch for another mode is left stock). Turning shift off and moving a knob
  returns it to the knob's continuous value, as stock.

## MIDI notes from the measurement work

- Plain 7-bit CC 9/14 works (value × 128).
- CC 41/46 (14-bit LSB) after the MSB **undoes** the MSB: the firmware
  combines the LSB with the parameter's previous stored high bits. LSB
  before MSB behaves like 7-bit.
- NRPN 480/484 with data entry (CC 6 then CC 38) gives true 14-bit control:
  the fine passes landed between CC steps with deeper nulls than any CC step.
- After PANEL/INIT, the synth's MIDI settings had to be corrected before it
  responded; check MIDI IN channel and ports if a sweep shows no change.

## Latch design (planned)

- Six stops per oscillator: triangle, saw, square, 1/4, 1/8, narrowest,
  from the table above.
- The knob/CC value range is split into six equal zones; the value snaps to
  its zone's stop, with hysteresis at the zone boundaries. Equal zones make
  the control feel like a six-position switch (nearest-stop snapping would
  give uneven zones because the stops are unevenly spaced).
- Applied in the OSC 1/OSC 2 WAVE on-change callbacks (see `notes.md`), so
  knob, CC, NRPN and preset recall all snap, while MOD-bus wave modulation
  still adds continuously in the engine tick. Note calibration's own path is
  left stock.
