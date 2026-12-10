"""THE FLOPPY'S UPPER DRIVER HELD (D4 UD1, `test/boot_floppy.py`): our hdv_init `$fc0f44` and hdv_boot `$fc1560` in C,
against the ROM's own, each call priced on the WHOLE call at its arrival (R-UD-6: the lower driver's calls inside it ours
under ours, R-UD-3) and on the upper driver's own cycles, both under the bar. Held here: every arrival on every surface —
EVERY register (no scratch named: R-UD-4's mask is empty), the stack above the chain's floor, every ledger, the chip,
the disks, and the lower driver's arrivals (where its frames land, and the caller's registers it saves at `$a28`); the
R-UD-7 / R-UD-15 stagings laid as labelled and their answers the ROM's (its bugs kept, R-UD-11 — bug 10 held by
R-UD-15's row); the form R-UD-14 rules (each entry the ROM's own `link`); a run into the ROM's upper text refused by
name; and each new surface changed alone named."""
import struct

import pytest

import harness

import boot
import boot_floppy as bf
import boot_late

BAR = 1.10
C = bf.CONSTANTS
CHAIN_FLOOR = 0x74ff                    # the chain holds the BIOS stack byte for byte below it (`boot_chain`)
NAMES = tuple(bf.UPPER_ARRIVALS)
HDV_BOOT_ARRIVAL_SP = 0x7552            # B6's `jsr (a0)` through `hdv_boot` ($fc0548): the BIOS stack's depth there
HDV_INIT_ARRIVAL_SP = HDV_BOOT_ARRIVAL_SP - 16   # ...hdv_boot's frame (12) and the thunk's return below it
PROBE_ARRIVAL_SP = 0x751c               # each probe's arrival: hdv_init's frame and pushes (`B6_LAST_PROBE_FRAMES`)
FLOPRD_ARRIVAL_SP = 0x7532              # Floprd's arrival: hdv_boot's pushes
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
    depths = {bf.PROBE: PROBE_ARRIVAL_SP, bf.FLOPRD: FLOPRD_ARRIVAL_SP}
    assert all(arrival.sp == depths[arrival.entry] for arrival in rom.lower)


@pytest.mark.parametrize("name", NAMES)
def test_the_upper_call_arrives_at_the_rom_s_depth_above_the_chain_s_floor(name):
    sp = bf.arrival_of(name).machine.registers["isp"]
    assert sp == (HDV_INIT_ARRIVAL_SP if bf.entry_of(name) == bf.HDV_INIT else HDV_BOOT_ARRIVAL_SP)
    assert bf.frames(sp) == (CHAIN_FLOOR, sp)


def test_every_call_is_priced_whole_and_upper_own_under_the_bar():
    """R-UD-6: the whole call and the upper driver's own, each (ours, the ROM's) pinned and under the bar; hdv_boot's
    thunk, both run, the rest beside them."""
    for name in NAMES:
        priced = bf.priced(name)
        own, upper = PINS[name][:2]
        assert (priced.own, priced.upper) == (own, upper), name
        assert own[0] / own[1] <= BAR and upper[0] / upper[1] <= BAR, name
        assert priced.rest == (HDV_BOOT_THUNK_CYCLES if bf.entry_of(name) == bf.HDV_BOOT else 0), name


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
    for entry, symbol, length in ((bf.HDV_INIT, bf.UPPER_PORTED[bf.HDV_INIT], 4), (bf.HDV_BOOT, bf.UPPER_PORTED[bf.HDV_BOOT], 8)):
        at = product.symbols[symbol] - product.base
        assert product.code[at:at + length] == bytes(harness.BASE_IMAGE[entry:entry + length])
        assert struct.unpack_from(">H", product.code, at)[0] == LINK_A6
    at = product.symbols[bf.UPPER_PORTED[bf.HDV_BOOT]] - product.base
    assert struct.unpack_from(">H", product.code, at + 4)[0] == MOVEM_L_TO_PREDECREMENT


UPPER_NEVER_RUN = tuple(span for span in bf.NEVER_RUN if span[0] in (bf.HDV_INIT + bf.STUB_BYTES, bf.HDV_BOOT + bf.STUB_BYTES))
RTS = 0x4e75


@pytest.mark.parametrize("span", UPPER_NEVER_RUN, ids=lambda span: f"{span[0]:#x}")
def test_an_upper_call_of_ours_that_runs_the_rom_s_upper_text_is_refused_by_name(span):
    """Our hdv_init's first instruction made a `jmp` to the span's `rts` (straight back to our caller, the thunk's): the
    run executed the ROM's upper text, refused by name."""
    assert len(UPPER_NEVER_RUN) == 2
    product = bf.product()
    target = next(word for word in range(span[0], span[1], 2) if struct.unpack_from(">H", harness.BASE_IMAGE, word)[0] == RTS)
    at = product.symbols[bf.UPPER_PORTED[bf.HDV_INIT]] - product.base
    code = product.code[:at] + struct.pack(">HI", bf.JMP_ABSOLUTE_LONG, target) + product.code[at + 6:]
    with pytest.raises(boot.Refused, match=rf"executed the ROM's driver text .*\[{span[0]:#x}, {span[1]:#x}\)"):
        bf.ours("hdv_init, the capture's drives, COLD", code=code)
