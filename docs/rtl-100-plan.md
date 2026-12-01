# План до 100% RTL

Дата: 01.12.2026. Базовая точка: `aa04645`. Это план приёмки, а не обещание
даты. «100% RTL» имеет смысл только после фиксации Definition of Done:
функциональное поведение, синтезируемость, timing и hardware/FPGA-проверка —
разные уровни с разными зависимостями.

## Текущая подтверждённая база

- Полная регрессия: **156 tests OK, 2 skipped**; пропуски не считаются PASS.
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
- B-примеры прошли прежний E57-blocker; bounded 15M-прогоны дали TIMEOUT
  без trap, C# доходит до STOP на 5.7M/7.9M инструкций. Нужен больший лимит и
  полная сверка.
- `NUMBER=10` на текущем RTL подтверждён: STOP, 7 018 051 retired, 0/32768
  отличий памяти и 40 636/40 636 символов вывода совпали с C#.
- Structural Yosys/Slang check — не mapped synthesis и не STA.

## Definition of Done (все пункты обязательны для «100% RTL»)

1. Все заявленные `.dub` и MONSYS-сценарий дают точное совпадение с C# по
   K/H/A/Y/R/C/ApplyC/M0..M15, 32768 словам памяти и выводу, без trap и
   unsupported; либо для сценария официально принят точный blocker.
2. Media/E57 обеспечивает заявленный набор томов, unit'ов, файловых операций и
   режимов записи; неподдержанное явно трапает, без ложного успеха.
3. RTL проходит lint без ошибок; width/CDC/initialization waivers оформлены.
4. Есть mapped netlist на выбранной библиотеке и STA без violations на целевой
   частоте; сохранены tool versions и отчёты.
5. Directed + differential + assertions + coverage закрывают согласованный
   scope; известные пропуски перечислены и не считаются прохождением.
6. Целевой сценарий проверен на FPGA/плате, либо scope 100% RTL официально
   ограничен FPGA-уровнем.

Pinout, BOM, PCB, электрическая квалификация и сертификация — вне scope, если
не согласованы отдельно.

## Потоки работ

### F — Functional hosted closure

- Завершить bounded `b-hello`, `b-fibonacci`; сравнить с C# на общей границе.
- Прогнать все `examples/**/*.dub` на текущем RTL с реальными media-томами.
- Для каждого примера: PASS / точный blocker / officially unsupported.
- Закрыть следующие blockers: E71 puncher/input, E57 filesystem, E70 geometry,
  недостающие extracodes — только если они входят в acceptance.
- Повторить `NUMBER=10` exact-output и MONSYS.

**Gate F:** таблица всех примеров без «неизвестно»; BEMSH и Dhrystone exact.

### N — Native MONSYS OS job

- Проверить длинную retire-трассу MONSYS против C#.
- Определить, какие гостевые обработчики/сервисы нужны для задания.
- Проверить timer/IRQ/UART/MMIO/DMA и media в OS-сценарии.
- Сравнить финальные регистры, память и вывод.

**Gate N:** OS job доходит до ожидаемого результата; либо принят точный native
blocker (это не полный native boot).

### M — Media/E57 scope

- При подтверждённой потребности параметризовать `VOLUME_SLOTS` вместо трёх.
- Реализовать `FILE_SEARCH`, `FILE_OPEN`, `SCRATCH_OPEN` и release-операции,
  если они нужны acceptance.
- Проверить несколько unit'ов, read-only/writable, release и повторный mount.
- Проверить physIo independence после release/reassign.

**Gate M:** directed + end-to-end media; все неподдержанные режимы трапают.

### Q — RTL quality/verification

- Закрыть lint/width backlog; убрать latch/multidriven/uninitialized.
- Добавить assertions: bus ownership/completion, media single-owner, E57
  catalog, no-fake-success, reset/clear.
- Добавить functional coverage и differential fuzzing против C#.
- Прогнать регрессию в чистом checkout без локальных reports.

**Gate Q:** lint/assertions/coverage gates; воспроизводимая регрессия.

### S — Synthesis/STA

- Выбрать target (FPGA/ASIC) и библиотеку.
- Зафиксировать clock/reset/IO constraints.
- Получить mapped netlist CPU и `besm6_soc_complete_top`.
- Закрыть timing/area/CDC/RDC.
- Сравнить simulation netlist с RTL на ключевых сценариях.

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
```

F и N можно вести параллельно. M зависит от подтверждённых требований из F/N.
Q можно начинать сразу в части lint/assertions, но финальный coverage — после
стабилизации F/M/N. S требует стабильного RTL и выбранной библиотеки. H
зависит от S и платы.

## Ориентиры трудоёмкости

| Блок | Оценка |
|---|---:|
| Functional hosted closure (F) | 20–60+ чел.-дней |
| Native MONSYS job (N) | +20–60+ чел.-дней |
| RTL hardening/coverage (Q) | 10–30 чел.-дней |
| Synthesis + STA (S) | 15–45 чел.-дней |
| FPGA/board (H) | отдельно, зависит от платы |

Диапазоны широкие и не складываются механически. Это не календарный прогноз.

## Ближайшие шаги

1. Завершить bounded B-примеры и зафиксировать первый blocker.
2. Прогнать остальные `.dub` через воспроизводимый runner.
3. Завершить текущий `NUMBER=10` exact-output прогон.
4. Повторить MONSYS comparison.
5. Закрыть P0 lint/width и добавить assertions на media/E57.
6. Выбрать synthesis target и библиотеку — без этого gate S недостижим.

Флаги остаются: `verified=false`, `hardwareOsBootProven=false`,
`timingStatus=unknown`.
