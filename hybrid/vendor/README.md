# BESM-6 media model (C++)

Standalone, deterministic C++ implementation of the BESM-6 media service
semantics used by `*57`, `*70` and `*71`.  It is aimed at the **hybrid path**:
the media RTL in `sv/rtl/services/besm6_media.sv` remains the sign-off reference, and
this model can be called from a Verilator DPI-C shim instead of instantiating
that RTL.

There is **no machine/Verilator integration in this directory**, no cycle
timing, and no host filesystem access.  It is a functional model with the same
dense disk/drum storage layout, volume-catalog allocation policy and
file-catalog protocol as the RTL, within the boundary documented below.

## Files

| File | Purpose |
| --- | --- |
| `media_model.h` / `media_model.cpp` | `besm6_media::MediaModel`: dense drums/disks, volume catalog, units 24..55, E57/E70/E71, embedded file catalog, traps. |
| `media_dpi.h` / `media_dpi.cpp` | C ABI (`besm6_media_*`) suitable for DPI-C / `ctypes`. |
| `tests/media_model_tests.cpp` | Directed C++ tests mirroring the supported subset of `tests/test_besm6_media.py`. |
| `tests/test_media_cpp.py` | Builds and runs the C++ tests; skips when no compiler is available. |
| `CMakeLists.txt` | Static library + test target. |

## Build and run

Direct compiler (MinGW on the dev image lives at `C:\mingw64\bin\g++.exe`):

```powershell
g++ -std=c++17 -O2 -static -I media_cpp `
  media_cpp\media_model.cpp media_cpp\media_dpi.cpp `
  media_cpp\tests\media_model_tests.cpp -o media_model_tests.exe
.\media_model_tests.exe
```

(`-static` keeps the Windows test executable independent of the MinGW
runtime DLLs; the Python runner uses it automatically on Windows.)

Expected tail:

```text
MEDIA_CPP_SUMMARY pass=211 fail=0
MEDIA_CPP PASS
```

Python unittest (rebuilds in a temp directory, skips if no compiler):

```powershell
python -X utf8 media_cpp\tests\test_media_cpp.py -v
```

CMake:

```powershell
cmake -S media_cpp -B media_cpp\build
cmake --build media_cpp\build
ctest --test-dir media_cpp\build --output-on-failure
```

## Storage layout

All words are 48-bit values in `uint64_t`; only the low 48 bits are used.

| Region | Size | Index |
| --- | --- | --- |
| Drums | 24 banks × 32768 words | `bank * 32768 + word` |
| Disk slots | `volume_slots` × 294912 words | `slot * 294912 + zone * 1024 + word` |
| physIo clone | 294912 words | `zone * 1024 + word` (independent copy) |

Default `volume_slots = 3` matches the RTL default.  A disk image is a dense
288-zone image: 1024 words per zone, no physical geometry, no rotation/seek
timing, no ECC.

## C++ API

`#include "media_model.h"` and use `besm6_media::MediaModel`.

| Group | Members |
| --- | --- |
| Lifecycle | `MediaModel(int volume_slots = 3)`, `reset()` (service state only; memory/images/catalog persist) |
| Guest memory | `read_word(addr)`, `write_word(addr, value)`, `memory()` |
| Registers | `set_m(reg, value)`, `m(reg)` (M0 = 0, M1..M15 writable) |
| Service | `ServiceResult service(int opcode, int ea, uint64_t a, int r = 0)` |
| Volumes | `configure_volume(slot,id,present,writable)`, `volume(slot)`, `volume_slots()` |
| Images | `read/write_disk_word`, `read/write_drum_word`, `clear_*`, `read/write_physio_word`, `copy_physio_from_slot` |
| Attachment | `configure_unit(unit, tape_id, present, writable)` (mirrors `media_config_we_i`) |
| Inspection | `unit(unit)`, `unit_valid`, `find_unit(id)`, `*_mask()`, `owned_slot_mask()` |
| File catalog | `add_file(disc, name_word, slot, zones)`, `clear_files`, `set_file_catalog_enabled`, `configure_scratch_slot` |
| Terminal | `output()`, `take_output()`, `take_char()`, `clear_output()` |

`ServiceResult` carries `status` (`kDone`, `kTrap`, `kUnsupported`), `a`,
`a_write`, `done`, `trap`, `unsupported`, `halt` (always false) and a
diagnostic `message`.  A trap is a deliberate data/structural refusal; an
unsupported status additionally means the operation/mode is not modelled
(the same split as `trap_o` / `unsupported_o` in the RTL).

Opcodes are the decimal service-bus values used by the RTL: `47` (`*57`),
`56` (`*70`), `57` (`*71`).

## C ABI / DPI interface

`#include "media_dpi.h"` (C-compatible).  The handle is opaque:

```c
besm6_media_model *besm6_media_create(int volume_slots);
void besm6_media_destroy(besm6_media_model *);
void besm6_media_reset(besm6_media_model *);

uint64_t besm6_media_read_mem(besm6_media_model *, uint32_t addr);
void besm6_media_write_mem(besm6_media_model *, uint32_t addr, uint64_t value);
void besm6_media_set_m(besm6_media_model *, int reg, uint16_t value);

int besm6_media_service(besm6_media_model *, int opcode, int ea, uint64_t a,
                        int r, uint64_t *out_a, int *out_a_write,
                        int *out_halt, char *message, int message_capacity);
```

`besm6_media_service` returns `BESM6_MEDIA_DONE` / `BESM6_MEDIA_TRAP` /
`BESM6_MEDIA_UNSUPPORTED`, fills `out_a` and `out_a_write` (A register write
enable), and copies a diagnostic into `message`.  `out_halt` is always 0.
Map the return value to the RTL handshake as
`done_o = (status == BESM6_MEDIA_DONE)`,
`trap_o = (status != BESM6_MEDIA_DONE)`, and
`unsupported_o = (status == BESM6_MEDIA_UNSUPPORTED)`.

The rest of the ABI exposes volume/catalog/image configuration, unit
inspection, the embedded file catalog and character draining
(`besm6_media_take_char` returns `-1` when empty).  Slot masks are 32-bit, so
keep `volume_slots <= 32`; the RTL default is 3 and the extra-slot test uses 5.

## Supported semantics

| Area | Behaviour |
| --- | --- |
| `*57` EA=0 | `A = floor(A)`, A write enabled. |
| `*57` EA=3 | Hosted delay no-op. |
| `*57` EA=5 | Forex compatibility: `A = 0`. |
| `*57` EA>=010 | ASSIGN (`02000`), RELEASE (`04000`) and FIND (`010`) using the accumulator bitmask/id. |
| ASSIGN | Unit taken from **M[13] & 0x7F**; only 24..55 accepted. Same id on a mounted unit succeeds without rebinding; a different id traps. |
| ASSIGN read-only | Shares a clean catalog slot with no writable owner. |
| ASSIGN writable | Never binds the catalog slot. Copies the whole 288-zone source image into the **lowest catalog-absent, unowned** slot. Traps on a dirty source, no absent slot, or a write request on a read-only catalog volume. |
| RELEASE | C# bitmask bit `47 - (unit - 24)`; EA bit 5 ("ready") suppresses the mask but still succeeds. A=0. |
| FIND | Per-tape-id index (most recent mount), fallback to the **oldest remaining insertion-order match** after release. Id 0 is not a wildcard. File/scratch mounts are not findable. |
| Volume catalog | `id/present/writable` per dense slot, queried by ASSIGN. `configure_volume` lets the shim push external catalog state. |
| `*57` `077777` | Key check; VOLUME_OPEN (`0`, local/home/tmp discs), FILE_SEARCH (`2`), FILE_OPEN (`3`), SCRATCH_OPEN (`4`). |
| FILE_SEARCH | List records at `+1,+2,+3`, next `+4`, `1<<47` terminator; reply low 29 bits = index, bits 47:42 = 0/16/8. |
| FILE_OPEN | Item offset `[28:0]`, write bit `29`, unit `[41:36]`; error 0/8/16 written to bits 47:42; success binds the nominated dense slot. |
| SCRATCH_OPEN | Zones = `max(1, size*32)`, bounded to 288; binds a zeroed slot, writable. |
| `*70` drum | Full tract (1024 words), sectIo (256), paragraph, rawSect; physIo follows `MapDrumToDisk(17,24)` using the independent clone. |
| `*70` disk | Unit 24..55, zone `[11:0]`, page `[34:30]`; full-zone read/write. |
| `*70` lazy disk | An unmounted unit is mounted as an empty **read-only** 288-zone image in the lowest unowned slot, like C# `MountTape(0, unit)`. Reads return zeros; writes drop. |
| `*70` bounds | A read past the mounted zone limit/288 zero-fills; an out-of-range or read-only write is dropped (C# `TapeImage`). |
| `*70` seek | Disk seek bit `40` is a non-data no-op before mount/range checks. |
| `*71` flags=4 | Emits 6 bytes per word from start until NUL or end address; appends one ASCII LF. Start/end are `(offset + M[reg]) & 0x7FFF`. |
| `*71` flags=0 | No-op success. |
| Errors | Structural/data failures trap; unimplemented modes are also marked unsupported. No silent success for unknown units/opcodes. |

## Unsupported / deliberately bounded

| Item | Model behaviour |
| --- | --- |
| `*57` EA 1,2,4,6,7 | Unsupported trap. The RTL refuses these; C# has a plotter (`2`) / pause (`7`) that this media block does not own. |
| `*57 077777` ops 1,5,6,31, unknown | Unsupported trap (C# throws for release-volume/release-file/release-all/change-status). |
| `*71` flags 1 (puncher), 6 (terminal input), any other | Unsupported trap. |
| Real host file I/O / file creation | Not modelled. The file catalog is an in-memory table supplied via `add_file`. Write-mode search for an unknown name returns index 0 (error 8); C# would create a new host file when the directory exists. |
| File bytes | The shim must place the file image into the nominated dense slot before FILE_OPEN; the model never reads host files. |
| Scratch slot nomination | If no slot is configured, the model picks the lowest catalog-absent, unowned slot and zeroes it (the "external catalog materializes a zeroed image" contract). Use `configure_scratch_slot` to force one. |
| Puncher/plotter/Gusev tape control | Not modelled. |
| Physical disk geometry, seek timing, rotation, ECC, DMA | Not modelled; transfers are immediate word copies. |
| Drum banks outside 0..23, disk units outside 24..55 | Explicit unsupported trap. |
| E64 print flush | The standalone model has no deferred `*64` stream, so E71 emits immediately. A hybrid shim must flush E64 before calling E71 to preserve C# ordering. |
| physIo clone bootstrap | The clone is explicit (`configure_physio`, `copy_physio_from_slot`); the model does not know a bootstrap image. Configuring unit 24 present sets the clone-present flag, matching the RTL side effect. |
| Full C# equivalence | Not claimed. Only the directed cases listed in the tests are asserted. |

## Notes on ambiguous corners

- `*57` treats addresses `>= 010` as tape ops.  The C# reference uses `>= 8`;
  this model follows the RTL (`ea >= 010`), which is the sign-off reference.
- The RTL refuses an ASSIGN write request when the catalog volume is
  read-only even though a private copy could theoretically be synthesized.
  This model mirrors that explicit trap.
- A writable mount always needs an **absent** slot.  A present catalog image is
  never overwritten by a private copy.
- Dirty tracking covers **live writable owners** only.  An image mutated by a
  configuration/direct mount stays mutated after release, exactly as the RTL
  header describes ("environment-owned image").
- The RTL's FIND fallback walks remaining findable units in insertion order
  after the indexed unit is released.  The model reproduces that with per-unit
  8-bit mount sequence numbers rather than a physical `_disksByTapeId` table.
- The embedded file catalog returns error 16 ("disk busy") when the target unit
  is already mounted; this is equivalent to the RTL's external busy bit for the
  cases tested here.

## Plugging into a Verilator DPI shim

The shim owns the handle and replaces the `besm6_media` instance.  For the
`*57`/`*70`/`*71` service dispatch it must:

1. **Reset**: call `besm6_media_reset` on the machine reset (or after the
   bootstrap image/catalog have been loaded).  Images, catalogs and the guest
   memory buffer persist by design; clear/refill them yourself if the machine
   memory is cleared.
2. **Serve synchronously**: call `besm6_media_service(opcode, ea, a, r)` where
   the RTL would assert `start_i`.  The model is not cycle-accurate, so
   `done`/`trap`/`unsupported` can be returned in the same cycle; no `busy`
   state or memory handshake is needed.
3. **Keep service memory coherent**: E70 reads/writes 1024-word pages; E71
   reads text; E57 FILE_* walks guest lists; `*57` control words come from
   memory.  The simplest correct integration copies the 32K-word guest memory
   into the model (`besm6_media_write_mem`) before a media service and copies
   it back after.  A performance-conscious shim can instead keep the model's
   memory canonical for media-visible pages.
4. **Apply the A result**: if `out_a_write` is non-zero, write `out_a` to the
   machine A register.  Map `TRAP`/`UNSUPPORTED` to the machine trap path and
   surface the diagnostic message.
5. **Drain characters**: after E71, repeatedly call `besm6_media_take_char`
   and drive `char_o`/`char_we_o` for each byte (including the final LF).
6. **Push environment state**: call `besm6_media_configure_volume` when the
   volume catalog changes, preload images with `*_disk_word`/`*_drum_word`,
   and configure the physIo clone if `*70` physIo is used.  For file mounts,
   populate `add_file` and place the bytes in the nominated dense slot.
7. **Flush E64 first**: before invoking E71 flags=4, flush the pending print
   line, because the model has no deferred-print handshake.
8. **Probe state if needed**: the unit/mask accessors expose the same
   observable state as `media_probe_*`/`media_*_mask_o` for debug and
   assertions.

Verilog-side sketch (wrap the C names if your DPI type mapping needs it):

```systemverilog
import "DPI-C" context function chandle besm6_media_create(input int slots);
import "DPI-C" context function void besm6_media_destroy(input chandle h);
import "DPI-C" context function int  besm6_media_service(
    input chandle h, input int opcode, input int ea, input longint unsigned a,
    input int r, output longint unsigned out_a, output int out_a_write,
    output int out_halt);
import "DPI-C" context function int besm6_media_take_char(input chandle h);
```

The C entry point is declared `besm6_media_model *` rather than `void *`; a
one-line C wrapper that takes `void *` is usually the cleanest way to bind it
to a Verilog `chandle`.

## Test coverage

`media_cpp/tests/media_model_tests.cpp` prints one `MEDIA_CPP_PASS <name>`
line per check (211 checks in the current suite).  It covers:

- E57 floor, delay, Forex, control refusals.
- E71 plain and register-relative output, NUL handling, LF, flags 0/1.
- E70 drum full-tract and sector transfers, drum write/readback.
- E57 ASSIGN same/different id, FIND, RELEASE and post-release state.
- First writable private mount, image copy, source isolation, release/reuse.
- Read-only sharing, E70 read, dropped write and write-to-RO trap.
- E70 lazy mount/zero image, FIND of the lazy id-0 image and its release,
  out-of-zone read/write, disk seek no-op, physIo clone independence.
- E70 disk fixture read/write through both A and a memory control word.
- FIND most-recent/insertion-order fallback.
- FILE_SEARCH found/not-found/no-access, FILE_OPEN success/busy/no-access,
  FILE_OPEN/SCRATCH binding and E70 access, missing terminator/catalog,
  oversized scratch and bad units.
- Missing volume, invalid M[13], no-absent-slot, dirty-source and unknown
  opcode refusals.
- C ABI smoke path (create, catalog, service, unit probe, E71, char drain).
