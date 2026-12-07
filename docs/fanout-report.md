# Статический отчёт о разветвлении (fan-out) цепей

Исходный netlist: `C:\projects\b6-rtl-ee-138k-pnr\fpga\tang138k\logs\138k-8m33\besm6_tang138k_full_meas_8m33.json`  
Верхний модуль: `besm6_tang138k_full_meas_8m33_top`

Нагрузки — это подключения к входным выводам в отображённом (mapped) netlist
Yosys. Это статический структурный подсчёт, а не измерение задержки или fmax.

Таблица — это **до репликации** отображённый netlist (`_8m33.json`), а не
routed-отчёт по таймингу. Поэтому счётчики нагрузок ниже показывают, что
маршрутизатору приходилось распределять до изменений RTL, описанных далее в
этом документе.

| # | нагрузки | класс | clock | net | driver | источник |
|---:|---:|---|---|---|---|---|
| 1 | 15,290 | такт | `dut.dut.clk_50m_i` | `dut.dut.clk_soc` | `DFF dut.dut.u_clock.g_stub.g_soc_div.soc_clk_q_DFF_Q.Q` | `besm6_tang_clock.sv` |
| 2 | 8,912 | сброс | `dut.dut.clk_soc` | `dut.dut.dock_rst_n_i_LUT1_I0_F_DFFCE...FCE_CE_Q_LUT4_I1_F_MUX2_LUT5_I1_O` | `MUX2_LUT5 dut.dut.dock_rst_n_i_LUT1_...FCE_CE_Q_LUT4_I1_F_MUX2_LUT5_I1.O` | `besm6_print.sv (x1999)` |
| 3 | 5,062 | сброс | `dut.dut.clk_soc` | `sd_cs_n_o_OBUF_O_I_LUT4_F_I2_LUT3_I0_F_DFFCE_CE_Q` | `MUX2_LUT5 dut.dut.dock_rst_n_i_LUT1_...FCE_CE_Q_LUT4_I3_F_MUX2_LUT5_I0.O` | `besm6_dub_menu.sv (x1705)` |
| 4 | 2,702 | такт | `dut.dut.clk_50m_i` | `dut.dut.clk_pix` | `DFF dut.dut.u_clock.g_stub.pix_clk_q_DFF_Q.Q` | `besm6_tang_clock.sv` |
| 5 | 2,611 | сброс | `dut.dut.clk_pix` | `dut.dut.dock_rst_n_i_LUT2_I0_F_DFFCE...CE_DFFCE_CE_Q_LUT4_I3_F_LUT2_I1_F` | `LUT2 dut.dut.dock_rst_n_i_LUT2_I0_F_...CE_DFFCE_CE_Q_LUT4_I3_F_LUT2_I1.F` | `besm6_cdc_bundle.sv (x1241)` |
| 6 | 1,550 | логика | `-` | `dut.dut.g_video_ui.u_video_ui.u_vide...1_F_LUT2_I1_F_LUT3_F_I2_LUT3_I1_F` | `LUT3 dut.dut.g_video_ui.u_video_ui.u...1_F_LUT2_I1_F_LUT3_F_I2_LUT3_I1.F` | `(techmap)` |
| 7 | 1,239 | разрешение такта | `dut.dut.clk_soc` | `dut.dut.g_video_ui.u_video_ui.dump_r...F_DFFCE_Q_CE_DFFCE_CE_Q_LUT4_I2_F` | `LUT4 dut.dut.g_video_ui.u_video_ui.d...F_DFFCE_Q_CE_DFFCE_CE_Q_LUT4_I2.F` | `besm6_tang_video_ui.sv (x729)` |
| 8 | 1,239 | разрешение такта | `dut.dut.clk_pix` | `led_o_OBUF_O_7_I_LUT4_F_I2_LUT2_I1_F_DFFCE_D_Q_DFFCE_D_CE` | `LUT2 led_o_OBUF_O_7_I_LUT4_F_I2_LUT2_I1_F_DFFCE_D_Q_DFFCE_D_CE_LUT2_F.F` | `besm6_cdc_bundle.sv (x1239)` |
| 9 | 641 | логика | `-` | `dut.dut.g_video_ui.u_video_ui.u_vide..._I1_LUT3_F_I2_LUT2_I1_F_LUT4_I3_F` | `LUT2 dut.dut.g_video_ui.u_video_ui.u...I1_F_LUT3_F_I2_LUT3_I1_F_LUT2_F.F` | `(techmap)` |
| 10 | 584 | логика | `dut.dut.clk_soc` | `dut.dut.g_video_ui.u_video_ui.u_vide...LUT4_F_2_I0_DFFCE_Q_CE_DFFPE_CE_Q` | `DFFCE dut.dut.g_video_ui.u_video_ui....SUM_LUT2_I0_F_DFFCE_D_Q_DFFCE_Q.Q` | `besm6_print.sv` |
| 11 | 530 | логика | `-` | `dut.dut.g_bsram.u_mem.mem.0.0_DI_LUT4_F_I3_LUT4_F_I0` | `ALU dut.dut.g_bsram.u_mem.mem.0.117_...UT3_I1_F_ALU_SUM_CIN_ALU_COUT.SUM` | `besm6_mem_controller.sv` |
| 12 | 496 | логика | `dut.dut.clk_soc` | `dut.dut.g_video_ui.u_video_ui.u_vide...LUT4_F_2_I0_DFFCE_Q_CE_DFFPE_CE_Q` | `DFFCE dut.dut.g_video_ui.u_video_ui...._ALU_COUT_SUM_LUT2_I0_F_DFFCE_D.Q` | `besm6_print.sv` |
| 13 | 486 | сброс | `dut.dut.clk_soc` | `sd_cs_n_o_OBUF_O_I_LUT4_F_I2_LUT3_I0..._F_DFFCE_D_Q_DFFCE_CE_Q_LUT2_I1_F` | `LUT2 sd_cs_n_o_OBUF_O_I_LUT4_F_I2_LU..._F_DFFCE_D_Q_DFFCE_CE_Q_LUT2_I1.F` | `besm6_media_sd_store.sv (x273)` |
| 14 | 465 | логика | `-` | `dut.dut.g_video_ui.u_video_ui.u_video.phys_gen1_DFFRE_Q_D_LUT3_F_I0` | `LUT2 dut.dut.g_video_ui.u_video_ui.u...ALU_SUM_COUT_ALU_CIN_SUM_LUT2_F.F` | `(techmap)` |
| 15 | 453 | логика | `-` | `dut.dut.g_video_ui.u_video_ui.u_video.phys_gen0_DFFRE_Q_D_LUT3_F_I0` | `LUT2 dut.dut.g_video_ui.u_video_ui.u...ALU_SUM_COUT_ALU_CIN_SUM_LUT2_F.F` | `(techmap)` |
| 16 | 432 | логика | `dut.dut.clk_soc` | `dut.dut.g_video_ui.u_video_ui.dump_r..._I2_DFFCE_Q_D_DFFCE_Q_D_DFFCE_D_Q` | `DFFCE dut.dut.g_video_ui.u_video_ui...._ALU_COUT_SUM_LUT4_I2_F_DFFCE_Q.Q` | `besm6_fpu_unit.sv` |
| 17 | 412 | разрешение такта | `dut.dut.clk_soc` | `dut.dut.g_video_ui.u_video_ui.u_vide...Q_DFFCE_Q_1_D_LUT3_F_I2_LUT3_I2_F` | `LUT3 dut.dut.g_video_ui.u_video_ui.u...Q_DFFCE_Q_1_D_LUT3_F_I2_LUT3_I2.F` | `besm6_core_pipe.sv (x412)` |
| 18 | 271 | логика | `-` | `dut.dut.g_bsram.u_mem.mem.0.2_DI_LUT4_F_I3_LUT4_F_I1_LUT3_I1_F` | `ALU dut.dut.g_bsram.u_mem.mem.0.117_...LUT4_F_1_I1_LUT3_I1_F_ALU_SUM.SUM` | `besm6_mem_controller.sv` |
| 19 | 269 | логика | `-` | `dut.dut.g_video_ui.u_video_ui.u_vide..._I1_LUT4_F_I3_LUT4_F_I3_LUT4_F_I1` | `LUT4 dut.dut.g_video_ui.u_video_ui.u...I2_LUT3_F_1_I2_LUT3_I2_F_LUT4_F.F` | `(techmap)` |
| 20 | 267 | логика | `-` | `dut.dut.g_video_ui.u_video_ui.u_vide...2_F_LUT4_F_I3_LUT4_F_I3_LUT3_I1_F` | `LUT4 dut.dut.g_video_ui.u_video_ui.u...ALU_SUM_CIN_ALU_COUT_SUM_LUT4_F.F` | `(techmap)` |
| 21 | 263 | разрешение такта | `dut.dut.clk_soc` | `dut.dut.g_video_ui.u_video_ui.u_vide...D_LUT3_F_I2_LUT2_I1_F_LUT2_I1_2_F` | `LUT2 dut.dut.g_video_ui.u_video_ui.u...D_LUT3_F_I2_LUT2_I1_F_LUT2_I1_2.F` | `besm6_core_pipe.sv (x260)` |
| 22 | 260 | логика | `-` | `dut.dut.g_bsram.u_mem.mem.0.5_DI_LUT4_F_I3_LUT4_F_I1_LUT3_I1_F` | `ALU dut.dut.g_bsram.u_mem.mem.0.117_...3_LUT4_F_I1_LUT3_I1_F_ALU_SUM.SUM` | `besm6_mem_controller.sv` |
| 23 | 257 | логика | `dut.dut.clk_soc` | `dut.dut.g_video_ui.u_video_ui.u_vide...1_F_LUT2_I1_F_LUT3_F_I2_LUT3_I1_F` | `DFFCE dut.dut.g_video_ui.u_video_ui....1_F_LUT3_F_I2_LUT3_I1_F_DFFCE_Q.Q` | `besm6_print.sv` |
| 24 | 257 | логика | `dut.dut.clk_soc` | `dut.dut.g_video_ui.u_video_ui.u_vide..._F_DFFCE_CE_Q_LUT4_I3_F_DFFCE_D_Q` | `DFFCE dut.dut.g_video_ui.u_video_ui...._F_DFFCE_CE_Q_LUT4_I3_F_DFFCE_D.Q` | `besm6_print.sv` |
| 25 | 257 | логика | `dut.dut.clk_soc` | `dut.dut.g_video_ui.u_video_ui.u_vide...3_LUT4_F_I3_LUT4_F_I3_LUT4_F_1_I0` | `DFFCE dut.dut.g_video_ui.u_video_ui....1_Q_LUT3_I2_F_LUT4_I3_F_DFFCE_D.Q` | `besm6_print.sv` |
| 26 | 257 | логика | `dut.dut.clk_soc` | `dut.dut.g_video_ui.u_video_ui.u_vide..._LUT4_F_I3_LUT4_F_1_I0_LUT4_I2_I1` | `DFFCE dut.dut.g_video_ui.u_video_ui....2_F_LUT2_F_I1_LUT4_I2_F_DFFCE_D.Q` | `besm6_print.sv` |
| 27 | 249 | логика | `-` | `dut.dut.g_bsram.u_mem.mem.0.88_DI_LU...3_LUT4_I3_F_LUT3_F_1_I2_LUT2_I1_F` | `MUX2_LUT5 dut.dut.g_bsram.u_mem.mem...._F_1_I2_LUT2_I1_2_F_MUX2_LUT5_O.O` | `(techmap)` |
| 28 | 248 | логика | `-` | `dut.dut.g_video_ui.u_video_ui.dump_r..._I3_LUT4_F_I3_LUT4_F_I3_LUT4_F_I3` | `LUT2 dut.dut.g_sd_menu.u_sd_menu.u_l..._D_DFFCE_D_Q_DFFCE_D_Q_LUT2_F_1.F` | `(techmap)` |
| 29 | 246 | menu | `dut.dut.clk_soc` | `dut.dut.g_sd_menu.u_sd_menu.u_loader...B_3_LUT3_F_I2_LUT4_F_I2_DFFCE_Q_D` | `DFFCE dut.dut.g_sd_menu.u_sd_menu.u_...U_COUT_CIN_ALU_COUT_SUM_DFFCE_Q.Q` | `besm6_fat_dir_reader.sv` |
| 30 | 246 | menu | `dut.dut.clk_soc` | `dut.dut.g_sd_menu.u_sd_menu.u_loader...I1_LUT4_F_I1_DFFCE_Q_D_ALU_I0_SUM` | `DFFCE dut.dut.g_sd_menu.u_sd_menu.u_...COUT_CIN_ALU_COUT_SUM_DFFCE_Q_1.Q` | `besm6_fat_dir_reader.sv` |

## Как читать таблицу

Имена после flatten генерируются Yosys/nextpnr, поэтому столбцы `net` и
`driver` усечены. Полезный сигнал — число нагрузок и состав потребительских
выводов:

- **Строки 1 и 4 — тактовые сигналы.** `clk_soc` (15,290 нагрузок) и `clk_pix`
  (2,702) остаются в тактовой сети; они не преобразуются в разрешения и здесь
  не реплицируются.
- **Строка 2 — сброс SoC.** Это `soc_rst = rst | menu_hold` в домене
  `clk_soc` с 8,912 нагрузками. Его потребители — CPU/core-pipe,
  print/периферийный мост, media, FPU, контроллер памяти и регистры
  MMU/boot (счётчики исходных файлов это подтверждают).
- **Строка 3 — постоянно включённый сброс.** Это выход синхронизатора сырого
  `rst` в домене `clk_soc` с 5,062 нагрузками. Его потребители — меню/загрузчик
  SD, video/UI, CDC bundle и CDC FIFO.
- **Строка 5 — сброс пиксельного домена.** Это `vid_rst` внутри
  `besm6_tang_video_ui` (2,611 нагрузок, `clk_pix`), разделённый между
  видеотекстовым ядром и приёмниками bundled-data / символьного CDC.
- **Строка 13 — локальный сброс внутри `besm6_media_sd_store`** (486 нагрузок);
  это не одна из верхнеуровневых сетей распределения сброса, её не трогали.
- **Строки 6, 9-12, 14-16, 18-20 и 22-28 — широкие цепи данных/логики**
  (входы LUT/MUX/ALU), а не сбросы или разрешения. Две цепи с 1,550/641
  нагрузками — пиксельные данные print/video; остальные — пути данных
  BSRAM/FPU/FAT.
- **Строки 7, 8, 17 и 21 — цепи разрешения такта.** Два разрешения с 1,239
  нагрузками — это планировщик bundled-data CDC (`bundle_send` / захват приёмника)
  в `besm6_tang_video_ui` и `besm6_cdc_bundle`. Это комбинационные функции
  регистров планировщика, а не простые однорегистровые разрешения. Ниже топ-30
  появляются другие цепи разрешения такта.
- **`menu` в столбце класса — это подсказка о регионе из сгенерированного
  имени**, а не классификация управляющей цепи. Строки 29-30 — цепи данных
  каталога/загрузчика FAT; дальнейшие цепи данных загрузчика появляются ниже
  топ-30.
- **`page_sel` / `fb_page_q` и `menu_active` не входят в топ-30.** Крупнейшая
  цепь `fb_page_q` имеет всего 57 нагрузок; эти управляющие сигналы локальны
  для блоков video/UI.

## Выполненная репликация

Логическая функция не изменена; меняется только физическое распределение.

1. В `sv/rtl/platform/besm6_tang_clock.sv` добавлен переиспользуемый модуль
   `besm6_reset_sync`. Это прежний встроенный синхронизатор
   `rst_sync_q`/`por_cnt_q` с `(* keep *)` на состоянии, чтобы `opt_merge`
   Yosys не мог снова свернуть копии вместе.
2. `sv/rtl/platform/besm6_tang138k_top.sv` строит **восемь** копий
   (`rst_copy[0..7]`), все тактируются `clk_soc` и асинхронно сбрасываются
   `rst_async`:
   - `rst_copy[0..3]` -> четыре копии `soc_rst` (`| menu_hold`), передаваемые
     в top SoC;
   - `rst_copy[4]` -> память BSRAM/DDR3/ext-SRAM;
   - `rst_copy[5]` -> меню SD, загрузчик и media store;
   - `rst_copy[6]` -> video/UI (`besm6_tang_video_ui`);
   - `rst_copy[7]` -> drum store.
   Немногочисленные верхнеуровневые регистры и логика `soc_rst`/`uart_rx`
   сохраняют совместимое имя `rst` (копия 0).
3. `sv/rtl/soc/besm6_soc_complete_top.sv` принимает необязательный
   `rst_repl_i[3:0]`. Его 19 подмодулей разделены на четыре группы: CPU/bus,
   boot/MMU/service/supervisor/XC, контроллер памяти и
   периферийный мост/UART/таймер. Каждая группа использует
   `rst_use[i] = rst_repl_i[i] | rst`, поэтому интеграция, которая связывает
   `rst_repl_i` с `rst` (A200T, MONSYS, все testbench), ведёт себя в точности
   как раньше.
4. `sv/rtl/video/besm6_tang_video_ui.sv` строит **четыре** копии
   синхронизатора пиксельного домена (`vid_rst_copy[0..3]`):
   - копия 0 -> управление scroll/ready/dump;
   - копия 1 -> CDC bundle состояния;
   - копия 2 -> CDC FIFO dump/print/term;
   - копия 3 -> ядро `besm6_video_text`.

Все копии в домене используют одну тактовую и один вход асинхронного сброса,
поэтому снимаются на одном тактовом фронте. Ни один сброс не переносится между
`clk_soc` и `clk_pix`, и ни одна тактовая не преобразована в разрешение такта.

### Что намеренно не реплицировано

- Разрешения CDC с 1,239 нагрузками — это комбинационные решения планировщика
  (`bundle_send` и условие захвата приёмника), а не простой управляющий
  регистр. Их дублирование продублировало бы состояние toggle-handshake и
  рисковало бы изменить последовательность CDC, поэтому их не трогали. Они
  указаны здесь как следующий кандидат, если маршрутизированная сборка покажет
  их на критическом пути.
- `page_sel`/`menu_active` — локальные управляющие сигналы с малым fan-out, им
  не нужна физическая репликация.
- Локальный сброс с 486 нагрузками внутри `besm6_media_sd_store` внутренний для
  этого блока и в этом изменении не затрагивался.

## Ожидаемый эффект по таймингу (не измерен)

P&R по profile-SDC 8.33 MHz всё ещё выполнялся, когда делалось это изменение,
поэтому **никакие fmax, WNS, TNS или routed-delay не заявляются**. Следующая
маршрутизированная сборка должна показать разделение сетей сброса примерно так:

- `soc_rst`: 8,912 нагрузок -> четыре группы, крупнейшая — группа CPU/bus;
- постоянно включённый `rst`: 5,062 нагрузок -> группы memory / menu / video /
  drum;
- `vid_rst`: 2,611 нагрузок -> четыре группы пиксельного домена.

Это должно снизить ёмкость сетей сброса и перегрузку маршрутизации и может
вернуть часть задержки, где доминирует сброс, но подтвердить это может только
следующий routed-отчёт. Boot smoke, elaboration и проверки paging доказывают
лишь то, что функция сброса не изменилась.

## Выполненная проверка

- `pwsh -NoProfile -File fpga/tang138k/run_checks.ps1` (только Icarus, без
  Yosys): 10/10 elaborations проходят; boot smoke проходит на 25 MHz и на
  8.33 MHz SoC / 25 MHz pixel (`boot cycles=111`); интеграция paging проходит.
- `pytest -q tests/test_besm6_cdc.py tests/test_besm6_soc_complete.py
  tests/test_besm6_tang_video_ui.py tests/test_besm6_tang_clock.py`: 41 passed.
- `pytest -q tests/test_besm6_a200t.py tests/test_besm6_service_fabric.py`:
  pass (не связанный `test_besm6_soc_monsys.py` по-прежнему упирается в свои
  прежние ошибки Icarus «declaration-after-use» в `tb_besm6_soc_monsys.sv`).
