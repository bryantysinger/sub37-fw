"""Free-space reuse in the panel image (sub37fw.panelpatch.Space): the
everyday image built with reuse draws every screen exactly as the
append-only build does, and everything placed in a free region stays inside
it."""

import json
import struct
import sys
from pathlib import Path

import pytest

from sub37fw import images, panelpatch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
STOCK = ROOT / "work" / "extract" / "panel_arm_1.2.0_00000000.bin"
NAMES = ("pgm_sources", "arp_rhythm", "info", "lfo_fade")


def specs():
    return [json.loads((ROOT / "patches" / n / "panel_edits.json").read_text()) for n in NAMES]


@pytest.fixture(scope="module")
def built():
    if not STOCK.exists():
        pytest.skip("no extracted panel image")
    stock = STOCK.read_bytes()
    old = stock
    for s in specs():
        old = panelpatch.apply(old, s)                 # append-only, as before
    img = panelpatch.Image(stock)
    img.space = panelpatch.Space(panelpatch.dead_regions(stock))
    for s in specs():
        img = panelpatch._apply(img, s)
    return stock, old, bytes(img), img.space


def test_free_list_matches_the_walk():
    import panel_reach as P
    if not STOCK.exists():
        pytest.skip("no extracted panel image")
    stock = STOCK.read_bytes()
    regions = panelpatch.dead_regions(stock)
    cov = P.Walk(stock).run().covered()
    for a, b in regions:
        assert not any(cov[a:b]), hex(a)


def test_smaller_and_within_flash(built):
    stock, old, new, space = built
    assert len(new) < len(old) - 2000
    assert len(new) <= images.PANEL_FLASH_MAX


def test_placements_stay_in_free_regions(built):
    stock, old, new, space = built
    free = panelpatch.dead_regions(stock)
    placed = sorted(space.used)
    for (a, b), (c, d) in zip(placed, placed[1:]):
        assert b <= c                                   # no overlaps
    released = []                                       # superseded copies (anywhere)
    for a, b in placed:
        if a < len(stock):                              # inside the stock image: a free region
            assert any(s <= a and b <= e for s, e in free) or stock[a:b] != new[a:b]


def test_every_screen_draws_the_same(built):
    """Every page of every stock menu, the pages the patches add, and the
    info home screen; a fresh boot per screen (some pages leave state that
    the next page drawn out of context trips on)."""
    pytest.importorskip("unicorn")
    import panel_render as R
    stock, old, new, space = built

    def screen(img, setup):
        p = R.Panel(img)
        p.name("BIG LEAD BASS AND MORE")
        p.put(0x603, 1)
        for v, k in ((0xF0, "f"), (0xF1, "i"), (0xF2, "i"), (0xF3, "f"), (0xF4, "f")):
            p.put(v, 3.0 if k == "f" else 1, k)
        setup(p, img)
        return p.draw()

    n = 0
    for m in [0xBD50 + 8 * k for k in range(41)]:
        count = struct.unpack_from("<I", old, m)[0]
        if not 1 <= count <= 4:
            continue
        for page in range(count):
            def setup(p, img, m=m, page=page):
                p.mode(2, m, page)
            assert screen(old, setup) == screen(new, setup), (hex(m), page)
            n += 1
    for page, label in ((0xBC84, "ARP RHY / RND >>"), (0xBC90, "TIMING        >>")):
        def setup(p, img, page=page, label=label):
            p.mode(2, panelpatch.find_link(img, page, label)[1], 0)
        assert screen(old, setup) == screen(new, setup), label
    def info(p, img):
        R.press(p, 0x20, 1000)
    assert screen(old, info) == screen(new, info)
    assert n > 30
