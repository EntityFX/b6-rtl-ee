# Verilator-обвязка для конвейерного ядра BESM-6

Этот каталог содержит **экспериментальный** путь сборки/запуска
`besm6_core_pipe` под Verilator. Это не замена полному регрессу из 13
примеров и не изменение RTL/TB/тестов: все файлы здесь новые.

Состояние на момент проверки:

* `besm6_core_pipe` проходит `verilator --lint-only` и `--cc` без ошибок.
* C++-harness детерминированно прогоняет ограниченную программу и совпадает
  с эталонным прогоном Icarus **строка-в-строку** по состоянию и памяти.
* Полная машина `besm6_machine` и существующий lockstep-TB проходят
  элаборацию Verilator (`--cc`), но полный прогон 13 примеров здесь **не**
  выполнялся. Утверждение «полная машина работает под Verilator» было бы
  необоснованным.

## Текущая стратегия (02.12.2026)

- **Core-harness** используется для CPU/FPU/CPI. Сборка по умолчанию:
  `OPT_FAST=OPT_GLOBAL=OPT_SLOW=-O1`.
- **Verilator полной машины:** работает через иерархическую компиляцию Verilator
  (`../verilator/hier/`), точно совпадает на `smoke`/`hello`/`assem`, но на O0 медленнее
  Icarus (`assem` 333 с против 243 с) и требует ~7,5 мин / 14,2 ГБ на сборку.
  Это эквивалентностный путь, не ускоритель регрессии; полные `.dub` для
  скорости остаются на Icarus. Детали — `../docs/verilator.md`.
- Полные 13 на Verilator **не заявлены**; `assem` на O0 не уложился в 120 с,
  `hello` требует отдельного print-scheduling фикса.

### A/B стенда ядра

| Уровень | Сборка | Пиковая RAM | Циклов ALU/с | Циклов FPU/с |
|---|---:|---:|---:|---:|
| `-Os` | 25,1 с | 1922 МБ | 448 482 | 425 169 |
| `-O1` | **15,4 с** | **1896 МБ** | 508 399 | 511 738 |
| `-O2` | 26,3 с | 1946 МБ | 517 259 | 539 701 |
| `-O3` | 26,3 с | 1948 МБ | 537 432 | 552 295 |

`build_ab.ps1` воспроизводит эту таблицу.

## Что проверено

### 1. Осуществимость

| Цель | Команда | Результат |
| --- | --- | --- |
| `besm6_core_pipe` | `verilator_bin --lint-only -Wno-fatal -Isv/rtl --top-module besm6_core_pipe sv/rtl/cpu/besm6_core_pipe.sv` | exit 0, предупреждений нет |
| `besm6_core_pipe` | `verilator_bin --cc ...` | exit 0, ~1.0 с |
| `besm6_cpu_top_pipe` | `--lint-only ... --top-module besm6_cpu_top_pipe` | exit 0 |
| `besm6_machine` (весь `besm6_rtl.f`) | `--cc ... --top-module besm6_machine` | exit 0, только `PINMISSING`; 68.5 с, 291 МБ C++, ~5.1 ГБ RAM |
| `besm6_core_pipe_lockstep_tb` | `--cc --timing ...` | exit 0; `MULTIDRIVEN`/`PINMISSING`/`WIDTHDIGITS` — предупреждения |

Что **не** является блокером для `besm6_core_pipe`:

* пакеты `besm6_pkg` / `besm6_fpu_pkg` — поддерживаются;
* интерфейсов (`interface`) в ядре нет, порты памяти — обычные `logic`;
* `$readmemh` и `$value$plusargs` встречаются только в TB, не в RTL, и
  Verilator их принимает (`--cc --timing` для lockstep-TB проходит);
* `#5` в TB требует опции `--timing`; C++-harness тактируется вручную и в
  `--timing` не нуждается;
* предупреждения `PINMISSING`, `MULTIDRIVEN`, `WIDTHDIGITS` не фатальны.

### 2. Ограниченная нагрузка

Используются две программы из существующего
`sv/tb/besm6_core_pipe_lockstep_tb.sv`, закодированные тем же
`enc()`/`poke()`:

* `prog_mem.mem` — `program_memory()` (`+PROG=2`): загрузки, сохранения,
  нулевой адрес, продвижение из store buffer;
* `prog_alu.mem` — `program_alu_chain()` (`+PROG=1`): ALU-цепочка,
  RAW/WAW-зависимости, M-индексы.

Обе программы заканчиваются переходом на самих себя, поэтому счётчик retired
ограничивает прогон. По умолчанию `RETIRES=48`.

## Menu/job TB

Полный menu/job-тестбенч (`tb_besm6_menu_job_run`) собирается под Verilator
`--binary --timing` скриптом [`menu/build_menu_job.ps1`](menu/build_menu_job.ps1);
запуск — через `tools/prove_menu_job_run.py --verilator-exe`. Подробности,
измерения и текущий блокер — в [`menu/README.md`](menu/README.md).

## Требования и версии

Проверено на этой машине:

* OSS CAD Suite: `%TEMP%\opencode\oss-cad\oss-cad-suite`
* Verilator: `5.055 devel rev v5.054-449-g0697660a6 (mod)`
* g++: MinGW-W64 x86_64-ucrt-posix-seh, Brecht Sanders r3, **16.2.0**
* GNU make: `mingw32-make` 4.4.1
* Icarus Verilog (эталон): **12.0** devel
  (`%TEMP%\iverilog-portable\app\bin`) — см. ограничения ниже
* PowerShell 5.1 / 7

Обязательные переменные/пути задаёт `build.ps1`; вручную их можно
переопределить:

* `OSS_CAD_SUITE` — каталог oss-cad-suite;
* `MINGW_BIN` — каталог с `g++.exe` и `mingw32-make.exe`
  (по умолчанию `C:\mingw64\bin`);
* `VERILATOR_JOBS` — параллелизм make (по умолчанию 4).

## Сборка

```powershell
cd C:\projects\b6-rtl-ee
powershell -NoProfile -ExecutionPolicy Bypass -File verilator\build.ps1
```

Чистая сборка (проверено): **24.65 с**. Результат:
`verilator\build\Vbesm6_core_pipe.exe`.

`build.ps1 -Clean` удаляет `verilator\build` и пересобирает всё.

### FAST/DEV режим (опционально)

Путь по умолчанию и его артефакты не меняются. Для цикла разработки можно
включить `-Fast`: `-O1`, `--output-split 1000 --output-split-cfuncs 100`,
параллелизм make с учётом свободной RAM, отсутствие трассировки и отдельный
стабильный каталог `verilator\build_fast`.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File verilator\build.ps1 -Fast
powershell -NoProfile -ExecutionPolicy Bypass -File verilator\verify.ps1 -Fast
# самый быстрый C++ (медленнее симуляция):
powershell -NoProfile -ExecutionPolicy Bypass -File verilator\build.ps1 -Fast -Opt 0
```

Полные команды, ожидаемый эффект и риски — в
[`FAST_DEV.md`](FAST_DEV.md). Тот же режим есть у `verilator\hybrid`,
`verilator\hier` и `verilator\video`.

## Запуск

```powershell
cd C:\projects\b6-rtl-ee\verilator
$env:PATH = "C:\mingw64\bin;$env:PATH"
.\build\Vbesm6_core_pipe.exe --mem prog_mem.mem --retires 48
```

Параметры:

* `--mem FILE` — разрежённый образ `$readmemh` (`@адрес`, затем 48-битные слова);
* `--retires N` — остановиться после N архитектурных retired;
* `--max-cycles N` — страховочный предел тактов (по умолчанию 100000).

Стенд печатает в stdout детерминированный дамп:

```
STATE retired=... cycles=... K=... H=... A=... Y=... R=... C=... AC=...
M01=...            (M1..M15)
SUP ...
WRITES n=...
WRITE ...
MEMCOUNT n=...
MEM <addr> <word>
```

В stderr — только диагностика замера (`WALL_S`, `CYCLES_PER_S`), поэтому
stdout можно сравнивать с эталоном побайтно.

## Сравнение с Icarus/эталоном

```powershell
cd C:\projects\b6-rtl-ee
powershell -NoProfile -ExecutionPolicy Bypass -File verilator\verify.ps1 -TimingRetires 50000
```

`verify.ps1`:

1. собирает `verilator\ref_tb.sv` (Icarus) с тем же `besm6_core_pipe`;
2. запускает Icarus и Verilator на одном и том же `.mem`;
3. сравнивает вывод построчно (с фильтрацией служебной строки `$finish`);
4. по желанию меряет реальное время (wall-clock) на большем числе retired.

Фактический результат при `RETIRES=48`:

| образ | retired | cycles | K | A | записей в память | ненулевых слов | строк сравнения |
| --- | ---: | ---: | ---: | --- | ---: | ---: | ---: |
| `prog_mem.mem` | 48 | 170 | `0027` | `0000000000ff` | 3 | 13 | 35 |
| `prog_alu.mem` | 48 | 106 | `0030` | `00000000577c` | 0 | 18 | 37 |

`prog_mem.mem`, порядок записей (commit order):

```
retired=3  addr=0200 data=000000000204
retired=6  addr=0201 data=000000000000
retired=11 addr=0202 data=000000000000
```

Вывод `verify.ps1`:

```
PASS prog_mem.mem lines=35
PASS prog_alu.mem lines=37
ALL COMPARISONS PASS
```

Дополнительно существующий lockstep-TB (golden `besm6_core` против
`besm6_core_pipe`) под Icarus даёт:

```
PIPE_LOCKSTEP PASS prog=1 retired=48 memory_writes=0
PIPE_LOCKSTEP PASS prog=2 retired=48 memory_writes=3
```

То есть цепочка такая: Verilator-состояние = Icarus-состояние
`besm6_core_pipe`, а lockstep-TB подтверждает, что `besm6_core_pipe`
совпадает с эталоном на этих же программах.

## Замеры реального времени (wall-clock)

Нагрузка: `prog_mem.mem`, `--retires 50000` (100000 тактов; после
начальной цепочки крутится переход на себя, 2 такта на retire). Замер — полное
время процесса, один прогон на точку:

| прогон | Icarus | Verilator | отношение |
| --- | ---: | ---: | ---: |
| 1 | 17.016 с, 5 877 тактов/с | 0.317 с, 315 177 тактов/с | **53.63x** |
| 2 | 16.478 с, 6 069 тактов/с | 0.335 с, 298 773 тактов/с | **49.23x** |
| 3 | 16.247 с, 6 155 тактов/с | 0.367 с, 272 818 тактов/с | **44.32x** |

Медиана отношения — около **49x**, разброс 44–54x. Внутренний замер самого
цикла симуляции Verilator в прогоне 1: 0.271 с, 368 881 тактов/с
(без старта процесса).

Это **не** оценка ускорения полной машины: измерен только
`besm6_core_pipe` на ограниченной программе. Экстраполяция на 13 примеров
или на `besm6_machine` без отдельного замера некорректна.

## Ограничения и известные проблемы окружения

1. **Perl-обёртка `verilator`.** В OSS CAD Suite `bin\verilator` — это
   perl-скрипт, а perl в PATH нет. `build.ps1` вызывает
   `bin\verilator_bin.exe` напрямую.
2. **ABI libstdc++ в MinGW 16.2.0.** Сборка падает на
   `undefined reference to std::__cxx11::basic_string<...>::basic_string(basic_string&&)`.
   Лечится флагом `-D_GLIBCXX_USE_CXX11_ABI=0` для всех единиц
   трансляции; `build.ps1` передаёт его через `-CFLAGS`.
3. **`verilated.mk` требует POSIX `sh`.** Рецепт архивации использует
   `test`, `cat`, `xargs`, `rm`. Нужен `sh.exe` из Git for Windows;
   `build.ps1` находит его и передаёт `SHELL=...` в make.
4. **Backslash в `VERILATOR_ROOT`.** Так как make-рецепты исполняет `sh`,
   путь в `-I` с `\` превращается в мусор. `build.ps1` задаёт
   `VERILATOR_ROOT` и все пути Verilator через `/`.
5. **`sc_time_stamp()`.** При линковке mingw требует этот необязательный
   символ; `sim_main.cpp` определяет его как `0.0`.
6. **Icarus 14 из OSS CAD Suite.** `vvp` 14 на этой машине падает с
   `0xC0000005` при перенаправлении stdout (и иногда через batch).
   `verify.ps1` предпочитает переносимый Icarus 12
   (`%TEMP%\iverilog-portable\app\bin`), который используется и в
   `tools/rtl_sim.py`.
7. **Разница в подсчёте тактов у Icarus.** Icarus в active-области может
   увидеть старое `retired` и сделать лишний такт; `ref_tb.sv` ждёт `#1`
   после каждого posedge, чтобы сравнение `cycles` было честным.
8. **RTL не менялся.** `sim_main.cpp` и `ref_tb.sv` — новые файлы; сам
   `besm6_core_pipe` и существующие TB не редактировались.

## Что не сделано / следующие шаги

* Нет C++-harness для `besm6_cpu_top_pipe` и `besm6_machine` (только
  проверена элаборация `--cc`).
* Не запускался полный набор из 13 примеров и не проверялась
  `+DISK`/`+TAPE`/media-подсистема под Verilator.
* Нет трассировки/VCD и coverage.
* Следующий разумный шаг: собрать `besm6_machine` с `--cc` и C++-моделью
  памяти/сервисов, затем прогнать `hello.mem`/`smoke.mem` и сравнить
  `MACHINE_CHARS`/`MACHINE_HALT` с Icarus. После этого — измерить
  `examples/b/hello.dub` и только затем говорить о полной машине.
* Для CI: кэшировать `verilator\build` и добавить `verify.ps1` как
  отдельную ограниченную задачу, не заменяя полный Icarus-регресс.
