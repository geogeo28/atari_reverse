"""Cross-language pin: the TOS model's memory map must agree between C and Python.

``tools/recreate_kit/include/os.h`` — compiled into both the oracle shim and every reconstruction's
OS wrappers — is the canonical declaration of the staged-file table layout, the modeled Malloc base
and the harness-poked input block. Its Python mirror is split across three files (``PY_MIRRORS``
below says which holds what and why). CLAUDE.md §5 requires one canonical definition with the other
pinned equal by a test; C and Python cannot import each other, so this parses both sources textually.

Drift here is not loud on its own: os_fopen would simply look at a table address the harness never
wrote and report "file not staged", or Malloc would hand out a block the harness thinks is free.
Both sources are parsed rather than imported because ``harness`` needs a bound project and a built
candidate ``.so``; this test must run in a bare checkout. ``os_map`` is the one Python mirror with no
such dependency, so the last case below can import it and check the *guarded* region against os.h
rather than only the constants' values.
"""
import re
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
OS_H = KIT / "include" / "os.h"
# The Python mirror is split across three files: harness.py holds the file-staging map it pokes into
# the image, oracle/emu.py holds the Malloc arena's default base (its per-run guards need it), and
# os_map.py holds what harness.py and emu.py BOTH ask about, so neither can own it — the
# harness-poked input block, and the staged-file window's default place (the arena's default ceiling
# as well as the table's default address).
# Each constant must be defined in exactly one of them (asserted below) so there is still one
# source; harness.py re-exports the other two files' names, and a re-export is not a definition.
PY_MIRRORS = (KIT / "harness.py", KIT / "oracle" / "emu.py", KIT / "os_map.py")

sys.path.insert(0, str(KIT.parent))                   # reverse/tools, so `recreate_kit` imports
from recreate_kit import os_map   # noqa: E402  (importable with nothing built, unlike harness/emu)

# Every constant that exists on both sides. os.h is the canonical definition.
PINNED = ("OS_IMAGE_SIZE",
          # the Malloc arena's DEFAULT base — the value both sides start at before
          # project.toml's optional `heap_base` installs anything. The live base is not a
          # constant on either side and so has nothing to pin here; test_heap_base.py is
          # where the two sides are checked to agree on it.
          "OS_HEAP_BASE_DEFAULT",
          # ...and what Physbase/Logbase return. Mirrored since harness._vet_os_memory_map checks
          # the Malloc arena's base against the band a game draws a frame into; its LENGTH has no C
          # counterpart to pin (the model never draws), so harness.py states that one alone.
          "OS_SCREEN_BASE",
          # the staged-file window's DEFAULT place and the distance from its table to its staging
          # area. The DEFAULTS, for OS_HEAP_BASE_DEFAULT's reason: the live addresses are variables
          # on both sides once project.toml's `fs_base` moves them, so there is no constant to pin —
          # test_fs_window.py is where the two sides are checked to agree on the moved value.
          "OS_FS_TABLE_DEFAULT", "OS_FS_STAGING_OFFSET", "OS_FS_ENTRY",
          "OS_FS_SLOTS", "OS_FS_NAME", "OS_FS_FIRST_HANDLE", "OS_DOSOUND_LOG_MAX",
          # the two off-image ledger caps: both sides truncate at the SAME entry, or two streams
          # that diverge past the cap would compare equal (harness.differential asserts below them)
          "OS_PSG_LOG_MAX",
          # ...and the seeded-hardware read ledger's (Phase 7), for the same reason. The modeled
          # ADDRESSES need no entry here: emu.py reads them from the .so (osh_hw_addr_table), so
          # there is no second copy in Python that could drift from os.h's table.
          "OS_HW_LOG_MAX",
          # ...and the hardware WRITE ledger's (Phase 10), which truncates on both sides identically
          # for the same reason: two write streams that diverge past the cap would compare equal.
          "OS_HW_WRITE_LOG_MAX",
          # ...and the DECLARED I/O MAP's served-read ledger cap (Phase 15), for the same reason a
          # third time. The map's SIZE (OS_IO_SEED_MAX) needs no entry: emu.py reads it from the .so
          # (osh_io_seed_max), so there is no second copy in Python that could drift from os.h.
          #
          # THE DECLARED SEQUENCE's two caps (Phase 16) — OS_IO_SEQ_MAX and OS_IO_SEQ_POOL_MAX — are
          # deliberately absent here, and named so that their absence reads as a decision. They
          # follow OS_IO_SEED_MAX rather than the ledger caps above: `emu.py` reads both from the
          # .so (`osh_io_seq_max` / `osh_io_seq_pool_max`), so there is no Python copy to pin
          # against — which is the stronger arrangement, since a resized table cannot leave the
          # encoder refusing at the old size. The C shore's own bound is one header both
          # implementations compile, so the two of them cannot drift either.
          "OS_IO_LOG_MAX",
          # ...and that map's WRITE-THROUGH flag, which emu.io_seed_entries encodes per declaration
          # and both C shores decode: a flag meaning one thing in Python and another in os.h would
          # have the oracle LATCH a store the candidate left alone, and the divergent read-back that
          # followed would read as a reconstruction bug rather than as the two shores disagreeing.
          "OS_IO_DECLARED_CONSTANT", "OS_IO_WRITE_THROUGH", "OS_IO_STORE_NOT_REACHED",
          # the YM2149's select/read-back port. Mirrored because a PROJECT's case names it — the
          # decoy a ROM case plants there to prove the ports are not served out of the image has to
          # be at the address the shim actually decodes.
          "OS_PSG_PORT_SELECT",
          # the first address the oracle DECODES rather than serving from the image. Mirrored because
          # loader.load_rom_image refuses a ROM window that reaches it — a window that covered the
          # I/O page would answer every unmodeled hardware read with a ROM byte, silently — and that
          # refusal is only as good as the two spellings agreeing.
          "OS_HW_IO_PAGE",
          # ...and the 68000's 24-bit address bus, which bounds that page from above: os.h refuses a
          # declaration spelt in an untranslated form (`os_io_is_page`) and emu.py's encoder refuses
          # the same key by name, so the two sides must agree on where the bus ends.
          "OS_BUS_ADDR_MASK",
          # ...and one past the YM2149's block, which the declared I/O map's encoder must REFUSE a
          # declaration inside (emu.io_seed_entries): Phase 6 models those bytes, with refusals of
          # its own that a byte served from that map would reach none of.
          "OS_PSG_BLOCK_END",
          # ...and the off-image OS event ledger's (Phase 13), for the same reason again, together
          # with its event kinds: the C tags each entry and the Python compares them, so a value
          # changed on one side alone would make every IKBD command compare as a console byte.
          "OS_EVENT_LOG_MAX", "OS_EVENT_NONE", "OS_EVENT_CONOUT", "OS_EVENT_IKBD",
          "OS_EVENT_GEM_MOUSE", "OS_EVENT_VDI_CURSOR", "OS_EVENT_AUXOUT", "OS_EVENT_PRNOUT",
          "OS_EVENT_PTERM", "OS_EVENT_SETSCREEN", "OS_EVENT_SETPALETTE", "OS_EVENT_SETCOLOR",
          "OS_EVENT_VSYNC",
          # ...and that ledger's WIDTH tags. The C records them and the Python compares them, so a
          # tag changed on one side alone (a byte count swapped for an opcode size code, say) would
          # make every word store compare as a byte, silently.
          "OS_HW_WRITE_WIDTH_8", "OS_HW_WRITE_WIDTH_16", "OS_HW_WRITE_WIDTH_32",
          # ...and that ledger's event kinds. The C tags each entry and the Python compares them, so
          # a value changed on one side alone would make every read compare as a write, silently.
          "OS_PSG_EVENT_WRITE", "OS_PSG_EVENT_READ",
          # the staged-file entry's field offsets: harness.stage_files writes each field by name,
          # so a field REORDERED in os.h drifts silently unless both sides are pinned too
          "OS_FS_OFF_STAGING", "OS_FS_OFF_SIZE", "OS_FS_OFF_CURSOR", "OS_FS_OFF_OPEN",
          "OS_FS_OFF_CAPACITY",
          # the harness-poked model state (TRAP_MODEL.md): both cores must read the same bytes
          "OS_CON_PENDING", "OS_CON_CHAR", "OS_RANDOM_VALUE", "OS_PSG_REGS", "OS_PSG_NREGS",
          "OS_PSG_WRITE", "OS_SUPER_TOKEN",
          # ...the rest of that block: the VDI's two input devices and its workstation state, which
          # harness.py's builders poke field by field exactly as stage_files writes an FS entry — so
          # a field REORDERED in os.h would drift silently unless both sides are pinned.
          "OS_MOUSE", "OS_MOUSE_OFF_X", "OS_MOUSE_OFF_Y", "OS_MOUSE_OFF_BUTTONS", "OS_MOUSE_BYTES",
          "OS_KEY_SHIFT", "OS_VDI_STATE", "OS_VDI_STATE_BYTES",
          "OS_VDI_OFF_HANDLE", "OS_VDI_OFF_FILL_COLOR", "OS_VDI_OFF_TEXT_COLOR",
          "OS_VDI_OFF_WRITE_MODE", "OS_VDI_OFF_TEXT_HEIGHT", "OS_VDI_OFF_FILL_INTERIOR",
          "OS_VDI_OFF_FILL_STYLE", "OS_VDI_OFF_CLIP_ON", "OS_VDI_OFF_CLIP_X1", "OS_VDI_OFF_CLIP_Y1",
          "OS_VDI_OFF_CLIP_X2", "OS_VDI_OFF_CLIP_Y2", "OS_VDI_OFF_SCREEN",
          # ...and the attribute values v_opnvwk installs, which harness.vdi_state() starts from: a
          # poked workstation must be the one an OPENED workstation would be, on both sides.
          "OS_VDI_HANDLE", "OS_VDI_DEFAULT_FILL_COLOR", "OS_VDI_DEFAULT_TEXT_COLOR",
          "OS_VDI_DEFAULT_WRITE_MODE", "OS_VDI_DEFAULT_TEXT_HEIGHT",
          "OS_VDI_DEFAULT_FILL_INTERIOR", "OS_VDI_DEFAULT_FILL_STYLE",
          # ...and the scheduled-write model's three trigger kinds (Phase 8). The sizes need no entry
          # — emu.py reads OS_SCHED_MAX/OS_SCHED_FIELDS from the .so — but these are an ENCODING the
          # cases are written against, and a value changed on one side alone would turn every
          # `pc` trigger into an `insn` one, which fires at an instruction index instead.
          "OS_SCHED_AT_PC", "OS_SCHED_AT_INSN", "OS_SCHED_AT_READ")


def _c_defines(source, names=None):
    """{name: value} for `#define <name> <int literal>` (an optional u/U suffix).

    With ``names``, only those are looked up. Without, EVERY ``OS_*`` integer define is returned —
    which is what lets the last case below notice a constant nobody remembered to classify.
    """
    if names is None:
        return {name: int(value, 0) for name, value in
                re.findall(r"^#define\s+(OS_\w+)\s+(0x[0-9a-fA-F]+|\d+)[uU]?\b", source, re.M)}
    found = {}
    for name in names:
        m = re.search(rf"^#define\s+{name}\s+(0x[0-9a-fA-F]+|\d+)[uU]?\b", source, re.M)
        if m:
            found[name] = int(m.group(1), 0)
    return found


def _py_constants(source, names):
    """{name: value} for module-level `<name> = <int literal>` assignments, for `names`."""
    found = {}
    for name in names:
        m = re.search(rf"^{name}\s*=\s*(0x[0-9a-fA-F]+|\d+)\b", source, re.M)
        if m:
            found[name] = int(m.group(1), 0)
    return found


def test_python_mirror_matches_os_h():
    c = _c_defines(OS_H.read_text(), PINNED)
    per_file = {path: _py_constants(path.read_text(), PINNED) for path in PY_MIRRORS}
    py, home = {}, {}
    for path, found in per_file.items():
        for name, value in found.items():
            assert name not in py, (
                f"{name} is defined in both {home[name].name} and {path.name} — the Python mirror "
                f"must have one source per constant, or the two copies can drift apart")
            py[name], home[name] = value, path

    assert set(c) == set(PINNED), f"os.h is missing/unparsable for: {sorted(set(PINNED) - set(c))}"
    assert set(py) == set(PINNED), (
        f"{'/'.join(p.name for p in PY_MIRRORS)} is missing/unparsable for: "
        f"{sorted(set(PINNED) - set(py))}")

    drift = {n: (c[n], py[n]) for n in PINNED if c[n] != py[n]}
    assert not drift, (
        "os.h and the Python mirror disagree on the TOS model's memory map:\n"
        + "\n".join(f"  {n}: os.h={cv:#x} {home[n].name}={pv:#x}"
                    for n, (cv, pv) in drift.items()))


def test_every_low_model_address_is_guarded_or_declared_unvetted():
    """Every low-memory region os.h fixes is either inside the guarded poked-input block, or on the
    short list of regions this workspace knows are unvetted.

    A region below LOW_REGION_END can land inside a program that loads at a low base — which
    projects/wonderboy does, at 0x3f8, because its game runs at the absolute address 0x400. The block
    at [OS_CON_PENDING, OS_POKE_BLOCK_END) is guarded from both sides (harness.make_image refuses a
    poke into it; emu.run refuses a run whose traps read it). The two below are not, and are recorded
    as such in TRAP_MODEL.md — so this case exists to make a THIRD one impossible to add quietly:
    a new `#define OS_JOYSTICK_STATE 0x630u` fails here until someone classifies it.

    The scan cannot tell an address from a size or a selector, so it takes every `OS_*` integer in
    [VECTOR_PAGE_END, LOW_REGION_END) — above the 68000 vector page, which no model region may sit
    in, and below the workspace's default load_base, above which no program is low. Most other
    constants in os.h are small sizes, offsets or selectors well under 0x400; the few LARGE ones that
    are not addresses at all are named in NOT_ADDRESSES, which is the classification this case
    demands rather than an escape from it — over-strict fails loudly, which is the right way round.
    """
    VECTOR_PAGE_END = 0x400         # below this is the 68000's exception vector table
    LOW_REGION_END = 0x10000        # the workspace's default load_base: above it, no program is low
    NOT_ADDRESSES = {
        # 4096 entries — the direct-PSG ledger's cap on both sides, not a place in the image. It is
        # this large because that ledger is also the audio-capture mode's data feed (a whole VBL
        # tick's register stream), which is what puts it in this range at all.
        "OS_PSG_LOG_MAX",
        # 4096 entries — the seeded-hardware read ledger's cap on both sides. Sized like the PSG's
        # because these addresses are POLLED (an FDC wait loop reads $fffa01 once per iteration), so
        # a modest cap would truncate an ordinary run. Not a place in the image either.
        "OS_HW_LOG_MAX",
        # 131,072 entries — the hardware WRITE ledger's cap on both sides, sized from the tos102us
        # disk Copy's 59,656 stores in one run (ruling R-KIT-1). That is above LOW_REGION_END, so the
        # scan no longer sees it. It stays listed so that a cap lowered back into range is already
        # classified. Not a place in the image either.
        "OS_HW_WRITE_LOG_MAX",
        # 4096 POLLS — the candidate's runaway guard on one busy-wait (src/sched.c's sched_wait8),
        # not a place in the image. It is a count of iterations, and it is this large so that only a
        # wait which was never going to end can reach it; the oracle's own instruction cap bites
        # first for anything a case realistically declares.
        "OS_SCHED_POLL_MAX",
        # 4096 entries — the off-image OS event ledger's cap on both sides. Sized like the PSG's
        # rather than like Dosound's because one Cconws of a screen of text is already hundreds of
        # entries. Not a place in the image either.
        "OS_EVENT_LOG_MAX",
        # 4096 entries — the DECLARED I/O MAP's served-read ledger cap on both sides (Phase 15).
        # Sized like the seeded-hardware ledger's for its reason — the addresses this model serves
        # are the ones an OS polls — and not a place in the image either.
        "OS_IO_LOG_MAX",
        # 4096 bytes — the DISTANCE from the staged-file table to the staging area above it, not a
        # place in the image. The window's own address is `fs_base` in a project.toml, and its
        # default is OS_FS_TABLE_DEFAULT, well clear of this range.
        "OS_FS_STAGING_OFFSET",
    }
    UNVETTED = {
        # 0x500, the KBDVBASE struct XBIOS Kbdvbase returns. Its only reader is that trap, which IS
        # tallied by osh_poked_input_calls — but the guard keyed on that tally asks about the poked
        # block, not about this address, so a layout covering 0x500 while clearing 0x600 is unseen.
        "OS_KBDVBASE",
        # 0x8000, what Physbase/Logbase return. Tallied by nothing at all: a program handed this and
        # drawing into it scribbles its own code identically on both sides.
        "OS_SCREEN_BASE",
    }
    low = {name: value for name, value in _c_defines(OS_H.read_text()).items()
           if VECTOR_PAGE_END <= value < LOW_REGION_END
           and name not in UNVETTED and name not in NOT_ADDRESSES}
    assert not (NOT_ADDRESSES & UNVETTED), (
        f"{sorted(NOT_ADDRESSES & UNVETTED)} is on both lists — a constant is either an address "
        f"this workspace knows is unvetted or not an address at all, and listing it twice lets a "
        f"real region hide in the wrong one")
    unclassified = {name: value for name, value in low.items()
                    if not os_map.OS_CON_PENDING <= value < os_map.OS_POKE_BLOCK_END}
    assert not unclassified, (
        f"os.h fixes {unclassified} below {LOW_REGION_END:#x}, outside the guarded block "
        f"[{os_map.OS_CON_PENDING:#x}, {os_map.OS_POKE_BLOCK_END:#x}) and off both lists. If it is "
        f"an ADDRESS: bring it inside the block, or add it to UNVETTED and to TRAP_MODEL.md's 'Two "
        f"regions this leaves unvetted'. If it is a large COUNT or SIZE that merely lands in this "
        f"range: add it to NOT_ADDRESSES, with the comment saying why it is not a place in the "
        f"image — filing a size under UNVETTED would register it as a low-memory region.")
    assert low, "no low model addresses parsed at all — the scan is looking at the wrong file"


def test_every_modeled_hardware_address_is_above_the_image():
    """The off-image models are reached only AFTER the image bounds check, so an image that grew
    over their addresses would silently swallow them.

    ``m68k_read_memory_8`` opens with ``if (a < g_size) return g_mem[a];`` and only then decodes the
    PSG ports and the Phase 7 hardware set. Raise ``OS_IMAGE_SIZE`` past ``$ff820a`` and every read
    of the shifter's sync byte becomes an ordinary RAM read: no ledger entry, no ``hw_unseeded``, no
    refusal, no comparison — both models evaporate and every differential goes green, which is
    exactly the silent false green they exist to close.

    Nothing else covers this: the low-address scan above deliberately stops at ``0x10000``, and no
    project has moved ``OS_IMAGE_SIZE`` yet, so the day one does the failure would be a suite that
    got *quieter*. One assertion over both models' addresses, since the exposure is identical.
    """
    c = _c_defines(OS_H.read_text())
    modeled = {name: value for name, value in c.items()
               if name in ("OS_PSG_PORT_SELECT", "OS_PSG_PORT_DATA",
                           "OS_HW_MFP_GPIP", "OS_HW_SHIFTER_SYNC",
                           "OS_HW_SHIFTER_VCOUNT_MID", "OS_HW_SHIFTER_VCOUNT_LOW",
                           "OS_HW_ACIA_STATUS")}
    assert len(modeled) == 7, f"os.h is missing/unparsable for one of the modeled addresses: {modeled}"
    swallowed = {name: value for name, value in modeled.items() if value < c["OS_IMAGE_SIZE"]}
    assert not swallowed, (
        f"OS_IMAGE_SIZE ({c['OS_IMAGE_SIZE']:#x}) covers {swallowed} — those addresses are decoded "
        f"only after shim.c's image bounds check, so an access to one would be served from the "
        f"image and neither model would ever see it")


def test_the_bus_mask_python_declares_is_the_one_the_oracle_folds_with():
    """`os_map.OS_BUS_ADDR_MASK` must equal `oracle/shim.c`'s `BUS_ADDR_MASK`.

    CLAUDE.md §5's rule at the boundary the PINNED sweep cannot reach: that sweep holds os.h's
    `OS_BUS_ADDR_MASK` and Python's equal, and this holds Python's and the ORACLE's — which is the
    third spelling, because folding an access onto the 68000's 24 address lines is what shim.c's
    memory callbacks do and a `#define` in a .c file is nobody's mirror. Each side needs the number
    for its own job: the oracle to fold, os.h to REFUSE a declaration spelt in a form no fold can
    produce, and Python to tell a case that declared `io_seed={0xffff8260: …}` that the machine
    decodes that access at `$ff8260`. A copy that drifted would either refuse a legal address or
    name the wrong register in the refusal.

    Parsed rather than imported, for this module's usual reason: it must run in a bare checkout with
    nothing built.
    """
    shim = (KIT / "oracle" / "shim.c").read_text()
    m = re.search(r"^#define\s+BUS_ADDR_MASK\s+(0x[0-9a-fA-F]+|\d+)[uUlL]*\s*$", shim, re.M)
    assert m, "shim.c no longer defines BUS_ADDR_MASK as a plain literal this pin can read"
    assert int(m.group(1), 0) == os_map.OS_BUS_ADDR_MASK, (
        f"shim.c folds an access with {int(m.group(1), 0):#x} while os_map declares "
        f"{os_map.OS_BUS_ADDR_MASK:#x} — emu's encoder would name the wrong canonical address")


def test_staged_file_table_fits_below_staging():
    """The table must hold OS_FS_SLOTS entries without running into the staging area above it.

    Asked of the DISTANCE between the two rather than of their addresses, because the window moves:
    project.toml's `fs_base` places the table and the staging area follows a fixed
    OS_FS_STAGING_OFFSET above it, so this is the one relation that has to hold wherever it lands.
    """
    c = _c_defines(OS_H.read_text(), PINNED)
    table_bytes = c["OS_FS_SLOTS"] * c["OS_FS_ENTRY"]
    assert table_bytes <= c["OS_FS_STAGING_OFFSET"], (
        f"the {c['OS_FS_SLOTS']}-entry staged-file table ({table_bytes} bytes) overruns the "
        f"{c['OS_FS_STAGING_OFFSET']:#x}-byte gap OS_FS_STAGING_OFFSET leaves ahead of the "
        f"staging area")
