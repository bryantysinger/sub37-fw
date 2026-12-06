"""Round-trip tests against Moog's own update files.

The firmware is not part of this repository. Put Moog's download zip
(e.g. Subsequent_37_Firmware_v1.2.0.zip) in ./firmware, or point
SUB37_FIRMWARE at it. Tests are skipped when it is not available.
"""

import os
from pathlib import Path

import pytest

from sub37fw import images, release, sysex, update

ROOT = Path(__file__).resolve().parent.parent
CANDIDATES = [os.environ.get("SUB37_FIRMWARE", "")] + sorted(str(p) for p in (ROOT / "firmware").glob("*.zip"))
FIRMWARE = next((p for p in CANDIDATES if p and Path(p).is_file()), None)

pytestmark = pytest.mark.skipif(FIRMWARE is None, reason="Moog firmware zip not found")


@pytest.fixture(scope="module")
def rel():
    return release.load(FIRMWARE)


def steps(rel):
    return [(v, s, d) for v, st in sorted(rel.items()) for s, d in sorted(st.items())]


def test_both_versions_found(rel):
    assert {"1.1.0", "1.2.0"} <= set(rel)


def test_segment_roundtrip(rel):
    for ver, st, data in steps(rel):
        assert sysex.serialize(sysex.parse_file(data)) == data, (ver, st)


def test_flash_message_roundtrip_and_checksums(rel):
    for ver, st, data in steps(rel):
        for m in sysex.parse_file(data):
            if m.command != 0:
                continue
            fm = update.FlashMessage.from_message(m)
            assert fm.to_message().to_bytes() == m.to_bytes(), (ver, st)
            n, ok = fm.checksum_report()
            assert n == ok, (ver, st, n, ok)


def _flash(data):
    return update.FlashMessage.from_message(next(m for m in sysex.parse_file(data) if m.command == 0))


@pytest.mark.parametrize("ver", ["1.1.0", "1.2.0"])
def test_main_rebuild_from_flat_image(rel, ver):
    fm = _flash(rel[ver][2])
    img = images.main_image_from_message(fm)
    assert img.base == images.MAIN_BASE
    img2 = images.MainImage.from_bytes(img.to_bytes(), img.base)
    out = images.main_message_from_image(img2, fm.header.rev, fm.header.value, fm.header.count)
    assert out.to_message().to_bytes() == rel[ver][2]


@pytest.mark.parametrize("ver", ["1.1.0", "1.2.0"])
def test_panel_rebuild_from_flat_image(rel, ver):
    fm = _flash(rel[ver][4])
    img = images.panel_image_from_message(fm)
    assert fm.header.value == len(img)
    out = images.panel_message_from_image(img, fm.header.rev)
    assert out.to_message().to_bytes() == rel[ver][4]
    ann = _flash(rel[ver][3])
    rebuilt = images.panel_announce(img, fm.header.rev, ann.header.checksum)
    assert rebuilt.to_message().to_bytes() == ann.to_message().to_bytes()


def test_enter_update_message(rel):
    assert update.ENTER_UPDATE.to_bytes() == rel["1.2.0"][1] == bytes.fromhex("f0040c11f7")


@pytest.mark.parametrize("ver", ["1.1.0", "1.2.0"])
def test_main_entry_point_is_c_int00(rel, ver):
    fm = _flash(rel[ver][2])
    img = images.main_image_from_message(fm)
    off = fm.header.value - img.base
    # MOV SP,#0x400 ; SPM 0 ; SETC OBJMODE ; CLRC AMODE ; SETC M0M1MAP
    assert img.words[off:off + 6] == [0x28AD, 0x0400, 0xFF69, 0x561F, 0x5616, 0x561A]


def test_modified_main_image_rebuilds_consistently(rel):
    fm = _flash(rel["1.2.0"][2])
    img = images.main_image_from_message(fm)
    words = list(img.words)
    words[0x3EFB00 - img.base] = 0x7700  # NOP in the erased tail
    out = images.main_message_from_image(images.MainImage(img.base, words), fm.header.rev,
                                         fm.header.value, fm.header.count)
    data = out.to_message().to_bytes()
    assert data != rel["1.2.0"][2]
    back = _flash(data)
    assert back.checksum_report() == (len(back.records), len(back.records))
    assert images.main_image_from_message(back).words == words


def test_restamp_announce_changes_only_the_checksum():
    rel = release.load(FIRMWARE)
    st3 = rel["1.2.0"][3]
    from sub37fw import images
    stock_value = 0xFD6F
    assert images.restamp_announce(st3, stock_value) == st3
    new = images.restamp_announce(st3, None)
    assert len(new) == len(st3)
    assert sum(a != b for a, b in zip(new, st3)) == 2


def test_modified_panel_image_builds_and_decodes(tmp_path):
    from sub37fw import cli
    rel = release.load(FIRMWARE)
    fm = [update.FlashMessage.from_message(m) for m in sysex.parse_file(rel["1.2.0"][4])][-1]
    img = bytearray(images.panel_image_from_message(fm))
    i = img.find(b"ARPEGGIATOR")
    assert i > 0
    img[i:i + 11] = b"ARPEGGIATOX"
    p = tmp_path / "panel.bin"
    p.write_bytes(bytes(img))
    out = tmp_path / "out"
    assert cli.main(["build", FIRMWARE, "--version", "1.2.0", "--panel", str(p), "-o", str(out)]) == 0
    st4 = next(out.glob("*step4.syx")).read_bytes()
    fm4 = [update.FlashMessage.from_message(m) for m in sysex.parse_file(st4)][-1]
    assert images.panel_image_from_message(fm4) == bytes(img)
    n, ok = fm4.checksum_report()
    assert n == ok
    st3 = next(out.glob("*step3.syx")).read_bytes()
    ann = [update.FlashMessage.from_message(m) for m in sysex.parse_file(st3)
           if m.command == 0][-1].header
    assert ann.type == 0x31 and ann.value == len(img)
    assert ann.count == len(images.ihex_lines(bytes(img))) - 1
    assert ann.checksum is None                  # plain header sum
