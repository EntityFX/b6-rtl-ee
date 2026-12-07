# Анализ 109 hold-нарушений на GW5AST-138C (8m33 VGA board)

**Статус:** read-only анализ. RTL не изменялся, полный synthesis/P&R не запускался,
commit/push не выполнялся.

- Worktree: `C:\projects\b6-rtl-ee-opt-hold`, ветка `opt/hold`, base `9ad8ffc`.
- Целевой routed P&R: `C:\projects\b6-rtl-ee\fpga\tang138k\logs\138k-8m33-vga-board\pnr-20261207-213239\`
  (далее — **PNR-213239**).
- Устройство: `GW5AST-LV138PG484AC1/I0`; профиль `8m33_vga`:
  `clk_soc = 50/6 = 8.333 MHz`, `clk_pix = 50/2 = 25.000 MHz`, вход `clk_50m = 50 MHz`.
- Инструменты: Yosys/nextpnr-himbaechel из OSS CAD Suite; chipdb
  `chipdb-GW5AST-138C.bin`.

## 0. Краткий вывод

1. **Все 109 hold/min-нарушений относятся к `posedge dut.dut.clk_pix`.**
   Setup при этом проходит с большим запасом: `clk_pix` 36.969 MHz при 25 MHz
   (+12.950 ns), `clk_soc` 11.494 MHz при 8.333 MHz (+32.999 ns),
   `clk_50m` 425.894 MHz при 50 MHz (+17.652 ns).
2. В 10 напечатанных худших путях **отрицательный `clk-skew` (-1.97…-2.81 ns)
   больше, чем вся задержка данных** (0.94…1.53 ns). Если бы skew был равен нулю,
   все 10 путей имели бы положительный hold. То есть это не логическая глубина,
   а **распределение фабричного `clk_pix`**.
3. `clk_pix` — фабричный такт от toggle-FF (`besm6_tang_clock.sv:235-241`),
   а не глобальный: единственный `BUFG` в OSS-chipdb отдан `clk_soc`
   (`--vopt disable_gp_clock_routing`). Второго `BUFG`, `CLKDIV2`, `HCLK` или
   `PLL` в chipdb нет.
4. **Вердикт: RTL-only closure этих 109 невозможен.** RTL может уменьшить число
   нарушений (перенос непиксельной логики с `clk_pix`, дробление reset/CE), но
   не может убрать skew фабричного такта. Для closure нужен vendor Gowin EDA
   со вторым глобальным тактом/`PLL` и его hold-fix, либо крупная переработка
   на один такт с clock-enable (что при текущем `clk_soc` fmax 11.49 MHz
   практически недостижимо). Closure не заявляется.

---

## 1. Что именно напечатал nextpnr (ограничение артефакта)

В логе PNR-213239:

```text
Info: 109 Hold/min time violations (showing 10 worst paths):
Warning: Hold/min time violation for clock 'posedge dut.dut.clk_pix':
...
```

Nextpnr печатает **только 10 худших путей**, а не все 109. В `*-report-*.json`
лежат только 5 setup-путей (`critical_paths`), hold-путей там нет. Поэтому
полного списка 109 путей в артефакте физически нет; чтобы получить его, нужен
повторный прогон с расширенным отчётом nextpnr или vendor STA.

Ниже:

- **таблица A** — 10 худших путей целевого P&R PNR-213239 (это все пути, которые
  nextpnr напечатал);
- **таблица B** — 10 худших путей предыдущего routed-прогона
  `pnr-20261207-180959` (**PNR-180959**, 80 нарушений) как подтверждающая
  выборка классов. Это другой прогон, но те же видео-модули и та же схема
  тактирования; он нужен, чтобы показать классы BSRAM и reset, которых нет в
  top-10 целевого прогона.

Итого ниже разобрано **20 путей**: 10 из целевого прогона + 10 из предыдущего.
Это не «20 худших из 109», а максимально полная выборка по доступным артефактам.

### 1.1. Сводка setup/hold PNR-213239

| Параметр | Значение | Источник |
|---|---:|---|
| hold/min violations | **109** | `timing-gate.txt`, лог строка 2115 |
| setup `clk_pix` | 36.969 MHz / 25 MHz, **+12.950 ns** | `timing-gate.txt` |
| setup `clk_soc` | 11.494 MHz / 8.333 MHz, **+32.999 ns** | `timing-gate.txt` |
| setup `clk_50m` | 425.894 MHz / 50 MHz, **+17.652 ns** | `timing-gate.txt` |
| gate | **FAIL** (1 failure: hold) | `timing-gate.txt` |
| BUFG | 1 / 1 | `summary.md` |

Setup-запас `clk_pix` 12.95 ns важен: он означает, что добавление задержки в
данные (теоретический способ поднять hold) возможно по setup, но это не делает
такой способ практичным для 109 путей.

---

## 2. Разбивка по клокам

| Клок | Hold/min | Комментарий |
|---|---:|---|
| `posedge dut.dut.clk_pix` | **109** (все напечатанные пути и worst path) | фабричный такт, `pix_clk_q` |
| `posedge dut.dut.clk_soc` | 0 напечатанных | на `BUFG`, skew около нуля |
| `posedge dut.dut.clk_50m_i` | 0 напечатанных | только делители/счётчик |
| **Итого** | **109** | |

**Оговорка о доказательности:** nextpnr не печатает по-клочную сводку для всех
109, только 10 худших. Все 10 напечатанных — `clk_pix`; `summary.md` и
`timing-gate.txt` называют worst path `clk_pix`. Поэтому 109 приписаны
`clk_pix`; для 99 ненапечатанных путей это вывод по атрибуции худших путей и по
предыдущему прогону, а не полная enumeration. Ни одного warning на `clk_soc`
или `clk_50m` в логе нет.

Для сравнения, в PNR-180959 было **80** нарушений, все напечатанные — тоже
`clk_pix`; в более раннем PNR-100334 без `BUFG` на `clk_soc` было **2110**
нарушений на `clk_soc` (skew до -14 ns). То есть после `BUFG` на `clk_soc`
домен SoC чист, а весь остаток — пиксельный фабричный такт.

---

## 3. Худшие пути: таблица A (PNR-213239, 109 нарушений)

Сокращения:

- `u_video` = `dut.dut.g_video_ui.u_video_ui.u_video`;
- `u_video_ui` = `dut.dut.g_video_ui.u_video_ui`;
- `*` = усечённое nextpnr-имя;
- `clk-skew` — вклад тактовой сети в slack (отрицательный = capture-клок
  приходит раньше launch-клока);
- `hold` — итоговый slack.

| # | hold, ns | clk-skew, ns | Source (short) | Sink (short) | Класс | RTL-источник |
|---:|---:|---:|---|---|---|---|
| 1 | **-1.66** | -2.67 | `u_video.vc_DFFRE_Q_4.Q` | `u_video.vc_DFFRE_Q_1.D` | data, счётчик `vc` | `besm6_video_text.sv:236`, `:660-687` |
| 2 | **-1.61** | -2.67 | `u_video.vc_DFFRE_Q_4.Q` | `u_video.vc_DFFRE_Q.D` | data, счётчик `vc` | `besm6_video_text.sv:236`, `:660-687` |
| 3 | **-1.28** | -2.23 | `u_video.div_num_DFFRE_Q_9_*_Q` | `u_video.oct_shift_q_DFF_Q_22.D` | data, делитель → octal | `besm6_video_text.sv:487`, `:950-1007`; `:298`, `:357-379` |
| 4 | **-1.28** | -2.81 | `u_video.top1_DFFRE_Q_5.Q` | `u_video.top1_DFFRE_Q_3.D` | data, указатель page1 | `besm6_video_text.sv:418`; `besm6_video_write_generate.svh:186-204` |
| 5 | **-1.21** | -2.23 | `u_video.div_num_DFFRE_Q_9_*_Q` | `u_video.oct_shift_q_DFF_Q_25.D` | data, делитель → octal | `besm6_video_text.sv:487`, `:950-1007`; `:298` |
| 6 | **-1.20** | -2.37 | `u_video.rnd_active_d_DFFRE_Q.Q` | `u_video.fb_valid_DFFRE_Q.D` | data, renderer state | `besm6_video_text.sv:458`, `:698-713` |
| 7 | **-1.04** | -1.97 | `u_video.div_num_DFFRE_Q_61.Q` | `u_video.div_num_DFFRE_Q_60.D` | data, сдвиг делителя | `besm6_video_text.sv:487`, `:950-1007` |
| 8 | **-0.91** | -2.67 | `u_video.col1_DFFRE_Q_4.Q` | `u_video.col1_DFFRE_Q_5.CE` | CE, указатель page1 | `besm6_video_text.sv:419`; `besm6_video_write_generate.svh:186-204` |
| 9 | **-0.91** | -2.67 | `u_video.col1_DFFRE_Q_4.Q` | `u_video.col1_DFFRE_Q_2.CE` | CE, указатель page1 | `besm6_video_text.sv:419`; `besm6_video_write_generate.svh:186-204` |
| 10 | **-0.85** | -2.22 | `u_video.div_num_DFFRE_Q_9_*_Q` | `u_video.div_num_DFFRE_Q_17.D` | data, сдвиг делителя | `besm6_video_text.sv:487`, `:950-1007` |

География путей: `(151,47)`, `(124,74)-(124,75)`, `(147,66)-(148,65)`,
`(144,48)-(146,48)`, `(115,75)-(116,75)`, `(146,64)-(147,64)`,
`(124,74)-(126,75)`. Это компактный видео-регион примерно x=115…151, y=47…75;
драйвер `clk_pix` находится в `(151,47)`. Даже путь **в одном тайле**
`(151,47)->(151,47)` имеет skew **-2.67 ns**. Это сильный аргумент, что
проблема не в «разбросе по всему кристаллу», а в топологии фабричной тактовой
сети.

---

## 4. Худшие пути: таблица B (PNR-180959, 80 нарушений, подтверждающая выборка)

| # | hold, ns | clk-skew, ns | Source (short) | Sink (short) | Класс | RTL-источник |
|---:|---:|---:|---|---|---|---|
| 11 | -1.68 | -2.77 | `u_video.up_s10_DFFRE_Q_1.Q` | `u_video.up_s10_DFFRE_Q.D` | data, BCD времени | `besm6_video_text.sv:481`, `:900-948` |
| 12 | -1.20 | -3.40 | `u_video.oct_shift_q_DFF_Q.Q` | `u_video.cycles_digits_q.1.0.DI[0]` | RAM/DPB data | `besm6_video_text.sv:298`, `:365`; массив `:297` |
| 13 | -0.99 | -2.17 | `u_video_ui.vid_ready_*_DFFCE_Q.Q` | `u_video_ui.g_vid_rst_sync[3].*.D` | reset/CDC sync data | `besm6_tang_video_ui.sv:241`; `besm6_tang_clock.sv:92` |
| 14 | -0.90 | -1.57 | `u_video_ui.dump_ram.0.0_DI_1_DFFCE_Q.Q` | `u_video_ui.dump_ram.0.0.DI18` | BSRAM write, CLKA | `besm6_tang_video_ui.sv:519-554` |
| 15 | **-0.86** | **-6.36** | `u_video_ui.g_vid_rst_sync[3].u_sync.sync_q_DFFPE_Q.Q` | `u_video.up_s10_DFFRE_Q.RESET` | reset deassertion | `besm6_tang_video_ui.sv:241`; `besm6_tang_clock.sv:92`; `besm6_video_text.sv:481` |
| 16 | -0.83 | -1.57 | `u_video_ui.dump_ram.0.0_DI_3_DFFCE_Q.Q` | `u_video_ui.dump_ram.0.0.DI20` | BSRAM write, CLKA | `besm6_tang_video_ui.sv:519-554` |
| 17 | -0.74 | -2.74 | `u_video.fb_we_addr_DFFRE_Q_4.Q` | `u_video.fb.0.1.ADA8` | BSRAM write, CLKA | `besm6_video_text.sv:268`, `:472-473`, `:705-706` |
| 18 | -0.73 | -1.16 | `u_video_ui.dump_wr_idx_DFFRE_Q_3.Q` | `u_video_ui.dump_ram.0.0.ADA7` | BSRAM write, CLKA | `besm6_tang_video_ui.sv:522`, `:531-553` |
| 19 | -0.73 | -2.01 | `u_video_ui.dump_base_q_DFFRE_Q_4.Q` | `u_video.page_pre_base_q_DFFRE_Q_5.D` | data/CDC, page base | `besm6_tang_video_ui.sv:526`; `besm6_video_text.sv:341` |
| 20 | -0.72 | -3.37 | `u_video.hc_cell_q_DFFRE_Q.Q` | `u_video.fb.0.5.ADB7` | BSRAM write, CLKB | `besm6_video_text.sv:248`, `:618` |

Замечание: в PNR-180959 путь №15 имеет skew **-6.36 ns** и всё равно попадает
в top-10 только с hold -0.86 ns, потому что данные/сброс проходят длинный путь
(1.09 ns logic + routing). В PNR-213239 top-10 отсортирован по итоговому hold,
поэтому путь с skew -6 ns мог не попасть в напечатанную десятку, но класс
«сброс на дальний RESET» в 109 вполне может присутствовать. Это ещё одна
причина, почему нельзя считать «top-10 = все классы».

---

## 5. Классификация

### 5.1. По 20 разобранным путям

| Класс | Кол-во | Где | Реальный или ложный? |
|---|---:|---|---|
| Data path (D): счётчики, указатели, делитель, state | **10** | таблицы A №1-7,10; B №11,19 | **Реальный.** Данные меняются на том же фронте; при отрицательном skew возможен захват нового значения. |
| CE path (clock enable) | **2** | A №8,9 (`col1*.CE`) | **Реальный.** CE формируется из `col1`/`row1`; при skew возможен лишний инкремент/сдвиг. Это не «деассерт асинхронного сброса». |
| BSRAM/DPB data | **1** | B №12 (`cycles_digits*.DI`) | **Реальный.** Данные пишутся в малый RAM/DPB по CLK. |
| BSRAM clock/address | **5** | B №14,16,17,18,20 (`dump_ram*.CLKA`, `fb*.CLKA/CLKB`) | **Реальный.** Hold на адресе/данных относительно CLK пина BSRAM; при skew возможна запись не в ту ячейку/в неверный момент. |
| Reset / CDC synchronizer | **2** | B №13 (data в reset sync), B №15 (reset deassertion на `up_s10.RESET`) | **Реальный, но отдельный класс.** Сброс снимается синхронно, однако при отрицательном skew часть flop'ов может снять reset на такт раньше; это hazard согласованности, не «ложный путь». |
| **Итого** | **20** | | |

**Важно:** в дизайне нет «асинхронного сброса, который можно объявить false path».
В `besm6_video_text` reset используется как `if (rst)` внутри
`always_ff @(posedge clk)` — это синхронный reset (DFFRE/DFFCE). В
`besm6_tang_video_ui` часть процессов использует `always_ff @(posedge vid_clk_i
or posedge vid_rst)` — асинхронный assert, но снятие всё равно синхронизировано
`besm6_reset_sync`. Поэтому hold на reset-цепи — это реальная проверка
когерентности снятия сброса, а не ложный путь.

### 5.2. По природе нарушения

| Природа | Доля в выборке 20 | Комментарий |
|---|---:|---|
| **Fabric clock skew** | **20/20** | Во всех 20 путях `clk-skew` отрицательный и по модулю больше или сравним с data delay. |
| **Placement / длина маршрута** | 0/20 как первопричина | Все пути локальны (x=115…151, y=27…75); путь в одном тайле имеет -2.67 ns. Compact placement сам по себе не гарантирует fix. |
| **Логическая глубина данных** | 0/20 | Setup проходит с запасом; data delay 0.94…1.53 ns. |
| **Reset/CE-related** | 4/20 (2 CE + 2 reset/CDC) | B13 — data path внутри reset-синхронизатора, B15 — deassertion на дальний RESET; их hold тоже усиливается тем же clock skew. |

---

## 6. RTL-источники (что чинить, если делать RTL-эксперименты)

| Файл | Что в нём | Роль в hold |
|---|---|---|
| `sv/rtl/video/besm6_video_text.sv` | `hc/vc`, `vc_d1`, `top1/col1`, `oct_shift_q`, `div_num/div_den/div_q`, `fb_valid`, BSRAM `fb` | **Главный источник** 8 из 10 путей PNR-213239: счётчики `vc`, делитель CPI, octal-экстрактор, page1-указатели, renderer state. |
| `sv/rtl/video/besm6_video_write_generate.svh` | `p1_next_top/row/col`, `top1/row1/col1` | Next-state указателей page1; пути №4,8,9. |
| `sv/rtl/video/besm6_video_cell_counters.svh` | WIDE128 `hc_cell_q/hc_pix_q/vc_cell_q/vc_pix_q` | Счётчики клеток; в PNR-180959 дают путь на `fb.ADB`. |
| `sv/rtl/video/besm6_tang_video_ui.sv` | reset copies, `dump_ram`, `dump_wr_idx`, `dump_base_q`, CDC | Reset-класс, `dump_ram` BSRAM, page base CDC. |
| `sv/rtl/video/besm6_video_storage_generate.svh` | inferred BSRAM для page/fb | BSRAM clock/address hold. |
| `sv/rtl/platform/besm6_tang_clock.sv` | `pix_clk_q` (fabric toggle), `besm6_reset_sync`, `BUFG` для `clk_soc` | **Источник `clk_pix`** (строка 235), reset sync (строка 92), единственный `BUFG` (строки 268-282). |
| `sv/rtl/platform/besm6_tang138k_video.svh` | `.vid_clk_i(clk_pix)`, `.clk(clk_soc)` | Подключение доменов. |

---

## 7. Почему RTL-only не закрывает skew (доказательство)

Для каждого из 10 путей PNR-213239 выполнено:

```text
hold_slack = clk_skew + clk_to_q + data_logic + data_routing - hold_requirement
```

Вклады (ns):

| # | clk-skew | data (clk-to-q + logic + routing) | hold | итог |
|---:|---:|---:|---:|---:|
| 1 | -2.67 | 1.00 | 0.00 | -1.66 |
| 2 | -2.67 | 1.06 | 0.00 | -1.61 |
| 3 | -2.23 | 0.94 | 0.00 | -1.28 |
| 4 | -2.81 | 1.53 | 0.00 | -1.28 |
| 5 | -2.23 | 1.02 | 0.00 | -1.21 |
| 6 | -2.37 | 1.18 | 0.00 | -1.20 |
| 7 | -1.97 | 0.94 | 0.00 | -1.04 |
| 8 | -2.67 | 1.50 | +0.26 | -0.91 |
| 9 | -2.67 | 1.50 | +0.26 | -0.91 |
| 10 | -2.22 | 1.38 | 0.00 | -0.85 |

Вывод: **если убрать skew (глобальный такт), все 10 путей становятся
положительными** (data delay > 0). Наоборот, уменьшение data delay (например,
«оптимизация логики») делает hold только хуже. Увеличить data delay можно, но
это ручной hold-fix буферами на 109 неизвестных путях; setup-запас 12.95 ns
позволяет, но это хрупко и не является RTL-архитектурным решением.

### 7.1. Что известно про `clk_pix`

- В целевом build **не включён** `BESM6_GOWIN_CLKDIV2`:
  `fpga/tang138k/besm6_tang138k_vga_board_8m33.ys` определяет только
  `BESM6_NO_HOSTED_MATH=1` и `BESM6_GOWIN_BUFG=1`. Поэтому работает generic
  fabric path `besm6_tang_clock.sv:235-241`:
  `pix_clk_q <= ~pix_clk_q; assign clk_pix_o = pix_clk_q;`.
- В логе путь `clk_pix` определён как `besm6_tang_clock.sv:235.13` — это ровно
  `pix_clk_q`. То есть P&R действительно использовал toggle-FF, а не
  `CLKDIV2`/`BUFG`.
- `clk_soc` идёт через явный `BUFG` (`besm6_tang_clock.sv:268-282`), SDC
  привязан к `dut.dut.u_clock.g_stub.g_soc_div.u_soc_bufg/O`.
- В chipdb GW5AST-138C для OSS-флоу:
  - ровно один размещаемый `BUFG` (`BUFG0`, `BUFG0_O`, `BUFG_O`);
  - нет BEL `CLKDIV2`/`CLKDIV` (проверка `has_5A_HCLK()` ложна; попытка
    `CLKDIV2` даёт `no BELs remaining to implement cell type 'CLKDIV2'`);
  - нет BEL `HCLK`/`DCS`;
  - `PLL` в chipdb присутствует только как имена выводов, размещаемой PLL-ячейки
    нет;
  - второй `BUFG` даёт `Unable to place cell ... no BELs remaining to implement
    cell type 'BUFG'`.
- Реальный GW5AST-138C имеет 16 глобальных тактов и 12 PLL, но OSS-chipdb их
  не моделирует. Это и есть структурный блокер.

### 7.2. Почему «сжать видео» и «централизовать делитель» не решают

- Делитель пикселя **уже** централизован логически: один `pix_clk_q` на весь
  домен. Проблема не в количестве драйверов, а в том, что его выход разведён
  общей матрицей примерно на 2700 нагрузок (`docs/fanout-report.md`; это
  netlist предыдущего прогона, но порядок величины тот же).
- Видео-пути уже локальны (x=115…151, y=47…75), но skew в одном тайле
  -2.67 ns. Значит, даже идеальное compaction не гарантирует уменьшение skew:
  nextpnr минимизирует wirelength, а не балансирует задержки клока.
- Уменьшение fanout `clk_pix` (например, перенос CPI-делителя и time-base на
  `clk_soc`) уменьшит число нагрузок и, возможно, число нарушений, но не
  превратит общую матрицу в глобальную сеть. Ожидать closure от этого нельзя.

---

## 8. Приоритетные варианты

Ни один вариант ниже **не заявляется как closure**; это план экспериментов и
направление работ.

### P0. Vendor Gowin EDA: второй глобальный такт + hold-fix

**Что делать:** собрать тот же RTL в Gowin EDA (или как минимум выполнить
vendor P&R/STA) и развести `clk_soc` и `clk_pix` на два глобальных ресурса:
`BUFG`/HCLK для `clk_soc` и второй `BUFG`/`CLKDIV2`/PLL для `clk_pix`.
Включить vendor hold-fix (вставка delay-буферов) и проверить hold по всем
углам/моделям.

**Ожидаемый эффект:** убирает структурную причину: skew падает с -2…-6 ns до
единиц десятых ns; все 10 напечатанных путей становятся положительными по
data delay (0.94…1.53 ns). Это единственный путь к **возможному** closure 109.

**Риск:** высокий: смена flow, лицензия, vendor-модели, воспроизводимость
bitstream, повторная проверка pinout/BSRAM/CDC. Vendor hold-fix может изменить
задержки и setup; closure надо доказывать заново. Гарантии нет.

### P1. OSS nextpnr: seed/beta/placer sweep (дешёвый эксперимент)

**Что делать:** прогнать P&R с `--seed 1..8`, `--placer-heap-beta 0.5/0.8/1.0`,
при необходимости `--placer-heap-no-ctrl-set`; сравнить число hold и max skew.
Текущий P&R — beta 1.0, seed 1.

**Ожидаемый эффект:** 80 → 109 между двумя прогонами показывает сильную
чувствительность к размещению; другой seed может дать меньше 109. Но это
**не** устранение причины: глобальной сети по-прежнему нет.

**Риск:** низкий по RTL, но время P&R большое; результат нестабилен и не
воспроизводим гарантированно; closure не ожидается.

### P2. RTL: перенести непиксельную логику с `clk_pix` на `clk_soc`

**Что делать (средний объём):**

1. Вынести 64-битный CPI-делитель (`div_num/div_den/div_q/div_r`, `div_busy`,
   `div_cnt`, `div_phase_q`, `div_*_q`) из `besm6_video_text` в отдельный
   модуль, тактируемый `clk_soc` (источники `cycles_i/retired_i` уже в
   `clk_soc`). `cpi_value` передавать в `clk_pix` через CDC (2-FF + handshake
   или медленный snapshot, обновление раз в кадр).
2. Вынести time-base (`tick_div`, `up_h10/up_h1/up_m10/up_m1/up_s10/up_s1`) в
   `clk_soc`, а в `clk_pix` передавать готовые BCD-цифры через CDC/snapshot.
3. По возможности вынести `status`-форматирование (которое сейчас читает
   `cpi_value`, время, retired/cycles) в `clk_soc`, оставив в `clk_pix` только
   чтение готовой `status_ram`.

**Ожидаемый эффект:** убирает пути класса `div_num`/`oct_shift`/`up_s10` и
снижает fanout `clk_pix` (~2700 нагрузок по `fanout-report.md`; делитель+time-base — заметная часть).
Может убрать 10-30 из 109, но **не** уберёт skew на оставшихся счётчиках
`vc/top1/col1` и BSRAM.

**Риск:** средний: CDC, задержка обновления статуса, возможные ошибки
когерентности; нужна симуляция и проверка, что статус не «прыгает» между
кадрами. Функция BESM-6 не меняется, но интеграция сложнее.

### P3. RTL: дробление reset/CE fanout (малый, относительно безопасный)

**Что делать:** сейчас `vid_rst` уже размножен на 4 копии
(`besm6_tang_video_ui.sv:234-252`): control, bundle CDC, FIFO CDC, video core.
Основная масса нагрузок остаётся на `vid_rst_video` (копия 3). Разбить копию 3
ещё на две группы:

- `vid_rst_video_pix` — пиксельные счётчики/`vc/hc`/BSRAM-запись;
- `vid_rst_video_rnd` — renderer/status/format/divider/time-base.

Для этого:

1. В `besm6_tang_video_ui.sv` увеличить `VID_RST_COPIES` с 4 до 5 (или 6),
   добавить `wire vid_rst_video_aux = vid_rst_copy[4];`.
2. Добавить в `besm6_video_text` вход `rst_aux` (или параметризовать два reset-
   входа) и подключить `.rst_aux(vid_rst_video_aux)`.
3. В `besm6_video_text` использовать `rst` для `hc/vc`, `hc_d1/vc_d1`,
   `fb`/`page_ram`; `rst_aux` — для renderer/status/divider/time-base
   процессов.

Все копии тактируются одним `vid_clk_i` и асинхронно сбрасываются одним
`vid_rst_async`, поэтому снимаются на одном фронте; меняется только физический
fanout. Это тот же приём, что уже применён для 4 копий.

**Ожидаемый эффект:** уменьшает reset-класс (в PNR-180959 был путь -6.36 ns на
`up_s10.RESET`); может убрать часть из 109. **Не влияет** на 8 data/2 CE путей
из top-10, потому что их skew — это `clk_pix`, а не reset.

**Риск:** низкий/средний: изменение порта модуля и всех инстансов (включая
testbench); нужна проверка, что обе копии снимаются одновременно. Функция не
меняется, если reset-группы не переключаются между собой.

### P4. RTL: уменьшить fanout CE (средний/высокий риск)

В отчёте fanout есть CE-цепь ~1239 нагрузок (`bundle_send`/захват приёмника в
CDC). Она не реплицирована намеренно: это не простой регистровый enable, а
комбинационное решение toggle-handshake. Локальная регистровая буферизация CE
может изменить последовательность CDC. **Не рекомендуется** без отдельного
CDC-анализа; ожидаемый эффект на 109 — небольшой, потому что CE-пути всё равно
упираются в clock skew.

### P5. RTL-архитектура: один такт + clock-enable (крупная переработка)

**Идея:** убрать `clk_pix` как отдельный домен: вся видео-логика на глобальном
`clk_50m` с CE 25 MHz, а `pclk` на выходе формировать как 25 MHz-сигнал
(регистр/ODDR). Тогда 25 MHz-домен перестаёт быть фабричным тактом.

**Почему это не «малое RTL-изменение»:**

- `clk_50m` в текущем OSS-флоу тоже не глобальный (единственный `BUFG` занят
  `clk_soc`); нужно либо отдать `BUFG` ему, либо строить всю иерархию CE.
- Видео-логика должна тайминг-закрываться на 20 ns вместо 40 ns; текущий
  `clk_soc` fmax 11.49 MHz (87 ns) показывает, что запас далеко не очевиден.
- Межтактовые пути `clk_soc -> clk_pix` (31.63 ns в PNR-213239) станут
  `clk_soc -> clk_50m` с периодом 20 ns; потребуется CDC/перестройка.

Это возможное направление, но не «безопасное малое изменение»; в текущем
состоянии оно скорее увеличит риск, чем закроет hold.

### P6. RTL-эксперимент: ручная задержка данных / балансировка клока

Теоретически hold можно поднять, **добавив** задержку в данные (setup-запас
12.95 ns позволяет) или построив ручное дерево буферов для `clk_pix`. Но:

- 109 путей неизвестны (напечатаны 10);
- `(* keep *)`-буферы всё равно не превращают общую сеть в глобальную;
- ручная задержка хрупка, зависит от P&R и может ухудшить setup/CDC;
- nextpnr не делает hold-fix автоматически, в отличие от vendor STA.

**Не рекомендуется** как основной путь; это допустимо только как быстрый
эксперимент на 1-2 конкретных пути после полной enumeration.

---

## 9. Отдельно: «безопасный малый RTL-патч»

Если нужен именно малый и относительно безопасный RTL-патч, то это **только
дробление reset-копии 3** (P3). Точный патч описан в §8 P3; RTL в этом анализе
не редактировался.

Что **не** является решением:

- `(* keep *)` на `pix_clk_q` — не влияет на размещение/топологию;
- `LOC` на `pix_clk_q` — может помочь конкретному seed, но не гарантирует
  баланс и может конфликтовать с placer;
- «централизовать делитель» — он уже централизован логически; проблема в
  фабричной разводке;
- «сжать видео» — пути уже локальны, skew в одном тайле -2.67 ns;
- «уменьшить fanout reset» — уже 4 копии; further split помогает только
  reset-классу.

---

## 10. Отклонённые/опасные варианты

| Вариант | Почему отклонён |
|---|---|
| Отдать единственный `BUFG` `clk_pix`, а `clk_soc` — на fabric | В PNR-100334 это дало **2110** hold на `clk_soc`, skew до -14 ns. Хуже, чем 109. |
| Второй `BUFG` | `no BELs remaining to implement cell type 'BUFG'`; chipdb даёт ровно один. |
| `CLKDIV2`/`CLKDIV` | В chipdb нет BEL; `no BELs remaining ... 'CLKDIV2'`. |
| PLL | В OSS-chipdb нет размещаемой PLL-ячейки; vendor IP не годится для OSS P&R. |
| Понизить частоту | Hold не зависит от периода; skew остаётся. |
| Объявить reset/CE false path | Это не ложные пути: reset снимается синхронно, CE реален; false path скроет реальный hazard. |
| Только seed sweep | Может уменьшить 109, но не устраняет причину; closure не гарантируется. |
| Только «сжать видео» | Пути уже в компактном регионе; skew в одном тайле -2.67 ns. |

---

## 11. Что должно считаться доказательством closure

1. Полная enumeration hold-путей (не top-10): vendor STA или nextpnr с
   расширенным отчётом; count по клокам и классам.
2. `clk_pix` на глобальной сети (skew в пределах бюджета, например |skew| <
   0.5 ns) ИЛИ документированный hold-fix, покрывающий все 109.
3. Повторный routed P&R с `hold = 0`, setup PASS по всем трём доменам,
   `timing-gate` PASS.
4. Проверка, что hold-fix не сломал setup/CDC/BSRAM и не изменил функцию
   (boot smoke, видео-страницы, print/media).
5. Для vendor-пути — воспроизводимый `.fs`, SHA-256, manifest версий.

**Сейчас ничего из этого не выполнено.** 109 hold — открытый структурный
блокер OSS-флоу, а не «мелкий RTL-баг».

---

## 12. Воспроизведение анализа

```powershell
# 1. Сводка hold
Select-String -Path `
  'C:\projects\b6-rtl-ee\fpga\tang138k\logs\138k-8m33-vga-board\pnr-20261207-213239\besm6_tang138k_vga_board_8m33-pnr-b1.0-s1.log' `
  -Pattern 'Hold/min time violations|time violation for clock|clk-skew|hold -'

# 2. Setup/hold gate
Get-Content `
  'C:\projects\b6-rtl-ee\fpga\tang138k\logs\138k-8m33-vga-board\pnr-20261207-213239\timing-gate.txt'

# 3. Что за такт clk_pix
Select-String -Path `
  'C:\projects\b6-rtl-ee-opt-hold\sv\rtl\platform\besm6_tang_clock.sv' `
  -Pattern 'pix_clk_q|BUFG|CLKDIV2'
```

Ограничение: этот анализ **не** запускал synthesis/P&R и **не** менял RTL;
все выводы о closure — только по существующим routed-артефактам.

---

## 13. Итоговая таблица «RTL vs vendor»

| Вопрос | Ответ |
|---|---|
| Все ли 109 на `clk_pix`? | Все напечатанные (10/10) и worst path — `clk_pix`; 0 warnings на `clk_soc`/`clk_50m`. Для 99 ненапечатанных — вывод по атрибуции, не полная enumeration. |
| Это данные или reset/CE? | В top-10: 8 data + 2 CE, 0 reset. В расширенной выборке 20: 10 data, 2 CE, 1 BSRAM/DPB data, 5 BSRAM clock/addr, 2 reset/CDC. |
| Это skew или логика? | Skew: во всех 20 путях `clk-skew` отрицательный и по модулю ≥ data delay; при skew=0 все 10 top-путей положительны. |
| Можно ли починить RTL? | Уменьшить число путей — да (перенос CPI/time-base, дробление reset). Закрыть все 109 RTL-only — **нет**: `clk_pix` остаётся фабричным, единственный `BUFG` занят `clk_soc`, второго глобального ресурса в OSS-chipdb нет. |
| Что нужно? | Vendor Gowin EDA со вторым глобальным тактом/PLL и hold-fix; либо крупная переработка на один такт с CE (не малая, рискованная при текущем fmax). |
| Closure заявлен? | **Нет.** 109 hold остаются; `timing-gate` FAIL. |
