# Roadmap

Mods, fixes and infrastructure we have identified, with what we know about
each in the 1.2.0 firmware. Requests come from the Moog forum threads "Sub 37
feature suggestions - firmware updates", "Sub 37 rumors/new features
wishlist" and "Sub 37 Firmware bugs" (mostly 2014-2016, so some were met by
later Moog releases), and from the project's Discord.

## Done

| Mod | Request it answers | Status |
|---|---|---|
| `knob_latch` | "some way to select 'exact' waveforms" (forum) | on hardware, v0.1.0 |
| `lfo_slew` | slew on square/saw/ramp/S&H; sample-and-glide (forum) | on hardware, 8/8 `measure.lfoslew` checks, v0.2.0; saved with presets (NRPN 434/454) in v0.3.0 |
| `pgm_sources` | new mod sources: SHFTRG (length 2-32 in the menu), RND.WALK | on hardware, saved with presets, v0.3.0; length row on hardware |
| `arp_rhythm` | Euclidean arp rhythms (3-3-2 and the like): ARP RHYTHM page, per preset | on hardware, saved with presets |
| `diag_pwm` | (diagnostic) maps the main processor's PWM outputs | on hardware; map in docs/notes.md |
| `hexscan` | (infrastructure) frees ~4,100 words of main flash | on hardware |

## Small, in traced code (next candidates)

- **Arp RATE LED ignores the editor's LED brightness.** Not a main-processor
  PWM output (`diag_pwm` map), so it is driven by the panel processor; the
  brightness setting is the global at 0xAC3E (0-255). Trace on the panel.
- **Arp RATE LED keeps blinking when the arp/sequencer is off.** Moog-confirmed
  bug, requested since 1.0.2. Untraced; start from the LED driver.
- **LFO fade-in (delay/attack) and one-shot LFO.** Repeated forum requests.
  Fade-in is post-processing on the LFO output, next to `lfo_slew`'s hook at
  0x3EAB79. One-shot: the generator only resets its phase at the wrap when
  the flag at generator +0x10 is zero; untested whether setting it holds the
  LFO at the end of a cycle. `measure.lfoslew`'s machinery tests either.
- **Triplet sync divisions from the knob.** SYNC maps the RATE knob through
  `fn_3e4d0e` and the table at 0x3EF890, which repeats some divisions and
  skips the whole, 1/2, 1/4, 1/8, 1/16 and 1/32 triplets (reachable only over
  MIDI). The arp uses the same table (0x3DB986). A table edit would give the
  knob all 21 divisions.
- **Slower LFO range / quick access to the slowest rate.** The rate becomes a
  phase increment against a 100,000,000 phase span at 13.33 kHz.
- **LFO reset on legato notes without retriggering the amp EG** (forum).
- **Hidden randomize patch.** `fn_3da86d`, called from `fn_3dbe1b` on a
  two-button combination (objects +0x2726, +0x2806). Identify the buttons,
  document it; the forum asked for randomize "reachable from the Init
  button", with a degree setting.

- **PING low-pass gate, to test:** PRESET VOL 0, amp EG open, PING to VCA
  LEVEL (positive) and FILTER AMT. If it works, possibly let a PING bus
  rest the VCA at 0 by itself, so PRESET VOL can stay at full (an
  automatic rule for every positive VCA amount was rejected: it would
  change old presets, silence MOD 1 with the wheel down, and jump at 0).
- **ARP RHYTHM TIE mode:** hold the note through the rests (restart the
  gate timer on skipped steps) for true 3-3-2 durations.
- **Mutation probability for SHFTRG** (fixed at 1/8 per step visit, at any
  length): a per-bus setting, 0 locking the loop. Performance idea: the mod
  wheel as a source for it (wheel down = locked, up = every step new, with a
  curve favouring low values). First step: trace where the main processor
  keeps the wheel position and how the MOD CONTROL pages route it.
- **Turing Machine-style SHFTRG** (an option): a bit register with the length
  as the feedback point and an 8-bit window as the output, so successive
  values are correlated and a mutation is a bit flip.
- **SHFT LEN default of 8 for new presets:** set it in the firmware's Init
  preset values (needs finding them). Older presets would still read 2.

## Display (needs the main-to-panel link)

The most requested group, on the forum and Discord. The link is traced
(docs/notes.md, "Main-panel link"): the main can push a value under any
unused id, the panel caches it, and a menu row with a `_D` printf string
shows it. `probe` tests redraw and calibrates the clock units on hardware.

Plan: an INFO page built from menu data first (BPM and clock source, arp
division and swing, LFO 1/2 as Hz or division, looping/synced envelopes),
then a dedicated screen with its own entry point (shortcut, or a brief
readout while turning RATE). Open: read-only rows, a row whose format
switches between Hz and a division, decimals (`%f` support?), EG sync
storage (untraced).

1. **Synced LFO division** (1/4, 1/8T, ...) while turning RATE with SYNC on.
   The division index is already computed (table at 0x3EF890). First user of
   the link.
2. **BPM** while turning the arp/clock RATE knob.
3. **Current vs stored value** while turning any knob (as on the Novation
   Peak). Needs a name and unit format per parameter; the decoded bipolar
   curves give real units (semitones, ratios).

## Larger or untraced

- Pitch wheel, mod wheel and aftertouch as mod sources (mod source switch
  around `fn_3da088`).
- LFOs with direct destinations, outside the mod buses.
- Sequencer: back/forth for sequences, backwards / ping-pong / random play,
  sequences stored separately from presets, arp or sequencer on one
  oscillator only.
- Velocity curve or calibration (the keybed's range is a hardware limit).
- Smoother LFOs at audio rates: the 13.33 kHz tick holds each value, which is
  the likely cause of harsh audio-rate LFO sounds. Measure first (spectral),
  then interpolate or smooth at high rates.
- Slew amount in a panel menu, instead of or as well as KNOB SHIFT + RATE.

## Infrastructure

- **Allocation registry:** a file recording which patch owns which free
  blocks, call sites and RAM, for people modding in parallel.
- **Knob dispatcher:** one hook per knob call site shared by several mods,
  when two mods need the same site.

## Tests still open

- Moog's editor with presets that use the new PGM sources or slew (does it
  show or overwrite values it does not know?).
- Panel recovery: re-sending stock steps 3 and 4 after a broken panel image.
- `lfo_slew` with the synth following external MIDI clock.
- Control-tick load (on hold): how much of the 75 us tick (6,750 cycles at
  90 MHz) the stock firmware uses. Method: read CPU timer 1 (90 MHz) at the
  tick interrupt's entry and exit, push the worst case per quarter second
  to a probe row. Our mods' estimated worst case is ~500 cycles (~7%).
