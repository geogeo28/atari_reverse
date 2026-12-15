/* bios/rtc.h — THE MEGA ST BATTERY CLOCK, an RP5C15 at $fffc20: its geometry, spelt ONCE (boot BX4a, ruling R-BX4a-2, the
 * user 2026-12-14), and its host cores of the BIOS's probe and read
 * (`static inline`, below: R-BX4a-5).
 *
 * Absent on every plain ST, the machine the snapshot was captured on among them. It sits on every other byte of the bus —
 * one register per ODD address — and holds one BCD digit per register. Read by three: GEMDOS's clock resync
 * (`src/gemdos/process.c`, through the cores below), the BX product's ports of the BIOS's routines (`src/bios/bx/bx.c`,
 * which share these constants and nothing else: their bodies are the ROM-entry form's, R-UD-14) and the cases that declare
 * the same registers to the harness (`test/gemdos_process.py`, `test/bx.py`) — a case and the code it proves must not
 * disagree about which address is which. Plain integer `#define`s above the prototypes (parsed by `tools/addrs.py` and
 * `layouts.parse_constants`).
 */
#ifndef TOS102US_BIOS_RTC_H
#define TOS102US_BIOS_RTC_H

#define RTC_BASE             0xfffc20   /* `movea.w #-992,a0`, sign-extended onto the 24-bit bus */
#define RTC_BASE_SHORT       (-992)     /* ...the `movea.w` operand itself: A0 is left the long it sign-extends to */
#define RTC_RESET            0x01       /* +1: the reset register the present arm writes */
#define RTC_RESET_VALUE      1          /* ...with this byte ($fc4cd4 `move.b #1,1(a0)`) */
#define RTC_PROBE_HIGH       0x05       /* +5 and +7, which `movep.w` addresses as one word */
#define RTC_PROBE_LOW        0x07
#define RTC_MODE             0x1b       /* +27: the bank/mode register */
#define RTC_TEST             0x1d       /* +29: the test register the present arm clears */
#define RTC_MODE_PROBE       0x09       /* ...what the mode register is set to for the probe... */
#define RTC_MODE_RUN         0x08       /* ...and what it is left at when a chip answered */
#define RTC_PROBE_PATTERN    0x0a05     /* the word written into the two probe registers... */
#define RTC_PROBE_MASK       0x0f0f     /* ...and the four bits of each that really latch */
/* The DIGITS, read HIGHEST register first: the ROM reads registers 1, 3, 5 ... 25 and files them at
 * buffer[12], [11] ... [0], so the buffer runs year-tens, year-units, ... seconds-units. */
#define RTC_DIGITS           13         /* `moveq #12,d0` and its `dbf` */
#define RTC_FIRST_DIGIT      1          /* `moveq #1,d1`: register 1, then every second one */
#define RTC_REGISTER_STEP    2
#define RTC_DIGIT_MASK       0x0f       /* `andi.b #15` — the four bits a BCD digit really is */

/* The two buffers the read fills and compares (`lea $e94,a1` / `lea $ea1,a2`); the set fills the first. */
#define RTC_BUFFER_A         0x0e94
#define RTC_BUFFER_B         0x0ea1

/* Which pair of digits each field of the DOS date and time word is, as offsets into that buffer, and the BCD tens. The
 * day of the week sits between the day and the hour: the set clears it, the read never looks at it. */
#define RTC_YEAR_AT          0
#define RTC_MONTH_AT         2
#define RTC_DAY_AT           4
#define RTC_WEEKDAY_AT       6
#define RTC_HOUR_AT          7
#define RTC_MINUTE_AT        9
#define RTC_SECOND_AT        11
#define RTC_BCD_TENS         10

/* What the SET ($fc4d02) writes beside the digits, after the probe: the divider reset, then — in the mode register's bank
 * 1 — the 24-hour select and the leap-year counter (the year modulo four), then bank 0 again. */
#define RTC_DIVIDER_RESET    0x1f       /* +31 := 2 (`move.b #2,31(a0)`) */
#define RTC_DIVIDER_RESET_VALUE 2
#define RTC_HOUR_MODE        0x15       /* +21 := 1, in bank 1: the 24-hour clock */
#define RTC_HOUR_MODE_24     1
#define RTC_LEAP_YEAR        0x17       /* +23 := the year's remainder by four, in bank 1 */
#define RTC_LEAP_CYCLE       4

#define RTC_NO_CLOCK         0xffffffffu /* `moveq #-1,d0` at $fc4cfe — what a read with no chip is */

#ifndef __ASSEMBLER__
#include <stdint.h>

#include "addrs.h"
#include "gemdos/gemdos.h"
#include "hw.h"
#include "machine.h"

/* ---- THE HOST CORES, `static inline` (ruling R-BX4a-5, the user 2026-12-14): one source in this shared header, inlined
 * into their caller, `gemdos_resync_clock` ($fc5092) — byte and cycle for byte and cycle the code it compiled to before
 * the move (a call out of the file cost it 1.04 -> 1.10 on Tier 3, R-BX4a-2's measure). ---------------------------- */
/* THE MEGA ST BATTERY CLOCK, the BIOS's probe ($fc4c0c) and read ($fc4c44, with its digit walk $fc4ce6), as HOST
 * CORES (boot BX4a, rulings R-BX4a-2 and -5, the user 2026-12-14): moved out of `src/gemdos/process.c`, whose own note
 * said that the day one of the ROM's other callers was ported this would move out of the file. `gemdos_resync_clock`
 * ($fc5092) calls both, as the ROM's does; the BX product's ports of the same ROM routines (`src/bios/bx/rtc.S`, the
 * ROM's bytes, and its C twin in `src/bios/bx/bx.c`) share this header's constants and nothing else. ONE COPY ON TARGET LATER, NOT NOW: the 150 to 250
 * bytes the design counted for the dedupe wait for BIND / D10, when GEMDOS is bound to the BIOS's own entries.
 *
 * `$fc4c0c` probes for an RP5C15 at $fffc20 — the Mega ST's clock, absent on every plain ST including the machine the
 * snapshot was captured on.
 *
 * THE PROBE IS A WRITE AND A READ-BACK: put the chip in its probe mode, write a pattern into two of
 * its registers and read them back masked. A chip that is not there answers something else and the
 * ROM reports ABSENCE THROUGH THE CARRY FLAG (`ori #1,ccr`), which is why this returns a flag of its
 * own rather than the D0 the ROM leaves — D0 holds the pattern either way and says nothing.
 */

/* $fc4c0c — the probe: 1 where a chip latched the pattern (the ROM's carry clear), 0 where none did. */
static inline int rtc_clock_answers(void)
{
    uint8_t high, low;
    uint16_t read_back;

    hw_write8(RTC_BASE + RTC_MODE, RTC_MODE_PROBE);
    /* `movep.w #$0a05,5(a0)` — one instruction, two BYTE stores two addresses apart, because the
     * chip sits on every other byte of the bus. The ordered write ledger compares them one at a
     * time (`hw.h`, Phase 10), so the reconstruction spells both. */
    hw_write8(RTC_BASE + RTC_PROBE_HIGH, RTC_PROBE_PATTERN >> 8);
    hw_write8(RTC_BASE + RTC_PROBE_LOW, RTC_PROBE_PATTERN & 0xff);

    /* TWO SEQUENCED STATEMENTS, not one expression: `movep.w 5(a0),d1` reads +5 and THEN +7, and
     * the ordered read ledger compares the stream in that order — where C leaves the evaluation
     * order of two calls in one expression unspecified, so the compiler is free to swap them and
     * make the differential red on a machine nobody changed. `read_clock_digits` is a loop for the
     * same reason. */
    high = io_read8(RTC_BASE + RTC_PROBE_HIGH);
    low = io_read8(RTC_BASE + RTC_PROBE_LOW);
    read_back = (uint16_t)((high << 8) | low);
    if ((read_back & RTC_PROBE_MASK) != RTC_PROBE_PATTERN)
        return 0;

    hw_write8(RTC_BASE + RTC_RESET, RTC_RESET_VALUE);
    hw_write8(RTC_BASE + RTC_MODE, RTC_MODE_RUN);
    hw_write8(RTC_BASE + RTC_TEST, 0);
    return 1;
}

/* $fc4ce6 — the chip's thirteen BCD digits into a thirteen-byte buffer, HIGHEST register first.
 *
 * The RP5C15 sits on every other byte of the bus and holds one BCD digit per register, four bits
 * wide. The ROM reads registers 1, 3, 5 ... 25 and files them at buffer[12], [11] ... [0] — so the
 * buffer runs year-tens, year-units, month-tens, ... seconds-units, which is what makes the
 * conversion below a straight walk up it.
 */
static inline void rtc_read_digits(uint8_t *buffer)
{
    unsigned index, reg = RTC_FIRST_DIGIT;

    for (index = RTC_DIGITS; index-- > 0; reg += RTC_REGISTER_STEP)
        buffer[index] = io_read8(RTC_BASE + reg) & RTC_DIGIT_MASK;
}

/* Two digits as a number: the tens times ten, the units ADDED (the ROM's `mulu.w #10` / `add.b`). */
static inline uint16_t rtc_two_digits(const uint8_t *buffer, unsigned at)
{
    return (uint16_t)(buffer[at] * RTC_BCD_TENS + buffer[at + 1]);
}

/* $fc4c44 — the whole clock as one longword, the DOS date in the high half and the time in the low.
 *
 * `-1` if no chip answered, which is unreachable from GEMDOS's resync: it has already asked.
 *
 * THE FIELDS ARE ADDED AND NOT OR-ED, which is the ROM's own `add.w` and matters: two BCD digits
 * can spell a number wider than the field they go in (a minute of 99 is $63, and $63 << 5 reaches
 * into the hour), and a reconstruction that OR-ed would differ from the original on exactly the
 * malformed clock a dying battery produces.
 */
static inline uint32_t rtc_clock_now(uint8_t *image)
{
    /* THE TWO BUFFERS ARE POINTERS AND NOT IMAGE OFFSETS, which is a codegen choice and nothing
     * else: the ledgers see the same thirteen reads of the same registers in the same order either
     * way (the differential is what pins that), but an offset swapped each pass makes the compiler
     * recompute `image + offset` per digit and pass the pair to an out-of-line `read_clock_digits`.
     * Spelt as pointers, the compare is `move.b -(a2),d3 / cmp.b -(a0),d3` and the reader inlines.
     * The host-only bound is taken ONCE here, where the two addresses are, rather than per byte. */
    uint8_t *reading = gemdos_image_bytes(image, RTC_BUFFER_A, RTC_DIGITS);
    uint8_t *previous = gemdos_image_bytes(image, RTC_BUFFER_B, RTC_DIGITS);
    uint16_t date, time;
    int agreed;

    if (!rtc_clock_answers())
        return RTC_NO_CLOCK;

    rtc_read_digits(reading);
    do {
        uint8_t *swap = reading;
        unsigned digit;

        reading = previous;
        previous = swap;
        rtc_read_digits(reading);
        agreed = 1;
        for (digit = RTC_DIGITS; digit-- > 0; )
            if (reading[digit] != previous[digit]) {
                agreed = 0;             /* the clock ticked mid-read: take the whole chip again */
                break;
            }
    } while (!agreed);

    time = (uint16_t)(rtc_two_digits(reading, RTC_SECOND_AT) >> 1);
    time = (uint16_t)(time + (rtc_two_digits(reading, RTC_MINUTE_AT) << GEMDOS_TIME_MINUTE_SHIFT));
    time = (uint16_t)(time + (rtc_two_digits(reading, RTC_HOUR_AT) << GEMDOS_TIME_HOUR_SHIFT));
    date = rtc_two_digits(reading, RTC_DAY_AT);
    date = (uint16_t)(date + (rtc_two_digits(reading, RTC_MONTH_AT) << GEMDOS_DATE_MONTH_SHIFT));
    date = (uint16_t)(date + (rtc_two_digits(reading, RTC_YEAR_AT) << GEMDOS_DATE_YEAR_SHIFT));
    return ((uint32_t)date << 16) | time;
}
#endif

#endif /* TOS102US_BIOS_RTC_H */
