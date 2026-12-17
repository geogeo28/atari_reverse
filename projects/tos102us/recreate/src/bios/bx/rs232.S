/* rs232.S — the five RS-232 interrupt handlers AS THE ROM'S BYTES, in the BX product (boot BX6; ruling R-BX-3, the user
 * 2026-12-11: "ROM-bytes `.S` + C twins for the five RS-232 handlers"): the MFP's receive buffer full ($fc26f6), transmit
 * buffer empty ($fc2794), CTS ($fc27ae), receive error ($fc27fa) and transmit error ($fc281c), each entered through its
 * vector (B3's: `$130`, `$128`, `$108`, `$12c`, `$124`) at the jump the harness lays on its ROM entry. Byte for byte the
 * ROM's text (`test_bx.py` holds it so) BUT EACH CALL: the ROM's `bsr` to the RS-232 text past the five (the wrap, the
 * ring put, RTS set, the transmitter prime) cannot reach it from here, so each is a `jsr` abs.l to that ROM entry (the
 * BX4b precedent, the IKBD send's). The C twin, `bx.c` under BX_RS232_C_TWIN (`build/bx/twin.elf`), is held to the same
 * rows and priced by nothing.
 *
 * The CTS handler's `btst #2,0(a2)` keeps the ROM's zero displacement by its explicit word size (`(0:w,%a2)`): written
 * `0(%a2)`, GAS drops it for `(a2)`.
 *
 * WHAT THEY LEAVE: every register the caller's — each `movem` / `rte` restores what it touches; the ring, the IOREC's
 * flow bytes and the MFP's in-service bit are the surfaces. */
#include "addrs.h"
#include "bios/bx.h"
#include "boot/head.h"

#define HANDLER_REGISTERS    %d0-%d1/%a0-%a2

    .text
/* $fc26f6 — receive buffer full: RSR kept, the byte read. Under XON/XOFF an XOFF marks the REMOTE stopped (our sending
 * held), an XON resumes it (and primes the transmitter if TSR is empty); any other byte, under any mode, goes into
 * the ring unless it is full, and past the high water (the fill, the size added when the tail has wrapped under the head)
 * the far end is held off once: RTS set under RTS/CTS, else an XOFF made pending and primed if TSR is empty. */
    .globl  bx_rs232_receive
    .type   bx_rs232_receive,@function
bx_rs232_receive:
    movem.l HANDLER_REGISTERS,-(%sp)
    lea     (IOREC_RS232).l,%a0
    lea     (ON_THE_BUS(MFP_GPIP)).l,%a2
    move.b  BX_MFP_RSR_OFFSET(%a2),BX_IOREC_RSR_KEPT(%a0)
    move.b  BX_MFP_UDR_OFFSET(%a2),%d0
    btst    #BX_FLOW_XON_XOFF_BIT,BX_IOREC_FLOW_MODE(%a0)
    beq.s   2f
    cmp.b   #CON_DC3,%d0
    bne.s   1f
    move.b  #BX_IOREC_FLAG_SET,BX_IOREC_REMOTE_STOPPED(%a0)
    bra.s   9f
1:  cmp.b   #CON_DC1,%d0
    bne.s   2f
    clr.b   BX_IOREC_REMOTE_STOPPED(%a0)
    bra.s   8f
2:  move.w  IOREC_TAIL(%a0),%d1
    jsr     (BX_ROM_RS232_WRAP).l
    cmp.w   IOREC_HEAD(%a0),%d1
    beq.s   9f
    jsr     (BX_ROM_RS232_RING_PUT).l
    tst.b   BX_IOREC_FLOW_MODE(%a0)
    beq.s   9f
    move.w  IOREC_TAIL(%a0),%d0
    sub.w   IOREC_HEAD(%a0),%d0
    bpl.s   3f
    add.w   IOREC_SIZE(%a0),%d0
3:  cmp.w   BX_IOREC_HIGH_WATER(%a0),%d0
    blt.s   9f
    tst.b   BX_IOREC_LOCAL_STOPPED(%a0)
    bne.s   9f
    move.b  #BX_IOREC_FLAG_SET,BX_IOREC_LOCAL_STOPPED(%a0)
    btst    #BX_FLOW_XON_XOFF_BIT,BX_IOREC_FLOW_MODE(%a0)
    bne.s   4f
    jsr     (BX_ROM_RS232_RTS_SET).l
    bra.s   9f
4:  move.b  #CON_DC3,BX_IOREC_PENDING(%a0)
8:  tst.b   BX_MFP_TSR_OFFSET(%a2)
    bpl.s   9f
    jsr     (BX_ROM_RS232_PRIME).l
9:  bclr    #BX_ISRA_RECEIVE_BIT,BX_MFP_ISRA_OFFSET(%a2)
    movem.l (%sp)+,HANDLER_REGISTERS
    rte
    .size   bx_rs232_receive,.-bx_rs232_receive

/* $fc2794 — transmit buffer empty: the transmitter primed (the pending XON/XOFF, else a ring byte, unless the far end is
 * stopped). */
    .globl  bx_rs232_transmit
    .type   bx_rs232_transmit,@function
bx_rs232_transmit:
    movem.l HANDLER_REGISTERS,-(%sp)
    lea     (ON_THE_BUS(MFP_GPIP)).l,%a2
    jsr     (BX_ROM_RS232_PRIME).l
    bclr    #BX_ISRA_TRANSMIT_BIT,BX_MFP_ISRA_OFFSET(%a2)
    movem.l (%sp)+,HANDLER_REGISTERS
    rte
    .size   bx_rs232_transmit,.-bx_rs232_transmit

/* $fc27ae — CTS, GPIP 2: under RTS/CTS, the line high marks the REMOTE stopped, the edge turned to falling; the
 * line low resumes it, the edge turned to rising, and the transmitter is primed if TSR is empty. */
    .globl  bx_rs232_cts
    .type   bx_rs232_cts,@function
bx_rs232_cts:
    movem.l HANDLER_REGISTERS,-(%sp)
    lea     (IOREC_RS232).l,%a0
    lea     (ON_THE_BUS(MFP_GPIP)).l,%a2
    btst    #BX_FLOW_RTS_CTS_BIT,BX_IOREC_FLOW_MODE(%a0)
    beq.s   2f
    btst    #BX_MFP_GPIP_CTS_BIT,(BX_MFP_GPIP_OFFSET:w,%a2)
    bne.s   1f
    clr.b   BX_IOREC_REMOTE_STOPPED(%a0)
    bset    #BX_MFP_GPIP_CTS_BIT,BX_MFP_AER_OFFSET(%a2)
    tst.b   BX_MFP_TSR_OFFSET(%a2)
    bpl.s   2f
    jsr     (BX_ROM_RS232_PRIME).l
    bra.s   2f
1:  move.b  #BX_IOREC_FLAG_SET,BX_IOREC_REMOTE_STOPPED(%a0)
    bclr    #BX_MFP_GPIP_CTS_BIT,BX_MFP_AER_OFFSET(%a2)
2:  bclr    #BX_ISRB_CTS_BIT,BX_MFP_ISRB_OFFSET(%a2)
    movem.l (%sp)+,HANDLER_REGISTERS
    rte
    .size   bx_rs232_cts,.-bx_rs232_cts

/* $fc27fa — receive error: RSR kept at +28, UDR read and dropped. */
    .globl  bx_rs232_receive_error
    .type   bx_rs232_receive_error,@function
bx_rs232_receive_error:
    movem.l %d0/%a0,-(%sp)
    lea     (ON_THE_BUS(MFP_GPIP)).l,%a0
    move.b  BX_MFP_RSR_OFFSET(%a0),(IOREC_RS232 + BX_IOREC_RSR_KEPT).l
    move.b  BX_MFP_UDR_OFFSET(%a0),%d0
    bclr    #BX_ISRA_RECEIVE_ERROR_BIT,BX_MFP_ISRA_OFFSET(%a0)
    movem.l (%sp)+,%d0/%a0
    rte
    .size   bx_rs232_receive_error,.-bx_rs232_receive_error

/* $fc281c — transmit error: TSR kept at +29. */
    .globl  bx_rs232_transmit_error
    .type   bx_rs232_transmit_error,@function
bx_rs232_transmit_error:
    move.l  %a0,-(%sp)
    lea     (ON_THE_BUS(MFP_GPIP)).l,%a0
    move.b  BX_MFP_TSR_OFFSET(%a0),(IOREC_RS232 + BX_IOREC_TSR_KEPT).l
    bclr    #BX_ISRA_TRANSMIT_ERROR_BIT,BX_MFP_ISRA_OFFSET(%a0)
    movea.l (%sp)+,%a0
    rte
    .size   bx_rs232_transmit_error,.-bx_rs232_transmit_error
