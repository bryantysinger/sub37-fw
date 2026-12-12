"""Hold MIDI to switch the info home screen (patches/info, panel side).
Boots the patched panel firmware under unicorn (analysis/panel_render.py)
and drives its own button handler and screen drawer."""

import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
pytest.importorskip("unicorn")
import panel_render as R  # noqa: E402

MIDI, PRESET = 0x20, 0x80
INFO_ON = 0x4F464E49
PICK = 0x70E4                                # the current page's menu


@pytest.fixture(scope="module")
def image():
    if not R.STOCK.exists():
        pytest.skip("no extracted panel image")
    return R.patched_image()


@pytest.fixture
def panel(image):
    p = R.Panel(image)
    p.name("BIG LEAD BASS AND MORE")
    p.put(0x603, 1)
    return p


def mode(p):
    return p.r32(p.ui + 0x74)


def on(p):
    return p.r32(p.ui + 0x9C) == INFO_ON


def title(p, menu):
    desc = p.r32(menu + 4)
    tmpl = p.r32(desc)
    return bytes(p.mu.mem_read(tmpl, 16))


def test_short_midi_opens_the_midi_menu_on_release(panel):
    assert mode(panel) == 0
    R.press(panel, MIDI, 200)
    assert mode(panel) == 3 and not on(panel)


def test_hold_midi_switches_the_home_screen(panel):
    stock = panel.call(PICK, panel.ui)
    assert stock == 0xBE38
    R.press(panel, MIDI, 1000)
    assert mode(panel) == 0 and on(panel)
    info = panel.call(PICK, panel.ui)
    assert info != stock and b"BPM" in bytes(panel.mu.mem_read(panel.r32(panel.r32(info + 4)), 64))
    R.press(panel, MIDI, 1000)
    assert mode(panel) == 0 and not on(panel)
    assert panel.call(PICK, panel.ui) == stock


def test_hold_midi_in_a_menu_goes_home_to_the_info_screen(panel):
    R.press(panel, MIDI, 200)
    assert mode(panel) == 3
    R.press(panel, MIDI, 1000)
    assert mode(panel) == 0 and on(panel)
    R.press(panel, MIDI, 200)                # a short press still opens the MIDI menu
    assert mode(panel) == 3 and on(panel)
    R.press(panel, PRESET, 100)              # and PRESET comes home, to the info screen
    assert mode(panel) == 0 and on(panel)


def test_preset_hold_is_unchanged(panel):
    R.press(panel, PRESET, 900)
    assert mode(panel) == 2


def test_status_line_page_and_its_extras(panel):
    panel.put(0x100, 1)
    stock = panel.call(PICK, panel.ui)
    assert stock == 0xBE60
    plain_stock = panel.draw()
    R.press(panel, MIDI, 1000)
    info = panel.call(PICK, panel.ui)
    assert info not in (0xBE60, 0xBE38)
    fb = panel.draw()
    assert fb[7 * 128:] == plain_stock[7 * 128:]   # line 7 drawn as on the stock page


def test_panel_mode_pages_are_left_alone(panel):
    R.press(panel, MIDI, 1000)
    panel.put(0x604, 1)                       # PANEL
    assert panel.call(PICK, panel.ui) == 0xBDE8


def test_info_screen_keeps_the_asterisk_columns_clear(panel):
    R.press(panel, MIDI, 1000)
    for v in (0xF0, 0xF1, 0xF2, 0xF3, 0xF4):
        panel.put(v, 888.8 if v != 0xF1 else 1, "f" if v != 0xF1 else "i")
    panel.name("W" * 24)
    fb = panel.draw()
    for page in range(4):                    # lines 0-3, pixel columns 0-4 and 123-127
        for x in list(range(5)) + list(range(123, 128)):
            assert fb[page * 128 + x] == 0, (page, x)


def test_display_buttons_match_stock(image):
    """The display's buttons (cursor, enter, save) do what they do on the
    stock image with the info screen off; with it on, nothing is selectable
    (the cursor moves nothing on screen) and SAVE still opens."""
    stock = R.Panel(R.STOCK.read_bytes())
    for btn in (0x1, 0x2, 0x4, 0x8, 0x10):
        a, b, c = R.Panel(R.STOCK.read_bytes()), R.Panel(image), R.Panel(image)
        for p in (a, b, c):
            p.put(0x603, 1)
        R.press(c, MIDI, 1000)
        before = c.draw()
        for p in (a, b, c):
            R.press(p, btn, 50)
        assert (mode(a), a.r32(a.ui + 0x7C)) == (mode(b), b.r32(b.ui + 0x7C)), hex(btn)
        assert mode(c) == mode(a), hex(btn)
        if mode(c) == 0:
            assert c.draw() == before, hex(btn)
    del stock


def test_bank_and_preset_in_the_normal_font(panel):
    R.press(panel, MIDI, 1000)
    a = panel.draw()
    assert a[6 * 128:7 * 128] != bytes(128)
    assert a[5 * 128:6 * 128] == bytes(128)       # no tall digits reaching into line 5


def test_name_is_cut_at_14_characters(panel):
    R.press(panel, MIDI, 1000)
    a = panel.draw()
    panel.name("BIG LEAD BASS XXXXXXXXXX")
    b = panel.draw()
    assert a == b
    panel.name("BIG LEAD BASX AND MORE")
    assert panel.draw() != a
