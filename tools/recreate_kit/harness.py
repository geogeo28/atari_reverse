"""Differential test harness: real 68000 code (oracle) vs the reconstruction (candidate).

Both run on the same flat memory image; a green case means byte-for-byte identical
final memory. The candidate is the project's compiled ``.so`` (``lib`` in project.toml),
driven through ctypes.
"""
import ctypes
import re

from . import drops
from . import os_map
from . import project

_CFG = project.current()                 # bound by project.load(); it also put oracle/ on sys.path

import loader  # noqa: E402  (module access: load_image() sets loader.PROGRAM_END, read below)
from loader import load_image, load_rom_image, IMAGE_SIZE  # noqa: E402
import emu  # noqa: E402

PRG = _CFG.prg                                        # e.g. projects/buggyboy/bin/BUGGYBOY.PRG
NAMES = _CFG.names
LIB = _CFG.lib

# ROM MODE (see ../README.md, "ROM mode"): the image is the machine rather than a program — the
# post-boot RAM snapshot at 0 with the ROM mapped over it at its real base. The .PRG arm is
# unchanged and is what every game project takes.
BASE_IMAGE = (load_rom_image(_CFG.snapshot, _CFG.rom, _CFG.rom_base) if emu.ROM_MODE
              else load_image(PRG))      # loaded (+ relocated) once; tests copy & poke it
# ...and the image a DIFFERENTIAL starts from, which is BASE_IMAGE until a project says otherwise.
# See set_base_image() for the whole argument; it is private because rebinding it is the sanctioned
# route and a second name for the same storage would be a second way to get it wrong.
_DIFFERENTIAL_BASE = bytes(BASE_IMAGE)
_lib = ctypes.CDLL(str(LIB))

# The Dosound side-effect ledger (see differential()) is an OPTIONAL part of a candidate's ABI: a
# game that never issues XBIOS Dosound has nothing to log. ctypes resolves a symbol on first
# attribute access, so probe the three once here — otherwise a candidate lacking them would fail at
# *import* with a bare dlsym AttributeError rather than being served without the ledger.
_DOSOUND_LEDGER_ABI = ("g_dosound_log_reset", "g_dosound_log_count", "g_dosound_log_args")
_has_dosound_ledger = all(hasattr(_lib, sym) for sym in _DOSOUND_LEDGER_ABI)
if _has_dosound_ledger:
    _lib.g_dosound_log_count.restype = ctypes.c_uint32
    _lib.g_dosound_log_args.restype = ctypes.POINTER(ctypes.c_uint32)

# The direct-PSG surfaces (src/psg.c) are optional in the same way and for the same reason: a game
# that never touches $ff8800/$ff8802 has nothing to record, and the ORACLE's own traffic is the
# witness that says when the group was needed — _vet_psg_state raises the moment the oracle uses the
# path against a candidate that cannot answer for it. The MISSING members are kept, not just the
# yes/no: a candidate exporting five of the six is the likely real failure (a half-updated src/psg.c,
# a stale build), and "exports no PSG ledger, here are all six" would send the reader hunting for the
# five that are already there.
_PSG_LEDGER_ABI = ("g_psg_reset", "g_psg_log_count", "g_psg_log_kinds", "g_psg_log_regs",
                   "g_psg_log_vals", "g_psg_file", "g_psg_file_known")
_missing_psg_ledger = [sym for sym in _PSG_LEDGER_ABI if not hasattr(_lib, sym)]
_has_psg_ledger = not _missing_psg_ledger
if _has_psg_ledger:
    _u8p = ctypes.POINTER(ctypes.c_uint8)
    _lib.g_psg_reset.argtypes = [_u8p, ctypes.c_uint32]
    _lib.g_psg_log_count.restype = ctypes.c_uint32
    _lib.g_psg_log_kinds.restype = _u8p
    _lib.g_psg_log_regs.restype = _u8p
    _lib.g_psg_log_vals.restype = _u8p
    _lib.g_psg_file.restype = _u8p
    _lib.g_psg_file_known.restype = ctypes.c_uint32

# The seeded-hardware surfaces (src/hw.c) are optional in exactly the same way and for the same
# reason: a game that branches on no modeled hardware byte has nothing to record, and the ORACLE's
# own read stream is the witness that says when the group was needed — _vet_hw_state raises the
# moment the oracle reads one against a candidate that cannot answer for it.
_HW_LEDGER_ABI = ("g_hw_reset", "g_hw_log_count", "g_hw_log_slots", "g_hw_log_vals", "g_hw_file",
                  "g_hw_file_known",
                  # ...and the hardware WRITE ledger (Phase 10). One group, not two, because it is
                  # one source file: a candidate exporting the read half and not the write half is a
                  # half-updated build or a stale .so, and probing them together says which.
                  "g_hw_write_count", "g_hw_write_addrs", "g_hw_write_widths", "g_hw_write_vals",
                  # ...and the DECLARED I/O MAP (Phase 15). One group again, for the same reason:
                  # it ships in the same src/hw.c, so a candidate with the named set and not the
                  # map is a half-updated build or a stale .so, and probing them together says so.
                  # `g_io_writeback_count` is LAST because it is NEWEST, and the probe is only as
                  # good as its youngest symbol: `g_io_reset` grew its `writeback` argument in the
                  # same change, and a .so built before that exports every other name here — so it
                  # passed the probe and was then called with four arguments for a three-argument
                  # function, which segfaults. Every future argument added to an existing export
                  # needs a NEW name here for the same reason (test_candidate_abi.py pins the list
                  # against what src/hw.c actually exports, so the two cannot drift apart again).
                  "g_io_reset", "g_io_seed_count", "g_io_log_count", "g_io_log_addrs",
                  "g_io_log_widths", "g_io_log_vals", "g_io_writeback_count",
                  # ...and the DECLARED SEQUENCE's (Phase 16), the same group again for the third
                  # time: it ships in the same src/hw.c. `g_io_seq_reset` dated the build that first
                  # held the table — a candidate predating it exports every name above, so without a
                  # new name the probe would pass and the harness would drive a candidate whose
                  # lists nothing had installed. `g_io_seq_spent` is now the NEWEST symbol here and
                  # dates the build that reports WHERE it over-read (`_seq_refusal_hint`); without
                  # it that hint would be a guess offered to every refused case.
                  "g_io_seq_count", "g_io_seq_reset", "g_io_seq_spent_addr", "g_io_seq_spent_index",
                  "g_io_seq_spent")
_missing_hw_ledger = [sym for sym in _HW_LEDGER_ABI if not hasattr(_lib, sym)]
_has_hw_ledger = not _missing_hw_ledger
if _has_hw_ledger:
    _lib.g_hw_reset.argtypes = [ctypes.POINTER(ctypes.c_uint8), ctypes.c_uint32]
    _lib.g_hw_log_count.restype = ctypes.c_uint32
    _lib.g_hw_log_slots.restype = ctypes.POINTER(ctypes.c_uint8)
    _lib.g_hw_log_vals.restype = ctypes.POINTER(ctypes.c_uint8)
    _lib.g_hw_file.restype = ctypes.POINTER(ctypes.c_uint8)
    _lib.g_hw_file_known.restype = ctypes.c_uint32
    _lib.g_hw_write_count.restype = ctypes.c_uint32
    _lib.g_hw_write_addrs.restype = ctypes.POINTER(ctypes.c_uint32)
    _lib.g_hw_write_widths.restype = ctypes.POINTER(ctypes.c_uint8)
    _lib.g_hw_write_vals.restype = ctypes.POINTER(ctypes.c_uint32)
    _lib.g_io_reset.argtypes = [ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint8),
                                ctypes.POINTER(ctypes.c_uint8), ctypes.c_uint32]
    _lib.g_io_seed_count.restype = ctypes.c_uint32
    _lib.g_io_writeback_count.restype = ctypes.c_uint32
    _lib.g_io_log_count.restype = ctypes.c_uint32
    _lib.g_io_log_addrs.restype = ctypes.POINTER(ctypes.c_uint32)
    _lib.g_io_log_widths.restype = ctypes.POINTER(ctypes.c_uint8)
    _lib.g_io_log_vals.restype = ctypes.POINTER(ctypes.c_uint32)
    _lib.g_io_seq_reset.argtypes = [ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32),
                                    ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint8),
                                    ctypes.c_uint32, ctypes.c_uint32]
    for _sym in ("g_io_seq_count", "g_io_seq_spent", "g_io_seq_spent_addr", "g_io_seq_spent_index"):
        getattr(_lib, _sym).restype = ctypes.c_uint32

# The scheduled-write surfaces (src/sched.c) are optional in exactly the same way and for the same
# reason: a game with no busy-wait to model schedules nothing, and the ORACLE's own schedule is the
# witness that says when the group was needed — differential() raises the moment a case declares one
# against a candidate that cannot answer for it.
_SCHED_ABI = ("g_sched_reset", "g_sched_count", "g_sched_polls", "g_sched_applied",
              "g_sched_refused", "g_sched_exhausted", "g_sched_site_count", "g_sched_site_polls",
              "g_sched_undeclared")
_missing_sched_abi = [sym for sym in _SCHED_ABI if not hasattr(_lib, sym)]
_has_sched = not _missing_sched_abi
if _has_sched:
    _u32p = ctypes.POINTER(ctypes.c_uint32)
    _lib.g_sched_reset.argtypes = [_u32p, ctypes.c_uint32, _u32p, ctypes.c_uint32]
    _lib.g_sched_site_polls.argtypes = [ctypes.c_uint32]
    for _sym in ("g_sched_count", "g_sched_polls", "g_sched_applied", "g_sched_refused",
                 "g_sched_exhausted", "g_sched_site_count", "g_sched_site_polls",
                 "g_sched_undeclared"):
        getattr(_lib, _sym).restype = ctypes.c_uint32

# The refused-os_*-call tally (see _vet_no_os_refusal) is REQUIRED ABI, unlike the ledger above.
# The Dosound ledger can be served without: the oracle's own Dosound stream says when it was needed,
# so its absence fails loudly at the moment it matters. The refusal tally has no such witness — the
# oracle's count is zero by construction — so a missing symbol would silently reopen the false-green
# class the tally exists to close, on a suite that stays entirely green. Refuse to run instead.
_OS_REFUSAL_ABI = ("g_os_refusal_reset", "g_os_refusal_count", "os_refused")
_missing_refusal_abi = [sym for sym in _OS_REFUSAL_ABI if not hasattr(_lib, sym)]
if _missing_refusal_abi:
    raise RuntimeError(
        f"{LIB} exports no {'/'.join(_missing_refusal_abi)} — tools/recreate_kit/src/os_refusal.c "
        f"is not linked into {_CFG.name}'s candidate. Without it a refused os_* call is tallied on "
        f"the oracle side only, and a reconstruction that drops a guard the original has stays "
        f"green (see TRAP_MODEL.md). Build the candidate through kit.mk, whose SRC sweeps "
        f"$(KIT)/src/*.c.")
_lib.g_os_refusal_count.restype = ctypes.c_uint32


def _missing_candidate_abi(sym, why):
    """The error for a candidate .so that exports no ``sym``. ``why`` says what is lost without it.

    The candidate's twin of ``emu._stale_oracle``: same shape, different .so and different rebuild.
    Every required-ABI refusal above was hand-written, so the same fact was spelt several ways and a
    reader could not tell one missing symbol from another by its diagnostic. One spelling instead,
    so each site names the same build command.
    """
    return RuntimeError(
        f"{LIB} exports no {sym}, {why} Build the candidate through kit.mk, whose SRC sweeps "
        f"$(KIT)/src/*.c — from the project directory, `rm -f build/*.so && make test`.")


def _missing_heap_base_abi(symbol):
    """The candidate side's refusal for an .so predating ``symbol`` — ``on_missing`` for the
    installer below. The oracle side's twin is ``emu._missing_heap_base_abi``."""
    return _missing_candidate_abi(
        symbol,
        f"so tools/recreate_kit/src/os_heap.c is not linked into {_CFG.name}'s candidate and its "
        f"`heap_base = {emu.OS_HEAP_BASE:#x}` ({_CFG.dir / project.CONFIG_NAME}) cannot be "
        f"installed — the reconstruction would keep reading OS_HEAP_BASE as "
        f"{emu.OS_HEAP_BASE_DEFAULT:#x} while the oracle allocates from the configured base.")


def _missing_heap_limit_abi(symbol):
    """The candidate side's twin of ``emu._missing_heap_limit_abi``."""
    return _missing_candidate_abi(
        symbol,
        f"so tools/recreate_kit/src/os_heap.c is not linked into {_CFG.name}'s candidate and its "
        f"`heap_limit = {emu.HEAP_LIMIT:#x}` ({_CFG.dir / project.CONFIG_NAME}) cannot be "
        f"installed — os_malloc would serve blocks past the window the project declared, and "
        f"Malloc(-1) would report free memory it does not have.")


def _missing_fs_table_abi(symbol):
    """The candidate side's twin of ``emu._missing_fs_table_abi``."""
    return _missing_candidate_abi(
        symbol,
        f"so tools/recreate_kit/src/os_fs.c is not linked into {_CFG.name}'s candidate and its "
        f"`fs_base = {emu.OS_FS_TABLE:#x}` ({_CFG.dir / project.CONFIG_NAME}) cannot be installed "
        f"— every os_fopen the reconstruction makes would look at a table at "
        f"{os_map.OS_FS_TABLE_DEFAULT:#x}, which the harness never wrote, and report every file "
        f"unstaged.")


# Tell the CANDIDATE where this project's Malloc arena starts and ends and where its staged-file
# window sits — emu.py has already told the oracle. Two objects in one process, so each is told
# separately, from the one value project.toml configured; emu.install_heap_base/_limit/fs_table are
# the one implementation and say when the ABI is required.
emu.install_heap_base(_lib, "os_set_heap_base", emu.OS_HEAP_BASE, _missing_heap_base_abi)
emu.install_heap_limit(_lib, "os_set_heap_limit", emu.HEAP_LIMIT, _missing_heap_limit_abi)
emu.install_fs_table(_lib, "os_set_fs_table", emu.OS_FS_TABLE, _missing_fs_table_abi)

# The off-image OS EVENT ledger (src/os_log.c) and the candidate's Malloc arena (src/os_heap.c) are
# REQUIRED ABI, like the refusal tally above and unlike the Dosound ledger. The Dosound ledger can be
# served without, because the ORACLE's own Dosound stream says when it was needed. These two cannot:
# an event ledger the candidate does not export would be compared against an oracle stream of its
# own, and an unreset Malloc pointer would hand the second case in a process a different block from
# the first while every counter reported success. kit.mk sweeps $(KIT)/src/*.c into every candidate,
# so a missing symbol means a stale .so and nothing else.
for _sym, _why in (
        ("g_os_event_reset", "so the off-image OS event ledger cannot be cleared between runs and "
                             "one case's console output would be compared into the next."),
        ("g_os_event_count", "so the candidate's off-image OS event stream cannot be read back."),
        ("g_os_event_kinds", "so the candidate's off-image OS event stream cannot be read back."),
        ("g_os_event_values", "so the candidate's off-image OS event stream cannot be read back."),
        ("g_os_event", "so tools/recreate_kit/src/os_log.c is not linked and a reconstruction "
                       "calling os_cconout()/os_ikbd_out() would not link either."),
        ("os_malloc", "so a reconstruction cannot allocate from the modeled arena and would have to "
                      "carry a private copy of the shim's bump arithmetic."),
        ("g_os_heap_reset", "so the modeled Malloc arena is never rewound and the second case in a "
                            "process allocates where the first left off, while the oracle starts "
                            "from the base."),
        ("g_os_heap_pointer", "so how far a candidate run grew the modeled arena cannot be read "
                              "back and compared with the oracle's (see _vet_heap_pointers_agree).")):
    if not hasattr(_lib, _sym):
        raise _missing_candidate_abi(_sym, _why)
_u16p = ctypes.POINTER(ctypes.c_uint16)
_u32p_ = ctypes.POINTER(ctypes.c_uint32)
_lib.g_os_event_count.restype = ctypes.c_uint32
_lib.g_os_event_kinds.restype = _u16p
# 32 bits, matching os.h's os_event_t — see emu.py's twin for why the value is wider than any kind
# in the stream needs today.
_lib.g_os_event_values.restype = _u32p_
_lib.g_os_heap_pointer.restype = ctypes.c_uint32
_lib.os_malloc.restype = ctypes.c_uint32
_lib.os_malloc.argtypes = [ctypes.c_uint32]


def _load_name_map():
    """addr -> name, from names.txt `var`/`fn` lines, for readable diff reports."""
    m = {}
    for line in NAMES.read_text().splitlines():
        mm = re.match(r"\s*(?:var|fn)\s+0x([0-9a-fA-F]+)\s+(\S+)", line)
        if mm:
            m[int(mm.group(1), 16)] = mm.group(2)
    return m


NAME_MAP = _load_name_map()


def label(addr):
    """Nearest named global at or below addr, as 'name+off' (or bare hex)."""
    best = max((a for a in NAME_MAP if a <= addr), default=None)
    if best is None or addr - best > 0x40:
        return f"0x{addr:x}"
    off = addr - best
    return NAME_MAP[best] + (f"+{off}" if off else "")


# ---- the TOS model's fixed memory map (mirror of include/os.h) ----
# These addresses are KIT-WIDE (one set of C constants serves every game), while load_base /
# image_size are per-project. tools/recreate_kit/test/test_os_memory_map.py pins this mirror equal
# to os.h; _vet_os_memory_map() below checks the addresses actually fit the bound project's image.
# Pieces of the mirror live elsewhere and are re-exported here, so `harness.*` still reads as one
# map: the poked-input block and the staged-file window's DEFAULT place in os_map.py (harness.py and
# emu.py each guard those, and neither can import the other), and the three PER-PROJECT addresses —
# OS_HEAP_BASE, OS_FS_TABLE, OS_FS_STAGING — in oracle/emu.py, which resolves them from the bound
# project and whose per-run guards need them.
OS_IMAGE_SIZE = 0x100000     # image length the C model bounds its copies against (vetted below)
OS_SCREEN_BASE = 0x8000      # what Physbase/Logbase return: the in-image screen region
OS_SCREEN_BYTES = 0x7d00     # ...and its length, an ST low-res framebuffer. PYTHON-ONLY, so
                             # test_os_memory_map.py has nothing to pin it against: the model never
                             # draws, so no C constant states it. It is here because the arena's
                             # placement is checked against the band a game handed Logbase writes
# `OS_HEAP_BASE`, `OS_FS_TABLE` and `OS_FS_STAGING` are the PER-PROJECT entries in this map and are
# served by __getattr__ at the bottom of this file rather than defined here: oracle/emu.py owns all
# three (README.md, "The Malloc arena is the one region a project places" and "The staged-file window
# is the second region a project places"), and a copy frozen at import would disagree with the
# oracle's the moment a test moved one.
OS_FS_ENTRY = 36             # name[16] | staging u32 | size u32 | cursor u32 | open u32 | cap u32
OS_FS_SLOTS = 32             # entries in the table; a 33rd file would be written past its end
OS_FS_NAME = 16
# Field offsets within one entry. stage_files() writes each field by name rather than concatenating
# them in order, so that reordering a field in os.h fails test_os_memory_map.py's pin loudly
# instead of drifting silently — which is exactly how the capacity field was first missed.
OS_FS_OFF_STAGING = 16       # u32: where this file's bytes live in the staging area
OS_FS_OFF_SIZE = 20          # u32: current length in bytes
OS_FS_OFF_CURSOR = 24        # u32: read/write position
OS_FS_OFF_OPEN = 28          # u32: nonzero while a handle is open on this slot
OS_FS_OFF_CAPACITY = 32      # u32: staging bytes reserved; os_fwrite refuses to exceed it
OS_FS_FIRST_HANDLE = 6
OS_DOSOUND_LOG_MAX = 256     # ledger cap, on BOTH sides (shim.c's mirror and src/dosound_log.c)
OS_EVENT_LOG_MAX = 4096      # ...and the off-image OS event ledger's (shim.c, src/os_log.c)
OS_PSG_LOG_MAX = 4096        # ...and the direct-PSG ledger's, likewise on both (shim.c, src/psg.c)
OS_HW_LOG_MAX = 4096         # ...and the seeded-hardware read ledger's (shim.c, src/hw.c)
OS_IO_LOG_MAX = 4096         # ...and the DECLARED I/O MAP's served-read ledger's (likewise both)
OS_HW_WRITE_LOG_MAX = 131072  # ...and the hardware WRITE ledger's, likewise on both
# The widths that ledger records, as the byte counts os.h tags an entry with. Mirrored (and pinned
# equal by test_os_memory_map.py) because the field is COMPARED entry for entry between two
# implementations, and every battery that asserts an expected stream spells these numbers.
OS_HW_WRITE_WIDTH_8 = 1
OS_HW_WRITE_WIDTH_16 = 2
OS_HW_WRITE_WIDTH_32 = 4

OS_SUPER_TOKEN = 0x00535550  # the cookie GEMDOS Super(0) returns; Super(cookie) restores

# The harness-poked model state (os.h, OS_CON_PENDING..OS_POKE_BLOCK_END). Re-exported rather
# than defined here: both
# this module and oracle/emu.py guard the block, and emu cannot import harness (harness imports it),
# so recreate_kit/os_map.py is its one home — which also keeps it importable with nothing built, for
# the kit's own suite. `harness.OS_CON_PENDING` and friends keep working through these names.
OS_CON_PENDING = os_map.OS_CON_PENDING
OS_CON_CHAR = os_map.OS_CON_CHAR
OS_RANDOM_VALUE = os_map.OS_RANDOM_VALUE
OS_PSG_REGS = os_map.OS_PSG_REGS
OS_PSG_NREGS = os_map.OS_PSG_NREGS
OS_PSG_WRITE = os_map.OS_PSG_WRITE
OS_POKE_BLOCK_END = os_map.OS_POKE_BLOCK_END
# ...the chip's select/read-back port, for a project whose cases name it, and the direct-PSG
# ledger's event kinds — all re-exported from their one home (see os_map).
OS_PSG_PORT_SELECT = os_map.OS_PSG_PORT_SELECT
OS_PSG_EVENT_WRITE = os_map.OS_PSG_EVENT_WRITE
OS_PSG_EVENT_READ = os_map.OS_PSG_EVENT_READ
# ...and the OFF-IMAGE OS event ledger's, from the same home and for one more reason: the kit's own
# test/test_os_model.py runs in a bare checkout and cannot import this module, so it spelt them as
# literals until they moved.
OS_EVENT_NONE = os_map.OS_EVENT_NONE
OS_EVENT_CONOUT = os_map.OS_EVENT_CONOUT
OS_EVENT_IKBD = os_map.OS_EVENT_IKBD
OS_EVENT_GEM_MOUSE = os_map.OS_EVENT_GEM_MOUSE
OS_EVENT_VDI_CURSOR = os_map.OS_EVENT_VDI_CURSOR
OS_EVENT_AUXOUT = os_map.OS_EVENT_AUXOUT
OS_EVENT_PRNOUT = os_map.OS_EVENT_PRNOUT
OS_EVENT_PTERM = os_map.OS_EVENT_PTERM
OS_EVENT_SETSCREEN = os_map.OS_EVENT_SETSCREEN
OS_EVENT_SETPALETTE = os_map.OS_EVENT_SETPALETTE
OS_EVENT_SETCOLOR = os_map.OS_EVENT_SETCOLOR
OS_EVENT_VSYNC = os_map.OS_EVENT_VSYNC
# ...and the VDI's share of the same block: its two input devices and its workstation state.
OS_MOUSE = os_map.OS_MOUSE
OS_MOUSE_OFF_X = os_map.OS_MOUSE_OFF_X
OS_MOUSE_OFF_Y = os_map.OS_MOUSE_OFF_Y
OS_MOUSE_OFF_BUTTONS = os_map.OS_MOUSE_OFF_BUTTONS
OS_MOUSE_BYTES = os_map.OS_MOUSE_BYTES
OS_KEY_SHIFT = os_map.OS_KEY_SHIFT
OS_VDI_STATE = os_map.OS_VDI_STATE
OS_VDI_STATE_BYTES = os_map.OS_VDI_STATE_BYTES
# ...and the console key QUEUE at the top of the block, which console_keys() stages.
OS_CON_QUEUE = os_map.OS_CON_QUEUE
OS_CON_QUEUE_MAX = os_map.OS_CON_QUEUE_MAX
OS_CON_QUEUE_BYTES = os_map.OS_CON_QUEUE_BYTES
# The VDI state block's own field offsets. HERE rather than in os_map.py because only this file needs
# them — os_map holds what harness.py and oracle/emu.py BOTH ask about, and emu asks nothing about
# the workstation's attributes.
OS_VDI_OFF_HANDLE = 0
OS_VDI_OFF_FILL_COLOR = 2
OS_VDI_OFF_TEXT_COLOR = 4
OS_VDI_OFF_WRITE_MODE = 6
OS_VDI_OFF_TEXT_HEIGHT = 8
OS_VDI_OFF_FILL_INTERIOR = 10
OS_VDI_OFF_FILL_STYLE = 12
OS_VDI_OFF_CLIP_ON = 14
OS_VDI_OFF_CLIP_X1 = 16
OS_VDI_OFF_CLIP_Y1 = 18
OS_VDI_OFF_CLIP_X2 = 20
OS_VDI_OFF_CLIP_Y2 = 22
OS_VDI_OFF_SCREEN = 24
# ...and the attribute values v_opnvwk installs, which vdi_state() below starts from so a poked
# workstation is the one an opened workstation would be.
OS_VDI_HANDLE = 1
OS_VDI_DEFAULT_FILL_COLOR = 1
OS_VDI_DEFAULT_TEXT_COLOR = 1
OS_VDI_DEFAULT_WRITE_MODE = 1
OS_VDI_DEFAULT_TEXT_HEIGHT = 8
OS_VDI_DEFAULT_FILL_INTERIOR = 0
OS_VDI_DEFAULT_FILL_STYLE = 1


# Did the modeled Malloc heap sit inside this project's own program AT IMPORT? A snapshot, and the
# one thing here that is: it is what a project's own heap-guard suite asserts to prove its waiver is
# not vacuous (projects/joust and projects/zynaps, test_heap_guard.py's
# test_guard_is_armed_for_this_project). _vet_os_memory_map() below does NOT read it — see the note
# under it — so moving the base in a test cannot make this line disagree with a refusal.
#
# PRIVATE, AND READ FROM OUTSIDE ANYWAY: those two suites import `recreate_kit.harness` directly to
# reach it, precisely because `from ... import *` does not carry it — a snapshot re-exported into a
# project shim would be a THIRD copy of a value that already has two. Renaming it breaks them, so it
# is kept under this name deliberately rather than left in place by accident.
_HEAP_OVER_PROGRAM = emu.heap_overlaps_program()

# The CHECK below caches neither overlap question, and reads both live through emu:
# _vet_os_memory_map() is re-runnable — projects/joust/recreate/test/test_os_traps.py pins the
# import-time check by monkeypatching loader.LOAD_BASE and calling it again, and the kit's own
# test/test_heap_base.py does the same with emu.OS_HEAP_BASE — which a value frozen at import would
# silently ignore. On make_image's hot path the cheap range test short-circuits ahead of the
# poked-input one.


def _vet_staged_file_window():
    """Refuse a staged-file window — the table, and the staging area above it — that is not placeable.

    Its base is a project's own choice (``project.toml``'s ``fs_base``; README.md, "The staged-file
    window is the second region a project places"), so the arithmetic that was true by construction
    for a kit-wide constant has to be asserted, exactly as it is for the Malloc arena. Every failure
    here is SILENT otherwise: a staged file is a plain image write, so a window laid over the
    program, over the model's own poked state or over the framebuffer corrupts BOTH sides
    identically and the two runs compare equal.

    THE ARENA NEEDS NO CLAUSE OF ITS OWN. The heap's ceiling IS this table's address
    (``emu.resolve_heap_limit`` clamps to it), and ``_vet_os_memory_map`` already refuses a
    ``heap_base`` at or above it — so a window moved DOWN pulls the ceiling down with it and the two
    regions cannot overlap by construction. What is left is the four collisions the arena's own
    checks have: the program, the poked block, the framebuffer, and the far end of the image.
    """
    table, staging = emu.OS_FS_TABLE, emu.OS_FS_STAGING
    source = emu.fs_base_source()
    if table < OS_POKE_BLOCK_END:
        raise RuntimeError(
            f"the staged-file window starts at {table:#x} ({source}), at or below the console-key "
            f"poke block (OS_POKE_BLOCK_END {OS_POKE_BLOCK_END:#x}, "
            f"tools/recreate_kit/include/os.h) — the table would cover the model's own console, "
            f"Random and PSG state, on both sides, so the diff would compare two identically "
            f"corrupted runs. Raise `fs_base` above {OS_POKE_BLOCK_END:#x}.")
    if OS_SCREEN_BASE <= table < OS_SCREEN_BASE + OS_SCREEN_BYTES:
        raise RuntimeError(
            f"the staged-file window starts at {table:#x} ({source}), inside the model's "
            f"framebuffer ({OS_SCREEN_BASE:#x}..{OS_SCREEN_BASE + OS_SCREEN_BYTES - 1:#x} — "
            f"OS_SCREEN_BASE, tools/recreate_kit/include/os.h, plus an ST low-res screen). A game "
            f"handed that address by Physbase/Logbase draws a whole frame over the table and the "
            f"files staged behind it, on BOTH sides. Move `fs_base` clear of that band.")
    if table < loader.PROGRAM_END:
        raise RuntimeError(
            f"the staged-file window starts at {table:#x} ({source}), inside {_CFG.name}'s program, "
            f"which ends at {loader.PROGRAM_END:#x} — the table and the files staged behind it "
            f"would overwrite the program's own code/bss, identically on both sides. Raise "
            f"`fs_base` above {loader.PROGRAM_END:#x}, or lower load_base in "
            f"{_CFG.dir / project.CONFIG_NAME}.")
    if staging >= emu.STACK_GUARD_LO:
        raise RuntimeError(
            f"the staged-file window's staging area starts at {staging:#x} ({source}, plus "
            f"OS_FS_STAGING_OFFSET), at or above the stack guard {emu.STACK_GUARD_LO:#x} — staged "
            f"file bytes would land in the band the differential drops. Lower `fs_base` in "
            f"{_CFG.dir / project.CONFIG_NAME}, or raise image_size there.")


def _vet_rom_memory_map():
    """The ROM-mode half of the map check: what a ROM project can get wrong instead.

    NONE OF THE REGIONS `_vet_os_memory_map` places is a question here. The Malloc arena, the
    staged-file window and the poked-input block all belong to the TOS trap MODEL, and ROM mode
    installs no trap model at all — the image's own vector table takes every trap into the ROM's
    real handler, so no door that reads or writes those regions can run (shim.c gates the dispatch
    on the same flag, and `emu._vet_rom_mode_is_modelless` re-tests the claim after every run).

    What IS a question is the two numbers a ROM binding supplies by hand, one the candidate side
    still carries, and what the SNAPSHOT holds where the oracle is about to put a stack:

    * ``OS_IMAGE_SIZE`` is not vacuous, and an earlier draft of this said it was. It is the bound
      the CANDIDATE's kit sources use for every image access — ``os_in_image``, ``os_sched_store``
      — so it has to be the machine's RAM, which in ROM mode is the snapshot's length. Equal, and
      a ROM project on a machine of another size has to move os.h's constant with it.
    * ``stack_top`` was derived arithmetic for a .PRG project (``IMAGE_SIZE`` minus the sentinel
      headroom) and is a hand-written key here, checked by ``project._address`` only for being
      positive and even. A band outside RAM makes every push a dropped off-image write and the run
      dies at the instruction cap naming neither the key nor the snapshot.
    * ...and the band it reserves has to be DEAD MEMORY in the base image. The diff drops that band,
      so anything the boot left living there is invisible to every case while the oracle writes a
      machine stack over it and the candidate does not. Structural here — the base image is the one
      thing this function can read — while the project's own test pins the VALUE, i.e. which band
      that particular capture leaves clear.
    """
    if OS_IMAGE_SIZE != emu.RAM_END:
        raise RuntimeError(
            f"OS_IMAGE_SIZE ({OS_IMAGE_SIZE:#x}, tools/recreate_kit/include/os.h) is not "
            f"{_CFG.name}'s RAM ({emu.RAM_END:#x}, the length of {_CFG.snapshot.name}) — the "
            f"CANDIDATE's kit sources bound every image access against that constant, so its cores "
            f"would refuse a legitimate access to the top of RAM (or, were it larger, read past the "
            f"machine's memory) while the oracle served it. Capture the snapshot from a machine of "
            f"OS_IMAGE_SIZE bytes, or move the constant and its Python mirror above.")
    band_lo, band_hi = emu.STACK_GUARD_LO, emu.STACK_BAND_HI
    if not 0 <= band_lo < band_hi <= emu.RAM_END:
        raise RuntimeError(
            f"{_CFG.name}'s `stack_top` ({emu.STACK_TOP:#x}, {_CFG.dir / project.CONFIG_NAME}) puts "
            f"the oracle's machine stack in [{band_lo:#x}, {band_hi:#x}), which is not inside the "
            f"machine's {emu.RAM_END:#x} bytes of RAM. Every push would be dropped as an off-image "
            f"write and the run would never reach its rts. Move `stack_top` into RAM — a band the "
            f"snapshot leaves empty, since the diff drops it and the candidate writes no stack.")
    band = bytes(BASE_IMAGE[band_lo:band_hi])
    if band != bytes(len(band)):
        live = band_lo + next(i for i, byte in enumerate(band) if byte)
        raise RuntimeError(
            f"{_CFG.name}'s base image is not empty in [{band_lo:#x}, {band_hi:#x}), the band the "
            f"oracle uses as a machine stack (first live byte at {live:#x}) — the diff DROPS that "
            f"band, so whatever the boot left there is invisible to every case, while the oracle "
            f"overwrites it and the candidate does not. Move `stack_top` in "
            f"{_CFG.dir / project.CONFIG_NAME} to a band this capture leaves clear.")


def _vet_os_memory_map():
    """Refuse to run if OS_HEAP_BASE / OS_FS_TABLE / OS_FS_STAGING / the poked-input block, or
    OS_IMAGE_SIZE, don't fit this project's image.

    NOT every kit-wide region: os.h also fixes OS_KBDVBASE (0x500, the KBDVBASE struct XBIOS
    Kbdvbase returns) and OS_SCREEN_BASE (0x8000, what Physbase/Logbase return), and neither is
    checked HERE AGAINST THE PROGRAM. Both used to be covered incidentally by the `load_base >=
    0x620` floor below — every project loaded at 0x10000, so both regions were necessarily below
    every program — and the poked-input waiver removes exactly that coverage: at
    projects/wonderboy's load_base of 0x3f8, 0x500 and 0x8000 are both inside a live program. The
    Kbdvbase READER is caught per run by emu._vet_no_poked_input_read, but only while the poked
    block ALSO overlaps (that guard's predicate is about the block, not about 0x500);
    Physbase/Logbase are caught by nothing at all. See TRAP_MODEL.md, "Two regions this leaves
    unvetted". The framebuffer IS checked against the ARENA below, which is a different question —
    where a project puts its heap, not where its program lands.

    A program that reaches OS_HEAP_BASE would have its own code/bss silently overwritten by a
    Malloc block — nothing else would catch that, since it is a plain image write. The staged-file
    window's four clauses are `_vet_staged_file_window` above, because it is the map's SECOND
    per-project region and its refusals must name `fs_base` rather than os.h.

    The heap check has one opt-out: only a GEMDOS Malloc ever writes at OS_HEAP_BASE, so a game
    that issues none can declare ``tos_malloc_unused = true`` in its project.toml (which must
    justify it) and let its program cover that region. The staged-file window has no such waiver —
    the harness stages files itself, so an overlap there is always live.

    The heap is also the one region a project PLACES, with project.toml's ``heap_base`` — so it is
    checked against the model's other fixed regions too, which for a kit-wide constant would be
    arithmetic that cannot change. The arena grows UP without bound, so a base at or above
    OS_FS_TABLE allocates straight over the staged-file table; one below the poked block hands out a
    block covering the model's own console/PSG state; and one inside the framebuffer hands out
    memory a game redraws every frame. All three are silent: a Malloc block is a plain image write
    on both sides, so the two corrupted runs would compare equal.

    WHERE IT STARTS IS ALL THIS CAN ASK. How far the arena GROWS is not a configuration at all, and
    a base that is legal here says nothing about the seventh allocation — emu._vet_heap_within_bounds
    is the other half, refusing per run a bump pointer that passed the ceiling.
    """
    if emu.ROM_MODE:
        return _vet_rom_memory_map()
    heap_base = emu.OS_HEAP_BASE                 # the CONFIGURED base; live, so this is re-runnable
    heap_source = emu.heap_base_source()         # ...and where it came from: the key, or os.h
    if heap_base < OS_POKE_BLOCK_END:
        # DELIBERATELY NOT SPELT "poked input block": projects/joust's test_os_traps.py and
        # projects/wonderboy's test_poked_input_guard.py both `pytest.raises(match=...)` on that
        # phrase to pin the OVERLAP refusal at the end of this function, and a second refusal
        # carrying it would let those cases pass on the wrong one.
        raise RuntimeError(
            f"the Malloc arena starts at {heap_base:#x} ({heap_source}), at or below the "
            f"console-key poke block (OS_POKE_BLOCK_END {OS_POKE_BLOCK_END:#x}, "
            f"tools/recreate_kit/include/os.h) — the first block handed out would cover the model's "
            f"own console, Random and PSG state, on both sides, so the diff would compare two "
            f"identically corrupted runs. Raise `heap_base` above {OS_POKE_BLOCK_END:#x}.")
    if OS_SCREEN_BASE <= heap_base < OS_SCREEN_BASE + OS_SCREEN_BYTES:
        raise RuntimeError(
            f"the Malloc arena starts at {heap_base:#x} ({heap_source}), inside the model's "
            f"framebuffer ({OS_SCREEN_BASE:#x}..{OS_SCREEN_BASE + OS_SCREEN_BYTES - 1:#x} — "
            f"OS_SCREEN_BASE, tools/recreate_kit/include/os.h, plus an ST low-res screen). A game "
            f"handed that address by Physbase/Logbase draws a whole frame over it, so a block "
            f"handed out here is overwritten mid-run on BOTH sides and the diff compares two "
            f"identically trampled runs. Move `heap_base` clear of that band.")
    if heap_base >= emu.OS_FS_TABLE:
        raise RuntimeError(
            f"the Malloc arena starts at {heap_base:#x} ({heap_source}), at or above the staged-file "
            f"table (OS_FS_TABLE {emu.OS_FS_TABLE:#x}, {emu.fs_base_source()}) — the arena "
            f"grows upward, so the first block handed out would overwrite the table the harness "
            f"stages files into, with no diagnostic. Lower `heap_base` below "
            f"{emu.OS_FS_TABLE:#x}.")
    if emu.heap_overlaps_program() and not _CFG.tos_malloc_unused:
        raise RuntimeError(
            f"the Malloc arena starts at {heap_base:#x} ({heap_source}), inside {_CFG.name}'s "
            f"program, which ends at {loader.PROGRAM_END:#x} — a block handed out there would "
            f"overwrite the program's own code/bss, identically on both sides. Raise `heap_base` "
            f"above {loader.PROGRAM_END:#x}, or lower load_base. If this game issues no GEMDOS "
            f"Malloc at all, `tos_malloc_unused = true` in the same file waives this check "
            f"(emu.run() then enforces that claim per run).")
    if emu.HEAP_LIMIT <= heap_base:
        raise RuntimeError(
            f"the Malloc arena starts at {heap_base:#x} ({heap_source}) but may not reach "
            f"{emu.HEAP_LIMIT:#x} ({emu.heap_limit_source()}) — the window is empty, so the first "
            f"block handed out is already past the ceiling and every allocating run is refused. "
            f"Lower `heap_base` or raise `heap_limit` in {_CFG.dir / project.CONFIG_NAME}.")
    _vet_staged_file_window()
    if emu.poked_input_overlaps_program() and not _CFG.tos_poked_input_unused:
        raise RuntimeError(
            f"the harness-poked input block ({OS_CON_PENDING:#x}..{OS_POKE_BLOCK_END - 1:#x}, "
            f"tools/recreate_kit/include/os.h) is not below {_CFG.name}'s program, which loads at "
            f"{loader.LOAD_BASE:#x} — a staged keystroke, Random value or PSG register would be "
            f"poked ON TOP of its own code with no diagnostic. Move that block (and its Python "
            f"mirror, recreate_kit/os_map.py) down, or raise load_base in "
            f"{_CFG.dir / project.CONFIG_NAME}. If the game reads NONE of that state — no "
            f"Bconstat/Bconin/Crawio, no Random, no Giaccess, no Kbdvbase — "
            f"`tos_poked_input_unused = true` in project.toml (which must justify it) waives this "
            f"check. Two guards then enforce the claim instead of trusting it: make_image() refuses "
            f"any poke landing in the block, and emu.run() refuses any run in which the GAME's own "
            f"code reads it.")
    if OS_IMAGE_SIZE != loader.IMAGE_SIZE:
        raise RuntimeError(
            f"OS_IMAGE_SIZE ({OS_IMAGE_SIZE:#x}, tools/recreate_kit/include/os.h) is not "
            f"{_CFG.name}'s image_size ({loader.IMAGE_SIZE:#x}) — os_fread/os_fwrite bound their "
            f"copies against the C constant, so they would refuse a legitimate transfer above it "
            f"(or, were it larger, copy past the end of the buffer). Keep the two equal: change "
            f"image_size in {_CFG.dir / project.CONFIG_NAME}, or OS_IMAGE_SIZE and its Python "
            f"mirror above.")


_vet_os_memory_map()


def _poked_input_waiver_error(subject, declarable=False):
    """The shared diagnostic for staging poked input into a block that lies inside the program.

    ``declarable`` adds the ``poked_input_program_data`` remedy, and ONLY the ``make_image`` guard
    passes it. The builder-level guard (`_vet_poked_input_available`) must not: `console_key()` and
    `psg_regs()` stage the MODEL's own state, which no declaration can make seedable, so offering
    the remedy there would send a reader to widen a waiver that buys them nothing and gives up the
    block.
    """
    declaration = ("" if not declarable else
                   f" If the bytes ARE this program's own data — a game variable that happens to "
                   f"share the address — declare the span in {project.CONFIG_NAME}'s "
                   f"`poked_input_program_data`, with the evidence; that permits the seeding and "
                   f"nothing else.")
    return RuntimeError(
        f"{_CFG.name} staged {subject}, but the harness-poked input block "
        f"({OS_CON_PENDING:#x}..{OS_POKE_BLOCK_END - 1:#x}) lies INSIDE its program, which loads at "
        f"{loader.LOAD_BASE:#x} and ends at {loader.PROGRAM_END:#x} — writing the poke would land "
        f"on the game's own code, on both sides, and the diff would compare two identically "
        f"corrupted runs. That layout is only permitted because its {project.CONFIG_NAME} declares "
        f"`tos_poked_input_unused = true`, the claim that the game reads NONE of this state. Either "
        f"the claim is wrong — drop the flag and move the block (include/os.h + its mirror, "
        f"recreate_kit/os_map.py) above the program, or raise load_base — or this case does not "
        f"need the poke. (Those addresses being the game's own code is exactly why this is refused: "
        f"nothing here can tell a poke staging kit model state from one deliberately patching the "
        f"program at the same place, so both are refused rather than one silently served.){declaration}")


def _vet_poked_input_available(what):
    """Refuse to BUILD a poked-input poke for a project whose program covers the block.

    Keyed on the overlap, never on the ``tos_poked_input_unused`` flag: a project that sets the flag
    while loading clear of the block (load_base >= OS_POKE_BLOCK_END) has nothing to collide with and
    keeps console_key()/psg_regs(), and a project that loses the overlap later stops being refused
    without anyone editing the flag. When the overlap IS present and the flag is not set,
    _vet_os_memory_map() already refused to bind the project, so the flag adds nothing to test.

    This is the friendly early error, not the guard: it names *what* was staged, at the line that
    staged it, before an image exists. The guard that cannot be bypassed is in make_image(), which
    sees every poke however it was built; the guard over the GAME's own reads of the block is
    emu._vet_no_poked_input_read().
    """
    if emu.ROM_MODE:
        raise RuntimeError(
            f"{_CFG.name} staged {what}, which is the TOS trap MODEL's own state — and ROM mode "
            f"installs no trap model, so nothing can ever read it back. The poke would land on the "
            f"machine snapshot's own low RAM (the block is {OS_CON_PENDING:#x}.."
            f"{OS_POKE_BLOCK_END - 1:#x}, which on a real machine is the OS's), identically on both "
            f"sides, and the case would go green having corrupted the state the ROM function runs "
            f"over. Declare the chip's contents with `differential(..., psg_seed=...)` / "
            f"`hw_seed=...`, or perturb the snapshot with an ordinary poke at the address the "
            f"machine really keeps that state at.")
    if emu.poked_input_overlaps_program():
        raise _poked_input_waiver_error(what)


def _vet_no_poke_into_poked_input(addr, length):
    """Refuse one poke of ``length`` bytes at ``addr`` if it lands in the poked-input block while
    that block lies inside the program. Called from make_image() for every poke.

    The range test is two comparisons on an address that is almost always far above the block, and
    it short-circuits, so for every project the hazard cannot reach this costs one call per poke on
    make_image's hot path and never reaches the overlap question at all.

    THE LIMIT, AND THE ONE WAY ROUND IT. Under the overlap those addresses ARE the game's bytes, and
    nothing here can tell a poke that stages kit model state from one that seeds a game variable
    sharing the address. It refuses both — over-strict fails loudly, which is the right way round —
    UNLESS the project has said which spans are its own program's data, in ``project.toml``'s
    ``poked_input_program_data``. That declaration is the fact the paragraph above says the kit
    cannot have; it permits the SEEDING only, and the real hazard (a trap serving one of those bytes
    back as model state) stays refused per run by ``emu._vet_no_poked_input_read``.
    """
    if not (os_map.poke_hits_poked_input(addr, length) and emu.poked_input_overlaps_program()):
        return
    if os_map.poke_is_declared_program_data(addr, length, _CFG.poked_input_program_data):
        _note_served_over_a_model_field(addr, length)
        return
    raise _poked_input_waiver_error(f"a {length}-byte poke at {addr:#x}", declarable=True)


# Every declared span served this session, as {(addr, length): (field names)} — read by
# test_poked_input_guard.py, and by anyone asking "what did this suite stage over model state?".
# A LEDGER RATHER THAN A WARNING: `warnings` is swallowed by pytest's default filters and a print
# is lost under `-n auto`, so neither would make the mistake loud. This is the lightest mechanism
# that a case can assert on, which is the kit's own convention for every other model surface.
SERVED_OVER_MODEL_FIELDS = {}


def _note_served_over_a_model_field(addr, length):
    """Record a served poke that lands on a field the OS model also names.

    The declaration says those bytes are the GAME's; it cannot say the author meant them that way
    on the day. Wonder Boy's `$604` IS `OS_CON_CHAR` in full, so `make_image({OS_CON_CHAR: ...})` —
    a hand-staged console key, the idiom Joust's suite uses — is now SERVED here instead of refused,
    and would silently become a game-data seed. Recording it is what lets that be noticed: the
    project's own battery asserts the ledger holds exactly the spans it means to stage.
    """
    fields = os_map.poked_input_fields_touched(addr, length)
    if fields:
        SERVED_OVER_MODEL_FIELDS[(addr, length)] = fields


def console_key(char, scancode=0):
    """Pokes staging ONE pending console keystroke, for Bconstat / Bconin / Crawio.

    ``char`` is the ASCII character the program reads; ``scancode`` its IKBD scancode, which sits in
    the high word the way TOS returns it. Bconin consumes the key, so one call is one keypress.
    The pending flag and the character are built together because a test that set only one would
    leave the console half-armed — armed with a NUL, or holding a character nothing reports.

    The one-element case of ``console_keys`` below, spelt separately because it is what almost every
    case wants and reads as what it is.
    """
    return console_keys([(char, scancode)])


def console_keys(keys):
    """Pokes staging a WALK of console keystrokes, consumed oldest first.

    ``keys`` is a sequence of characters, or of ``(char, scancode)`` pairs. Every console read the
    model has — BIOS Bconin, GEMDOS Crawcin/Cnecin, Crawio's read direction — takes the head and
    brings the next one up, so a routine that reads several keys in one run sees them in this order
    and a poll between them still reports "a character is waiting" until the last is taken. With the
    walk exhausted the model refuses a blocking read exactly as it does with nothing staged: the real
    call would wait, and there is nothing here to wait for.

    THE ALTERNATIVE, for a key that must arrive at a particular MOMENT rather than in a particular
    order, is ``differential(..., schedule=…)`` — the kit's one way of saying "an external agent
    changed this while the run was in flight" (TRAP_MODEL.md, Phase 8). This stages a queue the run
    drains at its own pace; a schedule stages an arrival at a named wait site.

    The head lives in OS_CON_CHAR and the rest in OS_CON_QUEUE, so at most ``OS_CON_QUEUE_MAX``
    keys fit; a longer walk is refused rather than silently truncated to a run that stops reading
    part-way through.
    """
    _vet_poked_input_available("a console keystroke")
    staged = [(key, 0) if isinstance(key, str) else tuple(key) for key in keys]
    assert 1 <= len(staged) <= OS_CON_QUEUE_MAX, (
        f"console_keys() stages 1..{OS_CON_QUEUE_MAX} keystrokes, not {len(staged)} — the model's "
        f"queue is OS_CON_CHAR plus OS_CON_QUEUE's {OS_CON_QUEUE_MAX - 1} followers (os.h). Split "
        f"the case, or run the routine once per batch.")
    words = [((scancode << 16) | ord(char)) for char, scancode in staged]
    queue = bytearray(OS_CON_QUEUE_BYTES)
    for index, word in enumerate(words[1:]):
        queue[index * 4:index * 4 + 4] = word.to_bytes(4, "big")
    return {OS_CON_PENDING: len(words).to_bytes(4, "big"),   # how many are still to be read
            OS_CON_CHAR: words[0].to_bytes(4, "big"),
            OS_CON_QUEUE: bytes(queue)}


def mouse_state(x, y, buttons=0):
    """Pokes staging the mouse position and button mask VDI ``vq_mouse`` reports.

    NOT consumed, unlike a console keystroke: a real driver's position persists until the hardware
    moves it, so a frame loop that polls every iteration sees the same reading each time. A case that
    wants the pointer to MOVE mid-run schedules the store (``differential(..., schedule=…)``), which
    is the kit's one way of saying "an external agent changed this while the run was in flight".
    """
    _vet_poked_input_available("the VDI mouse state")
    block = bytearray(OS_MOUSE_BYTES)
    for offset, value in ((OS_MOUSE_OFF_X, x), (OS_MOUSE_OFF_Y, y),
                          (OS_MOUSE_OFF_BUTTONS, buttons)):
        block[offset:offset + 2] = (value & 0xFFFF).to_bytes(2, "big")
    return {OS_MOUSE: bytes(block)}


def key_shift(state):
    """Pokes staging the shift/control/alt mask VDI ``vq_key_s`` reports. Not consumed either."""
    _vet_poked_input_available("the VDI shift-key state")
    return {OS_KEY_SHIFT: (state & 0xFFFF).to_bytes(2, "big")}


def vdi_state(screen=None, fill_color=None, text_color=None, write_mode=None, text_height=None,
              fill_interior=None, fill_style=None, clip=None, handle=OS_VDI_HANDLE):
    """Pokes staging the VDI workstation state a run enters with (os.h's VDI state block).

    THE STARTING POINT IS AN OPEN WORKSTATION — the attributes ``v_opnvwk`` installs — so a case
    entering a program below its own ``v_opnvwk`` gets the state that call would have left, and names
    only what it means to change. A case that runs ``v_opnvwk`` itself needs none of this.

    ``screen`` is the base address MFDB address 0 means; None leaves it 0, which the model reads as
    OS_SCREEN_BASE. ``clip`` is None (clipping off) or ``(x1, y1, x2, y2)``.
    """
    _vet_poked_input_available("the VDI workstation state")
    fields = {OS_VDI_OFF_HANDLE: handle,
              OS_VDI_OFF_FILL_COLOR: _default(fill_color, OS_VDI_DEFAULT_FILL_COLOR),
              OS_VDI_OFF_TEXT_COLOR: _default(text_color, OS_VDI_DEFAULT_TEXT_COLOR),
              OS_VDI_OFF_WRITE_MODE: _default(write_mode, OS_VDI_DEFAULT_WRITE_MODE),
              OS_VDI_OFF_TEXT_HEIGHT: _default(text_height, OS_VDI_DEFAULT_TEXT_HEIGHT),
              OS_VDI_OFF_FILL_INTERIOR: _default(fill_interior, OS_VDI_DEFAULT_FILL_INTERIOR),
              OS_VDI_OFF_FILL_STYLE: _default(fill_style, OS_VDI_DEFAULT_FILL_STYLE),
              OS_VDI_OFF_CLIP_ON: 0 if clip is None else 1}
    if clip is not None:
        assert len(clip) == 4, f"clip must be (x1, y1, x2, y2), not {clip!r}"
        for offset, value in zip((OS_VDI_OFF_CLIP_X1, OS_VDI_OFF_CLIP_Y1,
                                  OS_VDI_OFF_CLIP_X2, OS_VDI_OFF_CLIP_Y2), clip):
            fields[offset] = value
    block = bytearray(OS_VDI_STATE_BYTES)
    for offset, value in fields.items():
        block[offset:offset + 2] = (value & 0xFFFF).to_bytes(2, "big")
    block[OS_VDI_OFF_SCREEN:OS_VDI_OFF_SCREEN + 4] = (screen or 0).to_bytes(4, "big")
    return {OS_VDI_STATE: bytes(block)}


def _default(value, fallback):
    """`value if value is not None else fallback` — spelt once, since 0 is a legal attribute."""
    return fallback if value is None else value


def psg_regs(values):
    """Pokes staging the YM2149 register file XBIOS Giaccess reads (os.h OS_PSG_REGS).

    ``values`` = {register: byte}. Every register not listed reads 0 — the value a fresh image
    already has, since the model asserts nothing about the chip's power-on contents. The whole file
    is one poke, so a partially written file is not expressible.

    NOT the direct path's seed, though the argument looks identical: this stages the file XBIOS
    ``Giaccess`` reads, which lives IN the image. A routine that reaches the chip through
    ``$ff8800``/``$ff8802`` instead is seeded by ``differential(..., psg_seed=…)`` — one chip, two
    modeled files, and a run that touches both is refused (TRAP_MODEL.md, Phases 3 and 6).
    """
    _vet_poked_input_available("the YM2149 register file")
    regfile = bytearray(OS_PSG_NREGS)
    for reg, value in values.items():
        assert 0 <= reg < OS_PSG_NREGS, f"YM2149 register {reg} is outside 0..{OS_PSG_NREGS - 1}"
        regfile[reg] = value
    return {OS_PSG_REGS: bytes(regfile)}


def stage_files(files):
    """Lay staged files into FS-table + staging pokes so os_fopen/os_fread can serve them.

    ``files`` = [(name, data), ...] or [(name, data, capacity), ...] in slot order; ``capacity`` is
    the staging space RESERVED for the file — what os_fwrite may grow it to — and defaults to the
    data's own length, which is all a read-only file needs. Returns (pokes, handles), where
    handles[name] is the handle os_fopen(name) will return. Merge ``pokes`` into a test's poke
    dict. If these constants drift from os.h the open/read test fails (the cross-language pin),
    since os_fopen would look at the wrong table address.
    """
    if emu.ROM_MODE:
        raise RuntimeError(
            f"{_CFG.name} staged {len(list(files))} file(s), which only the TOS trap model's "
            f"Fopen/Fread doors can serve — and ROM mode installs no trap model, so nothing can "
            f"read them back. The pokes would land on the machine snapshot's own memory at "
            f"{emu.OS_FS_TABLE:#x} and above, identically on both sides, and the case would go "
            f"green having corrupted the state the ROM function runs over. A ROM function that "
            f"reads a floppy does it through the FDC, which is hardware (TRAP_MODEL.md, Phase 7).")

    assert len(files) <= OS_FS_SLOTS, (
        f"{len(files)} files staged into a {OS_FS_SLOTS}-slot table — the extra entries would be "
        f"written past its end, over the staging area os_fread then serves bytes from")
    pokes, handles, off = {}, {}, emu.OS_FS_STAGING
    for slot, spec in enumerate(files):
        name, data = spec[0], spec[1]
        capacity = spec[2] if len(spec) > 2 else len(data)
        nb = name.encode("ascii")
        assert len(nb) < OS_FS_NAME, f"{name!r} too long for the {OS_FS_NAME}-byte name field"
        assert capacity >= len(data), (
            f"{name!r}: capacity {capacity} is less than its own {len(data)} staged bytes")
        entry = bytearray(OS_FS_ENTRY)
        entry[:len(nb)] = nb                           # the rest of the name field stays NUL
        for field, value in ((OS_FS_OFF_STAGING, off), (OS_FS_OFF_SIZE, len(data)),
                             (OS_FS_OFF_CURSOR, 0), (OS_FS_OFF_OPEN, 0),
                             (OS_FS_OFF_CAPACITY, capacity)):
            entry[field:field + 4] = value.to_bytes(4, "big")
        pokes[emu.OS_FS_TABLE + slot * OS_FS_ENTRY] = bytes(entry)
        pokes[off] = bytes(data)
        handles[name] = OS_FS_FIRST_HANDLE + slot
        off += capacity                    # step by the RESERVATION: two files must not overlap
        assert off <= emu.STACK_GUARD_LO, "staged files overflowed the stack guard"
    return pokes, handles


def set_base_image(image):
    """Make ``image`` the memory every later differential starts from. Returns the previous one.

    THE IMAGE A DIFFERENTIAL STARTS FROM is BASE_IMAGE — the .PRG loaded and relocated — for every
    project whose functions are entered on the machine the loader leaves. Not every program is:
    Bubble Ghost's crt0 ends by running `init_globals`, which writes some 15,700 bytes of non-zero
    initialisers into a bss the loaded image holds as ZEROES, so a case staged on BASE_IMAGE runs
    against a program whose tables are all zero. It goes green, and it is green about a machine that
    never exists at run time.

    Such a project builds its canonical image once (under the oracle, from BASE_IMAGE) and installs
    it HERE, from a session-scoped AUTOUSE fixture. Autouse is the point: a per-call argument is a
    thing a battery can forget, and forgetting it does not fail — it silently runs the case against
    zeroed state, which is the exact false green this exists to close. One mechanism, so there is
    one place to look and no second route with different behaviour.

    The previous image comes back so a fixture can restore it on teardown, and the copy is taken as
    ``bytes``: the installed image is shared by every case in the session, and a ``bytearray`` a
    caller kept a reference to could be mutated under them all.
    """
    global _DIFFERENTIAL_BASE
    # Against the BOUND image length, not os.h's constant. _vet_os_memory_map pins the two equal for
    # every .PRG project, so this is the check it always was there; in ROM mode the image is the
    # 24-bit address space and os.h's constant describes a model that is not installed.
    if len(image) != IMAGE_SIZE:
        raise ValueError(
            f"set_base_image() was given {len(image):#x} bytes, but this project's image is "
            f"{IMAGE_SIZE:#x} bytes (image_size in project.toml) — every address "
            f"the map fixes is an offset into an image of exactly that length, so a short one would "
            f"put the staged-file table past its end and a long one would silently drop its top.")
    previous, _DIFFERENTIAL_BASE = _DIFFERENTIAL_BASE, bytes(image)
    return previous


def differential_base():
    """The image every differential starts from NOW — what `make_image` copies: BASE_IMAGE, or the one a project
    installed (`set_base_image`). TO READ: a caller that wants a field of the machine a poke dict makes need not copy
    the whole image to look at it, and one that keys an answer by its base need not reach for this module's global."""
    return _DIFFERENTIAL_BASE


def make_image(pokes=None):
    """Fresh copy of the base image with {addr: bytes} written in.

    The base is BASE_IMAGE unless the project installed another with set_base_image() — read at
    CALL time, never captured, so an autouse fixture that runs after this module was imported still
    reaches every case.

    Every poke passes _vet_no_poke_into_poked_input() — the one layer no caller can go round, since
    a poke that is never applied changes nothing. The two builders above check earlier and more
    kindly, but they are not the whole surface: the block holds three kinds of state and the kit
    ships two builders, so hand-writing {OS_RANDOM_VALUE: ...} into a poke dict is the ONLY way to
    stage an XBIOS Random, and that idiom is in use (projects/joust/recreate/test/test_os_traps.py).
    """
    img = bytearray(_DIFFERENTIAL_BASE)
    for addr, data in (pokes or {}).items():
        _vet_no_poke_into_poked_input(addr, len(data))
        img[addr:addr + len(data)] = data
    return img


def image_in_place(buf):
    """The image a candidate's run LEFT, read where it lies: a view of ``buf``'s own bytes, one byte an item.

    Not a copy (``bytes(buf)`` was one, 16 MB a ROM project's case and twice a poisoned one — measured in
    projects/tos102us: 2 ms a candidate run, 29,800 a suite run): nothing stores to the buffer once its run has
    returned, and every read of it is made before the NEXT candidate run is handed a buffer — the attribution pass
    runs strictly after the plain compare, which is what lets ``guarded_image`` hand back the same storage every
    call (``candidate_image``, "Never live twice at once"). A reader that must outlive that takes its own copy.

    THE ORDER IS ENFORCED, NOT DESCRIBED: each caller RELEASES the view once its compare is made
    (``memoryview.release``), so a read that outlives it — a final image kept in a result, a message built after the
    next run was handed the same storage — raises ``ValueError`` instead of answering with another run's bytes.
    """
    return memoryview(buf).cast("B")


def candidate_image(img):
    """The mutable buffer the CANDIDATE runs on — ONE seam, deliberately.

    A COPY of ``img``, never an alias of it: a caller that needs the reconstruction to write through
    a buffer it already holds is a different shape and must not come here.

    EIGHT CALL SITES, and the number is grepped rather than remembered
    (``grep -rn 'candidate_image(' tools projects --include='*.py'``): this module's ``differential``
    and its attribution pass, Bubble Ghost's ``test_sound_asm.py`` (an ASM TWIN's differential, which
    runs the C core on its own to compare the twin against), and five in Wonder Boy —
    ``leaf.run_candidate_only`` plus the four
    enumerations that drive the candidate directly with no oracle beside them (``test_behavior.py``'s
    65,536 raw type values, its 256 swoop states and its 256 pickup indices, and ``test_sound.py``'s
    refusal stepping). Those four matter most: they are the WILDEST pointers any case computes, so a
    census taken with them outside the seam would exclude exactly the cases most likely to leave the
    image. Each used to build its own ``ctypes`` array, which meant a tool wanting the candidate's
    image placed SOMEWHERE PARTICULAR had to wrap every glue and every runner instead of replacing
    one function — and a runner it missed ran unguarded while the tool reported a clean sweep.
    ``guarded_image.py`` is that tool and this is what it replaces.

    **SIX SITES IN THE SIBLING PROJECTS ARE STILL OUTSIDE IT**, registered rather than routed
    (Wonder Boy STATUS.md, batch 43 phase C): BuggyBoy's ``test_game_update_real_course.py``,
    ``test_object_dispatch_real.py``, ``test_obj_blit_engine.py`` and ``test_sound.py``, Joust's
    ``test_input.py`` and ``test_player.py``, plus BuggyBoy's ``render/atari/game_smoke.py``. Three of
    them ALIAS a caller's live buffer rather than copying one, so they are not this function's shape
    at all and need a second seam or a change of their own. A guarded sweep of either project would
    under-report until they are dealt with, and neither project has one.

    Never live twice at once: the attribution pass runs strictly after the plain one, and the four
    enumerations above hold their buffer across a loop that calls no differential — so a replacement
    is free to hand back the same storage every call. A new caller that breaks that must not use it.
    """
    return (ctypes.c_uint8 * IMAGE_SIZE).from_buffer(bytearray(img))


# ---- the region a differential compares ---------------------------------------------------------
# The two constants the dropped band is built from, served back under the kit's own names. They live
# in `emu` because `emu.STACK_BAND_HI` is DERIVED from them — the band ends exactly at the top of the
# frame area — and a copy here would be a second place for that arithmetic to be decided. A case
# spells `harness.SENTINEL_SLOT_BYTES` (a project's `test/abi.py` FIRST_ARG), so the kit's spelling
# stays the kit's.
SENTINEL_SLOT_BYTES = emu.SENTINEL_SLOT_BYTES
STACK_ARGS_BYTES = emu.STACK_ARGS_BYTES


def diff_spans():
    """The byte ranges a differential compares: the image minus the ORACLE's machine-stack band.

    The band is [STACK_GUARD_LO, STACK_BAND_HI) — a return address and saved registers, which the C
    reconstruction has no analogue for. It closes at the top of the CALLER'S FRAME AREA (emu's
    STACK_BAND_HI), because the machine stack grows DOWN and nothing above that frame is ever the
    oracle's scratch: in both modes the comparison resumes immediately past it.

    COMPUTED PER CALL from emu's constants rather than frozen at import, so that this and the
    stray-write guard in `differential` — which reports the writes this drops — cannot come to
    describe two different bands.
    """
    return tuple((lo, hi) for lo, hi in ((0, emu.STACK_GUARD_LO),
                                         (emu.STACK_BAND_HI, IMAGE_SIZE)) if lo < hi)


# How much of a span the byte-by-byte walk looks at once. The walk is ~200x the cost of a `bytes()`
# compare, and a ROM project's second span is 15.5 MB — so walking the whole span to locate one
# differing byte turns the FIRST red case into minutes. Chunking keeps the walk proportional to what
# actually differs: the compare is run per chunk and only the chunks that differ are walked.
DIFF_CHUNK_BYTES = 1 << 16
# ...and inside a chunk that differs, the LINES of it that do. A green case's images differ too — in the one word a
# row drops by nature (a mask word, a status-register save the original stores and a C core does not) — and walking
# the whole 64 KB chunk around that word, byte by byte, to exclude it was a tenth of such a battery (measured:
# 3.7 ms a compare, 448 of one battery's 730). The same addresses, in the same order: only fewer bytes looked at.
DIFF_LINE_BYTES = 1 << 8

# AN EQUAL CHUNK IS FOUND WHERE IT LIES. Nearly every chunk of nearly every compare is equal — a green case's two
# images differ in a dropped word or two of 16 MB — and telling that by copying both sides of every chunk out first
# (`bytes(left[start:stop])`) moves 32 MB to learn that nothing differs. One `memcmp` over the two buffers in place
# says the same thing and moves nothing (measured in projects/tos102us: 1.1 ms a compare, 34,500 compares a
# suite run); only a chunk that DIFFERS is copied out and walked, exactly as before.
_memcmp = ctypes.CDLL(None).memcmp
_memcmp.restype, _memcmp.argtypes = ctypes.c_int, (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t)


def _address_of(image):
    """Where ``image``'s first byte lies in this process, or None for an image this cannot say it of — the compare
    then copies each chunk out, as it always did.

    A WRITABLE one-dimensional view of bytes (a ``bytearray``'s, a ctypes array's) through ctypes' own buffer
    export; a read-only view only where it is the WHOLE of a ``bytes`` object, whose storage ``c_char_p`` names (a
    slice of one starts somewhere a view does not say). Anything else — an object that is no memoryview, a view of
    wider items or of a stride — has no address here.
    """
    if not isinstance(image, memoryview) or image.ndim != 1 or image.itemsize != 1 or not image.c_contiguous:
        return None
    if not len(image):
        return None                     # ctypes exports no buffer of no bytes: an empty image is compared by its slices
    if not image.readonly:
        return ctypes.addressof(ctypes.c_char.from_buffer(image))
    whole = image.obj
    if isinstance(whole, bytes) and len(whole) == len(image):
        return ctypes.cast(ctypes.c_char_p(whole), ctypes.c_void_p).value
    return None


def differing_addresses(left, right, spans, excluded):
    """Every address in ``spans`` where ``left`` and ``right`` differ and ``excluded`` says nothing.

    ``left``/``right`` are memoryviews of the two final images. One implementation because the plain
    pass and the attribution pass ask the identical question, and a second copy of the chunking
    would be a second place for the span arithmetic to go wrong.
    """
    found = []
    here, there = _address_of(left), _address_of(right)
    # ...and never outside either buffer: a slice stops at its end by itself and counts a negative index from it,
    # a `memcmp` would read on past the one and BEFORE the other — unrelated memory, compared equal or not at all.
    in_place_upto = min(len(left), len(right)) if here is not None and there is not None else 0
    for lo, hi in spans:
        for start in range(lo, hi, DIFF_CHUNK_BYTES):
            stop = min(start + DIFF_CHUNK_BYTES, hi)
            if 0 <= start and stop <= in_place_upto and _memcmp(here + start, there + start, stop - start) == 0:
                continue
            ours, theirs = bytes(left[start:stop]), bytes(right[start:stop])
            if ours == theirs:
                continue
            for line in range(0, stop - start, DIFF_LINE_BYTES):
                if ours[line:line + DIFF_LINE_BYTES] == theirs[line:line + DIFF_LINE_BYTES]:
                    continue
                found += [start + at for at in range(line, min(line + DIFF_LINE_BYTES, stop - start))
                          if ours[at] != theirs[at] and not excluded(start + at)]
    return found


def in_diff(addr):
    """Is ``addr`` part of what a differential compares? (False inside the oracle's stack band.)"""
    return any(lo <= addr < hi for lo, hi in diff_spans())


def _stray_stack_writes(o_writes, pokes):
    """Oracle writes inside the DROPPED band that the run's own stack frame does not explain.

    The band `diff_spans` drops is [STACK_GUARD_LO, STACK_BAND_HI), and it CLOSES at the top of the
    caller's frame area — so this guard's whole job is the band's lower half. Three parts of the
    band are the harness's rather than the function's output, and only those three:

    * [STACK_TOP - STACK_SCRATCH, STACK_TOP) — the frame a call may legitimately push into;
    * [STACK_TOP, STACK_BAND_HI) — the sentinel return address `osh_run` plants, and above it the
      CALLER'S FRAME AREA, which belongs to the callee rather than to the case. An Alcyon/DRI C
      routine writes its own arguments back into it (`move.l d0,8(a6)`, the write-to-`(sp)`
      first-argument idiom), and a case entering a routine mid-body puts its synthetic frame base up
      here so A6 and A7 stand where the routine's own `link` would have left them — so the function
      under test stores bytes there that no case poked. That is output the candidate cannot
      reproduce through the image, because it is handed the same values as C arguments and has no
      emulated stack at all;
    * whatever OTHER addresses in the band THIS CASE poked. A case that stages state in the band
      deliberately declared those bytes, so a write to one is not hidden output either.

    What is left — [STACK_GUARD_LO, STACK_TOP - STACK_SCRATCH), which is far below where any frame
    of this run reached — is program output the diff would silently hide, which is the one thing the
    cutoff must never do quietly. THE REGION ABOVE THE BAND IS THE DIFF'S JOB NOW, not this guard's:
    a write there lands in compared image and shows as an ordinary byte difference, which names the
    address and both sides' values instead of naming only the address.
    """
    frame_lo = emu.STACK_TOP - emu.STACK_SCRATCH
    staged = {a for at, data in (pokes or {}).items() for a in range(at, at + len(data))}
    return [a for a in o_writes if emu.STACK_GUARD_LO <= a < frame_lo and a not in staged]


def hi_garbage(rng, low_word):
    """A 32-bit value with low_word in the low 16 bits and random garbage in the high 16. For a
    register the code uses only as a word (.w ops: dbf / lsl.w / adda.w), feeding this proves the
    high bits are ignored — the reconstruction's (u)int16 casts must drop them as the 68k does.
    """
    return (rng.randint(0, 0xffff) << 16) | (low_word & 0xffff)


def _vet_exclude_bands(exclude, min_a7):
    """Guard every diff `exclude` band before it silently drops bytes from the comparison.

    An exclude band suspends the byte-for-byte guarantee for its range, so it must be provably
    stack scratch — not program output. Two cheap checks against the deepest stack pointer the
    oracle reached (min_a7 — stack grows down, so live stack is [min_a7, base)):
      (A) the band must extend past min_a7 — a band lying entirely below where A7 ever descended
          cannot be stack, so excluding it could hide real writes;
      (D) it must cover no *named* global (names.txt var/fn) that sits below min_a7 — such a global
          is provably not stack, so dropping it from the diff could mask a divergence. A named
          global at/above min_a7 is fine: it is legitimately reused as scratch while the stack
          sits over it (e.g. _start relocates its stack across trace_pc).
    A conservatively-wide band (untouched bytes below the used stack, none of them named) passes.
    """
    for lo, hi in (exclude or ()):
        assert hi > min_a7, (
            f"exclude band [{lo:#x},{hi:#x}) lies entirely below the deepest stack pointer "
            f"{min_a7:#x}; those bytes were never stack, so excluding them could hide real output")
        named_below = sorted(a for a in NAME_MAP if lo <= a < min(hi, min_a7))
        assert not named_below, (
            f"exclude band [{lo:#x},{hi:#x}) covers named global(s) below the stack: "
            + ", ".join(f"{NAME_MAP[a]}@{a:#x}" for a in named_below)
            + " — refusing to drop a known global from the diff")


def _hw_refusal_hint():
    """Name the modeled hardware addresses the CANDIDATE was just refused, as a sentence, or ``""``.

    ``os_refused()`` is ONE tally shared by every refusing helper, so a candidate that called
    ``hw_read8()`` on an address this case never declared reds through ``_vet_no_os_refusal`` with a
    bare count and a list of causes that do not mention hardware at all — the reader is sent to look
    for a missing Bconstat gate. The candidate's own read ledger can say which address it was: a slot
    it read whose declared bit is clear was served a refusal, not a byte.

    An address OUTSIDE the modeled set is refused WITHOUT a ledger entry (shim.c records nothing for
    one either), so there is no slot to name — it is described instead, since a reconstruction
    calling ``hw_read8(0xff8604)`` is the other way to arrive here.
    """
    if not _has_hw_ledger:
        return ""
    known, count, slots = _lib.g_hw_file_known(), _lib.g_hw_log_count(), _lib.g_hw_log_slots()
    undeclared = sorted({emu.HW_ADDRS[slots[i]] for i in range(count)
                         if not known & (1 << slots[i])})
    if not undeclared:
        return ""
    return (f" THE CANDIDATE READ MODELED HARDWARE THIS CASE DOES NOT DECLARE: "
            f"{', '.join(f'{addr:#x}' for addr in undeclared)}. Either the case is missing "
            f"hw_seed={{{', '.join(f'{addr:#x}: <byte>' for addr in undeclared)}}}, or the "
            f"reconstruction reads an address the original does not (TRAP_MODEL.md, Phase 7). "
            f"An hw_read8() of an address outside the modeled set refuses here too, and leaves no "
            f"ledger entry to name.")


def _sched_refusal_hint():
    """The clause `_vet_no_os_refusal` adds when a refused run's cause was the WAIT model.

    `os_refused()` is one tally shared by every refusing helper, so a bare count sends the reader
    hunting for a missing Bconstat gate. The two scheduled-write causes are by far the likeliest in
    a case that declares a schedule, and each has a remedy of its own — the same shape
    `_hw_refusal_hint` gives the hardware model.

    They are reported TOGETHER, `_vet_no_os_refusal`'s own rule: an undeclared site's poll returns
    the byte, so a wait at one usually ALSO runs to the cap, and naming only the cap would send the
    reader after the store's value when the site list is what is wrong.
    """
    if not _has_sched:
        return ""
    clauses = []
    if _lib.g_sched_undeclared():
        declared = ", ".join(f"site {i}: {_lib.g_sched_site_polls(i)} poll(s)"
                             for i in range(_lib.g_sched_site_count())) or "(none)"
        clauses.append(
            f" {_lib.g_sched_undeclared()} of them were a POLL AT A SITE THIS CASE DID NOT DECLARE: "
            f"the run's declared sites took {declared}"
            f", and the reconstruction called sched_poll8/sched_poll16/sched_poll32 naming another "
            f"PC. A poll nobody counts is the hole the sites close (os.h, \"WAIT SITES\"), so it "
            f"is refused rather than served. Either the case is missing that PC from `wait_sites=`, "
            f"or the reconstruction names a site the original's wait does not re-execute.")
    if _lib.g_sched_exhausted():
        clauses.append(
            f" {_lib.g_sched_exhausted()} of them were a WAIT that ran to os.h's OS_SCHED_POLL_MAX "
            f"without its byte arriving, after {_lib.g_sched_polls()} poll(s): the case's schedule "
            f"never released it. Check the store's value against the byte the wait compares, and "
            f"the trigger PC against the instruction the wait re-executes.")
    return "".join(clauses)


def _vet_no_os_refusal(entry):
    """Reject a run in which the CANDIDATE made an os_* call the TOS model refuses — a FALSE GREEN.

    Call it after EVERY candidate run, the poison pass included — a refusal reached only on the
    poisoned image is the same untested-but-green case.

    The oracle's own tally is necessarily zero here: a refused trap sets ``g_unmodeled`` and
    ``emu.run()`` raises long before the diff. So any candidate-side refusal is an asymmetry, and it
    is the one that hides a missing guard (include/os.h, "refusing a call, on BOTH sides"). The
    seeded PSG model's refusal routes here too (``psg_port_read`` of an undeclared register), where
    the oracle's lives in its own counter — same asymmetry, and the remedy is named below.
    """
    refusals = _lib.g_os_refusal_count()
    if not refusals:
        return
    raise AssertionError(
        f"function @ {entry:#x}: the candidate made {refusals} os_* call(s) the TOS model REFUSES "
        f"to serve, while the oracle made none — so a clean diff here would prove nothing. A refusal "
        f"rejects the ORACLE's whole run (g_unmodeled), but on the candidate side it only returns a "
        f"sentinel and touches neither the out-param nor the image, so the candidate is free to "
        f"differ exactly where the oracle declines to look. Three causes: the candidate is missing a "
        f"guard the original has (the Bconstat gate before Bconin, a test of Fopen's handle); or "
        f"this case needs the state staged (harness.console_key(), harness.stage_files(), "
        f"psg_seed={{reg: value}} for a PSG register the candidate reads back) so BOTH sides execute "
        f"the call; or a stop_pc checkpoint ended the oracle before a call the candidate still "
        f"makes. See tools/recreate_kit/TRAP_MODEL.md."
        + _hw_refusal_hint() + _seq_refusal_hint() + _sched_refusal_hint())


def _seq_refusal_hint():
    """...and the hint for a candidate that read PAST THE END of a declared SEQUENCE (Phase 16).

    That read charges the same shared ``os_refused()`` every other candidate refusal does, so the
    bare count above sends the reader to hunt for a missing ``Bconstat`` gate.

    IT IS A FACT AND NOT A GUESS, which is what the candidate's own spent counters buy: the hint
    fires only when this run really ran off the end of a list, and it names the ADDRESS and the READ
    INDEX exactly as ``_vet_io_sequences_are_servable`` does for the oracle. It is the case where
    ONLY the reconstruction over-reads — where by construction the oracle has nothing to say — so
    without these counters there was nothing to name and the hint had to be offered to every refused
    case that declared any list at all, which is noise on the many it does not explain.
    """
    if not _has_hw_ledger or not _lib.g_io_seq_spent():
        return ""
    return (f" AND THE CANDIDATE READ PAST THE END OF A DECLARED I/O SEQUENCE "
            f"{_lib.g_io_seq_spent()} time(s), the first of them read {_lib.g_io_seq_spent_index()} "
            f"of {_lib.g_io_seq_spent_addr():#x}. A list says what successive reads of an address "
            f"yielded AND how many reads it describes, and the read after the last is refused "
            f"rather than served the last byte again — so this is a reconstruction that reads the "
            f"address more times than the case's own list allows, where the ORACLE's run stayed "
            f"inside it. Lengthen the list (`io_seed={{{_lib.g_io_seq_spent_addr():#x}: [<byte>, "
            f"…]}}`, one byte per read) or fix the loop (TRAP_MODEL.md, Phase 16).")


def refusal_hints():
    """The model-refusal hints a "both sides refused" diagnostic should carry, as one string.

    PUBLIC for `arm_candidate`'s reason: a caller outside this module that arms the candidate itself
    also has to DIAGNOSE a run where both sides refused, and the hints belong together — a caller
    that reached for one private name would print some of the causes. Every hint
    ``_vet_no_os_refusal`` appends belongs here, the SEQUENCE's included: each is silent unless this
    run's own counters say it applies, so the composite costs a caller nothing it does not need.
    """
    return _hw_refusal_hint() + _seq_refusal_hint() + _sched_refusal_hint()


def _vet_audio_capture_off(entry):
    """Reject a differential run made while the oracle's AUDIO-CAPTURE mode is armed — a FALSE GREEN.

    The mode (``emu.audio_capture``, tools/recreate_kit/TRAP_MODEL.md) serves a handful of hardware
    reads the oracle otherwise refuses: the ``$ff8800`` register read-back and the 50 Hz colour-ST
    tempo bytes. Every one of those answers is ``shim.c``'s invention rather than the game's data, so
    a reconstruction that agreed with the oracle across one would be verified against ``shim.c`` —
    which is the exact class of false green the refusals exist to close. The mode is for an
    extraction tool that runs the ORIGINAL only; it is never valid for a differential.

    It is process-global oracle state, so nothing about the CASE says whether it is armed — an
    extractor, or a case that raised before disarming, is enough. Hence a vet here rather than a
    convention. It is deliberately NOT in ``emu.run()``: a bare ``run()`` with the mode on is exactly
    what an extractor does, and is the whole point of the mode.
    """
    if not emu.audio_capture_on():
        return
    raise AssertionError(
        f"function @ {entry:#x}: the oracle's opt-in AUDIO-CAPTURE mode is armed, so this "
        f"differential would compare the candidate against reads shim.c FABRICATED — the $ff8800 "
        f"register-file read-back and the 50 Hz colour-ST tempo bytes ($fffa01 bit 7 / $ff820a bit "
        f"1) — instead of against the game's own data. A green result would mean the reconstruction "
        f"agrees with tools/recreate_kit/oracle/shim.c, not that it agrees with the original. Turn "
        f"the mode off before running a differential: `emu.audio_capture(False)`, or scope it with "
        f"`with emu.audio_capturing():` so it cannot leak out of the block that needed it. See "
        f"tools/recreate_kit/TRAP_MODEL.md.")


def _vet_fdc_disarmed(entry):
    """Reject a differential made while the oracle's FDC/DMA model is ARMED (TRAP_MODEL.md, Phase 17).

    The model is wired into the ORACLE alone (ruling R-D4-1: a candidate links src/fdc.c unwired until
    a host-C row needs the device), so a differential with it armed would compare a candidate whose
    $ff8604 reads answer the declared map's 0 against an original served a working floppy — a red that
    says nothing, or, for a routine that never touches the drive, a green that hides an armed device
    nobody meant. Process-global like the audio-capture mode, hence a vet rather than a convention. A
    floppy routine's two shores run on the oracle (a ROM project's slices and blobs), where the model
    serves both alike."""
    if not emu.fdc_armed():
        return
    raise AssertionError(
        f"function @ {entry:#x}: the oracle's FDC/DMA model is ARMED, and the candidate has no device "
        f"wired (TRAP_MODEL.md, Phase 17) — a differential would compare a working floppy against an "
        f"unmodeled one. Disarm it first: `emu.fdc_disarm()`.")


def _seed_candidate(reset, encode, seed, available):
    """Install one model's seed in the candidate and clear its ledger — the shape ALL THREE use.

    Called before EVERY candidate run, the poison re-run included, exactly as ``emu.run`` re-seeds
    the oracle before every run. A candidate left holding the previous case's state could read
    something it never declared and stay green on it, which is the whole false green these models
    close; and a ledger left holding the previous run's entries would be compared against this run's
    oracle stream.

    ``encode`` wraps the ORACLE's own encoder (``emu.psg_seed_bytes`` / ``emu.hw_seed_bytes`` /
    ``emu.io_seed_entries`` / ``emu.io_seq_entries``), so the two sides cannot disagree about what
    the case's dict means. It returns ``(columns, trailing)``: the parallel arrays the candidate's
    reset takes, each as a ``(ctypes element type, sequence)`` pair, and a TUPLE of the scalars that
    follow them — a known-MASK for the two byte-file models, an entry COUNT for the address-keyed
    map, a row count AND a pool length for the sequence table. The models really are four shapes;
    what is shared is the reset-then-install contract above, which is the half a missing call would
    break silently.

    ``available`` is the optional-ABI flag: a candidate without the group is left alone here and
    refused later, by the vet that has the oracle's own traffic as its witness.
    """
    if not available:
        return
    columns, trailing = encode(seed)
    reset(*[(ctype * len(values))(*values) for ctype, values in columns], *trailing)


def _byte_file_encoder(encode):
    """Adapt a ``(values, known-mask)`` encoder to ``_seed_candidate``'s ``(columns, trailing)``."""
    def encoded(seed):
        values, known = encode(seed)
        return ((ctypes.c_uint8, values),), (known,)
    return encoded


def _io_map_encoder(io_seed):
    """...and the address-keyed map's own shape: three parallel columns, and the entry count.

    The third is the store flag per address (``emu.write_through`` / ``emu.store_not_reached``, else
    a declared constant), which the candidate's ``src/hw.c`` decodes with the same ``os.h`` rule the oracle's shim does.
    """
    addrs, values, writeback = emu.io_seed_entries(io_seed)
    return ((ctypes.c_uint32, addrs), (ctypes.c_uint8, values),
            (ctypes.c_uint8, writeback)), (len(addrs),)


def _io_seq_encoder(io_seq):
    """...and the DECLARED SEQUENCE table's (Phase 16): three parallel columns plus the flat byte
    POOL they index, followed by the row count AND the pool's length.

    Two trailing scalars rather than one, because the pool's length is not derivable from the rows:
    ``os_io_seq_install`` bounds every row's offset against it, and a pool larger than the cap
    installs nothing at all.
    """
    addrs, offsets, lengths, pool = emu.io_seq_entries(io_seq)
    return ((ctypes.c_uint32, addrs), (ctypes.c_uint32, offsets), (ctypes.c_uint32, lengths),
            (ctypes.c_uint8, pool)), (len(addrs), len(pool))


def _seed_candidate_psg(psg_seed):
    """Install the case's PSG seed (``{register: value}``) in the candidate. See _seed_candidate."""
    _seed_candidate(_lib.g_psg_reset if _has_psg_ledger else None,
                    _byte_file_encoder(emu.psg_seed_bytes), psg_seed, _has_psg_ledger)


def _vet_declared_state_matches(entry, what, oracle_bytes, oracle_known, cand_file, cand_known, why):
    """Compare one model's off-image byte file (and its known-mask) against the candidate's.

    Shared by both seeded models, because the comparison is one rule: given equal seeds both sides
    hold equal bytes BY CONSTRUCTION, so what this can catch is not the reconstruction but the two
    model IMPLEMENTATIONS drifting — a register-width mask added on one side, a slot numbering
    changed, capture state leaking into a differential. The known-mask travels with the bytes since
    "declared 0" and "never declared" are different chips.

    ``cand_file`` is read through a cast sized from the ORACLE's own file, so the two sides cannot
    disagree about the length; ``why`` is the model-specific consequence, which is the half of the
    message a reader acts on.
    """
    if (oracle_bytes, oracle_known) == (cand_file, cand_known):
        return
    raise AssertionError(
        f"function @ {entry:#x}: {what} diverged — oracle={oracle_bytes.hex()} "
        f"(known {oracle_known:#06x}) cand={cand_file.hex()} (known {cand_known:#06x}). {why}")


def _candidate_bytes(accessor, length):
    """``length`` bytes from a candidate ``const uint8_t *`` export, sized by its caller."""
    return bytes(ctypes.cast(accessor(), ctypes.POINTER(ctypes.c_uint8 * length)).contents)


def _vet_ledger_below_cap(what, oracle_entries, cand_entries, cap, const_name):
    """Refuse a comparison of two off-image ledgers that reached their shared cap.

    Both sides stop logging SILENTLY there, so two streams that diverge only past it truncate to the
    same list and compare EQUAL — a green that means "we stopped looking". One rule for both models
    (Phases 6 and 7), because it is a property of the ledger protocol rather than of either chip.

    Deliberately over-strict AT the cap: an oracle ledger of exactly `cap` entries is complete (its
    own dropped-counter would already have raised in emu.run), but the candidate has no such counter
    and genuinely cannot tell full from truncated, so both take the same bound. The cost is a loud
    false red on a run with exactly `cap` accesses. A bare `assert` would vanish under `python -O`,
    taking the guard with it; this is a raise. (The Dosound ledger keeps its own bare `assert` —
    it predates this and is deliberately left alone.)
    """
    if oracle_entries < cap and cand_entries < cap:
        return
    raise AssertionError(
        f"the {what} ledger hit its cap ({cap}): oracle={oracle_entries} cand={cand_entries} — the "
        f"compare beyond it would be blind; shorten the run or raise {const_name} in include/os.h "
        f"(its mirror in harness.py is pinned to it)")


def _vet_write_ledger_below_cap(entry, o_regs):
    """Refuse a differential whose ORACLE run filled the write ledger.

    `shim.c`'s `logw` saturates at `emu.MAX_WRITES` write events and counts nothing past it, so the
    write set `emu.run` hands back is truncated without saying so — and a truncated write set is
    exactly the input a band check reads as "the run wrote nowhere else". That is the same class of
    blind green `_vet_ledger_below_cap` refuses one tier down for the two off-image ledgers.

    HERE AND NOT IN `emu.run`, deliberately. Truncation fabricates nothing: the final memory is the
    run's own and so is every register. A bare `emu.run` caller that never looks at the write set is
    therefore served — a Copylock run into the blob fills the ledger honestly and is compared on its
    MEMORY (projects/wonderboy's test_copylock.py). A DIFFERENTIAL is where a write set becomes a
    claim, so this is where it is refused. The split, and its precedent, are stated in `emu.run`.
    """
    if not o_regs.get("writes_truncated"):
        return
    raise AssertionError(
        f"the oracle run of {entry:#x} filled the write ledger ({emu.MAX_WRITES} events; shim.c's "
        f"MAX_WRITES) and the rest were dropped, so its write set is truncated and any band check "
        f"made against it would be blind past the cap. Shorten the run — a stop_pc earlier in the "
        f"routine — or raise MAX_WRITES in tools/recreate_kit/oracle/shim.c (its mirror in "
        f"oracle/emu.py is pinned to it by hand)")


# The off-image OS event ledger's kinds, spelt for a human reading a failure.
_OS_EVENT_NAMES = {OS_EVENT_CONOUT: "Cconout", OS_EVENT_IKBD: "Bconout(IKBD)",
                   OS_EVENT_GEM_MOUSE: "graf_mouse", OS_EVENT_VDI_CURSOR: "cursor",
                   OS_EVENT_AUXOUT: "Cauxout", OS_EVENT_PRNOUT: "Cprnout",
                   OS_EVENT_PTERM: "Pterm", OS_EVENT_SETSCREEN: "Setscreen",
                   OS_EVENT_SETPALETTE: "Setpalette", OS_EVENT_SETCOLOR: "Setcolor",
                   OS_EVENT_VSYNC: "Vsync"}
# The kinds whose value is a CHARACTER, so a diverging string reads as one. Pterm's is an exit code
# and the IKBD's is a command byte — showing either as a letter would be actively misleading.
_OS_EVENT_CHARACTER_KINDS = (OS_EVENT_CONOUT, OS_EVENT_AUXOUT, OS_EVENT_PRNOUT)

# ...and the four the `tos_xbios_video_unmodeled` waiver drops. Spelt as a set here rather than
# tested one kind at a time so that a fifth video kind added to os.h joins the waiver by being added
# here, and not by five comparisons drifting apart.
_OS_EVENT_XBIOS_VIDEO_KINDS = frozenset((OS_EVENT_SETSCREEN, OS_EVENT_SETPALETTE,
                                         OS_EVENT_SETCOLOR, OS_EVENT_VSYNC))


def _os_event_text(events):
    """One readable line for an ordered OS event stream. Device bytes are shown as characters where
    they are printable, because a diverging string is what a reader is almost always looking at."""
    def one(kind, value):
        name = _OS_EVENT_NAMES.get(kind, f"kind {kind}")
        if kind in _OS_EVENT_CHARACTER_KINDS and 0x20 <= value < 0x7F:
            return f"{name}({chr(value)!r})"
        return f"{name}({value:#x})"
    return "[" + ", ".join(one(kind, value) for kind, value in events) + "]"


def _vet_os_event_state(entry, o_regs):
    """Compare the two sides' ordered off-image OS event streams — console, AUX: and printer bytes,
    IKBD command bytes, the cursor-visibility calls, and the process ENDING (TRAP_MODEL.md, Phase 13).

    None of those touch the image, so a reconstruction that prints nothing, sends no IKBD command,
    leaves the pointer showing or runs on past a `Pterm` the original made is byte-identical to one
    that gets them right; this is the only thing that can tell them apart — a `Pterm` entry the other
    side lacks IS "who terminated", and a differing value is the exit code. Unconditional, unlike the
    Dosound ledger's check: every candidate links src/os_log.c (the ABI is required at import), so
    there is no "candidate cannot answer" case to branch on.

    ...WITH ONE DECLARED EXCEPTION. The XBIOS video and colour group (Setscreen, Setpalette,
    Setcolor, Vsync) reaches this stream only for a project whose cores go through the kit's doors
    for it; one that models the group as its own no-ops declares `tos_xbios_video_unmodeled = true`
    in its project.toml, and the four kinds are then dropped from BOTH sides. That is the coverage
    every project had before the doors existed — stated in the config instead of assumed here.
    """
    oracle = [tuple(event) for event in o_regs.get("events", [])]
    n = _lib.g_os_event_count()
    kinds, values = _lib.g_os_event_kinds(), _lib.g_os_event_values()
    cand = [(kinds[i], values[i]) for i in range(n)]
    if _CFG.tos_xbios_video_unmodeled:
        oracle = [event for event in oracle if event[0] not in _OS_EVENT_XBIOS_VIDEO_KINDS]
        cand = [event for event in cand if event[0] not in _OS_EVENT_XBIOS_VIDEO_KINDS]
    _vet_ledger_below_cap("OS event", len(oracle), len(cand), OS_EVENT_LOG_MAX, "OS_EVENT_LOG_MAX")
    if oracle == cand:
        return
    raise AssertionError(
        f"function @ {entry:#x}: the off-image OS event streams differ\n"
        f"  oracle: {_os_event_text(oracle)}\n"
        f"  cand:   {_os_event_text(cand)}\n"
        f"None of these calls touches the image, so the byte diff cannot see them: a console byte "
        f"never printed, an IKBD command never sent, or a mouse-cursor call in the wrong place is "
        f"invisible except here.")


def _vet_rom_io_reads_are_modelled(entry, o_regs):
    """Refuse a ROM-mode run that read an I/O byte NO MODEL SERVES. No-op for a .PRG project.

    Phase 7 models a NAMED SET of I/O addresses and Phase 15's DECLARED I/O MAP serves whatever else
    the CASE declared by address; every address left over answers the silent 0 an off-image read has
    always answered, on BOTH sides. For a game that was a small surface — a game touches few
    registers and its reconstruction is held to the ones it does. An OPERATING SYSTEM touches the
    whole machine, so `Getrez` reading `$ff8260`, `Physbase` reading `$ff8201` and `Setcolor`
    reading the palette back would each be verified GREEN against a fabricated 0. Refused instead,
    naming the address and the declaration that answers it.

    The admissible set and the refused set are ONE predicate (`os.h`'s `os_io_is_page`), so every
    address this can fire on is one an `io_seed` can declare — a refusal whose remedy does not exist
    would be worse than the silent 0 it replaced.

    ROM mode's OTHER two structural claims — that no modelled trap was served and that nothing
    stored into the ROM — are `emu`'s (`_vet_rom_mode_is_modelless`, `_vet_no_store_into_rom`),
    because they hold of any run whatever. This one is a DIFFERENTIAL's: `emu.run` drives a boot
    and a bootstrap, whose I/O reads are nobody's enumerated list, and a false green needs something
    being verified. That is Phase 7's own split, kept verbatim (TRAP_MODEL.md, "ROM mode").
    """
    if not (emu.ROM_MODE and o_regs["io_unmodeled_reads"]):
        return
    first = o_regs["io_unmodeled_first"]
    raise AssertionError(
        f"{label(entry)} @ {entry:#x}: the oracle made {o_regs['io_unmodeled_reads']} read(s) of "
        f"the I/O page that no model serves, the first at {first:#x}. It was answered 0 — on both "
        f"sides, so the case would go green against a byte the model invented rather than against "
        f"the machine's. Declare the address: `io_seed={{{first:#x}: <byte>}}` is the one door, at "
        f"any access width — it serves every byte of the page, routing a Phase-7 named slot "
        f"(emu.HW_ADDRS) into that model for you and refusing only the YM2149's block, which "
        f"`psg_seed` owns by register number. What a declaration is worth is the evidence for what "
        f"the machine really answers there (TRAP_MODEL.md, Phases 7 and 15).")


def _vet_heap_pointers_agree(entry, o_regs):
    """Both sides' Malloc arenas must have grown by the same amount over one run.

    The block a bump allocator hands out is only right if the pointer behind it is, and the pointer
    is off-image on both sides: a reconstruction that rounds a request differently, allocates once
    where the original allocated twice, or asks for a size one word out lands its NEXT block
    somewhere the oracle's never was — and until that block's contents are written the byte diff
    sees nothing at all.

    ASKED WHENEVER EITHER SIDE MOVED, which is the half that catches an allocation a reconstruction
    never makes: a candidate that hands back a plausible address without calling `os_malloc` leaves
    the arena at the base, and its FIRST block is the base — the one address at which the image diff
    agrees with an oracle that really allocated. Nothing but this comparison can tell those apart.
    (It used to be asked only of a candidate that had allocated, so that a project modelling Malloc
    privately did not redden; the one project doing that now calls `os_malloc` like everyone else.)
    """
    candidate = _lib.g_os_heap_pointer()
    oracle = o_regs.get("heap")
    if oracle is None or candidate == oracle:
        return
    raise AssertionError(
        f"function @ {entry:#x}: the two Malloc arenas grew differently — oracle "
        f"{emu.OS_HEAP_BASE:#x}..{oracle:#x} ({oracle - emu.OS_HEAP_BASE:#x} bytes), candidate "
        f"{emu.OS_HEAP_BASE:#x}..{candidate:#x} ({candidate - emu.OS_HEAP_BASE:#x} bytes). The bump "
        f"pointer is off-image on both sides, so this is invisible to the byte diff until a later "
        f"block lands at the wrong address. Check the reconstruction's request sizes and how many "
        f"os_malloc() calls it makes against the original's GEMDOS Malloc trap sites.")


def _psg_event_text(events):
    """One ledger's events as readable text: ``r7=0xc0`` for a write, ``r7->0xc0`` for a read."""
    return [f"r{reg}{'=' if kind == OS_PSG_EVENT_WRITE else '->'}{value:#04x}"
            for kind, reg, value in events]


def _vet_psg_seed_reaches_the_path(entry, psg_seed, pokes, o_regs):
    """Refuse a case whose ``psg_seed`` declares state the run it describes never reads.

    ONE chip, TWO doors, and the seed only opens one of them (TRAP_MODEL.md, "One chip, three
    files"). ``psg_seed=`` declares the DIRECT path's off-image register file; ``psg_regs()`` stages
    the file XBIOS ``Giaccess`` reads, which lives in the image. The two arguments look identical at
    a call site — both are ``{register: byte}`` — and picking the wrong one is silent: the seed is
    installed, nothing reads it, and the case passes while testing the read-back it meant to stage
    not at all. Two shapes of that mistake, refused here because nothing downstream can see them:

    * **both doors at once.** A case that seeds AND pokes ``OS_PSG_REGS`` is describing one chip's
      contents twice, in two models that never see each other's stores — and a run that actually
      reached both would be refused by the mixed-path guard anyway.
    * **the seed goes unread while ``Giaccess`` runs.** The run made no direct access at all, so the
      seed cannot have been read by anything; that it also called ``Giaccess`` says which door the
      routine really uses.

    A seed unread by a run that touches NEITHER path is left alone: an over-declared input is
    ordinary (a case that seeds a register the branch it takes never reads), and refusing it would
    make the seed a claim about control flow rather than about the chip.
    """
    if psg_seed is None:
        return
    psg_file_end = OS_PSG_REGS + OS_PSG_NREGS
    overlapping = sorted(addr for addr, value in (pokes or {}).items()
                         if OS_PSG_REGS < addr + len(value) and addr < psg_file_end)
    if overlapping:
        raise AssertionError(
            f"function @ {entry:#x}: this case passes psg_seed={psg_seed} AND pokes the "
            f"Giaccess register file at {', '.join(hex(a) for a in overlapping)} "
            f"(harness.psg_regs / OS_PSG_REGS {OS_PSG_REGS:#x}). Those are the YM2149's TWO "
            f"doors and they are separate models: psg_seed declares the direct $ff8800/$ff8802 "
            f"path's off-image register file, psg_regs() stages the in-image file the XBIOS trap "
            f"reads, and neither sees the other's stores. Declare the one the routine actually uses "
            f"— a run that reached both would be refused by the mixed-path guard (TRAP_MODEL.md, "
            f"Phases 3 and 6).")
    if not o_regs["psg_direct"] and o_regs["psg_giaccess"]:
        raise AssertionError(
            f"function @ {entry:#x}: this case passes psg_seed={psg_seed}, but the run "
            f"made no direct $ff8800/$ff8802 access at all — so nothing read the seed — while "
            f"issuing {o_regs['psg_giaccess']} XBIOS Giaccess call(s). This routine reaches the chip "
            f"through the TRAP path, whose register file is staged with harness.psg_regs() and lives "
            f"IN the image; psg_seed is the direct path's, and here it declares state no instruction "
            f"in the run can see. Stage the other door (TRAP_MODEL.md, Phases 3 and 6).")


def _vet_psg_state(entry, o_regs):
    """Compare the direct PSG path's two off-image surfaces against the candidate's (src/psg.c).

    Neither is in the image, so neither is covered by the byte diff: a reconstruction could skip a
    register access, write the wrong value, order them wrongly, ignore a read-back it should have
    merged, or READ THE WRONG REGISTER, and the memory comparison would see nothing. The LEDGER
    catches all of those — which is why it carries reads as well as writes. A transposed
    read-modify-write is the case that forced it: read register 8, merge, write register 7, where
    register 8 happens to hold what 7 did. Its write stream is a correct run's, byte for byte, and so
    is the register file it leaves; only the read entry separates the two.

    The FILE is a CROSS-CHECK of the two implementations rather than extra coverage of the
    reconstruction: both sides store into it on exactly the writes they log, so under equal seeds an
    equal ledger already implies an equal file. What it can catch is the two model implementations
    themselves drifting — a register-width mask added on one side, capture-mode state leaking into a
    differential — which is the one thing the ledger comparison cannot see. It is compared with the
    known-register mask, since "written 0" and "never written" are different chips.

    The group is optional ABI (see ``_has_psg_ledger``) with the oracle's own traffic as the witness:
    a candidate without it is served only while the oracle never touches the path, exactly as for the
    Dosound ledger. The witness is the oracle's direct-ACCESS tally rather than its ledger's write
    projection, because a run that only READS the chip writes no register — and a candidate that
    hardcoded what it should have read is exactly what this exists to catch.
    """
    o_psg = o_regs["psg_events"]
    if not _has_psg_ledger:
        if o_regs["psg_direct"]:
            raise AssertionError(
                f"the oracle made {o_regs['psg_direct']} direct PSG access(es) but {_CFG.name}'s "
                f"candidate exports no {'/'.join(_missing_psg_ledger)} — neither the register "
                f"stream nor the chip state can be compared, so a divergence in either would pass "
                f"unnoticed. That is tools/recreate_kit/src/psg.c's ABI: build the candidate "
                f"through kit.mk, whose SRC sweeps $(KIT)/src/*.c")
        return

    count = _lib.g_psg_log_count()
    kinds, regs, vals = _lib.g_psg_log_kinds(), _lib.g_psg_log_regs(), _lib.g_psg_log_vals()
    c_psg = [(kinds[i], regs[i], vals[i]) for i in range(count)]
    _vet_ledger_below_cap("direct-PSG", len(o_psg), count, OS_PSG_LOG_MAX, "OS_PSG_LOG_MAX")
    if o_psg != c_psg:
        raise AssertionError(
            f"function @ {entry:#x}: direct-PSG access stream mismatch — "
            f"oracle={_psg_event_text(o_psg)} cand={_psg_event_text(c_psg)} "
            f"(`rN=v` wrote v to register N, `rN->v` read v back from it). The $ff8800/$ff8802 "
            f"ports are outside the image, so this divergence is invisible to the byte diff")

    # Sized from the oracle's own file, so the two casts cannot disagree about the register count.
    _vet_declared_state_matches(
        entry, "the modeled YM2149 register file", o_regs["psg_file"], o_regs["psg_known"],
        _candidate_bytes(_lib.g_psg_file, len(o_regs["psg_file"])), _lib.g_psg_file_known(),
        "That file is what a read-back answers from, so the next run of this driver would be served "
        "different bytes on the two sides")


def _seed_candidate_hw(hw_seed):
    """Install the case's hardware seed (``{address: byte}``) in the candidate. See _seed_candidate."""
    _seed_candidate(_lib.g_hw_reset if _has_hw_ledger else None,
                    _byte_file_encoder(emu.hw_seed_bytes), hw_seed, _has_hw_ledger)


def _seed_candidate_io(io_seed):
    """Install the case's DECLARED I/O MAP (``{address: byte}``) in the candidate (Phase 15).

    Takes the map ``emu.seed_split`` already routed, so a Phase-7 named slot the case declared here
    has left for ``_seed_candidate_hw`` before this is called. See _seed_candidate.
    """
    _seed_candidate(_lib.g_io_reset if _has_hw_ledger else None,
                    _io_map_encoder, io_seed, _has_hw_ledger)


def _seed_candidate_seq(io_seq):
    """Install the case's DECLARED SEQUENCES (``{address: [b0, b1, …]}``) in the candidate (Phase 16).

    Takes the table ``emu.seed_split`` already separated out, whatever model names each address: a
    sequence on a Phase-7 NAMED SLOT is installed here too, and the candidate's ``hw_read8`` serves
    it — one table, two ledgers, which is the model's shape (``os.h``). See _seed_candidate.
    """
    _seed_candidate(_lib.g_io_seq_reset if _has_hw_ledger else None,
                    _io_seq_encoder, io_seq, _has_hw_ledger)


def _vet_schedule_is_runnable(entry, schedule, wait_sites):
    """Refuse a differential whose schedule the CANDIDATE cannot mirror — before either side runs.

    Three shapes. An ``insn`` trigger names an instruction index, and a ``read`` trigger an address
    whose READS are counted; the candidate has neither an instruction counter nor a read counter —
    it counts POLLS, which is the one event both shores can key on — so the oracle would make the
    store and the candidate would spin, which reads as a hung test rather than as a case that could
    never have worked. And a schedule against a candidate with no ``src/sched.c`` linked is the same
    thing one level down — the entries would fire on the oracle alone, and every byte the agent
    supplied would come back as a diff against a reconstruction that never saw it.

    A THIRD SHAPE USED TO BE REFUSED HERE AND IS NOT ANY MORE: a schedule naming more than one
    trigger PC. It was refused because both sides counted a run TOTAL, which two waits can balance by
    cancellation; the counts are now kept PER WAIT SITE on both shores (os.h, "WAIT SITES"), so two
    waits in one run are an ordinary case. What replaces it is stricter and lives in the encoder —
    every trigger PC must be a declared site (``emu.wait_site_pcs``), and a poll at an undeclared
    site is refused by ``sched_poll8`` — so a wait can no longer go uncounted at all.
    """
    if not schedule and not wait_sites:
        return
    if not _has_sched:
        raise AssertionError(
            f"the case for {label(entry)} @ {entry:#x} declares a scheduled write, but "
            f"{_CFG.name}'s candidate exports no {'/'.join(_missing_sched_abi)} — "
            f"tools/recreate_kit/src/sched.c is not linked into it, so the agent's store would be "
            f"made on the ORACLE side only and every byte it supplied would read as a divergence. "
            f"Build the candidate through kit.mk, whose SRC sweeps $(KIT)/src/*.c.")
    # SHAPE FIRST. The trigger-set test below indexes `spec["pc"]`, so an entry that names neither
    # trigger — or both — would come out of here as a bare KeyError naming nothing. emu's encoder
    # owns every field's shape and its messages say what is wrong; run them before reading a key.
    emu.schedule_entries(schedule)
    for key, counts, door in (("insn", "instructions", "an oracle-only run (emu.run)"),
                              ("read", "reads of an address",
                               "the two oracle DOORS (emu.run and emu.run_bench), where both sides "
                               "are real 68000 code — it is what prices a routine that waits")):
        wrong = [i for i, spec in enumerate(schedule or ()) if key in spec]
        if wrong:
            raise AssertionError(
                f"the case for {label(entry)} @ {entry:#x} schedules entr(ies) {wrong} on a "
                f"`{key}` trigger, which a differential cannot run: the candidate is C and counts "
                f"POLLS, not {counts}, so nothing on that side could fire the store at the same "
                f"moment. Give the entry a `pc` trigger — the address of the instruction the "
                f"original's wait loop re-executes — and have the reconstruction read that byte "
                f"through `sched_poll8`. The `{key}` trigger is for {door}.")
    # ...and every trigger PC must be a declared WAIT SITE, which the encoder owns because the site
    # list is what both shores key their counters by. Run it here so the case is refused before
    # either core does, with the encoder's own wording.
    emu.wait_site_pcs(schedule, wait_sites)


def arm_candidate(psg_seed=None, hw_seed=None, io_seed=None, scheduled=(), sites=()):
    """PUT THE CANDIDATE'S MODELS IN THE STATE A RUN IS ENTITLED TO ASSUME, as `differential` does.

    Every per-run model the kit carries has to be reset and re-seeded before a candidate runs, or it
    inherits the previous case's — a stale Dosound ledger, a refusal tally nobody reset, PSG
    registers from another tune, hardware bytes another case declared. `differential` does this at
    two points of its own; this is the same block, PUBLIC, because a caller outside this module now
    needs it too: an ASM TWIN's differential runs the twin and the C core as two separate candidate
    runs and must arm both identically, or the byte comparison between them proves nothing.

    IT IS PUBLIC SO THAT IT CANNOT DRIFT. The alternative — and what the first twin suite to need it
    actually did — is a hand copy reaching four underscore-private names across a module boundary.
    That copy stays green when the kit grows a FIFTH model to arm, because both shores of ITS
    comparison are armed by the same stale block: symmetric, wrong, and invisible. Adding the model
    here reaches every caller.
    """
    if _has_dosound_ledger:
        _lib.g_dosound_log_reset()
    _lib.g_os_event_reset()
    _lib.g_os_heap_reset()
    _lib.g_os_refusal_reset()
    # ONE DOOR, TWO MODELS — and the SAME routing `emu.run` did for the oracle, from the same
    # function: were only one shore to route a named slot out of `io_seed`, the oracle would serve
    # it from Phase 7 while the candidate refused it, and the mismatch would read as a
    # reconstruction bug rather than as the two shores disagreeing about which model owns an address.
    hw_seed, io_seed, io_seq = emu.seed_split(hw_seed, io_seed)
    _seed_candidate_psg(psg_seed)
    _seed_candidate_hw(hw_seed)
    _seed_candidate_io(io_seed)
    _seed_candidate_seq(io_seq)
    _seed_candidate_sched(scheduled, sites)


def candidate_psg_events():
    """The candidate's ordered YM2149 stream from the run that just finished, as the oracle's
    ``emu.psg_events()`` reports the oracle's: ``(kind, register, value)`` per direct access.

    PUBLIC for `arm_candidate`'s reason. An ASM TWIN's differential compares the twin's chip traffic
    against the C core's as two separate candidate runs (the twin's lands in the ORACLE's ledger,
    since it writes the real ports under Musashi), and the alternative — a hand copy of these three
    lines reaching into ``_lib`` across a module boundary — is what the first twin suite to need it
    actually wrote. The copy also loses the optional-ABI diagnosis below.
    """
    if not _has_psg_ledger:
        raise AssertionError(
            f"{_CFG.name}'s candidate exports no {'/'.join(_missing_psg_ledger)}, so it keeps no "
            f"direct-PSG ledger to read — build it with tools/recreate_kit/src/psg.c (README.md, "
            f"\"What the candidate .so must export\")")
    count = _lib.g_psg_log_count()
    kinds, regs, vals = _lib.g_psg_log_kinds(), _lib.g_psg_log_regs(), _lib.g_psg_log_vals()
    return [(kinds[i], regs[i], vals[i]) for i in range(count)]


def _seed_candidate_sched(scheduled, sites):
    """Install the run's schedule in the candidate — the SAME flattened array and the SAME wait-site
    list the oracle was given.

    Unconditional, an empty schedule included, for ``_seed_candidate``'s reason: a list left over
    from the previous case would fire inside this one, and under ``-n auto`` which case that was is
    not stable.
    """
    if not _has_sched:
        return
    n = len(scheduled) // emu.SCHED_FIELDS
    _lib.g_sched_reset(emu.schedule_array(scheduled), n,
                       emu.schedule_array(list(sites)), len(sites))
    # The candidate CLAMPS to OS_SCHED_MAX/OS_SCHED_SITE_MAX and reports what it kept. The encoders
    # refuse an over-long list one level up, so these can only fire if the two sides disagree about
    # a cap — and a schedule silently carrying fewer stores or sites than the case declared reads as
    # a wait loop that simply never ended, which is the worst diagnostic in this model.
    assert _lib.g_sched_count() == n, (
        f"the candidate kept {_lib.g_sched_count()} of the run's {n} scheduled store(s) — its "
        f"OS_SCHED_MAX and the harness's disagree")
    assert _lib.g_sched_site_count() == len(sites), (
        f"the candidate kept {_lib.g_sched_site_count()} of the run's {len(sites)} wait site(s) — "
        f"its OS_SCHED_SITE_MAX and the harness's disagree")


def _vet_schedule_ran_the_same_wait(entry, o_regs):
    """Compare the ORACLE's arrivals against the CANDIDATE's polls, WAIT SITE BY WAIT SITE.

    This is the whole cross-check the model rests on. The store itself is applied from the same list
    on both sides, so a port that spun a different number of times — or did not spin at all, or
    polled a byte the original reads outside the loop — still ends with identical memory and would
    pass the diff. The counts are what separate them: one arrival at the compare is one poll.

    PER SITE, AND THAT IS THE LOAD-BEARING WORD — but it is the FIRING rule that carries the catch,
    not this comparison, and saying so is the honest reading of the measurement. Against run TOTALS a
    run with two waits balances by cancellation: the candidate's store fires an iteration early on
    the second wait and the first wait's poll makes the sum up, so a port that DELETED the first wait
    matches (os.h, "WAIT SITES"; Wonder Boy's `flip_screen` is the arrangement). Keying the FIRING to
    the site is what breaks that — the entry now comes due on its own site's count, so the two sides'
    totals diverge as well.

    THIS COMPARISON IS AN UNPROVEN TRIPWIRE, with the standing the kept-count assertions have. Two
    composites were written to isolate it — the comparison removed beside the deleted first wait, and
    beside a port that moves a poll from one site to the other — and BOTH came back caught by the
    firing rule instead. No input is known that only this line catches. It stays because the day the
    firing rule stops being what it is, this is what would notice; it is not claimed as covered.
    (projects/wonderboy/recreate/STATUS.md, batch 42 phase C.) The totals are asserted below too,
    which costs nothing and catches a site list the two sides somehow ordered differently.
    """
    if not _has_sched or not (o_regs.get("sched") or o_regs.get("sched_sites")):
        return
    sites = o_regs["sched_sites"]
    site_arrivals = o_regs["sched_site_arrivals"]
    site_polls = tuple(_lib.g_sched_site_polls(i) for i in range(len(sites)))
    assert site_arrivals == site_polls, (
        f"{label(entry)} @ {entry:#x}: the two sides ran different wait loops — "
        + ", ".join(f"site {pc:#x}: oracle {a} arrival(s), candidate {p} poll(s)"
                    for pc, a, p in zip(sites, site_arrivals, site_polls))
        + ". Poll exactly the byte the original's compare reads, once per iteration, naming that "
          "compare's own PC as the site, and nothing else (see include/sched.h).")
    arrivals, polls = o_regs["sched_arrivals"], _lib.g_sched_polls()
    assert arrivals == polls, (
        f"{label(entry)} @ {entry:#x}: the oracle arrived at a declared wait site {arrivals} "
        f"time(s) and the candidate polled {polls} time(s) while agreeing site by site — the two "
        f"sides are not reading the same site list in the same order")
    applied, refused = _lib.g_sched_applied(), _lib.g_sched_refused()
    assert (applied, refused) == (o_regs["sched_applied"], 0), (
        f"{label(entry)} @ {entry:#x}: the agent made {o_regs['sched_applied']} store(s) on the "
        f"oracle and {applied} on the candidate ({refused} refused) from the same schedule — the "
        f"two sides did not model the same external write")


def _hw_event_text(events):
    """One ledger's reads as readable text: ``0xfffa01->0xb0``."""
    return [f"{addr:#x}->{value:#04x}" for addr, value in events]


def _vet_read_stream(entry, what, oracle, cand, render, example):
    """Compare one off-image READ ledger against the candidate's, or raise naming both streams.

    Shared by the named set (``_vet_hw_state``) and the declared I/O map (``_vet_io_state``) because
    the argument for comparing them is one argument, and it is the message that carries it: neither
    stream is in the image, so a reconstruction that skipped a read, added one, or aimed one at the
    wrong address writes exactly the bytes a correct one does. ``render`` is the model's own text
    form and ``example`` reads one of its entries aloud, which is the half a reader acts on.
    """
    if oracle == cand:
        return
    raise AssertionError(
        f"function @ {entry:#x}: {what} read stream mismatch — "
        f"oracle={render(oracle)} cand={render(cand)} ({example}). These addresses are outside the "
        f"image, and so is everything such a read leaves behind — a branch it steers, a status flag "
        f"it clears — so this divergence is invisible to the byte diff")


# How wide a read's width tag renders, keyed by the BYTE COUNT os.h records an access width as. From
# `OS_HW_WRITE_WIDTH_*` rather than three literals, so the table cannot come to be keyed on numbers
# the ledgers do not use; the suffix is what the disassembly says where the entry says a number.
_IO_WIDTH_SUFFIX = {OS_HW_WRITE_WIDTH_8: "b", OS_HW_WRITE_WIDTH_16: "w", OS_HW_WRITE_WIDTH_32: "l"}


def _io_event_text(events):
    """The declared I/O map's reads as readable text: ``0xff8260.b->0x02``."""
    return [f"{addr:#x}.{_IO_WIDTH_SUFFIX.get(width, width)}->{value:#0{2 + 2 * width}x}"
            for addr, width, value in events]


def _hw_seed_text(hw_seed):
    """A case's ``hw_seed`` as a reader would type it: ``{0xfffa01: 0xb0}``, or a prescription when
    there is none.

    Python renders a dict of ints in DECIMAL, so the raw form of a hardware seed comes out
    ``{16775681: 176}`` — a reader cannot match that against the address in the disassembly, which is
    the one thing a refusal message exists to let them do. And an absent seed rendered as ``None``
    puts "hw_seed=None declares what the machine held on entry" in a message whose whole point is
    that it does not.
    """
    if not hw_seed:
        return "no hw_seed was given, and a seed is what declares"
    body = ", ".join(f"{addr:#x}: {value:#04x}" for addr, value in sorted(hw_seed.items()))
    return f"hw_seed={{{body}}} declares"


def _vet_hw_reads_are_declared(entry, hw_seed, o_regs):
    """Refuse a differential whose ORACLE read a modeled hardware byte the case never declared.

    **THIS IS PHASE 7'S REFUSAL, AND IT LIVES HERE RATHER THAN IN ``emu.run``** — the one place its
    contract differs from Phase 6's, deliberately. An undeclared PSG read sinks the run inside
    ``emu.run``, so it is refused for every caller. An undeclared *hardware* read is served the 0 it
    has always been served there, and only a DIFFERENTIAL refuses it. Two reasons, and they are the
    whole design:

    * a bare ``emu.run`` is how this workspace drives a game's relocator, its Copylock and its
      bootstrap (``test_copylock.py``, ``test_bootstrap.py``). Those touch hardware nobody has
      enumerated, and an always-on refusal would sink runs that verify nothing and so cannot be
      falsely green;
    * a false green needs something being VERIFIED. That is exactly what a differential is: the
      candidate and the oracle agreeing on a branch that a fabricated 0 chose for both of them,
      which is the ``$ffff820a`` defect BuggyBoy shipped green.

    Four shapes are refused, each with its own remedy, and they are tested NARROWEST FIRST:

    * **stale** — the run WROTE the address and then read it back. The seed declares what the
      machine held on ENTRY, and an instruction of this very run has replaced it, so the served byte
      contradicts the program. Not seedable: end the case before the write, or start after it.
      One read can be stale *and* undeclared, and reporting that as "declare it" sends the reader to
      add a ``hw_seed`` and hit the un-seedable refusal on the next run — so stale is diagnosed
      first, being the strictly narrower answer;
    * **wide** — a 16- or 32-bit read took the byte in along with neighbouring registers the model
      knows nothing about, which it would have to fabricate as 0. Also not seedable, and also
      possible alongside an undeclared byte-read of the same address;
    * **volatile re-read** — the run read a VOLATILE address (``os.h``'s ``os_hw_volatile_slots()``:
      the shifter's video-counter bytes) more than once, and a seed is a per-run CONSTANT, so the
      second read was served the first read's byte. Not seedable either — one number cannot be two:
      end the case before the second read, or split it into two runs. A STATIC address is exempt:
      the machine's answer is the same every time, so one declaration describes every read of it;
    * **undeclared** — nothing said what the byte holds. Declare it with ``hw_seed=``.
    """
    if o_regs["hw_stale"]:
        written = o_regs["hw_stale"]
        raise AssertionError(
            f"function @ {entry:#x}: the oracle WROTE the modeled hardware byte(s) "
            f"{', '.join(f'{addr:#x}' for addr in written)} and then READ one back. "
            f"{_hw_seed_text(hw_seed)} what the machine held on ENTRY, and an instruction of this "
            f"run has replaced it — the model drops hardware writes, so the read would be served "
            f"the entry byte and contradict the program. Adding one cannot fix it: run the case up "
            f"to the write, or enter past it with the seed describing what the write left "
            f"(TRAP_MODEL.md, Phase 7).")
    if o_regs["hw_wide"]:
        wide = o_regs["hw_wide"]
        raise AssertionError(
            f"function @ {entry:#x}: the oracle read the modeled hardware byte(s) "
            f"{', '.join(f'{addr:#x}' for addr in wide)} as part of a 16- or 32-bit access. Only a "
            f"BYTE read of one is served — a wider one takes in the neighbouring MFP/shifter "
            f"registers, which the model would have to fabricate as 0, and the case would be "
            f"verified against that fabrication. Not seedable either: the width is an instruction.")
    if o_regs.get("hw_reread"):
        repeated = o_regs["hw_reread"]
        raise AssertionError(
            f"function @ {entry:#x}: the oracle read the VOLATILE hardware byte(s) "
            f"{', '.join(f'{addr:#x}' for addr in repeated)} MORE THAN ONCE in one run. A seed is "
            f"a per-run CONSTANT, so the second read was served the first read's byte — and the "
            f"machine changes these on its own (the shifter's video counter advances every few "
            f"scanlines; each read of the ACIA's data port pops the next byte off the keyboard "
            f"controller), so the case would be verified against a value the address cannot have "
            f"held twice. A volatile byte cannot be served twice from one declaration: end the "
            f"case before the second read, or split it into two runs each declaring what the "
            f"address held then (TRAP_MODEL.md, Phase 7). os.h's os_hw_volatile_slots() names "
            f"which slots these are.")
    if o_regs["hw_unseeded"]:
        undeclared = o_regs["hw_unseeded"]
        raise AssertionError(
            f"function @ {entry:#x}: the oracle READ the modeled hardware byte(s) "
            f"{', '.join(f'{addr:#x}' for addr in undeclared)}, which this case does not declare — "
            f"so both sides were served a fabricated 0 and would agree on whatever branch it "
            f"chooses. That agreement is the false green this model exists to close (the $ffff820a "
            f"music-tempo branch BuggyBoy shipped, invisible to its whole differential). Declare "
            f"the byte the machine really holds, as the input it is: "
            f"hw_seed={{{', '.join(f'{addr:#x}: <byte>' for addr in undeclared)}}} "
            f"(TRAP_MODEL.md, Phase 7).")


def _vet_hw_state(entry, o_regs, waived=frozenset()):
    """Compare the seeded hardware model's ordered READ stream — and its declared bytes — against
    the candidate's (``src/hw.c``).

    Nothing here is in the image, so nothing else could catch a divergence. A reconstruction that
    read the WRONG modeled address, read one it should not have, or skipped a read the original
    makes, writes exactly the same bytes as a correct one whenever the branch happens to land the
    same way — and the byte diff sees nothing either way. The ordered stream is the only witness.

    The FILE is a cross-check of the two implementations rather than extra coverage: under equal
    seeds both sides hold the same declared bytes by construction, so what it can catch is the two
    models drifting — a slot numbering changed on one side, the capture profile leaking into a
    differential. It is compared with the known-mask, since "declared 0" and "never declared" are
    different machines.

    ``waived`` is the set of addresses the case's ``hw_waiver`` excused, dropped from BOTH sides
    before the compare (``differential``'s docstring says why that door exists at all).

    Optional ABI (``_has_hw_ledger``) with the oracle's own read stream as the witness, exactly as
    for the PSG ledger: a candidate without it is served only while the oracle reads no modeled
    address at all.
    """
    o_hw = ([event for event in o_regs["hw_events"] if event[0] not in waived] if waived
            else o_regs["hw_events"])
    if not _has_hw_ledger:
        if o_hw:
            raise AssertionError(
                f"the oracle read {len(o_hw)} modeled hardware byte(s) but {_CFG.name}'s candidate "
                f"exports no {'/'.join(_missing_hw_ledger)} — neither the read stream nor the "
                f"declared bytes can be compared, so a reconstruction reading the wrong one, or "
                f"none, would pass unnoticed. That is tools/recreate_kit/src/hw.c's ABI: build the "
                f"candidate through kit.mk, whose SRC sweeps $(KIT)/src/*.c")
        return

    count = _lib.g_hw_log_count()
    slots, vals = _lib.g_hw_log_slots(), _lib.g_hw_log_vals()
    c_hw = [(emu.HW_ADDRS[slots[i]], vals[i]) for i in range(count)]
    _vet_ledger_below_cap("seeded-hardware read", len(o_regs["hw_events"]), count, OS_HW_LOG_MAX,
                          "OS_HW_LOG_MAX")
    if waived:
        _vet_waiver_is_still_needed(entry, waived, {event[0] for event in c_hw})
        c_hw = [event for event in c_hw if event[0] not in waived]
    _vet_read_stream(entry, "modeled hardware", o_hw, c_hw, _hw_event_text,
                     "`0xfffa01->0xb0` read 0xb0 from 0xfffa01")

    _vet_declared_state_matches(
        entry, "the declared hardware bytes", o_regs["hw_file"], o_regs["hw_known"],
        _candidate_bytes(_lib.g_hw_file, len(o_regs["hw_file"])), _lib.g_hw_file_known(),
        "The two sides were handed the same hw_seed, so this is the two model implementations "
        "disagreeing, not the reconstruction")


def _io_seed_text(io_seed):
    """A case's ``io_seed`` as a reader would type it, or a prescription when there is none.

    ``_hw_seed_text``'s shape and its reason: Python renders a dict of addresses in decimal, which is
    unreadable for a register map, and "io_seed=None declares what the machine held on entry" would
    put a contradiction in a message whose whole point is the remedy.
    """
    if not io_seed:
        return "no io_seed was given, and a declaration is what says"
    body = ", ".join(f"{addr:#x}: {_io_declaration_text(value)}"
                     for addr, value in sorted(io_seed.items()))
    return f"io_seed={{{body}}} says"


def _io_declaration_text(value):
    """One declaration as a reader would type it — its mark (WRITE-THROUGH, NOT REACHED), SEQUENCE and all.

    The refusals below quote the case's own declaration back at it, so what the address was declared
    AS is the difference between a case that has the remedy already and one that needs it. A LIST is
    rendered as the list (`[0x80, 0x00]`): formatting it as one byte is a `TypeError` inside the
    refusal, which turns the diagnosis a reader needs into a traceback about `list.__format__`.
    """
    declaration = emu.io_seed_byte(value)
    if emu.is_sequence(declaration):
        return f"[{', '.join(f'{byte:#04x}' for byte in declaration)}]"
    mark = emu.io_seed_mark(value)
    return f"{mark}({declaration:#04x})" if mark else f"{declaration:#04x}"


def _vet_io_reads_are_declared(entry, io_seed, o_regs):
    """Refuse a differential that READ a declared I/O byte this run had already STORED to.

    Phase 15's one refusal, and it is Phase 7's staleness rule at an address-keyed model
    (``_vet_hw_reads_are_declared``'s first arm states the argument): the declaration describes the
    byte the machine held ON ENTRY, the model drops hardware writes, and an instruction of this very
    run has replaced it — so the byte served contradicts the program, and no bigger declaration can
    fix it. The remedy is the case's shape: run up to the write, or enter past it with the
    declaration describing what the write left.

    THE REMEDY IT PRESCRIBES DEPENDS ON WHAT THE ADDRESS WAS DECLARED AS, and the two are not
    interchangeable: a CONSTANT can be marked `write_through` where the register really latches, and
    a SEQUENCE cannot be marked at all — a list and a mark are two contradictory claims about what
    the read after a store answers, refused at the door (``emu.io_seed_entries``, Phase 16). So a
    stale sequenced address has only the case-shape remedy, and prescribing the mark for it would
    send the reader to write a declaration the encoder rejects.

    ...UNLESS THE CASE MARKED THE ADDRESS `write_through`, in which case there is no staleness to
    refuse: the declaration says the register latches a store and reads it back, the oracle serves
    what the run itself wrote, and the candidate's ``src/hw.c`` does the same — so the read is an
    ordinary compared entry. That is the remedy this message would otherwise have to prescribe, and
    it is right only where the register really latches (TRAP_MODEL.md, Phase 15).

    ...OR MARKED IT `store_not_reached`, the absent device's claim: the store never reached the
    register, so the declared byte is what the read answers and nothing is stale (the oracle marks
    nothing) — again an ordinary compared entry, on both shores, and again right only where the store
    really does not reach (TRAP_MODEL.md, Phase 15, "The not-reached arm").

    The OTHER half of this model's refusal — an I/O byte nothing declared — is
    ``_vet_rom_io_reads_are_modelled``'s, unchanged, because it is ROM mode's rule and predates this
    model. This one holds of ANY project: it can only fire on a byte the case itself declared, so a
    project that declares none is untouched by it.
    """
    if not o_regs.get("io_stale_reads"):
        return
    first = o_regs["io_stale_first"]
    if emu.is_sequence(emu.io_seed_byte(io_seed.get(first) if io_seed else None)):
        # A list cannot be marked, so the mark is not on offer here — and LENGTHENING it is not
        # either: the refusal is about the store, not about how many reads the case described.
        remedy = (f"NO declaration can fix it: {first:#x} is declared as a SEQUENCE, and a list and "
                  f"a mark (`write_through`, `store_not_reached`) are two contradictory claims about what the read after a "
                  f"store answers, refused at the door. Nor does a longer list answer it — this is "
                  f"about the store, not about how many reads were described. The remedy is the "
                  f"case's shape — run it up to the write, or enter past it with the list "
                  f"describing the reads the write left (TRAP_MODEL.md, Phases 15 and 16).")
    else:
        remedy = (f"A BIGGER declaration cannot fix it, but a different one can where the register "
                  f"really latches what is stored: mark it "
                  f"`io_seed={{{first:#x}: write_through(<byte>)}}` and the store replaces what the "
                  f"read is served, on both shores — or, where the store never reaches it (an absent "
                  f"device), `store_not_reached(<byte>)` and the read answers the declared byte. "
                  f"Otherwise the remedy is the case's shape — run "
                  f"it up to the write, or enter past it with the declaration describing what the "
                  f"write left (TRAP_MODEL.md, Phase 15).")
    raise AssertionError(
        f"{label(entry)} @ {entry:#x}: the oracle made {o_regs['io_stale_reads']} read(s) of a "
        f"DECLARED I/O byte this run had already STORED to, the first at {first:#x}. "
        f"{_io_seed_text(io_seed)} what the machine held on ENTRY, and an instruction of this run "
        f"has replaced it — the model drops hardware writes, so the read was served the entry byte "
        f"and contradicts the program. {remedy}")


def _vet_io_sequences_are_servable(entry, io_seed, o_regs):
    """Refuse a differential whose ORACLE read PAST THE END of a declared SEQUENCE (Phase 16).

    A sequence is the case's claim about what successive reads of one address yielded, and its
    LENGTH is part of that claim: it says how many reads the case is describing. The read after the
    last one is a read the case said nothing about, so there is no honest byte to serve — a sticky
    last byte and a 0 are both fabrications with the case's own declaration standing behind them,
    which is worse than the bare fabricated 0 this family of models exists to close.

    So it is refused, and the message names the ADDRESS and the READ INDEX rather than only the
    address: "declare more bytes" is the remedy exactly when the case under-counted the reads, and
    "this routine reads it more times than you thought" is what the index says. The candidate's own
    side of the same read charges ``os_refused()``, which ``_vet_no_os_refusal`` throws the case
    away on unconditionally — so the refusal is closed on BOTH shores.

    IT RUNS AFTER THE STALENESS REFUSAL, deliberately and for that refusal's own ordering reason: a
    run that STORED to a sequenced address and then read it off the end trips both, and "declare
    more bytes" would send the reader to lengthen a list and meet the un-seedable refusal on the
    next run. Staleness is the strictly narrower answer, so it is diagnosed first.
    """
    if not o_regs.get("io_seq_spent"):
        return
    addr, index = o_regs["io_seq_spent_addr"], o_regs["io_seq_spent_index"]
    # A sequence is never `write_through` (the two claims are refused together at the door), so the
    # declaration is the list itself — and the tally can only have fired on an address this case
    # declared one for, which is what makes the length part of the message a fact.
    described = f"declares {len(io_seed[addr])} byte(s) for it"
    raise AssertionError(
        f"{label(entry)} @ {entry:#x}: the oracle made {o_regs['io_seq_spent']} read(s) past the "
        f"END of a declared I/O SEQUENCE, the first of them read {index} of {addr:#x}, which this "
        f"case {described}. A sequence says what successive reads of an address yielded AND how "
        f"many reads it describes, so there is no honest byte for the next one — serving the last "
        f"one again, or a 0, would be a fabrication the case's own source appears to authorise. "
        f"Either the routine reads {addr:#x} more times than the case expected, or the list is "
        f"short: `io_seed={{{addr:#x}: [<byte>, …]}}` with one byte per read "
        f"(TRAP_MODEL.md, Phase 16).")


def _vet_io_state(entry, o_regs):
    """Compare the DECLARED I/O MAP's ordered SERVED-read stream against the candidate's.

    Nothing here is in the image, so nothing else could catch a divergence — and the sharpest case
    is a read whose RESULT the routine discards, which is most of what clearing a status flag by
    reading it amounts to: such a read leaves no register and no byte behind, so the stream is its
    only witness. A reconstruction that skipped one, added one, read the wrong address or read a
    word where the original read a byte is separable from a correct one by nothing else.

    The MAP'S SIZE is compared too, as a cross-check of the two implementations rather than extra
    coverage: both sides install the case's declaration through the same ``os_io_install_seed``, so
    a disagreement about how many entries it accepted is the two shores' rules drifting apart. The
    bytes themselves need no comparison of their own — every one a run actually used shows up in the
    stream above, with its value.

    Optional ABI (``_has_hw_ledger``, which this model shares with the named set) with the oracle's
    own stream as the witness, exactly as ``_vet_hw_state``: a candidate without it is served only
    while the oracle serves no declared read at all.
    """
    o_io = o_regs["io_events"]
    if not _has_hw_ledger:
        if o_io:
            raise AssertionError(
                f"the oracle served {len(o_io)} declared I/O read(s) but {_CFG.name}'s candidate "
                f"exports no {'/'.join(_missing_hw_ledger)} — the read stream cannot be compared, "
                f"so a reconstruction reading the wrong address, or none, would pass unnoticed. "
                f"That is tools/recreate_kit/src/hw.c's ABI: build the candidate through kit.mk, "
                f"whose SRC sweeps $(KIT)/src/*.c")
        return

    count = _lib.g_io_log_count()
    addrs, widths, vals = _lib.g_io_log_addrs(), _lib.g_io_log_widths(), _lib.g_io_log_vals()
    c_io = [(addrs[i], widths[i], vals[i]) for i in range(count)]
    _vet_ledger_below_cap("declared I/O read", len(o_io), count, OS_IO_LOG_MAX, "OS_IO_LOG_MAX")
    _vet_read_stream(entry, "declared I/O", o_io, c_io, _io_event_text,
                     "`0xff8260.b->0x02` read the byte 0x02 from 0xff8260")

    if _lib.g_io_seed_count() != o_regs["io_declared"]:
        raise AssertionError(
            f"function @ {entry:#x}: the oracle installed {o_regs['io_declared']} of this case's "
            f"declared I/O bytes and the candidate {_lib.g_io_seed_count()}. Both go through "
            f"os.h's os_io_install_seed, so this is the two model implementations disagreeing about "
            f"which addresses are declarable, not the reconstruction")
    # ...and the SEQUENCE table's size, for the same reason a third time (Phase 16). The bytes
    # themselves need no comparison of their own: every one a run actually used shows up in one of
    # the two read streams above, with its value and in its order.
    if _lib.g_io_seq_count() != o_regs.get("io_seq_declared", 0):
        raise AssertionError(
            f"function @ {entry:#x}: the oracle installed {o_regs.get('io_seq_declared', 0)} of "
            f"this case's declared I/O SEQUENCES and the candidate {_lib.g_io_seq_count()}. Both go "
            f"through os.h's os_io_seq_install, so this is the two model implementations "
            f"disagreeing about which addresses may carry a list, not the reconstruction")


# ---- the off-image hardware waiver (see differential's ``hw_waiver``) ----
# Every address a case opted out of, as (entry, address, reason), each recorded ONCE. A module-level
# list rather than a bare counter so that a run can be asked WHICH cases are not comparing their
# hardware traffic and WHY — the flag's whole cost is that it removes a comparison, and a removal
# nobody can enumerate is indistinguishable from a comparison that was never written.
#
# UNIQUE rather than one entry per application, for two reasons: a fuzz battery drives the same
# waived entry thousands of times, so a log would grow without bound in a worker that never restarts;
# and the question this answers is "which addresses does this suite stop looking at", which a repeat
# does not change. `_HW_WAIVERS_SEEN` is the membership half, kept beside it so the ORDER of first
# appearance survives (a set alone would not reproduce between runs).
HW_WAIVERS = []
_HW_WAIVERS_SEEN = set()


def _vet_hw_waiver(entry, hw_waiver):
    """Validate a case's ``hw_waiver``, record it in ``HW_WAIVERS``, and return the addresses it
    covers as a frozenset.

    The reason is REQUIRED and must be a non-empty string. A waiver whose reason is blank is the
    shape this parameter exists to prevent: an opt-out nobody has to justify becomes the default way
    past a red, and the ledger it disables is then only enforced where it happens to be easy.
    """
    if not hw_waiver:
        return frozenset()
    if not isinstance(hw_waiver, dict):
        raise TypeError(
            f"function @ {entry:#x}: hw_waiver must be {{address: reason}} — one entry per hardware "
            f"address this case does not compare, each with the reason it does not")
    for addr, reason in hw_waiver.items():
        # THE KEY IS CHECKED FIRST, and it is checked at all because a mistyped one is SILENT: the
        # ledgers hold integer addresses, so a string key matches nothing, waives nothing, and the
        # case reds naming the very address the author believes is excused.
        if not isinstance(addr, int) or isinstance(addr, bool) or addr < 0:
            raise AssertionError(
                f"function @ {entry:#x}: hw_waiver key {addr!r} is not an address. The ledgers hold "
                f"integers, so a key of any other type waives nothing and the case reds naming the "
                f"address it was supposed to excuse")
        if not isinstance(reason, str) or not reason.strip():
            raise AssertionError(
                f"function @ {entry:#x}: hw_waiver[{addr:#x}] has no reason. Waiving a hardware "
                f"address removes the only surface that can see the traffic there, so the case has "
                f"to say why — e.g. 'the candidate models this routine as a no-op (src/os.c)'")
        waiver = (entry, addr, reason)
        if waiver not in _HW_WAIVERS_SEEN:
            _HW_WAIVERS_SEEN.add(waiver)
            HW_WAIVERS.append(waiver)
    return frozenset(hw_waiver)


def _vet_waiver_is_still_needed(entry, waived, candidate_addresses):
    """Refuse a case whose CANDIDATE reaches an address its waiver excused.

    A waiver's premise is that the reconstruction does not model the hardware at that address. The
    day somebody gives it a body, the premise is false — and without this the waiver would go on
    dropping BOTH sides' entries, the case would stay green, and the newly written stores would be
    invisible again with a STATUS row claiming they were pinned. So the waiver retires itself: it is
    only ever a statement about a candidate that makes no access there.

    Keyed on the CANDIDATE's accesses and not the oracle's, deliberately. A waived address the
    oracle never touches is merely unused — a project waiver lists every address its stubs cover and
    a given case reaches a subset — and refusing that would make the list impossible to write.
    """
    reached = sorted(addr for addr in candidate_addresses if addr in waived)
    if not reached:
        return
    raise AssertionError(
        f"function @ {entry:#x}: this case waives "
        f"{', '.join(f'{addr:#x}' for addr in reached)}, but the candidate ACCESSED "
        f"{'that address' if len(reached) == 1 else 'those addresses'} — the waiver's premise (that "
        f"the reconstruction models the hardware there as a no-op) is no longer true, and leaving it "
        f"in would hide the accesses it now makes on both sides. Drop them from the waiver")


def _hw_write_event_text(events):
    """One write ledger's entries as readable text: ``0xff8240.w=0x0000``."""
    suffix = {1: "b", 2: "w", 4: "l"}
    return [f"{addr:#x}.{suffix.get(width, f'?{width}')}={value:#0{2 * width + 2}x}"
            for addr, width, value in events]


def _vet_hw_write_state(entry, o_regs, waived):
    """Compare the ordered off-image WRITE stream against the candidate's (``src/hw.c``).

    Nothing here is in the image — the oracle's memory callbacks DROP a store above it — so nothing
    else could catch a divergence. A reconstruction that made no hardware store at all is
    byte-for-byte identical to one that made every store the original makes; the ordered stream is
    the only witness, and it is compared for EVERY case rather than opted into, because the failure
    it closes is a candidate that does nothing, and the cases that need it are exactly the ones
    nobody thought to mark.

    ``waived`` is the set of addresses ``hw_waiver`` excused, dropped from BOTH sides before the
    compare, so a waiver hides one address's traffic and not the rest of the run's.

    Optional ABI (``_has_hw_ledger``) with the oracle's own store stream as the witness, exactly as
    for the read ledger: a candidate without it is served only while the oracle stores nowhere.
    """
    o_writes = ([event for event in o_regs["hw_writes"] if event[0] not in waived] if waived
                else o_regs["hw_writes"])
    if not _has_hw_ledger:
        if o_writes:
            raise AssertionError(
                f"the oracle made {len(o_writes)} off-image hardware store(s) but {_CFG.name}'s "
                f"candidate exports no {'/'.join(_missing_hw_ledger)} — the store stream cannot be "
                f"compared, so a reconstruction making none of them would pass unnoticed. That is "
                f"tools/recreate_kit/src/hw.c's ABI: build the candidate through kit.mk, whose SRC "
                f"sweeps $(KIT)/src/*.c")
        return

    count = _lib.g_hw_write_count()
    _vet_ledger_below_cap("hardware write", len(o_regs["hw_writes"]), count, OS_HW_WRITE_LOG_MAX,
                          "OS_HW_WRITE_LOG_MAX")
    # Pulled out of ctypes ONCE, already filtered: the cap check above reads the count rather than
    # the list, so there is nothing to build before it.
    addrs, widths, vals = (_lib.g_hw_write_addrs(), _lib.g_hw_write_widths(), _lib.g_hw_write_vals())
    c_writes = [(addrs[i], widths[i], vals[i]) for i in range(count)]
    if waived:
        _vet_waiver_is_still_needed(entry, waived, {event[0] for event in c_writes})
        c_writes = [event for event in c_writes if event[0] not in waived]
    if o_writes == c_writes:
        return
    raise AssertionError(
        f"function @ {entry:#x}: hardware write stream mismatch — "
        f"oracle={_hw_write_event_text(o_writes)} cand={_hw_write_event_text(c_writes)} "
        f"(`0xff8240.w=0x0000` stored the word 0 to 0xff8240). These addresses are outside the "
        f"image, so this divergence is invisible to the byte diff; the candidate makes such a store "
        f"through hw_write8/16/32 (tools/recreate_kit/include/hw.h)")


def _vet_poison_is_attributable(entry, scheduled, o_writes, o_drops):
    """Refuse an attribution pass whose canary a SCHEDULED STORE would overwrite.

    The pass poisons every oracle-written byte and re-runs both cores, so a byte the candidate
    failed to write stays canary. The agent's store is applied from the same list on both sides and
    lands BEFORE the function's own store, so a byte that is both scheduled and written comes out
    correct on both sides whether or not the reconstruction wrote it — the pass then reports an
    attribution nobody made, which is worse than not running it.

    Wonder Boy's two waits are exactly this shape (`clr.b $879.l` over the byte the schedule
    releases) and pass ``poison=False`` with seeded destinations instead; this is what stops the
    next such case doing it by accident.
    """
    if not scheduled:
        return
    fields = emu.SCHED_FIELDS
    stored = {scheduled[i + emu.OS_SCHED_F_ADDR] + byte
              for i in range(0, len(scheduled), fields)
              for byte in range(scheduled[i + emu.OS_SCHED_F_WIDTH])}
    # A dropped byte is never poisoned (`_attribution_check`), so a schedule storing one clashes with no canary.
    clash = sorted(address for address in stored & set(o_writes) if not drops.within(address, o_drops))
    assert not clash, (
        f"{label(entry)} @ {entry:#x}: the attribution pass would poison "
        f"{', '.join(f'{addr:#x}' for addr in clash)}, which this run's schedule also stores — the "
        f"agent overwrites the canary on both sides, so the pass would pass whatever the candidate "
        f"wrote. Use poison=False and seed those destinations away from what the routine leaves.")


def _attribution_check(img, entry, regs, glue, o_final, o_writes, excluded,
                       stop_pc, max_insns, psg_seed, hw_seed, io_seed, schedule, wait_sites,
                       waived, dropped, o_drops):
    """Guard against a *coincidental* pass: the candidate may match the oracle's final image while
    never actually writing some byte the oracle wrote — because that byte already held the oracle's
    value (an output landing in a zeroed/base region). Re-run both cores on a copy of the input in
    which every oracle-written byte is poisoned with a canary (its normal final value, inverted). A
    byte the candidate fails to write now stays canary instead of matching, so the omission shows.
    Only meaningful once the normal pass is clean; opt-in (poison=True) since poisoning an output
    that also steers control flow could perturb a complex function's run.

    A VETTED DROP (``differential``'s ``dropped``) is neither poisoned nor compared: the candidate
    never writes it by design, so a canary there could only stay a canary. The compare leaves out the
    plain run's drops (``o_drops``, in ``excluded``) and, beside them, the part of each WINDOW this
    poisoned run stores — poisoning can steer the oracle to store a different part of a window than
    the plain run did. A fixed span is not vetted again here (``drops.rerun_window_spans``)."""
    poisoned = bytearray(img)
    for a in o_writes:
        # only the diffed region matters (stack canaries are moot), and never a byte the case drops
        if in_diff(a) and not drops.within(a, o_drops):
            poisoned[a] = o_final[a] ^ 0xff
    po_final, po_writes, po_regs = emu.run(poisoned, entry, regs, stop_pc=stop_pc, max_insns=max_insns,
                                           psg_seed=psg_seed, hw_seed=hw_seed, io_seed=io_seed,
                                           schedule=schedule, wait_sites=wait_sites)
    # Poisoning can steer the ORACLE into a modeled hardware read the plain run never made, and one
    # the case does not declare would be served a fabricated 0 on this pass too.
    _vet_hw_reads_are_declared(entry, hw_seed, po_regs)
    # ...and into a STORE to a declared I/O byte it later reads back, which is this model's own
    # not-seedable refusal (Phase 15) and is likewise the poisoned run's to raise.
    _vet_io_reads_are_declared(entry, io_seed, po_regs)
    _vet_io_sequences_are_servable(entry, io_seed, po_regs)
    _vet_rom_io_reads_are_modelled(entry, po_regs)
    buf = candidate_image(poisoned)
    # This is a SECOND candidate run, so it needs the same per-run bookkeeping the first one got:
    # poisoning inverts oracle-written bytes, which can steer the candidate down a path the plain
    # run never took — including into a refused os_* call, into PSG traffic, into a console byte, or
    # into an allocation. `arm_candidate` and nothing hand-written, for the reason that function is
    # public: the block it opened with had drifted from it, so the event ledger and the Malloc arena
    # were never rewound for this pass and a run that printed on the poisoned image compared its
    # output against the FIRST pass's ledger.
    arm_candidate(psg_seed, hw_seed, io_seed, po_regs["sched"], po_regs["sched_sites"])
    glue(_lib, buf)
    _vet_no_os_refusal(entry)
    # ...and the same off-image OS event comparison, against the POISONED run's own oracle stream.
    _vet_os_event_state(entry, po_regs)
    _vet_heap_pointers_agree(entry, po_regs)
    # ...and the same off-image PSG comparison the plain pass got, against the POISONED run's own
    # oracle surfaces. Poisoning can steer either core into different register traffic, and that
    # traffic is invisible to the byte compare below — which is the whole reason this pass exists.
    _vet_psg_state(entry, po_regs)
    _vet_hw_state(entry, po_regs, waived)
    _vet_hw_write_state(entry, po_regs, waived)
    _vet_io_state(entry, po_regs)
    _vet_schedule_ran_the_same_wait(entry, po_regs)
    po_window_drops = drops.rerun_window_spans(f"{label(entry)} @ {entry:#x} (poisoned run)", dropped, po_writes,
                                               po_regs["writes_truncated"])

    def excluded_either_run(a):
        return excluded(a) or drops.within(a, po_window_drops)
    pc_final = image_in_place(buf)
    # Same fast path as the plain compare in differential(), memoryview slices and all: the
    # byte-by-byte walk below is ~200x the cost of one bytes() compare over the same span, and it is
    # only ever needed to LOCATE a difference. Measured on Zynaps' suite, where every attribution
    # pass is clean: 49 ms per call against 0.24 ms over its 1 MiB prefix, ~15% of the whole run.
    bad = differing_addresses(memoryview(po_final), pc_final, diff_spans(), excluded_either_run)
    first = (bad[0], po_final[bad[0]], pc_final[bad[0]]) if bad else None
    pc_final.release()                  # every read of the candidate's image is made: see `image_in_place`
    if bad:
        a, oracle_s, candidate_s = first
        raise AssertionError(
            f"attribution (poison) check: candidate diverges on a poisoned-output image at "
            f"{label(a)} @ 0x{a:x} (oracle={oracle_s:#04x} cand={candidate_s:#04x}, {len(bad)} "
            f"bytes) — it likely never wrote a byte the oracle wrote, passing the plain diff by "
            f"coincidence")


def differential(entry, regs, glue, stop_pc=0, exclude=None, max_insns=200_000, poison=False,
                 psg_seed=None, hw_seed=None, io_seed=None, schedule=None, wait_sites=None,
                 hw_waiver=None, dropped=drops.NOTHING_DROPPED):
    """Run oracle + candidate on the same image. Return (diffs, info).

    ``diffs`` is the list of (addr, oracle, cand) byte differences (stack-guard excluded).
    ``info`` carries {"writes", "regs", "ret"}: the oracle write-set, the oracle's registers at
    return (``emu.REPORTED_REGS`` — d0..d7 and a0..a6 — plus its ledger entries), and whatever the
    candidate glue returned (its D0, or None for void glues).
    ``regs`` are the oracle's input registers; ``glue(lib, buf)`` runs the candidate on a
    mutable ctypes copy of the same image with the matching arguments.

    ``stop_pc`` diffs at a checkpoint PC instead of at rts (for a function that never returns;
    see emu.run). ``exclude`` is an optional list of (lo, hi) byte bands to drop from the diff
    in addition to the default stack guard — used when the function relocates its own stack
    outside [STACK_GUARD_LO, STACK_BAND_HI), the band ``diff_spans`` already drops (e.g. _start
    moves A7 to 0x1b044). The candidate is pure C and never writes a machine stack, so excluding
    the oracle's stack band is sound.
    ``dropped`` is for a DOCUMENTED divergence outside the stack: a ``drops.Dropped`` of fixed
    ``spans`` and per-run ``windows``, each ``(lo, hi, why)`` (the module says which is which). The
    plain run's drops are held to ``drops.vet_dropped`` — a reason, and every byte one the oracle's
    plain run stores — and then left out of the plain diff BEFORE the ``poison`` gate, so a case that
    drops a byte the candidate never writes still gets its attribution pass; ``_attribution_check``
    neither poisons nor compares it. Not ``exclude``, which ``_vet_exclude_bands`` keeps to stack bands.
    ``max_insns`` caps the oracle run (raise it for data-heavy functions like the unpacker).
    Raises before comparing anything if the candidate made an ``os_*`` call the TOS model refuses
    (``_vet_no_os_refusal``) — such a case tests nothing, however clean its bytes look — or if the
    oracle's audio-capture mode is armed (``_vet_audio_capture_off``), which would verify the
    candidate against reads ``shim.c`` fabricated.
    ``poison`` runs an extra attribution pass (``_attribution_check``): re-run both cores on an
    image whose oracle-written bytes are pre-poisoned, catching a candidate that matches by
    coincidence without actually writing a byte the oracle wrote. Opt-in (safe for leaf functions).
    It is REFUSED over a byte the run's own ``schedule`` also stores: the agent's store lands on both
    sides from the same list and overwrites the canary, so a candidate that never made the
    function's store would match anyway and the pass would report an attribution it did not make.
    Both sides' ordered OFF-IMAGE OS EVENT stream is compared too, always: console, AUX: and printer
    bytes, IKBD command bytes, the mouse/cursor-visibility calls and the process ENDING (GEMDOS
    ``Pterm``) touch no memory, so nothing else could tell a reconstruction that makes them from one
    that does not (``_vet_os_event_state``).
    How far each side's modeled Malloc ARENA grew is compared too, whenever EITHER side allocated
    (``_vet_heap_pointers_agree``): the bump pointer is off-image on both sides, so a reconstruction
    that asks for the wrong size — or never allocates at all — lands its next block where the
    oracle's never was.
    ``psg_seed`` is ``{register: value}``, the contents the case declares the YM2149 held on entry —
    an ordinary input, given identically to both sides, and what makes a read-modify-write of the
    chip runnable (``emu.run``; TRAP_MODEL.md, Phase 6). It is the DIRECT ``$ff8800``/``$ff8802``
    path's state, not the ``Giaccess`` file ``psg_regs()`` stages, and a case that confuses the two
    is refused (``_vet_psg_seed_reaches_the_path``). Both sides' register file and access ledger are
    compared afterwards, seed or none (``_vet_psg_state``).
    ``hw_seed`` is ``{address: value}`` over the modeled hardware set (``emu.HW_ADDRS``: the MFP
    GPIP byte, the shifter's sync byte and its two video-counter bytes), the same kind of declared
    input for a byte that steers a branch — or, for the counter pair, one a routine hashes into an
    arithmetic result (TRAP_MODEL.md, Phase 7). **A run whose oracle read one of them without a
    declaration is REFUSED here** — that refusal is a differential's, not ``emu.run``'s, and
    ``_vet_hw_reads_are_declared`` says why, along with the three other shapes it refuses (a stale
    read-back, a wide read, and a second read of a VOLATILE address, which one per-run constant
    cannot describe). Both sides' ordered read stream is compared afterwards, seed or none
    (``_vet_hw_state``).

    ``io_seed`` is ``{address: byte}`` (or ``emu.write_through(byte)`` / ``emu.store_not_reached(byte)``)
    over ANY byte of the I/O page the named models do not own
    (TRAP_MODEL.md, Phase 15) — ``{0xff8260: 0x02}`` for the shifter's resolution byte XBIOS
    ``Getrez`` reads. Both sides are handed the same map, a declared byte is served on every read of
    it, and the ordered SERVED-read stream is compared (``_vet_io_state``), which is the whole
    witness for a read whose result the routine discards. A read of a byte the run itself STORED to
    is refused (``_vet_io_reads_are_declared``); an UNDECLARED one is the silent 0 it has always
    been, counted, and refused in ROM mode by ``_vet_rom_io_reads_are_modelled``; and declaring an
    address one of the named models owns is a ``ValueError`` naming the other door.
    ``schedule`` is the list of stores an EXTERNAL AGENT makes while the run is in flight, for a
    routine that busy-waits on a byte its own instructions never write (``emu.schedule_entries``;
    TRAP_MODEL.md, Phase 8). The SAME list is installed on both sides, and the oracle's arrivals are
    compared against the candidate's ``sched_poll8`` calls afterwards
    (``_vet_schedule_ran_the_same_wait``) — without that the agent would make both sides' memory
    agree whatever the reconstruction's loop did.
    ``hw_waiver`` is ``{address: reason}``: the off-image hardware addresses this case does NOT
    compare, and why. Both hardware streams — the ordered READ stream and the ordered WRITE stream —
    drop their entries at those addresses, on BOTH sides, before they are compared; every other
    address in the run still is. The comparison is on by DEFAULT, and this is the only way off it,
    because the failure it closes is a candidate that models a hardware routine as a no-op: those
    are exactly the cases nobody would think to opt IN, and an opt-in ledger would be enforced only
    where somebody remembered it. The reason is required and every waiver is recorded in
    ``harness.HW_WAIVERS``, so a run can be asked which addresses it stopped looking at. It RETIRES
    ITSELF: a candidate that accesses a waived address fails the case, because the premise the
    waiver states has stopped being true.
    **It covers the two COMPARISONS and nothing else.** ``_vet_hw_reads_are_declared``'s four
    refusals — an undeclared read, a stale read-back, a wide read, a second read of a VOLATILE
    address — still fire at a waived address, and must: each of them says the ORACLE was served a
    byte the model invented, which corrupts that run whatever the candidate did, and excusing it
    would verify the reconstruction against a fabrication. A case that meets one declares a
    ``hw_seed`` or changes its shape; there is no waiver for it.
    ``wait_sites`` names every PC this run busy-waits at, and defaults to the trigger PCs the
    schedule carries — which is right whenever the run holds ONE wait. Both counts above are kept
    per site, so a run with two waits is compared wait by wait instead of as two totals that can
    cancel (os.h, "WAIT SITES"). A run whose second wait the schedule does not store on has to name
    it here: the candidate's poll at an undeclared site is refused rather than uncounted.
    """
    _vet_audio_capture_off(entry)
    _vet_fdc_disarmed(entry)
    waived = _vet_hw_waiver(entry, hw_waiver)
    _vet_schedule_is_runnable(entry, schedule, wait_sites)
    pokes = regs.pop("_pokes", None)
    img = make_image(pokes)
    o_final, o_writes, o_regs = emu.run(img, entry, regs, stop_pc=stop_pc, max_insns=max_insns,
                                        psg_seed=psg_seed, hw_seed=hw_seed, io_seed=io_seed,
                                        schedule=schedule, wait_sites=wait_sites)

    _vet_exclude_bands(exclude, o_regs["min_a7"])
    o_drops = drops.plain_run_spans(f"{label(entry)} @ {entry:#x}", dropped, o_writes, o_regs["writes_truncated"])
    _vet_write_ledger_below_cap(entry, o_regs)
    _vet_psg_seed_reaches_the_path(entry, psg_seed, pokes, o_regs)
    # Before the candidate runs at all: a case whose oracle was served a fabricated hardware byte
    # cannot be made honest by anything the candidate does, and the remedy names the seed to add.
    _vet_hw_reads_are_declared(entry, hw_seed, o_regs)
    _vet_io_reads_are_declared(entry, io_seed, o_regs)
    _vet_io_sequences_are_servable(entry, io_seed, o_regs)
    # ...and the same, for an I/O byte NO model served. It reads the ORACLE's report alone, so it
    # belongs here rather than after the candidate: a reconstruction of such a read calls `io_read8`
    # on an address it was never given and REFUSES, and `_vet_no_os_refusal` would then report the
    # tally's generic message — sending the reader hunting for a missing `Bconstat` gate instead of
    # to the register the case has to declare.
    _vet_rom_io_reads_are_modelled(entry, o_regs)

    buf = candidate_image(img)
    # A fresh Dosound ledger and refusal tally, the PSG entry state the oracle just ran on, the same
    # declared hardware bytes with both ledgers clear, and the same external-agent stores on the same
    # declared wait sites — see `arm_candidate`, which is also what the asm-twin suites call.
    arm_candidate(psg_seed, hw_seed, io_seed, o_regs["sched"], o_regs["sched_sites"])
    cand_ret = glue(_lib, buf)
    c_final = image_in_place(buf)

    # Before anything is compared: a candidate that made a refused os_* call has not been tested by
    # this case at all, however clean the bytes look. See _vet_no_os_refusal.
    _vet_no_os_refusal(entry)

    def excluded(a):
        return drops.within(a, exclude or ()) or drops.within(a, o_drops)

    # Diff everything but [STACK_GUARD_LO, STACK_BAND_HI): the oracle uses that band as a real
    # machine stack (return address, saved registers) that the C reconstruction has no analogue for.
    # For a .PRG project the band ends AT the image, so this is the prefix [0, STACK_GUARD_LO) it
    # has always been and the second span below is empty; in ROM mode the stack sits inside the
    # machine's RAM and the image goes on above it — the ROM, and the RAM between the stack and it
    # — so the comparison has to resume rather than stop.
    # Fast path — compare each span at C speed; only walk it byte-by-byte when it actually
    # differs (a failure, or an excluded band like _start's relocated stack). This keeps the
    # scan cheap as IMAGE_SIZE grows: a ROM project's second span is ~15.5 MB, and the slice is
    # taken through a memoryview because `o_final` is a bytearray whose plain slice COPIES it
    # (measured: 2.9 ms a span against 0.4 ms, on every case and twice more under `poison`).
    diffs = [(a, o_final[a], c_final[a])
             for a in differing_addresses(memoryview(o_final), c_final, diff_spans(), excluded)]
    c_final.release()                   # every read of the candidate's image is made: see `image_in_place`

    # Write-set completeness: dropping the stack band is only sound if the oracle used it purely as
    # stack. Every write inside it that the frame does not explain is program output the diff would
    # silently hide — so the guard covers the WHOLE dropped band, and the two cannot diverge because
    # both read the same emu constants (`diff_spans`).
    stray = sorted(_stray_stack_writes(o_writes, pokes))
    if stray:
        raise AssertionError(
            f"oracle wrote {len(stray)} byte(s) in the reserved stack band "
            f"(e.g. {label(stray[0])} @ 0x{stray[0]:x}) — real output masked by the guard cutoff")

    # Side-effect ledger: XBIOS Dosound(A0) writes the YM2149, not RAM, so a wrong/missing command
    # list is invisible to the image diff. Compare the oracle's ordered Dosound trap stream against
    # the candidate's g_dosound ledger — both list pointers are Ghidra image addresses — so an
    # off-image sound trigger with the wrong list fails here even though it touches no memory.
    # The ledger is optional ABI (see _has_dosound_ledger); a candidate without one is only served
    # while the oracle issues no Dosound at all, so the check is never silently lost.
    o_dosound = o_regs.get("dosound", [])
    if _has_dosound_ledger:
        n = _lib.g_dosound_log_count()
        c_args = _lib.g_dosound_log_args()
        c_dosound = [c_args[i] for i in range(n)]
        # Both ledgers stop logging SILENTLY at OS_DOSOUND_LOG_MAX, so two streams that diverge
        # only past the cap truncate to the same list and compare equal. Fail loudly instead.
        assert len(o_dosound) < OS_DOSOUND_LOG_MAX and len(c_dosound) < OS_DOSOUND_LOG_MAX, (
            f"Dosound ledger hit its cap ({OS_DOSOUND_LOG_MAX}): oracle={len(o_dosound)} "
            f"cand={len(c_dosound)} — the compare beyond it would be blind; shorten the run or "
            f"raise OS_DOSOUND_LOG_MAX in include/os.h (its mirror in harness.py is pinned to it)")
        if o_dosound != c_dosound:
            raise AssertionError(
                f"Dosound ledger mismatch: oracle={[hex(x) for x in o_dosound]} "
                f"cand={[hex(x) for x in c_dosound]} — off-image XBIOS Dosound(A0) diverged")
    elif o_dosound:
        raise AssertionError(
            f"the oracle issued {len(o_dosound)} XBIOS Dosound(A0) call(s) but {_CFG.name}'s "
            f"candidate exports no Dosound ledger ({'/'.join(_DOSOUND_LEDGER_ABI)}) — the command "
            f"lists cannot be compared, so a divergence here would pass unnoticed")

    _vet_os_event_state(entry, o_regs)
    _vet_heap_pointers_agree(entry, o_regs)
    _vet_psg_state(entry, o_regs)
    _vet_hw_state(entry, o_regs, waived)
    _vet_hw_write_state(entry, o_regs, waived)
    _vet_io_state(entry, o_regs)
    _vet_schedule_ran_the_same_wait(entry, o_regs)

    if poison and not diffs:
        _vet_poison_is_attributable(entry, o_regs["sched"], o_writes, o_drops)
        _attribution_check(img, entry, regs, glue, o_final, o_writes, excluded,
                           stop_pc, max_insns, psg_seed, hw_seed, io_seed, schedule, wait_sites,
                           waived, dropped, o_drops)

    return diffs, {"writes": o_writes, "regs": o_regs, "ret": cand_ret}


def report(diffs):
    return "\n".join(f"  {label(a)} (0x{a:x}): oracle={o:#04x} cand={c:#04x}" for a, o, c in diffs)

# ---- the names this module SERVES rather than stores -------------------------------------------
# These three are oracle/emu.py's — the per-project entries in the TOS memory map, the Malloc
# arena's base and the staged-file window's two addresses — and a copy taken here at import would go
# stale the moment anything moved one, which the kit's own test/test_heap_base.py and
# test/test_fs_window.py both do on purpose. Served live instead, so `harness.OS_FS_TABLE` and
# `emu.OS_FS_TABLE` cannot disagree.
#
# A PROJECT SHIM STILL HOLDS A SNAPSHOT, and that is unchanged: `test/harness.py` in each project is
# `from recreate_kit.harness import *`, which binds every exported name into the shim's own module
# once. No project moves one of these at run time, so the snapshot equals the live value there; a
# test that DOES move one reads `emu.*` (or this module directly) as the kit's own suite does.
_SERVED_BY_EMU = ("OS_HEAP_BASE", "OS_FS_TABLE", "OS_FS_STAGING")


def __getattr__(name):
    if name in _SERVED_BY_EMU:
        return getattr(emu, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# `from recreate_kit.harness import *` is how every project's test/harness.py re-exports this
# module. Without `__all__` a star-import copies the module's __dict__, which would skip the name
# above — so the list is DERIVED from that same dict (every public name, exactly what the star
# import already took) plus the served one, which getattr() then reaches. It must stay LAST in the
# file: a name defined below it would not be exported.
__all__ = sorted([name for name in globals() if not name.startswith("_")] + list(_SERVED_BY_EMU))
