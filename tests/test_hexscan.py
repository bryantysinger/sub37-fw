"""Host tests of patches/hexscan/hexscan.c, the sscanf replacement used when
the main processor reads the panel image's Intel HEX lines."""

import ctypes
import glob
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "patches" / "hexscan" / "hexscan.c"
ROOT = Path(__file__).resolve().parent.parent


# hexscan is variadic. Calling a variadic function through ctypes is not
# portable (on Apple Silicon variadic arguments go on the stack, fixed ones in
# registers), so the C compiler makes the call from fixed-argument wrappers.
WRAPPERS = r"""
int hexscan(const char *buf, const char *fmt, ...);
int scan1(const char *b, const char *f, unsigned int *x)
{ return hexscan(b, f, x); }
int scan3(const char *b, const char *f, unsigned int *x, unsigned int *y, unsigned int *z)
{ return hexscan(b, f, x, y, z); }
"""


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if not cc:
        pytest.skip("no C compiler")
    d = tmp_path_factory.mktemp("hexscan")
    (d / "wrappers.c").write_text(WRAPPERS)
    so = d / "hexscan.so"
    subprocess.run([cc, "-shared", "-fPIC", "-O1", str(SRC), str(d / "wrappers.c"), "-o", str(so)],
                   check=True)
    l = ctypes.CDLL(str(so))
    P = ctypes.POINTER(ctypes.c_uint)
    l.scan1.argtypes = [ctypes.c_char_p, ctypes.c_char_p, P]
    l.scan3.argtypes = [ctypes.c_char_p, ctypes.c_char_p, P, P, P]
    l.scan1.restype = l.scan3.restype = ctypes.c_int
    return l


def scan(lib, text, fmt, nout):
    outs = [ctypes.c_uint(0xDEAD) for _ in range(nout)]
    fn = {1: lib.scan1, 3: lib.scan3}[nout]
    n = fn(text.encode(), fmt.encode(), *[ctypes.byref(o) for o in outs])
    return n, [o.value for o in outs]


def test_header_and_bytes(lib):
    assert scan(lib, "20F1E0000C8F1", "%2X%4X%2X", 3) == (3, [0x20, 0xF1E0, 0x00, ])
    assert scan(lib, "ff", "%2X", 1) == (1, [0xFF])
    assert scan(lib, "aB", "%2X", 1) == (1, [0xAB])
    assert scan(lib, "123", "%2X", 1) == (1, [0x12])       # width limit


def test_whitespace_and_failures(lib):
    assert scan(lib, "  7F", "%2X", 1) == (1, [0x7F])
    assert scan(lib, "", "%2X", 1)[0] == -1                 # EOF before first field
    assert scan(lib, "zz", "%2X", 1) == (0, [0xDEAD])        # matching failure
    assert scan(lib, "20G1", "%2X%4X%2X", 3)[0] == 1         # stops at the bad field


def firmware():
    cands = [os.environ.get("SUB37_FIRMWARE", "")] + sorted(glob.glob(str(ROOT / "firmware" / "*.zip")))
    return next((p for p in cands if p and Path(p).is_file()), None)


@pytest.mark.skipif(firmware() is None, reason="Moog firmware zip not found")
@pytest.mark.parametrize("ver", ["1.1.0", "1.2.0"])
def test_every_line_of_the_real_panel_image(lib, ver):
    from sub37fw import images, release, sysex, update
    rel = release.load(firmware())
    fm = [update.FlashMessage.from_message(m) for m in sysex.parse_file(rel[ver][4])][-1]
    lines = images.panel_hex_from_message(fm).splitlines()
    assert len(lines) > 1000
    for ln in lines:
        body = ln[1:]                                        # after ':'
        n, (cnt, addr, typ) = scan(lib, body, "%2X%4X%2X", 3)
        assert n == 3
        assert (cnt, addr, typ) == (int(body[0:2], 16), int(body[2:6], 16), int(body[6:8], 16))
        for i in range(cnt + 1):                             # data bytes, then the line checksum
            s = body[8 + 2 * i: 10 + 2 * i]
            assert scan(lib, s, "%2X", 1) == (1, [int(s, 16)])
