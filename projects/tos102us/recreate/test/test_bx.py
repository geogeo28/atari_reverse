"""THE BX PRODUCT, ITS ROW KIND AND ITS PORTS (boot BX1a, BX1b, BX1c; rulings R-BX1-5, R-BX1-6, R-BX1a-1, R-BX1b-1,
R-BX1b-2, R-BX1c-5).

THE PRODUCT (`include/bios/bx.h`, `make bx`): linked at `BX_LAID_AT` over a span of the VDI's / Line-A's text past
the floppy driver's, in the ROM's `$fc` page. That text IS run — by every VDI text call and Line-A TextBlt — so the span is
safe by a RULE (R-BX1a-1, narrowed by R-BX1c-5): a run that lays the product executes no ROM byte inside the span (`bx.run`
refuses one that does, by name, at both ends). What is held beside it: every ROM reference into the span, absolute or
PC-relative, is the VDI's or the Line-A's own (pinned exactly, its one false positive named); each call — every run that
lays the product — is the ROM's own run with the WHOLE span filled with `illegal` and without it, on every surface; and so
is our whole boot to gem_entry (the chain's fill proof, with its sensitivity: one word it runs filled is named).

THE PORTS (BX1b, `src/bios/bx/bx.c`): Bconin(PRT:), Bconin(AUX:) and `$fc21c2`; (BX2) XBIOS Blitmode, the mode set, blit_mode_get
and the Line-A vector set in C, and the blitter probe as the ROM's bytes (`probe.S`, R-BX2-2: pinned to the ROM's text but
the handler longword); (BX3) console_reinit and its cell setup in C, the cells' table carried — each its byte aim
(R-BX1b-1: the ROM's bytes and the widening of each call out of `bsr`'s reach, derived from the ROM's text and pinned)
within 1.10.

THE CONSOLE RE-INIT (BX3): Setscreen's resolution arm and setres's switching arms, the ROM's on both shores, reach our
`$fca914`; Vsync's one vertical blank a Phase-8 scheduled write (`bx.vblank_schedule`). The host cores' halts stay until BIND
(R-BX1-1: `src/xbios/setscreen.c`, `src/vdi/screen.c`).

THE PROBE'S BUS ERROR (R-BX2-1): our frame's stacked PC mapped back to the ROM's `$fc0f38` in the `faults` ledger alone —
pinned: the frame unmapped, or ours a word off, is named; any other field of it changed is named.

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

import aes_boot
import boot
import boot_chain
import boot_floppy
import boot_hwinit
import bx
import gemdos_process
import layouts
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
BLITMODE, PROBE, MODE_SET, MODE_GET, LINEA = (bx.BLITMODE, bx.BLITTER_PROBE, bx.BLIT_MODE_SET, bx.BLIT_MODE_GET,
                                              bx.LINEA_SET_VECTORS)
BX2_PORTS = (BLITMODE, PROBE, MODE_SET, MODE_GET, LINEA)
CONSOLE, CELLS = bx.CONSOLE_REINIT, bx.CONSOLE_CELLS
BX3_PORTS = (CONSOLE, CELLS)
GETTIME, SETTIME, RTC_PROBE, RTC_GETTIME, RTC_SETTIME = bx.GETTIME, bx.SETTIME, bx.RTC_PROBE, bx.RTC_GETTIME, bx.RTC_SETTIME
BX4A_PORTS = (GETTIME, SETTIME, RTC_PROBE, RTC_GETTIME, RTC_SETTIME)
CLOCKVEC, IKBD_GETTIME, IKBD_SETTIME = bx.IKBD_CLOCK_PACKET, bx.IKBD_GETTIME, bx.IKBD_SETTIME
BX4B_PORTS = (CLOCKVEC, IKBD_GETTIME, IKBD_SETTIME)
PUT_CHAR, PUT_STRING = bx.PRTBLK_PUT_CHAR, bx.PRTBLK_PUT_STRING
LST_OUT, PRTBLK_AUX_OUT = bx.PRTBLK_LST_OUT, bx.PRTBLK_AUX_OUT
PB1_PORTS = (PUT_CHAR, PUT_STRING, LST_OUT, PRTBLK_AUX_OUT)
PRTBLK = bx.PRTBLK
PB2_PORTS = (PRTBLK,)
SCR_DUMP = bx.SCR_DUMP
PB3_PORTS = (SCR_DUMP,)
RS232_RECEIVE, RS232_TRANSMIT, RS232_CTS = bx.RS232_RECEIVE, bx.RS232_TRANSMIT, bx.RS232_CTS
RS232_RECEIVE_ERROR, RS232_TRANSMIT_ERROR = bx.RS232_RECEIVE_ERROR, bx.RS232_TRANSMIT_ERROR
BX6_PORTS = bx.RS232_HANDLERS
CRASH, BOMB_DRAW = bx.CRASH, bx.BOMB_DRAW
BX7_PORTS = (CRASH, BOMB_DRAW)
CLOCK_PORTS = (*BX4A_PORTS, *BX4B_PORTS)
SETSCREEN, SETRES = addrs.XBIOS_SETSCREEN, addrs.VDI_ROM_SETRES
BX2_CALLS = tuple(name for name, call in bx.CALLS.items() if call.driver in (BLITMODE, LINEA))
BX3_CALLS = tuple(name for name, call in bx.CALLS.items() if call.driver in (SETSCREEN, SETRES))
BX4A_CALLS = tuple(name for name, call in bx.CALLS.items() if call.driver in BX4A_PORTS)
BX4B_CALLS = tuple(name for name, call in bx.CALLS.items() if call.driver == addrs.ISR_ACIA)    # the handler's, interrupted
PB1_CALLS = tuple(name for name, call in bx.CALLS.items() if call.driver == bx.PRTBLK)          # Prtblk's (PB1's, PB2's)
PB3_CALLS = tuple(name for name, call in bx.CALLS.items() if bx.port_of(call) == SCR_DUMP)   # the default's, however reached
PB3_DIRECT = tuple(name for name in PB3_CALLS if bx.CALLS[name].entry == SCR_DUMP)            # ...entered at its jump
BX6_CALLS = tuple(name for name, call in bx.CALLS.items() if call.driver in BX6_PORTS)      # each handler's, interrupted
BX7_CALLS = tuple(bx.CRASH_ROWS)                                                            # the CPU's, into the bombs
BCON_CALLS = tuple(name for name in bx.CALLS
                   if name not in (*BX2_CALLS, *BX3_CALLS, *BX4A_CALLS, *BX4B_CALLS, *PB1_CALLS, *PB3_CALLS, *BX6_CALLS,
                                     *BX7_CALLS))
ENTERED_AT_A_JUMP = tuple(name for name, call in bx.CALLS.items() if call.entry in bx.PORTED)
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
PB2_COLOUR_REFUSED = next(name for name in bx.REFUSED_SITES if "the colour escape" in name)
PB2_FRAME_ONLY = (bx.REFUSED_PORT, bx.REFUSED_TYPE, bx.REFUSED_DEST, bx.REFUSED_RES, bx.REFUSED_OFFSET, bx.REFUSED_DAISY,
                  bx.AUX_TEXT_NONE, bx.REFUSED_TYPE_X)
PB2_BAND_LOOP = (bx.G_DRAFT, bx.G_EPSON, bx.G_EPSON_DRAFT, bx.G_LOW, bx.G_MEDIUM, bx.G_COLOUR, bx.G_COLOUR_HIGH, bx.G_MASKS,
                 bx.G_ODD, bx.G_BANDS, bx.G_EPSON_SHORT, bx.G_TRIM, bx.G_ALL_BLANK, bx.G_BACKGROUND, bx.G_ALT_HELP,
                 bx.G_COLOUR_DARK, bx.G_COLOUR_TWO_ROWS, *bx.WIDE_BLOCKS,
                 *(name for name in bx.REFUSED_SITES if name != PB2_COLOUR_REFUSED))
PB3_FIRST_BYTE = tuple(name for (_res, byte), name in bx.DEFAULT_ROW_NAMES.items() if byte == bx.SCR_DUMP_FIRST_BYTE)
PB3_FIRST_COLUMN = (*(name for (_res, byte), name in bx.DEFAULT_ROW_NAMES.items() if byte == bx.FIRST_COLUMN_BYTE),
                    bx.SD_DRAFT, bx.SD_EPSON, bx.SD_COLOUR)
PB3_REFUSED = (bx.SD_DAISY, *bx.SD_NONE.values(), bx.SD_AUX_DAISY, bx.SD_AUX_NONE, bx.SD_SINGLE_SHEETS, bx.SD_DRAFT_NONE)
# Each call's deepest store under its entry SP, on BOTH shores but where `OUR_DEPTHS` says (the floppy's per-row pin):
# no-flow and the other two AUX: arms stop at ring_get's frame, the idle XON goes on into the transmitter's prime, PRT:
# through Giaccess.
DEPTHS = {bx.AUX_NO_FLOW: 0x8, bx.AUX_XON: 0xc, bx.AUX_XON_BUSY: 0x8, bx.AUX_RTS: 0x8, bx.PRT_BUSY: 0x28, bx.AUX_OUT: 0xe,
          bx.AUX_WRAPPED: 0x8, bx.AUX_AT_THE_MARK: 0xc, bx.AUX_NOT_HELD_OFF: 0x8,
          # BX2: Blitmode under its probe's `bsr` — with no blitter the bus error's fourteen-byte frame below it — and the
          # Line-A vector set, which pushes nothing.
          **dict.fromkeys((bx.QUERY_NONE, bx.SET_BLITTER_NONE, bx.SET_HIGH_NONE), 0x12),
          **dict.fromkeys((bx.QUERY_ONE, bx.QUERY_SIGN, bx.SET_CPU_ONE, bx.SET_BLITTER_ONE, bx.SET_HIGH_ONE), 0x4),
          **dict.fromkeys((bx.LINEA_NONE, bx.LINEA_ONE), 0),
          # BX3: Setscreen's deepest is v_clrwk's under Vsync's frame; setres's its trap's frame and Setscreen's under it
          # (the trap's register save below `savptr`, the second window, apart: `test_a_trapping_call_s_save_is_exactly...`).
          **dict.fromkeys((bx.TO_LOW, bx.TO_MEDIUM, bx.TO_HIGH, bx.TO_RESERVED, bx.TO_MEDIUM_ELSEWHERE), 0x28),
          **dict.fromkeys((bx.SETRES_LOW_TO_MEDIUM, bx.SETRES_MEDIUM_TO_LOW, bx.SETRES_RESERVED_TO_MEDIUM), 0x36),
          # BX4a: the probe's `bsr` frame, and Settime's IKBD arm two calls deeper (its send under ikbd_settime's).
          **dict.fromkeys((bx.GETTIME_MEGA, bx.GETTIME_TICKED, bx.GETTIME_ADD_NOT_OR, bx.GETTIME_FLOATING, bx.GETTIME_PLAIN,
                           bx.SETTIME_MEGA,
                           bx.RTC_GETTIME_PLAIN, bx.RTC_SETTIME_PLAIN), 0x4),
          bx.SETTIME_PLAIN: 0xc,
          # BX4b: Gettime's wait under the send's settling `bsr`; Settime's carrying year as its other; the clock packet's
          # handler under isr_acia's nine-register save, the packet machine's four and its push, and clockvec's BCD `bsr`.
          bx.GETTIME_WAIT: 0x8, bx.SETTIME_PLAIN_CARRY: 0xc,
          **dict.fromkeys((bx.CLOCK_PACKET_IN_RANGE, bx.CLOCK_PACKET_PRE_1980), 0x48),
          # PB1: the ROM's Prtblk's text mode to PRT: under Giaccess's (the strobe's), to AUX: under the RS232 driver's;
          # the timed-out byte under prv_lst's BUSY test alone; the graphics block under its band loop's deeper frame.
          **dict.fromkeys((bx.PRT_TEXT_ONE, bx.PRT_TEXT_EIGHT, bx.PRT_ALT_HELP), 0x7e),
          **dict.fromkeys((bx.AUX_TEXT_ONE, bx.AUX_TEXT_EIGHT), 0x64), bx.PRT_TIMED_OUT: 0x5a, bx.PRT_GRAPHICS: 0x8a,
          bx.PRT_GRAPHICS_TIMED_OUT: 0x66, bx.AUX_TEXT_BUSY: 0x5e,
          # PB2: Prtblk's refusals and its empty text under its own frame alone; the colour escape's refusal under the colour
          # set-up's; every other graphics row under the band loop's (PRT_GRAPHICS's).
          **dict.fromkeys(PB2_FRAME_ONLY, 0x18), **dict.fromkeys(PB2_BAND_LOOP, 0x8a), PB2_COLOUR_REFUSED: 0x62,
          # PB3: the default's `pea` and `bsr` over Prtblk's — refusing its first byte under put_string's, its first
          # column's under the band loop's, a configuration under its own frame; the trailer to AUX: under the RS232
          # driver's; the VBL's fifteen-register save over Scrdmp's `jsr` and the default's; v_hardcopy's trap frame and the
          # dispatcher's (its save below `savptr` apart).
          **dict.fromkeys(PB3_FIRST_BYTE, 0x6a), **dict.fromkeys(PB3_FIRST_COLUMN, 0x92), **dict.fromkeys(PB3_REFUSED, 0x20),
          bx.SD_AUX_ABANDONED: 0x78, bx.SD_VBL: 0xd6, bx.SD_VBL_AGAIN: 0xd6, bx.SD_V_HARDCOPY: 0x9a,
          # BX6: each handler's register save (five longs, the errors' two and one), and under it the ROM text it calls —
          # the wrap's `bsr` alone (the full ring), the ring put's of the wrap, prime's of ring_get's of the wrap.
          **dict.fromkeys((bx.RX_XOFF, bx.RX_XON_BUSY, bx.CTS_IGNORED, bx.CTS_HIGH, bx.CTS_LOW_BUSY), 0x14),
          **dict.fromkeys((bx.RX_FULL, bx.RX_FULL_AT_WRAP, bx.TX_EMPTY, bx.TX_PENDING, bx.TX_REMOTE_STOPPED), 0x18),
          **dict.fromkeys((bx.RX_PLAIN, bx.RX_NO_FLOW, bx.RX_HELD_OFF, bx.RX_ALREADY_HELD, bx.RX_RTS, bx.RX_WRAPPED,
                            bx.RX_TAIL_AT_END, bx.RX_DC3_UNDER_RTS, bx.RX_DC1_NO_FLOW, bx.RX_NO_FLOW_AT_MARK), 0x1c),
          **dict.fromkeys((bx.RX_XON, bx.TX_SENT, bx.TX_BUSY_ONCE, bx.CTS_LOW), 0x20), bx.RX_ERROR: 0x8, bx.TX_ERROR: 0x4,
          # BX7: the fault's six-byte frame (the entry's `bsr.s` return and the drawer's `bsr` popped above it), Pterm0's
          # word and long under it and its trap's frame under them — every class, every mode.
          **dict.fromkeys(BX7_CALLS, 0x12)}
# ...but where OUR depth is not the ROM's (R-PB-2, the user 2026-12-15: Prtblk's rows pin the ROM's depth on its shore and
# ours as measured): since PB2 every Prtblk row runs OUR Prtblk, whose frame (`link #-12` and an eight-register save over
# the ROM's `link #0` and five) lies deeper — every row 0xe or 0x10 deeper but the helpers' own ten (0xa): PRTBLK's two
# windows WIDENED to ours (`bx.PRTBLK_WIDENED_WINDOWS`, a labelled mask).
OUR_DEPTHS = {**DEPTHS, **dict.fromkeys((bx.PRT_TEXT_ONE, bx.PRT_TEXT_EIGHT, bx.PRT_ALT_HELP), 0x8c),
              **dict.fromkeys((bx.AUX_TEXT_ONE, bx.AUX_TEXT_EIGHT), 0x72), bx.PRT_TIMED_OUT: 0x68,
              bx.PRT_GRAPHICS_TIMED_OUT: 0x70, bx.AUX_TEXT_BUSY: 0x6c,
              **dict.fromkeys(PB2_FRAME_ONLY, 0x28), **dict.fromkeys((bx.PRT_GRAPHICS, *PB2_BAND_LOOP), 0x94),
              PB2_COLOUR_REFUSED: 0x6c,
              # PB3: our Prtblk's frame the same 0xa deeper under the default, 0x10 refusing a configuration.
              **dict.fromkeys(PB3_FIRST_BYTE, 0x74), **dict.fromkeys(PB3_FIRST_COLUMN, 0x9c), **dict.fromkeys(PB3_REFUSED, 0x30),
              bx.SD_AUX_ABANDONED: 0x82, bx.SD_VBL: 0xe0, bx.SD_VBL_AGAIN: 0xe0, bx.SD_V_HARDCOPY: 0xa4}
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


def test_the_product_is_linked_at_its_laid_address_and_holds_the_thirty_one_ports():
    """BX1b's three, BX2's five, BX3's two, BX4a's five, BX4b's three, PB1's four, PB2's Prtblk, PB3's default, BX6's
    five handlers and BX7's bombs and drawer: each port's symbol in the product, its ROM text the entry to the next
    routine's; every call priced."""
    product = bx.product()
    assert product.base == bx.SPAN[0]
    assert set(bx.PORTED) == {PRT, AUX, PRIME, *BX2_PORTS, *BX3_PORTS, *CLOCK_PORTS, *PB1_PORTS, *PB2_PORTS, *PB3_PORTS,
                              *BX6_PORTS, *BX7_PORTS}
    assert all(port.symbol in product.symbols for port in bx.PORTED.values())
    assert (bx.PORTED[PRIME].rom_text[1] - PRIME) == PRIME_TEXT_BYTES and bx.priced_calls() == tuple(bx.CALLS)


# ---- R-BX1b-1: EACH PORT'S BYTE AIM — the ROM's bytes, plus the widening of each call out of `bsr`'s reach --------------------
# The widening, DERIVED from the ROM's text (`rom_data.instructions`, objdump): each `bsr` / `bra` whose target is ROM text
# outside every port AND out of a `bsr.w`'s reach from anywhere in the span (R-BX1b-1's letter: "the widening of each call out
# of `bsr`'s reach") becomes `jsr` / `jmp` abs.l — +2 B from `.w`, +4 B from `.s`; one into another port stays in the product,
# by name; one in reach widens nothing from `.w` (a `.s` in reach would need its `.w`, +2: none does). Pinned site by site.
WIDENED = {
    PRT: {0xfc2106: 2, 0xfc2110: 2, 0xfc2114: 4, 0xfc2116: 4, 0xfc211c: 4, 0xfc2120: 2},     # Giaccess x2, strobe, BUSY, ...
    AUX: {0xfc2156: 2, 0xfc2188: 2},                                                         # ring_get, the RTS clear
    PRIME: {0xfc21d4: 2},                                                                    # the transmitter's prime
    # BX2: every call is one port's of another (Blitmode's of the probe, the get and the set; the Line-A set's `jmp` of the
    # set) — by name in the product, none widened.
    **dict.fromkeys(BX2_PORTS, {}),
    # BX3: the font setup `$fc4a48` (`bsr.w`, ~37 KB under the span) widens; v_clrwk's tail `bra.w $fca654` reaches it from
    # anywhere in the span (20,908 B at the far end) and does not (review RBX3's M1); the cells call is the cells port's.
    # (Both aims stop at the code: the cells' 24-byte table, after it in the ROM and in our `.rodata`, counts on neither side.)
    CONSOLE: {0xfca93e: 2},
    CELLS: {},
    # BX4a: every call is a port's of another (the dispatch's of the probe; the read's and the set's of the probe; the read's
    # of its own digit walk) — none widened.
    **dict.fromkeys(BX4A_PORTS, {}),
    # BX4b: the four sends to the 6301 reach the ROM's ACIA routines (`$fc21f2`, `$fc221c`), out of reach from the span's
    # far end (54,798 B); the handler's BCD read and Settime's BCD put are Settime's port's text, by name.
    CLOCKVEC: {},
    IKBD_GETTIME: {0xfc1f5c: 2},
    IKBD_SETTIME: {0xfc1fc0: 2, 0xfc1fcc: 2, 0xfc1fd4: 2},
    # PB1: put_char's `jsr` of each output and put_string's `bsr` of put_char are ports' of each other — by name, none
    # widened; the outputs' `jsr (a0)` is the vector's.
    **dict.fromkeys(PB1_PORTS, {}),
    # PB2: Prtblk's every `bsr` is of put_char or put_string, PB1's ports — by name, none widened.
    PRTBLK: {},
    # PB3: the default's one `bsr`, of Prtblk, PB2's port — by name, none widened.
    SCR_DUMP: {},
    # BX6: the handlers' calls of the RS-232 text past them (the wrap `$fc28ea`, ring_put `$fc2878`, RTS set `$fc28cc`,
    # prime `$fc2836`) out of reach from the span's far end; the two errors call nothing.
    RS232_RECEIVE: {0xfc2736: 2, 0xfc2740: 2, 0xfc2772: 2, 0xfc2784: 2},
    RS232_TRANSMIT: {0xfc279e: 2},
    RS232_CTS: {0xfc27de: 4},
    RS232_RECEIVE_ERROR: {},
    RS232_TRANSMIT_ERROR: {},
    # BX7: the bombs' reset `bra.w $fc0030` out of reach from the span (a `jmp` abs.l); its `bsr.s` of the drawer, BX7's
    # other port, by name (a `bsr.w` in ours: the drawer lies past a `.s`'s reach, +2 over the aim, within the bar).
    CRASH: {0xfc0ba2: 2},
    BOMB_DRAW: {},
}
AIMS = {PRT: 50, AUX: 78, PRIME: 28, BLITMODE: 36, PROBE: 42, MODE_SET: 40, MODE_GET: 8, LINEA: 26, CONSOLE: 140, CELLS: 38,
        GETTIME: 14, SETTIME: 22, RTC_PROBE: 56, RTC_GETTIME: 190, RTC_SETTIME: 220, CLOCKVEC: 74, IKBD_GETTIME: 28,
        IKBD_SETTIME: 158, PUT_CHAR: 76, PUT_STRING: 46, LST_OUT: 28, PRTBLK_AUX_OUT: 28, PRTBLK: 4010, SCR_DUMP: 152,
        RS232_RECEIVE: 166, RS232_TRANSMIT: 28, RS232_CTS: 80, RS232_RECEIVE_ERROR: 34, RS232_TRANSMIT_ERROR: 26,
        CRASH: 84, BOMB_DRAW: 102}
PRIME_TEXT_BYTES = 26
BAR = 1.10                              # R-BX-10's ceiling over the aim
OURS_BYTES = {PRT: 50, AUX: 76, PRIME: 28,      # the product's, at -O2 (BX_CFLAGS)
              BLITMODE: 36, PROBE: 42, MODE_SET: 32, MODE_GET: 8, LINEA: 18, CONSOLE: 134, CELLS: 38,
              # BX4a: `rtc.S`, the ROM's bytes (R-BX4a-4) — the `.word`s spell the ROM's `and #imm` and `0(a1)`.
              GETTIME: 14, SETTIME: 22, RTC_PROBE: 56, RTC_GETTIME: 190, RTC_SETTIME: 220,
              # BX4b: the same `rtc.S`, the ROM's bytes but the four sends' `jsr` (R-BX4b-5) — a `.word` the BCD read's `and`s.
              CLOCKVEC: 74, IKBD_GETTIME: 28, IKBD_SETTIME: 158,
              # PB1 (C; the outputs' BIOS-routine contract and put_string's one call idiom in asm): put_char 62 — D0's
              # high word carried under the byte (review RPB1's B1) — and put_string 42 at -Os alone (R-PB1-1).
              PUT_CHAR: 62, PUT_STRING: 42, LST_OUT: 28, PRTBLK_AUX_OUT: 28,
              # PB2 (`prtblk.c`, its own TU at the target ABI, R-PB-1; plain C at -O2, R-PB2-1; R-PB2-3's copy): 0.930.
              PRTBLK: 3728,
              # PB3: `scrdump.S`, the ROM's bytes, its two tables in its text (R-PB3-2).
              SCR_DUMP: 152,
              # BX6: `rs232.S`, the ROM's bytes but the calls' `jsr` (R-BX-3) — its `btst #2,0(a2)` spelt `(0:w,%a2)`.
              RS232_RECEIVE: 166, RS232_TRANSMIT: 28, RS232_CTS: 80, RS232_RECEIVE_ERROR: 34, RS232_TRANSMIT_ERROR: 26,
              # BX7: `crash.S`, the ROM's bytes but the drawer's `bsr.w` and the reset's `jmp` (R-BX7-1); the drawer C
              # (R-BX7-4): 80 B of code, the ROM's 78 but its `move.w #15,d6` as `move.w` where `moveq` would clear the
              # caller's high word (review RBX7's B1) — and its tables the ROM's 24 bytes right after it, counted with it.
              CRASH: 86, BOMB_DRAW: 104}
# ...and their C TWIN's (`twin.elf`, R-BX4a-4 / R-BX4b-5): pinned exactly, NOT held to the bar — over it on the probe, the
# read and the set (the read's digit pairs and the set's splits by shifts and adds, the `movep.w` pair by byte moves), and
# on BX4b's handler and Settime (each BCD byte by a multiply and four subtracts, each field read from $e54 again): STATUS.
TWIN_BYTES = {GETTIME: 14, SETTIME: 22, RTC_PROBE: 82, RTC_GETTIME: 282, RTC_SETTIME: 348, CLOCKVEC: 168, IKBD_GETTIME: 28,
              IKBD_SETTIME: 316,
              # BX6's (R-BX-3): each an `interrupt_handler`, the receive's tests and the hold-off as C, each exit its own
              # restore and `rte` — over the `.S` on the receive, the transmit and CTS, under it on the two errors.
              RS232_RECEIVE: 272, RS232_TRANSMIT: 44, RS232_CTS: 116, RS232_RECEIVE_ERROR: 28, RS232_TRANSMIT_ERROR: 18,
              # BX7's (R-BX-3): the bombs as C, the dump's copy a C loop (under the `.S`); the drawer the shipped `bombs.c`.
              CRASH: 84, BOMB_DRAW: 104}
# A port's OTHER symbols, its bytes counted with it: the read's digit walk (`$fc4ce6`), and Settime's BCD put and the
# handler's BCD read (`$fc1fda`, `$fc1fee`, both in Settime's text) — none with a ROM entry of its own to jump. The twin
# inlines the BCD pair: its own helpers are the digit walk alone.
PORT_HELPERS = {RTC_GETTIME: ("bx_rtc_digits",), IKBD_SETTIME: ("bx_ikbd_bcd_put", "bx_ikbd_bcd_get"),
                BOMB_DRAW: ("bx_bomb_tables",)}
TWIN_HELPERS = {RTC_GETTIME: ("bx_rtc_digits",), BOMB_DRAW: ("bx_bomb_tables",)}
_WIDENING = {"w": 2, "s": 4}
_WIDENING_IN_REACH = {"w": 0, "s": 2}
BSR_W_REACH = 0x7ffe                    # a `bsr.w`'s d16 is taken from its PC + 2: -32,768 + 2 .. +32,767 + 2, the near end
_BSR_OR_BRA = re.compile(r"b(?:sr|ra)([sw]) 0x([0-9a-f]+)$")
# A `(d16,pc)` operand (`jsr` / `jmp` / `lea` / `pea` / any other) into ROM text would widen too (+2 B to abs.l), which
# R-BX1b-1 does not count: no ported text holds one, and a port that does is refused here (review RBX1b's NIT) — a ruling.
# BUT ONE: the cell setup's `lea (pc,d0.w)` of its OWN table, which the port carries with the code (its bytes the ROM's,
# `test_the_cells_table_is_the_rom_s_bytes`): no reach into ROM text, so nothing widens. Pinned site and target.
_PC_RELATIVE_OPERAND = re.compile(r"%pc@\(")
CELLS_TABLE = (bx.CONSTANTS["BX_ROM_CONSOLE_CELLS_END"], 0xfca9f6)   # three rows of four words, up to `$fca9f6`'s code
BOMB_TABLE_ROW_BYTES = bx.CONSTANTS["BX_BOMB_TABLE_WORDS"] * boot.WORD_BYTES
BOMB_TABLE_ROWS = 3                     # the offsets, the planes, the strides
BOMB_TABLES = bx.CONSTANTS["BX_ROM_BOMB_DRAW_END"] - BOMB_TABLE_ROWS * BOMB_TABLE_ROW_BYTES   # `$fc0bf4`, after its `rts`
OWN_TABLE_SITES = {0xfca9ba: CELLS_TABLE[0],
                   # ...and PB3's default's two, each its own table in its own text (R-PB3-2): the sizes' `lea`, the types' read.
                   0xfc0d7a: bx.CONSTANTS["BX_ROM_SCR_DUMP_SIZES"], 0xfc0dc0: bx.CONSTANTS["BX_ROM_SCR_DUMP_TYPES"],
                   # ...and BX7's drawer's three (R-BX7-4): the offsets', the planes' and the strides' rows of its table.
                   **{site: BOMB_TABLES + row * BOMB_TABLE_ROW_BYTES for row, site in enumerate((0xfc0bc6, 0xfc0bd8, 0xfc0be8))}}


def _in_bsr_reach(target):
    """Can a `bsr.w` placed ANYWHERE in the span reach `target`? (Its farthest site is whichever end lies farther.)"""
    return max(abs(target - bx.SPAN[0]), abs(bx.SPAN[1] - target)) <= BSR_W_REACH


def _widened(entry):
    lo, hi = bx.PORTED[entry].rom_text
    found = {}
    for site, text in rom_data.instructions(lo, hi):
        branch = _BSR_OR_BRA.match(text or "")
        target = int(branch.group(2), 16) if branch else None
        assert branch or not re.match(r"b[a-z]+[sw] 0x", text or "") or lo <= int(text.split("0x")[1], 16) < hi, (
            f"{site:#x} {text}: a conditional branch out of the port's text — no `jsr` / `jmp` widens it")
        own_table = OWN_TABLE_SITES.get(site)
        assert not _PC_RELATIVE_OPERAND.search(text or "") or own_table and re.search(rf"%pc@\({own_table:#x}[,)]", text), (
            f"{site:#x} {text}: a (d16,pc) operand R-BX1b-1's aim does not count")
        if branch and not any(port_lo <= target < port_hi for port_lo, port_hi in (p.rom_text for p in bx.PORTED.values())):
            widening = (_WIDENING_IN_REACH if _in_bsr_reach(target) else _WIDENING)[branch.group(1)]
            if widening:
                found[site] = widening
    return found


@pytest.mark.parametrize("entry", (PRT, AUX, PRIME, *BX2_PORTS, *BX3_PORTS, *CLOCK_PORTS, *PB1_PORTS, *PB2_PORTS, *PB3_PORTS,
                                   *BX6_PORTS, *BX7_PORTS))
def test_each_port_s_byte_aim_is_its_rom_bytes_and_its_widening_and_ours_is_within_the_bar(entry):
    lo, hi = bx.PORTED[entry].rom_text
    assert _widened(entry) == WIDENED[entry]
    assert hi - lo + sum(WIDENED[entry].values()) == AIMS[entry]
    sizes = {symbol.name: symbol.size for symbol in transcription.symbol_table(bx.PRODUCT_DIRECTORY / "bx.elf")}
    ours = sum(sizes[symbol] for symbol in (bx.PORTED[entry].symbol, *PORT_HELPERS.get(entry, ())))
    assert ours == OURS_BYTES[entry] <= int(BAR * AIMS[entry])


@pytest.mark.parametrize("entry", (*CLOCK_PORTS, *BX6_PORTS, *BX7_PORTS))
def test_the_clock_s_c_twin_s_bytes_are_pinned_off_the_bar(entry):
    """R-BX4a-4 / R-BX4b-5 / R-BX-3: the C twin's bytes (the clock's, BX6's handlers', BX7's bombs and drawer), each port's
    with its helpers — pinned, priced by nothing (STATUS)."""
    sizes = {symbol.name: symbol.size for symbol in transcription.symbol_table(bx.PRODUCT_DIRECTORY / "twin.elf")}
    assert sum(sizes[symbol] for symbol in (bx.PORTED[entry].symbol, *TWIN_HELPERS.get(entry, ()))) == TWIN_BYTES[entry]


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
# (BX2 ported the Line-A vector set and BX3 console_reinit: v_clrwk, console_reinit's own tail and B5's last VDI-range text
# below the span, keeps a ROM run here.)
V_CLRWK = "v_clrwk, entered: console_reinit's tail"
VQ_COLOR_S_RTS = "vq_color's `rts`, entered: the last VDI body"
# The trap's caller: `dc.w $a000 / rts` in the snapshot's empty TPA, under the return address (`m68k-elf-as -m68000`).
LINEA_CALLER_AT = bx.TPA_CALLER_AT
LINEA_INIT_CALLER = bytes.fromhex("a000" "4e75")
# Each end probe's address registers in that same empty TPA, so whatever instruction lands at an end reads RAM, never an
# unseeded I/O byte (BX6 moved the first past our body onto a `move.w -8(a4),d6`).
PROBE_ADDRESSES = dict.fromkeys(("a0", "a1", "a2", "a3", "a4", "a5", "a6"), LINEA_CALLER_AT)
VQ_COLOR_RTS_AT = 0xfd2ed0              # vq_color ($fd2e84)'s one `rts`
REFUSED = (INSIDE_LOW, INSIDE_HIGH)
OUTSIDE = (UNDER_LOW, AT_HIGH, BELOW, ABOVE, LINEA_INIT_BY_ITS_TRAP, V_CLRWK, VQ_COLOR_S_RTS)


def _stream(lo, hi):
    return [at for at, _text in rom_data.instructions(lo, hi)]


_UNCONDITIONAL_BRANCH = re.compile(r"bra[sw] 0x([0-9a-f]+)$")


def _successor(at, stream):
    """Where the one instruction at `at` goes next: its target if it is an unconditional `bra` (the first instruction
    past our body may be one, as it is since PB1), else the next in `stream`."""
    branch = _UNCONDITIONAL_BRANCH.match(dict(rom_data.instructions(at, at + PROBE_REACH)).get(at) or "")
    return int(branch.group(1), 16) if branch else stream[stream.index(at) + 1]


@functools.cache
def end_probes():
    """`{name: (instruction, the next)}` of the four one-instruction probes, read off the ROM and our body's end."""
    body = bx.product()
    body_end = body.base + len(body.code)
    low, high = _stream(LOW_ROUTINE_TEXT, body_end + PROBE_REACH), _stream(HIGH_ROUTINE_TEXT, bx.SPAN[1] + PROBE_REACH)

    def alone(stream, at):
        return at, _successor(at, stream)

    return {INSIDE_LOW: alone(low, next(at for at in low if at >= body_end)),
            UNDER_LOW: alone(low, max(at for at in low if at < bx.SPAN[0])),
            INSIDE_HIGH: alone(high, max(at for at in high if at < bx.SPAN[1])),
            AT_HIGH: alone(high, bx.SPAN[1])}


@functools.cache
def span_calls():
    probes = {name: bx.Call(at, {"sr": bx.CALLER_SR | CARRY, **PROBE_ADDRESSES}, {}, None, stop=after)
              for name, (at, after) in end_probes().items()}
    return {**probes,
            BELOW: bx.Call(BELOW_THE_SPAN_RTS, {}, {}, None),
            ABOVE: bx.Call(ABOVE_THE_SPAN_RTS, {}, {}, None),
            LINEA_INIT_BY_ITS_TRAP: bx.Call(LINEA_CALLER_AT, {}, {LINEA_CALLER_AT: LINEA_INIT_CALLER}, None),
            V_CLRWK: bx.Call(addrs.VDI_ROM_V_CLRWK, {}, {}, None),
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
    R-BX1a-1 refused and R-BX1c-5 does not (the Line-A dispatcher, v_clrwk; the last VDI body) — laid, each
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
    """`overlay` laid beside `laid`'s pieces — where it is the filled span and a run lays the BX product (B5's, since BX2),
    the span filled AROUND that run's own pieces in it: the ROM's bytes there are still each filled word."""
    pieces = boot.pieces_of(laid) if laid else ()
    if overlay.at == bx.SPAN[0] and any(bx.SPAN[0] <= piece.at < bx.SPAN[1] for piece in pieces):
        return boot.overlays(*pieces, *_filled_around(pieces))
    return boot.overlays(*pieces, overlay)


def _filled_around(pieces):
    """The span's words filled with `illegal` in every gap between `pieces` lying in it."""
    taken = sorted((piece.at, piece.at + len(piece.code)) for piece in pieces if bx.SPAN[0] <= piece.at < bx.SPAN[1])
    gaps, at = [], bx.SPAN[0]
    for lo, hi in taken:
        if lo > at:
            gaps.append((at, lo))
        at = max(at, hi)
    gaps.append((at, bx.SPAN[1]))
    return tuple(boot.overlaid(lo, struct.pack(f">{(hi - lo) // boot.WORD_BYTES}H", *[ILLEGAL] * ((hi - lo) // boot.WORD_BYTES)))
                 for lo, hi in gaps if hi > lo)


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
    assert {call.driver for call in bx.CALLS.values()} == {AUX, PRT, addrs.XCONOUT_RS232, BLITMODE, LINEA, SETSCREEN, SETRES,
                                                           GETTIME, SETTIME, RTC_GETTIME, RTC_SETTIME, addrs.ISR_ACIA,
                                                           bx.PRTBLK, SCR_DUMP, addrs.ISR_VBL, bx.V_HARDCOPY, *BX6_PORTS,
                                                           CRASH}


def test_each_call_returns_its_byte_down_its_own_arm():
    """The machines reach what their names say, on the ROM's own run: the byte in D0 each time; no flow tail run in mode 0
    (off the profile); the XON written to the idle transmitter, or left pending for a busy one; port A's RTS bit cleared;
    the printer's BUSY line read once, asserted, then port B."""
    runs, flow_tail = {}, {}
    for name in BCON_CALLS:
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
    held_off = {name: runs[name].machine.ram[bx.RS232_LOCAL_STOPPED] for name in BCON_CALLS}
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


def _in_a_save_area(at):
    return any(lo <= at < hi for lo, hi in bx.TRAP_SAVE_AREAS.values())


def _deepest(done):
    return emu.STACK_TOP - min((start for start, _length in done.stored
                                if emu.STACK_GUARD_LO <= start < emu.STACK_TOP and not _in_a_save_area(start)),
                               default=emu.STACK_TOP)      # (a call that stores nothing under its entry SP: depth 0)


def _stored_bytes(done, lo, hi):
    return {at for start, length in done.stored for at in range(start, start + length) if lo <= at < hi}


@pytest.mark.parametrize("name", [name for name, call in bx.CALLS.items() if call.driver in bx.TRAP_SAVE_AREAS])
def test_a_trapping_call_s_save_is_exactly_its_window_on_both_shores(name):
    """The second window is the save the trap makes, byte for byte, on each shore: every byte of it stored, none past it
    down to the frames' — and the save area is the dispatcher's 46 bytes under the staged `savptr`."""
    lo, hi = bx.TRAP_SAVE_AREAS[bx.CALLS[name].driver]
    frames_bottom = emu.STACK_TOP - bx.CALL_FRAMES[bx.window_of(bx.CALLS[name])]
    assert hi - lo == addrs.TRAP_SAVE_FRAME_BYTES
    for done in (bx.run(name), bx.ours(name).slice):
        assert _stored_bytes(done, lo, hi) == set(range(lo, hi))
        assert not _stored_bytes(done, emu.STACK_GUARD_LO, lo) and not _stored_bytes(done, hi, frames_bottom)


def test_each_call_s_depth_is_pinned_on_both_shores_and_each_driver_s_frames_are_its_deepest():
    """`DEPTHS` per call on the ROM's shore, `OUR_DEPTHS` on ours (the floppy's per-row pin); `CALL_FRAMES` per window (a
    driver, or a row's own `window`: Gettime's wait), exactly the deepest of its calls."""
    assert {name: _deepest(bx.run(name)) for name in bx.CALLS} == DEPTHS
    assert {name: _deepest(bx.ours(name).slice) for name in bx.CALLS} == OUR_DEPTHS
    deepest, ours = {}, {}
    for name, call in bx.CALLS.items():
        deepest[bx.window_of(call)] = max(deepest.get(bx.window_of(call), 0), DEPTHS[name])
        ours[bx.window_of(call)] = max(ours.get(bx.window_of(call), 0), OUR_DEPTHS[name])
    # R-PB-2: Prtblk's two windows the deepest of EITHER shore's (ours, deeper: a widening, not the ROM's own); the rest the
    # ROM's alone.
    widened = {window: max(deepest[window], ours[window]) for window in bx.PRTBLK_WIDENED_WINDOWS}
    assert all(ours[window] > deepest[window] for window in bx.PRTBLK_WIDENED_WINDOWS)
    assert {**deepest, **widened} == bx.CALL_FRAMES


@pytest.mark.parametrize("name", bx.CALLS)
def test_the_mask_applied_is_the_call_s_own_frames_and_nothing_more(name):
    """THE APPLIED MASK ITSELF (review RBX1a's RQ-2): `frames` is `CALL_FRAMES[window]` under the entry SP, exactly — and a
    trapping call's save area beside it, nothing else."""
    call = bx.CALLS[name]
    save_area = (bx.TRAP_SAVE_AREAS[call.driver],) if call.driver in bx.TRAP_SAVE_AREAS else ()
    assert bx.frames(call) == ((emu.STACK_TOP - bx.CALL_FRAMES[bx.window_of(call)], emu.STACK_TOP), *save_area)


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
    bottom = emu.STACK_TOP - bx.CALL_FRAMES[bx.window_of(bx.CALLS[name])]
    assert bx.differences(name, rom, _with_ram(mine, bottom - 1)) == [f"ram, first at {bottom - 1:#x}"]
    assert bx.differences(name, rom, _with_stored(mine, bottom - 1)) == [
        f"stored: the addresses stored differ, first at {bottom - 1:#x}"]
    if bx.CALL_FRAMES[bx.window_of(bx.CALLS[name])]:   # (the Line-A vector set's call has no frames to hold a byte)
        assert bx.differences(name, rom, _with_ram(mine, bottom)) == []


@pytest.mark.parametrize("name", [name for name, call in bx.CALLS.items() if call.driver in bx.TRAP_SAVE_AREAS])
def test_a_byte_just_outside_the_save_area_is_named_and_one_inside_is_not(name):
    """The save area's own negatives: a byte one under it, or one above it (the gap up to the frames, held), changed is named
    on `ram`; its bottom and top bytes changed are not held."""
    rom, mine = bx.the_rom_s(name), bx.ours(name)
    lo, hi = bx.TRAP_SAVE_AREAS[bx.CALLS[name].driver]
    for outside in (lo - 1, hi):
        assert bx.differences(name, rom, _with_ram(mine, outside)) == [f"ram, first at {outside:#x}"]
    assert bx.differences(name, rom, _with_ram(mine, lo)) == bx.differences(name, rom, _with_ram(mine, hi - 1)) == []


@pytest.mark.parametrize("name, ledger", ((bx.AUX_XON, "hardware_writes"), (bx.AUX_XON, "io_reads"),
                                          (bx.AUX_RTS, "psg_events"), (bx.PRT_BUSY, "hardware_reads")))
def test_each_ledger_changed_alone_is_named(name, ledger):
    """The ledgers on the BX side too (review RBX1a's NIT: mutants MD / MJ lived in this file): a ledger one entry short."""
    rom, mine = bx.the_rom_s(name), bx.ours(name)
    shorter = mine._replace(slice=mine.slice._replace(**{ledger: getattr(mine.slice, ledger)[:-1]}))
    assert bx.differences(name, rom, shorter) == [f"{ledger}: the ROM's and ours differ"]


@pytest.mark.parametrize("name", (*BCON_CALLS, *BX3_CALLS, *BX4B_CALLS))
def test_each_call_s_jump_is_one_laid_jump_off_the_profile(name):
    """R-BX1b-3's netted cycles, MEASURED: each call enters exactly one laid jump (its driver's, or prime's from Bconout's
    fall-in; our AUX: calls our prime by name; BX3's, console_reinit's from the ROM's Setscreen — ours calls its cells by
    name; BX4b's handler, clockvec's from the ROM's packet machine, through the vector B3 stores), so its jump cycles are
    one `jmp` abs.l's."""
    assert bx.priced(name).jump == boot_floppy.JMP_CYCLES


def test_a_call_entered_at_its_port_s_jump_runs_that_jump_alone_and_carries_the_entry_charge_there():
    """BX2's calls are ENTERED AT their port's jump (the XBIOS table's Blitmode, the boot's Line-A set): each runs that one
    jump (our Blitmode calls the probe, the get and the set by name; our Line-A set the set) — so all share one figure, the
    jump's 12 cycles plus the oracle's entry charge, which `tier3.bx_call_on` nets off (`test_tier3.py` pins it 12)."""
    jumps = {bx.priced(name).jump for name in BX2_CALLS}
    assert set(ENTERED_AT_A_JUMP) == {*BX2_CALLS, *BX4A_CALLS, *PB1_CALLS, *PB3_DIRECT, *BX6_CALLS} and len(jumps) == 1
    assert jumps.pop() > boot_floppy.JMP_CYCLES
    # (BX6's handlers are entered at their jump the same way — through the MFP's vector, B3's — and call only ROM text.)
    assert {bx.priced(name).jump for name in BX6_CALLS} == {bx.priced(BX2_CALLS[0]).jump}


def test_a_clock_call_runs_its_entry_s_jump_and_on_a_mega_st_the_read_s_or_the_set_s_too():
    """BX4a's calls are entered at their port's jump (the XBIOS table's Gettime / Settime; the read and the set at their
    own): BX2's one figure each — and where a Mega ST's chip answers, the dispatch's `jmp (a3)` runs the read's or the
    set's laid jump too (our dispatch holds the ROM's address in A3, as the ROM's), one `jmp` more."""
    entry_jump = bx.priced(BX2_CALLS[0]).jump
    # (BX4b: the plain ST's arms that run on — Gettime's wait, Settime's packet — reach the IKBD's laid jump the same way;
    # the plain-ST Gettime stopped AT its entry, `$fc1f52`, never runs it: R-BX4b-4's stop row.)
    two_jumps = {bx.GETTIME_MEGA, bx.GETTIME_TICKED, bx.GETTIME_ADD_NOT_OR, bx.GETTIME_FLOATING, bx.SETTIME_MEGA,
                 bx.GETTIME_WAIT, bx.SETTIME_PLAIN, bx.SETTIME_PLAIN_CARRY}
    assert {name: bx.priced(name).jump for name in BX4A_CALLS} == {
        name: entry_jump + (boot_floppy.JMP_CYCLES if name in two_jumps else 0) for name in BX4A_CALLS}


# ---- THE ROW KIND: BOTH SHORES -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", bx.CALLS)
def test_with_the_product_laid_each_call_is_the_rom_s_on_every_surface(name):
    assert bx.differences(name, bx.the_rom_s(name), bx.ours(name)) == []


@pytest.mark.parametrize("name", (*BX4A_CALLS, *BX4B_CALLS, *PB3_CALLS, *BX6_CALLS, *BX7_CALLS))
def test_with_the_c_twin_laid_each_clock_and_default_call_is_the_rom_s_on_every_surface(name):
    """R-BX4a-4 / R-BX4b-5 / R-PB3-2 / R-BX-3: the C twin held to the shipped `.S`'s rows — every surface the ROM's."""
    assert bx.differences(name, bx.the_rom_s(name), bx.ours(name, bx.product(bx.TWIN))) == []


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


# ---- BX2: BLITMODE, THE PROBE, THE LINE-A VECTOR SET ------------------------------------------------------------------------
# What each call leaves on the ROM's own run (ours is held to it on every surface above): the mode kept at $2a44, the ten
# body vectors (the CPU set's table, the blitter set's, or — a query — the staged pattern untouched), D0's low word the mode
# before (Blitmode's answer), D4's the probe's answer.
WORD_MASK = 0xffff
MODE_AFTER = {**dict.fromkeys((bx.QUERY_NONE, bx.QUERY_ONE, bx.QUERY_SIGN), bx.MODE_BEFORE), bx.SET_CPU_ONE: 2,
              bx.SET_BLITTER_ONE: 3, bx.SET_BLITTER_NONE: 0, bx.SET_HIGH_NONE: 0x7ff4, bx.SET_HIGH_ONE: 0x7ff7,
              bx.LINEA_NONE: 0, bx.LINEA_ONE: 2}
BLITTER_SET_CALLS = (bx.SET_BLITTER_ONE, bx.SET_HIGH_ONE)
QUERIES = (bx.QUERY_NONE, bx.QUERY_ONE, bx.QUERY_SIGN)
VECTOR_BYTES = vdi.LINEA_VECTOR_COUNT * boot.LONG_BYTES


def _vectors(ram):
    return bytes(ram[vdi.LINEA_VECTORS:vdi.LINEA_VECTORS + VECTOR_BYTES])


def _rom_table(at):
    return bytes(BASE_IMAGE[at:at + VECTOR_BYTES])


@pytest.mark.parametrize("name", BX2_CALLS)
def test_each_bx2_call_leaves_the_mode_and_the_vectors_its_name_says(name):
    """The mode word, the vectors (a query touches neither), Blitmode's answer and the probe's — and the bus error taken on
    exactly the machines with no blitter."""
    call, done = bx.CALLS[name], bx.run(name)
    ram, registers = done.machine.ram, done.machine.registers
    assert struct.unpack_from(">H", ram, vdi.LINEA_BLIT_MODE)[0] == MODE_AFTER[name]
    expected = (bx.VECTOR_PATTERN if name in QUERIES else
                _rom_table(vdi.LINEA_BLITTER_SET if name in BLITTER_SET_CALLS else vdi.LINEA_CPU_SET))
    assert _vectors(ram) == expected
    assert bool(done.faults) == call.faults
    if call.driver == BLITMODE:
        assert registers["d0"] & WORD_MASK == bx.MODE_BEFORE
        assert registers["d4"] & WORD_MASK == (0 if call.faults else bx.CONSTANTS["BX_BLITTER_PRESENT"])


def test_the_x_flag_set_on_entry_leaves_cleared_by_the_probe_answer_s_shift():
    """The flags the ROM's: the one call entered with X set leaves with it cleared (`lsr.w #1` of 0), on both shores."""
    call = bx.CALLS[bx.SET_HIGH_NONE]
    assert call.registers["sr"] & bx.SR_EXTEND
    assert not bx.run(bx.SET_HIGH_NONE).machine.registers["sr"] & bx.SR_EXTEND
    assert not bx.ours(bx.SET_HIGH_NONE).slice.machine.registers["sr"] & bx.SR_EXTEND


def test_a_refusal_after_prtblk_s_copy_leaves_x_cleared_whatever_x_came_in():
    """R-PB3-8 (review RPB3's B1): Prtblk's copy clears X before its early refusals, as the ROM's `subq` does. The rows'
    premises held: REFUSED_TYPE_X entered with X set; SD_DRAFT_NONE configured draft with a `$ff` type, so the default's
    `lsr.w #4` hands Prtblk X set — and both shores leave X clear."""
    assert bx.CALLS[bx.REFUSED_TYPE_X].registers["sr"] & bx.SR_EXTEND
    config = struct.unpack(">H", bx.CALLS[bx.SD_DRAFT_NONE].pokes[addrs.PRINTER_CONFIG])[0]
    assert config & bx.PRTCNF_DRAFT and config & bx.CONSTANTS["BX_PRTCNF_TYPE_MASK"] in bx.PRTCNF_NONE
    for name in (bx.REFUSED_TYPE_X, bx.SD_DRAFT_NONE):
        assert not bx.run(name).machine.registers["sr"] & bx.SR_EXTEND
        assert not bx.ours(name).slice.machine.registers["sr"] & bx.SR_EXTEND


def test_the_probe_is_the_rom_s_bytes_but_the_handler_longword_which_is_our_tail():
    """R-BX2-2: `probe.S` byte for byte the ROM's `$fc0f1a..$fc0f44` but the longword the probe plants in vector 2 — the
    ROM's own tail there, ours here — and our touch and tail at the ROM's offsets."""
    body = bx.product()
    probe = body.symbols["bx_blitter_probe"]
    rom = bytes(BASE_IMAGE[PROBE:bx.HDV_INIT])
    ours = body.code[probe - body.base:probe - body.base + len(rom)]
    handler = rom.index(struct.pack(">I", aes_boot.BLITTER_PROBE_FAULTED))
    assert rom.count(struct.pack(">I", aes_boot.BLITTER_PROBE_FAULTED)) == 1
    assert ours[:handler] == rom[:handler] and ours[handler + boot.LONG_BYTES:] == rom[handler + boot.LONG_BYTES:]
    assert struct.unpack_from(">I", ours, handler)[0] == body.symbols[bx.OUR_PROBE_FAULTED]
    assert body.symbols[bx.OUR_PROBE_TOUCH] - probe == aes_boot.BLITTER_PROBE_TOUCH - PROBE
    assert body.symbols[bx.OUR_PROBE_FAULTED] - probe == aes_boot.BLITTER_PROBE_FAULTED - PROBE


def test_the_clock_is_the_rom_s_bytes_but_the_dispatch_s_call_of_the_probe():
    """R-BX4a-4: `rtc.S` byte for byte the ROM's Gettime / Settime (`$fc0e96..$fc0eba`) and probe / read / set
    (`$fc4c0c..$fc4dde`) — but the dispatch's `bsr.w` displacement, which reaches OUR probe; the `lea`s name the ROM
    entries, where the jumps to our ports are laid, as the ROM's do."""
    body = bx.product()
    dispatch_lo, dispatch_hi = GETTIME, bx.CONSTANTS["BX_ROM_SETTIME_END"]
    clock_lo, clock_hi = RTC_PROBE, bx.BLIT_MODE_SET
    ours_dispatch = body.code[body.symbols["bx_gettime"] - body.base:][:dispatch_hi - dispatch_lo]
    ours_clock = body.code[body.symbols["bx_rtc_probe"] - body.base:][:clock_hi - clock_lo]
    rom_dispatch, rom_clock = bytes(BASE_IMAGE[dispatch_lo:dispatch_hi]), bytes(BASE_IMAGE[clock_lo:clock_hi])
    call = bx.CONSTANTS["BX_ROM_CLOCK_DISPATCH"] - dispatch_lo + boot.WORD_BYTES        # the `bsr.w`'s displacement word
    assert ours_clock == rom_clock
    assert ours_dispatch[:call] == rom_dispatch[:call]
    assert ours_dispatch[call + boot.WORD_BYTES:] == rom_dispatch[call + boot.WORD_BYTES:]
    displacement = struct.unpack_from(">h", ours_dispatch, call)[0]
    assert body.symbols["bx_settime"] + (bx.CONSTANTS["BX_ROM_CLOCK_DISPATCH"] - SETTIME) + boot.WORD_BYTES + displacement == (
        body.symbols["bx_rtc_probe"])


# R-BX4b-5: THE IKBD CLOCK IS THE ROM'S BYTES — `[$fc1f08, $fc2004)` in the ROM's own order (the handler, Gettime, Settime,
# the BCD put and read), laid at our handler's symbol: each widened send (`WIDENED`) a `jsr` abs.l to the ROM's routine,
# each branch inside the text re-measured to where its target lands past the widening, and nothing else.
IKBD_CLOCK_TEXT = (CLOCKVEC, bx.CONSTANTS["BX_ROM_IKBD_SETTIME_END"])
JSR_ABSOLUTE_LONG = 0x4eb9
_SHORT_BRANCH_REACH = 0x80


def _text_as_laid(text, ports, at):
    """The ROM's `text` (`ports`' texts end to end) as it would read laid at `at`, widened and re-measured."""
    lo, hi = text
    widened = {site: bytes_ for entry in ports for site, bytes_ in WIDENED[entry].items()}

    def moved(rom_at):
        return at + rom_at - lo + sum(bytes_ for site, bytes_ in widened.items() if site < rom_at)
    sites = [site for site, _text in rom_data.instructions(lo, hi)]
    texts = dict(rom_data.instructions(lo, hi))
    laid = bytearray()
    for site, end in zip(sites, [*sites[1:], hi]):
        branch = re.match(r"b[a-z]+([sw]) 0x([0-9a-f]+)$", texts[site] or "")
        target = int(branch.group(2), 16) if branch else None
        if site in widened:
            laid += struct.pack(">HI", JSR_ABSOLUTE_LONG, target)
        elif branch and lo <= target < hi and branch.group(1) == "s":
            displacement = moved(target) - (moved(site) + boot.WORD_BYTES)
            assert -_SHORT_BRANCH_REACH <= displacement < _SHORT_BRANCH_REACH
            laid += bytes([BASE_IMAGE[site], displacement & 0xff])
        elif branch and lo <= target < hi:
            laid += BASE_IMAGE[site:site + boot.WORD_BYTES]
            laid += struct.pack(">h", moved(target) - (moved(site) + boot.WORD_BYTES))
        else:
            laid += BASE_IMAGE[site:end]
    return bytes(laid)


def test_the_ikbd_clock_is_the_rom_s_bytes_but_the_four_sends_widened():
    """R-BX4b-5: `rtc.S`'s BX4b section byte for byte the ROM's text of the three ports and their BCD pair, as laid —
    the sends' `jsr` the only instructions not the ROM's (the `.word`s spell its `and #imm`), the three ports' bytes the
    whole of it."""
    body = bx.product()
    at = body.symbols["bx_ikbd_clock_packet"]
    expected = _text_as_laid(IKBD_CLOCK_TEXT, BX4B_PORTS, at)
    assert len(expected) == sum(OURS_BYTES[entry] for entry in BX4B_PORTS)
    assert body.code[at - body.base:][:len(expected)] == expected
    assert [body.symbols[bx.PORTED[entry].symbol] for entry in BX4B_PORTS] == [
        at + entry - CLOCKVEC + sum(bytes_ for port in BX4B_PORTS for site, bytes_ in WIDENED[port].items() if site < entry)
        for entry in BX4B_PORTS]


# R-BX-3: THE FIVE RS-232 HANDLERS ARE THE ROM'S BYTES — `[$fc26f6, $fc2836)` in the ROM's order, laid at our receive
# handler's symbol: each call of the RS-232 text past them (`WIDENED`) a `jsr` abs.l to the ROM's routine, each branch
# re-measured past the widening, and nothing else.
RS232_TEXT = (RS232_RECEIVE, bx.CONSTANTS["BX_ROM_RS232_HANDLERS_END"])


def test_the_rs232_handlers_are_the_rom_s_bytes_but_their_calls_widened():
    """`rs232.S` byte for byte the ROM's text of the five handlers, as laid — the calls' `jsr` the only instructions not the
    ROM's (a `.word` spells its `btst #2,0(a2)`), the five ports' bytes the whole of it."""
    body = bx.product()
    at = body.symbols[bx.PORTED[RS232_RECEIVE].symbol]
    expected = _text_as_laid(RS232_TEXT, BX6_PORTS, at)
    assert len(expected) == sum(OURS_BYTES[entry] for entry in BX6_PORTS)
    assert body.code[at - body.base:][:len(expected)] == expected
    assert [body.symbols[bx.PORTED[entry].symbol] for entry in BX6_PORTS] == [
        at + entry - RS232_RECEIVE + sum(bytes_ for port in BX6_PORTS for site, bytes_ in WIDENED[port].items() if site < entry)
        for entry in BX6_PORTS]


# R-BX7-1: THE BOMBS ARE THE ROM'S BYTES past its `bsr.s` / `nop` at `$fc0b50` (run on both shores) — `[$fc0b54, $fc0ba6)`
# laid at `bx_crash`, but its `bsr.s` of the drawer a `bsr.w` by name (the drawer past a `.s`'s reach) and its reset
# `bra.w $fc0030` a `jmp` abs.l (`WIDENED`).
CRASH_DRAW_CALL_AT, CRASH_RESET_AT = 0xfc0b8e, 0xfc0ba2
BSR_W = 0x6100


def _rom_branch_target(site):
    return int(dict(rom_data.instructions(site, site + boot.LONG_BYTES))[site].split("0x")[1], 16)


def test_the_bombs_are_the_rom_s_bytes_but_the_drawer_s_bsr_w_and_the_reset_s_jmp():
    body = bx.product()
    at, drawer = body.symbols["bx_crash"], body.symbols["bx_bomb_draw"]
    draw_call = at + CRASH_DRAW_CALL_AT - CRASH
    assert _rom_branch_target(CRASH_DRAW_CALL_AT) == BOMB_DRAW
    expected = (BASE_IMAGE[CRASH:CRASH_DRAW_CALL_AT]
                + struct.pack(">Hh", BSR_W, drawer - (draw_call + boot.WORD_BYTES))
                + BASE_IMAGE[CRASH_DRAW_CALL_AT + boot.WORD_BYTES:CRASH_RESET_AT]
                + struct.pack(">HI", bx.JMP_ABSOLUTE_LONG, _rom_branch_target(CRASH_RESET_AT)))
    assert len(expected) == OURS_BYTES[CRASH]
    assert body.code[at - body.base:][:len(expected)] == expected


# PTERM0'S ARGUMENTS, LIVE AT THE STOP: the rows stop at the GEMDOS entry with Pterm0's word and long over the trap's frame,
# inside `CALL_FRAMES`' window (which holds none of it) — so they are read here, each shore's, above its trap frame.
TRAP_FRAME_BYTES = 6
PTERM0_ARGUMENT_BYTES = 6


def _pterm0_arguments(done):
    sp = done.machine.registers["isp"] + TRAP_FRAME_BYTES
    return bytes(done.machine.ram[sp:sp + PTERM0_ARGUMENT_BYTES])


@pytest.mark.parametrize("which", (bx.SHIPPED, bx.TWIN))
def test_each_crash_row_stops_with_the_rom_s_pterm0_arguments_over_its_trap_frame(which):
    for name in BX7_CALLS:
        assert _pterm0_arguments(bx.ours(name, bx.product(which)).slice) == _pterm0_arguments(bx.run(name)), name


# R-BX7-4: THE DRAWER'S TABLES — a C `const`, the ROM's 24 bytes, laid RIGHT AFTER the drawer as the ROM's lie after its
# `rts`, so each of its three PC-relative indexed reads (`PC_INDEXED`, the one asm idiom) reaches its own row of them in
# both products: placement pinned off each ELF's own disassembly.
_PC_INDEXED_TARGET = re.compile(r"%pc@\(([0-9a-f]+) <bx_bomb_tables(?:\+0x[0-9a-f]+)?>,%d7:w\)")


@pytest.mark.parametrize("which", (bx.SHIPPED, bx.TWIN))
def test_the_drawer_s_tables_are_the_rom_s_bytes_right_after_it_each_read_its_own_row(which):
    path = bx.PRODUCT_DIRECTORY / f"{bx.PRODUCT_STEMS[which]}.elf"
    symbols = {symbol.name: symbol for symbol in transcription.symbol_table(path)}
    drawer, tables = symbols["bx_bomb_draw"], symbols["bx_bomb_tables"]
    assert tables.start == drawer.start + drawer.size and tables.size == BOMB_TABLE_ROWS * BOMB_TABLE_ROW_BYTES
    image = bx.product(which)
    assert image.code[tables.start - image.base:][:tables.size] == BASE_IMAGE[BOMB_TABLES:BOMB_TABLES + tables.size]
    listing = transcription.listing(path)
    body = listing[listing.index("<bx_bomb_draw>:"):listing.index("<bx_bomb_tables>:")]
    assert [int(target, 16) for target in _PC_INDEXED_TARGET.findall(body)] == [
        tables.start + row * BOMB_TABLE_ROW_BYTES for row in range(BOMB_TABLE_ROWS)]


# R-BX7-5: THE CRASH ROWS' ROM OWN IS DERIVED — and only theirs. The CPU enters the bombs with the vector number in the PC's
# top byte, so the profile books the ROM's handler, and our jump, nothing: the ROM's own is its whole less ours beside our
# own (`bx.derived_rom_own`). The shared part held equal two ways: a run of the handler entered with a CLEAN PC (the
# return `bsr.s` would push poked under the SP), where the profile sees the ROM's own AND BOOKS OUR JUMP TO OUR OWN — there,
# and only there, the derivation is exact; and the real rows run with our product laid but no BX7 jump, both shores then
# the ROM's handler, the wholes equal. On a real row our jump books nowhere, so it falls beside our own and the derived
# column is the ROM's true own less our jump's cycles (review RBX7's NB1): biased against ours, never for us.
CLEAN_ENTRY = "the bombs entered at $fc0b54 with a clean PC: the vector-4 return poked under the SP"
PROBE_VECTOR = 4
VECTOR_SHIFT = 24


def _clean_entry_calls():
    pushed = emu.STACK_TOP - boot.LONG_BYTES
    returned = (PROBE_VECTOR << VECTOR_SHIFT) | (bx.CONSTANTS["BX_ROM_CRASH_ENTRY"] + boot.WORD_BYTES)
    crash = bx.CALLS[BX7_CALLS[0]]
    return {CLEAN_ENTRY: crash._replace(entry=CRASH, registers={"isp": pushed},
                                        pokes={pushed: struct.pack(">I", returned)})}


def test_only_the_crash_rows_derive_the_rom_s_own_and_a_booked_own_is_refused(monkeypatch):
    assert tuple(name for name, call in bx.CALLS.items() if bx.derives_the_rom_s_own(call)) == BX7_CALLS
    name = BX7_CALLS[0]
    price, rom, mine = bx.priced(name), bx.the_rom_s(name), bx.ours(name)
    assert price.derived and not bx.priced(bx.AUX_NO_FLOW).derived
    assert rom.own == price.jump == 0 and price.own == (mine.own, bx.derived_rom_own(rom, mine))
    booked = rom._replace(own=1)
    monkeypatch.setattr(bx, "the_rom_s", lambda *_args: booked)
    with pytest.raises(boot.Refused, match="R-BX7-5"):
        bx.priced(name)


def test_the_derivation_finds_the_profile_s_own_where_the_profile_sees_it():
    """Exact where our jump is booked to our own (the clean PC); on a real row the derived column is low by the jump."""
    calls = _clean_entry_calls()
    rom, mine = bx.the_rom_s(CLEAN_ENTRY, calls=calls), bx.ours(CLEAN_ENTRY, calls=calls)
    assert bx.differences(CLEAN_ENTRY, rom, mine, calls) == []
    assert rom.own > 0 and bx.derived_rom_own(rom, mine) == rom.own


@pytest.mark.parametrize("name", BX7_CALLS)
def test_with_no_bx7_jump_laid_both_shores_run_the_rom_s_bombs_in_the_same_cycles(name):
    unjumped = {entry: port for entry, port in bx.PORTED.items() if entry not in BX7_PORTS}
    assert bx.ours(name, ported=unjumped).slice.cycles == bx.the_rom_s(name).slice.cycles


def test_the_mfp_vectors_name_the_five_handlers_rom_entries_where_their_jumps_are_laid():
    """B3's vectors (the snapshot's, from hwinit's table `$fc25a0` and its CTS store) name each handler's ROM ENTRY — where
    the harness lays its jump — so the MFP reaches ours through them: channels 9..12 and 2."""
    first, cts = boot_hwinit.CONSTANTS["MFP_CHANNEL_RS232_FIRST"], boot_hwinit.CONSTANTS["MFP_CHANNEL_RS232_CTS"]
    usart = range(first, first + boot_hwinit.CONSTANTS["RS232_HANDLERS"])
    vectors = {channel: struct.unpack_from(">I", BASE_IMAGE, addrs.MFP_VECTOR_TABLE + channel * boot.LONG_BYTES)[0]
               for channel in (*usart, cts)}
    assert vectors == {**dict(zip(usart, (RS232_TRANSMIT_ERROR, RS232_TRANSMIT, RS232_RECEIVE_ERROR, RS232_RECEIVE))),
                       cts: RS232_CTS}
    assert boot_hwinit.CONSTANTS["ROM_RS232_CTS_HANDLER"] == RS232_CTS


def test_our_blit_mode_get_is_the_rom_s_bytes():
    """No row enters `$fc4e06`'s own jump (Blitmode inlines the body), so the out-of-line port is held here: the ROM's
    `move.w $2a44,d0 / rts` byte for byte."""
    body = bx.product()
    rom = bytes(BASE_IMAGE[bx.CONSTANTS["BX_ROM_BLIT_MODE_GET"]:bx.CONSTANTS["BX_ROM_BLIT_MODE_GET_END"]])
    ours = body.symbols[bx.PORTED[bx.CONSTANTS["BX_ROM_BLIT_MODE_GET"]].symbol] - body.base
    assert body.code[ours:ours + len(rom)] == rom


# ---- R-BX2-1: THE FRAME'S STACKED PC MAPPED BACK, AND ONLY IT -----------------------------------------------------------------
def _with_frame(shore, edit):
    """`shore` with its one bus-error frame rewritten by `edit(bytearray)`."""
    (sp, frame), = shore.slice.faults.items()
    changed = bytearray(frame)
    edit(changed)
    return shore._replace(slice=shore.slice._replace(faults={sp: bytes(changed)}))


def test_our_frame_differs_from_the_rom_s_in_its_stacked_pc_alone_and_is_held_mapped():
    """Unmapped, the ledger is named (and nothing else); mapped, the call is the ROM's; the frames equal but the PC."""
    rom, mine = bx.the_rom_s(bx.QUERY_NONE), bx.ours(bx.QUERY_NONE)
    frames = bx.frames(bx.CALLS[bx.QUERY_NONE])
    assert boot_floppy.slice_differences(rom.slice, mine.slice, frames) == ["faults: the ROM's and ours differ"]
    (rom_sp, rom_frame), = rom.slice.faults.items()
    (our_sp, our_frame), = mine.slice.faults.items()
    pc = bx.FRAME_PC_AT
    assert rom_sp == our_sp and rom_frame[:pc] == our_frame[:pc]
    assert struct.unpack_from(">I", rom_frame, pc)[0] == bx.ROM_FRAME_PC == aes_boot.BLITTER_PROBE_TOUCH + boot.LONG_BYTES
    assert struct.unpack_from(">I", our_frame, pc)[0] == bx.product().symbols[bx.OUR_PROBE_TOUCH] + boot.LONG_BYTES
    assert bx.differences(bx.QUERY_NONE, rom, mine) == []


@pytest.mark.parametrize("off_by", (-boot.WORD_BYTES, boot.WORD_BYTES))
def test_a_stacked_pc_a_word_off_our_touch_is_not_mapped_and_is_named(off_by):
    """The mapping is EXACT: our frame's PC a word either side of our touch + 4 stays ours — named."""
    rom, mine = bx.the_rom_s(bx.QUERY_NONE), bx.ours(bx.QUERY_NONE)
    pc = bx.FRAME_PC_AT
    moved = _with_frame(mine, lambda frame: struct.pack_into(">I", frame, pc, struct.unpack_from(">I", frame, pc)[0] + off_by))
    assert bx.differences(bx.QUERY_NONE, rom, moved) == ["faults: the ROM's and ours differ"]


def test_the_mapping_read_at_a_wrong_offset_is_named(monkeypatch):
    """...and it reads THE PC FIELD: read a word earlier (the SR and the PC's high word), nothing maps — named."""
    rom, mine = bx.the_rom_s(bx.QUERY_NONE), bx.ours(bx.QUERY_NONE)
    monkeypatch.setattr(bx, "FRAME_PC_AT", bx.FRAME_PC_AT - boot.WORD_BYTES)
    assert bx.differences(bx.QUERY_NONE, rom, mine) == ["faults: the ROM's and ours differ"]


@pytest.mark.parametrize("field_at", (0, 2, 6, 8))      # the status word, the access address, the opcode, the SR
def test_any_other_field_of_our_frame_changed_is_named_mapped(field_at):
    """Every field but the PC held exactly: one byte of each flipped — named, the PC mapped back all the while."""
    rom, mine = bx.the_rom_s(bx.QUERY_NONE), bx.ours(bx.QUERY_NONE)

    def flip(frame):
        frame[field_at] ^= 1

    assert bx.differences(bx.QUERY_NONE, rom, _with_frame(mine, flip)) == ["faults: the ROM's and ours differ"]


# ---- BX3: THE CONSOLE RE-INIT, THROUGH SETSCREEN'S RESOLUTION ARM AND SETRES'S SWITCHING ARMS ----------------------------------
# What each call leaves on the ROM's own run (ours is held to it on every surface above): the mode Setscreen was asked for in
# sshiftmd and written to the shifter (the write ledger), the cells of that mode (3 taken as high), the console's state
# reset, its cursor at the logical screen's base, the next character to the normal state, vblsem open again, the screen
# cleared — and the one vertical blank Vsync waited for.
MODE_ASKED = {bx.TO_LOW: 0, bx.TO_MEDIUM: 1, bx.TO_HIGH: 2, bx.TO_RESERVED: 3, bx.TO_MEDIUM_ELSEWHERE: 1,
              bx.SETRES_LOW_TO_MEDIUM: 1, bx.SETRES_MEDIUM_TO_LOW: 0, bx.SETRES_RESERVED_TO_MEDIUM: 1}
CELLS_OF_MODE = {0: (4, 160, 200, 320), 1: (2, 160, 200, 640), 2: (1, 80, 400, 640), 3: (1, 80, 400, 640)}
VBLSEM_OPEN = 1


def _word(ram, at):
    return struct.unpack_from(">H", ram, at)[0]


def _long(ram, at):
    return struct.unpack_from(">I", ram, at)[0]


@pytest.mark.parametrize("name", BX3_CALLS)
def test_each_bx3_call_leaves_the_console_its_mode_says(name):
    done = bx.run(name)
    ram, mode = done.machine.ram, MODE_ASKED[name]
    base = _long(ram, addrs.SYSVAR_V_BAS_AD)
    assert ram[addrs.SYSVAR_SSHIFTMD] == mode
    assert (addrs.SHIFTER_RESOLUTION, 1, mode) in done.hardware_writes
    assert tuple(_word(ram, at) for at in (addrs.CON_PLANES, addrs.CON_LINE_BYTES, vdi.LINEA_V_REZ_VT, vdi.LINEA_V_REZ_HZ)) == (
        CELLS_OF_MODE[mode][0], CELLS_OF_MODE[mode][1], CELLS_OF_MODE[mode][2], CELLS_OF_MODE[mode][3])
    assert _word(ram, vdi.LINEA_BYTES_LIN) == CELLS_OF_MODE[mode][1]
    assert _long(ram, addrs.CON_STATE_VECTOR) == addrs.CON_STATE_NORMAL and _word(ram, addrs.CON_CURSOR_DISABLE) == 1
    assert tuple(_word(ram, at) for at in (addrs.CON_CURSOR_COLUMN, addrs.CON_CURSOR_ROW, addrs.CON_CURSOR_OFFSET)) == (0, 0, 0)
    assert (ram[addrs.CON_STATE_FLAGS], ram[addrs.CON_STATE_SPARE]) == (1, 0)
    assert _long(ram, addrs.CON_CURSOR_ADDRESS) == base == (bx.OTHER_SCREEN if name == bx.TO_MEDIUM_ELSEWHERE else base)
    assert (_word(ram, addrs.CON_COLOUR_BACKGROUND), _word(ram, addrs.CON_COLOUR_FOREGROUND)) == (0, 0xffff)
    assert (ram[addrs.CON_BLINK_RATE], ram[addrs.CON_BLINK_TIMER]) == (bx.CONSTANTS["BX_CONSOLE_BLINK_VBLANKS"],) * 2
    assert _word(ram, addrs.SYSVAR_VBLSEM) == VBLSEM_OPEN
    assert ram[base:base + bx.SCREEN_BYTES] == bytes(bx.SCREEN_BYTES)
    assert _long(ram, addrs.SYSVAR_FRCLOCK) == bx.SNAPSHOT_FRCLOCK + 1


@pytest.mark.parametrize("name", BX3_CALLS)
def test_each_bx3_call_stages_every_field_the_re_init_resets_off_its_reset_value(name):
    """A reset store is a surface only if the field held something else: each `CONSOLE_IN_USE` field differs, at the call's
    entry, from what the call leaves there."""
    before, after = bx.machine_of(name).ram, bx.run(name).machine.ram
    assert all(before[at:at + len(value)] == value != after[at:at + len(value)] for at, value in bx.CONSOLE_IN_USE.items())


def test_the_staging_s_screen_is_not_already_clear_where_the_calls_clear_it():
    """The clear is a surface only if the screen held something: the snapshot's own, and the other logical screen staged."""
    snapshot = _long(BASE_IMAGE, addrs.SYSVAR_V_BAS_AD)
    elsewhere = bx.machine_of(bx.TO_MEDIUM_ELSEWHERE).ram
    assert bytes(BASE_IMAGE[snapshot:snapshot + bx.SCREEN_BYTES]) != bytes(bx.SCREEN_BYTES)
    assert elsewhere[bx.OTHER_SCREEN:bx.OTHER_SCREEN + bx.SCREEN_BYTES] == bytes([bx.A_BYTE]) * bx.SCREEN_BYTES


def test_setscreen_s_vsync_waits_for_its_scheduled_blank():
    """Without the one vertical blank, Setscreen's Vsync never returns: the call is refused, not answered."""
    unscheduled = {bx.TO_LOW: bx.CALLS[bx.TO_LOW]._replace(schedule=None)}
    with pytest.raises(boot.NeverArrived):
        bx.run(bx.TO_LOW, calls=unscheduled)


def test_the_cells_table_is_the_rom_s_bytes():
    """The table the cell setup carries (`console_cells`) is the ROM's `$fca9de` row for row."""
    body = bx.product()
    rom = bytes(BASE_IMAGE[CELLS_TABLE[0]:CELLS_TABLE[1]])
    ours = body.symbols["console_cells"] - body.base
    assert body.code[ours:ours + len(rom)] == rom


def test_a_scheduled_write_that_never_comes_due_is_refused_by_name():
    """`boot.run`'s schedule vet: a call that never reads `_frclock` (Bconin(AUX:)) with the blank scheduled is refused,
    naming the store that never came due — a schedule cannot pass unused."""
    unused = {bx.AUX_NO_FLOW: bx.CALLS[bx.AUX_NO_FLOW]._replace(schedule=bx.vblank_schedule())}
    with pytest.raises(boot.Refused, match="scheduled store"):
        bx.run(bx.AUX_NO_FLOW, calls=unused)


def test_a_scheduled_store_outside_the_ram_is_refused_before_the_run():
    """The vet's other half (the store refused for leaving the image, `boot._schedule_vetted`) is UNREACHABLE from here and
    unpinned: the kit refuses such a store at install, naming it, before any run — pinned, so the path stays closed."""
    outside = {"read": addrs.SYSVAR_FRCLOCK, "nth": 1, "addr": boot.RAM_BYTES, "width": boot.LONG_BYTES, "value": 0}
    calls = {bx.TO_LOW: bx.CALLS[bx.TO_LOW]._replace(schedule=(*bx.vblank_schedule(), outside))}
    with pytest.raises(ValueError, match="outside the machine's"):
        bx.run(bx.TO_LOW, calls=calls)


# ---- BX4a: THE CLOCK'S ROWS — each claim about the digits SERVED (R-BX-6), the ROM's shore and ours alike ---------------------
RTC = bx.CONSTANTS["RTC_BASE"]
IKBD_SET_CLOCK = 0x1b                   # the IKBD's "set time-of-day clock" command
RTC_DIGIT_WRITES = tuple(RTC + bx.CONSTANTS["RTC_FIRST_DIGIT"] + index * bx.CONSTANTS["RTC_REGISTER_STEP"]
                         for index in range(bx.CONSTANTS["RTC_DIGITS"]))


def _both(name):
    return bx.the_rom_s(name).slice, bx.ours(name).slice


def _ticked_digits():
    digits = list(gemdos_process.A_TIME)
    digits[bx.CONSTANTS["RTC_YEAR_AT"]] = bx.TICKED_YEAR_TENS[-1]
    return tuple(digits)


@pytest.mark.parametrize("name, digits", [(bx.GETTIME_MEGA, gemdos_process.A_TIME), (bx.GETTIME_TICKED, _ticked_digits()),
                                          (bx.GETTIME_ADD_NOT_OR, bx.ADD_NOT_OR_DIGITS),
                                          (bx.GETTIME_FLOATING, gemdos_process.A_TIME)])
def test_a_mega_st_s_gettime_answers_the_stamp_of_the_digits_served(name, digits):
    """D0 the DOS date and time of the digits SERVED (the write-through registers read back the probe's bytes), on both
    shores — the ticked row's from the passes that agree, read a third time."""
    for done in _both(name):
        assert done.stop == bx.RETURNS_TO and done.machine.registers["d0"] == bx.clock_stamp(gemdos_process.served(digits))
    passes = {each: len(bx.run(each).io_reads) for each in (bx.GETTIME_MEGA, bx.GETTIME_TICKED)}
    assert passes[bx.GETTIME_TICKED] - passes[bx.GETTIME_MEGA] == bx.CONSTANTS["RTC_DIGITS"]


def test_a_malformed_date_s_fields_are_added_not_or_ed():
    """The add-not-or row distinguishes: its digits' stamp ADDED is not their stamp OR-ED, and D0 is the added one."""
    served = gemdos_process.served(bx.ADD_NOT_OR_DIGITS)
    assert bx.clock_stamp(served) != bx.clock_stamp(served, int.__or__)
    assert {done.machine.registers["d0"] for done in _both(bx.GETTIME_ADD_NOT_OR)} == {bx.clock_stamp(served)}


def _probe_writes():
    pattern = bx.CONSTANTS["RTC_PROBE_PATTERN"]
    return ((RTC + bx.CONSTANTS["RTC_MODE"], 1, bx.CONSTANTS["RTC_MODE_PROBE"]),
            (RTC + bx.CONSTANTS["RTC_PROBE_HIGH"], 1, pattern >> 8), (RTC + bx.CONSTANTS["RTC_PROBE_LOW"], 1, pattern & 0xff))


def _probe_present_writes():
    return (*_probe_writes(), (RTC + bx.CONSTANTS["RTC_RESET"], 1, bx.CONSTANTS["RTC_RESET_VALUE"]),
            (RTC + bx.CONSTANTS["RTC_MODE"], 1, bx.CONSTANTS["RTC_MODE_RUN"]), (RTC + bx.CONSTANTS["RTC_TEST"], 1, 0))


def _settime_digits(year, month, day, hour, minute, second):
    """The buffer the ROM's set makes, written independently: each field's tens and units, the weekday 0."""
    fields = {"YEAR": year, "MONTH": month, "DAY": day, "HOUR": hour, "MINUTE": minute, "SECOND": second}
    digits = [0] * bx.CONSTANTS["RTC_DIGITS"]
    for field, value in fields.items():
        at = bx.CONSTANTS[f"RTC_{field}_AT"]
        digits[at:at + 2] = divmod(value, bx.CONSTANTS["RTC_BCD_TENS"])
    return digits


def test_a_mega_st_s_settime_writes_the_chip_in_the_rom_s_order():
    """THE WRITE LEDGER, IN ORDER, on both shores: the dispatch's probe, the set's own, the divider reset, bank 1's 24-hour
    clock and leap count (2026 % 4) between the mode's two writes, then the thirteen digits from the highest buffer byte to
    register 1 up. D0 0."""
    digits = _settime_digits(46, 12, 14, 13, 45, 30)
    mode = RTC + bx.CONSTANTS["RTC_MODE"]
    expected = (*_probe_present_writes(), *_probe_present_writes(),
                (RTC + bx.CONSTANTS["RTC_DIVIDER_RESET"], 1, bx.CONSTANTS["RTC_DIVIDER_RESET_VALUE"]),
                (mode, 1, bx.CONSTANTS["RTC_MODE_PROBE"]),
                (RTC + bx.CONSTANTS["RTC_HOUR_MODE"], 1, bx.CONSTANTS["RTC_HOUR_MODE_24"]),
                (RTC + bx.CONSTANTS["RTC_LEAP_YEAR"], 1, 46 % bx.CONSTANTS["RTC_LEAP_CYCLE"]),
                (mode, 1, bx.CONSTANTS["RTC_MODE_RUN"]),
                *zip(RTC_DIGIT_WRITES, (1,) * len(digits), reversed(digits)))
    for done in _both(bx.SETTIME_MEGA):
        assert done.hardware_writes == expected and done.machine.registers["d0"] == 0


def test_gettime_on_the_plain_st_hands_on_to_the_ikbd_s_clock():
    """R-BX4a-3: no chip — the probe's three writes, its two reads the declared bytes, and the run at the IKBD's entry."""
    for done in _both(bx.GETTIME_PLAIN):
        assert done.stop == bx.IKBD_GETTIME and done.hardware_writes == _probe_writes()
        assert done.io_reads == tuple((at, 1, byte) for at, byte in sorted(gemdos_process.CAPTURE_PROBE_BYTES.items()))


def test_settime_on_the_plain_st_sets_the_ikbd_s_clock_by_packet():
    """R-BX4a-3: no chip — after the probe, the ROM's ikbd_settime on both shores: every later write the ACIA's data, the
    packet opening with the IKBD's set-clock command."""
    for done in _both(bx.SETTIME_PLAIN):
        probe, packet = done.hardware_writes[:len(_probe_writes())], done.hardware_writes[len(_probe_writes()):]
        assert probe == _probe_writes() and packet and {at for at, _width, _value in packet} == {addrs.IKBD_ACIA_DATA}
        assert packet[0][2] == IKBD_SET_CLOCK and done.stop == bx.RETURNS_TO


# ---- BX4b: THE 6301'S CLOCK, WHAT EACH ROW SHOWS (the ROM's and ours, each held to the other on every surface above) -----
SR_EXTEND_BIT = 0x0010                  # X: `addi.b #$80` on the year's BCD sets it where the add carries out of the byte


def _bcd(value):
    return (value // 10) << 4 | value % 10


def _number(bcd):
    return (bcd >> 4) * 10 + (bcd & 0xf)


def _packet_stamp(packet):
    """The DOS date (high) and time (low) of a time-of-day packet, as the handler makes it: each field a number ADDED to
    the stamp's low byte after the shift past it — the year less 80 a BYTE (one before 1980 wraps), the seconds halved, and
    any bit shifted out of the long lost."""
    year, month, day, hour, minute, second = (_number(byte) for byte in packet)
    stamp = (year - bx.CONSTANTS["BX_IKBD_CLOCK_YEAR_BASE"]) & 0xff
    past = (bx.CONSTANTS[f"BX_IKBD_PAST_{field}"] for field in ("MONTH", "DAY", "HOUR", "MINUTE", "SECOND"))
    for shift, field in zip(past, (month, day, hour, minute, second >> 1)):
        stamp = (stamp << shift) & 0xffffffff
        stamp = (stamp & ~0xff) | ((stamp + field) & 0xff)
    return stamp


@pytest.mark.parametrize("name, packet", ((bx.CLOCK_PACKET_IN_RANGE, bx.IN_RANGE_PACKET),
                                          (bx.CLOCK_PACKET_PRE_1980, bx.PRE_1980_PACKET)))
def test_the_clock_packet_s_handler_leaves_the_packet_s_dos_stamp_and_releases_the_wait(name, packet):
    """R-BX4b-1 / R-BX4b-2: through isr_acia's seven passes, clockvec's stamp at $e50 (the 1926 packet's year wrapped:
    `$ca` shifted up, its top bit lost), $e92 stored — and the run back at the frame's PC, its SR restored. The registers
    checked are the ENTRY's (the row enters with none given: all 0) handed back by isr_acia's `movem` / `rte` — the
    restore, not clockvec's own use of them, which no surface sees (R-BX4b-1's ruling)."""
    stamp_at, waiting = bx.CONSTANTS["BX_IKBD_CLOCK_STAMP"], bx.CONSTANTS["BX_IKBD_CLOCK_WAITING"]
    for done in _both(name):
        assert struct.unpack_from(">I", done.machine.ram, stamp_at)[0] == _packet_stamp(packet)
        assert (waiting, 1) in done.stored and done.stop == bx.RETURNS_TO
        assert done.machine.registers["sr"] == bx.CALLER_SR
        assert {reg: done.machine.registers[reg] for reg in ("d0", "d1", "d2", "a0", "a5")} == dict.fromkeys(
            ("d0", "d1", "d2", "a0", "a5"), 0)


YEAR_FIELD_SHIFT = 16 + addrs.GEMDOS_DATE_YEAR_SHIFT     # the year's place in the stamp, the date the high word
YEAR_FIELD_MASK = bx.CONSTANTS["BX_IKBD_YEAR_FIELD_MASK"]
WRAPPED_1926 = 2054 - 1980              # the 1926 packet's year less 80, a byte: $ca, its seven bits under the stamp's top


def test_a_packet_before_1980_reads_as_a_year_after_2043():
    """R-BX4b-2's second packet: 26 less 80 wraps to `$ca`; the stamp keeps its low seven bits — 2054."""
    assert bx.packet_stamp(bx.CLOCK_PACKET_PRE_1980) >> YEAR_FIELD_SHIFT & YEAR_FIELD_MASK == WRAPPED_1926


def test_gettime_on_the_plain_st_waits_for_the_handler_and_answers_its_stamp():
    """R-BX-5 / R-BX4b-2: the IKBD's Gettime asks (`$1c` to the ACIA after the probe), spins on $e92 until the scheduled
    release — two reads, the first the wait still set — and answers the stamp the handler left for packet 1."""
    waiting = bx.CONSTANTS["BX_IKBD_CLOCK_WAITING"]
    for done in _both(bx.GETTIME_WAIT):
        assert done.machine.registers["d0"] == bx.packet_stamp() == _packet_stamp(bx.IN_RANGE_PACKET)
        assert done.hardware_writes[len(_probe_writes()):] == ((addrs.IKBD_ACIA_DATA, 1, bx.CONSTANTS["BX_IKBD_ASK_CLOCK"]),)
        assert done.stop == bx.RETURNS_TO and (waiting, 1) in done.stored


@pytest.mark.parametrize("name, date, carries", ((bx.SETTIME_PLAIN, bx.A_DOS_DATE, False),
                                                 (bx.SETTIME_PLAIN_CARRY, bx.CARRY_DOS_DATE, True)))
def test_settime_on_the_plain_st_sends_the_packet_its_year_s_bcd_plus_80_and_asks_again(name, date, carries):
    """The ACIA's data, in order: set-clock, the six BCD bytes from the year (its BCD with $80 ADDED: a ROM bug kept), the
    seconds doubled, then interrogate — the packet kept at $e58, the argument at $e54; X the year's add's carry."""
    year, month, day = (date >> addrs.GEMDOS_DATE_YEAR_SHIFT, (date >> addrs.GEMDOS_DATE_MONTH_SHIFT) & 0xf, date & 0x1f)
    time = bx.A_DOS_TIME
    hour, minute = time >> addrs.GEMDOS_TIME_HOUR_SHIFT, (time >> addrs.GEMDOS_TIME_MINUTE_SHIFT) & 0x3f
    year_byte = _bcd(year) + bx.CONSTANTS["BX_IKBD_CLOCK_YEAR_FLAG"]
    packet = (year_byte & 0xff, _bcd(month), _bcd(day), _bcd(hour), _bcd(minute), _bcd((time & 0x1f) * 2))
    sent = (bx.CONSTANTS["BX_IKBD_SET_CLOCK"], *packet, bx.CONSTANTS["BX_IKBD_ASK_CLOCK"])
    packet_at = bx.CONSTANTS["BX_IKBD_CLOCK_SET_PACKET"]
    for done in _both(name):
        assert tuple(value for _at, _width, value in done.hardware_writes[len(_probe_writes()):]) == sent
        assert done.machine.ram[packet_at:packet_at + len(packet)] == bytes(packet)
        assert struct.unpack_from(">HH", done.machine.ram, bx.CONSTANTS["BX_IKBD_CLOCK_SET_ARG"]) == (date, time)
        assert bool(done.machine.registers["sr"] & SR_EXTEND_BIT) == carries == (year_byte > 0xff)


# The plain-ST Settime's MEASURED instruction counts (the ROM's, ours: our two more are the 6-byte `jmp`s laid at the ROM's
# entry and, since BX4b, at the IKBD's Settime the dispatch's `jmp (a3)` reaches — our `jsr`s to the sends are one each as the
# ROM's `bsr`s), pinned so the IKBD_PACKET_INSNS budget's margin (~2.6x) stays visible: a packet loop that grows toward the
# budget reddens here first, not as a budget stop.
SETTIME_PLAIN_INSNS = (23_006, 23_008)


def test_settime_on_the_plain_st_runs_its_measured_instructions_well_under_the_packet_budget():
    """NB4: each shore's instruction count, pinned, and under IKBD_PACKET_INSNS."""
    counts = tuple(done.instructions for done in _both(bx.SETTIME_PLAIN))
    assert counts == SETTIME_PLAIN_INSNS and max(counts) < bx.IKBD_PACKET_INSNS


@pytest.mark.parametrize("name", (bx.RTC_GETTIME_PLAIN, bx.RTC_SETTIME_PLAIN))
def test_the_read_and_the_set_entered_on_the_plain_st_answer_minus_one(name):
    """R-BX4a-3: each entered at its own entry, the probe's absence: -1 in D0, nothing written past the probe's three."""
    for done in _both(name):
        assert done.machine.registers["d0"] == bx.CONSTANTS["RTC_NO_CLOCK"] and done.hardware_writes == _probe_writes()



# ---- PB1: Prtblk's output helpers, reached by the ROM's Prtblk (R-BX-9, R-PB-1..6) ---------------------------------------------
DUMP_DONE = -1                          # `_dumpflg` as Prtblk leaves every exit: `move.w #-1,$4ee`
TEXT_ROWS = {bx.PRT_TEXT_ONE: (1, bx.PORT_PRINTER), bx.PRT_TEXT_EIGHT: (8, bx.PORT_PRINTER),   # {row: (bytes, port)}
             bx.AUX_TEXT_ONE: (1, bx.PORT_AUX), bx.AUX_TEXT_EIGHT: (8, bx.PORT_AUX)}
ALT_HELP_PRINTED = bx.ALT_HELP_AT_TEST - 1                     # the bytes before the test the press lands at
# Each row's jumps into ours past the entry's own (PB2: every Prtblk row is ENTERED AT our Prtblk's jump, BX2's one figure;
# ours reaches its helpers by name): AUX:'s, one a byte — aux_out's `jsr` of the device vector, the ROM's AUX: entry,
# which jumps to ours — MEASURED. Every other row runs none: PRT:'s driver (`$fc2090`) is the ROM's.
AUX_JUMPS = {bx.AUX_TEXT_ONE: 1, bx.AUX_TEXT_EIGHT: 8, bx.AUX_TEXT_BUSY: 1}


def _printed(done):
    """The bytes a run sent: the printer's port B writes (PSG), or AUX:'s UDR writes."""
    printer = bytes(value for kind, register, value in done.psg_events
                    if kind == emu.os_map.OS_PSG_EVENT_WRITE and register == addrs.PSG_PORT_B)
    aux = bytes(value for at, _width, value in done.hardware_writes if at == addrs.MFP_UDR)
    return printer, aux


def _dumpflg(done):
    return struct.unpack_from(">h", done.machine.ram, addrs.SYSVAR_DUMPFLG)[0]


@pytest.mark.parametrize("name", TEXT_ROWS)
def test_prtblk_s_text_mode_prints_each_byte_to_its_port_through_ours(name):
    """Each byte of the text, in order, to the block's port alone; D0's low word 0; the dump done."""
    count, port = TEXT_ROWS[name]
    text = bytes(range(bx.TEXT_FIRST, bx.TEXT_FIRST + count))
    for done in _both(name):
        assert _printed(done) == ((text, b"") if port == bx.PORT_PRINTER else (b"", text))
        assert done.machine.registers["d0"] & WORD_MASK == 0 and _dumpflg(done) == DUMP_DONE


def test_alt_help_pressed_again_abandons_the_dump_at_the_next_byte():
    """R-BX-8: the press scheduled at the third test — two bytes printed, D0 0, the dump done."""
    for done in _both(bx.PRT_ALT_HELP):
        assert _printed(done) == (bytes(range(bx.TEXT_FIRST, bx.TEXT_FIRST + ALT_HELP_PRINTED)), b"")
        assert done.machine.registers["d0"] & WORD_MASK == 0 and _dumpflg(done) == DUMP_DONE


@pytest.mark.parametrize("name", (bx.PRT_TIMED_OUT, bx.PRT_GRAPHICS_TIMED_OUT))
def test_a_busy_printer_times_out_on_hz_200_and_the_helper_s_minus_one_is_prtblk_s(name):
    """R-PB-4: the tick scheduled at the wait — nothing printed, the driver's retry tick stored (its timeout arm), put_char's
    -1 (text mode) or put_string's (the graphics block's first escape) Prtblk's answer, the dump done."""
    for done in _both(name):
        assert _printed(done) == (b"", b"")
        assert struct.unpack_from(">I", done.machine.ram, addrs.PRINTER_RETRY_AT)[0] == (
            bx.SNAPSHOT_HZ_200 + bx.PRINTER_TIMEOUT_TICKS)
        assert done.machine.registers["d0"] & WORD_MASK == WORD_MASK and _dumpflg(done) == DUMP_DONE


def test_the_graphics_block_s_escapes_reach_our_put_string_by_name():
    """Our Prtblk calls our put_string and put_char BY NAME: their laid jumps (kept for PB3's scr_dump) run no cycle; D0 0,
    the dump done."""
    for done in _both(bx.PRT_GRAPHICS):
        assert done.machine.registers["d0"] & WORD_MASK == 0 and _dumpflg(done) == DUMP_DONE
    bx.ours(bx.PRT_GRAPHICS)
    assert emu.prof_cycles(PUT_STRING, PUT_STRING + bx.STUB_BYTES) == emu.prof_cycles(PUT_CHAR, PUT_CHAR + bx.STUB_BYTES) == 0


@pytest.mark.parametrize("name", PB3_CALLS)
def test_each_default_call_s_jumps_are_the_default_s_and_one_a_byte_to_aux(name):
    """R-BX1b-3's netted cycles, PB3: a row entered at the default carries the entry's (BX2's one figure); the VBL's and
    v_hardcopy's reach it by Scrdmp's `jsr ($502)`, one `jmp` alone; our default calls our Prtblk by name; and the trailer
    to AUX: one `jmp` a byte, AUX:'s driver."""
    entry_jump = bx.priced(BX2_CALLS[0]).jump
    reached = entry_jump if name in PB3_DIRECT else boot_floppy.JMP_CYCLES
    aux_bytes = bx.TRAILER_BYTES if name == bx.SD_AUX_ABANDONED else 0
    assert bx.priced(name).jump == reached + aux_bytes * boot_floppy.JMP_CYCLES


@pytest.mark.parametrize("name", PB1_CALLS)
def test_each_prtblk_call_s_jumps_are_its_entry_s_and_one_a_byte_to_aux(name):
    """R-BX1b-3's netted cycles: the entry's jump (BX2's one figure) and one `jmp` abs.l a byte AUX:'s driver is reached."""
    entry_jump = bx.priced(BX2_CALLS[0]).jump
    assert bx.priced(name).jump == entry_jump + AUX_JUMPS.get(name, 0) * boot_floppy.JMP_CYCLES


def test_a_busy_transmitter_leaves_d0_s_high_word_the_dispatcher_s():
    """Review RPB1's B1: to AUX: with the transmitter busy the byte waits in the ring (nothing to UDR) and no op on the
    path writes D0's high word — Prtblk answers the dispatcher's high word (`$00fc`) over a cleared low word, on both
    shores (a byte >= $80: its sign extension is not the answer)."""
    for done in _both(bx.AUX_TEXT_BUSY):
        assert _printed(done) == (b"", b"")
        assert done.machine.registers["d0"] == bx.PRTBLK & ~WORD_MASK and _dumpflg(done) == DUMP_DONE


# ---- PB2: OUR PRTBLK (R-PB-1..6, R-PB2-1, R-PB2-2) ----------------------------------------------------------------------------
SR_FLAGS, SR_NEGATIVE = 0x000f, 0x0008           # N Z V C; N: the exit's `tst.l` of a slot whose top bit is set
ALL_ONES = 0xffffffff                            # `moveq #-1,d0`: a refusal's answer, whole
LINE_FEED = b"\n"


def _rom_string(at):
    """An escape string of the ROM's, up to its `$ff` terminator."""
    return bytes(BASE_IMAGE[at:BASE_IMAGE.index(0xff, at)])


ATARI_DOTS, EPSON_DOTS = _rom_string(bx.CONSTANTS["BX_ROM_PRTBLK_ATARI_DOTS"]), _rom_string(bx.CONSTANTS["BX_ROM_PRTBLK_EPSON_DOTS"])
RIBBONS = tuple(_rom_string(bx.CONSTANTS[name]) for name in ("BX_ROM_PRTBLK_YELLOW", "BX_ROM_PRTBLK_MAGENTA", "BX_ROM_PRTBLK_CYAN"))
SPACING = _rom_string(bx.CONSTANTS["BX_ROM_PRTBLK_PASS_FEED"])   # the pass's, the final band's and a short band's: one string
BAND_FEED = _rom_string(bx.CONSTANTS["BX_ROM_PRTBLK_BAND_FEED"])
TRAILER, COLOUR_END = _rom_string(bx.CONSTANTS["BX_ROM_PRTBLK_TRAILER"]), _rom_string(bx.CONSTANTS["BX_ROM_PRTBLK_COLOUR_END"])
COUNT_BYTES = 2                                  # the graphics escape's count, low byte then high


def _headers(stream):
    """Each pass's graphics escape in `stream`: `(escape, count)`, in order."""
    found = []
    at = 0
    while True:
        hits = [(stream.find(escape, at), escape) for escape in (ATARI_DOTS, EPSON_DOTS) if stream.find(escape, at) >= 0]
        if not hits:
            return found
        at, escape = min(hits)
        count = stream[at + len(escape)] | stream[at + len(escape) + 1] << 8
        found.append((escape, count))
        at += len(escape) + COUNT_BYTES + count


def _printer_stream(name):
    printed = [_printed(done)[0] for done in _both(name)]
    assert printed[0] == printed[1]
    return printed[0]


# {row: (its passes' escape, each pass's count, passes, spacing feeds, band feeds)} — read off the block: a column's bytes
# (high res 2, medium 2, low 4; Epson half, an odd column's last byte again), the trim (the default masks) or the width.
GRAPHICS_ARMS = {
    bx.PRT_GRAPHICS: (ATARI_DOTS, 32, 1, 2, 1),
    bx.G_DRAFT: (ATARI_DOTS, 32, 2, 2, 1),                      # draft: two passes, a feed after each, no final feed
    bx.G_EPSON: (EPSON_DOTS, 24, 1, 3, 1),                      # 16 + 8 repeats; Epson's final band two feeds
    bx.G_EPSON_DRAFT: (EPSON_DOTS, 24, 1, 3, 1),                # Epson asked draft: final
    bx.G_LOW: (ATARI_DOTS, 64, 1, 2, 1),
    bx.G_MEDIUM: (ATARI_DOTS, 32, 1, 2, 1),
    bx.G_COLOUR_HIGH: (ATARI_DOTS, 32, 1, 2, 1),                # high res: no colour pass
    bx.G_MASKS: (ATARI_DOTS, 32, 1, 2, 1),
    bx.G_ODD: (ATARI_DOTS, 32, 1, 2, 1),
    bx.G_BANDS: (ATARI_DOTS, 32, 2, 2 + 2 + 4 * 4 - 2, 1),      # two bands; the short band's four rows: 4 * 4 - 2 feeds
    bx.G_EPSON_SHORT: (EPSON_DOTS, 24, 1, 3 + 6 * 4 - 3, 0),    # one short band of four rows: 6 * 4 - 3 feeds, no band feed
    bx.G_TRIM: (ATARI_DOTS, (bx.TRIM_WIDTH - bx.TRIM_BLANK_COLUMNS) * 2, 1, 2, 1),   # its blank columns trimmed
    bx.G_ALL_BLANK: (ATARI_DOTS, 0, 1, 2, 1),
    bx.G_BACKGROUND: (ATARI_DOTS, 32, 1, 2, 1),
    bx.G_ALT_HELP: (ATARI_DOTS, 32, 1, 2, 1),                   # the second band never printed
}


@pytest.mark.parametrize("name", GRAPHICS_ARMS)
def test_each_graphics_arm_prints_its_passes_counts_and_feeds_then_the_trailer(name):
    escape, count, passes, spacing, band_feeds = GRAPHICS_ARMS[name]
    stream = _printer_stream(name)
    assert _headers(stream) == [(escape, count)] * passes
    assert stream.count(SPACING + LINE_FEED) == spacing and stream.count(BAND_FEED + LINE_FEED) == band_feeds
    assert stream.endswith(TRAILER) and not any(ribbon in stream for ribbon in RIBBONS)
    for done in _both(name):
        assert done.machine.registers["d0"] & WORD_MASK == 0 and _dumpflg(done) == DUMP_DONE


def test_epson_asked_draft_prints_final_and_the_background_bit_inverts_the_dots():
    assert _printer_stream(bx.G_EPSON_DRAFT) == _printer_stream(bx.G_EPSON)
    assert _printer_stream(bx.G_BACKGROUND) != _printer_stream(bx.G_COLOUR_HIGH)   # (the same screen, palette 0's bit set)


COLOUR_COLUMNS = {bx.G_COLOUR: bx.COLOUR_WIDTH, bx.G_COLOUR_DARK: bx.COLOUR_WIDTH, bx.G_COLOUR_TWO_ROWS: bx.ONE_COLUMN}


@pytest.mark.parametrize("name", COLOUR_COLUMNS)
def test_a_colour_block_prints_three_ribbon_passes_and_the_black_ribbon_after(name):
    stream = _printer_stream(name)
    escapes = [stream.find(ribbon) for ribbon in RIBBONS]
    assert escapes == sorted(escapes) and min(escapes) == 0 and stream.endswith(TRAILER + COLOUR_END)
    count = COLOUR_COLUMNS[name] * bx.CONSTANTS["BX_PRTBLK_LOW_COLUMN_BYTES"]
    assert _headers(stream) == [(ATARI_DOTS, count)] * len(RIBBONS)


REFUSED_FIELDS = (bx.REFUSED_PORT, bx.REFUSED_TYPE, bx.REFUSED_DEST, bx.REFUSED_RES, bx.REFUSED_OFFSET, bx.REFUSED_DAISY)


@pytest.mark.parametrize("name", REFUSED_FIELDS)
def test_a_block_field_past_its_range_is_refused_before_any_output_on_the_caller_s_flags(name):
    """-1 whole, nothing sent, the dump done — and the flags the slot's: the caller's D5 (N set), no call made."""
    for done in _both(name):
        assert _printed(done) == (b"", b"") and _dumpflg(done) == DUMP_DONE
        assert done.machine.registers["d0"] == ALL_ONES and done.machine.registers["sr"] & SR_FLAGS == SR_NEGATIVE


def test_no_bytes_of_text_answer_the_dispatcher_s_high_word_on_the_caller_s_flags():
    for done in _both(bx.AUX_TEXT_NONE):
        assert _printed(done) == (b"", b"") and _dumpflg(done) == DUMP_DONE
        assert done.machine.registers["d0"] == bx.PRTBLK & ~WORD_MASK
        assert done.machine.registers["sr"] & SR_FLAGS == SR_NEGATIVE


UNTESTED_REFUSALS = ("the trailer (not tested)", "the colour end (not tested)")   # Prtblk tests neither answer
FULL_STREAM_OF = {"the short band's feed escape": bx.G_EPSON_SHORT, "the short band's line feed": bx.G_EPSON_SHORT,
                  "Epson's odd column's repeated byte": bx.G_EPSON, "the colour escape": bx.G_COLOUR,
                  "the magenta escape": bx.G_COLOUR, "the cyan escape": bx.G_COLOUR, "the colour end (not tested)": bx.G_COLOUR}
# What the refused byte begins, in the block's full stream: each site IS its output, not merely a byte that far in.
REFUSED_OUTPUT = {"the colour escape": RIBBONS[0], "the magenta escape": RIBBONS[1], "the cyan escape": RIBBONS[2],
                  "the pass's line feed": LINE_FEED, "the final feed's line feed": LINE_FEED,
                  "the band feed's line feed": LINE_FEED, "the short band's line feed": LINE_FEED,
                  "the final feed's escape": SPACING + LINE_FEED + BAND_FEED, "the band's feed escape": BAND_FEED + LINE_FEED}
ATARI_FULL = next(name for name in bx.REFUSED_SITES if "the trailer" in name)


@pytest.mark.parametrize("site", bx.REFUSED_AT)
def test_each_output_s_refusal_stops_the_dump_at_its_byte(site):
    """The bytes before the refused one sent — the block's own stream to there — and Prtblk -1 (the untested two: the
    refused put_string's high word over 0); the dump done."""
    name = next(name for name in bx.REFUSED_SITES if f"refusing {site} " in name)
    byte = bx.REFUSED_AT[site][1]
    stream = _printer_stream(name)
    full = _printer_stream(FULL_STREAM_OF.get(site, ATARI_FULL))
    assert len(stream) == byte - 1 and full.startswith(stream)
    assert full[byte - 1:].startswith(REFUSED_OUTPUT.get(site, b""))
    for done in _both(name):
        assert done.machine.registers["d0"] & WORD_MASK == (0 if site in UNTESTED_REFUSALS else WORD_MASK)
        assert _dumpflg(done) == DUMP_DONE


# The count each wide block's escape carries (review RPB2's B1): its width, or the clamp's, times a column's bytes.
WIDE_COUNTS = {bx.WIDE_COUNT: bx.WIDE_COUNT_COLUMNS * bx.CONSTANTS["BX_PRTBLK_COLUMN_BYTES"],
               bx.CLAMPED_LOW: bx.CONSTANTS["BX_PRTBLK_LOW_COLUMNS"] * bx.CONSTANTS["BX_PRTBLK_LOW_COLUMN_BYTES"],
               bx.CLAMPED_HIGH: bx.CONSTANTS["BX_PRTBLK_COLUMNS_LIMIT"] * bx.CONSTANTS["BX_PRTBLK_COLUMN_BYTES"]}


@pytest.mark.parametrize("name", bx.WIDE_BLOCKS)
def test_a_wide_block_sends_its_clamped_count_high_byte_and_all_then_stops_at_its_first_column(name):
    stream = _printer_stream(name)
    assert stream == ATARI_DOTS + WIDE_COUNTS[name].to_bytes(COUNT_BYTES, "little") and stream[-1] != 0
    for done in _both(name):
        assert done.machine.registers["d0"] & WORD_MASK == WORD_MASK and _dumpflg(done) == DUMP_DONE


# R-PB2-1, NARROW: a row's mask is exactly the registers its two shores leave apart — each of them Prtblk's own D1 / A1 —
# and only a Prtblk row has one; R-PB3-4 lets a row entered at the default mask the same two under its own label, and
# R-PB3-6 its A0 — only as the default's sizes table, the ROM's `$fc0de6` beside OUR table's address, the exact pair.
MASK_LABELS_BY_ENTRY = {bx.PRTBLK: {bx.MASK_LABEL}, SCR_DUMP: {bx.SCR_DUMP_MASK_LABEL, bx.SIZES_MASK_LABEL}}
OUR_SIZES = "bx_scr_dump_sizes"          # the default's sizes table: `scrdump.S`'s label, the twin's object


@pytest.mark.parametrize("name", bx.CALLS)
def test_a_row_masks_exactly_the_registers_its_ruling_lets_it_and_no_more(name):
    call = bx.CALLS[name]
    if call.entry not in MASK_LABELS_BY_ENTRY:
        assert call.masked == {}
        return
    rom, mine = bx.the_rom_s(name).slice.machine.registers, bx.ours(name).slice.machine.registers
    assert {register for register in rom if rom[register] != mine[register]} == set(call.masked)
    assert set(call.masked.values()) <= MASK_LABELS_BY_ENTRY[call.entry]
    assert all(register in bx.MASKABLE[label] for register, label in call.masked.items())


@pytest.mark.parametrize("which", (bx.SHIPPED, bx.TWIN))
@pytest.mark.parametrize("name", [name for name, call in bx.CALLS.items() if "a0" in call.masked])
def test_r_pb3_6_masks_a0_only_as_the_sizes_table_the_rom_s_beside_ours(name, which):
    body = bx.product(which)
    rom, mine = bx.the_rom_s(name).slice.machine.registers, bx.ours(name, body).slice.machine.registers
    assert (rom["a0"], mine["a0"]) == (bx.CONSTANTS["BX_ROM_SCR_DUMP_SIZES"], body.symbols[OUR_SIZES])


def test_a_mask_of_another_register_or_unlabelled_is_refused():
    shore = bx.ours(bx.PRT_GRAPHICS).slice
    for masked in ({"d2": bx.MASK_LABEL}, {"a1": "unlabelled"}):
        with pytest.raises(AssertionError):
            bx.with_registers_masked(shore, shore, masked)


# THE MASK'S NARROWNESS, BY MUTANT: our Prtblk's exit with D2 or A2 (held, the fixed scratch beside the masked D1 / A1)
# corrupted is named on a masked row — and on an unmasked one.
@pytest.mark.parametrize("name", (bx.PRT_GRAPHICS, bx.PRT_GRAPHICS_TIMED_OUT, bx.PRT_TEXT_ONE))
@pytest.mark.parametrize("register", ("d2", "a2", "d0"))
def test_a_held_register_corrupted_at_prtblk_s_exit_is_named_under_the_mask(name, register):
    rom, mine = bx.the_rom_s(name), bx.ours(name)
    machine = mine.slice.machine
    corrupted = machine._replace(registers={**machine.registers, register: machine.registers[register] ^ 1})
    found = bx.differences(name, rom, mine._replace(slice=mine.slice._replace(machine=corrupted)))
    assert len(found) == 1 and found[0].startswith(f"registers {{'{register}'")


def test_r_pb2_2_cuts_each_slice_s_own_overlay_window_and_keeps_the_byte_past_it():
    """R-PB2-2 as each slice's own vet applies it (`boot_display`, `boot_late`: `bx.never_run_beside` of the overlay the
    run lays): the window cut, its every byte outside the held text, the bytes on each side of it still held."""
    for module in (boot_chain.boot_display, boot_chain.boot_late, boot_chain.boot_launch):
        lo, hi = module.our_span(module.overlay())
        held = bx.never_run_beside(((lo, hi),))
        assert not any(held_lo < hi and lo < held_hi for held_lo, held_hi in held), module.__name__
        assert any(held_lo <= hi < held_hi for held_lo, held_hi in held), module.__name__
        assert lo == bx.PRTBLK + bx.STUB_BYTES or any(held_lo <= lo - 1 < held_hi for held_lo, held_hi in held)
    assert bx.never_run_beside(()) == bx.never_run(bx.PORTED)


# ---- PB3: SCR_DUMP'S DEFAULT (R-PB3-1..7) -----------------------------------------------------------------------------------
DEFAULT_PRTBLK_CALL = 0xfc0dd6           # the default's `bsr.w` of Prtblk


def test_the_default_is_the_rom_s_bytes_but_the_bsr_s_displacement_which_reaches_our_prtblk():
    """R-PB3-2: `scrdump.S` byte for byte the ROM's `$fc0d62..$fc0dfa`, its two tables with it, but the `bsr.w`'s
    displacement — the ROM's reaching its Prtblk, ours ours; and the entry the one the head stores in `$502` (R-PB3-3: the
    head untouched, our jump laid there)."""
    body = bx.product()
    lo, hi = SCR_DUMP, bx.CONSTANTS["BX_ROM_SCR_DUMP_END"]
    at = body.symbols["bx_scr_dump"]
    rom, ours = bytes(BASE_IMAGE[lo:hi]), body.code[at - body.base:at - body.base + hi - lo]
    call = DEFAULT_PRTBLK_CALL - lo + boot.WORD_BYTES        # the displacement word
    assert ours[:call] == rom[:call] and ours[call + boot.WORD_BYTES:] == rom[call + boot.WORD_BYTES:]
    displacement = struct.unpack_from(">h", ours, call)[0]
    rom_displacement = struct.unpack_from(">h", rom, call)[0]
    assert DEFAULT_PRTBLK_CALL + boot.WORD_BYTES + rom_displacement == PRTBLK
    assert at + call + displacement == body.symbols["bx_prtblk"]
    assert struct.unpack_from(">I", BASE_IMAGE, addrs.SYSVAR_SCR_DUMP)[0] == SCR_DUMP
    head = layouts.parse_constants((bx.RECREATE / "include" / "boot" / "head.h",))
    assert head["ROM_SCR_DUMP"] == SCR_DUMP


SCREEN_BASE = struct.unpack_from(">I", BASE_IMAGE, addrs.SYSVAR_V_BAS_AD)[0]
_COLUMNS, _LIMIT = bx.CONSTANTS["BX_PRTBLK_LOW_COLUMNS"], bx.CONSTANTS["BX_PRTBLK_COLUMNS_LIMIT"]
_COLOUR_LINES, _MONO_LINES = bx.CONSTANTS["BX_SCR_DUMP_COLOUR_LINES"], bx.CONSTANTS["BX_SCR_DUMP_MONO_LINES"]
SIZES = {bx.RES_LOW: (_COLUMNS, _COLOUR_LINES), bx.RES_MEDIUM: (_LIMIT, _COLOUR_LINES), bx.RES_HIGH: (_LIMIT, _MONO_LINES)}
TYPE_OF = {0: bx.TYPE_ATARI_MONO, bx.PRTCNF_DAISY: bx.TYPE_DAISY, bx.PRTCNF_COLOUR: bx.TYPE_ATARI_COLOUR,
           bx.PRTCNF_EPSON: bx.TYPE_EPSON, **dict.fromkeys(bx.PRTCNF_NONE, bx.CONSTANTS["BX_SCR_DUMP_TYPE_NONE"])}
UNTRIMMED_COUNT = 1280                   # low res's 320 columns at four bytes, medium's 640 at two (no blank column)
HIGH_TRIMMED_COUNT = 1262                # high res's: the snapshot's screen trimmed to its last dotted column (631)
EPSON_TRIMMED_COUNT = 946                # ...and Epson's, the same columns at half the bytes, odd ones once more


def _count(count):
    return struct.pack("<H", count)


ESCAPE_AND_COUNT = ATARI_DOTS + _count(UNTRIMMED_COUNT)
# {row: (what it printed, what it sent to AUX:)} — refused at byte 5: the escape and the count; at byte 1 or by its type:
# nothing; abandoned (Alt-Help again): the trailer alone.
PB3_OUTPUT = {
    **dict.fromkeys((*PB3_FIRST_BYTE, *PB3_REFUSED), (b"", b"")),
    bx.DEFAULT_ROW_NAMES[bx.RES_LOW, bx.FIRST_COLUMN_BYTE]: (ESCAPE_AND_COUNT, b""),
    bx.DEFAULT_ROW_NAMES[bx.RES_MEDIUM, bx.FIRST_COLUMN_BYTE]: (ESCAPE_AND_COUNT, b""),
    **dict.fromkeys((bx.DEFAULT_ROW_NAMES[bx.RES_HIGH, bx.FIRST_COLUMN_BYTE], bx.SD_DRAFT, bx.SD_VBL),
                    (ATARI_DOTS + _count(HIGH_TRIMMED_COUNT), b"")),
    bx.SD_EPSON: (EPSON_DOTS + _count(EPSON_TRIMMED_COUNT), b""),
    bx.SD_COLOUR: ((RIBBONS[0] + ATARI_DOTS)[:bx.FIRST_COLUMN_BYTE - 1], b""),   # the yellow ribbon, the escape's first byte
    bx.SD_AUX_ABANDONED: (b"", TRAILER),
    **dict.fromkeys((bx.SD_VBL_AGAIN, bx.SD_V_HARDCOPY), (TRAILER, b"")),
}


@pytest.mark.parametrize("name", PB3_CALLS)
def test_each_default_row_prints_its_cut_and_leaves_the_dump_done(name):
    """The bytes each row sent, on both shores; `_dumpflg` -1 after every dump (the default's own store after Prtblk's)."""
    for done in _both(name):
        assert _printed(done) == PB3_OUTPUT[name] and _dumpflg(done) == DUMP_DONE


@pytest.mark.parametrize("name", (*PB3_FIRST_BYTE, *PB3_FIRST_COLUMN, *PB3_REFUSED))
def test_each_default_row_builds_its_block_and_a_refusal_answers_minus_one(name):
    """The block at `$9d8`, field for field, as the configuration and `sshiftmd` give it (the palette the shifter's own
    registers, R-PB3-5; the masks 0: the high word cleared, the low word boot's, R-PB3-10); D0 -1."""
    call = bx.CALLS[name]
    res = call.pokes[addrs.SYSVAR_SSHIFTMD][0]
    config = struct.unpack(">H", call.pokes[addrs.PRINTER_CONFIG])[0]
    draft, port = config >> bx.CONSTANTS["BX_PRTCNF_DRAFT_BIT"] & 1, config >> addrs.PRINTER_CONFIG_SERIAL_BIT & 1
    block = struct.pack(bx.PRTBLK_BLOCK_FORMAT, SCREEN_BASE, 0, *SIZES[res], 0, 0, res, draft, addrs.SHIFTER_PALETTE,
                        TYPE_OF[config & bx.CONSTANTS["BX_PRTCNF_TYPE_MASK"]], port, 0)
    at = bx.CONSTANTS["BX_SCR_DUMP_BLOCK"]
    for done in _both(name):
        assert bytes(done.machine.ram[at:at + bx.CONSTANTS["BX_PRTBLK_BLOCK_BYTES"]]) == block
        assert done.machine.registers["d0"] == ALL_ONES


def test_the_rows_reach_every_arm_of_the_configuration_and_every_resolution():
    """R-PB3-1's rows: each resolution cut at byte 1 and byte 5; each of the eight type-table entries; draft; AUX:."""
    configs = {struct.unpack(">H", bx.CALLS[name].pokes[addrs.PRINTER_CONFIG])[0] for name in PB3_DIRECT}
    assert {config & bx.CONSTANTS["BX_PRTCNF_TYPE_MASK"] for config in configs} == set(range(bx.CONSTANTS["BX_SCR_DUMP_CONFIGS"]))
    assert any(config & bx.PRTCNF_DRAFT for config in configs) and any(config & bx.PRTCNF_AUX for config in configs)
    assert set(bx.DEFAULT_ROW_NAMES) == {(res, byte) for res in SIZES for byte in (bx.SCR_DUMP_FIRST_BYTE, bx.FIRST_COLUMN_BYTE)}
