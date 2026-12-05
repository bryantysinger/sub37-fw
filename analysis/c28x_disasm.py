"""Disassemble the main (C28x) image with TI's dis2000 and annotate it.

dis2000 only reads object files, so the flat image is wrapped in a one-section
ELF linked at 0x3D8000 (an `entry` label marks the header's entry point).
The listing is then annotated:

  * every LCR target gets a `fn_XXXXXX:` label and a caller count
  * `MOVL XARn, #addr` (and other 22-bit immediates) that point at a
    NUL-terminated string in the image get the string as a comment
  * DP page loads in the peripheral frames get the F2806x peripheral name

Requires TI's C2000 code generation tools (cl2000, dis2000). Point
TI_CGT_C2000 at the install directory (the one containing bin/).

usage: python analysis/c28x_disasm.py main_c28x_1.2.0_3d8000.bin ENTRY OUTDIR
  e.g. python analysis/c28x_disasm.py work/extract/main_c28x_1.2.0_3d8000.bin 0x3ED621 work/c28x
"""

import collections
import os
import re
import subprocess
import sys
from pathlib import Path

BASE = 0x3D8000

# F2806x peripheral frames, by 64-word DP page. From TI's F2806x memory map;
# verify against the datasheet before relying on a name.
PERIPH = {
    0x0880: "DevEmu", 0x0A80: "Flash", 0x0AC0: "CSM", 0x0B00: "AdcResult",
    0x0C00: "CpuTimer", 0x0CC0: "PieCtrl", 0x0D00: "PieVect", 0x0D40: "PieVect",
    0x0D80: "PieVect", 0x0DC0: "PieVect", 0x1400: "Cla1",
    0x4000: "USB0", 0x5000: "McBSPA",
    0x6800: "EPwm1", 0x6840: "EPwm2", 0x6880: "EPwm3", 0x68C0: "EPwm4",
    0x6900: "EPwm5", 0x6940: "EPwm6", 0x6980: "EPwm7", 0x69C0: "EPwm8",
    0x6A00: "ECap1", 0x6A20: "ECap2", 0x6A40: "ECap3", 0x6B00: "EQep1", 0x6B40: "EQep2",
    0x6F80: "GpioCtrl", 0x6FC0: "GpioData", 0x7000: "SysCtrl", 0x7040: "SciA/XINT",
    0x7100: "Adc", 0x7740: "SpiA/SciB", 0x7780: "SpiB", 0x7900: "I2cA",
}


def build_elf(image: Path, entry: int, out: Path, cgt: Path) -> Path:
    data = image.read_bytes()
    words = [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]
    asm = out / "main.asm"
    with asm.open("w") as f:
        f.write('\t.global entry\n\t.sect ".text"\n')
        for i, w in enumerate(words):
            if BASE + i == entry:
                f.write("entry:\n")
            f.write(f"\t.word 0x{w:04x}\n")
    cmd = out / "main.cmd"
    cmd.write_text(f"MEMORY {{ FLASH : origin = 0x{BASE:X}, length = 0x{len(words):X} }}\n"
                   "SECTIONS { .text : > FLASH }\n")
    cl = str(cgt / "bin" / "cl2000")
    subprocess.run([cl, "--abi=eabi", "-c", "main.asm"], cwd=out, check=True)
    subprocess.run([cl, "--abi=eabi", "-z", "main.obj", "main.cmd", "-o", "main.out",
                    "--entry_point=entry"], cwd=out, check=True)
    subprocess.run([str(cgt / "bin" / "dis2000"), "-e", "-q", "main.out", "main.dis"],
                   cwd=out, check=True)
    return out / "main.dis"


def strings(words, min_len=4):
    found = {}
    i = 0
    while i < len(words):
        j = i
        while j < len(words) and (0x20 <= words[j] < 0x7F or words[j] in (9, 10, 13)):
            j += 1
        if j - i >= min_len and j < len(words) and words[j] == 0:
            found[BASE + i] = "".join(chr(w) for w in words[i:j])
        i = j + 1
    return found


LINE = re.compile(r"^([0-9a-f]{8})\s+([0-9a-f]{4})\s+(\S+)\s*(.*)$")


def annotate(dis: Path, image: Path, out: Path) -> None:
    data = image.read_bytes()
    words = [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]
    strs = strings(words)
    lines = dis.read_text().splitlines()
    calls = collections.Counter()
    for ln in lines:
        m = LINE.match(ln)
        if m and m.group(3) == "LCR":
            t = re.match(r"(0x[0-9a-f]+)", m.group(4))
            if t:
                calls[int(t.group(1), 16)] += 1
    res = []
    for ln in lines:
        m = LINE.match(ln)
        if not m:
            res.append(ln)
            continue
        addr, mn, ops = int(m.group(1), 16), m.group(3), m.group(4)
        if addr in calls:
            res.append("")
            res.append(f"fn_{addr:06x}:    ; {calls[addr]} caller(s)")
        note = []
        for imm in re.findall(r"#(0x[0-9a-f]+)", ops):
            v = int(imm, 16)
            if v in strs:
                note.append(repr(strs[v]))
            if mn == "MOVW" and ops.startswith("DP"):
                page = v << 6
                if page in PERIPH:
                    note.append(f"DP -> {PERIPH[page]} ({page:#06x})")
            elif mn.startswith("MOVL") and (v & ~0x3F) in PERIPH:
                note.append(f"-> {PERIPH[v & ~0x3F]}+{v & 0x3F:#x}")
        if mn == "LCR":
            t = re.match(r"(0x[0-9a-f]+)", ops)
            if t:
                ops = ops.replace(t.group(1), f"fn_{int(t.group(1), 16):06x}", 1)
                ln = ln[:m.start(4)] + ops
        res.append(ln + (("    ; " + "; ".join(note)) if note else ""))
    (out / "main_annotated.dis").write_text("\n".join(res) + "\n")
    with (out / "functions.tsv").open("w") as f:
        f.write("address\tcallers\n")
        for a, n in sorted(calls.items()):
            f.write(f"{a:06x}\t{n}\n")
    with (out / "strings.tsv").open("w") as f:
        f.write("address\tstring\n")
        for a, s in sorted(strs.items()):
            f.write(f"{a:06x}\t{s}\n")
    print(f"{len(calls)} call targets, {len(strs)} strings -> {out}")


def main():
    image, entry, out = Path(sys.argv[1]), int(sys.argv[2], 0), Path(sys.argv[3])
    cgt = Path(os.environ.get("TI_CGT_C2000", ""))
    if not (cgt / "bin" / "dis2000").exists():
        sys.exit("set TI_CGT_C2000 to the C2000 code generation tools directory")
    out.mkdir(parents=True, exist_ok=True)
    annotate(build_elf(image.resolve(), entry, out, cgt), image, out)


if __name__ == "__main__":
    main()
