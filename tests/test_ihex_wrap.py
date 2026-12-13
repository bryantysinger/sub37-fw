"""Panel images: no type 04 records, at most 64 KB (the panel's flash), and
the data stream (what the main processor forwards to the panel's boot
loader, line by line in order) is the image."""

import json
from pathlib import Path

import pytest

from sub37fw import images, panelpatch

ROOT = Path(__file__).resolve().parents[1]


def stream(lines):
    out = bytearray()
    for ln in lines:
        rec = bytes.fromhex(ln.strip()[1:])
        n, typ = rec[0], rec[3]
        assert (sum(rec) & 0xFF) == 0
        assert typ in (0, 1)                       # never 04: it would restart the download
        if typ == 0:
            out += rec[4:4 + n]
    return bytes(out)


@pytest.mark.parametrize("size", [0x1000, 0xFFE0, 0xFFF1, 0x10000])
def test_stream_is_the_image(size):
    img = bytes((i * 7 + 3) & 0xFF for i in range(size))
    lines = images.ihex_lines(img)
    assert stream(lines) == img
    assert lines[-1] == ":00000001FF\n"
    addrs = [int(ln[3:7], 16) for ln in lines[:-1]]
    assert addrs == [(k * images.PANEL_LINE) & 0xFFFF for k in range(len(addrs))]


def test_larger_than_the_panel_flash_is_refused():
    with pytest.raises(ValueError):
        images.ihex_lines(bytes(0x10001))


def test_everyday_panel_image_fits():
    from sub37fw import panelpatch as P
    img = (ROOT / "work" / "extract" / "panel_arm_1.2.0_00000000.bin")
    if not img.exists():
        pytest.skip("no extracted panel image")
    specs = [json.loads((ROOT / "patches" / n / "panel_edits.json").read_text())
             for n in ("pgm_sources", "arp_rhythm", "info", "lfo_fade")]
    out = P.apply_all(img.read_bytes(), specs)          # as sub37fw build places it
    assert len(out) <= images.PANEL_FLASH_MAX
