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
- **Flash use.** The header announces 0x3D8000 to 0x3EFFFF (768 pages of
  128 words); the records cover 0x3D8000 to 0x3EFBF9. 1.2.0's code and data
  end at 0x3EFADD, so **0x3EFADE to 0x3EFBF9 (284 words) is the free space a
  patch can use**. The update handler rejects records outside
  0x3D8000-0x3EFBF9, and 0x3EFBFA-0x3EFBFF hold the image sum and a
  valid flag (see "Update handler"). An earlier estimate of about 1,300 free
  words counted that reserved tail and the unsent pages; it was wrong. The
  top sectors (0x3F0000 to 0x3F7FFF on an F2806x) are not part of the update.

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
- **Settings with few values take the plain index over NRPN**, not a value
  scaled to 0-16383: SLOPE (NRPN 502) is set with 0-3, a switch with 0-1,
  the envelope trigger source (526/548) with 0-2. Confirmed on hardware
  2026-12-12 (the resonance script's slope check falls back to the plain
  index when scaled values do not change the slope).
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

- **OSC 2 FREQUENCY** (index 87, NRPN 487, CC 12/44, 14-bit). Callback
  0x3D8BE9 → `fn_3d8bbe` writes a float semitone offset to engine +0x54A:
  `R * g(v)`, where R = 7.0 (0x40E0) normally and 36.0 (0x4210) when engine
  fields +0x5BA == 0, +0x5B9 != 0 and +0x5C5 == 0 (the manual's KB CTRL off
  case). `fn_3d8b8c(v, k = 2.0)` is a shared bipolar curve (13 callers):
  t = (v - 8192)/8191 above centre, (8192 - v)/8192 below, g = ±k t/(k + 1 - t),
  so it is finer near centre; v = 16383 is forced to exactly +1. The divide
  is assumed from `fn_3ecf84` (library routine, not traced). Semitone values
  for R = 7: −7 0, −6 819, −5 1725, −4 2731, −3 3855, −2 5120, −1 6554,
  0 8192, +1 9830, +2 11264, +3 12528, +4 13653, +5 14659, +6 15564, +7 16383.
- **`fn_3d8b8c` callers.** The same curve with k = 0.25 (0x3E80) serves the
  MOD amounts: PGM AMT (NRPN 444/469), PITCH AMT (445/470) and FILTER AMT
  (446/471), MOD 1 callbacks around 0x3D9155-0x3D919C, MOD 2 around
  0x3D8D3B-0x3D8D82. PITCH AMT is then multiplied by 60.0 (0x4270), so the
  depth reads as ±60 semitones at the ends if the unit is semitones (to be
  confirmed with `measure.modpitch`): +1 8832, +2 9397, +3 9898, +4 10348,
  +5 10752, +7 11450, +12 12743, +24 14493 (negative depths mirror below
  8192). FILTER AMT and PGM AMT are stored without a further scale.
- **FILTER KB AMT** (NRPN 504, callback 0x3D88CE → `fn_3d88b4`): linear,
  ratio = value / 8192 stored at engine +0x55C; values from 16380 up are
  forced to 2.0. So 1:1 is exactly 8192 (CC 22 = 64).
- **Knob path.** `fn_3db90a` walks knob objects (0x22 words each from
  +0x240 of the object at 0xD080). `fn_3e7a3d` decides whether a knob's
  reading changed; if so `fn_3daf8f(AL = parameter index, AH = raw value
  0-16383, XAR4 = object)` posts the same type-8 message MIDI NRPN does, so
  knob and MIDI values share units. The OSC 1 WAVE call is at 0x3DBAA7
  (index 0x50) and OSC 2 at 0x3DBACF (index 0x54), both after the
  calibration-mode branch.
- **KNOB SHIFT.** The flag is object field +0x35A5 (0x10625), nonzero while
  the button blinks. `fn_3db36c` toggles it, clears +0x35A6, starts or stops
  the blink timer and calls `fn_3db29e` (the LED); `fn_3dd3b3` is the blink
  callback. `fn_3db7b3` and `fn_3dc612` turn it off when it is on (called from
  several UI paths), and `fn_3dcc4a` clears it at start-up. The only reader
  outside those is the knob walker: each of the eight envelope knobs picks
  its normal or shifted index with it (0x69/0x6D, 0x6A/0x6E, 0x6B/0x6F,
  0x6C/0x70 for one envelope, 0x7F/0x83 to 0x82/0x86 for the other). The
  whole feature lives on the C28x.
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

- **Update handler.** The C28x receives the update itself: the SysEx handler
  `fn_3e04a6` reaches `fn_3e7791` (dispatch on header type 0x12/0x31...),
  `fn_3e757f` erases 0x3D8000-0x3EFFFF through the boot-ROM flash API
  (0x3FFEBB, 0x3FFEDF), and `fn_3e76fa` programs each record. After the last
  record it sums the words 0x3D8000-0x3EFBF9 (32-bit add) from flash and
  programs the sum at 0x3EFBFC; 0x3EFBFE is a valid flag. At boot
  `fn_3eb128` → `fn_3e785b` re-sums the image and records the result. Because
  the stored sum is computed on the unit from what was written, a patched
  image needs no checksum work on our side. How the code doing the erase
  survives erasing its own sector (RAM copy or otherwise) is not traced.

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
6. Recovery if the main application cannot run: the update receiver is in
   the application, so a patch that breaks boot or the SysEx path would need
   another route (a resident loader above 0x3F0000, or the F2806x boot-ROM
   modes). Patches should leave start-up, MIDI and SysEx code untouched.
   Partly answered 2026-12-15 (see "Panel side of bootloader mode"): the
   panel never starts bootloader mode; the main chip's resident loader
   (above 0x3F0000, in no update file) announces it. Moog's power-on entry
   (Filter Cutoff and Fine Tune at minimum, pitch wheel held up while
   switching on; text in the automatic updater's executable) did not work
   on a unit whose main application hangs at start-up.

## Findings, 2026-12-06

- **Panel update parser (reclaimable space).** `fn_3eb890` reads each Intel
  HEX line of the panel image (step 4) with a full scanf-style parser:
  `fn_3ed534(buf, "%2X%4X%2X", ...)` for the header (it expects 3 fields) and
  `"%2X"` (0x3EF92E) for each data byte, four calls in all. Nothing else uses
  the parser. `analysis/c28x_reach.py` finds **4,106 words in 18 blocks**
  reachable only through it (largest 1,689 words at 0x3E40C8); the map is in
  `docs/data/free_space_sscanf_1.2.0.json`. Roots: the entry point, every
  address-loading immediate in reachable code (iterated to a fixed point),
  and every 32-bit value in flash or the initial RAM image that lands on an
  instruction. Checked: no retained code calls, branches into, or loads an
  address inside those blocks, and no stored pointer points into them; the
  only references are the four parser calls. Code sitting among the parser's
  routines but used elsewhere, and therefore excluded: fast-call helpers at
  0x3ED7D9 and 0x3EDA77, and four interrupt handlers at 0x3EC588, 0x3EC5C1,
  0x3EC5FC and 0x3EC635 registered by `fn_3e6ec7` (serial link set-up).
  0x3EDA27 is an unreferenced (dead) routine.
- **Announce checksum (step 3) appears unchecked.** The 0x31 branch of
  `fn_3e7791` reads only the line count (word 2) and image length (words
  12-13); `fn_3e62f5` resets the panel processor and stores those two values.
  No code compares header word 14. **Confirmed on hardware 2026-12-06:** a
  full update with Moog's step 3 re-stamped with the plain header sum
  (0xFA45 instead of 0xFD6F) and stock step 4 completed, and the panel booted
  1.2.0. Modified panel images can therefore be built (`--panel`); the
  announce header carries the new image's line count and length and the plain
  sum.
- **1.2.0 step 3 extra block** (command 0x09) is a preset dump named
  "Init Preset": the 1.2.0 update also rewrites the INIT preset.
- **LFOs** are objects in RAM at synth object +0x7EA (MOD 1) and +0x858
  (MOD 2), reset on note-on when KB RESET is set (flags +0x5B2/+0x5B4).
  `fn_3e7e13` is a phase-accumulator generator with a ten-way shape switch;
  the S&H shape has not been located yet.
- **Random number generator:** the C library LCG (x * 1103515245 + 12345)
  appears four times: `fn_3d9d0b` (per-note VARIANCE detune, stored at
  +0x672/+0x674), the NOISE LFO case of the PGM source switch `fn_3da088`
  (12 cases in the manual's order), `fn_3dae1b` (a bit generator, likely arp
  or sequencer), and `fn_3da86d`.
- **Hidden "randomize patch":** `fn_3da86d` sets parameters 0x11-0x94 to
  random values and writes a random preset name. The button handler
  `fn_3dbe1b` calls it when two buttons (objects at +0x2726 and +0x2806) are
  pressed together, after turning KNOB SHIFT off. The buttons are KNOB SHIFT
  and MUTE (confirmed on hardware 2026-12-12: each press of the pair gives
  random knob and switch settings).
- **ARP RATE LED dimming bug** (Moog-confirmed, 1.2.0): not yet traced. Start
  from the global LED brightness parameter the editor sets.
- **`hexscan` (sscanf replacement).** `patches/hexscan/hexscan.c`, built with
  `--abi=coffabi` so a variadic call receives the buffer in XAR4 and the
  format and output pointers on the stack, as the stock call sites pass them
  (format at entry `*-SP[4]`, outputs at `*-SP[6]`, `[8]`, `[10]`). 113 words
  at 0x3E40C8 (entry 0x3E40D7); the four `LCR 0x3ED534` in `fn_3eb890` become
  `LCR 0x3E40D7`. Host tests parse every line of the 1.1.0 and 1.2.0 panel
  images identically to a reference parse. The parser is TI's run-time
  library `_scanfi.c` (its conversion string `"diouxp"` is in the image); the
  firmware was linked with full printf/scanf support, so floating-point
  parsing and 64-bit software float routines came along. Confirmed on
  hardware 2026-12-06: a full panel update (steps 3-4) through `hexscan`
  completed and the panel booted 1.2.0.
- **First modified panel image, 2026-12-06.** Both "ARPEGGIATOR" strings in
  the panel image (0x9F78, the PRESET EDIT menu entry, and 0xA1C6, its
  submenu title) changed to "ARPEGGIATOX", built with `--panel` and sent as
  steps 3 and 4 only (no steps 1-2): step 3 was accepted on its own, the panel
  flashed and booted, and both strings showed the change. So the panel
  firmware does not verify its own contents at start-up, and the image
  builder (HEX lines, stale-buffer padding, record checksums, plain-sum
  announce) is correct on hardware. Panel recovery after a broken panel image
  is still untested; the expected route is re-sending stock steps 3 and 4.
- **LFOs.** One control tick runs both LFOs: CPU timer 1 (period 75 us,
  13.33 kHz; ISR at 0x3ED5D9, vector set in `fn_3ea9ad`) calls `fn_3da84f`
  → `fn_3da3fc` → `fn_3eab53` once for MOD 1 (LFO object at synth +0x7EA,
  0xCCAA) and once for MOD 2 (+0x858, 0xCD18). `fn_3eab53` calls the
  generator `fn_3e7e13` (its only caller) on the LFO object +0x24 and stores
  the float result at LFO +0x6C. Generator fields (16-bit words): +2 shape
  code, +0x14 phase increment, +0x16 phase, +0x18 period in phase units
  (the phase saturates at 100,000,000). The panel shape set by `fn_3eaa62`
  maps triangle 0 → code 6, square 1 → 5, saw 2 → 2, ramp 3 → 3, S&H 4 → 9;
  the same function sets the output range (triangle and S&H −1..+1 with
  LFO +0x68 = 1; square, saw and ramp 0..1), which is why a square LFO on
  pitch swings from 0 to +depth. S&H takes a new value on the tick after the
  phase wraps. At 13.33 kHz an LFO near its top rate gets only a handful of
  samples per cycle, held between ticks (unmeasured; the likely source of
  the harsh audio-rate sound).
- **KNOB SHIFT and RATE.** Stock KNOB SHIFT does not change the RATE knobs;
  their setter calls are at 0x3DB9D2 (MOD 1, index 0x17) and 0x3DBA3B
  (MOD 2, index 0x30). With SYNC on, the walker sends a clock division
  instead: the raw reading (object +0x30A / +0x392) goes through
  `fn_3e4d0e` and the table at 0x3EF890 to parameter 0x1B (0x3DB9C3) or
  0x34 (0x3DBA2C). `patches/lfo_slew` hooks all four calls.
- **Free RAM.** The stock image's RAM use (DP pages, immediates, flash
  pointers, the C init image) ends at about 0x12B56 in L8; nothing refers to
  0x12C00-0x13FFF. RAM is not cleared at reset. `lfo_slew` keeps 6 words at
  0x13FF0 behind a magic word.
- **Programmable mod sources (PGM SRC), traced 2026-12-06.** Parameters 41
  (MOD 1) and 66 (MOD 2), range 13 in the parameter table (word 1 of the
  entry; the 1.2.0 manual's NRPN table still says 8). On the C28x,
  `fn_3da088` (called twice from `fn_3da3fc`, once per bus, AH = bus) is the
  source switch: case 0 (FILT EG) and anything above 12 take the default
  path; cases 1-12 go through a 12-entry jump table at 0x3EFAB4
  (`CMPB AL,#0xB` at 0x3DA08B, `MOVL XAR7,#0x3EFAB4` at 0x3DA08E). Each case
  returns the source value as a float in R0H. Case 4 (NOISE LFO) is the LCG.
  On the panel, menus are data tables of (layout word, string pointer) pairs;
  MOD 1 EDIT is at 0xB578 and MOD 2 EDIT at 0xB618. The PGM SRC value item
  points to the option string at 0x9E34 (pointers at 0xB588 and 0xB628):
  `_*` then 8-character names separated by `|`. The panel's value formatter
  (0x474E) counts the `|` with `fn_92dc` and converts the 14-bit value to an
  option index with `fn_8d88(lo, hi, v)` = lo + round(v·(hi−lo)/16383). So
  the panel takes its option count from the string and the C28x from the
  parameter range; adding sources means a longer string (moved to free
  space, both pointers updated), a larger range on both parameters, and a
  longer jump table on the C28x.
- **PGM SRC and the bus LFO.** With SOURCE on F.EG/PGM, `fn_3d91b4` (MOD 1)
  and `fn_3d8ec0` (MOD 2) reconfigure the bus's own LFO generator: PGM SRC
  SINE LFO (3) sets it to sine (code 7), NOISE LFO (4) to noise (code 4), and
  every other value parks it (shape 5, code 0: the phase stops wrapping). So
  the "extra" sine and noise LFOs are the bus LFO itself, still on RATE.
  `patches/pgm_sources` therefore keeps its own phase from the generator's
  increment and period. Its panel half is the first panel image larger than
  stock (62,154 bytes against 62,008); Moog's 1.1.0 to 1.2.0 panel grew by
  72 bytes, so the updater handles other lengths, but this size is untested.
- **MOD LED and the bipolar flag.** `fn_3d8e81` sets synth +0x546 (MOD 1)
  and +0x547 (MOD 2) to the bus source's polarity: the LFO's own flag
  (+0x68: 1 for triangle and S&H) for LFO shapes, and for F.EG/PGM 1 only
  when PGM SRC is SINE or NOISE. `fn_3da3fc` then drives the LED with
  (x+1)/2 when the flag is set and x otherwise, so a bipolar source without
  the flag leaves the LED dark for its negative half. The flag does not
  change the modulation itself.
- **PWM outputs, mapped on hardware 2026-12-07 with `patches/diag_pwm`.**
  The C28x drives 14 output objects on ePWM1-8 (bound in `fn_3da9d5`,
  updated through `fn_3e9052` into the float table at 0x1500) plus a
  separate value at 0x1520. By blink code (entry n blinks n+1 times), with
  a held note and an ordinary patch: entry 1 is the MOD 1 rate LED and
  0x1520 the MOD 2 rate LED; entry 9 is MULTIDRIVE (also traced from the
  DRIVE parameter, `fn_3d8a03`); entry 11 switches in a lower octave (SUB
  OSC level); entries 0, 2, 3, 4, 6, 7, 10, 13 and 14 gate or change the
  audio (mixer and VCA-type levels, not yet told apart); entries 5, 8 and
  12 had no audible effect in that patch. No entry reaches the arpeggiator
  RATE LED: it is a plain pin, GPIO 58 on the main processor (see "ARP RATE
  LED" below), not a panel LED as first concluded here. The MOD 2 LED reaches its PWM without the LED-object path the
  MOD 1 LED uses, a candidate for the old "MOD 2 LED is choppy" reports.
- **Presets and the reserved parameters.** Each parameter's table entry
  points (words 6-7) into a stored-preset copy at 0xA5C0, a fixed 0x2473
  below its current value; NRPN 434 and 454, "reserved" in the manual, are
  full 14-bit entries with slots there (0xA65E, 0xA663) and a do-nothing
  callback, and no code reads them by address. The preset dump (the 1.2.0
  step 3 "Init Preset" block, 244 words) is a packed encoding, not a copy
  of that struct: the name two characters per word, small parameters as
  bit fields, 14-bit ones one per word. Whether the two reserved slots are
  in it is not yet known; `lfo_slew --preset` tests it on hardware.
- **Reserved preset parameters confirmed (2026-12-07).** With `lfo_slew`
  storing slew in parameters 34 / 54, a preset saved with slew recalls it,
  also after a power cycle. `measure.presetslew` over all 256 presets read
  MOD 2's slot (NRPN 454) as 0 for every readable factory preset (104 of 1-144;
  40 have routing the test cannot see through) and for every Init slot, and
  found exactly the one user preset saved with slew (bank 10, preset 1,
  s = 0.089). Messages sent back to back after a program change were
  sometimes dropped; the script spaces them 4 ms apart.
- **Slew over MIDI works through the stock path (2026-12-07).** NRPN 434 /
  454 set the slew with no extra code: the firmware's generic NRPN handling
  covers the reserved parameters. (CC 99 = 3 with CC 98 = 50 or 70; an
  earlier test sent CC 98 = 54, which is NRPN 438, MOD 1 CTL4 AMT, and
  looked like a failure.)
- **Spare preset parameters (2026-12-07).** The parameter table's entries
  with the do-nothing callback 0x3D8000 include the manual's "(RESERVED)"
  rows. Full 14-bit ones besides 34 and 54: 29, 31, 32, 33 (NRPN 429,
  431-433) and 56, 57, 58, 59 (456-459), plus 75 and 78; smaller-range ones:
  14, 39, 64, 73, 74, 76, 77. A DP-tracking scan of the C28x code finds no
  direct reads of their current values (as for 34 and 54). That they are
  stored in presets is shown for 34 and 54 (slew) and 33 and 58 (SHFTRG
  length), and the panel menu edits 33 and 58 and shows their values.
- **Panel menu structure (2026-12-07).** A menu page is a 12-byte descriptor
  (template string, two counts packed as 0xNNNNMMMM, record list), e.g.
  MOD 1 EDIT at 0xBBD0: template 0xA7DC ("\iMOD BUS 1" and one line per
  row, `_` marking value fields), 0x50005, records at 0xE810; MOD 2 EDIT at
  0xBBE8 (0xA8A8, 0x50005, 0xE874). A record is 20 bytes: type (0x270 for an
  editable value, 0x16c a submenu link, 0x172 an action), pointer to the
  row's label item, parameter number (main-processor index, 0x400+ for
  globals, 0xFFFF for BACK/links), link target, handler word 0x903600. An
  item is (layout, string pointer), the label item followed by its value
  item; layout = width << 16 | x << 8 | line, e.g. PGM SRC: 0x80002 and its
  value 0x84002. MOD EDIT pages use lines 2-5 and BACK on line 7, so line 6
  is free. `fn_4684` converts an edited value for the record's parameter:
  a few parameters have hard-coded ranges (bend, transpose, PGM DST); the
  rest go by the value string's type, `_*` giving an option index
  (`fn_8d88` over the `|` count), `_D`/`_p` the raw 14-bit value, `_d` the
  value >> 7. It then posts (parameter, value) through `fn_77d6`. So a new
  row with a `_*` option list needs only data: strings, two items, a
  relocated record list and a new template.
- **SHFTRG length row (2026-12-07, on hardware).**
  `pgm_sources` now has SHFTRG (13) and RND.WALK (14); the loop length is
  parameter 33 (MOD 1) or 58 (MOD 2), edited from a `SHFT LEN` row on line
  6 of each MOD EDIT page. The menu sends the option index 0-30; values
  above 30 (MIDI) are scaled to the same 31 lengths. State moved to RAM
  0x13E00 (148 words, magic "PGM2"); `diag_pwm` moved to 0x3E43A0 to stay
  clear of the larger code. The panel startup copies its init table up to
  0xF238, the stock image's end, so data appended after it is not touched.
  On the unit: the row draws on both pages, the cursor moves through it, the
  value survives leaving the page, and presets save and restore it. Stored
  0 means length 2 (Init and older presets); moving 8 to the front of the
  list was rejected to keep the numbers in order.
- **KB RESET (2026-12-07).** The note-on code (around 0x3D9DD0) checks
  each bus's KB RESET flag (synth +0x5B2 MOD 1, +0x5B4 MOD 2) and, for the
  first note or when +0x59B is set, calls the LFO reset `fn_3eab81` with the
  LFO object: at 0x3D9DE0 (MOD 1) and 0x3D9DF2 (MOD 2), its only callers.
  The condition, traced 2026-12-12: AR3 = the first-note flag +0xA6A (set
  when the note opened gate 0xA68 from closed, i.e. no key was held), or,
  when the arp is on (0xA357) and STEP 1 RESET (+0x5A4, parameter 16) is
  set, the arp's own first-step flag (DP 0x296 @0x15); the reset runs when
  AR3 == 1 or +0x59B is set, and +0x59B is amp EG MULTI-TRIG (parameter
  135, NRPN 535). So stock KB RESET does not reset on legato notes unless
  amp MULTI-TRIG is on. `lfo_fade` restarts its fades on the same test.
  `fn_3eab81` calls `fn_3e8b18` (the clock-sync side) and, when the LFO's
  +0x5E pointer reads 0 (not synced), `fn_3e7f82` on the generator.
  `pgm_sources` takes both calls (`pgm_kbr1/2`), sets a flag in its state
  (0x13E04 + bus) and continues into `fn_3eab81`. Related generator
  helpers: `fn_3e7d72` sets the phase to a fraction of the period,
  `fn_3e7e10` sets it raw, `fn_3e7db6` sets the period and rescales the
  phase (why rate changes rewrite it).
- **Note-on handler and PING (2026-12-07).** `fn_3d9d30` (XAR4 = synth
  object) handles a note: unless +0xA90 is set, it stores the note number
  as a float at +0x530 and the velocity, scaled by 1/127, at +0xA6E (on the
  path where AR5 = 0), updates the filter and amp EGs (`fn_3e5b14` with
  +0x6C6 and +0x758), does the KB RESET calls, and on every path calls the
  VARIANCE routine `fn_3d9d0b` at 0x3D9DF8. `pgm_sources` took that call
  (`pgm_note`) to strike its PING source on every note, until PING was
  removed (2026-12-10); the hook point stays useful for per-note work. Each mod bus has a third destination knob
  (MOD n AMT) with a DEST button: OSC 1 WAVE, OSC 2 WAVE, both, VCA LEVEL,
  NOISE LEVEL, the other LFO's RATE, and EG TIME/PGM; the panel's 87-entry
  destination list (table 0xD858, names at 0xC648) is only the EG TIME/PGM
  position's choices.
- **VCA LEVEL modulation (2026-12-07, on hardware).** With PING on a bus
  and DEST on VCA LEVEL: amp EG sustain 0 gives only the EG's click (the
  modulation cannot open a closed VCA); fully open, positive modulation has
  no effect (already at full) and full negative modulation dips the level
  only a little at full velocity. So it scales the EG's level within a
  limited range. The DEST pointer `fn_3d8dd9` returns 40-word modulation
  target objects (0x11620 + 0x28 k: DEST 2 -> 0x11760, 4 -> 0x11788,
  5 -> 0x11800; 0 picks 0x11620/0x11648 by OSC; 1 and 3 return 0 and are
  handled elsewhere, VCA LEVEL likely one of them).
- **VCA gain (2026-12-08).** In the per-tick code at 0x3DA6E9: VCA level =
  clamp(base + MOD 1 VCA mod (synth +0x0E) + MOD 2 VCA mod (+0x16), 0, 1),
  stored at +0xA8C and multiplied by the amp EG's output at 0x3D972D. The
  base (+0xA8A) is parameter 158 / 16384, which the panel calls PRESET VOL
  (PRESET EDIT 2, percent); Init writes 1.0. Presets at full volume leave
  no room above, so only negative VCA LEVEL modulation does anything (the
  long-standing forum complaint). DEST values: 0 = other LFO's rate,
  1 = VCA LEVEL, 2 = OSC 1 WAVE, 3 = both, 4 = OSC 2 WAVE, 5 = NOISE,
  6 = EG TIME/PGM (the manual's CC values 0, 18, 37, 55, 73, 91, 110).
  The bus's dest amount x source lands per DEST in the switch at 0x3DA49E
  (MOD 2) / 0x3DA7B4 (MOD 1).
- **Arpeggiator (2026-12-08).** Object at 0xA300; its clock is a
  clock-division generator at +0x24 (0xA324, the LFO SYNC machinery). The
  per-tick routine `fn_3dfd53` (called from 0x3EB24D) ends the note at its
  gate time (`fn_3df51f`; swing alternates two gate lengths), runs ratchets
  (`fn_3df382`), and when the clock says a step is due (`fn_3e8bab` on
  +0x24) calls `fn_3df596` at 0x3DFDE5 to advance and start the next note.
  `fn_3df596` does nothing unless +0x57 (arp on) and +0x49 (notes held) are
  set. Parameters: 12 GATE LENGTH (`fn_3dfcd9`), 13 CLOCK DIV
  (`fn_3dfd3a`), 15 SWING, 16 STEP1 RESET, 7 END NOTES. `arp_rhythm` wraps
  the 0x3DFDE5 call. Menu: ARPEGGIATOR page 0xBB40 (full); PRESET EDIT 1
  (0xBC84) holds the links on lines 2-5 and KB TRNSPOSE on 6, so line 7 is
  free and ARP RHYTHM's link goes there. A link record is (0x16C, item,
  0xFFFF, pointer to (1, page), 0); BACK is (0x172, item 0xB0C4, 0xFFFF,
  0, 0). The low half of a page's counts word is the records plus any
  template-only fields (PRESET EDIT 1's page number, the SYSEX page's
  extra field).
- **Main-panel link.** SPI, panel as master, full duplex: every 4-word
  frame the panel clocks out carries one frame back from the main. Both
  ends use the same layout and both mark word 0 with bit 15. Idle frames
  are all zero (or word 0 = 0x7FFF) and are dropped.
  - Frame: w0 = 0x100 | kind; w1 = id (bits 0-9) | namespace flag (bit 10)
    | value bit 15 (bit 13) | value bit 31 (bit 14); w2 = value bits
    16-30; w3 = value bits 0-14. Kinds, panel->main: 0/1 get (int/float),
    4 set float, 5 set int, 0x7F command (sub-command in w1 low byte, 28
    entries, jump table 0x3EFA24). Main->panel: 0x81 int value, 0x80 float
    value. Headers whose high byte is not 1 are routed by w0 & 0x7F through
    a handler table at 0x11B40 (MIDI-like traffic, not traced). w0 = 0x31B0
    is a special panel-side case (flag at +0x1484, not traced).
  - Main side: SPI-B (0x7740) slave, RX FIFO interrupt at 4 words; ISR at
    0x3ED6A6 (PIE group 6) calls `fn_3e4dd6(link)`, link = *(0x11B02) =
    0x11C40. It reads one frame into an RX ring at link+0x244, sets
    link+0x254 (panel alive), and writes the next frame from the TX ring at
    link+0x24A (or zeros) to SPITXBUF. `fn_3e4fa4` drains the RX ring and
    dispatches. Set (kinds 4/5): flag 0 -> `fn_3dcb7c(id, value)` on the
    synth parameter object 0xD080, flag 1 -> `fn_3e26cd` on 0xA900 (a second
    namespace, not traced). After a set or get the main echoes the
    resulting value back (`fn_3e4f2d`).
  - Main send API: `fn_3e4ec7(0x11C40, ACC = value, AR5 = namespace flag,
    *-SP[1] = id)` queues a 0x81 int frame; `fn_3e4efb` the float version.
    Dropped silently until the panel has been heard from (link+0x254), but
    once the link is up, `fn_3e4e8e` WAITS in a loop while the TX ring is
    full (ring at link+0x24A: +2 size, +3 read index, +4 write index), and
    the ring drains only as the panel clocks frames. Stock code rarely sends
    unasked, so it never fills the ring; a mod that streams values must
    send only when the ring is empty, or the main loop hangs whenever the
    panel pauses the link (seen on hardware: the first `probe`, 3 frames
    every 250 ms, froze display, buttons and audio when PRESET was held). 33
    call sites. `fn_3dcb7c` (parameter set) clamps, stores, applies and
    reports the value. The arp tick `fn_3dfd53` sends status ids on change
    only, using shadow copies: 0x106 = arp running (+0x57, shadow +0x0A),
    0x107 = notes held (+0x49, shadow +0x4A). This is the template for any
    new readout (BPM etc.).
  - Panel side: SSI0 sender/receiver at 0x4D1C (waits for a bit-15 word,
    reads 4, queues RX, then writes its own frame), link object
    0x20002E2C. Main loop at 0x5908 pops RX frames into `fn_60d4`, which
    turns 0x80/0x81 frames into ('f'/'i', value) and stores them with
    `fn_4280` in a 256-entry open-addressed hash cache keyed by id
    (murmur3 fmix32, 20-byte entries, LRU list at +0x1420, evicts when
    full; ids 0x200-0x22F, 0x409, 0x5FF and 0x600-0x70F go to fixed slots
    instead). `fn_522c(out, obj, type, id)` reads the cache and on a miss
    asks the main for the value (`fn_7654`, a get) and returns not-valid.
    UI predicates read status this way, e.g. `fn_8c18` = get(0x106) != 0,
    `fn_8b88` = get(0x107) != 0.
  - So a value the main pushes under an unused id lands in the panel cache
    with no panel change. Still open: whether the current page redraws when
    a cached value changes or only on input. (It redraws by itself: tested
    with the `probe`, now `info`.)
  - Row rendering (`fn_2510` area, 0x2510-0x29C0) switches on the value
    string's second character: `_*` option index, `_D` printf with the rest
    of the string as the format (`fn_7bb6`, e.g. "_D%5d", used by the
    stock PRESSURE CAL rows), `__` plain
    "%d", plus `_d`, `_f`, `_p`, `_s` (not traced). The value comes from
    `fn_986c` = `fn_824a`, the cache getter. The text goes into an 8-byte
    buffer at sp+0x38 of the row drawer (frame 0x50 from 0x23DC), with live
    locals at sp+0x40..0x44 read right after: output must stay within 7
    characters ("%7d" at most; stock rows use "%5d").
  - **Page descriptor counts, corrected 2026-12-09.** A descriptor is
    (template, rows << 16 | records, record list), not records/slots. The
    first `rows` records are the rows (BACK last, if any); the remaining
    `records - rows` are display-only fields, type 0x269, e.g. the page number
    in "PRESET EDIT 1._" (id 0x1011; GLOBAL MENU 3 has three). `fn_9148`
    bounds a record index by `records` (desc +4) and returns list + 20 x i.
    `panelpatch` used to copy only the rows when it relocated a list, then
    raised both counts: the page lost its trailing field and the menu read
    one record past the new list. For PRESET EDIT 1 (ARP RHYTHM link) that
    record fell at the end of the pgm+arp image (0xF764): erased flash, or
    zeros, were tolerated ("1._" lost its page number), but any data
    appended after it (every probe variant) hung the panel, and with it the
    keys and sound, as soon as PRESET was pressed. Fixed in `panelpatch`
    (all records copied, new rows inserted before the trailing fields);
    `tests/test_probe.py` checks every edited page with junk appended.
  - **More row types, 2026-12-09.** `_f` (case at 0x2574) reads the value with
    `fn_8af6`, the float getter: a cached float as is, a cached int
    converted (signed for 'i', unsigned otherwise); then sprintf with the
    rest of the string as the format, e.g. "_f%5.1f" (no stock row uses
    `_f`). On a cache miss the main answers a float get with a 16-bit
    parameter value converted to float (`fn_3e4f2d`), at most "65535.0"
    under "%5.1f": 7 characters, so it fits the 8-byte buffer. For ids
    0xA8-0x1FF other than 256-263 (arp state) the getter `fn_3dcbe0`
    returns 0 (0x3DCC48), so rows on such ids show 0 until the first push;
    "%7.3f" is safe there but would not be for a real 16-bit parameter. `_*` prints
    option number `value` itself (`fn_6ffa` -> `fn_864e` walks the '|'
    list, bounded), with no 14-bit scaling, so a pushed index shows as is.
    The main's float frame sender is `fn_3e4efb` (kind 0x80): XAR4 link,
    R0H value, AL namespace flag, AH id. The 21 clock-division names, in
    the order of the ticks table at 0x3EF87B, are the stock option string at
    panel 0x98BC ("4", "2.", "2", "1.", "1", "1/2.", "1T", "1/2", "1/4T.",
    "1/2T", "1/4", "1/8.", "1/4T", "1/8", "1/16.", "1/8T", "1/16", "1/16T",
    "1/32", "1/32T", "1/64T"). The arp's current division index is its
    clock follower's +0xC (arp +0x30), set by `fn_3e8b42` from CLOCK DIV on
    the internal clock and from RATE when synced.
  - So a numeric readout row needs only a `_D` string, at most "%7d", with
    values kept to 7 digits by the sender; `sub37fw.panelpatch` rows take
    `"format"` and `"width"` in place of `"options"`. Rows are still type 0x270 (editable):
    turning the encoder on one sends a set, which the main echoes, until the
    next push overwrites it.
  - Ids: 0x1F0 and up are already used by the main (a run of `MOV AL,#0x1F0`
    ... at 0x3DCFB9); `info` uses 0xF0-0xF2, which neither side mentions.
    (It moved there from 0x3E0 while the hang above was misread as an id
    problem; either range should work.)
- **Timebase.** `fn_3eaa37(0xA040)` (67 callers) returns microseconds as a
  U32: CPU timer 1 runs free (period 0xFFFFFFFF from `fn_3ed484`, started
  in `fn_3ea9ad`), and the count is (PRD - TIM) / *(0xA046) + *(0xA042),
  where 0xA046 holds the timer's cycles per microsecond. `fn_3ea9ad`
  writes 90.0 x divisor to timer 1's period, so the system clock is 90 MHz,
  which settles the F2806x question below.
- **Clock period.** The arp's clock generator (arp +0x24) keeps its period
  as a U32 at +0x10 (arp +0x34); `fn_3e8aaa` returns it, adjusted by the
  swing factor at +0x16 (float, 1.0 = none). The arp tick multiplies it by
  the float at arp +0x64 into +0x20 and divides by (+0x53 + 1) into +0x22.
  **Measured on hardware 2026-12-09 with `probe` (CLOCK row = arp +0x34):**
  it is the arp's step period in microseconds, division included. Internal
  clock, ARP CLOCK DIV 1/16: 15,000,000 / CLOCK = BPM (RATE extremes read
  7,500,000 and 53,578: 2 and 280 BPM; tapped 60 BPM read ~250,000). At 60
  BPM, CLOCK DIV 1/4 reads 1,000,000 and 1/8 500,000. Following MIDI clock
  (Octatrack): 30/60/180 BPM read ~500,000/250,000/83,000 at the default
  RATE position, with visible jitter (measured tick intervals); at 60 BPM
  RATE (now the subdivision) spans ~41,500 (one MIDI tick, 1/96) through
  1,000,000 at 12 o'clock (a quarter) to beyond the probe's 9,999,999 cap.
  So BPM = 60,000,000 / (CLOCK x steps per quarter); a BPM readout should
  read the master period before the division instead, and smooth the
  synced case.
- **Master clock (traced 2026-12-09).** Object at 0xA00C. +0 (U32) is the
  quarter-note period in microseconds; +0x13 (U16) is ticks per quarter
  (24). Internal tempo: `fn_3e8b14(0xA00C, period)` sets +0 and the flag +6
  (call at 0x3DB49D). MIDI clock: `fn_3e8a36` timestamps each tick (last
  time +0xC, tick count +0x12), keeps the interval at +0x8 as
  (previous + latest) / 2, and after 4 ticks sets +0 = +0x13 x +0x8.
  `fn_3e8a1f` (from the arp tick) derives +0x18 = +0 x float +0x14.
  Followers (the arp's clock at arp +0x24, the LFOs' sync clocks) are
  attached by `fn_3e8d06(follower, XAR5 = 0xA00C)`, which stores the master
  pointer at follower +0. `fn_3e8b42(follower, idx)` takes ticks from the
  21-entry table at 0x3EF87B (384, 288, 192, 144, 96, 72, 64, 48, 36, 32,
  24, 18, 16, 12, 9, 8, 6, 4, 3, 2, 1: four bars down to 1/96, quarter in
  the middle) and `fn_3e8aed` sets follower +0xE = ticks / 24 (float, via
  the stock float divide `fn_3ecf84`, R0H / R1H) and +0x10 = that x master
  +0. This matches the probe readings (1 tick = 41,667 us at 60 BPM, 24 =
  1,000,000). So BPM = 60,000,000 / *(U32)0xA00C for either clock source;
  the half-and-half average explains the synced jitter. Confirmed on
  hardware with `probe`: the master period reads ~1,000,000 at 60 BPM from
  the Octatrack and does not change when RATE (the subdivision) is turned;
  on internal clock it is steady and matches the panel's RATE scale. Synced,
  60,000,000 / period wobbles 59.4-60.6 BPM (+-1%), i.e. roughly +-0.4 ms
  per tick timestamp.
- **MIDI clock tick path.** `fn_3e0f13`'s caller timestamps with
  `fn_3eaa37` and calls `fn_3e6b1b`, which (when following clock) calls
  `fn_3e8a36(0xA00C, time)` at 0x3E6B3E. The timestamp is taken when the
  main loop processes the tick, not on arrival, which adds to the jitter.
  `info` (first as `probe`) hooks that call for a steady tempo, the standard recipe (a
  least-squares fit of tick time against tick number, reset on a real
  change, shown with hysteresis): every 6 ticks it fits the ticks of the
  last 2 s (at least 24; ring of 256 at 0x13400), and if the last half beat
  is more than 2% off the shown value twice running it drops the older
  ticks. Host simulation with +-0.4 ms (and +-0.8 ms) per timestamp: within
  0.5 BPM of a new tempo in 0.2-0.6 s (about 1 s for 100 -> 101), exact
  within 2 s, no flicker when steady. Two earlier versions used only the
  window's end points (4 s span): steady but 4-5 s to follow a change.
- **Following MIDI clock.** `fn_3e6b98()` (flag at *(0x1146C), then a D080
  parameter) is the test `fn_3e8a36` makes before writing the master
  period. Clock can keep arriving while the synth runs on its own tempo
  (the Octatrack sends clock while stopped), so a tempo readout must check
  it, not just whether ticks arrive (seen on hardware). The COUNT row confirmed that a menu page redraws
  on its own when the main pushes a value (about 4 per second here).
- **Main loop.** `fn_3dfd53` (arp tick) is called from the background loop
  at 0x3EB24D with XAR4 = arp object, between `fn_3ec6d7` and `fn_3e4ba3`
  (another panel sender). Panel sends are made from this loop, not from the
  75 us control tick, so a readout costs nothing there.
- **Main processor part.** Peripherals at 0x7740 (SPI-B) and USB-like
  registers at 0x4000 match the TI F2806x (Piccolo, FPU), not the F2833x:
  the CPU clock is then at most 90 MHz, so the 75 us control tick is about
  6,750 cycles (not ~11,000 as estimated earlier). Confirmed by the
  timebase setup (90 cycles per microsecond; see Timebase).
- **Arp division has two writers (stock quirk, 2026-12-09).** `fn_3dfd3a(arp =
  0xA300, idx)` stores idx at arp +0x5A and sets the arp clock follower's
  division (`fn_3e8b42`). It is called from the CLOCK DIV parameter path
  (value at synth +0x5DC, at 0x3D948E) and from the tapped/synced RATE path
  (variable at 0xCA9C, at 0x3D9496); whichever ran last wins. Seen on
  hardware via INFO: tap tempo on, change the division with RATE, tap
  tempo off, and the arp keeps the RATE division. To confirm whether the
  menu's CLOCK DIV then disagrees with what plays, and what a preset reload
  restores.
- **LFO rate in Hz.** The generator at LFO +0x24 advances its phase by the
  U32 at +0x14 each 75 us control tick and wraps at the U32 at +0x18, both
  following RATE, SYNC and the range, so Hz = 13,333.33 x inc / period in
  every mode (LFO 1 inc 0xCCE2, period 0xCCE6; LFO 2 0xCD50, 0xCD54; synth object
  at 0xC4C0). LFO set-up `fn_3eab94` (called for MOD 1 at 0x3DABF4 and MOD
  2 at 0x3DAC14 with pointers into the synth parameters) keeps them at LFO
  +0x5E (checked each tick in `fn_3eab53`: zero skips the clock-follower
  update, so most likely SYNC), +0x60, +0x62 (`fn_3eab3e` doubles the
  division's ticks when it is 0 and halves them when 2: most likely the
  range) and +0x66. Synced LFOs set their division through `fn_3eab3e`,
  which calls `fn_3e8aed` directly (not `fn_3e8b42`), so the follower's
  +0xC index is not updated; the effective ticks are at follower +0x12 and
  can fall outside the 21 named values (e.g. 768). Free-running Hz confirmed
  on hardware: 0.103 to 103.6 Hz (RATE min to max), 1.03 Hz up to about
  1,036 on the HI range. Synced, `fn_3e7db6(generator, period)` (from
  `fn_3eab53` when the follower reports, `fn_3e8bab`) writes the
  follower's period in us into the generator's +0x18, keeps the phase
  position and leaves the increment alone, so the generator formula does
  not apply (on hardware the row stopped following RATE). 1,000,000 / the
  follower's +0x10 gave the right rate (120 BPM, RATE at 12 o'clock: ~2 Hz;
  HI range: ~4 Hz, so HI halves the ticks, i.e. +0x62 == 2 is HI) but
  wobbled with the stock tempo estimate; `info` now uses the steady tempo
  and the effective ticks at follower +0x12: Hz = BPM x 24 / (60 x ticks).
  `fn_3e8bab` (the follower's step) first checks word +7 of the master
  (0xA013) and does nothing when it is 0; it is set when the clock runs
  (MIDI Start, or the arp running). Seen on hardware: after the synth
  rebooted under a running Octatrack (no Start received), the tempo
  followed the clock but synced LFOs kept their speed and RATE did not
  change it. `info` then shows the generator's rate (the one playing).
  The three range values behind LFO +0x62 are 0 (a hidden low range:
  division ticks doubled; forum: reachable with CC 76 = 0), 1 normal, 2 HI
  (ticks halved); free-running, HI is x10 (measured).
- **Float frames are truncated by the stock panel (2026-12-09).** `fn_60d4`
  decodes kind 0x80 at 0x6144 with `fn_94a8`, which reassembles the 32 bits
  (`fn_904e`), converts the float to an unsigned int, and the caller converts
  that back to float (`vcvt.f32.u32` at 0x615A). Any fraction is dropped
  (truncated, not rounded): TEMPO showed 154.0 for an Octatrack at 154.6.
  The stock main only sends whole numbers as floats (replies to float gets,
  16-bit values), so nothing stock depends on it. `info` patches the call
  to `bl fn_904e` and the conversion to `nop.w`, keeping the bits as sent
  (`panelpatch` "code" edits, old bytes checked). First panel code edit.
- **ARP RATE and the tempo (2026-12-10).** RATE is parameter 3 (NRPN 403,
  current value at 0xCAB8, callback 0x3D95C5). Its callback calls
  `fn_3df7d4(XAR4 = 0xA300, AL = value)` at 0x3D95C2 (value from synth +0x5F8)
  and 0x3D95CA (from @0xCAB8). `fn_3df7d4` takes segment v>>11 and fraction
  (v & 2047)/2048, interpolates the period linearly in the float table at
  0x3EF8E2 (knots 2, 10, 30, 60, 120, 150, 180, 220, 280 BPM, as us), calls
  `fn_3e8b14(0xA00C, period)` at 0x3DF806 and returns; nothing else. One
  knob step is up to ~0.055 BPM near the top, so whole BPM can only be hit
  to within half a step; `info` hooks both calls and sets 60e6/BPM exactly
  for values that are snapped whole BPM (the knob snaps only with KNOB
  SHIFT on, UI + 0x35A5, since 2026-12-13). The knob walker sets RATE at
  0x3DB98B (`LCR fn_3daf8f`, AL = parameter, AH = value; when synced it
  sets parameter 13, CLOCK DIV, via the table at 0x3EF890 instead, by the
  flag at *(0x1146C)). The panel's int and float sets arrive at 0x3E516F
  and 0x3E518D, both `fn_3dcb7c(XAR4 = 0xD080, AL = id, AH = value)`.
- **Panel encoder on a menu row** (0x3A82). `_*` rows go to `fn_9228`; `_D`
  clamps 0..0x3FFF; `p` is percent; the default case at 0x3AE0, which
  includes `_f`, clamps 0..127 after an int get (truncated) and `fn_96a0`,
  then `fn_77d6` sends the set. `info` replaces the four bytes at 0x3AE0
  with a branch to a routine (`panelpatch` "routines") that uses 0x3FFF for
  `_f` rows, so TEMPO can step past 127.
- **Division names in a `_f` row (2026-12-10).** The row drawer `fn_23dc`
  (r6 = the row item from +8: line byte, x in pixels, width halfword, value
  string pointer; r5 display; r8 a flag byte passed on as the fifth
  argument; sl context; r4 id) handles `_f` at 0x2574 and `_*` at 0x25B6,
  which calls `fn_6ffa(index, display, item, index, flag)`; `fn_6ffa` skips
  the "_*" and walks the '|' list with `fn_864e`. `info` replaces the
  first four bytes at 0x2574 with a branch to a routine: it gets the float,
  goes back to 0x257C for values >= 0, and for -(k + 1) draws division k
  with `fn_6ffa` from a stack copy of the item pointing at 0x98BC, then
  leaves through 0x29C0. Synced LFOs follow the clock through a follower
  laid out like the arp's (`fn_3e8b42`/`fn_3e8aed`): LFO +0xC the division
  index, +0x12 the effective ticks (halved on HI); the main names the
  division whose ticks match +0x12 exactly, else sends Hz. Emulated in
  tests/test_info.py with unicorn. The same routine prints 7-wide `_f`
  rows (the LFOs) itself with "%7.3f", "%7.2f" or "%7.1f" by the integer
  part, the way the stock path does: `fn_8850` (float to double in r0:r1),
  the double stored at the drawer's [sp], `fn_7bb6(display, sp+0x38, fmt)`.
- **Buttons (2026-12-11).** Front-panel button events arrive in a 16-entry
  queue at 0x11E95; `fn_3dc586` hands each nonzero code to the dispatcher
  `fn_3dbe1b(AL = code, XAR4 = synth object)` (call at 0x3DC58F), which
  jumps through the table at 0x3EF984 for codes 0x20-0x6F (0x38-0x44 and
  0x48-0x4B share an empty handler) and handles 1, 2 and 257-261 itself.
  Each handler tests its button object (synth + 0x259E + 0x38 per code) with
  the library: `fn_3ed721` -> `fn_3e668b` (new press; arms a deadline at
  object +0x12 = now + the hold time at +0x14), `fn_3ed71e` -> `fn_3e6676`
  (released after a press), `fn_3ed74a` (currently held, for combinations).
  The library's held-past-deadline test `fn_3e6717` is reached only through
  an uncalled wrapper at 0x3ED724; long presses are hand-built per handler:
  code 0x47 times press to release against 0.5 s (short: toggles parameter
  4; in tap mode it feeds tap tempo, `fn_3db428`), another path starts a
  0.75 s timer (synth +0x0A, parameter 0x97). Combinations seen: 0x27 with
  0x2B held (0x2B toggles KNOB SHIFT) runs the randomize patch `fn_3da86d`;
  0x20, 0x45, 0x46, 0x4C, 0x4D and 0x4F test whether 0x50 is held; 0x20 also
  tests an object at synth +0x1C3C outside the table. `info`'s --diag build
  shows the last code and an event count on the TIMING page to map codes to
  buttons.
- **Button codes (mapped on hardware 2026-12-11, `info --diag`).** Every
  button sends one event on press and one on release. 1/2 OCTAVE UP/DOWN;
  0x20 OSC 1, 0x21 SUB, 0x29 OSC 2, 0x28 NOISE, 0x36 FDBK/EXT mixer on/off;
  0x22-0x26 filter EG MULTITRIG, RESET, SYNC, LOOP, LATCH; 0x37, 0x2C-0x2F
  amp EG MULTI-TRIG, RESET, SYNC, LOOP, LATCH; 0x27 MUTE; 0x2A FILTER
  SLOPE; 0x2B KNOB SHIFT; 0x30-0x35 presets 11-16; 0x45/0x46 ARP RANGE
  left/right; 0x47 ARP SYNC; 0x4C BACK/FORTH, 0x4D INVERT, 0x4E ON, 0x4F
  LATCH; 0x50 BANK; 0x51-0x55 glide ON, LEGATO, GATED, TYPE, OSC;
  0x56-0x58 MOD 1 HI RANGE, SYNC, KB RESET; 0x59-0x5B the same for MOD 2;
  0x5C HARD SYNC; 0x5D OSC KB RESET; 0x5E/0x5F MOD 1/2 DEST; 0x60-0x69
  presets 1-10; 0x6A/0x6C MOD 1/2 OSC; 0x6E KB CTRL; 0x6F DUO MODE; 261
  PANEL. GLOBAL and MIDI sent no event (the panel handles them). Not
  checked: the MOD 1/2 CONTROLLERS buttons (they leave the page, and the
  count was not read on return) and the menu buttons. Handled but not
  matched to a button: 0x6B and 0x6D, which sit between MOD 1 OSC (0x6A)
  and MOD 2 OSC (0x6C) and after it, so likely MOD 1/2 CONTROLLERS. 0x38-
  0x44 and 0x48-0x4B share an empty handler. Combinations: KNOB SHIFT
  held + MUTE runs the randomize patch; BANK held changes ARP RANGE
  left/right, BACK/FORTH, INVERT and LATCH (into the arp/sequencer object,
  likely sequencer editing) and OCTAVE UP/DOWN; OCTAVE UP + DOWN together
  start a 0.75 s timer and set parameter 0x97. (Corrects the entry above:
  the BANK and 0x1C3C tests are in the OCTAVE handlers, codes 1 and 2, not
  in 0x20's.)
- **HI RANGE and the LFO range LEDs.** Handlers 0x56 (0x3DC066) and 0x59
  (0x3DC02C) act on a new press: range = UI copy (0xD080 + 0x9B / +0x9C) > 1
  ? 1 : 2, set as parameter 0x18 / 0x31 (current values 0xCA81 / 0xCA82;
  0 slow, 1 normal, 2 HI). The range callbacks (`fn_3d92e0`, `fn_3d90f8`)
  set the LED with `fn_3dad10(0xD080, id, on)`, a bit in the LED bitmap at
  0xD080 + 0x3E (id 0x12 MOD 1, 0x1D MOD 2), on for HI only. KNOB SHIFT's
  blink instead uses an LED object's own timer (`fn_3e6890(led + 2, 333334
  us)`, which for a panel LED sends the period to the panel). The button
  queue `fn_3dc586` has two callers: the UI tick `fn_3dc895` (0x3DC9BB),
  called every main-loop pass from 0x3EB246, and `fn_3dc59a` (0x3DC5A8),
  run only at start-up and on some UI changes. `lfo_range` polls holds and
  blinks at the first; hooked at the second, holds never fired.
- **ARP RATE LED (2026-12-11).** An LED object at 0x106C2 (synth + 0x3642),
  bound by `fn_3ed26a(AL = 58, AH = 900, AR5 = 1)` in the UI init at
  0x3DD739 to GPIO 58 on the main processor, a plain pin with no PWM, so
  the LED brightness setting (global at 0xAC3E) cannot dim it; the panel and
  the ePWM-driven LEDs are dimmed, this one is just on or off. (`fn_3ed26a`
  binds LED objects to main GPIO pins through `fn_3e67f0`; KNOB SHIFT's LED
  is GPIO 42 the same way.) `fn_3df776(AL)` turns it on (1) or off, gated
  only by the UI-ready flag at 0x11E94. The arp tick `fn_3dfd53` turns it on
  at every master clock beat (0x3DFDEC, after `fn_3e8a1f` on 0xA00C) and off
  after its on-time (0x3DFD75); the master clock always runs, hence the
  blinking with the arp off. `arp_led` passes the beat call on only while
  arp object +0x57 (arp on) and +0x49 (notes held; note-off leaves it set
  while LATCH, +0x56, is on) are both set, the test `fn_3df596` makes before
  stepping the arp or sequencer. A first version tested the master clock's
  running flag 0xA00C + 7, which is set with the arp off too (blinked on
  hardware regardless). The on-time is arp object +0x1C (µs), written at
  each beat as the clock's period (`fn_3e8d03` on +0x24) >> 1 at
  0x3DFDF2-0x3DFDF4 and used only by the LED-off test at 0x3DFD6B (on until
  NOW passes +0x42 + +0x1C); `arp_led` replaces the store with a call that
  caps it at 30 ms. The brightness global 0xAC3E (256 steps, in the global
  table at 0x3EF244) has no direct reader in the main image; how it reaches
  the other LEDs is not traced. Dimming would need software PWM on
  GPIO 58, for example from the 13.3 kHz control tick.
- **How modulation reaches its destinations (2026-12-11, traced).**
  Two processors share the work. The CLA (the F2806x's control-law
  coprocessor) does the bus arithmetic in a small graph interpreter; the
  C28x control tick `fn_3da3fc` (engine object 0xC4C0, called from the
  ISR via `fn_3da84f`) computes the sources and applies the results.
  - **CLA program.** `fn_3e30e7` copies flash 0x3EDD14-0x3EE67F to CLA
    program RAM at 0x9000 and sets the task vectors (task 7 at 0x901E is the
    interpreter; task 8 at 0x9000). `fn_3e2ae0` wires the graph in CLA data
    RAM (0x8000-0x8FFF) at start-up. `analysis/cla_graph.py` reruns that
    wiring in `analysis/c28x_textemu.py` (a text-level C28x interpreter for
    the instructions it uses) and prints the graph; `--cla-dis` writes a CLA
    disassembly with TI's dis2000.
  - **Graph.** A ring of 16 chains headed at 0x81E0; each chain is a linked
    list of nodes `[next, MSTF (2 words; handler address in bits 12-27),
    operands...]`, and many chains share their tails. Handler 0x9090 is a
    multiply, `out (node+8) = *a x *b`; handler 0x9196 is a control factor,
    `out (node+10) = *k + (*v - *k) x *amt`.
  - **Bus fields** (MOD 1 at 0x80C0, MOD 2 at 0x80DA, same layout):
    +0 source value (`fn_3da088`, written by the tick), +2 the constant 1.0,
    four (amount, value) control pairs at +4/+6, +8/+A, +C/+E, +10/+12, then
    +14 PITCH AMT, +16 FILTER AMT, +18 PGM/DEST AMT. The fourth control value
    (+12) is picked from filter EG, amp EG, LFO 1, LFO 2 or another source by
    `fn_3d9864` (MOD 1) / `fn_3d9855` (MOD 2), inverted when a bipolar
    setting is below centre.
  - **Per-bus chain (MOD 1; MOD 2 is +0x1E for outputs).** Four control
    factors, each 1 + (value - 1) x amount (nodes 0x8280-0x82AA), multiplied
    together and by the source into s = 0x8326 (MOD 2: 0x834E). Then three
    multiplies: PITCH 0x8358 = s x PITCH AMT, FILTER 0x8362 = s x FILTER
    AMT, DEST 0x836C = s x PGM AMT. Nothing else in the graph reads these.
  - **Amount callbacks** (`fn_3d8b8c` curve): NRPN 445/470 PITCH AMT,
    k = 0.25 then x 60.0, into +14; 446/471 FILTER AMT, k = 0.25, into +16;
    444/469 PGM AMT, k = 0.3 (0x3E99999A), into +18. (The `fn_3d8b8c`
    entry above gives 0.25 for all three; PGM AMT is 0.3.)
  - **Pitch** (C28x `fn_3d9747`): OSC 1 = base + MOD 1 PITCH (unless the
    bus's oscillator select +0x5C3 is 2) + MOD 2 PITCH (unless +0x5C4 is 2);
    OSC 2 likewise unless the select is 1; each clamped to 0-127. The reads
    are at 0x3D976A/0x3D9789 (MOD 1) and 0x3D9775/0x3D9791 (MOD 2).
  - **Filter** (C28x `fn_3d9873`, after the tick): cutoff = filter EG
    (+0x6C6) x EG amount (+0xA86) + base (+0x558) + MOD 1 FILTER (0x8362)
    + MOD 2 FILTER (0x8380), clamped to 0-1 and written through `fn_3e9052`
    to +0x9FA.
  - **DEST** (C28x tick): R1H = 0x836C, then a switch on MOD 1 DEST
    (+0x5D7) at 0x3DA7B4; MOD 2 uses 0x838A and +0x5D8 at 0x3DA4A0. Value 6
    is PGM. OSC 1/2 wave add into +0x540/+0x542; EG TIME writes a factor to
    +0xC (MOD 1) / +0x14 (MOD 2); the other LFO's rate goes through the
    parameter entry for LFO RATE (0x11620) or its synced rate (0x11648).
  - **PGM path.** MOD 1 keeps the target's parameter-table entry at +0x12
    and an integer offset at +0x10 (MOD 2: +0x1A and +0x18); offset =
    round(range x DEST). `fn_3d9695(AL = offset, XAR5 = entry)` sets the
    effective value to stored + offset, clamped, and runs the parameter's
    own callback on change. The tick runs in three phases (counter +0xB);
    MOD 2 applies at 0x3DA459 and MOD 1 at 0x3DA839. When both buses are on
    PGM with the same target, flag +0x548 is set (`fn_3d8d9d` region,
    0x3D8DCF) and MOD 1's call applies the sum of both offsets while MOD 2
    skips its own.
- **More simultaneous destinations: options (not built).**
  The per-bus modulation signal before the amounts, s (0x8326 / 0x834E),
  is in shared RAM, so the C28x can make a further destination from it
  without touching the CLA program.
  1. A second PGM slot per bus: an entry pointer, an offset = range x s x
     amount2, and one more `fn_3d9695` call per bus in a tick phase. Amount2
     and the target need menu entries and reserved preset parameters.
     Complications: a target shared with another slot must sum offsets the
     way +0x548 does; a slot that changes target must put the old parameter
     back (call `fn_3d9695` with 0 before switching); each change runs the
     target's callback in the tick, so measure the tick load first.
  2. Repurpose a bus's PITCH or FILTER amount as a send: when a per-bus
     menu option is on, the two stores to that field in the bus's amount
     callbacks (`fn_3d9131` for MOD 1, `fn_3d8d17` for MOD 2; NRPN entry
     callbacks 0x3D9180/0x3D8D66 PITCH, 0x3D9166/0x3D8D4C FILTER) put the
     curve value in a new field and write 0 to +14 or +16, so the CLA's pitch or filter output is 0 and
     the stock pitch and cutoff code needs no change. The tick then drives
     the chosen target from s x that amount through the PGM path. Keeps a
     real knob (and its NRPN) for the amount, at the cost of that bus's
     pitch or filter modulation and a panel label that no longer matches.
- **Clock dividers and the master clock (2026-12-11, traced).** One master
  clock object at 0xA00C; every tempo-synced thing is a divider pointing at
  it (word 0), set up by `fn_3e8d06(XAR4 = divider, XAR5 = 0xA00C)`: the
  arp at 0xA324 (`fn_3dff37`) and each LFO object itself, engine + 0x7EA
  (MOD 1) / + 0x858 (MOD 2) (`fn_3eab94`).
  - **Master.** Internal clock: `fn_3e8b4d`, every control tick from
    `fn_3da84f`, emits a pulse whenever NOW passes M+0x1A + M+0x18 (pulse
    interval in µs, fractional carry in 0x1275E). External MIDI clock:
    `fn_3e8a36` per incoming pulse (from 0x3E6B3E) times the pulses and
    sets M+0xA, the grid origin, to the first pulse's time. M+7 is set
    whether or not anything plays.
  - **Divider** `fn_3e8bab`, returns 1 when a division boundary has just
    passed. Internal: period D+0x10 = master period x factor D+0xE (redone
    when the master period changes); due when NOW passes the deadline D+0x18
    (last boundary D+0x1E, swing alternation D+0x13 through `fn_3e8aaa`).
    External: counts master pulses, D+0x12 pulses per division. When the
    master's grid origin M+0xA differs from the divider's copy D+8, the
    divider re-anchors to it through `fn_3e8b18(ACC = anchor)`, which puts
    the next boundary at anchor + a whole number of periods. So all dividers
    share the master's grid.
  - **Who re-anchors elsewhere.** `fn_3e8b18` has two callers: that
    re-anchor and `fn_3eab81`, the LFO KB RESET (note-on, 0x3D9DE0 MOD 1 /
    0x3D9DF2 MOD 2), which anchors the LFO's divider to NOW. The arp's
    divider is never re-anchored to a key, so the arp stays on the grid,
    while a synced LFO with KB RESET (stock shapes too) runs on a grid
    shifted to the key press until the next tempo change.
  - **The LFO tick** `fn_3eab53` calls its divider first (0x3EAB56); when
    the bus is synced (flag via +0x5E) and the divider fired, it re-times
    the waveform generator (+0x24) from the division period
    (`fn_3e8aaa`), so a synced stock LFO's cycle is held to the divider.
  - **SHFTRG/RND.WALK** keep their own phase from the generator's increment
    and period, so they follow the tempo's rate but sit on no grid, and
    with KB RESET they restart at the key. Grid version: when the bus is
    synced, step when the bus's divider fires (capture `fn_3e8bab`'s result
    at 0x3EAB56); on KB RESET leave the divider on the master grid (skip
    `fn_3eab81`, or re-anchor with `fn_3e8b18(M+0xA)`) and restart the loop
    at the next boundary. External MIDI clock works the same way, as its
    dividers count master pulses. Free-running (SYNC off) is unchanged.
    Built in `pgm_sources` (2026-12-11): `pgm_div` replaces the call at
    0x3EAB56 and records fired[bus] (LFO object 0xCCAA / 0xCD18; other
    objects pass through); `pgm_source` on a synced bus steps only on
    fired; `pgm_kbr` (from the note-on hooks) skips `fn_3eab81` when the
    source ran in the last tick on a synced bus, else calls it as before.
    The SYNC flag is read through the LFO object's pointer at +0x5E.
- **Arp note choice (2026-12-12, traced).** Each arp step, `fn_3df596`
  (arp object 0xA300) gets the next note record from `fn_3df0fb(AL = last
  note +0x48, XAR4 = arp)` and keeps it at +0x0E; `fn_3df2fb`/`fn_3df49b`
  play it.
  - **Held notes:** a linked list owned by the note manager at 0xB0C0, head
    at +0x52C. Record: +0 next (32-bit), +4 note number, +9 a field that
    `fn_3e53ba(XAR4 = 0xB0C0, AL = rec[9])` turns into "eligible" from two
    globals (DP 0x2A9 @0xC, @0x13; looks like a keyboard-mode filter, not
    traced further). The list is in played order.
  - **`fn_3df0fb`:** after the sequencer test (`fn_3dee90`, 0x3DF129) and an
    early return of +0x0E (when +0x5B and +0x4D are set), it dispatches on
    the arp mode +0x58 at 0x3DF13C (MOVB XAR0,#0x58; MOV AL,*+XAR2[AR0];
    CMPB AL,#3). +0x58 is the PATTERN knob (parameter 9, NRPN 409, six
    values; manual p. 16): 0 UP, 1 DWN, 2 ORDR, 3 RND, 4 SEQ, 5 REC. 3 (RND)
    takes a random number of steps along the list from the current record
    (state at +0x12-+0x18); 0 and 1 (0x3DF14C, `CMPB AL,#1; SB LOS`) take
    the nearest higher (direction +0x4B = 0) or lower note than the last by
    pitch; 2 (ORDR) follows the list, which is in played order. (A first
    version of this note had 0/1 and 2 the wrong way round.) It returns 0 at the end of a pass, and the caller then
    runs `fn_3df082` (next octave, or turn round for BACK/FORTH). The
    epilogue at 0x3DF2C0 returns XAR4.
  - **Octaves:** `fn_3df041` steps the octave index +0x4D from 0 to the ARP
    RANGE +0x4E (direction +0x4C) and sets the semitone offset +0x4F =
    table[0x123E3 + index] (0, 12, 24), negated when +0x59 < 3. +0x59 is the ARP RANGE setting (parameter 5, NRPN
    405, seven values: the manual's -2, -1, 0, +1, +2 octaves and the two
    "0 and 2 octaves" modes), so values below 3 are the downward ranges.
  - **A new note order** can sit at 0x3DF13C: a call that, when the mode is
    on, picks a record itself, sets +0x4D/+0x4F for the octave the same way
    `fn_3df041` does, and leaves through the epilogue (dropping its return
    address); otherwise it redoes the three replaced instructions and
    returns. As it never returns 0, the end-of-pass logic does not run.
    Sequencer playback, the early return and stock modes are untouched.
    Built in `arp_rhythm` (2026-12-12): `arp_loop_hook`
    (arp_rhythm_stubs.asm) at 0x3DF13C, `arp_loop_pick` choosing by rank
    in pitch order (ties in list order) without arrays, loop state at RAM
    0x13EC8 (20 words, magic "LP"), parameters 56 (LOOP) and 57 (MUTATE).
    The patch grew to 571 words (0x3E4470-0x3E46AA), so `diag_pwm` moved to
    the end of the reclaimed block, 0x3E46C4-0x3E4760.
- **Preset parameter count and more spare candidates (2026-12-12).** The
  parameter table has 168 entries, 167 in use; 164 point into the stored
  preset (cur - 0x2473), so they are saved with presets. 31 entries have
  the do-nothing callback 0x3D8000. Used by the mods: 29, 31, 32, 33, 34,
  54, 56, 57, 58. Vetted earlier and still free: 59, 75, 78 (14-bit), 14,
  39, 64, 73, 74, 76, 77 (small). Not in the earlier list, no direct reads
  of their current values in a DP-tracking scan: 14-bit 123, 125, 145, 147;
  small 16, 28, 53 (2 values), 156 (4), 157 (25), 161, 162 (2). 152 (4
  values) is read at 0x3E54F8, so it is not spare. Before using any of the
  new ones: check the manual's NRPN list (NRPN = index + 400) for a name,
  and test save and recall on the unit as was done for 34/54 and 33/58.
  Manual check (2026-12-12): NRPN 523 (parameter 123) is listed as
  RESERVED, like the ones in use, so 59, 75, 78 and 123 are the free 14-bit
  slots. 525, 545 and 547 are not in the manual's table, but the table is
  known to be cut off at 524 (amp EG and later parameters are missing; see
  "Manual's MIDI tables"), so parameters 125 and up are most likely real
  parameters the manual omits, read some way the DP scan does not see.
  Treat 125, 145, 147, 156, 157, 161 and 162 as not spare. NRPN 416, 428
  and 453 are ARP STEP 1 RESET, LFO 1 CLK SRC and LFO 2 CLK SRC in the
  manual: real parameters with the do-nothing callback, read some other
  way, so 16, 28 and 53 are not spare either. A do-nothing callback alone
  never means unused. Free: 14-bit 59, 75, 78, 123; small 14, 39, 64, 73,
  74, 76, 77 (all "(RESERVED)" in the manual). Some RESERVED rows (415,
  519, 521, 522, 524) have real callbacks; leave them alone.
  **Correction (2026-12-12): 39 and 64 are not spare.** They are CTRL4 SRC
  (MOD 1 / MOD 2 CONTROL pages, five values); `fn_3d9831` reads them through
  the stored-value pointer in their parameter-table entries (DP 0x457 @0xC,
  DP 0x45B @0x6), which neither the DP scan of current values nor the
  pointer scan saw. A scan for any access into a candidate's table entry
  finds those two and 157 and 161, and nothing for 14, 59, 73-78 or 123.
  "(RESERVED)" in the manual does not mean unused (439 and 464 are
  "(RESERVED)" there). Now used by `lfo_fade`: 59, 73, 74, 75, 78, 123,
  confirmed on hardware 2026-12-12: saved, recalled after another preset,
  and read back on the LFO FADE page after a power cycle.
  Left: small 76, 77 (six values each), untested.
- **From the manual (2026-12-12, Subsequent 37 manual, 2017 edition).**
  - **PANEL (button 261):** selects PANEL performance mode (the sound
    follows the knobs; non-knob settings and the sequence live in a
    separate panel buffer; BANK + PANEL enters it without the sequence);
    holding PANEL/INIT initialises the panel. So INIT is a panel-buffer
    reset, not a preset load; its defaults are presumably the update's
    "Init Preset" block, not yet traced. On hardware (2026-12-12), INIT leaves the
    mods' settings off: slew 0, ARP RHYTHM and LOOP OFF, SHFT LEN 2 on both
    buses.
  - **CTRL4 SRC** (the fourth control factor, `fn_3d9864`/`fn_3d9855`):
    BREATH (CC 2), FLT EG, AMP EG, LFO 1, LFO 2.
  - **Arp:** PHASE RESET (global SEQ OPTIONS) OFF, the default: a note
    played before the downbeat waits for the next beat, i.e. the arp keeps
    to the grid, as the divider trace found. STEP 1 RESET limits KB RESET to
    the first arp note.
  - **Tuning scales:** 31 user one-octave scales (Phatty Tuner), RPN 3 to
    select, MIDI Tuning Standard single-note and bulk 128-note tunings: a
    pitch-table path in the firmware not traced yet (relevant to any
    quantizer or alternative-tuning idea).
  - **SysEx:** separate dumps for the edit buffer, its sequence, the current
    preset, all presets and a bulk dump; a lead for the preset and sequence
    layouts.
  - **LEDs:** the KB OCTAVE LEDs show two brightness levels (dim one octave,
    bright two), so per-LED brightness exists on the panel side.
- **ARP ON handler and the hold (2026-12-12, built in `arp_rhythm`).**
  Button 0x4E, handler 0x3DC112: `fn_3ed721` on the button object (UI
  object + 0x2DEE) for a new press (0x3DC117); then, with a step selected in
  step edit (UI object + 0x35BF, signed, -1 = none) `fn_3dfb9c` toggles its
  rest; while the sequencer plays or records (`fn_3dee03`, `fn_3dedfc` on the
  arp object) `fn_3dfe90` enters a REST; otherwise ARP ON (parameter 10,
  value at 0xCA62) is toggled through `fn_3daf8f(AL = 10, AH = value, XAR4 =
  UI object)` (0x3DC580). Its callback 0x3D94E8 sets the ON LED,
  `fn_3dad10(0xD080, 8, on)`. `arp_on_press` takes the new-press call and
  defers only in the last case; `arp_poll` replaces the main loop's call to
  the UI tick `fn_3dc895` (0x3EB246; info already holds the arp tick call at
  0x3EB24D) to fire the hold and blink LED 8. The rhythm's on/off is
  parameter 14 (NRPN 414, RESERVED, three values). The patch now spans three
  freed blocks (0x3E4470, 0x3EC826, 0x3ECD34; built with
  `--gen_func_subsections`).
- **Panel buttons, modes and menu stacks (2026-12-12, used in `info`).**
  The panel's button handler `fn_112c(ui, now_us)` reads the buttons with
  `fn_7590` (active low from the GPIO words at [ui + 0x6C] + 4/+8; bit 0x20
  MIDI, 0x40 GLOBAL, 0x80 PRESET, 0x10 ENTER, 0x08 the menu select, 0x200 and
  0x400 the MOD 1/2 control buttons). r6 = down and not consumed, r5 = newly
  down, r8 = released; [ui + 0x3C] is the consumed set (a consumed button
  gives no release), [ui + 0x28] the previous r6, [ui + 0x2C] the time of the
  last change. The UI mode is [ui + 0x74] (`fn_970c` sets it, 0-10); each
  mode keeps a menu stack at ui + 0x78 + 0x2C x mode: five entries of (menu,
  cursor), depth at +0x28, top = entry[depth]. A menu is a (pages, first
  page descriptor) pair (the table at 0xBD50); a cursor is (page index,
  record index, 0). The modes' first menus come from .data (RLE24 at 0xF100
  into 0x20005440): 0 the preset screen, 2 PRESET EDIT (0xBE40), 3 MIDI
  (0xBDA8), 4 GLOBAL (0xBD88), 5/6 MOD 1/2 CONTROL. Stacks persist, so a
  menu reopens where it was left. A link row (`fn_71ca`) pushes the current
  (menu, cursor) and opens the link's pair at cursor 0; BACK (`fn_809a`)
  pops. PRESET opens PRESET EDIT when held 0.8-1.6 s (0x1350) and leaves on
  release (0x168C); MIDI and GLOBAL opened their menus on press (0x153C,
  0x1536).
- **Home screen, rendering, panel image size (2026-12-12, used in `info`).**
  - Mode 0 shows no stack page: `fn_70e4` picks one of eight stock pages by
    status 0x100 (0 none, 1-2 the ARP/SEQ status line, 3 EDIT; clamped to 3)
    plus 4 when status 0x604 (PANEL) is set: 0xBE38, 0xBE60, 0xBE60, 0xBE58,
    0xBDE8, 0xBDF8, 0xBDF8, 0xBDF0 (sp array, 0x7104-0x713C). The screen
    drawer `fn_32a4` adds the status line's extras (`fn_6920`) for 0xBE60,
    0xBDF8, 0xBE58 and 0xBDF0 (0x3330-0x335C).
  - The home page: bank (id 0x100B) and preset (0x100C) are `_d` records the
    drawer special-cases to tall digits (`fn_7b62`, about 12 px, so the line
    above stays clear); category select 0x1014 and name 0x1010 (`_s`); the
    name is display-only record 0x1005, drawn by `fn_6f84` in the large font
    as two rows of 12 from the 24-byte name at cache + 0x1440, ignoring the
    item's layout (0x1006: first row only).
  - Edit asterisks: in mode 0, when status 0x603 is 0 (an edited preset or
    INIT), `fn_6184` draws '*' at pixels x 0-4 and 123-127, y 3-12 and
    19-28, on any home page.
  - `_s` fields: text from `fn_9558(ui, id)` (ids 0x1005/0x1006: the name),
    drawn to the screen edge whatever the item's width, and a field in
    column 0 loses its first character.
  - Display: vtable at 0xEF04 (+8 draw text 0x5730, +0x14, +0x18 clear);
    frame buffer [display + 0xC] = 0x20004B88, 1 KiB, 8 pages of 128 column
    bytes, MSB at the top. Fonts at 0xEF84/0xEF6C.
  - `analysis/panel_render.py` boots the panel image from reset under
    unicorn (only SysCtlClockGet stubbed) to the main loop (UI object sp +
    0x14A8, display sp + 0x1704), feeds the value cache with `fn_4280`,
    presses buttons through `fn_112c` and renders `fn_32a4`'s frame buffer
    to a PNG.
  - Size: the panel processor's flash is 64 KiB, a hard ceiling (see
    "Panel update path" below). With free-space reuse ("Panel free space")
    the everyday image is 63,312 bytes.
  - `info` replaces the PRESET-hold test at 0x1350 (MIDI held: switch, or go
    home with it on), the MIDI press test at 0x153C (now on release), the
    page pick at 0x7138, the drawer's first page compare at 0x3330 (info
    pages count as 0xBE38/0xBE60) and the `_s` getter at 0x9558 (ids
    0x1020-0x1022: the name's first 14 characters, bank and preset as two
    digits from `fn_8cd2`/`fn_8d00` + 1, the getters behind the tall
    digits; NUL-terminated copies). Mode 0's menu stack never goes past
    entry 0, so its spare entries hold the switch (UI + 0x9C, "INFO") and
    the texts (UI + 0x80, 0x90, 0x94). The info pages have no rows: the
    display's cursor buttons change nothing on screen (the stock home page's
    cursor runs over bank, preset, the "CAT:" label and the category), and
    ENTER on a display-only record does nothing (`fn_8204` edits type 0x270
    only). Template underscores are drawn where no field covers them.
    `tests/test_midi_hold.py` runs all of it on the booted image.
  - Emulation detail: the GPIO reads 0 (every button down) while booting, so
    the renderer clears the handler's previous-buttons word before the first
    tick; otherwise that tick releases every button, MIDI included.
- **Panel update path (2026-12-12).** The main processor flashes the panel
  through the TM4C's ROM boot loader. The step 3 announce (0x31 branch of
  `fn_3e7791`) resets the panel (`fn_3e62f5`) and sends one
  COMMAND_DOWNLOAD (`fn_3e61f8`: packet size 0x0B, checksum, 0x21, 32-bit
  address and 32-bit size, big-endian) for address 0 and the image length
  from header words 12-13 (32 bits). Each panel record (0x33) of step 4 goes
  to `fn_3e5f50`, which parses the line text (`fn_3eb890`, parser object
  0x12780) and, for a data record, sends its bytes with `fn_3e6292`
  (callback 0x3E62DF at object + 4); the line's 16-bit address is stored but
  not used to place the data, and the record's own address is not read. A
  type 04 record is understood (32-bit segment, object + 0xB4, count at + 8)
  but its callback (0x3E62E9 at object + 2) sends a new COMMAND_DOWNLOAD for
  segment 0's address and the length received so far, which would restart
  the write; Moog's images have none. `fn_3e61f8` follows the download
  command with GET_STATUS (0x23, `fn_3e61de`), up to 100 tries, and returns
  1 only for COMMAND_RET_SUCCESS (0x40); `fn_3e62f5` keeps the result at
  object + 0xBF, the line count at + 1 and the low 16 bits of the length at
  + 2. The panel firmware writes flash only once, to commit BOOTCFG (the
  boot-loader pin; 0x3DC4 area), and keeps nothing else in flash.
  **Hardware, 2026-12-12: a panel image padded to 72 KiB (0xFF) was not
  taken.** Step 4 ran with the MIDI LED in the slow blink of the "waiting
  for a file" state throughout, the synth stayed waiting after it, and a
  power cycle brought back the previous panel image unchanged: the download
  command was refused before any erase. The ROM boot loader refuses a
  download beyond the end of flash, so the panel part has 64 KiB of flash;
  the panel image is capped there (`images.PANEL_FLASH_MAX`). Room past the
  stock image (62,008 bytes) is 3,528 bytes, nearly all used. More panel
  work needs space reclaimed: superseded copies `panelpatch` leaves behind
  (old record lists, templates), and unused stock code or data.
- **Panel free space (2026-12-12).** `analysis/panel_reach.py` walks the
  panel code from the 155 vectors and from every word in the image or the
  RAM init image that is a Thumb code address, following branches, calls,
  IT blocks and TBB/TBH tables (bound from the CMP before them). Stock 1.2.0:
  37,680 bytes of code reached; 13 unreached, unreferenced code regions,
  1,558 bytes, listed with their SHA-256 in `docs/data/panel_free_1.2.0.json`:
  C library heap routines (a realloc at 0x3086 and its family to 0x32A4),
  21 unused text-drawing wrappers (0x36B8-0x39C4), and small unused
  methods and stubs. Checked under emulation: all 13 filled with UDF, the
  image boots, draws every UI mode and every menu page, and takes presses
  and holds of the display, MIDI, GLOBAL and PRESET buttons without a
  fault. `panelpatch.apply_all` (used by `sub37fw build`) places new data
  and routines first-fit in those regions and in what the edits supersede
  (old record lists, templates, the old option string; freed only when no
  word in the image points at them), then appends: the everyday image went
  from 65,496 to 63,312 bytes, 2,224 free. `--panel-fill-free` fills what
  is left with UDF for a test image. `tests/test_panel_space.py` checks
  that every menu page, the added pages and the info screen draw
  identically to the append-only build.
  - Found on the way: a link item is read as four words (label, then the
    value half at +8/+12, where a null string ends the row, 0x250C).
    `panelpatch` wrote two, so the value half was whatever followed: the
    link's (1, page) pair in the append-only layout, harmless by luck; stale
    code once placed in a free region, which faulted. Link items are four
    words now. Stock link items are two words overlapping the next item.

## Envelope blocks and reserved NRPNs (2026-12-12)

The filter EG (NRPN 505-526, object at engine 0xC4C0 + 0x6C6) and amp EG
(527-548, engine + 0x758) have identical layouts. The manual names 505-518
and 520 (filter) and the amp equivalents; 519 and 521-526 are "reserved".

| Filter / amp | Field | Status |
|---|---|---|
| 505-510 / 527-532 | DAHDSR (14-bit) | manual |
| 511-512 / 533-534 | amounts | manual |
| 513-517 / 535-539 | MULTI-TRIG, RESET, SYNC (+0x0C), LOOP, LATCH | manual |
| 518 / 540 | CLOCK DIV (21 values) | manual |
| 519 / 541 | flag at +0x0D | dead: read only by `fn_3e5e7f`, which has no callers or pointers |
| 520 / 542 | ATTK EXP, flag at +0x0F | manual; read by the attack code `fn_3e5a31` |
| 521 / 543 | bipolar 14-bit (`fn_3e5c57`, centre 8192), float at +0x20 | no reader found; probably dead |
| 522, 524 / 544, 546 | callbacks are empty stubs | dead |
| 523, 525 / 545, 547 | no callback | dead |
| 526 / 548 | trigger source, 3 values, byte +0x19 | **live** (below) |

- **Trigger source (526 filter EG, 548 amp EG).** Default 2, set by the
  constructor `fn_3e5e8b`. `fn_3e59e2` and `fn_3e5ae0` read +0x19 to choose
  which gate fires the envelope: 0 = the gate at +0x14 only, 1 = the gate at
  +0x16 only, 2 = either. +0x14 points at engine byte 0xA68, +0x16 at 0xA69.
  Gates are opened by `fn_3d9d30(engine, AL, AH = velocity, AR5 = source)`
  and closed by `fn_3d9bb3(AL = source)`:
  - source 0 (0xA68): ordinary note-on from the voice code (`fn_3e559d`);
  - source 1 (0xA69): the footswitch handler `fn_3dc67c` (single caller
    0x3DC9C2; switch object UI + 0x35D0 read through `fn_3ed747`, state at
    UI + 0x35A7, polarity applied), velocity fixed at 0x40, closed on
    release. It does this only for one footswitch function setting (0, read
    as the GATE assignment, not yet matched to the menu name); other
    settings make the footswitch act on a parameter instead.
  So 0 = keys only, 1 = footswitch only, 2 = either (stock). Tested on
  hardware with keys only: 0 and 2 behave as stock; 548 = 1 silences the
  keys, as expected. The footswitch side is from the code and not yet
  tested. Use: e.g. filter EG from the footswitch over held notes while the
  amp EG follows the keys. The stored values sit with the other preset
  values (0xA619 / 0xA61A, beside SLOPE at 0xA613), so a preset carries
  the setting and loading one (or INIT) replaces it.

## LFO fade-in (`lfo_fade`, 2026-12-12)

- **Where the LFO meets the bus.** The control tick `fn_3da3fc` writes each
  bus's source value (CLA bus field +0, MOD 1 at 0x80C0, MOD 2 at 0x80DA):
  for SOURCE 5 (F.EG/PGM) from `fn_3da088`, otherwise the LFO output at
  engine + 0x856 (MOD 1, LFO object + 0x6C) or + 0x8C4 (MOD 2), loaded at
  0x3DA416 / 0x3DA42B (`MOVL XAR0,#off ; MOV32 R0H,*+XAR2[AR0]`, then a
  branch past the PGM call). `lfo_fade` puts a call returning output x gain
  there. Scaling the stored LFO output instead would break `lfo_slew`, which
  uses it as its filter state, and would also fade CTRL4 SRC = LFO and the
  other bus's LFO-rate destination. The rate LED follows the bus value, so
  it shows the fade.
- **Restart.** At 0x3D9DF8, after both KB RESET tests, the note-on handler
  calls the VARIANCE routine with XAR4 = XAR2 = engine; AR3 still holds the
  first-note flag (callee-saved). The stub tests AR3 == 1 or engine +
  0x59B and continues into `fn_3d9d0b` (LB, return address untouched).
- **Buttons.** KB RESET handlers: 0x58 at 0x3DC040 (button object UI +
  0x301E, parameter 0x1A, UI copy +0x8C) and 0x5B at 0x3DC006 (+0x30C6,
  0x33, +0x8E); new-press calls at 0x3DC045 / 0x3DC00B. LEDs (`fn_3dad10`):
  0x14 MOD 1, 0x1F MOD 2, set by the KB RESET callbacks 0x3D928C /
  0x3D8FDC from 0xCA72 / 0xCA74. `fn_3dad10` only sets a bit in the UI
  object's LED bitmap, so the main-loop poll rewrites it every pass.
- **Poll.** The main loop's `LCR 0x3EC6D7` (0x3EB24A, XAR4 = R7H; that
  function returns 1 and the loop ignores it) is free of other patches;
  `fade_poll` calls it first. 0x3EB246 (UI tick) and 0x3EB24D (arp tick)
  are taken by `arp_rhythm` and `info`.
- **Panel.** A menu's pages are consecutive descriptors after its (pages,
  first) pair; the cursor walks from the last record of one page to the
  first of the next (PRESET EDIT 1 to 2). MOD 1/2 CONTROL (pairs 0xBDC0 /
  0xBDD0) had one page each; `menu_extra_pages` copies the descriptor and
  appends the LFO FADE page. No BACK: as on PRESET EDIT 2, the top-level
  menu is left with its button.
- **Space.** 566 words in six freed blocks; the everyday build now leaves
  475 words of the reclaimed space free (largest run 184, where `diag_pwm`
  sits in its own builds). Panel image 63,904 bytes (1,632 free).

## Control-tick load (diagnostic, 2026-12-14)

- **The tick.** CPU timer 1 interrupts every 75 us: `fn_3ea9ad` sets its
  period to 90 x the period in us, minus 1, and installs the ISR at
  0x3ED5D9 as the PIE INT13 vector (0x3EA9D9); NOW() (`fn_3eaa37`) reads
  the same timer's PRD - TIM. Timer 2 runs free (period 0xFFFFFFFF, no
  prescale, 0x3ED49E). (Corrected 2026-12-14: earlier notes and the first
  load build took timer 2 for the tick, which gave nonsense readings.) The
  ISR saves registers, sets IER = 0x20 and clears INTM, so the panel
  link (SPI-B, PIE group 6) can nest into it, then calls the engine tick
  `fn_3da84f` at 0x3ED5F9 (master clock `fn_3e8b4d`, `fn_3da3fc` with the
  LFOs, bus sources and every mod's tick code, `fn_3d971c`, `fn_3d9873`),
  then walks a software-timer list at 0x1266C and restores.
- **The diagnostic** (`patches/info/build.py --load` writes
  `patches/info/load/`): the ISR's call goes through `info_isr`, which takes
  (timer 1 PRD - TIM) at entry, the cycles since the interrupt, plus the
  timer 2 cycles across `fn_3da84f`. The TIMING page shows LOAD PCT
  (average over a second, % of PRD + 1), PEAK US (worst sample in that
  second) and MAX US (worst since power-up), in place of TEMPO and the LFO
  rows. Not counted: the timer-list walk and the restores (stock). The
  measurement itself adds a few dozen cycles to every sample, equally in
  both builds. State at 0x13F88-0x13F9B.
- **Results on hardware (2026-12-14).** INIT preset; after each flash a full
  power cycle (the state survives a reflash or reset, so the first MAX
  reading was left over from the earlier, wrong build). Stress =
  `python -m sub37fw.measure.stress --seconds 60`, no knobs touched.

  | Build | | LOAD PCT | PEAK US (typical) | MAX US |
  |---|---|---|---|---|
  | base (hexscan + info --load) | idle | 1.1 | 12.5 | 15.7 |
  | base | stress | ~1.3 | 35-37 | 49.5 (one spike) |
  | all mods + info --load | idle | 1.1 | 12.5 | 31.0 |
  | all mods | stress | (not noted) | 40-50 | 60.9 |

  The average is tiny: most ticks do little and the heavy work falls on
  some ticks. The mods add ~5-13 us (450-1,200 cycles) to the busy ticks,
  at or above the earlier estimate of 500-600 cycles, and nothing at idle
  beyond a one-off MAX (likely start-up work). Worst case 81% of the tick:
  no late ticks, but little room for more tick-rate code. The rare spikes
  above the typical peak are probably the panel link's interrupt nesting
  into a heavy tick (IER = 0x20 lets it in). Which mod costs most is not
  measured (one-mod-out builds would show it); slew and the PGM sources
  are the likely ones, both float work every tick.

## Unreached code in the main image (sizing pass, 2026-12-14)

- **Method.** `analysis/c28x_space.py` classes every word of the image with
  `c28x_reach`'s walk (entry point, 32-bit code pointers stored anywhere in
  flash or the initial RAM image, address immediates in reached code):
  74,732 reached, 4,106 freed (the hexscan parser), 167 referenced, 17,985
  orphan. Of the orphans, 12,553 words in 374 runs are code once the copied
  regions (ramfuncs 0x3EDAD1-0x3EDD12, run from RAM 0x50 and holding
  InitFlash, walked as roots since 2026-12-15; the CLA program
  0x3EDD14-0x3EE67F), the data past 0x3EE689 and
  seven runs whose addresses appear as immediates are set aside. Labelled
  list: `docs/data/orphans_main_1.2.0.json`.
- **Identification.** `analysis/c28x_libmatch.py` (exact token sequences,
  linker-filled fields masked) and `analysis/c28x_libfuzzy.py` (5-gram
  voting) against TI's C2000Ware F2806x usblib.lib, rts2800_fpu32.lib and
  the device-support and deprecated driverlib sources compiled at -O0 and
  -O2. Moog used older versions, so few functions match exactly; the
  fuzzy scores (0.2-0.7) plus the RAM each cluster touches and reading the
  code give the labels.

  | Group | Words | What | Confidence |
  |---|---|---|---|
  | USB host stack | 5,189 in 12 runs | usblib usbhostenum (host controller core; one run of 2,213 at 0x3DE2E5), usbhhub (hub driver, 0x3E72CE/0x3E7102), usbmode OTG/dual-mode handlers (0x3E9A0A, 686), host-mode USB interrupt handler 0x3ECE99 (never installed) | high |
  | USB driverlib | 599 in 14 runs | driverlib usb.c calls nothing uses (host address/hub/reset/resume, DMA enable, OTG session request) | high |
  | TI run-time library | 1,294 in 18 runs | realloc (0x3EA3B6; malloc/free at 0x3EA35B/0x3EA2E9 are live, with the `_lock` pointer at 0x12756), C++ vec_newdel array helpers (0x3E9D49), lowlev.c device table and rename/unlink (0x3E98B4, table at 0x12958), CIO time()/clock() (0x3EA16F, 0x3EA2BD) | high to medium |
  | Startup | 172 | SysCtrl/PLL/CSM (0x3EB3BF, 0x3EB2A5) | keep |
  | Moog's own | 5,299 in 328 runs | mostly short dead branches and unused C++ methods; larger: GPIO driver paths (0x3E8D6E, 0x3E8F2E), an ADC setup variant (0x3EAD67), SCI baud selection (0x3E6E4B), setters/getters (0x3EC213, 0x3EC29D), unidentified object code (0x3EA6CF, 0x3EA7A5, 0x3E66CE) | low |

- **USB host is dead by construction.** Parts of the host stack are
  reached (the tick and mode code `fn_3dd805`/`fn_3dd816`, `fn_3dedfc` and
  `fn_3e70bd`-`fn_3e70d3` are called from live code) but the host core,
  hub driver and host interrupt handler have no reached caller and no
  stored pointer. The Sub 37 is a USB device only (USB-B), so this is
  usblib linked whole.
- **Reclaim candidates:** USB host + driverlib + RTS, 7,082 words in 44
  runs (5,849 in runs of 100 words or more), about 15 times the 475 free
  after `lfo_fade`. Not counted: Moog's fragments (too small and too
  uncertain to use).
- **Risks.** (1) The top sectors 0x3F0000-0x3F7FFF (bootloader, not in the
  update) are untraced and could call fixed main-image addresses; unlikely
  for USB host code. (2) 144 computed calls (`LCR *XAR7`) in reached code;
  any table they read is covered by the stored-pointer scan, arithmetic on
  code addresses is not. (3) A wrong label costs nothing as long as the
  run is unreached; only a hardware test can check that (see below).
- **Trap-fill test (2026-12-15): left the unit unbootable. Do not repeat
  it without a tested recovery path.** A test image overwrote every
  candidate run with ITRAP0 (0x0000). It stopped at the Moog splash: no
  LEDs, no USB device, no version with CURSOR held at power-on. The
  power-on bootloader entry described on Moog's forum (Fine Tune and
  Filter Cutoff at minimum, pitch wheel held up) did not enter the
  bootloader, and DIN cannot carry an update, so the unit went to Moog
  support. The test patch has been removed from the repository.
  - Cause: the walk had not followed the ramfuncs. Code run from RAM calls
    flash functions by absolute address; the RAM copy of the MIDI-out
    byte packer (flash 0x3EDC7E, RAM 0x1FD, called from `fn_3ec906` for
    port type 2, USB) calls `fn_3e9f0f`, which queues a USB-MIDI packet in
    a 512-entry ring at 0x10BC0 through `fn_3e9edf`. Both sat in a trapped
    run (0x3E9EA6-0x3E9F25, labelled RTS vec_newdel, wrongly). The main
    loop's port service (`fn_3e6ae2` -> `fn_3e0f21`) sends queued output,
    so the trap fires at the first MIDI byte sent to USB, which happens at
    start-up with or without a cable attached.
  - Fixed in the analysis: `c28x_reach` walks every ramfunc instruction
    as a root (the hexscan free map is unchanged); 161 words became
    reached, 71 of them in the candidate set, and the rest of that run
    (57 words) is dropped. Candidates now 44 runs, 7,082 words. They are
    still unverified on hardware.
  - Before any test that can stop the main firmware from booting: have a
    recovery that does not depend on it, proven on this unit (a JTAG probe
    connected and able to program the main flash, or a confirmed working
    bootloader entry). Recovery of a unit whose main application cannot
    run is still open question 6 above.

## Panel side of bootloader mode (2026-12-15)

Traced in the stock 1.2.0 panel image after the trap-fill test left a unit
at the splash screen.

- **Display states.** The panel's screen state machine (`0x32A4`, called
  from the panel main loop at 0x3F52) switches on a state word: 2 = Moog
  logo splash (bitmap via 0x8CA4), shown until the main chip talks over the
  link; 3 = text splash "Sub 37 v<version> (c)2016 Moog Music" with the
  version the main chip reports (what CURSOR held at power-on shows);
  5 = update mode, which calls `0x2A38` with status codes from link
  +0x148C/+0x148E/+0x1490.
- **Entering update mode.** A link frame with header 0x31B0 from the main
  chip (`0x60D4`) sets link +0x1484 = 1; the button and state handler
  (`0x112C`) checks that flag in states 4 and 5. So the main chip's loader
  announces bootloader mode and the panel follows; nothing found in the
  panel's power-on path (`0x3D04`) reads Filter Cutoff, Fine Tune or the
  pitch wheel to request it.
- **Status codes to text** (`0x2A38`): class 0xB0-0xB7 via a TBH switch;
  0xA0-0xA4 and 0xB0 draw "Getting Code", "Getting Header", "Receiving
  Page %d", "Firmware Updated!", "Flash is Empty" and the like; 0x90/0x91/
  0x94/0x95 the erase messages ("Erasing Flash / Sector: %c", "Erase
  Complete"); 0x80/0x81/0x83 the MIDI and packet errors; strings at
  0x2CD8-0x2EC2, including "Flash Erased / Ready for Code" and "Sub37
  Bootloader / Version %d.%d".
- **Open:** where the main chip gets knob readings before the application
  runs. The application's knob objects read raw values through pointers
  (table around 0x8580-0x85B4, `fn_3e7954`, `fn_3e787b`); what fills it
  (panel link or a converter on the main side) is not traced. The loader's
  check itself is in the resident sectors and can only be read over JTAG.
