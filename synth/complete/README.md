# Единый SoC: реальная попытка синтеза / lint / STA

Целевой верхний уровень: `besm6_soc_complete_top` в `sv/rtl/soc/besm6_soc_complete_top.sv`.
Снимок синтеза: **`e0ec171`** (02.12.2026); исторический снимок
`75864fb` сохранён ниже.

## Продолжение по рабочему дереву (01–02.12.2026)

В более позднем рабочем дереве ошибки порядка объявлений периферийного моста были
исправлены. Verilator lint по умолчанию для complete-top на текущем дереве теперь завершается с
**0 предупреждений** после очистки ширины media на `c577dcf`; более ранний
снимок с 204 предупреждениями (144 WIDTHEXPAND и 60 WIDTHTRUNC) исторический. Подробный
бэклог и оставшиеся риски P1/P2 — в `../roadmap.md`.
Явные значения по умолчанию устраняют ранее сообщённые защёлки math; временные
переменные имеют локальную область, и ни одного предупреждения BLKSEQ не остаётся.
Состояние подключения media теперь имеет единственного владельца процесса; три прежних
предупреждения MULTIDRIVEN исчезли. Раздельные представления ROM для выборки/данных также устраняют
три предупреждения UNOPTFLAT. `-Wno-fatal` остаётся в скрипте, но текущее
число — 0. После переписывания раннего выхода FPU Yosys проходит пакет
и падает на разборе `import` в `besm6_decoder.sv:59`; OpenSTA остаётся заблокирован
отсутствующим исполняемым файлом, liberty и отображённым netlist. Это результаты
рабочего дерева, а не результаты для исторического снимка ниже. Никакой claims об отображённом
синтезе, площади или тайминге из них не следует.

Обобщённые результаты Yosys/ABC на уровне слов — **218,153 ячейки** для SoC и
**180,831 ячейка / 1,238 FF** для CPU. Это обобщённые ячейки, а не LUT,
µm² или fmax, и они не заменяют отображённый netlist или STA.

Плагин Yosys Slang компилирует AST complete-top, но его обычный Windows
бинарник завершился с `0xC00000FD` (переполнение стека) при понижении полного проекта.
Изолированная копия со стеком 64 MiB дошла до диагностики RTL. После разделения
сообщённых конструкций асинхронного сброса и синхронной очистки повтор
всё равно падает на неконстантных/неограниченных hosted-циклах math/print при лимите
развёртывания по умолчанию 4000; предупреждения async-load также требуют проверки. Затем
циклы форматтера были ограничены, десятичные степени и приоритетные шифраторы были
переписаны с направленными проверками эквивалентности, а три предупреждения
множественных драйверов media исправлены. Промежуточный прогон Slang с лимитом
развёртывания 16000 дошёл до `check`, но сообщил о комбинационных циклах; его exit 0
использовал `check` без `-assert`, поэтому это не чистая проверка. Последующее изменение
представления ROM устраняет соответствующие предупреждения Verilator UNOPTFLAT; последующий
строгий `check -assert` Yosys/Slang на обновлённом дереве завершился с 0
и 0 структурными проблемами. После переноса временных переменных real-формата print в
комбинационную логику повтор полного `run_slang_check.ps1` завершился с
**0 ошибок, 1 предупреждением и 0 структурных проблем**. Единственное предупреждение —
отсутствующее значение асинхронной загрузки для `p_attach.i` в
`sv/rtl/services/besm6_media.sv:1121`; Slang только для CPU — 0 предупреждений / 0 проблем. Эта
проверка не является signoff по таймингу или аппаратуре.
Компиляция AST сама по себе не является результатом синтеза. Понижение и
`check` только для CPU действительно завершаются; см. `archive/synth/cpu/README.md`.

Для повтора с fail-closed `run_slang_check.ps1` вызывает плагин с
`check -assert` и явным лимитом развёртывания. На протестированной сборке Windows
обычный исполняемый файл со стеком 2 MiB переполнялся; `-Yosys <path>` может выбрать
отдельно подготовленный исполняемый файл с большим стеком. Скрипт не изменяет
и не устанавливает Yosys, не подавляет диагностику и не делает claims о тайминге.

> Общее рабочее дерево перешло на `5c398e0` и получило незакоммиченные правки
> (`besm6_service_arbiter.sv`, `besm6_guest_mmio.sv`, изменения complete
> top), пока выполнялась эта попытка. Чтобы результат был воспроизводим, каждая
> стадия ниже была повторена на чистом снимке `git archive 75864fb`
> (`%TEMP%\opencode\b6-head-75864fb`). Логи скопированы сюда с
> префиксом `head75864fb_`. Не смешивайте их с результатами более позднего дерева.

Это **чтение/элаборация/обработка/проверка/stat RTL плюс lint**, а не технологическое
отображение. Площадь, число ячеек или fmax нигде не заявляются.

## Инструментарий

Только портативные установки в пользовательской области; системные настройки не изменялись.

| Инструмент | Статус | Версия | Расположение |
| --- | --- | --- | --- |
| Yosys | доступен | 0.71+140 (git 0aea618d4) | `%TEMP%\opencode\oss-cad\oss-cad-suite\bin\yosys.exe` |
| Verilator | доступен | 5.055 devel (v5.054-449-g0697660a6) | тот же набор, `verilator_bin.exe` |
| Icarus Verilog | доступен | 12.0 (devel) | `%TEMP%\iverilog-portable\app\bin` |
| sv2v | доступен | 0.0.13 | `%TEMP%\opencode\sv2v\sv2v-Windows\sv2v.exe` |
| nextpnr | доступен | 0.11.1-134 | OSS CAD Suite |
| OpenSTA (`sta`) | **ОТСУТСТВУЕТ** | — | не поставляется в сборке OSS CAD Suite 20261130 для Windows |
| Библиотека тайминга | **ОТСУТСТВУЕТ** | — | нет `.lib`/`.liberty` нигде в `synth/`, `hardware/chips/`, `hardware/chip_specs/` |

Источник OSS CAD Suite:
`https://github.com/YosysHQ/oss-cad-suite-build/releases/download/2026-11-30/oss-cad-suite-windows-x64-20261130.tgz`
(610,536,306 байт). Набору нужны `YOSYSHQ_ROOT`, `VERILATOR_ROOT` и его
каталог `lib/` в `PATH`; скрипты задают их для каждого процесса. sv2v — отдельный
релиз с одним бинарником (`zachjs/sv2v` v0.0.13).

Запустите `pwsh -NoProfile -File synth/complete/detect_tools.ps1`, чтобы воспроизвести
таблицу. Icarus внутри набора — 14.0; скрипты запуска намеренно продолжают использовать
портативную установку 12.0, используемую тестами репозитория.

## Список исходников

`synth/complete/besm6_complete.f` перечисляет 25 синтезируемых файлов RTL (половина
тестбенча из `tests/test_besm6_soc_complete.py::SOURCES` минус
`sv/tb/besm6_media_mem_sim.sv` и `sv/tb/tb_besm6_soc_complete.sv`).
`besm6_fpu.sv` включается через `include` в `besm6_pkg.sv`, а `besm6_extracode.sv` — в
`besm6_core.sv`; у обоих есть include guards. Блок предзагрузки plusarg в `besm6_media`
находится за `BESM6_SIM_PRELOAD`, который этот поток не определяет, поэтому
память media только для симуляции и доступ к файлам в нулевой момент остаются вне потока.

`synth/complete/yosys_complete.ys` должен перечислять те же файлы;
`run_yosys.ps1` завершается с кодом 2, если два списка расходятся.

## Команды и результаты стадий (HEAD 75864fb)

Все команды выполняются из корня снимка.

| # | Стадия | Команда | Результат |
| --- | --- | --- | --- |
| 0 | Обнаружение инструментов | `pwsh -NoProfile -File synth/complete/detect_tools.ps1` | **PASS** |
| 1 | Verilator lint, по умолчанию | `pwsh -NoProfile -File synth/complete/run_verilator_lint.ps1` | **FAIL** (4 ошибки `USEBEFOREDECL`) |
| 1b | Verilator lint, триаж | тот же `-ExtraArgs '-Wno-USEBEFOREDECL'` | **PASS с предупреждениями** (257) |
| 2 | Yosys чтение/элаборация/проверка/stat | `pwsh -NoProfile -File synth/complete/run_yosys.ps1` | **BLOCKED** на `read_verilog -sv` |
| 2b | sv2v → диагностика Yosys | `sv2v`, затем Yosys на преобразованном файле | **BLOCKED** (два дальнейших блокера) |
| 3 | Элаборация RTL в Icarus | `pwsh -NoProfile -File synth/complete/run_iverilog_elab.ps1` | **PASS** |
| 4 | Направленный тестбенч Icarus | `pwsh -NoProfile -File synth/complete/run_iverilog_tb.ps1` | **PASS** (91 кейс, 474 такта) |
| 5 | Элаборация существующего SoC | `pwsh -NoProfile -File archive/synth/soc/run_iverilog_elab.ps1` | **FAIL** (устаревший `.f`, см. ниже) |
| 5b | Модульный тест существующего SoC | `python -m unittest tests.test_besm6_soc -v` | **PASS** (6 тестов) |
| 6 | OpenSTA | `pwsh -NoProfile -File synth/complete/run_opensta.ps1` | **BLOCKED** |

Логи: `synth/complete/logs/head75864fb_*`.

## Первый реальный блокер синтеза (Yosys)

```
1. Executing Verilog-2005 frontend: sv/rtl/common/besm6_pkg.sv
Parsing SystemVerilog input from `sv/rtl/common/besm6_pkg.sv' to AST representation.
sv/rtl/cpu/besm6_fpu.sv:67: ERROR: syntax error, unexpected TOK_ID
```

`besm6_pkg.sv` строка 11 делает `` `include "cpu/besm6_fpu.sv" ``, поэтому сбой происходит на
`sv/rtl/cpu/besm6_fpu.sv:67`:

```systemverilog
61:  function automatic int hb64(input logic [63:0] v);
62:    int h;
63:    h = -1;
64:    for (int j = 63; j >= 0; j = j - 1)
65:      if (v[j] && h < 0)
66:        h = j;
67:    return h;          // <-- Yosys 0.71 SV frontend rejects `return`
68:  endfunction
```

Минимальное воспроизведение (та же сборка Yosys):

```systemverilog
module t(input logic [3:0] a, output logic [3:0] y);
  function automatic int f(input logic [3:0] v);
    int h; h = 0; return h;
  endfunction
  assign y = f(a);
endmodule
```

→ `ERROR: syntax error, unexpected TOK_ID` на строке `return`.

`return` встречается **29 раз**: `besm6_fpu.sv` (4), `besm6_math.sv` (24),
`besm6_print.sv` (1). Это ограничение языка фронтенда, а не ошибка
связности RTL. Icarus и Verilator оба принимают эти файлы.

**Следующее конкретное исправление RTL:** перепишите каждую функцию так, чтобы она присваивала собственное имя вместо
`return`, например `hb64 = h;`, и преобразуйте функции с ранним выходом в
`if / else if / else` с присваиванием имени функции ровно один раз на каждом пути.
Не патчите сгенерированный файл `sv2v` и не заявляйте результат синтеза.

### Диагностический путь за парсером (не результат синтеза)

Чтобы увидеть, что ждёт за ограничением парсера, был запущен `sv2v v0.0.13` на
тех же 25 файлах (в `%TEMP%`, RTL не тронут). Это документируется только как
проба блокера; канонический прогон Yosys выше остаётся неудачным.

1. Сам `sv2v` успешен (пустой stderr).
2. Yosys на сыром выводе:
   ```
   ...\head75864fb_sv2v.v:1457: ERROR: Input port `\ext_done_i' is declared as register.
   ```
   Причина: значения по умолчанию SystemVerilog на входных портах (`input logic ext_done_i
   = 1'b0`, `besm6_core.sv:59`) понижаются sv2v в `input reg`, что
   недопустимо в Verilog и отвергается Yosys. Verilator принимает оригинал.
3. Замена `input reg` на `input wire` во временном сгенерированном файле (правка
   только для диагностики) приводит к следующему блокеру:
   ```
   ...\head75864fb_sv2v_wire.v:6053: ERROR:2nd expression of procedural for-loop is not constant!
   ```
   что соответствует `sv/rtl/services/besm6_math.sv:1104-1109`:
   ```systemverilog
   function automatic logic [191:0] pow10_192(input int k);
     logic [191:0] p;
     p = 192'd1;
     for (int i = 0; i < k; i = i + 1)   // k is a run-time input
       p = p * 192'd10;
     pow10_192 = p;
   endfunction
   ```
   Yosys требует постоянную границу цикла. Тот же шаблон есть в
   `besm6_math.sv:1206,1209,1215,1218,1228,1231,1248,1250,1255,1258` и
   `besm6_print.sv:235` (`i < k`, `i < n`, `i < p`, `i < w`, `i < clen`).

**Исправление блокеров циклов:** ограничьте каждый процедурный цикл константой времени компиляции
и защитите тело, например `for (i = 0; i < 64; i++) if (i < k) p = p *
192'd10;`, или реализуйте `pow10`/форматирование как тракт данных с фиксированным числом итераций
или таблицу поиска. Это затрагивает hosted-сервис math/print, а не ядро CPU.

## Verilator lint

Прогон по умолчанию останавливается на `besm6_periph_bridge.sv:329-330`:

```
%Error-USEBEFOREDECL: sv/rtl/soc/besm6_periph_bridge.sv:329:29: Reference to signal 'sup_service_q' before its declaration
  329 |   assign sup_service_lo_c = sup_service_q[47:0];
  335 |   logic [79:0] sup_service_q;
%Error-USEBEFOREDECL: ... 'sup_service_hi_c' ...
  330 |   assign sup_service_hi_c = sup_service_q[79:48];
  337 |   logic [31:0] sup_service_hi_c;
```

IEEE 1800-2023 требует объявления до использования. **Исправление:** переместите `logic [79:0]
sup_service_q;` и `logic [47:0] sup_service_lo_c;` / `logic [31:0]
sup_service_hi_c;` выше двух `assign` (до строки 328), или переместите два
assign ниже строки 337.

С `-Wno-USEBEFOREDECL` (только триаж) lint завершается с **257 предупреждениями**
и без дальнейших ошибок:

| Класс | Количество | Примечания |
| --- | --- | --- |
| `WIDTHEXPAND` | 125 | в основном `math` (60), `media` (17), `fpu` (15), `print` (13) |
| `WIDTHTRUNC` | 55 | в основном `math` (22), `fpu` (12), `media` (8) |
| `LATCH` | 51 | 50 в `besm6_math.sv` (локальные `always @*` на 161 и 1157), 1 в `besm6_media.sv:366` |
| `BLKSEQ` | 20 | `print` 844-911 (18), `math:1840`, `media:757` |
| `MULTIDRIVEN` | 3 | `media:744-746` `disk_unit_q`, `mounted_q`, `writable_q` |
| `UNOPTFLAT` | 3 | комбинационные циклы: `core:301` `dbg_txn_valid`, `core:305` `dbg_mem_hit`, top `:354` `boot_ov_addr` |

Намеренно не освобождёнными от предупреждений были классы `LATCH`, `MULTIDRIVEN`, `UNDRIVEN`,
`WIDTH`, `CASEINCOMPLETE`, `BLKSEQ`, `COMBDLY`, `IMPLICIT`. Освобождены с
причинами в заголовке скрипта: `DECLFILENAME`, `UNUSEDSIGNAL`, `UNUSEDPARAM`,
`PINCONNECTEMPTY`.

`MULTIDRIVEN` — реальная запись из двух процессов: конфигурация media `always_ff`
(`besm6_media.sv:291-320`) и секвенсор media `always_ff`
(`besm6_media.sv:532-760`) оба управляют `disk_unit_q`, `mounted_q`,
`writable_q`. Исправление — дать одному блоку исключительное владение (переместить записи конфигурации
в блок секвенсора или добавить единый мультиплексор владельца).

`UNOPTFLAT` означает, что Verilator не может запланировать логику; это потенциальные
комбинационные циклы, которые должен разрешить реальный прогон синтеза/STA. Подтвердите с
помощью `check` Yosys после исправления блокеров парсера.

## STA / ограничения

SDC: **`synth/complete/besm6_complete.sdc`**.

- Один такт: `create_clock -name clk -period 10.000 [get_ports clk]`
  (**заглушка 100 MHz**; генератор платы не определён).
- Заглушки `set_clock_uncertainty` 0.250 ns, `set_clock_transition`
  0.100 ns, `set_input_delay`/`set_output_delay` 2.000 ns (20% периода),
  `set_input_transition` 0.100 ns, `set_load` 0.010.
- Единственный обоснованный false path: `set_false_path -from [get_ports rst]`
  (асинхронный сброс; синхронизатора пока нет). Порты UART, SRAM, IRQ и debug
  остаются с учётом тайминга.
- Всё, помеченное `PLACEHOLDER`, должно быть заменено данными платы/технологии.

`run_opensta.ps1` отказывается запускаться без всех четырёх входов и сообщает точный
недостающий элемент. Лог попытки
`logs/head75864fb_opensta_attempt_20261130-201639.log`:

```
sta: MISSING
liberty: MISSING
netlist: MISSING
RESULT: BLOCKED
MISSING: OpenSTA (sta.exe)
MISSING: timing liberty file (-Liberty <cells.lib>)
MISSING: mapped gate-level netlist (-Netlist <netlist.v>)
timingStatus=unknown; no timing numbers produced.
```

**timingStatus = unknown.** Отсутствуют: (1) бинарник OpenSTA, (2) целевой
`.lib`/`.liberty`, (3) gate-level netlist, отображённый на эту библиотеку. Ничего из этого нет
в этом репозитории или установленном наборе. Ни одно число тайминга/площади/fmax не
заявляется.

## Проверки Icarus

- `run_iverilog_elab.ps1`: **PASS** на всех 25 файлах; только известные сообщения
  Icarus "sorry" (константные выборки в `always_*`, игнорируемый `unique`).
- `run_iverilog_tb.ps1`: **PASS**, все четыре сценария:
  - `COMPLETE_BOOT done=1 K=2010 H=0 writes=21 overlay=0`
  - `COMPLETE_BOOT_FETCH addr=2010 data=1a7ffb038602 overlay=0`
  - `COMPLETE_HELLO chars=3 2d 42 fe K=1001 H=1 retired=2`
  - `COMPLETE_MMU A=112233445566 MEM[C00]=112233445566 active=1 fault=0`
  - `COMPLETE_IRQ ack=1 vector=141 K=501 ret=1000 sup=1`
- Существующий `archive/synth/soc/run_iverilog_elab.ps1`: **FAIL**, потому что
  `archive/synth/soc/besm6_soc.f` устарел — он опускает `besm6_mmu.sv`,
  `besm6_irq_ctrl.sv`, `besm6_supervisor.sv`, которые теперь инстанцирует `besm6_soc_top`
  (`Unknown module type`, 4 ошибки). Модульный тест
  `tests.test_besm6_soc` использует собственный правильный список и **PASSES** (6 тестов).
  Исправление при желании: добавьте эти три файла в `archive/synth/soc/besm6_soc.f`.

## Упорядоченные следующие действия

1. **RTL:** замените 29 операторов `return` присваиванием имени функции
   (`fpu`, `math`, `print`). Это разблокирует канонический прогон Yosys.
2. **RTL:** переместите объявления `sup_service_*` выше их assign в
   `besm6_periph_bridge.sv` (ошибка Verilator) или задокументируйте узко ограниченное
   освобождение до исправления.
3. **RTL:** удалите значения по умолчанию у входных портов (или скорректируйте поток), чтобы
   sv2v не выдавал недопустимый `input reg`; затем ограничьте переменные циклы в
   `math`/`print`.
4. **RTL:** исправьте запись media из двух процессов и проверьте три
   комбинационных цикла.
5. **Инструментарий:** установите OpenSTA + реальную библиотеку ячеек, отобразите с помощью Yosys
   `abc -liberty`, затем запустите `run_opensta.ps1` и замените SDC-заглушку.

Не заявляйте отображённый синтез, площадь, µm² или тайминг, пока шаги 1-5 не дадут реальный
вывод инструментов. Числа обобщённых ячеек 218,153/180,831 выше не являются результатами площади или fmax;
текущее число Verilator равно 0, но это только результат lint.
