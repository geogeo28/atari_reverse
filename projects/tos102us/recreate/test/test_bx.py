"""THE BX PRODUCT, ITS ROW KIND AND ITS PORTS (boot BX1a, BX1b, BX1c; rulings R-BX1-5, R-BX1-6, R-BX1a-1, R-BX1b-1,
R-BX1b-2, R-BX1c-5).

THE PRODUCT (`include/bios/bx.h`, `make bx`): linked at `BX_LAID_AT` over a span of the VDI's / Line-A's text past
the floppy driver's, in the ROM's `$fc` page. That text IS run — by every VDI text call and Line-A TextBlt — so the span is
safe by a RULE (R-BX1a-1, narrowed by R-BX1c-5): a run that lays the product executes no ROM byte inside the span (`bx.run`
refuses one that does, by name, at both ends). What is held beside it: every ROM reference into the span, absolute or
PC-relative, is the VDI's or the Line-A's own (pinned exactly, its one false positive named); each call — every run that
lays the product — is the ROM's own run with the WHOLE span filled with `illegal` and without it, on every surface; and so
is our whole boot to gem_entry (the chain's fill proof, with its sensitivity: one word it runs filled is named).

THE PORTS (BX1b, `src/bios/bx/bx.c`): Bconin(PRT:), Bconin(AUX:) and `$fc21c2`, each its byte aim (R-BX1b-1: the ROM's bytes
and the widening of each call out of `bsr`'s reach, derived from the ROM's text and pinned) within 1.10.

THE ROW KIND (`bx.py`): a Tier 1 case's machine at Bconin (and Bconout(AUX:), R-BX1b-2), both shores image runs. Its POSITIVE:
the product laid, each call is the ROM's on every surface — and a laid RELAY of the no-flow path (test-only bytes, below) is too, priced each shore its own.
Its NEGATIVES: the relay with D0 one off is named on the registers alone; a laid jump whose body falls back into the ROM's
own driver text is refused by name off the run's profile (the false green R-P4-2's guard exists for); each held surface
changed alone is named, the dead frames' mask is pinned and a byte under it is named. Its Tier 3 row: `test_tier3.py`.
"""
import functools
import re
import struct

import pytest

from harness import BASE_IMAGE, addrs, emu

import boot
import boot_chain
import boot_display
import boot_floppy
import boot_hwinit
import bx
import rom_data
import transcription
import vdi

DEVICE_DRIVERS = bx.DEVICE_DRIVERS
AUX, PRT = DEVICE_DRIVERS[bx.DEVICE_RS232], DEVICE_DRIVERS[bx.DEVICE_PRINTER]
ILLEGAL = 0x4afc                        # `illegal`: a step into the filled span traps, a read of it reads this
RTS, BRA_W = 0x4e75, 0x6000
# The ROM's two driver texts the ports replace: AUX: to its `rts` (`$fc2198`), PRT: to its tail `bra.w Giaccess`.
AUX_TEXT, PRT_TEXT = bx.PORTED[AUX].rom_text, bx.PORTED[PRT].rom_text
PRIME = bx.PRIME_IF_IDLE
PHASE_NEEDS = 5 * 1024                  # the phase's ~5 KB (R-BX1-5: "sized for the whole BX phase")
XON = addrs.CON_DC1                     # XON is DC1, ^Q: the ROM's `move.b #$11,33(a0)` ($fc218e)
PSG_PORT_A_RTS = boot_hwinit.CONSTANTS["PSG_PORT_A_RTS"]
# The VDI's own ABSOLUTE references into the span: v_opnwk's `jsr text_init`, the GDP's `jsr d_justified`, init_wk's default
# script (`VDI_SCRPT2_DEFAULT`).
VDI_CALLS_INTO_THE_SPAN = {0xfcb7f2: "v_opnwk", 0xfcbd58: "vdi_gdp", 0xfcd56a: "init_wk"}
LINEA_TEXTBLT_OPCODE = 8                # `$a008`
# ...and every word outside the span that DECODES as a PC-relative reference into it (a `b<cc>`/`bra`/`bsr` `.w` or `.s`,
# a `jsr`/`jmp`/`lea`/`pea` `(d16,pc)`): pinned exactly, each by what it is.
PC_RELATIVE_INTO_THE_SPAN = {
    0xfcb7ac: "NOT AN INSTRUCTION: the low word of v_opnwk's `move.w #9,$6900` operand, $6900 read as `bvs.w`",
    **dict.fromkeys((0xfcd76a, 0xfcd882, 0xfcd8c6, 0xfcdbaa, 0xfcdbba),
                    "v_gtext, under the floppy driver's span: into its own tail and vqt_extent"),
    **dict.fromkeys((0xfcf81e, 0xfcf83c, 0xfcf844, 0xfcf87a, 0xfcf89c, 0xfcf8a4, 0xfcf8da, 0xfcf8f8, 0xfcf900),
                    "the blitter TextBlt body past BX_LAID_LIMIT, back to `$fcf740`: the limit cuts it (R-BX1a-1)"),
    0xfd1e38: "the CPU TextBlt body (`LINEA_ROM_CPU_TEXTBLT`): `bsr.w act_siz`",
}
BRANCH_MASK, BRANCH, SHORT_DISPLACEMENT_LONG = 0xf000, 0x6000, 0xff    # `$6xnn`; nn 0: a word follows, $ff: a long (68020)
PC_RELATIVE_D16 = (0x4eba, 0x4efa, 0x487a)                   # jsr / jmp / pea (d16,pc)
LEA_PC_MASK, LEA_PC = 0xf1ff, 0x41fa                          # lea (d16,pc),An
# Each call's deepest store under its entry SP, on BOTH shores (the floppy's per-row pin): no-flow and the other two AUX:
# arms stop at ring_get's frame, the idle XON goes on into the transmitter's prime, PRT: through Giaccess.
DEPTHS = {bx.AUX_NO_FLOW: 0x8, bx.AUX_XON: 0xc, bx.AUX_XON_BUSY: 0x8, bx.AUX_RTS: 0x8, bx.PRT_BUSY: 0x28, bx.AUX_OUT: 0xe,
          bx.AUX_WRAPPED: 0x8, bx.AUX_AT_THE_MARK: 0xc, bx.AUX_NOT_HELD_OFF: 0x8}
AUX_FLOW_TAIL = (0xfc2162, 0xfc2196)    # AUX:'s flow tail, past `tst.b 32(a0) / beq` ($fc215c): mode 0 never enters it


def _rom_word(at):
    return struct.unpack_from(">H", BASE_IMAGE, at)[0]


# ---- THE PRODUCT AND ITS SPAN --------------------------------------------------------------------------------------------------
def test_the_span_lies_past_the_floppy_s_in_the_rom_s_fc_page_and_is_sized_for_the_phase():
    """Right past the floppy driver's span (R-UD-2's limit: no overlap, no gap to account for), in $fc0000..$fcffff — the
    high byte a return into our body leaves in a dead frame is the ROM's own `$fc` (the floppy's reason) — and 7 KB, over the
    phase's ~5 KB."""
    assert bx.SPAN[0] == boot_floppy.CONSTANTS["FLOPPY_LAID_LIMIT"]
    assert bx.SPAN[0] >> 16 == (bx.SPAN[1] - 1) >> 16 == boot_floppy.PROBE >> 16
    assert bx.SPAN[1] - bx.SPAN[0] >= PHASE_NEEDS


def test_the_product_is_linked_at_its_laid_address_and_holds_the_three_ports():
    """BX1b: each port's symbol in the product, its ROM text the entry to the next routine's; every call priced."""
    product = bx.product()
    assert product.base == bx.SPAN[0]
    assert set(bx.PORTED) == {PRT, AUX, PRIME} and all(port.symbol in product.symbols for port in bx.PORTED.values())
    assert (bx.PORTED[PRIME].rom_text[1] - PRIME) == PRIME_TEXT_BYTES and bx.priced_calls() == tuple(bx.CALLS)


# ---- R-BX1b-1: EACH PORT'S BYTE AIM — the ROM's bytes, plus the widening of each call out of `bsr`'s reach --------------------
# The widening, DERIVED from the ROM's text (`rom_data.instructions`, objdump): each `bsr` / `bra` whose target is ROM text
# outside every port (a ROM routine, out of reach of a `bsr` from the product: R-BX1b-1) becomes `jsr` / `jmp` abs.l — +2 B
# from `.w`, +4 B from `.s`; one into another port stays in the product, by name. Pinned site by site, so the aim cannot drift.
WIDENED = {
    PRT: {0xfc2106: 2, 0xfc2110: 2, 0xfc2114: 4, 0xfc2116: 4, 0xfc211c: 4, 0xfc2120: 2},     # Giaccess x2, strobe, BUSY, ...
    AUX: {0xfc2156: 2, 0xfc2188: 2},                                                         # ring_get, the RTS clear
    PRIME: {0xfc21d4: 2},                                                                    # the transmitter's prime
}
AIMS = {PRT: 50, AUX: 78, PRIME: 28}
PRIME_TEXT_BYTES = 26
BAR = 1.10                              # R-BX-10's ceiling over the aim
OURS_BYTES = {PRT: 50, AUX: 76, PRIME: 28}      # the product's, at -O2 (BX_CFLAGS)
_WIDENING = {"w": 2, "s": 4}
_BSR_OR_BRA = re.compile(r"b(?:sr|ra)([sw]) 0x([0-9a-f]+)$")
# A `(d16,pc)` operand (`jsr` / `jmp` / `lea` / `pea` / any other) into ROM text would widen too (+2 B to abs.l), which
# R-BX1b-1 does not count: no ported text holds one, and a port that does is refused here (review RBX1b's NIT) — a ruling.
_PC_RELATIVE_OPERAND = re.compile(r"%pc@\(")


def _widened(entry):
    lo, hi = bx.PORTED[entry].rom_text
    found = {}
    for site, text in rom_data.instructions(lo, hi):
        branch = _BSR_OR_BRA.match(text or "")
        target = int(branch.group(2), 16) if branch else None
        assert branch or not re.match(r"b[a-z]+[sw] 0x", text or "") or lo <= int(text.split("0x")[1], 16) < hi, (
            f"{site:#x} {text}: a conditional branch out of the port's text — no `jsr` / `jmp` widens it")
        assert not _PC_RELATIVE_OPERAND.search(text or ""), f"{site:#x} {text}: a (d16,pc) operand R-BX1b-1's aim does not count"
        if branch and not any(port_lo <= target < port_hi for port_lo, port_hi in (p.rom_text for p in bx.PORTED.values())):
            found[site] = _WIDENING[branch.group(1)]
    return found


@pytest.mark.parametrize("entry", (PRT, AUX, PRIME))
def test_each_port_s_byte_aim_is_its_rom_bytes_and_its_widening_and_ours_is_within_the_bar(entry):
    lo, hi = bx.PORTED[entry].rom_text
    assert _widened(entry) == WIDENED[entry]
    assert hi - lo + sum(WIDENED[entry].values()) == AIMS[entry]
    sizes = {symbol.name: symbol.size for symbol in transcription.symbol_table(bx.PRODUCT_DIRECTORY / "bx.elf")}
    assert sizes[bx.PORTED[entry].symbol] == OURS_BYTES[entry] <= int(BAR * AIMS[entry])


def test_every_absolute_reference_into_the_span_is_the_vdi_s_or_the_line_a_s():
    """Every longword of the ROM naming an address in the span, outside it: the VDI's two opcode tables (the text-attribute
    calls), three of the VDI's own calls, and the Line-A's two TextBlt entries — the opcode table's `$a008` and the BLITTER
    set's tenth vector (copied to RAM by the Line-A vector set, the blitter set then live). None is BIOS, XBIOS or GEMDOS
    code (the blitter set is a Line-A table in the BIOS's range, which the VDI / Line-A text calls through)."""
    rom = bytes(BASE_IMAGE[emu.ROM_BASE:emu.ROM_END])
    named = {emu.ROM_BASE + at for at in range(0, len(rom) - boot.LONG_BYTES + 1, boot.WORD_BYTES)
             if bx.SPAN[0] <= struct.unpack_from(">I", rom, at)[0] < bx.SPAN[1]}
    outside = {at for at in named if not bx.SPAN[0] <= at < bx.SPAN[1]}
    tables = (vdi.VDI_OPCODE_TABLE, vdi.VDI_OPCODE_TABLE_EXT + (vdi.VDI_OPCODE_EXT_LAST - vdi.VDI_OPCODE_EXT_FIRST + 1)
              * vdi.LONG_BYTES)
    textblt = (vdi.LINEA_VECTOR_TEXTBLT - vdi.LINEA_VECTORS) // vdi.LONG_BYTES
    assert {at for at in outside if not tables[0] <= at < tables[1]} == {
        vdi.LINEA_BLITTER_SET + textblt * vdi.LONG_BYTES, vdi.LINEA_OPCODE_TABLE + LINEA_TEXTBLT_OPCODE * vdi.LONG_BYTES,
        *VDI_CALLS_INTO_THE_SPAN}


def _pc_relative_target(rom, at):
    """Where the word at image offset `at` reaches PC-relatively, read as an instruction — or None."""
    word = struct.unpack_from(">H", rom, at)[0]
    pc = emu.ROM_BASE + at + boot.WORD_BYTES
    if word & BRANCH_MASK == BRANCH:
        displacement = word & 0xff
        if displacement == 0:
            return pc + struct.unpack_from(">h", rom, at + boot.WORD_BYTES)[0]
        return None if displacement == SHORT_DISPLACEMENT_LONG else pc + struct.unpack(">b", bytes([displacement]))[0]
    if word in PC_RELATIVE_D16 or word & LEA_PC_MASK == LEA_PC:
        return pc + struct.unpack_from(">h", rom, at + boot.WORD_BYTES)[0]
    return None


def test_every_pc_relative_reference_into_the_span_is_the_vdi_s_or_the_line_a_s():
    """...AND EVERY PC-RELATIVE ONE (review RBX1a's RQ-1), a word-by-word decode of the whole ROM outside the span: the VDI's
    v_gtext, the blitter TextBlt body's branches back from past the limit, the CPU TextBlt's call of act_siz — and one word
    that is no instruction, named. No BIOS, XBIOS or GEMDOS text among them."""
    rom = bytes(BASE_IMAGE[emu.ROM_BASE:emu.ROM_END])
    found = {emu.ROM_BASE + at for at in range(0, len(rom) - boot.LONG_BYTES + 1, boot.WORD_BYTES)
             if not bx.SPAN[0] <= emu.ROM_BASE + at < bx.SPAN[1]
             and bx.SPAN[0] <= (_pc_relative_target(rom, at) or 0) < bx.SPAN[1]}
    assert found == set(PC_RELATIVE_INTO_THE_SPAN)
    assert min(found) >= addrs.VDI_ROM_ENTRY


# ---- R-BX1a-1 AS R-BX1c-5 NARROWS IT: NO ROM BYTE INSIDE THE SPAN RUN ON A LAID RUN -------------------------------------------
# THE ENDS, EXACT (review RBX1c's 4): a probe of ONE ROM instruction, stopped at the next — inside the span at each end
# (the first instruction of the ROM's past our body, the last wholly under BX_LAID_LIMIT) and just outside it at each end
# (the last instruction under BX_LAID_AT, the one AT BX_LAID_LIMIT), so the refusal narrowed or widened by one instruction
# at either end is named; read off the ROM's instruction stream from a known instruction start under each end. Beside
# them, calls entered at a ROM `rts` (each returns to the call's own address at once): just outside each end, and the VDI /
# Line-A text below the span the old rule refused.
LOW_ROUTINE_TEXT = 0xfcdbbe             # a loop's head (its closing `blt.w` at `$fcdcfc` returns here): under BX_LAID_AT
HIGH_ROUTINE_TEXT = 0xfcf736            # `$fcf676`'s `bne.w` target past the credit string: the span's last routine's text
PROBE_REACH = 0x10                      # how far past an end the stream is read: the instruction after it
CARRY = 0x0001                          # SR's C: `bcc.s` at BX_LAID_LIMIT then falls through to its next instruction
BELOW_THE_SPAN_RTS = 0xfcd754           # the routine before v_gtext's, under the floppy's span: below BX_LAID_AT
ABOVE_THE_SPAN_RTS = 0xfcf962           # the blitter TextBlt body's `rts` past BX_LAID_LIMIT
INSIDE_LOW = "the ROM's first instruction in the span past our body, alone"
INSIDE_HIGH = "the ROM's last instruction wholly in the span, alone"
UNDER_LOW = "the ROM's last instruction under the span, alone"
AT_HIGH = "the ROM's instruction at the span's limit, alone"
BELOW, ABOVE = "an `rts` just below the span", "an `rts` just past the span"
LINEA_INIT_BY_ITS_TRAP = "$a000 (linea_init), trapped from RAM: through the Line-A dispatcher"
LINEA_SET = "the Line-A vector set, entered: B5's call"
VQ_COLOR_S_RTS = "vq_color's `rts`, entered: the last VDI body"
# The trap's caller: `dc.w $a000 / rts` in the snapshot's empty TPA, under the return address (`m68k-elf-as -m68000`).
LINEA_CALLER_AT = bx.RETURNS_TO - 0x100
LINEA_INIT_CALLER = bytes.fromhex("a000" "4e75")
VQ_COLOR_RTS_AT = 0xfd2ed0              # vq_color ($fd2e84)'s one `rts`
REFUSED = (INSIDE_LOW, INSIDE_HIGH)
OUTSIDE = (UNDER_LOW, AT_HIGH, BELOW, ABOVE, LINEA_INIT_BY_ITS_TRAP, LINEA_SET, VQ_COLOR_S_RTS)


def _stream(lo, hi):
    return [at for at, _text in rom_data.instructions(lo, hi)]


@functools.cache
def end_probes():
    """`{name: (instruction, the next)}` of the four one-instruction probes, read off the ROM and our body's end."""
    body = bx.product()
    body_end = body.base + len(body.code)
    low, high = _stream(LOW_ROUTINE_TEXT, body_end + PROBE_REACH), _stream(HIGH_ROUTINE_TEXT, bx.SPAN[1] + PROBE_REACH)

    def alone(stream, at):
        return at, stream[stream.index(at) + 1]

    return {INSIDE_LOW: alone(low, next(at for at in low if at >= body_end)),
            UNDER_LOW: alone(low, max(at for at in low if at < bx.SPAN[0])),
            INSIDE_HIGH: alone(high, max(at for at in high if at < bx.SPAN[1])),
            AT_HIGH: alone(high, bx.SPAN[1])}


@functools.cache
def span_calls():
    probes = {name: bx.Call(at, {"sr": bx.CALLER_SR | CARRY}, {}, None, stop=after)
              for name, (at, after) in end_probes().items()}
    return {**probes,
            BELOW: bx.Call(BELOW_THE_SPAN_RTS, {}, {}, None),
            ABOVE: bx.Call(ABOVE_THE_SPAN_RTS, {}, {}, None),
            LINEA_INIT_BY_ITS_TRAP: bx.Call(LINEA_CALLER_AT, {}, {LINEA_CALLER_AT: LINEA_INIT_CALLER}, None),
            LINEA_SET: bx.Call(boot_display.CONSTANTS["ROM_LINEA_SET_VECTORS"], {}, {}, None),
            VQ_COLOR_S_RTS: bx.Call(VQ_COLOR_RTS_AT, {}, {}, None)}


def test_the_span_s_ends_are_bx_h_s_and_each_probe_lies_where_named():
    """The ends from bx.h; each one-instruction probe at the end it names (the last inside one ending AT the limit, the
    first past our body the first at or after its end); each `rts` where named."""
    body, probes = bx.product(), end_probes()
    assert bx.SPAN == (bx.CONSTANTS["BX_LAID_AT"], bx.CONSTANTS["BX_LAID_LIMIT"])
    assert probes[UNDER_LOW][0] < bx.SPAN[0] <= probes[UNDER_LOW][1]
    assert body.base + len(body.code) <= probes[INSIDE_LOW][0] < body.base + len(body.code) + PROBE_REACH
    assert probes[INSIDE_HIGH] == (probes[INSIDE_HIGH][0], bx.SPAN[1]) and probes[AT_HIGH][0] == bx.SPAN[1]
    assert BELOW_THE_SPAN_RTS < bx.SPAN[0] and bx.SPAN[1] <= ABOVE_THE_SPAN_RTS
    assert all(_rom_word(at) == RTS for at in (BELOW_THE_SPAN_RTS, ABOVE_THE_SPAN_RTS, VQ_COLOR_RTS_AT))
    assert addrs.LINEA_ROM_DISPATCH < VQ_COLOR_RTS_AT and not bx.SPAN[0] <= VQ_COLOR_RTS_AT < bx.SPAN[1]


@pytest.mark.parametrize("name", REFUSED)
def test_a_laid_run_of_the_rom_s_bytes_inside_the_span_is_refused_by_name_at_both_ends(name):
    """THE RULE, ENFORCED at each end of the span: the product laid, one ROM instruction run inside it is refused, naming
    the span — and the same run unlaid stops where it should."""
    call = span_calls()[name]
    with pytest.raises(boot.Refused, match=r"ran \d+ cycles of the ROM's bytes inside its span .*R-BX1c-5"):
        bx.run(name, laid=bx.pieces(), calls=span_calls())
    assert bx.run(name, calls=span_calls()).stop == bx.stop_of(call)


@pytest.mark.parametrize("name", OUTSIDE)
def test_a_laid_run_of_the_rom_s_text_outside_the_span_is_no_refusal(name):
    """...and outside it: the one instruction under each end and at the limit, the `rts` past each end, the text
    R-BX1a-1 refused and R-BX1c-5 does not (the Line-A dispatcher and vector set, B5's; the last VDI body) — laid, each
    stops where it should."""
    assert bx.run(name, laid=bx.pieces(), calls=span_calls()).stop == bx.stop_of(span_calls()[name])


def _filled_span():
    words = (bx.SPAN[1] - bx.SPAN[0]) // boot.WORD_BYTES
    return boot.overlaid(bx.SPAN[0], struct.pack(f">{words}H", *[ILLEGAL] * words))


@pytest.mark.parametrize("name", bx.CALLS)
def test_the_rom_s_own_call_neither_reads_nor_runs_the_span(name):
    """THE SPAN'S PREMISE on every run that lays the product (at BX1a, the Bconin calls; the chain's at BX1c): the ROM's
    own call with the whole span filled with `illegal` is the run without it on EVERY surface — its frames too — and to
    the instruction and the cycle."""
    plain, filled = bx.run(name), bx.run(name, laid=_filled_span())
    assert boot_floppy.slice_differences(plain, filled, ()) == []
    assert (plain.instructions, plain.cycles) == (filled.instructions, filled.cycles)


def test_a_run_that_steps_into_the_filled_span_is_not_the_same_run():
    """...the premise's own red: a call whose driver is a jump into the span runs the filled words and is refused."""
    with pytest.raises(boot.Refused):
        bx.run(bx.AUX_NO_FLOW, laid=boot.overlays(_filled_span(), boot.overlaid(AUX, bx.stub(bx.SPAN[0]))))


# ---- THE CHAIN'S FILL PROOF (R-BX1c-5; BX1a deferred it here) --------------------------------------------------------------
# OUR WHOLE BOOT, the reset to gem_entry (`boot_chain.ours`), on EVERY chain, run with an overlay laid beside its own on
# EVERY run of it — each slice's `boot.run` and B4's `boot_launch.run` (review RBX1c's 1: B4 runs through the launch's own
# run, which a patch of `boot.run` alone never reaches). The span filled with `illegal`: the boot neither runs nor reads
# it, so the BX product may lie there on a chain run. Its SENSITIVITY, a word each leg does run filled: v_clrwk's first
# (B5's, through `boot.run`) and GEMDOS's trap entry's first (B4's alone, through `boot_launch.run`).
V_CLRWK_S_FIRST_WORD = boot.overlaid(addrs.VDI_ROM_V_CLRWK, struct.pack(">H", ILLEGAL))
GEMDOS_TRAP_S_FIRST_WORD = boot.overlaid(addrs.GEMDOS_TRAP1, struct.pack(">H", ILLEGAL))
COLD_CHAIN = boot_chain.SLICES["boot chain, COLD"]


def _beside(laid, overlay):
    return boot.overlays(*(boot.pieces_of(laid) if laid else ()), overlay)


def _our_chain_beside(monkeypatch, chain, overlay, legs=("slices", "launch")):
    """Our `chain` with `overlay` laid on every run of each leg named — the slices' `boot.run`, B4's `boot_launch.run` —
    beside each run's own pieces; the cached chain untouched."""
    run, launch = boot.run, boot_chain.boot_launch.run

    def run_beside(machine, until, *args, laid=None, **kwargs):
        return run(machine, until, *args, laid=_beside(laid, overlay), **kwargs)

    def launch_beside(machine, disk_image, until, spans, laid=None, **kwargs):
        return launch(machine, disk_image, until, spans, laid=_beside(laid, overlay), **kwargs)

    with monkeypatch.context() as patched:
        if "slices" in legs:
            patched.setattr(boot, "run", run_beside)
        if "launch" in legs:
            patched.setattr(boot_chain.boot_launch, "run", launch_beside)
        return boot_chain.ours.__wrapped__(chain)


@pytest.mark.parametrize("name", boot_chain.SLICES)
def test_our_chain_with_the_span_filled_is_the_same_boot_on_every_surface(monkeypatch, name):
    """Every step of the boot — its machine, stop, ledgers, answers, carry and its own cycles read off each run — equal."""
    chain = boot_chain.SLICES[name]
    assert _our_chain_beside(monkeypatch, chain, _filled_span()) == boot_chain.ours(chain)


def _named_apart(monkeypatch, overlay, legs):
    """The steps of the COLD chain `overlay` changes on `legs` — or the refusal's text, which names it."""
    try:
        filled = _our_chain_beside(monkeypatch, COLD_CHAIN, overlay, legs)
    except boot.Refused as refused:
        return str(refused)
    return [plain.name for plain, other in zip(boot_chain.ours(COLD_CHAIN), filled) if plain != other]


def test_our_chain_with_a_word_b5_runs_filled_is_not_the_same_boot(monkeypatch):
    """...the proof's sensitivity on the slices' leg: v_clrwk's first word filled (below the span; the boot's B5 runs it)
    is named — the boot refused, or a step apart."""
    assert not bx.SPAN[0] <= addrs.VDI_ROM_V_CLRWK < bx.SPAN[1]
    assert _named_apart(monkeypatch, V_CLRWK_S_FIRST_WORD, ("slices",)), "v_clrwk filled and the boot the same"


def test_our_chain_with_a_word_b4_runs_filled_is_not_the_same_boot(monkeypatch):
    """...and on B4's leg: GEMDOS's trap entry's first word filled, laid through `boot_launch.run` alone (so no slice
    before B4 sees it), is named — B4 refused, or B4 apart and only B4."""
    apart = _named_apart(monkeypatch, GEMDOS_TRAP_S_FIRST_WORD, ("launch",))
    assert apart and (isinstance(apart, str) or apart == [boot_chain.B4]), apart


# ---- THE CALLS' MACHINES -------------------------------------------------------------------------------------------------------
def test_the_device_tables_reach_the_three_drivers_and_the_ports_texts_end_where_named():
    assert (AUX, PRT) == (0xfc2150, 0xfc2104)
    assert _rom_word(AUX_TEXT[1] - boot.WORD_BYTES) == RTS and _rom_word(PRT_TEXT[1] - boot.LONG_BYTES) == BRA_W
    assert _rom_word(bx.PORTED[PRIME].rom_text[1] - boot.WORD_BYTES) == RTS
    assert bx.bcon.table_entries(addrs.XCONOUT_TABLE)[bx.DEVICE_RS232] == addrs.XCONOUT_RS232
    assert {call.driver for call in bx.CALLS.values()} == {AUX, PRT, addrs.XCONOUT_RS232}


def test_each_call_returns_its_byte_down_its_own_arm():
    """The machines reach what their names say, on the ROM's own run: the byte in D0 each time; no flow tail run in mode 0
    (off the profile); the XON written to the idle transmitter, or left pending for a busy one; port A's RTS bit cleared;
    the printer's BUSY line read once, asserted, then port B."""
    runs, flow_tail = {}, {}
    for name in bx.CALLS:
        runs[name] = bx.run(name)
        flow_tail[name] = emu.prof_cycles(*AUX_FLOW_TAIL)      # (`bx.run` profiles every run)
    assert all(done.stop == bx.RETURNS_TO and done.machine.registers["d0"] == bx.A_BYTE for done in runs.values())
    assert flow_tail[bx.AUX_NO_FLOW] == 0 and all(flow_tail[name] for name in (bx.AUX_XON, bx.AUX_XON_BUSY, bx.AUX_RTS))
    assert runs[bx.AUX_NO_FLOW].hardware_writes == () and runs[bx.AUX_NO_FLOW].psg_events == ()
    assert runs[bx.AUX_XON].hardware_writes == ((addrs.MFP_UDR, 1, XON),)
    assert runs[bx.AUX_XON_BUSY].machine.ram[addrs.RS232_PENDING_CHARACTER] == XON
    assert runs[bx.AUX_RTS].psg_events[-1] == (emu.os_map.OS_PSG_EVENT_WRITE, addrs.PSG_PORT_A,
                                               bx.PSG_PORT_A_ON_ENTRY & ~PSG_PORT_A_RTS & 0xff)
    assert runs[bx.PRT_BUSY].hardware_reads == ((addrs.MFP_GPIP, bx.GPIP_BUSY),)
    assert runs[bx.PRT_BUSY].psg_events[-1] == (emu.os_map.OS_PSG_EVENT_READ, addrs.PSG_PORT_B, bx.A_BYTE)
    assert runs[bx.AUX_OUT].hardware_writes == ((addrs.MFP_UDR, 1, bx.A_BYTE),)
    # R-BX1b-4's three boundaries: over the mark past the wrap and never held off, nothing sent and the flag as staged; at
    # the mark exactly, the XON sent and the flag cleared.
    held_off = {name: runs[name].machine.ram[bx.RS232_LOCAL_STOPPED] for name in bx.CALLS}
    assert runs[bx.AUX_WRAPPED].hardware_writes == runs[bx.AUX_NOT_HELD_OFF].hardware_writes == ()
    assert (held_off[bx.AUX_WRAPPED], held_off[bx.AUX_NOT_HELD_OFF], held_off[bx.AUX_AT_THE_MARK]) == (0xff, 0, 0)
    assert runs[bx.AUX_AT_THE_MARK].hardware_writes == ((addrs.MFP_UDR, 1, XON),)


def test_bconout_aux_s_driver_falls_into_our_prime_on_our_shore_and_the_rom_s_on_its_own():
    """R-BX1b-2: the ROM's Bconout(AUX:) text runs on BOTH shores to its fall-in at `$fc21c2` — on ours into our jump there
    and our body, on the ROM's into its own prime."""
    rom_driver = (addrs.XCONOUT_RS232, PRIME)
    bx.run(bx.AUX_OUT)
    the_rom_s = (emu.prof_cycles(*rom_driver), emu.prof_cycles(*bx.PORTED[PRIME].rom_text))
    bx.ours(bx.AUX_OUT)
    ours = (emu.prof_cycles(*rom_driver), emu.prof_cycles(PRIME, PRIME + bx.STUB_BYTES))
    assert the_rom_s[0] == ours[0] > 0 and the_rom_s[1] > 0 and ours[1] == boot_floppy.JMP_CYCLES


def _deepest(done):
    return emu.STACK_TOP - min(start for start, _length in done.stored if emu.STACK_GUARD_LO <= start < emu.STACK_TOP)


def test_each_call_s_depth_is_pinned_on_both_shores_and_each_driver_s_frames_are_its_deepest():
    """`DEPTHS` per call, on the ROM's shore and ours (the floppy's per-row pin); `CALL_FRAMES` per driver, exactly the
    deepest of its calls."""
    assert {name: _deepest(bx.run(name)) for name in bx.CALLS} == DEPTHS
    assert {name: _deepest(bx.ours(name).slice) for name in bx.CALLS} == DEPTHS
    deepest = {}
    for name, call in bx.CALLS.items():
        deepest[call.driver] = max(deepest.get(call.driver, 0), DEPTHS[name])
    assert deepest == bx.CALL_FRAMES


@pytest.mark.parametrize("name", bx.CALLS)
def test_the_mask_applied_is_the_call_s_own_frames_and_nothing_more(name):
    """THE APPLIED MASK ITSELF (review RBX1a's RQ-2): `frames` is `CALL_FRAMES[driver]` under the entry SP, exactly."""
    call = bx.CALLS[name]
    assert bx.frames(call) == ((emu.STACK_TOP - bx.CALL_FRAMES[call.driver], emu.STACK_TOP),)


def _with_ram(shore, at):
    machine = shore.slice.machine
    ram = bytearray(machine.ram)
    ram[at] ^= 1
    return shore._replace(slice=shore.slice._replace(machine=machine._replace(ram=bytes(ram))))


def _with_stored(shore, at):
    return shore._replace(slice=shore.slice._replace(stored=(*shore.slice.stored, (at, 1))))


@pytest.mark.parametrize("name", bx.CALLS)
def test_a_byte_just_under_the_frames_changed_or_stored_is_named_and_one_inside_is_not(name):
    """...and its negatives (test_boot_floppy_upper.py's): a byte one under the frames changed is named on `ram`, stored on
    `stored` — each alone; the frames' own bottom byte changed is not held."""
    rom, mine = bx.the_rom_s(name), bx.ours(name)
    bottom = emu.STACK_TOP - bx.CALL_FRAMES[bx.CALLS[name].driver]
    assert bx.differences(name, rom, _with_ram(mine, bottom - 1)) == [f"ram, first at {bottom - 1:#x}"]
    assert bx.differences(name, rom, _with_stored(mine, bottom - 1)) == [
        f"stored: the addresses stored differ, first at {bottom - 1:#x}"]
    assert bx.differences(name, rom, _with_ram(mine, bottom)) == []


@pytest.mark.parametrize("name, ledger", ((bx.AUX_XON, "hardware_writes"), (bx.AUX_XON, "io_reads"),
                                          (bx.AUX_RTS, "psg_events"), (bx.PRT_BUSY, "hardware_reads")))
def test_each_ledger_changed_alone_is_named(name, ledger):
    """The ledgers on the BX side too (review RBX1a's NIT: mutants MD / MJ lived in this file): a ledger one entry short."""
    rom, mine = bx.the_rom_s(name), bx.ours(name)
    shorter = mine._replace(slice=mine.slice._replace(**{ledger: getattr(mine.slice, ledger)[:-1]}))
    assert bx.differences(name, rom, shorter) == [f"{ledger}: the ROM's and ours differ"]


@pytest.mark.parametrize("name", bx.CALLS)
def test_each_call_s_jump_is_one_laid_jump_off_the_profile(name):
    """R-BX1b-3's netted cycles, MEASURED: each call enters exactly one laid jump (its driver's, or prime's from Bconout's
    fall-in; our AUX: calls our prime by name), so its jump cycles are one `jmp` abs.l's."""
    assert bx.priced(name).jump == boot_floppy.JMP_CYCLES


# ---- THE ROW KIND: BOTH SHORES -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", bx.CALLS)
def test_with_the_product_laid_each_call_is_the_rom_s_on_every_surface(name):
    assert bx.differences(name, bx.the_rom_s(name), bx.ours(name)) == []


# A RELAY OF AUX:'s NO-FLOW PATH — TEST-ONLY BYTES, NOT A PORT (BX1b's): laid at BX_LAID_AT, reached by the jump at AUX:'s
# entry; the ROM's instructions for flow mode 0 with ring_get called by address (`m68k-elf-as -m68000`, offline):
#         lea     $c54.w,a0          | 41f8 0c54
#         jsr     $fc2892            | 4eb9 00fc 2892     (ring_get, the ROM's, run on both shores)
#         move.w  d0,-(sp)           | 3f00
#         tst.b   32(a0)             | 4a28 0020          (the flow mode: 0 for the no-flow call)
#         move.w  (sp)+,d0           | 301f
#         rts                        | 4e75
RELAY_CODE = bytes.fromhex("41f80c54" "4eb900fc2892" "3f00" "4a280020" "301f" "4e75")
# ...AND ITS MUTANT: `addq.w #1,d0` (5240) before the `rts` — D0 one off, every other surface the ROM's.
MUTANT_CODE = RELAY_CODE[:-2] + bytes.fromhex("5240") + RELAY_CODE[-2:]
RELAY_SYMBOL = "bx_relay"
RELAY_PORTED = {AUX: bx.Ported(RELAY_SYMBOL, AUX_TEXT)}


def relay(code=RELAY_CODE):
    return bx.Product(bx.SPAN[0], code, {RELAY_SYMBOL: bx.SPAN[0]})


def test_a_laid_relay_is_the_rom_s_call_priced_each_shore_its_own():
    """THE KIND WITH A BODY THAT RUNS: our jump at AUX:'s entry, our bytes in the span — every surface the ROM's; ours its
    jump's 12 cycles and its body's, the ROM's its driver text's (ring_get, which both run, outside both), the rest equal."""
    price = bx.priced(bx.AUX_NO_FLOW, relay(), RELAY_PORTED)
    ours, the_rom_s = price.own
    assert ours > boot_floppy.JMP_CYCLES and the_rom_s > 0
    assert price.ours.cycles - ours == price.the_rom_s.cycles - the_rom_s == price.rest > 0


def test_a_laid_relay_returning_d0_one_off_is_named_on_the_registers_alone():
    """THE KIND'S NEGATIVE: one register wrong, every other surface the ROM's — named, and named alone."""
    found = bx.differences(bx.AUX_NO_FLOW, bx.the_rom_s(bx.AUX_NO_FLOW, RELAY_PORTED),
                           bx.ours(bx.AUX_NO_FLOW, relay(MUTANT_CODE), RELAY_PORTED))
    assert len(found) == 1 and found[0].startswith("registers") and "'d0': ('0xa5', '0xa6')" in found[0]
    with pytest.raises(AssertionError, match="ours differs from the ROM's"):
        bx.priced(bx.AUX_NO_FLOW, relay(MUTANT_CODE), RELAY_PORTED)


# A JUMP WHOSE BODY FALLS BACK INTO THE ROM'S DRIVER — PRT:'s first instruction and its Giaccess call made, then the ROM's own
# text from `$fc210a` on (`m68k-elf-as -m68000`, offline):
#         moveq   #7,d1              | 7207
#         jsr     $fc2eac            | 4eb9 00fc 2eac     (Giaccess)
#         jmp     $fc210a            | 4ef9 00fc 210a     (back into the ROM's PRT: text, past our jump)
INTO_THE_ROM_CODE = bytes.fromhex("7207" "4eb900fc2eac" "4ef900fc210a")


def test_a_laid_jump_back_into_the_rom_s_driver_text_is_refused_by_name():
    """THE FALSE GREEN (R-P4-2's guard): it would be measured equal on the ROM's own instructions — refused off the profile,
    naming the text it ran."""
    ported = {PRT: bx.Ported(RELAY_SYMBOL, PRT_TEXT)}
    with pytest.raises(boot.Refused, match=rf"executed the ROM's text a port replaces \[{PRT + bx.STUB_BYTES:#x}, "
                                           rf"{PRT_TEXT[1]:#x}\)"):
        bx.ours(bx.PRT_BUSY, relay(INTO_THE_ROM_CODE), ported)
