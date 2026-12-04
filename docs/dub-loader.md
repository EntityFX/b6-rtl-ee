# Dub loader: FAT/menu flow for an arbitrary `.dub` on Tang

Status: **host-side prototype and partial RTL prototype**.  This document
describes a concrete FAT16/FAT32 read-only menu design, the exact SD/media
layout used by the prototype, the implemented/tested pieces, and the parts that
remain interface specifications or are blocked.

This is not a native MONSYS OS-boot claim.  The proven functional path is the
hosted MONSYS job path (see [`monsys.md`](monsys.md)); the native C# reference
still has no disk 24 / drum 17 / job-drum media path.

## 1. What the user asked for and what is here

Goal: insert an SD card, pick an arbitrary `.dub` job card from a menu on the
Tang, load it into media, and start the hosted MONSYS job flow.

A `.dub` file is *text*, not a binary image.  The C# reference turns it into a
COSY-encoded job script on drum 1 and mounts `monsys.9` as disk 24
(`JobProgramLoader.WriteScriptToDrum` + `MonsysBootstrapper.Boot`).  The FPGA
loader therefore has two possible contracts:

1. **Host-prepared package (implemented):** PC converts `.dub` -> `*.JOB`
   (little-endian 6-byte words) and writes a FAT partition containing
   `NAME.DUB`, `NAME.JOB` and a layout note.  RTL lists the FAT directory and
   copies `NAME.JOB` bytes into media drum 1.
2. **On-FPGA text encoder (not implemented):** RTL would need to implement
   KOI-7/COSY line packing (and MONSYS still parses the job).  This is small in
   principle but not done; the prototype deliberately keeps the well-tested
   C#/Python COSY port on the host.

So "arbitrary `.dub`" means arbitrary **on the host**; the SD menu selects a
package that the host tool produced.  Dropping an unprocessed `.dub` straight
onto the FAT partition is not enough for the current RTL prototype.

## 2. Card layout

The existing `besm6_media_sd_store` maps media word `W` to byte `W * 6` from a
base sector.  Its default base is 0 (legacy media-only cards).  The FAT/menu
layout adds `BASE_SECTOR = 24576` (12 MiB) so an MBR/FAT volume can live below
the raw media map:

| LBA range | Bytes | Content |
|---|---:|---|
| 0 | 512 | MBR; partition entry type `0x06` (FAT16) or `0x0C` (FAT32) |
| 2048 .. 24575 | 11 MiB | FAT partition (read-only files) |
| 24576 .. 47615 | 11.25 MiB | raw media map (`besm6_media_sd_store` words) |
| tail | optional | zero padding; never accessed by the loader |

The media map itself is the same address map as `besm6_media` with
`VOLUME_SLOTS=3` (1,966,080 48-bit words):

| Word base | Words | Content |
|---|---:|---|
| `0x000000 + unit*32768` | 24 × 32768 | drums 0..23 |
| `0x008000` | 32768 | **job drum 1** (selected `*.JOB`) |
| `0x0C0000` | 294912 | dense disk slot 0 = **MONSYS disk 24** |
| `0x0C0000 + 294912` | 294912 | dense disk slot 1 (optional extra volume) |
| `0x0C0000 + 2*294912` | 294912 | dense disk slot 2 (optional extra volume) |
| `0x198000` | 294912 | writable physIo clone of disk 24 (drum 17 mapping) |

Byte order matters: the media store's `ST_ACCESS` puts `page_buf[off]` into
`rdata[7:0]`, so **the SD media map is little-endian 6-byte words**.  SIMH and
TapeImage `.bin` files are big-endian; the host tool swaps every word.

The FAT partition only needs the job packages (a few hundred bytes); MONSYS and
the physIo clone are placed directly in the raw media map, not read from FAT.
This avoids reading/copying 3.5 MB at boot and avoids the circular problem of a
media writer that writes through the same card holding the filesystem.

## 3. FAT read-only menu design

### 3.1 MBR and BPB

1. Read LBA 0.  Require `0x55AA`.
2. If the partition entry at offset 446 has type `0x04/0x06/0x0E` (FAT16) or
   `0x0B/0x0C` (FAT32) and a non-zero LBA, use that as the partition base.
3. Otherwise accept a superfloppy: LBA 0 must itself look like a BPB
   (`0xEB`/`0xE9` jump, bytes-per-sector 512).  This path is used by the RTL
   tests.
4. Read the BPB and require 512-byte sectors, non-zero power-of-two
   sectors/cluster, non-zero number of FATs and non-zero FAT size.
5. Derive:
   - `fat_lba = part_lba + reserved_sectors`
   - `root_lba = fat_lba + num_fats * fat_size`
   - `root_sectors = ceil(root_entries * 32 / 512)` (FAT16)
   - `data_lba = root_lba + root_sectors`
   - FAT32: `root_cluster` from BPB offset 44; root is a cluster chain, not a
     fixed area.

### 3.2 Directory listing

- Read root directory sectors (FAT16) or the root cluster chain (FAT32).
- For each 32-byte entry:
  - `0x00` first byte: end of directory.
  - `0xE5`: deleted, skip.
  - attr `0x0F`: LFN entry, skip (8.3 names only in this prototype).
  - attr bit 3: volume label, skip.
  - attr bit 4: directory, skip in the prototype menu.
  - otherwise emit: 11 raw name bytes, attr, first cluster (high word in
    FAT32), 32-bit size.
- FAT32 root chain: read the 4-byte FAT entry for the current cluster; stop at
  `>= 0x0FFFFFF8` or `0`.  FAT16 files use 2-byte entries.

### 3.3 File streaming

For the selected file:

- Start at `first_cluster`, `remaining = size`.
- Read `data_lba + (cluster - 2) * sectors_per_cluster + sector_in_cluster`.
- Emit 512-byte beats; after the last sector of a cluster, read the FAT entry
  for the next cluster.  Stop when `remaining <= 0`.
- The final sector is still a full 512-byte beat; the consumer uses the file
  size, not the beat length.
- A premature end-of-chain, cluster `< 2`, or read error is an explicit error;
  do not pad silently.

### 3.4 UART menu (interface specification; not implemented in RTL)

The prototype leaves the menu FSM as a clearly specified consumer of the
directory reader.  A future `besm6_dub_menu` should:

- Print a header and one line per file:
  `[n] NAME.EXT  size  cluster`
- Accept a decimal index followed by Enter, or `R` to rescan, `Q` to boot the
  currently loaded job.
- Reject out-of-range input and rescan on card removal.
- Expose a simple start/select interface to the file stream and job writer.

Suggested module ports:

```systemverilog
module besm6_dub_menu (
  input  logic clk, rst,
  input  logic scan_start_i,
  output logic scan_busy_o, scan_done_o, scan_error_o,
  // entry stream from besm6_fat_dir_reader
  input  logic entry_valid_i,
  input  logic [87:0] entry_name_i,
  input  logic [31:0] entry_cluster_i,
  input  logic [31:0] entry_size_i,
  input  logic [7:0] uart_rx_data_i,
  input  logic uart_rx_valid_i,
  output logic [7:0] uart_tx_data_o,
  output logic uart_tx_valid_o,
  output logic file_start_o,
  output logic [31:0] file_cluster_o,
  output logic [31:0] file_size_o
);
```

The menu must not invent file contents or silently substitute a different file
if the selected package is missing.

## 4. Boot flow

1. Power on; `besm6_sd_spi` initializes the card (CMD0, CMD8, CMD55/ACMD41,
   CMD58, CMD16).
2. Loader phase owns the SD pins.  `besm6_fat_dir_reader` scans the FAT root.
3. UART menu prints entries; the user selects `NAME.JOB`.
4. `besm6_fat_file_stream` walks the selected file's cluster chain.
5. `besm6_job_image_loader` assembles little-endian 6-byte words and writes
   them through the media word port at `dest_word_base = 0x008000` (drum 1).
6. The loader releases the card to `besm6_media_sd_store` (pin mux or a shared
   sector arbiter).  Media reads now see MONSYS at disk 24 and the physIo clone.
7. The boot ROM copies the 12 loader words/9 table words and resets to
   `K = 1032`, `H = 0`.
8. The hosted MONSYS job path runs.  This is the proven path; it is not a
   native OS boot.

The implemented RTL covers steps 2 (directory scan), 4 (file sector stream) and
5 (word writer), plus the SD byte/sector engine.  Steps 1/6 pin arbitration and
step 3 UART menu remain integration work.

## 5. Host tool

`tools/dub_loader_image.py` builds the card image.  It is self-contained except
for the optional C# fixture comparison.

```powershell
python tools/dub_loader_image.py build `
  --dub examples/assem.dub `
  --tapes tapes `
  --out out/assem
```

Outputs:

| File | Meaning |
|---|---|
| `job-drum1.be6` | big-endian SIMH-style job drum (32768-word drum content) |
| `job-drum1.le6` | little-endian bytes for the RTL media writer |
| `media.bin` | 11.25 MiB raw media map (little-endian words), no MBR/FAT |
| `sd.img` | MBR + FAT partition at LBA 2048 + media at LBA 24576 |
| `manifest.json` | geometry, hashes, FAT file chain, job metadata, warnings |

Options:

- `--fixture DIR` reads a C# fixture (`fixture.json`, `media-*.bin`) instead of
  recomputing the job from text.  If `media-drum-1.bin` exists it is used as the
  exact job image; otherwise the Python COSY port is used.
- `--layout raw` writes only the media map at LBA 0 (legacy `BASE_SECTOR=0`).
- `--fat-bits 16|32`, `--sectors-per-cluster N`, `--media-base-lba`,
  `--partition-lba`, `--partition-sectors`.
- `verify --sd out/assem/sd.img` re-reads the MBR/BPB and root directory.

The COSY port is a direct port of `CosyEncoder.Encode`,
`JobProgramLoader.WriteScriptToDrum` and the KOI-7 table.  It was checked
byte-for-byte against a real C# fixture for `examples/assem.dub`: the first 40
words are identical and the C# drum tail is zero padding.  The media map was
also checked against the C# `media-disk-24.bin` after big-endian to
little-endian conversion.

### FAT builder details

- FAT16 default: cluster 2 KiB, 2 FATs, 512 root entries, volume label `BESM6`.
- FAT32 option: 32 reserved sectors, FSInfo, backup boot at sector 6, root
  cluster 2, files start at cluster 3.
- 8.3 uppercase names only; long names are not written.
- Files are allocated contiguously by the builder, but readers still walk the
  FAT chain (the RTL streamer does).
- No timestamps other than a fixed 2026-12-04 are written; this is deliberate
  for reproducible images.

## 6. RTL prototype

New modules in `sv/rtl/`:

| Module | Role | Test |
|---|---|---|
| `besm6_fat_dir_reader.sv` | MBR/superfloppy + BPB + FAT16 root + FAT32 root chain; emits 8.3 entries | `tests/test_besm6_dub_loader.py::test_fat16_root_directory_scan`, `::test_fat32_root_directory_scan` |
| `besm6_fat_file_stream.sv` | FAT16/FAT32 cluster-chain file -> 512-byte beats | `::test_fat16_file_stream_multi_cluster` |
| `besm6_job_image_loader.sv` | beats -> little-endian 48-bit words -> media write port | `::test_job_image_writer` |
| existing `besm6_sd_spi.sv` | SPI-mode init + CMD17 sector read | `::test_sd_spi_init_and_read` |
| existing `besm6_media_sd_store.sv` | media word map -> SD sectors; new `BASE_SECTOR` parameter; page cache is a 1024×48 single-write-port BSRAM (3 SPX9) | `tests/test_besm6_media_sd_store.py` (read/write/flush/evict + base sector) |

`besm6_tang138k_top` and `fpga/tang60k/besm6_tang60k_top` gained a
`MEDIA_SD_BASE_SECTOR` parameter (Tang 60K wrapper defaults to 24576; the
138K top defaults to the legacy 0).  The store parameter default remains 0, so
existing media-only images are unchanged.

The RTL tests use:
- a Python-generated reversed-byte sector hex image (byte 0 in
  `rd_data_i[7:0]`),
- a stale/latency sector model for backpressure,
- a deterministic FNV-1a check on the streamed file bytes,
- a media sink with backpressure for the job writer,
- a strict behavioural SD card model for CMD0/CMD8/CMD55/ACMD41/CMD58/CMD16/
  CMD17.

One real protocol defect was found and fixed while writing the SD TB:
`besm6_sd_spi` dropped CS too early after the 10th power-up byte, so a strict
card saw the first CMD0 bit under CS high.  `S_POWER` now waits for the byte
engine to become idle before descending CS.

## 7. Failure modes

| Failure | Detection | Behaviour |
|---|---|---|
| No card / MISO stuck | `besm6_sd_spi` byte timeout / CMD0 retry | `init_error_o`; no boot |
| Card removed after init | CMD17 timeout / error | sector `rd_error_o`; loader error |
| No MBR signature | `besm6_fat_dir_reader` | `error_o` |
| Unsupported partition type | MBR type check | `error_o`; no guess |
| Corrupt BPB (bytes/sector, cluster size, FAT count) | BPB validation | `error_o` |
| FAT32 root chain loop | not bounded in prototype | must add a loop/visit bound before release |
| Empty directory | `0x00` entry | `done_o` with zero entries |
| Selected file deleted/renamed between scan and load | cluster/size mismatch | error; menu rescans |
| Invalid/free cluster in chain | `< 2`, `>= EOC`, FAT read error | `error_o`; no silent zero fill |
| File larger than drum 1 | host tool refuses >32768 words; RTL `word_count` bounds | error |
| Media write error | `wr_ready_i && wr_error_i` | `error_o`; no bogus done |
| `.dub` dropped without `.JOB` | menu has no package | explicit "no package" message |
| FAT volume is not read-only clean | not checked | prototype writes nothing; a read-only card is recommended |

The FAT32 root-chain loop bound and a full media/SD pin arbiter are the two
most important missing robustness pieces before hardware use.

## 8. Tests and evidence

Run:

```powershell
python -m pytest tests/test_besm6_dub_loader.py -q
```

Current result in this worktree: **8 passed**.  This includes:
- the optional C# fixture comparison (skipped if the C# repository/dotnet is
  absent),
- FAT16 and FAT32 directory scans with zero and nonzero sector latency,
- a 1436-byte multi-cluster file whose streamed bytes match the source FNV,
- the job-word writer with immediate and delayed media readiness,
- real SPI-mode SD init and one CMD17 read against a strict card model.

Not run / not claimed:
- no synthesis, timing, or place-and-route;
- no real SD card or Tang board;
- no full UART menu;
- no pin arbitration between the loader and `besm6_media_sd_store`;
- no native MONSYS OS boot;
- the full integration testbench that downloads a package and starts MONSYS was
  not written.

## 9. Non-claims

- This is **not** a native MONSYS boot demonstration.  The hosted MONSYS job
  path remains the only proven functional path.
- The RTL prototype does **not** prove that an arbitrary `.dub` placed on a FAT
  card works without host preprocessing.
- The C# reference was not modified; no claim is made that its native media
  gap is closed.
- No claim is made about real SD card compatibility beyond the SPI command
  subset already implemented in `besm6_sd_spi`.
- The FAT implementation is read-only and 8.3-only; it is not a general FAT
  driver.

## 10. Next concrete step

Wire the three tested blocks into one integration TB:

1. a shared sector arbiter / pin mux between the loader (`besm6_sd_spi`) and
   `besm6_media_sd_store`;
2. a small `besm6_dub_menu` FSM that consumes `entry_valid_o`, selects a
   `.JOB`, and starts `besm6_fat_file_stream`;
3. connect `beat_*` to `besm6_job_image_loader` with
   `dest_word_base = 21'h008000`;
4. after the writer's `done_o`, release the card, run the existing
   `besm6_soc_monsys_top` cold-boot harness for `examples/assem.dub`, and compare
   the 880206-retire hosted trace / memory / output.

That integration is the shortest path to a board demo, and it will immediately
expose whether the loader can hand the card over without re-initializing it.
