# Обобщённая таблица stat для текущего дерева

Измерено обобщённым словесным потоком Yosys 2026-12-03.

- Дерево: `C:\projects\b6-rtl-ee`, снимок кода `f8236e5` (тот же RTL, что текущий
  HEAD `77f45b1`; после измерения изменились только документы).
- Инструмент: Yosys 0.71+140 (git `0aea618d4`, OSS CAD Suite), фронтенд Slang.
- Область: обобщённые ячейки Yosys (`$_AND_`, `$_MUX_`, `$_DFF*`, ...). **Это
  не LUT, не um^2 и не fmax.** ABC9 и `synth_xilinx` не использовались.
  Liberty/технологическое отображение не задействованы.
- Только новые файлы в `synth/stat/`; RTL, тесты и документы не изменялись.

## Поток

Каждая строка использует одни и те же проходы:

```text
read_slang --single-unit -I sv/rtl <sources> [defines] [blackboxes] --top <top>
synth -noabc -noshare -top <top>
stat
stat -tech cmos
```

`stat` даёт число ячеек/FF; `stat -tech cmos` добавляет встроенный в Yosys прокси
транзисторов CMOS. Прокси — оценка (`... +` в логе), а не площадь
библиотеки и не число wire-load/тайминга.

## Результаты

| # | Верхний уровень / конфигурация | Определения | Ячейки | FF | Типы ячеек FF | Прокси CMOS | Wall time | Статус |
|---|---|---|---:|---:|---|---:|---:|---|
| 1 | `besm6_core_pipe` | нет | **76 212** | **2 960** | `$_DFFE_PP0P_` 2650, `$_DFFE_PP1P_` 17, `$_DFF_PP0_` 292, `$_DFF_PP1_` 1 | 705 386+ | 48.8 s | PASS |
| 2 | `besm6_core` (golden) | нет | **181 304** | **1 239** | `$_DFFE_PP0P_` 1207, `$_DFF_PP0_` 31, `$_DFF_PP1_` 1 | 1 612 718+ | 134.5 s | PASS |
| 3 | `besm6_fpu_unit` | нет | **59 821** | **633** | `$_DFFE_PP0P_` 627, `$_DFFE_PP1P_` 5, `$_DFF_PP0_` 1 | 562 476+ | 31.2 s | PASS |
| 4 | `besm6_machine` area | `BESM6_PIPE_CORE`, `BESM6_EXTERNAL_SERVICES` | **78 054** | **3 045** | `$_DFFE_PP0P_` 2735, `$_DFFE_PP1P_` 17, `$_DFF_PP0_` 292, `$_DFF_PP1_` 1 | 721 804+ | 51.2 s | PASS |
| 5 | `besm6_machine` services | `BESM6_PIPE_CORE`, `BESM6_HYBRID_MEDIA`, `besm6_media_dpi` в чёрном ящике | - | - | - | - | 1636.1 s | **FAIL (exit -1)** |
| 6 | `besm6_soc_complete_top` | - | - | - | - | - | - | **не запускался (пропущен)** |

FF — сумма ячеек `$_DFF*`, `$_DFFE*` и `$_SDFF*`, требуемая
задачей. Четыре успешных прогона не содержат ячеек `$_SDFF*` или `$_ALDFFE*`, поэтому
столбец FF также является общим числом последовательностных ячеек для этих строк. Некоторые
более старые заметки перечисляют `$_ALDFFE_PPP_` отдельно для других потоков; этот класс ячеек
исключён правилом подсчёта выше.

Строка 4 — обёртка `besm6_machine` вокруг конвейерного ядра со всеми hosted-
сервисами, удалёнными. Дельта обёртки относительно строки 1 — **+1 842 ячейки / +85 FF**
(78 054 - 76 212 = 1 842; 3 045 - 2 960 = 85).

### Дельта относительно запрошенных базовых линий

| # | Цель | Базовые ячейки | Измерено | Дельта | Базовые FF | Измерено FF | Дельта |
|---|---|---:|---:|---:|---:|---:|---:|
| 1 | `besm6_core_pipe` | 76 212 | 76 212 | **0 (0.00 %)** | ~2 960 | 2 960 | 0 |
| 2 | `besm6_core` | 180 831 | 181 304 | **+473 (+0.26 %)** | 1 238 | 1 239 | **+1** |
| 3 | `besm6_fpu_unit` | 59 840 | 59 821 | **-19 (-0.03 %)** | - | 633 | - |
| 4 | `besm6_machine` area | 79 456 | 78 054 | **-1 402 (-1.76 %)** | 3 071 | 3 045 | **-26 (-0.85 %)** |

Числа текущего дерева для строк 1-4 также согласуются с закоммиченной сводкой в
`docs/microarchitecture.md` раздел 9.2. Небольшие отличия от более старых
публичных базовых линий для `besm6_core` (180 831 / 1 238) и `besm6_fpu_unit`
(59 840) поэтому являются значениями текущего дерева, а не изменением потока.

## Не измерено

### Строка 5: `besm6_machine` services

Результат: **FAIL, код выхода -1**, 1636.1 s wall, без вывода `stat`. Лог Yosys
имеет размер 9 476 245 байт и обрывается внутри скрипта `synth`:

```text
2.9.  Executing WREDUCE pass (reducing word size of cells).
2.10. Executing PEEPOPT pass (run peephole optimizers).
2.11. Executing OPT_CLEAN pass (remove unused cells and wires).
```

Строки `ERROR:` нет и `stat` нет, поэтому для этой конфигурации не существует числа
ячеек/FF/CMOS. Лог уже содержит очень большое 192-битное развёртывание
из `besm6_math` (например `Removed top 151 bits (of 192)` и сгенерированные
имена ячеек выше `$procmux$1500000`), поэтому это ограничение ресурсов/потока во время
элаборации/оптимизации, а не завершённый синтез. Параллельный прогон services
из отдельного потока area на том же хосте также завершился с `-1`; хост имеет
24 GB RAM, и была активна другая задача Yosys. Эта строка сообщается как заблокированная,
а не оценённая.

### Строка 6: `besm6_soc_complete_top`

Не запускалась. Complete top строго больше строки 5: он добавляет шину,
MMU, boot ROM/copy, IRQ/supervisor, UART, таймер и плотную модель `besm6_media`,
и использует golden-ядро. Поскольку меньшая конфигурация services
уже завершается за 27 мин без netlist/stat, complete top не
удовлетворяет условию «завершается разумно» для этого прогона. Более ранние попытки в
репозитории (`archive/synth/synthesis-attempt/README.md`) документируют тот же класс
сбоя: переполнение стека SAT-share через ~2 ч 50 мин для потока полного SoC по умолчанию,
и exit 3 в `techmap` для облегчённого потока на 192-битной математике. Здесь не заявляется
ни одно число.

## Точные команды

Сначала задайте окружение набора, затем запускайте из корня репозитория:

```powershell
$suite = "$env:TEMP\opencode\oss-cad\oss-cad-suite"
$env:YOSYSHQ_ROOT = $suite
$env:PATH = "$suite\bin;$suite\lib;$env:PATH"
Set-Location C:\projects\b6-rtl-ee
New-Item -ItemType Directory -Force "$env:TEMP\opencode\stat" | Out-Null
```

### Строка 1 - `besm6_core_pipe`

```powershell
$src = @('sv/rtl/cpu/besm6_core_pipe.sv')
yosys -l "$env:TEMP\opencode\stat\core_pipe_synth.log" -p `
  "read_slang --single-unit -I sv/rtl $($src -join ' ') --top besm6_core_pipe; synth -noabc -noshare -top besm6_core_pipe; stat; stat -tech cmos"
```

`besm6_core_pipe.sv` включает `besm6_pkg.sv`, `besm6_fpu_unit.sv` и конвейерные
блоки через include guards, поэтому одного исходного файла достаточно.

### Строка 2 - `besm6_core`

```powershell
$src = @(
  'sv/rtl/common/besm6_pkg.sv'
  'sv/rtl/cpu/besm6_decoder.sv'
  'sv/rtl/cpu/besm6_alu.sv'
  'sv/rtl/cpu/besm6_address_unit.sv'
  'sv/rtl/cpu/besm6_memory_if.sv'
  'sv/rtl/cpu/besm6_control.sv'
  'sv/rtl/cpu/besm6_arch_regs.sv'
  'sv/rtl/services/besm6_extracode.sv'
  'sv/rtl/cpu/besm6_core.sv'
)
yosys -l "$env:TEMP\opencode\stat\core_synth.log" -p `
  "read_slang --single-unit -I sv/rtl $($src -join ' ') --top besm6_core; synth -noabc -noshare -top besm6_core; stat; stat -tech cmos"
```

### Строка 3 - `besm6_fpu_unit`

```powershell
$src = @('sv/rtl/cpu/besm6_fpu_unit.sv')
yosys -l "$env:TEMP\opencode\stat\fpu_synth.log" -p `
  "read_slang --single-unit -I sv/rtl $($src -join ' ') --top besm6_fpu_unit; synth -noabc -noshare -top besm6_fpu_unit; stat; stat -tech cmos"
```

`besm6_fpu_unit.sv` включает `besm6_pkg.sv` (который включает `besm6_fpu.sv`).

### Строки 4 и 5 - `besm6_machine`

Фронтенд Slang Yosys 0.71 отвергает закоммиченный `always_ff` в
`sv/tb/system/besm6_machine.sv:473`:

```text
sv/tb/system/besm6_machine.sv:474: ERROR: condition cannot be matched to any signal
from the event list
```

Блок — `always_ff @(posedge clk or posedge rst)` с
`if (rst || clear_i)`, и `clear_i` отсутствует в списке событий. RTL не
редактируется. Скопируйте его и выполните сохраняющее семантику разделение, используемое потоком
area:

```powershell
$work = "$env:TEMP\opencode\stat\work"
New-Item -ItemType Directory -Force $work | Out-Null
$text = Get-Content -LiteralPath 'sv/tb/system/besm6_machine.sv' -Raw
$pattern = '    if \(rst \|\| clear_i\)(\r?\n)      xc_unsup_q <= 1''b0;'
if ([regex]::Matches($text, $pattern).Count -ne 1) {
  throw 'expected exactly one rst || clear_i xc_unsup_q branch'
}
$text = [regex]::Replace($text, $pattern,
  '    if (rst)$1      xc_unsup_q <= 1''b0;$1    else if (clear_i)$1      xc_unsup_q <= 1''b0;')
Set-Content -LiteralPath "$work\besm6_machine.sv" -Value $text -NoNewline
```

Единственное отличие от закоммиченного RTL — это разделение (`if (rst) ... else if
(clear_i) ...` вместо `if (rst || clear_i) ...`).

```powershell
$workf = $work -replace '\\', '/'
$src = @(
  'sv/rtl/common/besm6_pkg.sv'
  'sv/rtl/cpu/besm6_decoder.sv'
  'sv/rtl/cpu/besm6_alu.sv'
  'sv/rtl/cpu/besm6_address_unit.sv'
  'sv/rtl/cpu/besm6_memory_if.sv'
  'sv/rtl/cpu/besm6_control.sv'
  'sv/rtl/cpu/besm6_arch_regs.sv'
  'sv/rtl/services/besm6_extracode.sv'
  'sv/rtl/cpu/besm6_fpu_unit.sv'
  'sv/rtl/cpu/besm6_core.sv'
  'sv/rtl/cpu/besm6_core_pipe.sv'
  'sv/rtl/cpu/besm6_cpu_top_pipe.sv'
  'sv/rtl/services/besm6_math.sv'
  'sv/rtl/services/besm6_print.sv'
  'sv/rtl/services/besm6_media.sv'
  'sv/rtl/services/besm6_media_dpi.sv'
  'sv/rtl/services/besm6_xc_wrapper.sv'
  "$workf/besm6_machine.sv"
)
$common = "read_slang --single-unit -I sv/rtl $($src -join ' ')"
```

Конфигурация area:

```powershell
yosys -l "$env:TEMP\opencode\stat\machine_area_synth.log" -p `
  "$common -D BESM6_PIPE_CORE -D BESM6_EXTERNAL_SERVICES --top besm6_machine; synth -noabc -noshare -top besm6_machine; stat; stat -tech cmos"
```

Конфигурация services (прогон, который упал):

```powershell
yosys -l "$env:TEMP\opencode\stat\machine_services_synth.log" -p `
  "$common -D BESM6_PIPE_CORE -D BESM6_HYBRID_MEDIA --blackboxed-module besm6_media_dpi --top besm6_machine; synth -noabc -noshare -top besm6_machine; stat; stat -tech cmos"
```

`besm6_media_dpi.sv` не может быть понижен Slang (понижение вызова DPI-C падает на
его строке 423), поэтому он передаётся как чёрный ящик точно как в более раннем измерении
area. Его собственный
маленький управляющий FSM поэтому не подсчитывается; опубликованная площадь services была бы
нижней границей, если бы этот прогон завершился. Плотный массив `besm6_media` не
инстанцируется при `BESM6_HYBRID_MEDIA`.

## Логи

Сырые логи Yosys находятся в `%TEMP%\opencode\stat\`:

| Файл | Байты | Назначение |
|---|---:|---|
| `fpu_synth.log` | 1 565 254 | строка 3 |
| `core_pipe_synth.log` | 1 904 467 | строка 1 |
| `core_synth.log` | 3 508 719 | строка 2 |
| `machine_area_synth.log` | 2 471 079 | строка 4 |
| `machine_services_synth.log` | 9 476 245 | строка 5, обрезан из-за exit -1 |
| `work\besm6_machine.sv` | - | пропатченная копия machine (только временная) |

Каждый успешный лог содержит `Build succeeded: 0 errors` (строки machine
также содержат 13 предупреждений о неподключённых выходах из `besm6_xc_wrapper`, которые
не влияют на число ячеек/FF).
