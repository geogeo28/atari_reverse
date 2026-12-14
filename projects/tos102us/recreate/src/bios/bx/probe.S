/* probe.S — the blitter probe ($fc0f1a..$fc0f44) AS THE ROM'S BYTES, in the BX product (boot BX2; ruling R-BX-3, the user
 * 2026-12-11: "ROM-bytes `.S` + C twins for ... the blitter probe"). Byte for byte the ROM's but for one longword: the
 * handler address the probe plants in vector 2, which is its OWN tail — ours here (`bx_blitter_probe_faulted`), the ROM's
 * `$fc0f3a` there (`test_bx.py` holds the rest to the ROM's text).
 *
 * WHY IT IS ASSEMBLY: it is an exception catcher. Vector 2 is pointed at the tail, the blitter's first register touched;
 * where no device answers, the bus error lands on the tail with a fourteen-byte frame on the stack, which the tail drops
 * by reloading SP from A2 — a C body has no way to say "the stack pointer as I entered, whatever was pushed since". The
 * SR saved in D1 is restored whole (IPL 7 across the touch, so no interrupt sees vector 2 borrowed).
 *
 * WHAT IT LEAVES (the ROM's, every register a surface: Blitmode's and the boot's callers read none but D0): D0 2 where the
 * touch did not fault, else its low word 0 (`move.w #0`: the high word the caller's); D1 the entry SR; A0 0; A1 vector 2's
 * own handler, put back; A2 the stack pointer at entry (the caller's return on top).
 */
#include "addrs.h"
#include "bios/bx.h"

#define VECTOR_BUS_ERROR 8              /* vector 2's longword, off A0 = 0 */

    .text
    .globl  bx_blitter_probe
    .type   bx_blitter_probe,@function
bx_blitter_probe:                       /* the `jmp` at $fc0f1a */
    move.w  %sr,%d1
    move.w  #0,%d0
    suba.l  %a0,%a0
    movea.l %sp,%a2
    ori.w   #SR_IPL_MASK,%sr
    movea.l VECTOR_BUS_ERROR(%a0),%a1
    move.l  #bx_blitter_probe_faulted,VECTOR_BUS_ERROR(%a0)
    .globl  bx_blitter_probe_touch
bx_blitter_probe_touch:                 /* the access that faults where there is no blitter */
    tst.w   BX_BLITTER_REGISTERS_SHORT(%a0)
    moveq   #BX_BLITTER_PRESENT,%d0
    .globl  bx_blitter_probe_faulted
bx_blitter_probe_faulted:               /* ...and where vector 2 leads meanwhile: D0 as the touch left it */
    move.l  %a1,VECTOR_BUS_ERROR(%a0)
    move.w  %d1,%sr
    movea.l %a2,%sp
    rts
    .size   bx_blitter_probe,.-bx_blitter_probe
