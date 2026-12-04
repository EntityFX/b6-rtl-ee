# Статус и доказательная база

**Дата: 2026-12-03.** Документ фиксирует, что именно доказано, чем измерено и
что не заявляется. Любая цифра ниже имеет уровень: **verified** (симуляция /
exact), **measured** (вывод инструмента на указанной цели), **estimate**
(оценка без измерения) или **not claimed**.

## 1. Сводка

| Направление | Статус | Уровень | Где доказательство |
|---|---|---|---|
| Hosted `.dub` (golden) | **13/13 PASS exact** | verified | `docs/regression.md`, gate 2026-12-03 |
| Pipeline `.dub` | **13/13 PASS exact** (pre-FPU-split); **13/13** на ветке 21,65 МГц; **13/13** на `fpu-div-pack` | verified | `docs/regression.md`, `docs/pipeline.md` |
| Paged MMU (standalone) | 147 checks, 6 pytest | verified | `sv/tb/besm6_mmu_paged_tb.sv`, `tests/` |
| Paged MMU в FPGA-профилях | elaboration + directed smoke | verified (RTL) | `tests/test_besm6_a200t.py`, Zynq/Tang smoke |
| Media router + drum store | SD-drums default; 24-bank map, BSRAM fallback, absent-bank error | verified (directed TB) | `tests/test_besm6_media_router.py` |
| Tang 60K profile | 32K wrapper, boot smoke, paging | verified (RTL) | `fpga/tang60k/README.md` |
| Tang top core | **pipeline** (`PIPE_CORE=1`, CPI 2,9194) default; golden `PIPE_CORE=0` | verified (smoke/paging); hosted `.dub` через SoC top не заявлен | `fpga/tang138k/README.md` |
| SD FAT/menu `.dub` loader | host image builder + FAT16/32 reader/file stream/job loader; **8 tests** | verified (sim) | `tests/test_besm6_dub_loader.py`, `docs/dub-loader.md` |
| Loader board integration | shared SD arbiter, UART menu, SoC-level `.dub` boot | not claimed | нет реальной карты/платы |
| Tang monitor/keyboard | TMDS encoder + 640×480 HDMI wrapper (sim); Dock TMDS/HPD CST; vendor DVI TX IP path documented; no PS/2/USB host | encoder sim-verified; **not board-tested** | `docs/hdmi-tx.md`, `fpga/tang60k/README.md` §1.1 |
| Keyboard input RTL | PS/2 RX + UART terminal + 3 user keys; **10 tests** | verified (sim) | `tests/test_besm6_keyboard.py`, `docs/keyboard-input.md` |
| Text video/UI core | 80×30, font 8×16, 640×480, status/debug; full **5 312 LUT + 11 BSRAM**, compact **3 849 LUT + 5 BSRAM**; **10 tests** | verified (sim) | `tests/test_besm6_video_text.py`, `docs/video-text.md` |
| A200T / Zynq / Tang 138K / Tang 60K | RTL + elaboration + smoke | verified (RTL) | `fpga/*/README.md` |
| Fit / bitstream / fmax для A200T/Zynq/Tang 138K/Tang 60K | **полного дизайна нет** | not claimed | нет Vivado / Gowin EDA |
| GW5AST-138C OSS **pipeline-core** fit | **24 967 LUT4, 4 484 FF, 20,31 МГц** (`besm6_core_pipe_ooc`, экспериментальный CST) | measured (pipeline core, не golden Tang top) | `synth/ecp5/README.md` |
| Tang/60K board-top fmax | **не измерен**; board top uses the golden core (CPI 4,190), full SoC fit pending | not claimed | `fpga/tang138k/README.md` |
| GW5AT-60B OSS **pipeline-core** fit | **21,37 МГц** (beta=0.8; 24 967 LUT4 = 41,7 %, 4 484 FF; default placer failed) | measured (core-only, экспериментальный CST) | `fpga/tang60k/README.md` |
| GW5AT-60B full SoC fit | **не прогнан**; 32K-only, 118 BSRAM | not claimed | `fpga/tang60k/README.md` |
| ECP5-85F timing | **7,65 МГц** baseline | measured | `synth/ecp5/README.md` |
| ECP5-85F + 2-stage FPU | **18,37 МГц** | measured (ветка `fpu-pipeline`) | `synth/ecp5/README.md` |
| ECP5-85F + index-order FIFO | **21,65 МГц** | measured (ветка `fpu-pipeline`, `3e2cd4c`; 13/13 hosted `.dub`) | `synth/ecp5/README.md` |
| ECP5-85F + grouped slow FPU | **22,77 МГц** seed 1; **20,71–22,77 МГц** на seeds 1–3 (медиана 22,03) | measured (ветка `fpu-div-pack`, `378e4fd`; 13/13 hosted `.dub`) | `synth/ecp5/README.md` |
| 33 МГц на ECP5 | **не достигнуто** | target | WNS −15,9 нс |
| 77 МГц | **не продемонстрировано** | target | — |
| Xilinx / Tang board fmax | **не измерено** (OSS pipeline-core OOC 20,31 МГц на GW5AST-138C — не board) | not claimed (board) | нет vendor STA |
| Sky130 HD area (pipe core) | **0,507 мм²**, 88 609 cells | measured (area) | `synth/sta/README.md` |
| Gowin BSRAM mapping | 32K = **96 SP**, 64K = 192, 128K = 384 | measured (`synth_gowin`, GW5A); `tests/test_besm6_bsram_gowin.py` | `sv/rtl/besm6_mem_bsram.sv` |
| ASIC timing | **нет** | not claimed | нет OpenSTA |
| Native MONSYS OS boot | **не доказан, вне scope** | not claimed | `docs/monsys.md` |
| Реальная SD-карта | **не проверена** | not claimed | stub-симуляция |
| Formal | 26 PASS, 2 UNKNOWN, 8 expected FAIL | verified (safety) | `synth/formal/README.md` |
| Verilator lint | **0 warnings** | measured | `synth/complete/README.md` |
| Полный unittest (03.12.2026) | **359 ran, OK, 6 skipped** | verified | `unittest discover`, 417 с |

## 2. Функциональный гейт

Hosted `.dub` — главный критерий корректности. PASS означает: RTL дошёл до
STOP, `K/H/A/Y/R/C` активны, все 32 768 слов памяти и декодированный вывод
совпали с C#-эталоном.

Состав 13 примеров:

```text
algol  assem  b/fibonacci  b/hello  bemsh
dhrystone-baseline-ftn  dhrystone-baseline  dhrystone-num1-ftn
dhrystone-num10-ftn  forex  fortran  ftn  pascal
```

Прогон на слитом main (2026-12-03) выполнен тремя группами; уникально все
13 — PASS. Детальные циклы и CPI — `docs/regression.md`.

## 3. Частота

### Что измерено

| Цель | Конфигурация | fmax | WNS vs 33 МГц |
|---|---|---:|---:|
| ECP5-85F | baseline FPU (1-stage) | **7,65 МГц** | −100,3 нс |
| ECP5-85F | 2-stage FPU fast path | **18,37 МГц** | −24,1 нс |
| ECP5-85F | + index-order fetch FIFO | **21,65 МГц** | −15,9 нс |
| ECP5-85F | + grouped slow FPU (`fpu-div-pack`) | **22,77 МГц** (seeds 1–3: 20,71–22,77; медиана 22,03) | −13,6 нс (seed 1) |
| ECP5-85F | 3-stage FPU (cross-check) | 17,92 МГц | −25,5 нс |

- Инструмент: `nextpnr-ecp5` 0.11.1, post-route, LFE5U-85F CABGA381.
- Поток: block-level OOC harness, legacy ABC без ECP5 delay model.
- 21,65 МГц — ветка `fpu-pipeline` (`3e2cd4c`); на ней подтверждены 13/13 hosted `.dub`.
- `fpu-div-pack`: seeds 1–3 дают **22,77 / 20,71 / 22,03 МГц** (диапазон 20,71–22,77, медиана 22,03); критический путь во всех трёх — на `u_fetch_fifo.entry_q`, не FPU.
- После 2-stage FPU критический путь — **fetch FIFO**; после index-order FIFO — EX hazard/flush/redirect-конус.
- 3-я стадия FPU не дала прироста (лимитер сместился) и не оставлена.

### Что не измерено

- Artix-7 A200T, Zynq-7020 PL, Tang GW5AST-138, Tang GW5AT-60 — нет полного vendor fit; OSS pipeline-core OOC на GW5AST-138C есть.
- Board-level fmax, I/O timing, full-design bitstream.
- 33 МГц и 77 МГц — **цели**, не результаты.

## 4. Площадь

| Метрика | Значение | Уровень |
|---|---:|---|
| `besm6_core_pipe` mapped cells (Sky130 HD) | **88 609** | measured (area) |
| Sequential | **2 960 FF** | measured |
| Площадь логики | **507 197,69 µm² = 0,507 мм²** | measured (no timing) |
| Generic `besm6_core_pipe` | 76 212 cells / 2 960 FF | measured (generic) |
| Generic `besm6_core` (golden) | 181 304 cells / 1 239 FF | measured (generic) |
| Generic `besm6_fpu_unit` | 59 821 cells / 633 FF | measured (generic) |

Sky130 — **только area**, без timing/slack/fmax/placement/CTS; ABC без area
recovery, консервативный mapping. Generic cells — не LUT и не µm².

## 5. FPGA-профили

| Профиль | 32K | 64K | 128K | Paging | Media |
|---|---|---|---|---|---|
| A200T (XC7A200T) | B-SRAM | B-SRAM | B-SRAM | opt-in | SD SPI |
| Zynq-7020 | BRAM | BRAM | external SRAM | opt-in | PS/ARM |
| Tang 138K | B-SRAM | B-SRAM | external / DDR3 seam | opt-in | SD SPI / AE350 |
| Tang 60K (GW5AT-60B) | B-SRAM | — | — | opt-in | SD SPI |

Default везде — **32K direct/identity**. Paged MMU включается опционально.
Tang 60K — **только 32K**: 64K/128K и BSRAM-барабаны не влезают. Барабаны по
умолчанию на SD (`DRUM_ON_SD=1`), диски/ленты — SD; DDR3/BSRAM — опции.
Подробности и non-claims — `docs/fpga-profiles.md`.

## 6. Границы

- Нет native MONSYS OS boot; hosted-примеры — функциональный гейт.
- Нет физического ленточного контроллера; media — модель/SD-backend.
- Нет реальной SD-карты, электрики и hot-plug.
- Нет fit/bitstream **полного дизайна** для A200T/Zynq/Tang 138K/Tang 60K; OSS pipeline-core OOC 20,31 МГц на 138C и tiny bitstream — не board sign-off.
- Нет ASIC timing.
- Hybrid Verilator — pre-screen, не cycle-accurate и не media signoff.

## 7. Связанные документы

- [`regression.md`](regression.md) — 13/13, CPI, BEMSH, Dhrystone.
- [`rtl-status.md`](rtl-status.md) — границы RTL/моделей, synthesis readiness.
- [`chip-economics.md`](chip-economics.md) — платы, ECP5, Sky130.
- [`fpga-profiles.md`](fpga-profiles.md) — четыре FPGA-профиля.
- [`../fpga/tang138k/README.md`](../fpga/tang138k/README.md),
  [`../fpga/tang60k/README.md`](../fpga/tang60k/README.md) — Tang 138K/60K.
- [`architecture-diagrams.md`](architecture-diagrams.md) — схемы.
