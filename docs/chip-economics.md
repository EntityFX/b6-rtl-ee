# Chip economics: платы, процесс, транзисторы и 33 МГц

Документ фиксирует инженерные оценки для возможного FPGA/ASIC-воплощения.
Это **не** mapped synthesis, не STA и не fmax. Все числа — оценки, кроме
явно измеренных (CPI, cycles, generic cells, pre-ABC9 AIG).

## 1. Что уже измерено

| Метрика | Значение | Статус |
|---|---:|---|
| CPU generic (`besm6_core`) | 180 831 cells / 1 238 FF | measured, generic |
| SoC generic | 218 153 cells / 5 640 FF | measured, generic |
| Pipeline + retimed FPU | 106 915 cells / 2 986 FF | measured, generic |
| CPU pre-ABC9 AIG | **308 176 AND gates** | measured до ABC9 |
| CPU LUT6 (оценка) | **~50–80K** | оценка по упаковке AIG |
| FPGA LUT на A7-Lite | 20 800 | datasheet |
| FPGA BRAM на A7-Lite | 1 800 Kb | datasheet |

ABC9 на CPU-only **не завершился за ~3 часа** и был остановлен. Поэтому
точного mapped LUT/fmax нет; 308 176 AIG — это верхняя граница сложности
до LUT-упаковки, а не финальная площадь.

## 2. XC7A35T (A7-Lite): что влезает

Ресурсы: **20 800 LUT6 / 41 600 FF / 1 800 Kb BRAM / 90 DSP**.

| Вариант | LUT | BRAM | Влезает? |
|---|---:|---:|---|
| Полная машина + 32K×48 + media | 50–80K | 96 %+ | **нет** |
| CPU-only, память внешняя | 50–80K | ~0 | **нет** (LUT) |
| CPU + 4K×48 on-chip | 50–80K | ~11 % | **нет** (LUT) |
| User-mode подмножество (MESM-6-класс) | ~8–15K | 5–11 % | **да** |
| Демо: ALU + декодер + UART + 1K | ~2–5K | ~2 % | **да** |

Главный ограничитель — не только LUT, но и BRAM: 32K×48 = **1 536 Kb** =
85 % всей BRAM; в 18-битном режиме — 96 %, и на остальное почти не остаётся.
Полная машина на одном XC7A35T физически не помещается.

## 3. Платы крупнее и дешевле

| Плата / FPGA | LUT | BRAM | DSP | Ориентир цены | Комментарий |
|---|---:|---:|---:|---:|---|
| **QMTech XC7A100T** | 63,4K | 4,86 Mb | 240 | **$55–90** | CPU влезает на границе; memory on-chip |
| **QMTech XC7A200T** | 134,6K | 13,1 Mb | 740 | $110–170 | с запасом под всё |
| QMTech XC7K325T | 203,8K | 16 Mb | 840 | $180–300 | overkill |
| MicroPhase Z7-Lite / Zynq-7020 | 53,2K | 4,9 Mb | 220 | $50–90 | + ARM для media/host |
| PYNQ-Z2 / Zynq-7020 | 53,2K | 4,9 Mb | 220 | $150–250 | документация |
| Arty/Nexys A7-100T | 63,4K | 4,86 Mb | 240 | $300+ | официальные |
| ULX3S ECP5-85F | 84K LUT4 | 3,7 Mb | 156 | $120–200 | open toolchain |
| DE10-Nano / Cyclone V SE | 110K LE | 5,5 Mb | 112 | $130–250 | + ARM + DDR3 |
| Tang Mega 138K / GW5A-138 | ~138K | ~7 Mb | — | $150–250 | много BRAM |

Цены — ориентир, не биржевая котировка; наличие и курс меняются. Для точного
fit нужен Vivado/Quartus/Gowin и реальный mapped netlist.

### Рекомендация по плате

- **Минимум:** QMTech XC7A100T — но CPU ~50–80K LUT, то есть **на границе**;
  media и большая память — снаружи.
- **С запасом:** QMTech XC7A200T — safest для полной машины.
- **С ARM:** Zynq-7020 (Z7-Lite/PYNQ) — media/host на ARM, PL под CPU.
- **Open flow:** ULX3S ECP5-85F — но LUT4 и 3,7 Mb BRAM впритык.
- **77 МГц:** Artix-7 **-1** не стоит; нужен **-2/-3** или Kintex-7 -2/-3.

### Измеренный FPGA timing (ECP5-85F)

Post-route `nextpnr-ecp5` для `besm6_core_pipe` (block-level OOC harness,
LFE5U-85F, CABGA381):

| Метрика | Значение |
|---|---:|
| LUT4 sites | 20 606 / 83 640 (24,6 %) |
| FF | 4 270 / 83 640 (5,1 %) |
| DSP | 14 / 156 (9,0 %) |
| BRAM | 0 |
| fmax post-route | **7,65 МГц** (seed 1), 7,60 МГц (seed 2) |
| WNS | **−100,3 нс** |
| Критический путь | FPU: `ex_wb_opcode_q` → `u_fpu.result_q`, 194 элемента, 31,1 нс logic + 99 нс routing |

Логика влезает с запасом (25 % LUT), но **33 МГц не достигаются**: только
логическая задержка FPU (31,1 нс) больше периода 30,3 нс. Это ECP5-85F,
legacy ABC без ECP5 delay model, block-level; не Xilinx и не ASIC. Вывод:
для 33 МГц нужен **pipelining/retiming FPU**, а 77 МГц — существенно дальше.
Для Xilinx-оценки всё ещё нужен Vivado.

## 4. ASIC на дешёвом процессе

Дешёвый процесс — это **MPW-шаттл** (общая маска), не полный mask set.

| Процесс | PDK | Цена MPW | Частота (наш CPU) |
|---|---|---:|---:|
| **SkyWater SKY130 (130 нм)** | открытый | **$10–25k** | 40–70 МГц |
| **GF180MCU (180 нм)** | открытый | **$8–20k** | 30–50 МГц |
| TSMC 180 нм | закрытый | $15–30k | 40–70 МГц |
| IHP SG13G2 (130 нм) | открытый | $15–30k | 50–80 МГц |
| TSMC 65 нм | закрытый | $50–150k | 120–200 МГц |
| Tiny Tapeout | открытый | $100–500 | только блок ~1 мм² |

Оценка площади Sky130:

| Вариант | Die |
|---|---:|
| CPU + 32K×48, media снаружи | **3–4 мм²** |
| Media dense on-chip (1 966 080 слов ≈ 94,4 Mb) | **~100+ мм² → только external** |
| CPU + 4K×48 тест-чип | 1,5–2,5 мм² |

**Измеренная Sky130 HD площадь логики** (Yosys + Liberty, без area recovery,
без timing): `besm6_core_pipe` — **88 609 mapped cells / 2 960 FF / 0,507 мм²**
(507 198 µm²; sequential 14,6 %). Это только logic, без SRAM; консервативный
mapping, не PPA/fmax. Детали — `synth/sta/README.md`.

Первый silicon: **$15–35k** включая корпусировку/тест; основная стоимость —
инженерное время, DFT, P&R, STA, DRC/LVS, SRAM-макросы и bring-up.

### Частота

| Процесс | Сейчас (без pipelining) | После pipelining |
|---|---:|---:|
| GF180 180 нм | 30–50 МГц | 60–90 МГц |
| **SKY130 130 нм** | **40–70 МГц** | **80–120 МГц** |
| TSMC 180 нм | 40–70 МГц | 80–110 МГц |
| TSMC 65 нм | 120–200 МГц | 200–350 МГц |

77 МГц на SKY130 — реалистично **после pipelining**; на GF180 — впритык.

## 5. Транзисторный бюджет

| Блок | Транзисторы (оценка) | Комментарий |
|---|---:|---|
| CPU logic (mapped) | **~0,5–0,8 млн** (оценка) | 88 609 cells / 2 960 FF → **0,507 мм²** Sky130 HD (no area recovery); 308K AIG — pre-ABC complexity, не площадь |
| SRAM 32K×48 (6T) | **~9,4 млн** | ~1,2–1,8 мм²; память в 4–5× дороже CPU |
| Media dense on-chip (1 966 080 слов ≈ 94,4 Mb) | **~565 млн** | только external |
| 32K×48 на flip-flop'ах | ~35–40 млн | в 4× хуже SRAM; не допускать |
| Microcode sequencer+ROM | +31,7 % cells / +59,1 % FF на E64-пилоте | NO-GO для мелких FSM |

### Как экономить

1. **Память — SRAM-макросы/чипы, не FF и не сдвиговые регистры.**
   32K×48 на SRAM ≈ 9,4 млн транзисторов; на FF — ~35–40 млн.
2. **Media — снаружи.** Dense-модель — 1 966 080 слов ≈ 94,4 Mb; on-chip это
   ~565 млн транзисторов, невозможно.
3. **Не микрокодировать экстракоды.** Диспетчер `M14=EA + vector` — <1 % CPU;
   микрокод добавляет 30–60 % к заменяемому control.
4. **Один общий 48-битный тракт.** Multi-cycle div/pack/unpack; не дублировать
   сумматоры/сдвигатели.
5. **Один core в кремнии.** Golden — только симуляция.
6. **Регистровый файл/небольшая RAM для M1–M15**, не 225 FF с mux-деревом.
7. **Дискретно:** 6 × К537РУ17 (32K×8) на память, К155ИР1 на регистры,
   К155ИП3 на ALU; без микрокод-секвенсора.

## 6. Производительность при 33 МГц

Pipeline CPI 2,776; 13 примеров = 134 865 677 cycles.

| Частота | Golden MIPS | Pipeline MIPS | 13 примеров (pipeline) | `assem` |
|---:|---:|---:|---:|---:|
| 25 МГц | 6,0 | 9,0 | 5,39 с | 103 мс |
| **33 МГц** | **7,9** | **11,9** | **4,09 с** | **78 мс** |
| 40 МГц | 9,5 | 14,4 | 3,37 с | 64 мс |
| 50 МГц | 11,9 | 18,0 | 2,70 с | 51 мс |
| 77 МГц | 18,4 | 27,7 | 1,75 с | 33 мс |

Формула: `MIPS = f / CPI`. Это guest-time throughput при immediate-ready
памяти; внешняя SRAM/DDR и wait states снизят реальный MIPS.

## 7. Ограничения

- **ECP5-85F post-route:** 7,65 МГц, WNS −100,3 нс; 33 МГц не достигнуты,
  критический путь — FPU. Для Xilinx/A200T нужен Vivado, для ASIC — OpenLane/OpenSTA.
- Нет mapped Xilinx LUT/fmax: ABC9 не сошёлся; Vivado/Quartus нет.
- Нет Liberty/OpenSTA/SDC/mapped netlist — 77 МГц остаётся оценкой.
- Площадь/транзисторы — оценки по generic/AIG, не по кремнию.
- Цены плат и MPW — ориентиры, не коммерческое предложение.
- Hybrid — быстрый pre-screen; Icarus остаётся media signoff.

## Связанные документы

- [`rtl-status.md`](rtl-status.md) — synthesis readiness и AIG.
- [`roadmap.md`](roadmap.md) — следующий этап оптимизации.
- [`verilator.md`](verilator.md) — Verilator-пути.
- [`hybrid-media-dpi.md`](hybrid-media-dpi.md) — hybrid DPI.
