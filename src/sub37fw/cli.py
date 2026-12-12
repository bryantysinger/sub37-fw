"""Command-line interface.

  sub37fw info    FIRMWARE.zip
  sub37fw extract FIRMWARE.zip -o OUTDIR
  sub37fw build   FIRMWARE.zip --version 1.2.0 [--main MAIN.bin | --patch SPEC.json [--patch SPEC.json ...]] [--panel PANEL.bin | --panel-patch EDITS.json] -o OUTDIR
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import images, panelpatch, patch, release, sysex, update


def _flash_messages(data: bytes):
    return [update.FlashMessage.from_message(m) for m in sysex.parse_file(data) if m.command == 0]


def _extras(data: bytes):
    return [m for m in sysex.parse_file(data) if m.command != 0]


def cmd_info(a) -> int:
    rel = release.load(a.firmware)
    for ver, steps in sorted(rel.items()):
        print(f"version {ver}")
        for st, data in sorted(steps.items()):
            for m in _extras(data):
                print(f"  step {st}: command {m.command:#04x}, {len(m.to_bytes())} bytes")
            for fm in _flash_messages(data):
                h = fm.header
                n, ok = fm.checksum_report()
                label = "entry" if h.type == update.HDR_MAIN else "length"
                print(f"  step {st}: header {h.type:#04x} count={h.count} rev={h.rev} "
                      f"{label}={h.value:#x} records={n} checksums_ok={ok}")
    return 0


def cmd_extract(a) -> int:
    rel = release.load(a.firmware)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for ver, steps in sorted(rel.items()):
        info = {"version": ver}
        if 2 in steps:
            fm = _flash_messages(steps[2])[0]
            img = images.main_image_from_message(fm)
            (out / f"main_c28x_{ver}_{img.base:06x}.bin").write_bytes(img.to_bytes())
            info["main"] = {"base_word_address": hex(img.base), "words": len(img.words),
                            "entry_point": hex(fm.header.value),
                            "header_rev": fm.header.rev, "header_count": fm.header.count}
        if 4 in steps:
            fm = _flash_messages(steps[4])[0]
            img = images.panel_image_from_message(fm)
            (out / f"panel_arm_{ver}_00000000.bin").write_bytes(img)
            (out / f"panel_arm_{ver}.hex").write_text(images.panel_hex_from_message(fm))
            info["panel"] = {"base_address": "0x0", "bytes": len(img), "header_rev": fm.header.rev}
        if 3 in steps:
            ann = _flash_messages(steps[3])
            if ann:
                info.setdefault("panel", {})["announce_checksum"] = hex(ann[0].header.checksum or 0)
            for m in _extras(steps[3]):
                p = out / f"step3_cmd{m.command:02x}_{ver}.syx"
                p.write_bytes(m.to_bytes())
        (out / f"info_{ver}.json").write_text(json.dumps(info, indent=2) + "\n")
        print(f"extracted {ver} to {out}")
    return 0


def cmd_build(a) -> int:
    rel = release.load(a.firmware)
    if a.version not in rel:
        print(f"version {a.version} not found in {a.firmware}", file=sys.stderr)
        return 2
    stock = rel[a.version]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    tag = a.version.replace(".", "")
    parts = []

    main_fm = _flash_messages(stock[2])[0]
    if a.main and a.patch:
        print("use --main or --patch, not both", file=sys.stderr)
        return 2
    img = None
    if a.main:
        img = images.MainImage.from_bytes(Path(a.main).read_bytes(), images.MAIN_BASE)
        parts.append("main")
    elif a.patch:
        specs = []
        for path in a.patch:
            if not Path(path).is_file():
                print(f"patch spec not found: {path}", file=sys.stderr)
                return 2
            spec = patch.load(path)
            if spec.get("base_version") != a.version:
                print(f"{path} is built for {spec.get('base_version')}, not {a.version}", file=sys.stderr)
                return 2
            specs.append(spec)
        try:
            img = patch.apply_all(images.main_image_from_message(main_fm), specs, a.version)
        except patch.PatchError as e:
            print(f"cannot apply patches: {e}", file=sys.stderr)
            return 2
        parts += [s.get("short", s["name"]) for s in specs]
    if img is not None:
        entry = int(a.entry, 0) if a.entry else main_fm.header.value
        main_fm = images.main_message_from_image(img, main_fm.header.rev, entry, main_fm.header.count)

    step3, step4 = stock.get(3), stock[4]
    if a.panel and a.panel_patch:
        print("use --panel or --panel-patch, not both", file=sys.stderr)
        return 2
    if a.panel or a.panel_patch:
        stock_fm = _flash_messages(stock[4])[0]
        panel_stock = images.panel_image_from_message(stock_fm)
        if a.panel:
            new_panel, panel_desc = Path(a.panel).read_bytes(), a.panel
        else:
            specs, names = [], []
            for path in a.panel_patch:
                spec = panelpatch.load(path)
                if spec.get("base_version") != a.version:
                    print(f"{path} is built for {spec.get('base_version')}, not {a.version}", file=sys.stderr)
                    return 2
                specs.append(spec)
                names.append(spec["name"])
            try:
                new_panel = panelpatch.apply_all(panel_stock, specs, fill_free=a.panel_fill_free)
            except panelpatch.PanelPatchError as e:
                print(f"cannot apply panel edits: {e}", file=sys.stderr)
                return 2
            panel_desc = "edits from " + ", ".join(names) + (", free space filled with UDF" if a.panel_fill_free else "")
        if new_panel != panel_stock:
            # The synth ignores the step 3 announce checksum (tested 2026-12-06),
            # so a modified image is announced with the plain header sum and its
            # own line count and length.
            step3 = images.restamp_announce(step3, None, new_panel)
            step4 = images.panel_message_from_image(new_panel, stock_fm.header.rev).to_message().to_bytes()
            parts.append("pnl")
            print(f"panel image ({panel_desc}): {len(new_panel)} bytes (stock {len(panel_stock)})")

    if a.announce_checksum:
        value = None if a.announce_checksum == "sum" else int(a.announce_checksum, 0)
        step3 = images.restamp_announce(step3, value)
        print("step 3 announce checksum replaced "
              f"({'plain header sum' if value is None else hex(value)})")

    files = {1: update.ENTER_UPDATE.to_bytes(), 2: main_fm.to_message().to_bytes(), 3: step3, 4: step4}
    for st, data in files.items():
        if data is None:
            continue
        p = out / f"{a.name or '-'.join(['s37', tag] + parts)}-{st}.syx"
        p.write_bytes(data)
        same = stock.get(st) == data
        print(f"wrote {p} ({len(data)} bytes){' identical to stock' if same else ''}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="sub37fw", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("info", help="summarise the update files in a Moog download")
    p.add_argument("firmware")
    p.set_defaults(func=cmd_info)
    p = sub.add_parser("extract", help="write flat images for both processors")
    p.add_argument("firmware")
    p.add_argument("-o", "--out", required=True)
    p.set_defaults(func=cmd_extract)
    p = sub.add_parser("build", help="rebuild update .syx files, optionally with a modified main image")
    p.add_argument("firmware")
    p.add_argument("--version", required=True)
    p.add_argument("--main", help="flat C28x image (little-endian words from 0x3D8000)")
    p.add_argument("--patch", action="append", help="patch spec (JSON) to apply to the stock main image; repeat to combine patches")
    p.add_argument("--announce-checksum", metavar="sum|VALUE",
                   help="replace the step 3 announce checksum ('sum' = plain header sum); the synth ignores it")
    p.add_argument("--entry", help="C28x entry point (_c_int00) for --main; defaults to the stock value")
    p.add_argument("--panel", help="flat ARM (panel) image; steps 3 and 4 are rebuilt if it differs from stock")
    p.add_argument("--panel-patch", action="append",
                   help="panel edits (JSON, e.g. patches/pgm_sources/panel_edits.json) applied to the stock panel image")
    p.add_argument("--panel-fill-free", action="store_true",
                   help="test build: fill the panel's unused free space with UDF (faults if executed)")
    p.add_argument("--name", help="file name stem (default s37-<version>-<patches>); files are <stem>-<step>.syx")
    p.add_argument("-o", "--out", required=True)
    p.set_defaults(func=cmd_build)
    a = ap.parse_args(argv)
    try:
        return a.func(a)
    except FileNotFoundError as e:
        print(f"file not found: {e.filename}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
