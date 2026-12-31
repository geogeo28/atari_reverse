/* bombs.c — the crash entry's bomb drawer `$fc0ba6` in C, in the BX product (boot BX7; R-BX-3: "the bomb drawer … in C";
 * R-BX7-4, the user 2026-12-17: its three table reads ONE named inline idiom). Its own translation unit, compiled with
 * BX_CFLAGS and linked into both `bx.elf` and `twin.elf`: `bx.c`'s global register variables (D1-D5, A1-A5) reserve, for
 * the whole of that unit, registers this drawer's results must sit in. Called by name from `crash.S` and its C twin; a
 * jump laid at `$fc0ba6` reaches it too. */
/* TARGET ONLY (as `bx.c`): off target the file is empty — the host's sweeps compile every source. */
#ifndef RECREATE_HOST_DIFFERENTIAL
#include <stdint.h>

#include "addrs.h"
#include "bios/bx.h"

/* $fc0ba6 — the bomb drawer (boot BX7, R-BX-3: in C; R-BX7-4), called by the crash entry with D1.w the bombs less one:
 * 16 rows of them at mid-screen, each bomb one image word in every plane. Register-exact, its registers the ROM's at the
 * return (the crash entry's stop compares them): D0 the screen base, D2 / D5 / D6 -1 in their low words, D7 the mode
 * doubled, A0 / A2 the line past the last, A1 past the image. */
#define BOMB_TABLE_BYTES (BX_BOMB_TABLE_WORDS * 2)
#define SHIFTER_MODE_REGISTER (*(volatile uint8_t *)SHIFTER_RESOLUTION)
#define SHIFTER_BASE_HIGH_REGISTER (*(volatile uint8_t *)SHIFTER_BASE_HIGH)
#define SHIFTER_BASE_MID_REGISTER (*(volatile uint8_t *)SHIFTER_BASE_MID)
/* The drawer and its tables (the ROM's `$fc0bf4`, indexed by the mode doubled) each in a section of its own, linked one
 * after the other, inside the reach of PC_INDEXED's 8-bit displacement: the linker refuses a `R_68K_PC8` out of it, and
 * `test_bx` pins where they lie. */
#define BOMB_SECTION __attribute__((section(".text.bx_bomb_draw")))
#define BOMB_TABLES_SECTION __attribute__((section(".text.bx_bomb_tables")))
#define BOMB_OFFSETS 0                             /* the tables' order: the first word's offset... */
#define BOMB_PLANES 1                              /* ...the planes less one... */
#define BOMB_STRIDES 2                             /* ...the screen line's bytes */
#define BOMB_TABLE_ROWS 3
#define BOMB_LOW_PLANES_LESS_ONE 3                 /* each table's columns the modes: low, medium, high, reserved */
#define BOMB_MEDIUM_PLANES_LESS_ONE 1
#define BOMB_HIGH_PLANES_LESS_ONE 0
#define BOMB_COLOUR_LINE_BYTES 160
#define BOMB_MONO_LINE_BYTES 80
BOMB_TABLES_SECTION const int16_t bx_bomb_tables[BOMB_TABLE_ROWS][BX_BOMB_TABLE_WORDS] = {
    {BX_BOMB_SCREEN_OFFSET, BX_BOMB_SCREEN_OFFSET, BX_BOMB_SCREEN_OFFSET, BX_BOMB_SCREEN_OFFSET},
    {BOMB_LOW_PLANES_LESS_ONE, BOMB_MEDIUM_PLANES_LESS_ONE, BOMB_HIGH_PLANES_LESS_ONE, BOMB_HIGH_PLANES_LESS_ONE},
    {BOMB_COLOUR_LINE_BYTES, BOMB_COLOUR_LINE_BYTES, BOMB_MONO_LINE_BYTES, BOMB_MONO_LINE_BYTES}};
/* R-BX7-4 (the user 2026-12-17): ONE instruction `op` reading a table word at `index` PC-relative — `(d8,pc,Xn)`, which
 * GCC cannot emit for data and which needs no register (the ROM's drawer has none spare). */
#define PC_INDEXED(op, written, table, index, operand)                                                                 \
    __asm__ (op " bx_bomb_tables+%c1(%%pc,%2.w),%0" : written(operand) : "i"((table) * BOMB_TABLE_BYTES), "d"(index))

BOMB_SECTION void bx_bomb_draw(void)
{
    register uint32_t base __asm__("d0");
    register int16_t bombs __asm__("d1");          /* the bombs less one: the caller's, untouched */
    register int16_t bomb __asm__("d2");
    register int16_t plane __asm__("d5");
    register int16_t row __asm__("d6");            /* the rows left: the loop's (a `dbf` on the low word)... */
    register uint32_t row_whole __asm__("d6");     /* ...and D6 whole, the caller's high word kept as the ROM's `move.w` */
    register int16_t mode_doubled __asm__("d7");
    register uint16_t *screen __asm__("a0");
    register const uint16_t *image __asm__("a1");
    register uint16_t *line __asm__("a2");

    __asm__ volatile ("" : "+d"(bombs));            /* D1 handed in by the crash entry */
    mode_doubled = (int8_t)SHIFTER_MODE_REGISTER;
    mode_doubled &= GETREZ_MODE_MASK;
    mode_doubled += mode_doubled;
    base = SHIFTER_BASE_HIGH_REGISTER;
    base <<= 8;
    base |= SHIFTER_BASE_MID_REGISTER;
    base <<= 8;
    screen = (uint16_t *)base;
    PC_INDEXED("adda.w", "+a", BOMB_OFFSETS, mode_doubled, screen);
    image = (const uint16_t *)BX_ROM_BOMB_IMAGE;
    /* The ROM's `move.w #15,d6` keeps the crashed program's high word, which the stop holds with every register:
     * set on D6 whole, which GCC lowers to that `move.w`, then pinned to the loop's view (no instruction). */
    __asm__ volatile ("" : "+d"(row_whole));
    row_whole = (row_whole & 0xffff0000) | (BX_BOMB_ROWS - 1);
    __asm__ ("" : "=d"(row) : "0"(row_whole));     /* R-BX7-6 */
    do {
        bomb = bombs;
        line = screen;
        do {
            PC_INDEXED("move.w", "=d", BOMB_PLANES, mode_doubled, plane);
            do
                *screen++ = *image;
            while (--plane != -1);
        } while (--bomb != -1);
        image++;
        PC_INDEXED("adda.w", "+a", BOMB_STRIDES, mode_doubled, line);
        screen = line;
    } while (--row != -1);
    __asm__ ("" : : "d"(base), "d"(bomb), "d"(plane), "d"(row), "d"(mode_doubled), "a"(screen), "a"(image), "a"(line));
}
#endif /* RECREATE_HOST_DIFFERENTIAL */
