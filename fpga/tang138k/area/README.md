# 138K area plan E (`opt/138k-lut`)

Module-level measurements use `run_module_probe.ps1`: the same Gowin-mapped
prefix as `fpga/tang138k/besm6_tang138k_full_meas.ys` (custom ABC9,
`memory_libmap` + `memory_map`), runnable outside the shared heavy-job lock.
No full-machine fit, bitstream or fmax is claimed here.  The 8.33 MHz
full-machine build owned the lock during this work, so the only synthesis
numbers below are short module probes that were already completed before the
freeze.

## E2 — FAT loader arithmetic (committed `d2fe606`)

`(cluster - 2) * sectors_per_cluster` was a function inlined at four sites in
`besm6_fat_file_stream` and three in `besm6_fat_dir_reader`.  The Gowin/ABC9
flow turned each 32x8 multiplier into a wide ALU/mux cone.  `bpb_ok` already
requires a non-zero **power-of-two** cluster size, so the product is now a
variable shift (`spc_shift`).  `num_fats * fat_size` is a shift-add over the
eight `num_fats` bits.

| Block | Before LUT1-4 | After LUT1-4 | Delta | ALU before/after |
|---|---:|---:|---:|---:|
| `besm6_fat_dir_reader` | 5,518 | **1,906** | **-3,612** | 808 / 875 |
| `besm6_fat_file_stream` | 3,798 | **929** | **-2,869** | 481 / 385 |
| `besm6_sd_loader_top` | 8,821 | **5,979** | **-2,842** | 2,195 / 2,165 |

Mux cells fell by 2,646 / 2,040 / 642 respectively; DFF and BSRAM counts are
unchanged.  Simulation: `tests/test_besm6_sd_loader.py`,
`test_besm6_tang_sd_menu.py`, `test_besm6_dub_loader.py` — 12 passed
(including the FAT16/FAT32 directory and file-stream vectors).

## E3 — video BSRAM packing (committed `cf03bb5`)

The framebuffer only reads `attr[7]` (bar), `attr[6]` (cursor), `attr[1:0]`
(palette) and the character, so it stores 12 bits instead of 16.  Full-mode
page rings store the 2-bit palette index instead of the whole attr byte:
18 bits `{generation, palette[1:0], char}`.  Both expand to the legacy
16/24-bit scan word on read, so the renderer and pixel mapping are identical.

| Variant | LUT1-4 | Blocks | Breakdown |
|---|---:|---:|---|
| WIDE128 full | 8,931 | **18** | 6 `DPB` framebuffer + 12 `DPX9B` page rings |
| WIDE128 compact | 6,923 | **9** | 6 `DPB` + 3 `DPX9B` |

**The total block count does not drop.**  The block count is depth-limited
(1024 words/block; 6144 framebuffer cells / 5888 page cells = 6 blocks each),
so narrowing 16->12 and 24->18 bits changes the primitive mix (`DPB` for the
12-bit framebuffer) but not the 18/9 total.  Reclaiming blocks needs a shared
read port / one 48-bit memory (framebuffer 12 + page0 18 + page1 18) with a
renderer stall, or manual masked-write BSRAM packing; both are larger changes.

Simulation: `test_besm6_video_text.py`, `test_besm6_video_text_wide.py`,
`test_besm6_tang_video_ui.py`, `test_besm6_sim_screens.py` pass (the
testbenches decode the packed cell to the legacy layout).  The module-synth
test bounds were updated to count `DPB` and use the measured 8.5k/6.5k LUT
floors; those two tests cannot run while the full build owns the lock.

## E1 — media sequential CAM (design proposal, not applied)

Current `besm6_media` after the shared-network commit is **23,811 LUT1-4** in
this probe flow (the LUT-hunter's full-recipe number was 22,807; the delta is
the probe flow, not a code change).

The commit's stubbed-scan probe measured the four original 32x48 equality
networks at 16,893 LUT1-4 and the module without any scan at 9,449.  Two
shared networks remain, so roughly **13.4k LUT1-4 still sits in the scans**
and **~6.7k can be removed per network**.

Proposed replacement:

* keep one 48-bit comparator and walk one slot per clock (32 cycles) into a
  32-bit match-mask register (or a 32x48 BSRAM table plus the same walk);
* FIND: enter a new scan state for `a_in_q`, then run `find_unit_mask` on the
  registered mask (up to 32 extra cycles);
* release: the existing `ST_E57_REIDX` engine runs one 32-cycle scan per
  released indexed bit, then applies `oldest_match_index_mask` (up to 32x32
  cycles);
* mount fallback: either (a) reuse the single comparator for the new id and
  the old id on consecutive cycles (one extra cycle, no rebuild window), or
  (b) commit the mount and run a background 32-cycle rebuild of the old id's
  indexed bit while the service stalls.

The blocker is (b)/the mount path: `unit_indexed_q` is single-owner state in
`p_attach`, and the host-config write is an asynchronous pulse that must be
latched and either delayed or queued across a rebuild.  That touches the
single-owner attach FSM, the `ST_E57_ATT`/`ST_E70_AMT` transitions and the
host-config priority rule.  It was judged too invasive to land without a
synthesis/regression window.  No media RTL was changed in this branch.

**Upper bound:** removing both parallel networks is ~13.4k LUT1-4
(23,811 -> ~10.4k); removing one is ~6.7k (23,811 -> ~17.1k).  Latency cost:
+32 cycles per scan (or +1 cycle if the last network is kept and reused for
the fallback).

## Commits

| Commit | Content |
|---|---|
| `ad9dba6` | module-level area probe harness |
| `d2fe606` | E2 FAT shift arithmetic |
| `cf03bb5` | E3 video storage packing |
