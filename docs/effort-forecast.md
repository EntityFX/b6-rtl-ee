# Оставшаяся работа по RTL и SoC

Дата: 02.12.2026. Это инженерная прикидка оставшихся **человеко-дней**, а не
измерение, оценка производительности или обязательство по срокам. Интервалы
широкие: статистики фактической трудоёмкости и утверждённой библиотеки/цели
синтеза нет. Один человеко-день — работа одного инженера; календарное время
зависит от доступности инструментов, людей и последовательных зависимостей.

## Область оценки

Цель — рукописный RTL и интеграция `besm6_soc_complete_top`, функциональная
сверка с C# и согласованный acceptance checklist. Pinout, BOM, PCB,
электрическая квалификация и выпуск кристалла **вне этой оценки**. Hosted
math/print/media не считаются историческими аппаратными контроллерами.

## Подтверждённая отправная точка

- Официальный top и validation-срезы перечислены в `official-top.md`; память,
  IRQ, MMIO и DMA — в `memory-map.md`. Guest MMIO/DMA ABI остаётся provisional.
- Icarus: полный suite на текущем дереве — **348 ran, 346 OK, 2 skipped,
  0 failures/errors**. Оба skip — opt-in long pipeline `.dub`
  (`BESM6_PIPE_DUB=1`, `BESM6_PIPE_DUB_HELLO=1`). Clean checkout —
  **345 ran, 337 OK, 8 skipped, 0 failures**; fast CI — **24 ran, 0 skipped**.
- Golden hosted `.dub`: **13/13 PASS** exact на `b8b964d` и `97f8a70`
  (0 TIMEOUT/UNSUPPORTED/TOOL_ERROR, state/memory/output exact).
- MONSYS с пустой SRAM и пустым барабаном: 76 174 retire-границы до STOP,
  все 32768 слов памяти и 202 символа вывода совпали с C#. С реальным
  `examples/assem.dub` job (drum 1 + MONSYS disk): 880 206 retire-границ,
  память и 1302 символа вывода совпали. Это hosted job path; native OS boot,
  native dispatch/IRQ/guest handlers и SoC-исполнение задания не доказаны.
- Hosted Dhrystone `NUMBER=10`, без `+DEBUGCONT`: повтор на текущем RTL — STOP,
  7 018 051 retired, 28 843 429 тактов; K/H/A/Y/R/C-active (историческое
  ApplyC; `c_active`) и M0..M15, 0/32768 отличий памяти и все 40 636/40 636
  символов совпали с C#. Это не полный пословный retire-diff benchmark и не
  hardware boot.
- BEMSH с реальным динамическим томом `tapes/bemsh.739` дошёл до STOP:
  1 043 000 retired, K/H/A/Y/R/C и M0..M15 совпали с C#, 0 отличий в 32768
  словах памяти, 2138/2138 символов вывода совпали. Это hosted fixture, не
  native OS boot. B-примеры (`b/hello`, `b/fibonacci`) входят в golden 13/13;
  прежние bounded 15M-прогоны с TIMEOUT на `75864fb` — исторические. Отчёт о
  `.dub` и границах сравнений — `example-regression.md`.
- Конвейер M1–M4b2c закоммичен: 80/80 канонических кодов декодера, 30 pipeline-тестов;
  **13/13** pipeline `.dub` PASS exact (10 до retimed FPU, 3 Dhrystone после);
  агрегатный CPI 2,776. Wall-clock Icarus на раннем `assem` (276,22 s golden
  против 651,89 s pipeline) — историческая точка до M4b2c; после retimed FPU
  не перемерялся.
- Formal: **36 задач — 26 PASS, 2 UNKNOWN (SMT induction), 8 ожидаемых FAIL**;
  очередь памяти доказана unbounded композиционным PDR, прямой монолитный PDR
  остаётся UNKNOWN. Это safety, не coverage closure.
- Микрокодовый E64 finish — NO-GO (+31.7 % cells, +59.1 % FF); микрокодовый
  трек остановлен и в остаток не входит.
- Yosys/Slang: CPU-only и full-top word-level `check -assert` проходили
  (full-top — 1 warning: async load `p_attach.i` в `besm6_media.sv:1121`,
  0 problems; CPU-only — 0/0); Verilator lint текущего дерева —
  **0 warning'ов** (`c577dcf`); исторические 180/204 не являются текущим
  статусом. Это не mapped synthesis и не timing closure; приоритеты —
  `rtl-quality-backlog.md`.
- Есть placeholder SDC; OpenSTA, timing liberty и mapped netlist отсутствуют.
  Generic-числа: SoC 218 153 ячейки, CPU 180 831 ячейка / 1 238 FF,
  конвейер с retimed FPU — 106 915 ячеек / 2 986 FF; это не LUT, не µm² и не
  fmax. `verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.

## Работы и грубые интервалы

| Работа | Остаток, чел.-дней | Зависимости и граница приёмки |
|---|---:|---|
| Согласовать provisional MMIO/DMA/IRQ ABI и негативные сценарии | 2–6 | Проверить ownership, защиту, ошибки, удержание и starvation; зафиксировать версионируемый контракт. |
| Расширить assertions/coverage | 5–15 | Добавить измеримое покрытие, интеграционные и fault/reset случаи; при необходимости formal. Не приравнивать directed PASS к полному coverage. |
| Технологический синтез CPU и complete top | 10–30 | Выбрать цель и библиотеку, учесть оставшиеся P1/P2 риски и семантику моделей, получить воспроизводимые mapped netlist и проверки. Word-level `check` и lint 0 недостаточны. |
| Первый STA с условной библиотекой | 5–15 | Нужны OpenSTA, совместимая liberty, mapped netlist и корректные ограничения. Такой прогон не является timing signoff реальной платы/кристалла. |
| Media acceptance, E57 filesystem/media-state | 8–25 | Golden 13/13 и pipeline 13/13 закрыты; hybrid-прогон 13/13 (вариант D) закрыт как pre-screen; остаются E57 filesystem/media-state и сравнение state/memory/output. Три слота — текущая граница. |
| Полный native MONSYS OS boot с заданием | вне scope | Официально вне scope (01.12.2026); RTL dispatch/ABI покрыт. При отдельном возврате — 20–60+ и гостевые обработчики/сервисы, не только hosted-модель. |

Для **семи пунктов checklist**, если по MONSYS принимается точный blocker, а
не полный native boot, ориентир — **20–60+ человеко-дней** после выбора цели и
инструментов. Golden- и pipeline-прогоны всех `.dub` закрыты (13/13);
hybrid-прогон 13/13 (вариант D) закрыт как pre-screen; media acceptance и
native boot — отдельные расширения выше;
интервалы не являются независимыми и не складываются механически. Неизвестный объём синтеза hosted math/print и
поведение новых томов могут существенно увеличить остаток. Повторно оценить
после первых mapped netlist и регрессии динамических томов.

## Критический путь

1. Согласовать ASIC target и временную библиотеку для первого STA (FPGA/board
   вне scope).
2. Получить mapped CPU и complete top, учесть оставшиеся P1/P2 риски, затем
   выполнить STA с явно отмеченными допущениями.
3. Параллельно согласовать MMIO/DMA и расширить проверки; отдельно решить,
   является ли точный MONSYS blocker достаточным для приёмки.
4. Закрыть E57 filesystem/media-state в объёме acceptance; pipeline-прогон
   13/13 уже закрыт, hybrid-прогон 13/13 (вариант D) закрыт как pre-screen.
   Каталог E57-томов уже
   реализован; расширение сверх трёх слотов выполнять только при
   подтверждённой потребности.

Старые проценты из gate-проекта и прежняя общая оценка `~72%` не имеют общей
измеряемой шкалы для нынешнего RTL/SoC scope. Новую суммарную «готовность в
процентах» не заявляем до согласования весов и критериев каждого gate.
