"""Collect peripheral and memory references from the panel (ARM) image.

Linear-sweep Thumb-2 disassembly with Capstone; resolves PC-relative literal
loads (LDR rX, [pc, #imm]) and MOVW/MOVT pairs, then groups the resulting
constants by address region. Linear sweep will also decode literal pools and
tables as code, so treat counts as indicative and look at clusters.

usage: python analysis/arm_periph.py panel_arm_1.2.0_00000000.bin
"""
import collections
import struct
import sys

from capstone import CS_ARCH_ARM, CS_MODE_THUMB, Cs
from capstone.arm import ARM_OP_IMM, ARM_OP_MEM, ARM_REG_PC

img = open(sys.argv[1], "rb").read()
md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
md.detail = True
md.skipdata = True

refs = collections.Counter()
movw = {}
for ins in md.disasm(img[0x100:], 0x100):
    if ins.id == 0:
        continue
    m = ins.mnemonic
    if m.startswith("ldr") and len(ins.operands) == 2 and ins.operands[1].type == ARM_OP_MEM \
            and ins.operands[1].mem.base == ARM_REG_PC:
        a = ((ins.address + 4) & ~3) + ins.operands[1].mem.disp
        if 0 <= a <= len(img) - 4:
            refs[struct.unpack("<I", img[a:a + 4])[0]] += 1
    elif m.startswith("movw") and ins.operands[1].type == ARM_OP_IMM:
        movw[ins.operands[0].reg] = ins.operands[1].imm & 0xFFFF
    elif m.startswith("movt") and ins.operands[1].type == ARM_OP_IMM and ins.operands[0].reg in movw:
        refs[(ins.operands[1].imm << 16) | movw.pop(ins.operands[0].reg)] += 1

per = sorted((v, n) for v, n in refs.items() if 0x40000000 <= v < 0x44000000 or 0xE0000000 <= v < 0xE0100000)
ram = sorted(v for v in refs if 0x20000000 <= v < 0x20100000)
flash = sorted(v for v in refs if 0x100 <= v < 0x00100000 and not v & 1)
print("peripheral / system constants:")
for v, n in per:
    print(f"  {v:#010x}  x{n}")
print(f"SRAM constants: {len(ram)}, lowest {ram[0]:#x}, highest {ram[-1]:#x}" if ram else "no SRAM constants")
big = [v for v in flash if v >= len(img)]
print("even constants in 0x%x..0x100000 (possible flash addresses beyond the image):" % len(img),
      [hex(v) for v in big[:40]])
