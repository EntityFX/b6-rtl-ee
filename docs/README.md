# Документация BESM-6-FPGA

**Дата: 2026-12-06.** Единственный индекс документации. Проект — RTL-реализация
БЭСМ-6 на FPGA: точная ISA, hosted/диагностический стенд, профили MIN (Tang
60K) и FULL (Tang 138K), VGA/PS-2/SD. Документы организованы **по слоям
архитектуры**, а не по вехам.

> **Правило:** один архитектурный слой = один документ. Никаких per-milestone
> дубликатов. Исторические отчёты слиты в канонический документ и удалены; в
> конце каждого merged-документа есть короткий список **Sources merged**.

## С чего начать

1. [`status.md`](status.md) — живой снимок: что доказано, чем измерено и что не
   заявляется.
2. [`architecture.md`](architecture.md) — слои, boot dataflow, профили MIN/FULL,
   карта памяти и схемы.
3. [`verification.md`](verification.md) — evidence levels, 13/13, CPI, CDC, P&R,
   Verilator, RTL status.
4. [`edu/README.md`](edu/README.md) — руководство студента,
   [`edu/quick-reference.md`](edu/quick-reference.md) и
   [`edu/lab1.md`](edu/lab1.md).

## Легенда доказательств

| Уровень | Значение |
|---|---|
| **verified** | exact-симуляция / lockstep / formal safety |
| **measured** | вывод конкретного инструмента на указанной цели (ECP5, Gowin OOC, Sky130, P&R) |
| **estimate** | оценка/арифметика без измерения |
| **projection** | арифметика из измеренных чисел, не fit |
| **not claimed** | не заявляется (нет EDA/платы/кремния) |

Правила чтения:

- `verified=false`, `hardwareOsBootProven=false`; `timingStatus`: ECP5 и Gowin
  **core-only OOC** — measured, Xilinx/Tang board/ASIC — unknown.
- Generic cells, AIG и CMOS-proxy — **не** LUT, не µm² и не fmax.
- Hosted `.dub` — функциональный гейт, **не** native MONSYS OS boot.
- Hybrid Verilator — быстрый pre-screen, не cycle-accurate и не media signoff.
- Board-level fmax/bitstream/monitor/SD/keyboard не заявляются без платы.

## Архитектурная карта

| Слой | Канонический документ | Примечание |
|---|---|---|
| ISA | [`isa.md`](isa.md) | регистры, форматы, 80 кодов, stack/extracode |
| System | [`architecture.md`](architecture.md) | слои/контракты, boot, профили, карта памяти, схемы |
| Microarchitecture | [`microarchitecture.md`](microarchitecture.md) | IF/ID/EX/MEM-WB, hazard, FPU, CPI, pipeline history |
| SoC / bus / MMU / extracodes | [`soc.md`](soc.md) | official top, память/IRQ/DMA, extracode ABI, paging/swap |
| Storage | `storage.md` [planned] → [`dub-loader.md`](dub-loader.md) | SD/FAT, `.JOB`, барабаны/диски/ленты; пока in-flight loader |
| Boot / MONSYS | `boot.md` [planned] → [`monsys.md`](monsys.md) | меню → COSY drum → MONSYS → транслятор; evidence — [`menu-boot-proof.md`](menu-boot-proof.md) |
| Video / UI | `video.md` [planned] → [`video-text.md`](video-text.md) | текст 80×30/128×48, страницы, VGA; in-flight |
| Input | `input.md` [planned] → [`keyboard-input.md`](keyboard-input.md) | PS/2, UART-терминал, 3 клавиши; in-flight |
| Debug | `debug.md` [planned] → [`menu-ui-design.md`](menu-ui-design.md) | E67 watch/E75 intercept + DEBUG/МЕМ UI; in-flight |
| Boards | [`boards.md`](boards.md) | Tang 60K/138K, A200T, Zynq: матрица, пины, MIN/FULL, VGA/HDMI/PS-2, bring-up |
| Verification | [`verification.md`](verification.md) | regression, CDC, P&R, Verilator, multi-job, RTL/export |
| Performance | [`performance.md`](performance.md) | area/fmax, 60K/138K бюджеты, backlog, DSP, print/media, economics |
| Roadmap | [`roadmap.md`](roadmap.md) | 13 фаз, gates, MIN/FULL, critical path, quality backlog |
| Decisions | [`decisions.md`](decisions.md) | ADR-лог, audit, cleanup, deferred dispatcher |
| Education | [`edu/README.md`](edu/README.md) | студенческое руководство, лабы, quick reference |
| Diagrams | [`diagrams/README.md`](diagrams/README.md) | SVG/PNG, генерация, дизайн-система |
| Publications | [`papers/paper-fpga-besm6.md`](papers/paper-fpga-besm6.md), [`papers/paper-fpga-besm6-response.md`](papers/paper-fpga-besm6-response.md), [`papers/paper-besm6-chip.md`](papers/paper-besm6-chip.md), [`papers/paper-fpga-besm6-peer-review.md`](papers/paper-fpga-besm6-peer-review.md) | препринты и рецензия; не архитектурные документы |

`[planned]` — слой ещё не выделен в отдельный файл; ссылка ведёт на временный
in-flight документ. После его слияния `[planned]` заменяется на прямой адрес, а
старый файл удаляется.

### Поддерживающие документы

Они не являются отдельными архитектурными слоями и не должны разрастаться:

- [`status.md`](status.md) — живой снимок доказательств (не сливается в
  `verification.md`).
- [`hybrid-media-dpi.md`](hybrid-media-dpi.md) — hybrid C++ media через DPI;
  подробность к `verification.md`.
- [`menu-boot-proof.md`](menu-boot-proof.md) — simulation proof меню → drum 1 →
  SoC-stub; evidence к `boot.md`.
- [`diagrams/DESIGN.md`](diagrams/DESIGN.md) — правила схем.

## Порядок чтения

### Студент

1. [`edu/README.md`](edu/README.md) — включение, меню, клавиши, страницы,
   восьмеричный формат, `M0..M15`, АЦПУ-128.
2. [`edu/quick-reference.md`](edu/quick-reference.md) — шпаргалка.
3. [`edu/lab1.md`](edu/lab1.md) — первая лаба.
4. [`isa.md`](isa.md) — справочник команд (по мере необходимости).
5. [`architecture.md`](architecture.md) §2 и §5 — как загружается `.dub` и как
   читать схему.

### RTL-контрибьютор

1. [`architecture.md`](architecture.md) — границы слоёв и инварианты.
2. [`isa.md`](isa.md) — архитектурный контракт.
3. [`microarchitecture.md`](microarchitecture.md) — стадии, hazard, FPU, CPI.
4. [`soc.md`](soc.md) — top, bus/MMU/IRQ/DMA, extracodes, paging.
5. [`verification.md`](verification.md) — как проверять (13/13, lockstep,
   directed, CDC, P&R).
6. [`boards.md`](boards.md) — если меняется board top/CST.
7. [`performance.md`](performance.md) — бюджеты и цена изменения.
8. [`roadmap.md`](roadmap.md) и [`decisions.md`](decisions.md) — что делать
   дальше и почему приняты текущие решения.

### Ревьюер

1. [`status.md`](status.md) — текущая матрица evidence.
2. [`verification.md`](verification.md) — чем именно доказано.
3. [`architecture.md`](architecture.md) — соответствие слоёв и non-claims.
4. [`boards.md`](boards.md) — board-level результаты и границы.
5. [`performance.md`](performance.md) — area/fmax и что не измерено.
6. [`roadmap.md`](roadmap.md) §5 и §12–§14 — 13 фаз, DoD, gates, остаток.
7. [`decisions.md`](decisions.md) — audit/cleanup и отложенные решения.
8. [`papers/`](papers/paper-fpga-besm6.md) — публикации (не источник текущего
   статуса).

## Правила документации

- **Один слой — один документ.** Новый per-milestone отчёт не создаётся; он
  сливается в канонический документ, а старый файл удаляется.
- Каждый merged-документ заканчивается списком **Sources merged** с именами
  старых файлов.
- Любая цифра имеет метку verified/measured/estimate/projection/not claimed.
  Нельзя смешивать generic cells, LUT, µm² и fmax.
- Нельзя складывать block-level scopes (core, SD store, video core, video/UI
  integration) — это разные netlist-границы.
- Плановые документы помечены `[planned]` и временно ссылаются на in-flight
  файл; после слияния ссылка обновляется.
- In-flight документы (`video-text.md`, `tang-video-ui.md`, `vga-board.md`,
  `menu-ui-design.md`, `keyboard-input.md`, `monsys.md`, `dub-loader.md`,
  `debug-mem.md`, `edu/**`) не редактируются параллельными агентами.
