"""Fuzzy matching of TI library functions against the C28x main image.

Moog's build used older library versions (and its own compiler settings),
so few functions match instruction for instruction. Here every 5-instruction
window of a library function (tokens as in c28x_libmatch: linker-filled
fields masked) votes for an alignment in the image; the best alignment's
share of matching windows is the score, and the function's extent there
(same instruction count) is reported. Scores above ~0.5 are near-certain;
0.25-0.5 are likely but need a look.

usage: python analysis/c28x_libfuzzy.py work/c28x/main.dis LIB.dis... --json out.json
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import c28x_libmatch as M

K = 5


def lib_functions(path):
    ins, funcs = [], {}
    for line in open(path, errors="replace"):
        line = line.rstrip("\n")
        m = M.LABEL.match(line)
        if m and not m.group(2).startswith("$"):
            funcs[m.group(2)] = len(ins)
            continue
        m = M.LINE.match(line)
        if m:
            ins.append(M.token(m.group(3)))
    names = sorted(funcs, key=funcs.get)
    for n, name in enumerate(names):
        s = funcs[name]
        e = funcs[names[n + 1]] if n + 1 < len(names) else len(ins)
        yield name, ins[s:e]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("image_listing")
    ap.add_argument("libs", nargs="+")
    ap.add_argument("--min", type=int, default=16)
    ap.add_argument("--score", type=float, default=0.25)
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    img, _ = M.load(a.image_listing, False)
    toks = [t for _, t, _ in img]
    addr = [x for x, _, _ in img]
    index = collections.defaultdict(list)
    for i in range(len(toks) - K):
        index[tuple(toks[i:i + K])].append(i)
    out = []
    for lib in a.libs:
        for name, body in lib_functions(lib):
            if len(body) < a.min:
                continue
            votes = collections.Counter()
            grams = len(body) - K + 1
            for j in range(grams):
                for i in index.get(tuple(body[j:j + K]), ()):
                    votes[i - j] += 1
            if not votes:
                continue
            # allow small drift: sum votes within +-4 of each offset
            best, bv = None, 0
            for off in votes:
                v = sum(votes.get(off + d, 0) for d in range(-4, 5))
                if v > bv:
                    best, bv = off, v
            score = min(1.0, bv / grams)
            if score < a.score:
                continue
            s = max(0, best)
            e = min(len(addr) - 1, best + len(body))
            out.append({"lib": Path(lib).stem, "name": name, "ins": len(body), "score": round(score, 3),
                        "start": addr[s], "end": addr[e]})
    out.sort(key=lambda r: r["start"])
    for r in out:
        print(f"{r['start']:#08x}-{r['end']:#08x} {r['score']:.2f} {r['ins']:4d} {r['lib']}:{r['name']}")
    print(f"{len(out)} matches")
    if a.json:
        json.dump(out, open(a.json, "w"), indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
