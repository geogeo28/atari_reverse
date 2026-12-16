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
}


# WHICH BUILD (R-BX4a-4): the product that ships (`bx.elf`: BX4a's clock as the ROM's bytes, `rtc.S`) or its C TWIN
# (`twin.elf`: `bx.c` under BX_RTC_C_TWIN in place of `rtc.S`, linked at the same address, never laid with the product) —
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
# deeper than its driver's other rows (`window`, `CALL_FRAMES`: Gettime's wait, past the poll its stop rows never reach).
Call = namedtuple("Call", "entry registers pokes driver psg_seed hw_seed io_seed port stop faults schedule budget label frame "
                          "window",
                  defaults=(None, None, None, None, None, False, None, None, None, None, None))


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
SR_EXTEND = 0x0010                      # X: the probe answer's `lsr.w #1` clears it on both shores (bit 0 of 0 or 2)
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


def prtblk_call(block, source, seeds, port, label, pokes=(), **declared):
    """The ROM's Prtblk entered over `block` (its fields, `PRTBLK_BLOCK_FORMAT`) printing `source`, `seeds` the port's
    chips, `port` the helper the row exercises; D0 / A5 the dispatcher's (clock_call's precedent)."""
    staged = {PRTBLK_BLOCK_AT: struct.pack(PRTBLK_BLOCK_FORMAT, *block), PRTBLK_SOURCE_AT: source,
              addrs.SYSVAR_DUMPFLG: struct.pack(">h", PRTBLK_PRINTING), **case.args(">I", PRTBLK_BLOCK_AT), **dict(pokes)}
    return Call(PRTBLK, {"d0": PRTBLK, "a5": 0}, staged, PRTBLK, port=port, label=label, **seeds, **declared)


def text_block(count, port):
    """Text mode (height 0): `count` bytes from the source to `port`."""
    return (PRTBLK_SOURCE_AT, 0, count, 0, 0, 0, 0, 0, 0, 0, port, 0)


def text_call(count, port, label, first=TEXT_FIRST, tsr=None, **declared):
    """Prtblk in text mode, `count` bytes from `first` ("ABC..." by default) to `port` — the printer's chips, or AUX:'s
    TSR (`tsr`: by default empty, read three times a byte)."""
    seeds = PRINTER_SEEDS if port == PORT_PRINTER else dict(
        io_seed={addrs.MFP_TSR: tsr or [TSR_EMPTY] * (TSR_OUT_READS * count)})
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
    PRT_GRAPHICS: graphics_call(),
    PRT_ALT_HELP: text_call(8, PORT_PRINTER, PRINTER_LABEL, schedule=alt_help_schedule()),
    PRT_TIMED_OUT: prtblk_call(text_block(1, PORT_PRINTER), bytes([TEXT_FIRST]), PRINTER_BUSY_SEEDS, PRTBLK_PUT_CHAR,
                               PRINTER_BUSY_LABEL, schedule=printer_timeout_schedule()),
    AUX_TEXT_BUSY: text_call(1, PORT_AUX, AUX_BUSY_LABEL, first=HIGH_BYTE, tsr=[TSR_SENDING]),
    PRT_GRAPHICS_TIMED_OUT: graphics_call(PRINTER_BUSY_SEEDS, PRINTER_BUSY_LABEL, schedule=printer_timeout_schedule()),
})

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
CALL_FRAMES = {DEVICE_DRIVERS[DEVICE_RS232]: 0xc, DEVICE_DRIVERS[DEVICE_PRINTER]: 0x28, addrs.XCONOUT_RS232: 0xe,
               BLITMODE: 0x12, LINEA_SET_VECTORS: 0, addrs.XBIOS_SETSCREEN: 0x28, addrs.VDI_ROM_SETRES: 0x36,
               GETTIME: 0x4, SETTIME: 0xc, RTC_GETTIME: 0x4, RTC_SETTIME: 0x4, addrs.ISR_ACIA: 0x48,
               GETTIME_WAIT_WINDOW: 0x8, PRTBLK: 0x7e, PRTBLK_GRAPHICS_WINDOW: 0x8a}
# ...and a call that TRAPS (setres's `trap #14` to Setscreen) leaves the ROM dispatcher's register save below `savptr`, which
# the trap machine stages at `gemdos.SAVPTR_AT` (`vdi_screen.trap_pokes`): exactly its 46 bytes, the gap between the two
# windows held (review RBX3's M3: one window down to the save would hide ~1.5 KB of it).
TRAP_SAVE_AREAS = {addrs.VDI_ROM_SETRES: (gemdos.FRAME_AT, gemdos.SAVPTR_AT)}


def window_of(call):
    """The key of `call`'s dead frames in `CALL_FRAMES`: its own `window` where it has one, else its driver."""
    return call.driver if call.window is None else call.window


def frames(call):
    """The megabyte `differences` does not hold: the call's own dead frames, `CALL_FRAMES[window_of(call)]` under its entry
    SP, and a trapping call's register save (`TRAP_SAVE_AREAS`)."""
    save_area = TRAP_SAVE_AREAS.get(call.driver)
    return ((emu.STACK_TOP - CALL_FRAMES[window_of(call)], emu.STACK_TOP), *((save_area,) if save_area else ()))


def differences(name, rom, mine, calls=None):
    """Every surface our call `mine` differs from the ROM's `rom` on, by name — the floppy's rules (R-BX1-6), our `faults`
    ledger mapped back (R-BX2-1)."""
    return boot_floppy.slice_differences(rom.slice, with_faults_mapped(mine.slice),
                                         frames((CALLS if calls is None else calls)[name]))


Priced = namedtuple("Priced", "the_rom_s ours own rest jump")
Priced.__doc__ = """A call priced: the two `Slice`s, `own` (ours, the ROM's), the `rest` both run, held equal, and `jump`: OUR
cycles in the jumps laid at the ROM entries (inside our own; R-BX1b-3 nets them out of the verdict), off the profile."""


def priced(name, body=None, ported=None, calls=None):
    """`name`'s call PRICED (Tier 3, R-BX1-6): both shores run, every held surface equal (refused by name otherwise); each
    shore's own cycles — ours every cycle in our jumps and body, the ROM's every cycle in the text the ports replace — and
    THE REST, each call's other cycles (the dispatcher, the ROM's routines both run), held equal."""
    rom, mine = the_rom_s(name, ported, calls), ours(name, body, ported, calls)
    found = differences(name, rom, mine, calls)
    assert not found, f"{name}: ours differs from the ROM's — {'; '.join(found)}"
    rest = (mine.slice.cycles - mine.own, rom.slice.cycles - rom.own)
    assert rest[0] == rest[1], f"{name}: beside its own, ours spent {rest[0]} cycles, the ROM's {rest[1]}"
    return Priced(rom.slice, mine.slice, (mine.own, rom.own), rest[0], mine.jump)


def priced_calls(ported=None):
    """The calls Tier 3 prices: those whose port (`port_of`) is ported."""
    ported = PORTED if ported is None else ported
    return tuple(name for name, call in CALLS.items() if port_of(call) in ported)
