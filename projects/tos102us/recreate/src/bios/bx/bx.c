/* THE BX PRODUCT (boot BX1a, BX1b; rulings R-BX1-1, R-BX1-5, R-BX1-6, R-BX1b-1): the rest of the BIOS / XBIOS in the
 * ROM-entry form (R-UD-14, `src/boot/floppy/upper.c`'s), linked at `BX_LAID_AT` by its own rule (`make bx`) and laid over
 * the VDI's text by the harness (`test/bx.py`, `include/bios/bx.h`). Each routine IS its ROM entry, reached through a
 * 6-byte `jmp` laid there (R-P4-2), so the device tables in RAM, the dispatchers and the ROM's own fall-ins reach ours.
 *
 *   $fc2104  Bconin(PRT:): the mixer read and written back with bit 7 clear (port B an input), the strobe raised, GPIP
 *            bit 0 waited out (the ROM's `$fc2124`, BUSY), the strobe dropped, port B read — Giaccess's answer in D0
 *   $fc2150  Bconin(AUX:): the byte at the input ring's head (the ROM's `rs232_ring_get`), then, flow control on and the
 *            ring at or under its low-water mark with the far end held off by us: the hold-off cleared and the far end
 *            resumed — RTS by port A (mode 2: the ROM's `rs232_rts_clear`), or an XON planted and the transmitter primed
 *            if idle (ours, below); the byte answered in D0
 *   $fc21c2  rs232_prime_if_idle: TSR's buffer-empty bit set — the transmitter primed (the ROM's `$fc2836`) under IPL 7
 *
 * THE CONTRACT (R-BX1-6: every register, the megabyte outside the call's dead frames, every ledger, on both shores):
 *   * EVERY REGISTER THE ROM'S AT THE RETURN. D1-D7 and A1-A6 are FIXED (BX_CFLAGS): GCC has D0 and A0 alone, saves
 *     nothing, and `-Wframe-larger-than=0` refuses a spill. What the ROM leaves in a fixed register it leaves through the
 *     ROM's own callees (ring_get's D1 / A1, the strobe's D2, the RTS clear's D1 / A1) or the ROM's own instruction in an
 *     asm idiom (prime's A2, the moveqs into D1 before Giaccess).
 *   * THE FLAGS THE ROM'S: each return's last flag-setting instruction is the ROM's own — AUX:'s `move.w (sp)+,d0` (X
 *     left by the fill's `sub.w` / `add.w`, which C builds as the ROM does, or by the callee's `move.w (sp)+,sr`), prime's
 *     `tst.b` or its `move.w (sp)+,sr`, PRT:'s Giaccess's (a tail jump, as the ROM's `bra.w`).
 *   * CALLS INTO THE ROM ARE `jsr` / `jmp` ABSOLUTE: the product lies over 32 KB above the BIOS text, out of `bsr`'s reach
 *     (R-BX1b-1: the byte aim is the ROM's plus that widening, pinned by `test_bx.py`). Ours calls ours by name.
 */
/* TARGET ONLY (as `upper.c`): off target the file is empty — the host's sweeps compile every source. */
#ifndef RECREATE_HOST_DIFFERENTIAL
#include <stdint.h>

#include "addrs.h"
#include "bios/bx.h"

/* What a call into the ROM's text may leave changed that the compiler could hold: D0 / A0 (its only registers), the
 * flags, memory. The fixed registers it changes are the ROM's leftovers, which the C never holds anything in. */
#define ROM_CALL_CLOBBERS "d0", "a0", "cc", "memory"
/* The MFP's base as the ROM's `lea $fffffa01` leaves it in A2: SIGN-EXTENDED from its short address (the register is
 * held whole), where `MFP_GPIP` spells the 24-bit bus address. */
#define MFP_BASE_REGISTER ((intptr_t)(int16_t)MFP_GPIP)
/* A value held in the register it was given: an empty asm that may change it, so GCC reads that register rather than
 * folding the constant into an absolute address (`upper.c`'s IN_ITS_REGISTER). No instruction. */
#define IN_ITS_REGISTER(variable) __asm__ ("" : "+r"(variable))
/* One exit (`upper.c`'s ONE_EXIT): left to reorder its blocks GCC copies the exit idiom into each arm. */
#define ONE_EXIT __attribute__((optimize("no-reorder-blocks")))

register volatile uint8_t *mfp __asm__("a2");    /* prime's `lea $fffffa01,a2`: left to the caller, as the ROM's */

/* $fc21c2 — rs232_prime_if_idle. Its A2 the MFP's base whatever the arm; the IPL-7 bracket the ROM's own (the flags
 * restored with it). */
void bx_rs232_prime_if_idle(void)
{
    mfp = (volatile uint8_t *)MFP_BASE_REGISTER;
    IN_ITS_REGISTER(mfp);
    if ((int8_t)mfp[BX_MFP_TSR_OFFSET] < 0)
        __asm__ volatile ("move.w %%sr,-(%%sp)\n\t"
                          "ori.w #%c0,%%sr\n\t"
                          "jsr (%c1).l\n\t"
                          "move.w (%%sp)+,%%sr"
                          : : "i"(SR_IPL_MASK), "i"(BX_ROM_RS232_PRIME), "r"(mfp) : "d0", "a0", "memory");
}

/* `$fc2162..$fc2170`: the ring's fill — tail less head, the size added where that is negative — by the ROM's own three
 * instructions in D0's low word: its `sub.w` / `add.w` leave the X the call returns on that path, and its high word is
 * ring_get's (zero), where C would widen to a long. The record's words are memory operands, so GCC addresses them
 * through the register `record` is in (A0) and knows the asm reads them. */
#define IOREC_WORD(record, offset) (*(volatile int16_t *)((record) + (offset)))
#define RING_FILL_OF(record) ({                                                                                           \
    register int16_t fill_ __asm__("d0");                                                                                 \
    __asm__ ("move.w %1,%0\n\t"                                                                                         \
             "sub.w %2,%0\n\t"                                                                                          \
             "bpl.s 1f\n\t"                                                                                             \
             "add.w %3,%0\n"                                                                                             \
             "1:"                                                                                                         \
             : "=d"(fill_)                                                                                                \
             : "m"(IOREC_WORD(record, IOREC_TAIL)), "m"(IOREC_WORD(record, IOREC_HEAD)), "m"(IOREC_WORD(record, IOREC_SIZE)) \
             : "cc");                                                                                                     \
    fill_; })

/* $fc2150 — Bconin(AUX:). The byte waits on the stack across the flow tail as the ROM's (`move.w d0,-(sp)`): D0 is the
 * tail's only data register. */
ONE_EXIT uint32_t bx_xconin_rs232(void)
{
    register volatile uint8_t *record __asm__("a0") = (volatile uint8_t *)IOREC_RS232;
    register uint32_t byte __asm__("d0");

    __asm__ volatile ("jsr (%c2).l\n\t"
                      "move.w %0,-(%%sp)"
                      : "=d"(byte), "+a"(record) : "i"(BX_ROM_RS232_RING_GET) : "cc", "memory");
    if (record[BX_IOREC_FLOW_MODE]) {
        if (RING_FILL_OF(record) <= IOREC_WORD(record, BX_IOREC_LOW_WATER) && record[BX_IOREC_LOCAL_STOPPED]) {
            __asm__ volatile ("clr.b %0" : "=m"(record[BX_IOREC_LOCAL_STOPPED]));
            if (!(record[BX_IOREC_FLOW_MODE] & 1 << BX_FLOW_XON_XOFF_BIT)) {
                __asm__ volatile ("jsr (%c0).l" : : "i"(BX_ROM_RS232_RTS_CLEAR) : "cc", "memory");
            } else {
                record[BX_IOREC_PENDING] = CON_DC1;
                __asm__ volatile ("jbsr bx_rs232_prime_if_idle" : : : ROM_CALL_CLOBBERS);
            }
        }
    }
    __asm__ volatile ("move.w (%%sp)+,%0" : "=d"(byte) : : "cc", "memory");
    return byte;
}

/* $fc2104 — Bconin(PRT:). Giaccess entered below its argument fetch with the ROM's own D1 (`moveq`); the strobe and the
 * BUSY test the ROM's; the last Giaccess a TAIL JUMP, as the ROM's `bra.w`, so its answer and flags are the call's. */
uint32_t bx_xconin_prt(void)
{
    register uint32_t mixer __asm__("d0");

    __asm__ volatile ("moveq #%c1,%%d1\n\t"
                      "jsr (%c2).l\n\t"
                      "andi.b #%c3,%0\n\t"
                      "moveq #%c4,%%d1\n\t"
                      "jsr (%c2).l\n\t"
                      "jsr (%c5).l"
                      : "=d"(mixer)
                      : "i"(PSG_MIXER_REGISTER), "i"(BX_ROM_GIACCESS_BODY), "i"(BX_PSG_MIXER_PORT_B_INPUT),
                        "i"((int8_t)(PSG_MIXER_REGISTER | GIACCESS_WRITE_FLAG)), "i"(BX_ROM_PRINTER_STROBE_HIGH)
                      : "a0", "cc", "memory");
    do
        __asm__ volatile ("jsr (%c1).l" : "=d"(mixer) : "i"(XCOSTAT_PRT) : "a0", "cc", "memory");
    while ((uint16_t)mixer);
    __asm__ volatile ("jsr (%c0).l\n\t"
                      "moveq #%c1,%%d1\n\t"
                      "jmp (%c2).l"
                      : : "i"(BX_ROM_PRINTER_STROBE_LOW), "i"(PSG_PORT_B), "i"(BX_ROM_GIACCESS_BODY) : "memory");
    __builtin_unreachable();
}
#endif
