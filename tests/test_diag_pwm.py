"""Host test of the PWM-output diagnostic's blink code."""

import ctypes
import shutil
import subprocess
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "patches" / "diag_pwm" / "diag_pwm.c"
SHIFT = 0x35A5
HARNESS = r"""
#include <stdint.h>
#define U16 uint16_t
#define U32 uint32_t
float table[17];
unsigned char state_mem[32] __attribute__((aligned(8)));
#define TABLE_ADDR ((uintptr_t)table)
#define STATE_ADDR ((uintptr_t)state_mem)
unsigned int setter_calls;
void fn_3daf8f(unsigned int i, unsigned int v, void *o) { (void)i; (void)v; (void)o; setter_calls++; }
void fn_3d9873(void *o) { (void)o; }
"""


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if not cc:
        pytest.skip("no C compiler")
    d = tmp_path_factory.mktemp("diag")
    (d / "h.h").write_text(HARNESS)
    so = d / "diag.so"
    subprocess.run([cc, "-shared", "-fPIC", "-O1", "-include", str(d / "h.h"), str(SRC), "-o", str(so)], check=True)
    return ctypes.CDLL(str(so))


def pulses(lib, zone_value, entry, ticks=40000):
    obj = (ctypes.c_uint16 * (SHIFT + 1))()
    ctypes.memset(ctypes.addressof((ctypes.c_ubyte * 32).in_dll(lib, "state_mem")), 0, 32)
    obj[SHIFT] = 1
    lib.diag_knob(17, zone_value, obj)
    table = (ctypes.c_float * 17).in_dll(lib, "table")
    seq = []
    for _ in range(ticks):
        lib.diag_tick(obj)
        seq.append(table[entry] > 0)
    rises = sum(1 for a, b in zip(seq, seq[1:]) if b and not a) + (1 if seq[0] else 0)
    return rises


@pytest.mark.parametrize("entry", [0, 4, 14])
def test_entry_blinks_entry_plus_one_times_per_group(lib, entry):
    zone = entry + 1
    value = (zone * 16384 + 8192) // 17
    group = (entry + 1) * 4000 + 16000 - 10          # one full group
    assert pulses(lib, value, entry, ticks=group) == entry + 1


def test_shift_off_is_stock(lib):
    obj = (ctypes.c_uint16 * (SHIFT + 1))()
    ctypes.c_uint.in_dll(lib, "setter_calls").value = 0
    lib.diag_knob(17, 5000, obj)
    assert ctypes.c_uint.in_dll(lib, "setter_calls").value == 1
