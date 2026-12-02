# Dhrystone NUMBER=10 и примеры `.dub`

Дата: 02.12.2026. Ниже — **hosted/diagnostic fixtures**, а не native MONSYS
boot и не аппаратная готовность. Два полных прогона — снимок `b8b964d` и
снимок `97f8a70`: **13/13 PASS**, 0 blockers (раздел ниже).
Исторические результаты на `75864fb` сохранены с пометкой. Полный suite на
текущем дереве: **348 ran, 346 OK, 2 skipped, 0 failures/errors**; оба skip —
opt-in long pipeline `.dub` (`BESM6_PIPE_DUB=1`, `BESM6_PIPE_DUB_HELLO=1`).
Clean checkout — **345 ran, 337 OK, 8 skipped, 0 failures**; fast CI —
**24 ran, 0 skipped**.

## NUMBER=10

Без `+DEBUGCONT` RTL достиг STOP: 7 018 051 retired, 28 700 432 такта,
`K=0o430/H=0`, `A=Y=0`, `R=06`, `C=0o1742`, C-active (историческое ApplyC;
`c_active`)=0, без trap и
unsupported. C# завершился за 7 018 050 инструкций; разница на один retired
относится к учёту STOP. Финальная память совпала во всех 32768 словах, SHA-256
`25f5a9683378fb0b20096ad37a72d4190ef46d14944347fe1d74287f0a9c3f45`.
GOST-вывод содержит `ALL 18 CONTROL VALUES MATCH THE DHRYSTONE 2.1 SPEC`;
известные наложения строк print-buffer остаются.

Отдельный повтор после исправления двухэтапного XTS, но **до последующих
изменений FPU, reset/clear и media**, также дошёл до STOP без `+DEBUGCONT`:
7 018 051 retired, 28 843 462 такта, K/H/A/Y/R/C совпали, 0 отличий памяти
из 32768, pass line есть. `c_active` на этом повторе не записывался. Он не заменяет
повторный прогон на итоговом RTL.

Повтор после E64 и разделения physIo (без `+DEBUGCONT`): STOP,
7 018 051 retired, 28 843 967 тактов, K/H/A/Y/R/C/`c_active`/M0..M15 совпали с
C#, все 32768 слов памяти совпали, pass line присутствует. Вывод целиком ещё
не совпадает: 40 650 символов RTL против 40 636 в C#, первое различие — в
заголовке на позиции 148. Это не полное посимвольное совпадение.
Этот запуск использовал прежнее завершение E64 после каждого вызова;
впоследствии добавлен режим `+PRINT_DEFERRED=1`, который завершает вывод при
STOP. Повтор в этом режиме без `+DEBUGCONT` завершился с 7 018 051 retired и
28 843 429 тактами до STOP; K/H/A/Y/R/C/`c_active`/M0..M15 и все 32768 слов
памяти совпали с C#. Декодированный вывод совпал **посимвольно: 40 636
символов**, без неизвестных кодов, включая pass line. Такты финального flush
после STOP в это число не включены. После ограничения циклов math/print полный
прогон повторён с тем же состоянием, памятью и точным выводом, включая повтор
после изменений defaults/reset этих блоков.

**Актуальный повтор 01.12.2026 на дереве с dynamic E57/E71:** STOP,
7 018 051 retired, 28 843 429 тактов, `K=0o430/H=0`, `A=Y=0`, `R=06`,
`C=0o1742`, `c_active=0`; `M0..M15` совпали, **0 отличий** во всех 32768 словах
памяти, **40 636/40 636** символов вывода совпали с C#. C# reference:
7 018 050 инструкций; разница на один retired относится к учёту STOP.

## Примеры

PASS здесь означает совпадение финальных K/H/A/Y/R/C-active (`c_active`) и памяти с C#,
а не полную сверку каждой инструкции или текста вывода.

### Финальный прогон всех 13 `.dub` (02.12.2026)

Два независимых полных прогона: снимок `b8b964d` и снимок `97f8a70`
(pipeline/microcode/formal-файлы не входят в SoC source list).
Оба — `+EXPECT=3`, без `+DEBUGCONT`, **13/13 PASS**, 0 TIMEOUT /
UNSUPPORTED / TOOL_ERROR. У всех — STOP, state и память совпали,
декодированный вывод exact.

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

E57 private-slot policy и lint-правки не изменили ни один результат; BEMSH
на новом коде отдельно: **PASS**, 1 043 000 retired, 4 560 559 тактов,
0/32768 памяти, output exact. Pipeline/microcode/formal-файлы не входят
в SoC source list и на этот прогон не влияют.

### Pipeline: 13/13 `.dub` (02.12.2026)

Финальный pipeline-прогон закрыт: **13/13 PASS exact**, STOP, state, память и
вывод совпали с C#. Прогон смешанный по FPU: 10 примеров (девять
не-Dhrystone и `dhrystone-baseline-ftn`) сняты на pipeline-ядре **до**
retimed FPU; последние три Dhrystone (`dhrystone-baseline`, `dhrystone-num1-ftn`,
`dhrystone-num10-ftn`) — уже на дереве с retimed FPU (`c8d90fc`). Это
**объединение трёх прогонов**, а не один `summary.json`: main даёт 6 PASS,
small — 5 PASS (один дубликат `bemsh`), remaining Dhrystone — 3 PASS. Поэтому
агрегатный CPI ниже — производное число по 13 строкам, а не «retimed-результат
на всех 13».

Доказательство — **объединение трёх прогонов**, а не один `summary.json`:
- main: `%TEMP%\opencode\b6-all13-pipe-20261202\run-20261202-110758-11400` — **6 PASS** (algol, assem, b/fibonacci, b/hello, bemsh, dhrystone-baseline-ftn);
- small: `%TEMP%\opencode\b6-small-pipe-20261202b\run-20261202-123334-80592` — **5 PASS** (bemsh, forex, fortran, ftn, pascal); `bemsh` дублирует main;
- remaining Dhrystone: `%TEMP%\opencode\b6-dhry-remaining-20261202\run-20261202-152153-25252` — **3 PASS** (dhrystone-baseline, dhrystone-num1-ftn, dhrystone-num10-ftn).

Итого 6 + (5 − 1 duplicate) + 3 = **13**; 10 примеров (6 main + 4 уникальных small) — до retimed FPU, 3 Dhrystone — после.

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

### Hybrid Verilator (C++ media через DPI)

Вариант **D (pipeline core + O2)** на `assem` дал exact state, 32768/32768 слов
памяти и совпадающий output SHA; **24,4 с против 220,3 с у Icarus (~9,0×)**.
Все **13/13** hosted `.dub` прошли exact через `--hybrid-exe`, суммарно
**1284,5 с против 11 717,2 с (~9,1×)**. Сборка — ~54–73 с при пике ~2,0–2,1 ГБ;
exe — 3,97 МБ. Golden-вариант A остаётся ~99 с на `assem`. Ранее так же точно
прошли `smoke` и `hello` (с известным one-tick TB-артефактом по тактам).

Границы: это **не** full-RTL media signoff — RTL `besm6_media` на Icarus
остаётся референсом; DPI-шим **не** cycle-accurate, поэтому такты и латентность
сервисов не сравнивать. Hybrid — быстрый pre-screen, а не замена Icarus
signoff. Для контекста: full-RTL hierarchical Verilator также
даёт exact `smoke`/`hello`/`assem`, но на O0 идёт 333 с против 243 с у Icarus
(сборка ~7,5 мин, пик ~14,2 ГБ) — это путь эквивалентностной проверки, не
ускорения. Детали — [`hybrid-media-dpi.md`](hybrid-media-dpi.md) и
[`verilator-hierarchical-machine.md`](verilator-hierarchical-machine.md).

### Историческая таблица на `75864fb` (не текущий статус)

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

### Повторный FOREX на рабочем дереве

После изменений E57 и FPU, но до разделения reset/clear и physIo-копии, без
`+DEBUGCONT`, FOREX достиг STOP: 1 326 148
retired, 5 672 040 тактов, `K=0o430/H=0`, `A=Y=0`, `R=06`, `C=0o1004`, без
trap/unsupported. C# завершился за 1 326 147 инструкций с теми же указанными
полями; все 32768 слов финальной памяти совпали. Декодированный вывод содержит
`HELLO, WORLD!`, но в нём ещё 6 неизвестных декодеру символов. `c_active` и
полное посимвольное равенство вывода на этом повторе не проверены, поэтому это
не доказательство полной эквивалентности всех границ исполнения.

### BEMSH: динамические E57-тома и STOP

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
добавления runtime-tape mapping: **PASS**, `1 043 000` retired, STOP, state,
memory и output exact. До исправления runner не передавал `bemsh.739` в E57
catalog и получал trap на `EA=0o2050`.

Это hosted/diagnostic fixture, а не native MONSYS OS boot и не аппаратная
готовность. На этом пути также реализованы E57 `EA=0` (floor) и
register-relative E71 terminal output (`start/end = offset + M[reg]`),
которые понадобились BEMSH/B-компилятору; directed media-тест покрывает оба
случая.

### MONSYS cold boot с реальным job

Добавлен режим `tools/monsys_retire_compare.py --job <file>`. Для
`examples/assem.dub` C# загружает job-скрипт на drum 1, RTL получает тот же
абсолютный drum-образ (`@008000`) и тот же MONSYS disk. Полный прогон:

- `Matching STOP before limit: 880206 retire boundaries`;
- `RETIRE_OK instructions=880206`;
- `MEMORY_OK words=32768`;
- `OUTPUT_OK chars=1302` (включая `HELLO, WORLD!`).

Это подтверждает **hosted** cold-boot MONSYS job path: загрузка job-card,
`*ASSEM`/`*EXECUTE`, исполнение и STOP. Это не native MONSYS OS boot: top
по-прежнему использует hosted profile и все service-present bits, MMU bypass,
а native dispatch/IRQ/guest handlers не проверены.

Job-режим также маппит дополнительные C# media на E57 catalog slots. Для
`b-hello` (`Disk 31` = B, `Drum 1`) первые **200 000** retire-границ совпали,
`MEMORY_OK words=32768`. Для этого пришлось пробросить volume catalog через
`besm6_soc_monsys_top`/`tb_besm6_soc_monsys`; до этого E57 ASSIGN B-тома
трапал, хотя PlusArgs каталога уже были переданы в `besm6_media_mem_sim`.

### B-примеры после динамических томов

`b-hello` и `b-fibonacci` больше не падают на E57 ASSIGN. Bounded-прогоны с
`+MAXC=15000000` закончились **TIMEOUT без trap/unsupported**:

| Пример | RTL 15M | C# STOP |
|---|---|---|
| b-hello | timeout, 3 479 866 retired, `K=0o77313/H=1`, `A=0x10` | STOP на 5 735 542 инструкций, `K=0o430`, 2386 символов, `HELLO, B!` |
| b-fibonacci | timeout, 3 550 110 retired, `K=0o76635/H=1`, `A=1` | STOP на 7 887 112 инструкций, `K=0o430`, 2550 символов, `55` |

Это не PASS: RTL-прогон не дошёл до STOP, и полная сверка памяти/вывода не
выполнена. Для STOP нужен лимит порядка десятков миллионов тактов. Важное
улучшение: прежний functional blocker (ASSIGN другого тома) устранён; RTL
выдаёт корректный текст B-компилятора через E71. При сравнении нужно
учитывать, что поток `*64` — GOST-подобный, а `*71` — KOI7/ASCII с переводом
строки LF; текущий `gost_decode.py` предназначен для `*64`.
