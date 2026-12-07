"""Compile the sscanf replacement with TI's C2000 compiler and write hexscan.json.

Usage:  TI_CGT_C2000=/path/to/ti-cgt-c2000_x.y.z python build.py

Built with --abi=coffabi: the stock call sites pass sscanf's arguments the
COFF-ABI way (buffer in XAR4, format and output pointers on the stack), and a
variadic C function built for that ABI receives them the same way.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "hexscan"
BASE_VERSION = "1.2.0"
SSCANF = 0x3ED534                      # TI library sscanf in the 1.2.0 image
HOOKS = {                              # fn_3eb890, the panel-update HEX line reader
    "header (%2X%4X%2X)": 0x3EB8B1,
    "data byte (%2X) 1": 0x3EB8D4,
    "data byte (%2X) 2": 0x3EB8F1,
    "data byte (%2X) 3": 0x3EB90E,
}


def lcr(addr: int) -> list[int]:
    return [0x7640 | ((addr >> 16) & 0x3F), addr & 0xFFFF]


def hexwords(ws: list[int]) -> str:
    return " ".join(f"{w:04x}" for w in ws)


def run(cmd: list[str]) -> None:
    r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"{' '.join(cmd)}\n{r.stdout}{r.stderr}")


def main() -> int:
    cgt = os.environ.get("TI_CGT_C2000")
    if not cgt:
        sys.exit("set TI_CGT_C2000 to the TI C2000 code generation tools directory")
    cgt = Path(cgt)
    run([str(cgt / "bin/cl2000"), "-v28", "--float_support=fpu32", "-O2", "--abi=coffabi",
         f"-I{cgt / 'include'}", f"{NAME}.c", "-z", f"{NAME}.cmd", f"--entry_point=_{NAME}",
         "--rom_model", "--disable_auto_rts", "-o", f"{NAME}.out", f"--map_file={NAME}.map"])
    mp = (HERE / f"{NAME}.map").read_text()
    entry = int(re.search(rf"^\S*\s+([0-9a-f]{{8}})\s+_{NAME}\s*$", mp, re.M | re.I).group(1), 16)
    dis = subprocess.run([str(cgt / "bin/dis2000"), "--all", f"{NAME}.out"], cwd=HERE,
                         capture_output=True, text=True, check=True).stdout
    mem: dict[int, int] = {}
    for line in dis.splitlines():
        m = re.match(r"^([0-9a-f]{8})\s+([0-9a-f]{4})\b", line)
        if m:
            mem[int(m.group(1), 16)] = int(m.group(2), 16)
    lo, hi = min(mem), max(mem)
    if len(mem) != hi - lo + 1:
        sys.exit("patch sections are not contiguous")
    spec = {
        "name": NAME,
        "short": "hx",
        "description": "Replaces TI's sscanf in the panel-update HEX reader with a small hex reader, "
                       "freeing about 4,100 words (docs/data/free_space_sscanf_1.2.0.json)",
        "base_version": BASE_VERSION,
        "provides": ["sscanf"],
        "blocks": [{"addr": f"{lo:#x}", "words": hexwords([mem[a] for a in range(lo, hi + 1)]),
                    "expect": "reclaimed:sscanf"}],
        "hooks": [{"label": k, "addr": f"{a:#x}", "old": hexwords(lcr(SSCANF)), "new": hexwords(lcr(entry))}
                  for k, a in HOOKS.items()],
    }
    (HERE / f"{NAME}.json").write_text(json.dumps(spec, indent=2) + "\n")
    print(f"{NAME}.json: {hi - lo + 1} words at {lo:#x}-{hi:#x}, entry {entry:#x}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
