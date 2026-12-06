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

## E1 - media sequential CAM (implemented, committed after the merge)

Baseline after the shared-network commit: **23,811 LUT1-4** in this probe
flow (the LUT-hunter's full-recipe number was 22,807; the delta is the probe
flow, not a code change).  The stubbed-scan probe measured the four original
32x48 equality networks at 16,893 LUT1-4 and the module without any scan at
9,449, i.e. ~6.7k per remaining network.

Implemented:

* one **32-cycle sequential scan** engine (one 48-bit comparator + 5-bit
  counter + 32-bit registered mask) for FIND and release;
* FIND enters `ST_E57_FIND_SCAN` (+32 cycles) and then runs
  `find_unit_mask` on the registered mask;
* release walks one 32-cycle scan per released indexed bit in
  `ST_E57_REIDX` (worst case 32x32 cycles);
* the mount path keeps **one** muxed 32x48 network: the new id is resolved in
  the event cycle and the old/fallback id reuses the same network on the next
  cycle (+1 cycle only in the remount-as-a-different-id case);
* a one-entry host-config queue latches a configuration pulse that arrives
  during the one-cycle fallback and processes it immediately afterwards.

Why one mount network remains: a version that delayed the **entire** mount by
32 cycles passed the scan logic but failed 28 media directed cases
(`e57_config_attach_*`, `e57_dirty_*`, lazy-slot ownership): the attach
notification and slot allocator are single-cycle by contract.  That attempt
was reverted; the remaining network is the measured blocked point.

**Estimated** area after E1: **~17.1k LUT1-4** (23,811 - ~6.7k plus the small
scan engine).  The exact module-level number is deferred because the 8.33 MHz
P&R owns the heavy lock; no Yosys was run after the change.

Measured latency (`tests/test_besm6_media_scan.py`):

| Event | Cycles |
|---|---:|
| FIND command total (incl. service FSM) | 36 |
| FIND scan active (`scan_busy_q`) | 32 |
| mount fallback scan | 1 |

Tests: `test_besm6_media.py` (both long vectors),
`test_besm6_media_sd_store.py`, `test_besm6_media_router.py`,
`test_besm6_service_fabric.py`, `test_besm6_tang_sd_menu.py` and the new
`test_besm6_media_scan.py` -- **16 passed**.

Residual scan cost: one 32x48 parallel network (~6.7k LUT1-4) still serves the
immediate mount/new-id lookup; removing it needs either a multi-cycle mount
contract or a precomputed/preloaded id mask.

## Commits

| Commit | Content |
|---|---|
| `ad9dba6` | module-level area probe harness |
| `d2fe606` | E2 FAT shift arithmetic |
| `cf03bb5` | E3 video storage packing |
| `bc61ba6` | merge `integ/138k` |
| `d122aed` | E1 sequential FIND/release scan + config queue |
