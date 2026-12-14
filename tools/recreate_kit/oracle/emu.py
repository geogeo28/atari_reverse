"""Oracle: execute one function of the program under test under Musashi's 68000 core (via liboracle.so).

Ground truth for the differential test. Same interface the rest of the harness expects:
``run(image, entry, regs) -> (final_image, writes, out_regs)``. The backend is the MAME
68000 core (kstenerud/Musashi), which is faithful to real 68000 behavior — unlike
Unicorn's ColdFire-derived core, which mis-handles byte memory read-modify-write.
"""
import contextlib
import ctypes
from pathlib import Path
from typing import NamedTuple, Optional, Union

import loader   # bound by recreate_kit.project.load() before this module is first imported
from recreate_kit import os_map    # the poked-input block + the pure overlap arithmetic below
from recreate_kit import project   # already imported: it is what bound `loader` above

if loader.IMAGE_SIZE is None:
    raise RuntimeError("emu was imported before recreate_kit.project.load(<recreate dir>): "
                       "loader.IMAGE_SIZE is unbound, so the stack constants below have no image "
                       "to derive from")

# ---- ROM MODE: the project binding that changes the map (TRAP_MODEL.md, "ROM mode") ----
# A ROM project runs the OPERATING SYSTEM's own functions in place, so its image is the 24-bit
# address space — a post-boot RAM snapshot at 0 and the ROM at its real base — rather than a .PRG at
# a load base. None on every .PRG project, and every arm below that reads it is dead there.
_cfg = project.current()
ROM_MODE = _cfg.rom is not None
ROM_BASE = _cfg.rom_base
ROM_BYTES = _cfg.rom.stat().st_size if ROM_MODE else 0
ROM_END = ROM_BASE + ROM_BYTES if ROM_MODE else 0

# The stack lives at the top of the image; derived from IMAGE_SIZE so growing the image moves
# it automatically. Two spans, named because their SUM is load-bearing: the band the diff drops is
# [STACK_TOP - STACK_GUARD_BYTES, STACK_TOP + STACK_SENTINEL_BYTES), and a .PRG project's stack sits
# exactly STACK_SENTINEL_BYTES below its image so that band ends AT the image and the second diff
# span is empty (see harness.DIFF_SPANS). Two bare 0x100s could drift apart silently.
STACK_SENTINEL_BYTES = 0x100    # headroom above A7 for the sentinel return slot
STACK_GUARD_BYTES = 0xF00       # ...and the scratch below it a call frame may use
#
# ...EXCEPT IN ROM MODE, where the top of the image is the I/O page and the ROM. A ROM project
# declares `stack_top` in its project.toml, a guarded band inside the machine's real RAM, and the
# same two spans are measured down from it — so a case, a diff exclusion and a stray-write check all
# read the same way in either mode.
STACK_TOP = _cfg.stack_top if ROM_MODE else loader.IMAGE_SIZE - STACK_SENTINEL_BYTES
STACK_GUARD_LO = STACK_TOP - STACK_GUARD_BYTES  # [STACK_GUARD_LO, STACK_BAND_HI): stack scratch, excluded from the diff

# ---- what the harness itself puts ABOVE A7, and which is therefore not a function's output ----
# `osh_run` plants the sentinel return address at A7 before the run, exactly as a `jsr` would, and a
# case stages a called function's arguments in the words above it (a project's `test/abi.py`
# FIRST_ARG = emu.STACK_TOP + SENTINEL_SLOT_BYTES is where that spelling lives).
SENTINEL_SLOT_BYTES = 4
# ...and how far above the sentinel slot that ARGUMENT AREA reaches. It belongs to the CALLEE, not
# to the case: an Alcyon/DRI C routine writes its own arguments back into the caller's frame
# (`move.l d0,8(a6)`, the write-to-`(sp)` first-argument idiom this workspace's ROMs and games are
# full of), so bytes a case never poked are stored there by the very function under test. Those
# stores are not hidden output — they are the frame the harness built being used as a frame — and
# they are unreproducible by the candidate, which is handed the same values as C arguments and has
# no emulated stack at all.
#
# TWENTY-FOUR BYTES, and the number is MEASURED rather than chosen — every project's suite run with
# this exemption removed, and the offsets of the writes it then reports collected. The deepest write
# NOTHING STAGED reaches +24..+27: a case that enters a routine MID-BODY declares a synthetic frame
# base above STACK_TOP so that A7 and A6 stand in the relation the routine's own `link` would have
# left them in (bubbleghost's `FRAME_DRAW_ROOM_A6 = emu.STACK_TOP + 0x20`, reproducing
# `link a6,#$ffe4`), and that frame's locals are then written by the routine under test. Its deeper
# locals at +28/+30 are covered by the case's own staging instead, which is why the measurement
# stops here; the widest argument list any case stages is narrower still, 20 bytes (bubbleghost's
# `vro_cpyfm` call at `test/test_frontend.py:517`).
#
# It is a measured FLOOR *and* a measured CEILING, pinned in both directions by
# test/test_stack_band.py: everything above it is COMPARED byte for byte, so widening it would drop
# real output from the diff and narrowing it would report a callee's own frame as masked output.
# (Before this constant existed the exemption stopped at the sentinel slot and every Alcyon callee's
# write-back read as masked output — 103 red cases in bubbleghost.)
STACK_ARGS_BYTES = 24
# ...and where the DROPPED band ENDS, which is exactly the top of that frame area. ONE FORMULA IN
# BOTH MODES: the machine stack grows DOWN from STACK_TOP, so nothing but the harness's own sentinel
# and a case's staged frame is ever written above it, and every byte past this belongs to the byte
# diff. A .PRG project's band used to close STACK_SENTINEL_BYTES (0x100) above the top, which
# dropped the image's last 228 bytes from every comparison for no reason but the arithmetic that
# placed the stack.
STACK_BAND_HI = STACK_TOP + SENTINEL_SLOT_BYTES + STACK_ARGS_BYTES
STACK_SCRATCH = 0x400     # bytes below STACK_TOP a call frame may legitimately use; a write in
                          # [STACK_GUARD_LO, STACK_TOP - STACK_SCRATCH) is program output, not stack
SENTINEL = 0x00000002     # even, mapped, never real code (code >= 0x10000): rts lands here

# The modeled Malloc heap base, mirroring include/os.h (shim.c bump-allocates from it). The
# mechanism — the key, the two entry points, the guards — is in ../README.md, "The Malloc arena is
# the one region a project places". It lives HERE rather than with the rest of the os.h mirror in
# harness.py because the guards below, which every emu.run() passes through whether a harness is
# involved or not, need it; harness.py serves it back under its own name.
OS_HEAP_BASE_DEFAULT = 0x20000
OS_HEAP_BASE = OS_HEAP_BASE_DEFAULT if _cfg.heap_base is None else _cfg.heap_base
# ---- the staged-file window: the map's OTHER per-project region ----
# The table's address, and the staging area a fixed distance above it. Resolved here rather than in
# harness.py for OS_HEAP_BASE's reason and one more of its own: the heap's CEILING is the table's
# address, so a project that moves the window moves the arena's ceiling with it, and emu is where
# that ceiling is resolved. harness.py serves both names back. The whole mechanism is in
# ../README.md, "The staged-file window is the second region a project places".
OS_FS_TABLE = os_map.OS_FS_TABLE_DEFAULT if _cfg.fs_base is None else _cfg.fs_base
OS_FS_STAGING = OS_FS_TABLE + os_map.OS_FS_STAGING_OFFSET


def fs_base_source():
    """Where the staged-file window's base came from, as a phrase naming the file to edit.

    Two spellings, for ``heap_base_source``'s reason: a project that never set the key has no
    `fs_base` line to go and change.
    """
    if _cfg.fs_base is None:
        return (f"`OS_FS_TABLE_DEFAULT` in tools/recreate_kit/include/os.h "
                f"(no `fs_base` in {_cfg.dir / project.CONFIG_NAME})")
    return f"`fs_base` in {_cfg.dir / project.CONFIG_NAME}"


# ...and where the arena must STOP. It grows upward without bound, and only its BASE was ever
# vetted, so a run that allocated past the staged-file table scribbled over it on both sides and
# compared equal. project.toml's optional `heap_limit` narrows the ceiling further, for a project
# whose free window ends below the table (its own scratch map, or a region its cases poke); the
# kit's own ceiling is the resolved OS_FS_TABLE and a project may only lower it, never raise it.
def resolve_heap_limit(configured):
    """The ceiling a project's ``heap_limit`` really buys: the kit's own, which it may only LOWER.

    A function rather than an expression so the clamp has a surface — the resolution runs once at
    import, from the bound project's config, and a project that raised the ceiling past the
    staged-file table would be granting itself exactly what the kit-wide limit exists to refuse.

    The kit's own ceiling is the RESOLVED table address, not os.h's default: a project that moved
    its window down moved the arena's ceiling down with it, and a clamp against the default would
    let the arena grow into the table the harness stages files into.
    """
    if configured is None:
        return OS_FS_TABLE
    return min(configured, OS_FS_TABLE)


HEAP_LIMIT = resolve_heap_limit(_cfg.heap_limit)


def heap_base_source():
    """Where the arena's base came from, as a phrase naming the file to edit.

    Two spellings, because a project that never set the key has no `heap_base` line to go and
    change: naming project.toml for a value it does not contain sends the reader looking for a key
    that is not there. harness.py's refusals format this rather than assuming the configured case.
    """
    if _cfg.heap_base is None:
        return (f"`OS_HEAP_BASE_DEFAULT` in tools/recreate_kit/include/os.h "
                f"(no `heap_base` in {_cfg.dir / project.CONFIG_NAME})")
    return f"`heap_base` in {_cfg.dir / project.CONFIG_NAME}"


def heap_limit_source():
    """...and where the ceiling came from, in the same two spellings."""
    if _cfg.heap_limit is None or _cfg.heap_limit >= OS_FS_TABLE:
        return f"the staged-file table (OS_FS_TABLE {OS_FS_TABLE:#x}, {fs_base_source()})"
    return f"`heap_limit` in {_cfg.dir / project.CONFIG_NAME}"

_DREG_NAMES = ("d0", "d1", "d2", "d3", "d4", "d5", "d6", "d7")
_AREG_NAMES = ("a0", "a1", "a2", "a3", "a4", "a5", "a6", "a7")

# What a run REPORTS BACK, in shim.c's OSH_OUT_REGS order: every data register, then A0..A6. A7 is
# excluded because it is the HARNESS's stack pointer, not the function's — run() forces it to
# STACK_TOP on entry and the rts pops the sentinel frame back off it, so its final value states the
# harness's own convention rather than anything the function computed; ``min_a7`` below is the one
# fact about it a case can use. Pinned against shim.c by test/test_reported_regs.py.
REPORTED_REGS = _DREG_NAMES + _AREG_NAMES[:-1]

_LIB = ctypes.CDLL(str(Path(__file__).resolve().parent / "build" / "liboracle.so"))


def _stale_oracle(sym, why):
    """The error for a liboracle.so that predates ``sym``. ``why`` says what is lost without it.

    liboracle.so is SHARED by every project and is rebuilt only by kit.mk's $(ORACLE) rule, which
    several consumers never reach (projects/buggyboy/remaster's Makefile, the standalone
    gen_image/bench/smoke scripts) — so a stale build is a normal state to be in, and a bare ctypes
    dlsym failure names neither the file nor the fix. Say both, the way harness.py does for the
    candidate's required ABI. One spelling, so every site names the same rebuild command.
    """
    return RuntimeError(
        f"the shared oracle is stale: liboracle.so exports no {sym}, {why} Rebuild it with "
        f"`make -C tools/recreate_kit oracle` — or from any project, `make oracle`.")


_u32p = ctypes.POINTER(ctypes.c_uint32)
_LIB.osh_run.argtypes = [ctypes.POINTER(ctypes.c_uint8), ctypes.c_uint32, ctypes.c_uint32,
                         _u32p, _u32p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
                         ctypes.c_uint32, _u32p]
_LIB.osh_run.restype = ctypes.c_int
_LIB.osh_num_writes.restype = ctypes.c_uint32
# shim.c's MAX_WRITES, mirrored — and CROSS-CHECKED against the .so below, the way OSH_OUT_REGS is.
# `logw` SATURATES rather than wrapping (`if (g_wn < MAX_WRITES) g_waddr[g_wn++] = a;`), so
# `osh_num_writes() >= MAX_WRITES` is the ledger sitting at its cap with every further event
# dropped uncounted. run() reports that per run; harness.differential refuses a comparison made
# against such a set. A drift here would be silent in the worst direction — a mirror set too HIGH
# disarms both — which is exactly why it is asked of the .so rather than kept by hand.
MAX_WRITES = 1 << 22
if not hasattr(_LIB, "osh_max_writes"):
    raise _stale_oracle(
        "osh_max_writes",
        "so the write ledger's cap cannot be read back, and a run whose write set was truncated at "
        "it could not be told from one that fit.")
_LIB.osh_max_writes.restype = ctypes.c_uint32
if _LIB.osh_max_writes() != MAX_WRITES:
    raise RuntimeError(
        f"liboracle.so caps its write ledger at {_LIB.osh_max_writes()} events but this emu.py "
        f"mirrors {MAX_WRITES} — the shim and its Python mirror have drifted, and a truncated write "
        f"set would be reported as a complete one. Rebuild with `make -C tools/recreate_kit oracle`.")
_LIB.osh_write_addrs.restype = _u32p
_LIB.osh_unmodeled.restype = ctypes.c_uint32
_LIB.osh_terminated.restype = ctypes.c_int
if not hasattr(_LIB, "osh_final_pc"):
    raise _stale_oracle("osh_final_pc", "so a run given a checkpoint (`stop_pc`) cannot say whether it "
                                        "stopped there or returned first.")
_LIB.osh_final_pc.restype = ctypes.c_uint32
_LIB.osh_min_a7.restype = ctypes.c_uint32
_LIB.osh_heap.restype = ctypes.c_uint32
_LIB.osh_malloc_count.restype = ctypes.c_uint32
def install_heap_base(lib, symbol, base, on_missing):
    """Install the configured Malloc arena base into ONE shared object. Returns whether it did.

    Both sides need this and neither can do it for the other: the oracle and the candidate are two
    objects in one process, told separately from the one value project.toml configured (see "The
    Malloc arena is the one region a project places" in ../README.md). The shape is the same, so it
    is written once — what differs is the refusal, which each side supplies as ``on_missing(symbol)``
    because they name different .so files and different rebuild commands.

    Required ABI only when the base is NON-DEFAULT: an .so without the entry point already starts
    its arena at OS_HEAP_BASE_DEFAULT, so a default project is served correctly by a build predating
    the key — while a project that MOVED its heap and was silently served the old base would
    allocate on top of its own program, which is the exact false green the guards below exist to
    close. That is why the default returns False rather than raising: the absence is only a fault
    for the project that asked for something else.
    """
    if base == OS_HEAP_BASE_DEFAULT:
        return False
    if not hasattr(lib, symbol):
        raise on_missing(symbol)
    entry = getattr(lib, symbol)
    entry.argtypes = [ctypes.c_uint32]
    entry(base)
    return True


def _missing_heap_base_abi(symbol):
    """The oracle side's refusal for an .so predating ``symbol`` — install_heap_base's ``on_missing``."""
    return _stale_oracle(
        symbol,
        f"so {_cfg.name}'s `heap_base = {OS_HEAP_BASE:#x}` (project.toml) cannot be installed "
        f"and the oracle would keep allocating from {OS_HEAP_BASE_DEFAULT:#x}.")


install_heap_base(_LIB, "osh_set_heap_base", OS_HEAP_BASE, _missing_heap_base_abi)


def install_heap_limit(lib, symbol, limit, on_missing):
    """Install the arena's CEILING into one shared object. Returns whether it did.

    ``install_heap_base``'s twin, and required on the same terms: an .so predating the entry point
    already carries OS_HEAP_LIMIT_DEFAULT (the staged-file table's DEFAULT address), so a project
    that narrowed nothing is served correctly by an old build, while one that DID narrow its window
    and was silently served the kit's wider ceiling would have `Malloc(-1)` report free memory it
    does not have — and answer a query the game branches on with a number from another project's map.

    The skip compares against what an .so ALREADY CARRIES, never against this project's resolved
    ceiling: a project that moved its staged-file window down moved the ceiling with it while
    setting no `heap_limit` at all, and a skip keyed on `resolve_heap_limit(None)` would call that
    ceiling "the default" and leave both objects allocating up into the moved table.
    """
    if limit == os_map.OS_FS_TABLE_DEFAULT:
        return False
    if not hasattr(lib, symbol):
        raise on_missing(symbol)
    entry = getattr(lib, symbol)
    entry.argtypes = [ctypes.c_uint32]
    entry(limit)
    return True


def _missing_heap_limit_abi(symbol):
    """The oracle side's refusal for an .so predating ``symbol``."""
    return _stale_oracle(
        symbol,
        f"so {_cfg.name}'s ceiling of {HEAP_LIMIT:#x} cannot be installed and Malloc(-1) would "
        f"report the free window as reaching {os_map.OS_FS_TABLE_DEFAULT:#x}.")


install_heap_limit(_LIB, "osh_set_heap_limit", HEAP_LIMIT, _missing_heap_limit_abi)


def install_fs_table(lib, symbol, base, on_missing):
    """Install the staged-file window's base into ONE shared object. Returns whether it did.

    ``install_heap_base``'s twin for the map's other per-project region, and required on the same
    terms: an .so predating the entry point already reads the table at OS_FS_TABLE_DEFAULT, so a
    project that moved nothing is served correctly by an old build — while one that MOVED its window
    and was silently served the old address would have every ``os_fopen`` look at a table the harness
    never wrote, on that side alone. The staging area follows the table, so this one value places
    both halves.
    """
    if base == os_map.OS_FS_TABLE_DEFAULT:
        return False
    if not hasattr(lib, symbol):
        raise on_missing(symbol)
    entry = getattr(lib, symbol)
    entry.argtypes = [ctypes.c_uint32]
    entry(base)
    return True


def _missing_fs_table_abi(symbol):
    """The oracle side's refusal for an .so predating ``symbol`` — install_fs_table's ``on_missing``."""
    return _stale_oracle(
        symbol,
        f"so {_cfg.name}'s `fs_base = {OS_FS_TABLE:#x}` (project.toml) cannot be installed and the "
        f"oracle would keep serving Fopen out of a table at {os_map.OS_FS_TABLE_DEFAULT:#x}.")


install_fs_table(_LIB, "osh_set_fs_table", OS_FS_TABLE, _missing_fs_table_abi)
if not hasattr(_LIB, "osh_poked_input_calls"):
    raise _stale_oracle(
        "osh_poked_input_calls",
        "which emu.run() needs to reject a run whose traps read the harness-poked input block over "
        "a project's own program (see _vet_no_poked_input_read).")
_LIB.osh_poked_input_calls.restype = ctypes.c_uint32
# This one's absence is not merely a missing feature: run() sizes the out_regs buffer from
# REPORTED_REGS above, so an .so built from a shim.c that reports a DIFFERENT number of registers
# either leaves slots unwritten (silent zeros where a case expects an output) or writes past the end
# of this process's buffer. Ask the .so rather than assume.
if not hasattr(_LIB, "osh_out_regs"):
    raise _stale_oracle(
        "osh_out_regs",
        "so it predates the oracle reporting the full movem register set (d0-d7/a0-a6) and would "
        "leave every register past d1/a1 unwritten.")
_LIB.osh_out_regs.restype = ctypes.c_uint32
if _LIB.osh_out_regs() != len(REPORTED_REGS):
    raise RuntimeError(
        f"liboracle.so reports {_LIB.osh_out_regs()} registers per run but this emu.py names "
        f"{len(REPORTED_REGS)} ({', '.join(REPORTED_REGS)}) and sizes its buffer to match — the "
        f"shim and its Python mirror have drifted, and the run would read unwritten slots or "
        f"overrun the buffer. Rebuild with `make -C tools/recreate_kit oracle`.")
_LIB.osh_num_insns.restype = ctypes.c_uint32
_LIB.osh_num_cycles.restype = ctypes.c_uint64
_u8p = ctypes.POINTER(ctypes.c_uint8)
_LIB.osh_psg_count.restype = ctypes.c_uint32
_LIB.osh_psg_regs.restype = _u8p
_LIB.osh_psg_vals.restype = _u8p
# Required, not optional: without it a run whose PSG traffic overflowed the ledger reports a
# truncated stream as a complete one, which is the whole hazard the counter closes (shim.c
# g_psg_dropped). run() names it as a cause, so a missing symbol would silently reopen it.
if not hasattr(_LIB, "osh_psg_dropped"):
    raise _stale_oracle(
        "osh_psg_dropped",
        "so a run whose PSG writes overflowed the ledger cannot be told from one that fit, and "
        "run() would report a truncated register stream as a complete capture.")
_LIB.osh_psg_dropped.restype = ctypes.c_uint32
_LIB.osh_dosound_count.restype = ctypes.c_uint32
_LIB.osh_dosound_args.restype = _u32p
# The off-image OS EVENT ledger (TRAP_MODEL.md, Phase 13): console bytes, IKBD command bytes and the
# two cursor-visibility calls, in order. Required, not probed like the Dosound ledger's Python side:
# an .so without it predates the model, so every one of those calls would be REFUSED there while this
# file reported the run as serviced — a red that names the wrong thing, on every game that prints.
_EVENT_LEDGER_ABI = ("osh_event_count", "osh_event_kinds", "osh_event_values")
_missing_event_ledger = [sym for sym in _EVENT_LEDGER_ABI if not hasattr(_LIB, sym)]
if _missing_event_ledger:
    raise _stale_oracle(
        "/".join(_missing_event_ledger),
        "so it predates the off-image OS event ledger: GEMDOS Cconout/Cconws, BIOS Bconout to the "
        "IKBD, AES graf_mouse and VDI v_show_c/v_hide_c would all be refused, and no run that "
        "prints a character could be compared at all.")
_u16p = ctypes.POINTER(ctypes.c_uint16)
_LIB.osh_event_count.restype = ctypes.c_uint32
_LIB.osh_event_kinds.restype = _u16p
# 32 bits: os.h's os_event_t carries a 32-bit value, so that the ledgers still outside this stream
# COULD fold into it later without moving every reader at once (nothing is migrated today).
_LIB.osh_event_values.restype = _u32p
_LIB.osh_psg_mixed_paths.restype = ctypes.c_int
_LIB.osh_psg_unmodeled.restype = ctypes.c_uint32
# The seeded PSG read model (TRAP_MODEL.md, Phase 6). Required, not probed: run() installs the seed
# before EVERY run — an empty one included, so a seed cannot leak from the previous run — and reads
# the unseeded-read refusal mask afterwards. An .so without it does not merely lack a feature; it
# would refuse every direct $ff8800 read the way it did before the model existed, while this file
# reported the case as seeded.
_PSG_MODEL_ABI = ("osh_psg_seed", "osh_psg_file", "osh_psg_known", "osh_psg_unseeded",
                  "osh_psg_no_select", "osh_psg_direct", "osh_psg_giaccess", "osh_psg_kinds",
                  "osh_psg_nregs")
_missing_psg_model = [sym for sym in _PSG_MODEL_ABI if not hasattr(_LIB, sym)]
if _missing_psg_model:
    # All six or none, and named together rather than one at a time: they ship in one shim.c, and a
    # bare ctypes AttributeError on the second of them would name neither the file nor the rebuild.
    raise _stale_oracle(
        "/".join(_missing_psg_model),
        "so it predates the seeded PSG read model: a direct $ff8800 read-back would be refused "
        "however the case seeds it, and no read-modify-write of the chip could be verified.")
_LIB.osh_psg_seed.argtypes = [_u8p, ctypes.c_uint32]
_LIB.osh_psg_file.restype = _u8p
_LIB.osh_psg_known.restype = ctypes.c_uint32
_LIB.osh_psg_unseeded.restype = ctypes.c_uint32
_LIB.osh_psg_no_select.restype = ctypes.c_uint32
_LIB.osh_psg_direct.restype = ctypes.c_uint32
_LIB.osh_psg_giaccess.restype = ctypes.c_uint32
_LIB.osh_psg_kinds.restype = _u8p
_LIB.osh_psg_nregs.restype = ctypes.c_uint32
# Bound ONCE, from the .so rather than from a second copy of the count here, so a shim.c that resized
# the file cannot leave this file reading past it.
PSG_NREGS = _LIB.osh_psg_nregs()
_PsgFileP = ctypes.POINTER(ctypes.c_uint8 * PSG_NREGS)
# The seeded HARDWARE read model (TRAP_MODEL.md, Phase 7). Required, not probed, for the seeded PSG
# model's reason: run() installs the seed before EVERY run — an empty one included, so a seed cannot
# leak from the previous run. An .so without these would answer every modeled hardware read with a
# silent 0 while this file reported the case as having declared them, which is precisely the false
# green the model closes.
_HW_MODEL_ABI = ("osh_hw_seed", "osh_hw_file", "osh_hw_known", "osh_hw_unseeded", "osh_hw_stale",
                 "osh_hw_reread", "osh_hw_volatile", "osh_hw_capture_profile_known",
                 "osh_hw_wide", "osh_hw_count", "osh_hw_log_slots", "osh_hw_log_vals",
                 "osh_hw_dropped", "osh_hw_nslots", "osh_hw_addr_table", "osh_hw_capture_profile",
                 # ...and the hardware WRITE ledger (Phase 10), which shares the group because it
                 # shares shim.c's per-run reset: a .so with one half and not the other is a
                 # half-updated build, and naming them together says so at import.
                 "osh_hw_write_count", "osh_hw_write_addrs", "osh_hw_write_widths",
                 "osh_hw_write_vals", "osh_hw_write_dropped")
_missing_hw_model = [sym for sym in _HW_MODEL_ABI if not hasattr(_LIB, sym)]
if _missing_hw_model:
    # Named together rather than one at a time, for _PSG_MODEL_ABI's reason: they ship in one
    # shim.c, and a bare ctypes AttributeError on the second would name neither the file nor the
    # rebuild.
    raise _stale_oracle(
        "/".join(_missing_hw_model),
        "so it predates the seeded hardware read model: $fffa01 and $ff820a would answer a silent "
        "0 on both sides, and a branch steered by one could not be verified at all.")
_LIB.osh_hw_seed.argtypes = [_u8p, ctypes.c_uint32]
_LIB.osh_hw_file.restype = _u8p
_LIB.osh_hw_known.restype = ctypes.c_uint32
_LIB.osh_hw_unseeded.restype = ctypes.c_uint32
_LIB.osh_hw_stale.restype = ctypes.c_uint32
_LIB.osh_hw_wide.restype = ctypes.c_uint32
_LIB.osh_hw_count.restype = ctypes.c_uint32
_LIB.osh_hw_log_slots.restype = _u8p
_LIB.osh_hw_log_vals.restype = _u8p
_LIB.osh_hw_dropped.restype = ctypes.c_uint32
_LIB.osh_hw_nslots.restype = ctypes.c_uint32
_LIB.osh_hw_addr_table.restype = _u32p
_LIB.osh_hw_capture_profile.restype = _u8p
_LIB.osh_hw_capture_profile_known.restype = ctypes.c_uint32
_LIB.osh_hw_reread.restype = ctypes.c_uint32
_LIB.osh_hw_volatile.restype = ctypes.c_uint32
_LIB.osh_hw_write_count.restype = ctypes.c_uint32
_LIB.osh_hw_write_addrs.restype = _u32p
_LIB.osh_hw_write_widths.restype = _u8p
_LIB.osh_hw_write_vals.restype = _u32p
_LIB.osh_hw_write_dropped.restype = ctypes.c_uint32
# The modeled set, read from the .so rather than kept as a second copy of os.h's table here — so a
# shim.c that adds an address cannot leave this file naming the old set (PSG_NREGS's argument).
HW_NSLOTS = _LIB.osh_hw_nslots()
HW_ADDRS = tuple(_LIB.osh_hw_addr_table()[slot] for slot in range(HW_NSLOTS))
_HwFileP = ctypes.POINTER(ctypes.c_uint8 * HW_NSLOTS)
# The SCHEDULED WRITE model (TRAP_MODEL.md, Phase 8). Required, not probed, for the seeded models'
# reason: run() installs the schedule before EVERY run — an empty one included, so one case's agent
# cannot fire inside the next — and reads back what fired. An .so without it would run a wait loop
# to the instruction cap and report "did not reach rts", naming neither the schedule nor the fact
# that it was silently dropped.
_SCHED_ABI = ("osh_schedule", "osh_sched_count", "osh_sched_applied", "osh_sched_arrivals",
              "osh_sched_refused", "osh_sched_max", "osh_sched_fields",
              "osh_sched_site_max", "osh_sched_site_count", "osh_sched_site_arrivals",
              "osh_sched_read_max", "osh_sched_read_count", "osh_sched_read_site",
              "osh_sched_read_arrivals")
_missing_sched = [sym for sym in _SCHED_ABI if not hasattr(_LIB, sym)]
if _missing_sched:
    raise _stale_oracle(
        "/".join(_missing_sched),
        "so it predates the scheduled-write model: a routine that busy-waits on a byte an interrupt "
        "supplies would spin to the instruction cap, with the declared store never made.")
_LIB.osh_schedule.argtypes = [_u32p, ctypes.c_uint32, _u32p, ctypes.c_uint32]
_LIB.osh_sched_site_arrivals.argtypes = [ctypes.c_uint32]
_LIB.osh_sched_read_site.argtypes = [ctypes.c_uint32]
_LIB.osh_sched_read_arrivals.argtypes = [ctypes.c_uint32]
for _sym in ("osh_sched_count", "osh_sched_applied", "osh_sched_arrivals", "osh_sched_refused",
             "osh_sched_max", "osh_sched_fields", "osh_sched_site_max", "osh_sched_site_count",
             "osh_sched_site_arrivals", "osh_sched_read_max", "osh_sched_read_count",
             "osh_sched_read_site", "osh_sched_read_arrivals"):
    getattr(_LIB, _sym).restype = ctypes.c_uint32
# Read from the .so rather than restated here (PSG_NREGS's argument): a shim that resized the table
# or the entry cannot leave this file encoding the old shape.
SCHED_MAX = _LIB.osh_sched_max()
SCHED_FIELDS = _LIB.osh_sched_fields()
SCHED_SITE_MAX = _LIB.osh_sched_site_max()
SCHED_READ_MAX = _LIB.osh_sched_read_max()
# The three trigger kinds. Mirrored from os.h rather than read back from the .so, unlike the sizes
# above, because they are an ENCODING the CASES are written against rather than a table size — and
# test/test_os_memory_map.py pins them equal to os.h, which is what a mirror costs.
OS_SCHED_AT_PC = 0
OS_SCHED_AT_INSN = 1
OS_SCHED_AT_READ = 2
# ...and the field order of one flattened entry, for the two consumers that read one back rather
# than build one (harness._vet_poison_is_attributable). os.h owns the numbers.
OS_SCHED_F_KIND, OS_SCHED_F_TRIGGER, OS_SCHED_F_NTH = 0, 1, 2
OS_SCHED_F_ADDR, OS_SCHED_F_WIDTH, OS_SCHED_F_VALUE = 3, 4, 5
# ...and the KEY a case spells each kind with, which is what makes this the ONE place a fourth
# trigger is added. `schedule_entries` derives its accepted keys, its "exactly one trigger" list and
# its encoding from this dict, and `_install_bench_schedule` refuses by ALLOWLIST — so a kind added
# here without a thought for the bench door is refused there by default rather than silently reaching
# a door that cannot fire it.
SCHED_TRIGGER_KINDS = {"pc": OS_SCHED_AT_PC, "insn": OS_SCHED_AT_INSN, "read": OS_SCHED_AT_READ}
# The kinds the BENCH door can fire. A PC or an instruction index belongs to the ORIGINAL's stream
# and names nothing in the cross-compiled build (_install_bench_schedule says this in full).
SCHED_BENCH_TRIGGER_KINDS = frozenset({"read"})
SCHED_WIDTHS = (1, 2, 4)          # os_sched_store carries a byte, a word and a longword

_LIB.osh_cov_enable.argtypes = [ctypes.c_int]
_LIB.osh_cov_visited.argtypes = [ctypes.c_uint32]
_LIB.osh_cov_visited.restype = ctypes.c_int
_LIB.osh_cov_data.restype = _u8p
_LIB.osh_cov_bytes.restype = ctypes.c_uint32
_LIB.osh_prof_enable.argtypes = [ctypes.c_int]
_LIB.osh_prof_data.restype = _u32p
_LIB.osh_prof_slots.restype = ctypes.c_uint32
_LIB.osh_prof_slot.argtypes = [ctypes.c_uint32]
_LIB.osh_prof_slot.restype = ctypes.c_uint32
# The opt-in audio-capture mode (see audio_capture below). No probe: the mode is a documented
# RELAXATION of the seeded read model, and ships in the same shim.c as the symbols required above —
# so an .so that has those and not these does not exist, and a `if _HAS_AUDIO_CAPTURE:` branch here
# would be a claim about a build that cannot occur, dead in every direction a test could push it.
_LIB.osh_audio_capture.argtypes = [ctypes.c_int]
_LIB.osh_audio_capture_on.restype = ctypes.c_int

# The ROM-mode memory map (shim.c, "THE MEMORY MAP"). Required, not probed, for the seeded models'
# reason: it is installed ONCE here and describes which addresses are RAM, which are ROM and which
# reach the I/O decode. An .so without it would serve a ROM project's $ff8800 out of the image —
# the PSG, the seeded hardware reads and the write ledger all silently gone — while this file
# reported the project as bound in ROM mode.
for _symbol in ("osh_rom_window", "osh_rom_mode", "osh_rom_stores"):
    if not hasattr(_LIB, _symbol):
        raise _stale_oracle(
            _symbol,
            "so it predates ROM mode: a project whose image is a RAM snapshot with a ROM mapped "
            "over it would have its whole I/O page served out of the image as ordinary RAM.")
_LIB.osh_rom_window.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32]
_LIB.osh_rom_mode.restype = ctypes.c_int
_LIB.osh_rom_stores.restype = ctypes.c_uint32
# ...and the I/O reads NO model served. Required for the same reason the slots themselves are: an
# .so without the tally answers an undeclared $ff8260 with a silent 0 on both sides, and the case
# that read it goes green against a byte the model invented (harness._vet_rom_io_reads_are_modelled).
# The DECLARED I/O MAP (TRAP_MODEL.md, Phase 15). Required, not probed, for the seeded models'
# reason: run() installs the map before EVERY run — an empty one included, so a declaration cannot
# leak from the previous case — and reads its ledger back. An .so without these would answer every
# declared I/O read with a silent 0 while this file reported the case as having declared it, which
# is precisely the false green the model closes.
_IO_MODEL_ABI = ("osh_io_seed", "osh_io_seed_count", "osh_io_seed_max", "osh_io_stale_reads",
                 "osh_io_stale_first", "osh_io_count", "osh_io_log_addrs", "osh_io_log_widths",
                 "osh_io_log_vals", "osh_io_dropped")
_missing_io_model = [sym for sym in _IO_MODEL_ABI if not hasattr(_LIB, sym)]
if _missing_io_model:
    raise _stale_oracle(
        "/".join(_missing_io_model),
        "so it predates the declared I/O map: a case's `io_seed` would install nothing and every "
        "byte it declared would answer a silent 0 on both sides.")
_LIB.osh_io_seed.argtypes = [_u32p, _u8p, _u8p, ctypes.c_uint32]
for _symbol in ("osh_io_seed_count", "osh_io_seed_max", "osh_io_stale_reads", "osh_io_stale_first",
                "osh_io_count", "osh_io_dropped"):
    getattr(_LIB, _symbol).restype = ctypes.c_uint32
_LIB.osh_io_log_addrs.restype = _u32p
_LIB.osh_io_log_widths.restype = _u8p
_LIB.osh_io_log_vals.restype = _u32p
# The cap, read from the .so rather than kept as a second copy of os.h's constant here (PSG_NREGS's
# argument): a shim.c that resizes the map cannot leave this file refusing at the old size.
IO_SEED_MAX = _LIB.osh_io_seed_max()

# ...and the DECLARED SEQUENCE (TRAP_MODEL.md, Phase 16). Required, not probed, for the seeded
# models' reason twice over: `run` installs the case's lists before EVERY run and reads the
# exhaustion tally back, and an .so without these would answer a sequenced address out of the model
# BELOW it — the named set's per-run byte, or a silent 0 — on every read, while this file reported
# the case as having declared a list. That is the false green the model closes, with the case's own
# declaration standing behind it.
_IO_SEQ_ABI = ("osh_io_seq", "osh_io_seq_count", "osh_io_seq_max", "osh_io_seq_pool_max",
               "osh_io_seq_spent", "osh_io_seq_spent_addr", "osh_io_seq_spent_index")
_missing_io_seq = [sym for sym in _IO_SEQ_ABI if not hasattr(_LIB, sym)]
if _missing_io_seq:
    raise _stale_oracle(
        "/".join(_missing_io_seq),
        "so it predates the declared SEQUENCE: a case's `io_seed={addr: [b0, b1]}` would install "
        "nothing and every read of that address would answer the model below it.")
_LIB.osh_io_seq.argtypes = [_u32p, _u32p, _u32p, _u8p, ctypes.c_uint32, ctypes.c_uint32]
for _symbol in ("osh_io_seq_count", "osh_io_seq_max", "osh_io_seq_pool_max", "osh_io_seq_spent",
                "osh_io_seq_spent_addr", "osh_io_seq_spent_index"):
    getattr(_LIB, _symbol).restype = ctypes.c_uint32
# Both caps are read from the .so rather than mirrored here, for IO_SEED_MAX's reason: a shim.c that
# resizes the table cannot leave this file refusing at the old size.
IO_SEQ_MAX = _LIB.osh_io_seq_max()
IO_SEQ_POOL_MAX = _LIB.osh_io_seq_pool_max()

# ...and the FDC/DMA TRANSACTION MODEL (TRAP_MODEL.md, Phase 17; include/fdc.h). Required, not probed:
# `fdc_arm` is the only door to the device, and an .so without it would leave a case that believes it
# armed the model reading $ff8604 as an unmodeled 0 — every floppy transfer it vouched for invented.
_FDC_MODEL_ABI = ("osh_fdc_arm", "osh_fdc_armed", "osh_fdc_chip_bytes", "osh_fdc_image_bytes",
                  "osh_fdc_power_on", "osh_fdc_declare", "osh_fdc_chip_now", "osh_fdc_drive",
                  "osh_fdc_log_count", "osh_fdc_log_max", "osh_fdc_log_dropped", "osh_fdc_log_kinds",
                  "osh_fdc_log_a", "osh_fdc_log_b", "osh_fdc_refused", "osh_fdc_refused_at",
                  "osh_fdc_conflicts", "osh_fdc_conflict_first")
_missing_fdc_model = [sym for sym in _FDC_MODEL_ABI if not hasattr(_LIB, sym)]
if _missing_fdc_model:
    raise _stale_oracle(
        "/".join(_missing_fdc_model),
        "so it predates the FDC/DMA model: `fdc_arm` would arm nothing and every floppy register a "
        "case meant the model to serve would answer an unmodeled 0.")
_LIB.osh_fdc_arm.argtypes = [ctypes.c_int]
_LIB.osh_fdc_drive.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
                               ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32]
for _symbol in ("osh_fdc_power_on", "osh_fdc_declare", "osh_fdc_chip_now"):
    getattr(_LIB, _symbol).argtypes = [_u8p]
for _symbol in ("osh_fdc_chip_bytes", "osh_fdc_image_bytes", "osh_fdc_drive", "osh_fdc_log_count",
                "osh_fdc_log_max", "osh_fdc_log_dropped", "osh_fdc_refused", "osh_fdc_refused_at",
                "osh_fdc_conflicts", "osh_fdc_conflict_first"):
    getattr(_LIB, _symbol).restype = ctypes.c_uint32
_LIB.osh_fdc_log_kinds.restype = _u8p
_LIB.osh_fdc_log_a.restype = _u32p
_LIB.osh_fdc_log_b.restype = _u32p
# Read from the .so rather than restated (IO_SEED_MAX's argument): the chip's saved size, the one
# geometry the medium may have, and the ledger's cap are fdc.h's, and a second copy here could drift.
FDC_CHIP_BYTES = _LIB.osh_fdc_chip_bytes()
FDC_IMAGE_BYTES = _LIB.osh_fdc_image_bytes()
FDC_LOG_MAX = _LIB.osh_fdc_log_max()

for _symbol in ("osh_io_unmodeled_reads", "osh_io_unmodeled_first"):
    if not hasattr(_LIB, _symbol):
        raise _stale_oracle(
            _symbol,
            "so an I/O-page read that no Phase 7 slot declares cannot be seen: it is answered 0 on "
            "both sides, and a ROM function that reads one would verify against that fabrication.")
_LIB.osh_io_unmodeled_reads.restype = ctypes.c_uint32
_LIB.osh_io_unmodeled_first.restype = ctypes.c_uint32
# WORD AND LONG ACCESSES AT AN ODD ADDRESS, which a 68000 faults on and this Musashi completes
# (shim.c, g_odd_accesses), read through `odd_accesses()` after a run; `rom_bench` refuses them.
for _symbol in ("osh_odd_accesses", "osh_odd_ledger_cap", "osh_odd_address", "osh_odd_first_pc"):
    if not hasattr(_LIB, _symbol):
        raise _stale_oracle(
            _symbol,
            "so a word or long access at an odd address — an address error that bombs a real 68000 — "
            "cannot be seen: this CPU completes it and the run reports the right answer.")
    getattr(_LIB, _symbol).restype = ctypes.c_uint32
_LIB.osh_odd_address.argtypes = [ctypes.c_uint32]
ODD_LEDGER_CAP = _LIB.osh_odd_ledger_cap()     # how many odd addresses a run keeps, in order
# EVERY trap the model served this run, whatever door it was. Required for the same reason: the
# per-door tallies above it (Malloc, poked input, the event and Dosound ledgers) miss the GEMDOS
# file, Super and Mfree doors entirely, so "no trap model ran" cannot be stated from them.
if not hasattr(_LIB, "osh_trap_count"):
    raise _stale_oracle(
        "osh_trap_count",
        "so ROM mode's claim that NO modelled trap ran cannot be tested: the per-door counters miss "
        "the GEMDOS file, Super and Mfree doors, and a run served by the model would pass as one "
        "that reached the ROM's own handler.")
_LIB.osh_trap_count.restype = ctypes.c_uint32
# RAM_END is where the snapshot stops being RAM: the machine's own memory size, which in ROM mode is
# the ROM binding's snapshot length rounded to nothing at all — the snapshot IS that size.
RAM_END = _cfg.snapshot.stat().st_size if ROM_MODE else loader.IMAGE_SIZE
def _install_rom_window():
    """Put this project's memory map into the oracle. Called before EVERY run, not once.

    The window is process-global state in a shared .so, so anything that installs another one leaves
    every later run in the other mode — and a ROM run in .PRG mode is served its whole I/O page out
    of the image while `osh_run` patches trap vectors into the machine's snapshot. Re-installing is
    one FFI call and makes "which map is armed" a property of the bound project rather than of
    whatever ran last. An empty window is installed just as unconditionally, for the same reason in
    the other direction.
    """
    _LIB.osh_rom_window(RAM_END if ROM_MODE else 0, ROM_BASE or 0, ROM_END or 0)


_install_rom_window()
if bool(_LIB.osh_rom_mode()) != ROM_MODE:
    raise RuntimeError(f"the oracle reports rom_mode={bool(_LIB.osh_rom_mode())} but "
                       f"{_cfg.name} is bound with ROM_MODE={ROM_MODE} — the window install "
                       f"did not take, and the image's I/O page would be served as RAM")
# ...and NEITHER WINDOW MAY REACH THE I/O PAGE, THOUGH THE TWO WOULD FAIL IN OPPOSITE DIRECTIONS.
# The oracle's read callbacks open with the RAM window (`a < g_ram_end`, shim.c's
# m68k_read_memory_8/16/32) and decode a device address only after it, while the ROM window is
# consulted LAST, after the named models and the declared map. So a RAM snapshot reaching the page
# would have the IMAGE answer where the machine has a chip, and a ROM reaching it the DEVICE answer
# where the project meant its image to. TOS 1.02 holds by ZERO BYTES: its 192 KB ROM at $fc0000 ends
# exactly at $ff0000, so this is the pin that fires the day a 256 KB ROM or a machine with more RAM
# than the page is bound rather than a margin anyone can spend.
if ROM_MODE:
    for what, end, consequence in (
            ("its ROM", ROM_END,
             "the overlapping bytes would be served by the hardware models instead of by this "
             "project's image — silently, since both sides would agree on the wrong byte"),
            ("its RAM snapshot", RAM_END,
             "the oracle would serve the overlapping bytes out of the SNAPSHOT — its read callbacks "
             "consult the RAM window before they decode a device — while the candidate has no image "
             "up there and serves the declared map, so the two would differ in their ordered I/O "
             "reads and the difference would read as the reconstruction's")):
        if end > os_map.OS_HW_IO_PAGE:
            raise RuntimeError(
                f"{_cfg.name} binds {what} up to {end:#x}, past the start of the memory-mapped I/O "
                f"page ({os_map.OS_HW_IO_PAGE:#x}): {consequence}")

_LIB.osh_run_bench.argtypes = [ctypes.POINTER(ctypes.c_uint8), ctypes.c_uint32, ctypes.c_uint32,
                               ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
                               _u32p]
_LIB.osh_run_bench.restype = ctypes.c_int

# Every symbol the door and the seeded entry state need, probed as ONE set: an .so predating any of
# them predates all of them, and a bare ctypes `undefined symbol` would name neither the file nor the
# rebuild — which is exactly what _stale_oracle exists to stop.
for _symbol in ("osh_bench_door", "osh_bench_door_pc", "osh_bench_door_sp", "osh_bench_door_poison",
                "osh_bench_door_return", "osh_bench_door_extend", "osh_bench_resume",
                "osh_bench_seed", "osh_bench_door_stops", "osh_bench_door_stops_max",
                "osh_bench_status_insns_exhausted", "osh_bench_status_sentinel",
                "osh_bench_status_door"):
    if not hasattr(_LIB, _symbol):
        raise _stale_oracle(
            _symbol,
            "so a bench run cannot be stopped at the CALLBACK DOOR and continued, and an asm twin "
            "that calls a host C core has no way to reach it.")
_LIB.osh_bench_door.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
_LIB.osh_bench_door_stops.argtypes = [_u32p, ctypes.c_uint32]
_LIB.osh_bench_door_stops.restype = ctypes.c_int
_LIB.osh_bench_door_stops_max.restype = ctypes.c_uint32
BENCH_DOOR_STOPS_MAX = _LIB.osh_bench_door_stops_max()
_LIB.osh_bench_door_pc.restype = ctypes.c_uint32
_LIB.osh_bench_door_sp.restype = ctypes.c_uint32
_LIB.osh_bench_door_poison.restype = ctypes.c_uint32
_LIB.osh_bench_door_return.argtypes = [ctypes.c_uint32, ctypes.c_int,
                                       ctypes.c_uint32, ctypes.c_uint32]
_LIB.osh_bench_resume.argtypes = [ctypes.c_uint32, _u32p]
_LIB.osh_bench_resume.restype = ctypes.c_int
_LIB.osh_bench_seed.argtypes = [_u32p]

# What a serviced callback leaves in the CALLER-SAVED file (D1, A0, A1 — and D0 when the core
# returns nothing), asked of the .so rather than mirrored, so the two cannot disagree about it.
DOOR_SCRATCH_POISON = _LIB.osh_bench_door_poison()

# ...and the one condition-code bit the door does NOT leave the same way every time. shim.c says why
# (a stub that dropped its X write-back was invisible while X came back a constant 1); this is that
# schedule, asked of the .so so a caller pins the alternation rather than assuming its phase.
_LIB.osh_bench_door_extend.argtypes = [ctypes.c_uint32]
_LIB.osh_bench_door_extend.restype = ctypes.c_uint32


def door_extend(nth):
    """The X flag the `nth` callback of a bench run (counting from 0) leaves behind."""
    return _LIB.osh_bench_door_extend(nth)


# shim.c's OSH_BENCH_* statuses, ASKED OF THE .so for DOOR_SCRATCH_POISON's reason rather than
# mirrored here. 1 is what it has always been — "returned to the sentinel" — so a caller that reads
# a bench result as a boolean still reads it correctly.
for _getter in ("osh_bench_status_insns_exhausted", "osh_bench_status_sentinel",
                "osh_bench_status_door"):
    getattr(_LIB, _getter).restype = ctypes.c_uint32
BENCH_INSNS_EXHAUSTED = _LIB.osh_bench_status_insns_exhausted()
BENCH_SENTINEL = _LIB.osh_bench_status_sentinel()
BENCH_DOOR = _LIB.osh_bench_status_door()

BENCH_MAX_INSNS = 16_000_000

# The buffer export of the run in progress — see run_bench.
_bench_buf = None


def _vet_bench_schedule(status, entry):
    """Refuse a bench SEGMENT whose declared store never fired, or was refused, NAMING it rather
    than letting the wait run to the instruction cap.

    A cap overrun on a routine that waits says "did not return within N instructions", which sends
    the reader to `max_insns`; the cause is almost always that the trigger is not what the build
    reads, or that `nth` names a read the loop never reached. Both are separable from the counts, so
    the counts are what the message carries.

    WHY IT IS HERE AND NOT IN `run_bench`. A schedule is installed once and the run that consumes it
    can span SEVERAL segments — a twin that stops at the callback door resumes through
    `bench_resume`, which never passed through `run_bench` at all. Checked there, the vet fired on
    the DOOR STOP (where a store legitimately has not come due yet, because the wait is past the
    door) and never on the segment that actually ended the run. So: every segment but a door stop,
    which is precisely "the run has finished", and BEFORE the exhaustion raise, so a wait whose store
    never landed is named as that rather than as the instruction cap it then hit.

    The expected count is the SHIM's (`osh_sched_count`), not a number carried from the install: the
    installed list persists across resumes, so the shim is the only side that still knows it by the
    time a later segment ends.
    """
    if status == BENCH_DOOR:
        return
    cause = _sched_never_came_due_text(_LIB.osh_sched_count())
    if cause is None and _LIB.osh_sched_refused():
        # On the same footing as `run`'s, and for the same reason: the store the case declared was
        # never made, so the run is not the one the case describes — and in a bench run, whose whole
        # product is a cycle count, a silently dropped store is a measurement of a different path.
        cause = (f"{_LIB.osh_sched_refused()} of its scheduled store(s) could not be made — the "
                 f"store leaves the {loader.IMAGE_SIZE:#x}-byte image")
    if cause:
        raise RuntimeError(f"recon fn @ {entry:#x}: {cause}")


def _bench_result(status, out, entry, max_insns):
    """The reported shape of one bench segment, or the raise for a run that stopped at neither the
    sentinel nor the door. ``entry`` names the function in that message."""
    _vet_bench_schedule(status, entry)
    fdc_refused = fdc_causes()
    if fdc_refused:              # the FDC model's refusals sink a bench segment as they sink a run (Phase 17)
        raise RuntimeError(f"recon fn @ {entry:#x}: " + "; also, ".join(fdc_refused))
    if status == BENCH_INSNS_EXHAUSTED:
        raise RuntimeError(f"recon fn @ {entry:#x} did not return to the sentinel within "
                           f"{max_insns} instructions")
    return {"status": status, "reached": status == BENCH_SENTINEL, "d0": out[0],
            "regs": dict(zip(REPORTED_REGS, out)),
            "ninsns": _LIB.osh_num_insns(), "cycles": _LIB.osh_num_cycles(),
            # The SCHEDULED WRITE model's surfaces for this run, on the same footing as `run`'s:
            # what the agent stored, and the reads made at each derived READ SITE. The last is the
            # only thing a caller can compare against the ORIGINAL's own run of the same case, and
            # without it a build that spun a different number of times is invisible (`rom_bench`).
            "sched_applied": _LIB.osh_sched_applied(),
            "sched_read_sites": sched_read_sites(),
            "sched_read_arrivals": sched_read_arrivals()}


def odd_accesses():
    """The run's word and long accesses at an odd address (shim.c, g_odd_accesses), which a 68000 takes
    an address error on: how many, the first `ODD_LEDGER_CAP` addresses in order, and the PC of
    the instruction that made the first one (for an odd instruction fetch, the one that jumped there)."""
    count = _LIB.osh_odd_accesses()
    recorded = min(count, ODD_LEDGER_CAP)
    return {"odd_accesses": count, "odd_addresses": tuple(_LIB.osh_odd_address(i) for i in range(recorded)),
            "odd_first_pc": _LIB.osh_odd_first_pc()}


def _bench_seed(seed_regs):
    """Install the register file the next run enters with, or clear it when ``seed_regs`` is None.

    Installed on EVERY run rather than only when there is something to install, so one caller's seed
    cannot still be armed for the next caller's run."""
    if seed_regs is None:
        _LIB.osh_bench_seed(None)
        return
    if len(seed_regs) != len(REPORTED_REGS):
        raise ValueError(f"a bench seed is one value per reported register "
                         f"({', '.join(REPORTED_REGS)}), not {len(seed_regs)}")
    buf = (ctypes.c_uint32 * len(REPORTED_REGS))(*(value & 0xFFFFFFFF for value in seed_regs))
    _LIB.osh_bench_seed(buf)


def _install_io_seed(io_seed):
    """Install a run's DECLARED I/O MAP (Phase 15) in the oracle. Called before EVERY run, an empty
    declaration included: one left installed would make a case that declares nothing readable
    through another case's map, and under ``-n auto`` unpredictably which one.

    The count the shim kept is compared against what was sent rather than assumed — ``os.h``'s
    ``os_io_install_seed`` is what decides admissibility, and a shortfall means this file and the
    ``.so`` disagree about the rule, which would otherwise surface as a read the oracle refuses and
    the candidate serves.
    """
    addrs, values, writeback = io_seed_entries(io_seed)
    _LIB.osh_io_seed((ctypes.c_uint32 * len(addrs))(*addrs),
                     (ctypes.c_uint8 * len(values))(*values),
                     (ctypes.c_uint8 * len(writeback))(*writeback), len(addrs))
    if _LIB.osh_io_seed_count() != len(addrs):
        raise RuntimeError(f"the oracle installed {_LIB.osh_io_seed_count()} of this case's "
                           f"{len(addrs)} declared I/O byte(s) — its os_io_seedable() and this "
                           f"file's mirror of it disagree, or OS_IO_SEED_MAX is smaller than "
                           f"emu.IO_SEED_MAX says")


def _install_io_seq(io_seq):
    """Install a run's DECLARED SEQUENCES (Phase 16) in the oracle. Called before EVERY run, an empty
    declaration included, for ``_install_io_seed``'s reason: one left installed would let a case that
    declares no list read through another case's, and under ``-n auto`` unpredictably which one.

    The count the shim kept is compared against what was sent rather than assumed — ``os.h``'s
    ``os_io_seq_install`` is what decides admissibility, and a shortfall means this file and the
    ``.so`` disagree about the rule, which would otherwise surface as an address the oracle serves
    from the model BELOW the sequence while the candidate serves the list.
    """
    addrs, offsets, lengths, pool = io_seq_entries(io_seq)
    _LIB.osh_io_seq((ctypes.c_uint32 * len(addrs))(*addrs),
                    (ctypes.c_uint32 * len(offsets))(*offsets),
                    (ctypes.c_uint32 * len(lengths))(*lengths),
                    (ctypes.c_uint8 * len(pool))(*pool), len(addrs), len(pool))
    if _LIB.osh_io_seq_count() != len(addrs):
        raise RuntimeError(f"the oracle installed {_LIB.osh_io_seq_count()} of this case's "
                           f"{len(addrs)} declared I/O sequence(s) — its os_io_seq_install() and "
                           f"this file's mirror of it disagree, or OS_IO_SEQ_MAX/OS_IO_SEQ_POOL_MAX "
                           f"are smaller than emu.IO_SEQ_MAX/IO_SEQ_POOL_MAX say")


def _install_bench_schedule(schedule):
    """Install a BENCH run's schedule, or clear whatever the run before left — and refuse a trigger
    this door cannot fire.

    ONLY A READ TRIGGER CAN BE FIRED HERE, and that is the whole shape of this door (os.h, "READ
    TRIGGERS"). A ``pc`` names an address in the ORIGINAL's instruction stream; the cross-compiled
    build's own wait is wherever the compiler put it and moves with every recompile, so an entry
    keyed to a PC would either never come due or fire inside whatever code landed there. An ``insn``
    index is the same objection with the counting done differently. A READ trigger names the ADDRESS
    the wait spins on, which is the MACHINE's and identical on both sides — so one list, installed at
    both doors, fires one store at one moment.

    Returns how many stores were installed. The came-due vet asks the SHIM for that same number
    rather than taking it from here (`_vet_bench_schedule`), because the installed list outlives this
    call — a run that stops at the door resumes without passing through it again.
    """
    refused = sorted({key for entry in (schedule or ())
                      for key in set(SCHED_TRIGGER_KINDS) - SCHED_BENCH_TRIGGER_KINDS
                      if key in entry})
    if refused:
        raise ValueError(
            f"run_bench's schedule names a `{'`/`'.join(refused)}` trigger, which this door cannot "
            f"fire: it enters the CROSS-COMPILED build, whose instructions are at whatever "
            f"addresses the compiler chose and move with every rebuild, so a program counter here "
            f"names nothing the case can know. Trigger on the `read` of the address the wait spins "
            f"on — that address is the machine's, so the same entry fires at both doors "
            f"(TRAP_MODEL.md, Phase 8, \"READ TRIGGERS\")")
    # ...and then the ORDINARY installer, which is the same call with no wait sites to declare: a
    # read-only schedule names no trigger PC, so `wait_site_pcs` yields () and the shim is handed
    # the empty site array either way. Sharing it rather than spelling a second install here is what
    # keeps the two doors installing one list, checked against the shim's count by one comparison.
    flat, _sites = _install_schedule(schedule, None)
    return len(flat) // SCHED_FIELDS


def run_bench(mem, entry, arg0, sp, sentinel, max_insns=None, door=None,
              seed_regs=None, *, io_seed=None, schedule=None):
    """Run a cross-compiled reconstruction function (our C built to m68k, loaded into ``mem`` at its
    link addresses) at ``entry`` with one 32-bit stack argument ``arg0`` (the image pointer). No OS
    traps are installed (see osh_run_bench). ``mem`` is a mutable bytearray already holding the loaded
    recon code + data + the game-image state. Returns {status, reached, d0, regs, ninsns, cycles},
    where ``regs`` is the whole ``REPORTED_REGS`` file the run left. For measuring the
    reconstruction's own on-target cost, alongside the original's (emu.run).

    ``door`` is the CALLBACK DOOR's ``(base, span)`` band — or a SET of exact PCs to stop at
    (``bench_door_arm``) — or None for no door, which is what every caller but
    ``asm_twin.AsmTwins.call`` and a watched run passes, and behaves exactly as this always has: a
    run that does not reach the sentinel RAISES. With a door, a PC on it stops the run and comes back
    as ``BENCH_DOOR``; the caller services the callback and continues with ``bench_resume``. The door
    is installed on EVERY call, disarmed included, so one run's door cannot still be armed for the next.

    ``seed_regs`` is the entry register file, one value per ``REPORTED_REGS`` name, or None to enter
    exactly as this always has. Seeding is what lets a caller pin the callee-saved file (see
    ``asm_twin.AsmTwins.call``).

    ``io_seed`` is the DECLARED I/O MAP (Phase 15) and the DECLARED SEQUENCES (Phase 16), installed
    per run exactly as ``run`` installs them, an empty declaration included — a measurement of a core
    that reads the shifter has to be served the same bytes its differential was, or it is measuring a
    run down a different path. A SEQUENCE is carried here whatever model names its address, because
    what a run owns of one is a CURSOR: a table left where the previous run stopped reading would
    price a core against a machine that had already answered.
    KEYWORD-ONLY, so that the six positional parameters above keep the meaning every caller already
    passes them by. There is no ``hw_seed`` door here (the named set's seed PERSISTS between runs,
    and a bench run clearing it would disarm an asm twin's), so a named slot routed out of this
    ``io_seed`` has nowhere to go and is refused rather than dropped.

    ``schedule`` is the SCHEDULED WRITE model's list (Phase 8), installed per run exactly as
    ``io_seed`` is — which is what makes a routine that BUSY-WAITS measurable at all: the
    cross-compiled build spins on the same byte the ROM does, and nothing changes memory while a run
    is in flight. Every entry must be a ``read`` trigger, because a PC here belongs to whatever the
    compiler emitted (``_install_bench_schedule``); an entry that never comes due raises rather than
    letting the wait run to ``max_insns``, and the reads the run made at each derived site come back
    in the result so a caller can compare them with the ORIGINAL's.
    """
    routed_hw, io_seed, io_seq = seed_split(None, io_seed)
    if routed_hw:
        raise ValueError(
            f"run_bench's io_seed declares {', '.join(f'{addr:#x}' for addr in sorted(routed_hw))}, "
            f"which the Phase-7 NAMED SET owns. A bench run has no hw_seed door — the named set's "
            f"declaration persists between runs so this entry point deliberately leaves it alone — "
            f"so the byte would be silently undeclared. Install it with the emu.run that armed the "
            f"model, or measure a core that does not read it (TRAP_MODEL.md, Phases 7 and 15)")
    # RESOLVED HERE AND NOT AS A DEFAULT ARGUMENT: a default is bound once at def time, so a
    # caller that shrinks `emu.BENCH_MAX_INSNS` (the door tests do, to turn a would-be hang
    # into a fast red) would shrink every segment EXCEPT the first — which is the one segment
    # a twin that never reaches its door spends entirely.
    if max_insns is None:
        max_insns = BENCH_MAX_INSNS
    size = len(mem)
    # Kept in a module slot for the LIFE OF THE RUN, not just this call: shim.c holds `mem` as a raw
    # `g_mem` pointer, and `bench_resume` executes m68k code straight over it after this function has
    # returned. A local export would drop the only reference keeping the bytearray alive, and a
    # caller whose `mem` then went out of scope would resume into freed heap.
    _install_rom_window()   # process-global; see run()
    global _bench_buf
    _bench_buf = buf = (ctypes.c_uint8 * size).from_buffer(mem)
    out = (ctypes.c_uint32 * len(REPORTED_REGS))()
    bench_door_arm(door)
    _bench_seed(seed_regs)
    _install_io_seed(io_seed)
    # ...and the DECLARED SEQUENCES, per run exactly as the map is — including one on a NAMED SLOT,
    # which this door DOES carry where a named CONSTANT is refused above. A sequence's state is the
    # per-run CURSOR rather than a byte installed between runs, so leaving it to the `emu.run` that
    # armed the named model would measure a core against a table nothing had rewound.
    _install_io_seq(io_seq)
    _install_bench_schedule(schedule)
    status = _LIB.osh_run_bench(buf, size, entry & 0xFFFFFFFF, arg0 & 0xFFFFFFFF,
                                sp & 0xFFFFFFFF, sentinel & 0xFFFFFFFF, max_insns, out)
    _release_unless_resumable(status)
    # The schedule's own two failures are vetted inside `_bench_result`, for every segment rather
    # than only this first one — see `_vet_bench_schedule`.
    return _bench_result(status, out, entry, max_insns)


def _release_unless_resumable(status):
    """Drop the run's buffer export once nothing can resume into it.

    A live export makes the caller's bytearray un-resizable and keeps it alive, so holding one past
    the run would be a leak charged to whoever passed the memory in. An exception escaping a door
    loop cannot leave one held: `bench_abort` below is what the door driver calls in its `finally`,
    because pytest keeps a failed case's frame locals alive through the traceback and one pinned
    megabyte per door failure per worker is not a bounded residue."""
    global _bench_buf
    if status != BENCH_DOOR:
        _bench_buf = None


def bench_abort():
    """Drop the run's buffer export unconditionally — the door driver's `finally`.

    `_release_unless_resumable` keeps the export alive across a BENCH_DOOR stop on purpose, because a
    resume needs it. When the driver leaves that loop by RAISING instead of resuming, nothing else
    will ever release it, so the caller's image stays exported and un-resizable for the life of the
    worker. Idempotent, so a `finally` can call it on the success path too.
    """
    global _bench_buf
    _bench_buf = None


def _ledgered_writes(mem):
    """The write ledger of the run that has just ended, as ``{address: the byte mem holds there}``."""
    waddr = _LIB.osh_write_addrs()
    return {waddr[i]: mem[waddr[i]] for i in range(_LIB.osh_num_writes())}


def _writes_truncated():
    """...and whether it saturated at MAX_WRITES (see ``run``'s ``writes_truncated``)."""
    return _LIB.osh_num_writes() >= MAX_WRITES


def bench_writes(mem):
    """The WRITE LEDGER of the bench run that has just ended — every segment of it, resumes included — as ``run``'s:
    ``(writes, truncated)``, ``writes`` being ``{address: byte}`` read off ``mem`` (the run's memory) and
    ``truncated`` the ledger saturated at MAX_WRITES. ``osh_run_bench`` clears the ledger after its two entry stores
    (the sentinel and ``arg0``), so it holds the run's own stores alone, as ``osh_run``'s does. For a caller that runs
    ROM code as a bench run — an ORIGINAL watched at a door (``rom_bench.watched_original``) — and needs what it
    wrote; a bench run of a cross-compiled build is compared on its memory instead."""
    return _ledgered_writes(mem), _writes_truncated()


def bench_door_pc():
    """The PC inside the door band the last ``run_bench``/``bench_resume`` stopped at."""
    return _LIB.osh_bench_door_pc()


def bench_door_sp():
    """A7 at that door: the twin's return address is AT it, its C arguments at +4, +8, ..."""
    return _LIB.osh_bench_door_sp()


def bench_resume_pc():
    """The PC the run in flight RESUMES at: the door's own (a stop leaves the CPU before that instruction) unless
    what was done at the stop moved it — ``bench_door_return``, a callback serviced."""
    return _LIB.osh_final_pc()


def bench_door_return(d0, pc, sp, returns=True):
    """Apply a serviced callback — ``d0`` into D0 — and resume the twin at ``pc`` with A7 = ``sp``,
    which is the stub's ``rts``. The rest of the caller-saved file and every condition-code bit are
    DESTROYED, as a real C core destroys them. ``returns=False`` for a core declared ``void``, whose
    D0 is as undefined as the rest."""
    _LIB.osh_bench_door_return(d0 & 0xFFFFFFFF, 1 if returns else 0,
                               pc & 0xFFFFFFFF, sp & 0xFFFFFFFF)


def bench_door_arm(door):
    """Arm the callback door at ``door`` — a ``(base, span)`` band, a set (any non-tuple collection) of the exact PCs
    to stop at, or None to disarm it. ``run_bench`` arms its ``door`` through here; between a ``BENCH_DOOR`` stop and
    the ``bench_resume`` that continues it, this MOVES the door for the rest of the run in flight.

    A SET is for a watch over calls scattered through a text: a band over them all would also stop at every routine
    between them, where the set stops at its PCs alone (the band is the set's hull, an unlisted PC in it executes).

    It is what a WATCHED run is made of (`rom_bench.RomBench.measure`'s ``watch``): a stop at a PC to OBSERVE the run
    there — its cycle profile so far — with nothing serviced and NO register touched, unlike ``bench_door_return``. A
    stop leaves the CPU BEFORE the instruction at the door PC, so moving the band off that PC is what lets the resume
    execute it; a band left over it would stop the resume again at once."""
    if door is None or isinstance(door, tuple):
        base, span = door if door else (0, 0)
        _LIB.osh_bench_door(base & 0xFFFFFFFF, span & 0xFFFFFFFF)
        return
    stops = sorted(pc & 0xFFFFFFFF for pc in door)
    if not _LIB.osh_bench_door_stops((ctypes.c_uint32 * len(stops))(*stops), len(stops)):
        raise ValueError(f"a door of {len(stops)} stops; the shim holds {BENCH_DOOR_STOPS_MAX} at most")


def bench_resume(entry=0, max_insns=BENCH_MAX_INSNS):
    """Continue the run ``run_bench`` started, after a door callback was serviced. The CPU is not
    reset — Musashi's state IS the twin's — and the reported ninsns/cycles are the run's running
    totals. ``entry`` only names the function in the exhaustion message."""
    out = (ctypes.c_uint32 * len(REPORTED_REGS))()
    status = _LIB.osh_bench_resume(max_insns, out)
    _release_unless_resumable(status)
    return _bench_result(status, out, entry, max_insns)


def cov_enable(on=True):
    """Turn on executed-PC coverage tracking in the oracle (off by default; adds nothing when off)."""
    _LIB.osh_cov_enable(1 if on else 0)


def cov_reset():
    """Clear the accumulated coverage bitset (call once before running the corpus to measure)."""
    _LIB.osh_cov_reset()


def cov_visited(addr):
    """Was the instruction at Ghidra address ``addr`` executed by any ``run()`` since cov_reset()?"""
    return bool(_LIB.osh_cov_visited(addr & 0xFFFFFFFF))


def cov_data():
    """The raw visited-PC bitset (bit i = address i executed). For dumping/merging across workers."""
    n = _LIB.osh_cov_bytes()
    return bytes(ctypes.cast(_LIB.osh_cov_data(), ctypes.POINTER(ctypes.c_uint8 * n)).contents)


def prof_enable(on=True):
    """Turn on the cycle-per-PC profile in run and run_bench (off by default; adds nothing when off)."""
    _LIB.osh_prof_enable(1 if on else 0)


def prof_reset():
    """Clear the accumulated cycle-per-PC tallies (call before the run(s) to profile)."""
    _LIB.osh_prof_reset()


def prof_data():
    """The accumulated profile as a list of cycle tallies, one per even PC (index i = PC 2*i below 1 MiB; the
    ROM window's follow in ROM mode — `prof_cycles` maps an address range to its slots)."""
    n = _LIB.osh_prof_slots()
    return list(ctypes.cast(_LIB.osh_prof_data(), ctypes.POINTER(ctypes.c_uint32 * n)).contents)


def prof_slice(start, end):
    """`prof_data()[start:end]` — the tallies of slots [start, end) alone, without copying the whole profile
    (half a million slots) out for a caller that sums a few ranges of it."""
    assert 0 <= start <= end <= _LIB.osh_prof_slots(), (start, end)
    return ctypes.cast(_LIB.osh_prof_data(), ctypes.POINTER(ctypes.c_uint32))[start:end]


# The profile holds one tally per even PC: a byte address is twice its slot.
PROF_SLOT_BYTES = 2


def prof_cycles(lo, hi):
    """The cycles the profile tallied at the PCs of [lo, hi) — RAM below 1 MiB, or (ROM mode) the ROM window,
    whichever one holds the whole range (`osh_prof_slot`). A range no slot covers, or one straddling the two,
    is refused rather than summed short: a cost split read off it would be missing cycles without a word."""
    if hi <= lo:
        return 0
    first, last = _LIB.osh_prof_slot(lo), _LIB.osh_prof_slot(hi - PROF_SLOT_BYTES)
    assert last < _LIB.osh_prof_slots() and last - first == (hi - PROF_SLOT_BYTES - lo) // PROF_SLOT_BYTES, (
        f"[{lo:#x}, {hi:#x}) is not wholly inside one profiled window (RAM below 1 MiB, or the ROM in ROM mode)")
    return sum(prof_slice(first, last + 1))


# How many `audio_capturing()` blocks are open. The mode is an oracle-global toggle, so "is it
# armed?" cannot say whether THIS caller meant to arm it — and a run made under someone else's
# capture reads answers shim.c invented (see run()'s one-sided-capture guard). The context manager
# is the one thing that can say "yes, deliberately", so it is what run() asks. A depth rather than a
# bool so the bookkeeping stays exact however the blocks nest.
_capture_scopes = 0


def audio_capture(on):
    """Arm or disarm the oracle's opt-in AUDIO-CAPTURE mode. **Off is the default and the
    differential's contract; this is never valid for a differential run** — ``harness.differential``
    refuses one outright while it is armed.

    The argument is required: at a call site "audio_capture()" would read as *query* rather than as
    *arm*, and arming this by accident is the failure mode the whole design is shaped around.

    With it on, the seeded PSG read model is RELAXED and two machine-profile bytes are served, so an
    extraction tool can drive a game's music replayer tick by tick and read the YM2149 register
    stream out of ``psg_writes()``:

      * a BYTE read of ``$ff8800`` returns the modeled register file's currently latched register
        even when nothing declared or wrote it, answering **0** where the default model refuses (see
        ``run``'s ``psg_seed``). A capture cannot declare a seed per tick and a refusal would end it
        at the replayer's first mixer read-back — but that 0 is this mode's own invention, and is
        the reason a differential may not run under it. The register file also SPANS runs here,
        where the default model re-seeds it per run.
      * a BYTE read of ``$fffa01`` (MFP GPIP) or ``$ff820a`` (shifter sync) reports the 50 Hz
        colour-ST tempo profile a replayer keys on: GPIP bit 7 set, sync bit 1 set. Both read 0
        when no case declares them, and 0/0 is the *monochrome* profile — a replayer taking it would
        render every song at the wrong rate, silently. Only those two bits are modeled (plus the two
        idle, active-low interrupt lines that share the GPIP byte); the rest of each byte is a
        fabricated zero, which is why nothing wider is served — see below. Since Phase 7 the mode
        serves them by INSTALLING A SEED over the same model a case seeds (``hw_capture_profile()``
        is that seed), so this is one code path rather than a second answer beside it — and passing
        a ``hw_seed`` under the mode is refused, since the profile would silently win.

    WHAT IS STILL REFUSED, in this mode exactly as out of it — every one of these counts unmodeled
    and sinks the run in ``run()``:

      * any read of the PSG data port ``$ff8802`` (on real hardware it is not the read-back port),
        of an odd alias such as ``$ff8801``, or of any other address in the chip's ``$ff88xx`` block;
      * any word- or long-wide access to the PSG block, in either direction;
      * a word- or long-wide read taking in ``$fffa01`` or ``$ff820a``, which would fabricate the
        neighbouring MFP/shifter registers as 0 (this one is refused only WHILE the mode is armed;
        off it, it is an ordinary off-image read answered 0, as it has always been).

    Why opt-in: each served answer is the MODEL's invention rather than the game's data, so a
    reconstruction verified against one would be verified against ``shim.c``. Refusing them is the
    differential's whole point (see ``TRAP_MODEL.md``), which is why the mode changes nothing at all
    while it is off.

    CONTRACT. The register file and the select latch both **persist across ``run()`` calls** while
    the mode is on — an extractor calls ``run()`` once per VBL tick, feeding each run's image back
    in, and tick N's read-back must see tick N-1's writes, exactly as the chip's own latch and
    registers survive a VBL. Both are cleared by ``audio_reset()``, and mid-capture by nothing else,
    so arming is IDEMPOTENT: re-arming an already-armed capture keeps it. Arming from OFF *does*
    clear them — the register file is shared with the differential's seeded model, so a capture armed
    bare would otherwise inherit whatever the last ordinary ``run()`` left in it.
    ``psg_writes()`` keeps its per-run scope unchanged: it is still exactly this tick's register
    traffic, which is the extractor's data feed. ``audio_capturing()`` is the two together, and is
    also what ``run()`` requires before it will run under the mode at all.
    """
    _LIB.osh_audio_capture(1 if on else 0)


def audio_reset():
    """Clear the modeled YM2149 register file **and the select latch** — where a new capture begins.

    Split from ``audio_capture(True)`` for the reason ``cov_reset`` is split from ``cov_enable``: an
    arming that also cleared could not be issued defensively mid-capture without destroying it.

    The latch goes with the file because it is the other half of the same chip state a capture
    carries across runs: clearing one and keeping the other would start the next capture selecting
    the register the previous one last named, and a bare data write would land there.
    """
    _LIB.osh_audio_reset()


def audio_capture_on():
    """Is the audio-capture mode armed?"""
    return bool(_LIB.osh_audio_capture_on())


@contextlib.contextmanager
def audio_capturing():
    """Arm audio capture over a block, on a freshly cleared register file, and disarm on the way out.

    The mode is PROCESS-global state in the shared oracle, so a caller that left it armed would
    change every later user of the same process — and under ``pytest -n auto`` which those are is not
    stable between runs. This is the shape that cannot leak it, and the one every case should use.

    It is also the only way to declare that a ``run()`` under the mode is DELIBERATE: the toggle
    alone cannot say whose capture it is, so ``run()`` refuses a run made while the mode is armed
    from outside a block like this one.
    """
    global _capture_scopes
    audio_capture(True)
    audio_reset()
    _capture_scopes += 1
    try:
        yield
    finally:
        _capture_scopes -= 1
        audio_capture(False)


def psg_file():
    """The modeled YM2149 register file a ``$ff8800`` read-back answers from, as ``bytes``.

    Off the audio-capture mode this is per-run state: ``run()`` starts it from the case's
    ``psg_seed`` and the run's own ``$ff8802`` writes update it, so this is the chip's contents at
    the end of the last run (also reported as ``out_regs["psg_file"]``, which is what
    ``harness.differential`` compares against the candidate's). Under the mode it is the extractor's
    view of the chip and spans runs until ``audio_reset()``.
    """
    return bytes(ctypes.cast(_LIB.osh_psg_file(), _PsgFileP).contents)


def psg_known():
    """Bitmask of the registers whose contents are known (seeded, or written by the last run).

    A register outside it cannot be read: the model refuses rather than invent what the chip held.
    """
    return _LIB.osh_psg_known()


def psg_seed_bytes(psg_seed):
    """``{register: value}`` -> ``(bytes(PSG_NREGS), known-mask)``: the encoding BOTH sides take.

    One implementation because the two must start from identical contents — ``run()`` installs the
    pair in the oracle, ``harness.differential`` hands the same pair to the candidate's
    ``g_psg_reset``. A register outside the chip's file or a value outside a byte is refused rather
    than masked: either means the case meant something the model would silently change.
    """
    values = bytearray(PSG_NREGS)
    known = 0
    for reg, value in (psg_seed or {}).items():
        if not 0 <= reg < PSG_NREGS:
            raise ValueError(f"YM2149 register {reg} is outside 0..{PSG_NREGS - 1}")
        if not 0 <= value <= 0xFF:
            raise ValueError(f"psg_seed[{reg}] = {value!r} is not a byte")
        values[reg] = value
        known |= 1 << reg
    return bytes(values), known


def install_chip_seeds(psg_seed=None, hw_seed=None):
    """Install what the case DECLARES the YM2149's registers and the modeled hardware bytes held on
    entry (``psg_seed_bytes``, ``hw_seed_bytes``) — None for either: NOTHING declared, so a read of
    one is refused. ``run`` calls it before every run; a caller that runs ROM code as a BENCH run (an
    original watched at a door, ``rom_bench.watched_original``) calls it with nothing, because
    ``run_bench`` leaves both alone (an asm twin's run reads the seed its ``run`` installed).

    Deliberately unconditional, seed or none: leaving the previous run's seed installed would make a
    case that declares nothing readable through another case's declaration, under -n auto
    unpredictably. (Under audio capture the shim ignores the PSG's — the file spans runs there by
    contract — and installs its own profile over the hardware's, which is why ``run`` refuses a seed
    passed under the mode outright.)"""
    seed_values, seed_known = psg_seed_bytes(psg_seed)
    _LIB.osh_psg_seed((ctypes.c_uint8 * PSG_NREGS)(*seed_values), seed_known)
    hw_values, hw_known = hw_seed_bytes(hw_seed)
    _LIB.osh_hw_seed((ctypes.c_uint8 * HW_NSLOTS)(*hw_values), hw_known)


def hw_seed_bytes(hw_seed):
    """``{address: value}`` -> ``(bytes(HW_NSLOTS), known-mask)``: the encoding BOTH sides take.

    One implementation, for ``psg_seed_bytes``'s reason — ``run()`` installs the pair in the oracle
    and ``harness.differential`` hands the same pair to the candidate's ``g_hw_reset``, so the two
    cannot disagree about what ``{address: byte}`` means. An address outside the modeled set
    (``HW_ADDRS``) or a value outside a byte is refused rather than dropped: a case that declares
    ``$ff8609`` is describing hardware this model does not serve, and silently ignoring it would
    leave the run reading a fabricated 0 while the case says otherwise.
    """
    values = bytearray(HW_NSLOTS)
    known = 0
    for addr, value in (hw_seed or {}).items():
        if addr not in HW_ADDRS:
            raise ValueError(
                f"hw_seed[{addr:#x}] declares an address the seeded hardware model does not serve. "
                f"It models exactly {', '.join(f'{a:#x}' for a in HW_ADDRS)} — every other off-image "
                f"read still answers 0, invisibly. Adding one is a change to os.h's OS_HW_* table on "
                f"both sides, and it belongs with the evidence for what the address really answers "
                f"(TRAP_MODEL.md, Phase 7)")
        if not 0 <= value <= 0xFF:
            raise ValueError(f"hw_seed[{addr:#x}] = {value!r} is not a byte")
        slot = HW_ADDRS.index(addr)
        values[slot] = value
        known |= 1 << slot
    return bytes(values), known


class write_through(NamedTuple):
    """Mark one ``io_seed`` byte as a register that LATCHES a store and reads it back (Phase 15).

    ``io_seed={0xfffa1f: write_through(0x00)}`` says two things at once: the timer's data register
    held ``0x00`` on entry, AND a store to it replaces what a later read is served. Without the mark,
    a read after a store is the STALENESS refusal — which is right for a declaration describing the
    machine on entry, and wrong for the write-and-verify loop a BIOS programs a timer with.

    WHY IT IS A VALUE IN THE SAME DICT rather than a sibling ``io_writeback=`` keyword. A case's I/O
    declaration is carried as ONE object everywhere it goes — ``emu.run``/``emu.run_bench``'s
    keyword, ``harness.differential``'s, ``rom_bench``'s Tier 3 row, and a project's own registry of
    verified cases (`projects/tos102us`'s `VERIFIED_CASES` tuple) — and a second keyword would have
    to be threaded through every one of them, growing a field in a tuple several batteries build.
    Wrapping the value keeps that whole chain untouched: an `io_seed` is still `{address: byte}`, a
    plain ``int`` still means exactly what it meant (so every existing case encodes byte-identically),
    and the mark travels with the declaration it qualifies. It also makes the one inconsistent state
    unrepresentable — a sibling set could name an address the map does not declare at all.

    IT IS A CLAIM ABOUT THE REGISTER, and TRAP_MODEL.md, "Phase 15" ("The write-through arm") says
    which registers it is FALSE for: a write-to-clear register (the MFP's IPR/ISR), a RUNNING timer's
    data register, the FDC's status register. Nothing here can check that; what the model offers is
    that the claim is written down where the case is read.
    """
    byte: int


class store_not_reached(NamedTuple):
    """Mark one ``io_seed`` byte as a register A STORE DOES NOT REACH (Phase 15, the not-reached arm).

    ``io_seed={0xfffc25: store_not_reached(0xff)}`` says: every read of the address answers ``0xff``,
    before a store and after it, and the store neither changes it nor makes it stale. It is the third
    claim a case can make about an address a routine writes and reads back — the constant says the
    store contradicts the declaration (the staleness refusal), ``write_through`` says the register
    latches it — and the one an ABSENT DEVICE is: a plain ST's battery-clock probe writes a pattern
    into a chip that is not there and reads back bytes it never latched.

    A value in the same dict for ``write_through``'s reason, and like it a claim about the MACHINE
    nothing here can check: a real register that latches, declared this way, would serve its entry
    byte where the hardware answers what was stored.
    """
    byte: int


# The two marks a declaration may carry, and the column each encodes (os.h's flag per address).
# Every predicate asks by EXACT type (`type(value) in _IO_MARKS`), the same lookup the encoder makes,
# so a value is marked for the unwrap exactly when it is marked for the column.
_IO_MARKS = {write_through: os_map.OS_IO_WRITE_THROUGH, store_not_reached: os_map.OS_IO_STORE_NOT_REACHED}


def io_seed_byte(value):
    """The byte a declaration holds, whether it is a plain one or a marked one (``write_through``,
    ``store_not_reached``)."""
    return value.byte if type(value) in _IO_MARKS else value


def io_seed_mark(value):
    """The mark's name as a reader would type it (``write_through``, ``store_not_reached``), or None."""
    return type(value).__name__ if type(value) in _IO_MARKS else None


def is_sequence(value):
    """Is this ``io_seed`` value a DECLARED SEQUENCE (Phase 16) — a LIST of bytes, one per read?

    A list or a tuple, and the ORDER OF THE TEST MATTERS: each mark (``write_through``,
    ``store_not_reached``) is a ``NamedTuple``, so it IS a tuple, and asking ``isinstance(value,
    tuple)`` first would read every marked constant as a one-byte sequence and quietly drop its mark.
    One predicate, called by everything that has to tell the two apart, so the order cannot be got
    right in one place and wrong in another.
    """
    return isinstance(value, (list, tuple)) and type(value) not in _IO_MARKS


def _vet_io_address(addr, subject, phase):
    """The three ADDRESS rules both ``io_seed`` encoders enforce, in one body.

    A constant and a sequence are two declarations about one machine, and they are admissible at
    exactly the same addresses but for the Phase-7 named slots — which ``seed_split`` has already
    routed out before either encoder runs. So the bus form, the I/O page and the YM2149's block are
    ONE rule with one message apiece (``os.h``'s ``os_io_seq_seedable``, mirrored here only to say
    WHICH rule a rejected address broke); what stays with each encoder is its own: a list's emptiness
    and its bytes, a constant's byte and its mark.

    ``subject`` is how the message opens, so the sentence reads as the declaration the case wrote
    ("io_seed[0x1000] is below the I/O page", "…declares a SEQUENCE at an address that is below…"),
    and ``phase`` is the TRAP_MODEL.md section a reader is sent to.
    """
    canonical = addr & os_map.OS_BUS_ADDR_MASK
    if addr != canonical:
        raise ValueError(
            f"{subject} not the 24-bit BUS FORM this model is spelled in. The 68000's address bus "
            f"is 24 bits wide, so the machine decodes this access at {canonical:#x} and that is the "
            f"address to declare — the oracle folds an access before it decodes one, so a map keyed "
            f"on the untranslated form holds an entry no read can ever match"
            f"{_io_owner_note(canonical)} (TRAP_MODEL.md, {phase})")
    if addr < os_map.OS_HW_IO_PAGE:
        raise ValueError(
            f"{subject} below the I/O page ({os_map.OS_HW_IO_PAGE:#x}). Ordinary off-image memory "
            f"has read 0 since the kit's first run and no model declares it — an address down there "
            f"is a defect in the case rather than a byte to declare")
    if os_map.OS_PSG_PORT_SELECT <= addr < os_map.OS_PSG_BLOCK_END:
        raise ValueError(
            f"{subject} inside the YM2149's block "
            f"({os_map.OS_PSG_PORT_SELECT:#x}..{os_map.OS_PSG_BLOCK_END - 1:#x}), which Phase 6 "
            f"models and which this model cannot be routed into: the chip's file is keyed by "
            f"REGISTER NUMBER, not by address, and which register a read of "
            f"{os_map.OS_PSG_PORT_SELECT:#x} answers depends on what the run last LATCHED there — "
            f"so an address-keyed declaration could not say which register it described. Phase 6 "
            f"also carries two refusals of its own (an unselected latch, an unseeded register) that "
            f"a byte served from this map would reach none of. Declare the chip with "
            f"`psg_seed={{<register>: <byte>}}` instead")


def io_seq_entries(io_seq):
    """``{address: [b0, b1, …]}`` -> ``(addresses, offsets, lengths, pool)``: the columns BOTH sides
    take.

    One implementation, for ``io_seed_entries``'s reason — ``run()`` installs the columns in the
    oracle and ``harness`` hands the same columns to the candidate's ``g_io_seq_reset``, so the two
    cannot disagree about what the case's dict meant. Entries are sorted by address, so two cases
    that declare the same lists install the same table whatever order the dict was written in, and
    the pool is packed in that same order.

    A FLAT POOL PLUS OFFSETS rather than a ragged array, because a C ABI has no ragged arrays;
    ``os.h``'s ``os_io_seq_install`` is the shared decoder and it keeps the offsets as spelled here.

    Every rejection is a ``ValueError`` rather than a dropped entry, for ``io_seed_entries``'s
    reason: a case that declares a list this model may not serve would otherwise read the model
    BELOW it while its own source says a sequence was declared.
    """
    entries = sorted((io_seq or {}).items())
    addrs, offsets, lengths, pool = [], [], [], []
    for addr, bytes_ in entries:
        _vet_io_address(addr, f"io_seed[{addr:#x}] declares a SEQUENCE at an address that is",
                        "Phase 16")
        if not bytes_:
            raise ValueError(
                f"io_seed[{addr:#x}] declares an EMPTY sequence, which says that every read of the "
                f"address is past the end — a refusal the case could have written as declaring "
                f"nothing at all. Give it the bytes the machine yielded, in order")
        for index, byte in enumerate(bytes_):
            # `0 <= byte <= 0xFF` alone admits a float and raises TypeError on a string, neither of
            # which is the ValueError this function's docstring promises (`io_seed_entries`' rule).
            if not isinstance(byte, int) or isinstance(byte, bool) or not 0 <= byte <= 0xFF:
                raise ValueError(f"io_seed[{addr:#x}][{index}] = {byte!r} is not a byte")
        addrs.append(addr)
        offsets.append(len(pool))
        lengths.append(len(bytes_))
        pool.extend(bytes_)
    if len(entries) > IO_SEQ_MAX:
        raise ValueError(
            f"io_seed declares {len(entries)} SEQUENCES, past os.h's OS_IO_SEQ_MAX of "
            f"{IO_SEQ_MAX}. Raise the constant with the case that needs it, on both sides at once")
    if len(pool) > IO_SEQ_POOL_MAX:
        raise ValueError(
            f"io_seed's sequences hold {len(pool)} bytes between them, past os.h's "
            f"OS_IO_SEQ_POOL_MAX of {IO_SEQ_POOL_MAX}. Raise the constant with the case that needs "
            f"it, on both sides at once")
    return tuple(addrs), tuple(offsets), tuple(lengths), tuple(pool)


# The dict pair `io_seed_entries` last encoded, its contents at the time, and what it produced.
# `harness.differential` asks for the same declaration up to four times a case (the oracle run, the
# candidate arming, and both again under `poison`), and a battery that declares a whole palette
# re-walks 32 entries through four rules each time for an answer that cannot have changed.
# IDENTITY *AND* CONTENTS, not identity alone: a case is free to mutate a dict it has already
# passed, and a memo keyed on `is` would then serve the previous run's map — silently, which is the
# one failure worth more than the encoding it saves.
# The contents are a TYPED snapshot, not a dict copy: the marks are NamedTuples, so
# `write_through(5) == store_not_reached(5) == (5,)`, and a dict changed in place from one mark to
# the other (or to a one-byte tuple) would compare equal and be served the other claim's column.
_io_seed_memo = None


def _io_seed_snapshot(io_seed):
    """What the memo compares: each entry with its value's TYPE, so a mark swapped in place is a
    different declaration. None for None — an EMPTY dict snapshots as `()`, not as the dict itself,
    which a later in-place mutation would carry along and so compare equal to vacuously."""
    return None if io_seed is None else tuple((addr, type(value), value) for addr, value in io_seed.items())


def io_seed_entries(io_seed):
    """``{address: byte}`` -> ``(addresses, values, writeback)``: the columns BOTH sides take.

    One implementation, for ``psg_seed_bytes``'s reason — ``run()`` installs the columns in the
    oracle and ``harness.differential`` hands the same columns to the candidate's ``g_io_reset``, so
    the two cannot disagree about what the case's dict means. Entries are sorted by address, so two
    cases that declare the same bytes install the same map whatever order the dict was written in.

    A value may be a plain byte or a marked one — ``write_through`` or ``store_not_reached`` (the
    first class says why a mark is a value rather than a second keyword); the third column is the
    mark's flag (``os_map.OS_IO_WRITE_THROUGH`` / ``OS_IO_STORE_NOT_REACHED``) and
    ``OS_IO_DECLARED_CONSTANT`` for the rest, which is the flag os.h decodes.

    Every rejection is a ``ValueError`` rather than a dropped entry: a case that declares a byte
    this model may not serve would otherwise read a fabricated 0 while its own source says the byte
    was declared, which is the false green the model exists to close. The rules are ``os.h``'s
    ``os_io_seedable``, mirrored here only so the message can say WHICH one was broken, plus the
    24-bit BUS FORM every address in this kit is spelled in.

    A Phase-7 NAMED SLOT does not reach here at all: ``seed_split`` routes it into the named set's
    own installer before either side is seeded (ONE DOOR, TWO MODELS). A caller that reaches past
    that and hands one in anyway is not served silently — ``os_io_install_seed`` drops it, and both
    installers report the shortfall loudly (``run()`` raises, the candidate charges ``os_refused``).
    """
    global _io_seed_memo
    if _io_seed_memo is not None:
        seen, contents, encoded = _io_seed_memo
        if io_seed is seen and _io_seed_snapshot(io_seed) == contents:
            return encoded
    entries = sorted((io_seed or {}).items())
    for addr, declaration in entries:
        value = io_seed_byte(declaration)
        _vet_io_address(addr, f"io_seed[{addr:#x}] is", "Phase 15")
        # A SEQUENCE AND A WRITE-THROUGH MARK ARE TWO CONTRADICTORY CLAIMS about what the next
        # read answers — the list says "the byte I named", the mark says "whatever the run stored" —
        # and which one won would be an order rather than the case's meaning. `seed_split` has
        # already taken every BARE list out of `io_seed`, so the only spelling that reaches here is
        # a list inside the wrapper, and it is refused by name rather than as "not a byte".
        if is_sequence(value):
            raise ValueError(
                f"io_seed[{addr:#x}] = {declaration!r} declares a SEQUENCE and marks it "
                f"`{io_seed_mark(declaration)}`, which are two claims about what the read after a store "
                f"answers: the list says the next byte it names and the mark says what the store left "
                f"(what the run stored, or the declared byte untouched). Declare one of them — the "
                f"list for a register whose successive reads differ, the mark for one that latches or "
                f"that a store does not reach (TRAP_MODEL.md, Phases 15 and 16)")
        # `0 <= value <= 0xFF` alone admits a float (2.5 passes it) and raises TypeError on a
        # string, neither of which is the ValueError this function's docstring promises.
        if not isinstance(value, int) or not 0 <= value <= 0xFF:
            raise ValueError(f"io_seed[{addr:#x}] = {declaration!r} is not a byte")
    if len(entries) > IO_SEED_MAX:
        raise ValueError(
            f"io_seed declares {len(entries)} bytes, past os.h's OS_IO_SEED_MAX of {IO_SEED_MAX}. "
            f"Raise the constant with the case that needs it, on both sides at once")
    encoded = (tuple(addr for addr, _ in entries),
               tuple(io_seed_byte(value) for _, value in entries),
               tuple(_IO_MARKS.get(type(value), os_map.OS_IO_DECLARED_CONSTANT) for _, value in entries))
    _io_seed_memo = (io_seed, _io_seed_snapshot(io_seed), encoded)
    return encoded


def _io_owner_note(addr):
    """What to add to the untranslated-form refusal when the address it really names is not this
    model's to serve. Empty for the ordinary case, so the message stays one sentence."""
    if addr in HW_ADDRS:
        return (f"; {addr:#x} is a Phase-7 NAMED SLOT, which `io_seed` routes into `hw_seed` for you "
                f"once it is spelled as the bus form")
    if os_map.OS_PSG_PORT_SELECT <= addr < os_map.OS_PSG_BLOCK_END:
        return f"; {addr:#x} is inside the YM2149's block, which `psg_seed` owns"
    return ""


def seed_split(hw_seed, io_seed):
    """Route the case's ONE I/O declaration into the TWO models that own its addresses.

    ONE DOOR, TWO MODELS. A case author reading a disassembly sees `$fffa01` and `$ff8260` as the
    same kind of thing — a byte the machine held on entry — and which of them Phase 7 happens to
    name is the KIT's bookkeeping, not the case's. So `io_seed` accepts every I/O byte, and this is
    where a named slot leaves it for `hw_seed`'s installer: the two models keep their separate rules
    (the volatile re-read, the model default, the split-register exemption) and their separate
    ledgers, while the declaration a case writes is one dict.

    Returns ``(hw_seed, io_seed, io_seq)`` as ``hw_seed_bytes``, ``io_seed_entries`` and
    ``io_seq_entries`` take them. Called by ``run()`` and by ``harness.arm_candidate`` before either
    side is seeded, so both shores route identically — were only one of them to route, the oracle
    would serve a slot the candidate refused and the mismatch would read as a reconstruction bug.

    A DECLARED SEQUENCE (Phase 16) leaves for the THIRD table whatever model names its address, and
    that is the one routing decision the two models do not share: the sequence table admits a named
    slot deliberately, because it is consulted from inside Phase 7's own read path, so the slot keeps
    its ledger and its rules while the LIST answers its reads. Routing a sequence into ``hw_seed``
    instead would need a second list-per-slot model — the same rule written twice, which is what
    ``os.h``'s one table exists to avoid.

    The YM2149's block is NOT routed, and that asymmetry is the chip's rather than a choice: Phase 6
    is keyed by register number and a read of `$ff8800` answers whatever the run last latched, so an
    address-keyed byte could not say which register it declared. ``io_seed_entries`` refuses it by
    name.

    A mark (``write_through``, ``store_not_reached``) on a named slot is refused HERE rather than
    routed, and this is the only place that can see it: after the routing the address is `hw_seed`'s
    and the mark is gone. Phase 7 has neither arm, so carrying the claim across would mean serving a
    case by rules its own source does not state.
    """
    sequences = {addr: tuple(value) for addr, value in (io_seed or {}).items()
                 if is_sequence(value)}
    routed = {}
    for addr, value in (io_seed or {}).items():
        if addr not in HW_ADDRS:
            continue
        if hw_seed and addr in hw_seed:
            raise ValueError(
                f"{addr:#x} is declared by BOTH this case's hw_seed ({hw_seed[addr]!r}) and its "
                f"io_seed ({value!r}). It is one byte of one machine and the two declarations are "
                f"two claims about it; which one won would be this function's arbitrary order "
                f"rather than the case's meaning. Declare it once (TRAP_MODEL.md, Phase 15)")
        # ...and a LIST is refused by that same rule rather than quietly winning it, which is why
        # the test above the routing: a sequence leaves for the third table and `hw_seed`'s byte
        # would stay installed beside it, so the case would hold two live claims about one address
        # with nothing to say which the run was served by.
        if addr in sequences:
            continue
        if io_seed_mark(value):
            raise ValueError(
                f"{addr:#x} is declared `{io_seed_mark(value)}` through io_seed, and it is a Phase-7 "
                f"NAMED SLOT — which `hw_seed`'s model owns and which has neither mark's arm. Routing "
                f"the claim would drop it silently and serve the case by rules its own source does not "
                f"state. Phase 7's rules for that address are its own (a volatile "
                f"re-read is refused, the ACIA data port is exempt from staleness); if a routine "
                f"really writes this register and reads it back, the remedy is a model for the "
                f"slot rather than a mark here (TRAP_MODEL.md, Phase 15)")
        routed[addr] = value
    if not routed and not sequences:
        # The case with nothing to route, and it hands the CALLER'S OWN dict back rather than a copy
        # of it: `io_seed_entries` memoises on the dict it was given, and a fresh object per call
        # would re-encode the whole declaration four times a differential for an answer that cannot
        # have changed. A case that declares ANY list takes the branch below and is rebuilt per
        # call, so the memo does not hold for it — which costs the encoding of whatever CONSTANTS
        # such a case also declares.
        return hw_seed, io_seed, sequences
    return ({**(hw_seed or {}), **routed},
            {a: v for a, v in io_seed.items() if a not in routed and a not in sequences},
            sequences)


def io_events():
    """The declared I/O map's whole ordered SERVED-read stream from the most recent ``run()``.

    A list of ``(address, width, value)`` in the order the run read them. Only reads the map SERVED
    are here: an undeclared byte is not an entry on either side — it is ``io_unmodeled_reads``'
    business, whose remedy is a declaration — which is what makes the stream empty, and this whole
    model free, for a case that declares nothing.

    Nothing here touches an image byte, and a routine that reads a register only to clear it leaves
    no register behind either, so ``harness.differential`` comparing this stream against the
    candidate's (``src/hw.c``) is that read's entire witness.
    """
    n = _LIB.osh_io_count()
    if not n:
        return []                # the ordinary case: three FFI calls bought an empty list
    addrs, widths, vals = (_LIB.osh_io_log_addrs(), _LIB.osh_io_log_widths(),
                           _LIB.osh_io_log_vals())
    return [(addrs[i], widths[i], vals[i]) for i in range(n)]


# ---- the FDC/DMA TRANSACTION MODEL (TRAP_MODEL.md, Phase 17) -----------------------------------------
# fdc.h's ledger kinds and refusal codes, by name. Mirrors of an enum the .so does not export; each is
# held to fdc.h's own text by test/test_fdc_model.py, so a renumbered enum reddens there.
FDC_EVENTS = {1: "command", 2: "done", 3: "hang", 4: "forced", 5: "dma_in", 6: "dma_out", 7: "read", 8: "poll",
              9: "hdc"}
FDC_REFUSALS = {
    1: "an access to the DMA block $ff8600..$ff860f the model does not serve (detail: width << 24 | address) — "
       "a byte access to $ff8604/$ff8606 is a bus error on the ST; a long, a word to an address byte or an offset "
       "that is no register is a decode the model does not claim",
    2: "a command outside the seven the model serves (step, read address, read track, the multi-sector bit)",
    3: "a command or a status read with PSG port A never known to the run, so no drive or side is selected — "
       "declare register 14 with psg_seed, or run the store that selects it",
    4: "a DMA transfer that leaves the RAM",
    5: "a DMA transfer against the direction bit of the mode word",
    6: "a written track's ID or data field an 80x2x9 .ST cannot hold (detail: track << 16 | side << 8 | sector)",
    7: "a read of an HDC (ACSI) register — no ACSI device is modelled",
    8: "a read of the DMA sector count, which is write-only",
    9: "a sector written with a DMA sector count of zero",
    10: "a disk image that is not 80 tracks x 2 sides x 9 sectors of 512 bytes",
    11: "a Write Track whose DMA count holds less than one revolution (detail: the count) — the chip would write "
        "on with lost data, which the model does not invent",
    12: "a written track that is not sectors 1..9 exactly once (detail: the mask of the sectors found)",
    13: "a write to a disk image the case lent read-only (an immutable `bytes`)",
    14: "a word or long read covering GPIP $fffa01 while the FDC model owns its bit 5",
}
FDC_REFUSE_GEOMETRY = 10             # the one refusal Python itself raises (fdc_arm), by its fdc.h code


class FdcDrive(NamedTuple):
    """One drive bay as a case declares it. ``image``: the disk in it — exactly ``FDC_IMAGE_BYTES`` (80x2x9,
    R-D4-1) — or None for an empty bay. A ``bytearray`` is lent WRITABLE (a write or a write track changes it
    in place); a ``bytes`` is lent READ-ONLY (the model reads a private copy, and any command that would write
    it is refused by name). ``present``: whether a drive is connected at all (a missing one gives a restore
    its seek error)."""
    image: Optional[Union[bytes, bytearray]] = None
    present: bool = True
    write_protected: bool = False


FDC_ABSENT = FdcDrive(present=False)

# The ctypes views over the images the oracle holds raw pointers into, kept alive while it is armed.
_fdc_views = []


def _fdc_bay_view(number, bay):
    """`(view or None, read_only)` for one bay, or a ValueError naming what is wrong with it — made BEFORE
    anything is armed, so a refused declaration leaves the model as it was."""
    if not isinstance(bay, FdcDrive):
        raise ValueError(f"drive {'AB'[number]}: an emu.FdcDrive, not {type(bay).__name__}")
    if bay.image is None:
        return None, False
    if not isinstance(bay.image, (bytes, bytearray)):
        raise ValueError(f"drive {'AB'[number]}: the image is a bytes (read-only) or a bytearray (writable), "
                         f"not {type(bay.image).__name__}")
    if len(bay.image) != FDC_IMAGE_BYTES:
        raise ValueError(f"drive {'AB'[number]}: {FDC_REFUSALS[FDC_REFUSE_GEOMETRY]} ({len(bay.image)} bytes; "
                         f"the model holds {FDC_IMAGE_BYTES}) — ruling R-D4-1 admits that geometry alone")
    if isinstance(bay.image, bytes):
        return (ctypes.c_uint8 * len(bay.image)).from_buffer_copy(bay.image), True
    return (ctypes.c_uint8 * len(bay.image)).from_buffer(bay.image), False


def fdc_arm(drive_a=FDC_ABSENT, drive_b=FDC_ABSENT, chip=None):
    """ARM the FDC/DMA model: from the next run on, the model owns the DMA block $ff8600..$ff860f and GPIP
    bit 5 (TRAP_MODEL.md, Phase 17). ``drive_a``/``drive_b`` are ``FdcDrive``s; ``chip`` the chip state every
    run starts from — bytes of ``fdc_state()``'s shape, or None for MR's power-on chip. Stays armed until
    ``fdc_disarm``. EVERY input is checked before anything is armed: a refused one is a ``ValueError`` that
    leaves the model DISARMED — never half-armed, never still holding the previous case's bays."""
    try:
        views = [_fdc_bay_view(number, bay) for number, bay in enumerate((drive_a, drive_b))]
        declared = None if chip is None else _chip_buffer(chip)
    except ValueError:
        fdc_disarm()
        raise
    _LIB.osh_fdc_arm(1)
    _fdc_views[:] = [view for view, _read_only in views if view is not None]
    for number, (bay, (view, read_only)) in enumerate(zip((drive_a, drive_b), views)):
        pointer = None if view is None else ctypes.addressof(view)
        refused = _LIB.osh_fdc_drive(number, pointer, FDC_IMAGE_BYTES if view is not None else 0, int(bay.present),
                                     int(view is not None), int(bay.write_protected), int(read_only))
        assert not refused, f"drive {'AB'[number]}: the oracle refused a bay this file vetted ({refused})"
    if declared is not None:
        _LIB.osh_fdc_declare(declared)


def fdc_disarm():
    """Every path back to the unarmed one, the drive bays forgotten and the chip back to MR's."""
    _LIB.osh_fdc_arm(0)
    _fdc_views.clear()


def fdc_armed():
    return bool(_LIB.osh_fdc_armed())


def _chip_buffer(data=None):
    buffer = (ctypes.c_uint8 * FDC_CHIP_BYTES)()
    if data is not None:
        if len(data) != FDC_CHIP_BYTES:
            raise ValueError(f"a chip state is {FDC_CHIP_BYTES} bytes (fdc.h's fdc_chip), not {len(data)}")
        ctypes.memmove(buffer, bytes(data), FDC_CHIP_BYTES)
    return buffer


def fdc_power_on_state():
    """The chip as MR (power-on) leaves it, as ``fdc_state()``'s bytes."""
    buffer = _chip_buffer()
    _LIB.osh_fdc_power_on(buffer)
    return bytes(buffer)


def _vet_fdc_armed(what):
    if not fdc_armed():
        raise RuntimeError(f"emu.{what} with the FDC model DISARMED: there is no chip to carry — arm it first "
                           f"(emu.fdc_arm(..., chip=...) declares a carried chip as it arms)")


def fdc_declare(chip):
    """The chip every following run starts from — what a harness carries from one slice to the next
    (R-D4-2): the ``fdc_state()`` an earlier run left. ARMED ONLY: arming re-declares MR's chip, so a
    declaration made before it would be silently discarded — refused instead."""
    _vet_fdc_armed("fdc_declare")
    _LIB.osh_fdc_declare(_chip_buffer(chip))


def fdc_state():
    """The chip (and the heads) as the most recent run LEFT it: opaque bytes, loaded whole by
    ``fdc_declare``. REFUSED while disarmed (no chip to carry) and after a run the model refused (its chip
    describes nothing: a refusal may come after the DMA advanced)."""
    _vet_fdc_armed("fdc_state")
    if _LIB.osh_fdc_refused():
        raise RuntimeError("emu.fdc_state after a run the FDC model REFUSED: that run's chip describes nothing "
                           "and is not carried")
    buffer = _chip_buffer()
    _LIB.osh_fdc_chip_now(buffer)
    return bytes(buffer)


def fdc_events():
    """The FDC's ORDERED TRANSACTION LEDGER from the most recent run, ``(kind, a, b)`` with ``kind`` a
    name of ``FDC_EVENTS`` — compared exactly between shores (R-D4-3). A ``poll`` entry's ``b`` is how
    many consecutive GPIP polls were served the byte ``a``: counted, not listed."""
    n = _LIB.osh_fdc_log_count()
    if not n:
        return []
    kinds, first, second = _LIB.osh_fdc_log_kinds(), _LIB.osh_fdc_log_a(), _LIB.osh_fdc_log_b()
    return [(FDC_EVENTS[kinds[i]], first[i], second[i]) for i in range(n)]


def fdc_causes():
    """Why the most recent run cannot be vouched for by the FDC model, as sentences — empty for a run
    it served (and for every unarmed one)."""
    causes = []
    refused = _LIB.osh_fdc_refused()
    if refused:
        causes.append(f"the FDC/DMA model refused {FDC_REFUSALS.get(refused, f'(code {refused})')} "
                      f"(detail {_LIB.osh_fdc_refused_at():#x})")
    if _LIB.osh_fdc_conflicts():
        causes.append(f"it declared {_LIB.osh_fdc_conflicts()} I/O byte(s) the ARMED FDC model owns, the first "
                      f"at {_LIB.osh_fdc_conflict_first():#x} — an io_seed constant or sequence on "
                      f"$ff8600..$ff860f, or a sequence on GPIP $fffa01, which the model would silently "
                      f"bypass; declare GPIP's other bits with hw_seed (R-D4-3)")
    if _LIB.osh_fdc_log_dropped():
        causes.append(f"its FDC transactions overflowed the ledger — {_LIB.osh_fdc_log_dropped()} past "
                      f"FDC_LOG_MAX ({FDC_LOG_MAX}) were DROPPED, so fdc_events() is truncated")
    return causes


def schedule_entries(schedule):
    """``[{...}]`` -> the flattened uint32 array BOTH sides take (os.h, "SCHEDULED WRITES").

    One implementation, for ``psg_seed_bytes``'s reason: ``run()`` installs it in the oracle and
    ``harness.differential`` hands the SAME array to the candidate's ``g_sched_reset``, so the two
    cannot describe different stores at different moments.

    Each entry is a dict naming its trigger and its store::

        {"pc": 0x64e, "nth": 3, "addr": 0x879, "width": 1, "value": 0x99}
        {"insn": 40,              "addr": 0x879, "width": 1, "value": 0x99}
        {"read": 0x466, "nth": 2, "addr": 0x466, "width": 4, "value": 0x35e}

    ``pc`` fires the store just before the ``nth`` execution of the instruction at that address
    (``nth`` defaults to 1); ``insn`` fires it before the run's Nth instruction (1 = the first) and
    has no candidate equivalent, so a differential refuses one (``harness.differential``); ``read``
    fires it before the ``nth`` READ OF THAT ADDRESS, which is the one trigger both of the oracle's
    DOORS can fire the same store from, because an address is the machine's where a PC belongs to one
    build (os.h, "READ TRIGGERS"; ``run_bench``). It has no candidate equivalent either.
    Every field is checked
    rather than masked: a width the model does not carry, a value that does not fit it or a store
    that leaves the image would otherwise be dropped by ``os_sched_store`` at run time, and a
    schedule that silently did nothing reads as a wait loop that simply never ended.
    """
    entries = list(schedule or ())
    if len(entries) > SCHED_MAX:
        raise ValueError(f"a run may schedule at most {SCHED_MAX} write(s) (os.h's OS_SCHED_MAX); "
                         f"this one declares {len(entries)}")
    flat = []
    for i, entry in enumerate(entries):
        unknown = set(entry) - set(SCHED_TRIGGER_KINDS) - {"nth", "addr", "width", "value"}
        if unknown:
            raise ValueError(f"schedule[{i}] carries unknown key(s) {sorted(unknown)}")
        named = [key for key in SCHED_TRIGGER_KINDS if key in entry]
        if len(named) != 1:
            raise ValueError(f"schedule[{i}] must name exactly one trigger: `pc` (with an optional "
                             f"`nth`), `insn`, or `read` (with an optional `nth`)")
        nth = entry.get("nth", 1)
        if "insn" in entry and "nth" in entry:
            raise ValueError(f"schedule[{i}] is an `insn` trigger, which fires once at a fixed "
                             f"instruction index — `nth` names an arrival count and applies only to "
                             f"a `pc` or `read` trigger")
        if not (isinstance(nth, int) and nth >= 1):
            raise ValueError(f"schedule[{i}]['nth'] = {nth!r} is not an arrival count (1 = the first)")
        if "insn" in entry and not (isinstance(entry["insn"], int) and entry["insn"] >= 1):
            raise ValueError(f"schedule[{i}]['insn'] = {entry['insn']!r} is not an instruction index "
                             f"(1 = the first instruction the run executes)")
        kind = SCHED_TRIGGER_KINDS[named[0]]
        trigger = entry[named[0]]
        # A READ trigger names an ADDRESS the run reads rather than an instruction it executes, so
        # what makes it arrivable is different: any address in RAM can be read, odd ones included (a
        # byte wait on an odd byte is an ordinary shape), and the bound is RAM's rather than the
        # image's for the store's reason below — the I/O page and the ROM are decoded by the models
        # in front of them, so a trigger there would count reads the two doors cannot both make.
        if kind == OS_SCHED_AT_READ and not (isinstance(trigger, int) and 0 <= trigger < RAM_END):
            raise ValueError(f"schedule[{i}]['read'] = {trigger!r} is not an address inside the "
                             f"machine's {RAM_END:#x} bytes of RAM, so no run can read it")
        if kind == OS_SCHED_AT_PC and not (isinstance(trigger, int) and 0 <= trigger < loader.IMAGE_SIZE
                                           and trigger % 2 == 0):
            # A 68000 fetches instructions at EVEN addresses inside the image, so a `pc` that is
            # odd, negative or out of range can never be arrived at. Left unchecked it reaches the
            # oracle as a `ctypes.c_uint32` (a negative silently becomes 0xffff_fffe), the wait runs
            # to the instruction cap, and the diagnostic sends the reader after "the trigger PC is
            # not the instruction the wait re-executes" — which is true and unhelpful.
            raise ValueError(f"schedule[{i}]['pc'] = {trigger!r} is not an even address inside the "
                             f"{loader.IMAGE_SIZE:#x}-byte image, so no run can ever arrive at it")
        for name in ("addr", "width", "value"):
            if name not in entry:
                raise ValueError(f"schedule[{i}] names no `{name}` — an entry is a whole store")
        addr, width, value = entry["addr"], entry["width"], entry["value"]
        if width not in SCHED_WIDTHS:
            raise ValueError(f"schedule[{i}]['width'] = {width!r} is not one of {SCHED_WIDTHS}")
        if not 0 <= value < (1 << (8 * width)):
            raise ValueError(f"schedule[{i}]['value'] = {value:#x} does not fit {width} byte(s)")
        # BOUNDED BY RAM, not by the image: off ROM mode the two are the same number, and in it an
        # agent store aimed at the I/O page or the ROM would land in bytes no read ever looks at
        # (the I/O decode answers those addresses) or be dropped by the read-only window. The
        # oracle and the candidate both bound the store at RAM's end, so this is also what keeps
        # the two sides storing the same set (shim.c's sched_fire, src/sched.c's os_sched_store).
        if not (0 <= addr and addr + width <= RAM_END):
            raise ValueError(f"schedule[{i}] stores {width} byte(s) at {addr:#x}, outside the "
                             f"machine's {RAM_END:#x} bytes of RAM")
        flat += [kind, trigger, nth, addr, width, value]
    return flat


# The empty install, built ONCE. run() re-installs the schedule before every run — an empty one
# included, so a list cannot leak into the next case — and the overwhelming majority of runs have
# nothing to declare, so the common path should allocate nothing. (Measured at ~1.3 us per run
# otherwise, against a ~115 us oracle run, and it repeats up to four times per poisoned case.)
_NO_SCHEDULE = (ctypes.c_uint32 * 1)()


def schedule_array(flat):
    """``flat`` as the uint32 array both sides are handed; the empty one is shared, not rebuilt."""
    return _NO_SCHEDULE if not flat else (ctypes.c_uint32 * len(flat))(*flat)


def wait_site_pcs(schedule, wait_sites):
    """The run's declared WAIT SITES as a tuple of PCs (os.h, "WAIT SITES").

    A site is the address of the instruction at which the ORIGINAL's wait RE-READS the byte it
    spins on — the store lands just before that instruction on both shores — and both shores count
    per site: the oracle its arrivals there, the candidate its ``sched_poll8`` calls naming it. What
    that buys over a run TOTAL is in os.h — with two waits in one run the totals can balance by
    cancellation while the two sides ran different loops.

    ``wait_sites`` defaults to the trigger PCs the schedule names, which is every case with ONE wait
    in it and needs no thought. A case whose run polls at a site NO entry stores on — the shape
    ``flip_screen`` has, where the first wait falls through on a byte the seed already holds — must
    name it, because the candidate's poll there would otherwise be uncounted, and an uncounted poll
    is the hole the sites close (``sched_poll8`` refuses one).
    """
    triggers = [entry["pc"] for entry in (schedule or ()) if "pc" in entry]
    sites = list(dict.fromkeys(triggers if wait_sites is None else wait_sites))
    if wait_sites is not None and len(sites) != len(list(wait_sites)):
        raise ValueError(f"wait_sites names the same PC twice ({[hex(s) for s in wait_sites]}) — a "
                         f"site is one wait, and two counters keyed the same way cannot be compared")
    if len(sites) > SCHED_SITE_MAX:
        raise ValueError(f"a run may declare at most {SCHED_SITE_MAX} wait site(s) (os.h's "
                         f"OS_SCHED_SITE_MAX); this one declares {len(sites)}")
    for site in sites:
        if not (isinstance(site, int) and 0 <= site < loader.IMAGE_SIZE and site % 2 == 0):
            raise ValueError(f"wait site {site!r} is not an even address inside the "
                             f"{loader.IMAGE_SIZE:#x}-byte image, so no run can ever arrive at it")
    missing = [pc for pc in triggers if pc not in sites]
    if missing:
        # Without this the entry reaches the oracle, its site is never counted, and it never comes
        # due — which surfaces as "the wait loop never ended" and points at the routine.
        raise ValueError(f"schedule trigger PC(s) {[hex(pc) for pc in missing]} are not among the "
                         f"declared wait sites {[hex(s) for s in sites]} — an entry fires on ITS "
                         f"SITE's count, so a trigger that is not a site can never come due")
    return tuple(sites)


def read_site_addrs(schedule):
    """The run's READ SITES as a tuple of addresses (os.h, "READ TRIGGERS").

    DERIVED, not declared: they are the distinct ``read`` trigger addresses the schedule names, in
    first-appearance order — the same derivation ``os_sched_read_sites`` makes in the shim, mirrored
    here so that the caller of a run can say which address each reported count is about, and so that
    a schedule naming more addresses than the model can hold is refused before it runs rather than
    leaving an entry unable to come due.

    Unlike a wait SITE there is nothing for a case to declare: a poll at a site no entry stores on is
    an ordinary shape (a bounded loop that gives up), but a READ count nothing stores on belongs to
    no wait and has no second column to be compared against.
    """
    sites = list(dict.fromkeys(entry["read"] for entry in (schedule or ()) if "read" in entry))
    if len(sites) > SCHED_READ_MAX:
        raise ValueError(f"a run's read triggers may name at most {SCHED_READ_MAX} address(es) "
                         f"(os.h's OS_SCHED_READ_MAX); this one names {len(sites)}")
    return tuple(sites)


def _install_schedule(schedule, wait_sites):
    """Install ``schedule`` in the oracle; return ``(flattened entries, the declared sites)``.

    Both go to the candidate too (``harness._seed_candidate_sched``), so the two sides cannot
    describe different stores OR key their counts differently.
    """
    flat = schedule_entries(schedule)
    sites = wait_site_pcs(schedule, wait_sites)
    reads = read_site_addrs(schedule)
    n = len(flat) // SCHED_FIELDS
    _LIB.osh_schedule(schedule_array(flat), n, schedule_array(list(sites)), len(sites))
    # The shim CLAMPS to OS_SCHED_MAX/OS_SCHED_SITE_MAX and reports what it kept. The encoders above
    # refuse an over-long list, so these can only fire when the two sides disagree about a cap — and
    # a run silently carrying fewer stores or sites than the case declared reads as a wait that
    # never ended.
    if _LIB.osh_sched_count() != n:
        raise RuntimeError(f"the oracle kept {_LIB.osh_sched_count()} of this run's {n} scheduled "
                           f"store(s) — its OS_SCHED_MAX and this file's disagree")
    if _LIB.osh_sched_site_count() != len(sites):
        raise RuntimeError(f"the oracle kept {_LIB.osh_sched_site_count()} of this run's "
                           f"{len(sites)} wait site(s) — its OS_SCHED_SITE_MAX and this file's "
                           f"disagree")
    # ...and the READ sites, which the shim derives from the entries it was just handed rather than
    # taking from this call: the two derivations agreeing is what makes the counts this file reports
    # back be about the addresses the case named.
    if _LIB.osh_sched_read_count() != len(reads):
        raise RuntimeError(f"the oracle derived {_LIB.osh_sched_read_count()} read site(s) from "
                           f"this run's schedule and this file derived {len(reads)} "
                           f"({', '.join(f'{addr:#x}' for addr in reads)}) — os_sched_read_sites "
                           f"and emu.read_site_addrs disagree")
    return flat, sites


def sched_read_sites():
    """The READ SITES the run that has just finished derived from its schedule, as addresses.

    Read back from the shim rather than re-derived in Python, so that a caller comparing two runs'
    counts is reading the list the counts are indexed by. ``read_site_addrs`` is the mirror that
    makes the two derivations checkable against each other (``_install_schedule``).
    """
    return tuple(_LIB.osh_sched_read_site(i) for i in range(_LIB.osh_sched_read_count()))


def sched_read_arrivals():
    """...and how many reads it made at each, in that same order.

    THE BENCH DOOR'S CROSS-CHECK IS THIS AGAINST ITSELF on the two runs of one case: the store lands
    on both sides from the same list, so a build that spun a different number of times ends with
    identical memory and nothing else could tell (``rom_bench``).
    """
    return tuple(_LIB.osh_sched_read_arrivals(i) for i in range(_LIB.osh_sched_read_count()))


def _sched_arrivals_text():
    """How far the run's triggers got, as the phrase every schedule diagnostic ends with.

    One spelling for the three of them (``run``'s overrun message, its never-came-due cause, and
    ``run_bench``'s), because "the trigger never arrived" and "the loop never got that far" are the
    two things a reader has to separate and the counts are what separate them.
    """
    parts = [f"{_LIB.osh_sched_arrivals()} arrival(s) at a trigger PC"]
    parts += [f"{count} read(s) of {addr:#x}"
              for addr, count in zip(sched_read_sites(), sched_read_arrivals())]
    return " and ".join(parts)


def _sched_never_came_due_text(n_scheduled):
    """The cause for a run whose declared store(s) did not all fire, or None when they did.

    ONE SPELLING for both doors. `run`'s and `run_bench`'s used to be two sentences with the same
    counts and different tails, which is a claim about the model stated twice — and the shorter tail
    ("the trigger is not what the build reads") had already lost the `pc`-trigger half that only
    `run` can have. The wording is `run`'s, because it is the one that covers both trigger kinds; the
    two callers differ only in how they carry it (a cause among others, or the whole raise).
    """
    applied = _LIB.osh_sched_applied()
    if not n_scheduled or applied == n_scheduled:
        return None
    return (f"{n_scheduled - applied} of its {n_scheduled} scheduled store(s) never came due — the "
            f"run made {_sched_arrivals_text()}, so either the trigger is not what the wait "
            f"re-executes (or re-reads) or `nth` names an arrival the loop never reached")


def hw_capture_profile():
    """``{address: byte}``: the machine the AUDIO-CAPTURE mode declares (50 Hz colour ST).

    Read from the shim rather than restated here, so a test can pin "the mode serves this" against
    "a case that declares this serves the same" without either side holding a copy of the constants.
    """
    profile = _LIB.osh_hw_capture_profile()
    # FILTERED BY THE MODE'S OWN MASK. The profile array is a designated initializer with a slot
    # per modeled address, so every slot the mask WITHHOLDS holds a fabricated 0 — returning those
    # as if the mode declared them hands a caller a byte the C side never serves, and a case that
    # fed the dict straight back in as a hw_seed would declare a fabrication (shim.c's
    # HW_CAPTURE_PROFILE_KNOWN says why the mask withholds them).
    known = _LIB.osh_hw_capture_profile_known()
    return {addr: profile[slot] for slot, addr in enumerate(HW_ADDRS) if known & (1 << slot)}


def hw_events():
    """The modeled hardware bytes' whole ordered READ stream from the most recent ``run()``.

    A list of ``(address, value)`` in the order the run read them, an UNDECLARED read included (it
    is served 0 and recorded in ``hw_unseeded``). This is the entire observable effect of such a
    read: it touches no image byte, and the branch it steers may leave no trace either, so
    ``harness.differential`` compares this stream against the candidate's (``src/hw.c``).
    """
    n = _LIB.osh_hw_count()
    slots, vals = _LIB.osh_hw_log_slots(), _LIB.osh_hw_log_vals()
    return [(HW_ADDRS[slots[i]], vals[i]) for i in range(n)]


def hw_writes():
    """Every off-image STORE the most recent ``run()`` made, in order: ``(address, width, value)``.

    ``address`` is the 24-bit bus form, ``width`` the store's byte count (1, 2 or 4) and ``value``
    what it stored, masked to that width. These stores reach no image byte — the memory callbacks
    drop them — so this list is their whole observable effect, and ``harness.differential`` compares
    it against the candidate's (``src/hw.c``'s ``hw_write8/16/32``).
    """
    n = _LIB.osh_hw_write_count()
    if not n:
        return []                # the ordinary case: three FFI calls bought an empty list
    addrs, widths, vals = (_LIB.osh_hw_write_addrs(), _LIB.osh_hw_write_widths(),
                           _LIB.osh_hw_write_vals())
    return [(addrs[i], widths[i], vals[i]) for i in range(n)]


def _hw_addrs_of(mask):
    """The modeled addresses a slot mask names — the shape every hardware refusal reports in."""
    return [addr for slot, addr in enumerate(HW_ADDRS) if mask & (1 << slot)]


def hw_unseeded_addrs():
    """The modeled addresses the last ``run()`` read while nothing had declared them.

    Deliberately NOT a raise: see ``run()``. A bare ``run()`` drives a game's relocator, its Copylock
    and its bootstrap, whose hardware reads are nobody's enumerated list — so the refusal lives in
    ``harness.differential``, where a fabricated byte could produce a false green, and this is what
    it reads.
    """
    return _hw_addrs_of(_LIB.osh_hw_unseeded())


def hw_file():
    """The declared hardware bytes a modeled read is served from, as ``bytes`` indexed by slot."""
    return bytes(ctypes.cast(_LIB.osh_hw_file(), _HwFileP).contents)


def psg_events():
    """The direct path's whole ordered access stream from the most recent ``run()``.

    A list of ``(kind, reg, value)``, ``kind`` being ``os_map.OS_PSG_EVENT_WRITE`` or
    ``OS_PSG_EVENT_READ``; ``value`` is what a write stored, or what a read was served. This — not
    ``psg_writes()`` below — is what ``harness.differential`` compares against the candidate's,
    because a reconstruction that reads the WRONG register still writes the right one: its write
    stream and the register file it leaves are identical to a correct one's, and only the read
    entries separate them.
    """
    n = _LIB.osh_psg_count()
    kinds, regs, vals = _LIB.osh_psg_kinds(), _LIB.osh_psg_regs(), _LIB.osh_psg_vals()
    return [(kinds[i], regs[i], vals[i]) for i in range(n)]


def _psg_write_projection(events):
    """The ``(reg, value)`` writes of an access stream, in order — see ``psg_writes``."""
    return [(reg, value) for kind, reg, value in events
            if kind == os_map.OS_PSG_EVENT_WRITE]


def psg_writes():
    """(reg, val) YM2149 **writes** captured during the most recent ``run()``, in order.

    The write-only projection of ``psg_events()``, and an unchanged contract: it is the audio
    extractor's data feed and every project's ``psg_writes()`` consumer rests on it holding writes
    and nothing else.

    ``run()`` resets the capture each call, so this is exactly that call's PSG traffic —
    one VBL frame's worth when ``run()`` drove the sound driver's ``REFRESH``. It is always the
    WHOLE of that traffic: a run whose accesses overflowed the shim's ledger is rejected by ``run()``
    rather than reported truncated (see ``osh_psg_dropped``).
    """
    return _psg_write_projection(psg_events())


def heap_overlaps_program():
    """Does the modeled Malloc heap sit inside the loaded program?

    If so, any block the model hands out lands ON TOP of the program's own code/data.
    ``loader.PROGRAM_END`` is None until ``load_image()`` has run — no program is loaded then, so
    there is nothing a block could overwrite.
    """
    return loader.PROGRAM_END is not None and OS_HEAP_BASE < loader.PROGRAM_END


def poked_input_overlaps_program():
    """Does the harness-poked input block sit inside the loaded program? (os_map's predicate.)"""
    return os_map.poked_input_overlaps_program(loader.LOAD_BASE, loader.PROGRAM_END)


def _vet_rom_mode_is_modelless(entry, traps_served):
    """Reject a ROM-mode run the TOS trap MODEL served any door of — the mode's own FALSE GREEN.

    ROM mode's whole claim is that the model is not installed: ``shim.c`` neither patches the vector
    table nor dispatches on its magic PCs, so a ``trap #13`` is taken through the image's own table
    into the ROM's real handler. ``harness._vet_os_memory_map`` skips its entire region map on the
    strength of that — the Malloc arena, the poked-input block and the staged-file window are the
    MODEL's regions, and no door that reads or writes them can run. A claim is worth re-testing from
    the other side, so it is re-tested after every run rather than trusted once.

    It lives here rather than in ``harness.differential`` for ``_vet_no_malloc_over_program``'s
    reason: a bare ``run()`` — an oracle-only test, the poison re-run inside
    ``harness._attribution_check`` — is covered too, and a run through the model instead of through
    the ROM describes nothing about the ROM whoever made it.

    It is tested against the TOTAL of every trap served, not the per-door tallies: the GEMDOS file
    doors, ``Super`` and ``Mfree`` bump none of those, and the staged-file window is exactly the
    region the harness stops checking — so a per-door test would be blind to the one door whose
    omission it stands in for.
    """
    if not (ROM_MODE and traps_served):
        return
    raise AssertionError(
        f"function @ {entry:#x}: the oracle served {traps_served} modelled TOS trap(s) in ROM mode, "
        f"where no trap model is installed and no such door can run. Either shim.c's ROM-mode gate "
        f"has come undone — in which case this run went through the MODEL's TOS instead of the "
        f"image's own ROM — or the ROM window was disarmed and this run was not in ROM mode at all. "
        f"Nothing about this result describes the ROM.")


def _vet_no_store_into_rom(entry, rom_stores):
    """Reject a run that stored into the ROM window — the other end of the same FALSE GREEN.

    The machine drops such a store and so does the oracle, but a RECONSTRUCTION's identical store
    lands in its own image buffer: the two images then diverge at an address the oracle cannot
    produce, and the difference names the ROM address rather than the reason. Refused by name
    instead, and here rather than in the harness so that a bare ``run()`` is covered too — a run
    that scribbled on the ROM entered the function with a pointer the real machine never hands it.
    """
    if not (ROM_MODE and rom_stores):
        return
    raise AssertionError(
        f"function @ {entry:#x}: the oracle made {rom_stores} store(s) into the ROM window "
        f"({ROM_BASE:#x}..{ROM_END - 1:#x}). The machine drops them and so does the oracle, but a "
        f"candidate's C writes its own buffer, so the two images diverge at an address neither side "
        f"can explain. The case is entering the function with a pointer the real machine never "
        f"hands it.")


def _vet_no_poked_input_read(poked_input_calls):
    """Reject a run in which a trap reached poked input that lies inside the program — a FALSE GREEN.

    Reachable only under the ``tos_poked_input_unused`` waiver (see harness._vet_os_memory_map),
    which claims the game reads NONE of that state — no Bconstat/Bconin/Crawio, no Random, no
    Giaccess, no Kbdvbase. That claim is what lets the program cover the block, so it is re-tested
    after every run rather than trusted once, exactly as the Malloc waiver's is above.

    Without it the claim would only ever be checked at the point a TEST stages a poke, which is a
    different claim: the game's own reads would go unwatched. They are the dangerous half. A
    ``Bconin`` in code that exists only after a depack reads the block — i.e. the program's own
    instruction bytes, which are nonzero — so the model reports a keystroke pending, hands back four
    bytes of the game's code as the key, and CLEARS four bytes of code at OS_CON_PENDING. Both sides
    do it identically from the same os.h, so the diff is clean and the case proves nothing.

    ``poked_input_calls`` counts SERVICED traps rather than looking at the block's bytes: Bconstat
    and a Giaccess read leave it untouched, and a poked-input read is no less fabricated for being
    read-only. It counts the WRITING traps too — a Giaccess write stores into the register file,
    Bconin clears the pending flag — because under the overlap those land on the game's code, which
    is the worse half of the same hazard.
    """
    if not (poked_input_calls and poked_input_overlaps_program()):
        return
    cfg = project.current()
    raise AssertionError(
        f"the oracle served {poked_input_calls} trap(s) reaching the harness-poked input block "
        f"({os_map.OS_CON_PENDING:#x}..{os_map.OS_POKE_BLOCK_END - 1:#x}) while that block lies "
        f"inside {cfg.name}'s program, which loads at {loader.LOAD_BASE:#x} and ends at "
        f"{loader.PROGRAM_END:#x}. The trap read — and Bconin/Crawio then cleared — the game's own "
        f"code, and the candidate mirrors the same addresses through os.h, so BOTH sides mangle the "
        f"same bytes and the diff comes back clean while proving nothing. {cfg.name}'s "
        f"`tos_poked_input_unused = true` in {cfg.dir / project.CONFIG_NAME} is therefore false: "
        f"drop it and move the block (include/os.h + its mirror in recreate_kit/os_map.py) above "
        f"the program, or raise load_base.")


def _vet_no_malloc_over_program(malloc_calls):
    """Reject a run that served a Malloc from a modeled heap overlapping the program — a FALSE GREEN.

    Reachable only under the ``tos_malloc_unused`` waiver (see harness._vet_os_memory_map), which
    claims the game issues no GEMDOS Malloc. If that claim is wrong the diff does not merely become
    unreliable, it becomes actively misleading, so the claim is re-tested after every run rather
    than trusted once. It lives here, not in harness.differential(), so that a bare ``emu.run()``
    (an oracle-only test, the poison re-run inside harness._attribution_check) is covered too.

    ``malloc_calls`` counts SERVICED Malloc traps rather than looking at the bump pointer: a
    Malloc whose rounded size is 0 — canonically ``Malloc(-1)``, GEMDOS's "how big is the largest
    free block?" query — is fully serviced and returns a block at the arena base without moving the
    pointer, so a pointer test would let exactly that case through.
    """
    if not (malloc_calls and heap_overlaps_program()):
        return
    cfg = project.current()
    raise AssertionError(
        f"the oracle served {malloc_calls} GEMDOS Malloc call(s) while OS_HEAP_BASE "
        f"({OS_HEAP_BASE:#x}) lies inside {cfg.name}'s program, which ends at "
        f"{loader.PROGRAM_END:#x}. The block was handed out ON TOP of the program's own code/data "
        f"— and the candidate mirrors the same OS_HEAP_BASE by convention, so BOTH sides scribble "
        f"the same bytes over the same program bytes and the diff comes back clean while proving "
        f"nothing. A green result on this run is not evidence of anything. {cfg.name}'s "
        f"`tos_malloc_unused = true` in {cfg.dir / project.CONFIG_NAME} is therefore false: drop it "
        f"and set `heap_base` in the same file to an address above the program (the kit installs it "
        f"into both sides), or lower load_base.")


def _vet_heap_within_bounds(heap_end):
    """Reject a run whose Malloc arena grew past its ceiling — the OTHER end's FALSE GREEN.

    Only the arena's BASE is vetted at import (harness._vet_os_memory_map): where it starts is a
    project's choice and is checked against the program and the model's other fixed regions. How far
    it GROWS is not a choice at all — the bump allocator moves upward for as long as the game asks —
    so a base that was legal at import says nothing about the seventh allocation, and until this
    guard existed nothing looked at the pointer.

    What that costs is a whole class of silent run. A block handed out over the staged-file table
    overwrites the entries os_fopen reads, and one handed out over a project's own scratch map
    overwrites the stub the case poked. Both are plain image writes served identically to the oracle
    and the candidate, so the two corrupted runs compare EQUAL and the case reports green.

    The ceiling is the resolved OS_FS_TABLE, narrowed by project.toml's optional ``heap_limit`` for
    a project whose free window ends lower (HEAP_LIMIT above). ``heap_end`` is the bump pointer at the
    END of the run — shim.c resets it to the base at every osh_run — so this measures one run's
    demand, which is what a differential case is.
    """
    if heap_end <= HEAP_LIMIT:
        return
    raise AssertionError(
        f"the oracle's Malloc arena grew to {heap_end:#x}, past the {HEAP_LIMIT:#x} ceiling "
        f"({heap_limit_source()}) — the blocks it handed out reach into memory the model owns, and "
        f"the candidate mirrors the same arena, so BOTH sides scribble the same bytes over the same "
        f"region and the diff comes back clean while proving nothing. The arena starts at "
        f"{OS_HEAP_BASE:#x} ({heap_base_source()}), so this run asked for "
        f"{heap_end - OS_HEAP_BASE:#x} bytes and the window is only "
        f"{HEAP_LIMIT - OS_HEAP_BASE:#x}. Either the case allocates more than the game does, or "
        f"{_cfg.name}'s arena needs a wider window: lower `heap_base`, or move whatever sits above "
        f"it and raise `heap_limit` in {_cfg.dir / project.CONFIG_NAME}.")


def _declared_hw_door(passed_hw_seed, hw_seed):
    """How a run's modelled-hardware declaration got here: `hw_seed`, `io_seed`, or both.

    `seed_split` routes every Phase-7 NAMED SLOT out of `io_seed` and into `hw_seed` before the
    audio-capture guards read either, so a refusal that said "a hw_seed was passed" unconditionally
    would name a parameter the case never wrote — and send its author looking for a seed that is not
    in their call.
    """
    routed = sorted(set(hw_seed) - set(passed_hw_seed or {}))
    if not routed:
        return "a hw_seed was passed"
    named = ", ".join(f"{addr:#x}" for addr in routed)
    if not passed_hw_seed:
        return (f"an io_seed declaring {named} was passed, which `emu.seed_split` routes into the "
                f"modelled-hardware seed (the Phase-7 NAMED SET owns those addresses)")
    return (f"a hw_seed was passed, and an io_seed declaring {named}, which `emu.seed_split` routes "
            f"into the same seed")


def run(image, entry, regs=None, max_insns=200_000, stop_pc=0, psg_seed=None, hw_seed=None,
        io_seed=None, schedule=None, wait_sites=None):
    """Run ``entry`` on a copy of ``image``. Return (final_image, writes, out_regs).

    ``regs`` maps register name -> value (e.g. {"a1": 0x1e000}); A7 is forced to STACK_TOP.
    ``stop_pc`` is an optional checkpoint PC: with it set, the run stops when it reaches that
    address instead of only at rts — the way to diff a function that never returns (its final
    memory is trustworthy at the checkpoint). ``writes`` is {addr: byte} for every byte the
    code stored (stack writes included) — and it is INCOMPLETE, silently, on a run that made more
    than ``MAX_WRITES`` write events, which ``out_regs["writes_truncated"]`` is how to find out.
    ``out_regs`` holds every register the run leaves —
    ``REPORTED_REGS``, i.e. d0..d7 and a0..a6 at return (A7 is the harness's own; ``min_a7`` reports
    the only thing about it a case can use) — plus the ledger entries appended below.

    ``psg_seed`` is ``{register: value}``, the contents the case declares the YM2149 held on entry —
    an ordinary test input, exactly like a poked keystroke, and the ONLY way a direct ``$ff8800``
    read-back of a register this run has not written can be served. A read of any other register
    refuses the run and names the registers to declare, because a read-modify-write preserves
    precisely the bits nothing wrote and inventing them is a false green (TRAP_MODEL.md, Phase 6).
    Registers are re-seeded before every run, so a seed never leaks into the next case.

    ``hw_seed`` is ``{address: value}`` over the modeled hardware set (``HW_ADDRS``, built from the
    ``.so``'s own table: the MFP GPIP byte, the shifter's sync byte and its two video-counter
    bytes), the same kind of declared input for a byte that steers a branch — or, for the counter
    pair, one a routine hashes into an arithmetic result (TRAP_MODEL.md, Phase 7). It too is
    re-installed before every run. **An UNDECLARED modeled read does not raise here**, unlike an
    undeclared PSG register: it is served the 0 it has always been served, and reported in
    ``out_regs["hw_unseeded"]`` for ``harness.differential`` to refuse the case on. A bare ``run()``
    drives relocators, Copylock and bootstrap code whose hardware reads are nobody's enumerated
    list, and a false green needs something being verified — which a bare run is not. A SECOND read
    of a VOLATILE address in one run is reported the same way, in ``out_regs["hw_reread"]``: one
    declaration is one byte, and the counter cannot have held it twice.

    ``schedule`` is the list of stores an EXTERNAL AGENT makes while the run is in flight — the ACIA
    interrupt storing a release scancode a busy-wait is spinning on, the VBL bumping a frame counter
    (``schedule_entries`` gives the shape; TRAP_MODEL.md, Phase 8). It too is re-installed before
    every run. An entry that never came due sinks the run: a wait loop whose agent never fired ran
    to the instruction cap, and reporting only "did not reach rts" would name the symptom.

    ``io_seed`` is ``{address: byte}`` (or ``write_through(byte)`` / ``store_not_reached(byte)``) over
    ANY byte of the I/O page the named models do not own
    (TRAP_MODEL.md, Phase 15) — ``{0xff8260: 0x02}`` for the shifter's resolution byte XBIOS
    ``Getrez`` reads. A declared byte is a per-run CONSTANT served on every read of it; an
    undeclared one is unchanged, the silent 0 an off-image read has always answered, counted in
    ``out_regs["io_unmodeled_reads"]`` and refused in ROM mode by ``harness.differential``. It too
    is re-installed before every run. Declaring an address one of the named models owns is a
    ``ValueError`` rather than a silent override — see ``io_seed_entries``.

    ``wait_sites`` is the list of PCs at which this run BUSY-WAITS, and it defaults to the trigger
    PCs the schedule names — which is right for every run with one wait in it. Arrivals are counted
    per site, not per run, so that ``harness.differential`` can compare them against the candidate's
    polls wait by wait; a run with a second wait the schedule does not store on must name it here or
    that wait goes uncounted (os.h, "WAIT SITES", has what a run TOTAL loses).
    """
    regs = regs or {}
    # ONE DOOR, TWO MODELS: a named slot declared through `io_seed` becomes a `hw_seed` entry here,
    # BEFORE the audio-capture guards below — so the mode's refusal of a case-declared hardware byte
    # covers a routed declaration exactly as it covers a direct one. Routed or direct, the mode
    # installs its own profile over it and the case's claim would be silently ignored.
    passed_hw_seed = hw_seed        # ...and what the CASE wrote, so a refusal can name its door
    hw_seed, io_seed, io_seq = seed_split(hw_seed, io_seed)
    if audio_capture_on():
        # ONE-SIDED CAPTURE. The mode is oracle-global, so a run can be made under someone else's
        # capture — an extractor in the same process, a block that raised on its way out — and every
        # read it answers is then shim.c's invention rather than the game's data. `audio_capturing()`
        # is the only thing that can say the run MEANT to be there, so a run outside one is refused
        # rather than served fabricated bytes it never asked for. (harness.differential's
        # _vet_audio_capture_off is the same refusal one level up; this one also covers the direct
        # emu.run callers, which is most of a project's PSG cases.)
        if not _capture_scopes:
            raise RuntimeError(
                f"function @ {entry:#x} was run while the AUDIO-CAPTURE mode is armed, but this run "
                f"did not opt into it. Under the mode a $ff8800 read of a register nothing declared "
                f"is answered 0 and the register file spans runs, so the result is the shim's "
                f"invention — valid for an extractor reading the ORIGINAL's register stream, never "
                f"for anything being verified. Scope the capture with `with emu.audio_capturing():` "
                f"if this run is part of one, or disarm it (emu.audio_capture(False)) — most likely "
                f"an earlier block left it armed.")
        if psg_seed is not None:
            raise RuntimeError(
                "a psg_seed was passed while the audio-capture mode is armed. The two make opposite "
                "claims about an unknown register — the seeded model refuses to read one, the "
                "capture mode serves it as 0 — and the capture's register file spans runs, so the "
                "seed would be ignored. Disarm the mode (emu.audio_capture(False), or scope it with "
                "`with emu.audio_capturing():`) or drop the seed.")
        if hw_seed is not None:
            raise RuntimeError(
                f"{_declared_hw_door(passed_hw_seed, hw_seed)} while the audio-capture mode is "
                f"armed. The mode DECLARES the modeled hardware bytes itself — the 50 Hz colour-ST "
                f"profile a replayer picks its tempo from — and installs that profile over this "
                f"seed, so the case's declaration would be silently ignored "
                f"(emu.hw_capture_profile() is what the run would really read). Disarm the mode "
                f"(emu.audio_capture(False), or scope it with `with emu.audio_capturing():`) or "
                f"drop the declaration.")
    install_chip_seeds(psg_seed, hw_seed)
    _install_io_seed(io_seed)   # ...and the DECLARED I/O MAP (Phase 15), for the same reason
    _install_io_seq(io_seq)     # ...and the DECLARED SEQUENCES (Phase 16), for the same reason
    # ...and the external agent's stores, unconditionally for the same reason: a schedule left
    # installed would fire inside the next case, which under -n auto is not even a stable one.
    scheduled, sites = _install_schedule(schedule, wait_sites)
    _install_rom_window()   # ...and the memory map, for the same reason: it is process-global too

    mem = bytearray(image)
    Buf = ctypes.c_uint8 * loader.IMAGE_SIZE
    buf = Buf.from_buffer(mem)

    dregs = (ctypes.c_uint32 * 8)(*[regs.get(n, 0) & 0xFFFFFFFF for n in _DREG_NAMES])
    aregs = (ctypes.c_uint32 * 8)(*[regs.get(n, 0) & 0xFFFFFFFF for n in _AREG_NAMES])
    out = (ctypes.c_uint32 * len(REPORTED_REGS))()

    reached = _LIB.osh_run(buf, loader.IMAGE_SIZE, entry & 0xFFFFFFFF, dregs, aregs,
                           STACK_TOP, SENTINEL, stop_pc & 0xFFFFFFFF, max_insns, out)
    # A TERMINATED RUN IS "REACHED", AND THAT IS NOT WHAT A CHECKPOINT CASE ASKED FOR. `osh_run`
    # stops a GEMDOS Pterm at the sentinel, so its boolean cannot tell the two endings apart
    # (TRAP_MODEL.md, Phase 13): a run that terminates BEFORE the `stop_pc` it was given comes back
    # reporting success, and its memory would then be compared at the Pterm rather than at the point
    # the case chose. Refused, loudly and by name, because the case's own claim is about that point.
    # A run with no `stop_pc` is left alone: terminating IS an ending for a routine that has no
    # `rts`, and `out_regs["terminated"]` below is how a caller asks which one it got.
    if reached and stop_pc and _LIB.osh_terminated():
        raise RuntimeError(f"function @ {entry:#x} ended at a GEMDOS Pterm before reaching "
                           f"checkpoint {stop_pc:#x}; its final memory is the state at the "
                           f"termination, not at the point this case asked for. Move the checkpoint "
                           f"before the trap, or drop it and diff the terminated run")
    if not reached:
        where = f"checkpoint {stop_pc:#x}" if stop_pc else "rts"
        # A schedule that never fired is the likeliest cause of an overrun on a routine that has a
        # wait loop, and the cap's own message would send the reader to max_insns instead. Say which
        # entries came due, so "the trigger PC is wrong" and "the loop never got there" are separable.
        stalled = ""
        if scheduled:
            n_entries = len(scheduled) // SCHED_FIELDS
            stalled = (f"; its schedule of {n_entries} store(s) made "
                       f"{_LIB.osh_sched_applied()} of them, after {_sched_arrivals_text()} — an "
                       f"entry that never came due leaves the wait loop spinning")
        raise RuntimeError(f"function @ {entry:#x} did not reach {where} within {max_insns} "
                           f"instructions; final memory is mid-execution, not trustworthy{stalled}")
    # The independent reasons a run's result may be fabricated. They are reported TOGETHER rather
    # than as a first-match: a run can hit more than one, and naming only the first sends the reader
    # off to fix that one and hit the identical message again. The PSG causes are named
    # specifically because otherwise they read as a puzzling "unmodeled OS call" on a run whose
    # every trap WAS modeled. See tools/recreate_kit/TRAP_MODEL.md, Phase 3.
    causes = []
    if _LIB.osh_unmodeled():
        causes.append("an OS call (e.g. Bconin with no key staged, an unstaged file, GEM) "
                      "has no model")
    if _LIB.osh_psg_mixed_paths():
        causes.append("it used XBIOS Giaccess AND the PSG ports ($ff8800/$ff8802) directly in one "
                      "run — the modeled register file only sees Giaccess, so a read from it may "
                      "be stale")
    if _LIB.osh_psg_unmodeled():
        causes.append("it accessed the PSG ports ($ff8800/$ff8802) in a way the model cannot serve "
                      "— a READ of the write-only data port $ff8802 (the chip reads back through "
                      "$ff8800), a SELECT of a register number above 15 (the chip requires the "
                      "select byte's upper nibble to be zero), or an access outside the byte "
                      "select/data protocol")
    if _LIB.osh_psg_no_select():
        causes.append(
            f"it accessed the PSG ports ($ff8800/$ff8802) to READ back a register before anything "
            f"SELECTED one, which the model cannot serve: a $ff8800 read answers the LATCHED "
            f"register, and with no `move.b #<reg>,$ff8800` before it there is no latched register "
            f"to answer from — the 0 the model would otherwise start at is this file's convention, "
            f"not the chip's state. Enter the routine at (or past) its own select, or run the "
            f"caller that performs it. Unlike an undeclared register this is NOT seedable: the "
            f"select is an instruction the run either executes or does not")
    unseeded = _LIB.osh_psg_unseeded()
    if unseeded:
        undeclared = [reg for reg in range(PSG_NREGS) if unseeded & (1 << reg)]
        # The wording keeps BOTH phrases the older cause had — "accessed the PSG ports" and "cannot
        # serve" — because a refused PSG read is matched by substring outside this file
        # (projects/wonderboy/notes/portability_predictions.py, projects/joust's trap battery), and a
        # rename would silently stop those matching rather than fail loudly.
        causes.append(
            f"it accessed the PSG ports ($ff8800/$ff8802) to READ register(s) "
            f"{', '.join(str(reg) for reg in undeclared)}, which the model cannot serve as this "
            f"case is written: nothing declared their contents — no psg_seed set them and no write "
            f"in this run did — and it will not invent what the chip held on entry, because a "
            f"read-modify-write preserves exactly the bits nothing wrote. Declare them as the input "
            f"they are, with the byte the chip really held: "
            f"psg_seed={{{', '.join(f'{reg}: <byte>' for reg in undeclared)}}}")
    dropped_psg_writes = _LIB.osh_psg_dropped()
    if dropped_psg_writes:
        causes.append(f"its PSG accesses overflowed the ledger — {dropped_psg_writes} access(es) "
                      f"past os.h's OS_PSG_LOG_MAX cap were DROPPED, so psg_writes() is a truncated "
                      f"register stream, not this run's whole one")
    # A wide read of a modeled hardware byte is recorded on every run, but it is only a CAUSE here
    # under audio capture — where the extractor has no second chance and no diff to catch it. Off
    # the mode it stays what it has always been for a bare run (an off-image 0), and
    # harness._vet_hw_reads_are_declared is what refuses it in a differential, which is where a
    # fabricated neighbour could produce a false green. Same split as the undeclared read above.
    # The hardware read ledger's OWN truncation, however, is a cause for EVERY caller — the split
    # above is about a fabricated byte, and this is about hw_events() reporting a truncated stream as
    # a complete one. A bare emu.run reader has no diff to notice it, which is precisely why the PSG
    # ledger's sibling counter is a cause too. Reachable: a poll loop on $fffa01 does 4,096 reads.
    dropped_hw_reads = _LIB.osh_hw_dropped()
    if dropped_hw_reads:
        causes.append(f"its modeled hardware reads overflowed the ledger — {dropped_hw_reads} "
                      f"read(s) past os.h's OS_HW_LOG_MAX cap were DROPPED, so hw_events() is a "
                      f"truncated read stream, not this run's whole one")
    # The WRITE ledger's truncation, on the same footing and for the same reason: a truncated store
    # stream reported as a complete one is a comparison that silently stops looking.
    dropped_hw_writes = _LIB.osh_hw_write_dropped()
    if dropped_hw_writes:
        causes.append(f"its hardware writes overflowed the ledger — {dropped_hw_writes} store(s) "
                      f"past os.h's OS_HW_WRITE_LOG_MAX cap were DROPPED, so hw_writes() is a "
                      f"truncated store stream, not this run's whole one")
    # ...and the DECLARED I/O MAP's ledger, on the same footing and for the same reason again.
    dropped_io_reads = _LIB.osh_io_dropped()
    if dropped_io_reads:
        causes.append(f"its declared I/O reads overflowed the ledger — {dropped_io_reads} read(s) "
                      f"past os.h's OS_IO_LOG_MAX cap were DROPPED, so io_events() is a truncated "
                      f"read stream, not this run's whole one")
    # The addresses come from the mask, never from a restated pair: the modeled set grows (os.h owns
    # it), and a message naming two of four would send the reader looking at the wrong register.
    if audio_capture_on() and _LIB.osh_hw_wide():
        wide_reads = _hw_addrs_of(_LIB.osh_hw_wide())
        causes.append(f"under audio capture it read the modeled hardware byte(s) "
                      f"{', '.join(f'{addr:#x}' for addr in wide_reads)} at 16 or 32 bits, and only "
                      f"a BYTE read of one is modeled — a wider one takes in neighbouring registers "
                      f"the model would have to fabricate as 0. Under the mode only the two "
                      f"machine-profile bytes are declared at all (hw_capture_profile()); the rest "
                      f"of the set reads an undeclared 0 there, by design")
    # The external agent's own two failures. An entry that never came due means the run is not the
    # one the case describes — the trigger PC was never reached, or was reached fewer times than
    # `nth` — and a refused store means os_sched_store would not make it (a straddle of the image's
    # top; the width and value are already checked in schedule_entries). Both leave the byte the case
    # declared unwritten, which on a wait loop is the difference between a modeled run and a hang.
    never_came_due = _sched_never_came_due_text(len(scheduled) // SCHED_FIELDS)
    if never_came_due:
        causes.append(never_came_due)
    if _LIB.osh_sched_refused():
        causes.append(f"{_LIB.osh_sched_refused()} of its scheduled store(s) could not be made — "
                      f"the store leaves the {loader.IMAGE_SIZE:#x}-byte image")
    causes.extend(fdc_causes())
    if causes:
        raise RuntimeError(f"function @ {entry:#x} hit unmodeled OS behaviour: "
                           + "; also, ".join(causes)
                           + "; its result is fabricated, not trustworthy")

    writes = _ledgered_writes(mem)
    out_regs = dict(zip(REPORTED_REGS, out))
    # THE WRITE LEDGER'S OWN TRUNCATION, REPORTED RATHER THAN REFUSED — and it is the quietest of
    # the three ledgers: the PSG's and the hardware's each COUNT what they dropped, while shim.c's
    # `logw` simply stops recording at MAX_WRITES. `writes` above is keyed by ADDRESS, so a caller
    # counting it sees distinct BYTES and cannot tell a capped run from a complete one.
    #
    # NOT A CAUSE, and the split is the one this file already makes for a wide hardware read: a
    # truncated write ledger does not FABRICATE anything — the final memory is exact and every
    # register is the run's own — it only makes one ancillary product incomplete. Bare `emu.run`
    # callers who never look at `writes` are served (a Copylock run into the blob legitimately
    # fills the ledger and is compared on its MEMORY), and `harness.differential`, which is where a
    # write set becomes a claim, refuses it — `_vet_write_ledger_below_cap`. Same shape as
    # `_vet_hw_reads_are_declared` above: recorded for every run, refused where it could go green
    # for the wrong reason.
    out_regs["writes_truncated"] = _writes_truncated()
    # Which ENDING this run had: True when it stopped at a GEMDOS Pterm rather than at its rts or its
    # checkpoint. `osh_run`'s boolean says only that it ended somewhere defined, so a case pairing a
    # checkpoint diff with a "this routine never returns" proof needs this to say WHY it did not
    # return — without it such a pair passes on a terminating path while proving nothing.
    out_regs["terminated"] = bool(_LIB.osh_terminated())
    # ...and the other half of the same question: True when it stopped at its `stop_pc` rather than at
    # its rts. A run given a checkpoint may still return first (a routine that only SOMETIMES reaches
    # the PC a case stops at — a wait that blocks only when nothing it waits for came), and
    # `osh_run`'s boolean is one "reached" for both.
    out_regs["checkpoint"] = bool(stop_pc) and _LIB.osh_final_pc() == stop_pc
    out_regs["min_a7"] = _LIB.osh_min_a7()   # deepest stack pointer; used to vet diff exclude bands
    out_regs["heap"] = _LIB.osh_heap()       # Malloc bump pointer at the end of the run (diagnostics)
    out_regs["malloc_calls"] = _LIB.osh_malloc_count()   # serviced GEMDOS Malloc traps this run
    out_regs["poked_input_calls"] = _LIB.osh_poked_input_calls()  # ...and traps reading poked input
    out_regs["ninsns"] = _LIB.osh_num_insns()  # instructions executed (perf profiling)
    out_regs["cycles"] = _LIB.osh_num_cycles()  # 68000 clock cycles executed (perf profiling)
    # ROM MODE only, and always 0 elsewhere: stores this run aimed at the ROM window. They are
    # dropped, as they are on the machine — but a RECONSTRUCTION's store there lands in its own
    # buffer, so the pair would diverge with the oracle unable to produce the difference.
    # harness.differential is what refuses it; a bare run only reports it.
    out_regs["rom_stores"] = _LIB.osh_rom_stores()
    # ...and every trap the MODEL served, whatever door. ROM mode requires this to be 0.
    out_regs["traps_served"] = _LIB.osh_trap_count()
    # ...and the reads of the I/O page no model served, with the first such address. Reported rather
    # than raised here, exactly as `hw_unseeded` is and for the same reason (see run()'s docstring):
    # harness.differential is where a fabricated byte could produce a false green.
    out_regs["io_unmodeled_reads"] = _LIB.osh_io_unmodeled_reads()
    out_regs["io_unmodeled_first"] = _LIB.osh_io_unmodeled_first()
    # The DECLARED I/O MAP's off-image surfaces (TRAP_MODEL.md, Phase 15). Reported rather than
    # raised on, exactly as the hardware model's are and for the same reason (see run()'s
    # docstring): harness._vet_io_reads_are_declared refuses a stale read, and _vet_io_state
    # compares the served stream against the candidate's.
    out_regs["io_events"] = io_events()              # the ordered (address, width, value) stream
    out_regs["io_stale_reads"] = _LIB.osh_io_stale_reads()   # ...reads of a byte THIS run stored to
    out_regs["io_stale_first"] = _LIB.osh_io_stale_first()   # ...and the first such address
    out_regs["io_declared"] = _LIB.osh_io_seed_count()       # the map's size, as a drift cross-check
    # ...and the DECLARED SEQUENCES' (TRAP_MODEL.md, Phase 16). Reported rather than raised on, for
    # the map's reason: harness._vet_io_sequences_are_servable refuses a read past the end of one.
    out_regs["io_seq_spent"] = _LIB.osh_io_seq_spent()        # reads past the end of a declared list
    out_regs["io_seq_spent_addr"] = _LIB.osh_io_seq_spent_addr()   # ...the first such address
    out_regs["io_seq_spent_index"] = _LIB.osh_io_seq_spent_index() # ...and which read it was
    out_regs["io_seq_declared"] = _LIB.osh_io_seq_count()     # the table's size, as a cross-check
    dn, dargs = _LIB.osh_dosound_count(), _LIB.osh_dosound_args()
    out_regs["dosound"] = [dargs[i] for i in range(dn)]  # ordered XBIOS Dosound(A0) list pointers
    # ...and the ordered (kind, value) stream of every OTHER off-image call the model serves. Same
    # contract as the Dosound ledger: not in the image, so nothing else could catch a divergence.
    en, ekinds, evals = _LIB.osh_event_count(), _LIB.osh_event_kinds(), _LIB.osh_event_values()
    out_regs["events"] = [(ekinds[i], evals[i]) for i in range(en)]
    # The direct PSG path's off-image surfaces: the ordered access stream (reads included), its
    # write-only projection for the consumers that want just that, and the register file the writes
    # left behind. harness.differential compares the stream and the file against the candidate's
    # (src/psg.c) — nothing here is in the image, so nothing else could catch a divergence.
    events = psg_events()                # read the ledger ONCE; the write list is its projection
    out_regs["psg_events"] = events
    out_regs["psg"] = _psg_write_projection(events)
    out_regs["psg_file"] = psg_file()
    out_regs["psg_known"] = psg_known()
    # Direct-path accesses, READS INCLUDED — "did this run use the chip?" — and Giaccess traps, the
    # OTHER door to it. harness.differential's seed-door guard tests a case's psg_seed against both.
    out_regs["psg_direct"] = _LIB.osh_psg_direct()
    out_regs["psg_giaccess"] = _LIB.osh_psg_giaccess()
    # The seeded hardware model's off-image surfaces (TRAP_MODEL.md, Phase 7). Every one of them is
    # reported rather than raised on, because the refusal lives in harness.differential — see the
    # docstring. harness._vet_hw_reads_are_declared reads the first three, _vet_hw_state the rest.
    out_regs["hw_unseeded"] = hw_unseeded_addrs()   # modeled addresses read while undeclared
    out_regs["hw_stale"] = _hw_addrs_of(_LIB.osh_hw_stale())     # ...written, then read back
    out_regs["hw_wide"] = _hw_addrs_of(_LIB.osh_hw_wide())       # ...taken in by a 16/32-bit read
    out_regs["hw_reread"] = _hw_addrs_of(_LIB.osh_hw_reread())   # ...VOLATILE and read twice
    out_regs["hw_events"] = hw_events()             # the ordered (address, value) read stream
    out_regs["hw_writes"] = hw_writes()             # ...and the (address, width, value) store stream
    out_regs["hw_file"] = hw_file()
    out_regs["hw_known"] = _LIB.osh_hw_known()
    # The external agent's surfaces. `sched_site_arrivals` is the comparable one: entry i counts the
    # run's executions of the instruction at declared site i, which is the ORIGINAL's iteration count
    # for THAT wait, and harness.differential compares it against the candidate's polls at the same
    # site. `sched_arrivals` is their sum, kept because a one-wait case reads more clearly for it.
    out_regs["sched"] = scheduled                     # the flattened list, for the candidate's copy
    out_regs["sched_sites"] = sites                   # ...and the same site list
    out_regs["sched_applied"] = _LIB.osh_sched_applied()
    out_regs["sched_arrivals"] = _LIB.osh_sched_arrivals()
    out_regs["sched_site_arrivals"] = tuple(_LIB.osh_sched_site_arrivals(i)
                                            for i in range(len(sites)))
    # ...and the READ trigger's pair of the same two (os.h, "READ TRIGGERS"): the addresses this
    # run's own entries derived, and the reads it made at each. They have no candidate column — the
    # trigger is refused in a differential — and are compared between the ORACLE'S TWO DOORS instead,
    # which is what makes a Tier 3 row over a wait honest (`rom_bench`).
    out_regs["sched_read_sites"] = sched_read_sites()
    out_regs["sched_read_arrivals"] = sched_read_arrivals()

    _vet_no_malloc_over_program(out_regs["malloc_calls"])
    _vet_heap_within_bounds(out_regs["heap"])
    _vet_no_poked_input_read(out_regs["poked_input_calls"])
    _vet_rom_mode_is_modelless(entry, out_regs["traps_served"])
    _vet_no_store_into_rom(entry, out_regs["rom_stores"])
    return mem, writes, out_regs