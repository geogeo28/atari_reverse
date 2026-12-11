"""THE FLOPPY'S UPPER DRIVER HELD (D4 UD1, UD2, UD3a, `test/boot_floppy.py`): our hdv_init `$fc0f44`, hdv_boot `$fc1560`,
Getbpb `$fc0fca`, Mediach `$fc117a`, checkmedia `$fc11e4` and Rwabs `$fc12b6` in C (B6 calls the first two, B4's GEMDOS
the others; our Rwabs calls the ROM's floprw `$fc1340` until UD3b, which reaches our checkmedia through its jump),
against the ROM's own, each call priced on the WHOLE call at its arrival (R-UD-6: the lower driver's calls inside it ours
under ours, R-UD-3) and on the upper driver's own cycles, both under the bar. Held here: every arrival on every surface —
EVERY register (no scratch named: R-UD-4's mask is empty), the stack above the chain's floor, every ledger, the chip,
the disks, and the lower driver's arrivals (where its frames land, and the caller's registers it saves at `$a28`); the
R-UD-7 / R-UD-15 stagings laid as labelled and their answers the ROM's (its bugs kept, R-UD-11 — bug 10 held by
R-UD-15's row); the form R-UD-14 rules (each entry the ROM's own `link`); a run into the ROM's upper text refused by
name; and each new surface changed alone named."""
import struct
from collections import namedtuple

import pytest

import harness

import boot
import boot_floppy as bf
import boot_late
import layouts

BAR = 1.10
C = bf.CONSTANTS
CHAIN_FLOOR = 0x74ff                    # the chain holds the BIOS stack byte for byte below it (`boot_chain`)
NAMES = tuple(bf.UPPER_ARRIVALS)
HDV_BOOT_ARRIVAL_SP = 0x7552            # B6's `jsr (a0)` through `hdv_boot` ($fc0548): the BIOS stack's depth there
HDV_INIT_ARRIVAL_SP = HDV_BOOT_ARRIVAL_SP - 16   # ...hdv_boot's frame (12) and the thunk's return below it
PROBE_ARRIVAL_SP = 0x751c               # each probe's arrival: hdv_init's frame and pushes (`B6_LAST_PROBE_FRAMES`)
FLOPRD_ARRIVAL_SP = 0x7532              # Floprd's arrival: hdv_boot's pushes
GETBPB_ARRIVAL_SP = 0x15de              # (UD2) GEMDOS's log-in Getbpb, through the BIOS dispatcher: on GEMDOS's stack
MEDIACH_ARRIVAL_SP = 0x14e8             # ...and checkmedia's Mediach under its first read
RWABS_ARRIVAL_SP = 0x1518               # (UD3a) ...and GEMDOS's first Rwabs
B4_ARRIVAL_SPS = {bf.GETBPB: GETBPB_ARRIVAL_SP, bf.MEDIACH: MEDIACH_ARRIVAL_SP, bf.RWABS: RWABS_ARRIVAL_SP}
B4_FLOPRD_ARRIVAL_SP = GETBPB_ARRIVAL_SP - 56      # Getbpb's Floprd: its return (4), link (4 + 12), five saved (20), pushes (16)
OUR_LOWER_DRIVER_DEEPER = 4             # our Floprd's path stores this much deeper than the ROM's (R-P5a-1)
WORD_SIGN = 0x8000                      # a word's sign bit: an error word is negative
CRITICAL_CALL_CYCLES = 278              # `$fc07e8`'s `move.l etv_critic,-(sp) / rts` and the staged handler, twice: both run
HDV_BOOT_THUNK_CYCLES = 44              # `$fc0c2e`'s `move.l hdv_init,-(sp) / rts` arm both run (R-UD-12), in neither column

STAGED_BOOTDEV_1 = "STAGED (R-UD-7): hdv_boot, `_bootdev` 1 (drive B:, empty: the read fails)"
STAGED_BOOTDEV_2 = "STAGED (R-UD-7): hdv_boot, `_bootdev` 2 (no floppy: no read)"
STAGED_EXECUTABLE = "STAGED (R-UD-7): hdv_boot, an executable boot sector"
STAGED_LATCH = "STAGED (R-UD-7): hdv_boot, drive A: empty and its latch set (1, not 3: the ROM bug kept)"
STAGED_B_WITH_A_S_LATCH = ("STAGED (R-UD-15): hdv_boot of drive B: (`_bootdev` 1, empty), drive A:'s latch set "
                           "(1 off A:'s latch: bug 10 kept)")
CAPTURE_BOOT = "hdv_boot, the capture's drives, COLD"

# Each call, pinned EXACTLY: (own (ours, the ROM's) — the whole call; upper (ours, the ROM's) — the upper driver's own;
# D0 — the answer both give; the lower calls it makes). Measured.
PROBES = (bf.PROBE, bf.PROBE)
READ = (*PROBES, bf.FLOPRD)
PINS = {
    "hdv_boot, the capture's drives, COLD": ((47864, 56728), (17084, 25576), 0x4, READ),
    "hdv_boot, drive B: absent, COLD": ((54332, 63378), (17038, 25522), 0x4, READ),
    "hdv_boot, no drive at all, COLD": ((18121032, 18121980), (840, 968), 0x2, PROBES),
    "hdv_boot, drive A: empty, COLD": ((66392588, 66394226), (1112, 1232), 0x3, READ),
    "hdv_boot, drive A: absent, B: present, COLD": ((54329648, 54331304), (1112, 1232), 0x3, READ),
    "hdv_boot, the capture's drives, WARM": ((47864, 56728), (17084, 25576), 0x4, READ),
    "hdv_init, the capture's drives, COLD": ((19228, 19734), (774, 870), 0x0, PROBES),
    "hdv_init, drive B: absent, COLD": ((25618, 26306), (728, 816), 0xfffffffa, PROBES),
    "hdv_init, no drive at all, COLD": ((18120874, 18121774), (682, 762), 0xfffffffa, PROBES),
    "hdv_init, drive A: empty, COLD": ((18120902, 18121748), (728, 816), 0xfffffffa, PROBES),
    "hdv_init, drive A: absent, B: present, COLD": ((18114484, 18115202), (728, 816), 0x0, PROBES),
    "hdv_init, the capture's drives, WARM": ((19228, 19734), (774, 870), 0x0, PROBES),
    STAGED_BOOTDEV_1: ((48290840, 48292140), (1158, 1286), 0x3, READ),
    STAGED_BOOTDEV_2: ((19408, 19976), (954, 1112), 0x1, PROBES),
    STAGED_EXECUTABLE: ((47872, 56736), (17092, 25584), 0x0, READ),
    STAGED_LATCH: ((66392590, 66394240), (1114, 1246), 0xffff0001, READ),
    STAGED_B_WITH_A_S_LATCH: ((48290842, 48292154), (1160, 1300), 0xffff0001, READ),
}
# (UD2) Getbpb's and Mediach's rows, B4's: the log-in on each captured disk, checkmedia's first Mediach, and the stagings.
LOGIN = bf.LOGIN_BLANK
MEDIACH_FIRST = bf.B4_MEDIACH
ZERO_BPS = "STAGED (R-UD-7): Getbpb, 0 bytes a sector"
ZERO_SPC = "STAGED (R-UD-7): Getbpb, 0 sectors a cluster"
ZERO_SPT = "STAGED (R-UD-7): Getbpb, 0 sectors a track (the zero divide, bug 3 kept)"
SINGLE_SIDED = "STAGED (R-UD-7): Getbpb, single-sided"
RESERVED_AND_FATS = "STAGED (R-UD-7): Getbpb, 2 reserved sectors and 1 FAT (unread: bug 2 kept)"
GETBPB_LATCH = "STAGED (R-UD-7): Getbpb, drive A:'s latch set"
RETRY_IGNORE = "STAGED (R-UD-7): Getbpb of drive B: (empty), RETRY then IGNORE (bug 5 kept)"
RETRY_ERROR = "STAGED (R-UD-7): Getbpb of drive B: (empty), RETRY then an error"
MODE_CHANGED = "STAGED (R-UD-7): Mediach, mode 2 (changed)"
SEEN = "STAGED (R-UD-7): Mediach, the latch copy set"
CLOCK_BEHIND = "STAGED (R-UD-7): Mediach, the clock behind the stamp (bug 11 kept)"
MODE_PAST = "STAGED (R-UD-7): Mediach, mode {mode}, the clock past the delay"
MODE_FF_PAST = "STAGED (R-UD-7): Mediach, mode $ff, the clock past the delay (sign-extended: bug 9's answer kept)"
SEEN_PAST = "STAGED (R-UD-7): Mediach, the latch copy set, the clock past the delay"
NO_SUCH_DRIVE = "STAGED (R-UD-7): Mediach of drive 2 (no such drive)"
GETBPB_NO_SUCH_DRIVE = "STAGED (R-UD-7): Getbpb of drive 2 (no such drive)"
CLOCK_AT_THE_DELAY = "STAGED (R-UD-7): Mediach, mode 1, the clock exactly the delay past the stamp (the mode answered)"
NEGATIVE_BPS = "STAGED (R-UD-7): Getbpb, $ffff bytes a sector (negative: answered 0)"
SHORT_NSECTS = "STAGED (R-UD-7): Getbpb, 1 sector (a negative cluster count)"
NEGATIVE_NSECTS = "STAGED (R-UD-7): Getbpb, $9000 sectors (a negative sector count)"
DIVS_OVERFLOW = "STAGED (R-UD-7): Getbpb, $8000 sectors over a cylinder of -1 (the divs overflow, bug 3 kept)"
MODE_BEHIND = "STAGED (R-UD-7): Mediach, mode 1, the clock behind the stamp (the high word, not the mode)"
DRIVE_1_SEEN = "STAGED (R-UD-7): Mediach of drive 1, B:'s latch copy alone set"
LOGGED_IN = ((15410, 15610), (3084, 3322), bf.CONSTANTS["DRIVE_BPB_RECORDS"], (bf.FLOPRD,))
CLOCK_PAST_HIGH_WORD = 0x10000          # `MEDIA_CLOCK_PAST`'s high word, kept in D0 (bug 11)
PINS.update({
    **{bf.B4_LOGIN.format(disk=disk): LOGGED_IN for disk in bf.boot_launch.CAPTURED},
    MEDIACH_FIRST: ((362, 386), (362, 386), 0x0, ()),
    ZERO_BPS: ((13034, 13028), (708, 740), 0x0, (bf.FLOPRD,)),
    ZERO_SPC: ((13060, 13064), (734, 776), 0x0, (bf.FLOPRD,)),
    ZERO_SPT: ((14918, 14994), (2592, 2706), 0x5a0, (bf.FLOPRD,)),   # (D0 at the trap: the dividend, 1440 sectors)
    SINGLE_SIDED: LOGGED_IN,
    NEGATIVE_BPS: ((13034, 13028), (708, 740), 0x0, (bf.FLOPRD,)),
    SHORT_NSECTS: LOGGED_IN,
    NEGATIVE_NSECTS: LOGGED_IN,
    DIVS_OVERFLOW: ((15406, 15606), (3080, 3318), bf.CONSTANTS["DRIVE_BPB_RECORDS"], (bf.FLOPRD,)),
    RESERVED_AND_FATS: LOGGED_IN,
    GETBPB_LATCH: ((15398, 15618), (3072, 3330), bf.CONSTANTS["DRIVE_BPB_RECORDS"], (bf.FLOPRD,)),
    RETRY_IGNORE: ((96545946, 96547694), (3490, 3714), 0x7590, (bf.FLOPRD, bf.FLOPRD)),   # (B:'s record: built anyway)
    RETRY_ERROR: ((96543378, 96544908), (922, 928), 0x0, (bf.FLOPRD, bf.FLOPRD)),
    MODE_CHANGED: ((234, 248), (234, 248), 0x2, ()),
    SEEN: ((372, 396), (372, 396), 0x0, ()),
    CLOCK_BEHIND: ((362, 386), (362, 386), 0xffff0000, ()),
    MODE_BEHIND: ((362, 386), (362, 386), 0xffff0000, ()),
    DRIVE_1_SEEN: ((372, 396), (372, 396), 0x0, ()),
    **{MODE_PAST.format(mode=mode): ((368, 386), (368, 386), CLOCK_PAST_HIGH_WORD | mode, ()) for mode in (0, 1, 3)},
    MODE_FF_PAST: ((368, 386), (368, 386), CLOCK_PAST_HIGH_WORD | 0xffff, ()),
    SEEN_PAST: ((378, 396), (378, 396), CLOCK_PAST_HIGH_WORD | 1, ()),
    NO_SUCH_DRIVE: ((202, 194), (202, 194), 0xfffffff1, ()),
    GETBPB_NO_SUCH_DRIVE: ((230, 228), (230, 228), 0x0, ()),
    CLOCK_AT_THE_DELAY: ((368, 386), (368, 386), C["FLOPPY_MEDIA_MAYBE"], ()),
})
# (UD3a) Rwabs's rows: GEMDOS's first read of each captured disk, and the stagings
RWABS_FIRST = bf.RWABS_BLANK
RWABS_NULL = "STAGED (R-UD-7): Rwabs, a NULL buffer, count {count} (its low byte the mode: bug 9 kept)"
RWABS_NO_FLOPS = "STAGED (R-UD-7): Rwabs, `_nflops` 0 (no drive: -2)"
RWABS_NO_SUCH_DRIVE = "STAGED (R-UD-7): Rwabs of drive 2 (no such drive)"
RWABS_FLAG_2 = "STAGED (R-UD-7): Rwabs, flag 2, mode 2 (no media check: read)"
RWABS_CHANGED = "STAGED (R-UD-7): Rwabs, mode 2 (the forced change: E_CHNG)"
RWABS_PAST = "STAGED (R-UD-7): Rwabs, the clock past the delay (mode 0: read, Mediach's high word dropped)"
RWABS_SAME_SERIAL = "STAGED (R-UD-7): Rwabs, mode 1, the clock past the delay (the record's serial: the mode cleared)"
RWABS_LATCHED = "STAGED (R-UD-7): Rwabs, mode 1, the clock past the delay, drive A:'s latch set (copied; the mode kept)"
RWABS_SERIAL = "STAGED (R-UD-7): Rwabs, mode 1, the clock past the delay, another serial's byte {at} (E_CHNG)"
RWABS_CHECKMEDIA_CRITICAL = ("STAGED (R-UD-7): Rwabs of drive B: (empty), mode 1, the clock past the delay, RETRY then {second} "
                             "(checkmedia's)")
RWABS_FLOPRW_CRITICAL = "STAGED (R-UD-7): Rwabs of drive B: (empty), RETRY then {second} (floprw's: its checkmedia)"
RWABS_NEGATIVE_FLAG = "STAGED (R-UD-7): Rwabs, flag $fffe (negative: the media check made), mode 2 (E_CHNG)"
RWABS_NULL_ON_B = "STAGED (R-UD-7): Rwabs of drive B:, a NULL buffer, count 2 (B:'s mode laid, A2 the drive)"
SERIAL_BYTES = (0, harness.addrs.BOOT_SERIAL_BYTES - 1)
RWABS_READ = ((13356, 13336), (1030, 1048), 0x0, (bf.FLOPRD,))
RWABS_NULL_PINS = ((278, 306), (278, 306), 0x0, ())
E_CHNG = C["RWABS_MEDIA_CHANGED"] & 0xffffffff
AN_ERROR = 0xffffffff                   # the staged handler's second answer, -1
PINS.update({
    **{bf.B4_RWABS.format(disk=disk): RWABS_READ for disk in bf.boot_launch.CAPTURED},
    RWABS_NULL.format(count=2): RWABS_NULL_PINS,
    RWABS_NULL.format(count=3): RWABS_NULL_PINS,
    RWABS_NO_FLOPS: ((222, 228), (222, 228), 0xfffffffe, ()),
    RWABS_NO_SUCH_DRIVE: ((212, 202), (212, 202), 0xfffffff1, ()),
    RWABS_FLAG_2: ((12720, 12670), (394, 382), 0x0, (bf.FLOPRD,)),
    RWABS_CHANGED: ((782, 824), (782, 824), E_CHNG, ()),
    RWABS_PAST: ((13362, 13336), (1036, 1048), 0x0, (bf.FLOPRD,)),
    RWABS_SAME_SERIAL: ((26176, 26192), (1524, 1616), 0x0, (bf.FLOPRD, bf.FLOPRD)),
    RWABS_LATCHED: ((26150, 26162), (1498, 1586), 0x0, (bf.FLOPRD, bf.FLOPRD)),
    RWABS_SERIAL.format(at=SERIAL_BYTES[0]): ((13510, 13556), (1184, 1268), E_CHNG, (bf.FLOPRD,)),
    RWABS_SERIAL.format(at=SERIAL_BYTES[1]): ((13658, 13724), (1332, 1436), E_CHNG, (bf.FLOPRD,)),
    RWABS_CHECKMEDIA_CRITICAL.format(second="IGNORE"): ((96543912, 96545528), (1456, 1548), E_CHNG, (bf.FLOPRD, bf.FLOPRD)),
    RWABS_CHECKMEDIA_CRITICAL.format(second="an error"): ((96543852, 96545432), (1396, 1452), AN_ERROR, (bf.FLOPRD, bf.FLOPRD)),
    RWABS_FLOPRW_CRITICAL.format(second="IGNORE"): ((96544088, 96545648), (1632, 1668), 0x0, (bf.FLOPRD, bf.FLOPRD)),
    RWABS_FLOPRW_CRITICAL.format(second="an error"): ((96544088, 96545648), (1632, 1668), AN_ERROR, (bf.FLOPRD, bf.FLOPRD)),
    RWABS_NEGATIVE_FLAG: ((782, 824), (782, 824), E_CHNG, ()),
    RWABS_NULL_ON_B: RWABS_NULL_PINS,
})
# ...and beside them (measured): THE REST — the ROM's floprw, both shores run it (ROM text in neither column, until UD3b),
# and the critical handler's calls; where each Floprd arrives (floprw's, or checkmedia's own: its frame shallower); and
# how deep each shore stores under the entry SP (`(the ROM's, ours)`, ours 4 deeper through floprw's Floprd: R-P5a-1).
FLOPRW_S_FLOPRD_SP = 0x14c0             # Rwabs's frame (16), floprw's return, link and locals, saves and pushes
CHECKMEDIA_S_FLOPRD_SP = 0x14d8         # Rwabs's frame (16), checkmedia's return, link, saves and pushes
FLOPRW_READ_CYCLES = 1254               # the ROM's floprw of one sector, its Floprd ours
RWABS_READ_DEPTHS = (0x6c, 0x70)        # through floprw's Floprd
RWABS_OWN_DEPTHS = (0x10, 0x10)         # Rwabs's own frame and saves
RWABS_CHANGED_DEPTHS = (0x40, 0x40)     # ...checkmedia's and Mediach's frames under it
RWABS_SERIAL_DEPTHS = (0x54, 0x58)      # ...through checkmedia's Floprd
RWABS_CHECKMEDIA_TIMEOUT_DEPTHS = (0x58, 0x58)  # ...where its wait times out (the ROM's force-interrupt as deep)
RWABS_FLOPRW_TIMEOUT_DEPTHS = (0x74, 0x74)      # ...and floprw's
RwabsRow = namedtuple("RwabsRow", "rest lower_sps depths")
RWABS_READ_ROW = RwabsRow(FLOPRW_READ_CYCLES, (FLOPRW_S_FLOPRD_SP,), RWABS_READ_DEPTHS)
RWABS_UNMOVED_ROW = RwabsRow(0, (), RWABS_OWN_DEPTHS)
RWABS_ROWS = {
    **{bf.B4_RWABS.format(disk=disk): RWABS_READ_ROW for disk in bf.boot_launch.CAPTURED},
    RWABS_NULL.format(count=2): RWABS_UNMOVED_ROW,
    RWABS_NULL.format(count=3): RWABS_UNMOVED_ROW,
    RWABS_NO_FLOPS: RWABS_UNMOVED_ROW,
    RWABS_NO_SUCH_DRIVE: RWABS_UNMOVED_ROW,
    RWABS_FLAG_2: RWABS_READ_ROW,
    RWABS_CHANGED: RwabsRow(0, (), RWABS_CHANGED_DEPTHS),
    RWABS_PAST: RWABS_READ_ROW,
    RWABS_SAME_SERIAL: RwabsRow(FLOPRW_READ_CYCLES, (CHECKMEDIA_S_FLOPRD_SP, FLOPRW_S_FLOPRD_SP), RWABS_READ_DEPTHS),
    RWABS_LATCHED: RwabsRow(FLOPRW_READ_CYCLES, (CHECKMEDIA_S_FLOPRD_SP, FLOPRW_S_FLOPRD_SP), RWABS_READ_DEPTHS),
    **{RWABS_SERIAL.format(at=at): RwabsRow(0, (CHECKMEDIA_S_FLOPRD_SP,), RWABS_SERIAL_DEPTHS) for at in SERIAL_BYTES},
    **{RWABS_CHECKMEDIA_CRITICAL.format(second=second):
       RwabsRow(CRITICAL_CALL_CYCLES, (CHECKMEDIA_S_FLOPRD_SP,) * 2, RWABS_CHECKMEDIA_TIMEOUT_DEPTHS)
       for second in bf.CRITICAL_ANSWERS},
    RWABS_FLOPRW_CRITICAL.format(second="IGNORE"):
        RwabsRow(2058, (FLOPRW_S_FLOPRD_SP,) * 2, RWABS_FLOPRW_TIMEOUT_DEPTHS),   # (floprw's two passes and the handler's calls)
    RWABS_FLOPRW_CRITICAL.format(second="an error"):
        RwabsRow(1946, (FLOPRW_S_FLOPRD_SP,) * 2, RWABS_FLOPRW_TIMEOUT_DEPTHS),
    RWABS_NEGATIVE_FLAG: RwabsRow(0, (), RWABS_CHANGED_DEPTHS),
    RWABS_NULL_ON_B: RWABS_UNMOVED_ROW,
}
B4_NAMES = tuple(bf.B4_ARRIVALS)
CRITICAL_ROWS = (RETRY_IGNORE, RETRY_ERROR)


@pytest.fixture(scope="module", params=NAMES)
def a_call(request):
    name = request.param
    return name, bf.the_rom_s(name), bf.ours(name)


def test_every_upper_row_is_pinned():
    assert list(PINS) == list(NAMES)


def test_ours_is_the_rom_s_on_every_held_surface_every_register_among_them(a_call):
    """EVERY register exact — D0 the full long, D1-D7, A0-A7, SR (X among it): no scratch named (R-UD-4's mask empty)."""
    name, rom, mine = a_call
    assert bf.differences(name, rom, mine) == []
    assert mine.slice.machine.registers == rom.slice.machine.registers
    assert mine.slice.stop == rom.slice.stop == bf.arrival_of(name).returns_to
    assert rom.slice.machine.registers["d0"] == PINS[name][2]


def test_the_lower_driver_s_calls_arrive_at_the_rom_s_depth_with_the_caller_s_registers(a_call):
    """R-UD-1's held surface: each lower call — the probe twice, then hdv_boot's Floprd where it reads — entered at the
    ROM's SP (where its frames land: R-P4-5's dead bytes) with the ROM's D3-D7 / A3-A6 to save at `$a28`."""
    name, rom, mine = a_call
    assert mine.lower == rom.lower
    assert tuple(arrival.entry for arrival in rom.lower) == PINS[name][3]
    if name in RWABS_ROWS:              # (UD3a: floprw's Floprd, or checkmedia's own, row by row)
        assert tuple(arrival.sp for arrival in rom.lower) == RWABS_ROWS[name].lower_sps
        return
    depths = {bf.PROBE: PROBE_ARRIVAL_SP, bf.FLOPRD: B4_FLOPRD_ARRIVAL_SP if name in B4_NAMES else FLOPRD_ARRIVAL_SP}
    assert all(arrival.sp == depths[arrival.entry] for arrival in rom.lower)


@pytest.mark.parametrize("name", tuple(name for name in NAMES if name not in B4_NAMES))
def test_the_upper_call_arrives_at_the_rom_s_depth_above_the_chain_s_floor(name):
    sp = bf.arrival_of(name).machine.registers["isp"]
    assert sp == (HDV_INIT_ARRIVAL_SP if bf.entry_of(name) == bf.HDV_INIT else HDV_BOOT_ARRIVAL_SP)
    assert bf.frames(sp) == (CHAIN_FLOOR, sp)


@pytest.mark.parametrize("name", B4_NAMES)
def test_a_b4_call_arrives_on_gemdos_s_stack_its_frames_bound_under_its_sp(name):
    """(UD2, UD3a) Getbpb's, Mediach's and Rwabs's calls stand on GEMDOS's stack, under the chain's floor: their own dead
    frames are the `B4_CALL_FRAMES[entry]` under the entry SP (the rest of the megabyte held byte for byte)."""
    arrival = bf.arrival_of(name)
    sp = arrival.machine.registers["isp"]
    assert sp == B4_ARRIVAL_SPS[bf.entry_of(name)]
    entry = bf.entry_of(name)
    assert bf.frames(sp, entry) == (sp - bf.B4_CALL_FRAMES[entry], sp) and sp < CHAIN_FLOOR
    spec = bf.B4_ARRIVALS[name]
    disk = spec.disk if isinstance(spec, bf.B4Call) else bf.boot_launch.BLANK
    assert arrival.drive_arm is None and arrival.disk == bytes(bf.boot_launch.disk(disk).image)


STACK_WINDOW = 0x400                    # how far under the entry SP a store is read as the stack's (GEMDOS's own variables
#                                         lie far below it: `$43e`, ...)


def _deepest_store_under(shore, sp):
    return min(at for start, length in shore.slice.stored for at in range(start, start + length) if sp - STACK_WINDOW <= at < sp)


# `(the ROM's, ours)`: how far under its entry SP each shore of a B4 row stores (measured, RUD2a's frames.txt), by kind:
GETBPB_READ_DEPTHS = (0x4c, 0x50)       # Getbpb through Floprd: ours OUR_LOWER_DRIVER_DEEPER under the ROM's (R-P5a-1)
GETBPB_TIMEOUT_DEPTHS = (0x50, 0x50)    # ...where the wait times out (the RETRY rows): the ROM's force-interrupt as deep
GETBPB_NO_SUCH_DRIVE_DEPTHS = (0x24, 0x24)      # Getbpb of drive 2: its own frame and saves, no Floprd
MEDIACH_DEPTHS = (0x10, 0x10)           # Mediach: its own frame and saves


def _depth(name):
    if name in RWABS_ROWS:
        return RWABS_ROWS[name].depths
    if bf.entry_of(name) == bf.MEDIACH:
        return MEDIACH_DEPTHS
    if name in CRITICAL_ROWS:
        return GETBPB_TIMEOUT_DEPTHS
    if name == GETBPB_NO_SUCH_DRIVE:
        return GETBPB_NO_SUCH_DRIVE_DEPTHS
    return GETBPB_READ_DEPTHS


def test_each_b4_entry_s_bound_is_its_deepest_row_s_depth():
    """RQ-3 (review RUD2a): one bound an entry, each the deepest any of its rows reaches — Getbpb's through Floprd,
    Mediach's its own frame — not one bound over both (the depths measured literals, the bounds `boot_floppy`'s)."""
    assert GETBPB_READ_DEPTHS[1] - GETBPB_READ_DEPTHS[0] == OUR_LOWER_DRIVER_DEEPER
    assert RWABS_READ_DEPTHS[1] - RWABS_READ_DEPTHS[0] == RWABS_SERIAL_DEPTHS[1] - RWABS_SERIAL_DEPTHS[0] == OUR_LOWER_DRIVER_DEEPER
    for entry in B4_ARRIVAL_SPS:
        assert max(max(_depth(name)) for name in B4_NAMES if bf.entry_of(name) == entry) == bf.B4_CALL_FRAMES[entry]


def test_each_b4_row_stores_exactly_its_pinned_depth_under_its_sp(a_call):
    """Every B4 row's deepest store under its entry SP, each shore, EQUAL to its pin — our Getbpb -> Floprd four under
    the ROM's on a read (our lower driver's deeper store, R-P5a-1: the upper's frames are the ROM's), both as deep where a
    wait times out (the ROM's force-interrupt one call deeper, `ROM_TIMEOUT_FRAME_BYTES`)."""
    name, rom, mine = a_call
    if name not in B4_NAMES:
        return                          # (B6's rows: the chain's floor bounds them, `frames`)
    sp = bf.arrival_of(name).machine.registers["isp"]
    assert (sp - _deepest_store_under(rom, sp), sp - _deepest_store_under(mine, sp)) == _depth(name)


def _rest(name):
    if name in RWABS_ROWS:
        return RWABS_ROWS[name].rest
    if bf.entry_of(name) == bf.HDV_BOOT:
        return HDV_BOOT_THUNK_CYCLES
    return CRITICAL_CALL_CYCLES if name in CRITICAL_ROWS else 0


def test_every_call_is_priced_whole_and_upper_own_under_the_bar():
    """R-UD-6: the whole call and the upper driver's own, each (ours, the ROM's) pinned and under the bar; hdv_boot's
    thunk, both run, the rest beside them."""
    for name in NAMES:
        priced = bf.priced(name)
        own, upper = PINS[name][:2]
        assert (priced.own, priced.upper) == (own, upper), name
        assert own[0] / own[1] <= BAR and upper[0] / upper[1] <= BAR, name
        assert priced.rest == _rest(name), name


def test_the_table_prices_every_upper_call_on_both_columns():
    tier3 = harness.bench_tier3()
    rows = [row for row in tier3.ROWS if tier3.is_a_boot_floppy_call(row) and bf.is_upper(row.registered)]
    assert [row.registered for row in rows] == list(NAMES)
    assert {row.function for row in rows} == {tier3.BOOT_FLOPPY_UPPER_CALL_FUNCTION}
    bench = tier3.RomBench()
    for row in rows:
        measured = tier3.measure(row, bench)
        assert measured.upper_own == PINS[row.registered][1]
        assert tier3.verdict(row, measured, 0, None) == "ok"


def test_an_upper_call_over_the_bar_on_its_own_cycles_alone_is_over():
    """The second column bars by itself: an upper driver over the bar is OVER though the whole call is under it."""
    tier3 = harness.bench_tier3()
    row = next(row for row in tier3.ROWS if row.registered == CAPTURE_BOOT)
    measured = tier3.measure(row, tier3.RomBench())
    rom_upper = measured.upper_own[1]
    measured.upper_own = (int(rom_upper * BAR) + 1, rom_upper)
    assert measured.ratio <= BAR and tier3.verdict(row, measured, 0, None) == "OVER"


# ---- THE STAGINGS (R-UD-7, R-UD-15) ------------------------------------------------------------------------------------------
def test_each_staging_lays_what_it_names_on_b6_s_cold_hdv_boot_arrival_and_is_labelled():
    plain = bf.b6_calls(boot.COLD, boot_late.CAPTURE_DRIVES, (bf.HDV_BOOT,))[0][0]
    for name, (bootdev, latch, executable) in {STAGED_BOOTDEV_1: (1, 0, False), STAGED_BOOTDEV_2: (2, 0, False),
                                               STAGED_EXECUTABLE: (0, 0, True),
                                               STAGED_B_WITH_A_S_LATCH: (1, bf.LATCH_SET, False)}.items():
        arrival = bf.arrival_of(name)
        assert bf.STAGED_BOOT_LABEL in arrival.machine.label
        assert struct.unpack_from(">H", arrival.machine.ram, C["SYSVAR_BOOTDEV"])[0] == bootdev
        assert arrival.machine.ram[C["FLOPPY_WP_LATCH"]] == latch
        assert arrival.machine.registers == plain.machine.registers
        assert (arrival.boot_sector is not None) == executable == arrival.writable
    latched = bf.arrival_of(STAGED_LATCH)
    assert latched.machine.ram[C["FLOPPY_WP_LATCH"]] == bf.LATCH_SET and latched.drive_arm == boot_late.A_EMPTY


def test_the_executable_boot_sector_sums_to_1234_and_differs_from_the_capture_s_in_its_last_word_alone():
    sector, capture = bf.executable_boot_sector(), boot_late.the_disk()[:bf.SECTOR_BYTES]
    assert sum(struct.unpack(f">{bf.SECTOR_BYTES // 2}H", sector)) & 0xffff == harness.addrs.BOOT_EXECUTABLE_SUM
    assert sector[:bf.BOOT_SECTOR_CHECKSUM_AT] == capture[:bf.BOOT_SECTOR_CHECKSUM_AT]


def test_without_the_executable_sector_the_capture_s_boot_sector_is_not_executable():
    """...so the executable row's answer 0 is the staging's, and the capture rows' 4 the disk's own."""
    assert PINS[CAPTURE_BOOT][2] == bf.CONSTANTS["HDV_BOOT_NOT_EXECUTABLE"]
    assert PINS[STAGED_EXECUTABLE][2] == bf.CONSTANTS["HDV_BOOT_EXECUTABLE"]


def test_the_latch_set_returns_floprd_s_high_word_with_1_the_rom_bug_kept():
    """R-UD-11: on a failed read with drive A:'s latch set the ROM returns D7's low word (1) over Floprd's error — not 3."""
    floprd_error = bf.priced(STAGED_LATCH).the_rom_s.machine.registers["d0"] >> 16
    assert floprd_error == 0xffff and PINS[STAGED_LATCH][2] & 0xffff == bf.CONSTANTS["HDV_BOOT_NOT_TRIED"]


def test_booting_b_the_answer_is_read_off_drive_a_s_latch_bug_10_kept():
    """R-UD-15 (BUG 10): booting B: with B:'s read failing, the ROM answers 1 because DRIVE A:'s latch is set — the same
    boot with A:'s latch clear answers 3 (`_bootdev` 1's own row): the latch read is A:'s, whatever drive is booted."""
    assert PINS[STAGED_B_WITH_A_S_LATCH][2] & 0xffff == bf.CONSTANTS["HDV_BOOT_NOT_TRIED"]
    assert PINS[STAGED_BOOTDEV_1][2] == bf.CONSTANTS["HDV_BOOT_UNREADABLE"]
    for name in (STAGED_B_WITH_A_S_LATCH, STAGED_BOOTDEV_1):
        machine = bf.arrival_of(name).machine
        assert machine.ram[C["FLOPPY_WP_LATCH"] + 1] == 0      # drive B:'s own latch clear on both: only A:'s differs


# ---- (UD2) GETBPB'S AND MEDIACH'S STAGINGS (R-UD-7) AND THE ROM'S BUGS THEY SHOW (R-UD-11) -----------------------------------
RECORD_BYTES = 1 << C["DRIVE_BPB_SHIFT"]
B_S_RECORD = C["DRIVE_BPB_RECORDS"] + RECORD_BYTES


def _record(ram, drive=0):
    at = C["DRIVE_BPB_RECORDS"] + drive * RECORD_BYTES
    return ram[at:at + RECORD_BYTES]


def _word(record, offset):
    return struct.unpack_from(">h", record, offset)[0]


def _left(name):
    return bf.the_rom_s(name).slice.machine.ram


def _apart(one, other):
    return {at for at, (a, b) in enumerate(zip(one, other)) if a != b}


def test_each_getbpb_staging_lays_only_what_it_names_and_is_labelled():
    base = bf.arrival_of(LOGIN)
    sp = base.machine.registers["isp"]
    assert len(bf.critical_handler("IGNORE")) == bf.CRITICAL_HANDLER_BYTES
    handler = set(range(bf.CRITICAL_HANDLER_AT, bf.CRITICAL_HANDLER_AT + bf.CRITICAL_HANDLER_BYTES))
    assert not any(base.machine.ram[min(handler):max(handler) + 1])        # free RAM where the handler is laid
    etv_critic = set(range(C["SYSVAR_ETV_CRITIC"], C["SYSVAR_ETV_CRITIC"] + boot.LONG_BYTES))
    for name, spec in bf.B4_ARRIVALS.items():
        if not isinstance(spec, bf.StagedGetbpb):
            continue
        arrival = bf.arrival_of(name)
        assert bf.STAGED_B4_LABEL in arrival.machine.label and arrival.machine.registers == base.machine.registers
        laid = (({sp + boot.LONG_BYTES + 1} if spec.drive is not None else set())
                | ({C["FLOPPY_WP_LATCH"]} if spec.latch else set())
                | (handler | etv_critic if spec.handler else set()))
        assert _apart(arrival.machine.ram, base.machine.ram) <= laid and (laid == set()) == (arrival.machine.ram == base.machine.ram)
        sector = bf.boot_launch.disk(bf.boot_launch.BLANK).image[:bf.SECTOR_BYTES]
        assert (arrival.boot_sector is None) == (not spec.fields) == (not arrival.writable)
        if spec.fields:
            assert _apart(arrival.boot_sector, sector) <= {at + step for at in spec.fields for step in (0, 1)}


def test_each_mediach_staging_lays_only_what_it_names_for_the_drive_asked():
    base = bf.arrival_of(MEDIACH_FIRST)
    sp, drive = base.machine.registers["isp"], 0
    assert struct.unpack_from(">h", base.machine.ram, sp + boot.LONG_BYTES)[0] == drive
    for name, spec in bf.B4_ARRIVALS.items():
        if not isinstance(spec, bf.StagedMediach):
            continue
        arrival = bf.arrival_of(name)
        assert bf.STAGED_B4_LABEL in arrival.machine.label and arrival.machine.registers == base.machine.registers
        asked = drive if spec.drive is None else spec.drive
        laid = (({sp + boot.LONG_BYTES + 1} if spec.drive is not None else set())
                | ({C["FLOPPY_MEDIA_MODE"] + asked} if spec.mode is not None else set())
                | ({C["FLOPPY_WP_SEEN"] + asked} if spec.seen else set())
                | (set(range(harness.addrs.SYSVAR_HZ_200, harness.addrs.SYSVAR_HZ_200 + 4)) if spec.clock is not None else set()))
        assert _apart(arrival.machine.ram, base.machine.ram) <= laid


def test_the_log_in_builds_the_record_and_copies_the_latch():
    record, sector = _record(_left(LOGIN)), bf.boot_launch.disk(bf.boot_launch.BLANK).image
    assert _word(record, 0) == struct.unpack_from("<h", sector, C["BOOT_BPS_AT"])[0]
    assert _word(record, C["DRIVE_BPB_SPT"]) == struct.unpack_from("<h", sector, C["BOOT_SPT_AT"])[0]
    serial = slice(harness.addrs.BOOT_SERIAL_AT, harness.addrs.BOOT_SERIAL_AT + harness.addrs.BOOT_SERIAL_BYTES)
    assert record[C["DRIVE_BPB_SERIAL"]:C["DRIVE_BPB_SERIAL"] + harness.addrs.BOOT_SERIAL_BYTES] == sector[serial]
    for name, copied, mode in ((LOGIN, 0, 0), (GETBPB_LATCH, bf.LATCH_SET, C["FLOPPY_MEDIA_MAYBE"])):
        ram = _left(name)
        assert (ram[C["FLOPPY_WP_SEEN"]], ram[C["FLOPPY_MEDIA_MODE"]]) == (copied, mode), name


def test_single_sided_the_cylinder_is_one_track():
    record = _record(_left(SINGLE_SIDED))
    assert _word(record, C["DRIVE_BPB_SIDES"]) == bf.ONE_SIDE
    assert _word(record, C["DRIVE_BPB_CYLINDER"]) == _word(record, C["DRIVE_BPB_SPT"])
    assert _record(_left(SINGLE_SIDED)) != _record(_left(LOGIN))


def test_the_reserved_and_fat_counts_are_unread_bug_2_kept():
    """BUG 2: a boot sector naming 2 reserved sectors and 1 FAT builds the SAME record as the capture's (1 and 2)."""
    assert _record(_left(RESERVED_AND_FATS)) == _record(_left(LOGIN))
    assert bf.arrival_of(RESERVED_AND_FATS).boot_sector != bf.boot_launch.disk(bf.boot_launch.BLANK).image[:bf.SECTOR_BYTES]


def test_0_or_negative_bytes_a_sector_or_0_sectors_a_cluster_answers_0_with_no_record():
    """`ble` / `bgt`: a bytes-a-sector word read SIGNED ($ffff is -1: answered 0, as 0 is)."""
    for name in (ZERO_BPS, NEGATIVE_BPS, ZERO_SPC):
        assert not any(_record(_left(name))), name


def test_0_sectors_a_track_takes_the_zero_divide_after_the_geometry_stores_bug_3_kept():
    """BUG 3: the last `divs.w` by sides x spt (0) is unguarded — the run stops at vector 5's handler, the record's
    fields before it stored (the geometry among them) and the track count after it not."""
    arrival, rom = bf.arrival_of(ZERO_SPT), bf.the_rom_s(ZERO_SPT).slice
    assert rom.stop == arrival.returns_to == struct.unpack_from(">I", arrival.machine.ram, bf.ZERO_DIVIDE_VECTOR)[0] & boot.BUS
    record, logged_in = _record(rom.machine.ram), _record(_left(LOGIN))
    assert record[:C["DRIVE_BPB_TRACKS"]] == logged_in[:C["DRIVE_BPB_TRACKS"]]
    assert _word(record, C["DRIVE_BPB_TRACKS"]) == 0 != _word(logged_in, C["DRIVE_BPB_TRACKS"])
    assert (_word(record, C["DRIVE_BPB_SPT"]), _word(record, C["DRIVE_BPB_CYLINDER"])) == (0, 0)
    assert _word(record, C["DRIVE_BPB_HIDDEN"]) == _word(logged_in, C["DRIVE_BPB_HIDDEN"])
    assert not any(record[C["DRIVE_BPB_SERIAL"]:])


FS = layouts.parse_constants((bf.RECREATE / "include" / "gemdos" / "fs.h",))


def test_the_sector_count_is_divided_signed():
    """RQ-1 (review RUD2a): the cluster count's dividend `nsects - datrec` and the track count's `nsects`, each a word
    sign-extended (`ext.l / divs.w`): fewer sectors than the data start leave a NEGATIVE cluster count; $9000 sectors a
    negative track count too."""
    short, negative = _record(_left(SHORT_NSECTS)), _record(_left(NEGATIVE_NSECTS))
    assert _word(short, FS["BPB_NUMCL"]) < 0 <= _word(short, C["DRIVE_BPB_TRACKS"])
    assert _word(negative, FS["BPB_NUMCL"]) < 0 and _word(negative, C["DRIVE_BPB_TRACKS"]) < 0


def test_an_overflowing_divide_leaves_its_dividend_bug_3_kept():
    """BUG 3's second half: -32768 sectors over a cylinder of 1 x -1 overflows `divs.w` — D0 left as it was, the track
    count stored its low word, -32768."""
    record = _record(_left(DIVS_OVERFLOW))
    assert _word(record, C["DRIVE_BPB_CYLINDER"]) == -1
    assert _word(record, C["DRIVE_BPB_TRACKS"]) == struct.unpack(">h", struct.pack(">H", bf.OVERFLOWING_NSECTS))[0]


ROM_AFTER_THE_TRACKS_DIVIDE = 0xfc111a  # past the ROM's `divs.w 22(a5),d0` ($fc1116): the PC its zero divide stacks
DIVS_W, DIVS_W_MASK = 0x81c0, 0xf1c0    # `divs.w <ea>,dN`
EA_MODE_SHIFT, EA_MODE_MASK = 3, 7
DIVS_LENGTH = {2: boot.WORD_BYTES, 5: 2 * boot.WORD_BYTES}      # by its effective address's mode: (An), (d16,An)


def _after_our_last_divs():
    """The address after the last `divs.w` of our Getbpb (the track count's), read off the product."""
    product = bf.product()
    start = product.symbols[bf.UPPER_PORTED[bf.GETBPB]] - product.base
    end = product.symbols[bf.UPPER_PORTED[bf.MEDIACH]] - product.base
    at = max(at for at in range(start, end, boot.WORD_BYTES)
             if struct.unpack_from(">H", product.code, at)[0] & DIVS_W_MASK == DIVS_W)
    mode = struct.unpack_from(">H", product.code, at)[0] >> EA_MODE_SHIFT & EA_MODE_MASK
    return product.base + at + DIVS_LENGTH[mode]


def _stacked(shore, stop):
    return struct.unpack_from(">HI", shore.slice.machine.ram, stop)


def test_the_zero_divide_s_live_frames_are_held_but_each_shore_s_stacked_pc():
    """RQ-2 (review RUD2a): stopped at the trap, the frames over the stop SP are LIVE — the exception frame and Getbpb's
    own — held byte for byte; only the stacked PC is each shore's code: the ROM's past its `divs.w`, ours past ours."""
    rom, mine = bf.the_rom_s(ZERO_SPT), bf.ours(ZERO_SPT)
    stop, entry_sp = rom.slice.machine.registers["isp"], bf.arrival_of(ZERO_SPT).machine.registers["isp"]
    lo, _hi = bf.frames(entry_sp, bf.GETBPB)
    pc = stop + bf.TRAP_FRAME_PC
    assert lo < stop < entry_sp and bf.dead_spans(ZERO_SPT, stop) == ((lo, stop), (pc, pc + boot.LONG_BYTES))
    assert _stacked(rom, stop)[1] == ROM_AFTER_THE_TRACKS_DIVIDE and _stacked(mine, stop)[1] == _after_our_last_divs()
    assert _stacked(rom, stop)[0] == _stacked(mine, stop)[0]
    assert bf.differences(ZERO_SPT, rom, mine) == []
    for at in (stop, entry_sp - 1):     # the stacked SR, the top of Getbpb's frame: each named
        found = bf.differences(ZERO_SPT, rom, _with_ram(mine, at))
        assert found == [f"ram, first at {at:#x}"]


def _handed(name):
    ram = _left(name)
    count = struct.unpack_from(">H", ram, bf.CRITICAL_HANDLER_AT + bf.CRITICAL_HANDLER_COUNT)[0]
    return count, struct.unpack_from(">I", ram, bf.CRITICAL_HANDLER_AT + bf.CRITICAL_HANDLER_ARGS)[0]


def test_retry_reads_again_and_ignore_counts_as_success_bug_5_kept():
    """BUG 5: RETRY reads B: again (two Floprds, the handler asked twice: its count 1 after its first answer), then
    IGNORE (0) is taken for a read — B:'s record built from the stale buffer, its address answered; an error answers 0."""
    assert PINS[RETRY_IGNORE][2] == B_S_RECORD and any(_record(_left(RETRY_IGNORE), 1))
    assert PINS[RETRY_ERROR][2] == 0 and not any(_record(_left(RETRY_ERROR), 1))
    for name in CRITICAL_ROWS:
        assert _handed(name)[0] == 1 and PINS[name][3] == (bf.FLOPRD, bf.FLOPRD)


def test_the_critical_handler_is_handed_the_error_as_a_word_bug_12_kept():
    """BUG 12: the error is pushed as a WORD, the drive's word right under it — the long the handler is handed is
    (Floprd's error) << 16 | the drive (a long push would leave the error's own low word there)."""
    for name in CRITICAL_ROWS:
        _count, handed = _handed(name)
        assert handed & 0xffff == 1 and handed >> 16 & WORD_SIGN, (name, hex(handed))


def test_mediach_answers_its_word_with_the_elapsed_time_s_high_word_and_the_mode_sign_extended_bugs_11_and_9_kept():
    assert PINS[CLOCK_BEHIND][2] == 0xffff0000          # `clr.w d0` of a negative elapsed time (bug 11)
    assert PINS[MODE_PAST.format(mode=0)][2] == CLOCK_PAST_HIGH_WORD        # ...and of one past the delay
    assert PINS[MODE_FF_PAST][2] & 0xffff == 0xffff     # `ext.w` of the mode byte $ff (bug 9's answer)
    assert PINS[MODE_CHANGED][2] == harness.addrs.MEDIACH_CHANGED and PINS[NO_SUCH_DRIVE][2] == C["MEDIACH_UNKNOWN_DRIVE"] & 0xffffffff


def test_the_delay_is_reached_at_exactly_its_ticks():
    """`cmp.l $2a46,d0 / bge`: an elapsed time EQUAL to the delay answers the mode (1 laid) with no high word, where
    `clr.w d0` would answer 0 — the clock laid is the delay hdv_init set."""
    arrival = bf.arrival_of(CLOCK_AT_THE_DELAY)
    assert struct.unpack_from(">I", arrival.machine.ram, C["FLOPPY_MEDIA_DELAY"])[0] == C["FLOPPY_MEDIA_DELAY_TICKS"]
    assert PINS[CLOCK_AT_THE_DELAY][2] == C["FLOPPY_MEDIA_MAYBE"]


def test_the_latch_copy_marks_the_mode_maybe():
    for name in (SEEN, SEEN_PAST):
        assert _left(name)[C["FLOPPY_MEDIA_MODE"]] == C["FLOPPY_MEDIA_MAYBE"], name
    assert _left(MEDIACH_FIRST)[C["FLOPPY_MEDIA_MODE"]] == 0


def test_mediach_reads_the_asked_drive_s_latch_copy_and_marks_its_mode():
    """RQ-1 (review RUD2a): drive 1 asked, B:'s latch copy alone set — B:'s mode MAYBE, A:'s left."""
    before, ram = bf.arrival_of(DRIVE_1_SEEN).machine.ram, _left(DRIVE_1_SEEN)
    assert before[C["FLOPPY_WP_SEEN"]] == 0 and before[C["FLOPPY_WP_SEEN"] + 1] == bf.LATCH_SET
    assert ram[C["FLOPPY_MEDIA_MODE"] + 1] == C["FLOPPY_MEDIA_MAYBE"]
    assert ram[C["FLOPPY_MEDIA_MODE"]] == before[C["FLOPPY_MEDIA_MODE"]]


def test_behind_the_stamp_the_elapsed_time_is_compared_signed_the_mode_unread():
    """RQ-1 (review RUD2a): the clock behind the stamp is a NEGATIVE elapsed time, under the delay (`cmp.l / bge`): the
    `clr.w` arm answers $ffff0000, not the mode laid (1)."""
    assert bf.arrival_of(MODE_BEHIND).machine.ram[C["FLOPPY_MEDIA_MODE"]] == C["FLOPPY_MEDIA_MAYBE"]
    assert PINS[MODE_BEHIND][2] == 0xffff0000


# ---- (UD3a) RWABS'S AND CHECKMEDIA'S STAGINGS (R-UD-7) AND THE ROM'S BUGS THEY SHOW (R-UD-11) --------------------------------
def test_each_rwabs_staging_lays_only_what_it_names_and_is_labelled():
    base = bf.arrival_of(RWABS_FIRST)
    sp = base.machine.registers["isp"]
    assert base.machine.registers["isp"] == RWABS_ARRIVAL_SP
    assert struct.unpack_from(">HIHHH", base.machine.ram, sp + boot.LONG_BYTES) == (0, 0x7bc4, 1, 11, 0)   # (read off B4)
    handler = set(range(bf.CRITICAL_HANDLER_AT, bf.CRITICAL_HANDLER_AT + bf.CRITICAL_HANDLER_BYTES))
    assert not any(base.machine.ram[min(handler):max(handler) + 1])        # free RAM where the handler is laid (NIT-5)
    etv_critic = set(range(C["SYSVAR_ETV_CRITIC"], C["SYSVAR_ETV_CRITIC"] + boot.LONG_BYTES))
    clock = set(range(harness.addrs.SYSVAR_HZ_200, harness.addrs.SYSVAR_HZ_200 + boot.LONG_BYTES))
    sector = bf.boot_launch.disk(bf.boot_launch.BLANK).image[:bf.SECTOR_BYTES]

    def argument(name, length):
        at = sp + C[name] - boot.LONG_BYTES
        return set(range(at, at + length))

    for name, spec in bf.B4_ARRIVALS.items():
        if not isinstance(spec, bf.StagedRwabs):
            continue
        arrival = bf.arrival_of(name)
        assert bf.STAGED_B4_LABEL in arrival.machine.label and arrival.machine.registers == base.machine.registers
        drive = 0 if spec.drive is None else spec.drive
        laid = ((argument("RWABS_FLAG", boot.WORD_BYTES) if spec.flag is not None else set())
                | (argument("RWABS_BUFFER", boot.LONG_BYTES) if spec.null else set())
                | (argument("RWABS_COUNT", boot.WORD_BYTES) if spec.count is not None else set())
                | (argument("RWABS_DRIVE", boot.WORD_BYTES) if spec.drive is not None else set())
                | (set(range(C["SYSVAR_NFLOPS"], C["SYSVAR_NFLOPS"] + boot.WORD_BYTES)) if spec.nflops is not None else set())
                | ({C["FLOPPY_MEDIA_MODE"] + drive} if spec.mode is not None else set())
                | ({C["FLOPPY_WP_LATCH"] + drive} if spec.latch else set())
                | (clock if spec.clock is not None else set())
                | (handler | etv_critic if spec.handler else set()))
        assert laid and _apart(arrival.machine.ram, base.machine.ram) <= laid, name
        assert (arrival.boot_sector is None) == (spec.serial is None) == (not arrival.writable), name
        if spec.serial is not None:
            assert _apart(arrival.boot_sector, sector) == {harness.addrs.BOOT_SERIAL_AT + spec.serial}, name


def test_a_null_buffer_makes_the_count_s_low_byte_the_drive_s_mode_and_moves_nothing_bug_9_kept():
    for count in (2, 3):
        name = RWABS_NULL.format(count=count)
        assert _left(name)[C["FLOPPY_MEDIA_MODE"]] == count and PINS[name][2:] == (0, ()), name


def test_a_null_buffer_on_drive_b_lays_b_s_mode_and_leaves_a2_the_drive():
    """(review RUD3a's RQ-3) the ROM's `movea.w 18(a6),a2`: A2 the drive sign-extended at the return — 1 on drive B:,
    where the caller's A2 is not (so a NULL arm that never writes A2 differs on a held register) — B:'s mode the count's
    low byte, A:'s left."""
    arrival, rom = bf.arrival_of(RWABS_NULL_ON_B), bf.the_rom_s(RWABS_NULL_ON_B).slice.machine
    assert arrival.machine.registers["a2"] != 1 and rom.registers["a2"] == 1
    assert rom.ram[C["FLOPPY_MEDIA_MODE"] + 1] == 2
    assert rom.ram[C["FLOPPY_MEDIA_MODE"]] == arrival.machine.ram[C["FLOPPY_MEDIA_MODE"]]
    assert PINS[RWABS_NULL_ON_B][2:] == (0, ())


def test_no_drive_or_no_such_drive_answers_before_the_buffer_is_read():
    assert PINS[RWABS_NO_FLOPS][2] == C["RWABS_NO_DRIVES"] & 0xffffffff
    assert PINS[RWABS_NO_SUCH_DRIVE][2] == C["MEDIACH_UNKNOWN_DRIVE"] & 0xffffffff


def test_a_negative_flag_is_compared_signed_the_media_check_made():
    """(review RUD3a's RQ-2) `cmpi.w #2,8(a6) / bge`: the flag $fffe is -2, under 2 — the media check made, mode 2 answers
    E_CHNG, nothing read (an unsigned compare would read: the flag's bit 0 is clear)."""
    assert PINS[RWABS_NEGATIVE_FLAG][2:] == (E_CHNG, ())
    assert _left(RWABS_NEGATIVE_FLAG)[C["FLOPPY_MEDIA_MODE"]] == harness.addrs.MEDIACH_CHANGED


def test_flag_2_reads_without_the_media_check_and_leaves_the_mode():
    assert _left(RWABS_FLAG_2)[C["FLOPPY_MEDIA_MODE"]] == harness.addrs.MEDIACH_CHANGED
    assert PINS[RWABS_FLAG_2][2:] == (0, (bf.FLOPRD,)) and RWABS_ROWS[RWABS_FLAG_2].lower_sps == (FLOPRW_S_FLOPRD_SP,)
    assert (PINS[RWABS_CHANGED][2], PINS[RWABS_CHANGED][3]) == (E_CHNG, ())     # (below flag 2 the same mode: E_CHNG)


def test_mediach_s_high_word_is_dropped_by_rwabs_s_sign_extension():
    """Mediach answers `$10000 | mode` past the delay (bug 11); checkmedia's `clr.w` leaves the high word, Rwabs's
    `ext.l` drops it: mode 0 reads."""
    assert PINS[MODE_PAST.format(mode=0)][2] == CLOCK_PAST_HIGH_WORD and PINS[RWABS_PAST][2:] == (0, (bf.FLOPRD,))


def test_the_boot_sector_re_read_clears_the_mode_unless_the_latch_copied_is_set():
    """MAYBE (mode 1, the clock past): checkmedia reads the boot sector; the record's serial — the latch copied into its
    copy, the mode cleared where the byte copied is clear, kept where it is set."""
    for name, mode, copy in ((RWABS_SAME_SERIAL, 0, 0), (RWABS_LATCHED, C["FLOPPY_MEDIA_MAYBE"], bf.LATCH_SET)):
        ram = _left(name)
        assert (ram[C["FLOPPY_MEDIA_MODE"]], ram[C["FLOPPY_WP_SEEN"]]) == (mode, copy), name


def test_another_serial_s_first_or_last_byte_answers_e_chng_the_mode_left():
    for at in SERIAL_BYTES:
        name = RWABS_SERIAL.format(at=at)
        assert PINS[name][2] == E_CHNG and _left(name)[C["FLOPPY_MEDIA_MODE"]] == C["FLOPPY_MEDIA_MAYBE"], name


def test_checkmedia_s_retry_reads_again_ignore_compares_the_buffer_left_an_error_answers_it_bug_5_kept():
    """Drive B: empty: checkmedia's read fails, RETRY reads again (two Floprds of its own), IGNORE counts as read and
    compares whatever the buffer holds against B:'s record — another serial: E_CHNG; an error is the answer."""
    assert [PINS[RWABS_CHECKMEDIA_CRITICAL.format(second=second)][2] for second in bf.CRITICAL_ANSWERS] == [E_CHNG, AN_ERROR]


RWABS_S_CHECKMEDIA_SP = RWABS_ARRIVAL_SP - 0x14   # Rwabs's `bsr`: its link and saves (16), the return
FLOPRW_S_CHECKMEDIA_SP = 0x14d0         # floprw's `bsr.w $fc11e4` ($fc14ca), under its own frame (measured)


def test_floprw_s_retry_reaches_checkmedia_through_its_jump_under_our_rwabs():
    """floprw's critical RETRY (`$fc14ca`) calls checkmedia: the ROM's Rwabs reaches it twice (its own call, then
    floprw's); ours once through the jump laid at `$fc11e4` — our Rwabs calls ours by name — at floprw's depth."""
    name = RWABS_FLOPRW_CRITICAL.format(second="IGNORE")
    arrival = bf.arrival_of(name)
    rom = bf.lower_arrivals(arrival, entries=(bf.CHECKMEDIA,))
    ours = bf.lower_arrivals(arrival, laid=boot.overlays(*bf.pieces()), entries=(bf.CHECKMEDIA,))
    assert [call.sp for call in rom] == [RWABS_S_CHECKMEDIA_SP, FLOPRW_S_CHECKMEDIA_SP]
    assert [call.sp for call in ours] == [FLOPRW_S_CHECKMEDIA_SP] and ours[0] == rom[1]


@pytest.fixture(scope="module")
def login_call():
    return LOGIN, bf.the_rom_s(LOGIN), bf.ours(LOGIN)


def _with_ram(shore, at):
    machine = shore.slice.machine
    ram = bytearray(machine.ram)
    ram[at] ^= 1
    return shore._replace(slice=shore.slice._replace(machine=machine._replace(ram=bytes(ram))))


@pytest.mark.parametrize("where", ("the record", "just under the frames"))
def test_a_b4_call_s_byte_outside_its_frames_changed_alone_is_named(login_call, where):
    name, rom, mine = login_call
    sp = bf.arrival_of(name).machine.registers["isp"]
    at = C["DRIVE_BPB_RECORDS"] if where == "the record" else sp - bf.B4_CALL_FRAMES[bf.GETBPB] - 1
    found = bf.differences(name, rom, _with_ram(mine, at))
    assert len(found) == 1 and found[0] == f"ram, first at {at:#x}"


def test_a_b4_call_s_byte_inside_its_frames_changed_is_not_held(login_call):
    name, rom, mine = login_call
    sp = bf.arrival_of(name).machine.registers["isp"]
    assert bf.differences(name, rom, _with_ram(mine, sp - bf.B4_CALL_FRAMES[bf.GETBPB])) == []


def test_a_b4_call_s_fdc_ledger_or_disk_changed_alone_is_named(login_call):
    name, rom, mine = login_call
    fewer = mine._replace(slice=mine.slice._replace(fdc_events=mine.slice.fdc_events[:-1]))
    assert bf.differences(name, rom, fewer) == ["fdc_events: the ROM's and ours differ"]
    disk = bytearray(mine.images[0])
    disk[0] ^= 1
    assert bf.differences(name, rom, mine._replace(images=(bytes(disk), *mine.images[1:]))) == [
        "images: the disks the two shores left differ"]


# ---- EACH NEW SURFACE CHANGED ALONE IS NAMED --------------------------------------------------------------------------------------
def _with_registers(shore, **registers):
    machine = shore.slice.machine
    return shore._replace(slice=shore.slice._replace(machine=machine._replace(registers={**machine.registers, **registers})))


@pytest.fixture(scope="module")
def summed_call():
    return CAPTURE_BOOT, bf.the_rom_s(CAPTURE_BOOT), bf.ours(CAPTURE_BOOT)


@pytest.mark.parametrize("register", ("d0", "d1", "a0", "a1", "sr"))
def test_a_held_register_changed_alone_is_named(summed_call, register):
    name, rom, mine = summed_call
    changed = _with_registers(mine, **{register: mine.slice.machine.registers[register] ^ 0x10})
    found = bf.differences(name, rom, changed)
    assert len(found) == 1 and found[0].startswith("registers") and f"'{register}'" in found[0]


@pytest.mark.parametrize("field", ("sp", "saved", "entry", "count"))
def test_a_lower_arrival_changed_alone_is_named(summed_call, field):
    name, rom, mine = summed_call
    first = mine.lower[0]
    if field == "count":
        lower = mine.lower[:-1]
    elif field == "saved":
        lower = (first._replace(saved=(first.saved[0] ^ 1, *first.saved[1:])), *mine.lower[1:])
    else:
        lower = (first._replace(**{field: getattr(first, field) ^ 2}), *mine.lower[1:])
    found = bf.differences(name, rom, mine._replace(lower=lower))
    assert len(found) == 1 and found[0].startswith("lower arrivals")


# ---- THE FORM (R-UD-14) AND THE ROM'S UPPER TEXT NEVER RUN --------------------------------------------------------------------
LINK_A6 = 0x4e56
MOVEM_L_TO_PREDECREMENT = 0x48e7


def test_each_upper_entry_of_ours_begins_with_the_rom_s_own_link():
    """R-UD-14 "Accept the form": a C function IS the entry, its first instruction the ROM's own `link a6` (hdv_boot's
    `movem.l d6-d7,-(sp)` after it) — the bytes the ROM's entry begins with, read off our product and off the ROM."""
    product = bf.product()
    for entry, length in ((bf.HDV_INIT, 4), (bf.HDV_BOOT, 8), (bf.GETBPB, 8), (bf.MEDIACH, 8), (bf.CHECKMEDIA, 8),
                          (bf.RWABS, 8)):          # (UD2, UD3a: link + movem)
        symbol = bf.UPPER_PORTED[entry]
        at = product.symbols[symbol] - product.base
        assert product.code[at:at + length] == bytes(harness.BASE_IMAGE[entry:entry + length])
        assert struct.unpack_from(">H", product.code, at)[0] == LINK_A6
    at = product.symbols[bf.UPPER_PORTED[bf.HDV_BOOT]] - product.base
    assert struct.unpack_from(">H", product.code, at + 4)[0] == MOVEM_L_TO_PREDECREMENT


UPPER_NEVER_RUN = tuple(span for span in bf.NEVER_RUN if span[0] in {entry + bf.STUB_BYTES for entry in bf.UPPER_PORTED})
RTS = 0x4e75


@pytest.mark.parametrize("span", UPPER_NEVER_RUN, ids=lambda span: f"{span[0]:#x}")
def test_an_upper_call_of_ours_that_runs_the_rom_s_upper_text_is_refused_by_name(span):
    """Our hdv_init's first instruction made a `jmp` to the span's `rts` (straight back to our caller, the thunk's): the
    run executed the ROM's upper text, refused by name."""
    assert len(UPPER_NEVER_RUN) == len(bf.UPPER_PORTED)
    product = bf.product()
    target = next(word for word in range(span[0], span[1], 2) if struct.unpack_from(">H", harness.BASE_IMAGE, word)[0] == RTS)
    at = product.symbols[bf.UPPER_PORTED[bf.HDV_INIT]] - product.base
    code = product.code[:at] + struct.pack(">HI", bf.JMP_ABSOLUTE_LONG, target) + product.code[at + 6:]
    with pytest.raises(boot.Refused, match=rf"executed the ROM's driver text .*\[{span[0]:#x}, {span[1]:#x}\)"):
        bf.ours("hdv_init, the capture's drives, COLD", code=code)
