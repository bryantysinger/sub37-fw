# Sub 37 / Subsequent 37 update file format

Recovered from Moog's 1.1.0 and 1.2.0 update files. `sub37fw` parses and
rebuilds every one of them byte for byte (see `tests/`). Field names below are
working labels. Anything marked unknown has been observed but not explained.

## Files

| Step | Manual-update file | `.mfw` member | Contents |
|---|---|---|---|
| 1 | `sub37_1_2_0_step1.syx` | (none) | `F0 04 0C 11 F7`, enter update mode |
| 2 | `..._step2.syx` | `sub37-fw2-<ver>.syx` | main (C28x) image |
| 3 | `..._step3.syx` | `sub37-fw3-<ver>.syx` | panel announce header; 1.2.0 also sends a 756-byte command `0x09` block first |
| 4 | `..._step4.syx` | `sub37-fw4-<ver>.syx` | panel (ARM) image |

The `.mfw` files inside the macOS updater app are plain zip archives. They
also hold a `.sha` file with SHA-256 hashes of the three `.syx` members. The
1.2.0 updater bundles both 1.1.0 and 1.2.0.

## SysEx framing

Each data step is one long SysEx message: `F0 04 0C`, a body, then `F7`. The
body mixes two kinds of bytes:

- **Words.** A 16-bit word `w` is sent as three bytes:
  `0x40 | w>>12`, `(w>>6) & 0x3F`, `w & 0x3F`.
- **Gaps.** Runs of other 7-bit bytes, nearly all `00`. They appear to pace
  the transfer while the unit erases and programs flash.

The gap patterns are fixed:

| Where | Bytes |
|---|---|
| Preamble (first byte is the command, `00`) | `00`×10, `02`, `00`×66, `01`, `00`×64, `01` (143 bytes) |
| Before each main record | `00`×64, `01` |
| Before each panel record | (`00`×64, `01`) × 3 |
| After the last record | `00`×64, `01` |

## File header (16 words)

| Word | Value | Meaning |
|---|---|---|
| 0 | `0x12` / `0x32` / `0x31` | main data / panel data / panel announce |
| 1 | `0x10` | header length |
| 2 | count | main: 128-word pages in the programmed region (`0x300` = 0x3D8000 to 0x3EFFFF); panel: Intel HEX data lines, EOF line excluded |
| 3 | 0 | |
| 4 | `0x37` | product |
| 5, 6 | 1, 1 | unknown |
| 7 | rev | 1 in 1.1.0, 2 in 1.2.0; unknown meaning |
| 8, 9 | 0 | |
| 10 | `0xFFFF` | unknown |
| 11 | 0 | |
| 12, 13 | value (lo, hi) | main: C28x entry point (`_c_int00`); panel: image length in bytes |
| 14 | checksum | sum of words 0 to 13, mod 2¹⁶. Moog's announce header (`0x31`) carries a different value, but the synth does not check it (tested 2026-12-06), so the plain sum works |
| 15 | 0 | |

## Records (136 words)

| Word | Meaning |
|---|---|
| 0 | `0x13` main, `0x33` panel |
| 1 | `0x88` (136, the record length) |
| 2 | n, payload words used |
| 3 | 0 |
| 4, 5 | address lo, hi. Main: C28x word address. Panel: the Intel HEX line's load address; the EOF line carries the image length |
| 6 | checksum: sum of words 0 to 5 plus the payload, mod 2¹⁶ (panel quirk below) |
| 7… | payload. Main: 128 program words per record. Panel: one Intel HEX line, one ASCII character per word, `\n` line ending, uppercase hex, 32 data bytes per line |
| rest | padding |

**Panel quirk.** Moog's encoder kept each Intel HEX line in a 129-word buffer
that it reused without clearing. It sent the whole buffer and summed n+1 of
its words. So after a short line, the record's padding holds stale text from
earlier lines, and the checksum includes the first stale word. This affects
the last two panel records in each release, the short final data line and the
EOF line. It is unknown whether the unit checks this word, or how. `sub37fw`
reproduces the quirk so that rebuilt files match Moog's exactly.

## Images

| | Main | Panel |
|---|---|---|
| CPU | TI C2000, C28x | ARM Cortex-M4F, TI LM4F/TM4C123 family |
| Addressing | 16-bit words | bytes |
| Programmed range | 0x3D8000 to 0x3EFFFF (1.2.0 uses up to 0x3EFADD) | 0x0 to 0xF237 in 1.2.0 |
| Entry | header value, `_c_int00` | reset vector |

See `notes.md` for how these identifications were made and how confident they are.
