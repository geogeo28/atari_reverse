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
(`src/bios/bx/bx.c`). The nine calls: Bconin(AUX:) down each of its four arms and three ring boundaries (R-BX1b-4),
Bconin(PRT:) through BUSY, and Bconout(AUX:) (R-BX1b-2), whose ROM driver FALLS INTO `$fc21c2` — its row holds that fall-in
on both shores. Every call enters at the TRAP caller's SR (`CALLER_SR`, R-BX1b-5).
"""
import functools
import struct
from collections import namedtuple
from pathlib import Path

from harness import BASE_IMAGE, addrs, emu, make_image

import abi
import bcon
import boot
import boot_floppy
import case
import iorec
import layouts
import transcription
from test_bios_bconout import GPIP_BUSY, PSG_MIXER_ON_ENTRY, PSG_PORT_A_ON_ENTRY, TSR_EMPTY, TSR_SENDING

RECREATE = Path(__file__).resolve().parents[1]
PRODUCT_DIRECTORY = RECREATE / "build" / "bx"
CONSTANTS = layouts.parse_constants((RECREATE / "include" / "bios" / "bx.h",))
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
PORTED = {                              # {ROM entry: Ported}
    XCONIN_PRT: Ported("bx_xconin_prt", (XCONIN_PRT, addrs.XCOSTAT_PRT)),
    XCONIN_RS232: Ported("bx_xconin_rs232", (XCONIN_RS232, addrs.XCOSTAT_RS232)),
    PRIME_IF_IDLE: Ported("bx_rs232_prime_if_idle", (PRIME_IF_IDLE, addrs.XCOSTAT_IKBD)),
}


@functools.cache
def product():
    """`Product` of `build/bx/` — refused by name unless it ends inside its span (`make bx`)."""
    binary, elf = PRODUCT_DIRECTORY / "bx.bin", PRODUCT_DIRECTORY / "bx.elf"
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
# port its driver FALLS INTO, `$fc21c2`); and (R-BX1c-5's end probes) where the run `stop`s, if not at its return.
Call = namedtuple("Call", "entry registers pokes driver psg_seed hw_seed io_seed port stop",
                  defaults=(None, None, None, None, None))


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
CALL_LABEL = ("A BX CALL — A LABELLED STAGING (ruling R-BX1-6): a Tier 1 case's machine (the post-boot snapshot, the case's "
              "pokes, the arguments over a return address at {returns:#x}, the entry's registers) entered at {entry:#x}")


def machine_of(name, calls=None):
    """`name`'s call as a `boot.BootMachine` standing at its entry: the megabyte `harness.make_image` stages for a Tier 1
    case, the return address at `emu.STACK_TOP` (`emu.run`'s own frame), every register zero but the call's, SR the TRAP
    caller's (`CALLER_SR`, R-BX1b-5)."""
    call = (CALLS if calls is None else calls)[name]
    ram = make_image({**call.pokes, emu.STACK_TOP: struct.pack(">I", RETURNS_TO)})[:boot.RAM_BYTES]
    registers = {**dict.fromkeys(boot.REGISTER_NAMES, 0), "pc": call.entry, "isp": emu.STACK_TOP, "sr": CALLER_SR,
                 **call.registers}
    return boot.BootMachine(name, bytes(ram), registers, b"",
                            CALL_LABEL.format(returns=RETURNS_TO, entry=call.entry))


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
    """Where `call`'s run stops: its return (`RETURNS_TO`), or — a probe of one ROM instruction (`stop`, R-BX1c-5's end
    probes) — the instruction after it."""
    return RETURNS_TO if call.stop is None else call.stop


def _profiled_run(name, laid, calls):
    """`boot.run` profiles a run that lays something; the ROM's shore is profiled here (its own cycles read off it)."""
    call = (CALLS if calls is None else calls)[name]
    def go():
        return boot.run(machine_of(name, calls), {stop_of(call)}, budget=CALL_INSNS, laid=laid,
                        psg_seed=call.psg_seed, hw_seed=call.hw_seed, io_seed=call.io_seed)
    if laid:
        return go()
    emu.prof_enable(True)
    emu.prof_reset()
    try:
        return go()
    finally:
        emu.prof_enable(False)


def run(name, laid=None, calls=None):
    """One shore's run of `name`'s call, from its machine to the return (`laid`: the overlays laid on that shore), PROFILED
    (both shores: the own cycles read off it) — and, laid, REFUSED BY NAME if it ran a cycle of the ROM's bytes inside the
    span (R-BX1a-1, R-BX1c-5)."""
    done = _profiled_run(name, laid, calls)
    spent = _spent_in_the_span_s_rom_bytes(laid) if laid else 0
    if spent:
        raise boot.Refused(f"{name}: a run that lays the BX product ran {spent} cycles of the ROM's bytes inside its span "
                           f"[{SPAN[0]:#x}, {SPAN[1]:#x}) (R-BX1a-1, R-BX1c-5)")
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
CALL_FRAMES = {DEVICE_DRIVERS[DEVICE_RS232]: 0xc, DEVICE_DRIVERS[DEVICE_PRINTER]: 0x28, addrs.XCONOUT_RS232: 0xe}


def frames(call):
    """The megabyte `differences` does not hold: the call's own dead frames, `CALL_FRAMES[driver]` under its entry SP."""
    return ((emu.STACK_TOP - CALL_FRAMES[call.driver], emu.STACK_TOP),)


def differences(name, rom, mine, calls=None):
    """Every surface our call `mine` differs from the ROM's `rom` on, by name — the floppy's rules (R-BX1-6)."""
    return boot_floppy.slice_differences(rom.slice, mine.slice, frames((CALLS if calls is None else calls)[name]))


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
