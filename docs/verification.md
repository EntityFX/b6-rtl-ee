# Верификация: доказательства, регрессия, потоки и статус RTL

Канонический документ верификации. Он утверждает, что доказано, каким
инструментом и что **не** заявляется. Он также содержит прежний живой снапшот
статуса как §0, плюс подробные доказательства регрессии, CDC, P&R, Verilator,
runner и RTL/экспорта.

> **Границы.** Hosted/диагностические фикстуры, а не native MONSYS OS boot и не
> готовность аппаратуры. `verified=false`, `hardwareOsBootProven=false`,
> `timingStatus=unknown`, кроме случаев, когда конкретное измеренное число
> помечено **measured**.

## 0. Текущий статус (живой снапшот)

Это консолидированный раздел статуса, который раньше жил в `status.md`. Это
снапшот от 2026-12-05; подробные доказательства — в разделах ниже. Каждое число
сохраняет метку verified/measured/estimate/not-claimed. Номера подразделов здесь
— исходная нумерация снапшота статуса, а не §1–§8 этого документа.

### 0. Что вошло в main 2026-12-05

- Dock CST для 60K/138K: реальные локации пинов Sipeed (`13bbfa7`,
  `docs/boards.md`).
- One-write-port SD page cache: 1024×48 кэш страницы маппится в **3 SPX9**
  (`6020092`).
- Исправление геометрии страниц: **32 × 1024 слова** (лист = 1024 слова), а не
  512 × 64 (`818ef34`, `90262ed`; `docs/soc.md`).
- Tang video/UI + keyboard: ветка `feat/tang-video-ui`, tip `0aca2c1`, merge
  `9b134bd`; входит в main `2760650`.
- SD loader/arbiter: ветка `feat/sd-loader-integration`, commit `8072894`,
  merge `2760650`.

### 1. Сводка

| Направление | Статус | Уровень | Где доказательство |
|---|---|---|---|
| Hosted `.dub` (эталон) | **13/13 PASS exact** | verified | `docs/verification.md`, гейт 2026-12-03 |
| Pipeline `.dub` | **13/13 PASS exact** (pre-FPU-split); **13/13** на ветке 21,65 МГц; **13/13** на `fpu-div-pack` | verified | `docs/verification.md`, `docs/microarchitecture.md` |
| Paged MMU (отдельно) | 147 проверок, 6 pytest | verified | `sv/tb/besm6_mmu_paged_tb.sv`, `tests/` |
| Paged MMU в FPGA-профилях | elaboration + направленный smoke | verified (RTL) | `tests/test_besm6_a200t.py`, Zynq/Tang smoke |
| Media router + drum store | барабаны SD по умолчанию; карта на 24 банка, fallback BSRAM, ошибка отсутствующего банка | verified (directed TB) | `tests/test_besm6_media_router.py` |
| Tang 60K profile | обёртка 32K, boot smoke, paging; compact video (`VIDEO_COMPACT=1`); `run_checks.ps1` PASS | verified (RTL) | `fpga/tang60k/README.md` |
| Tang top core | **pipeline** (`PIPE_CORE=1`, CPI 2,9194) default; golden `PIPE_CORE=0` | verified (smoke/paging); hosted `.dub` через SoC top не заявлен | `fpga/tang138k/README.md` |
| SD FAT/menu `.dub` loader | host-сборщик образов + FAT16/32 + RTL загрузчик directory/file/job + меню UART + общий арбитр SD + передача; автономный `besm6_sd_loader_top`; **15 тестов** (sd_loader + dub_loader + media_sd_store + media + media_router) | verified (sim) | `tests/test_besm6_sd_loader.py`, `docs/dub-loader.md` |
| Loader board integration | RTL wrapper симулирован; **не подключён** к Tang top; нет реальной карты/платы; интеграционный TB покрывает только sector 0 загруженной страницы | not claimed (board) | `docs/dub-loader.md` §8 |
| Tang monitor/keyboard | текстовые video/UI + клавиши PS/2/UART интегрированы в Tang tops (sim); кодировщик TMDS + обёртка HDMI 640×480; Dock TMDS/HPD CST; нет PHY/PLL; **34 теста** в группе | verified (sim/RTL); **not board-tested** | `docs/tang-video-ui.md`, `docs/boards.md` |
| Video/UI integration | `besm6_tang_video_ui` (видеоядро + клей keyboard/CDC/board): compact **4 774 LUT / 5 DPX9B**, full **5 994 LUT / 9 DPX9B**; **7 тестов** | measured mapping; verified (sim) | `docs/tang-video-ui.md`, `tests/test_besm6_tang_video_ui.py` |
| Keyboard input RTL | PS/2 RX + терминал UART + 3 пользовательские клавиши; **10 тестов** | verified (sim) | `tests/test_besm6_keyboard.py`, `docs/keyboard-input.md` |
| Text video/UI core | 80×30, шрифт 8×16, 640×480, статус/debug; full **5 312 LUT + 11 BSRAM**, compact **3 849 LUT + 5 BSRAM**; **10 тестов** | verified (sim); measured mapping | `tests/test_besm6_video_text.py`, `docs/video-text.md` |
| Tang Dock CST | реальные пины Sipeed для 60K/138K; разбор/pack/place/route крошечного дизайна `nextpnr-himbaechel` проходит | verified (tool); **not board-tested** | `docs/boards.md` |
| SD page cache | 1024×48, ровно один порт записи → **3 SPX9**; 2 теста `media_sd_store` | measured mapping; verified (sim) | `fpga/tang60k/README.md` §2 |
| Geometry fix | лист/страница = **1024 слова**, 32 листа; не 512×64 | documented (spec/RTL model) | `docs/soc.md` |
| A200T / Zynq / Tang 138K / Tang 60K | RTL + elaboration + smoke | verified (RTL) | `fpga/*/README.md` |
| Fit / bitstream / fmax для A200T/Zynq/Tang 138K/Tang 60K | **полного дизайна нет**; LUT/BSRAM/fmax полного SoC **не измерены** | not claimed / not measured | нет Vivado / Gowin EDA |
| GW5AST-138C OSS **pipeline-core** fit | **24 967 LUT4, 4 484 FF, 20,31 МГц** (`besm6_core_pipe_ooc`, экспериментальный CST) | measured (pipeline core OOC, не board top) | `synth/ecp5/README.md` |
| Tang/60K board-top fmax | **не измерен**; board top по умолчанию pipeline core (`PIPE_CORE=1`, CPI 2,9194), golden `PIPE_CORE=0` — опция; fit полного SoC ожидается | not claimed | `fpga/tang138k/README.md` |
| GW5AT-60B OSS **pipeline-core** fit | **21,37 МГц** (beta=0.8; 24 967 LUT4 = 41,7 %, 4 484 FF; размещение по умолчанию не удалось) | measured (core-only, экспериментальный CST) | `fpga/tang60k/README.md` |
| GW5AT-60B **console SoC** fit (no-service) | **32 816 LUT4 (54,8 %), 6 170 DFF, 99/118 BSRAM (83,9 %), 3 024 ALU, fmax 26,55 МГц, WNS +2,33 нс**; bitstream 20 701 118 B, SHA-256 `58CB389269BD88B06AD0B750F74B519AD9FBC842B5862E5008B4570155999A20` | measured (OSS nextpnr + gowin_pack; `besm6_tang60k_console_top`, `BESM6_EXTERNAL_SERVICES`, без print/media; legacy SD store `SD_MENU=0`, в top включён `SD_MENU=1` для следующей сборки) | `fpga/tang60k/logs/pnr-Full-20261205-143854/`, `docs/boards.md` |
| GW5AT-60B **console-min** (print-only, legacy SD) | **42 662 LUT4 (71,2 %), 7 728 DFF, 99/118 BSRAM (83,9 %), 3 544 ALU, fmax 26,47 МГц, WNS +2,22 нс**; bitstream 20 628 934 B, SHA-256 `D321F3552AB3045E8748508382E1960029D4EA6B59E45EDAE4CA104EC11C28C2` | measured (OSS nextpnr + gowin_pack; `BESM6_PRINT_ONLY`+`BESM6_PRINT_NO_REAL`, `SD_MENU=0`, legacy SD) | `fpga/tang60k/logs/pnr-Full-20261205-165057/`, `docs/boards.md` |
| GW5AT-60B полная консоль (FAT menu + media) | **не влезает** (сбой размещения print+SD-menu; media сам 66 943 LUT) → 138K | not claimed для 60B | `docs/performance.md` |
| ECP5-85F timing | **7,65 МГц** baseline | measured | `synth/ecp5/README.md` |
| ECP5-85F + 2-stage FPU | **18,37 МГц** | measured (ветка `fpu-pipeline`) | `synth/ecp5/README.md` |
| ECP5-85F + index-order FIFO | **21,65 МГц** | measured (ветка `fpu-pipeline`, `3e2cd4c`; 13/13 hosted `.dub`) | `synth/ecp5/README.md` |
| ECP5-85F + grouped slow FPU | **22,77 МГц** seed 1; **20,71–22,77 МГц** на seeds 1–3 (медиана 22,03) | measured (ветка `fpu-div-pack`, `378e4fd`; 13/13 hosted `.dub`) | `synth/ecp5/README.md` |
| 33 МГц на ECP5 | **не достигнуто** | target | WNS −15,9 нс |
| 77 МГц | **не продемонстрировано** | target | — |
| Xilinx / Tang board fmax | **не измерено** (OSS pipeline-core OOC 20,31 МГц на GW5AST-138C — не board) | not claimed (board) | нет vendor STA |
| Sky130 HD area (pipe core) | **0,507 мм²**, 88 609 cells | measured (area) | `synth/sta/README.md` |
| Gowin BSRAM mapping | 32K = **96 SP**, 64K = 192, 128K = 384 | measured (`synth_gowin`, GW5A); `tests/test_besm6_bsram_gowin.py` | `sv/rtl/soc/besm6_mem_bsram.sv` |
| ASIC timing | **нет** | not claimed | нет OpenSTA |
| Native MONSYS OS boot | **не доказан, вне scope**; multiprogramming тоже не заявлен | not claimed | `docs/monsys.md` |
| Реальная SD-карта | **не проверена**; card handover только в симуляции | not claimed | stub-симуляция |
| **Формальная верификация** | 26 PASS, 2 UNKNOWN, 8 ожидаемых FAIL | verified (safety) | `synth/formal/README.md` |
| Verilator lint | **0 предупреждений** | measured | `synth/complete/README.md` |
| Пост-merge целевые группы (05.12.2026) | **34 passed** (tang_video_ui + video_text + keyboard + hdmi_tx + area_config) + **15 passed** (sd_loader + dub_loader + media_sd_store + media + media_router); Tang 60K/138K `run_checks.ps1` PASS | verified (sim/elaboration) | pytest, logs под `fpga/*/logs/` |
| Полный unittest (03.12.2026) | **359 ran, OK, 6 skipped** | verified | `unittest discover`, 417 с |

### 2. Функциональный гейт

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
13 — PASS. Детальные циклы и CPI — `docs/verification.md`.

### 3. Частота

### Что измерено

| Цель | Конфигурация | fmax | WNS vs 33 МГц |
|---|---|---:|---:|
| ECP5-85F | baseline FPU (1-stage) | **7,65 МГц** | −100,3 нс |
| ECP5-85F | 2-stage FPU fast path | **18,37 МГц** | −24,1 нс |
| ECP5-85F | + index-order fetch FIFO | **21,65 МГц** | −15,9 нс |
| ECP5-85F | + grouped slow FPU (`fpu-div-pack`) | **22,77 МГц** (seeds 1–3: 20,71–22,77; медиана 22,03) | −13,6 нс (seed 1) |
| ECP5-85F | 3-stage FPU (cross-check) | 17,92 МГц | −25,5 нс |

- Инструмент: `nextpnr-ecp5` 0.11.1, post-route, LFE5U-85F CABGA381.
- Поток: блочный OOC harness, legacy ABC без модели задержек ECP5.
- 21,65 МГц — ветка `fpu-pipeline` (`3e2cd4c`); на ней подтверждены 13/13 hosted `.dub`.
- `fpu-div-pack`: seeds 1–3 дают **22,77 / 20,71 / 22,03 МГц** (диапазон 20,71–22,77, медиана 22,03); критический путь во всех трёх — на `u_fetch_fifo.entry_q`, не FPU.
- После 2-stage FPU критический путь — **fetch FIFO**; после index-order FIFO — EX hazard/flush/redirect-конус.
- 3-я стадия FPU не дала прироста (лимитер сместился) и не оставлена.

### Что не измерено

- Artix-7 A200T, Zynq-7020 PL, Tang GW5AST-138, Tang GW5AT-60 — нет полного vendor fit; OSS pipeline-core OOC на GW5AST-138C есть.
- Full-SoC LUT/BSRAM/fmax для Tang **не измерены**: full-Tang synth stalls,
  отдельный SoC-datapath synth ещё идёт, JSON не получен.
- fmax уровня платы, тайминг I/O, bitstream полного дизайна.
- 33 МГц и 77 МГц — **цели**, не результаты.

### 4. Площадь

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

### 5. FPGA-профили

| Профиль | 32K | 64K | 128K | Paging | Media |
|---|---|---|---|---|---|
| A200T (XC7A200T) | B-SRAM | B-SRAM | B-SRAM | по выбору | SD SPI |
| Zynq-7020 | BRAM | BRAM | внешняя SRAM | по выбору | PS/ARM |
| Tang 138K | B-SRAM | B-SRAM | внешняя / шов DDR3 | по выбору | SD SPI / AE350 |
| Tang 60K (GW5AT-60B) | B-SRAM | — | — | по выбору | SD SPI |

Default везде — **32K direct/identity**. Paged MMU включается опционально.
Tang 60K — **только 32K**: 64K/128K и BSRAM-барабаны не влезают. Барабаны по
умолчанию на SD (`DRUM_ON_SD=1`), диски/ленты — SD; DDR3/BSRAM — опции.
Подробности и non-claims — `docs/boards.md`.

### 6. Ресурсный учёт (mapping, не fit)

Ниже — только измеренные mapping-счётчики. Это **не** fit, **не**
place-and-route, **не** fmax и **не** utilization полного дизайна. Строки
относятся к разным scope и не складываются.

### 6.1. Измеренные scope

| Scope | Что входит | LUT | FF/DFF | BSRAM | fmax | Класс |
|---|---|---|---:|---:|---:|---|
| `besm6_core_pipe_ooc`, GW5AT-60B | только pipeline core; beta=0.8; экспериментальный CST | 24 967 LUT4 | 4 484 FF | 0 | **21,37 МГц** | measured (OOC P&R; default placer failed; hold/timing warnings) |
| `besm6_core_pipe_ooc`, GW5AST-138C | тот же core | 24 967 LUT4 | 4 484 FF | 0 | **20,31 МГц** | measured (OOC P&R; экспериментальный CST) |
| `besm6_media_sd_store` | весь SD store + byte-stream `besm6_sd_spi_stream`; page cache 1024×48; без 4096-битных sector beats | 504 LUT4; всего 929 LUT1–4 (66 LUT1 + 175 LUT2 + 184 LUT3 + 504 LUT4) | 466 DFFCE + 20 DFFPE | **3 SPX9** | — | measured mapping (streaming refactor) |
| `besm6_tang_video_ui`, compact | видеоядро + клей keyboard/CDC/board, `COMPACT_PAGES=1` | 4 774 LUT1–4 | 2 705 DFF | **5 DPX9B** | — | measured mapping |
| `besm6_tang_video_ui`, full | то же, `COMPACT_PAGES=0` | 5 994 LUT1–4 | 3 034 DFF | **9 DPX9B** | — | measured mapping |
| `besm6_video_text`, compact | только видеоядро | 3 849 LUT1–4 | 760 DFF | **5 DPX9B** | — | measured mapping |
| `besm6_video_text`, full | только видеоядро | 5 312 LUT1–4* | 1 094 DFF | **11** (3 DPX9B + 8 SDPX9B) | — | measured mapping |

\* В текущей таблице `docs/video-text.md` после compact-рефактора стоит **5 236**
LUT; исходное измерение — 5 312. Оба числа — mapping, разница не влияет на
BSRAM-бюджет. Здесь для консервативности оставлено 5 312.

**Почему нельзя сложить.** `besm6_core_pipe_ooc` — только ядро, без SoC,
памяти, media, видео и SD. `besm6_tang_video_ui` — интеграционная обвязка
(видеоядро + клей keyboard/CDC/board), а `besm6_video_text` — только
видеоядро. Это альтернативные scope одного и того же дизайна: 4 774 + 3 849
или 5 994 + 5 312 не имеют смысла. SD store — отдельный media-блок, а не
часть video scope.

### 6.2. Бюджет BSRAM 60K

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
| 60B core-only pipeline P&R | 24 967 LUT4 / 4 484 FF / 0 BSRAM / **21,37 МГц** | **measured** | OOC, beta=0.8, экспериментальный CST, предупреждения hold; **не board** |
| 138C core-only pipeline P&R | 24 967 LUT4 / 4 484 FF / 0 BSRAM / **20,31 МГц** | **measured** | OOC, экспериментальный CST; **не board** |
| SD store mapping | 504 LUT4 / 466 DFF / **3 SPX9** | **measured** | mapping only; 929 LUT1–4 всего; до streaming-рефактора было 10 907 LUT4 / 12 720 DFF |
| video/UI integration mapping | 4 774–5 994 LUT; 5–9 DPX9B | **measured** | только mapping; альтернативный scope |
| text video core mapping | 3 849–5 312 LUT; 5–11 BSRAM | **measured** | только mapping; альтернативный scope |
| 60K BSRAM budget | 104/118 (compact) или 110/118 (full) | **estimate** (budget arithmetic) | сумма измеренных mapping-чисел, не fit |
| Full-SoC LUT/BSRAM/fmax | **не измерены** | **not measured** | full-Tang synth stalls; SoC-datapath synth ещё идёт, JSON не получен |
| Board fmax, bitstream, PLL lock, HDMI link, monitor, real keyboard, real SD | — | **not claimed** | нет платы/стенда |
| Native OS boot, multiprogramming | — | **not claimed** | по-прежнему blocked |
| 34 + 15 tests, Tang `run_checks` | **PASS** | **verified** | sim/elaboration, 2026-12-05 |

### 7. Границы

- Нет native MONSYS OS boot и multiprogramming; hosted-примеры —
  функциональный гейт.
- Нет физического ленточного контроллера; media — модель/SD-backend.
- Нет реальной SD-карты, электрики, hot-plug и board handover; SD loader RTL
  wrapper не подключён к Tang top.
- Нет fit/bitstream **полного дизайна** для A200T/Zynq/Tang 138K/Tang 60K;
  OSS pipeline-core OOC 20,31 МГц на 138C и крошечный bitstream — не sign-off
  платы. Full-SoC LUT/BSRAM/fmax **не измерены**: full-Tang synth stalls,
  SoC-datapath synth ещё идёт, JSON не получен.
- Video/UI и keyboard интегрированы в RTL и симуляции, но нет PLL/HDMI PHY,
  монитора, реальной клавиатуры и board-tested video.
- Нет ASIC timing.
- Hybrid Verilator — pre-screen, не cycle-accurate и не media signoff.

### 8. Следующий гейт

Merge уже сделан. Дальше — только измеримые шаги, без оценок вместо
результатов:

1. Дождаться завершения SoC-datapath synth (32K, `PIPE_CORE=1`,
   `PAGED_MMU=0`) и зафиксировать JSON: LUT/FF/BSRAM. Это всё ещё **не fit**.
2. P&R на **GW5AST-138C** (340 BSRAM, запас), затем на **GW5AT-60B**
   (118 BSRAM, тесная цель; compact video — по умолчанию для 60K).
3. Только после P&R — board bring-up: PLL/clock, reset/key polarity, UART, SD,
   video/HDMI. Board claims требуют железа.

До шага 2 любые «полный SoC влезает / fmax / bitstream» — **not claimed**.

## 1. Уровни доказательств

| Уровень | Значение |
|---|---|
| **verified** | точная симуляция / lockstep / формальное свойство безопасности |
| **measured** | вывод названного инструмента на названной цели (ECP5, Gowin OOC, Sky130, P&R) |
| **estimate** | арифметика или ожидание без результата инструмента |
| **not claimed** | нет результата EDA/платы/кремния; нельзя читать как успех |

Дополнительные метки, используемые в документах потоков:

- **measured** — получено точной командой на хосте разработки;
- **pack-only** — счётчик `nextpnr --pack-only`, а не размещённый/маршрутизированный fit;
- **upper bound** — число из другого набора функций, не цель fit;
- **projection** — арифметика из измеренных чисел;
- **not measured** — число не заявляется.

Правила:

- Generic ячейки Yosys, AND-вентили AIG и CMOS-proxy — это **не** LUT, µm² или
  fmax.
- Scope блочного mapping не аддитивны; один и тот же дизайн, измеренный в
  разных scope, нельзя суммировать.
- `skipped`, `TIMEOUT` и `UNSUPPORTED` никогда не PASS.
- Hosted PASS `.dub` — не native OS boot.

## 2. Регрессия: `.dub`, CPI, BEMSH, Dhrystone

### 2.1. Семантика PASS

PASS означает: RTL дошёл до STOP; финальные `K/H/A/Y/R/C-active` (`c_active`) и
все 32768 слов памяти совпадают с C#; для `tools/dub_regression.py`
декодированный вывод также должен совпасть точно. Это не поинструкционный
lockstep: C# и RTL выполняются независимо. `M1..M15` сообщаются и сопровождаются
предупреждением при несовпадении, но не являются обязательными полями PASS;
строка halt не печатает `c_active`, поэтому это поле в runner информативное.

### 2.2. Golden 13/13

Дата 2026-12-03, слитый main. 13 уникальных `.dub` в трёх группах; все
**PASS exact** (STOP; состояние/память/вывод совпадают с C#). Golden ядро,
32K по умолчанию.

| Пример | retired | cycles | CPI |
|---|---:|---:|---:|
| algol | 787 666 | 3 409 143 | 4.328 |
| assem | 880 206 | 3 737 457 | 4.246 |
| b/fibonacci | 7 887 113 | 33 639 812 | 4.265 |
| b/hello | 5 735 543 | 24 747 285 | 4.315 |
| bemsh | 1 043 000 | 4 560 559 | 4.373 |
| dhrystone-baseline-ftn | 6 998 824 | 28 765 512 | 4.110 |
| dhrystone-baseline | 5 623 553 | 23 128 638 | 4.113 |
| dhrystone-num1-ftn | 7 001 021 | 28 774 371 | 4.110 |
| dhrystone-num10-ftn | 7 018 051 | 28 843 429 | 4.110 |
| forex | 1 326 148 | 5 672 280 | 4.277 |
| fortran | 1 365 277 | 5 823 447 | 4.265 |
| ftn | 1 309 483 | 5 553 184 | 4.241 |
| pascal | 1 600 097 | 6 867 621 | 4.292 |
| **Итого** | **48 575 982** | **203 522 738** | **4.190** |

Агрегат совпадает с ранее записанным golden baseline (203 522 738 тактов,
CPI 4.190), что подтверждает отсутствие регрессии. Агрегат pipeline —
134 865 677 тактов, CPI 2.776.

Записаны два независимых полных прогона: снапшот `b8b964d` и снапшот
`97f8a70`, оба с `+EXPECT=3`, без `+DEBUGCONT`, **13/13 PASS**, 0
TIMEOUT/UNSUPPORTED/TOOL_ERROR; каждый прогон STOP, состояние и память
совпадают, декодированный вывод точен.

Pipeline 13/13 — смешанный снапшот: 10 примеров (девять не-Dhrystone и
`dhrystone-baseline-ftn`) до retimed FPU; последние три Dhrystone на
`c8d90fc`. Это объединение трёх прогонов, а не один `summary.json`:

- main: `%TEMP%\opencode\b6-all13-pipe-20261202\run-20261202-110758-11400` —
  **6 PASS** (algol, assem, b/fibonacci, b/hello, bemsh,
  dhrystone-baseline-ftn);
- small: `%TEMP%\opencode\b6-small-pipe-20261202b\run-20261202-123334-80592` —
  **5 PASS** (bemsh, forex, fortran, ftn, pascal; `bemsh` дублирует main);
- оставшиеся Dhrystone:
  `%TEMP%\opencode\b6-dhry-remaining-20261202\run-20261202-152153-25252` —
  **3 PASS**.

`6 + (5 − 1) + 3 = 13`. Полная таблица и доказательства ECP5/FPU — в
[`microarchitecture.md`](microarchitecture.md) §12–§13.

Полный набор на текущем дереве (2026-12-03, слитый main) — **359 ran, OK,
6 skipped, 0 failures/errors** (`unittest discover`, 417 s); быстрый CI PASS.
Исторические числа чистого checkout (345 ran / 337 OK / 8 skipped) — это
снапшот. На `90eb26f` более поздний аудит собрал **432 pytest ID / 431
тестовую функцию**; цифра «6 skipped» требует Icarus, Yosys, Verilator, моста
C# и внешнего дерева `reports/`, и не является результатом чистого checkout.

### 2.3. Runner `tools/dub_regression.py`

Runner находит `examples/**/*.dub`, прогоняет каждый через hosted-эталон C#
(`tools/CSharpBridge`) и harness RTL `besm6_machine_tb`, и сравнивает финальное
состояние, финальную память и декодированный вывод. Интерактивные игры в
`examples/games/*` по умолчанию исключены (`DEFAULT_EXCLUDES`): они читают ввод
и не завершаются, поэтому пакетный прогон их не берёт; `--only 2048` выбирает
игру явно (C#-эталон при этом ожидаемо отвергает интерактивный ввод).

Для каждого задания он создаёт свежий каталог ниже `--out-root`:

1. экспортировать load-time фикстуру C# и запустить эталон C# (собранный `.exe`,
   иначе `dotnet run --project`);
2. преобразовать фикстуру через `tools/export_rtl_fixture.py`; образы барабанов
   перезаписываются по абсолютным адресам банков (`+DRUM1` начинается с
   `@008000`, потому что `$readmemh` использует абсолютные индексы);
3. отобразить media в plusargs симулятора;
4. одна компиляция `besm6_machine_tb`, затем каждое задание с `+EXPECT=3`,
   `+BOOTK`, `+MAXC`, `+PRINT_DEFERRED=1`, `+CHAROUT`, `+DUMPMEM`; с
   `--hybrid-exe PATH` компиляция пропускается и запускается предсобранная
   hybrid-машина с теми же plusargs;
5. сравнить STOP/блокер/таймаут, `K/H/A/Y/R/C`, все 32K слов и декодированный
   вывод `*64`/`*71`.

Ключевые флаги:

| Флаг | По умолчанию | Назначение |
|---|---|---|
| `--out-root PATH` | — (обязателен, кроме `--list`) | корень каталога нового прогона |
| `--run-id NAME` | `run-<timestamp>-<pid>` | имя нового каталога прогона |
| `--pattern GLOB` | `examples/**/*.dub` | glob поиска заданий |
| `--only` / `--exclude FILTER` | — | включить/исключить; повторяемо; игры из `examples/games/*` исключены из пакетного набора |
| `--list` | off | перечислить задания и выйти |
| `--instr-limit N` | 20 000 000 | предел инструкций C# |
| `--maxc N` | 40 000 000 | предел тактов RTL (`+MAXC`) |
| `--csharp-repo PATH` | `../besm6.net` | каталог с `tapes/` |
| `--csharp-mode` | `auto` | `auto`, `exe`, `dotnet` |
| `--csharp-exe PATH` | — | явный исполняемый файл CSharpBridge |
| `--csharp-timeout S` | 1800 | таймаут хоста на прогон C# |
| `--export-timeout S` | 300 | таймаут `export_rtl_fixture.py` |
| `--sim-timeout S` | 7200 | таймаут хоста на прогон `vvp` |
| `--compile-timeout S` | 900 | таймаут одной компиляции Icarus |
| `--iverilog-bin DIR` | — | каталог с `iverilog.exe`/`vvp.exe` |
| `--hybrid-exe PATH` | — | предсобранный hybrid-исполняемый файл Verilator |
| `--pipe-core` | off | компилировать с `-DBESM6_PIPE_CORE` |
| `--define NAME` | - | дополнительный define Verilog; повторяемо |
| `--max-report N` | 10 | максимум строк различий на сравнение |
| `--jobs N` | 1 | ограниченные параллельные задания (начинать с 2; A/B 4) |
| `--cache-dir PATH` | `%TEMP%\opencode\besm6-dub-cache` | кэш эталона C# |
| `--no-cache` | off | отключить кэш эталона C# |
| `--no-build-csharp` | off | пропустить сборку моста один раз за прогон |
| `--csharp-build-timeout S` | 300 | таймаут сборки моста |
| `--trace-on-fail` | off | ограниченный повтор с трассировкой для не-PASS задания |
| `--trace-window N` | 20000 | retired-инструкции, покрываемые трассировкой |
| `--trace-max-lines N` | 4000 | бюджет строк трассировки (реализован как шаг) |

`--pipe-core`/`--define` — опции сборки Icarus; с `--hybrid-exe` они
игнорируются с предупреждением (пересоберите hybrid exe).

**Настройка быстрого пути.** Перед запуском любого worker runner один раз
собирает мост C# (`dotnet build -c Release`) и, на пути Icarus, один раз
компилирует `besm6_machine_tb`. Затем `--jobs N` запускает до N независимых
заданий, каждое в своём каталоге. Hybrid-исполняемый файл собирается один раз
через `verilator/hybrid/build_hybrid_machine.ps1`; его отпечаток покрывает RTL,
includes, список файлов, define, параметры, исходники media на C++ и версии
инструментов, поэтому worktree с изменёнными входами не может переиспользовать
устаревший exe.

Результат эталона C# адресуется по содержимому в `--cache-dir`: ключ — байты
`.dub`, образы лент, идентичность исходников/исполняемого файла эталона, предел
инструкций и `BESM6_EXECUTION_MODEL`/`BESM6_MONBOOT_ONLY`. Попадание
восстанавливает точный каталог `csharp-fixture` и оставляет экспорт,
планирование media и сравнения без изменений. Диагностика по умолчанию дешёвая:
нет VCD/FST, нет поинструкционной трассировки и нет периодического дампа
памяти; требуемое доказательство — строка финального состояния, один финальный
образ на 32768 слов и декодированный вывод. `--trace-on-fail` включает один
ограниченный повтор, привязанный к retired-счётчику сбоя. О четырёх циклах и
правиле media-signoff см. [`simulation-loops.md`](simulation-loops.md).

Статусы:

| Статус | Значение |
|---|---|
| `PASS` | RTL дошёл до STOP и K/H/A/Y/R/C, каждое слово финальной памяти и декодированный вывод совпадают с C# |
| `BLOCKED` | trap, зависший блокер или STOP с проваленным обязательным сравнением |
| `UNSUPPORTED` | неподдерживаемый opcode RTL или монтирование фикстуры, которое не может представить модель памяти симуляции |
| `TIMEOUT` | RTL достиг `+MAXC` или эталон C# достиг своего предела инструкций |
| `TOOL_ERROR` | сбой сборки/экспорта/парсинга/вызова, включая отсутствующий входной образ |

Отображение media: `Disk` unit 24 → `+DISK` с `+TAPE_ID`/`+DISK_RW`; другие
дисковые unit → `+VOLUME1/2` с `_ID`, `_RW`, `_PRESENT`; runtime-ленты,
запрошенные заданием, но отсутствующие в load-time фикстуре (`bemsh.739`,
`b.7`, `librar.12/37`) → следующий свободный `+VOLUME<n>` с реальным id тома
`TapeImage`; отсутствующий образ или исчерпанные слоты — явная ошибка, никогда
не фиктивное монтирование. `Drum` unit 0/1/14/16/17 → `+DRUM0/1/14/16/17`;
hex барабана перезаписывается по абсолютным адресам банков (`unit * 32768`),
образы диска/тома остаются относительными и размещаются
`besm6_media_mem_sim`.

Известные ограничения:

- Предзагружать можно только unit барабанов 0/1/14/16/17; другие начальные
  барабаны — `UNSUPPORTED`.
- В свободные слоты каталога помещается не более двух дисковых томов, кроме
  unit 24.
- `besm6_machine_tb` не может предзагрузить ненулевые начальные `A/Y/R/C/M`;
  такая фикстура — `UNSUPPORTED`.
- C# и RTL выполняются независимо; поинструкционного lockstep нет. `--maxc`
  ограничивает такты RTL, `--instr-limit` — инструкции C#.
- Равенство вывода точно после `tools/gost_decode.py`; известные дефекты
  буфера печати могут сделать в остальном корректные задания `BLOCKED` по
  выводу.
- Долгие задания ограничены CPU; используйте свежий корень вывода и достаточные
  `--sim-timeout`/`--csharp-timeout`.

### 2.4. Dhrystone

**NUMBER=1.** Полный STOP подтверждён **без `+DEBUGCONT`**: реальные watchpoint
`*67`/E67 перенаправляют на `K=0o11530`, как в C#. Чистый прогон на `6797889`:
**28 631 843 такта**, **7 001 021 retired**, `K=0o430`, `H=0`, `A=0`, `R=06`,
`C=0o1742`; финальная память **32768 слов, 0 различий**; строка
`ALL 18 CONTROL VALUES MATCH THE DHRYSTONE 2.1 SPEC`. C# завершился за 7 001 020
инструкций; разница в один retired — учёт STOP.

**NUMBER=10.** Повтор 2026-12-01 на дереве с динамическими E57/E71: STOP,
7 018 051 retired, 28 843 429 тактов, `K=0o430/H=0`, `A=Y=0`, `R=06`,
`C=0o1742`, `c_active=0`; `M0..M15` совпадают; **0 различий** во всех 32768
словах памяти; **40 636/40 636** символов вывода совпадают с C#. Эталон C#:
7 018 050 инструкций. SHA-256 финальной памяти:
`25f5a9683378fb0b20096ad37a72d4190ef46d14944347fe1d74287f0a9c3f45`.
Вывод GOST содержит `ALL 18 CONTROL VALUES MATCH THE DHRYSTONE 2.1 SPEC`;
известные перекрытия строк буфера печати остаются.

Исторические повторы (не текущий статус): ранний повтор без `+DEBUGCONT` дал
те же retired/состояние, но 28 700 432 такта (другая ревизия, не используется
для DMIPS); после двухшагового исправления XTS, но до более поздних изменений
FPU/reset/media — 7 018 051 retired, 28 843 462 такта, состояние совпадает,
0/32768, строка pass, но `c_active` не записан; после E64 и разделения physIo —
7 018 051 retired, 28 843 967 тактов, состояние/`c_active`/M0..M15 и память
совпадают, но вывод 40 650 против 40 636 (первое различие в заголовке на
позиции 148), не точно; с `+PRINT_DEFERRED=1` — 7 018 051 retired, 28 843 429
тактов, состояние/память совпадают, вывод **40 636 символов** включая строку
pass (финальный flush после STOP не считается). Более поздние пределы
тактов math/print и изменения default/reset дали тот же результат.

**DMIPS.** Метод: два прогона на одном RTL/модели/настройках;
`cycles/pass = (cycles10 − cycles1) / 9`.

| Задание | Такты RTL | RTL retired | Инструкции C# | Режим |
|---|---:|---:|---:|---|
| `NUMBER=1` | 28 631 843 | 7 001 021 | 7 001 020 | чистый, без `+DEBUGCONT` (HEAD `6797889`) |
| `NUMBER=10` | 28 843 429 | 7 018 051 | 7 018 050 | без `+DEBUGCONT`, отложенная печать; более поздний RTL |

Числа из разных ревизий/режимов печати, поэтому их нельзя вычитать. Старая
оценка `7 621 cycles/pass` невоспроизводима и не должна использоваться. Guest
DMIPS **не заявляется**: нет сопоставимой пары cycles-per-pass и нет измеренной
тактовой; гипотетическая частота — не fmax. Скорость Icarus — это скорость
симулятора, а не скорость guest-машины.

### 2.5. BEMSH

После динамического каталога томов E57 `besm6_media` отслеживает владельца для
каждого unit 24..39, сканирует три внешних слота каталога по точному `tape_id`
и привязывает выбранный слот к адресу E70. Отсутствующий том или запись в том
только для чтения даёт явный trap; копия physIo остаётся отдельной и записываемой.
Каталог задаётся через `+VOLUME0..2` и `+VOLUME<n>_ID/_RW/_PRESENT`.

BEMSH с реальным `tapes/bemsh.739` (id тома `0x929CF08636D9`) на hosted-стенде
машины:

- STOP, `trap=0`, `unsupported=0`;
- 1 043 000 retired, 4 560 561 такт до STOP (C#: 1 042 999 инструкций;
  разница в один retired — учёт STOP);
- `K=0o430/H=0`, `A=0x09817BEA0000`, `Y=0`, `R=06`, `C=0o1000`, `c_active=0`;
- `M0..M15` совпадают с C#;
- **0 различий во всех 32768 словах** финальной памяти;
- декодированный вывод совпадает **посимвольно: 2138/2138**.

Тот же прогон BEMSH через `tools/dub_regression.py` после отображения
runtime-лент: **PASS**, 1 043 000 retired, STOP, состояние/память/вывод точно.
До исправления runner он не передавал `bemsh.739` в каталог E57 и ловил trap на
`EA=0o2050`. Этот путь также реализовал E57 `EA=0` (floor) и
регистро-относительный вывод терминала E71 (`start/end = offset + M[reg]`), оба
покрыты направленными тестами media.

### 2.6. Холодная загрузка MONSYS с реальным заданием

`tools/monsys_retire_compare.py --job <file>`: для `examples/assem.dub` C#
загружает скрипт задания в барабан 1; RTL получает тот же абсолютный образ
барабана (`@008000`) и тот же диск MONSYS. Полный прогон:

- `Matching STOP before limit: 880206 retire boundaries`;
- `RETIRE_OK instructions=880206`;
- `MEMORY_OK words=32768`;
- `OUTPUT_OK chars=1302` (включая `HELLO, WORLD!`).

Это подтверждает **hosted** путь задания холодной загрузки MONSYS: загрузка
job-card, `*ASSEM`/`*EXECUTE`, выполнение и STOP. Это не native MONSYS OS boot:
top по-прежнему использует hosted-профиль и все биты service-present, обход
MMU, а нативные обработчики dispatch/IRQ/guest не проверены. Режим задания
также отображает дополнительную media C# в слоты каталога E57. Для `b-hello`
(`Disk 31` = B, `Drum 1`) первые **200 000** границ retire совпадают и
`MEMORY_OK words=32768`; требуется передать каталог томов через
`besm6_soc_monsys_top`/`tb_besm6_soc_monsys`, иначе E57 ASSIGN тома B ловит
trap. Подробности в [`monsys.md`](monsys.md).

### 2.7. B-примеры и исторические пределы

`b-hello` и `b-fibonacci` больше не падают на E57 ASSIGN. Ограниченные прогоны
с `+MAXC=15000000` завершились **TIMEOUT без trap/unsupported**:

| Пример | RTL 15M | STOP C# |
|---|---|---|
| b-hello | timeout, 3 479 866 retired, `K=0o77313/H=1`, `A=0x10` | STOP на 5 735 542 инструкциях, `K=0o430`, 2386 символов, `HELLO, B!` |
| b-fibonacci | timeout, 3 550 110 retired, `K=0o76635/H=1`, `A=1` | STOP на 7 887 112 инструкциях, `K=0o430`, 2550 символов, `55` |

Это был не PASS: RTL не дошёл до STOP, полного сравнения нет. Позже оба вошли в
13/13 с большими пределами. Учтите: вывод `*64` — GOST-подобный, `*71` —
KOI7/ASCII с LF; `gost_decode.py` нацелен на `*64`, `koi7_decode.py` — на
E71/unit 54 (`write (54, ...)`, игры `examples/games`).

### 2.8. Историческая таблица на `75864fb` (не текущая)

| Пример | Статус | Первый блокер / примечание |
|---|---|---|
| algol, assem, fortran, ftn | PASS на `75864fb` | — |
| dhrystone-num1-ftn, dhrystone-num10-ftn | PASS на `75864fb` | — |
| dhrystone-baseline-ftn | совпадает с C# на `75864fb` | сам C# имеет `MISMATCHES: 10` для NUMBER=0 — не spec PASS |
| b-hello, b-fibonacci | TIMEOUT на 15M тактов | старый блокер E57 ASSIGN закрыт; C# доходит до STOP на 5.7M/7.9M инструкций; поднимите предел RTL |
| bemsh | PASS (hosted) | STOP; регистры/M/память/вывод совпадают с C# |
| pascal, dhrystone-baseline | unsupported | E70 disk seek не реализован в той версии |
| forex | unsupported | E57 `EA=5` не реализован в той версии |

Все 13 заданий запускались с `+EXPECT=3`, явными пределами тактов и без
`+DEBUGCONT`. Чистый worktree прогнал 130 тестов OK, 3 skipped (нет локальных
reports/fixtures). Позже были добавлены hosted E70 seek no-op и E57 `EA=3/5`
с направленными тестами; перечисленные задания нужно перезапустить, прежде чем
называть блокеры закрытыми.

## 3. Верификация CDC (Tang video/UI)

Область: переходы тактовых доменов и логика сброса из интеграции Tang video/UI
(слияние `9b134bd`, база `2760650`).

| Файл | Роль |
|---|---|
| `sv/rtl/common/besm6_cdc_char_fifo.sv` | очередь на 16 символов в исходном такте плюс двухфазный handshake toggle/ack с bundled-data |
| `sv/rtl/common/besm6_cdc_bundle.sv` | широкий bundled-data CDC статуса/страницы/debug с handshake toggle |
| `sv/rtl/video/besm6_tang_video_ui.sv` | единственное место встречи доменов SoC и пикселей; владеет обоими экземплярами CDC и синхронизатором пиксельного сброса |
| `sv/rtl/input/besm6_tang_input.sv` | объединитель клавиатуры/страницы/терминала, целиком в домене SoC |
| `sv/rtl/input/besm6_input_frontend.sv` | фронтенд `ENABLE_INPUT`; создаёт экземпляры блоков клавиатуры/PS-2/UART и объединитель домена SoC |
| `sv/rtl/platform/besm6_tang_clock.sv` | обёртка тактовой Dock 50 MHz (stub деления на 2 по умолчанию) |

Тестовые артефакты: `sv/tb/tb_besm6_cdc_stress.sv` (рандомизированный stress
на двух тактовых, сбросы, assertions) и `tests/test_besm6_cdc.py` (проверки
политики исходников, runner Icarus, опциональный lint Verilator).

### 3.1. Политика в реализации

**Поток символов (`besm6_cdc_char_fifo`):** синхронная очередь целиком живёт в
исходном тактовом домене (SoC) — это упакованный сдвиговый регистр, а не
двухтактовое ОЗУ. В полёте одно слово: источник защёлкивает голову в
`send_data_q` и переключает `send_toggle_q`; приёмник синхронизирует toggle через
`send_meta_q`/`send_sync_q`, захватывает данные, когда синхронизированный toggle
отличается от `dst_seen_q`, а `dst_ready` высок, выдаёт `dst_valid` на один
пиксельный такт и переключает `ack_toggle_q`; источник синхронизирует ack,
снимает голову и очищает `send_busy_q`. Шина слова удерживается от send toggle
до ack, поэтому источниками метастабильности являются только два бита toggle.

**Bundle статуса/debug (`besm6_cdc_bundle`):** источник регистрирует весь
широкий bundle в `src_hold_q` и переключает `src_toggle_q` по `src_send`;
приёмник синхронизирует toggle и захватывает, когда он отличается от
`dst_seen_q`. Bundle в интеграции — 680 бит (`545`-битный `besm6_video_dbg_t`
плюс счётчики, страница и флаги). Вызывающий обязан ограничивать частоту
отправок так, чтобы период toggle охватывал несколько тактов приёмника; клей
Tang отправляет не чаще раза на 4096 тактов SoC или сразу при смене страницы.

**Связь сбросов:** `clk`/`rst` — домен SoC; `vid_clk_i`/`vid_rst_i` — домен
пикселей. Внутри `besm6_tang_video_ui` `vid_rst_async = vid_rst_i | rst`,
поэтому срабатывание сброса SoC срабатывает и сброс пикселей; снятие
синхронизируется с пиксельной тактовой через `vid_rst_sync_q` и растягивается
`vid_por_q`. Board top управляет `vid_rst_i` тем же сбросом платы.
Известная опасность — **односторонний сброс** (срабатывание только одного
домена); он **не заявлен** как безопасный, поэтому оба домена должны
сбрасываться вместе.

### 3.2. Lint Verilator

Verilator 5.055 `--lint-only -Wall -Wno-fatal` на `besm6_cdc_char_fifo`,
`besm6_cdc_bundle` и `besm6_tang_video_ui` выдал только безобидные
предупреждения:

| Место | Предупреждение | Оценка |
|---|---|---|
| `besm6_cdc_char_fifo.sv:58` | `UNUSEDSIGNAL`: `push_idx[4]` | безобидный артефакт ширины; только младшие биты `ADDR_W` индексируют регистр на 16 записей |
| `besm6_tang_input.sv:142` | `CMPCONST`: константа `uart_special <= 3'd7` | безобидно; `uart_special` — 3 бита, задуманная проверка — `>= 5` |
| `besm6_tang_clock.sv:41` | `UNUSEDSIGNAL`: `rst_i` | безобидно в stub деления на 2, который свободно идёт через сброс |
| `besm6_tang_clock.sv:84` | `PROCASSINIT`: инициализирован `div2_q` | намеренная детерминированная симуляция / включение FF |
| `besm6_tang_video_ui.sv:230` | `SYNCASYNCNET`: `vid_rst` async и sync | структурно, безобидно: срабатывание async, снятие синхронизировано; смешанный reset-стиль |
| `besm6_tang_video_ui.sv:173` | `UNUSEDSIGNAL`: `uart_raw[7:1]` | безобидно; только бит 0 используется keep-alive XOR |
| `besm6_uart_key.sv:86` | `UNUSEDSIGNAL`: `u_rx_busy` | безобидный остаток наблюдаемости |
| `besm6_uart_key.sv:98-106` | `PINCONNECTEMPTY` на UART TX/status | безобидно; использование только на приём |
| `besm6_ui_keys.sv:48-49` | `WIDTHTRUNC`/`WIDTHEXPAND` на `DEBOUNCE_LIMIT` | безобидная арифметика параметров |
| `besm6_ps2_rx.sv:66` | `WIDTHTRUNC` на `FILT_LIMIT` | безобидная арифметика параметров |
| `besm6_uart_key.sv:74` | `WIDTHTRUNC` на `BAUD_DIV` | безобидно; `DIV_INT` вычисляется на этапе компиляции и помещается в `DIV_W` |

Ни одно предупреждение не указывает на функциональный дефект CDC/сброса в
нормальной работе; единственное предупреждение о CDC-примитиве — безвредный бит
`push_idx[4]`. `-Wno-fatal` использовался только чтобы собрать полный список;
`%Error` никогда не возникал. Icarus печатает ограничение чувствительности
constant-select для упакованного сдвигового регистра — это ограничение Icarus, а
не ошибка RTL; симуляция проверяет точный порядок.

### 3.3. Рандомизированная stress-симуляция

Тактовые: 33 MHz SoC (30.303 ns) и 25 MHz pixel (40 ns) — нецелое отношение
1.32, случайная начальная фаза; более поздняя фаза использует более медленную
**нерегулярную** пиксельную тактовую (~7.7 MHz с дрожанием полупериода ±2 ns) и
сбрасывает оба домена перед переключением; финальная направленная фаза
использует 5 MHz, чтобы выровнять toggle одного исходного такта между фронтами
приёмника.

Проверки: порядок/потери/дублирование; нет записи при заполнении; нет чтения
при пустоте; toggle только при стабильных данных; ack только после захвата;
целостность счётчика; самосогласованность bundle/без смешанного «рваного»
состояния; сбросы (совместный, сначала SoC, сначала пиксели, один домен в
простое).

Наблюдалось:

```text
CDC_STRESS char random: accepted=600 received=600
CDC_STRESS char full/backpressure: 16 accepted, 8 dropped cleanly
CDC_STRESS both-domain reset mid-stream: recovered, 70 chars
CDC_STRESS asymmetric release src-first: OK
CDC_STRESS asymmetric release pixel-first: OK
CDC_STRESS bundle moving status: 200 complete bundles, 0 torn
CDC_STRESS slow/irregular pixel clock: accepted=200 received=200
CDC_DST_ONLY_RESET_QUEUE_CORRUPTION count=31 busy=1 idle=0
CDC_SRC_ONLY_RESET_QUEUE_CORRUPTION count=31 busy=1 idle=0
CDC_BUNDLE_B2B_PULSE_LOST (page-change/tick collision pattern)
CDC_BUNDLE_B2B recovery: single bundle intact
TB_BESM6_CDC_STRESS PASS
```

Выводы:

1. **Односторонний сброс повреждает очередь символов (вне контракта).** Сброс
   только одного домена в простое после нечётного числа передач очищает
   чётность toggle/seen этой стороны; при снятии источник видит ложный ack и
   `wr_count_q` уходит из 0 в 31; сброс только SoC даёт тот же underflow. Это
   **недостижимо в интеграции Tang**, потому что `vid_rst_async` включает
   `rst` SoC, а плата управляет обоими от одного сброса. Это
   документированное ограничение примитива, а не ошибка интеграции; тест
   печатает маркер, а совместный сброс восстанавливает нормальную работу.
2. **Коллизия смены страницы/тика bundle статуса может потерять одно
   обновление.** `bundle_send = bundle_tick | page_changed` мог быть высоким два
   последовательных такта SoC, порождая однотактовый импульс toggle, который
   более медленный приёмник пропускает. Stress-тест воспроизводит это
   детерминированно на 5 MHz (`CDC_BUNDLE_B2B_PULSE_LOST`) и затем показывает,
   что обычно разнесённая отправка приходит целой. Это потерянное обновление, а
   не рваный bundle или сбой метастабильности; оно самовосстанавливается в
   пределах 4096 тактов SoC (~124 µs на 33 MHz). **Исправление в вызывающем
   коде:** `besm6_tang_video_ui.sv` стробирует `bundle_send` выдержкой в 8
   тактов SoC (`bundle_gap_q`); модуль bundle не изменён и по-прежнему
   документирует контракт «toggle стабилен несколько тактов приёмника».
   `tests/test_besm6_cdc.py::test_integration_reset_and_rate_limit`
   подтверждает стробирование; stress TB по-прежнему демонстрирует отказ
   сырого модуля.
3. **Разрыва не наблюдалось:** на 200 движущихся bundle каждый принятый bundle
   был полным и действительно был отправлен; шина данных регистрируется один раз
   и удерживается до следующей отправки.

Доказано в симуляции: по контракту совместного сброса символьный FIFO сохраняет
порядок без потерь/дублирования для рандомизированных пачек, backpressure и
медленной тактовой; записи при заполнении игнорируются без изменения очереди;
FIFO никогда не сообщает слово при пустоте в проверенных сценариях; источник
стартует только из простоя с поставленным в очередь словом и удерживает его до
ack; приёмник делает ack только при захвате; срабатывание совместного сброса и
асимметричное снятие восстанавливаются; при документированном интервале
приёмник bundle принимает только полные самосогласованные bundle по порядку.

Не доказано: нет формального CDC-доказательства, нет инъекции
метастабильности/MTBF, нет доказательства снятия async reset, нет
синтеза/P&R/STA, нет заявления о плате. Отношение 33/25 MHz и медленная
тактовая — модели симуляции, а не измеренные тактовые платы. Icarus не является
инструментом CDC sign-off; lint Verilator только структурный.

## 4. Поток и harness P&R

Статус: harness готов; smoke на крошечном дизайне измерен на обоих устройствах
Tang; P&R полного SoC не запускался (в дереве нет JSON полного SoC).

| Файл | Назначение |
|---|---|
| `fpga/tang60k/run_pnr.ps1` | harness smoke/full P&R для GW5AT-60B |
| `fpga/tang138k/run_pnr.ps1` | harness smoke/full P&R для GW5AST-138C |
| `fpga/common/pnr_smoke_counter.sv` | крошечный счётчик с портами, соответствующими реальным CST Dock |
| `tools/pnr_report.py` | nextpnr JSON+лог → Markdown-сводка |
| `tests/test_pnr_harness.py` | тесты существования/флагов/парсера; без тяжёлого P&R |

Точные строки инструментов/устройств:

| Пункт | Tang 60K | Tang 138K |
|---|---|---|
| `nextpnr-himbaechel --device` | `GW5AT-LV60PG484AC1/I0` | `GW5AST-LV138PG484AC1/I0` |
| OSS chipdb | `chipdb-GW5AT-60B.bin` | `chipdb-GW5AST-138C.bin` |
| `gowin_pack -d` | `GW5AT-60B` | `GW5AST-138C` |
| реальный CST | `fpga/tang60k/tang60k_dock.cst` | `fpga/tang138k/tang138k_dock.cst` |
| SDC | `fpga/tang60k/tang60k.sdc` | `fpga/tang138k/tang138k.sdc` |
| top полного SoC | `besm6_tang60k_top` | `besm6_tang138k_top` |

**Не** передавайте `--vopt family=GW5A` этой сборке nextpnr: измерено, что она
записывает `packer.chipdb=GW5A` в routed JSON, и затем `gowin_pack` отвергает
netlist («generated for chip GW5A, but chip … is specified»). Если опустить
`--vopt family`, nextpnr выводит точную строку устройства. `gowin_pack` печатает
предупреждения Python о Numpy/Msgspec/fastcrc; это предупреждения
производительности, а не сбои упаковки.

Smoke-режим синтезирует `fpga/common/pnr_smoke_counter.sv`, затем упаковывает/
размещает/маршрутизирует и запускает `gowin_pack`. Он проверяет парсер CST и
chipdb, но это **не** fit БЭСМ-6 и не тест платы.

**Измерено 2026-12-05** (OSS CAD Suite, nextpnr-0.11.1-134-ge8cf7979, beta 0.8,
seed 1, `-Freq 50`):

| Устройство | LUT4 | DFF | BSRAM | ALU | IOB | BUFG | PLL | fmax | WNS | предупреждения/ошибки | bitstream |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 60K | 8 / 59 904 | 24 / 59 904 | 0 / 118 | 26 / 44 928 | 18 / 285 | 1 / 16 | 0 / 3 | 402.58 MHz | +17.52 ns | 0 / 0 | 17 307 358 B |
| 138K | 9 / 138 240 | 24 / 138 240 | 0 / 340 | 24 / 103 680 | 18 / 297 | 1 / 1 | n/a | 396.04 MHz | +17.47 ns | 0 / 0 | 34 690 078 B |

Full-режим **не делает синтеза**; ему нужен JSON от `synth_gowin` для board
top. Команда-производитель (в этой ветке не запускалась):

```powershell
# 60K
yosys -p "plugin -i slang; read_slang -I sv/rtl --top besm6_tang60k_top -f fpga/tang60k/besm6_tang60k.f; synth_gowin -family gw5a -top besm6_tang60k_top -json fpga/tang60k/logs/besm6_tang60k.json"
# 138K
yosys -p "plugin -i slang; read_slang -I sv/rtl --top besm6_tang138k_top -f fpga/tang138k/besm6_tang138k.f; synth_gowin -family gw5a -top besm6_tang138k_top -json fpga/tang138k/logs/besm6_tang138k.json"
```

Затем `run_pnr.ps1 -Mode Full -Json <json> -Beta 0.5,0.8,1.0 -Seed 1 -Threads 8`.
Выводы под `fpga/tang{60k,138k}/logs/pnr-<mode>-<timestamp>/` (в gitignore):
routed JSON, report JSON, лог P&R, bitstream, `summary.md`, лог smoke synth.

`tools/pnr_report.py` выдаёт LUT4/DFF/BSRAM/ALU/IOB/DSP/BUFG/PLL как
`used/available (percent)`, fmax/target худшей тактовой,
`WNS = 1000/target − 1000/fmax` в ns, счётчики предупреждений/ошибок и
seed/beta/устройство. Правила чтения:

- **`n/a`** означает, что счётчик отсутствует в этом отчёте/устройстве или лог
  не передан; это не означает ноль.
- При нескольких тактовых таблица показывает худший WNS; проверьте каждую
  тактовую в JSON, прежде чем заявлять closure.
- `--timing-allow-fail` заставляет nextpnr завершиться с кодом 0, даже когда
  тайминг не выполнен. **Код выхода 0 — не timing closure**; результат —
  отрицательный WNS.
- Предупреждения/ошибки — счётчики строк лога, а не замена чтению лога;
  нарушения hold/min могут быть информационными строками и отмечаются в
  подвале.

Оговорки: размещение heap по умолчанию может падать при высокой занятости LUT
(OOC pipeline-core 60K использовал 24 967 LUT4 = 41.7 % и потребовал
`--placer-heap-beta 0.8`); тайминг OOC 60K — 21.37 MHz при 175 нарушениях
hold/min, ниже 25/33 MHz; OOC 138C — 20.31 MHz с предупреждениями hold/
тайминга. Нарушения hold реальны в экспериментах OOC, а в JSON nextpnr нет
сводки hold — читайте лог. Локации CST реальны, но экспериментальны для этого
OSS потока; ревизия UART RX, полярность клавиш, подтяжки SD CD/WP и bank VCCIO
всё ещё требуют проверки. `-Freq` по умолчанию — 25 MHz, потому что stub делит
V22 на 2; для пути PLL 33 MHz измените SDC и `-Freq`. Ёмкость полного SoC не
доказана; 60K — только 32K с тесной BSRAM. Нет вендорной EDA/DDR3/HDMI/теста
платы. Запускайте один P&R полного SoC за раз.

Запись валидации (2026-12-05, worktree `feat/pnr-harness`): smoke 60K и 138K
оба завершаются с кодом 0 с bitstream и summary; `pytest tests/test_pnr_harness.py -q`
→ **7 passed**; full-режим без JSON завершается с кодом 127 и печатает команду
производителя (оба board-скрипта). Не заявлено: любой fit/fmax/bitstream
полного SoC, тест платы или timing closure.

## 5. Verilator и hybrid

| Путь | Статус | Скорость `assem` | Назначение |
|---|---|---:|---|
| `verilator/` core harness (`besm6_core_pipe`, O1) | работает | ~0.38 s (47.7×) | CPU/FPU/CPI |
| Full-RTL иерархический (`/*verilator hier_block*/`, O0) | работает | **332.8 s** против Icarus 243.1 s | эквивалентность full-RTL |
| Hybrid C++ media (DPI) | работает | **24.4 s** против Icarus 220.3 s (~9.0×) | быстрый pre-screen |

Full-RTL иерархический **не быстрее Icarus**: доминирует функция media O0. Это
путь эквивалентности, а не ускорение регрессии. Для скорости используйте
hybrid; для media sign-off — Icarus с RTL `besm6_media`.

Full-RTL иерархический: `besm6_machine_tb` собирается под Verilator на Windows;
`besm6_media` остаётся RTL (ничего не blackbox). Изменения, которые это
заставили работать: `besm6_machine.sv` явно управляет входами hosted-сервисов
по умолчанию (`profile_hosted_i=1`, `profile_we_i=0`,
`profile_hosted_rst_i=1`, `service_present_i={80{1'b1}}`,
`service_present_we_i=0`, `service_present_rst_i={80{1'b1}}`,
`xc_supervisor_i=0`, `xc_privileged_i=0`, `supervisor_ret_i=0`; неиспользуемый
MMIO `*77` `mmio_ready_i=1`, `mmio_rdata_i=0`, `mmio_error_i=1`);
`besm6_xc_wrapper.sv` управляет `media_probe_unit_i=6'd24`; в
`besm6_media.sv` есть `/*verilator hier_block*/`; `besm6_machine_tb.sv` скрывает
внутренние пробы media за `ifndef BESM6_TB_NO_MEDIA_PROBES`. Icarus применял
порты по умолчанию; Verilator привязывает неподключённые входы к 0, выбирая
нативный dispatch и теряя hosted `*64/*71`.

Флаги сборки: `--cc --exe --main --timing --hierarchical -O0`,
`-DBESM6_SIM_PRELOAD -DBESM6_TB_NO_MEDIA_PROBES`,
`-CFLAGS -D_GLIBCXX_USE_CXX11_ABI=0`; модель media `-O0 -j1`, top `-O0 -j4`,
линковка `-Wl,--stack,1073741824`.

| Стадия | Wall | Пиковый RSS |
|---|---:|---:|
| Генерация Verilator | 14.4 s | 0.9 GB |
| Компиляция media C++ (`-O0`, j1) | 383.9 s | **14.2 GB** |
| Сборка/линковка top (`-O0`, j4) | 46.9 s | 1.9 GB |
| Итого | ~7.5 min | 14.2 GB |

Сгенерированный C++: **142.16 MB / 122 файла**; крупнейшая TU **129.73 MB**
(`Vbesm6_media_..._0.cpp`), одна неразделяемая функция.

| Фикстура | Verilator | Icarus | Сравнение |
|---|---|---|---|
| `smoke.mem` | PASS, cycles=12 | PASS, cycles=13 | состояние точно; артефакт TB в один тик |
| `hello.mem` | PASS, символов `2d 42 fe`, cycles=43 | PASS, cycles=44 | символы/состояние точно; −1 артефакт |
| `assem.dub` | PASS | PASS против C# | retired=880206, K=1002 H=0 A=09817bea0000 Y=0 R=06 C=1000 M14=0; 1302/1302 вывода SHA равны; 32768/32768 памяти равны; такты 3 737 456 против 3 737 457 |

`assem`: Verilator **332.8 s** (3 737 456 тактов) против Icarus **243.1 s**
(~0.73×). Доминирует гигантская функция media O0.

История блокеров (flattened сборка): одна корневая TU **287.6 MB** (media ~97 %);
`--output-split*` не смог разделить одну сгенерированную функцию. `-O1 -fgate`
снова слил машину в корневую TU **301 686 876 bytes** (5.13 GB аллокации
Verilator) и не собрался. Затем `hello` дал `chars n=0`, `cycles=11` при точном
состоянии/памяти; причина — неподключённые входы по умолчанию, а не ошибка RTL.
Экспериментальные правки start-hold/reset были откачены; явные соединения —
правильное направление.

Оговорки: full RTL, не hybrid; media — это `besm6_media.sv`, не media sign-off;
пробы media TB отсутствуют; разница в один такт — планирование Icarus/TB;
сборочная обвязка только для Windows (`makewrap.c`), RTL портируем; media `-O1`
(~211 MB) не пробовали (вероятно, за пределами памяти хоста); нет
fmax/синтеза.

Hybrid вариант **D** (pipeline core + O2 через DPI) дал точное состояние,
32768/32768 памяти и совпадающий SHA вывода на `assem`; **24.4 s против 220.3 s**
с Icarus (~9.0×); все **13/13** hosted `.dub` точно через `--hybrid-exe`, всего
**1284.5 s против 11 717.2 s** (~9.1×). Сборка ~54–73 s при пике ~2.0–2.1 GB;
exe 3.97 MB. Golden вариант A остаётся ~99 s на `assem`. Ранее `smoke` и `hello`
тоже проходили (с известным артефактом TB в один тик). Ограничения: не
full-RTL media sign-off; DPI shim не cycle-accurate, поэтому не сравнивайте
такты/задержку сервиса; hybrid — быстрый pre-screen, а не замена Icarus.
Подробности в [`verification.md`](verification.md) §5.2.

Числа выше исторические (до слияния изменений math/print/media/video).
Согласованное переизмерение, отпечатанный кэш сборки и ограниченная регрессия
`--jobs` описаны в `verilator/hybrid/README.md`; четыре цикла симуляции и
правило media-signoff — в [`simulation-loops.md`](simulation-loops.md). Hybrid
PASS не заменяет реальные тесты media RTL, интеграцию board-top, протокол SD
или видео.

### 5.1. Галерея экранов симуляции (частичная, фаза 13)

Частичная галерея теперь есть в [`docs/images/sim/`](images/sim/), снята
`tools/capture_sim_screens.py` из `sv/tb/tb_besm6_sim_capture.sv` (Icarus
Verilog, 640x480). Точные команды, описания по изображениям и измеренные
значения — в [`manifest.txt`](images/sim/manifest.txt).

Снято: **АЦПУ-128** раннее, новейшее после листинга в стиле MONSYS/assem.dub на
160 записей (записи 114..159 со `STOP`), и после Home (сохранённая история,
записи 68..113), **TERMINAL**, **DEBUG** (один регистр на строку, восьмеричные
A/Y/R/C/K/H/M0..M15 с десятичными индексами M и сгруппированное восьмеричное
aux-состояние), **DEBUG > MEMORY** в обеих геометриях (3 восьмеричных слова x
16 строк при 80x30, 5 x 24 при 128x48), **MENU** в обеих геометриях
(симулированный снимок FAT-OK на 194 записи, курсор `>`, строка
STATE/FILES/SEL/PAGE и обе строки подвала), и полноэкранное доказательство
**sync/DE/zero-X**. Каждое изображение помечено **"simulation render, not a
hardware capture"**. Измеренный кадр — `DE=307200`, hsync `800/96`, vsync
`525/2`, ноль `X` и ноль не-чёрных пикселей вне `DE`.

Страница ACPU сохраняет две видимые страницы: 92 строки при 128x48 и 56 строк
при 80x30 полностью (46/28 строк прокрутки), с PgUp/PgDn/Home/End. Compact
режим сохраняет только свою страницу на 24 строки. Направленный тест
`tb_besm6_video_text_scroll` подаёт 200 записей и проверяет обе полные
геометрии, замораживание при новом выводе и отбрасывание самой старой строки.
Дополнительное широкое кольцо измеряет **+6 блоков BSRAM** в модульном mapping
(`12 DPX9B + 12 DPB` против `18 DPX9B`); это не заявление о fit всей машины.
Корректные снимки: **АЦПУ-128** раннее, новейшее (записи 114..159) и Home
(сохранённые 68..113), **TERMINAL**, **DEBUG** (один регистр на строку,
восьмеричные A/Y/R/C/K/H/M0..M15), **DEBUG > MEMORY** в обеих геометриях (3
восьмеричных слова x 16 строк при 80x30, 5 x 24 при 128x48), **MENU в обеих
геометриях** (симулированный снимок FAT-OK на 194 записи, курсор `>`, строка
STATE/FILES/SEL/PAGE и обе строки подвала), и полноэкранное доказательство
**sync/DE/zero-X**. Каждое изображение помечено **"simulation render, not a
hardware capture"**. Измеренный кадр — `DE=307200`, hsync `800/96`, vsync
`525/2`, ноль `X` и ноль не-чёрных пикселей вне `DE`.

**MENU при 128x48 проверен как исправленный по фактическому PNG (слитое дерево
`integ/138k`).** Источник снимка —
`C:\projects\b6-rtl-ee-integ\sv\rtl\video\besm6_video_text.sv`, SHA-256
`f7dbbe7720184f4e068edb5703e8f2be1f70fe0c38759c73dd42759477f299c5`,
guard PASS. Инструмент проверяет реальный PNG, а не только транскрипт: заголовок,
первые три строки списка, строка состояния и все три полосы подвала должны
встречаться ровно по одному разу, и ни один не-чёрный пиксель не должен
оставаться на y=250 или ниже. Результат:
`title=[21] list0=[41] list1=[51] list2=[61] state=[131] footer0=[221]
footer1=[231] footer2=[241]`, `max_nonblack_row=247`,
`nonblack_rows_>=250=0`, **PASS**. Старый дефект повторяющегося списка ниже
подвала исчез.

Страницы DEBUG/MEMORY читают поведенческую модель памяти 32768 x 48 только для
чтения за портом debug в тактах простоя; это детерминированный stub снимка, а
не прогон CPU/DRAM. Страница MENU использует симулированный снимок FAT-OK на 194
записи; в стенде нет SD-карты или сканирования FAT. Поток ACPU — это скриптовый
листинг, а не снимок живого hosted-задания.

Ещё в очереди: повтор MENU 128x48, варианты состояния MENU
SCAN/LOAD/DONE/ERROR (поддерживаются страницей, но отдельно не сняты) и
полноэкранные варианты LOADING/ERROR из плана фазы 13. Галерея остаётся набором
изображений плюс этот короткий раздел — без нового Markdown-документа.

### 5.2. Детали hybrid media DPI

Это бывшая заметка `hybrid-media-dpi.md`, свёрнутая сюда, чтобы документ
верификации владел полным hybrid-путём.

**Статус.** **Работающая hybrid-машина** для `smoke`, `hello` и hosted
фикстуры `assem.dub`. CPU, bus, MMU, print и math — реальный RTL; только сервис
media (`*57`, `*70`, `*71`) — модель на C++. RTL `besm6_media` на Icarus
по-прежнему эталон media signoff.

Эта заметка документирует интеграцию и API DPI-C, чтобы модель media можно было
заменить или расширить без изменения CPU или обёртки.

#### Выбор и поток данных

`sv/rtl/services/besm6_xc_wrapper.sv` выбирает экземпляр media во время
компиляции:

```systemverilog
`ifdef BESM6_HYBRID_MEDIA
  besm6_media_dpi u_media (...)
`else
  besm6_media     u_media (...)
`endif
```

`BESM6_HYBRID_MEDIA` определяется только hybrid-сборкой. Компиляция по
умолчанию сохраняет реальный RTL media.

```text
CPU / wrapper
   |  start_i, opcode, EA, A, R, M0..M15
   v
besm6_media_dpi (SV shim)
   |  1. set_m, guest_begin
   |  2. upload control word (if needed)
   |  3. plan(opcode, ea, a) -> guest ranges
   |  4. upload each range through mem_* (word by word)
   |  5. optional E64 flush wait
   |  6. service(...) -> a/a_we/halt/trap/unsupported
   |  7. write back only dirty guest words
   |  8. drain take_char() as char_o/char_we_o
   v
hybrid/media_dpi.cpp (adapter)
   v
hybrid/vendor/media_model.{h,cpp}
```

Модель владеет плотными барабанами, дисковыми слотами, клоном physIo,
каталогом томов, файловым каталогом и unit 24..55. Shim владеет только
handshake шины и когерентностью guest-памяти.

#### Когерентность guest-памяти

Модель C++ синхронна и читает/пишет приватный образ guest на 32K слов. Shim не
хранит cycle-accurate представление:

1. Загрузить управляющее слово media (EA), когда модели оно нужно (*70 при
   EA != 0, и *71).
2. Запросить у адаптера **план** диапазонов guest, которые модель может читать:
   - *70: одна страница на 1024 слова (256 для секторной передачи барабана);
   - *71 flags=4: до защитного предела в 4096 слов от начала текста;
   - *57 операции с файлами `077777`: окно на 1024 слова по `A[14:0]`;
   - *57 ASSIGN/RELEASE/FIND и floor/delay/Forex: без загрузки guest.
3. Загрузить только эти диапазоны (обычно 1-2K слов вместо 32K).
4. Запустить модель синхронно.
5. Сравнить образ модели с загруженной тенью и записать обратно только
   изменённые слова (обычно назначение чтения E70 на 1024 слова).

Это сохраняет финальную память точной, избегая загрузки 32768 слов на каждый
сервис. Быстрый вариант **D (pipeline core + O2)** на `assem` точен по
состоянию, 32768/32768 памяти и SHA вывода: **24.4 s против 220.3 s** для
Icarus на этом хосте (~9.0x). На полном наборе 13 hosted `.dub` —
**1284.5 s против 11717.2 s (~9.1x)**, все 13 точны. Сборка ~54-73 s при пике
~2.0-2.1 GB; исполняемый файл 3.97 MB. Счётчик тактов не является метрикой
signoff, и shim не cycle-accurate. Golden-ядро вариант A остаётся ~99 s на
`assem` (3,706,434 такта против 3,737,457 в пути media RTL).

#### Порядок печати E64

Перед записью терминала *71 flags=4 shim читает управляющее слово, видит
flags=4, выставляет `print_flush_req_o` и ждёт `print_flush_ack_i`
(`print_finished_o` от сервиса печати). Только затем он вызывает модель и
вытягивает байты терминала. Ожидание ограничено и ловит trap через 65535
тактов, что соответствует идее watchdog media в RTL. Поэтому отложенный вывод
`*64` остаётся в порядке C#.

#### ABI DPI-C

Объявлен в `hybrid/media_dpi.h`; реализован `hybrid/media_dpi.cpp`. `longint`
отображается в C `long long`; слова 48-битные, используются только младшие
48 бит.

### Жизненный цикл и сервис

| Функция | Значение |
| --- | --- |
| `void besm6_media_dpi_reset(void)` | Сбросить состояние сервиса/вывода. Образы, каталог и guest-память сохраняются. Вызывается по `rst`/`clear_i` и в момент времени ноль. |
| `void besm6_media_dpi_set_m(int idx, int value)` | Установить M1..M15 (M0 — константа ноль). |
| `void besm6_media_dpi_guest_begin(void)` | Начать новый цикл загрузки/тени. |
| `void besm6_media_dpi_guest_write(int addr, int64_t word)` | Загрузить одно guest-слово (адрес 15-битный, с обёрткой). |
| `int besm6_media_dpi_plan(int opcode, int ea, int64_t a)` | Вычислить диапазоны guest, которые модель будет читать. Возвращает число диапазонов. |
| `int besm6_media_dpi_plan_count(void)` | Число запланированных диапазонов. |
| `int besm6_media_dpi_plan_addr(int index)` | Начальный адрес запланированного диапазона. |
| `int besm6_media_dpi_plan_len(int index)` | Число слов запланированного диапазона. |
| `int besm6_media_dpi_service(int opcode, int ea, int64_t a, int r, int64_t *a_out, int *a_we, int *halt, int *trap, int *unsupported)` | Выполнить один сервис. Возвращает 0=done, 1=trap, 2=unsupported. Также вычисляет список изменённых слов. |
| `int besm6_media_dpi_dirty_count(void)` | Число изменённых guest-слов после сервиса. |
| `int besm6_media_dpi_dirty_addr(int index)` | Адрес изменённого слова. |
| `int64_t besm6_media_dpi_dirty_word(int index)` | Значение изменённого слова. |
| `int besm6_media_dpi_take_char(void)` | Следующий байт терминала *71 (0..255) или -1. Включает финальный LF. |
| `int besm6_media_dpi_e71_flags(int ea)` | Флаги управляющего слова по guest `ea`, используются для предсервисного flush E64. |

Отображение статусов точно такое:

```text
done        = (status == 0)
trap        = (status != 0)
unsupported = (status == 2)
```

Адаптер печатает одну диагностическую строку в stderr при результате
trap/unsupported (opcode, EA, A, сообщение модели). Проходящие прогоны тихие.

### Конфигурация harness

У модели нет файлового ввода-вывода хоста. Testbench читает обычные plusargs и
вызывает эти функции загрузки/конфигурации:

| Функция | Значение |
| --- | --- |
| `besm6_media_dpi_load_drum(int bank, const char *path)` | Загрузить слова в стиле `$readmemh` в банк барабана 0..23. Обрабатывает абсолютные (`@bank*32768`) и относительные hex-образы. |
| `besm6_media_dpi_load_disk(int slot, const char *path)` | Загрузить плотный образ диска на 288 зон. Обрабатывает относительные, flat-slot и абсолютные hex-образы карты адресов RTL. |
| `besm6_media_dpi_load_physio(const char *path)` | Загрузить клон physIo напрямую. |
| `besm6_media_dpi_copy_physio_from_slot(int slot)` | Скопировать плотный слот в клон physIo (используется `+DISK`). |
| `besm6_media_dpi_configure_physio(int present, int mapped_drum)` | Задать наличие physIo и порог `MapDrumToDisk` (63 отключает). |
| `besm6_media_dpi_configure_volume(int slot, int64_t id, int present, int writable)` | Запись каталога томов. |
| `besm6_media_dpi_configure_unit(int unit, int64_t tape_id, int present, int writable)` | Подключение устройства, зеркалирует `media_config_we_i`. |
| `besm6_media_dpi_set_file_catalog(int on)` | Включить встроенный файловый каталог. |
| `besm6_media_dpi_add_file(int64_t disc, int64_t name, int slot, int zones)` | Добавить файл; возвращает его индекс с 1. |
| `besm6_media_dpi_set_scratch_slot(int slot)` | Принудительно задать слот назначения scratch. |

Hybrid testbench отображает: `+DRUM0/1/14/16/17`, `+DISK`, `+DISK_UNIT`,
`+DISK_RW`, `+TAPE_ID`, `+MAP_DRUM`, `+VOLUME0..2`, `+VOLUMEn_ID`,
`+VOLUMEn_RW`, `+VOLUMEn_PRESENT`, `+FILE_CATALOG`, `+FILE_DISC`,
`+FILE_NAME`, `+FILE_INDEX`, `+FILE_SLOT`, `+FILE_ZONES`.

#### Заметки об интеграции вендорной модели

Исходники скопированы из `C:\projects\b6-rtl-ee-media-cpp\media_cpp\`:

- `media_model.h/.cpp` скопированы без изменений;
- `media_dpi.h/.cpp` скопированы как `media_capi.h/.cpp` (изменилось только имя
  include), потому что и адаптер, и вендорный C ABI называются
  `media_dpi.cpp`; makefile Verilator использует базовые имена, поэтому два
  объекта конфликтовали.

211 направленных проверок вендорной модели остаются её собственной валидацией.
Hybrid добавляет: тест протокола DPI shim, точное сравнение smoke/hello и
точное сравнение `assem` по состоянию/памяти 32768 слов/выводу 1302 байта.

#### Поддерживается / ограничено (сводка)

Полная таблица — в `hybrid/vendor/README.md`. Ключевые пункты:

- *57: floor, delay, Forex, ASSIGN/RELEASE/FIND, `077777` VOLUME_OPEN /
  FILE_SEARCH / FILE_OPEN / SCRATCH_OPEN.
- *70: барабаны 0..23, дисковые unit 24..55, полнозонные и секторные передачи,
  physIo `MapDrumToDisk(17,24)`, ленивые нулевые диски, отбрасывание
  bounds/read-only.
- *71: вывод терминала flags 4 с NUL/end/LF, flags 0 — no-op.
- Явные trap: неизвестные opcode/unit, *57 EA 1/2/4/6/7, перфоратор/ввод *71,
  недопустимые операции каталога/файла, отсутствующий терминатор, незаписываемое
  приватное монтирование, грязный источник, отсутствующий слот.
- Не моделируется: файловый ввод-вывод/создание на хосте, физическая геометрия
  диска, задержка seek, вращение, ECC, тайминг DRAM, DMA, полная эквивалентность
  C#.

#### Оставшиеся блокеры / следующие шаги

1. **Cycle accuracy**: shim не cycle-accurate. Любой тест, проверяющий задержку
   сервиса или точные такты, должен использовать RTL media на Icarus.
2. **Счётчик тактов не является метрикой signoff**; здесь проверяются финальное
   архитектурное состояние, память и вывод.
3. **Покрытие фикстур**: `smoke`, `hello` и `assem` — документированные точные
   фикстуры, а быстрый вариант D теперь прогнал все **13/13** hosted `.dub`
   точно через `--hybrid-exe` (состояние, 32768 памяти, вывод). Это результат
   hybrid pre-screen, а не full-RTL media signoff. Некоторым примерам нужны
   файловые каталоги, несколько томов, записываемые приватные монтирования или
   загрузка physIo; модель их поддерживает, но hybrid harness должен получить
   соответствующие образы и plusargs.
4. **Plugin/plotter/puncher** и некоторые элементы управления *57 — явные
   unsupported trap в модели, как и на границе RTL.
5. **Сопровождение**: `hybrid/vendor/` — копия. Перекопируйте её при изменении
   автономной модели media; сохраняйте переименование `media_capi`.
6. **Сборочная обвязка Windows**: сборке Verilator `--binary` нужен `make` в
   PATH и POSIX `sh`; скрипты предоставляют и то, и другое. Сами изменения RTL
   портируемы.

#### Воспроизведение

```powershell
# Build
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hybrid/build_hybrid_machine.ps1

# Smoke/hello exact comparison against Icarus
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hybrid/check_hybrid.ps1

# assem exact comparison against Icarus
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hybrid/check_assem_hybrid.ps1 `
  -FixtureDir "$env:TEMP\opencode\assem-hybrid\run1\assem\rtl-fixture"

# DPI shim/model self-test
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hybrid/run_media_dpi_selftest.ps1
```

## 6. Multi-job runner (фаза 0)

`tools/run_jobs.py` — host-очередь поверх существующих путей симулятора для
одного задания. **Это последовательное пакетное выполнение, а не
multiprogramming:** задание выполняется до завершения (или таймаута хоста),
прежде чем начнётся следующее; нет общей памяти, нет PCB, нет планировщика, нет
переключения контекста, нет вытеснения по таймеру, нет перекрытия I/O, нет
нативной ОС, нет одновременного выполнения. Он доказывает упаковку заданий,
изоляцию состояния хоста и отчётность по заданиям — не диспетчер.

Фаза 0 делает:

1. находит задания `.dub` из путей, каталога или текстового/JSON манифеста;
2. для каждого задания по порядку: создаёт свежий рабочий каталог ниже `--out`;
   рендерит `--sim-command` и запускает свежий дочерний процесс; применяет
   жёсткий таймаут хоста на задание; захватывает stdout/stderr в отдельные
   файлы; разбирает `retired`/`cycles`/`CPI`; сливает `summary.json`/
   `result.json` симулятора при наличии;
3. пишет `results.json` и `summary.md`.

Wall-clock — сумма заданий (плюс запуск процессов), а не максимум.

| Фаза | Что выполняется | Переключение | Изоляция |
|---|---|---|---|
| **0 (этот инструмент)** | host-процесс на `.dub`, по одному | выход процесса; без переключения guest-контекста | свежий процесс/рабочий каталог; без общей guest-памяти |
| 1 | кооперативный диспетчер RTL, две задачи | добровольные SVC/yield | только кооперативный; без вытеснения |
| 2 | вытеснение по таймеру RTL и прерывания I/O | переключение контекста по таймеру/IRQ | состояние MMU/IRQ на задачу только после появления путей CSR |
| 3 | образ нативной ОС/диспетчера | определяется ОС | нативная media/MMU/привилегии/boot всё ещё блокированы |

`.dub` — это текст; hosted-путь превращает его в скрипт задания COSY на
media-барабане 1 и загружает hosted-поток задания MONSYS. Единой команды
`.dub → vvp` нет: `tools/rtl_sim.py` предзагружает фикстуру `.mem` и не умеет
разбирать `.dub`; точка входа — экспорт load-time фикстуры C#
(`dub_regression.py` для одного задания или `monsys_retire_compare.py --job`).

Команда по умолчанию (когда `--sim-command` опущен) — `dub_regression.py` для
одного задания с `--instr-limit 20000000 --maxc 40000000 --sim-timeout <timeout>`;
она экспортирует фикстуру C#, запускает `besm6_machine_tb` с `+EXPECT=3`,
сравнивает STOP, состояние, 32K слов и вывод, и пишет `<workdir>/run/summary.json`,
который runner сливает. `--sim-command` намеренно универсален; например, hybrid
exe можно использовать через `dub_regression.py`.

Входы: позиционные пути, повторяемый `--jobs`, `--directory` (рекурсивно
`*.dub`), `--manifest` (текст по одному пути на строку с комментариями `#` и
необязательным `path<TAB>name`, или JSON-список / `{"jobs":[...]}`).
Повторяющиеся разрешённые пути выполняются один раз; порядок — порядок сбора
(сканирование каталогов сортируется).

Плейсхолдеры шаблона: `{python}`, `{root}`, `{reference}`, `{csharp_cli}`,
`{dub}`/`{job}`, `{dub_rel}`, `{name}`, `{index}`, `{workdir}`, `{out}`,
`{timeout}`, `{instr_limit}`, `{max_cycles}`. Шаблон разбивается до подстановки;
JSON-массив токенов безопаснее на Windows.

Опции: `--out`, `--timeout` (жёсткий на задание; таймаут никогда не PASS),
`--dry-run`, `--list`, `--sim-command`, `--sim-cwd`, `--env K=V`,
`--instr-limit`, `--max-cycles`, `--fail-fast`. Коды выхода: `0` все
PASS/DRY_RUN, `1` любой FAIL/ERROR, `2` использование/ввод, `3` хотя бы один
host TIMEOUT.

Артефакты: `results.json`, `summary.md`, `jobs/NNN-name/stdout.log`,
`stderr.log`, `command.txt`, `job-run.json` и доказательства симулятора.
`results.json` начинается со схемы `besm6-multijob-runner-v1`, `phase: 0`,
`mode: "sequential"`, `concurrency: 1`, `isMultiprogramming: false`.

Статусы: `PASS` (код 0, нет маркера сбоя/конфликта доказательств), `FAIL`
(ненулевой код, статус симулятора отличный от PASS или отрицательный маркер
сравнения), `TIMEOUT` (хост убит по `--timeout`), `ERROR` (команду не удалось
отрендерить/запустить или рабочий каталог не создан), `DRY_RUN` (без процесса).
Собственный TIMEOUT симулятора — это `FAIL` с `simStatus: "TIMEOUT"`, а не
host-таймаут. `CPI` используется, если напечатан, иначе `cycles/retired`; такты
модели C# и такты RTL — разные величины.

Тесты: `tests/test_multijob_runner.py` использует крошечный фейковый симулятор
(без Icarus/Verilator/моста C#) — **8 tests, OK** — и покрывает порядок
очереди, свежий рабочий каталог/процесс, разделение логов, разбор счётчиков +
слияние summary, таймаут хоста, failure/continue/`--fail-fast`, dry-run,
поиск по каталогу/JSON, внешнее задание, требующее `--sim-command`, ошибку
использования неизвестного плейсхолдера.

Реальный smoke C# (два примера, `--instr-limit 900000`, `--timeout 120`,
`--sim-cwd C:\projects\besm6.net`): оба PASS.

| Задание | retired | такты модели | CPI (модель C#) | wall |
|---|---:|---:|---:|---:|
| `assem` | 880206 | 1471155 | 1.671 | 0.756 s |
| `algol` | 787666 | 1360490 | 1.727 | 0.691 s |

Это доказывает путь процесса/таймаута/отчёта runner против реального
симулятора; это модель C#, а не harness RTL, и не диспетчер. Команда hosted RTL
по умолчанию не запускалась end-to-end в worktree фазы 0 (нужны `CSharpBridge`
+ Icarus; минуты на задание). Из фазы 0 не заявляется ни один результат RTL.

Проверено: dry-run по двум заданиям репозитория; восемь тестов фейкового
симулятора; два реальных последовательных задания C# CLI. Оценка: wall-clock —
сумма; память — один процесс за раз; стоимость RTL по умолчанию — существующая
стоимость `dub_regression.py`. Не заявлено: multiprogramming, нативная ОС, PCB,
переключение контекста, планировщик, вытеснение по таймеру, перекрытие I/O,
справедливость, изоляция памяти, реализация фаз 1–3, native MONSYS boot,
синтез/P&R/тайминг/fmax/площадь; PASS симулятора — это только то, что сообщил
этот симулятор.

## 7. Статус RTL / экспорта

### 7.1. Три слоя

Синтезируемым RTL является только первый.

**Синтезируемые аппаратные контроллеры:**

| Блок | Роль |
|---|---|
| CPU / ядро | фазы конвейера, ALU/FPU, регистры, граница extracode |
| Pipeline CPU (экспериментальный) | IF/ID/EX/MEM-WB, redirect fetch на extracode, буфер хранения операндов; `-DBESM6_PIPE_CORE` |
| Bus / память | арбитр fetch/data/service/refresh, 32K×48, очередь posted store, forwarding |
| MMU | карта страниц, fault защиты/супервизора, fault записи в окно ROM |
| IRQ / супервизор | 8 источников уровня, mask/pending/vector/ack; профиль, привилегии, журнал fault |
| Boot ROM / copy | 21-словный загрузчик/таблица, сброс `K=1032/H=0`, копирование через шину сервисов |
| Контроллер DRAM | RAS/CAS закрытой строки, refresh CBR, тайминг CSR, арбитраж CPU/DMA |
| UART / таймер | UART 8N1 с CSR; 64-битный счётчик/сравнение/sticky IRQ |
| Периферийный мост | один slave системной шины, окна MMIO, побайтовые/полусловные enables, путь ошибки |

Также синтезируемый клей: `besm6_service_arbiter.sv`, `besm6_guest_mmio.sv`.
`besm6_xc_wrapper.sv` — синтезируемый RTL, но его семантика сервисов hosted.
Эти блоки — предварительный ABI service-fabric (`besm6_soc_complete_top`).

Pipeline CPU не по умолчанию: golden путь собирается без флага, pipeline — с
`-DBESM6_PIPE_CORE`. На нём: 80/80 канонических кодов декодера, 30 тестов
pipeline, `assem`/`b/hello` точно (CPI 2.916/3.025), полный **13/13** реальный
pipeline `.dub` PASS exact (10 до retimed FPU, 3 Dhrystone после; агрегат CPI
2.776). Это объединение трёх прогонов, а не один `summary.json`. Wall-clock
Icarus на раннем `assem` хуже golden (651.89 s против 276.22 s) при лучшем
архитектурном CPI; после retimed FPU не переизмерялся.

**Функциональные / hosted модели:**

| Модель | Где | Что моделирует | Чем не является |
|---|---|---|---|
| Math / print / media | `besm6_math.sv`, `besm6_print.sv`, `besm6_media.sv` | `*50..*56`, `*64`, `*57/*70/*71`, буферизация строк, отложенное завершение, передачи барабан/диск | не исторические контроллеры и не аппаратные периферийные устройства; нет электрики/тайминга лент |
| Media-memory sim | `sv/tb/besm6_media_mem_sim.sv` | внешнее хранилище media, предзагрузка образов | только testbench, не RTL/аппаратура |
| Модель тайминга DRAM | `besm6_dram_ctrl.sv` + модель TB | CSR tRCD/tRAS/tRP/tCAS, интервал refresh, функциональное чтение | не JEDEC-полная, нет ECC/электрического signoff; не измерена на кремнии |
| Мост C#-фикстур | `tools/CSharpBridge`, `tools/rtl_retire_compare.py`, фикстуры | эталонная память, типизированная трассировка retire, сравнение RTL | host-ПО, не RTL, не доказательство OS-boot |

Hosted модели — полезные оракулы/диагностические стенды; их наличие не
доказывает аппаратную загрузку, тайминг или готовность чипа. `besm6_media`
хранит образы во внешней памяти media и имеет каталог E57 на 3 слота; три слота —
текущая граница, а не полный файловый сервис. Клон physIo независим.

**Только для симуляции:**

- `$readmemh`/`$value$plusargs`/`$fopen`/`$fwrite`/`$display` в testbench
  (`sv/tb/*_tb.sv`, `besm6_tb.sv`, `besm6_machine_tb.sv`, направленных TB) —
  не RTL.
- `+MEM=`, `+TRACE=`, `+DEBUGCONT`, `+SCEN=` и подобные plusargs — параметры
  testbench, не режимы CPU.
- Защита предзагрузки media: в `besm6_media.sv` plusargs `DISK_UNIT=`/
  `MAP_DRUM=` только внутри `` `ifdef BESM6_SIM_PRELOAD ``. У синтезируемого
  пути нет массивов, `initial`, `$readmemh` или файлового I/O; образы
  предзагрузки живут в `besm6_media_mem_sim.sv`.

Правила: в `sv/rtl/` нет системных задач симуляции и нет `initial` (кроме явно
загейченной конфигурации, не влияющей на синтез); список исходников синтеза
исключает `sv/tb/` и media-memory sim; hosted модель нельзя представлять как
синтезируемый контроллер, а предзагрузка только для симуляции — не аппаратная
загрузка.

Внешние границы: native MONSYS OS boot официально **вне scope** (2026-12-01);
FPGA/плата также исключены; нет физического ленточного контроллера
(`besm6_media` — плотная модель). Синтез/STA/fmax/площадь не запускались;
покрытие не заявлено. Исторические hosted прогоны (`NUMBER=1` 7 001 021
retired; задание MONSYS 880 206 границ retire; BEMSH 1 043 000 retired)
доказывают функциональную семантику на стенде, а не native OS boot.

### 7.2. Список исходников и контракт фаз

Список исходников CPU: `archive/synth/cpu/besm6_cpu.f`; полный top:
`synth/complete/besm6_complete.f`.

- **CPU/ядро:** `besm6_pkg.sv`, `besm6_decoder.sv`, `besm6_alu.sv`,
  `besm6_address_unit.sv`, `besm6_arch_regs.sv`, `besm6_memory_if.sv`,
  `besm6_control.sv`, `besm6_core.sv`, `besm6_fpu.sv`, `besm6_extracode.sv`,
  `besm6_cpu_top.sv`.
- **Pipeline:** `besm6_core_pipe.sv`, `besm6_cpu_top_pipe.sv`,
  `besm6_pipe_hazard.sv`, `besm6_pipe_if.sv`, `besm6_pipe_mem_if.sv`.
- **Hosted:** `besm6_math.sv`, `besm6_print.sv`, `besm6_media.sv`,
  `besm6_xc_wrapper.sv`, `besm6_machine.sv`.
- **SoC:** `besm6_bus.sv`, `besm6_mem_controller.sv`, `besm6_mmu.sv`,
  `besm6_irq_ctrl.sv`, `besm6_supervisor.sv`, `besm6_dram_ctrl.sv`,
  `besm6_uart.sv`, `besm6_timer.sv`, `besm6_boot_rom.sv`,
  `besm6_periph_bridge.sv`, `besm6_service_arbiter.sv`,
  `besm6_guest_mmio.sv`, `besm6_boot_copy.sv`, `besm6_soc_top.sv`,
  `besm6_soc_complete_top.sv`.

`besm6_soc_top` — первый срез (`besm6_cpu_top → besm6_bus →
besm6_mem_controller → SRAM` + read-overlay boot ROM); MMU, IRQ, DRAM,
UART/таймер, мост и hosted-плитки в него не входят; `besm6_periph_bridge` и
новые блоки SoC отсутствуют в `besm6_rtl.f`. `besm6_soc_complete_top`
объединяет CPU, путь MMU, hosted-сервисы, IRQ и периферию — официальный top
готовности к синтезу.

Контракт фаз CPU:

1. RPK/IDLE — выборка полуслова и декодирование.
2. PVR — захват W и продвижение K/H.
3. SPOP — адрес операнда, `req`, ожидание `ready`.
4. IZOP — ALU/FPU, store, extracode.
5. RETIRE — публикация A/Y/R/C/M, ветвление, `retired`.

C-active (исторический ApplyC) применяется к полю адреса до эффективного
адреса/ветвления. Левый extracode после RETIRE пропускает правую половину
(`K+1, H=0`). Адрес 0 читается как ноль; запись туда игнорируется.

### 7.3. Экспорт/elaboration

Yosys + плагин Slang — стандартный путь. Нативный фронтенд Yosys падает на
`import` в `sv/rtl/cpu/besm6_decoder.sv:59`; это ограничение фронтенда, а не
доказательство невозможности mapping. Slang обходит это.

```powershell
# CPU-only: -f archive/synth/cpu/besm6_cpu.f --top besm6_core
# Full top: -f synth/complete/besm6_complete.f --top besm6_soc_complete_top
yosys -Q -m slang -p "read_slang -j 1 --unroll-limit 16000 --single-unit -f <source-list>; hierarchy -check -top <top>; proc; opt -full; memory_map; opt; techmap; opt; check; stat; write_verilog -noexpr -noattr <out>.v"
```

CPU-only проходит; полный top на текущем дереве падает до записи netlist
(§7.5). `read_slang` уплощает (flatten) SoC, поэтому hosted-сервисы нельзя
blackbox после elaboration. Ограниченный путь полного SoC использует `sv2v`
(сохраняет иерархию), затем нативный Yosys + `blackbox`:

```powershell
$files = Get-Content synth/complete/besm6_complete.f |
  ForEach-Object { $_.Trim() } |
  Where-Object { $_ -match '^sv/.*\.sv$' }
sv2v -I sv/rtl @files > all_sv2v.v

yosys -Q -l generic_bb_sv2v.log -p `
  "read_verilog -sv all_sv2v.v; hierarchy -check -top besm6_soc_complete_top; blackbox besm6_math; blackbox besm6_print; blackbox besm6_media; proc; opt -full; memory_map; opt; techmap; opt; check; stat -hierarchy; stat -tech cmos; write_verilog -noexpr -noattr besm6_soc_complete_generic_bb_sv2v.v"
```

Generic netlist читается обратно с `share/yosys/simcells.v` + заглушками
blackbox (0 проблем). Это структурное чтение, а не автономный Verilog для
OpenSTA: он содержит `$_AND_`, `$_MUX_`, `$_DFF_*` и другие внутренние ячейки.
Для mapped потока нужны `abc -liberty` (или вендорный mapper) и реальный
Liberty; Liberty отсутствует.

Функциональная проверка: текущий полный набор на `41b89c8` — **348 ran, 346 OK,
2 skipped, 0 failures/errors** (оба skip — опциональные длинные pipeline
`.dub`); HEAD `0fbdab3` — 80 тестов OK, 2 skipped. Направленные: bus 119,
DRAM 60, boot ROM 271, UART/таймер 24, мост 78, MMU 40, IRQ/супервизор 18,
первый top SoC 5. Трассировка retire (`+TRACE=1`) и память (`+DUMPMEM=...`)
сравниваются с C# через `tools/rtl_retire_compare.py`; срезы в
500 000/1 000 000 инструкций совпали по регистрам и 32768 словам.
Исторический STOP `NUMBER=1` (7 001 021 retired, `K=0o430`) использовал
`+DEBUGCONT` — plusarg TB, не RTL и не native boot; прогон на 7M без него — в
§2.4. Watchpoint `*67` покрыты юнит-тестами.

### 7.4. Lint и структурные проверки

| Проверка | Статус |
|---|---|
| Структурная проверка Slang полного top | **PASS** на снапшоте аудита: 0 ошибок, **1 предупреждение, 0 проблем** |
| Slang CPU-only | **0 предупреждений / 0 проблем** |
| Lint Verilator полного top, текущее дерево | **0 предупреждений**, 0 `%Error` (`c577dcf`, очистка ширины media) |
| Нативный фронтенд Yosys | **FAIL**: `import` в `sv/rtl/cpu/besm6_decoder.sv:59` |
| OpenSTA (`sta`) | **MISSING** |
| Liberty тайминга | **MISSING** |
| Mapped gate-level netlist | **MISSING** |
| Целевой SDC без placeholder | **MISSING** (только старый placeholder) |
| STA реально запускался | **Нет** |
| Заявление о тайминге/площади/fmax | **Нет** |

```powershell
pwsh -NoProfile -File synth/complete/run_slang_check.ps1
pwsh -NoProfile -File synth/complete/run_verilator_lint.ps1
pwsh -NoProfile -File synth/complete/audit_synth_tools.ps1
```

`run_slang_check.ps1` завершается с кодом 0 (`Build succeeded: 0 errors, 1
warning`), `check -assert` 0 проблем; `run_verilator_lint.ps1` завершается с
кодом 0, текущее дерево 0 предупреждений; `run_yosys.ps1` завершается с кодом 1
на нативном фронтенде. Единственное предупреждение Slang полного top:

```text
sv\rtl\services\besm6_media.sv:1121: Warning: asynchronous load value missing for variable
  '\u_xc.u_media.p_attach.i'
```

Исторические 180/204 предупреждения Verilator — снапшоты (`a81ba8f`/до
очистки), **не** текущий статус. Текущий lint — не покрытие и не timing closure.
Slang `check -assert` — структурное доказательство на уровне слов, а не
доказательство тайминга, корректности доменов сброса или синтезируемости.

### 7.5. Числа generic синтеза

Все — **generic ячейки Yosys**, не LUT, µm², вентили или fmax. CMOS-proxy
(`stat -tech cmos`) — встроенная оценка Yosys, а не площадь библиотеки. Нет
mapped netlist или STA.

| Объект | Ячейки | FF | Условия |
|---|---:|---:|---|
| CPU `besm6_core` | **180 831** | **1 238** | Yosys + Slang, CPU-only, lean generic; readback чистый |
| SoC `besm6_soc_complete_top` | **218 153** | **5 640** | sv2v + нативный Yosys, math/print/media в blackbox; 218 150 generic + 3 black-box |
| Pipeline `besm6_core_pipe` (retimed FPU) | **106 915** | **2 986** | текущий pipeline, generic pre-ABC |
| Pipeline M4a (история) | 190 925 | 2 351 | до retimed FPU |

M4a → retimed FPU: **−84 010 cells / +635 FF** — длинные циклы DIV/PACK
перестали быть комбинационными; добавлено состояние FSM/результата. Это
generic pre-ABC дельта, а не площадь. Завершение E64 (микрокод) было **NO-GO**:
+31.7 % cells, +59.1 % FF; направление остановлено.

Новая точка данных pre-ABC9 AIG: mapping `besm6_core` CPU-only до ABC9 —
**308 176 AIG AND gates**. ABC9 не завершился за ~3 часа, поэтому
технологического mapping нет. Это **не** mapped LUT/fmax или площадь: 308 176 —
это AIG (AND-узлы) до ABC9, не число LUT, задержка или slack. Грубая оценка
после LUT6 — **~50–80k LUT6**; это **оценка**, не измерение, и она не должна
входить в заявления о площади/fmax/тайминге без `abc -liberty` + STA.

Ограничения generic потока полного SoC:

| Поток | Результат |
|---|---|
| Yosys + Slang, CPU-only (`besm6_core`), lean | **PASS** (generic ячейки, readback чистый) |
| Yosys + Slang, полный SoC, `synth -noabc` | **FAIL** — переполнение стека `0xC00000FD` в SAT `share` через ~2 ч 50 мин |
| Yosys + Slang, полный SoC, lean | **FAIL** — код 3 внутри `techmap` (понижение 192-битной арифметики) |
| То же с Yosys на 64 MiB стека | **FAIL** — тот же код 3, значит дело не в глубине стека |
| sv2v → нативный Yosys, полный SoC, hosted в blackbox | **PASS** (generic ячейки, readback чистый) |

Netlist полного SoC получен только ограниченным путём blackbox (логика
`besm6_math`/`besm6_print`/`besm6_media` **не синтезирована**). Это первый
гейт, а не closure полного дизайна. Предупреждения: 17 (память выведена как
регистры, два неконстантных async reset); `sv2v` — усечение 48-битного литерала
в `besm6_core.sv:926`. Не исправлено.

### 7.6. Гейт mapped синтеза / STA

```powershell
pwsh -NoProfile -File synth/complete/audit_synth_tools.ps1 -Strict
# exit 127: first mapped-netlist gate is not ready
```

Первый реальный рабочий пункт внешний по отношению к RTL: выбрать цель,
получить соответствующий Liberty и рабочий OpenSTA, заполнить
`synth/complete/targets/<target>.json`. Пока этого нет, любая попытка тайминга
останавливается на `RESULT: BLOCKED`.

`run_sta.ps1` отказывается запускаться, пока все входы не присутствуют и не
валидны:

1. **Заполненный манифест цели** — `targetName`, `kind` (`asic`/`fpga`),
   `top`/`netlist.topModule`, технология (libraryId, corner, файлы Liberty;
   voltage/temp для ASIC или device/package/speedGrade для FPGA), netlist
   (путь, производитель, версия, `mapped=true`), ограничения (SDC,
   clock/reset/I/O, false paths), `blackBoxPolicy`, `memoryPolicy`, опциональный
   `tool.opensta`. Пример содержит null и даёт `RESULT: BLOCKED` с
   отсутствующими полями.
2. **Реальный Liberty**, соответствующий ячейкам netlist и содержащий
   `library (...)`; generic ячейки Yosys (`$_AND_`, `$_DFF_`, `$_MUX_`,
   `$_NOT_`, `$_OR_`, `$_XOR_`) отвергаются; `.lib`, не соответствующий
   netlist, не является пригодным входом.
3. **Mapped gate-level netlist**, объявляющий `module besm6_soc_complete_top`
   (или `top` из манифеста), полученный реальным mapping (`yosys` +
   `abc -liberty`, Vivado, Quartus, …), без ячеек `$_*` и связываемый с
   Liberty, включая black boxes. Такого файла нет.
4. **Целевой SDC** из
   `pwsh -NoProfile -File synth/complete/New-TargetSdc.ps1 -TargetSpec ...`.
   Требуются реальные значения; `run_sta.ps1` отвергает `PLACEHOLDER`, `TODO`,
   `TBD`, `@TOKEN@`. Старый `besm6_complete.sdc` (100 MHz, неопределённость
   0.25 ns, I/O 2 ns) — placeholder. Единый бюджет I/O — не набор для signoff.
5. **OpenSTA** — рабочий `sta`. Его нет в Windows OSS CAD Suite; нет
   fallback WSL/Docker. Установка/сборка — отдельное предварительное условие.
6. **Политика black-box** для hosted math/print/media (`u_xc.u_math`,
   `u_xc.u_print`, `u_xc.u_media`): `synthesize-all` (единственный режим,
   способный поддержать заявление, что hosted-логика рассчитана по таймингу),
   `hosted-services` (blackbox этих трёх; отчёт исключает эти пути и должен
   это указывать), `explicit-module-list` (каждый box + обоснование).
   Blackbox не снимает необходимость связать остальное с Liberty; это не
   closure полного дизайна.
7. **Политика отображения памяти** — основная SRAM верхнего уровня `sram_*`
   (`external-top-ports`); образ media `media_mem_*` (`external-top-ports`);
   константа boot ROM `localparam`/`case`, без `$readmemh`/`initial`; массивы
   scratch — буферы math (64 B × 3), буфер строки печати (128 B), очередь
   контроллера памяти, таблицы MMU (`inferred-distributed-ram`,
   `inferred-block-ram`/`technology-macro`). Block RAM/макросу нужна модель и
   обёртка во входах гейта. Текущий top оставляет большую SRAM и образ media
   вне RTL, поэтому для первого гейта внешний макрос SRAM не нужен.

Коды выхода `run_sta.ps1`: `0` STA завершён и в отчёте есть значения slack;
`3` OpenSTA завершился с кодом 0, но отчёта slack нет; `127` блокировка в
preflight (отсутствующий/невалидный вход); другие — сбой OpenSTA, см. лог.
Код 0 означает «отчёт создан», **не** «тайминг закрыт». Legacy
`run_opensta.ps1` только диагностический: проверяет четыре файла, но не требует
манифеста цели, не отвергает placeholder SDC и не требует mapped netlist
(без `$_*`); это не гейт готовности.

Аудит инструментов: портируемые инструменты живут в TEMP пользователя, без
общесистемных изменений. `audit_synth_tools.ps1` задаёт `YOSYSHQ_ROOT`,
`VERILATOR_ROOT` и `bin`/`lib` suite только для своего процесса.

**Доступно:** Yosys `0.71+140` (git `0aea618d4`), плагин Yosys Slang и
автономный Slang `12.1.0+42710c788`, Verilator `5.055 devel`
(`v5.054-449-g0697660a6`), sv2v `0.0.13`, Icarus `12.0 (devel)` (базовая
линия проекта) и `14.0 (devel)` (suite), SBY `v0.71-7-gb21f778`,
nextpnr-ice40 `0.11.1-134-ge8cf7979`, ABC `1.01` (2026-11-28).

**MISSING:** OpenSTA (нет в Windows OSS CAD Suite 20261130), Liberty (нет
`.lib`/`.liberty` в `synth/`, `hardware/chips/`, `hardware/chip_specs/`,
`share/` suite), mapped netlist (нет под `synth/`), Vivado, Quartus,
WSL/Docker. Suite: `oss-cad-suite-windows-x64-20261130.tgz`.

Порядок работ: чистый снапшот → выбрать библиотеку и получить
Liberty/OpenSTA → заполнить манифест и сгенерировать SDC → mapped netlist
(`abc -liberty` или вендор) → политика black-box/памяти → запустить гейт и
разобрать link/clock/reset → исправить RTL → CDC/RDC, мультикорнер,
back-annotation, аппаратный signoff. Примерно 4–20+ рабочих дней до первого
отчёта STA; signoff — отдельная стадия. Короткий путь — ASIC-подобный
open-source поток (Yosys + OpenSTA + соответствующий open-cell Liberty), потому
что Vivado/Quartus/OpenSTA не установлены. Потоку FPGA всё ещё нужна реальная
модель тайминга; отчёт вендорного P&R — другое заявление.

Явные non-claims: нет mapped синтеза/технологического mapping/площади/µm²/fmax —
218 153-ячеечный SoC, CPU 180 831/1 238 и 308 176 AIG AND gates до ABC9 — не
mapped результаты; ~50–80K LUT6 — только оценка. OpenSTA никогда не
запускался, `timingStatus=unknown`. Slang `check -assert` — структурное
доказательство на уровне слов. 0 предупреждений Verilator — это lint, не
покрытие/тайминг. Отказ нативного Yosys — ограничение фронтенда. Native MONSYS
OS boot, FPGA/bring-up платы и физический ленточный контроллер исключены; это не
аппаратная загрузка/silicon signoff.

### 7.7. Состояние квалификации KR1554

Статус: **`provisional-secondary`**. `timingStatus="unknown"`,
`hardwareOsBootProven=false`. Вторичные/предоставленные пользователем данные
отделены от всего, что требует первичного артефакта; вторичные задержки — **не**
timing closure и не переносятся в netlist.

Известно с пометкой "secondary/user-supplied": серия KR1554 — CMOS, питание
2–6 V; 3.3 V ±0.3 V и 5 V ±10 %; −45..+85 °C; статический ток ≤4 µA (простые) /
≤8 µA (MSI); выходной ток ≥24 mA при 4.5 V/3.86 V и ≥12 mA при 3 V/2.56 V;
DIP 14/16/20; V+ на самом высоком выводе, GND на выводе, равном половине
самого высокого. Источники: данные пользователя, lib.qrz.ru, riostat.ru.
KR1554LA3 — 4× 2-входовый NAND, корпус 201.14-1, ТУ `АДБК.431200.005-01ТУ`;
вторичный аналог 74AC00. Из PDF, размещённого Bitran, известны только классы
выводов: входы 1,2,4,5,9,10,12,13; выходы 3,6,8,11; GND 7; V+ 14. Имена
сигналов вентилей ненадёжны и **не утверждаются**. Условные значения:
`VIL ≤ 1.65 V`, `VIH ≥ 3.85 V` при `Cn=50 pF, Up=5.5 V`;
`VOL ≤ 0.32 V`, `VOH ≥ 4.86 V` при `Iout=−24 mA` **как напечатано** (полярность
требует оригинального скана); `Ipot ≤ 4 µA` при 5.5 V; `Cin=4.5 pF`;
`Cn ≤ 500 pF`. Задержки Bitran: ≤6.5 ns включение, ≤8 ns выключение при
`Cn=50 pF, Up=4.5 V`. texnic.ru даёт 8.5 ns без условий; конфликт не
объединён. Ни одно число не подключено к netlist.

Типы-кандидаты (заметки, не цоколёвка): KR1554TL2 (74AC14, 6 инверторов
Шмитта; 2102.14-1; ТУ `АДБК.431200.005ТУ`); KR1554KP2 (74AC153; 402.16-32 или
5119.16-А; ТУ `АЕЯР.431200.182-11ТУ`); KR1554IR40 (74AC533, 20 выводов; ТУ
`АЕЯР.431200.182-14ТУ`; fmax 60 MHz, secondary); KR1554IR41 (74AC534, 20
выводов; то же ТУ; fmax 100 MHz, secondary). Точная цоколёвка не найдена;
отсутствующие номера выводов не выдумываются.

Открытые первичные артефакты: скан паспорта/ТУ производителя с точной
цоколёвкой и полярностями; min/typ/max `tPLH/tPHL` при 3.3 V и 5 V;
fan-out/нагрузка и ёмкостные пределы; мощность/ток от температуры; корпус и
коды заказа; данные сборки/квалификации. Чек-лист уровня платы: AC-времена
DRAM RAS/CAS; refresh/арбитраж; буферы/направление/нагрузка шины;
последовательность тактирования/сброса/питания; timing closure полного netlist
с паспортными задержками (вторичные 6.5/8/8.5 ns не принимаются).

Пересчёт готовности: старый **38.4 %**, новый **38.4 %**, дата 29.11.2026.
Доказательства: создан только трекер вторичных данных; нет первичного
ТУ/паспорта, gate-level boot, электрического измерения или timing closure.
`verified` не повышен, `hardwareOsBootProven=false`, `timingStatus="unknown"`.

## 8. Non-claims

- `verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.
- Нет mapped netlist, STA, closure тайминга/площади, signoff CDC/RDC, fmax или
  мощности; generic ячейки — не LUT/µm²/площадь кремния.
- Нет закрытия покрытия: 36 формальных задач — это доказательства
  безопасности; 8 FAIL — ожидаемые отрицательные контроли; прямой
  монолитный PDR очереди памяти остаётся UNKNOWN.
- Hosted math/print/media — не исторические аппаратные контроллеры; guest
  ABI MMIO/DMA предварителен.
- Полный native MONSYS OS boot, FPGA/плата, цоколёвка, BOM, PCB, электрическая
  квалификация и сертификация вне текущего scope.
- Завершение микрокода E64 остановлено и не входит в оставшиеся работы; старые
  счётчики lint 180/184/204/206 и старые проценты готовности исторические.
- Hybrid Verilator — быстрый pre-screen, не cycle-accurate и не media
  signoff; full-RTL иерархический — путь эквивалентности, не ускорение.

## Объединённые источники

- `docs/regression.md` — гейт `.dub`, runner, Dhrystone/BEMSH/MONSYS, DMIPS.
- `docs/cdc-verification.md` — политика CDC Tang video/UI, lint, результаты
  stress.
- `docs/pnr-flow.md` — harness OSS P&R Tang, строки устройств, smoke-измерения.
- `docs/verilator.md` — full-RTL иерархический Verilator и история блокеров.
- `docs/multijob-runner.md` — последовательный пакетный runner фазы 0.
- `docs/rtl-status.md` — слои RTL/hosted/симуляции, экспорт, lint, generic
  синтез, гейт mapped/STA, квалификация KR1554.
- `docs/status.md` — живой снапшот доказательств, свёрнут в §0.
- `docs/hybrid-media-dpi.md` — hybrid путь C++ media DPI, свёрнут в §5.2.
