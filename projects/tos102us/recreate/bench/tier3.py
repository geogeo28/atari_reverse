"""TIER 3 — what the recreate costs against what the ROM costs, function by function.

    make bench                  # from recreate/ — build the cores for the 68000 and print the table

Each row is ONE verified case, run twice on one instrument: the ORIGINAL's own machine code in place
at its `$fcxxxx` address, and the same C cross-compiled by `m68k-elf-gcc` with the shipped ROM
build's own flags (`atari/target.mk`), staged in free RAM inside the same post-boot snapshot.
`tools/recreate_kit/rom_bench.py` owns the mechanism and the SECOND DIFFERENTIAL that comes with it —
a row is printed only if the m68k build left the same image, the same return value, the same
callee-saved file and the same off-image traffic as the ROM did.

THE ROWS ARE NOT A LIST ANYBODY TYPED. They are `test_boot_snapshot.VERIFIED_CASES` — the project's
own register of every case a battery has verified, built from each battery's own case constructors —
run again with a cost attached. That is the whole design of this file: a second hand-written list of
entries, registers and pokes is exactly how a ratio comes to be a number about a case nobody proved,
and it drifts silently because both lists keep working. What this file adds is the one thing that
list cannot carry: HOW OUR C IS CALLED over the same case (`CALL` below), which is a fact about the C
signature and not about the ROM. Even the argument VALUES are decoded out of the frame the case
itself poked, so the two cannot disagree about what the call means.

`test/test_tier3.py` is the GATE over the same registry: every row at or under `TIER3_FUNCTION_BAR`
unless `PERF_ACCEPTED` carries it, and every pinned row still measuring what it was pinned at. That
file also refuses a verified case with NO row here. This file prints; that file decides.
"""
import argparse
import contextlib
import ctypes
import functools
import os
import re
import struct
import sys
from collections import namedtuple
from pathlib import Path

RECREATE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RECREATE.parents[2] / "tools"))     # reverse/tools — the shared recreate kit
sys.path.insert(0, str(RECREATE / "tools"))                # this project's own tools
sys.path.insert(0, str(RECREATE / "test"))                 # ...and the cases the differentials use

# FIRST, before any module that derives: it stamps the tree's files as this process finds them (`test/derived.py`,
# "the key names the tree this process is made of").
import derived                                             # noqa: E402,F401
import fork_pool                                           # noqa: E402
from recreate_kit import project                           # noqa: E402
project.load(RECREATE)

from recreate_kit import rom_bench                         # noqa: E402
from recreate_kit.asm_twin import CALLEE_SAVED             # noqa: E402  (the registers a C core owes its caller back)
from recreate_kit.rom_bench import (BENCH_DIR, BENCH_ELF, Measurement, vet_the_run_just_made,   # noqa: E402
                                    watched_original)
from harness import BASE_IMAGE, addrs, diff_spans, differing_addresses, emu, make_image   # noqa: E402  (binds the kit)
import abi                                                 # noqa: E402
import case                                                # noqa: E402
from case import tier3_dropped, tier3_unanswered           # noqa: E402  (every component's rows' drops, unanswered)
# THE REGISTER OF VERIFIED CASES, and with it every battery whose constructors built one. Importing a
# test module from a bench script is deliberate: that module is where this project keeps the list of
# what it has verified (it is the list the snapshot mask is checked against), and a Tier 3 row is a
# verified case with a cost attached. A copy here would be a second answer to "what is verified".
import test_boot_snapshot                                  # noqa: E402
import test_xbios_supexec as supexec                       # noqa: E402
# ...and the TRANSCRIPTION cases, which are the same idea for the one routine that is not C:
# `src/bios/trap.S`, the exception handler every BIOS and XBIOS call is entered through. They
# are kept in `test/trap.py` rather than in `VERIFIED_CASES` because they are proved through a
# different relation — see `RomBench.measure_transcription` and `measure` below.
import trap                                                # noqa: E402
# ...and the INTERRUPT HANDLERS' case shape, for the same reason: a handler's case is
# entered at a TRAMPOLINE in the staging band rather than at the routine, so getting from
# a row's entry back to the ROM address it is about is this module's map to give
# (`test/isr.py`).
import isr                                                 # noqa: E402
# ...and the four ISR batteries, for their TRANSCRIPTION cases — `src/bios/isr.S`, the handlers a
# shipped ROM installs in the four vectors. They live beside each handler's own registered cases
# (both are built from ONE spec, so the two rows are two relations over one verified run) rather
# than in a list here, which is `trap.CASES`' arrangement one file per handler.
import test_bios_hbl                                       # noqa: E402
import test_bios_ikbd                                      # noqa: E402
import test_bios_timerc                                    # noqa: E402
import test_bios_vbl                                       # noqa: E402
# ...and the GEMDOS wave's own shared module, for two things this file cannot get anywhere else: the
# trap #1 entry's TRANSCRIPTION rows and their label (`gemdos.TRANSCRIPTIONS`/`LABELS`, `trap.py`'s
# arrangement under GEMDOS names), and the SLICE trampoline a dispatcher row is entered at, because
# `$fc973e` is inside a frame nothing can enter directly (`gemdos.ROUTINE_OF_TRAMPOLINE`).
import gemdos                                              # noqa: E402
# ...and GEMDOS wave 2's process module, for the SECOND slice trampoline: `Pexec` past the
# termination record it arms is entered through a stub of its own, which costs two instructions
# where the dispatcher's costs three (`SLICE_ENTRY_COST` below).
import gemdos_process                                      # noqa: E402
# ...and the byte-exact `.S` machinery — the TRANSCRIBED table, every component's `.S` rows, the call graph (T→) reads.
import transcription                                       # noqa: E402
# ...and the VDI's door, whose `addrs.h` convention, primitive contracts and Alcyon signatures the VDI rows
# derive from — every battery that declares one is imported by `test_boot_snapshot` above.
import vdi                                                 # noqa: E402
# ...and the naming rule every ROM-routine row is labelled and symbolled by (VDI, Line-A, AES alike).
import routines                                            # noqa: E402
# ...and the shipped blob's glue generator, for the thunks mechanism (T→G) counts the cycles of.
import shipped_glue                                        # noqa: E402
# ...and the escape's transcription battery, for the ROM spans escape.S transcribes and the prefix of the thunks it
# reaches the console's C through — what mechanism (T←) splits an escape `.S` row by.
import test_vdi_escape_transcription as escape_transcription   # noqa: E402
# ...and the AES's door, for the spans mechanism (V) holds the ROM's side of a row through the OS to: its text and the
# Line-F handler's RAM copy.
import aes                                                 # noqa: E402
# ...and the event door, whose watch over a run (`DoorStops`) is what (V) AT THE DOOR watches BOTH sides' runs with.
import aes_event                                           # noqa: E402
import aes_switching                                       # noqa: E402
# ...and the screen manager made ours on a row's machine (FLIP 4): the two spans a row whose run enters it names.
import aes_takeover                                        # noqa: E402
import aes_desk_w3a                                        # noqa: E402  (band 6 W3a: the cycle's declared back-edge)
# ...and ctlmgr's own rows: the screen manager woken, both shores from a booted machine's idle to its next.
import aes_ctlmgr                                          # noqa: E402
import aes_boot                                            # noqa: E402
import aes_gemctrl                                         # noqa: E402
import aes_desk                                            # noqa: E402
# ...and THE BUILD'S OWN START-UP (band 5 wave 4, slice B): gem_main, the `#E` reader, sh_main and sh_cmd are priced as
# STRETCHES of the our-boot machine's runs beside the ROM's own (`aes_ourboot.STRETCHES`, registered by its battery).
import aes_ourboot                                         # noqa: E402
# ...and THE BOOT'S HEAD (boot B1, ruling D9): its slices priced as stretches, each on its own cycles (`boot_head`).
import boot_head                                           # noqa: E402
# ...and THE BOOT'S SYSTEM VARIABLES AND VECTORS IN C (boot B2): the slice priced the same way (`boot_sysvars`).
import boot_sysvars                                        # noqa: E402
# ...and THE BIOS's HARDWARE INIT AND THE STRETCH AROUND ITS CALL (boot B3): priced the same way (`boot_hwinit`).
import boot_hwinit                                         # noqa: E402
# ...and THE BOOT'S LAST SLICE — the AUTO runner and the launch of the shell (boot B4): priced the same way (`boot_launch`).
import boot_launch                                         # noqa: E402
# ...and THE BOOT'S DISPLAY SLICE IN C (boot B5): each colour arm priced the same way (`boot_display`).
import boot_display                                        # noqa: E402
# ...and THE BOOT'S LATE SLICE IN C (boot B6): each machine priced the same way (`boot_late`).
import boot_late                                           # noqa: E402
# ...and THE CHAINED BOOT (boot CH): the whole boot from the reset to gem_entry, each chain priced the same way (`boot_chain`).
import boot_chain                                          # noqa: E402
# ...and THE FLOPPY'S LOWER DRIVER (D4 P4): each call B6 makes of a ported entry, priced at its arrival (`boot_floppy`).
import boot_floppy                                         # noqa: E402
# ...and THE BX PRODUCT (boot BX1a, R-BX1-6): a BIOS / XBIOS call on both shores as image runs, each its own (`bx`).
import bx                                                  # noqa: E402
# ...and the opcode words, for the one a listing is searched for: `trap #2`.
import opcodes                                             # noqa: E402

# THE BAR, named once and read by both this file and the gate. A function above it is a perf item
# rather than a verified row (../README.md, "Tier 3 — performance"): it is brought under by the
# levers the game recreates used — a hand-asm twin pinned to the C core — or it is accepted below,
# in writing, with its measured cost.
TIER3_FUNCTION_BAR = 1.10

# How far a PINNED ratio may move before it is a change somebody has to make on purpose. Wide enough
# that it is never noise — nothing here is sampled, both sides are counted instruction by instruction
# by the same deterministic CPU model, so a row that moves at all moved because the code did — and
# narrow enough that losing a handful of cycles off a 200-cycle routine reddens.
RATIO_TOLERANCE = 0.02

# Rows whose measured ratio is PINNED: {(symbol, case): (the ratio when it was written, why)}.
#
# An entry is a decision on the record, not a silencer, and it does two jobs at once:
#
#   * a row ABOVE the bar is ACCEPTED by its entry — without one the gate reds — and the entry says
#     what it measured and why that is the right trade;
#   * a row UNDER the bar is pinned because its cycle count is the ONLY surface something in it has.
#     `xbios_giaccess` is the case: its interrupt bracket (`ipl.h`) is a no-op off target, so every
#     Tier 1 differential stays green if it vanishes, and the 46 cycles it costs are what say it is
#     there.
#
# `test_tier3.py` refuses a stale entry: one naming no row, one that has drifted, and one recorded
# above the bar whose row has since come back under it.
# WHAT THE ROWS ABOVE THE BAR HAVE IN COMMON, said once so no entry need say it again. The lettered
# mechanisms below cover all of them, and none is a defect in a reconstruction. All but two are named
# by the entries that carry them; (T) and (T→) are RULES, and carry their rows with no entry at all:
#
#   (A) THE IMAGE POINTER. Every core takes `uint8_t *image` and loads it out of the frame —
#       `moveal %sp@(4),%a0`, 12 cycles — where the ROM reaches the same memory through the
#       dispatcher's own `suba.l a5,a5` and an `(a5)` displacement, at no cost at all. On a routine
#       whose whole body is `move.l _drvbits,d0 / rts` that ONE load is the entire excess, and a
#       ratio is a poor instrument for it: +16 cycles reads as 1.50x. The structural lever, if this
#       is ever worth a wave, is the SHIPPED build rather than the C — a ROM that compiles the cores
#       with the base fixed at 0 pays none of it, and would then need its own numerator.
#   (B) THE BIOS CHARACTER-DEVICE DISPATCH (`bios_bcon*`). The ROM's three instructions
#       `lsl.w #2,d0 / movea.l 0(a0,d0.w),a0 / jmp (a0)` are an indirect jump into the driver; the C
#       reads the same vector and must then decide WHICH driver it is, which `-fno-jump-tables` (a
#       ROM build's flag: a jump table is a relocation) compiles to a compare chain. The `no driver`
#       arm walks all of it and then computes by hand the D0 the ROM got free out of its own `lsl.w`.
#   (C) XBIOS `Cursconf`'s ARM SELECTION. `jmp TABLE(pc,d0.w)` against a bounds test, the same table
#       read (the C reproduces the displacement the ROM leaves in D0 — see `cursconf.c`) and a
#       compare chain, for the same reason as (B).
#
#   (D) THE CALLER'S D0 AS AN ARGUMENT. A ROM routine that writes only D0's LOW WORD (`move.w
#       <ea>,d0`) leaves the caller's high half, and the C says so by taking that D0 as a parameter
#       and returning the whole register — which GCC compiles to `move.l 4(sp),d0 / clr.w d0 /
#       or.w d1,d0`, three instructions and ~28 cycles where the ROM's one `move.w` WAS the whole
#       result path. The alternative is a `uint16_t` core, which would agree with a reconstruction
#       that had cleared the half the ROM preserves (`kbrate.c`), so this is the cost of being able
#       to say the true thing at all.
#   (E) AN I/O ADDRESS THE ROM KEEPS IN AN ADDRESS REGISTER. `lea $ffff8240,a0` plus an indexed
#       `0(a0,d1.w)`, against GCC computing the whole address in D0 (`addi.l #$ff8240,d0`, 16
#       cycles) and moving it to A0. The C names the register by its 24-bit address, which is what
#       makes the declared I/O map and the write ledger able to compare it at all.
#   (F) A BYTE READ WIDENED TO A LONGWORD. The ROM clears the register once BEFORE the byte move
#       (`moveq #0,d0`, 4 cycles); GCC spells the same widening AFTER it (`andi.l #255,d0`, 16).
#   (G) A BYTE THE ROM READS OUT OF ITS OWN ARGUMENT FRAME. `move.b 9(sp),$ffff8201` takes bits
#       23..16 of a longword argument for nothing, because the frame is memory and the byte has an
#       address; the C is handed the longword as a VALUE and extracts it with shifts.
#   (J) `movep.l`, WHICH C HAS NO FORM FOR. The 68901 sits on every other byte of the bus, and the
#       68000 has one instruction for reading four such registers into a longword — which is how
#       `Rsconf` fetches the configuration it reports. Off target and on, the C is four `io_read8`
#       calls and the shifts and ORs that pack them, because each byte is a DECLARED read of its own
#       address and the ordered ledger compares them one at a time (`hw.h`, Phase 15): one
#       instruction becomes ten. The lever, if it is ever worth one, is a hand-asm twin pinned to
#       the C core by the twin differential, exactly as the game recreates use.
#   (K) THE RAM-VECTOR BASE REGISTER. Every routine TOS installs in a system vector is entered with
#       A5 = 0 — the ROM's handlers establish it once with `lea 0,a5` and index low RAM and the I/O
#       page off it (`$fc2a0c`'s first instruction is `lea $c76(a5),a0`). A C handler body is handed
#       that zero as its IMAGE ARGUMENT instead, which the C needs and the vector does
#       not, so `include/staged_call.h` pins A5 as an OPERAND of every vector call: one
#       `suba.l %a5,%a5`, 8 cycles, per call. It is a CORRECTNESS guarantee with no Tier 1 surface —
#       the cross-compiled `isr_acia` spun to the oracle's cap without it in the build that found
#       it, and passes by coincidence in a build where GCC happens to hold the image pointer in A5 —
#       so the rows that carry it are PINNED: deleting it leaves every differential green and moves
#       them to the ratios each entry names.
#
#       FOR THE THREE HANDLERS IT IS MOOT ON TARGET NOW: `src/bios/isr.S` ships each as the ROM's own
#       instructions, `lea 0,a5` and all, and the C bodies these rows price are twins no entry calls.
#       The pin still serves every OTHER C caller of a RAM vector (`src/vdi/screen.c`'s tick chain).
#
#   (T) SHIPS AS THE ROM'S OWN INSTRUCTIONS. The user's rule for the hand-written 68000: port it to C
#       first, and where the C measures over the bar, SHIP a byte-pinned `.S` transcription instead —
#       `include/transcribed.h`, the TRANSCRIBED table, is the one place that says which. A C row of
#       a routine in that table is over the bar by design and is admitted, verdict `transcribed`, ONLY
#       while EVERY one of the routine's `.S` rows measures at or under the bar (`ships_within_bar`):
#       derived from the measurements, never typed, so deleting a `.S` row or letting one drift over the
#       bar reds the C rows with it. A WRITTEN ENTRY for a `.S` row carries nothing here — the one way a
#       `.S` row over the bar still carries its routine's C rows is mechanism (T←) below, derived as well.
#       What those C rows price is the C Tier 1 proves, and where their cycles go is the same few things
#       each time: (A) and (M) on every entry, the callee-saved `movem` pair GCC opens before the first
#       branch, and hand 68000 GCC does not emit — (E) twice over in the
#       palette pair; in the raster primitives a write-mode arm reached by `jmp (a5)` through a
#       PC-relative table, a Bresenham that runs per-plane code it built on the stack, a span count spent
#       by two `subq`/`bcs` before a `dbf`; and in the pure helpers the carry an `add.w` leaves, a
#       `-(An)`, a compare against memory in a `dbf` loop.
#   (T→) SHIPS THROUGH A CALL. The C that CALLS a transcribed routine — a VDI function round `$a00e`, the
#       polygon layer round `$a003`/`$a006`, `v_show_c` round the sprite — reaches the `.S` on target, through
#       glue, and the C twin's cycles are nobody's cost. So every row whose C reaches a transcribed core (the
#       m68k build's own call graph, `transcription.reaching_transcribed_cores`) is measured on the SHIPPED
#       CONFIGURATION's blob instead (`build/bench_shipped/`, `../Makefile`): the same sources with each
#       called core replaced by a thunk GENERATED from the table (`bench/shipped_glue.py`) that enters the
#       `.S`. Its verdict is `through` at or under the bar and OVER above it — derived, never typed: a `.S`
#       that drifts moves its callers' rows with it, and `test_tier3.py` refuses a written entry for any of
#       them. The ratio includes the thunk's `movem` pair, which a shipped build pays.
#   (T→G) THE GLUE ITSELF. A thunk is the one thing in the shipped configuration no ROM routine has: the ROM's
#       compiled caller pushed the Alcyon frame, or loaded the argument registers, INLINE on its way to the
#       `jsr`, where a GCC caller hands its longword slots to a thunk that saves the callee-saved registers
#       the entry changes, re-pushes the slots as the entry's frame, and makes a second `jsr` — measured on
#       do_arrow's arrowhead, 128 cycles per smul_div call and 216 per filled_poly one, 94% of that row's
#       excess. So every (T→) row is PROFILED as it is measured (the oracle's cycle-per-PC tally) and the
#       cycles spent inside the generated thunks' own bytes are counted (`glue_ranges`: the shipped ELF's
#       SIZED symbols of `bench/shipped_glue.py`'s thunks). A row over the bar as shipped whose ratio NET OF
#       THAT GLUE is at or under it is verdict `glue` — derived, never typed; the table prints both ratios.
#       A row over the bar even net of the glue is its OWN body's cost: OVER, unless an entry accepts that
#       body's mechanism at the shipped number. (The letter is not (G): that one is taken, above.)
#   (T←) A `.S` THAT CALLS C — (T→)'s mirror image. The VDI escape (`src/vdi/escape.S`) is the ROM's instructions, but
#       its table and branches name the VT52 CONSOLE's routines, which ship as C (`src/bios/vt52.c`): escape.S reaches
#       each through a THUNK of its own (a sized `escape_to_<body>` symbol), and what such a `.S` row measures is its
#       own instructions PLUS the thunks PLUS the console's C, against the ROM's own instructions plus the ROM's
#       console. So every `.S` row of a routine in `CALLS_INTO_C` is PROFILED (the oracle's cycle-per-PC tally, both
#       sides, the ROM window included) and split: OUR side's OWN cycles are everything the blob ran less the thunks'
#       bytes and less the C they reach (the m68k call graph's closure of the thunks' callees); the ROM's are the
#       cycles inside the ROM spans the `.S` transcribes. A row over the bar whose OWN ratio is at or under it is
#       verdict `own` — derived, never typed, and `test_tier3.py` refuses a written entry for it — and the rest of its
#       cost is the console's C against the ROM's console, which is exactly what `Bconout(CON:)`'s rows price: the
#       rule carries a row only while every acceptance it CITES (`CONSOLE_C_ACCEPTED_BY`) still stands. A spill in
#       the `.S`'s own instructions, or a call out of it to C that is not the console's, lands on OUR side of the own
#       ratio and reds the row — any row of the routine, under the bar as a whole or not. The table prints both ratios.
#       ONE MEASURED LENIENCE: a ROM byte the escape and the console BOTH execute counts as the escape's on the ROM's
#       side — vq_chcells' `rts` ($fc444e), which ESC A-D and ESC J branch to when they refuse a move — so the rows
#       refused at an edge read 0.85 (88 cycles against 104), 16 cycles a spill could hide in on those rows alone.
#   (V) THROUGH THE OS. The AES draws through the VDI by `trap #2` (`aes/gsx.h`), and on target our C's trap lands in
#       the snapshot's own vector — GEM's selector switch, the BIOS's VDI door, the ROM's VDI, Line-A — exactly where
#       the ROM's does: both columns run those bytes, and they dwarf the AES's part (measured: v_pline's triangle row,
#       the OS both run is 31,224 of the ROM's 31,774 cycles, 98%), so a whole-run ratio would let an AES body twice the
#       ROM's pass. So every row whose m68k C REACHES the trap (the call graph's closure onto a function holding
#       `trap #2`) is PROFILED and priced on its OWN cycles: OURS every blob cycle less the glue's (T→G); the ROM's the cycles
#       at PCs in the AES text and in the Line-F handler's RAM copy (`AES_OWN_SPANS`: the Line-F overhead IS the ROM
#       AES's own cost), less the trap's selector switch both sides run. Everything else — the trap path, the VDI,
#       Line-A, code the VDI builds on the stack, staged stubs — is in neither, and the ROM's own is measured on a run
#       of the original ALONE, so a C that strayed into the AES's ROM bytes cannot be credited with them
#       (`_measure_through_the_os` refuses it). The own ratio is printed in the ratio column, the whole run's beneath.
#       At or under the bar it is `net` only while it stays there WITH the glue counted back on our side ((ours + glue)
#       / the ROM's); a row under the bar only because the thunks are off is verdict `glue`, exactly as (T→G) labels the
#       same lenience, and the line beneath prints the ratio with the glue. Over the bar on the own ratio, OVER unless
#       an entry accepts it. An entry — an acceptance or a pin under the bar — is written at the number that SHIPS, the
#       own ratio WITH the glue counted back, as a (T→) row's is at its shipped one; a pinned row still splits `net`
#       from `glue`. Derived, never typed: `test_tier3.py` refuses a written entry for a row the rule carries.
#   (V) AT THE EVENT DOOR — a row whose C reaches the AES's own event layer (`aes/evdoor.h`), or whose run SWITCHES. It
#       is a (V) row — profiled, priced on its OWN cycles, `net`/`glue`/OVER — held to THREE RULES MORE (this file
#       called the mechanism (EV) while the door still served the ROM's routines and took a WINDOW off both sides for
#       each call; every entry is REBOUND now, no window is left, and the name went with them):
#         * ARRIVALS — both runs are WATCHED (`DoorWindows`): ours at the entries' C twins, the ROM's at its entries
#           and where their Line-F words return to. They make the SAME door calls in the same order, each handed the
#           same frame; a delivery or a slice's mark hangs on a call's ordinal; NOTHING is taken off either side for
#           a call (the twin's cycles are ours, the ROM routine's the ROM's), and an AES-span cycle of ours is refused
#           by name wherever it is spent.
#         * TWO COUNTS — with no window the caller's own body could hide in the entry's cost, so the row is held to
#           the bar a second time on THE CALLER'S OWN cycles, net of the calls on both shores (`caller_own_cycles`).
#         * FOREIGN WINDOWS — a run that switches is watched at the dispatcher too (`aes_switching.Switching`):
#           another process's turn is the ROM's own code on both shores, held equal to the cycle, with no cycle of our
#           build inside, and in NEITHER own column (`Foreign`, `_vet_switched_alike`).
#       (V)'s shared-cycle equality still holds the OS both ran. Derived: the arrivals are the blob's own calls of
#       the twins, the rows the call graph's callers of them. A LONG SESSION — one call of hundreds of thousands of
#       instructions — is priced by its SLICES, a row each (`aes_event.register_slices`): both sides run the whole
#       session and are held to all of the above over it, and the row's costs are those between two arrivals both
#       sides make at one PC (a door call, a trap taken, the entry, the return), our run held to the ROM's at both
#       (`_priced_on_its_slice`).
#
# Every entry below states the measured ratio and the absolute cycles, because on routines this small
# the absolute number is the one a reader can act on.
PERF_ACCEPTED = {
    ("xbios_giaccess", "read"): (
        0.60, "includes the interrupt bracket the ROM's own `ori.w #$700,sr` makes (ipl.h), which "
              "the Tier 1 differential cannot see: the oracle enters at IPL 7 and reports no SR, so "
              "this cycle count is the whole surface the mask has"),
    ("xbios_giaccess", "write"): (
        0.74, "the same bracket, over the write path's extra port access — see the row above"),
    # WHAT THIS PIN CANNOT SEE: it catches the bracket DELETED (about -0.05), but a cycle count is blind
    # to every mutant that spends the same instructions — the restore moved BEFORE the exchange, the
    # exchange moved OUTSIDE the bracket, the restore writing `mask | $700` (the tick masked for good on
    # target). The surface that sees them is the SR itself: the target C run from SR = $2000 / $2300
    # with the SR recorded at the USER_TIM write and on return, which needs the kit to report SR (the
    # oracle enters at IPL 7 and reports none) — PARKED as a kit item, with SR/A7 in `emu.REPORTED_REGS`.
    ("vdi_vex_timv", "exchange"): (
        1.09, "under the bar and pinned for `xbios_giaccess`'s reason: the `ori.w #$700,sr` bracket "
              "round the USER_TIM exchange (ipl.h) is this cycle count's alone to see — its deletion, "
              "not its placement (above)"),
    # The two rows that are over the bar EVEN NET OF THE GLUE (T→G): the callee is the `.S`, and what is left
    # is the caller's own body — (A) and (D) through the call. Each C passes the image and the caller's D0 to
    # a register routine the ROM enters with nothing (`vdi/helpers.h`, `vdi/mouse.h`), and the call lands
    # in a thunk that loads D0 and enters the `.S`: two pushes, a pop, and the thunk's `move.l`/`jsr`/`rts`
    # where the ROM's one `jsr` was the whole of it.
    ("vdi_vq_key_s", "every bit set but Control"): (1.52, "(A) + (D) through get_kbshift's glue, as shipped: "
                                                          "220 -> 314 cycles"),
    ("vdi_choice", "sampled"): (1.49, "(A) + (D) through poll_choice's glue, as shipped: 270 -> 382 cycles. "
                                      "It read 0.62 while GCC inlined poll_choice's C; a core the target "
                                      "build replaces with its `.S` cannot be inlined (`TRANSCRIBED_CORE`)"),
    # A (V) row over the bar on its OWN cycles, where nothing is shared: gsx_moff's open nest calls nothing, and the
    # ROM's `tst.w $c86a / bne / addq.w #1,$c86a / rts` is the whole of it. The C's floor is (A): the image pointer
    # loaded (`movea.l 4(sp),a0`) and $c86a, past a 16-bit displacement, added to it (`adda.l #imm`) — the rest is the
    # ROM's own `move.w/beq/addq.w/move.w/rts` (the hide path split off so this one builds no frame, `src/aes/gsx.c`).
    # A byte-exact `.S` is impossible: the hide path's Line-F call word cannot execute in an AES `.S`, and a `.S` that
    # reached C instead through a thunk of its own ((T←), as the VDI escape does) would no longer be the ROM's bytes.
    ("aes_gsx_moff", "the nest already open"): (1.23, "(A) on its own cycles, nothing shared: 62 -> 76 cycles"),
    # ...and gsx_graphic's mode already held — the start-up's own call ($fead68, gl_graphic 1 since gsx_wsopen): the
    # ROM's `move.w 4(sp),d0 / lea $c90c,a1 / cmp.w (a1),d0 / beq / rts`, 58 cycles. The C's floor, counted from its
    # instructions: the image pointer loaded (`movea.l 4(sp)`, 16), $c90c's displacement SPLIT between a `lea d16(a0)`
    # (8) and the compare's own (`cmp.w d16(a0)`, 12), the argument word (12), the branch not taken (8) and `rts` (16)
    # = 72 — 4 under an `adda.l` of the whole address (the change of mode split off, `src/aes/gsxif.c`). No `.S`: its
    # other arms make the escapes' Line-F call.
    ("aes_gsx_graphic", "the mode held"): (1.24, "(A) on its own cycles, nothing shared: 58 -> 72 cycles"),

    # (A) alone, on a trap leaf, is not written down at all any more: those rows are admitted by
    # THE LEAF RULE below, which measures the excess against the dispatched call the machine really
    # makes instead of against a fragment nobody executes on its own.
    ("xbios_iorec", "xbios_iorec"): (
        1.48, "(A) plus the ROM's `lea IOREC_TABLE(a5),a0` / indexed load against a C bound and a "
              "shift: 58 -> 86 cycles, four instructions to eight"),
    ("xbios_kbrate", "read"): (
        1.80, "(A) plus the two `tst.w` the C makes of arguments the ROM tests as it stores them: "
              "50 -> 90 cycles, four instructions to eight"),
    ("xbios_kbrate", "write"): (1.28, "the same, over the arm that stores both: 116 -> 148 cycles"),

    # (B) — the character-device dispatch the C must decide rather than jump through.
    ("bios_bconstat", "console ring empty"): (1.26, "(B) 138 -> 174 cycles, 14 instructions to 18"),
    ("bios_bconstat", "console ring ready"): (1.29, "(B) 136 -> 176 cycles, 13 instructions to 18"),
    ("bios_bconstat", "no driver"): (
        1.88, "(B) the arm that pays the WHOLE compare chain and then computes the dispatch's own "
              "`lsl.w` result by hand: 86 -> 162 cycles, 7 instructions to 16"),
    ("bios_bconin", "console"): (1.18, "(B) 336 -> 398 cycles, 29 instructions to 37"),
    ("bios_bconin", "midi"): (1.16, "(B) 344 -> 400 cycles, 30 instructions to 39"),
    # BIOS wave 3 brought Bcostat's whole table into reach — four drivers a DECLARED hardware byte
    # made runnable (TRAP_MODEL.md, Phases 7 and 15) — and (B)'s compare chain grew by the four
    # entries that took: every row here pays it in full before it reaches its own arm, so the whole
    # table moved together and the console's row moved most, being the one with no body of its own.
    # The lever is the same as (B)'s everywhere else and is a wave of its own: a shipped ROM builds
    # these with a jump table, which is what the ROM's `jmp (a0)` really is.
    ("bios_bcostat", "console"): (
        1.84, "(B) over a driver whose whole body is `moveq #-1,d0`, so the dispatch IS the routine: "
              "90 -> 166 cycles, 8 instructions to 17. It was 1.44 over a chain of two drivers; the "
              "chain is six now, and this arm is the one that pays it with nothing to amortise it "
              "against"),
    ("bios_bcostat", "printer"): (
        1.55, "(B) over a body that is one declared read and a `btst`: 128 -> 198 cycles. The read "
              "itself is free on both sides — the MFP answers a byte — so the excess is the chain"),
    ("bios_bcostat", "ikbd"): (
        1.46, "(B) over the IKBD 6850's TDRE, the same one-read body: 126 -> 184 cycles"),
    ("bios_bcostat", "midi"): (
        1.44, "(B) over the MIDI 6850's, which differs from the row above only in which model serves "
              "the byte — a NAMED slot against a declared one — and costs two cycles less for it: "
              "126 -> 182"),

    # ...and `Bconout` (BIOS wave 3), which is the same dispatch over SIX drivers that do work. The
    # two rows that need no entry are the two whose driver is big enough to swallow it: `ikbd` at
    # 1.01 (the 951-iteration settle the 6301 is owed) and `printer` at 1.05 (the whole YM2149
    # send). Everything else here is (B) over a body of a handful of instructions, or the console.
    # FIVE WERE RE-PINNED when the target build dropped type-based aliasing (`atari/target.mk`,
    # `-fno-strict-aliasing`): GCC allocates the inlined drivers' registers differently (one more callee-saved
    # register pushed round the whole dispatch), 8-16 cycles either way per arm — on arms this small, a ratio
    # move of 0.03-0.21.
    ("bios_bconout", "midi"): (
        2.82, "(A)+(B): 142 -> 400 cycles over a driver whose whole body is a status read and a "
              "data write — the dispatch chain IS the routine"),
    ("bios_bconout", "no driver"): (
        3.84, "(B) alone, over a driver that is a bare `rts`: 76 -> 292"),
    ("bios_bconout", "printer held off"): (
        1.96, "(A)+(B) over the give-up arm, which is two longword reads and a store: 194 -> 380"),
    ("bios_bconout", "rs232 ring only"): (
        1.87, "(A)+(B): 302 -> 566. The ring put is six field accesses the ROM makes off one `lea`"),
    ("bios_bconout", "rs232 primed"): (
        1.44, "722 -> 1040, and it includes the `ipl.h` bracket around the prime that Tier 1 cannot "
              "see (src/xbios/gibit.c's argument)"),
    # The CONSOLE's accepted rows are also what mechanism (T←) CITES for the escape's `.S` (`CONSOLE_C_ACCEPTED_BY`):
    # escape.S reaches the same C bodies through its thunks, so their cost is accepted here, once.
    ("bios_bconout", "console escape state"): (
        3.24, "(A)+(B) over a state-machine arm whose whole body is `move.l a0,$4a8`: 212 -> 686"),
    ("bios_bconout", "console line feed"): (
        2.24, "716 -> 1604: the cursor lock, the cell arithmetic and the unlock, each of which is a "
              "handful of field accesses off the ROM's one `lea $2994,a4`. It was 2.21 (1580) until "
              "`cell_address`'s two clamps became the N-flag test the ROM makes of them rather than "
              "the signed compare they had been transcribed as — 24 cycles, and a correctness fix "
              "(`m68k_idioms.h`, `word_difference_is_negative`)"),
    ("bios_bconout", "console glyph"): (
        1.93, "2268 -> 4388 over a 32-byte blit: the ROM's inner loop is `move.b (a2),(a3) / "
              "adda.w / adda.w / dbf` and GCC will not give back the `dbf`"),
    ("bios_bconout", "console glyph with the cursor"): (
        1.71, "the same body plus the cell inversion, 3452 -> 5916 — the inversion is the half that "
              "ports well"),
    ("bios_bconout", "raw console"): (
        1.85, "the glyph row without the state dispatch: 2220 -> 4114"),
    # ...and the two SCREEN rows, which are PINNED UNDER THE BAR rather than accepted: their loops
    # are spelt as the ROM's own instructions and nothing in Tier 1 can see the shape, only the
    # bytes. The cycle count is the whole surface those spellings have.
    ("bios_bconout", "console scroll"): (
        1.03, "180,794 -> 185,754 moving 30 KB. PINNED, not accepted: the copy is now the ROM's own "
              "`move.l (a1)+,(a0)+` four times under a `dbra`, which is what the four unrolled "
              "copies and the 16-bit post-tested pass counter in `conout_glyph.c` are for — written "
              "as a counted inner loop GCC kept a count, a compare and a branch per longword and "
              "this row read 2.03 (367,470); before the CURSOR_BARRIERs, 3.22. Every one of those "
              "spellings is invisible to the differential, which compares the bytes moved and not "
              "the instructions that moved them, so this number is their only surface"),
    ("bios_bconout", "console clear to end of screen"): (
        1.49, "166,492 -> 247,614 filling 30 KB. Three levers, each measured: a group the run covers "
              "WHOLLY is a store and not a read-modify-write (8.17x before that), the row walks as a "
              "POINTER (2.24x with it), and the middle run is now one loop PER PLANE COUNT, so the "
              "four-plane arm is the ROM's own `move.l (a2)+ / move.l (a2)+ / dbf` rather than a "
              "counted loop inside a counted loop. WHAT IS LEFT is the two EDGE groups of every scan "
              "line: the ROM masks a whole group with `and.l`/`or.l` pairs where this fills it a "
              "word at a time. That is the next lever and it is not taken"),

    # (C) — Cursconf's arm selection, and the widest row here.
    # (J) — `movep.l`, and the interrupt mask the differential cannot see.
    ("xbios_rsconf", "report"): (
        2.03, "(J) 220 -> 446 cycles, 18 instructions to 37. The whole of it is the `movep.l` (one "
              "instruction, four declared reads and the packing) and the six argument words read "
              "out of the caller's block where the ROM tests them in place; the arm itself stores "
              "nothing. It also carries the `ori.w #$700,sr` the ROM never restores (ipl.h), which "
              "no Tier 1 case can see"),
    ("xbios_rsconf", "store four"): (
        1.72, "(J) the same, over the arm that stores all four USART registers: 292 -> 502 cycles"),
    ("xbios_rsconf", "baud"): (
        1.11, "(J) and (A) over the arm that reprograms timer D: 1436 -> 1594 cycles, 116 "
              "instructions to 140. The same `movep.l` the report row pays 2.03 for — four "
              "`io_read8` calls of their own declared addresses where the 68000 has one instruction "
              "— and the image-pointer load beside it, DILUTED here by the hundred-odd instructions "
              "of the shared timer programmer ($fc25b0) this arm runs through, whose cost is "
              "measured inside this row and `Xbtimer`'s and nowhere else. The excess is 158 cycles, "
              "far past the leaf rule's 40, so it is written down rather than ruled on"),

    # ...and one row pinned UNDER the bar, because a cycle count is all the surface it has.
    ("xbios_ikbdws", "xbios_ikbdws"): (
        1.00, "the IKBD sender's 951-iteration SETTLING DELAY, which the Tier 1 differential cannot "
              "see: it touches no memory, no compared register and no chip, so deleting it leaves "
              "every case green and the 6301 short of the gap it needs — this row is its whole "
              "surface. 83,976 -> 83,994 cycles for two bytes, nearly all of it that loop. What the "
              "6301 is owed is ELAPSED TIME, so the delay is a FLOOR and a counted C loop that made "
              "the same 951 passes more cheaply would not meet it: measured at 0.86 (72,598 cycles, "
              "a seventh of the gap missing), which is why the target build spells the loop as the "
              "ROM's own `bsr`-to-an-`rts` under `dbf` — `src/xbios/acia.c`. The 18 cycles over are "
              "the one `bra.s` that jumps the `rts`. `Initmous`'s two rows send through the same "
              "loop and moved with it, to 1.00"),

    ("xbios_cursconf", "blink"): (
        1.65, "(C) 104 -> 172 cycles, down from 238: the jump-table read is now made in the arm "
              "that uses it rather than above the switch. What is left is the bounds test, that "
              "read, and a compare chain to one of EIGHT arms where the ROM's `jmp TABLE(pc,d0.w)` "
              "reaches any of them in three instructions"),
    ("xbios_cursconf", "get rate"): (
        1.33, "104 -> 138 cycles, up from 0.90x, and the whole of it is that the two arms that DRAW "
              "made this routine a NON-LEAF: GCC opens an outgoing-argument frame on every path and "
              "the chain grew from six arms to eight. The ROM pays neither. The alternative was the "
              "halt those two arms used to be"),
    ("xbios_cursconf", "hide"): (
        1.37, "1278 -> 1752, the dispatch above plus the cursor inversion"),
    ("xbios_cursconf", "show"): (
        1.47, "1408 -> 2066, the same with the forced-visible arm"),

    # ---- the XBIOS screen and sound leaves (BIOS wave 2) ----
    # The two GI-bit rows are UNDER the bar and pinned for `xbios_giaccess`'s reason: their OUTER
    # interrupt bracket is a second one, around BOTH `Giaccess` calls rather than inside each, and it
    # is what makes the port-A read-modify-write atomic against the 200 Hz driver's own `$ff8800`
    # writes. Off target it is a no-op, so deleting it leaves every Tier 1 case green and moves only
    # these numbers.
    ("xbios_ongibit", "xbios_ongibit"): (
        0.90, "includes the OUTER interrupt bracket spanning both Giaccess calls (ipl.h), which the "
              "Tier 1 differential cannot see: the oracle enters at IPL 7 and reports no SR, so this "
              "cycle count is the whole surface that bracket has. 664 -> 604 cycles, of which 16 are "
              "(D) in its cheapest form: the `movem` pair gives the caller's D0 back, so the core "
              "takes it and returns it, and GCC spells the whole pass-through as one `move.l "
              "4(sp),d0` (0.88 before that argument, measured)"),
    ("xbios_offgibit", "xbios_offgibit"): (
        0.90, "the same bracket and the same pass-through, over the `and.b` twin — see the row "
              "above"),

    # ...and `Vsync`'s two rows, UNDER the bar and pinned for the same reason a third time. Its
    # unmask is the routine's TERMINATION rather than its manners — at IPL 7 the blank it waits for
    # is never taken — and off target `ipl.h` is a no-op, so deleting the bracket leaves every Tier 1
    # case green. These cycles are the only surface it has. The two rows differ in how many times the
    # wait goes round, which is the ONE thing the schedule's `nth` decides (`test_xbios_vsync`).
    ("xbios_vsync", "the blank at spin 1"): (
        0.97, "includes the interrupt bracket (`ipl.h`) the ROM makes with `move.w sr,-(sp)` / "
              "`andi.w #$f8ff,sr` and undoes with `move.w (sp)+,sr`, which the Tier 1 differential "
              "cannot see. Under 1.00 because the target bracket keeps the entry SR in a register "
              "where the ROM pushes and pops it: 156 -> 152 cycles over one iteration of the wait"),
    ("xbios_vsync", "the blank at spin 4"): (
        0.92, "the same bracket over four iterations, where the loop rather than the entry is most "
              "of the cost: 252 -> 236. The pair is what says the bracket is priced at more than "
              "one arrival count — see `test_xbios_vsync.PRICED_SPINS`"),

    # (F) — and this is the only row in the table where the byte widening is the whole difference.
    ("xbios_physbase", "xbios_physbase"): (
        1.12, "(F) 138 -> 150 cycles at the SAME seven instructions: `andi.l #255,d0` after the byte "
              "load where the ROM's `moveq #0,d0` cleared the register before it, and those 12 "
              "cycles are the entire excess"),

    # (Dosound's two arms are (A)-only trap leaves, and the LEAF RULE below admits them.)

    # (A) + (D) — Setpalette WAS one of those leaves and is not one any more: it hands the caller's
    # D0 back, so its excess is no longer the image pointer alone and the rule must not be asked.
    ("xbios_setpalette", "xbios_setpalette"): (
        1.73, "(A) plus (D) over a routine that IS one store: 84 -> 116 cycles, 3 instructions to 5. "
              "The ROM's `move.l 4(sp),$45a / rts` touches no register, so the core takes the "
              "entering D0 and returns it — one `move.l 4(sp),d0`, 16 cycles, which on a 44-cycle "
              "body is the whole of the difference between this and the 1.36 it measured as a "
              "`void` core. A ratio is a poor instrument at this size; the absolute is 32 cycles"),

    # (A) + (G) + (D) — the screen base the ROM stores straight out of its frame, and the D0 it
    # gives back. The pass-through is 16 cycles on both arms, so the SHORTER one moves further.
    ("xbios_setscreen", "both bases"): (
        1.28, "(A) plus (G) plus (D): the C is handed the physical base as a VALUE and extracts bits "
              "23..8 with `move.l`/`clr.w`/`swap` and an `lsr.l` where the ROM stores 9(sp) and "
              "10(sp) as bytes, and it loads the entering D0 to hand back — 202 -> 248 cycles, 11 "
              "instructions to 19 (1.19 before that argument, measured)"),
    ("xbios_setscreen", "keep everything"): (
        1.24, "the same (A) and (D) over the arm that does nothing at all: three tests and an `rts` "
              "in the ROM, 130 -> 152 cycles, 8 instructions to 11. (G) is absent here — no store is "
              "made — so this row is the pointer load and the pass-through alone, 22 cycles of a "
              "90-cycle body (1.07 before that argument, measured)"),

    # (D) + (E) — the caller's D0 as an argument, and the palette base as an immediate.
    ("xbios_setcolor", "read"): (
        1.28, "(D) plus (E): 140 -> 168 cycles, 10 instructions to 14"),
    ("xbios_setcolor", "write"): (
        1.18, "the same two over the arm that stores: 160 -> 182 cycles, 11 instructions to 15"),

    # (A) + (D) — and together they are the widest pair in this wave.
    ("xbios_setprt", "write"): (
        1.59, "(A) plus (D) over a three-instruction routine: 108 -> 148 cycles, 6 instructions to "
              "10. Its neighbour `Dosound` pays only (A) and sits at 1.23 — the difference between "
              "them IS (D), measured"),
    ("xbios_setprt", "report only"): (
        1.80, "the same pair over the arm that only reports: 90 -> 130 cycles"),

    # ---- THE INTERRUPT HANDLERS (BIOS wave 2) — since wave 18, their C TWINS ----
    # EVERY `isr_*` ROW WITH AN ENTRY BELOW PRICES C THAT DOES NOT SHIP: the handlers are `src/bios/isr.S`, the ROM's
    # own instructions, and these are the twins Tier 1 proves. The entries are kept as written (the HBL's always stood
    # beside a transcribed entry); wiring them into mechanism (T) instead is owed a ruling (STATUS.md, Next).
    # A handler is entered by the MACHINE, and two consequences run through every row below.
    #
    #   (H) THE MFP ACKNOWLEDGEMENT. Timer C and the ACIA handler each end by clearing their own bit
    #       of $fffa11, which the ROM does in ONE `bclr` and the reconstruction does as a declared
    #       read and a ledgered store (`include/xbios/mfp.h` carries the argument: the seven bits the
    #       instruction preserves are seven other channels, and a door whose read half is a
    #       fabricated 0 cannot hold them). Two bus accesses where the original makes one, on a
    #       routine whose whole fast path is four instructions.
    #   (I) THE ENTRY GLUE IS NOT IN THE CORE, and it moves a C row the OTHER way. The ROM's own
    #       `movem.l d0-a6,-(sp)` / `movem.l (sp)+,d0-a6` and its `rte` are the machine's contract
    #       rather than the routine's, and a C function has no register file to save — so the
    #       ORIGINAL's column carries them and a C core's does not.
    #
    #       IT IS ANSWERED, and the `... ISR entry` rows are the answer: `src/bios/isr.S` is what a
    #       shipped ROM installs in each vector — the ROM's own handler, byte for byte — and its
    #       rows pay the `movem` pair on both sides. Each handler therefore has two rows: the C TWIN,
    #       where (I) still stands and a figure under the bar is under it partly for a reason that
    #       is not a saving, and the ENTRY, where nothing is missing from either column.
    #   (L) A VECTOR ROUTINE KEEPS TO NOTHING. `include/staged_call.h`'s `jsr` tells GCC that every
    #       data register and A0-A5 are gone across a call into `swv_vec`, `_vblqueue`, `scr_dump`,
    #       `etv_timer` or KBDVECS — because what runs there is RAM, and the ROM defends itself by
    #       hand at the same places (`movem.l d7/a0,-(sp)` around each queue slot, `suba.l a5,a5`
    #       after each group). GCC's answer is to save what it is holding around each call, which is
    #       the same defence in the same place and is not free: measured on the ACIA handler, whose
    #       body is two such calls and nothing else, it is +147 cycles on a 269-cycle core.
    #
    # Every figure below is NET of the entry observation, as the rows above are: the table prints
    # the oracle's raw counts and the ratio is computed from these. An `... ISR entry` row is net of
    # the staged caller both sides run as well (`isr.SHARED_ENTRY_COST`).
    ("isr_hbl", "a frame already masked"): (
        1.18, "(A) 68 -> 80 cycles, six instructions to seven: the C loads the image pointer AND "
              "the frame address out of its own frame, where the ROM's `2(sp)` is free"),
    ("isr_vbl", "the semaphore taken"): (
        1.27, "(A) 98 -> 124 cycles, 5 instructions to 11. The arm is three memory read-modify-"
              "writes in the ROM (`addq.l`, `subq.w`, `addq.w` straight to absolute addresses) and "
              "the same three through an image pointer here"),
    ("isr_vbl", "a quiet frame"): (
        0.97, "(I) 736 -> 716 cycles: UNDER the bar, and pinned because the reason is a hole rather "
              "than a saving — the original's column carries the `movem` pair this core has no "
              "register file for. It is also what says the TWIN's body has not grown (it ships "
              "nowhere: `src/bios/isr.S` is the handler). The row WITHOUT the hole is the table's "
              "`isr_vbl_entry / a quiet frame`, the ROM's own instructions at 1.00, which has no entry"),
    ("isr_vbl", "a monitor change"): (
        1.00, "PINNED, not accepted: the arm is 2001 passes of `dbf` doing nothing — the shifter "
              "settling — and a delay's only surface is its cost. Delete the loop and every Tier 1 "
              "case stays green (`src/bios/vbl.c`); this row is 20,840 cycles against 20,870. The "
              "RATIO is too coarse to hold the count on its own — a pass either way moves it by "
              "0.0005 — so `test_bios_vbl.py` pins the absolute number as well"),
    ("isr_vbl", "a frame with everything queued"): (
        1.14, "(A) and (L) over a blank that does everything at once: 2062 -> 2356 cycles. The "
              "queue walk and the dump hook are two staged calls, and GCC saves round them — though "
              "NOT what the ROM's `movem.l d7/a0` saves: this twin holds a pointer in A6 across "
              "each, which is why it does not ship (`src/bios/vbl.c`)"),
    ("isr_timer_c", "a divided-away tick"): (
        1.18, "(A) and (H): 102 -> 120 cycles, 5 instructions to 9. Three of the ROM's five are "
              "`addq.l`/`rol.w`/`bclr` straight to memory, and every one of them is a load, an "
              "operation and a store here"),
    ("isr_timer_c", "a serviced tick"): (
        1.08, "PINNED under the bar: (A), (H) and (L) spread over a tick that steps the sound "
              "driver, the auto-repeat and the OS vector come to 978 -> 1052 cycles. The pin says "
              "the C TWIN's body has not grown; what runs 200 times a second is `src/bios/isr.S`'s "
              "entry, the ROM's own instructions, whose row is 1.00 and has no entry. It was "
              "1.06 (1040) until BIOS wave 3: the auto-repeat's injection at `$fc2c42` is a real "
              "call to `kbd_queue_key` in the twin rather than the halt it was"),
    # ...and the ACIA handler's C core, which BIOS wave 3 moved over the bar with a CORRECTNESS pin
    # rather than a body: mechanism (K).
    ("isr_acia", "one pass"): (
        1.11, "includes the A5 = 0 pin at each of the two RAM-vector calls (mechanism (K)): 468 "
              "cycles against 424, of which 16 are the two `suba.l %a5,%a5`. PINNED rather than "
              "merely accepted — deleting the pin leaves all 30 cases of test_bios_ikbd.py green "
              "and moves this row to 1.04 (440 cycles), which is the whole of its surface"),
    ("isr_acia", "two passes"): (
        1.10, "the same pin over two passes — four vector calls, 646 cycles against 590. PINNED: "
              "without it, 1.03 (606). The pair with the row above says the pin is a RATE (8 cycles "
              "a call) and not a constant"),

    # ---- ...and the same four handlers as `src/bios/isr.S` installs them: NO ENTRY, BY DESIGN ----
    # The `... ISR entry` rows carried eight written entries here (the blank 1.23 / 1.24 and its 1.01 pin, the
    # serviced tick 1.33, the ACIA 1.71 / 1.52 / 1.12 / 1.18) while each handler was the ROM's entry sequence round a
    # C BODY. They are the ROM's own instructions now (`src/bios/isr.S`, byte-pinned by each handler's battery), by
    # the project's rule for hand 68000 whose C measures over the bar — and every one of those rows measures 1.00,
    # instruction for instruction and cycle for cycle. A row at 1.00 needs no entry, and one over the bar here would
    # be a transcription that stopped being one: `OVER`, with nothing to carry it.
    #
    # THE C ROWS ABOVE KEEP THEIR ENTRIES, as the HBL's always has beside its transcribed entry: each prices a C TWIN
    # no entry calls — what Tier 1 proves and nothing ships — and none of them moved. The two REAL-VECTOR rows of the
    # ACIA still run the ROM'S OWN chain under both columns (the captured machine's `$fc29fc` / `$fc2a0c` are left in
    # KBDVECS), so `acia_service.c` and `keyboard.c` are priced by their own rows below and not by those.

    # ---- THE ACIA INPUT CHAIN, reached through KBDVECS (BIOS wave 3) ----
    # Five rows, and they exist because the two above cannot price them: a row whose original and
    # recreate columns run the SAME ROM routines says nothing about our C. These enter each core at
    # its own address, and between them they carry (A), (L) and one more:
    #
    #   (M) A ROUTINE WHOSE ARGUMENTS ARE ALREADY IN REGISTERS. Nothing here is called by a C
    #       caller: the ACIA handler jumps through a KBDVECS slot, `acia_take_byte` falls into the
    #       scancode arm, and timer C's auto-repeat jumps into the key path — so every one of these
    #       is entered with its arguments in hand, the byte in D0 and the record in A0. Our C takes
    #       the same values as PARAMETERS, so the m68k ABI builds a frame the callee then reads back:
    #       two or three `move.l n(sp),Rn` where the ROM had them already. It is (A) with more than
    #       one argument, and on bodies this small it is most of the excess.
    ("midi_acia_service", "a byte"): (
        1.40, "(A) and (L): 322 -> 450 cycles at 22 instructions against 23. The body is a status "
              "read, a data read and ONE call through a KBDVECS slot, and `staged_call.h` tells GCC "
              "that call keeps to nothing — so GCC's own `movem.l` pair saves more of the file than "
              "the ROM's `movem.l d2/a0-a2`, at the same instruction count and 128 more cycles"),
    ("ikbd_acia_service", "a packet's last byte"): (
        1.75, "the same two over the arm that does the most — the descriptor read, the packet fill "
              "and the dispatch through the slot the descriptor names: 618 -> 1080 cycles, 47 "
              "instructions to 65. TWO calls rather than one (`acia_take_byte` and then the packet "
              "vector), so (L)'s save is paid twice, and (M) on top: `acia_take_byte(image, iorec, "
              "acia_base)` is a three-argument frame where the ROM's `bsr` had A0 and A1 in hand"),
    ("midi_queue_byte", "one byte into the ring"): (
        1.53, "(A) and (M) ALONE, which makes this the cleanest measurement of (M) in the table: no "
              "call, no chip, and a body that is six field accesses off one `lea` in the ROM. "
              "116 -> 178 cycles, 10 instructions to 14 — the image pointer and two register "
              "arguments, read back out of a frame the caller had to build"),
    ("kbd_scancode", "a key"): (
        1.61, "(A), (M) and one more: the ROM FALLS INTO `$fc2c42` where the C makes a CALL of it, "
              "so the key path's three arguments are pushed and read back a second time. 802 -> "
              "1288 cycles over the arm an ordinary letter takes — nine `cmpi.b`, the auto-repeat "
              "arming, and then the whole of the row below"),
    ("kbd_queue_key", "a key"): (
        1.85, "(A) and (M) over the three `Keytbl` reads and the ring put: the ROM indexes all of it "
              "off the A0 and D0 it was entered with, and every one of them is an argument load "
              "here. 520 -> 964 cycles, and it is the widest ratio of the five because its body is "
              "small enough — a table read and a four-byte store — for the marshalling to be a "
              "third of it"),

    # ---- the GEMDOS RAM-ONLY LEAVES (GEMDOS wave 1) ----
    ("gemdos_fsetdta", "gemdos_fsetdta"): (
        1.17, "(A)+(D), and nothing else: 132 -> 148 cycles is the image pointer loaded off the "
              "frame plus the ENTRY D0 the ROM never writes, which the C takes as a third argument "
              "and loads from the frame too. The ROM's whole body is "
              "`link a6,#-4 / move.l 8(a6),$20(a0)`"),

    # ---- the GEMDOS CHARACTER DEVICES (GEMDOS wave 1) ----
    # NO ENTRY, and that is the wave's own result rather than an omission. These fifteen leaves each
    # reach the BIOS, and the target build takes the ROM's own `trap #13` to do it
    # (`src/gemdos/console.c`), so both columns carry the trap, the BIOS dispatcher and the driver.
    # Every one of the 60-odd rows then lands between 0.60x and 1.01x — where the direct call they
    # used to make had put twenty-three of them over the bar, on mechanism (B) paid once per BIOS
    # call with no trap on our side to cover it. The entries that accepted those are deleted rather
    # than re-pinned: `test_no_pinned_ratio_is_stale` reds on an acceptance whose row has come back
    # under the bar, which is what caught them.

    # ---- the PROCESS group (GEMDOS wave 2) ----
    # ONE entry out of the wave's seventeen priced rows; everything else in the file-system and
    # process groups lands at or under 1.04. `gemdos_resync_clock` was accepted here at 1.18 on a
    # rationale that blamed the ledger — "two `movep`s and a loop become 42 calls" — which was true
    # of the calls and false about the excess: what cost the cycles was the two digit buffers kept
    # as IMAGE OFFSETS and swapped each pass, which made `image + offset` a per-digit recomputation
    # and `read_clock_digits` an out-of-line six-register call. Respelt as `uint8_t *`
    # (`src/gemdos/process.c`) the row measures 1.04 with the same reads in the same order, so the
    # acceptance is DELETED rather than re-pinned — `test_no_pinned_ratio_is_stale`'s own rule.
    ("gemdos_pexec", "a refused mode"): (
        1.79, "(A), at the size where a ratio is a poor instrument. The whole routine on this arm "
              "is two `tst.w 8(a6)` and a `moveq #-32,d0` — 104 cycles; our C is handed an image "
              "pointer and four arguments, and copies the three pointers into its own frame before "
              "the mode test because the file lookup's call must keep them alive — three hoisted "
              "`move.l` spills of about 84 cycles, which is about the whole excess of 82 (78 before "
              "the lookup existed; splitting the "
              "admitted modes into a function of their own measured WORSE, the sibling call "
              "reloading all four). The structural lever is (A)'s: a shipped build with the base "
              "fixed at 0. Priced AS SHIPPED (T→) since the loader's span clear became a `.S`; this "
              "arm reaches none of it, and measures the same 226 cycles on either blob."),

    # ---- the DISPATCHER's own arms (fs wave 3) ----
    # ONE entry. The device arm's short rows (one byte, a count of 0 or of 64 KB, `Fseek` on the console)
    # sit at 0.98-1.07 once the resolution and the device arm are one call (`src/gemdos/dispatch.c`); this
    # is the one arm with no body at all to amortise a call against.
    ("gemdos_dispatch_selector", "Cconws of an empty string redirected to a file"): (
        1.71, "the redirection table's `jmp (a0)` against a C call: the ROM reaches `Cconws`'s arm in one "
              "indexed jump and the empty string ends it at its first `tst.b`; ours pays the call into "
              "`character_call` (four arguments pushed, three registers saved), the compare chain its "
              "switch becomes under -fno-jump-tables, and `redirect_jump_d0`'s record arithmetic for the "
              "D0 this arm alone hands back — 538 -> 892 cycles, 39 instructions to 77. The same arm over "
              "three bytes measures 0.96"),
    # (N) (M)'s DUAL: A ROUTINE WHOSE ANSWER IS SEVERAL REGISTERS. A Line-A primitive answers in D0-D2/A0-A2
    #     and a C function returns one register, so the core returns D0 and writes the rest through a
    #     pointer (`src/vdi/linea.c`, `test/vdi.py`'s `declare_primitive`): one `movea.l 8(sp),a0` plus
    #     a store per register, where the ROM's `lea`s WERE the answer. Tier 1 compares every register;
    #     this column holds D0 and the cost. Its one example, $a000 (2.43: four `lea`/`move.l` against four
    #     stores through the pointer), ships as the ROM's own instructions (`src/vdi/entry.S`), and mechanism
    #     (T) carries its C row — so no entry here names it.

}

# ---- THE LEAF RULE — the rows where a ratio is the wrong instrument ------------------------------
#
# Mechanism (A) on a TRAP LEAF is the case a written acceptance serves worst. The whole excess is one
# `moveal %sp@(4),%a0` — 12 to 16 cycles, the same instruction on every one of them — and over a
# routine whose body is `move.l _drvbits,d0 / rts` that reads as 1.50x. Ten entries then said the
# same sentence ten times, each carrying a hand-copied ratio somebody has to re-pin the day the core
# moves, and a reader learned nothing from the sixth.
#
# WHAT THE MACHINE ACTUALLY PAYS is what the rule measures against instead. Nothing CALLS a BIOS
# leaf: a caller reaches it through `trap #13`, and the dispatcher's own cycles dwarf it. So
# Drvmap's +16 is 16 cycles on a whole `Bios(10)` call, not 16 on a 32-cycle fragment nobody ever
# executes alone — a few per cent rather than half again. The dispatcher's cost is READ from the
# rows this same table measures (`dispatch_cycles` below), never written down here: it is a
# measurement like every other number in this file.
#
# A row NAMED BELOW is then admitted when its excess is small BOTH ways — at most
# `LEAF_SLACK_CYCLES` absolutely, which is one pointer load and change and never a branch or a loop,
# and at most `LEAF_SLACK_FRACTION` of the dispatched call it is part of. A row that is not named is
# not eligible whatever it measures: the naming IS the claim that (A) is the whole of its excess,
# and only a reader of the two listings can make that claim.
#
# INTERRUPT-HANDLER ROWS ARE DELIBERATELY OUT OF IT. A handler is dispatched by the machine and pays
# no dispatcher, so there is no whole call for its excess to be a fraction of — every ISR row keeps
# its written entry above, and the rule refuses the largest of them (`isr_vbl / a frame with
# everything queued`, +282 cycles) on the absolute test alone. `test_tier3.py` pins both halves.
LEAF_SLACK_CYCLES = 40
LEAF_SLACK_FRACTION = 0.075

# The (A)-ONLY TRAP LEAVES: every row whose excess over the original is the image-pointer load and
# nothing else. Read off `make bench`'s own instruction counts (one instruction more on each) and
# the two listings, which is why this is a list of names rather than something derived.
IMAGE_POINTER_LEAVES = frozenset({
    ("bios_drvmap", "bios_drvmap"),         # +16 cycles: two instructions become three
    ("xbios_logbase", "xbios_logbase"),     # +16, the same two-become-three
    ("bios_tickcal", "bios_tickcal"),       # +14
    ("bios_kbshift", "read"),               # +26
    ("bios_kbshift", "write"),              # +34, the widest the rule admits
    ("xbios_bioskeys", "xbios_bioskeys"),   # +16
    ("bios_getmpb", "bios_getmpb"),         # +30
    ("xbios_dosound", "play"),              # +20
    ("xbios_dosound", "report only"),       # +20, the same load over the shorter arm
})
assert not IMAGE_POINTER_LEAVES & set(PERF_ACCEPTED), (
    "a row is both named as an (A)-only leaf and carries a written PERF_ACCEPTED entry; the two are "
    "alternatives — the entry would decide it first and the rule would never be asked")

# The image base a core is handed. ROM MODE, so it is 0 and a core's `be32(image + SYSVAR_HZ_200)`
# reads the machine's real `$4ba` (tools/recreate_kit/rom_bench.py, "THE MEMORY LAYOUT").
IMAGE = 0

# What `returns` a C signature declares, in the bytes of D0 `RomBench.measure` compares.
RETURNS_LONG = 4            # uint32_t
RETURNS_WORD = 2            # int16_t — an Alcyon `int`, whose callers read D0.w alone (`vdi/helpers.h`)
RETURNS_BYTE = 1            # uint8_t — GCC leaves the caller's high word alone; the ROM clears it
RETURNS_NOTHING = 0         # void


class FrameArg:
    """A C argument decoded out of the ARGUMENT FRAME the case itself poked.

    The ROM reads its arguments as words and longwords at `4(sp)`; our C takes them as C arguments.
    Both must be the same numbers, and the only way to be sure of that is to read ours out of the
    bytes the case staged for the ROM rather than to write them down a second time — a `device` typed
    here as 2 where the case poked 3 would measure a different branch and say nothing.
    """

    def __init__(self, offset, fmt):
        self.offset = offset
        self.fmt = fmt

    def of(self, frame):
        return struct.unpack_from(self.fmt, frame, self.offset)[0]


# Where an IN/OUT pointer argument's storage goes: a COPY of the case's argument frame, at the FLOOR
# of the oracle's stack band — the one part of that band neither side's frame and neither side's
# arguments reach.
#
# WHY IT CANNOT BE THE FRAME ITSELF, which is the first thing anyone would try. The m68k C ABI puts
# our arguments at 8(sp), 12(sp)… — the SAME words the ROM reads its own out of, because they are
# one caller's frame — so staging ours writes over the case's. `xbios_protobt` is the routine that
# makes that visible: Alcyon C rewrites `serial` and `executable` in the caller's frame, so the C
# signature takes pointers, and a pointer AT the frame would address the words our own arguments had
# just overwritten (measured: the serial reads back as the pointer value).
#
# So the storage is a copy, and the copy has to live in the band `harness.diff_spans()` DROPS. Our
# build writes its result there and the original writes its own into the frame, so the two
# write-backs are not compared — which is exactly the coverage a Tier 1 case has, where the battery
# reads the ORACLE's back out of its write ledger and the candidate's out of its own `ctypes` cell.
# What IS compared is everything the routine did to the image: for Protobt that is the whole boot
# sector. Neither the case staging band nor anything else a case "owns" will do, because all of it
# is compared image: the "random serial" row invents a serial, writes it through the pointer, and
# the original never writes that byte — so the second differential reds on our own write-back.
#
# WHY THE FLOOR OF THE BAND and not the headroom above `stack_top`, which is where this constant used
# to sit. The band closes at `emu.STACK_BAND_HI` = stack_top + SENTINEL_SLOT_BYTES +
# STACK_ARGS_BYTES, and our own call fills nearly all of that: Protobt's five C arguments reach
# stack_top + 0x18 of the 0x1c (`asm_twin.stage_stack_args`). Below `stack_top` the band is 0xf00
# deep and the deepest frame the kit calls legitimate is `emu.STACK_SCRATCH` (0x400), so the floor is
# 0xb00 clear of anything either side pushes.
POINTER_STORAGE = emu.STACK_GUARD_LO


class FrameAddress:
    """...and the ADDRESS of one of those slots, for an IN/OUT pointer argument.

    It points into `POINTER_STORAGE` — a copy of the case's frame, poked at the floor of the band
    the diff drops — rather than into the frame; that comment says why.
    """

    def __init__(self, offset):
        self.offset = offset

    def of(self, _frame):
        return POINTER_STORAGE + self.offset


class EntryRegister:
    """A C argument that is a REGISTER the case is entered with, named by the register.

    Two kinds of routine need one. A trap routine's no-driver arm hands back the D0 the dispatcher
    left, so the C takes it and returns it. And a routine TOS reaches through a RAM vector has no
    argument frame at all — its caller leaves the byte in D0 and the record in A0 (`acia_take_byte`
    into `midivec`, `kbd_queue_key` from either of its two callers) — so the C's parameters ARE
    those registers.

    Taken from the CASE's own input registers rather than re-typed, for `FrameArg`'s reason: the
    oracle is entered with them and our C is passed them, and the two must be one value.
    """

    def __init__(self, name):
        self.name = name

    def of(self, _frame):
        raise AssertionError(f"{self.name} is resolved from the case's registers, not its frame")


ENTRY_D0 = EntryRegister("d0")
ENTRY_A0 = EntryRegister("a0")
ENTRY_D5 = EntryRegister("d5")
ENTRY_A4 = EntryRegister("a4")


def arg_word(offset):
    """An unsigned argument WORD at `offset` bytes into the frame — a `uint16_t` parameter."""
    return FrameArg(offset, ">H")


def arg_signed_word(offset):
    """...and a SIGNED one, for an `int16_t` parameter. The distinction is the caller's: the m68k ABI
    widens a `short` argument to a 32-bit slot, and a C caller widens it the way its type says."""
    return FrameArg(offset, ">h")


def arg_long(offset):
    """...and an argument LONGWORD — a `uint32_t` parameter, or an address one."""
    return FrameArg(offset, ">I")


def arg_address(offset):
    """...and a POINTER to the slot itself, for an in/out parameter (see `FrameAddress`)."""
    return FrameAddress(offset)


Call = namedtuple("Call", "args returns")

# HOW OUR BUILD IS CALLED, one entry per ROM routine, keyed by the `include/addrs.h` name of its
# entry address. The C core's own symbol is that name lower-cased — `XBIOS_RANDOM` is
# `xbios_random` — so it is derived rather than typed beside it; a core that did not follow the
# convention would fail at `RomBench.entry`, naming every symbol the blob does hold.
#
# This is the one thing `VERIFIED_CASES` cannot carry, because it is a fact about the C signature
# and not about the ROM. Everything else — the entry, the input registers, the pokes, the declared
# chip and I/O bytes — comes from that list, and every argument VALUE is decoded from the frame the
# case poked (`FrameArg`), so there is no number here to disagree with it.
CALL = {
    "BIOS_BCONSTAT": Call((IMAGE, ENTRY_D0, arg_word(0)), RETURNS_LONG),
    "BIOS_BCONIN": Call((IMAGE, ENTRY_D0, arg_word(0)), RETURNS_LONG),
    # ...and the one character-device call with a SECOND argument word: the device and the
    # character, both read off the frame the case poked (`src/bios/bcon.c`).
    "BIOS_BCONOUT": Call((IMAGE, ENTRY_D0, arg_word(0), arg_word(2)), RETURNS_LONG),
    "BIOS_BCOSTAT": Call((IMAGE, ENTRY_D0, arg_word(0)), RETURNS_LONG),
    "BIOS_DRVMAP": Call((IMAGE,), RETURNS_LONG),
    # ...and its D0 is the TPA's length, which the `sub.l` leaves there (`src/bios/getmpb.c`).
    "BIOS_GETMPB": Call((IMAGE, arg_long(0)), RETURNS_LONG),
    "BIOS_KBSHIFT": Call((IMAGE, arg_word(0)), RETURNS_LONG),
    "BIOS_SETEXC": Call((IMAGE, arg_word(0), arg_long(2)), RETURNS_LONG),
    "BIOS_TICKCAL": Call((IMAGE,), RETURNS_LONG),
    # ...and the boot's OS header copy (boot B2): nothing in, nothing answered (`src/boot/sysvars.c`).
    "BOOT_OS_HEADER_TO_RAM": Call((IMAGE,), RETURNS_NOTHING),
    "XBIOS_BIOSKEYS": Call((IMAGE,), RETURNS_NOTHING),
    "XBIOS_CURSCONF": Call((IMAGE, ENTRY_D0, arg_word(0), arg_word(2)), RETURNS_LONG),
    # No image argument at all: this routine's whole effect is one declared I/O read (`getrez.c`).
    "XBIOS_GETREZ": Call((), RETURNS_BYTE),
    # ...and nor does this one — its arguments ARE the two words, and its effect is the chip.
    "XBIOS_GIACCESS": Call((arg_word(0), arg_word(2)), RETURNS_BYTE),
    "XBIOS_IOREC": Call((IMAGE, arg_word(0)), RETURNS_LONG),
    "XBIOS_KBRATE": Call((IMAGE, ENTRY_D0, arg_word(0), arg_word(2)), RETURNS_LONG),
    "XBIOS_KEYTBL": Call((IMAGE, arg_long(0), arg_long(4), arg_long(8)), RETURNS_LONG),
    "XBIOS_LOGBASE": Call((IMAGE,), RETURNS_LONG),
    "XBIOS_PROTOBT": Call((IMAGE, arg_long(0), arg_address(4), arg_signed_word(8), arg_address(10)),
                          RETURNS_NOTHING),
    "XBIOS_RANDOM": Call((IMAGE,), RETURNS_LONG),
    "XBIOS_SUPEXEC": Call((IMAGE, arg_long(0)), RETURNS_LONG),
    # ---- the XBIOS screen and sound leaves (BIOS wave 2) ----
    # No image argument: this one's whole input is the two shifter base registers (`physbase.c`).
    "XBIOS_PHYSBASE": Call((), RETURNS_LONG),
    "XBIOS_SETSCREEN": Call((IMAGE, ENTRY_D0, arg_long(0), arg_long(4), arg_word(8)),
                            RETURNS_LONG),
    "XBIOS_SETPALETTE": Call((IMAGE, ENTRY_D0, arg_long(0)), RETURNS_LONG),
    # ...nor does this one: one declared palette read, one ledgered store, and D0.
    "XBIOS_SETCOLOR": Call((ENTRY_D0, arg_word(0), arg_word(2)), RETURNS_LONG),
    # ...and these two reach the chip through `Giaccess` and the image not at all.
    "XBIOS_ONGIBIT": Call((ENTRY_D0, arg_word(0)), RETURNS_LONG),
    "XBIOS_OFFGIBIT": Call((ENTRY_D0, arg_word(0)), RETURNS_LONG),
    "XBIOS_DOSOUND": Call((IMAGE, arg_long(0)), RETURNS_LONG),
    "XBIOS_SETPRT": Call((IMAGE, ENTRY_D0, arg_word(0)), RETURNS_LONG),
    # ...and the one routine here that WAITS. Its argument list is ordinary; what is not is that its
    # case carries a SCHEDULE, without which neither side's loop would ever end (`Row.schedule`).
    "XBIOS_VSYNC": Call((IMAGE,), RETURNS_LONG),
    # ---- the MFP / timer / IKBD / serial leaves (BIOS wave 2) ----
    # No image argument: these two change a bit of an MFP register and touch memory not at all.
    # Their D0 is the MASKED channel, which the `andi.l #15` writes and the `movem.l (sp)+` restores
    # — not the argument, and not the caller's entry D0 (`src/xbios/mfp.c`).
    "XBIOS_JDISINT": Call((arg_word(0),), RETURNS_LONG),
    "XBIOS_JENABINT": Call((arg_word(0),), RETURNS_LONG),
    # ...and the two that DO reach the image: the vector slot at `$100 + channel * 4` is memory, so
    # the whole routine takes the image pointer where its two halves above do not.
    "XBIOS_MFPINT": Call((IMAGE, arg_word(0), arg_long(2)), RETURNS_LONG),
    "XBIOS_XBTIMER": Call((IMAGE, arg_word(0), arg_word(2), arg_word(4), arg_long(6)),
                          RETURNS_LONG),
    # ...and these two READ the image (the bytes to send) and write only an ACIA's data port.
    "XBIOS_IKBDWS": Call((IMAGE, arg_word(0), arg_long(2)), RETURNS_NOTHING),
    "XBIOS_MIDIWS": Call((IMAGE, arg_word(0), arg_long(2)), RETURNS_NOTHING),
    # A constant, and the smallest routine in this table: `move.l #$e12,d0 / rts`.
    "XBIOS_KBDVBASE": Call((), RETURNS_LONG),
    "XBIOS_INITMOUS": Call((IMAGE, arg_word(0), arg_long(2), arg_long(6)), RETURNS_LONG),
    # ...and this one takes the caller's whole ARGUMENT BLOCK, as the ROM does — six optional words
    # it reads off the frame. `arg_address(0)` is the copy of that frame at POINTER_STORAGE.
    "XBIOS_RSCONF": Call((IMAGE, arg_address(0)), RETURNS_LONG),
    # ---- the INTERRUPT HANDLERS (BIOS wave 2) ----
    # None takes an argument — nothing calls one, the machine dispatches it — and none returns a
    # result: what a handler owes the interrupted program is the memory and the chip it left, and
    # the registers it gives back (`isr.assert_registers_survived`).
    #
    # The HBL is the exception, and its argument is not one the ROM has: a C function has no
    # `2(sp)` to reach, so the ADDRESS of the exception frame is what the reconstruction takes, and
    # this is the frame `test/isr.py` puts its registered cases' at.
    "ISR_HBL": Call((IMAGE, isr.STAGED_FRAME), RETURNS_NOTHING),
    "ISR_VBL": Call((IMAGE,), RETURNS_NOTHING),
    "ISR_TIMER_C": Call((IMAGE,), RETURNS_NOTHING),
    "ISR_ACIA": Call((IMAGE,), RETURNS_NOTHING),
    # ---- the ACIA INPUT CHAIN, reached through KBDVECS (BIOS wave 3) ----
    # None returns anything and none reads an argument frame: each is entered by the routine above it
    # with the registers the ROM's own callers leave, and the C takes exactly those as parameters
    # (`include/bios/acia_packets.h`, `include/bios/keyboard.h`). The two service routines take only the image
    # — their chip and their IOREC are the three instructions that are all each entry is.
    "MIDI_ACIA_SERVICE": Call((IMAGE,), RETURNS_NOTHING),
    "IKBD_ACIA_SERVICE": Call((IMAGE,), RETURNS_NOTHING),
    # `midi_queue_byte(image, iorec, byte)` — A0 is the record and D0 the raw byte, which is the
    # published KBDVECS contract for a byte vector (`test/acia.py`).
    "MIDI_QUEUE_BYTE": Call((IMAGE, ENTRY_A0, ENTRY_D0), RETURNS_NOTHING),
    # ...and the keyboard's pair, whose order is the other way round: `(image, scancode, iorec)` with
    # the scancode in D0 and the IOREC in A0.
    "KBD_SCANCODE": Call((IMAGE, ENTRY_D0, ENTRY_A0), RETURNS_NOTHING),
    "KBD_QUEUE_KEY": Call((IMAGE, ENTRY_D0, ENTRY_A0), RETURNS_NOTHING),
    # ---- the GEMDOS trap entry, the dispatcher and the RAM-only leaves (GEMDOS wave 1) ----
    # A GEMDOS leaf reads its arguments out of the ARGUMENT LIST the dispatcher hands it rather than
    # off its own frame, so the two are the same words here as everywhere: `gemdos.ARGUMENTS_AT` is
    # where the case staged the caller's own, and `arg_word`/`arg_long` read the leaf's out of the
    # frame at `abi.FIRST_ARG` (`test/gemdos.py`, `argument_list`).
    "GEMDOS_SVERSION": Call((), RETURNS_LONG),
    "GEMDOS_UNIMPLEMENTED": Call((), RETURNS_LONG),
    "GEMDOS_FGETDTA": Call((IMAGE,), RETURNS_LONG),
    # ...and the one leaf that writes no result of its own: the ROM's `move.l 8(a6),$20(a0)` leaves
    # the caller's D0 where it was, so the C takes it and hands it back.
    "GEMDOS_FSETDTA": Call((IMAGE, ENTRY_D0, arg_long(0)), RETURNS_LONG),
    "GEMDOS_DGETDRV": Call((IMAGE,), RETURNS_LONG),
    # ...and the one leaf here that reaches the BIOS: on target it takes the ROM's own `trap #13`,
    # so both columns of its row carry the dispatcher and `Drvmap` (`src/gemdos/leaves.c`).
    "GEMDOS_DSETDRV": Call((IMAGE, arg_word(0)), RETURNS_LONG),
    "GEMDOS_TGETDATE": Call((IMAGE,), RETURNS_LONG),
    "GEMDOS_TGETTIME": Call((IMAGE,), RETURNS_LONG),
    "GEMDOS_TSETDATE": Call((IMAGE, arg_word(0)), RETURNS_LONG),
    "GEMDOS_TSETTIME": Call((IMAGE, arg_word(0)), RETURNS_LONG),
    # The dispatcher itself, and the SLICE past the termination record it arms. Both take the
    # caller's argument LIST — the function number word and the arguments under it — which is what
    # the trap entry's `lea 50(frame),a0` hands them.
    "GEMDOS_DISPATCH": Call((IMAGE, gemdos.ARGUMENTS_AT), RETURNS_LONG),
    "GEMDOS_DISPATCH_SELECTOR": Call((IMAGE, gemdos.ARGUMENTS_AT), RETURNS_LONG),
    # ...and its media-change recovery's two helpers. The second never reads its argument — it
    # compares against the A4 its caller left (`src/gemdos/dispatch.c`) — so the C takes that register.
    "GEMDOS_FREE_DND_TREE": Call((IMAGE, arg_long(0)), RETURNS_NOTHING),
    "GEMDOS_FREE_DRIVE_OFDS": Call((IMAGE, ENTRY_A4), RETURNS_NOTHING),
    # ---- the GEMDOS CHARACTER DEVICES (GEMDOS wave 1) ----
    # The DEVICE is not an argument to any of these: each leaf reads its own standard handle out of
    # the running process's basepage and adds three (`src/gemdos/console.c`). What IS an argument is
    # the character word or the buffer longword the caller pushed — and, for the two that can return
    # without any call writing D0, the caller's own D0 (`include/gemdos/console.h`).
    "GEMDOS_CCONIN": Call((IMAGE,), RETURNS_LONG),
    "GEMDOS_CRAWCIN": Call((IMAGE,), RETURNS_LONG),
    "GEMDOS_CNECIN": Call((IMAGE,), RETURNS_LONG),
    "GEMDOS_CAUXIN": Call((IMAGE,), RETURNS_LONG),
    "GEMDOS_CCONIS": Call((IMAGE,), RETURNS_LONG),
    "GEMDOS_CAUXIS": Call((IMAGE,), RETURNS_LONG),
    "GEMDOS_CCONOS": Call((IMAGE,), RETURNS_LONG),
    "GEMDOS_CPRNOS": Call((IMAGE,), RETURNS_LONG),
    "GEMDOS_CAUXOS": Call((IMAGE,), RETURNS_LONG),
    "GEMDOS_CCONOUT": Call((IMAGE, arg_word(0)), RETURNS_LONG),
    "GEMDOS_CAUXOUT": Call((IMAGE, arg_word(0)), RETURNS_LONG),
    "GEMDOS_CPRNOUT": Call((IMAGE, arg_word(0)), RETURNS_LONG),
    "GEMDOS_CRAWIO": Call((IMAGE, arg_word(0)), RETURNS_LONG),
    # ...and the two with a POINTER argument, which also take `entry_d0`: `Cconws` over an empty
    # string hands back the sign-extended standard handle in D0's low word over the caller's high
    # half, and `Cconrs` writes only the low word on every path.
    "GEMDOS_CCONWS": Call((IMAGE, ENTRY_D0, arg_long(0)), RETURNS_LONG),
    "GEMDOS_CCONRS": Call((IMAGE, ENTRY_D0, arg_long(0)), RETURNS_LONG),
    # ---- the MEMORY MANAGER (GEMDOS wave 1) ----
    # The three trap leaves take the caller's own argument frame; the five under them are called by
    # name, with the arguments GEMDOS's own C left on the stack (`src/gemdos/memory.c`). `Mshrink`'s
    # frame is the odd one: a reserved zero word the ROM never reads, then the block and the length.
    "GEMDOS_POOL_ARENA_ALLOC": Call((IMAGE, arg_word(0)), RETURNS_LONG),
    "GEMDOS_POOL_GET": Call((IMAGE, arg_word(0)), RETURNS_LONG),
    "GEMDOS_POOL_FREE": Call((IMAGE, arg_long(0)), RETURNS_NOTHING),
    "GEMDOS_MD_ALLOC": Call((IMAGE, arg_long(0), arg_long(4)), RETURNS_LONG),
    "GEMDOS_MD_FREE_INSERT": Call((IMAGE, arg_long(0), arg_long(4)), RETURNS_NOTHING),
    "GEMDOS_MALLOC": Call((IMAGE, arg_long(0)), RETURNS_LONG),
    "GEMDOS_MFREE": Call((IMAGE, arg_long(0)), RETURNS_LONG),
    "GEMDOS_MSHRINK": Call((IMAGE, arg_long(2), arg_long(6)), RETURNS_LONG),
    # ---- the FILE SYSTEM (GEMDOS wave 2) ----
    # The two name-layer leaves and the matcher take the CALLER'S OWN D0 as well as their argument,
    # for mechanism (D)'s reason: each writes only part of the register and hands the rest back, so
    # a `uint16_t` core would agree with a reconstruction that had cleared a half the ROM preserves
    # (`src/gemdos/fs_name.c`). The first two touch the image not at all.
    "GEMDOS_FS_TOUPPER": Call((ENTRY_D0, arg_word(0)), RETURNS_LONG),
    "GEMDOS_FS_LOG2": Call((ENTRY_D0, arg_word(0)), RETURNS_LONG),
    "GEMDOS_CLUSTER_RECORD": Call((IMAGE, arg_word(0), arg_long(2)), RETURNS_LONG),
    "GEMDOS_NAME_MATCH": Call((ENTRY_D0, IMAGE, arg_long(0), arg_long(4)), RETURNS_LONG),
    "GEMDOS_BUILD_FCB_NAME": Call((IMAGE, arg_long(0), arg_long(4)), RETURNS_NOTHING),
    # ...and the three that reach the disk, each through the ROM's own `trap #13` on target
    # (`src/gemdos/fs_disk.c`): the case stages the driver the vectors name, so both columns run it.
    #
    # THEIR ~1.00 IS A RATIO OF THE WHOLE CALL AND NOT OF THE CORE, and it is worth saying where the
    # rows are. The staged `hdv_rw` stub copies 512 bytes at 22 cycles a byte, so ~11k of each of
    # these ~13k columns is the same driver on both shores; the core's own share is ~1-2k, and a
    # change to it moves the printed ratio by a fraction of what it moved the core by. NETTING THE
    # STUB OUT is the fix and is PARKED (`recreate/STATUS.md`): it wants a per-row `staged_entry`
    # measured from a zero-count `Rwabs`, which is a bench change rather than a case one.
    "GEMDOS_BUFFER_FLUSH": Call((IMAGE, arg_long(0)), RETURNS_NOTHING),
    "GEMDOS_RWABS_DATA": Call((IMAGE, arg_word(0), arg_word(2), arg_word(4), arg_long(6),
                               arg_long(10)), RETURNS_NOTHING),
    "GEMDOS_BUFFER_GET": Call((IMAGE, arg_word(0), arg_long(2), arg_word(6)), RETURNS_LONG),
    # ---- the FILE SYSTEM (GEMDOS fs wave 3) ----
    # The three byte copies: one C loop, each entry taking its ROM frame's (n.w, a.l, b.l) in order
    # (`src/gemdos/fs_copy.c`).
    "GEMDOS_COPY_OUT": Call((IMAGE, arg_word(0), arg_long(2), arg_long(6)), RETURNS_NOTHING),
    "GEMDOS_COPY_IN": Call((IMAGE, arg_word(0), arg_long(2), arg_long(6)), RETURNS_NOTHING),
    "GEMDOS_BCOPY": Call((IMAGE, arg_word(0), arg_long(2), arg_long(6)), RETURNS_NOTHING),
    "OS_SWAP_WORD": Call((IMAGE, arg_long(0)), RETURNS_NOTHING),
    "OS_SWAP_LONG": Call((IMAGE, arg_long(0)), RETURNS_NOTHING),
    # ...and the record layer (`src/gemdos/fs_records.c`). `fcb_name_eq` takes the caller's D0 for
    # `$fc5c9a`'s reason: its miss clears only the low word.
    "GEMDOS_FCB_NAME_EQ": Call((ENTRY_D0, IMAGE, arg_long(0), arg_long(4)), RETURNS_LONG),
    "GEMDOS_FCB_TO_TEXT": Call((IMAGE, arg_long(0), arg_long(4)), RETURNS_LONG),
    "GEMDOS_DND_PATH": Call((IMAGE, arg_long(0), arg_long(4)), RETURNS_LONG),
    "GEMDOS_FILL_DTA": Call((IMAGE, arg_long(0), arg_long(4)), RETURNS_NOTHING),
    "GEMDOS_OFD_NEW": Call((IMAGE, arg_long(0)), RETURNS_LONG),
    "GEMDOS_DND_NEW": Call((IMAGE, arg_long(0), arg_long(4)), RETURNS_LONG),
    "GEMDOS_OFD_OPEN": Call((IMAGE, arg_long(0), arg_long(4), arg_signed_word(8), arg_word(10)),
                            RETURNS_LONG),
    "GEMDOS_HANDLE_ALLOC": Call((IMAGE, arg_long(0), arg_long(4), arg_word(8)), RETURNS_LONG),
    "GEMDOS_DIR_ZERO_CLUSTER": Call((IMAGE, arg_long(0)), RETURNS_LONG),
    # ...and the drive and path layer (`src/gemdos/fs_drive.c`). A drive is a
    # SIGNED word everywhere in it (`movea.w` before every table index). `open_drive` reaches BIOS
    # `Getbpb` for a drive not yet logged in, through the ROM's own `trap #13` on target; the three
    # string routines take the caller's D0 for `$fc5c9a`'s reason.
    "GEMDOS_DMD_ALLOC": Call((IMAGE, arg_signed_word(0)), RETURNS_LONG),
    "GEMDOS_DMD_BUILD": Call((IMAGE, arg_long(0), arg_signed_word(4)), RETURNS_LONG),
    "GEMDOS_OPEN_DRIVE": Call((IMAGE, arg_signed_word(0)), RETURNS_LONG),
    "GEMDOS_PATH_START": Call((IMAGE, arg_long(0)), RETURNS_LONG),
    "GEMDOS_DOT_NAME": Call((ENTRY_D0, IMAGE, arg_long(0), arg_word(4)), RETURNS_LONG),
    "GEMDOS_SPLIT_PATH": Call((ENTRY_D0, IMAGE, arg_long(0), arg_long(4), arg_word(8)), RETURNS_LONG),
    "GEMDOS_STRNEQ": Call((ENTRY_D0, IMAGE, arg_word(0), arg_long(2), arg_long(6)), RETURNS_LONG),
    # ...and the I/O engine (`src/gemdos/fs_io.c`). `fat_get` takes the caller's D0
    # for `$fc5c9a`'s reason — its negative-cluster arm writes only the low word — and `ofd_xfer` its
    # copy routine as the ROM ADDRESS the frame holds, which the core maps to its reconstruction.
    # `advance` and `fat_set` leave only an incidental D0 no caller reads, so they are `void`.
    "GEMDOS_SPLIT_SHIFT": Call((IMAGE, arg_long(0), arg_long(4), arg_word(8)), RETURNS_LONG),
    "GEMDOS_OFD_ADVANCE": Call((IMAGE, arg_long(0), arg_long(4), arg_word(8)), RETURNS_NOTHING),
    "GEMDOS_OFD_SEEK": Call((IMAGE, arg_long(0), arg_long(4)), RETURNS_LONG),
    "GEMDOS_FAT_GET": Call((ENTRY_D0, IMAGE, arg_word(0), arg_long(2)), RETURNS_LONG),
    "GEMDOS_FAT_SET": Call((IMAGE, arg_word(0), arg_word(2), arg_long(4)), RETURNS_NOTHING),
    "GEMDOS_NEXT_CLUSTER": Call((IMAGE, arg_long(0), arg_word(4)), RETURNS_LONG),
    "GEMDOS_OFD_XFER": Call((IMAGE, arg_word(0), arg_long(2), arg_long(6), arg_long(10),
                             arg_long(14)), RETURNS_LONG),
    "GEMDOS_OFD_READ": Call((IMAGE, arg_long(0), arg_long(4), arg_long(8)), RETURNS_LONG),
    "GEMDOS_OFD_WRITE": Call((IMAGE, arg_long(0), arg_long(4), arg_long(8)), RETURNS_LONG),
    # The three leaves: `Fseek`'s frame is the offset longword first and the handle third.
    "GEMDOS_FREAD": Call((IMAGE, arg_signed_word(0), arg_long(2), arg_long(6)), RETURNS_LONG),
    "GEMDOS_FWRITE": Call((IMAGE, arg_signed_word(0), arg_long(2), arg_long(6)), RETURNS_LONG),
    "GEMDOS_FSEEK": Call((IMAGE, arg_long(0), arg_signed_word(4), arg_word(6)), RETURNS_LONG),
    # ...and the fs DIRECTORY layer (`src/gemdos/fs_dir.c`). The search's position and the walk's
    # tail are C POINTERS (`include/gemdos/fs_dir.h`): the frame's longword is the address, which in
    # ROM mode our build reaches directly, so it stores where the original does.
    "GEMDOS_DIR_SEARCH": Call((IMAGE, arg_long(0), arg_long(4), arg_word(8), arg_long(10)), RETURNS_LONG),
    "GEMDOS_FIND_DIR": Call((IMAGE, arg_long(0), arg_long(4), arg_word(8)), RETURNS_LONG),
    "GEMDOS_FSNEXT": Call((IMAGE,), RETURNS_LONG),
    # ...and the fs FILE layer (`src/gemdos/fs_file.c`) and the two leaves over a drive
    # (`src/gemdos/fs_leaves.c`). A handle and a drive are SIGNED words, as everywhere in GEMDOS.
    "GEMDOS_OFD_CLOSE": Call((IMAGE, arg_long(0), arg_word(4)), RETURNS_LONG),
    "GEMDOS_DELETE_ENTRY": Call((IMAGE, arg_long(0), arg_long(4), arg_long(8)), RETURNS_LONG),
    "GEMDOS_FDATIME": Call((IMAGE, arg_long(0), arg_signed_word(4), arg_word(6)), RETURNS_LONG),
    "GEMDOS_DFREE": Call((IMAGE, arg_long(0), arg_signed_word(4)), RETURNS_LONG),
    "GEMDOS_DGETPATH": Call((IMAGE, arg_long(0), arg_signed_word(4)), RETURNS_LONG),
    # ...and the NAME leaves (`src/gemdos/fs_open.c`): a path, then an attribute, mode or flag WORD.
    "GEMDOS_SFIRST": Call((IMAGE, arg_long(0), arg_word(4), arg_long(6)), RETURNS_LONG),
    "GEMDOS_FSFIRST": Call((IMAGE, arg_long(0), arg_word(4)), RETURNS_LONG),
    "GEMDOS_DSETPATH": Call((IMAGE, arg_long(0)), RETURNS_LONG),
    "GEMDOS_OPEN": Call((IMAGE, arg_long(0), arg_word(4)), RETURNS_LONG),
    "GEMDOS_FOPEN": Call((IMAGE, arg_long(0), arg_word(4)), RETURNS_LONG),
    "GEMDOS_FATTRIB": Call((IMAGE, arg_long(0), arg_word(4), arg_word(6)), RETURNS_LONG),
    "GEMDOS_FDELETE": Call((IMAGE, arg_long(0)), RETURNS_LONG),
    # ...and the CREATE layer (`src/gemdos/fs_create.c`): a path, and create's attribute WORD.
    "GEMDOS_CREATE": Call((IMAGE, arg_long(0), arg_word(4)), RETURNS_LONG),
    "GEMDOS_FCREATE": Call((IMAGE, arg_long(0), arg_word(4)), RETURNS_LONG),
    "GEMDOS_DDELETE": Call((IMAGE, arg_long(0)), RETURNS_LONG),
    "GEMDOS_DCREATE": Call((IMAGE, arg_long(0)), RETURNS_LONG),
    # ...and `Frename` (`src/gemdos/fs_rename.c`): the ABI's unused word, then the two paths.
    "GEMDOS_FRENAME": Call((IMAGE, arg_word(0), arg_long(2), arg_long(6)), RETURNS_LONG),
    # ---- the PROCESS group and the HANDLE machinery (GEMDOS wave 2) ----
    # A handle is SIGNED everywhere in this group — the bound `Fforce` applies is `bge`/`ble` over
    # -1..5 — so its argument words are `arg_signed_word` and its C parameters are `int16_t`
    # (`src/gemdos/handles.c`).
    "GEMDOS_FFORCE": Call((IMAGE, arg_signed_word(0), arg_signed_word(2)), RETURNS_LONG),
    "GEMDOS_FORCE_HANDLE": Call((IMAGE, arg_signed_word(0), arg_signed_word(2), arg_long(4)),
                                RETURNS_LONG),
    "GEMDOS_FDUP": Call((IMAGE, arg_signed_word(0)), RETURNS_LONG),
    "GEMDOS_FCLOSE": Call((IMAGE, arg_signed_word(0)), RETURNS_LONG),
    "GEMDOS_RELEASE_PROCESS": Call((IMAGE, arg_long(0)), RETURNS_NOTHING),
    # ...and the one routine here whose whole input is a chip: the Mega ST's battery clock, read
    # through the declared I/O map with the register written back (`src/gemdos/process.c`).
    "GEMDOS_RESYNC_CLOCK": Call((IMAGE,), RETURNS_NOTHING),
    "GEMDOS_INHERIT_CURDIR": Call((IMAGE, arg_signed_word(0), arg_signed_word(2), arg_long(4)),
                                  RETURNS_NOTHING),
    # `Pexec`'s own frame is the dispatcher's widest class: a mode WORD and three longwords. The
    # slice past the termination record takes the same four, because it is the same frame one
    # routine along (`test/gemdos_process.py`, `pexec_args`).
    "GEMDOS_PEXEC": Call((IMAGE, arg_word(0), arg_long(2), arg_long(6), arg_long(10)),
                         RETURNS_LONG),
    "GEMDOS_PEXEC_CREATE": Call((IMAGE, arg_word(0), arg_long(2), arg_long(6), arg_long(10)),
                                RETURNS_LONG),
    # ...and its loader, whose `Fopen` mode is the high half of the D5 it runs with — an ENTRY REGISTER
    # the case declares, which our core takes as its last argument (`src/gemdos/pexec_load.c`).
    "GEMDOS_PEXEC_LOAD": Call((IMAGE, arg_long(0), arg_long(4), ENTRY_D5), RETURNS_LONG),
}

# Cases this file adds to the verified set, in `VERIFIED_CASES`' own shape.
#
# ONE, AND IT IS THE CASE TIER 3 EXISTS FOR. `test_xbios_supexec.py`'s module docstring says which of
# its claims the differential cannot make: that the routine the caller named sees the CALLER'S OWN
# STACK with nothing pushed over it — the difference between the ROM's `jmp (a0)` and a `jsr`. Off
# target the core reaches the staged routine through a host hook that has no 68000 stack to look at,
# so the claim is the oracle's alone there. Here the target build's body IS the `jmp`, and the stub
# reads the longword at (sp): the ORIGINAL's stub finds the sentinel return address `emu.run` planted
# for Supexec itself, and ours finds the one `run_bench` planted — the same address, and a DIFFERENT
# one the moment either side builds a frame. The stub is assembled by the battery's own helpers, so
# the two halves of this file's one extra case are still nobody's second spelling.
EXTRA_CASES = (
    ("xbios_supexec, the routine sees the caller's own (sp)", addrs.XBIOS_SUPEXEC, {"a5": 0},
     {abi.FIRST_ARG: struct.pack(">I", supexec.STUB_AT),
      supexec.STUB_AT: supexec.read_long_from_stack_into_d0() + supexec.RTS}, None, None, ()),
)

# One measured row. `entry`/`regs`/`pokes`/`psg_seed`/`io_seed` are the ORACLE's case, exactly as
# `harness.differential` takes it; `symbol`/`args` are how our build is called; `returns` is the
# width in bytes the C signature declares for its result (see `RomBench.measure`).
# `transcription` says WHICH RELATION the row is measured through: a C core is held to its return
# value and the callee-saved file, an m68k transcription to the whole register file it leaves. It
# defaults to False, so every C row above reads exactly as it did.
# `address` is the ROM address the row is ABOUT, when that is not where the case is entered — a
# transcription's case enters at the caller it staged, and STATUS.md's ledger is keyed by the
# routine's own $fcxxxx address.
# `staged_entry` is the `(instructions, cycles)` the ORIGINAL's column spends GETTING to the routine
# rather than inside it, and which our build never pays: an interrupt handler's case is reached
# through a two-instruction trampoline, because nothing CALLS a handler. `RomBench.measure` takes it
# off the original's column so the ratio is about the handler; the number is `isr.STAGED_ENTRY_COST`,
# MEASURED by `test_bios_hbl.py::test_the_staged_entry_costs_what_tier_3_takes_off_the_original`
# rather than declared, and it is `(0, 0)` for every row entered at its own address.
# `shared_entry` is the opposite subtraction and comes off BOTH columns: what both sides spend on
# the staged CALLER a transcription can only be entered through (`test/trap.py`'s `caller_cost`,
# measured by `test_bios_trap.py`). It is `(0, 0)` for every row that is entered at its own address.
# `schedule` is the case's own, straight out of `VERIFIED_CASES`: the stores an external agent makes
# while the run is in flight, which is what makes a routine that BUSY-WAITS measurable at all (Phase
# 8). It is `()` for every row but `Vsync`'s, and `RomBench.measure` hands the identical list to both
# doors — which is why those entries are READ-triggered (`test_xbios_vsync.blank_after`).
# `dropped` is the case's own `((lo, hi, why), ...)` (`case.tier3_dropped()`, every component's): the spans its image compare leaves
# out, each vetted by `RomBench` and printed under the row. `()` for every row but a few whose C parks a return
# address the ROM parks its own in; the battery's own differential still compares those bytes.
# `delivered` is the case's own `{door call: (found, wrote)}` (`test_boot_snapshot.delivered_of`): the interrupts a row
# is TAKEN THROUGH, laid at the entry of the same door call on every run of it — both sides (the ARRIVALS rule). `{}` for every other.
# A ROW THAT SWITCHES carries an `aes_event.Switches` there instead (its interrupts laid at the dispatcher's idles, its
# door-call deliveries inside it): read through `aes_event.switching` / `at_door_calls`, never indexed as it is.
# `slice` is the case's own `aes_event.Slice` (`aes_event.SLICED_ROWS`): the part of a long session the row is PRICED
# on — its run between two arrivals both sides make (THE DOOR'S SLICES, below). None for every other row.
# `registered` is the name the row's case is REGISTERED under (`test_boot_snapshot.VERIFIED_CASES`, and for a row taken
# through interrupts `aes_event.INTERRUPTED_ROWS`): what its session is found by (`session_of`). `case` is that name
# TRIMMED for the table (`_case_label`), which no registry is keyed by. None for a row no `VERIFIED_CASES` entry makes.
Row = namedtuple("Row", "function case entry symbol args regs pokes psg_seed io_seed returns "
                        "transcription address staged_entry shared_entry schedule dropped delivered slice registered",
                 defaults=(False, None, (0, 0), (0, 0), (), (), {}, None, None))


# THE THIRD RELATION: a routine NOTHING DISPATCHES BY NUMBER, so neither table below names it and
# neither would price it. Two kinds, and both need the same thing — a name and a role, because there
# is no function number for the column to carry:
#
#   * a routine TOS reaches through a RAM VECTOR. The ACIA handler jumps through a KBDVECS slot, and
#     the two keyboard routines are fallen into by `acia_take_byte` and jumped into by timer C's
#     auto-repeat. Without a row of their own they would be priced ONLY inside `isr_acia, real
#     vectors`, where both columns run the ROM's own chain: the cross-compiled `isr_acia` jumps
#     through KBDVECS exactly as the ROM does, so those rows never enter our C at all.
#   * a GEMDOS routine the OS's own C calls BY NAME — the allocator core, the record pool under it,
#     the dispatcher and the undefined-selector stub, which is reached by a table RECORD rather than
#     by a number.
#
# Each is named by its `addrs.h` constant — also the C core's symbol lower-cased, exactly as the
# dispatch-table relations' are — and mapped to what it IS, for the label: the SLOT it is installed
# in, the caller that falls into it, or what the routine does. The address map below is DERIVED from
# this one, so a routine cannot be priced without a label or labelled without being priced.
UNNUMBERED_ROUTINE_ROLES = {
    "MIDI_ACIA_SERVICE": "KBDVECS midisys",
    "IKBD_ACIA_SERVICE": "KBDVECS ikbdsys",
    "MIDI_QUEUE_BYTE": "KBDVECS midivec",
    "KBD_SCANCODE": "IKBD scancode arm",
    "KBD_QUEUE_KEY": "IKBD key into the ring",
    "GEMDOS_POOL_ARENA_ALLOC": "GEMDOS pool arena",
    "GEMDOS_POOL_GET": "GEMDOS pool record",
    "GEMDOS_POOL_FREE": "GEMDOS pool release",
    "GEMDOS_MD_ALLOC": "GEMDOS allocator core",
    "GEMDOS_MD_FREE_INSERT": "GEMDOS free-list insert",
    "GEMDOS_DISPATCH": "GEMDOS dispatcher",
    "GEMDOS_DISPATCH_SELECTOR": "GEMDOS dispatcher, past the record",
    "GEMDOS_FREE_DND_TREE": "GEMDOS DND tree release",
    "GEMDOS_FREE_DRIVE_OFDS": "GEMDOS drive's OFDs release",
    "GEMDOS_UNIMPLEMENTED": "GEMDOS undefined selector",
    # ...and GEMDOS wave 2's, which are the same kind: the file system's eight cores and the process
    # group's five, all of them called BY NAME out of GEMDOS's own C.
    "GEMDOS_FS_TOUPPER": "GEMDOS upper case",
    "GEMDOS_FS_LOG2": "GEMDOS log2",
    "GEMDOS_CLUSTER_RECORD": "GEMDOS cluster -> record",
    "GEMDOS_NAME_MATCH": "GEMDOS 8.3 name match",
    "GEMDOS_BUILD_FCB_NAME": "GEMDOS 8.3 name build",
    "GEMDOS_BUFFER_FLUSH": "GEMDOS buffer flush",
    "GEMDOS_RWABS_DATA": "GEMDOS data transfer",
    "GEMDOS_BUFFER_GET": "GEMDOS buffer cache",
    "GEMDOS_RELEASE_PROCESS": "GEMDOS process release",
    "GEMDOS_FORCE_HANDLE": "GEMDOS Fforce body",
    "GEMDOS_INHERIT_CURDIR": "GEMDOS curdir inherit",
    "GEMDOS_RESYNC_CLOCK": "GEMDOS clock resync",
    "GEMDOS_PEXEC_CREATE": "GEMDOS Pexec, past the record",
    "GEMDOS_PEXEC_LOAD": "GEMDOS Pexec loader",
    # ...fs wave 3's drive and path layer (`src/gemdos/fs_drive.c`).
    "GEMDOS_DMD_ALLOC": "GEMDOS drive records",
    "GEMDOS_DMD_BUILD": "GEMDOS BPB -> DMD",
    "GEMDOS_OPEN_DRIVE": "GEMDOS drive log-in",
    "GEMDOS_PATH_START": "GEMDOS path start",
    "GEMDOS_DOT_NAME": "GEMDOS . / .. test",
    "GEMDOS_SPLIT_PATH": "GEMDOS path component",
    "GEMDOS_STRNEQ": "GEMDOS strneq",
    # ...its I/O engine (`src/gemdos/fs_io.c`; the three leaves over it are dispatched by number).
    "GEMDOS_SPLIT_SHIFT": "GEMDOS split shift",
    "GEMDOS_OFD_ADVANCE": "GEMDOS OFD advance",
    "GEMDOS_OFD_SEEK": "GEMDOS OFD seek",
    "GEMDOS_FAT_GET": "GEMDOS FAT entry read",
    "GEMDOS_FAT_SET": "GEMDOS FAT entry write",
    "GEMDOS_NEXT_CLUSTER": "GEMDOS next cluster",
    "GEMDOS_OFD_XFER": "GEMDOS OFD transfer",
    "GEMDOS_OFD_READ": "GEMDOS OFD read",
    "GEMDOS_OFD_WRITE": "GEMDOS OFD write",
    # ...and its byte copies and record layer (`src/gemdos/fs_copy.c`, `src/gemdos/fs_records.c`).
    "GEMDOS_COPY_OUT": "GEMDOS copy, cache -> user",
    "GEMDOS_COPY_IN": "GEMDOS copy, user -> cache",
    "GEMDOS_BCOPY": "GEMDOS bcopy",
    "OS_SWAP_WORD": "OS byte swap, word",
    "OS_SWAP_LONG": "OS byte swap, long",
    "GEMDOS_FCB_NAME_EQ": "GEMDOS FCB name equality",
    "GEMDOS_FCB_TO_TEXT": "GEMDOS FCB name -> text",
    "GEMDOS_DND_PATH": "GEMDOS directory path",
    "GEMDOS_FILL_DTA": "GEMDOS DTA fill",
    "GEMDOS_OFD_NEW": "GEMDOS directory OFD",
    "GEMDOS_DND_NEW": "GEMDOS child DND",
    "GEMDOS_OFD_OPEN": "GEMDOS file OFD open",
    "GEMDOS_HANDLE_ALLOC": "GEMDOS handle allocation",
    "GEMDOS_DIR_ZERO_CLUSTER": "GEMDOS directory cluster zero",
    # ...and the fs DIRECTORY layer (`src/gemdos/fs_dir.c`; `Fsnext` is dispatched by number).
    "GEMDOS_DIR_SEARCH": "GEMDOS directory search",
    "GEMDOS_FIND_DIR": "GEMDOS path walk",
    # ...and the fs FILE layer (`src/gemdos/fs_file.c`; `Fdatime`, and `fs_leaves.c`'s `Dfree` and `Dgetpath`, by number).
    "GEMDOS_OFD_CLOSE": "GEMDOS OFD close",
    "GEMDOS_DELETE_ENTRY": "GEMDOS directory entry delete",
    # ...and the NAME leaves (`src/gemdos/fs_open.c`; the five leaves over these two are dispatched by number).
    "GEMDOS_SFIRST": "GEMDOS first search",
    "GEMDOS_OPEN": "GEMDOS open",
    # ...and the CREATE layer (`src/gemdos/fs_create.c`; Fcreate, Ddelete and Dcreate are dispatched by number).
    "GEMDOS_CREATE": "GEMDOS create",
    # ...and the boot's own (boot B2, `src/boot/sysvars.c`), called by `bsr` out of the boot's span.
    "BOOT_OS_HEADER_TO_RAM": "BOOT OS header to RAM",
}

# ---- the VDI's, DERIVED rather than listed, so a band adds one `addrs.h` pair and no line here ----
# A VDI FUNCTION (`VDI_ROM_<FN>` with an `_OPCODE` sibling — `addrs.h`'s convention) takes nothing and
# answers only through memory: its arguments are the arrays the Line-A pointers name, which the case
# staged as image. A LINE-A PRIMITIVE is called as `test/vdi.py`'s `declare_primitive` says — its C
# arguments are the registers named there, and it is priced on D0: `RomBench.measure` compares D0 at the
# signature's width, and a C function cannot leave A0-A2 as a 68000 routine does — so a primitive that
# answers in SEVERAL registers returns D0 and writes the rest through a last pointer, which this column
# hands `POINTER_STORAGE` (the dropped band's floor, see above). Those other registers are Tier 1's to
# compare, register by register (`vdi._run_primitive_at`); this column prices the cost and holds D0.
VDI_FUNCTIONS = sorted(name for name in dir(addrs)
                       if name.startswith(routines.VDI_PREFIX) and hasattr(addrs, name + "_OPCODE"))
CALL.update({name: Call((IMAGE,), RETURNS_NOTHING) for name in VDI_FUNCTIONS})
CALL.update({name: Call((IMAGE, *(EntryRegister(register) for register in contract.arguments),
                         *((POINTER_STORAGE,) if len(contract.results) > 1 else ())),
                        RETURNS_LONG if "d0" in contract.results else RETURNS_NOTHING)
             for name, contract in vdi.PRIMITIVES.items()})
# ...and the VDI's C HELPERS the attribute setters share, entered by `jsr` over an Alcyon frame rather
# than by opcode (`src/vdi/attributes.c`): `VDI_ROM_<HELPER>` in `addrs.h`, core `vdi_<helper>`.
CALL.update({"VDI_ROM_ST_FL_PTR": Call((IMAGE,), RETURNS_NOTHING),
             "VDI_ROM_ARB_CORNER": Call((IMAGE, arg_long(0), arg_word(4)), RETURNS_NOTHING)})
# ...and the ENTRIES (`src/vdi/entry.c`): the dispatcher, a VDI function's shape less the opcode; and `trap #2`'s
# entry, D1 the parameter block, answering the WORD VDI_RESULT (the high half of D0 is the dispatched function's).
CALL.update({"VDI_ROM_DISPATCH": Call((IMAGE,), RETURNS_NOTHING),
             "VDI_ROM_ENTRY": Call((IMAGE, EntryRegister("d1")), RETURNS_WORD)})
# ...and every ALCYON call (`vdi.declare_alcyon`: the pure helpers of `src/vdi/helpers.c`, the polygon and
# contour-fill layer of `src/vdi/fill.c`): WORD arguments decoded out of the frame the case poked and an
# `int` answer in D0.w. DERIVED from the one statement of each core's C signature: the image where the core
# takes it, and every other argument read out of the frame at the offset the widths before it add up to.
# (The register routines among the helpers are `declare_primitive`s above.)
_FRAME_DECODERS = {vdi.WORD_ARG: arg_signed_word, vdi.LONG_ARG: arg_long}
# The answer widths are the differential's own set (`aes.RESULT_WIDTHS`, its keys `test_tier3.py` pins equal to these).
_ALCYON_RETURNS = {ctypes.c_uint16: RETURNS_WORD, ctypes.c_uint32: RETURNS_LONG, None: RETURNS_NOTHING}


def _alcyon_call(signature):
    """The `Call` of an Alcyon routine out of its `vdi.Alcyon` signature."""
    args, offset = [], 0
    for argtype in signature.argtypes:
        if argtype is vdi.IMAGE_ARG:
            args.append(IMAGE)
            continue
        args.append(_FRAME_DECODERS[argtype](offset))
        offset += vdi.ARG_BYTES[argtype]
    return Call(tuple(args), _ALCYON_RETURNS[signature.restype])


# ...less the ones whose C takes an argument no frame carries (`vdi.declare_alcyon`'s `host_arguments`: gemdos_call's
# return site), which no frame could decode — their C rows are unpriced (`test_vdi_helpers_gemdos.py`).
CALL.update({name: _alcyon_call(signature) for name, signature in vdi.ALCYON.items() if not signature.host_arguments})
# ...and THE DISPATCHER'S ENTRY (`src/aes/switch.S`), called as the event layer's C calls it — `aes_dsptch(image)`, the
# pushed image pointer nobody's. No `declare_alcyon` names it: off target dsptch is a header's inline over the
# dispatcher's hook (`aes/switch.h`), with no core of its own name for a declaration to bind.
CALL.update({"AES_ROM_DSPTCH": Call((IMAGE,), RETURNS_NOTHING)})


# Every VDI, Line-A and AES routine `CALL` prices is named by the one naming rule (`test/routines.py`) — its label
# (`Line-A linea_hline`, `VDI vsl_type`, `AES ob_offset`) and its C core both — so none needs a line here, a register
# helper is labelled `VDI` whichever door declared its contract, and an AES routine's `CALL` is its `vdi.declare_alcyon`
# signature's, derived above like every Alcyon core's.
ROM_ROUTINES = sorted(name for name in CALL if routines.prefix_of(name))
UNNUMBERED_ROUTINE_ROLES.update({name: routines.role(name) for name in ROM_ROUTINES})
SYMBOL_OF_ROUTINE = {name: routines.core_symbol(name) for name in ROM_ROUTINES}
UNNUMBERED_ROUTINE_NAMES = {getattr(addrs, name): name for name in UNNUMBERED_ROUTINE_ROLES}

# How a TRANSCRIPTION row names itself, keyed by the blob symbol: `src/bios/trap.S`'s entries and
# `src/gemdos/trap1.S` in one map, because `_transcription_row` reads one list of labels and each
# wave's module owns its own (`trap.LABELS`, `gemdos.LABELS`) — and the TRANSCRIBED table's, every
# component's (`transcription.LABELS`).
TRANSCRIPTION_LABELS = {**trap.LABELS, **gemdos.LABELS, **transcription.LABELS}


# ...and what each SLICE TRAMPOLINE costs, which is not one number. A slice case is entered at a
# stub in the staging band because the routine it is about is inside a frame its own prologue
# opened, and the stub sits in the ORIGINAL's column alone — our build is called as a C function and
# never runs it. The dispatcher's stub is THREE instructions (it stands the selector in the frame as
# well) and `Pexec`'s is two, so the one shared constant `_row` used to net every slice by cannot
# serve both. Each module MEASURES its own against the oracle (`test_gemdos_dispatch.py`,
# `test_gemdos_process_pexec.py`); this is where the two meet, keyed by the trampoline exactly as
# `gemdos.ROUTINE_OF_TRAMPOLINE` is.
SLICE_ENTRY_COST = {gemdos.TRAMPOLINE_AT: gemdos.SLICE_ENTRY_COST,
                    gemdos_process.SLICE_TRAMPOLINE_AT: gemdos_process.SLICE_ENTRY_COST}
assert set(SLICE_ENTRY_COST) == set(gemdos.ROUTINE_OF_TRAMPOLINE), (
    "a slice trampoline has a routine and no cost, or a cost and no routine — the two maps are "
    "keyed by the same addresses, and a missing cost would net a row by the wrong stub in silence")


def _entered_routine(entry):
    """The ROM address a case's entry is ABOUT, which is not the entry for a staged one.

    A GEMDOS dispatcher SLICE is entered at a trampoline in the staging band — `$fc973e` is inside
    the frame its own prologue opened, so nothing can enter it directly (`test/gemdos.py`).
    """
    return gemdos.ROUTINE_OF_TRAMPOLINE.get(entry, entry)


def _routine(entry):
    """The `addrs.h` NAME of the routine a case's entry belongs to — the `CALL` table's key.

    Three kinds of entry reach this. A trap routine's case is entered AT the routine, and the name is
    the one `test_boot_snapshot.py` holds to its dispatch-table slot. An interrupt handler's case is
    entered at a TRAMPOLINE (nothing calls a handler, so the case has to stage the exception frame
    its `rte` returns through), and the name comes from the handler that trampoline jumps to. And a
    routine nothing dispatches by number is entered at its own address but named by neither table —
    see `UNNUMBERED_ROUTINE_NAMES`. A GEMDOS dispatcher SLICE is the second kind of staged entry,
    named by the routine its trampoline jumps to.
    """
    handler = isr.HANDLER_OF_TRAMPOLINE.get(entry)
    if handler:
        return handler.constant
    entry = _entered_routine(entry)
    return (test_boot_snapshot.TRAP_ROUTINE_NAMES.get(entry)
            or UNNUMBERED_ROUTINE_NAMES.get(entry))


def _function_label(entry):
    """"XBIOS Random ($11)" — from `addrs.h`'s own name for the entry and its function NUMBER.

    Not a label typed beside the row: `test_boot_snapshot.py` reads the dispatch table out of the
    mapped ROM and holds every one of these names to the entry it claims, so a label built from them
    cannot claim a function number the ROM does not give it. An interrupt handler has no function
    number — it is dispatched rather than called — so its label carries its VECTOR instead, which
    its own battery reads out of the captured table.
    """
    handler = isr.HANDLER_OF_TRAMPOLINE.get(entry)
    if handler:
        return f"{handler.name} handler (vector ${handler.vector:02x})"
    address = _entered_routine(entry)
    name = _routine(entry)
    # THE UNNUMBERED CHECK COMES FIRST, and it is the address that decides it: a routine nothing
    # dispatches has no number to name it by, and asking `addrs` for a `<NAME>_FN` first would let a
    # constant that merely happens to have one relabel it.
    if address in UNNUMBERED_ROUTINE_NAMES:
        return f"{UNNUMBERED_ROUTINE_ROLES[name]} (${address:x})"
    trap_name, _, routine = name.partition("_")
    return f"{trap_name} {routine.capitalize()} (${getattr(addrs, f'{name}_FN'):02x})"


def _symbol(entry):
    """...and the C core's name, which is the same `addrs.h` name lower-cased (less a VDI or Line-A
    routine's `ROM_` — `SYMBOL_OF_ROUTINE`)."""
    name = _routine(entry)
    return SYMBOL_OF_ROUTINE.get(name, name.lower())


def _case_label(name, symbol):
    """The case's own name out of `VERIFIED_CASES`, with the symbol its front repeats trimmed off —
    the function column already carries that."""
    prefix = f"{symbol}, "
    return name[len(prefix):] if name.startswith(prefix) else name


def _resolve(args, pokes, regs):
    """The C argument values for one case: literals as they stand, and everything else read out of
    the case's own staged argument frame or its input registers."""
    frame = pokes.get(abi.FIRST_ARG, b"")
    out = []
    for arg in args:
        if isinstance(arg, EntryRegister):
            out.append(regs.get(arg.name, 0))
        elif isinstance(arg, (FrameArg, FrameAddress)):
            out.append(arg.of(frame))
        else:
            out.append(arg)
    return tuple(out)


def _pokes_for(call, pokes):
    """The case's pokes, plus the copy of its argument frame an IN/OUT pointer argument points at.

    Added only for a call that HAS one, and laid at `POINTER_STORAGE` — see that constant. The bytes
    are the case's own, so the two sides start from one declaration of what the arguments are.
    """
    if not any(isinstance(arg, FrameAddress) for arg in call.args):
        return pokes
    frame = pokes[abi.FIRST_ARG]
    # The copy's placement, re-tested where its size is known rather than left to the comment above:
    # the band has moved once already, and a copy that fell out of it would be OUR write-back landing
    # in compared image, while one that fell into the frames would be overwritten by a push.
    assert emu.STACK_GUARD_LO <= POINTER_STORAGE and \
        POINTER_STORAGE + len(frame) <= emu.STACK_TOP - emu.STACK_SCRATCH, (
            f"the {len(frame)}-byte frame copy at {POINTER_STORAGE:#x} is not inside "
            f"[{emu.STACK_GUARD_LO:#x}, {emu.STACK_TOP - emu.STACK_SCRATCH:#x}) — the part of the "
            f"band harness.diff_spans() drops that no frame of either side reaches")
    return {**pokes, POINTER_STORAGE: frame}


def _stop_pc(case):
    """The PC a case's differential stops at, or 0 for a routine that reaches its own `rts`."""
    return test_boot_snapshot.fields(case)[7]


# Every component's rows' drops, read once: the registries are complete by now (`test_boot_snapshot`, imported above, imports every battery).
DROPPED = tier3_dropped()
# ...and the rows whose answer is compared at no width: an arm on which the ROM leaves its caller's D0.
UNANSWERED = tier3_unanswered()


def _row(case):
    """One `VERIFIED_CASES` entry as a bench row, or None when this file cannot make one.

    Two reasons it cannot, and they are different failures: no `CALL` entry says how to call the
    routine — which `UNPRICED` reds on — or the case is a CHECKPOINT, which no `CALL` entry could
    rescue. Tier 3 runs both columns to the routine's own `rts`, and `Pterm` has none.
    """
    name, entry, regs, pokes, psg_seed, io_seed, schedule, stop_pc = test_boot_snapshot.fields(case)
    if stop_pc:
        return None
    call = CALL.get(_routine(entry))
    if call is None:
        return None
    symbol = _symbol(entry)
    # A case entered at a STAGED trampoline is a row about the routine that trampoline reaches, and
    # its column carries what the trampoline itself cost — which our build, called as a C function,
    # never runs. The two kinds have their own measured constants (`isr.py`, `gemdos.py`).
    handler = isr.HANDLER_OF_TRAMPOLINE.get(entry)
    slice_of = gemdos.ROUTINE_OF_TRAMPOLINE.get(entry)
    if handler:
        address, staged_entry = handler.entry, isr.STAGED_ENTRY_COST
    elif slice_of:
        address, staged_entry = slice_of, SLICE_ENTRY_COST[entry]
    else:
        address, staged_entry = None, (0, 0)
    # (A ROW MEASURED AT ITS ARRIVAL — `aes_ctlmgr.HANDLED`, a handler of the screen manager's — is no kit call over
    # its registry's machine: the windows the registry drops for it are what its Tier 1 companion stages and compares;
    # its measurement names CLASSES where its handler returns instead, and the row carries no drop.)
    dropped = () if name in aes_ctlmgr.HANDLED else DROPPED.get(name, ())
    return Row(_function_label(entry), _case_label(name, symbol), entry, symbol,
               _resolve(call.args, pokes, regs), regs, _pokes_for(call, pokes), psg_seed, io_seed,
               RETURNS_NOTHING if name in UNANSWERED else call.returns, False, address, staged_entry, (0, 0), schedule,
               dropped, test_boot_snapshot.delivered_of(case), aes_event.SLICED_ROWS.get(name), name)


def _transcription_row(case):
    """One `trap.CASES` entry as a bench row.

    It carries no `CALL` entry and needs none: a transcription has no C signature to be called
    through — both sides are entered at the CALLER the case staged, and the handler each reaches is
    the longword at `abi.FIRST_ARG` (`RomBench.measure_transcription`). So the only things this adds
    to the case are the label, which is the entry the case came in through, and what that caller
    costs — which the case carries because the shape it staged is what decides it.
    """
    name, symbol, caller, regs, pokes, caller_cost = case
    return Row(TRANSCRIPTION_LABELS[symbol], name, caller, symbol, (), regs, pokes, None, None,
               RETURNS_NOTHING, True, getattr(addrs, symbol.upper()), (0, 0), caller_cost)


def _isr_transcription_row(case):
    """One handler's WHOLE-HANDLER row: `src/bios/isr.S` against the ROM's own entry sequence.

    The C row above it prices the reconstruction's CORE — the handler as a C function, entered
    directly while the original runs the whole of itself, which is why its column carries a `movem`
    pair ours has no register file for (mechanism (I)). This row has no such hole: both sides are
    entered at the same staged trampoline and ours runs the same brackets the ROM does, so the
    ratio is the two handlers' own cycles and nothing else.
    """
    return Row(f"{case.handler.name} ISR entry (vector ${case.handler.vector:02x})",
               _case_label(case.name, case.handler.constant.lower()), case.caller, case.symbol,
               (), case.regs, case.pokes, case.psg_seed, case.io_seed,
               RETURNS_NOTHING, True, case.handler.entry, (0, 0), case.shared_entry)


def _table_transcription_row(case):
    """One hand-68000 routine's `.S` row, of any component the TRANSCRIBED table serves (`test/transcription.py`'s
    `register_transcription`): the trap entries' shape, plus the I/O a case declares — the palette pair reads and
    writes the shifter."""
    name, symbol, caller, regs, pokes, caller_cost, io_seed = case
    return Row(TRANSCRIPTION_LABELS[symbol], name, caller, symbol, (), regs, pokes, None, io_seed,
               RETURNS_NOTHING, True, getattr(addrs, transcription.transcription_routine(symbol)), (0, 0), caller_cost)


ISR_TRANSCRIPTION_CASES = (test_bios_hbl.TRANSCRIPTION_CASES + test_bios_vbl.TRANSCRIPTION_CASES
                           + test_bios_timerc.TRANSCRIPTION_CASES
                           + test_bios_ikbd.TRANSCRIPTION_CASES)

def _woken_row(name, woken):
    """One of ctlmgr's own rows (`aes_ctlmgr.ROWS`) as a bench row: THE SCREEN MANAGER WOKEN, both shores run from a
    booted machine's idle to its next (`idle_to_idle_on`) — entered at the ROM's dispatcher's loop, where the machine
    stands; no call, no frame, no return. `pokes` the ROM's shore's machine; `delivered` what the run is taken
    through; its symbol the entry our ictlmgr hands pstart."""
    made = aes_ctlmgr.made(woken)
    return Row(aes_ctlmgr.FUNCTION, woken.label, addrs.AES_ROM_DISP_LOOP, aes_ctlmgr.SYMBOL, (), None,
               {0: aes_ctlmgr.the_rom_s_machine(woken)}, None, None, RETURNS_NOTHING, False, aes_ctlmgr.ENTRY,
               delivered=made.switches, registered=name)


def is_a_woken_row(row):
    """Is `row` one of ctlmgr's own — the screen manager woken, measured from idle to idle?"""
    return row.registered in aes_ctlmgr.ROWS and row.address == aes_ctlmgr.ENTRY


def _stretch_row(name, stretch):
    """One STRETCH OF THE BUILD'S OWN START-UP (`aes_ourboot.STRETCHES`) as a bench row: both shores run from one
    machine — the ROM's own code, and OUR build laid at gem_entry and entered at its own (A LABELLED STAGING: the
    row's case says so) — and priced between two checkpoints (`stretch_on`). No call, no frame, no pokes: the
    machine is the pre-init capture's, or deskmain's entry through the served door."""
    address = getattr(addrs, stretch.routine)
    return Row(aes_ourboot.function_of(stretch), aes_ourboot.case_of(stretch), address, aes_ourboot.SYMBOL_OF[stretch.routine],
               (), None, {}, None, None, RETURNS_NOTHING, False, address, registered=name)


def is_a_stretch(row):
    """Is `row` a stretch of the build's own start-up — measured on the our-boot machine beside the ROM's boot?"""
    return row.registered in aes_ourboot.STRETCHES


# A SLICE OF THE BOOT'S HEAD (boot B1; rulings D7, D9, "ROM-window overlay"): `src/boot/head/head.S` and the ROM's own
# head run from one machine (the ROM's at the slice's start: WARM or COLD, each A LABELLED STAGING), ours laid over the
# ROM window (A LABELLED STAGING too), and the row is the run between two cuts both arrive at — priced on each shore's
# OWN cycles (the head's PCs on each), the ROM's code both run in place (the memory-valid check, the bank test) held
# equal and in neither column. No call, no frame, no pokes; the head is no row of the transcribed table (no C twin).
BOOT_SLICE_FUNCTION = "BOOT head (.S)"
BOOT_SLICE_CASE = "LABELLED STAGING (ROM-window overlay): {cut} [${start:x}, ${stop:x}), the {arm} machine"


def _boot_slice_row(name, head_slice):
    cut = head_slice.cut
    return Row(BOOT_SLICE_FUNCTION, BOOT_SLICE_CASE.format(cut=cut.name, start=cut.start, stop=cut.stop, arm=head_slice.arm),
               cut.start, boot_head.SYMBOL, (), None, {}, None, None, RETURNS_NOTHING, False, cut.start, registered=name)


def is_a_boot_slice(row):
    """Is `row` a slice of the boot's head — both shores from one machine, on their own cycles?"""
    return row.registered in boot_head.SLICES


# A SLICE OF THE BOOT IN C (boot B2; rulings D7, D9): `src/boot/sysvars.c` entered by its glue on the bench blob laid in
# RAM at its link address (A LABELLED STAGING), the ROM's own [$fc02cc, $fc03b6) on the same machine, both stopped at
# $fc03b6 — priced on each shore's OWN cycles (ours the blob's, the ROM's its span's and $fc0eba's), every observable
# surface held (`boot_sysvars.differences`: the registers but the named scratch, the megabyte outside the stack residue
# with our linked handlers mapped back, the stores, the ledgers).
BOOT_C_SLICE_FUNCTION = "BOOT sysvars (C)"
BOOT_C_SLICE_CASE = ("LABELLED STAGING (the bench blob laid in RAM): B2 [${start:x}, ${stop:x}), the {arm} machine")


def _boot_c_slice_row(name, arm):
    start, stop = boot_sysvars.SPAN
    return Row(BOOT_C_SLICE_FUNCTION, BOOT_C_SLICE_CASE.format(start=start, stop=stop, arm=arm), start,
               boot_sysvars.ENTRY_SYMBOL, (), None, {}, None, None, RETURNS_NOTHING, False, start, registered=name)


def is_a_boot_c_slice(row):
    """Is `row` a slice of the boot in C — both shores from one machine, on their own cycles?"""
    return row.registered in boot_sysvars.SLICES


# THE BIOS's HARDWARE INIT AND THE STRETCH AROUND ITS CALL (boot B3; rulings D7, D9): `src/boot/hwinit.c` entered by
# `src/boot/hwinit_entry.S` on the bench blob laid as B2's — the FUNCTION ($fc2408 to its return $fc03ba, from the ROM's
# machine at its entry) and the STRETCH ([$fc03b6, $fc03e0): the init's call, the IKBD reset, the pause, the cartridge's
# hook 2) — each on each shore's OWN cycles (ours the blob's, the ROM's its run's but the hooks routine both run), every
# observable surface held (`boot_hwinit.differences`). A function row on the boot's machine, not the snapshot's: the C
# stores THIS BUILD's timer C and ACIA entries at $114 / $118, which only the boot comparator maps back.
BOOT_HWINIT_SLICE_FUNCTION = {boot_hwinit.FUNCTION: "BOOT BIOS hardware init (C)", boot_hwinit.STRETCH_KIND: "BOOT hardware init (C)"}
BOOT_HWINIT_SLICE_CASE = {
    boot_hwinit.FUNCTION: "LABELLED STAGING (the bench blob laid in RAM): B3 ${start:x} to its return ${stop:x}, the {arm} machine",
    boot_hwinit.STRETCH_KIND: "LABELLED STAGING (the bench blob laid in RAM): B3 [${start:x}, ${stop:x}), the {arm} machine",
}


def _boot_hwinit_slice_row(name, arm_and_kind):
    arm, kind = arm_and_kind
    start, stop = boot_hwinit.start_pc(kind), boot_hwinit.stop_of(kind)
    return Row(BOOT_HWINIT_SLICE_FUNCTION[kind], BOOT_HWINIT_SLICE_CASE[kind].format(start=start, stop=stop, arm=arm), start,
               boot_hwinit.ENTRY_SYMBOL[kind], (), None, {}, None, None, RETURNS_NOTHING, False, start, registered=name)


def is_a_boot_hwinit_slice(row):
    """Is `row` the BIOS's hardware init or the stretch around it — both shores from one machine, on their own cycles?"""
    return row.registered in boot_hwinit.SLICES


# THE BOOT'S LAST SLICE (boot B4; rulings D8, D9, "ROM-window overlay", "Own link rule", R-B4-1 "Byte-transcribed .S"):
# `src/boot/launch/launch.S` — the ROM's own bytes, what ships (its C twin is held, priced by nothing) — laid over the
# ROM window (A LABELLED STAGING), both shores from the MID-BOOT machine with a disk in the drive (drive A: never
# logged in: its first Getbpb logs the disk in) — THE LAUNCH ($fc047a to gem_entry) and THE AUTO RUNNER (its `bsr` to
# its return, from the ROM's own machine there) — each on each shore's OWN cycles (ours the overlay's, the ROM's the
# launch's text and the runner's), GEMDOS, the BIOS and the ROM's upper floppy driver but its Getbpb and Mediach (UD2)
# both run and held equal, every
# observable surface held (`boot_launch.differences`). THE FLOPPY RUNS THROUGH THE KIT'S FDC MODEL (D4 P5a, R-P5-1): the
# lower driver is each shore's own (ours laid beside the launch, the ROM's its text) and is priced in NEITHER column
# (R-P5-4: its natural calls are no rows; their cost shows in the chain rows) — `boot_launch.Priced`.
BOOT_LAUNCH_SLICE_FUNCTION = {boot_launch.LAUNCH: "BOOT launch (.S)", boot_launch.AUTO_RUNNER_KIND: "BOOT AUTO runner (.S)"}
BOOT_LAUNCH_SLICE_CASE = {
    boot_launch.LAUNCH: "LABELLED STAGING (ROM-window overlay): B4 [${start:x}, gem_entry ${stop:x}), the MID-BOOT machine, {disk}",
    boot_launch.AUTO_RUNNER_KIND: ("LABELLED STAGING (ROM-window overlay): B4 the AUTO runner ${start:x} to its return ${stop:x}, "
                                   "the MID-BOOT machine, {disk}"),
}


def _boot_launch_slice_row(name, the_slice):
    start = boot_launch.start_pc(the_slice)
    stop = boot_launch.stop_of(the_slice, ours=False)
    return Row(BOOT_LAUNCH_SLICE_FUNCTION[the_slice.kind],
               BOOT_LAUNCH_SLICE_CASE[the_slice.kind].format(start=start, stop=stop, disk=the_slice.disk), start,
               boot_launch.ENTRY_SYMBOL, (), None, {}, None, None, RETURNS_NOTHING, False, start, registered=name)


def is_a_boot_launch_slice(row):
    """Is `row` the boot's launch or its AUTO runner — both shores from the mid-boot machine, on their own cycles?"""
    return row.registered in boot_launch.SLICES


# THE BOOT'S DISPLAY SLICE (boot B5; rulings D5, D8, D9, "ROM-window overlay", "Own link rule"): `src/boot/display/display.c`
# laid over the ROM window (A LABELLED STAGING), both shores from the ROM's own machine at $fc03e0 on WARM and COLD, one
# row per colour arm (the resolution byte, the blitter ABSENT or PRESENT); each shore on its OWN cycles, the ROM's routines
# both run (the console's re-init, the hooks) in neither column, every observable surface held (`boot_display.differences`).
# SINCE BX2 (R-BX-11) the probe, the Line-A's set-up and its mode set are the BX product's on ours, laid beside the overlay:
# in each shore's own column (ours the BX pieces' cycles, the ROM's its text of them).
BOOT_DISPLAY_SLICE_FUNCTION = "BOOT display (C)"
BOOT_DISPLAY_SLICE_CASE = "LABELLED STAGING (ROM-window overlay): B5 [${start:x}, ${stop:x}), {name}"


def _boot_display_slice_row(name, arm):
    start, stop = boot_display.SPAN
    return Row(BOOT_DISPLAY_SLICE_FUNCTION, BOOT_DISPLAY_SLICE_CASE.format(start=start, stop=stop, name=name), start,
               boot_display.ENTRY_SYMBOL, (), None, {}, None, None, RETURNS_NOTHING, False, start, registered=name)


def is_a_boot_display_slice(row):
    """Is `row` an arm of the boot's display slice — both shores from the ROM's machine at $fc03e0, on their own cycles?"""
    return row.registered in boot_display.SLICES


# THE BOOT'S LATE SLICE (boot B6; rulings D3, D4, D8, D9, "ROM-window overlay", "Own link rule"): `src/boot/late/late.c` laid
# over the ROM window (A LABELLED STAGING), both shores from the ROM's own machine at $fc0452 on WARM and COLD, one row a
# machine; each shore on its OWN cycles (the ROM's its slice's and the five routines it ports), the ROM's routines both run
# (the cartridge's hooks, GEMDOS's init and Dsetdrv, hdv_boot and hdv_init, the lower floppy driver) in neither column, the
# floppy run through the kit's FDC/DMA model on both (ruling D4: the drive probe and Floprd no longer answered), the ACSI
# probe answered at its entry on both, the clock's probe RUN (R-BX4a-1: the BX product's on ours, the ROM's text of every
# BX port in its column), every observable surface held (`boot_late.differences`).
BOOT_LATE_SLICE_FUNCTION = "BOOT late (C)"
BOOT_LATE_SLICE_CASE = "LABELLED STAGING (ROM-window overlay): B6 [${start:x}, ${stop:x}), {name}"


def _boot_late_slice_row(name, machine):
    start, stop = boot_late.SPAN
    return Row(BOOT_LATE_SLICE_FUNCTION, BOOT_LATE_SLICE_CASE.format(start=start, stop=stop, name=name), start,
               boot_late.ENTRY_SYMBOL, (), None, {}, None, None, RETURNS_NOTHING, False, start, registered=name)


def is_a_boot_late_slice(row):
    """Is `row` a machine's run of the boot's late slice — both shores from the ROM's machine at $fc0452, on their own
    cycles?"""
    return row.registered in boot_late.SLICES


# THE CHAINED BOOT (boot CH; ruling R-CH-1 "Steered chain", D9's stretch kind): our boot from the reset to gem_entry, every
# slice of ours on its own staging and the machine carried between them, against the ROM's own boot from the same machine
# (A CHAINED STAGING), the blank disk in drive A:, one row a chain (WARM, COLD, and three more of B5's arms on each); each
# shore on its OWN cycles — ours every cycle in our products and the blob, our linked trap and HBL entries among them; the
# ROM's in the spans it ports and in its own dispatcher and HBL handler — the rest held equal step by step
# (`boot_chain.priced`).
BOOT_CHAIN_FUNCTION = "BOOT chain (whole)"
BOOT_CHAIN_CASE = "CHAINED STAGING (steered chain): [${start:x}, ${stop:x}), {name}"


def _boot_chain_row(name, chain):
    start, stop = boot_head.HEAD_LO, boot_chain.END
    return Row(BOOT_CHAIN_FUNCTION, BOOT_CHAIN_CASE.format(start=start, stop=stop, name=name), start,
               boot_head.SYMBOL, (), None, {}, None, None, RETURNS_NOTHING, False, start, registered=name)


def is_a_boot_chain(row):
    """Is `row` a chain of the whole boot — both shores from the reset to gem_entry, on their own cycles?"""
    return row.registered in boot_chain.SLICES


# A DRIVER CALL AT ITS ARRIVAL (D4 P4a; ruling R-P4-3 "Both": the new row kind) — each call B6's ROM run makes of an entry of
# the lower floppy driver we port (P4a: hdv_init's drive probe `$fc173a`, both drives, on COLD's four drive arms and WARM's
# capture drives; P4b: hdv_boot's Floprd `$fc1782`, and the STAGED calls of Floprd and Flopver `$fc1ae2`, R-P4-1): both
# shores from the ROM's own machine standing at the entry, run to the call's return through the kit's FDC/DMA model (D4),
# ours reached by the 6-byte `jmp` laid at the entry (R-P4-2, its 12 cycles in our column); each shore its own (the
# critical-error handler both run beside it), every observable surface held (`boot_floppy.differences`).
# ...and (D4 UD1) THE UPPER DRIVER's: hdv_boot `$fc1560` and hdv_init `$fc0f44`, as B6's ROM run calls them and staged
# (R-UD-7), each priced on the WHOLE call (R-UD-6: the lower driver's calls inside it, ours under ours, R-UD-3) and held
# under the bar on the upper driver's own cycles too (`upper_own_within_bar`); (D4 UD2) Getbpb `$fc0fca` and Mediach
# `$fc117a`, as B4's GEMDOS calls them (the log-in, checkmedia's first) and staged there (R-UD-7), the same two columns.
BOOT_FLOPPY_CALL_FUNCTION = "FLOPPY lower driver (C)"
BOOT_FLOPPY_UPPER_CALL_FUNCTION = "FLOPPY upper driver (C)"
BOOT_FLOPPY_CALL_CASE = "A DRIVER CALL AT ITS ARRIVAL (R-P4-3): ${entry:x}, {name}"


def _boot_floppy_call_row(name):
    entry = boot_floppy.entry_of(name)
    function = BOOT_FLOPPY_UPPER_CALL_FUNCTION if boot_floppy.is_upper(name) else BOOT_FLOPPY_CALL_FUNCTION
    return Row(function, BOOT_FLOPPY_CALL_CASE.format(entry=entry, name=name), entry,
               boot_floppy.PORTED[entry], (), None, {}, None, None, RETURNS_NOTHING, False, entry, registered=name)


def is_a_boot_floppy_call(row):
    """Is `row` a floppy driver call at its arrival — both shores from the ROM's machine at the entry, whole calls?"""
    return row.registered in boot_floppy.ALL_ARRIVALS


# A BX CALL ON BOTH SHORES (boot BX1a; ruling R-BX1-6 "the new row kind"): a Tier 1 case's machine entered at the call's ROM
# entry (Bconin), both shores IMAGE RUNS to its return — the ROM's own, and ours with the BX product laid (its body over the
# VDI's text, a `jmp` at each ROM entry it ports, R-P4-2) — each priced on its own cycles, the jump included; every surface
# held under the floppy's rules (`bx.differences`). A row for each call whose port is ported (`bx.priced_calls`), at that
# port's entry (`bx.port_of`: the driver, or the port it falls into — Bconout(AUX:)'s `$fc21c2`, R-BX1b-2).
BX_CALL_FUNCTION = "BIOS/XBIOS, the BX product (C)"
BX_CALL_CASE = "A BX CALL ON BOTH SHORES (R-BX1-6): ${driver:x}, {name}"


def _bx_call_row(name):
    call = bx.CALLS[name]
    port = bx.port_of(call)
    return Row(BX_CALL_FUNCTION, BX_CALL_CASE.format(driver=call.driver, name=name), port,
               bx.PORTED[port].symbol, (), None, {}, None, None, RETURNS_NOTHING, False, port, registered=name)


def is_a_bx_call(row):
    """Is `row` a BX call on both shores — a Tier 1 case's machine at its entry, both shores image runs?"""
    return row.function == BX_CALL_FUNCTION and row.registered in bx.CALLS


ALL_CASES = tuple(test_boot_snapshot.VERIFIED_CASES) + EXTRA_CASES
ROWS = (tuple(row for row in (_row(case) for case in ALL_CASES) if row is not None)
        + tuple(_woken_row(name, woken) for name, woken in aes_ctlmgr.ROWS.items())
        + tuple(_transcription_row(case) for case in trap.CASES + tuple(gemdos.TRANSCRIPTIONS))
        + tuple(_isr_transcription_row(case) for case in ISR_TRANSCRIPTION_CASES)
        + tuple(_table_transcription_row(case) for case in transcription.TRANSCRIPTIONS)
        + tuple(_stretch_row(name, stretch) for name, stretch in aes_ourboot.STRETCHES.items())
        + tuple(_boot_slice_row(name, head_slice) for name, head_slice in boot_head.SLICES.items())
        + tuple(_boot_c_slice_row(name, arm) for name, arm in boot_sysvars.SLICES.items())
        + tuple(_boot_hwinit_slice_row(name, arm_and_kind) for name, arm_and_kind in boot_hwinit.SLICES.items())
        + tuple(_boot_launch_slice_row(name, the_slice) for name, the_slice in boot_launch.SLICES.items())
        + tuple(_boot_display_slice_row(name, arm) for name, arm in boot_display.SLICES.items())
        + tuple(_boot_late_slice_row(name, machine) for name, machine in boot_late.SLICES.items())
        + tuple(_boot_chain_row(name, chain) for name, chain in boot_chain.SLICES.items())
        + tuple(_boot_floppy_call_row(name) for name in boot_floppy.ALL_ARRIVALS)
        + tuple(_bx_call_row(name) for name in bx.priced_calls()))
# ...and the verified cases this file does NOT price, which `test_tier3.py` reds on. Recorded rather
# than raised at import, so the gate names them all at once instead of the collection dying on the
# first: a function reconstructed without a Tier 3 row is the state the numerator exists to end.
UNPRICED = tuple(case[0] for case in ALL_CASES
                 if not _stop_pc(case) and _row(case) is None)
# ...and the ones it does not price for a reason no `CALL` entry could answer: a CHECKPOINT case
# stops at a PC instead of at an `rts`, so there is no second column to measure. Listed rather than
# silent — the table prints them under itself — but NOT in `UNPRICED`, because that list is the
# gate's "somebody forgot to say how this is called" and these are said.
CHECKPOINTS = tuple(case[0] for case in ALL_CASES if _stop_pc(case))


def rom_address(row):
    """The ROM address a row is ABOUT — the key a routine's C rows and its `.S` rows share."""
    return row.address or row.entry


# MECHANISM (T), derived from `include/transcribed.h` (`transcription.TRANSCRIBED`): each TRANSCRIBED routine,
# by its ROM address, and the `.S` rows that price what a target build ships for it.
TRANSCRIBED_AT = {getattr(addrs, transcription.transcription_routine(entry)): entry
                  for entry in transcription.TRANSCRIBED}
SHIPPED_ROWS = {address: tuple(row for row in ROWS if row.transcription and rom_address(row) == address)
                for address in TRANSCRIBED_AT}


def is_transcribed_c_row(row):
    """A C row of a routine the target build ships as its `.S` — the rows (T) is asked about."""
    return not row.transcription and rom_address(row) in TRANSCRIBED_AT


def ships_within_bar(row, measurement_of):
    """(T): is the `.S` a target build ships for `row`'s routine priced, and at or under the bar on EVERY
    row — or over it only where mechanism (T←) carries that `.S` row on its own instructions? A written entry
    never counts. `measurement_of(row)` is how a caller hands over a `Measurement` — the table has every row
    measured, the gate measures on demand — so the rule is stated once whoever asks. No `.S` row at all is a no."""
    shipped = SHIPPED_ROWS.get(rom_address(row), ())
    return bool(shipped) and all(_shipped_row_within_bar(each, measurement_of(each)) for each in shipped)


def _shipped_row_within_bar(row, measured):
    return own_within_bar(row, measured) and (measured.ratio <= TIER3_FUNCTION_BAR
                                              or carried_by_its_own_instructions(row, measured))


# MECHANISM (T→): the C whose cost, as shipped, includes a `.S`, and the blob that prices it as shipped.
SHIPPED_BENCH_DIR = transcription.SHIPPED_ELF.parent
BUILT_ELF = RECREATE / BENCH_DIR / BENCH_ELF


@functools.cache
def _reaching_transcribed_cores():
    graph = transcription.call_graph(BUILT_ELF)
    vet_no_row_is_ambiguous(graph)
    return frozenset(transcription.reaching_transcribed_cores(graph))


def vet_no_row_is_ambiguous(graph):
    """No row's symbol, and no transcribed core, may be a name the call graph QUALIFIED (`transcription.nodes_of_labels`): its
    bare-name node would then be one of several functions of that name, and (T→) could read the wrong one's calls
    — or none — and price the row on the C twin without a word."""
    ambiguous = transcription.qualified_bases(graph) & ({row.symbol for row in ROWS} | set(transcription.TRANSCRIBED_CORES))
    assert not ambiguous, (
        f"{sorted(ambiguous)} name more than one function in the m68k build (a static and a global, or statics in "
        f"several files) — rename the static, so the call graph has one node for the name a row is priced by")


def ships_through_a_call(row):
    """(T→): is `row` the C of a routine that reaches a transcribed core — measured on the shipped blob?"""
    return not row.transcription and row.symbol in _reaching_transcribed_cores()


@functools.cache
def shipped_bench():
    """The SHIPPED CONFIGURATION's blob, loaded once per process."""
    return RomBench(SHIPPED_BENCH_DIR)      # this module's own (the fork codes relocated), over the shipped blob


# MECHANISM (T→G): the bytes of the shipped blob that are glue, and what a row spent inside them.
# ...the generated thunks', and the ALCYON ENTRIES': target-only `.S` that takes a ROM walker's Alcyon frame into a C
# core (`src/aes/wmupdate.S`'s newrect and mkrect, each a routine a C caller hands everyobj) — a thunk's mirror image, which no ROM routine has
# either. DERIVED: the `.globl`s of `atari/target.mk`'s ALCYON_ENTRY_SOURCES (`transcription.ALCYON_ENTRIES`). Both
# blobs link them, so a (V) row measured on either counts their cycles as glue (`_measure_through_the_os`).
ALCYON_ENTRIES = tuple(sorted(transcription.ALCYON_ENTRIES))


@functools.cache
def sized_glue(elf, names):
    """`[(start, end)]` of the glue `names` in `elf` — each its SIZED symbol (`shipped_glue` emits `.size`, and so does
    each Alcyon entry), so the range is the glue's own instructions and not the `.S` or the C it enters. Glue the ELF
    does not size is refused: counting nothing for it would pass its cycles off as the caller's body."""
    sized = {symbol.name: (symbol.start, symbol.start + symbol.size) for symbol in transcription.symbol_table(elf)
             if symbol.size is not None and symbol.name in names}
    if set(sized) != names:
        raise LookupError(f"{elf} sizes no glue for {sorted(names - set(sized))} — rebuild it (`make bench`): its glue "
                          f"predates `bench/shipped_glue.py`'s `.size` lines")
    return sorted(sized.values())


def glue_ranges():
    """Every generated thunk and Alcyon entry in the shipped blob."""
    return sized_glue(transcription.SHIPPED_ELF, frozenset(shipped_glue.thunked_cores()) | frozenset(ALCYON_ENTRIES))


def alcyon_entry_ranges(elf):
    """...and the Alcyon entries alone, in `elf` — the only glue a blob without the thunks links."""
    return sized_glue(elf, frozenset(ALCYON_ENTRIES))


def _cycles_in(ranges):
    """What the profiled run spent at the PCs of `[(lo, hi)]` — blob or ROM, both sides' tallies together."""
    return sum(emu.prof_cycles(lo, hi) for lo, hi in ranges)


def cycles_inside_glue():
    """The cycles the profiled run spent executing thunk instructions: the glue's own profile slots alone."""
    return _cycles_in(glue_ranges())


def _measure_call(bench, row, watch=None, original_watch=None):
    """A C row's `Measurement` on `bench` — the one spelling of the call, whichever blob prices it. `watch` is the door's
    watch (`DoorWindows`), for a row whose C reaches the event layer; `original_watch` the ROM's side's, for a row
    taken through interrupts (`aes_event.delivering`)."""
    measured = bench.measure(row.entry, row.symbol, args=row.args, regs=row.regs, pokes=row.pokes, psg_seed=row.psg_seed,
                             io_seed=row.io_seed, returns=row.returns, staged_entry=row.staged_entry,
                             schedule=row.schedule, dropped=row.dropped, watch=watch, original_watch=original_watch)
    vet_what_our_run_stored(row, watch)
    return measured


# A DROP OF BYTES THAT DIFFER BY NATURE IS SYMMETRIC ON TARGET. The kit holds a drop to the ORIGINAL's ledger alone
# (`vet_dropped`: every dropped byte one the ROM's run stored) — which proves nothing about OUR side. A drop excuses
# two values that differ because each run stored ITS OWN (its caller's status register, an address in its own frame,
# its own depth on a stack): never a byte one of the two did not store at all. So EVERY dropped byte of a row is
# held to OUR run's ledger too — read where our run has just ended, the bench's last (`emu.bench_writes`: the
# original went first, `RomBench._both_sides`) — whatever the drop's kind:
#   * an SR SAVE WORD (`aes_event.SR_DROPS`): a build whose mask bracket was lost (`aes/switch.h`'s `sr_mask_saving`
#     compiled away, a wait re-arming the tick with interrupts open) stores no word, and the drop would hide that;
#   * A QPB'S ADDRESS LEFT IN AN EVB (`aes_event.QPB_ADDRESS_WHY`): a wait queued with no QPB of its own;
#   * A PROCESS'S SAVED CONTEXT, THE DISPATCHER'S STACK (the switch's rows): a switch that saved nothing;
#   * a return address a door PARKS (GEMDOS's RETSAV), and any kind a later row names — held without a word here.
# ONE KIND IS ONE-SIDED BY NATURE, and named (ONE_SIDED_BY_NATURE): the Line-F handler's own `movem` mask word, which
# every masked Alcyon return of the ROM's rewrites and our C — no Line-F return of its own — never stores. A row
# stages it at the value the ROM's run leaves, and its companion compares it with nothing dropped. A NEW one-sided
# drop is therefore refused by name until it is declared here, with its reason.
# (A code address the two builds hold in data — a fork queue entry's code, a recorded one, a glue handed to the VDI —
# is no drop at all: RELOCATED and compared exactly, below.)
#
# WHERE THE RULE LIVES: here, at the ONE place a row's own run is made with its drops — `vet_what_our_run_stored`,
# called by the primitive every dropping path makes its run through (`_measure_call`: a plain row, a shipped one, a
# row through the OS, a sliced session's one pair of runs) — and `measure` holds, for every row with such a drop,
# that the vet RAN for it (`_VETTED`): a measuring path that made its run past it (a `.S` row's, a (T←) one's) is
# refused by name, not silently one-sided.
_VETTED = []                            # the rows whose own run the rule was asked about, since `measure` last looked
ONE_SIDED_BY_NATURE = frozenset((lo, hi) for lo, hi, _why in aes.LINE_F_MASK_WINDOW)


COMPARED_ADDRESSES_SHOWN = aes_event.COMPARED_DIFFERENCES_SHOWN


def drops_held_to_our_run(row):
    """The drops of `row` OUR run must have stored too, `(lo, hi, why)` each: every one but the one-sided kind — and
    but EACH BUILD'S OWN FRAMES (below), held to our ledger in their own form."""
    return [(lo, hi, why) for lo, hi, why in row.dropped
            if (lo, hi) not in ONE_SIDED_BY_NATURE and why not in EACH_BUILD_S_OWN_FRAMES]


# ...AND ONE KIND IS HELD TO OUR LEDGER AS A WHOLE, NOT BYTE BY BYTE: THE SCREEN MANAGER'S STACK on a row whose
# screen manager is ours (`aes_takeover.STACK_WHY`). The two builds' frames there are two programs' — the ROM's
# ctlmgr's and ours, other depths, other slots a compiler allocates and never stores — so "every byte the ROM stored,
# ours stored too" is false by nature. What a drop of it may not hide is a build whose screen manager NEVER RAN ON
# THAT STACK: so our run must have stored there (`vet_our_frames_were_laid`), from its own code and not from a
# window of the ROM's.
# AND, SINCE BAND 6's BINDING, THE DESK'S STACK on a row whose run enters the desk (`aes_switching.DESK_STACK_WHY`):
# the ROM's desk over two builds' AES, the same kind. AND, SINCE BAND 6 W3a STAGE 3 (the user's ruling of 2026-10-26),
# THE DESK'S G_USERDEF STACK under ub_trampoline (`aes_switching.USERDEF_STACK_WHY`): the ROM's draw code over two
# builds' gsx and dr_code, the same kind (the park beside it is held byte by byte: both builds' trampolines store it).
EACH_BUILD_S_OWN_FRAMES = frozenset({aes_takeover.STACK_WHY, *aes_switching.FOREIGN_STACK_WHYS, aes_switching.USERDEF_STACK_WHY})


def _whole_stack_of(kind):
    """The WHOLE stack the drops of `kind` (one of EACH_BUILD_S_OWN_FRAMES) lie in — each UDA is the AES's own BSS:
    one place on every machine."""
    if kind == aes_takeover.STACK_WHY:
        return aes_takeover.spans_of(BASE_IMAGE).stack
    if kind == aes_switching.USERDEF_STACK_WHY:         # ...desk_alloc's one block, the top every desk machine holds
        return aes_switching.userdef_stack_block(BASE_IMAGE)
    (lo, top, _why), = (window for pd, whys in aes_switching.WHYS_OF.items() if kind in whys
                        for window in aes_switching.foreign_windows_of(pd, BASE_IMAGE) if window[2] == kind)
    return lo, top


def vet_our_frames_were_laid(row, stored):
    """Our run stored in the stack `row` drops spans of as each build's own frames (`stored`: its own code's ledger)
    — in the WHOLE stack the spans lie in (`_whole_stack_of`), not span by span: the drops are cut to what the ROM's
    run stored, and two builds' frames are not laid over the same bytes."""
    for kind in sorted({why for _lo, _hi, why in row.dropped if why in EACH_BUILD_S_OWN_FRAMES}):
        lo, hi = _whole_stack_of(kind)
        assert any(lo <= at < hi for at in stored), (
            f"{row.symbol} / {row.case}: the row drops bytes of [{lo:#x}, {hi:#x}) — {kind} — and OUR run stored "
            f"NOTHING there: no process of ours ran on that stack, which the drop would otherwise hide")


def sr_save_words_dropped(row):
    """The SR save words (`aes_event.SR_DROPS`) `row` drops: `(lo, hi)` each."""
    return [(lo, hi) for lo, hi, _why in row.dropped if lo in aes_event.SR_DROPS]


def vet_our_run_stored_its_drops(row, stored, outside_the_windows=False):
    """`stored` (our run's write ledger — `outside_the_windows`: less what its foreign windows stored) holds every
    byte `row` drops as differing by nature — else refused by name."""
    for lo, hi, why in drops_held_to_our_run(row):
        missing = [at for at in range(lo, hi) if at not in stored]
        assert not missing, (
            f"{row.symbol} / {row.case}: the row drops [{lo:#x}, {hi:#x}) — {why} — which the ROM's run stores, and OUR "
            f"run never stored {[f'{at:#x}' for at in missing[:COMPARED_ADDRESSES_SHOWN]]}"
            + (" OUTSIDE ITS FOREIGN WINDOWS (a store another process's ROM code made there is not our build's)"
               if outside_the_windows else "") + ": "
            + ("its interrupt-mask bracket is missing from the build's path (`aes/switch.h`), which the drop would "
               "otherwise hide" if lo in aes_event.SR_DROPS else
               "a drop is of what BOTH runs store, each its own value — one-sided, it would hide a build that stores "
               "nothing there"))


def rom_routine_holding(address):
    """The `addrs` name of the AES routine whose body `address` lies in: the last entry at or below it."""
    entries = {getattr(addrs, name): name for name in dir(addrs)
               if name.startswith(aes_event.ENTRY_PREFIX) and aes.AES_TEXT[0] <= getattr(addrs, name) < aes.AES_TEXT[1]}
    return entries[max(entry for entry in entries if entry <= address)]


# WHICH FORK FUNCTION'S ENTRY OUR BUILD QUEUES IS HELD TWICE: by the relocation's exact compare (a code that is
# another function's maps back to another ROM address, and differs), and by the BUILD — each routine of ours names
# the entries of exactly the fork functions the ROM's routine names by its immediates (`fork_entries_named_by`,
# held on both blobs by `test_tier3.py`).
def fork_functions_named_by_the_rom():
    """`{an AES routine's `addrs` name: the fork functions (their ROM addresses) its instructions name by an
    immediate}` — every site of `aes.FORK_FUNCTION_IMMEDIATES`, by the routine it lies in."""
    named = {}
    for site, function in aes.FORK_FUNCTION_IMMEDIATES:
        named.setdefault(rom_routine_holding(site), set()).add(function)
    return named


def fork_entries_named_by(elf, symbol):
    """The fork functions (their ROM addresses, `aes_event.FORK_ENTRY_SYMBOLS`) whose ENTRY in `elf` the function
    `symbol` names — an address taken, pushed or compared, read off the listing of that function's own bytes."""
    placed = _placed(elf)
    spans = _function_ranges(elf).get(symbol, ())
    named = set()
    for line in transcription.listing(elf).splitlines():
        match = re.match(r"\s+([0-9a-f]+):\t", line)
        if match and any(lo <= int(match.group(1), 16) < hi for lo, hi in spans):
            # ...as the listing spells an address: an immediate in decimal (`cmpil #197840`), an operand by its symbol.
            named.update(function for function, entry in aes_event.FORK_ENTRY_SYMBOLS.items() if entry in placed
                         and (f"<{entry}>" in line or re.search(rf"#{placed[entry]}\b", line)))
    return named


def _stored_by_our_own_code(watch):
    """`(the addresses our run stored, whether foreign windows were left out of them)`. A RUN THAT SWITCHES INTO
    ANOTHER PROCESS holds the ROM's own stores in its ledger too (the foreign window's: the other process's
    savestate, its brackets), and a drop "our run stored too" must not stand on one of those: the watch that
    followed the run says which addresses were stored OUTSIDE every window (`Switching.stored_outside_the_windows`)."""
    if getattr(watch, "foreign", None):
        return watch.stored_outside_the_windows(), True
    return emu.bench_writes(BASE_IMAGE)[0], False


def vet_what_our_run_stored(row, watch=None):
    """THE RULE (above), asked where `row`'s own run has just ended: our ledger read once, only for a row that drops
    such bytes. `watch`: the run's, where it was watched."""
    if not drops_held_to_our_run(row):
        return
    stored, outside_the_windows = _stored_by_our_own_code(watch)
    vet_our_run_stored_its_drops(row, stored, outside_the_windows)
    vet_our_frames_were_laid(row, stored)
    _VETTED.append((row.symbol, row.case))


_PROFILING = []                         # not empty while `_profiled` has the cycle profile on


def _profiled(run):
    """`run()`'s answer, measured with the cycle profile cleared first and enabled only while it runs."""
    emu.prof_reset()
    emu.prof_enable(True)
    _PROFILING.append(run)
    try:
        with aes_event.profile_held("a row's profiled measurement (`tier3._profiled`)"):
            return run()
    finally:
        _PROFILING.pop()
        emu.prof_enable(False)


def _measure_as_shipped(row, watch=None, original_watch=None):
    """A (T→) row on the shipped blob, PROFILED: the `Measurement` carries `glue_cycles` beside its costs."""
    measured = _profiled(lambda: _measure_call(shipped_bench(), row, watch, original_watch))
    measured.glue_cycles = cycles_inside_glue()
    return measured


def glue_cycles_of(measured):
    """What `measured` spent inside glue: a (T→) row's and a (V) row's measurements carry it, every other enters none."""
    return getattr(measured, "glue_cycles", 0)


def ratio_net_of_glue(measured):
    """(T→G): the ratio with the thunks' cycles taken off OUR side alone — the ROM has no thunk to take off."""
    return (measured.recreate_net - glue_cycles_of(measured)) / measured.original_net


# MECHANISM (T←): a `.S` that calls C through thunks of its own, and what its rows are split by.
# `thunk_prefix` names its `.S`→C thunks (sized local symbols); `spans` are the ROM's `[lo, hi)` its own instructions
# transcribe; `carried_by` are the PERF_ACCEPTED keys that already accept the cost of the C those thunks reach.
CallsIntoC = namedtuple("CallsIntoC", "thunk_prefix spans carried_by")
# The console's C as Bconout(CON:) prices it: the cursor lock, placement and unlock (the line feed's), a glyph with and
# without the cursor, the clear, and the state machine's ESC — every console body escape.S's thunks enter.
CONSOLE_C_ACCEPTED_BY = (
    ("bios_bconout", "console escape state"),
    ("bios_bconout", "console line feed"),
    ("bios_bconout", "console glyph"),
    ("bios_bconout", "console glyph with the cursor"),
    ("bios_bconout", "console clear to end of screen"),
)
CALLS_INTO_C = {
    addrs.VDI_ROM_ESCAPE: CallsIntoC(escape_transcription.THUNK_PREFIX,
                                     tuple((region.lo, region.hi) for region in escape_transcription.REGIONS),
                                     CONSOLE_C_ACCEPTED_BY),
}


def calls_into_c(row):
    """Is `row` a `.S` row of a routine that reaches C through its own thunks (T←)?"""
    return row.transcription and rom_address(row) in CALLS_INTO_C


@functools.cache
def _function_ranges(elf):
    """`{node: [(start, end)]}` — every function in `elf`, under the call graph's own node names (`transcription.nodes_of_labels`:
    a static's name qualified where another definition shares it). A function the symbol table sizes ends there; one
    it does not (libgcc's `__mulsi3`) runs on to the next function's start, as the call graph reads it."""
    functions = sorted({(symbol.start, symbol.name): symbol for symbol in transcription.symbol_table(elf)
                        if symbol.kind in "Tt"}.values())
    nodes = transcription.nodes_of_labels([(symbol.start, symbol.name) for symbol in functions], transcription.symbol_origins(elf))
    starts = sorted({symbol.start for symbol in functions})
    ranges = {}
    for symbol in functions:
        end = symbol.start + symbol.size if symbol.size is not None else next(
            (start for start in starts if start > symbol.start), None)
        if end is not None:
            ranges.setdefault(nodes[(symbol.start, symbol.name)], []).append((symbol.start, end))
    return ranges


@functools.cache
def into_c_ranges(elf, thunk_prefix):
    """`(thunks, callees)`: the `[(start, end)]` of the `.S`→C thunks named `thunk_prefix*` in `elf` — SIZED symbols,
    as `glue_ranges` requires of the generated ones, so a thunk's range is its own bytes and not the `.S` round it —
    and of every C function they reach, the call graph's closure of their callees."""
    graph = transcription.call_graph(elf)
    ranges = _function_ranges(elf)
    sized = {symbol.name for symbol in transcription.symbol_table(elf) if symbol.size is not None}
    thunks = {node for node in graph if node.startswith(thunk_prefix)}
    callees, frontier = set(), set().union(*(graph[thunk] for thunk in thunks))
    while frontier:
        callees |= frontier
        frontier = set().union(*(graph.get(node, set()) for node in frontier)) - callees - thunks
    unplaced = sorted((thunks - sized) | (callees - set(ranges)))
    if not thunks or unplaced:
        raise LookupError(f"{elf} places no range for {unplaced or thunk_prefix + '*'} — a `.S`→C thunk needs `.size`, "
                          f"and every function it reaches a start")
    return (tuple(span for thunk in sorted(thunks) for span in ranges[thunk]),
            tuple(span for callee in sorted(callees) for span in ranges[callee]))


def _measure_into_c(row, bench):
    """A (T←) `.S` row, PROFILED: the `Measurement` carries `own_cycles` (ours, the ROM's) and `into_c_cycles` (the
    thunks', the C's) beside its costs. OURS is everything the blob ran less the thunks and the C — so a spill in the
    `.S`, or a call to any other C, stays in it — and the ROM's is the cycles inside the spans the `.S` transcribes.
    Code both sides run from the same bytes (a ROM routine the `.S` jumps to, a staged RAM stub) is in neither."""
    split = CALLS_INTO_C[rom_address(row)]
    thunks, callees = into_c_ranges(bench.elf, split.thunk_prefix)
    measured = _profiled(lambda: _measure_transcription(row, bench))
    thunk_cycles, c_cycles = _cycles_in(thunks), _cycles_in(callees)
    measured.into_c_cycles = (thunk_cycles, c_cycles)
    measured.own_cycles = (our_cycles(bench) - thunk_cycles - c_cycles, _cycles_in(split.spans))
    return measured


def own_ratio(measured):
    """(T←) and (V): our own cycles against the ROM's — the only part of such a row our build is answerable for."""
    ours, original = measured.own_cycles
    assert original > 0, "the ROM spent nothing in the spans this row is answerable for — the row enters no arm of it"
    return ours / original


def own_ratio_with_glue(measured):
    """(V): the own ratio with the thunks' cycles counted back on our side — what decides `net` against `glue`."""
    ours, original = measured.own_cycles
    return (ours + glue_cycles_of(measured)) / original


def cited_acceptances_stand(row):
    """Is every acceptance a (T←) routine cites for its C still written, and still an acceptance (over the bar)?"""
    return all(key in PERF_ACCEPTED and PERF_ACCEPTED[key][0] > TIER3_FUNCTION_BAR
               for key in CALLS_INTO_C[rom_address(row)].carried_by)


def own_within_bar(row, measured):
    """(T←) holds EVERY row of a `.S` that calls C to its own instructions — under the bar as a whole too, where the
    code it shares with the ROM (a routine it jumps to) would otherwise dilute a spill of its own into the average."""
    return not calls_into_c(row) or own_ratio(measured) <= TIER3_FUNCTION_BAR


# MECHANISM (V): C that reaches the VDI through `trap #2`, priced on the AES's own cycles (the legend above).
# The ROM's side: the AES's text and the Line-F handler's RAM copy, less GEM's selector switch (the trap arm a VDI
# call runs, `move.l SYSVAR_VDI_ENTRY,-(sp); rts`), which our build's trap runs from the same bytes.
LINE_F_HANDLER_COPY = (aes.AES_LINEF_COPY, aes.AES_LINEF_COPY + aes.LINEF_COPY_BYTES)
GEM_SELECTOR_SWITCH = (addrs.GEM_TRAP2, addrs.GEM_TRAP2_PTERM_ARM)
AES_OWN_SPANS = ((aes.AES_TEXT[0], GEM_SELECTOR_SWITCH[0]), (GEM_SELECTOR_SWITCH[1], aes.AES_TEXT[1]), LINE_F_HANDLER_COPY)
# ...AND, SINCE THE NARROW DOOR FLIP, OUR BUILD'S OWN SELECTOR SWITCH THE SAME WAY. Behind our door (a machine whose
# `$88` holds the blob's `aes_rom_trap2`) every `trap #2` of every process — the desk's VDI calls among them — enters
# OUR handler: its first 26 bytes, the selector switch and the VDI arm, THE ROM'S OWN BYTES (`trapdoor.S`'s pinned
# region; `test_tier3.py`, `test_our_selector_switch_is_the_rom_s_own_bytes_on_both_blobs`, holds the two spans byte
# for byte on each blob — no relocated word inside). So they are cut out of OUR shore's own count exactly as
# `GEM_SELECTOR_SWITCH` is cut out of the ROM's — the OS both run, from the same bytes, in neither own column — and
# what was a remark is an equality: on every run measured from an idle behind the door each shore's selector switch
# costs the same cycles (`vet_who_ran_the_door`).
# SINCE THE FULL FLIP (band 5 wave 4, slice F: `aes_event.GEM_TRAP_VECTOR` is mapped AT A RUN'S ENTRY) THAT IS EVERY
# RUN OF OURS: a row's machine is entered with the build's own handler in `$88` wherever the ROM-made machine holds
# the ROM's, so every `trap #2` a (V) row takes on a kit call runs OUR selector switch and NOT ONE CYCLE of the ROM's
# — WHO RAN moved, and nothing else: the switch is in neither own column on either shore, so no cost, no own column,
# no shared column and no pin reads it. `RomBench._call` holds WHO RAN THE SELECTOR SWITCH on every kit call
# (`vet_who_ran_the_selector_switch`): the ROM's switch no cycle of our run; the same `trap #2`s on both shores; and
# the two ways a run's OWN STORE moves the vector, each named or refused — a run entered over a machine whose `$88`
# is NOT the ROM's AES's (GEM down: the BIOS's VDI door) that TAKES the door and traps behind it
# (`THE_DOOR_TAKEN_BY_THE_ROW_S_OWN_RUN`), and its converse, a run that GIVES THE DOOR BACK
# (`THE_DOOR_GIVEN_BACK_BY_THE_ROW_S_OWN_RUN`: restore_trap2 stores the VDI's own entry, the value `$8c2a` holds, on
# both shores — the ROM's behaviour, and no ROM AES address: that one in the slot is the registry's vet's to refuse).
OUR_GEM_TRAP = "aes_rom_trap2"
SELECTOR_SWITCH_BYTES = GEM_SELECTOR_SWITCH[1] - GEM_SELECTOR_SWITCH[0]


@functools.cache
def _selector_switch_of(elf):
    entry = _placed(elf).get(OUR_GEM_TRAP)
    return None if entry is None else (entry, entry + SELECTOR_SWITCH_BYTES)


def our_selector_switch(blob):
    """`(lo, hi)`: `blob`'s own selector switch (above) — None for a build that links no trap door."""
    return _selector_switch_of(str(blob.elf))


def our_cycles(blob):
    """THE CYCLES OF OUR BUILD'S OWN CODE the profile holds: at the PCs of `blob`'s span, less its selector switch's
    (above). The one spelling every tally of "ours" reads."""
    switch = our_selector_switch(blob)
    return emu.prof_cycles(blob.base, blob.end) - (emu.prof_cycles(*switch) if switch else 0)


# `trap #2` as the m68k listing spells it: its opcode word, and the mnemonic.
_LISTED_TRAP_2 = re.compile(rf"^\s+([0-9a-f]+):\s+{opcodes.TRAP_GEM.hex()}\s+trap #2\s*$", re.M)


@functools.cache
def trap_2_functions(elf):
    """The call-graph nodes of `elf` whose OWN instructions include a `trap #2` — the bridge, inlined wherever a
    caller compiled it (`aes/gsx.h`'s `gsx_trap`)."""
    traps = [int(at, 16) for at in _LISTED_TRAP_2.findall(transcription.listing(elf))]
    return frozenset(node for node, spans in _function_ranges(elf).items()
                     if any(lo <= at < hi for lo, hi in spans for at in traps))


@functools.cache
def _reaching_the_trap():
    """Every function of the m68k build from which a `trap #2` is reachable: the bridge's holders and their callers,
    closed over the call graph."""
    graph = transcription.call_graph(BUILT_ELF)
    vet_no_row_is_ambiguous(graph)
    return frozenset(transcription.callers_closure(graph, trap_2_functions(BUILT_ELF)))


def goes_through_the_os(row):
    """(V), and (V) at the door: is `row` the C of a routine that reaches the VDI by `trap #2`, or the event layer through one of
    the event door's entries — priced on its own cycles? And A ROW THAT SWITCHES is, whatever its routine reaches: its
    run is watched at the dispatcher on both shores, which only that path does. (ctlmgr's own rows among them: the
    screen manager woken, from idle to idle.) AND A STRETCH OF THE BUILD'S OWN START-UP is: a run between two
    checkpoints of a boot has no return to compare and GEMDOS, the BIOS and the VDI under it — priced on each shore's
    own cycles, whatever its routine reaches."""
    return not row.transcription and (is_a_stretch(row) or row.symbol in _reaching_the_trap() or arrives_at_an_entry(row)
                                      or bool(aes_event.switching(row.delivered)))


# (V) AT THE DOOR: C that reaches the EVENT LAYER through the event door (`aes/evdoor.h`). Every entry of the door is
# REBOUND: a door call is the call of the entry's C TWIN, on both builds, and no `jsr` of ours into the AES's text is
# left (`door_calls`: derived off the blob, and what a rebound entry is told by). So a door user's run is WATCHED
# (`RomBench.measure`'s `watch`) at the twins' first instructions and at the return address each call left, and the
# ROM's own run (`_original_windows`) at the ROM's entries and the address its Line-F word returns to: the two runs
# make THE SAME ARRIVALS, each handed the same frame — what deliveries, slices' marks and the second count hang on —
# and nothing is taken off either side: the ROM routine's cycles are the ROM's own, the twin's ours (THE ARRIVALS
# RULE, below). An AES-span cycle of OURS is refused by name wherever it is spent: our C reaches the ROM's AES by no
# road. (V)'s shared-cycle equality still holds the OS both ran.
# Derived, never typed: the arrivals are the blob's own calls of the twins, the rows the call graph's callers of them.
_LISTED_JSR_ABSOLUTE = transcription.LISTED_JSR_ABSOLUTE
JSR_ABSOLUTE_BYTES = 6                 # `jsr <abs.l>`: the opcode word and the address


# ---- slice T (band 5 wave 3) --------------------------------------------------------------------------------------------
# A `jsr` INTO THE AES'S ROM TEXT THAT IS NO DOOR CALL, declared: `{the ROM routine: (the one function of the build
# that calls it, why it is still the ROM's)}`. A byte-pinned transcription carries the ROM's own call of a routine
# NOT RECONSTRUCTED YET as the ROM's word; no row reaches it, and no measurement could price it. `test_tier3.py`
# holds each entry to ONE site, inside the function named — a second caller, a call from C, or an entry nothing
# needs any more reds there — and the day the routine has a body of ours the operand is relocated and its entry goes.
# (ub_trampoline's `jsr $fde844` — the desk's G_USERDEF draw code, on the desk's own stack — was one, `trapdoor.S`'s,
# until band 6 slice F3 (N18) relocated it to the thunk into that routine's C: none of a transcription's is left.)
ROM_CALLS_OWED_TO_A_LATER_BAND = {}
# ---- slice SH (band 5 wave 4): THE DESK DOOR ----------------------------------------------------------------------------
# ...AND THE ONE KIND OF SUCH A `jsr` A C FUNCTION MAKES: the desk door's (`include/aes/deskdoor.h`) — deskmain from
# sh_main, the desk's four built-ins from sh_cmd, each the ROM's own routine over the frame and AT THE STACK POINTER
# the ROM's caller gives it. Declared like the transcription's, and held by the same test to the same rule: ONE site
# each, inside the function named. A call of one from any other C, a second site, or a call of any other routine of
# the AES's text reds there — "a call from C reds" is now "a call from C outside the desk door reds".
# (Since band 6 slice F4 the four built-ins are ours: sh_cmd's door `jsr`s their thunks — `include/aes/lineftable.h`,
# generated — so their entries went; and since band 6 W3b's flip deskmain's too: sh_main's door `jsr`s its thunk. The
# block holds nothing: no `jsr` of the build lands in the AES's ROM text.)
# ---- end of slice SH's block ------------------------------------------------------------------------------------------------


def _jsrs_into_the_aes_s_text(elf):
    """`{call site: the address called}`: every `jsr` of `elf` to an absolute address in the AES's text."""
    return {int(at, 16): int(high + low, 16) for at, high, low in _LISTED_JSR_ABSOLUTE.findall(transcription.listing(elf))
            if aes.AES_TEXT[0] <= int(high + low, 16) < aes.AES_TEXT[1]}


def rom_calls_owed(elf):
    """`{call site: the ROM routine}`: the `jsr`s of `elf` into the AES's text that ROM_CALLS_OWED_TO_A_LATER_BAND names."""
    return {site: routine for site, routine in _jsrs_into_the_aes_s_text(elf).items() if routine in ROM_CALLS_OWED_TO_A_LATER_BAND}
# ---- end of slice T's block ---------------------------------------------------------------------------------------------


@functools.cache
def door_calls(elf):
    """`{call site: door entry}`: every `jsr` of `elf` to an absolute address in the AES's text — none, in a build
    whose every door entry is rebound; one that is left is a call of the ROM's routine no measurement prices
    (`DoorWindows`: refused by name where a run arrives by it). (But the calls declared owed to a later band, above.)"""
    return {site: routine for site, routine in _jsrs_into_the_aes_s_text(elf).items() if routine not in ROM_CALLS_OWED_TO_A_LATER_BAND}


@functools.cache
def _reaching_the_door():
    """Every function of the m68k build from which a door call is reachable: the functions holding one (the wrappers
    are inline) and their callers, closed over the call graph."""
    graph = transcription.call_graph(BUILT_ELF)
    vet_no_row_is_ambiguous(graph)
    sites = door_calls(BUILT_ELF)
    holders = frozenset(node for node, spans in _function_ranges(BUILT_ELF).items()
                        if any(lo <= at < hi for lo, hi in spans for at in sites))
    return frozenset(transcription.callers_closure(graph, holders))


# THE ARRIVALS RULE: A CALL OF AN ENTRY'S C TWIN is an ARRIVAL of both runs — the same ordinal among a row's door
# calls, so a delivery or a slice's mark hangs on it, and what the call is handed is held equal — and NOTHING IS TAKEN
# OFF either side for it. The ROM's routine is then the ROM's OWN cost (its Line-F
# word and handler with it) and the twin ours, as any C's. Derived, off the blob:
#   * the TWINS are the door's entries whose core the blob links (`twin_entries`), our arrivals at them the twins' first
#     instructions (`EVDOOR_TWIN`, `include/transcribed.h`, is what keeps a first instruction to arrive at);
#   * an entry is REBOUND when no `jsr` into its ROM routine is left (`rebound_entries`: its wrapper is spelt through
#     `EVDOOR_REBOUND`, `aes/evdoor.h`) — the set the host's hook answers ARRIVED for, held equal by `test_tier3.py`;
#   * a twin whose entry still had a `jsr` would be PENDING: `arrived_at_by_a_twin` reads off the call graph which
#     entries a row's routine reaches by the twin, and a row whose routine reaches one entry BOTH ways is refused by
#     name — its ROM run's arrivals there could not be told apart. An arrival by the `jsr` itself is refused too
#     (`DoorWindows`): no measurement prices a call of the ROM's routine.
# What a twin may NOT do is run the AES's ROM bytes itself: refused by name.
@functools.cache
def twin_entries(elf):
    """`{the twin's first instruction in elf: the ROM entry it stands for}` — the door's entries `elf` links a C twin
    of, rebound or pending (`aes_event.twins_in`'s derivation, off the blob)."""
    placed = _placed(elf)
    return {placed[routines.core_symbol(name)]: getattr(addrs, name) for name in aes_event.ENTRY_NAMES
            if routines.core_symbol(name) in placed}


def rebound_entries(elf):
    """The door's REBOUND entries as `elf` links them: a twin linked, and no `jsr` into the ROM's routine left
    (`aes_event.rebound_in`'s set, off the blob)."""
    return frozenset(twin_entries(elf).values()) - frozenset(door_calls(elf).values())


_A_LISTED_INSTRUCTION = re.compile(r"^\s+[0-9a-f]+:\t[^\t]*\t(\w+)[ \t]+(.*)$", re.M)
CALLS_LISTED_AS = frozenset({"jsr", "bsr", "bsrs", "bsrw", "bsrl", "jbsr"})


def references_to_twins(elf):
    """`[(mnemonic, the twin's symbol)]`: every instruction of `elf` that names a twin's FIRST INSTRUCTION — a call,
    a jump, a branch, an address taken. A twin is CALLED (`EVDOOR_A_CALL_NOT_A_JUMP`, `include/transcribed.h`): an
    arrival is closed at the return address its call left, so every one of these is a `jsr` (CALLS_LISTED_AS), held
    by `test_tier3.py` on both blobs."""
    placed = _placed(elf)
    named = {f"{placed[symbol]:x} <{symbol}>": symbol for symbol in
             (routines.core_symbol(name) for name in aes_event.ENTRY_NAMES) if symbol in placed}
    return [(mnemonic, symbol) for mnemonic, operands in _A_LISTED_INSTRUCTION.findall(transcription.listing(elf))
            for target, symbol in named.items() if target in operands]


# A TWIN CALLED THROUGH A REGISTER is a call all the same: where a function calls one twin more than once (a drag
# loop's ev_multi, fm_do's), GCC loads its address once — `lea <twin>,%aN` — and calls `jsr %aN@`. The arrival then
# holds a return address in our text like any `jsr`'s; what must not follow such a `lea` is a JUMP through the
# register (a tail call: the twin would hold its caller's caller's return address).
ADDRESS_TAKEN_AS = "lea"
_A_LISTED_LINE = re.compile(r"^\s+([0-9a-f]+):\t[^\t]*\t(\w+)[ \t]+(.*)$", re.M)


def twins_called_through_a_register(elf):
    """`[(the twin's symbol, the register its address is loaded into, the mnemonics of every transfer through that
    register in the loading function)]` — one per `lea <twin>,%aN` of `elf`."""
    placed = _placed(elf)
    named = {f"{placed[symbol]:x} <{symbol}>": symbol for symbol in
             (routines.core_symbol(name) for name in aes_event.ENTRY_NAMES) if symbol in placed}
    lines = [(int(at, 16), mnemonic, operands) for at, mnemonic, operands in _A_LISTED_LINE.findall(transcription.listing(elf))]
    spans = [span for spans in _function_ranges(elf).values() for span in spans]
    loaded = []
    for at, mnemonic, operands in lines:
        for target, symbol in named.items():
            if mnemonic == ADDRESS_TAKEN_AS and target in operands:
                register = operands.rsplit(",", 1)[-1].strip()
                lo, hi = next(span for span in spans if span[0] <= at < span[1])
                through = sorted({each for where, each, its in lines if lo <= where < hi and its.strip() == f"{register}@"})
                loaded.append((symbol, register, through))
    return loaded


def twins_reached_otherwise_than_by_a_call(elf):
    """...and the ones that are NOT a call, each once — what must be empty: an instruction that names a twin and is
    neither a call nor the load of its address for calls through a register (above), and a load whose register is
    then jumped through, or never called through."""
    not_calls = {(mnemonic, symbol) for mnemonic, symbol in references_to_twins(elf)
                 if mnemonic not in CALLS_LISTED_AS and mnemonic != ADDRESS_TAKEN_AS}
    not_calls |= {(f"{ADDRESS_TAKEN_AS} {register}, then {' / '.join(through) or 'no transfer'}", symbol)
                  for symbol, register, through in twins_called_through_a_register(elf)
                  if not through or any(each not in CALLS_LISTED_AS for each in through)}
    return sorted(not_calls)


def _twin_symbols():
    """`{a twin's symbol in the m68k build: its entry}`."""
    return {routines.core_symbol(name): getattr(addrs, name) for name in aes_event.ENTRY_NAMES
            if getattr(addrs, name) in twin_entries(BUILT_ELF).values()}


@functools.cache
def _arriving_at_an_entry():
    """Every function of the m68k build from which an ARRIVAL at a door entry is reachable: a door call (above), or a
    call of an entry's twin — the twins' callers and theirs. A twin is among them only as the caller of ANOTHER twin
    (its own row enters it: that is no arrival, `DoorStops`' `entered_at`)."""
    graph = transcription.call_graph(BUILT_ELF)
    twins = frozenset(_twin_symbols())
    callers = frozenset(node for node, callees in graph.items() if callees & twins)
    return _reaching_the_door() | frozenset(transcription.callers_closure(graph, callers))


@functools.cache
def _door_calls_held_by():
    """`{function of the m68k build: the entries it holds a `jsr` into the ROM of}` (the wrappers are inline)."""
    sites = door_calls(BUILT_ELF)
    return {node: frozenset(entry for at, entry in sites.items() if any(lo <= at < hi for lo, hi in spans))
            for node, spans in _function_ranges(BUILT_ELF).items()}


@functools.cache
def arrived_at_by_a_twin(symbol):
    """The entries the routine `symbol` of the m68k build ARRIVES AT BY THEIR TWIN — the OUTERMOST calls of its run:
    the call graph walked from it, a twin reached not walked into (what it calls is inside its call). Refused by name:
    an entry the same walk also reaches by a `jsr` into the ROM."""
    graph, twins, held = transcription.call_graph(BUILT_ELF), _twin_symbols(), _door_calls_held_by()
    by_a_twin, by_a_jsr, seen, walk = set(), set(), {symbol}, [symbol]
    while walk:
        node = walk.pop()
        by_a_jsr |= held.get(node, frozenset())
        for callee in graph.get(node, ()):
            if callee in twins:
                by_a_twin.add(twins[callee])
            elif callee not in seen:
                seen.add(callee)
                walk.append(callee)
    assert not by_a_twin & by_a_jsr, (
        f"{symbol} reaches {[f'{at:#x}' for at in sorted(by_a_twin & by_a_jsr)]} BOTH by the twin and by a `jsr` into "
        f"the ROM's routine: its ROM run's arrivals there are one PC, a window for some and none for others — rebind "
        f"the entry (`EVDOOR_REBOUND`) or reach it one way")
    return frozenset(by_a_twin)


def arrives_at_an_entry(row):
    if is_a_woken_row(row):             # ...entered at the dispatcher: its screen manager's door calls are a turn's own
        return False
    return _arrives_at_an_entry(row)


def _arrives_at_an_entry(row):
    """Is `row` the C of a routine whose run arrives at a door entry — the ROM's routine through the door, or its twin?
    Its runs are then WATCHED at the entries (`DoorWindows`): what deliveries, slices' marks and frames hang on."""
    return not row.transcription and row.symbol in _arriving_at_an_entry()


class DoorWindows(aes_event.DoorStops):
    """The door's watch over a PROFILED run (`aes_event.DoorStops`): a stop at a door entry opens a call's WINDOW — what
    the call hands the entry kept (`DoorStops.call_at`: its frame, above the return address, read through its
    pointers) — and the stop at the return address the call left closes it. Refused by name: an entry reached from
    no call's return address, and a call that reaches the dispatcher (it would switch processes: a row's run
    returns). `handed` is each call's frame, in order. `delivered` (a row taken through interrupts: `Row.delivered`)
    is laid at the entry of its door calls before the window opens, at no cost — on our side the Line-F mask word
    with it, which the row drops (our C never writes the word).

    EVERY CALL IS A REBOUND ENTRY'S: at a twin (`twins`: our run, its calls made from `twins_called_from`) — which
    must have run no cycle of the AES's ROM, refused by name — or at a ROM entry of `rebound` (the ROM's run), whose
    cycles stay the ROM's own; `closed_at` is the entry of each call closed, in order — what the two shores' runs
    are held equal by, call for call. A call closed at any other entry — the ROM's routine reached by a `jsr` of our build,
    or an entry of the ROM's run the build has no twin for — is refused by name: no row is priced round a call of
    the ROM's own routine.

    WHAT A CALL COST ITS OWN SHORE IS KEPT (`own_inside`, a figure per call closed): the cycles of the shore's OWN
    count spent between the arrival and the return — the ROM routine's AES-span cycles on the ROM's shore, the
    twin's blob cycles less its glue on ours (`counting`: the shore's own running total; the AES spans', by
    default). Taken off nobody's column: it is what the CALLER's own cycles are net of (`caller_own_cycles`, the
    second count a door row is held by).
    AND THE THUNKS' CYCLES THE SAME WAY (`glue_inside`, per call; `counting`'s second total): a thunk that ran
    between the arrival and the return is THE ENTRY's — the twin's road to a transcribed core — and every other
    thunk of the run is the CALLER's own, counted back onto its second count as a row's are onto its first
    (`caller_glue_cycles`). EVERY CALL OPENED IS CLOSED: a run that ends inside one has booked the open call's
    cycles to its caller (`vet_every_call_closed`).

    A CALL OPEN ACROSS A FOREIGN WINDOW IS NET OF THE WINDOW, ON ALL THREE COUNTS AT ONCE (a row that SWITCHES: the
    twin blocks, and ANOTHER process runs before the caller's is resumed — the ROM's own code on both shores,
    `aes_switching`). The window lies between the call's arrival and its return, so each of the call's figures would
    hold it: the ROM's shore's `own_inside` (its AES-span cycles inside the call: the screen manager's 155,862 among
    them), OUR shore's (the blob's: none — the window holds no cycle of our build, refused here by name otherwise),
    and `in_the_rom`, the cycles of the AES's ROM a twin's call may not have run (the whole window, on our shore:
    the twin would be refused under ANOTHER routine's name). Taken off one and not the others the second count is
    of two different things on the two shores — so the watch that follows the run through the dispatcher tells this
    one where a window opens and closes (`foreign_window_opened` / `_closed`), the three are read there and come
    off together where the call closes (`_net_of_its_windows`). WHAT CAME OFF IS KEPT, per call (`foreign_inside`),
    beside the windows that lay BETWEEN two calls (`foreign_between`: off no call) — so that every window of the
    run is accounted once, and the sum held to what the dispatcher's watch tallied (`vet_its_windows_came_off`)."""

    def __init__(self, entries, returns, delivered=None, *, twins=None, twins_called_from=None, rebound=(),
                 dispatchers=(), blocks=True):
        # `blocks` False for a row that SWITCHES alone (`aes_switching.Switching` holds this watch as its inner
        # one): its call leaves by the dispatcher and is closed when its process is resumed.
        super().__init__(entries, returns, blocks=blocks, delivered=delivered, twins=twins,
                         twins_called_from=twins_called_from, dispatchers=dispatchers if blocks else ())
        self.handed, self.closed_at, self.own_inside, self.glue_inside, self.foreign_inside = [], [], [], [], []
        self._rebound = frozenset(rebound)
        self._opened_at = self._open = self._own_at = self._glue_at = None
        self._own, self._glue = _aes_own_cycles_so_far, _no_glue
        self._window_at, self._windows_inside, self.foreign_between = None, NOTHING_FOREIGN_INSIDE, NOTHING_FOREIGN_INSIDE

    def counting(self, own, glue=None):
        """This watch, its shore's OWN cycles read by `own()` — the running total a rebound entry's call is priced
        out of (above) — and its thunks' by `glue()` (none, on the ROM's shore)."""
        self._own, self._glue = own, glue or _no_glue
        return self

    @property
    def closed(self):
        """How many of the calls this watch opened it has closed."""
        return len(self.own_inside)

    def _opened(self, pc, sp, memory):
        self.handed.append(self.call_at(pc, sp, memory))
        self._opened_at, self._open, self._own_at, self._glue_at = _cycles_in(AES_OWN_SPANS), pc, self._own(), self._glue()
        self._windows_inside = NOTHING_FOREIGN_INSIDE

    def _counts_so_far(self):
        """The three running totals a call's figures are differences of: the AES's ROM, the shore's own, its glue."""
        return ForeignInside(_cycles_in(AES_OWN_SPANS), self._own(), self._glue())

    def foreign_window_opened(self):
        super().foreign_window_opened()         # ...a marked run's marks are told too (`aes_event.Marks`)
        self._window_at = self._counts_so_far()

    def foreign_window_closed(self):
        super().foreign_window_closed()
        window = ForeignInside(*(now - then for now, then in zip(self._counts_so_far(), self._window_at)))
        self._window_at = None
        if self.between_calls:
            self.foreign_between = _windows_together(self.foreign_between, window)
            return
        # (A TURN OF OUR OWN SCREEN MANAGER — `aes_switching.OURS`, the class the dispatcher's watch read off the
        # run — is our build's cycles by nature: they come off the call as the ROM's shore's do, three counts at once.)
        assert self.window_class == aes_switching.OURS or self._open not in self.twins or not (window.own or window.glue), (
            f"door call {self.calls - 1}: {window.own} own cycle(s) of OUR build and {window.glue} of its thunks ran "
            f"inside a foreign window the call was open across — another process's turn is the ROM's own code on both "
            f"shores, and the call's cost on ours would hold what the ROM's shore's does not")
        self._windows_inside = _windows_together(self._windows_inside, window)

    def _net_of_its_windows(self):
        """What the call being closed is net of: the foreign windows it was open across, on each of the three counts."""
        return self._windows_inside

    def _closed(self):
        window = self._net_of_its_windows()
        in_the_rom = _cycles_in(AES_OWN_SPANS) - self._opened_at - window.in_the_rom
        at_a_twin = self._open in self.twins
        assert at_a_twin or self._open in self._rebound, (
            f"door call {self.calls - 1}: an arrival at {self.entry_at(self._open):#x} that is no rebound entry's — "
            f"the ROM's own routine reached by a `jsr` of our build, or an entry the build links no twin of. Every "
            f"door entry is rebound: no row is priced round a call the ROM's routine serves")
        assert not (at_a_twin and in_the_rom), (
            f"door call {self.calls - 1}: our twin of {self.entry_at(self._open):#x} ran {in_the_rom} cycles of the "
            f"AES's own ROM — a twin reaches no ROM routine: rebind the entry it called first")
        own, glue = self._own() - self._own_at - window.own, self._glue() - self._glue_at - window.glue
        assert own >= 0 and glue >= 0, (
            f"door call {self.calls - 1} (of {self.entry_at(self._open):#x}) cost its shore {own} own cycle(s) and "
            f"{glue} of its thunks' NET of the foreign windows it was open across ({window.own}, {window.glue}): more "
            f"came off the call than ran inside it — a window taken off twice, or one that lay outside the call")
        self.closed_at.append(self.entry_at(self._open))
        self.own_inside.append(own)
        self.glue_inside.append(glue)
        self.foreign_inside.append(window)

    def vet_its_windows_came_off(self, who, foreign, own_in_them):
        """EVERY FOREIGN WINDOW OF THE RUN WAS ACCOUNTED ONCE, ON EVERY COUNT — refused by name otherwise: what came
        off the calls a window lay inside (`foreign_inside`) and the windows between calls (`foreign_between`) are
        together the run's windows as the dispatcher's watch tallied them (`foreign`, a `Foreign`: their cycles in
        the AES's ROM) — in the AES's ROM, and in THIS SHORE'S OWN count, where they hold `own_in_them` (all of
        them on the ROM's shore, whose own count is the AES's text; none on ours). A window left inside a call on
        one count and taken off another is two different second counts on the two shores."""
        accounted = functools.reduce(_windows_together, self.foreign_inside, self.foreign_between)
        assert (accounted.in_the_rom, accounted.own) == (foreign.in_the_aes, own_in_them), (
            f"{who}: its door calls and the stretches between them account for {accounted.in_the_rom} cycles of "
            f"foreign windows in the AES's ROM and {accounted.own} in this shore's own count, where the run's "
            f"{foreign.windows} window(s) hold {foreign.in_the_aes} and {own_in_them} — a window was left INSIDE a "
            f"door call's cost on one count: the caller's own cycles would be net of another thing on each shore")

    def vet_every_call_closed(self, who):
        """EVERY DOOR CALL THIS WATCH OPENED WAS CLOSED — refused by name otherwise: the lists a row is priced from
        are appended at the CLOSE, the call counted at the OPEN, so a run that ends inside a call (a twin that left
        by the dispatcher and was not resumed, an unbalanced stack) would compare equal on both shores with the
        open call's cycles booked as its caller's own."""
        assert self.closed == self.calls, (
            f"{who}: {self.calls} door call(s) were opened and {self.closed} closed — the run ended INSIDE "
            f"call {self.closed} (of {self.entry_at(self._open):#x}): its cycles would be priced as its caller's")


def _no_glue():
    return 0


# What a door call open across foreign windows is net of (`DoorWindows`): the windows' cycles in the AES's own ROM,
# in the shore's own count, and in its glue.
ForeignInside = namedtuple("ForeignInside", "in_the_rom own glue")
NOTHING_FOREIGN_INSIDE = ForeignInside(0, 0, 0)


def _windows_together(one, another):
    return ForeignInside(*(mine + its for mine, its in zip(one, another)))


def _aes_own_cycles_so_far():
    """The ROM shore's own running total: the profiled run's cycles in the AES's text and Line-F handler."""
    return _cycles_in(AES_OWN_SPANS)


def _our_own_cycles_so_far(blob, glue):
    """...and OUR shore's, on `blob`: every cycle at its PCs less the ones inside `glue` (its thunks' ranges)."""
    return lambda: our_cycles(blob) - _cycles_in(glue)


def _our_glue_cycles_so_far(glue):
    """...and what our shore has spent inside `glue` itself."""
    return lambda: _cycles_in(glue)


# ---- A CODE ADDRESS THE MACHINE HOLDS IN DATA IS RELOCATED FOR OUR SHORE -----------------------------------------------
# A fork queue entry's CODE is a fork function's ADDRESS: the ROM's in the ROM, and in a build linked elsewhere the
# function's own entry there (`aes/evfork.h`: `aes_<fn>_fork`) — the same function, named in each shore's own space.
# Our forker `jsr`s what the entry holds, so a queue THE ROM'S CODE FILLED — the machine a row starts from (forker's
# own rows: a queue the ROM's interrupts filled), an interrupt's delivery laid into the run (a press, a move: the
# ROM's glue queues bchange, mchange) — would send our build into the ROM's fork functions: the AES's ROM run inside
# ours. And a queue OUR C filled holds our entries where the ROM's memory holds its own.
# So every place such an address lies is mapped by a BIJECTION {the ROM's routine: its entry in the blob} wherever a
# byte crosses between the shores, and NOTHING IS DROPPED for it: the compare is EXACT — each shore's longword names
# the same routine, held byte for byte, and a code that is no routine's of the registry (another routine queued, a
# stray value) is mapped nowhere and differs.
# ...BUT FOR ONE VALUE THE MAP ALONE WOULD PASS: THE ROM'S OWN ADDRESS, STORED BY OUR BUILD. The back-map rewrites a
# slot only where it holds one of OUR entries; a slot our run stored the ROM's address in (a relocation the build
# left UN-APPLIED: the host arm of `fork_bchange()` compiled into the blob) is left as it is — and equals the ROM's
# memory. So it is REFUSED BY NAME (`vet_no_slot_names_the_rom`): where our image is mapped ROM -> ours at entry
# (the queue, the recording — and every delivery laid into the run is), NO SLOT HOLDS A ROM ADDRESS OF THE REGISTRY
# where our run ends unless our own code put it there; and where it is mapped at exit alone (the glue: below), no
# slot holds one THE MACHINE DID NOT COME WITH in one of those slots, nor the call in its arguments — a displaced,
# restored or handed-in value travels, a fresh one is our installer's. (What that leaves: an installer that stores the ROM's glue over a machine
# already holding it. Held by the installers' own test, off the vectors: `test_aes_irq.py`.)
# THE PLACES ARE THE REGISTRY'S (`aes_event.CODE_RELOCATIONS`: declared beside the slots; `code_relocations` reads
# it for one run), each mapped at the same three moments:
#   * THE FORK QUEUE'S CODE SLOTS — those thirty-two longwords: OUR image at our run's entry, ROM -> ours, and OUR
#     final image BACK before the kit compares it (`RomBench._call`); a DELIVERY laid into our run
#     (`deliveries_for_our_shore`): what it found and what it wrote; a slice's MARK, where the two memories are
#     compared mid-run (`_differing_at_a_mark`).
#   * APPL_TRECORD'S BUFFER — forker's recorder copies each entry it runs OUT of the queue, code and all ($fe4c8e), and
#     MERGES a tick into the record before the cursor by comparing that record's code with tchange's own address. So
#     the records of the recording so far (`recorded_code_slots`: back from the cursor, while each holds a fork
#     function's code) are mapped ROM -> ours at entry — our forker's compare then finds OUR tchange — and they, with
#     every record our run wrote (`_records_written`: from the cursor it found to the one it left), ours -> ROM
#     before the compare.
#   * THE GLUE THE AES HANDS THE VDI (`aes_event.GLUE_CODES`): on target gsx_setmb names OUR button and motion glue.
#     AT EXIT ONLY, ours -> ROM: the machine a row starts from holds the ROM's glue in the VDI's vectors, and a vex
#     call hands what it DISPLACED to wherever its caller's contrl lies (measured: vex_butv's row, the caller's own
#     contrl at $76026) — a displaced value travels, so our image at entry is the ROM-made machine as it is, and
#     what our run stored of our own entries is given the ROM's names before the compare.
FORK_CODE_SLOTS = aes_event.FORK_CODE_SLOTS


@functools.cache
def fork_relocation(elf, symbol):
    """`{a fork function's ROM address: its entry in elf}` (`aes_event.FORK_ENTRY_SYMBOLS`) for a run of `symbol` on
    that blob — empty for a build that links none of them."""
    if symbol is None:                  # a watch made for no routine's run
        return {}
    placed = _placed(elf)
    return {function: placed[entry] for function, entry in aes_event.FORK_ENTRY_SYMBOLS.items() if entry in placed}


def glue_code_slots():
    """The longwords a glue's address lies in once gsx_setmb has handed it to the VDI (above)."""
    return aes_event.GLUE_CODES.slots


@functools.cache
def glue_relocation(elf):
    """`{a glue's ROM address: its entry in elf}` — empty for a build that links none."""
    placed = _placed(elf)
    return {rom: placed[entry] for rom, entry in aes_event.GLUE_CODES.symbols.items() if entry in placed}


@functools.cache
def text_site_relocation(elf, symbol):
    """`{a site of the ROM's GEMDOS glue: where the blob's own `.S` has it}` (`aes_event.TEXT_SITES`) for a run of
    `symbol` on the blob `elf` — FOR A RUN THAT CAN PARK ONE: a `.S` entry's own (`aes_event.TEXT_SITE_ENTRIES`), or
    a declared C caller's on the SHIPPED blob, where it reaches the `.S` through its thunk
    (`aes_event.TEXT_SITE_CALLERS`: sndcli, and ldaccs through it). Empty for every other run: the C twin, on
    either blob, parks the ROM's own sites as the data they are (a C function has no return site of that shape) —
    compared as they stand."""
    shipped = Path(elf).resolve() == transcription.SHIPPED_ELF.resolve()
    through_the_thunk = (*aes_event.TEXT_SITE_CALLERS, *aes_event.TEXT_SITE_CALLERS_CALLERS)
    parks_a_site = symbol in aes_event.TEXT_SITE_ENTRIES or (shipped and symbol in through_the_thunk)
    placed = _placed(elf)
    return {rom: placed[site] for rom, site in aes_event.TEXT_SITES.symbols.items() if site in placed and parks_a_site}


def vet_no_register_names_the_rom(symbol, regs, mapping):
    """THE SLOTS' RULE (`vet_no_slot_names_the_rom`) FOR THE REGISTER FILE, asked before it is mapped back: no
    register our run leaves holds the ROM's own address of a text site the build has a label for."""
    named = [(name, regs[name]) for name in emu.REPORTED_REGS if regs.get(name) in mapping]
    assert not named, (
        f"{symbol}: OUR run left THE ROM'S OWN text site {named[0][1]:#x} in {named[0][0].upper()} — the `.S` this build "
        f"links has its own (`aes_event.TEXT_SITES`): a relocation left un-applied in the build")


def _entries_placed(elf, symbols):
    """`{a ROM routine: the entry of the blob `elf` that stands for it}` over `symbols` (a registry declaration's) —
    without the routines the build links no entry for."""
    placed = _placed(elf)
    return {rom: placed[entry] for rom, entry in symbols.items() if entry in placed}


@functools.cache
def screen_manager_relocation(elf):
    """`{the ROM's ctlmgr: the blob's own entry}` (`aes_event.SCREEN_MANAGER_ENTRY`) — empty for a build that links
    no screen manager. FOR EVERY RUN OF SUCH A BUILD: its ictlmgr hands pstart that entry (the PD's p_ldaddr, and the
    frame psetup lays at the top of the process's stack), so a machine of the build's holds it wherever the ROM's
    holds `$fe49d2` — at a run's entry as where it ends."""
    return _entries_placed(elf, aes_event.SCREEN_MANAGER_ENTRY.symbols)


@functools.cache
def door_relocation(elf, what):
    """`{the ROM's routine: the blob's own entry}` for the part `what` of THE TRAP DOOR'S THREE (`aes_event.THE_TRAP_DOOR`:
    the GEM trap's vector, the critical-error vector, a loaded program's first-entry frame) — empty for a build that
    links no entry for it. FOR EVERY RUN OF SUCH A BUILD, WHERE IT ENDS — AND, FOR THE GEM TRAP'S VECTOR, AT ITS ENTRY
    TOO (the full flip, `aes_event`): its install_trap2 and retake store its own trap handler, its retake and takeerr
    hand Setexc its own crit_err, its sndcli hands pstart its own gotopgm — and a door machine came with all three."""
    declared, = [part for part in aes_event.THE_TRAP_DOOR if part.what == what]
    return _entries_placed(elf, declared.symbols)


@functools.cache
def stored_by_gem_entry_relocation(elf, what):
    """`{the ROM's routine: the blob's own entry}` for one of THE THREE gem_entry STORES BY VALUE
    (`aes_event.STORED_BY_GEM_ENTRY`: justretf into `$947a`, the tick glue into `$947e` — and on, by gsx_tick, into the
    VDI's tick vector and the AES's contrl —, ub_trampoline into `$8c32` and the desk's USERBLKs) — empty for a build
    that links no entry for it. FOR EVERY RUN OF SUCH A BUILD, WHERE IT ENDS (band 5 wave 4, slice B: its own
    gem_entry stores its own three; the full flip put them in the DOOR a takeover maps: STATUS AWAITING (23), F-2) —
    and THE TRAMPOLINE AT A RUN'S ENTRY TOO since band 6 W3a stage 3 (`aes_event.USERBLK_TRAMPOLINE_SLOT`)."""
    declared, = [each for each in aes_event.STORED_BY_GEM_ENTRY if each.what == what]
    return _entries_placed(elf, declared.symbols)


A_RECORD = "a record of appl_trecord's buffer"
# One relocation of the registry AS ONE RUN READS IT: `what` it is, the longwords it lies in, `{the ROM's routine:
# its entry in the blob}`, and whether our image is mapped at the run's entry too.
Relocation = namedtuple("Relocation", "what slots mapping at_entry", defaults=(True,))


def code_relocations(elf, symbol):
    """THE REGISTRY (`aes_event.CODE_RELOCATIONS`) for a run of `symbol` on the blob `elf`: a `Relocation` each —
    the fork queue's (`fork_relocation`), the glue's, the GEMDOS glue's text sites, the screen manager's entry
    (`screen_manager_relocation`), the trap door's three (`door_relocation`), gem_entry's three by-value stores
    (`stored_by_gem_entry_relocation`) and the Line-F call table the handler's copy indexes (`aes_event.LINEF_TABLE_SLOT`,
    the binding's: at a run's entry). The one reading every site that
    maps a code address makes: a run's entry and exit, a delivery, a mark. A relocation whose slots are WALKED FROM
    THE MACHINE (a program's first-entry frame) declares none: `slots_of` finds them over the memory it is asked of."""
    mapped = {aes_event.FORK_CODES.what: (FORK_CODE_SLOTS, fork_relocation(elf, symbol)),
              aes_event.GLUE_CODES.what: (glue_code_slots(), glue_relocation(elf)),
              aes_event.TEXT_SITES.what: (aes_event.TEXT_SITES.slots, text_site_relocation(elf, symbol)),
              aes_event.SCREEN_MANAGER_ENTRY.what: (aes_event.SCREEN_MANAGER_ENTRY.slots, screen_manager_relocation(elf)),
              **{part.what: (part.slots, door_relocation(elf, part.what)) for part in aes_event.THE_TRAP_DOOR},
              **{each.what: (each.slots, stored_by_gem_entry_relocation(elf, each.what)) for each in aes_event.STORED_BY_GEM_ENTRY},
              aes_event.LINEF_TABLE_SLOT.what: (aes_event.LINEF_TABLE_SLOT.slots, _entries_placed(elf, aes_event.LINEF_TABLE_SLOT.symbols))}
    declared = {each.what: each.at_entry for each in aes_event.CODE_RELOCATIONS}
    assert sorted(mapped) == sorted(declared), "a relocation the registry declares is mapped by no site"
    return tuple(Relocation(what, *mapped[what], at_entry) for what, at_entry in declared.items())


def slots_of(relocation, memory, base=0):
    """THE LONGWORDS `relocation` LIES IN over `memory` (`aes_event.slots_over`) — for one walked from the machine,
    only over a whole machine (`base` 0: a run of bytes laid somewhere holds no UDA to walk from)."""
    if relocation.what in aes_event.SLOTS_WALKED_FROM_THE_MACHINE and (base or len(memory) < addrs.ST_RAM_BYTES):
        return ()
    return aes_event.slots_over(relocation, memory)


def _backwards(mapping):
    return {entry: rom for rom, entry in mapping.items()}


def mapped_back(memory, relocations):
    """`memory` — an image OUR shore left, or holds at a stop — with every code slot of `relocations` GIVEN THE ROM'S
    NAME, in place: what our shore's memory is compared with the ROM's as (the one spelling: where a run ends on the
    kit's path, at a stop of the dispatcher's watch, where two machines' runs end). The memory."""
    for relocation in relocations:
        map_code_slots(memory, slots_of(relocation, memory), _backwards(relocation.mapping))
    return memory


BUS_LONG_MASK = 0xFFFFFFFF


def _long_at(memory, at):
    return int.from_bytes(memory[at:at + aes.LONG_BYTES], "big")


def map_code_slots(memory, slots, mapping, base=0):
    """The longwords `slots` of `memory` — a run of bytes that begins at the address `base` — mapped IN PLACE by
    `mapping`: each slot that lies whole inside it and holds one of the mapping's keys."""
    for slot in slots:
        if base <= slot and slot + aes.LONG_BYTES <= base + len(memory):
            code = _long_at(memory, slot - base)
            if code in mapping:
                memory[slot - base:slot - base + aes.LONG_BYTES] = mapping[code].to_bytes(aes.LONG_BYTES, "big")
    return memory


def map_registers(regs, mapping):
    """The register file `regs` our run left, mapped IN PLACE by `mapping`: each register that holds one of its keys.
    For the GEMDOS glue's text sites alone (`aes_event.TEXT_SITES`): `__DOS` leaves by `jmp (a0)`, so the site it
    parked is in A0 where the routine returns — the ROM's on one shore, the `.S`'s own on the other, and a
    transcription is held to the WHOLE register file."""
    for name in emu.REPORTED_REGS:
        if regs.get(name) in mapping:
            regs[name] = mapping[regs[name]]
    return regs


def map_fork_codes(memory, mapping, base=0):
    """...the fork queue's code slots (`map_code_slots`)."""
    return map_code_slots(memory, FORK_CODE_SLOTS, mapping, base)


# The most records a recording is walked back over: appl_trecord's count is a word, and no session records more than
# a handful — a bound for a walk over memory that is not a recording's at all.
MOST_RECORDS_WALKED = 0x1000


def _recording_cursor(memory):
    """Where appl_trecord's next record goes over `memory` — None while nothing records."""
    if not case.word_in(memory, aes.AES_GL_RECD):
        return None
    return case.long_in(memory, aes.AES_RECORD_CURSOR) & aes.OS_BUS_ADDR_MASK


def recorded_code_slots(memory, codes):
    """The code longwords of THE RECORDING SO FAR over `memory`: of each record back from the cursor while it holds
    one of `codes` (a fork function's address) — the buffer's start is appl_trecord's own local, so the records are
    told by what they hold. None while nothing records."""
    cursor, slots = _recording_cursor(memory), []
    if cursor is None:
        return ()
    record = cursor - aes.FORK_ENTRY_BYTES
    while record >= 0 and len(slots) < MOST_RECORDS_WALKED and _long_at(memory, record + aes.FORK_CODE) in codes:
        slots.append(record + aes.FORK_CODE)
        record -= aes.FORK_ENTRY_BYTES
    return tuple(slots)


def _records_written(memory, cursor_found):
    """The code longwords of the records a run wrote: from the cursor it found (`cursor_found`: None for a run
    begun while nothing recorded) to the one it left in `memory` — which it leaves where it is when a recording ends."""
    if cursor_found is None:
        return ()
    cursor_left = case.long_in(memory, aes.AES_RECORD_CURSOR) & aes.OS_BUS_ADDR_MASK
    assert 0 <= cursor_left - cursor_found <= MOST_RECORDS_WALKED * aes.FORK_ENTRY_BYTES, (
        f"the recorder's cursor went from {cursor_found:#x} to {cursor_left:#x} in one run: no recording's")
    return tuple(record + aes.FORK_CODE for record in range(cursor_found, cursor_left, aes.FORK_ENTRY_BYTES))


def _pokes_for_our_shore(pokes, relocations):
    mapped = {}
    for at, data in pokes.items():
        data = bytearray(data)
        for relocation in relocations:
            map_code_slots(data, relocation.slots, relocation.mapping, at)
        mapped[at] = bytes(data)
    return mapped


def deliveries_for_our_shore(delivered, elf, symbol):
    """`delivered` (`aes_event.deliveries`' `{ordinal: (found, wrote)}`, the ROM's interrupts over the ROM's memory) as
    they are laid into a run of `symbol` on the blob `elf`: every code address of the registry they found and wrote,
    relocated (above)."""
    relocations = [relocation for relocation in code_relocations(elf, symbol) if relocation.mapping and relocation.at_entry]
    if not delivered or not relocations:
        return delivered
    return {ordinal: (_pokes_for_our_shore(found, relocations), _pokes_for_our_shore(wrote, relocations))
            for ordinal, (found, wrote) in delivered.items()}


def _a_code_relocated(at, ours, original, relocations):
    """Is the byte at `at`, where two memories differ, inside a slot of the registry that holds on our shore the
    image of what the ROM's holds?"""
    return any(slot <= at < slot + aes.LONG_BYTES and relocation.mapping.get(_long_at(original, slot)) == _long_at(ours, slot)
               for relocation in relocations for slot in slots_of(relocation, original))


# WHAT A RUN OF OURS CAME WITH, per relocation (`what_came_with`): the ROM addresses that may stand in ANY slot of it
# where the run ends (`anywhere`), and those that may stand ONLY WHERE THEY STOOD (`where_it_stood`: `{slot: address}`).
CameWith = namedtuple("CameWith", "anywhere where_it_stood", defaults=(frozenset(), {}))
NOTHING_CAME = CameWith()
THE_TRAP_DOOR_S_OWN = frozenset(part.what for part in aes_event.THE_TRAP_DOOR)


def what_came_with(memory, relocations, handed=frozenset()):
    """`{what: CameWith}` for a run of ours about to be entered over `memory`: WHAT MAY TRAVEL. A ROM address the
    CALL WAS HANDED as an argument (`handed`: forkq queues the code it is handed, gsx_setmb installs the routines it
    is handed — the case's own values, on both shores) may stand in any slot. For a relocation MAPPED AT EXIT ALONE,
    what its slots held at entry too: anywhere for a vector our run may displace and restore (the VDI's hold the
    ROM's glue, which the ROM's own gem_main installed) — but FOR THE TRAP DOOR'S THREE (`THE_TRAP_DOOR`: `$88`, a
    program's first-entry frame, `$404`) ONLY IN THE SLOT THAT HELD IT: no routine moves one of those from a slot to
    another, so the ROM's gotopgm in a frame OUR run laid is our store, whatever an earlier program's frame holds."""
    came = {}
    for relocation in relocations:
        stood = {} if relocation.at_entry else {slot: _long_at(memory, slot) for slot in slots_of(relocation, memory)
                                                if _long_at(memory, slot) in relocation.mapping}
        in_place = relocation.what in THE_TRAP_DOOR_S_OWN
        came[relocation.what] = CameWith((handed & frozenset(relocation.mapping)) | (frozenset() if in_place else frozenset(stood.values())),
                                         stood if in_place else {})
    return came


def vet_no_slot_names_the_rom(symbol, memory, relocations, came_with=None, foreign=None):
    """THE RULE (above), asked where our run of `symbol` has just ended, BEFORE its image is mapped back: no slot
    of the registry holds the ROM's own address of a routine the build has an entry for — but an address the run
    CAME WITH (`came_with`: `what_came_with`'s `{what: CameWith}` — an argument the call was handed and, for a
    relocation not mapped at entry, what its slots held at the run's entry: anywhere, or for the door's own in that
    very slot) — and but for THE CODE A FOREIGN PROCESS
    STORED (`foreign`: `{slot: code}`, `aes_switching.Switching.foreign_codes` — a slot the ROM's own code wrote
    inside a foreign window of a run that switches, while it still holds that code: the ROM's chkkbd or the ROM's
    glue queued it, no relocation of ours). Refused by name."""
    foreign = foreign or {}
    for relocation in relocations:
        came = (came_with or {}).get(relocation.what, NOTHING_CAME)
        named = [(slot, _long_at(memory, slot)) for slot in slots_of(relocation, memory)
                 if _long_at(memory, slot) in relocation.mapping and _long_at(memory, slot) not in came.anywhere
                 and came.where_it_stood.get(slot) != _long_at(memory, slot)
                 and foreign.get(slot) != _long_at(memory, slot)]
        assert not named, (
            f"{symbol}: OUR run left THE ROM'S OWN address {named[0][1]:#x} in {relocation.what} (the longword at "
            f"{named[0][0]:#x}{f', and {len(named) - 1} more' if len(named) > 1 else ''}) — no slot of it held that "
            f"address when our run was entered (for the trap door's own: not THAT slot), so OUR CODE stored the ROM's: a relocation left un-applied in the "
            f"build (the host's spelling of a code address compiled for the target). On iron our forker or the VDI's "
            f"interrupt would `jsr` that address")


NOT_A_PARKED_RUN = "the register check skipped for a run that is not of the parked kind, or one whose answer is compared"


def _parks(watch):
    """Is `watch` (a measurement's watch of OUR run, or None) a run of THE PARKED KIND (`aes_event.Switches.parks`)?"""
    switches = getattr(watch, "switches", None)
    return bool(getattr(switches, "parks", False))


class RomBench(rom_bench.RomBench):
    """The kit's bench, OUR run's memory relocated at the two moments it meets the ROM's (above): the fork queue's
    codes and the recording's ROM -> ours as our run is entered, and they and the glue's ours -> ROM in the image it
    leaves, before anything compares it."""

    _put_back = ()                      # the spans of the row being measured that our run's image is given back
    _x_flag_declared = False            # the row being measured declares its X flag differs (`measure`)
    _screen_manager_ours = False        # the row being measured names the screen manager's spans (`aes_takeover`)
    _dropped_now = ()                   # the drops of the row being measured (`measure`): a foreign stack's put back
    screen_manager_left = None          # ...and what our last such run left in them: `{span's lo: bytes}`

    def measure(self, entry, symbol, *args, dropped=(), **kwargs):
        """...and THE DISPATCHER'S OWN STACK put back as our run found it, for a row that drops it by name
        (`spans_put_back`): a switch runs on that stack and leaves it dead — and a build whose frames there are not
        the ROM's stores bytes the ROM's run never did, which no drop may name (a drop is of what the ORIGINAL
        wrote). Put back, what differs there is exactly what the ROM's run stored: the row's named, vetted drop. How
        DEEP our build goes on it is held where it is measured (the dispatcher's own battery).
        ONLY WHAT OUR RUN PUSHED IS PUT BACK (`_pushed_from_the_top`): the frames it stored down from the stack's
        top. A store of ours anywhere else in the span — a word parked at a wrong address under its frames — stays
        in the image, and differs."""
        self._put_back = put_back_for(dropped)
        # ...AND THE X FLAG A ROW DECLARES (`aes_switching.THE_X_FLAG_ALONE`): named among the row's drops and taken
        # OUT of what the kit drops — no byte is left out of the compare. `_call` flips the one bit in the image our
        # run leaves, and the byte is compared whole.
        self._x_flag_declared = any(drop in aes_switching.THE_X_FLAG_ALONE for drop in dropped)
        compared = tuple(drop for drop in dropped if drop not in aes_switching.THE_X_FLAG_ALONE)
        # ...AND THE SCREEN MANAGER MADE OURS, for a row that names its two spans (`aes_takeover`): `_call` lays our
        # build's own context and frames there as our run is entered, and puts the machine's back before the compare.
        self._screen_manager_ours = aes_takeover.named_in(dropped)
        # ...AND THE STACK OF A PROCESS WHOSE ROM TEXT RUNS OVER OUR AES PUT BACK AS THE MACHINE CAME WITH IT, for a
        # row whose run enters it (band 6's binding: the desk's; `aes_switching.FOREIGN_STACK_WHYS`): what then
        # differs there is what the ROM's run stored.
        self._dropped_now = tuple(dropped)
        try:
            if _parks(kwargs.get("watch")):
                return self._measure_parked(entry, symbol, *args, dropped=compared, **kwargs)
            return super().measure(entry, symbol, *args, dropped=compared, **kwargs)
        finally:
            self._put_back, self._x_flag_declared, self._screen_manager_ours, self._dropped_now = (), False, False, ()

    def _measure_parked(self, entry, symbol, args=(), regs=None, pokes=None, psg_seed=None, hw_seed=None, io_seed=None,
                        returns=4, staged_entry=(0, 0), schedule=None, dropped=(), watch=None, original_watch=None):
        """THE KIT'S `measure`, LESS ITS RETURN'S TWO VETS, FOR A RUN OF THE PARKED KIND ALONE (band 6 W3b; the user's
        ruling of 2026-10-28: "tier3's own bench subclass skips the callee-saved register check a parked run can't
        satisfy" — no kit line moved). Such a run never returns: its watch ends it where its process stands parked
        (`aes_switching.Switching._parked`), so neither the callee-saved file nor D0 is a return's — every other
        comparison is the kit's own (`_both_sides`: the image, the streams, the odd accesses, the refusals, the
        dropped spans held to the original's ledger). REFUSED BY NAME for any other run (`_parks`)."""
        assert _parks(watch) and not returns, f"{symbol}: {NOT_A_PARKED_RUN}"

        def run_ours(image):
            return self._call(image, symbol, args, io_seed=rom_bench._bench_io_seed(io_seed), schedule=schedule, watch=watch)

        self._vet_pokes_are_clear_of_the_blob(symbol, pokes)
        return self._both_sides(entry, symbol, dict(regs or {}), pokes, (psg_seed, hw_seed, io_seed), run_ours,
                                lambda _ours, _original_registers: None, staged_entry, schedule=schedule, dropped=dropped,
                                original_watch=original_watch)

    def _call(self, image, symbol, *args, **kwargs):
        relocations = [relocation for relocation in code_relocations(self.elf, symbol) if relocation.mapping]
        forks = fork_relocation(self.elf, symbol)
        cursor_found = _recording_cursor(image) if forks else None
        recorded = recorded_code_slots(image, forks) if forks else ()
        _mapped_at_entry(image, relocations)
        map_code_slots(image, recorded, forks)
        handed = frozenset(int(word) & BUS_LONG_MASK for word in (args[0] if args else kwargs.get("args", ())))
        came_with = what_came_with(image, relocations, handed)
        found = {(lo, hi): bytes(image[lo:hi]) for lo, hi in self._put_back}
        foreign_stacks = {_whole_stack_of(why): None for _lo, _hi, why in self._dropped_now
                          if why in aes_switching.FOREIGN_STACK_WHYS}
        foreign_stacks = {span: bytes(image[slice(*span)]) for span in foreign_stacks}
        # ...AND THE DESK'S G_USERDEF STACK, WHOLE, for a row that drops a span of it (the user's ruling of 2026-10-26,
        # `aes_switching.USERDEF_STACK_WHY`): the block under the top THIS machine holds, as our run found it — what
        # then differs there is what the ROM's run stored, the row's named drop; what our deeper frames alone stored
        # is the exemption (its standing filler-byte pin: `test_desk_w3a_stage3.py`)
        if aes_switching.names_the_userdef_stack(self._dropped_now):
            block = aes_switching.userdef_stack_block(image)
            foreign_stacks[block] = bytes(image[slice(*block)])
        # THE SCREEN MANAGER MADE OURS (`aes_takeover`: what our build's own run through the machine's history left
        # of its context and its frames, made before this measurement began) — laid over the two spans, which the
        # machine came with holding the ROM's ctlmgr's.
        came_with_the_rom_s = {}
        if self._screen_manager_ours:
            for lo, as_ours in aes_takeover.ours_over(self, image).items():
                came_with_the_rom_s[lo] = bytes(image[lo:lo + len(as_ours)])
                image[lo:lo + len(as_ours)] = as_ours
            if kwargs.get("watch") is not None:            # ...and held from here, not from the watch's first stop
                kwargs["watch"].hold_the_manager_s_spans(image)
        # OUR RUN ALONE, PROFILED (`OUR_RUN`): inside a measurement that profiles both runs (a (V) row's) the tally
        # so far is the original's, taken off; for any other row the profile is this run's own.
        within = bool(_PROFILING)
        if not within:
            emu.prof_reset()
            emu.prof_enable(True)
        before, before_declared = (_cycles_in(AES_OWN_SPANS), _cycles_in(DECLARED_SPANS)) if within else (0, 0)
        before_back_edge = _cycles_in(BACK_EDGE_SPANS) if within else 0
        our_switch, door_at_entry = our_selector_switch(self), behind_our_door(image, self)
        in_the_rom_s_before = emu.prof_cycles(*GEM_SELECTOR_SWITCH) if within else 0
        in_ours_before = emu.prof_cycles(*our_switch) if within and our_switch else 0
        try:
            with aes_event.profile_held(f"our run of `{symbol}` (`tier3.RomBench._call`)"):
                ours = super()._call(image, symbol, *args, **kwargs)
        finally:
            OUR_RUN.append(OurRun(symbol, _cycles_in(AES_OWN_SPANS) - before, within,
                                  _cycles_in(DECLARED_SPANS) - before_declared))
            THROUGH_THE_TABLE_RUN.append(ThroughTheTableRun(_cycles_in(BACK_EDGE_SPANS) - before_back_edge,
                                                            before_back_edge if within else None))
            in_ours = (emu.prof_cycles(*our_switch) if our_switch else 0) - in_ours_before
            in_the_rom_s = emu.prof_cycles(*GEM_SELECTOR_SWITCH) - in_the_rom_s_before
            if not within:
                emu.prof_enable(False)
        DOOR_SPLIT.append(DoorSplit(symbol, door_at_entry, behind_our_door(ours.image, self), in_ours, in_the_rom_s,
                                    in_the_rom_s_before if within else None))
        vet_who_ran_the_selector_switch(DOOR_SPLIT[-1])
        if found:
            stored = stored_by_the_run_just_made(ours.image)
            for (lo, hi), as_found in found.items():
                pushed_from = _pushed_from_the_top(stored, lo, hi)
                ours.image[pushed_from:hi] = as_found[pushed_from - lo:]
        # ...and THE SCREEN MANAGER'S STACK PUT BACK AS THE MACHINE CAME WITH IT, what our run left in the two spans
        # kept (`screen_manager_left`: what a later machine of this history is made ours from). What then differs
        # from the ROM's image in the stack is exactly what the ROM's run stored: the row's named drop. ITS SAVED
        # CONTEXT IS NOT PUT BACK: the ROM's savestate stores every byte of it whenever its screen manager parks,
        # so the row drops it WHOLE (held by name where the measurement begins: `screen_manager_made_ours`) and a
        # put-back there would be seen by nothing (it was made, and the mutant that dropped it survived: FLIP 4's
        # review).
        if came_with_the_rom_s:
            if kwargs.get("watch") is not None:            # ...the screen manager's last turn to where the run ends
                kwargs["watch"].vet_the_manager_s_spans_stood(ours.image, "where the run ends")
            self.screen_manager_left = {lo: bytes(ours.image[lo:lo + len(held)]) for lo, held in came_with_the_rom_s.items()}
            stack_lo = aes_takeover.spans_of(ours.image).stack[0]
            ours.image[stack_lo:stack_lo + len(came_with_the_rom_s[stack_lo])] = came_with_the_rom_s[stack_lo]
        for span, as_found in foreign_stacks.items():   # ...and the stack of each process whose ROM text ran over
            ours.image[slice(*span)] = as_found        # our AES (the desk's): two builds' AES frames under its own
        written = _records_written(ours.image, cursor_found)
        vet_no_slot_names_the_rom(symbol, ours.image, relocations, came_with,
                                  getattr(kwargs.get("watch"), "foreign_codes", None))
        vet_no_slot_names_the_rom(symbol, ours.image, [Relocation(A_RECORD, recorded + written, forks)], {A_RECORD: CameWith(handed)})
        mapped_back(ours.image, relocations)
        for relocation in relocations:
            if relocation.what == aes_event.TEXT_SITES.what:
                vet_no_register_names_the_rom(symbol, ours.regs, relocation.mapping)
                map_registers(ours.regs, _backwards(relocation.mapping))
            # ...and the critical-error handler, for the `.S` entries that hand it to Setexc — the BIOS's dispatcher
            # comes back with its argument in D1, and a transcription is held to the whole file. (No vet of the
            # registers here: the handler a Setexc DISPLACED is the machine's, the ROM's own on a ROM-made one, and
            # travels in D0 by right; the slots' vet above is what refuses an operand left the ROM's.)
            if relocation.what == aes_event.CRITICAL_ERROR_VECTOR.what and symbol in aes_event.CRITICAL_ERROR_ENTRIES:
                map_registers(ours.regs, _backwards(relocation.mapping))
        map_code_slots(ours.image, recorded + written, _backwards(forks))
        if self._x_flag_declared:
            ours.image[aes_switching.X_FLAG_AT] ^= aes_switching.X_FLAG
        return ours


# How many bytes of a frame may lie unstored between two stores of one run's frames: A LONGWORD — measured on the
# one row that asks (dsptch's yield: our frames store [$8b2a, $8c1a) but for a slot of four bytes and one of two that
# GCC allocated and never stored). A store further than that under the frames is no part of them.
MOST_UNSTORED_FRAME_BYTES = aes.LONG_BYTES


def stored_by_the_run_just_made(memory):
    """The addresses the bench run that has just ended stored at (its write ledger, read over `memory`)."""
    return emu.bench_writes(memory)[0].keys()


def _pushed_from_the_top(stored, lo, hi):
    """Where the frames a run PUSHED on the stack `[lo, hi)` begin: the lowest address of the unbroken run of bytes
    it stored (`stored`: its write ledger) down from the top — `hi` for a run that pushed nothing there. A frame's
    slot the build allocated and never stored breaks the run no further than `MOST_UNSTORED_FRAME_BYTES`."""
    at, unstored = hi, 0
    for address in range(hi - 1, lo - 1, -1):
        if address in stored:
            at, unstored = address, 0
        else:
            unstored += 1
            if unstored > MOST_UNSTORED_FRAME_BYTES:
                break
    return at


# WHAT OUR RUNS SPENT IN THE AES'S OWN ROM, since `measure` last looked: one `OurRun` per run of ours a measuring
# path made (`RomBench._call`) — `in_the_aes` its cycles at the PCs of AES_OWN_SPANS, `profiled_with_the_original`
# whether the measurement profiles both runs itself. What THE GENERAL GUARD reads (`vet_our_run_kept_out_of_the_aes`).
OurRun = namedtuple("OurRun", "symbol in_the_aes profiled_with_the_original in_declared_spans")
OUR_RUN = []
# ...and, of each such run, what it spent in THE ROM TEXT A DECLARED CALL THROUGH THE TABLE ENTERS (band 6 W3a: inf_show's
# Line-F word of hndl_msg, `aes_desk_w3a.CALLS_THROUGH_THE_TABLE`): `ThroughTheTableRun(ours, the original's)` — the
# original's where the measurement profiles both runs (None else). What `vet_the_back_edge` reads.
ThroughTheTableRun = namedtuple("ThroughTheTableRun", "ours the_original_s")
THROUGH_THE_TABLE_RUN = []
BACK_EDGE_SPANS = aes_desk_w3a.back_edge_spans()
# WHO RAN THE SELECTOR SWITCH in a kit call of ours (`RomBench._call`), since `measure` last looked: whether the GEM
# trap's vector held OUR handler as the run was entered and where it ended (before anything is mapped back), our
# run's cycles in OUR selector switch and in THE ROM'S, and — where the measurement profiles both runs — the ROM's
# run's in its own (None where the original's run was not profiled).
DoorSplit = namedtuple("DoorSplit", "symbol ours_at_entry ours_where_it_ends in_ours in_the_rom_s the_rom_s_run_in_its_own")
DOOR_SPLIT = []
# THE ROUTINES WHOSE OWN RUN MOVES THE VECTOR (the comment at `OUR_GEM_TRAP`), each set HELD EXACTLY by the vet below
# — a routine that does and is not named is refused, and so is one named that does not:
#   * TAKES THE DOOR AND TRAPS BEHIND IT — entered over a machine whose `$88` is not ours (nor the ROM's AES's: that
#     one is mapped at entry) and spending cycles in our selector switch. NONE SINCE THE FULL FLIP: until it
#     sh_tographic's row was the one (its retake stored our handler over the ROM's, and six VDI calls followed) —
#     that row is entered behind ours now, as every row is. The set stands, empty, for the next such row.
#   * GIVES THE DOOR BACK — entered with ours in `$88` and ending with another value there: restore_trap2, as the
#     `.S` the target ships and as its C twin (their rows' machine is "GEM up": the ROM's handler in `$88`, ours as our
#     run is entered — and both shores leave the VDI's own entry there, the value `$8c2a` holds).
THE_DOOR_TAKEN_BY_THE_ROW_S_OWN_RUN = frozenset()
THE_DOOR_GIVEN_BACK_BY_THE_ROW_S_OWN_RUN = frozenset({"aes_restore_trap2", "aes_rom_restore_trap2"})


def vet_who_ran_the_selector_switch(split):
    """WHO RAN THE SELECTOR SWITCH in one kit call of ours (a `DoorSplit`), refused by name: THE ROM'S SWITCH RAN NO
    CYCLE OF OUR RUN (the full flip: `$88` is the build's at every run's entry, and no store of ours puts the ROM's
    back); where the GEM trap's vector never held our handler, OUR SWITCH RAN NO CYCLE either; a run that took the
    door itself and trapped behind it, or gave the door back, is of a routine that is said to — and a routine said
    to give it back does; and wherever both runs were profiled, THE TWO RUNS TOOK THE SAME `trap #2`s through a
    selector switch — ours through ours, the same bytes — to the cycle."""
    who = f"{split.symbol}: WHO RAN THE SELECTOR SWITCH —"
    assert not split.in_the_rom_s, (
        f"{who} our run spent {split.in_the_rom_s} cycles in THE ROM'S selector switch: `$88` is the build's own at "
        f"every run's entry (`aes_event.GEM_TRAP_VECTOR`), so a `trap #2` of ours reached the ROM's handler through a "
        f"vector the ROM's code put back, or one left unmapped")
    if not (split.ours_at_entry or split.ours_where_it_ends):
        assert not split.in_ours, f"{who} our run spent {split.in_ours} cycles in OUR selector switch and `$88` never held our handler"
    if split.in_ours and not split.ours_at_entry:
        assert split.symbol in THE_DOOR_TAKEN_BY_THE_ROW_S_OWN_RUN, (
            f"{who} our run took the door itself and spent {split.in_ours} cycles in our selector switch behind it: a "
            f"row behind a door its own run took that `THE_DOOR_TAKEN_BY_THE_ROW_S_OWN_RUN` does not name")
    gave_it_back = split.ours_at_entry and not split.ours_where_it_ends
    assert gave_it_back == (split.symbol in THE_DOOR_GIVEN_BACK_BY_THE_ROW_S_OWN_RUN), (
        f"{who} our run was entered behind our door and " + ("GAVE THE DOOR BACK (`$88` holds another handler where it "
        "ends), and `THE_DOOR_GIVEN_BACK_BY_THE_ROW_S_OWN_RUN` does not name it" if gave_it_back else
        "ends behind it still, and `THE_DOOR_GIVEN_BACK_BY_THE_ROW_S_OWN_RUN` names it: a routine named and not needed"))
    if split.the_rom_s_run_in_its_own is not None:
        assert split.in_ours + split.in_the_rom_s == split.the_rom_s_run_in_its_own, (
            f"{who} our run spent {split.in_ours} cycles in our selector switch and {split.in_the_rom_s} in the ROM's, "
            f"the ROM's run {split.the_rom_s_run_in_its_own} in its own: the two runs did not take the same `trap #2`s")


def spans_put_back():
    """The `(lo, hi)` spans a row may ask our image be given back over (`RomBench.measure`): the dispatcher's stack."""
    return frozenset({aes_event.DISPATCHER_STACK})


def put_back_for(dropped):
    """...and the ones a row that drops `dropped` DOES ask for: each span it names a drop inside."""
    return tuple((lo, hi) for lo, hi in spans_put_back() if any(lo <= at and upto <= hi for at, upto, _why in dropped))


def text_span(elf):
    """`(lo, hi)`: the span of `elf` its functions lie in — where a call of our build's own returns to."""
    spans = [span for spans in _function_ranges(elf).values() for span in spans]
    return min(lo for lo, _hi in spans), max(hi for _lo, hi in spans)


def our_windows(elf, delivered=None, blocks=True):
    """The door's watch over OUR run on the blob `elf`: its door calls' entries, and the address after each `jsr` — the
    entries' twins with them (`twin_entries`), each reached from the blob's own text — and `delivered` laid at its
    calls (`DoorWindows`): AS OUR SHORE TAKES THEM, which is the caller's to have made of a row's
    (`deliveries_for_our_shore`). The build's own dispatcher is a stop inside a call, beside the ROM's
    (`our_dispatchers`): a twin that blocks is refused there by name — unless the row SWITCHES (`blocks` False: the
    watch is then the inner one of an `aes_switching.Switching`, which follows the call through the dispatcher)."""
    calls = door_calls(elf)
    return DoorWindows(calls.values(), (at + JSR_ABSOLUTE_BYTES for at in calls), delivered, twins=twin_entries(elf),
                       twins_called_from=text_span(elf), dispatchers=our_dispatchers(elf), blocks=blocks)


def the_rom_s_door_watch(symbol, entry, at_calls, blocks=True):
    """The door's watch over THE ROM'S run of the routine at `entry` whose C is `symbol`: stopped at the door's entries and
    where their Line-F words return to, `at_calls` laid at its door calls. WHICH OF ITS ARRIVALS ARE A REBOUND
    ENTRY's (any other is refused): at every entry the build has REBOUND — our run can only arrive at its twin, by
    whatever road (a call through a POINTER too: the ROM's bchange, run off the fork queue, reaches post_button by
    its Line-F word, and ours — queued by the same code — calls the twin: no call graph holds that edge) — and at a
    PENDING entry the routine reaches by the twin (`arrived_at_by_a_twin`: read off the graph)."""
    return DoorWindows(aes_event.ENTRIES, aes_event.ROM_RETURNS, at_calls,
                       rebound=rebound_entries(BUILT_ELF) | arrived_at_by_a_twin(symbol), blocks=blocks).entered_at(entry)


def our_door_watch(blob, symbol, at_calls, glue, blocks=True):
    """...and over OURS on `blob`: `at_calls` as our shore takes them (`deliveries_for_our_shore`), a twin's own row
    ENTERING its twin (no arrival at its first instruction: `DoorStops.entered_at`), each call priced out of the
    blob's own cycles less `glue` (its thunks' ranges)."""
    doors = our_windows if blocks else functools.partial(our_windows, blocks=False)
    return (doors(blob.elf, deliveries_for_our_shore(at_calls, blob.elf, symbol))
            .entered_at(_placed(blob.elf).get(symbol))
            .counting(_our_own_cycles_so_far(blob, glue), _our_glue_cycles_so_far(glue)))


def vet_the_same_door_calls(who, windows, original, handed_as=lambda handed: handed):
    """THE SAME DOOR CALLS ON BOTH SHORES — every one closed, the same entries in the same order, each handed the
    same frame: refused by name otherwise. Held on its own, before anything is priced off the calls: the second
    count takes each shore's `own_inside` off its own column, so a watch that missed a call (or counted one more)
    would price the caller's own net of other calls on each shore. `handed_as`: what our build is expected to hand,
    as a reading of the ROM's frames — the identity, but for a row that names a declared divergence a frame carries
    (`the_topped_words_as_the_c_sends_them`)."""
    windows.vet_every_call_closed(f"{who}: our run")
    original.vet_every_call_closed(f"{who}: the ROM's run")
    assert original.closed_at == windows.closed_at, (
        f"{who}: the door calls closed are {[f'{at:#x}' for at in windows.closed_at]} on our "
        f"run and {[f'{at:#x}' for at in original.closed_at]} on the ROM's, by entry and in order — the two "
        f"shores do not make the same calls, and the caller's own cycles would be net of other calls on each")
    assert handed_as(original.handed) == windows.handed, (
        f"{who}: our build handed the door {windows.handed} where the ROM's run hands "
        f"{original.handed} — a frame the image does not show")


def vet_the_windows_came_off_the_calls(who, windows, original, measured):
    """...and WHERE ANOTHER PROCESS RAN, each shore's calls are net of the same windows (`DoorWindows`; `measured`:
    the run's, its `Foreign` and its turns). On the ROM's shore every window is the AES's own text, in its own
    count; on ours a window of the ROM's process holds none of our own count and A TURN OF OUR SCREEN MANAGER none
    of the AES's ROM — its own cycles, less its thunks', are what comes off."""
    foreign, turns = foreign_of(measured), turns_of(measured)
    original.vet_its_windows_came_off(f"{who}: the ROM's run", foreign, own_in_them=foreign.in_the_aes)
    windows.vet_its_windows_came_off(f"{who}: our run", the_rom_s_windows(measured), own_in_them=sum(turn.ours for turn in turns))


# A ROW THAT SWITCHES (`aes_event.Switches`, `test/aes_switching.py`): its call leaves by the dispatcher and comes
# back by it, on both shores — ours through OUR dsptch, disp, savestate and switchto. Both runs are watched at the
# dispatcher (`aes_switching.Switching`, round the row's door watch where it has one): the row's interrupts laid at
# the same idles, the same processes entered in the same order, and every FOREIGN WINDOW — the run of another process
# than the row's, which is the ROM's own code on both shores (the snapshot's screen manager, parked by the ROM in the
# ROM's ev_multi, its program not reconstructed) — TALLIED: the whole cycles, the AES's own, and on our shore the
# blob's. THE RULE: the two shores' windows are the same windows TO THE CYCLE, whole and in the AES's text, and ours
# holds no cycle of our build; they are then in NEITHER own column (a row is priced on what its own process runs:
# the wait, the dispatch that parks it and — where no other process ran — the dispatch that wakes it), and they are
# the one place our run may execute the AES's ROM (`vet_our_run_kept_out_of_the_aes`).
#
# SINCE FLIP 4 (ctlmgr bound in C) A WINDOW IS OF ONE OF TWO KINDS, READ OFF THE RUN (`aes_switching.Switching`: whose
# code the process switchto's `rte` enters is resumed in):
#   * THE ROM'S PROCESS — the rule above, unchanged: the desk or an accessory inside a row of the screen manager's,
#     and the screen manager itself on a row left on the ROM's (`SwitchingRow.the_rom_s_screen_manager`);
#   * A TURN OF OUR SCREEN MANAGER — on a row whose machine's screen manager is OURS (`aes_takeover`). It is OUR
#     CODE: priced BY ITSELF (`Turn`: our build's own cycles inside it against the ROM's AES subtree's in the same
#     window of the ROM's run, the dispatch that hands the machine back in both), printed as a line of its own under
#     the row, held to the bar alone, and OFF BOTH OF THE CALLER'S COLUMNS as every window is. HELD: no cycle of the
#     AES's ROM inside it on our shore, and the OS both run inside it equal to the cycle (`_vet_switched_alike`).
# THE IDENTITY, per row and per shore (`vet_the_identity`): the row's own + its turns + the ROM's windows + the OS
# both run outside every window = the whole run — each term from a tally of its own.
TALLY_WHOLE, TALLY_AES, TALLY_BLOB, TALLY_GLUE = range(4)   # a window's tally: the run's cycles, the AES's own spans',
#                                                             our blob's, and our thunks' among those
# ...and, for THE DESK'S TURN (band 6 slice B0, ruling W6-R7), OUR shore's Line-F handler copy's cycles
# (`TALLY_OUR_LINE_F`: the desk's own Line-F calls and returns — our AES makes none) and on BOTH shores the cycles in
# the desk's own ROM text (`aes_desk.DESK_TEXT` and `UTILITY_TEXT`: `TALLY_OUR_DESK` on ours, `THE_ROM_S_TALLY_DESK`
# on the ROM's, whose tally is (whole, the AES's spans, the handler's copy, the desk's text)). SINCE BAND 6 SLICE F1 THE
# DESK'S TEXT IS WHAT OF IT IS STILL THE ROM'S (`aes_desk.less_the_flipped`): a flipped routine runs in our blob on our
# shore and in the ROM's AES spans on the ROM's — inside the turn's price on both, out of the text both run alike.
# ...AND, SINCE BAND 6 W3b's PREP (the user's U1 (a)), the cycles in DESKMAIN'S OWN ROM SPAN on both shores
# (`TALLY_OUR_DESKMAIN`, `THE_ROM_S_TALLY_DESKMAIN`): on a machine THE ROM BOOTED the desk is parked inside the ROM's
# deskmain frame, so its turn runs the ROM's deskmain loop on both shores — flipped or not, no harness maps a ROM frame
# onto GCC's. That loop's cycles in each desk turn are held alike on the two shores and PINNED BY ROW
# (`aes_desk_turns_pinned.PARKED_IN_THE_ROM_S_DESKMAIN`): the turn LABELLED "the desk parked in the ROM's own deskmain
# frame" once deskmain is flipped, and a turn that runs them on a row not pinned so reds — nothing passes silently.
TALLY_OUR_LINE_F, TALLY_OUR_DESK, TALLY_OUR_DESKMAIN = 4, 5, 6
OUR_TALLY_LENGTH = 7                    # (a test that counts more appends its own after these)
DESK_TEXT_SPANS = aes_desk.less_the_flipped((aes_desk.DESK_TEXT, aes_desk.UTILITY_TEXT))
DESKMAIN_ROM_SPAN = (addrs.AES_ROM_DESKMAIN, min(start for start in aes_desk.inventoried() if start > addrs.AES_ROM_DESKMAIN))
DESKMAIN_IS_FLIPPED = not any(lo <= addrs.AES_ROM_DESKMAIN < hi for lo, hi in DESK_TEXT_SPANS)
PARKED_IN_THE_ROM_S_DESKMAIN = "the desk parked in the ROM's own deskmain frame (a ROM-booted machine; the user's U1)"
PARKED_IN_DESKMAIN_OURS_AGAINST_THE_ROM_S = ("the desk parked in deskmain, OUR deskmain's turn against the ROM's (a door machine: "
                                             "the user's U1, re-read at band 6 W3b's flip, and its window of 2026-10-28)")
# What a measurement keeps of its windows AS THE ROM'S RUN MADE THEM: how many, their whole cycles, their cycles in
# the AES's own spans — of BOTH kinds (a turn of our screen manager is the ROM's ctlmgr's turn on that shore).
Foreign = namedtuple("Foreign", "windows whole in_the_aes")
NO_FOREIGN_WINDOW = Foreign(0, 0, 0)
# ONE TURN OF OUR SCREEN MANAGER inside a row (a window of ours): `ours` our build's own cycles in it (the blob's,
# less its thunks'), `the_rom_s` the ROM's own in the same window of its run (the AES's text and Line-F handler),
# `glue` our thunks' cycles in it, and `shared` what the OS both run costs inside it — the same on both shores.
# `whose`: the screen manager's — or, behind our door, AN ACCESSORY'S (`aes_switching.AN_ACCESSORY_S`, ruling W3-R3:
# its AES calls are our door, marshal, switch and routines against the ROM's; its own text is the same bytes on both
# shores and is in `shared`) — or, since band 6's slice B0 binds the Line-F table behind our door, THE DESK'S
# (`aes_switching.THE_DESK_S`, ruling W6-R7: priced as an accessory's). Priced the same way, on a line of its own,
# held to the bar by itself. THE DESK'S TEXT IS THE ROM'S ON BOTH SHORES and runs inside the AES's own spans on ours
# too, so its turn is priced on what the two shores do NOT both run: `the_rom_s` the ROM's AES-span cycles less those
# our shore spent there (the desk's text, the ROM's leaves it calls, the handler copy its own Line-F calls run), and
# `shared` everything of ours that is not the blob — held: the OS both run equal, and the desk's text alike.
# `in_deskmain`: a desk turn's cycles in deskmain's own ROM span ON THE ROM'S SHORE (the ROM's loop: U1's pinned figure);
# ...and `ours_in_deskmain` (band 6 W3b's flip): ITS cycles there on our shore — the ROM's loop's own where the desk is parked
# in the ROM's deskmain on both shores (equal: held), 0 where our shore's machine parks it in OUR deskmain (a door machine,
# the user's window of 2026-10-28: its turn is our deskmain's, compared with the ROM's loop in `in_deskmain`).
Turn = namedtuple("Turn", "ours the_rom_s glue shared line_f whose in_deskmain ours_in_deskmain",
                  defaults=(0, aes_switching.THE_MANAGER_S, 0, 0))
THE_ROM_S_TALLY_LINE_F = 2              # the ROM shore's tally alone: after its whole and its AES spans' cycles
THE_ROM_S_TALLY_DESK, THE_ROM_S_TALLY_DESKMAIN = 3, 4
SCREEN_MANAGER_S_TURN = "the screen manager's turn"
TURN_OF = {aes_switching.THE_MANAGER_S: "screen manager's turn", aes_switching.AN_ACCESSORY_S: "an accessory's turn",
           aes_switching.THE_DESK_S: "the desk's turn", aes_switching.ANOTHER_PROCESS_S: "another process's turn"}


def the_manager_s_turns(turns):
    """The turns among `turns` that are the screen manager's own."""
    return tuple(turn for turn in turns if turn.whose == aes_switching.THE_MANAGER_S)


def the_accessories_turns(turns):
    """...and the accessories' (behind our door alone)."""
    return tuple(turn for turn in turns if turn.whose == aes_switching.AN_ACCESSORY_S)


def the_turns_of_another_process(turns):
    """...and every turn of ours that is NOT the screen manager's: an accessory's, the desk's (behind our door alone)."""
    return tuple(turn for turn in turns if turn.whose != aes_switching.THE_MANAGER_S)


def turns_of(measured):
    """The turns of OUR screen manager inside `measured` (`Turn` each, in order) — none, for a row whose windows are
    all the ROM's code."""
    return getattr(measured, "turns", ())


def turn_ratio(turn):
    """A turn's price: ours against the ROM's, own cycles."""
    return _ratio_of(turn.ours, turn.the_rom_s)


def turn_ratio_with_glue(turn):
    """...and with our thunks' cycles inside it counted back: the number that ships."""
    return _ratio_of(turn.ours + turn.glue, turn.the_rom_s)


def turns_within_bar(measured):
    """Is every turn of ours inside `measured` — our screen manager's, an accessory's behind our door — at or under
    the bar BY ITSELF, its thunks counted?"""
    return all(turn_ratio_with_glue(turn) <= TIER3_FUNCTION_BAR for turn in turns_of(measured))


def the_rom_s_windows(measured):
    """The `Foreign` of `measured`'s windows of THE ROM'S CODE alone: its windows less its turns of ours, as the
    ROM's run made them."""
    foreign, turns = foreign_of(measured), turns_of(measured)
    return Foreign(foreign.windows - len(turns), foreign.whole - sum(turn.the_rom_s + turn.shared for turn in turns),
                   foreign.in_the_aes - sum(turn.the_rom_s for turn in turns))


def _the_rom_s_foreign_tally():
    """The ROM shore's running totals: the run's cycles, those in the AES's own spans — and, OF THOSE, the ones in
    the Line-F handler's RAM copy (`THE_ROM_S_TALLY_LINE_F`: printed beside a turn, part of no rule) and in the desk's
    own text (`THE_ROM_S_TALLY_DESK`)."""
    return (aes_event.run_cost()["cycles"], _cycles_in(AES_OWN_SPANS), _cycles_in((LINE_F_HANDLER_COPY,)),
            _cycles_in(DESK_TEXT_SPANS), _cycles_in((DESKMAIN_ROM_SPAN,)))


def _our_foreign_tally(blob, glue):
    return lambda: (aes_event.run_cost()["cycles"], _cycles_in(AES_OWN_SPANS), our_cycles(blob), _cycles_in(glue),
                    _cycles_in((LINE_F_HANDLER_COPY,)), _cycles_in(DESK_TEXT_SPANS), _cycles_in((DESKMAIN_ROM_SPAN,)))


def _our_ledger():
    """The addresses our run has stored so far (`Switching`'s `ledger`)."""
    return emu.bench_writes(BASE_IMAGE)[0].keys()


def residue_copies(blob):
    """`(the ROM's, ours)`: an `aes_ctlmgr.ResidueCopies` for each shore's run of a row from a machine's idle, each
    reading the emulator's write ledger as its run stands (the runs are made one after the other) — ours at the ROM's
    binding's copy-out AND our C binding's on `blob` (whichever its run reaches)."""
    return (aes_ctlmgr.ResidueCopies(_the_run_s_ledger),
            aes_ctlmgr.ResidueCopies(_the_run_s_ledger, aes_ctlmgr.the_rom_s_copying(), aes_ctlmgr.our_copying(blob.elf)))


def _the_run_s_ledger():
    """The emulator's write ledger as the run stands: `({address: byte}, saturated)`."""
    return emu.bench_writes(BASE_IMAGE)


def foreign_of(measured):
    """The `Foreign` of `measured`: its foreign windows — none, for a row whose run enters no other process."""
    return getattr(measured, "foreign", NO_FOREIGN_WINDOW)


def _vet_switched_alike(who, ours, the_rom_s, blob=None):
    """A SWITCHING ROW'S TWO RUNS ARE ONE SCHEDULE (above): each ended as the row says (`Switching.vet_ended`), the
    same processes entered in the same order, as many windows — and WINDOW BY WINDOW, by the kind our run's watch
    read off the run (`Switching.window_classes`):
      * THE ROM'S CODE: the same window to the cycle, whole and in the AES's text, and none of our build's cycles
        inside it;
      * A TURN OF OUR SCREEN MANAGER: no cycle of the AES's ROM inside it on our shore, and the OS both run inside
        it equal to the cycle (ours: the window's whole less the blob's; the ROM's: its whole less the AES's own).
    Answers their `Foreign`, as the ROM's run made them (`turns_made`: the turns of ours among them)."""
    ours.vet_ended(f"{who}: our run")
    the_rom_s.vet_ended(f"{who}: the ROM's run")
    if getattr(ours, "manager_s_states", None) and getattr(the_rom_s, "manager_s_states", None):
        # (...held to our build's own park of that kind ONLY WHERE THE SCREEN MANAGER IS OURS in this run: a row left
        # on the ROM's parks the ROM's frames on both shores, compared like any byte)
        its_manager_is_ours = aes_switching.OURS in _window_classes(ours)
        ours.manager_left = how_the_screen_manager_is_left(who, ours, the_rom_s, blob if its_manager_is_ours else None)
    assert ours.entered == the_rom_s.entered, (
        f"{who}: our dispatcher entered the processes {[f'{pd:#x}' for pd in ours.entered]} where the ROM's enters "
        f"{[f'{pd:#x}' for pd in the_rom_s.entered]}")
    classes = _window_classes(ours)
    assert len(ours.foreign) == len(the_rom_s.foreign) == len(classes), (
        f"{who}: our run made {len(ours.foreign)} window(s) of another process and the ROM's {len(the_rom_s.foreign)}")
    for nth, (mine, its, whose) in enumerate(zip(ours.foreign, the_rom_s.foreign, classes)):
        if whose != aes_switching.OURS:
            assert not mine[TALLY_BLOB], (
                f"{who}: {mine[TALLY_BLOB]} cycles of OUR build ran inside window {nth}, a window of the ROM's "
                f"process — another process's run is the ROM's own code on both shores (a fork code relocated for the "
                f"ROM's forker, a vector of the machine holding our entry)")
            assert mine[:TALLY_BLOB] == its[:TALLY_BLOB], (
                f"{who}: window {nth}, the ROM's process, cost ours {mine[:TALLY_BLOB]} (whole, in the AES's text) and "
                f"the ROM's {its[:TALLY_BLOB]} — another process ran another run on the two shores, and the row would be priced "
                f"net of two different things")
            continue
        if _whose_window(ours, nth) in aes_switching.TEXT_OVER_OUR_AES:
            _vet_the_desk_s_turn_alike(who, nth, mine, its, getattr(ours, "desk_in_our_deskmain", False))
            continue
        assert not mine[TALLY_AES], (
            f"{who}: window {nth}, A TURN OF OURS ({_whose_window(ours, nth)}), spent {mine[TALLY_AES]} cycles of ours in "
            f"the AES's own ROM — a process of ours reaches no routine of the ROM's: the turn would be priced on the "
            f"ROM's instructions")
        shared, its_shared = mine[TALLY_WHOLE] - mine[TALLY_BLOB], its[TALLY_WHOLE] - its[TALLY_AES]
        assert shared == its_shared, (
            f"{who}: inside window {nth}, a turn of ours ({_whose_window(ours, nth)}), the OS both run cost ours "
            f"{shared} cycles and the ROM's {its_shared} — the two did not make the same calls of the OS")
    return Foreign(len(the_rom_s.foreign), sum(window[TALLY_WHOLE] for window in the_rom_s.foreign),
                   sum(window[TALLY_AES] for window in the_rom_s.foreign))


def _vet_the_desk_s_turn_alike(who, nth, mine, its, in_our_deskmain=False):
    """THE DESK'S TURN (W6-R7) — or another process's whose text is the ROM's (`aes_switching.TEXT_OVER_OUR_AES`) — ON
    BOTH SHORES: the desk's own ROM text ran the same cycles in it, the OS both run (all but the AES's own spans and
    our blob) the same, and the ROM's AES-span cycles at least what our shore spent there (the process's side of
    them): what is left is the ROM's AES the turn's price is held against."""
    assert mine[TALLY_OUR_DESK] == its[THE_ROM_S_TALLY_DESK], (
        f"{who}: window {nth}, THE DESK'S TURN, ran {mine[TALLY_OUR_DESK]} cycles of the desk's text on ours and "
        f"{its[THE_ROM_S_TALLY_DESK]} on the ROM's — the ROM's desk did another thing over our AES")
    os_ours, os_its = mine[TALLY_WHOLE] - mine[TALLY_AES] - mine[TALLY_BLOB], its[TALLY_WHOLE] - its[TALLY_AES]
    assert os_ours == os_its, (
        f"{who}: inside window {nth}, the desk's turn, the OS both run cost ours {os_ours} cycles and the ROM's {os_its}")
    assert its[TALLY_AES] >= mine[TALLY_AES] and its[THE_ROM_S_TALLY_LINE_F] >= mine[TALLY_OUR_LINE_F], (
        f"{who}: window {nth}, the desk's turn: our shore spent {mine[TALLY_AES]} cycles in the AES's own spans "
        f"({mine[TALLY_OUR_LINE_F]} in the handler's copy), more than the ROM's whole AES did ({its[TALLY_AES]}, "
        f"{its[THE_ROM_S_TALLY_LINE_F]})")
    if in_our_deskmain:                 # ...THE DESK PARKED IN OUR deskmain on our shore (a door machine, band 6 W3b's flip):
        assert not mine[TALLY_OUR_DESKMAIN], (      # its turn is our deskmain's, the ROM's loop runs on its shore alone
            f"{who}: window {nth}, THE DESK'S TURN, parked in OUR deskmain, ran {mine[TALLY_OUR_DESKMAIN]} cycles of the "
            f"ROM's deskmain on ours — {OUR_DESKMAIN_RAN_THE_ROM_S}")
        return
    assert mine[TALLY_OUR_DESKMAIN] == its[THE_ROM_S_TALLY_DESKMAIN], (
        f"{who}: window {nth}, THE DESK'S TURN, ran {mine[TALLY_OUR_DESKMAIN]} cycles of the ROM's deskmain on ours and "
        f"{its[THE_ROM_S_TALLY_DESKMAIN]} on the ROM's — the desk parked in the ROM's deskmain frame ran its loop another way")


OUR_DESKMAIN_RAN_THE_ROM_S = "a desk parked in our deskmain resumed in the ROM's: the machine is not what its window says"


AS_IT_BEGAN, ELSEWHERE = "parked as it began", "parked elsewhere"
WHERE_A_ROW_BEGINS = "parked elsewhere, as our build's own run to that state leaves it"


def how_the_screen_manager_is_left(who, ours, the_rom_s, blob=None):
    """HOW A RUN LEAVES THE SCREEN MANAGER PARKED, both shores (`Switching.manager_s_states`: its saved context and
    live frames at the run's entry and where each of its turns ended). OUR SCREEN MANAGER'S FINAL CONTEXT AND FRAMES
    ARE OUT OF EVERY COMPARE OF THE TWO SHORES; what holds them where the run ends:
      * AS_IT_BEGAN — where the ROM's ends the run parked byte for byte as it began, OURS MUST TOO, and where the
        ROM's moved, ours moved: refused by name otherwise;
      * WHERE_A_ROW_BEGINS — where the ROM's ends in a state OUR BUILD'S OWN RUN is known to reach on `blob`
        (`aes_takeover.left_as_ours`: the takeover boot's park, or a noted run's — made already, for a row that
        begins there), ours ends EXACTLY as that run left it: refused by name otherwise;
      * ELSEWHERE — held by NOTHING where the run ends: such a park is vetted only by a run that wakes the screen
        manager again from a park of the same kind (the second turn of a row of ctlmgr's own; a row that begins
        where a noted run left it). `test_aes_takeover.py` holds which rows end so, and STATUS says it."""
    (its_first, its_last), (our_first, our_last) = ((watch.manager_s_states[0], watch.manager_s_states[-1])
                                                    for watch in (the_rom_s, ours))
    how, ours_how = (AS_IT_BEGAN if first == last else ELSEWHERE for first, last in ((its_first, its_last), (our_first, our_last)))
    if how != ours_how:
        raise aes_switching.Refused(
            f"{who}: THE ROM'S RUN LEAVES ITS SCREEN MANAGER {how.upper()} AND OURS LEAVES OURS {ours_how.upper()} — its "
            f"saved context and live frames where the run ends are not what its own last park of that kind left "
            f"(context {'equal' if our_first.context == our_last.context else 'other'}, live frames "
            f"{len(our_first.live)} -> {len(our_last.live)} bytes)")
    made = aes_takeover.left_as_ours(blob, its_last) if blob is not None and how == ELSEWHERE else None
    if made is None:
        return how
    if our_last != made:
        raise aes_switching.Refused(
            f"{who}: THE ROM'S RUN LEAVES ITS SCREEN MANAGER WHERE OUR BUILD'S OWN RUN TO THAT STATE IS KNOWN, AND OURS IS "
            f"NOT LEFT AS THAT RUN LEFT IT (context {'equal' if our_last.context == made.context else 'other'}, live "
            f"frames {len(our_last.live)} bytes against {len(made.live)}) — two runs of our build through one history park "
            f"its screen manager two ways")
    return WHERE_A_ROW_BEGINS


def _window_classes(ours):
    """Whose each window of our run's watch is (`Switching.window_classes`) — the ROM's process's, for a watch that
    read none (a stand-in's)."""
    return list(getattr(ours, "window_classes", None) or [aes_switching.THE_ROM_S] * len(ours.foreign))


def _whose_window(ours, nth):
    """Whose turn window `nth` of our run's watch is (`Switching.window_whose`) — the screen manager's, for a watch
    that read none (a stand-in's)."""
    whose = getattr(ours, "window_whose", None)
    return whose[nth] if whose else aes_switching.THE_MANAGER_S


def turns_made(ours, the_rom_s):
    """THE TURNS OF OURS in a run the two watches `ours` and `the_rom_s` followed (held alike first:
    `_vet_switched_alike`): a `Turn` for each window of ours, in order — our screen manager's, and behind our door an
    accessory's (`Turn.whose`)."""
    return tuple(_turn_of(mine, its, _whose_window(ours, nth))
                 for nth, (mine, its, whose) in enumerate(zip(ours.foreign, the_rom_s.foreign, _window_classes(ours)))
                 if whose == aes_switching.OURS)


def _turn_of(mine, its, whose):
    """One window of ours as a `Turn` (above) — the desk's net of what both shores ran of the ROM's AES spans."""
    line_f = its[THE_ROM_S_TALLY_LINE_F] if len(its) > THE_ROM_S_TALLY_LINE_F else 0
    the_rom_s, in_deskmain, ours_in_deskmain = its[TALLY_AES], 0, 0
    if whose in aes_switching.TEXT_OVER_OUR_AES:
        the_rom_s, line_f = the_rom_s - mine[TALLY_AES], line_f - mine[TALLY_OUR_LINE_F]
        in_deskmain, ours_in_deskmain = its[THE_ROM_S_TALLY_DESKMAIN], mine[TALLY_OUR_DESKMAIN]
    return Turn(mine[TALLY_BLOB] - mine[TALLY_GLUE], the_rom_s, mine[TALLY_GLUE], mine[TALLY_WHOLE] - mine[TALLY_BLOB], line_f, whose,
                in_deskmain, ours_in_deskmain)


# ---- THE IMAGE AT EVERY STOP OF THE DISPATCHER'S WATCH, BOTH SHORES (the blob-side hold; FLIP 4) ----------------------------
# The host's model holds the C's image to the ROM's at every dispatch (`aes_event.vet_the_images_at_the_dispatcher`);
# on a blob a run was compared where it ENDS alone — a store made before a yield and undone after it lived on the
# exact cycle pin. Both shores' watches of a run that switches stop at the same places in the same order — every poll
# of the dispatcher's idle, every process resumed — so at each the image is taken (`aes_event.image_pages`: a digest
# a page) and OUR IMAGE IS THE ROM'S AT THE SAME ORDINAL STOP, byte for byte, outside:
#   * what every page leaves out (the stack band, the Line-F mask word, the SR save words, the poll's trap save);
#   * THE DISPATCHER'S STACK, WHOLE — two builds' live frames at a poll, their dead ones at a resume (it is put back
#     only where our run ends);
#   * THE ROW'S PROCESS'S SAVED CONTEXT, WHOLE (each build's caller's registers, from the first dispatch on);
#   * on a row whose screen manager is ours, ITS TWO SPANS, WHOLE (`aes_takeover.windows_of`);
#   * the blob's own span, and the row's own named drops (a QPB's address in an EVB, its `also_dropped`);
#   * on a row that names a span of THE DESK'S G_USERDEF STACK, its block WHOLE (the user's ruling of 2026-10-26: each
#     build's draw frames there, ours deeper — put back where our run ends, `RomBench._call`);
# and with every code address of the registry our shore holds GIVEN THE ROM'S NAME first — mapped, never left out: a
# queue entry our forker is yet to run; THE RECORDS OF A RECORDING, in flight or just ended (back from the recorder's
# cursor while each holds a fork function's entry of ours — ap_trecd turns them into numbers only as it returns, and
# the cursor stays where the recorder left it); and THE VDI'S CURSOR VECTOR while a playback holds the routine that
# draws nothing in it (`aes_event.HANDED_WHILE_A_PLAYBACK_RUNS`: restored before any run ends).
class _StopImages:
    """The two shores' readers of one run's image at a stop (above): `the_rom_s(memory)` and `ours(memory)`."""

    def __init__(self, blob, symbol, switches, dropped):
        self._blob, self._process, self._dropped = blob, switches.process, tuple(dropped)
        self._relocations = [relocation for relocation in code_relocations(blob.elf, symbol) if relocation.mapping]
        self._relocations.append(Relocation("a routine handed to the VDI while a playback runs",
                                            aes_event.HANDED_WHILE_A_PLAYBACK_RUNS, glue_relocation(blob.elf)))
        self._forks = fork_relocation(blob.elf, symbol)
        self._left_out = None

    def _spans(self, memory):
        if self._left_out is None:
            switch = aes_switching.aes_switch
            its_context = switch.uda_context_drop(aes_event.uda_of(self._process, memory))
            the_manager_s = aes_takeover.windows_of(memory) if aes_takeover.named_in(self._dropped) else ()
            the_desk_s = aes_switching.foreign_stacks_named(self._dropped, memory)
            drawn = aes_switching.names_the_userdef_stack(self._dropped)
            the_userdef_s = ((*aes_switching.userdef_stack_block(memory), aes_switching.USERDEF_STACK_WHY),) if drawn else ()
            self._left_out = (*its_context, *switch.DISPATCHER_STACK_DROP, *the_manager_s, *the_desk_s, *the_userdef_s,
                              *self._dropped, (self._blob.base, self._blob.end, "the blob's own span"))
        return self._left_out

    def the_rom_s(self, memory):
        return aes_event.image_pages(memory, self._spans(memory))

    def _ours_as_the_rom_s(self, memory):
        """Our run's megabyte with every code address of ours mapped back to the ROM's: a bytearray of its own."""
        ram = mapped_back(bytearray(memory[:addrs.ST_RAM_BYTES]), self._relocations)
        map_code_slots(ram, self._records_holding_our_entries(ram), _backwards(self._forks))
        return ram

    def ours(self, memory):
        return aes_event.image_pages(self._ours_as_the_rom_s(memory), self._spans(memory))

    def _records_holding_our_entries(self, ram):
        """The code longwords of the records back from the recorder's cursor — recording still or not — while each
        holds a fork function's entry of ours."""
        ours, slots = _backwards(self._forks), []
        record = (case.long_in(ram, aes.AES_RECORD_CURSOR) & aes.OS_BUS_ADDR_MASK) - aes.FORK_ENTRY_BYTES
        while 0 <= record < len(ram) - aes.FORK_ENTRY_BYTES and len(slots) < MOST_RECORDS_WALKED \
                and _long_at(ram, record + aes.FORK_CODE) in ours:
            slots.append(record + aes.FORK_CODE)
            record -= aes.FORK_ENTRY_BYTES
        return tuple(slots)


def images_at_our_stops(blob, symbol, switches, dropped):
    return _StopImages(blob, symbol, switches, dropped).ours


def images_at_the_rom_s_stops(blob, symbol, switches, dropped):
    return _StopImages(blob, symbol, switches, dropped).the_rom_s


def vet_the_images_at_the_stops(who, ours, the_rom_s):
    """OUR IMAGE AT EVERY STOP OF THE DISPATCHER'S WATCH IS THE ROM'S AT THE SAME ORDINAL STOP (above; `ours`, `the_rom_s`:
    the two watches' `taken`) — as many stops, the same ones in the same order, every page equal. Refused by the
    stop and the pages."""
    assert [(stop, ordinal) for stop, ordinal, _pages in ours] == [(stop, ordinal) for stop, ordinal, _pages in the_rom_s], (
        f"{who}: our run's watch stopped at {len(ours)} polls and resumes, the ROM's at {len(the_rom_s)} — not the same "
        f"stops in the same order")
    for (stop, ordinal, mine), (_stop, _ordinal, its) in zip(ours, the_rom_s):
        differ = aes_event.pages_that_differ(mine, its)
        assert not differ, (
            f"{who}: at {stop} {ordinal} of the dispatcher's watch OUR IMAGE IS NOT THE ROM'S — in the page(s) "
            f"{differ}: a store our build made, or did not make, before that stop (equal again or not where the run ends)")


OUR_DSPTCH = "aes_dsptch"               # `aes/switch.h`: the entry a C twin that waits calls, `src/aes/switch.S`'s on target


def our_dispatchers(elf):
    """Where the blob `elf` places ITS OWN dsptch — what a twin that blocks reaches in place of the ROM's
    (`aes_event.DoorStops`' `dispatchers`): none, in a build that links no switch."""
    placed = _placed(elf)
    return frozenset({placed[OUR_DSPTCH]}) if OUR_DSPTCH in placed else frozenset()


@functools.cache
def _placed(elf):
    """`{symbol: its address in elf}`."""
    return {symbol.name: symbol.start for symbol in transcription.symbol_table(elf)}


# THE SAME RULES ON A NAMED BLOB, for a leaf entry's own row (`aes_switching.measured_on`: the table prices a row on
# ONE blob, and a build is held on both): the kit's whole-run second differential, and round it everything
# `_held_through_the_os` holds a switching run to — so no path measures a run that switches past the foreign-window
# rule or the guard.
Dropping = namedtuple("Dropping", "symbol case dropped")


def glue_of(blob):
    """The thunks' ranges of `blob`: the shipped blob's generated thunks and Alcyon entries, any other's entries."""
    return glue_ranges() if blob.elf == transcription.SHIPPED_ELF else alcyon_entry_ranges(blob.elf)


def our_switching_watch(blob, switches, symbol, windows, dropped=()):
    """OUR SHORE'S WATCH of a run of `symbol` on `blob` that switches (`aes_switching.ours`): what `switches` delivers
    at the dispatcher's idles, and at its polls that are no idle, AS OUR OWN DISPATCHER TAKES THEM
    (`deliveries_for_our_shore`); `windows` the run's door watch, or None; `dropped`: the row's drops — one that
    names the screen manager's spans runs with the screen manager OURS (`aes_takeover.named_in`)."""
    at_idles, at_polls = (deliveries_for_our_shore(taken, blob.elf, symbol) for taken in (switches.at_idles, switches.at_polls))
    return aes_switching.ours(blob, switches, at_idles, _our_foreign_tally(blob, glue_of(blob)), windows, ledger=_our_ledger,
                              relocated_polls=at_polls, takeover=aes_takeover.named_in(dropped),
                              images=images_at_our_stops(blob, symbol, switches, dropped))


def switching_run_on(blob, who, entry, symbol, args, pokes, switches, *, returns, dropped):
    """`(the kit's Measurement of the whole run, our run's watch, the windows' Foreign)` of the routine at `entry`
    against `blob`'s `symbol`, both watched at the dispatcher through `switches`: the two runs one schedule
    (`_vet_switched_alike`), our run's cycles in the AES's ROM exactly its foreign windows', and every drop held to
    what our own code stored (`vet_our_run_stored_its_drops`) — and, FOR A ROUTINE WHOSE RUN ARRIVES AT A DOOR ENTRY,
    both runs watched at the door inside (the row's door-call deliveries laid on both shores), the same calls
    handed the same frames, net of the same windows. `blob`: a `RomBench` of this module."""
    through_the_door = symbol in _arriving_at_an_entry()
    screen_manager_made_ours(blob, pokes, dropped)
    original = the_rom_s_door_watch(symbol, entry, switches.at_calls, blocks=False) if through_the_door else None
    windows = our_door_watch(blob, symbol, switches.at_calls, glue_of(blob), blocks=False) if through_the_door else None
    the_rom_s = aes_switching.the_rom_s(switches, entry, _the_rom_s_foreign_tally, original,
                                        images=images_at_the_rom_s_stops(blob, symbol, switches, dropped))
    ours = our_switching_watch(blob, switches, symbol, windows, dropped)
    OUR_RUN.clear()
    DOOR_SPLIT.clear()
    THROUGH_THE_TABLE_RUN.clear()
    measured = _profiled(lambda: blob.measure(entry, symbol, args, {}, pokes, returns=returns, dropped=dropped,
                                              watch=ours, original_watch=the_rom_s))
    held = Dropping(symbol, who, dropped)
    stored, outside_the_windows = _stored_by_our_own_code(ours)
    vet_our_run_stored_its_drops(held, stored, outside_the_windows)
    vet_our_frames_were_laid(held, stored)
    foreign = _vet_switched_alike(who, ours, the_rom_s, blob)
    measured.foreign, measured.turns = foreign, turns_made(ours, the_rom_s)
    vet_the_images_at_the_stops(who, ours.taken, the_rom_s.taken)
    if through_the_door:
        vet_the_same_door_calls(who, windows, original)
    in_the_aes = sum(run.in_the_aes for run in OUR_RUN)
    in_its_windows = the_rom_s_windows(measured).in_the_aes + vet_the_back_edge(who)
    assert in_the_aes == in_its_windows, (
        f"{who}: OUR run spent {in_the_aes} cycles at the PCs of the AES's own ROM where its windows of the ROM's "
        f"process hold {in_its_windows} — our build executed the ROM's AES code outside another process's turn")
    if through_the_door:
        vet_the_windows_came_off_the_calls(who, windows, original, measured)
    return measured, ours, foreign


# ---- ctlmgr's OWN ROWS: THE SCREEN MANAGER WOKEN, BOTH SHORES FROM A MACHINE'S IDLE TO ITS NEXT (`test/aes_ctlmgr.py`) --------
# No call, no frame, no return: the ROM's dispatcher's loop entered where a booted machine stands idle — the ROM-booted
# one on the ROM's shore, THE SAME BOOT WITH THE SCREEN MANAGER OURS on ours (the takeover machine: our ctlmgr on the
# screen manager's real stack, entered by the ROM's own switchto) — the row's deliveries laid at the same idles, to the
# idle each machine reaches with nothing left to deliver. Both runs are bench runs of code in place, watched by
# `aes_switching.IdleToIdle`; the kit's `measure` is not this run's door (it enters a C function and compares a return).
# WHAT IS HELD, by name:
#   * ONE SCHEDULE: the same processes entered in the same order, as many windows, each of the same kind on our shore
#     as the machine says (the screen manager's: OURS; the desk's, an accessory's: the ROM's process's);
#   * the windows of the ROM's processes equal to the cycle, none of our build's cycles inside; our screen manager's
#     turns with no cycle of the AES's ROM inside, the OS both run inside them equal (`_vet_switched_alike`);
#   * WHAT RUNS OUTSIDE EVERY WINDOW — the ROM's dispatcher bringing the first process in — the same cycles on both;
#   * WHO RAN: not one cycle of our run in the ROM's ctlmgr (`$fe49d2..$fe4a6a`), every cycle of the ROM's run's
#     turns there or under it; our run's cycles in the AES's ROM exactly the ROM's processes' windows and that first
#     dispatch; and our own entry's body run;
#   * THE IMAGE AT EVERY STOP of the dispatcher's watch, and THE MEGABYTE WHERE THE RUNS END: equal outside the
#     harness's own band and the blob, with every code address of the registry given the ROM's name — and outside THE
#     CLASSES THE ROW NAMES (`aes_ctlmgr.CLASSES`), each of which MUST differ: a class named and not needed is refused;
#   * the four off-image streams and the odd accesses, equal.
# ITS PRICE: the screen manager's turns — our build's own cycles in them (less its thunks') against the ROM's
# ctlmgr's own in the same windows; the row's two costs are the whole runs'.
IDLE_TO_IDLE_INSNS = 4_000_000          # a wake's whole run: a menu dropped and worked is some 300,000 instructions
STREAMS = ("psg_events", "hw_events", "io_events", "hw_writes")
Ran = namedtuple("Ran", "memory watch cost stored streams odd in_the_rom_s_ctlmgr in_our_entry in_the_aes blob glue "
                        "in_the_rom_s_door in_the_rom_s_selector in_our_selector")
Ran.__doc__ = """One shore's run from a machine's idle (`_run_to_its_next_idle`): its `memory`, `watch`, `cost`, what
it `stored`, its off-image `streams` and `odd` accesses — and WHO RAN, cycles at PCs: in the ROM's ctlmgr, in our
entry's body, in the AES's own ROM spans, in our `blob` (`our_cycles`) and its `glue`; and THE TRAP DOOR's — in the
ROM's text of the door's parts (`THE_ROM_S_DOOR`: the handler past its selector switch, its way out, aes_entry,
gotopgm, crit_err — and, since the full flip, justretf, the tick glue, the desk's trampoline, the button and motion
glues), in the ROM's selector switch and in ours."""
# THE ROM'S TEXT OF THE DOOR (`aes_event.THE_DOOR`: every part a takeover maps), less the selector switch both shores
# run from the same bytes (`AES_OWN_SPANS`): what a run behind OUR door executes not one cycle of. (Each span once:
# justretf is the text of two parts — its kept slot's, and the glue's, which a playback hands it in place of.)
THE_ROM_S_DOOR = tuple(dict.fromkeys((max(lo, GEM_SELECTOR_SWITCH[1]) if lo == GEM_SELECTOR_SWITCH[0] else lo, hi)
                                     for part in aes_event.THE_DOOR for lo, hi in aes_event.ROM_TEXT_OF[part.what]))


def _run_to_its_next_idle(image, watch, blob):
    """One shore's run (`watched_original`: a bench run of code in place) from the dispatcher's loop over `image` to
    the idle `watch` ends it at, PROFILED: a `Ran`."""
    def run():
        try:
            watched_original(image, addrs.AES_ROM_DISP_LOOP, watch, max_insns=IDLE_TO_IDLE_INSNS)
        except aes_event.Ended:
            return
        raise AssertionError("the dispatcher's loop returned: the machine never idled")
    emu.prof_reset()
    emu.prof_enable(True)
    try:
        with aes_event.profile_held("a run from a machine's idle (`tier3._run_to_its_next_idle`)"):
            run()
    finally:
        emu.prof_enable(False)
    cost = aes_event.run_cost()
    stored, truncated = emu.bench_writes(image)
    assert not truncated, "the run's write ledger saturated"
    vet_the_run_just_made("a run from a machine's idle to its next")
    entry = next(span for symbol, spans in _function_ranges(blob.elf).items() if symbol == aes_ctlmgr.SYMBOL for span in spans)
    selector = our_selector_switch(blob)
    return Ran(image, watch, (cost["insns"], cost["cycles"]), frozenset(stored), {key: getattr(emu, key)() for key in STREAMS},
               emu.odd_accesses(), emu.prof_cycles(*aes_ctlmgr.THE_ROM_S_BODY), emu.prof_cycles(*entry),
               _cycles_in(AES_OWN_SPANS), our_cycles(blob), _cycles_in(glue_of(blob)),
               _cycles_in(THE_ROM_S_DOOR), emu.prof_cycles(*GEM_SELECTOR_SWITCH), emu.prof_cycles(*selector) if selector else 0)


# ---- BEHIND OUR DOOR: WHAT EACH LOADED PROGRAM DIFFERS IN BY NATURE (`aes_boot.by_nature`'s classes, per process) ----------
PROGRAM_CONTEXT_WHY = ("a loaded program's saved context in its UDA, behind our door (savestate's: the CPU state of whichever "
                       "build's event layer called dsptch for it)")
PROGRAM_STACK_WHY = ("a loaded program's own stack, behind our door: each build's own frames under its trap (the door's, "
                     "the marshal's, the switch's, the routine's)")


def the_bound_desk_s_gemdos_windows(memory, programs):
    """BEHIND A DOOR THAT BINDS THE LINE-F TABLE (the desk among `programs`: band 6's binding), GEMDOS's two windows
    the desk's last trap left our build's state in (`aes_ctlmgr.the_bound_desk_s_gemdos_windows`) — none elsewhere.
    Dead between two traps, and not required to differ: a row whose last trap is another process's leaves both the
    same bytes on both shores. ITS STACK THE VDI DOOR'S WINDOW ALONE (no ledger handed: never deepened) — all a row
    needs (band 6 slice F3's fix pass: reviewer A's W0, every Tier 3 row green at it)."""
    return aes_ctlmgr.the_bound_desk_s_gemdos_windows(memory) if aes.SHELL_PD in dict(programs) else ()


def program_windows(memory, program):
    """THE TWO SPANS OF ONE LOADED PROGRAM (`(pd, (lo, top))`) over `memory`, as `(lo, hi, why)` windows: its saved
    context, through the machine's own pointer to its UDA, and its stack as the door's takeover found it."""
    pd, (lo, top) = program
    (context_lo, context_hi, _why), = aes_switching.aes_switch.uda_context_drop(aes_event.uda_of(pd, memory))
    return (context_lo, context_hi, PROGRAM_CONTEXT_WHY), (lo, top, PROGRAM_STACK_WHY)


ACCESSORY_EVBS_AT, ACCESSORY_EVB_COUNT = (aes.header_constants("loader.h")[name] for name in ("ACC_EVBS", "ACC_EVB_COUNT"))


def every_evb_of(memory):
    """EVERY EVENT BLOCK THE MACHINE `memory` HAS, through its own pointers: gem_main's table, and the five each
    allocated accessory's descriptor brings (`loader.c`: cre_aproc) — on a list or free."""
    allocated = aes_event.processes_of(memory)[aes.AES_PD_COUNT:]
    return (*aes_event.EVBS, *(pd + ACCESSORY_EVBS_AT + nth * aes.EVB_BYTES for pd in allocated for nth in range(ACCESSORY_EVB_COUNT)))


def parked_addresses_named(ram, programs):
    """`ram` with EVERY EVB PARAMETER THAT NAMES A PLACE INSIDE A LOADED PROGRAM'S OWN STACK given that stack's TOP in
    place — the one name both builds' frames share. (A message wait keeps its QPB's address there, a local of the
    waiting routine's frame: two builds' frames, two addresses; and an EVB freed keeps the address it last held.)
    Two shores that both hold a place of the same program's stack in an EVB are then equal in that longword, and one
    that holds anything else differs. The ram."""
    for evb in every_evb_of(ram) if programs else ():
        slot = evb + aes.EVB_PARM
        held = _long_at(ram, slot) & aes.OS_BUS_ADDR_MASK
        for _pd, (lo, top) in programs:
            if lo <= held < top:
                ram[slot:slot + aes.LONG_BYTES] = top.to_bytes(aes.LONG_BYTES, "big")
    return ram


class _IdleStopImages(_StopImages):
    """`_StopImages` for a run that is no process's own (idle to idle): nothing of a caller's is left out — the two
    machines differ, by nature, in the screen manager's two spans, the dispatcher's stack and THE BOOTED MACHINE'S
    OWN TRAP SAVE (`aes_gemctrl.its_trap_save_beside_the_snapshot_s`: the frame under the booted machine's savptr,
    `$93a` — named only where it is not the one every page leaves out already, the snapshot's own: needed on a
    capture set whose snapshot was taken at the other phase, savptr `$90c`, and no window at all on one taken at
    `$93a`. `test_aes_ctlmgr.py` holds which)."""

    def _spans(self, memory):
        if self._left_out is None:
            switch = aes_switching.aes_switch
            self._left_out = (*switch.DISPATCHER_STACK_DROP, *aes_takeover.windows_of(memory),
                              *aes_gemctrl.its_trap_save_beside_the_snapshot_s(memory),
                              *(window for program in self.programs for window in program_windows(memory, program)),
                              *the_bound_desk_s_gemdos_windows(memory, self.programs),
                              (self._blob.base, self._blob.end, "the blob's own span"))
        return self._left_out

    topped = False                      # the row names WM_TOPPED's four stale words (`aes_ctlmgr.THE_TOPPED_WORDS`)
    # BEHIND OUR DOOR (`_two_shores`: the machine's loaded programs, `((pd, (lo, top)), ...)` as the door's takeover
    # found each one's stack): each program's saved context and stack are left out whole, as the screen manager's
    # are (`program_windows`), and A WAIT'S PARAMETER THAT NAMES A PLACE OF THE WAITER'S OWN STACK is read AS THAT —
    # `parked_addresses_named`: a message wait keeps its QPB's address, a local of each build's own frame.
    programs = ()

    def the_rom_s(self, memory):
        ram = parked_addresses_named(bytearray(memory[:addrs.ST_RAM_BYTES]), self.programs)
        if self.topped:                 # ...given, on the ROM's shore, the four zeroes the C sends in their place
            for lo, hi in aes_ctlmgr.the_topped_words_places(memory):
                ram[lo:hi] = bytes(hi - lo)
        return aes_event.image_pages(ram, self._spans(memory))

    def ours(self, memory):
        return aes_event.image_pages(parked_addresses_named(self._ours_as_the_rom_s(memory), self.programs), self._spans(memory))


# THE BIOS'S SAVE FRAME, as its trap entry lays it under savptr (`$fc9cb6`: `movem.l d3-d7/a3-a7,-(a1)` under the
# saved PC and SR): ten registers, then the PC, then the SR. What two builds differ in BY NATURE there is the
# registers; the PC and the SR say WHICH trap was taken last and from what mask, and are compared.
TRAP_SAVE_REGISTERS_BYTES = 10 * aes.LONG_BYTES


def the_trap_save_s_registers(memory):
    """`(lo, hi)`: the ten saved registers of the BIOS's save frame under the machine's savptr (above)."""
    lo, hi, _why = aes_gemctrl.its_trap_save(memory)
    assert hi - lo == TRAP_SAVE_REGISTERS_BYTES + aes.LONG_BYTES + aes.WORD_BYTES, "the BIOS's save frame is ten registers, a PC and an SR"
    return lo, lo + TRAP_SAVE_REGISTERS_BYTES


def _classes_over(rom, ours):
    """THE CLASSES OF `aes_ctlmgr.CLASSES`, located over the two machines where the runs ended: `{class: spans}`."""
    switch = aes_switching.aes_switch
    context, stack = aes_takeover.windows_of(rom)
    return {aes_ctlmgr.THE_DISPATCHER_S_STACK: [drop[:2] for drop in switch.DISPATCHER_STACK_DROP],
            aes_ctlmgr.ITS_SAVED_CONTEXT: [context[:2]], aes_ctlmgr.ITS_STACK: [stack[:2]],
            aes_ctlmgr.THE_MASK_WORD: [window[:2] for window in aes.LINE_F_MASK_WINDOW],
            aes_ctlmgr.THE_TRAP_SAVE: [the_trap_save_s_registers(rom)],
            # ...WM_TOPPED's four stale words, where the ROM's machine holds them and ours holds the C's four zeroes
            aes_ctlmgr.THE_TOPPED_WORDS: [(lo, hi) for lo, hi in aes_ctlmgr.the_topped_words_places(rom) if not any(ours[lo:hi])]}


def vet_the_machines_where_the_runs_end(who, blob, rom, ours, named, its_own=(), programs=()):
    """THE MEGABYTE OUR RUN LEAVES IS THE ROM'S (`rom`, `ours`: the two `Ran`) outside the harness's band, the blob
    and THE CLASSES THE ROW NAMES (`named`) — every code address of the registry our shore holds given the ROM's name
    first — AND EVERY CLASS NAMED DIFFERS: refused by name, each way. `its_own`: `(lo, hi, why)` windows THE ROW
    names beside the classes as its own by nature (a handler's row's `also_dropped`: bytes both builds store, each
    its own) — left out too, and EACH REQUIRED TO DIFFER as a class is.
    `programs`: BEHIND OUR DOOR, the machine's loaded programs (`_two_shores`). THE MACHINE'S OWN CLASSES, as the
    blob's span is — no row names them, every row behind a door has them: each program's saved context and its
    stack (`program_windows`), EACH REQUIRED TO DIFFER, per program (a door machine's accessory parked in the ROM's
    frames would hold the ROM's bytes there); and a wait's parameter that names a place of the waiter's own stack ON
    BOTH MACHINES, read as that (`parked_addresses_named`)."""
    mapped = mapped_back(bytearray(ours.memory[:addrs.ST_RAM_BYTES]), code_relocations(blob.elf, aes_ctlmgr.SYMBOL))
    its = bytearray(rom.memory[:addrs.ST_RAM_BYTES])
    of_the_programs = [window for program in programs for window in program_windows(its, program)]
    equal = [(f"{lo:#x}", f"{hi:#x}", why) for lo, hi, why in of_the_programs if its[lo:hi] == mapped[lo:hi]]
    assert not equal, (
        f"{who}: BEHIND OUR DOOR A LOADED PROGRAM'S SPAN HOLDS THE ROM'S OWN BYTES where the runs end — {equal[0]}: its "
        f"saved context and its stack are two builds' frames, and differ unless the program is the ROM's after all")
    parked_addresses_named(its, programs)
    parked_addresses_named(mapped, programs)
    classes = _classes_over(its, mapped)
    needed = [name for name, spans in classes.items() if any(its[lo:hi] != mapped[lo:hi] for lo, hi in spans)]
    not_needed = [(f"{lo:#x}", f"{hi:#x}") for lo, hi, _why in its_own if its[lo:hi] == mapped[lo:hi]]
    assert not not_needed, (
        f"{who}: the row names the windows {not_needed} as its own by nature where its runs end, and the two machines "
        f"hold the same bytes there: a window named and not needed excuses a store for nothing")
    left_out = ([span for name in named for span in classes[name]] + [(blob.base, blob.end)]
                + [(lo, hi) for lo, hi, _why in its_own] + [(lo, hi) for lo, hi, _why in of_the_programs]
                + [(lo, hi) for lo, hi, _why in the_bound_desk_s_gemdos_windows(its, programs)])
    differing = [at for at in differing_addresses(memoryview(bytes(its)), memoryview(bytes(mapped)), diff_spans(),
                                                  lambda at: any(lo <= at < hi for lo, hi in left_out))
                 if at < addrs.ST_RAM_BYTES]
    assert not differing, (
        f"{who}: where the two runs end OUR MACHINE IS NOT THE ROM'S outside the classes the row names — "
        f"{len(differing)} byte(s), the first {[(hex(at), hex(its[at]), hex(mapped[at])) for at in differing[:COMPARED_ADDRESSES_SHOWN]]}"
        f" (the ROM's, ours); the classes that differ: {needed}")
    assert sorted(needed) == sorted(named), (
        f"{who}: the row names {sorted(named)} as differing by nature where its runs end, and the two machines differ "
        f"in {sorted(needed)}: a class named and not needed excuses a store for nothing")


def vet_the_desk_s_live_frames(who, blob, rom, ours, programs, copies=None):
    """THE DESK'S LIVE FRAMES ARE THE ROM'S WHERE THE TWO RUNS END (band 6 slice B0's fix pass; reviewer A's F1): on a
    row whose machine holds the desk as a process of ours (`programs` names PD0), everything from the desk's lowest ROM
    frame on `blob` to UDA0's top (`aes_ctlmgr.the_desk_s_live_frames`, read on the ROM's run) byte for byte — the
    program windows leave PD0's whole stack out, and a store of our AES's into the desk's own frames (an answer through
    a pointer the desk hands it) would hide there. Our run was entered with them the ROM's (`_two_shores`:
    `aes_ctlmgr.lay_the_desk_s_live_frames`, the dead bytes the takeover left). BUT FOR ONE CLASS BY NATURE (band 6
    slice H2): `copies` — the two runs' `aes_ctlmgr.ResidueCopies` (the ROM's, ours) — the out words BOTH runs'
    evnt_multi bindings copied out of their frames' residue and still hold (`aes_ctlmgr.residue_where_the_runs_end`)."""
    if aes.SHELL_PD not in dict(programs):
        return
    its = rom.memory
    mapped = mapped_back(bytearray(ours.memory[:addrs.ST_RAM_BYTES]), code_relocations(blob.elf, aes_ctlmgr.SYMBOL))
    lo, top = aes_ctlmgr.the_desk_s_live_frames(its, blob)
    # ...AND, WHERE OUR DESK IS PARKED IN OUR deskmain (band 6 W3b's flip; the user's by-nature window of 2026-10-28:
    # `aes_ctlmgr.deskmain_frames_window`), the two builds' deskmain frames out of the compare — read off the two
    # machines where the runs end; everything from the slot of the return into sh_main up compared as before
    window = aes_ctlmgr.deskmain_frames_window(mapped, its, blob)
    if window is not None:
        lo = window[1]
    residue = aes_ctlmgr.residue_where_the_runs_end(its, *copies, mapped) if copies else frozenset()
    differing = [at for at in range(lo, top) if its[at] != mapped[at] and at not in residue]
    assert not differing, (
        f"{who}: where the two runs end THE DESK'S LIVE FRAMES [{lo:#x}, {top:#x}) ARE NOT THE ROM'S — {len(differing)} "
        f"byte(s), the first {[(hex(at), hex(its[at]), hex(mapped[at])) for at in differing[:COMPARED_ADDRESSES_SHOWN]]} "
        f"(the ROM's, ours)")


def vet_who_ran(who, rom, ours, in_the_rom_s_code, in_our_turns):
    """WHO RAN, COUNTED AT THE PCs of the two runs of a row of ctlmgr's own (`rom`, `ours`: the two `Ran`): the ROM's
    run spent its screen manager's turns in the ROM's ctlmgr and not a cycle in the blob; OURS NOT ONE CYCLE in the
    ROM's ctlmgr (`$fe49d2..$fe4a6a`) and some in our own entry's body; our cycles in the AES's ROM are exactly
    `in_the_rom_s_code` (the windows of the ROM's processes, and the ROM's dispatch that brings the first process in);
    and every cycle of our build is one of its turns of ours or the first dispatch's (`in_our_turns`: since band 6's
    binding the ROM's dispatcher loop calls our switch through our table). Refused by name, each."""
    assert ours.in_the_rom_s_ctlmgr == 0 and rom.in_the_rom_s_ctlmgr > 0 and ours.in_our_entry > 0 and rom.blob == 0, (
        f"{who}: WHO RAN — our run spent {ours.in_the_rom_s_ctlmgr} cycles in the ROM's ctlmgr and {ours.in_our_entry} in "
        f"`{aes_ctlmgr.SYMBOL}`; the ROM's {rom.in_the_rom_s_ctlmgr} in its ctlmgr and {rom.blob} in the blob")
    assert ours.in_the_aes == in_the_rom_s_code, (
        f"{who}: OUR run spent {ours.in_the_aes} cycles at the PCs of the AES's own ROM where the windows of the ROM's "
        f"processes and the first dispatch hold {in_the_rom_s_code}")
    assert ours.blob == in_our_turns, f"{who}: our build ran {ours.blob} cycles and the turns of ours hold {in_our_turns}"


def vet_who_ran_the_door(who, rom, ours, behind_a_door):
    """WHO RAN THE TRAP DOOR, COUNTED AT THE PCs of a row's two runs from a machine's idle (`rom`, `ours`: the two
    `Ran`; `behind_a_door`: our shore's machine holds the blob's handler in `$88` AS THE MACHINE STANDS). BEHIND OUR
    DOOR — WHICH EVERY SUCH ROW IS, SINCE THE FULL FLIP: our run NOT ONE CYCLE in the ROM's text of any part of the
    door (`THE_ROM_S_DOOR`: the handler past its selector switch, its way out, aes_entry, gotopgm, crit_err,
    justretf, the tick glue, the trampoline, the button and motion glues), NOR IN THE ROM'S SELECTOR SWITCH — every
    `trap #2` of every process, the desk's VDI calls among them, enters ours; the ROM's run not one in ours; and THE
    TWO SELECTOR SWITCHES — the same bytes, cut out of both own counts — COST THE SAME CYCLES, each on its own shore
    (the exemption, as an equality). A ROW FROM AN IDLE OF A MACHINE WITH NO DOOR OF OURS IS REFUSED: the registry
    would map `$88` at the run's entry over a machine that holds the ROM's — a vector the machine's own boot never
    took (until the full flip the desk's own machine was such a one, and its rows ran the ROM's switch on both
    shores). Refused by name."""
    assert not rom.in_our_selector, f"{who}: WHO RAN — the ROM's run spent {rom.in_our_selector} cycles in OUR selector switch"
    assert behind_a_door, (
        f"{who}: WHO RAN — A ROW FROM AN IDLE ON A MACHINE WITH NO DOOR OF OURS: its `$88` is the ROM's as the machine "
        f"stands, and the registry maps the build's own there at every run's entry (our run spent "
        f"{ours.in_our_selector} cycles in our selector switch and {ours.in_the_rom_s_selector} in the ROM's, the ROM's "
        f"run {rom.in_the_rom_s_selector}). Make the machine behind THE DOOR (`aes_ctlmgr.our_machine`)")
    assert not ours.in_the_rom_s_door and not ours.in_the_rom_s_selector, (
        f"{who}: WHO RAN — BEHIND OUR DOOR our run spent {ours.in_the_rom_s_door} cycles in the ROM's own trap door "
        f"({', '.join(f'[{lo:#x}, {hi:#x})' for lo, hi in THE_ROM_S_DOOR)}) and {ours.in_the_rom_s_selector} in its "
        f"selector switch: a process the ROM's handler parked, a vector the ROM took back, a Line-F call into aes_entry, "
        f"an interrupt of the VDI's or a draw of the desk's through a longword the door left the ROM's")
    assert ours.in_our_selector == rom.in_the_rom_s_selector, (
        f"{who}: WHO RAN — the selector switch (the same bytes on both shores, in neither own count) cost our run "
        f"{ours.in_our_selector} cycles in ours and the ROM's {rom.in_the_rom_s_selector} in its own: the two runs did "
        f"not take the same `trap #2`s")


TwoShores = namedtuple("TwoShores", "relocations images rom_image our_image ours_watching door programs")
TwoShores.__doc__ = """What a run from a booted machine's idle is set up with on both shores (`_two_shores`): the
registry's mapped relocations, the stop images' readers, the ROM-booted machine and the takeover machine of the same
boot — every code slot mapped at entry already our build's — and what OUR shore's watch is made with beside its own
ends (our dispatcher, the deliveries as our idle takes them, the tally, the takeover, the images). `door`: our
machine is BEHIND OUR TRAP DOOR (read off it: `$88` holds an address of the blob), `programs` its loaded programs
as the door's takeover found them (`((pd, (lo, top)), ...)`) — what BOTH shores' watches are told
(`aes_switching.Switching`'s `door`, `programs`)."""


def behind_our_door(image, blob):
    """Is the machine `image` BEHIND `blob`'s TRAP DOOR — does its GEM trap's vector hold an address of the blob?"""
    return blob.base <= _long_at(image, addrs.VECTOR_TRAP_GEM) & aes.OS_BUS_ADDR_MASK < blob.end


def _two_shores(blob, who, machine, switches, images_of=None):
    """THE TWO MACHINES OF A RUN FROM A BOOTED MACHINE'S IDLE (`machine`: anything that names one, a `Woken` or an
    `aes_gemctrl.Arrival`) and the two watches' common parts: a `TwoShores`. `images_of`: the stop images' reader's
    kind (`_IdleStopImages`, or one of its own)."""
    relocations = [each for each in code_relocations(blob.elf, aes_ctlmgr.SYMBOL) if each.mapping]
    images = (images_of or _IdleStopImages)(blob, aes_ctlmgr.SYMBOL, switches, ())
    rom_image, our_image = (make_image({0: ram}) for ram in (aes_ctlmgr.the_rom_s_machine(machine), aes_ctlmgr.our_machine(machine, blob)))
    assert bytes(our_image[blob.base:blob.base + len(blob.blob)]) == blob.blob, f"{who}: the takeover machine does not hold this blob"
    door, programs = behind_our_door(our_image, blob), aes_ctlmgr.our_machine_s_programs(machine, blob)
    in_our_deskmain = False
    if not door:                        # ...the desk is a process of ours behind a door alone (the binding's part of it)
        programs = tuple((pd, stack) for pd, stack in programs if pd != aes.SHELL_PD)
    else:                               # ...and its live frames entered as the ROM's (`aes_ctlmgr`'s note: a staging) —
        # but for THE TWO BUILDS' deskmain FRAMES where the desk is parked in OUR deskmain (band 6 W3b's flip; the user's
        # by-nature window of 2026-10-28: `aes_ctlmgr.deskmain_frames_window`), each shore's own
        in_our_deskmain = aes_ctlmgr.deskmain_frames_window(our_image, rom_image, blob) is not None
        aes_ctlmgr.lay_the_desk_s_live_frames(our_image, rom_image, blob)
    assert door or not programs, f"{who}: a machine with loaded programs of ours and no door of ours"
    images.programs = programs
    at_idles, at_polls = (deliveries_for_our_shore(taken, blob.elf, aes_ctlmgr.SYMBOL) for taken in (switches.at_idles, switches.at_polls))
    ours_watching = dict(ours=aes_switching.our_dispatcher(blob), relocated=at_idles, relocated_polls=at_polls,
                         tally=_our_foreign_tally(blob, glue_of(blob)), ledger=_our_ledger, takeover=True, images=images.ours,
                         door=door, programs=programs, desk_in_our_deskmain=in_our_deskmain)
    return TwoShores(relocations, images, rom_image, our_image, ours_watching, door, programs)


def _mapped_at_entry(image, relocations):
    """`image` with every code slot a relocation maps AT ENTRY given our build's address (as `RomBench._call` does) —
    the slots WALKED FROM THE MACHINE too (`slots_of`: the desk's USERBLKs, since the trampoline is mapped at entry)."""
    for relocation in relocations:
        if relocation.at_entry:
            map_code_slots(image, slots_of(relocation, image), relocation.mapping)


def as_our_run_is_entered(image, elf, symbol):
    """`image` — a row's machine as the ROM made it — AS OUR RUN OF `symbol` ON THE BLOB `elf` IS ENTERED OVER IT: every
    code slot the registry maps at entry given the build's own, in place (`$88` among them since the full flip). What
    a watch of OUR run that reads the machine's vectors BEFORE the run begins is armed over (`aes_trap_order`): armed
    over the ROM-made image it would wait for the first `trap #2` at a handler our run never enters. The image."""
    _mapped_at_entry(image, [relocation for relocation in code_relocations(elf, symbol) if relocation.mapping])
    return image


def idle_to_idle_on(blob, who, woken):
    """ONE OF ctlmgr's ROWS ON `blob` (above): its `Measurement` — the whole runs' costs, `own_cycles` the screen
    manager's turns' (ours, the ROM's), its thunks' cycles, the windows of the ROM's processes, and `its_turns`: each
    turn as a pin spells it."""
    made = aes_ctlmgr.made(woken)
    switches = made.switches
    relocations, images, rom_image, our_image, ours_watching, door, programs = _two_shores(blob, who, woken, switches)
    images.topped = aes_ctlmgr.THE_TOPPED_WORDS in woken.differs
    copies = residue_copies(blob)
    the_rom_s = aes_switching.IdleToIdle(switches, tally=_the_rom_s_foreign_tally, images=images.the_rom_s,
                                         door=door, programs=programs, observing=copies[0].observing)
    rom = _run_to_its_next_idle(rom_image, the_rom_s, blob)
    _mapped_at_entry(our_image, relocations)
    came_with = what_came_with(our_image, relocations)
    watch = aes_switching.IdleToIdle(switches, **ours_watching, observing=copies[1].observing)
    ours = _run_to_its_next_idle(our_image, watch, blob)
    rom_bench.vet_blob_intact(aes_ctlmgr.SYMBOL, our_image, (blob.base, blob.base + len(blob.blob)), blob.blob)
    vet_no_slot_names_the_rom(aes_ctlmgr.SYMBOL, our_image, relocations, came_with, watch.foreign_codes)
    foreign = _vet_switched_alike(who, watch, the_rom_s, blob)
    every_turn = turns_made(watch, the_rom_s)
    # ITS OWN TURNS ARE THE SCREEN MANAGER'S; an accessory's or the desk's, behind our door, is a turn of ours INSIDE
    # the row — priced by itself on a line of its own, in neither of the row's own columns (rulings W3-R3, W6-R7).
    turns, of_the_accessories = the_manager_s_turns(every_turn), the_turns_of_another_process(every_turn)
    assert turns and (the_rom_s.entered, tuple(the_rom_s.entered)) == (watch.entered, tuple(made.entered)), (
        f"{who}: the screen manager has no turn in the run, or the runs enter other processes than the derivation's")
    for each, memory in ((the_rom_s, rom_image), (watch, our_image)):
        each.vet_the_programs_spans_stood(memory, "where the run ends")
    vet_the_images_at_the_stops(who, watch.taken, the_rom_s.taken)
    # WHAT RUNS OUTSIDE EVERY WINDOW (the ROM's dispatcher's loop, from the idle to the first process entered): SINCE
    # BAND 6's BINDING its Line-F callees on our shore are OUR TABLE'S (the switch's parts: ours) — so what is held
    # equal there is the OS both run, and our run's cycles in the AES's own text are the loop's own (no more than the
    # ROM's there); our build's cycles outside every window are counted beside its turns (`vet_who_ran`).
    outside = [ran.watch.ended[TALLY_WHOLE] - sum(window[TALLY_WHOLE] for window in ran.watch.foreign) for ran in (rom, ours)]
    in_the_aes_outside = [ran.watch.ended[TALLY_AES] - sum(window[TALLY_AES] for window in ran.watch.foreign) for ran in (rom, ours)]
    ours_outside = ours.watch.ended[TALLY_BLOB] - sum(window[TALLY_BLOB] for window in ours.watch.foreign)
    os_outside = (outside[0] - in_the_aes_outside[0], outside[1] - in_the_aes_outside[1] - ours_outside)
    assert os_outside[0] == os_outside[1] and in_the_aes_outside[1] <= in_the_aes_outside[0], (
        f"{who}: outside every window the ROM's run spends {outside[0]} cycles ({in_the_aes_outside[0]} in the AES's text) "
        f"and ours {outside[1]} ({in_the_aes_outside[1]}, and {ours_outside} of our build's): the OS both run is "
        f"{os_outside[0]} and {os_outside[1]}")
    # WHO RAN.
    windows = Foreign(foreign.windows - len(every_turn), foreign.whole - sum(turn.the_rom_s + turn.shared for turn in every_turn),
                      foreign.in_the_aes - sum(turn.the_rom_s for turn in every_turn))
    vet_who_ran(who, rom, ours, windows.in_the_aes + in_the_aes_outside[1],
                sum(turn.ours + turn.glue for turn in every_turn) + ours_outside)
    vet_who_ran_the_door(who, rom, ours, door)
    vet_the_machines_where_the_runs_end(who, blob, rom, ours, woken.differs, programs=programs)
    vet_the_desk_s_live_frames(who, blob, rom, ours, programs, copies)
    vet_the_streams_alike(who, rom, ours)
    OUR_RUN.append(OurRun(aes_ctlmgr.SYMBOL, ours.in_the_aes, False, 0))
    measured = Measurement(rom.cost, ours.cost, blob.overhead)
    own = (sum(turn.ours for turn in turns), sum(turn.the_rom_s for turn in turns))
    _priced_round_the_turns_inside(measured, own, sum(turn.glue for turn in turns), of_the_accessories, windows)
    measured.its_turns = turns
    measured.outside_the_windows = in_the_aes_outside[1]
    measured.first_dispatch = (in_the_aes_outside[1] + ours_outside, in_the_aes_outside[0])
    vet_the_first_dispatch_within_the_bar(who, measured.first_dispatch)
    # ...and HOW DEEP EACH ctlmgr WENT ON THE SCREEN MANAGER'S REAL STACK: its top less the lowest byte each run
    # stored there (the ROM's, ours) — a lowest STORE, with the machine's VDI (the ROM's) under the traps.
    lo, top = aes_takeover.spans_of(rom.memory).stack
    measured.deepest = tuple(top - min(at for at in ran.stored if lo <= at < top) for ran in (rom, ours))
    return measured


def _priced_round_the_turns_inside(measured, own, glue, inside, windows=Foreign(0, 0, 0)):
    """What a row priced OUTSIDE THE KIT'S `measure` — a run from idle to idle, a stretch — lays on its `Measurement`:
    its `own` cycles (ours, the ROM's) and its thunks' (`glue`), and THE TURNS INSIDE IT (`inside`), each priced by
    itself on a line of its own and in neither of the row's columns. `windows`: the ROM's processes' own windows of
    the run, the row's own turns taken off. (`foreign`: those windows AND the turns inside — `the_rom_s_windows`
    takes the turns off as it does a turn inside any row.)"""
    measured.own_cycles, measured.glue_cycles = own, glue
    measured.foreign = Foreign(windows.windows + len(inside), windows.whole + sum(turn.the_rom_s + turn.shared for turn in inside),
                               windows.in_the_aes + sum(turn.the_rom_s for turn in inside))
    measured.turns = inside
    measured.turns_in_the_costs = (sum(turn.ours + turn.glue for turn in inside), sum(turn.the_rom_s for turn in inside))
    measured.rebound_calls, measured.rebound_own, measured.rebound_glue = 0, (0, 0), 0


# ---- A STRETCH OF THE BUILD'S OWN START-UP (band 5 wave 4, slice B: `test/aes_ourboot.py`) ---------------------------------------
# gem_main, the `#E` reader, sh_main and sh_cmd are entered by no kit call: gem_main never returns in a boot, the
# reader's GEMDOS is the real one in place, the shell runs under the desk for a session. So each is priced as A RUN
# BETWEEN TWO ADDRESSES (ruling W4-R11; ctlmgr's rows are the precedent — a bench run of code in place, outside the
# kit's `measure`): BOTH SHORES RUN FROM ONE MACHINE — the pre-init capture's, the ROM's own gem_entry on its shore and
# OUR BUILD LAID THERE AND ENTERED AT ITS OWN on ours (A LABELLED STAGING, ruling W4-R1: no longword mapped by the
# harness), or deskmain's entry of each shore's boot ANSWERED A WORD (the served door, ruling W4-R6: A LABELLED
# ARGUMENT CLASS) — watched at the same checkpoints (`aes_ourboot.both_shores`), and the row is the stretch between two.
# WHAT IS HELD, by name (`aes_ourboot.priced`): both shores arrive at both checkpoints; WHO RAN — our run NOT ONE CYCLE
# in the ROM's GEM text nor its Line-F handler's copy, to where the pass ends (no pass goes past an arrival at
# deskmain: "ours booted" is claimed to deskmain's entry and no further, ruling W4-R3); THE MEGABYTE WHERE THE STRETCH
# ENDS is the ROM's with every code address of the registry mapped back, outside the dead classes (each proved dead
# by noise) and THE LIVE CLASSES THE ROW NAMES, each needed; and THE OS BOTH RUN — GEMDOS, the BIOS, the VDI, each
# shore's selector switch — COSTS THE SAME CYCLES on both shores, outside and inside every turn of another process.
# ITS PRICE: each shore's own cycles in the stretch — ours the blob's (less its thunks'), the ROM's in its AES text and
# Line-F handler (the table's convention) — the screen manager's turn inside it cut out and priced on a line of its
# own; and, printed under the row and part of no rule, the same figure NET OF THE ROM'S LINE-F HANDLER.
# ON THE SHIPPED BLOB, as ctlmgr's rows are: it is what a build runs. (The bench blob's own figures — the C twins of
# every transcribed core in a real boot — are the battery's to report: `test_aes_ourboot.py`.)
def stretch_on(blob, who, stretch):
    """ONE STRETCH'S `Measurement` ON `blob` (above): the two costs the stretch's own on each shore, `own_cycles`,
    its thunks' cycles, its turns, and what `_stretch_lines` prints (`line_f`, `stretch`)."""
    price = aes_ourboot.priced(stretch, blob)
    # WHO RAN, FOR THE GENERAL GUARD: what OUR run spent in the ROM's own GEM text over the stretch, MEASURED (`priced`
    # refuses a pass that spent a cycle there; the guard holds the row to what it declares — nothing).
    OUR_RUN.append(OurRun(aes_ourboot.SYMBOL_OF[stretch.routine], price.in_the_rom_s, False, 0))
    the_rom_s, ours = price.costs
    measured = Measurement(the_rom_s, ours, (0, 0))     # ...between two stops of one run: no reset's instruction in either
    _priced_round_the_turns_inside(measured, price.own, price.glue, tuple(Turn(*turn, aes_switching.THE_MANAGER_S) for turn in price.turns))
    measured.line_f, measured.shared_outside = price.line_f, price.shared
    assert who == aes_ourboot.row_name(stretch) and shared_cycles(measured)[0] == shared_cycles(measured)[1], who
    return measured


def boot_slice_on(name):
    """ONE SLICE OF THE BOOT'S HEAD'S `Measurement` (above): both shores held equal on every surface
    (`boot_head.priced`, refused by name otherwise); the costs each shore's whole instruction count and its OWN
    cycles; what the two runs spent beside them (`boot_rest`) printed under the row. WHO RAN, for the general guard:
    our run's cycles in the AES's own ROM text, read off its profile (none)."""
    return _boot_measurement(boot_head.priced(boot_head.SLICES[name]), boot_head.SYMBOL)


def _boot_measurement(price, symbol):
    """A boot slice's `Measurement` out of its price (`priced`: both shores held equal, each on its own cycles): the
    costs each shore's whole instruction count and its OWN cycles, `boot_rest` what each run spent beside them. WHO RAN,
    for the general guard: our run's cycles in the AES's own ROM text, read off its profile (none)."""
    OUR_RUN.append(OurRun(symbol, _cycles_in(AES_OWN_SPANS), False, 0))
    ours, the_rom_s = price.own
    measured = Measurement((price.the_rom_s.instructions, the_rom_s), (price.ours.instructions, ours), (0, 0))
    measured.boot_rest = price.rest
    return measured


def boot_c_slice_on(name):
    """ONE SLICE OF THE BOOT IN C's `Measurement`: every held surface equal (`boot_sysvars.priced`, refused by name
    otherwise); the costs each shore's whole instruction count and its OWN cycles; what the two runs spent beside them
    (`boot_rest`) printed under the row. WHO RAN, for the general guard: our run's cycles in the AES's own ROM text."""
    return _boot_measurement(boot_sysvars.priced(boot_sysvars.SLICES[name]), boot_sysvars.ENTRY_SYMBOL)


def boot_hwinit_slice_on(name):
    """THE BIOS's HARDWARE INIT's or THE STRETCH AROUND IT's `Measurement`: every held surface equal (`boot_hwinit.priced`,
    refused by name otherwise), each shore on its own cycles; the hooks routine both run (`boot_rest`) under the row."""
    arm, kind = boot_hwinit.SLICES[name]
    return _boot_measurement(boot_hwinit.priced(arm, kind), boot_hwinit.ENTRY_SYMBOL[kind])


def boot_launch_slice_on(name):
    """THE BOOT'S LAUNCH's or ITS AUTO RUNNER's `Measurement`: every held surface equal (`boot_launch.priced`, refused by
    name otherwise), each shore on its own cycles; GEMDOS, the BIOS and the ROM's upper floppy driver both run
    (`boot_rest`, which excludes the driver ours ports on each shore: the lower driver since D4 P5a, Getbpb and Mediach
    since UD2) under the row."""
    return _boot_measurement(boot_launch.priced(boot_launch.SLICES[name]), boot_launch.ENTRY_SYMBOL)


def boot_display_slice_on(name):
    """AN ARM OF THE BOOT'S DISPLAY SLICE's `Measurement`: every held surface equal (`boot_display.priced`, refused by
    name otherwise), each shore on its own cycles; the ROM's routines both run (`boot_rest`) under the row."""
    return _boot_measurement(boot_display.priced(boot_display.SLICES[name]), boot_display.ENTRY_SYMBOL)


def boot_late_slice_on(name):
    """A MACHINE'S RUN OF THE BOOT'S LATE SLICE's `Measurement`: every held surface equal (`boot_late.priced`, refused by
    name otherwise), each shore on its own cycles; the ROM's routines both run (`boot_rest`) under the row."""
    return _boot_measurement(boot_late.priced(boot_late.SLICES[name]), boot_late.ENTRY_SYMBOL)


def boot_floppy_call_on(name):
    """A FLOPPY DRIVER CALL AT ITS ARRIVAL's `Measurement`: every held surface equal (`boot_floppy.priced`, refused by
    name otherwise), each shore its own (ours our jump and body, the ROM's its driver text ours ports); the critical-error
    handler the critical calls reach, both run, beside it (`boot_rest`); an upper call's upper-driver cycles alone (ours,
    the ROM's) in `upper_own` (R-UD-6); our critical call's tail jump (R-BX1c-3) in `bx_jump`, netted as a BX call's
    entry jumps are (`ratio_net_of_the_jump`)."""
    price = boot_floppy.priced(name)
    OUR_RUN.append(OurRun(boot_floppy.PORTED[boot_floppy.entry_of(name)], _cycles_in(AES_OWN_SPANS), False, 0))
    ours, the_rom_s = price.own
    measured = Measurement((price.the_rom_s.instructions, the_rom_s), (price.ours.instructions, ours), (0, 0))
    measured.boot_rest = price.rest
    measured.upper_own = price.upper
    measured.bx_jump = price.tail
    return measured


def bx_call_on(name, bench):
    """A BX CALL ON BOTH SHORES' `Measurement`: every held surface equal (`bx.priced`, refused by name otherwise), each shore
    its own (ours our jumps and body, the ROM's the text its ports replace); the dispatcher and the ROM's routines both run
    beside it (`boot_rest`). A call ENTERED AT A PORT'S OWN JUMP (BX2's: Blitmode, the Line-A vector set) has the oracle's
    entry charge in that jump's cycles — the charge the ROM's column carries at its own entry too — so the jump the verdict
    nets is the profile's less that charge, `bench.overhead` (measured through both doors, never typed)."""
    price = bx.priced(name)
    OUR_RUN.append(OurRun(bx.PORTED[bx.port_of(bx.CALLS[name])].symbol, _cycles_in(AES_OWN_SPANS), False, 0))
    ours, the_rom_s = price.own
    measured = Measurement((price.the_rom_s.instructions, the_rom_s), (price.ours.instructions, ours), (0, 0))
    measured.boot_rest = price.rest
    measured.bx_jump = price.jump - (bench.overhead[1] if bx.CALLS[name].entry in bx.PORTED else 0)
    measured.bx_whole = (price.ours.cycles, price.the_rom_s.cycles)
    measured.bx_derived = price.derived
    return measured


def ratio_net_of_the_jump(measured):
    """R-BX1b-3: a BX call's own ratio with OUR cycles in the jumps laid at the ROM entries taken off our side alone — the
    ROM-entry form's cost (R-P4-2) until BIND removes the jumps, as (T→G) takes the thunks off; measured off the run's
    profile (`bx.priced`), never a typed count. (R-BX1c-3) A floppy call's the same, net of our critical call's tail jump
    into the ROM's unported `$fc07ee` (`boot_floppy.priced`'s `tail`)."""
    return (measured.recreate_net - measured.bx_jump) / measured.original_net


def upper_own_within_bar(measured):
    """R-UD-6's second column: an upper floppy driver call's UPPER cycles alone (outside the lower driver's) at or under
    the bar — the lower driver's calls inside it would otherwise dilute a slow upper driver into the whole call's."""
    upper = getattr(measured, "upper_own", None)
    return upper is None or upper[0] / upper[1] <= TIER3_FUNCTION_BAR


def boot_chain_on(name):
    """A CHAIN OF THE WHOLE BOOT's `Measurement`: every boundary held (`boot_chain.priced`, refused by name otherwise), each
    shore on its own cycles; the ROM's code both run and the answers (`boot_rest`) under the row."""
    return _boot_measurement(boot_chain.priced(boot_chain.SLICES[name]), boot_head.SYMBOL)


BOOT_CHAIN_LINE = ("{indent}  the whole boot, reset to gem_entry, on its own cycles (ours: our products and the blob, our linked "
                   "trap and HBL entries among them; the ROM's: the spans it ports, its dispatcher and HBL handler); "
                   "instructions each run's whole; the ROM's code both run and the answers {rest} cycles, held equal step "
                   "by step, in neither column; held at every boundary: every register but the carries named, the megabyte "
                   "with the named mappings outside each slice's residue, the stores, every ledger, the answers "
                   "(`boot_chain.differences`)")


BOOT_FLOPPY_CALL_LINE = ("{indent}  a call of the lower floppy driver at its arrival, each shore its own (ours: the jump laid "
                         "at the ROM's entry and our body, the critical call among it; the ROM's: its driver and its "
                         "critical call); the critical-error handler both run {rest} cycles, held equal, in neither column; "
                         "our critical call's tail jump {tail} cycles, netted at the bar (R-BX1c-3); through the kit's FDC/DMA model (D4), the polls "
                         "counted; held: every register, the megabyte and the stores above the chain's floor `$74ff`, every "
                         "ledger, the chip, the disks (`boot_floppy.differences`)")
BOOT_FLOPPY_UPPER_CALL_LINE = ("{indent}  a call of the upper floppy driver at its arrival, the whole call each shore's own (ours: "
                               "the jump laid at the ROM's entry and our body, the lower driver's calls inside it ours; the "
                               "ROM's: its driver text ours ports; each shore's hdv_boot's thunk, odd buffer's bounce and "
                               "critical call among it, R-BX1c-4); the critical-error handler both shores run: {rest} cycles, "
                               "held equal, in neither column; our critical call's tail jump {tail} cycles, netted at the bar "
                               "(R-BX1c-3); the upper driver's own {upper_ours} / "
                               "{upper_rom} cycles, under the bar too (R-UD-6); held: every register (no scratch named, "
                               "R-UD-4), the megabyte and the stores outside the call's own frames (above the chain's floor "
                               "`$74ff` for B6's calls; under the entry SP on GEMDOS's stack, `B4_CALL_FRAMES` (each entry its own), for B4's), "
                               "every ledger, the chip, the disks, the lower driver's arrivals (`boot_floppy.differences`)")


BX_CALL_LINE = ("{indent}  a BIOS / XBIOS call on both shores as image runs (R-BX1-6), each its own (ours: the jump laid at the "
                "ROM's entry and the BX product's body; the ROM's: the text the port replaces); the dispatcher and the ROM's "
                "routines both run {rest} cycles, held equal, in neither column; held: every register, the megabyte and the "
                "stores outside the call's own frames (`bx.CALL_FRAMES`; a trapping call's register save, `bx.TRAP_SAVE_AREAS`), every "
                "ledger (`bx.differences`)")
BX_DERIVED_LINE = ("{indent}  " + bx.DERIVED_LABEL + " — the profile books the handler none, the vector in its PC's top "
                   "byte; low by our jump's cycles, against ours")
BX_JUMP_LINE = ("{indent}  the jump laid (R-BX1b-3): {jump} of our cycles; ours net of it {net} / ROM {rom} = {net_ratio:.2f} "
                "(the verdict's); with it {ours} = {ratio:.2f}; the whole call ours {whole_ours} / ROM {whole_rom} = "
                "{whole_ratio:.2f}")


BOOT_LATE_SLICE_LINE = ("{indent}  a slice of the boot in C on its own cycles (the overlay's and the BX product's on ours, the "
                        "ROM's slice, the five routines it ports and the BX ports' text on its); instructions each run's "
                        "whole; the cartridge hooks, GEMDOS's init and Dsetdrv, hdv_boot, hdv_init and the lower floppy "
                        "driver both run {rest} cycles, held equal, in neither column; the floppy through the kit's FDC/DMA "
                        "model (D4), the ACSI probe answered at its entry on both (D3), the clock's probe run on the capture's "
                        "plain ST (R-BX4a-1); held: every register, the megabyte and the stores outside the BIOS stack's "
                        "dead frames, every ledger, the faults, the answers (`boot_late.differences`)")


BOOT_DISPLAY_SLICE_LINE = ("{indent}  a slice of the boot in C on its own cycles (ours the overlay's and the BX product's — the "
                           "probe, the Line-A's set-up, its mode set — the ROM's its slice's and its text of those three); "
                           "instructions each run's whole; the console's re-init and the cartridge hooks both run {rest} "
                           "cycles, held equal, in neither column; held: every register, the megabyte with the hooks' return "
                           "mapped back, the stores, every ledger, the faults with our probe's stacked PC mapped back "
                           "(R-BX2-1) (`boot_display.differences`)")


BOOT_LAUNCH_SLICE_LINE = ("{indent}  a slice of the boot as the ROM's bytes on its own cycles (the overlay's on ours, the launch's text and "
                          "the AUTO runner's on the ROM's); instructions each run's whole; GEMDOS and the BIOS (the "
                          "floppy through the kit's FDC model, the clock answered at its probe's entry) both "
                          "run {rest} cycles, held equal, in neither column; the floppy driver ours ports (the lower "
                          "driver and the upper), each shore's own, is priced in neither column either (R-P5-4; pinned per row, "
                          "`test_boot_launch.OUR_DRIVER`); held: every register, the megabyte outside the pre-init mask "
                          "with our linked addresses mapped back, the stores, the GEMDOS traps, the FDC model's ledger, its "
                          "chip and port A, every ledger (`boot_launch.differences`)")


BOOT_HWINIT_SLICE_LINE = ("{indent}  a slice of the boot in C on its own cycles (the blob's on ours, the ROM's run but the "
                          "cartridge hooks on its); instructions each run's whole; the hooks both run {rest} cycles, held "
                          "equal, in neither column; held: the registers but the scratch, the megabyte outside the stack "
                          "residue with our handlers mapped back, the stores, every ledger (`boot_hwinit.differences`)")


BOOT_C_SLICE_LINE = ("{indent}  a slice of the boot in C on its own cycles (the blob's on ours, the ROM's B2 spans on its); "
                     "instructions each run's whole; the entry {rest} cycles, held equal, in neither column; held: the "
                     "registers but the scratch, the megabyte outside the stack residue with our handlers mapped back, "
                     "the stores, every ledger (`boot_sysvars.differences`)")


BOOT_SLICE_LINE = ("{indent}  a slice of the boot's head on its own cycles (the head's PCs on each shore); instructions the "
                   "whole run's, held equal; the ROM's code both run in place (memory-valid check, bank test) and the "
                   "entry {rest} cycles, held equal, in neither column; every surface held equal (`boot_head.differences`)")


STRETCH_LINE_F = ("{indent}  net of the ROM's Line-F handler ({line_f} of its {the_rom_s}, {share:.0%}): {net:.2f} — printed, part of "
                  "no rule: the bar is the table's convention's")
WHERE_THE_STRETCH_ENDS = "left out of the compare of the two machines where the stretch ends"


def _stretch_lines(stretch, measured, indent):
    """What a stretch's row says under itself: its ratio net of the ROM's Line-F handler, and the LIVE classes it
    names where it ends (each held to differ) — the dead ones are proved dead by noise, checkpoint by checkpoint."""
    ours, the_rom_s = measured.own_cycles
    lines = [STRETCH_LINE_F.format(indent=" " * indent, line_f=measured.line_f, the_rom_s=the_rom_s, share=measured.line_f / the_rom_s,
                                   net=(ours + glue_cycles_of(measured)) / (the_rom_s - measured.line_f))]
    return lines + [f"{'':<{indent}}  {WHERE_THE_STRETCH_ENDS}: {named}" for named in stretch.differs]


def _frame_the_rom_s_caller_pushed(words):
    return lambda memory, sp: struct.unpack_from(f">{words}h", memory, sp + aes.LONG_BYTES)


def _frame_our_caller_pushed(words):
    """...and the one GCC's caller left its C core: a longword an argument, after the return address and the image."""
    return lambda memory, sp: tuple(aes.signed(_long_at(memory, sp + (2 + nth) * aes.LONG_BYTES) & aes.WORD_MASK) for nth in range(words))


# ---- THE SCREEN MANAGER'S HANDLERS' ROWS: EACH SHORE'S OWN ctlmgr ARRIVING AT ITS OWN HANDLER (slice E, wave 2's close) ----
# Since FLIP 4 the screen manager's loop is our C wherever a build runs it, and a handler is run by NOTHING ELSE: so a
# handler's row is measured THERE. One run a shore (`aes_switching.ThroughAHandler`), each a bench run of code in place
# from a booted machine's idle — the ROM-booted machine on the ROM's shore, THE TAKEOVER MACHINE of the same boot on
# ours — through the case's chain to the handler's first instruction (the ROM's ctlmgr calling the ROM's routine; OUR
# ctlmgr, and our handlers above the one arrived at, calling OUR core) AND ON THROUGH THE HANDLER TO ITS RETURN, on
# the screen manager's real stack. THE ROW IS THAT SLICE: what each run spent between its arrival and its return.
# WHAT IS HELD, by name:
#   * TO THE ARRIVAL: the same processes entered, THE SAME FRAME handed the handler, the image at every stop of the
#     dispatcher's watch and at the arrival the ROM's (`_IdleStopImages`);
#   * THROUGH THE HANDLER, everything a row that switches is held to on the kit's path — by the same watches, made
#     at the arrival (`aes_switching.Switching` round `DoorWindows`): the row's own deliveries laid at ITS idles,
#     polls and door calls on both shores; one schedule; the windows of the ROM's processes equal to the cycle, none
#     of our build's cycles inside (`_vet_switched_alike`); the same door calls handed the same frames, net of the
#     same windows; the image at every stop; the OS both run equal; THE IDENTITY;
#   * WHO RAN: from the machine's idle to the handler's return NOT ONE CYCLE of our run in the ROM's own text of the
#     handler (nor in the ROM's ctlmgr), some in our core of it; the ROM's run some in its handler and none in the
#     blob; and our slice's cycles in the AES's ROM exactly its windows of the ROM's processes;
#   * WHERE THE HANDLER RETURNS: the megabyte the ROM's outside THE CLASSES THE ROW NAMES (`aes_ctlmgr.Handled.differs`,
#     as a woken row's: each must differ) and the row's own named windows (each must differ too) — every code
#     address of the registry mapped; the four streams and the odd accesses of the whole runs, equal.
# ITS COSTS ARE THE SLICE'S, IN THE TABLE'S UNIT: the kit's entry constant (the oracle's reset: `blob.overhead`) is
# added to both, as every row's two costs carry it — so a row keeps the costs it had as a kit call wherever its two
# builds do there what they did under one (measured, slice E: every row, both blobs, to the cycle on both shores).
# THE CALLEE-SAVED FILE IS HELD AS A KIT CALL HOLDS IT (`vet_the_handler_kept_its_caller_s_registers`): the kit's loop
# hands a watch the PC, A7 and the memory only, but the oracle's CPU stands stopped with its whole register file, and
# the two marks read it (`aes_boot.registers_at_the_stop`): where our handler returns, D2-D7 and A2-A6 hold what its
# caller — our ctlmgr, or our handler above it — held where it called. A clobber of a register that is DEAD in ctlmgr
# shows nowhere else (the image, the schedule and the cost are a correct routine's).
HandlerMark = namedtuple("HandlerMark", "insns cycles aes blob glue the_rom_s_body our_core")
HandlerMark.__doc__ = """A run's running totals where it stands (`ThroughAHandler`'s `mark`): its instructions and
cycles, its cycles in the AES's own spans, at the blob's PCs and in its thunks, in the ROM's own text of the handler
and in our core of it."""


class _HandlerMarks:
    """`mark()` for ONE SHORE's run through the handler `routine` (its `addrs` name; `symbol` our core of it) on
    `blob` — and, beside each mark's totals, THE CALLEE-SAVED REGISTERS as the CPU holds them at that stop
    (`callee_saved`: at the arrival, then at the return)."""

    def __init__(self, blob, glue, routine, symbol):
        self._blob, self._glue = blob, glue
        self._the_rom_s_body, self._our_core = aes_ctlmgr.the_rom_s_body_of(routine), _function_ranges(blob.elf)[symbol]
        self.callee_saved = []

    def __call__(self):
        self.callee_saved.append(aes_boot.registers_at_the_stop(CALLEE_SAVED))
        cost, blob = aes_event.run_cost(), self._blob
        return HandlerMark(cost["insns"], cost["cycles"], _cycles_in(AES_OWN_SPANS), our_cycles(blob),
                           _cycles_in(self._glue), emu.prof_cycles(*self._the_rom_s_body), _cycles_in(self._our_core))


def vet_the_handler_kept_its_caller_s_registers(who, symbol, at_the_arrival, at_the_return):
    """EVERY CALLEE-SAVED REGISTER BACK AS OUR HANDLER WAS ENTERED WITH IT (`asm_twin.CALLEE_SAVED`; the two `{name:
    value}` read where our run stood at the arrival and at the return) — what the kit's call holds a C core to
    (`vet_callee_saved`), on the real caller's own values. Refused by the register's name."""
    lost = [f"{name} = {at_the_return[name]:#x}, entered with {at_the_arrival[name]:#x}"
            for name in CALLEE_SAVED if at_the_return[name] != at_the_arrival[name]]
    assert not lost, (
        f"{who}: `{symbol}` RETURNED TO ITS CALLER WITH {'; '.join(lost)} — a callee-saved register that was not "
        f"restored. Nothing else here can see that where the register is dead in the caller: the image, the schedule "
        f"and the cost are all a correct routine's")


def vet_the_streams_alike(who, rom, ours):
    """THE FOUR OFF-IMAGE STREAMS AND THE ODD ACCESSES of the two whole runs (`rom`, `ours`: the two `Ran`) are equal —
    the only surface a store to the hardware has. Refused by name."""
    assert rom.streams == ours.streams and rom.odd == ours.odd, f"{who}: the two runs' off-image streams or odd accesses differ"


def _in_the_handler(through):
    """What a run spent between its arrival at the handler and the handler's return: a `HandlerMark` of differences."""
    return HandlerMark(*(after - before for before, after in zip(through.arrived_at, through.returned_at)))


HandlerRun = namedtuple("HandlerRun", "so_far spent in_the_rom_s_ctlmgr")
HandlerRun.__doc__ = """One shore's run through a handler, as WHO RAN reads it: its totals `so_far` where the handler
returns (from the machine's idle on), what it `spent` between the arrival and the return (`HandlerMark` each), and
the whole run's cycles in the ROM's ctlmgr."""


def vet_who_ran_the_handler(who, routine, symbol, the_rom_s, ours, in_the_rom_s_windows):
    """WHO RAN, COUNTED AT THE PCs of the two runs of a handler's row measured at its arrival (`the_rom_s`, `ours`: a
    `HandlerRun` each): FROM THE MACHINE'S IDLE TO THE HANDLER'S RETURN our run spent NOT ONE CYCLE in the ROM's own
    text of the handler `routine`, nor in the ROM's ctlmgr on its way there, and some in our core `symbol` between
    the arrival and the return; the ROM's run some in its handler and in its ctlmgr, and none in the blob; and
    between its arrival and its return our cycles in the AES's ROM are exactly its windows of the ROM's processes
    (`in_the_rom_s_windows`). Refused by name, each."""
    assert ours.so_far.the_rom_s_body == 0 < the_rom_s.spent.the_rom_s_body and ours.spent.our_core > 0 == the_rom_s.so_far.blob, (
        f"{who}: WHO RAN — from the machine's idle to the handler's return our run spent {ours.so_far.the_rom_s_body} "
        f"cycles in the ROM's own text of {routine} and {ours.spent.our_core} in `{symbol}`; the ROM's "
        f"{the_rom_s.spent.the_rom_s_body} in its handler and {the_rom_s.so_far.blob} in the blob")
    assert ours.in_the_rom_s_ctlmgr == 0 < the_rom_s.in_the_rom_s_ctlmgr, (
        f"{who}: WHO RAN — our run spent {ours.in_the_rom_s_ctlmgr} cycles in the ROM's ctlmgr on its way to the handler, "
        f"the ROM's {the_rom_s.in_the_rom_s_ctlmgr}")
    assert ours.spent.aes == in_the_rom_s_windows, (
        f"{who}: WHO RAN — between its arrival and its return OUR run spent {ours.spent.aes} cycles at the PCs of the "
        f"AES's own ROM where its windows of the ROM's processes hold {in_the_rom_s_windows}")


class _HandlerStopImages(_IdleStopImages):
    """`_IdleStopImages` for a run that goes on THROUGH A HANDLER: from the arrival on, THE ROW'S OWN NAMED WINDOWS
    (`its_own`: set where the handler's own watch is made, cleared before a shore's run) are left out too — its
    `also_dropped`, and what it names at its stops alone (`stops_only`: WHAT EACH SHORE HOLDS THERE at every stop of
    the handler's own run is kept, `held_at_the_stops`, so that a window nobody needs there can be refused)."""

    its_own, stops_only = (), ()

    def __init__(self, *made_with):
        super().__init__(*made_with)
        self.held_at_the_stops = {aes_switching.THE_ROM_S: [], aes_switching.OURS: []}

    def _spans(self, memory):
        return (*super()._spans(memory), *self.its_own)

    def _held(self, shore, memory):
        if self.its_own and self.stops_only:
            self.held_at_the_stops[shore].append(tuple(bytes(memory[lo:hi]) for lo, hi, _why in self.stops_only))

    def the_rom_s(self, memory):
        self._held(aes_switching.THE_ROM_S, memory)
        return super().the_rom_s(memory)

    def ours(self, memory):
        self._held(aes_switching.OURS, memory)
        return super().ours(memory)

    def vet_what_is_left_out_at_the_stops_alone_is_needed(self, who):
        """A WINDOW LEFT OUT AT THE HANDLER'S STOPS ALONE IS NEEDED THERE, OR REFUSED: at one stop at least of the
        handler's own run the two shores hold other bytes in it."""
        its, ours = self.held_at_the_stops[aes_switching.THE_ROM_S], self.held_at_the_stops[aes_switching.OURS]
        assert not self.stops_only or its != ours, (
            f"{who}: names {[(f'{lo:#x}', f'{hi:#x}') for lo, hi, _why in self.stops_only]} to leave out of the images at "
            f"its handler's stops, and the two shores hold the same bytes there at every one of the {len(its)}: a "
            f"window named and not needed hides a page for nothing")


def the_topped_words_as_the_c_sends_them(handed):
    """THE ROM'S DOOR FRAMES AS OUR C HANDS THEM on a row that names WM_TOPPED's four stale words
    (`aes_ctlmgr.THE_TOPPED_WORDS`; ruling W2-R2): every write of a WM_TOPPED message with its words 4..7 the C's
    four zeroes — and nothing else of any frame."""
    stale = aes_ctlmgr.STALE_WORDS_AT[1] - aes_ctlmgr.STALE_WORDS_AT[0]

    def as_sent(call):
        *before, message = call.arguments
        if (call.routine != addrs.AES_ROM_AP_RDWR or not isinstance(message, bytes) or len(message) != aes.AP_MSG_BYTES
                or int.from_bytes(message[:aes.WORD_BYTES], "big") != aes_ctlmgr.WM_TOPPED):
            return call
        return call._replace(arguments=(*before, message[:-stale] + bytes(stale)))
    return [as_sent(call) for call in handed]


def at_its_arrival_on(blob, who, handled):
    """A HANDLER'S ROW ON `blob`, MEASURED WHERE EACH SHORE'S OWN ctlmgr ARRIVES AT ITS OWN HANDLER (above; `handled`:
    an `aes_ctlmgr.Handled`): its `Measurement` — the slice's costs, own cycles, thunks, door calls and windows, as
    the kit's path spells a row through the OS — with `deepest`: how deep each run went on the screen manager's real
    stack from the machine's idle to the handler's return (the ROM's, ours: a lowest STORE, the machine's VDI under
    the traps)."""
    measured, _our_watch = through_its_handler_on(blob, who, handled)
    return measured


def through_its_handler_on(blob, who, handled):
    """...and `(that Measurement, our run's watch of the handler's own run)` — the `aes_switching.Switching` a named
    blob's battery reads its idles, polls, processes entered and door calls off (`aes_switching.measured_on`)."""
    arrival = handled.arrival
    routine, symbol, entry = arrival.routine, routines.core_symbol(arrival.routine), getattr(addrs, arrival.routine)
    arriving, switches = aes_ctlmgr.arriving(arrival), aes_ctlmgr.taken_through(handled)
    its_own = tuple(handled.row.also_dropped) if handled.row else ()
    assert not (handled.row and aes_switching.settled(handled.row).qpbs), (
        f"{who}: the handler's run leaves A QPB'S ADDRESS in an EVB — on the screen manager's real stack that is an "
        f"address in each build's own frames, a class no row names yet (`aes_ctlmgr.CLASSES`): declare it")
    words = aes_gemctrl.FRAMES[routine].size // aes.WORD_BYTES
    relocations, images, rom_image, our_image, ours_watching, door, programs = _two_shores(
        blob, who, arrival, arriving.switches, _HandlerStopImages)
    images.topped = topped = aes_ctlmgr.THE_TOPPED_WORDS in handled.differs
    images.stops_only = tuple(handled.at_stops_only)
    glue, doors = glue_of(blob), {}
    its_marks, our_marks = (_HandlerMarks(blob, glue, routine, symbol) for _shore in range(2))
    copies = residue_copies(blob)

    def the_rom_s_handling(_memory, _sp):
        images.its_own = (*its_own, *handled.at_stops_only)
        doors[aes_switching.THE_ROM_S] = the_rom_s_door_watch(symbol, entry, switches.at_calls, blocks=False)
        return aes_switching.the_rom_s(switches, entry, _the_rom_s_foreign_tally, doors[aes_switching.THE_ROM_S],
                                       images=images.the_rom_s, door=door, programs=programs, observing=copies[0].observing)

    def our_handling(_memory, _sp):
        images.its_own = (*its_own, *handled.at_stops_only)
        doors[aes_switching.OURS] = our_door_watch(blob, symbol, switches.at_calls, glue, blocks=False)
        at_idles, at_polls = (deliveries_for_our_shore(taken, blob.elf, symbol) for taken in (switches.at_idles, switches.at_polls))
        return aes_switching.ours(blob, switches, at_idles, _our_foreign_tally(blob, glue), doors[aes_switching.OURS],
                                  ledger=_our_ledger, relocated_polls=at_polls, takeover=True, images=images.ours,
                                  door=door, programs=programs, observing=copies[1].observing)

    the_rom_s = aes_switching.ThroughAHandler(
        aes_switching.ToAnArrival(arriving.switches, entry, arriving.which, _frame_the_rom_s_caller_pushed(words),
                                  tally=_the_rom_s_foreign_tally, images=images.the_rom_s, door=door, programs=programs,
                                  observing=copies[0].observing),
        the_rom_s_handling, its_marks)
    rom = _run_to_its_next_idle(rom_image, the_rom_s, blob)
    images.its_own = ()
    _mapped_at_entry(our_image, relocations)
    came_with = what_came_with(our_image, relocations)
    watch = aes_switching.ThroughAHandler(
        aes_switching.ToAnArrival(arriving.switches, blob.entry(symbol), arriving.which, _frame_our_caller_pushed(words),
                                  **ours_watching, observing=copies[1].observing), our_handling, our_marks)
    ours = _run_to_its_next_idle(our_image, watch, blob)
    # TO THE ARRIVAL: what `arriving` derived, on both shores.
    the_rom_s.arriving.vet_ended(f"{who}: the ROM's run")
    watch.arriving.vet_ended(f"{who}: our run")
    assert the_rom_s.arriving.arrived == watch.arriving.arrived == arriving.words, (
        f"{who}: our ctlmgr hands {routine} {watch.arriving.arrived} where the ROM's hands it {the_rom_s.arriving.arrived}")
    assert the_rom_s.arriving.entered == watch.arriving.entered == list(arriving.entered), (
        f"{who}: our run entered {[hex(pd) for pd in watch.arriving.entered]} on the way, the ROM's "
        f"{[hex(pd) for pd in the_rom_s.arriving.entered]}")
    vet_the_images_at_the_stops(f"{who}, to its arrival", watch.arriving.taken, the_rom_s.arriving.taken)
    # THROUGH THE HANDLER: a row that switches, held as one (the kit's path's own rules, by the same watches).
    its, mine = the_rom_s.handling, watch.handling
    our_door, its_door = doors[aes_switching.OURS], doors[aes_switching.THE_ROM_S]
    foreign = _vet_switched_alike(who, mine, its, blob)
    # A TURN OF OURS INSIDE THE HANDLER'S OWN RUN is an accessory's, behind our door (ruling W3-R3: priced by itself,
    # on a line of its own, off both of the handler's columns) — never the screen manager's: that is its own process.
    turns = turns_made(mine, its)
    assert not the_manager_s_turns(turns), f"{who}: a window of the handler's own run is a turn of the screen manager's — its own process"
    in_our_turns = sum(turn.ours + turn.glue for turn in turns)
    for each, memory in ((its, rom_image), (mine, our_image)):
        each.vet_the_programs_spans_stood(memory, "where the handler returns")
    vet_the_images_at_the_stops(who, mine.taken, its.taken)
    images.vet_what_is_left_out_at_the_stops_alone_is_needed(who)
    vet_the_same_door_calls(who, our_door, its_door, the_topped_words_as_the_c_sends_them if topped else lambda handed: handed)
    rom_bench.vet_blob_intact(symbol, our_image, (blob.base, blob.base + len(blob.blob)), blob.blob)
    vet_no_slot_names_the_rom(symbol, our_image, relocations, came_with, {**watch.arriving.foreign_codes, **mine.foreign_codes})
    # WHO RAN.
    its_slice, our_slice = _in_the_handler(the_rom_s), _in_the_handler(watch)
    in_the_rom_s_windows = foreign.in_the_aes - sum(turn.the_rom_s for turn in turns)
    vet_who_ran_the_handler(who, routine, symbol, HandlerRun(the_rom_s.returned_at, its_slice, rom.in_the_rom_s_ctlmgr),
                            HandlerRun(watch.returned_at, our_slice, ours.in_the_rom_s_ctlmgr), in_the_rom_s_windows)
    vet_who_ran_the_door(who, rom, ours, door)
    vet_the_handler_kept_its_caller_s_registers(who, symbol, *our_marks.callee_saved)
    # THE ROW: the slice, priced as a row through the OS is — net of every window: the ROM's processes', and a turn
    # of ours inside it (each shore's own, priced by itself).
    reset_insns, reset_cycles = blob.overhead
    measured = Measurement((its_slice.insns + reset_insns, its_slice.cycles + reset_cycles),
                           (our_slice.insns + reset_insns, our_slice.cycles + reset_cycles), blob.overhead)
    measured.foreign, measured.turns = foreign, turns
    measured.turns_in_the_costs = (in_our_turns, sum(turn.the_rom_s for turn in turns))
    measured.rebound_calls = our_door.closed
    measured.rebound_own, measured.rebound_glue = (sum(our_door.own_inside), sum(its_door.own_inside)), sum(our_door.glue_inside)
    measured.glue_cycles = our_slice.glue - sum(turn.glue for turn in turns)
    measured.own_cycles = (our_slice.blob - in_our_turns - measured.glue_cycles, its_slice.aes - foreign.in_the_aes)
    vet_the_windows_came_off_the_calls(who, our_door, its_door, measured)
    shared, its_shared = shared_cycles(measured)
    assert shared == its_shared, (
        f"{who}: the OS both sides run cost ours {shared} cycles and the ROM's {its_shared} between the arrival and the "
        f"return — cost moved into code counted as shared")
    vet_the_identity(who, measured, mine, its)
    vet_the_machines_where_the_runs_end(who, blob, rom, ours, handled.differs, its_own, programs)
    vet_the_desk_s_live_frames(who, blob, rom, ours, programs, copies)
    vet_the_streams_alike(who, rom, ours)
    OUR_RUN.append(OurRun(symbol, our_slice.aes, False, 0))
    lo, top = aes_takeover.spans_of(rom.memory).stack
    measured.deepest = tuple(top - min(at for at in ran.stored if lo <= at < top) for ran in (rom, ours))
    return measured, mine


def is_measured_at_its_arrival(row):
    """Is `row` a handler's of the screen manager's, measured where each shore's own ctlmgr arrives at it
    (`aes_ctlmgr.HANDLED`: declared by its battery)?"""
    return row.registered in aes_ctlmgr.HANDLED


def relocations_before_the_binding(elf, symbol, bound=code_relocations):
    """`code_relocations` LESS THE LINE-F TABLE'S KIND (band 6's binding, `aes_event.LINEF_TABLE_SLOT`): the registry as
    a run read it before slice B0 — the machine's own table, the ROM's on a ROM-made one, under every Line-F word. For a
    case of a rule whose SUBJECT is a window of the ROM's process (a row left on the ROM's screen manager), which the
    binding would otherwise make a mixture: the ROM's text over our AES. A LABELLED STAND-IN, a test's monkeypatch of
    `code_relocations` alone; no table row is measured so."""
    return tuple(each for each in bound(elf, symbol) if each.what != aes_event.LINEF_TABLE_SLOT.what)


def left_on_the_rom_s_screen_manager(row):
    """`row` (a table row) AS IT STOOD BEFORE FLIP 4: naming neither of the screen manager's spans, so run over its
    machine as the ROM made it — the screen manager's turn the ROM's own code on both shores, a foreign window. For a
    case of the foreign-window rule that keeps its subject; no table row is measured so."""
    return row._replace(dropped=tuple(drop for drop in row.dropped if drop[2] not in aes_takeover.WHYS))


def screen_manager_made_ours(blob, pokes, dropped):
    """BEFORE A MEASUREMENT'S OWN RUNS: where the row names the screen manager's spans (`aes_takeover.named_in`), OUR
    screen manager's context and frames over its machine are MADE (`aes_takeover.prepared`: the takeover boot's, or
    a run of our build's — oracle runs of their own, which may not fall inside another measurement's profile)."""
    if aes_takeover.named_in(dropped):
        aes_takeover.prepared(blob, pokes)
        lo, hi = aes_takeover.spans_of(make_image(pokes)).context
        whole = sorted((at, end) for at, end, why in dropped if why == aes_takeover.CONTEXT_WHY)
        assert whole == [(lo, hi)], (
            f"a row whose screen manager is ours drops {[(hex(at), hex(end)) for at, end in whole]} of its saved "
            f"context [{lo:#x}, {hi:#x}): the ROM's savestate stores it whole wherever its screen manager parks, and "
            f"our shore puts none of it back — a part the ROM's run left unstored would differ by two builds' frames")


def _original_windows(row, images=None, **marked):
    """(V) at the door: the ROM's own run of `row`, WATCHED at the door's entries and the addresses their Line-F words return to
    (`aes_event.ROM_RETURNS`), its deliveries laid at its calls, and PROFILED (`watched_original`, over the case's
    image): its `DoorWindows`, the whole run's cycles, and its cycles in `AES_OWN_SPANS` — the ROM's own
    (`_original_own_cycles`' figure, read off this run: an interrupted row's original has no
    unwatched run). FOR A ROW THAT SWITCHES the watch answered is the one that followed the run through the dispatcher
    (`aes_switching.Switching`), its `inner` the `DoorWindows` — None where the run arrives at no entry. A sliced
    row's run is MARKED too (`_the_rom_s_marks`: the watch's `marks`; `marked` its options)."""
    assert not (row.regs or row.psg_seed or row.schedule), (
        f"{row.symbol} / {row.case}: a door row's ORIGINAL is re-run watched with the case's image and I/O map alone")
    switches = aes_event.switching(row.delivered)
    # A ROW THAT SWITCHES is watched at the dispatcher (`aes_switching`), round its door watch where its run arrives
    # at an entry (its call then closes when its process is resumed: the watch does not `block`), alone where it
    # does not.
    watch = None
    if arrives_at_an_entry(row):
        watch = the_rom_s_door_watch(row.symbol, row.entry, aes_event.at_door_calls(row.delivered), blocks=not switches)
    if row.slice:
        watch.marked_with(_the_rom_s_marks(row, **marked))
    switched = aes_switching.the_rom_s(switches, row.entry, _the_rom_s_foreign_tally, watch, images=images) if switches else None

    def run_and_mark():
        ran = watched_original(make_image(row.pokes), row.entry, switched or watch, io_seed=row.io_seed)
        if row.slice:
            watch.marks.returned(watch.calls)
        return ran
    _final, _writes, run = _profiled(run_and_mark)
    vet_the_run_just_made(f"{row.symbol} / {row.case}: the ROM's watched run")
    return switched or watch, run["cycles"], _cycles_in(AES_OWN_SPANS)


# THE DOOR'S SLICES: a row that is ONE SLICE of a long session (`aes_event.register_slices`: the file selector's listing, a
# key of a long typing session) — both sides run the whole session, as any row taken through interrupts, and the whole
# run is held to everything a door row is held to; what is PRICED is the slice alone. Each run is MARKED at the slice's
# two ends (`aes_event.Marks`: arrivals both sides make at one PC — a door call, a trap taken, the entry, the return):
# what it had spent there, and its memory. Ours must reach each end as the ROM's does — after the same door calls, its
# memory the ROM's outside the stack band, the blob and the row's drops (`aes_event.vet_the_marks_agree`: a slice
# started a call late, or by a C that diverged before it, is refused by name) — and the row's costs, own cycles and
# glue are then the differences between the two marks, the slice under `aes_event.SLICE_INSNS`.
# (band 5 wave 3, slice M) A MARK NAMED BY THE GEM TRAP'S HANDLER IS TAKEN WHERE EACH SHORE'S OWN MACHINE HOLDS IT
# (`aes_event.KeyedOnTheGemTrap`): the ROM's run over the row's machine as it is, ours over that machine WITH THE
# REGISTRY MAPPED AT ITS ENTRY — so the day `$88` is among `aes_event.CODE_RELOCATIONS` (the door flip) our marks stop
# at the blob's own handler with no line changed here, and until then both shores' are the row's own.
def the_rom_s_gem_trap(row):
    """The `trap #2` handler the ROM's run of `row` reaches: what the row's machine holds in `$88`."""
    return aes_event.trap_handler(addrs.VECTOR_TRAP_GEM, row.pokes)


def our_gem_trap(row, blob):
    """...and the one OUR run of it on `blob` reaches: that longword as the registry maps it at a run's entry."""
    held = the_rom_s_gem_trap(row)
    for relocation in code_relocations(blob.elf, row.symbol):
        if relocation.at_entry and addrs.VECTOR_TRAP_GEM in relocation.slots:
            held = relocation.mapping.get(held, held)
    return held


def _the_rom_s_marks(row, **marked):
    """A sliced row's marks over the ROM's own run: its instructions and cycles, and its cycles in `AES_OWN_SPANS`.
    `marked`: `aes_event.Marks`' options — the session's other slices, every arrival."""
    marks = aes_event.Marks(row.slice, lambda: {**aes_event.run_cost(), "aes": _cycles_in(AES_OWN_SPANS)}, **marked)
    return marks.on(the_rom_s_gem_trap(row))


def _our_marks(row, blob, glue, **marked):
    """...and over ours, on `blob`: its instructions and cycles, and its cycles at the blob's PCs and inside `glue`."""
    marks = aes_event.Marks(row.slice, lambda: {**aes_event.run_cost(), "blob": our_cycles(blob),
                                                "glue": _cycles_in(glue)}, **marked)
    return marks.on(our_gem_trap(row, blob))


def _differing_at_a_mark(row, blob):
    """How two memories at a slice's end are compared: everywhere the bench's second differential compares the final
    images — outside the oracle's stack band, the blob's span and the row's drops. A SESSION THAT SWITCHES drops
    what a switching row drops (its saved context, the mask word, a bracket's SR word: `row.dropped`), AND AT A MARK
    THE DISPATCHER'S STACK WHOLE: our image is given back over it only as the run ENDS (`put_back_for`: the frames
    our build pushed there, deeper than the ROM's) — until then it holds them, where the ROM's run stored nothing."""
    relocations = code_relocations(blob.elf, row.symbol)
    not_yet_put_back = list(put_back_for(row.dropped))
    if aes_takeover.named_in(row.dropped):      # ...and the screen manager's two spans, WHOLE: ours until the run ends
        not_yet_put_back += [(lo, hi) for lo, hi, _why in aes_takeover.windows_of(make_image(row.pokes))]

    def excluded(address):
        return (blob.base <= address < blob.end or any(lo <= address < hi for lo, hi, _why in row.dropped)
                or any(lo <= address < hi for lo, hi in not_yet_put_back))

    def differing(ours, original):
        # ...and a code address OUR shore holds as the image of the ROM's is no difference (`code_relocations`).
        # (No session records: appl_trecord's buffer is relocated for a row's own run alone.)
        return [at for at in differing_addresses(memoryview(original), memoryview(ours), diff_spans(), excluded)
                if not _a_code_relocated(at, ours, original, relocations)]
    return differing


def _priced_on_its_slice(row, blob, original, windows, original_marks=None, our_marks=None):
    """The `Measurement` of a sliced row: the whole run's — measured, and held as a door row is — cut down to the slice. Its
    costs, glue and own cycles are each side's between its two marks; ours agree with the ROM's at both
    (above); the slice is under the cap (the whole run was held to no AES-span cycle of ours). Net of the entry's
    reset only where the slice starts at the entry: the reset is spent there. `original` and `windows` are the two runs' watches; the
    marks are theirs — the row's own runs' — or the two given: its session's runs' marks, read for this row's slice
    (`Sessions`: one pair of runs for all a session's slices)."""
    who = f"{row.symbol} / {row.case}"
    original_marks, our_marks = original_marks or original.marks, our_marks or windows.marks
    aes_event.vet_the_marks_agree(who, our_marks, original_marks, _differing_at_a_mark(row, blob))
    ours, the_rom_s = our_marks.spent(f"{who}: our run"), original_marks.spent(f"{who}: the ROM's run")
    aes_event.vet_under_the_slice_cap(who, row.slice, the_rom_s["insns"])
    first, last = (mark.calls for mark in original_marks.ends(f"{who}: the ROM's run"))
    overhead = blob.overhead if row.slice.start == aes_event.ENTRY else (0, 0)
    sliced = Measurement((the_rom_s["insns"], the_rom_s["cycles"]), (ours["insns"], ours["cycles"]), overhead)
    sliced.glue_cycles = ours["glue"]
    sliced.rebound_calls = len(windows.own_inside[first:last])
    sliced.rebound_own = (sum(windows.own_inside[first:last]), sum(original.own_inside[first:last]))
    sliced.rebound_glue = sum(windows.glue_inside[first:last])
    sliced.own_cycles = (ours["blob"] - ours["glue"] - overhead[1], the_rom_s["aes"] - overhead[1])
    sliced.foreign, sliced.turns = _foreign_inside_the_slice(who, our_marks, original_marks, getattr(windows, "window_kinds", frozenset()))
    shared, original_shared = shared_cycles(sliced)
    assert shared == original_shared, (
        f"{who}: inside its slice the OS both sides run cost ours {shared} cycles and the ROM's {original_shared}")
    return sliced


def _foreign_inside_the_slice(who, our_marks, original_marks, kinds=frozenset()):
    """THE WINDOWS INSIDE A SLICE (a session that switches: another process's turns between the slice's two marks),
    as `(the slice's Foreign, its turns of our screen manager)` — in NEITHER shore's figures for it: a mark's totals
    are the row's own process's (`aes_event.Marks`), so the slice's costs, its own cycles and its cap are net of
    them already, and nothing more comes off here. HELD ON BOTH SHORES, by name: as many windows — and, the windows
    the ROM's process's, the same whole cycles with no cycle of our build inside one (the whole run was held to that
    window by window, `_vet_switched_alike`; this holds that the two shores' marks put the same ones INSIDE this
    slice). `kinds`: whose the windows of THE WHOLE RUN are, as its watch read them off the run (`_window_classes`).
    ON A SESSION WHOSE EVERY WINDOW IS A TURN OF OUR SCREEN MANAGER (`kinds == {OURS}`) the windows inside the slice
    are ONE `Turn` together: our build's own cycles in them against the ROM's AES subtree's, the OS both run inside
    them equal. A SESSION WITH WINDOWS OF BOTH KINDS IS REFUSED BY NAME where a window lies inside the slice: a
    mark's totals do not say which kind's it is, and the ROM's process's cycles in the AES's text would be priced
    as the ROM's side of a turn with nothing of ours against them."""
    (windows, the_rom_s), (in_our_slice, ours) = (marks.foreign_inside(f"{who}: {whose}") for marks, whose in (
        (original_marks, "the ROM's run"), (our_marks, "our run")))
    its_whole, its_own = the_rom_s.get("cycles", 0), the_rom_s.get("aes", 0)
    whole, blob, glue = ours.get("cycles", 0), ours.get("blob", 0), ours.get("glue", 0)
    assert in_our_slice == windows, (
        f"{who}: inside its slice our run holds {in_our_slice} window(s) of another process where the ROM's holds "
        f"{windows} — the two shores' marks do not put the same turns of another process inside the slice")
    the_manager_is_ours = aes_switching.OURS in kinds
    assert not (windows and the_manager_is_ours and set(kinds) != {aes_switching.OURS}), (
        f"{who}: its session's run has windows of BOTH KINDS (turns of our screen manager and windows of the ROM's "
        f"process) and {windows} lie(s) inside this slice — the marks do not say whose: priced as one turn, the ROM's "
        f"process's AES cycles would stand against nothing of ours")
    if the_manager_is_ours and windows:
        assert whole - blob == its_whole - its_own, (
            f"{who}: inside its slice, in our screen manager's turn(s), the OS both run cost ours {whole - blob} cycles "
            f"and the ROM's {its_whole - its_own}")
        return Foreign(windows, its_whole, its_own), (Turn(blob - glue, its_own, glue, whole - blob),)
    assert (whole, blob) == (its_whole, 0), (
        f"{who}: inside its slice our run holds {in_our_slice} foreign window(s) of {whole} cycles, {blob} of "
        f"them our build's, where the ROM's holds {windows} of {its_whole} — the two shores' marks do "
        f"not put the same turns of another process inside the slice")
    return Foreign(windows, its_whole, its_own), ()


def _original_own_cycles(row):
    """The ROM's own cycles over `row`'s case: the ORIGINAL run alone, profiled, inside `AES_OWN_SPANS` (under the row's
    declared budget, a named plain row's: `case.row_cap`)."""
    _profiled(lambda: emu.run(make_image(row.pokes), row.entry, dict(row.regs or {}), psg_seed=row.psg_seed,
                              io_seed=row.io_seed, schedule=row.schedule, **case.row_cap(row.registered)))
    return _cycles_in(AES_OWN_SPANS)


def _measure_through_the_os(row, bench):
    """A (V) row, PROFILED: the `Measurement` carries `own_cycles` (ours, the ROM's) beside its costs — and, measured
    as shipped, `glue_cycles` too. Ours is every cycle at the blob's PCs less the thunks'; the ROM's comes from its
    own run (`_original_own_cycles`), and the measurement's run of BOTH must spend exactly that much in the AES's
    spans: a cycle more is our build executing the AES's ROM bytes, which would be counted as the ROM's own. A SLICED
    row's is then cut to its slice (`_priced_on_its_slice`)."""
    measured, blob, original, windows = _held_through_the_os(row, bench)
    return _priced_on_its_slice(row, blob, original, windows) if row.slice else measured


def _held_through_the_os(row, bench, **marked):
    """...the WHOLE run's `Measurement`, held to everything (V) holds a row to, at the door too — with the blob it was measured
    on and the two runs' door watches (None for a row that reaches no door): `(measured, blob, original, windows)`. A
    sliced row's runs are marked (`marked`: `aes_event.Marks`' options)."""
    through_the_door, switches = arrives_at_an_entry(row), aes_event.switching(row.delivered)
    who = f"{row.symbol} / {row.case}"
    assert through_the_door or switches or not row.delivered, f"{who}: interrupts delivered at no door entry"
    assert row.delivered or not row.slice, f"{who}: a sliced row is taken through interrupts"
    # (A SLICED SESSION THAT SWITCHES is marked through its door watch, which the dispatcher's watch holds as its
    # inner one: no mark inside a foreign window, every mark's totals the row's own process's — `aes_event.Marks`.)
    assert through_the_door or not row.slice, (
        f"{who}: a sliced row whose run arrives at no door entry — its marks are taken by the door's watch, and this "
        f"run has none")
    shipped = ships_through_a_call(row)
    blob = shipped_bench() if shipped else bench
    if switches:                        # ...BEFORE THE ROW'S OWN RUNS: runs of the oracle's own, and none of this row's
        screen_manager_made_ours(blob, row.pokes, row.dropped)
        OUR_RUN.clear()
        DOOR_SPLIT.clear()
    original = switched_original = None
    if through_the_door or switches:
        # (...a run that switches: its image taken at every stop of the dispatcher's watch — `_StopImages`)
        imaged = {"images": images_at_the_rom_s_stops(blob, row.symbol, switches, row.dropped)} if switches else {}
        original, original_watched, original_own = _original_windows(row, **imaged, **marked)
        if switches:
            switched_original, original = original, original.inner
    else:
        original_own = _original_own_cycles(row)
    # A twin's own row ENTERS the twin: no arrival at its first instruction (`DoorStops.entered_at`).
    glue = glue_ranges() if shipped else alcyon_entry_ranges(bench.elf)
    windows = (our_door_watch(blob, row.symbol, aes_event.at_door_calls(row.delivered), glue, blocks=not switches)
               if through_the_door else None)
    if row.slice:
        windows.marked_with(_our_marks(row, blob, glue, **marked))
    switched = our_switching_watch(blob, switches, row.symbol, windows, row.dropped) if switches else None
    original_watch = aes_event.delivering(row.delivered, row.entry) if row.delivered else None
    if shipped:
        measured = _measure_as_shipped(row, switched or windows, original_watch)
    else:
        measured = _profiled(lambda: _measure_call(bench, row, switched or windows, original_watch))
        measured.glue_cycles = _cycles_in(alcyon_entry_ranges(bench.elf))
    measured.foreign = _vet_switched_alike(who, switched, switched_original, blob) if switches else NO_FOREIGN_WINDOW
    measured.turns = turns_made(switched, switched_original) if switches else ()
    if windows is not None:             # ...whose the whole run's windows are: what a slice of it is priced by
        windows.window_kinds = frozenset(_window_classes(switched)) if switches else frozenset()
    if switches:
        vet_the_images_at_the_stops(who, switched.taken, switched_original.taken)
    held = aes_event.every_switching_row().get(row.registered)
    if switches and held:
        # ...and A QPB'S ADDRESS THE ROW DROPS (a wait on a pipe, woken or cancelled: one longword of a freed EVB)
        # names, on our blob, the same QPB the ROM's run parked — held to what our run's watch saw while the wait's
        # frame was live (`aes_switching.vet_our_qpbs`; an unregistered row's measurement carries no such record; a
        # target-only row's — band 6 W3a's, no companion — is the one vet of its QPB).
        aes_switching.vet_our_qpbs(who, held.qpbs, switched)
    # WHAT THE WINDOWS HOLD OF THE AES'S ROM: on the ROM's shore all of them (a turn of our screen manager is the
    # ROM's ctlmgr's turn there); on ours the ROM's process's alone — a turn of ours holds none (held above).
    foreign_in_the_aes, in_the_rom_s_windows = measured.foreign.in_the_aes, the_rom_s_windows(measured).in_the_aes
    in_our_turns = sum(turn.ours + turn.glue for turn in measured.turns)
    if row.slice:
        windows.marks.returned(windows.calls)
    measured.rebound_calls = windows.closed if windows else 0
    measured.rebound_own = (sum(windows.own_inside), sum(original.own_inside)) if windows else (0, 0)
    measured.rebound_glue = sum(windows.glue_inside) if windows else 0
    if through_the_door or switches:
        assert original_watched == measured.original_cycles, (
            f"{row.symbol} / {row.case}: the ORIGINAL's watched run cost {original_watched} cycles and its run "
            f"{measured.original_cycles} — the windows were read off another run")
    if through_the_door:
        vet_the_same_door_calls(who, windows, original)
    through_the_table = vet_the_back_edge(f"{row.registered}") if switches else 0
    ours_in_the_aes = _cycles_in(AES_OWN_SPANS) - original_own - in_the_rom_s_windows - through_the_table
    assert not ours_in_the_aes, (
        f"{row.symbol} / {row.case}: our build spent {ours_in_the_aes} cycles inside the AES's own ROM spans — a (V) "
        f"row's C reaches the ROM only through the trap, never the AES's code itself (a `jsr` past a twin, a "
        f"code address in data nobody relocated)"
        + (f" — beyond the {in_the_rom_s_windows} of its windows of the ROM's process, which both shores run"
           if in_the_rom_s_windows else ""))
    if through_the_door:
        vet_the_windows_came_off_the_calls(who, windows, original, measured)
    # Net of the reset both entries are charged (`Measurement`), which each tally places at its entry: own spans both
    # — and of EVERY WINDOW: the ROM's process's, the ROM's code on both shores, and our screen manager's turns, our
    # build's own cycles (and their thunks') on ours and the ROM's ctlmgr's on its shore, priced by themselves.
    reset = measured.overhead_cycles
    measured.glue_cycles = glue_cycles_of(measured) - sum(turn.glue for turn in measured.turns)
    # (...and the ROM's code a declared call through the table runs on OUR shore — its body and the handler under it —
    # is ours to own as it is the ROM's: the same work, in both own columns)
    measured.own_cycles = (our_cycles(blob) - in_our_turns - glue_cycles_of(measured) - reset + through_the_table,
                           original_own - foreign_in_the_aes - reset)
    measured.turns_in_the_costs = (in_our_turns, sum(turn.the_rom_s for turn in measured.turns))
    shared, original_shared = shared_cycles(measured)
    assert shared == original_shared, (
        f"{row.symbol} / {row.case}: the OS both sides run cost ours {shared} cycles and the ROM's {original_shared} — "
        f"cost moved into code counted as shared (a jump into ROM code past the trap, other VDI arguments)")
    vet_the_identity(who, measured, switched, switched_original)
    return measured, blob, original, windows


# ONE PAIR OF RUNS PRICES EVERY SLICE OF A SESSION. A session's rows are one machine and one set of deliveries
# (`aes_event.session_of`: one record), so measuring each row whole ran the same three sessions — the ROM's watched
# run, then the bench's original and ours — once per slice: 29 rows over 5 sessions, 87 whole sessions where 15 do.
# A `Sessions` measures a session ONCE, both runs marked at the ends of ALL its registered slices
# (`aes_event.Marks`' `others`), and cuts every row of it out of that pair (`_priced_on_its_slice`: each row still held
# to the ROM at its own two ends, under the cap, its shared cycles equal). What a row is refused for is kept and
# raised when that row is asked for. The runs' marks — a memory per end — are dropped once the rows are cut: nothing
# kept holds a watch (a refusal is kept WITHOUT its traceback, whose frames hold both), and a watch is no reference
# cycle (`aes_event.DoorStops`), so the marks go when `_session_s_rows_priced` returns.
# A memo is its holder's (`table`'s, a test module's fixture) and ONE BUILD's — the bench it is made with: a row
# measured WITHOUT one (`measure(row, bench)`) is always its own three runs, which is what a case that changes the run
# (a RED test's astray build) needs.
class Sessions:
    """`measure(row)` for the sliced rows of sessions over ONE build (`bench`), each session measured once (above):
    `aes_event.OncePerSession`, the value a session's rows priced."""

    def __init__(self, bench):
        self.bench = bench
        self._priced = aes_event.OncePerSession(lambda row: _session_s_rows_priced(row, bench))

    def measure(self, row):
        if not any(each is row for each in ROWS):
            return measure(row, self.bench)     # not the table's own row (a case's variant of one): its own runs
        priced = self._priced(row.registered, _machine_of(row), row)[row.symbol, row.case]
        if isinstance(priced, AssertionError):
            raise priced
        return priced


def _machine_of(row):
    """What `row`'s runs are over: all of it but its names and its slice — what a session's rows share."""
    return row._replace(case=None, slice=None, registered=None)


def session_of(row):
    """The session `row` is of (`aes_event.session_of`, by the name its case is registered under) — None for a row
    taken through no interrupts. A SLICED row that names no session is refused by name: priced by its own three
    runs it would cost the table's one lever without a word."""
    session = aes_event.session_of(row.registered)
    assert session is not None or not row.slice, (
        f"{row.symbol} / {row.case}: a sliced row registered as {row.registered!r}, which names no session "
        f"(`aes_event.INTERRUPTED_ROWS`)")
    return session


def registered(row):
    """...and that session's record for a row that has one: its routine, arguments, machine, deliveries and budget."""
    session = session_of(row)
    assert session is not None, f"{row.symbol} / {row.case}: no row taken through interrupts ({row.registered!r})"
    return session


def rows_of_the_session(session):
    """The sliced rows of ROWS that are `session`'s (`session_of`), in the table's order."""
    return [row for row in ROWS if row.slice and session_of(row) is session]


def _session_s_rows_priced(row, bench, **marked):
    """Every row of `row`'s session priced off ONE pair of runs: `{(symbol, case): its Measurement, or the
    AssertionError it is refused by}`. The premise is held by name: the session's rows are `row` but for their names
    and slice. A refusal of the WHOLE run is every row's, and raised here."""
    rows = rows_of_the_session(session_of(row))
    assert all(_machine_of(each) == _machine_of(row) for each in rows), (
        f"{row.symbol} / {row.case}: the rows of its session are not one machine — they cannot share a run")
    others = tuple(each.slice for each in rows if each.slice != row.slice)
    _VETTED.clear()
    _measured, blob, original, windows = _held_through_the_os(row, bench, others=others, **marked)
    assert not drops_held_to_our_run(row) or _VETTED, (
        f"{row.symbol} / {row.case}: its session drops a word OUR run must have stored too, and the session's runs "
        f"never asked our ledger — the drop would be one-sided for every slice of it")
    priced = {}
    for each in rows:
        try:
            priced[each.symbol, each.case] = _priced_on_its_slice(
                each, blob, original, windows, original.marks.cut_to(each.slice), windows.marks.cut_to(each.slice))
        except AssertionError as refused:
            priced[each.symbol, each.case] = refused.with_traceback(None)   # its frames hold the watches, and their marks
    return priced


# WHAT NO SLICE PRICES. A session's registered slices need not cover it: between them lie STRETCHES no row prices (a
# dialog's keys 2..36, the selector's first listing in a session that prices its clicks), and a dear stretch of C
# placed in one would leave the table without a word. So each session is also cut WHOLE — at every DOOR CALL its run
# makes and at its registered slices' own ends (`aes_event.Marks`' `every_door_call`, both shores, the two timelines
# held to the same arrivals after the same door calls) — and every stretch between consecutive cuts that no
# registered slice covers is priced as a slice is: each shore's OWN cycles between the two (`uncovered_stretches`).
# `test_tier3.py` holds each at or under its routine's worst registered row.
# CUT AT DOOR CALLS, NOT AT EVERY TRAP: a door call is the arrival both shores are held to by COUNT, and the stretches
# between two of them are shapes the size the table prices (a key, a click, a listing). Between two TRAPS the two
# builds do the same work a handful of instructions either side of the trap, and a stretch that fine has a ratio of
# its own that no row's average would bound (measured: Fsfirst to the first Fsnext, 158 ROM instructions, 420 own
# cycles against 468 — 0.90 inside a read priced at 0.84; 1,264 instructions between two of fm_do's VDI calls, 0.85
# inside a key priced at 0.77).
# `own_cycles`: (ours, the ROM's), as a row's; `rebound_own`: what the calls of rebound entries inside it cost each shore
Stretch = namedtuple("Stretch", "start stop insns own_cycles rebound_own", defaults=((0, 0),))


def _ratio_of(ours, original):
    """`ours / original` — 0 where neither shore spent a cycle, and past every bar where ours alone did."""
    return ours / original if original > 0 else float("inf") if ours > 0 else 0.0


def stretch_ratio(stretch):
    """A stretch's own ratio — 0 where neither shore spent a cycle of its own in it (all of it the OS both run), and
    past every bar where ours alone did."""
    return _ratio_of(*stretch.own_cycles)


def stretch_caller_ratio(stretch):
    """...and its CALLER's own ratio: each shore's own cycles net of the rebound entries' calls inside the stretch
    (`caller_own_ratio`, a row's second count)."""
    return _ratio_of(*(own - inside for own, inside in zip(stretch.own_cycles, stretch.rebound_own)))


def _arrivals_held_equal(who, ours, the_rom_s):
    """Both shores' timelines are the same arrivals, each after the same door calls — refused by name at the first
    that is not: a trap our build takes that the ROM's run does not (or the other way), or takes a door call late."""
    differ = aes_event.first_to_differ(*([(arrival.at, arrival.calls) for arrival in shore] for shore in (ours, the_rom_s)))
    assert differ is None, (
        f"{who}: our run's arrival {differ} is {ours[differ].at if differ < len(ours) else 'none'} where the ROM's is "
        f"{the_rom_s[differ].at if differ < len(the_rom_s) else 'none'} — the two runs do not make the same arrivals "
        f"(ours {len(ours)}, the ROM's {len(the_rom_s)})")


def uncovered_stretches(row, bench, covered=None):
    """The stretches of `row`'s session that none of the slices `covered` prices (every registered slice of the
    session, by default), each a `Stretch` priced on both shores' own cycles (above). ONE pair of runs, marked at
    every door call; the whole run held as any door row's."""
    slices = [each.slice for each in rows_of_the_session(session_of(row))]
    _measured, blob, original, windows = _held_through_the_os(
        row, bench, others=tuple(each for each in slices if each != row.slice), every_door_call=True)
    entry = aes_event.Arrival(aes_event.ENTRY, 0, None)
    the_rom_s, ours = ([entry] + watch.marks.timeline for watch in (original, windows))
    _arrivals_held_equal(f"{row.symbol} / {row.case}", ours, the_rom_s)
    index = {arrival.at: nth for nth, arrival in enumerate(the_rom_s)}
    priced = set()
    for start, stop in (slices if covered is None else covered):
        priced.update(range(index[start], index[stop]))
    return [_stretch(ours[nth:nth + 2], the_rom_s[nth:nth + 2], blob.overhead[1] if nth == 0 else 0,
                     (windows.own_inside, original.own_inside))
            for nth in range(len(the_rom_s) - 1) if nth not in priced]


def _between(arrivals, total):
    """What a run spent of the running total `total` between two consecutive `arrivals` of its timeline (the entry's
    has spent nothing)."""
    first, last = ((arrival.spent or {}).get(total, 0) for arrival in arrivals)
    return last - first


def _stretch(ours, the_rom_s, reset, rebound_own=((), ())):
    """The `Stretch` between two consecutive arrivals — each shore's pair, and the entry's `reset` cycles where the
    stretch starts at the entry: each shore's OWN cycles as a row's are (ours the blob's less its glue, the ROM's
    its AES spans). `rebound_own`: each shore's `DoorWindows.own_inside` (ours, the ROM's) — what the rebound
    entries' calls inside the stretch cost."""
    first, last = the_rom_s
    mine = _between(ours, "blob") - _between(ours, "glue") - reset
    its = _between(the_rom_s, "aes") - reset
    inside = tuple(sum(shore[first.calls:last.calls]) for shore in rebound_own)
    return Stretch(first.at, last.at, _between(the_rom_s, "insns"), (mine, its), inside)


def shared_cycles(measured):
    """(V): `(ours, the ROM's)` cycles in the OS both sides run — each side's whole, less its own and our thunks', and
    less what the turns of OUR SCREEN MANAGER inside the run spent of each shore's own (`turns_in_the_costs`: a row
    priced whole holds them in its costs; a slice's are net of every window already). What is left holds the windows
    of the ROM's process, equal on both shores, and the OS inside our screen manager's turns, equal too."""
    ours, original = measured.own_cycles
    our_turns, the_rom_s_turns = getattr(measured, "turns_in_the_costs", (0, 0))
    # (A row of ctlmgr's own is read the same way: its own cycles ARE its turns' — the windows of the ROM's processes
    # are what both run — and an accessory's turn inside it, behind our door, is each shore's own too, off both:
    # `turns_in_the_costs`. THE DISPATCH THAT BRINGS THE FIRST PROCESS IN — the ROM's dispatcher's loop, its Line-F
    # callees ours on our shore since band 6's binding — is each shore's own as well, off both: `first_dispatch`.)
    our_dispatch, the_rom_s_dispatch = getattr(measured, "first_dispatch", (0, 0))
    return (measured.recreate_net - ours - glue_cycles_of(measured) - our_turns - our_dispatch,
            measured.original_net - original - the_rom_s_turns - the_rom_s_dispatch)


def vet_the_identity(who, measured, ours=None, the_rom_s=None):
    """THE IDENTITY OF A ROW'S PRICE, ON BOTH SHORES — refused by name where a term is off by a window:

        the whole run = its own cycles (the caller's own + its calls of rebound entries) + our thunks'
                        + the turns of our screen manager + the windows of the ROM's process
                        + the OS both run outside every window

    with the last term THE SAME NUMBER on both shores, and each term from a tally of its own: the costs from the
    kit's two runs, the own columns from the cycle profile's totals, the windows from the dispatcher's watches
    (`ours`, `the_rom_s`: their `foreign`, taken where each window opens and closes). A window priced as the wrong
    kind, taken off one column and not the other, or counted twice breaks it.

    WHAT IT IS, AND IS NOT (FLIP 4's review). It is BOOK-KEEPING held with `==`: a guard that the terms the table
    prints for a row re-add to the two wholes — it catches a term dropped, a window's kind mistaken in the price, a
    turn taken off one column alone. It is NOT an independent measurement: the equality of the last term follows
    from `shared_cycles`' equality and `_vet_switched_alike`'s per-window ones (which are the measurements), and THE
    ROM'S HALF OF THE SECOND CHECK IS AN ALGEBRAIC TAUTOLOGY (`the_rom_s_windows` is defined as the windows' whole
    less the turns': the two re-add whatever the run did) — only our half of it says anything. ASKED ON THE TABLE'S
    PATH ALONE (`_held_through_the_os`, its one caller): the batteries' path (`switching_run_on`) and ctlmgr's own
    rows (`idle_to_idle_on`) carry no own columns to re-add — they pin the whole run and every turn exactly, and
    hold what runs outside every window equal on both shores, instead."""
    own, the_rom_s_own = measured.own_cycles
    turns, windows = turns_of(measured), the_rom_s_windows(measured)
    in_our_turns = sum(turn.ours + turn.glue + turn.shared for turn in turns)
    in_its_turns = sum(turn.the_rom_s + turn.shared for turn in turns)
    outside = measured.recreate_net - own - glue_cycles_of(measured) - in_our_turns - windows.whole
    its_outside = measured.original_net - the_rom_s_own - in_its_turns - windows.whole
    assert outside == its_outside and outside >= 0, (
        f"{who}: THE IDENTITY DOES NOT HOLD — whole = own + thunks + our screen manager's turns + the ROM's windows + "
        f"the OS outside them: ours {measured.recreate_net} = {own} + {glue_cycles_of(measured)} + {in_our_turns} + "
        f"{windows.whole} + {outside}; the ROM's {measured.original_net} = {the_rom_s_own} + {in_its_turns} + "
        f"{windows.whole} + {its_outside} — the OS both run outside every window must be one number")
    if ours is not None:                # ...and the windows are the watches' own, window by window
        whole_in_ours = sum(window[TALLY_WHOLE] for window in ours.foreign)
        whole_in_its = sum(window[TALLY_WHOLE] for window in the_rom_s.foreign)
        assert (whole_in_ours, whole_in_its) == (in_our_turns + windows.whole, in_its_turns + windows.whole), (
            f"{who}: the windows the dispatcher's watches tallied hold {whole_in_ours} cycles of our run and "
            f"{whole_in_its} of the ROM's, and the row is priced net of {in_our_turns + windows.whole} and "
            f"{in_its_turns + windows.whole}: a window is missing from the price, or counted twice")


# THE SECOND COUNT A DOOR ROW IS HELD BY: ITS CALLER'S OWN CYCLES, NET OF THE REBOUND ENTRIES. Nothing is taken off
# for a rebound entry's call: the twin's cycles are OURS and the ROM routine's the ROM's, inside both own columns. That is what
# makes the row a differential of the whole call — and it lets the CALLER's body hide in the entry's cost: gr_stilldn
# is 340 cycles of its own round an ev_multi of 5,374, six per cent of its own denominator once ev_multi is C, and a
# body seven times dearer would pass a bar held on the whole. So every row whose run arrives at a rebound entry is
# held TWICE, both by derivation:
#   (whole) its own ratio — every cycle of ours against the ROM's own, the rebound entries' calls in both;
#   (own)   THE CALLER'S OWN — each shore's own cycles less what the rebound entries' calls cost it
#           (`DoorWindows.own_inside`: the twins' cycles on our shore, the ROM routines' on the original's; unequal,
#           and held equal by nobody — the entries' own rows price the twins).
# A row with no such call has one count: the two are the same number. The table prints the second under the row
# wherever a call of a rebound entry is in it.
def rebound_own_of(measured):
    """`(ours, the ROM's)`: what the calls of rebound entries cost each shore inside `measured` — nothing, for a
    measurement no door watch made."""
    return getattr(measured, "rebound_own", (0, 0))


def caller_own_cycles(measured):
    """`(ours, the ROM's)`: a (V) row's own cycles NET of the rebound entries' calls (above). THE INVARIANT OF A
    SECOND COUNT, held on each shore where it is read: what the calls cost lies between nothing and the row's own
    cycles — a call is PART of the run. A figure outside that came off the wrong thing (a foreign window taken off
    a call's cost twice makes it negative, and the caller's own count larger than the row's)."""
    inside = rebound_own_of(measured)
    assert all(0 <= calls <= own for own, calls in zip(measured.own_cycles, inside)), (
        f"the calls of rebound entries cost (ours, the ROM's) {inside} of a run whose own cycles are "
        f"{measured.own_cycles}: a call's cost is neither negative nor more than the run it is part of")
    return tuple(own - calls for own, calls in zip(measured.own_cycles, inside))


def caller_own_ratio(measured):
    """The second count (above): the caller's own cycles, ours against the ROM's."""
    return _ratio_of(*caller_own_cycles(measured))


def caller_glue_cycles(measured):
    """THE CALLER'S OWN THUNKS: the row's glue cycles less the ones that ran INSIDE a rebound entry's call
    (`DoorWindows.glue_inside`: the twin's road to a transcribed core, the entry's). Which side of a window a thunk
    ran on is MEASURED, call by call — never read off which function the listing puts the `jsr` in."""
    return glue_cycles_of(measured) - getattr(measured, "rebound_glue", 0)


def caller_own_ratio_with_glue(measured):
    """...and the second count WITH those thunks counted back, as `own_ratio_with_glue` is the first's: the number
    of it that ships, and the one a pin of it is written at."""
    ours, original = caller_own_cycles(measured)
    return _ratio_of(ours + caller_glue_cycles(measured), original)


def counts_within_bar(measured):
    """Is a (V) row at or under the bar ON BOTH COUNTS — its own ratio, and its caller's own?"""
    return own_ratio(measured) <= TIER3_FUNCTION_BAR and caller_own_ratio(measured) <= TIER3_FUNCTION_BAR


def counts_within_bar_with_glue(measured):
    """...and on both WITH THEIR THUNKS: the row's own with all of them, the caller's own with the caller's."""
    return (own_ratio_with_glue(measured) <= TIER3_FUNCTION_BAR
            and caller_own_ratio_with_glue(measured) <= TIER3_FUNCTION_BAR)


def has_a_second_count(measured):
    """Did this row's run call a rebound entry — is it held on the caller's own count too?"""
    return bool(getattr(measured, "rebound_calls", 0))


def gated_ratio(row, measured):
    """The ratio the bar is held to, and the table prints: a (V) row's OWN ratio, every other row's whole one."""
    return own_ratio(measured) if goes_through_the_os(row) else measured.ratio


def pinned_ratio(row, measured):
    """The ratio a pin or an acceptance is written at: the number that SHIPS — a (V) row's own ratio with its thunks'
    cycles counted back, as a (T→) row's whole ratio already includes them; every other row's whole one."""
    return own_ratio_with_glue(measured) if goes_through_the_os(row) else measured.ratio


def carried_by_its_own_instructions(row, measured):
    """(T←): is `row` a `.S` row whose own instructions are at or under the bar, the rest being C already accepted?"""
    return calls_into_c(row) and own_within_bar(row, measured) and cited_acceptances_stand(row)


def _measure_transcription(row, bench):
    """A `.S` row's `Measurement` (`RomBench.measure_transcription`). IT DROPS NOTHING: both shores are entered with
    ONE register file, the status register in it, and compared whole — a `.S` bracket stores the very word the ROM's
    does. A transcription row that names a drop is refused by name (the kit's door for it takes none: the drop would
    be read by nobody, and what it meant to excuse compared all the same — or, one day, not)."""
    assert not row.dropped, (
        f"{row.symbol} / {row.case}: a transcription row drops {[(f'{lo:#x}', f'{hi:#x}') for lo, hi, _why in row.dropped]} "
        f"— a `.S` row is compared whole (one register file on both shores): nothing of it differs by nature")
    return bench.measure_transcription(row.entry, row.symbol, row.regs, pokes=row.pokes, psg_seed=row.psg_seed,
                                       io_seed=row.io_seed, staged_entry=row.staged_entry, shared_entry=row.shared_entry)


@contextlib.contextmanager
def originals_capped_by_the_row_s_budget(registered):
    """A NAMED PLAIN ROW'S DECLARED BUDGET (`case.row_cap`, the user's ruling of 2026-10-23) as the cap of every
    unwatched run of its ORIGINAL inside a measurement of the row registered as `registered` — the kit's
    `_both_sides` runs it by `emu.run` at the oracle's own 200,000, which the row's run is past; nothing changes for a
    row that declares none."""
    cap = case.row_cap(registered)
    if not cap:
        yield
        return
    run = emu.run
    emu.run = functools.partial(run, **cap)
    try:
        yield
    finally:
        emu.run = run


def measure(row, bench, sessions=None):
    """One row's `Measurement` — which is also its second differential, so this raises on a target
    build that does not equal the original. `sessions` (a `Sessions`, made over this `bench`): the holder's
    memo of sessions measured, through which a session's sliced rows share one pair of runs.

    The two relations are the kit's, not a choice made here: a C core owes its caller a return value
    and the callee-saved file, and an m68k transcription owes it the WHOLE register file the ROM's
    own instructions leave (`tools/recreate_kit/rom_bench.py`). A row that ships through a call (T→) is
    measured on the shipped blob, whatever `bench` was handed, and profiled for its glue (T→G); a (V) row
    is profiled for its glue on whichever blob prices it — an Alcyon entry is glue on both — and every
    other row's glue is 0 (`glue_cycles_of`), because it enters no thunk. A `.S` row that calls C through
    thunks of its own (T←) is profiled on `bench` and split into its own instructions and the rest.
    """
    if sessions is not None and row.slice:
        assert sessions.bench is bench, (
            f"{row.symbol} / {row.case}: asked of sessions measured over another build — a memo is one build's")
        return sessions.measure(row)    # ...whose one pair of runs is held to the rule where it is made
    _VETTED.clear()
    OUR_RUN.clear()
    DOOR_SPLIT.clear()
    THROUGH_THE_TABLE_RUN.clear()
    with originals_capped_by_the_row_s_budget(row.registered):
        measured = _measured_on_its_path(row, bench)
    vet_our_run_kept_out_of_the_aes(row, bench, measured)
    assert not drops_held_to_our_run(row) or _VETTED, (
        f"{row.symbol} / {row.case}: the row drops bytes OUR run must have stored too (an SR save word, a QPB's "
        f"address, a saved context) and was measured on a path that never asked our ledger — the drop would be one-sided")
    return measured


# THE GENERAL GUARD: NO RUN OF OURS EXECUTES THE AES'S OWN ROM BUT WHERE THE ROW DECLARES IT. (V) holds its
# rows to it, at the door too (`_held_through_the_os`: an AES-span cycle of ours is refused) — but which
# rows ARE theirs is read off the build's static call graph, and a call through a POINTER IN DATA is in no graph: a
# plain C row whose routine `jsr`s what a queue entry, a saved vector or a walked routine's slot holds would run the
# ROM's own AES routine over our memory and be priced "equal" on the ROM's own instructions (measured: forker over a
# ROM-made queue with its relocation off — 61,120 cycles of ours in the AES's text, the row at 1.00). So EVERY row's
# own run is profiled (`RomBench._call`: OUR_RUN) and held, whatever its path — plain, shipped, through the OS, a
# `.S`, a (T←) one: our cycles at the PCs of AES_OWN_SPANS are exactly the row's DECLARED ones — the ROM text a row
# is declared to enter by a pointer the MACHINE holds (ENTERED_BY_THE_MACHINE_S_POINTER) — and nothing for a row
# that declares none. Measured over the table as it
# stands: of 1,890 rows one spends a cycle of ours there undeclared — drawrat's `.S` row, below.
#
# THE ONE DECLARATION: drawrat ($fed412) calls the cursor routine AES_DRWADDR holds — in the snapshot the ROM's own
# bare `rts` (justretf, $fed424: no cursor routine saved). The `.S` transcription run over that ROM-made machine
# enters those two bytes, sixteen cycles, as the ROM's run does. Relocating the slot (the fork codes' arrangement)
# would move the row's register file instead — a transcription is held to the WHOLE file, and A0 is the routine's
# address — so the span is declared, and the guard holds our run to having spent in it exactly what the declaration
# says. On a machine OUR code made the slot would hold our own `aes_rom_justretf`: gem_main and appl_tplay install it,
# routines not reconstructed yet (`test_aes_irq.OWED_BY_ROUTINES_NOT_RECONSTRUCTED`).
# `slot`: the longword of the machine that holds the pointer; `span`: the ROM text it leads into, `[lo, hi)`;
# `cycles`: what a run spends there.
EnteredByAPointer = namedtuple("EnteredByAPointer", "slot span cycles why")
RTS_CYCLES = 16
ENTERED_BY_THE_MACHINE_S_POINTER = {
    ("aes_rom_drawrat", "no cursor routine saved: the bare `rts`"): EnteredByAPointer(
        aes.header_constants("gsxif.h")["AES_DRWADDR"], (addrs.AES_ROM_JUSTRETF, addrs.AES_ROM_JUSTRETF + aes.WORD_BYTES),
        RTS_CYCLES, "AES_DRWADDR in the snapshot holds the ROM's justretf: drawrat's `jsr (a0)` enters its `rts`"),
}
DECLARED_SPANS = tuple(sorted({declared.span for declared in ENTERED_BY_THE_MACHINE_S_POINTER.values()}))


def declared_by_a_pointer(row):
    """`row`'s declared entry by a pointer the machine holds, or None — A STALE DECLARATION REFUSED IN ITS OWN
    WORDS: the slot of the row's machine no longer holds the span's address (the snapshot moved, a case staged
    another routine), so whatever our run then spends in the AES's ROM is not what this declares."""
    declared = ENTERED_BY_THE_MACHINE_S_POINTER.get((row.symbol, row.case))
    if declared:
        held = _long_at(make_image(row.pokes), declared.slot) & aes.OS_BUS_ADDR_MASK
        assert held == declared.span[0], (
            f"{row.symbol} / {row.case}: THE DECLARATION IS STALE — it says the machine's pointer at {declared.slot:#x} "
            f"leads into the ROM at {declared.span[0]:#x} ({declared.why}), and the row's machine holds {held:#x} there")
    return declared


def declared_in_the_aes(row):
    """The cycles `row`'s own run may spend at the PCs of the AES's ROM: its declared entry by a pointer the machine
    holds, and its declared calls through the table (`through_the_table_of`) — nothing else."""
    by_a_pointer = declared_by_a_pointer(row)
    return (by_a_pointer.cycles if by_a_pointer else 0) + through_the_table_of(row.registered)


# BAND 6 W3a: THE CYCLE'S DECLARED BACK-EDGE (`aes_desk_w3a.CALLS_THROUGH_THE_TABLE`: inf_show's C calls hndl_msg, THE
# ROM'S until W3a's stage 3, by the ROM's own Line-F word). A row whose run makes that call runs the ROM's hndl_msg —
# our build's run in the AES's ROM — and is held to it EXACTLY, by its declaration (`aes_desk_w3a.ROWS_THROUGH_THE_TABLE`:
# pinned by the battery that registers the row): our run's cycles in the callee's body are the declaration's AND THE
# ROM'S OWN RUN's there (the same instructions over the same machine), and what it spends in the AES's ROM beyond its
# foreign windows is that body and the declared Line-F handler's cycles, nothing else.
def through_the_table_of(registered):
    """The cycles the row `registered` declares spent in the AES's ROM through the table: body and handler, or 0."""
    declared = aes_desk_w3a.ROWS_THROUGH_THE_TABLE.get(registered)
    return declared.body + declared.handler if declared else 0


def vet_the_back_edge(registered):
    """THE BACK-EDGE HELD (above) on the runs just measured (`THROUGH_THE_TABLE_RUN`), refused by the row's name: the
    cycles it declares spent through the table (`through_the_table_of`)."""
    declared = aes_desk_w3a.ROWS_THROUGH_THE_TABLE.get(registered)
    ours = sum(run.ours for run in THROUGH_THE_TABLE_RUN)
    if not declared:
        return 0                        # (a foreign window's cycles there — the desk's turn on the ROM's text — are its own)
    originals = [run.the_original_s for run in THROUGH_THE_TABLE_RUN if run.the_original_s is not None]
    assert ours == declared.body and originals == [declared.body], (
        f"{registered}: OUR run spent {ours} cycles in the body a declared call through the table enters (the ROM's own "
        f"run {originals}) where the row declares {declared.body}")
    return declared.body + declared.handler


def vet_our_run_kept_out_of_the_aes(row, bench, measured=None):
    """THE GENERAL GUARD (above), asked once `row`'s runs are made: refused by name where our run spent a cycle in
    the AES's own ROM that the row does not declare — or where no run of ours was profiled at all. `bench`: the one
    the measurement was asked of — THIS module's (`RomBench`: the table's, the gate's), whose `_call` is where our
    run is profiled; a case that hands `measure` the KIT's own bench (a row measured past the relocation, to show
    what the relocation is for) made its run where nothing reads the profile, and is not this guard's."""
    if row.slice:
        return      # cut out of a WHOLE run, which the ARRIVALS rule held to no AES-span cycle of ours (`_held_through_the_os`)
    if not OUR_RUN and not isinstance(bench, RomBench):
        return
    assert OUR_RUN, f"{row.symbol} / {row.case}: measured on a path that made no profiled run of ours — the guard read nothing"
    # ...and A ROW THAT SWITCHES declares its FOREIGN WINDOWS: another process's run, the ROM's own code on both
    # shores, which `_held_through_the_os` held equal to the ROM's own windows to the cycle (`measured`'s `Foreign`).
    spent, declared = sum(run.in_the_aes for run in OUR_RUN), declared_in_the_aes(row) + the_rom_s_windows(measured).in_the_aes
    declared += getattr(measured, "outside_the_windows", 0)     # ...and, for a row from idle to idle, the ROM's first dispatch
    by_a_pointer, in_declared_spans = declared_by_a_pointer(row), sum(run.in_declared_spans for run in OUR_RUN)
    # ...and the pointer's cycles are spent IN ITS SPAN: sixteen cycles elsewhere in the AES's text are no `rts`.
    assert in_declared_spans == (by_a_pointer.cycles if by_a_pointer else 0), (
        f"{row.symbol} / {row.case}: OUR run spent {in_declared_spans} cycles in the ROM text a declared pointer of the "
        f"machine leads into ({[(f'{lo:#x}', f'{hi:#x}') for lo, hi in DECLARED_SPANS]}) where the row declares "
        f"{by_a_pointer.cycles if by_a_pointer else 0}")
    assert spent == declared, (
        f"{row.symbol} / {row.case}: OUR run spent {spent} cycles at the PCs of the AES's own ROM where the row "
        f"declares {declared} (a declared entry by a pointer the machine holds, a foreign window) — our build "
        f"executed the ROM's AES code: a code address in data nobody relocated (a queue entry, a saved vector), or "
        f"a jump past the door. The row would be priced on the ROM's own instructions")


def _measured_on_its_path(row, bench):
    # WHAT A ROW IS TAKEN THROUGH IS NEVER IGNORED: its deliveries and its `Switches` are laid and held by ONE path
    # (`_held_through_the_os`); a row that carries either and would be measured on another is refused by name — it
    # would be priced over a run that took none of them (a row said to idle three times, priced over none).
    assert not row.delivered or is_a_woken_row(row) or (goes_through_the_os(row) and not calls_into_c(row)), (
        f"{row.symbol} / {row.case}: the row is taken through interrupts ({'a run that switches' if aes_event.switching(row.delivered) else 'door calls'}) "
        f"and is a row of a kind whose measurement lays none (C that arrives at no door entry and reaches no trap, a "
        f"transcription, a `.S` that calls C)")
    if is_a_woken_row(row):
        return idle_to_idle_on(shipped_bench(), row.registered, aes_ctlmgr.ROWS[row.registered])
    if is_a_stretch(row):
        return stretch_on(shipped_bench(), row.registered, aes_ourboot.STRETCHES[row.registered])
    if is_a_boot_slice(row):
        return boot_slice_on(row.registered)
    if is_a_boot_c_slice(row):
        return boot_c_slice_on(row.registered)
    if is_a_boot_hwinit_slice(row):
        return boot_hwinit_slice_on(row.registered)
    if is_a_boot_launch_slice(row):
        return boot_launch_slice_on(row.registered)
    if is_a_boot_display_slice(row):
        return boot_display_slice_on(row.registered)
    if is_a_boot_late_slice(row):
        return boot_late_slice_on(row.registered)
    if is_a_boot_chain(row):
        return boot_chain_on(row.registered)
    if is_a_boot_floppy_call(row):
        return boot_floppy_call_on(row.registered)
    if is_a_bx_call(row):
        return bx_call_on(row.registered, bench)
    if is_measured_at_its_arrival(row):     # ...on the blob that prices it as shipped, as the kit's path chooses one
        return at_its_arrival_on(shipped_bench() if ships_through_a_call(row) else bench, row.registered,
                                 aes_ctlmgr.HANDLED[row.registered])
    if calls_into_c(row):
        return _measure_into_c(row, bench)
    if row.transcription:
        return _measure_transcription(row, bench)
    if goes_through_the_os(row):
        return _measure_through_the_os(row, bench)
    if ships_through_a_call(row):
        return _measure_as_shipped(row)
    return _measure_call(bench, row)


def pin_of(row):
    """The `(ratio, why)` this row is pinned at, or None."""
    return PERF_ACCEPTED.get((row.symbol, row.case))


# A PINNED ROW THAT CALLS A REBOUND ENTRY IS PINNED ON BOTH COUNTS: its `PERF_ACCEPTED` entry holds the first (what
# ships: `pinned_ratio`), and this table the second — the caller's own with its own thunks
# (`caller_own_ratio_with_glue`). A pinned door row with NO entry here has drifted by definition: an acceptance
# written on one count would leave the caller's own free to move under it.
CALLER_PINS = {}


def caller_pin_drifted(row, measured):
    """Is the second count of the pinned `row` no longer what it was pinned at (or pinned nowhere)?"""
    pinned = CALLER_PINS.get((row.symbol, row.case))
    return pinned is None or abs(caller_own_ratio_with_glue(measured) - pinned) > RATIO_TOLERANCE


# The two rows the DISPATCHED-CALL cost is read off: a whole `Bios(Drvmap)` through the dispatcher,
# and Drvmap entered directly. The difference between what the ORIGINAL spends on the two is the
# dispatcher's own cycles — the number the leaf rule's fraction is taken of, measured on this
# machine by this table rather than written down beside it.
DISPATCH_WHOLE_CALL = ("bios_trap13", "BIOS Drvmap, no arguments")
DISPATCH_LEAF = ("bios_drvmap", "bios_drvmap")


def row_named(key):
    """The row one `(symbol, case)` names — the key `PERF_ACCEPTED` and the rule are written in."""
    return {(row.symbol, row.case): row for row in ROWS}[key]


def dispatch_cycles(measurement_of):
    """What the machine spends REACHING a trap leaf, in cycles — 464 as measured today.

    Both halves are rows of this table, so this measures what the gate measures: the whole call less
    the leaf it dispatched to. A leaf's own cost is already net of the entry observation and the
    whole call's is also net of its staged caller, so the subtraction leaves the dispatcher alone.

    `measurement_of(key)` is how a caller hands over the two `Measurement`s — the table already has
    every row measured and the gate measures the pair on its own — so the SUBTRACTION is stated
    once whoever asks.
    """
    return (measurement_of(DISPATCH_WHOLE_CALL).original_net
            - measurement_of(DISPATCH_LEAF).original_net)


def rule_admits(row, measured, dispatch):
    """THE LEAF RULE: is this row's excess small enough, both ways, to need no written entry?

    `dispatch` is what a trap call costs before the leaf runs (`dispatch_cycles`). A row the
    listing does not name is never admitted — see `IMAGE_POINTER_LEAVES`.
    """
    if (row.symbol, row.case) not in IMAGE_POINTER_LEAVES:
        return False
    excess = measured.recreate_net - measured.original_net
    return excess <= LEAF_SLACK_CYCLES and \
        excess <= LEAF_SLACK_FRACTION * (dispatch + measured.original_net)


def verdict(row, measured, dispatch, measurement_of):
    """What the gate makes of one measurement — THE SINGLE RULE, read by the table and the gate.

    "ok" — under the bar and not pinned. "pinned" — under the bar, measuring what it was pinned at.
    "accepted" — over the bar, and a written entry says so. "transcribed" — over the bar, the C of a
    routine the target build ships as its `.S`, every row of which is under it or carried by (T←) (mechanism
    (T); `measurement_of` hands over those rows' measurements — a written entry for a `.S` row never counts).
    "own" — a `.S` row over the bar whose OWN instructions are at or under it, the rest being the C it reaches
    through its own thunks, which the acceptances it cites carry (mechanism (T←)); a row of such a `.S` whose own
    instructions are over the bar is OVER whatever its whole ratio. "rule" — over the bar, and
    the LEAF RULE admits it on the measured excess. "through" — the C of a routine that reaches a transcribed
    core, measured as shipped (mechanism (T→)) and at or under the bar. "glue" — such a row over the bar as
    shipped and at or under it NET OF THE GLUE's own cycles (mechanism (T→G)); over it even net, the row is
    OVER unless an entry accepts its OWN body's cost, which it can only do at the shipped number. "net" — the C
    of a routine that reaches the VDI by `trap #2`, at or under the bar on its OWN cycles against the AES's
    (mechanism (V)), whatever its whole run, and still at or under it with its glue counted back; under the bar only
    net of that glue, the row is `glue` as (T→G) labels it, pinned or not; over the bar on its own cycles, OVER unless
    an entry accepts it or its routine's `.S` carries it (T). "jump" — a BX call (R-BX1b-3) over the bar as measured and at
    or under it NET OF OUR CYCLES IN THE JUMPS LAID AT THE ROM ENTRIES (`ratio_net_of_the_jump`); over it even net, OVER;
    a floppy driver call the same, net of its critical call's tail jump (R-BX1c-3); over the bar even net, `accepted`
    where it is pinned (the pin drifted is DRIFTED above), OVER where not.
    A row whose run arrives at a REBOUND entry is held on
    TWO counts — that own ratio, and its CALLER's own net of the rebound entries' calls (`caller_own_ratio`): over
    the bar on either, it is over the bar; under it on both only net of thunks — all of them on the first count, the
    caller's own on the second (`caller_glue_cycles`) — it is `glue`. "DRIFTED" — pinned, and no longer that number,
    which is `pinned_ratio`'s: what ships — or, for a pinned row that calls a rebound entry, its second count no
    longer the one `CALLER_PINS` holds. "OVER" — over the bar with nothing carrying it; AND A ROW WITH A TURN OF OUR
    SCREEN MANAGER INSIDE IT that is over the bar BY ITSELF (`turns_within_bar`), whatever its own two counts: no pin,
    acceptance or mechanism carries a turn; AND AN UPPER FLOPPY DRIVER CALL over the bar on the upper driver's OWN cycles
    (`upper_own_within_bar`, R-UD-6's second column), however far under it the whole call is: no pin, acceptance or
    mechanism carries that either.
    """
    pin = pin_of(row)
    if not turns_within_bar(measured):  # ...a turn of our screen manager inside the row, over the bar BY ITSELF
        return "OVER"
    if not upper_own_within_bar(measured):  # ...an upper floppy driver call, over the bar on its upper cycles (R-UD-6)
        return "OVER"
    if pin and abs(pinned_ratio(row, measured) - pin[0]) > RATIO_TOLERANCE:
        return "DRIFTED"
    if pin and goes_through_the_os(row) and has_a_second_count(measured) and caller_pin_drifted(row, measured):
        return "DRIFTED"
    if goes_through_the_os(row):
        if counts_within_bar(measured):
            if not counts_within_bar_with_glue(measured):
                return "glue"
            return "pinned" if pin else "net"
        if pin:
            return "accepted"
        if is_transcribed_c_row(row):
            return "transcribed" if ships_within_bar(row, measurement_of) else "OVER"
        return "OVER"
    if (is_a_bx_call(row) or is_a_boot_floppy_call(row)) and measured.ratio > TIER3_FUNCTION_BAR:
        if ratio_net_of_the_jump(measured) <= TIER3_FUNCTION_BAR:
            return "jump"
        return "accepted" if pin else "OVER"        # ...over even net: carried by its pin alone, as any row past the bar
    if not own_within_bar(row, measured):
        return "OVER"
    if measured.ratio <= TIER3_FUNCTION_BAR:
        return "pinned" if pin else "through" if ships_through_a_call(row) else "ok"
    if pin:
        return "accepted"
    if calls_into_c(row):
        return "own" if carried_by_its_own_instructions(row, measured) else "OVER"
    if ships_through_a_call(row):
        return "glue" if ratio_net_of_glue(measured) <= TIER3_FUNCTION_BAR else "OVER"
    if is_transcribed_c_row(row):
        return "transcribed" if ships_within_bar(row, measurement_of) else "OVER"
    return "rule" if rule_admits(row, measured, dispatch) else "OVER"


FAILED = ("OVER", "DRIFTED")

# How wide the ROM-address column renders: `$fc1510` and two spaces. Every entry in this ROM is six
# hex digits, so it is a constant rather than a measurement over the rows.
ADDRESS_WIDTH = 9
COST_HEADER = "insns/cycles"           # what each cost column's cell is


def _costs(measured):
    """A row's two costs, the original's then the recreate's, as `(insns, cycles)` each."""
    return ((measured.original_insns, measured.original_cycles), (measured.recreate_insns, measured.recreate_cycles))


def _cost(insns, cycles):
    return f"{insns}/{cycles}"


def _through_the_os_line(measured, indent):
    """The (V) split under a row through the OS: the whole run's ratio, and what each side spent of its own."""
    ours, original = measured.own_cycles
    glue = glue_cycles_of(measured)
    shared, original_shared = shared_cycles(measured)
    twins = getattr(measured, "rebound_calls", 0)
    return (f"{'':<{indent}}  whole run: {measured.ratio:.2f} — own {ours} cycles against the ROM's {original} in the "
            f"AES's text and Line-F handler; the OS both run {shared} against {original_shared}"
            + (f", {twins} call(s) of a rebound entry in the own cycles — the caller's own, net of them: "
               f"{caller_own_cycles(measured)[0]} against {caller_own_cycles(measured)[1]}, "
               f"{caller_own_ratio(measured):.2f}" if twins else "")
            + (f", and {glue} in thunks: {own_ratio_with_glue(measured):.2f} with them" if glue else ""))


# A ROW THAT SWITCHES INTO ANOTHER PROCESS says so under itself: how much of "the OS both run" is that process's run
# — THE ROM'S PROCESS's (the desk, an accessory; the screen manager on a row left on the ROM's).
FOREIGN_LINE = ("{indent}  {windows} foreign window(s): another process ran {whole} cycles of the ROM's own code on "
                "both shores ({in_the_aes} in the AES's text) — in neither own column, held equal to the cycle")


def _foreign_line(measured, indent):
    return FOREIGN_LINE.format(indent=" " * indent, **the_rom_s_windows(measured)._asdict())


# ...and A ROW FROM A MACHINE'S IDLE says what THE FIRST DISPATCH cost each shore (band 6's binding): the ROM's
# dispatcher's loop on both, its Line-F callees (the switch's parts) the ROM's on its shore and OURS on ours — in
# neither own column, the OS both run outside it held equal — AND PRICED BY ITSELF, held to the bar as a turn's line is
# (the fix pass of slice B0, reviewer A's F2: our build's cycles there are counted on no other line).
FIRST_DISPATCH_LINE = ("{indent}  the first dispatch (the ROM's dispatcher's loop, its Line-F callees our table's on ours): "
                       "ours {ours} / ROM {the_rom_s} = {ratio:.2f}, held <= {bar:.2f} by itself — in neither own column")


def first_dispatch_ratio(first_dispatch):
    """`first_dispatch` (ours, the ROM's) as a ratio, ours against the ROM's."""
    ours, the_rom_s = first_dispatch
    return ours / the_rom_s


def vet_the_first_dispatch_within_the_bar(who, first_dispatch):
    """THE FIRST DISPATCH (above) AT OR UNDER THE BAR BY ITSELF — refused by name over it, never accepted."""
    ours, the_rom_s = first_dispatch
    assert the_rom_s > 0 and first_dispatch_ratio(first_dispatch) <= TIER3_FUNCTION_BAR, (
        f"{who}: THE FIRST DISPATCH (the ROM's dispatcher's loop, its Line-F callees ours) cost our run {ours} cycles "
        f"against the ROM's {the_rom_s}: over the {TIER3_FUNCTION_BAR:.2f} bar by itself")


def _first_dispatch_lines(measured, indent):
    first_dispatch = getattr(measured, "first_dispatch", (0, 0))
    if not any(first_dispatch):
        return []
    ours, the_rom_s = first_dispatch
    return [FIRST_DISPATCH_LINE.format(indent=" " * indent, ours=ours, the_rom_s=the_rom_s,
                                       ratio=first_dispatch_ratio(first_dispatch), bar=TIER3_FUNCTION_BAR)]


# ...and A TURN OF OUR SCREEN MANAGER inside the row, each on a line of its own, in the form STATUS.md quotes and
# `test/test_status.py` pins: our build's own cycles in the turn against the ROM's AES subtree's in the same window of
# its run — held to the bar BY ITSELF, off both of the caller's columns.
# WHAT A TURN'S RATIO IS MADE OF (FLIP 4's review): both sides are THE TURN'S WHOLE AES SUBTREE — ctlmgr, its handlers,
# the event layer and the dispatch that hands the machine back — ours our build's own cycles in the window, the
# ROM's its cycles in the AES's own spans (`AES_OWN_SPANS`, the table's standing convention for every row through the
# OS: the AES's text AND the Line-F handler's RAM copy, which is how Alcyon's AES calls itself). A deep, call-heavy
# subtree is where that call machinery weighs most, so the handler's share is PRINTED beside the turn, and the ratio
# net of it — a figure, part of no rule: the bar is the table's convention's.
TURN_LINE = ("{indent}  {whose}: ours {ours} / ROM {the_rom_s} = {ratio:.2f} — the turn's whole AES subtree on "
             "each shore (the table's convention: the ROM's in the AES's text and its Line-F handler), the dispatch that "
             "hands the machine back in both; the OS both run inside it {shared}; in neither of the caller's "
             "columns{with_glue}{line_f}{parked}{over}")


def _parked_of(turn):
    """THE LABEL OF A DESK TURN THAT RUNS THE ROM'S deskmain LOOP ONCE deskmain IS FLIPPED (the user's U1 (a)) — said
    with its pinned cycles; nothing before the flip, when the loop is the ROM's text on both shores like the rest. Where
    our shore's desk is parked in OUR deskmain (a door machine: the user's window of 2026-10-28) the turn compares OUR
    deskmain's turn with the ROM's loop, and says so."""
    if not (DESKMAIN_IS_FLIPPED and turn.in_deskmain):
        return ""
    if not turn.ours_in_deskmain:
        return f"; LABELLED: {PARKED_IN_DESKMAIN_OURS_AGAINST_THE_ROM_S}, the ROM's loop {turn.in_deskmain} of the turn, ours 0"
    return f"; LABELLED: {PARKED_IN_THE_ROM_S_DESKMAIN}, its loop {turn.in_deskmain} of the turn on both shores"


def _line_f_of(turn):
    """The ROM's Line-F handler's part of a turn, as the line says it — nothing where it was not tallied (a slice's)."""
    if not turn.line_f:
        return ""
    return (f"; the ROM's Line-F handler alone is {turn.line_f} of its {turn.the_rom_s} ({turn.line_f / turn.the_rom_s:.0%}): "
            f"net of it {(turn.ours + turn.glue) / (turn.the_rom_s - turn.line_f):.2f}")


def _turn_lines(measured, indent):
    return [TURN_LINE.format(indent=" " * indent, whose=TURN_OF[turn.whose], ours=turn.ours, the_rom_s=turn.the_rom_s,
                             ratio=turn_ratio(turn), shared=turn.shared,
                             with_glue=f", and {turn.glue} in thunks: {turn_ratio_with_glue(turn):.2f} with them" if turn.glue else "",
                             line_f=_line_f_of(turn), parked=_parked_of(turn),
                             over="  OVER THE BAR BY ITSELF" if turn_ratio_with_glue(turn) > TIER3_FUNCTION_BAR else "")
            for turn in turns_of(measured)]


# THE SECOND COUNT'S OWN LINE, in the form STATUS.md quotes and `test/test_status.py` pins: the row's own ratio, the
# caller's own, the two cycle counts behind it — and the caller's own thunks, with the ratio they make.
CALLER_LINE = ("{indent}  TWO COUNTS: {own:.2f} / {caller:.2f} ({ours} against {the_rom_s}) — own / the caller's own, "
               "net of {calls} call(s) of a rebound entry; {caller_glue} of the row's {glue} thunk cycles are the "
               "caller's own: {with_glue:.2f} with them")


def _two_counts_line(measured, indent):
    ours, the_rom_s = caller_own_cycles(measured)
    return CALLER_LINE.format(indent=" " * indent, own=own_ratio(measured), caller=caller_own_ratio(measured), ours=ours,
                              the_rom_s=the_rom_s, calls=measured.rebound_calls, caller_glue=caller_glue_cycles(measured),
                              glue=glue_cycles_of(measured), with_glue=caller_own_ratio_with_glue(measured))


WHERE_THE_HANDLER_RETURNS = "left out of the compare of the two machines where the handler returns"


def _where_the_handler_returns_lines(handled, indent):
    """What a handler's row measured at its arrival says under itself: the classes it names, and its own windows."""
    its_own = handled.row.also_dropped if handled.row else ()
    return ([f"{'':<{indent}}  {WHERE_THE_HANDLER_RETURNS}: {named}" for named in handled.differs]
            + [f"{'':<{indent}}  {WHERE_THE_HANDLER_RETURNS}: [${lo:x}, ${hi:x}) — {why}" for lo, hi, why in its_own])


def _own_split_line(measured, indent):
    """The (T←) split under a `.S` row over the bar: the own ratio, and where the rest of each side went."""
    (ours, original), (thunks, c_body) = measured.own_cycles, measured.into_c_cycles
    return (f"{'':<{indent}}  own instructions: {own_ratio(measured):.2f} ({ours} cycles against the ROM's {original}); "
            f"the rest {thunks} in thunks + {c_body} in the console's C against the ROM's other {measured.original_net - original}")


# ---- THE MEASURING PASS, OVER SEVERAL PROCESSES --------------------------------------------------------------------------
# A row's measurement is its own: two runs of the oracle over the row's machine, entered from the kit's reset — no
# row's number depends on which row was measured before it (the kit seeds every register a run begins with; the one
# thing rows share, a session's pair of runs, is shared inside a session). So the pass is cut into SHARES — each
# session's sliced rows one share, every other row a share of its own — and the shares measured by FORKS of this
# process taken after the registry is imported and the bench built (each inherits the rows, both blobs and the
# snapshot for nothing), each measurement sent back as it is made. THE TABLE IS JUDGED AND WRITTEN HERE, from the
# measurements in ROWS' own order, by the very code that judged a serial pass: the lines cannot differ unless a
# measurement does (`test_tier3.py` holds a share measured in a fork to the one measured in process; the whole table
# written by `--jobs 1` is the table written by any other count, line for line).
SERIAL = 1


def _shares(rows):
    """`rows`' indices, cut into what is measured together: a session's sliced rows (ONE pair of runs prices them
    all, `Sessions`) one share, every other row its own — the sessions first (they are the long ones: a pool that
    starts on them ends evenly)."""
    by_session, alone = {}, []
    for index, row in enumerate(rows):
        if row.slice:
            by_session.setdefault(id(session_of(row)), []).append(index)
        else:
            alone.append([index])
    return [*by_session.values(), *alone]


_POOL_S_BENCH = []                      # the bench the pool's forks measure over: set before they are made, inherited


def _measured_in_a_fork(share):
    """IN A FORK (or, for a serial pass, in this process — the same code): the measurements of one share of ROWS,
    `(index, Measurement)` each — or, for a row whose measurement raises (its second differential's refusal),
    `(index, the exception)` and the share's later rows left out, as a serial pass would never have reached them."""
    bench, sessions = _POOL_S_BENCH
    made = []
    for index in share:
        try:
            made.append((index, measure(ROWS[index], bench, sessions)))
        except Exception as refused:    # carried to the judge, which raises the FIRST of them in ROWS' order
            made.append((index, refused.with_traceback(None)))
            break
    return made


# How long the forks' pass may go with NO share coming back before it is ended by name (`fork_pool.Stuck`). The longest
# share is a sliced session's pair of runs: 3.2 s on a quiet machine, the longest single row 0.85 s (measured
# 2026-10-07, ten forks; the whole pass 10 s). A hundred times that: three agents' suites beside the bench have been
# measured at a load of 190 on ten cores.
LONGEST_SHARE_SECONDS = 3.2
MEASURING_STUCK_AFTER_SECONDS = 100 * LONGEST_SHARE_SECONDS


def measured_rows(bench, jobs=SERIAL, shares=None):
    """`[(row, its Measurement)]` over ROWS, in ROWS' order: by this process alone (`jobs` 1), or by `jobs` forks of
    it (above). A row whose measurement raises ends the pass with that exception either way — the first such row
    in ROWS' order — and so does a fork that DIES, or a pass that stops coming back (`fork_pool`: by name, where a
    `multiprocessing.Pool` waited for the lost share for ever). `shares`: the shares to measure, for a case that
    measures some of ROWS (every share, by default: the table's). EVERY ROW ASKED FOR COMES BACK, or the first row
    that raised: held here."""
    shares = _shares(ROWS) if shares is None else shares
    _POOL_S_BENCH[:] = [bench, Sessions(bench)]
    try:
        if jobs <= SERIAL:
            by_share = [_measured_in_a_fork(share) for share in sorted(shares)]
        else:
            by_share = fork_pool.over_forks(_measured_in_a_fork, shares, jobs, MEASURING_STUCK_AFTER_SECONDS,
                                            "tier3's measuring pass").values()
    finally:
        _POOL_S_BENCH.clear()
    made = dict(pair for share in by_share for pair in share)
    for index in sorted(made):
        if isinstance(made[index], Exception):
            raise made[index]
    asked = sorted(index for share in shares for index in share)
    assert sorted(made) == asked, (
        f"tier3's measuring pass was asked for {len(asked)} rows and {len(made)} came back: missing "
        f"{[ROWS[index].symbol for index in sorted(set(asked) - set(made))][:8]}")
    return [(ROWS[index], made[index]) for index in sorted(made)]


# THE LEGEND'S LABEL FOR THE MACHINE A ROW FROM AN IDLE RUNS OVER ON OUR SIDE (ruling W4-R2; band 5 wave 4, slice F's fix
# pass): the door's longwords are the harness's lay over the ROM's own stores, not a property of a ROM-made machine —
# said in these words in the table's legend, as an our-boot row says `LABELLED STAGING` in its own name.
THE_IDLE_ROWS_MACHINE_IS_A_LABELLED_STAGING = "A DOOR TAKEOVER, A LABELLED STAGING"
DOOR_LONGWORDS_LAID = sum(len(aes_event.THE_MACHINE_S_VECTORS.get(part.what, ())) for part in aes_event.THE_DOOR)


def table(bench, jobs=SERIAL):
    """Every row measured, as the lines `make bench` writes and STATUS.md quotes.

    MEASURED FIRST AND JUDGED AFTER, because one of the verdicts is about the others: the LEAF RULE
    is a fraction of what a trap dispatch costs, and that is two of these rows (`dispatch_cycles`).
    `jobs`: the processes the measuring pass is spread over (`measured_rows`) — the judging is this one's.
    """
    # One pass, keyed by the row, so `dispatch_cycles` below re-uses the pair rather than running
    # the oracle over them a third and fourth time.
    measured = measured_rows(bench, jobs)
    by_name = {(row.symbol, row.case): m for row, m in measured}
    dispatch = dispatch_cycles(by_name.__getitem__)

    def measurement_of(row):
        return by_name[(row.symbol, row.case)]
    overhead_insns, overhead_cycles = bench.overhead
    lines = [
        "Tier 3 — the recreate against the original, same case, same instrument (Musashi).",
        f"Costs are the oracle's own and include the {overhead_insns} instruction / "
        f"{overhead_cycles} cycles it charges before either entry executes anything; the RATIO is "
        f"net of that on both sides.",
        f"Bar: ratio <= {TIER3_FUNCTION_BAR:.2f} per function; a pinned row must stay within "
        f"{RATIO_TOLERANCE:.2f} of what it was pinned at.",
        "A TRANSCRIPTION's row is a whole call — an exception handler can only be entered through "
        "a caller — so its ratio is also net of the staged caller both sides run (trap.py's "
        "`caller_cost`: 7 / 106 with no arguments, +1 / +12 per argument word).",
        f"`rule`: over the bar, and admitted by the LEAF RULE — an (A)-only trap leaf whose excess "
        f"is <= {LEAF_SLACK_CYCLES} cycles and <= {LEAF_SLACK_FRACTION:.1%} of the "
        f"{dispatch} cycles this table measures a trap dispatch at, plus the leaf's own.",
        f"`transcribed`: over the bar, the C of a routine the target build ships as its `.S` "
        f"(include/transcribed.h), every `.S` row of which is <= {TIER3_FUNCTION_BAR:.2f} or `own`.",
        f"`own`: a `.S` row over the bar whose OWN instructions are <= {TIER3_FUNCTION_BAR:.2f} against the ROM's (T←): "
        f"the rest is the C it reaches through its own thunks, whose cost the Bconout(CON:) acceptances carry; "
        f"the split prints below the row.",
        f"`through`: <= {TIER3_FUNCTION_BAR:.2f} as SHIPPED — C that reaches a transcribed core, measured with "
        f"each such call entering the `.S` through generated glue (build/bench_shipped/).",
        f"`glue`: over the bar as shipped, and <= {TIER3_FUNCTION_BAR:.2f} NET of the cycles spent inside the "
        f"generated thunks themselves (T→G); every row over the bar as shipped prints that net ratio below it.",
        f"`jump`: a BX call (R-BX1b-3) over the bar as measured, and <= {TIER3_FUNCTION_BAR:.2f} NET of our cycles in "
        f"the jump laid at its ROM entry (R-P4-2's form, until BIND removes the jumps); the jump, ours with and without "
        f"it and the whole call print below every BX row.",
        f"`net`: C that reaches the VDI by `trap #2`, its ratio its OWN cycles against the ROM's in the AES's text and "
        f"Line-F handler (V) — the OS both run from the same bytes in neither — <= {TIER3_FUNCTION_BAR:.2f}, and so "
        f"with its thunks' cycles counted back; the whole run's ratio prints below it. A (V) row <= "
        f"{TIER3_FUNCTION_BAR:.2f} only net of its thunks is `glue`, as (T→G), its ratio with them printed below. C that "
        f"reaches the event layer through the event door is (V) too, held to three rules more. ARRIVALS: every door "
        f"entry is REBOUND, both runs make the same door calls (the C twin on our side, the ROM's routine on the "
        f"ROM's), each handed the same frame, and a call is taken off neither side — it is in both own columns. TWO "
        f"COUNTS: the row is held <= "
        f"{TIER3_FUNCTION_BAR:.2f} a SECOND time on its CALLER's own cycles, net of those calls on both sides — "
        f"printed below the row on a line of its own (`TWO COUNTS: own / the caller's own (ours against the ROM's)`), "
        f"with the thunks that ran OUTSIDE those calls (the caller's own, measured call by call) counted back: a row "
        f"<= {TIER3_FUNCTION_BAR:.2f} on the second count only net of them is `glue` too. FOREIGN WINDOWS: where a "
        f"run switches processes, a turn of the ROM's process (the desk, an accessory) is the ROM's own code on both "
        f"sides — held equal to the cycle, in neither own column, and printed below the row. THE SCREEN MANAGER'S "
        f"TURN: on a row whose screen manager is ours, its turn is OUR ctlmgr's — printed below the row on a line of "
        f"its own (`screen manager's turn: ours N / ROM M = r`), held <= {TIER3_FUNCTION_BAR:.2f} BY ITSELF with its "
        f"thunks, in neither of the caller's columns; a row with a turn over the bar is OVER. AN ACCESSORY'S TURN: a "
        f"row of a machine with accessories is measured BEHIND OUR TRAP DOOR (vector $88 the build's own handler, "
        f"every accessory entered through the build's gotopgm), where an accessory's turn is ours too — its own text "
        f"the same bytes on both sides, every AES call it makes our door, marshal, opcode switch and routines against "
        f"the ROM's — printed and held the same way (`an accessory's turn: ours N / ROM M = r`). WHO RUNS THE TRAP: "
        f"vector $88 holds the build's own `trap #2` handler as every Tier 3 run of ours is entered (the full flip) — "
        f"the selector switch a VDI call runs is that handler's first {SELECTOR_SWITCH_BYTES} bytes on our side, the "
        f"ROM's own on the ROM's: the same bytes, in neither own column, not one cycle of the ROM's on a kit call of "
        f"ours. {THE_IDLE_ROWS_MACHINE_IS_A_LABELLED_STAGING}: every row from a machine's idle, the desk's own "
        f"machine's too, runs on our side over the ROM's own boot with {DOOR_LONGWORDS_LAID} longwords of the machine "
        f"(and each loaded program's first-entry frame) LAID BY THE HARNESS over what the ROM's own start-up stored, "
        f"each given the build's own entry — so that at its idle no longword holds, by value, the ROM's copy of a "
        f"routine the relocation registry declares ({len(aes_boot.routines_by_value())} routines, not every ROM "
        f"routine). THE LINE-F CALL TABLE behind vector $2c is OURS on every machine of ours (band 6's binding: the "
        f"door's ninth longword, the handler copy's operand): so THE DESK'S TURN — the ROM's desk text over our AES — "
        f"is a turn of ours too, priced as an accessory's (`the desk's turn: ours N / ROM M = r`, ruling W6-R7: M the "
        f"ROM's AES-span cycles less what our shore ran there, the desk's own text and Line-F handler among them, both "
        f"held alike), and the desk parks through our dispatcher (its context and frames, GEMDOS's stack and save "
        f"area where its last trap left our build's: differences by nature) — its LIVE FRAMES the ROM's where a row's "
        f"runs end, entered laid with the ROM's dead bytes (a labelled staging) — but for ONE CLASS BY NATURE (band 6 "
        f"slice H2, in force since the evnt_multi binding's flip at F2c): an out word the desk's evnt_multi binding "
        f"COPIED FROM RESIDUE ON BOTH SHORES (its answer word stored by neither run: the key's and the clicks' under "
        f"MU_MESAG) and each run's end still holds, read off each run's write ledger at its binding's copy-out — needed "
        f"on the shipped blob only (on the bench blob the two ends hold the same words). A ROW AT A HANDS' ARRIVAL — a case "
        f"named `arrival N of <a hands' chain>`, the desk's own routines (band 6 slice F1, ruling R6) — runs over THE "
        f"ROM'S ARRIVAL MACHINE TAKEN OVER AT THE ARRIVAL (A LABELLED STAGING): the arrival's own megabyte, whole but "
        f"the harness's window (refused by name unless the arrival holds the snapshot's bytes there), our blob laid and the "
        f"registry's longwords mapped at the entry, the frame on the harness's stack — each routine priced on its own "
        f"cycles against the ROM's. THE FIRST DISPATCH of a row from an "
        f"idle — the ROM's dispatcher's loop, its Line-F callees our table's on our side — is printed below the row "
        f"(`the first dispatch: ours N / ROM M = r`), in neither own column, held <= {TIER3_FUNCTION_BAR:.2f} BY ITSELF.",
        "A row whose image compare leaves a span out prints it below itself, with the case's reason: a difference "
        "by nature (a return address each build parks), which the ROM must write and the case's own differential "
        "still compares.",
        f"A STRETCH OF THE BUILD'S OWN START-UP — a row whose case begins `{aes_ourboot.ON_THE_OUR_BOOT_MACHINE}` (gem_main, the "
        f"`#E` reader, sh_main, sh_cmd) — is no call: both shores run from one machine, the ROM's own code and OUR build "
        f"laid at gem_entry and entered at its own (a LABELLED STAGING: no longword mapped), and the row is the run between "
        f"two checkpoints both arrive at — its two costs the stretch's, its ratio (V)'s: our own cycles against the ROM's in "
        f"the AES's text and Line-F handler, <= {TIER3_FUNCTION_BAR:.2f} and so with its thunks, the OS both run held to ONE "
        f"number, the screen manager's turn inside it on a line of its own. `ARGUMENT CLASS (deskmain served ...)`: the "
        f"pass begins where deskmain is ANSWERED AT ITS ENTRY on both shores (the roads no boot takes: the teardown, the "
        f"second pass, the shell's launch pass and built-ins). Below each: its ratio NET OF THE ROM'S LINE-F HANDLER — "
        f"printed, part of no rule — and the live classes its two machines differ in where it ends. \"OURS BOOTED\" IS "
        f"CLAIMED TO deskmain's ENTRY AND NO FURTHER: no stretch goes past an arrival there.",
        "",
    ]
    # Widths from the rows themselves rather than guessed: a case label one character over a fixed
    # column pushes every figure on that line out of its column, and a table that only lines up for
    # today's labels is one nobody will keep lined up.
    # ...and the two cost columns the same way, each two wider than its longest cell: a fixed width ran a
    # long run's two cells together into one unreadable number.
    name_width = max(len(row.function) for row in ROWS) + 2
    case_width = max(len(row.case) for row in ROWS) + 2
    cost_width = 2 + max([len(COST_HEADER)] + [len(_cost(*side)) for _row, m in measured for side in _costs(m)])
    # The ADDRESS column is what makes the file quotable: STATUS.md's ledger is keyed by ROM address,
    # and `test/test_status.py` pins its Tier 3 cells against these lines by that key.
    lines.append(f"{'function':<{name_width}}{'address':<{ADDRESS_WIDTH}}{'case':<{case_width}}"
                 f"{'original':>{cost_width}}{'recreate':>{cost_width}}{'ratio':>8}")
    lines.append(f"{'':<{name_width}}{'':<{ADDRESS_WIDTH}}{'':<{case_width}}"
                 f"{COST_HEADER:>{cost_width}}{COST_HEADER:>{cost_width}}")
    failed = []
    for row, m in measured:
        state = verdict(row, m, dispatch, measurement_of)
        original, recreate = (_cost(*side) for side in _costs(m))
        lines.append(f"{row.function:<{name_width}}"
                     f"{f'${row.address or row.entry:x}':<{ADDRESS_WIDTH}}"
                     f"{row.case:<{case_width}}"
                     f"{original:>{cost_width}}"
                     f"{recreate:>{cost_width}}"
                     f"{gated_ratio(row, m):>8.2f}  {'' if state == 'ok' else state}")
        if goes_through_the_os(row):
            lines.append(_through_the_os_line(m, name_width + ADDRESS_WIDTH))
            if has_a_second_count(m):
                lines.append(_two_counts_line(m, name_width + ADDRESS_WIDTH))
            lines += _turn_lines(m, name_width + ADDRESS_WIDTH)
            lines += _first_dispatch_lines(m, name_width + ADDRESS_WIDTH)
            if the_rom_s_windows(m).windows:
                lines.append(_foreign_line(m, name_width + ADDRESS_WIDTH))
        if glue_cycles_of(m) and m.ratio > TIER3_FUNCTION_BAR:
            lines.append(f"{'':<{name_width + ADDRESS_WIDTH}}  net of the glue: {ratio_net_of_glue(m):.2f} "
                         f"({glue_cycles_of(m)} of the recreate's cycles are inside thunks)")
        if calls_into_c(row) and m.ratio > TIER3_FUNCTION_BAR:
            lines.append(_own_split_line(m, name_width + ADDRESS_WIDTH))
        # (the X flag a row declares is no span left out: one bit flipped, the byte compared — said in those words)
        lines += [f"{'':<{name_width + ADDRESS_WIDTH}}  "
                  f"{'ONE BIT excused in' if (lo, hi, why) in aes_switching.THE_X_FLAG_ALONE else 'dropped from'} "
                  f"the image compare: [${lo:x}, ${hi:x}) — {why}" for lo, hi, why in row.dropped]
        # ...and a row of ctlmgr's own says what its two machines differ in, by nature, where its runs end: the
        # classes it NAMES (each held to differ; `vet_the_machines_where_the_runs_end`).
        if is_a_woken_row(row):
            lines += [f"{'':<{name_width + ADDRESS_WIDTH}}  left out of the compare of the two machines where the runs end: {named}"
                      for named in aes_ctlmgr.ROWS[row.registered].differs]
        # ...and a handler's row measured at its arrival, the same where its handler returns — and its own named
        # windows, each with its reason (`vet_the_machines_where_the_runs_end`: each held to differ).
        if is_measured_at_its_arrival(row):
            lines += _where_the_handler_returns_lines(aes_ctlmgr.HANDLED[row.registered], name_width + ADDRESS_WIDTH)
        # ...and a stretch of the build's own start-up: its ratio net of the ROM's Line-F handler, its live classes.
        if is_a_stretch(row):
            lines += _stretch_lines(aes_ourboot.STRETCHES[row.registered], m, name_width + ADDRESS_WIDTH)
        # ...and a slice of the boot's head: what each shore's run spent beside its own cycles.
        if is_a_boot_slice(row):
            lines.append(BOOT_SLICE_LINE.format(indent=" " * (name_width + ADDRESS_WIDTH), rest=m.boot_rest))
        if is_a_boot_c_slice(row):
            lines.append(BOOT_C_SLICE_LINE.format(indent=" " * (name_width + ADDRESS_WIDTH), rest=m.boot_rest))
        if is_a_boot_hwinit_slice(row):
            lines.append(BOOT_HWINIT_SLICE_LINE.format(indent=" " * (name_width + ADDRESS_WIDTH), rest=m.boot_rest))
        if is_a_boot_launch_slice(row):
            lines.append(BOOT_LAUNCH_SLICE_LINE.format(indent=" " * (name_width + ADDRESS_WIDTH), rest=m.boot_rest))
        if is_a_boot_display_slice(row):
            lines.append(BOOT_DISPLAY_SLICE_LINE.format(indent=" " * (name_width + ADDRESS_WIDTH), rest=m.boot_rest))
        if is_a_boot_late_slice(row):
            lines.append(BOOT_LATE_SLICE_LINE.format(indent=" " * (name_width + ADDRESS_WIDTH), rest=m.boot_rest))
        if is_a_boot_chain(row):
            lines.append(BOOT_CHAIN_LINE.format(indent=" " * (name_width + ADDRESS_WIDTH), rest=m.boot_rest))
        if is_a_boot_floppy_call(row) and getattr(m, "upper_own", None):
            upper_ours, upper_rom = m.upper_own
            lines.append(BOOT_FLOPPY_UPPER_CALL_LINE.format(indent=" " * (name_width + ADDRESS_WIDTH), rest=m.boot_rest,
                                                            tail=m.bx_jump, upper_ours=upper_ours, upper_rom=upper_rom))
        elif is_a_boot_floppy_call(row):
            lines.append(BOOT_FLOPPY_CALL_LINE.format(indent=" " * (name_width + ADDRESS_WIDTH), rest=m.boot_rest,
                                                      tail=m.bx_jump))
        if is_a_bx_call(row):
            indent = " " * (name_width + ADDRESS_WIDTH)
            whole_ours, whole_rom = m.bx_whole
            lines.append(BX_CALL_LINE.format(indent=indent, rest=m.boot_rest))
            if m.bx_derived:
                lines.append(BX_DERIVED_LINE.format(indent=indent))
            lines.append(BX_JUMP_LINE.format(indent=indent, jump=m.bx_jump, net=m.recreate_net - m.bx_jump,
                                             rom=m.original_net, net_ratio=ratio_net_of_the_jump(m), ours=m.recreate_net,
                                             ratio=m.ratio, whole_ours=whole_ours, whole_rom=whole_rom,
                                             whole_ratio=whole_ours / whole_rom))
        if state in FAILED:
            failed.append((row, state))
    if CHECKPOINTS:
        lines.append("")
        lines.append(f"{len(CHECKPOINTS)} verified case(s) are CHECKPOINTS and have no second "
                     f"column: {', '.join(CHECKPOINTS)}")
    if UNPRICED:
        lines.append("")
        lines.append(f"{len(UNPRICED)} verified case(s) with NO row here: {', '.join(UNPRICED)}")
    if failed:
        lines.append("")
        lines.append(f"{len(failed)} row(s) the gate refuses: "
                     + ", ".join(f"{row.symbol} / {row.case} ({state})" for row, state in failed))
    return lines, bool(failed or UNPRICED)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=None,
                        help="also write the table here — the file `make bench` produces and "
                             "STATUS.md's Tier 3 column is pinned against (test/test_status.py)")
    parser.add_argument("--jobs", type=int, default=os.cpu_count(),
                        help="the processes the measuring pass is spread over (default: every core; 1: this "
                             "process alone, row after row) — the table is the same, line for line")
    options = parser.parse_args(argv)

    lines, refused = table(RomBench(), options.jobs)
    text = "\n".join(lines) + "\n"
    if options.out:
        options.out.parent.mkdir(parents=True, exist_ok=True)
        options.out.write_text(text)
    print(text, end="")
    # NON-ZERO, so a `make bench` that printed a table nobody read still FAILS. The gate is
    # test_tier3.py, but a report is the thing a reader trusts, and one that ends in a refused row
    # — or in a verified case nobody priced — must not exit 0.
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
