"""Find and load Moog's update files.

Accepts Moog's download zip (which holds the manual-update .syx files and,
inside the macOS updater app, .mfw archives) or a bare .mfw. The 1.2.0
updater also bundles 1.1.0 as an .mfw, so one download yields both versions.

Step files, by Moog's naming:
  step1          enter update mode (F0 04 0C 11 F7); not in the .mfw archives
  step2 / fw2    main (C28x) image
  step3 / fw3    panel announce (and, in 1.2.0, a preset-sized block)
  step4 / fw4    panel (ARM) image
"""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path
from typing import Dict

_MANUAL = re.compile(r"sub37_(\d+)_(\d+)_(\d+)_step(\d)\.syx$", re.I)
_MFW = re.compile(r"sub37-fw(\d)-(\d+\.\d+\.\d+)\.syx$", re.I)

Release = Dict[str, Dict[int, bytes]]  # version -> step number -> file bytes


def _scan_zip(zf: zipfile.ZipFile, out: Release) -> None:
    for name in zf.namelist():
        if "__MACOSX" in name or name.endswith("/"):
            continue
        base = name.rsplit("/", 1)[-1]
        m = _MANUAL.search(base)
        if m:
            ver = ".".join(m.group(1, 2, 3))
            out.setdefault(ver, {}).setdefault(int(m.group(4)), zf.read(name))
            continue
        m = _MFW.search(base)
        if m:
            out.setdefault(m.group(2), {}).setdefault(int(m.group(1)), zf.read(name))
            continue
        if base.lower().endswith(".mfw"):
            _scan_zip(zipfile.ZipFile(io.BytesIO(zf.read(name))), out)


def load(path: str | Path) -> Release:
    out: Release = {}
    with zipfile.ZipFile(path) as zf:
        _scan_zip(zf, out)
    if not out:
        raise ValueError(f"no Sub 37 update files found in {path}")
    return out
