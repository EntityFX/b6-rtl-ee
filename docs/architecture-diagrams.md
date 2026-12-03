# Архитектурные схемы

Схемы построены по фактическим инстансам RTL (`besm6_soc_complete_top` и
board-топы), а не по общим представлениям. Формат — Mermaid: рендерится на
GitHub и в VS Code (Markdown Preview Mermaid). Обозначения:

- сплошная стрелка — путь данных/адреса;
- пунктир — управление, опциональный или будущий блок;
- `*NN` — код экстракода.

## 1. Общий SoC (`besm6_soc_complete_top`)

![Общий SoC: CPU, MMU, шина, память, boot, сервисы и периферия](diagrams/01-general-soc.png)

*Общий SoC: CPU, MMU, шина, память, boot, сервисы и периферия.*

Поток одного обращения: `CPU → MMU → bus → mem_controller → memory`.
Сервисный/DMA-путь (`boot_copy`, `xc_wrapper`, external DMA) идёт через
`service_arbiter` **в обход MMU** — это физические адреса.

## 2. Тракт адреса и paging

![Тракт виртуального адреса и paging](diagrams/02-address-paging.png)

*Тракт виртуального адреса и paging.*

- `PAGE_SIZE = 1024` слова (C#/media-совместимо), не исторические 64 слова.
- `PHYS_PAGES = 32/64/128` → `PPN_W = 5/6/7`.
- Две копии MMU (fetch/data) получают одинаковые PTE/RP/RZ записи; чтения
  PTE OR-merge, чтобы `referenced` и `modified` были видны вместе.

## 3. A200T (Artix-7 XC7A200T)

![A200T: board-обвязка, SoC, 32/64/128K B-SRAM, SD media](diagrams/03-a200t.png)

*A200T: board-обвязка, SoC, 32/64/128K B-SRAM, SD media.*

- 32/64/128K — всё в B-SRAM (ёмкостно), 128K ≈ половина B-SRAM.
- Default: `PAGED_MMU=0`, direct/identity.
- SD: `page = 12 sectors`, `E70 sector = 3 sectors`, dirty write-back.

## 4. Zynq-7020 (PS + PL)

![Zynq-7020: PS (ARM) + PL, AXI-Lite, PS DDR и external SRAM](diagrams/04-zynq7020.png)

*Zynq-7020: PS (ARM) + PL, AXI-Lite, PS DDR и external SRAM.*

- 32/64K — BRAM; 128K = 6.29 Mb > 4.9 Mb BRAM → external SRAM (PS DDR —
  альтернатива).
- PS владеет SD/FAT и политикой swap; PL даёт MMU, fault и memory window.
- Default: `PAGED_MMU=0`, direct/identity.

## 5. Tang Mega 138K (GW5AST)

![Tang 138K: B-SRAM 32/64K, external SRAM / DDR3 seam для 128K](diagrams/05-tang138k.png)

*Tang 138K: B-SRAM 32/64K, external SRAM / DDR3 seam для 128K.*

- 128K×48 = 6.29 Mb > 6.12 Mb B-SRAM → on-chip массив для 128K **никогда не
  выбирается**.
- DDR3 — явный non-functional seam: нужен Gowin DDR3 IP + word/burst bridge.
- AE350 (SD/FAT/swap) описан, но в текущем PL-build не инстанцирован.

## 6. Что важно помнить

- Default-путь везде — **32K direct/identity**, paging opt-in.
- Сервисный/DMA-путь идёт в обход MMU (физические адреса).
- Media (ленты/барабаны/диски) — на SD; main memory — SRAM/BRAM.
- Схемы отражают RTL, но не доказывают fit/timing/bitstream: Vivado/Gowin EDA
  в этом окружении нет.


## Источники схем

Mermaid-исходники: `docs/diagrams/src/*.mmd`. Перегенерация PNG:

```powershell
npx -y @mermaid-js/mermaid-cli@11 -i docs/diagrams/src/03-a200t.mmd `
  -o docs/diagrams/03-a200t.png -s 2 -b white -w 1800
```
