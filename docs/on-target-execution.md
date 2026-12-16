# Running the Reconstruction On Real Hardware

The differential harness proves your reconstructed C produces the **same memory image** as the
original, instruction-for-instruction, against the Musashi oracle. That is a strong guarantee — but
it is not the same as "the game runs." The last mile is compiling the verified cores back into a
standalone GEMDOS `.PRG` and running them on a real 68000 (Hatari, or hardware). This doc is about
that step and the class of bugs that **only** appears there.

Two reference builds exist. `projects/buggyboy/recreate/render/atari/` (`game_main.c` + `game_os.s`
+ `game_build.sh`) is the older and larger; `projects/joust/recreate/atari/` is the second, and
differs in ways worth reading both for — its OS seam is the **include path** rather than the linker
(the kit's `os_*` helpers are `static inline`, so there is no symbol to override), it keeps the
kit's staged-file model on target instead of using real GEMDOS, and it stays in user mode. Read
either README for the concrete wiring. This doc generalises the lessons.

**It is a long file, so here is what is in it.** *Getting there:* the harness's blindness and
[measuring it before you choose what to port](#measure-the-blindness-before-you-choose-what-to-reconstruct);
[the seam pattern](#the-seam-pattern) and the two ways a seam leaks. *What goes wrong:* the
[fifteen-class bug taxonomy](#bug-taxonomy-1-5-in-buggyboy-6-8-in-joust-9-12-in-wonder-boy-13-in-zynaps-14-15-in-the-tos-102-recreate),
each written from a build that hit it. *Going faster:* [sizing the gap](#sizing-the-gap-in-class-13--the-ways-a-cost-instrument-lies),
[the asm twin](#the-asm-twin--the-originals-own-instructions-inside-the-port),
[fitting the machine](#fitting-the-machine--measuring-a-memory-budget-instead-of-assuming-one).
*Proving it:* [the six observable surfaces](#the-observable-surfaces), the
[diagnostic toolkit](#diagnostic-toolkit), and
[making two runs of two binaries comparable](#making-two-runs-of-two-binaries-comparable).
*Changing it:* [verifying a fix without breaking verification](#verifying-an-on-target-fix-without-breaking-verification)
and [adding behaviour on purpose](#adding-behaviour-on-purpose--the-deliberate-divergence).

## The core insight: the harness is blind to everything the oracle models as a no-op

The oracle services hardware and OS the game touches with *fixed, image-only semantics* (see
`os.h` / `tos-os-calls.md`): a palette write, a `Vsync`, a `Dosound`, a non-blocking console poll —
all return a modelled value and touch **no image bytes**. That is exactly what makes the
differential test clean. It is also exactly what the test **cannot see**. Anything whose only
effect is off-image is invisible to verification:

| Dimension the harness ignores | Why it's invisible | Bites you on-target as… |
|-------------------------------|--------------------|--------------------------|
| **Hardware timing** (`Vsync`, interrupt cadence) | modelled as a no-op returning 0 | animations run at full CPU speed; interrupt-driven work (sound) starves |
| **Endianness / codegen** | the `.so` and the PRG produce identical *values*, just at different cost | 4–8× slowdown from byte-shuffle or call-heavy inner loops |
| **Trap/ABI glue** (`game_os.s` wrappers) | not exercised by the harness at all — the oracle models the trap directly | wrong register/stack slot → silent no-op or hang |
| **Real OS/hardware behaviour** the model simplifies | oracle returns a constant (e.g. console = "no key") | a path that "can't happen" in the model does happen live |

**Working rule:** every one of these is a real bug surface with **zero test coverage**. When
on-target behaviour diverges from the harness-verified image, suspect one of these four dimensions
before you suspect the reconstructed logic — the logic is the one part that *is* verified.

### Measure the blindness BEFORE you choose what to reconstruct

That blindness is not uniform across a program, and its distribution decides the reconstruction
order. Measure it first, with `tools/hw_scan.sh` + `tools/hw_portability.py`: they read every
hardware access out of the Ghidra DB, sort each function into a tier by what the oracle would do
with it, and close the tiers over the call graph. Both are game-agnostic; the worked example is
`projects/wonderboy/recreate/PORTABILITY.md`.

The tiers are the shim's own behaviour, restated per function:

| tier | the oracle's behaviour | what a green differential means |
|---|---|---|
| T0 CLEAN | no off-image access | it means what you think |
| T1 PSG_WRITE_ONLY | the modelled write ledger (PSG bytes, `Dosound`) captures it | verified, including the off-image effect |
| T2 SEEDED_READ | a byte read of an address either seeded model owns — the PSG read-back port, or one of the modeled hardware bytes (`os.h`'s `OS_HW_*` set: MFP GPIP, shifter sync, and the shifter's two video-counter bytes) — is **served** from a file the case declares (`psg_seed=` / `hw_seed=`) and recorded in an ordered ledger both sides keep | verified — the value is a declared input, and an undeclared one is refused, never guessed. What it costs is a **case obligation**: the case must say which machine it means, and a byte the machine changes on its own may be read only once per run |
| T3 HW_WRITE_ONLY | the write is silently dropped, seeded bytes included | the memory effect is verified; **the hardware effect is untested**. A later read of an address the run WROTE is refused as stale, which no declaration can fix |
| T4 HW_READ | the read returns 0, on BOTH sides — for every address **outside** the two modeled sets | **falsely green** if a branch depends on it; merely incomplete if not |
| T5 HARD_REJECT | the run is refused, and no mode lifts it | not verifiable at all |
| T6 UNMEASURABLE | the code cannot be read statically (self-decrypting protection) | there is no source text to port |

> The table above moved **twice on 2026-08-07**, and the two changes are different in kind — a
> report has to be read against the right one:
>
> 1. **Tier NUMBERS changed** when `T2 PSG_SEEDED_READ` was inserted (kit Phase 6 made the PSG
>    read-back servable; `projects/wonderboy/recreate/PORTABILITY.md` §0g has the old→new mapping).
>    **Any report generated before that uses the old six-tier numbering**, in which today's
>    T3/T4/T5/T6 were T2/T3/T4/T5.
> 2. **Then T2 was RENAMED, not renumbered** — `PSG_SEEDED_READ` → `SEEDED_READ` — when kit Phase 7
>    made `$fffa01` and `$ff820a` seeded bytes of the same kind (§0i). Numbering is unchanged, so
>    only the LABEL distinguishes a report from between the two changes; in one of those, those two
>    addresses read as T4. They are T2 today, and the eight functions that left the false-green
>    count with them are named in §0i.
>
> A 16/32-bit read taking a seeded byte in is **T5**, not T2: the model would have to fabricate the
> register beside it, so it is recorded and refused, and no seed lifts it.

**T4-with-a-branch is the tier to hunt.** T5 announces itself — the run fails, loudly, and so does a
T2 whose seed the case forgot to declare. T4 does not: the same wrong value reaches both sides and
the diff agrees on a fiction. That asymmetry is the whole point of the lattice — a tier that *stops*
you has already done its job, and the dangerous tier is the one that lets the run finish. Telling
"steers a branch" from "stored and ignored" needs dataflow from the read to the first conditional
branch that consumes it, not a count of operands. Two measured examples of what it costs:

* BuggyBoy's `$ffff820a` 50/60 Hz music-tempo branch was invisible to its **entire** differential and
  only surfaced on real hardware.
* Wonder Boy polls `btst #5,$fffa01 / bne` for FDC-done. That line is **active low**, so a permanent
  0 reads as *"already finished"*: under the oracle the poll returns success on its first status
  test, in 107 instructions, having moved not one byte. A reconstruction that does the same is
  "verified". **Then measure the layer above before you generalise it** — the same game's *command*
  entries reject that fabricated status and report hard failure (`$fffb` / `$fffd`) while mutating
  driver state, so "the driver reports success" was true of the polls and false of the driver.
  A T4 read makes the code believe a fiction; which fiction, and what each caller does with it, is
  a separate measurement per entry point.

> Both examples above are **T2 today**, and they are why: kit Phase 7 put exactly those two
> addresses in the seeded set, so a differential that declares neither is now refused instead of run
> (§0i). The measurements stand — what a `0` in those bytes DOES is unchanged, and a case is free to
> declare a `0` — but the fiction is now written down in the case rather than invented by the shim.
> Read them as the defects the tier was named from, not as live instances of it; the live ones are
> the FDC/DMA status registers, which Phase 7 deliberately leaves unmodeled because a per-run seed
> cannot express a register that must CHANGE between two reads.

Three rules the measurement itself has to follow:

1. **Use the disassembler's reference model, not an operand scan.** In Wonder Boy 15 % of hardware
   accesses are register-indirect (`lea $ff8240,a0` then `clr.l (a0)+`) and an operand scan sees
   none of them. Cross-check the total against a linear sweep of the *whole* image and explain
   every difference — a sweep sees code the disassembler never reached, and manufactures hits
   inside data and ciphertext.
2. **A tier is a property of the code, not of a run.** A T5 function comes back green on any run
   whose data never reaches the offending access. Verify the tier empirically on a chosen case, and
   say which case.
3. **State the coverage of the measurement as loudly as its result.** If the disassembler only
   reached 46 % of what you believe is code, every tier total is a statement about that 46 %.
4. **The CALL-GRAPH half is a claim about the calls Ghidra RESOLVED, not about the calls the code
   makes.** The scan closes each tier over its call graph, so a missing edge understates a
   function's closure exactly the way a missed operand understates its hardware use — and it
   understates it *silently*, as "clean, one callee, port it". Two things follow, and the second is
   the one that bites.
   * **Read the `I` ledger before you read the `E` edges.** A call the scan could not resolve is not
     dropped: it is emitted as an `I` record (function, instruction, text) and `hw_portability.py`
     lists every one of them under "unresolved indirect call/jump site(s)", with the standing warning
     that a transitive tier is a LOWER bound wherever one appears. An unresolved `jsr d16(An)` lands
     there — Wonder Boy's ledger opens with `I 0x716 0x726 jsr (0xe,A0)`. A one-callee function
     whose `I` ledger is non-empty is not a one-callee function, and that is visible without reading
     a byte of its body.
   * **The dangerous site is the one that appears in NEITHER ledger** — no `E` edge, no `I` row. Then
     nothing in the output says anything is missing. Wonder Boy had a measured instance — `$bbca`'s
     `lea $17adc.l,a1 / jsr 56(a1)` at `$bca2` — and the 2026-08-05 diagnosis found TEN such drops
     in one image, all the same mechanism: **Ghidra's 68000 sleigh models `jsr/jmp (d16,An)` one
     dereference too deep** (`68000.sinc` exports the operand as a MEMORY varnode and spells the
     instruction `call [operand]`), so constant propagation "resolves" the call to the four bytes
     STORED AT the effective address — an opcode, in no function — and a scan that walks the flow
     references drops the site silently, while `getFlows().length != 0` keeps it out of the `I`
     ledger too. The EA the propagator really computed survives as the instruction's READ data
     reference, which is how `HwPortabilityScan.java` now recovers the true target: when a computed
     transfer's pcode reaches its target through a `LOAD`, take the READ reference as the edge, and
     emit `I` whenever a computed transfer produced no row at all — **every call/jump in exactly one
     ledger** is the invariant a scan of this class must keep. (68000-specific by design: on x86 a
     `call [ebx+4]` dereference is genuine and this correction would be wrong.)
   `$bf4e` is the same silence from a different cause: it is reported as a 16-byte function with no
   callees, and its 16 bytes have no `rts` — they **fall through** into a 210-byte plotter with eight
   `bsr` callers of its own. Neither miss is exotic, and both are cheap to catch: before porting
   anything the scan calls a leaf or a one-callee non-leaf, read the body to its `rts` and resolve
   every `jsr`/`jmp` in it by hand.
   Where a count of call *sites* is recorded, say which encodings the scan covered — `bsr.s/w/l`,
   `jsr`/`jmp` through `abs.l`/`abs.w`, `jsr d16(pc)` — and that a call through a register or a jump
   table is outside all of them.

## The seam pattern

Cores that only make sense with real hardware are written as a **seam**: a no-op (or modelled)
definition compiled into the harness `.so`, and a *strong override* linked only into the PRG that
does the real hardware work. This keeps the differential test byte-identical while letting the
standalone build talk to the metal.

Two mechanisms, both in the BuggyBoy tree:

- **`BB_WEAK`** (see `include/buggyboy.h`): the core defines the function `__attribute__((weak))`;
  `game_main.c` supplies a strong override the PRG linker prefers. Used for `g_flip_screen`,
  `g_wait_vbl_set_offset`.
- **Excluded-from-PRG file**: `src/os.c` (the OS glue) is compiled into the `.so` but *omitted*
  from the PRG's core list; `game_main.c` provides the real versions. Used for `g_read_joystick`,
  `g_vsync`, `g_console_scancode`, `g_xbios_setpalette`.

Both give the same result: **one definition on each side, verified behaviour unchanged.** When you
add a seam, the core/no-op side must have **no image effect** (or the oracle-modelled effect) so the
differential test still holds; put the real trap/hardware poke only in the PRG override, and gate it
on `hw_ready` if it touches supervisor-only I/O space (`$ffff8xxx`, `$fffffcxx`) before `Super(0)`.

### Two ways a seam leaks the harness into the shipped program

A seam exists so the harness's version of a service and the machine's version can differ. The
failure worth naming is the reverse: something that exists **only** because the harness must
terminate, or must build twice, ending up compiled into the `.PRG`.

- **An off-target cap that reaches the target.** The kit's wait helpers give up after a fixed poll
  count, so a wait no test case released becomes a named refusal instead of a hung suite; on the
  machine the interrupt really does write the byte and the spin has to be unbounded, which is why a
  target build supplies its own uncapped versions behind the include-path seam. Zynaps' review found
  two waits that could not use the kit helper at all — one interrogates the IKBD before each look, the
  other draws a whole frame — and that had therefore **spelt the cap in the CORE**, which the target
  build compiles into the program. On iron that would have dismissed the high-score screen after
  4,096 interrogations with nobody touching the stick, and abandoned a player at the name prompt
  after 4,096 frames. Both now go through one give-up helper whose body the target build compiles away
  (`projects/zynaps/recreate/STATUS.md`, "THE BUSY-WAIT SEAM"). **A bound that exists for the harness
  belongs behind the seam; a core that spells one is shipping it.**
- **An `#ifdef` inside a header that every verified core includes.** A trainer's keyboard tap was
  first written that way, which makes a *verified core compile differently between the two builds* —
  the one thing a containment gate is there to prevent, and the one thing it cannot see: the gate asks
  which headers reach which cores, not what the preprocessor then did with them. The fix was to make
  the tap unconditional and let the purist build link an empty body (`3df8ebe`). The same reasoning is
  why the containment check has to read the include *closure* rather than the `#include` lines —
  class 13's shim bullet has that mechanism.

A bound that legitimately differs across the two shores is a third shape and is not a leak, but it is
still a residual: see "Fitting the machine" below for the image-bounds helper whose two arms stop at
different addresses off target and on, and which is recorded as unpinned rather than argued away.

## Bug taxonomy (1-5 in BuggyBoy, 6-8 in Joust, 9-12 in Wonder Boy, 13 in Zynaps, 14-17 in the TOS 1.02 recreate)

Entries **1-9 and 11-13 were each HIT in a real build** and are written from the wreckage — 11 and
12 on a real Atari, by a person who switched the machine on, and 13 by a port that passed every
check it had. **Entry 10 was not**: it is the one
shape here that a review caught at the design stage, before the build that would have carried it
shipped — which is why it reads as a method rather than as a post-mortem, and why it is worth having
anyway. A shape that is cheap to avoid once you have seen it named is exactly what a taxonomy is
for; the honest label there is "avoided", not "survived". **Two more "avoided" shapes are written up
outside this list** because they belong beside the mechanism they abuse — the harness cap and the
per-build `#ifdef` in "Two ways a seam leaks the harness into the shipped program" above. Each would
have shipped a real defect and each was caught in review; read them with these. **Entry 14 sits
between the two**: it was in a real build — the cross-compiled ELF the bench measures — and was caught
by the pre-commit code-review gate reading that ELF's disassembly, before any machine ran it. **Entry
15 is the same kind**: in the cross-compiled blobs, every row green, found by a review reading the
object — and then given a surface that RUNS it, an interrupt taken between two instructions. **Entries
16 and 17 are "avoided" shapes too**: each was in a tree whose every differential was green, each was
found by a review probing the built blob, and neither had yet cost a machine anything.

### 1. Endianness tax — byte-shuffle accessors on a big-endian target

The image is a flat byte array indexed by Ghidra address; multi-byte fields go through `be16`/`be32`/
`wr16`/`wr32` (`tools/recreate_kit/include/machine.h`) to preserve the 68000's big-endian order. On the **little-endian
host** (`.so`) those must assemble each word byte-by-byte. But the **68000 target is itself
big-endian**, so there the same helpers are just aligned `move.w`/`move.l` — yet a naive
byte-by-byte definition still compiles to an `lsl #8` shuffle on *every* field access in *every*
draw/blit routine.

- **Symptom:** uniform ~4× slowdown — menu *and* race, independent of any one function.
- **Diagnosis:** `m68k-elf-objdump -d game.elf | grep -c 'lsl.*#8'` — hundreds of shift chains =
  every access is shuffling bytes.
- **Fix:** `#if __BYTE_ORDER__ == __ORDER_BIG_ENDIAN__` → native `*(uint32_t*)ptr`; keep the byte
  assembly on the little-endian host. Harness untouched, PRG ~40% smaller, shuffle gone. (These
  accesses are all even-aligned — the original ran on a 68000, which faults on misalignment.)

### 2. Missing hardware timing — unpaced Vsync loops

The original paces animation loops to the 50 Hz vblank with `Vsync` (XBIOS `$25`). The oracle models
`Vsync` as a no-op with no image effect, so the readable reconstruction often *omits it entirely* —
correct for the diff, wrong on-target.

- **Symptom (two faces of one cause):** the animation is a blur, **and** interrupt-driven work
  (e.g. the 50 Hz VBL sound driver) audibly stutters/"sticks" — the unpaced loop hammers the CPU and
  starves the interrupt.
- **Diagnosis:** find the loop's origin in the disassembly and look for `trap #14` with `#$25`
  pushed (`grep '#\$25' dis` near the `dbf`). If the C loop has no matching pacing call, that's it.
- **Fix:** add a `g_vsync` seam (no-op in harness, real `Vsync()` in the PRG) and call it the same
  number of times per iteration the original does.

### 3. Trap/ABI glue bugs — invisible to the harness

The `game_os.s` trap wrappers are pure PRG code; the oracle never runs them (it services traps
directly). So a wrapper that mishandles the calling convention has **no test coverage at all**.

- **Real example:** `Crawio(short w)` read its argument with `move.w 4(%sp)`. The SysV m68k ABI
  passes `short` in a 4-byte slot, so on the big-endian stack the value is the **low** word at
  `6(%sp)`; `4(%sp)` is the high word (`0x0000`). `Crawio(0)` *writes* a NUL and returns 0, so every
  console poll silently did nothing — killing F-key leg-select and in-race ESC.
- **Symptom:** a whole input/OS feature is inert (no crash, no hang — it just does nothing).
- **Diagnosis:** disassemble the call site (`pea ff` pushes a *longword*) next to the wrapper; check
  which half of the 4-byte slot the wrapper reads. Compare against a wrapper that works
  (`Fcreate`/`Fopen` read the full longword then use `move.w %d0`).
- **Fix:** read the longword and use its low word, matching the working wrappers.

**The register half of the same class, and it is the one that bombs.** GCC's m68k SysV ABI treats
`%d2-%d7`/`%a2-%a6` as callee-saved and caches live values in them across a call to a wrapper; TOS
preserves only `%d3-%d7`/`%a3-%a6`. So **`%d2`/`%a2` are exactly the pair the compiler expects to
survive and TOS may destroy**, and every wrapper must `movem.l %d2/%a2,-(%sp)` around its `trap`.

- **Real example:** BuggyBoy's `remaster/render/atari/os.s` shipped a three-bombs-on-the-STE crash —
  TOS's `Ikbdws` returned `phystop-1` in `%d2` while GCC cached a pointer there
  (`projects/buggyboy/recreate/README.md`, "On-target register rule").
- **Symptom:** hardware-only. One live variable in the *caller* is corrupted, so the fault surfaces
  far from the wrapper and never in emulation, because a given TOS build may leave a benign value in
  the pair. The oracle cannot see the class at all: it services traps in-process and clobbers
  nothing.
- **Diagnosis:** read every routine in the `.s` that contains a `trap` and check for both halves of
  the `movem` pair. Note the argument offsets move with it (+12 rather than +4 for the first arg).
- **Fix, and the surface that keeps it fixed:** save the pair — and add a **source scan to the
  build** that fails when a routine containing a `trap` does not, since nothing else in a project
  can see it. `tools/assert_trap_registers.sh` is that scan, game-agnostic: it walks each routine
  from its label to the NEXT label (not to its first `rts`, which would leave everything past a
  guard clause unread), flags one that traps *and returns* without both halves of the pair, asserts
  the COUNT of wrappers it evaluated so a rotted pattern reds rather than passing vacuously, and
  proves on every run that it can fail by re-running the same program over the source with the save
  halves stripped and again with the restore halves stripped.
- **The class is workspace-wide; the gate currently guards ONE project.** Wonder Boy's
  `atari/build.sh` calls it with its own wrapper count. Joust and BuggyBoy do not call it — those are
  their projects and wiring it in is their commit — but all four sibling `os.s` files were run
  through it by hand on 2026-08-24 and parse clean: `joust_os.s` 19 returning wrappers,
  `buggyboy/recreate/render/atari/os.s` 8, `game_os.s` 15, `remaster/render/atari/os.s` 17, every one
  of them saving the pair. Queued in `projects/wonderboy/recreate/STATUS.md` §7.

### 4. Compiler-vs-asm codegen — call-heavy inner loops

The readable cores lean on `memcpy`/`memset` and small helpers. GCC does **not** always inline a
fixed-size copy: a per-cell `memcpy` in a fill/blit loop becomes a `jsr` with three stack pushes
*per cell*. The original did it as an inline `move.l` loop.

- **Real example:** `screen_fill_span` did `memcpy(dst, pattern, 8)` per 8-byte cell — a full-screen
  clear = ~1900 `jsr memcpy` calls, every frame. `draw_leg_results` clears the screen each
  leg-select frame, so the menu's frame rate tanked and arrow-key auto-repeat felt sluggish.
- **Symptom:** one screen/mode is disproportionately slow (here: the menu, not the race).
- **Diagnosis:** `objdump -d` the hot function; a `jsr <memcpy>` inside a tight loop is the tell.
- **Fix:** copy the fixed-size cell inline (e.g. two `wr32(dst, be32(pattern))` — native `move.l`
  on-target, byte-order-safe on the host). Keep it expressed through the `machine.h` accessors so
  the diff stays byte-identical.

### 5. Off-image OS services the game *relies on for output* — dropped as no-ops

The oracle models an OS call that has no image effect as a no-op, and the reconstruction faithfully
drops it. That is correct for calls whose effect really is irrelevant (a `Vsync`, a palette load the
test checks elsewhere) — but wrong when the call **is** the feature. The trap taxonomy above is about
*timing/codegen/ABI*; this one is about a whole **behaviour** that never gets reconstructed because
the harness can't see it. If it produces no image bytes, the differential test passes whether the
call is there or not — so it silently isn't.

- **Real example:** the leg-start **countdown beeps**. BuggyBoy plays "3-2-1-go" not through its own
  VBL music driver (`REFRESH`) but by handing `stop_music` (@`0x12ec4`) an XBIOS **`Dosound`** command
  list (`0x18bba`/`0x18bca`) each of the four race-start settle frames; TOS's per-VBL `Dosound`
  engine steps the list and drives the YM2149 **hardware envelope** (reg 8=`0x10`, reg 13 shape). All
  of it is off-image: `Dosound` writes the chip, not RAM. So the differential harness verified
  `stop_music` *without* its `Dosound`, `game_main` reconstructed the four `stop_music` calls with no
  list, and — separately — the VBL install replaced TOS's `_vblqueue` with just our handler, dropping
  the routine that *steps* `Dosound`. Three independent "no image effect" omissions, one silent
  feature. Engine/effects still worked (those go through the reconstructed `REFRESH`), so only the
  `Dosound`-based sounds vanished.
- **Symptom:** a specific sound (or other pure-hardware output) is missing on-target while everything
  routed through reconstructed code works. Nothing in the diff is wrong.
- **Diagnosis:** capture the *original* PRG's hardware trace and diff it against ours at the same
  moment (`hatari --trace psg_write --trace-file`). A register the original writes and we never do
  (here reg 13, the envelope shape) localises the missing service. Then find the data it consumes
  (the `Dosound` lists are const bytes in the image: `07 fe 08 10 … 0d 0e … ff`) and the trap that
  feeds it.
- **Fix (PRG-only, harness stays byte-identical):** add the real trap wrapper (`Dosound` = XBIOS 32),
  **preserve** the TOS `_vblqueue` entries the original keeps (so TOS's stepper runs), and issue the
  call where the original does. The reconstructed core keeps its no-op model; the PRG supplies the
  real call next to it — the seam pattern, applied to an *action* rather than a value.
- **Working rule:** when reading a reconstructed function, treat every dropped/no-op OS call as a
  question — *"is this call's only effect off-image, or is the off-image effect the point?"* A
  `Dosound`, a `Cconout`, an `Ikbdws`, a palette poke to an unchecked register: each may be carrying
  behaviour the test is blind to.

### 6. Codegen again — an addressing mode whose semantics the compiler and the 68000 disagree on

Class 4 is about code that is *slow*. This one is about code that is **wrong**, emitted from C that
reads correctly, in the one place the harness can never look: a loop over hardware registers.

- **Real example (Joust).** A VBL handler loaded the 16 shifter colour registers with
  `for (i = 0; i < 16; i++) pen[i] = be16(table + 2*i);`, `pen` being a `volatile uint16_t *` at
  `$ffff8240`. GCC folded it to one instruction — `move.w (%a0)+,(%a0,%d0.l)`, with `%d0` pre-biased
  by `$ffff8240 - table`. On the 68000 a `MOVE`'s **destination** effective address is computed
  *after* the source operand's postincrement, so every pen landed one register high and the
  sixteenth write went to `$ffff8260` — the **resolution** register — carrying pen 15's `0x0777`.
- **Symptom:** the machine hangs, and *which* machine matters — TOS 1.04 died on the spot, EmuTOS
  absorbed it. Nothing in the diff is wrong, and the C is not wrong either.
- **Diagnosis:** `objdump -d` the handler and look for one instruction using the **same address
  register** in a postincrement source and an indexed destination. It is the shape, not the target,
  that is suspect.
- **Fix:** don't write hardware registers through a walked pointer at all. Where TOS has a
  variable for the job, use it: one longword into `_colorptr` (`0x45a`) *is* a palette load, done by
  TOS's own VBL — which is all XBIOS `Setpalette` does, and it is legal from an interrupt where the
  trap is not. Where there is no such variable, **hide the pointer from the optimiser**: passing it
  through an empty `asm` constraint (`static void *opaque(void *p) { __asm__("" : "+a"(p)); return p; }`)
  stops the fold. **`volatile` does NOT** — the fold is a choice of *addressing mode*, and GCC still
  emits exactly the one store the source asked for.
- **It is a rule, not an anecdote:** three independent sightings in this workspace — Joust's palette
  loop, a ledger publish measured in `projects/blackice/spike/REPORT.md`, and BLACK ICE meeting it again on a
  different palette copy (`projects/blackice/atari/README.md`, "Faults found on the way"). Assume any
  compiler-visible copy between two fixed addresses can become this instruction.
- **Fourth sighting, and which side is wrong (TOS 1.02 recreate, PB2).** A 30-byte copy of an argument block into a
  fixed RAM address, `volatile int8_t *copy = (int8_t *)0x2a50; do { *copy++ = *block++; } while (--left);`, compiled
  (`m68k-elf-gcc` 16.1.0, plain `-O2`, three lines reproduce it) to `move.l #$2a50,d0 / sub.l a0,d0 / 1: move.b
  (a0)+,0(a0,d0.l)`. GCC's RTL means the ORIGINAL A0 in the destination (GCC Internals, "Embedded Side-Effects on
  Addresses"); the 68000 — and Musashi (`m68k_op_move_8_ix_pi`) — use the incremented one. So it is a GCC m68k
  code-generation bug, not an emulator quirk, and the differential caught it only because a row ran the copy (229 rows
  red). A copy between two pointer *variables* (`move.b (a0)+,(a1)+`) is not affected.
- **Make it a standing surface, not a review habit:** `projects/tos102us/recreate/test/test_gcc_move_hazard.py` objdumps
  every target product and refuses any MOVE whose `(An)+` / `-(An)` source register reappears in its memory
  destination's address (base or index), exempting only a destination with its own side effect on that register (the
  hand-written `move.l (a1)+,(a1)+` idiom, which GCC never emits). It compiles the reduction itself to prove the scan
  still names it. The scan sees code no row runs; the rows only see what they execute.
- **Working rule:** **run the smoke tests on more than one TOS ROM.** It costs one environment
  variable and it is what turned this from "works here" into a located bug. EmuTOS is forgiving in
  ways real TOS is not; the two disagreeing is a finding, and the two agreeing byte-for-byte (as the
  Joust framebuffers now do) is a much stronger green than either alone.

### 7. The exits the reconstruction reports but its caller drops

The original leaves a routine by a `jmp` that abandons the stack, or by a `Pterm` that ends the
process. Neither has a post-state to diff, so the reconstruction returns a RESULT CODE instead —
and its caller ignores it, faithfully, because in the original the routine that took such a path
never came back and the next line was never reached. The differential is perfectly happy. On target
the game then cannot be quit or restarted at all, and the loop simply carries on.

- **Real example (Joust).** `poll_quit_key` returns `INPUT_QUIT` after running the verified
  `quit_to_desktop`, and `INPUT_RESTART` for the R key; `check_highscore` returns
  `CHECK_HIGHSCORE_RESTART`. `start()` drops all three — twenty-one `jsr`s, no result tested, which
  is exactly what the original's `_start` does. Ctrl-C therefore saved the high score and kept
  playing.
- **Symptom:** a whole control-flow feature is inert on target, and there is nothing wrong with any
  reconstructed function.
- **Diagnosis:** grep the reconstruction for result codes whose enum names say "never returns"
  (`INPUT_QUIT`, `*_RESTART`, `TITLE_QUIT`), then look at who calls them. A caller that discards
  one is a feature the PRG owes.
- **Fix:** the shim finishes the exit from the only place it gets control — the OS seams the cores
  call, since the entry point never returns. WATCH the key rather than intercept it, so the verified
  tail still runs: Joust's shim notes Ctrl-C at the console seam, waits for `quit_to_desktop`'s own
  first trap to confirm the tail is running, and acts at the NEXT seam of any kind. Cost: the exit
  lands one frame later than the original's jump. A restart needs an actual unwind (`longjmp`) back
  to a `setjmp` in the shim, which then re-enters the verified entry point.
- **Two traps inside that fix, both measured:**
  * **hand the machine back on EVERY exit path.** Anything installed into TOS — KBDVBASE vectors,
    the `_vblqueue`, `conterm`, the screen base, the palette — outlives the process, and an IKBD
    handler still chaining interrogates out of freed memory halts the machine about a second after
    `Pterm`. It is invisible while the program runs, so **let the emulator run on past the exit and
    assert on what it reports** (`--run-vbls` plus the exit status) instead of stopping at the dump.
  * **a freestanding build has no `setjmp`.** Writing one is ten instructions, and two details are
    not optional: save the RETURN ADDRESS into the buffer rather than trusting the stack slot it sat
    in (that slot is dead the instant `setjmp` returns and every later call reuses it), and declare
    it `__attribute__((returns_twice))` or GCC compiles away the second return.
- **Working rule:** the reconstruction's honesty about not returning becomes the PRG's bug list.
  Every result code a caller drops is a feature the shim owes, and the shim's version of it is
  necessarily *later* than the original's — say where, and by how much.

### 8. Memory-equal is not display-equal — the video base register's missing low byte

Every comparison a differential harness makes is against MEMORY. The user looks at a SCREEN, and on
this hardware one register sits between them. It is the most complete blind spot in the method: a
byte-identical framebuffer, a byte-identical palette, and a wrong picture.

- **The mechanism.** An STF's video base register has no low byte — `$ffff8201`/`$ffff8203` hold bits
  23-16 and 15-8, and there is no `$ffff820d` (that is the STE's). An address handed to `Setscreen`
  that is not 256-byte aligned is TRUNCATED, and the shifter displays from up to 255 bytes below
  where the program draws. ST low-res interleaves plane0..plane3 word by word, so the remainder
  mod 8 decides the symptom: a multiple of 8 slides the picture by whole 4-plane cells, anything
  else PERMUTES THE BITPLANES — shapes intact, colours systematically remapped.
- **Symptom:** a user says "the planes/colours are shifted" while every check you own is green.
- **Why section alignment does not fix it:** GEMDOS loads a `.PRG` at whatever the TPA gives, and
  that is not 256-aligned (measured for one game: `0x12596` under TOS 1.04, `0x1b018` under EmuTOS),
  so alignment *inside* the image says nothing about the absolute address. An
  `__attribute__((aligned(256)))` on the buffer is not ignored — it does align the buffer within its
  section, and it is simply **irrelevant**, because the section's own base is unaligned at run time.
  Do not go looking for a linker script to blame: if yours uses `SUBALIGN(1)` in `.bss` so that BSS
  abuts text+data (which GEMDOS requires), that is doing a different and necessary job, and removing
  it will break the load without fixing anything here.
- **...but `SUBALIGN(1)` has a fault of its own, and `-ffunction-sections`/`--gc-sections` sets it
  off.** Packing `.bss` at BYTE granularity does not just abut it to text+data — it strips the word
  alignment the 68000 requires of every `move.w`/`move.l`, so a longword datum lands on an ODD
  address whenever the object before it has odd size, and the program dies at its first store to it
  with an **Address Error**. Nothing in the C defends against it: `SUBALIGN` overrides a variable's
  own `__attribute__((aligned))`. A tree can be even by luck for years and then fault because an
  unrelated edit moved `.bss` by one byte — and adopting `--gc-sections` re-rolls that dice EVERY
  build, since collecting an unreferenced datum reshuffles `.bss` on the linker's reachability walk.
  `SUBALIGN(2)` keeps the abutment (the dot is already aligned when `.bss` opens) and costs at most
  one padding byte per object. Two more things to expect from that flag pair, both measured on
  m68k-elf binutils: this `ld` DOES drop the relocations of the sections it discards, so
  `--emit-relocs` leaves nothing stale for a `.PRG` wrapper to trip over — but the fixup count
  **RISES**, because a reference between two functions that shared one `.text`, where the assembler
  resolved it with no relocation at all, becomes an absolute 32-bit reference once the two are in
  different sections. Worked example: `projects/wonderboy/recreate/STATUS.md`, "## Performance",
  2026-08-26.
- **Fix:** reserve slack and round the buffer's base up at RUN TIME, then hand that to `Setscreen`.
- **Assert it every boot, in two instructions:** `Setscreen`, a `Vsync` (TOS applies it from its own
  VBL), then `Physbase()` — and compare the read-back with what you passed. They are equal only if
  the address was aligned.
- **And witness the rendered picture at least once.** Hatari's debugger `screenshot <file>` drives
  the emulator's real video path, so a PNG of your run and one of the original at the same frame
  anchor is a display-level comparison. Control it by deliberately misaligning the screen: every
  memory check must still pass and the picture must not.
- **A PNG comparison is a comparison of the ENCODER'S CHOICES as well as the pixels, and three
  Hatari settings decide whether it can succeed at all.** An earlier revision of this section
  justified a byte comparison by an argument about the two runs sharing one encoder; Wonder Boy's M5
  refuted it and measured all three of the reasons:
  * **`--frameskips 0`.** Under `--fast-forward` Hatari still emulates every frame but does not
    RENDER every frame, and `screenshot` grabs the last *rendered* surface — so without this a
    capture returns whichever frame happened to be drawn, and no two runs agree.
  * **`--drive-led off`, not just `--statusbar off`.** With the statusbar hidden Hatari draws a small
    activity LED **in the top-right border**, i.e. inside the photographed area. If one side touches
    a disk and the other does not, the picture differs by a coloured rectangle that is emulator
    chrome — and worse, the extra colours push Hatari's PNG writer from a palette image (colour type
    3) to a truecolour one (type 2), so the two files can never match byte for byte whatever the
    pixels do. **A colour-type difference in the IHDR is the tell**: it means the comparison was
    never about the game.
  * **Stop-then-shoot.** The display surface is built scanline by scanline, so a capture taken where
    an anchor happens to fire mixes that frame with the one before. Break at the anchor, then arm
    `b VBL > VBL :once` (Hatari substitutes the expression's current value on the right, so this
    reads "the next vblank") and photograph from *that* breakpoint's action file.
  With all three, measure rather than assume: run each side twice and diff the pictures per anchor.
  Assert only on the anchors that come back byte-identical on both sides — the rest are noise, and a
  green over them means nothing.
- **A PALETTE-MODE PNG CARRIES THE PALETTE, so the rendered picture reads pens no pixel uses.** This
  is the other half of the colour-type tell above and it is worth knowing for its own sake: a
  colour-type-3 PNG's `PLTE` chunk is literally the shifter's sixteen colour registers — verified
  byte for byte ($000 → `(0,0,0)`, $777 → `(238,238,238)`). A truecolour (type 2) image encodes only
  the pixels that are drawn and carries no such table. So the same fault — one corrupted pen — is
  invisible to a truecolour capture and visible to a palette one, and **removing the LED makes the
  rendered surface strictly more sensitive rather than merely cleaner.** Measured in Joust: its
  palette negative control classified the rendered picture as a surface the fault must NOT move, on
  a measurement taken while the LED was inflating the picture to truecolour; with `--drive-led off`
  that classification is simply wrong and the control now (correctly) requires the picture to move.
  If your project has a control that says a palette fault leaves the picture alone, check the IHDR
  colour type before believing it.
- **DO NOT ASSUME THE THREE SETTINGS EXPLAIN EVERY IRREPRODUCIBLE ANCHOR — measure the residue.**
  Measured across the two projects, two boots of the shipped side each: Wonder Boy is byte-identical
  at all four of its anchors. Joust, with the settings applied, is byte-identical at three of six —
  the LED came out of frames 1 and 115 (IHDR colour type 2 → 3, 5697 → 3270 bytes), and the deeper
  anchors 150/180/210 still disagree between two boots, as at least one of them did before. So the
  recipe accounts for the CHROME and not for the deep-anchor variance, whose cause is unmeasured and
  is registered as a blocker at Joust's own surfaces rather than explained here. Two runs cannot rank
  two configurations against a quantity that is itself nondeterministic, and the temptation this
  paragraph replaced was to close the gap with a one-line causal claim — that the two projects'
  different anchor counts were a property of the games rather than of the settings — which nobody
  had measured and which the measurement above partly contradicts.

### 9. `Super(0)` / `Super(ssp)` is not a balanced pair — TOS returns on the USP it froze

**The bug.** The standard supervisor wrapper is `ssp = Super(0); …; Super(ssp);` and every project in
this workspace ships it, commented "balanced pairs only". It is not a pair. **TOS returns to user
mode on the USP as it stood when `Super(0)` ran, and does not reload USP from the supervisor stack.**
So the unwind is correct only while the compiler leaves `%sp` at the same depth at BOTH call sites —
and m68k GCC defers and combines argument pops, so it very often does not.

**How it presents, which is the worst part.** Wonder Boy hit this the moment a title-screen load was
added ahead of the `Super(0)`: the two depths diverged by twelve bytes (`USP $3f7f52` against
`ISP $3f7f5e`), the `rts` after the second `Super` popped stale stack, and the program died at
`$26520020`. **After a clean teardown, with every read-back green and every record written.** The
crash is in the epilogue, so all the evidence a mode collects says the run succeeded. An earlier
build had measured `USP == ISP` and read that as correctness; it was the compiler's stack schedule.

**The fix**, one instruction: plant the USP yourself immediately before the trap that leaves
supervisor mode — `move.l %a0,%usp` with the SSP-to-be in `%a0` — so the value TOS returns on is the
one you chose rather than the one it happened to freeze. Wonder Boy's is `wb_leave_supervisor` in
`projects/wonderboy/recreate/atari/wonderboy_os.s`.

**WHO ELSE IS EXPOSED.** Any project using the plain wrapper. `projects/joust/recreate/atari/joust_os.s`
ships the byte-identical `Super` and `joust_main.c` leaves supervisor mode at five sites; Joust is
recorded as closed and hardware-confirmed, which means it is *currently* lucky rather than *correct*
— one inserted statement between its `Super(0)` and its `Super(ssp)` reproduces this. Not fixed there
by the phase that found it, and registered as such.

**The general rule this is an instance of.** *A wrapper whose correctness depends on where the
compiler left the stack is not correct.* Anything that captures machine state at one point and
restores it at another — supervisor mode, an interrupt mask, a vector — should restore from a value
it OWNS, not from one the ABI happens to preserve. And a teardown defect is invisible to every
surface that samples state before teardown, so the surface that catches this class is the exit status
and the machine-health scan of the merged stream, not the record the program writes.

### 10. An entry register seeded from a dump — find its PRODUCER instead

**Not hit — caught in review.** Wonder Boy's own-entry build was designed with the producer already
found, so no build ever shipped the seed this entry warns about. What makes it worth writing down is
that the seed would have been INVISIBLE: the number is correct either way, so every surface stays
green whether it was produced or copied, and nothing in a passing run would ever have raised the
question.

**The bug shape.** A reconstruction that is `jmp`ed into inherits registers, and a port with no
registers has to get them from somewhere. Wonder Boy's frame loop takes one: `sprite_draw_pass`'
`unwind` (a5). Every frame build seeded it from `ORIGREGS.txt` — the ORIGINAL's a5, measured off the
emulator at the boot's last instruction — which is exactly right while the build is a DIFFERENTIAL
against that boot. **The moment a build claims to boot itself, that seed is the whole claim leaning
on the measurement it exists to retire**, and nothing in a green run says so: the number is correct,
so every surface stays green whether it was produced or copied.

**The method, and it is three cheap steps.**

1. **Census the writers.** Grep the disassembly for every instruction whose destination is that
   register (`,a5` at full width, `lea`/`movea`/`movem` alike) and intersect with what the entry path
   reaches. Wonder Boy's hinge has exactly one: `lea $21e90.l,a5` inside `bg_build_buffer`.
2. **Check the ARM is taken, and say what forces it.** That `lea` sits behind a `tst.w` on a flag the
   caller sets from `cmpa.l #<tile bank>,a6` — so the value is produced only when the shipped bank is
   the one handed in. A row that asserts a6 is what makes the a5 row mean anything.
3. **Ask the ORACLE.** A differential harness that hands back the oracle's exit register file
   (`emu.run`'s `REPORTED_REGS`) can be asked directly: run the entry routine's whole range from the
   program image and assert the register at the transfer. Wonder Boy's is `$21e90` on all three arms
   — which is the `lea`'s own operand, and a named constant the port already had for other reasons.

**What that buys.** The build compiles the CONSTANT ITS OWN CODE NAMES, and the dump becomes a
WITNESS — cross-checked when one happens to be present, and explicitly not consulted when it is not.
The row says which it did, rather than skipping silently.

**And say what the register is worth.** Wonder Boy's a5 is never dereferenced by the frame loop — it
is decremented by off-screen sprites and read by nothing — so no observable byte depends on its
value. That is worth measuring and writing down: it converts "we must get this exactly right" into
"we carry it because the original carries it", which is a different maintenance obligation. The
opposite answer (a register the port really does spend) is the one that makes step 3 load-bearing.

**The general rule.** *Any constant a port takes from a measurement is a claim about the original
that nothing re-checks.* Find the instruction that produces it, name that instruction's operand, and
keep the measurement as a cross-check. If it genuinely cannot be produced — a value the machine
supplies rather than the program — say so where the seed is, and name the surface that would notice
if it drifted.

### 11. A live interrupt handler reading state whose PROTOCOL lives below a declared seam

**Hit on iron.** Wonder Boy's play floppy booted a 4 MB STE to the desktop — no title screen, no
bombs, no diagnosis — with every emulated surface green. `projects/wonderboy/recreate/STATUS.md`
batch 44 phase H has the trace and the fix.

**The bug shape, and it is a seam's second obligation.** Declaring a boundary (§"The seam pattern")
prices what the substituted code RETURNS. It does not price what that code did to shared state on the
way. Wonder Boy's boot chain is cut above `disk_load_file`, so the WD1772 driver is excluded — but
two instructions inside that driver are a protocol with the rest of the program: `floppy_select_drive_a`
clears an idle countdown as a disk operation starts, and `floppy_unwind_return` arms it as one ends.
The countdown's OTHER end is the vertical-blank handler, which is on the reconstruction's side of the
cut and is **live on target**, and what it does when the countdown expires is drop the drive-select
lines on the sound chip. Substituting the driver dropped the protocol and left the handler running
against a GEMDOS read that had told it nothing: the fuse expired one vblank into the first sector,
the read timed out, the ROM's retry did not re-select, and the boot reported a disk error.

**Why every host surface was green, and this is the part worth internalising.** The protocol is
*clear, then arm*. The arm overwrites the clear, so a final-memory differential sees the same bytes
whether the clear happened or not — the disarm is a claim about WHEN, and a harness with no clock and
nothing running concurrently has no way to ask. The half that IS visible (the arm's value) can be
pinned differentially and tells you nothing about the half that bites.

**Why it was ROM-dependent, which is what kept it off the machine's own list of suspects.** It is a
race, and the ROM's driver decides it. Under Hatari it fails on EmuTOS and passes on TOS 1.04 — and
TOS 1.04 was the only ROM the floppy mode had ever been run on, because the ROM search picks whatever
image the tree happens to carry. The STE's 1.62 lost it too. One defect, three answers.

**How to find the class before it finds you.** For every routine inside a declared boundary, ask not
only what it returns but **what shared state it writes that something OUTSIDE the boundary reads** —
and read the excluded code far enough to answer. A `clr`/`move` pair on a global at the entry and the
common exit of an excluded subsystem is the signature. Interrupt handlers are where it bites, because
they are the one part of a reconstruction that keeps running while a substituted call is in flight.

**The pin shape, and it is two things.** First, a **trace-window row**: assert off the emulator's
ordered trace that the reconstruction makes no write to the shared hardware while the operation is
open. Wonder Boy's walks the GEMDOS and FDC traces as one stream and forbids a program-side write to
the drive-select register while a file is open or a sector is in flight — and it takes the union of
two windows on purpose, because the hardware-level one (sector in flight) is itself a race that a
reverted build wins about half the time, while the seam-level one (`Fopen`..`Fclose`) is deterministic
and is exactly the span the code holds the state across. Second, **a ROM the passes were not running**:
the combination that reproduced had never been exercised, so the mode now boots the same disk on two
ROMs and refuses if they turn out to be the same one. A pin that cannot fail on the machine that
failed is not a pin.

### 12. A gate crossed by a poke is a gate whose input path never ran

**Hit on iron, on the same machine as 11 and one run later.** Wonder Boy's play floppy now booted the
user's 4 MB STE to the title screen, and **fire did not pass the title gate** with the stick confirmed
in port 1. `projects/wonderboy/recreate/STATUS.md`'s batch 44 phase H addendum has the record.

**The defect itself is 11's other half** — a write to a device register that a substituted boot slice
did not reproduce, invisible to a host differential for the same reason 11's was — and if that were
all, it would belong there. What earns it its own entry is why nothing *emulated* found it either:
the harness had been satisfying the very wait the defect broke, by injection, for three phases.

**The bug shape.** The reconstruction reproduced the boot's *continuation* (`$e4e6`: video mode,
palette, screens, vectors) and not the eight-byte link in front of it. That link, `init_ikbd`
(`$e48c`), is `bsr` to a routine that writes one byte to the IKBD's ACIA — command `$12`, *disable
mouse* — and `bra` on. One command, in the whole 41 KB binary, in a routine whose entire body is a
transmitter poll and a store. It is the easiest thing in a boot to read past: it configures a
peripheral, returns nothing, writes no image byte, and every differential in the project is green
without it.

**Why it was fatal rather than cosmetic, and this is the transferable half.** A device left in its
default mode does not merely behave differently — *it can route your input somewhere you are not
looking*. On a real ST, joystick 1's fire line and the mouse's right button are the same wire, and
while the mouse is enabled the 6301 reports a press as a **mouse packet** rather than as the joystick
report the game polls. So the game's own fire byte never changed. The failure presented as "the
joystick does not work", and the joystick was working: the machine's record showed 35 IKBD bytes
delivered through the reconstruction's own ACIA interrupt, none of them a joystick report.

**Why every emulated pass was green, and this is the lesson the entry is named for.** Headless
checks cannot press a button, so they answer
input waits by writing the awaited byte at the wait's own PC — a legitimate technique, used on both
sides of the differential, and it makes the gate observable while leaving **everything upstream of
the byte unexecuted**: the controller's mode, the device's report format, the handler's decode. The
project had said so in its own README for three phases ("the joystick arms have never executed under
any headless check") and had classified that as a coverage gap in the *handler* rather than as a hole
that could hide a defect in the *boot*.

**How to find the class before it finds you.** When you cut a boot into slices, **enumerate the
writes to device registers that no slice reproduces** — not the calls, the writes. A one-instruction
store to a peripheral is a configuration decision with no return value, so nothing downstream in a
host differential can miss it. Then, separately: list every wait your harness satisfies by injection,
and write down what that injection *skips*. That list is the part of the machine your suite has never
run.

**How the poke gets in, and why it must be fired ON the read.** Two mechanical facts, both
measured on Hatari 2.6.1, decide the shape of every headless input injection. First, **`--cmd-fifo`
has no joystick event at all**: `hatari-event` accepts mouse buttons and keys and nothing else, and a
key bound to the keyboard-as-joystick emulation (`--joy1 keys`) is *swallowed* headless — it stops
reaching the ST keyboard and the emulated stick never moves either. So the stick cannot be pressed
from outside the emulator at all, and poking the byte the game's own handler files is not laziness;
it is the only door, which is precisely why the class above exists. Second, **poke on the gate's own
read, not on a timer.** Zynaps' PREPARE-FOR-COMBAT loop re-sends IKBD `$16` (interrogate joystick)
every pass, and the real replies clear the same byte a few thousand cycles later: a timed write
opened the gate in *one run out of three* and left the other two sitting on the gate. A breakpoint on
the `tst.b` that reads the byte, with an action file that writes it and continues, removes the race
entirely — and it must not be `:once` when the same gate guards every respawn. Third, and it costs
one more line in that same action file: **make the breakpoint report that it fired**, with a
`savebin` of one byte to a host path. The gate crossing then becomes an *observable moment* the
driver can wait on, instead of a delay it has to guess — which matters because the screen either
side of such a gate is often the same picture (Zynaps' "PREPARE FOR COMBAT" and the level behind it
are both the status panel in 32 colours), so no check on the capture can tell you whether the wait
was long enough. Measured: with fixed delays the same capture was the level on one medium and the
gate screen on another, ten seconds apart.

**The pin shape, and its honest limit.** Two surfaces, because neither is sufficient. A **record
field** carrying the send's own verdict (did the transmitter go ready, or did the bounded wait spin
out) says what the program believed; a **trace row** over the emulator's I/O-write log says the byte
reached the register — exactly once, from a pc below the ROM (the ROM sends commands of its own), and
before the program drew anything. Prove both red, and note that they fail *differently*: suppressing
the send reddens the field, while claiming the send without making it leaves the field green and
reddens the trace row. **What neither can do is exercise the input path**, because the emulator can
only take real joystick events from its host's window. That stays a runbook step — a build, a person
and a documented fire key — and saying so is more useful than a check that looks like coverage.

### 12b. `#include_next` from inside the shadow directory finds the shadow again

A partial shadow — a header that replaces some of a kit header's names and pulls the rest in with
`#include_next` — works for every file OUTSIDE the shadow directory and breaks for files inside it.

`#include_next "x.h"` resumes the search AFTER the directory the current file was found in. A
QUOTED include from a file that itself lives in `shim_include/` finds its sibling by the includer's
own directory rather than through the `-I` path, so the preprocessor has no search position to
resume from: it restarts at the head of the path, finds the shadow again, the guard suppresses it,
and the kit's header is never read at all. Every constant it defines is then undeclared.

- **Symptom:** a shadow that has worked for months breaks the moment a second file in the same
  directory includes it — dozens of "undeclared identifier" errors inside the shadow itself, naming
  constants the kit header owns.
- **Fix:** use the ANGLE form, `#include <x.h>`, from inside the shadow directory. That makes the
  shadow be found through `-I shim_include`, which is the position `#include_next` steps past.
- It is a hard compile error rather than a silent one, and it only bites files inside the shadow
  directory — but the error text points at the shadow's own body, which is the last place anyone
  looks for an include-path problem.

### 13. The port is byte-correct and three times too slow, and no surface sees it

Every other entry here is a WRONG BYTE somewhere. This one is not: the reconstruction computes
exactly what the original computes, the frame differential is zero bytes at every sampled frame, and
the game is unplayable anyway because it runs at a third of the speed. **Nothing in a differential
harness can see it** — the oracle has no clock, `make test` compares memory and store streams, and
on target a slower frame draws the same pixels because a frame-locked game reads no clock either.

- **Real example (Zynaps M2, measured 2026-09-01):** the shipped binary's frame loop takes 2 vertical
  blanks (496 of 542 frames, 25 fps) and 271,565 cycles; the reconstruction's took 5.73 and 815,488
  — **3.0x** — with the frame differential green throughout. After the shim-side sweep below it
  takes 5.66 and 768,961, which is 2.83x and the same release slot.
- **Symptom:** none, on any of the six surfaces below, until somebody plays it.
- **Diagnosis, and it is cheap.** Hatari prints `CPU=$pc, VBL=n, FrameCycles=m` on every debugger
  ENTRY, and a breakpoint whose action file is nothing but `cont` costs the emulated machine no
  cycles. So two repeating `:quiet` breakpoints — the frame loop's head and the buffer flip — turn
  either binary into a timeline of (work, wait) pairs on the emulated clock, with no profiler and no
  sampling. Point them at the SAME two places on both sides and the ratio is a finding.
  (`projects/zynaps/recreate/atari/profile.py`, modes `frames` / `original-frames`.)
- **THE NUMBER TO WATCH IS VBLANKS PER FRAME, NOT A FRAME RATE, and it is usually quantised.** A
  game that waits on a vblank-driven flag is released only when that handler clears it — every
  second vertical blank, in Zynaps' case — so a frame that overruns by one cycle costs a whole
  release slot and the cadence goes 2, 4, 6 with nothing in between. **A mean is a mixture, and a
  10% speedup usually buys nothing at all.** Judge a histogram; and before taking any lever, work
  out how many cycles the next bucket actually needs. Zynaps' was 175,000 of 815,000 — more than the
  shim's whole overhead and the compiler's best offer put together, so neither could move the MODE.
- **THAT ARITHMETIC IS A REASON NOT TO EXPECT A BUCKET, NOT A REASON NOT TO LOOK.** An earlier draft
  of this entry read it as ruling the shim and every compiler flag out at a stroke, and that was
  wrong twice over. Zynaps' shim share was taken later anyway — 45,959 cycles a frame, 5.6%, of
  which one compiler flag was 24,000 — and the two findings under it are the transferable part: a
  seam door was costing **205 cycles for a 24-cycle store**, and a fixed eight-iteration loop over a
  hardware register block was paying its address arithmetic eight times. Neither moved the mode; both
  moved the MIXTURE (the fast bucket went from 10 frames of 534 to 47 of 555), both made the binary
  smaller, and the second was 30 seconds of work. Measure the shim before you assume it is 5%, and
  measure it again after: "it is not the shim" is a conclusion with a date on it.
- **Where the cycles are is not where a C programmer expects.** Hatari's own CPU profiler over a
  fixed window, with symbols from the linked ELF on one side and from `names.txt` on the other,
  gives a per-routine ratio. Zynaps': the page-to-screen blit 2.19x, the masked sprite blitter
  2.59x, the column emitter 5.34x, the enemy mover 6.75x — and the whole cross-compilation shim,
  interrupt entries and hardware ledger included, **5.2%**. Bulk copies land near 2x because
  `move.l (a0)+,(a1)+ / cmp / bne` is 9 cycles a byte where a 12-register `movem.l` pair is 4.4; the
  4x-plus rows are per-entity loops where the original keeps state in registers and the
  reconstruction spells every read and write through the image accessors.
- **A CROSS-UNIT SEAM DOOR IS THE SHIM'S OWN 4x ROW, and it is invisible until you profile by
  symbol.** The kit's `hw_write8/16/32`, `hw_bset8/bclr8/and8`, `hw_read8` and `psg_port_write` are
  declared in kit headers and defined in the project's target file, so every call from a core is a
  cross-translation-unit call: the argument pushes, the address widened to its 24-bit bus form at run
  time, a chain of compares classifying the store for the on-target counters, and an `rts` — 205
  cycles measured, around a `move.l` that costs 24. Every call site passes a CONSTANT address, so
  ALL of that folds if the body is visible: define the kit's own names `static inline` in a header
  that SHADOWS the kit's (the seam pattern below), and what is left is the store and its counter.
  Three notes from doing it:
  - the shadow cannot `#include_next` the kit's header — those names are declared `extern` and C
    forbids a `static inline` definition of one — so the shadow REPLACES it, and the two halves then
    have nothing tying them together. Add a build gate that the shadow defines exactly the set the
    kit declares; the kit is shared, and a door added there for another project would otherwise
    leave this one compiling against a stale copy.
  - whatever the shadow includes lands in every core, because every core includes the kit header it
    shadows. Keep the project's own cross-unit header OUT of it, and check that with `gcc -MM` over
    the cores rather than by grepping their `#include` lines — a text grep cannot see a shim header
    arriving through a shadow, and will print green while it does.
  - if the shim counts its hardware stores (the on-target replacement for the kit's write ledger),
    those `counter++`s were in one file and are now at every call site. They are only interrupt-safe
    while each is a single read-modify-write instruction, so scan the linked disassembly for a plain
    `move` whose destination is a counter rather than trusting one reading of one object.
- **A FIXED-TRIP LOOP OVER A HARDWARE REGISTER BLOCK IS WORTH `-funroll-loops`, per file.** Zynaps'
  palette upload is eight longwords into `$ff8240`, entered twice a vertical blank; at `-O2` GCC
  keeps the loop, so each store re-derives its bus address and pays the compare and branch. Unrolled
  it becomes eight `move.l <image>,$ff824x` with the addresses as immediates — 2,573 cycles a call
  to 756, and closer to the `movem.l` the original uses. Apply it to the ONE file whose generated
  code you read, assert the file is still one the build compiles, and re-run the class-6 addressing
  scan: unrolling changes addressing modes, which is exactly what that scan is for.
- **Two profiler gotchas that make the report lie.** Symbols must be loaded (with `symbols autoload
  off` first) BEFORE `profile on`, which sizes the callsite buffer. And **profiling stops on every
  debugger entry** — so the window cannot count its own frames, and any breakpoint that drives the
  run (a fire-button poke, a state poll) will cut the window short without saying so. Count the
  window's frames from a call the report itself carries — one the program makes exactly once a frame
  — or a cycles-per-frame figure divided by the window's VBLANKS will be off by however much of the
  window the profiler was actually off for. Measured: 72 real frames in a window whose vblanks
  implied 500.
- **Fix:** there may not be a cheap one, and saying so with the arithmetic is the deliverable. What
  there IS is a surface: put the histogram in the program's own record and check it, so the gap
  stops being an impression and a REGRESSION reddens a run. Set the ceiling from what the tree
  measures today (not from the original, or the check is red on every run and nobody reads it), and
  prove it can go red with a deliberate busy-wait — **gated to the phase the check measures**, or an
  ungated one slows the boot so much the run never reaches a frame and the wrong check fails.
- **And do not scope the fix off the first row you find.** Sizing this gap is its own discipline, and
  three instruments each named a prize that was not there before it was written down: **Sizing the
  gap in class 13** below. When the answer turns out to be "the compiled C costs three times the
  routine it replaced", **The asm twin** after it is the method that collects it.

### 14. An odd-sized byte array at an odd stack offset — an address error the oracle completes

**Caught by the code-review gate in the built ELF, never run on iron.** TOS 1.02's `sh_envrn` and
`sh_find` (`projects/tos102us/recreate/src/aes/shell_find.c`) keep the ROM's frame whole in a local
array and reach its fields with `wr16`/`wr32`/`be16`/`be32` — which on target are native
`move.w`/`move.l` (class 1). Every Tier 3 row over them was green. On a 68000 every call would have
bombed.

**The bug shape.** A `uint8_t` array has alignment 1, so GCC is free to place it at an ODD stack
offset, and it does when the array's size is odd. The frame base came out at `sp+29` (envrn_search)
and `sp+37` (aes_sh_find), and the emitted code then made word and long accesses through it —
`move.w %d1,36(%a6)`, `move.l %a3,38(%a6)`, `move.l %d0,14(%a2)`. A word or long access at an odd
address is an ADDRESS ERROR on the 68000: three bombs, every time.

**How it slipped in, and it is the transferable half.** The arrays had been 46 and 22 bytes, and the
same compile put them at `sp+30` and `sp+38` — even by luck of the size, and nothing said so. A review
fix then grew each slot by ONE byte, to cover the caller's saved A6's top byte the ROM writes one past
the frame (an overrun bound moved one byte later). 47 and 23: both frames went odd, and the fix's own
`_Static_assert`s pinned slot == frame size, not alignment. **An even size was an invariant nobody had
written down, and a +1 removed it silently.**

**Why nothing saw it.** The host `.so` assembles every word byte by byte (class 1's little-endian
arm), so it has no alignment to get wrong. And Tier 3 runs the cross-compiled code in Musashi, which
the kit builds with `M68K_EMULATE_ADDRESS_ERROR` OFF (`tools/recreate_kit/oracle/musashi/m68kconf.h`,
the header's default) — so the odd access simply completes and the row reports the right answer, for
a build a real machine cannot run one instruction of.

- **Symptom (predicted, not observed):** three bombs on every `shel_envrn`, `shel_find` and
  `rsrc_load` call.
- **Diagnosis:** `m68k-elf-objdump -d` the linked ELF and read the `lea %sp@(n)` that forms the frame
  base: an odd `n` under a word or long access through that register is the bug. A scan of every
  sp-relative word/long access at an odd offset across the ELFs is a minute's work.
- **Fix:** declare the frame word-aligned — `uint16_t frame_local[(SLOT_BYTES + 1) / 2]` with a
  `_Static_assert(sizeof frame_local >= SLOT_BYTES)`, the precedent `src/vdi/text.c` and
  `src/vdi/workstation.c` already followed (`FRAME_LOCAL_WORDS` in `shell_find.c`). The bases became
  `sp+28` and `sp+36`. Odd-sized `uint8_t` locals that are only ever accessed by BYTE are harmless
  (two remain, `aes_merge_str` and `redirected_read_character`, and `fs_create.c`'s 11-byte
  `fcb_local`); what makes one a bug is the first word or long access through it.
- **The surface, and why it is not the Musashi flag.** Turning `M68K_EMULATE_ADDRESS_ERROR` on was
  measured and not taken, for two reasons. One `liboracle.so` serves every project, so the flag would
  change every project's CPU and cannot be scoped to one. And **the ROM itself makes an odd access in
  a verified case**: TOS 1.02's `vst_height` "chain on from 0 through the 24-bit bus" reads a font
  header out of the vector page and makes two odd accesses (the first at `$20027`, PC `$fce040`), so
  the flag reds a faithful row. Instead the shim COUNTS: its four 16/32-bit memory callbacks note
  every odd address, keep the first eight in order and the PC of the instruction that made the first
  (`osh_odd_accesses` / `osh_odd_address(i)` / `osh_odd_first_pc`, `emu.odd_accesses()`), and the CPU
  is unchanged for everyone. `rom_bench` REFUSES an m68k-build row that made an odd access, unless the
  ORIGINAL made the same number at the same addresses in the same order — exactly vst_height's case,
  which the build reproduces. RED-proved: with the
  `uint8_t` arrays restored, exactly the 10 shell rows red, each naming the address, the PC and the
  cause. `tools/recreate_kit/TRAP_MODEL.md`, "Odd word and long accesses — counted, not taken", has
  the mechanism. **Its honest limit:** only `rom_bench` consults the counter today — the `asm_twin`
  bench runs and Tier 1 do not, so the PRG projects have no such refusal yet.

### 15. A count an interrupt shares, made in a register — and a second read the compiler folds

**Caught by a review reading the cross-compiled object; every differential row was green, and always
would have been.** TOS 1.02's AES counts its fork queue (`$c906`), the queue's tail (`$c6b0`) and the
double-click countdown (`$c6ca`) at process level AND from its interrupts: the VDI's motion vector
queues a move (`forkq`), the button vector counts a click (`b_click`), the tick counts the click
delay down (`b_delay`). The ROM changes each with ONE instruction whose operand is the word in
memory — `subq.w #1,$c906`, `addq.w #1,$c6b0`, `sub.w d0,$c6ca` — and the 68000 takes an interrupt
only BETWEEN instructions, so neither side's change can be lost.

**The bug shape.** The obvious C, `wr16(at, be16(at) - 1)`, is the same function when no interrupt
arrives — which is all any differential runs — and the compiler is free to make it load / change a
register / store. `forker`'s count-out came out as `move.w cnt,d0` (kept for the loop's test) ...
seven instructions ... `subq.w #1,d0 / move.w d0,cnt`. An interrupt's `forkq` landing in that window
counts the queue up in memory and is then OVERWRITTEN by the store: the entry is in the ring and
never counted, and every later event is served one event late. Five counts were so in one slice;
`forkq`'s tail was worse than the ROM's own race (head and tail part for good).

**The companion: a second read the compiler folds.** The ROM tests the click count, runs fourteen
instructions, and reads it AGAIN to push it (`$fe5376`, `$fe53be`); it compares the buttons and reads
them again for the entry it queues. C that names the word twice with no call between is ONE read to
GCC, and the value the first read saw is used after an interrupt changed it — the ROM's
one-instruction window spread over a dozen instructions and across a branch.

**Why nothing saw it.** Tier 1 (the host `.so` against the ROM) and Tier 3 (the cross-compiled build
against the ROM, same case) both run a routine from its entry to its return with nothing between two
of its instructions. The C is correct as a function. This is the class the BuggyBoy `$ffff820a`
finding belongs to ("hardware READS the oracle returns 0 for are invisible to the whole
differential"): an input the harness never varies.

- **Symptom (predicted from the blob, then reproduced under the oracle):** an event stranded in the
  fork queue, everything after it one event late; a double click counted as two clicks.
- **Diagnosis:** `m68k-elf-objdump -d` the routine and read the instruction that STORES each word an
  interrupt also writes: a store of a register is the bug where the original has `addq`/`subq`/`sub`
  with a memory destination. The audit's denominator is the ORIGINAL's complete reference list of
  those words (a disassembly sweep of the whole OS range: 61 references of eleven words here), so a
  site in no reconstructed routine is named as such rather than missed.
- **Fix:** an idiom that is the instruction on target and the plain C off it
  (`projects/tos102us/recreate/include/m68k_idioms.h`: `add_word_in_memory`, `sub_word_in_memory` —
  one `add%.w %1,%0` with a `+m` operand — and `word_read_again`, its own `move.w`). "On target the
  instruction is the definition" is the same rule as class 6's.
- **The surface** (`projects/tos102us/recreate/test/test_aes_evfork_interrupted.py`), two halves:
  1. *An interrupt taken at every instruction boundary.* The routine is run once per boundary of its
     own body — on the ROM and on each cross-compiled blob — and at that boundary the instruction is
     replaced for one step by a `jsr` to a 30-byte trampoline that saves what an exception saves and
     calls the ROM's OWN interrupt glue. The rule is derived from the ROM alone: **the set of states
     ours can be left in == the set the ROM's routine is left in at its own boundaries** — none more
     (a count lost), none fewer (a word the ROM reads again, read once).
  2. *Which instruction changes the word.* Stepped with no interrupt, every change a routine's own
     instructions make to a shared word is read off the instruction that made it — counted in
     memory, or stored — and ours make the ROM's changes, of the ROM's kinds, in the ROM's order.
     This half holds a site whatever the compiler happened to choose and wherever the first half's
     cases can land an interrupt (two of the sites were memory-direct by GCC's own choice before the
     idiom, and nothing held them).
- **Its honest limits.** The sweep lays the interrupt whatever the IPL — a bench run is entered at
  IPL 7 — so a routine that MASKS (an `spl7` bracket) is not its to hold; nor a boundary inside a
  callee (each callee is its own case). And it found, and the port KEEPS, the original's own races:
  `forkq` is not interrupt-safe in TOS 1.02 either (an interrupt between its read of the tail and its
  count puts two entries in one slot). Matching the original includes matching its windows — record
  them as ROM findings, do not fix them.

### 16. A hand-`.S` entry that calls C on a stack the original sized

**Caught by a review that measured the path the author's check had not; every differential was
green.** TOS 1.02's AES runs its dispatcher on a private 640-byte stack (`savestate`'s `lea
$8c1a,sp`) and its three interrupt glues on private stacks of 92 and 96 bytes. The recreate ships
the switch and the glue as the original's bytes — and those bytes call C (`forker`, `idle`,
`b_click`, `forkq`). Byte-pinning the entry says nothing about the C it calls: GCC's frames are not
the original compiler's, and a stack the original sized for its own frames can be overrun by a build
whose every differential is green — the overrun lands in the globals below the stack (here: a tick
countdown, a chained vector, two parked stack pointers).

**The trap in the obvious check.** The first check MEASURED the depth of one run (a bare yield: 230
/ 240 bytes) and added an interrupt's need written by hand (66: an exception frame and a `movem`).
Both were understatements, found by measuring: with two fork functions queued the build went 264 /
274 deep, a press on a window's title 300 / 312, and the original's own Timer C handler goes 140
bytes down the INTERRUPTED stack (240 with an MFP interrupt nested on a vertical blank). A measured
depth is met by CASE CHOICE: a frame deepened by 300 bytes on a path the check did not run stayed
green.

**The surface.** READ the deepest path off the build's listing — every instruction of every function
reachable from the entry, its effect on SP followed down every branch, each callee added at its call
site, a call through a register resolved to the functions its caller names by value, and REFUSE what
cannot be followed, each shape by name (an unknown store to SP, two paths meeting at different
depths, recursion, a call through a pointer read out of memory that nobody declared, a trap whose
handler's frames are counted nowhere, a path that falls off a listed body). Hold the reading to runs
where a run can reach it (the deepest trap the listing predicts must be EXACTLY a run's). Refuse by
name. `projects/tos102us/recreate/test/aes_switch.py` (`StackReading`).

**The second trap: whose interrupt handlers?** The check then added what an interrupt needs,
MEASURED — from the ORIGINAL's handlers, entered from the machine's vectors: 240 bytes nested, 596
of 640, green. But a build that ships its own BIOS installs ITS entries, and each of those is the
original's register save PLUS a pushed image pointer, a `jsr` and a C body whose prologue saves
every callee-saved register again: 192 / 188 / 152 against 140 / 140 / 100 — 344 nested, **700 of
640**. Nothing differed: the bound was the build's, the need the original's, and a BIOS frame that
grew moved neither. The same holds below a trap (the original's VDI needs 130 bytes, the build's C
VDI 162). **Measure the interrupted stack with the entries THE BUILD installs** (`our_interrupt_needs`,
`our_loop_run(our_vdi=True)`), name what is still the original's under them, and where the bound
does not hold say so: a strict xfail carrying the numbers, and a risk entry in STATUS — not a
green check of a machine nobody ships. (Measuring it also ran the build's vertical blank over a
cursor redraw for the first time: the C kept a pointer in A6 across a RAM vector's `jsr`, the one
register the call's clobber list could not name, and the handler never returned — class 3, at a
vector, found only because the handler was run over the machine's real routine.)

**How both closed, and what to take from it.** A C fix of the handler was correct and cost more
than the code it replaced: what the original keeps on the stack round each call, C has to be made
to keep there too. For an interrupt handler that is the wrong trade twice — the frame lands on the
interrupted stack — so the three handlers ship as the original's own instructions, byte-pinned,
and the stack bound is the original's again (600 of 640, once every arm was measured: below). Two instruments are worth reusing:
**a staged routine that keeps NO register** (all ones in D0-D7/A0-A6; `test/isr.py`'s
`keeps_nothing`) run under the cross-compiled entry at every call of a RAM vector, compared with
the original's handler over the same machine — the host differential cannot stage it, having no
register file; and **an asm operand that is an OUTPUT in the register a clobber list cannot name**
(`"=a"` on a variable pinned to A6), which is how GCC is told a call loses it when a clobber makes
the compiler fail (measured there, and not what was shipped: the handlers went to the original's
instructions). **And measure EVERY arm of a handler, not the arms the first cases took**: the
first closure counted eight ticks none of which injected a key repeat — and the tick that injects
Alt + an arrow went through a thunk into C, 196 bytes for the original's 144, twelve past the
stack. The equality "ours needs what the original needs" was true of the arms measured and said of
the handler.

### 17. A code address the build hands the OS — installed by nobody

**Caught by a review scanning the blob for the original's addresses.** `gsx_setmb_aes` hands the VDI
the addresses of the AES's button and motion interrupt routines (`vex_butv` / `vex_motv`) BY VALUE.
The recreate shipped those routines as its own `.S` — pinned, differential-tested on both blobs, an
interrupt taken at every instruction boundary — and the C that installs them still pushed the
ORIGINAL's two addresses. Nothing in the built blob referenced the new entries. Every guarantee
proved of the replacement was proved of code the shipped path would never enter; on a rebuilt ROM
the vectors would point at whatever is linked at the old addresses.

**Why nothing saw it.** The host build MUST store the original's addresses to stay byte-exact
against the original's memory, so Tier 1 was right to be green; Tier 3 compared the same two
longwords and they were equal. The defect is an immediate's VALUE on target, in a place where the
"correct" value differs from the original's by nature.

- **Fix:** one spelling at the site that is the original's address off target and the build's own
  entry on it; at the measuring tier the slots that can hold such an address are RELOCATED (build's
  entry ↔ original's) and compared exactly — never dropped: a build that installed ANOTHER routine's
  entry maps back to the wrong address and differs.
- **The surfaces:** (1) scan the built blob for ANY longword that names an address inside a region a
  `.S` replaces (with the scan's own RED: a planted address found); (2) hold the original's sites
  that still name such an address, in routines not yet ported, as a LIST against the census of the
  original's code immediates — port one and forget to re-point it, and the list reds; (3) run the
  shipped path end to end once: over the machine the build's own installer left, the original's
  interrupt enters the build's routine and spends no cycle in the original's text.

## Sizing the gap in class 13 — the ways a cost instrument lies

Class 13 is about a gap no surface reports. *Sizing* it is a second problem, and Zynaps' five asm
waves are five readings of one port in which three different instruments each named a prize that was
not there and a fourth turned a busy host into a verdict. None of the four readings was sloppy: each
was a careful measurement, honestly taken, over the wrong span.
`projects/zynaps/recreate/src/asm/README.md` records them wave by wave; the positive method at the
foot of this section is what to run before any of them.

**1. A profiler row that contains a BUSY-WAIT measures the wait.** Hatari charges spin cycles to the
function they occur in, so the frame stage holding the frame's two synchronisation spins reported
**211,784 cycles a frame of "self"**, and a twin was commissioned against an imagined ~140,000-cycle
prize. Measured on the oracle instead — where the harness releases each wait on its first poll, so
what is counted is work — the original's same span costs 9,788-12,378 a frame and the real prize was
**~19,500, seven times smaller** (Zynaps wave C, commit `e77dbbc`). Before scoping anything from such
a row, put the wait outside the span or take the reading somewhere a schedule releases it.

**2. An INCLUSIVE row is not a prize either. Subtract the children — ALL of them, by measurement,
not the ones you happen to have rows for.** The same campaign's next wave was scoped at ~70,300
cycles a frame from an inclusive row minus a *partial* child list; the children left off the list
were essentially the whole row (97% of one row was already-optimised children). The three routines
were transcribed faithfully anyway and bought **+13 cycles a frame** — 699 instructions for a no-op
(Zynaps wave D, `14da1cd`). **Twin the smallest candidate first and take the A/B before committing
to the rest**: the smallest of the three was 148 instructions and would have answered the whole wave
in a day.

**And take the A/B on ONE tree, built twice.** Not a before-and-after across two sessions, where the
window and the workload both move: the same tree with the call-site wrappers as the only difference
gave 403,947 cycles a frame against 403,960. Thirteen cycles on four hundred thousand is a NO-OP,
and only that shape of measurement can say so.

**2b. The counter-case, and it is the one that bit hardest: a remainder is not small because the
children were large.** Wave D's rule sent the next wave straight past the one frame stage of five
that nobody had twinned — its biggest child was already a twin at 1.06x, so subtracting the children
left what looked like nothing. Measured part by part it was **+31,966 cycles at 5.05x in the stage's
own loops and call glue**, 52% of the whole gap on a busy frame: the C spelt an inner all-pairs walk
as a seven-argument call fifty-one times a frame where the original has six instructions and a `bsr`
(Zynaps wave E, `b4b1ebd`). Subtracting the children is right. *Assuming* the remainder is small
because they were big is a different thing, and it is wrong. Measure the remainder.

**3. Two windows with different PHASE MIXTURES invent a ratio.** The largest apparent discrepancy in
one whole profile was an IKBD send routine at 4,981 calls against the shipped binary's 105, and
7,899 cycles a call against 84. Re-measured per phase — a third `:quiet` breakpoint on the send
site, over the same 300 frames asked of both sides, split by whether a loop-head span holds exactly
one buffer flip — it is **exactly 1.000 send per frame on both sides** (315/315 and 336/336). The
window had been nearly all attract on one side and nearly all gameplay on the other; the 84 was the
original's *in-game* rate and the 7,899 our *wait-phase* rate. Different phases, so the ratio was
never a divergence. This happened **three times in one campaign** before the per-phase split became
routine (`projects/zynaps/recreate/STATUS.md`, wave D's "what is actually left"). **Say which phase
every cross-binary number came from, and either make the two windows the same mixture or split them.**

**3b. A wrapper's cost is its row MINUS its body's, and only the subtraction is a lever.** An
interrupt entry, a trampoline or a seam stub shows up carrying everything it called, and the
question a fix has to answer is what is left when the callee is netted out. Zynaps' three interrupt
entries read as substantial rows and came to **307 cycles for the VBL dispatch, 232 for Timer B and
196 for the ACIA once their handlers were netted out — 3,850 a frame, 0.5%**, and the two candidate
optimisations under that were worth ~1,000 a frame between them, so they were measured and
deliberately **left alone** (`59786c7`; the arithmetic is in that project's `STATUS.md`). It is the
same subtraction as trap 2, one level down, and it is the one that says when to stop.

**4. "The emulator died" beside a loaded host is not a verdict.** A smoke mode reporting
`Hatari died (status 0)` while other emulator runs shared the machine is the emulator losing its race
with the host, not the program failing: **re-run the mode alone before recording anything**
(`c0c3c09`). The general form — a headless instrument shares the host with whatever else is running,
so a reading taken under concurrent load is not a reading — applies to every timing number on this
page, and to a suite's wall clock as much as to a frame's.

### What worked: the heavy-frame contract table

The complaint that opened Zynaps' last wave was not "the game is slow". It was "**it slows down when
there are a lot of sprites**" — a claim about the tail of a distribution — and every instrument the
campaign owned averaged that tail away: one measures a window, one 300 frames, the closing table a
mean. **An average over frames is the wrong instrument for a complaint about frames.**

What answers it is a contract table taken **before any optimisation**, and it is about a minute's
work once the pieces exist:

1. **Stage one frame the game itself produced.** Walk the *oracle* playing a real section frame by
   frame, record each frame's entity load, and save the busiest image it sees (and a light one for
   contrast). `projects/zynaps/recreate/atari/census.py`; the frame it kept was section 0 frame 141,
   14 live entities with all eleven actor slots full.
2. **Price both sides on THAT image, through one instrument** — the original's own machine code and
   the cross-compiled port's linked ELF, both under the same CPU core, per stage and per routine.
   `projects/zynaps/recreate/atari/bench_tier.py`. One image, one instrument: no window, no mixture
   and no average. (The precedent is `projects/buggyboy/recreate/tools/bench_frame.py`.)

   **A ROM PORT'S NUMERATOR IS THE SAME ARGUMENT WITH THE IMAGE AT 0** —
   `tools/recreate_kit/rom_bench.py`, the worked case being `projects/tos102us`. A ROM runs at its
   burnt address over the machine's own RAM, so the "image" IS the address space: the snapshot is
   staged at 0, the cores are handed 0 as their image base, and the cross-compiled blob is linked
   into a free span of that same RAM (`bench_base` in the project's `project.toml`) rather than
   beside it. Putting the blob INSIDE the compared image is the point — a core that stores into its
   own code is then a visible divergence — and the price of it is that the span has to be excluded
   from the comparison and vetted clear of every other tenant of that window. Both sides are net of
   the entry cost the instrument itself charges, which is MEASURED on an empty function through both
   of the oracle's doors rather than written down: Musashi's reset spends 40 cycles and one observed
   instruction before either entry executes anything, and a constant added to a numerator and a
   denominator drags every ratio towards 1.00 — 3% on a routine the size of XBIOS `Random`, 19% on
   one the size of `Giaccess`, all of it lenient.

   **And the numerator doubles as a SECOND DIFFERENTIAL, which is the detector this document's class
   6 otherwise has none of.** The cross build is a third build of the port — the host `.so` the
   differential proves, the shipped ROM, and this — so every row requires the m68k build to leave the
   same image, the same return value at the width the C signature declares, the same callee-saved
   file, the same off-image streams (PSG, modelled hardware reads, declared I/O reads, hardware
   writes) and no refusal tally on either side. Measured sharp while it was being built: a
   target-only `psg.h` shadow selecting `reg + 1` reds on the return value, and one reading `$ff8802`
   instead of `$ff8800` reds as an I/O read no seeded model serves. It also prices things the
   differential cannot see AT ALL — an interrupt mask, which an oracle that enters at IPL 7 and
   reports no SR has no surface for — so such a row's cycle count is pinned rather than merely
   printed.
3. **Compare against the release slot, not against a frame rate.** Class 13's quantisation rule
   applies: what matters is how much of the slot the frame's work fills.

What that read, where three mean-based readings had not: the port's excess over the original was
**19.0% of a 320,000-cycle release slot on the busy frame and 4.1% on a quiet one** — it scales 4.6x
with entity count, which is the complaint, measured — and the busy frame's whole work came to
**101.7% of the slot**, so the port was missing it by under 2% where the mean-based table had implied
a hopeless 138,675-cycle deficit. **Same port, two instruments.** After the one twin the table
pointed at, the busy frame is 90.5% of the slot and the judged cadence 2.68 → 2.51 vblanks a frame.

Four things such a table has to get right, each learned by getting it wrong first:

- **Skip a stage the frame's own gates skip.** An early edition priced a stage the staged frame never
  enters (the ship record is dead there) and folded 498 cycles against 256 into both totals.
- **Price what the game CALLS, not the glue.** A substituted routine is swapped at its *call site*,
  so the harness glue still names the C — and the first A/B after a twin landed reported no change at
  all because it was still pricing the C. Resolve the shipped symbol out of the linked ELF, fall back
  to the glue, and mark each row with which one it priced, because a 1.04x row and a 2.47x row mean
  opposite things.
- **Two clocks, and never unify them.** Musashi counts the 68000's own cycles against no video clock
  — the honest denominator is the nominal 8 MHz second, 160,000 a vblank — while Hatari counts the
  PAL video frame, 512 x 313 = **160,256**, which is what a Hatari reading has to be divided by. They
  differ by 0.16% and move no column; calling them one constant would make a Musashi figure claim a
  precision about the ST's video clock that it does not have (`bench_tier.py`'s `CPU_HZ` comment).
- **State the emulator residual.** These are one core's cycles. Hatari's model carries the ST's bus
  contention and reads the same transcribed code 1.03x-1.08x where Musashi reads 1.00x-1.01x, so
  every margin is thinner on iron. The *direction* is instrument-independent; the headroom is not.

And the coda the last wave had to write over the one before it: **a performance campaign closes on
the instrument it owned, not on the truth.** Zynaps' closing verdict was arithmetically right and
substantively wrong, because a mean cannot see a cost that scales with what is on screen
(`projects/zynaps/recreate/atari/README.md`, "The verdict — and the one this section used to carry,
which was wrong"). Before declaring one closed, price the work on the busiest state the game itself
produces.

## The asm twin — the original's own instructions inside the port

When class 13's answer is "the compiled C costs three times the routine it replaced", the fast
version is already written: the original's own instruction sequence. A **twin** is a hand-written
transcription of it for one routine, carrying the C signature of the verified core it stands in for.
The target build links the twin; the host differential build never sees it. The full recipe, the
add-a-twin checklist and five waves of findings are in
`projects/zynaps/recreate/src/asm/README.md` — read that before writing one. What belongs here is the
shape of the method and the parts of it that generalise past one game.

**Transcription, not optimisation, and that is the whole warrant.** The C core is already proven
byte-for-byte equal to the original, so the fast version is not something to invent. A faithful
transcription is **1.00x by construction**: Zynaps' twenty page blits measured 1.0024x of the
original's per-call cycles and its column emitters 1.0083x/1.0136x, the excess being the C-ABI
prologue the original does not have (`6155cc5`). The corollary matters as much — **do not improve on
the original**, because a cleverer instruction is a divergence in a file whose entire warrant is that
it does not diverge.

**The C stays the reference, and the twin is differentially verified against it.** The chain is
`original ==(the C's own battery)== C core ==(the twin's battery)== asm twin`, both links byte-exact
over the whole image, so a twin is pinned to the original transitively and neither link is
re-derived. Five checks judge one and a new twin needs all five: the image differential, a
transcription pin (bytes where they are available, otherwise every original instruction address
appearing exactly once in ascending order), a cost pin, a **register check**, and a **build gate**.

**A ROM project's chain is ONE LINK, not two, and the fifth check becomes the first.** Where a game
reconstructs a routine in C and then writes a twin beside it, a ROM has routines that cannot be C on
any target at all — an exception handler is entered by the 68000 with a group-2 frame, moves the
stack pointer between the supervisor and user stacks, and owes its caller a register file no
compiler can promise. There is no C core to be the middle of the chain, so the `.S` is compared
against the ORIGINAL directly: `original ==(the transcription differential)== .S`, both sides
entered over ONE image by the second differential of Tier 3's numerator
(`tools/recreate_kit/rom_bench.py`, `RomBench.measure_transcription`; the worked case is TOS 1.02's
trap #13/#14 dispatcher, `projects/tos102us/recreate/src/bios/trap.S`). The relation is **stronger**
than a C core's rather than weaker: both sides are entered with the same register file, the case
must name it in full — a register nobody named enters as 0 on both sides and agrees for that reason
— and the WHOLE of D0-D7/A0-A6 must come back equal, preserved and clobbered alike, alongside the
same image and the same off-image traffic.

**ONE IMAGE, TWO HANDLERS — through the FIRST-ARG slot inside the dropped band.** The two sides
cannot be handed different code, because they run over one image; and they must reach different
handlers, the ROM's and the blob's. So the case stages a CALLER — it pushes the arguments and the
function number, builds the exception frame by hand (`pea` the return PC, then `move.w sr,-(sp)`),
and enters whatever handler it finds in the longword at the first argument slot, one longword above
the run's stack pointer. That slot is the one place the two runs may legitimately differ: the
oracle's `run` leaves it as the case poked it and `run_bench` writes `arg0` over it, and it sits
inside the band `harness.diff_spans()` drops because a machine stack is not output. A real `trap`
cannot be used instead — it reaches the machine's own vector table and would always run the ROM's
handler — so the hand-built frame is itself pinned, by running the same case through a caller that
does `trap #13` and requiring the two runs indistinguishable in the register file and in every byte
outside that band.

**And the BYTE PIN is the fifth check here, not an optional one.** The differential sees everything
an instruction DOES; it cannot see an instruction no case distinguishes. The dispatcher's bound
check is `bge.s` and every case that reaches it passes a non-negative function number, so `bcc.s` in
its place leaves the same image, the same registers, the same traffic and the same cycle count on
every case — a different ROM that nothing but the bytes can refuse. The whole `.S` is therefore
compared against the whole ROM span, with only the encodings a LINK forces spliced: `lea (d16,pc)`
becomes `lea abs.l` (six bytes where the ROM's is four, +4 cycles), and — the part that is easy to
miss — the `bra.s` between two such `lea`s has its displacement moved by them. Three opcode words,
not one; the header that said "every other opcode word matches" was wrong about the third.

The last two are the ones a first twin gets wrong. **The register check exists because the other
three cannot see a clobbered callee-saved register at all** — measured: drop one register from both
of a twin's `movem` lists and correct the frame size to match, and the image is identical, the return
value is identical, the stack balances and the cost pin gets *cheaper*, while on the machine the twin
returns with its caller's register holding a sprite's planes. Seed every callee-saved register with a
distinctive constant on entry and require each one back **by name**; reserving one as an image base
does not exempt it (`tools/recreate_kit/TRAP_MODEL.md`, "The callee-saved file, and the twin defect
nothing else could see"). And the **build gate** exists because the substitution fails *silently*:
drop the seam define and every call site resolves to the C again, which still computes the right
answer, three times slower, with nothing but the frame rate to say so. Ask the objects, not the
source — but know the gate's own blind spot, which is the **intra-file call**: a link-level gate sees
undefined references, so a caller that reaches a twinned core *inside its own translation unit* stays
invisible. Zynaps' text drawer kept calling the bare C character blitter from the same file, and
every string in the game ran the 2.4x path while the gate printed green (`597e7f5`).

**Set the cost bar in CYCLES, from your own measurement, per band.** A flat percentage bar pins
nothing: Zynaps' shared 1.15x ceiling passed a +76-cycle regression and 112 tests with it. The
per-twin bars that replaced it sit a handful of cycles over the measurement — margins of 3-9 cycles,
which is what makes one extra register in a `movem` (16 cycles round trip) redden them. Note the
scale dependence: a 110,000-cycle blit's fixed ABI cost is a quarter of one percent and the same
fixed cost on a 1,700-cycle routine is 11%, so a bar quoted in percent is wrong by whichever routine
it was not written for.

**Byte identity is available only over some stretches, and it is worth laying registers out to get
one.** Two things take it away. The assembler re-spells the immediate-to-Dn forms the original's
assembler used (`and.w #imm,Dn` becomes ANDI, likewise CMP/ADD/SUB) — same length, same cycles, a
different opcode word — so a clip prologue can never be byte-equal however faithfully it is copied,
while a row loop usually carries none of those and is. And a position-independent reconstruction
reaches its globals base-relative where the original reads them absolutely, so a routine that
mentions a global on nearly every line can pin nearly nothing. **Pin the spans that can be pinned,
name the limitation, and say what stands in its place** rather than dropping the check. One measured
payoff: choosing which register to reserve for the image base *by which span it leaves pinnable*,
rather than by the family's convention, made 50 bytes of one twin byte-identical to the original's
machine code (`b4b1ebd`).

**A twin that CALLS needs a door, and the door constrains what its cost pin may claim.** Off target
the verified cores are host code inside the candidate library, so a `bsr` to one does not link — and
cross-compiling them into the blob would not help, because some of them sit on seams the harness
models host-side. The kit's answer is a **callback door** — unrelated to class 13's cross-unit seam
door — where a stub jumps into a reserved address band, the runner services the callback by calling
the host C with the registers marshalled, and resumes the blob. It is off-target only, so on target
the same `jsr` names the real core and the body is
identical in both builds. `tools/recreate_kit/TRAP_MODEL.md`, "The callback door", is the contract;
three of its rules generalise:

- **An unregistered slot is a REFUSAL, never a zero.** A fabricated result is one both sides then
  agree with.
- **The door destroys the caller-saved file and the condition codes on return**, exactly as a real
  core may, so a stub that forgot to save something fails loudly instead of being carried by a
  courtesy. **One flag has to be a SCHEDULE rather than rubble**: a stub that marshals the 68000's X
  across the call and drops its write-back would be handed the same value a constant poison leaves,
  so the kit alternates X per callback and exports the schedule for a case to pin
  (`TRAP_MODEL.md`, "The marshalling contract"). Measured both ways on one tree, that **closed one of
  five** dropped-`X_OUT` mutations — and the honest finding is why the other four still survive: in
  every staged world a flag-destroying door call already sits between the producer and the next
  consumer, so it is the **staging** that erases the question, not the poison's determinism
  (`projects/zynaps/recreate/STATUS.md`, "WAVE C PROPOSED A CLOSURE, WAVE D BUILT IT"). When a
  mutation survives a poison, check whether a case can reach the consumer at all before blaming the
  poison.
- **The door charges the emulated machine nothing for the C body**, so an off-target cost reading over
  a span containing a call is not comparable to the original's. Pin cost over **call-free spans**, or
  state the number as *the twin's own instructions only*. It is also why a non-leaf twin's bands can
  read *below* 1.00x — which is not a win; it is the callee's absence.

**A TARGET-ONLY ARM IS RUN BY NOTHING OFF TARGET, so count those instructions and say so.** Where a
twin's seam splits by build — the target assembling the original's real spin or hardware write where
the host build goes through the harness — the transcription pin reads the file's text and so sees the
arm's *presence and order*, but nothing checks its **operands**. A wrong polled byte, scancode,
register or bit number passes every off-target check in the workspace and appears on iron as a hang
or a dead keyboard, which names nothing. Record each such instruction as a row and treat the
on-target smoke as the twin's last check, not an optional one. The class is not hypothetical: a
review caught `move.w %sr` sitting in one twin's on-target arm, **privileged on the 68010 and later**
and reached on the first scoring kill, so the twin would have run on a stock ST and trapped on an
accelerated machine (`roxl.l #1` recovers the flag unprivileged and is 10 cycles cheaper — `e77dbbc`).

**Two cheaper shapes worth knowing.** A routine with several `rts`s is *called* by the wrapper rather
than branched into: the `bsr` costs 18 cycles and every rejection path and row loop stays
byte-identical, where rewriting each `rts` into a branch to a shared epilogue would change the body's
byte layout at nine places and put every branch displacement after them out of step with the
original's. And a callee that lives in the same assembled blob is
reached by the original's own `bsr` — 18 cycles, no marshalling — instead of through a door or a C
call.

**A twin with no measured gain is still worth building — as a declared VERIFICATION-ONLY twin that
does not ship.** Zynaps' three no-op twins are built, differentially verified and kept — they are
what *measured* those slices at ~4,700 cycles a frame, so the number can be re-taken rather than
re-argued — but the target build calls the C, the header marks them, and the build gate carries the
marker as a declared category that inverts its usual arm (a marked twin must be defined by an asm
object and must **not** be referenced by a core object). The shipped binary is byte-for-byte its
pre-wave size (`14da1cd`). **A twin you do not ship is worth writing when the measurement is the
point** — and declaring it in the gate is what stops the next reader assuming it ships.

**The hard wall: a routine that dispatches through a table of the ORIGINAL's code addresses held in
the image cannot be twinned.** The shape is `lea <table>.l,a0 / movea.l 0(a0,d1.l),a0 / jsr (a0)`,
and what that table holds is the original binary's own handler addresses. A reconstruction is
position-independent code at its own link addresses and the image is data, so transcribing `jsr (a0)`
faithfully would jump into the loaded original and execute its machine code against its own absolute
addressing. Every such dispatcher therefore needs a lookup the original does not have — which the C
already spells — and a twin is measured against the lookup's cost, not against `jsr (a0)`. **Check for
an indirect `jsr`/`jmp` through image data BEFORE scoping a twin.** It is why Zynaps' enemy tier reads
2.4x-4.2x while every twinned routine reads 1.0x, and it makes that tier's excess a **dispatch
problem, not a transcription problem**: the legitimate fix is a faster dispatch in the C — a change to
a translation that was always ours, since the original has no such lookup — which is a decision with
its own differential and its own mutation sweep, not a transcription (`b4b1ebd`).

**IF THE TWIN'S OFF-IMAGE EFFECT IS ONE THE ORACLE ALREADY MODELS, IT NEEDS NO DOOR AND NO SECOND
SPELLING.** The door above exists for a twin that calls a HOST core; a twin that drives modelled
HARDWARE is a different case and a happier one. The kit's oracle decodes the YM2149's two ports in
its own memory callback (`m68k_write_memory_8`), and `run_bench` shares those callbacks — so a twin
that writes `$ffff8800`/`$ffff8802` with the original's own bare `move.b` pairs leaves its register
writes in the ORACLE's ordered PSG ledger, while the C core it is compared against leaves the same
writes in the CANDIDATE's (`src/psg.c`). Comparing the two streams beside the image is then the whole
differential, the `.S` carries no `#ifdef` at all, and **what the differential runs is
instruction-for-instruction what the machine runs**. Bubble Ghost's `src/asm/sound_tick.S` is the
worked case: the mutation that proves the surface is live is changing the data port from 2 to 3,
which leaves the image byte-identical and reddens 31 cases on the ledger alone
(`projects/bubbleghost/recreate/STATUS.md`, wave 5b). Check what your oracle already decodes before
reaching for a door — every seam you do not open is a seam that cannot drift.

**AND THE `.S` IS ASSEMBLED TWICE, SO PIN THE OBJECT THAT SHIPS, not only the blob that is tested.**
The host differential assembles it with the kit's flags and the target build with its own. Nothing
holds the two outputs together: a twin that grew an `#ifdef` — the callback door, a build-mode
guard — would be verified in one form and shipped in another with the transcription pin green over
the wrong one. The fix is nine lines and belongs in the target build: objcopy the object about to be
LINKED, slice it between the same `<name>_body` / `<name>_body_end` labels the test uses, and compare
it against the same original bytes (`projects/bubbleghost/recreate/atari/asm_twin_ships.py`). The
same gate catches the cheaper mistake of the two builds diverging by accident — a `-D` that changes
an `.equ`, an include path that resolves differently.

**A TRANSCRIPTION PIN BRACKETS THE TRANSCRIBED SPAN, AND THE PROLOGUE IS OUTSIDE IT.** Say so
wherever the prologue's properties are relied on. Bubble Ghost's interrupt entry pops the image base
back off the stack rather than re-reading it — legal only because the hand-written callee treats its
incoming argument slot as read-only, which m68k SysV does not require of a callee and GCC does not do
— and the comment justifying it cited the byte pin, which does not cover those eleven instructions.
The surface that does is three lines of test: outside the bracket, the stack pointer may be named
exactly N times and the argument load must be one of them. Match `%a7` as well as `%sp`; they are one
register, and a scan for one spelling is a scan a future edit walks past. **Read those lines out of
the assembled OBJECT rather than out of the `.S`'s text** — the moment the file has two arms behind a
build flag, a text scan reads both and can be satisfied by the one this build did not assemble.

**AND WHEN THE TWINNED ROUTINE IS AN INTERRUPT HANDLER, THE CHEAPEST PROLOGUE IS THE VECTOR ITSELF.**
The usual shape puts the port's vector glue in the shim — save the caller-saved half, push the image
base, `jsr` the twin (which saves the callee-saved half and reads the base back off the stack), pop
it, do the hardware mirror, restore, chain — and pays for two register saves, an argument pushed and
popped, and a call/return pair on top of a body that is already the original's. Fold the vector INTO
the `.S` as a second entry behind the host/target flag: the two arms are mutually exclusive, the
target's falls THROUGH into the transcribed body, and one epilogue serves both if the vector pushes
its chain address BEFORE saving any register, so that the closing `rts` is one instruction either way.
Bubble Ghost measured 356 cycles a tick of glue down to 260 at 200 ticks a second, hand-counted and
confirmed by the profiler to the cycle. **Know what the seam costs before taking it**: `kit.mk` says
of `RECREATE_HOST_DIFFERENTIAL` that what may hang off it is "the one instruction that stands in for
a link, and nothing else", and this hangs a whole entry and epilogue there — so the fold widens that
contract and has to pay for the widening. Guarding the target arm on a project `-D` instead is not
the way out: a `.S` is a core, and a core that reads a target-only macro is what the containment gate
exists to refuse. Two things come with it. The `.S` now holds an arm no
differential runs, so it needs a gate of its own over the LINKED disassembly — the routine from its
label to its one `rts`. **Write those checks as DERIVATIONS, not as literals, and pin ORDER as well as
presence** — the first draft of Bubble Ghost's did neither and a review found four holes in it, each
of which a green build would have shipped: `jsr|bsr|jmp` is not a branch, so a `bra` round the body
passed everything (scrape the PROLOGUE separately and refuse any control transfer in it); the awk
scoped "to the routine's `rts`" printed to end of FILE when there was none, so an `rte` epilogue
would have moved every check into the neighbouring routine (assert the last line IS the `rts` and
that the only labels inside are the routine's own); a literal `movem.l %d0-%d3/%a0-%a3` cannot see
the body starting to write `%a4` (read both lists out of the disassembly, hold them equal, and
require every register the routine MENTIONS to be in them); and counting the hardware store proves
nothing about when it runs (derive its base register from the prologue's own load, and assert its
line precedes the restore — mirrored after the `movem`, it reads the interrupted code's register and
stores that byte into the OS's flag, at 200 Hz, with every count still exactly one).
And the profiler's accounting changes under you: while the tick was `jsr`ed its cycles came out of
whatever it interrupted and into a row of its own, where an autovectored handler leaves them in — so
folding the vector made the port's per-function rows comparable with the original's for the first
time, and made every same-name comparison taken before it incomparable with the ones taken after.

## Fitting the machine — measuring a memory budget instead of assuming one

A reconstruction is a GEMDOS program *inside* a TPA where the original often *was* the machine's
memory, so "it ran on a 512 KB ST in 1988" says nothing about what the port needs. Zynaps' port
carried the harness's full 1 MiB image as `.bss` and needed 4 MB until the budget was measured; the
diet took it to 597,470 B against a measured 908,138 and it runs on a 1 MB ST (`5d4836d`,
`projects/zynaps/recreate/atari/README.md`, "Memory — the 1 MB diet"). The method transfers:

- **Take the budget from the basepage GEMDOS handed you, not from a spec sheet.** Latch the basepage
  and the entry stack pointer in `_start` *before* any `Super(0)` moves the stack, and publish them
  in the program's own record. The **floor** is `p_bbase + p_blen`, not the top of your image — a
  `.bss` object linked after it sits above it — and the **ceiling** is the *lower* of `p_hitpa` and
  the SP you were entered with, because a launcher that pushed an environment breaks the convention
  that they are equal. Charge the 256-byte basepage to the bill: GEMDOS carves it out of the same TPA.
- **Measure the worse medium and pin the measurement.** A floppy boot gave ~31 KB *more* TPA than a
  GEMDOS drive, so the GEMDOS figure is the conservative one; and the pinned constant is re-taken on
  every run against the machine in front of it, so a TOS build or an AUTO-folder resident that ate
  200 KB of low memory reds there instead of leaving the size gate quietly too generous.
- **An address census, and it must fail closed** in the sense of `agent-playbook.md` §10. If you
  shrink the target's image bound, the claim is that no address the game can produce lands in the gap.
  Enumerate every absolute the cores can name — in **every spelling**: the headers' `#define`s *and*
  the `.equ`s any linked asm restates, which a header grep would miss — and have the build re-run the
  census rather than trusting a number somebody checked once.
- **Watch the bands a census cannot cover, and there are two of them.** A census names bases; it
  cannot cover an address the code *computes* (a blit one row past the buffer) or the extent of a
  named one. So: a **tail** band inside the image above everything named, checked for **zero** —
  because zero is what both shores hold there and a pattern would make the target build differ from
  the differential — and a **guard** band outside it, filled with a **pattern**, because zero is also
  what a `memset` overrun leaves. Mutation-test both arms; Zynaps' first attempt had a single band
  sitting 768 B above the world's top and would have missed exactly the one-row overrun it existed
  for.
- **A LOAD ADDRESS IS A BUDGET WITH TWO ENDS, and only one of them is the one you set.** The size
  gate above bounds the program from below; a game that builds its own buffers **downwards** from
  `Physbase` bounds it from above, and the two close on each other. So the target's boot harness
  asserts a MAXIMUM LOAD ADDRESS per boot, beside the size it already asserts — one number, checked
  where the machine actually put the program, rather than one somebody re-derives after a crash
  (`projects/flyingshark/tools/boot_shots.py`). Assert it every run: the headroom is small enough to
  be spent by a different TOS, a resident, or a `.PRG` that grew, so it is a measurement with a date
  on it and not a property. Why such a game has an upper bound at all, what it looks like when the
  bound is missed (one correct screen, then an illegal instruction, looking exactly like a missing
  deprotection patch), and Flying Shark's own arithmetic are told once in
  [`packed-executables.md`](packed-executables.md), "Gamex hard-disk installs".
- **Say what the shrink left unpinned.** The kit's image-bounds helper (`os_in_image`,
  `tools/recreate_kit/include/os.h`) now stops at a different address on each shore, so two guards in
  verified code fail at different points off target and on. Both fail by *not writing*, the census
  argument holds them, and pinning it would mean adding a refusal counter to verified code — so it is
  recorded as unpinned rather than argued away.

## The observable surfaces

An on-target run can be watched on exactly six surfaces, and no more. They are listed here because
the useful question about any on-target change is not "is it right?" but **"which of these six would
have shown me if it were wrong?"**

| surface | what it is | what it cannot see |
|---|---|---|
| **memory** | framebuffers and image bytes, dumped by the program or by `savebin` | anything that never lands in RAM: the shifter, the PSG, the IKBD, TOS's own variables |
| **the trap ledger** | which OS calls were made, with what arguments (Hatari `--trace xbios,gemdos`) | what the *device* did with them |
| **the hardware-state vector** | the registers themselves, read back at a frame anchor — shifter pens, resolution, YM file, video base | the ORDER things reached them, and anything between two anchors. **And any register whose value is a PHASE rather than a state**: if the game has music playing at the anchor, the PSG's sound registers depend on which vblank the boot finished on, and two boots of the *same binary* disagree about them. Measure that before comparing them (boot the original twice and diff the vectors); what moves is not evidence, and the surface that can compare it is the timeline below |
| **rendered pixels** | Hatari `screenshot`, i.e. the emulator's real video path | nothing about *why*; and it is only as reproducible as the emulator's frame rendering |
| **timelines** | the ordered stream of hardware writes (`--trace video_color,psg_write`), reduced to a per-phase shape — **and the run's own PACING**: vertical blanks per frame, interrupt service rates, taken from the program's record or from a repeating `:quiet` breakpoint's `VBL=`/`FrameCycles=` lines (taxonomy 13) | values it does not sample; it is a shape, not a state. Pacing measured on the host's clock rather than the machine's is worth nothing at all |
| **exit status and the log** | the emulator's own return code plus its bus/address-error and halt lines — the on-target surface for taxonomy 14's address error; off target, the stand-in is the oracle shim's odd-access counter, which `rom_bench` refuses on | anything the machine survives *and* does not log |

**A gotcha that makes one of these surfaces lie, and it is the emulator's rather than the machine's.**
Hatari 2.6.1 exits on `--run-vbls` **without writing a modified `.ST` floppy image back to the host
file**. Measured (Wonder Boy batch 44 phase G): the run's GEMDOS trace showed all five
`Fcreate`/`Fwrite` pairs and the FDC trace 276 `type II write sector` commands, while the image's
sha256 never changed — the sectors reached the emulated disk and stopped there. Quitting from the
**debugger** does flush it, because that path ejects both drives, so a check that needs the bytes
must end on a breakpoint whose action is `quit` and keep `--run-vbls` as the backstop for a machine
that hangs first. It is an instrument and not a deviation: nothing about the emulated machine
changes. The corollary bites the other way too — **a debugger quit will flush a disk a pass did not
mean to modify**, so a pass that claims a volume was left alone should assert its digest rather than
trust the trap ledger. (`projects/wonderboy/recreate/atari/smoke.py`, `floppy_flush_script`.)

**One class these six used to be the ONLY answer for is now the differential's.** A store to a
memory-mapped I/O register — the shifter's colour row and screen base, the MFP's in-service
registers, the ACIA's data port — lands outside the 1 MiB image, so before the kit's hardware WRITE
ledger a reconstruction that made none of a routine's hardware stores was byte-for-byte identical to
one that made every one, and only an on-target run could tell them apart. `harness.differential`
compares both sides' ordered `(address, width, value)` store stream for every case now
(`tools/recreate_kit/TRAP_MODEL.md`, "Phase 10"), so a missing, extra, reordered, mis-addressed or
wrong-width store is an ordinary red off target.

**AND A READ-MODIFY-WRITE MUST NOT BE SPELT AS A STORE**, which was a whole defect class and is now
a kit contract. `bset #6,$fffa09`, `bclr #0,$fffa0f` and `andi.b #$fc,$ff8260` store a FUNCTION of
the byte the register already held, at addresses the seeded read model does not name — so off target
the read answers a fabricated `0`. A reconstruction that computed the value from that `0` and called
`hw_write8` passed the ledger (both sides compute from the same `0`) and was wrong the moment it was
cross-compiled: on the machine the store lands for real and clears every bit the instruction should
have preserved. The kit's `hw_bset8`/`hw_bclr8`/`hw_and8` (`include/hw.h`) are what a reconstruction
calls instead — off target they ledger exactly the byte the oracle's own instruction produced, so
nothing about the differential changes, and on target the build supplies the real instruction. **No
off-target surface separates the two spellings** — the kit's own
`test_the_operations_are_indistinguishable_off_target_from_the_defect_they_retire` is a GREEN case
that measures precisely that, which is why the operation has to be spelt rather than inferred.

What the ledger still cannot hold is the OPERAND of the two that produce `0` from `0`: a `bclr`'s
`0 & ~bit` and an `andi.b`'s `0 & mask` are `0` whatever the bit or the mask, so those stay this
page's business — the **hardware-state vector** is their surface. (A `bset`'s bit IS held: its value
is `0 | (1 << bit)`.)

**The rule: every on-target change names the surface that would catch its failure. If it names none,
that is the finding** — not a reason to proceed carefully. Add the surface, or record in `STATUS.md`
that the change is unpinned and why.

Four escapes in this workspace are the evidence, and each one names a surface that did not exist yet:

- **The EA pen shift.** A palette loop compiled to `move.w (%a0)+,(%a0,%d0.l)`; on the 68000 the
  destination EA is computed *after* the source postincrement, so every pen landed one register high
  and the sixteenth write hit the *resolution* register. Every memory check was green. → the
  **hardware-state vector** (nothing was reading the shifter back).
- **773 palette stomps.** The VBL handler re-armed `_colorptr` every vblank, so the palette was
  loaded 773 times over a run where the original loads it four times. Every snapshot was green,
  because all 773 loads wrote the same correct words. → **timelines** (every other surface is a
  snapshot, and a wrong route to the right state is invisible to all of them).
- **Video-base truncation.** An unaligned screen address is truncated by the shifter, which has no
  low byte on an STF; the framebuffer, the pens and every dump stayed byte-identical while the
  picture came out with its bitplanes permuted. → **rendered pixels**, plus the one read-back
  (`Physbase`) that caught it in the end.
- **The half-blind exit detector.** Hatari writes its log to *stderr* and the parser read *stdout*,
  so the line scan for bus errors and halts had been reading an empty string for a year. The
  emulator's *return code* still worked, which is why the blindness went unnoticed. → **exit status
  and the log**, and the lesson that a surface can be present and vacuous.

**A "we left the machine as we found it" check must subtract a CONTROL boot.** Comparing the video
registers, `_v_bas_ad`, `nvbls`, `conterm` and the `_vblqueue` slots before and after your program
measures *the operating system* unless the same comparison is run over a boot with **no program at
all**: EmuTOS by itself moves palette pen 7 from `0555` to `0ddd` and installs its own routine in
`_vblqueue` slot 0 on the way to the desktop, so a teardown check without the control has a built-in
red it will be tempted to whitelist (`projects/blackice/atari/README.md`, "The surfaces" — teardown).
The same subtraction is what makes any before/after machine-state surface mean your change.

The practical form of the rule for the writes a shim makes: **read every one of them back.** A write
to RAM (TOS variables, KBDVBASE, a VBL queue) reads back exactly; a write to a write-only device (the
IKBD) gets the strongest available proxy — the next reply arriving, the transmitter draining — and
the residual blindness gets written down next to it rather than assumed away. Record *which checks
ran* as well as *which failed*: a check that silently stops running looks identical to a passing one,
which is precisely how the exit detector survived a year.

## Diagnostic toolkit

You cannot single-step a `.PRG` the way you diff a function. These techniques turn "it's wrong on
hardware" into a localised answer. All are cheap and were decisive in the BuggyBoy session.

- **Run the original binary as the benchmark.** Stage the *original* `.PRG` + its data on a Hatari
  drive and run it exactly as you run yours (same TOS, `--memsize`, `--joy1 keys`). It is the ground
  truth for speed *and* behaviour: "original menu is snappy, ours is slow" turned an "is this
  inherent?" debate into "this is a regression, find it." "Original's screen isn't shifted" localised
  a rendering bug. TOS boot-time bus errors at `PC=$e000xx` are the ROM probing hardware — harmless,
  ignore them; a panic from *your* text segment is real.

- **On EmuTOS, an `AUTO` folder on the GEMDOS drive hijacks `--auto`.** EmuTOS scans it before
  `--auto` can run anything, so staging a game and a benchmark in one host directory means every
  `--auto C:\BENCH.PRG` silently runs the *game* — which never terminates. Measured in BLACK ICE: the
  bench produced no ledger while looking, from outside, exactly like a hang in the renderer
  (`projects/blackice/atari/README.md`, "Faults found on the way"). Keep the emulator's GEMDOS drive
  free of `AUTO` and stage the bootable-floppy layout in a directory of its own. **Note this contradicts the
  floppy bullet below**, which says a GEMDOS drive gets "no desktop AUTO scan": that holds for the
  TOS ROMs, and EmuTOS is the measured exception — so a staging layout that works under one ROM is
  not evidence about the other, and the check to run is which binary actually started.

- **Border/background-colour probe.** Write palette reg 0 (`$ffff8240`) to a distinct colour at
  points of interest; the screen colour tells you which branch ran with no debugger. Used to prove
  input delivery: red when `input_state` had joystick bits, green when `Crawio` returned a key,
  blue idle → "joystick works, console delivers nothing" isolated the bug to the console path.
  Write **one** register with a constant — `*(volatile uint16_t *)0xffff8240ul = 0x700;` — and never
  a loop over several of them: `$ffff8260`, four registers past the end of the palette, is the
  resolution register, and taxonomy class 6 is what a loop that runs one register long does to
  the machine. A probe is throwaway code, which is exactly why it gets written without thinking.

- **A capture is not a surface.** Hatari writes a PNG whether or not the machine is doing anything,
  and exits 0 after a bus error it only mentioned in its log, so "all the screenshots exist" is not a
  result — it is the same vacuous check as the half-blind exit detector above, wearing a picture.
  A headless capture run passes only when four things hold: the emulator's **return code** is clean,
  its **log** carries none of `Bus error` / `Address error` / `CPU halted` / `Failed to load` (never
  a generic `/error/i` — Hatari prints `ERROR: symbol table missing from the program!` for every
  stripped `.PRG`), every capture holds **more than one distinct colour** (one colour is a photograph
  of a blank screen), and the late captures are **not the same picture** as the first (equal frames
  mean the run never left where it started). A blank frame is worth RETAKING before it is worth
  failing on — programs blank the screen between pages, and where that gap falls moves with the TOS
  version (measured: the same capture caught a page on 1.04 and black on 1.02) — but a screen still
  blank after every retry is the fault, so the check stays. And anchor the timeline on things the MACHINE did
  rather than on a stopwatch: the program's own arrival in RAM (poll a dump for its
  relocation-free signature) to start it, and a breakpoint's own report to date anything after a
  gate. A fixed delay lands wherever the host's speed and the medium put it, and the picture cannot
  tell you it landed wrong. `tools/hatari_headless.py` is where this workspace keeps all of it.

- **HATARI PATCHES KNOWN TOS IMAGES BY DEFAULT, AND IT IS QUIET ABOUT IT.** At `--log-level debug`
  a stock TOS 1.02 US reports `Applying TOS patch 'big VDI resolutions mouse driver'` / `Applied 1
  TOS patches`, and a REBUILT image of the same version reports the same patch *failing* (`expected
  d2c147f9, found 0`) — at the default log level, neither says anything. So a comparison of two ROMs
  can be a comparison in which one side was modified and the other was not. The fixed set is
  `--patch-tos off --fast-boot off --timer-d off`; with it Hatari logs `Skipped TOS patches.` and
  both sides run the bytes on disk. Measured on Hatari 2.6.1 by
  `projects/tos102us/recreate/atari/boot_surface.py`.

- **AND THE COMMAND LINE IS NOT THE WHOLE MACHINE: HATARI READS A CONFIG FILE FIRST.** It is
  `$HOME/.config/hatari/hatari.cfg` (on macOS, `~/Library/Application Support/Hatari/hatari.cfg`) —
  or, **with no `HOME` in the environment, `hatari.cfg` in the CURRENT DIRECTORY**, which a driver
  that builds a minimal env for SDL hits without meaning to. Everything in it that no flag overrides
  is part of the emulated machine. Measured with `boot_surface.py`: a file holding nothing but
  `[Screen] bUseExtVdiResolutions = TRUE` moved the boot metric from 461/1534 to 479/1340, took the
  desktop from three distinct colours to two and changed the pinned RAM — silently. Pass `-c
  <committed cfg>` FIRST on the command line (it is additive, so later flags still win) and name in
  it every setting that has no flag. Note that `--machine` RE-SEEDS the CPU: measured, `--cpuclock
  32` before `--machine st` does nothing and after it quarters a workload (155 → 38 ticks).

- **A MEMORY BREAKPOINT CANNOT BE ARMED AT POWER-ON — CHAIN IT FROM A VBL BREAKPOINT.** A `--parse`
  file's commands all execute at STARTUP, where Hatari has not sized RAM yet and refuses a condition
  on a RAM address. So a watch on a value the program will write (a magic longword, a ledger) is
  armed from inside an earlier breakpoint's `:file` action file: `b VBL > N :once :quiet :file
  arm.txt`, and `arm.txt` holds the memory breakpoint. Three files, one per hop, each because the
  hop before it is the only thing that can arm it (`projects/tos102us/recreate/atari/ledger_run.py`).

- **THREE MORE FACTS ABOUT THE DEBUGGER, EACH OF WHICH COST A HUNG RUN** (measured by
  `projects/tos102us/recreate/tools/boot_snapshot.py`). (1) **A breakpoint expression dereferences
  memory ONE level only** (`b help`): `(pc).w = $4e42 && d0 = $c8` can say "a `trap #2` with an AES
  selector" but not WHICH AES call, because the opcode sits behind a second pointer (`(d1)`) — so a
  stop on "the first `evnt_multi`" cannot be expressed, and on TOS 1.02 it would never fire anyway
  (`tos-os-calls.md`, the desktop calls the AES dispatcher directly). (2) **`:trace` is mandatory on a
  breakpoint whose action file is meant to run unattended**: without it the action file runs AND
  THEN the interactive debugger opens, and a headless run sits there for ever. (3) **Hatari `chdir`s
  into an action file's directory before running it**, so every path inside one — `savebin`, a
  nested `:file`, a log — must be ABSOLUTE; a relative `savebin dump.bin ...` lands wherever the
  action file lives, not where the driver started.

- **RAM ABOVE THE LOW PAGES IS NOT DETERMINISTIC ACROSS BOOTS OF THE SAME ROM — PIN THE LOW WINDOW
  AND HASH THE REST.** Measured over three boots of TOS 1.02 US on one fixed configuration
  (`boot_surface.py`): `$000-$9FE` is byte-identical every time and **645 bytes above it are not**,
  first at `$9FF` and last at `$C7E9`, over pages `$0`, `$1`, `$7`, `$8`, `$9`, `$A` and `$C` — the
  OS's own stack scratch and working storage. A second measurement at a later stop point found 1,929
  bytes in 10 regions. So pin `$000-$9FF` (which holds the whole vector table and the whole
  system-variable block) as bytes, and hash everything above it per page and REPORT it: a red light
  over a region that does not reproduce would mean nothing, and saying which pages move is the
  useful half.

- **Booting from a FLOPPY image instead of a GEMDOS drive — three things that bite.** A GEMDOS
  drive (`--harddrive DIR --auto C:\X.PRG`) is a host directory: no FAT12, no FDC, no TOS floppy
  driver, and no desktop AUTO scan. Moving to `--disk-a IMAGE.ST` puts all four under the program,
  which is what the machine on the desk actually runs — and changes the harness in ways that read
  like crashes if you have not met them.
  1. **`--run-vbls` expiring does NOT write the image back; quitting does.** Hatari holds the volume
     in memory and flushes it when the emulator shuts down properly. Measured both ways in Zynaps: a
     run left to hit its vblank budget leaves the host file byte-identical (the program's output
     files simply are not there), and the same run closed through the command FIFO has them. So a
     driver must WAIT for the machine to finish and then CLOSE, and the thing it waits on has to be
     visible during the run — the `--trace gemdos` ledger showing the file created, written **and
     closed** (the close is where GEMDOS flushes the last sectors and the directory entry).
  2. **The program's own files are unreadable while it runs**, for the same reason — which kills the
     "the shim writes its load address to a host file and the driver breakpoints on it" trick. Two
     replacements, in order of preference: the **vector the program installs** (`$70` does not move
     with the TPA, so its contents minus that handler's ELF symbol offset is the load base — one
     4-byte dump per poll), or a **RAM signature search**. The search has a precondition worth
     checking first: it cuts its needle from the bytes BEFORE the program's first relocation, so a
     `.PRG` whose first fixup is at text offset `0xa` cannot be found that way at all.
  3. **Hatari refuses `--machine ste` on TOS <= 1.4 and silently switches back to `st`.** The log
     says so once (`TOS versions <= 1.4 work only in ST mode`) and the run then reports on a machine
     nobody asked about, or hangs waiting for a debugger that never answers. Refuse the combination
     up front from the ROM's own version word (a big-endian word at file offset 2, `$0104` for 1.04)
     rather than letting three minutes of emulation say it obliquely.

  What the medium buys is worth the trouble: it is the only configuration in which class 11's
  question about a displaced TOS vertical blank is real, because the displaced handler owns the
  drive's motor timeout and media poll. Zynaps' floppy run is where "no GEMDOS call is ever made
  while our vectors are installed" stopped being an argument and became a ledger.

- **Byte-compare against the original by dumping its RAM.** The strongest side-by-side there is,
  and it costs one Hatari debugger script. Run the ORIGINAL binary to the screen you want, dump the
  whole machine (`b VBL > N :once :file act.ini` with `savebin /abs/path/dump.bin 0 0x400000` and `cont` in
  it — host paths, not GEMDOS ones, and give Hatari `/dev/null` on stdin or the debugger blocks),
  then **search the dump for your own framebuffer bytes**. A hit means the two bitmaps are equal,
  and you never had to find the original's screen address. Joust's on-target title screen is
  byte-identical to the shipped binary's this way, at the original's own Physbase. Compare
  BITPLANES, not colour: the palette is off-image on both sides, so it is a GUI check instead.

- **Run the original as a DIFFERENTIAL, not just as a benchmark.** The RAM-dump comparison above is
  a single screen; the same debugger turns it into a frame-by-frame equality test against the
  shipped binary, which is the strongest on-target statement a reconstruction can make. Four
  techniques make it work, and each was a dead end first — and the invariants they serve are stated
  as one procedure in [Making two runs of two binaries comparable](#making-two-runs-of-two-binaries-comparable)
  below, which is worth reading first if you are building the comparison rather than repairing one:
  * **Discover the load base, never assume it.** Search a RAM dump for a signature taken from a
    *relocation-free* part of the `.PRG`; the hit's address minus its file offset is the base. It
    varies with the ROM and with what TOS put below the TPA (measured for one game: `0x12596` under
    TOS 1.04, `0x1b018` under EmuTOS, same test). Every anchor is then `base + (ghidra - load_base)`.
  * **Pin the randomness where the two programs AGREE.** A game whose "RNG" harvests its own text —
    a common trick — reads different bytes in the two loads, because relocated longwords hold
    *file value + load base*. Forcing the same `Random` result pins only the starting offset into two
    different streams. Park the cursor inside the largest **relocation-free** stretch instead, and
    report how far it travelled so the test can prove it never left.
  * **Inject a keystroke ON the trap, not after it.** Forcing `Bconstat` to say "a key is waiting"
    makes the game call `Bconin`, which BLOCKS on an empty buffer and never returns. Break on the
    `trap` instruction itself and set both `D0` and `PC` past it.
  * **Anchor frames on a per-frame routine's entry.** Hatari's `b pc=$x :<count> :once` fires on the
    count-th hit, so one breakpoint per sample frame reads that frame off exactly (a count of `1` is
    rejected — use a plain `:once`). And feed the emulator a stream of `c` on stdin: an action file
    ending in `cont` still drops the debugger at its prompt, and a prompt with nothing to read stops
    the emulation dead after the first breakpoint.
  * **Choose the sample depths by where the screen MOVES.** With neutral input a game can be static
    for most of a window — Joust's is, from about frame 2 to frame 110 — and a depth whose
    neighbouring frame is identical cannot detect a mis-anchor at all. Measure frame N against N+1
    first and sample only where it differs.
  Then **control the control, with a fault you INJECT**: re-run the pinned side deliberately
  mis-anchored by one frame and require the comparison to FAIL. A "sensitivity check" assembled from
  numbers you already hold is a theorem, not a control — ours compared `ours[early]` against
  `shipped[late]`, which is guaranteed to differ once the main compare has passed, and it stayed
  green in a run where the main compare correctly failed. Check the dump LENGTHS too: `zip`-style
  comparison stops at the shorter side, so an empty dump reads as a perfect match.
  * **Compare the PALETTE as well as the bitplanes, and read both off the HARDWARE.** A framebuffer
    compare sees plane indices; the colour they resolve to lives in shifter registers that are in
    neither program's image, so a byte-identical framebuffer says nothing about what the screen
    looked like — and "the colours are shifted" is a whole bug class it cannot see (class 6 above put
    every pen one register high). Dump the shipped side's pens with
    `savebin <file> $ffff8240 32` at the same frame anchor and your own the same way, and mask to the
    bits the machine implements — on the ST three per gun, because a CPU read returns the unused
    fourth bit as bus noise while the debugger's read of the emulator's model does not. Know its
    limit: it compares the pens AT the anchors, so a pen that is right there and wrong in between
    still passes, which is exactly the shape of a flashing colour.
  * **A shim that PUSHES a palette must push on CHANGE, not per vblank.** The game owns the hardware
    between its own `Setpalette` calls; re-arming `_colorptr` every vblank stamps all sixteen pens
    back over anything its `Setcolor` just did. Pushing on change also makes the two shifter traces
    the same shape — ours went from 773 full loads to 6 against the original's 4 on the same pinned
    run — at the cost of one vblank of latency worth stating.
  Finally, **say which pins turned out not to be load-bearing.** Ours was the RNG: parking both
  sides in a region where their bytes genuinely differ still matched at every sampled frame, so the
  stream is consulted but nothing it feeds is drawn that early. Reporting that is the difference
  between evidence and theatre.

- **Hatari's CPU profiler — per-function cycles, on the shipped binary as well as yours.** The
  strongest cost instrument available, because it needs no instrumentation inside either program:
  the ORIGINAL can be measured exactly the way your port is, over a window of the same length, and
  every number then becomes a ratio instead of an emulator's arithmetic. Wonder Boy's
  `atari/profile.py` is the worked example — 1000 vblanks of each side, opened at the frame loop,
  with a same-name cycles-per-call table at the bottom. Ten things about it that cost a session
  each to learn:
  * **Load the symbols BEFORE `profile on`, and `symbols autoload off` before THAT.** Autoloading
    frees and replaces the table on every debugger entry, so a table loaded with it still on is gone
    by the time the window closes; and the profiler's callsite buffer is SIZED at `profile on`, so
    symbols arriving afterwards get no slots and `profile callers` comes back empty.
  * **Pass the load offset as a NUMBER, then pin it.** `symbols <file> $12596` works; `symbols
    <file> TEXT` — the debugger's own variable for the running program's text — is not accepted
    there. Compute the base as above, then check it: `e TEXT` prints `$12596 (hex)` into the log and
    must equal the offset you placed the symbols with. A WRONG BASE DOES NOT COME BACK EMPTY —
    Hatari resolves a PC to the nearest symbol BELOW it, so every cycle is still attributed, to the
    wrong name, in a report that looks right. "Did any frames land?" does not catch it either:
    whatever name sits nearest below the frame loop collects its arrivals.
  * **`b VBL > N` cannot open the window.** It fires during TOS's own boot, which spends >2,000
    vblanks probing an absent floppy before your `.PRG` is loaded at all. Open at a PC and CLOSE
    from inside that breakpoint's action file with the stop-then-shoot idiom `b VBL > VBL :1000`,
    where the hit count IS the number of vblanks later. That action file ends in `q`, not `cont`.
  * **`used cycles` is printed PER MEMORY REGION.** RAM and ROM TOS are separate blocks of one
    `profile stats` dump, so a regex that takes the first match silently drops the OS time — which
    one side of a differential has and the other does not (1.2% of the window, for one port). Sum
    the regions, and anchor the parse after your own `echo` so it cannot read an earlier dump's.
  * **An `= N s` entry can carry no totals at all.** Hatari attaches inclusive/exclusive
    calls/instructions/cycles only to subroutine arrivals it could attribute; the unknown caller at
    the moment profiling was switched on (`0xffffffff = 1 s`) has none. Dividing the charged cycles
    by the number of arrivals then reads low — 25%, measured, on a frame-capture routine. Take the
    call count from the EXCLUSIVE totals' first field and keep "arrivals" as the separate notion it
    is (it is what a frame count needs).
  * **A function entered by `bra`/`jmp` gets no totals either**, and its cost is folded into the
    jsr-entered ancestor that reached it. 18 of one shipped binary's 91 profiled functions were in
    that class — including its frame loop — so a per-call table has to exclude them and say so,
    rather than print a zero.
  * **Symbol names contain dots.** GCC emits `foo.part.0` clones, and a `\w+` pattern for the callee
    name at the end of a `profile callers` row truncates the entire report at the first one: 41
    functions parsed out of 86, no error anywhere. Split on the separator, not on a name shape, and
    keep a completeness guard (rows parsed == callee rows in the block).
  * **PROFILING STOPS ON EVERY DEBUGGER ENTRY — hold state with ONE poke in the opening script,
    never a per-frame breakpoint.** Measuring the game with the joystick held (the scrolling frame is
    the expensive one) means poking the byte the input handler writes; the first attempt re-poked it
    at every arrival at the frame loop and the window came back with ONE frame in it. Put the poke in
    the window's own opening action file, before `profile on`, and rely on the machine to leave it
    alone: with no real input events nothing rewrites that byte for the rest of the window.
  * **AN INTERRUPT HANDLER IS NOT IN THE CALLERS REPORT AT ALL — sum the PER-ADDRESS data instead.**
    An autovector entry is not a subroutine call, so a handler reached from a hardware vector carries
    no totals: measured on a shipped Atari binary whose 200 Hz Timer C ISR arrived 3,330 times in a
    window and had **21** of those arrivals charged, which reads as a routine that costs nothing
    rather than as one that was never costed. The profiler's per-address data has no such notion — an
    address's cycles are its own however the PC reached it — so the fix is to sum the rows inside the
    handler's own address range, taken as [symbol, the next symbol in the map). It makes the ISR
    comparable between a port and the original for the first time. Three things about getting those
    rows out of Hatari 2.6:
    - **`profile save <file>` is the command, and the rows come back in the LOG, not in the file.**
      The disassembler prints to stdout whichever stream the profiler hands it, so the saved file
      keeps the section header, the symbol labels and one `[...]` per row while the rows themselves
      land in the debugger's output. A parser pointed at the file reads a well-formed dump of nothing.
    - **`profile addresses` PAGES, like the debugger's `d`.** One call printed 17 rows of 3,613 active
      addresses and left the rest for the next call — a report that looks exactly like a complete one.
    - **Pin the row count.** Hatari prints `Disassembled N (of active M) CPU addresses`; assert that
      your parse read N and that N == M. Rows are `<8 hex> <opcode words> <disassembly> P% (instrs,
      cycles, ...)`, the disassembly carries parentheses of its own (`(a7)`, `($000c,a7)`) so anchor
      on the TRAILING group, and the fields grow i-cache/d-cache columns when cache emulation is on —
      take them by index. The rows are every address the window executed, so their cycles sum to the
      window's own total: an exact second check, and it held to the cycle.
  * **`:trace` prints a match count, not the VBL line; a `cont`-only action file is the per-frame
    clock.** What prints `CPU=$..., VBL=N, FrameCycles=M` is a plain debugger ENTRY, and `:quiet` is
    exactly what suppresses it — so a breakpoint whose action file is nothing but `cont` times every
    arrival for free (`VBL * cycles-per-vblank + FrameCycles` is an absolute cycle count) while
    `:trace` gives you a total at the end of the run and nothing else. That is how to time the frames
    THEMSELVES rather than the window: a breakpoint at the frame loop and one at the buffer flip make
    each frame a WORK span and a WAIT span, and a window average cannot see either. Worth doing at
    least once — it is what showed that one port's "24.40 fps against 25.00" was 3,023 of 3,027
    frames already at the full rate, with the whole shortfall in four instrumentation frames.

- **Raster colour-bars for timing.** Set the border to a different colour before each per-frame
  stage; the on-screen *height* of each colour band is that stage's share of the frame. A single
  dominant band = the bottleneck. (Caveat: if everything "flashes with no dominant colour," the cost
  is spread — a real result meaning no single hot function, not a failed measurement.)

- **`--cpuclock` bisect (8/16/32 MHz).** Overclock the emulated CPU. If a higher clock makes it
  smooth → the problem is **CPU-bound** (compiled-C tax, chase codegen). If nothing changes → you're
  frame-capped or blocked elsewhere, not compute-bound. Also the shipped workaround for playing
  faster than a real ST.

- **Oracle instruction counter.** The Musashi shim exposes `osh_num_insns()` (Python:
  `emu.run(...)` returns `out_regs["ninsns"]`). Run a function through the oracle with a test's
  realistic staging to get its exact per-call instruction count on the *original* code — objective
  per-function cost, no emulator GUI. This is how the BuggyBoy per-frame budget was measured
  (render_road ≈ 24k insns/frame, draw_leg_results ≈ 35k) and how a suspected hot function is
  confirmed or cleared before you spend effort optimising it.

- **Isolate a subsystem with a build flag.** A `-DNOAUDIO`-style define that stubs one subsystem
  (sound, a render stage) tells you by A/B whether it's the culprit — but prefer the raster bars /
  instruction counter first; they answer "which one" in a single run instead of one rebuild each.

- **Coverage-gap report — find the unverified triggers before they ship.** `make coverage-gap`
  (`recreate/tools/coverage_gap.py`) runs the differential suite with the oracle's executed-PC
  tracking on (`osh_cov_*` in `shim.c`, dumped per xdist worker by `test/conftest.py`), then lists
  every call site to a sound/OS *sink* (`Dosound`/`INITTUNE`/`INITFX`/`play_event_tune`/
  `handle_marker`/`stop_music`) that **no test executed**. Those are exactly the §5-class triggers —
  off-image or fuzz-unreached, so the image diff is blind to them. Knowingly read-verified sites go in
  `tools/coverage_gap_allow.txt` with a reason; the tool exits non-zero on a *new* gap. This is the
  systematic answer to "the diff is green but a sound is wrong": it would have flagged the leg-start /
  checkpoint / collision jingles up front instead of via play-testing.

## Making two runs of two binaries comparable

The toolkit's "Run the original as a DIFFERENTIAL" bullet is the *mechanics*, written from Joust.
This is the **contract underneath** — the six things that must hold before a comparison between the
shipped binary and your `.PRG` means anything, because every one of them, violated, produces a
comparison of two different moments that still prints a number. The worked examples are both modes
inside a project's own driver rather than separate tools: Joust's `framediff` (with `framediff-fault`
/ `-skew` / `-rearm`) and Zynaps' `game` / `gamefault`, in each project's
`recreate/atari/smoke.py`. The payoff is worth the discipline: Zynaps' reaches **zero differing
bytes** across five sampled frames.

**1. Anchor each side on ITS OWN address — and be ready for one side that cannot have a PC anchor at
all.** Discovering the load base per run is the toolkit's bullet; two hardenings are not.
*Verify the signature hit by RELOCATION*, because during a floppy boot the program's bytes are also
sitting in a disk buffer and a bare search finds two — only the loaded copy satisfies `longword ==
file's longword + base`, which is an exact test rather than a heuristic, and two surviving matches
must be a refusal (`tools/hatari_headless.py`, `locate_by_signature`). Where the needle cannot be cut
at all, fall back to the installed-vector trick the floppy bullet above describes — and confirm *its*
answer by relocation too, which that bullet does not say. On your own side, take the anchor from
**the binary's own report of itself**, never from a build artifact: Joust's per-mode `.PRG`s persist
while `build/joust.elf` is overwritten by every build, and a stale ELF once supplied an anchor four
bytes out and the mode *went green on the wrong breakpoint*.

And a PC anchor can simply lose a race. Zynaps' original runs `_start` in a few milliseconds of
emulated time, so by the time a RAM poll has seen the program and computed its base the anchor is
already behind it and the breakpoint never fires. The fix is to anchor the shipped side on a **state**
rather than a PC — the last colour register holding the boot palette's last pen, a condition that
fires whether it was armed before or after — with the pen value read off *the shipped binary's own
staged image*, so nothing about the comparison is circular. A state is a window rather than an
instant, so it needs its own validation: requiring all sixteen pens to equal the boot palette is what
only the boot produces (the title handlers blank pen 0 and cycle pens 6–12), and it is how a first
draft's mis-anchor into the front end announced itself — **22,948 of 32,000 framebuffer bytes apart**.

**2. Define a frame as the loop head's own ARRIVAL COUNT, and write the equation on both sides.**
Not wall clock, not vblanks: *one pass of your frame function here is one arrival at the original's
loop head there*, so "frame 60" means the same thing to your counter and to a Hatari breakpoint's hit
count. Sample N is the state AFTER N passes, so the breakpoint is armed for hit N+1 (which is where
the toolkit's rejected-`:1` gotcha bites). The sample list must have exactly one home across the
language boundary or the two sides compare different frames under the same name:
Zynaps parses `ZY_FRAME_SAMPLES` out of its own `.c`, Joust reads its list out of `build.sh`. And
**one breakpoint per (PC, hit count)** — Joust's memory-dump set and capture set were both anchored at
frame 240, disturbed each other's counters, and the captures fired at shallower frames than the dumps
beside them, so the pictures and the framebuffers came from different moments: wrong quietly rather
than loudly, which is why that file now has a guard that refuses the collision.

**3. Inject the input at the WAIT, on both sides, and release it every frame.** Poke the byte the
interrupt handler would have written, at the poll both programs make — Zynaps writes the joystick
state byte at the original's two fire polls and at its own phase gate, then **releases it at every
loop-head arrival on both sides**, so every compared frame sees a neutral stick whatever the driver is
doing with the button. That release is what makes the input *identical* rather than merely similar.
Two rules come with it. **Never poke on a wall clock**: a first draft that did produced a framebuffer
differing by 12 bytes at frame 30 in one run and 24 in the next, which is a non-deterministic
comparison and worth nothing. And **say what the poke skips** — this is
[taxonomy class 12](#12-a-gate-crossed-by-a-poke-is-a-gate-whose-input-path-never-ran) by construction
on *both* sides, and here it is not a choice: a key bound to Hatari's keyboard-as-joystick emulation
is swallowed headless, so the stick cannot be pressed from outside at all and the real path (a 6301
report decoded by the ACIA handler) runs during the comparison without being what opens the gate.
Where the input is a TOS console read rather than a joystick, use the toolkit's *"Inject a keystroke
ON the trap, not after it"* form instead.

**4. Separate the phases, pin ONCE at the boundary, then let the state evolve.** The two binaries
reach the frame loop through different front ends of different lengths, so anything compared across
that boundary is sheared by construction. Run both to their first arrival at the loop head, apply the
pins *there*, and stop: Zynaps seeds the LFSR and zeroes the twenty-record entity table at that one
arrival, with the note that matters most — **neither pin is applied per frame, because the state has
to evolve identically from the loop head and re-applying either every frame would hide exactly the
divergence the comparison is for.** Defend a pin rather than assuming it: zeroing that table is not
fabrication because an all-zero table is what a just-booted machine holds and is a superset of the
clearing the game's own section start does. Police the far end too — Zynaps refuses any sample at or
past the frame its first life ended, because after it the two random streams have parted, and that
frame is **emergent** (it moved from 184 to 176 when the cores' `abcd` carry threading landed), so it
is measured per build rather than written down.

**5. The control is a fault you INJECT, and its classification must be TOTAL.** Mis-anchoring by one
frame and requiring failure is the toolkit's; the shape that scales is a *fault build* per surface —
Joust ships three (a corrupted pen, a mis-aligned screen, a per-vblank palette re-arm) and Zynaps one
(`gamefault`, one step of the section chain dropped and nothing else, measured at 748 of 32,000
framebuffer bytes differing at frame 1 with pens and exit status still green). Two disciplines make
them real. **Each fault names EVERY check** as one it must trip or one it must leave alone, because a
lookup defaulting to "pass" would leave a sixth surface added later silently unasserted and would read
a typo'd check name as a pass; and the verdicts stay **per surface, never OR'd**, or a fault build
passes on the boot-time failure it caused while the surface it exists to exercise is blind. Then
**record the controls that did not work**: Zynaps' first attempt bound the raster split's vector to
the plain in-game timer and left every surface green, because the pens are sampled at the loop head
and whatever the split did had been undone by the end of the frame. *A control that cannot go red says
nothing about the checks it exists for.*

**6. Know what the comparison covers, and name what it cannot.** It covers the framebuffer, the
program's own records (Zynaps compares twenty entity records beside the 32,000 screen bytes) and the
hardware pens, **at the sampled frames**. It does not cover the ORDER of anything between two anchors:
that is the `timelines` row of ["The observable surfaces"](#the-observable-surfaces), and a snapshot
cannot see a wrong route to a right state — which is precisely what Joust's per-vblank palette re-arm
fault exists to demonstrate. Two riders. **Rebase pointer fields, do not skip them**: a record holding
absolute addresses differs between the two loads for a reason that is not a bug, and converting the
shipped side's pointers into your address space is *stricter* than excluding them, because a sprite
pointing at the wrong bank is still caught. And **a timeline arm is not always available, which is a
result rather than a gap to paper over**: Zynaps tried one over its game window and withdrew it — the
window reaches past the boot, the section-start effect and the in-game tune fall at different absolute
times on the two sides, and it went red on a fault build whose fault touches no sound at all. *A check
that moves for a reason it cannot name is not one to ship.*

## Verifying an on-target fix without breaking verification

Every fix above touches PRG-only code or a host/target-conditional, so the invariant is: **the
differential suite must stay green and byte-identical.** The workflow:

1. Make the change behind a seam or a `__BYTE_ORDER__` guard so the little-endian `.so` path is
   unchanged.
2. `make` + run the full differential suite — 100% pass, same as before (the harness can't see your
   change, which is the point).
3. Confirm the on-target codegen actually changed (`objdump -d`: shuffle gone / call gone / pacing
   added).
4. Rebuild the PRG and confirm the *behaviour* on Hatari against the original binary.

If a change makes the differential suite diverge, it wasn't a pure on-target fix — it altered image
output, and you've changed verified behaviour. Back up and re-scope.

## Adding behaviour ON PURPOSE — the deliberate divergence

The section above is about a change that must not alter behaviour. The opposite case is a feature the
original never had — a trainer, a debug overlay, a level select — and it looks like an attack on the
whole project: every byte of the reconstruction is verified equal to the original's, and you are
about to make it unequal deliberately. The pattern that survives it is Zynaps' trainer (`3df8ebe`),
and the first thing to look at is its diffstat: eight files, **none of them under `src/`, `include/`
or `test/`**. The divergence is entirely in the shim, so not one verified core changed and the
differential suite has nothing to say about it — which is exactly the property you are buying.

**Poke only bytes the original already reads, at the original's own ceilings, found in the original's
own tables.** A feature written as "and then the ship stops dying" is new code in the game; written
as a store to a byte the game already consults, it is the game's own machinery running with a
different input. Zynaps' three keys write a dormant invulnerability flag (`A_ship_invulnerable`
`0x19912`, `include/weapon.h` — read in three places and written by nothing, which is how the secrets
hunt catalogued it), the lives byte (`A_lives` `0x1991a`, `include/hud.h`) plus the panel's own
repaint-request bit, and the power-up arms' own commit stores, each clamped to the constant the game
clamps to (`WEAPON_POWER_LEVEL_MAX`, `SHIELD_LEVEL_MAX`, `SHIP_SPEED_LEVEL_MAX`). The trainer
(`projects/zynaps/recreate/atari/zynaps_cheats.c`) states the rule in its own header — *"every byte
it writes is a byte the game already reads, at an address a verified core names in one of
`../include`'s headers"* — and the discipline shows in what it refuses
to write: three launch-stock counters were left alone because **nothing in the image reads one**, so
poking them would have been a change with no mechanism behind it.

**Inert by default, and every judged mode asserts the inertness.** The trainer ships in the ordinary
build and arms only on a key combination, so every *other* mode's run is evidence: `smoke.py`'s
`check_the_trainer_stayed_dormant` requires five counters (armed, jingles, and one per key) to read
zero in every judged mode, and cross-checks that against the binary. That is what keeps a
deliberate divergence from quietly becoming an undeclared one.

**Say where the inertness assertion is VACUOUS.** Not every mode can run the watcher: Zynaps' title
builds compile out the arming windows *and* the store that installs the program's own keyboard
vector, so in those modes the five zeros cannot be anything else. Its docstring and its README say so
in the same words — there the check is *"a regression net, not a dormancy proof"* — which is the
[observable-surfaces](#the-observable-surfaces) rule applied to a check rather than to a run: a
surface can be present and vacuous, and the honest move is to name which modes measure and which
merely fail to contradict.

**A positive control, or the inertness assertions prove nothing.** Five counters that read zero
because the feature is broken look exactly like five that read zero because it is dormant. One mode
(`cheats`) therefore drives the whole feature end to end and judges it, and the ordering matters as
much as the coverage:

1. two **arming negatives** first — a wrong/fumbled key sequence, and an incomplete one (two of the
   three, in order), each typed at the title, must arm nothing;
2. the positive — the three keys typed IN ORDER, one at a time, through the emulator's real keyboard
   (`hatari-event keydown`/`keyup` per key, so the path is the 6301, the ACIA, the interrupt and the
   program's own handler; nothing is poked into position). A typed sequence rather than a
   simultaneous hold, because three keys held together can ghost on the real IKBD matrix;
3. a **window** control — the arming window's own flag, read live off the machine, must be open at
   the title and shut once the frame loop is running. (Zynaps reads the flag rather than re-driving
   the combo in-game; the stronger control, actually pressing the keys there, is not what was
   measured, and the difference is worth keeping straight when copying this.)
4. the poked bytes **read back off the machine** at the addresses scraped from the headers;
5. and the feature as a **behaviour**, not as a byte: with invulnerability on, survive past a frame
   number a neutral-stick life never reaches (400, against a life that ends around 176), then turn it
   off and require the same ship to die. A byte that reads back correctly and changes nothing is the
   failure this last step exists for.

**Distinguish "compiled out" from "dormant" at the symbol level.** A purist build that links an empty
body prints the same five zeros as a dormant one. Zynaps separates them by asking the ELF whether the
trainer's own symbol is present at all (`TRAINER_ELF_SYMBOL`), so the report says which of the two
runs it is looking at rather than assuming.

**Compile it out with a link-time arm, never a preprocessor switch inside shared code.** The
empty-body arm lives in the trainer's own translation unit, behind its own `#else`, and it zeroes its
whole report struct so a member added on one side and forgotten on the other cannot reach the record
as stack garbage. The first draft did it the other way, and that is the second bullet of
[Two ways a seam leaks the harness into the shipped program](#two-ways-a-seam-leaks-the-harness-into-the-shipped-program)
above — an `#ifdef` in a header every verified core includes compiles a verified core differently
between builds, and the containment gate that greps `src/` and `include/` cannot see a shim header
because a shim header is neither.

**Resolve key POSITIONS from the game's own tables.** An ST keyboard sends positions, not letters, so
a combo spelt as scancodes is a combo that moves when the machine does. Spell it as **letters** and
resolve them at boot by reverse-lookup through a table the game already carries — Zynaps walks its
high-score name-entry map (`A_scancode_to_char_table`, `include/highscore.h`) for `Z`, `Y` and `N`,
one statement after the image is staged and long before the keyboard vector is its own. Two things
make this worth copying rather than admiring. The measured residual is stated instead of hidden: the
shipped table is a pure QWERTY map, so each letter also accepts its AZERTY position, and the stated
cost is that `W`+`Y`+`N` arms the trainer on a QWERTY keyboard too — acceptable for a cheat combo,
and written down. And the check reads the same table **independently** in the harness and compares
the two answers, which is the one part of the trainer's judging that measures something in every
mode, vacuous ones included.

**Reuse the dead assets the census already found.** [`methodology.md`](methodology.md)'s dead-code
hunt produces a catalogue of content nothing in the program can reach; a deliberate divergence is
the one place that catalogue can be *spent*. Zynaps' trainer plays four of the nine sound streams the
hunt proved unreachable — through the game's own verified `sound_start`, at the numbers the census
assigned them — which makes the feedback archaeology rather than decoration: they are the only sounds
in the program a player of the original could never have heard. **Judge it on the right surface**:
the PSG trace is not the jingle's, because the title tune is driving all three voices while the
fanfare starts and no register write in that window belongs to the jingle alone. The check compares
the driver's own voice restart pointer against an independent port of the game's stream lookup — a
state the feature owns, rather than a trace it shares.

Finally, **measure what the divergence costs the frame**, because a feature that is inert by default
still ticks: Zynaps' is about 800 cycles a frame, 0.2%, moving its pacing from 2.52 to 2.53–2.54
vblanks a frame against a 2.64 ceiling — a number in the report, not an assurance.

## Scaffolding hygiene

Diagnostic probes (border colours, raster bars, subsystem stubs, A/B build flags) are throwaway.
Keep them behind build flags while investigating, then **remove them before committing** — commit
only the real fixes plus any genuinely reusable tool (the oracle instruction counter earned its
place; the `PROF_BARS` border-flasher did not). A committed `-DPROF_BARS` is a smell: it says the
investigation leaked into the artifact.
