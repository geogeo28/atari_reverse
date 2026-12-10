/* THE FLOPPY'S UPPER DRIVER in C (D4 phase UD1: hdv_init and hdv_boot) — the ROM's [$fc0f44, $fc0fc0) and
 * [$fc1560, $fc15f8), each reached through a 6-byte `jmp` laid at its ROM entry (R-P4-2), so the vectors the head
 * installs ($46a, $47a) and the ROM's own thunk reach ours unchanged.
 *
 *   $fc0f44  hdv_init: Mediach's delay 300 ticks, no drive counted, the one-drive letter A:; for drives 0 and 1 the
 *            media-change mode cleared, the drive PROBED (the lower driver, `$fc173a`), its answer kept at $8062[d];
 *            each drive that answers 0 counted, and `_drvbits` |= 3 (BOTH letters, whichever drive: a ROM bug, kept)
 *   $fc1560  hdv_boot: hdv_init again, through the ROM's thunk ($fc0c2e: `move.l hdv_init,-(sp) / rts`); no drive: 2;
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
#include <stdint.h>

#include "addrs.h"
#include "boot/sysvars.h"
#include "boot/launch.h"
#include "boot/floppy.h"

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

/* `$fc1568`: hdv_init through the ROM's thunk ($46a's routine — ours, by its jump), from hdv_boot's frame. */
static inline void hdv_init_through_the_thunk(void)
{
    __asm__ volatile ("jsr (%c0).l" : : "i"(ROM_HDV_INIT_THUNK) : "d0", ROM_CALL_CLOBBERS);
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

#endif /* RECREATE_HOST_DIFFERENTIAL */
