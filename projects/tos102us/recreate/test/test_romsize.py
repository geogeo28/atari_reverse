"""THE ROM SIZE CENSUS, HELD (`make romsize`, `tools/romsize.py`; rulings R-SZ-1..10): the report the make target writes,
read back — its ROM side against the user's own ROM image, its main set against the linked ELF itself, its runs
against each other, its sources against the tree, and its -Os over-figure against THE RATCHET.

ONLY UNDER `make gates` (R-SZ-10, 2026-12-31): the census reads Ghidra's scan, local like the ROM image, which a
worktree or a fresh clone may not have — so `make test` neither builds the report nor runs the batteries that read it.
The gate builds it (`gates: $(ROMSIZE_REPORT)`) and sets GATE_ENV for its suite; under it a missing report, or a scan
that is not there, FAILS — never skips. The checks that need no report (the region table, the one spelling of the
report's path) run in every suite.

THE RATCHET. `RATCHET_OVER` is the -Os image's bytes over the budget as last recorded. The census REDS when the figure
GROWS past it: a change that adds bytes says so by raising the number in the same change (and the commit says why). It
reds too when the figure FALLS more than `RATCHET_SLACK` below it: a wave that saves bytes locks them in by lowering the
number to the new figure, so the next change cannot spend them unseen. Inside the slack the number need not move — the
day-to-day noise of a port, a fix, a pin. The image line is held, not the line with BIND's adapters (an estimate). The
diet waves (W1..W7, STATUS "ROM size") take it to zero and below.
"""
import functools
import json
import os
import re
import subprocess
from pathlib import Path

import pytest

from harness import project

import romsize

RECREATE = Path(__file__).resolve().parents[1]
COMPONENTS = RECREATE.parent / "COMPONENTS.md"
MAKEFILE = RECREATE / "Makefile"
REPORT_DIR = RECREATE / "build" / "romsize"
REPORT = REPORT_DIR / romsize.REPORT_JSON
EXTENTS = RECREATE.parent / "out" / "hw_scan.tsv"
GATE_ENV = "ROMSIZE_GATE"            # the Makefile's ROMSIZE_GATE, set by the gates recipe (test_makefile.py pins it)
GATED = pytest.mark.skipif(not os.environ.get(GATE_ENV), reason=f"R-SZ-10: the census runs under `make gates` only ({GATE_ENV}=1)")
# What the report counts: a change to any of these after the report was written makes it stale.
COUNTED = ("src", "include", "tools/romsize.py", "Makefile", "atari/target.mk", str(project.KIT / "kit.mk"),
           str(COMPONENTS), str(EXTENTS), str(RECREATE.parent / "names.txt"), "STATUS.md",
           *(str(path) for path in sorted(RECREATE.glob("test/test_*_rom_data.py"))))
# The sources the census compiles, globbed the way the Makefile's sets are: kit.mk's sweep (`src/*`, `src/*/*`) and the
# products one directory below it, less the launch's C TWIN (priced by nothing: the ROM ships launch.S), plus the glue.
SOURCE_GLOBS = ("src/*.c", "src/*/*.c", "src/*.S", "src/*/*.S", "src/*/*/*.c", "src/*/*/*.S")
TWIN_ONLY = ("src/boot/launch/launch.c", "src/boot/launch/launch_entry.S")
GLUE = "build/bench_shipped/glue.S"
ROM_SECTIONS = (".text", ".rodata", ".data")

# THE RATCHET (above): the -Os image's bytes over the 192 KB, as measured at W0 (2026-12-31, review RW0's fixes).
RATCHET_OVER = 60_306
RATCHET_SLACK = 1_024
# Every ROM byte the image keeps for our code's constants — whole regions, data read in place, ROM code named as a
# value — as measured at W0: moves when a constant of ours names a new run (or stops naming one); then this moves with
# it, in the same change, and so does the composed image's layout (R-SZ-9).
KEPT_BYTES = 40_568


@functools.cache
def report():
    if not REPORT.exists():
        pytest.fail(f"{REPORT.relative_to(RECREATE)} is not there: `make romsize` writes it (`make gates` runs it)")
    return json.loads(REPORT.read_text())


def newest(names):
    paths = (path for name in names for path in [RECREATE / name, *(RECREATE / name).rglob("*")])
    return max(path.stat().st_mtime for path in paths if path.is_file())


def test_the_region_table_is_the_rom_image():
    """COMPONENTS.md's layout tiles the ROM image the loader binds, end to end: it starts at `rom_base`, each row's
    bytes column is its range, no row leaves a gap, and the sum is the image's length — 192 KB."""
    rom = project.current()
    table = romsize.regions(COMPONENTS)
    assert table[0]["lo"] == rom.rom_base
    assert all(row["bytes"] == row["hi"] - row["lo"] for row in table)
    assert all(row["hi"] == after["lo"] for row, after in zip(table, table[1:]))
    assert sum(row["bytes"] for row in table) == rom.rom.stat().st_size == 192 * 1024


def test_the_report_s_path_is_spelt_once():
    """The Makefile's report is the tool's file name in the Makefile's census directory, which is this module's."""
    text = MAKEFILE.read_text()
    directory, = re.findall(r"^ROMSIZE_DIR\s*:=\s*(\S+)$", text, re.M)
    assert re.findall(r"^ROMSIZE_REPORT\s*:=\s*(\S+)$", text, re.M) == [f"$(ROMSIZE_DIR)/{romsize.REPORT_JSON}"]
    assert RECREATE / directory == REPORT_DIR


@GATED
def test_the_report_is_of_this_tree():
    """Nothing it counts is newer than it — the scan is there, so is every input — and it compiled exactly the
    sources the tree holds: a source added or deleted since reds."""
    assert EXTENTS.exists(), f"{EXTENTS} is not there: `bash tools/hw_scan.sh tos102us` at the workspace root"
    assert report() and REPORT.stat().st_mtime >= newest(COUNTED), "a counted file is newer: `make romsize`"
    tree = {str(path.relative_to(RECREATE)) for pattern in SOURCE_GLOBS for path in RECREATE.glob(pattern)}
    compiled = [source for sources in report()["sources"].values() for source in sources]
    assert sorted(compiled) == sorted((tree - set(TWIN_ONLY)) | {GLUE})


@GATED
def test_the_kept_runs_are_apart_from_each_other_and_from_what_is_counted_elsewhere():
    """The three regions kept whole are COMPONENTS.md's own rows; every run lies inside one region, and no two of the
    kept runs, the UNPORTED spans and the called-in-place bodies overlap — each byte is counted once; the kept total is
    the figure recorded at W0."""
    table = romsize.regions(COMPONENTS)
    runs = report()["kept"]
    whole = [(row["lo"], row["hi"]) for row in runs if row["class"] == romsize.WHOLE]
    assert whole == [(row["lo"], row["hi"]) for row in table if row["lo"] in romsize.KEPT_WHOLE]
    assert all(romsize.region_at(table, row["lo"]) is romsize.region_at(table, row["hi"] - 1) for row in runs)
    called = [(row["lo"], row["hi"]) for row in report()["called"] if row["class"] == romsize.CALLED_UNPORTED]
    spans = sorted([*((row["lo"], row["hi"]) for row in runs), *(s for _, ss in romsize.UNPORTED for s in ss), *set(called)])
    assert all(lo < hi <= after for (lo, hi), (after, _) in zip(spans, spans[1:]))
    assert sum(hi - lo for lo, hi in ((row["lo"], row["hi"]) for row in runs)) == KEPT_BYTES


@GATED
@pytest.mark.parametrize("opt", romsize.OPTS)
def test_the_main_rows_are_the_linked_elf_s_bytes(opt):
    """The main set's per-object rows (the tool's reading of the link MAP) sum to the linked ELF's own allocated
    sections, as `size` reads them — an independent count of what the link kept."""
    elf = REPORT_DIR / opt.lstrip("-") / romsize.MAIN_SET / romsize.MAIN_ELF
    listing = subprocess.run([romsize.SIZE, "-A", str(elf)], capture_output=True, text=True, check=True).stdout
    linked = sum(int(fields[1]) for fields in (line.split() for line in listing.splitlines()[2:])
                 if fields and fields[0] in ROM_SECTIONS)
    rows = report()["opts"][opt]["rows"]
    assert sum(row["bytes"] for row in rows if row["set"] == romsize.MAIN_SET) == linked


@GATED
def test_the_shipped_figure_holds_the_ratchet():
    """THE RATCHET (the module's docstring): the -Os over-figure is at most RATCHET_OVER, and within RATCHET_SLACK of
    it — a gain beyond the slack is locked in by lowering the number."""
    over = report()["opts"][romsize.SHIPPED_OPT]["over"]
    assert over <= RATCHET_OVER, f"the -Os image grew to {over:+,} B over: raise RATCHET_OVER in this change, and say why"
    assert over > RATCHET_OVER - RATCHET_SLACK, f"the -Os image fell to {over:+,} B over: lower RATCHET_OVER to it"
