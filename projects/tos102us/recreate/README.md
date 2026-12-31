# The TOS 1.02 harness — how `tools/recreate_kit` binds to a ROM

The workspace's differential harness was built for a game: a `.PRG` loaded at `0x10000` into a 1 MB
image, surrounded by a *modelled* TOS. This project's target is that TOS, so none of the model
applies — the ROM **is** the operating system. What follows is how the kit is bound here, how to
write a case, and how a function gets its Tier 3 ratio.

The mode itself is documented kit-side: `tools/recreate_kit/README.md` ("ROM mode") and
`TRAP_MODEL.md` ("ROM mode — the model that is switched OFF"). This file is the project's half.

## The image in ROM mode

| region | what is there |
| --- | --- |
| `$000000..$0fffff` | the **post-boot RAM snapshot** — 1 MB of a real machine, `build/boot_ram.bin` |
| `$ff0000..$ffffff` | the I/O page: decoded by the oracle's memory callbacks, never served from the image |
| `$fc0000..$feffff` | the **ROM**, mapped at its own base and **read-only** — a store is dropped and counted |
| everything else | zero, and off-image: a read answers 0, a write is dropped |

`image_size = 0x1000000` — the whole 24-bit address space, as a 16 MB `bytearray`. The whole of it
except the oracle's stack band is compared byte for byte on every case, the ROM included.

There is no `prg`, no `load_base` and no relocation: a ROM is linked for the address it answers at,
so the addresses in `include/addrs.h` are simultaneously machine addresses, Ghidra addresses and
image offsets.

**The TOS trap model is not installed.** A `trap #13` inside a ROM function is taken through the
image's own vector table by Musashi's exception processing, into the ROM's real handler. That also
means the kit's poked-input block, its Malloc arena and its staged-file window cannot be reached by
anything — the claim is re-tested after every RUN against the total number of traps the model served
(`emu._vet_rom_mode_is_modelless`), and the builders that stage that state (`console_key`,
`psg_regs`, `stage_files`, …) are refused outright.

`image_size` is therefore free to be the whole address space, but **os.h's `OS_IMAGE_SIZE` must
equal this machine's RAM** — it is the bound the CANDIDATE's kit sources use for every image access,
so `0x100000` here is the 1 MB machine and not a coincidence. `harness._vet_rom_memory_map` refuses
a binding where the two disagree, and checks the `stack_top` band lies inside that RAM.

**An I/O byte no model serves REFUSES the case, and the remedy is a declaration the case writes
itself.** For a game the silent 0 an unmodelled I/O read answers was a small surface; for an
operating system it is a much larger hole, so the oracle counts such a read and
`harness._vet_rom_io_reads_are_modelled` refuses the differential by address. The declaration that
answers it is `io_seed={0xff8260: 0x02}` — the DECLARED I/O MAP (`TRAP_MODEL.md`, Phase 15), which
takes any byte of the page and routes the named models' own addresses to them — so `Getrez`
(`$ff8260`), `Physbase`
(`$ff8201`/`$ff8203`) and `Setcolor` (`$ff8240`+) are reachable by SAYING WHAT THE MACHINE HELD,
which is a claim in the case rather than a change to the kit.

**A register a routine WRITES and then READS BACK is declared `write_through`**, which is the same
kind of claim one step further: the case says the register latches what is stored and reads it back
unchanged, and both cores then serve the byte the run itself wrote. It is what makes `Mfpint` (whose
enable half re-reads the IERA and IMRA its disable half cleared a bit of), the MFP timer programmer
(`$fc260e`, which writes the reload byte and re-reads it until the 68901 agrees) and `Rsconf`'s baud
arm ordinary differentials rather than slices and halts. `test/mfp.py` carries the claim register by
register — including the two pairs where it holds only because every store these routines make is a
pure clear (`TRAP_MODEL.md`, Phase 15, "The honest limit of a write-through byte").

**A register a store does NOT reach is declared `store_not_reached`** — an absent device: every read
answers the declared byte and the store leaves it neither latched nor stale. It is the plain ST's
battery clock: the probe at `$fc4c0c` writes its pattern into no chip and reads back what the case
declares, so GEMDOS's `bcs` at `$fc5096` (`gemdos_resync_clock` a no-op) is an ordinary differential
(`test/gemdos_process.py`'s `plain_st`; `TRAP_MODEL.md`, Phase 15, "The not-reached arm").

**A register whose two successive reads must DIFFER is declared as a LIST**, one byte per read —
`io_seed={0xfffa01: [0x00, 0xff]}`, the DECLARED SEQUENCE (`TRAP_MODEL.md`, Phase 16). That is what
makes the ACIA handler's TWO-PASS entry a case at all: its loop asks the MFP after every pass whether
either 6850 still wants service, and no constant can say "asserted, then idle". A read PAST THE END
of a list is refused on both shores rather than served the last byte again.

What stays out of reach is the TRANSACTION: a register whose next answer depends on something the run
itself did — an FDC command written to `$ff8606` deciding what the next read of `$ff8604` means.
`test/test_boot_snapshot.py` drives both halves of the declared/undeclared pair
on a planted `move.b $ffff8260,d0`, and `test/test_xbios_getrez.py` is the first real function held
to it.

## The snapshot

```
make snapshot                       # capture build/boot_ram.bin (~15 s; emulation is real time)
python tools/boot_snapshot.py --twice   # capture twice and report exactly what differs
```

`tools/boot_snapshot.py` boots the **original** ROM in headless Hatari on a fixed machine —
`--machine st --memsize 1 --monitor rgb --sound off`, a blank 720 KB floppy built by
`tools/st_build.py` in drive A: — and dumps the first megabyte of RAM.

**The stop point** is the ROM's own vertical-blank handler (`$fc06de`, the `addq.l #1,_frclock` the
`$70` vector points at) at vertical blank 901, with the desktop up and idle. One exact instruction,
at a fixed count of vertical blanks from power-on; the tool reads the PC out of Hatari's register
dump and checks it against the vector table in the snapshot itself, so a capture that stopped
elsewhere fails rather than becoming a snapshot of an arbitrary instant.

*Why not the desktop's first `evnt_multi`*, which would be the natural anchor: Hatari's breakpoint
expressions dereference memory only one level deep, so `(pc).w = $4e42 && d0 = $c8` can say "an AES
call" but not *which* AES call — the opcode is two levels down, in `control[0]`. And, decisively,
once the desktop is up and nothing is typed it **blocks inside `evnt_multi` and makes no further AES
calls at all**: a breakpoint armed after any settling period never fires (measured — a 90-second idle
run of exactly that shape timed out at the desktop). The first `evnt_multi` is an instant *during*
start-up, not after it.

Hatari prints no warnings about this ROM; `log_faults()` is checked on every capture and the boot is
clean.

### What two captures disagree about — the MASK

Measured over three independent boots: **1,929 bytes of 1,048,576 (0.18%)**, and *not* the clocks.
`_hz_200`, `_vbclock` and `_frclock` are bit-identical — the stop is at a fixed vertical-blank count
and Hatari's timing is cycle-driven — and so are the whole screen, the 256-entry vector table, every
system variable, the GEMDOS buffers and the desktop's data.

What moves is the **phase of the AES's and the desktop's idle work** at the instant the vertical
blank interrupts it: the three boots stopped with different `D0/D7/A0/A6/A7`, and what differed was
the dead stack below each stack pointer plus the scratch those routines churn.

| region | what it is |
| --- | --- |
| `$0009ff` +5 | OS scratch below the Line-A variables |
| `$001464` +0x1ce | OS BSS scratch / a dead stack frame |
| `$0074c0` +0x54 | OS BSS scratch |
| `$008930` +0x2d0 | the supervisor stack, below ISP |
| `$009488`, `$009fa5`, `$00a19b`, `$00a771` | AES scratch (0xc4 / 0xcf / 0x79 / 0x6d bytes) |
| `$00c7e1` +7 | the AES process structure A5 points at |
| `$0f7fa2` +0x12 | the desktop's stack, below `_memtop` |

`MASK` in `tools/boot_snapshot.py` is the union over the three pairwise comparisons, coalesced across
gaps of 0x100 bytes — deliberately wider than any one pair's difference.

**The mask is what those three boots showed, not a bound — "bit-identical outside it" is false in general.** Over
three later captures 32 bytes outside it moved (`$1459` +11, `$8920` +14, `$9fa1` +3, `$a075`, `$a098` +4, `$a24a`
+2, `$c7e9`), a fourth showed `$754e` +2, `$95ba` +4, `$9707`, `$1662` +2, and `savptr`'s frame lies at `$93a` or one
46-byte frame lower: the same phase-of-the-idle-work class at the edges of the regions above. The mask and the
capture are unchanged; what follows from it is the rule — every test holds over a FRESH capture (`make gates FRESH=1`
proves it; a default gate is served the kept one, "`make gates`" below), and a number a capture decides is derived,
never pinned. A fresh SNAPSHOT is vetted before it is kept (`tools/vet_snapshot.py`, the snapshot's rule): Hatari's
floppy starts each boot at its own rotational phase, and about one capture in eighteen (3 of 54 measured, 2026-10-15)
leaves another start-up's residue in a dead slot of the screen manager's live frames, which the suite refuses.

**Two captures are never bit-identical, so anything that HASHES across trees pins one file.** A row, a
scenario or a derived machine is a reproducible object PER SNAPSHOT: the same sources over the same
`build/boot_ram.bin` give the same bytes, and a fresh capture gives others (451 bytes between two made three
days apart). A comparison of row hashes, scenario hashes or cached derivations between two trees — a review's
"did any pre-existing row move?", a mirror built from `git archive`, which has no `build/` and so captures its
own — must first COPY one `boot_ram.bin` into both and check its `shasum` after every run. Measured the hard
way: a HEAD tree with a fresh capture showed 48 "moved" rows of 1,511; over one snapshot, 0.

**No case may depend on a byte in there**, and that is a surface rather than a rule:
`test/test_boot_snapshot.py::test_no_verified_function_depends_on_a_byte_the_capture_does_not_reproduce`
fills every masked region with pseudo-random bytes and re-runs every verified function's
differential. **A function added to this project must be added to that case.**

## The pre-init machine and the ROM's own boot

Band 5's subject is what the snapshot lies AFTER — the AES's init, the accessory loader, the shell — so it has two
more kinds of machine, both made by ROM runs and neither by a poke (`tools/preinit_snapshot.py`,
`tools/accessory_disk.py`, `test/aes_boot.py`, `test/test_aes_boot.py`).

```
make preinit        # build/preinit.bin      — the snapshot's machine stopped at gem_entry, blank floppy     (~4 s)
make preinit-acc    # build/preinit_acc.bin  — the same stop, the test accessories' floppy in A: from power-on (~4 s)
make preinit-acc7   # build/preinit_acc7.bin — the same stop, SEVEN test accessories in the drive (band 5 wave 3)
make preinit-inf    # build/preinit_inf.bin  — the same stop, the blank floppy plus the ROM's default DESKTOP.INF (wave 4)
make preinit-files  # build/preinit_files.bin — the same stop, THE FILES DISK: files, a folder, a program (band 6 wave 0)
python tools/preinit_snapshot.py --twice          # capture twice, report what differs (exit 1 on a byte outside the mask)
make preinit-twice  # ...that, for ALL FIVE machines, into build/preinit_twice/ (never over a capture): `make gates` runs it
python tools/preinit_snapshot.py --cross-check    # OPT-IN: the accessory machine against a real Hatari boot
```

**A pre-init machine** is Hatari stopped by `b pc = $fd9eca` — `gem_entry`, before one instruction of GEM — on the
snapshot's own machine (arguments, ROM and blank disk read from `boot_snapshot`, which is untouched). The file is the
megabyte of RAM, THE REGISTERS (PC `$fd9eca`, SR `$0300`: user mode; both stack pointers; every data and address
register zero but D0 = A6) and the shifter's palette and resolution byte as the debugger reads them. The capture is
refused unless the PC is the dump's own `exec_os` and the CPU is in user mode. The files are prerequisites of
`make test` / `guarded` / `gates` (the third, `preinit_acc7.bin` with `build/acc/ACC7DISK.ST` from
`tools/accessory_disk.py --seven`, since band 5 wave 3: seven test accessories in the drive from power-on, of which
the ROM loads six — it is not among `REGISTRY_READS`: no registered row is made from it); their names are outside every pattern of `derived.py`'s tree key, and they have a
content stamp of their own (`build/preinit_inputs.txt`), so neither capturing them nor an edit to their constants
ever re-captures the snapshot or moves a kept derivation.

**A booted machine** is the ROM's OWN `gem_entry` run in the oracle FROM a pre-init machine — entered with the
capture's whole register file, in user mode, on the capture's stacks — to THE DESKTOP'S FIRST IDLE: the first arrival
at idle's poll with nothing ready, nothing woken, no fork queued. GEMDOS, the BIOS, the XBIOS, the VDI, Line-A and
Line-F are the image's own code through the image's own vectors. `desk_machine()` boots the blank disk's capture
(593,055 instructions since D4 P5b's floppy through the model); `accessory_machine(first, second)` the accessory disk's (733,796 for the quiet pair), each
accessory in its mode. Kept derivations (`derived.kept`), keyed by the pre-init machine's CONTENT: 0.25 s / 0.59 s
cold, 11 ms served.

**What the oracle serves for that run — the device model** (a boot that meets anything else is refused by name):

1. **The floppy, at the ROM driver's entries — in a continued run** (a boot's own floppy runs through the FDC model,
   the sub-item below): the addresses the machine's own `hdv_bpb` / `hdv_mediach` /
   `hdv_rw` hold and — for a drive's window, since band 5 wave 4 — XBIOS `Floprd` at its own routine (read out of
   the XBIOS dispatcher's table through the machine's own vector). The run is stopped there and answered: `Rwabs`
   and `Floprd` copy sectors between the caller's buffer and a 720 KB image held OFF the machine; `Mediach` says
   UNCHANGED unless the desk FORCED a change — before it opens a drive it reads the boot sector by `Floprd` and
   calls `Rwabs(0, NULL, 2, 0, drive)`, which the ROM's driver takes as "store the count as the drive's
   media-change mode" (the byte `$755a`, `$fc12e2`) —; `Getbpb` rewrites the drive's record off the disk in the
   drive (the bytes that differ: none for the disk the machine logged in), lays the boot sector in the driver's
   buffer and ends any change — no boot asks one; the desk's forced change, the disk copy's source, a disk the
   formatter rewrote and drive B:'s first log-in do (band 6 wave 4). `Rwabs` maps a record through the drive's record
   (its sectors a cylinder and a track: a single-sided disk lies on the medium's first side), answers E_CHNG and moves
   nothing for a flag under 2 on a drive held CHANGED (`$fc12f8`), and — where `_fverify` (`$444`) is set, as on
   every capture — leaves after a write what the ROM's verify leaves in the driver's buffer `$16da` (the zero word,
   the last record written at `$18da`). The disk served must be THE DISK THE CAPTURE BOOTED WITH — the driver's own
   record must hold its BPB, its geometry and its serial, or the boot is refused. The driver's private scratch and
   timers are not advanced; no hardware register is declared for any of it.
   - **The floppy through the kit's FDC model** (D4 P5b, R-P5-1 decision 6a): a boot `booted` makes answers no driver
     entry — nor, since D4 P5c1, the stack battery's door and start-up runs (`aes_stack._door_run`, `_start_up_run`)
     or a pass `aes_ourboot.watched_over` runs from the pre-init stop: all four arm the model through ONE helper,
     `aes_boot.ThroughTheModel` (the vets-only `Floppy`, the seeds, `arm()`, `left()` refused by name,
     `where_it_stands()`: the carry and the FDC ledger's count at a stop; the caller disarms in its `finally`). A
     kept `aes_ourboot.Stop` holds THE CARRY there (`Stop.carry`), which `noise_proved` runs on from — refusing by
     name a noised run whose FDC ledger between the two stops is not the plain run's. SINCE D4 P5c2 NO RUN ANSWERS
     THE FLOPPY AT THE DRIVER'S ENTRIES. This covers every run continued from a machine: `continued`, `served` (with
     `watched_over`'s served-door passes), `aes_trapdoor`'s and `aes_loader`'s runs, and the test-local runs. Each one
     arms the model through `aes_boot.continued_through_the_model`:
     - It starts from THE CARRY THAT MACHINE HOLDS (`carry_of_the_machine`: its `port_a`, its `fdc_chip`).
     - Its disks are lent WRITABLE as bays: drive A:'s, and drive B:'s where the machine holds one
       (`with_a_disk_in_drive_b`). They are written back as the run left them (`ThroughTheModel.disks()`).
     - It carries the FDC ledger, the chip and port A out.
     - `Boot.floppy` is `()` for every run.
     - The desk's Format and Copy each run as one run, under the two NAMED budgets `aes_desk.FORMAT_INSNS` /
       `COPY_INSNS` (R-P5c-2).
     - A disk in drive B: is labelled `DRIVE_B` on a run whose FDC ledger commands drive 1 (`commanded_drive_b`).
     - THE_FORMATTER is gone (D4 P5c3): no run answers Flopwr or Flopfmt, and `aes_boot.Floppy` has no answer for
       them. Its vets stay for every run (`ThroughTheModel.vetted`), and its Floprd stays as B6's cross-check
       reference (R-P5c-2).
     - W6-R9's device battery (`test_aes_devices.py`) runs the ROM's own Getbpb, Mediach, Rwabs (the forced change and
       E_CHNG), Floprd, Flopwr and Flopfmt in place, through the model, from the carry the machine holds
       (`_run_through_the_model`, `_the_boot_it_left`). The Getbpb latch limit is retired: the ROM's Getbpb copies the
       write-protect latch, and the battery pins that copy. Each case holds the whole RAM against the RAM it entered
       with, the lower driver's own variables `[$9f6, $a54)` derived from the frame, none masked.
     - `aes_boot.Floppy`'s Getbpb, Mediach and Rwabs stay as stand-ins for their unit callers (w4's `Driver`,
       `test_aes_boot`, `test_aes_desk_ours`). The stand-in Getbpb DIFFERS from the ROM's on the write-protect latch
       (it stores UNCHANGED, the ROM copies the latch and goes MAYBE), pinned by name (R-P5c3-2). Its Rwabs answers
       reads alone and refuses a write by name (tested): a write runs the ROM's driver.
     - An empty drive B: (the ROM's Getbpb or Flopwr) is refused at the run's budget, standing in the driver's D7
       wait `[$fc1dde, $fc1dec)` (R-P5c3-1, extending R-P5c2-2). Running it to its E_SEEK is D3's.
     - Since D4 UD2b (R-UD-8), every case of a call ours ports runs on both shores: Getbpb's log-ins and latch, drive B:
       empty, and the forced change. On our shore (`ours_own`) our floppy driver is laid in the machine for that one
       call, the case is held exactly as on the ROM's, and the call is held to the ROM's actual run
       (`ours_held_to_the_rom_s`). A run of ours that reaches the AES's critical-error alert is refused by name at
       crit_err, because the alert draws through the VDI, whose text ours lies over. The refusal's negative is a
       labelled one-drive staging (R-UD2b-1): `_nflops` = 1, Getbpb of drive B:, which reaches the same alert from the
       ROM's swap on the ROM's shore and from ours ($fcc52c, pinned) on ours.
     - Since UD3b the whole upper driver is ours (floprw `$fc1340` and getiword `$fc1714` included): the single-sided
       map, the verified write and the forced-change chain run fully ours on our shore; `STILL_THE_ROM_S` is retired.

     GEMDOS's Mediach and Rwabs run
     as the ROM's own upper driver, and the ROM's lower driver runs on BOTH shores (our driver's laid span
     `[$fcc400,$fcd3d2)` is VDI text in an AES run). THE CARRY into a capture is derived per disk
     (`boot_launch.carry_at_gem_entry`, R-P5-2: the ROM's B4 launch on that disk from the mid-boot capture with B6's
     carry), KEPT itself by the mid-boot machine's content and the disk's, and passed to the kept `_booted` as an
     argument: a boot already kept runs nothing. The records each boot reads are decoded from the DMA chip's stores
     and held in order (`aes_boot.records_read`, `fdc_register_stores`). `Boot.fdc_events` / `fdc_chip` / `port_a`
     hold the ledger and the carry; `continued` carries the ledger, the chip and port A. The FDC/DMA register stores
     join the boot's off-image stores, pinned by value (R-P5b-2).
     The noise test's inside rule names ONE exception (R-P5b-3): after a disk read, drive A:'s last-access stamp
     `$9fc..$9ff` equals that run's own `_hz_200`.
2. **The blitter probe's bus error.** XBIOS `Blitmode`'s probe (`$fc0f1a`) touches `$ffff8a00` behind a bus-error
   vector; the oracle's CPU takes no bus error and the read is of an unmodelled I/O byte. The run is stopped at that
   one instruction (`$fc0f34`) and the exception taken as a 68000 takes it: the 14-byte group-0 frame pushed, the PC
   from vector 2, no data register touched. What that buys is the machine's own path through the probe, not its
   answer — this call (`Blitmode(-1)`) discards it.
3. **The shifter, by declaration**: the sixteen palette words (`vq_color` over every pen; they land in
   `LINEA_REQ_COL`) and the resolution byte (twice), each as the capture read it out of Hatari.
4. **The keyboard ACIA's status**, by the kit's own model: seven polls, one before each of the seven IKBD bytes the
   mouse set-up sends (`$08`, `$0b 1 1`, `$10`, `$07 0`), which are dropped as every off-image store is.
5. **One interrupt, the horizontal blank.** `gem_main`'s `sti` is `andi #$f8ff,sr`; on the machine the ROM's HBL
   handler then raises the interrupted mask to 3, which is why every SR the AES saves reads `$23xx`. One level-2
   interrupt is held pending for the run (`m68k_set_irq`), taken through the image's vector, served by the ROM's
   handler. Every boot takes exactly one.
6. **The devices of band 6 wave 4 (ruling W6-R9: DECLARED AT THE DRIVER'S ENTRIES, NOT POKED)** — each answers what
   no hardware here does, and every run it answered NAMES ITS CLASS in `Boot.devices` (`THE_FORMATTER`, `DRIVE_B`,
   `THE_PRINTER`), never silently. SINCE D4 P5c2 THE FORMATTER and DRIVE B:'s answers are the FDC model's: no entry
   is answered. `DRIVE_B` labels a run that commanded drive B:, and THE_FORMATTER is retired from every run. D4
   P5c3 deleted its answering methods (`Floppy.formatter`, `_flopwr`, `_flopfmt`): `Floppy.served_at` is the four
   entries, and the stand-in's Rwabs answers reads alone (R-P5c3-2).
   - **DRIVE B:** — the ROM's OWN TWO-DRIVE PATH (`_nflops` is 2 on every capture: the one-drive swap `$fc1ebe` is
     not taken). `with_a_disk_in_drive_b(machine, disk)` makes a machine with a second image there (`Boot.drive_b`,
     the image as each run leaves it), refused where B: holds one or was logged in; the ROM's driver reads and
     writes drive 1 through the model. Drive B: was never LOGGED IN on any capture, but the boot did touch it
     (its access time is stamped): "the same machine to the byte" is not measured — hence the label.
   - **THE PRINTER** — a machine's, not every run's: `with_a_printer_on_line(machine)` sets `Boot.printer`, and a run
     continued from it is served the MFP's GPIP with BUSY clear and stops at the port transaction's first
     instruction (`PRINTER_SEND`, `$fc20cc`), where the byte is kept (`Boot.printed`) and the driver's own answer
     (sent) handed back. Every GPIP read of such a run must be a BUSY poll before a byte, one a byte, or the run is
     refused by name (`devices_answered`: the ROM reads that byte at its RS232 handshake, its monitor detect and the
     FDC's done line too); on a machine with no printer the GPIP is declared by nothing and the kit refuses its read.
     Through the FDC model (D4 P5c2, ruling R-P5c2-1 "A + value check"), every GPIP read is the model's: on a
     printer machine the model's GPIP seed is the printer's port byte (bit 5 the model's), and `devices_answered`
     counts as printer polls the ledger's polls that saw the FDC's line NOT asserted (`gpip_polls_unasserted`). Each
     must read exactly the printer's byte (`gpip_bytes_unasserted`), or the run is refused by name.
     The BIOS driver's FIVE-SECOND HOLD-OFF (`$fc209a`: `_hz_200 - $e84 < 1000` answers "not ready" without polling,
     and stamps the time) is the ROM's and runs as such: TIME PASSES at an idle only by a reception,
     `aes_boot.ticked(n)` — n ticks of the system timer, each through Timer C's handler as a click's are.
7. **A LABELLED CLASS OF DISK: THE CARTRIDGE'S LINE A DRIVE** (band 6 slice F3's fix pass; the user's ruling of
   2026-10-21, "price via INF class"; `aes_boot.THE_CARTRIDGE_A_DRIVE`). Not a device and not a poke: the DESKTOP.INF
   disk the fourth capture logged in, its default text's cartridge line `#C 01 06 00 FF c CARTRIDGE` retyped `#M` —
   ONE BYTE of the file, patched in the image as the `#E` pairs are (`accessory_disk.with_the_cartridge_line_a_drive`:
   the serial, the FATs and the root the same bytes, so the floppy model's vet takes it as the disk the machine logged
   in; `aes_boot.cartridge_drive_disk()`). The ROM's own boot reads it, and THE ROM AS IT SHIPS keeps the line as a
   drive icon lettered 'c' — its reader drops a drive line lettered uppercase 'C' alone where the map has no C:
   (`src/desk/deskapp.c` drive_line_kept) — and opens that drive without drive_check (`src/desk/desksupp.c`
   aes_do_dopen skips it for the cartridge's letter): pn_active's cartridge arm, cart_sfirst / cart_snext (and cart_init
   / cart_find), the port 0 on the oracle — no cartridge, the chain's end. A ROM bug, pinned as it ships
   (`test_desk_util.py`). The class is SAID IN THE NAMES of its machine (`aes_desk.CARTRIDGE_A_DRIVE`) and its one
   chain (`aes_desk.CARTRIDGE_OPENED`, "c: opened (LABELLED: F3 THE CARTRIDGE'S LINE A DRIVE)"), so every row and case
   at its arrivals carries it in its id. A cartridge PRESENT is still no machine of the model's (`test_aes_cart.py`,
   OWED: the kit's port). Its rows (plain, `through`): pn_active's 'c' arm 0.44, cart_sfirst 0.31, cart_snext 0.35.

NO OTHER INTERRUPT IS DELIVERED: nothing between `gem_entry` and the first idle waits on a clock. **No time passes** in
a booted machine — its clocks are its pre-init machine's, and `colorptr` (`$45a`) is still pending: the first
vertical blank delivered to one loads the palette.

**Why the disk is in the drive from power-on, and not a RAM disk.** `Pexec` hands a program the LARGEST free block and
CLEARS it; at the accessory loader's `Pexec(3)` that is all of free memory, a staged RAM disk and its stubs with it
(measured: the run left the rails). So the disk is a device off the machine. And it is NOT swapped in at `gem_entry`:
a first version did that (Mediach "changed" once), and against a real boot 821 bytes differed — GEMDOS's two sector
buffers, its directory records, each basepage's current-directory byte. With the accessory disk in Hatari's drive
from power-on, GEMDOS's cache and the driver's record are the real ones. One capture serves every mode pair because a
mode is one word inside an accessory's own cluster: `accessory_disk.disk_of` builds the image from the UNPATCHED file
(so `st_build`'s content-derived serial is one serial) and patches the word in the image — every byte outside the two
mode longwords is equal for every pair of the modes any battery boots (a test, which reads the modes off the batteries' own machines).

**The test accessory** (`test/acc/testacc.S`, linked by `test/acc/acc.ld`, wrapped by `atari/mkprg.py`): `appl_init`,
then a wait for ever. `QUIET` waits in `evnt_mesag`; `FIND` does `appl_find("TESTACC2")`; `WRITE` an `appl_write` of
16 bytes to what was found (or to pid 0, the desk); `MULTI` waits in a six-way `evnt_multi` — for TWO clicks with `DOUBLE` (band 5 wave 2: a second process in a
multi-click button wait beside the desk, which is what brings the AES's count of them, gl_bpend, above 1). It keeps every answer of
the AES in its own DATA, which a test reads through the basepage the PD names. SINCE BAND 5 WAVE 1 (the screen
manager's handlers need a window with gadgets and an entry of the desk menu, and both must be a real process's own
calls): `REGISTER` does `menu_register` (an entry of the desk menu, which the screen manager answers with AC_OPEN);
`HIDE` answers that AC_OPEN with `menu_bar(0, 0)` (the one way a machine comes to have no menu while its screen
manager runs); and `with_a_window(kind, mode)` makes it `wind_create` a window of GEM's gadget bits `kind`, name it,
give its sliders a size and a place, and `wind_open` it before the wait — at a rectangle of its own by its id, so two
accessories' windows overlap and each keeps its gadgets in view. It answers no message: what the screen manager sends
it is read and dropped. A MODE IS A LONGWORD of the accessory's text (`acc_kind`, then `acc_mode`), patched in the
image as the word was: the disk is still one disk to the machine whatever the pair (the test, over every mode a
battery's machine uses). THE FILE IS 1,010 OF THE 1,024 BYTES OF ONE CLUSTER — `accessory_disk.disk_of` asserts it fits,
and `file_at` assumes one: 14 bytes of room before a mode more needs that generalised.

**How the machines relate to the boot snapshot.** `desk_machine()` is the snapshot's own boot met at its FIRST idle
instead of nine hundred vertical blanks on: the vectors, the whole TPA (but the Line-F mask word and the AUTO
runner's ABANDONED STACK — 128 bytes derived from the machine's own pointers, dead on both shores), both processes'
PDs and saved contexts, the lists and the screen are equal, and that is a test. Byte for byte they differ in 369–425
bytes, 56–62 outside `boot_snapshot.MASK` — clocks, `colorptr`, the floppy's VBL words, `savptr`'s last frame,
interrupt frames left on stacks, a few tick-driven AES words — which is NOT pinned: a capture's phase decides it.
`accessory_machine()` is the desk's plus its accessories (same static PDs, same CPU registers, same screen).

**`--cross-check`** (opt-in; no suite or gate runs it) boots the accessory disk in Hatari to the desktop by the
snapshot's own procedure and prints what the accessory machine differs from it in, outside both masks. Measured
2026-10-09, the quiet pair — 109 bytes in 14 runs, none of them a process, list, basepage or GEMDOS record:

| where | bytes | what |
| --- | ---: | --- |
| `$45b` | 3 | `colorptr`, still pending |
| `$92e` | 6 | `savptr`'s last frame |
| `$a4a`, `$1696`, `$16ab` | 2 + 1 + 21 | apparently the real driver's scratch from the sectors it read (inferred) |
| `$8920`, `$8c00` | 14 + 10 | dead frames: `gem_entry`'s first stack, the dispatcher's |
| `$954d` | 5 | the tick glue's stack (no tick ran) |
| `$9f5f`, `$a318`, `$a759` | 70 + 5 + 23 | interrupt frames in the static UDAs' stacks |
| `$11bb4`, `$11bca` | 4 + 5 | the same, in the second accessory's UDA |
| `$cc45` | 1 | the Line-F mask word |

**Capture-phase facts, and the second mask.** Unlike the snapshot, a pre-init capture's CLOCKS move: it stops at an
instruction, and when the boot reaches it depends on the emulated disk's rotation (`_hz_200` 396..450 over eighteen
captures). `preinit_snapshot.MASK`: `_vbclock`/`_frclock`, `_hz_200`, the floppy VBL service's words (EXACTLY `$9f9` and `[$9fb,$a08)`,
`preinit_snapshot.FLOPPY_VBL_FIELDS`, one source for both masks: drive A:'s write-protect latch `$9f8` is HELD since D4
P5a — R-P5a-2: the ROM's Getbpb reads it at `$fc1156`, and B4 runs that Getbpb from the mid-boot capture — and drive
A:'s write-protect-SEEN byte `$9fa` since D4 P5b — R-P5b-1: the ROM's Mediach reads it at `$fc11aa`, and every AES boot
runs that Mediach from the pre-init capture; the mid-boot mask holds both too), the
timer-C divider, GEMDOS's 20 ms accumulator, `GEMDOS_TIME`, the 50 Hz millisecond count, and THE FOUR STACKS THE
BOOT RAN ON, EACH DEAD AT THE STOP (the machine stops in user mode at the launched program's first instruction) and
each masked TO ITS TOP, the top read off the ROM and the capture's own registers:
GEMDOS's own (`$1455`..`$16ce`: `movea.l #$16ce,sp` at every `trap #1`); the BIOS's own (`$745a`..`$755a`: the ISP
at the stop, the address the AUTO runner reloads); THE AUTO RUNNER'S ABANDONED STACK (`$ca82` +128:
the BIOS's AUTO runner searches `\AUTO` in supervisor mode on a stack at the top of its own basepage, then abandons
it — `$fc0d42 lea $755a,sp` — so whatever an interrupt pushed there stays; one capture set in six of a gate had a
level-6 frame in it, which made the family test red until the span was left out and noise-proven); and the launched
program's, under the context GEMDOS laid for it (`$f7ec6`..`$f7fc6`). WHAT THE BYTES ARE: frames of the interrupts
the boot took — a vertical blank's floppy service with an MFP interrupt inside — and how deep, and on which stack,
is each boot's phase. Until band 5 wave 4's fix pass the mask held the bytes eighteen boots had SHOWN (`$74b8` +$5e,
"the floppy driver's scratch"; GEMDOS's stack to `$1676`), and `--twice` failed on the fourth capture: about one
capture in twelve OF EVERY DISK takes the same nest twelve bytes deeper (`$74b0..$74b7`); one in 240 takes a vertical
blank AT gem_entry's FIRST INSTRUCTION, between GEMDOS's `rte` and the breakpoint, whose handler's saved registers
overwrite GEMDOS's context of the BIOS's Pexec (`$7516..$7551`); one in 240 takes it while GEMDOS's launch stands
on the new program's stack (`$f7fa2..$f7fb3`). `test_aes_boot_w4.py` holds every capture to the three tops and holds
that nothing was ever stored for 256 bytes below either floor (a deeper nest is named, not met as a diff);
`make preinit-twice` holds two fresh captures of each disk equal outside the mask (40 of 40 on the day it was made).
Registers, palette and every byte outside it agreed
in all eighteen — but two regions were first seen at the tenth and twelfth capture, and three more at the fix pass's
count; under today's mask NO BYTE DIFFERS between two kept captures of one disk image (87 of the blank disk, 23 of
the seven-accessory one, 30 of the DESKTOP.INF one; the accessory disk's 89 differ in their disks' own serial and
directory stamp alone, four builds of it) — measured, not proved: no test depends on its completeness. What IS a test: booted from a pre-init machine whose every masked byte is NOISE,
the ROM takes the same instructions to the same registers and the same machine outside the mask.
**`boot_snapshot.MASK` is not complete either**: over three fresh snapshot captures 32 bytes outside it moved
(`$1459` +11, `$8920` +14, `$9fa1` +3, `$a075`, `$a098` +4, `$a24a` +2, `$c7e9`), and a byte-exact comparison against
the snapshot went red on a fresh capture — hold a relation to the snapshot by STRUCTURE (pointers, lists, contexts).

**The API** (`test/aes_boot.py`):

```python
aes_boot.preinit(); aes_boot.accessory_preinit()          # the two PreInit(ram, registers, io)
aes_boot.desk_machine(machine=None)                        # Machine
aes_boot.accessory_machine(first=QUIET, second=QUIET, machine=None)
aes_boot.booted(preinit, disk, until=None)                 # the kept derivation -> Boot (ram, registers, ledgers);
                                                           # `until`: stopped at the boot's first arrival at a ROM address
aes_boot.accessory(); aes_boot.accessory_disk_of(*modes); aes_boot.blank_disk()
# a Machine: .ram .registers .boot .pokes ({0: ram}) .image() .waiting() .named(name) .static_processes()
#            .static_uda_bytes() .allocated_accessories() .free_events() .results(process) .accessory_word(...)
```

A row over the accessory machine is run as over the snapshot — its megabyte is the case's pokes. The worked example
(in the suite, both shores): fpdnm finds the second accessory only by its walk of `$c6b2[]`, the arm no machine
before this one reached.

```python
booted = aes_boot.accessory_machine()
staged = case.merge_pokes(aes.leaf_machine(booted.pokes), pp.name_pokes(b"TESTACC2"))
assert pp.run(pp.FPDNM, (pp.NAME_AT, 0), staged).long_answer() == booted.named("TESTACC2").pd
```

CONTINUING A BOOTED MACHINE FROM ITS IDLE WITH INTERRUPTS is built since band 5 wave 1 (`test/aes_gemctrl.py`, next
section: the ROM's dispatcher run from the machine's idle, real mouse packets at its idles and polls, to an arrival).
A MACHINE'S POKES THERE ARE NOT `{0: ram}`: a megabyte in one run covers the harness's own window of free RAM — Tier
3's blob, the staging band, the run's stack and its argument frame (`abi.FIRST_ARG`, which Tier 3 reads BY KEY) — so a
row's machine is the megabyte WITHOUT that window (`aes_gemctrl._as_pokes`: `[0, bench_base)` and from the stack
band's top up, the window held empty below the band where the machine is made, and empty in the snapshot too).
The register entry, the bus error and the IRQ reach Musashi's `m68k_set_reg` / `m68k_get_reg` /
`m68k_set_irq` through `emu._LIB` — accepted for now; a kit accessor is owed.

### The ROM's side of wave 4's machines — the fourth capture, THE SERVED DOOR, the our-boot premises, THE SCAN

Band 5 wave 4's slice M (`test/aes_boot.py`, `test_aes_boot_w4.py`): everything here is a machine THE ROM makes.

- **`make preinit-inf` — the fourth capture** (`aes_boot.inf_preinit`, `inf_disk_of`, `inf_machine`;
  `tools/accessory_disk.py --inf`): the blank disk plus the ROM's own default DESKTOP.INF (cut out of the ROM), its
  `#E` pairs patched in the image. It is what reaches the `#E` reader's file arm, its parse and app_reschange. TWO
  resolution pairs are accepted (`RESOLUTIONS_THAT_BOOT`): `10`, the booted device — no change —, and `11`, which
  asks ANOTHER device than the booted one: app_reschange's "changes" arm runs and the machine still boots (gsx_init
  re-derives the device from the workstation it opens). EVERY OTHER PAIR is refused by name: such a boot leaves the
  device model (it waits for a vertical blank no boot delivers).
- **A DRIVE'S WINDOW** is in `continued`'s reach (the device model's item 1, above): a double click on a drive's icon
  runs the desk's Floprd / forced change / Getbpb / reads. `ub_trampoline` arrives only in the TEXT view (`#E 9B`),
  once per item; `continued` watches its arrivals (`trampoline_stops`), and the desk's USERBLKs — where the desk
  copies `$8c32` — are WALKED from the machine (`aes_event.userblk_slots`), a registry slot family as a program's
  first-entry frame is.
- **THE SERVED DOOR** (`Boot.served`, `aes_boot.served(boot, answer, until=, calls=())`; ruling W4-R6): deskmain or
  one of the desk's four built-ins (`SERVED_ROUTINES`, each held to the shell's one Line-F call of it) ANSWERED AT ITS
  ENTRY — the run stopped there, D0's word set, returned to the shell — and run on to `until`. A LABEL THE MACHINE
  CARRIES (a `Served` each: the routine, the answer, the ROM routines called over the stopped machine first — a
  real `shel_write`, never a poke), through `continued` too: a labelled argument class, the only road to
  gem_main's teardown, gem_entry's second pass and sh_main's launch pass. A THIRD KEPT DERIVATION THAT CAN RUN A
  BLOB (with `booted` and `continued`), keyed by the `Boot`'s content. Refused by name: a boot not at a served
  entry, user mode, a caller that is not the shell, an answer that is no word, an idle or a second arrival before
  `until`, `calls` on a takeover machine, and a door the teardown gave back.
- **THE OUR-BOOT MACHINE'S PREMISES** (`vet_ours_can_be_laid_at_gem_entry`; ruling W4-R1): `booted(preinit, disk,
  ours=, laid=AT_GEM_ENTRY)` is to be the pre-init machine with the blob laid before the boot's first instruction
  and entered at the blob's own gem_entry, no longword mapped. Three facts about the ROM's side make that a machine
  and not a poke, each refused by name: the capture stands at gem_entry in user mode; the harness's window (the
  blob's span, the staging band, the stack band) is zero at the stop; the ROM's own boot of the same disk stores
  nothing there to its first idle — true of the blank and the INF disks, FALSE of a disk with an accessory (the
  loader's `Pexec(3)` clears the largest free block: ruling W4-R2). THE LAY ITSELF is slice B's, built: the next
  section. (The stack battery runs a blob's start-up from that stop to deskmain's entry by a lay of its own,
  `aes_stack.our_start_up_run`, written before the machine existed: the same staging, the blank disk alone.)
- **THE SCAN** (`entries_held_by_value`, `vet_no_entry_is_held_as_the_rom_s`): every longword of a machine that
  holds the ROM's address of a routine the registry declares, said to lie in a slot of the registry, in a dead
  span (through the machine's own pointers), to be gem_entry's (the BIOS's: never mapped) or UNACCOUNTED. A machine
  called ours with a live holder is refused, every one listed. BEHIND THE DOOR IT FINDS NONE (the full flip, slice
  F: `test_behind_the_door_at_its_idle_no_live_longword_holds_the_rom_s_copy_of_a_routine_the_registry_declares`, on
  the desk's machine, the quiet pair's and the INF machine's, both blobs — at the first idle and where a continuation
  ends): `LEFT_THE_ROM_S_BEHIND_THE_DOOR` is empty. WHAT THAT SAYS AND DOES NOT (slice F's fix pass): THE SCAN IS A
  LIST OF SEVENTEEN VALUES — the sixteen routines the registry's declarations name, and gem_entry — matched as whole
  longwords, NOT every ROM routine a build has an entry for. A ROM routine nobody declared passes it wherever it
  lies; in a longword of the door itself what refuses a wrong value is `vet_the_door_stands`, which refuses anything
  but the blob's own entry (`test_what_the_scan_cannot_see_in_a_longword_of_the_door_...`: forkq, and `$01fe3ea6`, in
  each of the eight). Twelve live longwords of every door machine hold OTHER ROM routines, none a door can map: the
  Line-F table's first nine entries in gem_entry's copy behind `$2c` (held:
  `test_behind_the_door_the_line_f_table_s_nine_copied_entries_...`), aes_dsptch saved in PD0's UDA, dos_alloc twice
  as stack residue, the desk's resume PC (the second review's reading; named in STATUS, not pinned). AND THE SCAN IS
  RUN AT AN IDLE AND WHERE A CONTINUATION ENDS ONLY: at deskmain's entry a door machine still holds the ROM's tick
  glue in the AES's contrl `$c7ee` — the ROM's gsx_tick's hand-in from before the takeover's stop, a longword a value
  travels through and no door maps — and the scan refuses there for that one longword, gone by the first idle
  (`test_at_deskmain_s_entry_a_door_machine_holds_the_rom_s_tick_glue_in_contrl_...`).
  BEHIND WAVE 3's NARROW DOOR IT FOUND SIX (`LEFT_THE_ROM_S_BEHIND_THE_TRAP_DOOR_ALONE`: the slots of the three
  routines gem_entry stores by value — `$8c32`, `$947a`, `$947e` with the VDI's `USER_TIM` — and the VDI's `USER_BUT`
  and `USER_MOT`: the ROM's tick, button and motion glue ran behind a door called ours) — each now mapped by a part
  of THE DOOR, and EACH PART TAKEN OUT IN TURN, BY A REAL BOOT, IS REFUSED BY THE SCAN FOR ITS OWN LONGWORDS. ON AN
  OUR-BOOT MACHINE THE SCAN PASSES with nothing mapped by anyone: the next section.

### THE HANDS — a user's acts on the desk, on the ROM's own machine (`test/aes_desk.py`, `test_aes_desk_rom.py`, band 6 wave 0)

Band 6's subject is the desk, and a desk routine runs when a hand does something. NOTHING OF OURS RUNS IN THIS
BATTERY: every machine is one the ROM booted, and a machine that holds a blob is refused by name — it is the ROM-side
campaign the band's rows will be arrivals of.

- **THE FIFTH CAPTURE** (`make preinit-files`; `tools/accessory_disk.py --files`, `aes_boot.files_machine`): the ROM's
  default DESKTOP.INF, `README.TXT` (longer than the viewer's 22-line page), `TESTPRG.PRG` (the test accessory's
  file) and the folder `AUTO` with a file in it — one disk whatever the view, made by the existing tools. Not among
  the registry's reads (no registered row is made of it); the suites have it as a prerequisite. THE PRE-INIT CAPTURES
  ARE FIVE, and `test_makefile.py` holds each to its own disk, the capture tool and the ROM image — and a disk whose
  content is cut out of the ROM (the two that carry its DESKTOP.INF) to the ROM image in its OWN rule.
- **A RECEPTION AT A NAMED STOP** (`aes_boot.continued(boot, received, budget, until=, at=)`). A run that waits for a
  hand WITHOUT idling — the desk's file viewer polling the console, the rubber box under a held button — has no
  idle to be continued from. So a continuation may END at a named stop (`until`: the run's first arrival at that
  address, an instruction of the ROM's own polling loop, held to its bytes; an idle that comes first is refused by
  name) and a boot that STANDS at one may be continued FROM it (`at`; a boot that stands elsewhere, or at an idle,
  is refused). The reception is taken as every other is: the ROM's own handlers from the machine's own vectors,
  between two instructions of the loop. `aes_desk.STOPS` names three: the viewer's key wait at a page's end and at
  the file's end, and gr_stilldn's entry.
- **THE LINE-F WORDS `$F620..$F627` — A DEFECT OF THE ORACLE, FIXED IN THE KIT (slice M16).** The kit's 68000
  EXECUTED them as the 68040's MOVE16 where a 68000 takes the Line-F exception; the ROM holds two, both call words of
  the File menu's handler (`$fe1ec2` → Show Info, `$fe1ece` → New Folder). Until the fix `continued` took the
  exception by hand (the retired `aes_boot.line_f_taken`); the oracle now takes it itself
  (`tools/recreate_kit/oracle/move16_guard.c`, held by the kit's `test/test_line_f.py`), on every run — `booted`,
  `served`, the watched runs and Tiers 1 and 3 alike. The chains through the two words are held off the cycle
  profile (`test_aes_desk_rom.THROUGH_THE_TWO_WORDS`).
- **A CHAIN** (`aes_desk.CHAINS`, 51 of them since band 6 wave 1a's fix pass) is steps of a hand from a machine's idle or from another chain's end:
  `item(title, text)`, `clicked`, `double_clicked`, `dragged`, `typed`, `pressed(button)`, `rubber_box`, `shown`.
  POINTS ARE READ OFF THE MACHINE'S OWN TREES (`menu_point`, `icon_point`, `drive_point`, `button_point`,
  `top_window` and its gadgets) — an item that is absent, double, out of sight or DISABLED is refused by name: a
  click on a disabled item is a chain that idles and did nothing. A dialog's Return is ITS DEFAULT, which is not
  always its OK (the delete dialog's is Cancel). A DIALOG'S BUTTON (`dialog_button`) is the object SHOWN BY a tree whose
  root the desk's process holds on its live stack — a bounded walk of the tree's links —, NOT the nearest object
  below it with no next: the Install Disk Drive dialog's tree holds four objects the desk took out of it, each left
  with no next, and a walk down from its Remove stops at one (band 6 wave 1a's fix pass; the dialog's three buttons
  are held a row).
- **WHAT A CHAIN REACHED IS READ OFF ITS CYCLE PROFILE, NEVER OFF ITS NAME** (`aes_desk.stepped`: every step
  profiled; `entered(name)`: the routines whose FIRST INSTRUCTION ran in the chain's own steps). Every chain names
  at least one routine its own steps must enter (`Chain.enters`, read off the ROM) and, where the act leaves
  something on the machine or the disk, that is held too (`LEFT_BEHIND`).
- **THE REACH TABLE** (`aes_desk.reach()`: `{routine: the chains whose own steps entered it}` over band 6's 244
  routines) is a derivation; its count is pinned in the battery (a chain added moves it by design) and quoted by
  STATUS through `test_status.py`. **THE STACKS' DEPTHS** (`aes_desk.depths`, `deepest`) are read off the runs'
  WRITE LEDGERS — the lowest byte of each stack a chain's own steps stored — for PD0, PD1, the dispatcher's stack
  and the desk's userdef stack. A depth is the lowest STORE, not the lowest SP, and no interrupt is taken at the
  deepest point.
- **THE DEVICES' CHAINS** (band 6 wave 4, slice H: the block "band 6 wave 4, slice H" of `aes_desk.CHAINS`, over the
  device model's item 6): File > Format to its end, a disk copied onto a second disk (`aes_desk.DISK_IN_B`), a file
  printed — from the Show / Print / Cancel alert's machine with a printer put on line (`aes_desk.PRINTER_ON_LINE`),
  "not ready" until `aes_desk.FIVE_SECONDS` (`ticked(1000)`) has passed. A machine is a key of `MACHINES` or a chain's
  end; those two keys are machines MADE FROM one (a second disk, a printer: `Boot` fields, the megabyte unchanged).
  `aes_desk.box` refuses by name an object of a dialog laid inside another's tree boxed from the outer root
  (`aes_objects.Unrooted`, raised where the climb reaches NIL: the DISKCOPY dialog is the utility tree's objects
  11..16, rooted at 11 — `dialog_button` finds its COPY as that root's 5).
- A FOLDER'S ACTS IN A WINDOW THE DESK RESTORED AFTER A SHOW (band 6 slice F3 stage 2's fix pass, reviewer B's probe:
  `aes_desk.SHOWN_THEN_FOLDER_OPENED` / `SHOWN_THEN_FOLDER_CLOSED`, on the files machine). The file viewer's BIOS calls
  go through trp13's door and leave ITS return (`$fed7de`) in AES_BIOS_RETURN; the desk restarted after the show
  re-opens its windows through cnx_get, which runs no drive_check. So the first folder act in a restored window — the
  folder opened (do_fopen), its window closed up a level (fun_close → close_folder → do_fopen) — arrives NOT holding
  drive_check's own park (`$fe1bb2`), which every other chain holds there. Each chain shows its file in its own steps
  (so the flipped state's N4 declaration names both). The four arrivals are ROWS that switch (`test_desk_supp.py`, door
  users over drive_check's floppy and GEMDOS replayed), the BIOS park named by nature (`aes_desksupp.BIOS_DOOR_PARKED`,
  `$95af..$95b1`): do_fopen 0.66 / 0.61, close_folder 0.66, fun_close's folder arm 0.66 own, whole runs 0.90–0.93 on
  both blobs. Their byte `$95af` is `$fe` in the viewer's `$fed7de` and in the park alike — a byte the ROM's run stores
  with the value it held, which the census admits since it reads stores (A ROW'S OWN BY-NATURE BYTES ARE CENSUSED, below);
  `test_the_rows_in_a_window_restored_after_a_show_name_the_park_over_a_byte_the_rom_stores_unchanged` reads that class
  off each arrival.

### THE HANDS ON OUR SHORE — the same chains over the bound table (`test/aes_desk.py`'s last block, `test_aes_desk_ours.py`, band 6 slice H)

Since the binding (slice B0) the ROM's desk runs over OUR AES on every machine of ours, so every chain of the hands
is walked again on OUR machine beside the ROM's — the campaign that holds each flip of band 6.

- **A STEP OF OURS** (`aes_desk.stepped_ours`): `stepped`'s twin for a machine that holds a blob — the same
  continuation, made and never served, the same profile, plus the blob's own cycles; each refuses the other's
  machine by name. A KEPT DERIVATION THAT RUNS THE BLOB — the third such, by the same named exception as
  `aes_boot.booted(..., ours=)` and `continued` (`test/derived.py`'s note): its key is the `Boot`'s `OurBoot`, the
  blob's bytes. `OUR_MACHINES` holds one per `MACHINES` key (the captures booted by OUR gem_entry, `$cc24` naming our
  table); `walked_ours(name)` walks a chain from its predecessor's machine of ours. Named stops per shore
  (`our_stop`): the rubber box's poll is our C gr_stilldn's entry (`OUR_STOPS`). The viewer's two key waits MOVE WITH
  A FLIP (band 6 slice F4's prep): they lie inside the show engine's body, so each is the ROM's address while the blob
  binds the show engine as the ROM's, and our C's `key_awaited` once it binds it as ours (`OUR_STOPS_ONCE_FLIPPED`,
  read off the blob's own binding by `our_stops`). A stop that is ours with no symbol in the blob is refused by name:
  an inlined key wait has no entry to stop at, so the flip made `key_awaited` `noinline` (band 6 slice F4,
  `src/desk/deskutil.c`): the viewer's eight chains walk on our shore, stopped at its entry
  (`test_each_named_stop_has_its_address_on_our_shore`, the pin inverted).
- **THE THREE INVARIANTS, PER CHAIN** (`test_aes_desk_ours.py`, 120 of 122 chains): the screen and the desk's block
  (its code addresses given the ROM's names) byte-equal WHERE EVERY STEP ENDS; the OS's cycles equal on every step;
  and the converse — every band-6 routine still the ROM's has its own cycles equal on every step (each PC charged by
  EVERY inventory start, `aes_desk.charged`) but THE ONE CLASS `RUN_UNDER_BANDS_0_TO_5`: three spans a band-5 routine
  runs on the ROM's shore and ours runs as ours, short by EXACTLY one pass for each time that caller ran, counted off
  the ROM's own step profile at its call site.
- **WHO RAN** (W6-R5): every cycle of the ROM's GEM text on our shore lies in a DECLARED, SHRINKING span — band 6's
  routines still the ROM's (`still_the_rom_s`: the rest of `flipped`, which reads each routine's binding off the blob —
  its entry of the bound table, or a BY-VALUE CALLER's operand: ub_trampoline's `jsr` (N18), and sh_cmd's desk door,
  whose four `jsr`s are read off the blob's listing (`transcription.desk_door_bindings`). A routine bound both ways
  and unalike, ours by one and the ROM's by the other, is refused by name. The show / print engine's eight
  `bsr`-only parts have no binding of their own: each is read as its built-ins are (`ENGINE_PARTS`, `{part: the
  built-ins that reach it}`) — ours where every built-in that reaches it is ours, the ROM's while one is held) and six spans of bands 0–5 they
  reach by `bsr` / `jsr` / `jmp` / branch (`ROM_TEXT_UNDER_ROM_CALLERS`, each pinned to a chain it runs in; a span
  entered past its start — dos_free's body — declared so, `ENTERED_PAST_ITS_START`).
- **THE FOUR STACKS' DEPTHS** per chain (`DEPTHS`, the lowest STORE of the write ledgers), PD0 under W6-R4's hard
  gate: `aes_desk.PD0_BYTES` (its one home) less the nest `aes_stack` measures on our shore — 1,548.
- **W6-R8's TWO CHAINS** (a launch, the disk copy) are refused on our shore as NAMED CLASSES: the ROM's own walk of
  each stores over the span our blob lies in (the launch all of it), and no walked chain's ROM walk stores a byte
  there.

### W6-R4 ON THE FLIPPED STATE — `tools/flipped_depths.py` (band 6 slice D)

The suite's `DEPTHS` are the shipped blob's AS IT IS (since band 6 slice F2c: units O and D and wave 1b's hundred
flipped, nothing of them held — `test_aes_desk_ours.py` re-derives them on that partial flip; SINCE SLICE F4 EVERY LINKED ROUTINE OF BAND 6 IS
FLIPPED, so the suite's state IS the flipped state the tool measures — W3a and W3b aside: not linked). The hard gate binds every flip that
deepens a path (the user's R1), so each flip slice is measured BEFORE it lands on the state it is heading for: a private
build with EVERY linked routine of band 6 flipped.

    .venv/bin/python tools/flipped_depths.py <private dir> --jobs 6 [--json out.json] [--patch lever.diff]... [chain ...]
    .venv/bin/python tools/flipped_depths.py <private dir> --unflipped --jobs 6       # the tree as it is: = `DEPTHS`

It copies the project and `tools/` into the private dir (build/ and kept/ without deletion: a second run is cheap),
applies each `--patch` (a lever measured without touching a shared file), flips (LINKED_AND_NOT_FLIPPED emptied and
the generator run again: `lineftable.S` and the desk door's bindings `include/aes/lineftable.h` together, so sh_cmd's
four built-ins are entered at the table's own thunks on target, and no thunk is copied), rebuilds by force,
REFUSES IF THE BLOB IS NOT FLIPPED (read off its own bound table, as who-ran reads it — over the routines whose core THE
BLOB LINKS: a routine declared and not yet linked, W3a's DECLARED_NOT_LINKED, has no core to flip), walks every chain on our shore
and prints PD0 per chain against the gate measured on that blob. A step whose write ledger saturated is a refusal. EXIT
NON-ZERO: the blob not flipped, a chain over the gate, a chain refused that the tool does not DECLARE (W6-R8's two on
either state, and on the flipped state every chain with a step at a named stop that the flipped blob has no C-side
stop for: DERIVED off that blob, as `our_stop` refuses it — the viewer's eight chains while `key_awaited` was inlined,
none since slice F4 made it `noinline`), or a declared one that walks.
COST: a first copy ~700 MB and 10–15 min at `--jobs 6`; 2–3 min when the walks' derivations are kept. WHEN: every flip
slice (F1..F4) and W3b, on its own tree, before it lands — it must exit 0; a diet lever, as a `--patch`. Its text steps,
its three self-checks and the diet's split helpers (each a routine of the shipped ELF, `win_bldview`'s jump) are held
in seconds by `test_aes_desk_ours.py`; the flipped numbers themselves are the tool's and STATUS's.

### A DESK ROUTINE AT ITS ARRIVAL — units O and D (wave 1a), the four groups of wave 1b and of wave 2, wave 4's two (`test/aes_desk*.py`)

Band 6's first two units — the desk's eighteen leaves filed in AES modules (`src/desk/deskleaf.c`, unit O) and its
forty-one AES bindings (`src/desk/deskbind.c`, unit D) — and wave 1b's hundred routines in four groups (G1 units I, L:
`deskwin.c`, `deskview.c`; G2 units A, K, J: `deskapp.c`, `desktop.c`, `desksupp.c`; G3 units B, G: `deskact.c`,
`deskfpd.c`; G4 units C, H, E, F: `deskdir.c`, `deskfun.c`, `deskusr.c`, `deskinf.c`) and wave 2's forty-four in
four more groups over the same files (G1 C, F, E; G2 H, G and unit M — the cartridge's directory pair, the one new
file `deskutil.c`; G3 I, J, K, L; G4 A, B) and wave 4's twenty in two (G1 unit M's show / print engine in `deskutil.c`,
its eight `bsr`-only parts static C with no table entry and no signature — ruling R-W4-5 —, held through its two
built-ins' cases; G2 unit N, Format, the disk copy and their helpers, in the NEW `src/desk/deskdisk.c` /
`include/desk/deskdisk.h`, cases `test/aes_deskdisk.py` / `test_desk_disk.py`) are LINKED INTO BOTH BLOBS AND HELD AT
TIER 1 (STATUS: `## Linked, unbound — desk`). SINCE BAND 6 SLICE F1 UNITS O AND D ARE FLIPPED — the Line-F table's entry
of each is ours (a generated thunk; trp13's two its `.S`, a row of the transcribed table), and each case at a hands'
arrival is a Tier 3 row (STATUS: `## Verified — desk`) over THE ROM'S ARRIVAL MACHINE TAKEN OVER AT THE ARRIVAL (ruling
R6, a labelled staging the table's legend names) — BUT THREE BINDINGS HELD at F1 (`aes_deskbind.HELD_AT_F1`, each with
what its flip still owes: TWO since slice F2, evnt_multi and objc_draw — appl_exit flipped there ⚠️ VERIFIED-BUT-UNPRICED,
`aes_deskbind.VERIFIED_UNPRICED_AT_F2`: no row kind reaches its arrivals). SINCE SLICE F2's STAGE 1 wave 1b's units I, L
(group G1) and C, H, E, F (group G4) ARE FLIPPED TOO, their rows of the same kind — BUT EIGHT HELD until every C callee of
each is flipped (`aes_deskwin.HELD_AT_F2`, `aes_deskview.HELD_AT_F2`: do_wredraw, win_icalc, win_bldview, win_shwall;
`aes_deskdir.UNIT_C_HELD_AT_F2`: draw_dial, show_dial, draw_fld, do_namecon); the GEMDOS users' rows (pro_chdir, win_top,
win_ontop's text arrival) go over BAND 5's recording trap (`aes_deskwin.ROW_SCRIPTED`, said in the row's name) while their
Tier 1 cases keep unit O's. SINCE ITS STAGE 2 units B, G (group G3) and A, K, J (group G2) ARE FLIPPED TOO — BUT SEVEN
HELD (`aes_deskact.UNIT_B_HELD_AT_F2`: gr_isdown, gr_bwait for evnt_multi, act_chg, act_allchg, move_drvicon for
do_wredraw; `aes_desktop.HELD_AT_F2`: i_find, a stage artifact F2b flips, and men_update, its caller); their GEMDOS users
(app_getfh, app_path_save / _restore, app_rdicon, drive_check) go over band 5's trap the same way, and the two door parks a
flipped caller leaves are named BY NATURE in its rows (app_blddesk's AES_XBIOS_RETURN, drive_check's AES_BIOS_RETURN:
their three low bytes, held at Tier 1). SINCE SLICES F2b AND F2c EVERY ONE OF THOSE HELD IS FLIPPED (F2b: i_find,
win_icalc, win_bldview, win_shwall; F2c: the evnt_multi and objc_draw bindings, men_update and the ten waiting on them) —
WAVE 1b IS COMPLETE, every held list above `()`. SINCE SLICE F3 (three stages, the cut's split: a routine flips once
every C callee of it is, do_wopen / pro_run with unit J for the File > Open path's depth) WAVE 2's FORTY-FOUR ARE FLIPPED
TOO — `$fde844` by ub_trampoline's operand (N18) — and every `UNIT_<X>_WAVE_2_HELD_AT_F3` is `()` since its stage 3
(fun_d2desk, fun_drag, hndl_kbd); SINCE SLICE F4 WAVE 4's TWENTY ARE FLIPPED TOO — unit M's two built-ins and unit N's ten by their table entries (the
four built-ins by sh_cmd's desk door too, which `jsr`s the same thunks), the engine's eight `bsr`-only parts with their
built-ins (`aes_desk.ENGINE_PARTS`) — and `UNIT_M_WAVE_4_HELD_AT_F4` / `UNIT_N_WAVE_4_HELD_AT_F4` are `()`; fat_swap
and fat_mark flipped ⚠️ VERIFIED-BUT-UNPRICED (no run of the device model reaches Format's bad-sector arm). Nothing of band 6 is held since W3b's flip (deskmain, target-only); the cartridge's pair stays the ROM's (W4-R12). `LINKED_AND_NOT_FLIPPED` is empty. SINCE W3a's PREP the cycle has ONE HOME, `test/aes_desk_w3a.py`, before any of its C exists: its eighteen named in
`include/addrs.h` by the file each goes to (`desk/desktop.c` six, `desk/desksupp.c` three, `desk/deskinf.c` seven, the
NEW `desk/deskins.c` two — ins_disk, ins_app; EACH FILE'S NAMES THE PREFIX ITS C ALREADY USES, the orchestrator's B4:
desktop.c's and desksupp.c's unprefixed, deskinf.c's — and its split deskins.c's — `DESK_`; `$fded16` is
`AES_ROM_DESK_INF_FOLDER_DLG`, `$fde9ce` keeps its name),
their Alcyon frames DECLARED TARGET-ONLY (`vdi.declare_alcyon(..., target_only=True)`, `vdi.TARGET_ONLY`: the user's
R3, "no host twin", and the orchestrator's O1 — their C, once written, is to be compiled `#ifndef
RECREATE_HOST_DIFFERENTIAL`; no C of them exists yet, and what enforces "no host twin" today is
`vdi.declare_alcyon(target_only=True)`'s refusal: a host core of one is REFUSED BY NAME where it is declared), and the generator holds each entry THE ROM'S BY DECLARATION
(`bench/linef_table.py`'s DECLARED_NOT_LINKED: a declared core no blob links yet; `test_desk_w3a.py` reds by name on
one linked while listed — it moves to LINKED_AND_NOT_FLIPPED, then flips at its stage). THE SPLIT IS S2
(`aes_desk_w3a.STAGES`), BY ROUTINE, NOT BY FILE (the orchestrator's B3): stage 1 deskinf.c's seven and deskins.c's two,
stage 2 desksupp.c's three with do_optnmenu and do_deskmenu, stage 3 hndl_msg, hndl_menu, do_filemenu and hndl_button
(desktop.c spans stages 2 and 3, written by sequential authors) — each stage a DAG of the AES map's callees but
for THE ONE BACK-EDGE, inf_show -> hndl_msg, which inf_show's C makes THROUGH THE TABLE by the ROM's own call word
(`$f558`, `desk/deskinf.h`'s INF_SHOW_HNDL_MSG_CALL_WORD; `aes_desk_w3a.CALLS_THROUGH_THE_TABLE`) — a declared C -> ROM
call of the desk door's kind until stage 3, which flipped hndl_msg and retired it. hndl_button's store into its
own argument slot 14(a6) (graf_mkstate handed its address) is read back by no caller (deskmain pops the five words):
do_fopen's and fat_mark's class, pinned. `aes_deskact.register_row` takes a case's wake (`at_idle`: a yielding
routine's wait, refused by name on a plain row) and registers plain an arrival of a yielding routine whose ROM run
enters no process (`reaches_no_binding`, measured both ways). Unit O's GEMDOS glue and gemdosif's share their four
statics through ONE header, `include/aes/dosglue.h`. A case of any is taken WHERE THE ROM'S OWN
DESK CALLS THE ROUTINE. Each group's case machinery is its test module beside its units' signatures —
`aes_deskwin.py` (G1), `aes_deskapp.py` (G2, with `aes_desktop.py`, `aes_desksupp.py`), `aes_deskact.py` (G3, with
`aes_deskfpd.py`), `aes_deskarrive.py` (G4) — and wave 4's own,
`test_desk_disk.py` (unit N: rows that switch through `aes_event.woken_row`, door users or with no door as measured,
util_redraw's two the event layer's plain drawing kind) and `test_desk_util.py` (unit M: the show's eight NAMED PLAIN
rows under their declared budgets, the print's two door users) — each an arrival of the kind below, a row that switches where the routine
reaches a binding of unit D's, else the plain differential.

- **AN ARRIVAL** (`aes_deskleaves.arrival(At(routine, chain, step, nth))`; `aes_deskbind.arrival(short, chain, nth)`,
  and a boot by `aes_boot.booted(until=)`): a chain of the hands walked to the step whose profile says the routine
  ran, and THAT STEP'S RUN STOPPED AT THE ROUTINE'S FIRST INSTRUCTION (`aes_boot.continued(…, until=entry)`), the
  n-th by continuing from that stop to the next (`at=entry`). The megabyte and the registers are what the ROM's own
  caller left; THE ARGUMENTS ARE READ OFF THE FRAME IT PUSHED, by the routine's declared Alcyon signature, and the
  return site off the stack. Nothing is poked. Where no chain reaches an arm the case is A LABELLED ARGUMENT CLASS —
  the same machine with other arguments, said in the case's id — and only there (the fix pass's lesson: "no chain
  reaches it" is a claim about the chains; a dialog's less-trodden button reached four of unit O's "no arrival").
- **THE ROM'S OWN RUN IN PLACE** (`aes_deskleaves.ran_at`, `aes_deskbind.returned_in_place`): the arrival continued
  on the desk's own stack to the routine's return — for the DOS glue through the real GEMDOS and disk, stopped at
  each trap's return: the OS's answers, the frame each trap was taken over, D0 and A0 at return. What a ROM caller
  is LEFT is compared with it: D0 at the declared width on every case; what C has not (D0 beyond the answer, A0)
  NAMED AND COUNTED.
- **UNIT O'S DIFFERENTIAL** (`aes_deskleaves.held`): the ROM's routine against the host C core over the arrival's
  megabyte, a `trap #1` answered on both shores by `aes_gemdosif`'s recording trap WITH THE ANSWERS THE RUN IN PLACE
  GOT — a labelled staging said IN THE CASE'S ID (`test_desk_leaves.SCRIPTED`). A FRAME THAT BEGINS WITH AN ADDRESS OF
  THE ROUTINE'S OWN STACK (dos_label's DTA, dos_space's Dfree answers, dos_setdt's stamp) differs between the shores
  by nature: the ledger records nothing of it, the host twin keeps WHAT IT WAS POINTED AT (`Seen.seen`), and what
  GEMDOS would have laid there is LAID BEFORE THE CALL on both shores (`frame_laid`; `FRAME_LAID` in the id). THE
  TARGET ARMS run nowhere in Tier 1, so one case a routine also runs ON EACH BLOB by the kit's second differential
  (`aes_deskleaves.on_a_blob`, `RomBench.measure`, unregistered) over the arrival's megabyte less the blob's span, its
  GEMDOS a trap that KEEPS ITS LAST CALL in cells the megabyte compare reaches (`LAST_CALL_TRAP`). (The scratch price
  probes run the same cases over `aes_shell.scripted_pokes` — band 5's own convention, the lighter handler — and a
  bare trap: STATUS, AWAITING (24).)
- **UNIT D'S DIFFERENTIAL** (`aes_deskbind.held`): every binding but two ends on `dsptch`, so every case is A ROW THAT
  SWITCHES (`aes_event.woken_row` → `aes_switching.companion`: the C through the host's scheduler against the ROM's
  scheduled run, NOTHING DROPPED), its wait ended by a named wake (`test_desk_bind.WAKES`); appl_init and appl_bvset,
  which never yield, are plain differentials. EVERY YIELD IS A CALL (`deskbind.c`'s `yield`), held on both listings:
  GCC's sibling call would resume the desk at the binding's caller.
- **WHAT THE C ANSWERS AND WHO READS THE ROM'S** (`aes_deskbind.answer_class`, `answer_readers`): a case's answer is
  held to the ROM's D0.w, or is one of two named divergences — NO WORD IN C (a binding of a void implementation) and
  THE NESTED RELEASE'S LEFTOVER (wm_open / wm_set under a held screen lock) — each counted. `answer_readers(routine)`
  follows every path of the ROM's GEM text from every call of a routine — both arms of a branch, through a caller that
  returns the answer — to a READ of D0, an OVERWRITE, a call or a return; a store counts as a read (it errs toward
  "read"); a `move.b …,d0` is NO overwrite of a word answer, and an `ext.w d0` behind one is. It holds unit D's nine
  read bindings and unit O's four routines whose C answers less (none read); and BY RUNS, the desk's continuation is
  one machine whatever D0 and A0 hold at the binding's return (the what-if inverts both).
- **THE HOST SLOTS** (`include/host_slot.h`): `AES_DESK_BIND_FRAME`, ONE frame for all forty bindings (the desk is one
  process and no binding calls another while it holds it; held across evnt_multi's, evnt_button's and wind_get's
  waits — `test_aes_event.SLOTS_HELD_WHERE_PARKED` owes it a line at the binding), and unit O's `AES_DOS_LABEL_FRAME`,
  `AES_DOS_SPACE_DFREE`, `AES_DOS_SETDT_STAMP` (each a leaf's frame GEMDOS is handed by address, none held across a
  wait). Each is held to its C frame's size by a `_Static_assert`. On target a slot is the local's own address.
- **THE LESSONS, FOR THE NEXT USER OF ARRIVALS.** An arrival's megabyte is handed Tier 3 as
  `aes_event.as_pokes(ram, upto=ST_RAM_BYTES)` (the kit refuses a whole-megabyte poke over the blob's span), and on a
  blob `aes_deskleaves.less_the_blob` refuses a megabyte that is not the snapshot's inside the blob's span. A battery
  that imports `bench/linef_table.py` at module level pays the whole registry's import in every worker: import it
  inside the one test that asks. `aes.line_f_call_sites` reads every even word of the GEM text and so counts an
  OPERAND that happens to be a call word (`$fddc46`, `$fe1d2e`): hold a site to an instruction boundary
  (`test_desk_leaves.call_sites`). A dialog's button is found under THE ROOT THE DESK'S STACK HOLDS THAT SHOWS IT
  (`aes_desk.dialog_button`), never under "the first object below it with no next": a tree may hold objects its
  desk took out of it. Two buttons that read alike (Set Preferences' two "No"s) are told apart by place
  (`aes_desk.lowest_button_point`); both walk `aes_desk._buttons_up`.
- **WAVE 1b's KINDS OF CASE, AS THE IDS SAY THEM.** An arrival (`arrival N of <chain>`); A LABELLED ARGUMENT CLASS
  (`ARGUMENT CLASS (<why>)`, `__an_argument_class`: the same machine with other arguments — only where no chain's run
  hands them, which the fix pass spot-checked for every class of G1 and G2 against the chains); A LABELLED STAGING
  OF MACHINE STATE (`[LAID: <what>]` — G3's `Case.laid` and, since the fix pass, G4's: bytes of the arrival's
  megabyte laid on both shores, a word the machine holds, never an argument; every laid poke INTO THE AES'S WINDOW
  must lie inside one claimed band, `aes.SPAN.require_claimed` — G3's 61-object tree has a band of its own,
  `aes_deskact.TREE_BAND_AT`, the window's last 1.5 KB); SCRIPTED (a GEMDOS trap answered with the ROM's own run's
  answers); DRIVER_REPLAYED (drive_check's floppy: the sector Floprd read in the ROM's own run in place laid where it
  reads it, the XBIOS vector and `hdv_rw` at answering stubs on the ROM's shore, the child's hooks answering the same
  values and holding each call's frame to the ROM's on ours — `aes_desksupp`); UNPINNED AT ITS ARRIVALS (arrivals
  exist and the HARNESS cannot run the C there: desk_rsrc_load, whose rom_ram halts by name outside the dispatcher —
  its C held over the leaf machine, said so, never called a class). WAVE 2 ADDS ONE: GEMDOS REPLAYED (next).
- **GEMDOS REPLAYED** (wave 2): a routine whose run traps GEMDOS more than band 5's scripted trap can serve (the copy
  engine's Fread / Fwrite / Fcreate / Fdatime / Dcreate, a directory's searches) runs on BOTH shores over a RECORDING
  TRAP WHOSE SCRIPT IS THE ROM'S OWN RUN IN PLACE — each call's answer and, for a search, the DTA it left, laid into the
  DTA the run's last Fsetdta named — said `GEMDOS REPLAYED` in every id. THE WALK IS ONE, `aes_deskdir.in_place`: from
  each stand the run to the next trap and the run to the routine's return are both made and the NEARER taken (a
  return on another frame is refused), at each idle the case's next wake taken in; `aes_deskdir.EngineRecorder` /
  `replayed` the recorder (three spare answers and a spare DTA behind the script, so a C that calls more is an
  assertion, not a crash), and every case also asserts that the ledger's calls ARE the run in place's. (Unit H's
  drivers use it; wave 2's own second walk was deleted at its fix pass — the two measured identical on all 45 cases.)
  WAVE 4 WIDENED THE ONE WALK, it did not add one: `in_place(arrived, wakes, stops=(), captures=None)` — a wake taken
  in AT A NAMED STOP (`stops`, one per wake from the first, None an idle: the file viewer's key waits poll Crawio and
  never idle) where the run reaches it before its next trap, and WHAT A CALL WROTE kept in `Replay.written` for each
  function `captures` names (`Capture(pointer_at, length)`: `FREAD_READ`, the bytes an Fread read — unit M lays them
  where the ROM read them, BUFFER_LAID; `DFREE_FILLED`, Dfree's DISKINFO — Format's space alert; Dfree is a function of
  `aes_deskdir.ENGINE` since, its DISKINFO laid at the frame's pointer from a cell behind the DTA's). Unit M's recorder
  (`aes_deskutil.SHOW`, nine functions: Crawio, Cconws, Cprnout, Cauxout beside the file's) is a second FUNCTION TABLE
  over the same Recorder class and band; one shared table is DEFERRED (the band's room: STATUS). Past its script and
  spares its twin REFUSES BY NAME and answers a way out (`address_hook.RefusedAnswering`, `aes_deskutil.WAYS_OUT`) —
  a C that calls on ends, and fails by that assertion, not by the watchdog's timeout.
  Its other forms: `aes_deskfpd.gemdos_script` over `aes_fslib`'s replay (pn_active), `aes_desksupp.replayed_row`
  (the openers and closers: fslib's tables with Dsetdrv / Dsetpath, in G3's AES window), unit A's own recorder
  scripted with `aes_deskapp.dos_answers_in_place` (the INF read and write; it records an Fread's / Fwrite's handle,
  count AND BUFFER). ONE CHILD BINDING serves every recorder in a row's child, `aes_gemdosif.bind_handlers_in_a_child(lib,
  handlers)`. MERGING THE FOUR into one mechanism (needs its own claimed band, ≈ `0x700` B) is DEFERRED (STATUS).
- **FLOPPY REPLAYED** (wave 4, unit N: `aes_deskdisk.floppy_in_place`, `FLOPPY_REPLAYED` in the id): Format, the copy
  and copy_tracks reach the floppy through the AES's two doors (trp14 Flopfmt / Floprd / Flopwr / Protobt / XBIOS 11;
  trp13 Getbpb / Rwabs). The ROM's own run in place is made ONE RUN PER IDLE over slice H's device model (a hop between
  calls would remake the model mid-Format) WATCHED AT THE DOORS — `aes_boot.continued(…, watches=)`, an ARGUMENT, so a
  kept derivation's key holds it (never a patch of `handler_stops`) — and replayed on both shores: three answering stubs
  on the ROM's (the `trap #14` vector, `hdv_bpb`, `hdv_rw`, in G2's AES window), the C's XBIOS door
  `desk_disk_xbios_door` and the disk vectors' hook in the row's child on ours, EACH CALL HELD TO THE RUN'S — its
  frame's words, Flopfmt's skew table, AN Rwabs WRITE's count × 512 BYTES (the fix pass: Format's root and FATs share
  one buffer, so the end state alone would not show the root's) — any other call, one more or other bytes ending the
  child by name (`aes_event.CHILD_FLOPPY_REFUSED`). UNHELD, named: Format's Flopwr filler (its never-written
  `-4(a6)`), what a Flopwr hands the disk (Protobt's boot sector, run by neither shore). drive_check's Floprd replay
  (`aes_desksupp`, DRIVER_REPLAYED) is its older sibling, not merged.
- **THE DESK'S TRAP IDIOMS HAVE ONE HOME** (wave 4's fix pass, `include/desk/deskleaf.h`): gem_gemdos_call's effect
  round a C trap (`desk_gemdos_call_entered` / `_answered`: deskdir's Fread / Fwrite, unit M's console), Bconout
  through trp13's park (`desk_bconout`: unit M's viewer and trp13's twin), and trp14's park and its trap over a word
  frame (`desk_xbios_parked`, `desk_xbios_trap`: drive_check's Floprd, Setprt, unit N's door) — the target asm declaring
  D2 / A1 / A2 clobbered. `src/aes/trp14.c`, outside the desk, keeps its own.
- **crit_err CALLED FROM C** (wave 4, R-W4-6 / R-W4-9): util_error's negative error calls `aes_crit_err`, whose
  contract is declared in `test_aes_crit_err.py` — so `test_boot_snapshot.py` imports that file for `bench/shipped_glue.py`
  (as it imports `test_aes_dos_exec` / `test_aes_trp14`), the pair is in `transcription.C_CALLERS_OF_TRANSCRIBED_CORES`
  and `glue.S` gains ONE thunk (`aes_crit_err` → `aes_rom_crit_err`); `test_aes_crit_err.py` holds util_error the one C
  caller. The arm itself is UNPINNED at Tier 1 (no run of the device model fails; the host's crit_err is its C twin).
- **A HANDLE LAID OPEN FOR THE HOST** (wave 2): the host's trap reaches the reconstructed GEMDOS dispatcher, which
  RESOLVES Fread's and Fwrite's handle BEFORE the replay's twin answers — a handle the machine never opened is EIHNDL on
  the host alone (a C crashed so). ONE WAY to lay one: `aes_gemdosif.opened_record` copies the record AS THE ROM'S
  GEMDOS LEFT IT at the open of the ROM's own run in place (`Replay.handles`; `dos_answers_in_place(…, handles)`); a
  record no run provides (a SCRIPTED Fopen of DESKTOP.INF) is a LAID staging said in the case's id
  (`gemdos_process.descriptor_poke`, `aes_shell.OPEN_FOR_THE_HOST`'s precedent).
- **WAKES THAT CLICK** (wave 2): a run that waits on a dialog or an alert is woken by the same hand twice — as the
  row's interrupts, one an idle, and as the receptions the run in place takes in — `aes_deskfun.keys_typed` or
  `clicked(point_of, step)`, the point read off the machine the chain's step `step` left (`aes_desk.button_point`,
  `lowest_button_point` / `highest_button_point` where two buttons read alike, `aes_deskfun.alert_button_point` for an
  AES alert's PADDED texts). Format's warning answered OK and the name conflict's Skip are cases so.
- **HELD WITH NO TABLE ENTRY** (wave 2, R-W2-4): the desk's userdef draw `$fde844` has no Line-F word — ub_trampoline
  calls it by value — so it is held in `linef_table.LINKED_HELD_NO_TABLE_ENTRY`, not `LINKED_AND_NOT_FLIPPED`; the
  unbound pin (`aes_deskbind.held_cores`), the unit's count, STATUS's section (`test_status.py`) and Tier 3's
  owed-call pin (`test_tier3.py`: trapdoor.S's `jsr $fde844` stays the ROM's until the binding relocates it) read both.
- **THE UNBOUND PIN IS ONE, FOR THE WHOLE DESK** (`aes_deskbind.bound_referrers`, `bound_longwords`,
  `unbound_closure`): desk routines call desk routines in C by design (a group's importers, unit D's bindings, unit
  O's leaves), so no unit's pin asks "who outside my file refers to my cores". THE UNBOUND DESK is the held cores
  (`LINKED_AND_NOT_FLIPPED`) and every function ONLY THEY reach (a static helper, by its callers, never its name); a
  function outside it referring to ANY held core reds EVERY unit's pin — and, by value, a longword of a blob holding a
  held core's address outside the unbound desk's own instructions (a held core's `jsr abs.l` of another is its
  operand). THAT SCAN READS THE LINK'S RELOCATIONS, NOT EVERY EVEN OFFSET (`transcription.address_longwords`, band 6
  slice F2's stage 2): both bench links take `-Wl,-q` (the Makefile's `BENCH_LDLIBS`; the flat blobs byte-identical, the
  disassembly instruction for instruction), with `-z max-page-size=4` beside it — `-q` keeps the empty `.data` /
  `.bss`, which the default script lays 8 KB past the blob, and the kit's allocated span would claim those 8 KB as
  the blob's own; laid at its end, only the linker symbols `__bss_start` / `_edata` / `_end` move — so a longword is
  an address exactly where an `R_68K_32` wrote one — instruction bytes that merely spell one (`btst #5,d0; beq.s` =
  `$0005 $6714`) are none, whatever the layout. `test_aes_trapdoor`'s handler count reads the same; its ROM-door half
  stays by value (`.equ` constants carry no relocation, so a coincidence there reds). A held core cannot be flipped
  quietly behind it: `test_aes_lineftable.py` refuses a held name that is native, entered by ours alone or registered.
- **THE DESK'S GLOBALS HAVE ONE HOME** (`include/desk/deskglobals.h`): every offset into the desk's block once (GEM's
  `g_*` / `ml_*` name where the published desktop has one; the ROM's own instruction beside it), an ANODE's layout and
  its a_type values, the desktop's root, the two views, the sort keys, and the helpers every unit had spelt
  (`desk_globals`, `screen_objects`, `rect_word`, `lay_rect`). A unit's header includes it; a battery reads the values
  off it (`aes_deskbind.DESK_GLOBALS`), never spells a number again. Moving the defines left every object byte-identical.
- **PRICING A YIELDING ROW: THE TIER 3 BENCH CLASS, NOT THE KIT'S.** A scratch probe of a routine that reaches a
  binding measures on `harness.bench_tier3().RomBench` (what conftest's `blob` fixture hands, and unit D's and G1's
  probes used): only it puts the dispatcher's stack back as our run found it and honours a declared X flag
  (`bench/tier3.py`, `put_back_for`). On the kit's plain `RomBench` (`isr.blob_named`) every yielding row of the desk —
  unit D's bindings too — refuses on the 27–33 bytes of OUR dispatch path's own frames under the yield (`$8b2a`
  shipped, `$8b34` bench): a refusal of the probe's class, not of the routine (wave 1b's fix pass priced every
  yielding row of G2 and G4 so). Band 5's own trap convention (`aes_shell.scripted_pokes`) is TOLD EVERY FRAME F2 AND
  F3 NEED since band 6 slice R8 (the user's ruling R8, the table moved once): Dsetdrv, Dsetpath, Dgetdrv, Dgetpath,
  Fdelete, Fcreate, Mfree; Fdatime, Dcreate, Ddelete, Fsnext — in its size table (below, "The AES's FILE calls"). A
  function it has no size for is still recorded `RECORDED_BYTES` deep, the caller's own stack past its frame, and such a
  row refuses by nature.
- **A WAVE IN PARALLEL GROUPS — THE BLOCKS AND THE LEDGER.** Wave 1b's four groups wrote one tree at once: every shared
  file (`addrs.h`, `host_slot.h` and its enum, `linef_table.py`, `test_aes_lineftable.py`'s per-unit table,
  `test_host_slots.py`'s role sets, `aes_desk.py`'s chains, `test_aes_desk_rom.py`'s pins, `transcription.py`'s
  C-caller pairs) carries a delimited block per group (`---- band 6 wave 1b, group G<n> (…) ----` … `---- end of group
  G<n>'s ----`), and the exact-count pins are SUMS over the blocks (`CHAINS_AND_STEPS_BY_BLOCK`, `REACHED_BY_BLOCK`,
  `LINKED_AND_NOT_FLIPPED_UNITS`), so no two authors edit one line. A routine another group calls was its group's
  FIRST deliverable, and its caller linked against it only after a line in a scratch ledger said its cases were green
  (an undefined symbol in the shared tree breaks every author's build). Host slots by address window, one per group.
  WAVE 2 did the same with its own blocks (`---- band 6 wave 2, group G<n> (…) ----`) and its own count keys
  (`UNIT_<X>_WAVE_2`), wave 1b's lines left as they were; and its PREP RE-LAID THE WHOLE HOST-SLOT TABLE first — every
  slot packed down onto the band's floor in its address order, parity kept, 102 of 107 moved, every object
  byte-identical (host-only addresses) — so the band's free bytes were one run, cut into the groups' windows
  (`test_host_slots.WAVE_2_WINDOWS`, shrunk at the fix pass to the extents used: 138 B free again in two runs).

### THE OUR-BOOT MACHINE — the build's own gem_entry boots it (`aes_boot.booted(..., laid=AT_GEM_ENTRY)`, `test/aes_ourboot.py`)

Band 5 wave 4's slice B. **A LABELLED STAGING** (ruling W4-R1), said in the name of every row and test made of it;
"OURS BOOTED" IS CLAIMED TO deskmain's ENTRY AND NO FURTHER (ruling W4-R3: from there the desk — the ROM's — calls the
ROM's AES through the ROM's Line-F table on both shores).
— EXTENDED TO THE DESK'S FIRST IDLE at band 6 W3b's flip (the orchestrator's O5): on THE OUR-BOOT MACHINE (the
blob laid at gem_entry, a labelled staging — not a door or takeover machine) the desk is ours, so the run is ours to
its first idle (`BootingOurs` measures who ran to where the run ended; `test_aes_ourboot.AT_THE_FIRST_IDLE`, and its
negative past deskmain's entry: a build whose deskmain thunk jumps to the ROM's, refused at the first idle); the
cut at deskmain's entry stays the stretches' checkpoint.

- **THE MACHINE** (`aes_boot.our_desk_machine(blob)`, `our_inf_machine(blob)`; `Boot.our_boot`, an `OurBoot`): the
  pre-init capture with the blob laid in the window the premises hold free and THE PC ENTERED AT THE BLOB'S OWN
  gem_entry — the one word of the CPU that differs from the ROM's boot. No takeover, no door: NOT ONE LONGWORD OF THE
  MACHINE IS GIVEN A BLOB ADDRESS BY THE HARNESS. `$88`, `$404`, `$947a`, `$947e`, `$8c32`, the VDI's three vectors
  and the screen manager's entry are stored by our own instructions; `exec_os` and the AES's basepage keep the ROM's
  gem_entry (the BIOS stored them: mapped on neither shore). On the blank disk and the DESKTOP.INF disk, both blobs;
  a disk with an accessory is REFUSED by the premises (ruling W4-R2: our own loader's first Pexec would clear the
  blob — it is never put back).
- **WHO RAN, CUT AT deskmain's ENTRY** (`OurBoot.ran`): the cycle profile differenced over the run — cycles in the
  blob, NOT ONE in the ROM's GEM text, NOT ONE in the Line-F handler's RAM copy — read as the run first arrives at
  `$fe272e`; a boot that fails it is REFUSED BY NAME and no `Boot` exists. Nothing is claimed of what runs after.
- **A HALT OF THE BUILD IS SAID** (`trap #7`: the desk door's vet, a routine not reconstructed): the run is stopped
  where the BIOS's handler for it is entered — at the longword the vector holds, vector number and all: the
  oracle's PC keeps the high byte a 68000 drops — and refused with the address in the blob.
- **BOTH SHORES AT THE SAME CHECKPOINTS** (`aes_ourboot.both_shores(a_pass, blob)`): the ROM's own run and ours from
  one machine, each stopped at its first arrival at each `Checkpoint` — a ROM address on the ROM's shore; on ours the
  build's own entry for it (a symbol), the same OFFSET INSIDE gem_entry (the `.S` is byte-pinned), or the same ROM
  address (deskmain); a built-in of the desk's stands WHERE THE DESK DOOR ENTERS IT (`AT_THE_DESK_DOOR`, read off the
  blob by `transcription.desk_door_bindings`) — the ROM's address while the built-in is the ROM's, its thunk once it is
  flipped, where the served door answers it too (`served_door_of`, handed to `served_where_it_stands`), so the four
  built-in passes keep their stretches across the flip. A `Pass` begins AT THE PRE-INIT STOP (the boot's first pass) or AT
  deskmain's ENTRY THROUGH THE SERVED DOOR (ruling W4-R6, a labelled argument class: `answered_at_its_entry` — and a
  built-in of the desk's answered where the run arrives at it, `served_where_it_stands`): gem_main's teardown and
  gem_entry's second pass (deskmain answers 0), sh_cmd's four built-ins and the launch pass to dos_exec's entry
  (deskmain answers 1 after THE ROM'S OWN shel_write, called over each shore's stopped machine: the desk's call, the
  ROM's on both shores).
- **WHAT IS HELD AT A CHECKPOINT** (`compared`, `vet_alike`): the megabyte, byte for byte, every code address of the
  registry mapped back first, outside THE CLASSES (`classes_at`: each located through the machines' own pointers and
  the two stack pointers at the stop). TWO KINDS. THE LIVE ONES — PD0's live frames, the screen manager's saved
  context and stack — are NAMED by the comparison and REFUSED where named and not needed. THE DEAD ONES — the first
  stack's residue, GEMDOS's own stack, the BIOS's stack gem_entry's Super leaves, the BIOS's save frame, the
  basepage's register save area, the condition codes of the SR save words, the dispatcher's stack, PD0's stale
  context and dead frames, the Line-F mask word, the XBIOS door's parked return site — are residue two builds'
  frames happen to differ in or not: NOT named stop by stop, and EACH PROVED DEAD BY NOISE AT EVERY CHECKPOINT ON THE
  ROM'S OWN MACHINE (`noise_proved`: the ROM run on from the stop over noise arrives at the next with the same
  machine) AND ON OURS (`on_ours=True`: OUR build run on over the same noise, compared with its own plain run
  under the stricter leave-out — the dead classes and the blob alone, the live classes compared — since the ROM's
  shore cannot say what OUR code reads). The order of the checkpoints is held, and BETWEEN TWO THE SAME BYTES STORED
  on both shores (`stores_differing`: the write ledgers, not the values — how a clear of a byte that is zero already
  is held; a SET of addresses a stretch, so one store hidden behind another of the same stretch is not seen).
- **WHAT A CALLEE OUT OF THE SHELL IS HANDED** (`handed_through_the_door`, `vet_handed_alike`): PD0's live frames are
  a class, so the megabyte's compare cannot see an argument. At a callee's entry both shores stand on ONE stack
  pointer, and the bytes the callee will read — from above its return address to the top of the ROM's own argument
  slot — are compared exactly, by themselves: dos_exec's ten, a file built-in's four, a disk built-in's eight.
- **`$8990..$8993` IS A CLASS OF ITS OWN: A CODE ADDRESS'S HALF, MAPPED, NEVER DROPPED.** The usable-disk word the
  reader tests (`$8992`) is the low half of the first stack's top longword — a return address a `jsr` of gem_entry's
  pushed (whole after the `jsr` of size_theglo; its high word alone, over gem_entry's 1, at the loop's top). It is
  given the ROM's name through gem_entry's own offsets (`aes_ourboot.mapped_back`) and compared exactly.
- **THE REGISTRY'S THREE, ACTIVATED** (`aes_event.STORED_BY_GEM_ENTRY`): justretf's slot `$947a`, the tick glue's
  (`$947e`, the VDI's `USER_TIM`, the AES's contrl longwords, and the displaced-save longword `$948a` the teardown
  leaves the glue in) and the desk's trampoline slot `$8c32` are among `CODE_RELOCATIONS`, mapped WHERE A RUN ENDS
  (at a row's entry, and in a takeover's door: the full flip's). Each is proved a mapping by gem_main's stretches:
  un-mapped, the megabyte at deskmain's entry differs in its slots and nowhere else.
- **A STRETCH IS A ROW** (`aes_ourboot.Stretch`, `STRETCHES`; `tier3.stretch_on`; ruling W4-R11): gem_main, the `#E`
  reader, sh_main and sh_cmd are priced as the run between two checkpoints of a pass — each shore's own cycles in
  it (ours the blob's less its thunks, the ROM's in its AES text and Line-F handler), the screen manager's turn
  inside cut out and priced on a line of its own, THE OS BOTH RUN HELD TO ONE NUMBER (GEMDOS, the BIOS, the VDI,
  each shore's selector switch: the two runs made the same calls). On the shipped blob, as ctlmgr's rows are. Under
  each row: its ratio NET OF THE ROM'S LINE-F HANDLER (printed, part of no rule — and READ BACK:
  `aes_ourboot.stretch_lines_of` holds every stretch's line to its own integers, the battery holds it to the
  stretch's measured price and `test_status.py` holds STATUS's quotes to its digits) and the live classes it names. A
  row's case begins `LABELLED STAGING (our boot)`, and `ARGUMENT CLASS (deskmain served …)` where its pass goes
  through the served door. The registry's import READS THE DESKTOP.INF CAPTURE for them (`REGISTRY_READS`).
- **THE TWO STACK GATES ON THIS MACHINE** (`first_stack_used`, `kept_at_the_door`): the first stack's bytes off the
  run's own ledger beside the bound; and at every call out of the shell the callee entered on the ROM's stack
  pointer, the door's margin read off D3 — where the door keeps the SP our frames stood at — beside the bound's.
- **WHAT HAS NO MACHINE EVEN SO**: the `$2c` test's SKIP arm (gem_entry is entered once; its loop's `bra` goes back
  past the test — held by the pin and a labelled craft); a launch past dos_exec's entry (a real Pexec loads over
  the blob); the cartridge; anything past deskmain's entry on a machine of ours.

### A machine whose screen manager is ours — THE TAKEOVER (`aes_boot.booted(..., ours=)`, band 5 wave 2)

```python
blob = isr.blob_named("the bench blob")                    # or "the shipped blob"
m = aes_boot.desk_machine(ours=blob)                       # accessory_machine(first, second, ours=blob)
m.idle, m.resumed_in(m.screen_manager())                   # "the ROM's", "ours"
w = m.continued(aes_boot.mouse_to(136, 5))                 # IKBD bytes through the ROM's ACIA handler, to the next idle
w.observed, w.idle                                         # (("hctl_rect", (136, 5)),), "ours"
aes_boot.compared(rom_machine, m).differing                # [] — and .within: the bytes per class
```

- **What it is.** The ROM's own boot with one change, made at a stop BY ADDRESS, never by a count — THE BOOT'S FIRST
  ARRIVAL AT switchto's `rte` (`addrs.AES_ROM_SWITCHTO_RTE`; since band 5 wave 3, ruling W3-R2): the blob is laid, and
  the two longwords the machine keeps the screen manager's entry in (PD1's p_ldaddr; the PC of the frame psetup pushed
  for ctlmgr) are mapped through the relocation registry's entry `aes_event.SCREEN_MANAGER_ENTRY` to the blob's
  `aes_rom_ctlmgr`, found by symbol. No register is set. `ours_of(blob)` refuses a blob with no such symbol. The
  dispatcher's first pass resumes the boot's own process (PD0) there on every boot; the screen manager's frame and
  every loaded program's are still unpopped on their stacks. Wave 2's stop — the screen manager's own first entry — is
  kept as `laid=aes_boot.AT_THE_SCREEN_MANAGER_S_ENTRY` for one purpose: `test_aes_boot.py` holds that the two stops
  make ONE machine. It is too late for a door: on an accessory boot both accessories have by then been entered by the
  ROM's gotopgm and stand parked inside the ROM's aes_entry.
- **Why at that stop.** On the accessory boot `Pexec` clears the largest free block — the harness's free window, the
  blob's span with it — before the screen manager first runs; nothing stores there after (held on every machine: the
  run's write ledger from the lay on).
- **What such a machine differs from the ROM-booted one in** (`by_nature`, `compared`): four classes, each located
  from the machine's own pointers — the dispatcher's dead frames, the screen manager's saved context, its stack span
  (all three DROPPED: the dead parts noise-proved, the live ones vetted by what the screen manager does when woken) and
  its p_ldaddr (MAPPED) — plus the blob's span. Where the two idle in two dispatchers (the screen manager parked
  last: OUR idle) the whole dispatcher stack is the class, and the Line-F mask word and the BIOS's last save frame
  may be NAMED per comparison (refused where not needed).
- **Which idle ends a run.** A process parks through the dispatcher of the build it runs; the last park decides.
  Every boot ends in the ROM's (the desk parks last); `Boot.idle` / `Machine.idle` says which.
- **`Machine.continued(...)`** receives `mouse_to(x, y)`, `ikbd(header, dx, dy)` and `CLICK_TICKS` through the ROM's
  own ACIA and Timer C handlers and runs on to the next idle. REFUSED BY NAME: a reception the idle's interrupt mask
  would never let in; a machine that never idles (the button held on a menu's item) — unless the run is ended at A
  NAMED STOP (`aes_boot.continued`'s `until` / `at`, band 6 wave 0: "A reception at a named stop", below).
- **THE STANDING LIMIT.** The blob lies in memory GEMDOS believes free. A takeover machine CANNOT BE CONTINUED THROUGH
  AN ALLOCATION THAT REACHES THE BLOB — a Malloc or Pexec of the desk's or an accessory's would be handed it — and a
  continuation that stores there, or leaves other bytes there, is refused by name. A case that stages a megabyte
  whose blob text it patched itself (the build's VDI under `trap #2`) hands it through `aes_boot.restaged(machine,
  memory)`: the labelled way.
- **Kept, though it runs the blob**: keyed by the pre-init machine's content AND the blob's (`derived.py` names the
  exception).
- **Who runs on one since FLIP 4** (ctlmgr bound in C): ctlmgr's OWN rows — the screen manager woken, both shores from
  a booted machine's idle to its next, ours over the takeover machine itself (`test/aes_ctlmgr.py`, below); THE
  HANDLERS' OWN ROWS, each measured where our ctlmgr arrives at our handler on it ("A HANDLER'S ROW AT ITS ARRIVAL",
  below); and every row whose run ENTERS the screen manager, whose machine is made ours from it or from our build's
  own run of its history (`test/aes_takeover.py`; "TIER 3: A ROW THAT SWITCHES", THE SCREEN MANAGER'S TURN).

### A machine whose TRAP DOOR is ours — THE DOOR TAKEOVER (`aes_boot.ours_of(blob, door=)`, band 5 wave 3)

A DOOR (`aes_boot.ours_of(blob, door=<declarations>)`, `desk_machine(ours=, door=)`, `accessory_machine(ours=, door=)`)
is the registry's declarations of the trap door applied at the takeover's stop beside the screen manager's entry, each
the same kind of mapping, each answered BY THE BLOB'S OWN ENTRY, found by symbol (a blob that links none is refused): a
VECTOR (`aes_event.GEM_TRAP_VECTOR`, `CRITICAL_ERROR_VECTOR`: the machine's own longword, `THE_MACHINE_S_VECTORS`) must
hold the ROM's handler there and is given the blob's; A LOADED PROGRAM'S FIRST-ENTRY FRAME (`aes_event.PROGRAM_ENTRY`)
is found by WALKING THE MACHINE (`aes_event.first_entry_frames`: every process's `UDA_SUPER_SP` frame — an allocated
accessory's stack is a Malloc's, so no static tuple can name it). Vetted where the boot ends, each refused by name:
every mapped program entered through our gotopgm on its stack's top and parked in our text; each vector still ours (the
ROM's retake, restore_trap2 and giveerr put the ROM's back); and WHO RAN, read off the cycle profile from the lay on —
the ROM text each part stands for (`aes_event.ROM_TEXT_OF`) ran zero cycles and our handler ran.

- **THE DOOR** (`aes_event.THE_DOOR`, seven parts) is the door TIER 3 hands: every row from a machine's idle runs, on
  our shore, over `aes_boot.<machine>(..., ours=blob, door=aes_event.THE_DOOR)` (`aes_ctlmgr.our_machine`; "ctlmgr's
  OWN ROWS", below) — the accessory machines' rows since the narrow door flip, THE DESK'S OWN MACHINE'S SINCE THE
  FULL FLIP (band 5 wave 4, slice F: `$88` is the build's at every run's entry, so the machine must hold it as it
  stands; that machine is wave 2's takeover still, ruling W4-R10, and outside the door's eight longwords byte for
  byte what it was). ITS PARTS: THE TRAP DOOR'S THREE (`THE_TRAP_DOOR`, wave 3's narrow door: the vector `$88`, the
  programs' frames, the vector `$404`) AND, since the full flip, what the ROM's gem_entry and gem_main stored BY
  VALUE before the takeover's stop — justretf's slot `$947a`; the tick glue (`$947e`, the VDI's `USER_TIM`); the
  desk's trampoline slot `$8c32` and the USERBLKs walked from it; the two glues (the VDI's `USER_BUT`, `USER_MOT`).
  WHERE THE MACHINE KEEPS EACH IN A LONGWORD OF ITS OWN is `THE_MACHINE_S_VECTORS` (eight longwords: required to
  hold the ROM's routine at the stop and ours for as long as the door stands); the longwords a value only TRAVELS
  through (the AES's contrl, `$948a`) are the registry's, mapped where a run ends — `$948a` holds the VDI's own tick
  routine at every idle, on the ROM-booted machine and behind the door alike, so there is nothing of a door's to map
  there; contrl is rewritten by every VDI call, so it cannot be required to hold ours for as long as the door stands.
  THE EIGHT LONGWORDS ARE LAID BY THE HARNESS over what the ROM's own start-up stored: a door TAKEOVER, A LABELLED
  STAGING (ruling W4-R2) — the table's legend says so for the rows from an idle; their own names do not (STATUS
  AWAITING (23)). EACH PART IS A MAPPING OF A STORE
  THE BUILD'S OWN START-UP MAKES (`MAPPING_PROVED_BY`: gem_main's stretches on the our-boot machine for the four
  added), never a poke. WHO RUNS THEM is read where something enters them — a CONTINUATION, profiled, on the
  ROM-booted machine and behind the door (`test_behind_the_door_a_continuation_runs_our_glue_and_our_trampoline_...`):
  behind THE DOOR the ROM's text of every part runs 0 cycles and our entries the ROM's own count, and the megabyte
  left is the ROM-booted machine's with every code address given the ROM's name through the registry
  (`tier3.mapped_back`) — and, in the dead spans alone, where a door routine's address was left in a frame. NOT
  ENTERED BY ANY RUN: justretf's slot (no hand reaches drawrat). WHO ASKS FOR A DOOR MACHINE is a held list
  (`test_who_asks_for_a_door_machine_is_a_list`). "Ours" on a door machine is the trap door, the programs' entries,
  the critical-error handler, the screen manager, the interrupts' glue and the desk's trampoline; THE LINE-F TABLE
  behind `$2c` is the ROM's (ruling W4-R3, band 6) — the desk's AES calls are the ROM's on both shores.
- **THE PROTOTYPE DOOR IS RETIRED.** The takeover was first proved with a door assembled beside the blob
  (`test/acc/protodoor.S`), while the shipped door (`src/aes/trapdoor.S`) was linked and bound by nothing. The shipped
  door was held to the prototype's bytes, boots the same machines and gives the stack battery's measured runs the
  same depths to the byte — so every proof is made with the blob's own door, and the prototype, its helper and the
  test that held the two equal are gone.
- **A PARTIAL DOOR IS REFUSED BY NAME** where it is laid: the vector mapped while a loaded program's first-entry
  frame still holds the ROM's gotopgm (who-ran is read per DECLARED part, so the ROM's gotopgm would run unseen
  behind a door of the vector alone). A door of the programs alone is refused where the boot ends. AND A TAKEOVER
  MACHINE NEVER STANDS IN THE ROM'S TEXT OF A ROUTINE IT CLAIMS: a boot stopped (`until=`) before the screen
  manager's first entry is one only while the frame switchto will pop for it holds our entry and nobody runs it.
- **WHAT A DOOR MACHINE DIFFERS IN** (`aes_boot.by_nature`, `compared`): wave 2's classes per process — the screen
  manager's and each program's saved context and stack — and a wait's parameter where BOTH machines hold an address of
  the waiter's own stack there (`PARKED_ADDRESS`); the vectors are mapped back (`mapped_back`), never dropped.
- **WHICH DISPATCHER IT IDLES IN.** A process parks through the dispatcher of the build it runs, and the last park
  decides: behind our door an accessory that parks last parks through OURS. Every accessory machine of the rows
  idles in OUR dispatcher where the ROM-booted one idles in the ROM's (`aes_ctlmgr._taken`, `TWO_IDLES`: the Line-F
  mask word and the BIOS's last register-save frame named in that comparison, each refused where not needed).
- **REFUSED BY NAME**: a door the ROM took back where a boot or a continuation ends — and INSIDE A TIER 3 RUN, by
  the registry's own vet (`tier3.vet_no_slot_names_the_rom`: the machine came with ours in `$88`, so a ROM address
  there where the run ends is a store, the ROM's retake's — RED on both kinds of row over a stand-in store,
  `test_aes_ctlmgr.py`: no accessory mode calls a retake); a boot or a continuation that stores at `$0..$7` (on the
  machine that is the ROM's shadow and a bus error — what six accessories each in a six-way wait do: get_evb answers
  0 for the empty list). The seven-accessory machine (`aes_boot.seven_accessory_machine`, `make preinit-acc7`) has
  NO takeover: its boot's six `Pexec(3)` clears saturate the kit's write ledger before the lay.
- **A DOOR BOOT SWITCHES THE ORACLE'S CYCLE PROFILE ON AND OFF for its own run**, and the kit has no reader of that
  switch: one begun inside another profiled measurement would end that measurement's tallies unseen. The harness
  keeps its own ledger (`aes_event.profile_held`). WHO HOLDS IT, by name, for the length of its own run: Tier 3's
  three measuring paths (`_profiled`, `RomBench._call`, `_run_to_its_next_idle`), a door boot (`aes_boot.booted`)
  and the stack battery's door run (`aes_stack._door_run`) — each with a RED of its own. WHO ASKS IT, and REFUSES BY
  NAME to begin while anyone holds it (`vet_the_profile_is_free`): the door boot and the stack battery's door run
  (Tier 3's paths hold and do not ask: `_profiled` nests `_call` by design). Ask a door machine BEFORE a
  measurement's own runs begin, as `tier3._two_shores` does (a kept derivation asked beforehand runs nothing). THE
  OUR-BOOT'S WATCHED RUN (`aes_ourboot.watched_over`) asks and holds it too, FROM ITS FIRST TALLY TO ITS LAST, and
  imports the tallies' module (`bench/tier3.py`) BEFORE switching it on: that module's first import in a process
  derives kept answers, and one SAMPLED to be made again (`derived._sampled`) is a profiled step of its own
  (`aes_desk.stepped`: reset, on, OFF) — begun inside the run's first tally, which stood outside the hold, it left the
  ROM's shore 0 cycles in its own text on whichever worker's salt sampled one first (deterministic, and older than
  band 6 slice F4's prep). Two labelled crafts pin both halves (`test_aes_ourboot.py`). The trap door's own battery's
  run (`aes_trapdoor._run`) asks it too since that prep's second review. NOT IN THE LEDGER: a test that switches the
  profile itself by `emu.prof_enable` — a run of its own that derives no door boot inside it; a kit accessor is owed.

### `aes_boot._Run` — EVERY ARRIVAL AT A STOP IS A STOP (band 5 wave 3)

The run leaves a stop by one instruction with that PC alone disarmed, then arms every stop again: two arrivals at one
PC with no other stop between are two stops (before wave 3 they were counted once — a zero stayed honest, a count did
not). A run ENTERED at one of its stops (a machine continued from its idle's poll; a boot entered at its `until`)
does not count the entry: the oracle's first resumed segment runs no instruction, so that segment is taken again
(`_Run._stepped_off`) — and such a run goes on to the NEXT arrival; it does not return where it stands.

### THE GEM TRAP'S HANDLER IS PER SHORE (band 5 wave 3)

`aes_event.VDI_TRAP` is the handler the SNAPSHOT's `$88` holds: the ROM's. A machine whose trap door is ours holds the
build's own, and a watch keyed on the ROM's sees no trap there. So: in a slice's end (`trap_taken(VDI_TRAP, n)`)
`VDI_TRAP` is a NAME; `Marks` and `Timeline` are keyed on the handler their run's own machine holds
(`.on(aes_event.gem_trap_on(memory))` — `_marked_run` does it; Tier 3 keys the ROM's marks on the row's machine and ours
on that longword as the registry maps it at a run's entry, `tier3.our_gem_trap`); `aes_fslib.VdiCalls(trap=)`,
`aes_switch._LoopStops(trap=)`, `aes_stack._watched_from_its_frame` / `_arrivals_from_its_frame` take theirs from the
image they run over. A watch keyed on another handler than its machine holds is refused "A WATCH GONE BLIND" — WHERE
IT IS ARMED OVER THE MACHINE, before the run's first instruction (a watch whose only stop is the trap never stops
when it is blind: a vet at a stop alone let such a run end with no arrival): a marked `DoorStops` in
`aes_event.run_watched` (`armed_over`: its marks against `$88`) and again at every stop; `_ExceptionsOn`,
`_ArrivalsAt` and `_LoopStops` in the three functions that arm them (`vet_a_handler_of_the_machine`: the handler is
what one of the machine's exception vectors holds); an `EntryStops` handed the ROM's handler as an entry likewise.
NOT VETTED AT ARMING: Tier 3's own two marked runs (`tier3.py`: the ROM's through `watched_original`, ours through
the bench) — their marks are keyed from the row's machine by construction (`the_rom_s_gem_trap`, `our_gem_trap`) and
vetted at each stop; a watch class run by another road than these is its author's to arm. A new site that spells `VDI_TRAP` reddens
`test_every_site_that_names_the_rom_s_trap_handler_is_listed` until it is read.

### AN ARRIVAL — a routine of another process met where the ROM's own caller calls it (`test/aes_gemctrl.py`)

The screen manager's handlers (`src/aes/gemctrl.c`: ct_msgup, hctl_window, hctl_button, hctl_rect) run in the screen
manager's process, called by its main loop — ctlmgr. A case of one is never a frame somebody wrote. It is AN ARRIVAL
(what follows is the arrival OF THE ROM'S ctlmgr: the machine a case's TIER 1 runs over, and its registry row's; the
case's TIER 3 is measured at each shore's own — the next section):

- A MACHINE THE ROM BOOTED (above), its accessories having opened windows and registered a menu entry by their own
  AES calls;
- THE ROM'S OWN DISPATCHER RUN FROM THAT MACHINE'S IDLE (`AES_ROM_DISP_LOOP`, as `aes_event.dispatched` enters it),
  interrupts taken at its idles and at its polls that are no idle exactly as `aes_switch.scheduled` takes them
  (`aes_event.interrupting`: a `chain` `{idle: (interrupt, ...)}`, `at_polls`) — the mouse onto a gadget, a click or a
  press held, a drag, the menu — STOPPED AT THE HANDLER'S FIRST INSTRUCTION, at its n-th arrival there
  (`Arrival(machine, chain, routine, which, at_polls)`, `aes_gemctrl.at`: a kept derivation, keyed by the machine's
  content). A chain that idles with nothing left before the arrival, or that arrives with a delivery still due, is
  refused by name;
- the arguments are the frame the ROM's caller pushed, the machine every byte of RAM there. One arrival is the
  BOOT's own, not a dispatcher's: the desk's menu_bar posts the screen manager a click and the ROM's boot calls
  hctl_button with it before its first idle (`aes_boot.booted(until=)`).

THE DIFFERENTIAL STARTS THERE — the ROM's routine and its twin from that entry, on the harness's stack (the screen
manager's own frames above the entry are untouched by either). A HANDLER THAT RETURNS without a switch (a click: the
button is up again where the screen manager runs) is a door user's differential and a priced row
(`aes_event.run_guarded`, `register`). ONE THAT LEAVES BY THE DISPATCHER is a row that switches, THE SCREEN MANAGER
ITS PROCESS (`aes_event.woken_row`): its own deliveries are numbered from ITS entry — at an idle (a wait that
blocked: a gadget watched, a drag), at a poll that is no idle (the button's rise while the handler YIELDS: it stays
ready, so the machine never idles), or at a door call (below) — and an accessory's or the desk's turn inside it is a
foreign window, the ROM's own code on both shores. What that taught, each held by a test:

- THE DISPATCHER'S OWN DOOR CALLS ARE NOT THE CALLER'S (`aes_switch._Idling.KEEPS_THE_DISPATCHER_S_CALLS_OUT`). A
  button change delivered at a poll while the caller yields BY A DSPTCH OF ITS OWN is posted by the dispatcher's
  forker — bchange's post_button, a door entry. Inside a door call that blocked it was never counted (an entry
  reached inside an open call is no call); outside one the ROM's watched run counted it as the caller's next door
  call, which the C's forker (it calls the entry's core) hands to no door. From the caller's dsptch until disp enters
  a process, no door entry is a stop of a scheduled run. (The rule also took that post_button out of EIGHTEEN
  earlier rows' `Scheduled.calls` — rows that are themselves a door entry, asleep with no call open: none a door
  user's, so nothing compared it; `test_aes_switching.py` holds, row by row, that what the rule leaves out is the
  forker's post_button and nothing else.)
- A HANDLER WHOSE FIRST SWITCH IS ITS OWN DSPTCH, AFTER DOOR CALLS OF ITS OWN (an arrow: the lock let go, the message
  written, then a yield; ct_msgup after its ap_sendmsg) has no byte-for-byte compare AT THE DISPATCHER: no road stops
  a door user's child at a dispatcher it reaches outside a door call (`interrupted` ends at a door call that blocks;
  `switches_where_the_rom_does` forks a core that reaches no door). It is held by the companion's compare of the
  image AT EVERY DISPATCH — a page named, not a byte — and the premise, on the ROM, that the run yields there.
- A SPIN IS TAKEN OUT OF AT A DOOR CALL. A sizer held below the smallest size makes every wait of gr_rubwind return
  at once (the ROM waits for the mouse to leave the CLAMPED corner's pixel): the run never idles and never yields,
  so the button's rise can be delivered nowhere but at a door call's entry (`at_calls`) — a row that takes one
  delivery at an idle and one at a door call, in one derivation.
- A ROW'S OWN BY-NATURE BYTES (`aes_switching.SwitchingRow.also_dropped`): bytes BOTH builds store, each its own.
  At a real arrival the mouse is shown, so the menu's ct_mouse(0) re-shows it and contrl[3] is the ROM's stack word
  (`ctrl.c`'s MISSING ARGUMENT) — the last VDI call of four of hctl_rect's cases (three priced rows, one at Tier 1
  only); each is held to NEED its drop (its companion red in that word without it). Dropped at Tier 3 by name (and held
  to our run's ledger, as every drop is); left out of the companion's end compare AND of its images at every stop
  (`aes_switch.scheduled` / `modelled`, `left_out_beside`), each byte required to be one the ROM's run stored (the next item); the
  battery that declares it holds the C's value there, and both censuses count it (`test_aes_event.A_ROW_S_OWN`,
  `test_tier3`'s companion test). Reach for it only where nothing can be staged: the word is written DURING the run.
  `companion(at_stops_only=)` is its narrower sibling for a word a later call of both builds overwrites before the
  run ends (left out of the images at the stops, compared at the end) — REFUSED where the row passes without it.
- A ROW'S OWN BY-NATURE BYTES ARE CENSUSED BY THE ROM RUN'S STORES (since band 6 slice F3 stage 2's third fix pass, the
  orchestrator's ruling (a)). A row that names bytes of its own by nature (`also_dropped`: ct_mouse's stale count, the
  XBIOS and BIOS doors' parked returns) has them left out of its companion's compare and dropped at Tier 3 — so each
  must be a byte the ROM's run STORED, or the name would excuse a store of the C's alone.
  `aes_switching._its_own_by_nature` reads that off the WRITE LEDGER of the ROM's run — its replay over the row's
  settled machine (`_replay_of`, the same replay every settling makes, held to leave the scheduled run's memory) — and
  refuses by name ("named by nature, and never stored by the ROM's run") any named byte the ledger lacks. Until that
  pass it asked whether the byte's VALUE changed, which refused a byte the ROM's run stores again with the value it held
  (the BIOS door's park over `$95af`, `$fe` before and after). MEASURED NARROWNESS: of the 530 registered rows that
  switch, the 16 that name bytes (drive_check's 3, app_blddesk's 4, hctl_rect's 3, do_dopen's 2, the four new) and the
  one Tier-1-only stale-count case have the same excused set under both censuses but the four new rows; the 514 others
  name none. The same reading admits the seven arrivals that hold drive_check's own park
  (`test_desk_supp.PARK_HELD_AT_ARRIVAL` ×2, `PARK_HELD_WAVE_2` ×5, each class read off its arrivals: the ROM's run
  stores the park again, `fe 1b b2` over `fe 1b b2`), and band 6 slice P7 REGISTERED THEM. The switching rows' own census
  (`test_aes_event.test_every_row_that_switches_drops_what_its_own_scheduled_run_changes_and_the_census_says_which`)
  still asks for a CHANGED byte of a row's own drop on every row but one class, for which it reads the store: named
  beside the save word's pair (`STORED_WITH_THE_VALUE_THE_MACHINE_HOLDS`), A ROW'S OWN BYTES STORED WITH THE VALUE ITS
  MACHINE HOLDS. That class is backed by the store and guarded both ways (`test_aes_event._vet_a_row_s_own`): a row in
  it must change none of its bytes, or the exemption is stale, and every byte it names must be one the ROM run's write
  ledger stores (`aes_switching.its_own_unstored`, the companion's own spelling), so no row joins the class on a value
  comparison alone. `test_the_stored_unchanged_class_is_refused_off_its_ledger_and_off_a_change` keeps both refusals
  in the suite: a class row widened onto `$95ad` (never stored, so equal) is refused off the ledger, and a row whose
  run changes the park is refused as stale when it is joined to the class. (At P7: 537 registered rows that switch, 23
  that name bytes, 514 that name none.) A mutant that turns the census back to
  value-change reddens the four rows; one that makes the C store a named byte the ROM's run never stores is refused by
  the census. THE REFUSAL STANDS IN THE SUITE (the fourth fix pass): every registered name is honest, so
  `test_desk_supp.test_the_census_refuses_a_park_name_widened_onto_a_byte_the_rom_s_run_never_stores` takes
  drive_check's registered row, widens its park name one byte down onto `$95ad` (a byte its ROM run never stores) and
  holds the companion to refuse it by name — a census that excuses every name, or reads its "stores" off the staged
  machine, now goes red. WHAT THE CENSUS CANNOT SEE: the ledger is address-only, so a wrong VALUE the C stores in a
  named byte the ROM's run stores (`$95af..$95b1`) passes the row's companion and its Tier 3 row, and is caught by the
  Tier 1 cases alone, which compare those bytes whole (measured: close_folder's C storing `$5a` at `$95af` reddens only
  its two Tier 1 cases) — each of the four rows has one.
- A ROW REGISTERED FROM A CAPTURED MACHINE MAKES THAT CAPTURE AN INPUT OF THE REGISTRY'S IMPORT — and so of every
  make target whose recipe imports it (`shipped-glue`, `derived`, the table), not of the suites alone. A tree that
  was ever built hides a missing prerequisite for ever; an empty one dies at the first importer. The Makefile names
  them once (`REGISTRY_READS`) and `test/test_makefile.py` holds that every Python recipe has them. PROVE A SLICE
  THAT ADDS A BUILD INPUT FROM A COPY WITH NO `build/` AT ALL (`make gates`), not from fresh captures dropped into a
  built tree. And keep a machine only UNREGISTERED cases use out of the import (`gadget_arrival_later`).
- A LOCAL THE ROM NEVER SET IS GREEN ON THE HARNESS'S STACK AND NOT ON THE MACHINE'S. The differential enters both
  shores on the run's own zeroed stack band, so a frame word the ROM reads without writing it (hctl_window's x, y,
  w, h for a window that is not the top one) is zero on both — while at the real arrival it is the residue of the
  caller's earlier calls, the same words every time (halves of a ROM and of a RAM address). An arrival is where that
  shows: read what the ROM's NEXT callee is handed there, across several arrivals, before calling a never-set word
  "any value". It is then a DECLARED DIVERGENCE (STATUS), not a fidelity claim. (A handler's Tier 3 row IS on the
  machine's stack since wave 2's close: there the words are a class the rows that send them name — next section.)

### A ROUTINE THAT LOADS A PROGRAM — the ROM's boot continued in place, GEMDOS replayed (`test/aes_loader.py`, band 5 wave 3)

The accessory loader (`src/aes/loader.c`: sndcli, ldaccs, cre_aproc; free_accs beside them) cannot be run as every
other AES routine is. A case of the kit's differential runs the ROM's routine on the harness's own stack band, in the
free window of the machine — and sndcli's `Pexec(3)` hands the program THE LARGEST FREE BLOCK AND CLEARS IT: that
window, the run's stack with it. So the ROM's shore is the ROM's own boot, IN PLACE:

```python
arrived = ld.boot_arrival(ld.SNDCLI, aes_boot.accessory_preinit(), disk)   # the boot stopped at its first call
second = ld.next_arrival(ld.SNDCLI, arrived)                               # ...and at its next
ran = ld.returned(arrived)                                                 # the ROM's own run, to the return: a Ran
ld.held_twice(arrived, ld.ROM_FRAMES, ld.HOST_FRAMES, ld.LINE_F_MASK, steers=(...))
```

- **AN ARRIVAL** (`Arrival`) is the boot stopped where ITS OWN CALLER calls the routine (`aes_boot.booted(until=)`,
  then `run_on` from stop to stop): every byte of RAM, the whole register file, the disk as the boot has left it, the
  arguments read off the frame the caller pushed. A run is never ENTERED at the address it is to stop at
  (`next_arrival` runs past the arrival's own return first; `run_on` refuses such a run by name).
- **THE ROM'S RUN** (`returned`) is that boot continued to the routine's return on the machine's own stack, through
  `aes_boot`'s device model, and WATCHED AT `trap #1` (`_GemdosWatched`: GEMDOS's entry as the machine's vector holds
  it, and the two places the AES's glue traps from, read off the ROM's bytes). Each call is kept as a `Call`: its
  function, its frame's own bytes, D0 where the trap returns, EVERY BYTE OF RAM GEMDOS CHANGED (the program it
  loaded, its own records, the sectors the model laid), and what the routine itself changed before it. A trap from
  anywhere else, a function the module does not name, or a stop out of turn is refused by name.
- **THE C'S RUN** (`the_c_s`) is the host core over the arrival's megabyte with GEMDOS REPLAYED from that run: each
  `trap #1` of the C must be the ROM's next call (the function, the frame); the megabyte the C has made BY THEN must
  be the ROM's at that call; it is answered the ROM's D0, the bytes GEMDOS changed laid over the image. Where it
  returns, its answer and its megabyte are the ROM's, and it holds no host slot.
- **IN A FORK FIRST.** A refusal cannot be raised through the C that made the call — the hook would answer a
  fabricated 0 and the C would run on over it — and a C that parted from the ROM may store anywhere. The run is made
  in a fork (`aes_event.in_a_fork`, every hook as the pass bound it), where a refusal says its words and ends the
  fork; the run in process is made only once the fork came back clean. A mutant is then a FAILED test, never a dead
  worker.
- **THREE CLASSES DIFFER BY NATURE** (`Classes`), each located from the machine's own pointers or the header's
  table, each NAMED PER CASE and REFUSED where the two megabytes never differ in it: the ROM's own frames (the
  running process's stack below the stack pointer the routine was called at — its `link` frames, its Line-F calls',
  GEMDOS's trap frames), the host's frames (the host slots the routine's C claims, by role), the Line-F mask word.
- **HELD TWICE** (`held_twice`). A store the C skipped that changes nothing — the count cleared where it is already
  0 — is invisible to an end compare. So the case is held again over the same arrival with EVERY BYTE THE ROM'S
  ROUTINE STORED WITHOUT CHANGING IT INVERTED (`silently_stored`: the first run's write ledger outside its GEMDOS
  calls — the kit's attribution pass, made by hand), the ROM's own run made again from that machine. Left as they
  are: what no C stores by nature (the ROM's frames, the mask word, the words the ROM parks its status register
  in), and a word that STEERS the run (a count the routine indexes by before it stores it back), by a reason
  (`aes.steers`) — each HELD NEEDED, asked of the ROM alone (`steers_the_rom`: with that reason's words inverted too
  its run is refused, or makes other calls, or changes the machine elsewhere). ONE RUN CANNOT BE HELD TWICE: six
  loads store more bytes than the kit's write ledger holds (`Ran.silent` is None), and the battery holds that too —
  a case named "once" whose ledger did not saturate fails.
- **A BROKEN ACCESSORY IS A PATCH OF ITS OWN CLUSTER ON THE DISK** — the program header's magic, or its BSS length —
  which nothing reads before `gem_entry`: the disk is still the disk the capture booted with (the device model
  holds its BPB and serial). The BSS that leaves under a descriptor's 2,226 bytes is computed from the ROM's own
  run over the unpatched disk, never typed.
- **AN ARGUMENT CLASS** where no boot makes the machine a case needs is an arrival WITH BYTES LAID OVER IT
  (`staged`), labelled where it is made; the ROM's own run is then made from THAT machine, in place, as from any
  other (the allocated count at 1; the count its caller pushed at −1; the usable-disk word at 0).
- **WHAT IS NOT HELD SO**: free_accs (no boot calls it: the booted machines at their idle through the kit's
  differential, each `Mfree` answered what the ROM's own GEMDOS answers THAT block's Mfree over that machine, asked
  call by call outside any run of free_accs — an argument class, no replay of a run); sndcli's open-fails arm (the snapshot,
  `aes_shell`'s scripted trap); the cartridge arm (the C halts by name, in a child).
- **THE BLOB ROWS — GEMDOS REPLAYED** (the narrow door flip; `aes_loader.replayed_megabyte`, `GEMDOS_REPLAYED`).
  Tier 3 prices a call both shores make from one machine on the harness's own stack, which a routine that really
  loads a program cannot be. What can be is the routine over ITS ARRIVAL'S MEGABYTE with GEMDOS replayed from the
  ROM's own in-place run of that arrival, by the recording, scripted trap every GEMDOS-calling row is priced over:
  each `trap #1` is answered the D0 the ROM's own GEMDOS answered and recorded (both shores held to the same calls,
  frames and order by the ledger), and every byte that GEMDOS stored is LAID BEFORE THE CALL — a labelled staging,
  said in each row's name: the program stands in memory before it is "loaded". BUT A STORE THE ROUTINE READS
  BETWEEN TWO OF GEMDOS'S IS LAID AT ITS CALL: the DTA, which each search fills anew and ldaccs hands sndcli the
  name out of — laid first it holds its LAST value and both passes load the last file found (the row "ldaccs, two
  accessories" was that, until the flip's fix pass). A row whose searches leave the DTA more than one value says so
  (`DTA_AT_ITS_SEARCHES`; its name: "the DTA laid at each search") and runs over `DtaFilledAtItsSearches` — the
  recorder with a third table, the 44 bytes each search left, copied to the DTA by the handler at Fsfirst and
  Fsnext, on both shores and by the host twin; a row that names it and does not need it is refused.
  (A SIBLING, band 5 wave 4: the `#E` reader's Tier-1 cases run over `aes_geminit.ReadLaid` — the recorder with
  the FILE'S BYTES as its third table, copied to the caller's buffer by the handler at Fread on both shores.)
  **THE STAGING IS HELD TO THE ROM'S RUN** (`aes_loader.vet_the_replay_is_the_run_in_place`): both shores of a blob
  row run over one machine and one script and are compared with each other, so the ROM's shore of each of the SEVEN
  replayed rows — the ROM's routine as the kit calls it over the row's own machine — is held to the ROM's own
  IN-PLACE run of that arrival: its GEMDOS ledger that run's calls frame for frame, its answer, and its megabyte
  where it returns outside classes NAMED PER ROW and refused where unneeded (the in-place run's frames on the
  process's stack; the replayed trap's vector and band; the harness's stack; psetup's SR save word, level 3 in the
  boot and 7 in a kit call; a word of the glue's staged stale that the routine never stores). A script with two
  answers swapped, a last answer GEMDOS did not give, a call's stores not laid and the DTA laid first are each RED.
  Eight rows (sndcli 4, ldaccs 2, cre_aproc 1 — replayed — and free_accs 1, WHICH IS NO REPLAY: no boot calls it;
  an argument class over the accessory machine at its idle, said in its name), registered through the event
  layer's registrar (psetup's SR save word is settled as every such row's is). WHAT A BLOB STORES THAT THE ROM DOES
  NOT IS MAPPED, never dropped: the first-entry frame's PC (`aes_event.PROGRAM_ENTRY`) and, on the shipped blob,
  pgmld's command tail in the replayed trap's ledger (`TEXT_SITES`; ldaccs reaches the `.S` through sndcli:
  `TEXT_SITE_CALLERS_CALLERS`). The seven-accessory boot's cases stay Tier 1 (the registry's import reads two
  captures and no third).
- **A KEPT DERIVATION** (`run_on`, `derived.kept`), keyed by the machine's content: the megabyte, the registers, the
  disk. The whole battery is some nine seconds cold at four workers (its count is STATUS's, derived by `test_status.py`).
- **IT REACHES `aes_boot`'s RUN** (`_Run`, the CPU's accessors): the one run that serves the device model. A public
  door there is owed.

### A HANDLER'S ROW AT ITS ARRIVAL — measured where each shore's own ctlmgr calls it (`tier3.at_its_arrival_on`, wave 2's close)

Since FLIP 4 nothing but our ctlmgr runs our handlers, so a handler's Tier 3 row is measured THERE, not as a kit
call over the ROM's arrival's machine:

```python
cm.register_handled(name, cm.Handled(arrival,                    # the case's own `aes_gemctrl.Arrival`
                                     differs,                    # the classes the two machines differ in where it returns
                                     row))                       # its own run as the row that switches it is, or None
tier3.at_its_arrival_on(blob, name, handled)                     # both shores, measured and held
```

- **ONE RUN A SHORE** (`aes_switching.ThroughAHandler`), a bench run of code in place from a booted machine's idle:
  the ROM-booted machine on the ROM's shore, THE TAKEOVER MACHINE of the same boot on ours. Through the case's chain
  to the handler's first instruction — the ROM's ctlmgr calling the ROM's routine; OUR ctlmgr (and our handlers above
  the one arrived at) calling OUR core — AND ON THROUGH THE HANDLER TO ITS RETURN, on the screen manager's real stack.
  THE ROW IS THE SLICE between the arrival and the return (the address the caller left at the arrival's stack
  pointer, reached with that frame popped).
- **TWO WATCHES IN TURN, NEITHER NEW.** To the arrival, `aes_switching.ToAnArrival` (a run from idle: every turn a
  window). From the arrival on, the very watch a kit call of the handler is followed by — `aes_switching.Switching`,
  the screen manager its process, round the door's `DoorWindows` — made AT the arrival, so the row's own deliveries
  are laid at ITS idles, polls and door calls, numbered from the handler's entry, exactly as its registry row
  (`aes_switching.settled`) derived them. A row is therefore held to everything a row that switches is held to on
  the kit's path: one schedule, the windows of the ROM's processes equal to the cycle, the same door calls handed the
  same frames, the image at every stop, the OS both run equal, the identity, both counts.
- **WHAT ELSE IS HELD**: the frame our ctlmgr hands the handler is the ROM's; the image at every stop on the way and
  at the arrival; WHO RAN (`vet_who_ran_the_handler`: from the machine's idle to the return not one cycle of ours in
  the ROM's own text of the handler nor in the ROM's ctlmgr, some in our core; our slice's cycles in the AES's ROM
  exactly its windows of the ROM's processes); THE MEGABYTE WHERE THE HANDLER RETURNS, outside the classes the row
  names — `aes_ctlmgr.CLASSES`, as a woken row's: EACH MUST DIFFER — and the row's own named windows (its
  `also_dropped`: each must differ too); the streams. To find a new case's classes, run it with none named: the
  refusal lists what the two machines differ in.
- **ITS COSTS ARE THE SLICE'S IN THE TABLE'S UNIT**: the kit's entry constant is added to both, as every row's costs
  carry it. MEASURED WHEN THE ROWS MOVED: every one of the 33, on both blobs, costs each shore TO THE CYCLE what it
  cost as a kit call over the ROM's arrival's machine — no pin of either shore moved — which is also what makes a
  fall back to the kit's road invisible to a pin: THE ROAD TAKEN IS HELD BY ITSELF (two tests ask that the table and
  a named blob go through the arrival).
- **THE CALLEE-SAVED FILE IS HELD AS A KIT CALL HOLDS IT** (`vet_the_handler_kept_its_caller_s_registers`): the kit's
  `watched` loop hands a watch the PC, A7 and the memory only, but the oracle's CPU stands stopped with its whole
  register file, and the two marks read it (`aes_boot.registers_at_the_stop`: Musashi's own accessor, the reach the
  ledger already lists as an owed kit accessor). Where our handler returns, D2-D7 and A2-A6 hold what its real caller
  held where it called — refused by the register's name. It is the ONLY thing that sees a clobber of a register dead
  in ctlmgr (the review's mutant: `moveq #-1,%d7` in hctl_rect moved cycle pins and nothing else before the hold).
- **WHAT A KIT CALL HELD AND THIS DOES NOT**: nothing of the CPU; of the memory, the screen manager's two spans are
  classes where the handler returns (two builds' frames). And a row's registry drops (the kit path's) are no longer
  what its measurement leaves out — they are what its Tier 1 companion stages and compares; the table prints the
  classes. TWO SOFT EDGES OF "NEEDED, OR REFUSED", said: a row's own window (`also_dropped`) is needed where ANY byte
  of it differs — one named two bytes too wide still passes (the classes are located centrally, the save frame's
  width is pinned: this is the three stale-count rows' window alone); and on a handler that does next to nothing the
  four classes every row names already differ AT THE ARRIVAL — "each must differ" is then a fact of the road to the
  handler, not of the handler. A window left out AT THE STOPS ALONE (`Handled.at_stops_only`) must differ at a stop of
  the handler's own run, or the row is refused.
- **WHAT IS NOT MEASURED SO, each said in the battery**: ct_msgup's rows — GCC inlines it into its two callers on both
  blobs, so no run arrives at its entry (asked for, the run is refused where the machine idles with the handler
  never called); its inlined copies are run by hctl_window's and hctl_rect's rows here (the sweep kills a mutant of
  its body by those rows) — and THE BOOT'S OWN ARRIVAL, which no run from a machine's idle reaches (our ctlmgr is held
  to arrive there with the ROM's frame; the row stays a kit call).
- **A DELIVERY AT THE ROM'S DISPATCHER'S OWN POLL** (the first dispatch of a run from idle, before any process is
  entered) queues the ROM's fork codes for the ROM's forker, at a poll that is no idle as at an idle: both are kept
  as a window's are (`Switching._lay_for_the_rom_s_forker`) — found by the first row whose chain delivers at such a
  poll and then asks, where its run ends, that no slot names the ROM.
- ON A BLOB, WHAT A ROW HOLDS WHILE ITS PROCESS IS PARKED was its cycle pin's alone until FLIP 4: the image was
  compared where the run ends. SINCE THE FLIP THE IMAGE IS HELD AT EVERY STOP OF THE DISPATCHER'S WATCH, on every path
  that measures a run that switches (`tier3._StopImages`, `vet_the_images_at_the_stops`: "TIER 3: A ROW THAT
  SWITCHES", THE BLOB-SIDE HOLD) — a store made before a yield and undone after it is refused by the stop and the page.
- A MACHINE THE ROM BOOTED WITH ITS ACCESSORIES HAS A THIRD PROCESS AND IS NO STAGED APPLICATION: the probe that keeps
  staged applications out of every registry tells them apart by what a loader leaves (`test_aes_pdpipe.py`,
  `an_accessory_the_rom_loaded`: the basepage sndcli parked, the PD's load address).
- THE PRICES' PINS HOLD OVER FRESH CAPTURES — a pre-init capture's clocks move, the cycles of a row over a machine
  booted from it do not (measured over two fresh sets) — but a PD's address is the layout's (an allocated accessory's
  lies where GEMDOS put its block: it moves when testacc.S grows): a premise names processes, never PDs.

- THE TRAP-SAVE EXCLUSION IS THE SNAPSHOT'S FRAME, AND A BOOTED MACHINE HAS ITS OWN. Every wait polls the keyboard
  through the BIOS, whose trap saves its caller's registers under `savptr`; the event layer leaves that frame out of
  every comparison — AT `aes_event.TRAP_SAVE_AT`, one frame under the savptr THE SNAPSHOT was captured with: the save
  area's top between two polls, one 46-byte frame lower where the capture landed inside a BIOS trap. A booted
  machine's savptr is always the top. So over an in-trap snapshot a comparison over a booted machine holds that
  machine's own frame (`$90c..$93a`) byte for byte — the ROM's saved registers against a host core's nothing: 27 of
  wave 1's handler tests were red over such a capture set, as committed. THE RULE: A COMPARISON OVER A BOOTED MACHINE
  STAGES `aes_event.savptr_in_the_band()` (what a registered row's companion and Tier 3 row do already; the
  handlers' returning cases and first halves, whose door images take no named window) OR NAMES ITS OWN FRAME
  (`aes_gemctrl.its_trap_save`, read off the machine's savptr, named only where it is not the snapshot's and cut
  to what the ROM's run stored: the turns). The frame is dead at a turn's start, noise-proven. Other batteries'
  compares over booted machines are not audited for it (STATUS, owed).

### AN ARRIVAL AT A TRAP, AND A TRIP — the door run from a program's own `trap #2` (`test/aes_trapdoor.py`, band 5 wave 3)

The trap door is entered by an exception and left by an `rte`: nothing of it is a call and its return.

```python
arrival = door.accessory_trap(door.FINDING_PAIR, door.FIRST_ACCESSORY, 1)   # the accessory's SECOND AES trap of that boot
landing = door.program_frame(arrival)[1]                                    # the PC the way out's `rte` pops
the_rom_s = door.trip(arrival, landing, profiled=door.profiled_spans(blob))
ours = door.trip(arrival, landing, blob, profiled=door.profiled_spans(blob))
assert not door.differing(the_rom_s, ours, classes, d0_high_differs=False)
door.vet_who_ran(the_rom_s, ours)
```

- **AN ARRIVAL** (`at_the_trap`, a kept derivation): the ROM's own boot of a pre-init machine stopped AT THE
  HANDLER'S FIRST INSTRUCTION where one named process traps for the n-th time with one selector — by address, and
  counted by who traps and with what, never by an instruction ordinal. The megabyte and the whole register file; the
  program's frame is under the supervisor stack pointer. A boot that idles first is refused by name.
- **A TRIP** (`trip`): the machine run on from the arrival, under the boot's own device model, to where the arm
  leaves the door — the `rte`'s landing in the program (the whole call, every process the dispatcher runs on the
  way), the handler GEM found in the vector (the VDI arm), GEMDOS's own trap handler (the Pterm arm: a checkpoint).
  THE ROM'S SHORE runs on in place. OURS is the same machine with a blob laid where the machine holds nothing
  (refused otherwise, and refused if the trip stores over it) and THE CPU ENTERED AT THE BLOB'S HANDLER — one
  register of the file, the PC. The vector is not touched, so every OTHER process's trap on the way is the ROM's on
  both shores: pick an arrival nobody else traps inside for a who-ran of zero (the first accessory's second and
  third traps of the finding pair), and say so where one does (appl_init's).
- **WHAT IS HELD** (`differing`): every register by name and the megabyte byte for byte outside the classes the
  case names — each a function of the two trips answering addresses off the machine's own pointers (the blob's
  span; the dispatcher's stack; the trapping process's saved D0..A5; its stack below the pointer the way out
  stored), each REQUIRED TO DIFFER — with a longword that holds a site of the door MAPPED (`mapped_back`), never
  dropped, and required to need the mapping; and the three off-image streams. `vet_who_ran` reads the cycle profile
  over the door's parts, the ROM's (`ROM_DOOR`) and the blob's (`our_door`).
- **LABELLED ARGUMENT CLASSES**: `relabelled(arrival, selector)` — a real arrival with D0's LOW WORD replaced, for
  the selectors no program of any boot traps with (201, 0); `through_ub_trampoline` — a staged call round a desk
  routine made to return at its first instruction.
- **TO ADD A CASE**: an arrival, the opcode its parameter block is held to carry, and — run with no class named —
  the refusal lists what the two trips differ in.

### A TURN — the screen manager's loop, both shores from one arrival at its top to the next (`test/aes_gemctrl.py`)

ctlmgr (`src/aes/ctlmgr.c`) is entered by no call and never returns, so nothing of it is a call and its return. What
both shores can run is ONE TURN of its loop, from an arrival at the loop's top (`AES_ROM_CTLMGR_LOOP`, `$fe49f2`) to
the next:

- `Turn(machine, chain, which, at_idle, at_polls, at_calls, chain_polls, budget, staged, also_dropped)`: the ROM's
  dispatcher is run from the booted `machine`'s idle through `chain` to the `which`-th arrival at the loop's top —
  THE START, every byte of RAM kept — and on, ON THE SCREEN MANAGER'S OWN STACK, the turn's own deliveries taken at
  ITS idles, polls and door calls (numbered from the start), to the next arrival. `turned(turn)` answers it as an
  `aes_switch.Scheduled` plus the handlers the ROM's ctlmgr called (read at their entries). One kept derivation.
- THE C'S TURN is `aes_ctlmgr_turn` over that start through the host's model with the door bound
  (`the_c_s_turn`); `held_to_the_rom_s_turn(who, turn)` holds it: idles and polls, every door call's frame in the
  ROM's order (the lock after the wait, let go after the handlers), each call's answer and image where it returns,
  the image at every dispatch, and the whole end image — outside the model's own drops, THE SCREEN MANAGER'S STACK
  (`its_stack`: the UDA's usable 1,196 bytes off the machine's pointers — whole at the stops, at the end only where
  the ROM's turn changed it), the machine's own trap save (above) and the turn's own named windows
  (`also_dropped`: REFUSED where the turn passes without them — the menu's stale count; WM_TOPPED's four stale
  words wherever the write carried them, vetted as the halves of a text and of a stack address).
- `staged`: A LABELLED ARGUMENT CLASS laid at the start on both shores, for what no machine reaches — gl_bpend at
  0, −1, 3 and above (the TWO_WAITERS machine brings it to 2 by itself: `ACC_DOUBLE`), a key in the screen manager's
  own queue (the ROM's nq run over the start: `a_key_in_its_own_queue` says what ROM road was tried).
- THE ONCE-ONLY PART and ictlmgr are met in the ROM's BOOT (`aes_boot.booted(until=)` at `$fe49d2` and `$fe4a6a`);
  the entry itself (`aes_rom_ctlmgr`) is read off both blobs (its frame no more than the ROM's 24 bytes; no return;
  the loop's order) and RUN there from the boot's first-entry machine, the bytes above its stack poisoned, to its
  first dispatch. ON A BLOB the loop is run WHOLE, from the real entry on the real stack: ctlmgr's own rows (next).

### ctlmgr's OWN ROWS — the screen manager woken, from the machine's idle to its next (`test/aes_ctlmgr.py`, FLIP 4)

ctlmgr is entered by no call and never returns, so its Tier 3 row is no call and its return. It is ONE WAKE, WHOLE:

```python
cm.register(cm.Woken("woken by a click on the top window's closer: …", gc.TWO_WINDOWS,
                     {0: (onto(gadget), ), 1: (click,)},          # what a user does, an idle at a time
                     (cm.THE_DISPATCHER_S_STACK, cm.ITS_SAVED_CONTEXT, cm.ITS_STACK)))   # what the two machines differ in
tier3.idle_to_idle_on(blob, name, woken)                           # both shores, measured and held
```

- **THE TWO MACHINES.** The ROM's shore: the machine the ROM booted (`aes_gemctrl.machine`), at its idle. Ours: THE SAME
  BOOT WITH THE SCREEN MANAGER OURS — the takeover machine itself, nothing laid over it: `aes_rom_ctlmgr` entered by
  the ROM's own switchto at the screen manager's first entry, asleep in its own frames on the screen manager's real
  1,196 bytes.
- **THE RUN.** Both shores are bench runs of code in place (`rom_bench.watched_original`), entered at the ROM's
  dispatcher's loop — where each machine stands idle — the chain's interrupts taken by the ROM's interrupt code on the
  ROM's run and laid at the same idles of ours (`aes_switching.IdleToIdle`: relocated by who takes them; the first is
  taken at the ROM's idle on both shores, and the fork codes it queues are the ROM's — excepted by slot and code as a
  window's are), to THE IDLE THE MACHINE REACHES WITH NOTHING LEFT TO DELIVER, where the watch ends the run. The kit's
  `measure` is not this run's door: it enters a C function and compares a return.
- **NO PROCESS OF ITS OWN.** Every turn is a window, of the kind read off the run: the screen manager's — OUR ctlmgr's
  on our shore, its loop, both handlers and everything under them, its event layer, its dispatcher — or the desk's or
  an accessory's, the ROM's own code on both shores, equal to the cycle. A window closes where the turn passes
  between the screen manager and another process.
- **WHAT IS HELD** (`tier3.idle_to_idle_on`, each by name): one schedule (the same processes entered in the same
  order, the same polls and idles); the windows as above; what runs outside every window (the ROM's dispatch that
  brings the first process in) equal on both shores; WHO RAN — not one cycle of our run in the ROM's ctlmgr
  (`$fe49d2..$fe4a6a`) nor anywhere in the AES's ROM but the ROM's processes' windows and that first dispatch, our own
  entry's body run, the general guard asked; the image at every stop of the dispatcher's watch; THE MEGABYTE WHERE THE
  RUNS END, byte for byte outside the harness's band, the blob and THE CLASSES THE ROW NAMES (`aes_ctlmgr.CLASSES`:
  the dispatcher's stack, the screen manager's context and its stack on every row; the Line-F mask word and the
  BIOS's save frame where the screen manager parks last; WM_TOPPED's four stale words on the row that sends them) —
  EACH CLASS NAMED MUST DIFFER, one not needed is refused — with every code address of the registry mapped; the
  off-image streams; and how deep each ctlmgr went on the real stack, pinned.
- **ITS PRICE** is the screen manager's turns: our build's own cycles in them (less its thunks') against the ROM's
  ctlmgr's own in the same windows. The table prices it on the shipped blob; both blobs are pinned
  (`test_aes_ctlmgr.py`: the whole runs in the battery, the turns in `aes_turns_pinned.py`).
- **AN ACCESSORY'S TURN INSIDE THE ROW IS OURS TOO, AND PRICED BY ITSELF** (the narrow door flip; ruling W3-R3). On a
  machine with accessories our shore's machine is the DOOR machine: an accessory woken by the screen manager's
  message runs its own text — the same bytes on both shores, in neither own column — and every AES call it makes
  enters OUR door, marshal, opcode switch and routines where the ROM's run enters the ROM's. The dispatcher's watch
  splits windows BY WHO IS ENTERED on both shores alike (`aes_switching.Switching`'s `door`: the screen manager's, an
  accessory's, another process's — the desk's, still the ROM's); an accessory's window is a `tier3.Turn` whose
  `whose` says so: our build's own cycles in it against the ROM's AES subtree's in the same window, on a line of its
  own under the row (`an accessory's turn: ours N / ROM M = r`, the ROM's Line-F handler's share printed), HELD TO THE
  BAR BY ITSELF with its thunks — a row with one over the bar is OVER — and pinned by row and blob in a data file
  of its own (`test/aes_accessory_turns_pinned.py`, written by the re-pin tools). It is in neither of the row's own
  columns: a row of ctlmgr's own stays priced on the screen manager's turns.
- **WHAT ELSE A ROW BEHIND THE DOOR IS HELD TO.** WHO RAN THE DOOR (`tier3.vet_who_ran_the_door`): our run not one
  cycle in the ROM's handler, way out, aes_entry, gotopgm or crit_err — nor in the ROM's selector switch: every
  `trap #2` of every process, the desk's VDI calls among them, enters ours. THE SELECTOR SWITCH IS IN NEITHER OWN
  COUNT ON EITHER SHORE: the ROM's (`GEM_SELECTOR_SWITCH`) was cut out of the AES's own spans because our build's
  trap ran it; behind our door ours runs instead — the same 26 bytes, pinned — and is cut out of our count the same
  way (`tier3.our_cycles`; the bytes held equal on both blobs by `test_tier3.py`), the two held to cost THE SAME
  CYCLES on every such row — AND EVERY ROW FROM AN IDLE IS SUCH A ROW: one over a machine with no door of ours is
  refused by name (the full flip). `THE_ROM_S_DOOR` is the ROM's text of EVERY part of the door, the glue's and the
  trampoline's among them, held to the ROM's addresses (`test_aes_ctlmgr.py`). EVERY TIER 3 KIT CALL OF OURS RUNS
  BEHIND OUR DOOR TOO, SINCE THE FULL FLIP (a Tier 3 run — `tier3.RomBench._call` — not every blob run: one made
  through the kit's own class reads no registry and is entered over the snapshot's `$fe3ea6`;
  `aes_switch.our_loop_run` takes `trap #2` into the ROM's handler in three stack tests named for it; and eight
  rows' machines hold another value in `$88`, seven of which TAKE the door — `test_aes_shlib.py`):
  `$88` is mapped at a run's entry (`aes_event.GEM_TRAP_VECTOR.at_entry`), so a
  (V) row's VDI traps run OUR selector switch — WHO RAN moved for some 598 rows of 129 routines (a probe's census),
  and no cost, own column, shared column or pin with it. Every kit call is asked who ran the selector switch
  (`tier3.vet_who_ran_the_selector_switch`, a `DoorSplit` a run): NOT ONE CYCLE IN THE ROM'S; none in ours where
  `$88` never held ours; the same `trap #2`s as the ROM's run to the cycle; and the two ways a run's OWN STORE moves
  the vector, each named or refused — a run that TAKES the door and traps behind it
  (`THE_DOOR_TAKEN_BY_THE_ROW_S_OWN_RUN`: none since the flip — sh_tographic's row was the one; that the order
  watch re-reads the vectors at every stop is held since by a labelled crafted run, `test_aes_vectors.py`) and one
  that GIVES
  IT BACK (`THE_DOOR_GIVEN_BACK_BY_THE_ROW_S_OWN_RUN`: restore_trap2, the `.S` and its C twin — the VDI's own entry
  in `$88` where it ends, on both shores; a ROM AES address there is the registry's vet's to refuse). The two
  switches' rows' splits are pinned exactly on both blobs (`test_aes_shlib.py`: sh_tographic's six traps, sh_toalpha's
  four), and A WATCH OF OUR RUN THAT READS THE VECTORS BEFORE THE RUN BEGINS IS ARMED OVER THE MACHINE AS OUR RUN
  IS ENTERED (`tier3.as_our_run_is_entered`; `aes_trap_order` was blind to sh_toalpha's first trap until it was).
  THE MACHINE'S OWN CLASSES, which
  no row names: each loaded program's saved context and stack (`tier3.program_windows`: left out at every stop and
  where the runs end, EACH REQUIRED TO DIFFER there, and HELD BY CONTENT on both shores wherever that program does
  not run — `Switching`'s `programs`), and an EVB's parameter that names a place of a program's own stack, read as
  that on both shores (`tier3.parked_addresses_named`: a message wait's QPB is a local of each build's own frame).
- **WHERE THE RUNS BEGIN, BEHIND THE DOOR.** The door machine idles in OUR dispatcher and the ROM-booted one in the
  ROM's; both runs are entered at the ROM's dispatcher's loop all the same, as every row from an idle always was —
  the dispatch that brings the first process in is the ROM's code on both shores, outside every window and held
  equal, and the first delivery is the ROM's forker's on both. So the classes a row names where it ENDS follow who
  parked last in ITS run: where an accessory does, through our dispatcher, the Line-F mask word and the BIOS's
  save frame differ as they do where the screen manager does (ten rows name them since the flip).
- **WHAT IS NO SUCH ROW**, said in the battery: a key eaten (no machine routes a key to the screen manager: a labelled
  staging, Tier 1), the spin with no menu bar (the machine never idles again: no end to run to), the multi-click
  count's argument classes. The count above 1 IS a row on each arm (the machine with two more two-click waiters);
  its step shows in the image at the dispatcher's stops, not where a run ends.
- **TO ADD ONE**: a `Woken` in `test_aes_ctlmgr.py` (run it with no class named: the refusal lists the classes the two
  machines differ in), its premise, its pins — the recorder and `tools/repin.py` write both kinds.
- **THE HANDLERS' OWN ROWS ARE MEASURED AT ITS ARRIVALS** ("A HANDLER'S ROW AT ITS ARRIVAL", above): the same two
  machines, the run ended where the handler our ctlmgr called returns.
- **THREE GUARDS WHOSE CALLS ARE HELD BY THEMSELVES** (`vet_the_identity`, `vet_who_ran`, `vet_who_ran_the_handler`): a guard is silent on honest
  numbers whether it is asked or not, so a mutant that drops the CALL survives every battery that only measures. Each
  has a test of its arithmetic on numbers made by hand and a test that a real measurement ASKS it. Do the same for
  the next guard: the sweep of FLIP 4 found both this way.

## The boot harness — slices of the ROM's own boot on named machines (`test/boot.py`, boot B0)

The user's rulings of 2026-10-29 it stands on: **D8** "Approve all three" (a WARM machine from the post-boot snapshot,
a COLD machine, a Hatari capture stopped at `$fc047a` — each a LABELLED STAGING, the capture kept like the others);
**D5** "Harness-local" (bus errors as a case facility, no kit edit); **D9** "Stretch rows" (a slice priced as band 5's
our-boot stretch kind, on its own cycles beside the ROM's own run); **D7** "Byte-transcribed .S" for the head (B1's).
Open and NOT decided by the harness: D1 (cold sizing on flat memory), D2 (cartridge), D3 (interrupts inside a run),
D4 (FDC/DMA), D6 (`reset`), D10 (Tier 2), D11 (ROM tables), D12 (foreign code).

```
make midboot          # build/midboot.bin — the snapshot's machine stopped at $fc047a (`tst.w _cmdload`)   (~4 s)
make midboot-twice    # two fresh captures into build/midboot_twice/, held equal outside the mask (`gates` runs it)
```

```python
boot.warm_machine(); boot.cold_machine(); boot.midboot_machine()   # BootMachine(name, ram, registers, io, label)
boot.entered_at(machine, pc, **registers)                          # the same machine, its run starting elsewhere
boot.run(machine, until, budget=, io_seed=, hw_seed=, psg_seed=, faults=())   # -> Slice
boot.run_through(machine, stops, final=)                           # slice by slice: (slices, refusal or None)
boot.Fdc(drive_a, drive_b, chip)          # arm the kit's FDC/DMA model for one boot.run (disarmed after); Slice.fdc_events / .fdc_chip
boot.port_a_after(slice_, before)         # PSG port A as a run left it (the R-D4-2 carry)
bus_error.Fault(what, at, words, access, handler)                  # one declared bus error (aes_boot.THE_BLITTER_PROBE)
```

- **A slice** is the ROM's code run from where a machine stands (its PC, its whole register file) to its first arrival
  at any stop named; every arrival is a stop — a declared fault's handler too (`stopped_cpu.stepped_off`, shared with
  `aes_boot._Run`). `Slice`: the machine left
  (the next slice's start), the stop, instructions and cycles, the RAM stored (runs), the ordered hardware writes,
  declared I/O reads, modelled hardware reads and PSG accesses, and the bus-error frames taken. Refused by name: no
  arrival within the budget (`NeverArrived`, with the PC it stands at), leaving the machine, NO PROGRESS (a run standing
  at a stop that its step-off did not move), a saturated write ledger, and anything the kit's own vet refuses. The
  case's declarations (`io_seed`, `hw_seed`, `psg_seed`) reach the run and its ledgers (held, each with its negative). No interrupt is delivered and no time passes (D3); `reset` is Musashi's
  no-op (D6); `$fa0000` reads the image's zero (no-cartridge arms only, D2).
- **The machines.** WARM = the post-boot snapshot entered at the reset vector (PC and SSP read off the ROM's first two
  longwords, SR `$2700`, every other register LAID zero), vetted memory-valid (the three magics read off `$fc0688`'s
  own `cmpi.l`s) with no reset-resident hook. COLD = WARM with the three magics zeroed; every other byte LAID (the
  snapshot's). MID-BOOT = the `$fc047a` capture. Their premises are held by the ROM's own branch: WARM arrives at the
  warm arm `$fc0206`, COLD (and WARM with any one magic broken) at the cold arm `$fc00f0`.
- **D1 bites (measured)**: the cold arm on the oracle's flat megabyte sizes 1 MB and writes `memctrl` `$08` (the
  snapshot's machine holds `$05`).
- **Bus errors** (`test/bus_error.py`): a case declares each fault — the instruction's address and words, the address
  it drives (computed from its effective address over the registers at the stop: `(An)`, `d16(An)`, abs.W, abs.L;
  any other mode refused), and where vector 2 must lead; the fault is taken as a 68000 takes it (group-0 frame, SP,
  SR's trace bit, PC from vector 2). A machine standing AT a declared fault takes it before anything runs; a fault
  whose handler is itself a declared fault is refused (it would fault for ever). An
  undeclared address does not fault: the kit answers the read 0 and refuses the run by name. `aes_boot`'s blitter
  probe is one declaration of it (behaviour-neutral). `test/stopped_cpu.py` holds Musashi's register accessors,
  the step-off rule and `address_runs` (moved out of `aes_boot`, every name kept there).
- **The mid-boot capture** (`tools/midboot_snapshot.py`): `preinit_snapshot.py`'s method and machine, `b pc = $fc047a`,
  refused unless the ROM holds `tst.w $482` there and the capture stands there in supervisor mode with ISP `$755a`.
  Its own file magic; `preinit_snapshot.py` / `boot_snapshot.py` NOT edited (their content keys the five pre-init
  captures). MASK: the clocks, the floppy VBL words, the timer-C divider, GEMDOS's accumulator / time of day /
  milliseconds, GEMDOS's stack and the BIOS's stack to its top — measured over 30 captures in 15 `--twice` pairs, all
  agreeing outside it (registers SR `$2314`, ISP `$755a` and palette identical in all); a region at a pre-init
  field's address is that field's width (held). In the store and under FRESH as the other
  six; its own content stamp `build/midboot_inputs.txt` (the pre-init constants and ROM_BASE). Held by
  `test_boot_harness.py`: the stop, the stack's top read off the ROM's `lea`, nothing stored under the mask's floor,
  the tool's vets (another PC / user mode / another ISP / a ROM without `tst.w $482` / a missing file), `--twice`'s
  verdict (`disagreements`: RAM outside the mask, each register, the shifter bytes), and NOISE in every masked byte
  changes nothing of the ROM's road to the floppy driver (AUTO runner, its process, Getbpb) — instructions,
  registers, the machine outside the mask; noise outside the mask is seen. THAT NOISE RULE REACHES ONLY THE FIRST
  FLOPPY CALL (this runner has no floppy device), shorter than the pre-init rule's (to the idle): B4 carries it to
  `gem_entry` with `aes_boot`'s device model.
- **The smoke (today's reach)**: from the reset vector on WARM, nothing declared, the boot arrives at `$fc00da`,
  `$fc0206`, `$fc02cc` and `$fc03b6` with no refusal, then never arrives at `$fc03e0`: the BIOS hardware init's timer
  programmer spins on the Timer C data register's read-back (`$fc260e`), which nothing declares (B3's). With ad-hoc
  declarations (not a test) it reaches `$fc0452` and the floppy boot; the floppy driver's count-down waits time out
  (~9.4 M instructions) and the ACSI probe's `_hz_200` wait (`$fc062a`) spins for ever (D3).

### THE HEAD — `[$fc0030, $fc02cc)` as the ROM's own bytes (`src/boot/head/head.S`, `test/boot_head.py`, boot B1)

The user's rulings (2026-10-29): **D7** "Byte-transcribed .S"; **"ROM-window overlay"** (our head is laid inside the
ROM window over a copy of the image, a NEW LABELLED STAGING, no kit edit, and any run of ours that executes the ROM's
own head is refused by name); **"Own link rule"** (a separate Makefile rule links `head.S` at its laid address into
`build/boothead/`; the existing blobs and their symbols do not move); **D9** (each slice a stretch row on its own
cycles). Open and not decided here: D1, D2, D6, D11, D12.

```
make boothead         # build/boothead/head.{elf,bin} — the head linked at HEAD_LAID_AT ($fc6000, include/boot/head.h)
```

```python
boot.overlaid(at, code)                       # Overlay(at, code, label): LAID over a copy of the ROM window; refused outside it,
                                              #   at an odd address, or over the ROM's own head
boot.run(machine, until, ..., laid=overlay)   # the run profiled; REFUSED BY NAME if it executed [$fc0030, $fc02cc)
boot_head.SLICES                              # {name: HeadSlice(cut, arm)}: H1/H2/H3 x WARM/COLD
boot_head.the_rom_s(s) / boot_head.our_side(s) / boot_head.differences(rom, ours) / boot_head.priced(s)
transcription.pinned_region(lo, hi, anchor, laid=Laid(at, blob))   # a region pinned where it is LAID
transcription.Relocated(PC_RELATIVE, None, why, in_place=True)     # a reference to the ROM's own bytes where they lie
```

- **Why the ROM window.** The oracle serves RAM (1 MB) and the ROM window `[$fc0000, $ff0000)` and answers 0 at every
  other address (`shim.c`'s read callbacks; `emu.run_bench` re-installs the window every run). Code laid above
  `$400000` executes those zeros, which slide into the ROM's own head: a run that "arrives" having run the ROM's
  instructions (measured; the guard above refuses it, held over its whole span: a jump into the reset, the warm arm
  or `lea $755a,sp`). The head cannot lie in RAM either: the cold arm clears
  `$400..phystop` under it, and both arms clear `$980..$10000`. It is laid at `$fc6000`, a span no slice of the ROM's
  reads or runs (`test_the_rom_s_own_shore_neither_reads_nor_runs_the_span_the_head_is_laid_over`, every slice,
  with and without it), and within a 16-bit displacement of every ROM address the head reaches pc-relative, so every
  operand keeps the ROM's length.
- **The spelling.** `IN_PLACE(rom)` = `boot_head + (rom - HEAD_LAID_AT)`, a difference inside the section that gas
  resolves to the displacement. Ten words differ from the ROM's: the memory-valid check ×2, the bank test ×3, the PAL
  sync wait (code reached in place, returning through the link in A6 / A5) and os_conf, the palette, os_magic and the
  header-as-MUPB (data read in place, D11's obligations: `test_boot_rom_data.py`). Each is DERIVED from the ROM's text
  and pinned to its exact value. Two GAS encodings spelt as the ROM's words (`m68k_encodings.h`): `add.w #imm,d0`
  ($d07c) and `sub.l #imm,Dn` ($90bc, new: `M68K_SUB_L_IMMEDIATE`).
- **The comparison.** Each slice runs from THE ROM'S OWN MACHINE at its start (reset for H1, else where the ROM's
  previous slice left it), ours entered at our instruction by offset with its links mapped; held equal on the stop, the
  whole register file (the PC and A6 by offset), the megabyte, the addresses stored, every ordered ledger, the faults,
  instructions and cycles (`boot_head.differences`; each surface's negative in `test_boot_head.py`). Measured:
  WARM H1 63 / 940, H2 14 / 204, H3 104,925 / 876,630; COLD H1 59 / 860, H2 103,804 / 2,929,248 (sizing 1 MB,
  memctrl $08: D1), H3 = WARM's.
- **What no surface reaches, named**: `reset`'s effect on the chips (D6: a `nop` in its place differs on cycles alone);
  the diagnostic cartridge's and the reset-resident hook's arms (D2, D12) and the PAL sync arm — byte-pinned only; the
  bank-size aliases on an ST's memory (D1: on the flat megabyte the alias offsets `$208`/`$408` and the bank span are
  seen by the byte pin alone — the mutation sweep's measure).
- **Tier 3** (D9): six rows `BOOT head (.S)` / `LABELLED STAGING (ROM-window overlay): Hn [lo, hi), the ARM machine` —
  costs each shore's whole instructions and OWN cycles (the head's PCs), the ROM's code both run in place (memory-valid
  check, bank test) and the entry held equal and printed below; all six 1.00.

### THE SYSTEM VARIABLES AND THE VECTORS IN C — `[$fc02cc, $fc03b6)` and `$fc0eba` (`src/boot/sysvars.c`, `test/boot_sysvars.py`, boot B2)

The user's rulings (2026-10-29): **D7** (the head `.S`, C after `lea $755a,sp` — B2 is the first C), **D8** (WARM and
COLD), **D9** (the slice a stretch row on its own cycles). The orchestrator's standing call on D11: the OS header and
the device tables' defaults are read where they lie (TABLE obligations, `test_boot_rom_data.py`). Open, named where
they bite: D2 (the diagnostic cartridge's arm skips the bombs — the image reads 0 at the port: unpinned).

```python
boot_sysvars.SLICES                                  # {"boot sysvars B2, WARM"|"..., COLD": arm}
boot_sysvars.the_rom_s(arm) / our_side(arm)          # both from the ROM's own machine at $fc02cc, stopped at $fc03b6
boot_sysvars.differences(rom, ours, symbols, residue, blob_span)   # [] = held; boot_sysvars.priced(arm)
boot_sysvars.residue_class(arm) / continued(machine) / noised(...)  # the dead class and its proof
```

- **Where our code lies.** In the BENCH BLOB (the ordinary sweep: `src/boot/sysvars.c`, `src/boot/sysvars_entry.S`),
  laid in RAM at its link address over the ROM's own machine at `$fc02cc` — A LABELLED STAGING. Not the head's own
  link rule: the C stores the handlers THIS BUILD links (`isr_hbl_entry`, `isr_vbl_entry`, `bios_trap13`,
  `xbios_trap14`, `linea_rom_dispatch`), so it is linked where they are. The clears that would erase it are the
  head's, behind; held: the ROM's own slice is the same run with and without the blob (outside its span), and our run
  is REFUSED BY NAME if its profile shows a cycle in the ROM's B2 spans (the false green: "ours" entered at `$fc02cc`).
  The ROM's shore is compared over the machine WITHOUT the blob, so `room_poison` poisons its room as for every row.
- **The entry** (`boot_sysvars_entry`): `pea 0.w / jsr boot_sysvars_and_vectors / addq.l #4,sp / jmp $fc03b6` — the
  fall-through the head will make into C; the ROM's `bsr $fc2408` (B3's) goes on in place.
- **THE STORES OF OUR LINKED ENTRIES** (`BOOT_LINKED_ENTRY`, `include/boot/sysvars.h`): on target `$68`, `$70`, `$b4`,
  `$b8` and `$28` hold the build's own entries — CLOSING "NO BUILD STORES AN ENTRY IN ITS VECTOR" FOR `$68` / `$70`
  (and the trap #13 / #14 and Line-A vectors with them); off target the ROM's addresses (the host links no entry). The
  comparison maps each back (`LINKED`); unmapped, the megabyte differs at exactly those five longwords. `$114` / `$118`
  stay B3's (`$fc2408` stores them). The bare `rte` / `rts`, the bombs handler and the critical-error default stay the
  ROM's: CODE obligations in the census.
- **What is held** (`differences`): the stop; every register but `NOT_HELD` (D0/D1/A0/A1, GCC's scratch; A3/A4, the
  ROM's handles on its bare `rte` / `rts`); the megabyte outside the STACK RESIDUE and the blob's span, our handlers
  mapped back; the addresses stored outside the residue; every ordered ledger; the faults. Instructions and cycles are
  the price, not a surface.
- **The dead classes, proved.** THE STACK RESIDUE is derived: the run of bytes the ROM's own hardware init stores that
  ends at the stack top (`[$7522, $755a)`), run from the ROM's machine at `$fc03b6` to its return under the PROOF'S OWN
  DECLARATIONS (the MFP as Xbtimer declares it, its AER written back, the PSG's mixer and port A — labelled, no row's).
  Noise there and in the six registers leaves that run's machine, ledgers, instructions and cycles the same — all but
  A4, which the hardware init carries untouched; the boot's own text after `$fc03ba` never names A3 or A4 (static,
  `rom_data.instructions`). Beyond, into every routine the boot calls, A4 is UNPINNED (B3's and later's to carry).
- **`$fc0eba`** is also a FUNCTION ROW (`boot_os_header_to_ram`, the standard host differential, poisoned; Tier 3
  `BOOT OS header to RAM ($fc0eba)`), named in `addrs.h` (`BOOT_OS_HEADER_TO_RAM`) because a priced row's entry is.
- **Tier 3** (D9): two rows `BOOT sysvars (C)` / `LABELLED STAGING (the bench blob laid in RAM): B2 [$fc02cc,
  $fc03b6), the ARM machine` — ours the blob's cycles, the ROM's its B2 spans' (with `$fc0eba`); the entry's segment
  held equal and printed below. Measured: 375 / 4,554 against 422 / 6,184 — **0.74** on both arms; the loops close on
  `dbf` (`COUNT_BARRIER` / `CURSOR_BARRIER`: without them GCC compared a strength-reduced handler and indexed the
  copies, 1.107, over the bar).

### THE BIOS's HARDWARE INIT IN C — `$fc2408` and `[$fc03b6, $fc03e0)` (`src/boot/hwinit.c`, `test/boot_hwinit.py`, boot B3)

The user's rulings (2026-10-29): **D7**, **D8** (WARM and COLD), **D9** (each row on its own cycles). The orchestrator's
standing calls: the IOREC templates, the RS232 handlers' table and the IKBD's reset command are read where they lie
(TABLE obligations, `test_boot_rom_data.py`); D3 stays open and is not needed — the spin B0's smoke stood in at `$fc260e`
is the timer programmer's write-and-read-back of the timer C data register, answered by the DECLARED MFP of the Xbtimer /
Rsconf precedent (the register WRITE-THROUGH: a stopped timer's reload latch), read once on both shores. Open, named where
they bite: D2 (the cartridge's hooks: the port reads 0).

```python
boot_hwinit.SLICES                                  # {"boot hardware init B3 <kind>, <arm>": (arm, kind)}, kind function | stretch
boot_hwinit.the_rom_s(arm, kind) / our_side(arm, kind)       # both from the ROM's own machine (at $fc2408 / $fc03b6)
boot_hwinit.differences(rom, ours, kind, symbols, residue, blob_span)   # B2's comparator, this row's mapping and scratch
boot_hwinit.legs(machine, returned) / joined(first, second)  # the stretch as two runs (below)
boot_hwinit.continued(machine) / noised(...)                 # the dead classes' proof, to the horizon $fc0452
boot_hwinit.priced(arm, kind)
```

- **The C.** `bios_hardware_init` is `$fc2408` in the ROM's order: three `movep.l` clears (the four byte stores each is,
  Rsconf's precedent), VR, the AER's `bset`, the two timers through `mfp_timer_program`, seven handlers through `Mfpint`'s
  body, the USART's `movep.l`, port A's DTR (Offgibit's body) and RTS (`$fc28ae`, a direct PSG read-modify-write, now C),
  the IOREC templates, KBDVECS, the two 6850s, Bioskeys. `boot_ikbd_reset` is the stretch after the init's return: Ikbdws
  over `$80 $01`, then the 6301's pause — 32,768 passes of a `bsr` to an `rts` under `dbf`, `rts_delay` (`m68k_idioms.h`,
  now shared with Ikbdws's settle: target code byte-identical). `src/boot/hwinit_entry.S`: `bios_hardware_init_entry` (the
  ROM's calling convention) and `boot_hardware_init_called_entry` (the init's call, `boot_ikbd_reset`, the cartridge's
  hooks — the ROM's `$fc0646`, CODE — and `jmp $fc03e0`). B2's entry still jumps to the ROM's `$fc03b6`: the two C slices
  are compared from the ROM's own machines, not chained.
- **THE GAP CLOSES FOR `$114` / `$118`**: on target the C stores `isr_timer_c_entry` / `isr_acia_entry` (`BOOT_LINKED_ENTRY`);
  the comparison maps the two back and, unmapped, differs at exactly those two longwords. The RS232's five handlers, the
  KBDVECS routines and the init's own `rts` (statvec / mousevec / joyvec) stay the ROM's (CODE obligations).
- **Two rows' worth of runs**: THE FUNCTION from the ROM's machine at `$fc2408` (its `bsr` taken) to `$fc03ba`; THE STRETCH
  from `$fc03b6` to `$fc03e0`. **A function row on the boot's machine, not the snapshot's**: priced through the standard
  table path, the target's linked entries at `$114` / `$118` are an image difference the kit's vet refuses; the boot
  comparator maps them back. Its host differential on the snapshot (poisoned) stands in Tier 1, and the ROM's own ledgers
  are held against the sequence composed out of the disassembly (`mfp.Chip`).
- **THE STRETCH IS TWO RUNS** (`legs` / `joined`; ORCHESTRATOR'S INTERIM CALL): the init writes the IKBD 6850's CONTROL register at `$fffc00` and Ikbdws
  reads its STATUS register there; the kit's modelled slot is one byte an address and refuses the read of a byte the run
  wrote (held: `test_the_stretch_in_one_run_is_refused_at_the_6850_s_shared_address`). Cut at the init's return on each
  shore, the second run reads the slot's default — TDRE set, what a reset 6850 holds — and the two are joined.
- **What is held**: the stop; every register but `NOT_HELD[kind]` — EXACTLY the ones that differ (function: D1/A0/A1, A2
  and SR's condition codes alone, which the return site's `move.l #imm,-(sp)` sets unread; stretch: D1/A1, D2/A2 — D0
  and A0 held through the hook); the megabyte outside THE STACK RESIDUE (both shores' frames, ours the deeper: `[$74fe,
  $7556)` / `[$74fe, $755a)`) and the blob; the stores; every ledger; the faults.
- **The dead classes, proved TO A HORIZON**: noise in the residue and the scratch, through the ROM's own continuation to
  `move #$2300,sr` (the proof's own labelled declarations: the rows' MFP and port A, the resolution ST low, GPIP 7 high, the
  blitter probe's bus error) leaves the machine outside the residue, the ledgers, instructions and cycles the same; the
  residue's bytes below `$754a` are NOT overwritten by then (below SP, never read before the horizon); CARRIED past it,
  unpinned by name: A4 (B2's); A3 and D3 HELD since boot B6's fix pass (review
  RB6's R2: `hwinit_entry.S` leaves A3 the RS232 table at both entries' returns, D3 Ikbdws's count run out). The boot's own text after `$fc03e0` never names D3, A3, A4.
- **The pause is COUNTED** (`test_the_pause_after_the_ikbd_reset_is_the_rom_s_32768_passes_exactly`): its only surface is
  cycles, so each shore's loop is read off its run's profile — 32,768 passes exactly on both — and the second leg is
  pinned at ours = the ROM's + 138 (+18 Ikbdws's send loop, +12 the entry's `move.l #$ffff,d3`, +108 our entry's call and `boot_ikbd_reset`'s frame and
  `bra.s`), never fewer: the FLOOR the 6301 is owed.
- **Pinned literally, like the scratch:** the residue (`[$74fe, $7556)` / `[$74fe, $755a)`: a deeper frame reds) and our
  function row's own cost (732 / 9,102), which is all that holds `$fc28ae`'s interrupt bracket — UNPINNED BY BEHAVIOUR (D3).
- **The two runs are the ORCHESTRATOR'S INTERIM CALL (the user may override):** within precedent, TDRE the kit's declared
  default.
- **Tier 3** (D9): four rows `BOOT BIOS hardware init (C)` (function) and `BOOT hardware init (C)` (stretch) × WARM / COLD:
  **0.72** (732 / 9,102 against 955 / 12,706) and **1.00** (104,790 / 1,535,164 against 105,002 / 1,538,630; the hooks'
  58 cycles both run, held equal).

### THE BOOT'S LAST SLICE — the AUTO runner `$fc0c4a` / `$fc0cae` and the launch `[$fc047a, gem_entry)` (`src/boot/launch/`, `test/boot_launch.py`, boot B4)

The user's rulings: **D8** (the MID-BOOT machine), **D9** (each row on its own cycles), **"ROM-window overlay"**,
**"Own link rule"** (2026-10-29); **R-B4-1 "Byte-transcribed .S"**, **R-B4-2 "Answer it at its entry"**, **R-B4-3
"Accept all three"** (2026-10-31). The orchestrator's standing calls: GEMDOS's init and the GEM entry stay the ROM's on
both shores; the strings the slice hands GEMDOS are read where they lie (TABLE obligations, `test_boot_rom_data.py`).

```
make bootlaunch       # build/bootlaunch/launch.{elf,bin} — the .S at LAUNCH_LAID_AT ($fc3200)
                      # build/bootlaunch/twin.{elf,bin}   — its C twin at LAUNCH_TWIN_LAID_AT ($fcc000)
```

```python
boot_launch.SLICES                                   # {"boot launch B4, <disk>" | "boot AUTO runner B4, <disk>": SliceOf(kind, disk)}
boot_launch.the_rom_s(s) / our_side(s, which=SHIPPED | TWIN)
boot_launch.differences(rom, ours, kind, linked(kind, which), which)   # [] = held
boot_launch.against_the_capture(launch, capture)     # the END surface: the pre-init capture of the same disk
boot_launch.continued(machine, disk) / noised(...)   # the ROM's own launch on to gem_entry: the dead classes' proof
boot_launch.priced(s)                                # the .S's Priced(the_rom_s, ours, own, rest)
```

- **What ships: the ROM's bytes** (R-B4-1). `launch.S` lays `[$fc047a, $fc0518)` and `[$fc0c4a, $fc0d50)` as the ROM
  lays them, the bytes between FILLED (both `bsr`s to the runner stay the ROM's words), over Prtblk's text at `$fc3200`
  (run by nothing of the slice; every string within a word displacement). Pinned where it is laid
  (`transcription.pinned_region`, three regions): eleven words differ, each a string reached IN PLACE, and one longword
  the pins leave out — the process's text the runner stores, our linked entry. Tier 3: 1.00 on all nine rows.
- **Its C twin** (`launch.c` + `launch_entry.S`, the `src/bios/isr.S` precedent) is held on every row and surface;
  priced by nothing (its own cycles ~1.3x: why the .S ships). Its rule fixes D3-D7/A3-A6 (the BIOS frames exactly those
  at `savptr` on GEMDOS's disk calls); its glue traps the two Pexec(4) at the ROM's depth (GEMDOS keeps a caller's
  D0/A3-A6 and frame address in the calling process's basepage, and both survive into the pre-init machine). Empty off
  target: `test_aes_event.py`'s host call graph compiles every `src/**/*.c`.
- **Not in RAM**: an AUTO program's Pexec(0) clears the whole TPA (`$ca00..$f8000`, measured); never over the AES's
  text either (Tier 3's AES_OWN_SPANS guard refused a first lay at `$fe0000`).
- **The floppy through the kit's FDC model** (D4 P5a, R-P5-1): no driver entry is answered. GEMDOS's Getbpb, Mediach,
  checkmedia, Rwabs and floprw run as OURS on our shore (UD2a, UD3a, UD3b). The LOWER driver is the ROM's on its shore and OURS on
  ours (`our_pieces`: the launch overlay plus `boot_floppy.pieces()`, R-P4-2's jumps). The model is carried in from B6
  (R-D4-2: `carry_at_the_mid_boot`, the one carry on all eight chains). Our side spends no cycle in the ROM's ported
  driver text (`never_run_on_ours`), and that is refused by name.
- **Two device classes** (each labelled): DRIVE A: NEVER LOGGED IN (R-B4-3: at `$fc047a` drive A:'s record is zero, so
  the ROM's own first Getbpb logs in the disk in the drive, reading the boot sector into the driver's buffer; the
  DESKTOP.INF and files disks reach their own captures. `NeverLoggedIn` now serves B6's Floprd cross-check alone);
  THE CLOCK (R-B4-2; `AnsweringTheClock`: the RP5C15 probe `$fc4c0c` answered at its entry, carry set — what
  the ROM's own probe returns on the capture's plain ST — asked once where a program runs).
- **Rows**: the launch on five disks (blank, DESKTOP.INF, files, `\AUTO\X.PRG`, `\AUTO\BAD.PRG`); the AUTO runner on
  four arms (no folder, no program, one program, Pexec failing).
- **Held** (`differences`): stop; registers (the twin's runner rows but D1/D7/A0/A1/A2, each proved dead); the megabyte
  outside the pre-init MASK with linked longwords mapped back; the AUTO frame pointer (the twin's 14/18 deeper, pinned);
  stores; the FDC model's ledger, its chip and port A; THE GEMDOS TRAPS IN ORDER with arguments; blanks; clock answers;
  every ledger; own cost. END: every register AND every byte outside the pre-init mask equal to the capture's, on all
  three captured disks (D4 P5a; until P5a the RAM differed in 23 / 23 / 22 bytes of the lower driver's state
  `[$a04, $a54)`, which the device model answered above). The lower driver's cycles are pinned exactly per row
  (`OUR_DRIVER`: 2–5 one-sector Floprds, ours 1.0031x the ROM's) and priced in neither column of the B4 rows (R-P5-4).
  Two cases on a case's own pokes
  (R-B4-3): `_bootdev` → the letter (its high byte, a ROM bug kept); the runner with `_drvbits` 0.
- **Unpinned by name**: the `_cmdload` arm (a boot sector, a reset-resident program — D12 — or a poke of the capture).
  **The carry B6 closed**: A3, A4, A6 at `$fc047a` reach the pre-init machine (the BIOS process's basepage
  +$6c/+$70/+$78); from the ROM's machine at `$fc0452` both shores now leave them as the capture holds, and B3's C leaves
  the capture's A3 `$fc25a0` (B6's section).

### THE BOOT'S DISPLAY SLICE IN C — `[$fc03e0, $fc0452)` (`src/boot/display/display.c`, `test/boot_display.py`, boot B5)

The user's rulings: **D5** (the probe's bus error, `bus_error.Fault`), **D8** (WARM and COLD), **D9** (each arm on its own
cycles), **"ROM-window overlay"**, **"Own link rule"** (2026-10-29); **R-B5-1 "Answer it at entry"** (2026-10-31). The orchestrator's standing calls: the sync wait
`$fc0e1a`, the blitter probe `$fc0f1a`, the Line-A's vectors `$fca99e`, the console re-init `$fca914` and the cartridge
hooks `$fc0646` are the ROM's on both shores (CODE obligations, `test_boot_rom_data.py`), priced as the OS both run.

```
make bootdisplay      # build/bootdisplay/display.{elf,bin} — the C at DISPLAY_LAID_AT ($fc3c00), D2-D7/A2-A6 fixed
```

```python
boot_display.SLICES                       # {"boot display B5, <machine>, <mode>, blitter ABSENT|PRESENT": Arm}
boot_display.the_rom_s(arm) / our_side(arm)            # Shore(slice, own): from the ROM's machine at $fc03e0
boot_display.differences(rom, ours, arm, not_held=())  # [] = held; the hooks' return mapped back
boot_display.answered_poll(machine)       # R-B5-1: the sync wait's poll answered (D0.b, D4.b the count; D3.w $ffff)
boot_display.priced(arm)
```

- **The C is entered at its first byte, no glue**: a `noreturn` function, the image base through a register
  (`target_image`), the ROM's routines called by inline `jsr` (the sync wait by `lea 1f(pc),a6 / jmp`), the way on a
  `jmp $fc0452`. Its own rule fixes every callee-saved register: the ROM's routines clobber them, the ROM's slice hands
  what they leave to its continuation, and a C that held anything there would save it in a prologue the ROM does not
  run (ESTIMATED, not measured: `link` + `movem`, ~1.30 against the bar). Empty off target (the host sweeps compile every source).
- **Where it lies**: over Prtblk's text at `$fc3c00`, past B4's launch `[$fc3200, $fc3ad6)`; the ROM's run equal with and
  without it; ours refused by name if it executes the ROM's slice.
- **Arms** (A CASE'S DECLARATIONS, labelled): GPIP bit 7 HIGH (colour) / LOW (mono) x the resolution byte (mode bits
  under foreign high bits) x the blitter ABSENT (the probe's fault) / PRESENT (its word declared) x WARM / COLD — 32
  rows, 8 distinct costs of ours (the blitter's two answers run one path of ours).
- **Held**: stop, EVERY register, the megabyte with the hooks' return (the stack longword under the entry's SP) mapped
  back from our `jmp $fc0452`, stores, every ledger, faults; own cycles pinned exactly per arm (the sshiftmd barrier's
  only surface is cost).
- **THE MONO ARM'S SYNC WAIT (R-B5-1)**: only its poll `[$fc0e3c, $fc0e50)` is answered, at its entry, on both shores:
  the wait's head and tail run (their five timer-B stores ledgered); the answer leaves D0.b and D4.b the count D4 holds
  (the ROM's `moveq #1,d4`), D3.w $ffff — each held to the ROM's text. Why: the 618 reads follow the run's own store of
  timer B's data register — a list is STALE there (and past the 256-byte pool), write-through reads 240 for ever. A6
  reaches $fc0452 as each shore's link (the ROM's $fc0408, ours past our one `jmp $fc0e1a`): mapped back by that value.
- **Unpinned by name**: the poll loop itself; the order of the slice's RAM stores (equivalent: interrupts masked to
  $fc0452); the hooks' `clr.w d0` (cost alone, D2).
- **Tier 3**: colour 1.04 (292/280, 294/282), 1.05 ST medium (322/306); mono 1.05 (352/336, 354/338).

### THE BOOT'S LATE SLICE IN C — `[$fc0452, $fc047a)` and the routines it ports (`src/boot/late/late.c`, `test/boot_late.py`, boot B6)

The user's rulings: **D8** (WARM and COLD), **D9** (each machine on its own cycles), **"ROM-window overlay"**, **"Own link
rule"** (2026-10-29); **R-B4-2** (the clock's probe answered at its entry); **D3** (2026-10-31: no kit interrupt source —
the waiting routines ANSWERED AT THEIR ENTRIES on both shores, labelled; the slice opens the interrupts and none is
delivered inside a run); **D4** (2026-11-01, R-D4-1..4): the floppy runs as the ROM's on both shores THROUGH THE KIT'S FDC/DMA
MODEL (`emu.fdc_arm`, kit TRAP_MODEL.md "Phase 17"). hdv_init's drive probe and hdv_boot's Floprd are no longer answered.
Their waits are the ROM's instruction-count loops on GPIP bit 5, and a zero-time chip ends them at the first poll.
THE ORCHESTRATOR'S READING OF D3 (the user may override): D3 names "hdv_boot"; hdv_boot and hdv_init (the
floppy's upper driver, waiting on nothing itself) run as the ROM's and only the waits below them were answered — the
narrower answer, R-B5-1's precedent; since D4 the floppy's waits are the FDC/DMA model's and only the ACSI's is answered. The orchestrator's standing calls: GEMDOS's init and Dsetdrv, the cartridge's hooks, and the floppy upper
driver's hdv_boot / hdv_init are the ROM's on both shores, called in place, priced as the OS both run.

```
make bootlate         # build/bootlate/late.{elf,bin} — the C at LATE_LAID_AT ($fc3d00), D2-D7/A2-A6 fixed
```

```python
boot_late.SLICES                          # {"boot late B6, WARM" | "..., COLD": machine}
boot_late.the_rom_s(machine) / our_side(machine)       # Shore(slice, own, answers): from the ROM's machine at $fc0452
boot_late.answered(machine)               # an answered entry: (the machine past its return, the ledger entry, the runs laid)
boot_late.differences(rom, ours)          # [] = held
boot_late.against_the_capture(shore, capture)          # the END surface: (registers, bytes) apart from build/midboot.bin
boot_late.priced(machine)
```

- **What is ported**: the slice and five routines it `bsr`s — `$fc4a9e` (GEMDOS's two BCB lists, its init, Dsetdrv of the
  boot drive), `$fc4be8` (the clock's date), `$fc053c` (the floppy's boot), `$fc0558` (the ACSI's boot), `$fc0e56` (the
  reset-resident scan) — inlined into one `noreturn` entry, as B5's. The ROM's own cost is the slice's span and those
  five; ratio **0.85** (115,922 / 136,546 own cycles, both machines).
- **System variables at their own addresses** (`late.c`'s `ram`): through `target_image()` every address past `$7fff`
  became an indexed store off a zero register; absolute addressing needs `--param=min-pagesize=0` (GCC takes a constant
  address below 4 KB for a null offset: `-Wstringop-overflow` at `_bufl`). Pinned in `test_makefile.py`.
- **GEMDOS's init and Dsetdrv called at the ROM's depth** (`GEMDOS_BUFFERS_FRAME_BYTES`, 12: the `bsr`'s return and
  `$fc4a9e`'s `link a6,#-4`): the BIOS frames its caller's registers below savptr on every call GEMDOS makes, and the last
  frame outlives the slice — from no frame, A6 and SP at `$92c` / `$930` were apart (measured; the B4 twin's precedent).
- **The two sector sums are the ROM's own registers** (review RB6's F1): D0 the sum (cleared `moveq` for the ACSI's,
  `clr.w` for the scan's), D1 the `dbf` count, an asm loop (`SECTOR_SUM`) — GCC's C kept them the other way round, which
  a page with the mark and a wrong sum showed at `$fc047a` (a scratch demo only: R3, no staged page in the suite).
- **The ACSI's target is bound to D7** (the ROM's probe takes it there and its loop steps it in place), cleared whole by
  the ROM's `moveq #0,d7`; the scan's page steps before its compare under a `CURSOR_BARRIER` (without it GCC compared
  the page in A1 and left phystop there).
- **THE ANSWERS** (`answered`, each counted in the ANSWER LEDGER with what it was asked, the same on both shores): the
  ACSI probe `$fc0586` (D3 "no device": D0 D1 -1, A6/A5 the DMA's registers, flock's byte cleared, Z clear — each held
  to the ROM's text AND to the capture's registers) and the clock's probe `$fc4c0c` (R-B4-2, carry set). Nothing else is
  answered. OBSERVED, NOT ANSWERED: the cartridge's hooks (their init bit), GEMDOS's
  init and Dsetdrv (its drive word) — each arrival in the ledger, so the calls' order is held (review RB6's F2). The
  price is the run UNWATCHED: a resumed stop counts its step-off again (+1 instruction, +40 cycles an arrival); the
  watched run is held to leave the same machine and answers.
- **THE FLOPPY** (`boot.run(..., fdc=boot.Fdc(...))`):
  - THE CAPTURE'S DRIVES: the blank disk lent read-only in A:, and B: connected and empty.
  - GPIP's other bits are B5's arm's declaration; bit 5 is the model's.
  - PSG port A and the chip are CARRIED leg to leg (`Carry`, `carried`). Port A at `$fc0452` comes from the ROM's
    chained boot (`port_a_at_start`): the head's `$07` through B3's own RMWs gives `$27`. The chip starts as MR's.
  - The model's ordered ledger (`Slice.fdc_events`) and the chip it leaves (`Slice.fdc_chip`) are held exactly.
  - `DRIVE_ARMS` (COLD): drive B: absent (its restore ends in the SEEK ERROR after 255 steps — no timeout); no drive
    at all and drive A: empty (each reached by the ROM's own count-down). Each is held equal between the shores.
  - `floprd_cross_check`: the ROM's Floprd through the model against `aes_boot.Floppy`'s answer, from the one machine
    (one call at CHS 0/0/1; its D0 read off the returned machine and pinned apart from the device model's on drive A:
    empty, -6 against 0).
  - The WD1772 bytes the batteries read the ledger in, `DMA_BLOCK` and `GPIP_INTRQ` are named once, in `boot_late.py`.
  - R-P4-3: `our_side(..., floppy=True)` lays our lower driver too (its rows beside these); see THE FLOPPY'S LOWER
    DRIVER.
- **hdv_boot AT THE ROM'S DEPTH** (`FLOPPY_BOOT_FRAME_BYTES`). hdv_boot's frame pointer A6 is saved by the lower
  driver's `movem` at `$a48`; called one frame higher, `$a4b` was apart. The fix follows `GEMDOS_BUFFERS_FRAME_BYTES`.
  The other calls from inside a `bsr`'d routine (the hooks with D0 = 3, `jsr $16da`, the clock's probe and read, the
  ACSI's read) are still 4 bytes higher on ours: UNPINNED by name, nothing observes them.
- **Held**: stop, EVERY register, the megabyte and the stores OUTSIDE THE BIOS STACK'S DEAD FRAMES `[$745a, $755a)` (the
  mid-boot capture's own MASK field — dead to gem_entry by B4's mask-noise test; the frames lie at each shore's own
  depth), every ledger (all EMPTY but the FDC model's, held), the faults, the answers; the ROM's run
  equal with and without the overlay; a run of ours that executes the slice or any of the five REFUSED BY NAME.
- **THE END SURFACE** (COLD; the capture is a power-on's): both shores equal to `build/midboot.bin` outside its mask but
  D1 ALONE: D6, `$424`, `$91b` (D6's copy in the BIOS save area: `$08` against the capture's `$05`), and `$a37` (D6's
  low byte in the lower driver's save area). D4's class is gone. Pinned exactly. WARM is no
  power-on's machine (the desk's RAM above `$10000`, the environment at `$840`).
- **B4's open carry**: from the ROM's machine at `$fc0452`, A3, A4, A6 at `$fc047a` equal the capture's on both shores
  (A6 the ACSI answer's `lea $ffff8606,a6`). B3's C now leaves A3 (`$fc2522`'s `movea.l #$fc25a0,a3`) and D3 (Ikbdws's
  count, `$0000ffff`) as the ROM's code does (review RB6's R2, `hwinit_entry.S`); no chained run of ours exists yet — a
  scratch check carries B3's C exit through the ROM's B5 / B6 to `$fc047a`, every register equal.
- **Unpinned by name**: the arms the answers never take — the model's own unpinned arms (motor-off deselect, disk
  swap, INDEX, CRC/protection, rotational latency), an executable boot sector (`jsr $16da`), an
  ACSI device and its sector's sum, a reset-resident program found (D12 all; the scan's mark and sum compares and the
  ACSI's `$1234` compare survive mutation for that reason); `_bootdev` other than 0 (Dsetdrv's word is 0 in every run);
  a clock present (R-B4-2); a cartridge (D2).
- **Tier 3**: two rows `BOOT late (C)` — **0.85** WARM and COLD, own cycles pinned exactly.

### THE CHAINED BOOT — our boot from the reset to gem_entry, against the ROM's own (`test/boot_chain.py`, boot CH)

The user's rulings (2026-11-01): **R-CH-1 "Steered chain"** — each slice on ITS OWN EXISTING STAGING, the machine
CARRIED WHOLE between slices, the harness checking the arrival at the ROM's next slice start and steering the PC into
ours (A CHAINED STAGING), with a STATIC LINK CHECK of every `jmp.l` into the ROM window each product holds; **D10 DEFERRED** (no composed image); the BLANK DISK only; **R-D4-2/R-D4-3**
(the carry; the floppy through the model in B6). Every
ruling each slice stands on stands with it (D3, D4, D5, D7, D8, D9, "ROM-window overlay", "Own link rule", R-B4-2/3,
R-B5-1).

```python
boot_chain.SLICES                             # {"boot chain, WARM" | "..., COLD" [, "<B5 arm>"]: Chain(machine, arm)} — eight
boot_chain.the_rom_s(chain) / ours(chain)     # (Step, ...): head, B2, B3, B5, B6, B4 — each the machine it left, its ledgers,
                                              #   its cycles in every span (`spans`), its answers
boot_chain.link_check() / steering()          # [] = every product's exits are the ROM's next slice starts; the steering map
boot_chain.differences(rom_step, our_step, chain)          # [] = the boundary held
boot_chain.against_the_midboot(...) / against_the_preinit(...)   # the END surfaces (COLD)
boot_chain.priced(chain)                      # both shores, every boundary held, the rest held equal step by step
```

- **The steps.** The head from our reset (`boot_head.ours_of`), stopped at its own end (it falls through); B2's blob
  LAID THERE on both shores (its own staging at its own start: the cold arm's clear of `$400..phystop` lies behind;
  the ROM's chain held equal without it outside its span); B3's two legs (the 6850, B3's interim call); B5 on the
  arm's declarations (the mono poll answered, R-B5-1); B6 through its answered entries (the plain run priced, the
  watched one ledgered, held to leave the same machine); B4 through `boot_launch.run` (the floppy through the FDC model, B6's
  carry handed in, our lower driver laid beside the launch on ours; the clock).
  At each boundary ours must arrive at the ROM's next slice start (`steered`, refused by name otherwise) and is
  entered at the next product's entry. PSG port A and the FDC chip are CARRIED at every boundary (`Step.carry`), from
  each shore's own runs. B3 in the chain reads the head's carried port A instead of its battery's seed. B6 runs OUR lower
  driver's probe (P4a) through the FDC model. B4 runs it too since D4 P5a (its two Floprds: the log-in's boot sector and
  the root), and leaves its own carry (port A `$24`). Every other step makes no store, declared read or modelled read in
  the DMA block; that is held.
- **The link check** (`link_check`): EVERY word-aligned `jmp.l` INTO THE ROM WINDOW each product holds, pinned
  EXACTLY as a multiset (`EXPECTED_EXITS`; the blob's scanned in B2's and B3's entries alone) — the blob's `$fc03b6` and
  `$fc03e0` once each, the display's `$fc0452` twice (its two paths) and `$fc0e1a` once (the sync wait), the late C's
  `$fc047a`, the launch's `$fc0030` (the ROM's own after a returning GEM); the head none, exactly the head's length;
  and the steering map exactly the arrivals — the head's end and the slice starts the products exit to — into the next
  entries. Negatives: a wrong slice start, a re-target to no slice start, an exit appended, a head cut short, a
  steering entry off by two.
- **Held at every boundary** (`differences`): the stop; the carry; every register but THE CARRIES, EXACTLY (`CARRIED`: B2's D1,
  A1, A3, A4 at `$fc03b6`; B3's D1, A1, D2, A2 and B2's A4 at `$fc03e0`; none from `$fc0452` on — all dead, proved
  composed); the head's links by offset while they live; the megabyte with ONLY the named mappings (the seven linked
  vectors; at gem_entry the launch's links and the returns into our code — our dispatcher's `jsr (a0)` return, the
  launch's addresses by offset — that dead frames keep INSIDE the pre-init mask) outside each slice's derived residue,
  the BIOS stack's dead frames TIGHTENED for the chain alone (at `$fc047a` apart only from `$74ff` up; at gem_entry in
  EXACTLY twenty-three bytes (R-P4-5's eleven: B3's three and our driver's eight dead frame bytes on the BIOS stack;
  R-P5a-1's twelve: our driver's dead frames on GEMDOS's own stack from B4's last Floprd, `GEMDOS_STACK_DRIVER_FRAMES`,
  each named), `APART_AT_THE_END`, and EACH BYTE'S VALUE PAIR, the ROM's and ours, held exactly (`VALUES_AT_THE_END`, one
  set on all eight chains: review RP5a's REQ-1). The stored sets differ in exactly our driver's 4-byte deeper store
  `$14a8..$14ab` (`STORED_APART`). Before D4 P5a eleven, three before P4a, five before D4 P3; measured: which P3 change laid `$7509` / `$750f`
  alike is not separated);
  the stores; every ledger; the answers. B6's answer ledger and B4's GEMDOS / FDC / clock / blank ledgers equal the
  slices' own.
- **The END surfaces (COLD)**: at `$fc047a` the mid-boot capture apart in exactly B6's D1 class; at gem_entry the
  pre-init capture apart in `$424` (D1's memctrl) ALONE. `END_PREINIT_LOWER_DRIVER` is `()` since D4 P5a (R-P5a-1): B4
  runs the floppy through the model, and the 23 bytes are the capture's.
- **The hand-off no slice sees**: B2 and B3 store our linked entries, and the ROM's later code enters them — the three
  traps of B6 (GEMDOS's init, Dsetdrv) and the three of B4 go through OUR `trap.S`, the launch's two blanks through
  OUR HBL entry; the ROM's dispatcher and HBL handler run 0 cycles on ours, and every step of ours is vetted against
  THE UNION of the spans the boot ports (`PORTED_UNION`: a vector left the ROM's, or ours calling into another
  slice's ROM text, is refused by name). THE +4 A CALL, proved: our `trap.S` minus the ROM's dispatcher is 4 cycles a call (`lea abs.l` 12
  against `lea d16(pc)` 8); the HBL entry costs the ROM's exactly.
- **I-1 (the harness)**: `aes_boot._xbios_entry` reads the ROM's function table through THE BUILD'S linked
  `xbios_trap14` too (`_dispatch_table`: `trap.S` dispatches through the ROM's own table by an absolute `lea`) — at the
  symbol's own address and holding that `lea` alone; a copy of its bytes elsewhere, our BIOS entry, or the entry not
  laid are refused as before.
- **Not chained, by name**: B4's one-program arm (its Pexec(0) clears the TPA, which holds the bench blob and so our
  vectors' targets — B4's own battery holds it); the DESKTOP.INF and files disks; any composed image (D10: the head's
  laid span `$fc6000` lies over GEMDOS's file-system code `[$fc60f2, $fc629c)` that the launch runs, 1,782 cycles —
  owed first if D10 is taken up).
- **Tier 3** (D9, the stretch kind): eight rows `BOOT chain (whole)` / `CHAINED STAGING (steered chain): [$fc0030,
  $fd9eca), <chain>` — ours every cycle in our products and the blob (the overlay of a step counted in its own step
  alone: in any other its span is the ROM's text), the ROM's in its ported spans, its dispatcher and its HBL handler;
  the rest held equal step by step: **0.990** WARM, **0.995** COLD (own cycles moved: ours +18,422, the ROM's
  +18,864), own cycles pinned exactly.

### THE FLOPPY'S LOWER DRIVER IN C — the probe, Floprd, Flopver, Flopwr and Flopfmt (`src/boot/floppy/`, `test/boot_floppy.py`, D4 P4a + P4b + P4c), and the VBL's floppy service (D4 P4d)

**Rulings it stands on** (2026-11-02):
- **R-P4-2 "Jump at ROM entries".** A 6-byte `jmp` is laid at each ported ROM entry, so every caller reaches ours
  unchanged: the XBIOS table, hdv_init's `jsr`, and every harness answer keyed by the entry. It costs 12 cycles a
  call, priced.
- **R-P4-3 "Both".** A new tier-3 row kind, *a driver call priced at its arrival*. The chained boot runs our driver,
  and B6's battery keeps its rows with the ROM's driver beside the new ones.
- **R-P4-5 "Widen exact set 3→11".** See the chain below.
- **For the later slices:** R-P4-1 "Yes, staged calls" (P4b: staged lower-driver calls at B6's Floprd arrival, on a
  writable copy of the blank disk) and R-P4-4 "VBL differential, status declared" (P4d: floppy_vbl, the ROM's bytes
  in isr.S with a C twin).
- The earlier rulings: D4 (R-D4-1..4), "ROM-window overlay" and "Own link rule".
- **The orchestrator's calls:**
  - the settle is an asm idiom (the SECTOR_SUM precedent);
  - the C is target-only;
  - the stack bound is held by making the C fit;
  - the recalibrate and seek-verify move to P4b (no P4a call reaches them).

```
make bootfloppy        # build/bootfloppy/floppy.{elf,bin} — the body at FLOPPY_LAID_AT ($fcc400, the VDI's GDP text, since P4b)
```

```python
boot.overlays(*pieces)                    # several overlays in one run (refused where two overlap); boot.pieces_of / label_of
boot_floppy.pieces()                      # (body, jump at each ported entry): boot.Overlays
boot_floppy.ARRIVALS / b6_calls(machine, arm) / rom_calls(...)   # each call B6's ROM run makes of a ported entry
boot_floppy.the_rom_s(name) / ours(name) / differences(name, rom, mine) / priced(name)
boot_late.our_side(machine, floppy=True) / priced(machine, floppy=True) / laid_with(code, floppy)
```

**The C and its glue.**
- **`floppy.c`** is the probe, the common entry, select and port A's read-modify-write, the settled `$ff8604`
  accesses, the type-I wait, force, restore, seek, the two exits and the media-change mark.
  - The common entry's UNKNOWN-TRACK RECOVERY (`$fc1caa..$fc1cca`) was a halt at P4a; **P4b ports it** (below). No
    probe reaches it, because the probe clears the record's track first.
  - The product was 674 bytes at P4a, 2,366 at P4b (4,050 since P4c).
- **`floppy_entry.S`** has three parts:
  - the entry: the ROM's own `movem.l d3-d7/a3-a6,$a28`;
  - the tail: `$fc1cf2..$fc1d28`, its two `d16(a5)` operands spelt `abs.w`;
  - the settle: `$fc1eac` byte for byte.
- **The register contract is the compiler's** (the rule's own flags):
  - D1 / D2 hold port A's bytes over the caller's upper ones;
  - D6 / D7 hold the command and the status;
  - A1 holds the record, and A5 the DMA mode register (the ROM keeps it in A6, which GCC keeps as its frame pointer);
  - A2 and A6 are never touched;
  - D3-D5 / A3-A4 are call-used, so GCC saves no register on the stack: it spills one long (the error result kept across
    the exit's last seek), and the probe's depth is the ROM's 20 bytes;
  - `-fno-function-cse` keeps function addresses out of stack slots.
- **The waits are instruction counts.** GCC compiles the type-I loop to the ROM's own four instructions, decrementing
  before each poll, so a timeout is 262,143 polls (393,215 with the motor off), as the model's ledger counts them.

**What is held.** Each probe call B6 makes is a row, both drives, on COLD's four drive arms and WARM's capture drives:
10 rows. On each:
- the stop;
- every register: D0, D1 / D2 (the caller's upper bytes kept), A0 `$9fc`, A1 the record, SR (X), and the restored
  D3-D7 / A3-A6;
- the megabyte and the stores outside the call's own frames `[$74ff, entry SP)` (the floor pinned as a literal), so
  the 36 bytes at `$a28` are held;
- every ledger, with the FDC polls counted;
- the chip.

**The stack.** Ours stores 20 bytes under the entry, the ROM's depth; the ROM goes 24 on a timeout's force. Nothing
of ours goes below the chain's floor.

**B6 with our driver.** Every drive arm holds, and the END surface is still D1 alone.

**The chain** lays our driver in B6.
- **`link_check`** pins the jump's `jmp` to the glue (`floppy jump 0xfc173a`).
- **`PORTED_UNION`** gains the ROM's ported floppy text: `[$fc1740, $fc1782)`, the probe past the jump.
- **`APART_AT_THE_END`** (R-P4-5) is 11 bytes:
  - B3's 3;
  - `OUR_DRIVER_S_DEAD_FRAMES`: `$7508 $7509 $750d $750e $750f $7512 $7513 $7515`.

  These 8 are the dead frames of B6's last probe (drive B:'s), which the launch never stores over. The ROM's hold its
  settle's saved D7 / SR and a return into its own text; ours hold a return into our body. Any code laid away from the
  ROM's addresses would differ. They are held to lie in that probe's frame span `[$7508, $751c)`, where the ROM's run
  stores too. Any further byte moving still reds.

**THE PRICE IN PLACE: how B6's and the chain's rows price our driver.** Each shore's plain run is profiled once. The
ROM's own column takes:
- the ROM's cycles in its whole lower driver `[$fc173a, $fc1f08)` on its own plain run,
- **less** the cycles our plain run spends in the driver text it still runs: `[$fc1740, $fc1f08)`, i.e. Floprd and the
  primitives it calls, the ROM's on both shores.

That difference is exactly the ROM's in-place cost of the calls ours replaces (the probes). Ours takes every cycle in
our body and our jump. The rest beside the two is held equal, and it still proves everything outside the driver equal.

**What it depends on** (review RP4a's N6): our C never runs the ROM's driver text on its own behalf, or those cycles
would move unseen from our column into the ROM's discount. It is held because **every ported entry has arrival rows
asserting the whole call ran in our spans** (`boot_floppy.priced`). The reviewer's `settle_calls_rom_s_helper`
(`jsr $fc1eac`) is killed by it. Every entry P4b-P4d ports brings its own arrival rows.

**Why not add up the arrival rows?** A call priced alone, from the machine standing at its entry, measures 40 cycles
more than the same call in place, on both shores alike. That is the resumed arrival's step-off: the "+40 an arrival"
class `boot_late._run` already names. So the slice and the chain read in-place profiles, while the arrival rows price
each call alone, with ours and the ROM's measured the same way. Floprd at its arrival costs 12,328 cycles on both
shores, measured.

**Tier 3.**
- **The arrival rows** `FLOPPY lower driver (C)`: 0.9784 / 0.9749 (capture drives), 0.9734 (drive B: on the other
  arms), 1.0000 (the two spin-up timeouts). Every cycle is pinned in `test_boot_floppy.py`.
- **B6 with our driver:** 0.86445 (134,344 / 155,410), held in its battery.
- **The chain:** 0.98988 WARM, 0.99525 COLD.

**Unpinned by name in P4a: P4b's obligations** (the DMA high byte and the side bit pinned since P4b, below). hdv_init's request is all zeros (buffer 0, sector / track / side 0,
count 0), and port A's bit 3 is never set. So these are not reached:
- **the DMA address's high byte from the request's:** the reviewer's `dma_hi_from_top_byte` survives;
- **port A's kept bits `$f8`:** `port_a_kept_f0` survives;
- **the side bit:** `side_ignored` is caught only by the cycle pins;
- **the IPL-7 RAISE around port A's RMW:** `ipl_raise_dropped` is caught only by the cycle pins. No interrupt is
  delivered in a run (D3). By contrast, `port_a_unmasked` (the mask OR-ed into the SAVED SR) is killed by SR.

The recovery halt was the other P4b item: ported since (below).

**P4b: THE READ SIDE.** `floppy.c` gains five things:
- **Floprd** (`$fc1782`) and **Flopver** (`$fc1ae2`, its verify core `$fc1afe`);
- the **recalibrate** (`$fc1d46`) and the **seek-verify** (`$fc1d7a`);
- the **error decode** (`$fc1836`);
- **one sector's read** shared by both readers. Its wait polls FIRST and counts down after: 262,144 polls to a timeout.
  Floprd writes the DMA count straight, Flopver through the settled write, as the ROM does.

A jump is laid at each new entry (R-P4-2).

**The single-drive alert** (`$fc1ebe`) ships as the ROM's bytes in `floppy_entry.S`, its `bsr $fc07e8` now a `jsr (floppy_critical_call).l` to
ours (BX1c, R-BX1c-1: by name, the `.l` form so GAS keeps the ROM's 6 bytes and every address after it). Floprd's and Flopver's glue runs it **before** the common entry's `movem`. The critical-error handler it
calls may change the caller's registers, and the save must see what the handler left.
- On a one-drive machine, a request for the other letter gets `etv_critic(-17, drive)`, `$9fa` −1, the letter
  remembered.
- Then **the caller's own drive argument is rewritten to 0**. That is ROM behaviour, kept.

**THE RECOVERY, AND ITS ONE ARM** (rulings R-P4b-1 "Add A-absent/B-present" and R-P4b-2 "Late boot only"). The common
entry's unknown-track recovery (`$fc1caa..$fc1cca`) is ported. It runs only where the request's drive has a negative
record track, which only a failed probe leaves.
- **The probe never reaches it:** it clears the track first.
- **The other drive arms never reach it:** on them every Floprd / Flopver asks after a known track (on a one-drive
  machine the alert rewrites the request to drive A:).
- **One arm reaches it:** `boot_late.A_ABSENT_B_PRESENT`, drive A: absent and B: present, the fifth drive arm. There
  hdv_boot's Floprd takes it.

What is held:
- the ROM spends 132 cycles in its text on that row alone;
- A:'s record is left `$ff00`;
- D0 is −6;
- restore, seek 10 and restore, on both shores.

**The arm is B6-only by ruling**, as every drive arm is. A chain row on it would leave gem_entry apart in four more
dead-frame bytes than R-P4-5's 11: `$7504..$7506` and `$7514`, because the ROM's recovery frames are 28 bytes deep and
ours 24.

**WHERE THE BODY LIES.** At P4b the body is 2,366 bytes, too large for Prtblk's 1 KB. So it is laid over **the VDI's GDP
text `[$fcc400, $fcd000)`** (since P4c `[$fcc400, $fcd400)`, R-P4c-1, below): rounded boxes, arcs, ellipses, wide lines, circles.
- That is VDI code GEM first runs after gem_entry. Every run that lays the driver ends before it.
- `test_the_text_under_our_floppy_body_runs_on_no_step_but_our_b6` holds this on all 8 chains, both shores.
- `test_the_rom_s_run_is_the_same_with_our_body_laid` holds it for B6's battery.
- **It stays in `$fc0000..$fcffff` on purpose.** A return into our body that a dead frame keeps past gem_entry, among
  R-P4-5's bytes, then holds the ROM's own high byte `$fc`. Over the desk's text (`$fe....`) the chain's gem_entry set
  grew a twelfth byte, `$7511`; that was measured and backed out.

**THE STAGED CALL (R-P4-1 "Yes, staged calls"):** `boot_floppy.STAGED`, `staged_arrival`. It takes B6's machine at its
Floprd arrival (COLD; the drive arm named), lays the call's arguments where Floprd's stand, and enters the entry named. The
return is hdv_boot's, and each shore gets **its own writable copy** of the capture's blank disk, compared after the run
(`Shore.images`).

The 12 staged arms:
- Floprd:
  - 9 sectors on track 5, side 1;
  - track 79, side 1, sector 9;
  - sector 10, then sector 0: record not found and the recalibrate;
  - track 80: the seek-verify fails;
  - drive B: empty: four seek-verify timeouts of 262,143 polls;
  - drive B: on one drive: the alert.
- Flopver:
  - 9 sectors;
  - sectors 8..10, one listed;
  - sectors 10 and 11, both listed: the per-sector retry reset, review RP4b's R2;
  - track 5, side 1;
  - drive B: empty.

The buffer is `$30000`. **This pins P4a's open DMA-high-byte and side-bit obligations.**

**THE PRICE OF A CALL** (`boot_floppy.priced`):
- ours: every cycle in our jump and body;
- the ROM's: every cycle in its lower driver;
- **the rest** (the critical-error handler the alert calls, 68 cycles) is held equal and is in neither column;
- our call is refused by name if it spends a cycle in the ROM's driver text: `NEVER_RUN`, and `ROM_TEXT_STILL_RUN`.

That keeps the slices' in-place price honest (review RP4a's N6).

**What is held.** Everything P4a's rows hold, plus each shore's disks after the run, and:
- the 9-sector read landing the disk's track 5 / side 1 at `$30000`;
- `$ff8609` written 3;
- port A's side bit low;
- the alert's three stores;
- each error arm's D0 / D1;
- the recalibrate's command order;
- Flopver's list (10, 0) and A2 its cursor;
- the timeouts' poll counts;
- the staged arguments laid exactly.

**Unpinned by name.** Each of these mutants is caught by the cycle pins alone, because the model cannot reach the arm:
- the read-sector timeout (−2, and the poll-first count's last poll);
- the DMA's error bit;
- CRC (−4);
- **the write-protect decode (−13)**: Floprd masks bit 6, and a read never sets it. Pinned since P4c on Flopwr's write-protected row.
- Floprd's per-sector retry reset;
- Floprd's lost-data default. Flopver's clean-read default is pinned behaviourally.
- the recovery's clearing of the track before its restore;
- a critical-error handler that changes the caller's registers, which is foreign code;
- port A's kept bits `$f8`: no ROM run sets bit 3;
- the IPL-7 raise (D3).

The design's write-protected-disk arms belong to P4c (below).

The sweeps' survivors are `port_a_kept_f0`, `alert_after_the_save` (equivalent with the default handler) and the fix
pass's `harness_arm_b_empty` (equivalent: B:'s disk is never read on that arm) (`p4b/handback.md`, `fix_handback.md`).

**Tier 3.** 29 arrival rows.

| rows | ratio |
|---|---|
| the probes | 0.9748–1.0000 |
| Floprd / Flopver | 0.9826–**1.0194** (the 9-sector Floprd) |
| Flopwr | 0.9963–1.0090 (the 2-sector write) |
| Flopfmt | 0.9990 (the bad magic)–1.0211 (interleave 10, write-protected) |
| B6 with our driver | **0.87480** (146,702 / 167,698) |
| the recovery row | 1.0000 (36,214,820 / 36,215,726) |
| the chain WARM | **0.990** (0.98996) |
| the chain COLD | **0.995** (0.99527) |

**P4c: THE WRITE SIDE.**
- **Flopwr** (`$fc1858`):
  - writing the boot sector marks the media CHANGED;
  - a write-protected disk is the decode's −13 at once, with no retry;
  - a failed seek-verify recalibrates at once.
- **Flopfmt** (`$fc1916`):
  - a seek without verify, then the track built by interleave (`$fc198c`) and written (Write Track, DMA count 31). Both
    interleave loops test at the bottom, as the ROM's do, so each pass builds its first sector unconditionally: an
    interleave of 10 over 9 sectors builds a sector 10 (pinned on a write-protected row, review RP4c's B1);
  - then its sectors verified through P4b's core, with −16 where the core lists one.
- **The shared write** (`write_and_wait`): the write direction's DMA reset `$190/$90/$190`, then the settled count and
  command, then the poll-first wait (262,144 polls).
- **The fill** (`$fc1ada`) is the ROM's `move.b d0,(a2)+ / dbf d1,*`, **an inline asm idiom inside the C**, like the
  settle and SECTOR_SUM (**R-P4c-2 "Accept inline idiom"**). In plain C Flopfmt measured 1.34; with the idiom it is
  1.02. Its counter is D1, which comes back holding the last fill's −1 in its low word, as the ROM's does.
- **The ruling covers that loop only.** The data field's loop (`$fc1a10`, the virgin word 256 times) is plain C.
- **The verify core's decode is inlined** (plain C) in its per-sector loop. With Flopfmt as the core's second caller,
  GCC had put it out of line, and the 9-sector Flopver measured 1.036 instead of 1.015.
- **The skew table** (a negative interleave) is a halt: no real caller's table exists to hold it on.

**THE BAD-MAGIC ROM BUG, KEPT** (the user, 2026-11-02). Flopfmt with any other magic branches to the error exit with
nothing set up. `floppy_entry.S`'s bad-magic glue and `floppy_stale_exit` run it on the caller's registers:
- its A5 is the base of `$a08`, `$a26` and the tail's `_hz_200`;
- its A6 is the mode register every mode word is stored through;
- its A1 is the record whose track the exit's seek writes to the FDC under the chip's last mode;
- D0 is the stale `$a26`, and the registers come back from the stale `$a28`.

**The glue's push of the caller's A5 runs the stale exit's frames 4 bytes deeper than the ROM's.** They stay above the
chain's floor, `$74ff`, and `test_the_reader_s_frames_lie_above_the_chain_s_floor` holds it. Both tails are one gas
macro, `LEAVE`, which takes the operand `_hz_200` is read through.

**Its staged row keeps B6's real Floprd-arrival registers** and lays only the arguments: A5 = 0, A6 = `$754e`
(hdv_boot's link frame), A1 = `$a50` (drive B:'s record). Both shores store the mode words into that frame and issue the
STRAY RESTORE.

**WHERE THE BODY LIES (R-P4c-1 "Widen to $fcd400").** 4,050 bytes (to `$fcd3d2`) over `[$fcc400, $fcd400)`, still VDI text GEM runs only
after gem_entry, ending before init_wk at `$fcd402`, on the `$fc` page.
- `test_the_text_under_our_floppy_body_runs_on_no_step_but_our_b6` holds the span on the real product.
- The alternative of shrinking the C (helpers out of line) grew the chain's gem_entry set to 16 bytes, so it was not
  taken.

**THE STAGING** gains Flopwr's 8 rows and Flopfmt's 9 (the bad magic at COLD's arrival and WARM's, where `_hz_200` is
`$b32` and the tail's read of it shows; one with a virgin word of two different bytes, `$1234`, so the data field's byte
order shows), with Flopfmt's own argument layout (`StagedFormat`). Drive A:'s disk is declared write-protected for the WP
rows (`Arrival.protected`).

**Tier 3.** 46 arrival rows.

| rows | ratio |
|---|---|
| Flopwr | 0.9963–1.0090 |
| Flopfmt | 1.0189–1.0211 |
| Flopfmt's timeout | 1.0002 |
| the bad magic | 0.9990 |

B6 and the chains are unchanged.

**Unpinned by name:**
- the write's timeout;
- the lost-data bit;
- −16, the DMA error on a write track and Flopwr's retries reset after a good sector, held only by the rows' cycle counts;
- interleave 0 (it never ends) and a sector count ≤ 0;
- the skew table (a halt);
- non-9-sector formats (refused by the model);
- motor-off;
- the bad-magic exit's caller-A5 base against an absolute read: both real arrivals have A5 = 0, so the two coincide.

**P4d: THE VBL'S FLOPPY SERVICE (`$fc1bc4`), R-P4-4 "VBL differential, status declared".**

It ships as **the ROM's bytes** in `src/bios/isr.S`, the wave-18 precedent for interrupt handlers. That is the service,
`$fc1bc4..$fc1c48`, plus the two driver routines it `bsr`s, transcribed beside it: `$fc1e60` (port A) and `$fc1ea4`
(the settled status read, with its settle). Its **C twin** is `src/bios/vbl.c`'s floppy_vbl.

Both are held through the **existing VBL differential**, unarmed. `flock` is clear, and:
- the FDC's status bytes are **declared as a sequence** (motor on or off, protect on or off: device answers by
  declaration);
- port A is declared by `psg_seed`, using bytes the boot's own runs carry.

Seven arms are covered:
- the motor on;
- the motor off, with the deselect;
- already deselected;
- drive A:'s and drive B:'s write-protect poll;
- the one-drive machine, where drive A: is selected but drive B:'s latch is written;
- a poll and the deselect in one frame.

The twin prices 0.84–0.97 and the transcription 1.00.

**No `jmp` is laid at `$fc1bc4` in the boot's ROM window** (R-P4d-1 "No jump, record why", the user, 2026-11-03: the one
exception to R-P4-2). No boot run takes a VBL (D3), and `isr.S`'s VBL calls ours.

**The whole lower driver `[$fc173a, $fc1f08)` now has a shipped implementation of ours.**

**The upper driver (D4 UD1).** hdv_init (`$fc0f44`) and hdv_boot (`$fc1560`) are C in `src/boot/floppy/upper.c`,
linked LAST into the floppy product (the lower driver's addresses do not move) and reached by the same 6-byte `jmp`
laid at each ROM entry (R-UD-3). THE FORM (R-UD-14, "Accept the form": a C function is itself the ROM entry, with
inline link/unlk/movem/exit asm reproducing the ROM's frame and `-Wframe-larger-than=0` as the guard — for UD1 and
the later slices): no `.S` glue; `upper.c` is its own object under its own flags — D1-D7 / A1-A6 fixed, no spill
allowed (the C never moves SP). The form holds at -O2 only: -Os outlines the exit and spills, and the guard refuses
it. hdv_boot carries `sum_words` inline (R-UD-12); since BX1c it calls our thunk (`floppy_hdv_init_thunk`, `$fc0c2e`) by
name. Each call is held at its
arrival (`test/test_boot_floppy_upper.py`) on every register (no scratch named), the lower driver's arrivals (SP and
the `$a28` registers) and the R-UD-7 / R-UD-15 stagings (bug 10 pinned by a held surface), and priced twice — the
whole call and the upper driver's own cycles, each under 1.10 (R-UD-6, tier3's `upper_own_within_bar`). The laid
span is `[$fcc400, $fcdc00)` (R-UD-2).

**The upper driver, D4 UD2a (2026-12-10).** Getbpb `$fc0fca` and Mediach `$fc117a` in C in `src/boot/floppy/upper.c`,
with getiword `$fc1714` as our Getbpb's own callee. The form is R-UD-14 (the C function is the ROM entry). The ROM's
register locals are GLOBAL register variables plus an empty-asm barrier (`IN_ITS_REGISTER`), because a local bound to
a fixed register is not kept there. B6 never calls either routine, so their rows come from B4's launch
(`boot_floppy.B4_ARRIVALS`): GEMDOS's log-in Getbpb and checkmedia's first Mediach, plus the R-UD-7 stagings there. A
B4 call's dead frames are `B4_CALL_FRAMES[entry]` (Getbpb $50, Mediach $10) under its entry SP on GEMDOS's stack, not
the chain's floor; a row that stops at a trap holds the frames above its stop SP live, all but each shore's stacked PC
(`boot_floppy.dead_spans`).

**A staged row lays the masked capture bytes it depends on (KIT-2, R-KIT2-1..3, 2026-12-14).** A capture's masked
noise is not a fixed input: re-capturing the same tree moved two classes of it and seven rows with them. So a staged
row that depends on such a byte lays it by value, as a labelled staging — drive B:'s two VBL bytes `$9f9` / `$9fb`
clear on every staged Getbpb and Rwabs row (`boot_floppy.lay_drive_b_vbl_clear`, R-KIT2-1), and the DESKTOP.INF
machine's `_hz_200` and timer-C divider on the Format and Copy chains (`aes_desk.inf_preinit_clock_laid`, R-KIT2-2).
The check is the flip guard (R-KIT2-3): each B4 staged row re-run on the ROM's shore with the two VBL bytes flipped
must answer the same, make the same lower calls and spend the same own cycles.

**The upper driver, D4 UD3a (2026-12-10; R-UD3-1 split UD3a then UD3b).** checkmedia `$fc11e4` and Rwabs `$fc12b6` in
C in `src/boot/floppy/upper.c`, the form R-UD-14, each a `jmp` at its ROM entry. Our Rwabs calls the ROM's floprw
`$fc1340` by `jsr` at the ROM's `bsr.s` depth, and floprw's critical RETRY reaches our checkmedia through the jump at
`$fc11e4` (pinned: one arrival there on our shore, the ROM's second, at floprw's depth `$14d0`). floprw and the
getiword it calls on a verified write stay the ROM's until UD3b: floprw lies outside `ROM_DRIVER_TEXT`, so both shores
run it and its cycles are each call's REST, in neither column; `ROM_TEXT_STILL_RUN` is unchanged. Exits are shared as
the ROM shares them with `ONE_EXIT` (`optimize("no-reorder-blocks")` alone: 376 B without it, 328 B with; GCC's "not
for production" caveat guarded by the frame guard and the batteries' pins). Rows come from B4 (GEMDOS's first read of
each captured disk) plus the design §3 stagings (`StagedRwabs`, 17: the negative flag and a NULL buffer on drive B:
among them); a Rwabs call's dead frames are `B4_CALL_FRAMES[RWABS]` = $74 ($8c since UD3b). The chain's gem_entry set grows 23 → 25 by
value (R-UD-5): floprw's return into Rwabs, `$14fc..$14fd` (`boot_chain.RWABS_S_FLOPRW_RETURN`), R-P5a-1's twelve
unmoved.

**The upper driver, D4 UD3b (2026-12-10/11; R-UD3-1, R-UD3b-1..3).** floprw `$fc1340` in C in `src/boot/floppy/upper.c`,
the form R-UD-14 (`link a6,#-6` / `movem.l d2-d7/a5`, the `tst.l (sp)+` exit, `ONE_EXIT`), with a `jmp` laid at `$fc1340`
and at getiword's `$fc1714` (its body was ported in UD2). Our Rwabs now calls our floprw by name, and floprw calls our
checkmedia and getiword by name. The lower driver's Floprd/Flopwr/Flopver are called by address at the ROM's depth.
`ROM_TEXT_STILL_RUN` drops floprw, and the REST pricing of floprw is retired. D7 carries the register global
`sector_bytes`, so floprw's long answer in D7 is read and written only through asm with declared operands (`D7_IS`,
`asm goto`). The record's division and the advance's shift are asm too: in C the first fails the frame guard (an 8 B
spill) and the second uses the held A0. Ten more `StagedRwabs` rows are pinned (eight of design §3, two by
R-UD3b-1/2):
- 20 records from 5 (three passes, across a side and a track);
- a write with `_fverify` set and with it 0;
- an odd buffer, read and write (each sector through `$16da`);
- an odd buffer whose read fails (bug 6: `$16da` copied out anyway);
- record 10 on a drive never logged in (bug 7: one side of 9);
- record `$8000` (bug 8: negative);
- (R-UD3b-1) drive B: empty with Mediach's delay laid 0 (`no_delay`), RETRY then IGNORE: floprw's retry checkmedia reads
  and answers E_CHNG at `$fc14ca` on both shores (it also pins the drive checkmedia is handed);
- (R-UD3b-2) drive B: empty, flag 2, RETRY then an error: no checkmedia at floprw's retry.

The deepest Rwabs row, the delay-0 row, sets `B4_CALL_FRAMES[RWABS]` to $8c (R-UD3b-3: floprw → checkmedia $48 plus
checkmedia's Floprd timeout $44, equal on both shores). The chain's gem_entry set grows 25 → 27 by value (R-UD-5):
floprw's return into Rwabs and Floprd's return into floprw (`boot_chain.UPPER_DRIVER_S_DEAD_FRAMES`). The −16 verify
failure stays unpinned by name (R-UD-13).

### THE BX PRODUCT AND ITS ROW KIND — the rest of the BIOS / XBIOS, ported at ROM entries (`src/bios/bx/`, `test/bx.py`, boot BX1a, BX1b, BX2, BX3, BX4a)

**The driver's three BIOS-region helpers** (BX1c, R-BX1c-1..4, R-BX-13): the critical-error call `$fc07e8`, the odd
buffer's bounce `$fc0c0c` and hdv_boot's thunk `$fc0c2e` are ported into the floppy product, linked LAST in `upper.c`
(`floppy_critical_call`, `floppy_bounce`, `floppy_hdv_init_thunk`), and called BY NAME with `jsr (sym).l` — no jump laid
at their entries, because every ROM caller of them lies in the driver text ours replaces whole. The thunk (8 B) and the
bounce (34 B) are the ROM's own instructions in asm (C cannot unroll the bounce identically). The critical call FALLS
INTO `$fc07ee` in the ROM (the default handler, `moveq #-1,d0 / rts`), which stays the ROM's until BIND (R-BX1-4), so
ours is `move.l etv_critic,-(sp)` / `jmp $fc07ee` (12 B = 6 + one 6-byte `jmp`, the R-BX1c-3 aim). That tail jump's 12
cycles are netted from the row's own verdict (`boot_floppy.priced`'s `tail`, measured off the profile over the
`floppy_critical_tail` label; tier3 nets it as `bx_jump`, verdict `jump`; past the bar even net, `accepted` only where
pinned). The helpers' cycles are in each floppy row's WHOLE call on both shores (the ROM's helper spans are in
`ROM_DRIVER_TEXT` and `NEVER_RUN`), and outside the upper driver's own column (R-BX1c-4). Exact own pins: thunk and
bounce ours == the ROM's, the critical call the ROM's plus one jump a call (`boot_floppy.helper_faults`); their bytes
compared with the ROM's. STATUS lists the three as verified, unpriced. The `moveq #-1,d0` the ROM's fall-in sets is
pinned on a held surface by a second labelled staged handler class (R-BX1c-8, `boot_floppy.D0_AS_ENTERED`): a bare
`rts`, so the -1 is the call's answer on both shores (two Rwabs rows, through checkmedia and through floprw).

The rest of the BIOS / XBIOS (phase BX, rulings R-BX-1..15, R-BX1-1..6) is ported in the ROM-entry form (R-UD-14), each
routine a C function that IS its ROM entry, reached through a 6-byte `jmp` laid there (R-P4-2). `src/bios/bx/` is linked
by its own rule into `build/bx/` at `BX_LAID_AT` (`include/bios/bx.h`): the span `[$fcdc00, $fcf800)`, 7 KB of the VDI's /
Line-A's text past the floppy's span. That text IS run by every VDI text call and Line-A TextBlt, so the span is safe by a
RULE (R-BX1a-1, narrowed by R-BX1c-5): a run that lays the product executes NO ROM BYTE INSIDE THE SPAN — `bx.run`
refuses, by name, a laid run that spends a cycle in `bx.SPAN` (the ends `BX_LAID_AT` / `BX_LAID_LIMIT` from `bx.h`) outside
our own pieces, pinned at each end by one-instruction probes (`bx.Call.stop`) read off the ROM's instruction stream. The
rest of the VDI / Line-A text is no hazard. The CHAIN FILL PROOF (`test_bx.py`) runs our whole boot, reset to gem_entry,
on all 8 chains, with the span filled with `illegal` on every run of it — each slice's `boot.run` and B4's
`boot_launch.run` — and requires it equal on every surface; its sensitivity checks fill a word each leg runs (v_clrwk's
first, B5's; GEMDOS's trap entry's first, B4's alone) and require a named difference. BX1a laid it empty; BX1b
ports Bconin PRT: `$fc2104`, Bconin AUX: `$fc2150` and rs232_prime_if_idle `$fc21c2` (`bx.PORTED`).

**Blitmode and the Line-A vector set** (BX2, R-BX2-1/2): XBIOS Blitmode `$fc0ef6`, the blitter probe `$fc0f1a`, the mode
set `$fc4dde`, blit_mode_get `$fc4e06` and the Line-A vector set `$fca99e`, each with its jump. The probe is
`src/bios/bx/probe.S`, the ROM's 42 bytes but the handler longword (it catches its own bus error and reloads SP: no C
body can say that), linked first, with NO C TWIN (R-BX2-2); `blit_mode_get` lives once in `include/xbios/blitmode.h`,
shared with `src/vdi/inquire.c` (on target its image is `bx_memory`, which the link rule's `--defsym` puts at 0). The
probe's bus error is taken on both shores (`bx.Call.faults`, declared for both probes); the frames differ in the stacked
PC alone, so IN THE `faults` LEDGER ONLY a frame whose PC is exactly our touch + 4 is compared as the ROM's `$fc0f38`
(`bx.mapped_faults`, R-BX2-1; each other field held exactly). B5 and the chain LAY THE PRODUCT
(`boot_display.laid_with_bx`): `display.c`'s `bsr $fc0f1a` / `jsr $fca99e` reach our jumps in place; each shore's own column carries the
ports (R-BX-11: the ROM's its text of them), the who-ran check covers `bx.never_run`, and the span refusal runs on every
laid leg. A BX2 row is entered at its port's own jump, so the oracle's entry charge lands in that jump: tier3 nets the
jump less `bench.overhead[1]`.

**The console re-init** (BX3, R-BX3-1..3): console_reinit `$fca914` and its cell setup `$fca9b8` (the cells' table carried),
each with its jump. Its rows are entered at the ROM's CALLER — Setscreen `$fc0ab8` or setres `$fca6d4`, the ROM's on both
shores — and priced under the port (`bx.Call.port`; no entry charge netted). A call that waits carries a Phase-8 schedule
(`bx.Call.schedule`, threaded through `boot.run`, which makes the kit's bench vet itself: every boot segment ends at a door,
where the kit skips it): Vsync's one vertical blank, a read trigger on `_frclock`. A call that traps leaves the ROM
dispatcher's register save below the staged `savptr`: a second dead window (`bx.TRAP_SAVE_AREAS`), exact, the gap above it
held. The rows stage a console in use (`bx.CONSOLE_IN_USE`, R-BX3-1), since the snapshot's fresh one already holds every
value the re-init resets. The host cores' halts stay until BIND (R-BX3-2). A port's byte aim widens only the calls OUT of a
`bsr.w`'s reach from the span (`test_bx._widened`).

**The clock** (BX4a, R-BX4a-1..6): Gettime `$fc0e96`, Settime `$fc0ea4` (with the dispatch `$fc0eb0`), the RP5C15's probe
`$fc4c0c`, read `$fc4c44` and set `$fc4d02` SHIP AS `src/bios/bx/rtc.S`, the ROM's bytes but the dispatch's `bsr.w`
displacement (R-BX4a-4, B4's precedent; `.word` encodings where GAS will not emit the ROM's form). Their C is KEPT AS A
TWIN: `bx.c`'s clock under `-DBX_RTC_C_TWIN`, which the Makefile's twin rule links into `build/bx/twin.{elf,bin}` at the
same `BX_LAID_AT` (`make bx` builds both; the twin is never laid with the product). `bx.product(bx.TWIN)` lays it, and
the twin test holds every clock row on every surface with it; its bytes are pinned off the bar, its cycles recorded in
STATUS, not asserted. The chip's geometry and the resync's cores live once, `static inline`, in `include/bios/rtc.h`
(R-BX4a-5). B6 runs the probe on the capture's plain ST, declared through KIT-2's "store does not reach" column
(`gemdos_process.the_capture_s_plain_st`, R-BX4a-1).

**The 6301's clock** (BX4b, R-BX4b-1..8): clockvec `$fc1f08`, the IKBD's Gettime `$fc1f52` and Settime `$fc1f6c` (with the
BCD put `$fc1fda` and read `$fc1fee`) ship in the same `rtc.S`, the ROM's bytes but each send's `jsr` abs.l, with the same
C twin rule; the product holds eighteen ports. clockvec's rows enter the ROM's `isr_acia` over a staged exception frame —
`Call.frame`, the SR the interrupt was taken at, the caller's SR and `RETURNS_TO` stacked in place of a return address —
the 6301's packet a Phase-16 sequence on its data port. Gettime's wait is a labelled Phase-8 schedule whose stores are
clockvec's own on the ROM's run (`bx.clockvec_stores`), its dead frames its own `CALL_FRAMES` window (`Call.window`).
Tsetdate / Tsettime's accepting arms close at BIND, reached at their own entries once our GEMDOS dispatcher is laid (R-TSET-1).

**Prtblk's output helpers** (PB1, R-PB-1..6, R-PB1-1): put_char `$fc41a4`, put_string `$fc41f0`, lst_out `$fc4230` and
aux_out `$fc425e`, in C; the product holds twenty-two ports. Their rows enter the ROM's CALLER, Prtblk `$fc31fa`, with D0
and A5 as the XBIOS dispatcher leaves them, its block, pens and source staged in a claimed `staging.HIGH_BANDS` band (the
free TPA under the stack is the Tier 3 blob's room, `test_room_poison`). Alcyon passes a word argument as the top word of
GCC's long slot (`ALCYON_WORD_SHIFT`), and every op on the ROM's path is word- or byte-sized, so D0's high word is the
caller's wherever the driver leaves D0 alone: put_char and put_string take D0 in and carry it (an AUX: row with the
transmitter busy pins it). Ours is shallower than the ROM's Alcyon frames: the ROM's depths stay in DEPTHS, ours as measured
in `test_bx.OUR_DEPTHS`, inside the ROM's window (R-PB-2). The printer's timeout is a labelled Phase-8 schedule on `_hz_200`
(R-PB-4). lst_stat / aux_stat stay ROM text (no caller, R-PB-5).

**Prtblk itself** (PB2, R-PB2-1..3): XBIOS 36 `$fc31fa` in `src/bios/bx/prtblk.c`, the product's SECOND translation unit,
at the target ABI (R-PB-1): built with `BX_PRTBLK_CFLAGS` (BENCH_CFLAGS with D1 / D2 / A0 / A1 / A2 fixed) and linked into
`bx.elf` and `twin.elf`; the product holds twenty-three ports. It is plain C over the ROM's statics at their addresses,
and leaves as the ROM does, on one `tst.l` of a modelled argument slot. One inline idiom, the parameter block's
`move.b (a0)+,(a1)+` copy (`COPY_BYTES`, R-PB2-3), its count stepped by `subq.w` / `bne` rather than `dbf` since
R-PB3-8 — the ROM's `subq` leaves X clear at every early refusal, and ours must too. THE MASK (R-PB2-1): on the Prtblk rows only, D1 and A1 at the
return are Prtblk's own scratch and masked, labelled per row (`Call.masked`), each mask held to exactly the registers
the two shores leave apart. THE OVERLAY-WINDOW EXEMPTION (R-PB2-2): B4's launch, B5's display and B6's late overlays lie
in Prtblk's text, so every vet that lists the ported BX text cuts each overlay's window on the run that lays it
(`bx.never_run_beside`) until BIND relinks them. Its rows reach every instruction of the ROM's Prtblk; AUX: graphics
stays unpinned (R-PB-6). `test/test_gcc_move_hazard.py` holds every target product free of a GCC m68k miscompile met
here (a MOVE whose `(An)+` source register is reused in its destination's address: `docs/on-target-execution.md`,
class 6).

**scr_dump's default** (PB3, R-PB3-1..10): `$fc0d62`, what `$502` names, SHIPS AS `src/bios/bx/scrdump.S`, the ROM's
152 bytes but its `bsr.w` aimed at `bx_prtblk`, with a C twin in `bx.c` under `BX_SCRDUMP_C_TWIN` (the twin build defines
it beside BX_RTC_C_TWIN; held to the same rows, its figures recorded, not asserted). It builds Prtblk's block in its own
static at `$9d8` from `sshiftmd`, Setprt's configuration and the shifter's own palette registers (declared per row through
`io_seed`, R-PB3-5). Its rows are cheap cuts at output byte 1 or 5 by R-PB-4's retry window (R-PB3-1), refusals before
any byte, Alt-Help again (the trailer alone), the ROM's VBL with `_dumpflg` 0, and v_hardcopy by `trap #14`. Masked
narrowly: D1 / A1 where Prtblk ran (R-PB3-4), A0 — the ROM's sizes table against ours — where Prtblk refused first
(R-PB3-6). UNPINNED: AUX: graphics, and the stale `$9f4` masks pass-through no ROM code can reach (R-PB3-10).

**The RS-232 interrupt handlers** (BX6, R-BX-3): receive `$fc26f6`, transmit `$fc2794`, CTS `$fc27ae`, receive error
`$fc27fa` and transmit error `$fc281c` SHIP AS `src/bios/bx/rs232.S`, the ROM's 320 bytes but each call of the RS-232 text
past them a `jsr` abs.l (334), with a C twin in `bx.c` under `BX_RS232_C_TWIN` (the twin build's third flag; GCC
`interrupt_handler`s calling the ROM's ring_put, prime and RTS set with their register contract). A jump laid at each
entry keeps B3's MFP vectors as they are. Their rows enter each handler over a staged exception frame at IPL 6
(`bx.rs232_isr`), the USART's registers declared through `io_seed`, GPIP through `hw_seed`.

**The bombs** (BX7, R-BX-3, R-BX7-1..5): the CPU reaches `$fc0b50` through vectors 2..63, each `(n << 24) | $fc0b50`; the
68000 (and the oracle) keep that top byte in the PC, the ROM's own `bsr.s` pushes it, and the handler reads the bomb count
from it. So the jump is laid at `$fc0b54`, BEHIND that `bsr.s` / `nop`, which run on both shores (R-BX7-1). The entry SHIPS
AS `src/bios/bx/crash.S`, the ROM's bytes (C twin in `bx.c` under `BX_CRASH_C_TWIN`, the twin build's fourth flag); the
drawer `$fc0ba6` is C, `src/bios/bx/bombs.c` — its own translation unit, because `bx.c`'s file-scope global register
variables leave its register-exact locals nothing to allocate — with its three PC-relative table reads one named idiom
(`PC_INDEXED`, R-BX7-4) and the table a C `const` laid right after it. Rows enter by REAL exceptions: one faulting
instruction in the snapshot's empty TPA, stopped at Pterm0's GEMDOS entry (R-BX7-2). THE PRICE IS DERIVED (R-BX7-5): the
profiler keys cycles by the whole PC, so the ROM's handler books none and its own is its whole less our run's part beside
our own — low by our jump's cycles, biased against ours (`bx.derived_rom_own`, labelled in tier 3).

The row kind (R-BX1-6): a BIOS / XBIOS call on BOTH shores as image runs (no host twin) — a Tier 1 case's machine entered
at its ROM entry (Bconin, for BX1's AUX: / PRT: calls), the ROM's run to the return and ours with the product laid,
compared under the floppy's rules (`boot_floppy.slice_differences`: the stop, every register, the megabyte and the
stores outside the driver's dead frames `bx.CALL_FRAMES`, every ledger); Tier 3 prices each shore on its own cycles
(`bx.priced`, `tier3.bx_call_on`: ours the product's body and jumps, the ROM's the text its ports replace).
Every row enters at SR $2300, the TRAP caller's level (`bx.CALLER_SR`, R-BX1b-5), so an IPL bracket's restore shows on
the held surfaces.

How a port is written and judged (BX1b):
- **Fixed registers.** BX_CFLAGS passes `-ffixed-{d1..d7,a1..a6}`, so GCC allocates only D0 / A0 (the ROM's scratch
  pair) and NEVER touches the fixed ones: whatever the ROM's callees leave there (ring_get's D1 / A1, the strobe's D2,
  the RTS clear's D1 / A1) passes through to the call's return untouched, as the ROM's. `-Wframe-larger-than=0`
  refuses a spill.
- **Byte aim (R-BX1b-1).** The ROM's bytes + 2 per `bsr.w` / `bra.w` + 4 per `bsr.s` that reaches out-of-range ROM text
  (it becomes `jsr` / `jmp` abs.l), derived from the ROM and pinned per site (`test_bx.WIDENED`); ceiling 1.10x.
- **Verdict `jump` (R-BX1b-3).** A BX row is judged net of our cycles in the jump laid at its ROM entry, measured off
  the profile (`bx.Shore.jump`); tier3 prints the jump line (ours with and without it, the whole call) under each BX
  row. Until BIND removes the jumps.

```
make bx                # build/bx/bx.{elf,bin} — the body at BX_LAID_AT ($fcdc00)
```

## Writing a case

```python
from harness import addrs, differential, report

def _glue(lib, buf):
    return lib.xbios_random(buf)

diffs, info = differential(addrs.XBIOS_RANDOM, {"a5": 0, "_pokes": pokes}, _glue, poison=True)
assert not diffs, report(diffs)
assert info["ret"] == info["regs"]["d0"]
```

* **Addresses come from `include/addrs.h`**, through `tools/addrs.py`, which parses it. The C cores
  include the header and the cases read the same `#define`s, so an address cannot be right in the
  reconstruction and wrong in the case that proves it.
* **Enter a function the way the dispatcher does.** Both trap dispatchers (`$fc07fc`) pop the
  function number and `suba.l a5,a5`, so every BIOS/XBIOS routine runs with **A5 = 0** and reaches
  low RAM and the I/O page through 16-bit displacements off it. Pass `{"a5": 0}`.
* **Stack arguments** go at `emu.STACK_TOP + 4` (the sentinel return address occupies `+0`), poked
  through `_pokes`. That is inside the band the diff drops, which is where a caller's frame belongs.
* **Perturbing the snapshot** is an ordinary poke: `{addrs.RANDOM_SEED: seed.to_bytes(4, "big")}`
  proves a function over *inputs* rather than over the one machine that was captured.
* **Declare every hardware byte with `io_seed`.** `io_seed={addrs.SHIFTER_RESOLUTION: 0x02}` is the
  one door, and it is the one most BIOS/XBIOS routines need — the shifter, the video base, the
  palette, the MFP's interrupt registers. A byte read of an I/O address nothing declared **refuses
  the case**. The declared byte is served on every read of it, a wide read is N declared bytes and
  one ledger entry, and the whole ordered stream is compared, so a read whose result the routine
  DISCARDS (clearing a status flag by reading it) is still a compared fact. The reconstruction reads
  through `hw.h`'s `io_read8`/`io_read16`/`io_read32`, which the on-target build in
  `atari/shim_include/hw.h` supplies as the real volatile access.
  * **The models are two; the door is one.** A Phase-7 named slot (`emu.HW_ADDRS` — `$fffa01`,
    `$fffc00`, …) written into `io_seed` is ROUTED into that model, which keeps its own rules and
    its own ledger; `hw_seed={0xfffa01: 0xb0}` still works and is the same declaration. Declaring
    one address through both doors is a `ValueError`. See `TRAP_MODEL.md`, Phases 7 and 15.
  * **The YM2149 is the exception**, because Phase 6's file is keyed by REGISTER NUMBER and a read
    of `$ff8800` answers whatever was last latched there: `psg_seed={7: 0x3f}`, refused by name if
    written as an address.
  * **A byte the run itself STORES to and then reads back is refused**, and no bigger declaration
    fixes it: the declaration describes the machine on ENTRY. Run the case up to the write, or enter
    past it declaring what the write left. (Where the register really LATCHES the store, say so with
    `emu.write_through(byte)` — see above.)
  * **A routine whose successive reads of one address must DIFFER takes a LIST**:
    `io_seed={addrs.MFP_GPIP: [asserted, idle]}`. The Nth read is served the Nth byte, the list works
    on a named slot as readily as on any other address, and reading past its end is a refusal rather
    than a sticky last byte — so a list is also the case's statement of HOW MANY reads it describes.
    `test/test_bios_ikbd.py`'s two-pass case is the worked example.
* **Off-image effects are compared automatically**: the PSG access ledger and register file, the
  hardware read and write ledgers, the scheduled-write wait counts.
* **A difference by nature is dropped by name, per byte**: `case.run(dropped=((lo, hi, why),))`, and every
  dropped byte must be one the ORIGINAL wrote (`rom_bench.vet_dropped`, the rule Tier 3's drops share). Where
  the run decides the extent (a stack with `link` holes, a record armed on one path), use
  `case.run(dropped_windows=...)`: only the bytes of the window the original stores are dropped.
* **An address a routine FORMS is on the 24-bit bus.** The 68000 drives 24 address lines, so a sum past
  16 MB lands where the ROM wraps it — and the host, whose image is a flat array, must wrap it the same way
  before it bounds anything (`include/m68k_idioms.h`'s `bus_dereference`: the identity on target, a mask on
  the host). Two layer policies hold that: the BIOS console forms every screen address through `vt52.h`'s
  `console_screen_block(image, at, bytes)` — form, wrap, THEN bound the wrapped span — for the cursor, the
  glyph, the clear and both scrolls (a cell past 16 MB is the row above the screen, as on the machine); and
  `vdi.h`'s call and workstation accessors (`intin_word`, `ptsin_word`, `contrl_word`, `answer_intout`,
  `work_word`, … and `caller_word` for a held cursor) SUM THE FIELD OFFSET, THEN MASK — the 68000's
  `d16(An)` — never mask the base and add. New code that dereferences a caller's pointer goes through them;
  a raw `image + linea_pointer(...)` is the parked host-SIGBUS class (`STATUS.md`). The AES reaches EVERY caller's
  pointer through one family, `m68k_idioms.h`'s `bus_span(address, bytes)` and the `bus_byte`/`bus_word`/`bus_long`
  readers with their `set_bus_*` setters (sum, wrap, access — the plain access on target). Off target it REFUSES BY
  NAME what the 68000 could not do: a word or longword at an ODD address (the address error, vector 3 — the oracle's
  Musashi is built without address errors, so no differential could show it) and an access whose bytes run PAST THE
  TOP of the bus (the host image ends there; the bound is written `at <= OS_BUS_ADDR_MASK - (bytes - 1)` so it cannot
  wrap). One spelling, so a bound is fixed once — it replaced a dozen re-spellings under nine names. The setters also
  refuse BY NAME a STORE any byte of which lies at or above the top of RAM (`ST_RAM_BYTES`, `$100000`): the oracle drops
  such a store and an ST loses it or takes a bus error, while the host C would write its image (fm_strbrk's 5th alert
  button reaches `$ff1100`). Reads are not refused; on target the store is the plain one.
* **Stage EVEN pointers in-process.** A refusal is `recreate_not_reconstructed`, an `abort()`: an odd word pointer (or a
  span over the bus top) handed to an AES core inside pytest ends the WORKER, not the case. A case that means to show
  the refusal runs the core in a CHILD process through `vdi_helpers.refusal()` / `refusal_over()` and asserts on its
  stderr (`test_aes_resource.py`'s bus-top cases are the pattern).

## A STAGED RAM DISK — the shape the file system needed

Every case above proves a routine over the captured machine's own RAM. The GEMDOS file system
cannot be proved that way: its whole subject is a medium, and the machine this snapshot came from
has a blank floppy in drive A: that no case may spin.

**What makes a disk stageable is where GEMDOS stops.** It makes no hardware access at all, and
reaches a disk through exactly three BIOS calls — `Rwabs`, `Getbpb`, `Mediach` — which are the
dispatch table's INDIRECT entries: entries 4, 7 and 9 of `$fc0846` have bit 31 set, and the
dispatcher's `movea.l (a0),a0` turns each into a jump through a RAM VECTOR (`hdv_rw` `$476`,
`hdv_bpb` `$472`, `hdv_mediach` `$47e`). Those three longwords are ordinary system variables, so a
case pokes them — and from that moment the ROM's own file system is running against a disk the case
built, with no hardware touched by either shore and no model of a floppy anywhere.

**It is the RAM-VECTOR PAIR one layer down** — the arrangement `test/isr.py` already makes for the
routines an interrupt handler calls, and `include/staged_call.h` for the handler's own side:

* for the ORACLE, three real 68000 stubs in the case's band, which copy sectors to and from an image
  poked into free RAM, answer a pointer to a staged BPB record, and answer the MEDIA-CHANGE LONGWORD
  the case poked — which is what makes all three arms of that protocol reachable, the ROM's own
  truncation of it to a word included. They
  are hand-built from named opcode words (`test/gemdos_fs.py`, the shape `gemdos.slice_trampoline`
  uses), assembled offline by `m68k-elf-as` to get them right, and pinned by EXECUTION: a stub
  reading `recno` or the buffer pointer from the wrong stack slot transfers the wrong sector, and
  the candidate — handed the same arguments by C — transfers the right one, so the byte diff reds;
* for the CANDIDATE, a hook the case binds to `recreate_call_disk_vector` (`include/gemdos/fs.h`),
  with the same three effects in Python over the same image bytes.

**The disk is COMPARED IMAGE, and that is the whole of why this works.** The sectors, the buffer
control blocks, their 512-byte buffers, the drive media descriptor and the staged BPB are all
ordinary RAM inside the differential's byte compare — so "the ROM wrote this sector and we did not",
"we wrote it to the wrong record", "we kept a buffer the ROM invalidated" are all ordinary red
diffs. Nothing is excluded, nothing is waived, and the harness needed no new door.

**What it costs is a fourth tenant of the free window.** `project.toml` declares three
(`stack_top`, `bench_base`, `staging_base`) and `RomBench._vet_tenancy` refuses an overlap between
them. A FAT12 floppy does not fit in the 4 KB case band, so the disk takes 44 KB — and a user buffer
after it — ABOVE the oracle's stack band, at `$82000`, as a claim of `staging.HIGH_BANDS`, which
refuses every other tenant up there by name; `test_gemdos_fs_disk.py` asserts the captured snapshot
leaves every byte of it zero. (It stood at `$68000`, between the blob and the stack band, until band
6 wave 0 re-cut the window.)

**The declared staging band is the blob's ceiling.** It stands at `$75000` and ends where the VDI's
staged window begins (`$76000`; the AES's follows, to `$7e000` — two windows only the batteries know),
and it is the LOWEST tenant above `bench_base`: so the one overlap the kit refuses by name — the blob
over the band — fences every tenant above it. `test/test_window.py` holds that no registered span
(`staging.Registry.ALL`) starts below the band, that the band ends exactly at the VDI's window, and
drives the refusal with a blob really linked two bytes past the band (refused where it is LOADED —
`RomBench`'s constructor — not where it is linked). A battery that needs a span of its own takes it in
`staging.HIGH_BANDS`, never below the band.

**A priced row's ROM shore may not READ the blob's room** (`test/room_poison.py`,
`test_room_poison.py`). `[bench_base, staging_base)` is free RAM on the ROM's shore and THE BLOB on
ours, and the kit vets a case's POKES there, not its reads: a case whose ROM-shore run reads the room
is green or red by the linker's layout (one row was: STATUS, band 6 wave 0). The kit keeps no ledger
of RAM reads, so the guard is a POISON DIFFERENTIAL: every row of the table is measured twice, cold —
as the table measures it, and again with the room filled, under every oracle run that holds no blob,
with bytes that are non-zero and differ from both blobs' own byte at each address — and a row whose
poisoned measurement is refused or whose costs move is NAMED. It shards over xdist by `chunk`. What it
does not hold is said in the module: the our-boot stretches (their ROM shore is a boot remembered
from before the guard is armed), a read whose byte changes nothing, a by-hand single step.

**Inside the 4 KB case band, a battery that needs several buffers at once CLAIMS a band**, through
`test/staging.py`'s `band(offset, size, owner)` — which refuses an overlap with every band already
claimed, whoever claimed it, and answers the address. Six modules claim one and the 4 KB is now full,
so a new one takes its span out of a declared tenant instead (the 8.3 name battery's is
`gemdos_fs.NAMES_AT`, inside the RAM disk's). The registry replaced a hand-written assertion per
module against the ONE neighbour its author knew about: under that arrangement two batteries' bands
sat on top of each other with every assertion still passing.

**The disk itself is small enough to read whole in a failure message** — 512-byte sectors, two per
cluster, two sectors per FAT, two of root directory, 32 data clusters, 71 sectors in all — and both
FAT and root directory are two sectors DELIBERATELY: a region whose length is not a whole number of
clusters leaves pseudo-records inside its own cluster span that map onto the region above it, which
is legal (an OFD's length stops the ROM reaching them) and a needless trap for a case that spells a
record by hand. The root holds a subdirectory, a file inside one cluster, a file spanning three, an
empty file, a deleted entry and a volume label, and each file's body is a ramp keyed on the file, so
a read landing on the wrong cluster is a wrong BYTE rather than a plausible one.

**A case here does not poison.** `case.run`'s attribution pass pre-inverts every byte the oracle
wrote, and the oracle writes `savptr` itself on every `trap #13`; what stands in for it is staging —
every buffer starts full of `$a5` and every sector holds its own ramp, so a byte the reconstruction
did not write reads as something no arm of these routines produces. That is the
character-device group's rule (`test/gemdos_console.py`) applied one layer down.

## THE AES DOOR — Line-F calls, a machine inside the dispatcher, and what the gemstart, disp and forker ports need

GEM never calls itself by `jsr`: every AES call is a `$F000|off` word, a Line-F exception whose handler — a RAM copy
at `$cc0e` that gemstart Malloc'd — jumps through the ROM call table, and every Alcyon return a `$F001|m` word whose
handler restores the registers `m` names. The C calls by `jsr`, which leaves the same machine but for ONE word: the
handler rewrites its own `movem` mask (`$cc44`) on every masked return. `test/aes.py` is the door (the VDI's shape,
its field reader hoisted into `test/layouts.py`, its naming rule into `test/routines.py`, its row registry into
`case.Rows`): an Alcyon AES routine runs over its caller's frame DIRECTLY (the row Tier 3 prices) or THROUGH LINE-F
at a staged caller that makes the ROM's own call word (verified, unpriced), the mask word dropped by name either way
(`LINE_F_MASK_WINDOW`) — and at Tier 3 with its `undropped=` companion, the word staged at the value the run leaves.
The attribution pass RUNS on every AES case but those that opt out ONE BY ONE, each with the reason forcing it on
measured (a routine that reads back a link or a ledger pointer it stored — `LINKS_UNPOISONED` in the edit battery, the
staged-trap battery as a whole): a drop reaches the kit (`harness.differential`'s `dropped`), which leaves
it out of the plain compare before deciding to run the pass and then neither poisons nor compares it, so every other
byte keeps skipped-store detection — only the Tier 3 companion runs without it (`aes.COMPANION_UNPOISONED`: with
nothing dropped the pass would invert the mask word, which the C never writes). The other `dropped_windows` users
keep their own opt-outs for their own reasons — a poisoned pointer steers the run (`vdi_entry_linea`,
`vdi_workstation`, the GEMDOS door, the redirect) — while `test_vdi_entry` has always run poisoned while dropping
its Line-A stack window, which lies in the kit's stack band. Answer words are still staged stale, and every pointer
argument is also handed in with a top byte (`aes.BUS_TAG`) to hold its 24-bit `bus_dereference`. The snapshot is
inside disp's idle loop — `rlr` NULL, `indisp` 1 — so `aes.leaf_machine()` stages the shell's PD running over the
snapshot's guard, a lever inert for a routine that never reaches `dsptch` (one that does will stage both itself); trees
are staged by SHAPE (`aes.node`/`tree_pokes`, linked as ob_add links them) or read out of the AES's own relocated
resource (`aes.resource_tree`). A routine with two call words is entered by the one most of its callers use —
ob_offset's `$f208` (the desk's binding and three AES callers), not `$f154` (the object library's own three).

A core that calls OUT takes `run_function`'s `hook=`, built by its door's ONE builder: `aes.alcyon_object_hook` for a
routine handed in and called Alcyon-style (`staged_call.h`'s `call_alcyon_object`, everyobj's), and
`vdi_helpers.staged_gemdos_hook` for the recording `trap #1` (whose host twin bounds the ledger pointer it reads out of
the image before storing through it). A core with more than six C arguments (ob_sst, everyobj, inf_fldset) is priced
like any other: the kit enters OUR side with its stack pointer lowered by the bytes that do not fit its argument area
(`tools/recreate_kit/README.md`).

The AES's FILE calls (the shell's sh_find, the resource load) take GEMDOS two ways (`test/aes_shell.py`). Over REAL
GEMDOS on the STAGED RAM DISK: the ROM's glue traps into the ROM's GEMDOS and our C hands the same frame to the
reconstructed dispatcher, its handlers bound to the reconstructed leaves, the disk holding the ROM's own resources as
files — the GEMDOS door's three windows dropped (the trap entry's register save, GEMDOS's stack, deepened for the file
system's frames, and the termination record). And over a SCRIPTED trap: a staged handler that records every call's
function and frame and answers a script — for the answers no disk gives, and for Tier 3, where real GEMDOS's register
save would differ by nature. The handler finds a frame's size in a SIZE TABLE (`aes_shell.handler_stub`, band 6 slice
R8): a byte per function word below `TOLD_BOUND`, the offset of the block that records that many bytes and pads the
entry with zeros, reached by `move.b <d8>(pc,d0.w),d0` / `jmp <d8>(pc,d0.w)`; a function word at or past the bound
takes the widest block by `bcc.w`, as an untold one below it does. So every call pays the same dispatch whichever its
function — the handler's cycles are in both columns of every row recorded through it, and a chain of compares charged
each function by its place in the chain, and moved every row behind a function newly told; telling one now moves
none. Its host twin is reached through the reconstructed dispatcher, which RESOLVES a file handle
before Fread/Fseek; the scripted handle is staged open for it. sh_find's routine is `staged_call.h`'s
`call_alcyon_pointer` (one pushed longword), through the register-carrying hook like `call_alcyon_object`.

A third way, for a routine whose SEARCH must be priced, or whose GEMDOS calls come inside an interactive session:
GEMDOS REPLAYED (`test/aes_fslib.py`). The scripted trap answers what a case wrote down; the replay answers what THE
ROM's OWN GEMDOS answered. `replay_script` runs the ROM's routine over the staged disk into real GEMDOS, watched at the
`trap #1` handler; at each call the ROM's GEMDOS is called by a real `trap #1` over the memory as it stood there, and
its D0 — and for a search the 44 DTA bytes — become one script entry. `replayed(name, path)` is the machine with that
script staged behind a `trap #1` handler that answers it call by call and RECORDS every frame in a ledger, both tables
in the image, so the differential compares them (a call made with other arguments, or one call more, reds though
nothing the caller can see changed). A test holds the replayed run to the real disk's run wherever the caller can see
GEMDOS. Both the scripted trap and the replay are one machinery, `aes_shell.Table(pointer_at, entries, stride, what)`: a
table a longword in the image points into, `staged` at a run's start, `next` bounding the pointer the host twin reads
out of the candidate's image before it stores through it, `record` and `recorded` for a ledger. The two 68000 stubs
stay their batteries' own (a change to a shared stub would move every priced row over it); `REPLAY_CALLS` (128)
bounds a script, so a session making more GEMDOS calls than that is refused by name.

WHY TIER 3 CANNOT PRICE OVER REAL GEMDOS: the trap entry's register save holds the CALLER's registers, which differ
between the ROM's code and GCC's by nature — a priced row may leave nothing out of its image compare without a named,
vetted drop, and GEMDOS's three windows are too wide for one. Over a staged handler both shores trap into the same few
instructions at the same PC and the glue parks the ROM's own return sites on both, so the replay needed no drop of its
own. Real GEMDOS stays a Tier 1 surface: the event-free routines run over the staged disk on both shores, a session's
replayed run is held to the ROM's real-disk run of it wherever the routine can see GEMDOS, and the arms only real GEMDOS
makes (keys typed ahead, an exhausted arena) run in process on both shores.

The AES's GRAPHIC calls all cross ONE `trap #2`, gsx2's (`include/aes/gsx.h`'s `gsx_trap`, the bridge). On target it is
the machine's own trap: vector `$88` (GEM's selector switch), `SYSVAR_VDI_ENTRY` (the BIOS's VDI door), the ROM's VDI,
which restores D1-A6, so D0 is all a call changes. On the host both hops are CHECKED against the snapshot's — a case
that repoints either halts by name, never served by the wrong code — and the VDI's own C twin of its entry is called on
the block, its dispatcher leaving through `staged_call.h`'s bare hook, which `test/aes_gsx.py` binds per case to the
C cores of every VDI function the AES's graphics reach (`vdi_functions`): both shores run a VDI, so an AES case is a
second differential of the VDI as well, compared over the whole image, the screen included. The door's default machine
is the cursor HIDDEN the way the AES hides it (the snapshot run through the ROM's own gsx_moff and continued from);
`shown_machine` is the snapshot's own. The attribution pass is vacuous on gsx_moff's and gsx_mon's call arms (it
inverts the nest both read and write, steering the ROM onto the counter path), so their cases stage every word those
arms store to something else.

The bridge has a second, smaller half: the AES's one `$a000` (Line-A init), gsx_mfsave's, which hands it the Line-A
base to find the mouse form (`gsx.h`'s `gsx_linea_base`). On target it is the ROM's own word (`.short
M68K_LINE_A_INIT`), with A0 the answer and D0/D2/A1/A2 clobbered (the dispatcher saves D3-D7/A3-A5 round it). On the
host, vector `$28` is CHECKED against the ROM's Line-A dispatcher (`$fc9f0c`) — a moved vector halts by name — and the
VDI's own `linea_init` C twin answers A0, read by the `LINEA_INIT_*` order `vdi.h` declares (pinned to the VDI
battery's). It makes no `trap #2`, so it needs no VDI cores bound.

A machine a case starts from is DERIVED from a ROM run, never poked: `case.written_by(writes)` keeps only what the ROM's own
run wrote (the stack band out), as a delta to lay over another machine (`continued_from` builds on it) — the IBM font as the ROM's gsx_tblt caches it, the
whole screen's clip as gsx_sclip(gl_rscreen) leaves it (`test/aes_objdraw.py`). A poked cache can describe a state no path
reaches — gl_font 3 over the VDI's small face drew every label in the wrong font, and every differential over it still passed.
THE PRINCIPLE holds for the scheduler too: a running process, a parked one, a woken one are states the ROM's own scheduler
PRODUCES (an event delivered, disp's loop `$fe4dda` run until the woken process leaves its evnt_multi at `$fe6c5c`) — never
rlr / indisp / PD_STAT / the lists poked into place, and a case no derivation reaches within one oracle run is refused.

A STAGED APPLICATION (`test/aes_pdpipe.py`) is the ONE way the suite makes a third process, and a labelled class of
its own. What it is allowed to be: the ROM's own pstart run over a stub of EXACTLY three instructions — a push of one
immediate, ONE Line-F call of a routine `aes_pdpipe.ALLOWED_CALLS` names (each with its reason; a new one is added
there by the wave that needs it, and the WIDTH its one argument is pushed at), `jmp (SENTINEL).w`.
`staged_application(call, argument)` makes it; `vet_the_stub` holds the shape where it is made, and EVERY road that
runs the dispatcher into the stub — `started`, `called`, `at_aqueue_from_the_dispatcher`, a scenario's own watched
run (`aes_evasync`) — holds the bytes as they LIE in the machine where it is entered (`vet_the_application`: the
class's shape, the call the application names, the argument it names at that call's width; a stub poked afterwards
is refused). A QPB whose bytes would land on the stub's room — it lies directly behind the read buffer — is refused
where it is staged (`qpb_pokes`). The machine differs from its start exactly where pstart's own ledger stored.
`started` is the dispatcher's own loop entering the application; `called` is that same run carried on until
the application's one call has parked it — never a call re-entered from the harness. Where it may not be cited:
- it is TIER 1 ONLY — no row of `case.ROW_REGISTRIES` or `transcription.TRANSCRIPTIONS` may run over one
  (`test_aes_pdpipe` holds both registries);
- every case over one carries the label (`aes_pdpipe.STAGED_APPLICATION`) in its name;
- nothing learnt on one is quoted as what a REAL third process (an accessory) does — a STATUS row or a finding that
  stands on one says so.

ARGUMENT-CLASS MACHINES BY THE ROM'S OWN iasync — a sibling class, labelled like the staged application and stronger
than it. A machine no ROM caller leaves but every byte of which the ROM wrote: the ROM's own `iasync(code,
parameter)` run MORE THAN ONCE for the running process over a scheduler's machine (`aes_evlib.after_iasync` —
iasync does not block; ev_block's mwait does), and its own apret (`after_apret`). Two and three delays pending, two
waits of one process on the screen's lock, nine event bits held, two events come. Each says so in its scenario's
name ("the process queued itself (the ROM's iasync)"). Unlike a staged application's they MAY register Tier 3 rows:
no instruction the ROM does not run is staged. Reach for it before the staged application — three "unreachable"
arms of the waits (a delta list walked past two, a ninth event bit, a MOBLK over its own EVB) were each one or two
calls of the ROM's own iasync away.

THE `leaf_machine(onto=)` TRAP. `aes.leaf_machine` lays its lever OVER `onto`, not under it: AES_RLR := the shell's PD
and AES_INDISP := 1, whatever `onto` held. Never hand it an `aes_event` machine — one whose running process the
scheduler made (`aes_event.machine()`, `screen_manager_running`, a staged application's): it puts PD0 where another
process may run and sets a guard no running process has, a machine of neither kind. Such a machine is run as it is
(`aes.run_function`, the battery's own `run`).

A CASE THE ATTRIBUTION PASS STEERS SAYS WHAT STEERS IT, AND THE PASS IS NARROWED TO THAT — one spelling,
`aes.run_function(..., steered=<reason, or several>)`, used by the processes' and the lists' batteries alike. A
routine that computes a store's ADDRESS from a word it also stores (a UDA's saved stack pointer, the count getpd
indexes the PD table by, a pipe's index, a list's links) is steered by the pass's inverted word. A REASON
(`aes.steers(why, *spans)`; `aes_pdpipe.STEERS_THE_STACK` / `_PD_COUNT` / `_INDEX` / `_LISTS`, and `_QUEUE_POINTER` /
`_QPB` for the overlap cases whose run stores over what it was handed) names THE WORDS that steer, and it is held on
every run of the case: the pass is still made, with those words left as they are and every other byte the ROM's run
stored inverted — so a flag, a mask, an answer, a count the C did not store shows, and a reason that names the wrong
word, or too few, fails by name. A case names every reason its run meets, the first met first.
The other direction is a sweep run on demand: `AES_STEERED_FOR_NOTHING=1 pytest test/test_aes_pdpipe.py
test/test_aes_evasync.py` makes the pass once more per reason with THAT reason's words inverted too, and a reason the
case survives without is refused by name. Run it when a steered case is added or a routine under one changes (last:
2026-10-04, band 4 wave 0's gate fix — six labels corrected, 732 cases green under it; and 2026-10-06 over the
input's batteries, `test/test_aes_evinput.py test/test_aes_evfork.py`: 1,163 passed).
A REASON IS NAMED WHERE A WORD STEERS, NOT WHERE THE ROM STORES IT — the trap the input's first table fell into
(315 of 1,031 cases narrowed for nothing). Which reason steers which routine is MEASURED, each left out in turn
(`aes_evinput.STEERS`); a reason that steers some cases of a routine and not others (`STEERS_SOME`) is asked of each
case — the pass tried WITHOUT it first and the reason named only where that fails (`aes_event.run_core_steered`).
STEERING IS ASKED TO A FIXPOINT, ONCE PER TREE — one loop for every layer, `aes_event.steered_as_needed` (under
`run_layer_case` always, and `run_core_steered(fixpoint=True)`). A reason the pass fails without while another is
still named can be needless
once that other is dropped (measured: evnt_multi with a key typed and a press queued — the fork queue's counters), so
after a round that dropped a reason the reasons kept before its last drop are asked again, down to the kit's whole
pass where none is needed; a table that orders its reasons by hand to dodge this is refused in review. THE PLAIN PASS
IS MADE ONCE per case and handed to each trial (`aes.run_function(plain=)`: the ROM's run, the C's and the compare do
not depend on what is asked of the narrowed pass). WHICH REASONS A CASE NEEDS IS KEPT BY CONTENT (`@derived.kept`):
the trials are the dear part — a narrowed pass that FAILS runs the ROM, derailed, to its cap — and every worker that
meets the case, the guarded suite and the next run of the tree would find the same answer. It is the ONE kept answer
that runs the candidate: sound because the tree's key holds the candidate's library as loaded (a private library
switches the cache off), and because it decides no verdict — the run that returns is made every time with exactly
those reasons, and the `AES_STEERED_FOR_NOTHING` sweep asks each (last: 2026-10-07 over `test_aes_evmulti.py`,
`test_aes_evdisp.py`, `test_aes_evlib.py`, `test_aes_evinput.py`, `test_aes_evfork.py`: 1,938 passed). A `certain`
reason is a SPEED HINT (it spares a failing trial a case) and is held by that sweep like any other: `savptr` steers
nearly every call that polls — the sweep found the one case it does not, which opts out by name.

THE EVENT DOOR — the AES's C into the event layer and the scheduler (band 4), which C holds only as far as band 4 has
ported it (REBINDING THE DOOR, below, says how an entry leaves the door). Every C call of one of
their routines goes through ONE wrapper in `include/aes/evdoor.h`, keyed by the routine's ROM address (wave 0: ev_multi
`$fe6998` and ap_rdwr `$fe65c4`; wave 1: tak_flag `$fe4e5a`, unsync `$fe4eb8`, ev_block `$fe6874`, ct_chgown `$fe49ba`,
post_button `$fe52e2`, and ev_multi's two-rectangle shape; wave 2: ev_button `$fe68a4`, fm_button's wait for the rise —
one wrapper, one `ENTRIES` line, one census line each). EVERY ENTRY IS REBOUND (FLIP 3 was the last): the wrapper
calls the entry's C twin, on both builds, and no wrapper is the ROM's call any more — the header has no spelling for
one (the inline-asm `jsr` and the hook's SERVED answer are retired; a `jsr` of our build into the AES's text is
refused by name, `tier3.door_calls`). On the host the wrapper first packs the Alcyon frame big-endian and hands it to
`recreate_call_event_door`, which `test/aes_event.py` binds per case (into the lib the calling process loaded — a
child process binds its own): an ARRIVAL — every frame it is handed compared with the frame the ROM's own run hands
the same entry (MOBLKs and buffers read through their pointers). NOTHING OF THE ROM IS RUN AT AN ARRIVAL, and nothing
of the machine is checked there (WHAT BAND 4 WAVE 3 RETIRED, below: the nested run — the SHADOW — and the hop
checks). One thing differs by nature: the BIOS trap's register save under the keyboard poll (`$8de..$905`, the
CALLER's registers), dropped by name in Tier 1 while priced rows move `savptr` into the stack band. Tier 3 prices
such C on its own cycles as any (V) row, with three rules more — ARRIVALS (our run is WATCHED at the twins, the
kit's `RomBench.measure(watch=)`, and the ORIGINAL's at the ROM's entries: the same door calls, the same frames,
nothing taken off either side), TWO COUNTS and FOREIGN WINDOWS (each below) — and an AES cycle of ours is refused
wherever it is spent. (The mechanism was called (EV) while the door served the ROM's routines and took a window off
both sides for each call; the name went with the windows.)

REBINDING THE DOOR. An entry with a C twin is REBOUND: its wrapper keeps its signature and its callers, and calls
`aes_<entry>(image, …)` on both builds (tak_flag, `src/aes/evsync.c`, was the first). WHICH ENTRIES ARE REBOUND TODAY
IS NEVER LISTED HERE — ask the build: `aes_event.REBOUND` (the wrappers spelt through the macro, read off the
library: all eight) and `aes_event.PENDING` (a twin linked that no wrapper is spelt for: none). On target that call
is the whole wrapper. Off target it is an ARRIVAL first:
- THE HOOK'S ANSWER. The wrapper packs the Alcyon frame and asks `recreate_call_event_door`; the hook answers
  `EVDOOR_ARRIVED`: the frame is recorded for the frames-handed comparison and the interrupt due at that door call
  is laid — then the twin runs over the candidate's image and its answer is reported to a second hook,
  `recreate_event_door_returned`. A wrapper and a hook that disagree halt by name: a hook that knows no twin of the
  entry REFUSES the arrival, and an answer that is neither (what a callback that raised leaves) halts too.
- `REBOUND` IS DERIVED FROM THE WRAPPER'S SPELLING, never listed and never from "a twin exists". An entry is rebound
  when its `evdoor_<entry>` is spelt through `EVDOOR_REBOUND(entry, ENTRY, (parameters), packed frame,
  arguments...)` — or `EVDOOR_REBOUND_VOID` for an entry that answers nothing (`aes/evdoor.h`). That one spelling is
  the target wrapper (the twin's call), the host wrapper (frame packed → arrival → twin → return reported) and a
  MARKER in the host library (`evdoor_rebound_<entry>`, defined once in `src/aes/evdoor.c`). The macro BUILDS the
  twin's call itself, `aes_<entry>(image, arguments...)`, from the entry's name: a wrapper spelt rebound can call no
  other twin. `aes_event.rebound_in(lib)` reads the markers (a child reads its own library's), Tier 3 reads the blob
  (`tier3.rebound_entries(elf)`: a twin linked and no `jsr` into the ROM routine left), and
  `test_the_blob_s_rebound_and_pending_entries_are_the_host_s` holds the two equal on both blobs.
- A TWIN THAT MERELY EXISTS IS PENDING (`aes_event.PENDING` = `twins_in(lib)` − `REBOUND`): exported, defined with
  `EVDOOR_TWIN`, no wrapper spelt for it (the way the eight were staged: while one was pending, band 3's C still
  reached the ROM's routine through the door's served road, retired since). The event layer's own C reaches the twin
  by its core (an arrival of nothing: no hook is asked). A pending twin already owes what a rebound one owes — its leaf battery's priced rows, no wrapper
  reached from it — so the day it is flipped nothing is found out.
- HOW A FLIP IS MADE — ONE EDIT. (1) The twin, `EVDOOR_TWIN aes_<entry>(uint8_t *image, <one parameter per frame
  field>)` (`include/transcribed.h`: `noipa`, so GCC neither inlines it into a same-file caller nor clones it, and its
  first instruction stays the arrival point both watches stop at), and its leaf battery, land PENDING and are
  reviewed. (2) THE FLIP is the entry's wrapper re-spelt through the macro in `aes/evdoor.h` (and the include that
  declares the twin) — nothing else by hand: `REBOUND` and Tier 3's lists of door calls follow by derivation.
  (3) Rehearse it first on a private mirror of the tree (host library and both blobs built by the tree's own
  rules): the whole suite, every door-arriving row measured on its own, the table.
  (4) The flip's commit carries the table before and after, every moved row old → new, and STATUS's ratios
  re-quoted from its own `make bench` (`test_status` is red until they are) — BOTH COUNTS of a row whose two differ
  by more than 0.05 (TIER 3: … TWO COUNTS, below). (5) A flip's twin mutants are swept
  through the door batteries AND each twin's leaf battery alone; a host sweep through `amut/mutlib_plugin` switches
  the bench's second differential off, so the five `test_aes_event.py` tests OF that differential are deselected (they
  fail on the unmutated control).
- A TWIN IS CALLED, NEVER JUMPED TO. The ROM reaches an entry by a Line-F call word and gets control back. A target
  wrapper that were `return aes_x(...)` alone is, in a caller that returns the wrapper's answer (wind_update's
  `return evdoor_unsync(...)`), a tail `jmp` into the twin: the twin is entered holding its caller's CALLER's return
  address — the run's sentinel for a row entered at that caller — and the watch refuses it "not a door call". So the
  macro's call is followed by `EVDOOR_A_CALL_NOT_A_JUMP` (`include/transcribed.h`): a read of the function's own
  return address, its value dropped — no instruction, and NO WEIGHT in GCC's inline size estimate (an empty `asm`
  weighs one instruction: measured, it changed what GCC inlined in a committed object). A twin that returns another
  twin's core's answer spells the same statement after its call. Held on the blobs:
  `test_tier3.py::test_no_twin_is_jumped_to_on_either_blob` (every instruction naming a twin's first instruction is
  a `jsr`) and `::test_a_rebound_wrapper_in_return_position_is_a_call_of_its_twin`.
- WHAT BAND 4 WAVE 3 RETIRED OF THE DOOR, AND WHERE EACH GUARD LIVES NOW (step R; STATUS_ARCHIVE.md's wave log has the
  mutation table). (1) THE SHADOW — until the last flip had stood, every arrival also made the ROM routine's NESTED
  RUN over a copy of the image (`aes_event.nested_run`, capped by `NESTED_RUN_INSNS`), and the twin was held to it at
  its own call: its answer and image where it returned (`vet_the_shadow`), its image at the dispatcher's hook where
  it blocked (`vet_the_shadow_at_dsptch`), 5,473 nested runs a suite run. It was a flip's RED PROOF and a bisecting
  tool, never coverage (next bullet) — and with every flip made and every blocked call continued for real it held
  nothing that is not held elsewhere: a twin at its entry is its LEAF battery's (every arm, swept alone; where it blocks,
  `switches_where_the_rom_does` against the ROM at dsptch); a door user where it blocks is `blocked_then_woken`'s
  first half (the WHOLE image at dsptch, caller and twin both); what runs after is the wake's companion and the
  blob's second differential; and the frames every call is handed are compared at every door call. What went with
  it is WHERE a wrong twin is named: at its leaf case and at the door case's end, no longer at the call in between.
  MEASURED BEFORE IT WENT (50 wrong-twin mutants, strict, before and after): the same 49 killed, one equivalent;
  for 32 the old failures carried the shadow's words; and ONE mutant in fifty the door users' batteries killed by
  those words alone — ev_multi answering the second rectangle's event as the first's, which mn_do does not read.
  ITS SUCCESSORS COST NO RUN OF THE ROM — both shores stop where the shadow compared anyway, the candidate at the
  door's two hooks and the dispatcher's, the ROM's watched run at the address a door call comes back to and at
  dsptch:
  - THE ANSWERS HANDED BACK (`aes_event.vet_the_answers_handed_back`): the word each twin returns (the return
    hook is handed it) held to the ROM routine's D0 where the ROM's own watched run comes back from the same door
    call (`DoorStops.answers`), named by call and entry: "door call N, entry X: the twin answered A where the
    ROM's routine answers B". An entry that answers nothing a caller reads (post_button, unsync: `ENTRY_FRAMES`'
    column) is compared with nothing. It holds, too, the answers of calls that blocked and were woken, which the
    shadow — done at the first dispatch — never did.
  - THE IMAGE AT EACH RETURN, its third field (`aes_event.image_pages`): the RAM as each shore holds it where the
    call comes back, a digest a 16 KB page — "door call N, entry X: the twin left another image than the ROM's
    routine where it returns — in $lo..$hi". What a twin stored and a later call undoes shows there and at no end.
  - THE IMAGE AT EVERY DISPATCH of a door user's modelled run (`aes_event.vet_the_images_at_the_dispatcher`;
    `aes_switch.Scheduled.dispatches`, where the ROM's own process reaches dsptch): the FIRST block is what a case
    ending blocked compares byte for byte; this holds the second and every later one — "dispatch N: the image the
    C holds at the dispatcher is not the ROM's …". (A case ending blocked halts at its first dispatch: it has no
    second.)
  WHAT A PAGE LEAVES OUT, on both shores alike, is one list (`image_pages`), wider than a run's end needs because
  a stop in the middle cannot ask what the ROM's run stored: the stack band, the Line-F mask word, the keyboard
  poll's trap save and frame, every SR save word, and what a road names beside — under the model the caller's
  saved context and the dispatcher's stack ($9c5a..$9c9e and $899a..$8c1a for the shell: its own list, not the
  end compare's); over real GEMDOS its three windows. BOTH LISTS ARE PINNED BY NUMBER, the byte either side of
  each span held red. A QPB'S PLACE (an EVB's parameter whose whole longword is a stack-band address) is left
  out too, but MARKED, not blanked: the digest reads where one was left out, so a stack address on one shore
  against zero on the other is another page.
  WHICH ROADS: in process (`run_event`, and `aes_fslib.run_session` over real GEMDOS), every child `door_child`
  makes (below), and the model's child (`aes_switching.companion`). `door_child(..., door_calls=)` HAS NO DEFAULT:
  a road says WATCHED — the child's frames, answers and images are held there to the ROM's watched run of the
  call — or the `Calls` of a watched run its caller made (fs_input's spinning passes: the ROM's run watched to
  the refused pass, the child saying each call as it goes), or a `HeldElsewhere` with who holds them and why
  (`interrupted` holds them itself, after how the run ended; `run_guarded`'s guard, held by the differential
  that follows; a RED of the child's own binding). An image is taken on BOTH shores or on neither. NOT ON THESE
  ROADS, each said where it is: a case run THROUGH ITS CALLER'S LINE-F WORD takes no image (its two shores are
  staged apart: its direct sibling takes them); a child made by `aes_event.refusal` directly is a RED of the
  door's own machinery; a LEAF's modelled run (no door child) is asked no dispatch image — its dispatcher's hook
  is the C scheduler itself.
  STILL GIVEN UP AGAINST THE SHADOW: the BYTE a red is named by at a stop in the middle (a page is named; the
  end's compares still name bytes) — nothing else that was measured.
  (2) THE HOP CHECKS — the wrapper used to halt where vector `$2c` or the Line-F handler copy's table operand was
  moved. A wrapper is a C call of a C twin, as every other Alcyon call of the AES's C is (none of which ever
  checked the hop); a machine with the hop moved is refused where it shows — the ROM's own run never returns
  (`test_a_machine_whose_line_f_hop_is_moved_is_refused_on_the_rom_s_shore`). (3) `refused_where_the_rom_blocks` —
  a name no battery called any more; the at-dsptch compare it spelt is `interrupted` ending blocked, kept as
  `blocked_then_woken`'s first half. KEPT, each with its reason: `aes_switch.modelled` (Tier 1 of every row that
  switches), `switches_where_the_rom_does` (it bisects a blocking call), `scheduled` (the derivation), the
  dispatcher hook's default refusal, and `Blocked` as an outcome (a transient store made before the block and undone
  after the wake shows at dsptch and nowhere later). One `ENTRY_FRAMES` row per entry decides its frame, its inputs'
  reader and what it parks.
- A REBOUND TWIN IS HELD BY ITS LEAF BATTERY; THE DOOR CASES HOLD THE COMPOSITION. A door case reaches an entry only
  in the states its caller makes, and the shadow (retired, above) saw the same states — it changed where a red was
  NAMED, never what was covered (measured at the pilot: five real mutants of the twin that are not equivalent pass
  every door battery, shadow on or off, and the twin's own battery kills all five). So a flip needs the twin's own battery first: its own
  priced rows, entered at the entry itself, reaching every arm, over machines the ROM's scheduler makes —
  `test_tier3.py::test_every_twin_has_a_leaf_battery_s_rows` refuses a twin LINKED without them — rebound or pending:
  the battery is owed the day the twin lands, not at its flip — and "the door cases cover it" is no coverage argument.
  A leaf battery is COMPLETE when every arm, every list shape the scheduler can make (first / middle / last / only)
  and every piece of 68000 integer semantics (a width, a sign extension, a signed against an unsigned branch, a
  re-read after a call) is killed by a mutant in the battery's own sweep, run against the battery ALONE. What the
  door cases hold is what no leaf battery can: the callers still arrive with the same frames, at the same ordinals,
  taking the same deliveries.
- A TWIN CALLS ANOTHER ENTRY'S CORE, NEVER ITS DOOR WRAPPER. `evdoor_<entry>` is for callers OUTSIDE the event layer.
  The host's hook counts every wrapper call as an arrival; the ROM's watched run and our blob's count the outermost
  door call only (on target a rebound entry's wrapper IS the core's call). A twin going through a wrapper would shift
  every later ordinal — frames compared, deliveries laid, slices marked — on the host alone. Held by the build, a
  DERIVED test: `test_aes_event.py::test_no_twin_reaches_a_door_wrapper` builds THE HOST BUILD'S OWN CALL GRAPH —
  every source compiled as kit.mk compiles it (`$(CC) $(CFLAGS)`, as make expands them), each object's functions and
  what each one's instructions refer to (its relocations), closed across files — and holds every function a twin —
  rebound OR PENDING (`aes_event.twins_in`) — reaches free of the door's two hooks: a wrapper called by a helper in
  another file is seen too.
- ...AND AT RUN TIME: while a twin runs (its arrival made, its return not reported) every hook call — an arrival, or
  a call of an entry the ROM serves — is refused by name ("called through its wrapper INSIDE the twin of …"). HOW is
  the binding's: in a CHILD the hook answers REFUSED and the core halts with those words in its stderr; IN PROCESS a
  halt would be the worker's abort and every captured word lost, so the binding KEEPS the refusal, serves the call
  as the door would, and fails the case by those words when its pass closes.
- A TWIN THAT POLLS AND FORKS (ev_multi: chkkbd's three VDI calls and forker's `jsr (a0)` come before anything else)
  is run through `aes_event.run_layer_case(…, hook=aes_event.EVENT_LAYER_HOOKS)` and, where it blocks,
  `switches_where_the_rom_does(…, hook=…)`: the fork opens the hook itself. Its machines are a running process AND
  what the ROM's own interrupts queued while it was busy (`aes_evmulti.after(machine, interrupts…)`) — the path every
  caller that does not block takes: the interrupt's bytes are in the fork queue or the keyboard's ring when the call
  begins, and the C under the twin posts them. A frame whose last word lies ABOVE `case.STACK_BAND` (ev_multi's is 26
  bytes, the door's widest) is compared at dsptch over the machine WITH the frame staged.
- THE WAITS SATISFIED WHERE THEY ARE QUEUED are how a leaf battery runs a blocking routine's TAIL with no switch at
  all: the fast path refuses (the mouse is another process's) and the wait's own test does not ask (abutton, amouse) —
  acancel, the aprets and their order then run in C in one returning call. What that cannot reach is an answer another
  process or an interrupt posted; say which.
- A BLOCKING TWIN'S TAIL IS HELD BY WAKES THAT REALLY SWITCH (`aes_evmulti.WAKES`, `evlib.WAKES`; band 4 wave 3). A
  routine that waits has two halves: what it writes before dsptch (held AT DSPTCH) and what it does when the
  dispatcher runs it again. The second is A WAKE: the call and a SCHEDULE — what is delivered at which idle of the
  dispatcher the blocked call left by, as `aes_switch.scheduled` takes it — registered as a row that switches
  (`aes_switching.register`; below, "TIER 3: A ROW THAT SWITCHES"). The twin then runs its tail over what ITS OWN
  run made: through the host's scheduler at Tier 1 (`aes_switching.companion`, nothing dropped) and across the real
  switch on both blobs. (RETIRED by that wave: the hook that laid the ROM's memory at the resume under the C —
  `aes_evmulti.woken` / `rom_woken`, host only. No test binds `recreate_dispatch` to a memory-laying hook any more.)
  - BY AN INTERRUPT: the case's interrupts in ONE idle — one delivery, a tuple — the first idle and the only one.
  - A WAKE NEEDS ITS WRITER: a message wait is woken only by another process's appl_write (an interrupt never posts
    one), and the harness's `aes_pdpipe.sent` as the screen manager is no writer a returning run can use (its
    continuation is the run's sentinel). THE WRITER IS THE MENU CHAIN (`aes_evmulti.THE_MENU_CHAIN`,
    `through_the_menu`): the mouse onto a title wakes the snapshot's own screen manager, which drops the menu; the
    mouse onto an item; the press — its own appl_write (mn_do's selection, MN_SELECTED byte for byte) serves the
    parked wait through the QPB of the waiting call's frame. Three idles, and the screen manager's turns are a
    FOREIGN WINDOW. What a case adds comes WITH THE PRESS, in that idle.
  - TWO ROM FACTS EVERY SUCH CASE MEETS. A PRESS BRINGS THE TICKS OF ITS CLICK COUNT (`aes_event.PRESSING`; gl_dclick,
    11 on the snapshot's machine): a short timer runs out with the press, so "a message and a timer NOT run out" needs a
    timer longer than that. THE WOKEN LIST IS LAST IN, FIRST OUT, and a key THAT ARRIVES IN THE PRESS'S OWN IDLE is
    that idle's last fork: it wakes the desk AFTER the press woke the screen manager, the desk runs FIRST and answers
    the key alone — no message is written yet — unless something (the ticks) woke it before the press did. That is a
    fact of what arrives AT ONE IDLE, and no further (next). And the mouse is the WRITER's while its menu is down:
    the desk's rectangle waits are not posted in a writer's wake.
  - AT A POLL THAT IS NO IDLE (`aes_switch.scheduled(..., at_polls={poll: interrupt})`). idle polls the keyboard
    EVERY time round its loop — with a process woken or ready too — so an interrupt that arrives between two
    processes' turns is taken THERE. A key that arrives one poll after the press (its forks run, the screen manager
    woken and not yet moved to the ready list) wakes the desk BEHIND the manager: the manager writes first and the
    desk answers A KEY AND A MESSAGE IN ONE WAKE ($11) — a wake no delivery at an idle makes. A poll is named by its
    ordinal among the run's polls (idles among them), held on every shore like an idle (below), and its delivery is
    checked against the three words idle tests (`aes_switch.what_idle_tests`): where in its loop the dispatcher
    polled. ("No real run reaches $11" stood here, pinned by a passing test, until the wave's review: it was true
    of the idles the driver delivered at, and of nothing else. `docs/agent-playbook.md` has the lesson.)
  - WHAT NO RETURNING RUN WAKES IS A CLASS HELD BY A SWEEP (`aes_evlib.NOT_WOKEN`, `what_wakes`;
    `test_aes_evlib_woken.py`). A blocked arrival with no woken counterpart must say why — a rectangle no mouse can
    enter, a negative time, a pipe whose other end is the waiter, a lock whose holder a harness call parked — and
    the one delivery its entry names proves little: a hand-picked "tried" can be an event that could never have
    satisfied the wait (the screen manager's wait to ENTER a rectangle stood in that table, tried with a move OUT
    of it). So every member is swept with EVERY KIND OF INTERRUPT THERE IS (`EVERY_INTERRUPT`: a key, each button
    event, the ticks, the mouse into and out of every rectangle a scenario names, onto the bar), each alone at the
    dispatcher's first idle, on the ROM's own run: none may return in the caller. The sweep is held non-vacuous —
    over a wait of each kind an interrupt satisfies, exactly the members that bring its event wake it.
    AND WITH EVERY CHAIN (`EVERY_CHAIN`, band 4 wave 3's step S): one interrupt alone at the first idle answers
    nothing for a wake that takes SEVERAL — the sweep was blind to sixteen arrivals that registered rows do wake.
    A chain is what arrives at successive idles in order, and at a poll that is no idle: the menu chain (ending in
    a CLICK — a press held on an item makes ctlmgr spin in yields and the dispatcher never idles again:
    `evlib.SPINS`, shown once), ticks at four successive idles (a delay queued behind others runs out one an idle),
    each kind of event after an opener that changes whose the mouse and the screen are (the mouse onto the bar,
    off it), and a key, a click or the ticks at the poll between two processes' turns. A chain's answer is that of
    its shortest prefix that does not leave the machine idling. `what_wakes` is both halves
    (`woken_alone_by` | `woken_in_turn_by`); `the_sweep_wakes(scenario, nth)` is the first member found, and
    `test_the_sweep_wakes_every_arrival_a_registered_wake_is_known_to_wake` holds it over EVERY woken arrival of
    `WAKES` — a sweep must find every wake the battery already knows, or its silence over NOT_WOKEN says nothing.
    WHERE ONLY ANOTHER PROCESS COULD SATISFY THE WAIT (a pipe's other end, a lock's holder: nothing to "try") the
    stated reason is a FACT OF THE ROM-MADE MACHINE, read at every arrival (`evlib.ONLY_ANOTHER_PROCESS`: the pipe
    full and the caller's own with no reader waiting; empty with no writer waiting; the lock's holder PARKED — and
    WHAT THAT HOLDER WAITS FOR — or nobody), with a RED that each is false of a machine it does not describe. A
    reason left as a sentence is held by nothing.
    "NONE RETURNED IN THE CALLER" IS NOT "NONE WAKES IT" (gate 13): the sweep has FIVE answers (`evlib.swept`:
    RETURNS, NEVER, ANOTHER_PROCESS_RETURNS, NOT_TAKEN, SPINS) and only NEVER is evidence that a member does not
    wake the wait. A run that ends IN ANOTHER PROCESS ended before the waiter could be seen woken or not — over a
    lock held by a HARNESS-PARKED process (parked for a key) a single Return un-parks the holder, whose
    continuation is the sentinel: the waiter's TAIL IS NOT RUN, which is an unpinned tail, not an unwakeable wait.
    A chain NOT_TAKEN (the run makes no such poll) says nothing. So the battery pins EVERY answer of every member
    over every NOT_WOKEN arrival (`ENDS_IN_ANOTHER_PROCESS`, `NEVER_TAKEN`), says which scenarios are of that kind
    (`THE_HOLDER_IS_HARNESS_PARKED`), and the tail they leave unrun is run over a ROM-RUN holder
    (`THE_LOCK_THE_MENU_HOLDS`: the same call against the screen manager's menu, woken by the menu let go). When a
    harness call parks a process, its continuation is the harness's: give the scenario a real holder, or say
    "unpinned" — never "cannot be woken".
  - WHAT IS HELD: each wake's events stated in a table and held to the ROM's run (`test_aes_evmulti.WAKE_CAME`),
    the same call's case AT DSPTCH beside it, the answers, the cancel, the order of the aprets (the free list's
    head), and — on the blobs — GCC's frame across savestate / switchto. Plant a trap in each arm of a tail and
    count the reds before believing a coverage figure: a figure read off an instrumented build OLDER than the
    battery it describes is not this battery's.
  - SWEEP A TAIL ON A PRIVATE BUILD AGAINST THE WAKES ALONE, host and blob as TWO runs (a tail mutant the host kills
    and no blob row kills means the target's frame across the switch is unheld). ev_multi's expressions: host `-k
    "through_the_scheduler or woken_through or after_the_wake or tail_clears or leaves_the_sent_mark or
    key_typed_with or key_polled or two_processes_woken or press_brings or woken_in_one_idle or
    through_the_menu"`, blob `-k both_blobs`.
- A RUN ENTERED AT A DOOR ENTRY (a twin's own row, its leaf battery's watched cases) makes no door call of that
  entry: `DoorStops.entered_at(pc)` leaves the run's own first instruction out of the stops it starts with — the
  bench stops at a listed PC before executing it — and watches it again from the first stop on. The outermost entry
  reached inside is door call 0 on both shores. The same holds for every watched run of the ROM's: the interrupted
  derivation (an interrupt is asked for only at an ARRIVAL, `DoorStops.opens_a_call_at` — asked at the run's own
  entry, door call 0's was delivered twice), the replays (`delivering(delivered, entered_at)`), the marked runs (a
  session's slices) and Tier 3's original of an interrupted row. So a wait entered at its entry can be taken through
  an interrupt at its ev_block and priced.
- THE EVENT LAYER'S OWN C AT DSPTCH: `aes_event.switches_where_the_rom_does(name, arguments, pokes, switches=BLOCKS
  or YIELDS, dropped=…)` — the core in a fork halts at the dispatcher's hook, as a call that blocks / yields, and its
  image there is the ROM's own run's at dsptch (`rom_at_dsptch`), outside the stack band, the mask word, the trap
  save, the SR save words the ROM's run stored and the case's own named drops (each required to be bytes that run
  wrote). This is how every blocking arm of a wait is verified UP TO THE SWITCH — it bisects: it says which half of
  a blocking call differs. What runs after it is the wake's (below; "TIER 3: A ROW THAT SWITCHES").
- THE DISPATCH HOOK REFUSES. A twin that reaches dsptch calls `aes_dsptch` (`aes/switch.h`): off target that is
  `recreate_dispatch`, asked before any guard, whose binding in every case and every child refuses by name — "the
  call would block" or "would yield", told apart by the running process's PD_STAT as disp tells them — and prints the
  frames handed so far. A run that blocks inside a rebound entry is compared where its twin stops, AT dsptch.
- ...UNLESS A CASE SWITCHES THE MODEL ON (`test/aes_switch.py`) — THE DEFAULT IS STILL TO REFUSE.
  `aes_switch.scheduling(reference, foreign=)` binds, for its own runs alone, `recreate_dispatch` to the C scheduler
  `aes_disp` (`src/aes/evdisp.c`, host only: disp's own loop), `recreate_poll` and `recreate_idle` to the case's
  deliveries (every poll of idle is told to the first — it counts them and lays what is due at one that is no idle;
  the second is asked where the machine waits) and `recreate_process` to a nested run of the ROM. No other case of the suite is touched by it.
  - THE ROM'S SIDE is `aes_switch.scheduled(entry, frame, machine, {idle: interrupt})`: ONE run through the ROM's own
    dispatcher. An IDLE is idle's poll reached with nothing ready, nothing woken and nothing queued
    (`AES_ROM_IDLE_LOOP`) — where the machine waits for an interrupt — numbered as the run makes them; a delivery is
    taken there exactly as `interrupted` takes one at a door call. EVERY arrival at that place is a POLL, numbered
    too: `at_polls` names one that is no idle (above), and one named at a poll that IS an idle, or that the run
    never makes, is refused by name. An idle with nothing due is passed; a second in a
    row after the last delivery ends the run. A run that reaches its return in ANOTHER process is refused.
  - THE C'S SIDE is `aes_switch.modelled(symbol, typed, machine, reference, foreign=)`, in a fork: the process the
    scheduler comes back to is the caller → the C's call RETURNS; the idle hook lays the reference's deliveries at the
    same ordinals (and refuses an idle the ROM's run did not make: "the call would block"); a FOREIGN process is the
    ROM's own code from switchto until the ROM's disp is about to enter the caller again. ONE READING of a run's three
    stops (`dispatcher_stop`), whoever drives the run.
  - COMPARED (`held_to_the_scheduled_run`): the return, the idle count, the answer, the whole image — outside the
    caller's saved context, the dispatcher's stack, `$8994` and the event layer's own drops, each only where the ROM's
    run stored it. (That is the HOST's model, which stores no SR. At Tier 3 the dispatcher's save word `$8994` is
    COMPARED, both bytes — all of it but the X flag on a row that declares it: `aes_switching.THE_X_FLAG_ALONE`.)
  - WHAT MAY NOT BE A FOREIGN PROCESS: one parked by a harness call (`aes_event.parked`) — its continuation is the
    run's sentinel. The snapshot's own screen manager is real. A scheduled run that idles for ever after its
    deliveries is not kept.
  - A HOOK CALLED WHILE NO PASS IS OPEN FAILS ITS TEST AT TEARDOWN (band 5 wave 1). Such a call is no case's: it is
    answered 0 and written to `refused` — which the NEXT case's `staged()` clears unread, so a candidate that called
    through a door its case never bound (a switch that handed sh_find a routine it must not have) passed. Every
    such call is now also kept in `address_hook.OUTSIDE_A_PASS` by the pointer's symbol and its key, and an autouse
    fixture (`conftest.py`) fails the test that made it, by name; a test of the mechanism itself names itself in
    its module's `CALLS_OUTSIDE_A_PASS_ON_PURPOSE`. The cure in a battery is to BIND the door, with an empty table
    where the routine must call nothing (`aes.alcyon_object_hook({})`: refused by name, inside the pass). WHO
    READS THE RECORD: pytest's own process alone (`address_hook.read_by_this_process`, declared by `conftest.py`)
    — at a test's teardown, and at its SETUP, where a record already there was made before the test (at import
    or collection, in a module's or the session's fixture) and is that test's error, never cleared unread. IN
    EVERY OTHER PROCESS — a fork left serving the hook (the guard's fork made at the call, a model's), a fresh
    interpreter (a door user's child) — nobody would read it, so the call ENDS THE PROCESS AT ONCE, by name on
    its stderr with a status of its own (`OUTSIDE_A_PASS_STATUS`), which each child road's parent already reads
    as its case's failure; a fork that serves no hook (the zygote's, `core_in_a_fork`'s without one) never
    reaches the recorder — every hook is a refuser there (`FORK_REACHED_A_HOOK`). At once, not at the child's
    exit: a child has many exits (a halt at the dispatcher's hook, an abort, a refuser's `_exit`).
  - WHAT A HOOK RAISES IS ITS CASE'S OUTCOME, WHATEVER IT IS. ctypes prints and DROPS what a callback raises.
    `AddressHook._dispatch` (`test/address_hook.py`) records it and answers a refused call; `staged()` then gives
    the case its outcome (`as_the_case_s_outcome`): a FAILURE carrying the exception's TYPE, words and traceback,
    chained to it (a bare `assert`, a KeyError, a `pytest.fail` — a `BaseException` that is no `Exception` — each
    read as what it was, not as "raised: " with nothing after the colon); `pytest.skip` is a SKIP; and a
    KeyboardInterrupt or a SystemExit — which could not cross the callback — IS RAISED AGAIN, ITSELF, as the binding
    closes, whatever the run then failed by: the session stops as it was asked to. The door's seam keeps an effect's
    words when the run fails too, whatever it raised (`event_hook`). ONE MECHANISM, whoever binds the pointer
    (`address_hook.answered_or_recorded`, `raise_what_stops_the_session`, `as_the_case_s_outcome`): the scheduler's
    hooks (`aes_switch.Scheduling`) answer REFUSED through it, say the raise by name on stderr (a fork's only
    voice) and give it the same outcome as their binding closes. A hook written outside it owes the same — THE DOOR
    CHILD'S DISPATCHER HOOK UNDER THE MODEL DID NOT (the read of the host slots raising at a dispatch was printed
    by ctypes and dropped: the twin ran on and the child exited 0): what that child's own Python raises at the
    dispatcher now ends it by name with the harness's own
    status (`FORK_RAISED`), and a door user's modelled run says how many times its process was parked
    (`Modelled.parked`): an audit that read nothing is no audit passed.
  - ITS LEAF HOOKS (`aes_switch.IDLE_HOOKS`) ARE THE WORKER'S FORKS, not the zygote's: a named hook must live in a
    module the zygote holds (below), and it holds no battery's helper.
- SR SAVE WORDS, AND THE LEDGER RULE. The words a bracket parks (`sr_mask_saving` / `sr_restore_from`, `aes_spl7_save`
  / `aes_spl_restore`: nothing stored off target, the ROM's two instructions on it) are each a NAMED drop out of ONE
  table, `aes_event.SR_DROPS` `{save word: why}` (psetup's `$8998`, spl7's `$8996`); `sr_drops(*words)` makes a
  case's `dropped_windows`. A WORD IS DROPPED ONLY WHERE THE ROM'S RUN STORED IT, at every place two shores are
  compared, by one rule (`aes_event.not_compared_where_the_rom_stored`: the ROM's memory as compared against what
  its run started with) — no SR byte is left out unconditionally, so no battery lists which routines reach a
  bracket, and a C that writes a save word the ROM's run left alone is red. AT TIER 3 THE DROP IS SYMMETRIC: a row
  that drops a save word is held to OUR run's ledger having stored it too (`tier3.vet_what_our_run_stored`, the
  rule's ONE home — `measure` holds that it RAN, on every measuring path; a transcription row reads no drop)
  — a build whose mask bracket was lost would otherwise hide behind the drop; it is what pins a bracket's PRESENCE
  on target, which no host battery can (the host stores no SR). The dispatcher's own (`$8994`) is stored after
  dsptch, where no host core goes but the model's: it is STAGED at the value the ROM's run leaves and, at Tier 3,
  COMPARED on every row that switches — savestate and switchto are the ROM's instructions in both builds — whole,
  but for its X FLAG (`$10` of `$8995`) on the rows that DECLARE it (two today: band 5 wave 1). A door user
  drops an SR word where the ROM's run stored it (`DOOR_RUN_DROPS`) and an interrupted row settles it, both by
  derivation — no row names such a drop by hand. (Unexercised: no door row's ROM run stores one, measured before
  and after flip 3.)
- A DROP IS SYMMETRIC, WHATEVER ITS KIND: every dropped byte but the Line-F mask word is one OUR run stored too
  (`tier3.drops_held_to_our_run`; measured over 688 dropping rows: every other kind is stored by our run) — an SR save
  word, the dispatcher's stack, a saved context's D1/D2. A build that lost the store cannot hide behind the drop. And
  "a dropped row has a companion that drops nothing" admits exactly the VETTED by-nature longwords: a freed EVB's QPB
  address (below) and a relocated code pointer.
- A CODE ADDRESS IN COMPARED RAM IS RELOCATED, NEVER DROPPED (`bench/tier3.py`: `RomBench._call`, `fork_relocation`).
  Three places hold one: THE FORK QUEUE's 32 code slots (`aes_event.FORK_CODE_SLOTS`, defined once) — a fork
  function's address is the ROM's in the ROM and `aes_<fn>_fork`'s entry in our build; THE RECORDS OF A RECORDING
  (appl_trecord's buffer, back from the cursor while a record's code is a fork function's: forker's recorder copies an
  entry code and all and merges ticks by comparing code addresses); and THE SIX LONGWORDS THAT CAN HOLD A GLUE'S
  ADDRESS (`aes_event.GLUE_CODE_SLOTS`: the VDI's two vectors, the AES's contrl[7..8] and [9..10], its two save
  longwords). ONE REGISTRY DECLARES THEM, beside the slots (`aes_event.CODE_RELOCATIONS`: what, the slots, our entry
  for each ROM routine, mapped at a run's entry or at its exit alone), and ONE READING serves every site that maps a
  code address (`tier3.code_relocations`: a run's entry and exit, a delivery, a slice's mark) — no table fetched from
  a battery by its name with a silent default. AN ENTRY DECLARED BESIDE THE TUPLE IS NAMED
  (`aes_event.DECLARED_NOT_YET_MAPPED_AT_TIER3`: what, why, the slice that owes its site): every `RelocatedCode` is in
  the tuple or in that list, and NO TIER 3 ROW MAY RUN BEHIND A DOOR while a door declaration is in it
  (`test_no_tier_3_row_runs_on_a_door_machine_while_a_door_declaration_is_not_yet_mapped`, over the rows' machines,
  its teeth each part of the door put back in turn; `test_who_asks_for_a_door_machine_is_a_list`, over the
  sources). IT WAS EMPTY FROM FLIP 4 TO WAVE 3 (below): THE SCREEN MANAGER'S ENTRY (`SCREEN_MANAGER_ENTRY`: the PD's p_ldaddr
  and the PC of the frame psetup lays at the top of the process's stack) is the registry's fourth relocation, mapped
  at a run's entry and exit for every run of a build that links `aes_rom_ctlmgr` (`tier3.screen_manager_relocation`)
  — ictlmgr's own row stores it through pstart at both slots and is compared exactly, nothing dropped.
  SINCE THE NARROW DOOR FLIP (band 5 wave 3, slice F) THE TUPLE HOLDS THE TRAP DOOR'S THREE (`THE_TRAP_DOOR`):
  `GEM_TRAP_VECTOR` (`$88` -> `aes_rom_trap2`), `CRITICAL_ERROR_VECTOR` (`$404` -> `aes_rom_crit_err`; one entry
  with slice G's exit-only handler, whose slots — the vector and a recording `trap #13`'s ledger — it keeps) and
  `PROGRAM_ENTRY` (gotopgm -> `aes_rom_gotopgm`; its slots are WALKED from the machine a site is asked about:
  `SLOTS_WALKED_FROM_THE_MACHINE`, `tier3.slots_of`). ALL THREE ARE MAPPED WHERE A RUN ENDS — AND `$88`, SINCE THE
  FULL FLIP (band 5 wave 4, slice F), AT A RUN'S ENTRY TOO: the narrow flip left a row's machine holding what it came
  with (the ROM's handlers on every machine the ROM made, the build's on a door machine); the full one enters every
  Tier 3 run over a machine whose `$88` holds the ROM's handler behind the build's own `trap #2` handler, and leaves
  `$404` and the
  programs' frames what the machine came with. What our run leaves of its own entries is given the ROM's names before any compare,
  and a ROM address our run stored where the machine did not come with one is refused by name — PER SLOT for these
  three (`tier3.what_came_with`: the ROM's gotopgm an earlier program's unpopped frame came with excuses THAT frame
  and no other; a vector of the VDI's, which a run may displace and restore, still travels within its relocation).
  WHAT NO VALUE CAN SHOW: a build that stored the ROM's address back into a slot that came with it (the ROM's retake
  over a ROM-made machine's `$88`) — held by the rows whose machine comes with another value, and by the byte pin. EACH IS PROVED A
  MAPPING BY ROWS WHOSE OWN RUN STORES IT (`MAPPING_PROVED_BY`): install_trap2's and retake's `.S` rows for `$88`
  (their operand is the build's symbol), retake's and takeerr's for `$404`, sndcli's for the frame its pstart lays —
  un-mapped, each reds in that longword (`test_aes_gemdosif_transcription.py`, `test_aes_loader.py`). AND THREE
  MORE SINCE BAND 5 WAVE 4's SLICE B (`STORED_BY_GEM_ENTRY`: what the build's own gem_entry stores by value — justretf's
  slot `$947a`, the tick glue's `$947e` / `USER_TIM` / contrl / `$948a`, the desk's trampoline slot `$8c32` and its
  walked USERBLKs), mapped where a run ends too and proved by gem_main's stretches on the our-boot machine
  (`test_aes_ourboot.py`); NONE IS PENDING (`DECLARED_NOT_YET_MAPPED_AT_TIER3` is empty). `ROM_TEXT_OF` is the ROM
  text each stands for. THE FULL FLIP MADE `$88` AN ENTRY MAPPING FOR EVERY ROW (three of the ten declarations
  are: the fork queue's codes, the screen manager's entry, the GEM trap's vector) — `tier3.our_gem_trap` keys our
  marks on that longword as the registry maps it at entry, so a slice's end named by the GEM trap is marked at the
  ROM's handler on the ROM's shore and at the blob's on ours with no line changed — and put the other four
  (gem_entry's three and the two glues) in THE DOOR a takeover maps, exit-only still on a snapshot row.
  The queue and the recording are mapped ROM → ours as a machine or an
  interrupt's delivery is laid into our blob and back before the kit compares; THE GLUE IS MAPPED AT EXIT ONLY — a
  row's machine holds the ROM's glue in the vectors, and a vex call hands what it DISPLACED to wherever its caller's
  contrl lies (a displaced value travels: mapped at entry, vex_butv's row differs at its caller's own contrl).
  THE ROUTINE THAT DRAWS NOTHING IS OF THIS KIND TOO (justretf; `aes_event.HANDED_ENTRY_SYMBOLS`, band 4 wave 3's
  step T): a playback hands it to the VDI twice (ap_tplay's vex_curv and vex_motv) and gets it back, displaced, in
  contrl[9..10] where appl_tplay returns — the ROM's `$fed424` there on the ROM's shore, `aes_rom_justretf` on a
  blob, red in exactly that longword without the mapping. It is in the registry's entry (`GLUE_CODES.symbols`),
  NOT in `GLUE_ENTRY_SYMBOLS`, which stays the two glues the dispatcher's and the interrupts' batteries hold it to.
  Nothing is dropped, the compare is exact, and a build that queued or installed ANOTHER function's entry maps back
  to the wrong ROM address and differs. AND A RELOCATION THE BUILD LEFT UN-APPLIED IS REFUSED BY NAME
  (`tier3.vet_no_slot_names_the_rom`): the back-map rewrites only OUR entries, so a slot our run stored THE ROM'S OWN
  address in (the host arm of `fork_bchange()` compiled into the blob) equalled the ROM's memory and passed — 26 of
  26 rows green, a queue our forker would `jsr` into the ROM from. After our run no slot of the registry holds a ROM
  address of it unless the run CAME WITH it: an argument the call was handed (forkq's code, gsx_setmb's routines)
  or, for the glue, what its slots held at entry. (What that leaves — an installer storing the ROM's glue over a
  machine that already holds it — is held off the vectors: `test_aes_irq.py`.) Off for a routine whose run still reaches the ROM's own forker (a
  `jsr` into the ROM's ev_multi), which must find the ROM's addresses. THE HOST STORES THE ROM'S ADDRESSES
  (`ALCYON_ROUTINE(rom, ours)`: Tier 1 stays exact); the target its own.
- ONE SETTLING, ONE REGISTRAR. `aes_event.settled_in_windows(machine, writes, staged, dropped=None)` is the one
  spelling of "a priced row's bytes that differ by nature": every byte of the windows `staged` that the ROM's run
  STORED is staged at the value the run leaves (the row's companion then compares it with nothing dropped), and the
  windows `dropped` — those staged, unless a row drops fewer — are cut to the bytes the run stored: the row's named
  Tier 3 drops. `settled_where_stored` is its case for WORDS (the mask word, an SR save word); `settled(name,
  arguments, machine, polls=)` makes the ROM run and settles every word that differs by nature, `savptr` moved into
  the stack band where the run takes the BIOS trap; a switching row settles WINDOWS (the caller's saved context, the
  dispatcher's stack) and drops fewer than it stages (the SR save words are staged and compared: our build stores them
  as the ROM does). `aes_event.register_row` is the one registrar of a leaf row of the event layer: the waits'
  (`aes_evlib.register`), the input's (`aes_evinput.register`, which tells it the two routines that POLL), the
  processes-and-pipes' (`aes_pdpipe.register`) and ev_multi's own (`aes_evmulti.register`) all end on it — and a DOOR
  USER's row (`aes_event.register`) is settled by the same spelling (`settled_where_stored` over every word that
  differs by nature). WHAT A ROW SETTLES BEYOND THE TWO WORDS EVERY LAYER HAS IS PINNED, a census per layer
  (`test_aes_event.BY_NATURE_CENSUS`, held to an independent spelling of the settling; the door users'
  `test_tier3.DOOR_USERS_CENSUS`, read off the registry — none today): a row newly under a bracket, a trap or a QPB
  reds until it is written in. A WORD IS SETTLED WHOLE OR REFUSED: a run that stored
  one byte of a word that differs by nature did something its drop's reason does not name (`settled_where_stored`
  refuses it by name — a finding to rule on, never staged and dropped in silence). Held:
  `test_every_row_a_layer_registers_is_staged_and_dropped_as_the_rom_s_own_run_says` — against AN INDEPENDENT
  SPELLING (the oracle's own run of each row, not the kept derivation the registrar reads: a registry compared with
  the function its registrar calls holds "no layer bypasses it" and nothing of what it stages) and against THE
  CENSUS (`BY_NATURE_CENSUS`): the registrar settles whatever a row's ROM run stores, with no ruling, so the rows
  that use a WIDER kind — psetup's or the dispatcher's bracket, a QPB's address, `savptr` moved by the run alone —
  are pinned by routine and a new one reds until it is written in with its reason. (The door users' rows and
  ev_multi's own are not in it yet.) A layer that writes a settling of its own is refused in review — five had
  grown.
- ONE LONGWORD A PARKED PIPE WAIT DIFFERS IN BY NATURE — THE PARKED QPB, FOUND ON THE MACHINE. aqueue keeps a pipe
  wait's QPB by its ADDRESS in the EVB it queues, and that QPB lies in its caller's stack on each shore: ap_rdwr's is
  its own argument frame, ev_multi's a local of its own frame (the twins': a host slot per process, below). WHO PARKS
  ONE IS READ OFF THE MACHINE, no routine named (`aes_event.parked_qpbs`): every EVB of the running process queued on
  a pipe's end whose parameter is a stack address — not "the newest EVB": a blocked ev_multi's pipe wait is followed
  by its timer's. Where the wait PARKS that EVB_PARM is dropped BY NAME and VETTED pairwise (`parked_where_blocked` /
  `parked_qpb_drop`): the same EVBs on both shores, each shore's longword an address in ITS stack band naming the same
  eight bytes (process, count, buffer) — and, off target, OUR address must be THE host slot of the entry's own role
  and the running process (`our_qpb_slots`: a twin that parked another process's slot, or another routine's, is
  refused). AND AT A RETURN: a wait cancelled or answered is freed AS IT IS, the frame's address still in EVB_PARM —
  the same by-nature longword in a FREE EVB, found by the ROM run's ledger (`qpb_addresses_kept`: an EVB_PARM the run
  STORED whose value is a stack-band address), dropped and vetted the same way. A wait the MACHINE came with holds one
  address on both shores and is COMPARED (its bytes are not vetted there: a staged machine carries no stack band).
  Used by the leaf batteries, a door user blocked inside a rebound entry (held too to what the entry's row says it
  parks, `Entry.parks`), and `register_row`. Never a window.
- A HOST SLOT PER PROCESS. A frame local that stays live while its process is BLOCKED — its routine reached the
  dispatcher with the local's address parked in a record another process reads — is live in two processes at once:
  ap_rdwr's QPB, which a parked pipe wait's EVB points into until the other end serves it through that address. In
  the ROM each is on its own process's stack. Off target such a role is `HOST_PROCESSES` frames
  (`host_slot_claim_for(ROLE, local, process)` / `host_slot_release_for`, `include/host_slot.h`), the RUNNING
  process's id choosing one: an address the IMAGE decides, the same in whichever host run laid the frame (a "next
  free slot" would collide across runs — a parked frame is laid in one run and read in another). On target the
  macro is the local's own address and `process` is not evaluated. ev_multi's QPB is a second such role
  (`HOST_SLOT_AES_EV_MULTI_QPB`), claimed on its blocking arm only and given back at the return (held by a test
  that makes two calls in one fork). THE SCREEN MANAGER'S HANDLERS' OWN FRAMES ARE THREE MORE, per process from the
  day they landed (band 5 wave 1): the rectangle a window's drag is held by and the two words it answers into
  (`HOST_SLOT_AES_HCTL_WINDOW_DRAG_RECT` / `_DRAG_ANSWERS`), and mn_do's two answers under hctl_rect
  (`HOST_SLOT_AES_HCTL_RECT_CHOICE`) — COMPACTED, not the ROM's frame: no gap of the band holds nine frames of
  hctl_window's 36 bytes, so what is read before any wait (the window's rectangle, the elevator's corner) has plain
  slots given back at once. Every OTHER slot a routine holds across a wait owes this shape the moment two C
  processes can be inside one routine — band 5. Wave 3's AUDIT names them
  (`test_aes_event.SLOTS_HELD_WHERE_PARKED`): one frame for every process today, and sound, since a process other
  than the caller is the ROM's own code on the host.
- TIER 3: THE ARRIVALS RULE. Both runs still arrive at a rebound entry — the same ordinal, delivery, slice mark and
  frame — but it opens NO window: the ROM routine's cycles stay the ROM's own, the twin's are ours, and the table's
  sub-line counts "N call(s) of a rebound entry in the own cycles". A twin that runs an AES ROM cycle is refused by
  name (rebind the entry it called first). So a flip MOVES every row that reaches the entry: save the table before
  and after, list every moved row, and hold that no other moved. A row stops opening a window by derivation when
  its function's last `jsr` into the AES text is gone (none is left: every entry is rebound). NO WINDOW OPENS AT A REBOUND ENTRY ON EITHER SHORE, however it
  is reached: the ROM's watch reads the rebound set off the build, not off the static call graph (which holds no
  edge through a queued fork function's code — the ROM's bchange reaching post_button under the ROM's forker).
- TIER 3: A ROW THAT CALLS A REBOUND ENTRY IS HELD ON TWO COUNTS. With no window, the row is a differential of the
  whole call and the CALLER's body could hide in the entry's cost (gr_stilldn is 340 cycles of its own round an
  ev_multi of 5,374). So every such row — and every uncovered stretch of a session — is held ≤ the bar twice, both by
  derivation: **own**, the ratio column (every own cycle of ours against the ROM's, the rebound entries' calls in
  both), and **the caller's own**, each shore's own cycles NET of what the rebound entries' calls cost it (the twins'
  blob cycles on ours, the ROM routines' AES-span cycles on the original's: `DoorWindows.own_inside`). HOW TO READ A
  ROW THAT SHOWS BOTH — the line under it: "whole run: W — own A cycles against the ROM's B …; the OS both run X
  against X, N call(s) of a rebound entry in the own cycles — the caller's own, net of them: C against D, R.RR, and T
  in thunks: G with them". W is everything, the OS included; A / B is the ratio column; C / D = R.RR is the second
  count; G counts the thunks back. A second count ABOVE the first says the caller's body is the dearer part and the
  twin the cheaper (bchange's press on the bar: 0.87 and 1.01); BELOW it, the reverse.
  THE SECOND COUNT HAS A LINE OF ITS OWN, AND ITS OWN THUNKS: `TWO COUNTS: 0.45 / 0.37 (812 against 2216) — own / the
  caller's own, net of N call(s) of a rebound entry; T of the row's G thunk cycles are the caller's own: R.RR with
  them`. Which side of a call a thunk ran on is MEASURED, call by call (`DoorWindows.glue_inside`): a thunk inside
  a rebound entry's call is the ENTRY's (its twin's road to a transcribed core), every other one the caller's, and
  counted back onto the caller's count — over the bar with them and under it without, the row is `glue` on the
  second count as a (V) row is on its first. A PINNED row that calls a rebound entry is pinned on both
  (`tier3.CALLER_PINS`: DRIFTED on either, and with no second pin at all). STATUS QUOTES THE PAIR IN THE LINE'S OWN
  FORM — `0.45 / 0.37 (812 against 2216)` — wherever the two differ by more than 0.05, and `test_status.py` PINS
  IT BOTH WAYS: every pair the ledger quotes is one the table printed for that address, every pair that differs is
  quoted, and the section's "N rows carry both; they differ … in M" is the table's count. Never typed by hand: re-quote
  from `make bench`. The ratio cells of the rows are the first count's. The RED:
  `test_a_delayed_body_through_the_door_reds_its_row…` asserts WHICH count catches a body made dearer, and
  `test_a_row_round_a_rebound_entry_is_held_on_both_counts` reds each count alone.
- TIER 3: THE GENERAL GUARD — NO ROW'S RUN OF OURS SPENDS A CYCLE IN THE AES'S ROM OUTSIDE ITS DECLARED WINDOWS
  (`tier3.vet_our_run_kept_out_of_the_aes`, in `measure`: `RomBench._call` profiles every row's own run). It is what
  (V) held for `net` rows alone: a plain C row could run the AES's ROM through a CODE POINTER IN DATA — forker over a
  ROM-made queue with the relocation off spent 61,120 cycles there and was "equal" at 1.00 — and be priced. Sliced
  rows are not asked (a slice is cut from a whole run that the ARRIVALS rule holds call by call); a case that hands `measure` the
  KIT's own bench is not this guard's. TO DECLARE AN ENTERED-BY-THE-MACHINE'S-POINTER EXCEPTION — a row whose run must
  enter ROM text because the MACHINE holds the ROM's address and the row cannot relocate it (a transcription row is
  held to the whole register file) — add it to `tier3.ENTERED_BY_THE_MACHINE_S_POINTER` with the EXACT cycles it
  spends there and the reason: the guard holds it to that number, not to "some". ONE stands: drawrat's bare-`rts` `.S`
  row, 16 cycles in the ROM's justretf (the snapshot's `$947a`). Prefer a relocation; a declaration is for what cannot
  be relocated.
- TIER 3: OUR OWN DISPATCHER IS WATCHED (`aes_event.DoorStops(dispatchers=)`, `tier3.our_dispatchers`): inside a door
  call the watch stops at OUR blob's `aes_dsptch` as at the ROM's, so a twin that blocks where the ROM returns is
  refused BY NAME in one stop — it used to idle in our dispatcher for 16,000,000 instructions and end in the oracle's
  RuntimeError, which no strict sweep counts a kill.

- TIER 3: A ROW THAT SWITCHES (`test/aes_switching.py`; band 4 wave 3 — 108 rows of the table). A call that BLOCKS
  AND IS WOKEN leaves by the dispatcher and comes back by it — ONE RETURNING RUN on both shores: the ROM's routine through the
  ROM's dispatcher, our twin through OUR dsptch, disp, savestate and switchto round the C of forker and idle. Such a
  row says so in its NINTH FIELD: an `aes_event.Switches` where a door row has `{door call: (found, wrote)}` — the
  deliveries at the dispatcher's IDLES (`{idle: (found, wrote)}`, as `aes_switch.scheduled` takes them), how many
  idles the ROM's own run makes, the PD that makes the call, and the row's door-call deliveries if it has any. It is
  neither a dict nor a tuple (indexed by a door call's ordinal it raises), and true with nothing delivered: read it
  through `aes_event.switching(delivered)` / `at_door_calls(delivered)`. EVERY RUN OF THE ROW IS WATCHED AT THE
  DISPATCHER (`aes_switching.Switching`, one class for both shores — `aes_event.delivering` answers it for the
  sweeps' replays and Tier 3's originals, `tier3` builds ours):
  - AN IDLE is idle's poll reached with nothing ready, nothing woken, nothing queued: the ROM's at
    `AES_ROM_IDLE_LOOP`, ours where `aes_idle` calls `aes_chkkbd` (ev_multi polls too: the return address under SP
    tells them apart). The delivery of that ordinal is checked against the memory it lands on and laid, at no cost;
    a run that idles ONCE MORE than the ROM's did is refused there by name (it used to be the oracle's budget), and
    one that made fewer is refused as it ends (`vet_ended`).
  - A POLL is every arrival at that same place, an idle or not (`Switches.at_polls`, `Switches.polls`): numbered as
    the run makes them on either shore, the row's delivery of a poll's ordinal checked and laid there as an idle's
    is — and checked against which process stands ready, which woken and how many forks are queued, as the ROM's
    run held them (a dispatcher that polled at another point of its loop is refused where the delivery would land:
    the same key, the same final image, another order). A run that polls more or fewer times than the ROM's is
    refused as it ends; a delivery named at a poll the run never makes is refused where the watch is made.
  - EVERY PROCESS ENTERED IS FOLLOWED at switchto's `rte` — the ROM's bytes in both builds: the same offset — to
    the instruction it resumes at. THE DOOR WATCH IS THE ROW'S OWN PROCESS'S (`DoorWindows(blocks=False)`, the
    watch's `inner`): a door call that reaches the dispatcher STAYS OPEN ACROSS A SELF-RESUME and closes when its
    process is resumed, its cost — the switch in it — in both own columns, the row held on TWO COUNTS as any door
    user's (measured: wind_update handing the lock over inside unsync's call, 0.64 / 0.32; ev_keybd round ev_block's
    twin, woken by a key). A DOOR CALL OPEN ACROSS A FOREIGN WINDOW IS PRICED NET OF THE WINDOW (band 4 wave 3; the
    foundation refused it by name): the window sits inside the call's own cost on each shore, so it comes off THREE
    things together, at the call's close — the call's own cost (`own_inside`), its glue, and the twin's count of
    AES-ROM cycles (`in_the_rom`: what refuses "our twin ran N cycles of the AES's own ROM"). One left in on any
    count is refused by name, a cycle of our build inside such a window is refused AT THAT CALL, and a window
    BETWEEN two door calls comes off no call (`test_tier3.py`: `test_a_door_call_open_across_a_foreign_window_…`,
    `test_a_window_left_inside_a_door_call_on_one_count_…`, `test_a_window_between_two_door_calls_comes_off_no_call`).
    Rows: mn_do with the desk's turn inside its ev_multi, ap_sendmsg with the desk's read inside its ap_rdwr.
  - A FOREIGN WINDOW is the run of another process than the row's, from its first instruction to the first of the
    row's process when a dispatcher comes back to it — OF A PROCESS THE ROM RUNS: the desk or an accessory inside a
    row of the screen manager's (until FLIP 4 the screen manager itself, parked BY THE ROM in the ROM's ev_multi,
    was the one such process the snapshot has; its turn is our ctlmgr's now: THE SCREEN MANAGER'S TURN, next). Its
    saved PC, its frames and the fork codes it queues are the ROM's, and the dispatcher that hands the machine back
    is the ROM's too. So the window is THE ROM'S OWN CODE ON BOTH SHORES — declared, measured and held, never assumed: no door entry is a stop inside
    it; no fork may be queued at either edge (a queue entry's code is one build's forker's); `tier3` holds the two
    shores' windows equal TO THE CYCLE, whole and in the AES's text, with no cycle of our build inside, takes them
    off both own columns, and prints them under the row (`N foreign window(s): another process ran …`). It is the
    one place a run of ours may execute the AES's ROM: the general guard holds our cycles there to exactly the
    row's windows. A PROVISIONAL PRICING RULE (the user may overturn it), and its reason: while the other process's
    program is the ROM's there is nothing of ours in its turn to price, and the dispatch that hands the machine
    back is THAT process's — so after a foreign turn our process is woken by the ROM's dispatcher on both shores,
    in neither column; only the dispatch that PARKS it is ours. HELD ON EVERY PATH THAT MEASURES SUCH A RUN: the
    table's (`_held_through_the_os`, which any row carrying a `Switches` or deliveries must take: refused by name
    otherwise) and a named blob's (`tier3.switching_run_on`, behind `aes_switching.measured_on`). A drop "our run
    stored too" is held to what our run stored OUTSIDE its windows.
  - THE SCREEN MANAGER'S TURN (FLIP 4: ctlmgr bound in C; `test/aes_takeover.py`). A row whose run ENTERS THE
    SCREEN MANAGER as another process than its own — the menu chain's writer, the menu that holds the lock, the bar's
    wake between two of the desk's waits, a recording across its turn (registered at wave 2's close: with the screen
    manager ours its forker records our own entries): 33 registered names, read off each row's ROM run, none excused
    — runs, ON OUR SHORE, WITH THE SCREEN MANAGER OURS:
    - THE MACHINE IS THE ROW'S OWN, AND TWO SPANS OF IT ARE OURS: the screen manager's saved context and its stack
      (`aes_takeover.spans_of`: off the machine's own pointers) — the only bytes a machine whose screen manager is
      ours differs in by nature beside its p_ldaddr (mapped), the dispatcher's dead frames and the blob
      (`aes_boot.by_nature`). The ROM's shore runs the row's pokes AS THEY ARE: no ROM-side count moved at the flip.
    - WHERE OURS COME FROM IS OUR BUILD'S OWN RUN THROUGH THE MACHINE'S HISTORY, never a poke. A machine whose
      screen manager stands as the ROM's boot leaves it (context and live frames, byte for byte — the boot snapshot's
      does, and every booted machine's: held) takes them from THE TAKEOVER MACHINE of that boot. One a ROM run left
      it elsewhere in (`aes_switching.left_by` NOTES each such run: its menu holding the screen, queued on the lock,
      a recording across its turn) takes them from OUR BUILD'S RUN OF THAT SAME CALL, on that blob, over the machine
      the run started from made ours the same way. Any other state is REFUSED BY NAME. They are MADE BEFORE a
      measurement's own runs (`tier3.screen_manager_made_ours`: a boot or a run of ours inside another run's
      profile would be counted in it) and only READ where our run is entered (`RomBench._call`).
    - CLASSIFICATION IS READ OFF THE RUN (`Switching._whose`): at every switchto `rte` the watch follows, the PC a
      process resumes at lies in the blob — OURS — or in the AES's ROM text — the ROM's. REFUSED BY NAME: a row that
      names the spans whose screen manager resumes in the ROM's text; a foreign process resumed in the blob on any
      other row; a PC that is neither's. A window is ONE KIND'S: it closes where the turn passes between the screen
      manager and another process.
    - A TURN IS PRICED BY ITSELF (`tier3.Turn`): our build's own cycles inside the window (the blob's, less its
      thunks') against the ROM's whole AES subtree's (its text and Line-F handler: the table's convention) in the same window of the ROM's run — the dispatch that hands the
      machine back in both — printed under the row (`screen manager's turn: ours N / ROM M = r`), held ≤ 1.10 with
      its thunks (a row with a turn over the bar is OVER, whatever its own two counts: no pin or mechanism carries a
      turn), and OFF BOTH OF THE CALLER'S COLUMNS as every window is — the row's own cycles and its second count did
      not move at the flip. HELD: not one cycle of the AES's ROM inside a turn on our shore; the OS both run inside
      it equal to the cycle (these two are the MEASUREMENTS); and, on the table's path, THE IDENTITY
      (`vet_the_identity`): whole = own + thunks + our turns + the ROM's windows + the OS outside them, the last one
      number on both shores — BOOK-KEEPING held with `==` (a term dropped, a turn taken off one column alone), not
      an independent measurement: the ROM's half of its second check is an algebraic tautology (its docstring).
      WHAT THE RATIO IS MADE OF: both sides are the turn's whole AES subtree; the ROM's is counted in the AES's text
      AND its Line-F handler's RAM copy — how Alcyon's AES calls itself — which is 31-42 % of a turn, so the line
      prints that share and the ratio net of it (0.90-1.13 on the shipped blob's 30 lines; the F-line exceptions'
      own cycles, in the text, are beside it: net of the whole call machinery the four turns the review recounted
      are 0.99-1.17 shipped, 1.23-1.24 on the bench blob). The bar's rule is the table's convention's, unchanged.
    - WHAT IS DROPPED, AND PUT BACK: the two spans, by name, cut to the bytes the ROM's run stored
      (`aes_takeover.drops`: never staged — they are LIVE at the run's entry) — the saved context WHOLE (the ROM's
      savestate stores every byte of it: held by name, and nothing of it is put back), the stack where the ROM's
      frames lay, and on our shore THE STACK PUT BACK as the machine came with it before the compare (what then
      differs there is exactly what the ROM's run stored). The context is held to OUR ledger byte for byte, a
      turn's stores our build's own; the stack — each build's own frames — as a whole
      (`tier3.EACH_BUILD_S_OWN_FRAMES`: our screen manager must have stored there).
    - WHAT HOLDS THOSE 1,264 BYTES, WHICH NO COMPARE OF THE TWO SHORES SEES (FLIP 4's review). (1) NOBODY BUT THE
      SCREEN MANAGER STORES THERE: `Switching` keeps the two spans BY CONTENT wherever the screen manager does not
      run — from the run's entry (our shore: from the overlay; the ROM's: from its watch's first stop) to its first
      turn, between its turns, from its last to where the run ends — on BOTH shores, and refuses by name, with the
      bytes, at the stop that finds one changed. THE ONE WORD EXCEPTED is the SR of the `rte` frame the dispatcher
      stores as it hands the machine back, at the stack pointer the screen manager stood parked at (measured on
      every row: `$2304 -> $2700` and nothing else). A stray store by the row's own process — zero cycles, every pin
      kept — is red on both blobs (`test_aes_takeover.py`), and a C one whose cycles a re-pin absorbed is killed by
      this hold alone (the sweep's C1..C4). (2) HOW THE RUN LEAVES IT PARKED
      (`tier3.how_the_screen_manager_is_left`): both shores as it began, or neither; and where the ROM's run ends
      in a state our build's own run is known to reach, ours exactly as that run left it. (3) WHAT IS HELD BY
      NOTHING WHERE THE RUN ENDS: our screen manager's final context and frames on a row that parks it ELSEWHERE
      (29 of the 33 rows: the other four end where a noted run left it) — vetted only by the runs that wake it again
      from a park of that kind (STATUS_ARCHIVE, FLIP 4 pass 2, lists them); and, inside its own turns, what it stores in its own context and stack is its own.
    - THE PINS: a turn is `(ours, the ROM's, our thunks')` in `test/aes_turns_pinned.py`, by row and blob, held by
      `aes_switching.vet_on_a_blob` (`vet_its_turns`) and written by `tools/repin.py` from a recorded run — and AN
      ACCESSORY'S TURN, behind our door, the same in `test/aes_accessory_turns_pinned.py` ("ctlmgr's OWN ROWS").
    - A CASE OF THE FOREIGN-WINDOW RULE THAT NEEDS THE SCREEN MANAGER THE ROM'S says so
      (`SwitchingRow.the_rom_s_screen_manager`, `tier3.left_on_the_rom_s_screen_manager`): the row as it stood before
      the flip, unregistered. No registered row is left there.
  - THE BLOB-SIDE HOLD (FLIP 4; `tier3._StopImages`, `vet_the_images_at_the_stops`). Both shores' watches of a run
    that switches stop at the same places in the same order — every poll of the dispatcher's idle, every process
    resumed — and at each OUR IMAGE IS THE ROM'S (`aes_event.image_pages`: a digest a page), on every path that
    measures such a run (the table's, a named blob's, a row of ctlmgr's own), outside: what every page leaves out;
    the dispatcher's stack and the row's process's saved context, WHOLE; on a row whose screen manager is ours its
    two spans, whole; the blob; the row's own named drops — and with every code address of the registry our shore
    holds given the ROM's name first, the records of a recording in flight and the VDI's cursor vector under a
    playback among them (`aes_event.HANDED_WHILE_A_PLAYBACK_RUNS`: mapped there, never left out).
  - THE RELOCATION REGISTRY ACROSS A WINDOW — the answer to "a ROM-made parked process holds ROM addresses": NOTHING
    OF A FOREIGN PROCESS IS RELOCATED. Its saved PC and frames are entered as they are (they are the window). A
    DELIVERY IS RELOCATED BY WHO TAKES IT: laid at OUR idle its fork codes are our entries, laid at the ROM's idle
    inside a window they stay the ROM's (relocated there, the ROM's forker `jsr`s our fork function inside the
    window: 5,112 cycles of our mchange, the image compare still green — the RED of the rule). And a code slot the
    window itself stored (the ROM's own poll queueing kchange) is excepted from "no slot names the ROM after our
    run" — that slot, while it holds that code (`Switching.foreign_codes`) — and from nothing else.
  - WHAT IS SETTLED AND DROPPED (`aes_switching.settled`, one kept derivation a row; the one settling): the Line-F
    mask word, the caller's whole saved context, the dispatcher's stack (put back on our shore, as the yield's) —
    and THE MASK BRACKET'S SAVE WORD `$8996` where the ROM's run stored it (a delay's wait and its fork function
    raise the mask in C: the word is each build's own condition codes — the row is red without the drop, and the
    drop is held to OUR ledger too). The dispatcher's own save word is staged and compared.
  - THE HOST DOES NOT SWITCH STACKS. Tier 1 of such a row is the model (`aes_switch.modelled`: the C scheduler,
    self-resume a return, a foreign process a nested run of the ROM) held to the ROM's scheduled run over the row's
    settled machine with nothing left out but the run's own stack (`aes_switching.companion`) and — vetted first — a
    QPB's address left in a freed EVB. WHERE ANOTHER PROCESS RAN it is the ROM's own code in the host's run too, and
    what that code stores where no C ever does — the dispatcher's stack and the Line-F mask word: TWO things, each
    held needed by a RED (the SR save words stood in the rule too, and no companion needed them left out: they are
    laid back and compared) — is NOT LAID BACK over the C's image (`aes_switch.STORED_BY_NO_C`): the image keeps
    there what the machine stages, which is what the ROM's whole run leaves however often the row's process is
    dispatched afterwards. (The
    foundation's rule — those bytes held to what the ROM's run holds where its disp hands the machine back — was
    exact only for a row that never dispatches again: mn_do woken twice after the desk's turn differed in 24 bytes
    of the dispatcher's stack on no fault of the C.) The switch itself, and GCC's frame across it, are the bench's
    second differential: the image, the answer, every callee-saved register back after the wake.
  - A PARKED QPB'S ADDRESS COMPOSES WITH THE REGISTRAR. A pipe wait that blocked and was woken (or cancelled) gives
    its EVB back with the QPB's address still in EVB_PARM — a place in the waiting routine's own frame, another on
    every shore. The registrar READS IT WHILE THE FRAME IS LIVE (the watch notes a QPB the first time its address is
    seen, at an idle or where a process is resumed: ev_mesag's QPB is overwritten by its own Line-F return's trap
    frame before the run ends), keeps it with the row (`Settled.qpbs`), drops the longword by name at Tier 3, and
    VETS it on every shore: the companion against the C's own slot of the entry's role (`_vetted_qpbs`), a blob's
    run against what our parked wait named (`vet_our_qpbs`: the same process, count and buffer) — AND ITS PLACE: the
    QPB lay at or above the stack pointer its process stood parked at (`vet_the_qpbs_lay_in_live_frames`, on the
    ROM's replay and on every blob's run: the right eight bytes in a POPPED frame are right until the next call).
    A wait still queued is read again where its address was seen before (the same EVB, a second wait out of the
    same frame). An address no stop saw live is refused by name; it is never staged.
  - A MACHINE A RUN LEAVES IS MADE BY THE WRITE LEDGER (`aes_switching.left_by`): every byte the run or an
    interrupt stored, at the value it holds where the run ends — NOT "the bytes that differ from the snapshot". A
    byte the run stored with the value the snapshot happened to hold is the run's all the same; kept by difference,
    it turned back into noise over another capture of the boot.
  - THE ROW'S PROCESS NEED NOT BE THE DESK: `Switches.process` is read off the machine. The screen manager's write
    to the desk's full pipe is the screen manager's row — its saved context the one dropped, the desk's turn the
    foreign window.
  - A DOOR USER THAT SWITCHES (a routine above the event layer whose wait blocks: the gr_ loops, fm_do, mn_do,
    wm_update, ap_sendmsg) is written with three calls of `aes_event`: `woken_row(label, name, arguments, machine,
    at_idle, at_calls=None, objects=, answered=)`; `blocked_then_woken(row)` → `(held, ran)` — the premise first
    (with nothing delivered at an idle the call SWITCHES: refused at its hook, its whole image the ROM's AT DSPTCH —
    where a transient store made before the block and undone after the wake would show, and nowhere later), then
    the same call taken on to its return; `register_woken(row)` — the priced row, on TWO COUNTS, its call open
    across the switch. ITS INTERRUPTS ARE OF TWO KINDS IN ONE DERIVATION (`aes_switch.scheduled(..., at_calls=)`):
    at the entry of a door call (what a loop's earlier waits take) and at an idle (what wakes a wait that
    blocked); one named at a door call the run never makes is refused. ITS TIER 1 IS A DOOR CHILD UNDER THE MODEL
    (`aes_switch.modelled(..., door=DoorUser(objects, child doors))`): the door's binding and the scheduler in one
    fork, the twin run on through the dispatcher's hook, the frames the door was handed held to the ROM's.
  - THE HOST SLOTS HELD ACROSS A WAIT ARE AUDITED (`test_aes_event.SLOTS_HELD_WHERE_PARKED`, `include/host_slot.h`):
    each frame a door user holds while its process is parked is ONE frame for every process — sound while one C
    process can be inside the routine (another process is the ROM's own code, which claims nothing) — and a call
    that returns with a slot still held is refused by name. A slot NEWLY held across a wait reds that table. WHAT
    THEY OWE IS OWED THE DAY THE HOST RUNS A SECOND PROCESS'S C (`HOST_PROCESSES` frames each, `host_slot_claim_for`,
    as the two QPBs have) — NOT the day the screen manager is C on target (band 5 wave 2): a host run holds one
    process's C, its caller's, any other the ROM's nested run, and two tests hold that (`test_aes_event.py`: the
    process hook is the ROM's switchto; a second process's C entered through it, or a single-frame slot claimed
    twice, halts by name).
  - TO ADD ONE: `aes_switching.register(label, name, arguments, machine, {idle: interrupt})` — everything else is
    derived from the ROM's own runs (`()` for a routine of no argument, `answered=False` for an arm that sets no
    D0, `at_polls=` for what arrives at a poll that is no idle); `measured_on(blob, row)` is the second differential
    on a named blob (the table prices a row on one). ONE REGISTRAR, `aes_switching.register_row(row)`: the waits'
    battery ends on it through `evlib.register_woken`, a door user through `aes_event.register_woken`, ev_multi's
    wakes directly, and a sliced session through `aes_event.register_woken_slices` (`register_row(row, under=<its
    slices' names>)`: one settling, one record under every name). AND ONE SPELLING OF WHAT A BATTERY HOLDS OF ITS ROWS (the pilots', the waits', ev_multi's and
    the door users' all call it, so none holds less than another): `aes_switching.vet_the_premise(row,
    Premise(...))` — the ROM's own run is what the row says, and the row carries its deliveries;
    `vet_on_a_blob(blob, row, premise, windows, whole)` — the second differential on each blob, its idles, polls,
    processes, windows and whole-run cycles pinned; `vet_the_table_s_price(row, Priced(own, the caller's own,
    calls, windows))` — what the table prices, THE CALLER'S OWN PINNED wherever the run calls a rebound entry (a
    second count net of a foreign window TWICE is still under the bar: a battery that pinned the first count alone
    passed it), both counts under the bar. A second count has an invariant of its own, held where it is read
    (`tier3.caller_own_cycles`, and call by call in `DoorWindows._closed`): what the calls cost is neither negative
    nor more than the run they are part of. `budget=` on a row (`SwitchingRow.budget`, through `woken_row`) is its
    own derivation budget, declared from its measured run and held both ways as any case's (A CASE'S OWN BUDGET,
    below): a whole session of the file selector needs one. NOTHING OF THE FOUNDATION'S "NOT BUILT" LIST IS LEFT:
    one derivation that takes interrupts at door calls AND at idles, a parked QPB's address in a row that switches,
    a door user under the host's model, a door call open across a foreign window (band 4 wave 3's slices, each
    above) — and A SLICED SESSION THAT SWITCHES (its step S, next).
  - A SLICED SESSION THAT SWITCHES (`aes_event.register_woken_slices(row, {label: (start, stop)})`; fs_input's two
    sessions the user is waited for in, `test_aes_fs_input_woken.py`). A session whose waits BLOCK is a row that
    switches cut into slices like any other session (A SESSION PRICED BY ITS SLICES, below) — ONE settling from the
    ROM's own run through its dispatcher, one `Registered` under every slice's name (`aes_event.session_of`), each
    slice carrying the session's `Switches`, drops and companion. The wait that blocks is a rebound entry's call
    INSIDE its slice — the block, our dispatcher's park and the wake in the slice's own cost — so the slice is held
    on two counts. WHAT MAKES IT HONEST IS THAT A SLICE'S MARKS ARE PER PROCESS (`aes_event.Marks`):
    (1) a mark is an ARRIVAL OF THE ROW'S PROCESS. None is taken inside a foreign window: the screen manager makes
    door calls and takes traps at the very PCs a slice is cut at, and one counted would shift every later ordinal
    of the row's own. The dispatcher's watch arms none of the door watch's stops there, the marks are told where a
    window opens and closes (`foreign_window_opened` / `_closed`, through `DoorStops`), and an arrival handed to
    them in between is refused by name. (2) EVERY TOTAL A MARK HOLDS IS NET OF THE WINDOWS CLOSED BEFORE IT
    (instructions and cycles too: the cap is held on the row's own run). The windows inside a slice are kept beside
    it (`foreign_inside`), printed under the row, in NEITHER column, and held the same on both shores — as many,
    the same cycles, none of our build's; marks on either side of a window on the two shores are two slices and
    are refused (`vet_the_marks_agree`). (3) THE MEMORY AT A MARK IS COMPARED OUTSIDE THE ROW'S DROPS AND THE
    DISPATCHER'S STACK WHOLE (`tier3._differing_at_a_mark`): our dispatcher's frames lie there from the first
    switch on, deeper than the ROM's, and our image is given back over them only as the run ENDS. Each rule has its
    RED in the battery (marks deaf to a window price the lock's slice at 0.19 where it is 0.66). A `Timeline` — the
    ROM-only derivation a battery cuts its session by — is of a run that switches nowhere and refuses a window by
    name. A sliced row whose run arrives at no door entry has no marks and is refused where it would be measured.
    TO WRITE ONE: `aes_fs_sessions.Woken(at_waits, at_idles, same, budget, running)` — what the user has done by
    each wait's entry, what is done WHILE THE SELECTOR WAITS (at the dispatcher's idles), and THE SAME USER NEVER
    WAITED FOR, the returning session whose script answers its GEMDOS calls. That reuse is a premise, so it is
    HELD: the woken run makes exactly the script's calls, to its last, EACH HANDED THE FRAME THE SCRIPT'S ANSWER WAS
    GIVEN TO (`vet_its_gemdos_calls`; `Script.frames` — function numbers alone pass a selector that searched another
    path and was answered as if it had not), and — over `same`'s own machine — ends as that session ends
    (`vet_it_ends_as_never_waited_for`); each has a RED. THE END-STATE PROPERTY IS CLAIMED ONLY FOR `running is
    None`: a session over another machine (`running=`) is refused the question, and what it differs by is pinned as
    the stated difference instead (the menu's session: the mouse — the cursor's pixels and `gl_mouse_shown`). `running=` is another ROM-made machine whose
    running process makes the call (the screen's lock held by the screen manager's menu:
    `aes_evlib.the_manager_s_menu_holds_the_lock`).
  - A ROUTINE EVERY ARM OF WHICH LEAVES BY THE DISPATCHER HAS NO OTHER KIND OF ROW (the event tape,
    `src/aes/aptape.c`, band 4 wave 3's step T: ap_trecd sleeps until forker's recorder stops, ap_tplay yields before
    its first record and after each). What that taught: (1) EVERY CASE IS A `SwitchingRow` — register the ones worth
    pricing (`aes_switching.register_row`), keep the rest Tier 1 with the reason each is not a row (another count
    of a priced one; the labelled argument class; what a blob cannot run). `answered=False` for the one that sets
    no D0; AT DSPTCH `switches=YIELDS` for a bare yield, `BLOCKS` for a sleep. (2) THE MACHINES ARE ROM RUNS'
    (`aes_switching.left_by`): a playback's machine is what the ROM's own ap_trecd LEFT, real interrupts taken at
    its dispatcher's idles — nothing of a recording is typed by hand but the one labelled class of records no
    recording holds. (3) A BARE YIELD INTO ANOTHER PROCESS needs nothing new: the foreign window opens at that
    process's first instruction after our switchto's `rte`, as after any wait's. (4) WHAT NO RUN OF A BENCH CAN SEE
    IS READ OFF THE BUILD'S OWN INSTRUCTIONS (`test_aes_evfork_interrupted.blob_body(blob, symbol)`, both blobs): a
    bench run is entered at IPL 7 and takes no interrupt the watch does not lay, so ap_trecd arming the recorder
    UNMASKED leaves every image and ledger as they are; and two stores both made before the next compare (the
    cursor routine exchanged before the motion routine) have no order in any image. Sweep first, then write the
    instruction pin for the mutant that survives — that is how the second was found; and PIN THE STORES, NOT THE
    NAMES: the first pin held every instruction that NAMES the recorder's count or cursor inside a bracket, and the
    flag armed before the mask was raised stayed green (gate 13) — it now holds every STORE to the three words,
    inside a bracket and in the ROM's order. (5) A LIMIT OF THE MIXTURE,
    HELD AS A REFUSAL: a recording with another process's turn INSIDE it is red on a blob in the records made
    inside the foreign window (the ROM's forker ran those events and recorded the ROM's fork-function addresses;
    ours numbers them 0) — Tier 1 only, the refusal pinned by name so it is not met by surprise. (6) A ROM
    BEHAVIOUR THAT IS A FAULT IN A RUNTIME HELPER IS REFUSED BY NAME, NOT ANSWERED: a scale of 0 is ldiv's divide
    by zero, which the ROM survives through vector 5's `rte`; the C halts where ldiv's core does. (7) "UNREACHABLE"
    IS A CLAIM ABOUT THE ROM, NOT ABOUT THE BATTERY'S BUFFER: "more than 4,095 records cannot be recorded" was true
    of the 64-byte band the recordings share and false of the machine (a count of 0 records until
    Control-backslash; any free RAM is a buffer) — two mutants argued equivalent on it answer `$100e` for the ROM's
    `$f00e`. A long ROM run is a Tier 1 row with a DECLARED BUDGET (`SwitchingRow.budget`), not a reason to argue.
  - `test_status.py` HOLDS THE LEDGER TO THE REGISTRY BY NAME: each routine's count of rows that switch, the three
    sentences that count them all, AND WHICH rows — its verified row lists them after `THE ROWS THAT SWITCH:` in
    the Tier 3 cell, each `**ratio** <the table's name> (`net`…)` (or `THE ROWS THAT SWITCH (each the table's
    `<prefix>…`):` where every name opens with the same words, said once), both ways. A paraphrase is red: write the
    name as `make bench` prints it. (It found four of ev_block's so paraphrased the day it landed.) SINCE GATE 13
    THE LIST IS HELD AS A LIST: no name twice and as many as the Cases cell counts (two SETS of names forgave a row
    listed twice in place of another); the ratio before each name is THAT ROW'S in the table — `**0.66 / 0.32**`
    its two counts — not merely one "measured for the address"; and an address has ONE verified row (a second was
    read over the first). Each with a RED on a made ledger
    (`test_a_wrong_list_of_the_rows_that_switch_is_refused_each_way`).
    AND THE OTHER PRESENT-TENSE COUNTS ARE HELD, each in a fixed form: the Components cell's
    `THROUGH INTERRUPTS (N, lo–hi — M of them SLICES of K sessions` (it said 55 over a registry of 56), a Cases
    cell's `N rows (… M SLICES of K session(s)`, the two counts' `(N on the unrounded cycles), the caller's own is
    the HIGHER in N, and N are over 1.00`, and `THE TABLE TODAY: a FOREIGN WINDOW in N of its rows; the save word
    `$8996` dropped by name in M of the rows that switch`. A count the ledger states in the present tense and
    nothing derives is deleted or held — the wave logs quote history and are left alone.

INTERRUPTS AT A DOOR ENTRY. A loop like mn_do or gr_dragbox only leaves its later states when the mouse or button changes
WHILE it runs. `aes_event.interrupted(name, arguments, machine, {k: effect})` delivers that change on both sides. The ROM's
watched run is stopped at the k-th door entry. The ROM's OWN interrupt code (the VDI mouse ISR and the tick glue: `press`,
`release`, `move_to`) then runs over a copy of the memory at that point, with its stack frames left out. The bytes it wrote
are laid in at that same entry. The C, in a child, gets the identical bytes at the same ordinal before its twin runs.

The case compares whether the call returned or blocked, the answer, every frame handed over and the whole image. RED tests
show that dropping the delivery on either side, or shifting it by one ordinal, reds. This obeys THE PRINCIPLE because nothing
is poked: an interrupt arriving while a process is inside an event call is a reachable interleaving, and its effect is the
ROM's own ISR run over the ROM's own memory.

Tier 3 prices an interrupted row and vets it in full. The row carries its deliveries (`delivered`, the ninth
VERIFIED_CASES field, `{door call: (found, wrote)}`), laid at the same door calls at zero cycles on ALL FOUR of the row's
runs: the measure's original (`RomBench.measure(original_watch=)`) and the windows run — both watched originals, the kit's
`rom_bench.watched_original`, the bench write ledger keeping the mask word's drop vetted — our blob, and the shipped blob;
and the VERIFIED_CASES sweeps replay the row watched (`aes_event.replayed`). Each delivery is checked against the memory it
lands on. Every interrupted case whose ROM run returns, registered or not, also takes the bench's second differential
inside `aes_event.interrupted` — callee-saved registers, odd accesses, the write ledger, refusal tallies, streams and the
whole image — by the code path, so no list can fall behind the batteries.

KEYS are delivered as the mouse is. `aes_event.key(scancode)` is the BIOS keyboard handler run at the door entry
(`scancode_of` reads the snapshot's unshifted Keytbl), and `typed(...)` the next key at each ev_multi entry, all in ONE
watched run: at each delivery the run is set aside, the interrupt runs over a copy, and the run is continued AT that entry.
A routine's waits are numbered as it makes them: `aes_event.Waits({k: interrupt or (interrupt, ...)}, at=entry)` delivers at
the k-th call of `entry` whatever other door calls come between (the entry checked at every call, the count per run;
`typed` is a Waits of keys); `double_click` is three packets inside the click delay through the VDI mouse ISR, then the
ticks. Every bench entry of ROM code — watched originals, `parked`, the continued runs — declares no PSG or named-hardware
seed and enters with `emu.run`'s register file (`rom_bench.original_entered`), so nothing a previous run left reaches it.

A CASE'S OWN BUDGET, AND ITS CAP. Two runs of a door case have a default limit: the DERIVATION (a watched ROM run:
`DERIVATION_INSNS`, 1.5 M, which every derivation must fit `DERIVATION_MARGIN` = 5 times over) and the in-process
DIFFERENTIAL (`emu.run`'s own cap, `DIFFERENTIAL_INSNS`, 200,000). Neither default is raised for a long case — a short
derivation that began to spin would then run that much longer before it was refused. The case that needs more declares
it, from its measured run of N instructions, and the declaration is held both ways by name:
- `budget=B` (on `interrupted`, `register_interrupted`, `register_slices`, `run_event`,
  `stopped_at` …) is the derivation's budget AND that run's cap. It must be NEEDED (`5 N > DERIVATION_INSNS`: a run the
  default admits declares for nothing, whatever the declaration's size), FITTED (`5 N <= B`) and NOT STALE (`B <= 10 N`,
  `DERIVATION_STALE` = 2: a declaration written for a longer run than the case now makes, or by guess). A prefix a
  watch stops at an entry is held to the margin alone — it did not end, so it cannot be asked whether it needed it.
- `cap=C` (on `run_event`, and on `aes_fslib.run` / `run_replayed`) raises the in-process differential's limit only,
  under the same three rules against `DIFFERENTIAL_INSNS`: a run of 200,001..300,000 instructions needs a cap and no
  budget; past that one `budget=` serves both runs.
- THE CAP HAS ONE DOOR, `aes_event.capped_run`: every in-process differential of the event door's batteries that runs
  past the oracle's own cap is capped and vetted there, and a raw `max_insns=` handed to any of them is refused by
  name — the oracle's own spelling would otherwise cap a run that no rule holds. An original that does not return
  under its declared cap is refused as that, not as the oracle's bare overrun.
- A battery-wide cap (`aes_fslib.RUN_CAP`, `test_aes_wm_update.CASE_CAP`) is ONE declaration, `aes_event.battery_cap(
  insns, deepest=)`: held to the battery's deepest measured run by the three rules where it is declared, and every run
  under it then held to the margin (not asked whether it needed it). A battery-wide BUDGET (`aes_fslib.PREFIX_BUDGET`:
  the selector's prefixes) is held the same way — the declaration against the deepest prefix by a test, each prefix to
  the margin by `stopped_at`.
A registered row records its budget (`INTERRUPTED_ROWS[row].budget`), so the noise sweep's re-derivation and the row's
Tier 3 companion run under it.

THE TARGET-ONLY ROW KIND (band 6 W3a; the user's R3, the orchestrator's U1 / O2). A W3a routine has NO TIER 1 — no host
core, no battery case, no companion — so its rows are a kind of their own: `aes_desk_w3a.register_target_only(label,
routine, arguments, machine, budget=)` registers a PLAIN priced row through `aes.register(..., companion_free=True)` —
its Line-F mask word dropped at Tier 3 with NO COMPANION (`case.Rows.register`'s `companion_free`; listed by
`case.tier3_companion_free`, so `test_tier3`'s companion test asks none of it) — held by Tier 3's own differential on
both blobs and by the our-shore campaign's invariants. Its refusals, each by the row's name and before anything is
registered: a routine outside W3a's declared set; a W3a routine with a Tier 1 of its own (a host core, or a row of its
core registered with a companion). A NAMED TARGET-ONLY ROW MAY DECLARE A BUDGET (the user's ruling of 2026-10-24): the
2026-10-21 / 10-23 rule — NEEDED, FITTED (5 N <= B), NOT STALE (B <= 10 N), N THE ROW'S OWN measured run (no Tier 1
case supplies the value) — through F4's machinery unchanged (`aes.vet_a_plain_row_s_budget`,
`aes.refused_past_its_cap_by_name`), its value ONE NAMED CONSTANT of the battery that the registry records AS ITSELF
(the row and every later run of its original, `case.row_cap`, read the same object; the census reds by name where they
do not). Each refusal has a standing negative case at a real arrival (hndl_msg's WM_TOPPED, 225,267 instructions, and
WM_MOVED, 120,227: unneeded, not fitted, stale, undeclared past the cap, declared below the run); unnamed — a budget no
registration declares — is F4's own census (`test_aes_event.vet_every_plain_budget_is_named`, which now reads the kind's
named budgets beside the batteries'). Its own count: `test_desk_w3a.NAMED_TARGET_ONLY_ROWS_DECLARING_A_BUDGET` (0 today).

ITS SWITCHING KIND (the orchestrator's B2): `aes_desk_w3a.register_target_only_switching(row)` — a W3a row that switches,
settled as every row that switches is (`aes_switching.held_of`, `register_row`'s own first half), its by-nature drops
VOUCHED FOR BY THE ROM RUN'S OWN WRITE LEDGER, not by a companion (F3 stage 2's ruling (a) / slice P7's precedent:
stores, not changes): every byte of every drop is one the ROM's run STORED (its replay's ledger over the settled
machine), and each is stored UNCHANGED or lies INSIDE THE WINDOW OF A BY-NATURE CLASS, BY ADDRESS — never by its reason,
never by the row's own hand (the orchestrator's ruling on review RW3aP's F1): the windows are the drops the settling
DERIVED off the ROM's run (`aes_desk_w3a.by_nature_windows`: each class's window — the mask word, the caller's context,
the dispatcher's stack and its brackets' words, a QPB's or a parked wait's parameter, the screen manager's, the desk's and
another process's spans — cut to the bytes the run stored), of which nothing the row names by its own hand is one —
its own spans (`also_dropped`) and its declared X flag (`aes_switching.own_drops`) — else refused by the row's name
before anything is registered. AND THE ONE SWITCHING CENSUS
(`test_aes_event.py::test_every_row_that_switches_…`) READS THE KIND'S REGISTER TOO, binding every class to its window
again off the ROM's scheduled run — and for a target-only row exempting nothing by its reason or its hand: its own spans
and a parked wait's parameter must lie inside a window the census reads off that run, but the own spans the run stores
unchanged (its replay's ledger), a census kind of their own; and on every row the X flag's byte is named ONCE exactly
where the row declares it, counted over all its registered drops (a span of the row's own there — which Tier 3 would
drop whole, N/Z/V/C with it — reds by name, stored unchanged or not). Its rows are priced companion-free and held in
`aes_event.TARGET_ONLY_SWITCHING_ROWS` (never `SWITCHING_ROWS`, whose rows each have a companion); every reader of the
rows that switch reads both registers through ONE accessor, `aes_event.every_switching_row` (the census, the noise
sweep's `rederived`, Tier 3's QPB vet, the screen manager's and the table's counts, the door users' pins, the ledger's
counts). ITS OWN CENSUS LINES (`test_desk_w3a.TARGET_ONLY_ROWS_BY_NAME`, `TARGET_ONLY_SWITCHING_ROWS_BY_NAME`;
never ROWS_THAT_SWITCH), held over the real registries by `aes_desk_w3a.census_refusals`, which reds by name on each
crafted breach (nine) and holds over a well-formed crafted row. Its named budgets are pinned BY NAME beside their count
(`test_desk_w3a.TARGET_ONLY_ROWS_DECLARING_A_BUDGET`).

THE DECLARED BACK-EDGE (band 6 W3a stage 1): a row whose run makes a call
declared through the table (`aes_desk_w3a.CALLS_THROUGH_THE_TABLE`) declares what it spends in the AES's ROM
(`ROWS_THROUGH_THE_TABLE`: the callee's body, the handler's copy); `bench/tier3.py`'s `vet_the_back_edge` holds the
body to the declaration AND to the ROM's own run's cycles there, on the switching path and on the (V) path, and the
ROM's code so run is in both own columns. RETIRED AT STAGE 3: `aes_desk_w3a.BACK_EDGES` keeps the
declaration as the split made it; `CALLS_THROUGH_THE_TABLE` is derived from it and `FLIPPED_THROUGH_STAGE` (empty since
stage 3); `ROWS_THROUGH_THE_TABLE` is empty, `vet_the_back_edge` holds no row, and its crafted refusals stand on a
declaration no run bears out (`test_desk_w3a_stage1.py`); the row over a window declaring nothing is held to no cycle in the
AES's ROM by the general guard.

A FRAME ADDRESS HANDED TO GEMDOS (the user's ruling
of 2026-10-25): where a run hands a `trap #1` the address of a place in its own frame, the run's recording trap keeps it
— its ledger's argument longword, its DTA cell — another address on each shore. `aes_switching.frame_addresses_handed`
reads the windows off the ROM run's own recorder (known by its handler's bytes at the vector: `aes_shell.GEMDOS_LEDGERS`)
by address — each POINTER ARGUMENT of a recorded frame, at its own offset as the GEMDOS binding lays it
(`aes_shell.POINTER_ARGUMENTS`; a recorder that records something else there leaves it out — the copy engine's Fdatime,
whose ledger holds the time and date in its pointer's place), within the frame's OWN bytes, whose value lies in the stack
band, and the DTA cell holding one of them — drops them cut to the bytes the run stored, never staged; the switching
census reads them again off the ROM's scheduled run. Never a longword at any other offset: one straddling two arguments
(an attribute after a path, a date and a handle, a handle and a count's high word) can read as a band address, and a
function with no pointer argument yields none (review RS1F's G1). One row has it (inf_disk's). A recorder that zeroes such a pointer (the copy engine's Dfree, Format's
rows) still stands for its own rows; inf_disk's is staged over `aes_deskdir.ENGINE_DFREE_AS_HANDED` instead.

W3a STAGE 1 (2026-10-25; STATUS.md, "BAND 6 W3a's STAGE 1"): THE F FILE'S NINE IN C AND FLIPPED — `src/desk/deskinf.c`'s
seven (inf_show, inf_finish, inf_file, inf_folder_dlg, inf_disk, inf_pref, opn_appl) and the NEW `src/desk/deskins.c`
(ins_disk, ins_app), compiled `#ifndef RECREATE_HOST_DIFFERENTIAL` (O1), each table entry its thunk. inf_show calls
hndl_msg — the ROM's until stage 3 — by the ROM's own Line-F word `$f558` (`desk/deskinf.h`), and Tier 3 holds the
cost of that call per row (`aes_desk_w3a.ROWS_THROUGH_THE_TABLE`: hndl_msg's body to the cycle the ROM's own run's,
and the handler's copy), the general guard's one declaration of the kind. Their rows: 20 target-only rows that switch
(`test/test_desk_w3a_stage1.py`), one per arrival class — the cut's 18, and two its fix pass seeded with real data (a
folder not empty; Install Application asked again of a program installed TOS-takes-parameters). The snapshot's noise sweep is sharded across xdist workers (`test_boot_snapshot.NOISE_CHUNKS`, a sliced
session's rows in its first row's chunk): the same cases, the same check.

W3a STAGE 2 (2026-10-25; STATUS.md, "BAND 6 W3a's STAGE 2"): THE SELECTION OPENED AND SHOWN AND TWO MENUS' HANDLERS IN C
AND FLIPPED — `src/desk/desksupp.c`'s do_open, do_aopen and do_info, `src/desk/desktop.c`'s do_optnmenu and do_deskmenu,
compiled `#ifndef RECREATE_HOST_DIFFERENTIAL`, each table entry its thunk; their ROM callers (hndl_msg, hndl_menu,
do_filemenu, hndl_button) stay the ROM's until stage 3 and enter them through the table. Their rows: 14 target-only rows
that switch (`test/test_desk_w3a_stage2.py`), one per arrival class the cut's key measures (re-measured over every chain:
22 classes — 14 held, 8 refused by name under the standing rulings), a class's row at the first of its arrivals a row
can hold (`REPRESENTED_BY` says why where that is not its first). Where a row's run reaches drive_check it names
AES_BIOS_RETURN its own (`aes_desksupp.BIOS_DOOR_PARKED`, R9's kind), which the target-only vouch admits STORED UNCHANGED
(the arrival already holding drive_check's own park: the census's `A_TARGET_ONLY_ROW_S_OWN_STORED_UNCHANGED`) or — THE
ORCHESTRATOR'S RULING AT THIS STAGE — INSIDE A DOOR'S PARK THE ROM'S RUN ITSELF STORES INTO: a window by address, the
park longword only, read off that run's own write ledger (`aes_switching.door_parks_stored` / `door_park_windows`; the
vouch `aes_desk_w3a.vouched_for`, the census `test_aes_event._its_own_in_a_door_s_park`, counted under the existing
THE_BIOS_DOOR_S_PARK / THE_XBIOS_DOOR_S_PARK lines). Its crafted refusals: the park's reason on a run that never stores
the cell, a span one byte wider than the longword either side (the vouch's half and the window's own in
`test_desk_w3a_stage2.py`, the census's in `test_desk_w3a.py`); a companion row's census never reads the window. Save Desktop's row is staged over app_save's own
recorder (`aes_deskapp.GEMDOS`): fslib's replay records six bytes whatever the call, a Dgetdrv's the stack beyond it.
One named budget, `test_desk_w3a_stage2.ROW_INSNS` (3,700,000), on the nine rows past the default margin.

W3a STAGE 3 (2026-10-26; STATUS.md, "BAND 6 W3a's STAGE 3"): THE DESK'S THREE DISPATCHERS AND THE FILE MENU IN C AND
FLIPPED — `src/desk/desktop.c`'s hndl_msg, hndl_menu, do_filemenu and hndl_button, compiled `#ifndef
RECREATE_HOST_DIFFERENTIAL`, each table entry its thunk; deskmain (W3b, the ROM's) enters hndl_msg and hndl_button through
the table and reads the thunk's D0. The cycle whole; its back-edge retired. Their rows: 51 target-only rows that switch
(`test/test_desk_w3a_stage3.py`), one per arrival class the cut's key measures (re-measured over every chain: 52 classes —
hndl_msg 10 by message type, WM_TOPPED and WM_MOVED reached by the prep's chains, WM_HSLID and WM_SIZED by later ones;
hndl_menu 17; do_filemenu 8; hndl_button 17): 51 held, 1 refused by name (Print Screen, stage 2's) — the text view's
line clicked and dragged under the G_USERDEF stack's window (below). New hand: THE CHAIN'S OWN HANDS after the arrival's step
(`the_chain_s_hands`: after the press, after the item), and a rubber box's at its door calls. Stagings stage 1's and 2's,
and THE FRAME-TELLING REPLAY (below). Budgets: stage 2's `ROW_INSNS` and stage 1's `DIALOG_ROW_INSNS`, 17 rows.

W3b's PREP (2026-10-27; STATUS.md, "BAND 6 W3b's PREP"): NOTHING FLIPS. The harness reads deskmain off the door's
binding — `aes_boot.deskmain_entry(ours)` / `entry_on` / `routine_at` over `Ours.desk_door` (the door's thunks the
blob enters), the our-boot's checkpoints AT_THE_DESK_DOOR, `BootingOurs`' who-ran watch, the served door's
refusals of a second arrival, `aes_stack.our_start_up_run`'s stop — each the ROM's `$fe272e` today. Its rows
(`test/aes_desk_w3b.py`): ten arrivals at deskmain's entry (five boot machines' first entries, the cartridge's
LABELLED; five re-entries, two on the printer machine), each vetted on the ROM's machine now and registered at the
flip (`register_at_the_flip`, refused by name while held). U1 (a)'s label: `bench/tier3.py` tallies deskmain's
ROM span in every turn over our AES on both shores (TALLY_OUR_DESKMAIN / THE_ROM_S_TALLY_DESKMAIN, held alike),
`Turn.in_deskmain`, pinned by row (`aes_desk_turns_pinned.PARKED_IN_THE_ROM_S_DESKMAIN`: the seven desk-turn rows —
U1's "eight" are these and ct_msgup's, whose pinned turn is ANOTHER PROCESS'S, the accessory's, not the desk's: held
to none, the exclusion read off the measured turn's owner) and held where turns are vetted
(`aes_switching.vet_its_turns`, its wiring pinned by a stand-in row) — the table says "LABELLED: the
desk parked in the ROM's own deskmain frame" beside such a turn once deskmain is flipped. O4's invariant:
`test_aes_desk_ours.ROM_GEM_TEXT_ON_OUR_WALKS` (deskmain 225,914 cycles) and LINE_F_COPY_ON_OUR_WALKS (174,398),
measured on every walked chain — non-empty exactly while the blob binds deskmain the ROM's (`aes_desk.flipped()`):
the flip empties the list and both are then held at 0. The served door's reading of a flipped built-in's thunk
(`routine_at`, `aes_boot.second_arrivals_refused`) is pinned on both blobs; `BootingOurs.desk` and
`our_start_up_run`'s mapping are unpinned while held, by nature (they move deskmain alone; the flip's our-boot tests
red if either is wrong).

W3b's FLIP (2026-10-28; STATUS.md, "BAND 6 W3b's FLIP"): deskmain is C (`src/desk/desktop.c`, `aes_deskmain`,
target-only; the bring-up and the exit out of line for PD0), its table entry `$f9bc` the thunk
`linef_to_aes_deskmain`, and sh_main's desk door bound to it. Its five first entries are rows of THE PARKED KIND
(the user's ruling (a)): a target-only row that switches and ENDS AT THE DESK'S FIRST IDLE —
`SwitchingRow.ends_at_its_first_idle`, `Switches.parks`, `DoorStops.parked()` closing the call open at the park,
`Switching._parked` returning to the sentinel; it never returns, so its word is not compared, its run's idles are
its premise's plus one, and Tier 3's own bench subclass (`RomBench._measure_parked`) skips the callee-saved
register check a parked run cannot satisfy — no kit edit. Refused by name: a parked row of another routine, or
with a companion, or whose ROM run returns. The five re-entries are UNPRICED BY NAME (`test_desk_w3b.UNPRICED_BY_NAME`,
NO_PROVENANCE). A first entry's screen manager is prepared from the ROM boot STOPPED AT deskmain's ENTRY
(`aes_takeover.STOPPED_BOOTS`, `note_a_stopped_boot`); a re-entry's from a built-in's registered row
(`note_a_registered_row`). THE WINDOW OF THE TWO BUILDS' deskmain FRAMES (the user's ruling of 2026-10-28, BY ADDRESS,
like the G_USERDEF ruling): on a door machine where sh_main enters OUR deskmain (the ctlmgr woken rows' machines),
the desk's live frames are compared from `aes_ctlmgr.deskmain_frames_window` — DERIVED off the ROM's run (the lower
of its live frames) and our machine (the slot holding the thunk's return into sh_main, `$feb1de`); refused on every
other machine, pinned exact at both edges (computed, never declared: a byte wider fails the census), and both
fills pinned by a noise pin
(`test_desk_w3b.py`). U1's label then reads two ways (`tier3._parked_of`): "the desk parked in the ROM's own deskmain
frame" on a ROM-booted machine (the five switching rows: the ROM's loop on both shores), and "the desk parked in
deskmain, OUR deskmain's turn against the ROM's" on a door machine (ctlmgr's two: the ROM's loop 710 of the turn,
ours 0 — `Turn.ours_in_deskmain`, `aes_desk_turns_pinned.OURS_IN_OUR_DESKMAIN`). O4: no ROM GEM text and no Line-F
handler copy runs on any walked chain; a flipped routine RAN where its thunk OR ITS C CORE'S FIRST INSTRUCTION ran
(`aes_desk.our_cores`). O5: "ours booted" reaches the desk's FIRST IDLE (`BootingOurs` measures who ran to where the
run ended; `test_aes_ourboot.AT_THE_FIRST_IDLE`); a takeover with NO door still enters the ROM's deskmain (its
Line-F table is the ROM's), a door machine our thunk (`aes_boot.deskmain_entry` reads the blob's binding — asked
only of a machine whose table is ours, its docstring says why).

A RECORDER'S BYTES PAST A FRAME ARE A HARNESS ARTIFACT, NOT A DROP (W3a stage 3's finish, the orchestrator's call): fslib's
replay records six bytes of every GEMDOS call it does not tell, and past a shorter frame those are the CALLER'S STACK —
the ROM's glue's return on one shore, ours on the other — which no build reproduces and GEMDOS never reads. The fix is a
precise recorder, never a window: `test_desk_w3a_stage3.FRAMED`, desksupp's replay with Dcreate and Fclose told their own
frames by `aes_shell.FRAME_BYTES` (one source; a test pins the sizes equal), its handler fslib's tables laid in a span of
its own and registered in `aes_shell.GEMDOS_LEDGERS` (so a frame address it records is read as every recorder's is). The
shared handler is left as it is: telling it two more functions would move every row priced over it (fslib's
`SESSION_ARGUMENT_BYTES` precedent: a handler of its own). Each row over it is pinned to record no call past its own frame.

THE DESK'S G_USERDEF STACK (W3a stage 3; the user's ruling
of 2026-10-26, quoted in STATUS): a window BY ADDRESS for a target-only row whose ROM run enters ub_trampoline (its own
write ledger stores the park `$8c36`) — the 1 KB block under the top the ARRIVAL machine holds at `$8c3a`, and the park;
never the top pointer itself (`aes_switching.userdef_stack_windows`; constants read off the ROM's `$fe3f42` / `$fe3f48`
/ `$fe3f56` and desk_alloc's `$fee864`, pinned). Vouched, and counted on its own census line (`THE_USERDEF_STACK`); Tier 3
puts the WHOLE block back in our image and leaves it out of the stop images — the first exemption of bytes the ROM never
wrote: a drop still names only the ROM's stores (the kit's rule). Its pin is a standing filler-byte test (block `$A5` /
park `$5A`, then the complement: every byte outside unchanged on both shores, both blobs); its crafted refusals: a run
that never enters the trampoline, the block or the park a byte wider at either edge (below the park is `$8c35`, the
trampoline slot's low byte), any span on `$8c3a..$8c3d`, a moved top. Exactly the text view's two rows enter it.
ITS COMPANION: the trampoline's code slots are mapped AT A RUN'S ENTRY (`aes_event.USERBLK_TRAMPOLINE_SLOT.at_entry`, the
orchestrator's call): the ROM-booted arrival's USERBLKs name the ROM's ub_trampoline, which our run would otherwise
execute with the ROM's `$fde844` — a translation gap (the shipped system's USERBLKs name ours), not behaviour.
`tier3._mapped_at_entry` now maps a walked relocation's slots (`slots_of`); no committed row moved by it.

A NAMED REGISTERED ROW MAY DECLARE ITS OWN BUDGET (since band 6 slice F3's stage 2, THE USER'S RULING of 2026-10-21,
"rows may declare budget"). A registered row that switches and whose run is past the default derivation margin (a desk
routine's copy or open, 300,000–730,000 instructions) declares `budget=` as a case and a session's slice do — on
`aes_deskarrive.row_of` / `register_row`, `aes_deskwin.switching_row` / `register_row`, and
`aes_desksupp.registered_row` (through `aes_event.woken_row`). Its value is ITS TIER 1 CASE'S OWN, and that is pinned by
identity, not by the rule's range alone (a budget copied from another case fits the rule too): `test_desk_supp`,
`test_desk_win` (stage 2's and do_wfull's rows), `test_desk_top`, `test_desk_fun`
(`test_a_driver_row_s_declared_budget_is_its_tier_1_case_s_own`) and `test_desk_dir`
(`test_an_engine_row_s_declared_budget_is_its_tier_1_case_s_own`) each hold `row.budget ==` its case's. It is held both
ways by EVERY derivation of the row, by the same three rules: NEEDED (`5 N > DERIVATION_INSNS`), FITTED (`5 N <= B`),
NOT STALE (`B <= 10 N`); the four refusals are red by name on a real row (`test_desk_fun.BUDGET_REFUSED`: 5N − 1 not
fitted, 10N + 1 stale, none the default's margin, a short row's not needed). The registry keeps the budget
(`SwitchingRow.budget`), so every later derivation — the snapshot's sweeps — runs under it:
`test_aes_event._named_rows_declaring_a_budget` reads the named rows off their batteries,
`NAMED_ROWS_DECLARING_A_BUDGET` pins their count (58 since band 6 slice F4 — Format's three formats, the copy's two,
copy_tracks' two and the printer's Retry; 50 at slice F3's stage 3, 47 at slice P7, 43 at F3 stage 2's third fix pass),
and each is derived again under its own budget to the switches it settled.

A NAMED PLAIN ROW MAY DECLARE ONE TOO (since band 6 slice F4, THE USER'S RULING of 2026-10-23, widening the rule of
2026-10-21). A plain row has no derivation: its runs are the oracle's own — the settling run, the companion, the
sweeps' runs of its original, the table's — each capped by `emu.run` at `DIFFERENTIAL_INSNS` (200,000). A plain row
whose run is past that (desk_show_file's eight arrivals, 221,516 – 1,290,674 instructions) declares `budget=` on
`aes.register` (forwarded by `aes_deskarrive.register_row`'s plain path, which refused every plain budget until F4),
under the same three rules, held there BEFORE ANYTHING IS REGISTERED and refused by the row's name
(`aes.vet_a_plain_row_s_budget`, the case cap's rule `aes_event._vet_a_case_s_cap`): NEEDED (the run is past
`DIFFERENTIAL_INSNS`), FITTED (`5 N <= B`), NOT STALE (`B <= 10 N`). Its value is ITS TIER 1 CASE'S OWN — the same
`budget` its plain differential runs under, pinned by identity (`test_desk_util.
test_an_engine_row_s_declared_budget_is_its_tier_1_case_s_own`). The registry records it with the row
(`case.Rows.register(budget=)`, read by `case.row_budgets` / `case.row_cap`), and EVERY RUN OF THE ROW'S ORIGINAL ASKS
IT: the companion (`aes.undropped`), the sweeps (`test_boot_snapshot.run_original`), the table's own run
(`tier3._original_own_cycles`) and the kit's unwatched original inside a measurement (`tier3.
originals_capped_by_the_row_s_budget`, which caps the kit's `emu.run` for that row's measurement alone — the kit's
`_both_sides` takes no cap of its own; also asked by `test_aes_lineftable`'s run through the caller). NAMED: every
plain row that declares a budget is read off its battery by name (`test_aes_event._named_plain_rows_declaring_a_budget`,
`NAMED_PLAIN_ROWS_DECLARING_A_BUDGET` = 8), and a plain budget no battery names is refused by name
(`vet_every_plain_budget_is_named`). The refusals are red by the row's name: an UNNEEDED one on util_redraw
(`test_desk_disk.test_an_unneeded_budget_on_a_plain_row_is_refused_by_name_by_aes_deskarrive`), NOT FITTED and STALE
over the INF shown (`test_desk_util.PLAIN_BUDGET_REFUSED`), UNDECLARED and DECLARED BELOW THE RUN over the INF shown
(the kit's "did not reach rts within N" at the cap, raised again with the row named by
`aes.refused_past_its_cap_by_name`: `test_desk_util.PAST_ITS_CAP_REFUSED`); UNNAMED is checked by the census's unit
test on a crafted dict (`test_aes_event.test_a_plain_row_declaring_a_budget_no_battery_names_is_refused_by_name`),
and the STANDING CENSUS over the real registry
(`test_aes_event.test_every_plain_row_declaring_a_budget_is_named_and_counted`) is the real-row guard (it reds by name
on a real unnamed row — RF4's mutant: a ninth show registration with a budget and no battery's name); and each named
one's original is run again under its budget (`test_a_named_plain_row_s_declared_budget_serves_its_every_later_run`).
`aes_deskwin.register_row`'s plain path still refuses a budget by name (no named plain row goes through it,
`test_desk_win`'s refusal test stands). The defaults (`DERIVATION_INSNS`, 1.5 M; `DIFFERENTIAL_INSNS`, 200,000) are
unchanged.

A SESSION PRICED BY ITS SLICES. A long interactive routine — the file selector listing a directory, scrolled, clicked
and typed into — is one call no single row prices honestly: it is past the bench's cap, and one ratio over all of it
lets the bulk dilute its worst shape. `aes_event.register_slices(name, arguments, machine, interrupts, {label: (start,
stop)}, budget=)` registers one priced row per SLICE: the run between two ARRIVALS both shores make at the same PC.
- A slice's ends: `door_call(entry, nth)` (the nth call of a door entry — a wait, the screen lock);
  `trap_taken(handler, nth)` (the nth arrival at a trap's handler outside any door call — a VDI call through GEM's
  `trap #2`, a GEMDOS call at the replay's handler; `trap_handler(vector, pokes)` reads the PC); `ENTRY`; `RETURN`.
  Trap ends exist because a stretch may make no door call at all: fs_input's first comes after ~350,000 instructions.
- BOTH SHORES RUN THE WHOLE SESSION — the C cannot be entered in the middle of its routine — watched and MARKED at the
  two arrivals. The row's cost is the difference between its two marks, shore by shore (instructions, cycles, door
  calls, glue); the reset overhead comes off a slice that starts at `ENTRY` only. Every vet of a door row and the
  bench's second differential still run over the whole session.
- MEMORY IS COMPARED AT THE MARKS: our run must reach the slice's start after the same door calls as the ROM's and with
  the same memory (outside the stack band, the blob and the row's drops), and the same again at its stop — else the
  ratio would be of two different computations. Refused by name: a slice started one call late, "diverged before the
  slice's start", "diverged inside the slice", an end never reached, a slice that runs backwards, a session that
  blocks or has nothing delivered. `ENTRY` and `RETURN` carry no memory of their own (the whole run's differential).
- EACH SLICE IS UNDER `SLICE_INSNS` (200,000) on the ROM's own run of it; one over it is refused, to be cut finer.
- Measure before registering: `aes_event.rom_timeline(name, arguments, machine, delivered, traps=(handler, …),
  budget=)` lists every door call and listed trap with what the ROM had spent there; `slice_cost` prices one cut.
- A sliced session is taken through interrupts AT ITS WAITS (keys typed ahead leave no waits to cut at), and cannot be
  `psg_seed` / `schedule` / `regs` seeded. A session whose waits BLOCK — the user acts while the selector waits —
  is sliced through `register_woken_slices`, its marks per process (TIER 3: A ROW THAT SWITCHES, above).
- THE PARTITION TEST is what makes "the worst row" a claim about the whole session, since registered slices need not
  cover it. `tier3.uncovered_stretches(row, bench)` cuts each sliced session whole — at every door call and at every
  registered slice's ends — in one pair of runs, both shores' timelines held arrival for arrival and the pieces summing
  to the whole run to the cycle; `test_no_stretch_between_a_session_s_slices_is_dearer_than_its_routine_s_worst_row`
  holds every stretch no registered slice covers at or under the routine's worst registered own ratio. So a dear
  stretch must be REGISTERED (and shows in the table) or the test reds. The cut is not at every trap arrival: a trap
  arrival is matched by its ordinal and the memory there, not by a count, and a few hundred instructions between two
  traps have a ratio of their own that says nothing about the row they sit in.
- One session is derived once and shared. `aes_event.OncePerSession` is THE memo: built with the ONE computation it
  answers (over whatever its holder holds fixed — a base image, a build), it makes it for the first row asked of a
  SLICED session and answers it to the session's other rows, each of which must be over the same machine (refused by
  name) — any other row is computed every time and nothing is kept. Its holders: `tier3.Sessions(bench)` (a session's
  pair of bench runs, one build's — another build asked of it is refused), the snapshot's three sweeps, and Tier 3's
  companions. A Tier 3 row finds its session by the name its case is registered under (`Row.registered`,
  `tier3.session_of(row)`: a sliced row that names none is refused). `bench_differential(derived=)` takes what
  `interrupted` has just derived, and only that.
- A `trap_taken` ordinal is of the run's marks: a session cut at two trap handlers one of which is taken INSIDE the
  other would count that arrival differently in a run marked at both and in one marked at the inner alone. No session
  does; a run that did is refused by name where it happens (`DoorStops.stopped`).

A SESSION OF A ROUTINE THAT ALSO TRAPS (fs_input: `test/aes_fs_sessions.py`, `test_aes_fs_input*.py`). A session is a
schedule per wait — what the user does there, placed by the ROM's own ob_offset. Its machine carries GEMDOS REPLAYED
(above), the script derived from the ROM's own run of THE SAME SESSION over the staged disk; its child binds the
replay's `trap #1` door through `aes_event.declare_child_doors(name, source)`, which the event door's own binding does
not open. A session is held on four surfaces: the whole image at its END; the image at a WAIT it is cut short at (the
ROM blocks, the C is refused at the same call, and a dialog still on the screen is compared — a session's end only
sees a screen already given back); every VDI CALL in order (opcode, intin, ptsin) — THE WHOLE SESSION'S LEDGER on both
shores: every `trap #2` of the ROM's run, those INSIDE its door calls of rebound entries too (`aes_fslib.VdiCalls`),
against every VDI function a door binding serves on ours, the event layer's own among them (chkkbd's three polls,
mchange's vq_mouse: `aes_event.door_vdi_functions`), in process and in a child — never "count nothing while a twin
runs", which would leave the event layer's VDI calls held by no ledger; and WHAT THE ROUTINE HOLDS as each
VDI call is made (`aes_fslib.held_in`: its tree, its texts, its scratches, hashed into the ledger on both shores), which
is what sees a word set and put back between two waits.

The dispatcher refuses in two ways, matched by `aes_event.BLOCKS` and `YIELDS` (the dispatcher's own words). A call that
WOULD BLOCK leaves its process waiting. A call that WOULD YIELD keeps the caller ready but switches: unsync handing the lock to
a queued waiter does this. The core's generic halt line names both, so a bare "would block" substring passed a yield as a
block. `interrupted(..., {}, switches=)` — a case that ends blocked, `blocked_then_woken`'s first half — compares the child's
whole image with the ROM's where the call reaches the dispatcher.

THE C RUNS FIRST IN A CHILD. A core of the event layer that goes wrong does not fail an assertion: a door user loops
where the ROM's run ends, a list routine walks a list that no longer ends or stores through a link that is no address
(the host's refusal: an abort), a wrapper and a hook disagree (a halt). In process each is a worker spinning until the
watchdog, or dead — a crash, which a strict sweep counts ABNORMAL. So the C runs in a child first, and the case FAILS
by a timeout or a non-zero exit (`aes_event._vet_returned`: one assertion, whichever child). Which child:
- A DOOR USER — a core that reaches a hook: a FRESH INTERPRETER with the door bound, once before the differential
  (`aes_event.run_guarded` / `returns_in_a_child`; `aes_event.refusal` is where a frame's values become its C
  arguments) — or THE ZYGOTE'S FORK where one runs (`door_child`), a routine's DECLARED child doors included
  (`declare_child_doors`: the file selector's GEMDOS replay — the fork runs that declared source first, as the
  interpreter would; a CASE's own `before` is a fresh interpreter still). Its hooks must be bound per child. Remembered per worker by CONTENT — routine, frame, binding and THE
  IMAGE the pokes make (`merge_pokes`: overlapping pokes laid in another order are another machine) — never by the
  machine's identity.
- A core that reaches NO hook (the list routines, the processes' and the pipes', tak_flag): a FORK of the worker AT
  THE CALL ITSELF (`aes_event.run_core_guarded`, through `aes.run_function`'s `first=`). EVERY run of the C the kit
  makes is forked first — the plain pass's and the attribution pass's, each over the very image and library state
  the kit hands that run — so the poisoned run is guarded too, and the verdict cannot depend on the test before. A
  case that MEANS to show a halt or a return in a child uses the same fork (`aes_event.core_in_a_fork`: exit code,
  stderr, the image as the core left it through a shared mapping, the answer; the library's models armed first, as
  a differential arms them). No interpreter started, no image file.
  - A FORK MAY SERVE THE TWO DRAWING HOOKS, never the event door's (`run_core_guarded(..., hook=…,
    serves=(isr.CALL_VECTOR_SYMBOL, isr.REGISTERS_HOOK_SYMBOL))`): the fork is made at the call, inside the case's
    pass, so the worker's bindings are the fork's — chkkbd, mchange and forker run so. A helper module declares its
    guarded routines (`FORK_GUARDED`: names, or `{name: serves}`), and
    `test_a_core_guarded_in_a_fork_reaches_no_hook_but_the_dispatcher_s` holds each to the hooks its fork serves.
  - A core guarded in a fork that REACHES THE DISPATCHER fails its case with the hook's own words — "would block" /
    "would yield" — in the guard's message. A core MEANT to end there is run by `switches_where_the_rom_does`.
WHICH ROAD IS NOT THE BATTERY'S WORD ALONE: in a fork EVERY hook the library has is bound to a refuser that names it
and ends the fork (`FORK_UNSERVED_HOOKS`, held to the library's own exports by `nm`) — a core that reaches one is
refused by name and told to take the other road, never passed vacuously by a `void` hook that did nothing; and the
host build's own call graph (every source compiled with kit.mk's flags, relocations per function, closed across
files) holds that the fork-guarded cores reach none on ANY path. The dispatcher's hook alone is served in a fork, as
everywhere: it refuses, a block told from a yield.
WHAT A FORK MAY DO: call the C and `_exit` — no test code, no import. Its descriptor 2 AND its Python `sys.stderr` /
`sys.stdout` are the guard's pipe (so a hook's printed words reach the failure under any capture, and nothing is
written to xdist's channel); a fork whose own Python raises reports its traceback under an exit status of its own
(`FORK_RAISED`: the harness's error, never "the C did not return"). A spin ends by `SIGALRM` after
`CORE_RETURN_SECONDS` (10) — the fork's FIRST act, which is also what bounds an ORPHAN: a fork whose worker died is
gone within those ten seconds.
WHO MAKES THE FORK — THE ZYGOTE (`test/zygote.py`, `aes_event.guard_fork`). A fork costs what its PARENT holds
resident (1.2 ms of a process of 85 MB, 13.5 ms at 650 MB, 23 ms at 1 GB), an xdist worker is a gigabyte by the
time these batteries run, and they make some 4,500 forks a run. So each process that runs tests forks a ZYGOTE as
its session starts (`test/conftest.py`: before the batteries are imported, when it holds the harness and the
candidate alone), and a guard's fork is made BY IT: the core's symbol and declared ctypes types, the values, and the
image the kit handed the run — copied into a mapping both share — go down a pipe, and the zygote makes the very fork
the worker would have made (the same alarm, the same refusers, the same two stderrs; the library armed as an
unseeded differential arms it).
- WHERE THE ZYGOTE STANDS IN, and only there (`aes_event.the_zygote_stands_in`): an UNSEEDED run (no keyword of
  `case.run`'s that arms the candidate) of a real function of the library that serves NO hook, or serves a NAMED one
  (below), while the worker's dispatcher hook is the module's own refuser — and a door user's CHILD whose binding is
  the door's standard one (`aes_event.door_child`: a fork that answers what a fresh interpreter answered — exit,
  lines, frames handed, answer, image, and a timeout as the same exception; a routine that declares child doors of its
  own still gets a fresh interpreter). Every other fork — one that serves a hook its case's pass built, a seeded run,
  a test's stand-in core — is the worker's own. So is EVERY fork of a test that takes `monkeypatch` (`conftest.py`
  sidelines the zygote for it: the zygote holds the modules as the session started, and a patch on the fork's side
  would never run in its fork — measured, a patched arming that raises: exit 8 from the worker's fork, 0 from the
  zygote's). A process with no zygote (a script, a child interpreter, the bench; `AES_NO_ZYGOTE=1`) forks itself.
  Every fork test runs under BOTH makers.
- THE NAMED-HOOK CONTRACT. A fork that SERVES a hook is the zygote's only where the hook is NAMED:
  `aes_event.named_hook(module, attribute, hook)` — a module-level builder closed over no case; the zygote resolves
  the name and its fork opens the pass itself. THE HOOK MUST LIVE IN A MODULE THE ZYGOTE ALREADY HOLDS when it starts
  (`aes_event.ZYGOTE_HOLDS`: `aes_event` and everything it imports). The zygote imports NOTHING for a hook: a hook
  named in a battery's helper module made it import the battery (its resident size ×20, and every later fork dearer),
  so such a hook is served by the worker's own forks instead — say so beside it (`aes_switch.IDLE_HOOKS`). One name
  per hook object; a second `named_hook` of one object is refused. A request carries its own function object's types
  (nothing of the zygote's library is retyped per request), fractional seconds are honoured (`setitimer`), and the
  zygote's own stderr is line-buffered (a hook's refusal printed before the C aborts is not lost, nor replayed into
  later forks).
- IT STANDS IN ONLY WHILE THE FROZEN MODULES HOLD THE VALUES IT WAS FORKED WITH (`aes_event.FROZEN_MODULES`, checked
  by identity, a name at a time, before each fork: `_as_the_zygote_froze_them`): a value rebound WITHOUT the
  `monkeypatch` fixture — `unittest.mock`, a plain assignment — sidelines it as the fixture does. **A LAZY CACHE IS
  FROZEN BY ITS SHAPE** (`aes_event.LAZY_CACHES`, by module): a module-level name bound from None, ONCE, by its first
  asker to an answer that is the same in any process — `isr._BENCH`, the cross-compiled blob — is no patch, and held
  frozen at None it put a process's zygote out of use FOR THE REST OF ITS LIFE from the first test that loaded the
  blob (every transcription pin does; measured: one battery alone, 1,066 forks by the zygote; after one file of
  another, 0 — and the suite stayed green, the lever silently off in most workers). The ONE transition None → its
  first value is the cache's own; bound AGAIN (a `mock.patch` of the blob, a sweep's bench put back in a `finally`)
  it is a value rebound like any other. A new lazy cache in a frozen module must be named there;
  `test_a_lazy_cache_is_frozen_by_its_shape_none_to_its_first_value_and_no_further` holds the rule WITH NO ZYGOTE
  (the blob's own test skips with the zygote off). A test that
  MEANS the zygote while it patches sets `aes_event.ZYGOTE_SIDELINED` to `aes_event.MEANT_UNDER_PATCHES` (not False).
- WHO MADE THE FORKS IS A MEASUREMENT, NOT AN ASSUMPTION: `AES_FORKS_REPORT=1` makes each process print, as it ends,
  `{"the zygote's forks": N, "this process's forks": N, "fresh interpreters": N}` (`aes_event.FORKS_MADE`). Any claim
  about the zygote rests on it: a worker whose line shows NO zygote forks has lost its zygote. A whole run today: the
  zygote's 5,768, the workers' own 108, fresh interpreters 176.
- ITS IMAGE IS GUARDED ON EVERY RUN — PROT_NONE below and above, the guarded-image plugin's own distances — in `make
  test` too. Not a choice of strictness: a fork of the worker faults wherever the worker would; a fork of the zygote
  has another address space, and beside an unguarded image a wild store can land on memory mapped THERE alone, pass,
  and kill the worker (measured: a library storing 1 GB past its image passed 5 guards of 20 and crashed 9 workers;
  guarded, 20 of 20 fail by name). So a core that indexes out of its image fails its guard BY NAME in `make test`.
- ITS LIFE: one request at a time; it holds none of its parent's descriptors but its two pipe ends and stderr (an
  xdist worker's channel held open in it would hide the worker's death from the controller); it leaves when its
  request pipe closes OR its parent is no longer the process that made it (asked every second); `stop` kills one
  that has not left within three seconds. A dead zygote costs no verdict: the worker makes that fork and every later
  one itself, said once on stderr.

ORPHANS, HOW TO LOOK (a zygote shows the same way as a fork — its command line is its worker's; one whose worker
died is gone within its one-second poll):
`ps -axo ppid,etime,command | awk '$1==1 && (/ctypes/ || /pytest/ || /sys\.stdin\.readline/)'`
— a fresh-interpreter child shows as `python -c ... ctypes ...`, a fork as its worker's own command line (xdist's
`python -u -c import sys;exec(eval(sys.stdin.readline()))`, or `python -m pytest ...` run serially). The older check
for `/ctypes/` alone cannot see a fork. An entry there younger than ten seconds is a fork inside its alarm; anything
older is a real orphan (measured: a worker killed mid-fork leaves one line, gone at the alarm).

THE PUBLIC PIECES for a battery whose machines are the ROM's own calls — ONE family in `aes_event`, bound once per
battery (`aes_evasync`, `aes_evlib`, `aes_evinput` each bind one and keep module-level `watched` / `scenario` /
`cases` / `at` names; a new battery binds its own and invents none of this):
- `aes_event.Layer` — a battery's routines: their entries and frames, what a machine leaves out, which argument is
  RESTAGED out of its caller's stack (`restaged=`: a pointer into the stack band, which a machine keeps nothing of —
  ap_rdwr's QPB, the rectangle w_setactive hands ct_chgown), which end a run may return before. Its watch is
  `EntryStops`: the ROM's own run of a scenario stopped at each entry, so a case is "the ROM's own call, at the
  machine and with the frame the ROM makes it" (an ARRIVAL, `LayerArrival`). `ends=` / `once_past=` end a run at a
  PC once another has been passed — refused by name where the run would end having executed nothing. KNOW WHEN AN
  ENTRY IS WATCHED AGAIN (`EntryStops`' docstring): the entry arrived at is unarmed until the run's next stop, so a
  recursive entry's inner arrival and a second process's call of an entry whose first caller parked inside it can
  be missed.
- `aes_event.Scenarios` — the DECLARED arrivals of each scenario, each run held to them once per process (what holds
  a watched run to what it saw), with `cases` / `case_id` / `arrival` / `nth_of` / `at`.
- `aes_event.as_pokes(memory, over, without=, upto=)` — an image as the pokes that make it over another (the stack
  band left out by `without=`), block-wise: how an arrival's machine is kept.
- `aes_event.dispatched(pokes, pd, comes_out_at, alone=)` — the dispatcher's own loop run until process `pd` comes
  out at a PC, alone on the ready list unless the case says another is ready too: the one spelling of "woken by the
  scheduler". `aes.list_of(image, head, link, limit)` is the one linked-list walker.
- THE INTERRUPTS ARE SPELT ONCE — `aes_event.Interrupt`, `PRESSING` / `RELEASING` / `CLICKING` / `DOUBLE_CLICKING` /
  `RIGHT_PRESSING` / `moving_to` / `moving_by` / `ticking`: sequences over the machine as it goes — and taken by two
  runners, in place (`taken_in_place`: `press`, `move_to` …) and watched (`aes_evinput.taken_watched`); every
  sequence leaves one machine under either.
- `aes_event.settled` / `settled_in_windows` / `settled_where_stored` + `MASK_WORD_AND_SPL` settle a row's bytes
  that differ by nature from one run and `register_row` registers it (ONE SETTLING, ONE REGISTRAR, above);
  `run_core_steered` / `run_layer_case` are the trial loop of a steered case, over `steered_as_needed` (above).
- WHAT THE EVENT LAYER'S C CALLS OUT THROUGH HAS ONE SPELLING, the event layer's own: `aes_event.vdi_hook`,
  `handed_routines()` (the four fork functions, justretf, the VDI's default_user_cur), `POLLED_FUNCTIONS` (the
  keyboard's and the locator's polls, and vex_curv — ap_tplay's exchange of the cursor routine; its vex_motv is
  `aes_gsx.REACHED_FUNCTIONS`'),
  `SERVED_IN_A_FORK`, `TRAP_FRAME_DROP`, `FORK_CODE_SLOTS`, `EVENT_LAYER_HOOKS` / `EVENT_LAYER_DROPS`. A layer's
  helper module holds aliases, never a second definition (`aes_evinput.HOOKS`, `CURSOR_HOOKS` built on them); the
  door's own bindings take them by derivation the day an entry that polls is rebound (`polls_in_c`).

AN INTERRUPT TAKEN BETWEEN TWO INSTRUCTIONS — the fourth surface. No differential row interleaves: Tier 1 and Tier
3 run a routine from its entry to its return with nothing between two of its instructions, and the plain C is the
same function in every one of them. So a word an INTERRUPT also writes is invisible to all of it, on target only:
the ROM counts with ONE instruction on memory (`subq.w #1,$c906`), GCC makes load / change a register / store of
the same C, and an interrupt landing in that window is overwritten (forker's count: an event stranded, everything
after it one late). The procedure for a routine that reads or counts a word an ISR shares:
- WHEN A ROUTINE NEEDS IT: it runs at process level (or in a lower-priority interrupt) and touches a word an
  interrupt also writes — the audit's eleven: the fork queue's head, tail, count and posted byte, the click
  counter's three words, the buttons as last seen, the tick's two longs, `$c84e`
  (`test_aes_evfork_interrupted.SHARED_WORDS` is what the sweep's states compare, with the posted byte and the whole
  ring). Audit by MEASUREMENT: the denominator is the ROM's
  complete reference list of those words (`linef_dis.py` over the whole GEM range), each site read as the ROM's
  instruction, ours on target, whether an interrupt writes it; a site in no reconstructed routine is named as such.
- THE IN-MEMORY IDIOMS (`include/m68k_idioms.h`): `add_word_in_memory(image, at, n)` / `sub_word_in_memory` — on
  target ONE instruction whose operand is the word in memory (gas makes `addq` / `subq` of a small constant, the
  ROM's own opcodes), off target the plain C; and `word_read_again(image, at)` — its own `move.w` from memory — for
  a word an interrupt writes that the ROM reads a SECOND time with no call between, which GCC folds into the first
  read. Where the ROM is itself racy, MATCH THE ROM and say so (STATUS, KNOWN ROM RACES): the window is neither
  closed nor widened.
- THE SURFACE (`test/test_aes_evfork_interrupted.py`): the routine run once per instruction boundary of its own
  body — on the ROM and on each blob — with the ROM's own interrupt glue taken AT that boundary by the 68000 itself
  (the instruction there replaced for one step by a `jsr` to a trampoline that saves SR and the scratch registers,
  calls the glue and returns onto the replaced instruction; the watch steps by the successors the routine's own
  disassembly names, a successor the listing misses refused by name). THE RULE: the SET of states ours can be left
  in equals the set the ROM's is left in at the boundaries of its own, and a state the ROM is left in at ONE
  boundary alone is left by ours along one straight line of instructions. A new routine that touches a shared word
  gets a case there (routine × the ROM's interrupt).
- AND WHICH INSTRUCTION COUNTS (the same file): each of those routines is also stepped with NO interrupt, on the ROM
  and on both blobs, and every change its own instructions make to a shared word is read off the instruction that
  made it — COUNTED IN MEMORY by one instruction, or STORED. Ours make the ROM's changes, of the ROM's kinds, in
  the ROM's order (`COUNTED_BY`: which words each routine counts, held to the ROM's own run). This half does not
  depend on where a case's interrupt can land: two sites were memory-direct by GCC's own choice, and nothing held
  them. A count added to a new routine goes in `COUNTED_BY`.
- WHAT IT DOES NOT HOLD: it lays the interrupt whatever the IPL, so a routine that MASKS (an spl7 bracket) is not
  its to hold — the bracket is Tier 3's symmetric SR rule's; and it takes no boundary inside a callee.
- A MUTANT OF TARGET TEXT (an instruction's shape) is swept on a private BLOB: no host `.so` can kill it.

The door never lays the Line-F mask word `$cc44` into the C's image (a delivery's write of it is left out). A ROM caller's
own non-empty masked return rewrites that word after its last door call; the C makes none and keeps the word as it found it.

Of the three mechanisms the foundation designed, ONE is still not built (the first); the other two were built by band 4 wave 2:

- **The Line-F handler's Malloc(100) and 100-byte copy**, which a rebuilt ROM must keep so every later TPA block stays
  put (its mask word then differs forever, by nature). The copy carries ORIGINAL ROM code addresses as data — the
  handler's `movea.l #$fee900,a0` and 38 bytes of the call table's head — kept at the original's value and NEVER
  relocated, the opposite policy to the fork functions below: on a rebuilt ROM, any Line-F executed jumps through
  `$fee900` into unrelated bytes. "Nothing else about Line-F is observable" holds only while SP is in the kit's stack
  band: a case on a UDA's stack (inside THEGLO) or on the dispatcher's stack at `$8c1a` puts the exception frame and
  every Alcyon `link`/`movem` frame in COMPARED RAM, and needs a stack `dropped_windows` entry (the
  `LINEA_STACK_WINDOW` precedent).
- **A real process switch — BUILT.** On target the switch is the ROM's own bytes (`src/aes/switch.S`, THE SWITCH kind
  below) and a yield through our whole dispatcher is a priced row; off target it is a model behind a per-case switch
  (`aes_switch.scheduling`, above). What the design said of it holds: savestate's CPU state in the UDA is compared
  byte for byte ONLY by the `.S` rows, entered with one register file on both shores; for a run through C it is a
  by-nature drop, cut to what the ROM's run stored (the caller's saved D1/D2 for the bare yield, the whole context for
  a compiled caller), and savestate's `lea $8c1a,sp` puts disp's frames in compared RAM — the dispatcher's stack is
  dropped by name and, on our shore, PUT BACK as our run found it. Rows that switch WITH A DELIVERY and through a
  foreign process are built too (TIER 3: A ROW THAT SWITCHES, above: five pilots, one of them taking its key at a poll that is no idle); what remains is the wave's own —
  every blocking entry and door user as such a row, and the modelling they retire.
- **The RELOCATION of a ROM-made fork queue for our blob — BUILT** (A CODE ADDRESS IN COMPARED RAM IS RELOCATED, NEVER
  DROPPED, above): forker is priced over queues the ROM's own ISRs filled, its recorder's three arms are rows on both
  blobs, and no row drops a code address. forker's `jsr (a0)` is `staged_call.h`'s `call_alcyon_pointer` — off target
  the ONE register-carrying hook, bound by a case to the candidate's fork functions by their ROM addresses
  (`aes_event.handed_routines()`; the VDI's `$fcff0a` default_user_cur among them for a playback); on target a queue
  entry's code is the function's own plain-C entry (`aes_<fn>_fork`). Every forkq caller queues a fork function by an
  IMMEDIATE ROM address (pushed, or — ap_tplay — stored in the local its forkq call pushes), and forker's recorder and
  ap_trecd compare against them: sixteen instructions, `aes.FORK_FUNCTION_IMMEDIATES`, CODE values a C port stores as
  the ROM's and a rebuilt ROM as its own (`test_aes_door` holds them as every longword of the GEM text naming a fork
  function, and every forkq call as queueing one). (This said "a recording MADE under the ROM holds ROM
  fork-function addresses, and played back under our build they are queued as they are". Read from the bodies —
  band 4 wave 3's step T — that is true only WHILE IT RECORDS: ap_trecd turns each address into a NUMBER before it
  returns and ap_tplay turns the number back into the playing build's own fork function. What is queued as it is
  is a number that is none of the four; and what stays the ROM's on a blob is a record made inside a foreign
  window — A ROUTINE EVERY ARM OF WHICH LEAVES BY THE DISPATCHER, above.)

### The opcode switch's cases are LIFTED — `test/aes_gemsuper.py` (band 5 wave 1)

`aes_dispatch` (`$fe5d9c`) and `aes_marshal` (`$fe64e6`) have no machines of their own to stage: a call of the switch
is a call of one of its routines, marshalled, and every such routine already has a battery whose registered rows are
the ROM's calls of it over ROM-made machines. So a case is not written, it is LIFTED:

- `ARMS` is the inverse of what each arm's instructions read — `{the routine: (its frame, its machine) → Call}`, the
  opcode, int_in and addr_in a program would hand for the arm to make that very call. `lifted(<a registered row's
  name>)` gives the call, the row's machine and its kind (a row that returns, one taken through interrupts, one that
  switches); a row renamed in its battery reds this module's import by name. `at_the_switch` / `at_the_marshal`
  stage it (arrays in a band of their own, every word past what the call hands STALE; the parameter block and
  control for the marshal).
- A call no row gives (an inline arm, the default arm, a second value of a word) is a `Special` over a row's
  machine: `call(arguments)`, or `again(the lifted call)` — `with_words({index: word})`, `top_bytes`.
- BY STYLE (`style`): a door user's arm runs under the event door with every frame held (`aes_event.run_guarded`,
  registered by `aes_event.register`); the event layer's own under its layer's hooks (`run_layer_case`,
  `register_row`); an arm whose routine traps into GEMDOS over its battery's scripted or replayed trap, the C first
  in a fork made inside the open pass.
- A wake is the routine's own row that switches with the arm's entry and arguments (`switching_row`): the same
  deliveries at the same idles — held on the ROM's run that the arm adds no wait.
- THE RULE A NEW ARM OWES (`test_every_word_an_arm_reads_takes_two_values_across_its_cases`): each word of int_in
  and longword of addr_in the arm reads takes two values across its cases; a word the ROM's arm never reads is
  `UNREAD` in `ARMS` (handed stale, and the ROM is asked that it reads none). It is necessary, not sufficient — two
  values can be one answer (a flag, a rate both rows set to 0): the mutation sweep (`in(k)` made 0 and made 1) is
  what says a word is read.
- THE MARSHAL'S FRAME is one host slot (`HOST_SLOT_AES_MARSHAL_FRAME`: the 62 bytes, then sixteen that MODEL what a
  caller leaves above a frame — the saved A6, the return address, the arguments — which a case stages and the C
  never writes: `a_caller_s_words`). A copy back of int_out past the frame reads the model off target and the real
  stack on target; past the model the host refuses by name. One slot for every process: wave 3 landed without
  changing it (the door is not bound; the flip's rows are the first that marshal for two processes in one run).

## Verified functions, and what they cost on each side

The oracle reports `ninsns` and `cycles` for every run (`out_regs`), so the ORIGINAL's cost per
function is a measurement rather than an estimate — that is the **denominator**. The **numerator** is
the same C compiled by `m68k-elf-gcc` with the shipped ROM build's own flags, staged in free RAM
inside the same snapshot and entered through `emu.run_bench` over the same case:

```
make bench          # build the cores for the 68000, measure every row, print the table
```

**The table is not restated here.** `make bench` writes it to `build/bench/tier3.txt` and prints it,
one row per verified case — function, ROM address, case, both sides' instructions and cycles, and the
ratio. A copy in this file would be a second set of numbers nobody re-derives; `STATUS.md`'s Tier 3
column is the ledger's summary of the same file, and `test/test_status.py` pins it to that file
ratio by ratio so the prose cannot drift from the measurement.

**The table is measured over every core.** `bench/tier3.py --out` spreads its measuring pass over `--jobs` forks of
itself (default: every core; `--jobs 1`: one process, row after row), taken after the registry is imported: a
session's sliced rows are one share (one pair of runs prices them all), every other row its own; the table is judged
and written by the parent from the measurements in ROWS' order, by the code that judges a serial pass. THE TABLE IS
THE SAME, LINE FOR LINE, whatever the count (`test_tier3.py` holds it). A fork that DIES measuring — a segfault of
the oracle, an out-of-memory kill — ends the pass by name with no table, as does a pass no share comes back from
(`test/fork_pool.py`: a `multiprocessing.Pool` waited for the lost share for ever, and `make bench` is every
gate's prerequisite), and the pass is held to the rows it was asked for.

Both cost columns are as the oracle reports them, which includes the **1 instruction and 40 cycles**
Musashi's reset exception charges before either entry executes anything (`shim.c`'s run loop). The
RATIO is net of that on both sides: a constant added to a numerator and a denominator pulls the ratio
towards 1.00, which on a routine this small is 3% of pure leniency.

**What the spread says**, since the table changes and this does not. The two routines with real work
in them come out well ahead of the ROM — `Protobt` at 0.23x-0.25x and `Random` at 0.62x-0.67x —
and the reason is the 1987 toolchain rather than anything clever here: `Random` pushes two longwords
and calls Alcyon's SIGNED `lmul`, which tracks both operands' signs around three 16x16 multiplies,
where GCC's `__mulsi3` does the three and stops. The LEAF routines come out behind, and the reason is
structural: every core takes `uint8_t *image` and loads it out of the frame, where the ROM reaches
the same memory through the trap dispatcher's own `suba.l a5,a5` at no cost — on a routine whose
whole body is `move.l _drvbits,d0 / rts` that one instruction is +16 cycles and reads as 1.50x.
`bench/tier3.py`'s `PERF_ACCEPTED` records every such row with its measured cost and which lettered
mechanism it is — save the TRANSCRIBED routines' C rows, which one rule carries (below). Being
faster is not a licence and being slower is not a defect: the reconstruction is held to the ROM's
BEHAVIOUR, and the ratio is what says how a 2020s compiler prices the same algorithm.

### How a row is made, and what makes it honest

`bench/tier3.py` is the registry and `test/test_tier3.py` is the gate. **The registry is not a list
anybody typed**: its rows ARE `test/test_boot_snapshot.py`'s `VERIFIED_CASES` — this project's
register of every case a battery has verified, built from each battery's own case constructors — run
again with a cost attached, and even the C argument VALUES are decoded out of the frame the case
poked. A second hand-written list of entries, registers and pokes is exactly how a ratio comes to be
a number about a case nobody proved, and it drifts silently because both lists keep working. What
the registry adds is the one thing that list cannot carry: a `CALL` entry per ROM routine saying how
our C is called (its arguments and the width its signature returns).

The gate then holds three things: every row at or under **1.10** unless `PERF_ACCEPTED` carries it
with its measured cost and a reason (or, for a TRANSCRIBED routine's C, its `.S` rows do; for C that calls
one, its shipped measurement does); every PINNED row still measuring what it was pinned at, within
0.02; and **every verified case having a row at all** — a function reconstructed without one carries
no ratio and no second differential, and before this nothing said so.

A pin does double duty. Over the bar it is an ACCEPTANCE. Under it, it is how a cost the Tier 1
differential *cannot see* is held in place: XBIOS `Giaccess`'s interrupt bracket (`ipl.h`) is a no-op
off target — the oracle enters at IPL 7, takes no interrupts and reports no SR — so deleting it
leaves every differential green, and the 46 cycles it costs are the whole of its surface.

Each row is also a **second differential**, and that is the larger half of what it buys. The cross
build is a third build of the reconstruction — the host `.so` Tier 1 proves, the shipped ROM, and
this one — so `RomBench.measure` requires the m68k build to leave the same image, the same return
value (at the width the C signature declares), the same callee-saved registers and the same chip
traffic as the ROM did, and refuses a run that read an I/O byte no seeded model serves.
`tools/recreate_kit/README.md`, "Tier 3's numerator", has the mechanism and the measured sharpness.
**A Tier 3 drop needs `undropped=`**: `vdi.register(..., dropped=((lo, hi, why),), undropped=<differential>)`
refuses a drop without a companion Tier 1 run over the row's own pokes that drops nothing, and
`test_tier3.py` runs every companion (the table prints each drop under its row).

**It also refuses an odd word or long access.** Musashi is built with address errors off, so a 68000
address error simply completes under the oracle; the shim counts such accesses instead
(`emu.odd_accesses()`), and `RomBench.measure` reds a row whose m68k build made one — naming the
address and the PC — unless the ROM made the same number at the same addresses. That exception has exactly
one user: `vst_height`'s "chain on from 0 through the 24-bit bus", where the ROM itself makes two odd
accesses (`$20027`, PC `$fce040`) and the build faithfully makes the same two. The refusal exists
because sh_envrn's and sh_find's odd-sized `uint8_t` frames went green here while bombing on a 68000
(`docs/on-target-execution.md`, taxonomy 14; `tools/recreate_kit/TRAP_MODEL.md`, "Odd word and long
accesses — counted, not taken").

Two things a target build needs that the host build does not, both in `atari/`: `target.mk`, the one
definition of the flags **and of the include paths** (the ROM build and this one read it, so a ratio
cannot be measured under flags nobody ships, and neither can compile a core against a different set
of headers), and `shim_include/`, where the headers the kit declares "off-target only" have their
target halves — `psg.h` writes the real `$ff8800`/`$ff8802` and `hw.h` reads the real `$ff8260`,
which under the oracle are decoded into the same seeded models and the same ordered ledgers the ROM's
own `move.b` reaches, and `ipl.h` is the real `move.w sr,d0` / `ori.w #$700,sr` pair.

### What ships as the ROM's own instructions — the TRANSCRIBED table

The rule for the ROM's HAND-WRITTEN 68000 (the VDI's pixel loops, its palette pair, its register
helpers; the AES's utility layer) is: port it to C first — Tier 1 proves the C — and where the C measures
over the 1.10 bar, SHIP a byte-pinned `.S` transcription instead. `include/transcribed.h` is the one place
that says which routines, for EVERY component — one table, a block of rows per component, one row per `.S`
entry — with the entry's register contract against the GCC m68k ABI (the callee-saved registers it leaves
changed). Everything else is derived from it, and the machinery is component-neutral: `test/transcription.py`
holds the staged callers, the transcription relation's runs and rows, the pinned regions and the byte pin, the
parsed table and the m68k call graph, and a routine of any component is named by one rule (`test/routines.py`:
`AES_ROM_X` is transcribed as `aes_rom_x`, its C core `aes_x`, its `.S` rows labelled `AES x (.S)`).

A region may be pinned WHERE IT IS LAID (`pinned_region(..., laid=Laid(at, blob))`, boot B1): a product no Tier 3 blob
links, its references measured from its laid address and allowed only to reach the ROM in place
(`Relocated(..., in_place=True)`, refused for a target any battery byte-pins or outside the ROM, and refused by name
in a region NOT pinned where it is laid).

* **Tier 3's mechanism (T)**: a TRANSCRIBED routine's C rows may be over the bar only while EVERY one
  of its `.S` rows is at or under it, or `own` by (T←) below — verdict `transcribed`, read off the
  measurements, with no per-row entry. Delete a `.S` row, or let one drift over the bar, and the C rows
  go red with it. A WRITTEN acceptance of a `.S` row carries no C row.
* **THE ONE RULE FOR A C TWIN'S ROWS, when its routine ships as its `.S`** (band 5 wave 1; stated here once): a
  twin's row OVER the bar is in the table, verdict `transcribed` (above). A twin's row that measures UNDER the bar
  would print with a blank verdict beside its siblings' `transcribed` and read as C that ships — so it is
  registered VERIFIED AND UNPRICED instead (`priced=False`), LISTED BY NAME WITH ITS NUMBER in the census
  `test_tier3.UNPRICED_AT_A_ROM_ENTRY`, and its second differential and cycles are held by its own battery
  (takeerr's twin, 1.04; pgmld's two arms that reach Mshrink, 1.02). The rule is applied to the AES's twins from
  band 5 on; earlier components' twins under the bar still print `ok`, and are theirs to bring under it.
* **The build contract** (`atari/target.mk`): `TRANSCRIBED_ENTRIES`/`TRANSCRIBED_SOURCES` are what the
  ROM build links for these routines and `TRANSCRIBED_C_CORES` the C twins it must not. The Tier 3 blob
  links both, because it measures both. The sources are `src/vdi/*.S` and `src/aes/*.S` — the table's
  components' — and NOT `src/*/*.S`: the BIOS's `trap.S`/`isr.S` and GEMDOS's `trap1.S` are entries of
  another kind, with no row, and every `.globl` of a listed source must be a row.
* **The declarations** at the end of the header: each entry as a LABEL a C caller reaches through glue
  naming the row's registers as clobbers — a plain C call of one does not compile — and
  `TRANSCRIBED_CORE`, the attribute every C core is defined with (`noipa`: never inlined, cloned or
  register-allocated across, so a call of it stays a call glue can replace).

**The BIOS's four interrupt handlers — no row, the same rule and the same pin.** `src/bios/isr.S` is the HBL, the
vertical blank, timer C and the ACIA handler as the ROM has them, with the ROM routines they reach by `bsr` (Scrdmp,
the cursor's blink and its cell inversion, the Dosound driver's step, the floppy's VBL service to its `flock` gate).
Their C (`hbl.c`, `vbl.c`, `timerc.c`, `ikbd.c`) is a TWIN: Tier 1 proves it, its Tier 3 rows keep their written
entries, and no entry calls it. Two things a C body under a handler cannot do sent them there, beside its ratio:

* **keep the register contract.** A handler calls RAM vectors, and the ROM gives the routine there the whole
  register file. A `jsr` cannot be told to lose A6 by a clobber (`staged_call.h`; an OUTPUT operand in A6 does tell
  GCC, at a cost over the bar, and is not used), the C blank holds a pointer there, and the VDI's
  cursor routine in `_vblqueue`'s first slot returns with A6 changed whenever it redraws — the blank after a mouse
  move never returned. No Tier 1 case can stage that (the host has no register file): `isr.keeps_nothing`, a staged
  routine that leaves all ones in D0-D7/A0-A6, is run under the blob's entry at each call.
* **stay off the interrupted stack.** GCC's register save under a call that keeps to nothing was 40 to 52 bytes a
  handler, on the AES dispatcher's 640-byte stack (the stack reading, further down; STATUS's KNOWN THIN MARGINS).

THE BYTE PIN IS THE TABLE'S (`transcription.pinned_region` / `assert_transcribed`), declared in each handler's
battery; a routine of `isr.S` is named by `isr.TRANSCRIBED_AS`, because the BIOS's `addrs.h` names carry no `ROM_`.
A `bsr` from one region into another is `Relocated` to the exact displacement the blob's layout gives. NO call
leaves for C: timer C's auto-repeat calls the keyboard's queue-a-key routine (`$fc2c42`), which the rest of the build
has as `kbd_queue_key`, and a thunk into that C cost the interrupted stack 52 bytes on its mouse arm — so the routine
is laid out in `isr.S` as well, the ROM's bytes for its one interrupt-time caller (606 bytes that exist twice in a
build: the price of the ROM's frame under an interrupt). NO BUILD STORES THESE ENTRIES IN THE FOUR VECTORS YET — the
ROM build links no handler — so that store is an unpinned surface (STATUS). An unreconstructed arm
inside a transcribed routine is a field of `trap #7` laid over the ROM's own words, so the branch round it stays the
ROM's (`test_past_its_gate_the_floppy_s_service_halts_and_its_return_is_where_the_rom_has_it`).

**The C that CALLS a transcribed routine — the SHIPPED CONFIGURATION (mechanism (T→)).** A VDI function
round `$a00e`, the polygon layer round `$a003`/`$a006`, `v_show_c` round the sprite: C that calls a
transcribed core reaches the `.S` on target, so its cost with the C twin inside is nobody's cost. Tier 3
measures such C on a SECOND blob, `build/bench_shipped/` (the Makefile's shipped-blob rule):

* the same sources, compiled as the ROM build will be (`-ffunction-sections`) with every transcribed core
  WEAK (`-DTRANSCRIBED_CORES_WEAK`, which `TRANSCRIBED_CORE` reads — weak in the source, because the
  assembler resolves a call inside one file against the section, out of reach of the symbol table);
* linked beside `glue.S`, GENERATED by `bench/shipped_glue.py`: one thunk per core
  `test/transcription.py`'s `C_CALLERS_OF_TRANSCRIBED_CORES` names, carrying the core's name. Its shape is
  read off the entry's declaration — a register contract (`vdi.declare_primitive`: arguments loaded from the
  C slots), an Alcyon frame (`vdi.declare_alcyon`, the AES's too: GCC's longword slots repacked into words
  and longs), or a VDI function (a `VDI_ROM_<FN>` with an `_OPCODE` sibling, entered with nothing) — and it
  saves round the `jsr` the callee-saved registers the table's row says the entry changes. An AES routine
  has `_OPCODE` siblings too; a transcribed core that declares no contract is REFUSED, never glued as a
  function entered with nothing. It is the glue the declarations describe, built and exercised.

Every row whose C REACHES a transcribed core (the m68k build's call graph, `transcription.reaching_transcribed_cores`
— `v_fillarea` reaches `$a006` through `plygn`) is measured on that blob: verdict `through` at or under the
bar and OVER above it, with no entry — the measurement is also the glue's own second differential. A `.S`
that drifts takes its callers' rows over with it (measured: a 2,000-pass delay in `linea_rom_hide_mouse`
takes `v_hide_c / the arrow removed` from 1.06 to 9.61 and `vdi_locator / requested, a key` from 1.02 to
2.09, both OVER).

**The glue's own cost — mechanism (T→G), derived.** A thunk is the one thing in the shipped configuration
no ROM routine has: the ROM's compiled caller pushed the Alcyon frame (or loaded the argument registers)
inline on its way to the `jsr`, where a GCC caller hands its longword slots to a thunk that saves the
callee-saved registers the entry changes, re-pushes them as the entry's frame and makes a second `jsr`.
Measured on `do_arrow`'s arrowhead that is 128 cycles per `smul_div` call and 216 per `filled_poly` one —
94% of the row's excess, its C bodies at parity. So every (T→) row is PROFILED as it is measured (the
oracle's cycle-per-PC tally) and the cycles spent inside the thunks' own bytes are counted — the shipped
ELF's sized symbols of the generated thunks (`bench/tier3.py`, `glue_ranges`; `shipped_glue.py` emits the
`.size`). A row over the bar as shipped whose ratio NET OF THAT GLUE is at or under it is verdict `glue`,
with no entry; the table prints the net ratio on a line under every (T→) row over the bar as shipped, and
`test/test_tier3.py` refuses a written acceptance for a row the rule carries. A row over the bar even net
of the glue is its OWN body's cost, and is accepted, if at all, by a lettered mechanism at the SHIPPED
number (`vq_key_s` and `vdi_choice`'s sampled arm: (A) and (D) through the call, 1.23 and 1.26 net); an
entry typed at the C twin's number drifts and reds.

**A `.S` that CALLS C — mechanism (T←), derived, verdict `own`.** The VDI escape (`src/vdi/escape.S`) is
hand 68000 whose word table points INTO the BIOS console's ESC bodies, which ship as C; so its `.S` reaches
C through thunks of its own (`escape_to_<body>`, sized local symbols; `include/c_call_glue.h`'s
`IMAGE_ONLY_THUNK`), and a row that does is the escape's instructions PLUS the console's C. `bench/tier3.py`'s
`CALLS_INTO_C` names such a routine, its thunk prefix, the ROM spans its `.S` transcribes and the written
acceptances that carry the C it reaches (`CONSOLE_C_ACCEPTED_BY`: five `bios_bconout` console rows, cited by
key). Every `.S` row of it is PROFILED on both sides — the kit's per-PC tally covers the ROM window too
(`emu.prof_cycles`): OURS-OWN is every blob cycle less the thunks and less the C they reach (the m68k call
graph's closure of the thunks' callees), ROM-OWN the ROM cycles inside the transcribed spans; code both sides
run from the same bytes (the ROM's v_show_c through a `jmp`, the XBIOS through a `trap`, staged stubs) is in
neither. A row over the bar is `own` iff its own ratio is at or under the bar AND every cited acceptance still
stands; an own ratio over the bar reds the row even when the row as a whole is under it (a spill cannot
hide in the shared average), and the table prints the split under each such row. `test_tier3.py` refuses a
written entry for a row the rule carries. The lenience is measured and written down: the ROM's ESC A-D and J
refuse through `beq.s` to vq_chcells' `rts`, inside the span, so five rows count 16 console cycles as the
escape's own.

**C that reaches the VDI by `trap #2` — mechanism (V), derived, verdict `net`.** On target the AES's C traps into
the snapshot's own vector exactly where the ROM's does, so both columns run GEM's selector switch, the BIOS's VDI door,
the ROM's VDI and Line-A from the same bytes — 98% of the ROM's cycles on `v_pline`'s triangle row — and a whole-run
ratio would pass an AES body twice the ROM's. Every row whose m68k C REACHES a `trap #2` (the call graph's closure onto
a function holding one) is PROFILED and priced on its OWN cycles: ours every blob cycle less the thunks' (T→G), the
ROM's the cycles in the AES text and the Line-F handler's RAM copy (the Line-F overhead IS the ROM AES's own cost) less
the selector switch, measured on a run of the original ALONE. The measurement refuses a run of ours that spent cycles
in the AES's ROM spans, or whose remainder (the OS both run) differs from the ROM's by a cycle. The table's ratio
column is the own ratio, the whole run's printed beneath. A row is `net` only while its own ratio stays at or under
the bar WITH ITS GLUE COUNTED BACK ((ours + glue) / the ROM's); one under the bar only net of the thunks is `glue`,
exactly as (T→G) labels the same lenience (`vst_height`'s large font and `gsx_moff`'s v_hide_c, pinned in
`test_tier3.py`). Over the bar on its own cycles a row is OVER unless an entry accepts it AT THE OWN NUMBER — gsx_moff's
open nest, 62 -> 76 cycles, the image pointer and `$c86a`'s address being the C's floor — or its routine's `.S`
carries it (T).

**ROM addresses used as values — what a rebuilt ROM owes them.** With the image based at 0, `image +
VDI_MAP_COL` reads the 1987 table where it lies and `mouse_init` stores 1987 code addresses into RAM vectors;
both are right against this ROM and obligations on a rebuilt one. The census's scanner and its KINDS are
shared, `test/rom_data.py`'s, one census per component; `test/test_vdi_rom_data.py` enumerates every such use
in `src/vdi/` by file and KIND (a new one reds until listed): a TABLE outside the transcribed regions must
stay at its address or have every listed reference relocated; a CODE address (stored in or compared with a
vector, or handed on as a dispatcher's D0) must become the address the shipped routine is linked at; a
REGION_TABLE — inside a region a `.S` transcribes, `BLIT_EDGE_MASK_TABLE` in cpu_blit's for one — is read only
by that region's own C core, harmless exactly while the ROM build does not link it; a DISTANCE between two
addresses of one region survives relocation as it is. `test/test_aes_rom_data.py` holds `src/aes/` and
`include/aes/` to the AES's table, and also reads the other way — every instruction of the AES's ROM text
whose operand NAMES AES code (a fork function, a walker's routine, a vector start-up installs) is listed with
the routine that holds it and the band that ports it, and every pc-relative data reference of the text,
including the three that read an instruction's own immediate and the Line-F handler's write of its own movem
mask (CODE_BYTES); a new one reds. `test/test_boot_rom_data.py` holds `src/boot/` (B2): the OS header and the
device tables' defaults TABLE, the bare `rte` / `rts`, the bombs handler, the critical-error default and the entry's
`jmp $fc03b6` CODE, and the five linked handlers' ROM addresses CODE OFF TARGET ONLY.

`test/test_transcribed.py` holds the table to all of it — the make lists, every `.globl` of the
`.S` sources, the measured register sets, every core defined `TRANSCRIBED_CORE`, the list of C callers
read out of the m68k build and, in the shipped blob, each of those calls landing in its thunk — and every
transcription is pinned to the ROM byte for byte by one comparator (`transcription.assert_transcribed`)
under one spelling policy (`include/m68k_encodings.h`: an encoding GNU as would change is spelt as the ROM's
word, never excused). A battery declares each region it pins with `transcription.pinned_region(...)`, and
any test file that calls `pinned_region(` is imported to find them, whatever it imported the function as.

**An AES `.S`** goes through all of the above unchanged — a block of rows in the table, a file in
`src/aes/`, a battery pinning its region and registering its rows — under two constraints of its own:

* **Only Line-F-free hand 68000.** An Alcyon-compiled AES routine calls and returns through Line-F words
  (`$Fxxx`, THE AES DOOR above): transcribed, those would run the ROM's code through the handler's table
  from inside the blob, so it is not a byte-pinnable transcription. What qualifies is the hand-written
  utility layer (`rc_intersect` $fecd22, the optimize layer round it). A region may still carry another
  routine's Line-F words as bytes — the span from `rc_intersect` to the tails holds four — so long as no row
  entry's path executes one (`test_transcribed.py` reads the path off the oracle's profile over the row's cases).
* **The shared return tails in the SAME pinned region as their users.** The optimize layer's routines leave
  through `$fed066` (`clr.w d0; bra.s` to the `rts`) and `$fed06a` (`move.w #1,d0; rts`). Laid out in one
  region with its users (the `rts` at `$fed06e` included, so the span ends at `$fed070`), a user's `ble.w`
  to a tail is the ROM's own word and the byte pin holds it. Laid out anywhere else, every such branch
  becomes a `Relocated` displacement — the tails have no entry of their own to measure it from, and one
  into bytes no battery pins is refused by `assert_transcribed`. `test_transcribed.py` refuses a row whose
  path reaches a tail outside its region.

Measured on a scratch copy (never committed): `rc_intersect` $fecd22..$fed070 as a `src/aes/rect.S` of the
ROM's words, one table row, its core marked `TRANSCRIBED_CORE`, and a battery pinning the region and
registering its shapes through `vdi_fill`'s Alcyon frame caller — the pin, the `.globl` pin, the measured
register set (D2), ten `AES rc_intersect (.S)` rows at 1.00 and mechanism (T) over its C rows all went
through, and the `.globl` pin reddened with `src/aes/*.S` dropped from `TRANSCRIBED_SOURCES`.

**THE SWITCH is a third kind of `.S`** (`atari/target.mk`: `SWITCH_SOURCES`; `src/aes/switch.S`, `src/aes/irq.S`): the
hand 68000 that has NO C SPELLING — the process switch (dsptch, the mask brackets, gotopgm, savestate, switchto:
`$fe387c..$fe395b`), the interrupts' glue with drawrat and justretf (`$fed3be..$fed477`), and disp. Not table rows:
there is no C twin to exclude, and no thunk may stand over an entry that builds a frame from its caller's return
address; an entry carries the name the C calls (`aes_dsptch`), and the headers a source includes are assembler-safe
(`__ASSEMBLER__` guards in `aes/switch.h` / `aes/evsync.h`). `transcription.SWITCH_ENTRIES` is the kind's table —
`{entry: SwitchEntry(rom, bytes, exits)}`, its lengths derived from the addresses, `exits` the symbols of OUR build an
entry's bytes name where the ROM's name the ROM's — held to the sources' `.globl`s and to each entry's pin
(`test_aes_switch.py`, `test_aes_irq.py`). No entry reaches the AES's ROM text, and NO WORD OF EITHER BLOB NAMES A ROM
ADDRESS OF THE KIND (`test_aes_irq.py`: every even longword of the blob scanned; the ROM's own sites that still do are
a held list, `OWED_BY_ROUTINES_NOT_RECONSTRUCTED`, against the census of the ROM's code immediates — port one and
forget to re-point it, and the list reds). THIS IS THE PROJECT'S "C FIRST, `.S` WHERE C CANNOT MEET THE BAR" APPLIED
TO CODE THAT HAS NO C AT ALL: everything round it that can be C is C (`src/aes/evdisp.c`).
- THE BYTE-EXACT REGIONS are pinned like any transcription (`pinned_region` / `assert_transcribed`), a word that names
  code a `Relocated(ABSOLUTE, None, why, thunk=<symbol>)`: dsptch's `jmp` (our disp); the glue's three `jsr`s (local
  thunks that take its pushed WORDS into the C call) and its two fork functions pushed by value (our entries). A `jsr`
  of our own entry where the ROM's word named a ROM routine is spelt `M68K_JSR_LONG(entry)` (`m68k_encodings.h`: gas
  would shorten it to `jsr <d16>(pc)`).
- **THE `stream` KIND** — for a routine Alcyon COMPILED that must still ship as assembly (disp: savestate reads its
  frame through A6 and hands it back another stack, a contract no compiled function keeps). Its calls are Line-F
  words, which would run the ROM's code from inside our build: so it is declared `transcription.stream(lo, hi, symbol,
  {ROM address: CallWord(routine, symbol)})` and held by `assert_stream` INSTRUCTION BY INSTRUCTION — each Line-F CALL
  word named (the ROM's table entry must reach `routine`; ours is `jsr symbol`), each branch's displacement the ROM's
  target followed to where our stream holds it, every other instruction equal, no PC-relative addressing, a Line-F
  RETURN refused (end the stream before it and prove it dead), the symbol's size exactly the stream's. disp's six
  substitutions: savestate, disp_act, mwait_act, forker, idle, switchto — the two halves of the switch by their own
  entries, the four C routines through local thunks.
- WHAT A PIN OF THE KIND DOES NOT REACH IS HELD BESIDE IT: `aes_switch.vet_a_thunk` (a thunk's body, instruction for
  instruction: which C it calls, its argument slots, a word's sign extension) and `vet_laid_end_to_end` (the source's
  symbols tile its text; after the last, the assembler's fill and no instruction — an `rts` after a `.size` passed
  every pin before).
- A `.S` ENTRY WITH A REGISTER CONTRACT AND BY-NATURE MEMORY (the glue) has no Tier 3 row: `aes_switch.vet_the_glue`
  is its differential — the ROM's glue and each blob's over one machine with one register file (an arrival of the
  ROM's own interrupt code: `glue_arrival`), the private stack and a queued fork code held as what they are.
- **A CODE ADDRESS THE BUILD HANDS THE OS IS INSTALLED BY THE BUILD.** A routine that hands the VDI a routine's
  address by value (gsx_setmb_aes: vex_butv / vex_motv) keeps handing the ROM's until somebody re-points it — and then
  the `.S` that replaces the routine is dead weight, every guarantee proved of it is proved of code the shipped path
  does not enter, and no differential sees it (the host must store the ROM's address to stay exact). So:
  `ALCYON_ROUTINE(AES_ROM_<X>, aes_rom_<x>)` at the site (the host the ROM's address, the target ours), the six slots
  relocated at Tier 3 (above), the scan of both blobs, and one test of the shipped path END TO END — over the machine
  OUR gsx_init left, the ROM's own VDI mouse interrupt enters OUR glue and spends 0 cycles in the AES's ROM text.
- **THE DERIVED STACK CHECKS — a `.S` entry that calls C on a stack the ROM sized.** Byte-pinning the entry says
  nothing about the C it calls: GCC's frames are not Alcyon's, and a stack the ROM sized for its own (the dispatcher's
  640 bytes, the glue's 92 and 96) can be overrun by a build whose every differential is green — into the globals
  below it. A MEASURED depth is met by case choice (the first check here was asked of the one path that is not the
  deepest, and a frame 300 bytes deeper passed it). So THE DEPTH IS READ OFF THE BUILD (`aes_switch.StackReading`):
  every instruction of every function reachable from the entry, each one's effect on SP followed down every branch,
  each call's callee added under the depth at its site; a call through a register is the functions THAT REGISTER holds
  by value where the call is made (read back through its block to the load that reaches it; a function GCC spilt to
  a frame slot too); a `trap #2`'s depth is answered beside the bound, for the measured need under it; the reading
  REFUSES what it cannot follow, EACH SHAPE BY NAME — an instruction that sets SP it does not know, two paths that
  meet at different depths, recursion, A CALL THROUGH A POINTER OF THE MACHINE (read out of memory or handed in:
  followed only where its caller DECLARES what the pointer can hold — `THROUGH_A_POINTER`: forker's four fork
  entries, drawrat's two cursor routines; the declarations held to the snapshot), a register nothing loads, a trap
  other than `trap #2`, a jump through a table (READ since band 5 wave 3: below), a path that runs off a listed body. Held to the truth by runs (the
  reading's deepest trap is EXACTLY a run's; the glue's deepest path is its deepest case).
  SINCE BAND 5 WAVE 2 (a process's stack: `test/aes_stack.py`, `test_aes_stack.py`) the reading also FOLLOWS a frame
  pointer's `link` / `unlk` and `lea d(a6),sp`; the build's halt (`trap #7` ends a path); a routine that LEAVES its
  stack as a declared leaf (`leaves_the_stack`: dsptch, 30 bytes read off `switch.S`'s own listing and measured); a
  register's loads DOWN THE FUNCTION'S OWN PATHS, each slot of the frame its own place (so `aes_mn_do`'s A2 needs no
  declaration, and a call through an argument's slot is not a function spilt to a local's); a routine that calls
  what ITS CALLER hands it, read per call site (`calls_what_it_is_handed`: everyobj); a branch INTO another routine,
  from where it lands; an application's routine as a declared callee of no listing (ob_user: the `jsr` counted, and
  `deepest_to` says how far down it is entered); a DECLARED EXCEPTION WORD (`takes_an_exception`: gsx_mfsave's
  `$a000`, the bytes measured). And it REFUSES, by name: an instruction of no kind it knows, a word objdump does not
  decode (a Line-A trap, a Line-F call word) undeclared, SP set from anything but a constant, an `rts` off anything
  but the return address, a jump out under the function's own pushes, a call through a register one path never
  loads, a label listed twice. A PROCESS'S BOUND has four terms, each OF THE BUILD THAT SHIPS — our frames by chain,
  the OS under a trap BY VDI CALL with THE BLOB'S OWN VDI on our shore — handlers and raster engines (`os_needs`;
  below) —, the nest with the horizontal blank
  (`nest`: 252), and what an application's routine is left — and its findings are PINNED AS NUMBERS, the verdict
  among them ("N spare"; "over by N" while it was): a finding is asserted, never an expected failure (a strict xfail
  hid a 120-byte growth). `python test/aes_stack.py` prints the table; a pin that moves is re-pinned with the
  frame's or the call's name.
  SINCE BAND 5 WAVE 4 (slice S; rulings W4-R4, W4-R9) — THE START-UP AND THE SHELL (`aes_stack.start_up_reading`,
  the section "A BLOB'S OWN START-UP" of `test/aes_stack.py`): gem_entry is read ON ITS TWO STACKS — the first
  (`[$890e, $8994)`, 134 bytes) to the instruction where PD0's begins, PD0's from there — with seven shapes more: a
  declared run after which SP stands where it began (`ends_where_it_began`: Super); a stack's declared beginning
  reached again by a loop; a call to a ROM address no blob links (`out_of_the_build`: the desk door's five —
  and, since band 6 slice F4's prep, each built-in the blob's door enters AT A THUNK OF OURS, a flipped one, under that
  built-in's own name: `aes_stack.the_desk_door_of(elf)`, read off the build by `transcription.desk_door_thunked`. The
  desk's frames stand where the ROM's do, the door's pad under them, so they are not the start-up's whoever's code they
  are; without this the reading followed the thunk into the engine's C and refused it, "the stack reading does not
  follow `addal %d3,%sp`", measured on the private full flip);
  THE DESK DOOR'S PAD (`stands_sp_at`: SP stood at a declared place READ OFF THE ROM, put back from a register — a
  door that stood it anywhere else is an instruction the reading refuses; `entered_at_depth` says where a door's
  function is entered); `__DOS`'s return through a parked address; a body cut at its own return-site label and read
  on through it; a routine read per caller where one hands it a routine and another none (sh_find). THE ROM'S OWN
  START-UP is read the same way and HELD TO ITS BOOT on two disks. Two gates on the SHIPPED blob, bound and
  measured (the blob laid at the pre-init stop and entered at its own gem_entry, the blank disk: a labelled
  staging): THE FIRST STACK (88 of 134, the ROM's 84; no interrupt is charged — neither does the ROM's fit one) and
  THE ROM-DEPTH RULE (deskmain, dos_exec and the four built-ins entered exactly where the ROM enters them; the pads
  and the vet's margins pinned). `python test/aes_stack.py` prints the start-up's lines too.
  SINCE BAND 5 WAVE 3 (slice S; rulings W2-R5, W3-R8) the reading also reads:
  * THE OPCODE SWITCH'S JUMP TABLE (`jump_tables`): GCC's `cmpi.w #N,dn / bhi <default> / andi.l #$ffff,dn /
    add.l dn,dn / move.w (T,pc,dn.l),dn / jmp (T,pc,dn.w)` — ONE T in both operands, N + 1 words at T, each a
    sixteen-bit distance FROM T to an arm of the same body. The count is the guard's, THE WORDS ARE READ FROM THE
    BLOB'S BYTES (objdump decodes them as instructions: the listing's text there is noise, and that it falls back
    into step after the table is luck), the walk goes on at every `T + word` at the depth of the `jmp`, and no listed
    line inside `[T, T + 2(N + 1))` is ever walked. REFUSED BY NAME: a jump with no guard, a table word that names no
    instruction of the function, a branch that lands between the guard and the jump, a path into the table's words.
  * THE TRAP DOOR'S SHAPES (`src/aes/trapdoor.S`, the ROM's bytes): a `jsr (a0)` whose A0 a `movea.l #<entry>` loaded
    by value; a DECLARED instruction at which A STACK BEGINS (`begins_a_stack` — `movea.l 62(a6),sp`: the running
    process's own, the count restarted at what the machine keeps there) or IS LEFT FOR GOOD (`leaves_its_stack_at` —
    the way out's `movea.l 70(a0),sp`); a private stack begun by a declared instruction and left by a
    `movea.l <saved>,sp`, where the path ends as a glue's does (crit_err, ub_trampoline) and the routine is read as
    one that RETURNS; a routine that NEVER RETURNS — no path of it reaches a return (`StackReading.returns`: read, not
    declared) — after whose call nothing is walked; and a trap other than `trap #2` where it is DECLARED with the
    bytes it takes (`takes_an_exception`: GEMDOS's 50 bytes, the bell's 6, measured under the machine's handlers).
  * A READING IS ONE PER BLOB FOR THE WHOLE PROCESS (`aes_stack.reading`, `trap_reading`), so "what it has read" is the
    history of whoever asked it anything. ASK IT BY ENTRY: `functions_read(*entries)` / `read_as(*entries)` walk the
    calls under the entries named and answer the same whatever ran before (a test that asked "every function read so
    far" read 144 for 56 when another battery had read a VDI handler's frame in the same worker).
  A PROCESS THAT ENTERS BY `trap #2` — THE TRAP PATH (`aes_stack.trap_bound`, `calls_of_the_switch`,
  `measured_at_the_door`). An accessory's AES call runs on ITS OWN stack: the trap's handler, aes_entry, the marshal,
  the opcode switch and the arm of the call. The same four terms and the same verdict, beside the two stacks an
  accessory can have — PD2's 1,396 bytes (the first one, in the AES's static PD) and an allocated PD's 1,788 — and the
  two PRIVATE stacks of the door's neighbours: crit_err's 2,048 bytes and the 1,024 the desk allocates for
  ub_trampoline. The door's own 42 bytes above the marshal are read from the handler's AES arm by symbol where a blob
  links `aes_rom_trap2` (both do since slice T) and held to the ROM's own bytes read the same way
  (`the_door_listed`). BY THE CALL: each arm of the switch with the deepest its own frames go and the deepest of ITS
  trap sites — and no arm charged less than what EVERY call takes BESIDE the switch (`beside_the_switch`: the
  door's own calls, the marshal's copies in and back; a run of appl_init stores where the copies do, 2 bytes below
  its arm's own frames, which is how the term was found missing). MEASURED: accessories' own calls behind the
  blob's own door as linked (`trapdoor.S`: the shipped door since the narrow door flip), each blob's own VDI staged
  at the same stop, who ran by cycle profile, and every call's lowest
  store held to its arm's bound. THE FINDING, PINNED (STATUS, wave 3: the gate W3-R8): SINCE THE DOOR DIET THE
  SHIPPED BLOB FITS PD2 — every arm of the switch by the bound, 20 bytes spare at the worst (fsel_input: an icon's
  blit under the selector's watched button, 1,124 + the 252 nest = 1,376 of 1,396), and 128 spare on the deepest
  run measured (a window opened from an accessory: 1,016 + 252). It did not before it (over by 178 and by 70), and
  the bench blob's wind_open, which overflowed PD2 in the run itself, no longer does (1,210; over by 66 with the
  nest, 150 by the bound: reported, not gated). `test_aes_stack.THE_GATE_S_MARGIN` pins the 20: a frame added to
  the trap path is added against it. WHAT THE DIET CUT is in "The frame diet", below.
  AT A TRAP THE BOUND IS CALL BY CALL (`aes_stack.trap_sites`, `at_its_traps`; the frame diet, 2026-10-10). The
  deepest trap of a listing and the deepest need under a trap are different calls — a fill's and a text's — and
  charged together they are a call no path makes. So every TRAP SITE (a call, by a routine that does not hand an
  opcode on, of gsx_ncode / gsx_1code or of the trap's own routine) is charged ITS call's need: the opcode READ OFF
  THE LISTING at the call (`pea (N).w` before the image's push; an Alcyon caller's `move.w #N,-(sp)`), else what its
  function is DECLARED to ask (`OPCODES_DECLARED`: gsx_attr, gsx_tblt — held to the C body's own `VDI_ROM_*_OPCODE`
  names and to the listing's immediates), else THE WORST NEED OF ALL (pinned: gsx_xline's one sibling call). Every
  opcode a site can ask must be MEASURED on every shore (`THE_ROUTINES_BESIDE` runs the three calls no scenario
  takes on its own stack); an unmeasured one is refused by name. The coarse sum is kept beside it as a finding.
  The opcode is read ONLY where the listing says one: two pushes a branch chooses between, or a store into the
  opcode's slot after the push, is refused by the function's name (`_opcode_read_at`).
  WHOSE VDI RUNS UNDER THE TRAP IS A DECLARED MAPPING, AND HELD (`aes_switch.vdi_table_mapping`,
  `aes_stack.who_ran`). The C dispatcher calls the function its opcode's slot of the ROM's two tables names
  (`$fd372c`, `$fd37c8`: ROM data, so on a ROM-booted machine THE ROM'S handlers — for a pass every "need of our
  VDI" was theirs + the dispatcher's 32, and a v_gtext frame 100 bytes deeper moved no pin). The staging maps ALL
  71 slots to the blob's own handlers: a C handler through an image-only thunk laid in the staging's own band
  (`pea image / jsr / addq / rts`: the build's shape for a routine a table calls without an argument), a handler
  that ships as its `.S` directly on the shipped blob. A slot whose handler the blob does not link is REFUSED BY
  NAME; a test holds, per opcode priced, that the blob's handler is entered and the ROM table's entry never — the
  handler looked for being the one of THE OPCODE'S NAME (`the_handlers_named_for`: `VDI_ROM_<NAME>_OPCODE` ->
  `vdi_<name>`, off the symbol table), not the one the mapping's builder chose.
  THE LINE-A VECTORS ARE MAPPED THE SAME WAY (`aes_switch.linea_vector_mapping`, `aes_stack.engines_ran`). A
  handler that ships as the ROM's instructions reaches its raster engine through a longword of RAM — the ten the
  boot fills from the ROM's CPU set (`vdi/linea.h`, LINEA_VECTORS) — and on a ROM-booted machine those name the
  ROM's engines: with only the 71 slots mapped, the blob's handlers ran THE ROM'S raster code. So on the blob that
  ships its transcriptions each vector is mapped to the blob's engine of the ROM routine's own name
  (`LINEA_ROM_CPU_BLIT` -> `linea_rom_cpu_blit`), vetted to hold the ROM's first, REFUSED BY NAME where the blob
  has none — the console's four declared left. THE BENCH BLOB'S VECTORS STAY: its C calls each engine's twin by
  name after `require_cpu_routine` has checked the vector holds the ROM's, and a vector repointed there halts.
  `engines_ran` holds both: under no opcode priced is an engine of the ROM's entered, and the blob's own are.
  A NEED IS A LOWEST STORE; THE VERDICT CHARGES THE BOUND ON SP (`unstored_runs`, `unstored_under`,
  `needs_bounded`): every allocation of the listing nothing is stored under is found — `lea -N(sp),sp`, `subq`, a
  `link` ON ANY ADDRESS REGISTER — over EVERY instruction the listing holds, whatever labels it (`listed_runs`: a
  body the symbol table does not size is scanned like any other). "Stored under" is read DOWN THE STRAIGHT LINE: a
  push, a `pea`, a call or a store to `(sp)` before a branch, a return or SP raised; each instruction on that line
  goes through the reading's own `stack_effect`, which refuses one it does not know. The ones a run of each opcode
  REACHES are found by stops (chunked: the oracle's door holds 64; every `trap #2` is a stop too, so a place is
  armed again for the next call), and THE LARGEST is added to that opcode's need — the copy-raster's 76 bytes of
  locals under the two blits, the line's and the fill's 20. The dispatcher's stack carries the same term
  (`test_aes_evdisp_model.py`: 0 under its five calls). NOT bounded, and said in the report: the BIOS under
  `trap #13`, and the vectors an application or the machine owns (USER_TIM / BUT / MOT / CUR).
  THE PRECONDITION of every need: the workstation's attributes as the AES leaves them (an application's text
  effect or line width on the physical workstation deepens the AES's own calls there, on the ROM as on ours).
  THE GATE IS THE SHIPPED BLOB; the bench blob's bound is pinned and printed beside it, and gates nothing.
  WHAT AN INTERRUPT NEEDS ON TOP IS MEASURED TWICE: the ROM's own handlers from their vectors (`interrupt_needs`,
  kept by content — cold-sweep a mutant of it) and THE BUILD'S OWN ENTRIES (`our_interrupt_needs`: what a ROM that
  ships installs); and the OS under a trap twice too — the ROM's VDI and OUR C VDI linked under the trap
  (`our_loop_run(our_vdi=True)`). A check that adds THE ORIGINAL's handlers to OUR frames passes a build that ships
  its own, and for a wave it did: with a C body under each entry (a pushed image pointer, a `jsr` and GCC's
  register save) ours needed 192 / 188 / 152 for the ROM's 140 / 140 / 100 — 356 + 344 = 700 of 640. The entries
  are the ROM's own instructions now (`src/bios/isr.S`: "What ships as the ROM's own instructions") and the two
  measurements are equal — ONCE EVERY ARM IS MEASURED: the first equality counted eight ticks none of which injected
  a key repeat, and the tick that injects Alternate + an arrow (a mouse packet, under timer C) was 196 through a
  thunk into C for the ROM's 144. `_needs_measured` takes the worst of a handler's arms now, the injecting ticks
  among them, each state made by the handlers' own runs: 140 / 144 / 100 on both shores — with the horizontal
  blank's 8 under them (`aes_stack.nest`: 252) the dispatcher's bound of 292 is 544 of 640,
  held on both blobs with the build's own VDI handlers under its trap
  (before the frame diet, 2026-10-10: 356 + 244 = 600); 78 / 60 / 46 of 92 / 92 / 96. A recompile that deepens any frame on a path — one no
  case runs as on the others — reds by name.

**THE TRAP DOOR is a fourth kind, the switch's sibling** (`atari/target.mk`: `TRAPDOOR_SOURCES`; `src/aes/trapdoor.S`,
band 5 wave 3): `trap #2`'s handler, its way out and the desk's G_USERDEF door (`$fe3ea6..$fe3f5d`, byte-exact but
for five longwords — the mask brackets' four `jsr`s and aes_entry by value) and gemsuper's aes_entry as a `stream`
(three call words: the marshal's thunk, `aes_dsptch`, the way out). The ROM's bytes, no C twin, no table row, no
bar: an exception's entry that parks the program's registers on the USER stack and leaves for the process's own,
and a way out that drops every frame above it BY A CONSTANT — which is why aes_entry cannot be C (Alcyon's
`link a6,#-4` and one longword of local are what the constant counts). `transcription.TRAPDOOR_ENTRIES` is the
kind's table, the switch's row type; `test_aes_trapdoor.py` holds its pins, its symbols end to end, its thunk, and
what is dead.
- **INSTALLED BY THE BUILD'S OWN TAKES SINCE THE NARROW DOOR FLIP.** `gemdosif.S`'s install_trap2 and retake store
  THIS handler (their operand is `aes_rom_trap2`, two `Relocated` of their own pin), and so do their C twins on
  target (`ALCYON_ROUTINE`): no word of a blob names the ROM's door any more
  (`test_no_word_of_a_blob_names_the_rom_s_door…`), and no `.S` names a ROM routine the build has a body of
  (`test_aes_rom_data.py`: the list that excused the two sites while the door was linked and not installed is gone).
  It stays a kind of its own in `atari/target.mk` (TRAPDOOR_SOURCES): wave 4's full flip landed and merged nothing
  into the switch's kind (`target.mk` is unchanged by it).
- **ITS PRICE.** No call and return exists, so no table row: the door's own cycles on one round trip are pinned PER
  SELECTOR by its own battery, at a program's own trap on both blobs (`test_aes_trapdoor_rows.py`,
  `THE_DOOR_S_PRICE`: 856 against the ROM's 814 for selector 200, 730 against 758 for 201 — the ROM's count without
  its Line-F handler's three passes, so an upper bound: 1.05, 0.96), and the same instructions are inside every
  accessory's turn the table prices. `THE_CENSUS` there says how each routine of the door and the loader is held at
  Tier 3: rows of the table, a ratio its battery pins, or one of three reasons — NEVER RETURNS (the Pterm arm,
  gotopgm: checkpoints), RUNS A PROGRAM (dos_exec: priced over a scripted Pexec alone), NO MACHINE (ub_trampoline's
  arrival, the cartridge's loader).
- **A TRANSCRIPTION'S OWN CALL OF A ROUTINE NOT RECONSTRUCTED YET** stays the ROM's word: ub_trampoline's
  `jsr $fde844`, the desk's draw code (band 6). It is the one `jsr` of a build into the AES's ROM text, so the
  door rule that derives "no `jsr` enters the AES's text" carries it BY DECLARATION —
  `tier3.ROM_CALLS_OWED_TO_A_LATER_BAND`: `{the ROM routine: (the one function that calls it, why)}` — held to
  exactly one site inside the function named, on both blobs, and to a routine that is no door entry and has no body
  of ours (`test_tier3.py`). It is a census entry too (`test_aes_rom_data.py`: `trapdoor.S`, CODE).
- **WHAT A PROGRAM GETS BACK FROM A TRAP, as the ROM has it**: D1-D7 and A1-A6, its stack pointer and its frame's
  status word; D0's low word 0. NOT A0 — the handler takes the user stack pointer into A0 before it parks the
  registers, so A0 comes back holding that pointer. And D0's HIGH WORD is set by nobody: on the ROM the last
  longword Alcyon's code moved into D0 on the caller's path (or the program's own where the arm moves none), in a
  build GCC's — A DECLARED DIVERGENCE (STATUS), measured and explained in `test_aes_trapdoor_rows.py`, declared per
  case and per blob and refused where not needed.

**GEM'S START-UP is a fifth kind, linked and not entered** (`atari/target.mk`: `GEMSTART_SOURCES`;
`src/aes/gemstart.S`, band 5 wave 4): gem_entry and gem_gemdos_call, ONE pinned region `$fd9eca..$fd9ffb` with SEVEN
relocated operands — the handler it copies, three `jsr`s (rom_rsc_init through an image-only thunk, size_theglo,
`aes_rom_gem_main`: a `.S` that calls C) and the three `lea`s of routines stored BY VALUE (justretf, the tick glue,
ub_trampoline) — and THE LINE-F HANDLER'S COPY as data, `$fee8c2..$fee925`, 100 bytes with NO relocation: the
handler's `movea.l #$fee900` stays the ROM's call table, so from deskmain's entry on the desk's AES calls are the
ROM's on both shores (ruling W4-R3). `.S` because C cannot express it — the program's entry, no caller and no
return, its stack loaded twice. `transcription.GEMSTART_ENTRIES` is the kind's table; `test_aes_gemstart.py` holds
the pins, the operands against the ROM's own list and the census, the symbols end to end, the thunk — and A GATE OF
THE BUILD'S LAYOUT: the usable-disk word `$8992` is the top of gem_entry's first stack, so what the `#E` reader and
ldaccs test there is the low word of a CODE ADDRESS of gem_entry's own stretch on that stack (size_theglo's return,
or a PC an interrupt found there): no instruction of the stretch may link at a multiple of 64 KB, or the build
boots as from an unusable disk. gem_gemdos_call has (T) cases of its own (linked, not bound: its callers are band
6's). gem_entry IS ENTERED BY THE OUR-BOOT MACHINE (slice B: `booted(..., laid=AT_GEM_ENTRY)`, A LABELLED STAGING —
below) and by the stack battery's measured start-up (`aes_stack.our_start_up_run`: its own lay of the same blob);
it has NO ROW of its own (NEVER RETURNS) — gem_main's, the reader's and the shell's stretches begin inside its run.

**THE LINE-F CALL TABLE OF OURS is a sixth kind: GENERATED, linked and — since band 6's slice B0 — BOUND** (`atari/target.mk`:
`LINEFTABLE_SOURCES`; `src/aes/lineftable.S`, band 6 wave 0). No ROM instruction and no row: 658 longwords for the
ROM's table `$fee900..$fef347` and one thunk a C core. Each entry has one of three verdicts, derived from the ROM's
own table bytes and the build's symbols: OURS NATIVELY (82: the entry of a byte-pinned `.S` routine or an Alcyon
entry — the longword IS the routine), OURS THROUGH A THUNK (337 entries, 299 thunks: a C core with a declared Alcyon
signature) or THE ROM'S own longword (239: band 6's routines, and sh_main / sh_cmd by a declared exception —
`linef_table.ENTERED_BY_OURS_ALONE`). A THUNK is entered over the ROM caller's own frame and pushes it again as GCC
reads it: the arguments LAST FIRST, a word sign-extended through A0, a longword as it is; then, for a core that
takes one, the caller's return site (re-read from where the thunk's own return address now lies); then the image
base `pea (0).w`; `jsr` the core; drop what it pushed; D0 as the core left it. THE FILE IS CHECKED IN AND HELD EQUAL
to the generator's text by `test_aes_lineftable.py` — regenerate it with `python bench/linef_table.py`, NEVER edit
it — because kit.mk sweeps `src/*/*.S` when make reads the makefile and the census and the build contract read the
sources at import. BOUND SINCE BAND 6's SLICE B0 (ruling W6-R1; `linef_table.PENDING_BINDING` retired): the
operand of the blob's own Line-F handler copy (`aes_rom_linef_handler + $16`) is gemstart.S's EIGHTH RELOCATION,
`aes_linef_table`, and gem_entry's copy carries it to `$cc24` on every machine of ours; the relocation registry has
the table's kind (`aes_event.LINEF_TABLE_SLOT`: `{$fee900: aes_linef_table}`, mapped AT A RUN'S ENTRY, proved by
gem_main's stretches), THE DOOR its eighth part (nine longwords), and `tier3.code_relocations` maps it. So the ROM's
desk — each routine of it until that routine flips — calls OUR AES through the table and parks through our
dispatcher: its turn is a turn of ours priced as an accessory's (W6-R7, `aes_desk_turns_pinned.py`), the door
takeover differs from the ROM-booted machine in five by-nature classes (`aes_ctlmgr.the_bound_desk_s_classes`;
GEMDOS's own stack among them: the VDI door's window ($100) and, below it, as deep as the comparison's ROM run stored
— its write ledger, no deeper than the file system's $300, read off the run; Tier 3 hands no ledger and keeps the $100), and
a row's two runs are entered with THE DESK'S LIVE FRAMES laid as the ROM's (`aes_ctlmgr.lay_the_desk_s_live_frames`,
a labelled staging: the dead locals the takeover leaves) and compared byte for byte where they end
(`tier3.vet_the_desk_s_live_frames`) — read over the desk's text LESS ITS FLIPPED ROUTINES' (`aes_ctlmgr.the_desk_s_text`:
a flipped binding's frame is its build's own), and BUT FOR ONE CLASS BY NATURE (band 6 slice H2): the evnt_multi
binding's out words copied from answer words no store reached, observed at each run's copy-out and excused only where
BOTH runs copied residue and each end still holds what it copied (`aes_ctlmgr.residue_where_the_runs_end`). THE FIRST DISPATCH of a row from an idle — the ROM's dispatcher's loop, its
Line-F callees ours — is a line of its own, held to the bar. The tests that once reached the table through a staged
`$cc24` (`test_aes_lineftable.py`) now enter it through the registry's own lay: every thunk read off the
blob's bytes against its signature; 292 thunks and 51 native routines ENTERED by their routine's own registered
case (the ROM's call word → the ROM's handler → our table → our entry) against the ROM's own run, who-ran read over
the WHOLE ROM GEM text (0 cycles); the rest listed UNENTERED by name with the reason. A ROUTINE WRITTEN, LINKED AND NOT
FLIPPED (band 6 wave 1a): a C core with a declared signature would be thunked, so the generator keeps its entries THE
ROM'S by a declared list, `linef_table.LINKED_AND_NOT_FLIPPED` (each unit an `.update` of its own names) — held by a
test of its own (`test_aes_lineftable.py`: exactly the units' names — a per-unit table of counts, 159 since band 6 wave
1b, 202 + 1 since wave 2's userdef draw held in `LINKED_HELD_NO_TABLE_ENTRY`, 214 + 1 since wave 4, 0 since band 6 slice F4 — each declared and linked, none a native
entry, none in ENTERED_BY_OURS_ALONE, none with a registered row) and by
the ledger's `## Linked, unbound` section
(`test_status.py`); a routine leaves the list at its flip, and the generated file's diff is that flip's record.

**THE DESK'S BIOS DOOR — A ROW OF THE TRANSCRIBED TABLE since band 6 slice F1** (`src/desk/trp13.S`; band 6 wave 1a's
fix pass wrote it as a seventh kind, `DESKDOOR_SOURCES`, a transcription in waiting — retired at the flip). trp13
`$fee478` is trp14's sibling — four hand instructions over whatever frame its caller pushed — and its C twin
(`aes_trp13`, `src/desk/deskleaf.c`) measured over the bar (+214 cycles a call: 1.355 / 1.253 / 1.053 at its three
arrivals), so it ships as the ROM's sixteen bytes: `include/transcribed.h`'s `ENTRY(aes_rom_trp13, "d2 a2")` (the BIOS's
contract), listed in `atari/target.mk`'s TRANSCRIBED_SOURCES from `src/desk/` (the file not moved: a move reorders the
link), the table's two entries for `$fee478` NATIVE. Its `.S` is held through the transcription relation to the ROM's
door at the hands' three arrivals over the machine's own BIOS — the same cycles on both shores, its three rows at 1.00
(`test_desk_leaves.py`); the twin stays verified and unpriced. On the shipped blob the C callers (drive_check, Format,
the copy) reach the `.S` through the generated `aes_trp13` glue thunk, whose `jsr` makes the `.S` park THE GLUE'S
return in AES_BIOS_RETURN `$95ae` — trp14's class, declared (R9's kind) and pinned: only trp13's own two instructions
name that longword; the thunk itself is held against the ROM's door by a shipped-blob differential at the same three
arrivals (`test_the_shipped_glue_into_the_door_is_held_to_the_rom_s_door`).

**THE DESK DOOR — how the shell calls what is still the ROM's** (`include/aes/deskdoor.h`; `src/aes/shell.c`: sh_main,
sh_cmd; band 5 wave 4, ruling W4-R4). Six calls leave the shell: the ROM's deskmain and the desk's four built-ins
(show a file, print, format, copy a disk: band 6's — the ROM's own addresses until slice F4, the table's own thunks since) and dos_exec (ours).
- **THE ROM-DEPTH RULE.** sh_main runs on PD0's stack for the whole session, so its frame and gem_main's decide
  where every frame of the desk lies, and dos_exec parks the process's stack pointer 64 bytes under the SP it is
  entered with. At each of the six the door keeps our SP in a callee-kept register, STANDS THE SP WHERE THE ROM'S
  STANDS (`DESK_DOOR_SP_IN_SH_MAIN` `$a368`, `DESK_DOOR_SP_IN_SH_CMD` `$a356` — derived in the header from the
  ROM's own `link` / `movem` frames, `_Static_assert`ed, and equal to the one figure measured on a boot: deskmain
  entered at `$a364`), lays the ROM's frame, calls, and puts ours back. THE PAD is the gap between our SP and the
  ROM's, taken at run time — never a number of a file.
- **THE VET AND ITS HALT.** Before it stands the SP the door checks that ours is on PD0's stack and at or above the
  ROM's with the call's own argument slot left free; else `trap #7`, the build's halt. A build whose frames run
  deeper than the ROM's HALTS at the call; it is never served on a shifted stack. CONSEQUENCE: a run of sh_main or
  sh_cmd on any other stack than PD0's halts at its first door.
- **WHY sh_main's BODY IS ONLY ITS LOOP AND ITS DOOR CALLS**, and the two `FRAME_DIET` marks: GCC's first sh_main
  was 30 bytes deeper than the ROM's (eleven saved registers). The steps of a pass are routines of their own whose
  frames are gone at a door; `no-defer-pop` keeps an earlier call's arguments from standing under one. THE FIGURES
  (read and measured, `test_aes_stack.py`): sh_main entered 16 below PD0's top (the ROM's 32), 32 down at its doors
  (58), sh_cmd 52 (76) — pads 26 / 24, the vet's margins 26 / 22 / 20.
- **ONE SITE EACH, DECLARED**: the door's ROM routines are `tier3.ROM_CALLS_OWED_TO_A_LATER_BAND`
  entries — deskmain alone since slice F4 (the four built-ins' entries went with their flip; ub_trampoline's with N18) — the rule "a call from C reds" is "a call from C outside the desk door reds".
  `test_aes_shell_door.py` reads the door's steps at each site off both blobs.
- **A FLIPPED BUILT-IN IS ENTERED AT THE TABLE'S OWN THUNK** (band 6 slice F4's prep, ruling O2). The door's two
  built-in shapes paste the routine's addrs.h NAME into `DESK_DOOR_BOUND_<name>` — where the shape's macro is spelled,
  so the name is never expanded to an address first. That name is bound by `include/aes/lineftable.h`, which
  `bench/linef_table.py` GENERATES with `lineftable.S` (`test_aes_lineftable.py` holds both equal to the generator):
  the ROM's routine while the table leaves the built-in the ROM's, THE TABLE'S OWN THUNK once it is thunked — that
  thunk then a `.globl` of the table's source, the one named exception `transcription.vet_the_table_s_globls` admits
  (`DESK_DOOR_THUNKS`). One declaration moves the table and the door together and no thunk is copied; a torn state
  (the table ours, the door the ROM's) cannot be generated, and the harness refuses one by name where it reads a
  binding (`aes_desk._bound`). SINCE SLICE F4 ALL FOUR ARE: the header
  binds each to its thunk, `test_aes_shell_door.SITES` names the thunks, and the four `.globl`s are the table's.
- **deskmain IS BOUND THE SAME WAY SINCE W3b's PREP** (the orchestrator's O2): sh_main's bare call `jsr`s
  `DESK_DOOR_BOUND_##routine` of its shape `desk_door_bare(image, AES_ROM_DESKMAIN)` (the built-ins' form) — the
  generated header's `DESK_DOOR_BOUND_AES_ROM_DESKMAIN`, the ROM's routine
  while `linef_table.DECLARED_NOT_LINKED` holds it, the table's thunk `linef_to_aes_deskmain` once flipped (a
  `.globl`: `transcription.DESK_DOOR_THUNKS` names it, `DESK_DOOR_CALLERS` says whose door). The objects are
  byte-identical to the bare `jsr 0xfe272e` until then.
- **deskmain's door enters OUR deskmain since W3b's flip**: `DESK_DOOR_BOUND_AES_ROM_DESKMAIN` is
  `linef_to_aes_deskmain`; on the shipped blob sh_main's door is `move.l #$a368,sp; jsr linef_to_aes_deskmain`.
- **OFF TARGET** the five routines cannot run: the call leaves through the hook `recreate_call_desk_door`, keyed by
  the routine's ROM address (unbound, a door reached fails the run by name). AT TIER 1 THE ROM'S SHORE IS ANSWERED
  THE SAME WAY — "a ROM routine answered at its entry through a staged Line-F table" (`test/aes_shmain.py`): a RAM
  copy of the ROM's call table with the five entries pointed at recording stubs, and the one operand of the
  handler's RAM copy pointed at it; no ROM byte changes. And GETREZ WHERE A RUN SWITCHES is a staged `moveq / rte`
  trap on the ROM's shore and Getrez's own C core over the shifter byte seeded in the child (the scheduler's
  harness declares no I/O byte). Each a LABELLED ARGUMENT CLASS in the row's name; slice M's SERVED DOOR
  (`aes_boot.served`) is the same idea on a booted machine, by a stop.
- The cartridge's program (`cart_exec`, `$fed5c2`) halts by name on both builds (ruling W4-R12).

**An ALCYON ENTRY `.S` is glue, not a transcription.** When AES C hands a routine BY VALUE to ROM-shaped code that calls it
the Alcyon way — draw_change passing newrect to everyobj (`$fec146`), newrect passing mkrect — the host case binds the ROM
address to the C core, but on target the value must be our own routine: the ROM's would run the ROM's AES code inside our
build, which the (V) bench refuses by name, and a rebuilt ROM would not hold. `src/aes/wmupdate.S`'s `aes_newrect_alcyon`
repacks everyobj's 10-byte Alcyon frame into the GCC call (the image base, then each word sign-extended into its slot) and
enters the C core. (ob_draw's walk with just_draw, the first of the kind, has no entry since the door diet: ob_draw holds
the walk as its own body and calls just_draw as C calls — `src/aes/obdraw.S` is gone.) It has no ROM
bytes and no row of `include/transcribed.h`: `atari/target.mk` lists it as ALCYON_ENTRY_SOURCES, filtered out of
TRANSCRIBED_SOURCES so the transcription `.globl` pin stays exact; Tier 3 counts its cycles as glue (`bench/tier3.py`'s
ALCYON_ENTRIES, T→G, like a generated thunk); and `test_transcribed.py` pins its `.globl`s to exactly that list, outside the
table. No host surface sees it, so its mutants are judged by Tier 3's second differential.

**A `.S` THAT LEAVES ADDRESSES OF ITS OWN TEXT IN RAM — mapped through the relocation registry, never dropped**
(`src/aes/gemdosif.S`: pgmld, band 5 wave 1). pgmld reaches `__DOS` by `bsr`, so the return address `__DOS` parks
(`$8c22`) is a site inside pgmld, the command tail it hands Pexec is the address of a zero word of its own text, and
`__DOS` leaves by `jmp (a0)` with that site in A0: the ROM's addresses on one shore, the `.S`'s own labels on the
other. A transcription row drops nothing, so they are RELOCATED: `aes_event.TEXT_SITES` (a member of
`CODE_RELOCATIONS`: the ROM address ↦ the local label of the `.S`, mapped where our run ends) and, for this kind
alone, the register file too (`tier3.map_registers`). A battery whose staged trap RECORDS such an address declares
the longwords of its ledger that can hold one (`aes_event.declare_text_site_slots`, in the recorder's own module:
`test/aes_gemdosif.py`). The mapping is in force ONLY FOR A RUN THAT CAN PARK A SITE — the `.S` entry's own, and a
declared C caller's on the shipped blob (`aes_event.TEXT_SITE_CALLERS`: `("aes_sndcli",)` SINCE BAND 5 WAVE 3 — the
accessory loader's sndcli is pgmld's first C caller, so on the shipped blob `aes_pgmld` is now the generated thunk
into `gemdosif.S`, which parks the build's own sites; its pair is in
`transcription.C_CALLERS_OF_TRANSCRIBED_CORES` — the table `test_transcribed.py` holds to the build's call graph
and the thunks are generated from — and the two must name the same callers: `test_aes_pgmld.py` reds while they
disagree. The mapping is FIRST APPLIED on a caller's row at the door flip: the loader has no blob row yet). A
register our run leaves holding the ROM's own site is refused by name before it is mapped, as a slot is.
To add a site: a local label in the `.S`, a row in `TEXT_SITE_SYMBOLS`, the slot if RAM holds it.

**THE DISPATCHER'S SAVE WORD IS COMPARED — but for ONE BIT on a row that DECLARES it**
(`aes_switching.THE_X_FLAG_ALONE`, `SwitchingRow.x_flag_differs`). dsptch pushes its caller's status register and
switchto parks the SR it is entered under: where a yield comes after arithmetic of the caller's own, the X flag in
`$8995` is the compiler's — Alcyon's in the ROM, GCC's in a build (the desk's rsrc_free binding where GEMDOS frees
the block: `$00` against `$10`). Measured over the registry, 294 of 298 switching runs hold the byte equal, so this
is NO kind of every row's: the two rows that need it declare it, the table prints the line under those two, and
nothing is left out of the compare — Tier 3 flips that one bit in the image our run leaves and compares the byte
whole. So N, Z, V, C and the system byte `$8994` stay compared; a declaring row whose bytes are equal without the
flip (a declaration it does not need) is refused; a non-declaring row whose X differs is refused like any byte.

**CALL ORDER ACROSS THE DOORS — `test/aes_trap_order.py`.** A routine that makes several calls out leaves an image
that says nothing of their order where they commute in memory (a buffer freed before or after the workstation
closed; a vector stored before or after the Setexc beside it). `aes_trap_order.on_both_shores(tier3, bench, row)`
measures a C row with BOTH runs watched at the four trap handlers (`trap #1`, `#2`, `#13`, `#14`: where the vectors
point, the same addresses on both shores) and answers two `TrapOrder`s — `names()` the `(trap, function)` list in
the order taken, `held(nth, witness)` what a witness longword held at the nth call (by default the two vectors GEM
takes, what it saved of each, and the mouse's hide count). Assert the ROM's list against what the source says, and
ours equal to the ROM's (`made`). It stages nothing and moves no cycle; it needs a Tier 3 row, so it is a surface of
the blobs, not of the host: THE HOST BUILD'S CALL ORDER IS HELD BY NOTHING (it takes no trap — its doors are hooks
and direct C calls), and is the same C the blobs are built from. The handlers are read BY VECTOR: a machine that
stages one stub behind two vectors is refused by name.

**A RECORDING, SCRIPTED TRAP PER VECTOR — `test/aes_gemdosif.py`'s `Recorder`.** For a routine whose GEMDOS (BIOS,
XBIOS) calls are the claim: the vector pointed at a staged 68000 handler that records each call's function word and
ITS FRAME'S OWN BYTES (never what lies above them on the stack: that is the caller's, and differs by nature), the
longwords the glue parked at that call, and answers the next longword of a script; `twin()` is the same effect on
the host. A routine that also SWITCHES binds it in its Tier 1 fork by `SwitchingRow.child_doors`. A handler's
instructions are cycles in both columns of every row recorded through it — keep it to what the glue itself parks.

**A CASE WHOSE FAILURE WOULD END THE SUITE GOES FIRST, IN A CHILD.** A host twin that halts by name, or walks a wild
pointer into the bus guard, takes pytest down with it: a mutant that does so is counted ABNORMAL, not killed. The
case that would catch it is run once more through `aes_event.refusal` (a child: its return code and what it left)
and placed BEFORE the in-process cases of its file (`…__held_in_a_child` in the batteries of band 5 wave 1).

### The ROM's size — `make romsize` (`tools/romsize.py`, `test/test_romsize.py`; `make gates` only, R-SZ-10)

The composed ROM must fit its 192 KB. `make romsize` builds every shipped source at -O2 and -Os into `build/romsize/`
and writes `report.txt`.
- **Build.** The Makefile's own flag variables, only the `-O2` swapped. The main set is linked with `--gc-sections`,
  every global a root but the transcribed C cores. Products are sized from their objects.
- **What the report gives:**
  - the ROM's region budget from COMPONENTS.md;
  - the ROM bytes our code still needs, each class apart: data read in place, ROM code named as a value, installed
    vectors, the unported spans and the ROM entries called in place;
  - BIND's adapters, as a separate estimate;
  - Ghidra's wide extents;
  - the totals, and the top C units by bytes over the ROM's.
- **Where it runs.** It reads Ghidra's function bodies from `../out/hw_scan.tsv`, which is local and made by
  `tools/hw_scan.sh`, so it runs in `make gates` and not in `make test`. The gate sets `ROMSIZE_GATE=1`; under it
  `test_romsize.py` runs, and fails on a missing report.
- **The ratchet.** The -Os over-figure is held to a RATCHET: a change that grows it raises `RATCHET_OVER` in the same
  commit, and a wave that shrinks it by more than the slack lowers the number.
- **Rebuilds.** The compile follows the source list too (a stamp rewritten only when it changes), so a deleted source
  rebuilds it.

## How the suite is spread over the workers

Every run under xdist is distributed by `--dist worksteal`: `test/conftest.py`'s `pytest_configure` sets it wherever
the command line names no `--dist` of its own — so `make test`, `make guarded` and every `PYTEST_ARGS=` override
(`-n4 -k fuzz`) get it, a run that asks for another mode keeps its own, and a run with xdist off (`-p no:xdist`, a
mutation sweep's) is left alone. It is not a makefile `PYTEST_ARGS`, which an override would replace. xdist's default
`load` hands each worker a contiguous run of tests up front, and this suite's cost is not even: one file of whole
file-selector sessions is seconds a test where most are milliseconds, so one worker ran it alone while the others
idled. `worksteal` lets an idle worker take the tail half of the longest queue.

`test/conftest.py` also fixes the COLLECTION ORDER worksteal acts on. A session is derived once per PROCESS and its C
runs in one child per process, shared by that session's cases; collected in pytest's own order (every session through
one test function, then every session through the next) the cases of one session are a file apart, and a steal sends
the far ones to a worker that derives the session again. So the cases of one session are collected back to back, where
the first of them stood. WHICH cases are one session's is the battery's to say, by the marker `collected_with`: on a
test (`collected_with(name)`) or on a module (`pytestmark = pytest.mark.collected_with(by=function)`, a function of a
case's parameters answering its group, None for a case that is no session's). Four batteries declare it (`test_aes_evmulti.py`
by its case's name, below): the file
selector's sessions (`test_aes_fs_input.py`), its priced sessions' cases (`test_aes_fs_input_rows.py`), and Tier 3 —
a sliced session's rows, companions and partition test (`test_tier3.py`). Nothing is added, removed or renamed — the
same items and ids, reordered inside their own module. `test/test_conftest.py` pins both: the distribution on real
runs of xdist, the order on each battery's own declaration.

A BATTERY'S MEMO IS BOUNDED AND ITS TESTS ARE GROUPED. A result holds the images its run left, sixteen megabytes each:
a `functools.cache` over a table of cases was TWO GIGABYTES a worker (ev_multi's battery, 93 results), and with no
grouping a steal handed the tests of one case to other workers, each of which ran the case again (1.8 times over under
`-n 8`). `test_aes_evmulti.py` keeps the last three cases (`lru_cache`) and collects the tests of one case back to
back (`pytestmark = collected_with(by=<the case's name>)`; a test that reads one case by a literal name is marked
`of_the_case(name)`), so a steal splits a case's tests at one boundary and no worker runs a case for one test of it:
2,100 → 587 MB, and with the two steering levers 36 → 7 CPU-s warm. Measure a new battery's peak RSS and its ROM runs
under xdist against serial before it lands.

## ROM-only derivations kept on disk — `test/derived.py`

A battery's machines are DERIVED — the ROM's own runs: a scenario watched at a layer's entries, a file-selector
session over the staged disk, the one run that says whether a row's routine stores the Line-F mask word. A
derivation runs no line of the reconstruction, so every process of a run made the same ones again: 25 CPU-seconds
of every process's import (each xdist worker of both suites, and the bench). `@derived.kept` keeps a derivation's
answer under `kept/derived/` (beside build/: "The store", under `make gates`) and serves it to any process that
asks the same question.

A STALE ANSWER CANNOT BE SERVED, because "the same question" is CONTENT. WHAT KEYS IT:
1. THE TREE — the digest of every file a derivation could read or be made by (every `test/`, `bench/`, `tools/`
   Python file, every header and source, `aes_map/`'s decoder, the kit's Python and the workspace tools it imports,
   its oracle library, the ROM, the boot snapshots, the makefiles, and the candidate `.so` AS THIS PROCESS LOADED
   IT), with the interpreter's version and whether it runs its `assert`s (`-O`): any edit, a comment's included, is
   another tree. THE PROJECT'S `names.txt` IS ONE OF THOSE FILES (`derived.PROJECT_INPUTS`): a `cmt` added by a
   docs pass makes the next run derive cold, and a run in flight when it is edited loses the cache for the rest of
   its life — edit it before the suite run whose time is to be quoted, never during it;
2. THE BASE IMAGE in force (`harness.set_base_image`: the sweep over other captures derives for itself);
3. THE DERIVING FUNCTION, read as a value (two closures of one `def` are two derivers);
4. ITS ARGUMENTS BY VALUE — tuples, named tuples, a function by its code, defaults, attributes and what its closure
   holds; a schedule (`aes_event.Waits`) by what it says it is asked about (`derived_content`); a machine's POKES by
   the image they make — runs that do not overlap in address order, runs that OVERLAP in the order they are laid
   (`make_image`'s: the same runs laid the other way round are another image, and another question). An argument
   of any other kind is REFUSED by name.
   A LARGE STRING OF BYTES (64 KiB or more, exactly `bytes`: a machine's megabyte, a disk) is read through a memo of
   the process (`derived._of_large_bytes`): its digest is the one `repr` always made of it, made ONCE PER CONTENT
   and found again by the raw bytes' sha256 — `repr` over them was a third of a worker's registry import (6,822 asks
   of 1,114 contents, 7.9 ms a megabyte). The memo changes no key: the 6,129 keys a collection asks were
   byte-identical before and after it (SPEED slice 1, 2026-10-22). `test_derived.py` pins it: the memo's digest is
   `repr`'s, a large string's last byte is another question, and a subclass of `bytes` is read as before.

THE KEY NAMES THE TREE THE PROCESS IS MADE OF — the part no digest gives, because agents edit this tree while runs
are in flight and a process is the files it has ALREADY read (measured before this rule: an edit 0.3 s into a
worker's life was keyed as the new tree by a process running the old helper, and its answers were served to every
later process of the edited tree). Four halves, each with its RED in `test_derived.py`:
- WHEN THE PROCESS BEGAN is asked of the kernel, and a file of the tree that changed SINCE — by its modification
  date or its inode's — puts the cache out of use for that process's whole life (it derives everything, keeps
  nothing; said once on stderr, with the file). A process that cannot be asked (anything but Darwin) keeps nothing;
- THE FILES ARE STAMPED AS `derived` IS IMPORTED, and it is imported FIRST (`conftest.py`'s first import, the
  bench's): the key's bytes, read later, are those stamps' bytes or there is no key;
- BEFORE EVERY WRITE the process asks again, exactly: every file as stamped, none added or gone, and NO MODULE OF
  THIS REPOSITORY IMPORTED THAT THE KEY DOES NOT READ (`derived.unkeyed_modules`: the patterns are held to what is
  really imported — four imported modules were in no key; a new one puts its importer out of the cache by name);
- BEFORE A READ the same at a read's price: at once when a module was imported since the last time (code read off
  the tree as it is now), every file's stamp again every 50 ms.

Beyond the key:
- EVERY KEPT ANSWER IS HELD TO ITS DERIVATION, a sample a run: each process makes a few of the answers it is served
  AGAIN, the cache off, and holds them equal (`derived.SAMPLED_AT_MOST` a process, chosen by the key, the worker's
  name and `AES_DERIVED_SAMPLE_SEED` — other answers in each worker, the same ones for the same tree). A kept
  answer nothing ever makes again is where a run-order dependence of the oracle would freeze (the user stack
  pointer's was found by processes that each derived for themselves); one that is not what the ROM derives now ends
  the process that found it, BY NAME. The run's last lines say how many were made again
  (`derived: N kept answers made again and found equal, in M processes`);
- THE DESK'S ARRIVALS ARE KEPT CONTINUATIONS (`aes_deskleaves.arrival` and `in_place`, `aes_deskwin._in_place`), as
  every sibling module's were: each hop is `aes_boot.continued`, keyed by the `Boot` it continues (every field, the
  blob included), the reception, the budget and the stops. Made afresh with `continued.derive` they were about 260 ROM
  runs and 24 s of every process's import (SPEED slice 1, 2026-10-22). `aes_desk.stepped` / `stepped_ours` keep
  `.derive`: their profile is the run's own;
- THE MONKEYPATCH RULE: a test that takes `monkeypatch` DERIVES EVERYTHING ITSELF AND MAKES ITS OWN FORKS
  (`conftest.py`, autouse) — a patch can change what no key sees (a module's budget, a counter on the runs made),
  and the zygote froze every module as the session started, so a patch on the fork's side is never its fork's
  (`aes_event.ZYGOTE_SIDELINED`; a test that means the zygote while it patches the worker's side puts it back). A
  test that patches or counts ROM runs WITHOUT the fixture switches the cache off itself (`derived.DERIVED_OFF`);
- nothing is kept for a process whose candidate is not `build/lib*.so` (a mutation sweep's private library);
- a file is written whole under another name and renamed, and CARRIES THE DIGEST OF WHAT IT HOLDS: one that will not
  load, or does not hold what its digest says (one flipped bit), is made again;
- a derivation that leaves something of an ARGUMENT beside its answer says so IN its answer (`aes_event._deliveries`
  answers how far the run counted its schedule, and the schedule is put there on a hit too);
- a derivation must answer ONE machine whatever ran before it in the process — which is why the kit seeds USP at a
  run's entry (`TRAP_MODEL.md`) and `test_a_derivation_answers_one_machine_whatever_ran_before_it` pins it here.

A DERIVATION IN FLIGHT IS CLAIMED (`derived.py`'s docstring has the whole contract), so the processes that ask one
question at one moment make it ONCE — ten cold workers importing the registry side by side each made every derivation
(308–318 → 183–193 CPU-s with the claim; 360 → 275 in the suite's own cold collection). A process about to MAKE an
answer puts a claim beside the answer's place (a hard link: it fails where a claim stands); one that finds another's
claim WAITS and is then served the answer as any hit is. What makes it safe to wait: a claim whose maker is no more —
gone, stopped, or its pid another process's now — is taken over at once, and one that stood
`CLAIM_STUCK_AFTER_SECONDS` under one maker likewise; a claim that went with NO answer left means the derivation
RAISED there, and every waiter then makes it itself, UNCLAIMED and side by side (taking the claim in turn made ten
askers wait on one another's failures); a claim that names nothing readable has no maker; a place that cannot be
claimed is made unclaimed; a process that HOLDS a claim never waits; a waiter's rests GROW FROM ITS FIRST LOOK at a
question (5, 10, 20, 40 ms, then 50: a back-off that began after a whole second of one question never began — the
mean wait is 60 ms). NOTHING HERE DECIDES AN ANSWER: a claim is in no key and is no answer. A test that patches the cache's place
must leave no `*.claim` behind in the tree's own cache.

TO KEEP A NEW DERIVATION: decorate the function that makes the ROM's run with `@derived.kept`, hand it everything it
reads as arguments of a kind the key can read (a module global a test may patch becomes an explicit input), and add
its changed-input cases to `test_derived.py`. NEVER keep anything our build takes part in — a differential, a Tier
3 measurement, the bench blobs' runs: that is the suite's subject. (ONE exception, stated in `derived.py`: which
steering reasons a case needs — its trials run the candidate; the tree's key holds the candidate's library as loaded,
and the answer decides no verdict.) And the real-disk run's DELIVERIES are not
reused for a session's replay: they are another machine's wherever GEMDOS itself left a mark an interrupt meets (a
session that rings the bell: the BIOS's sound state under the next key's click), and a delivery records the bytes
an interrupt writes over, not those it reads — so "they fit" would not prove "they are the replay's"
(`test_aes_replay_machinery.py` holds both halves). The replay's own deliveries are kept by content instead.

HOW IT IS RUN:
- `make derived` (`python test/derived.py`, a prerequisite of the table and of both suites) imports the test modules
  over every core, fewest-imports first, so the bench and every worker are served: 17 s for a new tree, a tenth of
  a second for one already made. A bare `pytest` with nothing made first derives in every worker. A fork of the
  pass that DIES ends it by name (`test/fork_pool.py`), and `make` with it — it does not wait for ever.
- `make clean` removes `build/`, the cache with it. It holds about 400 MB a tree (396 MB measured 2026-10-22); the six most lately used trees are kept
  and one unused for two days goes.
- THE SWITCHES, all environment variables: `AES_DERIVED_OFF=1` (nothing read or written: the cold shore of any
  A/B); `AES_NO_ZYGOTE=1` (no process forks a zygote: every guard's fork is its worker's own, the other A/B);
  `AES_DERIVED_SAMPLE_SEED=<anything>` (another sample of the served answers is made again);
  `AES_FORKS_REPORT=1` (each process prints who made its children as it ends: the zygote's forks / its own / fresh
  interpreters — THE ZYGOTE, above); `AES_STEERED_FOR_NOTHING=1` (the on-demand sweep of the steering reasons:
  THE EVENT DOOR, above); `RUN_SLOW=1` (the placement search and the other tests gated as slow). INTERNAL, never set
  by hand: `AES_DERIVED_TREE`, a process's tree key and the record it was made with, handed to its children.
- TELLING A COLD RUN FROM A WARM ONE: the registry's collection is 33 s a worker at `-n 8`, cold or warm alike (`make
  derived` makes everything first; 91.8 s before SPEED slice 1). `make test PYTEST_ARGS="-n 8"` takes 480 s warm and
  761 s with `AES_DERIVED_ROOT` empty (582 / 934 s before it; 33,854 tests, 2026-10-22). A
  timing quoted without saying which is not a timing; for a cold figure point `AES_DERIVED_ROOT` at an empty directory or set
  `AES_DERIVED_OFF=1`, and remember that ANY edit under the keyed tree makes the next run cold.
- WHAT MUST STAY EQUAL cold, warm and off (the content-neutrality check of any change here): the collected case ids
  and outcomes, the row hashes and scenario hashes over one pinned `boot_ram.bin`, the table's lines.

## The frame diet — `include/stack_diet.h`, and re-pinning the rows that switch

**WHY.** A process of the AES runs on a stack THE ROM SIZED for Alcyon's frames (the screen manager's 1,196 bytes,
the dispatcher's 640). GCC's frames at -O2 were half as deep again: read off the build (`test/aes_stack.py`) the
screen manager's deepest trap, with the worst VDI call under it and the interrupts' nest, was 284 / 294 bytes OVER. Most of
the difference is not the C but what -O2 spends STACK on to save cycles, in a build whose every address is
`image + constant` and whose every argument is a longword slot.

**A MARK** is `FRAME_DIET("no-<pass>", ...)` on one function's definition (directly above it, above `EVDOOR_TWIN` /
`TRANSCRIBED_CORE` where there is one): GCC's per-function `optimize` attribute, turning off for that function the
passes MEASURED to deepen its frame — `no-defer-pop` (a call's arguments left under the next call),
`no-optimize-sibling-calls` (a tail call's caller copies its own arguments into its frame),
`no-move-loop-invariants` and `no-function-cse` (an address, or a callee's, kept in a saved register for a loop),
`no-caller-saves`, `no-gcse`, `no-tree-dominator-opts`. 47 routines carry one — 33 of the screen manager's paths,
the VDI's `place_and_draw` (v_gtext's deep frame), and since THE DOOR DIET (band 5 wave 3) thirteen of the trap
path's: the marshal, the forms (fs_input, fm_button, fm_alert, fm_dial, ob_edit, curfld) and the window layer
(wm_opcl, wm_close, wm_set, draw_change, w_move, w_clipdraw) — the header says what each flag costs the stack.
Beside the marks, the STRUCTURAL cuts, each said where it is made. THE FIRST DIET'S: just_draw's four parts are
routines of their own (`noinline`: a part's registers lie only under that part's calls); `blt_corners` is one;
and three bodies are held by their one deep caller as its own — menu_down's by mn_do's pass, gsx_blt's by
gr_gicon's blits, bb_fill's by gr_rect — where the ROM calls (the extern routine stays, for every other caller and
for its own rows). THE DOOR DIET'S, four more of the same two kinds:
- A BODY HELD BY ITS DEEP CALLER: ob_draw holds everyobj's walk (`aes/oblib.h`, `everyobj_walk`: the walk as an
  inline body parameterised by what it does with each object) and calls just_draw as C calls — where the ROM calls
  everyobj, which calls just_draw back through the pointer it was handed: on target three frames under every
  object drawn (everyobj's, the Alcyon call's ten bytes, an entry that repacked them), 170 bytes that are 88 now.
  everyobj stays for the walks left and its own rows; just_draw's Alcyon entry (`obdraw.S`) is gone.
- A PART MADE A ROUTINE, so that what it needs lies under it alone: gr_watchbox's wait (`still_down_over`: four
  places of a rectangle, four saved registers, 40 bytes that lay under ob_change), and the marshal's three copies
  in (`copied_in`: five saved registers that lay under the opcode switch and every AES call).
- AN ARM LEFT TO BY A JUMP (`src/aes/gemsuper.c`, `A_DEEP_ARM`): the opcode switch's five deepest arms that end on
  the switch's own answer — the file selector, a window opened, closed or set, the default's alert — are routines
  the switch TAIL-CALLS, its 36-byte frame gone before them. The routine must ANSWER for the call to be a jump:
  `noipa` keeps GCC from seeing the answer is a constant, dropping it and calling the routine instead (which is 16
  bytes deeper than no routine at all — the first attempt, measured). THAT IT IS A JUMP is held on the build's own
  instructions (`test_aes_gemsuper.py`: each arm named by one `jmp` / `bra` of each blob's switch, each of the
  object's five relocations a `jmp`'s operand — a `jsr` names the same section). Such a routine exists on target
  alone, as a mark does: `include/stack_diet.h`'s `STACK_DIET_ON_TARGET` is the one spelling of that guard.
A MARK THAT WAS TAKEN OFF AGAIN, and why the guard exists: `aes_w_update`'s. The attribute stops GCC splitting a
function's cheap early return off (`aes_w_update.part.0`: "drawing held" in 118 cycles; 274 as marked) — in the
marked function AND IN ITS CALLERS, which then compile to other instructions than their own flags on the command
line give. The guard refused all three.

**UNDER THE TRAP, ONE CONTRACT** (`include/staged_call.h`, `call_vector_as_the_last_act`; the third pass). The VDI
dispatcher's call of its opcode's function keeps NO register round itself — a bare `jsr (a0)`, GCC told only what a
C call changes — as the ROM's dispatcher does not: the trap's entry has saved them all. Saved round the call they
were 44 bytes under every VDI function, on whichever process's stack the trap was taken. It is sound only while
NOTHING of the dispatcher's is live across the call, which no compiler checks: `test_vdi_entry.py` reads both
blobs' listings (after each `jsr (a0)` of the dispatcher, pops and the return alone), and the entry's C twin, the
one C caller, saves the lot round its own call (`dispatched_keeping`) and is held to that.

**THE GUARD** (`test/test_stack_diet.py`; GCC documents `optimize` as a debugging aid, so nothing is trusted):
every marked function is compiled twice under each blob's own flags — as marked, and with the marks off
(`-DSTACK_DIET_MARKS_OFF`) and the mark's flags on the command line — and the two must be the same instructions
(so a mark changes nothing but its flags FOR THAT FUNCTION), and other instructions than no mark and no flag at
all. AN `optimize` ATTRIBUTE DOES RESET ONE SETTING, which that comparison cannot see in a function without such a
loop: `-ffreestanding`'s implied `-fno-tree-loop-distribute-patterns` — a fill, copy or length loop under a bare
attribute compiles to `jsr memset` / `memcpy` / `strlen`, which a `-nostdlib` ROM has not. So the setting is spelt
INSIDE every macro that makes an attribute (`OPTIMIZE_KEEPS_FREESTANDING_S_LOOPS`: the diet's and gemsuper's jump
table's), no source spells a bare `optimize(`, and a fill loop is compiled under each macro and held a loop. And the
bench blob is linked a second time with every mark off, which pins what the marks buy: the two bounds, and each
function's own frame without and with (never more with, less on one). The cycles a mark costs are Tier 3's.

**SEARCHING THE FLAGS FOR A FUNCTION** (how the 47 sets were found — the first diet's 34 over the bench configuration and
the screen manager's reading, the door diet's 13 over the shipped configuration and the trap path's; nothing of it is in
the tree):
1. build the bench blob with `-DSTACK_DIET_MARKS_OFF` and each combination of the candidate flags ON THE COMMAND
   LINE (seven flags: 128 links of ~6 s, side by side) — the guard is what makes a command-line flag and a mark
   the same thing;
2. read each blob with `aes_stack.reading(elf)` and keep, per function of the paths, what it holds on its deepest
   path and at its deepest trap (`reading.chain(function)[0]`);
3. per function take the FEWEST flags that give its smallest frame, and mark it;
4. take each flag off again, one link each, and drop the ones without which no frame is deeper;
5. `make bench`: a row that goes over the bar by a mark loses that mark, not the bar.

**RE-PINNING THE ROWS THAT SWITCH** (`tools/pin_recorder.py`, `tools/repin.py`). A change of the build's code
generation moves the pinned cycles of hundreds of rows at once (the frame diet: 555 pairs in 11 files). They are
re-derived FROM A RUN, never typed and never loosened:

    PINREC_OUT=$PWD/build/pins.jsonl PYTHONPATH=../../../tools:tools .venv/bin/python -m pytest -q \
        -p recreate_kit.watchdog -p pin_recorder -n auto test        # every moved pin still FAILS; each is recorded
    python3 tools/repin.py build/pins.jsonl .                         # what it would re-pin, and what it refuses
    python3 tools/repin.py build/pins.jsonl . --apply                 # then run the suite again

The recorder wraps `aes_switching.vet_on_a_blob` and `vet_the_table_s_price` and writes `(what the test holds, what
the run measured)` with the file of the test that asked; the rewriter replaces a pair IN THAT FILE — or, where it
does not spell it, in a test module it imports — and re-makes the ratio a `Priced(...)` line quotes. It REFUSES by
name: a record whose ROM-SIDE count moved (our build's change moves our count; the ROM's moving is a regression of
the machine or the deliveries, and the tool ends non-zero), a pair two rows share and move apart, and a pair neither
the recording file nor its imports spell, and A PAIR SPELT MORE TIMES THAN ROWS RECORDED ITS MOVE (two rows that
share a pair, one of which moved: nothing says which line is which, so neither is written). A file that spells the
same pair for a row nobody recorded is never touched (`test/test_repin.py`). THE SCREEN MANAGER'S TURNS (FLIP 4) are a
third kind of record (and THE ACCESSORIES' TURNS a fourth, the same shape in `test/aes_accessory_turns_pinned.py`):
not pairs in a test's file but lines of ONE DATA FILE, `test/aes_turns_pinned.py`, a line a
row's blob — written, or added for a row the file did not hold, from the record; refused where a turn's ROM-side
member moved or the run makes another number of turns, and — the run ending non-zero — WHERE THE DATA FILE OF A
RECORD'S KIND IS MISSING (a record is never dropped in silence). The recorder also wraps `aes_switching.vet_the_whole_run`
and `vet_its_turns`, for a vetter that makes its own measurement (ctlmgr's rows).
What it does not reach is red in the second run and is re-pinned by hand with its reason (the dispatcher's yield
and wait and its stack's four numbers, fs_input's slices, the glue stacks). The plugin is a module outside the
derivation key, so `test_derived`'s census of imported modules is red in a RECORDED run alone.

## `make gates` — the pre-commit gates as one command

`make gates` builds once (libraries, both blobs, snapshot, derivations, table) and then runs `make guarded`'s pytest
and the ROM build (`make -C atari -B all`) SIDE BY SIDE, each with its own log (`build/gates/<gate>.log`), its own
status file and its own pytest cache; it prints each one's last lines and ends non-zero if either did. It starts by
removing `build/gates/`, so two of them at once in one tree overwrite each other's logs: one at a time. It does not
`rm build/*.so`: the forced rebuild before a commit is still the committer's own first step.

IT RUNS THE GUARDED SUITE ONLY (the user's ruling, 2026-10-15): the same tests and assertions as `make test`, over a
candidate image with PROT_NONE guard pages. What the gate no longer proves is that the suite passes over the plain
bytearray image as `make test` builds it; an access that stays in bounds behaves the same in both. `make test` stays,
for authors. The suite runs on GATE_WORKERS = min(cores, memory / 3 GiB), at least one (memory: Darwin's `sysctl -n
hw.memsize`, `getconf` elsewhere) — 10 on a 10-core 32 GB machine; a `GUARDED_PYTEST_ARGS` on the command line or in
the environment wins. `make gates FRESH=1` (below) re-makes everything from nothing; use it at a band's boundary.

Measured from an EMPTY build/ (10 cores, 32 GB, alone on the machine):

| run | build + derive | suite(s) | wall |
|---|---|---|---|
| before (2026-10-15, 30,803 tests): test + guarded side by side, `-n 5` each | 204 s | 1,133 / 1,141 s | 1,346 s |
| part 1's levers, test + guarded, 5 + 5 | 133 s | 909 s | 1,044 s |
| `make gates FRESH=1` (2026-10-16, 30,818 tests) | 145 s | 635 s | 781 s |
| `make gates`, the first after a FRESH (captures served, their derivations cold) | 106 s | 634 s | 740 s |
| `make gates`, store warm | 74 s | 323 s | 398 s |

### The store (`kept/`)

`kept/` lies beside build/ and is gitignored; moving build/ aside or `make clean` leaves it (remove it by hand). It
keeps:
- **Each Hatari capture** (`kept/captures/<key>/`, the snapshot, the five pre-init machines and the mid-boot machine), with its digest beside
  it (`.sha256`). The KEY is the digest of the CONTENT of the capture rule's prerequisites, the capture tools' workspace
  imports, the emulator itself (the binary Homebrew's `hatari` script execs), the user's `hatari.cfg` (which no capture
  tool overrides) and the kit's oracle: a `touch` is served, an edit is captured again. The key is read ONCE, before
  the capture: a capture whose key moved while it was made is neither kept nor left in build/ (the make fails; the next
  captures again). A served capture is never copied back; a kept one is replaced by rename, never written over; an
  entry its digest does not match is not served.
- **test/derived.py's cache** (`kept/derived/`, its ROOT; `AES_DERIVED_ROOT` overrides it).

A SNAPSHOT IS VETTED, served or made (`tools/vet_snapshot.py`, ~0.6 s: the screen manager parked as the ROM's own boot
leaves it — `test_aes_takeover`'s premise). Hatari's floppy makes each boot's start-up its own, and ~5.5% of captures
leave another start-up's residue in a dead slot of the screen manager's live frames; such a capture is captured again
(up to four times, then the build stops and nothing is kept), and a refused served entry is replaced.

`FRESH=1` makes every Hatari capture again WHATEVER build/ HOLDS (the seven are phony then), each replacing its kept entry,
and derives into `build/derived/`, under a tree no run made before (no two captures are bit-identical). `FRESH=0` is
not FRESH. WHAT A DEFAULT GATE NO LONGER PROVES: that the suite holds over FRESH captures (preinit-twice still boots the
five pre-init machines twice and holds the mask to them), nor that every kept answer is made from nothing (each process
still makes its sample again, held equal). A capture of a bad class the vet does not know would be served red to every
default gate of its key until a FRESH gate replaced it.

## Mutation sweeps — how a mutant is counted

A reconstruction's differential is only as good as the mutants it kills, so every wave sweeps its own C
and `.S` (the repository's `docs/agent-playbook.md` §10 has the rebuild traps). The recipe, and the one counting rule:

* **A PRIVATE build per mutant.** The mutated source is compiled into a candidate `.so` (or blob) of its
  own and the suite is pointed at it; the shared `build/` is never mutated, so a concurrent `make test`
  never measures a mutant and a crashed sweep leaves nothing to restore. Byte-check the tree after.
* **KILLED means pytest exited 1 AND its summary reports at least one FAILED test.** Nothing else is a
  kill: exit 0 is SURVIVED; exit 1 with only setup errors, exit 2 (interrupted), 3 (internal error), 4
  (usage), 5 (nothing collected), a SIGNAL (a stray `pkill`'s SIGTERM, a segfault of the `.so`) and a
  TIMEOUT (a mutant that spins) are ABNORMAL — re-run, and reported as ABNORMAL if they stay so. A sweep
  that counted any non-zero exit as a kill has credited signals and timeouts to the suite.
* **A CRASHED TEST IS ABNORMAL, NEVER KILLED — and under xdist it looks like a kill.** Every suite runs under
  the kit's watchdog (`tools/recreate_kit/watchdog.py`; a sweep that drives pytest itself passes
  `-p recreate_kit.watchdog` with `reverse/tools` on `PYTHONPATH`), which ends a test that spins past its
  budget with faulthandler's `Timeout (h:mm:ss)!` dump. Serially that ends the process before any summary.
  Under xdist the controller prints `worker 'gwN' crashed while running '<test>'` — for a segfault of the
  `.so` too — and counts that test in `N failed` with exit 1, the exact shape of a kill with no assertion
  behind it. So a run is KILLED only when it FAILED MORE tests than crashed — the classifier counts the
  distinct tests named in those lines and subtracts them. Re-classifying the 1,388 tails this project's sweeps
  had saved (at the AES foundation) under this rule moves two verdicts, KILLED → ABNORMAL, both a mutant whose only "failure" was a segfaulted
  worker (`rc_intersect`'s and `object_field`'s clip without the bus mask); every other recorded verdict
  stands.
* **Save every run's tail** beside its verdict, so the totals can be audited after the fact; report
  KILLED / SURVIVED / ABNORMAL separately, and every survivor named as equivalent, unreachable (say why)
  or killed by a new case.
* **Never `pkill` by a pattern** another agent's sweep also matches — kill the PIDs you started.
* **Python machinery is swept in a PRIVATE MIRROR of the tree** (the tree's own files are never mutated): recreate/,
  the kit, the ROM, its own `build/` — and its own derivation cache, which a mutated file makes another tree's
  anyway.
* **Do not pass `-x` under xdist**: `-x` ends an xdist run with exit 2 (interrupted), which the strict rule counts
  ABNORMAL though a test FAILED. Serial runs take `-x`.
* **A mutant that breaks a battery's IMPORT is an ERROR, not a FAILED test** — every battery registers its rows at
  import, through the helpers. The helpers every import stands on are held where no battery is imported
  (`test_aes_event_helpers.py`), so such a mutant fails there by name.
* **A mutant of TARGET TEXT** — an instruction's shape, which the host `.so` compiles to the same function — is swept
  on a private BLOB against the surface that reads the blob (`test_aes_evfork_interrupted.py`, the byte pins).
* **A twin's leaf battery is swept ALONE**: a mutant another battery kills is still a hole in the battery that is
  the twin's only holder once its entry is flipped.

* **A WARM Python sweep is BLIND to a mutant inside a kept derivation** (and to one of a module global a kept
  derivation reads). A harness mutant applied to the FILE changes the tree's key and runs every derivation cold (3–12
  minutes a mutant under load); applied AT IMPORT by a meta-path hook — the tree's files untouched, the key the
  unmutated tree's — the sweep is warm. But then the unmutated answer of a kept derivation is SERVED: two mutants of
  `aes_switch` (the ticks an interrupt's need is measured over; the bytes the OS uses under a trap) SURVIVED warm and
  are KILLED with `AES_DERIVED_OFF=1`. Run such mutants cold.
* **WHICH PART OF A BATTERY HOLDS A MUTANT is asked with `-k`**: a store that a comparison's drop could hide is swept
  against the tests that use that comparison ALONE, so "killed" is not the gift of an unrelated differential. For a
  twin's TAIL after a wake those are its wakes, host and blob as two runs (ev_multi's: host `-k "through_the_scheduler
  or woken_through or after_the_wake or tail_clears or leaves_the_sent_mark or key_typed_with or press_brings or
  woken_in_one_idle or through_the_menu"`, blob `-k both_blobs` — the hook road's `-k woke` is replaced by these: it
  now matches every id that says "woken", premises and pricing tests with them).
* **A host-only stand-in is swept through a test of its own**: a library that keeps a host slot held aborts the WORKER
  at the next in-process claim — ABNORMAL, never KILLED — wherever the zygote made the fork-first run (its own library
  is clean). The give-back is held by a test that makes the call twice in one fork
  (`test_the_qpb_s_host_slot_is_given_back_when_the_call_returns`).
* **A "mutant" that deletes a TEST's own assertion is no mutant of the code under test** — nothing tests a test. Say
  so where a sweep lists one. And CHECK THE BASELINE before trusting a kill: a mutant tree gone stale against the
  shared tree turned a baseline red into a "KILLED".
* **A control's own machinery is code**: the zygote's frozen-module rule had no test that the zygote still stood in
  after an ordinary test, and a neighbouring test passed or failed by which tests its worker had run before it. A
  speed lever needs a test that it is ON (`AES_FORKS_REPORT`), not only that the suite is green with it.

* **BAND 5 WAVE 3's SWEEPS**, one log each under `scratchpad/b5/W3/`: `T/sweep.log` (the trap door: 51 of 51),
  `G/sweep.log` (crit_err, dos_exec, their twins and thunk: 43 of 44, the survivor given its row and killed in the
  rerun the same log holds), `L/mut/` (the loader: 58 of 62 killed, 3 survived — two equivalent, one the six-started
  bound alone — 1 the same library), `M/sweep.log` (the machines: 46 of 47, one equivalent; made before the
  entered-at-a-stop fix), `S/sweep.log` and `S/sweep_S8_again.log` (the stack reading: 24 of 25, then the 25th);
  the three reviews' own under `scratchpad/RW3/{A,B,C}/`, and pass 2's `I/sweep2.log` (the fix list's guards: the
  reviewers' surviving mutants made again against the REDs written for them).

* **`pytest --collect-only -q` UNDER AN INVOCATION THAT ALREADY SAYS `-q` PRINTS `file: N`, NO IDS.** A script that
  builds an id list from it (a reversed-order run, a sweep's selection) gets an EMPTY list, and pytest handed no ids
  runs THE WHOLE SUITE — serially, if the script said so. Collect with one `-q`, and stop on an empty list.

## Layout

```
recreate/
├── project.toml        the ROM binding: rom / rom_base / snapshot / image_size, plus the THREE
│                       tenants of the machine's free window — stack_top (the run's stack),
│                       bench_base (Tier 3's cross-compiled blob) and staging_base/staging_bytes
│                       (the band a case stages buffers and stub routines in). One file, so
│                       `RomBench` can refuse an overlap between them
├── Makefile            the kit's lines, the snapshot rule, and Tier 3's BENCH_CFLAGS + table
├── include/addrs.h     every ROM and system address this project names — the source of truth
├── include/<component>/ a component's own headers (bios/, xbios/, gemdos/); the shared ones stay
│                       at the top of include/, and every #include is written from include/
├── src/<component>/    the reconstruction, one directory per ROM component (`src/aes/trapdoor.S` with
│                       `include/aes/trapdoor.h`: the trap door, the fourth `.S` kind; `src/aes/loader.c`: the
│                       accessory loader; `src/aes/gemstart.S` with `include/aes/gemstart.h`: GEM's start-up, the
│                       fifth; `src/aes/shell.c` with `include/aes/deskdoor.h`: the shell's loop and the desk door;
│                       `src/desk/`: the desk's units written and linked — units O and D (`deskleaf.c`,
│                       `deskbind.c`) FLIPPED since band 6 slice F1, the rest NOT BOUND — with `include/desk/`, and
│                       `trp13.S`, the BIOS door, a row of the transcribed table since F1)
│                       `src/boot/head/head.S` with `include/boot/head.h`: the boot's head [$fc0030,$fc02cc),
│                       byte-transcribed, below kit.mk's sweep — linked by the Makefile's own rule into
│                       `build/boothead/` at HEAD_LAID_AT;
│                       `src/boot/sysvars.c` + `sysvars_entry.S` with `include/boot/sysvars.h`: boot B2,
│                       [$fc02cc,$fc03b6) and $fc0eba in C, in the ordinary sweep (the bench blob);
│                       `src/boot/hwinit.c` + `hwinit_entry.S` with `include/boot/hwinit.h`: boot B3, the BIOS's
│                       hardware init $fc2408 and [$fc03b6,$fc03e0) in C, in the ordinary sweep;
│                       `src/boot/launch/launch.S` with `include/boot/launch.h`: boot B4, the AUTO runner and the
│                       launch [$fc047a, gem_entry) AS THE ROM'S BYTES — `build/bootlaunch/launch.bin` at
│                       LAUNCH_LAID_AT; its C twin `launch.c` + `launch_entry.S` (`twin.bin`, D3-D7/A3-A6 fixed);
│                       both one directory below the sweep, each linked by its own rule;
│                       `src/boot/display/display.c` with `include/boot/display.h`: boot B5, [$fc03e0,$fc0452) in
│                       C, target only, linked by its own rule into `build/bootdisplay/` at DISPLAY_LAID_AT;
│                       `src/boot/late/late.c` with `include/boot/late.h`: boot B6, [$fc0452,$fc047a) and the five
│                       routines it calls in C, target only, its own rule into `build/bootlate/` at LATE_LAID_AT;
│                       `src/boot/floppy/` (`floppy.c` + `floppy_entry.S`) with `include/boot/floppy.h`: boot D4
│                       P4a + P4b, the floppy's lower driver's probe $fc173a, Floprd $fc1782, Flopver $fc1ae2
│                       and their primitives in C, target only, its
│                       own rule into `build/bootfloppy/` at FLOPPY_LAID_AT;
│                       `src/bios/bx/` with `include/bios/bx.h`: the BX product (the rest of the BIOS /
│                       XBIOS at ROM entries, boot BX1b: three ports; BX2: five more, `probe.S` the ROM's
│                       bytes, `include/xbios/blitmode.h` shared with the VDI; BX3: console_reinit and
│                       its cells), target only, its own rule into
│                       `build/bx/` at BX_LAID_AT — laid on the BX rows, B5 and the chain; no laid run executes
│                       a ROM byte inside its span)
├── atari/              what SHIPS: target.mk (the flags and include paths EVERY 68000 build uses),
│                       shim_include/ (the target halves of the kit's off-target headers), the
│                       rebuilt ROM image and the two measurement programs
├── bench/              tier3.py: Tier 3's registry, its bar, its pins, and the table `make bench`
│                       writes to build/bench/tier3.txt; shipped_glue.py: the shipped blob's thunks
├── test/               the differentials; `harness.py` is the kit shim plus `addrs`; `conftest.py` the
│                       distribution over xdist's workers (worksteal), the collection order, each
│                       process's zygote and the monkeypatch rule; `zygote.py` (who makes a guard's
│                       fork), `derived.py` (ROM-only derivations kept by content) and `fork_pool.py` (a
│                       pass over forks that ends, whatever a fork does)
│                       `aes_boot.py` (the ROM's own boot from a pre-init machine: the desk's and the accessory
│                       machines, the takeover and the door takeover) and `acc/` (the test accessory's source and
│                       link script)
│                       `aes_trapdoor.py` (arrivals at a trap, trips, the classes, who-ran), `test_aes_trapdoor.py`
│                       (the shipped door's bytes) and `test_aes_trapdoor_rows.py` (its runs: Tier 1, both blobs);
│                       `aes_loader.py` / `test_aes_loader.py` (the accessory loader at its arrivals, GEMDOS replayed)
│                       `aes_geminit.py` / `test_aes_gemstart.py`, `test_aes_geminit_{inf,main,boot}.py` (GEM's
│                       start-up: the pins, the `#E` reader, gem_main's first stretch); `aes_shmain.py` /
│                       `test_aes_shell_{cmd,main,door}.py` (the shell and the desk door); `test_aes_boot_w4.py`
│                       (the fourth capture, the served door, the our-boot premises, the scan); `aes_ourboot.py` /
│                       `test_aes_ourboot.py` (THE OUR BOOT: both shores at the same checkpoints, the classes, the
│                       noise proof, the stretches `bench/tier3.py` prices); `aes_desk.py` /
│                       `test_aes_desk_rom.py` (THE HANDS: chains of a user's acts on the ROM's machine, the reach
│                       table, the stacks' depths); `test_aes_lineftable.py` (the Line-F table of ours and its
│                       thunks, entered through a labelled staging); `aes_deskleaves.py` / `test_desk_leaves.py`
│                       and `aes_deskbind.py` / `test_desk_bind.py` (band 6's first units at their arrivals, linked
│                       and unbound); `test_window.py` (the free window's order and
│                       the blob's ceiling); `room_poison.py` / `test_room_poison.py` (the read guard: a poison
│                       differential over every priced row)
│                       `aes_desk_w3b.py` / `test_desk_w3b.py` (deskmain's prep: names, declaration, door,
│                       arrivals, U1's label)
│                       `boot.py` / `test_boot_harness.py` (THE BOOT HARNESS: slices of the ROM's own boot on the
│                       warm, cold and mid-boot machines), `bus_error.py` (declared bus errors) and
│                       `stopped_cpu.py` (Musashi's register accessors and the step-off rule)
│                       `boot_head.py` / `test_boot_head.py` (THE HEAD on both shores: slices, comparator, price)
│                       `boot_sysvars.py` / `test_boot_sysvars.py` (B2) and `boot_hwinit.py` / `test_boot_hwinit.py`
│                       (B3: the function and the stretch on both shores)
│                       `boot_launch.py` / `test_boot_launch.py` (BOOT B4: the .S and its twin from the mid-boot
│                       machine, END = the pre-init capture); `acc/autoprg.S` (the AUTO disks' Pterm0 program)
│                       `boot_display.py` / `test_boot_display.py` (BOOT B5: colour and mono arms, the sync wait's
│                       poll answered at its entry, R-B5-1); `boot_late.py` / `test_boot_late.py` (BOOT B6: WARM and
│                       COLD, the answered entries, END = the mid-boot capture); `boot_chain.py` /
│                       `test_boot_chain.py` (BOOT CH: our boot chained from the reset to gem_entry against the
│                       ROM's own, the steering and its link check, END = both captures); `boot_floppy.py` /
│                       `test_boot_floppy.py` (BOOT D4 P4a + P4b: the lower driver's calls at their arrivals and
│                       the staged calls, R-P4-1)
│                       and `test_boot_rom_data.py` (its ROM-data census)
├── tools/              boot_snapshot.py (the snapshot), addrs.py (addrs.h as Python), preinit_snapshot.py (the
│                       pre-init machines, `--cross-check`), accessory_disk.py (the test accessory and the floppies: accessories, DESKTOP.INF, files),
│                       flipped_depths.py (W6-R4's PD0 gate on a private flipped build),
│                       midboot_snapshot.py (the mid-boot machine, stopped at `$fc047a`)
├── build/              gitignored: the candidate .so, the RAM snapshot (the ROM's own data),
│                       bench/ — the cross-compiled blob and the Tier 3 table — and bench_shipped/,
│                       the shipped configuration's blob and its generated glue; gates/ (`make gates`' logs),
│                       and derived/ under `make gates FRESH=1` only; preinit.bin, preinit_acc.bin,
│                       preinit_acc7.bin, preinit_inf.bin, preinit_files.bin and acc/ (the five pre-init machines
│                       and the floppies they need)
└── kept/               gitignored, beside build/ (`make clean` leaves it): THE STORE — captures/<key>/ (each Hatari
                        capture and its .sha256, by the key of what made it) and derived/ (the derivation cache,
                        by tree); see "The store" under `make gates`
```
