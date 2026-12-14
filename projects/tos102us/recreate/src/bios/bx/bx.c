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
#include "boot/display.h"
#include "vdi/font.h"
#include "vdi/linea.h"
#include "xbios/blitmode.h"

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

/* ---- BX2: XBIOS Blitmode ($fc0ef6) and the Line-A's body vectors ------------------------------------------------------
 * Blitmode's own registers, which its ROM leaves to the caller: D4 the probe's answer, D5 the mode bits a set may give
 * (all but bit 0 without a blitter), D3 the mode before the call. Fixed (BX_CFLAGS), so GCC holds nothing else in them. */
register uint16_t probe_answer __asm__("d4");
register uint16_t settable_modes __asm__("d5");
register uint16_t previous_mode __asm__("d3");
register volatile uint32_t *body_vector __asm__("a1");   /* the fill's A1: left past the tenth vector, as the ROM's */

/* `blit_mode_get`'s image on target: the machine's own memory, a symbol the link rule puts at 0 (`--defsym`) — a literal
 * null would be a null dereference to GCC, which ends the function there with a `trap #7` (`staged_call.h`'s
 * target_image note), where the symbol keeps the ROM's absolute `move.w $2a44,d0`. */
extern const uint8_t bx_memory[] __attribute__((aligned(2)));
#define RAM_LONG(address) (*(volatile uint32_t *)(address))
#define RAM_WORD(address) (*(volatile uint16_t *)(address))
#define RAM_BYTE(address) (*(volatile uint8_t *)(address))
#define BODY_VECTOR_DBF_COUNT (LINEA_VECTOR_COUNT - 1)  /* `moveq #9,d0` + `dbf`: ten passes */

/* $fc4e06 — blit_mode_get. */
uint16_t bx_blit_mode_get(void)
{
    return blit_mode_get(bx_memory);
}

/* $fc4dde — the mode in D0 kept, and the ten body vectors filled from the set it names (bit 0: the blitter's, else the
 * CPU's), each set read through its pointer in RAM. THE COPY IS THE ROM'S TWO INSTRUCTIONS under its `dbf` (GCC builds
 * no `dbf`: a count and a compare; the R-P4c-2 fill idiom), so D0 leaves as the counter run out, A0 / A1 past the sets. */
void bx_blit_mode_set(void)
{
    register uint16_t mode __asm__("d0");
    register const volatile uint32_t *set __asm__("a0");

    __asm__ volatile ("" : "=d"(mode));
    RAM_WORD(LINEA_BLIT_MODE) = mode;
    set = (const volatile uint32_t *)RAM_LONG(LINEA_CPU_SET_PTR);
    if (mode & LINEA_BLIT_MODE_BLITTER_MASK)
        set = (const volatile uint32_t *)RAM_LONG(LINEA_BLITTER_SET_PTR);
    body_vector = (volatile uint32_t *)LINEA_VECTORS;
    __asm__ volatile ("moveq #%c2,%%d0\n"
                      "1:\tmove.l (%0)+,(%1)+\n\t"
                      "dbf %%d0,1b"
                      : "+a"(set), "+a"(body_vector) : "i"(BODY_VECTOR_DBF_COUNT) : "d0", "memory");
}

/* $fca99e — the two sets named, then the mode set's fill with the caller's D0 (the boot's: the probe's answer). */
void bx_linea_set_body_vectors(void)
{
    RAM_LONG(LINEA_CPU_SET_PTR) = LINEA_CPU_SET;
    RAM_LONG(LINEA_BLITTER_SET_PTR) = LINEA_BLITTER_SET;
    __asm__ volatile ("jra bx_blit_mode_set" : : : "memory");
    __builtin_unreachable();
}

/* $fc0ef6 — XBIOS $40 Blitmode(mode): the old mode answered; a non-negative mode set, bit 0 kept only where the probe
 * found a blitter and bit 1 that answer's own. The mode is the word at 4(sp) — the high word of the long C sees there,
 * read into D0's low word alone as the ROM's `move.w`, whose own N the query's `bmi` takes (a query leaves D0's high word
 * what the probe left; a C test would add a `tst.w`).
 * Each of D3-D5 is said once and read from its register (IN_ITS_REGISTER): left to CSE, GCC keeps a copy of the probe's
 * answer in A0 and fails to `or` it as a word. */
uint16_t bx_blitmode(int32_t mode_word_above)
{
    register uint16_t value __asm__("d0");

    __asm__ volatile ("bsr.w bx_blitter_probe" : "=d"(value) : : "a0", "cc", "memory");
    probe_answer = value;
    settable_modes = value;
    IN_ITS_REGISTER(probe_answer);
    settable_modes = settable_modes >> 1 | (uint16_t)~LINEA_BLIT_MODE_BLITTER_MASK;
    IN_ITS_REGISTER(settable_modes);
    value = bx_blit_mode_get();
    previous_mode = value;
    IN_ITS_REGISTER(previous_mode);
    __asm__ goto ("move.w %[mode],%%d0\n\t"
                  "bmi.s %l[query]"
                  : : [mode] "m"(*(const int16_t *)&mode_word_above) : "d0", "cc" : query);
    __asm__ volatile ("" : "=d"(value));                /* D0 as the `move.w` left it (asm goto takes no output here) */
    value = (value & settable_modes) | probe_answer;
    __asm__ volatile ("jbsr bx_blit_mode_set" : "+d"(value) : : "a0", "cc", "memory");
query:
    return previous_mode;
}

/* ---- BX3: the console re-initialised for sshiftmd's resolution --------------------------------------------------------
 * XBIOS Setscreen's resolution arm (`$fc0ab8`: sshiftmd stored, Vsync, `$ff8260` written, vblsem held at 0 across this
 * call) and the boot's B5 end here; both are the ROM's, and reach ours through the `jmp` laid at `$fca914`. */

/* $fca9de — the cell geometry of each mode, a row of four words read through `lea (pc,d0.w)` (the ROM's table, carried
 * with the code that indexes it). */
static const uint16_t console_cells[][BX_CONSOLE_CELL_WORDS] = {
    {4, 160, 200, 320},                 /* ST low: four planes, 160 bytes a line, 200 lines of 320 pixels */
    {2, 160, 200, 640},                 /* ST medium */
    {1, 80, 400, 640},                  /* ST high */
};
enum { CELL_PLANES, CELL_LINE_BYTES, CELL_HEIGHT, CELL_WIDTH };

/* $fca9b8 — the mode in D0: the console's planes and bytes a line, the Line-A's bytes a line and screen size. The row is
 * the ROM's `lsl.w #3,d0` and a PC-relative `lea` of the table with the index added as a word (GCC zero-extends the index
 * to a long and adds an absolute address: 14 bytes; the ROM's `lea table(pc,d0.w)` needs the table within a byte's reach,
 * which a separate section cannot promise: 8 bytes for the ROM's 6). */
void bx_console_cells(void)
{
    register uint16_t mode __asm__("d0");
    register const uint16_t *row __asm__("a0");

    __asm__ volatile ("" : "=d"(mode));
    __asm__ ("lsl.w #3,%1\n\t"
             "lea %c2(%%pc),%0\n\t"
             "adda.w %1,%0"
             : "=&a"(row), "+d"(mode) : "i"(console_cells));
    RAM_WORD(CON_PLANES) = row[CELL_PLANES];
    RAM_WORD(CON_LINE_BYTES) = row[CELL_LINE_BYTES];
    RAM_WORD(LINEA_BYTES_LIN) = row[CELL_LINE_BYTES];
    RAM_WORD(LINEA_V_REZ_VT) = row[CELL_HEIGHT];
    RAM_WORD(LINEA_V_REZ_HZ) = row[CELL_WIDTH];
}

/* $fca914 — console_reinit: the mode (3 taken as high) sets the cells and the font (8x16 on high, else 8x8, read by the
 * ROM's `$fc4a48`); the console's colours, cursor and blink reset, the next character to the normal state; then the
 * screen cleared by v_clrwk, a tail jump as the ROM's `bra.w`. The mode is SAVED ON THE STACK across the cells call, the
 * ROM's own `move.w d0,-(sp)` / `move.w (sp)+,d0` (GCC has no callee-saved register to keep it in: D1-D7 are fixed). */
ONE_EXIT void bx_console_reinit(void)
{
    register uint16_t mode __asm__("d0");
    register uint32_t font __asm__("a0");

    mode = RAM_BYTE(SYSVAR_SSHIFTMD);
    mode &= GETREZ_MODE_MASK;           /* a WORD: the cells call indexes by the whole of it */
    if (mode == SHIFTER_MODE_RESERVED)
        mode = SHIFTER_MODE_HIGH;
    __asm__ volatile ("move.w %0,-(%%sp)\n\t"
                      "bsr.w bx_console_cells\n\t"
                      "move.w (%%sp)+,%0"
                      : "+d"(mode) : : "a0", "cc", "memory");
    font = mode == SHIFTER_MODE_HIGH ? FONT_ROM_8X16 : FONT_ROM_8X8;
    __asm__ volatile ("jsr (%c1).l" : "+a"(font) : "i"(BX_ROM_FONT_SETUP) : "d0", "cc", "memory");
    RAM_WORD(CON_COLOUR_BACKGROUND) = 0;
    RAM_WORD(CON_CURSOR_COLUMN) = 0;
    RAM_WORD(CON_CURSOR_ROW) = 0;
    RAM_WORD(CON_CURSOR_OFFSET) = 0;
    RAM_BYTE(CON_STATE_SPARE) = 0;
    RAM_WORD(CON_COLOUR_FOREGROUND) = (uint16_t)~0u;
    RAM_LONG(CON_CURSOR_ADDRESS) = RAM_LONG(SYSVAR_V_BAS_AD);
    RAM_BYTE(CON_STATE_FLAGS) = 1;
    RAM_WORD(CON_CURSOR_DISABLE) = 1;
    RAM_BYTE(CON_BLINK_TIMER) = BX_CONSOLE_BLINK_VBLANKS;
    RAM_BYTE(CON_BLINK_RATE) = BX_CONSOLE_BLINK_VBLANKS;
    RAM_LONG(CON_STATE_VECTOR) = CON_STATE_NORMAL;
    __asm__ volatile ("jmp (%c0).l" : : "i"(VDI_ROM_V_CLRWK));
    __builtin_unreachable();
}
#endif
