"""lfo_fade's panel half: the LFO FADE page as the second page of MOD 1/2
CONTROL, reached by scrolling past MOD n EDIT >>, drawing the cached values."""

import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
STOCK = ROOT / "work" / "extract" / "panel_arm_1.2.0_00000000.bin"


@pytest.fixture(scope="module")
def img():
    pytest.importorskip("unicorn")
    if not STOCK.exists():
        pytest.skip("no extracted panel image")
    import panel_render as R
    return R.patched_image()


def text(fb, line):
    """Columns of lit pixels on a text line, as a crude fingerprint."""
    return bytes(fb[line * 128:(line + 1) * 128])


@pytest.mark.parametrize("mode,menu,ids", [(5, 0xBDC0, (73, 59, 75)), (6, 0xBDD0, (74, 78, 123))])
def test_second_page_reached_and_drawn(img, mode, menu, ids):
    import panel_render as R
    pages, first = struct.unpack_from("<2I", img, menu)
    assert pages == 2
    stock = STOCK.read_bytes()
    assert img[first:first + 12] == stock[struct.unpack_from("<I", stock, menu + 4)[0]:][:12]
    p = R.Panel(img)
    on, delay, fade = ids
    p.put(on, 1)
    p.put(delay, 9)
    p.put(fade, 29)
    base = p.ui + 0x78 + 0x2C * mode
    p.mode(mode, menu, 0)
    for _ in range(6):                                  # five rows and the EDIT link, then on
        R.press(p, 0x02, 50)
    cur = p.r32(base + 4)
    assert (cur & 0xFF, cur >> 8 & 0xFF) == (1, 0)
    fb = p.draw()
    q = R.Panel(img)
    q.put(on, 0)
    q.put(delay, 9)
    q.put(fade, 29)
    q.mode(mode, menu, 1)
    fb_off = q.draw()
    assert text(fb, 2) != text(fb_off, 2)               # FADE IN: ON vs OFF
    assert text(fb, 3) == text(fb_off, 3)               # same DELAY
    assert any(text(fb, 0))                             # a title
    R.press(p, 0x01, 50)                                # up: back onto the first page's link
    cur = p.r32(base + 4)
    assert (cur & 0xFF, cur >> 8 & 0xFF) == (0, 5)
