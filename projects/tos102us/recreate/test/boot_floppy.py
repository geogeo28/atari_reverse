r"""THE FLOPPY'S LOWER DRIVER ON BOTH SHORES (D4 phase P4, `test_boot_floppy.py`): the ROM's `[$fc173a, $fc1f08)` against
OUR C (`src/boot/floppy/`), each ROM entry it ports reached through a 6-byte `jmp` laid over the ROM's own first
instruction there, so every caller — the XBIOS table, hdv_init's `jsr`, every harness answer keyed by the entry —
reaches ours unchanged. P4a ports the DRIVE PROBE (`$fc173a`) and the primitives it runs on; P4b FLOPRD (`$fc1782`) and
FLOPVER (`$fc1ae2`) with the recalibrate, the seek-verify, the error decode, the single-drive alert and the common entry's
unknown-track recovery (reached on drive A: absent and B: present alone, ruling R-P4b-1).

THE USER'S RULINGS IT STANDS ON: D4 (2026-11-01, R-D4-1..4: the kit's zero-time FDC/DMA model, armed per run; the chip
and PSG port A carried from the ROM's own runs; the model's ordered ledger held exactly); "ROM-window overlay" and "Own
link rule" (2026-10-29); and (2026-11-02, on the P4 design): R-P4-2 "Jump at ROM entries" — a 6-byte `jmp` laid at each
driver entry address in the test image, 12 cycles a call, priced; R-P4-3 "Both" — A NEW TIER-3 ROW KIND, A DRIVER CALL
PRICED AT ITS ARRIVAL (`ARRIVALS`, `priced`), and the chained boot runs our driver (`boot_chain`), B6's battery keeping
its rows with the ROM's driver beside the new ones (`boot_late.our_side(..., floppy=True)`). The orchestrator's calls
under standing policy: the settle an asm idiom inside the C (the SECTOR_SUM precedent), target-only C, the stack bound
held by making the C fit. And R-P4-1 "Yes, staged calls" (P4b): A STAGED CALL — B6's machine at its Floprd arrival, the
call's arguments laid on its stack, the entry named, a writable copy of the capture's blank disk per shore (`STAGED`).

A DRIVER CALL AT ITS ARRIVAL (`arrivals`, `the_rom_s` / `ours`): B6's ROM run from its machine at `$fc0452` through the
FDC model on one drive arm (`boot_late.DRIVE_ARMS`), stopped where hdv_init's `jsr` arrives at the probe — the machine
there, the carry (port A, the chip) — and from that one machine, BOTH SHORES run to the call's return: the ROM's own
probe, and ours entered at the same address (our jump laid there, our body over the VDI's GDP text). The ROM's run then
goes on from where its call returned, to the next arrival.

WHAT IS HELD (`differences`): the stop; EVERY register (D0 the result, D1 / D2 port A's bytes over the caller's upper
ones, A0 the stamp table, A1 the record, SR's flags, the caller's D3-D7 / A3-A6 restored); the megabyte and the addresses
stored OUTSIDE the call's own dead frames — `[FRAMES_APART_FROM, its entry SP)`, the floor the chain holds the BIOS
stack byte for byte below (`boot_chain.FRAMES_APART_FROM`): a store of ours below it is a difference, which is how the
29-byte bound is held — so the 36 bytes the glue saves at `$a28` are held exactly; every ordered ledger (the hardware
writes, the declared reads, the modelled reads, the PSG's accesses, the FDC model's transactions with the polls each
wait made, counted); the chip the model left; the disks each shore's drives hold after (a staged call's own copies).
Instructions and cycles are the price: each shore's OWN — ours every cycle in our jump and body, the ROM's every cycle in
its driver — and the REST beside them (the critical-error handler the single-drive alert calls) held equal.
"""
import functools
import struct
from collections import namedtuple
from pathlib import Path

from harness import addrs, emu

import boot
import boot_late
import boot_launch
import layouts
import staging
import transcription

RECREATE = Path(__file__).resolve().parents[1]
PRODUCT_DIRECTORY = RECREATE / "build" / "bootfloppy"
CONSTANTS = layouts.parse_constants(tuple(RECREATE / "include" / "boot" / f"{name}.h"
                                           for name in ("floppy", "head", "sysvars", "launch")))
SECTOR_BYTES = CONSTANTS["FLOPPY_SECTOR_BYTES"]
JMP_ABSOLUTE_LONG = 0x4ef9
JMP_CYCLES = 12                         # `jmp abs.l` on a 68000: the stub's price, a call (R-P4-2)
ROM_PROBE_FRAME_BYTES = 20              # the ROM's probe stores this far under its entry SP (measured; ours the same)
ROM_TIMEOUT_FRAME_BYTES = 24            # ...and its force-interrupt one call deeper, where a wait times out (ours 20)

# ---- THE ROM'S DRIVER, AND WHAT P4a / P4b PORT OF IT -----------------------------------------------------------------------
LOWER_DRIVER = (CONSTANTS["ROM_FLOPPY_PROBE"], CONSTANTS["ROM_FLOPPY_LOWER_END"])
PROBE, FLOPRD, FLOPVER = CONSTANTS["ROM_FLOPPY_PROBE"], CONSTANTS["ROM_FLOPPY_FLOPRD"], CONSTANTS["ROM_FLOPPY_FLOPVER"]
FLOPWR, FLOPFMT = CONSTANTS["ROM_FLOPPY_FLOPWR"], CONSTANTS["ROM_FLOPPY_FLOPFMT"]
PROBE_SPAN = (PROBE, FLOPRD)
# EACH PORTED ENTRY: the ROM's address, where our jump is laid, and the glue's symbol it jumps to (P4a the probe; P4b
# Floprd and Flopver).
LOWER_PORTED = {PROBE: "floppy_probe_entry", FLOPRD: "floppy_floprd_entry", FLOPVER: "floppy_flopver_entry",
                FLOPWR: "floppy_flopwr_entry", FLOPFMT: "floppy_flopfmt_entry"}
# ...AND THE UPPER DRIVER'S (D4 UD1, UD2, UD3a, UD3b): hdv_init, hdv_boot, Getbpb, Mediach, checkmedia, Rwabs, floprw and
# getiword, each entered at the C function itself (`upper.c`: the ROM's own `link` its first instruction, so no glue). The
# internal routines' jumps (checkmedia, floprw, getiword: ours calls ours by name) are laid as every entry's, over the ROM's
# text no run of ours may enter.
HDV_INIT, HDV_BOOT = CONSTANTS["ROM_HDV_INIT"], CONSTANTS["ROM_HDV_BOOT"]
GETBPB, MEDIACH = CONSTANTS["ROM_HDV_BPB"], CONSTANTS["ROM_HDV_MEDIACH"]
CHECKMEDIA, RWABS, FLOPRW = CONSTANTS["ROM_FLOPPY_CHECKMEDIA"], CONSTANTS["ROM_HDV_RW"], CONSTANTS["ROM_FLOPPY_FLOPRW"]
GETIWORD_ENTRY = CONSTANTS["ROM_FLOPPY_GETIWORD"]
UPPER_PORTED = {HDV_INIT: "floppy_hdv_init", HDV_BOOT: "floppy_hdv_boot", GETBPB: "floppy_getbpb", MEDIACH: "floppy_mediach",
                CHECKMEDIA: "floppy_checkmedia", RWABS: "floppy_rwabs", FLOPRW: "floppy_floprw",
                GETIWORD_ENTRY: "floppy_getiword"}
PORTED = {**LOWER_PORTED, **UPPER_PORTED}
# ...AND EACH ONE'S OWN TEXT in the ROM: the probe to Floprd; Floprd with its error decode to Flopwr; Flopver with its verify
# core to the VBL service; hdv_init to Dbmsg, hdv_boot to Protobt; Getbpb to Mediach, Mediach to checkmedia, checkmedia to
# Rwabs, Rwabs to floprw, floprw to Random; getiword to the probe.
PORTED_SPANS = {PROBE: PROBE_SPAN, FLOPRD: (FLOPRD, FLOPWR), FLOPWR: (FLOPWR, FLOPFMT), FLOPFMT: (FLOPFMT, FLOPVER),
                FLOPVER: (FLOPVER, CONSTANTS["ROM_FLOPPY_VBL"]),
                HDV_INIT: (HDV_INIT, CONSTANTS["ROM_FLOPPY_DBMSG"]), HDV_BOOT: (HDV_BOOT, CONSTANTS["ROM_FLOPPY_PROTOBT"]),
                GETBPB: (GETBPB, MEDIACH), MEDIACH: (MEDIACH, CHECKMEDIA), CHECKMEDIA: (CHECKMEDIA, RWABS),
                RWABS: (RWABS, FLOPRW), FLOPRW: (FLOPRW, CONSTANTS["ROM_FLOPPY_RANDOM"]),
                GETIWORD_ENTRY: (GETIWORD_ENTRY, PROBE)}
# THE ROM'S `sum_words`, which hdv_boot calls and ours ports inside it (R-UD-12): no jump laid there (the ROM's Protobt
# still calls it), so it is ROM text ours could still run — priced as the ROM's own where it does (`ROM_TEXT_STILL_RUN`).
SUM_WORDS = (CONSTANTS["ROM_FLOPPY_SUM_WORDS"], GETIWORD_ENTRY)
UPPER_DRIVER_TEXT = (*(PORTED_SPANS[entry] for entry in UPPER_PORTED), SUM_WORDS)
# ...AND (BX1c, R-BX1c-1) THE THREE BIOS-REGION ROUTINES ONLY THE DRIVER CALLS, ported into our body and called by name —
# no jump laid at their entries: every caller the ROM has of them lies in the driver text ours replaces whole. Each one's
# ROM text: the critical-error call to the handler's default it FALLS INTO (`$fc07ee`, unported until BIND: R-BX1-4 — ours
# a tail jump there, R-BX1c-3), the bounce to the thunk, the thunk to the `\AUTO\` string. Priced in the call's whole
# (R-BX1c-4), outside the upper driver's own column.
CRITICAL_CALL, BOUNCE = CONSTANTS["ROM_FLOPPY_CRITICAL_CALL"], CONSTANTS["ROM_FLOPPY_BOUNCE"]
HDV_INIT_THUNK = CONSTANTS["ROM_HDV_INIT_THUNK"]
HELPERS = {CRITICAL_CALL: "floppy_critical_call", BOUNCE: "floppy_bounce", HDV_INIT_THUNK: "floppy_hdv_init_thunk"}
HELPER_SPANS = {CRITICAL_CALL: (CRITICAL_CALL, CONSTANTS["ROM_ETV_CRITIC_DEFAULT"]), BOUNCE: (BOUNCE, HDV_INIT_THUNK),
                HDV_INIT_THUNK: (HDV_INIT_THUNK, CONSTANTS["ROM_HDV_INIT_THUNK_END"])}
CRITICAL_TAIL = "floppy_critical_tail"  # our critical call's tail `jmp $fc07ee`: the cycles R-BX1c-3 nets
CRITICAL_MOVE_CYCLES = 28               # the ROM's critical call whole, a call: its `move.l etv_critic,-(sp)`
# THE ROM'S DRIVER TEXT OURS PORTS, all of it: what a price reads as the ROM's own (`the_rom_s`, `boot_late.priced`,
# `boot_chain.replaced_calls`).
ROM_DRIVER_TEXT = (LOWER_DRIVER, *UPPER_DRIVER_TEXT, *HELPER_SPANS.values())
PRIMITIVES = (CONSTANTS["ROM_FLOPPY_PRIMITIVES"], CONSTANTS["ROM_FLOPPY_LOWER_END"])
STUB_BYTES = CONSTANTS["FLOPPY_ENTRY_JUMP_BYTES"]
# THE ROM'S TEXT OUR SHORE MUST NEVER RUN: each ported routine's own text past the jump laid over its first instruction,
# and — since P4b, when no routine of the ROM's that calls them runs on our shore (Flopwr and Flopfmt are called by no run
# that lays the driver) — the primitives; since BX1c each helper's text whole (no jump over it).
NEVER_RUN = (*(tuple((entry + STUB_BYTES, PORTED_SPANS[entry][1]) for entry in sorted(PORTED))), PRIMITIVES,
             *HELPER_SPANS.values())
# ...AND THE ROM'S DRIVER TEXT OURS STILL RUNS: all of it but the jumps laid over it (none of it on any run of ours since
# P4b; Flopwr's and Flopfmt's until P4c) — what a slice's price reads OFF the ROM's own driver cycles to leave the calls
# ours replaces (`boot_late.priced`, `boot_chain.priced`).
def _without_the_jumps(span):
    lo, hi, kept = *span, []
    for entry in sorted(entry for entry in PORTED if span[0] <= entry < span[1]):
        kept.append((lo, entry))
        lo = entry + STUB_BYTES
    return tuple((one, other) for one, other in (*kept, (lo, hi)) if one < other)


ROM_TEXT_STILL_RUN = (*_without_the_jumps(LOWER_DRIVER), SUM_WORDS)

LABEL = ("THE FLOPPY DRIVER, OURS (R-P4-2 \"Jump at ROM entries\"; its upper half R-UD-3): a 6-byte `jmp` laid at each "
         "ported ROM entry, our body over the VDI's text [$fcc400, $fcdc00)")
STAGED_LABEL = ("A STAGED CALL — A LABELLED STAGING (ruling R-P4-1 \"Yes, staged calls\"): B6's machine at its Floprd "
                "arrival, the call's arguments LAID on its stack and its entry the one named, a WRITABLE copy of the "
                "capture's blank disk in each shore's drive A:")


Product = namedtuple("Product", "base code symbols elf")


@functools.cache
def product():
    """`Product` of `build/bootfloppy/` — refused by name unless it lies at its laid address and ends inside its span
    (`make bootfloppy`)."""
    binary, elf = PRODUCT_DIRECTORY / "floppy.bin", PRODUCT_DIRECTORY / "floppy.elf"
    assert binary.is_file() and elf.is_file(), f"{PRODUCT_DIRECTORY} is not built: `make bootfloppy`"
    symbols = {symbol.name: symbol.start for symbol in transcription.symbol_table(elf)}
    base, code = CONSTANTS["FLOPPY_LAID_AT"], binary.read_bytes()
    assert min(symbols[name] for name in PORTED.values()) >= base, f"{elf}: an entry lies below FLOPPY_LAID_AT"
    assert base + len(code) <= CONSTANTS["FLOPPY_LAID_LIMIT"], (
        f"{elf}: {len(code)} bytes from {base:#x} run past FLOPPY_LAID_LIMIT {CONSTANTS['FLOPPY_LAID_LIMIT']:#x}")
    assert max(symbols[name] for name in LOWER_PORTED.values()) < min(symbols[name] for name in UPPER_PORTED.values()), (
        f"{elf}: the upper driver is not linked after the lower one")
    return Product(base, code, symbols, elf)


def helper_extents():
    """{ROM entry: (lo, hi)} of each of OUR helpers (BX1c): linked last, in `upper.c`'s order, the last ending at the body's
    end — each to the next one's start."""
    body = product()
    starts = sorted((body.symbols[name], entry) for entry, name in HELPERS.items())
    ends = [start for start, _entry in starts[1:]] + [body.base + len(body.code)]
    assert starts[0][0] > max(body.symbols[name] for name in PORTED.values()), f"{body.elf}: a helper is not linked last"
    return {entry: (start, end) for (start, entry), end in zip(starts, ends)}


def critical_tail():
    """Our critical call's tail jump (`CRITICAL_TAIL`): the span R-BX1c-3 nets."""
    at = product().symbols[CRITICAL_TAIL]
    return at, at + STUB_BYTES


def helper_faults(rom, mine):
    """What breaks R-BX1c-4's exact own pins between two `Shore`s, named: the thunk's or the bounce's cycles not the
    ROM's, the critical call's not the ROM's and our tail jumps (`tail`), or the tail not one jump a call the ROM's made
    (R-BX1c-3: what is netted is the jump, measured, never more)."""
    found = [f"${entry:x}: ours {mine.helpers[entry]}, the ROM's {rom.helpers[entry]}"
             for entry in (HDV_INIT_THUNK, BOUNCE) if mine.helpers[entry] != rom.helpers[entry]]
    calls, left = divmod(rom.helpers[CRITICAL_CALL], CRITICAL_MOVE_CYCLES)
    if left or mine.tail != calls * JMP_CYCLES or mine.helpers[CRITICAL_CALL] != rom.helpers[CRITICAL_CALL] + mine.tail:
        found.append(f"${CRITICAL_CALL:x}: ours {mine.helpers[CRITICAL_CALL]} (tail {mine.tail}), "
                     f"the ROM's {rom.helpers[CRITICAL_CALL]}")
    return found


def upper_spans():
    """Where OUR UPPER DRIVER runs: its text (linked last, from its first entry to the helpers BX1c links past it) and the
    jump at each of its entries — what its own column reads (R-UD-6); the helpers are the call's whole alone (R-BX1c-4)."""
    body = product()
    first = min(body.symbols[name] for name in UPPER_PORTED.values())
    helpers = min(lo for lo, _hi in helper_extents().values())
    return ((first, helpers), *((entry, entry + STUB_BYTES) for entry in sorted(UPPER_PORTED)))


def stub(entry, symbols=None):
    """The 6 bytes laid at ROM entry `entry`: `jmp <its glue>.l`."""
    symbols = product().symbols if symbols is None else symbols
    return struct.pack(">HI", JMP_ABSOLUTE_LONG, symbols[PORTED[entry]])


def pieces(code=None):
    """OUR DRIVER AS LAID: the body (or `code`, a case's own bytes at its address) and the jump at each ported entry —
    `boot.Overlay`s, each its own LABELLED STAGING ("ROM-window overlay")."""
    body = boot.overlaid(product().base, product().code if code is None else code)
    return (body, *(boot.overlaid(entry, stub(entry)) for entry in PORTED))


def our_spans(laid=None):
    """Every span our driver is laid over: its body and its jumps."""
    return tuple((piece.at, piece.at + len(piece.code)) for piece in (laid or pieces()))


# ---- THE ARRIVALS: B6's ROM run, stopped at each call of a ported entry ---------------------------------------------------
Arrival = namedtuple("Arrival", "machine carry returns_to drive_arm gpip writable protected boot_sector disk",
                     defaults=(False, False, None, None))
Arrival.__doc__ = """One call of a ported entry as the ROM's own B6 run makes it — or as a case stages it there (R-P4-1): the
`machine` standing at the entry, the `carry` (port A, the chip) the run hands it, the address it `returns_to` (the long at
its SP), the `drive_arm` and the `gpip` byte its run declares; `writable`: each shore lent its OWN WRITABLE COPY of the
drives' disks (a staged call's; R-P4-1), else the capture's disk read-only; `protected`: drive A:'s disk declared
write-protected (R-P4-1's WP arms); `boot_sector`: the 512 bytes drive A:'s writable copy holds as its boot sector (R-UD-7's
executable sector, UD2's crafted ones); `disk`: B4's disk in drive A: (a B4 call's: drive B: the capture's), where
`drive_arm` is None."""


def _bays(arrival):
    if arrival.disk is None:
        drives = boot_late.drives(arrival.drive_arm)
        bays = (drives.drive_a, drives.drive_b)
    else:
        bays = boot_launch.bays(arrival.disk)
    if arrival.writable:
        bays = tuple(bay._replace(image=bytearray(bay.image)) if bay.image is not None else bay for bay in bays)
    if arrival.protected:
        bays = (bays[0]._replace(write_protected=True), bays[1])
    if arrival.boot_sector is not None:
        bays[0].image[:SECTOR_BYTES] = arrival.boot_sector
    return bays


def _call(arrival, laid=None):
    """One shore's run of `arrival`'s call to its return (`laid`: our driver laid, our jump at the entry): `(Slice, the
    drives' images after it)`."""
    bays = _bays(arrival)
    done = boot.run(arrival.machine, {arrival.returns_to}, budget=boot_late.TIMEOUT_ARM_INSNS, laid=laid,
                    psg_seed={addrs.PSG_PORT_A: arrival.carry.port_a},
                    hw_seed={addrs.MFP_GPIP: arrival.gpip}, fdc=boot.Fdc(*bays, arrival.carry.chip))
    return done, tuple(None if bay.image is None else bytes(bay.image) for bay in bays)


def rom_calls(standing, until, drive_arm, carry, gpip, entries=tuple(LOWER_PORTED)):
    """THE ROM'S RUN from `standing` to `until` through the FDC model on `drive_arm` (B6's answered entries answered),
    STOPPED AT EACH OF `entries` (the lower driver's by default; hdv_init's arrival lies inside hdv_boot's call, the probe's
    inside hdv_init's, so a run asks after one level at a time): `((Arrival, the ROM's call Slice), ...)` — every call the
    run makes, each run to its return and the run gone on from there."""
    calls = []
    while True:
        done = boot.run(standing, {until, *entries} | boot_late.ANSWERED, budget=boot_late.TIMEOUT_ARM_INSNS,
                        **boot_late.floppy_declared(boot_late.drives(drive_arm), carry, gpip))
        carry = boot_late.carried(done, carry)
        if done.stop == until:
            return tuple(calls)
        if done.stop in boot_late.ANSWERED:
            standing, _asked, _runs = boot_late.answered(done.machine)
            continue
        machine = done.machine
        returns_to = struct.unpack_from(">I", machine.ram, machine.registers["isp"])[0] & boot.BUS
        arrival = Arrival(machine, carry, returns_to, drive_arm, gpip)
        called, _images = _call(arrival)
        calls.append((arrival, called))
        standing, carry = called.machine, boot_late.carried(called, carry)


@functools.cache
def b6_calls(machine, drive_arm=boot_late.CAPTURE_DRIVES, entries=tuple(LOWER_PORTED)):
    """Every call of one of `entries` B6's ROM run makes on `machine` (WARM / COLD) and `drive_arm`."""
    return rom_calls(boot_late.start_of(machine), boot_late.SPAN[1], drive_arm, boot_late.entry_carry(machine),
                     boot_late.gpip_of(machine), entries)


# THE ROWS (R-P4-3, the new kind): each call B6 makes — both drives' probes and hdv_boot's Floprd of the boot sector (none
# with no drive at all: hdv_boot reads `_nflops` 0 and calls nothing) — on COLD with each drive arm, and on WARM with the
# capture's drives (the driver does not read WARM against COLD; the arms are P3's, run on COLD) ...
B6_FLOPRD_ARMS = (boot_late.CAPTURE_DRIVES, boot_late.B_ABSENT, boot_late.A_EMPTY, boot_late.A_ABSENT_B_PRESENT)
B6_FLOPRD_INDEX = 2
ARRIVALS = {
    **{f"the probe of drive {'AB'[index]}:, {arm}, COLD": (boot.COLD, arm, index) for arm in boot_late.DRIVE_ARMS
       for index in (0, 1)},
    **{f"the probe of drive {'AB'[index]}:, {boot_late.CAPTURE_DRIVES}, WARM": (boot.WARM, boot_late.CAPTURE_DRIVES, index)
       for index in (0, 1)},
    **{f"Floprd of the boot sector, {arm}, COLD": (boot.COLD, arm, B6_FLOPRD_INDEX) for arm in B6_FLOPRD_ARMS},
    f"Floprd of the boot sector, {boot_late.CAPTURE_DRIVES}, WARM": (boot.WARM, boot_late.CAPTURE_DRIVES, B6_FLOPRD_INDEX),
}
# ...AND THE STAGED CALLS (R-P4-1): from B6's machine at its Floprd arrival (COLD unless `boot` names WARM; the arm named), `entry` called with these
# arguments — buffer, filler, drive, sector, track, side, count (Floprd's and Flopver's shape) — the buffer above the boot's
# RAM in use, so its address's high byte is not 0 (it pins the DMA address's high byte).
STAGED_BUFFER = 0x30000
Staged = namedtuple("Staged", "drive_arm entry drive sector track side count protected boot", defaults=(False, boot.COLD))
# ...and Flopfmt's (its own arguments: buffer, the skew table, drive, sectors a track, track, side, interleave, the magic,
# the virgin word).
StagedFormat = namedtuple("StagedFormat", "drive_arm drive spt track side interleave magic virgin protected boot",
                          defaults=(False, boot.COLD))
StagedFormat.entry = FLOPFMT
FORMAT_ARGUMENTS = ">IIHHHHHIH"
FORMAT_VIRGIN = 0xe5e5                  # the virgin word the desk's Format hands it
FORMAT_VIRGIN_TWO_BYTES = 0x1234        # a caller's own word whose two bytes differ: the order they are laid in shows
BAD_MAGIC = 0x12345678
STAGED = {
    "Floprd, 9 sectors from track 5 side 1 sector 1": Staged(boot_late.CAPTURE_DRIVES, FLOPRD, 0, 1, 5, 1, 9),
    "Floprd, track 79 side 1 sector 9": Staged(boot_late.CAPTURE_DRIVES, FLOPRD, 0, 9, 79, 1, 1),
    "Floprd, sector 10 (record not found, the recalibrate)": Staged(boot_late.CAPTURE_DRIVES, FLOPRD, 0, 10, 0, 0, 1),
    "Floprd, sector 0 (record not found)": Staged(boot_late.CAPTURE_DRIVES, FLOPRD, 0, 0, 0, 0, 1),
    "Floprd, track 80 (the seek-verify fails)": Staged(boot_late.CAPTURE_DRIVES, FLOPRD, 0, 1, 80, 0, 1),
    "Floprd of drive B:, empty (the seek-verify's timeouts)": Staged(boot_late.CAPTURE_DRIVES, FLOPRD, 1, 1, 0, 0, 1),
    "Floprd of drive B: on one drive (the single-drive alert)": Staged(boot_late.B_ABSENT, FLOPRD, 1, 1, 0, 0, 1),
    "Flopver, track 0 side 0, 9 sectors": Staged(boot_late.CAPTURE_DRIVES, FLOPVER, 0, 1, 0, 0, 9),
    "Flopver, sectors 8 to 10 (one listed)": Staged(boot_late.CAPTURE_DRIVES, FLOPVER, 0, 8, 0, 0, 3),
    # ...and two sectors that both fail (10, 11: no such sector on a 9-sector track): the SECOND sector's retries reset
    # per sector — three reads and the recalibrate again, both listed (review RP4b's R2).
    "Flopver, sectors 10 and 11 (both listed)": Staged(boot_late.CAPTURE_DRIVES, FLOPVER, 0, 10, 0, 0, 2),
    "Flopver, track 5 side 1, 2 sectors": Staged(boot_late.CAPTURE_DRIVES, FLOPVER, 0, 1, 5, 1, 2),
    "Flopver of drive B:, empty (the seek-verify fails)": Staged(boot_late.CAPTURE_DRIVES, FLOPVER, 1, 1, 0, 0, 1),
    # P4c: the write side
    "Flopwr, track 3 side 0 sector 2": Staged(boot_late.CAPTURE_DRIVES, FLOPWR, 0, 2, 3, 0, 1),
    "Flopwr, the boot sector (the media marked CHANGED)": Staged(boot_late.CAPTURE_DRIVES, FLOPWR, 0, 1, 0, 0, 1),
    "Flopwr, sector 10 (record not found)": Staged(boot_late.CAPTURE_DRIVES, FLOPWR, 0, 10, 3, 0, 1),
    "Flopwr, write-protected (no retry)": Staged(boot_late.CAPTURE_DRIVES, FLOPWR, 0, 2, 3, 0, 1, True),
    "Flopwr, drive A: empty": Staged(boot_late.A_EMPTY, FLOPWR, 0, 2, 3, 0, 1),
    "Flopwr, 2 sectors from track 3 sector 2": Staged(boot_late.CAPTURE_DRIVES, FLOPWR, 0, 2, 3, 0, 2),
    "Flopwr, track 0 side 1 sector 1 (not the boot sector)": Staged(boot_late.CAPTURE_DRIVES, FLOPWR, 0, 1, 0, 1, 1),
    "Flopwr, track 1 side 0 sector 1 (not the boot sector)": Staged(boot_late.CAPTURE_DRIVES, FLOPWR, 0, 1, 1, 0, 1),
    "Flopfmt, track 5 side 0, interleave 1": StagedFormat(boot_late.CAPTURE_DRIVES, 0, 9, 5, 0, 1, None, FORMAT_VIRGIN),
    "Flopfmt, track 6 side 1, interleave 2": StagedFormat(boot_late.CAPTURE_DRIVES, 0, 9, 6, 1, 2, None, FORMAT_VIRGIN),
    "Flopfmt, write-protected": StagedFormat(boot_late.CAPTURE_DRIVES, 0, 9, 5, 0, 1, None, FORMAT_VIRGIN, True),
    "Flopfmt, interleave 2, write-protected": StagedFormat(boot_late.CAPTURE_DRIVES, 0, 9, 6, 1, 2, None, FORMAT_VIRGIN,
                                                           True),
    "Flopfmt, track 7 side 0, a virgin word of two bytes": StagedFormat(boot_late.CAPTURE_DRIVES, 0, 9, 7, 0, 1, None,
                                                                         FORMAT_VIRGIN_TWO_BYTES),
    "Flopfmt, interleave 10 over 9 sectors, write-protected": StagedFormat(boot_late.CAPTURE_DRIVES, 0, 9, 5, 0, 10, None,
                                                                           FORMAT_VIRGIN, True),
    "Flopfmt, drive A: empty (the write track's timeout)": StagedFormat(boot_late.A_EMPTY, 0, 9, 5, 0, 1, None,
                                                                        FORMAT_VIRGIN),
    "Flopfmt, a bad magic (the ROM's stale error exit, kept)": StagedFormat(boot_late.CAPTURE_DRIVES, 0, 9, 5, 0, 1,
                                                                            BAD_MAGIC, FORMAT_VIRGIN),
    # (and at WARM's arrival, where `_hz_200` is not 0: the tail's read of it through the caller's A5 then shows)
    "Flopfmt, a bad magic, WARM (the ROM's stale error exit, kept)": StagedFormat(boot_late.CAPTURE_DRIVES, 0, 9, 5, 0, 1,
                                                                                  BAD_MAGIC, FORMAT_VIRGIN, boot=boot.WARM),
}
ARRIVALS.update({f"STAGED (R-P4-1): {name}": staged for name, staged in STAGED.items()})
FLOPFMT_MAGIC = CONSTANTS["FLOPFMT_MAGIC"]

# ---- THE UPPER DRIVER'S ROWS (D4 UD1; R-UD-6 "price the arrival rows on the whole call", R-UD-7 the stagings) ------------
# hdv_boot's call — and the hdv_init call inside it, through the thunk (ours since BX1c) — as B6's ROM run makes them, on COLD with each
# drive arm and on WARM with the capture's drives; each run whole through the lower driver (ours under ours, R-UD-3).
UpperCall = namedtuple("UpperCall", "boot drive_arm entry")
# ...AND hdv_boot STAGED (R-UD-7, the R-P4-1 kind) from B6's COLD machine at its hdv_boot arrival on the arm named: `_bootdev`
# laid; drive A:'s writable copy holding an EXECUTABLE boot sector (the capture's, its last word made the one that sums the
# sector to $1234 — what Protobt's `execflag` 1 lays); drive A:'s write-protect latch laid $ff. The negative drive (bug 4)
# stays UNPINNED BY NAME (R-UD-7).
StagedBoot = namedtuple("StagedBoot", "drive_arm bootdev executable latch", defaults=(None, False, False))
StagedBoot.entry = HDV_BOOT
STAGED_BOOT_LABEL = ("AN UPPER CALL STAGED — A LABELLED STAGING (rulings R-UD-7, R-UD-15): B6's COLD machine at its hdv_boot "
                     "arrival, `_bootdev`, drive A:'s boot sector (a writable copy) or drive A:'s write-protect latch LAID")
LATCH_SET = 0xff                        # the VBL's `sne`: drive A: seen write-protected
BOOT_SECTOR_CHECKSUM_AT = SECTOR_BYTES - boot.WORD_BYTES


def executable_boot_sector():
    """THE CAPTURE'S BOOT SECTOR MADE EXECUTABLE: its last word the one that makes its 256 big-endian words sum to
    BOOT_EXECUTABLE_SUM (as Protobt lays it); its first word (`bra.s`, the BPB's jump) left — no staged call runs it."""
    sector = bytearray(boot_late.the_disk()[:SECTOR_BYTES])
    words = struct.unpack(f">{SECTOR_BYTES // boot.WORD_BYTES}H", sector)
    rest = sum(words[:-1])
    struct.pack_into(">H", sector, BOOT_SECTOR_CHECKSUM_AT, (addrs.BOOT_EXECUTABLE_SUM - rest) & 0xffff)
    return bytes(sector)


UPPER_ARRIVALS = {
    **{f"hdv_boot, {arm}, COLD": UpperCall(boot.COLD, arm, HDV_BOOT) for arm in boot_late.DRIVE_ARMS},
    f"hdv_boot, {boot_late.CAPTURE_DRIVES}, WARM": UpperCall(boot.WARM, boot_late.CAPTURE_DRIVES, HDV_BOOT),
    **{f"hdv_init, {arm}, COLD": UpperCall(boot.COLD, arm, HDV_INIT) for arm in boot_late.DRIVE_ARMS},
    f"hdv_init, {boot_late.CAPTURE_DRIVES}, WARM": UpperCall(boot.WARM, boot_late.CAPTURE_DRIVES, HDV_INIT),
    "STAGED (R-UD-7): hdv_boot, `_bootdev` 1 (drive B:, empty: the read fails)":
        StagedBoot(boot_late.CAPTURE_DRIVES, bootdev=1),
    "STAGED (R-UD-7): hdv_boot, `_bootdev` 2 (no floppy: no read)": StagedBoot(boot_late.CAPTURE_DRIVES, bootdev=2),
    "STAGED (R-UD-7): hdv_boot, an executable boot sector": StagedBoot(boot_late.CAPTURE_DRIVES, executable=True),
    "STAGED (R-UD-7): hdv_boot, drive A: empty and its latch set (1, not 3: the ROM bug kept)":
        StagedBoot(boot_late.A_EMPTY, latch=True),
    # R-UD-15 "Combined staging" (the user, 2026-12-09): BUG 10 HELD — booting B: (empty: the read fails) with drive A:'s
    # latch laid, the ROM answers off A:'s latch (1), where a driver reading the booted drive's would answer 3.
    "STAGED (R-UD-15): hdv_boot of drive B: (`_bootdev` 1, empty), drive A:'s latch set (1 off A:'s latch: bug 10 kept)":
        StagedBoot(boot_late.CAPTURE_DRIVES, bootdev=1, latch=True),
}

# ---- THE UPPER DRIVER'S ROWS FROM B4 (D4 UD2: Getbpb and Mediach; R-UD-6, R-UD-7) -----------------------------------------
# B6 calls neither: GEMDOS does, in B4's launch. GEMDOS's log-in Getbpb on each disk a pre-init capture booted with, and the
# first Mediach (checkmedia's, under GEMDOS's first read of the blank disk: no FDC at all), as the ROM's own B4 launch makes
# them — its machine at the entry, the disk in drive A: (lent read-only), drive B: the capture's (present, empty), the carry
# the launch hands the call.
B4Call = namedtuple("B4Call", "disk entry")
B4_LOGIN = "Getbpb, the log-in, B4 {disk}"
B4_MEDIACH = f"Mediach, checkmedia's first, B4 {boot_launch.BLANK}"
B4_RWABS = "Rwabs, GEMDOS's first read, B4 {disk}"
# ...AND STAGED THERE (R-UD-7, the R-P4-1 kind), each LABELLED: Getbpb from its log-in arrival on the blank disk — the
# boot sector a writable copy with the fields named laid (`{offset: value}`, little-endian words; the cluster size a
# byte), the drive argument, drive A:'s write-protect latch, and a critical handler (`critical_handler`, `etv_critic`
# pointed at it) laid where named; `trap`: the run stops at the zero-divide's handler, not at the return. Mediach from its
# first arrival — the drive's mode byte, its latch copy, `_hz_200` (`clock`: so many ticks past the drive's stamp,
# negative behind it) or the drive argument laid. The negative drive (bug 4) stays UNPINNED BY NAME (R-UD-7).
StagedGetbpb = namedtuple("StagedGetbpb", "fields drive latch handler trap", defaults=((), None, False, None, False))
StagedGetbpb.entry = GETBPB
StagedMediach = namedtuple("StagedMediach", "mode seen clock drive", defaults=(None, False, None, None))
StagedMediach.entry = MEDIACH
# (D4 UD3a) Rwabs from GEMDOS's first read of the blank disk — its arguments (`flag`, a NULL `buffer`, `count`, `drive`),
# `_nflops`, the drive's mode byte and write-protect latch, the clock (as Mediach's), a critical handler, and a boot sector
# (a writable copy) whose serial byte at `serial` is not the disk's, laid where named (design §3 UD3's stagings); and (UD3b)
# the record number (`record`), the buffer — the staged band (`band`) or the arrival's own made ODD (`odd`) — and
# `_fverify` (`fverify`, the word floprw tests); and (R-UD3b-1) Mediach's delay laid 0 (`no_delay`: the frozen clock past
# it, so floprw's retry checkmedia reads). A write (`flag` bit 0) is lent a writable copy of the disk.
StagedRwabs = namedtuple("StagedRwabs",
                         "flag null count drive nflops mode latch clock handler serial record band odd fverify no_delay",
                         defaults=(None, False, None, None, None, None, False, None, None, None, None, False, False, None,
                                   False))
StagedRwabs.entry = RWABS
STAGED_D0_CHECKMEDIA = ("STAGED (R-BX1c-8): Rwabs of drive B: (empty), mode 1, the clock past the delay, a bare `rts` handler "
                        "(checkmedia's: D0 as entered, -1)")
STAGED_D0_FLOPRW = "STAGED (R-BX1c-8): Rwabs of drive B: (empty), a bare `rts` handler (floprw's: D0 as entered, -1)"
STAGED_B4_LABEL = ("AN UPPER CALL STAGED — A LABELLED STAGING (rulings R-UD-7, R-BX1c-8): B4's machine at the call's "
                   "arrival, the boot sector's fields (a writable copy), the drive argument, a write-protect latch, a "
                   "critical handler (RETRY then an answer, or a bare `rts`: D0 as entered), the media mode, its latch "
                   "copy or the clock LAID; and (R-KIT2-1) on Getbpb's and Rwabs's, drive B:'s two VBL bytes laid clear")
ZERO_DIVIDE_VECTOR = 5 * boot.LONG_BYTES
# ...laid in a band of the free RAM above the oracle's stack band, CLAIMED (zero at the log-in's and Rwabs's arrivals, the
# bases every staging laying it starts from: the tests) — not in the Tier-3 blob's room `[$30000, $75000)`, which the
# ROM's shore must never read (`test_room_poison.py`).
CRITICAL_HANDLER_BYTES = 0x28
CRITICAL_HANDLER_AT = staging.HIGH_BANDS.claim(0xE4000, CRITICAL_HANDLER_BYTES,
                                               "test/boot_floppy.py: Getbpb's, checkmedia's and floprw's staged critical handler")
# THE STAGED CRITICAL HANDLER (assembled and linked at CRITICAL_HANDLER_AT offline, `m68k-elf-as -m68000`): it keeps the
# long its caller hands it (`args`: the error WORD and the drive under it — bug 12 on a held surface), answers RETRY the
# first time it is called, then `second`, its other answer; the count it keeps after its code:
#         move.l  4(sp),args         | 23ef 0004 <args>
#         tst.w   count              | 4a79 <count>
#         bne.s   second             | 660e
#         addq.w  #1,count           | 5279 <count>
#         move.l  #$10000,d0         | 203c 0001 0000   (CRITICAL_RETRY)
#         rts                        | 4e75
# second: moveq   #<answer>,d0       | 70 <answer>
#         rts                        | 4e75
# count:  dc.w    0
# args:   dc.l    0
CRITICAL_ANSWERS = {"IGNORE": 0, "an error": -1}
CRITICAL_HANDLER_COUNT = 0x22           # the count's offset in it
CRITICAL_HANDLER_ARGS = 0x24            # ...and the long it was handed
# ...AND (R-BX1c-8) A SECOND STAGED HANDLER CLASS, LABELLED as the first: a bare `rts`, which answers D0 AS THE CRITICAL CALL
# ENTERS IT — the -1 the ROM's call hands every handler (its fall into `$fc07ee`'s `moveq #-1,d0`), so that -1 is the
# call's answer on a held surface on both shores, not only in the cycles.
D0_AS_ENTERED = "D0 as entered"
RTS = 0x4e75


def critical_handler(second):
    """The staged critical handler's bytes: RETRY, then `CRITICAL_ANSWERS[second]`; or (`D0_AS_ENTERED`) a bare `rts`."""
    if second == D0_AS_ENTERED:
        return struct.pack(">H", RTS)
    count, args = CRITICAL_HANDLER_AT + CRITICAL_HANDLER_COUNT, CRITICAL_HANDLER_AT + CRITICAL_HANDLER_ARGS
    return struct.pack(">HHIHIHHIHIHBbHHI", 0x23ef, boot.LONG_BYTES, args, 0x4a79, count, 0x660e, 0x5279, count, 0x203c,
                       CONSTANTS["CRITICAL_RETRY"], RTS, 0x70, CRITICAL_ANSWERS[second], RTS, 0, 0)


SPC_AT = CONSTANTS["BOOT_SPC_AT"]
RESERVED_AT, FATS_AT = 14, 16           # the boot sector's reserved-sector count (a word) and FAT count (a byte): unread
BYTE_FIELDS = (SPC_AT, FATS_AT)
ONE_SIDE = 1
# (review RUD2a's RQ-1) crafted fields the ROM's SIGNED word arithmetic reads as negative — a test of them unsigned answers
# otherwise on a held surface — and the one `divs.w` overflow a boot sector can reach (bug 3's second half):
NEGATIVE_BPS = 0xffff                   # bytes a sector -1: the `ble` answers 0
SHORT_NSECTS = 1                        # fewer sectors than the data start: the cluster count's dividend negative
NEGATIVE_NSECTS = 0x9000                # a sector count with its sign bit set: both later dividends negative
OVERFLOWING_NSECTS = 0x8000             # -32768 sectors ...
MINUS_ONE_SPT = 0xffff                  # ...over a cylinder of 1 side x -1: the quotient overflows, D0 left as it was
MEDIA_CLOCK_PAST = 0x12345              # ticks past the stamp: over the delay, and a high word (1) bug 11 shows
MEDIA_CLOCK_BEHIND = -0x10              # ...behind it: the elapsed time negative, its high word $ffff
LOGIN_BLANK = B4_LOGIN.format(disk=boot_launch.BLANK)
RWABS_BLANK = B4_RWABS.format(disk=boot_launch.BLANK)
RWABS_NO_MEDIA_CHECK = CONSTANTS["RWABS_NO_MEDIA_CHECK"]
ANOTHER_SERIAL_BITS = 0x01              # a serial byte's low bit flipped: another disk's serial
NEGATIVE_FLAG = 0xfffe                  # Rwabs's flag -2: a read (bit 0 clear), negative
# (UD3b) floprw's stagings: a write (the flag's bit 0); a read of more records than a track's side holds, into a band of
# the free RAM claimed for it (zero at Rwabs's arrival: the tests); a record with its sign bit set (bug 8)
RWABS_WRITE = 1
MULTI_PASS_RECORDS = 20                 # from record 5: 4 on side 0, 9 on side 1, 7 on the next track's side 0
MULTI_PASS_FIRST = 5
STAGED_RWABS_BAND = staging.HIGH_BANDS.claim(0xE4400, MULTI_PASS_RECORDS * SECTOR_BYTES,
                                             "test/boot_floppy.py: floprw's staged multi-pass read buffer")
ACROSS_A_SIDE = 8                       # the last record of side 0: two records from it cross to side 1
NEGATIVE_RECORD = 0x8000                # record 32768: -32768 to the ROM's `ext.l / divs.w`
NEVER_LOGGED_IN_RECORD = 10             # on drive B: (no cylinder: one side of 9) track 1 sector 2, not track 0 side 1
B4_ARRIVALS = {
    **{B4_LOGIN.format(disk=disk): B4Call(disk, GETBPB) for disk in boot_launch.CAPTURED},
    B4_MEDIACH: B4Call(boot_launch.BLANK, MEDIACH),
    "STAGED (R-UD-7): Getbpb, 0 bytes a sector": StagedGetbpb({CONSTANTS["BOOT_BPS_AT"]: 0}),
    "STAGED (R-UD-7): Getbpb, 0 sectors a cluster": StagedGetbpb({SPC_AT: 0}),
    "STAGED (R-UD-7): Getbpb, 0 sectors a track (the zero divide, bug 3 kept)":
        StagedGetbpb({CONSTANTS["BOOT_SPT_AT"]: 0}, trap=True),
    "STAGED (R-UD-7): Getbpb, single-sided": StagedGetbpb({CONSTANTS["BOOT_NSIDES_AT"]: ONE_SIDE}),
    "STAGED (R-UD-7): Getbpb, $ffff bytes a sector (negative: answered 0)": StagedGetbpb({CONSTANTS["BOOT_BPS_AT"]: NEGATIVE_BPS}),
    "STAGED (R-UD-7): Getbpb, 1 sector (a negative cluster count)": StagedGetbpb({CONSTANTS["BOOT_NSECTS_AT"]: SHORT_NSECTS}),
    "STAGED (R-UD-7): Getbpb, $9000 sectors (a negative sector count)":
        StagedGetbpb({CONSTANTS["BOOT_NSECTS_AT"]: NEGATIVE_NSECTS}),
    "STAGED (R-UD-7): Getbpb, $8000 sectors over a cylinder of -1 (the divs overflow, bug 3 kept)":
        StagedGetbpb({CONSTANTS["BOOT_NSECTS_AT"]: OVERFLOWING_NSECTS, CONSTANTS["BOOT_NSIDES_AT"]: ONE_SIDE,
                      CONSTANTS["BOOT_SPT_AT"]: MINUS_ONE_SPT}),
    "STAGED (R-UD-7): Getbpb, 2 reserved sectors and 1 FAT (unread: bug 2 kept)": StagedGetbpb({RESERVED_AT: 2, FATS_AT: 1}),
    "STAGED (R-UD-7): Getbpb, drive A:'s latch set": StagedGetbpb(latch=True),
    "STAGED (R-UD-7): Getbpb of drive B: (empty), RETRY then IGNORE (bug 5 kept)": StagedGetbpb(drive=1, handler="IGNORE"),
    "STAGED (R-UD-7): Getbpb of drive B: (empty), RETRY then an error": StagedGetbpb(drive=1, handler="an error"),
    "STAGED (R-UD-7): Mediach, mode 2 (changed)": StagedMediach(mode=addrs.MEDIACH_CHANGED),
    "STAGED (R-UD-7): Mediach, the latch copy set": StagedMediach(seen=True),
    "STAGED (R-UD-7): Mediach, the clock behind the stamp (bug 11 kept)": StagedMediach(clock=MEDIA_CLOCK_BEHIND),
    "STAGED (R-UD-7): Mediach, mode 1, the clock behind the stamp (the high word, not the mode)":
        StagedMediach(mode=CONSTANTS["FLOPPY_MEDIA_MAYBE"], clock=MEDIA_CLOCK_BEHIND),
    "STAGED (R-UD-7): Mediach of drive 1, B:'s latch copy alone set": StagedMediach(drive=1, seen=True),
    **{f"STAGED (R-UD-7): Mediach, mode {mode}, the clock past the delay": StagedMediach(mode=mode, clock=MEDIA_CLOCK_PAST)
       for mode in (0, 1, 3)},
    "STAGED (R-UD-7): Mediach, mode $ff, the clock past the delay (sign-extended: bug 9's answer kept)":
        StagedMediach(mode=0xff, clock=MEDIA_CLOCK_PAST),
    "STAGED (R-UD-7): Mediach, the latch copy set, the clock past the delay": StagedMediach(seen=True, clock=MEDIA_CLOCK_PAST),
    "STAGED (R-UD-7): Mediach of drive 2 (no such drive)": StagedMediach(drive=2),
    "STAGED (R-UD-7): Getbpb of drive 2 (no such drive)": StagedGetbpb(drive=2),
    "STAGED (R-UD-7): Mediach, mode 1, the clock exactly the delay past the stamp (the mode answered)":
        StagedMediach(mode=CONSTANTS["FLOPPY_MEDIA_MAYBE"], clock=CONSTANTS["FLOPPY_MEDIA_DELAY_TICKS"]),
    # (D4 UD3a) Rwabs: GEMDOS's first read of each captured disk, and its stagings (design §3 UD3)
    **{B4_RWABS.format(disk=disk): B4Call(disk, RWABS) for disk in boot_launch.CAPTURED},
    "STAGED (R-UD-7): Rwabs, a NULL buffer, count 2 (its low byte the mode: bug 9 kept)": StagedRwabs(null=True, count=2),
    "STAGED (R-UD-7): Rwabs, a NULL buffer, count 3 (its low byte the mode: bug 9 kept)": StagedRwabs(null=True, count=3),
    "STAGED (R-UD-7): Rwabs, `_nflops` 0 (no drive: -2)": StagedRwabs(nflops=0),
    "STAGED (R-UD-7): Rwabs of drive 2 (no such drive)": StagedRwabs(drive=2),
    "STAGED (R-UD-7): Rwabs, flag 2, mode 2 (no media check: read)":
        StagedRwabs(flag=RWABS_NO_MEDIA_CHECK, mode=addrs.MEDIACH_CHANGED),
    "STAGED (R-UD-7): Rwabs, mode 2 (the forced change: E_CHNG)": StagedRwabs(mode=addrs.MEDIACH_CHANGED),
    "STAGED (R-UD-7): Rwabs, the clock past the delay (mode 0: read, Mediach's high word dropped)":
        StagedRwabs(clock=MEDIA_CLOCK_PAST),
    "STAGED (R-UD-7): Rwabs, mode 1, the clock past the delay (the record's serial: the mode cleared)":
        StagedRwabs(mode=CONSTANTS["FLOPPY_MEDIA_MAYBE"], clock=MEDIA_CLOCK_PAST),
    "STAGED (R-UD-7): Rwabs, mode 1, the clock past the delay, drive A:'s latch set (copied; the mode kept)":
        StagedRwabs(mode=CONSTANTS["FLOPPY_MEDIA_MAYBE"], clock=MEDIA_CLOCK_PAST, latch=True),
    **{f"STAGED (R-UD-7): Rwabs, mode 1, the clock past the delay, another serial's byte {at} (E_CHNG)":
       StagedRwabs(mode=CONSTANTS["FLOPPY_MEDIA_MAYBE"], clock=MEDIA_CLOCK_PAST, serial=at)
       for at in (0, addrs.BOOT_SERIAL_BYTES - 1)},
    **{f"STAGED (R-UD-7): Rwabs of drive B: (empty), mode 1, the clock past the delay, RETRY then {second} (checkmedia's)":
       StagedRwabs(drive=1, mode=CONSTANTS["FLOPPY_MEDIA_MAYBE"], clock=MEDIA_CLOCK_PAST, handler=second)
       for second in CRITICAL_ANSWERS},
    **{f"STAGED (R-UD-7): Rwabs of drive B: (empty), RETRY then {second} (floprw's: its checkmedia)":
       StagedRwabs(drive=1, handler=second) for second in CRITICAL_ANSWERS},
    # (review RUD3a's RQ-2) the flag compared SIGNED: $fffe (bit 0 clear: a read) is under 2, the media check made
    "STAGED (R-UD-7): Rwabs, flag $fffe (negative: the media check made), mode 2 (E_CHNG)":
        StagedRwabs(flag=NEGATIVE_FLAG, mode=addrs.MEDIACH_CHANGED),
    # (review RUD3a's RQ-3) a NULL buffer on drive B: — A2 the drive (1, not the caller's), B:'s mode byte
    "STAGED (R-UD-7): Rwabs of drive B:, a NULL buffer, count 2 (B:'s mode laid, A2 the drive)":
        StagedRwabs(null=True, count=2, drive=1),
    # (D4 UD3b) floprw's (design §3 UD3)
    "STAGED (R-UD-7): Rwabs, 20 records from 5 (three passes: across a side and a track)":
        StagedRwabs(record=MULTI_PASS_FIRST, count=MULTI_PASS_RECORDS, band=True),
    "STAGED (R-UD-7): Rwabs, a write of 2 records from 8 (across a side), `_fverify` set (each pass verified)":
        StagedRwabs(flag=RWABS_WRITE, record=ACROSS_A_SIDE, count=2),
    "STAGED (R-UD-7): Rwabs, a write of 2 records from 8 (across a side), `_fverify` 0":
        StagedRwabs(flag=RWABS_WRITE, record=ACROSS_A_SIDE, count=2, fverify=0),
    "STAGED (R-UD-7): Rwabs, an odd buffer, 2 records from 8 (each through $16da)":
        StagedRwabs(record=ACROSS_A_SIDE, count=2, odd=True),
    "STAGED (R-UD-7): Rwabs, a write from an odd buffer, 2 records from 8 (each through $16da)":
        StagedRwabs(flag=RWABS_WRITE, record=ACROSS_A_SIDE, count=2, odd=True),
    "STAGED (R-UD-7): Rwabs of drive B: (empty), an odd buffer, RETRY then an error ($16da copied back: bug 6 kept)":
        StagedRwabs(drive=1, odd=True, handler="an error"),
    "STAGED (R-UD-7): Rwabs of drive B: (empty), record 10, RETRY then an error (never logged in: one side of 9, bug 7 kept)":
        StagedRwabs(drive=1, record=NEVER_LOGGED_IN_RECORD, handler="an error"),
    "STAGED (R-UD-7): Rwabs, record $8000 (negative: bug 8 kept)": StagedRwabs(record=NEGATIVE_RECORD, handler="an error"),
    # (user rulings R-UD3b-1, R-UD3b-2) floprw's retry: its checkmedia reading (E_CHNG at $fc14ca), and none at flag 2
    "STAGED (R-UD-7): Rwabs of drive B: (empty), the media delay laid 0, RETRY then IGNORE (floprw's checkmedia: E_CHNG)":
        StagedRwabs(drive=1, handler="IGNORE", no_delay=True),
    "STAGED (R-UD-7): Rwabs of drive B: (empty), flag 2, RETRY then an error (no media check at floprw's retry)":
        StagedRwabs(drive=1, flag=RWABS_NO_MEDIA_CHECK, handler="an error"),
    # (R-BX1c-8) the bare-`rts` handler at each of the upper driver's two critical calls: checkmedia's and floprw's
    STAGED_D0_CHECKMEDIA: StagedRwabs(drive=1, mode=CONSTANTS["FLOPPY_MEDIA_MAYBE"], clock=MEDIA_CLOCK_PAST,
                                      handler=D0_AS_ENTERED),
    STAGED_D0_FLOPRW: StagedRwabs(drive=1, handler=D0_AS_ENTERED),
}
UPPER_ARRIVALS.update(B4_ARRIVALS)
# EVERY ROW, the lower driver's and the upper's: what the tier-3 table prices (`priced`).
ALL_ARRIVALS = {**ARRIVALS, **UPPER_ARRIVALS}
STAGED_ARGUMENTS = ">IIHHHHH"                # buffer, filler, drive, sector, track, side, count — past the return


def staged_arrival(staged):
    """THE STAGED CALL (R-P4-1): B6's machine standing at its Floprd arrival on `staged.drive_arm` (`staged.boot`), `staged`'s
    arguments laid where Floprd's stand and its entry the one named; each shore's disks its own writable copies."""
    floprd, _called = b6_calls(staged.boot, staged.drive_arm)[B6_FLOPRD_INDEX]
    ram = bytearray(floprd.machine.ram)
    if isinstance(staged, StagedFormat):
        magic = FLOPFMT_MAGIC if staged.magic is None else staged.magic
        struct.pack_into(FORMAT_ARGUMENTS, ram, floprd.machine.registers["isp"] + 4, STAGED_BUFFER, 0, staged.drive,
                         staged.spt, staged.track, staged.side, staged.interleave, magic, staged.virgin)
    else:
        struct.pack_into(STAGED_ARGUMENTS, ram, floprd.machine.registers["isp"] + 4, STAGED_BUFFER, 0, staged.drive,
                         staged.sector, staged.track, staged.side, staged.count)
    machine = floprd.machine._replace(ram=bytes(ram), registers={**floprd.machine.registers, "pc": staged.entry},
                                      label=f"{floprd.machine.label}; {STAGED_LABEL}")
    return floprd._replace(machine=machine, writable=True, protected=staged.protected)


def staged_boot_arrival(staged):
    """hdv_boot STAGED (R-UD-7): B6's COLD machine at its hdv_boot arrival on `staged.drive_arm`, `_bootdev` and drive A:'s
    latch laid where `staged` names them; drive A:'s writable copy holding an executable boot sector where it says so."""
    hdv_boot, _called = b6_calls(boot.COLD, staged.drive_arm, (HDV_BOOT,))[0]
    ram = bytearray(hdv_boot.machine.ram)
    if staged.bootdev is not None:
        struct.pack_into(">H", ram, CONSTANTS["SYSVAR_BOOTDEV"], staged.bootdev)
    if staged.latch:
        ram[CONSTANTS["FLOPPY_WP_LATCH"]] = LATCH_SET
    machine = hdv_boot.machine._replace(ram=bytes(ram), label=f"{hdv_boot.machine.label}; {STAGED_BOOT_LABEL}")
    sector = executable_boot_sector() if staged.executable else None
    return hdv_boot._replace(machine=machine, writable=staged.executable, boot_sector=sector)


@functools.cache
def b4_arrival(disk, entry):
    """THE ROM'S B4 LAUNCH on `disk`, stopped at its first arrival at `entry`: the `Arrival` — B4's machine there, the carry
    the launch hands it, GPIP's other bits the mid-boot's, `disk` in drive A:."""
    start = boot_launch.start_of(boot_launch.SliceOf(boot_launch.LAUNCH, disk))
    image = boot_launch.disk(disk).image
    launch, _elsewhere = boot_launch.run(start, image, entry, ())
    machine = boot_launch.machine_of(launch, start)
    returns_to = struct.unpack_from(">I", machine.ram, machine.registers["isp"])[0] & boot.BUS
    return Arrival(machine, boot_launch.carry_of(launch), returns_to, None, boot_launch.gpip_at_the_mid_boot(),
                   disk=bytes(image))


def _laid_boot_sector(fields):
    sector = bytearray(boot_launch.disk(boot_launch.BLANK).image[:SECTOR_BYTES])
    for at, value in fields.items():
        if at in BYTE_FIELDS:
            sector[at] = value
        else:
            struct.pack_into("<H", sector, at, value)
    return bytes(sector)


def _staged_b4(base, ram):
    return base.machine._replace(ram=bytes(ram), label=f"{base.machine.label}; {STAGED_B4_LABEL}")


def _lay_critical_handler(ram, second):
    handler = critical_handler(second)
    ram[CRITICAL_HANDLER_AT:CRITICAL_HANDLER_AT + len(handler)] = handler
    struct.pack_into(">I", ram, CONSTANTS["SYSVAR_ETV_CRITIC"], CRITICAL_HANDLER_AT)


# DRIVE B:'S WRITE-PROTECT LATCH AND SEEN BYTE ($9f9, $9fb), which every B4 staged arrival inherits from the mid-boot
# capture: the VBL's `sne` of whichever drive it last sampled — noise to the capture's MASK (`midboot_snapshot.MASK`, its
# FLOPPY_VBL_FIELDS), $00 in one capture and $ff in the next (KIT-2's gate, 2026-12-14: $ff set B:'s seen byte, Mediach
# answered MAYBE, and the media-delay row's checkmedia read B: itself — one call where two are pinned). The user's
# rulings, 2026-12-14: R-KIT2-1 — the staged rows that depend on them LAY THEM CLEAR by value, a labelled staging:
# Rwabs's (the media-delay row's lower calls) and Getbpb's (its drive-B: row's own cycles, the latch copied at
# $fc1156) — the two kinds a flip moved, of the 54 rows (`test_boot_floppy_upper`'s guard; Mediach's moved none);
# R-KIT2-3 — that guard re-runs each B4 staged row with them flipped (`flipped=True`, under its stagings) and holds its
# answer, its lower calls and its own cycles.
DRIVE_B_NUMBER = 1
DRIVE_B_VBL_BYTES = (CONSTANTS["FLOPPY_WP_LATCH"] + DRIVE_B_NUMBER, CONSTANTS["FLOPPY_WP_SEEN"] + DRIVE_B_NUMBER)
LATCH_CLEAR = 0x00                      # the VBL's `sne` of a drive it saw writable (or never sampled)


def lay_drive_b_vbl_clear(ram):
    """R-KIT2-1: drive B:'s two VBL bytes laid clear, the value every pinned row was measured on."""
    for at in DRIVE_B_VBL_BYTES:
        ram[at] = LATCH_CLEAR


def _flip_drive_b_vbl(ram):
    """Each of drive B:'s two VBL bytes to the other value the VBL's `sne` stores."""
    for at in DRIVE_B_VBL_BYTES:
        ram[at] = LATCH_SET if ram[at] == LATCH_CLEAR else LATCH_CLEAR


def _lay_clock(ram, drive, clock):
    """`_hz_200` laid `clock` ticks past `drive`'s stamp."""
    stamp = struct.unpack_from(">I", ram, CONSTANTS["FLOPPY_LAST_ACCESS"] + drive * boot.LONG_BYTES)[0]
    struct.pack_into(">I", ram, addrs.SYSVAR_HZ_200, (stamp + clock) & 0xffffffff)


def staged_getbpb_arrival(staged, flipped=False):
    """Getbpb STAGED (R-UD-7): its B4 log-in arrival on the blank disk, what `staged` names laid (`flipped`: R-KIT2-3's)."""
    base = b4_arrival(boot_launch.BLANK, GETBPB)
    ram = bytearray(base.machine.ram)
    if flipped:
        _flip_drive_b_vbl(ram)
    lay_drive_b_vbl_clear(ram)          # (R-KIT2-1, as Rwabs's: before the row's own stagings)
    if staged.drive is not None:
        struct.pack_into(">H", ram, base.machine.registers["isp"] + boot.LONG_BYTES, staged.drive)
    if staged.latch:
        ram[CONSTANTS["FLOPPY_WP_LATCH"]] = LATCH_SET
    if staged.handler is not None:
        _lay_critical_handler(ram, staged.handler)
    returns_to = struct.unpack_from(">I", ram, ZERO_DIVIDE_VECTOR)[0] & boot.BUS if staged.trap else base.returns_to
    sector = _laid_boot_sector(staged.fields) if staged.fields else None
    return base._replace(machine=_staged_b4(base, ram), returns_to=returns_to, writable=sector is not None,
                         boot_sector=sector)


def staged_mediach_arrival(staged, flipped=False):
    """Mediach STAGED (R-UD-7): its first B4 arrival, what `staged` names laid for the drive it asks about (`flipped`:
    R-KIT2-3's)."""
    base = b4_arrival(boot_launch.BLANK, MEDIACH)
    ram, sp = bytearray(base.machine.ram), base.machine.registers["isp"]
    if flipped:
        _flip_drive_b_vbl(ram)
    if staged.drive is not None:
        struct.pack_into(">H", ram, sp + boot.LONG_BYTES, staged.drive)
    drive = struct.unpack_from(">h", ram, sp + boot.LONG_BYTES)[0]
    if staged.mode is not None:
        ram[CONSTANTS["FLOPPY_MEDIA_MODE"] + drive] = staged.mode
    if staged.seen:
        ram[CONSTANTS["FLOPPY_WP_SEEN"] + drive] = LATCH_SET
    if staged.clock is not None:
        _lay_clock(ram, drive, staged.clock)
    return base._replace(machine=_staged_b4(base, ram))


# Rwabs's arguments where they stand past the return, as its frame reads them (`RWABS_*`: off A6, the return under them)
RWABS_ARGUMENT_FROM_SP = -boot.LONG_BYTES


def _rwabs_argument_at(sp, name):
    return sp + CONSTANTS[name] + RWABS_ARGUMENT_FROM_SP


def staged_rwabs_arrival(staged, flipped=False):
    """Rwabs STAGED (R-UD-7): its first B4 arrival (GEMDOS's first read of the blank disk), what `staged` names laid
    (`flipped`: R-KIT2-3's)."""
    base = b4_arrival(boot_launch.BLANK, RWABS)
    ram, sp = bytearray(base.machine.ram), base.machine.registers["isp"]
    if flipped:
        _flip_drive_b_vbl(ram)
    lay_drive_b_vbl_clear(ram)          # (R-KIT2-1: before the row's own stagings, so a latch a row lays still wins)
    for field, name in (("flag", "RWABS_FLAG"), ("count", "RWABS_COUNT"), ("drive", "RWABS_DRIVE"), ("record", "RWABS_RECORD")):
        if getattr(staged, field) is not None:
            struct.pack_into(">H", ram, _rwabs_argument_at(sp, name), getattr(staged, field))
    buffer = struct.unpack_from(">I", ram, _rwabs_argument_at(sp, "RWABS_BUFFER"))[0]
    for laid, value in ((staged.null, 0), (staged.band, STAGED_RWABS_BAND), (staged.odd, buffer + 1)):
        if laid:
            struct.pack_into(">I", ram, _rwabs_argument_at(sp, "RWABS_BUFFER"), value)
    if staged.fverify is not None:
        struct.pack_into(">H", ram, CONSTANTS["SYSVAR_FVERIFY"], staged.fverify)
    if staged.nflops is not None:
        struct.pack_into(">H", ram, CONSTANTS["SYSVAR_NFLOPS"], staged.nflops)
    if staged.no_delay:
        struct.pack_into(">I", ram, CONSTANTS["FLOPPY_MEDIA_DELAY"], 0)
    drive = struct.unpack_from(">h", ram, _rwabs_argument_at(sp, "RWABS_DRIVE"))[0]
    if staged.mode is not None:
        ram[CONSTANTS["FLOPPY_MEDIA_MODE"] + drive] = staged.mode
    if staged.latch:
        ram[CONSTANTS["FLOPPY_WP_LATCH"] + drive] = LATCH_SET
    if staged.clock is not None:
        _lay_clock(ram, drive, staged.clock)
    if staged.handler is not None:
        _lay_critical_handler(ram, staged.handler)
    sector = None
    if staged.serial is not None:
        sector = bytearray(boot_launch.disk(boot_launch.BLANK).image[:SECTOR_BYTES])
        sector[addrs.BOOT_SERIAL_AT + staged.serial] ^= ANOTHER_SERIAL_BITS
        sector = bytes(sector)
    writes = staged.flag is not None and staged.flag & RWABS_WRITE
    return base._replace(machine=_staged_b4(base, ram), writable=sector is not None or bool(writes), boot_sector=sector)


def entry_of(name):
    """The ROM entry `name`'s call enters — read off its row, running nothing (the tier-3 table names its rows by it)."""
    spec = ALL_ARRIVALS[name]
    if isinstance(spec, (Staged, StagedFormat, UpperCall, StagedBoot, B4Call, StagedGetbpb, StagedMediach, StagedRwabs)):
        return spec.entry
    return FLOPRD if spec[2] == B6_FLOPRD_INDEX else PROBE


def is_upper(name):
    return entry_of(name) in UPPER_PORTED


@functools.cache
def arrival_of(name):
    """`name`'s arrival: a call B6's run makes (`Arrival`), or a staged one."""
    spec = ALL_ARRIVALS[name]
    if isinstance(spec, (Staged, StagedFormat)):
        return staged_arrival(spec)
    if isinstance(spec, StagedBoot):
        return staged_boot_arrival(spec)
    if isinstance(spec, B4Call):
        return b4_arrival(spec.disk, spec.entry)
    if isinstance(spec, StagedGetbpb):
        return staged_getbpb_arrival(spec)
    if isinstance(spec, StagedMediach):
        return staged_mediach_arrival(spec)
    if isinstance(spec, StagedRwabs):
        return staged_rwabs_arrival(spec)
    if isinstance(spec, UpperCall):
        return b6_calls(spec.boot, spec.drive_arm, (spec.entry,))[0][0]
    machine, drive_arm, index = spec
    return b6_calls(machine, drive_arm)[index][0]


# THE B4 STAGED ROWS, by kind: the rows whose machine is a capture's (the mid-boot's), so R-KIT2-3's guard runs them
B4_STAGED = {StagedGetbpb: staged_getbpb_arrival, StagedMediach: staged_mediach_arrival, StagedRwabs: staged_rwabs_arrival}


def b4_staged_names():
    """Every row staged on B4's machine, in the table's order."""
    return tuple(name for name, spec in ALL_ARRIVALS.items() if type(spec) in B4_STAGED)


def flipped_arrival_of(name):
    """R-KIT2-3: `name`'s staged arrival with drive B:'s two VBL bytes flipped under its stagings."""
    spec = ALL_ARRIVALS[name]
    return B4_STAGED[type(spec)](spec, flipped=True)


# ---- THE LOWER DRIVER'S ARRIVALS INSIDE AN UPPER CALL (R-UD-1's new held surface) ------------------------------------------
LowerArrival = namedtuple("LowerArrival", "entry sp saved")
LowerArrival.__doc__ = """One call of the lower driver an upper call makes: the `entry`, the SP it arrives with (where its
frames land) and the caller's registers it SAVES at $a28 (`saved`: D3-D7 / A3-A6, as they stand at the entry)."""
SAVED_REGISTERS = ("d3", "d4", "d5", "d6", "d7", "a3", "a4", "a5", "a6")


def lower_arrivals(arrival, laid=None, entries=tuple(LOWER_PORTED)):
    """EVERY LOWER DRIVER CALL `arrival`'s upper call makes, in order (`LowerArrival`s) — read off a run of its own, stopped
    at each lower entry (or each of `entries`) and run on through it (beside the priced run: a resumed stop counts its
    step-off again)."""
    bays, carry, standing, found = _bays(arrival), arrival.carry, arrival.machine, []
    while True:
        done = boot.run(standing, {arrival.returns_to, *entries}, budget=boot_late.TIMEOUT_ARM_INSNS, laid=laid,
                        psg_seed={addrs.PSG_PORT_A: carry.port_a}, hw_seed={addrs.MFP_GPIP: arrival.gpip},
                        fdc=boot.Fdc(*bays, carry.chip))
        carry = boot_late.carried(done, carry)
        if done.stop == arrival.returns_to:
            return tuple(found)
        registers = done.machine.registers
        found.append(LowerArrival(done.stop, registers["isp"], tuple(registers[name] for name in SAVED_REGISTERS)))
        returns_to = struct.unpack_from(">I", done.machine.ram, registers["isp"])[0] & boot.BUS
        through = boot.run(done.machine, {returns_to}, budget=boot_late.TIMEOUT_ARM_INSNS, laid=laid,
                           psg_seed={addrs.PSG_PORT_A: carry.port_a}, hw_seed={addrs.MFP_GPIP: arrival.gpip},
                           fdc=boot.Fdc(*bays, carry.chip))
        standing, carry = through.machine, boot_late.carried(through, carry)


Shore = namedtuple("Shore", "slice own images upper lower helpers tail", defaults=(None, None, None, 0))
Shore.__doc__ = """One shore's call: its `Slice`, its OWN cycles (the whole call's: R-UD-6), the disks it left; for an upper
call, the cycles of the UPPER driver alone (`upper`, the column R-UD-6 bars) and the lower driver's arrivals (`lower`);
`helpers`: {ROM entry: cycles} in each BX1c helper (the ROM's text, or ours), and ours `tail`: the cycles in our critical
call's tail jump (R-BX1c-3)."""


def _cycles_in(spans):
    return sum(emu.prof_cycles(lo, hi) for lo, hi in spans)


def the_rom_s(name, arrival=None):
    """The ROM's own call at `name`'s arrival (or `arrival`, another of the row's: R-KIT2-3's): its own cycles every cycle
    in its driver text ours ports — since BX1c the critical-error call, the bounce and hdv_boot's thunk among it (the
    critical-error HANDLER they reach, the OS both run, in neither column)."""
    arrival = arrival_of(name) if arrival is None else arrival  # (made before the profile opens: no part of the call)
    emu.prof_enable(True)
    emu.prof_reset()
    try:
        called, images = _call(arrival)
        own, upper = _cycles_in(ROM_DRIVER_TEXT), _cycles_in(UPPER_DRIVER_TEXT)
        helpers = {entry: _cycles_in((span,)) for entry, span in HELPER_SPANS.items()}
    finally:
        emu.prof_enable(False)
    if not is_upper(name):
        return Shore(called, own, images, helpers=helpers)
    return Shore(called, own, images, upper, lower_arrivals(arrival), helpers)


def ours(name, code=None):
    """OUR call from the same machine, our driver laid (or `code` as its body), entered at the same ROM address — refused
    by name if it ran a cycle of the ROM's ported text; its own cycles every cycle in our spans."""
    arrival = arrival_of(name)
    laid = pieces(code)
    called, images = _call(arrival, laid=boot.overlays(*laid))
    ran = [f"[{lo:#x}, {hi:#x}) — {emu.prof_cycles(lo, hi)} cycles of it" for lo, hi in sorted({*NEVER_RUN, *ROM_TEXT_STILL_RUN})
           if emu.prof_cycles(lo, hi)]
    if ran:
        raise boot.Refused(f"{name}: our call executed the ROM's driver text {'; '.join(ran)}")
    own, upper = _cycles_in(our_spans(laid)), _cycles_in(upper_spans())
    helpers = {entry: _cycles_in((span,)) for entry, span in helper_extents().items()}
    tail = _cycles_in((critical_tail(),))
    if not is_upper(name):
        return Shore(called, own, images, helpers=helpers, tail=tail)
    return Shore(called, own, images, upper, lower_arrivals(arrival, boot.overlays(*laid)), helpers, tail)


# ---- WHAT IS HELD -------------------------------------------------------------------------------------------------------------
# A B4 call's own frames on GEMDOS's stack: how far under its entry SP each entry's reach (measured, every row's depth pinned
# exactly by `test_boot_floppy_upper.py`): Getbpb through Floprd — ours 4 under the ROM's on a read (the lower driver's deeper
# store, R-P5a-1), both as deep where a wait times out — Mediach its own frame alone (review RUD2a's RQ-3); and (UD3a)
# Rwabs through floprw where its wait times out (its read ours 4 under the ROM's, shallower); and since R-UD3b-1 through
# floprw's retry checkmedia's own Floprd (the media delay laid 0: both shores as deep).
B4_CALL_FRAMES = {GETBPB: 0x50, MEDIACH: 0x10, RWABS: 0x8c}
TRAP_FRAME_PC = boot.WORD_BYTES         # a 68000 trap's frame: the SR, then the PC it was taken at


def frames(entry_sp, entry=None):
    """The call's own dead frames: from the chain's floor (`boot_chain.FRAMES_APART_FROM`) to the SP it was entered at — a
    B6 call's; a B4 call's (`entry` named), on GEMDOS's stack under the floor, `B4_CALL_FRAMES[entry]` under its SP."""
    import boot_chain                   # (it imports this module)
    if entry_sp < boot_chain.FRAMES_APART_FROM:
        return entry_sp - B4_CALL_FRAMES[entry], entry_sp
    return boot_chain.FRAMES_APART_FROM, entry_sp


def stops_at_a_trap(name):
    spec = ALL_ARRIVALS[name]
    return isinstance(spec, StagedGetbpb) and spec.trap


def dead_spans(name, stop_sp):
    """What `differences` does not hold of the megabyte: the call's own dead frames — and, for a row that STOPS AT A TRAP,
    only those under the SP it stopped at, the frames above it live (review RUD2a's RQ-2), but the stacked PC: each
    shore's own code address (pinned by the tests)."""
    entry_sp = arrival_of(name).machine.registers["isp"]
    lo, hi = frames(entry_sp, entry_of(name))
    if not stops_at_a_trap(name):
        return ((lo, hi),)
    pc = stop_sp + TRAP_FRAME_PC
    return (lo, stop_sp), (pc, pc + boot.LONG_BYTES)


def _outside(ram, spans):
    for lo, hi in spans:
        ram = ram[:lo] + bytes(hi - lo) + ram[hi:]
    return ram


def _stored_outside(runs, spans):
    return {at for start, length in runs for at in range(start, start + length) if not any(lo <= at < hi for lo, hi in spans)}


def differences(name, rom, mine):
    """Every surface our call `mine` differs from the ROM's `rom` on, by name (none: held equal)."""
    found = slice_differences(rom.slice, mine.slice, dead_spans(name, rom.slice.machine.registers["isp"]))
    if rom.images != mine.images:
        found.append("images: the disks the two shores left differ")
    if rom.lower != mine.lower:
        found.append(f"lower arrivals: the ROM's {rom.lower}, ours {mine.lower}")
    return found


def slice_differences(one, other, spans):
    """Every surface of a call's `Slice` ours (`other`) differs from the ROM's (`one`) on, by name — the stop, every
    register, the megabyte and the addresses stored outside the call's dead frames `spans`, every ledger, the chip: the
    rules a call at its arrival is held by (the BX rows' too, R-BX1-6)."""
    found = []
    if other.stop != one.stop:
        found.append(f"stop: the ROM's {one.stop:#x}, ours {other.stop:#x}")
    theirs, yours = one.machine.registers, other.machine.registers
    registers = {register: (f"{theirs[register]:#x}", f"{yours[register]:#x}") for register in theirs
                 if theirs[register] != yours[register]}
    if registers:
        found.append(f"registers {registers} (the ROM's, ours)")
    rom_ram, our_ram = _outside(one.machine.ram, spans), _outside(other.machine.ram, spans)
    if rom_ram != our_ram:
        first = next(at for at, (a, b) in enumerate(zip(rom_ram, our_ram)) if a != b)
        found.append(f"ram, first at {first:#x}")
    if _stored_outside(one.stored, spans) != _stored_outside(other.stored, spans):
        apart = _stored_outside(one.stored, spans) ^ _stored_outside(other.stored, spans)
        found.append(f"stored: the addresses stored differ, first at {min(apart):#x}")
    for ledger in boot_late.LEDGERS:
        if getattr(one, ledger) != getattr(other, ledger):
            found.append(f"{ledger}: the ROM's and ours differ")
    if one.fdc_chip != other.fdc_chip:
        found.append("fdc_chip: the FDC/DMA chip the two shores left differs")
    return found


Priced = namedtuple("Priced", "the_rom_s ours own rest upper helpers tail", defaults=(None, None, 0))
Priced.__doc__ = """A call priced: the two `Slice`s, `own` (ours, the ROM's: the whole call, R-UD-6), the `rest` both run, and
for an upper call `upper` (ours, the ROM's): the UPPER DRIVER's own cycles, outside the lower driver's — the column the bar
holds too (R-UD-6); `helpers`: {ROM entry: (ours, the ROM's)} cycles in each BX1c helper, inside `own` (R-BX1c-4), and
`tail`: ours in the critical call's tail jump (R-BX1c-3)."""


def priced(name):
    """The call at `name`'s arrival PRICED: both shores run, every held surface equal (refused by name otherwise); each
    shore's own cycles — ours every cycle in our jump and our body, the ROM's every cycle in its lower driver — and THE
    REST, each call's other cycles (the critical-error handler the critical call reaches: the OS both run), held equal.
    With `ours` refused by name where it spent a cycle in the ROM's driver text, that is what keeps the slices' price in
    place honest (review RP4a's N6)."""
    rom, mine = the_rom_s(name), ours(name)
    found = differences(name, rom, mine)
    assert not found, f"{name}: ours differs from the ROM's — {'; '.join(found)}"
    rest = (mine.slice.cycles - mine.own, rom.slice.cycles - rom.own)
    assert rest[0] == rest[1], f"{name}: beside its own, ours spent {rest[0]} cycles, the ROM's {rest[1]}"
    upper = (mine.upper, rom.upper) if is_upper(name) else None
    helpers = {entry: (mine.helpers[entry], rom.helpers[entry]) for entry in HELPERS}
    return Priced(rom.slice, mine.slice, (mine.own, rom.own), rest[0], upper, helpers, mine.tail)
