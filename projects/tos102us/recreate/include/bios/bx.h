/* bios/bx.h — where THE BX PRODUCT is laid (boot BX1a; rulings R-BX1-5 "a new BX product, its own link rule, a measured
 * span, sized for the whole BX phase" and R-BX1-6 "the new row kind", the user, 2026-12-11).
 *
 * THE PRODUCT: the rest of the BIOS / XBIOS ported in the ROM-entry form (R-UD-14, `src/boot/floppy/upper.c`'s), each
 * routine a C function that IS the ROM entry, reached through a 6-byte `jmp` laid at the ROM's entry (R-P4-2) — so the
 * dispatch tables, the device tables in RAM and every harness answer keyed by the entry reach ours unchanged.
 * `src/bios/bx/`, LINKED HERE by its own Makefile rule (`build/bx/`), laid by the harness (`test/bx.py`). BX1a lays it
 * EMPTY: the link rule, the span and the row kind before any port (BX1b).
 *
 * WHERE IT IS LAID: `[$fcdc00, $fcf800)`, the VDI's / Line-A's TEXT code past the floppy driver's span (which ends at
 * `$fcdc00`, inside v_gtext): v_gtext's tail, text_init, the vst_* / vqt_* attribute calls, d_justified, the font loaders,
 * act_siz, and linea_textblt's `$a008` entry with the head of the BLITTER TextBlt body — the limit cuts that body in two
 * (`$fcee66..$fcf963`: nine of its branches past `$fcf800` lead back inside). It IS text runs execute: every VDI text call,
 * GEM's init (v_opnwk's text_init), and every Line-A TextBlt — the CPU one's body (`$fd1df6`) calls act_siz in it, the
 * blitter one runs from it.
 *
 * THE RULE THAT MAKES IT SAFE (ruling R-BX1a-1, the user 2026-12-11, "keep the span"): THE PRODUCT IS LAID ONLY ON RUNS THAT
 * NEVER EXECUTE THE ROM'S VDI / LINE-A TEXT — the Bconin rows, and (from BX1c) the boot chain up to gem_entry. Enforced by
 * name on every run that lays it (`bx.run`: a cycle in `[LINEA_ROM_DISPATCH $fc9f0c, VDI_OPCODE_TABLE $fd372c)` — the
 * Line-A dispatcher to the VDI's opcode tables, both ends pinned — refused). What holds the rest (`test_bx.py`):
 * every ROM reference into the span, absolute or PC-relative, is the VDI's or the Line-A's own (pinned exactly; no BIOS,
 * XBIOS or GEMDOS text among them); and each Bconin call is the ROM's own run with the whole span filled and without it.
 * MEASURED, NOT YET HELD: the ROM's boot, reset to gem_entry, runs not a cycle of it on the chain's eight machines (its VDI-
 * range text before gem_entry: v_clrwk, console_reinit and the Line-A vector set, all below `$fcc000`) — the chain's
 * fill proof lands at BX1c, the first slice that lays the product on the chain.
 *
 * 7 KB, for the phase's ~5 KB (the C slices' ROM bytes, BX1 to PB3: ~5.7 KB, 6.3 KB at R-BX-10's 1.10 ceiling — inside
 * it). It stays in $fc0000..$fcffff ON PURPOSE, the floppy's reason (`boot/floppy.h`): a return into our body that a dead
 * frame keeps holds the ROM's own high byte `$fc`.
 *
 * ASSEMBLER-SAFE (plain integer `#define`s, as `addrs.h`); read by `layouts.parse_constants` (`test/bx.py`) and by the
 * Makefile (`laid_at`), so each value is spelt once.
 */
#ifndef TOS102US_BIOS_BX_H
#define TOS102US_BIOS_BX_H

#define BX_LAID_AT     0xfcdc00   /* the product's first byte: the floppy's FLOPPY_LAID_LIMIT, the VDI's text past it */
#define BX_LAID_LIMIT  0xfcf800   /* ...7 KB of it, cutting the blitter TextBlt body ($fcee66): R-BX1a-1 */

/* ---- BX1b: the ports' ROM entries (each a 6-byte `jmp` laid there, R-P4-2) and the ROM text ours calls by address -------- */
#define BX_ROM_XCONIN_PRT          0xfc2104   /* Bconin(PRT:): the mixer, the strobe, BUSY waited out, port B read */
#define BX_ROM_XCONIN_RS232        0xfc2150   /* Bconin(AUX:): the input ring read, then its flow-control tail */
#define BX_ROM_RS232_PRIME_IF_IDLE 0xfc21c2   /* the transmitter primed when TSR says empty (also Bconout(AUX:)'s fall-in) */
#define BX_ROM_GIACCESS_BODY       0xfc2eac   /* Giaccess below its argument fetch: D0 the value, D1 the register */
#define BX_ROM_PRINTER_STROBE_HIGH 0xfc20f8   /* `moveq #32,d2 / bra.w Ongibit's body` */
#define BX_ROM_PRINTER_STROBE_LOW  0xfc20fe   /* `moveq #-33,d2 / bra.w Offgibit's body` */
#define BX_ROM_RS232_RING_GET      0xfc2892   /* the byte at the ring A0 names: D0 (zero-extended), D1 the new head, A1 */
#define BX_ROM_RS232_RTS_CLEAR     0xfc28ae   /* port A bit 3 cleared under IPL 7 (`rs232_rts_clear`) */
#define BX_ROM_RS232_PRIME         0xfc2836   /* `rs232_prime_transmitter`: the pending XON/XOFF, else a ring byte */

/* The RS232 input record's own fields past the ring's (`IOREC_RS232` + these: the ROM's `n(a0)` displacements). */
#define BX_IOREC_LOW_WATER         10         /* word: the fill at or under which a held-off far end is resumed */
#define BX_IOREC_LOCAL_STOPPED     30         /* byte: WE held the far end off */
#define BX_IOREC_FLOW_MODE         32         /* byte: 0 none, bit 0 XON/XOFF, else RTS/CTS */
#define BX_IOREC_PENDING           33         /* byte: the XON/XOFF to send ahead of the ring */
#define BX_FLOW_XON_XOFF_BIT       0
#define BX_MFP_TSR_OFFSET          0x2c       /* TSR off the MFP's base `$fffa01` (`44(a2)`) */
#define BX_PSG_MIXER_PORT_B_INPUT  0x7f       /* `andi.b #$7f,d0`: mixer bit 7 clear, port B an input */

/* ---- BX2: XBIOS Blitmode and the Line-A's body vectors (each ported entry a `jmp`, R-P4-2) ------------------------------ */
#define BX_ROM_BLITMODE            0xfc0ef6   /* XBIOS $40: the probe, the old mode answered, a non-negative mode set */
#define BX_ROM_BLITTER_PROBE       0xfc0f1a   /* D0 2 where `tst.w $ffff8a00` does not fault, 0 where it does */
#define BX_ROM_BLIT_MODE_SET       0xfc4dde   /* D0 the mode: kept at $2a44, the ten body vectors filled for it */
#define BX_ROM_BLIT_MODE_GET       0xfc4e06   /* `move.w $2a44,d0 / rts` */
#define BX_ROM_BLIT_MODE_GET_END   0xfc4e0e   /* ...and the blitter set's table right past it */
#define BX_ROM_LINEA_SET_VECTORS   0xfca99e   /* the two sets named at $2a40 / $2a3c, then the mode set's fill */
#define BX_ROM_LINEA_SET_VECTORS_END 0xfca9b8 /* ...past its `jmp $fc4dde`: console_reinit's cell-table setup */
#define BX_BLITTER_REGISTERS_SHORT (-0x7600)  /* `tst.w $8a00(a0)`, A0 = 0: the blitter's first register, sign-extended */
#define BX_BLITTER_PRESENT         2          /* `moveq #2,d0`: the probe's answer where the access did not fault */

/* ---- BX3: the console re-initialised for sshiftmd's resolution (Setscreen's resolution arm, B5) ------------------------ */
#define BX_ROM_CONSOLE_REINIT      0xfca914   /* the cells, the font, the console's state reset, then v_clrwk's clear */
#define BX_ROM_CONSOLE_CELLS       0xfca9b8   /* D0 the mode: the cell geometry from its row of the table past it */
#define BX_ROM_CONSOLE_CELLS_END   0xfca9de   /* ...the table's first row: three rows of four words (ours carry them) */
#define BX_ROM_FONT_SETUP          0xfc4a48   /* A0 a font header: the console's cell metrics read from it (the ROM's) */
#define BX_CONSOLE_CELL_WORDS      4          /* a row: the planes, the bytes a line, the height, the width */
#define BX_CONSOLE_BLINK_VBLANKS   30         /* `moveq #30,d0`: the blink's rate and its first countdown */

/* ---- BX4a: the Mega ST's battery clock (XBIOS Gettime / Settime, the RP5C15's probe, read and set; the chip's geometry
 * `bios/rtc.h`'s; the probe `addrs.h`'s BIOS_RTC_PROBE and the read `boot/late.h`'s ROM_RTC_READ, B6's names) ---------- */
#define BX_ROM_GETTIME             0xfc0e96   /* XBIOS $17: A3 the RTC read, A4 the IKBD's, on to the shared dispatch */
#define BX_ROM_SETTIME             0xfc0ea4   /* XBIOS $16: A3 the RTC set, A4 the IKBD's; the dispatch falls in below */
#define BX_ROM_CLOCK_DISPATCH      0xfc0eb0   /* ...the dispatch: `bsr.w` the probe, then `jmp (a3)` (A4 in A3 if none) */
#define BX_ROM_SETTIME_END         0xfc0eba   /* ...past its `jmp (a3)`: the OS header's copy to RAM */
#define BX_ROM_IKBD_GETTIME        0xfc1f52   /* the IKBD's clock asked for, waited on (unported: BX4b) */
#define BX_ROM_IKBD_SETTIME        0xfc1f6c   /* the IKBD's clock set by packet (unported: BX4b) */
#define BX_ROM_RTC_SETTIME         0xfc4d02   /* the chip set from the DOS date and time at 4(sp) */
#define BX_SHIFT_IMMEDIATE_MAX     8          /* `asl.w #8`: the most an immediate shift moves, so wider ones take two */
#define BX_CCR_CARRY               0x01       /* `ori.b #1,ccr`: the probe's "no chip" */

#endif /* TOS102US_BIOS_BX_H */
