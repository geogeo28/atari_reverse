/* THE FLOPPY'S UPPER DRIVER in C (D4 phases UD1: hdv_init and hdv_boot; UD2: Getbpb, Mediach and getiword; UD3a:
 * checkmedia and Rwabs; UD3b: floprw) — the ROM's [$fc0f44, $fc0fc0), [$fc1560, $fc15f8), [$fc0fca, $fc1510) and
 * [$fc1714, $fc173a), each entry reached through a 6-byte `jmp` laid at its ROM entry (R-P4-2), so the vectors the head
 * installs ($46a, $472, $476, $47a, $47e) reach ours unchanged. Ours calls ours by name — since BX1c (R-BX1c-1) the three
 * BIOS-region routines only the floppy driver calls too: the hdv_init thunk ($fc0c2e), the bounce ($fc0c0c) and the
 * critical-error call ($fc07e8), at the end of this file, with no jump laid at their ROM entries (no ROM text that calls
 * them runs on our shore).
 *
 *   $fc0f44  hdv_init: Mediach's delay 300 ticks, no drive counted, the one-drive letter A:; for drives 0 and 1 the
 *            media-change mode cleared, the drive PROBED (the lower driver, `$fc173a`), its answer kept at $8062[d];
 *            each drive that answers 0 counted, and `_drvbits` |= 3 (BOTH letters, whichever drive: a ROM bug, kept)
 *   $fc1560  hdv_boot: hdv_init again, through the thunk ($fc0c2e: `move.l hdv_init,-(sp) / rts`); no drive: 2;
 *            `_bootdev` no floppy: 1; else the boot sector read (Floprd, `$fc1782`) to $16da — a failed read answers 3,
 *            or 1 where DRIVE A:'S latch is set whatever drive was read (a ROM bug, kept), D0's high word Floprd's (bug
 *            11); a read sector answers 0 where its 256 words sum to $1234, else 4 (the ROM's `sum_words` $fc16e4,
 *            ported here: the ROM's copy stays, its Protobt calls it — R-UD-12)
 *
 * THE CONTRACT (rulings R-UD-1 "C under P4's rule", R-UD-4): every lower call is made AT THE ROM'S DEPTH WITH THE ROM'S
 * D3-D7 / A3-A6 — the lower driver's glue saves them at $a28, which B6's end, B4's end and the chain hold — and the
 * caller's are given back exactly. So:
 *   * THE ROM'S FRAMES ARE OURS — THE FORM RULED R-UD-14 (the user, 2026-12-09, "Accept the form": a C function IS
 *     the ROM entry, inline link/unlk/movem/exit asm reproducing the ROM's frame, `-Wframe-larger-than=0` the guard;
 *     for UD1 and the later slices). Each routine is entered by its `jmp` and runs the ROM's own `link` (hdv_boot's
 *     `movem.l d6-d7` too) as its first instruction and the ROM's own exit as its last — the idioms ENTER / LEAVE
 *     below — so A6 is the ROM's at every call (hdv_init's link for the probes, hdv_boot's for Floprd), and SP stands
 *     where the ROM's stands. WHY NOT A GLUE `.S` CALLING THE C (the design's sketch): hdv_boot's twelve bytes of frame
 *     hold A6, D7 and the slot every call's last argument is laid in, all of them in use from its first call to its
 *     last — there is no room above the arguments for a return into a C body. THE FORM HOLDS AT -O2 ONLY: at -Os GCC
 *     outlines the exit into a CALLED function and spills (10 bytes) — the guard refuses the build (measured, UD1).
 *   * THE C NEVER TOUCHES THE STACK (its own rule, `make bootfloppy`): D2-D7 and A2-A6 are FIXED — D2 and A2 flow
 *     through, D3-D5 / A3-A5 stay the caller's, D6 / D7 / A6 are the frame's — so GCC saves no register, and
 *     `-Wframe-larger-than=0` refuses any spill: the function's SP is the ENTER idiom's from its first call to the LEAVE.
 *     What must outlive a call lives where the ROM keeps it: hdv_init's drive in its frame slot (`-2(a6)`), hdv_boot's
 *     answer in D7's low word (the lower driver gives D7 back from $a28).
 *   * EACH CALL IS THE ROM'S OWN PUSHES, `jsr` AND POP (the idioms below), by the ROM's entry address (R-UD-3).
 *   * THE FLAGS THEY RETURN ARE THE ROM'S: hdv_init's the loop's last compare (`cmpi.w #2`, Z set) and X its last
 *     `addq`'s; hdv_boot's the exit's `tst.l (sp)+` of D6's slot, which holds what the ROM's leaves there: D6 (no call),
 *     Floprd's count 1, or the sum's count run out ($ffff) — so the sum counts down IN THAT SLOT, as the ROM's
 *     `sum_words` counts its argument, the X its last `subq` leaves (a borrow) with it.
 *   * EVERY REGISTER IS THE ROM'S AT THE RETURN — D1 and A1 fixed (the lower driver's leftovers, which the ROM's upper
 *     never writes), A0 the ROM's on every path (the status store's address; the sum's last word) — so no register is
 *     named scratch (R-UD-4's mask is empty).
 *   * NOT REPRODUCED, ALL DEAD (review RUD1): the ROM's stack stores BELOW the entry SP that ours does not make — hdv_init's
 *     `move.w d0,-(sp)` / `move.w (sp)+,(a0)` pair (the last probe's answer left at $752c; ours leaves 0 there) and
 *     `sum_words`' frame (its return $fc15e0, A6, D6/D7, the buffer argument run to $18da); the returns the lower calls
 *     push are into our body, not the ROM's. Every byte lies in [$74ff, the entry's SP) — the call's own frames, which
 *     no row holds (`boot_floppy.frames`) and the launch stores over before gem_entry. And D0's low word at the FIRST
 *     probe's arrival: the ROM clears it (`clr.w d0`, $fc0f52, to store it), ours stores zeros directly — the probe
 *     overwrites D0 unread.
 */
/* TARGET ONLY (as `floppy.c`): off target the file is empty — the host's sweeps compile every source. */
#ifndef RECREATE_HOST_DIFFERENTIAL
#include <limits.h>
#include <stdint.h>

#include "addrs.h"
#include "boot/sysvars.h"
#include "boot/head.h"
#include "boot/launch.h"
#include "boot/floppy.h"
#include "gemdos/fs.h"

/* What a call into the ROM's text may leave changed that the compiler could hold: the scratch registers, the flags, memory
 * (D2's low byte too — port A's, the lower driver's select — but D2 is fixed: the compiler holds nothing there). */
#define ROM_CALL_CLOBBERS "d1", "a0", "a1", "cc", "memory"

register uint8_t *rom_frame __asm__("a6");      /* the ROM's frame pointer: the entry's own `link` (ENTER) */

/* `$fc0f74..$fc0f88`: the probe of the drive in the frame's slot — the side cleared where SP stands (the ROM's `clr.w
 * (sp)`), track, sector, the drive, the long Floprd's layout leaves unread, the buffer 0; the count is the word above
 * them, never laid (the probe copies it to $a10 as it stands). D0 the probe's answer. */
static inline uint32_t probe(void)
{
    register uint32_t answer __asm__("d0");

    __asm__ volatile ("clr.w (%%sp)\n\t"
                      "clr.w -(%%sp)\n\t"
                      "clr.w -(%%sp)\n\t"
                      "move.w %c1(%%a6),-(%%sp)\n\t"
                      "clr.l -(%%sp)\n\t"
                      "clr.l -(%%sp)\n\t"
                      "jsr (%c2).l\n\t"
                      "adda.l #%c3,%%sp"
                      : "=d"(answer)
                      : "i"(HDV_INIT_DRIVE_SLOT), "i"(ROM_FLOPPY_PROBE), "i"(PROBE_ARGUMENT_BYTES)
                      : ROM_CALL_CLOBBERS);
    return answer;
}

/* `$fc0fbc`: hdv_init's exit — the frame gone; the answer (the last probe's) bound to D0 BEFORE it, so the flags it returns
 * are the loop's last compare's. */
static inline uint32_t leave_hdv_init(uint32_t answer)
{
    register uint32_t answer_in_d0 __asm__("d0") = answer;

    __asm__ volatile ("unlk %%a6" : "+d"(answer_in_d0) : : "memory");
    return answer_in_d0;
}

/* `$fc0fa6`: drives A: and B: both set in `_drvbits` by the ROM's own `ori.l`, in memory. In C GCC builds `moveq #3 /
 * or.l` — a data register, with D0 holding the answer and D1 the caller's: a spill (measured, review RUD1). */
static inline void claim_both_drives(void)
{
    __asm__ volatile ("ori.l #%c1,(%c0).w" : : "i"(SYSVAR_DRVBITS), "i"(FLOPPY_DRVBITS_A_AND_B) : "cc", "memory");
}

/* $fc0f44 — hdv_init. */
uint32_t floppy_hdv_init(void)
{
    uint32_t answer;

    __asm__ volatile ("link %%a6,#-%c0" : : "i"(HDV_INIT_LOCALS) : "memory");                 /* ENTER */
    volatile int16_t *drive = (volatile int16_t *)(rom_frame + HDV_INIT_DRIVE_SLOT);
    *ram32(FLOPPY_MEDIA_DELAY) = FLOPPY_MEDIA_DELAY_TICKS;
    *ram16(SYSVAR_NFLOPS) = 0;
    *ram16(FLOPPY_SINGLE_DRIVE_LETTER) = 0;
    *drive = 0;
    do {        /* (the ROM tests at the top, `blt`: the same two passes, its last compare the one below) */
        ram8(FLOPPY_MEDIA_MODE)[*drive] = 0;
        answer = probe();
        ((volatile uint16_t *)FLOPPY_PROBE_STATUS)[*drive] = (uint16_t)answer;
        if (!(uint16_t)answer) {
            ++*ram16(SYSVAR_NFLOPS);
            claim_both_drives();
        }
        ++*drive;               /* (in its slot, as the ROM's `addq.w`: its X the flag hdv_init returns) */
    } while (*drive != FLOPPY_DRIVES);
    return leave_hdv_init(answer);
}

/* `$fc1568`: hdv_init through the thunk ($46a's routine — ours, by its jump), from hdv_boot's frame. (By name, as the
 * ROM's absolute `jsr`: the same six bytes.) */
static inline void hdv_init_through_the_thunk(void)
{
    __asm__ volatile ("jsr (floppy_hdv_init_thunk).l" : : : "d0", ROM_CALL_CLOBBERS);
}

/* `$fc157c`, `$fc1590..$fc15b0`: D7's low word the answer so far (1: a drive counted — the ROM's `move.w d0,d7`, its
 * high word the caller's), then Floprd of `_bootdev`'s boot sector — count 1 in D6's slot where SP stands, side and track
 * 0, sector 1, the drive, the unread long, the buffer. D0 Floprd's answer. */
static inline uint32_t read_the_boot_sector(void)
{
    register uint32_t answer __asm__("d0") = HDV_BOOT_NOT_TRIED;

    __asm__ volatile ("move.w %0,%%d7\n\t"
                      "move.w #1,(%%sp)\n\t"
                      "clr.w -(%%sp)\n\t"
                      "clr.w -(%%sp)\n\t"
                      "move.w #1,-(%%sp)\n\t"
                      "move.w (%c1).l,-(%%sp)\n\t"
                      "clr.l -(%%sp)\n\t"
                      "move.l #%c2,-(%%sp)\n\t"
                      "jsr (%c3).l\n\t"
                      "adda.l #%c4,%%sp"
                      : "+d"(answer)
                      : "i"(SYSVAR_BOOTDEV), "i"(BOOT_DISK_BUFFER), "i"(ROM_FLOPPY_FLOPRD), "i"(FLOPRD_ARGUMENT_BYTES)
                      : ROM_CALL_CLOBBERS);
    return answer;
}

/* `sum_words($16da, 256)` ($fc16e4): the boot sector's words summed, THE COUNT RUN DOWN IN D6'S SLOT as the ROM's runs its
 * argument down — one more decrement than words, so it ends at -1 (and X set, the last `subq`'s borrow): what the exit's
 * `tst.l (sp)+` reads back. */
static inline uint16_t boot_sector_sum(void)
{
    volatile int16_t *left = (volatile int16_t *)(rom_frame + HDV_BOOT_COUNT_SLOT);
    /* The word pointer BOUND to A0: left to GCC it is held in memory — a 4-byte spill (measured, review RUD1). It
     * starts one word before the buffer and is pre-incremented, so it ends at the LAST word's address ($18d8): where the
     * ROM's `sum_words` leaves A0 (its `movea.l 8(a6),a0` of the word it reads). */
    register const uint16_t *word __asm__("a0") = (const uint16_t *)BOOT_DISK_BUFFER - 1;
    uint16_t sum = 0;

    *left = BOOT_SECTOR_WORDS;
    for (;;) {
        --*left;                        /* (in place, as the ROM's: no data register spared, D1 the caller's) */
        if (*left == -1)
            return sum;
        sum += *++word;
    }
}

/* `$fc15ee`: hdv_boot's exit — D6's slot tested and dropped (the flags it returns), D7 the caller's, the frame gone; the
 * answer bound to D0 BEFORE it, so nothing after it sets a flag. */
static inline uint32_t leave_hdv_boot(uint32_t answer)
{
    register uint32_t answer_in_d0 __asm__("d0") = answer;

    __asm__ volatile ("tst.l (%%sp)+\n\t"
                      "movem.l (%%sp)+,%%d7\n\t"
                      "unlk %%a6" : "+d"(answer_in_d0) : : "cc", "memory");
    return answer_in_d0;
}

/* `$fc15ce`: the latch set, D7's low word (1) into Floprd's answer — its high word left (the ROM bug kept, R-UD-11).
 * KEPT `move.w` (reviews RUD1 RQ-2 / RQ-4): it is the ROM's own instruction, so X is left as Floprd's exit leaves it —
 * where C's `read - (uint16_t)read + 1` builds `clr.w / addq.l #1`, which clears X. That X preservation is UNMEASURED:
 * every staged row that reaches this path (the latch set, `_bootdev` 0 or 1) returns from Floprd with X = 0, so no row
 * can tell the two forms apart; it is unpinned by name beside the negative drive (R-UD-13). */
static inline uint32_t with_low_word_not_tried(uint32_t read)
{
    __asm__ ("move.w #%c1,%0" : "+d"(read) : "i"(HDV_BOOT_NOT_TRIED));
    return read;
}


/* $fc1560 — hdv_boot. */
uint32_t floppy_hdv_boot(void)
{
    __asm__ volatile ("link %%a6,#0\n\t"                                                     /* ENTER */
                      "movem.l %%d6-%%d7,-(%%sp)" : : : "memory");
    hdv_init_through_the_thunk();
    if (!*ram16(SYSVAR_NFLOPS))
        return leave_hdv_boot(HDV_BOOT_NO_DRIVE);
    if ((int16_t)*ram16(SYSVAR_BOOTDEV) >= FLOPPY_DRIVES)
        return leave_hdv_boot(HDV_BOOT_NOT_TRIED);
    uint32_t read = read_the_boot_sector();
    if (read)
        return leave_hdv_boot(*ram8(FLOPPY_WP_LATCH) ? with_low_word_not_tried(read) : HDV_BOOT_UNREADABLE);
    if (boot_sector_sum() != BOOT_EXECUTABLE_SUM)
        return leave_hdv_boot(HDV_BOOT_NOT_EXECUTABLE);
    return leave_hdv_boot(HDV_BOOT_EXECUTABLE);
}

/* ==== D4 UD2: GETBPB, MEDIACH AND getiword ==============================================================================
 * THE ROM'S REGISTER LOCALS, AS GLOBAL REGISTER VARIABLES. Alcyon keeps Getbpb's record in A5 (and A4), its sector and
 * cluster sizes in D7 / D6, Mediach's mode byte in A5 — each saved by the routine's own `movem` and given back by its
 * exit — and leaves A0 / A1 / A2 / D1 as their last values. Every one of those is HELD: D6 / D7 / A4 / A5 at the
 * zero-divide's stop (R-UD-11 bug 3) and at Floprd's arrival ($a28), A0 / A1 / A2 / D1 at each return. All but A0 are
 * FIXED here (the C never saves one), so GCC has D0 and A0 alone, and a local bound to a fixed register is not kept there
 * (measured, UD2 `cg/t2.c`: "unable to find a register to spill"). A global register variable IS the register. */
register volatile uint8_t *drive_s_entry __asm__("a5");   /* Getbpb's record; Mediach's mode byte */
register volatile uint8_t *record_again __asm__("a4");    /* Getbpb's second copy of its record (`movea.l a5,a4`) */
register uintptr_t table_entry __asm__("a1");             /* the last per-drive table address: the latch, the mode, the stamp;
                                                           * getiword's word */
register intptr_t drive_index __asm__("a2");              /* Getbpb's `movea.w 8(a6),a2`: the drive, sign-extended */
register uint32_t leftover __asm__("d1");                 /* getiword's low byte (its low word); Mediach's stamp */
register int16_t sector_bytes __asm__("d7");              /* Getbpb's bytes a sector; then its serial's index */
register uint16_t cluster_sectors __asm__("d6");          /* Getbpb's sectors a cluster */

/* A VALUE HELD IN THE REGISTER IT WAS GIVEN. An assignment to a global register variable leaves GCC free to keep the value
 * in another register as well and to read THAT copy — a spill where none is free (measured, `cg/t4.c`, `cg/t5.c`) — or to
 * fold a constant base into an addressing mode and never load the register the ROM leaves it in (A0 = $9fa: `cg/t2.c`). An
 * empty asm that may change the value makes the register the only copy. No instruction. */
#define IN_ITS_REGISTER(variable) __asm__ ("" : "+r"(variable))
#define LOW_WORD_CLEARED 0xffff0000u    /* a `.w` write leaves the high word: the part that is kept */
/* `addq.w #1` of a register in place: GCC builds the sum in another register, and where none is free that spills */
#define ADVANCED(variable) ({ __asm__ ("addq.w #1,%0" : "+d"(variable)); })

static inline int16_t drive_argument(void)
{
    return *(volatile int16_t *)(rom_frame + ROM_ARGUMENT);
}

/* $fc1714 — getiword: the little-endian word at the address in its argument slot. A0 and A1 that address, D1's LOW WORD its
 * first byte (its high word left: the ROM's `ext.w` / `and.w`), D0 the word (its high word cleared — the ROM's keeps it;
 * every caller of ours writes D0 whole before a return: unobservable), X clear (`lsl.l #8` of a byte). Entered by our
 * Getbpb's and floprw's `jsr` with the argument in the caller's slot, as the ROM's `bsr`; its jump at $fc1714 laid since
 * UD3b, when the last ROM caller (floprw) became ours. Its byte reads are byte 0, byte 1,
 * byte 0 again where the ROM's are byte 1, byte 0 (review RUD2a's NIT-1): RAM keeps no read ledger, so nothing sees it. */
uint32_t floppy_getiword(void)
{
    __asm__ volatile ("link %%a6,#-%c0" : : "i"(GETIWORD_LOCALS) : "memory");                 /* ENTER */
    register const volatile uint8_t *word __asm__("a0") = *(const volatile uint8_t *const *)(rom_frame + ROM_ARGUMENT);
    IN_ITS_REGISTER(word);
    table_entry = (uintptr_t)word;
    leftover = (leftover & LOW_WORD_CLEARED) | word[0];
    register uint32_t value __asm__("d0") = (uint32_t)word[1] << CHAR_BIT | word[0];
    __asm__ volatile ("unlk %%a6" : "+d"(value) : : "memory");                                /* LEAVE */
    return value;
}

/* `$fc104e` and the eight after it: getiword of the boot sector's field at `at` — the argument laid in D5's slot (where SP
 * stands: the slot the exit's `tst.l (sp)+` reads), the `jsr`. */
static inline uint16_t boot_field(uint32_t at)
{
    register uint32_t value __asm__("d0");

    __asm__ volatile ("move.l %1,(%%sp)\n\t"
                      "jsr floppy_getiword"
                      : "=d"(value) : "i"(BOOT_DISK_BUFFER + at) : ROM_CALL_CLOBBERS);
    return value;
}

/* `divs.w <field>,d0`: the divisor read from the record where it lies — `m68k_divs_w`'s divisor is a data register, and
 * with D0 the only one free that spills (measured, `cg/ud2.c` v1). After the stores before it ("memory": a zero divisor
 * traps with the record as the ROM's leaves it, R-UD-11 bug 3). */
static inline uint32_t divided_by_field(uint32_t dividend, const volatile int16_t *divisor)
{
    __asm__ volatile ("divs.w %1,%0" : "+d"(dividend) : "m"(*divisor) : "cc", "memory");
    return dividend;
}

#define RECORD_FIELD(offset) (*(volatile int16_t *)(drive_s_entry + (offset)))

/* `$fc0ff2..$fc1010` (Getbpb's; checkmedia's `$fc121e..$fc123a`): Floprd of the drive's boot sector into $16da — count 1
 * in the slot where SP stands, side and track 0, sector 1, the drive (its operand the caller's own: Getbpb's argument,
 * checkmedia's D6), the unread long, the buffer. The caller's register images stand ($a28). D0 its answer. */
#define READ_THE_BOOT_SECTOR_OF(drive) ({                                                                                  \
    register uint32_t answer_ __asm__("d0");                                                                              \
    __asm__ volatile ("move.w #1,(%%sp)\n\t"                                                                              \
                      "clr.w -(%%sp)\n\t"                                                                                 \
                      "clr.w -(%%sp)\n\t"                                                                                 \
                      "move.w #1,-(%%sp)\n\t"                                                                             \
                      "move.w " drive ",-(%%sp)\n\t"                                                                       \
                      "clr.l -(%%sp)\n\t"                                                                                 \
                      "move.l #%c1,-(%%sp)\n\t"                                                                           \
                      "jsr (%c2).l\n\t"                                                                                   \
                      "adda.l #%c3,%%sp"                                                                                  \
                      : "=d"(answer_)                                                                                     \
                      : "i"(BOOT_DISK_BUFFER), "i"(ROM_FLOPPY_FLOPRD), "i"(FLOPRD_ARGUMENT_BYTES)                         \
                      : ROM_CALL_CLOBBERS);                                                                               \
    answer_; })

/* `$fc1020..$fc1030` (Getbpb's; checkmedia's `$fc1246..$fc1252`): the critical handler (`etv_critic`'s, through ours) of the
 * error — the drive (the caller's operand) in the slot where SP stands, the error a WORD pushed under it (R-UD-11 bug
 * 12), the `jsr`, the word dropped. D0 its answer. */
#define CRITICAL_ANSWER_OF(drive, error) ({                                                                                \
    register uint32_t answer_ __asm__("d0") = (error);                                                                    \
    __asm__ volatile ("move.w " drive ",(%%sp)\n\t"                                                                        \
                      "move.w %0,-(%%sp)\n\t"                                                                             \
                      "jsr (floppy_critical_call).l\n\t"                                                                    \
                      "addq.l #2,%%sp"                                                                                    \
                      : "+d"(answer_) : : ROM_CALL_CLOBBERS);                                                             \
    answer_; })
/* ...the drive's operand, as asm text: Getbpb's argument slot (`ROM_ARGUMENT(a6)`), checkmedia's D6 */
#define STRINGIFIED(value) #value
#define AS_ASM_TEXT(value) STRINGIFIED(value)
#define GETBPB_DRIVE AS_ASM_TEXT(ROM_ARGUMENT) "(%%a6)"
#define CHECKMEDIA_DRIVE "%%d6"

/* `$fc1170`: Getbpb's exit — D5's slot tested and dropped (the flags it returns: the drive's caller's D5, the critical
 * call's drive, or getiword's last argument), D6 / D7 / A4 / A5 the caller's, the frame gone. */
static inline uint32_t leave_getbpb(uint32_t answer)
{
    register uint32_t answer_in_d0 __asm__("d0") = answer;

    __asm__ volatile ("tst.l (%%sp)+\n\t"
                      "movem.l (%%sp)+,%%d6-%%d7/%%a4-%%a5\n\t"
                      "unlk %%a6" : "+d"(answer_in_d0) : : "cc", "memory");
    return answer_in_d0;
}

/* `$fc111e..$fc116c`: the serial's three bytes copied (the index in D7, as the ROM's — its last `addq` the X Getbpb
 * returns), then the drive's write-protect latch COPIED to $9fa[d] and the mode set off THE BYTE COPIED (never re-read:
 * §2.3), A0 / A1 / A2 the ROM's at the return. */
static inline void take_the_serial_and_the_latch(void)
{
    for (sector_bytes = 0; sector_bytes < BOOT_SERIAL_BYTES; ++sector_bytes)
        drive_s_entry[DRIVE_BPB_SERIAL + sector_bytes] = ((volatile uint8_t *)BOOT_DISK_BUFFER)[BOOT_SERIAL_AT + sector_bytes];
    drive_index = drive_argument();
    IN_ITS_REGISTER(drive_index);
    volatile uint8_t *latch_copy = (volatile uint8_t *)FLOPPY_WP_SEEN + drive_index;
    IN_ITS_REGISTER(latch_copy);
    table_entry = FLOPPY_WP_LATCH + drive_index;
    IN_ITS_REGISTER(table_entry);
    uint8_t latch = *(volatile uint8_t *)table_entry;
    *latch_copy = latch;
    table_entry = FLOPPY_MEDIA_MODE + drive_index;
    IN_ITS_REGISTER(table_entry);
    if (latch)          /* (two stores, as the ROM's two arms: a `sne / neg.b` would set X) */
        *(volatile uint8_t *)table_entry = FLOPPY_MEDIA_MAYBE;
    else
        *(volatile uint8_t *)table_entry = MEDIACH_UNCHANGED;
}

/* $fc0fca — Getbpb (`hdv_bpb`). The record's fields in the ROM's order (the zero divide's stop holds the ones before it). */
uint32_t floppy_getbpb(void)
{
    __asm__ volatile ("link %%a6,#-%c0\n\t"                                                   /* ENTER */
                      "movem.l %%d5-%%d7/%%a4-%%a5,-(%%sp)" : : "i"(GETBPB_LOCALS) : "memory");
    volatile int32_t *answer = (volatile int32_t *)(rom_frame + GETBPB_ANSWER_SLOT);

    if (drive_argument() >= FLOPPY_DRIVES)              /* (signed: R-UD-11 bug 4) */
        return leave_getbpb(0);
    drive_s_entry = (volatile uint8_t *)DRIVE_BPB_RECORDS + (int16_t)(drive_argument() << DRIVE_BPB_SHIFT);
    IN_ITS_REGISTER(drive_s_entry);
    record_again = drive_s_entry;
    do {                /* a failed read asks the critical handler: RETRY reads again, IGNORE (>= 0) goes on (bug 5) */
        *answer = READ_THE_BOOT_SECTOR_OF(GETBPB_DRIVE);
        if (*answer < 0)
            *answer = CRITICAL_ANSWER_OF(GETBPB_DRIVE, *answer);
    } while (*answer == CRITICAL_RETRY);
    if (*answer < 0)
        return leave_getbpb(0);
    sector_bytes = boot_field(BOOT_BPS_AT);
    IN_ITS_REGISTER(sector_bytes);
    if (sector_bytes <= 0)
        return leave_getbpb(0);
    cluster_sectors = *(volatile uint8_t *)(BOOT_DISK_BUFFER + BOOT_SPC_AT);
    IN_ITS_REGISTER(cluster_sectors);
    if (!cluster_sectors)
        return leave_getbpb(0);
    RECORD_FIELD(BPB_RECSIZ) = sector_bytes;
    RECORD_FIELD(BPB_CLSIZ) = cluster_sectors;
    RECORD_FIELD(BPB_FSIZ) = boot_field(BOOT_SPF_AT);
    RECORD_FIELD(BPB_FATREC) = RECORD_FIELD(BPB_FSIZ) + BPB_FAT_COPY_AFTER;      /* (bug 2: one reserved sector, two FATs) */
    RECORD_FIELD(BPB_CLSIZB) = RECORD_FIELD(BPB_RECSIZ) * RECORD_FIELD(BPB_CLSIZ);
    RECORD_FIELD(BPB_RDLEN) = divided_by_field((int16_t)(boot_field(BOOT_NDIRS_AT) << DIRENT_SHIFT), &RECORD_FIELD(BPB_RECSIZ));
    /* (the three reads in another order than the ROM's +10 +6 +8: unobservable — RAM of the drive's own record, which
     * Getbpb alone writes, no read ledger, and the registers it leaves overwritten by the next getiword call) */
    RECORD_FIELD(BPB_DATREC) = RECORD_FIELD(BPB_FATREC) + RECORD_FIELD(BPB_RDLEN) + RECORD_FIELD(BPB_FSIZ);
    RECORD_FIELD(BPB_NUMCL) = divided_by_field((int16_t)(boot_field(BOOT_NSECTS_AT) - RECORD_FIELD(BPB_DATREC)),
                                               &RECORD_FIELD(BPB_CLSIZ));
    RECORD_FIELD(DRIVE_BPB_SIDES) = boot_field(BOOT_NSIDES_AT);
    RECORD_FIELD(DRIVE_BPB_SPT) = boot_field(BOOT_SPT_AT);
    RECORD_FIELD(DRIVE_BPB_CYLINDER) = RECORD_FIELD(DRIVE_BPB_SIDES) * RECORD_FIELD(DRIVE_BPB_SPT);
    RECORD_FIELD(DRIVE_BPB_HIDDEN) = boot_field(BOOT_NHID_AT);
    RECORD_FIELD(DRIVE_BPB_TRACKS) = divided_by_field((int16_t)boot_field(BOOT_NSECTS_AT),          /* (bug 3: unguarded) */
                                                      &RECORD_FIELD(DRIVE_BPB_CYLINDER));
    take_the_serial_and_the_latch();
    return leave_getbpb((uint32_t)(uintptr_t)drive_s_entry);
}

/* `$fc11da`: Mediach's exit — D6's slot tested and dropped (the caller's D6: the flags it returns), D7 / A5 the caller's. */
static inline uint32_t leave_mediach(uint32_t answer)
{
    register uint32_t answer_in_d0 __asm__("d0") = answer;

    __asm__ volatile ("tst.l (%%sp)+\n\t"
                      "movem.l (%%sp)+,%%d7/%%a5\n\t"
                      "unlk %%a6" : "+d"(answer_in_d0) : : "cc", "memory");
    return answer_in_d0;
}

/* $fc117a — Mediach (`hdv_mediach`; the ROM's checkmedia `bsr`s it through our jump). Its reads in the ROM's order and
 * widths (§2.2, unpinned until D3): the mode byte, the latch copy, `_hz_200`, the stamp, the delay — `_hz_200` read before
 * the stamp held by a compiler barrier (without it GCC reads the stamp first: `cg/t8.c`). D0's high word the elapsed time's
 * on both word answers (R-UD-11 bug 11); the mode byte answered sign-extended (bug 9's). */
uint32_t floppy_mediach(void)
{
    __asm__ volatile ("link %%a6,#0\n\t"                                                      /* ENTER */
                      "movem.l %%d6-%%d7/%%a5,-(%%sp)" : : : "memory");
    int16_t drive = drive_argument();

    if (drive >= FLOPPY_DRIVES)                         /* (signed: bug 4) */
        return leave_mediach(MEDIACH_UNKNOWN_DRIVE);
    drive_s_entry = (volatile uint8_t *)(intptr_t)drive;  /* (in A5 itself: A0 is the caller's on the CHANGED arm) */
    IN_ITS_REGISTER(drive_s_entry);
    drive_s_entry += FLOPPY_MEDIA_MODE;
    IN_ITS_REGISTER(drive_s_entry);
    if (*drive_s_entry == MEDIACH_CHANGED)
        return leave_mediach(MEDIACH_CHANGED);
    const volatile uint8_t *seen = (const volatile uint8_t *)FLOPPY_WP_SEEN;
    /* (the ROM's `movea.l #$9fa,a0 / tst.b (a0,d7.w)`: without the barrier GCC reads `$9fa(a0)` off the drive and loads
     * A0 = $9fa only before the return — the same held surfaces, another instruction stream: `cg/noseen.c`, RUD2a NIT-6) */
    IN_ITS_REGISTER(seen);
    if (seen[drive])
        *drive_s_entry = MEDIACH_MAYBE;
    table_entry = (uintptr_t)((const uint32_t *)FLOPPY_LAST_ACCESS + drive);
    uint32_t elapsed = *(volatile uint32_t *)SYSVAR_HZ_200;
    __asm__ volatile ("" : : : "memory");
    leftover = *(const uint32_t *)table_entry;
    elapsed -= leftover;                                /* (`sub.l d1,d0`: the X Mediach returns) */
    __asm__ ("" : : "a"(seen));                         /* (A0 the latch copy's table at the return, as the ROM's) */
    if ((int32_t)elapsed < *(volatile int32_t *)FLOPPY_MEDIA_DELAY)
        return leave_mediach(elapsed & LOW_WORD_CLEARED);
    /* the mode byte, sign-extended, into D0's LOW WORD alone: C needs a second register for it, and D0 is the only one */
    __asm__ ("move.b %1,%0\n\t"
             "ext.w %0" : "+d"(elapsed) : "m"(*drive_s_entry));
    return leave_mediach(elapsed);
}

/* ==== D4 UD3a: checkmedia AND RWABS ======================================================================================
 * checkmedia keeps the drive in D6, Mediach's answer then the serial's index in D7 (as Getbpb its index), Floprd's answer
 * then the critical handler's in D5, the record in A5; Rwabs the drive in D7 (its high word the caller's: floprw's first
 * lower call saves it whole, $a28), checkmedia's answer sign-extended in D6. */
register int32_t transfer_answer __asm__("d5");
/* ...checkmedia's names for Getbpb's register globals (the registers fix the reuse): D6 the drive, D7 Mediach's answer
 * then the serial's index */
#define checkmedia_drive cluster_sectors
#define mediach_answer sector_bytes
#define serial_index sector_bytes

/* `$fc11fe`: our Mediach of checkmedia's drive (D6) laid in D4's slot where SP stands — the ROM's `bsr` reaches it through
 * our jump; ours calls it by name, at the same depth. D0 its answer. */
static inline uint32_t mediach_of_the_drive(void)
{
    register uint32_t answer __asm__("d0");

    __asm__ volatile ("move.w %%d6,(%%sp)\n\t"
                      "jsr floppy_mediach" : "=d"(answer) : : ROM_CALL_CLOBBERS);
    return answer;
}

/* SHARED EXITS, AS THE ROM SHARES THEM: GCC's block reordering copies the 10-byte exit (`tst.l / movem / unlk / rts`)
 * into every path that reaches it where the ROM's branch to one — +16 B for checkmedia, +32 B for Rwabs, past the UD3a
 * byte share (R-UD3-1: 344 B aimed, 378 hard; measured 376 B without, 328 B with). Not ONE exit each: checkmedia keeps
 * two copies (the ROM's one, `$fc12ac`), Rwabs one. GCC 16.1 adds the attribute's option to the command line's (review
 * RUD3a's probe: `-fno-strict-aliasing` still in force inside it; the object byte-identical to a `-fno-reorder-blocks`
 * command-line build). GCC documents `optimize` as not for production code: a drift is caught by the frame guard
 * (`-Wframe-larger-than=0`) and the batteries' byte, register and stack pins. UD1's and UD2's routines keep their
 * reordered exits: their pins stand. floprw (UD3b) shares its exit the same way. */
#define ONE_EXIT __attribute__((optimize("no-reorder-blocks")))

/* `$fc12ac`: checkmedia's exit — D4's slot tested and dropped (the flags it returns), D5-D7 / A5 the caller's. */
static inline uint32_t leave_checkmedia(uint32_t answer)
{
    register uint32_t answer_in_d0 __asm__("d0") = answer;

    __asm__ volatile ("tst.l (%%sp)+\n\t"
                      "movem.l (%%sp)+,%%d5-%%d7/%%a5\n\t"
                      "unlk %%a6" : "+d"(answer_in_d0) : : "cc", "memory");
    return answer_in_d0;
}

/* $fc11e4 — checkmedia: Mediach of the drive; MAYBE re-reads the boot sector (RETRY reads again, IGNORE counts as read:
 * bug 5) and answers CHANGED where its serial is not the record's, else copies the drive's latch (the byte copied tested,
 * never re-read: §2.3) and clears the mode where it is clear. D0's high word the last answer's (the ROM's `clr.w d0`). */
ONE_EXIT uint32_t floppy_checkmedia(void)
{
    __asm__ volatile ("link %%a6,#0\n\t"                                                       /* ENTER */
                      "movem.l %%d4-%%d7/%%a5,-(%%sp)" : : : "memory");
    checkmedia_drive = drive_argument();
    IN_ITS_REGISTER(checkmedia_drive);
    /* (in A5 itself: A0 is the caller's where Mediach answers CHANGED — GCC's `movea.w / lea` through A0 is not) */
    drive_s_entry = (volatile uint8_t *)(intptr_t)(int16_t)(checkmedia_drive << DRIVE_BPB_SHIFT);
    IN_ITS_REGISTER(drive_s_entry);
    drive_s_entry += DRIVE_BPB_RECORDS;
    IN_ITS_REGISTER(drive_s_entry);
    register uint32_t answer __asm__("d0") = mediach_of_the_drive();
    mediach_answer = (int16_t)answer;
    IN_ITS_REGISTER(mediach_answer);    /* (the ROM's compares are D7's: GCC would compare a copy, and none is free) */
    if (mediach_answer == MEDIACH_CHANGED)
        return leave_checkmedia(answer);
    if (mediach_answer != MEDIACH_MAYBE)
        return leave_checkmedia(answer & LOW_WORD_CLEARED);
    do {
        transfer_answer = READ_THE_BOOT_SECTOR_OF(CHECKMEDIA_DRIVE);
        if (transfer_answer < 0)
            transfer_answer = CRITICAL_ANSWER_OF(CHECKMEDIA_DRIVE, transfer_answer);
    } while (transfer_answer == CRITICAL_RETRY);
    if (transfer_answer < 0)
        return leave_checkmedia(transfer_answer);
    /* `$fc126a..$fc128a`: the serial read against the record's, byte by byte SIGNED (`ext.w`), the index in D7 — each byte
     * into D0's and D1's LOW WORDS (their high words kept: the last answer's, the last call's D1), A0 the buffer. */
    answer = transfer_answer;
    register const volatile uint8_t *buffer __asm__("a0") = (const volatile uint8_t *)BOOT_DISK_BUFFER;
    IN_ITS_REGISTER(buffer);
    for (serial_index = 0; serial_index < BOOT_SERIAL_BYTES; ADVANCED(serial_index)) {
        __asm__ ("move.b %c3(%2,%5.w),%0\n\t"
                 "ext.w %0\n\t"
                 "move.b %c4(%6,%5.w),%1\n\t"
                 "ext.w %1"
                 : "+d"(answer), "+d"(leftover)
                 : "a"(buffer), "i"(BOOT_SERIAL_AT), "i"(DRIVE_BPB_SERIAL), "d"(serial_index), "a"(drive_s_entry));
        /* (the compare in place: in C GCC compares a copy of D0 it spills — measured) */
        __asm__ goto ("cmp.w %1,%0\n\t"
                      "bne %l2" : : "d"(answer), "d"(leftover) : "cc" : serial_differs);
    }
    register volatile uint8_t *latch_copy __asm__("a0") = (volatile uint8_t *)(intptr_t)(int16_t)checkmedia_drive;
    IN_ITS_REGISTER(latch_copy);
    latch_copy += FLOPPY_WP_SEEN;
    IN_ITS_REGISTER(latch_copy);
    table_entry = (int16_t)checkmedia_drive;
    IN_ITS_REGISTER(table_entry);
    table_entry += FLOPPY_WP_LATCH;
    IN_ITS_REGISTER(table_entry);
    /* `$fc129c`: the latch copied memory to memory and the flags of THE BYTE COPIED tested — D0 holds the answer, so C has
     * no data register to carry the byte through (an `asm goto`: the ROM's `move.b (a1),(a0) / bne`) */
    __asm__ goto ("move.b (%1),(%0)\n\t"
                  "bne %l2" : : "a"(latch_copy), "a"(table_entry) : "cc", "memory" : latched);
    register volatile uint8_t *mode_byte __asm__("a0") = (volatile uint8_t *)(intptr_t)(int16_t)checkmedia_drive;
    IN_ITS_REGISTER(mode_byte);
    mode_byte += FLOPPY_MEDIA_MODE;
    IN_ITS_REGISTER(mode_byte);
    *mode_byte = MEDIACH_UNCHANGED;
latched:
    return leave_checkmedia(answer & LOW_WORD_CLEARED);
serial_differs:
    return leave_checkmedia(MEDIACH_CHANGED);
}

#undef checkmedia_drive
#undef mediach_answer
#undef serial_index

/* ==== D4 UD3b: floprw ==================================================================================================
 * floprw keeps a pass's sector count in D3, its sector in the cylinder in D4 (the quotient above it: `divs` and `swap`),
 * its side in D5, its track in D6 (the remainder above it), its answer in D7 (the first pass's D7 Rwabs's drive, its
 * high word the caller's), the record in A5 — the images the lower driver saves at $a28. D7's LONG is read and written by
 * asm alone: its global is Getbpb's word (`sector_bytes`), and one register takes one global. */
register int16_t pass_count __asm__("d3");
register int16_t cylinder_sector __asm__("d4");
#define pass_side transfer_answer
#define pass_track cluster_sectors
#define floprw_answer sector_bytes      /* D7: the LONG answer, its global Getbpb's word (the asm alone reads the long) */

#define FLOPRW_ARGUMENT(offset, type) (*(type *)(rom_frame + (offset)))
#define FLOPRW_ODD (*(int16_t *)(rom_frame + FLOPRW_ODD_SLOT))
#define FLOPRW_TRANSFER (*(uint32_t *)(rom_frame + FLOPRW_TRANSFER_SLOT))
#define AT_A6(offset) AS_ASM_TEXT(offset) "(%%a6)"

/* `$fc1394..$fc13a8`: the record number divided (SIGNED, R-UD-11 bug 8) by the cylinder — the track in D6's low word, the
 * remainder above it; the sector in the cylinder in D4's low word, the track above it (`swap`): the whole longs the lower
 * driver saves, so one asm (in C the frame guard fails: an 8-byte spill, measured by review RUD3b). */
static inline void place_the_record(void)
{
    __asm__ volatile ("move.w %c2(%%a6),%0\n\t"
                      "ext.l %0\n\t"
                      "divs.w %c3(%4),%0\n\t"
                      "move.w %c2(%%a6),%1\n\t"
                      "ext.l %1\n\t"
                      "divs.w %c3(%4),%1\n\t"
                      "swap %1"
                      : "=d"(pass_track), "=d"(cylinder_sector)
                      : "i"(FLOPRW_RECORD), "i"(DRIVE_BPB_CYLINDER), "a"(drive_s_entry) : "cc");
}

/* `$fc1402..$fc1420` (and Flopver's, Floprd's): the transfer `entry` of the pass — the count where SP stands, side, track,
 * sector, the drive, the unread long, the buffer (`buffer`: asm text) — its answer moved to D7 (`move.l d0,d7`). */
#define TRANSFER(entry, buffer) ({                                                                                         \
    register uint32_t answer_ __asm__("d0");                                                                              \
    __asm__ volatile ("move.w %5,(%%sp)\n\t"                                                                              \
                      "move.w %6,-(%%sp)\n\t"                                                                             \
                      "move.w %7,-(%%sp)\n\t"                                                                             \
                      "move.w %8,-(%%sp)\n\t"                                                                             \
                      "move.w %c2(%%a6),-(%%sp)\n\t"                                                                      \
                      "clr.l -(%%sp)\n\t"                                                                                 \
                      "move.l " buffer ",-(%%sp)\n\t"                                                                      \
                      "jsr (%c3).l\n\t"                                                                                   \
                      "adda.l #%c4,%%sp\n\t"                                                                              \
                      "move.l %0,%1"                                                                                      \
                      : "=d"(answer_), "=d"(floprw_answer)                                                                \
                      : "i"(FLOPRW_DRIVE), "i"(entry), "i"(FLOPRD_ARGUMENT_BYTES),                                        \
                        "d"(pass_count), "d"(pass_side), "d"(pass_track), "d"(cylinder_sector)                            \
                      : ROM_CALL_CLOBBERS);                                                                               \
    answer_; })

/* `$fc13f2..$fc1400`, `$fc1490..$fc149e`: the bounce (ours, `floppy_bounce`) of 512 bytes `from` -> `to` (asm text), `to`
 * laid where SP stands. */
#define BOUNCE(from, to) __asm__ volatile ("move.l " to ",(%%sp)\n\t"                                                    \
                                           "move.l " from ",-(%%sp)\n\t"                                                  \
                                           "jsr (floppy_bounce).l\n\t"                                                        \
                                           "addq.l #4,%%sp" : : : "d0", ROM_CALL_CLOBBERS)
#define THE_BUFFER AT_A6(FLOPRW_BUFFER)
#define THE_TRANSFER AT_A6(FLOPRW_TRANSFER_SLOT)
#define THE_BOUNCE_BUFFER "#" AS_ASM_TEXT(BOOT_DISK_BUFFER)

/* `$fc1454..$fc145e`: getiword of the verify's list (its first word: a sector listed) — the argument where SP stands. */
static inline uint16_t first_listed(void)
{
    register uint32_t value __asm__("d0");

    __asm__ volatile ("move.l %1,(%%sp)\n\t"
                      "jsr floppy_getiword"
                      : "=d"(value) : "i"(BOOT_DISK_BUFFER) : ROM_CALL_CLOBBERS);
    return value;
}

/* `$fc14a4..$fc14b4`: the critical handler asked of D7 — the drive where SP stands, D7's low word pushed under it
 * (R-UD-11 bug 12) — its answer D7's too. D0 it. */
static inline int32_t critical_answer_of_the_error(void)
{
    register int32_t answer __asm__("d0");

    __asm__ volatile ("move.w %c2(%%a6),(%%sp)\n\t"
                      "move.l %1,%0\n\t"
                      "move.w %0,-(%%sp)\n\t"
                      "jsr (floppy_critical_call).l\n\t"
                      "addq.l #2,%%sp\n\t"
                      "move.l %0,%1"
                      : "=d"(answer), "+d"(floprw_answer) : "i"(FLOPRW_DRIVE) : ROM_CALL_CLOBBERS);
    return answer;
}

/* `$fc14c6..$fc14ca`: our checkmedia of the drive, laid where SP stands (the ROM's `bsr.w`; ours by name). D0 its answer. */
static inline uint32_t checkmedia_of_floprw_s_drive(void)
{
    register uint32_t answer __asm__("d0");

    __asm__ volatile ("move.w %c1(%%a6),(%%sp)\n\t"
                      "jsr floppy_checkmedia" : "=d"(answer) : "i"(FLOPRW_DRIVE) : ROM_CALL_CLOBBERS);
    return answer;
}

/* `$fc14e8..$fc14ee`: the pass's bytes, D3 sign-extended shifted by D1 = 9 — the D1 the ROM leaves (C sign-extends
 * through A0, `movea.w d3,a0`, and A0 is held at the return: measured). D0 them. */
static inline int32_t bytes_passed(void)
{
    register int32_t bytes __asm__("d0");

    __asm__ ("move.w %2,%0\n\t"
             "ext.l %0\n\t"
             "moveq #%c1,%%d1\n\t"
             "asl.l %%d1,%0" : "=d"(bytes) : "i"(FLOPRW_SECTOR_SHIFT), "d"(pass_count) : "d1", "cc");
    return bytes;
}

#define D7_IS(value) __asm__ volatile ("moveq #%c1,%0" : "=d"(floprw_answer) : "i"(value))

/* `$fc1506`: floprw's exit — D2's slot tested and dropped (the flags it returns), D3-D7 / A5 the caller's. */
static inline uint32_t leave_floprw(uint32_t answer)
{
    register uint32_t answer_in_d0 __asm__("d0") = answer;

    __asm__ volatile ("tst.l (%%sp)+\n\t"
                      "movem.l (%%sp)+,%%d3-%%d7/%%a5\n\t"
                      "unlk %%a6" : "+d"(answer_in_d0) : : "cc", "memory");
    return answer_in_d0;
}

/* $fc1340 — floprw: Rwabs's transfer, a pass each track's side — an odd buffer every pass one sector through $16da (the
 * read copied back even where it failed: bug 6); the write verified where `_fverify` asks (a sector listed: -16); a
 * failure the critical handler's (RETRY again, below flag 2 after checkmedia: CHANGED E_CHNG). A record with no cylinder
 * made one side of 9 (bug 7); the record number divided signed (bug 8). */
ONE_EXIT uint32_t floppy_floprw(void)
{
    __asm__ volatile ("link %%a6,#-%c0\n\t"                                                   /* ENTER */
                      "movem.l %%d2-%%d7/%%a5,-(%%sp)" : : "i"(FLOPRW_LOCALS) : "memory");
    drive_s_entry = (volatile uint8_t *)(intptr_t)(int16_t)(FLOPRW_ARGUMENT(FLOPRW_DRIVE, int16_t) << DRIVE_BPB_SHIFT);
    IN_ITS_REGISTER(drive_s_entry);
    drive_s_entry += DRIVE_BPB_RECORDS;
    IN_ITS_REGISTER(drive_s_entry);
    FLOPRW_ODD = FLOPRW_ARGUMENT(FLOPRW_BUFFER_LOW_BYTE, uint8_t) & 1;
    if (!RECORD_FIELD(DRIVE_BPB_CYLINDER)) {
        RECORD_FIELD(DRIVE_BPB_CYLINDER) = FLOPRW_NEVER_LOGGED_IN;
        RECORD_FIELD(DRIVE_BPB_SPT) = FLOPRW_NEVER_LOGGED_IN;
    }
    while (FLOPRW_ARGUMENT(FLOPRW_COUNT, int16_t)) {
        FLOPRW_TRANSFER = FLOPRW_ODD ? BOOT_DISK_BUFFER : FLOPRW_ARGUMENT(FLOPRW_BUFFER, uint32_t);
        place_the_record();
        if (cylinder_sector >= RECORD_FIELD(DRIVE_BPB_SPT)) {
            pass_side = 1;
            cylinder_sector -= RECORD_FIELD(DRIVE_BPB_SPT);
        } else {
            pass_side &= LOW_WORD_CLEARED;
        }
        if (FLOPRW_ODD) {
            pass_count = 1;
        } else {        /* the rest of the side, or the count where it is the smaller (in place: 6 B under the ROM's form) */
            pass_count = RECORD_FIELD(DRIVE_BPB_SPT) - cylinder_sector;
            if (pass_count >= FLOPRW_ARGUMENT(FLOPRW_COUNT, int16_t))
                pass_count = FLOPRW_ARGUMENT(FLOPRW_COUNT, int16_t);
        }
        ++cylinder_sector;
again:
        if (FLOPRW_ARGUMENT(FLOPRW_WRITE_BYTE, uint8_t) & 1) {
            if (FLOPRW_TRANSFER != FLOPRW_ARGUMENT(FLOPRW_BUFFER, uint32_t))
                BOUNCE(THE_BUFFER, THE_TRANSFER);
            if (!TRANSFER(ROM_FLOPPY_FLOPWR, THE_TRANSFER) && *(volatile int16_t *)SYSVAR_FVERIFY
                && !TRANSFER(ROM_FLOPPY_FLOPVER, THE_BOUNCE_BUFFER) && first_listed())
                D7_IS(FLOPRW_BAD_SECTORS);
        } else {
            TRANSFER(ROM_FLOPPY_FLOPRD, THE_TRANSFER);
            if (FLOPRW_TRANSFER != FLOPRW_ARGUMENT(FLOPRW_BUFFER, uint32_t))
                BOUNCE(THE_TRANSFER, THE_BUFFER);
        }
        __asm__ goto ("tst.l %0\n\t"
                      "bge %l1" : : "d"(floprw_answer) : "cc" : transferred);
        if (critical_answer_of_the_error() == CRITICAL_RETRY
            && FLOPRW_ARGUMENT(FLOPRW_FLAG, int16_t) < RWABS_NO_MEDIA_CHECK
            && (int16_t)checkmedia_of_floprw_s_drive() == MEDIACH_CHANGED)
            D7_IS(RWABS_MEDIA_CHANGED);
transferred:
        __asm__ goto ("cmpi.l #%c0,%1\n\t"
                      "beq %l2" : : "i"(CRITICAL_RETRY), "d"(floprw_answer) : "cc" : again);
        __asm__ goto ("tst.l %0\n\t"
                      "blt %l1" : : "d"(floprw_answer) : "cc" : failed);
        FLOPRW_ARGUMENT(FLOPRW_BUFFER, int32_t) += bytes_passed();
        FLOPRW_ARGUMENT(FLOPRW_RECORD, int16_t) += pass_count;
        FLOPRW_ARGUMENT(FLOPRW_COUNT, int16_t) -= pass_count;
    }
    return leave_floprw(0);
failed:
    {
        register uint32_t answer __asm__("d0");
        __asm__ ("move.l %1,%0" : "=d"(answer) : "d"(floprw_answer));
        return leave_floprw(answer);
    }
}

/* `$fc1300`: our checkmedia of Rwabs's drive (D7) laid in D5's slot where SP stands; its answer SIGN-EXTENDED into D6 too
 * (`ext.l d0 / move.l d0,d6`: floprw saves D6 whole in its frame). */
static inline int32_t checkmedia_of_the_drive(void)
{
    register uint32_t answer __asm__("d0");

    __asm__ volatile ("move.w %%d7,(%%sp)\n\t"
                      "jsr floppy_checkmedia\n\t"
                      "ext.l %0\n\t"
                      "move.l %0,%%d6" : "=d"(answer) : : "d6", ROM_CALL_CLOBBERS);
    return answer;
}

/* `$fc130e..$fc1318`: checkmedia's non-zero answer, D6's copy: CHANGED made E_CHNG, the answer into D0 (in D6 as the ROM's:
 * in C GCC spills the answer to (sp), which the frame guard refuses — review RUD3a's probe, two C forms, 4 B each). */
static inline uint32_t e_chng_where_changed(void)
{
    register uint32_t answer __asm__("d0");

    __asm__ ("cmpi.l #%c1,%%d6\n\t"
             "bne.s 1f\n\t"
             "moveq #%c2,%%d6\n"
             "1:\tmove.l %%d6,%0" : "=d"(answer) : "i"(MEDIACH_CHANGED), "i"(RWABS_MEDIA_CHANGED) : "d6", "cc");
    return answer;
}

/* `$fc131c..$fc1330`: our floprw of the transfer — the count in D5's slot where SP stands, the drive (D7), the record, the
 * buffer, the flag — the ROM's `bsr` made a `jsr` by name, at the same depth. D0 its answer. */
static inline uint32_t floprw_of_the_transfer(void)
{
    register uint32_t answer __asm__("d0");

    __asm__ volatile ("move.w %c1(%%a6),(%%sp)\n\t"
                      "move.w %%d7,-(%%sp)\n\t"
                      "move.w %c2(%%a6),-(%%sp)\n\t"
                      "move.l %c3(%%a6),-(%%sp)\n\t"
                      "move.w %c4(%%a6),-(%%sp)\n\t"
                      "jsr floppy_floprw\n\t"
                      "adda.l #%c5,%%sp"
                      : "=d"(answer)
                      : "i"(RWABS_COUNT), "i"(RWABS_RECORD), "i"(RWABS_BUFFER), "i"(RWABS_FLAG), "i"(FLOPRW_ARGUMENT_BYTES)
                      : ROM_CALL_CLOBBERS);
    return answer;
}

/* `$fc1336`: Rwabs's exit — D5's slot tested and dropped (the flags it returns), D6 / D7 the caller's. */
static inline uint32_t leave_rwabs(uint32_t answer)
{
    register uint32_t answer_in_d0 __asm__("d0") = answer;

    __asm__ volatile ("tst.l (%%sp)+\n\t"
                      "movem.l (%%sp)+,%%d6-%%d7\n\t"
                      "unlk %%a6" : "+d"(answer_in_d0) : : "cc", "memory");
    return answer_in_d0;
}

#define RWABS_ARGUMENT(offset, type) (*(const type *)(rom_frame + (offset)))

/* $fc12b6 — Rwabs (`hdv_rw`): drive 2 and up E_UNDEV, no drive counted -2, a NULL buffer the count's low byte made the
 * drive's mode (bug 9) and 0; below flag 2 checkmedia first (CHANGED: E_CHNG, any other non-zero its answer); then
 * floprw. The drive and the flag compared SIGNED (bug 4). */
ONE_EXIT uint32_t floppy_rwabs(void)
{
    __asm__ volatile ("link %%a6,#0\n\t"                                                       /* ENTER */
                      "movem.l %%d5-%%d7,-(%%sp)" : : : "memory");
    uint32_t answer;

    sector_bytes = RWABS_ARGUMENT(RWABS_DRIVE, int16_t);
    if (sector_bytes >= FLOPPY_DRIVES)
        answer = MEDIACH_UNKNOWN_DRIVE;
    else if (!*ram16(SYSVAR_NFLOPS))
        answer = RWABS_NO_DRIVES;
    else if (!RWABS_ARGUMENT(RWABS_BUFFER, uint32_t)) {
        answer = RWABS_ARGUMENT(RWABS_COUNT, uint16_t);
        drive_index = RWABS_ARGUMENT(RWABS_DRIVE, int16_t);
        IN_ITS_REGISTER(drive_index);
        table_entry = FLOPPY_MEDIA_MODE + drive_index;
        IN_ITS_REGISTER(table_entry);
        *(volatile uint8_t *)table_entry = (uint8_t)answer;
        answer = 0;
    } else if (RWABS_ARGUMENT(RWABS_FLAG, int16_t) < RWABS_NO_MEDIA_CHECK && checkmedia_of_the_drive())
        answer = e_chng_where_changed();
    else
        answer = floprw_of_the_transfer();
    return leave_rwabs(answer);
}

/* ==== BX1c (R-BX1c-1): THE THREE BIOS-REGION ROUTINES ONLY THE FLOPPY DRIVER CALLS — ours, by name =====================
 * Every caller the ROM has of them lies in the floppy driver's own text, which ours replaces whole, so no jump is laid at
 * their entries: each is its ROM routine's instructions, the ROM's text in the harness's NEVER_RUN. LINKED LAST, past every
 * routine above, so no address of the driver moved; priced inside the floppy rows' whole call (R-BX1c-4), outside the
 * upper driver's own column. */

/* $fc0c2e — the hdv_init thunk: `hdv_init`'s routine entered by the ROM's own push-and-return. */
void floppy_hdv_init_thunk(void)
{
    __asm__ volatile ("move.l (%c0).l,-(%%sp)" : : "i"(SYSVAR_HDV_INIT) : "memory");
}

/* $fc0c0c — the bounce: 512 bytes from the first argument to the second, eight `move.b`s a pass, as the ROM's (C would
 * neither unroll it so nor keep A1 the caller's scratch). */
void floppy_bounce(void)
{
    __asm__ volatile ("movea.l 4(%%sp),%%a0\n\t"
                      "movea.l 8(%%sp),%%a1\n\t"
                      "move.w #%c0,%%d0\n"
                      "1:\n\t"
                      ".rept %c1\n\t"
                      "move.b (%%a0)+,(%%a1)+\n\t"
                      ".endr\n\t"
                      "dbf %%d0,1b"
                      : : "i"(FLOPPY_BOUNCE_PASSES - 1), "i"(FLOPPY_BOUNCE_UNROLLED) : "d0", "a0", "a1", "memory");
}

/* $fc07e8 — the critical-error call: `etv_critic`'s routine pushed, then the ROM's FALL-IN to the handler's default
 * ($fc07ee, `moveq #-1,d0 / rts`: unported until BIND, R-BX1-4) a TAIL JUMP — R-BX1c-3: +6 bytes in the aim, its cycles
 * netted from the routine's own until BIND, read off the profile at `floppy_critical_tail`. */
void floppy_critical_call(void)
{
    __asm__ volatile ("move.l (%c0).l,-(%%sp)\n\t"
                      ".globl floppy_critical_tail\n"
                      "floppy_critical_tail:\n\t"
                      "jmp (%c1).l"
                      : : "i"(SYSVAR_ETV_CRITIC), "i"(ROM_ETV_CRITIC_DEFAULT) : "memory");
    __builtin_unreachable();
}

#endif /* RECREATE_HOST_DIFFERENTIAL */
