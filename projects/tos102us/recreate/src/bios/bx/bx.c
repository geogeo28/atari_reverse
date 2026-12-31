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
#include "bios/rtc.h"
#include "boot/display.h"
#include "boot/head.h"
#include "boot/late.h"
#include "boot/launch.h"
#include "boot/sysvars.h"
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
/* Sized for the bar (R-PB1-1, the user 2026-12-15): put_string's -O2 code is 58 B against its 46 B ROM text; at -Os, 50. */
#define SIZE_TIGHT __attribute__((optimize("Os")))
/* A value handed in by a register (an empty asm that sets it): the caller's D0 into the probe, or into put_char and
 * put_string (whose ROM keeps the caller's D0 high word: B1 of review RPB1). No instruction. */
#define HANDED_IN(variable, constraint) __asm__ volatile ("" : constraint(variable))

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

/* ---- PB1: Prtblk's output helpers — put_char, put_string and the two outputs (the ROM's Alcyon C) -------------------------
 * Alcyon's convention at each entry: the argument on the stack above the return, the answer in D0. Alcyon passes a WORD
 * argument as the top word of the stack slot (put_char's at 4(sp), its byte at 5(sp)); GCC passes a LONG there — so
 * put_char takes the long and its character is the long's HIGH word. EVERY OP ON THE ROM'S PATH IS A WORD OR BYTE OP
 * (`move.b` / `ext.w`, the outputs' `move.w 6(sp),d0`, `clr.w`): D0's HIGH WORD IS THE CALLER'S wherever the driver leaves
 * D0 alone (AUX:'s busy transmitter, its flow tail's early return) — so put_char and put_string take D0 in and carry its
 * high word through. */

/* A word parked on the stack for the BIOS routine (Alcyon's word argument, `move.w`: it sets the flags). */
#define PUSH_WORD(value) __asm__ volatile ("move.w %0,-(%%sp)" : : "d"(value) : "cc", "memory")
/* Each helper IS a ROM entry the ROM's Prtblk calls (through its jump): inlined into its caller, it would be a copy. */
#define AN_ENTRY __attribute__((noinline))
/* D0 with its low word replaced, its high word kept: the ROM's word-sized moves into D0. */
#define WITH_LOW_WORD(d0, word) (((d0) & ~(uint32_t)WORD_MASK) | (uint16_t)(word))

/* The character routine behind prv_lst / prv_aux: the BIOS's, which may change D3-D7 / A3-A6 (Prtblk keeps them) and wants
 * A5 0 — so it is called with them saved and A5 cleared, the character stacked twice (its device word and its character
 * word, both the character: the ROM's own pair of pushes), A0 the vector it is reached through, D0 as the ROM's
 * `move.w 6(sp),d0` leaves it. THE BIOS ROUTINE'S REGISTER AND STACK CONTRACT, the one call idiom: none of it is
 * expressible in C under BX_CFLAGS' fixed registers. */
static inline __attribute__((always_inline)) uint32_t output_through(uint32_t vector, uint32_t d0_in)
{
    register uint32_t routine __asm__("a0") = RAM_LONG(vector);
    register uint32_t answer __asm__("d0") = d0_in;   /* the routine's argument register and its answer: the contract */

    __asm__ volatile ("movem.l %%d3-%%d7/%%a3-%%a6,-(%%sp)" : : : "memory");
    PUSH_WORD(answer);
    PUSH_WORD(answer);
    __asm__ volatile ("suba.l %%a5,%%a5" : : : "memory");   /* the routine's low-RAM base (A5 fixed: the C holds nothing) */
    __asm__ volatile ("jsr (%1)" : "+d"(answer), "+a"(routine) : : "cc", "memory");
    __asm__ volatile ("addq.w #4,%%sp" : : : "memory");     /* the ROM's `addq.w`: an address register, no flags */
    __asm__ volatile ("movem.l (%%sp)+,%%d3-%%d7/%%a3-%%a6" : : : "memory");
    return answer;
}

/* $fc4230 / $fc425e — lst_out / aux_out: out through the vector with D0 as their one caller, our put_char, hands it in
 * the long at 4(sp) — its high word put_char's D0's, its low word the character (Alcyon's 6(sp): the ROM's
 * `move.w 6(sp),d0` over the caller's D0); the routine's answer. */
AN_ENTRY uint32_t bx_prtblk_lst_out(uint32_t d0_with_character)
{
    return output_through(SYSVAR_PRV_LST, d0_with_character);
}

AN_ENTRY uint32_t bx_prtblk_aux_out(uint32_t d0_with_character)
{
    return output_through(SYSVAR_PRV_AUX, d0_with_character);
}

/* put_char's and put_string's 0 is HIGH_WORD (bx.h): the ROM's `clr.w d0`, its high word the last output's — the printer
 * driver's (it writes D0 whole), or on AUX: the caller's carried through. */

/* $fc41a4 — put_char: the byte of its word argument (the long's high word), sign-extended into D0's low word over the
 * caller's high word (the ROM's `move.b 9(a6),d0 / ext.w d0`), to the printer — -1 when the output answers 0 (the driver
 * timed out) — or to AUX:, whose answer is not read; else 0 in the low word. */
AN_ENTRY uint32_t bx_prtblk_put_char(uint32_t word_argument)
{
    register uint32_t entry __asm__("d0");
    register uint32_t callers_d0 __asm__("a0");      /* D0's high word kept in A0 while D0 extends the byte (the twin's) */
    uint16_t *slot_words = (uint16_t *)&word_argument;
    uint32_t character, answer;

    HANDED_IN(entry, "=d");
    callers_d0 = entry;
    __asm__ volatile ("" : "+a"(callers_d0));
    /* The extended byte parked in the slot's low word (dead: under Prtblk's frame), then merged under D0's high word from
     * there — one data register can't hold both. */
    slot_words[1] = (int8_t)(word_argument >> ALCYON_WORD_SHIFT);
    __asm__ volatile ("" : "+a"(callers_d0));
    character = WITH_LOW_WORD(callers_d0, slot_words[1]);
    if (RAM_BYTE(BX_PRTBLK_TO_PRINTER)) {
        answer = bx_prtblk_lst_out(character);
        if (!(uint16_t)answer)
            return BX_PRTBLK_FAILED;
    } else {
        answer = bx_prtblk_aux_out(character);
    }
    return HIGH_WORD(answer);
}

/* put_string's call of put_char — the argument built, the call, the pop: D0 goes in live (put_char reads its high word, and
 * the ROM's `move.b (a0),d0 / ext.w` keeps it), so the byte is written into the argument slot's Alcyon byte (5(sp) at
 * put_char's entry) straight from memory — D0 is the only data register, and it is taken. */
#define PUT_CHAR_FROM(byte_at, answer)                                                                                  \
    __asm__ volatile ("subq.l #4,%%sp\n\t"                                                                             \
                      "move.b (%1),1(%%sp)\n\t"                                                                         \
                      "jbsr bx_prtblk_put_char\n\t"                                                                     \
                      "addq.l #4,%%sp"                                                                                  \
                      : "+d"(answer), "+a"(byte_at) : : "cc", "memory")

/* $fc41f0 — put_string: each byte up to the `$ff` through put_char, D0 carried from one call to the next; -1 at the first
 * refusal, else 0 in the low word. The pointer is VOLATILE so it lives in its argument slot across the calls (D0 and A0
 * are the only registers, both the call's). The ROM steps the slot BEFORE it tests put_char's answer, ours only past a
 * byte accepted: the slot is Prtblk's own local, inside the call's dead frames, and Prtblk reloads it before every call
 * — so the two never differ on a held surface. SIZE_TIGHT: R-PB1-1. */
SIZE_TIGHT AN_ENTRY uint32_t bx_prtblk_put_string(const int8_t *volatile string)
{
    register uint32_t answer __asm__("d0");

    HANDED_IN(answer, "=d");
    for (; *string != BX_PRTBLK_STRING_END; string++) {
        register const int8_t *at __asm__("a0") = string;

        PUT_CHAR_FROM(at, answer);
        __asm__ goto ("tst.w %0\n\t"                   /* the low word tested where it stands: no data register spare */
                      "jne %l1"
                      : : "d"(answer) : "cc" : refused);
    }
    return HIGH_WORD(answer);
refused:
    return BX_PRTBLK_FAILED;
}

#ifdef BX_RTC_C_TWIN
/* BX4a's routines SHIP AS THE ROM'S BYTES, `rtc.S` (ruling R-BX4a-4, the user 2026-12-14). What follows is their C TWIN,
 * built into `build/bx/twin.elf` alone (BX_RTC_C_TWIN; the Makefile's BX_TWIN rule), held to the same rows, priced by
 * nothing (the B4 precedent: the launch's C twin). */
/* ---- BX4a: the Mega ST's battery clock — XBIOS Gettime ($17) and Settime ($16), and the RP5C15's probe, read and set ----
 * THE FORM (R-UD-14, R-BX4a-2): each routine IS its ROM entry (a `jmp` laid there), in C, the chip's geometry `bios/rtc.h`'s.
 * The C does the work — the BCD digit math, the shifts and masks, the chip's registers through RTC_CHIP, the buffer swap.
 * The rows hold every register the ROM leaves (R-BX1-6), so the working state sits where the ROM's does — D1 the
 * read-back, the register walk and the stamp, D2 the digit, A1 / A2 the two buffers — in GLOBAL register variables: GCC
 * has D0 / A0 alone (BX_CFLAGS). A1 and A2 already have their globals (Blitmode's body vector, prime's MFP base: a
 * register takes one name, or GCC warns), so the buffers are those registers under CLOCK_READING / CLOCK_PREVIOUS.
 * The asm left, each for a register or flag the rows check: the dispatch's A3 / A4 and `jmp (a3)`; the probe's carry,
 * set (`ori`) and branched on (asm goto); and empty pins (no instruction) that hand a value in or out of a fixed
 * register (D0 in, A0 / D2 out) or hold a step in its register where GCC, merging steps, would want a frame. */
register uint32_t clock_routine __asm__("a3");  /* the dispatch's target: the RTC's routine, or the IKBD's (A4's) */
register uint32_t ikbd_routine __asm__("a4");   /* ...the IKBD's, taken where no chip answered */
register uint32_t clock_working __asm__("d1");   /* the ROM's D1: the read-back, the register walk, then the stamp */
register uint8_t clock_digit __asm__("d2");      /* the last digit read (the ROM's D2's low byte) */

#define RTC_CHIP ((volatile uint8_t *)RTC_BASE_SHORT)
#define BYTE_MASK 0xffu
/* D2 left `value`, as the ROM leaves it (the rows hold D2): GCC never allocates the fixed register itself, so the value
 * is handed to an empty asm as D2 — the `move` into it the only instruction. */
#define LEAVE_IN_D2(value) do {                                                                                        \
        register uint32_t d2_ __asm__("d2") = (value);                                                                 \
        __asm__ volatile ("" : : "d"(d2_));                                                                            \
    } while (0)
/* A0 the chip at the return, as the ROM leaves it (the rows hold A0): GCC's only other register, used on the way. */
#define HOLDS_THE_CHIP() do {                                                                                          \
        register volatile uint8_t *chip_ __asm__("a0") = RTC_CHIP;                                                     \
        __asm__ volatile ("" : : "a"(chip_));                                                                          \
    } while (0)
/* A step held in its data register (an empty asm on it, volatile so a volatile chip read is not moved across it): left
 * to merge steps, GCC keeps a value on the stack (a frame BX_CFLAGS refuses) or wants a third data register, or folds a
 * rotate into a shift (which sets X, a flag the rows hold). No instruction. */
#define STEP(variable) __asm__ volatile ("" : "+d"(variable))
#define CLOCK_READING ((uint8_t *)body_vector)          /* A1: the buffer the read fills (the ROM's `lea $e94,a1`) */
#define CLOCK_PREVIOUS ((uint8_t *)mfp)                 /* A2: the other (`lea $ea1,a2`), swapped with A1 a pass */
#define SWAP_BUFFERS() do {                                                                                            \
        uint8_t *was_reading_ = CLOCK_READING;                                                                         \
        body_vector = (volatile uint32_t *)CLOCK_PREVIOUS;                                                             \
        mfp = was_reading_;                                                                                            \
    } while (0)

/* $fc0e96 — XBIOS $17 Gettime: the RTC read (its ROM entry: our port through the jump laid there) or the IKBD's, through
 * the dispatch Settime falls into (a `jra`: the ROM's `bra.s` into Settime's text, not a call). */
void bx_gettime(void)
{
    clock_routine = ROM_RTC_READ;
    ikbd_routine = BX_ROM_IKBD_GETTIME;
    __asm__ volatile ("jra bx_clock_dispatch" : : "r"(clock_routine), "r"(ikbd_routine));
    __builtin_unreachable();
}

/* $fc0ea4 — XBIOS $16 Settime(datetime), and at `$fc0eb0` the dispatch both share: the probe; where it answered absence
 * (carry set: no C value carries it, so asm goto), the IKBD's routine in A3; then `jmp (a3)` — a jump to a register the
 * call's argument still at 4(sp), which C has no spelling for. */
void bx_settime(void)
{
    clock_routine = BX_ROM_RTC_SETTIME;
    ikbd_routine = BX_ROM_IKBD_SETTIME;
    __asm__ goto ("bx_clock_dispatch:\n\t"
                  "bsr.w bx_rtc_probe\n\t"
                  "bcc.s %l[present]"
                  : : "r"(clock_routine), "r"(ikbd_routine) : "d0", "a0", "cc", "memory" : present);
    clock_routine = ikbd_routine;
present:
    __asm__ volatile ("jmp (%0)" : : "a"(clock_routine) : "memory");
    __builtin_unreachable();
}

/* $fc4c0c — rtc_probe: the chip put in its probe mode, the pattern written into two registers and read back masked; a
 * chip that latched it is left running (reset, mode, test) and answers with the carry CLEAR; else the carry SET (`ori`:
 * the flag the dispatch and the read branch on, which no C return carries). Left as the ROM's `movep.w` pair leaves
 * them (the rows hold each): D0 the pattern in its low word, D1 the read-back masked in its, the high words the
 * caller's; A0 the chip; the flags the compare's, read-back less pattern; X the caller's — so the byte pair is joined
 * with a rotate, not a shift (a 68000 shift sets X). */
ONE_EXIT void bx_rtc_probe(void)
{
    register uint32_t pattern __asm__("d0");
    register uint32_t callers_d0 __asm__("a0");    /* D0's high word kept in A0 while D0 reads (A0 the chip after) */
    uint16_t high_byte;

    HANDED_IN(pattern, "=d");                       /* D0 the caller's: its high word kept, as the `move.w` keeps it */
    callers_d0 = pattern;
    __asm__ volatile ("" : "+a"(callers_d0));
    RTC_CHIP[RTC_MODE] = RTC_MODE_PROBE;
    RTC_CHIP[RTC_PROBE_HIGH] = RTC_PROBE_PATTERN >> 8;
    RTC_CHIP[RTC_PROBE_LOW] = RTC_PROBE_PATTERN & BYTE_MASK;
    /* The pair into D1's low word, its high word kept: the high byte rotated up in D0 (a rotate: no X), then the low
     * byte into D1 in place, then the mask. */
    high_byte = RTC_CHIP[RTC_PROBE_HIGH];
    STEP(high_byte);
    high_byte = (uint16_t)(high_byte << 8 | high_byte >> 8);
    STEP(high_byte);
    clock_working = (clock_working & ~(uint32_t)WORD_MASK) | high_byte;
    STEP(clock_working);
    clock_working = (clock_working & ~(uint32_t)BYTE_MASK) | RTC_CHIP[RTC_PROBE_LOW];
    STEP(clock_working);
    clock_working &= ~(uint32_t)WORD_MASK | RTC_PROBE_MASK;
    __asm__ volatile ("" : "+a"(callers_d0));
    pattern = (callers_d0 & ~(uint32_t)WORD_MASK) | RTC_PROBE_PATTERN;
    HOLDS_THE_CHIP();
    if ((uint16_t)clock_working != RTC_PROBE_PATTERN)
        goto absent;
    RTC_CHIP[RTC_RESET] = RTC_RESET_VALUE;
    RTC_CHIP[RTC_MODE] = RTC_MODE_RUN;
    RTC_CHIP[RTC_TEST] = 0;
    __asm__ volatile ("" : : "d"(pattern));        /* D0 left the pattern on this arm too: a void return drops it */
    return;
absent:
    __asm__ volatile ("ori.b #%c0,%%ccr" : : "i"(BX_CCR_CARRY), "d"(pattern) : "cc");    /* (D0 handed out, too) */
}

/* $fc4ce6 — the chip's thirteen digits (A0 the chip, the probe's) into the buffer A1 names, HIGHEST register first:
 * registers 1, 3 ... 25 to buffer[12] ... [0], each its low four bits. */
void bx_rtc_digits(void)
{
    register int16_t index __asm__("d0");   /* D0 the walk, as the ROM's `dbf d0` (its word left $ffff): else a frame */

    clock_working = RTC_FIRST_DIGIT;
    for (index = RTC_DIGITS - 1; index >= 0; index--) {
        clock_digit = RTC_CHIP[(int16_t)clock_working];
        STEP(clock_digit);              /* the digit masked in D2 itself, where the ROM leaves it: else through D0 */
        clock_digit &= RTC_DIGIT_MASK;
        STEP(clock_digit);
        CLOCK_READING[index] = clock_digit;
        clock_working += RTC_REGISTER_STEP;
    }
}

/* Two BCD digits of the reading as a number: the tens times ten, the units ADDED (the ROM's `mulu.w` / `add.b`). */
static inline uint32_t two_digits(unsigned at)
{
    uint32_t value = CLOCK_READING[at];

    value *= RTC_BCD_TENS;
    value += CLOCK_READING[at + 1];
    return value;
}

/* Does the reading agree with the previous digit for digit? (D1 holds the digit compared, as the ROM's.) */
static inline int readings_agree(void)
{
    int16_t index;

    for (index = RTC_DIGITS - 1; index >= 0; index--) {
        clock_working = CLOCK_READING[index];
        if ((uint8_t)clock_working != CLOCK_PREVIOUS[index])
            return 0;
    }
    return 1;
}

/* $fc4c44 — rtc_gettime: the chip read twice into the two buffers until two readings agree digit for digit (the clock
 * may tick between two register reads), then the DOS date high and time low in D0 (and D1). THE FIELDS ARE ADDED AND
 * NOT OR-ED, the ROM's own `add.w`: a malformed digit pair wider than its field carries into the next (`bios/rtc.h`).
 * No chip: -1 (`$fc4cfe`). */
ONE_EXIT uint32_t bx_rtc_gettime(void)
{
    uint32_t field;

    __asm__ goto ("jbsr bx_rtc_probe\n\t"
                  "bcs.w %l[no_clock]"
                  : : : "d0", "d1", "a0", "cc", "memory" : no_clock);
    body_vector = (volatile uint32_t *)RTC_BUFFER_A;
    mfp = (volatile uint8_t *)RTC_BUFFER_B;
    bx_rtc_digits();
    do {
        SWAP_BUFFERS();                                 /* the ROM's `exg a1,a2` */
        bx_rtc_digits();
    } while (!readings_agree());
    /* The stamp built in D1, as the ROM's, each field made in D0 and ADDED, the ROM's `add.w` — not or-ed: a malformed
     * pair wider than its field carries into the next. A field's carry out of its WORD is lost as the ROM's: the time's
     * high word is shifted out under the date, and the year is added to the date in the high word (after the swap), its
     * carry out of the long the word's. Shifts past 8 are two: a 68000 immediate shift counts 1 to 8. */
    field = two_digits(RTC_SECOND_AT) >> 1;
    clock_working = field;
    STEP(clock_working);
    field = two_digits(RTC_MINUTE_AT) << GEMDOS_TIME_MINUTE_SHIFT;
    clock_working += field;
    STEP(clock_working);
    field = two_digits(RTC_HOUR_AT) << BX_SHIFT_IMMEDIATE_MAX;
    STEP(field);
    field <<= GEMDOS_TIME_HOUR_SHIFT - BX_SHIFT_IMMEDIATE_MAX;
    clock_working += field;
    STEP(clock_working);
    clock_working <<= 16;
    STEP(clock_working);
    field = two_digits(RTC_DAY_AT);
    clock_working |= field;
    STEP(clock_working);
    field = two_digits(RTC_MONTH_AT) << GEMDOS_DATE_MONTH_SHIFT;
    clock_working += field;
    STEP(clock_working);
    clock_working = clock_working << 16 | clock_working >> 16;
    STEP(clock_working);
    field = two_digits(RTC_YEAR_AT) << BX_SHIFT_IMMEDIATE_MAX;
    STEP(field);
    field <<= GEMDOS_DATE_YEAR_SHIFT - BX_SHIFT_IMMEDIATE_MAX;
    clock_working += field << 16;
    STEP(clock_working);
    HOLDS_THE_CHIP();
    return clock_working;
no_clock:
    return RTC_NO_CLOCK;
}

/* One DOS field as two BCD digits at `at` in the buffer A1 names: the tens, then the units, the ROM's `divu.w #10`
 * quotient and remainder. GCC's divide wants three data registers (BX has two), so the tenth is a multiply: the field
 * times 65536/10 rounded up holds the tens in its high word and the fraction in its low, the fraction times ten the
 * units in ITS high word. Exact below 16384; a DOS field is at most 127. Each step held in D0 (STEP), as the stamp's. */
#define RTC_TENTH_RECIPROCAL 6554u
static inline void split_digits(unsigned at, uint16_t field)
{
    uint32_t digits = field;

    digits *= RTC_TENTH_RECIPROCAL;
    STEP(digits);
    digits = digits << 16 | digits >> 16;
    CLOCK_READING[at] = (uint8_t)digits;
    digits >>= 16;
    STEP(digits);
    digits *= RTC_BCD_TENS;
    STEP(digits);
    digits = digits << 16 | digits >> 16;
    CLOCK_READING[at + 1] = (uint8_t)digits;
}

/* The argument's two words read from the caller's frame each time, as the ROM's `move.w 6(sp)` / `4(sp)`: kept in a
 * register, GCC has none left for the split. */
#define SETTIME_TIME(datetime) (((volatile uint16_t *)&(datetime))[1])
#define SETTIME_DATE(datetime) (((volatile uint16_t *)&(datetime))[0])

/* $fc4d02 — rtc_settime(datetime): the DOS time and date split into the buffer's thirteen digits (the weekday cleared),
 * the divider reset, the 24-hour clock and the leap-year count (the year modulo four) set in bank 1, then the thirteen
 * digits written to registers 1 ... 25. 0, D2 left the ROM's year divided by four (quotient high, remainder low: its
 * `divu.w #4` / `swap`); no chip: -1. */
ONE_EXIT uint32_t bx_rtc_settime(uint32_t datetime)
{
    uint32_t field, leap_count;
    int16_t index;

    __asm__ goto ("jbsr bx_rtc_probe\n\t"
                  "bcs.w %l[no_clock]"
                  : : : "d0", "d1", "a0", "cc", "memory" : no_clock);
    body_vector = (volatile uint32_t *)RTC_BUFFER_A;
    split_digits(RTC_SECOND_AT, (SETTIME_TIME(datetime) & GEMDOS_TIME_SECOND_MASK) * 2);
    split_digits(RTC_MINUTE_AT, (SETTIME_TIME(datetime) >> GEMDOS_TIME_MINUTE_SHIFT)
                                & (GEMDOS_TIME_MINUTE_MASK >> GEMDOS_TIME_MINUTE_SHIFT));
    field = SETTIME_TIME(datetime) >> BX_SHIFT_IMMEDIATE_MAX;
    STEP(field);
    split_digits(RTC_HOUR_AT, field >> (GEMDOS_TIME_HOUR_SHIFT - BX_SHIFT_IMMEDIATE_MAX));
    split_digits(RTC_DAY_AT, SETTIME_DATE(datetime) & GEMDOS_DATE_DAY_MASK);
    split_digits(RTC_MONTH_AT, (SETTIME_DATE(datetime) >> GEMDOS_DATE_MONTH_SHIFT) & GEMDOS_DATE_MONTH_MASK);
    field = SETTIME_DATE(datetime) >> BX_SHIFT_IMMEDIATE_MAX;
    STEP(field);
    split_digits(RTC_YEAR_AT, field >> (GEMDOS_DATE_YEAR_SHIFT - BX_SHIFT_IMMEDIATE_MAX));
    CLOCK_READING[RTC_WEEKDAY_AT] = 0;
    RTC_CHIP[RTC_DIVIDER_RESET] = RTC_DIVIDER_RESET_VALUE;
    RTC_CHIP[RTC_MODE] = RTC_MODE_PROBE;
    RTC_CHIP[RTC_HOUR_MODE] = RTC_HOUR_MODE_24;
    /* The year again, in D1 (free till the walk): its remainder by four to the chip, then the pair D2 is left. */
    clock_working = SETTIME_DATE(datetime) >> BX_SHIFT_IMMEDIATE_MAX;
    STEP(clock_working);
    clock_working >>= GEMDOS_DATE_YEAR_SHIFT - BX_SHIFT_IMMEDIATE_MAX;
    STEP(clock_working);
    leap_count = clock_working % RTC_LEAP_CYCLE;
    RTC_CHIP[RTC_LEAP_YEAR] = (uint8_t)leap_count;
    clock_working /= RTC_LEAP_CYCLE;
    STEP(clock_working);
    clock_working <<= 16;
    STEP(clock_working);
    clock_working |= leap_count;
    STEP(clock_working);
    LEAVE_IN_D2(clock_working);
    RTC_CHIP[RTC_MODE] = RTC_MODE_RUN;
    /* The walk: the counter stepped down BEFORE the register up, so the last X-setter is the ROM's `addq` (a counted
     * loop GCC widens to a long, whose borrow leaves X set). */
    clock_working = RTC_FIRST_DIGIT;
    index = RTC_DIGITS - 1;
    do {
        RTC_CHIP[(int16_t)clock_working] = CLOCK_READING[index];
        index--;
        STEP(index);
        clock_working += RTC_REGISTER_STEP;
    } while (index >= 0);
    HOLDS_THE_CHIP();
    return 0;
no_clock:
    return RTC_NO_CLOCK;
}

/* ---- BX4b: the plain ST's clock, the 6301's — the clock packet's handler, the IKBD's Gettime and Settime --------------
 * THE FORM (R-BX4b-5): the twin of `rtc.S`'s BX4b section. Its RAM is the ROM's `d16(a5)` where the ROM's is (A5 the
 * caller's, LOW_RAM below) and absolute where the ROM's is; the 6301's sends are the ROM's own routines, called by
 * register (an asm `jsr`, the B4 way: C has no call that hands D1 / D3 / A2 in). The BCD math is C — the handler's as
 * the byte less six times its tens, Settime's split by the reciprocal of ten (`split_digits`'s: GCC's divide wants
 * three data registers) — each step held in its register (STEP). */
register volatile uint8_t *low_ram __asm__("a5");   /* the ROM's `d16(a5)`'s base: 0 under the dispatcher, as isr_acia's */
#define LOW_RAM_BYTE(at) (low_ram[at])
#define LOW_RAM_LONG(at) (*(volatile uint32_t *)(low_ram + (at)))
#define BCD_TENS_SHIFT 4
#define SET_PACKET_BYTE(field) (*(volatile uint8_t *)(BX_IKBD_CLOCK_SET_END - 1 - (field)))   /* walked down, the second first */
enum { SECOND_FIELD, MINUTE_FIELD, HOUR_FIELD, DAY_FIELD, MONTH_FIELD, YEAR_FIELD };

/* D1's byte to the 6301 through the ROM's send ($fc21f2: TDRE waited for, D2's word its settling count, A1 the ACIA).
 * D1 is a global register variable, live into the asm without an operand: as one, GCC would copy it into D0. */
#define IKBD_SEND(command) do {                                                                                        \
        clock_working = (clock_working & ~BYTE_MASK) | (command);                                                      \
        __asm__ volatile ("jsr %c0" : : "i"(BX_ROM_IKBD_SEND) : "cc", "memory");                                       \
    } while (0)

/* The packet byte at `at` as a number: its BCD tens times ten plus its units, as the byte less six times its tens (D2
 * the tens, doubled twice: no multiply, no third register). */
static inline uint8_t packet_number(unsigned at)
{
    uint8_t number = *(volatile uint8_t *)(IKBD_CLOCK_PACKET + at);

    clock_digit = number;
    STEP(clock_digit);
    clock_digit >>= BCD_TENS_SHIFT;
    STEP(clock_digit);
    clock_digit += clock_digit;
    STEP(clock_digit);
    number -= clock_digit;
    STEP(number);
    clock_digit += clock_digit;
    STEP(clock_digit);
    number -= clock_digit;
    STEP(number);
    return number;
}

/* The stamp in D1 shifted past the next field and the field ADDED into its low byte (the ROM's `add.b`: no carry past it). */
#define ADD_FIELD(shift, number) do {                                                                                  \
        clock_working <<= (shift);                                                                                     \
        STEP(clock_working);                                                                                           \
        (number) += (uint8_t)clock_working;                                                                            \
        STEP(number);                                                                                                  \
        clock_working &= ~BYTE_MASK;                                                                                   \
        STEP(clock_working);                                                                                           \
        clock_working |= (number);                                                                                     \
        STEP(clock_working);                                                                                           \
    } while (0)

/* $fc1f08 — clockvec, KBDVECS': the $fc packet's six BCD bytes made the DOS stamp at $e50, the year less 80 (one before
 * 1980 wraps), the seconds halved, and the wait at $e92 released. Its registers are no surface: isr_acia's `movem` /
 * `rte` restores every one it touches, so the row holds its stores and its stack — and its RAM is absolute, the ROM's
 * `d16(a5)` on its own `lea 0,a5` (in C a store through a null base, which GCC turns into a trap). */
void bx_ikbd_clock_packet(void)
{
    uint8_t number;

    number = packet_number(0) - BX_IKBD_CLOCK_YEAR_BASE;
    clock_working = number;
    STEP(clock_working);
    number = packet_number(1);
    ADD_FIELD(BX_IKBD_PAST_MONTH, number);
    number = packet_number(2);
    ADD_FIELD(BX_IKBD_PAST_DAY, number);
    number = packet_number(3);
    ADD_FIELD(BX_IKBD_PAST_HOUR, number);
    number = packet_number(4);
    ADD_FIELD(BX_IKBD_PAST_MINUTE, number);
    number = packet_number(5) >> 1;
    ADD_FIELD(BX_IKBD_PAST_SECOND, number);
    *(volatile uint32_t *)BX_IKBD_CLOCK_STAMP = clock_working;
    *(volatile uint8_t *)BX_IKBD_CLOCK_WAITING = 0;
}

/* $fc1f52 — the IKBD's Gettime: the wait set, the 6301 asked, the wait spun on until the handler releases it, the stamp
 * in D0. D1's low byte the command, D2's word and A1 the send's, as the ROM's; nothing here sets X. */
ONE_EXIT uint32_t bx_ikbd_gettime(void)
{
    LOW_RAM_BYTE(BX_IKBD_CLOCK_WAITING) = BX_IKBD_CLOCK_WAIT;
    IKBD_SEND(BX_IKBD_ASK_CLOCK);
    while (LOW_RAM_BYTE(BX_IKBD_CLOCK_WAITING))
        ;
    return LOW_RAM_LONG(BX_IKBD_CLOCK_STAMP);
}

/* One field of Settime's argument (the long it kept at $e54, read again per field: no register is left to hold it),
 * shifted down past the fields under it and masked, in D1. A shift past 8 is split (a 68000 immediate counts 1 to 8):
 * sixteen first (`clr.w` / `swap`, no count register), then eight, then the rest. */
#define WORD_BITS 16
#define ARGUMENT_FIELD(shift, mask) do {                                                                               \
        unsigned left_ = (shift);                                                                                      \
                                                                                                                       \
        clock_working = LOW_RAM_LONG(BX_IKBD_CLOCK_SET_ARG);                                                           \
        STEP(clock_working);                                                                                           \
        if (left_ >= WORD_BITS) {                                                                                      \
            clock_working >>= WORD_BITS;                                                                               \
            STEP(clock_working);                                                                                       \
            left_ -= WORD_BITS;                                                                                        \
        }                                                                                                              \
        if (left_ > BX_SHIFT_IMMEDIATE_MAX) {                                                                          \
            clock_working >>= BX_SHIFT_IMMEDIATE_MAX;                                                                  \
            STEP(clock_working);                                                                                       \
            left_ -= BX_SHIFT_IMMEDIATE_MAX;                                                                           \
        }                                                                                                              \
        clock_working >>= left_;                                                                                       \
        STEP(clock_working);                                                                                           \
        clock_working &= (mask);                                                                                       \
        STEP(clock_working);                                                                                           \
    } while (0)

/* D1's field (a DOS field: at most 127) as two BCD digits in `digits` (D0): the tens from the field times 65536/10
 * rounded up (its high word: exact below 16384), the units in D1 the field less ten tens — twice the tens taken, then
 * eight: no multiply by ten (GCC's shifts and adds want a third data register), each step held in its register. */
/* A global register variable held at a step (STEP's, for the D1 global while D0 is live): under STEP's "d" GCC's
 * register allocator reserves D0 for the operand and sends the live D0 value to the stack (a frame BX_CFLAGS refuses);
 * "r" names any register, which the global's own D1 satisfies. No instruction. */
#define HOLD(variable) __asm__ volatile ("" : "+r"(variable))
#define TENS_DIGIT_SHIFT 3                      /* eight tens: the field less two tens, less eight more, leaves the units */
#define BCD_OF(digits) do {                                                                                            \
        (digits) = clock_working;                                                                                      \
        STEP(digits);                                                                                                  \
        (digits) = (uint16_t)(digits) * RTC_TENTH_RECIPROCAL;                                                          \
        STEP(digits);                                                                                                  \
        (digits) >>= 16;                                                                                               \
        STEP(digits);                                                                                                  \
        clock_working -= (digits);                                                                                     \
        HOLD(clock_working);                                                                                           \
        clock_working -= (digits);                                                                                     \
        HOLD(clock_working);                                                                                           \
        (digits) <<= TENS_DIGIT_SHIFT;                                                                                 \
        STEP(digits);                                                                                                  \
        clock_working -= (digits);                                                                                     \
        HOLD(clock_working);                                                                                           \
        (digits) <<= BCD_TENS_SHIFT - TENS_DIGIT_SHIFT;                                                                \
        STEP(digits);                                                                                                  \
        (digits) += clock_working;                                                                                     \
        STEP(digits);                                                                                                  \
    } while (0)
#define PUT_BCD(field) do {                                                                                            \
        uint32_t digits_;                                                                                              \
                                                                                                                       \
        BCD_OF(digits_);                                                                                               \
        SET_PACKET_BYTE(field) = (uint8_t)digits_;                                                                     \
    } while (0)

/* D1 as the ROM's last put leaves it: the tens digit in its high word over the units (its `divs.w` remainder, swapped
 * down) — the BCD or-ed in sixteen up over the units BCD_OF leaves, each digit masked where it lies. */
#define BCD_TENS_MASK 0xf0u
#define BCD_UNITS_MASK 0x0fu
#define YEAR_TENS_OVER_UNITS (((uint32_t)BCD_TENS_MASK << 16) | BCD_UNITS_MASK)

/* $fc1f6c — the IKBD's Settime(datetime): the argument kept at $e54, its six fields BCD from $e5d down to $e58 (the
 * seconds doubled), $80 ADDED to the year's (a ROM bug kept: X its carry), then the set command, the six bytes and the
 * interrogate command sent. Left as the ROM's (the rows hold each): D0 the caller's high word over the year's BCD word,
 * D1 the year's tens digit in its high word over the interrogate command, A0 the packet (the put's walk), D3's word and
 * A2 the send loop's, D2's word and A1 the send's; the caller's D0 kept in A0 meanwhile, free till the walk's end. */
ONE_EXIT void bx_ikbd_settime(uint32_t datetime)
{
    register uint32_t callers_d0 __asm__("a0");
    uint32_t bcd;

    {
        register uint32_t entry_d0 __asm__("d0");

        HANDED_IN(entry_d0, "=d");
        entry_d0 &= ~(uint32_t)WORD_MASK;       /* its high word alone kept: added back over the BCD at the end */
        STEP(entry_d0);
        callers_d0 = entry_d0;
        __asm__ volatile ("" : "+a"(callers_d0));
    }
    LOW_RAM_LONG(BX_IKBD_CLOCK_SET_ARG) = datetime;
    ARGUMENT_FIELD(0, GEMDOS_TIME_SECOND_MASK);
    clock_working += clock_working;
    STEP(clock_working);
    PUT_BCD(SECOND_FIELD);
    ARGUMENT_FIELD(BX_IKBD_PAST_SECOND, GEMDOS_TIME_MINUTE_MASK >> GEMDOS_TIME_MINUTE_SHIFT);
    PUT_BCD(MINUTE_FIELD);
    ARGUMENT_FIELD(BX_IKBD_PAST_SECOND + BX_IKBD_PAST_MINUTE, (1u << BX_IKBD_PAST_HOUR) - 1);
    PUT_BCD(HOUR_FIELD);
    ARGUMENT_FIELD(BX_IKBD_PAST_SECOND + BX_IKBD_PAST_MINUTE + BX_IKBD_PAST_HOUR, GEMDOS_DATE_DAY_MASK);
    PUT_BCD(DAY_FIELD);
    ARGUMENT_FIELD(BX_IKBD_PAST_SECOND + BX_IKBD_PAST_MINUTE + BX_IKBD_PAST_HOUR + BX_IKBD_PAST_DAY,
                   GEMDOS_DATE_MONTH_MASK);
    PUT_BCD(MONTH_FIELD);
    ARGUMENT_FIELD(BX_IKBD_PAST_SECOND + BX_IKBD_PAST_MINUTE + BX_IKBD_PAST_HOUR + BX_IKBD_PAST_DAY + BX_IKBD_PAST_MONTH,
                   BX_IKBD_YEAR_FIELD_MASK);
    LEAVE_IN_D2(clock_working);                 /* D2 the argument shifted past every field, the year: the ROM's last `lsr` */
    /* The year's put, and then the two registers the ROM's leaves: D1 made while D0 is free (a step held on D1 while D0
     * is live costs GCC a stack slot), then D0 the caller's high word over the BCD (the ROM's `move.w` / `add.w` keep
     * it): A0's word over the byte just stored, read back — `or.b`, the low word A0's cleared. */
    BCD_OF(bcd);
    SET_PACKET_BYTE(YEAR_FIELD) = (uint8_t)bcd;
    bcd <<= 16;
    clock_working |= bcd;
    HOLD(clock_working);
    clock_working &= YEAR_TENS_OVER_UNITS;
    HOLD(clock_working);
    __asm__ volatile ("" : "+a"(callers_d0));
    bcd = callers_d0;
    STEP(bcd);
    bcd |= SET_PACKET_BYTE(YEAR_FIELD);
    STEP(bcd);
    SET_PACKET_BYTE(YEAR_FIELD) += BX_IKBD_CLOCK_YEAR_FLAG;
    IKBD_SEND(BX_IKBD_SET_CLOCK);
    /* The loop's count in D3 and its bytes in A2, loaded by the call's own glue (`moveq` / `lea`, the ROM's): handed in
     * by register variables, GCC would want the packet's address in a register of its own, and has none. */
    __asm__ volatile ("moveq #%c1,%%d3\n\t"
                      "lea %c2,%%a2\n\t"
                      "jsr %c0"
                      : : "i"(BX_ROM_IKBD_SEND_MANY), "i"(BX_IKBD_SET_PACKET_LAST), "i"(BX_IKBD_CLOCK_SET_PACKET)
                      : "cc", "memory");
    IKBD_SEND(BX_IKBD_ASK_CLOCK);
    /* A0 the put's walk's end, as the ROM leaves it — by the pin's own `lea`: assigned in C, the address would be shared
     * with the year's store through a register GCC does not have. */
    {
        register uint32_t leave_d0 __asm__("d0") = bcd;

        __asm__ volatile ("lea %c1,%0" : "=a"(callers_d0) : "i"(BX_IKBD_CLOCK_SET_PACKET), "d"(leave_d0));
    }
}
#endif /* BX_RTC_C_TWIN */

#ifdef BX_SCRDUMP_C_TWIN
/* PB3's scr_dump default SHIPS AS THE ROM'S BYTES, `scrdump.S` (ruling R-PB3-2, the user 2026-12-16). What follows is its C
 * TWIN, built into `build/bx/twin.elf` beside the clock's (BX_SCRDUMP_C_TWIN, a sibling of BX_RTC_C_TWIN: the Makefile's
 * BX_TWIN rule defines both), held to the same rows, priced by nothing.
 * $fc0d62 — the whole screen as a Prtblk block in the default's own static at `$9d8`, printed under `_dumpflg` 1, Prtblk's
 * answer returned. The rows hold what the ROM leaves where Prtblk writes nothing (its refusals before any output): A0 the
 * sizes table (R-PB3-6: ours, beside the ROM's), D1's low word the configuration's low three bits; X whatever the C
 * leaves (the ROM's the DRAFT bit) goes into Prtblk, whose block copy clears it (review RPB3's B1). A0 and D1 are handed
 * to Prtblk's call pinned. */
#define DUMP_BYTE(at) (*(volatile uint8_t *)(at))
#define DUMP_WORD(at) (*(volatile int16_t *)(at))
#define DUMP_LONG(at) (*(volatile uint32_t *)(at))
#define SCR_DUMP_TYPE_LOW (BX_SCR_DUMP_TYPE + 1)   /* the type word's low byte (big-endian) */
#define SCR_DUMP_TYPES_AT (BX_ROM_SCR_DUMP_TYPES - BX_ROM_SCR_DUMP_SIZES)   /* the types table, bytes past the sizes */

/* The ROM's two tables, the types straight past the sizes as in its text: one object, A0 its address throughout (the
 * ROM's `lea` of its sizes, which nothing after it moves). */
const struct {
    uint16_t sizes[2 * BX_SCR_DUMP_RESOLUTIONS];   /* the width by resolution, then the height */
    uint8_t types[BX_SCR_DUMP_CONFIGS];            /* the printer type by the configuration's low three bits */
} bx_scr_dump_sizes = {
    {BX_PRTBLK_LOW_COLUMNS, BX_PRTBLK_COLUMNS_LIMIT, BX_PRTBLK_COLUMNS_LIMIT,
     BX_SCR_DUMP_COLOUR_LINES, BX_SCR_DUMP_COLOUR_LINES, BX_SCR_DUMP_MONO_LINES},
    {BX_PRTBLK_TYPE_ATARI_MONO, BX_PRTBLK_TYPE_DAISY, BX_PRTBLK_TYPE_COLOUR, BX_SCR_DUMP_TYPE_NONE,
     BX_PRTBLK_TYPE_EPSON, BX_SCR_DUMP_TYPE_NONE, BX_SCR_DUMP_TYPE_NONE, BX_SCR_DUMP_TYPE_NONE}};

uint32_t bx_scr_dump(void)
{
    register uint32_t config_type __asm__("d1");   /* D1: its high word the caller's, its low the type's index */
    const uint8_t *tables = (const uint8_t *)&bx_scr_dump_sizes;   /* A0, GCC's one address register, to the call */
    int16_t size_at;                               /* the resolution, then its width's byte offset in the sizes table */
    register uint32_t answer __asm__("d0");

    IN_ITS_REGISTER(tables);                       /* (or GCC folds each lookup's address into a register of its own) */
    DUMP_LONG(BX_SCR_DUMP_SOURCE) = DUMP_LONG(SYSVAR_V_BAS_AD);
    DUMP_WORD(BX_SCR_DUMP_OFFSET) = 0;
    size_at = DUMP_BYTE(SYSVAR_SSHIFTMD);
    DUMP_WORD(BX_SCR_DUMP_SOURCE_RES) = size_at;
    size_at += size_at;
    STEP(size_at);                                 /* (its range hidden: else GCC extends it twice, through a frame) */
    DUMP_WORD(BX_SCR_DUMP_WIDTH) = *(const uint16_t *)(tables + size_at);
    DUMP_WORD(BX_SCR_DUMP_HEIGHT) = *(const uint16_t *)(tables + size_at + BX_SCR_DUMP_SIZES_HEIGHT);
    DUMP_WORD(BX_SCR_DUMP_LEFT) = 0;
    DUMP_WORD(BX_SCR_DUMP_RIGHT) = 0;
    DUMP_LONG(BX_SCR_DUMP_PALETTE) = SHIFTER_PALETTE;
    DUMP_WORD(BX_SCR_DUMP_MASKS) = 0;
    /* One configuration field at a time, the word read again for each (GCC has D0 alone): the draft bit, then the port
     * (its `lsr` the last to set X, as the ROM's), then the type's index into D1 by asm (a `move.w`: D1's high word kept;
     * GCC allocates no fixed register), the ROM's index register for the table. */
    DUMP_WORD(BX_SCR_DUMP_DEST_RES) = (uint16_t)DUMP_WORD(PRINTER_CONFIG) >> BX_PRTCNF_DRAFT_BIT & 1;
    DUMP_WORD(BX_SCR_DUMP_PORT) = (uint16_t)DUMP_WORD(PRINTER_CONFIG) >> PRINTER_CONFIG_SERIAL_BIT & 1;
    __asm__ volatile ("move.w %c[config],%[index]\n\t"
                      "and.w %[mask],%[index]"
                      : [index] "+d"(config_type) : [config] "i"(PRINTER_CONFIG), [mask] "i"(BX_PRTCNF_TYPE_MASK) : "cc");
    DUMP_BYTE(BX_SCR_DUMP_TYPE) = 0;               /* a byte at a time: the table's into a word wants a third register */
    DUMP_BYTE(SCR_DUMP_TYPE_LOW) = tables[SCR_DUMP_TYPES_AT + (int16_t)config_type];
    DUMP_WORD(SYSVAR_DUMPFLG) = BX_PRTBLK_DUMPING;
    /* Prtblk called in asm, D1 and A0 handed to it (the B4 way): as a C call, the block's address — the source field's
     * too — is held in an address register GCC does not have. */
    {
        register const uint8_t *tables_at_call __asm__("a0") = tables;

        __asm__ volatile ("pea %c[block].w\n\t"
                          "bsr.w bx_prtblk\n\t"
                          "addq.l #4,%%sp"
                          : "=d"(answer) : [block] "i"(BX_SCR_DUMP_BLOCK), "d"(config_type), "a"(tables_at_call)
                          : "cc", "memory");
    }
    DUMP_WORD(SYSVAR_DUMPFLG) = BX_PRTBLK_DONE;
    return answer;
}
#endif /* BX_SCRDUMP_C_TWIN */

#ifdef BX_RS232_C_TWIN
/* BX6's five RS-232 interrupt handlers SHIP AS THE ROM'S BYTES, `rs232.S` (ruling R-BX-3, the user 2026-12-11). What
 * follows is their C TWIN, built into `build/bx/twin.elf` beside the clock's and the default's (BX_RS232_C_TWIN, their
 * sibling: the Makefile's BX_TWIN rule defines all three), held to the same rows, priced by nothing. Each is an
 * `interrupt_handler` (GCC saves what it uses and leaves by `rte`); the registers the ROM's helpers use — D1, A1, A2 under
 * BX_CFLAGS' fixed set — are saved around the body by hand, so the frame is the ROM's five registers deep. The ring's
 * wrap and put are C; the transmitter's prime ($fc2836) and RTS set ($fc28cc), the ROM's text other callers share, are
 * called with their register contract: A0 the input IOREC, A2 the MFP's base. */
#define RS232_BYTE(field) (*(volatile int8_t *)(IOREC_RS232 + (field)))
#define RS232_WORD(field) (*(volatile int16_t *)(IOREC_RS232 + (field)))
#define RS232_MFP(offset) (*(volatile uint8_t *)(MFP_GPIP + (offset)))
#define RS232_SAVE() __asm__ volatile ("movem.l %%d1/%%a1-%%a2,-(%%sp)" : : : "memory")
#define RS232_RESTORE() __asm__ volatile ("movem.l (%%sp)+,%%d1/%%a1-%%a2" : : : "memory")
/* A ROM helper of the RS-232 text called with its contract: A0 the input IOREC, A2 the MFP base; it may change D0, D1, A0
 * and A1 (all saved by the handler). */
#define RS232_CALL(helper) __asm__ volatile ("lea %c0.l,%%a0\n\t"                                                       \
                                             "lea %c1.l,%%a2\n\t"                                                       \
                                             "jsr %c2.l"                                                                \
                                             : : "i"(IOREC_RS232), "i"(MFP_GPIP), "i"(helper)                          \
                                             : "d0", "a0", "cc", "memory")

/* The transmitter primed when the USART can take a byte (TSR's empty bit, its sign). */
static inline __attribute__((always_inline)) void rs232_prime_if_empty(void)
{
    if ((int8_t)RS232_MFP(BX_MFP_TSR_OFFSET) < 0)
        RS232_CALL(BX_ROM_RS232_PRIME);
}

/* Is the input ring full — its tail, wrapped, on the head? */
static inline __attribute__((always_inline)) int rs232_ring_full(void)
{
    uint16_t tail = (uint16_t)RS232_WORD(IOREC_TAIL) + 1;

    if (tail >= (uint16_t)RS232_WORD(IOREC_SIZE))
        tail = 0;
    return tail == (uint16_t)RS232_WORD(IOREC_HEAD);
}

/* The byte (D1) into the ring: the ROM's ring_put ($fc2878, D0 the byte, A0 the IOREC; it changes D1 and A1). */
#define RS232_RING_PUT(byte) __asm__ volatile ("move.b %0,%%d0\n\t"                                                  \
                                               "lea %c1.l,%%a0\n\t"                                                  \
                                               "jsr %c2.l"                                                              \
                                               : : "d"(byte), "i"(IOREC_RS232), "i"(BX_ROM_RS232_RING_PUT)             \
                                               : "d0", "a0", "cc", "memory")

/* The ring's fill at or over its high water (the size added where the tail has wrapped under the head). */
static inline __attribute__((always_inline)) int rs232_at_high_water(void)
{
    int16_t fill = RS232_WORD(IOREC_TAIL) - RS232_WORD(IOREC_HEAD);

    if (fill < 0)
        fill += RS232_WORD(IOREC_SIZE);
    return fill >= RS232_WORD(BX_IOREC_HIGH_WATER);
}

/* Past the high water under a flow mode, the far end held off once: RTS set under RTS/CTS, else an XOFF made pending and
 * the transmitter primed if it can take it. */
static inline __attribute__((always_inline)) void rs232_hold_off(void)
{
    if (RS232_BYTE(BX_IOREC_FLOW_MODE) == 0 || !rs232_at_high_water() || RS232_BYTE(BX_IOREC_LOCAL_STOPPED))
        return;
    RS232_BYTE(BX_IOREC_LOCAL_STOPPED) = (int8_t)BX_IOREC_FLAG_SET;
    if (!(RS232_BYTE(BX_IOREC_FLOW_MODE) & 1 << BX_FLOW_XON_XOFF_BIT)) {
        RS232_CALL(BX_ROM_RS232_RTS_SET);
        return;
    }
    RS232_BYTE(BX_IOREC_PENDING) = CON_DC3;
    rs232_prime_if_empty();
}

/* $fc26f6 — receive buffer full: RSR kept, the byte read; under XON/XOFF an XOFF stops the remote, an XON resumes it (and
 * primes an idle transmitter); any other byte into the ring unless full, then the hold-off. */
void __attribute__((interrupt_handler)) bx_rs232_receive(void)
{
    register uint8_t byte __asm__("d1");           /* the received byte, held across the tests in D1 (saved; GCC's D0 free) */

    RS232_SAVE();
    RS232_BYTE(BX_IOREC_RSR_KEPT) = (int8_t)RS232_MFP(BX_MFP_RSR_OFFSET);
    byte = RS232_MFP(BX_MFP_UDR_OFFSET);
    if (RS232_BYTE(BX_IOREC_FLOW_MODE) & 1 << BX_FLOW_XON_XOFF_BIT) {
        if (byte == CON_DC3) {
            RS232_BYTE(BX_IOREC_REMOTE_STOPPED) = (int8_t)BX_IOREC_FLAG_SET;
            goto done;
        }
        if (byte == CON_DC1) {
            RS232_BYTE(BX_IOREC_REMOTE_STOPPED) = 0;
            rs232_prime_if_empty();
            goto done;
        }
    }
    if (!rs232_ring_full()) {
        RS232_RING_PUT(byte);
        rs232_hold_off();
    }
done:
    RS232_MFP(BX_MFP_ISRA_OFFSET) &= (uint8_t)~(1 << BX_ISRA_RECEIVE_BIT);
    RS232_RESTORE();
}

/* $fc2794 — transmit buffer empty: the transmitter primed. */
void __attribute__((interrupt_handler)) bx_rs232_transmit(void)
{
    RS232_SAVE();
    RS232_CALL(BX_ROM_RS232_PRIME);
    RS232_MFP(BX_MFP_ISRA_OFFSET) &= (uint8_t)~(1 << BX_ISRA_TRANSMIT_BIT);
    RS232_RESTORE();
}

/* $fc27ae — CTS: under RTS/CTS the line high stops the remote (the edge to falling), low resumes it (the edge to rising,
 * an idle transmitter primed). */
void __attribute__((interrupt_handler)) bx_rs232_cts(void)
{
    RS232_SAVE();
    if (RS232_BYTE(BX_IOREC_FLOW_MODE) & 1 << BX_FLOW_RTS_CTS_BIT) {
        if (RS232_MFP(BX_MFP_GPIP_OFFSET) & 1 << BX_MFP_GPIP_CTS_BIT) {
            RS232_BYTE(BX_IOREC_REMOTE_STOPPED) = (int8_t)BX_IOREC_FLAG_SET;
            RS232_MFP(BX_MFP_AER_OFFSET) &= (uint8_t)~(1 << BX_MFP_GPIP_CTS_BIT);
        } else {
            RS232_BYTE(BX_IOREC_REMOTE_STOPPED) = 0;
            RS232_MFP(BX_MFP_AER_OFFSET) |= 1 << BX_MFP_GPIP_CTS_BIT;
            rs232_prime_if_empty();
        }
    }
    RS232_MFP(BX_MFP_ISRB_OFFSET) &= (uint8_t)~(1 << BX_ISRB_CTS_BIT);
    RS232_RESTORE();
}

/* $fc27fa — receive error: RSR kept, UDR drained. */
void __attribute__((interrupt_handler)) bx_rs232_receive_error(void)
{
    RS232_BYTE(BX_IOREC_RSR_KEPT) = (int8_t)RS232_MFP(BX_MFP_RSR_OFFSET);
    (void)RS232_MFP(BX_MFP_UDR_OFFSET);
    RS232_MFP(BX_MFP_ISRA_OFFSET) &= (uint8_t)~(1 << BX_ISRA_RECEIVE_ERROR_BIT);
}

/* $fc281c — transmit error: TSR kept. */
void __attribute__((interrupt_handler)) bx_rs232_transmit_error(void)
{
    RS232_BYTE(BX_IOREC_TSR_KEPT) = (int8_t)RS232_MFP(BX_MFP_TSR_OFFSET);
    RS232_MFP(BX_MFP_ISRA_OFFSET) &= (uint8_t)~(1 << BX_ISRA_TRANSMIT_ERROR_BIT);
}
#endif /* BX_RS232_C_TWIN */

#ifdef BX_CRASH_C_TWIN
/* BX7's crash entry body SHIPS AS THE ROM'S BYTES, `crash.S` (R-BX-3; R-BX7-1: reached through the jump at $fc0b54,
 * behind the ROM's own `bsr.s` / `nop`). What follows is its C TWIN, built into `build/bx/twin.elf` beside the others
 * (BX_CRASH_C_TWIN: the Makefile's BX_TWIN rule defines all four), held to the same rows, priced by nothing. Its first
 * acts have no C: the pop of the `bsr`'s return (the vector number in its top byte), the `movem` of every register
 * (A7 among them) and the USP — asm, before GCC touches a register; Pterm0's trap and the reset after it are asm too. */
#define CRASH_LONG(at) (*(volatile uint32_t *)(at))
#define CRASH_BYTE(at) (*(volatile uint8_t *)(at))

void __attribute__((noreturn)) bx_crash(void)
{
    register int16_t words __asm__("d0");          /* the stack words left to copy */
    register uint32_t bombs __asm__("d1");         /* the vector number less one: the drawer's count */
    register volatile uint16_t *dump __asm__("a0");
    register const uint16_t *stack __asm__("a1");

    __asm__ volatile ("move.l (%%sp)+,%c0.l\n\t"
                      "movem.l %%d0-%%a7,%c1.l\n\t"
                      "move.l %%usp,%%a0\n\t"
                      "move.l %%a0,%c2.l"
                      : : "i"(BX_CRASH_PC), "i"(BX_CRASH_REGISTERS), "i"(BX_CRASH_USP) : "a0", "memory");
    __asm__ volatile ("movea.l %%sp,%0" : "=a"(stack));
    dump = (volatile uint16_t *)BX_CRASH_STACK;
    words = BX_CRASH_STACK_WORDS - 1;
    do
        *dump++ = *stack++;
    while (--words != -1);
    CRASH_LONG(BX_CRASH_MAGIC_AT) = BX_CRASH_MAGIC;
    bombs = CRASH_BYTE(BX_CRASH_PC);
    bombs--;                                       /* the vector number 2..63 less one: the ROM's `subq.w` leaves the same */
    __asm__ volatile ("bsr.w bx_bomb_draw"
                      : "+d"(bombs) : : "d0", "d2", "d5", "d6", "d7", "a0", "a1", "a2", "cc", "memory");
    CRASH_LONG(SYSVAR_SAVPTR) = BOOT_SAVE_AREA_TOP;
    __asm__ volatile ("move.w %0,-(%%sp)\n\t"
                      "clr.l -(%%sp)\n\t"
                      "trap #1\n\t"
                      "jmp %c1.l"
                      : : "i"(BX_CRASH_PTERM_WORD), "i"(ROM_RESET_ENTRY) : "memory");
    __builtin_unreachable();
}
#endif /* BX_CRASH_C_TWIN */
#endif
