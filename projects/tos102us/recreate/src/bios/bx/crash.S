/* crash.S — the crash ("bombs") entry's body AS THE ROM'S BYTES, in the BX product (boot BX7; ruling R-BX-3, the user
 * 2026-12-11: "ROM-bytes `.S` + C twins for … the crash (bombs) entry"; R-BX7-1, the user 2026-12-17: the jump laid at
 * $fc0b54). Vectors 2..63 hold `(n << 24) | $fc0b50`; the ROM's own `bsr.s $fc0b54` / `nop` there runs on both shores and
 * pushes the PC with the vector number in its top byte, so this body starts at the ROM's `move.l (sp)+,$3c4`: a jump
 * at $fc0b50 would replace the PC, its top byte with it. Byte for byte the ROM's `[$fc0b54, $fc0ba6)` (`test_bx.py`
 * holds it so) but its two transfers: the drawer's `bsr.s` a `bsr.w` to OUR C drawer (`bx_bomb_draw`, R-BX7-4), and the
 * reset's `bra.w $fc0030` a `jmp` abs.l (it cannot reach from here; dead: Pterm0 does not return, R-BX7-3). The C twin,
 * `bx.c` under BX_CRASH_C_TWIN (`build/bx/twin.elf`), is held to the same rows and priced by nothing.
 *
 * WHAT IT LEAVES: no return. The crash area (`$380`..`$3eb`), savptr `$93a`, the bombs on screen, Pterm0's trap. */
#include "addrs.h"
#include "bios/bx.h"
#include "boot/launch.h"
#include "boot/sysvars.h"

    .text
    .globl  bx_crash
    .type   bx_crash,@function
bx_crash:
    move.l  (%sp)+,(BX_CRASH_PC).l
    movem.l %d0-%a7,(BX_CRASH_REGISTERS).l
    move.l  %usp,%a0
    move.l  %a0,(BX_CRASH_USP).l
    moveq   #BX_CRASH_STACK_WORDS-1,%d0
    lea     (BX_CRASH_STACK).l,%a0
    movea.l %sp,%a1
1:  move.w  (%a1)+,(%a0)+
    dbf     %d0,1b
    move.l  #BX_CRASH_MAGIC,(BX_CRASH_MAGIC_AT).l
    moveq   #0,%d1
    move.b  (BX_CRASH_PC).l,%d1
    subq.w  #1,%d1
    bsr.w   bx_bomb_draw
    move.l  #BOOT_SAVE_AREA_TOP,(SYSVAR_SAVPTR).l
    move.w  #BX_CRASH_PTERM_WORD,-(%sp)
    clr.l   -(%sp)
    trap    #1
    jmp     (ROM_RESET_ENTRY).l
    .size   bx_crash,.-bx_crash
