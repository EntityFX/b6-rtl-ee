# Архитектура системы

**Дата: 2026-12-06.** Канонический документ уровня «система»: слои и их
контракты, поток загрузки, профили MIN/FULL, карта памяти и общие схемы.
Детали каждого слоя — в его собственном документе (см. таблицу ниже); этот
файл не дублирует RTL-контракты, а фиксирует границы между слоями.

> **Границы.** Это функциональная RTL/симуляционная архитектура.
> `verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.
> Полного fit/bitstream/board-результата нет; измеренные числа приведены с
> меткой **measured** или **verified**, оценки — **estimate**.

## 1. Слои, ответственность и контракты

Один слой — один документ. Строка «Документ» — канонический адрес слоя.

| Слой | Ответственность | Интерфейсы | Инварианты | Доказательство | Документ |
|---|---|---|---|---|---|
| **ISA** | 50 архитектурных команд, 80 канонических кодов декодера, форматы, stack/extracode | Слово 48 бит, `K/H`, `M0..M15`, `A/Y/R/C`, флаги | Адрес 0 читается как 0, запись игнорируется; `C`/`c_active` — commit-time; левый экстракод пропускает правую половину | `ISA_SWEEP 80/80`; 13/13 hosted `.dub` | [`isa.md`](isa.md) |
| **System** | Границы SoC, boot dataflow, профили, карта памяти | CPU ↔ MMU ↔ bus ↔ memory; service/DMA; MMIO | Один official top `besm6_soc_complete_top`; default 32K direct/identity; сервисный путь идёт в обход MMU | directed TB + 13/13 | этот документ |
| **Microarchitecture** | Стадии, hazard/forwarding, FPU, commit | IF/ID/EX/MEM-WB; fetch FIFO; store queue | IF/ID/EX не пишут архитектуру; единственный commit — MEM-WB; `retired_o++` только там | lockstep 41–49, 13/13 pipeline, ECP5 OOC | [`microarchitecture.md`](microarchitecture.md) |
| **SoC / bus / MMU / extracodes** | Официальный top, карта памяти, IRQ/DMA, MMU, paging, extracode ABI | 15-битный CPU-адрес; 24-битная системная шина; PTE/RP/RZ; `*NN` | Один outstanding на шине; service/DMA — физические адреса; неподдержанное — trap, не silent success | `tb_besm6_soc_complete`, 147 MMU checks | [`soc.md`](soc.md) |
| **Storage** | SD/FAT, `.JOB`, барабаны/диски/ленты, E57/E70 | `mem_rd_*`/`mem_wr_*`; SD SPI; 6 байт/слово | page = 1024 слова = 12 SD-секторов; sector = 256 слов = 3 сектора; dirty write-back | media directed TB; loader 15 tests | [`dub-loader.md`](dub-loader.md) *(in-flight; будет `storage.md`)* |
| **Boot / MONSYS** | Меню → COSY drum 1 → MONSYS → транслятор → STOP | FAT/`.JOB`; boot ROM 21 слово; `K=1032` | job ≤ 32768 слов; drum 1 = `0x008000`; disk 24 = MONSYS; native OS boot не заявляется | `assem` 880 206 retire; `HELLO, WORLD!` | [`monsys.md`](monsys.md) *(in-flight; будет `boot.md`)* |
| **Video / UI** | Текст 80×30 / 128×48, страницы, статус, DEBUG/МЕМ | VGA 640×480; TMDS; UART/PS-2 | `de_o` только на активных пикселях; RGB=0 вне `de_o`; один PHY на сборку | 34 sim tests; compact/full mapping | [`video-text.md`](video-text.md) *(in-flight; будет `video.md`)* |
| **Input** | PS/2 RX, UART-терминал, 3 пользовательские клавиши | PS/2 open-drain; UART 115200 8N1 | AA13 — reset, не home; клавиши active-low; нет USB host | 10 keyboard tests | [`keyboard-input.md`](keyboard-input.md) *(in-flight; будет `input.md`)* |
| **Debug** | E67 fetch/memory watch, abort/redirect, E75 intercept | one-shot watch; `cont`; fault latch | abort без retire; debug имеет приоритет выше IRQ/branch | 3 E67 unit tests | [`menu-ui-design.md`](menu-ui-design.md) *(in-flight; будет `debug.md`)* |
| **Boards** | Tang 60K/138K, A200T, Zynq: пины, профили, сборки, bring-up | CST/SDC, VGA/HDMI/PS-2, SD, UART | Board-level fmax/bitstream не заявляются без платы | 60B console fit измерен; 138K full — нет | [`boards.md`](boards.md) |
| **Verification** | Уровни доказательств, регресс, CDC, P&R, Verilator, RTL status | `.dub`, TB, Icarus/Verilator/Yosys/nextpnr | PASS = STOP + state + 32768 слов + output; skipped/TIMEOUT ≠ PASS | 13/13, 36 formal, 0 lint | [`verification.md`](verification.md) |
| **Performance** | Площадь, fmax, бюджеты, backlog, экономика | LUT4/ALU/DFF/BSRAM, CPI, MIPS | Generic cells ≠ LUT/µm²/fmax; оценки не складываются | ECP5 OOC, Gowin OOC, Sky130 area | [`performance.md`](performance.md) |
| **Roadmap** | 13 фаз, gates, MIN/FULL, critical path, risks; ADR/audit/cleanup/deferred dispatcher | фазы/гейты/артефакты | Фаза закрыта только измерением или симуляционным транскриптом | acceptance matrix | [`roadmap.md`](roadmap.md) |
| **Education** | Студенческое руководство и лабы | `.dub`, меню, страницы, octal | Учебный пакет не меняет архитектурный контракт | лабы + quick reference | [`edu/README.md`](edu/README.md) |

### 1.1. Схемы

- [`diagrams/08-besm6-machine.svg`](diagrams/08-besm6-machine.svg) — машина с периферией: SoC, 64K×48 BSRAM, SD/FAT и media, видео/UI, ввод, RTC, clock/reset.
- [`diagrams/09-besm6-core.svg`](diagrams/09-besm6-core.svg) — конвейерное ядро: IF/ID/EX/MEM-WB, fetch FIFO, hazard/forwarding, порты памяти и экстракодов.
- [`diagrams/10-besm6-pipeline-soc.svg`](diagrams/10-besm6-pipeline-soc.svg) — детальная схема «ядро + SoC»: стадии, hazard/forwarding, redirect-источники, debug, шина/MMU/память, сервисы, измеренные критические пути и латентности.
  - редактируемый источник: [`diagrams/10-besm6-pipeline-soc.drawio`](diagrams/10-besm6-pipeline-soc.drawio); правила и экспорт — [`diagrams/README.md`](diagrams/README.md).

Обе схемы — логическая RTL-архитектура. Это **не** timing-отчёт, не fit и не подтверждение железа; статусы (pixel 25 МГц, hosted math OFF, VGA/RGB666) отмечены на схеме машины.

## 2. Поток загрузки

```text
FAT16/32 SD
  └─ menu (F1/F2/F3, Enter, R)
       └─ NAME.JOB  (little-endian 6-byte words)
            └─ loader: 512-byte beats → media word base 0x008000 (drum 1)
                 └─ boot ROM: K=1032, H=0; boot_copy 21 слово → SRAM
                      └─ MONSYS (hosted job path)
                           ├─ COSY job card на drum 1
                           ├─ встроенный транслятор (*ASSEM / *EXECUTE)
                           ├─ линковка и запуск
                           └─ вывод *64/*71 → АЦПУ / ТЕРМИНАЛ → STOP
```

Инварианты потока:

- `.dub` — **текст**; хост готовит `.JOB` (6 байт/слово), а компилирует его
  MONSYS на машине. Хостовая компиляция — только короткий путь для
  `*ASSEM`-случаев.
- Загрузчик пишет **один** job в drum 1 (`0x008000`) и не умеет второй job,
  релокацию или очередь. Это Phase 0, не multiprogramming.
- Boot ROM содержит 12 loader-слов `1032..1043` (octal `2010..2023`) и 9
  table-слов `1536..1544` (octal `3000..3010`), всего 21 слово.
- `STOP`/`*74` — терминальное состояние; «продолжить со следующим job»
  аппаратно не существует.
- **Hosted** job path доказан; **native MONSYS OS boot** официально вне scope
  (решение 01.12.2026). Нельзя называть hosted-прогон native boot.

## 3. Профили MIN / FULL

| | **MIN — Tang 60K** | **FULL — Tang 138K** |
|---|---|---|
| LUT4 | 59 904 | 138 240 |
| ALU | 44 928 | 103 680 |
| BSRAM | 118 (2 124 Кбит) | 340 (6 120 Кбит) |
| Память | 32K (96 BSRAM) | 64K (200 BSRAM); 128K — external/DDR3 seam |
| Ядро | pipeline, math off | pipeline, media, real print |
| Печать | print-only (форматы 3/11 — trap) | real print (9 662 LUT) |
| Видео | 80×30 compact (окно АЦПУ-128) | 5×10 / 128×48 full |
| Меню | FAT + список в BSRAM | FAT + 194, paging |
| MONSYS | hosted-доказательство | native MONSYS + трансляторы (цель) |
| Графика | нет (или 256×192 1-bit) | plotter/bitmap |
| Оценка LUT4 | **~50–55K (84–92 %)** — estimate | **~80–100K (58–72 %)** — estimate |

**Измеренные якоря (2026-12-05):**

| Блок | LUT4 | DFF | BSRAM | Класс |
|---|---:|---:|---:|---|
| Core pipeline OOC | 24 967 | 4 484* | 0 | measured |
| console-min (32K, print-only, SD stream) | 42 662 | 7 728 | 99 | measured |
| no-service console | 32 816 | 6 170 | 99 | measured |
| SD store после стриминга | 504 | 466 | 3 SPX9 | measured |
| print-only | ~9 846 | — | — | measured |
| real print | 9 662 | 1 388 ALU | — | measured |
| media (full) | 21 792 | — | — | measured |
| video compact 80×30 | 4 774 | 2 705 | 5 | measured |
| video full | 5 994 | 3 034 | 9 | measured |
| 64K wrapper | — | — | 200/340 | measured |

\* core OOC включает 1 460 harness-регистров; в SoC ~3 024 DFF.

Производительность: `MIPS = fmax / CPI`. При CPI 2.9194: 60K ≈ 26.47 / 2.9194
≈ **9.07 MIPS** (измеренный 60B console-min); 138C ≈ 24.71 / 2.9194 ≈
**8.46 MIPS** (плановый console-min; board-level fmax 138K не измерен). Полная
машина на 138K ожидаемо ~22–24 MHz ≈ 7.5–8.2 MIPS. Это оценка throughput при
immediate-ready памяти, не board-измерение.

## 4. Карта памяти и адресные пространства

Подробные адреса, IRQ/DMA и инвентарь блоков — [`soc.md`](soc.md). Здесь —
инварианты, на которые опираются все слои.

| Пространство | Размер / адрес | Назначение |
|---|---|---|
| CPU word address | 15 бит (`[14:0]`) | 32K × 48 слов; word, не байт |
| System bus | 24 бита | service/MMIO/DMA |
| MMU vpage / offset | 5 + 10 бит | 32 листа × 1024 слова |
| MMU PTE | 13 бит | `{supervisor, x, w, r, ppn[8:0]}` |
| Boot ROM | `1032..1043`, `1536..1544` | 21 слово loader/table |
| Media (drums) | `0x000000..0x0BFFFF` | 24 × 32768 = 786 432 слова |
| Media (disk slots) | `0x0C0000 + s*294912` | 3 слота × 288 зон × 1024 |
| Media (physIo) | `0x198000` | writable bootstrap clone |
| Media total | `0x1E0000` | 1 966 080 слов, 21-битный адрес |
| MMIO base | `0xFF0000` | 24-битные word addresses; окно `addr[11:8]` |
| IRQ vector | `0x141` (octal `0501`) | timer IRQ в проверенной конфигурации |

Правила:

- По умолчанию везде — **32K direct/identity**, `PAGED_MMU=0`, paging opt-in.
- MMU: комбинационный lookup, без page walk/TLB; 64 записи физически, но
  15-битный `vaddr` выбирает 0..31.
- Service/DMA-путь идёт **в обход MMU**; его адреса физические 24-битные.
- MMIO вне карты и вне 32K CPU-региона даёт `error_o=1` и fault log, а не
  silent success.
- CPU не имеет 24-битного load/store: MMIO — только через `*77`/service path.

## 5. Схемы

Оформление — [`diagrams/DESIGN.md`](diagrams/DESIGN.md); исходники и
перегенерация — [`diagrams/README.md`](diagrams/README.md). Формат: **SVG**
(вектор) + **PNG** (просмотр).

Обозначения: белый блок — реализованный RTL; жирный заголовок — модуль;
красная рамка — тактирование/reset/page-fault; пунктир — внешний/placeholder;
толстая синяя линия — шина; зелёный — ALU/FPU; `*NN` — код экстракода.

### 5.1. Общий SoC (`besm6_soc_complete_top`)

![Общий SoC: CPU, MMU, шина, память, boot, сервисы и периферия](diagrams/01-general-soc.png)

*Общий SoC: CPU, MMU, шина, память, boot, сервисы и периферия.*
[SVG](diagrams/01-general-soc.svg)

Поток одного обращения: `CPU → MMU → bus → mem_controller → memory`.
Сервисный/DMA-путь (`boot_copy`, `xc_wrapper`, external DMA) идёт через
`service_arbiter` **в обход MMU** — это физические адреса.

### 5.2. Тракт адреса и paging

![Тракт виртуального адреса и paging](diagrams/02-address-paging.png)

*Тракт виртуального адреса и paging.*
[SVG](diagrams/02-address-paging.svg)

- `PAGE_SIZE = 1024` слова — как исторический лист БЭСМ-6 (и C#/media-совместимо);
  64-словной страницы в ТО нет.
- `PHYS_PAGES = 32/64/128` → `PPN_W = 5/6/7`.
- Две копии MMU (fetch/data) получают одинаковые PTE/RP/RZ записи; чтения
  PTE OR-merge, чтобы `referenced` и `modified` были видны вместе.

### 5.3. Структура процессора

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

### 5.4. A200T (Artix-7 XC7A200T)

![A200T: board-обвязка, SoC, 32/64/128K B-SRAM, SD media](diagrams/03-a200t.png)

*A200T: board-обвязка, SoC, 32/64/128K B-SRAM, SD media.*
[SVG](diagrams/03-a200t.svg)

- 32/64/128K — всё в B-SRAM (ёмкостно), 128K ≈ половина B-SRAM.
- Default: `PAGED_MMU=0`, direct/identity.
- SD: `page = 12 sectors`, `E70 sector = 3 sectors`, dirty write-back.

### 5.5. Zynq-7020 (PS + PL)

![Zynq-7020: PS (ARM) + PL, AXI-Lite, PS DDR и external SRAM](diagrams/04-zynq7020.png)

*Zynq-7020: PS (ARM) + PL, AXI-Lite, PS DDR и external SRAM.*
[SVG](diagrams/04-zynq7020.svg)

- 32/64K — BRAM; 128K = 6.29 Mb > 4.9 Mb BRAM → external SRAM (PS DDR —
  альтернатива).
- PS владеет SD/FAT и политикой swap; PL даёт MMU, fault и memory window.
- Default: `PAGED_MMU=0`, direct/identity.

### 5.6. Tang Mega 138K (GW5AST)

![Tang 138K: B-SRAM 32/64K, external SRAM / DDR3 seam для 128K](diagrams/05-tang138k.png)

*Tang 138K: B-SRAM 32/64K, external SRAM / DDR3 seam для 128K.*
[SVG](diagrams/05-tang138k.svg)

- 128K×48 = 6.29 Mb > 6.12 Mb B-SRAM → on-chip массив для 128K **никогда не
  выбирается**.
- DDR3 — seam: word/burst-адаптер реализован и проверен в симуляции
  (`besm6_gowin_ddr3_word_bridge`, [`ddr3-integration.md`](ddr3-integration.md)),
  но для железа нужны Gowin DDR3 IP, P&R и CDC; по умолчанию мост fail-closed.
- AE350 (SD/FAT/swap) описан, но в текущем PL-build не инстанцирован
  (пунктирная рамка).

### 5.7. Конвейер IF / ID / EX / MEM-WB

![Конвейер БЭСМ-6: стадии, stage-регистры, forwarding/stall, 2-stage FPU, fetch FIFO и flush/redirect.](diagrams/07-pipeline.png)

*Рис. 7. Конвейер: IF/ID/EX/MEM-WB, stage-регистры, hazard/forwarding, FPU S1/S2
и slow FSM, branch/flush. Исходник: `diagrams/07-pipeline.svg`.*

- Stage-регистры — вертикальные полосы между стадиями; commit — только в MEM-WB.
- FPU fast path — два каскада S1→S2; slow DIV/PACK/COUNT/ANX — FSM с
  `busy/result_valid`.
- Fetch FIFO 4; branch resolve в EX; flush/redirect в IF/FIFO.
- Hazard/forwarding: RAW EX→EX и WB→EX, load-use stall, C/ApplyC stall.

## 6. Что важно помнить

- Путь по умолчанию везде — **32K direct/identity**, paging opt-in.
- Сервисный/DMA-путь идёт в обход MMU (физические адреса).
- Media (ленты/барабаны/диски) — на SD; main memory — SRAM/BRAM.
- Схемы отражают RTL, но не доказывают fit/timing/bitstream: Vivado/Gowin EDA
  в этом окружении нет. Измеренная частота есть для ECP5-85F (full core
  harness) и для Gowin **core-only OOC**; board-level fmax не измерен.
- `verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.

## Sources merged

- `docs/architecture-diagrams.md` — схемы SoC/процессора/paging/плат и стиль
  обозначений; перенесены без изменения ссылок на SVG/PNG.
