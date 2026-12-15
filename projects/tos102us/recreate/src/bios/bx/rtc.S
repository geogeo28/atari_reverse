/* rtc.S — the Mega ST's battery clock AS THE ROM'S BYTES, in the BX product (boot BX4a; ruling R-BX4a-4, the user
 * 2026-12-14: "the five RTC routines ship as byte-transcribed .S, with the C kept as a twin (the B4 precedent)"): XBIOS
 * Gettime ($fc0e96) and Settime ($fc0ea4, with the dispatch both share at $fc0eb0), the RP5C15's probe ($fc4c0c), read
 * ($fc4c44, with its digit walk $fc4ce6 and the no-clock tail $fc4cfe) and set ($fc4d02). Byte for byte the ROM's text
 * (`test_bx.py` holds it so): the dispatch's `lea`s name the ROM ENTRIES of the read and the set, where the harness lays
 * the jump to our port, as the ROM's name them. The C twin, `bx.c` under BX_RTC_C_TWIN (`build/bx/twin.elf`), is held to
 * the same rows and priced by nothing.
 *
 * WHERE GAS WILL NOT SPELL THE ROM'S ENCODING, the ROM's words (`.word`), each named on its line: `and #imm,Dn` (GAS
 * assembles `andi`, two cycles less on the oracle) and a zero displacement `0(a1)` (GAS drops it for `(a1)`).
 *
 * WHAT IT LEAVES (the ROM's, every register a surface, R-BX1-6): the probe D0 the pattern's low word, D1 the read-back
 * masked, A0 the chip, the carry clear where a chip latched the pattern and set where none did; the read D0 = D1 the stamp,
 * A1 / A2 the two buffers as the last swap left them, D2 the last digit; the set D0 0, D1 27, D2 the year by four
 * (quotient high, remainder low). */
#include "addrs.h"
#include "bios/bx.h"
#include "bios/rtc.h"
#include "boot/late.h"

#define OP_AND_W_IMM_D1     0xc27c      /* `and.w #imm,d1` */
#define OP_AND_L_IMM_D0     0xc0bc      /* `and.l #imm,d0` */
#define OP_AND_B_IMM_D2     0xc43c      /* `and.b #imm,d2` */
#define OP_MOVE_B_A1_D16_D0 0x1029      /* `move.b d16(a1),d0` */
#define OP_MOVE_B_D1_A1_D16 0x1341      /* `move.b d1,d16(a1)` */
#define SETTIME_DATE_AT     4           /* the DOS date, the argument long's high word at 4(sp)... */
#define SETTIME_TIME_AT     6           /* ...and the time its low */
#define MINUTE_FIELD_MASK   (GEMDOS_TIME_MINUTE_MASK >> GEMDOS_TIME_MINUTE_SHIFT)

    .text
/* $fc0e96 — XBIOS $17 Gettime: A3 the RTC read, A4 the IKBD's, into the dispatch Settime holds. */
    .globl  bx_gettime
    .type   bx_gettime,@function
bx_gettime:
    lea     (ROM_RTC_READ).l,%a3
    lea     (BX_ROM_IKBD_GETTIME).l,%a4
    bra.s   bx_clock_dispatch
    .size   bx_gettime,.-bx_gettime

/* $fc0ea4 — XBIOS $16 Settime(datetime): A3 the RTC set, A4 the IKBD's; then at $fc0eb0 the dispatch: the probe, A4 in
 * A3 where it answered absence (carry set), and `jmp (a3)`, the call's argument still at 4(sp). */
    .globl  bx_settime
    .type   bx_settime,@function
bx_settime:
    lea     (BX_ROM_RTC_SETTIME).l,%a3
    lea     (BX_ROM_IKBD_SETTIME).l,%a4
bx_clock_dispatch:
    bsr.w   bx_rtc_probe
    bcc.s   1f
    movea.l %a4,%a3
1:  jmp     (%a3)
    .size   bx_settime,.-bx_settime

/* $fc4c0c — rtc_probe: the probe mode, the pattern `movep`'d into two registers and read back masked; a chip that latched
 * it is left running (reset, run mode, test cleared) with the carry clear, else the carry set. */
    .globl  bx_rtc_probe
    .type   bx_rtc_probe,@function
bx_rtc_probe:
    movea.w #RTC_BASE_SHORT,%a0
    move.b  #RTC_MODE_PROBE,RTC_MODE(%a0)
    move.w  #RTC_PROBE_PATTERN,%d0
    movep.w %d0,RTC_PROBE_HIGH(%a0)
    movep.w RTC_PROBE_HIGH(%a0),%d1
    .word   OP_AND_W_IMM_D1,RTC_PROBE_MASK      /* and.w #RTC_PROBE_MASK,d1 */
    cmp.w   %d0,%d1
    bne.s   1f
    move.b  #RTC_RESET_VALUE,RTC_RESET(%a0)
    move.b  #RTC_MODE_RUN,RTC_MODE(%a0)
    move.b  #0,RTC_TEST(%a0)
    rts
1:  ori.b   #BX_CCR_CARRY,%ccr
    rts
    .size   bx_rtc_probe,.-bx_rtc_probe

/* Two BCD digits of the buffer A1 names as a number in D0: the tens times ten, the units ADDED. */
.macro  TWO_DIGITS at
    moveq   #0,%d0
    .if \at
    move.b  \at(%a1),%d0
    .else
    .word   OP_MOVE_B_A1_D16_D0,0               /* move.b 0(a1),d0 */
    .endif
    mulu.w  #RTC_BCD_TENS,%d0
    add.b   \at+1(%a1),%d0
.endm

/* $fc4c44 — rtc_gettime: the chip read into the two buffers until two readings agree digit for digit, then the DOS time
 * low and the date high in D0 and D1 — each field ADDED (`add.w`), not or-ed. No chip: -1 ($fc4cfe). */
    .globl  bx_rtc_gettime
    .type   bx_rtc_gettime,@function
bx_rtc_gettime:
    bsr.s   bx_rtc_probe
    bcs.w   bx_rtc_no_clock
    lea     (RTC_BUFFER_A).l,%a1
    lea     (RTC_BUFFER_B).l,%a2
    bsr.w   bx_rtc_digits
1:  exg     %a1,%a2
    bsr.w   bx_rtc_digits
    moveq   #RTC_DIGITS-1,%d0
2:  move.b  0(%a1,%d0.w),%d1
    cmp.b   0(%a2,%d0.w),%d1
    bne.s   1b
    dbf     %d0,2b
    TWO_DIGITS RTC_SECOND_AT
    asr.w   #1,%d0                              /* the DOS time counts two-second units */
    move.w  %d0,%d1
    TWO_DIGITS RTC_MINUTE_AT
    asl.w   #GEMDOS_TIME_MINUTE_SHIFT,%d0
    add.w   %d0,%d1
    TWO_DIGITS RTC_HOUR_AT
    asl.w   #BX_SHIFT_IMMEDIATE_MAX,%d0
    asl.w   #GEMDOS_TIME_HOUR_SHIFT-BX_SHIFT_IMMEDIATE_MAX,%d0
    add.w   %d0,%d1
    swap    %d1
    TWO_DIGITS RTC_DAY_AT
    move.w  %d0,%d1
    TWO_DIGITS RTC_MONTH_AT
    asl.w   #GEMDOS_DATE_MONTH_SHIFT,%d0
    add.w   %d0,%d1
    TWO_DIGITS RTC_YEAR_AT
    asl.w   #BX_SHIFT_IMMEDIATE_MAX,%d0
    asl.w   #GEMDOS_DATE_YEAR_SHIFT-BX_SHIFT_IMMEDIATE_MAX,%d0
    add.w   %d0,%d1
    swap    %d1
    move.l  %d1,%d0
    rts
    .size   bx_rtc_gettime,.-bx_rtc_gettime

/* $fc4ce6 — the chip's thirteen digits (A0 the chip) into the buffer A1 names, highest register first: registers 1, 3
 * ... 25 to buffer[12] ... [0], each its low four bits (D2 the last). $fc4cfe past it: the read's -1, no chip. */
    .globl  bx_rtc_digits
    .type   bx_rtc_digits,@function
bx_rtc_digits:
    moveq   #RTC_DIGITS-1,%d0
    moveq   #RTC_FIRST_DIGIT,%d1
1:  move.b  0(%a0,%d1.w),%d2
    .word   OP_AND_B_IMM_D2,RTC_DIGIT_MASK      /* and.b #RTC_DIGIT_MASK,d2 */
    move.b  %d2,0(%a1,%d0.w)
    addq.w  #RTC_REGISTER_STEP,%d1
    dbf     %d0,1b
    rts
bx_rtc_no_clock:
    moveq   #-1,%d0
    rts
    .size   bx_rtc_digits,.-bx_rtc_digits

/* One DOS field in `reg` split into two BCD digits at `at` in the buffer A1 names: the quotient by ten, then the
 * remainder `divu.w` leaves in the high word. */
.macro  SPLIT_DIGITS reg, at
    divu.w  #RTC_BCD_TENS,\reg
    .if \at
    move.b  \reg,\at(%a1)
    .else
    .word   OP_MOVE_B_D1_A1_D16,0               /* move.b d1,0(a1): the year's, the one field at 0 */
    .endif
    swap    \reg
    move.b  \reg,\at+1(%a1)
.endm

/* $fc4d02 — rtc_settime(datetime): the DOS time and date split into the buffer's thirteen digits (the weekday cleared),
 * the divider reset, the 24-hour clock and the leap count (the year modulo four) set in bank 1, then the digits written
 * to registers 1 ... 25. 0; no chip: -1. */
    .globl  bx_rtc_settime
    .type   bx_rtc_settime,@function
bx_rtc_settime:
    bsr.w   bx_rtc_probe
    bcs.w   2f
    lea     (RTC_BUFFER_A).l,%a1
    move.w  SETTIME_TIME_AT(%sp),%d1
    move.w  %d1,%d0
    .word   OP_AND_L_IMM_D0                     /* and.l #GEMDOS_TIME_SECOND_MASK,d0 */
    .long   GEMDOS_TIME_SECOND_MASK
    add.w   %d0,%d0                             /* two-second units back to seconds */
    SPLIT_DIGITS %d0, RTC_SECOND_AT
    move.w  %d1,%d0
    lsr.w   #GEMDOS_TIME_MINUTE_SHIFT,%d0
    .word   OP_AND_L_IMM_D0                     /* and.l #MINUTE_FIELD_MASK,d0 */
    .long   MINUTE_FIELD_MASK
    SPLIT_DIGITS %d0, RTC_MINUTE_AT
    lsr.w   #BX_SHIFT_IMMEDIATE_MAX,%d1
    lsr.w   #GEMDOS_TIME_HOUR_SHIFT-BX_SHIFT_IMMEDIATE_MAX,%d1
    ext.l   %d1
    SPLIT_DIGITS %d1, RTC_HOUR_AT
    move.w  SETTIME_DATE_AT(%sp),%d1
    move.w  %d1,%d0
    .word   OP_AND_L_IMM_D0                     /* and.l #GEMDOS_DATE_DAY_MASK,d0 */
    .long   GEMDOS_DATE_DAY_MASK
    SPLIT_DIGITS %d0, RTC_DAY_AT
    move.w  %d1,%d0
    lsr.w   #GEMDOS_DATE_MONTH_SHIFT,%d0
    .word   OP_AND_L_IMM_D0                     /* and.l #GEMDOS_DATE_MONTH_MASK,d0 */
    .long   GEMDOS_DATE_MONTH_MASK
    SPLIT_DIGITS %d0, RTC_MONTH_AT
    lsr.w   #GEMDOS_DATE_YEAR_SHIFT-BX_SHIFT_IMMEDIATE_MAX,%d1
    lsr.w   #BX_SHIFT_IMMEDIATE_MAX,%d1
    ext.l   %d1
    move.l  %d1,%d2
    SPLIT_DIGITS %d1, RTC_YEAR_AT
    divu.w  #RTC_LEAP_CYCLE,%d2
    swap    %d2                                 /* the year's remainder by four, low */
    clr.b   RTC_WEEKDAY_AT(%a1)
    move.b  #RTC_DIVIDER_RESET_VALUE,RTC_DIVIDER_RESET(%a0)
    move.b  #RTC_MODE_PROBE,RTC_MODE(%a0)       /* bank 1 */
    move.b  #RTC_HOUR_MODE_24,RTC_HOUR_MODE(%a0)
    move.b  %d2,RTC_LEAP_YEAR(%a0)
    move.b  #RTC_MODE_RUN,RTC_MODE(%a0)         /* bank 0 */
    moveq   #RTC_DIGITS-1,%d0
    moveq   #RTC_FIRST_DIGIT,%d1
1:  move.b  0(%a1,%d0.w),0(%a0,%d1.w)
    addq.w  #RTC_REGISTER_STEP,%d1
    dbf     %d0,1b
    moveq   #0,%d0
    rts
2:  moveq   #-1,%d0
    rts
    .size   bx_rtc_settime,.-bx_rtc_settime

/* ---- BX4b: the plain ST's clock, the 6301's (ruling R-BX4b-5, the user 2026-12-14: the ROM's bytes, its C twin under
 * BX_RTC_C_TWIN) — `[$fc1f08, $fc2004)` in the ROM's own order, so every call between them keeps its form: the clock
 * packet's handler (KBDVECS' clockvec), the IKBD's Gettime and Settime, Settime's BCD put and the handler's BCD get. The
 * four sends to the 6301 reach the ROM's ACIA routines OUT of a `bsr.w`'s reach from the span: each a `jsr` abs.l, +2 B
 * (R-BX1b-1's widening); GAS re-measures the branches the widening moves. Every RAM operand the ROM's own, `d16(a5)` on
 * A5 = 0 (the dispatcher's, isr_acia's own `lea 0,a5`) or abs.l where the ROM spells it so. */
#define OP_AND_W_IMM_D0     0xc07c      /* `and.w #imm,d0` */
#define BCD_TENS_SHIFT      4           /* the tens digit's place in a BCD byte */
#define BCD_UNITS_MASK      0x0f
#define BCD_TENS_MASK       0xf0
#define BCD_RADIX           10
#define SECOND_FIELD_MASK   GEMDOS_TIME_SECOND_MASK
#define HOUR_FIELD_MASK     0x1f
#define DAY_FIELD_MASK      GEMDOS_DATE_DAY_MASK
#define MONTH_FIELD_MASK    GEMDOS_DATE_MONTH_MASK
#define SETTIME_ARGUMENT_AT 4           /* the DOS date and time, one long at 4(sp) */

/* $fc1f08 — clockvec: the $fc packet's six BCD bytes at $e47 (year, month, day, hour, minute, second) made the DOS stamp
 * at $e50 — each field ADDED into the stamp's low byte (`add.b`) after the shift past it, the year less 80 (1980's two
 * digits: one before 1980 wraps), the seconds halved — and the wait at $e92 released. */
    .globl  bx_ikbd_clock_packet
    .type   bx_ikbd_clock_packet,@function
bx_ikbd_clock_packet:
    lea     (0).l,%a5
    lea     IKBD_CLOCK_PACKET(%a5),%a0
    bsr.w   bx_ikbd_bcd_get
    subi.b  #BX_IKBD_CLOCK_YEAR_BASE,%d0
    move.b  %d0,%d2
    asl.l   #BX_IKBD_PAST_MONTH,%d2
    bsr.w   bx_ikbd_bcd_get
    add.b   %d0,%d2
    asl.l   #BX_IKBD_PAST_DAY,%d2
    bsr.w   bx_ikbd_bcd_get
    add.b   %d0,%d2
    asl.l   #BX_IKBD_PAST_HOUR,%d2
    bsr.w   bx_ikbd_bcd_get
    add.b   %d0,%d2
    asl.l   #BX_IKBD_PAST_MINUTE,%d2
    bsr.w   bx_ikbd_bcd_get
    add.b   %d0,%d2
    asl.l   #BX_IKBD_PAST_SECOND,%d2
    bsr.w   bx_ikbd_bcd_get
    lsr.b   #1,%d0
    add.b   %d0,%d2
    move.l  %d2,BX_IKBD_CLOCK_STAMP(%a5)
    move.b  #0,BX_IKBD_CLOCK_WAITING(%a5)
    rts
    .size   bx_ikbd_clock_packet,.-bx_ikbd_clock_packet

/* $fc1f52 — the IKBD's Gettime: the wait set, the 6301 asked for its clock, the wait spun until the packet's handler
 * releases it, the stamp it left in D0. */
    .globl  bx_ikbd_gettime
    .type   bx_ikbd_gettime,@function
bx_ikbd_gettime:
    move.b  #BX_IKBD_CLOCK_WAIT,BX_IKBD_CLOCK_WAITING(%a5)
    move.b  #BX_IKBD_ASK_CLOCK,%d1
    jsr     (BX_ROM_IKBD_SEND).l
1:  tst.b   BX_IKBD_CLOCK_WAITING(%a5)
    bne.s   1b
    move.l  BX_IKBD_CLOCK_STAMP(%a5),%d0
    rts
    .size   bx_ikbd_gettime,.-bx_ikbd_gettime

/* $fc1f6c — the IKBD's Settime(datetime): the argument kept at $e54, its six fields BCD from $e5d down to $e58 (the
 * seconds doubled), $80 ADDED to the year's BCD (a ROM bug kept: a year past 2019 is no BCD), then the set command, the
 * six bytes and the interrogate command sent. */
    .globl  bx_ikbd_settime
    .type   bx_ikbd_settime,@function
bx_ikbd_settime:
    move.l  SETTIME_ARGUMENT_AT(%sp),BX_IKBD_CLOCK_SET_ARG(%a5)
    lea     (BX_IKBD_CLOCK_SET_END).l,%a0
    move.l  BX_IKBD_CLOCK_SET_ARG(%a5),%d2
    move.b  %d2,%d0
    andi.b  #SECOND_FIELD_MASK,%d0
    asl.b   #1,%d0
    bsr.s   bx_ikbd_bcd_put
    lsr.l   #BX_IKBD_PAST_SECOND,%d2
    move.b  %d2,%d0
    andi.b  #MINUTE_FIELD_MASK,%d0
    bsr.s   bx_ikbd_bcd_put
    lsr.l   #BX_IKBD_PAST_MINUTE,%d2
    move.b  %d2,%d0
    andi.b  #HOUR_FIELD_MASK,%d0
    bsr.s   bx_ikbd_bcd_put
    lsr.l   #BX_IKBD_PAST_HOUR,%d2
    move.b  %d2,%d0
    andi.b  #DAY_FIELD_MASK,%d0
    bsr.s   bx_ikbd_bcd_put
    lsr.l   #BX_IKBD_PAST_DAY,%d2
    move.b  %d2,%d0
    andi.b  #MONTH_FIELD_MASK,%d0
    bsr.s   bx_ikbd_bcd_put
    lsr.l   #BX_IKBD_PAST_MONTH,%d2
    move.b  %d2,%d0
    andi.b  #BX_IKBD_YEAR_FIELD_MASK,%d0
    bsr.s   bx_ikbd_bcd_put
    addi.b  #BX_IKBD_CLOCK_YEAR_FLAG,(%a0)
    move.b  #BX_IKBD_SET_CLOCK,%d1
    jsr     (BX_ROM_IKBD_SEND).l
    moveq   #BX_IKBD_SET_PACKET_LAST,%d3
    lea     (BX_IKBD_CLOCK_SET_PACKET).l,%a2
    jsr     (BX_ROM_IKBD_SEND_MANY).l
    move.b  #BX_IKBD_ASK_CLOCK,%d1
    jsr     (BX_ROM_IKBD_SEND).l
    rts
    .size   bx_ikbd_settime,.-bx_ikbd_settime

/* $fc1fda — Settime's BCD put: D0's byte as two BCD digits stored at -(a0) — the ROM's `divs.w #10` quotient the tens,
 * its remainder the units. */
    .type   bx_ikbd_bcd_put,@function
bx_ikbd_bcd_put:
    moveq   #0,%d1
    move.b  %d0,%d1
    divs.w  #BCD_RADIX,%d1
    asl.w   #BCD_TENS_SHIFT,%d1
    move.w  %d1,%d0
    swap    %d1
    add.w   %d1,%d0
    move.b  %d0,-(%a0)
    rts
    .size   bx_ikbd_bcd_put,.-bx_ikbd_bcd_put

/* $fc1fee — clockvec's BCD get: the byte at (a0)+ as a number in D0's word, the tens times ten (`mulu.w`, D1) plus the
 * units. */
    .type   bx_ikbd_bcd_get,@function
bx_ikbd_bcd_get:
    move.b  (%a0)+,%d0
    move.b  %d0,%d1
    .word   OP_AND_W_IMM_D0,BCD_UNITS_MASK      /* and.w #BCD_UNITS_MASK,d0 */
    .word   OP_AND_W_IMM_D1,BCD_TENS_MASK       /* and.w #BCD_TENS_MASK,d1 */
    asr.w   #BCD_TENS_SHIFT,%d1
    mulu.w  #BCD_RADIX,%d1
    add.w   %d1,%d0
    rts
    .size   bx_ikbd_bcd_get,.-bx_ikbd_bcd_get
