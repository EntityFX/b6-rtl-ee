# Vendor Gowin EDA: 66.667 MHz (чек-лист)

## Статус
**Gowin EDA в этом окружении не установлена.** Ниже — точный план и настройки,
но **ни fit, ни fmax, ни timing closure, ни bitstream здесь не получены**.
Все шаги нужно выполнить на машине с установленной Gowin EDA (коммерческая
≥1.9.9 или educational ≥1.9.11.03 для GW5AST-138C).

## Почему только vendor
- `66.667 MHz = 50 MHz × 4/3`; целочисленная заглушка на фронтах 50 МГц этого
  не даёт.
- OSS `apycula`/`gowin_pack` для GW5AST-138C не имеет fuse-карты PLLA, а
  chipdb даёт **1 BUFG / 0 PLL**. Реальный чип: **16 глобальных клоков / 12 PLL**.
- Поэтому 33.333/66.667 — только vendor EDA.

## PLLA
Сгенерировать PLLA в Gowin IP Core Generator (проверить диапазон VCO):

| Выход | IDIV | MDIV | ODIV | Частота |
|---|---:|---:|---:|---:|
| `CLKOUT0` (SoC) | 2 | 32 | 12 | **66.667 MHz** |
| `CLKOUT1` (pixel) | 2 | 32 | 32 | **25.000 MHz** |

Обёртка PLLA (`besm6_gowin_pll`) — vendor IP, не коммитится. Подключить её в
`besm6_tang_clock.sv` в ветке `PLL_IMPL=1` (сейчас там выходы держатся в нуле,
пока обёртка не подана). Порт-символ ветки зафиксирован в шаблоне
`fpga/tang138k/besm6_gowin_pll_66m_template.sv` (`clk_50m_i`, `rst_i`,
`clk_soc_o`, `clk_pix_o`, `clk_pix_5x_o`, `pll_locked_o`). Это только
placeholder: тело держит все клоки в нуле и **не является рабочим PLL**.
`clk_pix_5x_o` в этом профиле не используется (HDMI/TMDS отброшен,
`HDMI_PHY_IMPL=0`; при VCO 800 МГц целого 125 МГц нет) — его надо привязать к 0.

## Проект (выбранный top/CST/Tcl)
- **Top:** `fpga/tang138k/besm6_tang138k_vga_board_66m_top.sv`
  (`CLK_HZ=66_666_667`, `VIDEO_CLK_HZ=25_000_000`, `PLL_IMPL=1`).
  Это 66-МГц вариант `besm6_tang138k_vga_board_top`: тот же 40-битный
  board-boundary (`rgb6_r/g/b`, 2 клавиши, UART, SD, LED), но с PLL.
- **Почему не `besm6_tang138k_full_66m_pll_top`:** он наследует порты
  `rgb_o[23:0]`/`tmds_*`/`ps2_*`/`page_sel_o`, а закоммиченного CST под этот
  набор нет (на Dock нет VGA и PS/2, HDMI-блок в `tang138k_dock.cst`
  закомментирован). Для него пришлось бы придумывать новый CST.
- **CST:** `fpga/tang138k/tang138k_dock_vga_rgb666.cst` — 40 пинов =
  18 стандартных Dock + 22 RGB666, единственный CST, чей набор бит точно
  совпадает с обёрткой; проверяется `tools/check_board_cst.py` и
  `tests/test_tang138k_board_cst.py`. RGB666-сторона — всё ещё PROPOSAL
  (шары из примера Sipeed), требует сверки с FPC/панелью.
- **RTL:** `fpga/tang138k/besm6_tang138k.f` — новая обёртка
  `besm6_tang138k_vga_board_66m_top.sv` уже добавлена в конец списка.
- **SDC:** `fpga/tang138k/tang138k_66m.sdc` (15 нс SoC / 40 нс pixel).
- **Tcl:** `fpga/tang138k/run_66m_gowin.tcl` (device, top, filelist, CST, SDC,
  `set_option -verilog_std sysv2017`; шаги `run syn/pnr/bitstream`
  закомментированы до подачи PLLA).

## Шаги (в Gowin EDA, вручную)
1. Сгенерировать PLLA (IDIV=2/MDIV=32/ODIV0=12 и ODIV1=32), только два выхода.
2. Заменить ветку `PLL_IMPL=1` в `besm6_tang_clock.sv` сгенерированной обёрткой
   (порты — как в `besm6_gowin_pll_66m_template.sv`; `clk_pix_5x_o` = 0).
3. Определить `BESM6_GOWIN_PLL` в опциях синтеза (точное Tcl-имя зависит от
   версии Gowin; при необходимости задать через Project Options).
4. `source fpga/tang138k/run_66m_gowin.tcl`, затем раскомментировать и выполнить
   `run syn` → `run pnr` → `run bitstream`.
5. Прочитать vendor timing report:
   - setup/hold по `clk_soc` (15 нс) и `clk_pix` (40 нс);
   - убедиться, что hold = 0, а не «warnings».
6. Только после этого — загрузка на плату и реальные job'ы.

## Остающиеся TODO (всё UNVERIFIED)
- Сгенерировать и подключить PLLA; без неё клоки остаются в нуле.
- Сверить RGB666/CST с реальной панелью/распиновкой (PROPOSAL).
- Сверить UART RX (V14 vs Y14), полярность клавиш, tie-off SD.
- Прогнать vendor STA: setup **и** hold = 0 по обоим доменам.
- Собрать bitstream на машине с Gowin EDA; здесь это невозможно.

## Важно: vendor-flow сам по себе не даёт 66
Текущая измеренная полная машина — **11.49 MHz routed** (OSS). 66.667 требует
сначала S1–S5 из [`roadmap-33mhz.md`](roadmap-33mhz.md): FPU/CPU pipeline,
разнесение доменов (CPU 66.667 / периферия 8.33–16.67), pipelined memory
(1 запрос/такт + `MMU_PIPE`). Vendor EDA нужен для **клоков и closure**, но не
заменяет пайплайн и доменный split.

## Честные ворота
- vendor STA: setup **и** hold = 0 по обоим доменам;
- bitstream собран;
- board bring-up и реальные math-on задания;
- только тогда можно заявлять 66.667.
