# Слои RTL и миграция

**Дата: 2026-12-07. Статус: миграция завершена. Реализации лежат в восьми
слоях, корневые совместимые фасады удалены, а рабочие `besm6_rtl.f`,
board/synth filelist'ы, include, тесты и скрипты используют прямые слоистые
пути.**

Реализации распределены по восьми слоям, `besm6_machine.sv` — в
`sv/tb/system/`. Дерево содержит 89 `.sv`-файлов и 94 `.svh`-фрагмента;
фрагменты включаются из своих владельцев и не являются самостоятельными
модулями. Include-каталог `sv/rtl` остаётся обязательным, потому что
`include`-пути внутри RTL заданы относительно него.

Перенос проверен directed-тестами слоёв, relocation, machine-pipe,
SoC-сервисов и профилей. Board/synth сборки по-прежнему требуют собственного
прогона инструментами; структура сама по себе не доказывает fit, timing или
аппаратную работоспособность.

## Целевое дерево

```text
sv/rtl/
├── common/      # пакеты, CDC, общие примитивы
├── cpu/         # ISA, декодер, конвейер, hazard, FPU
├── soc/         # bus, MMU, память, boot, IRQ, supervisor, debug, периферия SoC
├── services/    # extracodes, xc_wrapper, math, print, media
├── storage/     # SD, FAT, loader, барабаны/диски, media backend
├── video/       # video core, шрифты, renderer, VGA/HDMI
├── input/       # PS/2, клавиши, UART-ввод
└── platform/    # board glue, clock/reset, Tang-обёртки
```

## Карта файлов

### common
`besm6_pkg.sv`, `besm6_cdc_bundle.sv`, `besm6_cdc_char_fifo.sv`,
`besm6_cdc_word_fifo.sv`.

### cpu
`besm6_alu.sv`, `besm6_address_unit.sv`, `besm6_arch_regs.sv`,
`besm6_control.sv`, `besm6_core.sv`, `besm6_core_pipe.sv`,
`besm6_cpu_top.sv`, `besm6_cpu_top_pipe.sv`, `besm6_decoder.sv`,
`besm6_fetch_fifo.sv`, `besm6_fpu.sv`, `besm6_fpu_unit.sv`,
`besm6_pipe_hazard.sv`, `besm6_pipe_if.sv`, `besm6_pipe_mem_if.sv`,
`besm6_memory_if.sv`.
`besm6_core_pipe.sv` разбит на секционные фрагменты
`cpu/besm6_core_pipe_*.svh` (decl/fetch/if_id/id/hazard/ex/mem_wb/…); они
включаются в прежнем порядке и не меняют иерархию или поведение.

### soc
`besm6_bus.sv`, `besm6_mem_controller.sv`, `besm6_mem_bsram.sv`,
`besm6_mem_ddr3.sv`, `besm6_mem_extsram.sv`, `besm6_mem_debug_mux.sv`,
`besm6_gowin_ddr3_word_bridge.sv`, `besm6_mmu.sv`, `besm6_mmu_paged.sv`,
`besm6_boot_rom.sv`, `besm6_boot_copy.sv`, `besm6_irq_ctrl.sv`,
`besm6_timer.sv`, `besm6_rtc.sv`, `besm6_supervisor.sv`,
`besm6_debug_mem.sv`, `besm6_guest_mmio.sv`, `besm6_uart.sv`,
`besm6_periph_bridge.sv`,
`soc-топы`: `besm6_soc_top.sv`, `besm6_soc_boot_top.sv`,
`besm6_soc_dram_top.sv`, `besm6_soc_full_top.sv`, `besm6_soc_mmu_top.sv`,
`besm6_soc_monsys_top.sv`, `besm6_soc_periph_top.sv`,
`besm6_soc_complete_top.sv`.
Секции `besm6_soc_complete_top` вынесены в
`soc/besm6_soc_{boot,bus,irq,supervisor,services,periph,uart,timer,cpu,paged_mmu}.svh`;
они включаются в исходном порядке.

### services
`besm6_extracode.sv`, `besm6_xc_wrapper.sv`, `besm6_math.sv`,
`besm6_print.sv`, `besm6_media.sv`, `besm6_media_router.sv`,
`besm6_service_arbiter.sv`, `besm6_service_dispatch.sv`.
`besm6_fp_core.sv` содержит отдельно вынесенный комбинаторный блок hosted math;
`besm6_math.sv` включает его через `services/besm6_fp_core.sv`, сохраняя
standalone-сборку при `-I sv/rtl`. Это структурное разделение, не оптимизация
арифметики или подтверждение FPGA timing.
Таблица CORDIC и десятичные функции вынесены в `services/math/*.svh` и
включаются внутри `besm6_math`, оставаясь в прежней области имён. Это текстовые
фрагменты, не самостоятельные модули и не границы отдельного синтеза.
Утилиты и FSM math также вынесены в `services/math/besm6_math_util_functions.svh`
и `services/math/besm6_math_fsm.svh`.
Там же лежат арифметические и elementary-функции, используемые сервисом.
Функции media вынесены в `services/media/*.svh`, print — в
`services/print/*.svh`, xc-wrapper — в `services/besm6_xc_sys_functions.svh`;
они включаются внутри своих прежних владельцев. Крупные FSM также разрезаны:
media — `besm6_media_{scan,rebuild,reidx,attach}.svh` и
`besm6_media_{e70,e71,file,scratch,find,mount}_fsm.svh`, функции —
`besm6_media_{addr,catalog,floor,lookup,slot}_functions.svh`;
print — `besm6_print_{decode,stream,numeric,finish,line}_fsm.svh` и
`besm6_print_{bcd,code,decimal}_functions.svh`;
xc-wrapper — `besm6_xc_{service_decls,state,supervisor,sys_tables,start_mux,mem_mux,mmio,fsm}.svh`.
Periph-bridge merge helpers лежат в `soc/besm6_periph_merge_functions.svh`.
`besm6_media_dpi.sv` — только simulation blackbox (hybrid), остаётся рядом с
media и явно помечается как sim-only.

### storage
`besm6_sd_spi.sv`, `besm6_sd_catalog.sv`, `besm6_sd_arbiter.sv`,
`besm6_sd_sector_buf.sv`, `besm6_sd_loader_top.sv`,
`besm6_fat_dir_reader.sv`, `besm6_fat_file_stream.sv`,
`besm6_file_list.sv`, `besm6_job_image_loader.sv`,
`besm6_media_sd_store.sv`, `besm6_drum_store.sv`, `besm6_dram_ctrl.sv`,
`besm6_dub_menu.sv` (boot/меню-сторона storage; UI-часть — в video/platform).
Потоковый SD SPI engine отдельно лежит в `storage/besm6_sd_spi_stream.sv`;
`besm6_sd_spi.sv` включает его, сохраняя старую точку входа и wrapper.

### video
`besm6_video_pkg.sv`, `besm6_video_text.sv`, `besm6_font5x10.sv`,
`besm6_font8x16.sv`, `besm6_vga_444.sv`, `besm6_tmds_encoder.sv`,
`besm6_hdmi_tx.sv`, `besm6_tang_vga_video.sv`, `besm6_tang_video_ui.sv`.
Секции `besm6_video_text` вынесены в `video/besm6_video_*.svh`:
`render_src`, `text_functions`,
`{row,status,menu,menu_text,debug,mem,fb,palette,pg,number}_functions`,
`cell_counters` и `{font,storage,write}_generate`; они включаются в прежнем
порядке и по-прежнему принадлежат `besm6_video_text`.

### input
`besm6_ps2_rx.sv`, `besm6_uart_key.sv`, `besm6_ui_keys.sv`,
`besm6_tang_input.sv`.
`besm6_input_frontend.sv` — единый блок клавиатуры/PS-2/UART с параметром
`ENABLE` (у `besm6_tang_video_ui` — `ENABLE_INPUT`); при `0` входные модули
не инстанцируются, а все guest-visible выходы переводятся в idle.
`besm6_tang_video_ui` только подключает этот блок.

### platform
`besm6_tang_clock.sv`, `besm6_tang138k_top.sv`, `besm6_tang_vga_board.sv`,
`besm6_tang_sd_menu.sv`. Board-обёртки для A200T/Zynq живут в
`fpga/a200t/`, `fpga/zynq/`.
`besm6_tang138k_top.sv` разбит на секции
`platform/besm6_tang138k_{clock,reset,menu,soc,memory,media,sd,video,led}.svh`;
`besm6_periph_bridge.sv` — на `soc/besm6_periph_{decode,bus,requests,timer,uart,irq,fsm}.svh`.

### tb/system (не RTL-слой)
`besm6_machine.sv` — simulation-обёртка полной машины для Verilator; лежит
в `sv/tb/system/`, не в `sv/rtl/`.

## Решения по спорным местам

| Файл | Варианты | Предложение |
|---|---|---|
| `besm6_uart.sv` | `input` / `soc` / `platform` | **soc** (UART с MMIO); клавиатурное преобразование — `input` |
| `besm6_timer.sv`, `besm6_rtc.sv` | `soc` / `platform` | **soc** (архитектурная периферия, MMIO) |
| `besm6_dub_menu.sv` | `storage` / `video` | **storage** (FAT-меню), UI-отрисовка — в `video` |
| `besm6_media_dpi.sv` | `services` / `tb` | оставить рядом с `services/media`, помечать sim-only |
| `besm6_tang_sd_menu.sv` | `platform` / `storage` | **platform** (board wrapper над loader) |
| `besm6_soc_*_top.sv` (7 шт.) | `soc` | **soc**; в `platform` только board-обёртки |

## Правила зависимостей

```
common  ←  cpu  ←  soc  ←  services  ←  storage
                     ↑          ↑
                  video      input
                     ↑
                 platform  ←  fpga/*
```

- `cpu` **не** зависит от video/input/storage.
- `video`/`input` не зависят от cpu; общаются через CDC/шину.
- `storage` — сменный backend; `services/media` не должен знать, SD это или DDR3.
- `platform` — единственный слой, знающий пины/клоки конкретной платы.

## Волны миграции

| Волна | Слои | Почему сначала | Гейт |
|---|---|---|---|
| A | `common`, `input` | мало зависимостей | elaboration + input/CDC тесты |
| B | `video` | чёткие границы, сильные тесты | 36 видео-тестов + cell-diff |
| C | `storage` | изолированный backend | loader/SD/меню тесты |
| D | `services` | зависит от storage через порты | media/print/math тесты |
| E | `soc` | собирает cpu+services+storage | SoC/boot/MMU тесты |
| F | `cpu` | foundation, но максимально связан | lockstep/ISA/random/.dub |
| G | `platform` + `fpga/*` | board glue последним | elaboration всех профилей |

Перенос выполнен: рабочие `.f`, include, тесты и скрипты используют прямые
слоистые пути, корневые совместимые фасады удалены. Логика не менялась.
Каждая волна по-прежнему требует соответствующий гейт из таблицы; документ
не заменяет прогон инструментов. Сравнение площади/путей — после
разблокировки synth.

## Известные ловушки миграции

- **Standalone-компиляция.** Многие тесты компилируют `besm6_media.sv` (и
  другие крупные файлы) отдельно. После разбиения новые leaf-файлы нужно либо
  `include`-ить из родителя с include-guard, либо обновлять все `SOURCES`-списки
  в тестах. Иначе elaboration падает.
- **Тесты, проверяющие литералы.** `tests/test_besm6_rtl.py` ищет конкретные
  строки в `besm6_media.sv` (`m_at`, `DISK_BASE_ADDR`, `MEDIA_WORDS`, формы
  ASSIGN M[13]). Тесты уже переведены на актуальные источники; при следующем
  split обновлять их вместе с RTL.
- **Порядок в `.f`.** Пакет должен компилироваться раньше пользователей;
  строгий алфавитный порядок придётся нарушить одним исключением и
  задокументировать его.
- **Явные SOURCES в тестах.** `core_pipe_lockstep`, `isa_sweep`, `random`,
  `cpu_top_pipe_lockstep`, `machine_pipe` перечисляют файлы вручную — их надо
  обновлять в том же коммите, что и `.f`.

## Чего не делать сейчас

- Не возвращать корневые совместимые фасады: рабочие `.f`, include, тесты и
  скрипты уже используют прямые слоистые пути.
- Не переписывать `core_pipe`/`media`/`soc_complete_top` одновременно с
  переносом.
- Не удалять worktree/ветки «для чистоты».
- Не дробить репозиторий: сначала стабильные интерфейсы и интеграционный CI.
