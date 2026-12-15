# sub37fw

Unofficial firmware mods and tools for the Moog Subsequent 37 and Sub 37
(firmware 1.2.0). You build a modified update from Moog's own download and
flash it the usual way; Moog's update puts the synth back to stock.

## What it adds

- **Knob snapping:** with KNOB SHIFT on, OSC WAVE, OSC 2 FREQUENCY, MOD
  PITCH AMT and FILTER KB TRACK snap to musical values (waveforms,
  semitones, in-tune intervals, tracking ratios). With shift off,
  everything is stock.
- **LFO slew:** KNOB SHIFT + MOD RATE rounds off the LFO's square, saw,
  ramp and S&H, per bus, saved with presets.
- **Slow LFO range:** hold HI RANGE to reach the LFOs' hidden slow range
  (down to about 0.01 Hz); the LED blinks while it is on.
- **LFO fade-in (delayed vibrato):** per MOD bus, the LFO waits a DELAY
  after the note and then fades in over a FADE TIME (each 0 to 10 s), on a
  second page of MOD 1/2 CONTROL; hold KB RESET to switch it on and off.
  Saved with presets.
- **New mod sources:** SHFTRG, a Turing Machine-style looping random
  sequence (2-32 steps), and RND.WALK, a random walk, in each MOD bus's PGM
  SRC menu.
- **Euclidean arpeggiator:** Euclidean rhythms (tresillo, cinquillo, four
  on the floor, ...) switched on and off by holding ARP ON, and a looping
  random note order on RND, Turing Machine-style, with a mutation amount.
  Saved with presets.
- **TIMING page:** tempo to a tenth of a BPM, clock source, arp division,
  and both LFO rates in Hz or as divisions; tempo settable in whole BPM, and
  with KNOB SHIFT the ARP RATE knob snaps to whole BPM. Hold MIDI for an info home screen
  with the same values.
- **Fix:** the ARP RATE LED no longer blinks when nothing is playing, and
  its flashes are short, so it no longer outshines the other LEDs.

The synth behaves as stock until you use a mod, with one small exception:
HI RANGE, KB RESET, ARP ON and MIDI act when released rather than when
pressed, so a hold can be told from a tap. MIDI, presets and modulation keep working as
before. Details of each mod are in [The mods](#the-mods); a one-page summary
of the controls is in [docs/user-guide.md](docs/user-guide.md).

> **Disclaimer.** This is an unofficial modification, not made or endorsed by
> Moog Music. Flashing modified firmware is at your own risk. Moog's normal
> update procedure restores the stock firmware, and it has been used to flash
> and revert these builds on a real unit, but there is no warranty of any
> kind.


## Requirements

- A Subsequent 37 or Sub 37 running **firmware 1.2.0** (power on while
  holding CURSOR to check). Other versions, including the Subsequent 37 CV's
  1.3.x, are not supported, and the tool refuses to patch them.
- Moog's 1.2.0 update download, from Moog's Subsequent 37 / Sub 37 support
  page. **This repository contains no Moog firmware.** The tool builds the
  patched update from your copy.
- Python 3.9 or newer.
- A USB connection from the synth directly to the computer (not a hub), and
  a SysEx sender: [SysEx Librarian](https://www.snoize.com/SysExLibrarian/) on
  macOS, Bome SendSX on Windows.

## Quick start

```
git clone https://github.com/bryantysinger/sub37-fw.git
cd sub37-fw
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[test]'
```

Put Moog's 1.2.0 zip in `firmware/` (the folder is ignored by git), then
build everything:

```
sub37fw build firmware/*1.2.0*.zip --version 1.2.0 \
    --patch patches/hexscan/hexscan.json \
    --patch patches/knob_latch/knob_latch.json \
    --patch patches/lfo_slew/lfo_slew.json \
    --patch patches/lfo_range/lfo_range.json \
    --patch patches/arp_led/arp_led.json \
    --patch patches/pgm_sources/pgm_sources.json \
    --patch patches/arp_rhythm/arp_rhythm.json \
    --patch patches/info/info.json \
    --patch patches/lfo_fade/lfo_fade.json \
    --panel-patch patches/pgm_sources/panel_edits.json \
    --panel-patch patches/arp_rhythm/panel_edits.json \
    --panel-patch patches/info/panel_edits.json \
    --panel-patch patches/lfo_fade/panel_edits.json -o out
```

This writes four files, `out/s37-120-hx-kl-slew-rng-led-pgm-arp-info-fade-pnl-1.syx`
to `...-4.syx`: the version, each patch's short name, and the update step.
`--name` sets your own stem. Step 1 is always Moog's own (the tool says
"identical to stock"). To build only some mods, leave out their lines; see
[Patches](#patches) for which need which (most need `hexscan`).

## Flashing

Follow Moog's manual update instructions (in the zip, under `Manual Update`)
using the files you built:

1. Back up your presets and settings first: MIDI menu → SYSEX → BULK DUMP,
   recorded with your SysEx tool.
2. In SysEx Librarian, select **Moog Sub 37** as the destination and set its
   transmit speed to 50% (Preferences → Transmit Speed).
3. Send **step 1**. The MIDI LED blinks slowly three times, then ARP RATE
   blinks about once a second ("Flash Erased - Ready for Code").
4. Re-select the destination, then send **step 2**. The synth restarts by
   itself with the new main firmware.
5. Send **step 3**: the display blanks and ARP RATE blinks rapidly. Then
   send **step 4**, which reprograms the panel; the synth restarts.

The full build changes both processors, so it needs all four steps. A build
of only main-processor mods (`hexscan`, `knob_latch`, `lfo_slew`,
`lfo_range`, `arp_led`) needs only steps 1 and 2, and a panel-only build only steps 3
and 4; both shortcuts have been tested. After rebuilding for a newer version
of this repository, you only need to send the steps whose files changed
(compare `shasum -a 256` of the new and old files). On a Mac, steps 1 and 2
take about 5-10 minutes and a full four-step update under 20, well under the
times in Moog's instructions. If the display stays blank or ARP RATE keeps
blinking after step 2, send steps 3 and 4 as well.

**To go back to stock,** flash Moog's own `sub37_1_2_0_step1` to `step4.syx`
the same way.

## The mods

### Knob snapping (`knob_latch`)

`knob_latch` turns the **KNOB SHIFT** button into a "snap to
musical values" mode for six knobs. With KNOB SHIFT blinking:

| Knob | Snaps to |
|---|---|
| OSC 1 / OSC 2 WAVE | triangle, sharktooth, saw, square, 1/3 pulse, 1/6 pulse |
| OSC 2 FREQUENCY | semitones from −7 to +7 |
| MOD 1 / MOD 2 PITCH AMT | −24, −19, −12, −7, −5, −4, −3, −2, −1, 0, +1, +2, +3, +4, +5, +7, +12, +19, +24 semitones |
| FILTER KB TRACK | off, 1:2, 1:1, 2:1 |
| ARP RATE | whole BPM (from `info`) |

WAVE and KB TRACK snap to the stop nearest the knob's position, so each
stop sits where the panel markings put it. OSC 2 FREQUENCY and PITCH AMT
split the knob's travel into equal zones, one per stop.

With KNOB SHIFT off, every knob behaves exactly as stock. MIDI CC/NRPN,
preset recall and modulation are never latched. The envelope knobs keep their
usual shifted functions (delay, hold, velocity, key tracking) while shift is
on.

Notes on the stops:

- With a square LFO, a PITCH AMT stop gives an in-tune trill from the note up
  (or down, for negative depths) by that interval. MOD 1's depth follows the
  mod wheel by default, so its stops are exact intervals only at full wheel.
- The WAVE stops were measured on one unit. The FREQUENCY, PITCH AMT and
  KB TRACK stops come from the firmware's own math and were checked on the
  synth to within about 1-2 cents (KB TRACK's ratio is exact in the firmware,
  but the analog filter tracks a little wide). Details in
  [docs/wave-stops.md](docs/wave-stops.md).

### LFO slew (`lfo_slew`)

`lfo_slew` adds slew (lag) to the LFOs. With KNOB SHIFT
blinking, MOD 1 RATE and MOD 2 RATE set the slew for that bus's LFO instead
of its rate, with SYNC on or off. The lag rounds off the square, saw, ramp
and S&H shapes; the triangle is left alone. The amount is a fraction of the
LFO period (none at the bottom of the knob, a time constant of half a period
at the top), so the shape stays the same when you change the rate. Like an
analog lag, heavy settings also reduce the depth: at full, a square keeps
about 46% of its swing. The slew is saved with each preset, and it can be set
over MIDI as NRPN 434 (MOD 1; CC 99 = 3, CC 98 = 50) and 454 (MOD 2;
CC 99 = 3, CC 98 = 70), 14-bit, two parameters the manual lists as reserved. Moog's factory presets and the Init preset hold 0 there,
so they load without slew. Checked on the synth with `measure.lfoslew`
(fitted time constant within 1% of the design at every rate and shape) and
`measure.presetslew` (stored values read back from presets).

### New mod sources (`pgm_sources`)

`pgm_sources` adds two programmable mod sources to the MOD 1
and MOD 2 EDIT menus (PGM SRC, after KB TRACK), for a bus with SOURCE set to
F.EG/PGM:

- `SHFTRG`: a loop of random values in which each step has a 1-in-8 chance
  of being replaced as it plays, modelled on Music Thing Modular's Turing
  Machine (a shift-register random looping sequencer). Its length, 2 to 32
  steps, is the new `SHFT LEN` row of the same menu, per bus and saved with
  the preset (also NRPN 433 for MOD 1 and 458 for MOD 2). Shortening the
  loop keeps the steps past its end, so lengthening it brings them back.
- `RND.WALK`: a random walk; each step moves up to a quarter of the range.

SHFTRG and RND.WALK step once per cycle of the bus's RATE, output -1 to +1,
take that bus's slew, and are saved with presets. With SYNC on they step on
the clock's grid, exactly with the arpeggiator, once per clock division
(with an external MIDI clock, only while it runs). With the bus's KB RESET
on, a new note restarts them: SHFTRG plays from the first step of its loop,
RND.WALK takes a step. Synced, the restart waits for the next division so
the loop stays on the beat; free-running, it happens at once. A
preset that uses them loads as FILT EG on stock firmware. This mod also
changes the panel image (the menu names), so it needs all four update steps.

### Euclidean arpeggiator (`arp_rhythm`)

`arp_rhythm` gives the arpeggiator Euclidean rhythms. Hold ARP ON for half
a second to turn the rhythm on or off; the ON LED blinks while the arp
plays with the rhythm on. Holding ON with the arp off starts it with the
rhythm on. A short press turns the arp on and off as before (on release,
so the hold can be told apart); in step edit and while recording a
sequence, ON works exactly as stock. A new ARP RHY / RND page (PRESET EDIT
1, below KB TRNSPOSE) holds the pattern: STEPS (2-16), HITS (1-16) and
ROTATE (0-15). HITS hits are spread as evenly as
possible over STEPS arp clock steps (Bjorklund's algorithm), and the other
steps are rests; the arp's note order advances only on hits. Some patterns,
at a CLOCK DIV of 1/16:

| Rhythm | STEPS | HITS | ROTATE | Pattern |
|---|---|---|---|---|
| Tresillo (3-3-2) | 8 | 3 | 0 | `x..x..x.` |
| Cinquillo | 8 | 5 | 0 | `x.xx.xx.` |
| Four on the floor | 16 | 4 | 0 | `x...x...x...x...` |
| 5 in 16 (bossa-like) | 16 | 5 | 0 | `x..x..x..x..x...` |
| 12/8 bell, 7 in 12 | 12 | 7 | 5 | `x.xx.x.x.xx.` |
| 3 in 7 (polymeter) | 7 | 3 | 0 | `x.x.x..` |

The pattern restarts when the arp stops or all keys are released (with
LATCH it keeps going). Swing, gate length and ratchets work as usual.
Sequences play through the same step routine, so the rhythm applies to
them too: a stored sequence advances one step per hit and waits on the
rests, so it is re-phrased rather than thinned out, and a sequence whose
length shares no factor with the pattern shifts against it each time
round. Turn the rhythm on before starting the sequence (or from the ARP
RHY page, or a preset): while a sequence plays or records, ON works as
stock and the hold does not act. The
settings and the on/off state are saved with presets (NRPN 429, 431, 432,
and 414 for on/off); the rhythm is off after INIT. It also changes the panel
image.

The same page sets a looping RND, after the Turing Machine: with PATTERN on
RND and RND LOOP set, each arp step plays a note picked by a looping
sequence of random values instead of a fresh one. RND LOOP (OFF or 2-16) is
the length of the loop, RND MUTATE (0-15) the chance that a value is
replaced as it plays: 0 locks the
phrase, 15 replaces nearly every step, and the chance grows as the square
(5 is about one step in nine). The values map onto the held notes sorted by
pitch, across the ARP RANGE octaves, so the phrase keeps its shape when
you play or latch a different chord: the pitch set is whatever you hold.
It works with the rhythm (a 5-step loop over a 5-step pattern locks note
and rhythm together), swing, gate and ratchets, and restarts from its first
step when the arp stops or the keys are released. Saved with presets (NRPN
456, 457). PATTERN on UP, DWN or ORDR, or RND LOOP OFF, is the stock note
order. The sequencer is unaffected.

### Slow LFO range (`lfo_range`)

Each LFO has a third range, about ten times slower than normal (down to
about 0.01 Hz, roughly 97 seconds a cycle), that stock firmware only lets
you reach over MIDI (CC 76 = 0). Hold MOD 1 or MOD 2 HI RANGE for half a
second to turn it on; the HI RANGE LED blinks while it is on. Hold again,
or press briefly, to go back to normal. A short press otherwise toggles
normal and HI as before (on release instead of press). Synced, the slow
range doubles each division: the slowest becomes 8 bars. The range is saved
with presets.

### LFO fade-in (`lfo_fade`)

Delayed vibrato: after a note, a MOD bus's LFO stays silent for DELAY, then
fades in linearly over FADE TIME. Scroll down past MOD 1 EDIT >> in MOD 1
CONTROL (or MOD 2) to reach the bus's LFO FADE page:

| Row | Sets |
|---|---|
| FADE IN | OFF / ON |
| DELAY | 0 to 10 s (0.05 s steps at the short end) |
| FADE TIME | 0 to 10 s |

Holding the bus's KB RESET for half a second also switches FADE IN on or
off; a short press toggles KB RESET as before (on release). While FADE IN
is on, the KB RESET LED still shows KB RESET but inverts for a moment every
0.7 s. Turning FADE IN on with both times at 0 sets 0.5 s and 1 s.

The fade restarts when stock KB RESET would restart the LFO, whether or not
KB RESET is on: on a note played with no other key held, on every note if
the amp EG's MULTI-TRIG is on, and with the arpeggiator running and STEP 1
RESET on, on the pattern's first note. So legato lines keep their vibrato.
Only the LFO is faded, and only when it is the bus's source: PGM sources
(SHFTRG, envelopes, ...) are not. The settings are saved with presets
(NRPN 473/474 on/off, 459/478 DELAY, 475/523 FADE TIME, as indexes into
the 30 times).

### TIMING page (`info`)

A TIMING page, linked from the last line of PRESET EDIT 2, shows what the
panel cannot otherwise tell you:

| Row | Shows |
|---|---|
| TEMPO | BPM to a tenth; steady while following MIDI clock |
| CLOCK | INT, or EXT while following MIDI clock |
| ARP DIV | the arpeggiator's current division |
| LFO1, LFO2 | the rate in Hz when free-running, or the division (1/8, 1/4T, 8 ...) when synced |

On the internal clock, TEMPO is also editable: the menu encoder or arrows
set it in whole BPM. With KNOB SHIFT on, the ARP RATE knob snaps to whole
BPM too (off, it is stock and continuous), and whole-BPM tempos run exactly (stock interpolation is off by up to 0.03 BPM). It
changes the panel image.

Hold MIDI (about a second) to switch the home screen to an info screen
with the same values, and hold it again to switch back. The name shows in
normal size, up to 14 characters; the edit asterisks stay where they are;
bank and preset are shown, not selectable (the stock screen still has its
cursor rows):

```
*BIG LEAD BASS *
*121.5 BPM  INT*
*ARP DIV   1/16*
*LFO1     6.847*
 LFO2       1/8

BNK:01 PRESET:07
(ARP/SEQ status)
```

CLOCK shows INT, or EXT while following an external (MIDI) clock, here and
on the TIMING page. Holding MIDI in a menu goes home with the info screen
on; menus that close return to whichever home screen is on. It is off
again after a power cycle. A short press of MIDI still opens the MIDI menu,
now on release rather than on press (as PRESET does).

## How it works

The synth has two processors: a TI C2000 (C28x) running the synth engine,
MIDI and knob handling, and an ARM Cortex-M4F running the display and
buttons. Moog's update is four SysEx files: steps 1 and 2 reprogram the main
processor, steps 3 and 4 the panel processor.

`sub37fw` decodes the update format (7-bit word packing, record checksums,
the encoder's quirks) and rebuilds Moog's 1.1.0 and 1.2.0 files byte for byte.
Each mod is a small routine written in C, compiled with TI's free C2000
compiler into unused flash in the main image, and hooked in by redirecting a
few calls in the firmware: `knob_latch`, for example, takes over six calls in
the knob handler, reads the KNOB SHIFT flag the firmware already keeps for the
envelope knobs, and reads each parameter's stored value through the
firmware's own parameter table. Mods with new menu pages or names also edit
the panel image: `sub37fw.panelpatch` adds pages, rows, option lists and small
Thumb routines after the end of the panel's code. The synth computes its own
image checksums after flashing, so no checksum patching is needed.

Patch specs (`patches/*/*.json`) hold only the patch's own words plus the
stock words it expects at each hook, so a spec can only be applied to the
release it was built for. Stock, the main image has only 284 unused words
(`knob_latch` uses 277); `hexscan` frees about 4,100 more by replacing a
library routine, and the other mods live there (about 2,600 of the 4,390
words are in use).

Background and findings: [docs/notes.md](docs/notes.md) (processors, the
parameter path, KNOB SHIFT, the update handler), [docs/format.md](docs/format.md)
(the update file format), [docs/wave-stops.md](docs/wave-stops.md)
(measurements and the latch design), [docs/mixer-levels.md](docs/mixer-levels.md)
(where the mixer levels start to distort, and the INIT level),
[docs/resonance.md](docs/resonance.md) (level lost to resonance, and the
DRIVE that restores it).

## For developers

### The tool

```
sub37fw info firmware/*1.2.0*.zip
sub37fw extract firmware/*1.2.0*.zip -o work/extract
sub37fw build firmware/*1.2.0*.zip --version 1.2.0 --main MAIN.bin -o work/build
```

`extract` writes, for each release found:

- `main_c28x_<ver>_3d8000.bin`: C28x image as little-endian 16-bit words, starting at word address 0x3D8000
- `panel_arm_<ver>_00000000.bin` and `.hex`: ARM image from address 0
- `info_<ver>.json`: header fields, including the C28x entry point
- `step3_cmd09_<ver>.syx`: the extra step-3 block (1.2.0 only)

`build` writes four step files. Step 2 is built from `--main`, from a patch
spec (`--patch`), or from stock if neither is given. Steps 1, 3 and 4 are
stock unless `--panel` gives a modified panel (ARM) image, in which case
steps 3 and 4 are rebuilt for it. The step 3 announce checksum is not checked
by the synth (tested 2026-12-06), so a modified image is announced with the
plain header sum.

### Patches

Each folder under `patches/` holds a C source, a linker command file, a
`build.py` that compiles it with TI's C2000 code generation tools, and the
resulting JSON spec. To rebuild a spec after editing the C:

```
TI_CGT_C2000=/path/to/ti-cgt-c2000_x.y.z python patches/knob_latch/build.py
```

- `knob_latch` (1.2.0): knob snapping ([The mods](#the-mods)). Needs nothing else.
- `hexscan` (1.2.0): replaces
  TI's library `sscanf`, which the firmware uses only to read the panel image's
  Intel HEX lines during an update, with a 113-word hex reader. This frees
  about 4,100 words for other mods (`docs/data/free_space_sscanf_1.2.0.json`).
  Blocks in that space use `"expect": "reclaimed:sscanf"` and need `hexscan`
  in the same build. Tested on hardware on 2026-12-06 together with
  `knob_latch`: after flashing steps 1 and 2, Moog's panel update (steps 3
  and 4) went through the new reader and completed, and the panel reported
  1.2.0.

Several patches can be combined; the tool refuses any two that write the same
word:

```
sub37fw build firmware/*1.2.0*.zip --version 1.2.0 \
    --patch patches/knob_latch/knob_latch.json \
    --patch patches/hexscan/hexscan.json -o work/build/foundation
```
- `lfo_slew` (1.2.0): the LFO slew ([The mods](#the-mods)). Lives in the space
  `hexscan` frees, so it needs `hexscan` in the same build:

  ```
  sub37fw build firmware/*1.2.0*.zip --version 1.2.0 \
      --patch patches/hexscan/hexscan.json \
      --patch patches/knob_latch/knob_latch.json \
      --patch patches/lfo_slew/lfo_slew.json -o work/build/slew
  ```

  It hooks the LFO tick's call to the waveform generator and the four
  RATE knob calls (rate and SYNC division, per bus), and stores its two
  settings in the reserved preset parameters 34 and 54 (docs/notes.md).
  `build.py --ram` builds the earlier variant (`lfo_slew_ram.json`) that
  keeps them in RAM instead: global, not saved, off at power-up.
- `lfo_range` (1.2.0): panel access to the LFOs' slow range. Each LFO has
  three ranges, but stock HI RANGE only toggles normal and HI; the slow one
  is MIDI-only (CC 76 = 0). Hold MOD 1 or MOD 2 HI RANGE for half a second
  to turn slow on (it switches while you hold); hold again, or press
  briefly, to go back to normal.
  The HI RANGE LED blinks while slow. A short press toggles normal and HI
  as before, on release instead of press. The range is the stock parameter,
  so it is saved with presets. Needs `hexscan`.
- `arp_led` (1.2.0): fixes the ARP RATE LED blinking at the tempo with the
  arpeggiator and sequencer off (a Moog-confirmed bug since 1.0.2). It now
  blinks only while the arp or sequencer is playing (on, with notes held or
  latched), in short flashes (at most 30 ms instead of half of each beat),
  since the LED cannot follow the brightness setting. 22 words; needs
  `hexscan`.
- `pgm_sources` (1.2.0): the two PGM sources ([The mods](#the-mods)). Needs
  `hexscan` and `lfo_slew`, plus a panel edit applied with `--panel-patch`:

  ```
  sub37fw build firmware/*1.2.0*.zip --version 1.2.0 \
      --patch patches/hexscan/hexscan.json \
      --patch patches/knob_latch/knob_latch.json \
      --patch patches/lfo_slew/lfo_slew.json \
      --patch patches/pgm_sources/pgm_sources.json \
      --panel-patch patches/pgm_sources/panel_edits.json -o out
  ```

  The panel image grows by 744 bytes: the longer option list, and for each
  MOD EDIT page a new template, the `SHFT LEN` row and a longer record list,
  all written after the image's end with the page descriptors repointed
  (`sub37fw.panelpatch`, `menu_rows`).
- `info` (1.2.0): a TIMING page (first called INFO), linked from line 7 of
  PRESET EDIT 2 ("TIMING >>"), with live readouts the panel cannot know on
  its own: TEMPO (BPM to a tenth), CLOCK (INT, or MIDI while following MIDI
  clock), ARP DIV (the arpeggiator's current division, named as in the
  synth's own menus) and LFO1/LFO2: the rate in Hz when free-running (at
  most 4 significant digits and 3 decimals: 0.333, 6.847, 12.35, 123.5),
  the division name (such as 1/8 or 1/4T) when synced and following the
  clock, including 8 and 4. (dotted 4 bars), which only the slow range
  (`lfo_range`) reaches.
  A small panel routine draws the names. The main processor pushes the
  values about four times a second.
  While following MIDI clock the tempo is a least-squares fit over the last
  2 seconds of clock ticks, restarted when the tempo changes, so it settles
  within about a second and does not flicker; the stock estimate wobbles
  about +-1%.
  More panel routines add the info home screen: holding MIDI (0.8 s, the
  window the stock PRESET hold uses) switches it, the home screen picker
  (fn_70e4) returns the info pages while it is on, and the MIDI menu moves
  from the press to the release. The info pages have display-only fields
  only; name, bank and preset come from a routine on the panel's text
  getter.

  ```
  sub37fw build firmware/*1.2.0*.zip --version 1.2.0 \
      --patch patches/hexscan/hexscan.json \
      --patch patches/knob_latch/knob_latch.json \
      --patch patches/lfo_slew/lfo_slew.json \
      --patch patches/lfo_range/lfo_range.json \
      --patch patches/pgm_sources/pgm_sources.json \
      --patch patches/arp_rhythm/arp_rhythm.json \
      --patch patches/info/info.json \
      --panel-patch patches/pgm_sources/panel_edits.json \
      --panel-patch patches/arp_rhythm/panel_edits.json \
      --panel-patch patches/info/panel_edits.json -o out
  ```

  TEMPO also sets the tempo: on the internal clock the menu encoder steps
  it in whole BPM (2 to 280); while following MIDI clock it is ignored.
  With KNOB SHIFT on, the ARP RATE knob snaps to whole BPM too (unshifted it
  is stock), with hysteresis so a resting
  knob does not flicker between two values, and a snapped value runs at
  exactly 60,000,000 / BPM us (the stock table interpolation is off by up
  to 0.03 BPM). That holds wherever RATE is set, so presets and MIDI land
  on the same exact tempi. The other rows are readouts: the encoder's value
  is ignored and the next update restores them. Uses three blocks of the
  freed space and a small panel routine that lets `_f` rows go past 127. It
  began as `probe`, a test build that established the display link (see
  docs/notes.md, including a `panelpatch` bug it exposed in `arp_rhythm`'s
  PRESET EDIT 1 edit, now fixed).
- `lfo_fade` (1.2.0): the LFO fade-in ([The mods](#the-mods)). Scales the
  LFO's value where the control tick feeds it to the bus (0x3DA416 /
  0x3DA42B), restarts from the note-on handler under the stock KB RESET
  condition (0x3D9DF8), takes the KB RESET handlers' press tests for the
  hold, and runs its settings and LED from the main loop (0x3EB24A).
  Settings in the spare preset parameters 59, 73, 74, 75, 78 and 123. The
  panel half adds each bus's LFO FADE page as a second page of the MOD
  CONTROL menu (`panelpatch`, `menu_extra_pages`). 566 words in six freed
  blocks; needs `hexscan`.
- `diag_pwm` (1.2.0): a diagnostic, not for everyday use. KNOB SHIFT + GLIDE
  TIME picks one of the main processor's PWM outputs and blinks it with a
  count code, which is how the output map in docs/notes.md was made.
- `wave_latch` (1.2.0): the first version, WAVE knobs only, six shapes
  without the sharktooth. Kept for reference.

The latch logic is unit-tested on the host by compiling the same C file with
the system compiler against a stand-in for the firmware's setter.

### Measurement scripts

These drive the synth over USB MIDI and record it through an audio interface
(defaults: MIDI port "Sub 37", audio device "SSL 12", input 1; see `--list`
and the options of each script). Load the init panel first (hold
PANEL/INIT), let the synth warm up, and set the input gain well below
clipping. Nothing is stored on the synth.

```
pip install -e '.[measure]'
```

On Python 3.14, `python-rtmidi` may need building without JACK:
`pip install python-rtmidi --config-settings=setup-args="-Djack=false"`.

- `python -m sub37fw.measure.stress --seconds 60`: MIDI only, no audio. A
  fixed worst case for the control-tick load diagnostic (`info`'s `--load`
  build): every mod's tick code busy, MIDI clock, a re-pressed chord and a
  stream of parameter changes; read the TIMING page during and after.
- `python -m sub37fw.measure.sweep --osc 1 --out runs/osc1`: steps WAVE
  through its range and finds triangle, saw, square and the pulse widths from
  the harmonics (`--fine nrpn` for 14-bit resolution).
- `python -m sub37fw.measure.waveshape --out runs/sharktooth`: averaged
  cycles, rise fraction and harmonics at chosen WAVE values.
- `python -m sub37fw.measure.freq --notes 57,69 --out runs/osc2_freq`:
  OSC 2 FREQUENCY at every semitone and half-semitone against the firmware's
  mapping, using OSC 1 as the drift reference.
- `python -m sub37fw.measure.modpitch --out runs/mod2_pitch`: MOD 2 PITCH AMT
  depths with a square LFO.
- `python -m sub37fw.measure.kbtrack --amounts 8192,4096,16383 --out runs/kbtrack`:
  filter key tracking with the filter self-oscillating (start with the gain
  low).
- `python -m sub37fw.measure.lfoslew --out runs/lfoslew`: checks the
  `lfo_slew` patch. Puts the LFO on pitch, tracks the pitch over time, and
  fits the slew from the shape of each cycle; stops three times for you to
  set the slew from the panel. The pitch-over-time tools are in
  `measure/pitchtrack.py` for other modulation tests.
- `python -m sub37fw.measure.presetslew --presets 1-144 --out runs/presetslew`:
  reads the slew stored in each preset (MOD 2 by default) by loading it with
  a program change, overriding only what the measurement needs, and fitting
  the result. Needs MIDI program change receive on. Presets whose own
  routing hides the test square are reported as unreadable.

Most scripts have `--simulate` to run against a synthetic synth. Results
from the author's unit are in `measurements/`.

### Analysis

`analysis/` holds the scripts used to study the firmware.
`c28x_disasm.py` needs TI's free C2000 code generation tools
(`TI_CGT_C2000=/path/to/ti-cgt-c2000_x.y.z`); `c28x_cinit.py` rebuilds the
C28x initial RAM image; `arm_periph.py` needs Capstone
(`pip install -e '.[analysis]'`).

### Tests

```
pytest
```

Tests that need Moog's firmware look for the zip in `firmware/` or in
`$SUB37_FIRMWARE`, and skip if it isn't there.

## License

MIT, see [LICENSE](LICENSE). This covers the code and documentation in this
repository only; Moog's firmware is Moog's and is not included.

Moog, Subsequent 37 and Sub 37 are trademarks of Moog Music Inc., used here
only to describe what the tools work with.
