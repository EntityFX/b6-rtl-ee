# Paging and swapping: BESM-6, besm6.net and this RTL

This document records how BESM-6 paging/swapping worked, what the C# reference
`besm6.net` actually implements, and the design chosen for this repository's
FPGA profiles (32/64/128K SRAM + SD media).

## 1. Historical BESM-6

Sources: `besm6.net/book/02-architecture.md` §2.2.3, §2.3.2–2.3.3;
`book/06-peripherals.md` §6.1.2–6.1.3;
`book/specs/БЭСМ6-ТО-IX-описание-системы-команд.md` §8.32;
`book/specs/БЭСМ6-ТО-III.I-часть1-устройство-управления.md` §3.3;
`book/fortran-1976/01-besm6.md` (`*70`, TAPE, DRUM);
`docs/besm6-sdd.md` appendix Б.4 (M17).

### 1.1. Address translation

Authoritative sources: `БЭСМ6-ТО-I-общее-описание-машины` §3.2, §4.7;
`БЭСМ6-ТО-IX-описание-системы-команд` §4.30.

- 15-bit **mathematical (virtual) address** = **5-bit sheet number**
  (`addr[14:10]`) + **10-bit offset** (`addr[9:0]`).
- Sheet = **1024 words**; mathematical space = **32 sheets** = 32K words.
  In the original specification a "page"/"лист" is 1024 words, not 64.
- **Регистр приписки (РП)** — 32 registers, one per mathematical sheet.  Each
  holds the **physical sheet number**, which is *wider* than the 5-bit
  mathematical number: 6 bits for 64K (64 physical sheets), 7 bits for 128K
  (128 physical sheets).
- Translation: `paddr = (physical_sheet << 10) | offset`.
- A zero assignment register means the sheet is "closed"; an access raises the
  protection interrupt.  Separate 4×8-bit protection registers (РЗ) gate
  operand/fetch access; the supervisor loads РП/РЗ with `ЗпР (002)`.
- The wider physical sheet number is exactly why a fixed 15-bit program
  address can reach 64K/128K of physical memory: 32K is directly visible and
  the rest is selected by the assignment registers under supervisor control.
  (`БЭСМ6-ТО-I` §3.1: "прямая адресация 32К слов и косвенная — до 128К".)
- **Associative memory**: 16 entries (tag + 48-bit word + busy), a cache in
  front of main memory; not the page table.

> Note: some secondary descriptions (e.g. `besm6.net/book/02-architecture.md`
> §2.2.3) give 512 pages of 64 words with 9-bit physical page numbers.  That
> contradicts the original technical description above and the repo's RTL/C#
> model, which both use 32 × 1024-word sheets.

### 1.2. Protection and M17

- Protection is page-based: read/write/execute/supervisor. User mode cannot
  change РПА; only supervisor can.
- `M17` (decimal 17, octal `M21B`) controls:
  - bit 0 `AssignmentBlocked` — disable page assignment (direct physical);
  - bit 1 `ProtectionBlocked` — disable operand protection;
  - bit 2 `StopOnInternalInterrupt`;
  - bit 3 `StopOnControlInterrupt`;
  - bit 4 `MatchWriteAddress`;
  - bit 10 `ExternalInterruptsBlocked`;
  - bit 11 `AutomaticB`.
- M17 has **no bank/page bits**; the 512K extension is in the page-assignment
  table (RP/RZ groups).

### 1.3. Drums, disks and swapping

- Drums (НМБ-50, 50–500K words, 10–20 ms) were used for early OS swapping and
  system programs.
- Disks (НМД-50, 30–100 ms) provided file storage and page swapping.
- `*70` (also `TAPE`, `DRUM`) is the external-storage extracode; the OS
  ("Дубна"/ДИСПАК) owns the paging policy.
- Historical `033` (`ОВУ`) with EA `0001..0007` carries the exchange control
  word (`БЭСМ6-ТО-IX` §8.32):
  - bit 18 — direction (write to main memory from drum/tape);
  - **bit 19 — page exchange with drums (1) vs sector exchange (0)**;
  - bits 8–10 — drum number; bits 3–7 — track; bits 1–2 — sector;
  - bits 13–17 — main-memory page number;
  - bits 11–12 — paragraph (quarter page) for sector exchange;
  - bit 21 — service words only; bit 22 — block writes on error;
    bit 23 — overlay read code.
- Fortran-MADLEN (`book/fortran-1976/03-madlen.md`): page array `P` must be
  **1024-aligned**; sector array `S` — **256-aligned**.

## 2. What besm6.net actually implements

The C# reference is a **model**, not the historical 32×1024-word assignment
hardware.

### 2.1. Page assignment

`src/Besm6.Processor/Memory/PageAssignment.cs`:

- `PageSize = 1024`, `PageCount = 32` → **32 pages × 1024 words** (32K virtual).
- `PhysicalPageCount` = 32 (`Classical32K`) or **512** (`Simh512K`, 512K words).
- `SetPhysicalPage`, `ImportAssignmentGroup` (RP0..RP7, four pages per group),
  `ImportProtectionGroup` (RZ0..RZ3).
- Translation: `paddr = physical_page * 1024 + (vaddr % 1024)`.
- `AssignmentBlocked` → direct physical; instruction page 0 is closed for
  fetch; operand protection mask is per page.
- **No present/modified/referenced and no page-fault** in this model; the host
  or guest OS sets the assignment explicitly.
- `Simh512K` uses the selected SIMH RP encoding (5 low bits + interleaved high
  bits, mask 511); this is a compatibility contract, not historical wiring.

`src/Besm6.Processor/Memory/PhysicalMemory.cs`:

- 32K or 512K words; 50-bit storage word (2 control + 48 data).
- No timing, no DRAM, no automatic swap.

`MemoryConfiguration.cs`: `Classical32K` / `Simh512K`; 128K is not a named
configuration but can be expressed as 128 physical pages of 1024.

### 2.2. E70 transfers

`src/Besm6.Runtime/Extracodes/HostedStorageService.Transfers.cs`:

- disk units 24..55: `zone = ctrl[11:0]`, `page = ctrl[34:30]`,
  `memAddr = page << 10`, transfer **1024 words**;
- drum: `tract = ctrl[4:0]`, `sector = ctrl[7:6]`,
  `paragraph = ctrl[25:24]`, `sectIo = ctrl[47]`, `physIo = ctrl[38]`,
  `rawSect = ctrl[35]`; full page or 256-word sector;
- `TapeImage`: **1024 words/page**, 6 bytes/word; sector = 256 words;
  disk = 288 zones.

So the C# model moves **1024-word pages** and **256-word sectors**; paging
policy is explicit, not fault-driven.

## 3. Gap in this RTL

- `besm6_mmu.sv`: **32 pages × 1024**, 64 entries, protection and ROM window;
  paddr is 19-bit inside the module but the SoC top truncates to 15 bits.
- No present/modified/referenced bits, no page-fault, no swap, no TLB.
- `besm6_media.sv` E70 supports disk zone/sector and drum tract/sector; the
  control-word coverage should be checked against the C# E70 decoder.
- M17 `AssignmentBlocked`/`ProtectionBlocked` are not full RTL bits.
- `besm6_mem_controller`/`sram_addr_o` are 15-bit; 32/64/128K needs 17-bit
  physical addressing.

## 4. Chosen design for this repository

### 4.1. Granularity

Use **1024-word pages** (C#/media compatible), not the historical 64-word page:

- page = 1024 words = 6144 B = **12 SD sectors**;
- sector = 256 words = 1536 B = **3 SD sectors**;
- disk = 288 zones × 1024 words.

This is a deliberate modernization: the historical 64-word page is smaller
than one SD sector, so it would waste SD bandwidth. The **mechanism** (fault →
swap → PTE update) is preserved.

### 4.2. PTE

For `PHYS_PAGES = 32/64/128` (32/64/128K), `PAGE_SIZE = 1024`:

```text
PTE = { present, modified, referenced, r, w, x, supervisor, ppn[6:0] }
```

- `ppn` width = `$clog2(PHYS_PAGES)` (5/6/7 bits);
- `present=0` → page fault;
- `modified` set on write; `referenced` set on read/write/fetch;
- protection checked unless `protection_blocked` (M17 bit 1);
- `assignment_blocked` (M17 bit 0) → direct physical address.

### 4.3. Page-fault and swap

- New fault output: `page_fault_o`, `fault_addr_o[14:0]`, `fault_cause_o`
  (not-present / protection / supervisor / ROM-write).
- OS/host handler swaps the page via E70:
  - page = 1024 words = 12 SD sectors;
  - write-back only if `modified`;
  - clear `modified` after write-back;
  - load a new page and update PTE `present=1`.
- The CPU-side MMU never invents a service result; a missing page is a fault.

### 4.4. RP/RZ import

Provide CSR/MMIO registers compatible with the C# model:

- `RP0..RP7`: four 5-bit page numbers per group (or 7-bit for 128 pages);
- `RZ0..RZ3`: eight protection bits per group;
- on write: flush/invalidate page-translation buffers (if a TLB exists) and
  publication buffers.

### 4.5. TLB / associative memory

Optional: 16-entry TLB (tag vpage + PTE), not required for functional paging.
The historical associative memory was a data cache, not a TLB; keep them
separate.

## 5. RTL interface (planned `besm6_mmu_paged`)

```systemverilog
module besm6_mmu_paged #(
  parameter int PAGE_SIZE   = 1024,
  parameter int VIRT_PAGES  = 32,
  parameter int PHYS_PAGES  = 32,   // 32/64/128
  parameter int PHYS_ADDR_W = 15    // 15/16/17
) (
  input  logic clk, rst, clear_i,
  input  logic [14:0] vaddr_i,
  input  logic        fetch_i, write_i,
  input  logic        supervisor_i,
  input  logic        assignment_blocked_i,
  input  logic        protection_blocked_i,
  output logic [PHYS_ADDR_W-1:0] paddr_o,
  output logic        fault_o,
  output logic [1:0]  fault_cause_o,
  output logic [14:0] fault_addr_o,
  // PTE CSR / RP / RZ import
  input  logic        pte_we_i,
  input  logic [4:0]  pte_index_i,
  input  logic [15:0] pte_wdata_i,
  output logic [15:0] pte_rdata_o,
  input  logic        rp_we_i,
  input  logic [2:0]  rp_group_i,
  input  logic [47:0] rp_wdata_i,
  input  logic        rz_we_i,
  input  logic [1:0]  rz_group_i,
  input  logic [47:0] rz_wdata_i
);
```

This is a **new module**; the existing `besm6_mmu` stays the default for
13/13. A paged SoC top selects the new module and exposes the fault output.

## 6. FPGA integration (32/64/128K + SD)

| Profile | 32K | 64K | 128K | Paging |
|---|---|---|---|---|
| A200T | BSRAM | BSRAM | BSRAM | paged MMU + SD swap |
| Zynq-7020 | BRAM | BRAM | external SRAM/PS DDR | paged MMU + PS SD |
| Tang 138K | BSRAM | BSRAM | DDR3/external | paged MMU + RISC-V SD |

- Main memory 32/64/128 pages of 1024 words.
- Media: `besm6_media` external `mem_rd_*`/`mem_wr_*` → SD backend (SPI or
  RISC-V/ARM service).
- Page swap: E70 page (12 sectors) / sector (3 sectors).
- SD image format: 6 bytes/word, 1024 words/page.

## 7. Verification plan

- Directed: translation, present/modified/referenced, page-fault causes,
  protection, supervisor bypass, assignment_blocked, ROM-window.
- RP/RZ import: 8 RP groups, 4 RZ groups, round-trip.
- 32/64/128 pages: identity and remap tests.
- E70 swap: page read/write, dirty write-back, sector transfer, bounds.
- Regression: default 32K 13/13 exact remains unchanged; new paging tests are
  additive.
- No native OS boot claim; paging/swapping is a functional mechanism.

## 8. Non-claims

- This is not a native OS boot proof.
- The historical 32×1024-word assignment table is **not** reproduced
  bit-for-bit; the chosen model is the 1024-word C#/media-compatible page with
  fault/swap added.
- No DRAM timing, seek latency, ECC or physical controller claims.

## 9. Implemented standalone module: `besm6_mmu_paged`

`sv/rtl/besm6_mmu_paged.sv` implements the contract above as a new module.
The default `besm6_mmu` and `besm6_soc_complete_top` are unchanged.

- Parameters: `PAGE_SIZE=1024`, `VIRT_PAGES=32`,
  `PHYS_PAGES=32/64/128`, `PHYS_ADDR_W=15/16/17`.
- PTE (low bits of the 16-bit CSR word):
  `{present, modified, referenced, supervisor, x, w, r, ppn[PPN_W-1:0]}`,
  with `PPN_W = $clog2(PHYS_PAGES)`.
- Translation: `paddr = ppn*PAGE_SIZE + (vaddr % PAGE_SIZE)`.
- Fault causes: none, not-present, protection, supervisor, ROM-write,
  bad access. `paddr_o` is zero on a fault; `fault_addr_o` is the virtual
  address.
- `protection_blocked_i` skips the r/w/x and RZ checks. `supervisor_i`
  satisfies the PTE supervisor-only bit but does not by itself bypass
  r/w/x or RZ. A ROM window over virtual pages rejects writes regardless
  of supervisor mode and of the PTE w bit.
- `assignment_blocked_i` is the compatibility mode (`paddr = vaddr`, no
  PTE lookup, no faults). Its reset default is 1; software initializes the
  PTEs/RZ and then clears it. PTEs reset to present=0 (all unmapped).
- `referenced` is set by any successful paged fetch/read/write, `modified`
  by a successful paged write. Direct compatibility accesses do not change
  PTEs.
- PTE CSR: `pte_we_i`/`pte_index_i`/`pte_wdata_i`/`pte_rdata_o`.
- RP0..RP7: group `g` covers virtual pages `4g..4g+3`; page `4g+j` takes
  `rp_wdata_i[j*PPN_W +: PPN_W]` (5 bits for 32 pages, 7 bits for 128).
  RP writes only the PPN; present/permissions are unchanged.
- RZ0..RZ3: group `g` is `rz_wdata_i[7:0]`, one bit per virtual page;
  bit `n` protects page `8g+n` for operand reads/writes (fetch unaffected).

Checks: `tests/test_besm6_mmu_paged.py` (Icarus, 32/64/128), plus
`synth/paging/besm6_paging.f` for standalone Slang/Yosys elaboration.

SoC integration (not done in this branch):

- Replace the two `besm6_mmu` instances in `besm6_soc_mmu_top` /
  `besm6_soc_complete_top` with `besm6_mmu_paged`, using `PHYS_PAGES` and
  `PHYS_ADDR_W` from the selected memory profile.
- Zero-extend `paddr_o` to the 24-bit bus address. The memory controller
  and SRAM adapter must consume the wider physical address for 64/128K.
- Drive both instances with the same PTE/RP/RZ write ports and with the
  SoC CSR `assignment_blocked`/`protection_blocked` bits (M17 bits 0/1).
  Reset the CSR assignment-blocked bit to 1.
- Two instances mean two copies of the PTE array. A data-side write sets
  `modified` only in the data copy; a fetch-side read sets `referenced`
  only in the fetch copy. Either merge/OR the ref/mod bits on PTE CSR
  reads (and keep writes broadcast), or refactor to one shared PTE table
  with two lookup ports. Do not let software observe half the status bits.
- Latch `fault_o`/`fault_cause_o`/`fault_addr_o` per fetch/data request,
  answer the faulted request with ready+error (as the current MMU top
  does), and expose the cause/address to the page-fault/swap handler.
- Keep `besm6_mmu` as the default for the 13/13 regression.
