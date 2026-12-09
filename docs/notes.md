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
  pressed together, after turning KNOB SHIFT off. Which buttons is not yet
  identified.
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
- **LFOs.** One control tick runs both LFOs: CPU timer 2 (period 75 us,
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
  RATE LED, so that LED (and its brightness bug) belongs to the panel
  processor. The MOD 2 LED reaches its PWM without the LED-object path the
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
  VARIANCE routine `fn_3d9d0b` at 0x3D9DF8. `pgm_sources` takes that call
  (`pgm_note`) to strike PING on both buses (0x13E06/0x13E07), then
  continues into `fn_3d9d0b`. Each mod bus has a third destination knob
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
