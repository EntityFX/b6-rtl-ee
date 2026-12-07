# Разделение тактовых доменов для CPU 66.666 МГц

**Статус: анализ и проект, RTL не изменялся.** Документ описывает, как разделить
полную машину БЭСМ-6 на Tang GW5AST-138C на домены `clk_cpu` (66.666 МГц) и
`clk_periph` (8.333 или 16.667 МГц), где проходит шов, что происходит с памятью,
мощностью и какие есть риски. Полный 138K synthesis/P&R в рамках этой работы
**не запускался**. Никаких заявлений о fmax, timing closure, fit или битстриме
здесь нет: это проект, а не измеренный результат.

**Ветка/база:** `opt/dom66`, база `db3db08` (merge balanced-tree media catalog
scans). Все пути к RTL — относительно этой ветки.

**Короткий вывод.**

1. Логическое разделение возможно и необходимо: периферия print/media/SD/video UI
   не должна работать на 66.666 МГц, а CPU+память — должны.
2. Разделение **само по себе не даёт 66.666 МГц**. Измеренное OOC-ядро
   `besm6_core_pipe` — **20.31 МГц**; до 66.666 нужно ещё ~3.3× по ядру, и это
   отдельная программа конвейеризации.
3. В текущем OSS-флоу истинное разделение на два тактовых дерева и клок 66.666
   **не реализуемы**: chipdb GW5AST-138C даёт 1 BUFG и 0 PLL, PLLA для 66.666
   не настраивается, а nextpnr-himbaechel не умеет `create_generated_clock` /
   `set_clock_groups`. Нужен vendor Gowin EDA. В OSS можно проверить только
   логический split на 50/8.33 или 25/8.33 с clock-enable.
4. Память: 64K × 48 BSRAM + MMU физически помещаются, но текущий путь
   `besm6_bus` + `besm6_mem_controller` + BSRAM имеет 3-тактную латентность и
   4-тактный интервал выдачи, то есть ~16.7 млн слов/с на 66.666 МГц. Для
   CPI ~2 этого мало; нужен pipelined single-port интерфейс. Второй порт BSRAM
   не спасает: он удваивает число блоков (192 → 384) и не помещается в 340.

---

## 0. Измеренные исходные данные

| Метрика | Значение | Источник/класс |
|---|---:|---|
| Полная машина, routed `clk_soc` | **8.790 МГц** при цели 8.333 | measured routed, `pnr-20261207-180959` |
| Ограничитель полной машины | **531-ячейковая цепь** print/media | measured routed |
| Ядро `besm6_core_pipe_ooc`, GW5AST-138C | **20.31 МГц** (24 967 LUT4, 4 484 DFF, 0 BSRAM) | measured OOC P&R |
| BSRAM полной машины | **235 / 340 (69.1 %)** | measured routed |
| Основная память 64K × 48 | **192 × SP** | measured mapping |
| Тактирование платы | V22 = **50 МГц** | board |
| Целевой CPU | **66.666 МГц** = 50 × 4/3 (PLLA IDIV=2, MDIV=32, ODIV=12) | расчёт, требует vendor PLLA |
| Пиксельный домен | 25.000 МГц (50/2; PLLA ODIV=32) | board/profile |
| OSS chipdb | **1 BUFG, 0 PLL, нет CLKDIV2** | measured probe |
| OSS STA | только `create_clock`; нет generated clocks/clock groups | docs/cdc-register.md |

Реальный GW5AST-138C имеет 16 глобальных клоков и 12 PLL; ограничение
«1 BUFG / 0 PLL» — это OSS chipdb, а не кремний. Поэтому vendor Gowin EDA
обязателен для истинного split, но не потому, что FPGA этого не умеет.

Отсюда сразу видны две разные проблемы:

* **Полная машина**: 8.79 → 66.67 — это 7.6× по периоду; периферийная цепь 531
  ячейка — главный виновник, её надо вынести в медленный домен.
* **CPU-ядро**: 20.31 → 66.67 — это 3.3×; вынос периферии **не меняет** ядро.
  Это отдельная работа (конвейер, FPU, ALU/shifter/address unit).

---

## 1. Разбиение по доменам

### 1.1 Целевые домены

| Домен | Частота | Источник в vendor EDA | Что в нём |
|---|---:|---|---|
| `clk_cpu` | **66.666 МГц** | PLLA CLKOUT, ODIV=12, BUFG/HCLK | CPU, MMU, bus, memory controller, основная BSRAM, boot, supervisor, IRQ, service arbiter, CPU-side bridge |
| `clk_periph` | **8.333 МГц** (или 16.667) | PLLA CLKOUT, ODIV=96 (или 48), BUFG/HCLK | print/media/math/RTC, media router/store, SD menu/loader/store, periph bridge, UART, timer, startup CSR, video UI (SoC-сторона), input frontend |
| `clk_pix` | **25.000 МГц** | PLLA CLKOUT, ODIV=32, BUFG/HCLK | текстовое видео, framebuffer, font ROM, VGA/HDMI |
| `clk_50m` | 50 МГц | вход V22 | опора PLL, reset-синхронизаторы |

Все три выхода PLLA получены из одного VCO 800 МГц, поэтому формально они
синхронны и кратны. Конкретные ODIV (96/48/32) и число физических выходов
PLLA надо проверить в Gowin IP Core Generator; если ODIV=96 вне диапазона,
периферийный клок получается вторым делителем/вторым PLL, а не тем же
выходом. Здесь приведена арифметика от VCO, а не подтверждённая конфигурация
IP. OSS STA фазовое соотношение всё
равно не выражает; в проекте используется toggle/bundled-data CDC, который не
зависит от фазы. Это делает дизайн устойчивым и к vendor-EDA, и к
OSS-заглушке.

### 1.2 CPU-домен: модули и файлы

| Модуль | Файл | Почему здесь |
|---|---|---|
| `besm6_cpu_top_pipe` (или `besm6_cpu_top`) | `sv/rtl/cpu/besm6_cpu_top_pipe.sv`, `.../besm6_cpu_top.sv` | ядро; 66.666 — цель |
| `besm6_core_pipe`, `besm6_core`, `besm6_fetch_fifo`, `besm6_pipe_*`, `besm6_decoder`, `besm6_alu`, `besm6_address_unit`, `besm6_arch_regs`, `besm6_control`, `besm6_fpu*` | `sv/rtl/cpu/` | datapath/control ядра |
| `besm6_mmu_paged` × 2 | `sv/rtl/soc/besm6_mmu_paged.sv` | трансляция в адресном пути; PTE/RZ — регистры, не BSRAM |
| `besm6_bus` | `sv/rtl/soc/besm6_bus.sv` | арбитраж fetch/data/service; один outstanding |
| `besm6_mem_controller` | `sv/rtl/soc/besm6_mem_controller.sv` | очередь записей, forwarding, FSM памяти |
| `besm6_mem_bsram` | `sv/rtl/soc/besm6_mem_bsram.sv` | основная 64K × 48 BSRAM |
| `besm6_mem_debug_mux` | `sv/rtl/soc/besm6_mem_debug_mux.sv` | debug-чтение в idle-циклы CPU |
| `besm6_boot_rom`, `besm6_boot_copy` | `sv/rtl/soc/besm6_boot_rom.sv`, `.../besm6_boot_copy.sv` | cold boot и копирование в основную память |
| `besm6_supervisor` | `sv/rtl/soc/besm6_supervisor.sv` | политика privileged/profile, привязана к `xc_req` CPU |
| `besm6_irq_ctrl` | `sv/rtl/soc/besm6_irq_ctrl.sv` | pending/mask/vector CPU; вход IRQ синхронизируется |
| `besm6_service_arbiter` | `sv/rtl/services/besm6_service_arbiter.sv` | арбитраж boot / remote service / external DMA |
| новый `besm6_domain_bridge` (CPU side) | `sv/rtl/common/besm6_domain_bridge.sv` | шов к периферии |
| `besm6_reset_sync` (копия для CPU) | `sv/rtl/platform/besm6_tang_clock.sv` | сброс домена |

### 1.3 Периферийный домен: модули и файлы

| Модуль | Файл | Почему здесь |
|---|---|---|
| `besm6_xc_wrapper` | `sv/rtl/services/besm6_xc_wrapper.sv` | hosted services: `besm6_math`, `besm6_print`, `besm6_media`, `besm6_rtc`, `besm6_service_dispatch`; главный медленный узел |
| `besm6_media_router` | `sv/rtl/services/besm6_media_router.sv` | делит drum/disk; локально к media store |
| `besm6_media_sd_store` | `sv/rtl/storage/besm6_media_sd_store.sv` | SD-образ, page cache BSRAM |
| `besm6_drum_store` (если `DRUM_ON_SD=0`) | `sv/rtl/storage/besm6_drum_store.sv` | BSRAM-заглушка барабанов |
| `besm6_tang_sd_menu` | `sv/rtl/platform/besm6_tang_sd_menu.sv` | FAT/меню/загрузка .JOB; держит UART и SD до handover |
| `besm6_sd_spi`, `besm6_sd_spi_stream`, `besm6_sd_sector_buf`, `besm6_sd_catalog`, `besm6_sd_arbiter`, `besm6_sd_loader_top` | `sv/rtl/storage/` | SD-транспорт и загрузчик |
| `besm6_fat_dir_reader`, `besm6_fat_file_stream`, `besm6_file_list`, `besm6_job_image_loader` | `sv/rtl/storage/` | FAT/файлы/образ задания |
| `besm6_periph_bridge` | `sv/rtl/soc/besm6_periph_bridge.sv` | CSR/MMIO, UART/timer окна, supervisor/IRQ CSR |
| `besm6_guest_mmio` | `sv/rtl/soc/besm6_guest_mmio.sv` | арбитраж `sys_*` и guest `*77`; оба локальны в periph |
| `besm6_uart` | `sv/rtl/soc/besm6_uart.sv` | UART; делитель от `CLK_PERIPH_HZ` |
| `besm6_timer` | `sv/rtl/soc/besm6_timer.sv` | таймер; счёт от `CLK_PERIPH_HZ` |
| `besm6_rtc` | `sv/rtl/soc/besm6_rtc.sv` (внутри wrapper) | 10 Гц от `CLK_PERIPH_HZ` |
| `besm6_tang_video_ui` (SoC-сторона) | `sv/rtl/video/besm6_tang_video_ui.sv` | клавиши/PS2/UART-приём, статус, меню, debug-страница; пиксельная сторона остаётся в `clk_pix` |
| `besm6_input_frontend`, `besm6_ps2_rx`, `besm6_uart_key`, `besm6_ui_keys`, `besm6_tang_input` | `sv/rtl/input/` | ввод; все тайминги от `CLK_PERIPH_HZ` |
| startup `sys_*` sequencer | `sv/rtl/platform/besm6_tang138k_soc.svh` | программирует UART baud; не нужен CPU-домен |
| `besm6_reset_sync` (копия для periph) | `sv/rtl/platform/besm6_tang_clock.sv` | сброс домена |

### 1.4 Пиксельный домен (не меняется)

`besm6_tang_video_ui` (сторона `vid_clk_i`), `besm6_video_text`,
`besm6_font5x10`/`besm6_font8x16`, framebuffer/page RAM BSRAM,
`besm6_vga_444`, `besm6_hdmi_tx`, `besm6_tmds_encoder` — остаются на
`clk_pix` 25.000 МГц. Внутри `besm6_tang_video_ui` уже есть
`besm6_cdc_char_fifo` и `besm6_cdc_bundle`; после split источником для них
становится periph-домен, а не CPU. Это не добавляет нового пиксельного домена.

### 1.5 Как не сломать существующую машину

`besm6_soc_complete_top` и `besm6_tang138k_top` **не переписываются на месте**.
Предлагается добавить рядом:

* `sv/rtl/soc/besm6_soc_cpu_domain.sv` — CPU, MMU, bus, memory controller,
  boot, supervisor, IRQ, service arbiter;
* `sv/rtl/soc/besm6_soc_periph_domain.sv` — `xc_wrapper`, periph bridge,
  guest MMIO, UART, timer, startup CSR;
* `sv/rtl/common/besm6_domain_bridge.sv` — мост;
* `sv/rtl/platform/besm6_tang138k_split_top.sv` — платформенный top с PLL,
  памятью, media, SD, video и мостами.

Старые `besm6_soc_complete_top` / `besm6_tang138k_top` остаются для профиля
8.333 МГц и для сравнения. Новый top включается параметром
`DOMAIN_SPLIT=1`; при `DOMAIN_SPLIT=0` мост прозрачен и вся машина тактуется
одним клоком — это первый этап проверки.

### 1.6 Почему граница проходит именно здесь

* Всё, что имеет длинную комбинационную цепь и не влияет на такт CPU
  (print/media math FSM, SD SPI, FAT, видеоформатирование), уходит в periph.
* Всё, что должно быть в адресном пути CPU (MMU, bus, memory controller,
  BSRAM), остаётся в CPU.
* `besm6_xc_wrapper` — естественная граница: у него уже есть один
  мультиплексированный порт `mem_req/mem_ready` и один поток `char_o/char_we_o`.
  Не нужно разрезать сервисы по отдельности.
* `besm6_periph_bridge` и `besm6_guest_mmio` уже образуют один slave-порт; их
  естественно держать вместе с `xc_wrapper`, чтобы `*77` MMIO не пересекал
  границу.
* `besm6_mem_debug_mux` остаётся в CPU, потому что он разделяет единственный
  порт основной BSRAM; видео получает debug-чтение через отдельный CDC.

---

## 2. Точный RTL-шов и мост

### 2.1 Где стоит мост

Мост стоит между **периферийным мастером** (`besm6_xc_wrapper.mem_req_o`) и
**служебным портом** `besm6_bus.service_*` (через `besm6_service_arbiter`).
Это единственный путь, по которому периферия читает/пишет основную память.

```
CPU domain (clk_cpu)                         Periph domain (clk_periph)
+-----------------------------+              +-----------------------------+
| CPU -> MMU -> besm6_bus     |              | besm6_xc_wrapper            |
|   fetch/data/service        |              |   print/media/math/rtc      |
|        |                    |              |        |                    |
|   mem_controller            |              |   mem_req/mem_ready         |
|        |                    |              |        |                    |
|   BSRAM 64K x 48            |              |   media_mem_* -> SD store   |
|                             |              |   char_* -> video UI        |
|   service_arbiter <---------+-- bridge ----+-- periph-side master        |
|   boot_copy / ext_dma       |  (svc chan)  |                             |
|                             |              |   periph_bridge/guest_mmio  |
|   irq_ctrl <----------------+-- bridge ----+-- timer/UART IRQ            |
|                             |  (irq/ctrl)  |                             |
|   mmu_paged <---------------+-- bridge ----+-- PTE/RP/RZ CSR (optional)  |
|   mem_debug_mux <-----------+-- bridge ----+-- video debug read          |
+-----------------------------+              +-----------------------------+
```

Для общности мост делается **двунаправленным**, двумя независимыми каналами:

* **`svc`**: periph master → CPU slave (главный канал; `xc_wrapper` → основная
  память).
* **`csr`**: CPU master → periph slave (опционально: startup `sys_*`, если его
  оставить в CPU, будущий CPU MMIO, внешний DMA). В плате 138K startup
  sequencer переносится в periph, поэтому `csr` в базовой сборке не используется,
  но интерфейс сохраняется.

Каждый канал — один outstanding, 24-битный адрес слова, 48-битные данные,
6-битный `be`, 2-битный `size`, `write`, `req/ready`, `rdata/error`.

### 2.2 Протокол: bundled-data + toggle

Используется тот же принцип, что в `sv/rtl/common/besm6_cdc_bundle.sv` и
описан в `docs/cdc-register.md`:

1. Источник выставляет payload и держит его стабильным, затем переключает
   `req_toggle`.
2. Приёмник синхронизирует `req_toggle` двумя триггерами, ловит фронт,
   захватывает payload в регистр и выдаёт локальный `req` slave-порту.
3. Slave завершает `ready`; приёмник захватывает `rdata/error` и переключает
   `ack_toggle`.
4. Источник синхронизирует `ack_toggle` двумя триггерами и выдаёт
   однотактный `ready` с `rdata/error`.

Никакой комбинационной связи между доменами нет: только два toggle-бита и
удерживаемый payload. Это соответствует существующему шаблону и не требует
фазового соотношения клоков.

### 2.3 Латентность

Обозначим `T_cpu` = 15 нс, `T_periph` = 120 нс (8.333 МГц).

| Операция | Формула | Оценка при 66.67/8.33 |
|---|---|---:|
| CSR-транзакция (1 periph cycle) | `T_slave + 3·T_periph + 3·T_cpu` | ~525 нс |
| Слово основной памяти (2 CPU cycles) | `T_slave + 3·T_periph + 3·T_cpu` | ~435 нс |
| Extracode fixed overhead | `3·T_periph + 3·T_cpu` | ~405 нс |
| Debug-чтение | `T_slave + 3·T_periph + 3·T_cpu` | ~525 нс |

Это латентность, а не пропускная способность. Для print/media, где один вызов
занимает тысячи-миллионы циклов, фиксированные ~0.4 мкс несущественны. Для
math-сервиса с интенсивными обращениями к памяти мост может стать заметным;
при необходимости его можно сделать 2-ступенчатым (два outstanding) или
добавить 2-entry skid buffer, но это не первый шаг.

### 2.4 Extracode: отдельный узкий мост

`besm6_xc_wrapper` принимает `req/opcode/ea/m14/a/r/m_flat` и возвращает
`done/a/a_we/r/r_we/halt/trap/unsupported/intercept_set`. Если wrapper в
periph, нужен отдельный **`besm6_xc_cdc`**, а не шинный мост.

* CPU → periph: `req` (level), `opcode[6:0]`, `ea[14:0]`, `m14[14:0]`,
  `a[47:0]`, `r[5:0]`, `m_flat[224:0]`, `privileged`, `supervisor`,
  `supervisor_ret` (pulse, защёлкивается в source до ack), `dbg_k[14:0]`,
  `dbg_h`. Это ~300 бит payload; захватываются один раз на extracode, не
  каждый такт.
* periph → CPU: `done`, `a[47:0]`, `a_we`, `r[5:0]`, `r_we`, `halt`, `trap`,
  `unsupported`, `intercept_set`, `vector`, `vector_valid`, а также
  debug-watch поля `dbg_arm_valid/xfer/mode/watch/cont`, `dbg_arm_print`.
  ~120 бит.

Handshake 4-фазный:

```
CPU:    req=1, payload stable  --------------------------> req=0 after done_ack
Periph:        2FF sync -> capture -> dispatch -> done=1
CPU:           2FF sync done -> sample result -> done_ack (drop req)
Periph:        drop done after req=0
```

CPU уже держит `xc_req` до `xc_done`, а wrapper держит `done` до снятия `req` —
это существующий контракт, и он идеально ложится на 4-фазный CDC. Потерь
импульсов нет. Фиксированная добавка ~0.4 мкс на вызов; для `*64`/`*70`/`*71`
это ничтожно, для `*50..*56` (math) — тоже мало по сравнению с самим сервисом.

### 2.5 IRQ

`besm6_irq_ctrl` остаётся в CPU. Вход `timer_irq` из periph — это уровень,
который уже синхронизируется двумя триггерами внутри `besm6_irq_ctrl`.
Вектор `bridge_irq_vector[8:0]` — квазистатический CSR; чтобы не поймать его
в момент изменения, рекомендуется:

* оставить `irq_ctrl` единственным владельцем mask/pending/vector base в CPU;
* periph-окно IRQ в `besm6_periph_bridge` либо удалить, либо прогонять запись
  vector base через маленький `besm6_csr_cdc` (periph → CPU);
* `irq_mask_i` — вход платы/CSR, синхронизировать 2FF в CPU;
* `irq_ack_o` остаётся в CPU.

Это устраняет нынешнее дублирование: в текущем top `besm6_periph_bridge` имеет
IRQ-CSR, а `besm6_irq_ctrl` — свой mask/vector; после split дублирование стало
бы источником гонки.

То же относится к supervisor-CSR: `besm6_supervisor` остаётся в CPU, а
periph-окно supervisor в `besm6_periph_bridge` — отдельная CSR-модель. Если
гостевой `*77` должен реально менять profile/service-present CPU-супервизора,
запись надо провести через `besm6_csr_cdc`; в текущем top эти входы
статически заданы на плате и не связаны с bridge. Это существующий
интеграционный пробел, который split делает заметным.

### 2.6 MMU CSR

MMU остаётся в CPU (PTE/RZ — регистры в адресном пути). Записи PTE/RP/RZ и
статические биты `paging_enable`, `mmu_bypass`, `rom_en/base/end` приходят
либо с пинов платы, либо из periph `*77`. Сегодня это прямые входы CPU-домена,
то есть **уже латентный CDC-пробел**: асинхронные пины пишут регистры без
синхронизатора. В split это надо исправить:

* статические биты — 2FF в CPU;
* `pte_we/rp_we/rz_we` + адрес/данные — bundled-data handshake
  (`besm6_mmu_csr_cdc`), потому что это редкие, но многоразрядные записи;
* `pte_rdata_o` — квазистатическое чтение; можно отдавать в periph через
  bundle или оставить на плате.

Если на 66.666 paging не нужен (а по умолчанию `mmu_bypass_i=1` и
`paging_enable_i=0`), для первого 66.666-профиля можно собрать `PAGED_MMU=0`
или статический identity bypass. Это укорачивает путь и снимает необходимость
в CSR-мосте; paged MMU возвращается отдельным этапом.

### 2.7 Debug-память видео

`besm6_mem_debug_mux` остаётся в CPU и по-прежнему выдаёт debug-слово только в
цикле, где CPU не делает запрос. Видео (periph) выставляет
`dbg_mem_req/addr`; мост `besm6_dbg_mem_cdc` передаёт их в CPU, а `ack/rdata`
возвращает обратно. Частота низкая (страница MEMORY), потерь циклов CPU нет по
конструкции mux. Это отдельный маленький канал, не шинный мост.

### 2.8 Status bundle CPU → periph → pixel

`besm6_tang_video_ui` уже получает 575-битный bundle (`retired`, `a/y/k/h`,
`opcode`, `pte`, `m`, `pc/ea`, `r/irq/stage/c/halt/trap/...`) и отправляет его
в pixel через `besm6_cdc_bundle` не чаще 1 раза на 4096 SoC-тактов. После
переноса UI в periph:

* CPU-домен формирует снимок bundle и отправляет его в periph через
  `besm6_cdc_bundle` (rate-limit, например 1 раз на 4096 CPU-тактов — это
  ~512 periph-тактов, безопасно);
* periph-сторона `besm6_tang_video_ui` использует этот снимок как источник
  своих observability-входов и дальше отправляет его в pixel существующим
  bundle-CDC.

Двойной CDC добавляет задержку отображения, но не влияет на CPU. Снимок
`retired`/`a` и т.п. и так предназначен для индикации, а не для точной
синхронизации.

### 2.9 Reset и порядок включения

Нужны отдельные `besm6_reset_sync` на `clk_cpu` и `clk_periph`; асинхронное
срабатывание, синхронное снятие. Порядок:

1. PLL lock → сброс обоих доменов.
2. Periph выходит из сброса первым: UART, timer, SD menu, video UI, periph
   bridge, startup CSR.
3. Если `SD_MENU=1`, menu loader работает в periph и держит CPU в сбросе до
   `sd_menu_done`.
4. `menu_done` синхронизируется 2FF в CPU; `cpu_rst = rst_cpu_sync |
   ~menu_done_sync`. CPU стартует, выполняет boot ROM/copy в основную память
   (это всё в CPU-домене).
5. Сброс с `besm6_xc_wrapper` снимается после завершения boot copy, но не
   позже release CPU: сервисы не нужны во время boot copy, а первый
   extracode после старта не должен застать wrapper в сбросе.
6. `timer_irq` до release CPU может быть высоким; `irq_ctrl` после сброса
   поймает фронт уровня. Если pre-boot IRQ не нужен, `clear_i` от boot
   sequencer сбросит pending.

Никаких комбинационных переходов reset между доменами; только 2FF-уровни.

### 2.10 Как CPU тормозит на периферии

Важно: у БЭСМ-6 **нет memory-mapped load/store на периферию**. 15-битный
адрес CPU адресует только основную память; периферия доступна через
extracode (`*50..*56`, `*57`, `*64`, `*70`, `*71`, `*77`). Поэтому:

* обычные fetch/data CPU **не пересекают** границу и не получают
  дополнительных stall-ов;
* CPU stall на периферию — это существующее ожидание `xc_done` в
  extracode-фазе; мост добавляет к нему фиксированные ~0.4 мкс;
* `*77` MMIO (SET_ADDR/WRITE/READ) — это редкий extracode. В выбранном
  разбиении `besm6_xc_wrapper` и `besm6_guest_mmio`/`besm6_periph_bridge`
  находятся в одном periph-домене, поэтому сам MMIO не пересекает границу;
  CPU ждёт только extracode-CDC + periph dispatch + CSR, ~0.4–0.5 мкс на
  вызов;
* сервисные чтения/записи основной памяти из periph идут через
  `besm6_service_arbiter` как master 1. Fetch/data CPU имеют приоритет,
  starvation escape сохраняется. Мост держит `service_req` до получения
  `ack` от periph, но **шина занята только на саму транзакцию памяти**
  (сейчас ~4 такта: арбитраж → контроллер → BSRAM → ready), а не на весь
  round-trip. После завершения транзакции, пока ack идёт обратно в periph,
  CPU продолжает fetch/data; `service_done_q` лишь блокирует повторный
  service-запрос. Это ключевое свойство: медленный periph не блокирует CPU
  на всё время CDC-round-trip.

### 2.11 OSS-исполнимый вариант: clock enable

Истинные два клока + PLLA 66.666 в OSS не собрать (см. §5–6). Тот же
логический split можно реализовать как **один `clk_cpu` 66.666 (в OSS —
50 или 25 МГц) + `periph_ce`** (делитель на 8 или 4):

* все periph-регистры тактируются `clk_cpu`, но обновляются только при
  `periph_ce`;
* мост — тот же 4-фазный handshake, но без 2FF: periph-сторона просто
  ждёт `periph_ce`;
* BSRAM periph-домена (SD page cache, video) тактируются `clk_cpu` с
  enable; это снимает проблему «BSRAM на fabric-клоке»;
* CPU и periph синхронны, метастабильности нет; латентность ~2–3 periph-такта
  + 1–2 CPU-такта (при ÷8 это ~240–360 нс).

Это единственный вариант, который можно проверить в OSS (на 50/8.33 или
25/8.33), не дожидаясь vendor EDA. Протокол моста и разбиение модулей при
переходе к настоящим двум клокам не меняются — меняется только реализация
синхронизаторов.

---

## 3. Память: 64K × 48 BSRAM + MMU на 66.666

### 3.1 Ёмкость

| Параметр | Значение |
|---|---:|
| Слова | 65 536 |
| Ширина | 48 бит |
| Биты | 3 145 728 (3.0 Mb) |
| Блоки SP (измерено) | **192** |
| Всего BSRAM | 235 / 340 (69.1 %) |
| Свободно | 105 блоков |

Разделение доменов **не дублирует** основную память: она остаётся одна, в
CPU-домене. Мост добавляет только DFF (payload/register) и, возможно, 1–2
BSRAM на FIFO, если понадобится. Бюджет 235 → 237 из 340 остаётся с запасом.
Ёмкостной стены split не создаёт.

### 3.2 Латентность BSRAM и контроллера

`besm6_mem_bsram` — каноническая inferred single-port RAM с
зарегистрированным чтением:

* `req_i` в цикле N → `rdata_q` и `ready_q` валидны в цикле N+1;
* RTL-контракт BSRAM: **1 такт** чтения;
* `besm6_mem_controller` в `CS_IDLE` принимает запрос, только в следующем
  такте выставляет `CS_FETCH/CS_LOAD/CS_WRITE` и `mem_req_o`; `mem_ready_i`
  приходит ещё через такт. Латентность контроллера — **2 такта**, интервал
  выдачи — **3 такта**;
* `besm6_bus` добавляет ещё один такт: он регистрирует `q_addr` и переходит в
  `ST_ACTIVE` только на следующем фронте. Полный путь CPU-запрос → CPU-ready —
  **3 такта**, а следующий запрос принимается только через **4 такта**.

На 66.666 МГц (оценка по RTL; directed TB должен подтвердить точное число
тактов):

* один такт = 15 нс; BSRAM-чтение 1 такт = 15 нс;
* полный путь bus+controller+BSRAM: латентность 3 такта, интервал выдачи
  4 такта на слово → **16.7 млн слов/с**;
* только контроллер без промежуточного такта bus: латентность 2 такта,
  интервал 3 такта → **22.2 млн слов/с**;
* pipelined интерфейс, 1 слово/такт → **66.67 млн слов/с**.

То есть текущий потолок — не «ширина BSRAM», а два лишних такта вокруг неё.
Это важно: без переделки bus/controller даже 66.666-клок даст эффективную
пропускную способность памяти около 16.7 M слов/с.

То, что BSRAM-макрос физически работает на 66.666, **не доказано**: в OSS
нет timing-модели BSRAM, а vendor datasheet/STA в этом репозитории не
проверялись. RTL-контракт — 1 такт; фактическую частоту должен подтвердить
vendor-отчёт. Это отдельный gate, а не данность.

### 3.3 Пропускная способность: где реальный потолок

Верхняя оценка спроса CPU (конвейерное ядро, 48-битные слова, две 24-битные
инструкции в слове, 0.5 fetch + 1.0 operand = 1.5 слова/инструкцию):

| CPI | MIPS при 66.67 | fetch-слов/с (0.5/инстр.) | operand-слов/с (1.0/инстр.) | всего слов/с | слов/такт |
|---:|---:|---:|---:|---:|---:|
| 2.0 | 33.3 M | 16.7 M | 33.3 M | **50.0 M** | 0.75 |
| 2.5 | 26.7 M | 13.3 M | 26.7 M | **40.0 M** | 0.60 |
| 2.9 | 23.0 M | 11.5 M | 23.0 M | **34.5 M** | 0.52 |

Число слов на инструкцию — верхняя оценка; точное значение надо снять с
трассы retired/обращений к памяти. Полезнее break-even: при текущих
16.7 M слов/с максимальное `w = words/instruction` равно `16.7 / MIPS`:

| Цель | MIPS | `w_max` при 16.7 M слов/с |
|---|---:|---:|
| CPI 2.9 | 23.0 M | **0.73** |
| CPI 2.5 | 26.7 M | **0.63** |
| CPI 2.0 | 33.3 M | **0.50** |

Fetch сам по себе может давать до 0.5 слова/инструкцию (одно слово на две
инструкции). Значит:

* при CPI 2.0 текущий путь не тянет даже fetch-only, если есть хоть один
  operand;
* при CPI 2.9 остаётся запас ~0.23 слова/инструкцию на операнды — этого
  может хватить для лёгкого кода, но запаса нет;
* если реальное `w` окажется 1.2–1.5, текущий путь даст ~11–14 MIPS, а не
  23 MIPS.

Вывод: текущий путь **маргинален для CPI ~2.9 и недостаточен для CPI ~2.0**.
Чтобы 66.666-МГц CPU устойчиво не упирался в память, нужен pipelined
single-port интерфейс, принимающий 1 запрос/такт. Это не про ширину BSRAM,
а про два такта вокруг неё (bus `ST_ACTIVE` + controller `CS_IDLE`) и про
одновременную выдачу запроса/приёма ответа. Второй порт не является решением:
`besm6_mem_debug_mux` прямо документирует, что true dual-port удваивает блоки
(32K × 48: 96 → 192 DPB); для 64K это 192 → 384, что не влезает в 340.
Значит, путь один: конвейеризация одного порта (и/или небольшой
fetch-буфер/кэш).

Практический минимум для промежуточного этапа: убрать такт bus (выдавать
`mc_req` в цикле арбитража) и такт старта контроллера (комбинационный
next-state), получив 2 такта на слово = 33.3 M слов/с. Этого может хватить
для CPI ~2.9 при `w < 0.73`, но не для CPI ~2.0. Важно: «убрать такт» — не
бесплатно; путь CPU/MMU → арбитр → controller → BSRAM становится
комбинационным и может не закрыться на 15 нс. Поэтому целевой вариант —
регистровый pipeline с 2 outstanding, а не просто удаление регистра.
Полноценная цель — 1 слово/такт с 2-deep response pipeline и in-order
возвратом.

### 3.4 MMU на 66.666

`besm6_mmu_paged` — комбинационный lookup:

* `pte_q[32]` × 13 бит = 416 бит в регистрах/LUTRAM;
* чтение `pte_q[vpn]` — 32:1 mux на 13 бит;
* плюс `rz_q[vpn/8][vpn%8]`, сравнения прав, `ppn*1024 + offset`
  (умножение на 1024 — это конкатенация, но прибавить offset всё равно надо);
* запись `referenced/modified` — отдельный write-порт, не в чтении.

На 15 нс этот путь (32:1 mux + проверки + add) может не закрыться. Варианты:

1. **`MMU_PIPE=1`**: зарегистрировать `paddr` после lookup (стадия ID→EX).
   Это добавляет 1 такт к адресу, но не к каждому обращению, если CPU
   вычисляет адрес заранее; в худшем случае +1 такт на memory-операцию.
2. **`PAGED_MMU=0` / статический identity** на первый 66.666-профиль:
   `paddr = vaddr` без PTE-мукса. Это резко укорачивает путь; paged MMU
   возвращается после закрытия 66.666.
3. Разбить lookup на два такта (регистр VPN → регистр PTE → paddr), если
   нужен paging и один такт не закрывается.

PTE/RZ — регистры, не BSRAM; ёмкость не меняется. Записи PTE редкие, на
тактовую частоту не влияют.

### 3.5 Multi-cycle control и forwarding

`besm6_mem_controller` содержит:

* 8-входную очередь записей;
* комбинационный поиск newest matching entry: 8 итераций, на каждой
  16-битное сравнение адреса и 48-битный mux;
* FSM из 4 состояний;
* `page_write_protect`/`refresh` — заглушки.

На 66.666 наиболее подозрительны:

* **forwarding scan** (8 сравнений + 8:1 × 48 бит) — длинная цепь;
* **bus arbiter** (возрастные счётчики, приоритеты, 24-битный mux) — может
  потребовать регистрации grant, но это добавит пузырь на каждую транзакцию;
* **mem_addr mux** (state → fetch/data/queue) — короткий, но зависит от
  q_addr.

Рекомендации:

1. Сделать forwarding параллельным (8 компараторов + priority encoder + mux
   дерево), а не последовательным циклом.
2. Если не закрывается — добавить 1 такт только на store-to-load hit
   (load возвращается из очереди на следующем такте). Это редкий случай по
   сравнению с fetch.
3. `MC_PIPE=1`: разрешить приём нового запроса каждый такт и возврат ответа
   через фиксированную латентность (2 такта). Для этого нужен 2-deep
   in-order response pipeline и поддержка двух outstanding в bus; иначе
   «1 запрос/такт» и «latency 2» несовместимы. Это ключ к §3.3.
4. Bus arbiter оставить комбинационным на первый прогон; если STA покажет
   проблему, регистрировать grant с явным пузырём и измерить CPI.

### 3.6 Вывод по памяти

**Ответ:** 64K × 48 + MMU физически помещаются, а BSRAM-контракт — 1 такт;
но текущий bus/controller и, вероятно, MMU не выдерживают 66.666 без
pipeline. «Как есть» — нет; после pipelined bus/controller и `MMU_PIPE` —
да, при условии vendor-тайминга BSRAM.

* **Ёмкость:** 64K × 48 + MMU помещаются; split не добавляет BSRAM.
* **Латентность:** BSRAM — 1 такт по RTL; на 66.666 это 15 нс, но
  vendor-тайминг макроса не подтверждён.
* **Пропускная способность:** текущий полный путь — 16.7 M слов/с (4 такта
  на слово); без такта bus — 22.2 M; для CPI ~2 нужно 1 слово/такт, то есть
  pipelined single-port с 2 outstanding. Второй порт не помещается
  (384 > 340).
* **MMU:** комбинационный 32:1 lookup + add, вероятно, требует
  `MMU_PIPE` или identity-режима на первый 66.666-профиль.
* **Debug-порт:** `besm6_mem_debug_mux` использует только idle-циклы CPU;
  при 1 слове/такт свободных циклов меньше, поэтому страница MEMORY будет
  обновляться реже. Это не влияет на CPU и не является функциональной
  потерей.
* **Итог:** «64K BSRAM + MMU на 66.666» — **возможно после доработки
  контроллера/MMU**, но не «как есть». Без pipelining память станет
  ограничителем раньше, чем ядро.

---

## 4. Мощность и тепло

### 4.1 Что масштабируется

Динамическая мощность `P ∝ C·V²·f`. При переходе 8.333 → 66.666 это **8×**
для той логики, которая остаётся в CPU-домене. Но не для всей машины:

| Домен | Частота | Относительная динамика |
|---|---:|---:|
| `clk_cpu` (CPU, MMU, bus, mem controller, основная BSRAM) | 66.666 | **~8×** |
| `clk_periph` (print/media/SD/UART/timer/RTC/video UI) | 8.333 | ~1× |
| `clk_pix` (видео) | 25.000 | ~1× (не меняется) |
| PLL + clock tree | 800 МГц VCO / 66.666 | добавляется |

Если CPU+память — это ~40–60 % динамической мощности текущей машины, суммарный
рост при split — примерно **3.5–5.5×**, а не 8×. Если считать только CPU-домен —
8×. Точных чисел без vendor power analysis нет; это оценка порядка, не
заявление.

В **clock-enable** варианте (один 66.666-клок) clock tree работает на 66.666
для всей машины, даже если periph-логика обновляется раз в 8 тактов. Это
дороже по мощности, чем истинный split: тактовое дерево и входы FF
переключаются на полной частоте. Зато нет метастабильности и проблем с BSRAM
на fabric-клоке. Для OSS-проверки это приемлемо; для финальной платы лучше
настоящий split с отдельным медленным клоком.

### 4.2 Качественная проверка платы

Что известно:

* плата питается от 12 V DC или двух USB 5 V; в документации нет бюджета
  тока, теплового сопротивления и данных о радиаторе;
* GW5AST-138C — крупный BGA; полная машина уже занимает ~69K LUT4 и 235
  BSRAM;
* при 8.333 МГц машина работает, но измерений температуры/потребления в
  репозитории нет;
* PLL с VCO 800 МГц и клок 66.666 добавляют потребление, которого при
  8.333 не было.

Качественный вывод: 66.666 на ~70K LUT4 — это умеренная частота по
современным меркам, но плотная BGA-плата без документированного охлаждения
может упереться в тепло. **Нельзя заявлять тепловую безопасность без
измерений.** Практический порядок:

1. Снять baseline 8.333/16.667: ток по 12 V/5 V, температура корпуса/платы,
   температура после 30–60 мин работы.
2. Поставить радиатор/обдув, если температура растёт.
3. Только после этого включать 66.666 и измерять те же точки.
4. Контролировать ядровое питание и 3.3 V I/O по схеме платы; не допускать
   просадок.
5. Если температура/ток выходят за пределы — снижать periph-активность,
   вводить clock gating, возвращаться к 33.333.

Статическая/leakage-мощность примерно постоянна; с ростом температуры
leakage немного растёт. Главный вклад — динамика CPU-домена.

---

## 5. Риски и поэтапный план

### 5.1 Топ-3 риска

1. **CPU-ядро не достигает 66.666.** Измерено 20.31 МГц OOC. Split убирает
   периферийную цепь, но не меняет ядро. Нужно ~3.3× по ядру: разбиение
   EX, ALU/shifter/address unit, FPU, возможно fetch. Это самая большая и
   независимая работа. Без неё 66.666-клок будет, но CPU не будет успевать
   выполнять по такту и/или домен не закроется по таймингу.
2. **OSS-флоу не реализует истинный split и 66.666.** 1 BUFG, 0 PLL, нет
   PLLA fuse-map для GW5AST-138C, нет `create_generated_clock` /
   `set_clock_groups`; `clk_pix` уже на fabric и даёт 80 hold. Второй/третий
   большой домен в OSS не разместить. Нужен vendor Gowin EDA. В OSS
   возможен только clock-enable вариант и только на целочисленных частотах
   (50/8.33, 25/8.33), не 66.666.
3. **Память/контроллер не выдерживает 66.666.** Текущий полный путь даёт
   16.7 M слов/с (4 такта на слово); даже без такта bus — 22.2 M. Для CPI ~2
   нужно 1 слово/такт. MMU 32:1 lookup и forwarding scan могут не закрыться
   на 15 нс. Второй порт не помещается (384 > 340). Нужен pipelined
   bus/controller с 2 outstanding + MMU_PIPE.

Дополнительные риски:

* CDC-латентность и корректность (потеря IRQ/char, гонка vector base);
* BSRAM в periph-домене на fabric-клоке (OSS) — skew/hold;
* все `CLK_HZ`-константы (UART, SD, RTC, timer, video UI) должны быть
  пересчитаны на `CLK_PERIPH_HZ`;
* reset sequencing / menu handover;
* питание/тепло;
* `*77` MMIO и paged MMU CSR — новые переходы, которых сейчас нет в
  `docs/cdc-register.md`;
* внешний `ext_service_*` DMA — если используется, его домен надо
  синхронизировать или потребовать synchronous-контракт.

### 5.2 Этапы и измеримые ворота

Ни один этап не считается пройденным без отчёта. Никаких «fmax закрыт» до
vendor/routed-отчёта.

| Этап | Что делается | Ворота (измеримые) |
|---|---|---|
| **S0. База** | Зафиксировать `db3db08`, 8.333 routed, 531-цепь, 20.31 OOC | Числа воспроизводятся; RTL не менялся |
| **S1. Мост в одном домене** | Добавить `besm6_domain_bridge`, `besm6_xc_cdc`, split-обёртки; `DOMAIN_SPLIT=0` — всё на одном клоке | Симуляция boot/menu/эталонных заданий — бит-в-бит; CDC stress; нет новых unconstrained путей; latency-счётчики моста |
| **S2. Логический split, та же частота** | `DOMAIN_SPLIT=1`, CPU 8.333, periph 8.333 (clock-enable или две сети) | Те же симуляции; IRQ/char/SD не теряются; `tb_besm6_cdc_stress`; меню и job проходят |
| **S3. Periph 8.33 / CPU 16.67–33.33** | Поднять только CPU; periph оставить 8.33 | CPU-domain OOC (CPU+MMU+bus+MC+BSRAM) routed setup/hold 0 на промежуточной частоте; memory throughput test; full-machine sim |
| **S4. CPU 66.666 / periph 8.33** | Vendor PLLA (IDIV2/MDIV32/ODIV12), BUFG/HCLK, vendor STA по обоим доменам | Vendor setup+hold 0 по `clk_cpu` и `clk_periph`; routed bitstream; board boot/menu/jobs; никаких заявлений до отчёта |
| **S5. Мощность/тепло/длительный прогон** | Измерить 12 V/5 V ток, температуру, длительный job | Температура/ток в допустимых пределах; job завершается; нет ошибок SD/UART |

Для S3/S4 полезно сделать отдельный OOC-стенд `besm6_cpu_domain_ooc`:
CPU + MMU + bus + mem_controller + модель BSRAM + bridge slave. Это дешевле,
чем полная 138K, и позволяет итеративно закрывать CPU-домен. Полный 138K
P&R запускается только на S4, когда CPU-домен уже измерен.

### 5.3 Откат

Всё за параметром `DOMAIN_SPLIT`. При `DOMAIN_SPLIT=0`:

* мост прозрачен (combinational bypass, один клок);
* `besm6_xc_wrapper` и periph остаются в старом top;
* старые `besm6_soc_complete_top`/`besm6_tang138k_top` собираются как раньше;
* 8.333-машина остаётся рабочей.

Это позволяет не ломать текущую машину половиной split-а.

---

## 6. Почему единый домен 66.666 для всей машины нежизнеспособен

1. **Print/media цепь 531 ячейка.** При 8.79 МГц это ~113.8 нс. Для 66.666
   нужно 15 нс — **7.6×**. Это не «поправить один путь»: print/media — это
   data-dependent FSM, форматирование, каталоги, decimal/BCD, media lookup.
   Balanced-tree замена последовательных сканов — полезный шаг, но не 7.6×.
   Полная конвейеризация сервисов — отдельный крупный проект.
2. **SD — I/O-bound.** Быстрая фаза SPI = `CLK_HZ/4`; на 66.666 это 16.67 МГц,
   а init-делитель должен быть ~167 (для ≤400 кГц). Байтовый движок,
   sector buffer, FAT и меню имеют длинные пути; на 66.666 они не ускоряют
   карту, но добавляют риск. Wall-clock таймауты (2 с init, 60 с menu)
   выводятся из `CLK_HZ` и требуют пересчёта.
3. **UART/RTC/timer.** Это фиксированное wall-clock время. На 66.666
   делители становятся больше (UART ~579, RTC ~6.67M), потребление растёт,
   выигрыша нет. Таймер считает такты; ПО должно пересчитать масштаб.
4. **Видео.** Пиксельному тракту нужны 25 МГц; единый 66.666 не даёт
   пиксельный клок без enable. Пиксельный путь уже имеет fmax 35.96 МГц и
   80 hold на fabric; 66.666 ему не помогает. Видео UI — это UI, а не
   performance-critical.
5. **Мощность.** Единый 66.666 — это ~8× динамики всей машины, включая
   print/media/SD/video, которые не дают ускорения. Тепловой риск без
   измерений.
6. **CPU-ядро всё равно 20.31 OOC.** Даже если бы периферия закрылась на
   66.666 (что нереально), ядро всё равно не работает на 66.666 без
   конвейеризации. Единый домен не решает ни периферию, ни ядро.

Поэтому split — не оптимизация, а необходимое условие: он снимает
периферийный потолок и позволяет независимо работать над CPU-ядром и
памятью. Но он **не достаточен** для 66.666.

---

## 7. Честный итог

* **Что можно сделать:** логически разделить машину, посадить CPU+MMU+bus+
  основную BSRAM на `clk_cpu`, print/media/SD/UART/timer/RTC/video UI — на
  `clk_periph`, поставить bundled-data мост на служебный порт памяти и
  extracode, отдельные CDC для IRQ/MMU CSR/debug/status. Это конкретный,
  реализуемый проект; он не требует менять алгоритмы БЭСМ-6.
* **Что нельзя обещать:** что split сам даст 66.666. Ядро измерено на
  20.31 МГц OOC; память с текущим bus/controller даёт 16.7 M слов/с; OSS-флоу
  не умеет ни 66.666 PLL, ни два больших клок-дерева.
* **Что нужно для 66.666:** (а) vendor Gowin EDA с PLLA и несколькими
  BUFG/HCLK; (б) конвейеризация CPU-ядра ~3.3×; (в) pipelined single-port
  memory controller и, вероятно, MMU_PIPE; (г) измерение мощности/тепла.
* **Что делать первым:** S1–S2 (мост и split в одном домене/clock-enable),
  потому что это можно проверить в OSS и это не ломает 8.333-машину. Затем
  S3 (промежуточные частоты CPU) и только потом S4 (66.666 vendor).

---

## Приложение A. Эскиз интерфейса моста

Ниже — эскиз, не готовый RTL. Он показывает контракт; реализация должна
переиспользовать `besm6_cdc_bundle`-подобный toggle и существующие
`req/ready` соглашения `besm6_bus`.

```systemverilog
// Один канал. Для двунаправленного моста инстанцируется дважды.
module besm6_bus_cdc #(
  parameter int AW = 24,
  parameter int DW = 48,
  parameter int BW = 6,
  parameter int SW = 2
) (
  // Source domain.
  input  logic          src_clk,
  input  logic          src_rst,
  input  logic          src_req,     // level, payload stable until src_ready
  input  logic          src_write,
  input  logic [AW-1:0] src_addr,
  input  logic [DW-1:0] src_wdata,
  input  logic [BW-1:0] src_be,
  input  logic [SW-1:0] src_size,
  output logic          src_ready,   // one-cycle completion pulse
  output logic [DW-1:0] src_rdata,
  output logic          src_error,
  output logic          src_busy,    // blocks re-issue until ack

  // Destination domain.
  input  logic          dst_clk,
  input  logic          dst_rst,
  output logic          dst_req,     // level to local slave
  output logic          dst_write,
  output logic [AW-1:0] dst_addr,
  output logic [DW-1:0] dst_wdata,
  output logic [BW-1:0] dst_be,
  output logic [SW-1:0] dst_size,
  input  logic          dst_ready,   // one-cycle completion from local slave
  input  logic [DW-1:0] dst_rdata,
  input  logic          dst_error,
  output logic          dst_busy
);
  // src: register payload + req_toggle on src_req && !src_busy
  // dst: 2FF sync req_toggle; on change capture payload, assert dst_req
  //      until dst_ready; capture rdata/error; toggle ack_toggle
  // src: 2FF sync ack_toggle; on change assert src_ready one cycle,
  //      update src_rdata/src_error, clear src_busy
  // Both sides implement the "no re-issue until req drops" rule.
endmodule
```

Extracode-мост использует тот же принцип, но с двумя широкими payload:

```systemverilog
module besm6_xc_cdc (
  // CPU domain
  input  logic         cpu_clk, cpu_rst,
  input  logic         cpu_req,
  input  logic [6:0]   cpu_opcode,
  input  logic [14:0]  cpu_ea, cpu_m14,
  input  logic [47:0]  cpu_a,
  input  logic [5:0]   cpu_r,
  input  logic [224:0] cpu_m_flat,
  input  logic         cpu_privileged, cpu_supervisor,
  input  logic         cpu_supervisor_ret,
  input  logic [14:0]  cpu_dbg_k,
  input  logic         cpu_dbg_h,
  output logic         cpu_done,
  output logic [47:0]  cpu_a_result,
  output logic         cpu_a_we,
  output logic [5:0]   cpu_r_result,
  output logic         cpu_r_we,
  output logic         cpu_halt, cpu_trap, cpu_unsupported,
  output logic         cpu_intercept_set,
  // ... + debug-watch fields (dbg_arm_*, dbg_arm_print)
  // Periph domain
  input  logic         ph_clk, ph_rst,
  output logic         ph_req,
  output logic [6:0]   ph_opcode,
  // ... ea/m14/a/r/m_flat/privileged/supervisor/dbg_k/dbg_h
  input  logic         ph_done,
  input  logic [47:0]  ph_a_result,
  input  logic         ph_a_we,
  input  logic [5:0]   ph_r_result,
  input  logic         ph_r_we,
  input  logic         ph_halt, ph_trap, ph_unsupported,
  input  logic         ph_intercept_set
);
  // 4-phase bundled-data handshake; CPU holds req until done; wrapper holds
  // done until req drops. No pulse can be lost.
endmodule
```

## Приложение B. Новые записи в `docs/cdc-register.md`

После реализации split регистр должен пополниться как минимум этими
переходами (нумерация продолжает существующую таблицу):

| # | Переход | Направление | Защита | Проверка |
|---|---|---|---|---|
| 12 | Служебный порт памяти `xc_wrapper.mem_*` | periph → CPU | `besm6_bus_cdc` toggle + bundled data | CDC stress, media/math jobs |
| 13 | CSR/MMIO `sys_*`/будущий CPU MMIO | CPU → periph | `besm6_bus_cdc` toggle + bundled data | periph bridge tests |
| 14 | Extracode request | CPU → periph | `besm6_xc_cdc`, 4-phase, payload held | ISA/extracode tests |
| 15 | Extracode result/done | periph → CPU | `besm6_xc_cdc`, 4-phase, payload held | ISA/extracode tests |
| 16 | Timer IRQ level | periph → CPU | 2FF level + CPU `irq_ctrl` edge latch | IRQ tests |
| 17 | IRQ vector base CSR | periph → CPU | `besm6_csr_cdc` or CPU-owned CSR | IRQ tests |
| 18 | MMU PTE/RP/RZ write bundle | periph/board → CPU | `besm6_mmu_csr_cdc`, bundled write | paging tests |
| 19 | MMU static control bits | async/board → CPU | 2FF per bit | paging tests |
| 20 | Video debug read `dbg_mem_*` | periph → CPU | `besm6_dbg_mem_cdc` toggle | video MEMORY page |
| 21 | CPU status bundle → video UI | CPU → periph | `besm6_cdc_bundle`, rate-limited | video/UI tests |
| 22 | `menu_done` / periph ready | periph → CPU | 2FF level, reset release | boot/menu tests |
| 23 | PLL lock | PLL → both | 2FF level | reset/power-up |
| 24 | External DMA `ext_service_*` (если используется) | external → CPU | CDC или synchronous contract | ext DMA tests |
| 25 | Supervisor profile/service-present CSR | periph → CPU | `besm6_csr_cdc`, quasi-static bundle | supervisor tests |

Для каждого перехода правило то же, что в существующем регистре: payload
удерживается до ack, метастабильность только на toggle/level, STA в OSS
не доказывает фазу — это проверяется симуляцией и vendor STA.
