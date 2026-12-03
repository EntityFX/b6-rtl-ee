# PS media service (ARM) — Zynq-7020 BESM-6 profile

The ARM owns SD/FAT, the media image store, the file catalogue and the page
swap policy. The PL exposes an AXI4-Lite control/catalog/mailbox register
block (`besm6_zynq_axil_ctrl.sv`) and an AXI4-Lite media-store master
(`besm6_zynq_media_axi.sv`). This directory contains the PS-side skeleton:

- `besm6_ps_media.c` — bring-up daemon skeleton (`/dev/mem` mmap, catalog,
  file mailbox, page/sector swap helpers, SD/FAT file I/O placeholders);
- this note — the contract, SD layout and non-claims.

The C file is intentionally not a production daemon. It does not include a FAT
library or cache-coherent DMA allocator; those are board/BSP dependencies.

## PS/PL interface

### Control plane (PS master → PL AXI4-Lite slave)

Base address from the block design: `0x43C00000`, 4 KiB.

| Offset | Name | Access | Meaning |
|---|---|---|---|
| 0x000 | SYS_CTRL | RW | [0] clear, [1] boot_enable, [2] privileged |
| 0x008 | SYS_STATUS | RO | boot/halt/trap, file-pending, command doorbell, char FIFO state, heartbeat |
| 0x010 | IRQ_MASK | RW | 8-bit SoC IRQ mask |
| 0x018 | IRQ_STATUS | RO | pending/index/valid |
| 0x020 | RETIRED | RO | retired instruction counter |
| 0x028 | CPU_KH | RO | `{H, K[14:0]}` |
| 0x030 | CPU_A | RO | accumulator |
| 0x038/0x040/0x048 | BOOT_K / BOOT_H / BOOT_LOAD | RW/W1P | direct-entry boot strap |
| 0x050 | CHAR_DATA | RO | head of the 16-byte output FIFO; a read pops |
| 0x058 | CHAR_STATUS | RO | count[4:0], empty, full, overflow |
| 0x068 | CMD_DOORBELL | W1C | [0] clear, [1] test; set on E57/E70/E71 |
| 0x070 | CMD_STATUS | RO | last `{vector,service,opcode,ea}` |
| 0x0A0 | MMU_CTRL | RW | [0] bypass, [1] supervisor, [2] rom_en, ROM page window |
| 0x0A8/0x0B0/0x0B8 | MEDIA_CFG / TAPE_ID / APPLY | RW | E57 media configuration |
| 0x0C0/0x0C8/0x0D0 | MEDIA_ADDR / DATA / AUTOINC | RW | PS window into media DDR |
| 0x0D8/0x0E0/0x0E8 | MEM_ADDR / DATA / AUTOINC | RW | PS window into PL main memory |
| 0x0F0..0x118 | FILE_* | mixed | E57 file-catalog mailbox |
| 0x140 | PAGED_CTRL | RW | paging_enable / assignment_blocked / protection_blocked |
| 0x148..0x158 | PTE_ADDR / PTE_DATA / PTE_APPLY | RW | 16-bit PTE CSR |
| 0x160..0x170 | RP_GROUP / RP_DATA / RP_APPLY | RW | RP0..RP7 import (4 PPN per group) |
| 0x178..0x188 | RZ_GROUP / RZ_DATA / RZ_APPLY | RW | RZ0..RZ3 import (8 protection bits/group) |
| 0x190 | SWAP_DOORBELL | W1C | fault/swap doorbell |
| 0x198 | SWAP_STATUS | RO | fault cause/vaddr, PTE status, doorbell |
| 0x1A0..0x1A8 | SWAP_CMD / SWAP_PAGE | RW | PS-owned swap command snapshot |
| 0x200 + 0x20×slot | VOL_* | RW | catalog ID/present/writable/zones (slot 0..3) |

The full field-level map is in the header comment of
`../rtl/besm6_zynq_axil_ctrl.sv`.

### Media plane (PL master → PS DDR)

`m_axi_media` is an AXI4-Lite master, 64-bit data, 32-bit address. Each
48-bit media word is one 64-bit beat:

```
byte address = MEDIA_AXI_BASE + (word_addr << 3)
wstrb        = 8'h3F
```

`MEDIA_AXI_BASE` is a top parameter and must match the reserved DDR region
(e.g. `0x1F000000`, 16 MiB). The block design inserts an AXI4-Lite→AXI3
protocol converter into `S_AXI_HP0`; see `../bd/zynq7020_bd.tcl`.

The PL media controller (`besm6_media`) keeps its E57/E70/E71 semantics; the
PS supplies the backing words and the catalog. The PS can also preload/dump
the store through `MEDIA_ADDR`/`MEDIA_DATA`.

## SD/FAT layout

C#/media-compatible geometry (see `docs/paging-swap.md`):

| Unit | Size | Bytes |
|---|---|---|
| word | 48 bit | 6 B packed on SD |
| E70 sector | 256 words | 1536 B = 3 × 512-B SD sectors |
| page | 1024 words | 6144 B = 12 × 512-B SD sectors |
| disk zone | 1024 words | one page |
| disk volume | 288 zones | 288 pages = 1 769 472 B |

- SD/FAT images are **6 bytes/word**, big-endian word order (the C skeleton's
  `sd_read_words`/`sd_write_words` show the conversion).
- The PL DDR window uses **8 bytes/word** (one AXI beat) and little-endian
  storage in the 64-bit slot; the low 48 bits are the BESM-6 word.
- Drums: 24 × 32768 words. Disks: 3 catalog slots + one physIo clone, each
  288 × 1024 words.
- Media word map (matches `besm6_media`):
  `drum_unit*32768 + word` for units 0..23; then
  `0xC0000 + slot*294912 + zone*1024 + word`; then the physIo clone.

Suggested FAT directory layout (the C skeleton leaves the names in a table):

```
/besm6/
  catalog.txt          slot, tape-id, present, writable, zones
  drum000.bin .. drum023.bin
  disk000.bin .. disk003.bin   (slot 0..2 + physIo)
  swap/pageNNNN.bin           (optional swap file)
```

## Page swap (E70)

- page = 1024 words = **12 SD sectors**; sector = 256 words = **3 SD sectors**.
- On a page fault (`SWAP_STATUS[0]`, cause 1 = not-present, 2 = protection,
  3 = supervisor, 4 = ROM write) the PS:
  1. reads the PTE (present/modified/referenced);
  2. if `modified` and write-back policy says so, writes the page to SD and
     clears `modified` (PTE write);
  3. loads the required page from SD and sets `present=1`;
  4. clears `SWAP_DOORBELL`.
- The PL never fabricates a page: a missing page remains a fault until the PS
  updates the PTE.
- `SWAP_CMD`/`SWAP_PAGE` are a *command snapshot* for a future PL swap engine
  and for logging; the current policy is entirely PS-owned.

## PTE layout

```
PTE[15:0] = { present, modified, referenced, supervisor, x, w, r,
              ppn[PPN_W-1:0] }
PPN_W = 5/6/7 for PHYS_PAGES = 32/64/128 (PHYS_ADDR_W = 15/16/17)
```

Bit positions: `ppn` at [PPN_W-1:0], r/w/x at PPN_W..PPN_W+2, supervisor at
PPN_W+3, referenced at PPN_W+4, modified at PPN_W+5, present at PPN_W+6.
The PL paged MMU ORs the fetch/data `referenced`/`modified` copies on PTE
readback, so software sees both status bits.

## Boot flow (PS view)

1. PS configures the PL (bitstream load is a board flow, not provided here).
2. PS writes volume catalog entries and `MEDIA_CFG`/`MEDIA_APPLY`.
3. PS optionally loads drum/disk images from SD into the media DDR window.
4. PS chooses paging:
   - direct: leave `PAGED_CTRL[0]=0`, `MMU_CTRL[0]=1` (reset defaults);
   - paged: program PTEs/RP/RZ, then clear `MMU_CTRL[0]`, set
     `PAGED_CTRL[0]=1`.
5. PS releases the PL CPU with `BOOT_K`/`BOOT_H`/`BOOT_LOAD` or lets the PL
   cold-boot ROM run (`SYS_CTRL[1]=1`).
6. PS polls `SYS_STATUS`/`pl_irq`, drains `CHAR_DATA`, services file requests
   and swap doorbells.

## Cache/coherency caveat

On a real Zynq the PL writes PS DDR through `S_AXI_HP0`. The ARM mapping must
be uncached/coherent (UIO + `dma_alloc_coherent`, or a `memmap` region marked
uncached), or the driver must perform explicit cache maintenance around every
window transfer. The C skeleton's `/dev/mem` + `O_SYNC` mmap is a placeholder;
it is not a coherency proof.

## Non-claims

- Not run on hardware; no Petalinux/Vivado build, no bitstream, no SD card.
- No FAT library, cache-coherent allocator or production error handling.
- No timing/fmax/utilization claim.
