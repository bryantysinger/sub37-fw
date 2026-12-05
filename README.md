# sub37fw

Tools for decoding, inspecting and rebuilding firmware update files for the
Moog Sub 37 and Subsequent 37.

The synth has two processors, a TI C28x ("main") and a TI LM4F/TM4C123
Cortex-M4F ("panel"). Moog's update is four SysEx files. `sub37fw` turns them
into flat images for each processor and rebuilds the SysEx from those images.
The rebuild matches Moog's 1.1.0 and 1.2.0 files byte for byte, including the
encoder's quirks.

This repository contains no Moog firmware. Download the update from Moog and
keep it local.

> **Status: research.** Nothing here has been flashed to hardware yet. Sending
> modified firmware to your synth can leave it unusable. See
> [docs/notes.md](docs/notes.md) for what is and isn't known about recovery.

## Install

```
pip install -e '.[analysis,test]'
```

## Use

Put Moog's download (for example `Subsequent_37_Firmware_v1.2.0.zip`) in
`firmware/`. That folder is ignored by git.

```
sub37fw info firmware/Subsequent_37_Firmware_v1.2.0.zip
sub37fw extract firmware/Subsequent_37_Firmware_v1.2.0.zip -o work/extract
sub37fw build firmware/Subsequent_37_Firmware_v1.2.0.zip --version 1.2.0 \
    --main work/extract/main_c28x_1.2.0_3d8000.bin -o work/build
```

`extract` writes, for each release found:

- `main_c28x_<ver>_3d8000.bin`: C28x image as little-endian 16-bit words, starting at word address 0x3D8000
- `panel_arm_<ver>_00000000.bin` and `.hex`: ARM image from address 0
- `info_<ver>.json`: header fields, including the C28x entry point
- `step3_cmd09_<ver>.syx`: the extra step-3 block (1.2.0 only)

`build` writes four step files. Step 2 is built from `--main`, from a patch
spec (`--patch`), or from stock if neither is given. Steps 1, 3 and 4 are
stock. Modified panel images are refused until the step-3 announce checksum
is understood.

## Patches

Each folder under `patches/` holds a C source, a linker command file, a
`build.py` that compiles it with TI's C2000 tools, and the resulting JSON
spec. The spec contains only the patch's own words and the stock words it
expects at each hook, so it can be applied without the TI tools, and only to
the release it was built for:

```
sub37fw build firmware/Subsequent_37_Firmware_v1.2.0.zip --version 1.2.0 \
    --patch patches/knob_latch/knob_latch.json -o work/build/knob_latch
```

- `knob_latch` (1.2.0): with KNOB SHIFT blinking, six knobs snap to musical
  stops. With shift off, and for MIDI and presets always, they are stock.
  - OSC 1 / OSC 2 WAVE: triangle, sharktooth, saw, square, 1/4, 1/8,
    narrowest pulse
  - OSC 2 FREQUENCY: semitones from −7 to +7
  - MOD 1 / MOD 2 PITCH AMT: 0, ±1, 2, 3, 4, 5, 7, 12, 19, 24 semitones. With a
    square LFO this gives in-tune trills from the note up (or down, for
    negative depths) by that interval. MOD 1's depth is scaled by the mod
    wheel by default, so its stops are exact intervals only at full wheel.
  - FILTER KB TRACK: off, 1:2, 1:1, 2:1
  The envelope knobs keep their usual shifted meanings while shift is on.
  See [docs/wave-stops.md](docs/wave-stops.md).
- `wave_latch` (1.2.0): the first version, WAVE knobs only, six shapes
  without the sharktooth. Kept for reference; `knob_latch` supersedes it.

To rebuild a spec after editing the C: `TI_CGT_C2000=/path/to/ti-cgt-c2000_x.y.z
python patches/knob_latch/build.py`.

These are unofficial modifications. Flash at your own risk, and keep Moog's
stock files to flash back.

## Measuring the WAVE stops

`sub37fw.measure.sweep` finds where triangle, saw, square and narrow pulse
fall on a unit's OSC 1 or OSC 2 WAVE control. It holds a note, steps WAVE
through its 14-bit range over USB MIDI (CC 9/41 or 14/46), records the synth
through one interface input, and scores the harmonics at each step. Square is
where the even harmonics vanish; triangle and saw are the closest matches to
their ideal spectra (saw is a broad minimum by nature).

```
pip install -e '.[measure]'
python -m sub37fw.measure.sweep --list
python -m sub37fw.measure.sweep --out runs/osc1
python -m sub37fw.measure.sweep --osc 2 --out runs/osc2
```

Before a run: load the init panel (hold PANEL/INIT), leave the knobs alone
during the run, and set the input gain so the synth peaks well below
clipping. The script sets the mixer, filter, envelopes and modulation it
depends on over MIDI. `--simulate` runs the whole thing against a synthetic
synth. Each run writes `sweep.csv`, `stops.json`, `audio.npz`,
`scores.png` and `stop_waveforms.png`.

## Checking OSC 2 FREQUENCY

The firmware maps the FREQUENCY value to semitones with a known curve (see
[docs/notes.md](docs/notes.md)). `sub37fw.measure.freq` sets OSC 2 FREQUENCY
over NRPN 487 to every semitone and half-semitone, measures OSC 2 against
OSC 1 (the drift reference), and reports how far the oscillator lands from
the firmware's target. It changes nothing stored on the synth.

```
python -m sub37fw.measure.freq --out runs/osc2_freq
python -m sub37fw.measure.freq --notes 45,57,69 --out runs/osc2_freq_pitches
```

Same setup as the WAVE sweep (init panel, gain set), plus at least ten
minutes of warm-up. Each note takes about a minute. Outputs: `freq.csv`,
`summary.json`, `freq.png`.

## MOD 2 PITCH AMT and filter key tracking

```
python -m sub37fw.measure.modpitch --out runs/mod2_pitch
python -m sub37fw.measure.kbtrack --amounts 8192,4096,16383 --out runs/kbtrack
```

`modpitch` drives MOD 2 with a square LFO and measures the two pitches it
alternates between at each PITCH AMT depth, which shows whether the square
swings ±depth or 0..+depth. `kbtrack` silences the oscillators, turns the
resonance up so the filter sings, and measures its pitch across the keyboard
at each KB AMT value. Start with the interface gain low for `kbtrack`.

## Tests

```
pytest
```

The tests look for the Moog zip in `firmware/` or in `$SUB37_FIRMWARE`, and
skip if it isn't there.

## Docs

- [docs/format.md](docs/format.md): the update file format
- [docs/notes.md](docs/notes.md): processor identification, the 1.1.0 → 1.2.0 diff, open questions
- [docs/wave-stops.md](docs/wave-stops.md): measured WAVE stops and the latch design
- `analysis/`: analysis scripts. `c28x_disasm.py` needs TI's free C2000
  code generation tools (`TI_CGT_C2000=/path/to/ti-cgt-c2000_x.y.z`);
  `c28x_cinit.py` rebuilds the C28x initial RAM image; `arm_periph.py`
  needs Capstone.

## Flashing a patched build

Use Moog's manual update procedure (SysEx Librarian, USB, 50% transmit speed). When a patch changes only the main processor (all current patches), steps 1 and 2 are enough: after step 2 the synth restarts with the patched firmware and the existing panel firmware. Tested on 2026-12-05. If the display stays blank or ARP RATE keeps blinking, send steps 3 and 4 as well to complete Moog's full procedure. Flashing Moog's stock files restores the original firmware.
