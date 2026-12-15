"""Match functions from TI library objects (.lib / .obj, disassembled with
dis2000) against the C28x main image's listing.

Each instruction becomes a token: its mnemonic and operands, with what the
linker fills in masked (call and branch targets, 22-bit immediates,
DP pages and direct-page offsets are kept only by shape). A library
function matches where its whole token sequence appears in the image's
listing. Functions shorter than --min instructions are skipped (too
generic).

usage: python analysis/c28x_libmatch.py work/c28x/main.dis lib1.dis [lib2.dis ...] [--json out]
"""

from __future__ import annotations

import argparse
import json
import re
import sys

LINE = re.compile(r"^([0-9a-f]{8})\s+([0-9a-f]{4})\s+(\S.*)$")
LABEL = re.compile(r"^([0-9a-f]{8})\s+(_?[A-Za-z_$][\w$]*):\s*$")


def token(text: str) -> str:
    t = text.split(";")[0].strip()
    t = re.sub(r"\s+", " ", t)
    op = t.split(" ")[0]
    if op in ("LCR", "LC", "LB", "FFC") and "*XAR7" not in t:
        return op + " <t>"
    t = re.sub(r"\bfn_[0-9a-f]{6}\b", "<a>", t)
    t = re.sub(r"#0x[0-9a-f]{5,6}\b", "#<a>", t)
    t = re.sub(r"MOVW DP, #0x[0-9a-f]+", "MOVW DP, #<dp>", t)
    return t


def load(path, labelled):
    ins, funcs, cur = [], {}, None
    for line in open(path):
        line = line.rstrip("\n")
        m = LABEL.match(line)
        if m and labelled:
            cur = m.group(2)
            funcs[cur] = len(ins)
            continue
        m = LINE.match(line)
        if m:
            ins.append((int(m.group(1), 16), token(m.group(3)), cur))
    return ins, funcs


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("image_listing")
    ap.add_argument("libs", nargs="+")
    ap.add_argument("--min", type=int, default=12)
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    img, _ = load(a.image_listing, False)
    toks = [t for _, t, _ in img]
    index = {}
    K = 6
    for i in range(len(toks) - K):
        index.setdefault(tuple(toks[i:i + K]), []).append(i)
    found = []
    for lib in a.libs:
        ins, funcs = load(lib, True)
        names = sorted(funcs, key=funcs.get)
        for n, name in enumerate(names):
            s = funcs[name]
            e = funcs[names[n + 1]] if n + 1 < len(names) else len(ins)
            body = [t for _, t, f in ins[s:e]]
            if len(body) < a.min:
                continue
            hits = []
            for i in index.get(tuple(body[:K]), []):
                if toks[i:i + len(body)] == body:
                    hits.append(img[i][0])
            if hits:
                found.append({"lib": lib, "name": name, "instructions": len(body),
                              "at": [f"{h:#x}" for h in hits]})
    for f in found:
        print(f"{f['name']:40s} {f['instructions']:4d} ins  at {', '.join(f['at'])}")
    print(f"{len(found)} functions matched")
    if a.json:
        json.dump(found, open(a.json, "w"), indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
