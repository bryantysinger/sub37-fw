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
| 1/3 (reference) | 13184 | 13056 | harmonics 3, 6, 9… at the −50 dB floor |
| Pulse 1/4 | 14080 | 13952 | harmonics 4, 8, 12, 16 at the floor |
| 1/6 (reference) | 14976 | 14848 | harmonic 6 at about −47 dB |
| Pulse 1/8 | ≈15450 | ≈15320 | harmonic-8 null, ±40 |
| Narrowest | 16383 | 16383 | top of range |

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
