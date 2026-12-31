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
#define BX_ROM_IKBD_GETTIME        0xfc1f52   /* the IKBD's clock asked for, waited on (BX4b) */
#define BX_ROM_IKBD_SETTIME        0xfc1f6c   /* the IKBD's clock set by packet (BX4b) */
#define BX_ROM_RTC_SETTIME         0xfc4d02   /* the chip set from the DOS date and time at 4(sp) */
#define BX_SHIFT_IMMEDIATE_MAX     8          /* `asl.w #8`: the most an immediate shift moves, so wider ones take two */
#define BX_CCR_CARRY               0x01       /* `ori.b #1,ccr`: the probe's "no chip" */

/* ---- BX4b: the plain ST's clock, the 6301's — the clock packet's handler (`boot/hwinit.h`'s ROM_IKBD_CLOCK_PACKET, the
 * clockvec B3 stores), the IKBD's Gettime (BX_ROM_IKBD_GETTIME) and Settime (BX_ROM_IKBD_SETTIME) ---------------------- */
#define BX_ROM_IKBD_BCD_PUT        0xfc1fda   /* D0 a field: its two BCD digits stored at -(a0) (Settime's alone) */
#define BX_ROM_IKBD_BCD_GET        0xfc1fee   /* (a0)+ a packet byte: its two BCD digits a number in D0 (clockvec's) */
#define BX_ROM_IKBD_SETTIME_END    0xfc2004   /* ...past the BCD read: the next routine's text */
#define BX_ROM_IKBD_SEND           0xfc21f2   /* D1's byte to the 6301, TDRE waited for and the settling loop run */
#define BX_ROM_IKBD_SEND_MANY      0xfc221c   /* D3 + 1 bytes from (a2)+ through the one-byte send (Ikbdws' loop) */
#define BX_IKBD_CLOCK_STAMP        0xe50      /* long: the DOS date (high) and time (low) the last clock packet made */
#define BX_IKBD_CLOCK_SET_ARG      0xe54      /* long: Settime's argument, kept */
#define BX_IKBD_CLOCK_SET_PACKET   0xe58      /* 6 bytes: the set packet's BCD, the year first */
#define BX_IKBD_CLOCK_SET_END      0xe5e      /* ...one past them, where the BCD put walks down from */
#define BX_IKBD_CLOCK_WAITING      0xe92      /* byte: $ff while Gettime waits for the packet, cleared by its handler */
#define BX_IKBD_CLOCK_WAIT         (-1)       /* `move.b #-1,$e92(a5)`: the wait Gettime sets */
#define BX_IKBD_SET_CLOCK          0x1b       /* the 6301's "set time-of-day clock", six BCD bytes after it */
#define BX_IKBD_ASK_CLOCK          0x1c       /* ...and its "interrogate time-of-day clock": a $fc packet answers */
#define BX_IKBD_CLOCK_YEAR_BASE    80         /* `subi.b #80`: the packet's year less 1980's two digits */
#define BX_IKBD_CLOCK_YEAR_FLAG    0x80       /* `addi.b #$80`: added to the set packet's BCD year (a ROM bug kept) */
/* The stamp's fields packed from the year down, each shift the width of the field it moves past (addrs.h's DOS layout): the
 * month's, the day's, then the date's word past the hour's (16 less the hour's place), the minute's, the halved second's.
 * Plain integers, so the harness reads every one (`layouts.parse_constants` takes no expression); each held to the layout
 * it is the width of by the `_Static_assert`s under the guard. */
#define BX_IKBD_PAST_MONTH         4
#define BX_IKBD_PAST_DAY           GEMDOS_DATE_MONTH_SHIFT
#define BX_IKBD_PAST_HOUR          5
#define BX_IKBD_PAST_MINUTE        6
#define BX_IKBD_PAST_SECOND        GEMDOS_TIME_MINUTE_SHIFT
#define BX_IKBD_YEAR_FIELD_MASK    0x7f       /* the DOS date's seven year bits: `andi.b` on Settime's year */
#define BX_IKBD_SET_PACKET_LAST    5          /* `moveq #5,d3`: the send loop's count, six bytes */

#ifndef __ASSEMBLER__
_Static_assert(BX_IKBD_PAST_MONTH == GEMDOS_DATE_YEAR_SHIFT - GEMDOS_DATE_MONTH_SHIFT, "the month's width");
_Static_assert(BX_IKBD_PAST_HOUR == 16 - GEMDOS_TIME_HOUR_SHIFT, "the hour's width, past the date's word");
_Static_assert(BX_IKBD_PAST_MINUTE == GEMDOS_TIME_HOUR_SHIFT - GEMDOS_TIME_MINUTE_SHIFT, "the minute's width");
_Static_assert(BX_IKBD_YEAR_FIELD_MASK == (1u << (16 - GEMDOS_DATE_YEAR_SHIFT)) - 1, "the year's seven bits");

/* D0's words, shared by bx.c and prtblk.c (both TUs move words into D0 as the ROM's word-sized moves do). */
#define WORD_MASK 0xffffu
#define HIGH_WORD(d0) ((d0) & ~(uint32_t)WORD_MASK)   /* its low word cleared: the ROM's `clr.w d0` over a held D0 */
#define ALCYON_WORD_SHIFT 16    /* Alcyon's word argument: the top word of the long slot (put_char's byte at its 5(sp)) */
#endif

/* ---- PB1: Prtblk's output helpers (XBIOS $24's own; R-BX-9, R-PB-1..6) — each a 6-byte `jmp` at its entry (R-P4-2) ------ */
#define BX_ROM_PRTBLK              0xfc31fa   /* XBIOS Prtblk: the ROM's (PB2), the rows' entry — its `bsr`s land on ours */
#define BX_ROM_PRTBLK_PUT_CHAR     0xfc41a4   /* the byte of its word argument to the printer or AUX: by `$2a4e`; D0 0 or -1 */
#define BX_ROM_PRTBLK_PUT_STRING   0xfc41f0   /* the bytes its long argument names up to a `$ff`, each through put_char */
#define BX_ROM_PRTBLK_LST_STAT     0xfc421e   /* prv_lsto's wrapper: NO CALLER in the ROM — dead text, kept (R-PB-5) */
#define BX_ROM_PRTBLK_LST_OUT      0xfc4230   /* its word argument through prv_lst, D3-D7 / A3-A6 saved, A5 0 */
#define BX_ROM_PRTBLK_AUX_STAT     0xfc424c   /* prv_auxo's wrapper: dead, kept (R-PB-5) */
#define BX_ROM_PRTBLK_AUX_OUT      0xfc425e   /* ...through prv_aux */
#define BX_ROM_PRTBLK_HELPERS_END  0xfc427a   /* past aux_out: the next routine's text */
#define BX_PRTBLK_TO_PRINTER       0x2a4e     /* byte: Prtblk's port, 1 the printer (port 0), 0 AUX: */
#define BX_PRTBLK_STRING_END       (-1)       /* `cmpi.b #-1,(a0)`: put_string's terminator */
#define BX_PRTBLK_FAILED           (-1)       /* `moveq #-1,d0`: put_char / put_string's failure */

/* ---- PB2: Prtblk itself ($fc31fa, 4,010 B; R-PB-1..6, R-PB2-1) — its own TU, `src/bios/bx/prtblk.c` ---------------------
 * The ROM's Prtblk keeps every value of its own in a static at a fixed RAM address (Alcyon C's globals): ours keeps them
 * THERE, so the megabyte the rows hold is the same. Each named by its role, as the ROM uses it. */
/* The block, copied from the caller's: Prtblk's own copy, its fields read and some rewritten from here. */
#define BX_PRTBLK_BLOCK            0x2a50     /* the copy's first byte: 30 bytes, the caller's block word for word */
#define BX_PRTBLK_BLOCK_BYTES      30         /* `moveq #30,d7`: the copy's length */
#define BX_PRTBLK_SOURCE           0x2a50     /* long: the source's address (text mode: walked byte by byte) */
#define BX_PRTBLK_OFFSET           0x2a54     /* word: the first pixel's bit offset, 0..7 */
#define BX_PRTBLK_WIDTH            0x2a56     /* word: columns (text mode: bytes, counted down) */
#define BX_PRTBLK_HEIGHT           0x2a58     /* word: rows; 0 is text mode */
#define BX_PRTBLK_LEFT             0x2a5a     /* word: pixels left of the block in a source line */
#define BX_PRTBLK_RIGHT            0x2a5c     /* word: ...right of it (the width clamp adds what it cuts) */
#define BX_PRTBLK_SOURCE_RES       0x2a5e     /* word: 0 low, 1 medium, 2 high */
#define BX_PRTBLK_DEST_RES         0x2a60     /* word: 0 final, 1 draft */
#define BX_PRTBLK_PALETTE          0x2a62     /* long: the palette's address, stepped a word a pen */
#define BX_PRTBLK_TYPE             0x2a66     /* word: 0 Atari mono, 1 Atari colour, 2 daisy, 3 Epson mono */
#define BX_PRTBLK_PORT             0x2a68     /* word: 0 the printer, 1 AUX: */
#define BX_PRTBLK_MASKS            0x2a6a     /* long: the halftone masks' address; 0 is the ROM's default */
/* Its flags, a byte each. */
#define BX_PRTBLK_LOW              0x883c
#define BX_PRTBLK_MEDIUM           0x8786
#define BX_PRTBLK_HIGH             0x8788
#define BX_PRTBLK_FINAL            0x87a0
#define BX_PRTBLK_COLOUR           0x7f00
#define BX_PRTBLK_DAISY            0x883e
#define BX_PRTBLK_EPSON            0x7f22
#define BX_PRTBLK_DEFAULT_MASKS    0x755c     /* the masks are the ROM's: the block's trailing blank columns trimmed */
#define BX_PRTBLK_BLANK            0x6958     /* the trim's column still blank */
#define BX_PRTBLK_FIRST_BAND       0x8842     /* no band so far was short of a full band's rows */
#define BX_PRTBLK_ODD              0x87a2     /* the column's bytes sent so far odd (Epson repeats an odd column's last) */
#define BX_PRTBLK_SKIP             0x8798     /* the colour pass leaves the row's dots out */
/* The palette, reduced: the pens' three tables (16 words each) and the work words. */
#define BX_PRTBLK_HIGH_BACKGROUND  0x882e     /* word: high res's background pen, palette 0's bit 0 */
#define BX_PRTBLK_RGB              0x7eec     /* word: the pen's colour, masked to its nine bits */
#define BX_PRTBLK_BLUE             0x68f2     /* word: ...its blue, then (colour) its excess over the floor */
#define BX_PRTBLK_GREEN            0x878a
#define BX_PRTBLK_RED              0x7dc6
#define BX_PRTBLK_PEN_TOP          0x7f02     /* word[16]: the pen's brightest component + 1 (mono, white: 8) */
#define BX_PRTBLK_PEN_FLOOR        0x87a4     /* word[16]: its darkest component (mono: the luminance) — the mask's index */
#define BX_PRTBLK_PEN_HUES         0x7dca     /* word[16]: the components over the floor, R4 G2 B1 (mono, white: 7) */
#define BX_PRTBLK_PENS             16
#define BX_PRTBLK_RGB_MASK         0x777      /* the ST's three 3-bit components; all set is white */
#define BX_PRTBLK_COMPONENT_MASK   7
#define BX_PRTBLK_GREEN_SHIFT      4
#define BX_PRTBLK_RED_SHIFT        8
#define BX_PRTBLK_WHITE_TOP        8          /* a white pen's top and floor: no dots */
#define BX_PRTBLK_ALL_HUES         7          /* ...and its hues, all three */
#define BX_PRTBLK_RED_WEIGHT       30         /* the mono luminance: 30 / 59 / 11 percent */
#define BX_PRTBLK_GREEN_WEIGHT     59
#define BX_PRTBLK_BLUE_WEIGHT      11
#define BX_PRTBLK_PERCENT          100
#define BX_PRTBLK_RED_HUE          4          /* the hues' bits: red, green, blue */
#define BX_PRTBLK_GREEN_HUE        2
#define BX_PRTBLK_BLUE_HUE         1
#define BX_PRTBLK_YELLOW_PASS      0          /* the colour passes, in order (`BX_PRTBLK_COLOUR_PASS`) */
#define BX_PRTBLK_MAGENTA_PASS     1
#define BX_PRTBLK_DARK_DOT_ONE     1          /* a dark red-green row's one dot of each pair, kept: magenta's left, cyan's right */
#define BX_PRTBLK_DARK_DOT_OTHER   4
#define BX_PRTBLK_LOW_PLANES       4          /* low res: four planes, a pixel's four printer bytes; medium two, high one */
#define BX_PRTBLK_MEDIUM_PLANES    2
#define BX_PRTBLK_HIGH_PLANES      1
#define BX_PRTBLK_LOW_COLUMN_BYTES 4
#define BX_PRTBLK_COLUMN_BYTES     2          /* medium and high res */
#define BX_PRTBLK_EPSON_HALVES     2          /* Epson's printer bytes a column: half the Atari's */
/* The geometry, per resolution. */
#define BX_PRTBLK_BYTES_PER_COLUMN 0x87c4     /* word: the printer bytes a pixel column sends (Epson: halved) */
#define BX_PRTBLK_BAND_ROWS        0x879a     /* word: pixel rows a band prints */
#define BX_PRTBLK_PLANES           0x7e9a     /* word: the screen's bit planes */
#define BX_PRTBLK_LINE_WORDS       0x7dc8     /* word: one source line, in words */
#define BX_PRTBLK_BAND_WORDS       0x75b2     /* word: one band of source lines, in words */
#define BX_PRTBLK_BAND_ADDRESS     0x7dea     /* long: the band's first source word (even) */
#define BX_PRTBLK_FIRST_BIT        0x7eee     /* word: the band's first pixel's bit (the offset, +8 from an odd source) */
#define BX_PRTBLK_ROW              0x1708     /* word: the band's first row */
#define BX_PRTBLK_COLUMN_ADDRESS   0x878c     /* long: the column's first word */
#define BX_PRTBLK_BIT              0x87ca     /* word: the column's bit in its word, 0 the leftmost */
#define BX_PRTBLK_COLUMNS          0x755e     /* word: columns the band prints (the trim's count) */
#define BX_PRTBLK_ROWS_HERE        0x8782     /* word: rows this band holds (fewer in a short last band) */
#define BX_PRTBLK_PIXEL_ADDRESS    0x808e     /* long: the pixel's first plane word */
#define BX_PRTBLK_PEN              0x87d2     /* word: the pixel's pen */
#define BX_PRTBLK_PLANE_BIT        0x87c6     /* word: the plane's weight in the pen */
#define BX_PRTBLK_PLANE_ADDRESS    0x7ef0     /* long: the plane's word */
#define BX_PRTBLK_COUNT_LOW        0x75b8     /* byte: the graphics escape's count, low byte */
#define BX_PRTBLK_COUNT_HIGH       0x75ba     /* byte: ...high byte */
#define BX_PRTBLK_PASS             0x7f24     /* word: the print pass (draft: two) */
#define BX_PRTBLK_COLOUR_PASS      0x8844     /* word: 0 yellow, 1 magenta, 2 cyan */
#define BX_PRTBLK_COLUMN           0x1706     /* word: the band's column */
#define BX_PRTBLK_DOTS             0x7f26     /* byte[8]: the column's dots, a byte a printer row */
#define BX_PRTBLK_DOT_ROWS         8
#define BX_PRTBLK_ROW_HUES         0x75bc     /* word[4]: each row's pen's hues (low res: four rows a band) */
#define BX_PRTBLK_ROW_TOP          0x8790     /* word[4]: ...its top */
#define BX_PRTBLK_COLOUR_ROWS      4
#define BX_PRTBLK_OUT_BYTE         0x68ee     /* byte: the printer byte the dots transpose into */
#define BX_PRTBLK_OUT_WEIGHT       0x87c8     /* word: the dot row's weight in it, 128 down */
#define BX_PRTBLK_TOP_WEIGHT       128
#define BX_PRTBLK_FIRST_OUT_BIT    4          /* the dots' bit the first printer byte takes (`moveq #4,d7`) */
#define BX_PRTBLK_LAST_DOT_BIT     7
#define BX_PRTBLK_LAST_WORD_BIT    15
#define BX_PRTBLK_LOW_COLUMNS      320        /* the width clamp: low res's screen, every other's */
#define BX_PRTBLK_COLUMNS_LIMIT    640
#define BX_PRTBLK_COUNT_BASE       256        /* the escape's count, a byte pair */
/* A short band's line feeds: Epson's six a row less three, Atari's four less two. */
#define BX_PRTBLK_EPSON_LINES      6
#define BX_PRTBLK_EPSON_LINES_LESS 3
#define BX_PRTBLK_ATARI_LINES      4
#define BX_PRTBLK_ATARI_LINES_LESS 2
#define BX_PRTBLK_CARRIAGE_RETURN  13
#define BX_PRTBLK_LINE_FEED        10
#define BX_PRTBLK_DUMPFLG          0x4ee      /* word: _dumpflg — 1 while the dump runs, -1 when it ends (Alt-Help again: 2) */
#define BX_PRTBLK_DUMPING          1
#define BX_PRTBLK_DONE             (-1)
/* The ROM's data Prtblk reads: the default masks (18 bytes, nine pairs) and the escapes, each `$ff`-terminated. Ours reads
 * THE ROM'S (data, not text): the masks' address is stored in the block, and put_string leaves the last escape's end in A0. */
#define BX_ROM_PRTBLK_MASKS        0xfd2f7e
#define BX_ROM_PRTBLK_YELLOW       0xfd2f90   /* ESC X 6: the colour pass's ribbon */
#define BX_ROM_PRTBLK_MAGENTA      0xfd2f95
#define BX_ROM_PRTBLK_CYAN         0xfd2f9a
#define BX_ROM_PRTBLK_EPSON_DOTS   0xfd2f9f   /* ESC L: Epson's graphics, the count after */
#define BX_ROM_PRTBLK_ATARI_DOTS   0xfd2fa3   /* ESC Y */
#define BX_ROM_PRTBLK_PASS_FEED    0xfd2fa7   /* the line spacing after a pass */
#define BX_ROM_PRTBLK_FINAL_FEED   0xfd2fac   /* ...after a final band */
#define BX_ROM_PRTBLK_BAND_FEED    0xfd2fb1   /* ...after a full band */
#define BX_ROM_PRTBLK_SHORT_FEED   0xfd2fb5   /* ...each of a short band's */
#define BX_ROM_PRTBLK_TRAILER      0xfd2fba   /* the spacing restored */
#define BX_ROM_PRTBLK_COLOUR_END   0xfd2fbe   /* ...and the ribbon's black */
#define BX_ROM_PRTBLK_END          0xfc41a4   /* past Prtblk: put_char */
#define BX_PRTBLK_RES_LOW          0
#define BX_PRTBLK_RES_MEDIUM       1
#define BX_PRTBLK_RES_HIGH         2
#define BX_PRTBLK_DRAFT            1
#define BX_PRTBLK_TYPE_ATARI_MONO  0
#define BX_PRTBLK_TYPE_COLOUR      1
#define BX_PRTBLK_TYPE_DAISY       2
#define BX_PRTBLK_TYPE_EPSON       3
#define BX_PRTBLK_MAX_OFFSET       7
#define BX_PRTBLK_PORT_PRINTER     0
#define BX_PRTBLK_PORT_AUX         1
#define BX_PRTBLK_COLOUR_PASSES    3
#define BX_PRTBLK_DRAFT_PASSES     2
#define BX_PRTBLK_EPSON_FINAL_FEEDS 2
#define BX_PRTBLK_ODD_SOURCE_BITS  8          /* an odd source's first pixel: the word's second byte */

/* The ROM's `and.w #imm,Dn` (`rtc.S`, `scrdump.S`): GAS assembles `andi`, two cycles less on the oracle, so the ROM's
 * encoding is spelt as a `.word`, its immediate the next. */
#define OP_AND_W_IMM_D0            0xc07c
#define OP_AND_W_IMM_D1            0xc27c

/* ---- PB3: scr_dump's default ($fc0d62, 152 B; R-PB3-1..5) — `src/bios/bx/scrdump.S`, the ROM's bytes ------------------
 * What `$502` names after boot (the head's store): the whole screen as a Prtblk block in ITS OWN static at `$9d8`, then
 * Prtblk under `_dumpflg` 1. Its two tables lie in its text, past the `rts`. */
#define BX_ROM_SCR_DUMP            0xfc0d62   /* = boot/head.h's ROM_SCR_DUMP (`test_bx` pins the pair) */
#define BX_ROM_SCR_DUMP_SIZES      0xfc0de6   /* words: the screen's width by resolution (3), then its height (3) */
#define BX_ROM_SCR_DUMP_TYPES      0xfc0df2   /* bytes: the printer type by the configuration's low three bits (8) */
#define BX_ROM_SCR_DUMP_END        0xfc0dfa   /* past the type table: the next routine's text */
#define BX_ROM_V_HARDCOPY          0xfc4450   /* the VDI escape v_hardcopy's body: XBIOS Scrdmp by `trap #14` */
#define BX_SCR_DUMP_BLOCK          0x9d8      /* the default's own block: Prtblk's 30 bytes, field for field */
#define BX_SCR_DUMP_SOURCE         0x9d8      /* long: `_v_bas_ad` */
#define BX_SCR_DUMP_OFFSET         0x9dc      /* word: 0 */
#define BX_SCR_DUMP_WIDTH          0x9de      /* word: the sizes table's, by resolution */
#define BX_SCR_DUMP_HEIGHT         0x9e0      /* word: ...and its height, three words on */
#define BX_SCR_DUMP_LEFT           0x9e2      /* word: 0 */
#define BX_SCR_DUMP_RIGHT          0x9e4      /* word: 0 */
#define BX_SCR_DUMP_SOURCE_RES     0x9e6      /* word: `sshiftmd` */
#define BX_SCR_DUMP_DEST_RES       0x9e8      /* word: the configuration's draft bit */
#define BX_SCR_DUMP_PALETTE        0x9ea      /* long: the shifter's palette registers themselves */
#define BX_SCR_DUMP_TYPE           0x9ee      /* word: the types table's byte, its high byte left (a `move.w` of D0) */
#define BX_SCR_DUMP_PORT           0x9f0      /* word: the configuration's AUX: bit */
#define BX_SCR_DUMP_MASKS          0x9f2      /* long: ITS HIGH WORD ALONE cleared (`clr.w`) — the low word, $9f4, kept */
#define BX_SCR_DUMP_SIZES_HEIGHT   6          /* bytes from a resolution's width to its height in the sizes table */
#define BX_SCR_DUMP_COLOUR_LINES   200        /* the sizes table's heights: low and medium res's screen... */
#define BX_SCR_DUMP_MONO_LINES     400        /* ...and high res's */
#define BX_SCR_DUMP_TYPE_NONE      0xff       /* the types table's: a configuration Prtblk refuses (its type past Epson) */
#define BX_SCR_DUMP_RESOLUTIONS    3          /* the sizes table: a width, then a height, for each */
#define BX_SCR_DUMP_CONFIGS        8          /* the types table: a byte for each of the configuration's low three bits */
#define BX_PRTCNF_DRAFT_BIT        3          /* Setprt's configuration word: 1 draft (AUX: its PRINTER_CONFIG_SERIAL_BIT) */
#define BX_PRTCNF_TYPE_MASK        7          /* ...its low three bits index the types table */
#define BX_PRTCNF_SINGLE_SHEETS_BIT 5         /* ...1 single sheets (the paper feed): in no field of the default's block */

/* ---- BX6: the five RS-232 interrupt handlers ($fc26f6..$fc2836, 320 B; R-BX-3) — `src/bios/bx/rs232.S`, the ROM's bytes ---
 * MFP interrupts at IPL 6, their vectors B3's (`$130`, `$128`, `$108`, `$12c`, `$124`); each runs to the next one's entry,
 * the last to `rs232_prime_transmitter` ($fc2836, ROM text they call with the three below). */
#define BX_ROM_RS232_RECEIVE       0xfc26f6   /* MFP 12, receive buffer full: UDR into the input ring, both flows */
#define BX_ROM_RS232_TRANSMIT      0xfc2794   /* MFP 10, transmit buffer empty: the transmitter primed */
#define BX_ROM_RS232_CTS           0xfc27ae   /* MFP 2 (GPIP 2), CTS: under RTS/CTS the remote stopped or resumed */
#define BX_ROM_RS232_RECEIVE_ERROR 0xfc27fa   /* MFP 11: RSR kept at +28, UDR drained */
#define BX_ROM_RS232_TRANSMIT_ERROR 0xfc281c  /* MFP 9: TSR kept at +29 */
#define BX_ROM_RS232_HANDLERS_END  0xfc2836   /* = BX_ROM_RS232_PRIME: the ROM text past the five */
#define BX_ROM_RS232_RING_PUT      0xfc2878   /* D0's byte into the ring A0 names at its wrapped tail (spins while full) */
#define BX_ROM_RS232_RTS_SET       0xfc28cc   /* port A bit 3 set under IPL 7: the far end held off (RTS/CTS) */
#define BX_ROM_RS232_WRAP          0xfc28ea   /* D1 + 1, 0 at the ring's size (A0's) */
#define BX_IOREC_HIGH_WATER        12         /* word: the fill at or over which the far end is held off */
#define BX_IOREC_RSR_KEPT          28         /* byte: the receive error's RSR (`$c70`) */
#define BX_IOREC_TSR_KEPT          29         /* byte: the transmit error's TSR (`$c71`), and prime's last read */
#define BX_IOREC_REMOTE_STOPPED    31         /* byte: THE FAR END held us off (XOFF received, or CTS high) */
#define BX_IOREC_FLAG_SET          (-1)       /* a stopped flag set: the ROM's `move.b #-1` (`rs232.S`, its C twin, bx.py) */
#define BX_FLOW_RTS_CTS_BIT        1          /* the flow mode's: RTS/CTS (the CTS handler's test) */
#define BX_MFP_GPIP_OFFSET         0          /* the MFP's registers off its base `$fffa01` (`n(a2)`): GPIP... */
#define BX_MFP_AER_OFFSET          2          /* ...the active edge... */
#define BX_MFP_ISRA_OFFSET         14         /* ...in-service A... */
#define BX_MFP_ISRB_OFFSET         16         /* ...in-service B... */
#define BX_MFP_RSR_OFFSET          42         /* ...the receiver status (TSR's is BX_MFP_TSR_OFFSET)... */
#define BX_MFP_UDR_OFFSET          46         /* ...and the USART data */
#define BX_MFP_GPIP_CTS_BIT        2          /* GPIP 2, the CTS line: 1 the far end not clear to receive */
#define BX_ISRA_TRANSMIT_ERROR_BIT 1          /* each handler's own in-service bit (channel - 8 in ISRA) */
#define BX_ISRA_TRANSMIT_BIT       2
#define BX_ISRA_RECEIVE_ERROR_BIT  3
#define BX_ISRA_RECEIVE_BIT        4
#define BX_ISRB_CTS_BIT            2          /* ...and the CTS line's, channel 2, in ISRB */

/* ---- BX7: the crash ("bombs") entry and its drawer ($fc0b50..$fc0c0c; R-BX-3, R-BX7-1..4) — `src/bios/bx/crash.S` + C ----
 * Vectors 2..63 hold `(n << 24) | $fc0b50` (B2): the 68000 keeps that top byte in the PC, the entry's `bsr.s` pushes it,
 * `$3c4`'s first byte is the vector number. R-BX7-1: the jump is laid at $fc0b54, BEHIND the ROM's own `bsr.s` / `nop`. */
#define BX_ROM_CRASH_ENTRY         0xfc0b50   /* the vectors' target: `bsr.s $fc0b54` / `nop`, run as the ROM's on both shores */
#define BX_ROM_CRASH               0xfc0b54   /* the ported entry body: the dump, the bombs, Pterm0 (R-BX7-1) */
#define BX_ROM_BOMB_DRAW           0xfc0ba6   /* the drawer: D1.w bombs - 1, at mid-screen in every plane */
#define BX_ROM_BOMB_DRAW_END       0xfc0c0c   /* its three tables end here (flop_bounce_copy follows) */
#define BX_ROM_BOMB_IMAGE          0xfc0dfa   /* the bomb: 16 words, read where it lies (the drawer's A1 ends past it) */
#define BX_CRASH_MAGIC_AT          0x380      /* long `proc_lives`: BX_CRASH_MAGIC once a dump is taken */
#define BX_CRASH_MAGIC             0x12345678
#define BX_CRASH_REGISTERS         0x384      /* 16 longs: D0-D7, A0-A7 (the SSP past the return's pop) */
#define BX_CRASH_PC                0x3c4      /* long: the return the entry's `bsr` pushed, the vector number its top byte */
#define BX_CRASH_USP               0x3c8      /* long: the USP */
#define BX_CRASH_STACK             0x3cc      /* 16 words copied up from the SSP: the frame and what lies above it */
#define BX_CRASH_STACK_WORDS       16
#define BX_CRASH_PTERM_WORD        1          /* the word the ROM pushes under Pterm0's (function 0, a long of 0) */
#define BX_BOMB_ROWS               16         /* the bomb's height: one image word a row */
#define BX_BOMB_TABLE_WORDS        4          /* each table's entries, by the shifter mode's low two bits */
#define BX_BOMB_SCREEN_OFFSET      16000      /* where the bombs start, every resolution: the screen's middle line */

#endif /* TOS102US_BIOS_BX_H */
