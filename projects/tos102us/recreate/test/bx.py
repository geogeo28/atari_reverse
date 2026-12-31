r"""THE BX ROW KIND (boot BX1a; ruling R-BX1-6, the user 2026-12-11): a BIOS / XBIOS call on BOTH SHORES AS IMAGE RUNS — no
host twin. One machine, a Tier 1 case's (the post-boot snapshot, the case's pokes, the call's arguments at `4(sp)` over a
return address, the entry's registers: `harness.differential`'s own frame), entered at the call's ROM entry (Bconin, for
BX1's AUX: and PRT: machines); from it the ROM's own run to the call's return, and ours: the same run with THE BX PRODUCT
LAID (`include/bios/bx.h`: its body over the VDI's text, a 6-byte `jmp` at each ROM entry it ports, R-P4-2). Compared under
the floppy's rules (`boot_floppy.slice_differences`): the stop, every register, the megabyte and the addresses stored
outside the call's own dead frames, every ledger. PRICED each shore on its own cycles (Tier 3): ours every cycle in the
product's body and its jumps, the ROM's every cycle in the ROM text a port replaces; the rest — the dispatcher, the ROM's
routines both still run — held equal beside them.

THE RULINGS IT STANDS ON: R-BX1-5 (the product, its own link rule, a measured span sized for the phase); R-BX1-6 (this
kind); R-BX1a-1 as R-BX1c-5 narrows it (the span kept; a run that lays the product executes no ROM byte INSIDE the span:
enforced by `run`, by name); R-P4-2 "Jump at ROM entries"; "ROM-window overlay" (2026-10-29).

WHAT IS PORTED (`PORTED`): BX1b's three — Bconin(PRT:) `$fc2104`, Bconin(AUX:) `$fc2150` and rs232_prime_if_idle `$fc21c2`
(`src/bios/bx/bx.c`) — and BX2's five: XBIOS Blitmode `$fc0ef6`, the blitter probe `$fc0f1a` (the ROM's bytes, `probe.S`:
R-BX2-2), the mode set `$fc4dde`, blit_mode_get `$fc4e06` and the Line-A vector set `$fca99e`. The nine calls:
Bconin(AUX:) down each of its four arms and three ring boundaries (R-BX1b-4), Bconin(PRT:) through BUSY, and
Bconout(AUX:) (R-BX1b-2), whose ROM driver FALLS INTO `$fc21c2` — its row holds that fall-in on both shores. BX2's ten:
Blitmode queried and set on a machine with and without a blitter (the probe's two answers: its
bus error TAKEN, `bus_error.Fault`, or the blitter's first word declared), and the Line-A vector set entered with the boot's
two answers in D0. Every call enters at the TRAP caller's SR (`CALLER_SR`, R-BX1b-5).

THE PROBE'S BUS ERROR ON OUR SHORE (ruling R-BX2-1, the user 2026-12-13): the frame the 68000 stacks holds the faulting
instruction's address + 4 — ours lies in the product, the ROM's at `$fc0f34`. IN THE `faults` LEDGER ONLY, our frame's
stacked PC, where it is exactly our touch + 4, is compared as the ROM's `$fc0f38` (`mapped_faults`); every other field of
the frame is held exactly (B5's and the chain's ledgers too).
"""
import functools
import struct
from collections import namedtuple
from pathlib import Path

from harness import BASE_IMAGE, addrs, emu, make_image

import abi
import acia
import aes_boot
import bcon
import boot
import boot_floppy
import boot_hwinit
import bus_error
import case
import gemdos
import gemdos_process
import iorec
import layouts
import staging
import transcription
import vdi
import vdi_screen
from test_bios_bconout import GPIP_BUSY, PSG_MIXER_ON_ENTRY, PSG_PORT_A_ON_ENTRY, TSR_EMPTY, TSR_SENDING
from test_bios_ikbd import ACIA_LINE_ASSERTED, ACIA_LINE_IDLE, ISRB_HELD

RECREATE = Path(__file__).resolve().parents[1]
PRODUCT_DIRECTORY = RECREATE / "build" / "bx"
CONSTANTS = layouts.parse_constants(tuple(RECREATE / "include" / header for header in (
    "bios/bx.h", "boot/display.h", "boot/late.h", "bios/rtc.h")))
SPAN = (CONSTANTS["BX_LAID_AT"], CONSTANTS["BX_LAID_LIMIT"])
STUB_BYTES, JMP_ABSOLUTE_LONG = boot_floppy.STUB_BYTES, boot_floppy.JMP_ABSOLUTE_LONG
LABEL = ("THE BX PRODUCT, OURS (R-BX1-5, R-BX1-6): a 6-byte `jmp` laid at each ported ROM entry, our body over the VDI's text "
         f"[{SPAN[0]:#x}, {SPAN[1]:#x})")

# ---- THE PRODUCT ---------------------------------------------------------------------------------------------------------------
Product = namedtuple("Product", "base code symbols")
# A PORT: our `symbol`, and the ROM's text `[lo, hi)` its jump replaces — the ROM's own column (its first `STUB_BYTES` our
# jump; past them, text no run of ours may execute).
Ported = namedtuple("Ported", "symbol rom_text")
# BX1b's three: each ROM text to the next routine's entry (`addrs.h`'s Bcostat drivers lie right past them).
XCONIN_PRT, XCONIN_RS232 = CONSTANTS["BX_ROM_XCONIN_PRT"], CONSTANTS["BX_ROM_XCONIN_RS232"]
PRIME_IF_IDLE = CONSTANTS["BX_ROM_RS232_PRIME_IF_IDLE"]
# BX2's five, each ROM text to the next routine's entry: Blitmode to the probe, the probe to hdv_init (`$fc0f44`), the mode
# set to blit_mode_get, that to the blitter set's table, the Line-A vector set to console_reinit's cell-table setup.
BLITMODE, BLITTER_PROBE = CONSTANTS["BX_ROM_BLITMODE"], CONSTANTS["BX_ROM_BLITTER_PROBE"]
BLIT_MODE_SET, BLIT_MODE_GET = CONSTANTS["BX_ROM_BLIT_MODE_SET"], CONSTANTS["BX_ROM_BLIT_MODE_GET"]
LINEA_SET_VECTORS = CONSTANTS["BX_ROM_LINEA_SET_VECTORS"]
CONSOLE_REINIT, CONSOLE_CELLS = CONSTANTS["BX_ROM_CONSOLE_REINIT"], CONSTANTS["BX_ROM_CONSOLE_CELLS"]
HDV_INIT = boot_floppy.CONSTANTS["ROM_HDV_INIT"]
# BX4a's six, each ROM text to the next routine's entry: Gettime to Settime (its `bra.s` into Settime's dispatch, a port's
# text), Settime to the OS header's copy past its `jmp (a3)`; the probe to the read; the read WITH its digit walk and its
# `-1` tail (`$fc4ce6`, `$fc4cfe`: no caller but the read, so no jump of their own) to the set; the set to the mode set.
GETTIME, SETTIME = CONSTANTS["BX_ROM_GETTIME"], CONSTANTS["BX_ROM_SETTIME"]
RTC_PROBE, RTC_GETTIME, RTC_SETTIME = addrs.BIOS_RTC_PROBE, CONSTANTS["ROM_RTC_READ"], CONSTANTS["BX_ROM_RTC_SETTIME"]
IKBD_GETTIME, IKBD_SETTIME = CONSTANTS["BX_ROM_IKBD_GETTIME"], CONSTANTS["BX_ROM_IKBD_SETTIME"]
# BX4b's three: the clock packet's handler (KBDVECS' clockvec, B3's store) to the IKBD's Gettime, that to its Settime, and
# Settime WITH its two BCD helpers (`$fc1fda`, `$fc1fee`: no caller but the handler and Settime, so no jump of their own) to
# the next routine's entry.
IKBD_CLOCK_PACKET = boot_hwinit.CONSTANTS["ROM_IKBD_CLOCK_PACKET"]
# PB1's four, Prtblk's output helpers, each ROM text to the next routine's entry: put_char to put_string, that to lst_stat,
# lst_out to aux_stat, aux_out to the next routine's. The two status wrappers between (`$fc421e`, `$fc424c`) have no caller:
# dead ROM text, unported (R-PB-5).
PRTBLK_PUT_CHAR, PRTBLK_PUT_STRING = CONSTANTS["BX_ROM_PRTBLK_PUT_CHAR"], CONSTANTS["BX_ROM_PRTBLK_PUT_STRING"]
PRTBLK_LST_OUT, PRTBLK_AUX_OUT = CONSTANTS["BX_ROM_PRTBLK_LST_OUT"], CONSTANTS["BX_ROM_PRTBLK_AUX_OUT"]
# PB3's: scr_dump's default with its two tables, to the types table's end (R-PB3-2, R-PB3-3).
SCR_DUMP = CONSTANTS["BX_ROM_SCR_DUMP"]
PORTED = {                              # {ROM entry: Ported}
    XCONIN_PRT: Ported("bx_xconin_prt", (XCONIN_PRT, addrs.XCOSTAT_PRT)),
    XCONIN_RS232: Ported("bx_xconin_rs232", (XCONIN_RS232, addrs.XCOSTAT_RS232)),
    PRIME_IF_IDLE: Ported("bx_rs232_prime_if_idle", (PRIME_IF_IDLE, addrs.XCOSTAT_IKBD)),
    BLITMODE: Ported("bx_blitmode", (BLITMODE, BLITTER_PROBE)),
    BLITTER_PROBE: Ported("bx_blitter_probe", (BLITTER_PROBE, HDV_INIT)),
    BLIT_MODE_SET: Ported("bx_blit_mode_set", (BLIT_MODE_SET, BLIT_MODE_GET)),
    BLIT_MODE_GET: Ported("bx_blit_mode_get", (BLIT_MODE_GET, CONSTANTS["BX_ROM_BLIT_MODE_GET_END"])),
    LINEA_SET_VECTORS: Ported("bx_linea_set_body_vectors", (LINEA_SET_VECTORS, CONSTANTS["BX_ROM_LINEA_SET_VECTORS_END"])),
    CONSOLE_REINIT: Ported("bx_console_reinit", (CONSOLE_REINIT, LINEA_SET_VECTORS)),
    CONSOLE_CELLS: Ported("bx_console_cells", (CONSOLE_CELLS, CONSTANTS["BX_ROM_CONSOLE_CELLS_END"])),
    GETTIME: Ported("bx_gettime", (GETTIME, SETTIME)),
    SETTIME: Ported("bx_settime", (SETTIME, CONSTANTS["BX_ROM_SETTIME_END"])),
    RTC_PROBE: Ported("bx_rtc_probe", (RTC_PROBE, RTC_GETTIME)),
    RTC_GETTIME: Ported("bx_rtc_gettime", (RTC_GETTIME, RTC_SETTIME)),
    RTC_SETTIME: Ported("bx_rtc_settime", (RTC_SETTIME, BLIT_MODE_SET)),
    IKBD_CLOCK_PACKET: Ported("bx_ikbd_clock_packet", (IKBD_CLOCK_PACKET, IKBD_GETTIME)),
    IKBD_GETTIME: Ported("bx_ikbd_gettime", (IKBD_GETTIME, IKBD_SETTIME)),
    IKBD_SETTIME: Ported("bx_ikbd_settime", (IKBD_SETTIME, CONSTANTS["BX_ROM_IKBD_SETTIME_END"])),
    PRTBLK_PUT_CHAR: Ported("bx_prtblk_put_char", (PRTBLK_PUT_CHAR, PRTBLK_PUT_STRING)),
    PRTBLK_PUT_STRING: Ported("bx_prtblk_put_string", (PRTBLK_PUT_STRING, CONSTANTS["BX_ROM_PRTBLK_LST_STAT"])),
    PRTBLK_LST_OUT: Ported("bx_prtblk_lst_out", (PRTBLK_LST_OUT, CONSTANTS["BX_ROM_PRTBLK_AUX_STAT"])),
    PRTBLK_AUX_OUT: Ported("bx_prtblk_aux_out", (PRTBLK_AUX_OUT, CONSTANTS["BX_ROM_PRTBLK_HELPERS_END"])),
    CONSTANTS["BX_ROM_PRTBLK"]: Ported("bx_prtblk", (CONSTANTS["BX_ROM_PRTBLK"], CONSTANTS["BX_ROM_PRTBLK_END"])),
    SCR_DUMP: Ported("bx_scr_dump", (SCR_DUMP, CONSTANTS["BX_ROM_SCR_DUMP_END"])),
}


# WHICH BUILD (R-BX4a-4, R-PB3-2): the product that ships (`bx.elf`: BX4a's clock and PB3's default as the ROM's bytes,
# `rtc.S`, `scrdump.S`) or its C TWIN (`twin.elf`: `bx.c` under BX_RTC_C_TWIN and BX_SCRDUMP_C_TWIN in place of the two,
# linked at the same address, never laid with the product) —
# held to the same rows, priced by nothing (the B4 precedent, `boot_launch.PRODUCTS`).
SHIPPED, TWIN = "the .S", "the C twin"
PRODUCT_STEMS = {SHIPPED: "bx", TWIN: "twin"}


@functools.cache
def product(which=SHIPPED):
    """`Product` of `build/bx/` (`which` build) — refused by name unless it ends inside its span (`make bx`)."""
    stem = PRODUCT_STEMS[which]
    binary, elf = PRODUCT_DIRECTORY / f"{stem}.bin", PRODUCT_DIRECTORY / f"{stem}.elf"
    assert binary.is_file() and elf.is_file(), f"{PRODUCT_DIRECTORY} is not built: `make bx`"
    code = binary.read_bytes()
    assert SPAN[0] + len(code) <= SPAN[1], f"{elf}: {len(code)} bytes from {SPAN[0]:#x} run past BX_LAID_LIMIT {SPAN[1]:#x}"
    return Product(SPAN[0], code, {symbol.name: symbol.start for symbol in transcription.symbol_table(elf)})


def stub(target):
    """The 6 bytes laid at a ported ROM entry: `jmp <target>.l`."""
    return struct.pack(">HI", JMP_ABSOLUTE_LONG, target)


def pieces(body=None, ported=None):
    """THE PRODUCT AS LAID: the body (`body`, a case's own `Product`, or the built one) and the jump at each ported entry —
    `boot.Overlay`s, each its own LABELLED STAGING ("ROM-window overlay")."""
    body = product() if body is None else body
    ported = PORTED if ported is None else ported
    return boot.overlays(boot.overlaid(body.base, body.code),
                         *(boot.overlaid(entry, stub(body.symbols[port.symbol])) for entry, port in ported.items()))


def never_run(ported):
    """The ROM's text a run of ours never executes: each port's, past the jump laid over its first instruction."""
    return tuple((entry + STUB_BYTES, port.rom_text[1]) for entry, port in sorted(ported.items()))


def never_run_beside(windows, ported=None):
    """`never_run` with each of `windows` cut out — R-PB2-2: a boot overlay laid in Prtblk's ported text is OURS on the
    run that lays it (until BIND relinks it), every byte past it still the ROM's."""
    spans = never_run(PORTED if ported is None else ported)
    for cut_lo, cut_hi in windows:
        spans = tuple(piece for lo, hi in spans for piece in ((lo, min(hi, cut_lo)), (max(lo, cut_hi), hi)) if piece[0] < piece[1])
    return spans


# ---- THE CALLS: Tier 1 case machines, entered at the ROM entry -------------------------------------------------------------
# `Call`: the ROM `entry` the call is made at (the dispatcher's, Bconin), its entry registers, the case's `pokes` (the
# arguments at `abi.FIRST_ARG` among them), the hardware it declares, and the ROM `driver` the device table in RAM reaches
# — and the PORT the row is priced under (`port`: by default the driver itself; Bconout(AUX:)'s row, R-BX1b-2, prices the
# port its driver FALLS INTO, `$fc21c2`); (R-BX1c-5's end probes) where the run `stop`s, if not at its return; and (BX2)
# whether the blitter's registers FAULT (`faults`: the machine has no blitter — the probe's bus error declared on both
# shores, `probe_faults`); and (BX3) the Phase-8 SCHEDULED WRITES the call's wait is released by (`schedule`: Setscreen's
# Vsync, `vblank_schedule`).
# and (BX4a) its instruction `budget`, where its run is longer than `CALL_INSNS` (Settime's IKBD packet), and the `label`
# of the machine it declares (a Mega ST's chip, the capture's plain ST), appended to `CALL_LABEL`; and (BX4b, R-BX4b-1) the
# SR an INTERRUPTED call is entered at (`frame`: a LABELLED STAGING — the exception frame a 68000 stacks, the caller's SR
# over `RETURNS_TO`, in place of the return address; `machine_of`), and the key of its dead frames' window where a row runs
# deeper than its driver's other rows (`window`, `CALL_FRAMES`: Gettime's wait, past the poll its stop rows never reach);
# and (PB2, R-PB2-1) the registers a row does NOT hold at the return (`masked`): Prtblk's own D1 / A1, only on a row whose
# ROM value is Prtblk's internal one (`MASKED_BY_R_PB2_1`; `test_bx` refuses a mask the row does not need).
Call = namedtuple("Call", "entry registers pokes driver psg_seed hw_seed io_seed port stop faults schedule budget label frame "
                          "window masked",
                  defaults=(None, None, None, None, None, False, None, None, None, None, None, {}))
MASK_LABEL = "R-PB2-1: XBIOS trap scratch, Prtblk's internal D1/A1"
MASKED_BY_R_PB2_1 = ("d1", "a1")        # the only registers R-PB2-1 lets a row mask: `masked` maps each to MASK_LABEL
A1_MASKED, D1_MASKED = {"a1": MASK_LABEL}, {"d1": MASK_LABEL}


# ---- THE PROBE'S BUS ERROR (BX2; rulings D5 "Harness-local", R-BX2-1) -----------------------------------------------------
OUR_PROBE_TOUCH, OUR_PROBE_FAULTED = "bx_blitter_probe_touch", "bx_blitter_probe_faulted"
FRAME_PC_AT = bus_error.FRAME.size - boot.LONG_BYTES     # the group-0 frame's last field: the stacked PC


def _stacked_pc(fault):
    """The PC the 68000 stacks for `fault`: its instruction advanced past its extension words (`bus_error.taken`)."""
    return fault.at + boot.WORD_BYTES * len(fault.words)


ROM_FRAME_PC = _stacked_pc(aes_boot.THE_BLITTER_PROBE)   # $fc0f38


def our_probe_fault():
    """OUR probe's touch declared to fault as the ROM's is (`aes_boot.THE_BLITTER_PROBE`): the same instruction, the same
    access, vector 2 leading to OUR tail — read off the product's symbols."""
    symbols = product().symbols
    rom = aes_boot.THE_BLITTER_PROBE
    return rom._replace(what=f"{rom.what}, ours (BX2)", at=symbols[OUR_PROBE_TOUCH], handler=symbols[OUR_PROBE_FAULTED])


def probe_faults():
    """A machine with no blitter: the probe's bus error declared for BOTH probes — the ROM's at `$fc0f34` and ours — so
    either shore takes it where its own probe touches (the other's touch is never reached on that shore)."""
    return aes_boot.THE_BLITTER_PROBE, our_probe_fault()


def mapped_faults(faults):
    """R-BX2-1: the `faults` ledger `{SP: frame}` with each frame whose stacked PC is EXACTLY our touch + 4 given the ROM's
    `$fc0f38` there — and nothing else changed (every other field held exactly)."""
    if not isinstance(faults, dict):                    # (a ledger a negative case fabricates: left to be named)
        return faults
    if not faults:                                      # (nothing to map — and a stand-in product has no probe to read)
        return faults
    ours = _stacked_pc(our_probe_fault())
    mapped = {}
    for sp, frame in faults.items():
        if struct.unpack_from(">I", frame, FRAME_PC_AT)[0] == ours:
            frame = frame[:FRAME_PC_AT] + struct.pack(">I", ROM_FRAME_PC)
        mapped[sp] = frame
    return mapped


def with_faults_mapped(slice_):
    """`slice_` (our shore's `boot.Slice`) with its `faults` ledger mapped back (R-BX2-1)."""
    return slice_._replace(faults=mapped_faults(slice_.faults))


def port_of(call):
    """The ROM entry whose port the call's row is priced under (what makes a call a priced row: `priced_calls`)."""
    return call.driver if call.port is None else call.port


# R-BX1b-5 (the user, 2026-12-12): a call enters at the SR a program's TRAP leaves — supervisor, IPL 3 — and not at the
# reset's IPL 7, under which prime's IPL-7 raise and its SR restore are both invisible (review RBX1b's P4).
CALLER_SR = 0x2300
RETURNS_TO = 0x6f800                    # the return address the call is stopped at: a PC in the snapshot's empty TPA, never run
TPA_CALLER_AT = RETURNS_TO - 0x100      # a caller's code poked in that same empty TPA, under the return (R-BX1c-5, R-BX7-2)
CALL_INSNS = 20_000                     # a call's budget: a wait that never ends is refused in a moment, not 4,000,000 later
DEVICE_PRINTER, DEVICE_RS232 = 0, 1
DEVICE_DRIVERS = bcon.table_entries(addrs.XCONIN_TABLE)  # which driver each device reaches is RAM, not ROM: read it
FLOW_NONE, FLOW_XON_XOFF, FLOW_RTS_CTS = 0, 1, 2
# The RS232 input record's own flag that WE held the far end off (`tst.b 30(a0)` at $fc2176); the ring's head and tail
# staged with one byte between them; and the ring's size and low-water mark, THE SNAPSHOT'S (`add.w 4(a0)`, `cmp.w 10(a0)`).
RS232_LOCAL_STOPPED = addrs.IOREC_RS232 + CONSTANTS["BX_IOREC_LOCAL_STOPPED"]
RS232_HEAD = 2
RS232_RING_SIZE = struct.unpack_from(">H", BASE_IMAGE, addrs.IOREC_RS232 + addrs.IOREC_SIZE)[0]
RS232_LOW_WATER = struct.unpack_from(">H", BASE_IMAGE, addrs.IOREC_RS232 + CONSTANTS["BX_IOREC_LOW_WATER"])[0]
A_BYTE = 0xa5
# The TSR as a LIST, one entry a read (`test_bios_bconout.py`'s reason: a constant serves a wait for ever).
TSR_READS = 3


def bconin(device, pokes=(), driver=None, **declared):
    """A `Bconin(device)` call as a Tier 1 case stages it (`bcon.runner`): D0 the dispatcher's own entry, A5 0, the device
    word at `4(sp)` — the call reaching the driver RAM's table names for it."""
    entry = addrs.BIOS_BCONIN
    return Call(entry, {"d0": entry, "a5": 0}, {**case.word_arg(device), **dict(pokes)},
                DEVICE_DRIVERS[device] if driver is None else driver, **declared)


def bconout(device, character, driver, port=None, **declared):
    """A `Bconout(device, character)` call as `bcon.output_runner` stages it: the character word above the device word."""
    entry = addrs.BIOS_BCONOUT
    return Call(entry, {"d0": entry, "a5": 0}, case.word_args(device, character), driver, port=port, **declared)


def rs232_pokes(flow, stopped=0xff, head=RS232_HEAD, fill=0):
    """AUX:'s input ring with a byte at the head (the read advances to it) and `fill` bytes past it (the fill the flow tail
    compares: by default 0, under the mark; the tail wraps past the ring's end where the sum does), the flow mode and our
    hold-off flag."""
    read = (head + 1) % RS232_RING_SIZE
    return {**iorec.staged(addrs.IOREC_RS232, head, (read + fill) % RS232_RING_SIZE, [(read, bytes([A_BYTE]))]),
            addrs.RSCONF_FLOW_CONTROL: bytes([flow]), RS232_LOCAL_STOPPED: bytes([stopped])}


PRINTER_PSG_SEED = {addrs.PSG_MIXER_REGISTER: PSG_MIXER_ON_ENTRY | addrs.PSG_PORT_B_OUTPUT,
                    addrs.PSG_PORT_A: PSG_PORT_A_ON_ENTRY, addrs.PSG_PORT_B: A_BYTE}
AUX_NO_FLOW = "Bconin(AUX:), no flow control"
AUX_XON = "Bconin(AUX:), XON/XOFF: the far end resumed through an idle transmitter"
AUX_XON_BUSY = "Bconin(AUX:), XON/XOFF: the XON left pending for a busy transmitter"
AUX_RTS = "Bconin(AUX:), RTS/CTS: the far end resumed by port A"
PRT_BUSY = "Bconin(PRT:), the printer asserting BUSY"
# R-BX1b-4: the flow tail's three boundaries, on the existing staging (XON/XOFF, an idle transmitter where it resumes).
AUX_WRAPPED = "Bconin(AUX:), XON/XOFF: the ring wrapped, over the mark — the far end stays held off"
AUX_AT_THE_MARK = "Bconin(AUX:), XON/XOFF: the fill exactly at the mark — the far end resumed"
AUX_NOT_HELD_OFF = "Bconin(AUX:), XON/XOFF: under the mark, the far end never held off by us"
WRAPPED_HEAD = RS232_RING_SIZE - 6      # the read lands five from the end: the tail laid past the wrap
AUX_OUT = "Bconout(AUX:), an idle transmitter: the driver falls into $fc21c2 (R-BX1b-2)"
# Bconout(AUX:)'s TSR reads: prime's test, the transmitter's wait, its copy to RS232_TRANSMIT_STATUS.
TSR_OUT_READS = 3
CALLS = {
    AUX_NO_FLOW: bconin(DEVICE_RS232, rs232_pokes(FLOW_NONE)),
    AUX_XON: bconin(DEVICE_RS232, rs232_pokes(FLOW_XON_XOFF), io_seed={addrs.MFP_TSR: [TSR_EMPTY] * TSR_READS}),
    AUX_XON_BUSY: bconin(DEVICE_RS232, rs232_pokes(FLOW_XON_XOFF), io_seed={addrs.MFP_TSR: [TSR_SENDING]}),
    AUX_RTS: bconin(DEVICE_RS232, rs232_pokes(FLOW_RTS_CTS), psg_seed={addrs.PSG_PORT_A: PSG_PORT_A_ON_ENTRY}),
    PRT_BUSY: bconin(DEVICE_PRINTER, psg_seed=PRINTER_PSG_SEED, hw_seed={addrs.MFP_GPIP: GPIP_BUSY}),
    AUX_WRAPPED: bconin(DEVICE_RS232, rs232_pokes(FLOW_XON_XOFF, head=WRAPPED_HEAD, fill=RS232_LOW_WATER + 1)),
    AUX_AT_THE_MARK: bconin(DEVICE_RS232, rs232_pokes(FLOW_XON_XOFF, fill=RS232_LOW_WATER),
                            io_seed={addrs.MFP_TSR: [TSR_EMPTY] * TSR_READS}),
    AUX_NOT_HELD_OFF: bconin(DEVICE_RS232, rs232_pokes(FLOW_XON_XOFF, stopped=0)),
    AUX_OUT: bconout(DEVICE_RS232, A_BYTE, addrs.XCONOUT_RS232, port=PRIME_IF_IDLE,
                     io_seed={addrs.MFP_TSR: [TSR_EMPTY] * TSR_OUT_READS}),
}
# ---- BX2: Blitmode on a machine with and without a blitter, and the Line-A vector set -----------------------------------------
# Each Blitmode call stages the mode BEFORE it (`$2a44`: 3, neither probe answer, so D0's answer is the staged word) and
# a pattern over the ten body vectors (`$2a14..$2a3b`: a fill that skips one is named). The blitter PRESENT: its first
# register's word declared (`boot_display`'s two bytes); ABSENT: the probe's bus error declared (`faults`).
MODE_BEFORE = 3
VECTOR_PATTERN_FIRST = 0x30             # the pattern's first byte: each byte one more, none a vector's own
VECTOR_PATTERN = bytes(range(VECTOR_PATTERN_FIRST, VECTOR_PATTERN_FIRST + vdi.LINEA_VECTOR_COUNT * boot.LONG_BYTES))
BLITTER_WORD = aes_boot.BLITTER_REGISTERS & boot.BUS
BLITTER_PRESENT_SEED = {BLITTER_WORD: 0x5a, BLITTER_WORD + 1: 0xc3}
SR_EXTEND = 0x0010                      # the CCR's X bit: BX2's probe answer's `lsr.w #1` clears it (bit 0 of 0 or 2), PB2's copy too
BLIT_MODE_AT, LINEA_VECTORS_AT = vdi.LINEA_BLIT_MODE, vdi.LINEA_VECTORS


def blitmode(mode, blitter, sr=CALLER_SR):
    """A `Blitmode(mode)` call: the XBIOS table's entry `$fc0ef6` reached as the dispatcher leaves it (D0 the entry, A5 0,
    the mode word at `4(sp)`), on a machine with a blitter or (`blitter` False) without one."""
    return Call(BLITMODE, {"d0": BLITMODE, "a5": 0, "sr": sr},
                {**case.word_arg(mode), BLIT_MODE_AT: struct.pack(">H", MODE_BEFORE), LINEA_VECTORS_AT: VECTOR_PATTERN},
                BLITMODE, io_seed=BLITTER_PRESENT_SEED if blitter else None, faults=not blitter)


def linea_set(answer):
    """The Line-A vector set `$fca99e` entered as the boot calls it, the probe's `answer` in D0, the vectors patterned."""
    return Call(LINEA_SET_VECTORS, {"d0": answer}, {LINEA_VECTORS_AT: VECTOR_PATTERN}, LINEA_SET_VECTORS)


QUERY_NONE = "Blitmode(-1), no blitter: the probe's bus error taken, the mode answered (the desktop's call)"
QUERY_ONE = "Blitmode(-1), a blitter: the mode answered"
QUERY_SIGN = "Blitmode($8000), a blitter: the sign bit alone a query"
SET_CPU_ONE = "Blitmode(0), a blitter: the CPU set, mode 2"
SET_BLITTER_ONE = "Blitmode(1), a blitter: THE BLITTER SET installed, mode 3"
SET_BLITTER_NONE = "Blitmode(1), no blitter: bit 0 refused, the CPU set, mode 0"
SET_HIGH_NONE = "Blitmode($7ff5), no blitter, X set on entry: the high bits kept, bit 0 refused, mode $7ff4"
SET_HIGH_ONE = "Blitmode($7ff5), a blitter: mode $7ff7, the blitter set"
LINEA_NONE = "the Line-A vector set, D0 0: the boot's answer without a blitter"
LINEA_ONE = "the Line-A vector set, D0 2: the boot's answer with a blitter (the CPU set still)"
QUERY_MODE, SIGN_MODE, HIGH_MODE = -1, 0x8000, 0x7ff5
CALLS.update({
    QUERY_NONE: blitmode(QUERY_MODE, blitter=False),
    QUERY_ONE: blitmode(QUERY_MODE, blitter=True),
    QUERY_SIGN: blitmode(SIGN_MODE, blitter=True),
    SET_CPU_ONE: blitmode(0, blitter=True),
    SET_BLITTER_ONE: blitmode(1, blitter=True),
    SET_BLITTER_NONE: blitmode(1, blitter=False),
    SET_HIGH_NONE: blitmode(HIGH_MODE, blitter=False, sr=CALLER_SR | SR_EXTEND),
    SET_HIGH_ONE: blitmode(HIGH_MODE, blitter=True),
    LINEA_NONE: linea_set(0),
    LINEA_ONE: linea_set(CONSTANTS["BX_BLITTER_PRESENT"]),
})
# ---- BX3: Setscreen's resolution arm, and setres's switching arms, through our console re-init ---------------------------
# Each is the ROM's Setscreen (`$fc0ab8`) on both shores — sshiftmd stored, Vsync, `$ff8260` written, vblsem held at 0 across
# the re-init — reaching ours at `$fca914`. Vsync waits on `_frclock`, which only the VBL moves: ONE VERTICAL BLANK is a
# Phase-8 scheduled write (the Vsync rows' precedent, `test_xbios_vsync.py`), a READ trigger on `_frclock` (the bench door's
# kind), landing before the spin's first compare: the clock the snapshot holds, plus one.
FRCLOCK_BYTES = boot.LONG_BYTES
SNAPSHOT_FRCLOCK = struct.unpack_from(">I", BASE_IMAGE, addrs.SYSVAR_FRCLOCK)[0]
READS_TO_THE_FIRST_SPIN = 2             # `move.l _frclock,d0` before the loop, then the spin's `cmp.l`
KEEP_ADDRESS = 0xffffffff               # Setscreen's "leave this base alone": a negative longword
# A LABELLED R-BX1-6 CASE-POKE STAGING (TO_MEDIUM_ELSEWHERE alone): a logical base in the snapshot's empty TPA, its 32,000
# bytes staged written (`A_BYTE`) — the re-init's cursor and v_clrwk's clear follow the base, and an empty TPA would hide the
# clear. Recorded in STATUS's `0xfca914` row beside R-BX3-1's console staging (review RBX3's M4).
OTHER_SCREEN = 0x70000
SCREEN_BYTES = vdi_screen.SCREEN_BYTES    # v_clrwk's span
ASK_LOW, ASK_MEDIUM = 0, 3              # v_opnwk's intin[0] as setres reads it: 3 asks medium, anything but 1 / 3 low
# A CONSOLE IN USE: the snapshot's console is the boot's fresh one — every field the re-init resets already its reset value,
# so a store left out would read the same. Each call stages it as a program leaves it after printing: colours swapped,
# the cursor moved and blinking off, a half-read escape, the blink counted down — each field off its reset value.
CONSOLE_IN_USE = {
    addrs.CON_COLOUR_BACKGROUND: struct.pack(">H", 0xffff), addrs.CON_COLOUR_FOREGROUND: struct.pack(">H", 0),
    addrs.CON_CURSOR_OFFSET: struct.pack(">H", 0x280), addrs.CON_CURSOR_COLUMN: struct.pack(">H", 5),
    addrs.CON_CURSOR_ROW: struct.pack(">H", 3), addrs.CON_STATE_FLAGS: bytes([0]), addrs.CON_STATE_SPARE: bytes([1]),
    addrs.CON_CURSOR_DISABLE: struct.pack(">H", 0), addrs.CON_BLINK_TIMER: bytes([7]), addrs.CON_BLINK_RATE: bytes([20]),
    addrs.CON_STATE_VECTOR: struct.pack(">I", addrs.CON_STATE_ESCAPE),
    addrs.CON_CURSOR_ADDRESS: struct.pack(">I", struct.unpack_from(">I", BASE_IMAGE, addrs.SYSVAR_V_BAS_AD)[0] + 0x280)}


def vblank_schedule():
    """The one vertical blank Vsync waits for: `_frclock` + 1, stored before its spin's first compare."""
    return ({"read": addrs.SYSVAR_FRCLOCK, "nth": READS_TO_THE_FIRST_SPIN, "addr": addrs.SYSVAR_FRCLOCK,
             "width": FRCLOCK_BYTES, "value": SNAPSHOT_FRCLOCK + 1},)


def setscreen(mode, logical=KEEP_ADDRESS, physical=KEEP_ADDRESS):
    """A `Setscreen(logical, physical, mode)` call: the XBIOS table's entry reached as the dispatcher leaves it, on a console
    in use (`CONSOLE_IN_USE`). A new logical screen is staged written (`A_BYTE`), so the re-init's clear of it shows."""
    entry = addrs.XBIOS_SETSCREEN
    screen = {} if logical == KEEP_ADDRESS else {logical: bytes([A_BYTE]) * SCREEN_BYTES}
    return Call(entry, {"d0": entry, "a5": 0}, {**CONSOLE_IN_USE, **case.args(">IIH", logical, physical, mode), **screen}, entry,
                port=CONSOLE_REINIT, schedule=vblank_schedule())


def setres(mode_byte, asked):
    """v_opnwk's setres `$fca6d4` with intin[0] `asked` on a shifter showing `mode_byte` (`test_vdi_screen.py`'s staging):
    a switching arm, which traps to Setscreen with the mode it asks for. The console in use as Setscreen's."""
    return Call(addrs.VDI_ROM_SETRES, {},
                {**CONSOLE_IN_USE, **vdi_screen.trap_pokes(vdi.function_pokes("VDI_ROM_V_OPNWK", (asked,)))},
                addrs.VDI_ROM_SETRES, port=CONSOLE_REINIT, io_seed=vdi_screen.io_shifter(mode_byte), schedule=vblank_schedule())


TO_LOW = "Setscreen(-1, -1, 0): ST low, the 8x8 font, four planes"
TO_MEDIUM = "Setscreen(-1, -1, 1): ST medium, the 8x8 font, two planes"
TO_HIGH = "Setscreen(-1, -1, 2): ST high, the 8x16 font, one plane"
TO_RESERVED = "Setscreen(-1, -1, 3): the mode bits' fourth value, taken as ST high"
TO_MEDIUM_ELSEWHERE = "Setscreen($70000, -1, 1): ST medium on another logical screen, the cursor and the clear there"
SETRES_LOW_TO_MEDIUM = "setres, medium asked in ST low: Setscreen to medium"
SETRES_MEDIUM_TO_LOW = "setres, low asked in ST medium: Setscreen to low"
SETRES_RESERVED_TO_MEDIUM = "setres, medium asked in mode 3: Setscreen to medium"
CALLS.update({
    TO_LOW: setscreen(addrs.SHIFTER_MODE_LOW),
    TO_MEDIUM: setscreen(addrs.SHIFTER_MODE_MEDIUM),
    TO_HIGH: setscreen(addrs.SHIFTER_MODE_HIGH),
    TO_RESERVED: setscreen(CONSTANTS["SHIFTER_MODE_RESERVED"]),
    TO_MEDIUM_ELSEWHERE: setscreen(addrs.SHIFTER_MODE_MEDIUM, logical=OTHER_SCREEN),
    SETRES_LOW_TO_MEDIUM: setres(addrs.SHIFTER_MODE_LOW, ASK_MEDIUM),
    SETRES_MEDIUM_TO_LOW: setres(addrs.SHIFTER_MODE_MEDIUM, ASK_LOW),
    SETRES_RESERVED_TO_MEDIUM: setres(CONSTANTS["SHIFTER_MODE_RESERVED"], ASK_MEDIUM),
})


# ---- BX4a: the Mega ST's battery clock — Gettime, Settime, and the RP5C15's read and set entered at their own entries -------
# A MEGA ST (R-BX-6, each row labelled so): the chip declared as GEMDOS's cases declare it (`gemdos_process.battery_clock`)
# — its thirteen digit registers, the probe's two and the reset register WRITE-THROUGH, so three digits read back what the
# probe left (one value per address, no bank). Each row's claim is about the digits SERVED (`gemdos_process.served`), not the ones asked for.
# A PLAIN ST (R-BX4a-3): the capture's — the probe's two registers ones a store does not reach
# (`gemdos_process.the_capture_s_plain_st`, KIT-2's column).
MEGA_ST_LABEL = "a Mega ST (R-BX-6): the RP5C15 declared, the digits served (`gemdos_process.served`)"
PLAIN_ST_LABEL = "the capture's plain ST (R-BX4a-3): the probe's registers ones a store does not reach"
TICKED_REGISTER = (CONSTANTS["RTC_BASE"] + CONSTANTS["RTC_FIRST_DIGIT"]                     # the year's tens: buffer[0]
                   + (CONSTANTS["RTC_DIGITS"] - 1 - CONSTANTS["RTC_YEAR_AT"]) * CONSTANTS["RTC_REGISTER_STEP"])
TICKED_YEAR_TENS = (8, 9, 9)            # the first reading's, then the two that agree: a tick between the passes
# A MALFORMED DATE (a dying battery's): the day 99 (bits 0, 1, 5, 6) under the month 15 (bits 5-8 shifted), the year 87
# odd (bit 9): ADDED (the ROM's `add.w`) the day carries into the month and the two into the year; OR-ED neither would.
# (The time's two adds cannot be told apart on the declared chip: its write-through registers serve the minute 60 and the
# seconds' units 1, so the seconds' half never reaches the minute's bits nor the two the hour's.)
ADD_NOT_OR_DIGITS = (8, 7, 1, 5, 9, 9, 0, 1, 2, 0, 0, 0, 0)
# THE CHIP IS FOUR BITS WIDE: the upper four of each digit register's byte float on the bus. A Mega ST whose undriven
# upper bits read HIGH — each digit register's byte its digit with `FLOATING_HIGH` over it: the read's `andi #15` is all
# that keeps them out of the stamp.
FLOATING_HIGH = 0xf0
# Settime's argument: 2026-12-14 13:45:30 — the year 46 (its remainder by four, the leap counter, 2).
A_DOS_DATE = (46 << addrs.GEMDOS_DATE_YEAR_SHIFT) | (12 << addrs.GEMDOS_DATE_MONTH_SHIFT) | 14
A_DOS_TIME = (13 << addrs.GEMDOS_TIME_HOUR_SHIFT) | (45 << addrs.GEMDOS_TIME_MINUTE_SHIFT) | (30 >> 1)
WORD_MASK = 0xffff
IKBD_PACKET_INSNS = 60_000              # Settime's IKBD arm: eight bytes, each after the 6301's 951-pass settling loop


def clock_call(entry, io_seed, label, pokes=(), **declared):
    """A clock call entered at `entry` (an XBIOS entry as the dispatcher leaves it: D0 the entry, A5 0), its machine's
    chip declared by `io_seed` and named by `label`."""
    return Call(entry, {"d0": entry, "a5": 0}, dict(pokes), entry, io_seed=io_seed, label=label, **declared)


def a_mega_st(digits=gemdos_process.A_TIME, reads=None):
    """The Mega ST's `io_seed`: the chip holding `digits` (`gemdos_process.battery_clock`), and any register given a
    SEQUENCE of reads (`reads`: {address: [byte, ...]}, Phase 16)."""
    return {**gemdos_process.battery_clock(digits), **{at: list(each) for at, each in (reads or {}).items()}}


def settime_pokes(date=A_DOS_DATE, time=A_DOS_TIME):
    """Settime's long at 4(sp): the DOS date its high word, the time its low."""
    return case.args(">HH", date, time)


GETTIME_MEGA = "Gettime, a Mega ST: the RTC read, the two passes agreeing"
GETTIME_TICKED = "Gettime, a Mega ST whose clock ticks between the passes: read again (`exg`), the third pass agreeing"
GETTIME_ADD_NOT_OR = "Gettime, a Mega ST with a malformed date (day 99, month 15): the fields ADDED, not or-ed"
GETTIME_FLOATING = "Gettime, a Mega ST whose registers' upper four bits float high: each digit masked to its four"
GETTIME_PLAIN = "Gettime, the capture's plain ST: no chip, on to the IKBD's clock (R-BX4a-3: stopped at its entry $fc1f52)"
SETTIME_MEGA = "Settime(2026-12-14 13:45:30), a Mega ST: the digits, the divider, the 24-hour clock, the leap count"
SETTIME_PLAIN = "Settime, the capture's plain ST: no chip, the IKBD's clock set by packet (R-BX4a-3, the ROM's on both shores)"
RTC_GETTIME_PLAIN = "rtc_gettime ($fc4c44) entered, the capture's plain ST: -1 (R-BX4a-3)"
RTC_SETTIME_PLAIN = "rtc_settime ($fc4d02) entered, the capture's plain ST: -1 (R-BX4a-3)"
CALLS.update({
    GETTIME_MEGA: clock_call(GETTIME, a_mega_st(), MEGA_ST_LABEL),
    GETTIME_TICKED: clock_call(GETTIME, a_mega_st(reads={TICKED_REGISTER: TICKED_YEAR_TENS}), MEGA_ST_LABEL),
    GETTIME_ADD_NOT_OR: clock_call(GETTIME, a_mega_st(ADD_NOT_OR_DIGITS), MEGA_ST_LABEL),
    GETTIME_FLOATING: clock_call(GETTIME, a_mega_st(tuple(FLOATING_HIGH | digit for digit in gemdos_process.A_TIME)),
                                 MEGA_ST_LABEL),
    GETTIME_PLAIN: clock_call(GETTIME, gemdos_process.the_capture_s_plain_st(), PLAIN_ST_LABEL, stop=IKBD_GETTIME),
    SETTIME_MEGA: clock_call(SETTIME, a_mega_st(), MEGA_ST_LABEL, settime_pokes()),
    SETTIME_PLAIN: clock_call(SETTIME, gemdos_process.the_capture_s_plain_st(), PLAIN_ST_LABEL, settime_pokes(),
                              budget=IKBD_PACKET_INSNS),
    RTC_GETTIME_PLAIN: clock_call(RTC_GETTIME, gemdos_process.the_capture_s_plain_st(), PLAIN_ST_LABEL),
    RTC_SETTIME_PLAIN: clock_call(RTC_SETTIME, gemdos_process.the_capture_s_plain_st(), PLAIN_ST_LABEL, settime_pokes()),
})


# ---- BX4b: the plain ST's clock, the 6301's -----------------------------------------------------------------------------
# THE CLOCK PACKET'S HANDLER (R-BX4b-1, the user 2026-12-14): KBDVECS' clockvec run where the machine runs it — in the
# ACIA's interrupt, `isr_acia` ($fc29ce, the ROM's on both shores) entered over an exception frame (`frame`), its packet
# machine (`ikbdsys`, the ROM's) calling the snapshot's clockvec ($fc1f08: B3 stores it; ours through the jump laid there)
# once the packet's last byte is in. The 6301's bytes a Phase-16 sequence on the IKBD data port, one per pass of the
# handler's loop, the MFP's GPIP the matching sequence (the line held till the last), the MIDI chip interrupting with
# nothing to say (`test_bios_ikbd.real_vector_spec`'s shape). Its registers are no surface: the handler's `movem` / `rte`
# restores every one clockvec touches (the row's registers are its entry's, all 0: what is checked is the restore, not
# clockvec's own use of them) — the row holds the stamp, the wait's release and the stack.
ISR_SR = 0x2600                         # the ACIA's MFP interrupt taken: supervisor, IPL 6
IKBD_CLOCK_HEADER = 0xfc                # the 6301's time-of-day report: its header, six BCD bytes after it
CLOCK_PACKET_LABEL = "the capture's plain ST, the 6301 answering the clock (R-BX4b-1: its seven bytes on the IKBD data port)"
# R-BX4b-2: two packets — 1999-12-14 13:45:30, in range (the Gettime wait's stamp), and the same day in 1926: before 1980,
# its year less 80 a byte that wraps (`subi.b #80`), the stamp's year field what is left of it.
IN_RANGE_PACKET = (0x99, 0x12, 0x14, 0x13, 0x45, 0x30)
PRE_1980_PACKET = (0x26, 0x12, 0x14, 0x13, 0x45, 0x30)


def clock_packet(packet):
    """The ACIA's interrupt taken for the 6301's time-of-day report `packet` (six BCD bytes): one pass per byte, the
    header first."""
    sent = [IKBD_CLOCK_HEADER, *packet]
    line = [ACIA_LINE_ASSERTED] * (len(sent) - 1) + [ACIA_LINE_IDLE]
    chips = acia.both_chips(midi_status=acia.QUIET, ikbd_status=acia.READY, ikbd_data=sent)
    # A Phase-7 named slot: its constant through `hw_seed`, the routing `emu.seed_split` applies at the harness door.
    status = addrs.IKBD_ACIA_STATUS
    return Call(addrs.ISR_ACIA, {}, {}, addrs.ISR_ACIA, hw_seed={status: chips.pop(status)},
                io_seed={addrs.MFP_GPIP: line, addrs.MFP_ISRB: ISRB_HELD, **chips},
                port=IKBD_CLOCK_PACKET, frame=ISR_SR, label=CLOCK_PACKET_LABEL)


CLOCK_PACKET_IN_RANGE = "the clock packet's handler, 1999-12-14 13:45:30: the DOS stamp at $e50, the wait at $e92 released"
CLOCK_PACKET_PRE_1980 = "the clock packet's handler, a 1926 packet: the year less 80 wraps (`subi.b`), the stamp keeps it"
CALLS.update({
    CLOCK_PACKET_IN_RANGE: clock_packet(IN_RANGE_PACKET),
    CLOCK_PACKET_PRE_1980: clock_packet(PRE_1980_PACKET),
})


def packet_stamp(name=CLOCK_PACKET_IN_RANGE):
    """The DOS stamp the ROM's own handler leaves at $e50 for `name`'s packet — DERIVED, not written down (R-BX4b-2: the
    wait's stores the handler's, from one declaration, the packet): the first of `clockvec_stores`."""
    _stamp_at, _width, stamp = clockvec_stores(name)[0]
    return stamp


# THE IKBD'S GETTIME WAITS (R-BX-5): it sets $e92, asks the 6301, and spins on $e92 until the clock packet's handler —
# an interrupt, in a machine — stores the stamp and releases it. A LABELLED Phase-8 SCHEDULED WRITE stands for that
# interrupt at the poll: before $e92's SECOND read (the first sees the wait still set, so the spin is run), the
# handler's two stores, the stamp it leaves for the in-range packet (`packet_stamp`) and the release.
WAIT_POLL = 2                           # $e92's reads to the release: the `move.b #-1` writes it, the first `tst.b` spins


@functools.cache
def clockvec_stores(name=CLOCK_PACKET_IN_RANGE):
    """clockvec's stores on the ROM's own run of `name` — (address, width, value), in the order made: the ROM row's stores
    outside the stack at or past the stamp (the packet machine's own, its state and the packet's bytes, sit under it),
    held to be exactly the stamp's long and the wait's byte."""
    done, stamp, waiting = run(name), CONSTANTS["BX_IKBD_CLOCK_STAMP"], CONSTANTS["BX_IKBD_CLOCK_WAITING"]
    stores = tuple((at, width) for at, width in done.stored
                   if stamp <= at and not emu.STACK_GUARD_LO <= at < emu.STACK_TOP)
    assert stores == ((stamp, boot.LONG_BYTES), (waiting, 1)), f"clockvec's stores moved: {stores}"
    return tuple((at, width, int.from_bytes(done.machine.ram[at:at + width], "big")) for at, width in stores)


def clock_packet_schedule():
    """The handler's stores (`clockvec_stores`), scheduled at the wait's poll (`WAIT_POLL`), in its own order."""
    waiting = CONSTANTS["BX_IKBD_CLOCK_WAITING"]
    return tuple({"read": waiting, "nth": WAIT_POLL, "addr": at, "width": width, "value": value}
                 for at, width, value in clockvec_stores())


GETTIME_WAIT_WINDOW = "Gettime's wait"   # (`Call.window`): its frames under the send's settling `bsr`, past its stop rows'
GETTIME_WAIT = ("Gettime, the capture's plain ST: the IKBD's clock asked, the wait released by the clock packet's handler "
                "(R-BX-5: its two stores scheduled at the poll)")
# Settime's year byte: its BCD with $80 ADDED (a ROM bug kept) — for 2079 (BCD $99) the add CARRIES: X set on the way out.
CARRY_DOS_DATE = (99 << addrs.GEMDOS_DATE_YEAR_SHIFT) | (12 << addrs.GEMDOS_DATE_MONTH_SHIFT) | 14
SETTIME_PLAIN_CARRY = "Settime(2079-12-14 13:45:30), the capture's plain ST: the year's BCD $99 plus $80 carries (X set)"
CALLS.update({
    GETTIME_WAIT: clock_call(GETTIME, gemdos_process.the_capture_s_plain_st(), PLAIN_ST_LABEL, schedule=clock_packet_schedule,
                              window=GETTIME_WAIT_WINDOW),
    SETTIME_PLAIN_CARRY: clock_call(SETTIME, gemdos_process.the_capture_s_plain_st(), PLAIN_ST_LABEL,
                                    settime_pokes(CARRY_DOS_DATE), budget=IKBD_PACKET_INSNS),
})


# ---- PB1: Prtblk's output helpers, reached by the ROM's Prtblk (R-BX-9, R-PB-1..6; R-BX-7(a): small blocks, real drivers) ---
# Each row enters THE ROM'S PRTBLK (`$fc31fa`, ported at PB2) with D0 the entry and A5 0, as the XBIOS dispatcher's `jsr`
# leaves them (its A0, the entry too, and A1, savptr, are not staged: no ported path reads either first). The block's long
# at 4(sp), the block (`PRTBLK_BLOCK_FORMAT`: Prtblk copies its 30 bytes to `$2a50`) and the bytes it prints staged in the
# snapshot's empty TPA, `_dumpflg` 1 (the dump in progress: Scrdmp's default sets it so, and text mode prints while it
# holds) — in a band of their own above the stack (`staging.HIGH_BANDS`: the free TPA under it is Tier 3's blob's room on
# our shore, so a row reading it there would measure the blob's layout, `test_room_poison.py`). Its `bsr`s land on our
# jumps at put_char / put_string; ours reach the snapshot's drivers through prv_lst /
# prv_aux — PRT: idle (GPIP's BUSY bit clear, the strobe's PSG seeded, `PRINTER_PSG_SEED`), AUX: an empty transmitter.
PRTBLK = CONSTANTS["BX_ROM_PRTBLK"]
PRTBLK_BLOCK_FORMAT = ">IHHHHHHHIHHI"   # source, offset, width, height, left, right, srcres, dstres, palette, type, port, masks
PRTBLK_BAND_BYTES = 0x200
PRTBLK_BAND_AT = staging.HIGH_BANDS.claim(0xe7000, PRTBLK_BAND_BYTES, "test/bx.py: Prtblk's block, its pens and its source")
PRTBLK_BLOCK_AT = PRTBLK_BAND_AT                # the 30-byte block
PRTBLK_PALETTE_AT = PRTBLK_BAND_AT + 0x40       # the graphics block's sixteen pens (32 bytes)
PRTBLK_SOURCE_AT = PRTBLK_BAND_AT + 0x100       # the text's bytes, or the block's screen (16 bytes at most)
PRTBLK_PRINTING = 1                     # `_dumpflg` while a dump runs: text mode's `cmpi.w #1` before each byte
PORT_PRINTER, PORT_AUX = 0, 1           # the block's port word: 0 the printer (`$2a4e` := 1), 1 AUX:
TEXT_FIRST = ord("A")                   # the text's bytes: "ABC..."
RES_HIGH, DST_FINAL, TYPE_ATARI_MONO = 2, 0, 0
GRAPHICS_WIDTH, GRAPHICS_HEIGHT = 16, 8   # one high-resolution word a row: 24,970 instructions, 700 PSG events (R-PB-3)
GRAPHICS_SCREEN_BYTE, GRAPHICS_SCREEN_EVERY_THIRD = 0xa5, 0x3c   # dots set on every pass of the band's columns
GRAPHICS_PALETTE = struct.pack(">16H", 0x777, *[0] * 15)          # pen 0 white: the high-res background bit clear
PRINTER_SEEDS = dict(psg_seed=PRINTER_PSG_SEED, hw_seed={addrs.MFP_GPIP: GPIP_BUSY ^ 1})
PRINTER_BUSY_SEEDS = dict(psg_seed=PRINTER_PSG_SEED, hw_seed={addrs.MFP_GPIP: GPIP_BUSY})


def prtblk_call(block, source, seeds, port, label, pokes=(), d5=None, sr=None, **declared):
    """The ROM's Prtblk entered over `block` (its fields, `PRTBLK_BLOCK_FORMAT`) printing `source`, `seeds` the port's
    chips, `port` the helper the row exercises; D0 / A5 the dispatcher's (clock_call's precedent), D5 (PB2) a trap
    caller's where given (the dispatcher keeps it), and the entry SR where given (`machine_of` takes it from the
    registers: by default the trap caller's, CALLER_SR)."""
    staged = {PRTBLK_BLOCK_AT: struct.pack(PRTBLK_BLOCK_FORMAT, *block), PRTBLK_SOURCE_AT: source,
              addrs.SYSVAR_DUMPFLG: struct.pack(">h", PRTBLK_PRINTING), **case.args(">I", PRTBLK_BLOCK_AT), **dict(pokes)}
    registers = {"d0": PRTBLK, "a5": 0, **({"d5": d5} if d5 is not None else {}), **({"sr": sr} if sr is not None else {})}
    return Call(PRTBLK, registers, staged, PRTBLK, port=port, label=label, **seeds, **declared)


def text_block(count, port):
    """Text mode (height 0): `count` bytes from the source to `port`."""
    return (PRTBLK_SOURCE_AT, 0, count, 0, 0, 0, 0, 0, 0, 0, port, 0)


def text_call(count, port, label, first=TEXT_FIRST, tsr=None, **declared):
    """Prtblk in text mode, `count` bytes from `first` ("ABC..." by default) to `port` — the printer's chips, or AUX:'s
    TSR (`tsr`: by default empty, read three times a byte)."""
    seeds = PRINTER_SEEDS if port == PORT_PRINTER else dict(
        io_seed={addrs.MFP_TSR: tsr or [TSR_EMPTY] * (TSR_OUT_READS * count)} if count or tsr else None)
    return prtblk_call(text_block(count, port), bytes(range(first, first + count)), seeds, PRTBLK_PUT_CHAR, label,
                       **declared)


def graphics_call(seeds=None, label=None, **declared):
    """Prtblk on a 16x8 high-resolution block to the printer (Atari, monochrome, final): its escapes through put_string —
    `seeds` the printer's chips and `label` its machine's (by default idle)."""
    screen = bytes(GRAPHICS_SCREEN_EVERY_THIRD if at % 3 == 0 else GRAPHICS_SCREEN_BYTE
                   for at in range(GRAPHICS_WIDTH // 8 * GRAPHICS_HEIGHT))
    block = (PRTBLK_SOURCE_AT, 0, GRAPHICS_WIDTH, GRAPHICS_HEIGHT, 0, 0, RES_HIGH, DST_FINAL, PRTBLK_PALETTE_AT,
             TYPE_ATARI_MONO, PORT_PRINTER, 0)
    return prtblk_call(block, screen, seeds or PRINTER_SEEDS, PRTBLK_PUT_STRING, label or PRINTER_LABEL,
                       {PRTBLK_PALETTE_AT: GRAPHICS_PALETTE}, budget=IKBD_PACKET_INSNS, window=PRTBLK_GRAPHICS_WINDOW,
                       **declared)


# ALT-HELP AGAIN (R-BX-8): the keyboard's `addq.w #1,_dumpflg` on the 1 the dump runs under, a LABELLED Phase-8 SCHEDULED
# WRITE at text mode's test before the third byte — two printed, the dump abandoned (`_dumpflg` -1, D0 0).
ALT_HELP_AGAIN = PRTBLK_PRINTING + 1
ALT_HELP_AT_TEST = 3
# THE PRINTER BUSY (R-PB-4): prv_lst ($fc2090) waits on GPIP's BUSY bit for 6,000 ticks of `_hz_200` (its `cmpi.l`) past
# the tick it read on entry. A LABELLED Phase-8 SCHEDULED WRITE on `_hz_200` stands for the 30 s: the snapshot's tick plus
# the timeout, stored before the wait's first `move.l _hz_200,d3` — the driver answers 0, put_char -1, Prtblk -1.
PRINTER_TIMEOUT_TICKS = 6000
SNAPSHOT_HZ_200 = struct.unpack_from(">I", BASE_IMAGE, addrs.SYSVAR_HZ_200)[0]
HZ_200_READS_TO_THE_WAIT = 3            # the retry window's `move.l` ($fc209a), the wait's start ($fc20aa), its first poll


def alt_help_schedule():
    return ({"read": addrs.SYSVAR_DUMPFLG, "nth": ALT_HELP_AT_TEST, "addr": addrs.SYSVAR_DUMPFLG, "width": 2,
             "value": ALT_HELP_AGAIN},)


def printer_timeout_schedule():
    return ({"read": addrs.SYSVAR_HZ_200, "nth": HZ_200_READS_TO_THE_WAIT, "addr": addrs.SYSVAR_HZ_200,
             "width": boot.LONG_BYTES, "value": SNAPSHOT_HZ_200 + PRINTER_TIMEOUT_TICKS},)


# D0's HIGH WORD (review RPB1's B1): the ROM's path to AUX: moves only words and bytes into D0, so where the driver leaves
# D0 alone — the transmitter BUSY (prime's `tst.b TSR / bpl`: one TSR read a byte, AUX_XON_BUSY's io_seed shape) — the
# caller's high word comes back out of Prtblk: the dispatcher's D0 (`$00fc31fa`, every row's entry), under a byte >= $80
# (its sign extension a candidate for the high word too).
HIGH_BYTE = 0xc1
AUX_BUSY_LABEL = "the snapshot's RS232 driver, the transmitter BUSY (TSR read once a byte)"
PRINTER_LABEL = "the snapshot's printer driver, idle (GPIP's BUSY clear)"
PRINTER_BUSY_LABEL = "the snapshot's printer driver, the printer BUSY"
AUX_LABEL = "the snapshot's RS232 driver, an empty transmitter (TSR read three times a byte)"
PRTBLK_GRAPHICS_WINDOW = "Prtblk's graphics"   # (`Call.window`): its band loop's frames, under the text rows'
PRT_TEXT_ONE = "Prtblk, text mode: one byte to PRT: — the ROM's Prtblk through our put_char and lst_out"
PRT_TEXT_EIGHT = "Prtblk, text mode: eight bytes to PRT:"
AUX_TEXT_ONE = "Prtblk, text mode: one byte to AUX: — through our put_char and aux_out"
AUX_TEXT_EIGHT = "Prtblk, text mode: eight bytes to AUX:"
PRT_GRAPHICS = "Prtblk, a 16x8 high-resolution block to PRT: (Atari, final) — the escapes through our put_string"
PRT_ALT_HELP = ("Prtblk, text mode, eight bytes to PRT: with Alt-Help pressed again after the second (R-BX-8: `_dumpflg` "
                "written at its third test) — the dump abandoned")
PRT_TIMED_OUT = ("Prtblk, text mode, one byte to PRT: with the printer BUSY — the driver's timeout on `_hz_200` (R-PB-4: "
                 "scheduled at its wait), put_char -1, Prtblk -1")
AUX_TEXT_BUSY = ("Prtblk, text mode: $c1 to AUX: with the transmitter busy — the byte left in the ring, D0's high word the "
                 "dispatcher's carried through (review RPB1's B1)")
PRT_GRAPHICS_TIMED_OUT = ("Prtblk, the 16x8 block to PRT: with the printer BUSY — the first escape's first byte times out "
                          "(R-PB-4), put_string -1, Prtblk -1")
CALLS.update({
    PRT_TEXT_ONE: text_call(1, PORT_PRINTER, PRINTER_LABEL),
    PRT_TEXT_EIGHT: text_call(8, PORT_PRINTER, PRINTER_LABEL),
    AUX_TEXT_ONE: text_call(1, PORT_AUX, AUX_LABEL),
    AUX_TEXT_EIGHT: text_call(8, PORT_AUX, AUX_LABEL),
    PRT_GRAPHICS: graphics_call(masked=A1_MASKED),
    PRT_ALT_HELP: text_call(8, PORT_PRINTER, PRINTER_LABEL, schedule=alt_help_schedule()),
    PRT_TIMED_OUT: prtblk_call(text_block(1, PORT_PRINTER), bytes([TEXT_FIRST]), PRINTER_BUSY_SEEDS, PRTBLK_PUT_CHAR,
                               PRINTER_BUSY_LABEL, schedule=printer_timeout_schedule()),
    AUX_TEXT_BUSY: text_call(1, PORT_AUX, AUX_BUSY_LABEL, first=HIGH_BYTE, tsr=[TSR_SENDING]),
    PRT_GRAPHICS_TIMED_OUT: graphics_call(PRINTER_BUSY_SEEDS, PRINTER_BUSY_LABEL, schedule=printer_timeout_schedule(),
                                          masked=D1_MASKED),
})

# ---- PB2: PRTBLK'S OWN ARMS, through OUR Prtblk (R-PB-1..6, R-PB2-1) ---------------------------------------------------------
# Every row above runs our Prtblk too, now that it is ported (its jump at `$fc31fa`). These reach the arms the nine do not,
# each through mechanisms the rows already use: the block's fields, its pens and source and masks in the claimed band, the
# entry registers the dispatcher leaves, and R-PB-4's labelled schedule on `_hz_200` — at the printer's RETRY WINDOW for a
# refusal at a chosen byte (the driver answers 0 at once while `_hz_200` is within 1,000 ticks of its last timeout, `$e84`:
# `_hz_200` := 0 at the byte's first read, `$fc209a`; an idle printer's driver reads it twice a byte, `$fc209a` / `$fc20aa`).
PRTBLK_MASKS_AT = PRTBLK_BAND_AT + 0x60         # a block's own halftone masks (18 bytes: the ROM's table's span, $fd2f7e on)
RES_LOW, RES_MEDIUM = 0, 1
DST_DRAFT = 1
TYPE_ATARI_COLOUR, TYPE_DAISY, TYPE_EPSON = 1, 2, 3
PORT_REFUSED = 2                        # past AUX: (`cmpi.w #1 / bls`)
CALLERS_D5 = 0x80001234                 # a trap caller's D5 (the dispatcher keeps it): the ROM's argument slot at entry, so
                                        # the flags its exit's `tst.l (sp)+` leaves before any call (N set)
HZ_200_READS_A_BYTE = 2
RETRY_WINDOW_TICK = 0                   # `_hz_200` := 0: `- $e84` (0) under the driver's 1,000
PRINTER_REFUSES_LABEL = "the snapshot's printer driver, idle — then inside its retry window at the chosen byte (R-PB-4's schedule)"


def printer_refuses_at(byte):
    """R-PB-4's schedule at the printer's retry window: the `byte`th byte (1-based) the dump sends is refused at once."""
    return ({"read": addrs.SYSVAR_HZ_200, "nth": HZ_200_READS_A_BYTE * (byte - 1) + 1, "addr": addrs.SYSVAR_HZ_200,
             "width": boot.LONG_BYTES, "value": RETRY_WINDOW_TICK},)


def screen_of(width, height, planes, left=0, right=0, pattern=None):
    """A source of `height` lines in the ROM's line geometry (`(left + width + right) * planes / 16` words a line), each
    word `pattern(line, word)` (by default the 16x8 block's bytes)."""
    words = (left + width + right) * planes // 16
    pattern = pattern or (lambda line, word: (GRAPHICS_SCREEN_EVERY_THIRD << 8 | GRAPHICS_SCREEN_BYTE) ^ (line * 0x1111 + word))
    return b"".join(struct.pack(">H", pattern(line, word) & WORD_MASK) for line in range(height) for word in range(words))


def low_res_pens(line, word):
    """Low res, 16 pixels a line in four interleaved plane words: pixel x of line y the pen (8y + x) mod 16."""
    plane, pixels = word % 4, word // 4
    return sum(1 << (15 - x) for x in range(16) if ((8 * line + 16 * pixels + x) % 16) >> plane & 1)


def medium_res_pens(line, word):
    """Medium res, two plane words a group of 16: pixel x of line y the pen (x + y) mod 4."""
    plane, pixels = word % 2, word // 2
    return sum(1 << (15 - x) for x in range(16) if ((16 * pixels + x + line) % 4) >> plane & 1)


# Sixteen pens over every arm of the reduction: white, black, a grey, each component alone and in pairs, dark red-green
# ($641, $660: hues 6 under white), bright red-green ($750, top 8), and $726, whose luminance (394) sits within a red
# weight of the next hundred — a weight one off moves its floor.
MIXED_PALETTE = struct.pack(">16H", 0x777, 0x000, 0x333, 0x700, 0x070, 0x007, 0x770, 0x077, 0x707, 0x660, 0x641, 0x750,
                            0x765, 0x726, 0x123, 0xfff)
CLEAR_BACKGROUND_PALETTE = struct.pack(">16H", 0x776, *[0] * 15)   # palette 0's bit 0 clear: high res's background 0
OWN_MASKS = bytes((0x81, 0x42, 0x24, 0x18, 0xff, 0x00, 0x55, 0xaa, 0x0f, 0xf0, 0x33, 0xcc, 0x01, 0x80, 0x7e, 0xe7, 0x11, 0x88))


PLANES_OF = {RES_LOW: CONSTANTS["BX_PRTBLK_LOW_PLANES"], RES_MEDIUM: CONSTANTS["BX_PRTBLK_MEDIUM_PLANES"],
             RES_HIGH: CONSTANTS["BX_PRTBLK_HIGH_PLANES"]}


def prtblk_graphics(width, height, res=RES_HIGH, kind=TYPE_ATARI_MONO, dest=DST_FINAL, offset=0, left=0, right=0, source=None,
                    screen=None, palette=GRAPHICS_PALETTE, masks=None, port=PORT_PRINTER, seeds=None, label=None,
                    masked=A1_MASKED, **declared):
    """Prtblk over a graphics block: its fields, its screen (by default `screen_of`), its pens, its own masks if given
    (else the ROM's default: the trim) — to the printer, idle unless `seeds` says otherwise. A1 MASKED by default
    (R-PB2-1): the band loop's own table pointer, which the ROM leaves there and ours does not hold."""
    planes = PLANES_OF.get(res, CONSTANTS["BX_PRTBLK_HIGH_PLANES"])
    source = PRTBLK_SOURCE_AT if source is None else source
    screen = screen_of(width, height, planes, left, right) if screen is None else screen
    block = (source, offset, width, height, left, right, res, dest, PRTBLK_PALETTE_AT, kind, port,
             PRTBLK_MASKS_AT if masks else 0)
    pokes = {PRTBLK_PALETTE_AT: palette, **({PRTBLK_MASKS_AT: masks} if masks else {})}
    staged_screen = screen if source == PRTBLK_SOURCE_AT else bytes(source - PRTBLK_SOURCE_AT) + screen
    return prtblk_call(block, staged_screen, seeds or PRINTER_SEEDS, PRTBLK, label or PRINTER_LABEL, pokes,
                       budget=IKBD_PACKET_INSNS, window=PRTBLK_GRAPHICS_WINDOW, masked=masked, **declared)


def refused_block(sr=None, **fields):
    """A one-row high-res block with one field past its range: refused before any output (entered at SR `sr` if given)."""
    block = dict(source=PRTBLK_SOURCE_AT, offset=0, width=8, height=1, left=0, right=0, res=RES_HIGH, dest=DST_FINAL,
                 palette=PRTBLK_PALETTE_AT, kind=TYPE_ATARI_MONO, port=PORT_PRINTER, masks=0)
    block.update(fields)
    return prtblk_call(tuple(block.values()), b"", PRINTER_SEEDS, PRTBLK, PRINTER_LABEL, d5=CALLERS_D5, sr=sr)


TWO_BANDS = 16                          # high res: two full bands of eight rows
ALT_HELP_AT_SECOND_BAND = 2             # `_dumpflg`'s second test: the band loop's top, before its second band
FULL_AND_SHORT = 12                     # ...a full band, then a short one of four (its line feeds the short band's)
SHORT_BAND = 4
COLOUR_ROWS, COLOUR_WIDTH = 1, 8        # a colour block's three passes inside R-PB-3's 60,000: 16x1 through the trim is over
HIGH_WIDTH = 16                         # high res: one word a line (`(left + width + right) / 16`)
TRIM_WIDTH = 24                         # the trim's first column, `width / 16 - 1` words in at bit `15 - width % 16`: word 0's
TRIM_LINE = (0x00ff, 0xfffe)            # bit 8 — its bits 8..15 blank (a pen not the background's), then back across the word
TRIM_BLANK_COLUMNS = 9                  # boundary to the word before (the line above's last: bit 0 blank, bit 1 not)


def trim_screen():
    """The trim's staging: the 24-wide lines (32 with the right margin), the source two bytes in (the word before row 0's
    the band's zeros, blank)."""
    return b"".join(struct.pack(">2H", *TRIM_LINE) for _line in range(8))


REFUSED_PORT = "Prtblk, port 2: refused before any output — D0 -1, the flags the caller's D5's (the slot's `tst.l`)"
REFUSED_TYPE = "Prtblk, type 4: refused (-1) before the flags"
REFUSED_DEST = "Prtblk, destination resolution 2: refused (-1)"
REFUSED_RES = "Prtblk, source resolution 3: refused (-1)"
REFUSED_OFFSET = "Prtblk, offset 8: refused (-1)"
REFUSED_DAISY = "Prtblk, type 2 (daisy wheel): refused (-1) after the flags are set"
# X SET AT ENTRY (review RPB3's B1): the ROM's block copy ends in `subq.w #1,d7` (`$fc3212`, its count 1 -> 0), so X is 0 by
# its first refusal whatever the caller left; a caller's X — the default's `lsr.w #4` leaves the DRAFT bit there — must
# not come out of ours. The trap caller's SR with X set (`machine_of` takes the entry SR from the registers).
REFUSED_TYPE_X = "Prtblk, type 4, entered with X set: refused (-1) before the flags, X the copy's (cleared)"
AUX_TEXT_NONE = "Prtblk, text mode, no bytes to AUX: — D0 the dispatcher's high word over 0, the flags the caller's D5's"
G_DRAFT = "Prtblk, a 16x8 high-res block to PRT:, draft: two passes"
G_EPSON = "Prtblk, a 16x8 high-res block to PRT:, Epson: half the bytes a column, an odd column's last byte again"
G_EPSON_DRAFT = "Prtblk, the 16x8 block to PRT:, Epson asked draft: printed final"
G_LOW = "Prtblk, a 16x4 low-res block to PRT:, mono: sixteen pens' luminance, the trim through the pens' floors"
G_MEDIUM = "Prtblk, a 16x4 medium-res block to PRT:, mono: two planes"
G_COLOUR = "Prtblk, an 8x1 low-res block to PRT: through its own masks, colour: three passes, yellow / magenta / cyan, the black ribbon after"
G_COLOUR_HIGH = "Prtblk, a 16x8 high-res block to PRT:, colour asked: high res prints one pass, no ribbon"
G_MASKS = "Prtblk, the 16x8 high-res block to PRT: through its own masks — no trim"
G_ODD = "Prtblk, a 16x8 high-res block to PRT: from an odd source at offset 3, margins left and right"
G_BANDS = "Prtblk, a 16x12 high-res block to PRT:: a full band, then a short band's line feeds"
G_EPSON_SHORT = "Prtblk, a 16x4 high-res block to PRT:, Epson: one short band, Epson's line feeds"
G_TRIM = "Prtblk, a 24x8 high-res block to PRT:: the trim's nine blank columns, back across a word boundary"
G_ALL_BLANK = "Prtblk, a blank 16x8 high-res block to PRT:: every column trimmed, a count of 0"
G_BACKGROUND = "Prtblk, the 16x8 high-res block to PRT: with palette 0's bit clear: the background pen 0"
G_ALT_HELP = ("Prtblk, a 16x16 high-res block to PRT: with Alt-Help pressed again before its second band (R-BX-8: `_dumpflg` "
              "written at its second test) — the trailer, D0 0")
CALLS.update({
    REFUSED_PORT: refused_block(port=PORT_REFUSED),
    REFUSED_TYPE: refused_block(kind=TYPE_EPSON + 1),
    REFUSED_DEST: refused_block(dest=DST_DRAFT + 1),
    REFUSED_RES: refused_block(res=RES_HIGH + 1),
    REFUSED_OFFSET: refused_block(offset=CONSTANTS["BX_PRTBLK_MAX_OFFSET"] + 1),
    REFUSED_DAISY: refused_block(kind=TYPE_DAISY),
    REFUSED_TYPE_X: refused_block(kind=TYPE_EPSON + 1, sr=CALLER_SR | SR_EXTEND),
    AUX_TEXT_NONE: text_call(0, PORT_AUX, AUX_LABEL, d5=CALLERS_D5),
    G_DRAFT: prtblk_graphics(HIGH_WIDTH, 8, dest=DST_DRAFT),
    G_EPSON: prtblk_graphics(HIGH_WIDTH, 8, kind=TYPE_EPSON),
    G_EPSON_DRAFT: prtblk_graphics(HIGH_WIDTH, 8, kind=TYPE_EPSON, dest=DST_DRAFT),
    G_LOW: prtblk_graphics(HIGH_WIDTH, 4, res=RES_LOW, screen=screen_of(HIGH_WIDTH, 4, 4, pattern=low_res_pens),
                           palette=MIXED_PALETTE),
    G_MEDIUM: prtblk_graphics(HIGH_WIDTH, 4, res=RES_MEDIUM, screen=screen_of(HIGH_WIDTH, 4, 2, pattern=medium_res_pens),
                              palette=MIXED_PALETTE),
    G_COLOUR: prtblk_graphics(COLOUR_WIDTH, COLOUR_ROWS, res=RES_LOW, kind=TYPE_ATARI_COLOUR, right=COLOUR_WIDTH, masks=OWN_MASKS,
                              screen=screen_of(COLOUR_WIDTH, COLOUR_ROWS, 4, right=COLOUR_WIDTH, pattern=low_res_pens),
                              palette=MIXED_PALETTE),
    G_COLOUR_HIGH: prtblk_graphics(HIGH_WIDTH, 8, kind=TYPE_ATARI_COLOUR),
    G_MASKS: prtblk_graphics(HIGH_WIDTH, 8, masks=OWN_MASKS),
    G_ODD: prtblk_graphics(HIGH_WIDTH, 8, offset=3, left=8, right=8, source=PRTBLK_SOURCE_AT + 1),
    G_BANDS: prtblk_graphics(HIGH_WIDTH, FULL_AND_SHORT),
    G_EPSON_SHORT: prtblk_graphics(HIGH_WIDTH, SHORT_BAND, kind=TYPE_EPSON),
    G_TRIM: prtblk_graphics(TRIM_WIDTH, 8, right=8, source=PRTBLK_SOURCE_AT + 2, screen=trim_screen()),
    G_ALL_BLANK: prtblk_graphics(HIGH_WIDTH, 8, screen=bytes(2 * 8), masked={}),   # (no column: A1 never the table's)
    G_BACKGROUND: prtblk_graphics(HIGH_WIDTH, 8, palette=CLEAR_BACKGROUND_PALETTE),
    G_ALT_HELP: prtblk_graphics(HIGH_WIDTH, TWO_BANDS, schedule=({"read": addrs.SYSVAR_DUMPFLG, "nth": ALT_HELP_AT_SECOND_BAND,
                                                        "addr": addrs.SYSVAR_DUMPFLG, "width": 2, "value": ALT_HELP_AGAIN},)),
})

# EACH OUTPUT'S REFUSAL (R-PB-4's schedule at the retry window, `printer_refuses_at`): the byte, counted in the ROM's own
# stream for the block (`test_bx` reads the stream off the ROM's run and pins each site's byte) — Prtblk -1 after each but
# the trailer's and the colour end's, whose answers it does not test (D0 the refused put_string's high word, `_dumpflg` -1).
ATARI_BLOCK = dict(width=HIGH_WIDTH, height=8)          # PRT_GRAPHICS's: ESC Y, NLO, NHI, 32 data, CR, feeds, the trailer
COLOUR_BLOCK = dict(width=COLOUR_WIDTH, height=COLOUR_ROWS, res=RES_LOW, kind=TYPE_ATARI_COLOUR, right=COLOUR_WIDTH,
                    masks=OWN_MASKS, palette=MIXED_PALETTE)   # G_COLOUR's: three passes, each its ribbon's escape first
HELD = {}                               # a refusal before the band loop's first column: A1 not yet its table's
FIRST_COLUMN_BYTE = 5                   # past the graphics escape's two bytes and its count's two
# (the retry window's refusal writes D0 / D2 alone: D1 is the column's own shift count, Prtblk's, on the ROM's shore)
FIRST_COLUMN_MASKED = {**D1_MASKED, **A1_MASKED}
REFUSED_AT = {  # name: (the block, the refused byte[, the masked registers: by default A1_MASKED])
    "the graphics escape's second byte": (ATARI_BLOCK, 2, HELD),
    "the count's low byte": (ATARI_BLOCK, 3, HELD),
    "the count's high byte": (ATARI_BLOCK, 4, HELD),
    "the first column's first byte": (ATARI_BLOCK, FIRST_COLUMN_BYTE, FIRST_COLUMN_MASKED),
    "the pass's CR": (ATARI_BLOCK, 37),
    "the pass's feed escape": (ATARI_BLOCK, 38),
    "the pass's line feed": (ATARI_BLOCK, 41),
    "the final feed's escape": (ATARI_BLOCK, 42),
    "the final feed's line feed": (ATARI_BLOCK, 45),
    "the band's feed escape": (ATARI_BLOCK, 46),
    "the band feed's line feed": (ATARI_BLOCK, 48),
    "the trailer (not tested)": (ATARI_BLOCK, 49),
    "Epson's odd column's repeated byte": (dict(width=HIGH_WIDTH, height=8, kind=TYPE_EPSON), 7),
    "the short band's feed escape": (dict(width=HIGH_WIDTH, height=SHORT_BAND, kind=TYPE_EPSON), 122),
    "the short band's line feed": (dict(width=HIGH_WIDTH, height=SHORT_BAND, kind=TYPE_EPSON), 125),
    "the colour escape": (COLOUR_BLOCK, 1),
    "the magenta escape": (COLOUR_BLOCK, 41),
    "the cyan escape": (COLOUR_BLOCK, 81),
    "the colour end (not tested)": (COLOUR_BLOCK, 139),
}


def refused_graphics(width, height, byte, **fields):
    screen = (screen_of(width, height, 4, right=fields["right"], pattern=low_res_pens) if fields.get("res") == RES_LOW
              else None)
    return prtblk_graphics(width, height, screen=screen, label=PRINTER_REFUSES_LABEL, schedule=printer_refuses_at(byte),
                           **fields)


REFUSED_SITES = {f"Prtblk, the printer refusing {site} (byte {byte}; R-PB-4's retry window)":
                 refused_graphics(**block, byte=byte, masked=masked[0] if masked else A1_MASKED)
                 for site, (block, byte, *masked) in REFUSED_AT.items()}
CALLS.update(REFUSED_SITES)

# BOTH DARK ARMS (review RPB2's B1): G_COLOUR's 8x1 shape, its eight pixels pens 0-7 — dark red-green ($660, $641: hue 6
# under white) twice each, then black and the primaries — so the magenta and the cyan pass each take their dark row's
# `andi` (DARK_DOT_ONE / DARK_DOT_OTHER) as well as the plain one — through DARK_MASKS, whose pairs for those pens'
# floors (0, 1) hold bit 0 and bit 2 apart in both bytes, and whose pairs for the tops OR-ed over them (7, 8) hold neither:
# each `andi` operand shows (under OWN_MASKS a swapped or lost operand left everything equal). Pen 8 blue: the 1x2 row's
# second line (pixel 0 pen 8) runs OUR colour loop's second row — GCC's rotated loop head, which a one-row band never
# reaches — on a hue whose yellow test is not its first row's. (The last pen, $123, is CLAMPED_LOW's: see there.)
DARK_RED_GREEN_PALETTE = struct.pack(">16H", 0x660, 0x641, 0x660, 0x641, 0x000, 0x700, 0x070, 0x007, 0x007, *[0x777] * 6, 0x123)
DARK_FLOOR_PAIRS, DARK_TOP_PAIRS = bytes((0x81, 0x44, 0x84, 0x41)), bytes((0x40, 0x80, 0x10, 0x20))
DARK_MASKS = DARK_FLOOR_PAIRS + OWN_MASKS[len(DARK_FLOOR_PAIRS):-len(DARK_TOP_PAIRS)] + DARK_TOP_PAIRS
TWO_COLOUR_ROWS, ONE_COLUMN = 2, 1      # the cheapest colour band of two rows: one column, the word's other fifteen right
G_COLOUR_DARK = "Prtblk, the 8x1 low-res colour block to PRT: over dark red-green pens: the magenta and cyan passes' dark rows"
G_COLOUR_TWO_ROWS = "Prtblk, a 1x2 low-res colour block to PRT: over dark red-green pens: the colour pass's second row"


def colour_graphics(width, height, palette):
    """A colour block of COLOUR_BLOCK's kind `width` x `height` through DARK_MASKS, its line padded right to a word, pens
    `low_res_pens`."""
    right = HIGH_WIDTH - width
    return prtblk_graphics(**{**COLOUR_BLOCK, "width": width, "height": height, "right": right, "palette": palette,
                              "masks": DARK_MASKS},
                           screen=screen_of(width, height, CONSTANTS["BX_PRTBLK_LOW_PLANES"], right=right, pattern=low_res_pens))


CALLS[G_COLOUR_DARK] = colour_graphics(COLOUR_WIDTH, COLOUR_ROWS, DARK_RED_GREEN_PALETTE)
CALLS[G_COLOUR_TWO_ROWS] = colour_graphics(ONE_COLUMN, TWO_COLOUR_ROWS, DARK_RED_GREEN_PALETTE)

# THE WIDTH CLAMPS AND THE COUNT'S HIGH BYTE (review RPB2's B1): both settled before the first column, so a block too wide
# for R-PB-3's budget run whole is refused at its first column's first byte — the escape and the count sent, nothing more.
# Each through its own masks (no trim: the count the width's). CLAMPED_LOW's palette ends in a pen not white ($123), so
# the mono reduction leaves through its luminance arm — our code's second loop exit, which MIXED_PALETTE's white last
# pen never takes.
WIDE_COUNT = "Prtblk, a 128x1 high-res block to PRT: refused at its first column: the count 256, its high byte 1"
CLAMPED_LOW = "Prtblk, a 400x1 low-res block to PRT: refused at its first column: the width clamped to 320, the count 1,280"
CLAMPED_HIGH = "Prtblk, a 700x1 high-res block to PRT: refused at its first column: the width clamped to 640, the count 1,280"
WIDE_COUNT_COLUMNS = 128                # high res two bytes a column: a count of 256, past its low byte
WIDER_THAN_LOW, WIDER_THAN_ANY = 400, 700   # past each clamp (320, 640)
WIDE_BLOCKS = {  # name: the block's fields
    WIDE_COUNT: dict(width=WIDE_COUNT_COLUMNS, height=1),
    CLAMPED_LOW: dict(width=WIDER_THAN_LOW, height=1, res=RES_LOW, right=0, palette=DARK_RED_GREEN_PALETTE),
    CLAMPED_HIGH: dict(width=WIDER_THAN_ANY, height=1),
}
CALLS.update({name: refused_graphics(**block, byte=FIRST_COLUMN_BYTE, masks=OWN_MASKS, masked=FIRST_COLUMN_MASKED)
              for name, block in WIDE_BLOCKS.items()})

# ---- PB3: SCR_DUMP'S DEFAULT ($fc0d62), `scrdump.S`, the ROM's bytes, through our jump to our Prtblk (R-PB3-1..7) --------
# R-PB3-1: no full screen — the default dumps THE SNAPSHOT'S WHOLE SCREEN, so each row is cut at the dump's first or fifth
# byte by R-PB-4's retry window (the escape's first byte; the first column's); where the configuration is one Prtblk
# refuses (daisy, a type `$ff`) it ends before any byte. Entered as Scrdmp's `jsr ($502)` leaves it (A0 the default's
# entry, D0 Scrdmp's: the XBIOS dispatcher's), its machine the configuration (`$e90`) and `sshiftmd` poked, and THE
# SHIFTER'S PALETTE DECLARED (R-PB3-5: `io_seed`, 32 bytes, or high res's one word — the block's palette is the registers).
# R-PB3-4 / R-PB3-6: the registers a row does not hold, each labelled — Prtblk's own D1 / A1 (R-PB2-1's, extended), and A0
# where Prtblk ends before writing it: the default's own sizes table, the ROM's and ours (`test_bx` pins the pair).
SCR_DUMP_MASK_LABEL = "R-PB2-1, R-PB3-4: XBIOS trap scratch, Prtblk's internal D1/A1 under scr_dump's default"
SIZES_MASK_LABEL = "R-PB3-6: XBIOS trap scratch, the default's own sizes table (the ROM's $fc0de6, ours relocated)"
DEFAULT_A1, DEFAULT_D1 = {"a1": SCR_DUMP_MASK_LABEL}, {"d1": SCR_DUMP_MASK_LABEL}
DEFAULT_D1_A1, DEFAULT_A0 = {**DEFAULT_D1, **DEFAULT_A1}, {"a0": SIZES_MASK_LABEL}
SCR_DUMP_FIRST_BYTE = 1                 # the graphics escape's (or the colour pass's ribbon escape's) first byte
PRTCNF_DAISY, PRTCNF_NONE = 1, (3, 5, 6, 7)                     # the configurations the types table makes daisy, or `$ff`
PRTCNF_COLOUR, PRTCNF_EPSON = 2, 4
PRTCNF_DRAFT = 1 << CONSTANTS["BX_PRTCNF_DRAFT_BIT"]
PRTCNF_AUX = 1 << addrs.PRINTER_CONFIG_SERIAL_BIT
PRTCNF_SINGLE_SHEETS = 1 << CONSTANTS["BX_PRTCNF_SINGLE_SHEETS_BIT"]
BLACK_BACKGROUND_PALETTE = struct.pack(">16H", 0x000, *[0x777] * 15)   # pen 0 black: the snapshot's blank screen is dots
HIGH_RES_PALETTE_WORDS, PALETTE_WORDS = 1, 16                  # R-PB3-5: what Prtblk reads of the registers, by resolution
SCR_DUMP_LABEL = PRINTER_REFUSES_LABEL + "; the shifter's palette declared (R-PB3-5)"
SCR_DUMP_ENDED_LABEL = "the snapshot's printer driver, idle (nothing sent); the shifter's palette declared (R-PB3-5)"
SCR_DUMP_TRAILER_LABEL = ("the snapshot's printer driver, idle (the trailer alone sent: Alt-Help again, R-BX-8); the shifter's "
                          "palette declared (R-PB3-5)")


def shifter_palette(res):
    """R-PB3-5: the shifter's palette registers declared — high res's background word (white: its bit 0 set, as
    GRAPHICS_PALETTE's), or every colour res's pen (pen 0 black, BLACK_BACKGROUND_PALETTE)."""
    palette, words = ((GRAPHICS_PALETTE, HIGH_RES_PALETTE_WORDS) if res == RES_HIGH
                      else (BLACK_BACKGROUND_PALETTE, PALETTE_WORDS))
    return {addrs.SHIFTER_PALETTE + at: palette[at] for at in range(words * boot.WORD_BYTES)}


def scr_dump_pokes(res, config, dumpflg=None):
    return {addrs.SYSVAR_SSHIFTMD: bytes([res]), addrs.PRINTER_CONFIG: struct.pack(">H", config),
            **({addrs.SYSVAR_DUMPFLG: struct.pack(">h", dumpflg)} if dumpflg is not None else {})}


def scr_dump_call(res, config, masked, byte=None, pokes=(), label=None, seeds=None, **declared):
    """The default entered over `res` and `config`, the printer refusing at `byte` (none: the dump ends before a byte)."""
    return Call(SCR_DUMP, {"d0": addrs.XBIOS_SCRDMP, "a0": SCR_DUMP}, {**scr_dump_pokes(res, config), **dict(pokes)}, SCR_DUMP,
                io_seed={**shifter_palette(res), **declared.pop("io_seed", {})},
                schedule=printer_refuses_at(byte) if byte else declared.pop("schedule", None),
                budget=IKBD_PACKET_INSNS, label=label or (SCR_DUMP_LABEL if byte else SCR_DUMP_ENDED_LABEL), masked=masked,
                **(PRINTER_SEEDS if seeds is None else seeds), **declared)


RES_NAMES = {RES_LOW: "low", RES_MEDIUM: "medium", RES_HIGH: "high"}
# R-PB3-1's cuts, per resolution: the registers each leaves apart (the first byte's refusal before the band loop's first
# column but in high res, where D1 is already the trim's; the fifth's in the first column, D1 and A1 Prtblk's).
DEFAULT_CUTS = {(RES_LOW, SCR_DUMP_FIRST_BYTE): DEFAULT_A1, (RES_MEDIUM, SCR_DUMP_FIRST_BYTE): DEFAULT_A1,
                (RES_HIGH, SCR_DUMP_FIRST_BYTE): DEFAULT_D1,
                **{(res, FIRST_COLUMN_BYTE): DEFAULT_D1_A1 for res in RES_NAMES}}
DEFAULT_ROW_NAMES = {(res, byte): f"scr_dump's default, {RES_NAMES[res]} res, the printer refusing byte {byte} (R-PB3-1)"
                     for res, byte in DEFAULT_CUTS}
DEFAULT_ROWS = {DEFAULT_ROW_NAMES[res, byte]: scr_dump_call(res, 0, masked, byte)
                for (res, byte), masked in DEFAULT_CUTS.items()}
SD_DRAFT = "scr_dump's default, high res, configured draft: refused at byte 5"
SD_EPSON = "scr_dump's default, high res, configured Epson: refused at byte 5"
SD_COLOUR = "scr_dump's default, low res, configured colour: the yellow pass refused at byte 5"
SD_DAISY = "scr_dump's default, configured daisy wheel: Prtblk refuses it before any byte (A0 the sizes table's)"
SD_AUX_DAISY = "scr_dump's default, configured daisy wheel on AUX:: refused before any byte"
SD_AUX_NONE = "scr_dump's default, configuration 3 on AUX:: type $ff, refused before any byte"
SD_DRAFT_NONE = ("scr_dump's default, configured draft with a type $ff (`$0b`): refused before any byte — X the DRAFT bit "
                 "the default's `lsr.w #4` shifts out, until Prtblk's copy clears it (review RPB3's B1)")
SD_SINGLE_SHEETS = ("scr_dump's default, configured daisy wheel on single sheets: the bit past AUX:'s in no field (the port "
                    "the AUX: bit alone), refused before any byte")
SD_NONE = {config: f"scr_dump's default, configuration {config}: type $ff, refused before any byte" for config in PRTCNF_NONE}
CALLS.update({
    **DEFAULT_ROWS,
    SD_DRAFT: scr_dump_call(RES_HIGH, PRTCNF_DRAFT, DEFAULT_D1_A1, FIRST_COLUMN_BYTE),
    SD_EPSON: scr_dump_call(RES_HIGH, PRTCNF_EPSON, DEFAULT_D1_A1, FIRST_COLUMN_BYTE),
    SD_COLOUR: scr_dump_call(RES_LOW, PRTCNF_COLOUR, DEFAULT_A1, FIRST_COLUMN_BYTE),
    SD_DAISY: scr_dump_call(RES_HIGH, PRTCNF_DAISY, DEFAULT_A0),
    **{name: scr_dump_call(RES_HIGH, config, DEFAULT_A0) for config, name in SD_NONE.items()},
    SD_AUX_DAISY: scr_dump_call(RES_HIGH, PRTCNF_AUX | PRTCNF_DAISY, DEFAULT_A0, seeds={}),
    SD_AUX_NONE: scr_dump_call(RES_HIGH, PRTCNF_AUX | PRTCNF_NONE[0], DEFAULT_A0, seeds={}),
    SD_DRAFT_NONE: scr_dump_call(RES_HIGH, PRTCNF_DRAFT | PRTCNF_NONE[0], DEFAULT_A0),
    SD_SINGLE_SHEETS: scr_dump_call(RES_HIGH, PRTCNF_SINGLE_SHEETS | PRTCNF_DAISY, DEFAULT_A0),
})

# ALT-HELP AGAIN ON AUX: (R-BX-8; AUX: graphics unpinned, R-PB3-1: AUX: cannot refuse, so a screen to AUX: runs whole):
# `_dumpflg` 2 at Prtblk's first test of it, the band loop's top — the dump abandoned before its first column, the trailer
# alone sent, down the RS232 driver into an empty transmitter (BX1b's TSR seeds).
SD_AUX_ABANDONED = ("scr_dump's default, high res to AUX:, Alt-Help pressed again at Prtblk's first test (R-BX-8): the "
                    "trailer alone, to an empty transmitter")
PRTBLK_FIRST_DUMPFLG_TEST = 1
TRAILER_BYTES = 2                       # ESC 2 (`$fd2fba`, the spacing restored): AUX:'s output on the abandoned dump


def alt_help_again_at(test):
    """R-BX-8's labelled write: `_dumpflg` 2 (the keyboard's `addq.w #1` on the dump's 1) at its `test`th read."""
    return ({"read": addrs.SYSVAR_DUMPFLG, "nth": test, "addr": addrs.SYSVAR_DUMPFLG, "width": 2, "value": ALT_HELP_AGAIN},)


CALLS[SD_AUX_ABANDONED] = scr_dump_call(RES_HIGH, PRTCNF_AUX, {}, label=AUX_LABEL + "; the shifter's palette declared (R-PB3-5)",
                                        seeds={}, schedule=alt_help_again_at(PRTBLK_FIRST_DUMPFLG_TEST),
                                        io_seed={addrs.MFP_TSR: [TSR_EMPTY] * (TSR_OUT_READS * TRAILER_BYTES)})

# ALT-HELP END TO END (R-PB3-7): the ROM's VBL ($fc06de) INTERRUPTING a caller (R-BX4b-1's staged frame, IPL 4), `_dumpflg`
# 0 — Alt-Help's — so its tail calls Scrdmp, whose `jsr ($502)` reaches our jump at the default, and the default our
# Prtblk; the printer refusing byte 5. Its machine a monochrome one, high res: the shifter's resolution declared through
# `io_seed` (R-PB3-7, on R-PB3-5's footing) and GPIP's monitor bit clear (PRINTER_SEEDS'), so the VBL's monitor check finds
# nothing to change. The VBL saves and restores every register, so no row of it masks one. Pressed again: `_dumpflg` 2 at
# its second read (the VBL's own test the first). No `_dumpflg` 1 row (R-PB3-9): it runs no ported text on either shore.
VBL_SR = 0x2400                         # the VBL taken: supervisor, IPL 4
SD_VBL = "the VBL with `_dumpflg` 0 (Alt-Help): Scrdmp, the default, our Prtblk — the printer refusing byte 5"
SD_VBL_AGAIN = "the VBL with `_dumpflg` 0, Alt-Help pressed again at Prtblk's first test (R-BX-8): the trailer alone"
VBL_DUMPFLG_TEST = 1                    # the VBL's own read of `_dumpflg`, before Prtblk's
DUMP_REQUESTED = 0


def vbl_call(dumpflg, label, schedule=None):
    """The VBL over a high-res machine, `_dumpflg` `dumpflg`, priced under the default's port."""
    return Call(addrs.ISR_VBL, {}, scr_dump_pokes(RES_HIGH, 0, dumpflg), addrs.ISR_VBL, port=SCR_DUMP, frame=VBL_SR,
                io_seed={**shifter_palette(RES_HIGH), addrs.SHIFTER_RESOLUTION: RES_HIGH}, schedule=schedule,
                budget=IKBD_PACKET_INSNS, label=label + "; the shifter's resolution declared (R-PB3-7)",
                **PRINTER_SEEDS)


CALLS.update({
    SD_VBL: vbl_call(DUMP_REQUESTED, SCR_DUMP_LABEL, printer_refuses_at(FIRST_COLUMN_BYTE)),
    SD_VBL_AGAIN: vbl_call(DUMP_REQUESTED, SCR_DUMP_TRAILER_LABEL, alt_help_again_at(VBL_DUMPFLG_TEST + PRTBLK_FIRST_DUMPFLG_TEST)),
})

# v_hardcopy (the VDI escape's body, `$fc4450`): XBIOS Scrdmp by `trap #14` over the trap machine (`gemdos.machine`: no
# `colorptr` fill — v_hardcopy reads none), the dispatcher's save below `savptr` its second window (TRAP_SAVE_AREAS) — Alt-Help pressed
# again at Prtblk's first test (R-BX-8), so the dump is the trailer alone and every register the trap hands back is held.
V_HARDCOPY = CONSTANTS["BX_ROM_V_HARDCOPY"]
SD_V_HARDCOPY = ("v_hardcopy: Scrdmp by `trap #14`, the default, our Prtblk — Alt-Help pressed again at Prtblk's first test "
                 "(R-BX-8): the trailer alone")
CALLS[SD_V_HARDCOPY] = Call(V_HARDCOPY, {}, gemdos.machine(scr_dump_pokes(RES_HIGH, 0)), V_HARDCOPY, port=SCR_DUMP,
                            io_seed=shifter_palette(RES_HIGH), schedule=alt_help_again_at(PRTBLK_FIRST_DUMPFLG_TEST),
                            budget=IKBD_PACKET_INSNS, label=SCR_DUMP_TRAILER_LABEL, **PRINTER_SEEDS)

# ---- BX6: the five RS-232 interrupt handlers (R-BX-3: `rs232.S`, the ROM's bytes but its calls; the C twin beside) -------
# Each row enters the handler where the MFP's vector (B3's) sends it — at its ROM entry, where its jump is laid — over an
# exception frame at IPL 6 (R-BX4b-1's `frame`, ISR_SR); the USART's and the GPIP's reads declared (`io_seed`, BX1b's AUX:
# precedent: the TSR a list, one entry a read), the in-service bit's `bclr` reading ISRA / ISRB held. Every IOREC value
# staged is one the ROM's own ring and flow code writes (the ring's head and tail, the flow mode Rsconf stores, the two
# stopped flags, the pending XON/XOFF). The handlers restore every register they touch: no row masks one.
RS232_RECEIVE, RS232_TRANSMIT = CONSTANTS["BX_ROM_RS232_RECEIVE"], CONSTANTS["BX_ROM_RS232_TRANSMIT"]
RS232_CTS = CONSTANTS["BX_ROM_RS232_CTS"]
RS232_RECEIVE_ERROR, RS232_TRANSMIT_ERROR = CONSTANTS["BX_ROM_RS232_RECEIVE_ERROR"], CONSTANTS["BX_ROM_RS232_TRANSMIT_ERROR"]
RS232_HANDLERS = (RS232_RECEIVE, RS232_TRANSMIT, RS232_CTS, RS232_RECEIVE_ERROR, RS232_TRANSMIT_ERROR)
PORTED.update({
    RS232_RECEIVE: Ported("bx_rs232_receive", (RS232_RECEIVE, RS232_TRANSMIT)),
    RS232_TRANSMIT: Ported("bx_rs232_transmit", (RS232_TRANSMIT, RS232_CTS)),
    RS232_CTS: Ported("bx_rs232_cts", (RS232_CTS, RS232_RECEIVE_ERROR)),
    RS232_RECEIVE_ERROR: Ported("bx_rs232_receive_error", (RS232_RECEIVE_ERROR, RS232_TRANSMIT_ERROR)),
    RS232_TRANSMIT_ERROR: Ported("bx_rs232_transmit_error", (RS232_TRANSMIT_ERROR, CONSTANTS["BX_ROM_RS232_HANDLERS_END"])),
})
RS232_LABEL = ("the snapshot's RS-232 IOREC, the MFP's USART and GPIP declared (R-BX-3): the handler taken through its vector "
               "over an exception frame at IPL 6")
RS232_REMOTE_STOPPED = addrs.IOREC_RS232 + CONSTANTS["BX_IOREC_REMOTE_STOPPED"]
RS232_PENDING = addrs.IOREC_RS232 + CONSTANTS["BX_IOREC_PENDING"]
RS232_HIGH_WATER = struct.unpack_from(">H", BASE_IMAGE, addrs.IOREC_RS232 + CONSTANTS["BX_IOREC_HIGH_WATER"])[0]
IOREC_FLAG_SET = CONSTANTS["BX_IOREC_FLAG_SET"] & 0xff   # a stopped flag set (`move.b #-1`): `rs232.S`'s and its twin's name
ISRA_HELD = ISRB_HELD                   # an in-service register read by the handler's `bclr`: every bit set
RSR_RECEIVED = 0x80                     # RSR's buffer-full bit: the byte the receive handler reads...
RSR_OVERRUN_ERROR = 0x40                # RSR bit 6, OE: a byte arrived before the last was read...
RSR_OVERRUN = RSR_RECEIVED | RSR_OVERRUN_ERROR   # ...beside the buffer-full bit: the receive error's status
TSR_UNDERRUN_ERROR = 0x40               # TSR bit 6, UE: the transmitter ran dry mid-frame...
TSR_UNDERRUN = TSR_EMPTY | TSR_UNDERRUN_ERROR    # ...beside its empty bit: the transmit error's status
GPIP_CTS = 1 << CONSTANTS["BX_MFP_GPIP_CTS_BIT"]
AER_ON_ENTRY = GPIP_CTS                 # the CTS edge rising, as hwinit's `bset #2,2(a0)` leaves it (`$fc2422`)
SENT_BYTE = 0x5a                        # the one byte in the output ring, which prime sends
PRIME_TSR_READS = 2                     # prime's wait and its copy to `$c71` (the handler's own test the third)
HELD_OFF_TAIL = RS232_HIGH_WATER - 1    # the input ring's tail one under the high water: the byte stored reaches it
WRAPPED_HEAD_AT_MARK = RS232_RING_SIZE - RS232_HIGH_WATER + RS232_HEAD   # the tail under the head, the fill the mark
FULL_HEAD = 0x10                        # the input ring full: its tail one under the head


# What each handler reads of the MFP besides the TSR (a list, `tsr`): the receive's RSR and UDR, the CTS's GPIP and AER; each
# its own in-service register through its `bclr`.
RS232_READS = {RS232_RECEIVE: {addrs.MFP_RSR: RSR_RECEIVED, addrs.MFP_ISRA: ISRA_HELD},
               RS232_TRANSMIT: {addrs.MFP_ISRA: ISRA_HELD},
               RS232_CTS: {addrs.MFP_ISRB: ISRB_HELD},
               RS232_RECEIVE_ERROR: {addrs.MFP_RSR: RSR_OVERRUN, addrs.MFP_ISRA: ISRA_HELD},
               RS232_TRANSMIT_ERROR: {addrs.MFP_ISRA: ISRA_HELD}}


def rs232_isr(handler, flow=FLOW_XON_XOFF, received=None, head=0, tail=0, local=0, remote=0, pending=0, sent=False,
              tsr=(), io=None, psg=False):
    """`handler` taken over its frame: the input ring at `head` / `tail`, the flow mode and its three flags, the output
    ring with one byte (`sent`) or none; the USART reading `received`, the TSR its reads `tsr`, the GPIP / AER `io`, and
    port A where RTS is set (`psg`)."""
    pokes = {**iorec.staged(addrs.IOREC_RS232, head, tail), addrs.RSCONF_FLOW_CONTROL: bytes([flow]),
             RS232_LOCAL_STOPPED: bytes([local]), RS232_REMOTE_STOPPED: bytes([remote]), RS232_PENDING: bytes([pending]),
             **iorec.staged(addrs.IOREC_RS232_OUT, 0, int(sent), [(1, bytes([SENT_BYTE]))] if sent else [])}
    seeds = {**RS232_READS[handler], **({addrs.MFP_UDR: received} if received is not None else {}),
             **({addrs.MFP_TSR: list(tsr)} if tsr else {}), **(io or {})}
    gpip = seeds.pop(addrs.MFP_GPIP, None)    # the GPIP a Phase-7 named slot: its constant through `hw_seed` (BX4b's way)
    return Call(handler, {}, pokes, handler, io_seed=seeds, hw_seed={addrs.MFP_GPIP: gpip} if gpip is not None else None,
                frame=ISR_SR, label=RS232_LABEL, psg_seed={addrs.PSG_PORT_A: PSG_PORT_A_ON_ENTRY} if psg else None)


EMPTY_THEN_SENT = [TSR_EMPTY] * (1 + PRIME_TSR_READS)      # the handler's test, then prime's two
RX_PLAIN = "RS-232 receive: XON/XOFF, a byte into the ring, under the high water"
RX_FULL = "RS-232 receive: the ring full (its tail one under the head), the byte dropped"
RX_FULL_AT_WRAP = "RS-232 receive: the ring full across its wrap (the tail at its last byte, the head at 0), the byte dropped"
RX_NO_FLOW = "RS-232 receive: no flow control, a byte into the ring"
RX_DC3_UNDER_RTS = "RS-232 receive: RTS/CTS, an XOFF byte — data: into the ring, the remote not stopped"
RX_DC1_NO_FLOW = "RS-232 receive: no flow control, an XON byte — data: into the ring"
RX_NO_FLOW_AT_MARK = "RS-232 receive: no flow control, the high water reached — the far end not held off, nothing primed"
RX_XOFF = "RS-232 receive: XON/XOFF, an XOFF — the remote stopped, nothing stored"
RX_XON = "RS-232 receive: XON/XOFF, an XON — the remote resumed, the idle transmitter primed with the output ring's byte"
RX_XON_BUSY = "RS-232 receive: XON/XOFF, an XON — the remote resumed, the transmitter busy"
RX_HELD_OFF = "RS-232 receive: XON/XOFF, the high water reached — the far end held off, the XOFF primed at once"
RX_ALREADY_HELD = "RS-232 receive: XON/XOFF, the high water reached, the far end already held off"
RX_RTS = "RS-232 receive: RTS/CTS, the high water reached — the far end held off by RTS (port A)"
RX_WRAPPED = "RS-232 receive: XON/XOFF, the tail wrapped under the head at the high water — the XOFF pending, the transmitter busy"
RX_TAIL_AT_END = ("RS-232 receive: XON/XOFF, the tail at the ring's last byte — the byte stored at its start, the XOFF pending,"
                  " the transmitter busy")
TX_EMPTY = "RS-232 transmit: the output ring empty, nothing sent"
TX_SENT = "RS-232 transmit: one byte in the output ring, sent"
TX_PENDING = "RS-232 transmit: a pending XON sent ahead of the ring"
TX_REMOTE_STOPPED = "RS-232 transmit: the remote stopped, nothing sent"
TX_BUSY_ONCE = "RS-232 transmit: the USART busy once, then the byte sent"
CTS_IGNORED = "RS-232 CTS: XON/XOFF, the line ignored"
CTS_HIGH = "RS-232 CTS: RTS/CTS, the line high — the remote stopped, the edge turned"
CTS_LOW = "RS-232 CTS: RTS/CTS, the line low — the remote resumed, the edge turned, the idle transmitter primed"
CTS_LOW_BUSY = "RS-232 CTS: RTS/CTS, the line low — the remote resumed, the transmitter busy"
RX_ERROR = "RS-232 receive error: an overrun's RSR kept at $c70, UDR drained"
TX_ERROR = "RS-232 transmit error: an underrun's TSR kept at $c71"
RS232_ROWS = {
    # receive buffer full ($fc26f6)
    RX_PLAIN: rs232_isr(RS232_RECEIVE, received=A_BYTE),
    RX_FULL:
        rs232_isr(RS232_RECEIVE, received=A_BYTE, head=FULL_HEAD, tail=FULL_HEAD - 1),
    RX_FULL_AT_WRAP: rs232_isr(RS232_RECEIVE, received=A_BYTE, head=0, tail=RS232_RING_SIZE - 1),
    RX_NO_FLOW: rs232_isr(RS232_RECEIVE, received=A_BYTE, flow=FLOW_NONE),
    RX_DC3_UNDER_RTS: rs232_isr(RS232_RECEIVE, received=addrs.CON_DC3, flow=FLOW_RTS_CTS),
    RX_DC1_NO_FLOW: rs232_isr(RS232_RECEIVE, received=addrs.CON_DC1, flow=FLOW_NONE),
    RX_NO_FLOW_AT_MARK: rs232_isr(RS232_RECEIVE, received=A_BYTE, flow=FLOW_NONE, tail=HELD_OFF_TAIL),
    RX_XOFF: rs232_isr(RS232_RECEIVE, received=addrs.CON_DC3),
    RX_XON:
        rs232_isr(RS232_RECEIVE, received=addrs.CON_DC1, remote=IOREC_FLAG_SET, sent=True, tsr=EMPTY_THEN_SENT),
    RX_XON_BUSY:
        rs232_isr(RS232_RECEIVE, received=addrs.CON_DC1, remote=IOREC_FLAG_SET, sent=True, tsr=[TSR_SENDING]),
    RX_HELD_OFF:
        rs232_isr(RS232_RECEIVE, received=A_BYTE, tail=HELD_OFF_TAIL, tsr=EMPTY_THEN_SENT),
    RX_ALREADY_HELD:
        rs232_isr(RS232_RECEIVE, received=A_BYTE, tail=HELD_OFF_TAIL, local=IOREC_FLAG_SET),
    RX_RTS:
        rs232_isr(RS232_RECEIVE, received=A_BYTE, flow=FLOW_RTS_CTS, tail=HELD_OFF_TAIL, psg=True),
    RX_WRAPPED:
        rs232_isr(RS232_RECEIVE, received=A_BYTE, head=WRAPPED_HEAD_AT_MARK, tail=RS232_HEAD - 1, tsr=[TSR_SENDING]),
    RX_TAIL_AT_END:
        rs232_isr(RS232_RECEIVE, received=A_BYTE, head=FULL_HEAD, tail=RS232_RING_SIZE - 1, tsr=[TSR_SENDING]),
    # transmit buffer empty ($fc2794)
    TX_EMPTY: rs232_isr(RS232_TRANSMIT),
    TX_SENT: rs232_isr(RS232_TRANSMIT, sent=True, tsr=[TSR_EMPTY] * PRIME_TSR_READS),
    TX_PENDING:
        rs232_isr(RS232_TRANSMIT, pending=addrs.CON_DC1, sent=True, tsr=[TSR_EMPTY] * PRIME_TSR_READS),
    TX_REMOTE_STOPPED: rs232_isr(RS232_TRANSMIT, remote=IOREC_FLAG_SET, sent=True),
    TX_BUSY_ONCE:
        rs232_isr(RS232_TRANSMIT, sent=True, tsr=[TSR_SENDING, *[TSR_EMPTY] * PRIME_TSR_READS]),
    # CTS ($fc27ae)
    CTS_IGNORED: rs232_isr(RS232_CTS),
    CTS_HIGH:
        rs232_isr(RS232_CTS, flow=FLOW_RTS_CTS, io={addrs.MFP_GPIP: GPIP_CTS, addrs.MFP_AER: AER_ON_ENTRY}),
    CTS_LOW:
        rs232_isr(RS232_CTS, flow=FLOW_RTS_CTS, remote=IOREC_FLAG_SET, sent=True, tsr=EMPTY_THEN_SENT,
                  io={addrs.MFP_GPIP: 0, addrs.MFP_AER: 0}),
    CTS_LOW_BUSY:
        rs232_isr(RS232_CTS, flow=FLOW_RTS_CTS, remote=IOREC_FLAG_SET, sent=True, tsr=[TSR_SENDING],
                  io={addrs.MFP_GPIP: 0, addrs.MFP_AER: 0}),
    # the two errors
    RX_ERROR:
        rs232_isr(RS232_RECEIVE_ERROR, received=A_BYTE),
    TX_ERROR: rs232_isr(RS232_TRANSMIT_ERROR, tsr=[TSR_UNDERRUN]),
}
CALLS.update(RS232_ROWS)


# ---- BX7: THE CRASH ("BOMBS") ENTRY ($fc0b54, `crash.S`) AND ITS DRAWER ($fc0ba6, `bombs.c`; R-BX-3, R-BX7-1..4) -------------
# Each row runs ONE faulting instruction poked at `TPA_CALLER_AT` (R-BX7-2: the `LINEA_INIT_BY_ITS_TRAP` form): the CPU
# builds the real frame and loads the real vector, `(n << 24) | $fc0b50`, whose top byte the entry's `bsr.s` pushes; the
# ROM's own `bsr.s` / `nop` at $fc0b50 runs on both shores, ours past the jump at $fc0b54 (R-BX7-1). The handler never
# returns: each row stops at the GEMDOS trap's entry (vector 33), where its Pterm0 goes. The drawer reads the shifter's
# mode and video base, declared through `io_seed` on R-PB3-5 / -7's footing (the base the snapshot's `_v_bas_ad`).
CRASH, BOMB_DRAW = CONSTANTS["BX_ROM_CRASH"], CONSTANTS["BX_ROM_BOMB_DRAW"]
PORTED.update({
    CRASH: Ported("bx_crash", (CRASH, BOMB_DRAW)),
    BOMB_DRAW: Ported("bx_bomb_draw", (BOMB_DRAW, CONSTANTS["BX_ROM_BOMB_DRAW_END"])),
})
CRASH_LABEL = ("one faulting instruction in the snapshot's empty TPA, the shifter's mode and video base declared (R-BX7-2): "
               "the CPU's own exception into the bombs, stopped at Pterm0's trap")
GEMDOS_TRAP_ENTRY = struct.unpack_from(">I", BASE_IMAGE, addrs.VECTOR_TRAP_GEMDOS)[0]   # $fc4f6e: where Pterm0 arrives
SCREEN_BASE = struct.unpack_from(">I", BASE_IMAGE, addrs.SYSVAR_V_BAS_AD)[0]
# Each class's one instruction (`m68k-elf-as -m68000`), keyed by its vector number — spelt with NO ZERO BYTE: the code lies
# in the blob's room, where the read guard (`room_poison`) poisons every zero byte on the ROM's shore.
CRASH_CODES = {
    4: "4afc",                          # illegal
    6: "70ff" "4180",                   # moveq #-1,d0 / chk.w d0,d0: out of bounds below
    7: "44fcff02" "4e76",               # move #$ff02,ccr (V: the CCR takes the low byte) / trapv
    8: "027cdfff" "027cdfff",           # andi #$dfff,sr (S cleared: to user mode) / the same, now privileged
    **{32 + trap: f"{0x4e40 + trap:04x}" for trap in (0, *range(3, 13), 15)},   # trap #0, #3..#12, #15
}


# The caller's user stack, staged under its code in the same empty TPA: the bombs dump the USP ($3c8), so a zero one would
# leave that store unheld (a USP read from any other zero register would pass).
CRASH_CALLER_USP = TPA_CALLER_AT


# THE CALLER'S REGISTERS, SET BY ITS OWN CODE before it faults (review RBX7's B1: a drawer that widens a word write onto
# a caller's register is seen only where that register's high word is not zero): `move.l #imm,Dn` for D2..D7 and
# `movea.l #imm,An` for A0..A6, each a distinct pattern with no zero byte (the room's poison), then the class's own.
MOVE_L_IMMEDIATE_TO_D, MOVEA_L_IMMEDIATE_TO_A, REGISTER_FIELD_SHIFT = 0x203c, 0x207c, 9
STAGED_DATA, STAGED_ADDRESS = range(2, 8), range(0, 7)
STAGED_PATTERN = 0x11111111                 # register n holds n + 1 in every nibble... (D2: $33333333; A0: $99999999)
STAGED_ADDRESS_BASE = 8                     # ...the address registers' after the data registers'


def staged_registers_code():
    """The caller's code setting D2..D7 and A0..A6, each to its own non-zero pattern (`m68k-elf-as -m68000`'s encoding)."""
    data = b"".join(struct.pack(">HI", MOVE_L_IMMEDIATE_TO_D | n << REGISTER_FIELD_SHIFT, STAGED_PATTERN * (n + 1))
                    for n in STAGED_DATA)
    address = b"".join(struct.pack(">HI", MOVEA_L_IMMEDIATE_TO_A | n << REGISTER_FIELD_SHIFT,
                                   STAGED_PATTERN * (STAGED_ADDRESS_BASE + n + 1)) for n in STAGED_ADDRESS)
    return data + address


def crash_call(vector, mode, staged=b""):
    """The bombs for `vector` with the shifter in `mode`: its class's instruction at `TPA_CALLER_AT` (after `staged`, the
    caller's own code setting its registers), stopped at Pterm0's."""
    code = staged + bytes.fromhex(CRASH_CODES[vector])
    return Call(TPA_CALLER_AT, {"usp": CRASH_CALLER_USP}, {TPA_CALLER_AT: code}, CRASH, stop=GEMDOS_TRAP_ENTRY,
                label=CRASH_LABEL,
                io_seed={addrs.SHIFTER_RESOLUTION: mode, addrs.SHIFTER_BASE_HIGH: SCREEN_BASE >> 16 & 0xff,
                         addrs.SHIFTER_BASE_MID: SCREEN_BASE >> 8 & 0xff})


CRASH_ROWS = {f"crash: vector {vector} ({vector} bombs), low res": crash_call(vector, addrs.SHIFTER_MODE_LOW)
              for vector in CRASH_CODES}
CRASH_ROWS.update({f"crash: vector {vector} ({vector} bombs), mode {mode}": crash_call(vector, mode)
                   for vector in (4, 47)
                   for mode in (addrs.SHIFTER_MODE_MEDIUM, addrs.SHIFTER_MODE_HIGH, CONSTANTS["SHIFTER_MODE_RESERVED"])})
CRASH_STAGED = "crash: vector 4 (4 bombs), low res, the caller's D2-D7 and A0-A6 set by its own code"
CRASH_ROWS[CRASH_STAGED] = crash_call(4, addrs.SHIFTER_MODE_LOW, staged_registers_code())
CALLS.update(CRASH_ROWS)

def clock_stamp(digits, combine=int.__add__):
    """The DOS date (high) and time (low) the ROM's read makes of `digits` (buffer[0..12]): each field two digits, tens
    times ten plus units, shifted into place and COMBINED (`combine`: the ROM's add, or an or a reconstruction might)."""
    def two(at):
        return digits[at] * CONSTANTS["RTC_BCD_TENS"] + digits[at + 1]
    time = combine(combine(two(CONSTANTS["RTC_SECOND_AT"]) >> 1, two(CONSTANTS["RTC_MINUTE_AT"]) << addrs.GEMDOS_TIME_MINUTE_SHIFT),
                   two(CONSTANTS["RTC_HOUR_AT"]) << addrs.GEMDOS_TIME_HOUR_SHIFT) & WORD_MASK
    date = combine(combine(two(CONSTANTS["RTC_DAY_AT"]), two(CONSTANTS["RTC_MONTH_AT"]) << addrs.GEMDOS_DATE_MONTH_SHIFT),
                   two(CONSTANTS["RTC_YEAR_AT"]) << addrs.GEMDOS_DATE_YEAR_SHIFT) & WORD_MASK
    return date << 16 | time


CALL_LABEL = ("A BX CALL — A LABELLED STAGING (ruling R-BX1-6): a Tier 1 case's machine (the post-boot snapshot, the case's "
              "pokes, the arguments over a return address at {returns:#x}, the entry's registers) entered at {entry:#x}")


FRAME_LABEL = ("AN INTERRUPTED CALL — A LABELLED STAGING (ruling R-BX4b-1): the exception frame at {at:#x} (SR {sr:#06x}, "
               "PC {returns:#x}) in place of the return address, entered at SR {entered:#06x}")


def entry_stack(call):
    """What `call` finds at `emu.STACK_TOP`: the return address its caller's `jsr` left — or, an interrupted call
    (`frame`), the 68000's exception frame, the caller's SR over the PC its `rte` returns to."""
    if call.frame is None:
        return struct.pack(">I", RETURNS_TO)
    return struct.pack(">HI", CALLER_SR, RETURNS_TO)


def machine_of(name, calls=None):
    """`name`'s call as a `boot.BootMachine` standing at its entry: the megabyte `harness.make_image` stages for a Tier 1
    case, the return address at `emu.STACK_TOP` (`emu.run`'s own frame) or an interrupted call's exception frame
    (`entry_stack`), every register zero but the call's, SR the TRAP caller's (`CALLER_SR`, R-BX1b-5) or the interrupt's."""
    call = (CALLS if calls is None else calls)[name]
    ram = make_image({**call.pokes, emu.STACK_TOP: entry_stack(call)})[:boot.RAM_BYTES]
    entered = CALLER_SR if call.frame is None else call.frame
    registers = {**dict.fromkeys(boot.REGISTER_NAMES, 0), "pc": call.entry, "isp": emu.STACK_TOP, "sr": entered,
                 **call.registers}
    label = CALL_LABEL.format(returns=RETURNS_TO, entry=call.entry)
    if call.frame is not None:
        label += "; " + FRAME_LABEL.format(at=emu.STACK_TOP, sr=CALLER_SR, returns=RETURNS_TO, entered=entered)
    return boot.BootMachine(name, bytes(ram), registers, b"", f"{label}; {call.label}" if call.label else label)


# THE SPAN'S ROM BYTES (R-BX1a-1 as R-BX1c-5 narrows it, the user 2026-12-13): a run that lays the product executes no ROM
# byte inside `SPAN` — the VDI's / Line-A's text our body lies over, and past our body to `BX_LAID_LIMIT` the text it does
# not yet (laid there, ours would run in its place). The rest of the VDI / Line-A text is no hazard: the chain's B5 runs
# v_clrwk, console_reinit and the Line-A vector set below the span, and the chain's fill proof (`test_bx.py`) shows the
# whole boot to gem_entry neither runs nor reads the span.
def _spent_in_the_span_s_rom_bytes(laid):
    """Cycles the last run spent in `SPAN`, less those in our own pieces laid in it (their cycles are ours). Each piece
    clipped to the span, the pieces disjoint (`boot.overlays`), so the excluded part is a part of the whole."""
    low, high = SPAN
    ours_in_it = [(max(piece.at, low), min(piece.at + len(piece.code), high)) for piece in boot.pieces_of(laid)]
    spent = emu.prof_cycles(low, high) - _cycles_in((lo, hi) for lo, hi in ours_in_it if lo < hi)
    assert spent >= 0, f"{spent} cycles: our pieces' cycles counted past the span's own"
    return spent


def stop_of(call):
    """Where `call`'s run stops: its return (`RETURNS_TO`), or its `stop` — past a probe of one ROM instruction (R-BX1c-5's
    end probes), or the ROM routine a port hands on to (R-BX4a-3: Gettime's on a plain ST, the IKBD's entry)."""
    return RETURNS_TO if call.stop is None else call.stop


def _profiled_run(name, laid, calls):
    """`boot.run` profiles a run that lays something; the ROM's shore is profiled here (its own cycles read off it)."""
    call = (CALLS if calls is None else calls)[name]
    schedule = call.schedule() if callable(call.schedule) else call.schedule     # a DERIVED schedule (BX4b's wait)
    def go():
        return boot.run(machine_of(name, calls), {stop_of(call)}, budget=call.budget or CALL_INSNS, laid=laid,
                        psg_seed=call.psg_seed, hw_seed=call.hw_seed, io_seed=call.io_seed,
                        faults=probe_faults() if call.faults else (), schedule=schedule)
    if laid:
        return go()
    emu.prof_enable(True)
    emu.prof_reset()
    try:
        return go()
    finally:
        emu.prof_enable(False)


def refuse_the_span_s_rom_bytes(label, laid):
    """R-BX1a-1 as R-BX1c-5 narrows it, ON ANY RUN THAT LAYS THE PRODUCT (B5's and the chain's since BX2 too): refused by
    name if the run just profiled spent a cycle of the ROM's bytes inside the span."""
    spent = _spent_in_the_span_s_rom_bytes(laid)
    if spent:
        raise boot.Refused(f"{label}: a run that lays the BX product ran {spent} cycles of the ROM's bytes inside its span "
                           f"[{SPAN[0]:#x}, {SPAN[1]:#x}) (R-BX1a-1, R-BX1c-5)")


def rom_texts(ported=None):
    """The ROM's text of every port: the ROM's own column where a run reaches a ported routine in place (B5's)."""
    return tuple(port.rom_text for _entry, port in sorted((PORTED if ported is None else ported).items()))


def run(name, laid=None, calls=None):
    """One shore's run of `name`'s call, from its machine to the return (`laid`: the overlays laid on that shore), PROFILED
    (both shores: the own cycles read off it) — and, laid, REFUSED BY NAME if it ran a cycle of the ROM's bytes inside the
    span (R-BX1a-1, R-BX1c-5)."""
    done = _profiled_run(name, laid, calls)
    if laid:
        refuse_the_span_s_rom_bytes(name, laid)
    return done


# ---- BOTH SHORES ---------------------------------------------------------------------------------------------------------------
Shore = namedtuple("Shore", "slice own jump", defaults=(0,))
Shore.__doc__ = """One shore's call: its `Slice`, its OWN cycles (ours: the product's body and jumps; the ROM's: the text
its ports replace) and, ours, the cycles of its own spent in the jumps laid at the ROM entries (R-BX1b-3)."""


def _cycles_in(spans):
    return sum(emu.prof_cycles(lo, hi) for lo, hi in spans)


def the_rom_s(name, ported=None, calls=None):
    """The ROM's own call: its own cycles every cycle in the ROM text `ported` (by default `PORTED`) replaces."""
    ported = PORTED if ported is None else ported
    called = run(name, calls=calls)
    return Shore(called, _cycles_in(port.rom_text for port in ported.values()))


def ours(name, body=None, ported=None, calls=None):
    """OUR call from the same machine, the product laid (`body`, `ported`: a case's own, by default the built product and
    `PORTED`) — refused by name if it ran a cycle of the ROM text a port replaces; its own cycles every cycle in our spans."""
    ported = PORTED if ported is None else ported
    laid = pieces(body, ported)
    called = run(name, laid, calls)
    ran = [f"[{lo:#x}, {hi:#x}) — {emu.prof_cycles(lo, hi)} cycles of it" for lo, hi in never_run(ported)
           if emu.prof_cycles(lo, hi)]
    if ran:
        raise boot.Refused(f"{name}: our call executed the ROM's text a port replaces {'; '.join(ran)}")
    jump = _cycles_in((entry, entry + STUB_BYTES) for entry in ported)
    return Shore(called, _cycles_in((piece.at, piece.at + len(piece.code)) for piece in laid), jump)


# A call's own dead frames: how far under its entry SP the ROM driver it reaches stores — the deepest of the ROM's runs of its
# calls (measured; pinned exactly by `test_bx.py`): under the dispatcher's `jmp` (no push), the driver's own and its callees'
# returns and saves — AUX:'s deepest through the flow tail's prime ($fc21c2) into the transmitter's ($fc2836), PRT:'s through
# Giaccess's, Bconout(AUX:)'s through the ring put ($fc2878) and the transmitter's ring get under prime's saved SR.
# BX2's: Blitmode's under its probe's `bsr` — the bus error's fourteen-byte frame where there is no blitter; the Line-A vector
# set's none (a `jmp` into the mode set, which pushes nothing). BX3's: Setscreen's v_clrwk under Vsync's frame; setres's its
# `trap #14` frame and Setscreen's under it. BX4b's: Gettime's wait, its OWN window (`Call.window`: the five BX4a Gettime
# rows keep their 0x4), under the send's settling `bsr`; the clock packet's
# handler under isr_acia's save, the packet machine's `movem` and its push of the packet, and clockvec's BCD `bsr`. PB1's:
# the ROM's Prtblk's text mode under put_char's frame, the output's save and the driver's (PRT:'s through Giaccess); its
# graphics, its OWN window (`Call.window`), its band loop's deeper frame over put_string's and put_char's.
# PB3's: the default's under its `pea` and `bsr` and our Prtblk's; the VBL's under its 15-register save over Scrdmp's and
# the default's; v_hardcopy's under its trap's frame and the dispatcher's over Scrdmp's (its save below `savptr` apart).
CALL_FRAMES = {DEVICE_DRIVERS[DEVICE_RS232]: 0xc, DEVICE_DRIVERS[DEVICE_PRINTER]: 0x28, addrs.XCONOUT_RS232: 0xe,
               BLITMODE: 0x12, LINEA_SET_VECTORS: 0, addrs.XBIOS_SETSCREEN: 0x28, addrs.VDI_ROM_SETRES: 0x36,
               GETTIME: 0x4, SETTIME: 0xc, RTC_GETTIME: 0x4, RTC_SETTIME: 0x4, addrs.ISR_ACIA: 0x48,
               GETTIME_WAIT_WINDOW: 0x8, PRTBLK: 0x8c, PRTBLK_GRAPHICS_WINDOW: 0x94, SCR_DUMP: 0x9c,
               addrs.ISR_VBL: 0xe0, V_HARDCOPY: 0xa4,
               # BX6's (R-BX-3): each handler's save and the ROM text it calls, prime's of ring_get's of the wrap deepest.
               RS232_RECEIVE: 0x20, RS232_TRANSMIT: 0x20, RS232_CTS: 0x20, RS232_RECEIVE_ERROR: 0x8, RS232_TRANSMIT_ERROR: 0x4,
               # BX7's: the fault's six-byte frame, Pterm0's six bytes of arguments under it and its trap's frame under them.
               CRASH: 0x12}
# ...THE TWO PRTBLK WINDOWS WIDENED TO OUR DEPTH — A LABELLED MASK (R-PB-2, the user 2026-12-15): our Prtblk's frame (its
# `link` and eight-register save, the C's, over the ROM's five) lies deeper than the ROM's, so each window is the deepest of
# EITHER shore's runs (`test_bx` pins both shores' depths, the ROM's beside ours), not the ROM's alone: text 0x7e -> 0x8c,
# graphics 0x8a -> 0x94. The bytes between are our dead frames, held by nothing.
PRTBLK_WIDENED_WINDOWS = {PRTBLK: "R-PB-2: widened to our Prtblk's measured depth (the ROM's 0x7e)",
                          PRTBLK_GRAPHICS_WINDOW: "R-PB-2: widened to our Prtblk's measured depth (the ROM's 0x8a)",
                          # PB3's three, each over our Prtblk the same way (the default, `scrdump.S`, the ROM's frame).
                          SCR_DUMP: "R-PB-2: widened to our Prtblk's measured depth under the default (the ROM's 0x92)",
                          addrs.ISR_VBL: "R-PB-2: widened to our Prtblk's measured depth under the VBL (the ROM's 0xd6)",
                          V_HARDCOPY: "R-PB-2: widened to our Prtblk's measured depth under v_hardcopy (the ROM's 0x9a)"}
# ...and a call that TRAPS (setres's `trap #14` to Setscreen) leaves the ROM dispatcher's register save below `savptr`, which
# the trap machine stages at `gemdos.SAVPTR_AT` (`vdi_screen.trap_pokes`): exactly its 46 bytes, the gap between the two
# windows held (review RBX3's M3: one window down to the save would hide ~1.5 KB of it).
TRAP_SAVE_AREAS = {addrs.VDI_ROM_SETRES: (gemdos.FRAME_AT, gemdos.SAVPTR_AT), V_HARDCOPY: (gemdos.FRAME_AT, gemdos.SAVPTR_AT)}


def window_of(call):
    """The key of `call`'s dead frames in `CALL_FRAMES`: its own `window` where it has one, else its driver."""
    return call.driver if call.window is None else call.window


def frames(call):
    """The megabyte `differences` does not hold: the call's own dead frames, `CALL_FRAMES[window_of(call)]` under its entry
    SP, and a trapping call's register save (`TRAP_SAVE_AREAS`)."""
    save_area = TRAP_SAVE_AREAS.get(call.driver)
    return ((emu.STACK_TOP - CALL_FRAMES[window_of(call)], emu.STACK_TOP), *((save_area,) if save_area else ()))


# Each mask's label, and the registers it may mask (R-PB2-1; R-PB3-4 extends it to the default's rows; R-PB3-6).
MASKABLE = {MASK_LABEL: MASKED_BY_R_PB2_1, SCR_DUMP_MASK_LABEL: MASKED_BY_R_PB2_1, SIZES_MASK_LABEL: ("a0",)}


def with_registers_masked(slice_, rom_slice, masked):
    """`slice_` (our shore's) with each register of `masked` given the ROM's value: not held (`Call.masked`, R-PB2-1,
    R-PB3-4, R-PB3-6)."""
    if not masked:
        return slice_
    assert all(register in MASKABLE.get(label, ()) for register, label in masked.items()), (
        f"{masked}: R-PB2-1 / R-PB3-4 mask Prtblk's D1 / A1, R-PB3-6 the default's A0, labelled, and no other register")
    registers = {**slice_.machine.registers, **{register: rom_slice.machine.registers[register] for register in masked}}
    return slice_._replace(machine=slice_.machine._replace(registers=registers))


def differences(name, rom, mine, calls=None):
    """Every surface our call `mine` differs from the ROM's `rom` on, by name — the floppy's rules (R-BX1-6), our `faults`
    ledger mapped back (R-BX2-1), the call's `masked` registers (R-PB2-1) not held."""
    call = (CALLS if calls is None else calls)[name]
    return boot_floppy.slice_differences(rom.slice, with_registers_masked(with_faults_mapped(mine.slice), rom.slice,
                                                                          call.masked), frames(call))


Priced = namedtuple("Priced", "the_rom_s ours own rest jump derived", defaults=(False,))
Priced.__doc__ = """A call priced: the two `Slice`s, `own` (ours, the ROM's), the `rest` both run, held equal, and `jump`: OUR
cycles in the jumps laid at the ROM entries (inside our own; R-BX1b-3 nets them out of the verdict), off the profile;
`derived`, the ROM's own a DERIVED figure (R-BX7-5, `derives_the_rom_s_own`), not the profile's."""

# R-BX7-5 (the user 2026-12-17): THE CRASH ROWS' ROM OWN IS DERIVED. The CPU enters the bombs with the vector number in the
# PC's top byte (`(n << 24) | $fc0b50`, kept by the 68000 and the oracle alike), and the profiler keys cycles by the whole
# PC, so the ROM's handler books none of its own: its own is its whole less the part our run spends beside our own — the
# caller's instruction, the exception, the ROM's `bsr.s` / `nop` and our jump (whose own cycles book nowhere either).
# THE BIAS (review RBX7's NB1): our jump runs on our shore alone, so it falls in "ours whole less ours own" and the derived
# figure is the ROM's true own LESS OUR JUMP'S CYCLES (52 on the clean-PC probe) — low, against ours, never for us.
DERIVED_LABEL = "the ROM's own DERIVED (R-BX7-5): its whole less ours beside our own"


def derives_the_rom_s_own(call):
    """Is `call`'s ROM own derived (R-BX7-5)? The crash rows' only — those entering the bombs through the CPU's vector."""
    return call.driver == CRASH


def derived_rom_own(rom, mine):
    """R-BX7-5's figure: the ROM's whole less (our whole less our own) — `rom`'s and `mine`'s `Shore`s."""
    return rom.slice.cycles - (mine.slice.cycles - mine.own)


def priced(name, body=None, ported=None, calls=None):
    """`name`'s call PRICED (Tier 3, R-BX1-6): both shores run, every held surface equal (refused by name otherwise); each
    shore's own cycles — ours every cycle in our jumps and body, the ROM's every cycle in the text the ports replace — and
    THE REST, each call's other cycles (the dispatcher, the ROM's routines both run), held equal."""
    rom, mine = the_rom_s(name, ported, calls), ours(name, body, ported, calls)
    found = differences(name, rom, mine, calls)
    assert not found, f"{name}: ours differs from the ROM's — {'; '.join(found)}"
    derived = derives_the_rom_s_own((CALLS if calls is None else calls)[name])
    if derived and rom.own:
        raise boot.Refused(f"{name}: the profile booked the ROM's handler {rom.own} own cycles; R-BX7-5's derivation "
                           "assumes it books none (the vector's top byte in the PC)")
    if derived:
        rom = rom._replace(own=derived_rom_own(rom, mine))
    rest = (mine.slice.cycles - mine.own, rom.slice.cycles - rom.own)
    assert rest[0] == rest[1], f"{name}: beside its own, ours spent {rest[0]} cycles, the ROM's {rest[1]}"
    return Priced(rom.slice, mine.slice, (mine.own, rom.own), rest[0], mine.jump, derived)


def priced_calls(ported=None):
    """The calls Tier 3 prices: those whose port (`port_of`) is ported."""
    ported = PORTED if ported is None else ported
    return tuple(name for name, call in CALLS.items() if port_of(call) in ported)
