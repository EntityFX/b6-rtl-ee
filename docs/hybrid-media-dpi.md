# Hybrid media DPI path

Status: **working hybrid machine** for `smoke`, `hello` and the hosted
`assem.dub` fixture. The CPU, bus, MMU, print and math are the real RTL; only
the media service (`*57`, `*70`, `*71`) is the C++ model. The RTL
`besm6_media` on Icarus is still the media signoff reference.

This note documents the integration and the DPI-C API so the media model can be
replaced or extended without touching the CPU or the wrapper.

## Selection and data flow

`sv/rtl/besm6_xc_wrapper.sv` selects the media instance at compile time:

```systemverilog
`ifdef BESM6_HYBRID_MEDIA
  besm6_media_dpi u_media (...)
`else
  besm6_media     u_media (...)
`endif
```

`BESM6_HYBRID_MEDIA` is defined only by the hybrid build. The default compile
keeps the real RTL media.

```text
CPU / wrapper
   |  start_i, opcode, EA, A, R, M0..M15
   v
besm6_media_dpi (SV shim)
   |  1. set_m, guest_begin
   |  2. upload control word (if needed)
   |  3. plan(opcode, ea, a) -> guest ranges
   |  4. upload each range through mem_* (word by word)
   |  5. optional E64 flush wait
   |  6. service(...) -> a/a_we/halt/trap/unsupported
   |  7. write back only dirty guest words
   |  8. drain take_char() as char_o/char_we_o
   v
hybrid/media_dpi.cpp (adapter)
   v
hybrid/vendor/media_model.{h,cpp}
```

The model owns dense drums, disk slots, the physIo clone, the volume catalog,
the file catalog and units 24..55. The shim owns only the bus handshake and
guest-memory coherence.

## Guest memory coherence

The C++ model is synchronous and reads/writes a private 32K-word guest image.
The shim does not keep a cycle-accurate view:

1. Upload the media control word (EA) when the model needs one (*70 with
   EA != 0, and *71).
2. Ask the adapter for a **plan** of guest ranges the model can read:
   - *70: one 1024-word page (256 for a sector drum transfer);
   - *71 flags=4: up to the 4096-word runaway guard from the text start;
   - *57 `077777` file ops: a 1024-word window at `A[14:0]`;
   - *57 ASSIGN/RELEASE/FIND and floor/delay/Forex: no guest upload.
3. Upload only those ranges (typically 1-2K words instead of 32K).
4. Run the model synchronously.
5. Compare the model image with the uploaded shadow and write back only changed
   words (typically the 1024-word E70 read destination).

This keeps final memory exact while avoiding a 32768-word upload per service.
The fast variant **D (pipeline core + O2)** on `assem` is exact on state,
32768/32768 memory and output SHA: **24.4 s vs 220.3 s** for Icarus on this
host (~9.0x). Across the full 13 hosted `.dub` set it is **1284.5 s vs
11717.2 s (~9.1x)**, all 13 exact. Build is ~54-73 s at ~2.0-2.1 GB peak; the
executable is 3.97 MB. The cycle count is not a signoff metric and the shim is
not cycle-accurate. The golden-core variant A remains ~99 s on `assem`
(3,706,434 cycles vs 3,737,457 in the RTL media path).

## E64 print ordering

Before a *71 flags=4 terminal write the shim reads the control word, sees
flags=4, asserts `print_flush_req_o`, and waits for `print_flush_ack_i`
(`print_finished_o` from the print service). Only then does it call the model
and drain terminal bytes. The wait is bounded and traps after 65535 cycles,
matching the RTL media watchdog idea. Deferred `*64` output therefore stays in
C# order.

## DPI-C ABI

Declared in `hybrid/media_dpi.h`; implemented by `hybrid/media_dpi.cpp`.
`longint` maps to C `long long`; words are 48-bit and only the low 48 bits are
used.

### Lifecycle and service

| Function | Meaning |
| --- | --- |
| `void besm6_media_dpi_reset(void)` | Reset service state/output. Images, catalog and guest memory persist. Called on `rst`/`clear_i` and at time zero. |
| `void besm6_media_dpi_set_m(int idx, int value)` | Set M1..M15 (M0 is constant zero). |
| `void besm6_media_dpi_guest_begin(void)` | Start a new upload/shadow cycle. |
| `void besm6_media_dpi_guest_write(int addr, int64_t word)` | Upload one guest word (address is 15-bit, wrapped). |
| `int besm6_media_dpi_plan(int opcode, int ea, int64_t a)` | Compute the guest ranges the model will read. Returns the range count. |
| `int besm6_media_dpi_plan_count(void)` | Number of planned ranges. |
| `int besm6_media_dpi_plan_addr(int index)` | Start address of a planned range. |
| `int besm6_media_dpi_plan_len(int index)` | Word count of a planned range. |
| `int besm6_media_dpi_service(int opcode, int ea, int64_t a, int r, int64_t *a_out, int *a_we, int *halt, int *trap, int *unsupported)` | Run one service. Returns 0=done, 1=trap, 2=unsupported. Also computes the changed-word list. |
| `int besm6_media_dpi_dirty_count(void)` | Number of changed guest words after service. |
| `int besm6_media_dpi_dirty_addr(int index)` | Changed word address. |
| `int64_t besm6_media_dpi_dirty_word(int index)` | Changed word value. |
| `int besm6_media_dpi_take_char(void)` | Next *71 terminal byte (0..255), or -1. Includes the final LF. |
| `int besm6_media_dpi_e71_flags(int ea)` | Control-word flags at guest `ea`, used for the pre-service E64 flush. |

Status mapping is exactly:

```text
done        = (status == 0)
trap        = (status != 0)
unsupported = (status == 2)
```

The adapter prints one diagnostic line to stderr on a trap/unsupported result
(opcode, EA, A, model message). Passing runs are quiet.

### Harness configuration

The model has no host file I/O. The testbench reads the usual plusargs and
calls these loaders/configuration functions:

| Function | Meaning |
| --- | --- |
| `besm6_media_dpi_load_drum(int bank, const char *path)` | Load `$readmemh`-style words into drum bank 0..23. Handles absolute (`@bank*32768`) and relative hex images. |
| `besm6_media_dpi_load_disk(int slot, const char *path)` | Load a dense 288-zone disk image. Handles relative, flat-slot and RTL address-map absolute hex images. |
| `besm6_media_dpi_load_physio(const char *path)` | Load the physIo clone directly. |
| `besm6_media_dpi_copy_physio_from_slot(int slot)` | Copy a dense slot to the physIo clone (used by `+DISK`). |
| `besm6_media_dpi_configure_physio(int present, int mapped_drum)` | Set physIo presence and `MapDrumToDisk` threshold (63 disables). |
| `besm6_media_dpi_configure_volume(int slot, int64_t id, int present, int writable)` | Volume catalog entry. |
| `besm6_media_dpi_configure_unit(int unit, int64_t tape_id, int present, int writable)` | Device attachment, mirroring `media_config_we_i`. |
| `besm6_media_dpi_set_file_catalog(int on)` | Enable the embedded file catalog. |
| `besm6_media_dpi_add_file(int64_t disc, int64_t name, int slot, int zones)` | Add a file; returns its 1-based index. |
| `besm6_media_dpi_set_scratch_slot(int slot)` | Force a scratch destination slot. |

The hybrid testbench maps: `+DRUM0/1/14/16/17`, `+DISK`, `+DISK_UNIT`,
`+DISK_RW`, `+TAPE_ID`, `+MAP_DRUM`, `+VOLUME0..2`, `+VOLUMEn_ID`,
`+VOLUMEn_RW`, `+VOLUMEn_PRESENT`, `+FILE_CATALOG`, `+FILE_DISC`,
`+FILE_NAME`, `+FILE_INDEX`, `+FILE_SLOT`, `+FILE_ZONES`.

## Vendor model integration notes

The source was copied from
`C:\projects\b6-rtl-ee-media-cpp\media_cpp\`:

- `media_model.h/.cpp` copied unchanged;
- `media_dpi.h/.cpp` copied as `media_capi.h/.cpp` (only the include name
  changed) because both the adapter and the vendor C ABI are named
  `media_dpi.cpp`; Verilator's makefile uses basenames, so the two objects
  collided.

The vendor model's 211 directed checks remain the model's own validation. The
hybrid adds: a DPI shim protocol test, smoke/hello exact comparison, and
`assem` exact state/32768-word memory/1302-byte output comparison.

## Supported / bounded (summary)

The full table is in `hybrid/vendor/README.md`. Key points:

- *57: floor, delay, Forex, ASSIGN/RELEASE/FIND, `077777` VOLUME_OPEN /
  FILE_SEARCH / FILE_OPEN / SCRATCH_OPEN.
- *70: drums 0..23, disk units 24..55, full-zone and sector transfers,
  physIo `MapDrumToDisk(17,24)`, lazy zero disks, bounds/read-only drops.
- *71: flags 4 terminal output with NUL/end/LF, flags 0 no-op.
- Explicit traps: unknown opcodes/units, *57 EA 1/2/4/6/7, *71 puncher/input,
  invalid catalog/file operations, missing terminator, unwritable private
  mount, dirty source, no absent slot.
- Not modelled: host file I/O/creation, physical disk geometry, seek timing,
  rotation, ECC, DRAM timing, DMA, full C# equivalence.

## Remaining blockers / next steps

1. **Cycle accuracy**: the shim is not cycle-accurate. Any test that asserts
   service latency or exact cycle counts must use the RTL media on Icarus.
2. **Cycle count is not a signoff metric**; final architectural state, memory
   and output are the checks here.
3. **Fixture coverage**: `smoke`, `hello` and `assem` are the documented exact
   fixtures, and the fast D variant has now run all **13/13** hosted `.dub`
   files exact through `--hybrid-exe` (state, 32768 memory, output). This is a
   hybrid pre-screen result, not full-RTL media signoff. Some examples need file
   catalogs, multiple volumes, writable private mounts or physIo bootstraps;
   the model supports them, but the hybrid harness must be given the matching
   images and plusargs.
4. **Plugin/plotter/puncher** and some *57 controls are explicit unsupported
   traps in the model, as in the RTL boundary.
5. **Maintenance**: `hybrid/vendor/` is a copy. Re-copy it when the standalone
   media model changes; keep the `media_capi` rename.
6. **Windows build plumbing**: the Verilator `--binary` build needs a `make` on
   PATH and a POSIX `sh`; the scripts provide both. The RTL changes themselves
   are portable.

## Reproduction

```powershell
# Build
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hybrid/build_hybrid_machine.ps1

# Smoke/hello exact comparison against Icarus
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hybrid/check_hybrid.ps1

# assem exact comparison against Icarus
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hybrid/check_assem_hybrid.ps1 `
  -FixtureDir "$env:TEMP\opencode\assem-hybrid\run1\assem\rtl-fixture"

# DPI shim/model self-test
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hybrid/run_media_dpi_selftest.ps1
```
