/* $fc31fa — Prtblk (XBIOS $24), boot PB2 (R-PB-1..6, R-PB2-1): THE BX PRODUCT'S SECOND TRANSLATION UNIT, at the target ABI
 * (R-PB-1: a frame allowed, the callee-saved registers saved), linked into the same product by its own rule (`make bx`),
 * reached through the 6-byte `jmp` laid at `$fc31fa`. It calls PB1's put_char / put_string BY THEIR SYMBOLS (the same
 * product: no hop through the laid jumps, which stay for the ROM's other caller, scr_dump's default).
 *
 * The block (`BX_PRTBLK_BLOCK`, its caller's 30 bytes) printed in text mode (height 0: its bytes as they are) or as
 * graphics: the source's pixels reduced to dots by the palette and the halftone masks, a band of rows at a time, each
 * column's dots transposed into printer bytes behind an escape, the line feeds after.
 *
 * THE CONTRACT (R-BX1-6 as R-PB2-1 narrows it):
 *   * EVERY STATIC THE ROM'S, AT ITS ADDRESS: Alcyon kept Prtblk's values in RAM statics, so ours keeps them there, each
 *     stored as the ROM stores it (the megabyte held, and the set of addresses stored). Every access is volatile: an
 *     Alt-Help schedule writes `_dumpflg` at its Nth read, so each read the ROM makes is made, in its order.
 *   * D1 / D2 / A0 / A1 / A2 FIXED (`BX_PRTBLK_CFLAGS`): GCC never touches them, so each is what the ROM leaves where the
 *     ROM's value is its callees' (the drivers', put_string's A0) or the caller's. D1 and A1 are MASKED on the rows where
 *     the ROM's are its own internal values (R-PB2-1: XBIOS trap scratch, Prtblk's internal D1/A1) — nowhere else.
 *   * D0 THE ROM'S, ITS HIGH WORD INCLUDED: every op on the ROM's path into a helper moves a word or a byte, so its high
 *     word is the last helper's answer's (the entry's, or the port flag's `moveq #1`, before the first): carried into each
 *     helper and out (`clr.w d0`). Graphics carry the last answer; on AUX: graphics (unpinned, R-PB-6) the ROM's carries
 *     its scratch arithmetic's high word instead — never on a held row (the printer's driver writes D0 whole).
 *   * THE FLAGS THE ROM'S: its every exit is `tst.l (sp)+` of its ARGUMENT SLOT, the long at its (sp) (the saved D5's at
 *     entry; a string's address after a put_string; a character's word over the low word left after a put_char) — so
 *     ours pushes THAT long as each helper's argument (the helpers read only their own bytes of it) and leaves on its
 *     `tst.l` (X the last X-setting instruction's, as the ROM's: no C after it sets X — so a refusal travels up as the
 *     helper's answer WORD or a constant, `Refusal`, never a computed C truth value, whose `sne / neg` would set it).
 *   * The ROM's data read where it lies: the default masks' address is stored in the block, and the escapes' ends are
 *     what put_string leaves in A0.
 */
/* TARGET ONLY (as `bx.c`): off target the file is empty — the host's sweeps compile every source. */
#ifndef RECREATE_HOST_DIFFERENTIAL
#include <stdint.h>

#include "addrs.h"
#include "bios/bx.h"
#include "m68k_idioms.h"

#define BYTE(address) (*(volatile int8_t *)(address))
#define FLAG(address) (*(volatile uint8_t *)(address))
#define WORD(address) (*(volatile int16_t *)(address))
#define UWORD(address) (*(volatile uint16_t *)(address))
#define LONG(address) (*(volatile uint32_t *)(address))
#define WORD_AT(table, index) (((volatile int16_t *)(table))[(index)])

/* R-PB2-3 as amended by R-PB3-8: the block copied byte by byte, `move.b` / `subq.w` / `bne`, the count going down by
 * `subq` as the ROM's does (`$fc3212`) — GCC's own loop costs 38 cycles a byte to the ROM's 30, this 26. Not `dbf`: the
 * ROM's last pass (1 -> 0) leaves X clear, and the refusals that follow test with `cmpi`/`tst` only, so a caller's X (the
 * default's DRAFT bit) must not come out of them (review RPB3's B1). */
#define COPY_BYTES(destination, source, bytes)                                                                          \
    do {                                                                                                                \
        volatile int8_t *copy_to = (destination);                                                                       \
        const uint8_t *copy_from = (source);                                                                            \
        int16_t copy_passes = (int16_t)(bytes);                                                                         \
                                                                                                                        \
        __asm__ volatile ("1: move.b (%1)+,(%0)+\n\t"                                                                   \
                          "subq.w #1,%2\n\t"                                                                            \
                          "bne.s 1b"                                                                                    \
                          : "+a"(copy_to), "+a"(copy_from), "+d"(copy_passes) : : "cc", "memory");                      \
    } while (0)

/* The helpers' call, Alcyon's way — THE ONE CALL IDIOM: the argument slot pushed, the call, the pop. D0 goes in live:
 * PB1's helpers carry its high word as the ROM's do, and answer in it. What they change beside it is the fixed registers
 * (the drivers' D1 / D2 / A1 / A2, the outputs' A0), which this file never holds anything in. */
#define CALL_HELPER(helper, slot, d0)                                                                                   \
    __asm__ volatile ("move.l %1,-(%%sp)\n\t"                                                                           \
                      "jbsr " #helper "\n\t"                                                                            \
                      "addq.l #4,%%sp"                                                                                  \
                      : "+d"(d0) : "g"(slot) : "cc", "memory")

/* What the ROM's calls leave beside their answer, carried call to call: D0 (its high word the last answer's) and the
 * ARGUMENT SLOT (the contract above). */
typedef struct {
    uint32_t d0;
    uint32_t slot;
} Calls;

/* A helper's REFUSAL: its answer's low word, not 0 when refused — carried up as that word or as a constant 1 (a `moveq`,
 * which sets no X), never as a C truth value computed from it: that costs an `sne / neg`, whose X the ROM's exit after a
 * refusal (no X-setter past the helper) would not have. */
typedef uint16_t Refusal;

static inline __attribute__((always_inline)) Refusal called(Calls *calls, uint32_t answer)
{
    calls->d0 = answer;
    return (Refusal)answer;
}

/* put_char: Alcyon's word into the slot's high word (`move.w d0,(sp)`: the byte sign-extended), its low word left. */
static inline __attribute__((always_inline)) Refusal put_char(Calls *calls, int8_t character)
{
    register uint32_t answer __asm__("d0") = calls->d0;

    calls->slot = (uint32_t)(uint16_t)(int16_t)character << ALCYON_WORD_SHIFT | (calls->slot & WORD_MASK);
    CALL_HELPER(bx_prtblk_put_char, calls->slot, answer);
    return called(calls, answer);
}

/* put_string: the string's address the whole slot (`move.l #string,(sp)`). */
static inline __attribute__((always_inline)) Refusal put_string(Calls *calls, uint32_t string)
{
    register uint32_t answer __asm__("d0") = calls->d0;

    calls->slot = string;
    CALL_HELPER(bx_prtblk_put_string, calls->slot, answer);
    return called(calls, answer);
}

/* Every exit, the ROM's: D0 as given, the flags `tst.l` of the slot's (THE FLAG CONTRACT: the one instruction, its
 * operand our own model's). */
static inline __attribute__((always_inline)) uint32_t leave(const Calls *calls, uint32_t d0)
{
    register uint32_t answer __asm__("d0") = d0;

    __asm__ volatile ("tst.l %1" : "+d"(answer) : "d"(calls->slot) : "cc");
    return answer;
}

/* The dump ended by a refusal: the ROM's `move.w #-1,_dumpflg` / `moveq #-1,d0`. */
static inline __attribute__((always_inline)) uint32_t refuse(const Calls *calls)
{
    WORD(BX_PRTBLK_DUMPFLG) = BX_PRTBLK_DONE;
    return leave(calls, (uint32_t)BX_PRTBLK_FAILED);
}

#define COLOUR_PASSES() (FLAG(BX_PRTBLK_COLOUR) && !FLAG(BX_PRTBLK_HIGH))

/* The rows the band holds: a full band's, or what is left of the block (`divu`: whether a full band's rows are left). */
static uint16_t rows_left(void)
{
    return (uint16_t)(UWORD(BX_PRTBLK_HEIGHT) - UWORD(BX_PRTBLK_ROW));
}

static int full_band_left(void)
{
    return quotient_word(m68k_divu_w(rows_left(), UWORD(BX_PRTBLK_BAND_ROWS))) != 0;
}

static void set_rows_here(void)
{
    WORD(BX_PRTBLK_ROWS_HERE) = full_band_left() ? WORD(BX_PRTBLK_BAND_ROWS) : (int16_t)rows_left();
}

/* The pixel's pen: its bit in each plane's word, the planes weighted 1, 2, 4, 8 — summed in `_pen` as the ROM does. */
static inline __attribute__((always_inline)) void read_pen(void)
{
    WORD(BX_PRTBLK_PEN) = 0;
    WORD(BX_PRTBLK_PLANE_BIT) = 1;
    LONG(BX_PRTBLK_PLANE_ADDRESS) = LONG(BX_PRTBLK_PIXEL_ADDRESS);
    for (int16_t plane = 0; plane < WORD(BX_PRTBLK_PLANES); plane++) {
        int16_t bit = (int16_t)((*(volatile int16_t *)LONG(BX_PRTBLK_PLANE_ADDRESS)
                                 >> (BX_PRTBLK_LAST_WORD_BIT - WORD(BX_PRTBLK_BIT))) & 1);

        WORD(BX_PRTBLK_PEN) += (int16_t)(bit * WORD(BX_PRTBLK_PLANE_BIT));
        LONG(BX_PRTBLK_PLANE_ADDRESS) += sizeof(int16_t);
        WORD(BX_PRTBLK_PLANE_BIT) <<= 1;
    }
}

static void next_pixel_row(void)
{
    LONG(BX_PRTBLK_PIXEL_ADDRESS) += (int32_t)(int16_t)(WORD(BX_PRTBLK_LINE_WORDS) * (int16_t)sizeof(int16_t));
}

static int16_t plane_bytes(void)
{
    return (int16_t)(WORD(BX_PRTBLK_PLANES) * (int16_t)sizeof(int16_t));
}

/* Palette, high res: the background pen, palette 0's bit 0. Else each of the 16 pens reduced: white no dots; colour its
 * top (+1), floor and hues over the floor; mono its luminance as the floor. */
static void reduce_palette(void)
{
    if (FLAG(BX_PRTBLK_HIGH)) {
        WORD(BX_PRTBLK_HIGH_BACKGROUND) = (int16_t)(*(volatile uint16_t *)LONG(BX_PRTBLK_PALETTE) & 1);
        return;
    }
    for (int16_t pen = 0; pen < BX_PRTBLK_PENS; pen++) {
        WORD(BX_PRTBLK_RGB) = (int16_t)(*(volatile uint16_t *)LONG(BX_PRTBLK_PALETTE) & BX_PRTBLK_RGB_MASK);
        LONG(BX_PRTBLK_PALETTE) += sizeof(int16_t);
        if (WORD(BX_PRTBLK_RGB) == BX_PRTBLK_RGB_MASK) {
            WORD_AT(BX_PRTBLK_PEN_FLOOR, pen) = BX_PRTBLK_WHITE_TOP;
            WORD_AT(BX_PRTBLK_PEN_HUES, pen) = BX_PRTBLK_ALL_HUES;
            WORD_AT(BX_PRTBLK_PEN_TOP, pen) = BX_PRTBLK_WHITE_TOP;
            continue;
        }
        WORD(BX_PRTBLK_BLUE) = WORD(BX_PRTBLK_RGB) & BX_PRTBLK_COMPONENT_MASK;
        WORD(BX_PRTBLK_GREEN) = (WORD(BX_PRTBLK_RGB) >> BX_PRTBLK_GREEN_SHIFT) & BX_PRTBLK_COMPONENT_MASK;
        WORD(BX_PRTBLK_RED) = (WORD(BX_PRTBLK_RGB) >> BX_PRTBLK_RED_SHIFT) & BX_PRTBLK_COMPONENT_MASK;
        if (!FLAG(BX_PRTBLK_COLOUR)) {
            int16_t weighted = (int16_t)(WORD(BX_PRTBLK_RED) * BX_PRTBLK_RED_WEIGHT + WORD(BX_PRTBLK_GREEN) * BX_PRTBLK_GREEN_WEIGHT
                                         + WORD(BX_PRTBLK_BLUE) * BX_PRTBLK_BLUE_WEIGHT);

            WORD_AT(BX_PRTBLK_PEN_FLOOR, pen) = quotient_word(m68k_divs_w((uint32_t)(int32_t)weighted, BX_PRTBLK_PERCENT));
            WORD_AT(BX_PRTBLK_PEN_HUES, pen) = BX_PRTBLK_ALL_HUES;
            WORD_AT(BX_PRTBLK_PEN_TOP, pen) = BX_PRTBLK_WHITE_TOP;
            continue;
        }
        /* The top and the floor each built in its table, a component at a time (the ROM's stores). */
        WORD_AT(BX_PRTBLK_PEN_TOP, pen) = WORD(BX_PRTBLK_RED);
        if (WORD_AT(BX_PRTBLK_PEN_TOP, pen) < WORD(BX_PRTBLK_GREEN))
            WORD_AT(BX_PRTBLK_PEN_TOP, pen) = WORD(BX_PRTBLK_GREEN);
        if (WORD_AT(BX_PRTBLK_PEN_TOP, pen) < WORD(BX_PRTBLK_BLUE))
            WORD_AT(BX_PRTBLK_PEN_TOP, pen) = WORD(BX_PRTBLK_BLUE);
        WORD_AT(BX_PRTBLK_PEN_TOP, pen) += 1;
        WORD_AT(BX_PRTBLK_PEN_FLOOR, pen) = WORD(BX_PRTBLK_RED);
        if (WORD_AT(BX_PRTBLK_PEN_FLOOR, pen) > WORD(BX_PRTBLK_GREEN))
            WORD_AT(BX_PRTBLK_PEN_FLOOR, pen) = WORD(BX_PRTBLK_GREEN);
        if (WORD_AT(BX_PRTBLK_PEN_FLOOR, pen) > WORD(BX_PRTBLK_BLUE))
            WORD_AT(BX_PRTBLK_PEN_FLOOR, pen) = WORD(BX_PRTBLK_BLUE);
        WORD(BX_PRTBLK_RED) = (int16_t)(WORD(BX_PRTBLK_RED) - (WORD_AT(BX_PRTBLK_PEN_FLOOR, pen) + 1)) > 0;
        WORD(BX_PRTBLK_GREEN) = (int16_t)(WORD(BX_PRTBLK_GREEN) - (WORD_AT(BX_PRTBLK_PEN_FLOOR, pen) + 1)) > 0;
        WORD(BX_PRTBLK_BLUE) = (int16_t)(WORD(BX_PRTBLK_BLUE) - (WORD_AT(BX_PRTBLK_PEN_FLOOR, pen) + 1)) > 0;
        WORD_AT(BX_PRTBLK_PEN_HUES, pen) = (int16_t)(WORD(BX_PRTBLK_RED) * BX_PRTBLK_RED_HUE
                                                     + WORD(BX_PRTBLK_GREEN) * BX_PRTBLK_GREEN_HUE + WORD(BX_PRTBLK_BLUE));
    }
}

/* The geometry: planes, the band's rows and a column's printer bytes per resolution; the line and band in words; the
 * first band's address and first bit. */
static void set_geometry(void)
{
    if (FLAG(BX_PRTBLK_LOW)) {
        WORD(BX_PRTBLK_BYTES_PER_COLUMN) = BX_PRTBLK_LOW_COLUMN_BYTES;
        WORD(BX_PRTBLK_BAND_ROWS) = BX_PRTBLK_COLOUR_ROWS;
        WORD(BX_PRTBLK_PLANES) = BX_PRTBLK_LOW_PLANES;
    } else if (FLAG(BX_PRTBLK_MEDIUM)) {
        WORD(BX_PRTBLK_BYTES_PER_COLUMN) = BX_PRTBLK_COLUMN_BYTES;
        WORD(BX_PRTBLK_PLANES) = BX_PRTBLK_MEDIUM_PLANES;
        WORD(BX_PRTBLK_BAND_ROWS) = BX_PRTBLK_COLOUR_ROWS;
    } else {
        WORD(BX_PRTBLK_PLANES) = BX_PRTBLK_HIGH_PLANES;
        WORD(BX_PRTBLK_BAND_ROWS) = BX_PRTBLK_DOT_ROWS;
        WORD(BX_PRTBLK_BYTES_PER_COLUMN) = BX_PRTBLK_COLUMN_BYTES;
    }
    WORD(BX_PRTBLK_BYTES_PER_COLUMN) = quotient_word(m68k_divs_w((uint32_t)(int32_t)WORD(BX_PRTBLK_BYTES_PER_COLUMN),
                                                                 FLAG(BX_PRTBLK_EPSON) ? BX_PRTBLK_EPSON_HALVES : 1));
    WORD(BX_PRTBLK_LINE_WORDS) = (int16_t)((uint16_t)((uint16_t)(UWORD(BX_PRTBLK_LEFT) + UWORD(BX_PRTBLK_WIDTH)
                                                                  + UWORD(BX_PRTBLK_RIGHT)) * UWORD(BX_PRTBLK_PLANES))
                                           >> 4);
    WORD(BX_PRTBLK_BAND_WORDS) = (int16_t)(WORD(BX_PRTBLK_LINE_WORDS) * WORD(BX_PRTBLK_BAND_ROWS));
    LONG(BX_PRTBLK_BAND_ADDRESS) = LONG(BX_PRTBLK_SOURCE) & ~(uint32_t)1;
    WORD(BX_PRTBLK_FIRST_BIT) = (int16_t)(LONG(BX_PRTBLK_SOURCE) == LONG(BX_PRTBLK_BAND_ADDRESS)
                                          ? UWORD(BX_PRTBLK_OFFSET) : UWORD(BX_PRTBLK_OFFSET) + BX_PRTBLK_ODD_SOURCE_BITS);
}

/* The default masks' trim: from the block's right edge leftward, the columns whose every row is blank (high res: the pen
 * NOT the background's; else a pen with no dots) are dropped from the band's count. */
static void trim_blank_columns(void)
{
    FLAG(BX_PRTBLK_BLANK) = 1;
    LONG(BX_PRTBLK_COLUMN_ADDRESS) = LONG(BX_PRTBLK_BAND_ADDRESS)
                                     + (uint16_t)((uint16_t)(((uint16_t)(UWORD(BX_PRTBLK_WIDTH) * UWORD(BX_PRTBLK_PLANES))
                                                              >> 4) - UWORD(BX_PRTBLK_PLANES)) << 1);
    WORD(BX_PRTBLK_BIT) = (int16_t)(BX_PRTBLK_LAST_WORD_BIT - (UWORD(BX_PRTBLK_WIDTH) & BX_PRTBLK_LAST_WORD_BIT));
    WORD(BX_PRTBLK_COLUMNS) = WORD(BX_PRTBLK_WIDTH);
    for (; WORD(BX_PRTBLK_COLUMNS) > 0; WORD(BX_PRTBLK_COLUMNS)--) {
        set_rows_here();
        LONG(BX_PRTBLK_PIXEL_ADDRESS) = LONG(BX_PRTBLK_COLUMN_ADDRESS);
        for (int16_t row = 0; row < WORD(BX_PRTBLK_ROWS_HERE); row++) {
            read_pen();
            if (FLAG(BX_PRTBLK_HIGH) ? WORD(BX_PRTBLK_PEN) == WORD(BX_PRTBLK_HIGH_BACKGROUND)
                                     : WORD_AT(BX_PRTBLK_PEN_FLOOR, WORD(BX_PRTBLK_PEN)) != BX_PRTBLK_WHITE_TOP) {
                FLAG(BX_PRTBLK_BLANK) = 0;
                return;
            }
            next_pixel_row();
        }
        if (--WORD(BX_PRTBLK_BIT) < 0) {
            LONG(BX_PRTBLK_COLUMN_ADDRESS) -= (int32_t)plane_bytes();
            WORD(BX_PRTBLK_BIT) = BX_PRTBLK_LAST_WORD_BIT;
        }
    }
}

/* The column's dots: each row's pen through the masks (high res: the first mask byte where the pen is the background's;
 * else the floor's pair, two dot rows a pixel row, its hues and top kept for the colour pass). */
static void column_dots(void)
{
    for (int16_t row = 0; row < BX_PRTBLK_DOT_ROWS; row++)
        BYTE(BX_PRTBLK_DOTS + row) = 0;
    for (int16_t row = 0; row < BX_PRTBLK_COLOUR_ROWS; row++) {
        WORD_AT(BX_PRTBLK_ROW_HUES, row) = BX_PRTBLK_ALL_HUES;
        WORD_AT(BX_PRTBLK_ROW_TOP, row) = BX_PRTBLK_WHITE_TOP;
    }
    set_rows_here();
    if (full_band_left()) {
        WORD(BX_PRTBLK_ROWS_HERE) = WORD(BX_PRTBLK_BAND_ROWS);
    } else {
        WORD(BX_PRTBLK_ROWS_HERE) = (int16_t)rows_left();
        FLAG(BX_PRTBLK_FIRST_BAND) = 0;
    }
    LONG(BX_PRTBLK_PIXEL_ADDRESS) = LONG(BX_PRTBLK_COLUMN_ADDRESS);
    for (int16_t row = 0; row < WORD(BX_PRTBLK_ROWS_HERE); row++) {
        read_pen();
        if (FLAG(BX_PRTBLK_HIGH)) {
            BYTE(BX_PRTBLK_DOTS + row) = WORD(BX_PRTBLK_PEN) == WORD(BX_PRTBLK_HIGH_BACKGROUND)
                                         ? *(volatile int8_t *)LONG(BX_PRTBLK_MASKS) : 0;
        } else {
            volatile int8_t *pair = (volatile int8_t *)LONG(BX_PRTBLK_MASKS)
                                    + 2 * WORD_AT(BX_PRTBLK_PEN_FLOOR, WORD(BX_PRTBLK_PEN));

            BYTE(BX_PRTBLK_DOTS + 2 * row) = pair[0];
            BYTE(BX_PRTBLK_DOTS + 2 * row + 1) = pair[1];
            WORD_AT(BX_PRTBLK_ROW_HUES, row) = WORD_AT(BX_PRTBLK_PEN_HUES, WORD(BX_PRTBLK_PEN));
            WORD_AT(BX_PRTBLK_ROW_TOP, row) = WORD_AT(BX_PRTBLK_PEN_TOP, WORD(BX_PRTBLK_PEN));
        }
        next_pixel_row();
    }
}

/* The colour pass over the column's rows: a row the pass's ribbon does not print is left out (yellow: an odd hue — blue in
 * it; magenta: hues 2, 3, 6, 7; cyan: over 3), but a red-and-green row (6) darker than white keeps one dot of each pair
 * instead; then the row's top dots are added. The ROM's tests, in its order. */
static void colour_pass(void)
{
    for (int16_t row = 0; row < WORD(BX_PRTBLK_ROWS_HERE); row++) {
        int16_t hues = WORD_AT(BX_PRTBLK_ROW_HUES, row);
        int dark_red_green = hues == (BX_PRTBLK_RED_HUE | BX_PRTBLK_GREEN_HUE)
                             && WORD_AT(BX_PRTBLK_ROW_TOP, row) < BX_PRTBLK_WHITE_TOP;
        volatile int8_t *pair = &BYTE(BX_PRTBLK_DOTS + 2 * row);

        FLAG(BX_PRTBLK_SKIP) = 0;
        if (WORD(BX_PRTBLK_COLOUR_PASS) == BX_PRTBLK_YELLOW_PASS) {
            if (remainder_word(m68k_divs_w((uint32_t)(int32_t)hues, 2)))
                FLAG(BX_PRTBLK_SKIP) = 1;
        } else if (WORD(BX_PRTBLK_COLOUR_PASS) == BX_PRTBLK_MAGENTA_PASS) {
            if (dark_red_green) {
                pair[0] &= BX_PRTBLK_DARK_DOT_ONE;
                pair[1] &= BX_PRTBLK_DARK_DOT_OTHER;
            } else if (WORD_AT(BX_PRTBLK_ROW_HUES, row) == BX_PRTBLK_GREEN_HUE
                       || WORD_AT(BX_PRTBLK_ROW_HUES, row) == (BX_PRTBLK_GREEN_HUE | BX_PRTBLK_BLUE_HUE)
                       || WORD_AT(BX_PRTBLK_ROW_HUES, row) == (BX_PRTBLK_RED_HUE | BX_PRTBLK_GREEN_HUE)
                       || WORD_AT(BX_PRTBLK_ROW_HUES, row) == BX_PRTBLK_ALL_HUES) {
                FLAG(BX_PRTBLK_SKIP) = 1;      /* (the ROM's four compares, each a read: every hue with green in it) */
            }
        } else {
            if (dark_red_green) {
                pair[0] &= BX_PRTBLK_DARK_DOT_OTHER;
                pair[1] &= BX_PRTBLK_DARK_DOT_ONE;
            } else if (WORD_AT(BX_PRTBLK_ROW_HUES, row) > (BX_PRTBLK_GREEN_HUE | BX_PRTBLK_BLUE_HUE)) {
                FLAG(BX_PRTBLK_SKIP) = 1;
            }
        }
        if (FLAG(BX_PRTBLK_SKIP)) {
            pair[0] = 0;
            pair[1] = 0;
        }
        volatile int8_t *top = (volatile int8_t *)LONG(BX_PRTBLK_MASKS) + 2 * WORD_AT(BX_PRTBLK_ROW_TOP, row);

        pair[0] = (int8_t)(pair[0] | top[0]);
        pair[1] = (int8_t)(pair[1] | top[1]);
    }
}

/* The column's printer bytes: for each of its bits, the eight dot rows' bits weighted 128 down to 1. */
static Refusal send_column(Calls *calls)
{
    for (int16_t bit = BX_PRTBLK_FIRST_OUT_BIT; bit < WORD(BX_PRTBLK_BYTES_PER_COLUMN) + BX_PRTBLK_FIRST_OUT_BIT; bit++) {
        BYTE(BX_PRTBLK_OUT_BYTE) = 0;
        WORD(BX_PRTBLK_OUT_WEIGHT) = BX_PRTBLK_TOP_WEIGHT;
        for (int16_t row = 0; row < BX_PRTBLK_DOT_ROWS; row++) {
            int16_t dot = (int16_t)(((int16_t)BYTE(BX_PRTBLK_DOTS + row) >> (BX_PRTBLK_LAST_DOT_BIT - bit)) & 1);

            BYTE(BX_PRTBLK_OUT_BYTE) = (int8_t)(BYTE(BX_PRTBLK_OUT_BYTE) + (int8_t)(dot * WORD(BX_PRTBLK_OUT_WEIGHT)));
            WORD(BX_PRTBLK_OUT_WEIGHT) = quotient_word(m68k_divs_w((uint32_t)(int32_t)WORD(BX_PRTBLK_OUT_WEIGHT), 2));
        }
        Refusal refusal = put_char(calls, BYTE(BX_PRTBLK_OUT_BYTE));

        if (refusal)
            return refusal;
        FLAG(BX_PRTBLK_ODD) = !FLAG(BX_PRTBLK_ODD);
    }
    if (FLAG(BX_PRTBLK_EPSON) && FLAG(BX_PRTBLK_ODD))
        return put_char(calls, BYTE(BX_PRTBLK_OUT_BYTE));
    return 0;
}

/* The graphics escape's count: the band's columns times a column's bytes (Epson: half again). */
static void set_count(void)
{
    int16_t count = (int16_t)(WORD(BX_PRTBLK_COLUMNS) * WORD(BX_PRTBLK_BYTES_PER_COLUMN));

    uint32_t in_bytes;

    count = (int16_t)(count + (FLAG(BX_PRTBLK_EPSON) ? quotient_word(m68k_divs_w((uint32_t)(int32_t)count, 2)) : 0));
    in_bytes = m68k_divs_w((uint32_t)(int32_t)count, BX_PRTBLK_COUNT_BASE);
    BYTE(BX_PRTBLK_COUNT_LOW) = (int8_t)remainder_word(in_bytes);
    BYTE(BX_PRTBLK_COUNT_HIGH) = (int8_t)quotient_word(in_bytes);
}

static uint32_t colour_escape(void)
{
    return WORD(BX_PRTBLK_COLOUR_PASS) == BX_PRTBLK_YELLOW_PASS ? BX_ROM_PRTBLK_YELLOW
           : WORD(BX_PRTBLK_COLOUR_PASS) == BX_PRTBLK_MAGENTA_PASS ? BX_ROM_PRTBLK_MAGENTA : BX_ROM_PRTBLK_CYAN;
}

/* One pass over the band: its colour (if any), the graphics escape and its count, each column's bytes, CR. */
static Refusal print_pass(Calls *calls)
{
    if (COLOUR_PASSES() && put_string(calls, colour_escape()))
        return 1;
    if (put_string(calls, FLAG(BX_PRTBLK_EPSON) ? BX_ROM_PRTBLK_EPSON_DOTS : BX_ROM_PRTBLK_ATARI_DOTS)
        || put_char(calls, BYTE(BX_PRTBLK_COUNT_LOW)) || put_char(calls, BYTE(BX_PRTBLK_COUNT_HIGH)))
        return 1;
    FLAG(BX_PRTBLK_ODD) = 1;
    LONG(BX_PRTBLK_COLUMN_ADDRESS) = LONG(BX_PRTBLK_BAND_ADDRESS);
    WORD(BX_PRTBLK_BIT) = WORD(BX_PRTBLK_FIRST_BIT);
    for (WORD(BX_PRTBLK_COLUMN) = 0; WORD(BX_PRTBLK_COLUMN) < WORD(BX_PRTBLK_COLUMNS); WORD(BX_PRTBLK_COLUMN)++) {
        column_dots();
        if (COLOUR_PASSES())
            colour_pass();
        if (send_column(calls))
            return 1;
        if (++WORD(BX_PRTBLK_BIT) > BX_PRTBLK_LAST_WORD_BIT) {
            LONG(BX_PRTBLK_COLUMN_ADDRESS) += (int32_t)plane_bytes();
            WORD(BX_PRTBLK_BIT) = 0;
        }
    }
    return put_char(calls, BX_PRTBLK_CARRIAGE_RETURN);
}

/* A line spacing escape and its line feed. */
static Refusal feed(Calls *calls, uint32_t spacing)
{
    Refusal refusal = put_string(calls, spacing);

    return refusal ? refusal : put_char(calls, BX_PRTBLK_LINE_FEED);
}

/* A short band's line feeds: Epson's six a row less three, Atari's four a row less two. */
static int16_t short_feeds(void)
{
    return FLAG(BX_PRTBLK_EPSON)
           ? (int16_t)(WORD(BX_PRTBLK_ROWS_HERE) * BX_PRTBLK_EPSON_LINES - BX_PRTBLK_EPSON_LINES_LESS)
           : (int16_t)(WORD(BX_PRTBLK_ROWS_HERE) * BX_PRTBLK_ATARI_LINES - BX_PRTBLK_ATARI_LINES_LESS);
}

/* One band: the trim (or the width), the count, each pass and its feed, the band's feeds. */
static Refusal print_band(Calls *calls)
{
    if (FLAG(BX_PRTBLK_DEFAULT_MASKS))
        trim_blank_columns();
    else
        WORD(BX_PRTBLK_COLUMNS) = WORD(BX_PRTBLK_WIDTH);
    set_count();
    for (WORD(BX_PRTBLK_PASS) = 0; (FLAG(BX_PRTBLK_FINAL) ? 1 : BX_PRTBLK_DRAFT_PASSES) > WORD(BX_PRTBLK_PASS);
         WORD(BX_PRTBLK_PASS)++) {
        for (WORD(BX_PRTBLK_COLOUR_PASS) = 0; (COLOUR_PASSES() ? BX_PRTBLK_COLOUR_PASSES : 1) > WORD(BX_PRTBLK_COLOUR_PASS);
             WORD(BX_PRTBLK_COLOUR_PASS)++)
            if (print_pass(calls))
                return 1;
        if (feed(calls, BX_ROM_PRTBLK_PASS_FEED))
            return 1;
    }
    if (FLAG(BX_PRTBLK_FINAL))
        for (int16_t feeds = 0; feeds < (FLAG(BX_PRTBLK_EPSON) ? BX_PRTBLK_EPSON_FINAL_FEEDS : 1); feeds++)
            if (feed(calls, BX_ROM_PRTBLK_FINAL_FEED))
                return 1;
    if (FLAG(BX_PRTBLK_FIRST_BAND))
        return feed(calls, BX_ROM_PRTBLK_BAND_FEED);
    for (int16_t feeds = 0; feeds < short_feeds(); feeds++)
        if (feed(calls, BX_ROM_PRTBLK_SHORT_FEED))
            return 1;
    return 0;
}

/* The block's checks and flags, the width clamp, the masks; -1 a refusal. */
static int set_up_graphics(void)
{
    if (UWORD(BX_PRTBLK_TYPE) > BX_PRTBLK_TYPE_EPSON || UWORD(BX_PRTBLK_DEST_RES) > BX_PRTBLK_DRAFT
        || UWORD(BX_PRTBLK_SOURCE_RES) > BX_PRTBLK_RES_HIGH || UWORD(BX_PRTBLK_OFFSET) > BX_PRTBLK_MAX_OFFSET)
        return BX_PRTBLK_FAILED;
    FLAG(BX_PRTBLK_LOW) = WORD(BX_PRTBLK_SOURCE_RES) == BX_PRTBLK_RES_LOW;
    FLAG(BX_PRTBLK_MEDIUM) = WORD(BX_PRTBLK_SOURCE_RES) == BX_PRTBLK_RES_MEDIUM;
    FLAG(BX_PRTBLK_HIGH) = WORD(BX_PRTBLK_SOURCE_RES) == BX_PRTBLK_RES_HIGH;
    FLAG(BX_PRTBLK_FINAL) = WORD(BX_PRTBLK_DEST_RES) == 0;
    FLAG(BX_PRTBLK_COLOUR) = WORD(BX_PRTBLK_TYPE) == BX_PRTBLK_TYPE_COLOUR;
    FLAG(BX_PRTBLK_DAISY) = WORD(BX_PRTBLK_TYPE) == BX_PRTBLK_TYPE_DAISY;
    FLAG(BX_PRTBLK_EPSON) = WORD(BX_PRTBLK_TYPE) == BX_PRTBLK_TYPE_EPSON;
    if (FLAG(BX_PRTBLK_DAISY))
        return BX_PRTBLK_FAILED;
    FLAG(BX_PRTBLK_FINAL) = FLAG(BX_PRTBLK_EPSON) && !FLAG(BX_PRTBLK_FINAL) ? 1 : BYTE(BX_PRTBLK_FINAL);
    if (FLAG(BX_PRTBLK_LOW) && UWORD(BX_PRTBLK_WIDTH) > BX_PRTBLK_LOW_COLUMNS) {
        WORD(BX_PRTBLK_RIGHT) += (int16_t)(UWORD(BX_PRTBLK_WIDTH) - BX_PRTBLK_LOW_COLUMNS);
        WORD(BX_PRTBLK_WIDTH) = BX_PRTBLK_LOW_COLUMNS;
    } else if (UWORD(BX_PRTBLK_WIDTH) > BX_PRTBLK_COLUMNS_LIMIT) {
        WORD(BX_PRTBLK_RIGHT) += (int16_t)(UWORD(BX_PRTBLK_WIDTH) - BX_PRTBLK_COLUMNS_LIMIT);
        WORD(BX_PRTBLK_WIDTH) = BX_PRTBLK_COLUMNS_LIMIT;
    }
    if (LONG(BX_PRTBLK_MASKS) == 0) {
        LONG(BX_PRTBLK_MASKS) = BX_ROM_PRTBLK_MASKS;
        FLAG(BX_PRTBLK_DEFAULT_MASKS) = 1;
    } else {
        FLAG(BX_PRTBLK_DEFAULT_MASKS) = 0;
    }
    return 0;
}

/* Text mode: the block's bytes as they are, one at a time while the dump runs; Alt-Help again stops it. Its count read
 * into D0's low word (`clr.w d0 / move.w width,d0`) before each, then counted down. */
static uint32_t print_text(Calls *calls)
{
    for (;;) {
        calls->d0 = HIGH_WORD(calls->d0) | UWORD(BX_PRTBLK_WIDTH);
        UWORD(BX_PRTBLK_WIDTH)--;
        if (!(uint16_t)calls->d0 || WORD(BX_PRTBLK_DUMPFLG) != BX_PRTBLK_DUMPING)
            break;
        int8_t character = *(volatile int8_t *)LONG(BX_PRTBLK_SOURCE);
        int refused = put_char(calls, character);

        LONG(BX_PRTBLK_SOURCE)++;
        if (refused)
            return refuse(calls);
    }
    WORD(BX_PRTBLK_DUMPFLG) = BX_PRTBLK_DONE;
    return leave(calls, HIGH_WORD(calls->d0));
}

uint32_t bx_prtblk(const uint8_t *block)
{
    register uint32_t entry_d0 __asm__("d0");
    register uint32_t entry_d5 __asm__("d5");
    Calls calls;

    /* The caller's D0 (its high word the ROM's word-sized moves keep) and D5 (the slot's first: the ROM's frame saves it
     * there, and its exit pops it unrestored). */
    __asm__ volatile ("" : "=d"(entry_d0), "=d"(entry_d5));
    calls.d0 = entry_d0;
    calls.slot = entry_d5;
    COPY_BYTES(&BYTE(BX_PRTBLK_BLOCK), block, BX_PRTBLK_BLOCK_BYTES);
    if (UWORD(BX_PRTBLK_PORT) > BX_PRTBLK_PORT_AUX)
        return refuse(&calls);
    calls.d0 = WORD(BX_PRTBLK_PORT) == BX_PRTBLK_PORT_PRINTER ? 1 : HIGH_WORD(calls.d0);
    FLAG(BX_PRTBLK_TO_PRINTER) = (uint8_t)calls.d0;
    if (WORD(BX_PRTBLK_HEIGHT) == 0)
        return print_text(&calls);
    if (set_up_graphics())
        return refuse(&calls);
    reduce_palette();
    set_geometry();
    FLAG(BX_PRTBLK_FIRST_BAND) = 1;
    for (WORD(BX_PRTBLK_ROW) = 0; UWORD(BX_PRTBLK_HEIGHT) > UWORD(BX_PRTBLK_ROW);
         WORD(BX_PRTBLK_ROW) += WORD(BX_PRTBLK_BAND_ROWS)) {
        if (WORD(BX_PRTBLK_DUMPFLG) != BX_PRTBLK_DUMPING)
            break;
        if (print_band(&calls))
            return refuse(&calls);
        LONG(BX_PRTBLK_BAND_ADDRESS) += (int32_t)(int16_t)(WORD(BX_PRTBLK_BAND_WORDS) * (int16_t)sizeof(int16_t));
    }
    put_string(&calls, BX_ROM_PRTBLK_TRAILER);
    if (COLOUR_PASSES())
        put_string(&calls, BX_ROM_PRTBLK_COLOUR_END);
    WORD(BX_PRTBLK_DUMPFLG) = BX_PRTBLK_DONE;
    return leave(&calls, HIGH_WORD(calls.d0));
}
#endif /* RECREATE_HOST_DIFFERENTIAL */
