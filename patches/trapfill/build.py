"""Write trapfill.json: a test patch that overwrites the reclaim candidates
in docs/data/orphans_main_1.2.0.json with ITRAP0 (0x0000) words.

If the walk that called these runs unreached is wrong and one of them runs,
the C28x takes an illegal-instruction trap and the synth hangs or resets
instead of quietly running stale code. Test builds only: never send a
firmware update from such a build.

Each run is written as a hook, so the build checks that the stock image
holds the expected words before overwriting them.

Usage:  python patches/trapfill/build.py firmware/<Moog 1.2.0 zip>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sub37fw import cli, images, release  # noqa: E402

VERSION = "1.2.0"


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    stock = release.load(argv[0])[VERSION]
    img = images.main_image_from_message(cli._flash_messages(stock[2])[0])
    runs = json.loads((ROOT / "docs" / "data" / f"orphans_main_{VERSION}.json").read_text())["runs"]
    hooks, total = [], 0
    for r in runs:
        if not r["reclaim"]:
            continue
        lo, hi = int(r["start"], 16), int(r["end_exclusive"], 16)
        old = img.words[lo - img.base:hi - img.base]
        hooks.append({"label": f"{r['group']}: {r['identity']}", "addr": f"{lo:#x}",
                      "old": " ".join(f"{w:04x}" for w in old),
                      "new": " ".join("0000" for _ in old)})
        total += hi - lo
    spec = {"name": "trapfill", "short": "trap",
            "description": f"TEST ONLY: {total} words of unreached code (USB host stack, unused USB driverlib "
                          "calls, run-time library) overwritten with ITRAP0; a hang or reset means one runs",
            "base_version": VERSION, "blocks": [], "hooks": hooks}
    (HERE / "trapfill.json").write_text(json.dumps(spec, indent=1) + "\n")
    print(f"trapfill.json: {len(hooks)} runs, {total} words")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
