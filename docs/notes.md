# Findings and open questions

A running log. Each item says what it rests on, so it can be rechecked.

## Main processor: TI C28x

- **ISA.** The most common words include `0x7700` (C28x NOP), `0x767E` and
  `0x761F`. The image is word-addressed and starts at 0x3D8000.
- **Part family.** F2806x (Piccolo) with FPU, most likely an F28069U or
  F28069M (the USB-capable variants). Evidence: the 0x3D8000 flash base;
  dis2000 decodes FPU32 instructions cleanly throughout, and `_c_int00` sets
  RNDF32; pointers into RAM reach 0x12Bxx, which only the 100 KB-RAM parts
  have; and the code touches USB0 at 0x4000.
- **Peripherals used** (from DP page loads and pointer immediates, names from
  the F2806x memory map, see `analysis/c28x_disasm.py`): USB0, CLA, all eight
  ePWMs, eCAP, eQEP, ADC and ADC results, SPI-A, SCI-A, GPIO, CPU timers,
  PIE and the flash registers. The C28x owns the USB port, so it is the USB
  MIDI device. That fits the panel having no USB or UART: it probably gets
  MIDI and update data relayed over SPI.
- **AnalogInput** (likely the rear CV inputs; the manual lists PITCH, FILTER and VOL CV, 0 to +5 V, plus KB GATE). The assert string in `../CodeBox/AnalogInput.cpp` is
  referenced from 0x3EB563, inside a constructor-like routine at 0x3EB550.
  Only four calls set up instances (three at 0x3DD3FF to 0x3DD429, one at
  0x3E7C06). They pass float ranges of 0 to 10.0 or 0 to 1.0, and integer
  constants 900, 10000 and 100000. Four instances is far too few for the
  front-panel pots, so these are more likely the rear CV/expression inputs.
  Where the pots are read is still open.
- **Entry point.** Header words 12-13 hold the entry point. In both releases
  it points at the standard TI `_c_int00` opening. A test checks this, and
  dis2000 decodes it as MOV SP,#0x400; SPM 0; SETC OBJMODE; CLRC AMODE;
  SETC M0M1MAP; SETFLG RNDF32=1.
- **Listing.** `analysis/c28x_disasm.py` wraps the image in an ELF for
  dis2000 and annotates the result: 1,076 call targets labelled `fn_XXXXXX`
  with caller counts, strings, and peripheral names.
- **Sources.** Strings are stored one character per word. They include
  `../CodeBox/AnalogInput.cpp` (assert text, so C++), TI-style `GPIOnn` names,
  "12 T Equal Temp." and "Panel Sound".
- **Flash use.** The update programs 0x3D8000 to 0x3EFFFF (768 pages of 128
  words). 1.2.0 uses up to 0x3EFADD, which leaves about 1,300 erased words at
  the top of that range. The top sectors (0x3F0000 to 0x3F7FFF on an F2806x)
  are not part of the update; the boot-to-flash entry and probably a resident
  bootloader live there. Unconfirmed.

- **Parameter registration.** `fn_3ed26a` is called 95 times in one long
  block (0x3DCxxx), once per parameter, with AL = the parameter's NRPN number
  and XAR4 = a parameter object at a fixed offset from a base in XAR2. The
  NRPN numbers registered here run from 385 to 511. Examples: LFO 1 RATE
  (423) at +0x934, LFO 2 RATE (448) at +0xDBC, OSC 1 OCTAVE (479) at
  +0x14C2, **OSC 1 WAVE (480) at +0x14FC**, OSC 2 HARD SYNC (481) at +0x1570,
  OSC 2 OCTAVE (483) at +0x15AA, **OSC 2 WAVE (484) at +0x15E4**, FILTER
  CUTOFF (499) at +0x194A. Some manual NRPNs (402 MOD WHEEL, 445 MOD 1 PITCH
  AMT) are not in this block, so there is at least one other registration
  path.
- **Manual's MIDI tables.** CCs: OSC 1 WAVE is CC 9 (LSB 41), OSC 2 WAVE is
  CC 14 (LSB 46). The NRPN chart stops at 524 (filter EG), so amp EG and
  later parameters are missing, and its VALUE RANGE column is shifted by one
  row from OSC 2 DUO MODE to OSC 1 ON (e.g. "OSC 2 FREQUENCY 3"). The
  firmware's own registration block is the better reference.

- **Initial RAM.** `_c_int00` uses COFF-style autoinitialisation. The table
  at 0x3EE680 (1.2.0) has 115 uncompressed records (signed count; a negative
  count means a 32-bit address follows; then the data). `analysis/c28x_cinit.py`
  rebuilds the initial RAM image from it.
- **Parameter table.** 168 entries of 10 words at 0x11440, filled from cinit:
  `[index, range, ptr A (2 words), current value ptr (2), stored value ptr (2),
  on-change callback (2)]`. The index is NRPN − 400, and the ranges match the
  NRPN chart (16384 for continuous controls, 2 for switches, 21 for clock
  divisions). A callback of 0x3D8000 means none.
- **CC path.** `fn_3e482e` handles channel messages. For an ordinary CC it
  calls `fn_3eb6d0`, which maps CC → table index through a byte map in the
  MIDI object (LSB CCs 32-63 fold onto 0-31), then scales value × range/128,
  merges the LSB for 14-bit controls, and applies it via `fn_3e4798`.
- **OSC 1 WAVE path** (index 80; OSC 2 WAVE is index 84 with the parallel
  addresses in brackets):
  - current value: 0xCAEC [0xCAF0], 0 to 16383
  - on-change callback at 0x3D8CE5 [0x3D8C6B]:
    `[0xC9FA] = (value / 16384) × ([0xAA45] / 16383)` as an FPU float
    [0xCAF0, 0xAA46 → 0xC9FC]. 0xC9FA is engine object 0xC4C0 + 0x53A.
    The scale word 0xAA45 [0xAA46] is a per-unit wave calibration (below).
  - engine tick `fn_3da3fc` (object 0xC4C0) copies +0x53A/+0x53C into
    +0x540/+0x542 every pass, then adds the selected MOD DEST modulation.
  So the knob/CC base value and modulation are combined only in the tick.
  **A latch belongs in the callback**: quantize `value / 16384` (the
  `MPYF32 R1H, #0x3880, R1H` at 0x3D8CF1 [0x3D8C77], plus the same
  instruction in the sibling entries at 0x3D8CCD [0x3D8C53]), and
  modulation stays continuous.

- **Knob path.** `fn_3db90a` walks knob objects (0x22 words each from
  +0x240 of the object at 0xD080). `fn_3e7a3d` decides whether a knob's
  reading changed; if so `fn_3daf8f` sets the matching parameter index to the
  knob value (+0x20), which reaches the same setter and callback as MIDI.
- **Wave calibration mode.** For the OSC 1/2 WAVE knobs there is a special
  case: when 0xAC25 and object field +0x35CD are set, the knob reading goes
  into the scale word 0xAA45/0xAA46 instead of the parameter, the wave is
  forced to 0x3FFF (narrow pulse) and the callback recomputes. So the scale
  trims where full clockwise lands, i.e. the narrowest pulse, per unit.
  The mode is entered by SysEx command 0x26 (`fn_3db891`, via the jump
  table at 0x3EFA5C in the SysEx handler `fn_3e04a6`), which also starts a
  0.5 s timer and two blinkers. Command 0x27 calls `fn_3d9e44`, which loads
  a preset into the edit buffer, sets a few engine fields and recalls all
  parameters (an init/reset). How the scale is saved and reloaded at boot
  is not traced yet (0xAA45 = 0xA900 + 0x145, inside a settings object).
  **Do not send command 0x26 to a unit**: it is a factory calibration mode
  and saving from it could change the unit's wave calibration.

## Panel processor: TI LM4F/TM4C123 (Cortex-M4F)

Identified from the registers the code touches, found by
`analysis/arm_periph.py`:

- System control at 0x400FE000: GPIOHBCTL (0x400FE06C), legacy RCGC2 (0x400FE108).
- Flash controller FMC at 0x400FD008.
- The TivaWare/StellarisWare ROM API table pointer `0x01000010` is
  referenced, so the part has the TI ROM.
- CPACR (0xE000ED88) is written, which enables an FPU. Cortex-M4F means
  LM4F/TM4C123, not an M3 Stellaris LM3S.
- GPIO on legacy (APB) ports A, C and D, and on the AHB aperture at
  0x40059000 to 0x40061FFF (ports B, E, F, G, H and two more past H). Ports
  beyond F exist only on the larger 100/144-pin TM4C123 packages, if the AHB
  map is as I remember it; check against the datasheet. The port F LOCK
  register (0x4005D520) is used.
- SSI0 (0x40008000), Timer1 (0x40031000), SysTick and VTOR.
- No references to USB0 (0x40050000) or UART0-2. That suggests the panel does
  not own the USB port, and it gets MIDI and update data over SSI or GPIO,
  probably from the C28x. Unconfirmed.

Flash size is not pinned down. TM4C123 parts have 128 or 256 KB, so there is
likely plenty of room above the 62 KB image.

The C28x flashing UI ("Sub37 Bootloader", "Erasing Flash / Sector: %c", page
counters, MIDI/packet error messages) lives in the panel image and moves with
it between releases, so it is part of the panel application. How the panel
reprograms its own flash during step 4 (a RAM-resident routine, ROM calls, or
a separate region) is open, and it matters for brick risk.

## 1.1.0 → 1.2.0 diff

- Main: same programmed range. The used space grew by 0x140 words and the
  entry point moved by +0x220 words. Only about 15% of words line up in long
  identical runs, because C28x code uses absolute call addresses and any
  relocation changes them. A useful diff needs disassembly with addresses
  normalised.
- Panel: 61,936 → 62,008 bytes. About 57% of bytes line up in long runs,
  mostly shifted by +8 or +52 bytes. The bootloader UI strings moved by +52.

## Open questions

1. Panel announce (`0x31`) header checksum rule. It is not the header sum: the
   excess over the sum is 0x335 in 1.1.0 and 0x32A in 1.2.0. Until it is
   understood, `sub37fw build` refuses modified panel images.
2. Header words 5, 6, 7 and 10.
3. The 756-byte command `0x09` block in 1.2.0 step 3 is the size of a
   single-preset dump. It uses the same three-byte word encoding after a
   20-byte prefix. What does it write?
4. Whether the unit checks record checksums the way the encoder computed them
   (the panel n+1 quirk).
5. Exact ARM part number, and which chip scans the front-panel pots. The
   ARM image has no references to the TM4C ADCs either, so the pots may go
   through an external ADC or multiplexers.
