"""THE PRE-INIT MACHINE AND THE MACHINES THE ROM BOOTS OUT OF IT (`aes_boot.py`, `tools/preinit_snapshot.py`) — held by
what each IS, over ANY capture.

NOTHING HERE PINS A NUMBER A CAPTURE DECIDES. A fresh `make preinit` stops with other clocks and other dead frames
(`preinit_snapshot.MASK`), and the orchestrator's gate captures fresh every time: every address below is read through
the machine's own pointers (a PD's UDA, a basepage's TEXT base, a list's links), every count is derived (the EVBs
from the two loops of the ROM that link them), and what the ROM's own text decides — which is the same in every
capture — is read out of the ROM where the test names it.

WHAT IS HELD:
  * THE PRE-INIT MACHINE is the machine about to run `gem_entry`'s first instruction as a program, with no GEM
    variable written; its file round-trips; its mask is well formed;
  * A BOOTED MACHINE stands at the dispatcher's idle with every process waiting, the interrupt mask where the
    machine's horizontal blank leaves it, and the EVBs all accounted for;
  * THE ACCESSORY MACHINE is that, with both accessories loaded by the ROM's loader as the ROM lays them — the first
    in the spare static PD with no EVBs of its own, the second in an allocated block with five — and each one's own
    memory saying what the AES answered it;
  * THE DEVICE MODEL served what it says it serves, at addresses the ROM's own bytes hold it to;
  * NO MACHINE DEPENDS ON A BYTE THE CAPTURE DOES NOT REPRODUCE: booted from a pre-init machine whose masked bytes
    are noise, the ROM reaches the same machine;
  * THE POST-BOOT SNAPSHOT IS UNTOUCHED, and the desk's machine is its family: its own boot, met at the first idle.
"""
import fnmatch
from collections import namedtuple
import functools
import hashlib
import random
import re
import struct
import types
from pathlib import Path

import pytest

import derived
import harness
from harness import BASE_IMAGE, addrs, emu, make_image

import boot_snapshot
import preinit_snapshot
import st_build

import accessory_disk
import aes
import aes_boot
import aes_ctlmgr
import aes_event
import aes_gemctrl
import aes_pdpipe as pp
import aes_switch
import aes_trapdoor
import boot
import boot_floppy
import boot_late
import boot_launch
import case
import fs_pexec
import isr
import routines
import transcription
import vdi
from aes_boot import FIND, HIDE, MULTI, QUIET, REGISTER, WRITE

RAM_BYTES = aes_boot.RAM_BYTES
LONG_BYTES, WORD_BYTES = aes.LONG_BYTES, aes.WORD_BYTES
BUS = aes_boot.BUS
SR_INTERRUPT_MASK = 0x0700
FIRST, SECOND = aes_boot.ACCESSORY_NAMES
DESK_PID, SCREEN_MANAGER_PID = 0, 1
SIX_WAYS = 6                            # the EVBs a six-way evnt_multi holds: one per kind of event
MESSAGE_BYTES = 16
SENDER_WORD = 1                         # a message's second word: who sent it
RESOLUTION_MODE = 0x03                  # the shifter's resolution byte: bits 0-1 are the mode (`addrs.h`)


def rom_word(at):
    return case.word_in(BASE_IMAGE, at)


# ---- the machines of this tree -------------------------------------------------------------------------------------------
BUSY = FIND | WRITE | MULTI
BOOTS = {
    "the desk alone": lambda: aes_boot.desk_machine(),
    "two quiet accessories": lambda: aes_boot.accessory_machine(),
    "the first finds the second, writes to it and waits six ways": lambda: aes_boot.accessory_machine(first=BUSY),
    "both wait six ways": lambda: aes_boot.accessory_machine(MULTI, MULTI),
    "the first writes to the desk": lambda: aes_boot.accessory_machine(first=WRITE),
}
ACCESSORY_BOOTS = [label for label in BOOTS if label != "the desk alone"]


@functools.cache
def machine(label):
    return BOOTS[label]()


every_boot = pytest.mark.parametrize("label", BOOTS)
every_accessory_boot = pytest.mark.parametrize("label", ACCESSORY_BOOTS)


def pre():
    return aes_boot.preinit()


def pre_of(label):
    """The pre-init machine the boot `label` starts from: the capture made with ITS disk in the drive."""
    return aes_boot.preinit() if label == "the desk alone" else aes_boot.accessory_preinit()


CAPTURES = {"with the blank disk": aes_boot.preinit, "with the accessories' disk": aes_boot.accessory_preinit}
DISKS = {"with the blank disk": aes_boot.blank_disk, "with the accessories' disk": lambda: aes_boot.accessory_disk_of(QUIET, QUIET)}
every_capture = pytest.mark.parametrize("capture", CAPTURES)
MOVEA_L_IMMEDIATE_SP = 0x2e7c           # movea.l #<long>,sp
MOVE_L_IMMEDIATE_TO_A0_DISPLACED = 0x217c           # move.l #<long>,<d16>(a0)


# ---- THE PRE-INIT MACHINE ------------------------------------------------------------------------------------------------
@every_capture
def test_the_pre_init_machine_stands_at_the_shell_s_entry_as_a_program(capture):
    """The PC is `gem_entry`, which the machine's own `exec_os` names; the CPU is in user mode, on the stack at the
    top of a TPA that is ALL of free memory; and the longword above the stack pointer — the one `gem_entry` reads —
    is a basepage whose program is `gem_entry` itself."""
    registers, ram = CAPTURES[capture]().registers, CAPTURES[capture]().ram
    assert registers["pc"] == case.long_in(ram, preinit_snapshot.EXEC_OS) == addrs.AES_ROM_GEM_ENTRY
    assert not registers["sr"] & preinit_snapshot.SR_SUPERVISOR
    basepage = case.long_in(ram, registers["usp"] + LONG_BYTES)
    assert case.long_in(ram, basepage + addrs.BASEPAGE_LOWTPA) == basepage
    assert case.long_in(ram, basepage + addrs.BASEPAGE_TBASE) == addrs.AES_ROM_GEM_ENTRY
    top = case.long_in(ram, basepage + addrs.BASEPAGE_HITPA)
    assert top == case.long_in(ram, addrs.SYSVAR_MEMTOP)
    assert case.long_in(ram, addrs.SYSVAR_MEMBOT) <= basepage < registers["usp"] < top


def gem_entry_s_first_stack():
    """The stack `gem_entry` moves to before anything else: its second instruction's operand (`movea.l #...,sp`)."""
    opcode, stack = struct.unpack_from(">HI", BASE_IMAGE, addrs.AES_ROM_GEM_ENTRY + WORD_BYTES)
    assert opcode == MOVEA_L_IMMEDIATE_SP
    return stack


@every_capture
def test_the_pre_init_registers_are_the_ones_the_launch_leaves(capture):
    """GEMDOS enters a program with every register cleared but the two it leaves its own frame's address in: a
    register file read wrongly off the capture (or off its file) is not this one — and the boot would carry it into
    the machine (`test_a_wrong_entry_register_reaches_the_booted_machine`)."""
    registers = CAPTURES[capture]().registers
    cleared = [name for name in (*preinit_snapshot.DATA_REGISTERS, *preinit_snapshot.ADDRESS_REGISTERS) if name not in ("d0", "a6")]
    assert not any(registers[name] for name in cleared)
    assert registers["d0"] == registers["a6"] and registers["a6"] < registers["usp"]
    assert preinit_snapshot.load(PATHS[capture]()).registers == registers


PATHS = {"with the blank disk": preinit_snapshot.preinit_path, "with the accessories' disk": preinit_snapshot.accessory_path}


@pytest.mark.parametrize("register", ("d5", "a3"))
def test_a_wrong_entry_register_reaches_the_booted_machine(register):
    """The capture's registers are not decoration: gem_entry's first traps save the caller's file, and a boot entered
    with one callee-saved register wrong leaves another machine."""
    wrong = pre()._replace(registers={**pre().registers, register: 0x1234})
    assert aes_boot.desk_machine(wrong).ram != machine("the desk alone").ram


@every_capture
def test_no_gem_variable_is_written_in_the_pre_init_machine(capture):
    """From the stack `gem_entry` first moves to, up to the bottom of the TPA — the AES's and the desktop's whole BSS,
    every PD, UDA and list head — the machine is zero; and neither of GEM's two doors is hung yet: the Line-F vector
    and trap #2 still name the BIOS's own."""
    ram = CAPTURES[capture]().ram
    assert not any(ram[gem_entry_s_first_stack():case.long_in(ram, addrs.SYSVAR_MEMBOT)])
    assert case.long_in(ram, addrs.VECTOR_LINE_F) & BUS < addrs.AES_ROM_GEM_ENTRY
    assert emu.ROM_BASE <= case.long_in(ram, addrs.VECTOR_TRAP_GEM) & BUS < addrs.AES_ROM_GEM_ENTRY


@every_capture
def test_the_pre_init_machine_carries_the_shifter_as_the_machine_shadows_it(capture):
    """The resolution the capture read out of the shifter is the one the BIOS's shadow holds, and the palette is the
    ROM's own default table — the one the booted AES then points `colorptr` at."""
    machine_io = CAPTURES[capture]().io
    resolution = machine_io[preinit_snapshot.SHIFTER_RESOLUTION - preinit_snapshot.IO_AT]
    assert resolution & RESOLUTION_MODE == CAPTURES[capture]().ram[addrs.SYSVAR_SSHIFTMD]
    palette = machine_io[:preinit_snapshot.PALETTE_BYTES]
    table = machine("the desk alone").long(addrs.SYSVAR_COLORPTR) & BUS
    assert emu.ROM_BASE <= table and bytes(BASE_IMAGE[table:table + len(palette)]) == palette


@every_capture
def test_the_driver_logged_in_the_disk_the_capture_booted_with(capture):
    """THE DISK IN THE DRIVE AT `gem_entry`, READ OFF THE MACHINE: the driver's record for drive A: holds the BPB of
    the image's boot sector and its three serial bytes, and the driver's boot-sector buffer the same serial — written
    by the ROM's own Getbpb before the capture, from the image this tree serves. (`st_build` derives a serial from the
    files, so a capture made with another build of the accessory is another disk here.)"""
    ram, disk = CAPTURES[capture]().ram, DISKS[capture]()
    record, buffer = aes_boot.driver_record(BASE_IMAGE), aes_boot.driver_boot_sector(BASE_IMAGE)
    serial = accessory_disk.serial_of(disk)
    assert ram[record:record + aes_boot.BPB_WORDS.size] == aes_boot.bpb_of(disk)
    assert ram[record + aes_boot.FLOPPY_RECORD_SERIAL:][:len(serial)] == serial
    assert ram[buffer + st_build.BOOT_SERIAL_AT:][:len(serial)] == serial
    assert accessory_disk.serial_of(aes_boot.blank_disk()) != accessory_disk.serial_of(aes_boot.accessory_disk_of(QUIET, QUIET))


def test_a_pre_init_file_round_trips_and_a_file_that_is_not_one_is_refused():
    packed = preinit_snapshot.packed(pre())
    assert len(packed) == preinit_snapshot.FILE_BYTES and preinit_snapshot.unpacked(packed) == pre()
    for wrong in (packed[:-1], packed[:RAM_BYTES] + bytes(len(packed) - RAM_BYTES), pre().ram):
        with pytest.raises(ValueError, match="not a pre-init machine"):
            preinit_snapshot.unpacked(wrong)


A_REGISTER_DUMP = """
> r
  D0 000F7FC6   D1 00000001   D2 00000002   D3 00000003
  D4 00000004   D5 00000005   D6 00000006   D7 00000007
  A0 00000008   A1 00000009   A2 0000000A   A3 0000000B
  A4 0000000C   A5 0000000D   A6 000F7FC6   A7 000F7FF8
USP  000F7FF8 ISP  0000755A
SR=0300 T=00 S=0 M=0 X=0 N=0 Z=0 V=0 C=0 IM=3 STP=0
Prefetch 2a4f (MOVEA) 2e7c (MOVEA) Chip latch 00000000
00fd9eca 2a4f                     movea.l a7,a5
Next PC: 00fd9ecc
"""


def test_a_register_dump_is_read_as_hatari_prints_it():
    """Every register by its own name, the PC the instruction about to run (not `Next PC`), and A7 held to the stack
    pointer the status register names — a dump read a column off is refused."""
    registers = preinit_snapshot.registers_in(A_REGISTER_DUMP)
    assert registers == {"d0": 0xf7fc6, **{f"d{n}": n for n in range(1, 8)}, **{f"a{n}": 8 + n for n in range(6)},
                         "a6": 0xf7fc6, "usp": 0xf7ff8, "isp": 0x755a, "sr": 0x0300, "pc": 0xfd9eca}
    with pytest.raises(SystemExit, match="A7 is not its USP"):
        preinit_snapshot.registers_in(A_REGISTER_DUMP.replace("A7 000F7FF8", "A7 000F7FF0"))
    with pytest.raises(SystemExit, match="no register dump"):
        preinit_snapshot.registers_in("> cont\n")


def test_a_capture_that_is_not_the_shell_s_entry_is_refused(tmp_path):
    """The capture tool's own vet, on machines that are not the pre-init one: another PC than the machine's `exec_os`
    names, and the right PC in supervisor mode. And a tree with no capture says which target makes one."""
    preinit_snapshot._vet_stopped_at_the_shell_s_entry(pre())
    elsewhere = pre()._replace(registers={**pre().registers, "pc": addrs.AES_ROM_GEM_ENTRY + WORD_BYTES})
    in_supervisor = pre()._replace(registers={**pre().registers, "sr": pre().registers["sr"] | preinit_snapshot.SR_SUPERVISOR})
    for wrong, said in ((elsewhere, "an arbitrary instant"), (in_supervisor, "supervisor mode")):
        with pytest.raises(SystemExit, match=said):
            preinit_snapshot._vet_stopped_at_the_shell_s_entry(wrong)
    with pytest.raises(FileNotFoundError, match="make preinit"):
        preinit_snapshot.load(tmp_path / "preinit.bin")


def test_the_pre_init_mask_is_regions_of_ram_in_order_and_apart():
    ends = 0
    for at, size, why in preinit_snapshot.MASK:
        assert ends <= at and size > 0 and at + size <= RAM_BYTES and why
        ends = at + size
    assert preinit_snapshot.masked(pre().ram) == preinit_snapshot.masked(bytes(pre().ram))


# ---- THE CPU, WHERE A RUN STANDS STOPPED ---------------------------------------------------------------------------------
def test_a_stopped_cpu_is_entered_with_the_whole_register_file_and_returned_from_a_driver_as_by_rts():
    """`_enter` lays every register of the capture — the status register, BOTH stack pointers by their own names —
    and the driver's return is an `rts` with its answer: D0, the PC, four bytes off the stack the CPU stands on, and
    no other register."""
    memory, entry = make_image(pre_pokes()), pre().registers["pc"]
    emu.install_chip_seeds()
    try:
        stopped = emu.run_bench(memory, entry, 0, aes_boot.OFF_THE_MACHINE, emu.SENTINEL, max_insns=1, door={entry})
        assert stopped["status"] == emu.BENCH_DOOR and not stopped["ninsns"]
        aes_boot._enter(pre().registers)
        assert aes_boot._registers_now() == pre().registers
        answer, to, sp = 0x12345678, addrs.AES_ROM_GEM_ENTRY + WORD_BYTES, pre().registers["usp"]
        aes_boot._return_from_the_driver(answer, to, sp)
        assert aes_boot._registers_now() == {**pre().registers, "d0": answer, "pc": to, "usp": sp + LONG_BYTES}
    finally:
        emu.bench_abort()
    assert bytes(memory[:RAM_BYTES]) == pre().ram


# ---- A BOOTED MACHINE ------------------------------------------------------------------------------------------------------
@every_boot
def test_a_booted_machine_stands_at_the_dispatcher_s_idle(label):
    """At idle's poll, in supervisor mode, with nothing ready, nothing woken and no fork queued — inside the
    dispatcher (its guard set), as the post-boot snapshot is."""
    booted = machine(label)
    assert booted.registers["pc"] == addrs.AES_ROM_IDLE_LOOP
    assert booted.registers["sr"] & preinit_snapshot.SR_SUPERVISOR
    assert not (booted.long(aes.AES_RLR) or booted.long(aes.AES_DRL) or booted.word(aes.AES_FORK_COUNT))
    assert booted.ram[aes.AES_INDISP] == aes.AES_INDISP_SET == BASE_IMAGE[aes.AES_INDISP]


@every_boot
def test_a_booted_machine_runs_at_the_mask_the_horizontal_blank_leaves(label):
    """`gem_main`'s `sti` clears the interrupt mask; the ROM's horizontal-blank handler — the one interrupt the boot
    takes, through the machine's own vector — raises it to 3 in the interrupted context, where it stays: ONE blank
    in every boot here. (The model keeps the next one pending from where one is taken; no boot here lowers the mask
    a second time, so that half is unpinned.)"""
    booted = machine(label)
    assert booted.boot.blanks == 1
    assert booted.registers["sr"] & SR_INTERRUPT_MASK == addrs.HBL_IPL_FLOOR


@every_boot
def test_gem_s_two_doors_are_hung(label):
    """Trap #2 names the AES's own entry in the ROM, the Line-F vector the copy of the handler the AES Malloc'd."""
    booted = machine(label)
    assert booted.long(addrs.VECTOR_TRAP_GEM) & BUS >= addrs.AES_ROM_GEM_ENTRY
    handler = booted.long(addrs.VECTOR_LINE_F) & BUS
    assert booted.long(addrs.SYSVAR_MEMBOT) <= handler < RAM_BYTES


@every_boot
def test_every_process_of_a_booted_machine_waits(label):
    """The not-ready list is the desk, the screen manager and each accessory loaded — every one waiting on at least
    one EVB, each with a pid no other has."""
    booted = machine(label)
    waiting = booted.waiting()
    expected = {b"".ljust(aes.PD_NAME_BYTES), b"SCRENMGR"} | (
        {name.encode() for name in aes_boot.ACCESSORY_NAMES} if label != "the desk alone" else set())
    assert {process.name for process in waiting} == expected and len(waiting) == len(expected)
    assert all(process.waiting and process.events for process in waiting)
    assert len({process.pid for process in waiting}) == len(waiting)
    by_pid = {process.pid: process for process in waiting}
    assert by_pid[DESK_PID].name.strip() == b"" and by_pid[SCREEN_MANAGER_PID].name == b"SCRENMGR"


@every_boot
def test_every_waiting_process_is_parked_on_its_own_uda_s_stack(label):
    """WHERE EACH UDA LIES: the static ones end to end below the PD table (the desk's, the screen manager's, the
    spare PD's), an allocated accessory's right after its PD — and the supervisor stack pointer each waiting process
    was parked with is inside its own UDA, above the state block."""
    booted = machine(label)
    static = booted.static_processes()
    assert static[0].uda + sum(booted.static_uda_bytes()) == aes.AES_PD_TABLE
    sizes = {process.pd: size for process, size in zip(static, booted.static_uda_bytes())}
    sizes.update({process.pd: aes_boot.ACCESSORY_UDA_BYTES for process in booted.allocated_accessories()})
    for process in booted.waiting():
        parked = booted.long(process.uda + aes.UDA_SUPER_SP)
        assert process.uda + aes.UDA_STATE_BYTES < parked <= process.uda + sizes[process.pd]


def supplied(at):
    """How many EVBs one of the ROM's two linking loops supplies: its `cmp.w #n,d7`."""
    opcode, count = struct.unpack_from(">2H", BASE_IMAGE, at)
    assert opcode == aes_boot.CMP_W_IMMEDIATE_D7
    return count


@every_boot
def test_every_evb_is_free_or_on_a_process_s_list(label):
    """THE SUPPLY IS THE ROM'S TWO LOOPS: gem_main links fifteen, and each ALLOCATED accessory (every one but the
    first) brings five. What is not on the free list is on a waiting process's own — no EVB is lost, none counted
    twice."""
    booted = machine(label)
    supply = (supplied(aes_boot.GEM_MAIN_EVB_COUNT_AT)
              + supplied(aes_boot.ACCESSORY_EVB_COUNT_AT) * len(booted.allocated_accessories()))
    held = [evb for process in booted.waiting() for evb in process.events]
    free = booted.free_events()
    assert len(set(held) | set(free)) == len(held) + len(free) == supply


@every_boot
def test_the_desk_s_screen_is_the_snapshot_s(label):
    """The desktop every boot draws is the one the post-boot snapshot shows, pixel for pixel: an accessory draws
    nothing, and nothing in the nine hundred vertical blanks the snapshot waits changes the screen."""
    booted = machine(label)
    screen = booted.long(addrs.SYSVAR_V_BAS_AD)
    assert screen == case.long_in(BASE_IMAGE, addrs.SYSVAR_V_BAS_AD)
    assert booted.ram[screen:RAM_BYTES] == bytes(BASE_IMAGE[screen:RAM_BYTES])


# ---- THE ACCESSORY MACHINE ---------------------------------------------------------------------------------------------------
@every_accessory_boot
def test_the_first_accessory_has_the_spare_static_pd_and_the_second_an_allocated_one(label):
    """WHAT PLAN §0 READ FROM THE CODE, MEASURED. The first accessory runs in the THIRD PD of the AES's own table —
    no block allocated, its basepage parked where sndcli parks it — and is NOT in `$c6b2[]`; the second's PD is the
    one entry there, at the head of a block of its own GEMDOS allocated above the AES's BSS: PD, then UDA, with its
    CDA and its five EVBs inside the block's 2,226 bytes."""
    booted = machine(label)
    first, second = booted.named(FIRST), booted.named(SECOND)
    assert booted.static_processes()[aes.AES_PD_COUNT - 1] == first
    assert booted.long(aes_boot.FIRST_ACCESSORY_BASEPAGE) & BUS == first.basepage
    assert booted.allocated_accessories() == (second,)
    assert not any(booted.long(aes.AES_ACCESSORY_PDS + index * LONG_BYTES) for index in range(1, aes_boot.ACCESSORY_SLOTS))
    block = range(second.pd, second.pd + aes_boot.ACCESSORY_BLOCK_BYTES)
    assert second.pd >= booted.long(addrs.SYSVAR_MEMBOT) and second.uda == second.pd + aes.PD_BYTES
    assert second.cda in block and second.uda + aes_boot.ACCESSORY_UDA_BYTES <= second.cda
    in_the_block = [evb for process in booted.waiting() for evb in process.events if evb in block]
    in_the_block += [evb for evb in booted.free_events() if evb in block]
    assert len(in_the_block) == supplied(aes_boot.ACCESSORY_EVB_COUNT_AT)


def test_the_loader_s_own_text_names_what_these_tests_read():
    """sndcli stores the first accessory's basepage at FIRST_ACCESSORY_BASEPAGE (an absolute-long operand of its own
    body); the allocator asks GEMDOS for ACCESSORY_BLOCK_BYTES."""
    body = bytes(BASE_IMAGE[aes_boot.SNDCLI:aes_boot.SNDCLI_END])
    assert struct.pack(">I", aes_boot.FIRST_ACCESSORY_BASEPAGE) in body
    opcode, asked = struct.unpack_from(">HI", BASE_IMAGE, aes_boot.ACCESSORY_BLOCK_ASKED_AT)
    assert opcode == aes_boot.MOVE_L_IMMEDIATE_TO_STACK and asked == aes_boot.ACCESSORY_BLOCK_BYTES


STACK_REACHED_AT_MOST = 0x80            # of the accessory's own stack: the trap's `movem.l d1-a6` on it, and a `bsr`


def written_by_the_accessory(booted, process, mode):
    """The words of its own TEXT and DATA a test accessory writes as it runs, `{offset from TEXT: bytes}` — each AS
    THE MACHINE HOLDS IT: the five answers it keeps, the id it found (kept as its message's target) and the sender's
    id in the message it sends."""
    symbols = aes_boot.accessory().symbols
    words = [symbols[name] for name in aes_boot.RESULT_WORDS]
    words += [symbols["acc_write_to"]] if mode & FIND else []
    words += [symbols["sent"] + SENDER_WORD * WORD_BYTES] if mode & WRITE else []
    text = booted.long(process.basepage + addrs.BASEPAGE_TBASE)
    return {at: booted.ram[text + at:text + at + WORD_BYTES] for at in words}


@every_accessory_boot
def test_each_accessory_is_the_file_on_the_disk_loaded_and_relocated_by_the_rom(label):
    """A LOADED ACCESSORY IS ITS FILE, WHOLE: every byte of TEXT and DATA the image on the disk holds for it (its mode
    word among them), the TEXT base added to each longword its relocation table names (`fs_pexec.relocated`) — but
    for the few words the accessory itself writes — and a BSS the loader cleared: the part of its stack no call
    reaches is zero, and so is the message buffer of an accessory no wait came back to."""
    booted = machine(label)
    built, disk = aes_boot.accessory(), booted.boot.disk
    fixups = aes_boot.fixups_of(built.file)
    text_bytes, data_bytes, bss_bytes, _symbols = aes_boot.lengths_of(built.file)
    loaded_bytes = text_bytes + data_bytes
    assert fixups, "the accessory is built with absolute longwords: a table that names none proves no relocation"
    for index, name in enumerate(aes_boot.ACCESSORY_NAMES):
        process = booted.named(name)
        text = booted.long(process.basepage + addrs.BASEPAGE_TBASE)
        assert text == process.basepage + aes_boot.BASEPAGE_BYTES
        on_disk = disk[accessory_disk.file_at(index) + aes_boot.PRG_HEADER_BYTES:][:loaded_bytes]
        mode = case.word_in(on_disk, built.symbols["acc_mode"])
        expected = bytearray(fs_pexec.relocated(on_disk, fixups, text))
        for at, word in written_by_the_accessory(booted, process, mode).items():
            expected[at:at + len(word)] = word
        assert booted.ram[text:text + loaded_bytes] == bytes(expected)
        stack_top = text + built.symbols["stack_top"]
        assert stack_top == text + loaded_bytes + bss_bytes
        stack_bottom = text + built.symbols["received"] + MESSAGE_BYTES
        assert not any(booted.ram[stack_bottom:stack_top - STACK_REACHED_AT_MOST])
        if not booted.results(process)["res_wakes"]:
            assert not any(booted.ram[text + built.symbols["received"]:stack_bottom])


# EVERY MODE ANY BATTERY BOOTS AN ACCESSORY IN — this battery's, and the screen manager's handlers' machines
# (`aes_gemctrl.ACCESSORY_MODES`: a window of each kind they need, a menu entry, the bar hidden), READ OFF THEM so a
# machine added there is held here the day it is.
MODES = tuple(sorted({QUIET, FIND, WRITE, MULTI, BUSY, REGISTER | HIDE,
                      *(mode for pair in aes_gemctrl.ACCESSORY_MODES.values() for mode in pair)}))


def test_the_disk_is_one_disk_to_the_machine_whatever_the_modes():
    """EVERYTHING THE MACHINE READS BEFORE `gem_entry` IS THE SAME BYTES FOR EVERY MODE PAIR: the boot sector (its
    serial), both FATs, the root directory — in fact every byte of the image outside the one longword of each
    accessory's own cluster that says its mode (a window's kind, then the flags). So one capture, made with the quiet pair's disk in the drive, is the
    pre-init machine of all of them: GEMDOS's cache and the driver's record are every pair's."""
    assert set(MODES) >= {mode for pair in aes_gemctrl.ACCESSORY_MODES.values() for mode in pair} and len(MODES) >= 12
    quiet = aes_boot.accessory_disk_of(QUIET, QUIET)
    mode_words = [accessory_disk.file_at(index) + accessory_disk.mode_word_at(aes_boot.accessory())
                  for index in range(len(aes_boot.ACCESSORY_NAMES))]
    assert all(at >= st_build.FIRST_DATA_SECTOR * st_build.SECTOR_BYTES for at in mode_words)
    assert quiet == accessory_disk.disk_path().read_bytes(), "the image the capture booted is not this tree's"
    for first in MODES:
        for second in MODES:
            # UNCACHED (`__wrapped__`): every pair once, here alone — the cache would hold all of them, 200 MB of disks
            # in one worker for the rest of its run, for the dozen pairs the machines ask again
            image = bytearray(aes_boot.accessory_disk_of.__wrapped__(first, second))
            assert [case.long_in(image, at) for at in mode_words] == [first, second]
            for at in mode_words:
                image[at:at + LONG_BYTES] = bytes(LONG_BYTES)
            assert bytes(image) == quiet


def test_a_relocation_table_is_read_with_its_skips():
    """The reader the test above stands on, over a table the accessory's own does not have: a fixup more than 254
    bytes past the one before, which the stream carries with a skip byte (`fs_pexec`'s encoder, the loader's own
    battery's)."""
    fixups = (4, 4 + 2 * fs_pexec.PRG_SKIP_DISTANCE + 6, 4 + 2 * fs_pexec.PRG_SKIP_DISTANCE + 10)
    program = fs_pexec.program("FAR", bytes(0x300), fixups=fixups)
    assert fs_pexec.PRG_SKIP in program.relocation
    assert aes_boot.fixups_of(program.file) == fixups
    assert aes_boot.fixups_of(fs_pexec.program("PLAIN", bytes(0x10)).file) == ()


@every_accessory_boot
def test_each_accessory_was_answered_its_own_id(label):
    """What the ROM's appl_init answered each accessory — kept in the accessory's own DATA — is the pid its PD holds."""
    booted = machine(label)
    for name in aes_boot.ACCESSORY_NAMES:
        process = booted.named(name)
        assert booted.results(process)["res_id"] == process.pid


def test_two_quiet_accessories_wait_for_a_message_having_done_nothing_else():
    booted = machine("two quiet accessories")
    for name in aes_boot.ACCESSORY_NAMES:
        process = booted.named(name)
        assert len(process.events) == 1 and booted.results(process)["res_wakes"] == 0
        assert booted.results(process)["res_find"] == booted.results(process)["res_write"] == aes_boot.NOT_CALLED


def received_by(booted, process):
    text = booted.long(process.basepage + addrs.BASEPAGE_TBASE)
    at = text + aes_boot.accessory().symbols["received"]
    return booted.ram[at:at + MESSAGE_BYTES]


def sent_by(booted, process):
    text = booted.long(process.basepage + addrs.BASEPAGE_TBASE)
    at = text + aes_boot.accessory().symbols["sent"]
    return booted.ram[at:at + MESSAGE_BYTES]


def test_the_first_accessory_finds_the_second_through_the_accessories_table_and_its_message_arrives():
    """THE DEBTS' MACHINE. appl_find by name answers the second accessory's pid — a PD only fpdnm's walk of `$c6b2[]`
    reaches; appl_write to it is answered 1; the second accessory was woken ONCE by its evnt_mesag and holds the
    sixteen bytes the first sent, the sender's id in them; and the first then waits SIX WAYS, on six EVBs."""
    booted = machine("the first finds the second, writes to it and waits six ways")
    first, second = booted.named(FIRST), booted.named(SECOND)
    results = booted.results(first)
    assert results["res_find"] == second.pid and results["res_write"] == 1 and results["res_wakes"] == 0
    assert booted.results(second)["res_wakes"] == 1
    message = received_by(booted, second)
    assert message == sent_by(booted, first)
    assert case.word_in(message, SENDER_WORD * WORD_BYTES) == first.pid
    assert len(first.events) == SIX_WAYS and len(second.events) == 1


def test_two_six_way_waits_leave_two_evbs_free_of_twenty():
    """PLAN §0'S INEQUALITY, MEASURED ONE WAIT SHORT OF IT: the desk and the screen manager hold three EVBs each,
    two accessories in a six-way evnt_multi six each — eighteen of the twenty supplied. An APPLICATION in PD0 asking
    six where the desk asks three makes it twenty-one against twenty: get_evb's empty free list is reachable."""
    booted = machine("both wait six ways")
    held = {process.pid: len(process.events) for process in booted.waiting()}
    supply = supplied(aes_boot.GEM_MAIN_EVB_COUNT_AT) + supplied(aes_boot.ACCESSORY_EVB_COUNT_AT)
    assert held[booted.named(FIRST).pid] == held[booted.named(SECOND).pid] == SIX_WAYS
    assert len(booted.free_events()) == supply - sum(held.values())
    assert sum(held.values()) - held[DESK_PID] + SIX_WAYS > supply


def test_a_message_written_to_the_desk_is_read_by_the_desk():
    """The first accessory's appl_write to pid 0 is answered 1, and by the first idle the desk has taken the sixteen
    bytes out of its pipe (the pipe's index is back at 0, the bytes still where they lay) and waits again."""
    booted = machine("the first writes to the desk")
    first, = [process for process in booted.waiting() if process.name == FIRST.encode()]
    desk, = [process for process in booted.waiting() if process.pid == DESK_PID]
    assert booted.results(first)["res_write"] == 1
    assert booted.word(desk.pd + aes.PD_QUEUE_INDEX) == 0
    assert booted.ram[desk.pd + aes.PD_QUEUE:desk.pd + aes.PD_QUEUE + MESSAGE_BYTES] == sent_by(booted, first)
    assert desk.waiting


# ---- THE DEVICE MODEL ------------------------------------------------------------------------------------------------------
def test_the_device_model_s_addresses_are_the_rom_s_own():
    """The blitter probe: the bus-error vector pointed at its own tail (`move.l #tail,8(a0)`), the touch of the
    blitter's registers right after, the tail restoring the vector. The floppy driver: Getbpb's record load. The
    disk vectors of the pre-init machine: three routines of the ROM. The horizontal blank's vector: the ROM's
    handler."""
    opcode, tail, displacement = struct.unpack_from(">HIH", BASE_IMAGE, aes_boot.BLITTER_PROBE_TOUCH - 8)
    assert (opcode, tail, displacement) == (MOVE_L_IMMEDIATE_TO_A0_DISPLACED, aes_boot.BLITTER_PROBE_FAULTED, aes_boot.VECTOR_BUS_ERROR)
    assert struct.unpack_from(">2H", BASE_IMAGE, aes_boot.BLITTER_PROBE_TOUCH) == aes_boot.BLITTER_PROBE_TOUCH_WORDS
    assert aes_boot.BLITTER_PROBE < aes_boot.BLITTER_PROBE_TOUCH < aes_boot.BLITTER_PROBE_FAULTED
    assert rom_word(aes_boot.FLOPPY_GETBPB_RECORD_LOAD) == aes_boot.ADDA_L_IMMEDIATE_A5
    assert rom_word(aes_boot.FLOPPY_BOOT_SECTOR_BUFFER_LOAD) == aes_boot.ADDA_L_IMMEDIATE_A1
    for capture in CAPTURES.values():
        for vector in (addrs.HDV_BPB, addrs.HDV_MEDIACH, addrs.HDV_RWABS):
            assert emu.ROM_BASE <= case.long_in(capture().ram, vector) < addrs.AES_ROM_GEM_ENTRY
        assert case.long_in(capture().ram, addrs.VECTOR_HBL) == addrs.ISR_HBL


@every_boot
def test_the_blitter_probe_took_its_bus_error_on_the_stack_it_ran_on(label):
    """THE MACHINE'S MEMORY WHERE THE PROBE'S TAIL IS ENTERED (read out of it there, not the model's own record): one
    group-0 frame at the supervisor stack pointer, inside the UDA of the process that asked (the desk) — a READ of
    supervisor data in its status word, the blitter's address, the touch's opcode, the status register at mask 7 as
    the probe raised it, a PC inside the probe. The frame is DEAD from that instruction on (the tail reloads SP from
    A2) and the desk's later calls write over it: nothing is claimed of it in the booted machine."""
    booted = machine(label)
    (at, frame), = booted.boot.bus_error_frame.items()
    status, access, opcode, stacked_sr, stacked_pc = aes_boot._BUS_ERROR_FRAME.unpack(frame)
    desk = booted.static_processes()[DESK_PID]
    assert desk.uda + aes.UDA_STATE_BYTES <= at < desk.uda + booted.static_uda_bytes()[DESK_PID]
    assert status & aes_boot.STATUS_READ and status & FUNCTION_CODE == aes_boot.STATUS_SUPERVISOR_DATA
    assert access == aes_boot.BLITTER_REGISTERS and opcode == aes_boot.BLITTER_PROBE_TOUCH_WORDS[0]
    assert aes_boot.BLITTER_PROBE_TOUCH < stacked_pc <= aes_boot.BLITTER_PROBE_FAULTED
    assert stacked_sr & SR_INTERRUPT_MASK == SR_INTERRUPT_MASK and stacked_sr & preinit_snapshot.SR_SUPERVISOR
    stored = {offset for start, length in booted.boot.stored for offset in range(start, start + length)}
    assert set(range(at, at + len(frame))) <= stored


FUNCTION_CODE = 0x7                     # a bus error's status word: the function code of the access


# ---- THE FLOPPY THROUGH THE FDC MODEL (D4 P5b): what each boot asks of the disk, DERIVED from the disk's layout ------------------
FLOPPY = boot_floppy.CONSTANTS
STEP_RATE = FLOPPY["WD1772_STEP_RATE_MASK"]
SEEK_VERIFY, SEEK = FLOPPY["WD1772_SEEK_VERIFY"] | STEP_RATE, FLOPPY["WD1772_SEEK"] | STEP_RATE
ONE_SECTOR_READ = (SEEK_VERIFY, FLOPPY["WD1772_READ_SECTOR"], SEEK)     # the lower driver's Floprd of one sector
ROOT = st_build.RESERVED_SECTORS + st_build.FAT_COPIES * st_build.SECTORS_PER_FAT      # the root directory's first record
GEMDOS_BUFFERS = (0x79c4, 0x7bc4)       # the two sector buffers GEMDOS's cache hands Rwabs here, in turn (measured)
DESK_INF_BUFFER = 0x10fb4               # the desk's own buffer DESKTOP.INF's first, whole sector is read straight into (measured)
BLANK_DISK, ACCESSORY_DISK = "the blank disk", "the accessories' disk"
SEVEN_DISK, INF_DISK, FILES_DISK = "the seven accessories' disk", "the DESKTOP.INF disk", "the files disk"
# THE BOOT OF EACH DISK, one machine each: every AES boot from a capture (review RP5b's REQ-1)
DISK_BOOTS = {BLANK_DISK: lambda: machine("the desk alone"), ACCESSORY_DISK: lambda: machine("two quiet accessories"),
              SEVEN_DISK: aes_boot.seven_accessory_machine, INF_DISK: aes_boot.inf_machine, FILES_DISK: aes_boot.files_machine}
every_disk_boot = pytest.mark.parametrize("disk", DISK_BOOTS)


@functools.cache
def disk_boot(disk):
    return DISK_BOOTS[disk]()


def file_records(start, file_bytes):
    """The records a file of `file_bytes` from record `start` occupies: whole clusters (GEMDOS reads them whole)."""
    return range(start, start + accessory_disk.clusters_of(file_bytes) * st_build.SECTORS_PER_CLUSTER)


def loads(files):
    """WHAT GEMDOS READS TO LOAD `files` ((first record, bytes), in order): each one's records, then the root's first
    record (the directory entry's access, measured: after every file)."""
    return [record for start, size in files for record in (*file_records(start, size), ROOT)]


def _inf_on(image):
    """DESKTOP.INF's first record and its size, found by its text in `image`."""
    text = aes_boot.default_inf()
    return image.index(text) // st_build.SECTOR_BYTES, len(text)


def _accessories(count):
    size = len(aes_boot.accessory().file)
    return [(accessory_disk.file_at(nth, size) // st_build.SECTOR_BYTES, size) for nth in range(count)]


@functools.cache
def records_of(disk):
    """`{disk: the records its boot reads, IN ORDER}`, derived from the disk's layout: the desk none (GEMDOS answers from
    what it cached before gem_entry); the accessory boots each accessory the loader takes (six of seven); the INF and
    files boots their DESKTOP.INF."""
    return {BLANK_DISK: [], ACCESSORY_DISK: loads(_accessories(len(aes_boot.ACCESSORY_NAMES))),
            SEVEN_DISK: loads(_accessories(aes_boot.ACCESSORY_SLOTS)),
            INF_DISK: loads([_inf_on(aes_boot.inf_disk_of())]), FILES_DISK: loads([_inf_on(aes_boot.files_disk_of())])}[disk]


def dma_targets(disk):
    """Where each read's DMA lands (measured): GEMDOS's two buffers in turn — but DESKTOP.INF's first, whole sector,
    straight into the desk's own buffer."""
    reads = len(records_of(disk))
    first = (DESK_INF_BUFFER,) if disk in (INF_DISK, FILES_DISK) else ()
    return [*first, *(GEMDOS_BUFFERS[nth % 2] for nth in range(reads - len(first)))]


def side_of(record):
    return record // st_build.SECTORS_PER_TRACK % st_build.HEADS


# ...and the chip and PSG port A every boot leaves (measured: the head on track 0 — the root read last — drive A: selected,
# side 0): the carry the blank track's launch leaves too (`CARRY_AT_THE_BLANK_TRACK`, below); what every continued run carries
CARRY_AT_THE_BLANK_TRACK = (0x24, "c47d00008000a40013000300a00000010100010000000000")
THE_CARRY_A_BOOT_LEAVES = CARRY_AT_THE_BLANK_TRACK


def disk_of_boot(label):
    return BLANK_DISK if label == "the desk alone" else ACCESSORY_DISK


def ledger_kinds(boot, kind):
    return [(a, b) for each, a, b in boot.fdc_events if each == kind]


def read_through_the_model(boot, disk):
    """The boot `boot` of `disk`, its floppy as the FDC model saw it: each record of `records_of(disk)` one Floprd
    (seek-verify, read, seek) on its side, in order — the records decoded from the stores — each DMA where measured, NO
    RESTORE, no DMA out; the chip and port A left as pinned; the floppy answered nowhere."""
    records = records_of(disk)
    assert ledger_kinds(boot, "command") == [(command, side_of(record)) for record in records for command in ONE_SECTOR_READ]
    assert aes_boot.records_read(boot.hardware_writes, boot.fdc_events) == records
    assert ledger_kinds(boot, "dma_in") == [(at, st_build.SECTOR_BYTES) for at in dma_targets(disk)]
    assert not ledger_kinds(boot, "dma_out")
    assert (boot.port_a, boot.fdc_chip.hex()) == THE_CARRY_A_BOOT_LEAVES
    assert boot.floppy == () and boot.devices == ()


@every_disk_boot
def test_each_boot_reads_its_disk_through_the_fdc_model_the_records_its_layout_says_in_order(disk):
    """(D4 P5b; review RP5b's REQ-1 / REQ-3: HEAD's "the root and each accessory's first sector are read", derived from
    the disk's layout, re-pinned on the FDC model — and IN ORDER.) No driver entry is answered: GEMDOS's Mediach and Rwabs
    run as the ROM's, and the ROM's lower driver reads through the model."""
    boot = disk_boot(disk).boot
    read_through_the_model(boot, disk)
    if disk in (ACCESSORY_DISK, SEVEN_DISK):
        assert {ROOT} | {start for start, _size in _accessories(2)} <= set(aes_boot.records_read(boot.hardware_writes,
                                                                                                 boot.fdc_events))


@every_boot
def test_the_boot_reads_its_disk_through_the_fdc_model_one_sector_at_a_time_and_writes_nothing(label):
    """...on every accessory mode too: the same reads (a mode is a word of an accessory's text, which the loader reads in
    place), the disk lent read-only and left as it was."""
    booted = machine(label)
    read_through_the_model(booted.boot, disk_of_boot(label))
    if label == "the desk alone":
        assert booted.boot.disk == aes_boot.blank_disk()
        return
    modes = (booted.accessory_word(booted.named(name), "acc_mode") for name in aes_boot.ACCESSORY_NAMES)
    assert booted.boot.disk == aes_boot.accessory_disk_of(*modes)


def _reads_of(hardware_writes):
    """`hardware_writes` cut at each read's first store (its track register's select): `(before, [each read's stores])`."""
    track = FLOPPY["FDC_MODE_TRACK"]
    cuts = [nth for nth, (at, _w, value) in enumerate(hardware_writes) if at == aes_boot.FDC_MODE and value == track]
    pieces = [hardware_writes[lo:hi] for lo, hi in zip(cuts, (*cuts[1:], len(hardware_writes)))]
    return hardware_writes[:cuts[0]], pieces


@pytest.mark.parametrize("negative", ("a wrong record, the same stores", "two reads swapped"))
def test_a_read_of_the_wrong_record_or_out_of_order_is_caught(negative):
    """THE NEGATIVES (review RP5b's REQ-3): the accessory boot's stores re-cut — the sector values of two reads exchanged
    (every store's value kept: the multiset R-P5b-2 pins is the same), or two reads' stores exchanged whole — is caught by
    the records decoded, where the store multiset alone sees nothing."""
    boot = disk_boot(ACCESSORY_DISK).boot
    before, reads = _reads_of(tuple(boot.hardware_writes))
    if negative == "two reads swapped":
        reads[0], reads[3] = reads[3], reads[0]
    else:
        sector = FLOPPY["FDC_MODE_SECTOR"]

        def sector_at(read):
            return next(nth + 1 for nth, (at, _w, value) in enumerate(read) if at == aes_boot.FDC_MODE and value == sector)
        one, other = sector_at(reads[0]), sector_at(reads[1])
        reads[0], reads[1] = (reads[0][:one] + reads[1][other:other + 1] + reads[0][one + 1:],
                              reads[1][:other] + reads[0][one:one + 1] + reads[1][other + 1:])
    tampered = before + sum(reads, ())
    assert aes_boot.fdc_register_stores(tampered) == aes_boot.fdc_register_stores(boot.hardware_writes)
    assert aes_boot.records_read(tampered, boot.fdc_events) != records_of(ACCESSORY_DISK)


def test_a_continued_run_that_reads_nothing_carries_the_boot_s_chip_and_port_a_and_keeps_a_ledger_of_its_own():
    """`continued` CARRIES THE CARRY (R-D4-2: leg to leg) — THROUGH THE FDC MODEL since D4 P5c2: a run that reads no
    disk leaves the chip and port A it started from, the boot's, and an FDC ledger of its own, empty: not the boot's,
    which it did not make."""
    booted = machine("two quiet accessories")
    on = booted.continued(aes_boot.mouse_to(*aes_event.THE_VIEW_TITLE_S_POINT))
    assert (on.boot.fdc_chip, on.boot.port_a) == (booted.boot.fdc_chip, booted.boot.port_a) != (None, None)
    assert booted.boot.fdc_events and on.boot.fdc_events == ()


def test_a_boot_and_a_launch_leave_the_fdc_model_disarmed():
    """(Review RP5b's NIT-6.) The model is the run's alone: after a boot — and after a B4 launch — it is DISARMED, so the
    next run in the process never inherits its bays or its chip."""
    capture, disk = aes_boot.preinit(), aes_boot.blank_disk()
    aes_boot._booted.derive(capture, disk, aes_boot._carry_into(disk))
    assert not emu.fdc_armed()
    boot_launch.run(boot.midboot_machine(), bytes(disk), boot_launch.GEM_ENTRY, ())
    assert not emu.fdc_armed()


# ---- D4 P5c2: A RUN CONTINUED FROM A MACHINE RUNS THE FLOPPY THROUGH THE FDC MODEL ---------------------------------------
# No driver entry answered (`aes_boot.continued_through_the_model`): the ROM's own driver from the carry the machine holds,
# the disks lent writable and handed back, the ledger, chip and port A the run left on the `Boot`. A step that opens drive
# A:'s window reads its directory: MEASURED, its ledger's length.
A_OPENED = "A: opened"
FDC_EVENTS_OF_A_OPENED = 48


def test_a_continued_run_that_reads_the_disk_talks_to_the_fdc_model_from_the_carry_its_machine_holds():
    """drive A:'s window opened: no call answered at the driver's entries, the step's own FDC ledger (as many events as
    measured), the chip it left not the one it started from — and THE CARRY'S NEGATIVE: the same step from another chip
    talks to the FDC otherwise. MEASURED, the one that does: the files disk's carry (its chip's track register says
    track 1) — the mid-boot's (`boot_launch.carry_at_the_mid_boot`) leaves the same ledger, chip and port A."""
    import aes_desk
    chain = aes_desk.CHAINS[A_OPENED]
    before = aes_desk.MACHINES[chain.after]()
    step = aes_desk.walked(A_OPENED).steps[0].boot
    assert step.floppy == () and len(step.fdc_events) == FDC_EVENTS_OF_A_OPENED
    assert aes_boot.carry_of_the_machine(before.boot) != aes_boot.carry_of_the_machine(step)
    received = tuple(chain.steps[0].hand(before))
    assert aes_boot.continued.derive(before.boot, received).fdc_events == step.fdc_events
    other = aes_boot._carry_into(aes_boot.files_disk_of())
    elsewhere = before.boot._replace(fdc_chip=other.chip, port_a=other.port_a)
    assert aes_boot.continued.derive(elsewhere, received).fdc_events != step.fdc_events, "another carry, the same ledger"
    assert not emu.fdc_armed()


def _refusing_model(monkeypatch):
    real = boot_launch.fdc_left
    monkeypatch.setattr(boot_launch, "fdc_left", lambda carry: (real(carry)[0], ["THE MODEL'S OWN REFUSAL"], None, None))


def test_a_continuation_or_a_served_run_the_fdc_model_refuses_is_refused_by_name_and_leaves_it_disarmed(monkeypatch):
    """A RUN THE MODEL REFUSES IS NO MACHINE: `continued` and `served` read the model's causes (`boot_launch.fdc_left`) and
    are refused BY NAME — each run's own — the model disarmed after. (No real ROM run here reaches one of the model's
    refusals: measured over every chain, D4 P5c2; the causes are replaced, nothing of the machine is staged.)"""
    booted = machine("two quiet accessories")
    at_the_desk = aes_boot.booted(aes_boot.preinit(), aes_boot.blank_disk(), until=addrs.AES_ROM_DESKMAIN)
    _refusing_model(monkeypatch)
    with pytest.raises(aes_boot.Refused, match="THE CONTINUATION: THE MODEL'S OWN REFUSAL"):
        aes_boot.continued.derive(booted.boot, (aes_boot.mouse_to(*aes_event.THE_VIEW_TITLE_S_POINT),))
    assert not emu.fdc_armed()
    with pytest.raises(aes_boot.Refused, match="THE SERVED RUN: THE MODEL'S OWN REFUSAL"):
        aes_boot.served.derive(at_the_desk, 0, until=addrs.AES_ROM_GEM_MAIN)
    assert not emu.fdc_armed()


# The served run from the blank desk to gem_main's next entry reads NOTHING off the disk — MEASURED: its ledger is empty.
FDC_EVENTS_OF_THE_SERVED_TEARDOWN = 0


def test_a_served_run_goes_on_from_the_carry_its_boot_holds_and_carries_what_it_left():
    """THE SERVED DOOR THROUGH THE FDC MODEL (D4 P5c2): deskmain answered 0 at its entry, the run on to gem_main's next
    entry — from the carry the stopped boot holds, its `Boot` holding the ledger, chip and port A it left: a run that
    reads nothing leaves the carry it began from."""
    at_the_desk = aes_boot.booted(aes_boot.preinit(), aes_boot.blank_disk(), until=addrs.AES_ROM_DESKMAIN)
    on = aes_boot.served(at_the_desk, 0, until=addrs.AES_ROM_GEM_MAIN)
    assert on.floppy == () and on.fdc_chip is not None and on.port_a is not None
    assert len(on.fdc_events) == FDC_EVENTS_OF_THE_SERVED_TEARDOWN
    assert aes_boot.carry_of_the_machine(on) == aes_boot.carry_of_the_machine(at_the_desk)
    assert not emu.fdc_armed()


def test_a_served_run_runs_with_its_model_s_seeds_and_hands_back_what_its_model_left():
    """THE SERVED RUN'S FLOPPY PATH (review RP5c2's R4) — `continued`'s too: both run through `_run_through_the_model`.
    No served run reads the disk (the teardown's ledger is empty), so what the run hands back is told from what it began
    with by A SPY: the model the run is lent, its `left` and `disks` moved. The run is laid with that model's seeds,
    and its `Boot` holds the chip, port A and disk the model left — never the stopped boot's."""
    at_the_desk = aes_boot.booted(aes_boot.preinit(), aes_boot.blank_disk(), until=addrs.AES_ROM_DESKMAIN)
    the_model, the_run = aes_boot.continued_through_the_model, aes_boot._Run
    moved_chip, moved_port, moved_disk = bytes(len(at_the_desk.fdc_chip)), at_the_desk.port_a ^ 1, b"the model's own"
    lent, laid = [], []

    def spied_model(memory, boot):
        model = the_model(memory, boot)
        left = model.left
        model.left = lambda what: (left(what)[0], moved_chip, moved_port)
        model.disks = lambda: (moved_disk, None)
        lent.append(model)
        return model

    class SpiedRun(the_run):
        def __init__(self, *arguments, seeds=None, **named):
            laid.append(seeds)
            super().__init__(*arguments, seeds=seeds, **named)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(aes_boot, "continued_through_the_model", spied_model)
        patch.setattr(aes_boot, "_Run", SpiedRun)
        on = aes_boot.served.derive(at_the_desk, 0, until=addrs.AES_ROM_GEM_MAIN)
    (model,) = lent
    assert laid == [model.seeds] and model.seeds
    assert (on.fdc_chip, on.port_a, on.disk) == (moved_chip, moved_port, moved_disk) and on.ran_on


def test_the_drive_b_label_is_the_ledger_s_command_of_drive_b():
    """`aes_boot.commanded_drive_b`: a ledger with one command of drive 1 commands drive B:, one of drive 0 alone does not
    (an FDC ledger command's `b` is `(drive << 8) | side`)."""
    assert aes_boot.commanded_drive_b((("command", 0x80, 0x100),)) and aes_boot.commanded_drive_b((("command", 0x80, 0x101),))
    assert not aes_boot.commanded_drive_b((("command", 0x80, 0x001), ("poll", 0xfe, 0x100), ("read", 0x100, 0x100)))


def test_the_gpip_reads_of_a_run_through_the_model_are_its_ledger_s_polls_the_done_line_s_aside():
    """`aes_boot.gpip_polls_unasserted`: of the model's polls, those that saw the FDC's line NOT asserted (bit 5 high),
    counted — a done poll (bit 5 low) is the FDC's, served by the model."""
    assert aes_boot.gpip_polls_unasserted((("poll", 0xfe, 3), ("poll", 0xde, 5), ("command", 0x80, 0), ("poll", 0xff, 1))) == 4
    assert aes_boot.gpip_polls_unasserted((("poll", 0xde, 5),)) == 0
    assert aes_boot.gpip_bytes_unasserted((("poll", 0xfe, 3), ("poll", 0xde, 5), ("poll", 0xff, 1))) == {0xfe, 0xff}


FLOPPY_SAVE_AT = 0xfc1c48                # `movem.l d3-d7/a3-a6,$a28`: the lower driver's common entry
MOVEM_TO_ABSOLUTE_LONG = 0x48f9


def test_the_driver_s_save_area_is_the_rom_s_movem_s_nine_registers_and_a_class_only_where_every_run_commanded():
    """RULING R-P5c2-3 "Named by-nature class": the span is the ROM's own save of its caller's registers — `$fc1c48`'s
    `movem.l` to `FLOPPY_SAVE_AREA`, its mask NINE registers (d3-d7, a3-a6) — up to drive A:'s record. A class only where
    EVERY run compared commanded the FDC; one that commanded nothing (polls, reads of its registers alone) names none."""
    mask, at = struct.unpack_from(">HI", BASE_IMAGE, FLOPPY_SAVE_AT + 2)
    assert struct.unpack_from(">H", BASE_IMAGE, FLOPPY_SAVE_AT)[0] == MOVEM_TO_ABSOLUTE_LONG
    assert bin(mask).count("1") == aes_boot.FLOPPY_SAVED_REGISTERS and at == aes_boot.FLOPPY_SAVE_SPAN[0]
    assert aes_boot.FLOPPY_SAVE_SPAN[1] == aes_boot._FLOPPY_H["FLOPPY_RECORD_A"]
    commanded, quiet = (("poll", 0xfe, 1), ("command", 0x80, 0)), (("poll", 0xfe, 1), ("read", 0xff8604, 0x80))
    assert aes_boot.fdc_commanded(commanded) and not aes_boot.fdc_commanded(quiet) and not aes_boot.fdc_commanded(())
    assert aes_boot.the_driver_s_save_area(True, True) == {aes_boot.THE_DRIVER_S_SAVE_AREA: aes_boot.FLOPPY_SAVE_SPAN}
    for some in ((True, False), (False, True), (False, False), ()):
        assert aes_boot.the_driver_s_save_area(*some) == {}


class _PolledThroughTheModel:
    """The two figures `devices_answered` reads off a run through the model, laid by hand (a unit of the vet alone)."""
    labelled = frozenset()

    def __init__(self, fdc_events):
        self.gpip_polls_unasserted = aes_boot.gpip_polls_unasserted(fdc_events)
        self.gpip_bytes_unasserted = aes_boot.gpip_bytes_unasserted(fdc_events)


PRINTER_S_BYTE = aes_boot.THE_PRINTER_S_PORT["hw_seed"][addrs.MFP_GPIP]
FDC_DONE_POLL = ("poll", PRINTER_S_BYTE & ~boot_late.GPIP_INTRQ, 9)       # the FDC's line asserted: the model's own


PRINTER_BUSY = 0x01                     # GPIP bit 0: the Centronics BUSY line, another byte than the printer's ready one


def test_a_printer_run_lays_the_model_s_seeds_only_where_they_declare_the_printer_s_gpip():
    """RULING R-P5c2-1, ITS SEEDS (review RP5c2's R2): a run with the printer on line through the FDC model takes the
    model's seeds when they declare the printer's GPIP byte; seeds that declare ANY OTHER byte are refused — never the
    printer's port silently dropped for theirs, nor theirs for it."""
    carry, memory = boot_launch.carry_at_the_mid_boot(), bytearray(BASE_IMAGE)
    aes_boot._Run(memory, boot_launch.NO_ANSWER, 1, printer=True, seeds=boot_launch.fdc_seeds(carry, PRINTER_S_BYTE))
    with pytest.raises(ValueError, match="another GPIP"):
        aes_boot._Run(memory, boot_launch.NO_ANSWER, 1, printer=True,
                      seeds=boot_launch.fdc_seeds(carry, PRINTER_S_BYTE ^ PRINTER_BUSY))


def test_a_printer_poll_through_the_model_is_counted_and_must_read_the_printer_s_byte():
    """RULING R-P5c2-1 "A + value check": through the model a printer's BUSY poll is a ledger poll that saw the FDC's
    line not asserted — counted one a byte handed, and EACH MUST READ THE PRINTER'S PORT BYTE: a poll of another byte
    (here the BUSY line high as well) is refused by name though the count matches; a done poll is the FDC's, not counted."""
    printed = b"AB"
    right = _PolledThroughTheModel((FDC_DONE_POLL, ("poll", PRINTER_S_BYTE, 2)))
    assert aes_boot.devices_answered(right, (), printed) == (aes_boot.THE_PRINTER,)
    wrong_byte = PRINTER_S_BYTE | 1
    wrong = _PolledThroughTheModel((FDC_DONE_POLL, ("poll", PRINTER_S_BYTE, 1), ("poll", wrong_byte, 1)))
    with pytest.raises(aes_boot.Refused, match=f"read {PRINTER_S_BYTE:#x}, {wrong_byte:#x} with the FDC's line not asserted"):
        aes_boot.devices_answered(wrong, (), printed)
    with pytest.raises(aes_boot.Refused, match="handed the printer 2 byte"):
        aes_boot.devices_answered(_PolledThroughTheModel((FDC_DONE_POLL,)), (), printed)


# THE CARRY INTO EACH CAPTURE (R-P5-2 "Launch on its own disk"): `{the capture's disk: (port A, the chip)}` the ROM's own
# B4 launch on that disk leaves at gem_entry, from the mid-boot capture with B6's carry — MEASURED: one carry for every
# capture but the files one, whose driver record says track 1 (its last launch read was on track 1).
CARRY_AT_GEM_ENTRY = {
    BLANK_DISK: CARRY_AT_THE_BLANK_TRACK, ACCESSORY_DISK: CARRY_AT_THE_BLANK_TRACK, SEVEN_DISK: CARRY_AT_THE_BLANK_TRACK,
    INF_DISK: CARRY_AT_THE_BLANK_TRACK, FILES_DISK: (0x25, "c47b00008000a00013010101a00000010100010100000000"),
}
CAPTURE_DISKS = {
    BLANK_DISK: aes_boot.blank_disk, ACCESSORY_DISK: lambda: aes_boot.accessory_disk_of(QUIET, QUIET),
    SEVEN_DISK: lambda: aes_boot.seven_accessory_disk_of(*(QUIET,) * len(aes_boot.SEVEN_ACCESSORY_NAMES)),
    INF_DISK: aes_boot.inf_disk_of, FILES_DISK: aes_boot.files_disk_of,
}
# ...and every other disk a boot is asked with: one disk to its capture's machine (a word, a line of a file the launch
# never reads), so one carry
VARIANT_DISKS = {
    "accessories, the first busy": (ACCESSORY_DISK, lambda: aes_boot.accessory_disk_of(BUSY, QUIET)),
    "DESKTOP.INF, as text": (INF_DISK, lambda: aes_boot.inf_disk_of(aes_boot.VIEW_AS_TEXT)),
    "DESKTOP.INF, the resolution changed": (
        INF_DISK, lambda: aes_boot.inf_disk_of(aes_boot.VIEW_AS_ICONS, aes_boot.RESOLUTION_CHANGED)),
    "the cartridge's line a drive": (INF_DISK, aes_boot.cartridge_drive_disk),
    "files, as text": (FILES_DISK, lambda: aes_boot.files_disk_of(aes_boot.VIEW_AS_TEXT)),
}


@pytest.mark.parametrize("disk", CAPTURE_DISKS)
def test_each_capture_s_carry_is_the_rom_s_own_launch_on_its_disk(disk):
    """DERIVED, NEVER DECLARED (R-D4-2, R-P5-2): the carry a boot from the capture starts from is what the ROM's B4
    launch on that disk leaves, run from the mid-boot capture with B6's own carry (`$fc047a`) — pinned by value."""
    carry = aes_boot._carry_into(CAPTURE_DISKS[disk]())
    launch, _elsewhere = boot_launch.run(boot.midboot_machine(), bytes(CAPTURE_DISKS[disk]()), boot_launch.GEM_ENTRY, (),
                                         carry=boot_launch.carry_at_the_mid_boot())
    assert carry == boot_launch.carry_of(launch)
    assert (carry.port_a, carry.chip.hex()) == CARRY_AT_GEM_ENTRY[disk]


@pytest.mark.parametrize("variant", VARIANT_DISKS)
def test_a_disk_patched_where_the_launch_never_reads_has_its_capture_s_carry(variant):
    disk, disk_of = VARIANT_DISKS[variant]
    assert aes_boot._carry_into(disk_of()) == aes_boot._carry_into(CAPTURE_DISKS[disk]())


def test_a_kept_boot_asked_inside_a_held_profile_runs_nothing(tmp_path, monkeypatch):
    """THE CONTRACT (review RP5b's REQ-4; `aes_event.vet_the_profile_is_free`: "a kept derivation asked beforehand is
    served and runs nothing"): the carry is kept as the boot is, so a boot already kept, asked while a measurement holds
    the cycle profile, is SERVED — not refused, and the profile's tallies not reset (nothing ran: still zero). Over a cache
    of the test's own, made here first (so the question holds whatever ran before it); sampling, which makes a served
    answer again on purpose, switched off for it."""
    monkeypatch.setattr(derived, "ROOT", tmp_path / "derived")
    monkeypatch.setattr(derived, "_CLAIMS_HELD", [])
    monkeypatch.delenv(derived.DERIVED_OFF, raising=False)
    monkeypatch.setattr(derived, "_candidate_is_the_project_s", lambda: True)
    monkeypatch.setattr(derived, "SAMPLED_ONE_IN", 0)
    capture, disk = aes_boot.files_preinit(), aes_boot.files_disk_of()
    def as_a_fresh_process():               # ...nothing remembered in this one: what a new process finds
        for per_process in (aes_boot._midboot, aes_boot._carry_of_the_disk, boot_launch.carry_at_gem_entry):
            getattr(per_process, "cache_clear", lambda: None)()
    as_a_fresh_process()
    kept = aes_boot.booted(capture, disk)       # ...made into the test's own cache: the boot AND its carry
    as_a_fresh_process()
    emu.prof_enable(True)
    emu.prof_reset()
    try:
        with aes_event.profile_held("the contract's own measurement"):
            served = aes_boot.booted(capture, disk)
        ran = emu.prof_cycles(0, RAM_BYTES) + emu.prof_cycles(emu.ROM_BASE, emu.ROM_END)
        assert ran == 0, "the served boot ran something under the held profile"
    finally:
        emu.prof_enable(False)
    assert served == kept


def test_the_blank_disk_s_carry_on_the_files_capture_is_caught():
    """THE NEGATIVE (R-P5-2): the files capture booted from ANOTHER disk's carry — the blank one's, its head on track 0
    where the capture's record says 1 — sends the first read through the recalibrate arm (a restore, $03: 14 commands)
    that Hatari never took; from its own, the boot's FDC ledger is its reads alone, and it leaves the blank track's carry
    (the head back on track 0, the root read last) where it began from the files disk's."""
    capture, disk = aes_boot.files_preinit(), aes_boot.files_disk_of()
    own = aes_boot._booted.derive(capture, disk, aes_boot._carry_into(disk))
    other = aes_boot._booted.derive(capture, disk, aes_boot._carry_into(aes_boot.blank_disk()))
    restore = FLOPPY["WD1772_RESTORE"] | STEP_RATE
    assert [a for a, _b in ledger_kinds(own, "command")] == list(ONE_SECTOR_READ) * len(records_of(FILES_DISK))
    assert (own.port_a, own.fdc_chip.hex()) == THE_CARRY_A_BOOT_LEAVES != CARRY_AT_GEM_ENTRY[FILES_DISK]
    assert restore in [a for a, _b in ledger_kinds(other, "command")] and other.fdc_events != own.fdc_events


def test_a_disk_the_machine_did_not_boot_with_is_refused():
    """The model swaps no disk in: one of another geometry, and one of the right geometry and ANOTHER SERIAL (the
    accessories' over the capture made with the blank one, and the other way round), are refused by name before a
    single instruction runs."""
    other = bytearray(aes_boot.blank_disk())
    other[st_build.BPB_AT + 2] = 2 * st_build.SECTORS_PER_CLUSTER
    with pytest.raises(aes_boot.Refused, match="another geometry"):
        aes_boot.Floppy(make_image(pre_pokes()), other)
    for capture, disk in ((aes_boot.preinit, aes_boot.accessory_disk_of(QUIET, QUIET)),
                          (aes_boot.accessory_preinit, aes_boot.blank_disk())):
        with pytest.raises(aes_boot.Refused, match="booted with another disk"):
            aes_boot.booted.derive(capture(), disk)


def pre_pokes():
    return {0: pre().ram}


def test_the_floppy_answers_drive_a_alone_only_inside_the_disk_and_a_getbpb_rewrites_nothing_of_the_disk_logged_in():
    """(Band 6 wave 4: a Getbpb of the disk logged in, which the disk copy asks of its source, is served — the boot
    sector read into the driver's buffer again, the mode stored; the record, which holds this disk, is not laid.)"""
    memory = make_image(pre_pokes())
    floppy = aes_boot.Floppy(memory, aes_boot.blank_disk())
    stack = harness.emu.STACK_TOP
    entry = {function: at for at, function in floppy.entries.items()}

    def call(function, *words):
        memory[stack + LONG_BYTES:stack + LONG_BYTES + len(words) * WORD_BYTES] = struct.pack(f">{len(words)}H", *words)
        return floppy.served(entry[function], stack)[0]

    assert call(aes_boot.MEDIACH, aes_boot.DRIVE_A) == addrs.MEDIACH_UNCHANGED
    with pytest.raises(aes_boot.Refused, match="drive A: alone"):
        call(aes_boot.MEDIACH, aes_boot.DRIVE_A + 1)
    assert call(aes_boot.GETBPB, aes_boot.DRIVE_A) == floppy.record
    assert [at for at, _data in floppy.laid_by_the_last_call()] == [aes_boot.driver_boot_sector(memory), aes_boot.driver_mode(memory)]
    past = len(floppy.disk) // st_build.SECTOR_BYTES
    with pytest.raises(aes_boot.Refused, match="leaves the disk"):
        call(aes_boot.RWABS, 0, 0, 0x8000, 1, past, aes_boot.DRIVE_A)
    with pytest.raises(aes_boot.Refused, match="drive A: alone"):
        call(aes_boot.RWABS, 0, 0, 0x8000, 1, 0, aes_boot.DRIVE_A + 1)
    buffer, record = 0x8000, st_build.RESERVED_SECTORS - 1       # the boot sector and the first of the FAT: neither empty
    assert call(aes_boot.RWABS, 0, buffer >> 16, buffer & 0xffff, 2, record, aes_boot.DRIVE_A) == 0
    at = record * st_build.SECTOR_BYTES
    assert all(any(floppy.disk[at + sector * st_build.SECTOR_BYTES:][:st_build.SECTOR_BYTES]) for sector in range(2))
    assert memory[buffer:buffer + 2 * st_build.SECTOR_BYTES] == floppy.disk[at:at + 2 * st_build.SECTOR_BYTES]


@every_boot
def test_the_hardware_the_boot_touches_is_the_hardware_declared(label):
    """Every I/O read was served by a declaration — the palette's sixteen words and the resolution byte, each as the
    capture read it — or by the kit's own model of the keyboard ACIA's status; every off-image store is a byte for
    the IKBD — or, since D4 P5b (ruling R-P5b-2 "Accept, pinned by value"), one of the FDC/DMA registers the kit's
    model serves, each store held BY VALUE (`FDC_REGISTER_STORES`). (A read of anything else refuses the boot before it
    is kept.)"""
    boot = machine(label).boot
    declared = aes_boot.io_seed_of(pre_of(label))
    for at, width, value in boot.io_reads:
        assert value == int.from_bytes(bytes(declared[at + offset] for offset in range(width)), "big")
    palette = {preinit_snapshot.SHIFTER_PALETTE + index * WORD_BYTES for index in range(addrs.SHIFTER_PALETTE_ENTRIES)}
    assert {at for at, _width, _value in boot.io_reads} == palette | {preinit_snapshot.SHIFTER_RESOLUTION}
    assert {at for at, _value in boot.hardware_reads} == {addrs.IKBD_ACIA_STATUS}
    the_off_image_stores_are_declared(boot, disk_of_boot(label))


# THE FDC/DMA REGISTERS A BOOT STORES TO (R-P5b-2), ON EVERY BOOT (review RP5b's REQ-1): the DMA chip's register window and
# mode words (words) and the DMA address's three bytes — nothing else of the block — each store `(address, width, value):
# how many`, MEASURED: the mode words select a register (`$80` the status/command, `$82` track, `$84` sector, `$86` data,
# `$90`/`$190` the sector count, the direction bit toggled round it: the DMA cleared), and the window carries each one's
# value (a track, a sector, a command); the address is where the DMA lands (GEMDOS's buffers; the desk's, `$010fb4`, for
# DESKTOP.INF's first sector).
_ACCESS, _MODE, _HI, _MID, _LO = aes_boot.FDC_REGISTERS


def _modes(reads):
    """The mode words each one-sector read stores, `reads` of them (measured: the same on every boot)."""
    return {(_MODE, 2, 0x80): 4 * reads, (_MODE, 2, 0x82): reads, (_MODE, 2, 0x84): reads, (_MODE, 2, 0x86): 2 * reads,
            (_MODE, 2, 0x90): 3 * reads, (_MODE, 2, 0x190): reads}


def _commands(reads):
    return {(_ACCESS, 2, SEEK): reads, (_ACCESS, 2, SEEK_VERIFY): reads, (_ACCESS, 2, FLOPPY["WD1772_READ_SECTOR"]): reads}


_THE_INF_S_DMA = {(_HI, 1, 0x00): 2, (_HI, 1, 0x01): 1, (_MID, 1, 0x0f): 1, (_MID, 1, 0x79): 1, (_MID, 1, 0x7b): 1,
                  (_LO, 1, 0xb4): 1, (_LO, 1, 0xc4): 2}
FDC_REGISTER_STORES = {
    BLANK_DISK: {},
    ACCESSORY_DISK: {**_modes(6), **_commands(6), (_ACCESS, 2, 0x00): 6, (_ACCESS, 2, 0x01): 19, (_ACCESS, 2, 0x02): 1,
                     (_ACCESS, 2, 0x03): 3, (_ACCESS, 2, 0x04): 1,
                     (_HI, 1, 0x00): 6, (_MID, 1, 0x79): 3, (_MID, 1, 0x7b): 3, (_LO, 1, 0xc4): 6},
    SEVEN_DISK: {**_modes(18), **_commands(18), (_ACCESS, 2, 0x00): 18, (_ACCESS, 2, 0x01): 56, (_ACCESS, 2, 0x02): 2,
                 (_ACCESS, 2, 0x03): 8, **{(_ACCESS, 2, sector): 1 for sector in range(4, 10)},
                 (_HI, 1, 0x00): 18, (_MID, 1, 0x79): 9, (_MID, 1, 0x7b): 9, (_LO, 1, 0xc4): 18},
    INF_DISK: {**_modes(3), **_commands(3), (_ACCESS, 2, 0x00): 3, (_ACCESS, 2, 0x01): 10, (_ACCESS, 2, 0x02): 1,
               (_ACCESS, 2, 0x03): 1, **_THE_INF_S_DMA},
    FILES_DISK: {**_modes(3), **_commands(3), (_ACCESS, 2, 0x00): 2, (_ACCESS, 2, 0x01): 10, (_ACCESS, 2, 0x03): 1,
                 (_ACCESS, 2, 0x05): 1, (_ACCESS, 2, 0x06): 1, **_THE_INF_S_DMA},
}


def the_off_image_stores_are_declared(boot, disk):
    """R-P5b-2's set: every off-image store a byte for the IKBD (one a status poll) or an FDC/DMA register store, those BY
    VALUE as pinned for `disk` — nothing else joins."""
    others = [(at, width) for at, width, _value in boot.hardware_writes if at not in aes_boot.FDC_REGISTERS]
    assert set(others) == {(addrs.IKBD_ACIA_DATA, 1)} and len(boot.hardware_reads) == len(others)
    assert aes_boot.fdc_register_stores(boot.hardware_writes) == FDC_REGISTER_STORES[disk]


@every_disk_boot
def test_each_boot_s_off_image_stores_are_the_ikbd_s_and_the_fdc_s_by_value(disk):
    the_off_image_stores_are_declared(disk_boot(disk).boot, disk)


def test_an_off_image_store_outside_the_two_is_seen():
    """THE NEGATIVE ("nothing else joins"): the DESKTOP.INF boot with one more off-image store, to the MFP's GPIP — a byte
    of neither the IKBD nor the FDC/DMA block — is not the declared set."""
    boot = disk_boot(INF_DISK).boot
    the_off_image_stores_are_declared(boot, INF_DISK)
    with pytest.raises(AssertionError):
        the_off_image_stores_are_declared(boot._replace(hardware_writes=(*boot.hardware_writes, (addrs.MFP_GPIP, 1, 0))), INF_DISK)


@pytest.mark.parametrize("negative", ("a value moved", "a store dropped", "a stray store"))
def test_an_fdc_register_store_of_another_value_is_seen(negative):
    """THE NEGATIVES (R-P5b-2; review RP5b's mutants R8 / R14): the DESKTOP.INF boot's stores with ONE value moved (the
    sector register's `$01` written `$02` once), its DMA-high `$01` dropped, or one stray mode word added — each not the
    pinned set."""
    writes = tuple(disk_boot(INF_DISK).boot.hardware_writes)
    assert aes_boot.fdc_register_stores(writes) == FDC_REGISTER_STORES[INF_DISK]
    if negative == "a stray store":
        tampered = writes + ((_MODE, 2, 0x86),)
    else:
        at = writes.index((_ACCESS, 2, 0x01) if negative == "a value moved" else (_HI, 1, 0x01))
        tampered = writes[:at] + (((_ACCESS, 2, 0x02),) if negative == "a value moved" else ()) + writes[at + 1:]
    assert aes_boot.fdc_register_stores(tampered) != FDC_REGISTER_STORES[INF_DISK]


@every_boot
def test_the_palette_the_boot_read_is_the_palette_the_vdi_realized(label):
    """`vq_color` over every pen stores what the shifter answered, per mille, in the VDI's own table — and the booted
    machine's table is the post-boot snapshot's: the palette the capture carried out of Hatari is the one Hatari's
    own boot read. (A boot answered another palette realizes another table: the declaration is not decoration.)"""
    booted = machine(label)
    at, size = vdi.LINEA_REQ_COL, vdi.VDI_REQ_COL_WORDS * WORD_BYTES
    assert any(booted.ram[at:at + size]) and booted.ram[at:at + size] == bytes(BASE_IMAGE[at:at + size])


def test_the_resolution_byte_s_other_bits_decide_nothing():
    """The capture reads the resolution register with its unused bits as Hatari's debugger shows them; the boot
    masks them off — a machine whose register reads them clear boots to the same machine."""
    plain = pre()
    at = preinit_snapshot.SHIFTER_RESOLUTION - preinit_snapshot.IO_AT
    io = bytearray(plain.io)
    io[at] &= RESOLUTION_MODE
    assert io[at] != plain.io[at], "the capture's register reads no unused bit set: this test would hold nothing"
    cleared = aes_boot.desk_machine(plain._replace(io=bytes(io)))
    assert cleared.ram == machine("the desk alone").ram and cleared.registers == machine("the desk alone").registers


@every_boot
def test_the_ledger_of_a_boot_is_whole_and_inside_the_machine(label):
    boot = machine(label).boot
    assert not boot.writes_truncated
    ends = 0
    for start, length in boot.stored:
        assert ends <= start and length > 0 and start + length <= RAM_BYTES
        ends = start + length
    unchanged = bytearray(pre_of(label).ram)
    for start, length in boot.stored:
        unchanged[start:start + length] = boot.ram[start:start + length]
    assert bytes(unchanged) == boot.ram, "the boot changed a byte its ledger does not name"


# ---- NO MACHINE DEPENDS ON A BYTE THE CAPTURE DOES NOT REPRODUCE ------------------------------------------------------------
NOISE_SEED = 0x7051


def noisy(plain):
    """`plain` with every masked byte replaced by noise that differs from it."""
    generator, ram = random.Random(NOISE_SEED), bytearray(plain.ram)
    for at, size, _why in preinit_snapshot.MASK:
        for offset in range(at, at + size):
            ram[offset] ^= generator.randrange(1, 256)
    return plain._replace(ram=bytes(ram))


BOOTED_FROM = {"the desk alone": aes_boot.desk_machine,
               "two quiet accessories": lambda machine: aes_boot.accessory_machine(machine=machine),
               "the first finds the second, writes to it and waits six ways":
                   lambda machine: aes_boot.accessory_machine(first=BUSY, machine=machine)}


@pytest.mark.parametrize("label", BOOTED_FROM)
def test_no_booted_machine_depends_on_a_byte_the_capture_does_not_reproduce(label):
    """Booted from a pre-init machine whose every masked byte — every clock, every dead frame — is NOISE, the ROM
    takes the same instructions to the same registers and leaves the same machine, outside the mask. And INSIDE it,
    each byte is the noise carried through untouched or the very byte the plain boot wrote there: the boot reads
    none of them."""
    capture = pre_of(label)
    noise = noisy(capture)
    plain, perturbed = machine(label), BOOTED_FROM[label](noise)
    assert perturbed.registers == plain.registers
    assert (perturbed.boot.instructions, perturbed.boot.cycles) == (plain.boot.instructions, plain.boot.cycles)
    assert preinit_snapshot.masked(perturbed.ram) == preinit_snapshot.masked(plain.ram)
    assert inside_the_mask_breaks(capture.ram, noise.ram, plain, perturbed.ram) == []


# THE ONE NAMED EXCEPTION TO THE INSIDE RULE (D4 P5b, ruling R-P5b-3 "Named rule: stamp = _hz_200"): AFTER A DISK ACCESS the
# ROM's lower driver stamps drive A:'s last access with `_hz_200` on its way out — one masked field written from another, so
# under noise it holds the noise of the clock, neither carried nor the plain boot's byte. Those four bytes must then EQUAL
# THAT RUN'S OWN `_hz_200`, by value, in the noised run and the plain one alike; on a boot whose ledger shows no read the
# stamp is under the rule as every other byte.
DRIVE_A_LAST_ACCESS = (FLOPPY["FLOPPY_LAST_ACCESS"], FLOPPY["FLOPPY_LAST_ACCESS"] + LONG_BYTES)
HZ_200 = (addrs.SYSVAR_HZ_200, addrs.SYSVAR_HZ_200 + LONG_BYTES)


def read_the_disk(boot):
    return bool(ledger_kinds(boot, "dma_in"))


def _the_stamp_is_its_run_s_clock(ram):
    return ram[slice(*DRIVE_A_LAST_ACCESS)] == ram[slice(*HZ_200)]


def inside_the_mask_breaks(capture_ram, noise_ram, plain, perturbed_ram):
    """THE INSIDE RULE: every masked byte the noised boot left is the noise carried through untouched (and the plain boot
    left the capture's there) or the very byte the plain boot stored there — but drive A:'s stamp after a disk access,
    which must be each run's own `_hz_200` (above). The addresses that break it, in order."""
    stored = {at for start, length in plain.boot.stored for at in range(start, start + length)}
    stamped = range(*DRIVE_A_LAST_ACCESS) if read_the_disk(plain.boot) else range(0)
    assert set(stamped) <= set(range(*DRIVE_A_LAST_ACCESS))
    breaks = [at for at in stamped if not (_the_stamp_is_its_run_s_clock(perturbed_ram)
                                           and _the_stamp_is_its_run_s_clock(plain.ram))]
    for lo, size, _why in preinit_snapshot.MASK:
        for at in range(lo, lo + size):
            if at in stamped:
                continue
            carried = perturbed_ram[at] == noise_ram[at] and plain.ram[at] == capture_ram[at]
            if not (carried or (at in stored and perturbed_ram[at] == plain.ram[at])):
                breaks.append(at)
    return breaks


def _laid(ram, at, data):
    laid = bytearray(ram)
    laid[at:at + len(data)] = data
    return bytes(laid)


@pytest.mark.parametrize("negative", ("the carried noise", "the plain run's stamp", "the plain run's stamp off its clock",
                                      "the byte above apart", "the byte below apart", "the stamp as its clock on the desk"))
def test_the_named_stamp_exception_catches_what_it_must(negative):
    """THE NEGATIVES (R-P5b-3): the noised run's stamp holding anything but its own `_hz_200` — the noise carried, or the
    plain run's stamp — is caught, and so is the PLAIN run's stamp off its own clock (the capture's stamp left there); the
    exception hides no other byte, above it or below (one more masked byte with a third value); and on a
    boot that read nothing (the desk) the stamp is under the ordinary rule — made its run's clock there, it is caught."""
    label = "the desk alone" if negative == "the stamp as its clock on the desk" else "two quiet accessories"
    capture = pre_of(label)
    noise = noisy(capture)
    plain, perturbed = machine(label), BOOTED_FROM[label](noise).ram
    assert inside_the_mask_breaks(capture.ram, noise.ram, plain, perturbed) == []
    lo, hi = DRIVE_A_LAST_ACCESS
    if negative == "the carried noise":
        tampered, caught = _laid(perturbed, lo, noise.ram[lo:hi]), lo
    elif negative == "the plain run's stamp":
        tampered, caught = _laid(perturbed, lo, plain.ram[lo:hi]), lo
    elif negative == "the plain run's stamp off its clock":
        stale = types.SimpleNamespace(ram=_laid(plain.ram, lo, capture.ram[lo:hi]), boot=plain.boot)
        assert capture.ram[lo:hi] != plain.ram[slice(*HZ_200)]
        assert lo in inside_the_mask_breaks(capture.ram, noise.ram, stale, perturbed)
        return
    elif negative in ("the byte above apart", "the byte below apart"):
        # ...each side of the stamp, so the exception is bounded both ways (review RP5b's REQ-2): drive B:'s access time
        # above it, drive B:'s write-protect-seen byte below — both masked, untouched by the boot
        at = hi if negative == "the byte above apart" else lo - 1
        tampered, caught = _laid(perturbed, at, bytes([noise.ram[at] ^ 0xff])), at
    else:
        assert not read_the_disk(plain.boot)
        tampered, caught = _laid(perturbed, lo, perturbed[slice(*HZ_200)]), lo
    assert caught in inside_the_mask_breaks(capture.ram, noise.ram, plain, tampered)


@every_boot
def test_no_time_passes_in_a_boot(label):
    """No clock interrupt is delivered, and the boot stores to no clock: every one is the pre-init machine's."""
    booted = machine(label)
    for at, size in ((addrs.SYSVAR_HZ_200, LONG_BYTES), (addrs.SYSVAR_VBCLOCK, LONG_BYTES), (addrs.SYSVAR_FRCLOCK, LONG_BYTES),
                     (addrs.SYSVAR_TIMER_C_DIVIDER, WORD_BYTES)):
        assert booted.ram[at:at + size] == pre_of(label).ram[at:at + size]


# ---- THE POST-BOOT SNAPSHOT: UNTOUCHED, AND THE DESK'S MACHINE'S OWN FAMILY -----------------------------------------------------
def test_the_snapshot_machine_is_untouched_by_the_pre_init_machine_and_its_boots():
    """The file every other test stands on is the file `harness` loaded, a differential still starts from it after
    every machine of this module was derived, and nothing here is in the tree key of anyone's derivation: the
    pre-init machines' names are outside every keyed pattern (a capture moves no kept answer) and neither is the
    snapshot's file."""
    on_disk = boot_snapshot.snapshot_path().read_bytes()
    before = hashlib.sha256(on_disk).digest()
    for label in BOOTS:
        machine(label)
    assert bytes(BASE_IMAGE[:RAM_BYTES]) == on_disk == bytes(make_image()[:RAM_BYTES])
    assert hashlib.sha256(boot_snapshot.snapshot_path().read_bytes()).digest() == before
    for made in (preinit_snapshot.preinit_path(), preinit_snapshot.accessory_path()):
        assert made != boot_snapshot.snapshot_path() and made.parent == boot_snapshot.snapshot_path().parent
        relative = str(made.relative_to(derived.RECREATE))
        assert not any(fnmatch.fnmatch(relative, pattern) for pattern in derived.PROJECT_INPUTS)
        assert made not in derived.input_files()


def test_a_boot_is_kept_by_the_pre_init_machine_s_content():
    """`booted`'s kept derivation (`_booted`) is keyed BY VALUE by the pre-init machine, the disk AND THE CARRY (D4 P5b:
    derived off the mid-boot capture, whose file no tree key reads): one changed byte of its RAM, one register, one
    palette byte, another disk or another carry is another question."""
    plain, disk = pre(), aes_boot.blank_disk()
    carry = aes_boot._carry_into(disk)

    def key(machine=plain, disk=disk, carry=carry):
        return derived.key_of(aes_boot._booted.derive, (machine, disk, carry), {})

    moved = bytearray(plain.ram)
    moved[addrs.SYSVAR_HZ_200 + 3] ^= 1
    others = (key(machine=plain._replace(ram=bytes(moved))),
              key(machine=plain._replace(registers={**plain.registers, "d1": plain.registers["d1"] ^ 1})),
              key(machine=plain._replace(io=bytes([plain.io[0] ^ 1]) + plain.io[1:])),
              key(disk=aes_boot.accessory_disk_of(QUIET, QUIET)),
              key(carry=carry._replace(port_a=carry.port_a ^ 1)),
              key(carry=carry._replace(chip=bytes([carry.chip[0] ^ 1]) + carry.chip[1:])))
    assert key() == key() and len({key(), *others}) == 1 + len(others)


DRIVE_A_SEEN_SET = 0xff                 # drive A:'s seen byte as the service leaves it for a protected disk


def test_the_boot_reads_drive_a_s_seen_byte():
    """WHY IT IS HELD BY THE CAPTURE MASK (R-P5b-1): from the blank capture with drive A:'s write-protect-seen byte set,
    the ROM's Mediach (`$fc11aa`) takes another arm — other instructions — where its noise alone would be masked."""
    plain = pre()
    seen = bytearray(plain.ram)
    seen[preinit_snapshot.DRIVE_A_WRITE_PROTECT_SEEN] = DRIVE_A_SEEN_SET
    assert aes_boot.desk_machine(plain._replace(ram=bytes(seen))).boot.instructions != machine("the desk alone").boot.instructions


AUTO_RUNNER_ABANDONS_ITS_STACK = 0xfc0d42          # the BIOS's AUTO runner, no program found: `lea $755a,sp`
LEA_ABSOLUTE_LONG_SP = 0x4ff9


def abandoned_stack(capture):
    """THE AUTO RUNNER'S STACK, `(lo, hi)`, off a pre-init machine's own pointers — and that it is DEAD there.

    The AES's parent process is the BIOS's AUTO runner, whose stack is the top of its own basepage: the command
    tail's 128 bytes. It ran `\\AUTO`'s search on it in supervisor mode, interrupts open, and then ABANDONED it — the
    one instruction that loads SP with the BIOS's own stack, which is the ISP the capture stopped with. Nothing
    points into it any more: neither stack pointer, nor the frame GEMDOS saved for either process. What an interrupt
    pushed below the runner's SP while it ran is still there, and which interrupt — if any — is each boot's phase."""
    ram, registers = capture.ram, capture.registers
    basepage = case.long_in(ram, registers["usp"] + LONG_BYTES)
    runner = case.long_in(ram, basepage + addrs.BASEPAGE_PARENT)
    lo, hi = runner + addrs.BASEPAGE_COMMAND_TAIL, runner + aes_boot.BASEPAGE_BYTES
    opcode, reloaded = struct.unpack_from(">HI", BASE_IMAGE, AUTO_RUNNER_ABANDONS_ITS_STACK)
    assert opcode == LEA_ABSOLUTE_LONG_SP and reloaded == registers["isp"]
    saved = [case.long_in(ram, process + addrs.BASEPAGE_SAVED_FRAME) for process in (basepage, runner)]
    assert not any(lo <= pointer < hi for pointer in (registers["usp"], registers["isp"], *saved))
    return lo, hi


@every_capture
def test_the_auto_runner_s_abandoned_stack_is_the_mask_s_last_region(capture):
    """The span the family test leaves out IS a region of the pre-init mask — so the noise test above proves it dead
    the way it proves every clock dead: a boot from a machine with NOISE all over that stack takes the same
    instructions to the same machine. Above it lies the environment the runner made, which is live."""
    lo, hi = abandoned_stack(CAPTURES[capture]())
    assert (lo, hi - lo) in [(at, size) for at, size, _why in preinit_snapshot.MASK]
    assert CAPTURES[capture]().ram[hi:hi + len(b"PATH=")] == b"PATH="


def family_differences(booted_ram, snapshot_ram, capture):
    """Where a desk machine and the snapshot differ in what THE FAMILY holds byte for byte: the exception vectors,
    and the TPA below the AES's first stack but for the Line-F handler's mask word and the AUTO runner's abandoned
    stack (`abandoned_stack`: dead on both shores, each with its own boot's interrupts). `(address, length)` runs."""
    ours, theirs = bytearray(booted_ram), bytearray(snapshot_ram)
    bottom, screen = case.long_in(ours, addrs.SYSVAR_MEMBOT), case.long_in(ours, addrs.SYSVAR_V_BAS_AD)
    first_stack = capture.registers["usp"] - TOP_OF_TPA_STACK_BYTES
    left_out = [(lo, hi) for lo, hi, _why in aes.LINE_F_MASK_WINDOW] + [abandoned_stack(capture)]
    assert bottom < first_stack < screen and all(bottom <= lo < hi <= first_stack for lo, hi in left_out)
    for lo, hi in left_out:
        ours[lo:hi] = theirs[lo:hi] = bytes(hi - lo)
    held = [(0, VECTOR_TABLE_BYTES), (bottom, first_stack)]
    return [(lo + at, size) for lo, hi in held
            for at, size in boot_snapshot.differing_fields(bytes(ours[lo:hi]), bytes(theirs[lo:hi]))]


def saved_contexts(booted):
    """Each static process's UDA state block: the registers and both stack pointers it was parked with."""
    return [booted.ram[process.uda:process.uda + aes.UDA_STATE_BYTES] for process in booted.static_processes()]


def test_the_desk_s_machine_is_the_snapshot_s_own_boot_met_at_its_first_idle():
    """THE FAMILY. The ROM booted in the oracle from the pre-init machine, over the capture's blank disk, is the
    machine Hatari booted, met nine hundred vertical blanks earlier — held where no capture's phase reaches:
      * the exception vectors, every one;
      * THE TPA below the screen, byte for byte, but two spans derived from the machine: the Line-F handler's
        self-patched mask word, and the AUTO runner's ABANDONED STACK (`abandoned_stack`: 128 bytes no stack pointer
        or saved frame names, in which each boot keeps the frames of the interrupts that runner took — the two shores
        are two boots). Everything else there is held: the runner's and the AES's basepages, the environment, the
        Line-F handler's copy, everything the AES and the desktop Malloc'd and filled;
      * both processes as their PDs and their saved contexts say them (the UDA's state block: every register, both
        stack pointers), each waiting on as many EVBs; the not-ready list; the free EVBs, as many;
      * the screen (`test_the_desk_s_screen_is_the_snapshot_s`).
    WHAT IS NOT HELD, because a capture's phase or the time between the two decides it (measured over three fresh
    captures of each: 56 to 62 bytes outside `boot_snapshot.MASK`): the clocks and GEMDOS's time of day; `colorptr`,
    still pending here (no vertical blank has loaded the palette the AES asked for); the floppy's vertical-blank
    state; the AES's tick-driven words; `savptr`'s last frame; the frames interrupts left on the stacks, dead and
    in the holes of live ones."""
    booted, snapshot = machine("the desk alone"), aes_boot.Machine(snapshot_as_a_boot())
    assert booted.long(addrs.SYSVAR_MEMBOT) == snapshot.long(addrs.SYSVAR_MEMBOT)
    differing = family_differences(booted.ram, snapshot.ram, pre())
    assert not differing, f"the desk's machine and the snapshot differ at {[(hex(at), size) for at, size in differing]}"
    for process, snapshot_s in zip(booted.static_processes(), snapshot.static_processes()):
        assert process._replace(events=()) == snapshot_s._replace(events=())
        assert len(process.events) == len(snapshot_s.events)
    assert saved_contexts(booted) == saved_contexts(snapshot)
    assert [process.pd for process in booted.waiting()] == [process.pd for process in snapshot.waiting()]
    assert len(booted.free_events()) == len(snapshot.free_events())


def test_the_family_still_sees_a_byte_beside_the_span_it_leaves_out():
    """THE EXCLUSION IS EXACTLY THE DEAD STACK: one byte flipped just under it (the runner's basepage: the last byte
    of GEMDOS's saved frame pointer), just over it (the environment's first byte), in the AES's own basepage, or in
    a vector, is a difference the family names at that address — and one flipped INSIDE the span is none. And the
    desk's parked stack pointer one frame off is another saved context than the snapshot's."""
    booted, snapshot = machine("the desk alone").ram, bytes(BASE_IMAGE[:RAM_BYTES])
    lo, hi = abandoned_stack(pre())
    aes_basepage = case.long_in(pre().ram, pre().registers["usp"] + LONG_BYTES)
    assert not family_differences(booted, snapshot, pre())
    for at in (lo - 1, hi, aes_basepage + addrs.BASEPAGE_TBASE, addrs.VECTOR_HBL):
        flipped = bytearray(booted)
        flipped[at] ^= 0x24
        assert family_differences(bytes(flipped), snapshot, pre()) == [(at, 1)]
    for at in (lo, (lo + hi) // 2, hi - 1):
        flipped = bytearray(booted)
        flipped[at] ^= 0x24
        assert not family_differences(bytes(flipped), snapshot, pre())
    desk = machine("the desk alone")
    parked = bytearray(booted)
    parked[desk.static_processes()[DESK_PID].uda + aes.UDA_SUPER_SP + LONG_BYTES - 1] ^= 2      # a LIVE frame's pointer
    moved = aes_boot.Machine(desk.boot._replace(ram=bytes(parked)))
    assert saved_contexts(moved) != saved_contexts(aes_boot.Machine(snapshot_as_a_boot())) == saved_contexts(desk)


VECTOR_TABLE_BYTES = 0x400              # the 68000's 256 vectors
TOP_OF_TPA_STACK_BYTES = 0x100          # below the stack `Pexec` left the AES at the TPA's top: dead once gem_entry leaves it


def snapshot_as_a_boot():
    """The post-boot snapshot in a `Boot`'s clothes, for the readers a `Machine` has — its megabyte alone."""
    empty = {field: None for field in aes_boot.Boot._fields}
    return aes_boot.Boot(**{**empty, "ram": bytes(BASE_IMAGE[:RAM_BYTES]), "registers": {}})


@every_accessory_boot
def test_an_accessory_machine_is_the_desk_s_plus_its_accessories(label):
    """The same desk: the static processes' ids, UDAs and CDAs, the desk's and the screen manager's waits, the
    screen, and every AES list head but the ones the accessories are on."""
    booted, desk = machine(label), machine("the desk alone")
    for index in (DESK_PID, SCREEN_MANAGER_PID):
        with_accessories, alone = booted.static_processes()[index], desk.static_processes()[index]
        assert with_accessories._replace(events=()) == alone._replace(events=())
        assert len(with_accessories.events) == len(alone.events)
    assert booted.registers == desk.registers


# ---- A ROW OVER THE ACCESSORY MACHINE: THE WORKED EXAMPLE ---------------------------------------------------------------------
@pytest.mark.parametrize("name", aes_boot.ACCESSORY_NAMES)
def test_fpdnm_finds_each_accessory_by_name_on_both_shores(name):
    """HOW A LATER WAVE RUNS A ROW OVER THIS MACHINE: its megabyte is the case's pokes (`Machine.pokes`), the lever
    of a leaf laid over it, the case's own staging over that — and the differential is the one every battery runs.
    Here the verified fpdnm, by name: the first accessory is found in the static table, the SECOND only by the walk
    of `$c6b2[]` (the accessory arm, which no machine before this one reached) — our C and the ROM agree on both."""
    booted = machine("two quiet accessories")
    staged = case.merge_pokes(aes.leaf_machine(booted.pokes), pp.name_pokes(name.encode()))
    result = pp.run(pp.FPDNM, (pp.NAME_AT, DESK_PID), staged)
    assert result.long_answer() == booted.named(name).pd


# ---- THE TAKEOVER: A MACHINE WHOSE SCREEN MANAGER IS OURS (band 5 wave 2) -----------------------------------------------------
# EVERY MACHINE ANY BATTERY BOOTS — this one's (BOOTS) and the screen manager's handlers' (`aes_gemctrl.MACHINES`), by
# the modes of its two accessories (None: the desk alone) — on BOTH blobs. Nothing below names a PD, a stack address
# or an instruction count: a process is found BY ITS NAME, a span through the machine's own pointers, the stop by
# what the machine holds there.
EVERY_MACHINE = {"the desk alone": None, "two quiet accessories": (QUIET, QUIET),
                 "the first finds the second, writes to it and waits six ways": (BUSY, QUIET),
                 "both wait six ways": (MULTI, MULTI), "the first writes to the desk": (WRITE, QUIET),
                 **aes_gemctrl.ACCESSORY_MODES}
every_machine = pytest.mark.parametrize("label", EVERY_MACHINE)
every_blob = pytest.mark.parametrize("blob", isr.BLOBS)
A_DESK, WITH_ACCESSORIES, WITH_WINDOWS = "the desk alone", "two quiet accessories", aes_gemctrl.TWO_WINDOWS
THREE_MACHINES = pytest.mark.parametrize("label", (A_DESK, WITH_ACCESSORIES, WITH_WINDOWS))
ENTRY = aes_boot.ROM_ENTRY


def capture_and_disk(label):
    """The pre-init machine and the disk the machine `label` boots from."""
    modes = EVERY_MACHINE[label]
    if modes is None:
        return aes_boot.preinit(), aes_boot.blank_disk()
    return aes_boot.accessory_preinit(), aes_boot.accessory_disk_of(*modes)


@functools.cache
def booted_as(label, blob=None):
    """The machine `label`, its screen manager the ROM's (`blob` None) or that blob's (a name of `isr.BLOBS`)."""
    ours = {} if blob is None else {"ours": aes_boot.ours_of(isr.blob_named(blob))}
    return aes_boot.Machine(aes_boot.booted(*capture_and_disk(label), **ours))


@functools.cache
def at_the_rom_s_ctlmgr(label):
    """The ROM's own boot of `label` STOPPED AT ITS ctlmgr's FIRST INSTRUCTION: one instruction — switchto's `rte` —
    past the takeover's stop."""
    return aes_boot.booted(*capture_and_disk(label), until=ENTRY)


def test_every_machine_a_battery_boots_is_taken_over():
    """The list above IS the batteries': this file's BOOTS, machine for machine, and every machine of the screen
    manager's handlers' battery."""
    assert set(EVERY_MACHINE) == set(BOOTS) | set(aes_gemctrl.MACHINES)
    for label in BOOTS:
        assert booted_as(label).ram == machine(label).ram and booted_as(label).registers == machine(label).registers
    for key in aes_gemctrl.MACHINES:
        assert booted_as(key).ram == aes_gemctrl.machine(key).ram


# ---- the blob, read by symbol ----
@every_blob
def test_the_entry_is_found_by_symbol_in_the_blob_s_elf(blob):
    """`ours_of` reads the blob's ELF: the entry, the dispatcher's poll and its idle, the two handlers' cores — each
    where `nm` places the symbol, inside the blob; and the blob's bytes are the file's."""
    built = isr.blob_named(blob)
    ours = aes_boot.ours_of(built)
    placed = {symbol.name: symbol for symbol in transcription.symbol_table(built.elf)}
    assert ours.entry == placed[aes_event.SCREEN_MANAGER_ENTRY_SYMBOL].start == built.entry(aes_boot.ENTRY_SYMBOL)
    assert ours.poll == built.entry(aes_boot.OUR_POLL) and ours.idle[0] == built.entry(aes_boot.OUR_IDLE) < ours.idle[1]
    assert ours.base == built.base and ours.image == built.bin.read_bytes() and ours.end >= ours.base + len(ours.image)
    assert all(ours.base <= at < ours.base + len(ours.image) and not at % WORD_BYTES for at in (ours.entry, ours.poll))
    assert dict(ours.handlers) == {getattr(addrs, name): built.entry(routines.core_symbol(name))
                                   for name in aes_boot.HANDLER_NAMES}


@pytest.mark.parametrize("symbol, said", [(aes_boot.ENTRY_SYMBOL, "has no entry `aes_rom_ctlmgr`: nothing of this build can be entered"),
                                          (aes_boot.OUR_IDLE, "has no entry `aes_idle`: its dispatcher has no idle to end a boot in"),
                                          (aes_boot.OUR_POLL, "has no entry `aes_chkkbd`")])
def test_a_blob_without_the_entry_or_a_dispatcher_s_idle_is_refused_by_name(symbol, said):
    """THE ENTRY IS FOUND BY SYMBOL OR NOT AT ALL: a blob whose ELF does not place `aes_rom_ctlmgr` (a build before
    ctlmgr was ported) is refused before any boot — and so is one whose dispatcher has no idle or no poll: the stop
    that ends a boot in OUR dispatcher would not exist."""
    built = isr.blob()
    without = tuple(each for each in transcription.symbol_table(built.elf) if each.name != symbol)
    reading = aes_boot._ours_at.__wrapped__
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(transcription, "symbol_table", lambda _elf: without)
        with pytest.raises(aes_boot.Refused, match=said):
            reading(str(built.elf), built.base, built.end, bytes(built.blob))
    assert reading(str(built.elf), built.base, built.end, bytes(built.blob)) == aes_boot.ours_of(built)


# ---- the stop ----
@every_machine
def test_the_registry_s_two_slots_are_where_the_machine_keeps_the_screen_manager_s_entry(label):
    """THE REGISTRY ENTRY (`aes_event.SCREEN_MANAGER_ENTRY`), HELD TO THE MACHINE: where the ROM's own boot enters its
    ctlmgr, the process entered is SCRENMGR — the PD the registry's constants name — and the two longwords its own
    pointers lead to (`entry_slots`: p_ldaddr; the PC of psetup's frame, still under the popped stack) are the
    registry's two slots, each holding the address ictlmgr's two immediates carry."""
    stopped = at_the_rom_s_ctlmgr(label)
    entered = case.long_in(stopped.ram, aes.AES_RLR) & BUS
    registry = aes_event.SCREEN_MANAGER_ENTRY
    assert entered == aes.SCREEN_MANAGER_PD and aes_boot._name_of(stopped.ram, entered) == aes_boot.SCREEN_MANAGER_NAME
    slots = aes_boot.entry_slots(stopped.ram, entered)
    assert slots == registry.slots == aes_event.SCREEN_MANAGER_ENTRY_SLOTS
    assert [case.long_in(stopped.ram, slot) for slot in slots] == [ENTRY, ENTRY]
    assert registry.symbols == {ENTRY: aes_boot.ENTRY_SYMBOL} and registry.at_entry
    assert stopped.registers["pc"] == ENTRY and stopped.registers["isp"] == aes.AES_UDA1_STACK_TOP == slots[1] + LONG_BYTES


def test_the_registry_s_rom_address_is_ictlmgr_s_two_immediates():
    """ictlmgr hands pstart ONE routine twice, by value: the load address (`move.l #,d7`) and the code (`move.l
    #,-(sp)`) — the registry's key is read off both, and pstart is the call that follows."""
    for at, opcode in ((aes_event.ICTLMGR_LDADDR_AT, aes_event.MOVE_L_IMMEDIATE_TO_D7),
                       (aes_event.ICTLMGR_CODE_AT, aes_event.PUSH_L_IMMEDIATE)):
        assert struct.unpack_from(">HI", BASE_IMAGE, at) == (opcode, ENTRY)
    call = aes_event.ICTLMGR_CODE_AT + WORD_BYTES + LONG_BYTES
    assert aes.line_f_target(rom_word(call)) == addrs.AES_ROM_PSTART


@functools.cache
def at_the_first_rte(label):
    """The ROM's own boot of `label` STOPPED AT ITS FIRST ARRIVAL AT switchto's `rte`: the takeover's stop."""
    return aes_boot.booted(*capture_and_disk(label), until=addrs.AES_ROM_SWITCHTO_RTE)


@every_machine
@every_blob
def test_the_takeover_is_made_at_the_boot_s_first_switchto_rte(label, blob):
    """WHERE (ruling W3-R2): the boot's FIRST arrival at switchto's `rte` — the machine there IS the ROM's own boot
    stopped at that address (the megabyte's digest, every register), EARLIER than the screen manager's own entry on
    every machine: the dispatcher's first pass resumes the boot's own process, PD0. WHAT: the process whose entry is
    mapped is SCRENMGR, NEVER ENTERED there — its stack from the end of its UDA's state block to psetup's frame's end,
    not a byte on it below the frame; the registry's two slots mapped from the ROM's ctlmgr to the blob's entry; the
    blob laid THERE."""
    taken, ours = booted_as(label, blob).takeover, aes_boot.ours_of(isr.blob_named(blob))
    stopped, manager = at_the_first_rte(label), booted_as(label, blob).screen_manager()
    digest, registers = taken.found
    assert taken.ours == ours and taken.laid == aes_boot.AT_THE_FIRST_ENTRY and taken.door is None
    assert taken.process == manager.pd == aes.SCREEN_MANAGER_PD and manager.pid == SCREEN_MANAGER_PID
    assert digest == hashlib.sha256(stopped.ram).digest() and registers == stopped.registers
    assert registers["pc"] == addrs.AES_ROM_SWITCHTO_RTE
    assert case.long_in(stopped.ram, aes.AES_RLR) & BUS == aes.SHELL_PD, "the first `rte` of a boot resumes PD0"
    assert taken.stack == (manager.uda + aes.UDA_STATE_BYTES, aes.AES_UDA1_STACK_TOP)
    assert not any(stopped.ram[taken.stack[0]:taken.stack[1] - aes_boot.FRAME_BYTES])
    assert case.long_in(stopped.ram, taken.stack[1] - LONG_BYTES) == ENTRY, "psetup's frame, unpopped: the ROM's ctlmgr"
    assert taken.slots == {slot: (ENTRY, ours.entry) for slot in aes_event.SCREEN_MANAGER_ENTRY.slots}
    assert 0 < taken.instructions == stopped.instructions < at_the_rom_s_ctlmgr(label).instructions


@every_machine
@every_blob
def test_the_stop_moved_and_the_machine_did_not(label, blob):
    """WAVE 2's MACHINES, UNCHANGED BY THE NEW STOP (ruling W3-R2) — every machine a battery boots, both blobs: the
    takeover made where wave 2 made it (the screen manager's own first entry, `AT_THE_SCREEN_MANAGER_S_ENTRY`: a real
    boot, made here) leaves THE SAME megabyte, registers, disk, idle and cost, the same slots mapped, the same stack
    span and the same clear of the window — only later: the stop the takeover is now made at comes first."""
    capture, disk = capture_and_disk(label)
    ours, now = aes_boot.ours_of(isr.blob_named(blob)), booted_as(label, blob).boot
    then = aes_boot.booted.derive(capture, disk, ours=ours, laid=aes_boot.AT_THE_SCREEN_MANAGER_S_ENTRY)
    same = ("ram", "registers", "disk", "instructions", "cycles", "polls", "blanks", "floppy", "io_reads", "hardware_reads",
            "hardware_writes", "stored", "bus_error_frame", "idle")
    assert {name: getattr(then, name) == getattr(now, name) for name in same} == dict.fromkeys(same, True)
    for name in ("ours", "process", "stack", "slots", "cleared", "stored_after"):
        assert getattr(then.takeover, name) == getattr(now.takeover, name), name
    assert then.takeover.laid == aes_boot.AT_THE_SCREEN_MANAGER_S_ENTRY != now.takeover.laid
    assert now.takeover.instructions < then.takeover.instructions == at_the_rom_s_ctlmgr(label).instructions - 1


def stop_of(label):
    """A FIRST ENTRY on the machine `label`, as `_vet_the_boot_s_first_entry` is handed it — the screen manager's own:
    the megabyte (the ROM's boot one instruction on: the `rte` stores nothing), the process, its stack pointer, the
    registers switchto loaded."""
    stopped = at_the_rom_s_ctlmgr(label)
    registers = {name: 0 for name in (*preinit_snapshot.DATA_REGISTERS, *preinit_snapshot.ADDRESS_REGISTERS)}
    return bytearray(stopped.ram), case.long_in(stopped.ram, aes.AES_RLR) & BUS, stopped.registers["isp"] - aes_boot.FRAME_BYTES, registers


@pytest.mark.parametrize("label", (A_DESK, WITH_ACCESSORIES))
def test_a_stop_that_is_not_a_first_entry_is_refused_by_name(label):
    """THE VETS AT THE STOP, each RED on the machine of a first entry itself with ONE thing wrong: a stack pointer
    that is not the one its UDA names; one byte on its stack below the frame (its code has run); a register switchto
    loaded that is not zero (a context was saved); a frame that would resume in user mode — and, of the process
    whose entry is mapped, another name than SCRENMGR."""
    memory, pd, sp, registers = stop_of(label)
    uda = case.long_in(memory, pd + aes.PD_UDA) & BUS
    span = (uda + aes.UDA_STATE_BYTES, sp + aes_boot.FRAME_BYTES)
    assert aes_boot._vet_the_boot_s_first_entry(memory, pd, sp, registers) == span == aes_boot._vet_the_screen_manager(memory, pd)

    def wrong(at, data, said, sp=sp, registers=registers, vet=aes_boot._vet_the_boot_s_first_entry):
        doctored = bytearray(memory)
        doctored[at:at + len(data)] = data
        with pytest.raises(aes_boot.Refused, match=said):
            vet(doctored, pd, sp, registers) if vet is aes_boot._vet_the_boot_s_first_entry else vet(doctored, pd)

    wrong(pd + aes.PD_NAME, b"DESKTOP ", "not SCRENMGR", vet=aes_boot._vet_the_screen_manager)
    wrong(0, b"", "not on the stack its UDA names", sp=sp - WORD_BYTES)
    for at in (uda + aes.UDA_STATE_BYTES, sp - 1):
        wrong(at, b"\x01", "NOT THE FIRST ENTRY OF b'SCRENMGR' .*: its stack holds something")
        wrong(at, b"\x01", "NOT THE FIRST ENTRY OF b'SCRENMGR' .*: its stack holds something", vet=aes_boot._vet_never_entered)
    wrong(0, b"", "NOT THE FIRST ENTRY OF b'SCRENMGR' .*: switchto loaded {'a6': 4}", registers={**registers, "a6": 4})
    wrong(sp, struct.pack(">H", case.word_in(memory, sp) & ~preinit_snapshot.SR_SUPERVISOR), "holds the status word")


@pytest.mark.parametrize("label", (A_DESK, WITH_ACCESSORIES))
def test_at_the_stop_no_process_but_the_boot_s_own_has_run(label):
    """...AND AT THE REAL STOP, read off the machine: the process resumed is the boot's own (PD0, whose stack holds
    gem_main's frames) and EVERY OTHER PROCESS THE MACHINE HAS — the screen manager, each loaded program — has never
    been entered: `_vet_never_entered` passes each, and refuses the boot's own by name."""
    stopped = at_the_first_rte(label)
    frames = aes_event.first_entry_frames(stopped.ram)
    others = [pd for pd, slot in frames if case.long_in(stopped.ram, slot) in (ENTRY, addrs.AES_ROM_GOTOPGM)]
    assert len(others) == (1 if EVERY_MACHINE[label] is None else 3) and aes.SCREEN_MANAGER_PD in others
    # ...every other frame walked is the boot's own or that of a static PD no program was started in
    assert all(pd == aes.SHELL_PD or not case.long_in(stopped.ram, pd + aes.PD_LDADDR) for pd, _slot in frames if pd not in others)
    for pd in others:
        lo, top = aes_boot._vet_never_entered(stopped.ram, pd)
        assert case.long_in(stopped.ram, top - LONG_BYTES) in (ENTRY, addrs.AES_ROM_GOTOPGM)
    with pytest.raises(aes_boot.Refused, match="NOT THE FIRST ENTRY OF .*: its stack holds something"):
        aes_boot._vet_never_entered(stopped.ram, aes.SHELL_PD)


@pytest.mark.parametrize("label", (A_DESK, WITH_ACCESSORIES))
def test_a_mapping_that_is_not_the_registry_s_is_refused_by_name(label):
    """`_vetted_slots`: the slots of the process entered are the registry's two and each holds the ROM's ctlmgr — or
    the mapping is refused: ANOTHER PROCESS's slots (the desk's, by its own pointers), and the right slots holding
    something else (a build's ictlmgr that stored another routine)."""
    memory, pd, _sp, _registers = stop_of(label)
    assert aes_boot._vetted_slots(memory, pd) == aes_event.SCREEN_MANAGER_ENTRY.slots
    desk = aes_boot.Machine(at_the_rom_s_ctlmgr(label)).static_processes()[DESK_PID].pd
    with pytest.raises(aes_boot.Refused, match="the mapping would be applied to ANOTHER PROCESS"):
        aes_boot._vetted_slots(memory, desk)
    for slot in aes_event.SCREEN_MANAGER_ENTRY.slots:
        doctored = bytearray(memory)
        doctored[slot:slot + LONG_BYTES] = struct.pack(">I", addrs.AES_ROM_HCTL_BUTTON)
        with pytest.raises(aes_boot.Refused, match=f"the slot at {slot:#x} .* holds {addrs.AES_ROM_HCTL_BUTTON:#x}, not the ROM's ctlmgr"):
            aes_boot._vetted_slots(doctored, pd)


MAPPED = aes_boot._mapped              # the mapping as the takeover applies it, for a RED that applies part of it


def taken_over_with(label, blob, patch, **patched):
    """The takeover boot of `label` on `blob` MADE (never served), `aes_boot`'s `patched` attributes in force."""
    for name, value in patched.items():
        patch.setattr(aes_boot, name, value)
    return aes_boot.booted.derive(*capture_and_disk(label), ours=aes_boot.ours_of(isr.blob_named(blob)))


@every_blob
@pytest.mark.parametrize("label", (A_DESK, WITH_ACCESSORIES))
def test_a_takeover_whose_p_ldaddr_is_left_unmapped_is_refused(label, blob, monkeypatch):
    """RED: the frame's PC mapped and the PD's p_ldaddr left — the `rte` enters our ctlmgr and the boot runs to its
    idle, the machine a build's whose ictlmgr stored the ROM's address in the PD. Refused by name where it ends."""
    def the_frame_s_alone(memory, slots, mapping):
        return MAPPED(memory, [slot for slot in slots if slot != aes.SCREEN_MANAGER_PD + aes.PD_LDADDR], mapping)
    with pytest.raises(aes_boot.Refused, match="p_ldaddr holds 0xfe49d2 — the ROM's ctlmgr: LEFT UNMAPPED"):
        taken_over_with(label, blob, monkeypatch, _mapped=the_frame_s_alone)


@every_blob
@pytest.mark.parametrize("label", (A_DESK, WITH_ACCESSORIES))
def test_a_takeover_that_maps_nothing_or_the_pd_alone_never_enters_our_entry_and_is_refused(label, blob, monkeypatch):
    """RED, the mapping SKIPPED and the mapping of p_ldaddr ALONE: the `rte` pops the ROM's ctlmgr, the ROM's screen
    manager runs under a blob nobody entered — refused by name."""
    def the_pd_s_alone(memory, slots, mapping):
        return MAPPED(memory, [aes.SCREEN_MANAGER_PD + aes.PD_LDADDR], mapping)
    for skipped in (lambda memory, slots, mapping: {}, the_pd_s_alone):
        with pytest.raises(aes_boot.Refused, match="did not enter `aes_rom_ctlmgr`"):
            taken_over_with(label, blob, monkeypatch, _mapped=skipped)


@every_blob
@pytest.mark.parametrize("label", (A_DESK, WITH_ACCESSORIES))
def test_a_boot_stopped_in_the_rom_s_ctlmgr_is_no_takeover_machine_and_one_stopped_before_its_entry_is(label, blob, monkeypatch):
    """...AND THE SAME RED WHERE THE BOOT IS STOPPED BEFORE ITS IDLE (`until=`; wave 3's review, C-F1). The takeover
    is made at the boot's first switchto `rte`, so a boot stopped between that and the screen manager's entry has
    rightly entered nothing yet: HELD AS A TAKEOVER MACHINE while the frame switchto will pop holds our entry (the
    control: stopped where PD0 is resumed by that `rte`). With the PD mapped alone, the boot stopped at THE ROM'S ctlmgr's
    FIRST INSTRUCTION — the screen manager running, in the ROM's text — is refused by name; wave 2 refused it by the
    stop, and a takeover with no door has no profile that would."""
    capture, disk = capture_and_disk(label)
    ours = aes_boot.ours_of(isr.blob_named(blob))
    at_the_rte = at_the_first_rte(label)
    pd0_resumes_at = case.long_in(at_the_rte.ram, at_the_rte.registers["isp"] + aes_boot.FRAME_PC) & BUS
    assert aes.AES_TEXT[0] <= pd0_resumes_at < aes.AES_TEXT[1] and pd0_resumes_at != aes_boot.ROM_ENTRY
    before = aes_boot.booted.derive(capture, disk, ours=ours, until=pd0_resumes_at)
    assert not before.takeover.stored_after and aes_boot.parked_pc(before.ram, before.takeover.process) == ours.entry

    def the_pd_s_alone(memory, slots, mapping):
        return MAPPED(memory, [aes.SCREEN_MANAGER_PD + aes.PD_LDADDR], mapping)
    monkeypatch.setattr(aes_boot, "_mapped", the_pd_s_alone)
    with pytest.raises(aes_boot.Refused, match="THE SCREEN MANAGER WAS NOT ENTERED THROUGH `aes_rom_ctlmgr` .* it is the process "
                                               "running, and its first-entry frame holds 0xfe49d2 — THE ROM'S ctlmgr"):
        aes_boot.booted.derive(capture, disk, ours=ours, until=aes_boot.ROM_ENTRY)
    # ...and stopped before that entry with the frame left the ROM's: nobody runs the screen manager yet, and it is refused all the same
    with pytest.raises(aes_boot.Refused, match="its first-entry frame holds 0xfe49d2 — THE ROM'S ctlmgr: the frame's PC was not mapped"):
        aes_boot.booted.derive(capture, disk, ours=ours, until=pd0_resumes_at)


@every_blob
@pytest.mark.parametrize("label", (A_DESK, WITH_ACCESSORIES))
def test_a_mapping_applied_to_the_wrong_pd_is_refused(label, blob, monkeypatch):
    """RED, by a real boot: the slots read off ANOTHER process of the AES's own table — the first that is not SCRENMGR
    by name — are not the registry's, and the takeover is refused there, before a byte is laid."""
    read = aes_boot.entry_slots

    def of_another_process(memory, _pd):
        table = [aes.AES_PD_TABLE + index * aes.PD_BYTES for index in range(aes.AES_PD_COUNT)]
        return read(memory, next(pd for pd in table if aes_boot._name_of(memory, pd) != aes_boot.SCREEN_MANAGER_NAME))
    with pytest.raises(aes_boot.Refused, match="the mapping would be applied to ANOTHER PROCESS"):
        taken_over_with(label, blob, monkeypatch, entry_slots=of_another_process)


@every_blob
def test_a_blob_laid_before_the_stop_is_stored_over_by_the_accessory_boot_and_refused(blob):
    """WHY THE BLOB IS LAID AT THE STOP — RED, a real boot: laid before the boot's first instruction, the blob is
    CLEARED by the accessory loader's Pexec (the largest free block is the harness's free window) before the screen
    manager first runs. Refused by name at the stop, the bytes counted off the run's own ledger."""
    ours = aes_boot.ours_of(isr.blob_named(blob))
    with pytest.raises(aes_boot.Refused, match=f"THE BOOT STORED OVER THE BLOB, laid before the boot's first instruction: "
                                               f"{ours.end - ours.base} byte"):
        aes_boot.booted.derive(*capture_and_disk(WITH_ACCESSORIES), ours=ours, laid=aes_boot.FROM_THE_START)


@every_blob
def test_on_the_desk_s_boot_nothing_stores_there_and_a_blob_laid_from_the_start_makes_the_same_machine(blob):
    """...and the desk's boot, which loads no program, never touches the window: laid from the start or at the stop,
    the same megabyte and the same registers — the stop is the place because of Pexec, not of anything the takeover
    needs of it."""
    ours = aes_boot.ours_of(isr.blob_named(blob))
    early = aes_boot.booted.derive(*capture_and_disk(A_DESK), ours=ours, laid=aes_boot.FROM_THE_START)
    plain = booted_as(A_DESK, blob).boot
    assert (early.ram, early.registers, early.idle) == (plain.ram, plain.registers, plain.idle)
    assert early.takeover.laid == aes_boot.FROM_THE_START and early.takeover.slots == plain.takeover.slots


@every_blob
def test_a_window_that_is_not_free_where_the_blob_goes_is_refused(blob):
    """RED, a real boot: one byte of the pre-init machine set inside the blob's span — on the desk's boot, where
    nothing clears the window — and the takeover is refused at the stop: it lays the blob over nothing."""
    ours, (capture, disk) = aes_boot.ours_of(isr.blob_named(blob)), capture_and_disk(A_DESK)
    for at in (ours.base, ours.end - 1):
        ram = bytearray(capture.ram)
        assert not ram[at]
        ram[at] = 0x4e
        with pytest.raises(aes_boot.Refused, match=f"holds something where the blob goes, from {at:#x}"):
            aes_boot.booted.derive(capture._replace(ram=bytes(ram)), disk, ours=ours)


@every_machine
@every_blob
def test_the_rest_of_the_boot_stores_nothing_into_the_blob(label, blob):
    """ZERO STORES AFTER THE LAY, on every machine (the run's write ledger from the lay on, and every sector the
    harness laid): the blob in the booted machine is the blob's bytes. And BEFORE it the window was the loader's to
    clear: the accessory boots stored the WHOLE span (Pexec's clear), the desk's not one byte."""
    booted, ours = booted_as(label, blob), aes_boot.ours_of(isr.blob_named(blob))
    taken = booted.takeover
    assert taken.stored_after == () and not booted.boot.writes_truncated
    assert booted.ram[ours.base:ours.base + len(ours.image)] == ours.image and not any(booted.ram[ours.base + len(ours.image):ours.end])
    assert taken.cleared == (0 if EVERY_MACHINE[label] is None else ours.end - ours.base)
    stored = {at for start, length in booted.boot.stored for at in range(max(start, ours.base), min(start + length, ours.end))}
    assert len(stored) == taken.cleared, "the boot's whole ledger names no byte of the span the clear did not"


def test_a_store_over_the_blob_after_the_lay_is_refused_whoever_made_it():
    """`_TakingOver._vet_not_stored_over`, on its own inputs: a sector the HARNESS laid into the span after the blob
    (the ledger names no harness store) and bytes that are no longer the blob's are each refused by name."""
    ours = aes_boot.ours_of(isr.blob())
    memory = bytearray(BASE_IMAGE)
    taking = aes_boot._TakingOver(memory, ours, aes_boot.FROM_THE_START)
    taking._stored_in_the_span = lambda since, until=None: []
    taking._vet_not_stored_over()
    taking.harness_laid(ours.base - st_build.SECTOR_BYTES + 1, st_build.SECTOR_BYTES)
    with pytest.raises(aes_boot.Refused, match="THE BOOT STORED OVER THE BLOB.*: 1 byte"):
        taking._vet_not_stored_over()
    taking._laid_by_the_harness.clear()
    memory[ours.base + 4] ^= 1
    with pytest.raises(aes_boot.Refused, match="is no longer the blob's bytes"):
        taking._vet_not_stored_over()


# ---- THE STRUCTURAL TEST: what a takeover machine differs from the ROM's in ----
@every_machine
@every_blob
def test_a_takeover_machine_differs_from_the_rom_s_in_the_four_classes_alone(label, blob):
    """THE HEART. Beside the machine the ROM booted from the same capture, a machine whose screen manager is ours
    differs — in the whole megabyte — ONLY in: the dispatcher's dead frames, the screen manager's saved context, the
    screen manager's stack, and its p_ldaddr, which is MAPPED and then equal; and in the blob's span. Each class
    lies where the machine's own pointers put it; THE CPU STANDS IN THE SAME REGISTERS at the same idle."""
    rom, ours = booted_as(label), booted_as(label, blob)
    result = aes_boot.compared(rom, ours)
    assert result.differing == [], f"{label} on {blob} differs outside the classes at {[(hex(at), size) for at, size in result.differing]}"
    assert rom.registers == ours.registers and rom.idle == ours.idle == aes_boot.THE_ROM_S
    assert set(result.within) == {aes_boot.DEAD_DISPATCHER_FRAMES, aes_boot.SAVED_CONTEXT, aes_boot.MANAGER_STACK, aes_boot.THE_BLOB}
    assert all(result.within.values()), "a class the two machines do not differ in"
    ldaddr = ours.screen_manager().pd + aes.PD_LDADDR
    assert ours.long(ldaddr) == ours.ours.entry and rom.long(ldaddr) == ENTRY
    assert case.long_in(aes_boot.mapped_back(ours), ldaddr) == ENTRY
    unmapped = aes_boot.differing_runs(rom.ram[ldaddr:ldaddr + LONG_BYTES], ours.ram[ldaddr:ldaddr + LONG_BYTES])
    assert unmapped, "the PD's p_ldaddr differs before the mapping: it is what the mapping is for"


def _holds_the_driver_s_save_area_byte_for_byte(rom, ours):
    """R-P5c2-3 NARROWED (review RP5c2's R1): a BOOT comparison names no driver save area — both boots' calls of the
    driver are the ROM's — and holds its span byte for byte; the class is a run on's alone (`Boot.ran_on`)."""
    lo, hi = aes_boot.FLOPPY_SAVE_SPAN
    assert not rom.boot.ran_on and not ours.boot.ran_on
    assert aes_boot.THE_DRIVER_S_SAVE_AREA not in aes_boot.by_nature(rom, ours)[0]
    assert rom.ram[lo:hi] == aes_boot.mapped_back(ours)[lo:hi]


@every_machine
@every_blob
def test_a_takeover_machine_holds_the_driver_s_save_area_as_the_rom_s_boot_left_it(label, blob):
    """...THE DRIVER'S SAVE AREA, on a takeover machine: no class, the span equal — though the two boots commanded the
    FDC wherever the boot reads its disk (measured: every machine but the desk alone)."""
    _holds_the_driver_s_save_area_byte_for_byte(booted_as(label), booted_as(label, blob))


@every_machine
@every_blob
def test_each_class_is_where_the_machine_s_own_pointers_put_it(label, blob):
    """The classes, read: the dispatcher's dead frames end at the stack pointer the idle stands at, inside the
    dispatcher's stack; the saved context is savestate's block of the screen manager's UDA; its stack runs from the
    state block's end to where the takeover's stop found psetup's frame end, and its parked stack pointer — on both
    shores — lies inside it; the blob's span is the blob's."""
    rom, ours = booted_as(label), booted_as(label, blob)
    classes, beside = aes_boot.by_nature(rom, ours)
    manager = ours.screen_manager()
    bottom, top = aes_event.DISPATCHER_STACK
    assert classes[aes_boot.DEAD_DISPATCHER_FRAMES] == (bottom, ours.registers["isp"]) and bottom < ours.registers["isp"] < top
    assert classes[aes_boot.SAVED_CONTEXT] == (manager.uda + aes.UDA_REGS, manager.uda + aes.UDA_TRAP_SSP)
    lo, hi = classes[aes_boot.MANAGER_STACK]
    assert (lo, hi) == (manager.uda + aes.UDA_STATE_BYTES, ours.takeover.stack[1])
    assert hi < manager.uda + ours.static_uda_bytes()[SCREEN_MANAGER_PID]
    for each in (rom, ours):
        assert lo < each.long(manager.uda + aes.UDA_SUPER_SP) & BUS < hi
    assert classes[aes_boot.THE_BLOB] == (ours.ours.base, ours.ours.end)
    assert set(beside) == {aes_boot.LINE_F_MASK, aes_boot.TRAP_SAVE_FRAME}
    assert beside[aes_boot.TRAP_SAVE_FRAME][1] == ours.long(addrs.SYSVAR_SAVPTR)


def flipped(booted, at):
    ram = bytearray(booted.ram)
    ram[at] ^= 0x24
    return aes_boot.Machine(booted.boot._replace(ram=bytes(ram)))


@THREE_MACHINES
@every_blob
def test_the_comparison_still_sees_a_byte_beside_every_class(label, blob):
    """NO CLASS IS A BYTE WIDER THAN ITS SPAN: one byte flipped just under and just over each class is a difference
    the comparison names at that address, one flipped at either end INSIDE is none — and a flipped byte of p_ldaddr
    is a difference too, in that longword and nowhere else (the mapping gives OUR ENTRY the ROM's name, and no other
    value: an address one bit off is left as it is, and differs)."""
    rom, ours = booted_as(label), booted_as(label, blob)
    classes, _beside = aes_boot.by_nature(rom, ours)
    for lo, hi in classes.values():
        for at in (lo - 1, hi):
            assert aes_boot.compared(rom, flipped(ours, at)).differing == [(at, 1)], f"unseen beside [{lo:#x}, {hi:#x})"
        for at in (lo, hi - 1):
            assert aes_boot.compared(rom, flipped(ours, at)).differing == []
    ldaddr = ours.screen_manager().pd + aes.PD_LDADDR
    for at in range(ldaddr, ldaddr + LONG_BYTES):
        seen = aes_boot.compared(rom, flipped(ours, at)).differing
        assert seen and all(ldaddr <= start and start + size <= ldaddr + LONG_BYTES for start, size in seen)


@every_machine
@every_blob
def test_the_screen_manager_alone_is_parked_in_our_text(label, blob):
    """WHOSE PROCESS IS WHOSE, read off each one's parked frame (`whose`): on a takeover machine the screen manager is
    resumed IN THE BLOB and every other process — the desk, each accessory — in the AES's ROM text; on the machine
    the ROM booted, every one in the ROM's."""
    rom, ours = booted_as(label), booted_as(label, blob)
    assert {process.name: rom.resumed_in(process) for process in rom.waiting()} == {
        process.name: aes_boot.THE_ROM_S for process in rom.waiting()}
    assert {process.name: ours.resumed_in(process) for process in ours.waiting()} == {
        process.name: aes_boot.OURS if process.name == aes_boot.SCREEN_MANAGER_NAME else aes_boot.THE_ROM_S
        for process in ours.waiting()}
    assert len(ours.waiting()) == len(rom.waiting()) > 1


@every_blob
def test_a_resumed_pc_is_ours_the_rom_s_or_refused(blob):
    """THE CLASSIFICATION, at its edges: the blob's first and last byte are OURS; the AES's ROM text from gem_entry to
    its Line-F table is THE ROM'S; and a PC anywhere else — the byte before and after the blob, the BIOS, the table
    itself, RAM — is refused by name. With no blob (the ROM's machine) a PC where a blob would lie is refused too."""
    ours = aes_boot.ours_of(isr.blob_named(blob))
    last = ours.base + len(ours.image) - 1
    lo, hi = aes.AES_TEXT
    assert [aes_boot.whose(pc, ours) for pc in (ours.base, ours.entry, last)] == [aes_boot.OURS] * 3
    assert [aes_boot.whose(pc, ours) for pc in (lo, addrs.AES_ROM_SWITCHTO_RTE, hi - 1, ENTRY)] == [aes_boot.THE_ROM_S] * 4
    assert aes_boot.whose(0xff000000 | ENTRY, ours) == aes_boot.THE_ROM_S, "a PC is a bus address: its top byte decides nothing"
    for elsewhere in (ours.base - 1, last + 1, lo - 1, hi, addrs.ISR_HBL, RAM_BYTES - WORD_BYTES):
        with pytest.raises(aes_boot.Refused, match=f"a process resumed at {elsewhere:#x}: neither in the blob"):
            aes_boot.whose(elsewhere, ours)
    with pytest.raises(aes_boot.Refused, match="neither in no blob"):
        aes_boot.whose(ours.entry)
    assert aes_boot.whose(ENTRY) == aes_boot.THE_ROM_S


# ---- WHERE A BOOT ENDS, AND A MACHINE CONTINUED ----
ONTO_THE_VIEW_TITLE = (aes_boot.mouse_to(*aes_event.THE_VIEW_TITLE_S_POINT),)
ONTO_ITS_PLAIN_ITEM = (aes_boot.mouse_to(*aes_event.VIEW_S_PLAIN_ITEM_S_POINT),)
A_CLICK = (aes_boot.ikbd(aes_boot.LEFT_DOWN, 0, 0), aes_boot.ikbd(aes_boot.NO_BUTTON, 0, 0), aes_boot.CLICK_TICKS)
THE_MENU_CHAIN = (ONTO_THE_VIEW_TITLE, ONTO_ITS_PLAIN_ITEM, A_CLICK)


def onto_the_top_window_s(gadget):
    """What moves the mouse onto that gadget of WITH_WINDOWS' top window (a point read off the machine)."""
    return (aes_boot.mouse_to(*aes_gemctrl.gadget(WITH_WINDOWS, gadget)),)


MENU, CLOSER = "the View menu dropped, its plain item chosen", "the top window's closer clicked"
# The chains a machine is continued by: the desk's menu worked and — where an accessory has a window — its top
# window's closer clicked. NAMES ONLY: what a chain receives is made where it is asked (`receptions_of`: a gadget's
# point is read off a booted machine, and nothing boots at this module's import).
CHAINS = [(A_DESK, MENU), (WITH_ACCESSORIES, MENU), (WITH_WINDOWS, MENU), (WITH_WINDOWS, CLOSER)]


def receptions_of(chain):
    """What the chain `chain` receives at each idle in turn."""
    return THE_MENU_CHAIN if chain == MENU else (onto_the_top_window_s("the closer"), A_CLICK)


@functools.cache
def continued_through(label, blob, chain):
    """The machine `label` (its screen manager `blob`'s, or the ROM's) at each idle of `chain`, the first its own."""
    machines = [booted_as(label, blob)]
    for received in receptions_of(chain):
        machines.append(machines[-1].continued(*received))
    return tuple(machines)


every_chain = pytest.mark.parametrize("label, chain", CHAINS)


@every_machine
@every_blob
def test_every_boot_ends_at_the_rom_s_idle_because_the_desk_parks_last(label, blob):
    """WHICH DISPATCHER'S IDLE ENDS A BOOT: a process parks through the dispatcher of the build it runs, so the last
    park decides — and in every boot here the last to park is THE DESK (the ROM's code): both machines stand at the
    ROM's idle poll, in the same registers, the screen manager of the takeover machine parked EARLIER, in our frames."""
    for booted in (booted_as(label), booted_as(label, blob)):
        assert booted.idle == aes_boot.THE_ROM_S and booted.registers["pc"] == addrs.AES_ROM_IDLE_LOOP
        assert not (booted.long(aes.AES_RLR) or booted.long(aes.AES_DRL) or booted.word(aes.AES_FORK_COUNT))
    assert booted_as(label, blob).boot.polls >= 1 and booted_as(label, blob).boot.blanks == booted_as(label).boot.blanks == 1


@THREE_MACHINES
@every_blob
def test_a_machine_whose_screen_manager_parks_last_idles_in_our_dispatcher(label, blob):
    """...AND THE STOP EXISTS ON BOTH: the mouse moved onto a menu title wakes the screen manager ALONE — it drops the
    menu and parks inside mn_do, the last to park. The ROM's machine idles in the ROM's dispatcher; the takeover
    machine IN OURS: at the blob's keyboard poll, called from the blob's idle, nothing ready, woken or queued."""
    ours = aes_boot.ours_of(isr.blob_named(blob))
    rom_s, taken = (continued_through(label, each, MENU)[1] for each in (None, blob))
    assert rom_s.idle == aes_boot.THE_ROM_S and rom_s.registers["pc"] == addrs.AES_ROM_IDLE_LOOP
    assert taken.idle == aes_boot.OURS and taken.registers["pc"] == ours.poll
    back = taken.long(taken.registers["isp"]) & BUS
    assert ours.idle[0] <= back < ours.idle[1], "the poll is the idle's own: its return address lies in the blob's idle"
    assert aes_switch.waits_for_an_interrupt(taken.ram) and aes_switch.waits_for_an_interrupt(rom_s.ram)
    assert taken.resumed_in(taken.screen_manager()) == aes_boot.OURS


@every_chain
@every_blob
def test_woken_the_two_screen_managers_do_the_same(label, chain, blob):
    """THE LIVE FRAMES AND THE SAVED CONTEXT, VETTED BY WHAT THE SCREEN MANAGER DOES WHEN WOKEN. From the first idle
    the two machines RECEIVE THE SAME — real IKBD bytes through the ROM's ACIA handler, the system timer's ticks
    through Timer C's — idle after idle; and at every idle: THE SAME HANDLER CALLS in the same order with the same
    point (the ROM's ctlmgr's and ours, each watched at its own handlers' entries), and THE SAME MACHINE — the whole
    megabyte but the classes: the menu drawn, the item chosen, the message in the desk's or the accessory's hands,
    every AES list. Where the two idle in two dispatchers the comparison NAMES the two words that then differ by
    nature (and is refused them where they do not)."""
    rom_s, taken = continued_through(label, None, chain), continued_through(label, blob, chain)
    for step, (rom, ours) in enumerate(zip(rom_s[1:], taken[1:])):
        assert rom.observed == ours.observed, f"idle {step}: the ROM's ctlmgr called {rom.observed}, ours {ours.observed}"
        two_dispatchers = rom.idle != ours.idle
        beside = (aes_boot.LINE_F_MASK, aes_boot.TRAP_SAVE_FRAME) if two_dispatchers else ()
        result = aes_boot.compared(rom, ours, beside)
        assert result.differing == [], f"idle {step} of {chain}: differs at {[(hex(at), size) for at, size in result.differing]}"
        assert two_dispatchers or rom.registers == ours.registers
        # WHO MAY INTERRUPT THE IDLE is the machine's, whichever build's dispatcher stands there: supervisor mode, the
        # mask the horizontal blank left. The condition codes are by nature — those of the last test each build's
        # idle made before its poll (the ROM's `tst`, our compiler's own).
        for each in (rom, ours):
            assert each.registers["sr"] & aes_boot.OPEN_TO_INTERRUPTS == preinit_snapshot.SR_SUPERVISOR | addrs.HBL_IPL_FLOOR
        assert not rom.boot.writes_truncated and not ours.boot.writes_truncated
    assert any(rom.observed for rom in rom_s[1:]), "the chain never reached a handler of the screen manager"
    assert rom_s[-1].idle == taken[-1].idle == aes_boot.THE_ROM_S, "the chain ends with the desk parked last, as a boot does"


def test_the_chains_reach_both_handlers_with_the_cursor_s_point():
    """What the watch saw, read: the menu chain's first reception arrives at hctl_rect with the title's point, the
    closer's click at hctl_button with the closer's — on the ROM's machine, whose call the other shore is held to."""
    title = continued_through(A_DESK, None, MENU)[1]
    assert title.observed == (("hctl_rect", aes_event.THE_VIEW_TITLE_S_POINT),)
    closed = continued_through(WITH_WINDOWS, None, CLOSER)
    assert closed[1].observed == () and closed[2].observed == (("hctl_button", aes_gemctrl.gadget(WITH_WINDOWS, "the closer")),)


@THREE_MACHINES
@every_blob
def test_two_words_differ_by_nature_only_where_the_idles_are_two_dispatchers(label, blob):
    """THE DROPS NAMED BESIDE ARE MINIMAL, AND REFUSED WHERE NOT NEEDED: at a boot's idle (one dispatcher) naming
    either is refused — the machines do not differ there; where the takeover machine idles in OUR dispatcher each of
    the two is needed (without it the comparison names its bytes), and a name that is no class is refused."""
    rom, ours = booted_as(label), booted_as(label, blob)
    for unneeded in (aes_boot.LINE_F_MASK, aes_boot.TRAP_SAVE_FRAME):
        with pytest.raises(aes_boot.Refused, match="a class named beside and not needed"):
            aes_boot.compared(rom, ours, (unneeded,))
    with pytest.raises(aes_boot.Refused, match="no class a comparison may name beside"):
        aes_boot.compared(rom, ours, ("the screen",))
    rom, ours = (continued_through(label, each, MENU)[1] for each in (None, blob))
    _classes, beside = aes_boot.by_nature(rom, ours)
    for needed, other in ((aes_boot.LINE_F_MASK, aes_boot.TRAP_SAVE_FRAME), (aes_boot.TRAP_SAVE_FRAME, aes_boot.LINE_F_MASK)):
        lo, hi = beside[needed]
        left = aes_boot.compared(rom, ours, (other,)).differing
        assert left and all(lo <= at and at + size <= hi for at, size in left)
    assert set(aes_boot.by_nature(rom, ours)[0]) >= {aes_boot.DISPATCHER_STACK}


# ---- THE DEAD SPANS ARE DEAD: noise ----
DEAD_NOISE_SEED = 0x7052


@every_chain
@pytest.mark.parametrize("blob", (None, *isr.BLOBS), ids=("the ROM's own", *isr.BLOBS))
def test_noise_in_the_dead_spans_changes_no_continuation(label, chain, blob):
    """THE DROPPED SPANS THAT ARE DEAD, PROVED DEAD: the dispatcher's stack below the idle's stack pointer, the screen
    manager's stack below its parked stack pointer, the BIOS's register-save frame under savptr — filled with NOISE
    on the booted machine (the ROM's, and each takeover's), the machine receives the same chain and takes THE SAME
    INSTRUCTIONS to the same registers and the same handler calls at every idle; outside the noise the megabyte is
    the plain machine's, and inside it each byte is the noise carried or the very byte the plain run stored there."""
    plain = continued_through(label, blob, chain)
    spans = aes_boot.dead_spans(plain[0])
    assert all(lo < hi for lo, hi in spans.values()) and set(spans) == {
        aes_boot.DEAD_DISPATCHER_FRAMES, aes_boot.MANAGER_STACK, aes_boot.TRAP_SAVE_FRAME}
    noisy = aes_boot.noised(plain[0], spans.values(), DEAD_NOISE_SEED)
    noise = {at: noisy.ram[at] for lo, hi in spans.values() for at in range(lo, hi)}
    assert all(noisy.ram[at] != plain[0].ram[at] for at in noise)
    stored = set()
    for step, received in enumerate(receptions_of(chain), start=1):
        noisy = noisy.continued(*received)
        stored |= {at for start, length in plain[step].boot.stored for at in range(start, start + length)}
        assert noisy.registers == plain[step].registers and noisy.observed == plain[step].observed
        assert (noisy.boot.instructions, noisy.boot.cycles, noisy.idle) == (
            plain[step].boot.instructions, plain[step].boot.cycles, plain[step].idle)
        for at, size in aes_boot.differing_runs(noisy.ram, plain[step].ram):
            for each in range(at, at + size):
                assert each in noise and each not in stored and noisy.ram[each] == noise[each], (
                    f"idle {step}: the noised machine differs at {each:#x}, where the noise was not carried untouched")


@every_blob
def test_noise_in_a_live_frame_is_refused_by_name(blob):
    """...and the proof has teeth: the same noise ONE FRAME HIGHER — over the frame the screen manager is parked on,
    the status word and the PC switchto pops — is no machine: woken, it is resumed at a wild PC and never idles
    again — refused BY NAME, on the ROM's machine and the takeover's. And at OUR idle, the noise over the longword at
    the dispatcher's stack pointer — the poll's return address into the blob's idle — is refused the same way."""
    for whose in (None, blob):
        stood = continued_through(A_DESK, whose, MENU)[0]
        manager = stood.screen_manager()
        parked = stood.long(manager.uda + aes.UDA_SUPER_SP) & BUS
        live = aes_boot.noised(stood, [(parked, parked + aes_boot.FRAME_BYTES)], DEAD_NOISE_SEED)
        with pytest.raises(aes_boot.Refused, match="the machine never waits for an interrupt"):
            live.continued(*ONTO_THE_VIEW_TITLE, budget=LIVE_NOISE_INSNS)
    at_ours = continued_through(A_DESK, blob, MENU)[1]
    sp = at_ours.registers["isp"]
    assert at_ours.idle == aes_boot.OURS
    with pytest.raises(aes_boot.Refused, match="the machine never waits for an interrupt"):
        aes_boot.noised(at_ours, [(sp, sp + LONG_BYTES)], DEAD_NOISE_SEED).continued(*ONTO_ITS_PLAIN_ITEM, budget=LIVE_NOISE_INSNS)


@pytest.mark.parametrize("label", (A_DESK, WITH_WINDOWS))
@every_blob
def test_noise_in_the_dead_spans_at_our_idle_changes_no_continuation(label, blob):
    """THE SAME PROOF WHERE THE MACHINE IDLES IN OUR DISPATCHER (the menu dropped, the screen manager parked last, in
    mn_do): the dead part of the dispatcher's stack — all of it below OUR idle's stack pointer, the part of the
    dropped whole stack that is not the two idles' live frames — the screen manager's stack below its parked stack
    pointer (deeper here: it sleeps inside the menu's own wait) and the BIOS's register-save frame, in which OUR
    idle's poll last saved. Noised, the machine takes the rest of the chain exactly as the plain one does."""
    plain = continued_through(label, blob, MENU)
    assert plain[1].idle == aes_boot.OURS
    spans = aes_boot.dead_spans(plain[1])
    bottom, top = DISPATCHER_STACK_PINNED
    assert spans[aes_boot.DEAD_DISPATCHER_FRAMES] == (bottom, plain[1].registers["isp"]) and bottom < plain[1].registers["isp"] < top
    assert spans[aes_boot.MANAGER_STACK][1] < aes_boot.dead_spans(plain[0])[aes_boot.MANAGER_STACK][1], "parked deeper than at the boot"
    noisy = aes_boot.noised(plain[1], spans.values(), DEAD_NOISE_SEED)
    noise = {at: noisy.ram[at] for lo, hi in spans.values() for at in range(lo, hi)}
    stored = set()
    for step, received in enumerate(receptions_of(MENU)[1:], start=2):
        noisy = noisy.continued(*received)
        stored |= {at for start, length in plain[step].boot.stored for at in range(start, start + length)}
        assert (noisy.registers, noisy.observed, noisy.boot.instructions, noisy.boot.cycles, noisy.idle) == (
            plain[step].registers, plain[step].observed, plain[step].boot.instructions, plain[step].boot.cycles, plain[step].idle)
        for at, size in aes_boot.differing_runs(noisy.ram, plain[step].ram):
            for each in range(at, at + size):
                assert each in noise and each not in stored and noisy.ram[each] == noise[each], f"idle {step}: differs at {each:#x}"


LIVE_NOISE_INSNS = 200_000              # a strayed machine is not waited on: the plain one arrives in some 80,000
A_POLL_AND_NO_MORE = 5_000              # instructions: one pass of an idle's loop, its keyboard poll a BIOS trap
STANDS_AT = ("pc", "isp", "usp", *(f"d{n}" for n in range(3, 8)), *(f"a{n}" for n in range(3, 7)))    # ...and what a C call keeps


# ---- a machine continued: its refusals, and what keeps a boot ----
def test_a_machine_is_continued_from_an_idle_by_what_it_can_receive_or_refused():
    """A boot stopped before its first idle stands at none; a reception that is no IKBD byte, mouse move or click's
    ticks is none; and a machine that NEVER IDLES — the button pressed on a menu's item and HELD: the screen manager
    sends its message and waits the button up by yielding (ct_msgup's `while (button & 1) dsptch()`), ready for ever —
    is refused by name inside its budget, not waited on."""
    with pytest.raises(aes_boot.Refused, match="stands at no idle"):
        aes_boot.continued.derive(at_the_rom_s_ctlmgr(A_DESK), ())
    with pytest.raises(aes_boot.Refused, match="a machine cannot receive"):
        booted_as(A_DESK).continued(("a key typed", 0x1c))
    with pytest.raises(aes_boot.Refused, match="the mouse cannot be moved to"):
        booted_as(A_DESK).continued(aes_boot.mouse_to(4000, 5))
    on_the_item = continued_through(A_DESK, None, MENU)[2]
    with pytest.raises(aes_boot.Refused, match="the machine never waits for an interrupt"):
        on_the_item.continued(aes_boot.ikbd(aes_boot.LEFT_DOWN, 0, 0), aes_boot.CLICK_TICKS, budget=LIVE_NOISE_INSNS)


@every_blob
def test_a_machine_that_receives_nothing_idles_again_where_it_stood(blob):
    """Continued with nothing received, a machine polls once and waits again AT THE SAME POLL, ON THE SAME STACK: the
    same megabyte outside its dead spans — from the ROM's idle, where the poll's own masked return rewrites the Line-F
    mask word (the ROM's code, and that word alone), and from OUR idle (the run entered AT the blob's poll, its return
    address into the blob's idle armed), where no C writes it. The scratch registers are then the poll's own leavings
    (at a boot's first idle they are the last switch's), and from there on the machine is A FIXED POINT: continued
    again, the same registers and the same megabyte, byte for byte."""
    (mask_lo, mask_hi, _why), = aes.LINE_F_MASK_WINDOW
    for stood in (booted_as(A_DESK), booted_as(A_DESK, blob),
                  continued_through(A_DESK, blob, MENU)[1]):
        again = stood.continued()
        left_out = [*aes_boot.dead_spans(stood).values(), *([(mask_lo, mask_hi)] if stood.idle == aes_boot.THE_ROM_S else [])]
        differing = [(at, size) for at, size in aes_boot.differing_runs(stood.ram, again.ram)
                     if not any(lo <= at and at + size <= hi for lo, hi in left_out)]
        assert differing == [] and again.idle == stood.idle and again.observed == ()
        assert {name: again.registers[name] for name in STANDS_AT} == {name: stood.registers[name] for name in STANDS_AT}
        assert again.registers["sr"] & aes_boot.OPEN_TO_INTERRUPTS == stood.registers["sr"] & aes_boot.OPEN_TO_INTERRUPTS, (
            "the machine is entered under the status register its idle was met with: the mask is not the harness's")
        assert 0 < again.boot.instructions < A_POLL_AND_NO_MORE
        once_more = again.continued()
        assert (once_more.ram, once_more.registers, once_more.boot.instructions) == (again.ram, again.registers, again.boot.instructions)


def test_a_takeover_boot_is_kept_by_the_blob_s_content():
    """`booted` is keyed by the pre-init machine AND THE BLOB, by value: one changed byte of the blob's image, another
    entry, another poll or another moment of the lay is another question — and the ROM's own boot is none of them.
    A source edit rebuilds the blob, so it re-derives every takeover machine (and the tree's key moves with it)."""
    capture, disk = capture_and_disk(A_DESK)
    bench, shipped = (aes_boot.ours_of(isr.blob_named(name)) for name in isr.BLOBS)

    def key(**named):
        return derived.key_of(aes_boot.booted.derive, (capture, disk), named)

    image = bytearray(bench.image)
    image[-1] ^= 1
    others = (key(ours=shipped), key(ours=bench._replace(image=bytes(image))), key(ours=bench._replace(entry=bench.entry + 2)),
              key(ours=bench._replace(poll=bench.poll + 2)), key(ours=bench, laid=aes_boot.FROM_THE_START), key())
    assert key(ours=bench) == key(ours=aes_boot.ours_of(isr.blob())) and len({key(ours=bench), *others}) == 1 + len(others)
    assert bench.image != shipped.image and bench.entry == isr.blob().entry(aes_boot.ENTRY_SYMBOL)


@every_blob
def test_a_screen_manager_parked_in_the_rom_s_text_is_no_takeover_machine(blob):
    """`_TakingOver.made`'s last vet, on a real takeover machine's own megabyte: as it stands it is passed; with the
    PC of the frame its screen manager is parked on naming the ROM's text — a machine whose `rte` entered our entry
    and whose screen manager all the same runs the ROM's code — it is refused by name. (No boot here makes one: the
    vet is held on its inputs.)"""
    booted = booted_as(A_DESK, blob)
    memory = booted.image()
    taking = aes_boot._TakingOver(memory, booted.ours, aes_boot.FROM_THE_START)
    taking.taken, taking.entered, taking._stored_in_the_span = booted.takeover, True, lambda since, until=None: []
    assert taking.made(memory, True) == booted.takeover
    manager = booted.screen_manager()
    parked = booted.long(manager.uda + aes.UDA_SUPER_SP) & BUS
    memory[parked + aes_boot.FRAME_PC:parked + aes_boot.FRAME_BYTES] = struct.pack(">I", addrs.AES_ROM_DSPTCH)
    with pytest.raises(aes_boot.Refused, match=f"stands parked at {addrs.AES_ROM_DSPTCH:#x}, in the ROM's text"):
        taking.made(memory, True)
    assert taking.made(memory, False) == booted.takeover, "a boot stopped at `until` stands at no idle: nothing is parked yet"


@every_blob
def test_a_poll_of_ours_is_an_idle_only_where_the_blob_s_idle_made_it(blob):
    """THE STOP THAT ENDS A RUN IN OUR DISPATCHER, on its inputs: the blob's keyboard poll is called by its idle AND
    by its ev_multi. Over a machine that waits for an interrupt, a stop at the poll whose return address lies in the
    blob's idle ends the run there (an idle of OURS, a poll counted); one that returns anywhere else — ev_multi's —
    ends nothing and counts nothing, though the three words idle tests say the machine waits."""
    booted = continued_through(A_DESK, blob, MENU)[1]
    ours, sp = booted.ours, booted.registers["isp"]
    assert booted.idle == aes_boot.OURS and aes_switch.waits_for_an_interrupt(booted.ram)
    for back, ends in ((ours.idle[0], True), (ours.idle[1] - WORD_BYTES, True), (ours.idle[1], False),
                       (ours.idle[0] - WORD_BYTES, False), (ours.entry, False)):
        memory = booted.image()
        memory[sp:sp + LONG_BYTES] = struct.pack(">I", back)
        floppy = aes_boot.continued_through_the_model(memory, booted.boot).floppy
        run = aes_boot._Run(memory, floppy, aes_boot.CONTINUED_INSNS, ours=ours)
        assert run._stopped(ours.poll, sp) is ends
        assert (run.idle, run.polls) == ((aes_boot.OURS, 1) if ends else (None, 0))


# ---- THE CLASSES OF TWO DISPATCHERS' IDLES, PINNED FROM OUTSIDE THE CODE THAT NAMES THEM ------------------------------------
# What `by_nature` answers where the two machines idle in two builds' dispatchers is held to spans READ ELSEWHERE:
# the dispatcher's stack from the ROM's own text (savestate's `lea <top>,sp`) and the word under it (psetup's SR
# save word, the last of the scheduler's three: the stack's first byte is the one after), the mask word from the
# AES's header, the BIOS's save frame from the machine's `savptr`.
SAVESTATE_LOADS_THE_DISPATCHER_STACK_AT = 0xfe3922      # `lea $8c1a,sp`
LEA_ABSOLUTE_LONG_TO_SP = 0x4ff9
USP_READS_BELOW_THE_STACK = 0x100       # the bytes under the dispatcher's stack: the SR save words, and what the USP names


def _dispatcher_stack_pinned():
    opcode, top = struct.unpack_from(">HI", BASE_IMAGE, SAVESTATE_LOADS_THE_DISPATCHER_STACK_AT)
    assert opcode == LEA_ABSOLUTE_LONG_TO_SP
    return aes.AES_SR_PSETUP + WORD_BYTES, top


DISPATCHER_STACK_PINNED = _dispatcher_stack_pinned()


def pinned_two_dispatcher_classes(ours):
    """`{class: (lo, hi)}` for a takeover machine that idles in OUR dispatcher beside the ROM's that idles in its own —
    from the pins above and the machine's own pointers, by no line of `by_nature`."""
    manager, savptr = ours.screen_manager(), ours.long(addrs.SYSVAR_SAVPTR) & BUS
    return {aes_boot.DISPATCHER_STACK: DISPATCHER_STACK_PINNED,
            aes_boot.SAVED_CONTEXT: (manager.uda + aes.UDA_REGS, manager.uda + aes.UDA_TRAP_SSP),
            aes_boot.MANAGER_STACK: (manager.uda + aes.UDA_STATE_BYTES, aes.AES_UDA1_STACK_TOP),
            aes_boot.THE_BLOB: (ours.ours.base, ours.ours.base + len(ours.ours.image)),
            aes_boot.LINE_F_MASK: (aes.AES_LINEF_MASK_WORD, aes.AES_LINEF_MASK_WORD + WORD_BYTES),
            aes_boot.TRAP_SAVE_FRAME: (savptr - addrs.TRAP_SAVE_FRAME_BYTES, savptr)}


@THREE_MACHINES
@every_blob
def test_the_classes_of_two_dispatchers_idles_are_the_pinned_spans_and_not_a_byte_more(label, blob):
    """ON A MACHINE THAT IDLES IN OUR DISPATCHER (both idles of the menu chain that do): the classes `by_nature`
    answers ARE the pinned ones — the dispatcher's WHOLE stack and no byte under or over it, the mask word's two
    bytes, the forty-six of the save frame under savptr — and the comparison SEES a byte flipped just outside each
    pinned span (and anywhere in the 256 bytes UNDER the dispatcher's stack, which hold the scheduler's SR save words
    and what the USP names at an idle), and none flipped at either end inside. The probes are the pins', so a class
    widened in the code is a byte the comparison no longer sees."""
    both = (aes_boot.LINE_F_MASK, aes_boot.TRAP_SAVE_FRAME)
    for step in (1, 2):
        rom, ours = (continued_through(label, each, MENU)[step] for each in (None, blob))
        assert rom.idle == aes_boot.THE_ROM_S and ours.idle == aes_boot.OURS
        pinned = pinned_two_dispatcher_classes(ours)
        classes, beside = aes_boot.by_nature(rom, ours)
        assert {**classes, **beside} == pinned
        assert aes_boot.compared(rom, ours, both).differing == []
        if step == 2 and label != A_DESK:
            continue                    # the flips below: one idle of each machine, and both of the desk's
        bottom, _top = pinned[aes_boot.DISPATCHER_STACK]
        under = [bottom - offset for offset in (1, 2, 3, 4, 5, 6, USP_READS_BELOW_THE_STACK // 2, USP_READS_BELOW_THE_STACK)]
        for lo, hi in pinned.values():
            for at in {lo - 1, hi, *under}:
                assert aes_boot.compared(rom, flipped(ours, at), both).differing == [(at, 1)], f"unseen at {at:#x}, beside [{lo:#x}, {hi:#x})"
            for at in (lo, hi - 1):
                assert aes_boot.compared(rom, flipped(ours, at), both).differing == []


def test_a_comparison_is_of_the_rom_s_machine_and_a_takeover_s_whose_screen_managers_are_one_process():
    """`by_nature`'s two refusals: the second machine must be a takeover's and the first the ROM's own (either the
    other way round, or two of a kind, is refused by name — no AttributeError), and the two screen managers must be
    ONE process by their PDs' own fields: a ROM machine whose SCRENMGR has another id is not the machine compared."""
    rom, ours = booted_as(A_DESK), booted_as(A_DESK, "the bench blob")
    for first, second in ((rom, rom), (ours, rom), (ours, ours)):
        with pytest.raises(aes_boot.Refused, match="a comparison is of the machine THE ROM BOOTED and, second"):
            aes_boot.compared(first, second)
    manager = rom.screen_manager()
    ram = bytearray(rom.ram)
    ram[manager.pd + aes.PD_PID:manager.pd + aes.PD_PID + WORD_BYTES] = struct.pack(">H", manager.pid + 4)
    another = aes_boot.Machine(rom.boot._replace(ram=bytes(ram)))
    with pytest.raises(aes_boot.Refused, match="the two machines' screen managers are not one process"):
        aes_boot.compared(another, ours)


@every_blob
def test_our_entry_must_be_entered_on_the_top_of_the_screen_manager_s_stack(blob):
    """`_TakingOver._entered`, on its inputs: the stop at our entry is the `rte`'s landing — on the stack's top, the
    frame popped — and at any other stack pointer (a call of the entry, a second arrival) it is refused by name."""
    booted = booted_as(A_DESK, blob)
    top = booted.takeover.stack[1]
    for sp, said in ((top, None), (top - aes_boot.FRAME_BYTES, "not on the top"), (top - LONG_BYTES, "not on the top"),
                     (top + WORD_BYTES, "not on the top")):
        taking = aes_boot._TakingOver(booted.image(), booted.ours, aes_boot.FROM_THE_START)
        taking.taken, taking.armed = booted.takeover, frozenset({booted.ours.entry})
        if said is None:
            taking.stopped(booted.ours.entry, sp, 0)
            assert taking.entered and taking.armed == frozenset()
        else:
            with pytest.raises(aes_boot.Refused, match=f"our entry is entered at SP {sp:#x}, {said}"):
                taking.stopped(booted.ours.entry, sp, 0)
            assert not taking.entered


# ---- "NO STORE AFTER THE LAY", THROUGH THE REAL LEDGER --------------------------------------------------------------------
STORE_D0_WORD_ABSOLUTE = b"\x33\xc0"    # move.w d0,<xxx>.l
JUMP_ABSOLUTE = b"\x4e\xf9"             # jmp <xxx>.l


def storing_into_itself(ours):
    """`ours` WITH AN ENTRY THAT STORES INTO THE BLOB'S OWN SPAN — twelve bytes of code and a word appended to the
    image: `move.w d0,<the word>` (D0 is zero at the first entry, and so is the word: the store changes NO byte),
    then `jmp <the blob's own entry>`. A labelled forgery of a BUILD, for the RED alone."""
    stub = ours.base + len(ours.image)
    word = stub + len(STORE_D0_WORD_ABSOLUTE) + LONG_BYTES + len(JUMP_ABSOLUTE) + LONG_BYTES
    code = STORE_D0_WORD_ABSOLUTE + struct.pack(">I", word) + JUMP_ABSOLUTE + struct.pack(">I", ours.entry) + bytes(WORD_BYTES)
    return ours._replace(image=ours.image + code, end=stub + len(code), entry=stub), word


@every_blob
@pytest.mark.parametrize("label", (A_DESK, WITH_ACCESSORIES))
def test_a_store_into_the_blob_after_the_lay_is_seen_by_the_run_s_own_ledger_and_refused(label, blob):
    """RED, BY A REAL BOOT AND THE REAL LEDGER, THE BLOB LAID AT THE STOP: a build whose entry stores one word into its
    own span — a zero over a zero: no byte changes, so only the ledger can tell — is refused by name where the boot
    ends, the two bytes counted. (What the mark is for: without it the ledger's entries before the lay — Pexec's
    clear — would be read as stores over the blob, and with it past them all, nothing would.)"""
    forged, word = storing_into_itself(aes_boot.ours_of(isr.blob_named(blob)))
    with pytest.raises(aes_boot.Refused, match=f"THE BOOT STORED OVER THE BLOB, laid at the boot's first switchto `rte`: "
                                               f"2 byte\\(s\\) of its span .* from {word:#x} on"):
        aes_boot.booted.derive(*capture_and_disk(label), ours=forged)


# ---- A CONTINUED TAKEOVER MACHINE STILL HOLDS ITS BLOB -----------------------------------------------------------------------
def with_a_blob_spanning(booted, lo, hi):
    """The takeover machine `booted` AS IF ITS BLOB LAY OVER `[lo, hi)` — a labelled forgery of the `Ours` it carries
    (the span and the bytes found there; its entry, poll and idle are the real blob's, so it runs as it did): what a
    continuation that stores THERE is to the vet."""
    forged = booted.ours._replace(base=lo, end=hi, image=booted.ram[lo:hi])
    return aes_boot.Machine(booted.boot._replace(takeover=booted.takeover._replace(ours=forged)))


@every_blob
def test_a_continuation_that_reaches_the_blob_is_refused_by_name(blob):
    """THE STANDING LIMIT, RED three ways through the continuation's own vet (`_vet_the_blob_was_not_reached`):
      * THE RUN'S LEDGER: a span the continued run really stores in (the screen manager's saved context, which
        savestate writes when it parks again) — refused, the bytes counted;
      * AN INTERRUPT HANDLER'S STORES: a span the ROM's mouse interrupt writes (the cursor's position), the machine
        receiving a move — refused though the run that follows stores nothing there;
      * BYTES NO LEDGER NAMES: the machine's blob with one byte of its text changed before it is continued — refused
        as bytes that are not the blob's.
    And the plain machine, the same receptions, is continued."""
    booted = booted_as(A_DESK, blob)
    manager = booted.screen_manager()
    context = (manager.uda + aes.UDA_REGS, manager.uda + aes.UDA_TRAP_SSP)
    cursor = (vdi.LINEA_GCURX, vdi.LINEA_GCURY + WORD_BYTES)
    assert booted.continued(*ONTO_THE_VIEW_TITLE).observed
    with pytest.raises(aes_boot.Refused, match="CANNOT BE CONTINUED THROUGH AN ALLOCATION THAT REACHES THE BLOB: the "
                                               f"continuation stored .* byte\\(s\\) of its span \\[{context[0]:#x}"):
        with_a_blob_spanning(booted, *context).continued(*ONTO_THE_VIEW_TITLE)
    off_the_bar = (aes_boot.mouse_to(*aes_event.A_POINT_ON_THE_DESKTOP),)
    quiet = booted.continued(*off_the_bar)
    assert not {at for start, length in quiet.boot.stored for at in range(start, start + length)} & set(range(*cursor)), (
        "the premise: the run after a move over the desktop stores nothing at the cursor's position — the handler did")
    with pytest.raises(aes_boot.Refused, match=f"the continuation stored .* byte\\(s\\) of its span \\[{cursor[0]:#x}"):
        with_a_blob_spanning(booted, *cursor).continued(*off_the_bar)
    for at in (booted.ours.entry + 5, booted.ours.base + len(booted.ours.image) - 1):
        changed = bytearray(booted.ram)
        changed[at] ^= 0xff
        with pytest.raises(aes_boot.Refused, match="left its span holding other bytes than the blob's"):
            aes_boot.Machine(booted.boot._replace(ram=bytes(changed))).continued()


def test_an_interrupt_the_idle_s_mask_would_never_let_in_is_refused():
    """THE INTERRUPT MODEL DELIVERS ONLY WHAT THE CPU WOULD TAKE: a machine whose idle stands at mask 6 or 7 — a
    dispatcher that left the interrupts shut — receives no IKBD byte and no tick: refused by name, where a model that
    ran the handler anyway would show a dead machine alive. At 5 and below an MFP interrupt is taken."""
    booted = booted_as(A_DESK)
    for mask, said in ((7, "the interrupt mask at 7"), (6, "the interrupt mask at 6")):
        shut = {**booted.registers, "sr": booted.registers["sr"] & ~addrs.SR_IPL_MASK | mask << aes_boot.SR_IPL_SHIFT}
        stood = aes_boot.Machine(booted.boot._replace(registers=shut))
        for received in (ONTO_THE_VIEW_TITLE, (aes_boot.ikbd(aes_boot.LEFT_DOWN, 0, 0),)):
            with pytest.raises(aes_boot.Refused, match=f"{said}: the IKBD's byte .* is never taken. On iron this machine is dead"):
                stood.continued(*received)
    memory = booted.image()
    for mask in range(aes_boot.MFP_LEVEL):
        aes_boot._Receiving(memory, preinit_snapshot.SR_SUPERVISOR | mask << aes_boot.SR_IPL_SHIFT).all_of(
            (aes_boot.ikbd(aes_boot.NO_BUTTON, 1, 0),))
    with pytest.raises(aes_boot.Refused, match="the system timer's tick .* is never taken"):
        pressed = booted.image()
        aes_boot._Receiving(pressed, booted.registers["sr"]).all_of((aes_boot.ikbd(aes_boot.LEFT_DOWN, 0, 0),))
        aes_boot._Receiving(pressed, booted.registers["sr"] | addrs.SR_IPL_MASK).all_of((aes_boot.CLICK_TICKS,))


# ---- THE TRAP DOOR AS OURS (band 5 wave 3): the takeover handed a door ---------------------------------------------------------
# EVERY PROOF BELOW IS MADE WITH THE BLOB'S OWN DOOR AS LINKED (`src/aes/trapdoor.S`: `aes_rom_trap2`, and
# `switch.S`'s gotopgm), found by symbol, on both blobs — since the narrow door flip (band 5 wave 3, slice F). Until
# then a PROTOTYPE door stood in (the ROM's handler, exit and aes_entry assembled after the blob): the shipped door
# was held to its bytes, gave the same machines and the same measured depths, and the prototype is RETIRED with the
# flip. A DOOR IS STILL A PARAMETER of the takeover: these proofs hand it THE VECTOR AND THE PROGRAMS (two parts —
# the critical-error vector is added where its own tests say), and Tier 3 hands it `aes_event.THE_DOOR`, whole (the
# trap door's three and, since the full flip of band 5 wave 4, the four parts that leave, at an idle, no longword
# holding by value the ROM's copy of a routine the registry declares: `test_the_shipped_door_itself_boots_...`, and
# the scan in `test_aes_boot_w4.py`).
QUIET_PAIR, SIX_WAY_PAIR = WITH_ACCESSORIES, "both wait six ways"
DOOR_MACHINES = (A_DESK, QUIET_PAIR, SIX_WAY_PAIR, WITH_WINDOWS)
every_door_machine = pytest.mark.parametrize("label", DOOR_MACHINES)
THE_VECTOR, A_PROGRAM = aes_event.GEM_TRAP_VECTOR.what, aes_event.PROGRAM_ENTRY.what
THE_VECTOR_AND_THE_PROGRAMS = (aes_event.GEM_TRAP_VECTOR, aes_event.PROGRAM_ENTRY)


@functools.cache
def the_door_of(blob):
    return aes_boot.ours_of(isr.blob_named(blob), door=THE_VECTOR_AND_THE_PROGRAMS)


@functools.cache
def behind_a_door(label, blob):
    """The machine `label`, its screen manager AND ITS TRAP DOOR `blob`'s (its own handler and gotopgm, as linked)."""
    return aes_boot.Machine(aes_boot.booted(*capture_and_disk(label), ours=the_door_of(blob)))


def programs_of(booted):
    """The loaded programs of a booted machine, through its own pointers: the spare static PD's, then the allocated."""
    return [process for process in (booted.static_processes()[-1], *booted.allocated_accessories()) if process.basepage]


@every_blob
def test_the_door_handed_the_takeover_is_the_blob_s_own_and_nothing_is_appended(blob):
    """The fixture, read: the blob's own bytes and nothing after them; the vector's entry is `aes_rom_trap2` — whose
    first two words are the ROM's own handler's — and a program's entry the blob's gotopgm, each by symbol, inside
    the blob."""
    built = isr.blob_named(blob)
    plain, ours = aes_boot.ours_of(built), the_door_of(blob)
    assert ours._replace(door=()) == plain and plain.door == ()
    (vector, ((rom_trap, our_trap),)), (program, ((rom_gotopgm, our_gotopgm),)) = ours.door
    assert (vector, rom_trap, program, rom_gotopgm) == (THE_VECTOR, addrs.GEM_TRAP2, A_PROGRAM, addrs.AES_ROM_GOTOPGM)
    assert our_trap == built.entry("aes_rom_trap2") and our_gotopgm == built.entry(aes_boot.GOTOPGM_SYMBOL)
    assert all(plain.base <= entry < plain.base + len(plain.image) and not entry % WORD_BYTES for entry in (our_trap, our_gotopgm))
    at = our_trap - ours.base
    assert ours.image[at:at + 2 * WORD_BYTES] == BASE_IMAGE[rom_trap:rom_trap + 2 * WORD_BYTES]


@every_blob
def test_a_door_s_entries_are_found_by_symbol_or_the_blob_is_refused_by_name(blob):
    """`ours_of(blob, door=)`: each declaration answered by the blob's OWN symbols — or the blob refused, naming the
    entry it does not link and the declaration that then cannot be mapped. (Both blobs link every part's since wave
    4's slice I: each part is found, and THE REFUSAL IS MADE with a declaration naming an entry no blob has.) THE
    DOOR IS EIGHT PARTS: the trap door's three, gem_entry's three by-value stores, the two glues (the full flip) and,
    since band 6's binding, the Line-F call table the handler's copy indexes."""
    built = isr.blob_named(blob)
    placed = {symbol.name: symbol.start for symbol in transcription.symbol_table(built.elf) if symbol.kind in "Tt"}
    assert aes_event.THE_TRAP_DOOR == (aes_event.GEM_TRAP_VECTOR, aes_event.PROGRAM_ENTRY, aes_event.CRITICAL_ERROR_VECTOR)
    assert aes_event.THE_DOOR == (*aes_event.THE_TRAP_DOOR, aes_event.JUSTRETF_SLOT, aes_event.TICK_GLUE,
                                  aes_event.USERBLK_TRAMPOLINE_SLOT, aes_event.GLUE_CODES, aes_event.LINEF_TABLE_SLOT)
    for part in aes_event.THE_DOOR:
        missing = [symbol for symbol in part.symbols.values() if symbol not in placed]
        if missing:
            with pytest.raises(aes_boot.Refused, match=f"has no entry `{missing[0]}`: {fnmatch.translate(part.what)[4:-3]} cannot be mapped"):
                aes_boot.ours_of(built, door=(part,))
        else:
            mapping = tuple(sorted((rom, placed[symbol]) for rom, symbol in part.symbols.items()))
            assert aes_boot.ours_of(built, door=(part,)).door == (aes_boot.DoorPart(part.what, mapping),)
        unlinked = part._replace(symbols={rom: f"{symbol}_that_no_blob_links" for rom, symbol in part.symbols.items()})
        with pytest.raises(aes_boot.Refused, match=f"has no entry `[a-z0-9_]+_that_no_blob_links`: {fnmatch.translate(part.what)[4:-3]} cannot be mapped"):
            aes_boot.ours_of(built, door=(unlinked,))


@every_door_machine
@every_blob
def test_behind_a_door_every_loaded_program_is_ours_and_the_desk_is_the_rom_s(label, blob):
    """THE DOOR TAKEOVER, on every kind of machine and both blobs. MAPPED, and nothing else: `$88` from the ROM's
    handler to the door's, and the first-entry frame of EVERY LOADED PROGRAM — found by walking the machine, the
    allocated accessory's on a stack the layout decides — from the ROM's gotopgm to the blob's. WHO RAN, by the cycle
    profile from the lay on: the ROM's handler, exit, aes_entry and gotopgm ZERO cycles; ours ran (the handler on
    every machine: the desk's own VDI calls arrive at it; gotopgm where a program was loaded). WHOSE: the desk is
    resumed in the ROM's text, the screen manager and every accessory in OURS."""
    booted, ours = behind_a_door(label, blob), the_door_of(blob)
    door, programs = booted.door, programs_of(booted)
    (_vector, ((rom_trap, our_trap),)), (_program, ((rom_gotopgm, our_gotopgm),)) = ours.door
    assert door.vectors == {addrs.VECTOR_TRAP_GEM: (rom_trap, our_trap)} and booted.long(addrs.VECTOR_TRAP_GEM) == our_trap
    assert [(taken.pd, taken.name) for taken in door.programs] == [(process.pd, process.name) for process in programs]
    assert len(programs) == (0 if EVERY_MACHINE[label] is None else len(aes_boot.ACCESSORY_NAMES))
    for taken, process in zip(door.programs, programs):
        lo, top = taken.stack
        assert lo == process.uda + aes.UDA_STATE_BYTES and taken.slot == top - LONG_BYTES
        assert lo < booted.long(process.uda + aes.UDA_SUPER_SP) & BUS < top, "parked inside the span the stop found"
    assert set(door.ran) == {THE_VECTOR, A_PROGRAM} and all(rom_s == 0 for _ours, rom_s in door.ran.values())
    assert door.ran[THE_VECTOR][0] > 0 and bool(door.ran[A_PROGRAM][0]) == bool(programs)
    assert {process.name: booted.resumed_in(process) for process in booted.waiting()} == {
        process.name: aes_boot.THE_ROM_S if process.pid == DESK_PID else aes_boot.OURS for process in booted.waiting()}
    assert booted.takeover.stored_after == () and booted.ram[ours.base:ours.base + len(ours.image)] == ours.image


def test_a_program_that_is_not_one_process_on_both_machines_is_refused_by_name():
    """RED for `_of_a_program` (wave 3's review, mutant A5): the ROM-booted machine with ONE WORD of an accessory's PD
    doctored — its pid — is no machine to compare a door machine with: that program's classes would be read through
    another process's pointers."""
    rom, ours = booted_as(QUIET_PAIR), behind_a_door(QUIET_PAIR, "the bench blob")
    program = ours.door.programs[-1]
    ram = bytearray(rom.ram)
    pid_at = program.pd + aes.PD_PID
    ram[pid_at:pid_at + WORD_BYTES] = struct.pack(">H", case.word_in(rom.ram, pid_at) + 4)
    with pytest.raises(aes_boot.Refused, match=f"the two machines' {program.name.decode().strip()} are not one process"):
        aes_boot.compared(aes_boot.Machine(rom.boot._replace(ram=bytes(ram))), ours)


THE_SHIPPED_BLOB = "the shipped blob"
CRITICAL_ERRORS = aes_event.CRITICAL_ERROR_VECTOR.what


BUTTON_VECTOR, MOTION_VECTOR, TICK_VECTOR = (vdi.field("LINEA", name).at for name in ("USER_BUT", "USER_MOT", "USER_TIM"))
# THE LONGWORDS OF A MACHINE THE DOOR MAPS (`aes_event.THE_MACHINE_S_VECTORS`), `{slot: (the ROM's routine, the build's
# symbol for it)}` — spelt here by the ROM's own addresses, not read back out of the registry.
THE_DOOR_S_LONGWORDS = {
    addrs.VECTOR_TRAP_GEM: (addrs.GEM_TRAP2, "aes_rom_trap2"), aes_event.ETV_CRITIC: (addrs.AES_ROM_CRIT_ERR, "aes_rom_crit_err"),
    aes_event.JUSTRETF_KEPT_AT: (addrs.AES_ROM_JUSTRETF, "aes_rom_justretf"),
    aes_event.TICK_GLUE_KEPT_AT: (addrs.AES_ROM_TICK_GLUE, "aes_rom_tick_glue"), TICK_VECTOR: (addrs.AES_ROM_TICK_GLUE, "aes_rom_tick_glue"),
    aes.AES_USERDEF_TRAMPOLINE: (addrs.AES_ROM_UB_TRAMPOLINE, "aes_rom_ub_trampoline"),
    BUTTON_VECTOR: (addrs.AES_ROM_BUTTON_GLUE, "aes_rom_button_glue"), MOTION_VECTOR: (addrs.AES_ROM_MOTION_GLUE, "aes_rom_motion_glue"),
    # (band 6's binding: the handler copy's table, `$cc24`)
    aes_event.LINEF_TABLE_SLOT.slots[0]: (aes.AES_LINEF_TABLE, "aes_linef_table")}
# ...and the parts NOTHING ENTERS IN A BOOT (no critical error, no tick, no mouse packet, no cursor routine called, no
# window item drawn before the first idle): neither shore's routine runs one cycle there. Each is ENTERED by a
# continuation (`test_behind_the_door_...`, below, and `test_aes_boot_w4.py`).
# (The Line-F TABLE is no routine: nothing is entered at it — what runs through it is each entry's — so its part's
# counts are none on either shore, the boot's calls through it every one.)
NOT_ENTERED_IN_A_BOOT = {CRITICAL_ERRORS, aes_event.JUSTRETF_SLOT.what, aes_event.TICK_GLUE.what, aes_event.USERBLK_TRAMPOLINE_SLOT.what,
                         aes_event.GLUE_CODES.what, aes_event.LINEF_TABLE_SLOT.what}


def test_the_shipped_door_itself_boots_a_machine_every_vet_passing_and_the_rom_s_door_runs_no_cycle():
    """THE DOOR, EVERY PART, AS TIER 3 HANDS IT: `ours_of(blob, door=aes_event.THE_DOOR)` — the shipped blob's OWN
    `aes_rom_trap2`, `aes_rom_gotopgm` and `aes_rom_crit_err` (the trap door's three) AND, since the full flip (band 5
    wave 4), its `aes_rom_justretf`, `aes_rom_tick_glue`, `aes_rom_ub_trampoline` and the two glues, each found by
    symbol — takes the quiet pair's boot to its idle. Every vet of the takeover passes; EIGHT LONGWORDS hold the
    blob's entries where the ROM's gem_entry and gem_main had stored the ROM's (`$88`, `$404`, justretf's slot, the
    tick glue's kept longword and the VDI's tick vector, the desk's trampoline slot, the VDI's button and motion
    vectors) — NINE since band 6's binding, the handler copy's table `$cc24` OURS; both accessories were entered through the blob's gotopgm and trapped into the blob's handler; THE ROM'S
    TEXT OF EVERY PART RAN ZERO CYCLES from the lay on (and the parts nothing enters in a boot ran none of ours
    either); the megabyte is the ROM-booted machine's outside the classes of each process. THIS IS THE MACHINE EVERY
    TIER 3 ROW FROM AN IDLE RUNS OVER on our shore (`aes_ctlmgr.our_machine`: the accessory machines' since the narrow
    door flip, the desk's own since the full flip)."""
    built = isr.blob_named(THE_SHIPPED_BLOB)
    ours = aes_boot.ours_of(built, door=aes_event.THE_DOOR)
    assert ours.image == aes_boot.ours_of(built).image and [part.what for part in ours.door] == [part.what for part in aes_event.THE_DOOR]
    assert [part.what for part in ours.door][:3] == [THE_VECTOR, A_PROGRAM, CRITICAL_ERRORS] and len(ours.door) == 8
    rom, booted = booted_as(QUIET_PAIR), aes_boot.Machine(aes_boot.booted(*capture_and_disk(QUIET_PAIR), ours=ours))
    door = booted.door
    assert door.vectors == {slot: (routine, built.entry(symbol)) for slot, (routine, symbol) in THE_DOOR_S_LONGWORDS.items()}
    assert all(booted.long(slot) == laid and rom.long(slot) == found for slot, (found, laid) in door.vectors.items())
    assert [taken.name for taken in door.programs] == [process.name for process in programs_of(booted)] and len(door.programs) == 2
    assert set(door.ran) == {part.what for part in aes_event.THE_DOOR} and all(rom_s == 0 for _ours, rom_s in door.ran.values())
    assert door.ran[THE_VECTOR][0] > 0 and door.ran[A_PROGRAM][0] > 0
    assert {what: door.ran[what] for what in NOT_ENTERED_IN_A_BOOT} == dict.fromkeys(NOT_ENTERED_IN_A_BOOT, (0, 0))
    assert set(door.ran) == {THE_VECTOR, A_PROGRAM} | NOT_ENTERED_IN_A_BOOT
    # (EVERY process is resumed in our text since band 6's binding: the desk calls our AES through our table and parks
    # through our dispatcher, a process of ours as an accessory is — `aes_ctlmgr.the_bound_desk_s_classes`.)
    assert {process.name: booted.resumed_in(process) for process in booted.waiting()} == {
        process.name: aes_boot.OURS for process in booted.waiting()}
    assert booted.takeover.stored_after == ()
    two_dispatchers = rom.idle != booted.idle
    result = aes_boot.compared(rom, booted, (aes_boot.LINE_F_MASK, aes_boot.TRAP_SAVE_FRAME) if two_dispatchers else ())
    left, _within = aes_ctlmgr.outside_the_bound_desk_s_classes(rom, booted, result.differing)
    assert left == [], f"behind the SHIPPED door the machine differs outside the classes at {left[:4]}"
    # ...and the two-part door's machine (the vector and the programs: every proof above) is this one but for `$404` —
    # AND THE DESK, since band 6's binding: behind the whole door it parks through OUR dispatcher, behind the two parts
    # (no table of ours under it) through the ROM's
    assert (booted.idle, behind_a_door(QUIET_PAIR, THE_SHIPPED_BLOB).idle) == (aes_boot.OURS, aes_boot.THE_ROM_S)
    assert [(each.name, each.stack) for each in door.programs] == [
        (each.name, each.stack) for each in behind_a_door(QUIET_PAIR, THE_SHIPPED_BLOB).door.programs]


# ---- THE ACCESSORY DEBTS, PINNED BEHIND THE DOOR (band 4's and wave 1's `## Not reconstructed`; the narrow door flip) ----------
BOTH_FIND_AND_WRITE = (FIND | WRITE, FIND | WRITE)
SIXTY_FOUR_KB = 0x10000


@every_blob
def test_an_accessory_above_64_kb_finds_and_writes_an_allocated_accessory_through_our_door(blob):
    """TWO DEBTS OF THE PROCESS LAYER, by a ROM run and OUR C behind the door — both accessories find `TESTACC2` and
    write to it: fpdnm'S ACCESSORY LOOP WITH A REAL PD (the name is the ALLOCATED accessory's: found past the three
    static PDs, in `$c6b2[]`, by a static caller and by an allocated one) and ap_find's PREMISE ABOVE 64 KB (the
    second caller's PD and UDA lie above it). Each accessory's own answers are the ROM-booted machine's (the id
    found is the allocated accessory's, the write went through, the target was woken by both), every process of
    ours stands in our text, the ROM's door ran no cycle, and the megabyte is the ROM's outside the classes."""
    built = isr.blob_named(blob)
    rom = aes_boot.accessory_machine(*BOTH_FIND_AND_WRITE)
    ours = aes_boot.accessory_machine(*BOTH_FIND_AND_WRITE, ours=built, door=aes_event.THE_DOOR)
    first, second = programs_of(rom)
    assert first.pd < SIXTY_FOUR_KB <= second.pd and second.pd in aes_event.processes_of(rom.ram)[aes.AES_PD_COUNT:]
    for program in (first, second):
        its, mine = rom.results(program), ours.results(ours.process(program.pd))
        assert its == mine and its["res_find"] == second.pid and its["res_write"] == 1, f"{program.name}: {its} / {mine}"
        assert ours.resumed_in(ours.process(program.pd)) == aes_boot.OURS
    assert rom.results(second)["res_wakes"] == len(BOTH_FIND_AND_WRITE), "the allocated accessory read both messages"
    assert all(the_rom_s == 0 for _ours, the_rom_s in ours.door.ran.values()) and ours.door.ran[THE_VECTOR][0] > 0
    two_dispatchers = rom.idle != ours.idle
    differing = aes_boot.compared(rom, ours, (aes_boot.LINE_F_MASK, aes_boot.TRAP_SAVE_FRAME) if two_dispatchers else ()).differing
    assert aes_ctlmgr.outside_the_bound_desk_s_classes(rom, ours, differing)[0] == []      # (band 6's binding: the desk's classes)


def test_a_door_boot_begun_inside_another_profiled_run_is_refused_by_name():
    """THE PROFILE IS ONE SWITCH (`aes_event.profile_held`; wave 3's review, A11): a door boot switches it on for its
    own who-ran and off again, so one begun while a measurement holds it is REFUSED BY NAME before it runs an
    instruction — and the same boot, with nobody holding it, is made. (A takeover with no door reads no profile, and
    is let be.)"""
    capture, disk = capture_and_disk(QUIET_PAIR)
    with aes_event.profile_held("a measurement of this test's"):
        with pytest.raises(AssertionError, match="A PROFILED RUN INSIDE ANOTHER: a door boot .* inside a measurement of this test's"):
            aes_boot.booted.derive(capture, disk, ours=the_door_of("the shipped blob"))
        aes_boot.booted.derive(capture, disk, ours=aes_boot.ours_of(isr.blob_named("the shipped blob")))
    assert not aes_event.PROFILE_HELD_BY
    assert aes_boot.booted.derive(capture, disk, ours=the_door_of("the shipped blob")).takeover.door.ran[THE_VECTOR][0] > 0


def _who_holds_the_profile_inside_the_run(monkeypatch):
    """`aes_boot._Run.to_an_idle` WATCHED, not replaced: the ledger as each run finds it where it begins."""
    held, to_an_idle = [], aes_boot._Run.to_an_idle

    def watched(run, *entered):
        held.append(tuple(aes_event.PROFILE_HELD_BY))
        return to_an_idle(run, *entered)
    monkeypatch.setattr(aes_boot._Run, "to_an_idle", watched)
    return held


def test_a_door_boot_holds_the_profile_for_its_own_run_and_a_takeover_with_no_door_does_not(monkeypatch):
    """...AND A DOOR BOOT IS IN THE LEDGER ITSELF (the fix pass of the narrow door flip, A-5: it ASKED and did not
    HOLD — a second door boot derived cold inside it would have switched the profile off under it, unrefused): held
    by its own name for the length of its run and let go after; a takeover with no door switches no profile on and
    holds nothing."""
    capture, disk = capture_and_disk(QUIET_PAIR)
    aes_boot._carry_into(disk)          # (D4 P5b: the carry's launch is a run of its own — derived before the boots watched)
    held = _who_holds_the_profile_inside_the_run(monkeypatch)
    aes_boot.booted.derive(capture, disk, ours=the_door_of("the shipped blob"))
    aes_boot.booted.derive(capture, disk, ours=aes_boot.ours_of(isr.blob_named("the shipped blob")))
    assert held == [(aes_boot.PROFILE_HELD_BY_A_DOOR_BOOT,), ()] and not aes_event.PROFILE_HELD_BY


def test_a_partial_door_is_refused_by_name():
    """RED (wave 3's review, C-F8): a door of THE VECTOR ALONE over a machine with accessories. Every accessory would
    be entered by the ROM's gotopgm while its traps arrive at our handler — and every other vet passes (who-ran is
    per declared part). Refused where the door is laid; over the desk's machine, which loads no program, the same
    door is whole."""
    built = isr.blob_named(THE_SHIPPED_BLOB)
    the_vector_alone = aes_boot.ours_of(built, door=(aes_event.GEM_TRAP_VECTOR,))
    with pytest.raises(aes_boot.Refused, match=r"A PARTIAL DOOR: the GEM trap's vector \(\$88\) is mapped and the first-entry frame of "
                                               r"\[b'TESTACC1', b'TESTACC2'\] still holds the ROM's gotopgm"):
        aes_boot.booted.derive(*capture_and_disk(QUIET_PAIR), ours=the_vector_alone)
    alone = aes_boot.Machine(aes_boot.booted.derive(*capture_and_disk(A_DESK), ours=the_vector_alone))
    assert alone.door.programs == () and alone.door.ran[THE_VECTOR][0] > 0


A_WAIT_S_CLASS = "its parameter, an address in its own stack"       # what every such class's name says (`aes_boot.PARKED_ADDRESS`)


def waits_on_their_own_stack(rom, ours):
    """THE TWO MACHINES' OWN WORD ON EACH PROGRAM'S WAITS, read here and not through `aes_boot._of_a_program`: for
    every wait (EVB) of a program the door took whose parameter names a place of that program's own stack ON BOTH
    MACHINES — a message wait's QPB, a local of the waiting routine — `{(the program's name, the EVB): (the ROM
    machine's longword there, ours)}`. WHETHER THE TWO ARE ONE ADDRESS IS A BLOB'S LAYOUT and nothing a test may pin
    (the door diet's review, B-F2: since that diet the build's frames above evnt_mesag's QPB happen to sum to the
    ROM's, and two bytes of frame anywhere above ap_rdwr undo it): what is held is that the comparison names a class
    for exactly the waits this reads at two addresses."""
    found = {}
    for program in ours.takeover.door.programs:
        lo, top = program.stack
        for evb in ours.process(program.pd).events:
            parameters = tuple(each.long(evb + aes.EVB_PARM) for each in (rom, ours))
            if all(lo <= parameter & aes.OS_BUS_ADDR_MASK < top for parameter in parameters):
                found[program.name.decode().strip(), evb] = parameters
    return found


def classes_of_the_waits(rom, ours):
    """The names of the classes `waits_on_their_own_stack`'s reading asks for: one for each wait whose buffer the two
    machines hold at TWO addresses, none where they hold it at one."""
    return {aes_boot.PARKED_ADDRESS.format(name, evb)
            for (name, evb), (rom_s, our) in waits_on_their_own_stack(rom, ours).items() if rom_s != our}


@every_door_machine
@every_blob
def test_a_door_machine_holds_the_driver_s_save_area_as_the_rom_s_boot_left_it(label, blob):
    """...AND BEHIND A DOOR: no driver save area named, the span equal (`_holds_the_driver_s_save_area_byte_for_byte`)."""
    _holds_the_driver_s_save_area_byte_for_byte(booted_as(label), behind_a_door(label, blob))


@every_door_machine
@every_blob
def test_a_door_machine_differs_from_the_rom_s_in_the_classes_of_each_process_alone(label, blob):
    """THE HEART, BEHIND A DOOR. Beside the machine the ROM booted, the whole megabyte differs ONLY in wave 2's classes
    — now PER PROCESS: the screen manager's and each program's saved context and stack — in the parameter of a wait
    that names a buffer on the waiter's own stack, in the dispatcher's stack, and in the blob's span; the vector and
    p_ldaddr are MAPPED and then equal. Every class is needed (the machines differ in each), and where both boots end
    in one dispatcher's idle THE CPU STANDS IN THE SAME REGISTERS."""
    rom, ours = booted_as(label), behind_a_door(label, blob)
    two_dispatchers = rom.idle != ours.idle
    result = aes_boot.compared(rom, ours, (aes_boot.LINE_F_MASK, aes_boot.TRAP_SAVE_FRAME) if two_dispatchers else ())
    assert result.differing == [], f"{label} on {blob} differs outside the classes at {[(hex(at), size) for at, size in result.differing]}"
    assert two_dispatchers or rom.registers == ours.registers
    names = [process.name.decode().strip() for process in programs_of(ours)]
    per_program = {each.format(name) for name in names for each in (aes_boot.PROGRAM_CONTEXT, aes_boot.PROGRAM_STACK)}
    waits = {name for name in result.within if A_WAIT_S_CLASS in name}
    assert set(result.within) - waits - {aes_boot.LINE_F_MASK, aes_boot.TRAP_SAVE_FRAME} == per_program | {
        aes_boot.DISPATCHER_STACK if two_dispatchers else aes_boot.DEAD_DISPATCHER_FRAMES, aes_boot.SAVED_CONTEXT,
        aes_boot.MANAGER_STACK, aes_boot.THE_BLOB}
    assert all(result.within.values()), f"a class the two machines do not differ in: {result.within}"
    # EACH ACCESSORY WAITS FOR A MESSAGE: ONE BUFFER ON ITS OWN STACK, on both machines (the premise, on every pair
    # and blob) — and a class exactly where the two builds' frames put that buffer at two addresses, read off the
    # two machines here (`waits_on_their_own_stack`): which pairs those are is a layout's and is pinned nowhere.
    assert sorted(name for name, _evb in waits_on_their_own_stack(rom, ours)) == sorted(names), f"{label} on {blob}"
    assert waits == classes_of_the_waits(rom, ours), f"{label} on {blob}: {sorted(waits)}"
    assert case.long_in(aes_boot.mapped_back(ours), addrs.VECTOR_TRAP_GEM) == rom.long(addrs.VECTOR_TRAP_GEM) == addrs.GEM_TRAP2


@every_blob
def test_the_comparison_behind_a_door_still_sees_a_byte_beside_every_class(blob):
    """NO CLASS OF A PROGRAM IS A BYTE WIDER THAN ITS SPAN (the quiet pair): one byte flipped just under and just over
    each is a difference named at that address — unless the neighbour is another class's own byte — and one flipped
    at either end inside is none; a flipped byte of the vector is a difference in that longword."""
    rom, ours = booted_as(QUIET_PAIR), behind_a_door(QUIET_PAIR, blob)
    classes, _beside = aes_boot.by_nature(rom, ours)
    inside_some = lambda at: any(lo <= at < hi for lo, hi in classes.values())      # noqa: E731
    # a saved context and a stack each, and a wait's class where the two machines' buffers are at two addresses (above)
    assert sum("TESTACC" in name for name in classes) == 2 * len(programs_of(ours)) + len(classes_of_the_waits(rom, ours))
    for name, (lo, hi) in classes.items():
        for at in (lo - 1, hi):
            if not inside_some(at):
                assert aes_boot.compared(rom, flipped(ours, at)).differing == [(at, 1)], f"unseen beside {name} [{lo:#x}, {hi:#x})"
        for at in (lo, hi - 1):
            assert aes_boot.compared(rom, flipped(ours, at)).differing == []
    for at in range(addrs.VECTOR_TRAP_GEM, addrs.VECTOR_TRAP_GEM + LONG_BYTES):
        seen = aes_boot.compared(rom, flipped(ours, at)).differing
        assert seen and all(addrs.VECTOR_TRAP_GEM <= start and start + size <= addrs.VECTOR_TRAP_GEM + LONG_BYTES for start, size in seen)


NO_ADDRESS_OF_A_STACK = 0x1234      # what a wait holds that is no buffer's address (a timer's count): in no program's stack


@pytest.mark.parametrize("label", [QUIET_PAIR, SIX_WAY_PAIR])
def test_a_wait_s_parameter_is_a_class_only_where_both_machines_hold_an_address_of_the_waiter_s_stack(label):
    """`_of_a_program`'s third class, AT ITS THREE EDGES, on whichever of the two the pair's own machines stand and
    the other two STAGED IN THE ROM MACHINE'S COPY (a longword of the comparison's input rewritten by this test — the
    harness's edge, labelled: no machine state): the EVB's parameter is a class where BOTH machines hold an address
    inside the program's own stack there AND THE TWO DIFFER; where the ROM's machine holds anything else (a timer's
    count) the two differ in that longword and the comparison says so; and where both hold THE SAME address there is
    no class — the longword is compared as every other byte is. Which edge a pair's machines stand on by
    themselves is a blob's layout (the door diet's review, B-F2) and is asked of nothing here."""
    rom, ours = booted_as(label), behind_a_door(label, THE_SHIPPED_BLOB)
    first = ours.takeover.door.programs[0]
    name, (lo, top) = first.name.decode().strip(), first.stack
    (evb, (_rom_s, our)), = [(evb, pair) for (whose, evb), pair in waits_on_their_own_stack(rom, ours).items() if whose == name]
    slot, end = evb + aes.EVB_PARM, evb + aes.EVB_PARM + LONG_BYTES
    its_class = aes_boot.PARKED_ADDRESS.format(name, evb)

    def with_the_rom_s_holding(parameter):
        staged = bytearray(rom.ram)
        staged[slot:end] = struct.pack(">I", parameter)
        return aes_boot.Machine(rom.boot._replace(ram=bytes(staged)))

    def differing_there(staged):
        return [at for at, _size in aes_boot.compared(staged, ours).differing if slot <= at < end]

    another = our - WORD_BYTES          # the nearest other place a 68000's stack can hold a buffer at
    assert lo <= another & aes.OS_BUS_ADDR_MASK < top and not lo <= NO_ADDRESS_OF_A_STACK < top, "the premise of the three edges"
    at_another, at_the_same, elsewhere = (with_the_rom_s_holding(each) for each in (another, our, NO_ADDRESS_OF_A_STACK))
    assert aes_boot.by_nature(at_another, ours)[0][its_class] == (slot, end) and not differing_there(at_another)
    assert its_class not in aes_boot.by_nature(at_the_same, ours)[0] and not differing_there(at_the_same)
    assert its_class not in aes_boot.by_nature(elsewhere, ours)[0] and differing_there(elsewhere)


def made_behind_a_door(label, blob, patch, door=None, **patched):
    """The door boot of `label` on `blob` MADE (never served), `aes_boot`'s `patched` attributes in force."""
    for name, value in patched.items():
        patch.setattr(aes_boot, name, value)
    ours = the_door_of(blob)
    return aes_boot.booted.derive(*capture_and_disk(label), ours=ours if door is None else ours._replace(door=door))


@every_blob
def test_a_program_whose_frame_is_not_walked_runs_the_rom_s_gotopgm_and_the_boot_is_refused(blob, monkeypatch):
    """RED, real boots (§7.4: a program's first-entry frame is per process, and an allocated PD's address the
    layout's). The walk replaced by A STATIC TUPLE — the spare static PD's frame alone, as a registry of fixed slots
    would hold — leaves the ALLOCATED accessory's frame unmapped: the ROM's gotopgm enters it, and the boot is refused
    by the cycles the ROM's text ran. And with nothing walked at all, the same."""
    walked = aes_event.first_entry_frames
    for fewer in (lambda memory: tuple((pd, slot) for pd, slot in walked(memory) if pd < aes.AES_PD_TABLE + aes.AES_PD_COUNT * aes.PD_BYTES),
                  lambda memory: ()):
        monkeypatch.setitem(aes_event.SLOTS_WALKED_FROM_THE_MACHINE, A_PROGRAM, fewer)
        with pytest.raises(aes_boot.Refused, match=r"THE ROM'S OWN CODE RAN BEHIND A DOOR CALLED OURS: \d+ cycles in "
                                                   rf"\[{addrs.AES_ROM_GOTOPGM:#x}, .* a loaded program's first-entry frame was mapped"):
            made_behind_a_door(QUIET_PAIR, blob, monkeypatch)


@every_blob
def test_a_vector_left_the_rom_s_is_refused_where_the_boot_ends(blob, monkeypatch):
    """RED, a real boot: every mapping applied BUT THE VECTOR'S — the accessories are entered through our gotopgm and
    trap into the ROM's handler, its aes_entry, its marshal: ROM code end to end behind a door called ours. Refused
    by name where the boot ends: the vector holds the ROM's own handler."""
    def all_but_the_vector(memory, slots, mapping):
        return MAPPED(memory, [slot for slot in slots if slot != addrs.VECTOR_TRAP_GEM], mapping)
    with pytest.raises(aes_boot.Refused, match=r"THE DOOR IS NO LONGER OURS where the boot ends: the GEM trap's vector \(\$88\) "
                                               rf"holds {addrs.GEM_TRAP2:#x} — THE ROM'S OWN HANDLER, PUT BACK"):
        made_behind_a_door(QUIET_PAIR, blob, monkeypatch, _mapped=all_but_the_vector)


def test_the_rom_s_trap_text_running_after_the_lay_is_refused_by_its_cycles(monkeypatch):
    """RED, a real boot, the who-ran itself: the door's vector is ours and still holds ours where the boot ends, but
    what stands there RELAYS TO THE ROM'S HANDLER (`jmp $fe3ea6` appended and named as the handler: a labelled forgery
    of a build whose door is a shim) — every vet of a slot passes, and the boot is refused by the cycles the ROM's
    own text ran. A count of stops at our entry would have called this ours."""
    ours = the_door_of("the shipped blob")
    relay = ours.base + len(ours.image)
    shim = ours._replace(image=ours.image + JUMP_ABSOLUTE + struct.pack(">I", addrs.GEM_TRAP2), end=relay + len(JUMP_ABSOLUTE) + LONG_BYTES,
                         door=(aes_boot.DoorPart(THE_VECTOR, ((addrs.GEM_TRAP2, relay),)), ours.door[1]))
    with pytest.raises(aes_boot.Refused, match=rf"THE ROM'S OWN CODE RAN BEHIND A DOOR CALLED OURS: \d+ cycles in \[{addrs.GEM_TRAP2:#x}, "):
        aes_boot.booted.derive(*capture_and_disk(QUIET_PAIR), ours=shim)


def test_a_door_is_taken_at_the_boot_s_first_rte_and_nowhere_else():
    """RED (§0.3 of the design): at wave 2's stop — the screen manager's own first entry — both accessories have
    been entered by the ROM's gotopgm and stand parked inside the ROM's aes_entry; a door handed a takeover laid
    there, or from the start, is refused before the boot runs."""
    ours = the_door_of("the shipped blob")
    for laid in (aes_boot.AT_THE_SCREEN_MANAGER_S_ENTRY, aes_boot.FROM_THE_START):
        with pytest.raises(aes_boot.Refused, match="a door is taken at the boot's first switchto `rte` and nowhere else"):
            aes_boot.booted.derive(*capture_and_disk(QUIET_PAIR), ours=ours, laid=laid)
    # ...and what the ROM's own boot holds at that later stop: each accessory's stack names the ROM's exit and aes_entry
    stopped = at_the_rom_s_ctlmgr(QUIET_PAIR)
    for process in programs_of(aes_boot.Machine(stopped)):
        parked = case.long_in(stopped.ram, process.uda + aes.UDA_SUPER_SP) & BUS
        held = {case.long_in(stopped.ram, at) & BUS for at in range(parked, process.uda + aes_boot.ACCESSORY_UDA_BYTES, WORD_BYTES)}
        assert addrs.GEM_TRAP2_AES_BACK in held, f"{process.name}: parked inside the ROM's trap before the screen manager first runs"


@every_blob
def test_a_vector_the_rom_has_not_installed_is_refused_at_the_stop(blob):
    """RED, `_door_mapped` on its inputs: a machine whose `$88` holds something else than the ROM's handler at the
    stop (a boot stopped before install_trap2, a vector the ROM gave back) has nothing of the registry's to map
    there, and the takeover is refused by name — it never lays our handler over a value it does not know."""
    booted = behind_a_door(A_DESK, blob)
    taking = aes_boot._TakingOver(booted.image(), the_door_of(blob), aes_boot.AT_THE_FIRST_ENTRY)
    taking._memory[addrs.VECTOR_TRAP_GEM:addrs.VECTOR_TRAP_GEM + LONG_BYTES] = struct.pack(">I", addrs.AES_ROM_HCTL_BUTTON)
    with pytest.raises(aes_boot.Refused, match=rf"the GEM trap's vector \(\$88\) holds {addrs.AES_ROM_HCTL_BUTTON:#x} at the stop, not the ROM's"):
        taking._door_mapped()


@every_blob
def test_a_door_the_rom_took_back_is_refused_by_name_and_never_silently_lost(blob):
    """THE ROM PUTS ITS OWN HANDLERS BACK (retake, `$fe3c84`, at every sh_tographic; restore_trap2; giveerr): a door
    machine that holds the ROM's handler in `$88` again — here the longword as retake stores it, laid into a real door
    machine's megabyte: a labelled forgery of that store — is refused where its continuation ends, by name; with any
    OTHER value there, refused too, without the remark; and the machine as it is, continued by nothing, passes."""
    booted = behind_a_door(QUIET_PAIR, blob)
    assert booted.continued().door == booted.door
    assert struct.unpack_from(">HI", BASE_IMAGE, addrs.AES_ROM_RETAKE) == (MOVE_L_IMMEDIATE_TO_ABSOLUTE, addrs.GEM_TRAP2), (
        "retake's first instruction stores the ROM's handler by value")
    for held, said in ((addrs.GEM_TRAP2, " — THE ROM'S OWN HANDLER, PUT BACK"), (addrs.AES_ROM_HCTL_BUTTON, ", not the blob's")):
        ram = bytearray(booted.ram)
        ram[addrs.VECTOR_TRAP_GEM:addrs.VECTOR_TRAP_GEM + LONG_BYTES] = struct.pack(">I", held)
        with pytest.raises(aes_boot.Refused, match=rf"THE DOOR IS NO LONGER OURS .*: the GEM trap's vector \(\$88\) holds {held:#x}{said}"):
            aes_boot.vet_the_door_stands(ram, booted.ours, "as it stands")
    # ...and A REAL CONTINUATION of the machine as retake leaves it: it runs — the idle's own poll traps into the ROM's
    # handler — reaches its idle, and is refused there by name.
    retaken = bytearray(booted.ram)
    retaken[addrs.VECTOR_TRAP_GEM:addrs.VECTOR_TRAP_GEM + LONG_BYTES] = struct.pack(">I", addrs.GEM_TRAP2)
    with pytest.raises(aes_boot.Refused, match=r"THE DOOR IS NO LONGER OURS where the continuation ends: .* THE ROM'S OWN HANDLER, PUT BACK"):
        aes_boot.Machine(booted.boot._replace(ram=bytes(retaken))).continued()


def taking_as_made(booted):
    """The takeover of the real door machine `booted` STANDING WHERE ITS BOOT ENDED, for a RED on `made`'s inputs: its
    memory, what it took, and the profile's tallies as that boot read them (`ran`: none of the ROM's)."""
    memory = booted.image()
    taking = aes_boot._TakingOver(memory, booted.ours, aes_boot.AT_THE_FIRST_ENTRY)
    taking.taken, taking.entered, taking._mark = booted.takeover, True, 0
    taking._stored_in_the_span = lambda since, until=None: []
    taking._tallied_at_the_lay = {part.what: (0, 0) for part in booted.ours.door}
    taking._tallies_of = lambda part: booted.door.ran[part.what]
    return taking, memory


@every_blob
def test_what_a_door_is_held_to_where_the_boot_ends_each_refused_by_name(blob):
    """`_TakingOver._door_made`, on a real door machine's own megabyte: as it stands it is passed, its `ran` the
    boot's. RED, one thing wrong each: a program whose first-entry frame was mapped and which our gotopgm never
    entered; a program parked in the ROM's text; the vector mapped and our handler never run; cycles in the ROM's
    text of a part. (No boot here makes the first three: held on their inputs.)"""
    booted = behind_a_door(QUIET_PAIR, blob)
    taking, memory = taking_as_made(booted)
    assert taking.made(memory, True) == booted.takeover
    first = booted.door.programs[0]
    gotopgm = dict(booted.ours.door[1].mapping)[addrs.AES_ROM_GOTOPGM]
    taking._programs_to_enter = {gotopgm: [first.pd]}
    with pytest.raises(aes_boot.Refused, match=r"reached its idle and \[b'TESTACC1'\] was never entered through our gotopgm"):
        taking.made(memory, True)
    assert taking.made(memory, False).door == booted.door, "a boot stopped at `until` may stand before a program's entry"
    taking, memory = taking_as_made(booted)
    parked = booted.long(booted.process(first.pd).uda + aes.UDA_SUPER_SP) & BUS
    memory[parked + aes_boot.FRAME_PC:parked + aes_boot.FRAME_BYTES] = struct.pack(">I", addrs.AES_ROM_DSPTCH)
    with pytest.raises(aes_boot.Refused, match=rf"b'TESTACC1' stands parked at {addrs.AES_ROM_DSPTCH:#x}, in the ROM's text: behind a door"):
        taking.made(memory, True)
    ran_behind = "THE ROM'S OWN CODE RAN BEHIND A DOOR CALLED OURS"
    for what, tallies, said in ((THE_VECTOR, (0, 0), "our `trap #2` handler never ran"),
                                (THE_VECTOR, (8, 4), rf"{ran_behind}: 4 cycles in \[0xfe3ea6, 0xfe3f3e\), \[0xfe65aa, 0xfe65c4\)"),
                                (A_PROGRAM, (40, 12), rf"{ran_behind}: 12 cycles in \[0xfe38b0, 0xfe38d4\)")):
        taking, memory = taking_as_made(booted)
        taking._tallies_of = lambda part, what=what, tallies=tallies: tallies if part.what == what else booted.door.ran[part.what]
        with pytest.raises(aes_boot.Refused, match=said):
            taking.made(memory, True)


@every_blob
def test_our_gotopgm_must_be_entered_for_a_program_the_door_mapped_on_its_stack_s_top(blob):
    """`_TakingOver._program_entered`, on its inputs: the stop at our gotopgm is the `rte`'s landing for THE PROCESS
    RUNNING — one whose frame the door mapped, on the top of its own stack, ONCE; for any other process, a second
    time, or at another stack pointer it is refused by name. When the last is entered the stop is disarmed."""
    booted = behind_a_door(QUIET_PAIR, blob)
    gotopgm = dict(booted.ours.door[1].mapping)[addrs.AES_ROM_GOTOPGM]
    first, second = booted.door.programs

    def standing(running):
        memory = booted.image()
        memory[aes.AES_RLR:aes.AES_RLR + LONG_BYTES] = struct.pack(">I", running)
        taking = aes_boot._TakingOver(memory, booted.ours, aes_boot.AT_THE_FIRST_ENTRY)
        taking.taken, taking.armed = booted.takeover, frozenset({gotopgm})
        taking._programs_to_enter = {gotopgm: [first.pd, second.pd]}
        return taking
    taking = standing(second.pd)
    taking.stopped(gotopgm, second.stack[1], 0)
    assert taking._programs_to_enter == {gotopgm: [first.pd]} and taking.armed == {gotopgm}
    with pytest.raises(aes_boot.Refused, match="whose first-entry frame the door did not map — or mapped, and it is entered twice"):
        taking.stopped(gotopgm, second.stack[1], 0)
    taking._memory[aes.AES_RLR:aes.AES_RLR + LONG_BYTES] = struct.pack(">I", first.pd)
    taking.stopped(gotopgm, first.stack[1], 0)
    assert taking.armed == frozenset()
    for sp in (first.stack[1] - aes_boot.FRAME_BYTES, first.stack[1] + WORD_BYTES, second.stack[1]):
        with pytest.raises(aes_boot.Refused, match=rf"is entered at SP {sp:#x}, not on the top of the stack of b'TESTACC1'"):
            standing(first.pd).stopped(gotopgm, sp, 0)
    with pytest.raises(aes_boot.Refused, match=r"entered for the process at .* \(b'SCRENMGR'\), whose first-entry frame the door did not map"):
        standing(aes.SCREEN_MANAGER_PD).stopped(gotopgm, first.stack[1], 0)


@every_blob
def test_the_critical_error_vector_is_mapped_at_the_stop_and_held_where_the_boot_ends(blob):
    """`$404`, THE DOOR'S OTHER VECTOR (`aes_event.CRITICAL_ERROR_VECTOR`), by a real boot: at the takeover's stop the
    ROM's takeerr HAS RUN — the vector holds the ROM's crit_err there, on the desk's boot and the accessories' — so it
    is mapped as `$88` is, held where the boot ends, mapped back in a comparison, and refused by name once it holds
    the ROM's again (giveerr, retake). THE ENTRY IT IS GIVEN HERE IS A LABELLED STAND-IN — the blob's trap
    handler: no critical error happens in a boot, so nothing enters it THROUGH `$404` and the ROM's crit_err runs
    zero cycles (the build's own crit_err in that slot is the narrow door's third part: the shipped door's boot,
    above); a blob that links none is refused (`test_a_door_s_entries_are_found_by_symbol_...`)."""
    critical, stand_in = aes_event.CRITICAL_ERROR_VECTOR, the_door_of(blob).door[0].mapping[0][1]
    ours = the_door_of(blob)._replace(door=(*the_door_of(blob).door, aes_boot.DoorPart(critical.what, ((addrs.AES_ROM_CRIT_ERR, stand_in),))))
    for label in (A_DESK, QUIET_PAIR):
        assert at_the_first_rte(label).ram[aes_event.ETV_CRITIC:aes_event.ETV_CRITIC + LONG_BYTES] == struct.pack(
            ">I", addrs.AES_ROM_CRIT_ERR), "takeerr ran before the dispatcher's first pass"
        booted = aes_boot.Machine(aes_boot.booted(*capture_and_disk(label), ours=ours))
        assert booted.door.vectors[aes_event.ETV_CRITIC] == (addrs.AES_ROM_CRIT_ERR, stand_in)
        assert booted.long(aes_event.ETV_CRITIC) == stand_in and booted.door.ran[critical.what][1] == 0
        assert aes_boot.compared(booted_as(label), booted).differing == []
        ram = bytearray(booted.ram)
        ram[aes_event.ETV_CRITIC:aes_event.ETV_CRITIC + LONG_BYTES] = struct.pack(">I", addrs.AES_ROM_CRIT_ERR)
        with pytest.raises(aes_boot.Refused, match=rf"THE DOOR IS NO LONGER OURS as it stands: the critical-error vector \(\$404\) "
                                                   rf"holds {addrs.AES_ROM_CRIT_ERR:#x} — THE ROM'S OWN HANDLER, PUT BACK"):
            aes_boot.vet_the_door_stands(ram, ours, "as it stands")


DOOR_CHAINS = [(A_DESK, MENU), (QUIET_PAIR, MENU), (WITH_WINDOWS, MENU), (WITH_WINDOWS, CLOSER)]


@functools.cache
def continued_behind_a_door(label, blob, chain):
    machines = [behind_a_door(label, blob)]
    for received in receptions_of(chain):
        machines.append(machines[-1].continued(*received))
    return tuple(machines)


@pytest.mark.parametrize("label, chain", DOOR_CHAINS)
@every_blob
def test_woken_behind_a_door_every_process_does_as_the_rom_s(label, chain, blob):
    """A DOOR MACHINE CONTINUED — the desk's menu worked, an accessory's window closed: the accessory woken by the
    message, which it answers with no call of its own (`test/acc/testacc.S` closes nothing: it waits again — its
    `evnt_mesag` is what goes THROUGH OUR DOOR; the window is closed by no test). At every idle the screen manager made the
    same handler calls with the same point as the ROM's, the whole megabyte is the ROM-booted machine's but the
    classes of each process, the door still stands (`continued` refuses it otherwise), and each accessory's own
    record of what the AES answered it is the ROM's."""
    rom_s, taken = continued_through(label, None, chain), continued_behind_a_door(label, blob, chain)
    for step, (rom, ours) in enumerate(zip(rom_s[1:], taken[1:])):
        assert rom.observed == ours.observed, f"idle {step}: the ROM's ctlmgr called {rom.observed}, ours {ours.observed}"
        two_dispatchers = rom.idle != ours.idle
        result = aes_boot.compared(rom, ours, (aes_boot.LINE_F_MASK, aes_boot.TRAP_SAVE_FRAME) if two_dispatchers else ())
        assert result.differing == [], f"idle {step} of {chain}: differs at {[(hex(at), size) for at, size in result.differing]}"
        assert two_dispatchers or rom.registers == ours.registers
        for process in programs_of(ours):
            assert ours.results(process) == rom.results(rom.process(process.pd)), f"idle {step}: {process.name}"
        assert ours.long(addrs.VECTOR_TRAP_GEM) == the_door_of(blob).door[0].mapping[0][1]


# ---- EVERY ARRIVAL AT A STOP IS A STOP (§7.3: `_Run` counted two arrivals with no stop between as one) ---------------------------
MOVE_L_IMMEDIATE_TO_ABSOLUTE = 0x23fc   # move.l #<long>,<xxx>.l
MOVE_L_IMMEDIATE_TO_D0 = 0x203c         # move.l #<long>,d0
CMPI_W_D0_CYCLES = 8                    # the ROM handler's first instruction, `cmpi.w #0,d0`: what one arrival tallies there


def arrivals_at_the_rom_s_handler(stepped_off=None):
    """The desk's boot (the ROM's own), every arrival at the ROM's `trap #2` handler OBSERVED as a stop of the run —
    and the same run's cycle profile at that instruction: `(stops, arrivals by the profile)`."""
    capture, disk = capture_and_disk(A_DESK)
    memory = bytearray(BASE_IMAGE)
    memory[:RAM_BYTES] = capture.ram
    model = aes_boot.ThroughTheModel(memory, disk, aes_boot._carry_into(disk))
    run = aes_boot._Run(memory, model.floppy, aes_boot.BOOT_INSNS,
                        observing={addrs.GEM_TRAP2: ("trap #2", lambda _memory, _sp: None)}, seeds=model.seeds)
    if stepped_off is not None:
        run._stepped_off = stepped_off
    emu.prof_reset()
    emu.prof_enable(True)
    try:
        model.arm()
        run.to_an_idle(capture.registers, aes_boot.io_seed_of(capture))
        tallied = emu.prof_cycles(addrs.GEM_TRAP2, addrs.GEM_TRAP2 + WORD_BYTES)
    finally:
        emu.prof_enable(False)
        emu.fdc_disarm()
        aes_boot._CPU.m68k_set_irq(aes_boot.NO_INTERRUPT)
        emu.bench_abort()
    return len(run.observed), tallied // CMPI_W_D0_CYCLES


def test_every_arrival_at_a_stop_is_a_stop():
    """The stops a run counts ARE its arrivals: the desk's boot arrives at the ROM's `trap #2` handler as many times as
    the cycle profile says that instruction ran — hundreds — and the run stops there each time. RED, the same run
    leaving a stop as it did until wave 3 (the PC left disarmed to the next stop): far fewer stops than arrivals."""
    stops, arrivals = arrivals_at_the_rom_s_handler()
    assert stops == arrivals > 300

    def disarmed_to_the_next_stop(stops_armed):
        emu.bench_door_arm(stops_armed - {aes_boot._register("pc")})
    fewer, the_same_arrivals = arrivals_at_the_rom_s_handler(disarmed_to_the_next_stop)
    assert the_same_arrivals == arrivals and fewer < arrivals // 2


def executions_of_the_idle_s_poll(run, model, registers, io):
    """`run` taken to its idle under the cycle profile, the floppy through the FDC model `model`: the cycles tallied
    at the instruction the ROM's idle poll COMES BACK TO (`IDLE_POLLED`: run once per poll made, and a plain
    instruction — the poll's own is a Line-F word, whose exception the profile does not tally evenly)."""
    emu.prof_reset()
    emu.prof_enable(True)
    try:
        model.arm()
        run.to_an_idle(registers, io)
        return emu.prof_cycles(aes_boot.IDLE_POLLED, aes_boot.IDLE_POLLED + WORD_BYTES)
    finally:
        emu.prof_enable(False)
        emu.fdc_disarm()
        aes_boot._CPU.m68k_set_irq(aes_boot.NO_INTERRUPT)
        emu.bench_abort()


def test_a_run_entered_at_a_stop_does_not_count_its_entry():
    """A MACHINE CONTINUED IS ENTERED AT ITS IDLE'S POLL, A STOP — and its `polls` are its ARRIVALS there, the entry
    not among them. Held to the cycle profile, independent of the run's own counting: what one execution of the
    poll's instruction tallies is read off the desk's BOOT (entered elsewhere: it executes the poll at every arrival
    but the last, where the run ends BEFORE it), and the continued run executes it exactly as often as it arrives
    (the entry's execution for the last arrival's, which is not run). RED until the first resumed segment was
    understood (it runs no instruction: the entry was stopped at again and counted — every continued machine's
    `polls` one too many), and what HEAD's run counted is the number held here."""
    capture, disk = capture_and_disk(A_DESK)
    memory = bytearray(BASE_IMAGE)
    memory[:RAM_BYTES] = capture.ram
    model = aes_boot.ThroughTheModel(memory, disk, aes_boot._carry_into(disk))
    booting = aes_boot._Run(memory, model.floppy, aes_boot.BOOT_INSNS, seeds=model.seeds)
    tallied = executions_of_the_idle_s_poll(booting, model, capture.registers, aes_boot.io_seed_of(capture))
    per_execution, odd = divmod(tallied, booting.polls - 1)
    assert per_execution and not odd and booting.polls == booted_as(A_DESK).boot.polls
    boot = booted_as(A_DESK).boot
    assert boot.registers["pc"] == aes_boot.IDLE_LOOP, "the premise: a machine at the ROM's idle stands AT the poll"
    memory = bytearray(BASE_IMAGE)
    memory[:RAM_BYTES] = boot.ram
    aes_boot._Receiving(memory, boot.registers["sr"]).all_of(ONTO_THE_VIEW_TITLE)
    model = aes_boot.continued_through_the_model(memory, boot)
    continuing = aes_boot._Run(memory, model.floppy, aes_boot.CONTINUED_INSNS, seeds=model.seeds)
    executed, odd = divmod(executions_of_the_idle_s_poll(continuing, model, boot.registers, aes_boot._io_seed(boot.io)),
                           per_execution)
    assert not odd and continuing.polls == executed >= 2
    assert booted_as(A_DESK).continued(*ONTO_THE_VIEW_TITLE).boot.polls == continuing.polls


# ---- THE GEM TRAP'S HANDLER IS PER SHORE (§7.1: a watch keyed on the ROM's handler goes blind behind a door) ---------------------
A_LINE, A_MODE_NOT_CACHED, A_COLOUR_NOT_CACHED = 0, 3, 5      # gsx_attr's frame: a mode and a colour its cache has not
GSX_ATTR_S_VDI_CALLS = [32, 17]         # ...so it asks the VDI both: vswr_mode, vsl_color


def gsx_attr_over(machine):
    """The ROM's gsx_attr over `machine` (a booted machine's megabyte), a line colour its cache does not hold: pokes."""
    return aes.staged("AES_ROM_GSX_ATTR", (A_LINE, A_MODE_NOT_CACHED, A_COLOUR_NOT_CACHED), machine.pokes)


@every_blob
def test_a_watch_keyed_on_its_own_machine_s_handler_sees_the_trap_behind_a_door(blob):
    """A REAL RUN OVER A REAL DOOR MACHINE: the ROM's gsx_attr makes its VDI calls (the writing mode, the line's
    colour). Over the machine the ROM booted each `trap #2` arrives at the ROM's handler; over the door machine at the
    door's — and the watch keyed on THE MACHINE'S OWN `$88` (`aes_event.gem_trap_on`) sees the same traps on both: the
    same opcodes, at the same depth, the same bytes used under each (the door's handler is the ROM's instructions).
    RED: keyed on the ROM's handler, the watch over the door machine sees NO TRAP AT ALL — the blind watcher of §7.1."""
    import aes_stack
    rom, ours = booted_as(QUIET_PAIR), behind_a_door(QUIET_PAIR, blob)
    assert aes_event.gem_trap_on(rom.image()) == aes_event.VDI_TRAP != aes_event.gem_trap_on(ours.image())
    seen = [aes_stack._watched_from_its_frame(gsx_attr_over(each), addrs.AES_ROM_GSX_ATTR, None, aes_stack.THE_ROM_S)
            for each in (rom, ours)]
    assert seen[0] == seen[1] and [trap.opcode for trap in seen[0]] == GSX_ATTR_S_VDI_CALLS
    # (until wave 3's review this run was MADE, and answered `()`: no trap seen, nothing refused — C-F2, case 3b)
    with pytest.raises(AssertionError, match=rf"A WATCH GONE BLIND: the watch of {addrs.AES_ROM_GSX_ATTR:#x}'s exceptions is armed at the "
                                             rf"exception handler {aes_event.VDI_TRAP:#x}, and no exception vector of its machine holds it"):
        aes_stack._watched_from_its_frame(gsx_attr_over(ours), addrs.AES_ROM_GSX_ATTR, None, aes_stack.THE_ROM_S,
                                          handler=aes_event.VDI_TRAP)


@every_blob
def test_every_watch_of_a_run_over_a_door_machine_stops_at_the_door_s_handler(blob):
    """THE OTHER WATCHERS, each over the same real door machine and each held to what it sees over the ROM's:
      * `aes_stack._arrivals_from_its_frame` (arrivals counted by the VDI call they are made under: a place is armed
        again at each `trap #2`) — the BIOS's door reached once under each of gsx_attr's two calls;
      * `aes_switch.the_rom_s_loop_run` (the dispatcher's loop from the idle: the traps its keyboard polls take) —
        the same VDI opcodes, the same depths;
      * `aes_fslib.VdiCalls` (the selector's VDI ledger): keyed on the door's handler it keeps the call the machine
        stands at; left keyed on the ROM's over that machine it is refused blind at its first stop."""
    import aes_fslib
    import aes_stack
    rom, ours = booted_as(QUIET_PAIR), behind_a_door(QUIET_PAIR, blob)
    door_s = aes_event.gem_trap_on(ours.image())
    counted = [aes_stack._arrivals_from_its_frame(gsx_attr_over(each), addrs.AES_ROM_GSX_ATTR, None, aes_stack.THE_ROM_S,
                                                  frozenset({addrs.GEM_TRAP2_VDI_DOOR})) for each in (rom, ours)]
    assert counted[0] == counted[1] == tuple((opcode, addrs.GEM_TRAP2_VDI_DOOR, 1) for opcode in sorted(GSX_ATTR_S_VDI_CALLS))
    loops = [aes_switch.the_rom_s_loop_run(each.pokes) for each in (rom, ours)]
    assert loops[0].opcodes == loops[1].opcodes and len(loops[0].opcodes) >= 3 and loops[0].traps == loops[1].traps
    memory, sp = make_image(gsx_attr_over(ours)), emu.STACK_TOP
    keyed = aes_fslib.VdiCalls(trap=door_s)
    assert door_s in keyed.first and aes_event.VDI_TRAP not in keyed.first
    keyed.stopped(door_s, sp, memory)
    assert len(keyed.made) == 1
    with pytest.raises(AssertionError, match="A WATCH GONE BLIND"):
        aes_fslib.VdiCalls().stopped(aes_event.ENTRIES[0], sp, memory)
    # THE TWO THAT ARE NO DOOR WATCH, handed the ROM's handler over the door machine: each refused where it is armed
    with pytest.raises(AssertionError, match=r"A WATCH GONE BLIND: the count of 0x[0-9a-f]+'s arrivals is armed at"):
        aes_stack._arrivals_from_its_frame(gsx_attr_over(ours), addrs.AES_ROM_GSX_ATTR, None, aes_stack.THE_ROM_S,
                                           frozenset({addrs.GEM_TRAP2_VDI_DOOR}), trap=aes_event.VDI_TRAP)
    with pytest.raises(AssertionError, match=r"A WATCH GONE BLIND: the watch of the loop at 0x[0-9a-f]+ is armed at"):
        aes_switch._loop_run(make_image(ours.pokes), addrs.AES_ROM_DISP_LOOP, addrs.AES_ROM_DISP_SWITCHTO, addrs.AES_ROM_CHKKBD,
                             trap=aes_event.VDI_TRAP)
    with pytest.raises(AssertionError, match="A WATCH GONE BLIND: a watch at the ROM's entries is armed at"):
        aes_event.run_watched(make_image(gsx_attr_over(ours)), addrs.AES_ROM_GSX_ATTR,
                              aes_event.EntryStops({aes_event.VDI_TRAP}, lambda pc, sp, memory: None))


def test_tier_3_keys_each_shore_s_marks_on_the_handler_its_own_machine_holds(monkeypatch):
    """`tier3.the_rom_s_gem_trap` / `our_gem_trap`: the ROM's run of a row reaches the handler the row's machine holds
    in `$88`; ours reaches that longword AS THE REGISTRY MAPS IT AT A RUN'S ENTRY — THE BLOB'S OWN `aes_rom_trap2`
    SINCE THE FULL FLIP (band 5 wave 4: `aes_event.GEM_TRAP_VECTOR` is an entry mapping; until it both shores' marks
    were keyed on the ROM's one handler), so a slice whose end is named by the GEM trap is marked at TWO PCs, one a
    shore. And over any registry handed it (here: one mapped where a run ends only, one at its entry too) the
    function reads the entry mapping alone."""
    tier3 = harness.bench_tier3()
    the_name = aes_event.trap_taken(aes_event.VDI_TRAP, 0).pc
    row = next(row for row in tier3.ROWS if row.slice and the_name in {getattr(end, "pc", None) for end in row.slice})
    blob = isr.blob()
    assert tier3.the_rom_s_gem_trap(row) == aes_event.VDI_TRAP and tier3.our_gem_trap(row, blob) == blob.entry(tier3.OUR_GEM_TRAP)
    assert tier3._our_marks(row, blob, ()).traps == {blob.entry(tier3.OUR_GEM_TRAP)} and tier3._the_rom_s_marks(row).traps == {aes_event.VDI_TRAP}
    door_s = blob.base + 0x40
    # (...the one mapped only where a run ENDS comes first: applied at the entry too, it would take the ROM's name away)
    mapped = (tier3.Relocation("mapped where a run ends only", (addrs.VECTOR_TRAP_GEM,), {aes_event.VDI_TRAP: 0}, False),
              tier3.Relocation("the GEM trap's vector", (addrs.VECTOR_TRAP_GEM,), {aes_event.VDI_TRAP: door_s}, True))
    monkeypatch.setattr(tier3, "code_relocations", lambda elf, symbol: mapped)
    assert tier3.our_gem_trap(row, blob) == door_s and tier3.the_rom_s_gem_trap(row) == aes_event.VDI_TRAP
    assert tier3._our_marks(row, blob, ()).traps == {door_s} and tier3._the_rom_s_marks(row).traps == {aes_event.VDI_TRAP}


@every_blob
def test_a_marked_run_over_a_door_machine_is_keyed_on_its_handler_or_refused_blind(blob):
    """...AND A SLICE'S END NAMED BY THE GEM TRAP (`trap_taken(VDI_TRAP, n)`): the ROM's gsx_attr over the door machine,
    marked at the name — `rom_timeline` keys its marks on the run's own machine, and its arrivals are `At(VDI_TRAP,
    n)`, as over the ROM's machine. RED: the same watch with its marks left keyed on the ROM's handler is REFUSED BY
    NAME at its first stop — never run blind to its end."""
    rom, ours = booted_as(QUIET_PAIR), behind_a_door(QUIET_PAIR, blob)
    arguments = (A_LINE, A_MODE_NOT_CACHED, A_COLOUR_NOT_CACHED)
    timelines = [aes_event.rom_timeline("AES_ROM_GSX_ATTR", arguments, each.pokes, {}, (aes_event.VDI_TRAP,)) for each in (rom, ours)]
    for timeline in timelines:
        assert [arrival.at for arrival in timeline] == [
            *(aes_event.trap_taken(aes_event.VDI_TRAP, nth) for nth in range(len(GSX_ATTR_S_VDI_CALLS))), aes_event.RETURN]
    # A REAL RUN, NOT A HAND-CALLED STOP (wave 3's review, C-F2, case 3a): gsx_attr reaches no door entry, so the GEM
    # trap is this watch's ONLY stop — blind, it would never stop at all, and a vet made at a stop never ran: the run
    # returned with no arrival. It is refused WHERE THE WATCH IS ARMED over the machine, before its first instruction.
    memory = make_image(gsx_attr_over(ours))
    timeline = aes_event.Timeline((aes_event.VDI_TRAP,))
    watch = aes_event.DoorStops(aes_event.ENTRIES, aes_event.ROM_RETURNS).marked_with(timeline)
    with pytest.raises(AssertionError, match=rf"A WATCH GONE BLIND: .* keyed on {aes_event.VDI_TRAP:#x}, and its machine holds "
                                             rf"{aes_event.gem_trap_on(memory):#x} in `\$88`"):
        aes_event.run_watched(memory, addrs.AES_ROM_GSX_ATTR, watch)
    assert timeline.arrivals == [] and memory == make_image(gsx_attr_over(ours)), "refused before one instruction ran"
    # ...the same watch keyed on the machine's own handler runs, and stops at each trap
    keyed = aes_event.Timeline((aes_event.VDI_TRAP,)).on(aes_event.gem_trap_on(memory))
    assert aes_event.run_watched(memory, addrs.AES_ROM_GSX_ATTR, aes_event.DoorStops(aes_event.ENTRIES, aes_event.ROM_RETURNS).marked_with(keyed))
    assert len(keyed.arrivals) == len(GSX_ATTR_S_VDI_CALLS)
    # ...and at a stop still (a run that moved the vector under its marks)
    with pytest.raises(AssertionError, match="A WATCH GONE BLIND"):
        watch.stopped(aes_event.ENTRIES[0], emu.STACK_TOP, make_image(gsx_attr_over(ours)))


def test_marks_keyed_on_a_handler_stop_there_and_keep_the_name():
    """`KeyedOnTheGemTrap`, on its own inputs: marks named at the GEM trap and keyed on another handler are armed AT
    THAT HANDLER and at no other PC, an arrival there is counted under THE NAME (`At(VDI_TRAP, n)`: one slice end for
    both shores), a GEMDOS mark beside it is untouched — and marks named at no GEM trap are never blind."""
    door_s, name = 0x5d430, aes_event.VDI_TRAP
    timeline = aes_event.Timeline((name, aes_event.GEMDOS_TRAP)).on(door_s)
    assert timeline.traps == {door_s, aes_event.GEMDOS_TRAP} and aes_event.Timeline((name,)).traps == {name}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(aes_event, "run_cost", lambda: {"insns": 0, "cycles": 0})
        timeline.arrived(door_s, 0, None)
        timeline.arrived(aes_event.GEMDOS_TRAP, 0, None)
        timeline.arrived(door_s, 0, None)
    assert [arrival.at for arrival in timeline.arrivals] == [aes_event.At(name, 0), aes_event.At(aes_event.GEMDOS_TRAP, 0), aes_event.At(name, 1)]
    end = aes_event.trap_taken(name, 1)
    marks = aes_event.Marks(aes_event.Slice(aes_event.ENTRY, end), lambda: {"insns": 1, "cycles": 4}).on(door_s)
    assert marks.traps == {door_s}
    for _arrival in range(2):
        marks.arrived(door_s, 0, b"")
    assert marks.at(end, "the run").calls == 0
    elsewhere = bytearray(make_image({addrs.VECTOR_TRAP_GEM: struct.pack(">I", door_s)}))
    marks.vet_not_blind(elsewhere)
    aes_event.Timeline((aes_event.GEMDOS_TRAP,)).vet_not_blind(elsewhere)
    with pytest.raises(AssertionError, match="A WATCH GONE BLIND"):
        aes_event.Timeline((name,)).vet_not_blind(elsewhere)


# Where a stop is keyed on the ROM's handler BY NAME — `aes_event.VDI_TRAP` spelt in a module — is counted, file by
# file: a new site is a new watcher that may go blind behind a door, and this reddens until it is read and listed.
# (`VDI_TRAP` as a slice's NAME, a default a caller overrides with its machine's own, and this file's REDs.)
SITES_NAMING_THE_ROM_S_HANDLER = {
    "aes_event.py": 12,                 # its definition; `KeyedOnTheGemTrap` (the name, per shore); `trap_taken`'s note;
                                        # `EntryStops.armed_over` (the ROM's handler watched as an entry: vetted, twice named)
    "aes_fslib.py": 4,                  # `VdiCalls`: the default of `trap`, the name its timeline is marked at
    "aes_stack.py": 2,                  # `_ExceptionsOn` / `_ArrivalsAt`: defaults their callers override (`gem_trap_on`)
    "aes_switch.py": 1,                 # `_LoopStops`: the default `_loop_run` overrides
    "test_aes_boot.py": None,           # this file: the REDs above
    "test_aes_event.py": 4, "test_aes_fmdo.py": 4, "test_aes_fs_input_rows.py": 2}      # slices' NAMES, over snapshot machines


def test_every_site_that_names_the_rom_s_trap_handler_is_listed():
    counted = {}
    recreate = Path(__file__).resolve().parents[1]
    for path in sorted((recreate / "test").glob("*.py")) + sorted((recreate / "bench").glob("*.py")):
        count = len(re.findall(r"\bVDI_TRAP\b", path.read_text()))
        if count and SITES_NAMING_THE_ROM_S_HANDLER.get(path.name, 0) is not None:
            counted[path.name] = count
    listed = {name: count for name, count in SITES_NAMING_THE_ROM_S_HANDLER.items() if count}
    assert counted == listed, "a site naming the ROM's `trap #2` handler moved: read it (does its watch key on ITS machine's `$88`?)"


# ---- THE REGISTRY: an entry declared beside the tuple Tier 3 reads is NAMED, with its owner, until it is mapped -------------
def _relocations_declared():
    return {name: value for name, value in vars(aes_event).items() if isinstance(value, aes_event.RelocatedCode)}


def _held_at(pokes, at):
    """The longword a row's machine holds at `at`: its pokes over the snapshot."""
    held = bytearray(BASE_IMAGE[at:at + LONG_BYTES])
    for start, data in pokes.items():
        for offset in range(max(at, start), min(at + LONG_BYTES, start + len(data))):
            held[offset - at] = data[offset - start]
    return case.long_in(held, 0)


def rows_on_a_door_machine(rows):
    """The Tier 3 rows whose machine is BEHIND A DOOR OF OURS: one of the door's vectors or slots (`$88`, `$404`, the
    desk's trampoline slot) holds an address INSIDE A BLOB'S SPAN — the bench blob's or the shipped one's, the
    shipped one's (the ROM's handler, the BIOS's, nothing, or a value a case staged elsewhere is none). A door always
    maps `$88` (a door of the programs alone is refused where its boot ends)."""
    slots = [slot for declared in THE_DOOR_S for slot in aes_event.THE_MACHINE_S_VECTORS.get(declared.what, declared.slots)]
    spans = [(ours.base, ours.end) for ours in (aes_boot.ours_of(isr.blob_named(name)) for name in isr.BLOBS)]

    def behind_a_door_of_ours(pokes):       # (a row's pokes are read ONCE: a row may make its machine where it is asked)
        held = [_held_at(pokes, slot) & BUS for slot in slots]
        return any(lo <= each < hi for each in held for lo, hi in spans)
    return [row for row in rows if isinstance(row.pokes, dict) and behind_a_door_of_ours(row.pokes)]


def test_every_relocation_declared_is_mapped_at_tier_3_or_named_not_yet_with_its_owner():
    """NOTHING IS DECLARED BESIDE THE REGISTRY SILENTLY. Every `RelocatedCode` of `aes_event` is in the tuple Tier 3
    reads (`CODE_RELOCATIONS`) or NAMED in `DECLARED_NOT_YET_MAPPED_AT_TIER3` with its reason and the slice that owes
    its mapping site — never both, never neither."""
    declared, not_yet = _relocations_declared(), aes_event.DECLARED_NOT_YET_MAPPED_AT_TIER3
    assert aes_event.SCREEN_MANAGER_ENTRY in declared.values() and len(declared) >= 4
    for name, relocation in declared.items():
        mapped, named = relocation in aes_event.CODE_RELOCATIONS, relocation.what in not_yet
        assert mapped != named, f"aes_event.{name} ({relocation.what}): in the tuple Tier 3 reads: {mapped}; named not yet mapped: {named}"
    assert set(not_yet) <= {relocation.what for relocation in declared.values()}, "a name of the list that no relocation has"
    assert all(reason and owner for reason, owner in not_yet.values())


def _pending_of_the_narrow_door():
    return {declared.what for declared in aes_event.THE_DOOR} & set(aes_event.DECLARED_NOT_YET_MAPPED_AT_TIER3)


def vet_no_row_behind_a_door_while_it_is_pending(rows):
    """THE RULE: no Tier 3 row may run behind a door while a declaration of THE DOOR is pending — refused by the
    first such row's name."""
    pending, behind = _pending_of_the_narrow_door(), rows_on_a_door_machine(rows)
    assert not (behind and pending), (
        f"{len(behind)} Tier 3 row(s) run behind a door (the first: {behind[0].function} / {behind[0].case}) while "
        f"{sorted(pending)} is still not mapped at Tier 3: add it to CODE_RELOCATIONS with its site in `tier3.code_relocations`")


def test_no_tier_3_row_runs_on_a_door_machine_while_a_door_declaration_is_not_yet_mapped():
    """...AND NO TIER 3 ROW MAY RUN BEHIND A DOOR WHILE ONE OF THE DOOR'S DECLARATIONS IS PENDING — read off the
    row registry itself (`tier3.ROWS`: a row whose machine holds a blob's address in a door slot): that row's two shores
    differ in the slot by nature, and only the registry maps it. NONE IS PENDING (the trap door's three since band 5
    wave 3's slice F; the rest of THE DOOR since wave 4's slice B, which activated gem_entry's three — the glue's was
    never pending) — the rule stands for the next declaration, and its teeth are the test below. (A row made from a
    door machine at run time — `aes_ctlmgr.our_machine`: every row from an idle — is `WHO_ASKS_FOR_A_DOOR`'s to see.)"""
    rows = harness.bench_tier3().ROWS
    assert len(rows) > 1000, "the registry read is Tier 3's whole table"
    assert not _pending_of_the_narrow_door(), "THE DOOR is mapped, every part"
    vet_no_row_behind_a_door_while_it_is_pending(rows)


@every_blob
def test_a_row_on_a_door_machine_is_told_from_the_rom_s_by_what_its_vectors_hold(blob, monkeypatch):
    """...and the reading has teeth: a row over the snapshot, over the ROM's own boot, over a TAKEOVER machine with
    no door (its `$88` is the ROM's) and over a machine a case staged another handler in is none; one over a door
    machine's megabyte is, and so is a bare delta that lays a blob's address in the critical-error vector — found by
    the slot, whatever its name. A CRAFTED REGISTRY WITH A ROW BEHIND A DOOR IS LET THROUGH BY THE RULE ABOVE AS THE
    REGISTRY STANDS (the door is mapped) AND REDDENS IT THE MOMENT ONE PART OF THE DOOR IS PENDING AGAIN — each of the
    seven, put back in turn."""
    row = namedtuple("Row", "function case pokes")
    door, ours = behind_a_door(QUIET_PAIR, blob), aes_boot.ours_of(isr.blob_named(blob))
    in_the_blob = struct.pack(">I", ours.entry)
    rows = [row("a", "the snapshot", {}), row("b", "the ROM's boot", booted_as(QUIET_PAIR).pokes),
            row("c", "a takeover, no door", booted_as(QUIET_PAIR, blob).pokes), row("d", "a door machine", door.pokes),
            row("e", "the BIOS's handler staged", {addrs.VECTOR_TRAP_GEM: struct.pack(">I", addrs.GEM_TRAP2_VDI_DOOR)}),
            row("f", "a blob's address in $404", {aes_event.ETV_CRITIC: in_the_blob})]
    behind = rows_on_a_door_machine(rows)
    assert [each.case for each in behind] == ["a door machine", "a blob's address in $404"]
    vet_no_row_behind_a_door_while_it_is_pending(rows)
    for part in aes_event.THE_DOOR:
        monkeypatch.setitem(aes_event.DECLARED_NOT_YET_MAPPED_AT_TIER3, part.what, ("put back by this test", "nobody"))
        with pytest.raises(AssertionError, match=r"2 Tier 3 row\(s\) run behind a door \(the first: d / a door machine\)"):
            vet_no_row_behind_a_door_while_it_is_pending(rows)
        monkeypatch.delitem(aes_event.DECLARED_NOT_YET_MAPPED_AT_TIER3, part.what)


# ---- THE SEVEN-ACCESSORY MACHINE (band 5 wave 3): one more `.ACC` than the loader takes ---------------------------------------------
SEVEN = aes_boot.SEVEN_ACCESSORY_NAMES
LOADER_TAKES = aes_boot.ACCESSORY_SLOTS                 # six: `$c6b2[]`'s longwords
SIX_WAY_FIVE = (MULTI,) * 5 + (QUIET, QUIET)            # five accessories in a six-way wait: 30 + 1 + the desk's 3 + the manager's 3 of 40
SIX_WAY_ALL = (MULTI,) * len(SEVEN)                     # ...and all six loaded ones: 36 + 3 + 3 = 42 of 40


@functools.cache
def seven(*modes):
    return aes_boot.seven_accessory_machine(*modes)


def test_the_seven_accessory_disk_is_the_one_its_capture_booted_with():
    """The third capture stands at the shell's entry as the other two, and the driver's record there is the SEVEN
    disk's: seven `.ACC` files in the root, each the accessory's own bytes where `file_at` puts it — one disk to the
    machine whatever the seven modes (the boot sector, both FATs, the root)."""
    capture, quiet = aes_boot.seven_accessory_preinit(), aes_boot.seven_accessory_disk_of(*(QUIET,) * len(SEVEN))
    assert capture.registers["pc"] == aes_boot.GEM_ENTRY and not capture.registers["sr"] & preinit_snapshot.SR_SUPERVISOR
    memory = bytearray(BASE_IMAGE)
    memory[:RAM_BYTES] = capture.ram
    aes_boot.Floppy(memory, quiet)                      # ...or refused: the record holds this disk's BPB and serial
    with pytest.raises(aes_boot.Refused, match="is not the one the driver logged in"):
        aes_boot.Floppy(memory, aes_boot.accessory_disk_of(QUIET, QUIET))
    busy = aes_boot.seven_accessory_disk_of(*SIX_WAY_ALL)
    file = aes_boot.accessory().file
    first_file = accessory_disk.file_at(0)
    assert quiet[:first_file] == busy[:first_file] and quiet != busy
    for index in range(len(SEVEN)):
        at = accessory_disk.file_at(index, len(file))
        word = at + accessory_disk.mode_word_at(aes_boot.accessory())
        assert quiet[at:at + len(file)] == file and accessory_disk.MODE.unpack_from(busy, word) == (MULTI,)
    assert preinit_snapshot.seven_accessory_path().name == "preinit_acc7.bin" != preinit_snapshot.accessory_path().name


def test_the_loader_takes_six_accessories_of_seven():
    """THE ROM'S OWN BOOT OF SEVEN: six are loaded and started — TESTACC1 in the spare static PD, TESTACC2..6 in FIVE
    ALLOCATED ones (`$c682` = 5, `$c6b2[]`'s five longwords) — each answered its own id, each waiting for a message;
    the SEVENTH file is never opened (no process bears its name) and no slot of `$c6b2[]` is past the count. The EVB
    supply is the 15 gem_main links and 5 per allocated accessory: every one free or on a process's list."""
    booted = seven()
    allocated, static = booted.allocated_accessories(), booted.static_processes()
    assert booted.idle == aes_boot.THE_ROM_S and booted.word(aes.AES_ACCESSORY_COUNT) == len(allocated) == LOADER_TAKES - 1
    loaded = [static[-1], *allocated]
    assert [process.name.decode().strip() for process in loaded] == list(SEVEN[:LOADER_TAKES])
    assert [process.pid for process in loaded] == list(range(2, 2 + LOADER_TAKES)), "ids in the loader's order"
    assert SEVEN[-1].encode().ljust(aes.PD_NAME_BYTES) not in {process.name for process in booted.waiting()}
    assert len(booted.waiting()) == 2 + LOADER_TAKES and all(process.waiting for process in loaded)
    for process in loaded:
        assert booted.results(process)["res_id"] == process.pid and len(process.events) == 1
    supplied = rom_word(aes_boot.GEM_MAIN_EVB_COUNT_AT + WORD_BYTES) + len(allocated) * rom_word(aes_boot.ACCESSORY_EVB_COUNT_AT + WORD_BYTES)
    on_lists = sum(len(process.events) for process in (*static[:2], *loaded))
    assert supplied == 40 and len(booted.free_events()) + on_lists == supplied
    blocks = [process.pd for process in allocated]
    assert blocks == sorted(blocks) and len(set(blocks)) == len(blocks)


def test_five_six_way_waits_leave_three_evbs_and_six_ask_more_than_the_machine_has():
    """THE EVB SUPPLY RUN OUT, by the ROM's own boot (a ROM behaviour, reproduced and NAMED — never fixed). Five of the
    six in a six-way wait: 30 + 1 + the desk's and the screen manager's 3 each = 37 of 40, three left free, every
    process waiting. ALL SIX: 42 asked of 40 — get_evb answers 0 for the empty list and the wait is built AT ADDRESS
    0: the boot zeroes `$0..$7`, which on the machine is a write under the ROM's shadow, a BUS ERROR. The model takes
    none there, so that machine is REFUSED BY NAME: no ST reaches its idle."""
    five = seven(*SIX_WAY_FIVE)
    assert len(five.free_events()) == 40 - 5 * SIX_WAYS - 1 - 2 * 3 == 3
    assert [len(process.events) for process in (five.static_processes()[-1], *five.allocated_accessories())] == [SIX_WAYS] * 5 + [1]
    assert five.ram[:aes_boot.ROM_SHADOW_BYTES] == aes_boot.seven_accessory_preinit().ram[:aes_boot.ROM_SHADOW_BYTES]
    with pytest.raises(aes_boot.Refused, match=r"THE BOOT STORED AT \$0\.\.\$7 \(they held 602e010200fc0030, they hold 0{16}\): "
                                               r"on the machine that is a BUS ERROR"):
        aes_boot.booted.derive(aes_boot.seven_accessory_preinit(), aes_boot.seven_accessory_disk_of(*SIX_WAY_ALL))


def test_a_store_under_the_rom_s_shadow_is_refused_by_the_ledger_and_by_the_bytes():
    """`_vet_nothing_stored_under_the_rom_s_shadow`, on its inputs: a ledger that names an address below 8 (a store
    that changed nothing), bytes there that changed (a store the saturated ledger no longer names), and neither."""
    before = bytes(aes_boot.preinit().ram[:aes_boot.ROM_SHADOW_BYTES])
    aes_boot._vet_nothing_stored_under_the_rom_s_shadow(before, bytearray(before), {aes_boot.ROM_SHADOW_BYTES: 0}, "THE RUN")
    for memory, writes in ((bytearray(before), {aes_boot.ROM_SHADOW_BYTES - 1: 0}), (bytearray(before[:-1] + b"\xa5"), {})):
        with pytest.raises(aes_boot.Refused, match=r"THE RUN STORED AT \$0\.\.\$7"):
            aes_boot._vet_nothing_stored_under_the_rom_s_shadow(before, memory, writes, "THE RUN")


@every_blob
def test_a_seven_accessory_boot_saturates_the_write_ledger_and_no_takeover_is_made_of_it(blob):
    """THE STANDING LIMIT OF THE SEVEN-ACCESSORY MACHINE, pinned as the refusal it is: six `Pexec(3)`s each clear the
    largest free block, and the run's stores pass the kit's write ledger (`emu.MAX_WRITES`) before the first process
    is entered — so what a takeover boot stores over the blob after the lay cannot be known, and the takeover (and a
    door) is REFUSED BY NAME. The ROM-booted machine itself is whole (its megabyte is the run's; its `stored` is
    flagged truncated), and so is any arrival of it (`booted(until=)`). What would lift it is the kit's: a ledger
    that can be marked or reset where the blob is laid."""
    assert seven().boot.writes_truncated and not booted_as(QUIET_PAIR).boot.writes_truncated
    capture, disk = aes_boot.seven_accessory_preinit(), aes_boot.seven_accessory_disk_of(*(QUIET,) * len(SEVEN))
    for ours in (aes_boot.ours_of(isr.blob_named(blob)), the_door_of(blob)):
        with pytest.raises(aes_boot.Refused, match="the boot's write ledger saturated: what it stored over the blob's span is not known"):
            aes_boot.booted.derive(capture, disk, ours=ours)


# ---- THE ACCESSORY FILE PAST ONE CLUSTER (ruling W3-R9): the disk's own arithmetic -----------------------------------------------
@pytest.mark.parametrize("extra", (0, st_build.CLUSTER_BYTES - 1, st_build.CLUSTER_BYTES, 3 * st_build.CLUSTER_BYTES + 5))
def test_an_accessory_file_of_any_length_lies_in_one_run_and_its_mode_is_patched_there(extra):
    """`accessory_disk.disk_of` WITH A FILE PAST ONE CLUSTER (a labelled lengthening of the built accessory: bytes
    appended after its relocation table, which no loader reads — the disk's arithmetic is what is held, no machine is
    booted from it: that needs a capture of its own). Each file lies WHOLE where `file_at` puts it — consecutive
    clusters, the next file after the last — its mode longword patched at the file's own offset (THE FAT IS NOT READ
    HERE: that each chain runs through exactly those clusters is the disk builder's own, held by no test); and the disk
    is one disk whatever the modes: every byte before the first
    file's cluster (the boot sector and its serial, both FATs, the root) is the same."""
    built = aes_boot.accessory()
    longer = built._replace(file=built.file + bytes(range(256)) * (extra // 256) + bytes(extra % 256))
    names, modes = accessory_disk.SEVEN_NAMES[:3], (MULTI, QUIET, FIND | WRITE)
    quiet, patched = (accessory_disk.disk_of(longer, each, names) for each in ((QUIET,) * len(names), modes))
    clusters = accessory_disk.clusters_of(len(longer.file))
    assert clusters == -(-len(longer.file) // st_build.CLUSTER_BYTES) >= 1 + extra // st_build.CLUSTER_BYTES
    first = accessory_disk.file_at(0, len(longer.file))
    assert first == accessory_disk.file_at(0) and quiet[:first] == patched[:first]
    assert accessory_disk.serial_of(quiet) == accessory_disk.serial_of(patched)
    for index, mode in enumerate(modes):
        at = accessory_disk.file_at(index, len(longer.file))
        assert at == first + index * clusters * st_build.CLUSTER_BYTES
        word = at + accessory_disk.mode_word_at(longer)
        assert quiet[at:at + len(longer.file)] == longer.file
        assert accessory_disk.MODE.unpack_from(patched, word) == (mode,) and accessory_disk.MODE.unpack_from(quiet, word) == (QUIET,)
        assert patched[at:word] == quiet[at:word] and patched[word + accessory_disk.MODE.size:at + len(longer.file)] == longer.file[
            accessory_disk.mode_word_at(longer) + accessory_disk.MODE.size:]
    assert quiet[first + len(names) * clusters * st_build.CLUSTER_BYTES:] == bytes(len(quiet) - first - len(names) * clusters * st_build.CLUSTER_BYTES)


# ---- THE DOOR'S DECLARATIONS (band 5 wave 3): held to the ROM and to the machines; the narrow door's three MAPPED ----------
RTE_WORD, RTS_WORD, LINE_F_RETURN_WORD = 0x4e73, 0x4e75, 0xf001
LEA_ABSOLUTE_LONG_TO_A0 = 0x41f9
# Where the ROM hands each routine BY VALUE — `(the instruction, its opcode)`: the longword after the opcode word is
# the declaration's ROM address — and the last word of the text each stands for (`aes_event.ROM_TEXT_OF`).
THE_DOOR_BY_VALUE = {
    aes_event.GEM_TRAP_VECTOR.what: ((0xfe3c78, MOVE_L_IMMEDIATE_TO_ABSOLUTE), (addrs.AES_ROM_RETAKE, MOVE_L_IMMEDIATE_TO_ABSOLUTE)),
    aes_event.PROGRAM_ENTRY.what: ((0xfe437c, aes_event.PUSH_L_IMMEDIATE),),
    aes_event.CRITICAL_ERROR_VECTOR.what: ((0xfe3c8e, MOVE_L_IMMEDIATE_TO_D0), (0xfe3cb6, MOVE_L_IMMEDIATE_TO_D0)),
    aes_event.USERBLK_TRAMPOLINE_SLOT.what: ((0xfd9f9e, LEA_ABSOLUTE_LONG_TO_A0),)}
THE_DOOR_S_LAST_WORDS = {
    aes_event.GEM_TRAP_VECTOR.what: (RTE_WORD, LINE_F_RETURN_WORD), aes_event.PROGRAM_ENTRY.what: (RTE_WORD,),
    aes_event.CRITICAL_ERROR_VECTOR.what: (RTS_WORD,), aes_event.USERBLK_TRAMPOLINE_SLOT.what: (RTS_WORD,)}
THE_DOOR_S = (aes_event.GEM_TRAP_VECTOR, aes_event.PROGRAM_ENTRY, aes_event.CRITICAL_ERROR_VECTOR, aes_event.USERBLK_TRAMPOLINE_SLOT)


@pytest.mark.parametrize("declared", THE_DOOR_S, ids=lambda declared: declared.what)
def test_each_declaration_of_the_door_is_the_rom_s_own_by_value_store(declared):
    """THE DECLARATIONS, HELD TO THE ROM: each one's ROM routine is the longword the ROM's own instructions carry by
    value where they store it (install_trap2 and retake; sndcli's push for pstart; takeerr and retake; gem_entry's
    `lea`), ONE routine each; the text it stands for begins there, is a span of the AES's own ROM text, and ends on
    the word its last instruction is (`rte`, `rts`, aes_entry's dead Line-F return)."""
    (rom, symbol), = declared.symbols.items()
    for at, opcode in THE_DOOR_BY_VALUE[declared.what]:
        assert struct.unpack_from(">HI", BASE_IMAGE, at) == (opcode, rom), f"{declared.what}: the ROM's instruction at {at:#x}"
    spans = aes_event.ROM_TEXT_OF[declared.what]
    assert spans[0][0] == rom and symbol.startswith("aes_rom_")
    for (lo, hi), last in zip(spans, THE_DOOR_S_LAST_WORDS[declared.what], strict=True):
        assert aes.AES_TEXT[0] <= lo < hi <= aes.AES_TEXT[1] and rom_word(hi - WORD_BYTES) == last
    # ALL FOUR ARE MAPPED WHERE A RUN ENDS — AND TWO AT A RUN'S ENTRY TOO: THE GEM TRAP'S VECTOR, SINCE THE FULL FLIP
    # (band 5 wave 4, slice F; ruling W3-R1's other half: every run of ours is entered behind the build's own `trap #2`
    # handler) — AND THE DESK'S TRAMPOLINE SINCE band 6 W3a stage 3 (the text view's rows draw through the arrival's
    # USERBLKs). The other two hold what the machine came with until a run of ours stores them. EACH IS A PART OF THE
    # DOOR a takeover maps — the desk's trampoline too, since that flip.
    assert declared in aes_event.CODE_RELOCATIONS and declared.at_entry == (
        declared in (aes_event.GEM_TRAP_VECTOR, aes_event.USERBLK_TRAMPOLINE_SLOT))
    assert declared.what not in aes_event.DECLARED_NOT_YET_MAPPED_AT_TIER3
    assert declared in aes_event.THE_DOOR and (declared in aes_event.THE_TRAP_DOOR) != (declared is aes_event.USERBLK_TRAMPOLINE_SLOT)


def test_each_part_of_the_door_is_proved_a_mapping_by_registered_rows_whose_own_run_stores_it():
    """A MAPPING NOBODY WOULD MISS IS NOT A MAPPING (`aes_event.MAPPING_PROVED_BY`): EVERY PART OF THE DOOR names the
    entries whose OWN RUN stores its code address — install_trap2 and retake for `$88`, retake and takeerr for `$404`,
    sndcli for a program's first-entry frame; and gem_main's stretches (the build's own start-up on the our-boot
    machine: its gem_entry's three `lea`s, its gsx_tick, its gsx_init's gsx_setmb) for justretf's slot, the tick glue,
    the desk's trampoline and the two glues — and each of those has priced rows in Tier 3's table. (That un-mapping
    the part reddens them is each battery's own RED: `test_aes_gemdosif_transcription.py`, `test_aes_loader.py`,
    `test_aes_ourboot.py`.)"""
    rows = harness.bench_tier3().ROWS
    door = {part.what for part in aes_event.THE_DOOR}
    assert set(aes_event.MAPPING_PROVED_BY) == door and len(door) == 8
    for what, symbols in aes_event.MAPPING_PROVED_BY.items():
        for symbol in symbols:
            assert [row for row in rows if row.symbol == symbol], f"{what}: `{symbol}` has no row whose run stores it"
    # WHERE A TAKEOVER FINDS EACH PART: a longword of the machine's own, slots walked from it, or both (the desk's
    # trampoline: `$8c32`, and the USERBLKs the desk copies it into) — never neither (`aes_boot.door_slots` refuses).
    walked, own = set(aes_event.SLOTS_WALKED_FROM_THE_MACHINE), set(aes_event.THE_MACHINE_S_VECTORS)
    assert walked == {aes_event.PROGRAM_ENTRY.what, aes_event.USERBLK_TRAMPOLINE_SLOT.what} and walked | own == door
    assert walked & own == {aes_event.USERBLK_TRAMPOLINE_SLOT.what}
    for part in aes_event.THE_DOOR:     # ...and each longword of the machine's own is one of the declaration's slots
        assert set(aes_event.THE_MACHINE_S_VECTORS.get(part.what, ())) <= set(part.slots), part.what
    assert not aes_event.DECLARED_NOT_YET_MAPPED_AT_TIER3


@every_boot
def test_the_slots_walked_are_the_machine_s_own_processes(label):
    """`aes_event.processes_of` / `first_entry_frames`, held to a booted machine read another way (`Machine`'s own
    walk): the three static PDs then the allocated accessories', and for every process that WAITS the slot walked is
    the PC it is resumed by (`parked_pc`) — never the ROM's gotopgm on a machine at its idle: every program has run."""
    booted = machine(label)
    pds = [process.pd for process in (*booted.static_processes(), *booted.allocated_accessories())]
    assert list(aes_event.processes_of(booted.ram)) == pds
    walked = dict(aes_event.first_entry_frames(booted.ram))
    for process in booted.waiting():
        assert booted.long(walked[process.pd]) & BUS == aes_boot.parked_pc(booted.ram, process.pd) != addrs.AES_ROM_GOTOPGM
    assert aes_event.SLOTS_WALKED_FROM_THE_MACHINE == {aes_event.PROGRAM_ENTRY.what: aes_event.first_entry_frames,
                                                       aes_event.USERBLK_TRAMPOLINE_SLOT.what: aes_event.userblk_slots}
    assert aes_event.PROGRAM_ENTRY.slots == (), "its slots are walked: a static tuple would miss an allocated accessory's"


# WHO ASKS FOR A MACHINE BEHIND A DOOR, read off the sources — A LIST, held exactly (a module that begins to ask reds
# here until it is read): the takeover's own module and battery; `aes_ctlmgr.py`, whose `our_machine` is what every
# Tier 3 row from an idle runs over on our shore (the accessory machines' since the narrow door flip, the desk's own
# since the full flip); the stack reading's MEASURED RUN of the trap path (ruling W3-R8's gate).
DOOR_ASKED_BY = re.compile(r"(?:ours_of|desk_machine|accessory_machine|inf_machine)\([^)\n]*\bdoor=")
# ...and, since band 5 wave 4, `test_aes_boot_w4.py`: it asks for door machines to hold THE SCAN over them (at an idle
# behind THE DOOR, no longword holding by value the ROM's copy of a routine the registry declares) and their
# continuations — no row runs over them.
WHO_ASKS_FOR_A_DOOR = {"aes_boot.py", "test_aes_boot.py", "aes_ctlmgr.py", "aes_stack.py", "test_aes_boot_w4.py"}


def test_who_asks_for_a_door_machine_is_a_list():
    """A Tier 3 row's two shores are told apart by the registry alone, so who puts a door machine under a row is
    held: the modules of `test/` and `bench/` that ask for one are exactly these — and none may while a part of the
    door is pending (none is)."""
    recreate = Path(__file__).resolve().parents[1]
    asking = {path.name for path in (*(recreate / "test").glob("*.py"), *(recreate / "bench").glob("*.py"))
              if DOOR_ASKED_BY.search(path.read_text())}
    assert asking == WHO_ASKS_FOR_A_DOOR, f"who asks for a door machine moved: {sorted(asking ^ WHO_ASKS_FOR_A_DOOR)}"
    assert not _pending_of_the_narrow_door()


@every_blob
def test_a_machine_restaged_carries_its_blob_as_the_staging_left_it(blob):
    """`restaged`: a megabyte with a byte of the blob's text changed, handed as the machine's bare RAM, is refused when
    continued (the blob is not the blob's); handed through `restaged` — the staging LABELLED, the `Ours` it carries
    given the bytes — it is continued, the changed byte still there, and a store over it after that is refused as any
    is. On the ROM's machine it is the megabyte replaced and nothing else."""
    booted = booted_as(A_DESK, blob)
    memory, at = booted.image(), booted.ours.base + len(booted.ours.image) - 1
    memory[at] ^= 0xff
    with pytest.raises(aes_boot.Refused, match="holding other bytes than the blob's"):
        aes_boot.Machine(booted.boot._replace(ram=bytes(memory[:RAM_BYTES]))).continued()
    staged = aes_boot.restaged(booted, memory)
    assert staged.ours.image[-1] == memory[at] != booted.ours.image[-1] and staged.ours._replace(image=b"") == booted.ours._replace(image=b"")
    again = staged.continued(*ONTO_THE_VIEW_TITLE)
    assert again.ram[at] == memory[at] and again.observed == booted.continued(*ONTO_THE_VIEW_TITLE).observed
    changed = bytearray(again.ram)
    changed[at] ^= 0xff
    with pytest.raises(aes_boot.Refused, match="holding other bytes than the blob's"):
        aes_boot.Machine(again.boot._replace(ram=bytes(changed))).continued()
    rom = booted_as(A_DESK)
    assert aes_boot.restaged(rom, memory).ram == bytes(memory[:RAM_BYTES]) and aes_boot.restaged(rom, memory).takeover is None


# ---- A CONTINUATION'S REFUSAL IS KEPT (gate-speed pass, L1: `aes_boot.KeptRefusal`) ----------------------------------------------
def test_a_continuation_s_refusal_is_kept_with_its_reason_and_by_every_argument(tmp_path, monkeypatch):
    """`continued` over a cache of the test's own and a stand-in run that refuses with a reason naming its stop: asked
    twice, the same `Refused` text twice and the run made ONCE; asked with another stop, that stop's own refusal,
    made — the stop is part of the key (the gate-speed review's M6: a key without it served the other stop's)."""
    monkeypatch.setattr(derived, "ROOT", tmp_path / "derived")
    monkeypatch.setattr(derived, "_CLAIMS_HELD", [])
    monkeypatch.delenv(derived.DERIVED_OFF, raising=False)
    monkeypatch.setattr(derived, "_candidate_is_the_project_s", lambda: True)
    monkeypatch.setattr(derived, "SAMPLED_ONE_IN", 0)
    runs = []

    def refusing(boot, received, budget, until, at, watches):
        runs.append(until)
        raise aes_boot.Refused(f"stands short of {until:#x}")
    monkeypatch.setattr(aes_boot, "_continue", refusing)

    def reason_of(until):
        with pytest.raises(aes_boot.Refused) as refused:
            aes_boot.continued(b"a machine", b"what it received", until=until)
        return str(refused.value)
    assert [reason_of(0xfed888), reason_of(0xfed888)] == ["stands short of 0xfed888"] * 2 and runs == [0xfed888]
    assert reason_of(0xfed912) == "stands short of 0xfed912" and runs == [0xfed888, 0xfed912]
