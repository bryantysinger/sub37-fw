"""Panel images past 64 KB: HEX line addresses wrap, no type 04 records, and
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


@pytest.mark.parametrize("size", [0x1000, 0xFFE0, 0x10000, 0x10010, 0x12000, 0x1FFF1])
def test_stream_is_the_image(size):
    img = bytes((i * 7 + 3) & 0xFF for i in range(size))
    lines = images.ihex_lines(img)
    assert stream(lines) == img
    assert lines[-1] == ":00000001FF\n"
    addrs = [int(ln[3:7], 16) for ln in lines[:-1]]
    assert addrs == [(k * images.PANEL_LINE) & 0xFFFF for k in range(len(addrs))]


def test_too_big_for_any_part():
    with pytest.raises(ValueError):
        images.ihex_lines(bytes(images.PANEL_FLASH_MAX + 1))


def test_pad_test_spec_pads_with_erased_bytes():
    spec = json.loads((ROOT / "patches" / "pad_test" / "panel_edits.json").read_text())
    out = panelpatch.apply(b"\x01" * 100, spec)
    assert len(out) == 0x12000 and out[:100] == b"\x01" * 100 and set(out[100:]) == {0xFF}
