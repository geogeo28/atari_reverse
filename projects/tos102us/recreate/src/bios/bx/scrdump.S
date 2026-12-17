/* scrdump.S — scr_dump's default AS THE ROM'S BYTES, in the BX product (boot PB3; ruling R-PB3-2, the user 2026-12-16:
 * "the default ships as `src/bios/bx/scrdump.S`, the ROM's 152 bytes, its bsr aimed at bx_prtblk"): what `$502` names
 * after boot ($fc0d62, the head's store, left untouched — R-PB3-3: reached through the jump laid at its ROM entry). It
 * builds the whole screen as a Prtblk block in its own static at `$9d8` and prints it under `_dumpflg` 1. Byte for byte
 * the ROM's text (`test_bx.py` holds it so) but the `bsr.w`'s displacement, which reaches OUR Prtblk. The C twin, `bx.c`
 * under BX_SCRDUMP_C_TWIN (`build/bx/twin.elf`), is held to the same rows and priced by nothing.
 *
 * WHERE GAS WILL NOT SPELL THE ROM'S ENCODING, the ROM's words (`.word`): `and.w #imm,Dn` (`bios/bx.h`).
 *
 * THE BLOCK IT BUILDS (each field `bios/bx.h`'s): the source `_v_bas_ad`; the width and height its two tables' by
 * `sshiftmd`; the resolution `sshiftmd`; the destination the configuration's draft bit; the palette THE SHIFTER'S OWN
 * REGISTERS (R-PB3-5: a row declares them); the type the types table's by the configuration's low three bits; the port
 * its AUX: bit; and the masks' HIGH WORD alone cleared — the low word left as `$9f4` holds it (UNPINNED, R-PB3-10: no
 * ROM code writes `$9f4`, so boot's 0 is the only value a row can reach).
 *
 * WHAT IT LEAVES (the ROM's, every register a surface): Prtblk's, but where Prtblk does not write them A0 the sizes table,
 * D1 the configuration's low three bits, A5 0, and X the DRAFT bit (configuration bit 3, shifted out by the port's
 * `lsr.w #4`) — until Prtblk's block copy clears it (`$fc3212`), so its refusals leave X 0 (review RPB3's B1). */
#include "addrs.h"
#include "bios/bx.h"

    .text
    .globl  bx_scr_dump
    .type   bx_scr_dump,@function
bx_scr_dump:
    suba.l  %a5,%a5
    move.l  (SYSVAR_V_BAS_AD,%a5),(BX_SCR_DUMP_SOURCE,%a5)
    clr.w   (BX_SCR_DUMP_OFFSET,%a5)
    clr.w   %d0
    move.b  (SYSVAR_SSHIFTMD,%a5),%d0
    move.w  %d0,(BX_SCR_DUMP_SOURCE_RES,%a5)
    add.w   %d0,%d0
    lea     (bx_scr_dump_sizes,%pc),%a0
    move.w  (0,%a0,%d0.w),(BX_SCR_DUMP_WIDTH,%a5)
    move.w  (BX_SCR_DUMP_SIZES_HEIGHT,%a0,%d0.w),(BX_SCR_DUMP_HEIGHT,%a5)
    clr.w   (BX_SCR_DUMP_LEFT,%a5)
    clr.w   (BX_SCR_DUMP_RIGHT,%a5)
    move.l  #SHIFTER_PALETTE,(BX_SCR_DUMP_PALETTE,%a5)
    clr.w   (BX_SCR_DUMP_MASKS,%a5)
    move.w  (PRINTER_CONFIG,%a5),%d1
    lsr.w   #BX_PRTCNF_DRAFT_BIT,%d1
    .word   OP_AND_W_IMM_D1,1                   /* and.w #1,d1 */
    move.w  %d1,(BX_SCR_DUMP_DEST_RES,%a5)
    move.w  (PRINTER_CONFIG,%a5),%d1
    move.w  %d1,%d0
    lsr.w   #PRINTER_CONFIG_SERIAL_BIT,%d0
    .word   OP_AND_W_IMM_D0,1                   /* and.w #1,d0 */
    move.w  %d0,(BX_SCR_DUMP_PORT,%a5)
    .word   OP_AND_W_IMM_D1,BX_PRTCNF_TYPE_MASK /* and.w #BX_PRTCNF_TYPE_MASK,d1 */
    move.b  (bx_scr_dump_types,%pc,%d1.w),%d0
    move.w  %d0,(BX_SCR_DUMP_TYPE).l
    pea     (BX_SCR_DUMP_BLOCK,%a5)
    move.w  #BX_PRTBLK_DUMPING,(SYSVAR_DUMPFLG).l
    bsr.w   bx_prtblk
    move.w  #BX_PRTBLK_DONE,(SYSVAR_DUMPFLG).l
    addq.w  #4,%sp
    rts
/* $fc0de6 — the screen's width by resolution (low, medium, high), then its height. */
bx_scr_dump_sizes:
    .word   BX_PRTBLK_LOW_COLUMNS,BX_PRTBLK_COLUMNS_LIMIT,BX_PRTBLK_COLUMNS_LIMIT
    .word   BX_SCR_DUMP_COLOUR_LINES,BX_SCR_DUMP_COLOUR_LINES,BX_SCR_DUMP_MONO_LINES
/* $fc0df2 — the printer type by the configuration's low three bits: Atari mono, daisy, Atari colour, none, Epson, none. */
bx_scr_dump_types:
    .byte   BX_PRTBLK_TYPE_ATARI_MONO,BX_PRTBLK_TYPE_DAISY,BX_PRTBLK_TYPE_COLOUR,BX_SCR_DUMP_TYPE_NONE
    .byte   BX_PRTBLK_TYPE_EPSON,BX_SCR_DUMP_TYPE_NONE,BX_SCR_DUMP_TYPE_NONE,BX_SCR_DUMP_TYPE_NONE
    .size   bx_scr_dump,.-bx_scr_dump
