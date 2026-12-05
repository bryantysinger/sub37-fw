"""Decode the C28x image's .cinit table into an initial RAM image.

The startup code at the entry point (TI's _c_int00, COFF-style
autoinitialisation) walks a table that starts at 0x3EE680 in 1.2.0:

    count      signed word; 0 ends the table. If negative, the destination
               address is 32 bits (two words) and the count is -count.
    address    destination word address: one word, or lo, hi when count < 0
    data       count words, copied to the destination

The table address is read from the startup code (MOV AL/AH pair before the
copy loop), so pass it explicitly for other releases.

usage: python analysis/c28x_cinit.py main_c28x_1.2.0_3d8000.bin 0x3EE680 OUTDIR
Writes ram_init.bin (little-endian words from address 0 up to the highest
initialised word, zero elsewhere) and cinit_records.tsv.
"""

import sys
from pathlib import Path

BASE = 0x3D8000


def decode(words, table):
    p = table - BASE
    recs = []
    while True:
        n = words[p] - 0x10000 if words[p] & 0x8000 else words[p]
        p += 1
        if n == 0:
            break
        if n < 0:
            n = -n
            addr = words[p] | (words[p + 1] << 16)
            p += 2
        else:
            addr = words[p]
            p += 1
        recs.append((addr, words[p:p + n]))
        p += n
    return recs, BASE + p


def main():
    img = Path(sys.argv[1]).read_bytes()
    words = [int.from_bytes(img[i:i + 2], "little") for i in range(0, len(img), 2)]
    table = int(sys.argv[2], 0)
    out = Path(sys.argv[3])
    out.mkdir(parents=True, exist_ok=True)
    recs, end = decode(words, table)
    top = max(a + len(d) for a, d in recs)
    ram = [0] * top
    for a, d in recs:
        ram[a:a + len(d)] = d
    (out / "ram_init.bin").write_bytes(b"".join(w.to_bytes(2, "little") for w in ram))
    with (out / "cinit_records.tsv").open("w") as f:
        f.write("address\twords\n")
        for a, d in recs:
            f.write(f"{a:06x}\t{len(d)}\n")
    print(f"{len(recs)} records, table ends at {end:#x}, highest address {top - 1:#x}")


if __name__ == "__main__":
    main()
