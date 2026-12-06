"""Applying patch specs to Moog's 1.2.0 main image (skipped without the zip)."""

import copy
import os
from pathlib import Path

import pytest

from sub37fw import images, patch, release, sysex, update

ROOT = Path(__file__).resolve().parent.parent
CANDIDATES = [os.environ.get("SUB37_FIRMWARE", "")] + sorted(str(p) for p in (ROOT / "firmware").glob("*.zip"))
FIRMWARE = next((p for p in CANDIDATES if p and Path(p).is_file()), None)
SPECS = [ROOT / "patches" / n / f"{n}.json" for n in ("wave_latch", "knob_latch")]
SPEC = SPECS[0]

pytestmark = pytest.mark.skipif(FIRMWARE is None, reason="Moog firmware zip not found")


def main_message(rel, ver):
    data = rel[ver][2]
    return [update.FlashMessage.from_message(m) for m in sysex.parse_file(data) if m.command == 0][0]


@pytest.fixture(scope="module")
def rel():
    return release.load(FIRMWARE)


@pytest.mark.parametrize("spec_path", SPECS, ids=lambda p: p.stem)
def test_spec_applies_only_where_intended(rel, spec_path):
    fm = main_message(rel, "1.2.0")
    stock = images.main_image_from_message(fm)
    spec = patch.load(spec_path)
    new = patch.apply(stock, spec)
    changed = {stock.base + i for i, (a, b) in enumerate(zip(stock.words, new.words)) if a != b}
    expected = set()
    for b in spec["blocks"]:
        expected |= set(range(b["addr"], b["addr"] + len(b["words"])))
    for h in spec["hooks"]:
        expected |= {h["addr"], h["addr"] + 1}
    assert changed <= expected
    assert len(new.words) == len(stock.words)
    msg = images.main_message_from_image(new, fm.header.rev, fm.header.value, fm.header.count)
    n, ok = msg.checksum_report()
    assert n == ok == len(fm.records)


def test_patch_refuses_other_release(rel):
    old = images.main_image_from_message(main_message(rel, "1.1.0"))
    with pytest.raises(patch.PatchError):
        patch.apply(old, patch.load(SPEC))


def test_patch_refuses_checksum_area(rel):
    stock = images.main_image_from_message(main_message(rel, "1.2.0"))
    spec = copy.deepcopy(patch.load(SPEC))
    spec["blocks"][0]["addr"] = patch.WRITABLE_END - 4
    with pytest.raises(patch.PatchError):
        patch.apply(stock, spec)


HEXSCAN = ROOT / "patches" / "hexscan" / "hexscan.json"


def test_combined_build_and_reclaimed_space(rel):
    stock = images.main_image_from_message(main_message(rel, "1.2.0"))
    knob, hexs = patch.load(SPECS[1]), patch.load(HEXSCAN)
    img = patch.apply_all(stock, [knob, hexs], "1.2.0")
    for h in hexs["hooks"]:
        assert img.words[h["addr"] - img.base: h["addr"] - img.base + 2] == h["new"]


def test_reclaimed_block_needs_its_provider(rel):
    stock = images.main_image_from_message(main_message(rel, "1.2.0"))
    hexs = copy.deepcopy(patch.load(HEXSCAN))
    hexs["provides"] = []
    with pytest.raises(patch.PatchError, match="providing"):
        patch.apply_all(stock, [hexs], "1.2.0")


def test_reclaimed_block_must_be_inside_the_map(rel):
    stock = images.main_image_from_message(main_message(rel, "1.2.0"))
    hexs = copy.deepcopy(patch.load(HEXSCAN))
    hexs["blocks"][0]["addr"] = 0x3EC588          # an interrupt handler, not free
    with pytest.raises(patch.PatchError, match="free-space map"):
        patch.apply_all(stock, [hexs], "1.2.0")


def test_overlapping_patches_are_refused(rel):
    stock = images.main_image_from_message(main_message(rel, "1.2.0"))
    knob = patch.load(SPECS[1])
    clash = copy.deepcopy(knob)
    clash["name"] = "clash"
    with pytest.raises(patch.PatchError, match="overlaps"):
        patch.apply_all(stock, [knob, clash], "1.2.0")
