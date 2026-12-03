# BESM-6 on Zynq-7020 (`fpga/zynq`)

PL runs the BESM-6 CPU/SoC and main memory; the PS (ARM) owns SD/FAT, the
media image store, the file catalogue and the page-swap policy. This profile
is built on the shared parameterized layer merged from main and adds only the
Zynq-specific pieces (PS main-memory window, AXI-Lite control/catalog/mailbox
and media-store bridge).

## Status and non-claims

- **Static checks only.** Slang, Icarus and Yosys read/elaborate the PL top;
  a functional smoke simulation runs with a PS-side AXI model.
- **No Vivado/Petalinux run, no implementation, no bitstream, no timing
  closure, no fmax/utilization claim.** There is no Zynq board or SD card in
  this repository.
- The SD/FAT and swap code under `ps/` is a skeleton, not a hardware-proven
  service.
- Default 32K `PAGED_MMU=0` direct behaviour is the shared SoC default; the
  shared RTL is byte-identical to master. The canonical 13/13 hosted `.dub`
  regression is therefore unchanged by this directory (only additive files
  and opt-in parameters).

## Memory profiles (three configurations)

| Profile | `MEM_WORDS` | `PHYS_ADDR_W` | Backend | Notes |
|---|---:|---:|---|---|
| 32K words (default) | 32768 | 15 | `besm6_mem_bsram` | 1.5 Mb array; historical direct path |
| 64K words | 65536 | 16 | `besm6_mem_bsram` | 3.0 Mb array; ~61% of 7020 BRAM on paper |
| 128K words | 131072 | 17 | `besm6_mem_extsram` | 6.29 Mb > 4.9 Mb BRAM; external 48-bit SRAM |

The 7020 has about **4.9 Mb** of BRAM. 128K × 48 is **6.29 Mb**, so it cannot
be on-chip; that profile drives the shared external-SRAM pin set. A PS-DDR
backend is an alternative (the shared layer also has `besm6_mem_ddr3` for the
Gowin board; on Zynq the PS could serve a wider window instead of the external
SRAM). The build scripts select the backend with `EXTERNAL_SRAM`.

The CPU virtual address remains 15 bits. The MMU page map composes the wider
physical address (`sys_addr`/`paddr`); with MMU bypass on (reset default) only
the low 32K window is addressed, preserving the historical behaviour.

## Paging (opt-in)

`PAGED_MMU=0` (default) uses the historical `besm6_mmu` pair. `PAGED_MMU=1`
selects `besm6_mmu_paged` twice, with PTE/RP/RZ CSR access from the PS:

- PTE: 16 bits, 5-bit virtual-page index; `{present, modified, referenced,
  supervisor, x, w, r, ppn[PPN_W-1:0]}`, `PPN_W = 5/6/7`.
- RP0..RP7: four physical page numbers per group (RP import writes PPN only).
- RZ0..RZ3: eight operand-protection bits per group.
- Fault causes: not-present, protection, supervisor, ROM-write, bad access.
- The shared top ORs the fetch/data PTE readbacks and latches the fault
  cause/address; the PS reads `SWAP_STATUS` and services the swap.

Paging is enabled by clearing `MMU_CTRL[0]` (bypass) and setting
`PAGED_CTRL[0]`; `assignment_blocked`/`protection_blocked` are M17 bits 0/1.
The reset values are direct/no-paging.

E70 swap geometry (PS policy, `docs/paging-swap.md`):

- page = 1024 words = **12 SD sectors** (6144 B);
- sector = 256 words = **3 SD sectors** (1536 B);
- write back only when the PTE `modified` bit is set, then clear it;
- load the page, set `present=1`, clear the swap doorbell.

## Files

```
fpga/zynq/
  besm6_zynq.f                 synthesizable file list (shared RTL + Zynq)
  run_slang_check.ps1          structural elaboration, per profile
  run_iverilog_elab.ps1        Icarus parse/elaboration, per profile
  run_yosys_check.ps1          Yosys read_slang + hierarchy (+ submodule check)
  run_smoke.ps1                functional smoke with PS AXI model
  zynq7020.xdc                 board-agnostic clock/reset constraints
  bd/zynq7020_bd.tcl           Vivado block-design recipe (not run here)
  rtl/besm6_zynq_top.sv        Zynq PL top
  rtl/besm6_zynq_mem.sv        PS/CPU arbiter over shared memory backend
  rtl/besm6_zynq_axil_ctrl.sv  PS control/catalog/mailbox/PTE/swap registers
  rtl/besm6_zynq_media_axi.sv  media store AXI4-Lite master to PS DDR
  sim/besm6_zynq_media_stub.sv PS-side AXI media model (simulation only)
  sim/tb_besm6_zynq_smoke.sv   directed smoke test
  ps/besm6_ps_media.c          ARM media/swap skeleton
  ps/README.md                 PS/PL contract, register map, SD/FAT layout
```

## Reused vs Zynq-specific

Reused from the shared layer (no duplication):

- `besm6_soc_complete_top` with `MEM_WORDS`, `PHYS_ADDR_W`, `PAGED_MMU`;
- `besm6_mmu` (`PADDR_W`) and `besm6_mmu_paged` (faults, RP/RZ, PTE OR-merge,
  fault latch, `paging_enable_i`/`mmu_bypass_i`);
- `besm6_mem_controller` (`ADDR_W`) and the single-port memory backends
  `besm6_mem_bsram` / `besm6_mem_extsram`;
- (available, not selected) `besm6_media_sd_store` and `besm6_sd_spi`: the
  chosen split puts SD/FAT ownership on the ARM, so the PL media controller
  uses the PS DDR window through `besm6_zynq_media_axi` instead. A future
  build switch can instantiate the PL SD store and expose SD pins, at the
  cost of moving the FAT/cache policy into PL.

Zynq-specific:

- second PS word port/arbiter over the shared memory backend;
- AXI4-Lite control/catalog/mailbox/PTE/swap register block;
- AXI4-Lite media-store master with a reserved-DDR base;
- PS C skeleton and block-design/XDC recipe.

## PS/PL interface

Control: PS `M_AXI_GP0` → AXI4-Lite slave at `0x43C00000` (4 KiB). The full
field map is in `rtl/besm6_zynq_axil_ctrl.sv` and `ps/README.md`. Highlights:

- `SYS_CTRL`/`SYS_STATUS`, boot strap, `RETIRED`/`CPU_KH`/`CPU_A`;
- 16-byte output FIFO (`CHAR_DATA`/`CHAR_STATUS`);
- `FILE_*` mailbox (media holds `file_req_o` until `file_ack_i`);
- volume catalog slots 0..3 (`ID_LO/ID_HI/FLAGS/ZONES`);
- `MEDIA_CFG`/`TAPE_ID`/`APPLY`, `MEDIA_ADDR`/`DATA` window;
- `MEM_ADDR`/`DATA` window into PL main memory;
- `PAGED_CTRL`, PTE, RP/RZ, `SWAP_*` registers.

Media: PL `m_axi_media` is AXI4-Lite, 64-bit data, 32-bit address. One 48-bit
word per beat: `byte = MEDIA_AXI_BASE + (word << 3)`, `wstrb=8'h3F`. The block
design uses an AXI4-Lite→AXI3 converter into `S_AXI_HP0`; reserve the DDR
region with `memmap=16M$0x1F000000` (Linux) or a bare-metal linker section.
The ARM must use an uncached/coherent mapping (UIO/`dma_alloc_coherent` or
explicit cache maintenance).

## Address map

| Region | Address | Size | Owner |
|---|---|---:|---|
| PL control/catalog/mailbox | `0x43C00000` | 4 KiB | PS AXI4-Lite master |
| Media image DDR window | `0x1F000000` | 16 MiB | PL `m_axi_media` ↔ PS DDR |
| PL main memory | internal | 32/64/128K × 48 | PL |
| Media word map | word `0..1 966 079` | 15.7 MiB in 8-B slots | PL ↔ PS |

Media word map (matches `besm6_media`):
`unit*32768 + word` for drums 0..23; disks at
`0xC0000 + slot*294912 + zone*1024 + word`; then the physIo clone.

## SD/FAT layout (summary)

- SD images: **6 bytes/word**, big-endian word order.
- PL DDR window: **8 bytes/word** (one AXI beat, low 48 bits valid).
- page = 1024 words = 6144 B = 12 SD sectors;
- sector = 256 words = 1536 B = 3 SD sectors;
- disk volume = 288 zones × 1024 words;
- drums = 24 × 32768 words; disks = 3 catalog slots + physIo clone.
See `ps/README.md` for the directory layout and PTE field map.

## Boot flow

1. PL is configured (bitstream loading is a board flow; not in this repo).
2. PS writes the volume catalog and `MEDIA_CFG`, optionally preloads media
   images from SD into the DDR window.
3. PS chooses direct or paged operation:
   - direct (default): `MMU_CTRL[0]=1`, `PAGED_CTRL[0]=0`;
   - paged: program PTE/RP/RZ, then clear `MMU_CTRL[0]` and set
     `PAGED_CTRL[0]=1`.
4. PS releases the CPU (`BOOT_K`/`BOOT_H`/`BOOT_LOAD`) or lets the PL cold-boot
   ROM run.
5. PS polls `SYS_STATUS`/`pl_irq`, drains characters, services `FILE_*` and
   `SWAP_*` doorbells, and monitors `RETIRED`/halt.

## Build / check commands

The scripts source `C:\tools\b6-toolchain\env.ps1` when present.

```powershell
# Structural elaboration (all three memory profiles; add -Paged for paging)
pwsh -NoProfile -File fpga/zynq/run_slang_check.ps1 -Profile 32k
pwsh -NoProfile -File fpga/zynq/run_slang_check.ps1 -Profile 64k  -Paged
pwsh -NoProfile -File fpga/zynq/run_slang_check.ps1 -Profile 128k -Paged

# Icarus parse/elaboration
pwsh -NoProfile -File fpga/zynq/run_iverilog_elab.ps1 -Profile 32k

# Yosys read_slang + hierarchy (+ submodule check -assert)
pwsh -NoProfile -File fpga/zynq/run_yosys_check.ps1 -Profile 32k

# Functional smoke (32K BRAM, 64K BRAM, 128K external-SRAM model)
pwsh -NoProfile -File fpga/zynq/run_smoke.ps1 -Profile 32k
pwsh -NoProfile -File fpga/zynq/run_smoke.ps1 -Profile 64k
pwsh -NoProfile -File fpga/zynq/run_smoke.ps1 -Profile 128k
pwsh -NoProfile -File fpga/zynq/run_smoke.ps1 -Profile 32k -Paged
```

Equivalent manual parameter switches:

- Slang/Yosys: `-G MEM_WORDS=... -G PHYS_ADDR_W=... -G EXTERNAL_SRAM=... -G PAGED_MMU=...`
- Icarus top: `-Pbesm6_zynq_top.MEM_WORDS=...` etc.
- Smoke test macros: `-DBESM6_SMOKE_64K`, `-DBESM6_SMOKE_128K`,
  `-DBESM6_SMOKE_PAGED`.

## Verification evidence (this tree)

Commands were run with the local toolchain (Yosys 0.71/slang 12.1, Icarus 14).

- Slang: `besm6_zynq_top` 0 errors / 0 warnings for
  32K direct, 32K paged, 64K paged, 128K paged external.
- Icarus: `besm6_zynq_top` parses/elaborates for 32K, 64K, 128K (paged too).
- Yosys: `read_slang` + `hierarchy -check` PASS for 32K direct, 64K paged,
  128K paged; `check -assert` PASS on `besm6_zynq_axil_ctrl` and
  `besm6_zynq_media_axi`. Warnings are the pre-existing async-load notes in
  `besm6_media`/`besm6_mem_bsram`, not new errors.
- Smoke: PASS for 32K, 64K, 128K (external-SRAM model) and 32K/128K paged.
  Each direct run preloads hello.mem through the PS memory window, boots
  direct at K=0o1000, checks the output stream `2D 42 FE`, K=0o1001/H=1,
  retired=2, A=0, a media-word round-trip and the catalog readback. The paged
  run then clears the CPU, maps virtual page 0 to physical page 2, preloads
  hello at the translated physical address 0xA00, boots at virtual K=0o1000
  and requires the same output/retire state plus PTE `present`/`referenced`
  set. This exercises the shared `besm6_mmu_paged` in the Zynq top, not just
  the standalone MMU test.

Local default-path unit tests run on this tree:

```text
python -m unittest tests.test_besm6_mmu_paged tests.test_besm6_soc_complete \
                   tests.test_besm6_bus tests.test_besm6_a200t
Ran 24 tests ... OK
python -m unittest tests.test_besm6_rtl
Ran 12 tests ... OK
```

The full hosted golden `.dub` 13/13 run is not re-executed in this worktree:
it needs the C# bridge and long simulations. The shared RTL under `sv/rtl/`
is **byte-identical to master** (`git diff master -- sv/rtl` is empty); this
profile adds only `fpga/zynq/` files and opt-in parameters, so the default
32K direct path is unchanged. A bounded single-job `hello.dub` attempt hit an
imposed 2M-cycle cap (not a state/output mismatch) and is not used as
regression evidence.

No mapped synthesis, timing, pinout, bitstream or hardware boot is claimed.
