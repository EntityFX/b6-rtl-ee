# План до 100% RTL

Дата: 02.12.2026. Базовая точка: `a02fa64`. Это план приёмки, а не обещание
даты. «100% RTL» имеет смысл только после фиксации Definition of Done:
функциональное поведение, синтезируемость, timing и hardware/FPGA-проверка —
разные уровни с разными зависимостями.

## Текущая подтверждённая база

- Полная регрессия на текущем дереве: **348 ran, 346 OK, 2 skipped,
  0 failures/errors**. Оба skip — opt-in long pipeline `.dub`
  (`BESM6_PIPE_DUB=1`, `BESM6_PIPE_DUB_HELLO=1`), не missing fixtures и не
  PASS. Clean checkout: **345 ran, 337 OK, 8 skipped, 0 failures**; fast CI:
  **24 ran, 0 skipped**.
- Golden hosted `.dub`: **13/13 PASS** exact на двух независимых полных
  прогонах — `b8b964d` и `97f8a70` (`+EXPECT=3`, без `+DEBUGCONT`,
  0 TIMEOUT/UNSUPPORTED/TOOL_ERROR, state/memory/output exact). E57
  private-slot policy и lint-правки результатов не изменили.
- MONSYS empty-drum cold start: `RETIRE_OK=76174`, `MEMORY_OK=32768`,
  `OUTPUT_OK=202`. MONSYS с реальным `*assem` job: 880 206 retire-границ,
  память и 1302 символа вывода совпали. Это hosted job path; native OS boot
  и native dispatch/IRQ/guest handlers не доказаны.
- BEMSH с реальным `tapes/bemsh.739`: STOP, 1 043 000 retired, состояние,
  `M0..M15`, все 32768 слов памяти и 2138/2138 символов вывода совпали с C#.
- Dynamic E57 catalog: 3 слота, точный `tape_id`, read-only/writable,
  независимый physIo clone; отсутствие тома — trap.
- Directed media-тест покрывает dynamic attach, missing volume, несколько
  unit'ов, read-only, physIo, E57 `EA=0` (floor) и register-relative E71.
- B-примеры (`b/hello`, `b/fibonacci`) входят в golden 13/13; прежние
  bounded 15M-прогоны с TIMEOUT на `75864fb` — исторические.
- `NUMBER=10` на текущем RTL подтверждён: STOP, 7 018 051 retired, 0/32768
  отличий памяти и 40 636/40 636 символов вывода совпали с C#.
- Verilator lint текущего дерева — **0 warnings** (`c577dcf`, media width
  cleanup); исторические 180/204 — не текущий статус. Slang full-top
  structural check проходит с 1 warning (async load `p_attach.i` в
  `besm6_media.sv:1121`) и 0 problems; CPU-only — 0/0. Это не mapped synthesis
  и не STA.
- Formal (`4df9292`, расширен на `c4da371`): **36 задач — 26 PASS, 2 UNKNOWN
  (SMT induction), 8 ожидаемых FAIL**; очередь памяти доказана unbounded
  композиционным PDR, прямой монолитный PDR остаётся UNKNOWN. Это safety, не
  coverage closure.
- Конвейер M1–M4b2c закоммичен: **80/80** канонических кодов декодера, **30** pipeline-
  тестов; **13 из 13** pipeline `.dub` PASS exact (10 до retimed FPU,
  3 Dhrystone после); агрегатный CPI 2,776. Wall-clock Icarus на раннем
  `assem`: golden 276,22 s против pipeline 651,89 s — историческая точка до
  M4b2c; после retimed FPU не перемерялся.
- Микрокодовый E64 finish — **NO-GO** (+31.7 % generic-ячеек, +59.1 % FF);
  микрокодовый трек остановлен.

## Definition of Done (все пункты обязательны для «100% RTL»)

1. Все заявленные `.dub` и **hosted MONSYS job** дают точное совпадение с C#
   по K/H/A/Y/R/C-active (историческое ApplyC; `c_active`)/M0..M15, 32768
   словам памяти и выводу, без trap и unsupported; либо для сценария официально
   принят точный blocker. Full native MONSYS OS boot **вне scope** по решению
   01.12.2026: C# reference не меняется, acceptance — hosted boot/job, печать и
   правильный счёт.
2. Media/E57 обеспечивает заявленный набор томов, unit'ов, файловых операций и
   режимов записи; неподдержанное явно трапает, без ложного успеха.
3. RTL проходит lint без ошибок; текущий Verilator lint — **0 warning'ов**
   (`c577dcf`), width/CDC/initialization waivers оформлены.
4. Есть mapped netlist на выбранной библиотеке и STA без violations на целевой
   частоте; сохранены tool versions и отчёты.
5. Directed + differential + assertions + coverage закрывают согласованный
   scope; известные пропуски перечислены и не считаются прохождением.
6. Целевой сценарий проверен на FPGA/плате, либо scope 100% RTL официально
   ограничен FPGA-уровнем.

Pinout, BOM, PCB, электрическая квалификация и сертификация — вне scope, если
не согласованы отдельно.

## Verification-first принципы

RTL и проверки развиваются вместе; нельзя откладывать верификацию до момента,
когда блок уже стал сложным. Для каждого нового блока/интерфейса обязательны:

1. **Транзакционная модель/scoreboard.** Сравнивать RTL не только с финальной
   C#-фикстурой, но и с независимой моделью транзакций на уровне блока.
2. **Randomized valid/ready и backpressure.** Случайные задержки ready, burst-
   нагрузка, одновременные read/write, проверка отсутствия потерь, двойных
   completion и зависаний.
3. **SVA.** Инварианты `valid/ready`, single-outstanding, owner stability,
   no-double-completion, media single-owner, no-fake-success, reset/clear.
4. **Functional coverage.** Coverage bins по режимам media/E57, IRQ/MMIO/DMA,
   service fabric и отказам; покрытие не заменяется количеством directed-тестов.
5. **CI-контур.** Быстрый smoke на каждый коммит, полный differential и
   long-job сценарии — отдельно; `skipped`/`TIMEOUT` никогда не PASS.
6. **Ревью агентских тестов.** Сгенерированный тест — черновик. Семантика
   проверяется по C#/спецификации, а не по факту «зелёного» прогона.
7. **Ранний synthesis.** Mapped synthesis и frequency sweep нужны до финальной
   functional-приёмки, чтобы поздно не обнаружить timing/area-блокер.

## Потоки работ

### F — Functional hosted closure

- Golden all-`.dub` закрыт: **13/13 PASS** exact на `b8b964d` и `97f8a70`,
  включая `b-hello` и `b-fibonacci`.
- Pipeline-прогон закрыт: **13 из 13** PASS exact (10 до retimed FPU, три
  Dhrystone после); таблица — в [`example-regression.md`](example-regression.md).
- Hybrid Verilator (C++ media через DPI), вариант D (pipeline + O2): все
  **13/13** hosted `.dub` exact через `--hybrid-exe`; `assem` — 24,4 с против
  220,3 с Icarus (~9,0×), суммарно 1284,5 с против 11 717,2 с (~9,1×). Это
  быстрый pre-screen, не full-RTL media signoff и не cycle-accurate.
- Для каждого pipeline-примера: PASS / точный blocker / officially unsupported.
- Закрыть оставшиеся E57 filesystem/media-state и E70 geometry риски — только
  если они входят в acceptance.
- Повторить `NUMBER=10` exact-output и MONSYS.

**Gate F:** golden-таблица всех примеров закрыта; pipeline-таблица без
«неизвестно»; BEMSH и Dhrystone exact.

### N — Native MONSYS OS job

- Проверить длинную retire-трассу MONSYS против C#.
- Определить, какие гостевые обработчики/сервисы нужны для задания.
- Проверить timer/IRQ/UART/MMIO/DMA и media в OS-сценарии.
- Сравнить финальные регистры, память и вывод.

**Gate N:** hosted MONSYS job доходит до ожидаемого результата; native RTL
dispatch/ABI покрыт directed tests. Full native MONSYS OS boot не требуется и
заблокирован в C# reference media/bootstrap path; reference не меняется — см.
[`native-monsys-blocker.md`](native-monsys-blocker.md).

### M — Media/E57 scope

- При подтверждённой потребности параметризовать `VOLUME_SLOTS` вместо трёх.
- Реализовать `FILE_SEARCH`, `FILE_OPEN`, `SCRATCH_OPEN` и release-операции,
  если они нужны acceptance.
- Проверить несколько unit'ов, read-only/writable, release и повторный mount.
- Проверить physIo independence после release/reassign.

**Gate M:** directed + end-to-end media; все неподдержанные режимы трапают.

### Q — RTL quality/verification

- Закрыть lint/width backlog; убрать latch/multidriven/uninitialized.
- Добавить транзакционные scoreboard'ы для bus/arbiter/media/IRQ.
- Добавить `tests/test_besm6_flow_control.py`: randomized valid/ready,
  backpressure, simultaneous read/write, no-loss/no-double-completion.
- Добавить assertions: bus ownership/completion, media single-owner, E57
  catalog, no-fake-success, reset/clear.
- Добавить functional coverage bins и differential fuzzing против C#.
- Добавить CI: быстрый smoke, полный differential, nightly long jobs; не
  считать skipped/TIMEOUT прохождением.
- Добавлены randomized flow scoreboard, SVA-файл и formal SBY harness:
  **36 задач — 26 PASS, 2 UNKNOWN (SMT induction), 8 ожидаемых FAIL**
  (negative controls; контур `c4da371` расширяет 26-задачный на `4df9292`);
  очередь памяти доказана unbounded композиционным PDR, прямой монолитный PDR
  остаётся UNKNOWN. Это safety, не coverage closure.
- Прогнать регрессию в чистом checkout без локальных reports.

**Gate Q:** lint/assertions/coverage gates; воспроизводимая регрессия.

### S — Synthesis/STA

- Выбрать target (FPGA/ASIC) и библиотеку как можно раньше.
- Зафиксировать clock/reset/IO constraints.
- Получить mapped netlist CPU и `besm6_soc_complete_top`.
- Прогнать STA на нескольких частотах и найти первую negative slack-точку.
- Закрыть timing/area/CDC/RDC.
- Сравнить simulation netlist с RTL на ключевых сценариях.
- Повторять synthesis smoke регулярно, а не только в конце functional closure.

**Gate S:** mapped netlist + STA clean; structural `check` недостаточен.

### H — FPGA/board

- Собрать bitstream/прошивку.
- Подключить media/UART/timer/DRAM.
- Прогнать smoke, MONSYS/OS, Dhrystone/BEMSH.
- Зафиксировать ограничения и дефекты.

**Gate H:** целевой сценарий работает на hardware/FPGA.

## Параллельность и зависимости

```text
F ──┬──> M ──┐
    ├──> N ──┼──> Q ──> S ──> H
    └────────┘
Q0: verification-first (scoreboard/SVA/random) ──┘
```

F и N можно вести параллельно. M зависит от подтверждённых требований из F/N.
Q можно начинать сразу в части lint/assertions/scoreboard, но финальный
coverage — после стабилизации F/M/N. S требует стабильного RTL и выбранной
библиотеки; synthesis smoke и frequency sweep нужно запускать раньше финальной
functional-приёмки. H зависит от S и платы.

## Ориентиры трудоёмкости

| Блок | Оценка |
|---|---:|
| Functional hosted closure (F) | закрыт: golden и pipeline 13/13; остаток — media/hybrid acceptance |
| Native MONSYS full OS (N) | вне scope; RTL dispatch/ABI уже покрыт |
| RTL hardening/coverage (Q) | 15–40 чел.-дней |
| Synthesis + STA (S) | 15–45 чел.-дней |
| FPGA/board (H) | отдельно, зависит от платы |

Диапазоны широкие и не складываются механически. Это не календарный прогноз.

## Ближайшие шаги

1. Golden и pipeline all-`.dub` закрыты (13/13); hybrid-прогон 13/13 (вариант D)
   закрыт как pre-screen. Зафиксировать таблицы.
2. Закрыть E57 filesystem/media-state в объёме acceptance.
3. Native MONSYS: оставить dispatch/ABI directed proof; full OS boot вне scope,
   C# reference не менять; FPGA/board исключены.
4. Добавить randomized valid/ready/backpressure scoreboard, SVA и coverage.
5. Lint текущего дерева уже 0 warning'ов; закрыть оставшиеся P1/P2 quality-
   решения и подтвердить Slang после любых RTL-изменений.
6. Выбрать synthesis target и библиотеку, запустить mapped synthesis и
   frequency sweep — без этого gate S недостижим.

Флаги остаются: `verified=false`, `hardwareOsBootProven=false`,
`timingStatus=unknown`.
