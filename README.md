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

`build` writes four step files. Step 2 is built from `--main`, or from stock if
omitted. Steps 1, 3 and 4 are stock. Modified panel images are refused until
the step-3 announce checksum is understood.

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
