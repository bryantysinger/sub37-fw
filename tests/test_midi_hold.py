"""Hold MIDI to open TIMING (patches/info, panel routines at 0x1350 and
0x153C). Runs the panel's own button handler fn_112c on the patched image
under unicorn, one call per 10 ms tick, with a fake UI object; calls that
reach the main processor or the value cache are stubbed (returning 0) and
logged, everything else is the stock code."""

import json
import struct
from pathlib import Path

import pytest

from sub37fw import panelpatch

unicorn = pytest.importorskip("unicorn")
from unicorn import arm_const as A  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
STOCK = ROOT / "work" / "extract" / "panel_arm_1.2.0_00000000.bin"

HANDLER = 0x112C
UI, GPIO, CACHE, STACK_TOP, DONE = 0x20001000, 0x20004000, 0x20003000, 0x2000F000, 0xFFF0
INIT_MENUS = [0xBE38, 0xBE60, 0xBE40, 0xBDA8, 0xBD88, 0xBDC0, 0xBDD0, 0xBE48, 0xBD70, 0xBDE8, 0xBDF8]
STUBS = {0x522C, 0x986C, 0x6E8C, 0x8990, 0x4280, 0x84A0, 0x9282, 0x7D56, 0x8F88, 0x8B28,
         0x8204, 0x87A8, 0x96C0, 0x8DE0, 0x77D6}
# button bit -> (GPIO word offset, bit), active low (fn_7590)
PINS = {0x20: (4, 16), 0x40: (4, 17), 0x80: (4, 18), 0x100: (4, 19)}
MIDI, PRESET = 0x20, 0x80
PRESET_EDIT, TIMING_PAGE = 0xBE40, 0xBC90


def image():
    img = STOCK.read_bytes()
    for n in ("pgm_sources", "arp_rhythm", "info"):
        img = panelpatch.apply(img, json.loads((ROOT / "patches" / n / "panel_edits.json").read_text()))
    return img


class Panel:
    def __init__(self, img):
        self.img = img
        mu = self.mu = unicorn.Uc(unicorn.UC_ARCH_ARM, unicorn.UC_MODE_THUMB | unicorn.UC_MODE_MCLASS)
        mu.mem_map(0, 0x10000)
        mu.mem_write(0, img)
        mu.mem_write(DONE, b"\xfe\xe7")
        mu.mem_map(0x20000000, 0x10000)
        self.w(UI, 4)                                  # running
        self.w(UI + 0x68, CACHE)
        self.w(UI + 0x6C, GPIO)
        for m, menu in enumerate(INIT_MENUS):
            self.w(UI + 0x78 + 0x2C * m, menu)
        self.calls = []
        self.buttons = 0
        self.t = 1_000_000
        mu.hook_add(unicorn.UC_HOOK_CODE, self._stub)
        for _ in range(3):
            self.tick()

    def w(self, a, v):
        self.mu.mem_write(a, struct.pack("<I", v & 0xFFFFFFFF))

    def r(self, a):
        return struct.unpack("<I", self.mu.mem_read(a, 4))[0]

    def _stub(self, mu, addr, size, _):
        if addr in STUBS:
            self.calls.append((addr, mu.reg_read(A.UC_ARM_REG_R1), mu.reg_read(A.UC_ARM_REG_R2)))
            if addr == 0x522C:                         # cache miss: an int 0
                out = mu.reg_read(A.UC_ARM_REG_R0)
                mu.mem_write(out, b"i\0\0\0\0\0\0\0")
            mu.reg_write(A.UC_ARM_REG_R0, 0)
            mu.reg_write(A.UC_ARM_REG_PC, mu.reg_read(A.UC_ARM_REG_LR))

    def tick(self, ms=10):
        self.t += ms * 1000
        words = {4: 0xFFFFFFFF, 8: 0xFFFFFFFF}
        for bit, (off, pin) in PINS.items():
            if self.buttons & bit:
                words[off] &= ~(1 << pin)
        for off, v in words.items():
            self.w(GPIO + off, v)
        mu = self.mu
        mu.reg_write(A.UC_ARM_REG_SP, STACK_TOP)
        mu.reg_write(A.UC_ARM_REG_R0, UI)
        mu.reg_write(A.UC_ARM_REG_R1, self.t)
        mu.reg_write(A.UC_ARM_REG_LR, DONE | 1)
        mu.emu_start(HANDLER | 1, DONE, count=200_000)
        assert mu.reg_read(A.UC_ARM_REG_PC) == DONE

    def hold(self, bits, ms):
        self.buttons |= bits
        for _ in range(ms // 10):
            self.tick()

    def release(self, bits, ms=50):
        self.buttons &= ~bits
        for _ in range(ms // 10):
            self.tick()

    @property
    def mode(self):
        return self.r(UI + 0x74)

    def stack(self, mode=None):
        base = UI + 0x78 + 0x2C * (self.mode if mode is None else mode)
        depth = self.r(base + 0x28)
        return [(self.r(base + 8 * k), self.r(base + 8 * k + 4) & 0xFFFFFF) for k in range(depth + 1)]


@pytest.fixture
def panel():
    if not STOCK.exists():
        pytest.skip("no extracted panel image")
    return Panel(image())


def timing(img):
    k, menu = panelpatch.find_link(img, TIMING_PAGE, "TIMING        >>")
    return k, menu


def test_short_midi_opens_the_midi_menu_on_release(panel):
    panel.hold(MIDI, 200)
    assert panel.mode == 0                   # nothing on the press any more
    panel.release(MIDI)
    assert panel.mode == 3


def test_hold_midi_opens_timing_under_preset_edit_2(panel):
    k, menu = timing(panel.img)
    panel.hold(MIDI, 700)
    assert panel.mode == 0
    panel.hold(MIDI, 200)                    # past 0.8 s
    assert panel.mode == 2
    assert panel.stack() == [(PRESET_EDIT, 1 | k << 8), (menu, 0)]
    count, first = struct.unpack_from("<2I", panel.img, menu)
    tmpl = struct.unpack_from("<I", panel.img, first)[0]
    assert panel.img[tmpl:tmpl + 8] == b"\\iTIMING"
    panel.hold(MIDI, 2000)                   # still held: stays put
    panel.release(MIDI)
    assert panel.mode == 2                   # the release is consumed
    assert panel.stack() == [(PRESET_EDIT, 1 | k << 8), (menu, 0)]


def test_preset_then_leaves_and_midi_still_works(panel):
    panel.hold(MIDI, 1000)
    panel.release(MIDI)
    panel.hold(PRESET, 100)
    panel.release(PRESET)
    assert panel.mode == 0                   # PRESET leaves the menu, as stock
    panel.hold(MIDI, 100)
    panel.release(MIDI)
    assert panel.mode == 3


def test_preset_hold_is_unchanged(panel):
    panel.hold(PRESET, 900)
    assert panel.mode == 2
    assert panel.stack() == [(PRESET_EDIT, 0)]
    panel.release(PRESET)
    assert panel.mode == 2
    panel.hold(PRESET, 100)
    panel.release(PRESET)
    assert panel.mode == 0


def test_hold_midi_with_another_button_does_nothing(panel):
    panel.hold(MIDI | PRESET, 1000)
    assert panel.mode == 0
