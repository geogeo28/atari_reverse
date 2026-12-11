r"""BAND 6 WAVE 4, SLICE H: THE DEVICES (ruling W6-R9) — the floppy driver's six entries, drive B: and the printer, and
the chains of `aes_desk.py`'s block "band 6 wave 4, slice H" that walk them.

SINCE D4 P5c3 EVERY FLOPPY CASE IS THE ROM'S OWN DRIVER: Getbpb, Mediach, Rwabs (the desk's forced change and its
E_CHNG with it), Floprd, Flopwr and Flopfmt, each run IN PLACE from its entry to its return over a booted machine, and
below the ROM's lower driver THE KIT'S FDC MODEL, armed from the carry the machine holds (`aes_boot._run_through_the_model`,
the run `continued` and `served` make). Nothing answers at a driver's entry. Each case that returns holds the run's
surfaces: D0; the registers the driver keeps for its caller and its SR's system byte; the disk images the model's bays
leave; THE WHOLE RAM but the buffer a read or a format fills (which the case reads) and the battery's stack band,
against the RAM the call entered with — the lower driver's own variables `[$9f6, $a54)` with it, each derived from the
call's frame (`the_driver_left`, `rwabs_left`, `logged_in`), none masked; the FDC ledger (its commands and transfers
derived, the whole of it pinned measured); the chip (`chip_left`: what a transfer decides derived, the rest as it was
entered) and PSG port A. The latch pin holds two runs against each other, and the stand-in's Getbpb is pinned where
it differs from the ROM's (R-P5c3-2); drive B: with no disk is refused at its budget standing in the driver's wait
(R-P5c3-1). What no hardware here gives is still LABELLED (`Boot.devices`): a disk put in drive B:, a printer on line.
And the printer's driver is held to the ROM's own instructions where its run is the port's (its hold-off, the first
instruction of its port transaction).

Every machine is one the ROM booted, with no blob in it. SINCE D4 UD2b (ruling R-UD-8) EACH CASE OF A CALL OURS PORTS
RUNS ON BOTH SHORES — Getbpb's log-ins and its latch, drive B: with no disk, and the desk's forced change (its Mediach
and Getbpb ours, its Rwabs the ROM's over our lower driver) — our floppy driver laid in the machine for that one call
(`ours_own`) and every surface held as it is on the ROM's; a run of ours that reaches the AES's critical-error alert is
refused by name (the alert draws through the VDI, whose text ours lies over).
"""
import hashlib
import re
import struct

import pytest

from harness import BASE_IMAGE, addrs, emu, make_image

import st_build

import aes
import aes_boot
import aes_desk as desk
import aes_deskbind
import aes_deskdisk as dd
import aes_objects
import boot_floppy
import boot_late
import boot_launch
import case
import test_boot_floppy
import test_desk_disk as disk_cases
from aes_boot import Refused

WORD_BYTES, LONG_BYTES, BUS = aes.WORD_BYTES, aes.LONG_BYTES, aes_boot.BUS
A, B = aes_boot.DRIVE_A, aes_boot.DRIVE_B_DEVICE
SECTOR = st_build.SECTOR_BYTES
TRACK_SECTORS = st_build.SECTORS_PER_TRACK
BUFFER, STACK, SKEW = 0x60000, 0x6f000, 0x6e000     # free RAM of every machine the battery runs on (held: `free_ram_of`)
STACK_BELOW = 0x400                     # how deep a routine's own frames go under its stack pointer, at most
STACK_BAND = range(STACK - STACK_BELOW, STACK)    # the routine's own frames, under its return address (its frame is held:
#                                                   each case lays it before it copies the RAM it holds the run to)
RETURNED_TO = 0x6f800                   # the return address a ROM run is stopped at on arrival: never executed
ROM_RUN_INSNS = 200_000
SUPERVISOR_MASKED = aes_boot.SR_SUPERVISOR | addrs.SR_IPL_MASK
PORT_A_SIDE_0 = 1                       # `floppy.h`'s PORT_A_SELECT_BITS: bit 0 the side (high: side 0)...
PORT_A_DRIVE_A = 2                      # ...bits 1 and 2 drive A:'s and B:'s select (low: selected)
SR_SYSTEM_BYTE = 0xff00                 # the SR above its condition codes: trace, supervisor, the interrupt mask
FLOPWR, FLOPFMT = "Flopwr", "Flopfmt"
VIRGIN, VIRGIN_TWO_BYTES = boot_floppy.FORMAT_VIRGIN, boot_floppy.FORMAT_VIRGIN_TWO_BYTES   # the desk's word; one whose bytes differ


def rom_words(at, count):
    return struct.unpack_from(f">{count}H", BASE_IMAGE, at)


def free_ram_of(ram):
    assert not any(ram[BUFFER:RETURNED_TO + LONG_BYTES]), "the battery's buffer and stack are free RAM of this machine"
    return ram


def inf_memory(ram=None):
    memory = bytearray(BASE_IMAGE)
    memory[:aes_boot.RAM_BYTES] = free_ram_of(aes_boot.inf_preinit().ram if ram is None else ram)
    return memory


def standing(machine):
    """`(the machine's Boot, its megabyte under the ROM)`: what a ROM run in place begins from."""
    return machine.boot, inf_memory(machine.ram)


# ---- THE ROM'S OWN DRIVER, RUN IN PLACE THROUGH THE FDC MODEL --------------------------------------------------------------
DISK_VECTORS = {aes_boot.GETBPB: addrs.HDV_BPB, aes_boot.MEDIACH: addrs.HDV_MEDIACH, aes_boot.RWABS: addrs.HDV_RWABS}
XBIOS_FUNCTIONS = {aes_boot.FLOPRD: aes_boot.XBIOS_FLOPRD, FLOPWR: aes_boot.XBIOS_FLOPWR, FLOPFMT: aes_boot.XBIOS_FLOPFMT}
# the registers the lower driver's common entry saves for its caller and gives back (`movem.l d3-d7/a3-a6`, `$fc1c48`)
CALLER_S_REGISTERS = ("d3", "d4", "d5", "d6", "d7", "a3", "a4", "a5", "a6")


def entry_of(memory, function):
    """The routine the machine's own vectors (the three disk vectors) or XBIOS table name for `function`."""
    if function in DISK_VECTORS:
        return case.long_in(memory, DISK_VECTORS[function]) & BUS
    return aes_boot._xbios_entry(memory, XBIOS_FUNCTIONS[function])


def framed(memory, frame):
    """The dispatcher's `jsr` as it leaves a driver's routine: the return address at STACK, `frame` above it."""
    memory[STACK:STACK + LONG_BYTES + len(frame)] = struct.pack(">I", RETURNED_TO) + frame


def rom_s_own(boot, memory, function, frame, watched=None):
    """THE ROM'S OWN `function` run IN PLACE over `memory` from its entry to its return (stopped on arrival there),
    through the FDC model from THE CARRY `boot` holds — `boot`'s registers but the entry's PC, the supervisor's masked SR
    and the battery's stack: the `Boot` it left (`aes_boot._the_boot_it_left`): D0 in its registers, the disks as the
    model's bays hold them, the FDC ledger, the chip and port A (`aes_boot.floppy_left`), its devices' labels — and THE
    CARRY a next call begins from (each case's chain hands it on, as `continued` does). `watched`: `{PC: (a name, a
    reader)}` the run is watched at (`ours_own`'s refusal)."""
    framed(memory, frame)
    registers = {**boot.registers, "pc": entry_of(memory, function), "sr": SUPERVISOR_MASKED, "a7": STACK, "isp": STACK}
    made = aes_boot._run_through_the_model(boot, memory, registers, ROM_RUN_INSNS, RETURNED_TO, None, watched or {},
                                           f"the ROM's own {function}")
    aes_boot.rom_bench.vet_the_run_just_made(f"the ROM's own {function}, run in place")
    return aes_boot._the_boot_it_left(boot, memory, made)


# ---- OUR SHORE (ruling R-UD-8, D4 UD2b) -------------------------------------------------------------------------------------
THE_ROM_S, OURS = "the ROM's", "ours"
SHORES = (THE_ROM_S, OURS)
OUR_UPPER_FUNCTIONS = (aes_boot.GETBPB, aes_boot.MEDIACH, aes_boot.RWABS)  # the battery's calls ours ports (UD2, UD3a)
# ...and the ROM's text each still runs legitimately: our Rwabs calls the ROM's floprw, which reads a verified write back
# through the ROM's getiword (until UD3b)
STILL_THE_ROM_S = {aes_boot.RWABS: (boot_floppy.GETIWORD,)}
THE_ALERT_REFUSED = "the call reached the AES's critical-error alert"
CRITICAL_CALL = struct.Struct(">Ihh")   # at crit_err's entry: the return address, then its `(error.w, drive.w)`


def _arriving_at_the_alert(memory, sp):
    returns_to, error, drive = CRITICAL_CALL.unpack_from(memory, sp)
    raise Refused(f"{THE_ALERT_REFUSED} (crit_err, etv_critic's), returning to {returns_to & BUS:#x} with error {error}, "
                  f"drive {drive}: it draws through the VDI, whose text ours lies over")


def watching_the_alert(memory):
    """`{crit_err's entry: ...}` (etv_critic's target): a run that arrives there REFUSED BY NAME, on arrival."""
    return {case.long_in(memory, FLOPPY["SYSVAR_ETV_CRITIC"]) & BUS: (THE_ALERT_REFUSED, _arriving_at_the_alert)}


def ours_own(boot, memory, function, frame):
    """OUR SHORE: `function` run as `rom_s_own` runs it, OUR FLOPPY DRIVER LAID in the machine for this one call
    (`boot_floppy.pieces`: the body over the VDI's text, a jump at each entry ours ports) — the RAM it left back in
    `memory`. REFUSED BY NAME where it reached the AES's critical-error alert, at crit_err's entry (`watching_the_alert`),
    and — that refusal or none — where it ran the ROM's text ours ports (`boot_floppy.NEVER_RUN`; for a call of an entry
    ours ports, the ROM's text ours still runs elsewhere too, but what `STILL_THE_ROM_S` names: our Rwabs's floprw, the
    ROM's, runs its getiword)."""
    image = bytearray(memory)
    for piece in boot_floppy.pieces():
        image[piece.at:piece.at + len(piece.code)] = piece.code
    still_run = set(boot_floppy.ROM_TEXT_STILL_RUN) - set(STILL_THE_ROM_S.get(function, ()))
    never = {*boot_floppy.NEVER_RUN, *(still_run if function in OUR_UPPER_FUNCTIONS else ())}
    stopped, left = None, None
    emu.prof_enable(True)
    emu.prof_reset()
    try:
        try:
            left = rom_s_own(boot, image, function, frame, watching_the_alert(image))
        except Refused as refused:
            stopped = refused
        finally:
            memory[:aes_boot.RAM_BYTES] = image[:aes_boot.RAM_BYTES]
        ran = [f"[{lo:#x}, {hi:#x})" for lo, hi in sorted(never) if emu.prof_cycles(lo, hi)]
    finally:
        emu.prof_enable(False)
    if ran:
        raise Refused(f"our {function} executed the ROM's driver text {', '.join(ran)}") from stopped
    if stopped is not None:
        raise stopped
    return left


def ours_held_to_the_rom_s(boot, memory, function, frame):
    """OUR SHORE HELD TO THE ROM'S ACTUAL RUN TOO (review RUD2b's NIT-3): the ROM's own call made first over a copy of
    `memory`, then ours over `memory` — the whole register file they leave EQUAL, the megabyte outside the stack's band
    (ours stores deeper there: R-P5a-1) and the floppy's surfaces (the disks, the ledger, the chip, port A); the cycles
    apart (the price, not a surface)."""
    the_rom_s_memory = bytearray(memory)
    the_rom_s = rom_s_own(boot, the_rom_s_memory, function, frame)
    ours = ours_own(boot, memory, function, frame)
    assert ours.registers == the_rom_s.registers, (function, ours.registers, the_rom_s.registers)
    assert outside(memory) == outside(the_rom_s_memory), function
    assert aes_boot.floppy_left(ours) == aes_boot.floppy_left(the_rom_s), function
    return ours


SHORE_RUNS = {THE_ROM_S: rom_s_own, OURS: ours_held_to_the_rom_s}


def d0_of(left):
    return left.registers["d0"]


def returned_to_its_caller(left, entered):
    """THE REGISTERS A CALLER KEEPS: the routine returned (stopped on arrival at its return, the return address
    popped), the caller's D3-D7 / A3-A6 and USP as it entered, and its SR's system byte — supervisor, interrupts masked —
    as it was entered (the condition codes are the routine's last test's)."""
    assert left.registers["pc"] == RETURNED_TO and left.registers["isp"] == STACK + LONG_BYTES
    assert all(left.registers[name] == entered.registers[name] for name in (*CALLER_S_REGISTERS, "usp"))
    assert left.registers["sr"] & SR_SYSTEM_BYTE == SUPERVISOR_MASKED


# ---- THE FDC LEDGER'S COMMANDS AND TRANSFERS, as each case's frame asks them --------------------------------------------
FLOPPY = boot_floppy.CONSTANTS
STEP_RATE = FLOPPY["WD1772_STEP_RATE_MASK"]     # the records' seek rate (`seekrate`: every capture's), or'd into a seek
SEEK_VERIFY, SEEK = FLOPPY["WD1772_SEEK_VERIFY"] | STEP_RATE, FLOPPY["WD1772_SEEK"] | STEP_RATE
READ_SECTOR, WRITE_SECTOR, WRITE_TRACK = FLOPPY["WD1772_READ_SECTOR"], FLOPPY["WD1772_WRITE_SECTOR"], FLOPPY["WD1772_WRITE_TRACK"]
TRANSFERS = ("command", "dma_in", "dma_out")
TRACK_WRITTEN = test_boot_floppy.TRACK_BYTES    # what the model's write-track takes of the buffer: one track's (`fdc.h`)


def transfers(left):
    """The FDC ledger's commands and DMA transfers, in order (its status reads and GPIP polls aside)."""
    return [entry for entry in left.fdc_events if entry[0] in TRANSFERS]


LEDGER_DIGEST_HEX = 12


def ledger_of(left):
    """THE WHOLE FDC LEDGER, held exact in one pin: `(how many entries, a digest of them all)` — its status reads and
    GPIP polls with the commands and transfers `transfers` reads (each case's are measured off the ROM's run)."""
    entries = tuple(tuple(entry) for entry in left.fdc_events)
    return len(entries), hashlib.sha256(repr(entries).encode()).hexdigest()[:LEDGER_DIGEST_HEX]


def on(device, side):
    """A ledger command's `b`: the drive and the side it ran on."""
    return device << aes_boot.LEDGER_DRIVE_SHIFT | side


def sectors_moved(command, direction, device, side, buffer, count):
    """The lower driver's transfer of `count` sectors of one side of one track: the seek (verified), each sector's
    command and its DMA, then the seek it ends with."""
    each = [step for nth in range(count) for step in (("command", command, on(device, side)),
                                                       (direction, buffer + nth * SECTOR, SECTOR))]
    return [("command", SEEK_VERIFY, on(device, side)), *each, ("command", SEEK, on(device, side))]


def port_a_selecting(port_a, device, side):
    """PSG port A as the driver leaves it, selecting `device` on `side`: its select bits (the side bit high for side 0,
    the drive's own bit low, the other drive's high) under the bits it keeps."""
    drive_bits = FLOPPY["PORT_A_SELECT_BITS"] & ~PORT_A_SIDE_0 & ~(PORT_A_DRIVE_A << device)
    return port_a & FLOPPY["PORT_A_KEPT_BITS"] | drive_bits | (0 if side else PORT_A_SIDE_0)


def medium_at(track, side, sector):
    """Where (track, side, sector) lies in an image: the medium's own order — 80 tracks of two sides of nine."""
    return ((track * st_build.HEADS + side) * TRACK_SECTORS + sector - 1) * SECTOR


def outside(memory, *spans):
    """The megabyte less the stack's band and `spans`: what a case holds byte for byte."""
    ram = bytearray(memory[:aes_boot.RAM_BYTES])
    for lo, hi in ((STACK_BAND.start, STACK_BAND.stop), *spans):
        ram[lo:hi] = bytes(hi - lo)
    return bytes(ram)


# ---- WHAT A TRANSFER LEAVES IN THE LOWER DRIVER'S OWN VARIABLES (`[$9f6, $a54)`) AND IN THE CHIP, from its frame -------------------
# its two error words (`$a24` the default, `$a26` the current), by the routine the call last entered:
READ_ERRORS = (FLOPPY["FLOPPY_READ_ERROR"], FLOPPY["FLOPPY_GENERAL_ERROR"])   # Floprd's -11 (`$fc1786`), each pass's -1 (`$fc1798`)
WRITE_ERRORS = (FLOPPY["FLOPPY_WRITE_ERROR"],) * 2    # Flopwr's -10 (`$fc185c`), each pass's -1 (`$fc1884`) put back by its status's
#                                                       decode, clean: the default (`$fc18cc` -> `$fc184e`)
VERIFY_ERRORS = (FLOPPY["FLOPPY_READ_ERROR"],) * 2    # the verify's body: -11 the default (`$fc1afe`), its reads' decode the same
DRIVE_RECORD_BYTES = LONG_BYTES                       # the driver's records of the drives (`$a4c`, `$a50`): a track word, a rate word
FULL_LONG = 0xffffffff


def put(image, at, value, size=WORD_BYTES):
    image[at:at + size] = (value & ((1 << 8 * size) - 1)).to_bytes(size, "big")


def saved(registers):
    """The common entry's save area (`movem.l d3-d7/a3-a6,$a28`, `$fc1c48`) as it saves `registers`."""
    return b"".join(struct.pack(">I", registers[name] & FULL_LONG) for name in CALLER_S_REGISTERS)


def the_driver_left(image, device, track, side, sector, buffer, errors, save_area):
    """`image` — the RAM as the call was entered — with the lower driver's variables as a transfer of `device`'s `track`
    and `side` leaves them: the request the common entry stores (`$fc1c66..$fc1c8a`), each sector moved advancing its
    sector and its buffer and counting its count down to zero (`$fc17fa..$fc180c`: `sector` and `buffer` where the last
    left them), the retries reset to their two, the error words `errors`, the save area `save_area`, the drive's record
    at `track`, its last access stamped `_hz_200`. Every other byte of `[$9f6, $a54)` is held as it was entered."""
    for name, value in (("FLOPPY_RETRIES", FLOPPY["FLOPPY_RETRIES_EACH"]), ("FLOPPY_DRIVE", device), ("FLOPPY_TRACK", track),
                        ("FLOPPY_SIDE", side), ("FLOPPY_SECTOR", sector), ("FLOPPY_COUNT", 0),
                        *zip(("FLOPPY_DEFAULT_ERROR", "FLOPPY_ERROR"), errors)):
        put(image, FLOPPY[name], value)
    put(image, FLOPPY["FLOPPY_BUFFER"], buffer, LONG_BYTES)
    put(image, FLOPPY["FLOPPY_LAST_ACCESS"] + device * LONG_BYTES, case.long_in(image, addrs.SYSVAR_HZ_200), LONG_BYTES)
    put(image, FLOPPY["FLOPPY_RECORD_A"] + device * DRIVE_RECORD_BYTES + FLOPPY["FLOPPY_RECORD_TRACK"], track)
    image[FLOPPY["FLOPPY_SAVE_AREA"]:FLOPPY["FLOPPY_SAVE_AREA"] + len(save_area)] = save_area
    return image


# `fdc.h`'s `fdc_chip`, as the kit hands it (host order): the DMA address, its mode, the last FDC byte read, the four
# registers, the status, the lines, the DMA count, each drive's head, the reserved tail
CHIP = struct.Struct("<I2H13B3x")
CHIP_FIELDS = ("dma", "mode", "residue", "command", "track", "sector", "data", "status", "intrq", "busy_forever", "motor",
               "type1", "count", "dma_ok", "head_a", "head_b")
HEADS = ("head_a", "head_b")
TRACK_00 = FLOPPY["WD1772_STATUS_TRACK_00"]


def chip_left(entered_chip, device, track, last_sector, dma_end):
    """THE CHIP AS A TRANSFER LEAVES IT, from the chip the call entered with: the DMA address where the last transfer
    ended, the sector register the last sector moved, the track and data registers and the drive's head on `track` (the
    closing seek's target), the last byte read its status with TR00 live; the rest — the closing seek's command, the
    type I status, the lines, the other drive's head — as it was entered."""
    fields = dict(zip(CHIP_FIELDS, CHIP.unpack(entered_chip)))
    fields.update(dma=dma_end, track=track, sector=last_sector, data=track, residue=fields["status"] | (TRACK_00 if track == 0 else 0))
    fields[HEADS[device]] = track
    return CHIP.pack(*fields.values())


# ---- THE FORMATTER'S TWO ENTRIES, read off the machine's own XBIOS -------------------------------------------------------------------
# The operands the ROM's Flopfmt reads its frame by: its own four (`$fc1916`, `$fc1930..$fc1942`, off its SP as entered)
# and the shared prologue's, a `bsr` deeper (`$fc1c6c..$fc1c84`).
BSR_RETURN = LONG_BYTES
FLOPFMT_READS = {0xfc1916: (0x0caf, aes_boot.FLOPFMT_MAGIC_AT), 0xfc1930: (0x3b6f, aes_boot.FLOPFMT_SECTORS_AT),
                 0xfc1936: (0x3b6f, aes_boot.FLOPFMT_INTERLEAVE_AT), 0xfc193c: (0x3b6f, aes_boot.FLOPFMT_VIRGIN_AT),
                 0xfc1942: (0x2b6f, aes_boot.FLOPFMT_SKEW_AT)}
PROLOGUE_READS = {0xfc1c6c: (0x2b6f, aes_boot.FLOPFMT_BUFFER_AT), 0xfc1c72: (0x3b6f, aes_boot.FLOPFMT_DEVICE_AT),
                  0xfc1c7e: (0x3b6f, aes_boot.FLOPFMT_TRACK_AT), 0xfc1c84: (0x3b6f, aes_boot.FLOPFMT_SIDE_AT)}


def test_flopwr_and_flopfmt_are_the_rom_s_xbios_9_and_10_and_flopfmt_s_frame_the_one_the_rom_reads():
    """Flopwr and Flopfmt are the routines the machine's own XBIOS table names (the device model's four entries stay
    four, none of them); Flopfmt's frame is where the ROM's own instructions read it — the magic first, compared
    before the FDC is touched; Flopwr's is Floprd's (one prologue)."""
    memory = inf_memory()
    assert (entry_of(memory, FLOPWR), entry_of(memory, FLOPFMT)) == (FLOPPY["ROM_FLOPPY_FLOPWR"], FLOPPY["ROM_FLOPPY_FLOPFMT"])
    assert entry_of(memory, FLOPFMT) == aes_boot.FLOPFMT_MAGIC_CHECK_AT
    entries = aes_boot.Floppy(memory, aes_boot.inf_disk_of()).entries
    assert len(entries) == 4 and not {entry_of(memory, FLOPWR), entry_of(memory, FLOPFMT)} & set(entries)
    assert struct.unpack_from(">I", BASE_IMAGE, aes_boot.FLOPFMT_MAGIC_CHECK_AT + WORD_BYTES)[0] == aes_boot.FLOPFMT_MAGIC
    for at, (opcode, offset) in FLOPFMT_READS.items():
        displacement_at = at + WORD_BYTES + (LONG_BYTES if opcode == 0x0caf else 0)
        assert (rom_words(at, 1)[0], rom_words(displacement_at, 1)[0]) == (opcode, offset)
    for at, (opcode, offset) in PROLOGUE_READS.items():
        assert rom_words(at, 2) == (opcode, offset + BSR_RETURN)


def test_flopfmt_and_flopwr_mark_the_drive_changed_where_the_rom_s_do():
    """FLOPFMT MARKS THE DRIVE CHANGED before it formats (`moveq #2,d0; bsr` the mode store), and FLOPWR where its
    write begins at the boot sector (`sector - 1 | track | side` zero); the mode store is the driver's modes plus the
    device — the byte `aes_boot.driver_mode` reads off Rwabs. (Their runs below hold the mark made.)"""
    memory = inf_memory()
    assert rom_words(aes_boot.FLOPFMT_MARKS_THE_DRIVE_AT, 3) == (0x7002, 0x6100, aes_boot.THE_MODE_STORE - aes_boot.FLOPFMT_MARKS_THE_DRIVE_AT - 4)
    assert rom_words(aes_boot.FLOPWR_MARKS_THE_BOOT_SECTOR_AT, 11) == (
        0x302d, 0x0a0c, 0x5340, 0x806d, 0x0a0a, 0x806d, 0x0a0e, 0x6606, 0x7002, 0x6100, 0x0680)
    assert aes_boot.FLOPWR_MARKS_THE_BOOT_SECTOR_AT + 18 + WORD_BYTES + 0x0680 == aes_boot.THE_MODE_STORE
    assert rom_words(aes_boot.THE_MODE_STORE, 3) == (0x41f9, *struct.unpack(">2H", struct.pack(">I", aes_boot.driver_mode(memory) - A)))


def test_the_track_the_model_lays_is_the_rom_s_own_builder_s():
    """THE ROM'S TRACK BUILDER (`$fc198c`) run in the oracle to its first FDC access (`$fc1a54`), its globals as
    Flopfmt's prologue stores them: the buffer it leaves is `aes_boot.track_laid`'s, byte for byte — the desk's skew
    tables (its interleave table rotated) on two tracks, both sides. (`track_laid` is what the Flopfmt cases below
    hold the ROM's whole run to.)"""
    skews = ([1, 4, 7, 2, 5, 8, 3, 6, 9], [3, 6, 9, 1, 4, 7, 2, 5, 8])
    for track, side, order, virgin in ((0, 0, skews[0], VIRGIN), (79, 1, skews[1], VIRGIN), (40, 1, skews[0], VIRGIN_TWO_BYTES)):
        globals_ = {0xa12: struct.pack(">I", BUFFER), 0xa1c: struct.pack(">I", SKEW), 0xa16: struct.pack(">H", len(order)),
                    0xa18: struct.pack(">h", -1), 0xa1a: struct.pack(">H", virgin), 0xa0a: struct.pack(">H", track),
                    0xa0e: struct.pack(">H", side), SKEW: struct.pack(f">{len(order)}H", *order)}
        image = make_image({0: aes_boot.inf_preinit().ram, **globals_})
        final, _writes, _regs = emu.run(image, TRACK_BUILDER, {"a5": 0}, stop_pc=TRACK_BUILDER_FIRST_FDC_ACCESS)
        laid = aes_boot.track_laid(track, side, order, virgin)
        assert bytes(final[BUFFER:BUFFER + len(laid)]) == laid and not any(final[BUFFER + len(laid):BUFFER + len(laid) + SECTOR])


TRACK_BUILDER, TRACK_BUILDER_FIRST_FDC_ACCESS = 0xfc198c, 0xfc1a54
VERIFY_ADDS_A_SECTOR_AT, VERIFY_ENDS_THE_LIST_AT = 0xfc1b08, 0xfc1ba6


FLOPFMT_SKEW_TABLE = -1                 # Flopfmt's interleave when the skew table gives the sectors' order


def flopfmt_frame(track, side, order=tuple(range(1, 10)), virgin=VIRGIN, device=A):
    """Flopfmt's frame as the desk hands it: the buffer, the skew table, nine sectors, the skew table's interleave."""
    return struct.pack(">IIHHHHhIH", BUFFER, SKEW, device, len(order), track, side, FLOPFMT_SKEW_TABLE, aes_boot.FLOPFMT_MAGIC, virgin)


def formatted_by_the_rom(machine, track, side, order, virgin, device=A):
    """THE ROM'S OWN FLOPFMT of `track`'s `side` on `machine`, the skew table `order` laid at SKEW: `(the Boot it
    entered from, the RAM as it entered, the megabyte, the Boot it left)`."""
    boot, memory = standing(machine)
    memory[SKEW:SKEW + WORD_BYTES * len(order)] = struct.pack(f">{len(order)}H", *order)
    frame = flopfmt_frame(track, side, order, virgin, device)
    framed(memory, frame)
    entered_ram = bytearray(memory[:aes_boot.RAM_BYTES])
    return boot, entered_ram, memory, rom_s_own(boot, memory, FLOPFMT, frame)


def the_format_held(entered, entered_ram, memory, left, device, track, side, order, virgin):
    """THE RAM AND THE CHIP A FLOPFMT LEAVES: every byte outside the caller's buffer (the track it laid, which each case
    reads) as it was entered but the drive's mode CHANGED and the driver's variables — its request the track's, its
    format's words the frame's (`$fc1930..$fc1942`), its verify's sector count and buffer where the verify left them
    (`$fc1968`, `$fc196e`); the chip on the track, its DMA where the verify's last read into the buffer's second 512
    bytes ended."""
    expected = the_driver_left(entered_ram, device, track, side, len(order) + 1, BUFFER, VERIFY_ERRORS, saved(entered.registers))
    for name, value in (("FLOPPY_FORMAT_SPT", len(order)), ("FLOPPY_FORMAT_INTERLEAVE", FLOPFMT_SKEW_TABLE),
                        ("FLOPPY_FORMAT_VIRGIN", virgin)):
        put(expected, FLOPPY[name], value)
    put(expected, FLOPPY["FLOPPY_FORMAT_SKEW"], SKEW, LONG_BYTES)
    expected[aes_boot.driver_mode(memory) + device] = aes_boot.MEDIA_CHANGED
    track_buffer = (BUFFER, BUFFER + len(aes_boot.track_laid(track, side, order, virgin)))
    assert outside(memory, track_buffer) == outside(expected, track_buffer)
    assert left.fdc_chip == chip_left(entered.fdc_chip, device, track, len(order), BUFFER + aes_boot.VERIFY_READS_AT + SECTOR)


def the_track_formatted(disk, track, side, virgin):
    """`disk` with `track`'s `side` formatted: its nine sectors the virgin word over, nothing else."""
    at, formatted = medium_at(track, side, 1), bytearray(disk)
    formatted[at:at + TRACK_SECTORS * SECTOR] = aes_boot.virgin_sector(virgin) * TRACK_SECTORS
    return bytes(formatted)


def flopfmt_s_ledger(device, side):
    """THE ROM'S FLOPFMT'S TRANSFERS: the seek (unverified: the track is not yet written), the track written from the
    buffer, then its verify — each sector read back into the buffer's second 512 bytes (`$fc1b08`) — and the last seek."""
    verify = [step for _ in range(TRACK_SECTORS) for step in (("command", READ_SECTOR, on(device, side)),
                                                             ("dma_in", BUFFER + aes_boot.VERIFY_READS_AT, SECTOR))]
    return [("command", SEEK, on(device, side)), ("command", WRITE_TRACK, on(device, side)),
            ("dma_out", BUFFER, TRACK_WRITTEN), *verify, ("command", SEEK, on(device, side))]


FORMATTED_TRACK_LEDGER = (70, "ea7029c10430")         # the whole ledger of the format of drive A:'s track (measured)


def test_the_rom_s_flopfmt_formats_the_side_of_the_track_and_leaves_its_buffer_as_its_verify_does():
    """THE ROM'S OWN FLOPFMT through the FDC model, drive A: — the side's nine sectors the virgin word over (the rest
    of the disk as it was), the drive marked CHANGED, D0 0, and the caller's buffer the track it laid
    (`track_laid`) then its verify's (its reads into the buffer's second 512 bytes, `addi.l #512` at `$fc1b08`; the
    bad-sector list's end at the head, `clr.w (a2)` at `$fc1ba6`); the ledger the track written and read back, the
    rest of the RAM and the chip as `the_format_held` derives them. (The model's own refusals of a frame — a bad magic,
    an interleave, a track or a skew it does not lay — are gone with it: the bad magic is the ROM's own, run in
    `test_boot_floppy.BAD_MAGIC_ROWS`, ruling R-P4-1.)"""
    assert rom_words(VERIFY_ADDS_A_SECTOR_AT, 4) == (0x06ad, 0x0000, aes_boot.VERIFY_READS_AT, 0x0a12)
    assert rom_words(VERIFY_ENDS_THE_LIST_AT, 1) == (0x4252,)
    order = (2, 4, 6, 8, 1, 3, 5, 7, 9)
    entered, entered_ram, memory, left = formatted_by_the_rom(aes_boot.inf_machine(), 5, 1, order, VIRGIN)
    assert d0_of(left) == 0 and left.disk == the_track_formatted(entered.disk, 5, 1, VIRGIN) and left.drive_b is None
    assert memory[aes_boot.driver_mode(memory)] == aes_boot.MEDIA_CHANGED and left.devices == ()
    the_format_held(entered, entered_ram, memory, left, A, 5, 1, order, VIRGIN)
    laid = aes_boot.track_laid(5, 1, order, VIRGIN)
    buffer = bytes(memory[BUFFER:BUFFER + len(laid)])
    assert buffer[:WORD_BYTES] == aes_boot.BAD_SECTORS_END and buffer[WORD_BYTES:SECTOR] == laid[WORD_BYTES:SECTOR]
    assert buffer[SECTOR:2 * SECTOR] == aes_boot.virgin_sector(VIRGIN) and buffer[2 * SECTOR:] == laid[2 * SECTOR:]
    assert transfers(left) == flopfmt_s_ledger(A, 1) and aes_boot.written_out(left.fdc_events) == [(BUFFER, TRACK_WRITTEN)]
    assert ledger_of(left) == FORMATTED_TRACK_LEDGER and left.port_a == port_a_selecting(entered.port_a, A, 1)
    returned_to_its_caller(left, entered)


FLOPWR_CHAIN = (  # ((sector, track, side, count), marks, the whole ledger (measured)): in order, each from the last's carry
    ((3, 7, 1, 2), False, (20, "94ac6967f95d")),
    ((1, 7, 1, 1), False, (15, "1222b1cb8d16")),
    # (sector 1 of track 0's SECOND side — the disk copy writes it before the boot sector: no boot sector, no mark)
    ((1, 0, 1, 1), False, (15, "d61155810535")),
    ((1, 0, 0, 1), True, (15, "cd9826fa7ca9")))


def floprd_frame(buffer, device, sector, track, side, count):
    return struct.pack(">IIHHHHH", buffer, 0, device, sector, track, side, count)


def test_the_rom_s_flopwr_writes_the_sectors_and_only_a_boot_sector_write_marks_the_drive():
    """THE ROM'S OWN FLOPWR through the FDC model, four calls in a chain (the carry handed on): each writes its
    sectors of the buffer at their place on the medium and nothing else (the disk image exact), answers 0, and only the
    write that begins at the boot sector marks the drive CHANGED; the ledger each sector's write, the chip and port A
    where the call left them, and the rest of the RAM — the buffer it wrote from with it — as it was entered but the
    driver's variables (`the_driver_left`) and that mark."""
    entered, memory = standing(aes_boot.inf_machine())
    data = bytes(range(256)) * 4
    memory[BUFFER:BUFFER + len(data)] = data
    disk = bytearray(entered.disk)
    for (sector, track, side, count), marks, ledger in FLOPWR_CHAIN:
        frame = floprd_frame(BUFFER, A, sector, track, side, count)
        framed(memory, frame)
        expected = the_driver_left(bytearray(memory[:aes_boot.RAM_BYTES]), A, track, side, sector + count, BUFFER + count * SECTOR,
                                   WRITE_ERRORS, saved(entered.registers))
        if marks:
            expected[aes_boot.driver_mode(memory)] = aes_boot.MEDIA_CHANGED
        left = rom_s_own(entered, memory, FLOPWR, frame)
        at = medium_at(track, side, sector)
        disk[at:at + count * SECTOR] = data[:count * SECTOR]
        assert d0_of(left) == 0 and left.disk == disk and outside(memory) == outside(expected)
        assert (memory[aes_boot.driver_mode(memory)] == aes_boot.MEDIA_CHANGED) is marks
        assert transfers(left) == sectors_moved(WRITE_SECTOR, "dma_out", A, side, BUFFER, count) and ledger_of(left) == ledger
        assert left.fdc_chip == chip_left(entered.fdc_chip, A, track, sector + count - 1, BUFFER + count * SECTOR)
        assert left.port_a == port_a_selecting(entered.port_a, A, side)
        returned_to_its_caller(left, entered)
        entered = left


def test_a_format_of_drive_b_formats_and_marks_drive_b_alone():
    """THE FRAME'S DEVICE DECIDES (no chain formats B: — the desk's Format is A:'s): the ROM's Flopfmt of drive 1 on
    the machine with a disk in drive B: formats the model's bay B and marks B: CHANGED, drive A:'s disk and mode as
    they were; the class is drive B:'s staging, and port A selects drive B:."""
    machine = desk.MACHINES[desk.DISK_IN_B]()
    order = tuple(range(1, TRACK_SECTORS + 1))
    mode_of_a = machine.ram[aes_boot.driver_mode(machine.image())]
    entered, entered_ram, memory, left = formatted_by_the_rom(machine, 3, 0, order, VIRGIN_TWO_BYTES, device=B)
    assert d0_of(left) == 0 and left.drive_b == the_track_formatted(entered.drive_b, 3, 0, VIRGIN_TWO_BYTES) and left.disk == entered.disk
    assert memory[aes_boot.driver_mode(memory)] == mode_of_a != aes_boot.MEDIA_CHANGED
    assert memory[aes_boot.driver_mode(memory) + B] == aes_boot.MEDIA_CHANGED
    assert left.devices == (aes_boot.DRIVE_B,) and transfers(left) == flopfmt_s_ledger(B, 0)
    assert ledger_of(left) == (70, "aae918c9921f")      # (measured)
    assert left.port_a == port_a_selecting(entered.port_a, B, 0)
    the_format_held(entered, entered_ram, memory, left, B, 3, 0, order, VIRGIN_TWO_BYTES)
    returned_to_its_caller(left, entered)


# ---- THE VERIFY OF A WRITE: what the ROM's Rwabs's Flopver leaves in the driver's buffer -------------------------------------------
# `$fc1426..$fc1448`: `tst.w _fverify; beq` past; the write's frame pushed again with the buffer `$16da`; `jsr` Flopver.
FLOPVER, FLOPVER_CALLS_ITS_BODY_AT = 0xfc1ae2, 0xfc1af8       # (its prologue, then `bsr.s` the body)
RWABS_VERIFIES = (0x4a79, 0x0000, aes_boot.SYSVAR_FVERIFY, 0x6736, 0x3e83, 0x3f05, 0x3f06, 0x3f04, 0x3f2e, 0x0010, 0x42a7,
                  0x2f3c, 0x0000, aes_boot.RWABS_VERIFY_BUFFER, 0x4eb9, *struct.unpack(">2H", struct.pack(">I", FLOPVER)))
FLOPVER_S_BODY = 0xfc1afe               # Flopfmt's verify too: its sectors read at the buffer + 512, the list's zero at the head
BSR_S_TO_THE_BODY = 0x6104
NOT_LAID = 0x77


def _the_format_case():
    """unit N's case of the desk's FORMAT — drive A: formatted single-sided, its alert answered, EXIT — read off its own
    battery (`test_desk_disk.CASES`): the run in place whose BIOS calls are the format's own."""
    return next(each for each in disk_cases.CASES if each.name == dd.FORMAT and each.wake == disk_cases.FORMAT_ALERT_EXIT
                and not each.why and not each.laid)


def single_sided_at(record):
    """Where a single-sided disk's `record` lies on the medium: its first side (the drive's record: a cylinder a track)."""
    track, sector = divmod(record, TRACK_SECTORS)
    return medium_at(track, 0, sector + 1)


# ---- WHAT THE ROM'S RWABS LEAVES: its map pass by pass (`$fc1340..$fc1500`), the driver's variables as its last pass's call -------
RWABS_A6_BELOW = 34     # A6 in Rwabs's transfer loop, under the battery's stack: its caller's link and D5-D7 (`$fc12b6`), the
                        # ten bytes of frame it pushes, the `bsr`, its own link (`$fc1340`)
HIGH_WORD = 0xffff0000
READ, WRITE, VERIFIED = "read", "write", "verified"
RWABS_ERRORS = {READ: READ_ERRORS, WRITE: WRITE_ERRORS, VERIFIED: VERIFY_ERRORS}


def rwabs_s_passes(memory, device, record, count):
    """THE ROM'S RWABS'S MAP of `count` records from `record` through the drive's record's geometry (`$fc1394..$fc13dc`:
    `divs` by its sectors a cylinder, the remainder past a track's sectors the second side): one call into the driver a
    pass, each one side of one track — `(track, side, first sector, sectors, the remainder in the cylinder)`."""
    record_at = aes_boot.driver_record(memory) + device * aes_boot.FLOPPY_BPB_RECORD_BYTES + aes_boot.FLOPPY_RECORD_GEOMETRY
    _tracks, _sides, cylinder_sectors, track_sectors, _hidden = aes_boot.RECORD_GEOMETRY.unpack_from(memory, record_at)
    passes = []
    while count:
        track, within = divmod(record, cylinder_sectors)
        side = int(within >= track_sectors)
        first = within - side * track_sectors
        moved = min(track_sectors - first, count)
        passes.append((track, side, first + 1, moved, within))
        record, count = record + moved, count - moved
    return passes


def rwabs_s_registers(entered, memory, device, passes, transfer):
    """The registers Rwabs's loop holds at its last call into the driver — what the common entry saves: D3 the pass's
    sectors (a word), D4 its track and first sector, D5 its side (`clr.w` for side 0), D6 the `divs`'s remainder and
    quotient, D7 the last call's answer (0) — or, at the first call, the device word Rwabs loaded (`$fc12be`) —, A5 the
    drive's record, A6 its frame; A3 and A4 the caller's."""
    track, side, first, moved, within = passes[-1]
    registers = entered.registers
    the_first_call = len(passes) == 1 and transfer != VERIFIED
    return saved({**registers, "d3": registers["d3"] & HIGH_WORD | moved, "d4": track << 16 | first,
                  "d5": 1 if side else registers["d5"] & HIGH_WORD, "d6": within << 16 | track,
                  "d7": (registers["d7"] & HIGH_WORD | device) if the_first_call else 0,
                  "a5": aes_boot.driver_record(memory) + device * aes_boot.FLOPPY_BPB_RECORD_BYTES, "a6": STACK - RWABS_A6_BELOW})


def rwabs_left(entered, memory, device, record, count, transfer, last_written=None):
    """THE RAM AS THE ROM'S RWABS OF `count` RECORDS FROM `record` LEAVES IT, from `memory` as it is entered — every byte
    but the caller's buffer (each case reads it) as it was, but the driver's variables as its last pass's call leaves
    them (`the_driver_left`), and, where the write is VERIFIED, the driver's buffer as Flopver's body leaves it: the
    bad-sector list's end at its head, the last record written read back into its second 512 bytes."""
    passes = rwabs_s_passes(memory, device, record, count)
    track, side, first, moved, _within = passes[-1]
    buffer = aes_boot.RWABS_VERIFY_BUFFER if transfer == VERIFIED else BUFFER + count * SECTOR
    expected = the_driver_left(bytearray(memory[:aes_boot.RAM_BYTES]), device, track, side, first + moved, buffer,
                               RWABS_ERRORS[transfer], rwabs_s_registers(entered, memory, device, passes, transfer))
    if transfer == VERIFIED:
        at = aes_boot.RWABS_VERIFY_BUFFER
        expected[at:at + WORD_BYTES] = aes_boot.BAD_SECTORS_END
        expected[at + aes_boot.VERIFY_READS_AT:at + aes_boot.VERIFY_READS_AT + SECTOR] = last_written
    return expected


def rwabs_chip(entered_chip, memory, device, record, count, transfer):
    """THE CHIP AS THE ROM'S RWABS LEAVES IT (`chip_left`), off its map's last pass: the head on that pass's track, the
    sector register its last sector, the DMA past the caller's buffer — or, the write VERIFIED, past the verify's read
    into the driver's buffer's second 512 bytes."""
    track, _side, first, moved, _within = rwabs_s_passes(memory, device, record, count)[-1]
    verify_end = aes_boot.RWABS_VERIFY_BUFFER + aes_boot.VERIFY_READS_AT + SECTOR
    dma_end = verify_end if transfer == VERIFIED else BUFFER + count * SECTOR
    return chip_left(entered_chip, device, track, first + moved - 1, dma_end)


@pytest.mark.parametrize("shore", SHORES)
def test_a_verified_rwabs_write_leaves_the_driver_s_buffer_as_the_rom_s_verify_leaves_it(shore):
    """THE ROM'S RWABS VERIFIES EACH WRITE WHERE `_fverify` IS SET (`$fc1426`) — Flopver of the sectors just written,
    into the driver's buffer `$16da`, whose body is Flopfmt's verify's (`$fc1afe`: each sector read into the buffer's
    second 512 bytes, the bad-sector list's zero at its head). Over the format's own three flag-3 writes (their counts
    and records read off the ROM's own run of it in place — `aes_deskdisk.floppy_in_place`'s BIOS calls), run on the
    machine File > Format left: each record written where the single-sided disk's map puts it, D0 0, and THE LAST
    RECORD WRITTEN read back at `$18da`, the zero word at `$16da` — each sector's write, then each one's read-back, in the
    ledger; with `_fverify` clear, no read-back and nothing at `$16da`. Every other byte of the RAM as `rwabs_left`
    derives it."""
    assert rom_words(aes_boot.RWABS_VERIFY_AT, len(RWABS_VERIFIES)) == RWABS_VERIFIES
    assert rom_words(FLOPVER_CALLS_ITS_BODY_AT, 1) == (BSR_S_TO_THE_BODY,)
    assert FLOPVER_CALLS_ITS_BODY_AT + WORD_BYTES + (BSR_S_TO_THE_BODY & aes.BYTE_MASK) == FLOPVER_S_BODY
    assert FLOPVER_S_BODY < VERIFY_ADDS_A_SECTOR_AT < VERIFY_ENDS_THE_LIST_AT
    rwabs = [call.words[1:] for call in disk_cases.floppy_calls(_the_format_case()).bios if call.words[0] == dd.RWABS_FN]
    writes = [(count, record) for flag, _buffer_high, _buffer_low, count, record, _device in rwabs
              if flag == aes_boot.RWABS_NO_MEDIA_CHECK + aes_boot.RWABS_WRITE]
    assert writes == [(7, 11), (5, 1), (5, 6)]
    ledgers = iter(((97, "4994b9d8559d"), (45, "4b45653356cf"), (75, "8864b69616f5"), (35, "50377eb4b0dc"),
                    (95, "8ca3d4f79b07"), (45, "5bb4dd52c4d6")))     # each write's, verified then not (measured)
    verify = slice(aes_boot.RWABS_VERIFY_BUFFER, aes_boot.RWABS_VERIFY_BUFFER + 2 * SECTOR)
    for count, record in writes:
        for fverify in (True, False):
            entered, memory = standing(desk.walked(desk.FORMATTED).machine)
            assert case.word_in(memory, aes_boot.SYSVAR_FVERIFY)
            if not fverify:
                memory[aes_boot.SYSVAR_FVERIFY:aes_boot.SYSVAR_FVERIFY + WORD_BYTES] = bytes(WORD_BYTES)
            data = [bytes((nth + 1,)) * SECTOR for nth in range(count)]
            memory[BUFFER:BUFFER + count * SECTOR] = b"".join(data)
            memory[verify] = bytes((NOT_LAID,)) * (2 * SECTOR)
            frame = struct.pack(">HIHHH", aes_boot.RWABS_NO_MEDIA_CHECK + aes_boot.RWABS_WRITE, BUFFER, count, record, A)
            framed(memory, frame)
            expected = rwabs_left(entered, memory, A, record, count, VERIFIED if fverify else WRITE, data[-1])
            left = SHORE_RUNS[shore](entered, memory, aes_boot.RWABS, frame)
            disk = bytearray(entered.disk)
            for nth, at in enumerate(single_sided_at(each) for each in range(record, record + count)):
                disk[at:at + SECTOR] = data[nth]
            assert d0_of(left) == 0 and left.disk == bytes(disk) and outside(memory) == outside(expected)
            assert aes_boot.written_out(left.fdc_events) == [(BUFFER + nth * SECTOR, SECTOR) for nth in range(count)]
            assert ledger_of(left) == next(ledgers)
            assert left.fdc_chip == rwabs_chip(entered.fdc_chip, memory, A, record, count, VERIFIED if fverify else WRITE)
            read_back = [entry for entry in transfers(left) if entry[0] == "dma_in"]
            if fverify:
                assert bytes(memory[verify]) == aes_boot.BAD_SECTORS_END + bytes((NOT_LAID,)) * (SECTOR - WORD_BYTES) + data[-1]
                assert read_back == [("dma_in", aes_boot.RWABS_VERIFY_BUFFER + aes_boot.VERIFY_READS_AT, SECTOR)] * count
            else:
                assert bytes(memory[verify]) == bytes((NOT_LAID,)) * (2 * SECTOR) and read_back == []
            returned_to_its_caller(left, entered)


# ---- THE DISK FORMATTED: what the ROM's format wrote through its own Flopfmt, Flopwr and Rwabs -----------------------------------------
FAT_HEAD = bytes((0xf7, 0xff, 0xff, 0x00))     # `$fedd14`, `$fedd18`: the FAT's first two words, the rest cleared
VOLUME_LABEL_ATTRIBUTE_AT = 11                 # `$fedcb2`: `move.w #8,10(a4)` — the root's first entry a volume label


def single_sided_records(disk, first, count):
    """`count` records from `first` of a single-sided disk, off the medium's first side (`single_sided_at`)."""
    return b"".join(disk[single_sided_at(each):][:SECTOR] for each in range(first, first + count))


def test_the_disk_formatted_single_sided_is_a_new_boot_sector_two_empty_fats_an_empty_root_and_virgin_data():
    """THE FORMAT'S DISK, read back through the BPB its new boot sector gives: the two FATs alike — the media word, then
    nothing allocated —, the root empty but its first entry (the volume label's attribute), every data record the
    virgin word over; and the medium's second side, which a single-sided format never touches, the disk's as it was."""
    disk, before = desk.walked(desk.FORMATTED).machine.boot.disk, aes_boot.inf_disk_of()
    _sector_bytes, cluster_records, _cluster_bytes, root_records, fat_records, second_fat, data, clusters, _flags = (
        aes_boot.BPB_WORDS.unpack(aes_boot.bpb_of(disk)))
    first_fat, other_fat = (single_sided_records(disk, at, fat_records) for at in (second_fat - fat_records, second_fat))
    assert first_fat == other_fat == FAT_HEAD + bytes(fat_records * SECTOR - len(FAT_HEAD))
    root = single_sided_records(disk, second_fat + fat_records, root_records)
    assert root[VOLUME_LABEL_ATTRIBUTE_AT] == st_build.ATTR_VOLUME_LABEL and not any(root[st_build.DIR_ENTRY_BYTES:])
    assert single_sided_records(disk, data, clusters * cluster_records) == aes_boot.virgin_sector(VIRGIN) * (clusters * cluster_records)
    side_1 = [((track * st_build.HEADS + 1) * st_build.SECTORS_PER_TRACK * SECTOR) for track in range(st_build.TRACKS)]
    track_bytes = st_build.SECTORS_PER_TRACK * SECTOR
    assert all(disk[at:at + track_bytes] == before[at:at + track_bytes] for at in side_1)


# ---- GETBPB, MEDIACH AND RWABS: the ROM's own, through the FDC model -------------------------------------------------------------------
def a_disk_in_b(disk):
    return aes_boot.with_a_disk_in_drive_b(aes_boot.inf_machine(), disk)


BOOT_SECTOR_READ = {A: (16, "9c675a07c0d2"), B: (16, "9608172db813")}  # the boot sector's read's whole ledger, of each drive (measured)
GETBPB_CASES = {  # which: (the machine, the drive)
    "drive B:'s first log-in, a blank disk": (desk.MACHINES[desk.DISK_IN_B], B),
    "drive B:'s first log-in, a disk formatted single-sided": (lambda: a_disk_in_b(desk.walked(desk.FORMATTED).machine.boot.disk), B),
    "drive A:'s own disk, read again": (aes_boot.inf_machine, A)}
BOOT_SECTOR = 1                         # the first sector of track 0's first side
GETBPB_A6_BELOW = LONG_BYTES            # A6 in Getbpb, under the battery's stack: its own link (`$fc0fca`)


def disk_in(boot, device):
    return boot.drive_b if device == B else boot.disk


def logged_in(entered, memory, device):
    """`memory` as the ROM's Getbpb of `device` leaves it, from the Boot it `entered` from: the drive's record its
    disk's BPB, geometry and serial (`aes_boot.record_spans`), the boot sector in the driver's buffer, the mode
    UNCHANGED, and the driver's variables as its Floprd of the boot sector leaves them (`the_driver_left`) — the
    registers that call saves Getbpb's: the caller's but A4 and A5 the drive's record (`$fc0fe0..$fc0ff0`) and A6 its
    frame."""
    disk = disk_in(entered, device)
    record, buffer = aes_boot.driver_record(memory) + device * aes_boot.FLOPPY_BPB_RECORD_BYTES, aes_boot.driver_boot_sector(memory)
    expected = bytearray(memory[:aes_boot.RAM_BYTES])
    for at, data in aes_boot.record_spans(disk):
        expected[record + at:record + at + len(data)] = data
    expected[buffer:buffer + SECTOR] = disk[:SECTOR]
    expected[aes_boot.driver_mode(memory) + device] = aes_boot.MEDIA_UNCHANGED
    getbpb_s = {**entered.registers, "a4": record, "a5": record, "a6": STACK - GETBPB_A6_BELOW}
    return the_driver_left(expected, device, 0, 0, BOOT_SECTOR + 1, buffer + SECTOR, READ_ERRORS, saved(getbpb_s))


def logged_in_chip(entered_chip, memory, device):
    """The chip as Getbpb's read of the boot sector leaves it (`chip_left`): on track 0, its DMA past the driver's buffer."""
    return chip_left(entered_chip, device, 0, BOOT_SECTOR, aes_boot.driver_boot_sector(memory) + SECTOR)


@pytest.mark.parametrize("shore", SHORES)
@pytest.mark.parametrize("which", GETBPB_CASES)
def test_getbpb_logs_the_disk_in_drive_in_on_each_shore(which, shore):
    """GETBPB, THE ROM'S AND OURS (R-UD-8), through the FDC model: it reads the boot sector into its buffer and answers the drive's
    record, which it rewrites off that sector — drive B:'s first log-in, of a blank disk and of one formatted
    single-sided, and drive A:'s own disk read again (its record already the disk's) — and every other byte of the RAM
    as `logged_in` derives it, the driver's own variables with them; the ledger one sector read at the driver's buffer,
    the disk untouched."""
    made, device = GETBPB_CASES[which]
    entered, memory = standing(made())
    frame = struct.pack(">H", device)
    framed(memory, frame)
    expected = logged_in(entered, memory, device)
    left = SHORE_RUNS[shore](entered, memory, aes_boot.GETBPB, frame)
    assert d0_of(left) == aes_boot.driver_record(memory) + device * aes_boot.FLOPPY_BPB_RECORD_BYTES
    assert outside(memory) == outside(expected)
    assert (left.disk, left.drive_b) == (entered.disk, entered.drive_b)
    assert transfers(left) == sectors_moved(READ_SECTOR, "dma_in", device, 0, aes_boot.driver_boot_sector(memory), 1)
    assert ledger_of(left) == BOOT_SECTOR_READ[device]
    assert left.fdc_chip == logged_in_chip(entered.fdc_chip, memory, device)
    assert left.port_a == port_a_selecting(entered.port_a, device, 0)
    assert left.devices == ((aes_boot.DRIVE_B,) if device == B else ())
    returned_to_its_caller(left, entered)


# THE WRITE-PROTECT LATCHES, A LABELLED STAGING: each drive's latch and the ROM's Getbpb's copy of it laid clear (one
# latch set where a test names its drive) — where they lie read out of Getbpb's own instructions
# (`aes_boot.driver_latches`: $9f8, $9fa).
WRITE_PROTECTED, NOT_PROTECTED = 0xff, 0x00     # a latch as the floppy's vertical-blank service leaves it (captures hold both)


def latch_bytes(memory, device):
    """`(the latch, its copy)` of drive `device`."""
    return tuple(at + device - A for at in aes_boot.driver_latches(memory))


def with_the_latches_staged(memory, latched_device=None):
    """STAGED: both drives' latches and copies clear, but drive `latched_device`'s latch set (its copy clear)."""
    for device in (A, B):
        latch_at, copy_at = latch_bytes(memory, device)
        memory[latch_at], memory[copy_at] = WRITE_PROTECTED if device == latched_device else NOT_PROTECTED, NOT_PROTECTED
    return memory


@pytest.mark.parametrize("shore", SHORES)
@pytest.mark.parametrize("device", (A, B), ids=("drive A:", "drive B:"))
def test_getbpb_copies_the_drive_s_write_protect_latch_and_leaves_its_mode_maybe_on_each_shore(device, shore):
    """THE LATCH COPIED (D4 P5c3: the Getbpb latch limit the user kept on 2026-10-29 RETIRED — no run answers Getbpb at
    its entry since D4 P5c2), on each shore (R-UD-8): with the drive's latch set, Getbpb — the ROM's own and ours — copies it beside it and leaves the
    drive's mode MAYBE; with it clear, the copy clear and the mode UNCHANGED — and THOSE are all the two runs differ in
    (the latch itself aside): the ledger, the chip and the registers the same."""
    made = desk.MACHINES[desk.DISK_IN_B] if device == B else aes_boot.inf_machine
    runs = []
    for latched_device in (device, None):
        entered, memory = standing(made())
        left = SHORE_RUNS[shore](entered, with_the_latches_staged(memory, latched_device), aes_boot.GETBPB, struct.pack(">H", device))
        runs.append((memory, left))
    (latched, latched_left), (clear, clear_left) = runs
    latch_at, copy_at = latch_bytes(latched, device)
    mode_at = aes_boot.driver_mode(latched) + device - A
    assert (latched[copy_at], latched[mode_at]) == (WRITE_PROTECTED, aes_boot.MEDIA_MAYBE)
    assert (clear[copy_at], clear[mode_at]) == (NOT_PROTECTED, aes_boot.MEDIA_UNCHANGED)
    assert {at for at in range(aes_boot.RAM_BYTES) if latched[at] != clear[at]} == {latch_at, copy_at, mode_at}
    assert d0_of(latched_left) == d0_of(clear_left) and latched_left.registers == clear_left.registers
    assert aes_boot.floppy_left(latched_left) == aes_boot.floppy_left(clear_left)


def test_the_stand_in_getbpb_differs_from_the_rom_s_on_a_latched_drive():
    """THE DIVERGENCE, PINNED BY NAME (ruling R-P5c3-2, 2026-12-09): `aes_boot.Floppy._getbpb` — the stand-in kept for
    its unit callers (w4's `Driver`, `test_aes_boot`'s floppy case, `test_aes_desk_ours`'s devices vet) — on drive A:
    with its write-protect latch set stores UNCHANGED and leaves the latch's copy clear, where the ROM's own Getbpb
    copies the latch and leaves the mode MAYBE; both answer the drive's record. (Moving those callers onto the ROM's
    driver is a later slice.)"""
    frame = struct.pack(">H", A)
    entered, memory = standing(aes_boot.inf_machine())
    with_the_latches_staged(memory, A)
    stand_in_s = bytearray(memory)
    framed(stand_in_s, frame)
    stand_in = aes_boot.Floppy(stand_in_s, entered.disk)
    answered, _returned_to = stand_in.served(entry_of(stand_in_s, aes_boot.GETBPB), STACK)
    left = rom_s_own(entered, memory, aes_boot.GETBPB, frame)
    _latch_at, copy_at = latch_bytes(memory, A)
    mode_at = aes_boot.driver_mode(memory)
    assert (stand_in_s[copy_at], stand_in_s[mode_at]) == (NOT_PROTECTED, aes_boot.MEDIA_UNCHANGED)
    assert (memory[copy_at], memory[mode_at]) == (WRITE_PROTECTED, aes_boot.MEDIA_MAYBE)
    assert answered == d0_of(left) == stand_in.record


def test_the_stand_in_rwabs_refuses_a_write_by_name():
    """THE STAND-IN'S RWABS ANSWERS READS ALONE (ruling R-P5c3-2: its write arm deleted, D4 P5c3): a write — with the
    media check or without — is refused by name, nothing written to its disk; a write runs the ROM's own driver."""
    entered, memory = standing(aes_boot.inf_machine())
    stand_in = aes_boot.Floppy(memory, entered.disk)
    for flag in (aes_boot.RWABS_WRITE, aes_boot.RWABS_NO_MEDIA_CHECK + aes_boot.RWABS_WRITE):
        framed(memory, struct.pack(">HIHHH", flag, BUFFER, 1, A_RECORD, A))
        with pytest.raises(Refused, match="the stand-in answers reads alone"):
            stand_in.served(entry_of(memory, aes_boot.RWABS), STACK)
    assert stand_in.disk == entered.disk and not stand_in.calls


@pytest.mark.parametrize("record, count, ledger", ((0, 1, (16, "2ceeb9a60ceb")), (8, 3, (38, "99f18be53f83")),
                                                  (17, 9, (74, "6185d325d986")), (700, 20, (150, "f1719e599656"))))
@pytest.mark.parametrize("shore", SHORES)
def test_rwabs_maps_a_single_sided_disk_s_records_onto_the_medium_s_first_side(record, count, ledger, shore):
    """A SINGLE-SIDED DISK lies on the medium's first side: Rwabs (the ROM's own; or ours, held to it: R-UD-8, UD3a) maps
    a record through the drive's record (its sectors a cylinder and a track, `$fc1394..$fc13b6`) — the reads across a
    track's end and past the first side's half — and lands those sectors in the buffer: D0 0, every command on side 0,
    the records the driver's DMA stores took (`aes_boot.records_read`) the map's, nothing written; every other byte of
    the RAM as `rwabs_left` derives it."""
    entered, memory = standing(desk.walked(desk.FORMATTED).machine)
    frame = struct.pack(">HIHHH", 0, BUFFER, count, record, A)
    framed(memory, frame)
    expected = rwabs_left(entered, memory, A, record, count, READ)
    left = SHORE_RUNS[shore](entered, memory, aes_boot.RWABS, frame)
    the_buffer = (BUFFER, BUFFER + count * SECTOR)
    assert outside(memory, the_buffer) == outside(expected, the_buffer)
    on_side_0 = [single_sided_at(each) for each in range(record, record + count)]
    assert d0_of(left) == 0 and bytes(memory[BUFFER:BUFFER + count * SECTOR]) == b"".join(entered.disk[at:at + SECTOR] for at in on_side_0)
    assert aes_boot.records_read(left.hardware_writes, left.fdc_events) == [at // SECTOR for at in on_side_0]
    assert {b for kind, _a, b in left.fdc_events if kind == "command"} == {on(A, 0)} and ledger_of(left) == ledger   # (measured)
    assert left.disk == entered.disk and aes_boot.written_out(left.fdc_events) == []
    assert left.fdc_chip == rwabs_chip(entered.fdc_chip, memory, A, record, count, READ)
    assert left.port_a == port_a_selecting(entered.port_a, A, 0)
    returned_to_its_caller(left, entered)


A_RECORD = 3                            # the record the forced change's transfers ask (the FAT's: any record of the disk)
NOT_READ, NOT_WRITTEN, WRITTEN = 0x3c, 0xa5, 0x5a     # the buffer's fill before each transfer of the chain: none is zero


@pytest.mark.parametrize("shore", SHORES)
def test_the_desk_s_forced_change_then_e_chng_unless_the_flag_asks_no_media_check_then_getbpb_ends_it(shore):
    """THE DESK'S PROTOCOL, CALL BY CALL, on each shore (R-UD-8: the ROM's own driver; or ours laid for each call — its
    Mediach, Getbpb and Rwabs ours, Rwabs's floprw the ROM's over our lower driver until UD3b), through the FDC model (each call from the carry
    the last one left). `Rwabs(0, NULL, 2, 0, A:)` transfers nothing and stores CHANGED in the driver's mode byte; Mediach then
    answers CHANGED; `$fc12f8` (`cmpi.w #2,8(a6); bge`): a lower flag, the drive CHANGED, answers E_CHNG and moves
    nothing — a read (flag 0: GEMDOS's first after the format: the buffer untouched) or a WRITE (flag 1: nothing
    reaches the disk) — and commands no FDC; a flag of 2 or more transfers whatever the mode (the format's FAT and
    root, flag 3), the mode left; Getbpb ENDS the change, and Mediach answers UNCHANGED. Each call holds the whole RAM
    as it entered it but what it `leaves`: the mode's store, the transfer's (`rwabs_left`), the log-in's (`logged_in`)."""
    assert rom_words(aes_boot.RWABS_NO_MEDIA_CHECK_AT, 4) == (0x0c6e, aes_boot.RWABS_NO_MEDIA_CHECK, 0x0008, 0x6c1c)
    entered, memory = standing(aes_boot.inf_machine())
    mode_at, disk, chip = aes_boot.driver_mode(memory), entered.disk, entered.fdc_chip
    verified = VERIFIED if case.word_in(memory, aes_boot.SYSVAR_FVERIFY) else WRITE
    written = bytes((WRITTEN,)) * SECTOR

    def called(function, frame, fill=None, leaves=None):
        nonlocal entered
        if fill is not None:
            memory[BUFFER:BUFFER + SECTOR] = bytes((fill,)) * SECTOR
        framed(memory, frame)
        expected = bytearray(memory[:aes_boot.RAM_BYTES]) if leaves is None else leaves()
        left = SHORE_RUNS[shore](entered, memory, function, frame)
        assert outside(memory) == outside(expected)
        returned_to_its_caller(left, entered)
        commanded, entered = aes_boot.fdc_commanded(left.fdc_events), left
        return d0_of(left), memory[mode_at], commanded

    def rwabs(flag, buffer, count):
        return struct.pack(">HIHHH", flag, buffer, count, A_RECORD if buffer else 0, A)

    def changed():
        ram = bytearray(memory[:aes_boot.RAM_BYTES])
        ram[mode_at] = aes_boot.MEDIA_CHANGED
        return ram

    def the_write_s():
        return rwabs_left(entered, memory, A, A_RECORD, 1, verified, written)

    def the_log_in_s():
        return logged_in(entered, memory, A)

    assert called(aes_boot.MEDIACH, struct.pack(">H", A)) == (aes_boot.MEDIA_UNCHANGED, aes_boot.MEDIA_UNCHANGED, False)
    assert called(aes_boot.RWABS, rwabs(0, 0, aes_boot.MEDIA_CHANGED), leaves=changed) == (0, aes_boot.MEDIA_CHANGED, False)
    assert entered.fdc_chip == chip, "no FDC: the chip as the machine held it"
    assert called(aes_boot.MEDIACH, struct.pack(">H", A)) == (aes_boot.MEDIA_CHANGED, aes_boot.MEDIA_CHANGED, False)
    assert called(aes_boot.RWABS, rwabs(0, BUFFER, 1), fill=NOT_READ) == (addrs.E_CHNG_LONG, aes_boot.MEDIA_CHANGED, False)
    assert called(aes_boot.RWABS, rwabs(aes_boot.RWABS_WRITE, BUFFER, 1), fill=NOT_WRITTEN) == (
        addrs.E_CHNG_LONG, aes_boot.MEDIA_CHANGED, False)
    assert entered.disk == disk
    flag_3 = aes_boot.RWABS_NO_MEDIA_CHECK + aes_boot.RWABS_WRITE
    unwritten_chip = entered.fdc_chip
    assert called(aes_boot.RWABS, rwabs(flag_3, BUFFER, 1), fill=WRITTEN, leaves=the_write_s) == (0, aes_boot.MEDIA_CHANGED, True)
    assert entered.fdc_chip == rwabs_chip(unwritten_chip, memory, A, A_RECORD, 1, verified)
    assert entered.disk == disk[:A_RECORD * SECTOR] + written + disk[(A_RECORD + 1) * SECTOR:]
    assert aes_boot.written_out(entered.fdc_events) == [(BUFFER, SECTOR)] and ledger_of(entered) == (31, "fb2177e05ebe")   # (measured)
    written_chip = entered.fdc_chip
    assert called(aes_boot.GETBPB, struct.pack(">H", A), leaves=the_log_in_s) == (
        aes_boot.driver_record(memory), aes_boot.MEDIA_UNCHANGED, True)
    assert called(aes_boot.MEDIACH, struct.pack(">H", A)) == (aes_boot.MEDIA_UNCHANGED, aes_boot.MEDIA_UNCHANGED, False)
    assert entered.fdc_chip == logged_in_chip(written_chip, memory, A) and not entered.fdc_events   # (Mediach: no FDC at all)


FLOPRD_CASES = {  # which: (the machine, (device, sector, track, side, count), the whole ledger (measured))
    "drive A:, seven sectors of track 1's second side": (aes_boot.inf_machine, (A, 3, 1, 1, 7), (52, "99a4a763e9cb")),
    "drive B:, its boot sector and the next": (desk.MACHINES[desk.DISK_IN_B], (B, 1, 0, 0, 2), (22, "1634eaf2c8db"))}


@pytest.mark.parametrize("which", FLOPRD_CASES)
def test_the_rom_s_floprd_reads_the_sectors_of_one_side_of_one_track(which):
    """THE ROM'S OWN FLOPRD through the FDC model: `count` sectors from (track, side, sector) of the drive's disk laid
    in the buffer, D0 0, each sector's read in the ledger, nothing written, the chip where the last read left it and
    every other byte of the RAM as it was entered but the driver's variables (`the_driver_left`) — and drive B:'s read
    is labelled with its staging (the disk put there)."""
    made, (device, sector, track, side, count), ledger = FLOPRD_CASES[which]
    entered, memory = standing(made())
    frame = floprd_frame(BUFFER, device, sector, track, side, count)
    framed(memory, frame)
    expected = the_driver_left(bytearray(memory[:aes_boot.RAM_BYTES]), device, track, side, sector + count, BUFFER + count * SECTOR,
                               READ_ERRORS, saved(entered.registers))
    left = rom_s_own(entered, memory, aes_boot.FLOPRD, frame)
    at, the_buffer = medium_at(track, side, sector), (BUFFER, BUFFER + count * SECTOR)
    assert d0_of(left) == 0 and bytes(memory[BUFFER:BUFFER + count * SECTOR]) == disk_in(entered, device)[at:at + count * SECTOR]
    assert outside(memory, the_buffer) == outside(expected, the_buffer)
    assert transfers(left) == sectors_moved(READ_SECTOR, "dma_in", device, side, BUFFER, count) and ledger_of(left) == ledger
    assert (left.disk, left.drive_b) == (entered.disk, entered.drive_b)
    assert left.fdc_chip == chip_left(entered.fdc_chip, device, track, sector + count - 1, BUFFER + count * SECTOR)
    assert left.port_a == port_a_selecting(entered.port_a, device, side)
    assert left.devices == ((aes_boot.DRIVE_B,) if device == B else ())
    returned_to_its_caller(left, entered)


# ---- DRIVE B: the ROM's own two-drive path -------------------------------------------------------------------------------------------
SYSVAR_NFLOPS = 0x4a6                   # word: how many floppy drives the BIOS counts (`$fc1ebe` compares it with 1)
ONE_DRIVE_SWAP = 0xfc1ebe


# the driver's wait for the drive (`$fc1dc0`/`$fc1dd4`: `move.l #$40000` / `#$60000,d7`), its loop `[$fc1dde, $fc1dec)`:
# `subq.l #1,d7; beq.s` the time-out (`$fc1df4`); `btst #5,$fffffa01; bne.s` round again
THE_DRIVE_S_WAIT, THE_DRIVE_S_WAIT_END = 0xfc1dde, 0xfc1dec
THE_DRIVE_S_WAIT_WORDS = (0x5387, 0x6712, 0x0839, 0x0005, 0xffff, 0xfa01, 0x66f2)
STANDS_AT = re.compile(rf"did not reach an idle within {ROM_RUN_INSNS} instructions: it stands at 0x(?P<pc>[0-9a-f]+) ")


@pytest.mark.parametrize("function, frame", ((aes_boot.GETBPB, struct.pack(">H", B)), (FLOPWR, floprd_frame(BUFFER, B, 1, 0, 0, 1))),
                         ids=("Getbpb", "Flopwr"))
def test_a_drive_b_holding_no_disk_never_answers_and_the_run_is_refused_at_its_budget(function, frame):
    """DRIVE B: OF A MACHINE MADE WITH NONE IN IT is the capture's bay — present, empty: the ROM's driver waits for
    the drive's index in a D7 countdown (`THE_DRIVE_S_WAIT_WORDS`) — some 1.57M instructions a wait, far past this
    run's budget (`ROM_RUN_INSNS`) — and the run is REFUSED BY NAME at that budget, STANDING INSIDE THAT LOOP, before the
    driver's own time-out (ruling R-P5c3-1, 2026-12-09: R-P5c2-2's budget refusal extended to these two calls). Run to
    completion, Flopwr answers E_SEEK (-6) after some 6.3M instructions and Getbpb goes on past its own: that run, and
    its time-out loop's GPIP polls, are DEFERRED to D3."""
    assert rom_words(THE_DRIVE_S_WAIT, len(THE_DRIVE_S_WAIT_WORDS)) == THE_DRIVE_S_WAIT_WORDS
    assert THE_DRIVE_S_WAIT + WORD_BYTES * len(THE_DRIVE_S_WAIT_WORDS) == THE_DRIVE_S_WAIT_END
    entered, memory = standing(aes_boot.inf_machine())
    with pytest.raises(Refused) as refused:
        rom_s_own(entered, memory, function, frame)
    stands = STANDS_AT.search(str(refused.value))
    assert stands and THE_DRIVE_S_WAIT <= int(stands["pc"], 16) < THE_DRIVE_S_WAIT_END, str(refused.value)


# OUR lower driver's wait for the drive (`type_one`), read off the product: `subq.l #1,d0; beq.s` the time-out, then the
# GPIP poll `btst #5,$fffa01.l; bne.s` round again — the ROM's own loop but D0 the countdown
OUR_WAIT_POLL = bytes.fromhex("0839000500fffa0166f2")
OUR_WAIT_COUNTDOWN_BYTES = 2 * WORD_BYTES       # the `subq` and the `beq` before the poll


def our_wait():
    product = boot_floppy.product()
    assert product.code.count(OUR_WAIT_POLL) == 1, "our lower driver waits for the drive in one loop"
    poll = product.base + product.code.index(OUR_WAIT_POLL)
    return poll - OUR_WAIT_COUNTDOWN_BYTES, poll + len(OUR_WAIT_POLL)


def test_our_getbpb_of_a_drive_b_holding_no_disk_is_refused_at_its_budget_inside_our_wait():
    """R-UD-8: drive B: with no disk on OUR shore is refused as the ROM's is (R-P5c3-1) — at the run's budget, standing
    inside OUR lower driver's wait for the drive's index."""
    entered, memory = standing(aes_boot.inf_machine())
    with pytest.raises(Refused) as refused:
        ours_own(entered, memory, aes_boot.GETBPB, struct.pack(">H", B))
    stands, (lo, hi) = STANDS_AT.search(str(refused.value)), our_wait()
    assert stands and lo <= int(stands["pc"], 16) < hi, str(refused.value)


# A ONE-DRIVE MACHINE, A LABELLED STAGING (ruling R-UD2b-1, 2026-12-10: "One-drive staging"): the INF machine with
# `_nflops` laid 1 — the driver's one-drive swap (`$fc1ebe`) then taken for drive B:, its "insert disk B" handed to the
# critical handler (`$fc1ed6`: `move.w #-17,-(sp)`; `$fc1eda`: `bsr $fc07e8`, which jumps through etv_critic).
ONE_DRIVE = 1
INSERT_DISK = -17
SWAP_S_CRITICAL_CALL = 0xfc1ed6
ROM_SWAP_RETURNS_TO = 0xfc1ede          # past the swap's `bsr $fc07e8`: where the ROM's critical call returns
JSR_ABSOLUTE_LONG = 0x4eb9


def _after_our_swap_s_critical_call():
    """The address after the `jsr ROM_FLOPPY_CRITICAL_CALL.l` of OUR one-drive swap (`floppy_single_drive_alert`, our
    Floprd's entry glue), read off the product: where crit_err returns to when OUR SWAP calls it."""
    product = boot_floppy.product()
    call = struct.pack(">HI", JSR_ABSOLUTE_LONG, FLOPPY["ROM_FLOPPY_CRITICAL_CALL"])
    at = product.code.index(call, product.symbols["floppy_single_drive_alert"] - product.base)
    return product.base + at + len(call)


def _the_rom_s_watched(boot, memory, function, frame):
    return rom_s_own(boot, memory, function, frame, watching_the_alert(memory))


ARRIVED = re.compile(rf"{re.escape(THE_ALERT_REFUSED)} .*returning to 0x(?P<to>[0-9a-f]+) with error (?P<error>-?\d+), "
                     r"drive (?P<drive>-?\d+)")


def with_one_floppy_counted(memory):
    """STAGED: the machine counts one floppy drive (`_nflops` 1)."""
    put(memory, SYSVAR_NFLOPS, ONE_DRIVE)
    return memory


def _arrival_at_the_alert(run):
    """`(where it returns to, the error, the drive)` crit_err is entered with by `run` of Getbpb of drive B: on the
    one-drive staging — the run refused there."""
    entered, memory = standing(aes_boot.inf_machine())
    with pytest.raises(Refused, match=re.escape(THE_ALERT_REFUSED)) as refused:
        run(entered, with_one_floppy_counted(memory), aes_boot.GETBPB, struct.pack(">H", B))
    arrived = ARRIVED.search(str(refused.value))
    assert arrived, str(refused.value)
    return int(arrived["to"], 16), int(arrived["error"]), int(arrived["drive"])


def test_a_one_drive_machine_s_getbpb_of_b_reaches_the_aes_alert_on_both_shores_and_ours_is_refused_there():
    """THE ALERT'S REFUSAL, ITS NEGATIVE (R-UD2b-1): on a machine staged with one floppy drive, Getbpb of drive B:
    takes the driver's one-drive swap, which hands crit_err "insert disk B" (-17) for drive 1 — the ROM's own run
    arrives there from its swap (`$fc1ede`), the alert the ROM's behaviour; OURS arrives from OUR Floprd's swap — past
    its own `jsr` of the critical call, exactly (review RUD2b's RQ-1: our Getbpb's own critical call enters crit_err
    with the same frame) — and is REFUSED there by name (the alert would draw through the VDI, whose text ours lies over)."""
    assert rom_words(SWAP_S_CRITICAL_CALL, 2) == (0x3f3c, INSERT_DISK & 0xffff)
    assert SWAP_S_CRITICAL_CALL + 2 * LONG_BYTES == ROM_SWAP_RETURNS_TO
    assert _arrival_at_the_alert(_the_rom_s_watched) == (ROM_SWAP_RETURNS_TO, INSERT_DISK, B)
    assert _arrival_at_the_alert(ours_own) == (_after_our_swap_s_critical_call(), INSERT_DISK, B)


def test_drive_b_is_the_rom_s_two_drive_path_and_a_disk_is_put_there_only_where_none_was_logged_in():
    """EVERY CAPTURE COUNTS TWO FLOPPIES, so the driver's one-drive swap (`$fc1ebe`: `cmpi.w #1,_nflops` — the
    "insert disk B" critical error) is not taken and drive 1 is a second drive. A disk is put in drive B: of a machine
    whose drive B: was never logged in (its record all zeros, as every capture's) — once."""
    assert rom_words(ONE_DRIVE_SWAP, 4) == (0x0c79, 0x0001, 0x0000, SYSVAR_NFLOPS)
    for capture in (aes_boot.preinit, aes_boot.accessory_preinit, aes_boot.inf_preinit, aes_boot.files_preinit):
        assert case.word_in(capture().ram, SYSVAR_NFLOPS) == 2
    with_b = desk.MACHINES[desk.DISK_IN_B]()
    assert with_b.boot.drive_b == aes_boot.blank_disk() and with_b.ram == aes_boot.inf_machine().ram
    with pytest.raises(Refused, match="holds one already, or was logged in"):
        aes_boot.with_a_disk_in_drive_b(with_b, aes_boot.blank_disk())
    copied = desk.walked(desk.COPIED).machine
    with pytest.raises(Refused, match="holds one already, or was logged in"):
        aes_boot.with_a_disk_in_drive_b(aes_boot.Machine(copied.boot._replace(drive_b=None)), aes_boot.blank_disk())


def test_drive_b_s_record_must_be_its_disk_s_once_logged_in_unless_the_driver_holds_it_changed():
    copied = desk.walked(desk.COPIED).machine
    memory = copied.image()
    aes_boot.Floppy(memory, copied.boot.disk, copied.boot.drive_b)       # (held CHANGED: the copy wrote its boot sector)
    assert memory[aes_boot.driver_mode(memory) + B] == aes_boot.MEDIA_CHANGED
    memory[aes_boot.driver_mode(memory) + B] = aes_boot.MEDIA_UNCHANGED
    with pytest.raises(Refused, match="drive B:'s record .* is not the disk in it"):
        aes_boot.Floppy(memory, copied.boot.disk, copied.boot.drive_b)


# ---- THE PRINTER ---------------------------------------------------------------------------------------------------------------------
HOLD_OFF_AT = 0xfc209a                  # the driver's hold-off: `_hz_200 - PRINTER_RETRY_AT`, `cmpi.l #1000`, `bcs` not ready


def test_the_printer_s_send_is_the_driver_s_port_transaction_and_its_busy_line_a_ready_printer_s():
    """THE PORT TRANSACTION the model answers begins where the ROM's driver has seen BUSY clear (`move.w sr,d3; ori.w
    #$700,sr`), reads the character where the driver does, and answers what the driver answers (sent); the GPIP a
    machine with a printer on line is served has BUSY clear and nothing else."""
    assert rom_words(aes_boot.PRINTER_SEND, 3) == (0x40c3, 0x007c, 0x0700)
    assert rom_words(0xfc20e4, 2) == (0x302f, aes_boot.PRINTER_CHARACTER_AT)
    assert rom_words(0xfc20f4, 2) == (0x70ff, 0x4e75) and addrs.PRINTER_SENT == aes.LONG_MASK
    gpip = aes_boot.THE_PRINTER_S_PORT["hw_seed"][addrs.MFP_GPIP]
    assert gpip == aes.BYTE_MASK ^ (1 << addrs.MFP_GPIP_PRINTER_BUSY_BIT) and set(aes_boot.THE_PRINTER_S_PORT) == {"hw_seed"}


def test_the_printer_is_not_ready_for_five_seconds_after_power_on_because_its_last_timeout_is_held_at_zero():
    """WHY THE ORACLE'S CPRNOUT ANSWERED "NOT READY": the driver's hold-off — a port that timed out less than five
    seconds ago is not tried — reads `_hz_200 - PRINTER_RETRY_AT`, and the long is 0 from power-on: on a machine up
    less than 1,000 ticks (the capture's, 563: no time passes in the model) the driver answers 0 WITHOUT POLLING THE
    PORT (no GPIP read) and stamps the time, so the alert's Retry fails again until five more seconds have passed."""
    assert rom_words(HOLD_OFF_AT, 8) == (0x242d, addrs.SYSVAR_HZ_200, 0x94ad, addrs.PRINTER_RETRY_AT, 0x0c82, 0x0000,
                                         addrs.PRINTER_RETRY_HOLDOFF_TICKS, 0x6518)
    alert = desk.walked("file: File > Open (the Show / Print / Cancel alert)").machine
    assert alert.long(addrs.PRINTER_RETRY_AT) == 0 and alert.long(addrs.SYSVAR_HZ_200) < addrs.PRINTER_RETRY_HOLDOFF_TICKS
    not_ready = desk.walked(desk.NOT_READY)
    assert not_ready.steps[-1].boot.hardware_reads == () and not_ready.machine.long(addrs.PRINTER_RETRY_AT) > 0
    again = desk.walked("file: the printer not ready, Retry (not ready again)").steps[-1].boot
    assert again.hardware_reads == () and not again.printed


ENGINE_CR_AT, ENGINE_LF_AT = 0xfed6b4, 0xfed6bc      # the engine's two last bytes, in `$fed632`'s print loop (read)
MOVE_W_TO_D5 = 0x3a3c                   # move.w #<word>,d5


def test_a_file_printed_is_its_bytes_each_a_poll_of_busy_and_the_engine_s_cr_lf():
    """THE LEDGER: the file's own bytes in order, then the engine's CR LF (`move.w #13,d5`, `move.w #10,d5`) — one
    GPIP read (BUSY clear) for each byte handed."""
    assert rom_words(ENGINE_CR_AT, 2) == (MOVE_W_TO_D5, addrs.CON_CR) and rom_words(ENGINE_LF_AT, 2) == (MOVE_W_TO_D5, addrs.CON_LF)
    boot = desk.walked("file: File > Open, five seconds, Print clicked (printed)").steps[-1].boot
    assert boot.printed == aes_boot.default_inf() + b"\r\n"
    # (D4 P5c2: through the FDC model every GPIP read is the model's — its ledger's polls; those that saw the FDC's line
    # not asserted, one a byte, the printer's BUSY polls, each served the printer's GPIP)
    assert boot.hardware_reads == () and aes_boot.gpip_polls_unasserted(boot.fdc_events) == len(boot.printed)
    unasserted = {byte for kind, byte, _count in boot.fdc_events if kind == "poll" and byte & boot_late.GPIP_INTRQ}
    assert unasserted == {aes_boot.THE_PRINTER_S_PORT["hw_seed"][addrs.MFP_GPIP]}


PRINTER_DRIVER = 0xfc2090               # the BIOS's Bconout of the parallel port: `$fc209a` its hold-off
PRINTER_PORT = 0                        # Bconout's device: the parallel port
A_BYTE_PAST_ASCII = 0xc4                # (DESKTOP.INF, the one file printed, is ASCII: no chain hands one)
UP_FOR = 0x10000                        # the ticks the machine has been up in the driver's runs below (any past the hold-off)
NOP = 0x4e71                            # at the driver's return: a served stop's answer lands there, and the run ends past it


def the_printer_driver_run(since_the_timeout, printer):
    """THE ROM'S OWN PRINTER DRIVER run in place for one byte — `Bconout(PRINTER_PORT, A_BYTE_PAST_ASCII)`'s frame,
    `since_the_timeout` ticks after the port last timed out (`_hz_200 - PRINTER_RETRY_AT`) — on the DESKTOP.INF machine
    with a printer on line, or none; the kit's vet of the run made: `(D0, its GPIP reads, the bytes printed)`."""
    memory = inf_memory()
    memory[addrs.SYSVAR_HZ_200:addrs.SYSVAR_HZ_200 + LONG_BYTES] = struct.pack(">I", UP_FOR)
    memory[addrs.PRINTER_RETRY_AT:addrs.PRINTER_RETRY_AT + LONG_BYTES] = struct.pack(">I", UP_FOR - since_the_timeout)
    framed(memory, struct.pack(">HH", PRINTER_PORT, A_BYTE_PAST_ASCII))
    memory[RETURNED_TO:RETURNED_TO + WORD_BYTES] = struct.pack(">H", NOP)
    registers = {**aes_boot.inf_preinit().registers, "pc": PRINTER_DRIVER, "sr": SUPERVISOR_MASKED, "a7": STACK,
                 "isp": STACK, "a5": 0}
    run = aes_boot._Run(memory, boot_launch.NO_ANSWER, ROM_RUN_INSNS, until=RETURNED_TO + WORD_BYTES, printer=printer)
    try:
        run.to_an_idle(registers, {})
        answer, reads = aes_boot._register("d0"), tuple(emu.hw_events())
    finally:
        aes_boot._CPU.m68k_set_irq(aes_boot.NO_INTERRUPT)
        emu.bench_abort()
    aes_boot.rom_bench.vet_the_run_just_made("the ROM's printer driver")
    return answer, reads, bytes(run.printed)


def test_the_hold_off_is_a_thousand_ticks_exactly_and_a_byte_past_ascii_is_printed_whole():
    """THE ROM'S OWN DRIVER, a printer on line: 999 ticks after the port's last timeout it answers 0 (not ready) and
    reads no GPIP; at 1,000 it polls BUSY once, finds it clear, and hands the port the byte — the model's ledger holds
    it WHOLE, its top bit too — answering sent."""
    assert the_printer_driver_run(addrs.PRINTER_RETRY_HOLDOFF_TICKS - 1, printer=True) == (0, (), b"")
    gpip = aes_boot.THE_PRINTER_S_PORT["hw_seed"][addrs.MFP_GPIP]
    assert the_printer_driver_run(addrs.PRINTER_RETRY_HOLDOFF_TICKS, printer=True) == (
        addrs.PRINTER_SENT, ((addrs.MFP_GPIP, gpip),), bytes((A_BYTE_PAST_ASCII,)))


def test_a_machine_with_no_printer_on_line_is_refused_its_gpip_read_by_name():
    """THE PRINTER IS A MACHINE'S, NOT EVERY RUN'S: with none on line the GPIP is declared by nothing, and a run that
    reads it — the printer driver's poll here; the RS232 handshake or the monitor detect elsewhere — is REFUSED BY
    NAME by the kit, as before band 6 wave 4."""
    with pytest.raises(AssertionError, match=f"read modelled hardware byte.s. nothing declared .{addrs.MFP_GPIP:#x}"):
        the_printer_driver_run(addrs.PRINTER_RETRY_HOLDOFF_TICKS, printer=False)


def test_a_gpip_read_that_is_no_busy_poll_of_the_printer_s_is_refused_by_name():
    """ON A MACHINE WITH A PRINTER, EVERY GPIP READ MUST BE THE DRIVER'S BUSY POLL BEFORE A BYTE (one a byte): the
    ROM reads the same byte at its RS232 handshake (`$fc21c2`), its monitor detect (`$fc070a`) and the FDC's done line
    — a read with no byte handed, or a byte with no read, is refused by name, never labelled the printer's."""
    machine = aes_boot.inf_machine()
    floppy = aes_boot.continued_through_the_model(machine.image(), machine.boot)      # (a run's model: no FDC poll yet)
    poll = (addrs.MFP_GPIP, aes_boot.THE_PRINTER_S_PORT["hw_seed"][addrs.MFP_GPIP])
    assert aes_boot.devices_answered(floppy, (poll,) * 2, b"AB") == (aes_boot.THE_PRINTER,)
    assert aes_boot.devices_answered(floppy, (), b"") == ()
    for reads, printed in (((poll,), b""), ((poll,) * 2, b"A"), ((), b"A")):
        with pytest.raises(Refused, match="a GPIP read that is no BUSY poll of the printer's is served by no device here"):
            aes_boot.devices_answered(floppy, reads, printed)


PRINT_CHAINS = ("file: File > Open, five seconds, Print clicked (printed)", desk.NOT_READY,
                "file: the printer not ready, Cancel", "file: the printer not ready, Retry (not ready again)",
                "file: the printer not ready, five seconds, Retry (printed)")


def test_the_printer_is_on_line_on_the_print_chains_machines_alone():
    """THE PRINT CHAINS GO ON FROM THE ALERT'S MACHINE WITH A PRINTER PUT ON LINE (`aes_desk.PRINTER_ON_LINE`): the
    same megabyte as the alert's, `Boot.printer` set — and theirs alone of the block's; a second printer is refused."""
    alert = desk.walked(desk.SHOW_PRINT_ALERT).machine
    on_line = desk.MACHINES[desk.PRINTER_ON_LINE]()
    assert not alert.boot.printer and on_line.boot.printer and on_line.ram == alert.ram
    with pytest.raises(Refused, match="has one already"):
        aes_boot.with_a_printer_on_line(on_line)
    assert {name for name in SLICE_H if desk.walked(name).machine.boot.printer} == set(PRINT_CHAINS)


def test_five_seconds_are_the_hold_off_s_thousand_ticks_to_the_tick():
    """FIVE SECONDS (`aes_desk.FIVE_SECONDS`) is the hold-off and not a tick more: after the step alone — no click,
    whose own ticks would carry a short wait past the bound — the machine stands exactly 1,000 ticks past the
    timeout the "not ready" stamped, where the driver (above) prints and at 999 does not."""
    machine = aes_boot.Machine(desk.walked("file: the printer not ready, five seconds, Retry (printed)").steps[0].boot)
    assert machine.long(addrs.SYSVAR_HZ_200) - machine.long(addrs.PRINTER_RETRY_AT) == addrs.PRINTER_RETRY_HOLDOFF_TICKS


# ---- THE LABELS, chain by chain -------------------------------------------------------------------------------------------------------
# (D4 P5c2: THE_FORMATTER RETIRED — the ROM's own Flopfmt / Flopwr format and write through the FDC model — so the format
# is labelled with nothing and the copy with drive B:'s staging alone)
LABELLED = {desk.COPIED: {aes_boot.DRIVE_B},
            "file: File > Open, five seconds, Print clicked (printed)": {aes_boot.THE_PRINTER},
            "file: the printer not ready, five seconds, Retry (printed)": {aes_boot.THE_PRINTER},
            desk.NOT_THE_SAME_TYPE: {aes_boot.DRIVE_B}}     # (band 6 wave 4's G2 chain: its id is a key, held below)
SLICE_H_S_LAST = "file: File > Open, five seconds, Print clicked (printed)"
SLICE_H = tuple(desk.CHAINS)[tuple(desk.CHAINS).index(desk.FORMAT_UP):tuple(desk.CHAINS).index(SLICE_H_S_LAST) + 1]


def test_a_later_wave_s_device_chain_names_its_classes_too():
    """SLICE H's PIN BOUNDED TO ITS OWN CHAINS: a later wave's chain on a device machine is held by the same label table
    (band 6 wave 4's G2: a single-sided disk in drive B:, the copy refused — drive B: answered it)."""
    name = desk.NOT_THE_SAME_TYPE
    assert name not in SLICE_H
    assert set().union(*(step.boot.devices for step in desk.walked(name).steps)) == LABELLED[name]


@pytest.mark.parametrize("name", SLICE_H)
def test_each_chain_names_the_classes_of_the_devices_that_answered_it_and_no_other(name):
    """EACH DEVICE IS LABELLED WHERE IT ANSWERED, never silently: the union of the chain's steps' `devices` is the
    drive B:'s for the copy, the printer's where a byte was printed — and nothing for the format (since D4 P5c2) and the
    chains that only bring a dialog up, leave it, or meet the printer's hold-off."""
    assert set().union(*(step.boot.devices for step in desk.walked(name).steps)) == LABELLED.get(name, set())


def test_the_copy_s_buffer_is_all_of_free_memory_and_clears_the_desk_s_userdef_stack():
    """THE COPY IS A BUILT-IN RUN AFTER deskmain's RETURN (the shell's), with the desk's blocks freed: its buffer is
    all of free memory but a kilobyte (`dos_avail` - 1,024), and its tracks fill the kilobyte that was the userdef
    stack — stored whole, as a launch's clear stores it."""
    assert desk.depths(desk.COPIED)[desk.USERDEF_STACK] == desk.USERDEF_STACK_BYTES
    assert desk.COPIED in desk.THE_DESK_S_BLOCKS_ARE_CLEARED_IN


# ---- THE HARNESS GAP: a box of an object of a sub-tree ---------------------------------------------------------------------------------
COPY_DIALOG_ROOT, COPY_BUTTON, COPY_BUTTON_IN_THE_TREE = 11, 5, 16


def test_an_object_of_a_dialog_laid_inside_another_s_tree_is_boxed_from_its_own_root_and_refused_from_the_outer_one():
    """THE DISKCOPY DIALOG is the utility tree's objects 11..16, a tree of its own rooted at 11: its COPY is that
    root's object 5 — found so by `dialog_button` — and boxing it as object 16 of the outer tree, which once climbed
    for ever, is refused by name."""
    machine = desk.walked(desk.COPY_UP).machine
    tree = case.long_in(machine.ram, UTILITY_TREE) & BUS
    assert desk.dialog_button(machine, "COPY") == (tree + COPY_DIALOG_ROOT * aes.OB_BYTES, COPY_BUTTON)
    with pytest.raises(Refused, match="object 16 of the tree .* not linked under the tree's root"):
        desk.box(machine.ram, tree, COPY_BUTTON_IN_THE_TREE)
    # (refused AT NIL — past the outer root, whose tail is 10: no object below the tree is read)
    with pytest.raises(aes_objects.Unrooted, match="reaches NIL past object 0"):
        aes_objects.parent_by_climbing(tree, COPY_BUTTON_IN_THE_TREE, machine.ram)
    x, y, width, height = desk.box(machine.ram, tree + COPY_DIALOG_ROOT * aes.OB_BYTES, COPY_BUTTON)
    assert (width, height) == tuple(aes_objects.object_word(machine.ram, tree, COPY_BUTTON_IN_THE_TREE, field) for field in desk.SIZE_FIELDS)
    assert (x + width // 2, y + height // 2) == desk.button_point(machine, "COPY")


UTILITY_TREE = aes_deskbind.DESK_GLOBALS["AES_DESK_UTIL_TREE"]   # the utilities' tree, as `$fed888` fetches it
