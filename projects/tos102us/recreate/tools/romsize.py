"""usage: romsize.py build --out DIR --cores 'NAMES' [--jobs N] --set NAME 'CFLAGS' 'SOURCES' ...
       romsize.py report --out DIR --components COMPONENTS.md --status STATUS.md --names names.txt --extents hw_scan.tsv

THE ROM SIZE CENSUS (`make romsize`, run by `make gates` alone — R-SZ-10; rulings R-SZ-1..10): what the composed ROM
would weigh against the 192 KB it must fit, at -O2 and at -Os, from the tree as it stands. Two steps, two make rules,
so a ledger edit only re-reads:

  build   compiles every SET at -O2 and again at -Os — the set's own flags as the Makefile spells them, its one `-O2`
          swapped — into DIR/<opt>/<set>/. The set named `main` (the shipped sources and the shipped glue) is LINKED
          with --gc-sections, every global it defines a root except the transcribed C cores (`--cores`: the ROM links
          their `.S` through the glue's thunks, `include/transcribed.h`), so what is left is what the ROM would hold.
          Every other set is a PRODUCT, laid by its own rule: its objects' allocated sections are its bytes. A source
          that compiles at -O2 and not at -Os is counted at -O2 and listed.
  report  reads the build back and writes DIR/report.txt (for people) and DIR/report.json (`test/test_romsize.py`).

THE IMAGE = OUR BYTES + THE ROM BYTES OUR CODE STILL NEEDS, each kind reported apart:
  * OUR BYTES: the main link's kept input sections per object (its map) and the products' objects (.bss is RAM).
  * UNPORTED: the named spans of ROM code that ship as the ROM's until ported (UNPORTED).
  * CALLED IN PLACE: every ROM address our code `jsr`s / `jmp`s to. One inside UNPORTED is counted there; one we have
    a port of (an anchor, below) is a BIND adapter — not in the image line, but in the line "with BIND adapters" at
    ADAPTER_BYTES each, an estimate; any other is ROM code our build needs, and its Ghidra body is counted.
  * KEPT: the regions kept whole (KEPT_WHOLE), and every run of non-body bytes, clipped to its region, that a ROM
    address our code names as a constant (an immediate or an absolute operand, read off the disassembly) points into;
    and the body of each unported ROM function a constant names at its entry, or from inside (a value installed into
    a vector). A run is CLASSED by what it names (KEPT_CLASSES), and lists what it names. All of it is counted: a run
    is an UPPER bound.
  * VALUES INSIDE A PORTED ROUTINE: one installed (anything but a compare) is a BIND obligation, ADAPTER_BYTES each in
    the image; one a value census or a RETURN name calls a return / wait site or a distance is free (`FREE_KINDS`).
    An anchored ENTRY named by anything but a compare (`lea`, `move.l #`) may be jumped to or installed — statically
    it cannot be told from an identity — so it counts as a BIND adapter in the line "with BIND adapters".
THE BODIES are Ghidra's (`--extents`, the HwPortabilityScan's F records), taken as [entry, entry + body bytes) and only
inside the code regions: a body can be non-contiguous, and its `body_end` (one past its highest address) can lie
kilobytes past its entry, across data; such WIDE EXTENTS are listed in the report. THE ROM SIDE is COMPONENTS.md's
layout table, parsed. THE TOP OFFENDERS are C units ranked by their -Os bytes over the ROM bytes they replace — an
ESTIMATE: each ANCHOR (a header `X_ROM_Y` whose C symbol we define, or a STATUS verified row) owns the body bytes up to
the next anchor, so a span holding helpers ported elsewhere is charged to the anchor before it.

Nothing derived from the ROM is written outside DIR (a build directory, gitignored for the ROM's reason).
"""
import argparse
import bisect
import concurrent.futures
import json
import re
import shlex
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

GCC, NM, OBJDUMP, SIZE = "m68k-elf-gcc", "m68k-elf-nm", "m68k-elf-objdump", "m68k-elf-size"
OPTS = ("-O2", "-Os")
BASELINE_OPT, SHIPPED_OPT = "-O2", "-Os"   # R-SZ-1: the ROM ships -Os, -O2 or .S per row over the cycle bar
MAIN_SET = "main"
MAIN_ELF, MAIN_MAP = "main.elf", "main.map"
BUILD_RECORD = "build.json"             # the sets' sources, the products, and the sources counted at -O2 in an -Os build
REPORT_TEXT, REPORT_JSON = "report.txt", "report.json"
NO_ANCHOR = "(no anchor)"
# A BIND adapter's bytes, at most (R-BX-12): what each ROM entry our code still calls in place costs once it is ours.
ADAPTER_BYTES = 12
# A function whose extent outruns its body by more than this is listed: its body is not one run of bytes.
WIDE_EXTENT_SLACK = 16
CALL_MNEMONICS = ("jsr", "jmp")
DEFAULT_JOBS = 8
TOP_UNITS = 30
WHAT_SHOWN = 72                         # a region's COMPONENTS.md text, as far as the report quotes it
NAMED_SHOWN = 24                        # ...and as far as a kept run's line quotes it, before what the run names

# The regions the ROM build keeps WHOLE, by their start (COMPONENTS.md): the OS header the machine reads at reset,
# the resource bundle and DESKTOP.INF the AES copies out (R-SZ-4 packs it, a later wave), the GEM MUPB os_magic names.
OS_HEADER, RSC_BUNDLE, GEM_MUPB = 0xFC0000, 0xFD5B86, 0xFEFFF4
KEPT_WHOLE = (OS_HEADER, RSC_BUNDLE, GEM_MUPB)

# ROM code that ships as the ROM's own until a wave ports it: (what, its [lo, hi) spans — Ghidra's bodies, or a span
# to the next function where Ghidra drew none).
UNPORTED = (
    ("VDI blitter bodies (deferred 2026-09-26)", ((0xFCA20A, 0xFCA3F4), (0xFCA5CA, 0xFCA648), (0xFCEE66, 0xFCF96A),
                                                 (0xFCF9BE, 0xFCFA9C), (0xFCFCCC, 0xFCFE28), (0xFD0674, 0xFD08E0))),
    ("BIOS console blitter routines (R-BX-13)", ((0xFC47BE, 0xFC4930), (0xFC4936, 0xFC49C4))),
    ("desk cartridge pair (R-SZ-3)", ((0xFED554, 0xFED5C0), (0xFED5C2, 0xFED61C))),
    ("boot: ACSI boot-sector read + wait (D3; called in place by late.c)", ((0xFC0586, 0xFC0646),)),
    ("boot: cartridge hook (D2; called in place by the boot)", ((0xFC0646, 0xFC0670),)),
    ("boot: display sync wait (R-B5-1: answered at entry)", ((0xFC0E1A, 0xFC0E56),)),
    ("GEMDOS init (called in place by late.c)", ((0xFC4E5E, 0xFC4EAC),)),
    ("GEMDOS 200 Hz clock tick (etv_timer)", ((0xFC9CC0, 0xFC9E1A),)),
    ("tiny leaves at BIND (R-BX1-4): rts, rte, etv_critic default, Puntaes, Dbmsg",
     ((0xFC0670, 0xFC0672), (0xFC07CE, 0xFC07D0), (0xFC07EE, 0xFC07F2), (0xFC0B34, 0xFC0B50), (0xFC0FC0, 0xFC0FCA))),
)

# Our sources against the ROM's code regions: (group, our subsystems — `src/<subsystem>/...`, its region labels).
GROUPS = (
    ("boot + BIOS + XBIOS", ("boot", "bios", "xbios"), ("boot", "bios/xbios")),
    ("GEMDOS", ("gemdos",), ("gemdos/gem", "gemdos")),
    ("Line-A + VDI", ("vdi",), ("linea + vdi",)),
    ("AES + desk", ("aes", "desk"), ("aes + desk",)),
)
STRUCTURAL = "structural (glue, libgcc, host slot)"
# One UNIT is the sources that share one ROM span: a `.c` and its `.S` sibling (the anchor is the C core's name even
# where the `.S` ships), the products whose anchors land on their entry stubs, and the console, whose escape and
# glyph text the ROM shares between five of our files.
UNIT_PREFIXES = (
    ("BIOS console (vt52, conout_glyph, bcon, cursconf, vdi/escape)",
     ("src/bios/vt52.", "src/bios/conout_glyph.", "src/bios/bcon.", "src/xbios/cursconf.", "src/vdi/escape.")),
    ("src/boot/floppy/* (product)", ("src/boot/floppy/",)),
    ("src/boot/launch/* (product)", ("src/boot/launch/",)),
)
ENTRY_SUFFIX = "_entry"
# A called-in-place entry's CLASS, and a kept run's (the module's docstring), in the order a run's class is chosen.
IN_UNPORTED, ADAPTER, CALLED_UNPORTED = "inside UNPORTED", "ours: a BIND adapter", "ROM code, not ported: counted"
WHOLE, DATA = "kept whole", "data read in place"
INSTALLED = "BIND obligation: installed vector (a value inside an unported ROM body)"
CODE_PORTED = "ROM code named as a value, ported (an identity BIND re-points)"
CODE_UNPORTED = "ROM code named as a value, no anchor at it (counted as not ported)"
KEPT_CLASSES = (WHOLE, DATA, INSTALLED, CODE_PORTED, CODE_UNPORTED)
COMPARE_MNEMONICS = ("cmp",)
# The value censuses (`test/test_*_rom_data.py`, `test/rom_data.py`'s kinds) name the uses that are NO OBLIGATION on a
# rebuilt ROM: a return site, a wait site, a distance. So does a header name with the word RETURN in it (`*_RETURN`,
# `BIOS_RETURN_*`: the return sites of the components with no census). Every other value inside a ROM body is held to
# be installed or used, never free.
FREE_KINDS = ("RETURN_SITE", "WAIT_SITE", "DISTANCE")
# A STATUS verified row names its routine in backticks; the C symbol may carry its component's prefix.
SYMBOL_PREFIXES = ("", "aes_", "aes_desk_", "bios_", "xbios_", "gemdos_", "vdi_", "linea_", "bx_")
ROW_IDENT_WINDOW, ROW_SOURCE_WINDOW = 400, 600     # where a row's own routine and file are named
INCLUDE = Path(__file__).resolve().parents[1] / "include"
SOURCES = INCLUDE.parent / "src"          # a source file's own `#define`s name values too (gemdos/console.c's)

_REGION_ROW = re.compile(r"^\| `0x([0-9A-Fa-f]+)\.\.0x([0-9A-Fa-f]+)` \| ([\d,]+) \| (.*?) \|", re.M)
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_DATA_LABEL = re.compile(r"\bdata\b\**:")
_ROM_DEFINE = re.compile(r"^#define\s+([A-Z0-9_]+)\s+\(?0x([0-9a-fA-F]{6})\b", re.M)
_STATUS_ROW = re.compile(r"^\| `0x([0-9a-f]{6})` \| (.*)$", re.M)
_STATUS_SRC = re.compile(r"src/[a-z_/0-9]+\.(?:c|S)")
_STATUS_IDENT = re.compile(r"`([a-z_][a-z0-9_]*)`")
_MAP_LINE = re.compile(r"^ (\S+)?\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)\s+(\S+)$")
_MAP_FILL = re.compile(r"^ \*fill\*\s+0x[0-9a-f]+\s+0x([0-9a-f]+)")
_ROM_SECTIONS = (".text", ".rodata", ".data")
_INSN = re.compile(r"^\s*[0-9a-f]+:\t(?:[0-9a-f]{4} ?)+\s*\t(\S+)\s*(.*)$")
_RETURN_NAME = re.compile(r"(?:^|_)RETURN(?:_|$)")
_CENSUS_KIND = re.compile(r'"([A-Z0-9_]+)":\s*(' + "|".join(FREE_KINDS) + r")\b")
_NAMED_FUNCTION = re.compile(r"^fn\s+0x([0-9a-fA-F]+)\s", re.M)
_OPERAND_NUMBER = re.compile(r"#(-?\d+)|(?<![%#\w])([0-9a-f]{6,8})(?!\w)")
WORD_MASK = 0xFFFFFFFF


# ---- build ---------------------------------------------------------------------------------------------------------

def object_path(directory, source):
    return directory / (source.replace("/", "__") + ".o")


def source_of(object_name):
    """The source an object was compiled from (`object_path` undone); `libgcc` for a library member."""
    if "(" in object_name:
        return "libgcc"
    return Path(object_name).name[:-len(".o")].replace("__", "/")


def at(opt, flags):
    """`flags` with their one `-O2` (TARGET_CFLAGS's) swapped for `opt`: refused where there is not exactly one."""
    assert flags.count("-O2") == 1, f"expected one -O2 in {' '.join(flags)}"
    return [opt if flag == "-O2" else flag for flag in flags]


def compile_one(flags, source, out):
    done = subprocess.run([GCC, *flags, "-c", source, "-o", str(out)], capture_output=True, text=True)
    return source, done.returncode, done.stderr


def defined_globals(objects):
    """Every global symbol the objects define in an allocated section."""
    listing = subprocess.run([NM, "--defined-only", "-g", *map(str, objects)], capture_output=True, text=True, check=True)
    return {fields[2] for fields in (line.split() for line in listing.stdout.splitlines())
            if len(fields) == 3 and fields[1] in "TDRVW"}


def link_main(directory, flags, objects, cores, ldlibs):
    """The --gc-sections link of the main set, every global a root but the transcribed cores, through a response file."""
    roots = sorted(defined_globals(objects) - cores)
    response = directory / "roots.rsp"
    response.write_text("".join(f"-Wl,-u,{root}\n" for root in roots))
    subprocess.run([GCC, *flags, "-Wl,--gc-sections", "-Wl,--build-id=none", "-Wl,-e0", "-Wl,-Ttext=0",
                    f"-Wl,-Map={directory / MAIN_MAP}", f"@{response}", *map(str, objects), *ldlibs,
                    "-o", str(directory / MAIN_ELF)], check=True)


def compile_set(pool, opt, sets, out):
    """Every set's sources at `opt`: `({set: objects}, [sources that fall back to -O2])`, or None where one fails.
    A source that compiles at -O2 and not at -Os is counted at -O2 and listed (R-SZ-1: -O2 per row where -Os cannot
    hold the source's own rules — a frame its `-Wframe-larger-than=0` forbids, say), never dropped."""
    objects, jobs = {}, []
    for name, flags, sources in sets:
        directory = out / opt.lstrip("-") / name
        directory.mkdir(parents=True, exist_ok=True)
        objects[name] = [object_path(directory, source) for source in sources.split()]
        jobs += [(flags, source, obj, pool.submit(compile_one, at(opt, shlex.split(flags)), source, obj))
                 for source, obj in zip(sources.split(), objects[name])]
    fallbacks, failed = [], False
    for flags, source, obj, job in jobs:
        _, code, err = job.result()
        if code and opt != BASELINE_OPT and not compile_one(at(BASELINE_OPT, shlex.split(flags)), source, obj)[1]:
            print(f"romsize: {source} does not compile at {opt}; counted at {BASELINE_OPT}:\n{err}", file=sys.stderr)
            fallbacks.append(source)
        elif code:
            print(f"romsize: {opt} {source} does not compile:\n{err}", file=sys.stderr)
            failed = True
    return None if failed else (objects, fallbacks)


def build(args):
    out = Path(args.out)
    cores = set(args.cores.split())
    fallbacks = {}
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        for opt in OPTS:
            compiled = compile_set(pool, opt, args.set, out)
            if compiled is None:
                return 1
            objects, fallbacks[opt] = compiled
            main_flags = next(at(opt, shlex.split(flags)) for name, flags, _ in args.set if name == MAIN_SET)
            link_main(out / opt.lstrip("-") / MAIN_SET, main_flags, objects[MAIN_SET], cores, shlex.split(args.ldlibs))
    products = sorted(name for name, _, _ in args.set if name != MAIN_SET)
    sources = {name: sources.split() for name, _, sources in args.set}
    (out / BUILD_RECORD).write_text(json.dumps({"products": products, "sources": sources, "fallbacks": fallbacks}))
    return 0


# ---- our bytes -----------------------------------------------------------------------------------------------------

def kept_per_object(map_path):
    """`{object: bytes}` of every input section the link kept in .text/.rodata/.data, fill charged to the object
    before it (the alignment its next section asked for)."""
    kept, section, pending, previous = defaultdict(int), None, None, None
    lines = map_path.read_text().split("\n")
    start = lines.index("Linker script and memory map")
    for line in lines[start:]:
        if line and not line.startswith(" "):
            section, pending = line.split()[0], None
            continue
        if section not in _ROM_SECTIONS:
            continue
        fill = _MAP_FILL.match(line)
        if fill and previous:
            kept[previous] += int(fill.group(1), 16)
            continue
        if line.startswith(" ") and not line.startswith("  ") and len(line.split()) == 1:
            pending = line.split()[0]       # a long section name: its address, size and object are on the next line
            continue
        entry = _MAP_LINE.match(line)
        if entry:
            name, pending = entry.group(1) or pending, None
            if name and not name.startswith("*"):
                previous = entry.group(4)
                kept[previous] += int(entry.group(3), 16)
    return kept


def allocated_bytes(obj):
    listing = subprocess.run([SIZE, "-A", str(obj)], capture_output=True, text=True, check=True).stdout
    return sum(int(fields[1]) for fields in (line.split() for line in listing.splitlines()[2:])
               if len(fields) >= 2 and fields[0].startswith(_ROM_SECTIONS))


def set_objects(out, opt, names):
    return [obj for name in names for obj in sorted((out / opt.lstrip("-") / name).glob("*.o"))]


def our_bytes(out, opt, products):
    """`{source: bytes}`: the main link's kept sections and every product's objects."""
    per = defaultdict(int)
    for obj, size in kept_per_object(out / opt.lstrip("-") / MAIN_SET / MAIN_MAP).items():
        per[source_of(obj)] += size
    for obj in set_objects(out, opt, products):
        per[source_of(obj.name)] += allocated_bytes(obj)
    return dict(per)


def subsystem(source):
    parts = source.split("/")
    return parts[1] if parts[0] == "src" and len(parts) > 2 else None


def group_of(source):
    return next((name for name, subsystems, _ in GROUPS if subsystem(source) in subsystems), STRUCTURAL)


# ---- the ROM side --------------------------------------------------------------------------------------------------

def regions(components):
    """COMPONENTS.md's layout table: `[{lo, hi, bytes, label, what, kind}]`, hi exclusive. The label is the row's bold
    word (the whole cell where it has none); a row with no bold word, or one whose text says `data:`, is data."""
    rows = []
    for lo, last, size, what in _REGION_ROW.findall(Path(components).read_text()):
        bold = _BOLD.search(what)
        rows.append({"lo": int(lo, 16), "hi": int(last, 16) + 1, "bytes": int(size.replace(",", "")),
                     "label": bold.group(1) if bold else what.strip(), "what": what.replace("**", "").strip()[:WHAT_SHOWN],
                     "kind": "data" if not bold or _DATA_LABEL.search(what) else "code"})
    return rows


def region_at(table, address):
    return next((row for row in table if row["lo"] <= address < row["hi"]), None)


def functions(extents):
    """Ghidra's functions from the scan's F records (`F entry body_bytes body_end name`): `[(entry, bytes, end, name)]`."""
    rows = []
    for line in Path(extents).read_text().splitlines():
        fields = line.split("\t")
        if fields[0] == "F":
            rows.append((int(fields[1], 16), int(fields[2]), int(fields[3], 16), fields[4]))
    return sorted(rows)


def merged(spans):
    out = []
    for lo, hi in sorted(spans):
        if out and lo <= out[-1][1]:
            out[-1][1] = max(out[-1][1], hi)
        else:
            out.append([lo, hi])
    return [tuple(span) for span in out]


def clipped(spans, table, kind):
    """`spans` cut to the regions of `kind`."""
    return merged((max(lo, row["lo"]), min(hi, row["hi"])) for lo, hi in spans for row in table
                  if row["kind"] == kind and lo < row["hi"] and hi > row["lo"])


def bodies(functions_found, table):
    """The bytes Ghidra counts as function bodies, as [entry, entry + body bytes), inside the code regions only: a
    body's `body_end` may lie far past its entry (a non-contiguous body), and must never mask data."""
    return clipped(((entry, entry + size) for entry, size, _, _ in functions_found), table, "code")


def wide_extents(functions_found):
    return [(entry, size, end, name) for entry, size, end, name in functions_found if end - entry > size + WIDE_EXTENT_SLACK]


def covered_bytes(cover, lo, hi):
    return sum(max(0, min(hi, end) - max(lo, start)) for start, end in cover if start < hi and end > lo)


def span_at(spans, address):
    """The span of the sorted, disjoint `spans` holding `address`, or None."""
    index = bisect.bisect_right([lo for lo, _ in spans], address) - 1
    return spans[index] if index >= 0 and address < spans[index][1] else None


def gap_at(cover, row, address):
    """The run of bytes outside `cover` holding `address`, clipped to its region `row`."""
    starts = [start for start, _ in cover]
    index = bisect.bisect_right(starts, address) - 1
    lo = max(row["lo"], cover[index][1] if index >= 0 else row["lo"])
    hi = min(row["hi"], starts[index + 1] if index + 1 < len(starts) else row["hi"])
    return lo, hi


def rom_references(binaries, rom_lo, rom_hi):
    """`[(mnemonic, ROM address)]` for every ROM address a constant of our code names — an immediate or an absolute
    operand (a symbol's `<name>` cut), a call target included."""
    found = []
    for binary in binaries:
        listing = subprocess.run([OBJDUMP, "-d", str(binary)], capture_output=True, text=True, check=True).stdout
        for line in listing.splitlines():
            insn = _INSN.match(line)
            if not insn:
                continue
            for decimal, hexadecimal in _OPERAND_NUMBER.findall(insn.group(2).split("<")[0]):
                value = (int(decimal) if decimal else int(hexadecimal, 16)) & WORD_MASK
                if rom_lo <= value < rom_hi:
                    found.append((insn.group(1), value))
    return found


def named_functions(names):
    """The ROM addresses `names.txt` names as functions."""
    return {int(value, 16) for value in _NAMED_FUNCTION.findall(Path(names).read_text())}


# ---- anchors and the top offenders -----------------------------------------------------------------------------------

def symbol_sources(binaries):
    """`{function symbol: source}` over the objects (the main link's objects, not its ELF, so each knows its file)."""
    owner = {}
    for binary in binaries:
        listing = subprocess.run([NM, "--defined-only", str(binary)], capture_output=True, text=True, check=True).stdout
        for fields in (line.split() for line in listing.splitlines()):
            if len(fields) == 3 and fields[1] in "TtWw":
                owner.setdefault(fields[2], source_of(binary.name))
    return owner


def anchors(status, owner, rom_lo, rom_hi):
    """`{ROM address: our source}`: a header `X_ROM_Y` whose C symbol we define (the name lower-cased, with or without
    its `rom_`: `test/routines.py`'s rule both ways), then each STATUS verified row by a routine it names in backticks
    or, failing that, the first source it cites."""
    found = {}
    for header in sorted(INCLUDE.glob("**/*.h")):
        for name, value in _ROM_DEFINE.findall(header.read_text()):
            address = int(value, 16)
            candidates = (name.lower(), name.replace("ROM_", "", 1).lower())
            symbol = next((candidate for candidate in candidates if candidate in owner), None)
            if rom_lo <= address < rom_hi and symbol and address not in found:
                found[address] = owner[symbol]
    for value, rest in _STATUS_ROW.findall(Path(status).read_text()):
        address = int(value, 16)
        if address in found:
            continue
        symbols = (prefix + ident for ident in _STATUS_IDENT.findall(rest[:ROW_IDENT_WINDOW]) for prefix in SYMBOL_PREFIXES)
        symbol = next((symbol for symbol in symbols if symbol in owner), None)
        cited = _STATUS_SRC.findall(rest[:ROW_SOURCE_WINDOW])
        if symbol or cited:
            found[address] = owner[symbol] if symbol else cited[0]
    return found


def rom_bytes_per_source(table, cover, anchored):
    """Each anchor owns the body bytes from it to the next anchor, inside its code region."""
    per = defaultdict(int)
    for row in (row for row in table if row["kind"] == "code"):
        points = sorted(address for address in anchored if row["lo"] <= address < row["hi"])
        per[NO_ANCHOR] += covered_bytes(cover, row["lo"], points[0] if points else row["hi"])
        for index, address in enumerate(points):
            end = points[index + 1] if index + 1 < len(points) else row["hi"]
            per[anchored[address]] += covered_bytes(cover, address, end)
    return per


def unit_of(source):
    named = next((unit for unit, prefixes in UNIT_PREFIXES if source.startswith(prefixes)), None)
    if named or not source.startswith("src/"):
        return named or source
    stem = source.rsplit(".", 1)[0]
    return stem.removesuffix(ENTRY_SUFFIX) + ".{c,S}"


def top_units(ours, rom_per_source):
    """The C units (one whose `.c` ships bytes) by their -Os bytes over the ROM's, structural sources apart."""
    units = defaultdict(lambda: {"-O2": 0, "-Os": 0, "rom": 0})
    c_units = set()
    for opt in OPTS:
        for source, size in ours[opt].items():
            units[unit_of(source)][opt] += size
            if source.endswith(".c") and size and group_of(source) != STRUCTURAL:
                c_units.add(unit_of(source))
    for source, size in rom_per_source.items():
        units[unit_of(source)]["rom"] += size
    rows = [{"unit": unit, **units[unit]} for unit in c_units]
    return sorted(rows, key=lambda row: row["rom"] - row[SHIPPED_OPT])[:TOP_UNITS]


# ---- what of the ROM the image still holds ----------------------------------------------------------------------------

def body_of(functions_found, address):
    """[entry, entry + body bytes) of the function whose body (from its entry) holds `address`, or None."""
    holding = [(entry, entry + size) for entry, size, _, _ in functions_found if entry <= address < entry + size]
    return max(holding, default=None)


def called_in_place(references, unported, functions_found, cover, table, anchored):
    """`[{target, class, lo, hi}]` per ROM address our code calls or jumps to: inside UNPORTED; ours (an anchor) — a
    BIND adapter; or ROM code we need, its function's body (or, where Ghidra drew none there, its run) counted."""
    rows = []
    for target in sorted({address for mnemonic, address in references if mnemonic.startswith(CALL_MNEMONICS)}):
        body = body_of(functions_found, target)
        if span_at(unported, target):
            rows.append({"target": target, "class": IN_UNPORTED, "lo": target, "hi": target})
        elif target in anchored:
            rows.append({"target": target, "class": ADAPTER, "lo": target, "hi": target})
        else:
            lo, hi = body or gap_at(cover, region_at(table, target), target)
            rows.append({"target": target, "class": CALLED_UNPORTED, "lo": lo, "hi": hi})
    return rows


def free_values(censuses):
    """The ROM addresses that are no obligation: a census's free kinds, by their header names, and every RETURN name."""
    free = {name for census in censuses for name, _ in _CENSUS_KIND.findall(Path(census).read_text())}
    files = [*INCLUDE.glob("**/*.h"), *SOURCES.glob("**/*.[chS]")]
    return {int(value, 16) for path in sorted(files) for name, value in _ROM_DEFINE.findall(path.read_text())
            if name in free or _RETURN_NAME.search(name)}


def ported_at(span, address, anchored):
    """Whether an anchor (a port of ours) begins in the ROM body `span` at or before `address`."""
    return any(span[0] <= point <= address for point in anchored)


def kept(references, table, rom, anchored):
    """`(rows, values)`. ROWS, `[{what, class, lo, hi}]`: the regions kept whole; each non-body run (clipped to its
    region) a non-call constant of ours falls in; the body of each unported ROM function whose ENTRY a constant names;
    and the body of each unported ROM function a value INSIDE it is installed from. Each row is classed by what it
    names, in KEPT_CLASSES' order. VALUES, `{kind: [addresses]}`: inside a ported routine, a value installed there
    (`installed_ported`: BIND re-points it, ADAPTER_BYTES each in the image), an anchored entry used as more than a
    compare (`adapters`: NB-C, conservatively each a BIND adapter), and the free ones (`free`: listed, never counted).
    `rom` holds the `bodies`, the spans already counted (`needed`), every function by its entry, the name map's
    functions and the census's free values."""
    rows = [{"what": row["what"], "class": WHOLE, "lo": row["lo"], "hi": row["hi"]} for row in table if row["lo"] in KEPT_WHOLE]
    cover = merged([*rom["bodies"], *rom["needed"]])
    code_at = rom["named"] | set(rom["entries"])
    named, installed, values = defaultdict(set), set(), {"installed_ported": set(), "adapters": set(), "free": set()}
    for mnemonic, address in references:
        row = region_at(table, address)
        if mnemonic.startswith(CALL_MNEMONICS) or row is None or row["lo"] in KEPT_WHOLE or span_at(rom["needed"], address):
            continue
        compared = mnemonic.startswith(COMPARE_MNEMONICS)
        body = rom["entries"].get(address) or body_of(rom["functions"], address)
        if not span_at(rom["bodies"], address):
            named[gap_at(cover, row, address)].add(address)
        elif address in rom["entries"] and address not in anchored:
            named[body].add(address)
        elif address in rom["entries"]:
            values["adapters" if not compared else "free"].add(address)
        elif address in rom["free"] or compared:
            values["free"].add(address)
        elif ported_at(body, address, anchored):
            values["installed_ported"].add(address)
        else:
            named[body].add(address)
            installed.add(address)
    for (lo, hi), addresses in sorted(named.items()):
        code = addresses & code_at
        kind = (INSTALLED if addresses & installed else CODE_UNPORTED if code - set(anchored) else DATA if addresses - code
                else CODE_PORTED)
        rows.append({"what": f"in {region_at(table, lo)['what']}", "class": kind, "lo": lo, "hi": hi,
                     "names": sorted(addresses)})
    return rows, {kind: sorted(addresses) for kind, addresses in values.items()}


# ---- the report ----------------------------------------------------------------------------------------------------

def rows_bytes(rows):
    return sum(row["hi"] - row["lo"] for row in rows)


def census(out, components, status, names, extents, censuses):
    record = json.loads((out / BUILD_RECORD).read_text())
    products = record["products"]
    table = regions(components)
    rom_lo, rom_hi = table[0]["lo"], table[-1]["hi"]
    budget = sum(row["bytes"] for row in table)
    found = functions(extents)
    body = bodies(found, table)
    ours = {opt: our_bytes(out, opt, products) for opt in OPTS}
    shipped_main = out / SHIPPED_OPT.lstrip("-") / MAIN_SET / MAIN_ELF
    references = rom_references([shipped_main, *set_objects(out, SHIPPED_OPT, products)], rom_lo, rom_hi)
    owner = symbol_sources(set_objects(out, SHIPPED_OPT, [MAIN_SET, *products]))
    anchored = anchors(status, owner, rom_lo, rom_hi)
    unported_spans = merged(span for _, spans in UNPORTED for span in spans)
    calls = called_in_place(references, unported_spans, found, body, table, anchored)
    needed = merged([*unported_spans, *((row["lo"], row["hi"]) for row in calls if row["class"] == CALLED_UNPORTED)])
    rom = {"bodies": body, "needed": needed, "named": named_functions(names), "functions": found, "free": free_values(censuses),
           "entries": {entry: (entry, entry + size) for entry, size, _, _ in found}}
    runs, values = kept(references, table, rom, anchored)
    unported = [{"what": what, "spans": spans, "bytes": sum(hi - lo for lo, hi in spans)} for what, spans in UNPORTED]
    called_bytes = sum(hi - lo for lo, hi in merged((row["lo"], row["hi"]) for row in calls if row["class"] == CALLED_UNPORTED))
    installed_ported = len(values["installed_ported"]) * ADAPTER_BYTES
    held = rows_bytes(runs) + sum(row["bytes"] for row in unported) + called_bytes + installed_ported
    adapters = len({row["target"] for row in calls if row["class"] == ADAPTER} | set(values["adapters"])) * ADAPTER_BYTES
    set_of = {source: name for name, sources in record["sources"].items() for source in sources}
    per_opt = {}
    for opt in OPTS:
        rows = [{"source": source, "set": set_of.get(source, MAIN_SET), "group": group_of(source), "bytes": size}
                for source, size in sorted(ours[opt].items())]
        total = sum(ours[opt].values()) + held
        per_opt[opt] = {"rows": rows, "ours": sum(ours[opt].values()), "total": total, "over": total - budget,
                        "with_adapters": total + adapters}
    groups = {opt: {name: sum(row["bytes"] for row in per_opt[opt]["rows"] if row["group"] == name)
                    for name in [*(name for name, _, _ in GROUPS), STRUCTURAL]} for opt in OPTS}
    rom_per_source = rom_bytes_per_source(table, body, anchored)
    return {"budget": budget, "regions": table, "sources": record["sources"], "fallbacks": record["fallbacks"],
            "kept": runs, "kept_bytes": {kind: rows_bytes([row for row in runs if row["class"] == kind]) for kind in KEPT_CLASSES},
            "values": values, "installed_ported_bytes": installed_ported, "held_bytes": held, "unported": unported, "called": calls,
            "called_bytes": called_bytes, "adapter_bytes": adapters, "opts": per_opt,
            "groups": groups, "group_rom": {name: sum(row["bytes"] for row in table if row["label"] in labels)
                                            for name, _, labels in GROUPS},
            "wide_extents": wide_extents(found), "top": top_units(ours, rom_per_source),
            "unanchored_rom_bytes": rom_per_source.get(NO_ANCHOR, 0)}


def _addresses(addresses):
    return " ".join(f"${address:06x}" for address in addresses) or "(none)"


def _span(row):
    return f"${row['lo']:06x}..${row['hi']:06x} {row['hi'] - row['lo']:7,}"


def text_of(result):
    lines = [f"ROM SIZE CENSUS — budget {result['budget']:,} B; ships {SHIPPED_OPT} (R-SZ-1)", "",
             "== ROM REGIONS (COMPONENTS.md)"]
    lines += [f"  {_span(row)} {row['kind']:4} {row['what']}" for row in result["regions"]]
    lines += ["", "== KEPT ROM BYTES, by class (every run counted in the image: an upper bound)"]
    for kind in KEPT_CLASSES:
        lines += [f"  -- {kind}: {result['kept_bytes'][kind]:,}"]
        lines += [f"     {_span(row)} {row['what'][:NAMED_SHOWN]}" + (f" — names {_addresses(row['names'])}" if "names" in row else "")
                  for row in result["kept"] if row["class"] == kind]
    values = result["values"]
    lines += ["", f"== VALUES INSTALLED FROM INSIDE A PORTED ROUTINE (BIND obligation: installed vector; {ADAPTER_BYTES} B "
              f"each counted in the image, {result['installed_ported_bytes']:,})", "  " + _addresses(values["installed_ported"])]
    lines += ["", "== ANCHORED ENTRIES USED AS MORE THAN A COMPARE (lea / move #entry: a jump, a call or an install cannot be "
              f"told from an identity statically, so each counts as a BIND adapter, {ADAPTER_BYTES} B, in the adapters line)",
              "  " + _addresses(values["adapters"])]
    lines += ["", "== FREE VALUES (a census's return / wait site or distance, a RETURN name, or a compare): not counted",
              "  " + _addresses(values["free"])]
    lines += ["", "== UNPORTED ROM CODE (named spans)"]
    lines += [f"  {row['bytes']:7,} {row['what']}" for row in result["unported"]]
    lines += ["", f"== ROM ENTRIES OUR CODE CALLS IN PLACE (a BIND adapter estimated at {ADAPTER_BYTES} B)"]
    lines += [f"  ${row['target']:06x} {row['class']}" + (f": {_span(row)}" if row["class"] == CALLED_UNPORTED else "")
              for row in result["called"]]
    lines += ["", "== OUR BYTES BY GROUP: group | -O2 | -Os | ROM code region"]
    for name in result["groups"][SHIPPED_OPT]:
        sizes = " | ".join(f"{result['groups'][opt][name]:7,}" for opt in OPTS)
        lines.append(f"  {name:38} | {sizes} | {result['group_rom'].get(name, 0):7,}")
    lines += ["", f"== TOTALS: ours + kept {sum(result['kept_bytes'].values()):,} + unported "
              f"{sum(row['bytes'] for row in result['unported']):,} + called in place, not ported {result['called_bytes']:,} "
              f"+ installed from ported routines {result['installed_ported_bytes']:,} = image (the ratchet holds the image's "
              f"over-figure at {SHIPPED_OPT}, not the line with adapters)"]
    for opt in OPTS:
        figures = result["opts"][opt]
        lines.append(f"  {opt}: {figures['ours']:,} + {result['held_bytes']:,} = {figures['total']:,}  over {figures['over']:+,};  with BIND "
                     f"adapters (+{result['adapter_bytes']:,}) {figures['with_adapters']:,}")
    lines += [f"  counted at {BASELINE_OPT} in the {opt} build (it does not compile at {opt}): {source}"
              for opt in OPTS for source in result["fallbacks"][opt]]
    lines += ["", f"== WIDE EXTENTS: functions whose body_end outruns entry + body bytes by more than {WIDE_EXTENT_SLACK} "
              "(the census counts the body bytes from the entry): entry | body | extent | name"]
    lines += [f"  ${entry:06x} | {size:,} | {end - entry:,} | {name}" for entry, size, end, name in result["wide_extents"]]
    lines += ["", f"== TOP {TOP_UNITS} C UNITS BY {SHIPPED_OPT} BYTES OVER THE ROM'S (estimate; "
              f"{result['unanchored_rom_bytes']:,} ROM code bytes unanchored): unit | -O2 | -Os | ROM | -Os over | -Os/ROM"]
    for row in result["top"]:
        ratio = f"{row[SHIPPED_OPT] / row['rom']:.2f}" if row["rom"] else "-"
        lines.append(f"  {row['unit']} | {row['-O2']:,} | {row['-Os']:,} | {row['rom']:,} | "
                     f"{row[SHIPPED_OPT] - row['rom']:+,} | {ratio}")
    lines += ["", "== PER OBJECT: source | set | group | -O2 | -Os"]
    sizes = {opt: {row["source"]: row for row in result["opts"][opt]["rows"]} for opt in OPTS}
    for source, row in sorted(sizes[SHIPPED_OPT].items()):
        lines.append(f"  {source} | {row['set']} | {row['group']} | {sizes[BASELINE_OPT][source]['bytes']:,} | {row['bytes']:,}")
    return "\n".join(lines) + "\n"


def report(args):
    out = Path(args.out)
    result = census(out, args.components, args.status, args.names, args.extents, args.censuses)
    (out / REPORT_TEXT).write_text(text_of(result))
    (out / REPORT_JSON).write_text(json.dumps(result, indent=1))
    figures = result["opts"][SHIPPED_OPT]
    print(f"romsize: {SHIPPED_OPT} image {figures['total']:,} B against {result['budget']:,}: over {figures['over']:+,} "
          f"({out / REPORT_TEXT})")
    return 0


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1], formatter_class=argparse.RawDescriptionHelpFormatter)
    steps = parser.add_subparsers(dest="step", required=True)
    made = steps.add_parser("build")
    made.add_argument("--out", required=True)
    made.add_argument("--cores", required=True, help="TRANSCRIBED_C_CORES: the C twins the ROM does not link")
    made.add_argument("--ldlibs", default="-lgcc")
    made.add_argument("--jobs", type=int, default=DEFAULT_JOBS)
    made.add_argument("--set", nargs=3, action="append", required=True, metavar=("NAME", "CFLAGS", "SOURCES"))
    read = steps.add_parser("report")
    read.add_argument("--out", required=True)
    read.add_argument("--components", required=True)
    read.add_argument("--status", required=True)
    read.add_argument("--names", required=True, help="the name map: its `fn` lines say which ROM addresses are code")
    read.add_argument("--extents", required=True, help="the HwPortabilityScan's hw_scan.tsv (tools/hw_scan.sh)")
    read.add_argument("--censuses", nargs="*", default=[], help="the value censuses (test/test_*_rom_data.py), read as text")
    args = parser.parse_args(argv)
    if args.step == "report" and not Path(args.extents).exists():
        print(f"romsize: {args.extents} is not there — it is Ghidra's scan of the ROM, made by "
              f"`bash tools/hw_scan.sh tos102us` at the workspace root", file=sys.stderr)
        return 1
    return build(args) if args.step == "build" else report(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
