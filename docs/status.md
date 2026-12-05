# Статус и доказательная база

**Дата: 2026-12-05.** Документ фиксирует, что именно доказано, чем измерено и
что не заявляется. Любая цифра ниже имеет уровень: **verified** (симуляция /
exact), **measured** (вывод инструмента на указанной цели), **estimate**
(оценка без измерения) или **not claimed**.

## 0. Что вошло в main 2026-12-05

- Dock CST для 60K/138K: реальные локации пинов Sipeed (`13bbfa7`,
  `docs/dock-pinout.md`).
- One-write-port SD page cache: 1024×48 кэш страницы маппится в **3 SPX9**
  (`6020092`).
- Исправление геометрии страниц: **32 × 1024 слова** (лист = 1024 слова), а не
  512 × 64 (`818ef34`, `90262ed`; `docs/paging-swap.md`).
- Tang video/UI + keyboard: ветка `feat/tang-video-ui`, tip `0aca2c1`, merge
  `9b134bd`; входит в main `2760650`.
- SD loader/arbiter: ветка `feat/sd-loader-integration`, commit `8072894`,
  merge `2760650`.

## 1. Сводка

| Направление | Статус | Уровень | Где доказательство |
|---|---|---|---|
| Hosted `.dub` (golden) | **13/13 PASS exact** | verified | `docs/regression.md`, gate 2026-12-03 |
| Pipeline `.dub` | **13/13 PASS exact** (pre-FPU-split); **13/13** на ветке 21,65 МГц; **13/13** на `fpu-div-pack` | verified | `docs/regression.md`, `docs/pipeline.md` |
| Paged MMU (standalone) | 147 checks, 6 pytest | verified | `sv/tb/besm6_mmu_paged_tb.sv`, `tests/` |
| Paged MMU в FPGA-профилях | elaboration + directed smoke | verified (RTL) | `tests/test_besm6_a200t.py`, Zynq/Tang smoke |
| Media router + drum store | SD-drums default; 24-bank map, BSRAM fallback, absent-bank error | verified (directed TB) | `tests/test_besm6_media_router.py` |
| Tang 60K profile | 32K wrapper, boot smoke, paging; compact video (`VIDEO_COMPACT=1`); `run_checks.ps1` PASS | verified (RTL) | `fpga/tang60k/README.md` |
| Tang top core | **pipeline** (`PIPE_CORE=1`, CPI 2,9194) default; golden `PIPE_CORE=0` | verified (smoke/paging); hosted `.dub` через SoC top не заявлен | `fpga/tang138k/README.md` |
| SD FAT/menu `.dub` loader | host image builder + FAT16/32 + RTL directory/file/job loader + UART menu + shared SD arbiter + handover; standalone `besm6_sd_loader_top`; **15 tests** (sd_loader + dub_loader + media_sd_store + media + media_router) | verified (sim) | `tests/test_besm6_sd_loader.py`, `docs/dub-loader.md` |
| Loader board integration | RTL wrapper simulated; **не подключён** к Tang top; нет реальной карты/платы; интеграционный TB покрывает только sector 0 загруженной страницы | not claimed (board) | `docs/dub-loader.md` §8 |
| Tang monitor/keyboard | text video/UI + PS/2/UART keys интегрированы в Tang tops (sim); TMDS encoder + 640×480 HDMI wrapper; Dock TMDS/HPD CST; нет PHY/PLL; **34 tests** в группе | verified (sim/RTL); **not board-tested** | `docs/tang-video-ui.md`, `docs/hdmi-tx.md` |
| Video/UI integration | `besm6_tang_video_ui` (video core + keyboard/CDC/board glue): compact **4 774 LUT / 5 DPX9B**, full **5 994 LUT / 9 DPX9B**; **7 tests** | measured mapping; verified (sim) | `docs/tang-video-ui.md`, `tests/test_besm6_tang_video_ui.py` |
| Keyboard input RTL | PS/2 RX + UART terminal + 3 user keys; **10 tests** | verified (sim) | `tests/test_besm6_keyboard.py`, `docs/keyboard-input.md` |
| Text video/UI core | 80×30, font 8×16, 640×480, status/debug; full **5 312 LUT + 11 BSRAM**, compact **3 849 LUT + 5 BSRAM**; **10 tests** | verified (sim); measured mapping | `tests/test_besm6_video_text.py`, `docs/video-text.md` |
| Tang Dock CST | реальные пины Sipeed для 60K/138K; tiny-design `nextpnr-himbaechel` parse/pack/place/route проходит | verified (tool); **not board-tested** | `docs/dock-pinout.md` |
| SD page cache | 1024×48, ровно один write port → **3 SPX9**; 2 теста `media_sd_store` | measured mapping; verified (sim) | `fpga/tang60k/README.md` §2 |
| Geometry fix | лист/страница = **1024 слова**, 32 листа; не 512×64 | documented (spec/RTL model) | `docs/paging-swap.md` |
| A200T / Zynq / Tang 138K / Tang 60K | RTL + elaboration + smoke | verified (RTL) | `fpga/*/README.md` |
| Fit / bitstream / fmax для A200T/Zynq/Tang 138K/Tang 60K | **полного дизайна нет**; full-SoC LUT/BSRAM/fmax **не измерены** | not claimed / not measured | нет Vivado / Gowin EDA |
| GW5AST-138C OSS **pipeline-core** fit | **24 967 LUT4, 4 484 FF, 20,31 МГц** (`besm6_core_pipe_ooc`, экспериментальный CST) | measured (pipeline core OOC, не board top) | `synth/ecp5/README.md` |
| Tang/60K board-top fmax | **не измерен**; board top по умолчанию pipeline core (`PIPE_CORE=1`, CPI 2,9194), golden `PIPE_CORE=0` — опция; full SoC fit pending | not claimed | `fpga/tang138k/README.md` |
| GW5AT-60B OSS **pipeline-core** fit | **21,37 МГц** (beta=0.8; 24 967 LUT4 = 41,7 %, 4 484 FF; default placer failed) | measured (core-only, экспериментальный CST) | `fpga/tang60k/README.md` |
| GW5AT-60B **console SoC** fit (no-service) | **32 816 LUT4 (54,8 %), 6 170 DFF, 99/118 BSRAM (83,9 %), 3 024 ALU, fmax 26,55 МГц, WNS +2,33 нс**; bitstream 20 701 118 B, SHA-256 `58CB389269BD88B06AD0B750F74B519AD9FBC842B5862E5008B4570155999A20` | measured (OSS nextpnr + gowin_pack; `besm6_tang60k_console_top`, `BESM6_EXTERNAL_SERVICES`, без print/media; legacy SD store `SD_MENU=0`, в top включён `SD_MENU=1` для следующей сборки) | `fpga/tang60k/logs/pnr-Full-20261205-143854/`, `docs/tang60b-final-plan.md` |
| GW5AT-60B **console-min** (print-only, legacy SD) | **42 662 LUT4 (71,2 %), 7 728 DFF, 99/118 BSRAM (83,9 %), 3 544 ALU, fmax 26,47 МГц, WNS +2,22 нс**; bitstream 20 628 934 B, SHA-256 `D321F3552AB3045E8748508382E1960029D4EA6B59E45EDAE4CA104EC11C28C2` | measured (OSS nextpnr + gowin_pack; `BESM6_PRINT_ONLY`+`BESM6_PRINT_NO_REAL`, `SD_MENU=0`, legacy SD) | `fpga/tang60k/logs/pnr-Full-20261205-165057/`, `docs/tang60b-final-plan.md` |
| GW5AT-60B full console (FAT menu + media) | **не влезает** (print+SD-menu placement fail; media сам 66 943 LUT) → 138K | not claimed for 60B | `docs/print-media-synth.md` |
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
| Native MONSYS OS boot | **не доказан, вне scope**; multiprogramming тоже не заявлен | not claimed | `docs/monsys.md` |
| Реальная SD-карта | **не проверена**; card handover только в симуляции | not claimed | stub-симуляция |
| Formal | 26 PASS, 2 UNKNOWN, 8 expected FAIL | verified (safety) | `synth/formal/README.md` |
| Verilator lint | **0 warnings** | measured | `synth/complete/README.md` |
| Пост-merge целевые группы (05.12.2026) | **34 passed** (tang_video_ui + video_text + keyboard + hdmi_tx + area_config) + **15 passed** (sd_loader + dub_loader + media_sd_store + media + media_router); Tang 60K/138K `run_checks.ps1` PASS | verified (sim/elaboration) | pytest, logs под `fpga/*/logs/` |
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
- Full-SoC LUT/BSRAM/fmax для Tang **не измерены**: full-Tang synth stalls,
  отдельный SoC-datapath synth ещё идёт, JSON не получен.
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

## 6. Ресурсный учёт (mapping, не fit)

Ниже — только измеренные mapping-счётчики. Это **не** fit, **не**
place-and-route, **не** fmax и **не** utilization полного дизайна. Строки
относятся к разным scope и не складываются.

### 6.1. Измеренные scope

| Scope | Что входит | LUT | FF/DFF | BSRAM | fmax | Класс |
|---|---|---|---:|---:|---:|---|
| `besm6_core_pipe_ooc`, GW5AT-60B | только pipeline core; beta=0.8; экспериментальный CST | 24 967 LUT4 | 4 484 FF | 0 | **21,37 МГц** | measured (OOC P&R; default placer failed; hold/timing warnings) |
| `besm6_core_pipe_ooc`, GW5AST-138C | тот же core | 24 967 LUT4 | 4 484 FF | 0 | **20,31 МГц** | measured (OOC P&R; экспериментальный CST) |
| `besm6_media_sd_store` | весь SD store + byte-stream `besm6_sd_spi_stream`; page cache 1024×48; без 4096-битных sector beats | 504 LUT4; всего 929 LUT1–4 (66 LUT1 + 175 LUT2 + 184 LUT3 + 504 LUT4) | 466 DFFCE + 20 DFFPE | **3 SPX9** | — | measured mapping (streaming refactor) |
| `besm6_tang_video_ui`, compact | video core + keyboard/CDC/board glue, `COMPACT_PAGES=1` | 4 774 LUT1–4 | 2 705 DFF | **5 DPX9B** | — | measured mapping |
| `besm6_tang_video_ui`, full | то же, `COMPACT_PAGES=0` | 5 994 LUT1–4 | 3 034 DFF | **9 DPX9B** | — | measured mapping |
| `besm6_video_text`, compact | только video core | 3 849 LUT1–4 | 760 DFF | **5 DPX9B** | — | measured mapping |
| `besm6_video_text`, full | только video core | 5 312 LUT1–4* | 1 094 DFF | **11** (3 DPX9B + 8 SDPX9B) | — | measured mapping |

\* В текущей таблице `docs/video-text.md` после compact-рефактора стоит **5 236**
LUT; исходное измерение — 5 312. Оба числа — mapping, разница не влияет на
BSRAM-бюджет. Здесь для консервативности оставлено 5 312.

**Почему нельзя сложить.** `besm6_core_pipe_ooc` — только ядро, без SoC,
памяти, media, видео и SD. `besm6_tang_video_ui` — интеграционная обвязка
(video core + keyboard/CDC/board glue), а `besm6_video_text` — только
видеоядро. Это альтернативные scope одного и того же дизайна: 4 774 + 3 849
или 5 994 + 5 312 не имеют смысла. SD store — отдельный media-блок, а не
часть video scope.

### 6.2. 60K BSRAM budget

| Конфигурация | main 32K | video | SD page cache | Итого | Свободно |
|---|---:|---:|---:|---:|---:|
| compact video | 96 | 5 | 3 | **104 / 118** | 14 |
| full video | 96 | 11 | 3 | **110 / 118** | 8 |

Это арифметика по измеренным mapping-счётчикам, **не fit**. Она не учитывает
размещение BSRAM-колонок, остальную логику, IO и timing. Полный SoC fit не
выполнен, поэтому 104/118 — бюджет, а не доказательство влезания.

### 6.3. Что measured, что estimate, что not claimed

| Пункт | Значение | Класс | Комментарий |
|---|---|---|---|
| 60B core-only pipeline P&R | 24 967 LUT4 / 4 484 FF / 0 BSRAM / **21,37 МГц** | **measured** | OOC, beta=0.8, experimental CST, hold warnings; **не board** |
| 138C core-only pipeline P&R | 24 967 LUT4 / 4 484 FF / 0 BSRAM / **20,31 МГц** | **measured** | OOC, experimental CST; **не board** |
| SD store mapping | 504 LUT4 / 466 DFF / **3 SPX9** | **measured** | mapping only; 929 LUT1–4 всего; до streaming-рефактора было 10 907 LUT4 / 12 720 DFF |
| video/UI integration mapping | 4 774–5 994 LUT; 5–9 DPX9B | **measured** | mapping only; alternate scope |
| text video core mapping | 3 849–5 312 LUT; 5–11 BSRAM | **measured** | mapping only; alternate scope |
| 60K BSRAM budget | 104/118 (compact) или 110/118 (full) | **estimate** (budget arithmetic) | сумма измеренных mapping-чисел, не fit |
| Full-SoC LUT/BSRAM/fmax | **не измерены** | **not measured** | full-Tang synth stalls; SoC-datapath synth ещё идёт, JSON не получен |
| Board fmax, bitstream, PLL lock, HDMI link, monitor, real keyboard, real SD | — | **not claimed** | нет платы/стенда |
| Native OS boot, multiprogramming | — | **not claimed** | по-прежнему blocked |
| 34 + 15 tests, Tang `run_checks` | **PASS** | **verified** | sim/elaboration, 2026-12-05 |

## 7. Границы

- Нет native MONSYS OS boot и multiprogramming; hosted-примеры —
  функциональный гейт.
- Нет физического ленточного контроллера; media — модель/SD-backend.
- Нет реальной SD-карты, электрики, hot-plug и board handover; SD loader RTL
  wrapper не подключён к Tang top.
- Нет fit/bitstream **полного дизайна** для A200T/Zynq/Tang 138K/Tang 60K;
  OSS pipeline-core OOC 20,31 МГц на 138C и tiny bitstream — не board
  sign-off. Full-SoC LUT/BSRAM/fmax **не измерены**: full-Tang synth stalls,
  SoC-datapath synth ещё идёт, JSON не получен.
- Video/UI и keyboard интегрированы в RTL и симуляции, но нет PLL/HDMI PHY,
  монитора, реальной клавиатуры и board-tested video.
- Нет ASIC timing.
- Hybrid Verilator — pre-screen, не cycle-accurate и не media signoff.

## 8. Следующий гейт

Merge уже сделан. Дальше — только измеримые шаги, без оценок вместо
результатов:

1. Дождаться завершения SoC-datapath synth (32K, `PIPE_CORE=1`,
   `PAGED_MMU=0`) и зафиксировать JSON: LUT/FF/BSRAM. Это всё ещё **не fit**.
2. P&R на **GW5AST-138C** (340 BSRAM, запас), затем на **GW5AT-60B**
   (118 BSRAM, tight target; compact video — default для 60K).
3. Только после P&R — board bring-up: PLL/clock, reset/key polarity, UART, SD,
   video/HDMI. Board claims требуют железа.

До шага 2 любые «полный SoC влезает / fmax / bitstream» — **not claimed**.

## 9. Связанные документы

- [`regression.md`](regression.md) — 13/13, CPI, BEMSH, Dhrystone.
- [`rtl-status.md`](rtl-status.md) — границы RTL/моделей, synthesis readiness.
- [`chip-economics.md`](chip-economics.md) — платы, ECP5, Sky130.
- [`fpga-profiles.md`](fpga-profiles.md) — четыре FPGA-профиля.
- [`tang-video-ui.md`](tang-video-ui.md) — Tang video/UI, CDC, ресурсы.
- [`dub-loader.md`](dub-loader.md) — SD loader/arbiter, FAT/меню.
- [`../fpga/tang138k/README.md`](../fpga/tang138k/README.md),
  [`../fpga/tang60k/README.md`](../fpga/tang60k/README.md) — Tang 138K/60K.
- [`architecture-diagrams.md`](architecture-diagrams.md) — схемы.
