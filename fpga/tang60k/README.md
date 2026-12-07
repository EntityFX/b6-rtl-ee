# БЭСМ-6 на Sipeed Tang Mega 60K Dock

Плата: **Sipeed Tang Mega 60K Dock**, Gowin **GW5AT-LV60PG484A** (Arora V),
номер детали в OSS chipdb: `GW5AT-LV60PG484AC1/I0`, корпус `PBGA484A`.

Этот профиль использует общий топ SoC БЭСМ-6 для Tang и намеренно собирается
**только с 32K**.  Он не дублирует RTL: `besm6_tang60k_top` — тонкая
board-обёртка вокруг `besm6_tang138k_top`.

## 1. Ресурсы устройства

| Ресурс | GW5AT-60B |
|---|---:|
| LUT4 | **59 904** |
| DFF | **59 904** |
| BSRAM | **118 блоков** (2,124 Kbit) |
| DSP / умножитель 18x18 | **118** (вендор; OSS chipdb их не показывает) |
| PLL | **8** (вендор; OSS chipdb показывает 3 PLLA) |
| IOB | **308** |
| DDR3 | **512 MiB** |
| HDMI/DVI | **1x TX/RX** |
| USB3 | CH569 (device, а не host) |
| SD | 1x SDIO/MMC или SPI |
| Пользовательские клавиши | 3 + reconfig |

Строки LUT/BSRAM/IOB — счётчики OSS chipdb; строки DSP/PLL/DDR3/HDMI — из вики
Sipeed, и это не результаты fit.  Устройство 60K — примерно 43 % бюджета
LUT/FF от 138K и около 35 % его BSRAM.  Приведённые ниже счётчики слов BSRAM
(96 / 192 / 384) — измерения отображения `synth_gowin -family gw5a` для текущего
`besm6_mem_bsram`, а не результаты размещения/fit.

### 1.1. Монитор, HDMI и клавиатура

Dock 60K и 138K используют одну и ту же dockboard (`TANG MEGA NEO`).  TMDS-пины
**HDMI/DVI TX** из примера Sipeed `cam_dvi` (`NEO_DOCK.cst`):

| Сигнал | Пины |
|---|---|
| `tmds_d_p_0[0]` | J14, H14 |
| `tmds_d_p_0[1]` | J15, H15 |
| `tmds_d_p_0[2]` | K17, J17 |
| `tmds_clk_p_0` | G15, G16 |
| `hpd_en` | K13 |

Демо Sipeed `cam_dvi` выдаёт TMDS 720p60/30 с помощью **Gowin DVI TX IP**
(`DVI_TX_Top.v`) и TMDS PLL; это поток с вендорским IP, а не drop-in для OSS
`nextpnr`.  Демо 60K также требует установки Gowin `VCCX` в 1.8 V.  Пример
Sipeed — CC BY-SA 4.0; сгенерированные источники DVI TX/TMDS PLL тоже могут
содержать условия Gowin IP, поэтому проверьте лицензирование, прежде чем
импортировать их в этот MIT-репозиторий.

Теперь в этом репозитории есть опциональная обёртка **HDMI/DVI TX 640×480@60**
(`sv/rtl/video/besm6_hdmi_tx.sv`, `sv/rtl/video/besm6_tmds_encoder.sv`) с
переносимым TMDS-кодером и PHY Gowin `OSER10`/`ELVDS_OBUF` за `PHY_IMPL=1`.
По умолчанию `PHY_IMPL=0` притягивает выходы TMDS к низкому уровню.  Обёртка
**не проверена на плате**, и контроллера видеотайминга по-прежнему нет:
вызывающий код подаёт `pclk`, `rgb`, `hsync`, `vsync`, `de`.  Таблицу пинов,
тактирование, VCCX/HPD, лицензирование и путь интеграции Gowin-EDA против OSS
см. в [`docs/hdmi-tx.md`](../../docs/boards.md).  Ограничения TMDS/HPD Dock — в
`tang60k_hdmi.cst`.

**Клавиатура:** на Dock нет PS/2 и нет порта USB host.  Порт USB3 — это CH569
device; отладочный порт USB-C — JTAG/UART.  Практические варианты:

1. **UART-терминал** на ПК через встроенный USB-JTAG/UART (проще всего).
2. **Клавиатура PS/2** на PMOD/2x20P с преобразователем уровней или адаптером
   USB-to-PS/2; добавьте в дизайн приёмник PS/2.
3. **USB-клавиатура** через адаптер USB-to-PS/2; нативного контроллера USB host
   на этом Dock нет.

Три пользовательские клавиши могут переключать видеостранцы (АЦПУ / терминал /
debug) без клавиатуры.

Слитое ядро текстового видео/UI (`besm6_video_text`) занимает **5 312 LUT +
11 BSRAM** в полном режиме и **3 849 LUT + 5 BSRAM** при `COMPACT_PAGES=1`.  На
60K компактное видео даёт **96 main + 5 video + 3 SD = 104/118 BSRAM** (14
свободны); полный режим — 110/118.  Помещается ли видео, всё равно решает fit
полного SoC; безопасная цель — 138K (340 BSRAM).

Топ 60K теперь инстанцирует связку видео/UI с `VIDEO_COMPACT=1` и тактирует и
домен SoC, и пиксельный домен от `besm6_tang_clock`.  Stub по умолчанию
`PLL_IMPL=0` делит осциллятор 50 MHz на V22 на 2, давая 25 MHz; это не точный
такт VGA 25.175 MHz, а 5x-такт HDMI недоступен.  О PLL-seam, политике CDC и
полярности сброса см. [`docs/tang-video-ui.md`](../../docs/tang-video-ui.md).

Приёмник PS/2, селектор страниц и маппер клавиш UART-терминала описаны в
[`docs/keyboard-input.md`](../../docs/keyboard-input.md) и теперь подключены к
этому board-топу через `besm6_tang_video_ui` / `besm6_tang_input`.  Реальные
расположения пользовательских клавиш — в [`tang60k_dock.cst`](tang60k_dock.cst):
`key_i[0]`=AB13, `key_i[1]`=Y12, AA13=`dock_rst_n_i` (сброс активным низким
уровнем).  `key_i[2]`/home на Dock отдельно не отображена; при необходимости
добавьте клавишу на PMOD.  Пины PS/2 не назначены, потому что карту PMOD/2x20P
нужно брать из схемы Dock.  На плате нет USB host, поэтому USB-клавиатуре нужен
адаптер USB-to-PS/2.  Ввод с встроенной клавиатуры не заявляется.

## 2. Архитектура памяти

| Область | Backend | Помещается? |
|---|---|---|
| main 32K × 48 (1.5 Mbit) | on-chip BSRAM, **96 SP-блоков** (измеренное отображение) | **да, ~81 % BSRAM** |
| main 64K × 48 (3.0 Mbit) | on-chip BSRAM, **192 блока** | **нет** (118 блоков) |
| main 128K × 48 (6.29 Mbit) | DDR3 / внешняя SRAM | **не on-chip** (384 блока) |
| барабаны 0..23 (24 × 32K слов, 4.72 MB) | **SD store по умолчанию** (`DRUM_ON_SD=1`); DDR3 seam опционален | да (ёмкость SD); в BSRAM не помещается |
| ленты/диски (плотные образы) | SD SPI store | да, ёмкость SD |
| кэш страницы SD (1024 × 48) | **3 SPX9** (BSRAM с одним портом записи; измерено `synth_gowin`) | да |

`synth_gowin -family gw5a -top besm6_media_sd_store` отображает кэш страниц в
**3 SPX9** ровно с **одним портом записи памяти**.  Этот прогон включает весь SD
store плюс `besm6_sd_spi` и 4096-битные буферы секторов, поэтому его модульные
итоги — 19 481 LUT1–4 + 2 557 MUX2_LUT5–8, 12 720 DFFCE + 20 DFFPE, 249 ALU;
это счётчики отображения, а не результат fit или тайминга.

`besm6_tang60k_top` фиксирует `MEM_PROFILE=0`, `DRUM_BSRAM_BANKS=0`,
`DRUM_ON_SD=1` и `PIPE_CORE=1`:

- основная память 32K — on-chip BSRAM;
- выбрано **pipeline-ядро** (`besm6_cpu_top_pipe`, CPI 2.9194); `PIPE_CORE=0`
  возвращает golden-ядро (CPI 4.190) для сравнения;
- барабаны, ленты и диски живут в плотном media store на SD; образ SD покрывает
  диапазон барабанов 4.72 MB, а кэш страниц на 1024 слова ограничивает цену
  смены страницы в 12 секторов;
- банк барабана **не** отображается в BSRAM (одному банку на 32K слов
  потребовалось бы ещё 96 блоков, что не помещается рядом с 32K main);
- `DRUM_ON_SD=0` вместо этого выбирает `besm6_drum_store` (на 60K не помещается
  ни один банк BSRAM; word-интерфейс зарезервирован под будущий контроллер
  DDR3).

Разделение media реализует `besm6_media_router`: без `DRUM_ON_SD`
`addr < 0xC0000` идёт в backend барабанов, а `addr >= 0xC0000` — в плотный
дисковый store на SD.  При значении 60K по умолчанию `DRUM_ON_SD=1` вся карта
(включая барабаны) идёт на SD.

Обёртка 60K также задаёт по умолчанию `MEDIA_SD_BASE_SECTOR = 24576` (12 MiB),
оставляя LBA 0..24575 свободными для образа FAT/меню, описанного в
[`docs/dub-loader.md`](../../docs/dub-loader.md).  Установите 0 для прежнего
образа карты только с media.

`besm6_tang60k_top` также задаёт по умолчанию **`SD_MENU = 1`**.  Это
подключает слитый загрузчик FAT/`.JOB` через `besm6_tang_sd_menu`:

- инициализация SD -> скан FAT -> меню UART-терминала (`F1`/`F2`/`F3` — выбор,
  `Enter` — загрузка, `R` — повторный скан) -> выбранный `.JOB` в барабан media
  1 (`0x008000`) -> flush -> карта передаётся `besm6_media_sd_store` -> повторная
  инициализация -> освобождённый SoC;
- физический USB-JTAG/UART принадлежит меню до передачи; hosted SoC удерживается
  в сбросе, а затем забирает тот же UART;
- пока меню активно, LED6 показывает `menu_ready`, а LED7 — `menu_error`; после
  передачи они возвращаются к halt/trap и MMU-fault;
- изменения пинов/CST не требуются.  Этот режим предполагает `DRUM_ON_SD=1`
  (значение 60K по умолчанию); при `DRUM_ON_SD=0` загруженный образ барабана жил
  бы в SD store, но чтения барабана шли бы в `besm6_drum_store`.

Установите `SD_MENU=0`, чтобы вернуть прежний путь с единственным store только
для media.  Smoke/paging в симуляции по-прежнему используют `besm6_media_stub`
независимо от этого параметра.  Путь загрузчика проверен
`tests/test_besm6_tang_sd_menu.py`; это **не** результат на реальной карте и не
fit.

## 3. Что проверено

- Icarus elaboration `besm6_tang60k_top` (обёртка 32K) с `SD_MENU=1`;
- общий boot smoke Tang (`TB_BESM6_TANG138K PASS`) со списком файлов 60K;
- тест интеграции paged-MMU (`TB_BESM6_TANG138K_PAGING PASS`);
- стенд интеграции board-обёртки SD-меню
  (`tests/test_besm6_tang_sd_menu.py`: скан FAT, UART F1+Enter, запись job в
  барабан 1, состояние owner/idle при передаче, запись/flush/чтение media после
  передачи);
- directed TB media-router/drum-store (`sv/tb/tb_besm6_media_router.sv`):
  чтение/запись банка барабана 0, ошибка отсутствующего банка и изоляция
  барабан/диск;
- OSS-инструменты принимают устройство для P&R и упаковки bitstream:
  `nextpnr-himbaechel --device GW5AT-LV60PG484AC1/I0` и
  `gowin_pack -d GW5AT-60B` (проверено на крошечном дизайне).
- **P&R только ядра pipeline** (`besm6_core_pipe_ooc`) на GW5AT-60B:
  **21.37 MHz** (beta=0.8), 24 967 LUT4 (41.7 %), 4 484 FF, 0 BSRAM,
  3 504 ALU; bitstream 17.3 MB.  **Плейсер heap по умолчанию не смог** найти
  легальное размещение; потребовался `--placer-heap-beta 0.8`.  175 нарушений
  hold/min и 11 предупреждений; экспериментальный CST, **не sign-off платы**.

## 4. Что не заявляется

- Ни Gowin fit/P&R, ни закрытия тайминга, ни board-level fmax, ни bitstream
  полного дизайна для этого профиля.
- Пока нет модульного счётчика ресурсов для новой обёртки `besm6_tang_sd_menu`
  (прогон `synth_gowin` отложен, чтобы не мешать параллельной задаче полного
  SoC).
- Нет работающего контроллера барабанов DDR3: сборка 60K по умолчанию
  маршрутизирует барабаны на SD; `besm6_drum_store` — опциональный seam
  BSRAM/поведенческой модели/контроллера барабанов.
- Нет теста на реальной SD-карте, электрического тайминга SPI или hot-plug.
- Расположения пинов в `tang60k_dock.cst` — реальные расположения Dock от
  Sipeed, но файл не проверен на плате; стандарт IO UART RX 60K, инверсия
  полярности клавиш и привязки CD/WP всё ещё требуют проверки.  См.
  [`docs/boards.md`](../../docs/boards.md).  Старый `tang60k_placeholder.cst`
  фиктивен и больше не используется шаблоном Gowin.
- Экспериментальный OSS-файл `tang60k_oss_experimental.cst` использует
  допустимые I/O-токены GW5AT-60B, но это **не** pinout Dock; он также
  использует `disable_gp_clock_routing`, поэтому его тайминг был бы оценкой, а
  не sign-off платы.

## 5. Файлы

| Файл | Назначение |
|---|---|
| `besm6_tang60k_top.sv` | board-обёртка 32K вокруг общего топа Tang |
| `besm6_tang60k.f` | список файлов синтеза (общий RTL Tang + обёртка) |
| `tang60k_dock.cst` | **реальные расположения пинов Dock** от Sipeed (не проверены на плате) |
| `tang60k_placeholder.cst` | прежние фиктивные пины; шаблоном не используются |
| `tang60k_oss_experimental.cst` | допустимые OSS I/O-токены для эксперимента с fit (не плата) |
| `tang60k_hdmi.cst` | пины TMDS/HPD Dock для опциональной обёртки HDMI |
| `hdmi_tx.f` | опциональный список файлов для `besm6_hdmi_tx` |
| `tang60k.sdc` | ограничение такта платы 50 MHz + заметка о PLL 50->33 MHz |
| `tang60k.gowin.tcl` | шаблон проекта Gowin EDA (использует `tang60k_dock.cst`) |
| `run_checks.ps1` | Icarus elaboration + boot smoke + paging (+ опционально Yosys) |

## 6. Проверки

```powershell
. C:\tools\b6-toolchain\env.ps1
pwsh -NoProfile -File fpga/tang60k/run_checks.ps1
# optional hierarchy/stat pass:
pwsh -NoProfile -File fpga/tang60k/run_checks.ps1 -Yosys
```

Путь Icarus компилирует обёртку 32K и запускает общий boot smoke Tang и тест
интеграции paged-MMU.  Путь Yosys — проверка hierarchy/stat, а не fit и не
заявка на fmax.
