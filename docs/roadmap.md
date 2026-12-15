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
| `pgm_sources` | new mod sources: SHFTRG (length 2-32 in the menu), RND.WALK; on the clock grid when synced | on hardware, saved with presets, v0.3.0; length row on hardware; grid stepping on hardware |
| `arp_rhythm` | Euclidean arp rhythms (3-3-2 and the like), toggled by holding ARP ON; looping RND (Turing Machine-style) with MUTATE; ARP RHY / RND page, per preset | on hardware, hold toggle included |
| `lfo_range` | slower LFO rates (forum): hold HI RANGE for the hidden slow range, LED blinks | on hardware |
| `info` | tempo readout, LFO rates in Hz or divisions: TIMING page; hold MIDI for an info home screen | on hardware, info home screen included |
| `arp_led` | ARP RATE LED blinking with the arp off (Moog-confirmed bug); too bright | on hardware: blinks only while playing, 30 ms flashes |
| `diag_pwm` | (diagnostic) maps the main processor's PWM outputs | on hardware; map in docs/notes.md |
| `hexscan` | (infrastructure) frees ~4,100 words of main flash | on hardware |
| `lfo_fade` | LFO delay/fade-in for delayed vibrato (forum); LFO FADE page, hold KB RESET | on hardware |

## Small, in traced code (next candidates)

- **Arp RATE LED dimmer than 30 ms flashes.** Short flashes (in `arp_led`)
  helped but it is still a little bright; 15 ms is the next step. True
  dimming needs software PWM (the 13.3 kHz control tick could give 16
  levels at about 800 Hz); measure the audio for leakage against a stock
  build first. Where the stock code applies the brightness setting (global
  0xAC3E, 256 steps, set by the editor) to the other LEDs is not traced.
- **One-shot LFO.** Repeated forum requests (fade-in is built:
  `lfo_fade`). The generator only resets its phase at the wrap when
  the flag at generator +0x10 is zero; untested whether setting it holds the
  LFO at the end of a cycle. `measure.lfoslew`'s machinery tests either.
- **Triplet sync divisions from the knob.** SYNC maps the RATE knob through
  `fn_3e4d0e` and the table at 0x3EF890, which repeats some divisions and
  skips the whole, 1/2, 1/4, 1/8, 1/16 and 1/32 triplets (reachable only over
  MIDI). The arp uses the same table (0x3DB986). A table edit would give the
  knob all 21 divisions.
- **LFO reset on legato notes without retriggering the amp EG** (forum).
  Stock resets only on non-legato notes unless amp EG MULTI-TRIG is on
  (notes.md, "KB RESET"), so this is a per-bus "reset every note" option.
- **Hidden randomize patch.** `fn_3da86d`, run by KNOB SHIFT held + MUTE
  (button 0x27; see notes.md, "Button codes"). Document it for users; the forum asked for randomize "reachable from the Init
  button", with a degree setting.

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

## Consistency (from the 2026-12-12 review)

- **One feedback rule:** a blinking LED means its control is in an
  alternate mode (HI RANGE in slow range; stock KNOB SHIFT). Hold new mods
  to it (e.g. the OSC LEDs for a pitch send).
- **Display for shifted knobs:** check that the display shows the snapped
  value when a KNOB SHIFT knob is turned, as for an ordinary turn.
- **A one-page gesture card** for users: hold HI RANGE, KNOB SHIFT layers,
  the menu rows, KNOB SHIFT + MUTE randomize.

## Display (needs the main-to-panel link)

The most requested group, on the forum and Discord. The link is traced
(docs/notes.md, "Main-panel link"): the main can push a value under any
unused id, the panel caches it, and a menu row with a `_D` printf string
shows it (`_D` integers, `_f` floats, `_*` option names). Pages redraw by
themselves when a value arrives (tested).

`info` (built): TIMING page off PRESET EDIT 2 with TEMPO, CLOCK source,
ARP DIV and LFO 1/2 (Hz when free, division name when synced); TEMPO is
editable in whole BPM and, with KNOB SHIFT, the RATE knob snaps to whole BPM (fine tempo in
tenths was considered and dropped). The page has room for no more rows
(5 rows on lines 2-6, BACK on 7). Next on it: looping/synced envelopes (EG sync storage untraced), and later a dedicated
screen or a brief readout while turning RATE.

## Panel access to hidden features

- **LFO low range** (built: `lfo_range`). Hold HI RANGE 0.5 s toggles the
  slow range; the LED blinks while slow; leaving slow lands on normal.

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
- **Space report:** `sub37fw space` (or a build line) listing each free
  run with used and free words, flagging overlapping patches, and a test
  that fails if the everyday build's patches collide. As of 2026-12-10 the
  everyday build uses 2,384 of about 4,390 C28x words (2,006 free after
  PING's removal; largest run 453, about 296 with `diag_pwm`); RAM and
  panel flash have ample room.
- **Panel flash (64 KiB).** The everyday image is 63,904 bytes (1,632
  free) with dead stock code and superseded copies reused (notes.md, "Panel
  free space"); UDF-fill test image built, not yet on hardware. More, if
  needed: unused stock data (strings, pages no menu reaches), which needs a
  data reachability pass.
- **Main flash is nearly full:** 475 words of the reclaimed space are free
  after `lfo_fade`. The next mod of any size needs more reclaimed code
  first (see "More reclaimable code").
- **Space in our own mods** (measured 2026-12-12; do when a mod needs it):
  - `arp_rhythm`'s `euclid_mask` (Bjorklund, 145 words) could be a
    Bresenham-style counter (add HITS each step; at STEPS or more, subtract
    STEPS and hit), about 20-30 words, saving about 120. Checked for all
    136 (HITS, STEPS <= 16) pairs: every counter pattern is a rotation of
    Bjorklund's; 90 are identical, 46 start elsewhere (cinquillo comes out
    x.x.xx.x instead of x.xx.xx.), and no simple offset maps one onto the
    other. Same rhythms reachable through ROTATE; only which ROTATE value
    gives a given start changes for those 46. No division needed (the
    counter avoids the run-time library).
  - `info`'s MIDI-clock tempo fit (least squares; `tempo_tick` 199 +
    `slope` 138 words): an end-to-end estimate over the same 2 s window
    ((newest - oldest tick time) / ticks between) might save about 150;
    USB jitter of about +-0.5 ms over 2 s is under 0.1 BPM at 120, but one
    late tick at either end counts more than in the fit. Compare against
    the current readout on hardware before swapping.
  - The 21-word float reciprocal is compiled into `lfo_slew`,
    `pgm_sources` and `lfo_fade` separately; one shared copy saves about
    40, but patches cannot call each other yet (needs a fixed address or
    a shared block in the build).
  - `pgm_sources` (562 words; `pgm_source` 236, `step` 90, `init` 67):
    perhaps 50-100 from a tighter rewrite, no specific change identified.
- **More reclaimable code:** sized 2026-12-14 (notes.md, "Unreached code
  in the main image"; `docs/data/orphans_main_1.2.0.json`): the unused USB
  host stack, driverlib USB calls and run-time library pieces give 7,082
  words in 44 runs (5,849 in runs of 100 or more; largest 2,213). Not verified
  on hardware: the first trap-fill test (notes.md, "Trap-fill test")
  showed a gap in the analysis and left the unit unbootable. Before using
  them: a recovery path proven on the unit (JTAG), then a verification
  test, then a build option that frees them as hexscan does the parser.
- **More simultaneous mod destinations.** Feasible without touching the CLA
  program: each bus's modulation signal before the amounts is in shared RAM,
  and the PGM destination is a generic stored + offset path (`fn_3d9695`).
  Either a second PGM slot per bus, or a bus's PITCH/FILTER amount
  repurposed as a send. Traced and laid out in notes.md ("How modulation
  reaches its destinations", "More simultaneous destinations").
- **Knob dispatcher:** one hook per knob call site shared by several mods,
  when two mods need the same site.

## Measured

- **Mixer levels (2026-12-12):** no knee; smooth, mostly third-order
  distortion in the mixer/filter stage (before the VCA); DRIVE is the main
  lever; INIT sets OSC 1 to CC 32. docs/mixer-levels.md.
- **Resonance and DRIVE (2026-12-12):** passband loss with RESONANCE is the
  same for every slope and follows ladder theory (14 dB at the singing
  point); full DRIVE adds 13.9 dB and offsets the loss up to that point.
  docs/resonance.md.
- **Control-tick load (2026-12-14):** no overload. Worst tick under
  `measure.stress`: 49.5 us stock (66% of the 75 us tick), 60.9 us with all
  mods (81%); typical worst per second 35-37 vs 40-50 us; average ~1%.
  The mods cost ~5-13 us in the busiest ticks. **New tick-rate code must be
  costed with the `--load` build first**; 81% at the worst moment leaves
  little for more. Levers if needed: slew and the fade onto the CLA,
  cheaper float paths. notes.md, "Control-tick load".

## Tests still open

- Moog's editor with presets that use the new PGM sources or slew (does it
  show or overwrite values it does not know?).
- Panel recovery: re-sending stock steps 3 and 4 after a broken panel image.
- `lfo_slew` with the synth following external MIDI clock.
