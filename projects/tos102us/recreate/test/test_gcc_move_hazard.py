"""A GCC m68k CODE-GENERATION HAZARD, held absent from every target product (review RPB2's NB2, 2026-12-16).

`move.b (a0)+,0(a0,d0.l)`: the 68000 evaluates a MOVE's source, its post-increment included, BEFORE it computes the
destination's address — so the destination uses the incremented A0 (the PRM's operand order; Musashi's
`m68k_op_move_8_ix_pi` likewise). GCC's RTL means the ORIGINAL A0 there (GCC Internals, "Embedded Side-Effects on
Addresses"), yet `m68k-elf-gcc` 16.1.0 emits that instruction from a plain pointer copy (`REPRO`): the copy lands one
byte high. Found at PB2, where Prtblk's block copy went 229 rows red under Musashi and was reverted; no product holds
the pattern now.

The rows only see it where a row runs it. This scan sees it in every instruction linked: any MOVE whose `(An)+` /
`-(An)` source register reappears in its memory destination's address, base or index. Not a destination with a side
effect of its own on that register — `move.l (a1)+,(a1)+`, the ROM's idiom (`gemgraf.S`'s gsx_bxpts, transcribed):
hand-written for the hardware's order, and an insn GCC never emits (its RTL allows one side effect a register an insn).
"""
import re
import subprocess
from pathlib import Path

import transcription

RECREATE = Path(__file__).resolve().parents[1]
# Every target product the build links (`make test` builds them all first): a missing one is named, never skipped.
PRODUCTS = ("boothead/head.elf", "bench/bench.elf", "bench_shipped/bench.elf", "bootfloppy/floppy.elf", "bx/bx.elf",
            "bx/twin.elf", "bootlate/late.elf", "bootdisplay/display.elf", "bootlaunch/launch.elf", "bootlaunch/twin.elf")

# objdump's MIT syntax: `moveb %a0@+,%a0@(0,%d0:l)`; A6 / A7 spelt `%fp` / `%sp`.
_MOVE = re.compile(r"\tmove[bwl]?\s+(%(?:a[0-7]|fp|sp))@[+-],(\S*@\S*)$")
_REGISTER_IN = r"%{}(?![0-9])"
_AUTO = re.compile(r"%(?:a[0-7]|fp|sp)@[+-]$")      # a destination `(An)+` / `-(An)`: its own side effect

# The reviewer's reduction (S/RPB2/gcc/t.c): `a` miscompiles, `b` (a copy between two pointers) does not.
REPRO = """#include <stdint.h>
void a(const uint8_t *block) { volatile int8_t *copy = (volatile int8_t *)0x2a50; int16_t left = 30;
    do { *copy++ = (int8_t)*block++; } while (--left); }
void b(const uint8_t *block, int8_t *copy, int n) { do { *copy++ = *block++; } while (--n); }
"""


def hazards(listing):
    """Each line of an objdump `listing` that is a MOVE reusing its post-increment / pre-decrement source register in
    its memory destination."""
    found = []
    for line in listing.splitlines():
        move = _MOVE.search(line)
        if move and re.search(_REGISTER_IN.format(move.group(1)[1:]), move.group(2)) and not _AUTO.match(move.group(2)):
            found.append(line.strip())
    return found


def _disassembly(path):
    return subprocess.run(["m68k-elf-objdump", "-d", str(path)], check=True, capture_output=True, text=True).stdout


def test_the_scan_names_the_gcc_reduction_and_not_a_two_pointer_copy(tmp_path):
    source, built = tmp_path / "repro.c", tmp_path / "repro.o"
    source.write_text(REPRO)
    subprocess.run(["m68k-elf-gcc", *transcription.make_variable(RECREATE, "BENCH_CFLAGS"), "-c", str(source), "-o",
                    str(built)], cwd=RECREATE, check=True, capture_output=True)
    found = hazards(_disassembly(built))
    assert len(found) == 1 and "%a0@+,%a0@(0,%d0:l)" in found[0], found


def test_the_scan_reads_every_spelling_of_the_reuse_and_passes_distinct_registers():
    assert hazards("\tmoveb %a3@+,%a3@(0,%d4:l)\n\tmovel %a1@-,%a2@(4,%a1:w)\n\tmovew %sp@+,%sp@(2)") == [
        "moveb %a3@+,%a3@(0,%d4:l)", "movel %a1@-,%a2@(4,%a1:w)", "movew %sp@+,%sp@(2)"]
    assert hazards("\tmoveb %a1@+,%a0@+\n\tmovel %a1@+,%a1\n\tmovel %a1@+,%a2@(0,%a0:l)\n\tmovew %a1@+,%a2@(10)\n"
                   "\tmovel %a1@+,%a1@+") == []


def test_no_target_product_holds_the_hazard():
    missing = [product for product in PRODUCTS if not (RECREATE / "build" / product).is_file()]
    assert not missing, f"not built (`make test` builds every product first): {missing}"
    found = {product: hazards(_disassembly(RECREATE / "build" / product)) for product in PRODUCTS}
    assert not any(found.values()), {product: lines for product, lines in found.items() if lines}
