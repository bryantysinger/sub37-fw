# Subsequent 37 mods: quick guide

Firmware 1.2.0 with the sub37-fw mods. Leave the new controls alone and the
synth behaves as stock. Everything here is saved with presets except the info screen.

## KNOB SHIFT

Press KNOB SHIFT (it blinks) and these knobs change job. Press again to
return; with it off, every knob is stock.

| Knob | With KNOB SHIFT | |
|---|---|---|
| OSC 1 / OSC 2 WAVE | snaps to triangle, sharktooth, saw, square, 1/3 pulse, 1/6 pulse | mod |
| OSC 2 FREQUENCY | snaps to semitones, -7 to +7 | mod |
| MOD 1 / MOD 2 PITCH AMT | snaps to intervals: 0, ±1-5, ±7, ±12, ±19, ±24 semitones | mod |
| FILTER KB TRACK | snaps to off, 1:2, 1:1, 2:1 | mod |
| ARP RATE | snaps to whole BPM | mod |
| MOD 1 / MOD 2 RATE | LFO slew: rounds off square, saw, ramp and S&H | mod |
| Filter and amp ATTACK | DELAY | stock |
| Filter and amp DECAY | HOLD | stock |
| Filter and amp SUSTAIN | VELOCITY AMOUNT | stock |
| Filter and amp RELEASE | KEYBOARD TRACKING | stock |

A square LFO with a PITCH AMT stop gives an in-tune trill (MOD 1 at full
mod wheel). MIDI and preset recall are never snapped.

## Hold a button (half a second)

A short press still does the stock job, on release.

| Hold | Does | LED |
|---|---|---|
| MOD 1 / MOD 2 HI RANGE | slow LFO range, about 10x slower (down to ~0.01 Hz) | blinks |
| MOD 1 / MOD 2 KB RESET | LFO fade-in on/off | flicks briefly every 0.7 s |
| ARP ON | Euclidean rhythm on/off; with the arp off, starts it with the rhythm | blinks while playing |
| MIDI (about 1 s) | info home screen: name, tempo, clock, arp division, LFO rates | |

## Menu pages

- **MOD 1 / MOD 2 CONTROL, scroll past MOD EDIT >>: LFO FADE.** Delayed
  vibrato: the LFO waits DELAY after the note, then fades in over FADE TIME
  (0 to 10 s each). Legato notes keep the vibrato.
- **MOD 1 / MOD 2 EDIT, PGM SRC:** two new sources. SHFTRG, a Turing
  Machine-style random loop (length: SHFT LEN, 2-32); RND.WALK, a random
  walk. Both step at the bus RATE and follow SYNC. Set SOURCE to F.EG/PGM.
- **PRESET EDIT 1, ARP RHY / RND:** the Euclidean pattern (STEPS, HITS,
  ROTATE; for example 8/3 is the tresillo; it also re-phrases a playing
  sequence, one sequence step per hit) and a looping RND (RND LOOP
  2-16, RND MUTATE 0-15) that replays a random phrase over whatever you
  hold.
- **PRESET EDIT 2, TIMING:** tempo to 0.1 BPM (editable on the internal
  clock), clock source, arp division, LFO rates in Hz or divisions.

## Also

- Slow LFO range synced: the slowest division is 8 bars.
- The ARP RATE LED only blinks while the arp or sequencer plays.
- Back to stock: flash Moog's 1.2.0 update files.

github.com/bryantysinger/sub37-fw (describes commit 3eefdcb, 13 Dec 2026)
