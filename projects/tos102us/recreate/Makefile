# TOS 1.02 US reconstruction. The shared candidate/oracle/test rules live in the kit; this file
# names the project and the one thing a ROM project has that a game does not: the post-boot RAM
# snapshot its differentials run over.
KIT  := ../../../tools/recreate_kit
GAME := tos102us

# TIER 3's NUMERATOR: the same cores, built for the 68000 and run under the same oracle, so every
# verified function carries a `recreate / original` cycle ratio and not just the original's cost.
# kit.mk owns the rules (`bench_base` in project.toml turns them on); the FLAGS are the shipped ROM
# build's own, read from the one file that states them, because a numerator measured under other
# flags is a number about a program nobody runs. Set BEFORE the include, which is where kit.mk reads
# them, including the include-path list: the ROM build and this one compile the cores against the
# same headers by construction rather than by two lists agreeing.
RECREATE := .
include atari/target.mk
BENCH_CFLAGS := $(TARGET_CFLAGS) $(TARGET_INCLUDES)
# -Wl,-q keeps the link's relocations in the ELF (not in the flat blob, which is byte-identical): a longword that holds
# an address is one a relocation wrote, so a by-value scan reads those and never an instruction's coincident bytes.
# -q also KEEPS the empty .data / .bss output sections, which the default script aligns a max page (8 KB) past the
# rodata: the kit's allocated span (`rom_bench._allocated_span`, every ALLOC section) would then claim 8 KB past the
# blob as the blob's own, where no comparison looks. -z max-page-size=4 lays them at the blob's end (size 0), as before.
BENCH_LDLIBS := $(TARGET_LDLIBS) -Wl,-q -Wl,-z,max-page-size=4

# HOW THE SUITE IS SPREAD OVER THE WORKERS (`--dist worksteal`) is test/conftest.py's, not a PYTEST_ARGS of this file:
# every override of PYTEST_ARGS (`make test PYTEST_ARGS="-n4 -k fuzz"`) would drop it, and `make guarded` has its own.

include $(KIT)/kit.mk

# ...and the one prerequisite kit.mk cannot know: the target header shadows the cores compile
# against. (`project.toml` and this makefile are kit.mk's own prerequisites of the same rule, and
# atari/target.mk is reached through this file.)
$(BENCH_ELF): $(wildcard atari/shim_include/*.h) atari/target.mk

# The snapshot is a BUILD PRODUCT, captured out of headless Hatari from the user's own ROM — which
# is why it is a make rule and not a checked-in file (the ROM is Atari's, and so is its RAM image).
# Capturing costs ~15 s of real time per run, because emulation is real time; it happens once, and
# again only when the tool that defines the stop point changes.
SNAPSHOT := build/boot_ram.bin
# The blank pre-init machine (below) — named HERE because the snapshot's rule reads it as an order-only prerequisite
# (its vet boots the ROM from it), and a rule's prerequisites are expanded where the rule is read.
PREINIT := build/preinit.bin

# WHAT THE CAPTURE REALLY DEPENDS ON, which is not include/addrs.h. tools/boot_snapshot.py parses
# that header, but it reads exactly TWO of its nine hundred constants — the machine's size and the
# vector slot the capture stops in — and every wave edits the header. A prerequisite on the whole
# file therefore re-ran 15 s of real emulation for an edit to a GEMDOS address the capture never
# looks at, and, with two agents' makes running in one tree, made them race on the capture (wave 8:
# the first one failed at $cc46 while the second was writing the file).
#
# So the prerequisite is a CONTENT STAMP of those two values, rewritten only when it differs — and
# the ROM itself, which really is an input and was not named at all.
SNAPSHOT_INPUTS := build/snapshot_inputs.txt
SNAPSHOT_CONSTANTS := ST_RAM_BYTES VECTOR_VBL
ROM_IMAGE := ../../../tools/hatari/TOS102US.img

# ---- THE STORE: WHAT A FROM-EMPTY BUILD NEED NOT MAKE AGAIN (the user's ruling (b), 2026-10-15) ----------------------------
# kept/ (gitignored, beside build/ and never under it: moving build/ aside or `make clean` leaves it) holds
#   * kept/captures/<key>/ — each Hatari capture below (the snapshot, the five pre-init machines), KEYED by the digest of
#     its own rule's prerequisites (the ROM image, the capture tools, the content stamps of the constants they read,
#     the disk it is captured with), of the workspace modules those tools import, of the Hatari that runs them and of
#     the kit's oracle — by CONTENT, so an edit of any of them is another key and the capture is made again (a `touch`
#     re-runs the recipe and is served);
#   * kept/derived/ — test/derived.py's cache (its ROOT), keyed by itself: the tree, the captures' bytes among it.
# A capture's recipe is `$(FROM_THE_STORE) || <the capture>`, then `$(INTO_THE_STORE)`: served where its key is kept,
# made where it is not, and a MADE one kept (a served one is the entry's own bytes, never copied back). The snapshot's
# is `$(FROM_THE_STORE) && <its vet> || <the capture, vetted>`: a served snapshot is vetted too, and one refused is
# captured again and replaces the entry (the vet: the snapshot's rule, below).
# THE KEY IS READ ONCE, BEFORE THE CAPTURE (into `$@.key`), and the capture is kept only if the key read again after it
# is the same: an edit to a keyed file DURING the capture (4-15 s of real time; three agents edit this tree) would
# otherwise keep a capture of the old content under the new content's key, served to every gate after (the gate-speed
# review's race). Such a capture is removed instead, so the next make captures it again.
# EACH ENTRY HAS ITS DIGEST BESIDE IT (`<entry>.sha256`, written as the entry is kept): an entry its digest does not
# match is not served but made again. Both are written to a temporary name and RENAMED into place, never written over:
# a make reading the entry meanwhile reads the whole of the old one.
# `FRESH=1` (`make gates FRESH=1`, at a band's boundary) RE-MAKES EVERYTHING FROM NOTHING, as before the store, WHATEVER
# build/ HOLDS: the captures are phony then (HATARI_CAPTURES, below), so each is made by Hatari again and REPLACES the
# kept one (the authors' runs that follow and the next gate share it), and the derivations are made into build/derived/
# — under a tree key no run made before, since no two captures are bit-identical. `FRESH=0` (or empty) is not FRESH.
# WHAT A DEFAULT GATE NO LONGER PROVES: that the suite holds over FRESH captures (README: two captures are never
# bit-identical; preinit-twice still boots all five pre-init machines again and holds the mask to them), nor that every
# kept answer is made again from nothing (each process still makes its sample of the answers again, held equal).
# A CAPTURE IS KEPT AS IT IS MADE, before any suite has run over it. The one bad class known (a snapshot whose screen
# manager is parked where no history of ours leaves it) is refused by the snapshot's vet, served or made; a capture of
# another bad class would be served red to every default gate of its key until FRESH=1 replaced it. The guard to add if
# one appears: keep the captures into the store from a GREEN gate only (the review's F4; not taken while the vet covers
# every bad class seen).
STORE := kept
CAPTURE_STORE := $(STORE)/captures
FRESH_RUN := $(filter-out 0,$(strip $(FRESH)))
# THE EMULATOR the captures run, not the script on the PATH: Homebrew's `hatari` is two lines that `exec` the app
# bundle's binary, and a key that read the script would see the install's path and version, not the program.
HATARI_ON_PATH := $(realpath $(shell command -v hatari))
HATARI := $(or $(shell sed -n 's/^exec "\([^"]*\)".*/\1/p' $(HATARI_ON_PATH) 2>/dev/null),$(HATARI_ON_PATH))
# AND ITS CONFIGURATION, which no capture tool overrides (no `-c`; HOME is kept): the user's file sets the CPU's cycle
# exactness, the floppy's speed, the fast boot — each a change to what a boot produces. Spelt with `?` for the space in
# its directory's name (a make word cannot hold one; the shell's glob and make's `wildcard` both match it). Where the
# file is not, nothing is keyed for it: Hatari then runs on its defaults.
HATARI_CONFIG := $(HOME)/Library/Application?Support/Hatari/hatari.cfg
CAPTURES_MADE_BY := ../../../tools/st_build.py ../../../tools/hatari_headless.py tools/addrs.py $(HATARI) $(ORACLE) \
                    $(if $(wildcard $(HATARI_CONFIG)),$(HATARI_CONFIG))
CAPTURE_KEY = $$({ echo '$@'; shasum -a 256 $(sort $^ $(CAPTURES_MADE_BY)); } | shasum -a 256 | cut -c1-40)
STORED_CAPTURE = $(CAPTURE_STORE)/$$(cat $@.key)/$(notdir $@)
DIGEST_OF = $$(shasum -a 256 < $(1) | cut -c1-64)
FROM_THE_STORE = echo $(CAPTURE_KEY) > $@.key && [ -z "$(FRESH_RUN)" ] && stored=$(STORED_CAPTURE) && [ -f "$$stored" ] \
	&& [ "$(call DIGEST_OF,"$$stored")" = "$$(cat "$$stored.sha256" 2>/dev/null)" ] && cp "$$stored" $@ && echo "$@: kept, $$stored"
INTO_THE_STORE = stored=$(STORED_CAPTURE) && { cmp -s $@ "$$stored" || $(KEPT_IF_STILL_ITS_KEY); }; status=$$?; rm -f $@.key; exit $$status
KEPT_IF_STILL_ITS_KEY = if [ "$$(cat $@.key)" = "$(CAPTURE_KEY)" ]; then \
	  mkdir -p "$$(dirname "$$stored")" && cp $@ "$$stored.$$$$" && echo "$(call DIGEST_OF,$@)" > "$$stored.sha256.$$$$" \
	  && mv "$$stored.$$$$" "$$stored" && mv "$$stored.sha256.$$$$" "$$stored.sha256"; \
	else rm -f $@; echo "$@: NOT KEPT, AND REMOVED — a file it is keyed by changed while it was captured" >&2; false; fi
ifneq ($(FRESH_RUN),)
export AES_DERIVED_ROOT := $(CURDIR)/build/derived
endif

.PHONY: snapshot-inputs
snapshot-inputs:
	@mkdir -p $(dir $(SNAPSHOT_INPUTS))
	@$(PY) tools/addrs.py $(SNAPSHOT_CONSTANTS) > $(SNAPSHOT_INPUTS).new
	@cmp -s $(SNAPSHOT_INPUTS).new $(SNAPSHOT_INPUTS) \
	  && rm -f $(SNAPSHOT_INPUTS).new \
	  || mv $(SNAPSHOT_INPUTS).new $(SNAPSHOT_INPUTS)

# An order-only-free dependency on the phony above: the recipe runs every make, and the FILE's
# timestamp moves only when one of the two values really changed.
$(SNAPSHOT_INPUTS): snapshot-inputs ;

# A SNAPSHOT IS VETTED BEFORE IT IS KEPT (tools/vet_snapshot.py: its screen manager parked as the ROM's boot leaves
# it, under a second). Hatari's floppy makes each boot's start-up history its own, and some captures leave the screen
# manager parked where no history of ours does (2026-10-15: test_aes_takeover red, bench/tier3.py refused). One that
# fails, or that the capture tool refuses, is captured again, up to SNAPSHOT_ATTEMPTS times; then the build stops and
# nothing is kept. The vet and what it reads are ORDER-ONLY: they decide whether a capture is kept, not what is
# captured, so they are no part of its key. A SERVED capture is vetted as well (0.6 s; it catches an entry kept before
# the vet was): one refused is captured again, and the vetted capture replaces the entry.
SNAPSHOT_ATTEMPTS := 4
VET_SNAPSHOT = $(PY) tools/vet_snapshot.py $@
CAPTURE_VETTED = for attempt in $$(seq $(SNAPSHOT_ATTEMPTS)); do \
	  $(PY) tools/boot_snapshot.py --out $@ && $(VET_SNAPSHOT) && exit 0; \
	done; rm -f $@; echo "$@: no capture of $(SNAPSHOT_ATTEMPTS) passed tools/vet_snapshot.py" >&2; exit 1

$(SNAPSHOT): tools/boot_snapshot.py $(SNAPSHOT_INPUTS) $(ROM_IMAGE) | tools/vet_snapshot.py $(PREINIT) $(CAND) $(ORACLE)
	@$(FROM_THE_STORE) && $(VET_SNAPSHOT) || ($(CAPTURE_VETTED))
	@$(INTO_THE_STORE)

.PHONY: snapshot
snapshot: $(SNAPSHOT)

# THE PRE-INIT MACHINES (tools/preinit_snapshot.py): the same machine stopped a boot earlier, at the AES's entry — what
# test/aes_boot.py boots the ROM's own gem_main from. TWO, each four seconds of Hatari, once: with the snapshot's blank
# floppy in the drive (the desk's machine), and with the test accessories' (tools/accessory_disk.py) in it FROM POWER-ON
# (the accessory machine: GEMDOS's cache and the driver's record are then that disk's own, nothing swapped in).
# Build products of their OWN: the snapshot above, its rule and everything derived from it are untouched, and their
# names are outside every pattern of test/derived.py's tree key, so capturing them moves no kept derivation —
# test/aes_boot.py's are keyed by their CONTENT. The suites ask for them as they ask for the snapshot: a test that
# needs one fails on a missing file, it does not skip.
#
# THEIR OWN CONTENT STAMP of the header constants the tool reads, made as the snapshot's is (a word added to
# SNAPSHOT_CONSTANTS would capture the snapshot again, which this must never do).
PREINIT_ACC := build/preinit_acc.bin
ACC_DISK := build/acc/ACCDISK.ST
PREINIT_INPUTS := build/preinit_inputs.txt
PREINIT_CONSTANTS := ST_RAM_BYTES AES_ROM_GEM_ENTRY SR_SUPERVISOR SHIFTER_PALETTE SHIFTER_PALETTE_ENTRIES SHIFTER_RESOLUTION
PREINIT_TOOL := tools/preinit_snapshot.py tools/boot_snapshot.py

.PHONY: preinit-inputs
preinit-inputs:
	@mkdir -p $(dir $(PREINIT_INPUTS))
	@$(PY) tools/addrs.py $(PREINIT_CONSTANTS) > $(PREINIT_INPUTS).new
	@cmp -s $(PREINIT_INPUTS).new $(PREINIT_INPUTS) \
	  && rm -f $(PREINIT_INPUTS).new \
	  || mv $(PREINIT_INPUTS).new $(PREINIT_INPUTS)

$(PREINIT_INPUTS): preinit-inputs ;

$(PREINIT): $(PREINIT_TOOL) $(PREINIT_INPUTS) $(ROM_IMAGE)
	@$(FROM_THE_STORE) || $(PY) tools/preinit_snapshot.py --out $@
	@$(INTO_THE_STORE)

$(ACC_DISK): tools/accessory_disk.py test/acc/testacc.S test/acc/acc.ld atari/mkprg.py include/gemdos/pexec_load.h
	$(PY) tools/accessory_disk.py --out $@

$(PREINIT_ACC): $(PREINIT_TOOL) $(PREINIT_INPUTS) $(ROM_IMAGE) $(ACC_DISK)
	@$(FROM_THE_STORE) || $(PY) tools/preinit_snapshot.py --disk $(ACC_DISK) --work build/preinit_acc_snapshot --out $@
	@$(INTO_THE_STORE)

# THE SEVEN-ACCESSORY PRE-INIT MACHINE (band 5 wave 3): a THIRD capture, with seven test accessories in the drive from
# power-on — one more than the loader takes — for the loader's at-most-six arm, five allocated PDs and the EVB supply
# run out. Its own disk, its own scratch directory, four more seconds of Hatari, once. NOT among REGISTRY_READS: no
# registered row is made from it (the registry's import does not read the file), so only the suites ask for it.
PREINIT_ACC7 := build/preinit_acc7.bin
ACC7_DISK := build/acc/ACC7DISK.ST

$(ACC7_DISK): tools/accessory_disk.py test/acc/testacc.S test/acc/acc.ld atari/mkprg.py include/gemdos/pexec_load.h
	$(PY) tools/accessory_disk.py --seven --out $@

$(PREINIT_ACC7): $(PREINIT_TOOL) $(PREINIT_INPUTS) $(ROM_IMAGE) $(ACC7_DISK)
	@$(FROM_THE_STORE) || $(PY) tools/preinit_snapshot.py --disk $(ACC7_DISK) --work build/preinit_acc7_snapshot --out $@
	@$(INTO_THE_STORE)

# THE DESKTOP.INF PRE-INIT MACHINE (band 5 wave 4, ruling W4-R7): a FOURTH capture, with the blank disk plus the ROM's
# own default DESKTOP.INF in the drive from power-on and no accessory — what the `#E` reader's FILE arm, its `#E`
# parse and app_reschange in place are booted over, and (its view pair patched in the image) a drive window whose
# items are drawn through ub_trampoline. Its own disk, its own scratch directory, four more seconds of Hatari, once.
# The disk needs the ROM image (the text is cut out of it). AMONG REGISTRY_READS since slice B registered rows made of it.
PREINIT_INF := build/preinit_inf.bin
INF_DISK := build/acc/INFDISK.ST

$(INF_DISK): tools/accessory_disk.py $(ROM_IMAGE)
	$(PY) tools/accessory_disk.py --inf --out $@

$(PREINIT_INF): $(PREINIT_TOOL) $(PREINIT_INPUTS) $(ROM_IMAGE) $(INF_DISK)
	@$(FROM_THE_STORE) || $(PY) tools/preinit_snapshot.py --disk $(INF_DISK) --work build/preinit_inf_snapshot --out $@
	@$(INTO_THE_STORE)

# ---- BEGIN band 6 wave 0, slice H: THE FILES PRE-INIT MACHINE (ruling W6-R10) — a FIFTH capture -------------------------------
# With the files disk in the drive from power-on (tools/accessory_disk.py --files: the ROM's default DESKTOP.INF, a text
# longer than the viewer's page, a program and the folder AUTO with a file in it; no accessory): what the desk's own
# acts — a file shown, a folder opened, a copy, a delete — are continued over (test/aes_desk.py). Its own disk, its
# own scratch directory, four more seconds of Hatari, once. AMONG REGISTRY_READS since band 6 slice F1: the flipped desk
# routines' rows are made at arrivals over it.
PREINIT_FILES := build/preinit_files.bin
FILES_DISK := build/acc/FILESDISK.ST

$(FILES_DISK): tools/accessory_disk.py test/acc/testacc.S test/acc/acc.ld atari/mkprg.py include/gemdos/pexec_load.h $(ROM_IMAGE)
	$(PY) tools/accessory_disk.py --files --out $@

$(PREINIT_FILES): $(PREINIT_TOOL) $(PREINIT_INPUTS) $(ROM_IMAGE) $(FILES_DISK)
	@$(FROM_THE_STORE) || $(PY) tools/preinit_snapshot.py --disk $(FILES_DISK) --work build/preinit_files_snapshot --out $@
	@$(INTO_THE_STORE)

.PHONY: preinit-files
preinit-files: $(PREINIT_FILES)
test guarded gates: $(PREINIT_FILES)
preinit-twice: $(FILES_DISK)
# ---- END band 6 wave 0, slice H -----------------------------------------------------------------------------------------------

# ---- BEGIN boot B0: THE MID-BOOT MACHINE (ruling D8) — a SEVENTH capture ----------------------------------------------------
# The same machine and blank floppy as the snapshot's, stopped at the BIOS's `tst.w _cmdload` ($fc047a,
# tools/midboot_snapshot.py): the start of the boot's last slice, [$fc047a, gem_entry), whose end is the pre-init machine
# (test/boot.py). Its own scratch directory, a few seconds of Hatari, once; kept and served like the others, made again
# under FRESH. NOT among REGISTRY_READS: no registered row is made from it, so only the suites ask for it.
# ITS OWN CONTENT STAMP: the pre-init constants (the method's: preinit_snapshot is imported) and ROM_BASE, which this
# tool reads to find its stop's instruction in the ROM image.
MIDBOOT := build/midboot.bin
MIDBOOT_INPUTS := build/midboot_inputs.txt
MIDBOOT_CONSTANTS := $(PREINIT_CONSTANTS) ROM_BASE
MIDBOOT_TOOL := tools/midboot_snapshot.py $(PREINIT_TOOL)

.PHONY: midboot-inputs
midboot-inputs:
	@mkdir -p $(dir $(MIDBOOT_INPUTS))
	@$(PY) tools/addrs.py $(MIDBOOT_CONSTANTS) > $(MIDBOOT_INPUTS).new
	@cmp -s $(MIDBOOT_INPUTS).new $(MIDBOOT_INPUTS) \
	  && rm -f $(MIDBOOT_INPUTS).new \
	  || mv $(MIDBOOT_INPUTS).new $(MIDBOOT_INPUTS)

$(MIDBOOT_INPUTS): midboot-inputs ;

$(MIDBOOT): $(MIDBOOT_TOOL) $(MIDBOOT_INPUTS) $(ROM_IMAGE)
	@$(FROM_THE_STORE) || $(PY) tools/midboot_snapshot.py --work build/midboot_snapshot --out $@
	@$(INTO_THE_STORE)

# ITS MASK HELD TO TWO FRESH CAPTURES (`make midboot-twice`, a prerequisite of `gates` as preinit-twice is): into a
# directory of its own, never over the capture the suites read; `--twice` exits non-zero and names every unmasked byte.
MIDBOOT_TWICE_DIR := build/midboot_twice

.PHONY: midboot midboot-twice
midboot: $(MIDBOOT)
midboot-twice: $(MIDBOOT_TOOL) $(MIDBOOT_INPUTS) $(ROM_IMAGE)
	@mkdir -p $(MIDBOOT_TWICE_DIR)
	$(PY) tools/midboot_snapshot.py --twice --work $(MIDBOOT_TWICE_DIR)/work --out $(MIDBOOT_TWICE_DIR)/midboot.bin

test guarded gates: $(MIDBOOT)
gates: midboot-twice
# ---- END boot B0 --------------------------------------------------------------------------------------------------------------

# EVERY HATARI CAPTURE, made again under FRESH whatever build/ holds (THE STORE, above): phony then, so make runs each
# recipe, and the recipe serves nothing.
HATARI_CAPTURES = $(SNAPSHOT) $(PREINIT) $(PREINIT_ACC) $(PREINIT_ACC7) $(PREINIT_INF) $(PREINIT_FILES) $(MIDBOOT)
ifneq ($(FRESH_RUN),)
.PHONY: $(HATARI_CAPTURES)
endif

.PHONY: preinit preinit-acc preinit-acc7 preinit-inf
preinit: $(PREINIT)
preinit-acc: $(PREINIT_ACC)
preinit-acc7: $(PREINIT_ACC7)
preinit-inf: $(PREINIT_INF)

# THE MASK HELD TO THE CAPTURES (`make preinit-twice`): each of the five machines booted TWICE MORE, into a directory of
# its own — never over a capture above, which the suites and the registry read — and the two machines held equal
# outside `preinit_snapshot.MASK`, registers and palette included (`--twice` exits non-zero and names every unmasked
# byte). A prerequisite of `gates` alone: `make test` stays the suites.
# THE FIVE PAIRS RUN SIDE BY SIDE, each into its own directory, log and status (the `gates` recipe's arrangement): a
# capture is four seconds of REAL TIME in Hatari, not of CPU, so five at once take one pair's wall — measured 8-9 s
# against 40 s in turn, every verdict "identical" (gate-speed pass, 2026-10-15). Each log is printed after, in turn.
PREINIT_TWICE_DIR := build/preinit_twice
PREINIT_TWICE := $(PY) tools/preinit_snapshot.py --twice
TWICE_RAN = > $(PREINIT_TWICE_DIR)/$(1).log 2>&1; echo $$? > $(PREINIT_TWICE_DIR)/$(1).status
TWICE_PAIRS := blank acc acc7 inf files

.PHONY: preinit-twice
preinit-twice: $(PREINIT_TOOL) $(PREINIT_INPUTS) $(ROM_IMAGE) $(ACC_DISK) $(ACC7_DISK) $(INF_DISK)
	@mkdir -p $(PREINIT_TWICE_DIR) && rm -f $(PREINIT_TWICE_DIR)/*.status
	@( $(PREINIT_TWICE) --work $(PREINIT_TWICE_DIR)/blank --out $(PREINIT_TWICE_DIR)/blank.bin $(call TWICE_RAN,blank) ) & \
	 ( $(PREINIT_TWICE) --disk $(ACC_DISK) --work $(PREINIT_TWICE_DIR)/acc --out $(PREINIT_TWICE_DIR)/acc.bin $(call TWICE_RAN,acc) ) & \
	 ( $(PREINIT_TWICE) --disk $(ACC7_DISK) --work $(PREINIT_TWICE_DIR)/acc7 --out $(PREINIT_TWICE_DIR)/acc7.bin $(call TWICE_RAN,acc7) ) & \
	 ( $(PREINIT_TWICE) --disk $(INF_DISK) --work $(PREINIT_TWICE_DIR)/inf --out $(PREINIT_TWICE_DIR)/inf.bin $(call TWICE_RAN,inf) ) & \
	 ( $(PREINIT_TWICE) --disk $(FILES_DISK) --work $(PREINIT_TWICE_DIR)/files --out $(PREINIT_TWICE_DIR)/files.bin $(call TWICE_RAN,files) ) & \
	 wait
	@failed=0; for pair in $(TWICE_PAIRS); do \
	   echo "== preinit-twice $$pair: exit status $$(cat $(PREINIT_TWICE_DIR)/$$pair.status)"; \
	   cat $(PREINIT_TWICE_DIR)/$$pair.log; \
	   [ "$$(cat $(PREINIT_TWICE_DIR)/$$pair.status)" = 0 ] || failed=1; \
	 done; exit $$failed

gates: preinit-twice

test guarded gates: $(PREINIT) $(PREINIT_ACC) $(PREINIT_ACC7) $(PREINIT_INF)
# ...AND SO DOES EVERY TARGET WHOSE RECIPE IMPORTS THE REGISTRY (`test_boot_snapshot`: bench/shipped_glue.py,
# test/derived.py, bench/tier3.py): the screen manager's rows are registered FROM those machines (an arrival is the
# ROM's own run over one), so the import reads both files — and `gates`' own prerequisites above come AFTER its
# recipe rule's, whose first leaf is `shipped-glue`. Named once, used by the three rules below
# (`test/test_makefile.py` holds that no importer of the registry is without them).
# ...AND THE FOURTH SINCE BAND 5 WAVE 4's SLICE B: the build's own start-up is priced over the DESKTOP.INF machine too
# (`test/aes_ourboot.py`: the reader's file arm), so the registry's import reads that capture.
# ...AND THE FIFTH SINCE BAND 6 SLICE F1: units O's and D's rows are cases at the hands' arrivals, some over the files
# machine (`test/test_desk_leaves.py`, `test_desk_bind.py`), so the registry's import reads that capture too.
REGISTRY_READS := $(SNAPSHOT) $(PREINIT) $(PREINIT_ACC) $(PREINIT_INF) $(PREINIT_FILES)

# TIER 3's table: every verified function's `recreate / original` cycle ratio. It runs the ORIGINAL
# too, so it needs the snapshot exactly as the suites do; `bench/tier3.py` exits non-zero on a row
# the gate refuses or a verified case nobody priced, and `test/test_tier3.py` is the same registry
# run by `make test`.
#
# THE TABLE IS A FILE AND ONLY THE PRINTING IS PHONY, which is what lets STATUS.md's Tier 3 column be
# PINNED against it (`test/test_status.py`): a ledger quoting numbers nothing re-derives is the shape
# that goes stale, and a target with no file has nothing to read. Its prerequisites are every input
# of the measurement — the blob, both .so files, the snapshot, the registry, and `test/` because the
# ROWS are `test_boot_snapshot.VERIFIED_CASES` (see bench/tier3.py).
BENCH_TABLE := $(BENCH_DIR)/tier3.txt

# THE SHIPPED CONFIGURATION — Tier 3's SECOND blob, for the C that calls a transcribed core. A shipped ROM
# links a routine's `.S` in place of its C twin (`include/transcribed.h`), so the C that calls one
# reaches the ROM's instructions through glue; $(BENCH_ELF) links the C twins beside the `.S` and would
# price every such caller with the twin's cycles in it. This blob is the same sources built the way the
# ROM build will be (`-ffunction-sections`, atari/target.mk), with every transcribed core WEAK
# (`TRANSCRIBED_CORES_WEAK`, the header says why it is the source's attribute) and a GENERATED thunk of
# the same name linked beside it (`bench/shipped_glue.py`): each call lands in the thunk, and the thunk
# enters the `.S`. `bench/tier3.py` measures every row whose C reaches a transcribed core on this blob
# (legend `through`), which is also the glue's own differential.
#
# The glue is regenerated every make and REWRITTEN only when its text changes (`snapshot-inputs`'s
# arrangement): it is derived from test/*.py, and a dependency on those would relink the blob for every
# edit to a battery.
SHIPPED_DIR    := build/bench_shipped
SHIPPED_ELF    := $(SHIPPED_DIR)/bench.elf
SHIPPED_BIN    := $(SHIPPED_DIR)/bench.bin
SHIPPED_GLUE   := $(SHIPPED_DIR)/glue.S
SHIPPED_OBJ    := $(SHIPPED_DIR)/obj
SHIPPED_CFLAGS := $(BENCH_CFLAGS) -ffunction-sections -DTRANSCRIBED_CORES_WEAK
# The per-source compiles are independent, so they run side by side: one `m68k-elf-gcc` per source.
SHIPPED_JOBS   := 8

.PHONY: shipped-glue
shipped-glue: $(CAND) $(ORACLE) $(REGISTRY_READS)
shipped-glue: | derived
	@$(PY) bench/shipped_glue.py $(SHIPPED_GLUE)

$(SHIPPED_GLUE): shipped-glue ;

$(SHIPPED_ELF): $(BENCH_SRC) $(SHIPPED_GLUE) $(PROJECT_HEADERS) \
                $(wildcard $(KIT)/include/*.h) $(wildcard atari/shim_include/*.h) atari/target.mk \
                $(KIT)/kit.mk $(KIT)/rom_bench.py $(PROJECT_CONFIG) $(PROJECT_MAKEFILE)
	rm -rf $(SHIPPED_OBJ) && mkdir -p $(SHIPPED_OBJ)
	printf '%s\n' $(BENCH_SRC) | xargs -P $(SHIPPED_JOBS) -n 1 sh -c \
	  'm68k-elf-gcc $(SHIPPED_CFLAGS) -c "$$0" -o $(SHIPPED_OBJ)/$$(echo "$$0" | tr ./ __).o'
	m68k-elf-gcc $(SHIPPED_CFLAGS) -Wl,--build-id=none -Wl,-e0 -Wl,-Ttext=$(BENCH_BASE) \
	  $(SHIPPED_OBJ)/*.o $(SHIPPED_GLUE) $(BENCH_LDLIBS) -o $@

$(SHIPPED_BIN): $(SHIPPED_ELF)
	m68k-elf-objcopy -O binary $(SHIPPED_ELF) $(SHIPPED_BIN)

# THE BOOT'S HEAD (boot B1; rulings D7 "Byte-transcribed .S" and "Own link rule", 2026-10-29) — `[$fc0030, $fc02cc)`,
# hand 68000 that runs before any RAM is its own, so it cannot lie in RAM: it is LAID over a copy of the image's ROM
# window at `HEAD_LAID_AT` (`include/boot/head.h`, the one spelling; ruling "ROM-window overlay") and LINKED THERE, by
# this rule alone. Its source is `src/boot/head/head.S`, one directory below kit.mk's `src/*/*.S` sweep, so neither
# blob above links it and no symbol of theirs moves. `test/boot_head.py` reads the flat bytes and the ELF's symbols.
BOOTHEAD_DIR     := build/boothead
BOOTHEAD_ELF     := $(BOOTHEAD_DIR)/head.elf
BOOTHEAD_BIN     := $(BOOTHEAD_DIR)/head.bin
BOOTHEAD_SRC     := src/boot/head/head.S
# A link address read out of its header — `#define <name> 0x...` — by the one `sed` the boot's own link rules share.
laid_at = $(shell sed -n 's/^\#define $(1)[[:space:]]*\(0x[0-9a-fA-F]*\).*/\1/p' $(2))
BOOTHEAD_LAID_AT := $(call laid_at,HEAD_LAID_AT,include/boot/head.h)
ifeq ($(BOOTHEAD_LAID_AT),)
$(error include/boot/head.h defines no HEAD_LAID_AT — the boot head's link address is read from there and nowhere else)
endif

$(BOOTHEAD_ELF): $(BOOTHEAD_SRC) $(PROJECT_HEADERS) atari/target.mk $(PROJECT_MAKEFILE)
	@mkdir -p $(BOOTHEAD_DIR)
	m68k-elf-gcc $(BENCH_CFLAGS) -Wl,--build-id=none -Wl,-e0 -Wl,-Ttext=$(BOOTHEAD_LAID_AT) $(BOOTHEAD_SRC) -o $@

$(BOOTHEAD_BIN): $(BOOTHEAD_ELF)
	m68k-elf-objcopy -O binary $(BOOTHEAD_ELF) $(BOOTHEAD_BIN)

.PHONY: boothead
boothead: $(BOOTHEAD_BIN)
test guarded gates: $(BOOTHEAD_BIN)

# THE BOOT'S LAST SLICE (boot B4; rulings R-B4-1 "Byte-transcribed .S", "ROM-window overlay" and "Own link rule") — the
# launch and the AUTO runner, [$fc047a, gem_entry). WHAT SHIPS is `src/boot/launch/launch.S`, the ROM's own bytes, LAID
# over a copy of the image's ROM window at `LAUNCH_LAID_AT` and LINKED THERE; ITS C TWIN (`launch.c` + `launch_entry.S`,
# the `src/bios/isr.S` precedent) is linked at `LAUNCH_TWIN_LAID_AT` (`include/boot/launch.h`, the one spelling of both)
# and held against the ROM, priced by nothing. Neither can lie in RAM: an AUTO program's Pexec(0) clears the whole TPA
# while the runner that called it still runs. Both lie one directory below kit.mk's `src/*/*` sweeps, so no blob above
# links either and no symbol of theirs moves. THE TWIN'S OWN FLAGS: BENCH_CFLAGS with D3-D7 and A3-A6 FIXED — the BIOS
# frames those registers in RAM on every disk call GEMDOS makes for its traps, so the C must hold them as the ROM's
# leaves them (`launch.c`'s header). `test/boot_launch.py` reads the flat bytes and the ELFs' symbols.
BOOTLAUNCH_DIR      := build/bootlaunch
BOOTLAUNCH_ELF      := $(BOOTLAUNCH_DIR)/launch.elf
BOOTLAUNCH_BIN      := $(BOOTLAUNCH_DIR)/launch.bin
BOOTLAUNCH_SRC      := src/boot/launch/launch.S
BOOTLAUNCH_TWIN_ELF := $(BOOTLAUNCH_DIR)/twin.elf
BOOTLAUNCH_TWIN_BIN := $(BOOTLAUNCH_DIR)/twin.bin
BOOTLAUNCH_TWIN_SRC := src/boot/launch/launch_entry.S src/boot/launch/launch.c
BOOTLAUNCH_TWIN_CFLAGS := $(BENCH_CFLAGS) $(foreach register,d3 d4 d5 d6 d7 a3 a4 a5 a6,-ffixed-$(register))
BOOTLAUNCH_LAID_AT      := $(call laid_at,LAUNCH_LAID_AT,include/boot/launch.h)
BOOTLAUNCH_TWIN_LAID_AT := $(call laid_at,LAUNCH_TWIN_LAID_AT,include/boot/launch.h)
ifeq ($(BOOTLAUNCH_LAID_AT),)
$(error include/boot/launch.h defines no LAUNCH_LAID_AT — the boot launch's link address is read from there and nowhere else)
endif
ifeq ($(BOOTLAUNCH_TWIN_LAID_AT),)
$(error include/boot/launch.h defines no LAUNCH_TWIN_LAID_AT — the C twin's link address is read from there and nowhere else)
endif

$(BOOTLAUNCH_ELF): $(BOOTLAUNCH_SRC) $(PROJECT_HEADERS) atari/target.mk $(PROJECT_MAKEFILE)
	@mkdir -p $(BOOTLAUNCH_DIR)
	m68k-elf-gcc $(BENCH_CFLAGS) -Wl,--build-id=none -Wl,-e0 -Wl,-Ttext=$(BOOTLAUNCH_LAID_AT) $(BOOTLAUNCH_SRC) -o $@

$(BOOTLAUNCH_TWIN_ELF): $(BOOTLAUNCH_TWIN_SRC) $(PROJECT_HEADERS) atari/target.mk $(PROJECT_MAKEFILE)
	@mkdir -p $(BOOTLAUNCH_DIR)
	m68k-elf-gcc $(BOOTLAUNCH_TWIN_CFLAGS) -Wl,--build-id=none -Wl,-e0 -Wl,-Ttext=$(BOOTLAUNCH_TWIN_LAID_AT) $(BOOTLAUNCH_TWIN_SRC) -o $@

$(BOOTLAUNCH_DIR)/%.bin: $(BOOTLAUNCH_DIR)/%.elf
	m68k-elf-objcopy -O binary $< $@

.PHONY: bootlaunch
bootlaunch: $(BOOTLAUNCH_BIN) $(BOOTLAUNCH_TWIN_BIN)
test guarded gates: $(BOOTLAUNCH_BIN) $(BOOTLAUNCH_TWIN_BIN)

# THE BOOT'S DISPLAY SLICE (boot B5; rulings "ROM-window overlay" and "Own link rule") — [$fc03e0, $fc0452) in C,
# `src/boot/display/display.c`, LAID over a copy of the image's ROM window at `DISPLAY_LAID_AT` (`include/boot/display.h`,
# the one spelling) and LINKED THERE, by this rule alone, one directory below kit.mk's `src/*/*` sweeps (no blob above
# links it, no symbol of theirs moves). ITS OWN FLAGS: BENCH_CFLAGS with EVERY CALLEE-SAVED REGISTER FIXED, D2-D7 and
# A2-A6 — the ROM's routines the slice calls clobber them, and the ROM's slice hands its continuation what they leave
# (`display.c`'s header). `test/boot_display.py` reads the flat bytes and the ELF's symbols.
BOOTDISPLAY_DIR    := build/bootdisplay
BOOTDISPLAY_ELF    := $(BOOTDISPLAY_DIR)/display.elf
BOOTDISPLAY_BIN    := $(BOOTDISPLAY_DIR)/display.bin
BOOTDISPLAY_SRC    := src/boot/display/display.c
BOOTDISPLAY_CFLAGS := $(BENCH_CFLAGS) $(foreach register,d2 d3 d4 d5 d6 d7 a2 a3 a4 a5 a6,-ffixed-$(register))
BOOTDISPLAY_LAID_AT := $(call laid_at,DISPLAY_LAID_AT,include/boot/display.h)
ifeq ($(BOOTDISPLAY_LAID_AT),)
$(error include/boot/display.h defines no DISPLAY_LAID_AT — the boot display's link address is read from there and nowhere else)
endif

$(BOOTDISPLAY_ELF): $(BOOTDISPLAY_SRC) $(PROJECT_HEADERS) atari/target.mk $(PROJECT_MAKEFILE)
	@mkdir -p $(BOOTDISPLAY_DIR)
	m68k-elf-gcc $(BOOTDISPLAY_CFLAGS) -Wl,--build-id=none -Wl,-e0 -Wl,-Ttext=$(BOOTDISPLAY_LAID_AT) $(BOOTDISPLAY_SRC) -o $@

$(BOOTDISPLAY_BIN): $(BOOTDISPLAY_ELF)
	m68k-elf-objcopy -O binary $(BOOTDISPLAY_ELF) $(BOOTDISPLAY_BIN)

.PHONY: bootdisplay
bootdisplay: $(BOOTDISPLAY_BIN)
test guarded gates: $(BOOTDISPLAY_BIN)

# THE BOOT'S LATE SLICE (boot B6; rulings "ROM-window overlay" and "Own link rule") — [$fc0452, $fc047a) in C,
# `src/boot/late/late.c`, LAID over a copy of the image's ROM window at `LATE_LAID_AT` (`include/boot/late.h`, the one
# spelling) and LINKED THERE, by this rule alone, as B5's display is. ITS OWN FLAGS: BENCH_CFLAGS with EVERY
# CALLEE-SAVED REGISTER FIXED, D2-D7 and A2-A6 — the ROM's routines the slice calls clobber them, and the ROM's slice
# hands its continuation what they leave (`late.c`'s header). AND NO NULL PAGE: the C reaches the system variables at
# their own addresses (`late.c`'s `ram`), and GCC takes every constant address below its min-pagesize (4 KB) for an
# offset off a null pointer (`-Wstringop-overflow`: "writing 4 bytes into a region of size 0" at `_bufl`, measured).
# `test/boot_late.py` reads the flat bytes and the ELF's symbols.
BOOTLATE_DIR    := build/bootlate
BOOTLATE_ELF    := $(BOOTLATE_DIR)/late.elf
BOOTLATE_BIN    := $(BOOTLATE_DIR)/late.bin
BOOTLATE_SRC    := src/boot/late/late.c
BOOTLATE_CFLAGS := $(BENCH_CFLAGS) $(foreach register,d2 d3 d4 d5 d6 d7 a2 a3 a4 a5 a6,-ffixed-$(register)) \
                   --param=min-pagesize=0
BOOTLATE_LAID_AT := $(call laid_at,LATE_LAID_AT,include/boot/late.h)
ifeq ($(BOOTLATE_LAID_AT),)
$(error include/boot/late.h defines no LATE_LAID_AT — the boot's late slice's link address is read from there and nowhere else)
endif

$(BOOTLATE_ELF): $(BOOTLATE_SRC) $(PROJECT_HEADERS) atari/target.mk $(PROJECT_MAKEFILE)
	@mkdir -p $(BOOTLATE_DIR)
	m68k-elf-gcc $(BOOTLATE_CFLAGS) -Wl,--build-id=none -Wl,-e0 -Wl,-Ttext=$(BOOTLATE_LAID_AT) $(BOOTLATE_SRC) -o $@

$(BOOTLATE_BIN): $(BOOTLATE_ELF)
	m68k-elf-objcopy -O binary $(BOOTLATE_ELF) $(BOOTLATE_BIN)

.PHONY: bootlate
bootlate: $(BOOTLATE_BIN)
test guarded gates: $(BOOTLATE_BIN)

# THE FLOPPY'S LOWER DRIVER (D4 phase P4; rulings "ROM-window overlay", "Own link rule", R-P4-2 "Jump at ROM entries") —
# `src/boot/floppy/floppy.c` and its glue `floppy_entry.S`, LAID over a copy of the image's ROM window at `FLOPPY_LAID_AT`
# (`include/boot/floppy.h`, the one spelling) and LINKED THERE by this rule alone, as B6's late slice is; the jump at each
# ported ROM entry is laid by the harness (`test/boot_floppy.py`). ITS OWN FLAGS: the ROM's register contract made the
# compiler's — D1 / D2 (port A's bytes), D6 / D7 (the command and the status), A1 (the record) and A5 (the DMA's mode
# register) are the file's GLOBAL REGISTERS; A2 and A6 never touched; D3-D5 / A3-A4 CALL-USED, the glue saving the
# caller's at $a28 — so GCC saves no register on the stack, spilling one long (the chain's 29 bytes, `floppy.c`'s
# header); no function address held in a register (`-fno-function-cse`: GCC kept them in stack slots); no null page
# (`late.c`'s reason).
BOOTFLOPPY_DIR    := build/bootfloppy
BOOTFLOPPY_ELF    := $(BOOTFLOPPY_DIR)/floppy.elf
BOOTFLOPPY_BIN    := $(BOOTFLOPPY_DIR)/floppy.bin
BOOTFLOPPY_SRC    := src/boot/floppy/floppy_entry.S src/boot/floppy/floppy.c
BOOTFLOPPY_CFLAGS := $(BENCH_CFLAGS) $(foreach register,d1 d2 d6 d7 a1 a2 a5 a6,-ffixed-$(register)) \
                     $(foreach register,d3 d4 d5 a3 a4,-fcall-used-$(register)) -fno-function-cse --param=min-pagesize=0
BOOTFLOPPY_LAID_AT := $(call laid_at,FLOPPY_LAID_AT,include/boot/floppy.h)
ifeq ($(BOOTFLOPPY_LAID_AT),)
$(error include/boot/floppy.h defines no FLOPPY_LAID_AT — the floppy driver's link address is read from there and nowhere else)
endif
# ...AND THE UPPER DRIVER (D4 UD1, `upper.c`), its own object under its own flags, LINKED LAST (the lower driver's every
# address stays where R-P4-5's and R-P5a-1's dead frames hold its returns): D1-D7 / A1-A6 FIXED — D2 / A2 flow through,
# D1 and A1 too (the lower driver's leftovers, which the ROM's upper never writes: an executable boot sector's code is
# entered with D1, and B6's end holds A1), D3-D5 / A3-A5 stay the caller's at every lower call, D6 / D7 / A6 are the
# ROM's frame's — so GCC saves no register, and
# `-Wframe-larger-than=0` refuses a spill: the C never moves SP, which its ENTER idiom sets to the ROM's (`upper.c`).
BOOTFLOPPY_UPPER_SRC    := src/boot/floppy/upper.c
BOOTFLOPPY_UPPER_OBJ    := $(BOOTFLOPPY_DIR)/upper.o
BOOTFLOPPY_UPPER_CFLAGS := $(BENCH_CFLAGS) $(foreach register,d1 d2 d3 d4 d5 d6 d7 a1 a2 a3 a4 a5 a6,-ffixed-$(register)) \
                           -Wframe-larger-than=0 --param=min-pagesize=0

$(BOOTFLOPPY_UPPER_OBJ): $(BOOTFLOPPY_UPPER_SRC) $(PROJECT_HEADERS) atari/target.mk $(PROJECT_MAKEFILE)
	@mkdir -p $(BOOTFLOPPY_DIR)
	m68k-elf-gcc $(BOOTFLOPPY_UPPER_CFLAGS) -c $(BOOTFLOPPY_UPPER_SRC) -o $@

$(BOOTFLOPPY_ELF): $(BOOTFLOPPY_SRC) $(BOOTFLOPPY_UPPER_OBJ) $(PROJECT_HEADERS) atari/target.mk $(PROJECT_MAKEFILE)
	@mkdir -p $(BOOTFLOPPY_DIR)
	m68k-elf-gcc $(BOOTFLOPPY_CFLAGS) -Wl,--build-id=none -Wl,-e0 -Wl,-Ttext=$(BOOTFLOPPY_LAID_AT) $(BOOTFLOPPY_SRC) \
	    $(BOOTFLOPPY_UPPER_OBJ) -o $@

$(BOOTFLOPPY_BIN): $(BOOTFLOPPY_ELF)
	m68k-elf-objcopy -O binary $(BOOTFLOPPY_ELF) $(BOOTFLOPPY_BIN)

.PHONY: bootfloppy
bootfloppy: $(BOOTFLOPPY_BIN)
test guarded gates: $(BOOTFLOPPY_BIN)

# THE BX PRODUCT (boot BX1a; rulings R-BX1-5 "its own link rule", R-BX1-6) — the rest of the BIOS / XBIOS in the ROM-entry
# form (R-UD-14), `src/bios/bx/`, LAID over a copy of the image's ROM window at `BX_LAID_AT` (`include/bios/bx.h`, the one
# spelling) and LINKED THERE by this rule alone; the jump at each ported ROM entry is laid by the harness (`test/bx.py`).
# Its sources lie one directory below kit.mk's sweeps (no host twin, R-BX1-6). ITS FLAGS: the form's guard — no spill, the C
# never moves SP (`-Wframe-larger-than=0`) — and no null page (`late.c`'s reason); each port's fixed registers are its own:
# BX1b's three (Bconin AUX: / PRT:, `$fc21c2`) leave D1-D7 / A1-A6 as the ROM's callees and own instructions leave them, so
# all of those are fixed — GCC has D0 and A0, the ROM's own scratch pair (`bx.c`). BX4a's clock ships as the ROM's bytes
# (`rtc.S`, R-BX4a-4), and so does PB3's scr_dump default (`scrdump.S`, R-PB3-2); THEIR C TWIN (`bx.c` under BX_RTC_C_TWIN
# and BX_SCRDUMP_C_TWIN, in place of the two `.S`) is linked alone at the same address (the two are never laid together) as
# `twin.elf`, held to the same rows by `test/bx.py`, priced by nothing (B4's way).
BX_DIR       := build/bx
BX_ELF       := $(BX_DIR)/bx.elf
BX_BIN       := $(BX_DIR)/bx.bin
BX_SRC       := src/bios/bx/probe.S src/bios/bx/bx.c src/bios/bx/rtc.S src/bios/bx/scrdump.S src/bios/bx/rs232.S \
             src/bios/bx/crash.S src/bios/bx/bombs.c
# PB2's Prtblk (R-PB-1): its own translation unit at the target ABI — a frame allowed, the callee-saved registers saved —
# with D1 / D2 / A0 / A1 / A2 FIXED (R-PB2-1), so each is what the ROM's callees or caller leave; compiled alone and linked
# into both products (the twin replaces the clock's, the default's, the RS-232 handlers' and the bombs' `.S`, not Prtblk).
# BX7's drawer (`bombs.c`, R-BX7-4) is C in both products: its own translation unit, clear of `bx.c`'s global register
# variables, which leave its register-exact locals nothing to allocate.
BX_PRTBLK_SRC := src/bios/bx/prtblk.c
BX_PRTBLK_OBJ := $(BX_DIR)/prtblk.o
BX_PRTBLK_CFLAGS := $(BENCH_CFLAGS) --param=min-pagesize=0 $(foreach register,d1 d2 a0 a1 a2,-ffixed-$(register))
BX_TWIN_ELF  := $(BX_DIR)/twin.elf
BX_TWIN_BIN  := $(BX_DIR)/twin.bin
BX_TWIN_SRC  := src/bios/bx/probe.S src/bios/bx/bx.c src/bios/bx/bombs.c
BX_CFLAGS    := $(BENCH_CFLAGS) -Wframe-larger-than=0 --param=min-pagesize=0 \
                $(foreach register,d1 d2 d3 d4 d5 d6 d7 a1 a2 a3 a4 a5 a6,-ffixed-$(register))
BX_LAID_AT   := $(call laid_at,BX_LAID_AT,include/bios/bx.h)
ifeq ($(BX_LAID_AT),)
$(error include/bios/bx.h defines no BX_LAID_AT — the BX product's link address is read from there and nowhere else)
endif

$(BX_PRTBLK_OBJ): $(BX_PRTBLK_SRC) $(PROJECT_HEADERS) atari/target.mk $(PROJECT_MAKEFILE)
	@mkdir -p $(BX_DIR)
	m68k-elf-gcc $(BX_PRTBLK_CFLAGS) -c $(BX_PRTBLK_SRC) -o $@

$(BX_ELF): $(BX_SRC) $(BX_PRTBLK_OBJ) $(PROJECT_HEADERS) atari/target.mk $(PROJECT_MAKEFILE)
	@mkdir -p $(BX_DIR)
	m68k-elf-gcc $(BX_CFLAGS) -Wl,--build-id=none -Wl,-e0 -Wl,-Ttext=$(BX_LAID_AT) -Wl,--defsym=bx_memory=0 $(BX_SRC) \
	  $(BX_PRTBLK_OBJ) -o $@

$(BX_TWIN_ELF): $(BX_TWIN_SRC) $(BX_PRTBLK_OBJ) $(PROJECT_HEADERS) atari/target.mk $(PROJECT_MAKEFILE)
	@mkdir -p $(BX_DIR)
	m68k-elf-gcc $(BX_CFLAGS) -DBX_RTC_C_TWIN -DBX_SCRDUMP_C_TWIN -DBX_RS232_C_TWIN -DBX_CRASH_C_TWIN \
	  -Wl,--build-id=none -Wl,-e0 -Wl,-Ttext=$(BX_LAID_AT) -Wl,--defsym=bx_memory=0 $(BX_TWIN_SRC) $(BX_PRTBLK_OBJ) -o $@

$(BX_BIN): $(BX_ELF)
	m68k-elf-objcopy -O binary $(BX_ELF) $(BX_BIN)

$(BX_TWIN_BIN): $(BX_TWIN_ELF)
	m68k-elf-objcopy -O binary $(BX_TWIN_ELF) $(BX_TWIN_BIN)

.PHONY: bx
bx: $(BX_BIN) $(BX_TWIN_BIN)
test guarded gates: $(BX_BIN) $(BX_TWIN_BIN)

# THE ROM SIZE CENSUS (rulings R-SZ-1..10; `tools/romsize.py` says how it counts): the composed ROM's weight against
# its 192 KB at -O2 and -Os, from THESE flag variables — each set's own, the census swaps only its -O2. The main set is
# the shipped blob's sources (the bench probe aside) and its glue; every product is its own rule's sources under its
# own flags. Two rules: the compile (5 s at 8 jobs, measured 2026-12-31) follows the sources, the report (2 s) the
# ledger, the name map, the value censuses and the layout too, so a STATUS edit never recompiles. A DELETED source
# moves no prerequisite's time, so the compile also follows THE SOURCE LIST, a file rewritten only when its text
# changes (`snapshot-inputs`'s arrangement), outside the census directory the compile empties. IT RUNS IN `make gates` ONLY (R-SZ-10, 2026-12-31): it reads
# Ghidra's scan ($(ROMSIZE_EXTENTS), local like the ROM image), which a worktree or a fresh clone may not have, so
# `make test` neither builds it nor runs `test/test_romsize.py` — the gate sets $(ROMSIZE_GATE) for the suite, and the
# battery runs (and fails on a missing report, never skips) only under it.
ROMSIZE_DIR     := build/romsize
ROMSIZE_BUILT   := $(ROMSIZE_DIR)/built.stamp
ROMSIZE_REPORT  := $(ROMSIZE_DIR)/report.json
ROMSIZE_EXTENTS := ../out/hw_scan.tsv
ROMSIZE_NAMES   := ../names.txt
ROMSIZE_GATE    := ROMSIZE_GATE
ROMSIZE_SOURCES := build/romsize_sources.txt
ROMSIZE_SOURCE_LIST := $(BENCH_SRC) $(SHIPPED_GLUE) $(BOOTHEAD_SRC) $(BOOTLAUNCH_SRC) $(BOOTDISPLAY_SRC) $(BOOTLATE_SRC) \
                       $(BOOTFLOPPY_SRC) $(BOOTFLOPPY_UPPER_SRC) $(BX_SRC) $(BX_PRTBLK_SRC)
ROMSIZE_CENSUSES := $(wildcard test/test_*_rom_data.py)
ROMSIZE_SETS := --set main '$(SHIPPED_CFLAGS)' '$(filter-out $(KIT)/bench/entry_probe.c,$(BENCH_SRC)) $(SHIPPED_GLUE)' \
  --set boothead '$(BENCH_CFLAGS)' '$(BOOTHEAD_SRC)' --set bootlaunch '$(BENCH_CFLAGS)' '$(BOOTLAUNCH_SRC)' \
  --set bootdisplay '$(BOOTDISPLAY_CFLAGS)' '$(BOOTDISPLAY_SRC)' --set bootlate '$(BOOTLATE_CFLAGS)' '$(BOOTLATE_SRC)' \
  --set bootfloppy '$(BOOTFLOPPY_CFLAGS)' '$(BOOTFLOPPY_SRC)' \
  --set bootfloppy_upper '$(BOOTFLOPPY_UPPER_CFLAGS)' '$(BOOTFLOPPY_UPPER_SRC)' \
  --set bx '$(BX_CFLAGS)' '$(BX_SRC)' --set bx_prtblk '$(BX_PRTBLK_CFLAGS)' '$(BX_PRTBLK_SRC)'

.PHONY: romsize-sources
romsize-sources:
	@mkdir -p $(dir $(ROMSIZE_SOURCES))
	@printf '%s\n' $(sort $(ROMSIZE_SOURCE_LIST)) > $(ROMSIZE_SOURCES).new
	@cmp -s $(ROMSIZE_SOURCES).new $(ROMSIZE_SOURCES) \
	  && rm -f $(ROMSIZE_SOURCES).new \
	  || mv $(ROMSIZE_SOURCES).new $(ROMSIZE_SOURCES)

$(ROMSIZE_SOURCES): romsize-sources ;

$(ROMSIZE_BUILT): tools/romsize.py $(ROMSIZE_SOURCES) $(ROMSIZE_SOURCE_LIST) $(PROJECT_HEADERS) $(wildcard $(KIT)/include/*.h) $(wildcard atari/shim_include/*.h) atari/target.mk $(KIT)/kit.mk \
                  $(PROJECT_MAKEFILE)
	@rm -rf $(ROMSIZE_DIR) && mkdir -p $(ROMSIZE_DIR)
	$(PY) tools/romsize.py build --out $(ROMSIZE_DIR) --cores '$(TRANSCRIBED_C_CORES)' --ldlibs='$(TARGET_LDLIBS)' \
	  $(ROMSIZE_SETS)
	@touch $@

$(ROMSIZE_REPORT): $(ROMSIZE_BUILT) tools/romsize.py ../COMPONENTS.md STATUS.md $(ROMSIZE_NAMES) $(ROMSIZE_EXTENTS) \
                   $(ROMSIZE_CENSUSES)
	$(PY) tools/romsize.py report --out $(ROMSIZE_DIR) --components ../COMPONENTS.md --status STATUS.md \
	  --names $(ROMSIZE_NAMES) --extents $(ROMSIZE_EXTENTS) --censuses $(ROMSIZE_CENSUSES)

.PHONY: romsize
romsize: $(ROMSIZE_REPORT)
	@cat $(ROMSIZE_DIR)/report.txt

# THE ROM-ONLY DERIVATIONS, MADE ONCE FOR THE TREE BEFORE ANY PROCESS THAT WILL ASK FOR THEM (`test/derived.py`): the
# registry's import is twenty-five seconds of the ROM's own runs, which the bench makes and every xdist worker of both
# suites makes again — unless they are kept. This step makes them over every core and keeps them under
# kept/derived/ (THE STORE, above), by content (a tree it was run for already costs it a tenth of a second); the table and both suites
# ask after it and are served. ORDER-ONLY for the table: it must come first, and must never be what rebuilds it.
# AND FOR THE GLUE, which imports the whole registry in ONE process: cold, that import was the build's longest serial
# stretch (65 s); made over every core first, it is 29 s and the glue's import 5 s (gate-speed pass, 2026-10-15). So the
# shipped blob is NOT among this step's prerequisites: no derivation reads it at import (the tree's key does not name
# it, and a warm with the blob present after one without it makes no new answer — measured, 1,978 kept either way).
# SINCE D4 P5b EVERY AES BOOT DERIVES ITS CARRY (`aes_boot.booted` -> `boot_launch.carry_at_gem_entry`, R-P5-2): the
# ROM's launch from the mid-boot capture (`$(MIDBOOT)`), its run reading our floppy body's span (`driver_spans`) and its
# carry B6's on the COLD boot chain (`carry_at_the_mid_boot`), whose `products()` loads EVERY product the chain lays —
# the head, the bench blob (`isr.blob`: build/bench, never the shipped one, which would wait on `derived`: a cycle), the
# display, the late slice, the launch .S, the floppy driver and (since BX1a) the BX product. Measured: the files a vet
# opens, nothing kept. So every boot at build time reads them: the snapshot's vet ORDER-ONLY (as it reads $(PREINIT); no
# part of the capture's key), and `derived`, which keeps the boots. Named here, below every variable it names.
# The BX product came late (KIT-2's from-empty gate, 2026-12-14): `boot_chain` reads it at IMPORT (EXPECTED_EXITS) and
# again in `products()`, and a warm derived store had hidden the gap through BX2 and BX3; test_makefile.py pins the list
# against the modules' own product directories.
CARRY_READS := $(MIDBOOT) $(BENCH_BIN) $(BOOTHEAD_BIN) $(BOOTDISPLAY_BIN) $(BOOTLATE_BIN) $(BOOTLAUNCH_BIN) $(BOOTFLOPPY_BIN) \
               $(BX_BIN)
$(SNAPSHOT): | $(CARRY_READS)

.PHONY: derived
derived: $(CAND) $(ORACLE) $(REGISTRY_READS) $(BENCH_BIN) $(CARRY_READS)
	@$(PY) test/derived.py

# The measuring pass is spread over every core (`bench/tier3.py --jobs`, its default): the table is the one a single
# process writes, line for line. Boot B4's rows run the shipped launch (`$(BOOTLAUNCH_BIN)`) from the mid-boot capture
# (`$(MIDBOOT)`, served from the store like every capture); the C twin is priced by nothing, so the table reads no twin.
# Boot B5's rows run its C (`$(BOOTDISPLAY_BIN)`) from the WARM and COLD machines; boot B6's theirs (`$(BOOTLATE_BIN)`).
$(BENCH_TABLE): bench/tier3.py $(wildcard test/*.py) $(BENCH_BIN) $(SHIPPED_BIN) $(BOOTLATE_BIN) $(BOOTFLOPPY_BIN) $(BX_BIN) \
                $(BOOTHEAD_BIN) $(BOOTDISPLAY_BIN) $(BOOTLAUNCH_BIN) $(MIDBOOT) $(CAND) $(ORACLE) $(REGISTRY_READS) | derived
	$(PY) bench/tier3.py --out $@

.PHONY: bench
bench: $(BENCH_TABLE)
	@cat $(BENCH_TABLE)

# Every differential reads the snapshot, so both suites capture it first rather than failing on a
# missing file (kit.mk owns the recipes; this only adds the prerequisite). `guarded` is the same
# suite under the guarded-image plugin, and it reads the snapshot at exactly the same import.
# The TABLE is a prerequisite too, because `test/test_status.py` pins STATUS.md's Tier 3 column
# against it — a pin that skipped for want of a file would be no pin at all.
test: $(SNAPSHOT) $(BENCH_TABLE) derived
guarded: $(SNAPSHOT) $(BENCH_TABLE) derived

# ---- THE GATES AS ONE COMMAND ------------------------------------------------------------------------------------------
# `make guarded`, `make bench` and the ROM build (`make -C atari -B all`) are run before every commit. They share ONE
# build — the libraries, both blobs, the snapshot, the table, the derivations — which is made first, once; what is
# left is two jobs that read it and write nothing the other reads (the suite its own log and its own pytest cache; the
# ROM build its own directory), so they run SIDE BY SIDE, and `gates` ends non-zero if either did, having printed each
# one's last lines. The same pytest command line as kit.mk's `guarded` (GUARDED_PYTEST_ARGS applies, given on the
# command line or in the environment; its default here is GATE_WORKERS, below), over the same files.
# THE GUARDED SUITE ONLY (the user's ruling (a'), 2026-10-15): `make test` runs the same tests with the same assertions
# over a plain bytearray candidate image where `guarded` puts PROT_NONE pages around it, so a run of both was the same
# CPU-bound work twice. WHAT THE GATE NO LONGER PROVES: that the suite passes over the plain image as `make test` builds
# it — an access that stays in bounds behaves the same in both. `make test` stays a target, for authors and by hand.
GATES_DIR := build/gates
GATE_LINES_SHOWN := 6
GATE_PYTEST = $(ROMSIZE_GATE)=1 PYTHONPATH=$(KIT)/.. $(PY) -m pytest -q $(WATCHDOG_PLUGIN) -o cache_dir=$(GATES_DIR)/$(1).cache $(2) test
GATE_RAN = > $(GATES_DIR)/$(1).log 2>&1; echo $$? > $(GATES_DIR)/$(1).status
GATE_JOBS := guarded atari
# The ROM build's own make, NAMED HERE and not spelt `$$(MAKE)` in the recipe: a recipe line that spells it is run by
# `make -n` too (make's rule for recursive makes), and this one line starts the suite.
ROM_BUILD := $(MAKE) -C atari -B all
# THE SUITE'S WORKERS, unless the command line (or the environment) names GUARDED_PYTEST_ARGS: a worker per core, as
# many as the machine's memory holds at GATE_WORKER_BYTES each — a worker's measured peak (2.1 GB RSS, guarded alone at
# 10 workers) and the ~0.7 GB a compressed worker takes back when it touches its pages again. 10 on the 10-core 32 GB
# machine: summed workers' peak 11.2 GB, the compressor at 6.5 GB, no swap added (2026-10-15) — below the 5 + 5 of the
# two suites side by side that went before (7.7 GB compressed); kit.mk's `-n auto` x 2 had been SIGKILLed.
GATE_WORKER_BYTES := 3221225472
# (A `define`: test/test_makefile.py's reading of this file expands what a one-line definition holds, and a shell
# arithmetic's parentheses would stop it there.) The memory is Darwin's `sysctl -n hw.memsize`; elsewhere (Linux)
# `getconf`'s pages times their size.
define GATE_WORKERS_HELD
memory=$$(sysctl -n hw.memsize 2>/dev/null || echo $$(( $$(getconf _PHYS_PAGES) * $$(getconf PAGESIZE) ))); \
cores=$$(getconf _NPROCESSORS_ONLN); held=$$(( memory / $(GATE_WORKER_BYTES) )); echo $$(( held < 1 ? 1 : (held < cores ? held : cores) ))
endef
GATE_WORKERS := $(shell $(GATE_WORKERS_HELD))
GATE_GUARDED_ARGS := $(if $(filter command environment,$(firstword $(origin GUARDED_PYTEST_ARGS))),$(GUARDED_PYTEST_ARGS),-n $(GATE_WORKERS))

.PHONY: gates
gates: $(CAND) $(ORACLE) $(ASM_BIN) $(SNAPSHOT) $(BENCH_TABLE) derived $(ROMSIZE_REPORT)
	@rm -rf $(GATES_DIR) && mkdir -p $(GATES_DIR)
	@( $(call GATE_PYTEST,guarded,$(GATE_GUARDED_ARGS) -p recreate_kit.guarded_image) $(call GATE_RAN,guarded) ) & \
	 ( $(ROM_BUILD) $(call GATE_RAN,atari) ) & \
	 wait
	@failed=0; for gate in $(GATE_JOBS); do \
	   echo "== $$gate: exit status $$(cat $(GATES_DIR)/$$gate.status) ($(GATES_DIR)/$$gate.log)"; \
	   tail -n $(GATE_LINES_SHOWN) $(GATES_DIR)/$$gate.log; \
	   [ "$$(cat $(GATES_DIR)/$$gate.status)" = 0 ] || failed=1; \
	 done; exit $$failed
