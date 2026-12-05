# Документация

Канонический набор после консолидации. Исторические per-milestone отчёты
слиты в `pipeline.md`; старые имена файлов заменены.

**Дата: 2026-12-03.**

## С чего начать

1. [`status.md`](status.md) — что доказано, чем измерено и что не заявляется.
2. [`architecture-diagrams.md`](architecture-diagrams.md) — общая схема SoC,
   структура процессора и три FPGA-профиля.
3. [`regression.md`](regression.md) — 13/13 exact, CPI, BEMSH, Dhrystone.
4. [`edu/README.md`](edu/README.md) — руководство студента и
   [`edu/lab1.md`](edu/lab1.md), [`edu/quick-reference.md`](edu/quick-reference.md).

## Архитектура

| Документ | Содержание |
|---|---|
| [`soc.md`](soc.md) | официальный SoC top, карта памяти/MMU/boot/media/MMIO/IRQ/DMA, инвентарь блоков |
| [`keyboard-input.md`](keyboard-input.md) | PS/2-приёмник, три пользовательские клавиши, UART-терминал, страницы видео, ограничения платы |
| [`architecture-diagrams.md`](architecture-diagrams.md) | схемы SoC, процессора, paging и плат (SVG/PNG) |
| [`microarchitecture.md`](microarchitecture.md) | стадии, hazard/forwarding, FPU, память/шина/MMU, supervisor/IRQ/debug, CPI/area |
| [`isa.md`](isa.md) | полный ISA reference: регистры, форматы, все 80 кодов, stack/extracode |
| [`paging-swap.md`](paging-swap.md) | историческая подкачка/выкачка, модель `besm6.net`, PTE/RP/RZ, SD-свопинг |
| [`extracode.md`](extracode.md) | контракт CPU ↔ сервисы, разбиение экстракодов, C-active/`c_active` |

## Верификация

| Документ | Содержание |
|---|---|
| [`regression.md`](regression.md) | 13 `.dub`, golden/pipeline/hybrid таблицы, BEMSH, Dhrystone, `dub_regression.py`, DMIPS-границы |
| [`rtl-status.md`](rtl-status.md) | границы RTL/моделей, export/elaboration, synthesis readiness, lint, KR1554 |
| [`pipeline.md`](pipeline.md) | план, история M1–M4b2c, FPU retimed, 13/13 evidence |
| [`verilator.md`](verilator.md) | full-RTL hierarchical Verilator и его цена |
| [`hybrid-media-dpi.md`](hybrid-media-dpi.md) | hybrid C++ media через DPI, `--hybrid-exe`, caveats |
| [`monsys.md`](monsys.md) | hosted MONSYS bootstrap и точный native OS boot blocker |
| [`menu-boot-proof.md`](menu-boot-proof.md) | simulation proof: FAT `.JOB` menu -> media drum 1 -> SoC-stub `*64` output, plus negative cases |
| [`multijob-runner.md`](multijob-runner.md) | Phase 0 host-side sequential `.dub` batch runner; не multiprogramming |

## Платы, частота, площадь

| Документ | Содержание |
|---|---|
| [`fpga-profiles.md`](fpga-profiles.md) | A200T / Zynq-7020 / Tang 138K, 32/64/128K, SD, paging, non-claims |
| [`fpu-dsp.md`](fpu-dsp.md) | GW5A DSP mapping для FPU-множителя: blocker `synth_gowin`, 9×`MULT12X12`, before/after LUT/FF/DSP |
| [`chip-economics.md`](chip-economics.md) | платы, ASIC-процесс, транзисторный бюджет, ECP5/Sky130 |
| [`roadmap.md`](roadmap.md) | Definition of Done, effort, quality backlog, следующий этап |

## Препринты

- [`paper-fpga-besm6.md`](paper-fpga-besm6.md) — «RTL-архитектура и FPGA-профили БЭСМ-6: верификация и измеренные результаты»: RTL, три профиля, paged MMU, SD, верификация, ECP5/Sky130, CPI/IPS и сравнение с оригиналом.
- [`paper-fpga-besm6-response.md`](paper-fpga-besm6-response.md) — point-by-point ответ на рецензию (M1–M12, S1–S10).
- [`paper-besm6-chip.md`](paper-besm6-chip.md) — общий RTL/verification companion: дифференциальная методика, MONSYS/BEMSH, hybrid Verilator, formal, микрокод E64.

## Уровни доказательств

| Уровень | Значение |
|---|---|
| **verified** | exact-симуляция / lockstep / formal safety |
| **measured** | вывод конкретного инструмента на указанной цели (ECP5, Sky130) |
| **estimate** | оценка без измерения |
| **not claimed** | не заявляется (нет EDA/платы/кремния) |

## Правила

- `verified=false`, `hardwareOsBootProven=false`; `timingStatus`: ECP5/Sky130 —
  measured, Xilinx/Tang/ASIC — unknown.
- Generic cells и AIG — не LUT, не µm² и не fmax.
- Hybrid — быстрый pre-screen, не full-RTL media signoff и не cycle-accurate.
- Native MONSYS OS boot — вне scope; физического ленточного контроллера нет.
- FPGA-профили A200T/Zynq/Tang — RTL-исходники; их fit/bitstream/fmax не
  заявляются без Vivado/Gowin EDA. ECP5-85F timing измерен отдельно
  (block-level OOC), Sky130 — только area.
