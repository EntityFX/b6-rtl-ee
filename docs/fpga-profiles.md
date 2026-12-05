# FPGA-профили: A200T, Zynq-7020, Tang 138K, Tang 60K

Документ фиксирует четыре board-профиля BESM-6 SoC, общий параметризуемый слой
и границы доказанного. Все профили **аддитивны**: default-путь 32K
direct/identity не меняется, 13/13 hosted `.dub` остаётся функциональным
гейтом.

Main на 2026-12-05 содержит: Dock CST (`13bbfa7`), one-write-port SD page
cache (`6020092`), исправление геометрии 32×1024 (`818ef34`, `90262ed`), Tang
video/UI + keyboard (`0aca2c1`, merge `9b134bd`, в main `2760650`) и SD
loader/arbiter (`8072894`, merge `2760650`).

## 1. Общий слой

Профили переиспользуют один и тот же RTL из `sv/rtl/`, а не дублируют его:

| Блок | Файл | Параметр/роль |
|---|---|---|
| SoC top | `besm6_soc_complete_top.sv` | `MEM_WORDS`, `PHYS_ADDR_W`, `PAGED_MMU` |
| MMU (legacy) | `besm6_mmu.sv` | `PADDR_W` = 15/16/17 |
| Paged MMU | `besm6_mmu_paged.sv` | PTE/RP/RZ, page-fault, `PHYS_PAGES` |
| Memory controller | `besm6_mem_controller.sv` | `ADDR_W` = 15/16/17 |
| B-SRAM 32/64K | `besm6_mem_bsram.sv` | on-chip block RAM |
| external SRAM | `besm6_mem_extsram.sv` | 128K через дочернюю плату |
| DDR3 seam | `besm6_mem_ddr3.sv` | placeholder, требует vendor IP |
| SD SPI | `besm6_sd_spi.sv` | CMD0/8/55+ACMD41/58/16/17/24 |
| Media SD store | `besm6_media_sd_store.sv` | 6 байт/слово, page cache |
| Media router | `besm6_media_router.sv` | drums (`addr < 0xC0000`) vs SD dense disks |
| Drum store | `besm6_drum_store.sv` | DDR3 seam / full sim model / BSRAM fallback |

Ассоциативная память исторической БЭСМ-6 — это data cache, а не TLB; TLB в
профилях не строится.

## 2. Профили

| Профиль | Плата / кристалл | 32K | 64K | 128K | Paging | SD |
|---|---|---|---|---|---|---|
| **A200T** | Artix-7 XC7A200T (13.1 Mb B-SRAM) | B-SRAM | B-SRAM | B-SRAM | opt-in | PL SPI |
| **Zynq-7020** | Zynq XC7Z020 (~4.9 Mb BRAM) + ARM | BRAM | BRAM | external SRAM | opt-in | PS/ARM |
| **Tang 138K** | GW5AST-LV138PG484A (6.12 Mb B-SRAM) | B-SRAM | B-SRAM | external SRAM / DDR3 seam | opt-in | PL SPI или AE350 |
| **Tang 60K** | GW5AT-LV60PG484A (118 BSRAM ≈2.12 Mb) | B-SRAM | — | — | opt-in | PL SPI |

Ключевые ограничения ёмкости:

- **A200T:** 128К×48 = 6.29 Mb, все три профиля влезают в 13.1 Mb B-SRAM.
- **Zynq:** 128К×48 = 6.29 Mb > 4.9 Mb BRAM, поэтому 128K — external SRAM
  (PS DDR — альтернативный backend).
- **Tang:** 128К×48 = 6.29 Mb > 6.12 Mb B-SRAM; измеренный Gowin-маппинг —
  32K = **96 SP-блоков**, 64K = **192**, 128K = **384** > 340, поэтому on-chip
  массив для 128K никогда не выбирается; используется external SRAM или DDR3 seam.
- **Tang 60K:** 32К×48 = 1.5 Mb укладывается в 118 BSRAM (**96 блоков, ~81 %**);
  64К×48 = 3.0 Mb (192 блока) уже не влезает. Барабаны (24×32K слов = 4.72 MB)
  в BSRAM не помещаются; по умолчанию они на SD (`DRUM_ON_SD=1`), DDR3 seam —
  опция. 60K-профиль фиксирует `MEM_PROFILE=0`, `DRUM_BSRAM_BANKS=0`,
  `DRUM_ON_SD=1`.

Во всех профилях CPU-адрес остаётся 15-битным; MMU формирует физический
адрес 15/16/17 бит. `besm6_mem_controller` и SRAM-адаптер несут выбранную
ширину, шина zero-extend до 24 бит.

## 3. Память и media

- Main memory: 32/64/128К слов × 48 бит.
- Media: диски/ленты — SD; барабаны (0..23) по умолчанию **тоже на SD**
  (`DRUM_ON_SD=1`) — это полностью собираемая конфигурация без DDR3.
  `besm6_media_router` может делить адрес: `<0xC0000` → drum backend, иначе
  → SD; при `DRUM_ON_SD=0` используется `besm6_drum_store` (BSRAM fallback /
  будущий DDR3). Цена SD-барабанов — смена страницы = 12 секторов, latency и
  износ карты; это prototype-level, не исторический timing барабана.
- Адресация: drums 0..23 = 24×32768 слов = 786 432 слова (4.72 MB);
  диски/ленты — 4 слота × 288 зон × 1024 слова = 1 179 648 слов (7.08 MB).
- Формат: **6 байт/слово**, page = 1024 слова = **12 SD-секторов**,
  E70 sector = 256 слов = **3 SD-сектора**.
- Dirty write-back по смене страницы или `flush`.
- `besm6_media` владеет семантикой устройств; SD-backend заменяет только
  внешнюю память (`mem_rd_*`/`mem_wr_*`), не эмуляцию контроллеров.

## 4. Paging / swap

- Default: `PAGED_MMU=0`, `paging_enable_i=0`, `mmu_bypass_i=1` — direct
  physical, без PTE и fault'ов.
- Opt-in `PAGED_MMU=1`: `besm6_mmu_paged` ×2 (fetch/data), PTE 16 бит,
  `{present, modified, referenced, supervisor, x, w, r, ppn}`.
- PTE reads OR-merge между fetch/data копиями: `referenced` и `modified`
  видны вместе; записи идут в обе копии.
- Page-fault — sticky latch (`fault_cause_o`, `fault_addr_o`) до `clear_i`.
- Swap: page = 12 SD-секторов, sector = 3 SD-сектора; write-back только при
  `modified`, затем сброс бита.
- Политика swap — guest/host software: A200T — будущий контроллер, Zynq —
  ARM, Tang — AE350 (не инстанцирован). Механизм без политики.

## 5. Board-обвязка

| Профиль | Top | Каталог | Ограничения |
|---|---|---|---|
| A200T | `fpga/a200t/besm6_a200t_top.sv` | `fpga/a200t/` | XDC placeholders, Vivado Tcl не запускался |
| Zynq | `fpga/zynq/rtl/besm6_zynq_top.sv` | `fpga/zynq/` | XDC/BD recipe, PS AXI-Lite |
| Tang | `sv/rtl/besm6_tang138k_top.sv` | `fpga/tang138k/` | Dock-пины из Sipeed (`tang138k_dock.cst`), не board-tested; Gowin Tcl не запускался |
| Tang 60K | `fpga/tang60k/besm6_tang60k_top.sv` | `fpga/tang60k/` | 32K-only; Dock-пины из Sipeed (`tang60k_dock.cst`) + OSS experimental, не board-tested; Gowin Tcl не запускался |

Zynq PS-интерфейс: AXI4-Lite control `0x43C00000` (boot/status, FIFO,
каталог, `FILE_*` mailbox, memory window, PTE/RP/RZ, swap doorbell) и
AXI4-Lite media master в зарезервированную PS DDR.

## 6. Что доказано, а что нет

**Доказано (RTL/симуляция):**

- Все четыре профиля: Slang/Icarus elaboration, directed smoke, paged-remap;
- Zynq: Yosys `hierarchy -check` для 32K/64K/128K; `check -assert` на
  AXI-Lite блоках;
- A200T: directed paging TB, 64K/128K wrappers;
- Tang 138K: 4 конфигурации elaboration, boot и paging TB;
- Tang 60K: 32K wrapper elaboration, boot smoke и paging по общему Tang RTL;
- Tang tops: **pipeline core** (`PIPE_CORE=1`, CPI 2,9194) — boot smoke и
  paging PASS; golden остаётся опцией `PIPE_CORE=0`;
- SD FAT/menu `.dub` loader: host image builder + FAT16/32 + RTL
  directory/file/job loader + UART menu + shared SD arbiter + handover;
  standalone `besm6_sd_loader_top`; **15 sim tests** across
  `test_besm6_sd_loader.py` (2), `test_besm6_dub_loader.py` (8),
  `test_besm6_media_sd_store.py` (2), `test_besm6_media.py` (2),
  `test_besm6_media_router.py` (1);
- Tang video/UI + keyboard integration: `besm6_tang_video_ui` подключён в оба
  Tang top; 60K `VIDEO_COMPACT=1`, 138K full video; **34 sim tests** across
  `test_besm6_tang_video_ui.py` (7), `test_besm6_video_text.py` (10),
  `test_besm6_keyboard.py` (10), `test_besm6_hdmi_tx.py` (3),
  `test_besm6_area_config.py` (4);
- Tang 60K/138K `run_checks.ps1`: elaboration (60K — 32K; 138K —
  32K/64K/128K), boot smoke и paging PASS;
- Dock CST: реальные локации пинов Sipeed для 60K/138K; tiny-design
  `nextpnr-himbaechel` parse/pack/place/route проходит, **не board-tested**;
- one-write-port SD page cache: 1024×48 → **3 SPX9**; 2 теста
  `test_besm6_media_sd_store.py`;
- keyboard input RTL: PS/2 RX + UART terminal + 3 user keys; **10 sim tests**
  (`tests/test_besm6_keyboard.py`);
- text video/UI core: 80×30, font 8×16, 640×480, АЦПУ/Терминал/Debug,
  status/debug; full **5 312 LUT + 11 BSRAM**, compact **3 849 LUT + 5 BSRAM**;
  **10 sim tests** (`tests/test_besm6_video_text.py`);
- video/UI integration mapping: compact **4 774 LUT + 5 DPX9B**, full
  **5 994 LUT + 9 DPX9B**; это другой scope, не складывать с core;
- media router/drum store: directed TB (bank 0, absent-bank error,
  drum/disk isolation);
- Gowin BSRAM mapping: 32K = 96 SP, 64K = 192, 128K = 384;
  regression `tests/test_besm6_bsram_gowin.py`;
- OSS-инструменты принимают оба Tang-кристалла: `nextpnr-himbaechel`
  (`GW5AST-138C`, `GW5AT-60B`) и `gowin_pack` (bitstream на tiny-дизайне);
- shared paged MMU: 147 checks; unit/suite тесты зелёные.

**Измеренная частота:** только ECP5-85F (block-level OOC harness):
baseline FPU — **7,65 МГц**; 2-stage FPU fast path — **18,37 МГц**;
index-order fetch FIFO — **21,65 МГц** (ветка `fpu-pipeline`, `3e2cd4c`);
grouped slow FPU (DIV/PACK/UNPACK/COUNT/ANX) — **22,77 МГц** на seed 1;
seeds 1–3 дают **20,71–22,77 МГц** (медиана 22,03) — ветка
`fpu-div-pack`, `378e4fd`; WNS −13,6 нс vs 33 МГц на seed 1. 25/33 МГц не
достигнуты; после grouped slow path критический путь — по-прежнему
EX hazard/flush/redirect-конус, не FPU. На обеих ветках — **13/13 hosted
`.dub`**. OSS nextpnr на **GW5AST-138C** дал **pipeline-core OOC**
**20,31 МГц** (`besm6_core_pipe_ooc`; 24 967 LUT4, 4 484 FF, 0 BSRAM;
экспериментальный CST, hold/timing warnings) — это **не** board top и не
board sign-off. Board top по умолчанию использует pipeline core
(`PIPE_CORE=1`, CPI 2,9194); golden `besm6_core` (CPI 4,190) — опция. Его
full-SoC fmax не измерен. На **GW5AT-60B** pipeline-core OOC дал
**21,37 МГц** (beta=0.8; default placer failed; 24 967 LUT4 = 41,7 %).
Full-SoC LUT/BSRAM/fmax **не измерены**: full-Tang synth stalls, отдельный
SoC-datapath synth ещё идёт и JSON не получен. Полный fit **GW5AT-60B** и
board-level fmax для A200T/Zynq/Tang не измерены; ASIC и 77 МГц — тоже.

Схемы профилей — [`architecture-diagrams.md`](architecture-diagrams.md) §4–6.

**Не доказано:**

- Hosted `.dub` через SoC top с pipeline не прогнан: `besm6_cpu_top_pipe`
  зануляет `xc_return_k/h`, `ea`, `xc_privileged` (M4b2); 13/13 pipeline —
  это `besm6_machine`, не board top.
- SD-загрузчик: RTL wrapper + arbiter + UART menu + handover проверены в
  симуляции, но **не подключены** к Tang top; нет реальной карты/платы;
  полный цикл «FAT → выбрать job → загрузить → MONSYS» не прогнан;
  интеграционный TB покрывает только sector 0 загруженной страницы.
- Monitor/keyboard: text video/UI и PS/2/UART keys интегрированы в Tang tops
  (RTL/симуляция), TMDS/HPD пины известны (J14/H14, J15/H15, K17/J17,
  G15/G16, HPD K13), но нет PLL/HDMI PHY, монитора, реальной клавиатуры и
  board test; PS/2 и USB-host на Dock отсутствуют — только UART-терминал или
  PS/2 через адаптер/PMOD.
- Video: PHY/монитора нет; BSRAM-бюджет 60K — compact 5 + 96 main + 3 SD =
  **104/118** (14 свободно), full 11 BSRAM = **110/118**; это budget, не fit;
  на 138K (340 BSRAM) — с запасом.
- Full-SoC LUT/BSRAM/fmax **не измерены**: full-Tang synth stalls; отдельный
  SoC-datapath synth ещё идёт, JSON не получен.
- Native OS boot и multiprogramming остаются blocked/not claimed.

- Нет Vivado / Gowin EDA / Petalinux → нет fit, utilization, STA, fmax,
  bitstream **полного дизайна** для A200T/Zynq/Tang 138K/Tang 60K.
- Tang 60K: только 32K main; 64K/128K и BSRAM-барабаны не влезают.
- Tang DDR3 — явный non-functional seam; нужен Gowin DDR3 IP + word/burst
  bridge. `besm6_drum_store` даёт interface + sim + BSRAM fallback, но не
  рабочий DDR3-контроллер. По умолчанию барабаны идут на SD (`DRUM_ON_SD=1`).
- OSS fit GW5AST-138C — core-only, экспериментальный CST, не board sign-off;
  полный fit GW5AT-60B не прогонялся.
- 128K external SRAM требует дочернюю плату и реальный pinout.
- SD SPI проверен только в симуляции; реальная карта, электрика, hot-plug
  не проверены.
- XDC — placeholders; Tang Dock CST — реальные локации пинов из Sipeed, но
  без board-tested fit/электрики (см. `docs/dock-pinout.md`).
- Нет native OS swap handler и end-to-end E70 swap; нет native MONSYS
  boot/multiprogramming.

## 7. Ресурсный учёт: measured / estimate / not claimed

Только mapping-счётчики; это **не** fit, **не** P&R и **не** fmax. Строки —
разные scope, их нельзя складывать.

| Scope | LUT | FF/DFF | BSRAM | fmax | Класс |
|---|---:|---:|---:|---:|---|
| `besm6_core_pipe_ooc`, GW5AT-60B | 24 967 LUT4 | 4 484 FF | 0 | **21,37 МГц** | measured (OOC P&R; beta=0.8; experimental CST; hold warnings; не board) |
| `besm6_core_pipe_ooc`, GW5AST-138C | 24 967 LUT4 | 4 484 FF | 0 | **20,31 МГц** | measured (OOC P&R; experimental CST; не board) |
| `besm6_media_sd_store` | 504 LUT4 (929 LUT1–4 всего) | 466 DFFCE + 20 DFFPE | **3 SPX9** | — | measured mapping; streaming refactor |
| `besm6_tang_video_ui`, compact | 4 774 LUT1–4 | 2 705 DFF | **5 DPX9B** | — | measured mapping |
| `besm6_tang_video_ui`, full | 5 994 LUT1–4 | 3 034 DFF | **9 DPX9B** | — | measured mapping |
| `besm6_video_text`, compact | 3 849 LUT1–4 | 760 DFF | **5 DPX9B** | — | measured mapping |
| `besm6_video_text`, full | 5 312 LUT1–4* | 1 094 DFF | **11** (3 DPX9B + 8 SDPX9B) | — | measured mapping |

\* `docs/video-text.md` после compact-рефактора даёт 5 236 LUT; исходное
измерение — 5 312. Оба — mapping; на BSRAM-бюджет не влияет.

`besm6_tang_video_ui` — интеграционная обвязка (video core + keyboard/CDC/board
glue), `besm6_video_text` — только видеоядро; это альтернативные scope, не
слагаемые. `besm6_core_pipe_ooc` — только ядро, без SoC/памяти/media/видео.

**60K BSRAM budget (арифметика, не fit):** main 96 + video compact 5 + SD 3 =
**104/118**, 14 свободно; full video 96 + 11 + 3 = **110/118**, 8 свободно.
Это не учитывает размещение BSRAM-колонок, остальную логику и timing.

| Пункт | Класс |
|---|---|
| 60B/138C core-only pipeline P&R, SD store mapping, video/UI и video core mapping, 34 + 15 tests, Tang `run_checks` | **measured / verified** |
| 60K BSRAM budget 104/118 или 110/118 | **estimate** (сумма измеренных mapping-чисел) |
| Full-SoC LUT/BSRAM/fmax | **not measured** (full-Tang synth stalls; SoC-datapath synth идёт, JSON не получен) |
| Board fmax, bitstream, PLL lock, HDMI link, monitor, real keyboard, real SD | **not claimed** |
| Native OS boot, multiprogramming | **not claimed** |

## 8. Следующий гейт

Merge уже сделан. Дальше:

1. Дождаться SoC-datapath synth (32K, `PIPE_CORE=1`, `PAGED_MMU=0`) и
   зафиксировать JSON — LUT/FF/BSRAM. Это **не fit**.
2. P&R на **GW5AST-138C** (340 BSRAM), затем на **GW5AT-60B** (118 BSRAM;
   compact video — default для 60K).
3. Только после P&R — board bring-up: PLL/clock, reset/key polarity, UART, SD,
   video/HDMI. Board claims требуют железа.

До шага 2 «полный SoC влезает / fmax / bitstream» — **not claimed**.

## 9. Связанные документы

- [`paging-swap.md`](paging-swap.md) — модель paging/swap и PTE.
- [`tang-video-ui.md`](tang-video-ui.md) — Tang video/UI, CDC, PLL seam.
- [`dub-loader.md`](dub-loader.md) — SD loader/arbiter, FAT/меню, handover.
- [`architecture-diagrams.md`](architecture-diagrams.md) — схемы SoC и плат.
- [`microarchitecture.md`](microarchitecture.md) — MMU/шина/FPU и измеренные
  CPI/area.
- [`chip-economics.md`](chip-economics.md) — платы, частота, ECP5/Sky130.
- `fpga/a200t/README.md`, `fpga/zynq/README.md`, `fpga/tang138k/README.md`,
  `fpga/tang60k/README.md` — board-специфика.
