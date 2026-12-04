# Архитектурные схемы

**Версия схем: v1.0 · 2026-12-03.** Схемы построены по фактическим инстансам
RTL (`besm6_soc_complete_top`, `besm6_core`, board-топы) и свёрстаны вручную:
блоки на сетке, ортогональные непрерывные линии, без «обрывов».

## Стиль и обозначения

Оформление следует методичке по структурным схемам (Э1): плоские блоки,
жирные заголовки, минимум цвета, векторный формат. Правила дизайн-системы —
[`diagrams/DESIGN.md`](diagrams/DESIGN.md).

| Обозначение | Значение |
|---|---|
| Белый блок, чёрная рамка | реализованный RTL-блок |
| **Жирный заголовок** | имя модуля / функции |
| Красная рамка | тактирование, reset, page-fault |
| Пунктирная рамка | внешний блок, placeholder, не инстанцирован |
| Сплошная чёрная стрелка | данные / адрес / управление |
| Толстая синяя линия | шина (I/A/D, регистровая) |
| Зелёный блок | исполнительный блок (ALU/FPU) |
| Подпись на линии | разрядность, протокол или частота |
| `U1`, `U2` | designators микросхем |
| `X1`, `X2` | designators разъёмов / тактирования |
| `D1` | designators индикаторов |
| `*NN` | код экстракода |

Форматы: **SVG** (вектор для правок и печати) и **PNG** (просмотр).
Исходники — `docs/diagrams/gen_svgs.py`; перегенерация — в
[`diagrams/README.md`](diagrams/README.md).

## 1. Общий SoC (`besm6_soc_complete_top`)

![Общий SoC: CPU, MMU, шина, память, boot, сервисы и периферия](diagrams/01-general-soc.png)

*Общий SoC: CPU, MMU, шина, память, boot, сервисы и периферия.*
[SVG](diagrams/01-general-soc.svg)

Поток одного обращения: `CPU → MMU → bus → mem_controller → memory`.
Сервисный/DMA-путь (`boot_copy`, `xc_wrapper`, external DMA) идёт через
`service_arbiter` **в обход MMU** — это физические адреса.

## 2. Тракт адреса и paging

![Тракт виртуального адреса и paging](diagrams/02-address-paging.png)

*Тракт виртуального адреса и paging.*
[SVG](diagrams/02-address-paging.svg)

- `PAGE_SIZE = 1024` слова — как исторический лист БЭСМ-6 (и C#/media-совместимо); 64-словной страницы в ТО нет.
- `PHYS_PAGES = 32/64/128` → `PPN_W = 5/6/7`.
- Две копии MMU (fetch/data) получают одинаковые PTE/RP/RZ записи; чтения
  PTE OR-merge, чтобы `referenced` и `modified` были видны вместе.

## 3. Структура процессора

![Структура процессора: fetch/decode, address unit, M[1..15], ALU, FPU](diagrams/06-processor.png)

*Структура процессора: I/A/D-шины, M[1..15], ALU и FPU.*
[SVG](diagrams/06-processor.svg)

- Четыре стадии: **IF / ID / EX / WB**; `IF` — fetch FIFO, `ID` — decoder,
  `EX` — address unit/ALU/FPU, `WB` — A/Y и регистры.
- `K counter` — 15-битный счётчик команд (`+1`).
- `M[1..15]` — 15-битные индексные регистры (`±` модификация).
- `A / Y` — 48-битные регистры; `C / FLAGS` — перенос/переполнение.
- `LOGIC` — 48-битный целочисленный ALU; `FPU` — экстракоды E50–E56.
- `EXTRACODE` — E57/E64/E70/E71; `supervisor / IRQ` — M17 и режимы.
- Толстые синие линии — шины `I BUS`, `A BUS`, `D BUS` и регистровая;
  тонкие чёрные — управление.

## 4. A200T (Artix-7 XC7A200T)

![A200T: board-обвязка, SoC, 32/64/128K B-SRAM, SD media](diagrams/03-a200t.png)

*A200T: board-обвязка, SoC, 32/64/128K B-SRAM, SD media.*
[SVG](diagrams/03-a200t.svg)

- 32/64/128K — всё в B-SRAM (ёмкостно), 128K ≈ половина B-SRAM.
- Default: `PAGED_MMU=0`, direct/identity.
- SD: `page = 12 sectors`, `E70 sector = 3 sectors`, dirty write-back.

## 5. Zynq-7020 (PS + PL)

![Zynq-7020: PS (ARM) + PL, AXI-Lite, PS DDR и external SRAM](diagrams/04-zynq7020.png)

*Zynq-7020: PS (ARM) + PL, AXI-Lite, PS DDR и external SRAM.*
[SVG](diagrams/04-zynq7020.svg)

- 32/64K — BRAM; 128K = 6.29 Mb > 4.9 Mb BRAM → external SRAM (PS DDR —
  альтернатива).
- PS владеет SD/FAT и политикой swap; PL даёт MMU, fault и memory window.
- Default: `PAGED_MMU=0`, direct/identity.

## 6. Tang Mega 138K (GW5AST)

![Tang 138K: B-SRAM 32/64K, external SRAM / DDR3 seam для 128K](diagrams/05-tang138k.png)

*Tang 138K: B-SRAM 32/64K, external SRAM / DDR3 seam для 128K.*
[SVG](diagrams/05-tang138k.svg)

- 128K×48 = 6.29 Mb > 6.12 Mb B-SRAM → on-chip массив для 128K **никогда не
  выбирается**.
- DDR3 — явный non-functional seam: нужен Gowin DDR3 IP + word/burst bridge.
- AE350 (SD/FAT/swap) описан, но в текущем PL-build не инстанцирован
  (пунктирная рамка).

## 7. Конвейер IF / ID / EX / MEM-WB

![Конвейер БЭСМ-6: стадии, stage-регистры, forwarding/stall, 2-stage FPU, fetch FIFO и flush/redirect.](diagrams/07-pipeline.png)

*Рис. 7. Конвейер: IF/ID/EX/MEM-WB, stage-регистры, hazard/forwarding, FPU S1/S2 и slow FSM, branch/flush. Исходник: `diagrams/07-pipeline.svg`.*

- Stage-регистры — вертикальные полосы между стадиями; commit — только в MEM-WB.
- FPU fast path — два каскада S1→S2; slow DIV/PACK/COUNT/ANX — FSM с `busy/result_valid`.
- Fetch FIFO 4; branch resolve в EX; flush/redirect в IF/FIFO.
- Hazard/forwarding: RAW EX→EX и WB→EX, load-use stall, C/ApplyC stall.

## 8. Что важно помнить

- Default-путь везде — **32K direct/identity**, paging opt-in.
- Сервисный/DMA-путь идёт в обход MMU (физические адреса).
- Media (ленты/барабаны/диски) — на SD; main memory — SRAM/BRAM.
- Схемы отражают RTL, но не доказывают fit/timing/bitstream: Vivado/Gowin EDA
  в этом окружении нет. Измеренная частота есть только для ECP5-85F.
