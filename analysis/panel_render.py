"""Render panel screens from the real panel firmware (unicorn).

Boots the panel image from reset to its main loop (clock query stubbed),
then sets the UI state, puts values into the panel's value cache the way
frames from the main processor would (fn_4280), calls the screen drawer
fn_32a4(ui, now, display, leds) and reads the display's 128x64 frame
buffer (display + 0xC, 1 KiB). Writes a PNG.

    python analysis/panel_render.py out.png [--patched] [--mode N] ...
"""

from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path

from unicorn import Uc, UcError, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
from unicorn import arm_const as A

ROOT = Path(__file__).resolve().parents[1]
STOCK = ROOT / "work" / "extract" / "panel_arm_1.2.0_00000000.bin"
RESET, MAIN_LOOP, HALT, DONE = 0x8174, 0x3EC2, 0x706E, 0x1FFF0
DRAW, CACHE_PUT, BUTTONS = 0x32A4, 0x4280, 0x112C
STUBS = {0x5D30: 80_000_000}            # SysCtlClockGet: the RCC registers read as 0 here


def patched_image(names=("pgm_sources", "arp_rhythm", "info", "lfo_fade"), reuse=True, fill_free=False) -> bytes:
    """The everyday panel image, as `sub37fw build` makes it."""
    from sub37fw import panelpatch
    specs = [json.loads((ROOT / "patches" / n / "panel_edits.json").read_text()) for n in names]
    return panelpatch.apply_all(STOCK.read_bytes(), specs, reuse=reuse, fill_free=fill_free)


class Panel:
    def __init__(self, img: bytes):
        mu = self.mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        mu.mem_map(0, 0x20000)
        mu.mem_write(0, img)
        mu.mem_write(DONE, b"\xfe\xe7")
        mu.mem_map(0x20000000, 0x10000)
        mu.mem_map(0x40000000, 0x100000)          # peripherals: plain memory
        mu.mem_map(0xE0000000, 0x100000)
        mu.hook_add(UC_HOOK_CODE, self._hook)
        self._stop = MAIN_LOOP
        self._run(RESET, None)
        self.sp = mu.reg_read(A.UC_ARM_REG_SP)
        self.ui, self.display, self.leds = self.sp + 0x14A8, self.sp + 0x1704, self.sp + 0x171C
        self.cache = self.r32(self.ui + 0x68)
        self.fb = self.r32(self.display + 0xC)
        self.t = 10_000_000
        self.w32(self.ui, 4)                       # running
        # the GPIO read as 0 while booting, i.e. every button down: start with
        # none (else the first tick releases them all, MIDI included)
        self.w32(self.ui + 0x28, 0)
        self.w32(self.ui + 0x3C, 0)

    def _hook(self, mu, addr, size, _):
        if addr in STUBS:
            mu.reg_write(A.UC_ARM_REG_R0, STUBS[addr])
            mu.reg_write(A.UC_ARM_REG_PC, mu.reg_read(A.UC_ARM_REG_LR))
        elif addr == HALT:
            raise RuntimeError("panel firmware halted (fn_92a0 error path)")
        elif addr == self._stop:
            mu.emu_stop()

    def _run(self, fn, sp, *args):
        mu = self.mu
        for r, v in zip((A.UC_ARM_REG_R0, A.UC_ARM_REG_R1, A.UC_ARM_REG_R2, A.UC_ARM_REG_R3), args):
            mu.reg_write(r, v & 0xFFFFFFFF)
        if sp is not None:
            mu.reg_write(A.UC_ARM_REG_SP, sp)
            mu.reg_write(A.UC_ARM_REG_LR, DONE | 1)
        mu.emu_start(fn | 1, DONE, count=50_000_000)
        return mu.reg_read(A.UC_ARM_REG_R0)

    def call(self, fn, *args):
        self._stop = DONE
        return self._run(fn, self.sp - 0x800, *args)

    def w32(self, a, v):
        self.mu.mem_write(a, struct.pack("<I", v & 0xFFFFFFFF))

    def r32(self, a):
        return struct.unpack("<I", self.mu.mem_read(a, 4))[0]

    def put(self, ident: int, value, kind: str = "i"):
        """A cached value, as a frame from the main processor stores it."""
        if kind == "f":
            raw = struct.unpack("<I", struct.pack("<f", value))[0]
        else:
            raw = int(value)
        self.call(CACHE_PUT, self.cache, ident, ord(kind), raw)

    def name(self, text: str):
        b = text.encode()[:24].ljust(24, b" ")
        self.mu.mem_write(self.cache + 0x1440, b + b"\0")

    def mode(self, m: int, menu: int | None = None, cursor: int = 0):
        self.w32(self.ui + 0x74, m)
        if menu is not None:
            base = self.ui + 0x78 + 0x2C * m
            self.w32(base, menu)
            self.w32(base + 4, cursor)
            self.w32(base + 0x28, 0)

    def draw(self) -> bytes:
        self.t += 50_000
        self.mu.mem_write(self.fb, b"\0" * 1024)
        self.call(DRAW, self.ui, self.t, self.display, self.leds)
        return bytes(self.mu.mem_read(self.fb, 1024))


def to_png(fb: bytes, path, scale=4, layout="pages"):
    from PIL import Image
    img = Image.new("L", (128, 64))
    px = img.load()
    for y in range(64):
        for x in range(128):
            if layout == "pages":
                on = fb[(y // 8) * 128 + x] >> (7 - y % 8) & 1
            else:
                on = fb[y * 16 + x // 8] >> (7 - x % 8) & 1
            px[x, y] = 230 if on else 20
    img.resize((128 * scale, 64 * scale), Image.NEAREST).save(path)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--patched", action="store_true")
    ap.add_argument("--layout", default="pages")
    a = ap.parse_args()
    p = Panel(patched_image() if a.patched else STOCK.read_bytes())
    p.name("BIG LEAD BASS AND MORE")
    to_png(p.draw(), a.out, layout=a.layout)


# button bit -> GPIO + 4 bit (active low, fn_7590): 0x20 MIDI, 0x40 GLOBAL,
# 0x80 PRESET; 0x01-0x10 the display's buttons (0x10 opens SAVE, mode 7)
GPIO_PINS = {0x01: 25, 0x02: 24, 0x04: 26, 0x08: 27, 0x10: 28, 0x20: 16, 0x40: 17, 0x80: 18, 0x100: 19}


def press(p: Panel, bits: int, ms: int):
    """Hold buttons for `ms` through the real button handler, then release."""
    gpio = p.r32(p.ui + 0x6C)

    def tick(down):
        v = 0xFFFFFFFF
        for b, pin in GPIO_PINS.items():
            if down & b:
                v &= ~(1 << pin)
        p.w32(gpio + 4, v)
        p.w32(gpio + 8, 0xFFFFFFFF)
        p.t += 10_000
        p.call(BUTTONS, p.ui, p.t)

    for _ in range(ms // 10):
        tick(bits)
    for _ in range(5):
        tick(0)
