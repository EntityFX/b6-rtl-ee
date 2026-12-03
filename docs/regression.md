# RTL regression: `.dub`, Dhrystone и DMIPS

Дата: 03.12.2026. Ниже — **hosted/diagnostic fixtures**, а не native MONSYS
boot и не аппаратная готовность.

## Текущий gate (03.12.2026, слитый main)

13 уникальных `.dub` прогнаны тремя группами; все — **PASS exact** (STOP;
state/memory/output совпали с C#). Это golden core, default 32K.

| Пример | retired | cycles | CPI |
|---|---:|---:|---:|
| algol | 787 666 | 3 409 143 | 4,328 |
| assem | 880 206 | 3 737 457 | 4,246 |
| b/fibonacci | 7 887 113 | 33 639 812 | 4,265 |
| b/hello | 5 735 543 | 24 747 285 | 4,315 |
| bemsh | 1 043 000 | 4 560 559 | 4,373 |
| dhrystone-baseline-ftn | 6 998 824 | 28 765 512 | 4,110 |
| dhrystone-baseline | 5 623 553 | 23 128 638 | 4,113 |
| dhrystone-num1-ftn | 7 001 021 | 28 774 371 | 4,110 |
| dhrystone-num10-ftn | 7 018 051 | 28 843 429 | 4,110 |
| forex | 1 326 148 | 5 672 280 | 4,277 |
| fortran | 1 365 277 | 5 823 447 | 4,265 |
| ftn | 1 309 483 | 5 553 184 | 4,241 |
| pascal | 1 600 097 | 6 867 621 | 4,292 |
| **Итого** | **48 575 982** | **203 522 738** | **4,190** |

Агрегат совпадает с ранее зафиксированным golden baseline
(203 522 738 cycles, CPI 4,190), что подтверждает отсутствие регрессии.
Pipeline-агрегат — 134 865 677 cycles, CPI 2,776 (таблица ниже, union трёх
прогонов).

Полный suite на текущем дереве: **348 ran, 346 OK, 2 skipped,
0 failures/errors**; оба skip — opt-in long pipeline `.dub`
(`BESM6_PIPE_DUB=1`, `BESM6_PIPE_DUB_HELLO=1`), не missing fixtures.
Clean checkout — **345 ran, 337 OK, 8 skipped, 0 failures**; fast CI —
**24 ran, 0 skipped**.

## PASS semantics

PASS в таблицах этого документа означает: RTL дошёл до STOP, финальные
`K/H/A/Y/R/C-active` (историческое ApplyC; `c_active`) и все 32768 слов памяти
совпали с C#. Для прогонов через `tools/dub_regression.py` PASS дополнительно
требует точного совпадения декодированного вывода.

Это не полная сверка каждой инструкции и не lockstep: C# и RTL исполняются
независимо. `M1..M15` репортируются и дают warning при отличии, но не входят в
обязательные проверки PASS. `c_active` в halt-строке harness не печатается,
поэтому в runner это информационное поле.

## Runner `tools/dub_regression.py`

`tools/dub_regression.py` запускает найденные `examples/**/*.dub` через hosted
C# reference (`tools/CSharpBridge`) и RTL harness `besm6_machine_tb`, затем
сравнивает финальное состояние, финальную память и декодированный вывод.

Для каждого job создаётся свежий каталог ниже `--out-root`:

1. экспорт load-time C# fixture и запуск C# reference через
   `tools/CSharpBridge` (built `.exe`, иначе `dotnet run --project`);
2. конвертация fixture в RTL-образы через `tools/export_rtl_fixture.py` и
   перезапись drum-образов по абсолютным адресам банков (`+DRUM1` ждёт
   `@008000`, потому что `$readmemh` использует абсолютные индексы массива);
3. маппинг media на plusargs симулятора (см. ниже);
4. одна компиляция `besm6_machine_tb` и запуск каждого job с `+EXPECT=3`,
   `+BOOTK` из fixture, `+MAXC`, `+PRINT_DEFERRED=1`, `+CHAROUT` и
   `+DUMPMEM`; с `--hybrid-exe PATH` компиляция пропускается и запускается
   готовый hybrid machine executable с теми же plusargs, парсером и
   сравнениями;
5. сравнение STOP/blocker/timeout, `K/H/A/Y/R/C`, финальной памяти 32K слов и
   декодированного вывода `*64`/`*71` с C# reference.

### Usage

```powershell
# Discover jobs without running them.
python -X utf8 tools/dub_regression.py --list --out-root "$env:TEMP\dub-reg"

# One short job with explicit limits.
python -X utf8 tools/dub_regression.py `
  --out-root "$env:TEMP\dub-reg" --only assem `
  --instr-limit 2000000 --maxc 6000000

# All 13 jobs. Use a fresh root; each invocation creates a new run directory.
python -X utf8 tools/dub_regression.py --out-root D:\besm6-regression

# All jobs through a prebuilt hybrid Verilator executable (no Icarus compile;
# same plusargs and comparisons).
python -X utf8 tools/dub_regression.py --out-root "$env:TEMP\dub-hybrid" `
  --hybrid-exe "$env:TEMP\opencode\vlmachine\hybrid\build\Vbesm6_machine_tb.exe"
```

### Required inputs

- C# repository containing `tapes/` (`--csharp-repo`, default `../besm6.net`
  рядом с проектом);
- built `tools/CSharpBridge/bin/Release/net8.0/CSharpBridge.exe` либо `dotnet`
  в `PATH` (`--csharp-mode`, `--csharp-exe`);
- Icarus Verilog (`IVERILOG_BIN`, `--iverilog-bin` или discoverable install);
  с `--hybrid-exe` Icarus не нужен.

`--only`/`--exclude` принимают glob, имя файла или подстроку относительного
пути. `--pattern` меняет discovery glob. `--run-id` задаёт имя run-каталога;
существующий каталог никогда не переиспользуется. Результаты пишутся как
`<run>/summary.json`, `<run>/summary.md` и `<run>/<job>/result.json`.

### Flags

| Флаг | По умолчанию | Назначение |
|---|---|---|
| `--out-root PATH` | — (обязателен, кроме `--list`) | корень нового run-каталога |
| `--run-id NAME` | `run-<timestamp>-<pid>` | имя run-каталога, должен быть новым |
| `--pattern GLOB` | `examples/**/*.dub` | glob job'ов относительно корня проекта |
| `--only FILTER` | — | только совпавшие job'ы; repeatable |
| `--exclude FILTER` | — | исключить совпавшие job'ы; repeatable |
| `--list` | off | показать найденные job'ы и выйти |
| `--instr-limit N` | `20000000` | лимит инструкций C# reference |
| `--maxc N` | `40000000` | лимит тактов RTL (`+MAXC`) |
| `--csharp-repo PATH` | `../besm6.net` | каталог с `tapes/` |
| `--csharp-mode` | `auto` | `auto`, `exe` или `dotnet` |
| `--csharp-exe PATH` | — | явный CSharpBridge executable |
| `--csharp-timeout S` | `1800` | host timeout одного C# запуска |
| `--export-timeout S` | `300` | timeout `export_rtl_fixture.py` |
| `--sim-timeout S` | `7200` | host timeout одного `vvp` запуска |
| `--compile-timeout S` | `900` | timeout одной компиляции Icarus |
| `--iverilog-bin DIR` | — | каталог с `iverilog.exe`/`vvp.exe` |
| `--hybrid-exe PATH` | — | prebuilt hybrid Verilator executable вместо Icarus; plusargs, parser и comparisons те же |
| `--pipe-core` | off | компилировать с `-DBESM6_PIPE_CORE` (pipeline CPU) |
| `--define NAME` | — | дополнительный Verilog define; repeatable |
| `--max-report N` | `10` | максимум diff-строк на одно сравнение |

`--pipe-core`/`--define` — опции сборки Icarus; с `--hybrid-exe` они
игнорируются с warning (нужно пересобрать hybrid exe).

### Statuses

| Status | Meaning |
|---|---|
| `PASS` | RTL reached STOP and K/H/A/Y/R/C, every final-memory word and the decoded output match C#. |
| `BLOCKED` | Trap, stalled blocker, or STOP with a failed required comparison. |
| `UNSUPPORTED` | Unsupported RTL opcode, or a fixture mount the current simulation memory model cannot represent. |
| `TIMEOUT` | RTL hit `+MAXC`, or the C# reference hit its instruction limit. |
| `TOOL_ERROR` | Build/export/parse/invocation failure, including a missing input image. |

M1..M15 reported and warned about on mismatch, but they are not part of the
required `PASS` checks. The harness halt line does not print C-active
(historical ApplyC / `c_active`), so that field is also informational only.

### Media mapping

Инструмент читает initial mounts из C# fixture и отказывается изобретать mount:

- `Disk` unit 24 -> `+DISK` с `+TAPE_ID` и `+DISK_RW`;
- другие `Disk` units (например, B tape на unit 31) ->
  `+VOLUME1`/`+VOLUME2` с `_ID`, `_RW` и `_PRESENT`;
- известные runtime tapes, запрошенные job'ом, но отсутствующие в load-time
  fixture (`bemsh.739`, `b.7`, `librar.12/37`) -> следующий свободный
  `+VOLUME<n>` с реальным `TapeImage` volume id; отсутствующий образ или
  исчерпанные слоты — явная ошибка, никогда не fake mount;
- `Drum` units 0/1/14/16/17 -> `+DRUM0/1/14/16/17`.

Drum hex images перезаписываются по абсолютным адресам банков (`unit * 32768`),
поэтому `+DRUM1` начинается с `@008000`. Disk/volume images остаются
относительными и staging'уются `besm6_media_mem_sim`.

BEMSH проверен через этот runner как PASS: `1 043 000` retired, STOP,
state/memory/output exact.

### Known limitations

- Только drum units 0/1/14/16/17 могут быть предзагружены текущей simulation
  memory model; другие initial drum units — `UNSUPPORTED`.
- В свободные catalog slots помещается максимум два non-unit-24 disk volume.
- `besm6_machine_tb` не умеет preload ненулевого начального `A/Y/R/C/M`,
  поэтому такой fixture — `UNSUPPORTED`.
- C# и RTL идут независимо; lockstep-сравнения инструкций нет. `--maxc`
  ограничивает такты RTL, `--instr-limit` — инструкции C#.
- Output equality точная после `tools/gost_decode.py`. Известные дефекты
  print-buffer делают некоторые корректные job'ы `BLOCKED` по выводу.
- Long jobs CPU-bound; нужен свежий output root и достаточные
  `--sim-timeout`/`--csharp-timeout`.

## Текущий golden-прогон 13 `.dub` (02.12.2026)

Два независимых полных прогона: снимок `b8b964d` и снимок `97f8a70`
(pipeline/microcode/formal-файлы не входят в SoC source list). Оба —
`+EXPECT=3`, без `+DEBUGCONT`, **13/13 PASS**, 0 TIMEOUT / UNSUPPORTED /
TOOL_ERROR. У всех — STOP, state и память совпали, декодированный вывод exact.

Run roots:

- `C:\Users\sysadm\AppData\Local\Temp\opencode\b6-all13-final-20261201\run-20261201-235534-10252` (`b8b964d`);
- `C:\Users\sysadm\AppData\Local\Temp\opencode\b6-all13-head-20261202\run-20261202-033525-33284` (снимок `97f8a70`).

| Пример | retired | cycles | mem diff | output |
|---|---:|---:|---:|---|
| algol | 787 666 | 3 409 143 | 0/32768 | exact |
| assem | 880 206 | 3 737 457 | 0/32768 | exact |
| b/fibonacci | 7 887 113 | 33 639 812 | 0/32768 | exact |
| b/hello | 5 735 543 | 24 747 285 | 0/32768 | exact |
| bemsh | 1 043 000 | 4 560 559 | 0/32768 | exact |
| dhrystone-baseline-ftn | 6 998 824 | 28 765 512 | 0/32768 | exact |
| dhrystone-baseline | 5 623 553 | 23 128 638 | 0/32768 | exact |
| dhrystone-num1-ftn | 7 001 021 | 28 774 371 | 0/32768 | exact |
| dhrystone-num10-ftn | 7 018 051 | 28 843 429 | 0/32768 | exact |
| forex | 1 326 148 | 5 672 280 | 0/32768 | exact |
| fortran | 1 365 277 | 5 823 447 | 0/32768 | exact |
| ftn | 1 309 483 | 5 553 184 | 0/32768 | exact |
| pascal | 1 600 097 | 6 867 621 | 0/32768 | exact |

E57 private-slot policy и lint-правки не изменили ни один результат; BEMSH на
новом коде отдельно: PASS, 1 043 000 retired, 4 560 559 тактов, 0/32768
памяти, output exact. Pipeline/microcode/formal-файлы не входят в SoC source
list и на этот прогон не влияют.

## Pipeline: 13/13 `.dub` (02.12.2026)

Финальный pipeline-прогон закрыт: **13/13 PASS exact**, STOP, state, память и
вывод совпали с C#. Прогон смешанный по FPU: 10 примеров (девять
не-Dhrystone и `dhrystone-baseline-ftn`) сняты на pipeline-ядре **до**
retimed FPU; последние три Dhrystone (`dhrystone-baseline`, `dhrystone-num1-ftn`,
`dhrystone-num10-ftn`) — уже на дереве с retimed FPU (`c8d90fc`). Это
**объединение трёх прогонов**, а не один `summary.json`: main даёт 6 PASS,
small — 5 PASS (один дубликат `bemsh`), remaining Dhrystone — 3 PASS. Поэтому
агрегатный CPI ниже — производное число по 13 строкам, а не «retimed-результат
на всех 13».

Доказательство — объединение трёх прогонов, а не один `summary.json`:

- main: `%TEMP%\opencode\b6-all13-pipe-20261202\run-20261202-110758-11400` — **6 PASS** (algol, assem, b/fibonacci, b/hello, bemsh, dhrystone-baseline-ftn);
- small: `%TEMP%\opencode\b6-small-pipe-20261202b\run-20261202-123334-80592` — **5 PASS** (bemsh, forex, fortran, ftn, pascal); `bemsh` дублирует main;
- remaining Dhrystone: `%TEMP%\opencode\b6-dhry-remaining-20261202\run-20261202-152153-25252` — **3 PASS** (dhrystone-baseline, dhrystone-num1-ftn, dhrystone-num10-ftn).

Итого 6 + (5 − 1 duplicate) + 3 = **13**; 10 примеров (6 main + 4 уникальных
small) — до retimed FPU, 3 Dhrystone — после.

| Пример | retired | cycles | CPI | FPU |
|---|---:|---:|---:|---|
| algol | 787 666 | 2 407 585 | 3,057 | до retimed |
| assem | 880 206 | 2 566 819 | 2,916 | до retimed |
| b/fibonacci | 7 887 113 | 22 842 539 | 2,896 | до retimed |
| b/hello | 5 735 543 | 17 348 234 | 3,025 | до retimed |
| bemsh | 1 043 000 | 3 308 079 | 3,172 | до retimed |
| dhrystone-baseline-ftn | 6 998 824 | 17 526 573 | 2,504 | до retimed |
| dhrystone-baseline | 5 623 553 | 15 699 599 | 2,792 | retimed |
| dhrystone-num1-ftn | 7 001 021 | 18 378 756 | 2,625 | retimed |
| dhrystone-num10-ftn | 7 018 051 | 18 422 964 | 2,625 | retimed |
| forex | 1 326 148 | 3 911 154 | 2,949 | до retimed |
| fortran | 1 365 277 | 4 073 469 | 2,984 | до retimed |
| ftn | 1 309 483 | 3 785 981 | 2,891 | до retimed |
| pascal | 1 600 097 | 4 593 925 | 2,871 | до retimed |
| **Итого** | **48 575 982** | **134 865 677** | **2,776** | смешанный |

Диапазон по девяти не-Dhrystone — 2,871–3,172; по Dhrystone — 2,504–2,792.
Wall-clock Icarus на раннем `assem` (276,22 с golden против 651,89 с pipeline)
остаётся исторической точкой до M4b2c и после retimed FPU не перемерялся.
Retimed FPU добавил `assem` 2 566 819 → 2 631 970 тактов (+2,5 %); это
изменение CPI, а не отдельный signoff.

## Hybrid Verilator (C++ media через DPI)

Вариант **D (pipeline core + O2)** на `assem` дал exact state, 32768/32768 слов
памяти и совпадающий output SHA; **24,4 с против 220,3 с у Icarus (~9,0×)**.
Все **13/13** hosted `.dub` прошли exact через `--hybrid-exe`, суммарно
**1284,5 с против 11 717,2 с (~9,1×)**. Сборка — ~54–73 с при пике ~2,0–2,1 ГБ;
exe — 3,97 МБ. Golden-вариант A остаётся ~99 с на `assem`. Ранее так же точно
прошли `smoke` и `hello` (с известным one-tick TB-артефактом по тактам).

Границы: это **не** full-RTL media signoff — RTL `besm6_media` на Icarus
остаётся референсом; DPI-шим **не** cycle-accurate, поэтому такты и латентность
сервисов не сравнивать. Hybrid — быстрый pre-screen, а не замена Icarus
signoff. Full-RTL hierarchical Verilator также даёт exact `smoke`/`hello`/`assem`,
но на O0 идёт 333 с против 243 с у Icarus (сборка ~7,5 мин, пик ~14,2 ГБ) — это
путь эквивалентностной проверки, не ускорения. Детали —
[`hybrid-media-dpi.md`](hybrid-media-dpi.md) и
[`verilator.md`](verilator.md).

## Dhrystone

### NUMBER=1

Полный STOP подтверждён **без `+DEBUGCONT`**: реальные `*67`/E67 watchpoints
сами переводят выполнение на `K=0o11530`, как в C#. Чистый прогон на
`6797889`: **28 631 843 такта**, **7 001 021 retired**, `K=0o430`, `H=0`,
`A=0`, `R=06`, `C=0o1742`; финальная память **32768 слов, 0 отличий** от C#,
строка `ALL 18 CONTROL VALUES MATCH THE DHRYSTONE 2.1 SPEC`. C# завершился за
7 001 020 инструкций; разница на один retired относится к учёту STOP.

### NUMBER=10

Актуальный повтор 01.12.2026 на дереве с dynamic E57/E71: STOP,
7 018 051 retired, 28 843 429 тактов, `K=0o430/H=0`, `A=Y=0`, `R=06`,
`C=0o1742`, `c_active=0`; `M0..M15` совпали, **0 отличий** во всех 32768
словах памяти, **40 636/40 636** символов вывода совпали с C#. C# reference:
7 018 050 инструкций. SHA-256 финальной памяти:
`25f5a9683378fb0b20096ad37a72d4190ef46d14944347fe1d74287f0a9c3f45`.
GOST-вывод содержит `ALL 18 CONTROL VALUES MATCH THE DHRYSTONE 2.1 SPEC`;
известные наложения строк print-buffer остаются.

Промежуточные повторы (исторические, не текущий статус):

- ранний повтор без `+DEBUGCONT` дал те же 7 018 051 retired и state, но
  28 700 432 такта; он относится к другой ревизии и в DMIPS не используется;
- после исправления двухэтапного XTS, но до последующих изменений FPU,
  reset/clear и media — STOP без `+DEBUGCONT`: 7 018 051 retired,
  28 843 462 такта, K/H/A/Y/R/C совпали, 0/32768, pass line; `c_active` не
  записывался;
- после E64 и разделения physIo — 7 018 051 retired, 28 843 967 тактов,
  state/`c_active`/M0..M15 и память совпали, но вывод 40 650 против 40 636
  символов (первое различие в заголовке на позиции 148), не exact;
- с `+PRINT_DEFERRED=1` (завершение вывода при STOP) — 7 018 051 retired,
  28 843 429 тактов, state и память совпали, вывод **40 636 символов
  посимвольно**, включая pass line; такты финального flush после STOP не
  включены. Затем ограничение циклов math/print и изменения defaults/reset
  дали тот же результат.

## BEMSH

После добавления динамического каталога томов E57 ASSIGN больше не ограничен
одним предзагруженным образом. `besm6_media` хранит владение по каждому
unit 24..39, сканирует три внешних catalog-слота по точному `tape_id` и
привязывает выбранный слот к E70-адресу. Отсутствующий том или write-запрос
на read-only том дают явный trap; physIo-копия остаётся отдельной и writable.
Каталог в симуляторе задаётся `+VOLUME0..2` и `+VOLUME<n>_ID/_RW/_PRESENT`.

Прогон BEMSH с реальным `tapes/bemsh.739` (volume id `0x929CF08636D9`) на
hosted machine-стенде:

- STOP, `trap=0`, `unsupported=0`;
- 1 043 000 retired, 4 560 561 такт до STOP (C#: 1 042 999 инструкций;
  разница на один retired относится к учёту STOP);
- `K=0o430/H=0`, `A=0x09817BEA0000`, `Y=0`, `R=06`, `C=0o1000`, `c_active=0`;
- `M0..M15` совпали с C#;
- **0 отличий во всех 32768 словах** финальной памяти;
- декодированный вывод совпал **посимвольно: 2138/2138 символов**.

Этот же BEMSH прогон воспроизведён через `tools/dub_regression.py` после
добавления runtime-tape mapping: **PASS**, 1 043 000 retired, STOP, state,
memory и output exact. До исправления runner не передавал `bemsh.739` в E57
catalog и получал trap на `EA=0o2050`. На этом пути также реализованы E57
`EA=0` (floor) и register-relative E71 terminal output
(`start/end = offset + M[reg]`), которые понадобились BEMSH/B-компилятору;
directed media-тест покрывает оба случая.

## MONSYS cold boot с реальным job

Режим `tools/monsys_retire_compare.py --job <file>`. Для `examples/assem.dub`
C# загружает job-скрипт на drum 1, RTL получает тот же абсолютный drum-образ
(`@008000`) и тот же MONSYS disk. Полный прогон:

- `Matching STOP before limit: 880206 retire boundaries`;
- `RETIRE_OK instructions=880206`;
- `MEMORY_OK words=32768`;
- `OUTPUT_OK chars=1302` (включая `HELLO, WORLD!`).

Это подтверждает **hosted** cold-boot MONSYS job path: загрузка job-card,
`*ASSEM`/`*EXECUTE`, исполнение и STOP. Это не native MONSYS OS boot: top
по-прежнему использует hosted profile и все service-present bits, MMU bypass,
а native dispatch/IRQ/guest handlers не проверены. Job-режим также маппит
дополнительные C# media на E57 catalog slots. Для `b-hello` (`Disk 31` = B,
`Drum 1`) первые **200 000** retire-границ совпали,
`MEMORY_OK words=32768`; понадобился проброс volume catalog через
`besm6_soc_monsys_top`/`tb_besm6_soc_monsys`, иначе E57 ASSIGN B-тома трапал.
Детали — [`monsys.md`](monsys.md).

## B-примеры и исторические ограничения

`b-hello` и `b-fibonacci` больше не падают на E57 ASSIGN. Bounded-прогоны с
`+MAXC=15000000` закончились **TIMEOUT без trap/unsupported**:

| Пример | RTL 15M | C# STOP |
|---|---|---|
| b-hello | timeout, 3 479 866 retired, `K=0o77313/H=1`, `A=0x10` | STOP на 5 735 542 инструкций, `K=0o430`, 2386 символов, `HELLO, B!` |
| b-fibonacci | timeout, 3 550 110 retired, `K=0o76635/H=1`, `A=1` | STOP на 7 887 112 инструкций, `K=0o430`, 2550 символов, `55` |

Это был не PASS: RTL не дошёл до STOP, полная сверка не выполнялась; для STOP
нужен лимит порядка десятков миллионов тактов. Позже оба примера вошли в
13/13 PASS с большими лимитами. При сравнении учитывать, что поток `*64` —
GOST-подобный, а `*71` — KOI7/ASCII с переводом строки LF; `gost_decode.py`
предназначен для `*64`.

## DMIPS

Обновлено: 01.12.2026. Это functional hosted/diagnostic-прогоны RTL, не
измерение физической БЭСМ-6 и не synthesized fmax.

### Метод

Полные прогоны `NUMBER=1` и `NUMBER=10` включают подготовленную C#-фикстурой
память MONSYS (не native bootstrap), компиляцию и печать. Чтобы исключить
общие накладные расходы, нужны два прогона **на одном RTL, одной модели и при
одинаковых настройках**, затем вычисляется разница:

```text
cycles/проход = (cycles10 - cycles1) / 9
```

Исходные данные:

| Задание | RTL такты | RTL retired | C# инструкции | Режим |
|---|---:|---:|---:|---|
| `NUMBER=1` | 28 631 843 | 7 001 021 | 7 001 020 | чистый, без `+DEBUGCONT` (HEAD `6797889`) |
| `NUMBER=10` | 28 843 429 | 7 018 051 | 7 018 050 | без `+DEBUGCONT`, deferred-print; после изменений RTL |

Числа относятся к **разным ревизиям и режимам печати**, поэтому вычитать их
нельзя. В таблице для `NUMBER=10` учитываются такты до STOP, без последующего
сброса печати. Прежняя оценка `7 621 такт/проход` не воспроизводится из
приведённых данных и не должна использоваться как результат. Нужно повторить
`NUMBER=1` и `NUMBER=10` на одном неизменном RTL с одинаковыми параметрами.

### Guest DMIPS

Формула Dhrystone 2.1:

```text
DMIPS = Dhrystones/s / 1757
```

Численное значение пока не заявляется: нет сопоставимой пары циклов на один
проход и измеренной тактовой частоты. Гипотетическая частота не является fmax;
нет технологического синтеза и STA.

### DMIPS эмулятора

Скорость Icarus — скорость симулятора, а не гостевой машины. Новое численное
значение требует отдельного замера без конкурирующих фоновых прогонов.

### Ограничения

- Полный `NUMBER=1` STOP подтверждён без `+DEBUGCONT`: реальные `*67`
  watchpoints дают тот же redirect, что C#. Это hosted/diagnostic fixture boot,
  не native MONSYS boot.
- Финальная память чистого `NUMBER=1`: 32768 слов, **0 отличий** от C#.
- `NUMBER=10` без `+DEBUGCONT` прошёл с совпадением конечных регистров, памяти
  и вывода; для DMIPS нужна сопоставимая пара с `NUMBER=1` на том же RTL.
- Нет синтеза, площади, fmax, pinout, BOM и timing; `timingStatus=unknown`.
- Native MONSYS boot не показан. Первый SoC-срез
  (`besm6_cpu_top → besm6_bus → besm6_mem_controller` + ROM overlay) проходит
  только короткие фикстуры; полного интегрированного прогона нет.
- Статус блоков — в [`soc.md`](soc.md), оставшийся effort — в
  [`roadmap.md`](roadmap.md).

## Историческая таблица на `75864fb` (не текущий статус)

| Пример | Статус | Первый blocker / примечание |
|---|---|---|
| algol, assem, fortran, ftn | PASS на `75864fb` | — |
| dhrystone-num1-ftn, dhrystone-num10-ftn | PASS на `75864fb` | — |
| dhrystone-baseline-ftn | совпадает с C# на `75864fb` | В самом C# для NUMBER=0: `MISMATCHES: 10` — это не spec PASS |
| b-hello, b-fibonacci | TIMEOUT на 15M тактов | Прежний E57 ASSIGN-blocker закрыт; C# доходит до STOP на 5.7M/7.9M инструкций, RTL-лимит нужно поднять |
| bemsh | PASS (hosted) | STOP; регистры/M/память/вывод совпали с C# |
| pascal, dhrystone-baseline | unsupported | E70 disk seek не реализован в той версии |
| forex | unsupported | E57 `EA=5` не реализован в той версии |

Все 13 заданий запускались с `+EXPECT=3`, явным лимитом тактов и без
`+DEBUGCONT`. Прогон тестов в том чистом worktree: 130 тестов OK, 3 skipped
(отсутствующие локальные отчёты/фикстуры).

В текущем рабочем дереве после этого отчёта добавлены hosted E70 seek no-op и
E57 `EA=3/5` по семантике C#, с directed-тестом. Перечисленные задания нужно
**заново прогнать и сверить**, прежде чем считать их blockers закрытыми.
Несколько дисковых образов, полноценный E57 filesystem и аппаратный seek
по-прежнему не реализованы.

## Заменённые файлы

- `docs/example-regression.md`
- `docs/dub-regression.md`
- `docs/dmips.md`
