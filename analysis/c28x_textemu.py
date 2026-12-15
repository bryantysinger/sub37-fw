"""A small C28x interpreter that runs straight from the annotated disassembly.

It covers the instruction subset used by the start-up routines that build
the CLA modulation graph (fn_3e2ae0 and its helpers), not the whole ISA:
anything else raises NotImplementedError with the address, so a run never
silently goes wrong. Floats are kept as raw 32-bit words in the FPU
registers and converted only for FPU arithmetic.

usage (as a library):
    emu = Emu(dis_path, ram_init_path, flash_bin_path)
    emu.stub(0x3E2A15)            # skip a callee (returns at once)
    emu.call(0x3E2AE0)
    emu.mem                       # dict: word address -> 16-bit value
"""

import re
import struct
from pathlib import Path

FLASH_BASE = 0x3D8000

LINE = re.compile(r"^([0-9a-f]{8})\s+([0-9a-f]{4})\s+(?:\|\|)?([A-Z][A-Z0-9]*)\s*(.*?)\s*(;.*)?$")
PAR = re.compile(r"^\s+\|\|\s*([A-Z][A-Z0-9]*)\s*(.*?)\s*(;.*)?$")
DATA = re.compile(r"^([0-9a-f]{8})\s+([0-9a-f]{4})\s*$")


def f2u(x):
    if abs(x) > 3.4e38:
        x = float("inf") if x > 0 else float("-inf")
    return struct.unpack("<I", struct.pack("<f", x))[0]


def u2f(u):
    return struct.unpack("<f", struct.pack("<I", u & 0xFFFFFFFF))[0]


def s16(v):
    v &= 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


def s32(v):
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v & 0x80000000 else v


class Emu:
    def __init__(self, dis, ram_init=None, flash_bin=None):
        self.ins = {}
        order = []
        cur = None
        for ln in Path(dis).read_text().splitlines():
            m = LINE.match(ln)
            if m:
                a = int(m.group(1), 16)
                cur = [m.group(3), m.group(4), None]
                self.ins[a] = cur
                order.append(a)
                continue
            m = PAR.match(ln)
            if m and cur is not None:
                cur[2] = (m.group(1), m.group(2))
        self.size = {}
        for a, b in zip(order, order[1:]):
            self.size[a] = b - a
        if order:                          # the last one: count its listed words
            last, n = order[-1], 0
            for ln in Path(dis).read_text().splitlines():
                m = LINE.match(ln) or DATA.match(ln)
                if m and last <= int(m.group(1), 16) < last + 2:
                    n += 1
            self.size[last] = n
        self.mem = {}
        if ram_init:
            raw = Path(ram_init).read_bytes()
            for i in range(0, len(raw), 2):
                w = raw[i] | raw[i + 1] << 8
                if w:
                    self.mem[i // 2] = w
        self.flash = []
        if flash_bin:
            fl = Path(flash_bin).read_bytes()
            self.flash = [fl[i] | fl[i + 1] << 8 for i in range(0, len(fl), 2)]
        self.r = {f"XAR{i}": 0 for i in range(8)}
        self.r.update(ACC=0, P=0, XT=0, SP=0x0400, DP=0)
        self.f = [0] * 8
        self.cmp = (0, 0)
        self.tc = 0
        self.sxm = 1                       # sign-extension mode (SETC/CLRC SXM)
        self.fcmp = 0
        self.stubs = {}
        self.writes = []

    def stub(self, addr, fn=None):
        self.stubs[addr] = fn

    # memory
    def rd(self, a):
        a &= 0x3FFFFF
        if a >= FLASH_BASE and self.flash:
            return self.flash[a - FLASH_BASE]
        return self.mem.get(a, 0)

    def wr(self, a, v):
        a &= 0x3FFFFF
        self.mem[a] = v & 0xFFFF
        self.writes.append(a)

    def rd32(self, a):
        return self.rd(a) | self.rd(a + 1) << 16

    def wr32(self, a, v):
        self.wr(a, v)
        self.wr(a + 1, v >> 16)

    # registers
    def get(self, name):
        r = self.r
        if name in r:
            return r[name]
        if name == "AL":
            return r["ACC"] & 0xFFFF
        if name == "AH":
            return r["ACC"] >> 16 & 0xFFFF
        if name == "T":
            return r["XT"] >> 16 & 0xFFFF
        if name == "PH":
            return r["P"] >> 16 & 0xFFFF
        if name == "PL":
            return r["P"] & 0xFFFF
        m = re.fullmatch(r"AR([0-7])", name)
        if m:
            return r["XAR" + m.group(1)] & 0xFFFF
        m = re.fullmatch(r"R([0-7])H", name)
        if m:
            return self.f[int(m.group(1))]
        raise NotImplementedError(name)

    def set(self, name, v):
        r = self.r
        if name in ("ACC", "P", "XT"):
            r[name] = v & 0xFFFFFFFF
        elif name.startswith("XAR"):
            r[name] = v & 0x3FFFFF
        elif name in ("SP", "DP"):
            r[name] = v & 0xFFFF
        elif name == "AL":
            r["ACC"] = r["ACC"] & 0xFFFF0000 | v & 0xFFFF
        elif name == "AH":
            r["ACC"] = r["ACC"] & 0xFFFF | (v & 0xFFFF) << 16
        elif name == "T":
            r["XT"] = r["XT"] & 0xFFFF | (v & 0xFFFF) << 16
        elif name == "PH":
            r["P"] = r["P"] & 0xFFFF | (v & 0xFFFF) << 16
        elif name == "PL":
            r["P"] = r["P"] & 0xFFFF0000 | v & 0xFFFF
        elif re.fullmatch(r"AR[0-7]", name):
            k = "XAR" + name[2]
            r[k] = r[k] & 0x3F0000 | v & 0xFFFF
        elif re.fullmatch(r"R[0-7]H", name):
            self.f[int(name[1])] = v & 0xFFFFFFFF
        else:
            raise NotImplementedError(name)

    def isreg(self, s):
        return bool(re.fullmatch(r"(ACC|P|XT|SP|DP|AL|AH|T|PH|PL|XAR[0-7]|AR[0-7]|R[0-7]H)", s))

    def addr(self, op, size):
        """Effective address of a memory operand, applying side effects."""
        m = re.fullmatch(r"@0x([0-9a-f]+)", op)
        if m:
            return self.r["DP"] * 64 + int(m.group(1), 16)
        m = re.fullmatch(r"\*\(0:0x([0-9a-f]+)\)", op)
        if m:
            return int(m.group(1), 16)
        m = re.fullmatch(r"\*\+XAR([0-7])\[(AR[01]|\d+)\]", op)
        if m:
            idx = m.group(2)
            off = self.get(idx) if idx.startswith("AR") else int(idx)
            return self.r["XAR" + m.group(1)] + off
        m = re.fullmatch(r"\*XAR([0-7])(\+\+|--)", op)
        if m:
            k = "XAR" + m.group(1)
            a = self.r[k]
            self.r[k] = a + size if m.group(2) == "++" else a - size
            return a
        if op == "*SP++":
            a = self.r["SP"]
            self.r["SP"] += size
            return a
        if op == "*--SP":
            self.r["SP"] -= size
            return self.r["SP"]
        m = re.fullmatch(r"\*-SP\[(\d+)\]", op)
        if m:
            return self.r["SP"] - int(m.group(1))
        raise NotImplementedError(op)

    def val(self, op, size):
        if op.startswith("#"):
            return int(op[1:], 0)
        if op.startswith("@") and self.isreg(op[1:]):
            return self.get(op[1:])
        if self.isreg(op):
            return self.get(op)
        a = self.addr(op, size)
        return self.rd32(a) if size == 2 else self.rd(a)

    def store(self, op, v, size):
        if op.startswith("@") and self.isreg(op[1:]):
            return self.set(op[1:], v)
        if self.isreg(op):
            return self.set(op, v)
        a = self.addr(op, size)
        if size == 2:
            self.wr32(a, v)
        else:
            self.wr(a, v)

    def cond(self, c):
        sd, ud = self.cmp
        return {
            "UNC": True, "EQ": sd == 0, "NEQ": sd != 0, "LT": sd < 0, "GT": sd > 0,
            "LEQ": sd <= 0, "GEQ": sd >= 0, "LO": ud < 0, "HIS": ud >= 0,
            "HI": ud > 0, "LOS": ud <= 0, "TC": self.tc == 1, "NTC": self.tc == 0,
        }[c]

    def setcmp(self, a, b, bits=16):
        if bits == 16:
            self.cmp = (s16(a) - s16(b), (a & 0xFFFF) - (b & 0xFFFF))
        else:
            self.cmp = (s32(a) - s32(b), (a & 0xFFFFFFFF) - (b & 0xFFFFFFFF))

    def call(self, entry, limit=2_000_000):
        ret = 0xDEAD00
        self.r["SP"] += 2
        self.wr32(self.r["SP"] - 2, ret)
        pc = entry
        rpt = None
        steps = 0
        while pc != ret:
            steps += 1
            if steps > limit:
                raise RuntimeError("step limit")
            if pc in self.stubs:
                fn = self.stubs[pc]
                if fn:
                    fn(self)
                self.r["SP"] -= 2
                pc = self.rd32(self.r["SP"])
                continue
            mn, ops, par = self.ins[pc]
            nxt = pc + self.size[pc]
            if rpt and nxt == rpt[1] and mn != "RPTB":
                rpt[2] -= 1
                if rpt[2] >= 0:
                    nxt = rpt[0]
                else:
                    rpt = None
            if mn == "RPT":
                n = int(ops[1:], 0) + 1
                m2, o2, _ = self.ins[nxt]
                for _ in range(n):
                    self.exec(nxt, m2, o2)
                pc = nxt + self.size[nxt]
                continue
            if mn == "RPTB":
                m = re.fullmatch(r"#\$\+(\d+), AR([0-7])", ops)
                start = nxt
                end = pc + int(m.group(1))
                rpt = [start, end, self.get("AR" + m.group(2))]
                pc = nxt
                continue
            j = self.exec(pc, mn, ops)
            if par:
                self.exec(pc, *par)
            pc = nxt if j is None else j
        return steps

    def exec(self, pc, mn, ops):
        o = [x.strip() for x in re.split(r",(?![^\[]*\])", ops)] if ops else []
        g, s = self.get, self.set
        if mn in ("MOV", "ADD", "SUB") and o and o[0] == "ACC" and "<<" in o[-1]:
            src, sh = (x.strip() for x in o[-1].split("<<"))
            v = self.val(src, 1) & 0xFFFF
            if self.sxm:
                v = s16(v)
            v <<= int(sh, 0)
            s("ACC", v if mn == "MOV" else g("ACC") + (v if mn == "ADD" else -v))
            self.setcmp(g("ACC"), 0, bits=32)
            return None
        if mn in ("SB", "SBF", "B"):
            return pc + int(o[0], 0) if self.cond(o[1]) else None
        if mn == "LB":
            return self.r["XAR" + o[0][4]] if o[0].startswith("*XAR") else int(o[0], 16)
        if mn == "BANZ":
            ar = o[1].rstrip("-")
            v = g(ar)
            s(ar, v - 1)
            return pc + int(o[0], 0) if v != 0 else None
        if mn == "LCR":
            if o[0].startswith("*XAR"):
                tgt = self.r["XAR" + o[0][4]]
            else:
                tgt = int(o[0][3:], 16) if o[0].startswith("fn_") else int(o[0], 16)
            self.r["SP"] += 2
            self.wr32(self.r["SP"] - 2, pc + self.size[pc])
            return tgt
        if mn == "POP" and o[0] == "RPC":  # return addresses live on the stack here
            self.r["SP"] -= 2
            return None
        if mn in ("LRETR",):
            self.r["SP"] -= 2
            return self.rd32(self.r["SP"])
        if mn in ("SETC", "CLRC") and "SXM" in ops:
            self.sxm = 1 if mn == "SETC" else 0
            return None
        if mn in ("EALLOW", "EDIS", "SPM", "SETC", "CLRC", "NOP", "IACK"):
            return None
        if mn == "MOVW" and o[0] == "DP":
            s("DP", int(o[1][1:], 0))
            return None
        if mn == "VMOV32":                 # dis2000's name for MOVL *(0:16bit), loc32
            mn = "MOVL"
        if mn == "MOVL" and len(o) == 3:            # MOVL loc32, ACC, COND
            if self.cond(o[2]):
                self.wr32(self.addr(o[0], 2), g("ACC"))
            return None
        if mn == "MOVL":
            d, src = o
            if src.startswith("#"):
                v = int(src[1:], 0)
            else:
                v = self.val(src, 2)
            self.store(d, v, 2)
            if d == "ACC":                 # loads into ACC set N and Z
                self.setcmp(v, 0, bits=32)
            return None
        if mn == "MOV32":
            d, src = o[0], o[1]
            v = self.val(src, 2) if not src.startswith("#") else int(src[1:], 0)
            self.store(d, v, 2)
            return None
        if mn == "MOVB":
            d, src = o[0], o[1]
            if len(o) == 3 and not self.cond(o[2]):
                return None
            v = int(src[1:], 0)
            if d.startswith("XAR") or d == "ACC":
                s(d, v)
            else:
                self.store(d, v, 1)
            return None
        if mn == "MOV":
            d, src = o[0], o[1]
            if d == "ACC":
                v = self.val(src, 1) & 0xFFFF
                if self.sxm:
                    v = s16(v) & 0xFFFFFFFF
                s("ACC", v)
                self.setcmp(v, 0, bits=32)
                return None
            v = self.val(src, 1)
            self.store(d, v, 1)
            if d in ("AL", "AH"):          # loads into AL/AH set N and Z
                self.setcmp(v, 0)
            return None
        if mn == "MOVU":
            s("ACC", self.val(o[1], 1))
            return None
        if mn == "MOVZ":
            k = "XAR" + o[0][2]
            self.r[k] = self.val(o[1], 1) & 0xFFFF
            return None
        if mn in ("ADDB", "SUBB"):
            d, v = o[0], int(o[1][1:], 0)
            if mn == "SUBB":
                v = -v
            s(d, g(d) + v)
            return None
        if mn in ("ADD", "SUB"):
            d, src = o
            v = self.val(src, 1)
            if mn == "SUB":
                v = -v
            if self.isreg(d):
                s(d, g(d) + v)
                if d in ("AL", "AH"):
                    self.setcmp(g(d), 0)
            else:
                a = self.addr(d, 1)
                self.wr(a, self.rd(a) + v)
            return None
        if mn in ("INC", "DEC"):
            a = self.addr(o[0], 1)
            self.wr(a, self.rd(a) + (1 if mn == "INC" else -1))
            return None
        if mn == "ADDL":
            d, src = o
            v = self.val(src, 2)
            if self.isreg(d):
                s(d, g(d) + v)
            else:
                a = self.addr(d, 2)
                self.wr32(a, self.rd32(a) + v)
            return None
        if mn == "ADDU":
            s(o[0], g(o[0]) + (self.val(o[1], 1) & 0xFFFF))
            return None
        if mn == "ADDUL":
            s(o[0], g(o[0]) + self.val(o[1], 2))
            return None
        if mn in ("SUBL", "SUBUL"):
            v = self.val(o[1], 2)
            if self.isreg(o[0]):
                s(o[0], g(o[0]) - v)
            else:
                a = self.addr(o[0], 2)
                self.wr32(a, self.rd32(a) - v)
            return None
        if mn == "LSL":
            s(o[0], g(o[0]) << int(o[1], 0))
            return None
        if mn == "SFR":
            s(o[0], s32(g(o[0])) >> int(o[1], 0))
            return None
        if mn == "MPYB":
            s("P", s16(g("T")) * int(o[2][1:], 0))
            return None
        if mn == "MOVA":
            s("ACC", g("ACC") + g("P"))
            s("T", self.val(o[1], 1))
            return None
        if mn == "CMPB":
            self.setcmp(g(o[0]), int(o[1][1:], 0))
            return None
        if mn == "CMPL":
            self.setcmp(g(o[0]), self.val(o[1], 2), bits=32)
            return None
        if mn == "CMP":
            self.setcmp(self.val(o[0], 1), self.val(o[1], 1))
            return None
        if mn == "TEST" and o[0] == "ACC":
            self.setcmp(g("ACC"), 0, bits=32)
            return None
        if mn == "TBIT":
            self.tc = self.val(o[0], 1) >> int(o[1][1:], 0) & 1
            return None
        if mn in ("AND", "OR", "XOR") and (len(o) == 3 or o[1].startswith("#") or o[0] in ("AL", "AH")):
            op = {"AND": lambda x, y: x & y, "OR": lambda x, y: x | y, "XOR": lambda x, y: x ^ y}[mn]
            if len(o) == 3:
                v = self.val(o[1], 1)
                k = int(o[2][1:], 0)
                s(o[0], op(v, k))
                return None
            if not o[1].startswith("#"):              # AL/AH op= loc16 (sets N, Z)
                s(o[0], op(g(o[0]), self.val(o[1], 1)))
                self.setcmp(g(o[0]), 0)
                return None
            d, k = o[0], int(o[1][1:], 0)
            if self.isreg(d):
                s(d, op(g(d), k))
                if d in ("AL", "AH"):
                    self.setcmp(g(d), 0)
            else:
                a = self.addr(d, 1)
                self.wr(a, op(self.rd(a), k))
            return None
        if mn == "XORB":
            s(o[0], g(o[0]) ^ int(o[1][1:], 0))
            return None
        if mn == "ANDB":
            s(o[0], g(o[0]) & int(o[1][1:], 0))
            return None
        if mn == "ORB":
            s(o[0], g(o[0]) | int(o[1][1:], 0))
            return None
        if mn == "MOVIZ":
            s(o[0] + "H", int(o[1][1:], 0) << 16)
            return None
        if mn == "MOVXI":
            s(o[0], g(o[0]) & 0xFFFF0000 | int(o[1][1:], 0))
            return None
        if mn == "ZERO":
            s(o[0] + "H", 0)
            return None
        if mn in ("MPYF32", "ADDF32", "SUBF32"):
            def fv(x):
                return u2f(int(x[1:], 0) << 16) if x.startswith("#") else u2f(g(x))
            a, b = fv(o[1]), fv(o[2])
            r = {"MPYF32": a * b, "ADDF32": a + b, "SUBF32": a - b}[mn]
            s(o[0], f2u(r))
            return None
        if mn in ("MPYU", "MPY", "MPYXU") and o[1] == "T":
            a, b = g("T"), self.val(o[2], 1)
            if mn == "MPYXU":                       # signed T x unsigned operand
                a = s16(a)
            if mn == "MPY":
                a, b = s16(a), s16(b)
            s(o[0], a * b)
            return None
        if mn in ("IMPYXUL", "IMPYL"):
            a = s32(g("XT"))
            b = self.val(o[2], 2)
            b = b & 0xFFFFFFFF if mn == "IMPYXUL" else s32(b)
            s(o[0], a * b)
            return None
        if mn == "CMPF32":
            a = u2f(g(o[0]))
            b = u2f(int(o[1][1:], 0) << 16) if o[1].startswith("#") and not o[1].startswith("#0.") \
                else (float(o[1][1:]) if o[1].startswith("#") else u2f(g(o[1])))
            self.fcmp = (a > b) - (a < b)
            return None
        if mn == "MOVST0":                 # float flags to ST0 (NF, ZF)
            self.cmp = (self.fcmp, self.fcmp)
            return None
        if mn in ("MAXF32", "MINF32"):
            a, b = u2f(g(o[0])), u2f(g(o[1]))
            s(o[0], f2u(max(a, b) if mn == "MAXF32" else min(a, b)))
            return None
        if mn in ("ABSF32", "NEGF32"):
            a = u2f(g(o[1]))
            s(o[0], f2u(abs(a) if mn == "ABSF32" else -a))
            return None
        if mn == "EINVF32":
            a = u2f(g(o[1]))
            s(o[0], f2u(1.0 / a if a else float("inf")))
            return None
        if mn in ("F32TOUI32", "F32TOI32", "F32TOI16", "F32TOI16R", "F32TOUI16"):
            a = u2f(g(o[1]))
            v = round(a) if mn.endswith("R") else int(a)
            s(o[0], v & 0xFFFFFFFF)
            return None
        if mn in ("I32TOF32", "I16TOF32", "UI16TOF32"):
            v = self.val(o[1], 2 if mn == "I32TOF32" else 1)
            v = s32(v) if mn == "I32TOF32" else (s16(v) if mn == "I16TOF32" else v & 0xFFFF)
            s(o[0], f2u(float(v)))
            return None
        if mn == "UI32TOF32":
            s(o[0], f2u(float(self.val(o[1], 2) & 0xFFFFFFFF)))
            return None
        raise NotImplementedError(f"{pc:#x} {mn} {ops}")
