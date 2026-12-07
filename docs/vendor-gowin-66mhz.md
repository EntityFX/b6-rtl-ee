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
пока обёртка не подана).

## Проект
- Top: `fpga/tang138k/besm6_tang138k_full_66m_pll_top.sv`
  (`CLK_HZ=66_666_667`, `VIDEO_CLK_HZ=25_000_000`, `PLL_IMPL=1`).
- RTL: `fpga/tang138k/besm6_tang138k.f` (полный список).
- Constraints: `fpga/tang138k/tang138k_66m.sdc` (15 нс SoC / 40 нс pixel).
- CST: взять тот, что соответствует портам выбранного top. Для board-artifact
  с RGB666 используйте `tang138k_dock_vga_rgb666.cst` **с обёрткой vga board**
  (а не `full_top`-обёрткой); для `full_top` нужен отдельный CST под
  `rgb_o[23:0]`/`tmds_*`/`ps2_*`. Не смешивайте CST от разных top.
- Шаблон Tcl: `fpga/tang138k/tang138k.gowin.tcl` (заменить top/CST/SDC).

## Шаги
1. Сгенерировать PLLA (IDIV=2/MDIV=32/ODIV=12 и ODIV=32) и обёртку.
2. Подключить обёртку в `PLL_IMPL=1`.
3. Добавить RTL, CST, SDC; выставить top.
4. `run syn` → `run pnr` → `run bitstream`.
5. Прочитать vendor timing report:
   - setup/hold по `clk_soc` (15 нс) и `clk_pix` (40 нс);
   - убедиться, что hold = 0, а не «warnings».
6. Только после этого — загрузка на плату и реальные job'ы.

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
