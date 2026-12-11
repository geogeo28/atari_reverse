"""EVERY ROM ADDRESS THE BOOT USES AS A VALUE — enumerated, and held to its source (boot B1, B2, B3, B4, B5, B6).

The census, its KINDS and what each owes a rebuilt ROM are `rom_data.py`'s; this is the boot's table, over
`src/boot/head/head.S` and `include/boot/` (the head lies one directory below kit.mk's sweep: the Makefile's own rule
links it, `build/boothead/`), over `src/boot/` (B2's and B3's C and their entries, in the sweep: the bench blob) and
over `src/boot/launch/` (B4's C and its entry, below the sweep like the head: `build/bootlaunch/`) and over
`src/boot/display/` (B5's C, below the sweep too: `build/bootdisplay/`) and over `src/boot/late/` (B6's C, below the
sweep too: `build/bootlate/`) and over `src/boot/floppy/` (the lower floppy driver's C and glue, D4 P4a: `build/bootfloppy/`,
no ROM address used as a value). D11 IS OPEN
(ROM data by ROM address vs `data/`): each TABLE here is read where it lies, as the orchestrator's call has it, and
stands as an obligation on a rebuilt ROM — nothing is extracted.

`test_the_census_is_the_list` is the surface: a new use of a ROM address in the boot's sources (`src/boot/`, the head
among them) reds until it is listed with its kind, and a listed one the source no longer makes reds too; `test_a_table_s_kind_is_where_it_lies` holds each TABLE
outside every byte-pinned region.
"""
import rom_data
from rom_data import CODE, DISTANCE, TABLE

BOOT = rom_data.Component(rom_data.RECREATE / "src" / "boot" / "head", rom_data.INCLUDE / "boot")
BOOT_C = rom_data.Component(rom_data.RECREATE / "src" / "boot", rom_data.INCLUDE / "boot")
# B4's C lies one directory below the sweep too (`src/boot/launch/`, linked by its own rule into `build/bootlaunch/`).
BOOT_LAUNCH = rom_data.Component(rom_data.RECREATE / "src" / "boot" / "launch", rom_data.INCLUDE / "boot")
# ...and B5's (`src/boot/display/`, linked by its own rule into `build/bootdisplay/`).
BOOT_DISPLAY = rom_data.Component(rom_data.RECREATE / "src" / "boot" / "display", rom_data.INCLUDE / "boot")
# ...and B6's (`src/boot/late/`, linked by its own rule into `build/bootlate/`).
BOOT_LATE = rom_data.Component(rom_data.RECREATE / "src" / "boot" / "late", rom_data.INCLUDE / "boot")
# ...and the lower floppy driver's (D4 P4a: `src/boot/floppy/`, linked by its own rule into `build/bootfloppy/`): its jump
# at each ROM entry is laid by the harness and its C reaches RAM and the chips alone; its glue calls one ROM routine (P4b).
BOOT_FLOPPY = rom_data.Component(rom_data.RECREATE / "src" / "boot" / "floppy", rom_data.INCLUDE / "boot")
SCOPES = (BOOT, BOOT_C, BOOT_LAUNCH, BOOT_DISPLAY, BOOT_LATE, BOOT_FLOPPY)
ROM_ADDRESSES_AS_DATA = {
    "head.S": {
        # Read in place, pc-relative (the four DATA operands `transcription.Relocated(..., in_place=True)` pins): the
        # header's os_conf byte, its os_magic, the header read as a MUPB, and the boot palette.
        "ROM_OS_CONF_LOW": TABLE, "ROM_OS_MAGIC": TABLE, "ROM_HEADER_AS_MUPB": TABLE, "ROM_BOOT_PALETTE": TABLE,
        # Reached in place by `bra.w`, returning through the link the head leaves: ROM code no transcription holds yet,
        # which a rebuilt ROM must link and the branch reach where it is linked.
        "ROM_MEMVALID_CHECK": CODE, "ROM_BANK_TEST": CODE, "ROM_SYNC_WAIT": CODE,
        # Stored by value in the disk, printer and screen-dump vectors: the routines' linked addresses on a rebuilt ROM.
        "ROM_HDV_INIT": CODE, "ROM_HDV_RW": CODE, "ROM_HDV_BPB": CODE, "ROM_HDV_MEDIACH": CODE, "ROM_HDV_BOOT": CODE,
        "XCOSTAT_PRT": CODE, "XCONOUT_PRT": CODE, "XCOSTAT_RS232": CODE, "XCONOUT_RS232": CODE, "ROM_SCR_DUMP": CODE,
    },
    # B2 (`src/boot/sysvars.c`): the OS header and the device tables' defaults read in place (D11: obligations, nothing
    # extracted); the ROM's code stored by value where this build links none — the bare `rte` and `rts`, the bombs
    # handler (unported: the BIOS's exception group), the critical-error default (unported, four bytes).
    "sysvars.c": {
        "ROM_OS_HEADER": TABLE, "ROM_XCON_TABLES": TABLE,
        "ROM_BARE_RTE": CODE, "ROM_BARE_RTS": CODE, "ROM_BOMBS_ENTRY": CODE, "ROM_ETV_CRITIC_DEFAULT": CODE,
        # ...and the five handlers this build DOES link, named OFF TARGET ONLY (`BOOT_LINKED_ENTRY`): the host links no
        # entry, so its C stores the ROM's address; on target each vector holds the linked entry — no obligation left.
        "ISR_HBL": CODE, "ISR_VBL": CODE, "BIOS_TRAP13": CODE, "XBIOS_TRAP14": CODE, "LINEA_ROM_DISPATCH": CODE,
    },
    # ...and its entry's way on: the ROM's `bsr $fc2408` (B3's C beside it in this build: `hwinit_entry.S`).
    "sysvars_entry.S": {"ROM_BOOT_HARDWARE_INIT_CALL": CODE},
    # B3 (`src/boot/hwinit.c`): the IOREC templates, the RS232 handlers' table and the IKBD's reset command read in place
    # (D11: obligations, nothing extracted); the ROM's code stored by value where this build links none — the RS232's CTS
    # handler (the RS232 interrupt group, unported), KBDVECS' routines (their C twins are not ROM-ABI entries: the ACIA
    # chain's error `rts`, midivec, midisys, ikbdsys; the clock packet, unported; the init's own `rts`).
    "hwinit.c": {
        "ROM_IOREC_RS232_TEMPLATE": TABLE, "ROM_IOREC_MIDI_TEMPLATE": TABLE, "ROM_IOREC_IKBD_TEMPLATE": TABLE,
        "ROM_RS232_HANDLER_TABLE": TABLE, "ROM_IKBD_RESET_COMMAND": TABLE,
        "ROM_RS232_CTS_HANDLER": CODE, "ACIA_SERVICE_RTS": CODE, "MIDI_QUEUE_BYTE": CODE, "MIDI_ACIA_SERVICE": CODE,
        "IKBD_ACIA_SERVICE": CODE, "ROM_IKBD_CLOCK_PACKET": CODE, "ROM_HWINIT_RTS": CODE,
        # ...and the two handlers this build DOES link, named OFF TARGET ONLY (`BOOT_LINKED_ENTRY`): on target $114 /
        # $118 hold `src/bios/isr.S`'s entries — no obligation left.
        "ISR_TIMER_C": CODE, "ISR_ACIA": CODE,
    },
    # ...and its entry's: the cartridge's application hooks (the boot's, unported: D2 open) and the way on (B5's).
    "hwinit_entry.S": {"ROM_CARTRIDGE_HOOKS": CODE, "ROM_BOOT_IKBD_RESET_DONE": CODE,
                       # ...and A3 left holding the RS232 handlers' table, as the ROM's init leaves it (review RB6's R2).
                       "ROM_RS232_HANDLER_TABLE": TABLE},
    # B4 (`src/boot/launch/launch.c`): the strings the launch and the AUTO runner hand GEMDOS, read in place — the
    # environment's template, the search path and its pattern, the empty string — and the OS header `_sysbase` names
    # again (D11: obligations, nothing extracted).
    "launch.c": {"ROM_ENVIRONMENT_TEMPLATE": TABLE, "ROM_AUTO_PATH": TABLE, "ROM_AUTO_PATTERN": TABLE,
                 "ROM_EMPTY_STRING": TABLE, "ROM_OS_HEADER": TABLE},
    # ...and its entry's: the `_cmdload` arm's program name and the empty string it hands Pexec, and the reset the boot
    # jumps to if the shell's Pexec ever returns (CODE: the head's, laid elsewhere on a rebuilt ROM).
    "launch_entry.S": {"ROM_COMMAND_PRG": TABLE, "ROM_EMPTY_STRING": TABLE, "ROM_RESET_ENTRY": CODE},
    # B4's SHIPPED .S (ruling R-B4-1, `src/boot/launch/launch.S`): the same strings and header read in place, the reset
    # reached, and the fill between its two spans sized by the ROM's own layout (a DISTANCE inside what it lays out).
    "launch.S": {"ROM_ENVIRONMENT_TEMPLATE": TABLE, "ROM_COMMAND_PRG": TABLE, "ROM_EMPTY_STRING": TABLE,
                 "ROM_AUTO_PATH": TABLE, "ROM_AUTO_PATTERN": TABLE, "ROM_OS_HEADER": TABLE, "ROM_RESET_ENTRY": CODE,
                 "ROM_LAUNCH_END": DISTANCE, "ROM_AUTO_RUNNER": DISTANCE},
    # B5 (`src/boot/display/display.c`): the ROM's routines the slice calls in place on both shores — the sync wait
    # (the head's too), the blitter probe (XBIOS Blitmode's, unported), the Line-A's vectors and the console's re-init
    # (the VDI's range, unported), the cartridge's hooks — the way on, and the reset stored by value in swv_vec (CODE:
    # the head's, laid elsewhere on a rebuilt ROM).
    "display.c": {"ROM_SYNC_WAIT": CODE, "ROM_BLITTER_PROBE": CODE, "ROM_LINEA_SET_VECTORS": CODE,
                  "ROM_CONSOLE_REINIT": CODE, "ROM_CARTRIDGE_HOOKS": CODE, "ROM_DISPLAY_END": CODE,
                  "ROM_RESET_ENTRY": CODE},
    # B6 (`src/boot/late/late.c`): the ROM's routines the slice calls in place on both shores — the cartridge's hooks,
    # GEMDOS's init and its Dsetdrv, the clock's probe (answered at its entry, R-B4-2) and its read, the ACSI's sector
    # read (answered at its entry, D3) — the way on (B4's); and the OS header's date read in place (D11: an obligation,
    # nothing extracted).
    "late.c": {"ROM_CARTRIDGE_HOOKS": CODE, "ROM_GEMDOS_INIT": CODE, "GEMDOS_DSETDRV": CODE, "BIOS_RTC_PROBE": CODE,
               "ROM_RTC_READ": CODE, "ROM_ACSI_READ_BOOT_SECTOR": CODE, "ROM_LAUNCH": CODE, "ROM_OS_HEADER": TABLE},
    # The lower floppy driver's glue (D4 P4b, `src/boot/floppy/floppy_entry.S`): the single-drive alert calls the
    # critical-error handler through the BIOS's own `move.l etv_critic,-(sp) / rts` ($fc07e8), in place.
    "floppy_entry.S": {"ROM_FLOPPY_CRITICAL_CALL": CODE},
    # The upper floppy driver (D4 UD1, UD2, UD3, `src/boot/floppy/upper.c`): the lower driver's entries it calls (R-UD-3:
    # ours under the jumps laid there), hdv_boot's thunk to hdv_init through `hdv_init` (R-UD-12), Getbpb's, checkmedia's
    # and floprw's call of the critical-error handler through `move.l etv_critic,-(sp) / rts` ($fc07e8), and floprw's of
    # the odd buffer's bounce ($fc0c0c, R-UD-12), in place.
    "upper.c": {"ROM_FLOPPY_PROBE": CODE, "ROM_FLOPPY_FLOPRD": CODE, "ROM_HDV_INIT_THUNK": CODE,
                "ROM_FLOPPY_CRITICAL_CALL": CODE, "ROM_FLOPPY_FLOPWR": CODE, "ROM_FLOPPY_FLOPVER": CODE,
                "ROM_FLOPPY_BOUNCE": CODE},
}


def census():
    """`{file: {token}}`: every ROM address the boot's sources or its headers use as a value."""
    found = {}
    for scope in SCOPES:
        found.update(rom_data.census(scope))
    return found


def test_the_census_is_the_list():
    assert census() == rom_data.listed(ROM_ADDRESSES_AS_DATA)


def test_a_table_s_kind_is_where_it_lies():
    """A TABLE lies outside every byte-pinned region (the head's own region among them)."""
    for scope in SCOPES:
        scanned = scope.scanned()
        assert rom_data.kind_mismatches(scope, {key: uses for key, uses in ROM_ADDRESSES_AS_DATA.items()
                                                if key in scanned}) == []


def test_the_scope_is_the_boot_s_sources_and_headers():
    """The census reads the files it means — a scope one directory off would census nothing and pass."""
    headers = ["boot/display.h", "boot/floppy.h", "boot/head.h", "boot/hwinit.h", "boot/late.h", "boot/launch.h",
               "boot/sysvars.h"]
    assert sorted(BOOT.scanned()) == [*headers, "head.S"]
    assert sorted(BOOT_C.scanned()) == [*headers, "hwinit.c", "hwinit_entry.S", "sysvars.c", "sysvars_entry.S"]
    assert sorted(BOOT_LAUNCH.scanned()) == [*headers, "launch.S", "launch.c", "launch_entry.S"]
    assert sorted(BOOT_DISPLAY.scanned()) == [*headers, "display.c"]
    assert sorted(BOOT_LATE.scanned()) == [*headers, "late.c"]
    assert sorted(BOOT_FLOPPY.scanned()) == [*headers, "floppy.c", "floppy_entry.S", "upper.c"]
