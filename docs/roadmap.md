# Roadmap: RTL/SoC, effort и качество

Дата: 02.12.2026. Базовая точка: `a02fa64`. Документ сводит в одно место план
до 100% RTL, оценку остатка и quality-backlog. Это инженерный план приёмки, а
не обещание даты, не измерение производительности и не отчёт о синтезе.
«100% RTL» имеет смысл только при выполнении Definition of Done: функциональное
поведение, синтезируемость, timing и hardware/FPGA-проверка — разные уровни с
разными зависимостями.

> **Обновление 03.12.2026.** FPGA-профили A200T/Zynq/Tang и paged MMU уже
> добавлены; ECP5 timing и Sky130 area измерены. Актуальный статус —
> [`status.md`](status.md).

## Текущий подтверждённый статус

| Проверка | Статус на 02.12.2026 |
|---|---|
| Golden hosted `.dub` | **13/13 PASS** exact на `b8b964d` и `97f8a70` (`+EXPECT=3`, без `+DEBUGCONT`, 0 TIMEOUT/UNSUPPORTED/TOOL_ERROR, state/memory/output exact) |
| Pipeline `.dub` | **13/13 PASS** exact (10 до retimed FPU, 3 Dhrystone после); 80/80 кодов декодера, 30 pipeline-тестов, агрегатный CPI **2,776** |
| Hybrid Verilator, вариант D | **13/13** exact через `--hybrid-exe`; `assem` 24,4 с против 220,3 с Icarus (~9,0×), суммарно 1284,5 с против 11 717,2 с (~9,1×) |
| Icarus regression, текущее дерево | **348 ran, 346 OK, 2 skipped, 0 failures/errors**; оба skip — opt-in long pipeline `.dub` (`BESM6_PIPE_DUB=1`, `BESM6_PIPE_DUB_HELLO=1`) |
| Clean checkout | **345 ran, 337 OK, 8 skipped, 0 failures**; fast CI — **24 ran, 0 skipped** |
| Formal (`4df9292`, расширен `c4da371`) | **36 задач: 26 PASS, 2 UNKNOWN (SMT induction), 8 ожидаемых FAIL** (negative controls) |
| Verilator lint complete-top | **0 warnings** (`c577dcf`); исторические 180/184/204/206 — только исторические снимки |
| Slang full-top | **1 warning / 0 problems**: async load `p_attach.i`, `sv/rtl/besm6_media.sv:1121`; CPU-only — 0/0 |
| MONSYS empty-drum cold start | `RETIRE_OK=76174`, `MEMORY_OK=32768`, `OUTPUT_OK=202` |
| MONSYS + реальный `assem` job | 880 206 retire-границ; память и 1302 символа вывода совпали с C# |
| BEMSH `tapes/bemsh.739` | STOP, **1 043 000** retired, 0/32768 отличий памяти, **2138/2138** символов вывода |
| Dhrystone `NUMBER=10` | STOP, **7 018 051** retired, **28 843 429** тактов, 0/32768 отличий, **40 636/40 636** символов |
| E64 microcode finish | **NO-GO** (+31,7% generic-ячеек, +59,1% FF); трек остановлен |
| Generic area (word-level, не LUT/µm²) | SoC 218 153 ячейки; CPU 180 831 / 1 238 FF; pipeline с retimed FPU 106 915 / 2 986 FF |

Границы статуса: golden и pipeline — hosted-прогоны, а не native OS boot.
MONSYS проверен как hosted job path; native dispatch/IRQ/guest handlers
доказаны directed-тестами, но полный native boot вне scope. Hybrid — pre-screen,
не signoff и не cycle-accurate. Formal —
safety-свойства, не coverage closure. Slang/Yosys `check` — структурная
проверка word-level, не mapped synthesis и не STA. Icarus wall-clock на раннем
`assem` (276,22 с против 651,89 с) — исторический, до M4b2c; после retimed FPU
не перемерялся.

## Definition of Done (обязательно для «100% RTL»)

1. Все заявленные `.dub` и hosted MONSYS job дают точное совпадение с C# по
   K/H/A/Y/R/C-active, M0..M15, 32768 словам памяти и выводу, без trap и
   unsupported; либо для сценария официально принят точный blocker. Full
   native MONSYS OS boot **вне scope** (решение 01.12.2026): C# reference не
   меняется, acceptance — hosted boot/job, печать и правильный счёт.
2. Media/E57 обеспечивает заявленный набор томов, unit'ов, файловых операций и
   режимов записи; неподдержанное явно трапает, без ложного успеха.
3. RTL проходит lint без ошибок; текущий Verilator lint — **0 warnings**,
   width/CDC/initialization waivers оформлены. Slang — 0 errors / 0 problems.
4. Есть mapped netlist на выбранной библиотеке и STA без violations на целевой
   частоте; сохранены tool versions и отчёты.
5. Directed + differential + assertions + coverage закрывают согласованный
   scope; известные пропуски перечислены и не считаются прохождением.
6. Целевой сценарий проверен на FPGA/плате, либо scope 100% RTL официально
   ограничен FPGA-уровнем.

Pinout, BOM, PCB, электрическая квалификация и сертификация — вне scope, если
не согласованы отдельно.

## Приёмочные ворота по потокам

| Поток | Содержание | Gate |
|---|---|---|
| **F** — Functional hosted closure | Golden и pipeline all-`.dub`, media/hybrid acceptance, повтор `NUMBER=10` и MONSYS | Golden-таблица закрыта; pipeline-таблица без «неизвестно»; BEMSH и Dhrystone exact |
| **N** — Native MONSYS OS job | Hosted job до результата; directed proof RTL dispatch/ABI; full native boot вне scope | Hosted job exact; native dispatch/ABI покрыт; blocker зафиксирован |
| **M** — Media/E57 scope | `VOLUME_SLOTS`, `FILE_SEARCH`/`FILE_OPEN`/`SCRATCH_OPEN`, release, несколько unit'ов, physIo | Directed + end-to-end media; все неподдержанные режимы трапают |
| **Q** — RTL quality/verification | Lint/width, scoreboard'ы, SVA, coverage, CI, clean-checkout regression | Lint/assertions/coverage gates; воспроизводимая регрессия |
| **S** — Synthesis/STA | Target/библиотека, constraints, mapped CPU и complete top, frequency sweep | Mapped netlist + STA clean; structural `check` недостаточен |
| **H** — FPGA/board | Bitstream, media/UART/timer/DRAM, smoke, MONSYS/Dhrystone/BEMSH | Целевой сценарий работает на hardware/FPGA |

Зависимости: F и N параллельны; M зависит от подтверждённых требований F/N; Q
начинается сразу в части lint/assertions/scoreboard, финальный coverage — после
стабилизации F/M/N; S требует стабильного RTL и выбранной библиотеки; H зависит
от S и платы. Synthesis smoke и frequency sweep запускаются до финальной
functional-приёмки, чтобы не найти timing/area-блокер поздно.

## Оставшаяся трудоёмкость

Оценка в человеко-днях, интервалы широкие и **не складываются механически**.
Это не календарный прогноз: нет статистики фактической трудоёмкости и
утверждённой библиотеки/цели синтеза. Один человеко-день — работа одного
инженера; календарное время зависит от людей, инструментов и последовательных
зависимостей.

| Работа | Остаток, чел.-дней | Зависимости и граница приёмки |
|---|---:|---|
| Согласовать provisional MMIO/DMA/IRQ ABI и негативные сценарии | 2–6 | Ownership, защита, ошибки, удержание, starvation; версионируемый контракт |
| Lint/width closure (P0–P2) | 6–15 | P0 1–3, P1 2–6, P2 3–8, верификация 1–3; см. backlog ниже |
| Расширить assertions/coverage и flow scoreboard'ы | 5–15 | Измеримое покрытие, fault/reset, интеграционные случаи; directed PASS ≠ coverage |
| RTL hardening/coverage целиком (Q) | 15–40 | Включает пересечение с lint/width; не суммировать с строкой выше |
| Технологический синтез CPU и complete top | 10–30 | Цель и библиотека, P1/P2 риски, воспроизводимый mapped netlist |
| Первый STA с условной библиотекой | 5–15 | OpenSTA, совместимая liberty, mapped netlist, корректные constraints; не signoff платы |
| Media acceptance, E57 filesystem/media-state | 8–25 | Golden и pipeline 13/13 закрыты, hybrid D 13/13 — pre-screen; остаются E57 state и сравнение state/memory/output |
| Native MONSYS OS boot с заданием | вне scope | При отдельном возврате — 20–60+ и гостевые обработчики/сервисы, не только hosted-модель |

Сводный ориентир при принятом точном MONSYS blocker: **20–60+ человеко-дней**
после выбора цели и инструментов. Верхняя граница растёт, если hosted
math/print попадают в synthesizable scope или новые тома меняют media-state.
Повторно оценивать после первых mapped netlist и регрессии динамических томов.
Прежняя общая оценка `~72%` не имеет общей измеряемой шкалы с текущим
RTL/SoC scope; новую «готовность в процентах» не заявляем до согласования
весов и критериев каждого gate.

## Verification-first принципы

RTL и проверки развиваются вместе; верификацию нельзя откладывать до момента,
когда блок уже стал сложным. Для каждого нового блока/интерфейса обязательны:

1. **Транзакционная модель/scoreboard** — сравнение не только с финальной
   C#-фикстурой, но и с независимой моделью транзакций на уровне блока.
2. **Randomized valid/ready и backpressure** — случайные задержки ready, burst,
   одновременные read/write, проверка no-loss/no-double-completion/зависаний.
3. **SVA** — инварианты valid/ready, single-outstanding, owner stability,
   no-double-completion, media single-owner, no-fake-success, reset/clear.
4. **Functional coverage** — bins по media/E57, IRQ/MMIO/DMA, service fabric и
   отказам; покрытие не заменяется числом directed-тестов.
5. **CI-контур** — быстрый smoke на коммит, полный differential и long-job
   отдельно; `skipped`/`TIMEOUT` никогда не PASS.
6. **Ревью агентских тестов** — сгенерированный тест лишь черновик; семантика
   проверяется по C#/спецификации, а не по факту «зелёного» прогона.
7. **Ранний synthesis** — mapped synthesis и frequency sweep до финальной
   functional-приёмки, чтобы не обнаружить timing/area-блокер поздно.

## Quality/lint/width backlog

Аудит read-only; текущее дерево после media width cleanup — 0 lint warnings.
Счётные таблицы 206/204 — pre-fix снимки и доказательством текущего статуса не
являются.

### P0 — correctness / false-success (закрыты, сохранить как regression)

- **P0-1, M[13] alias.** Было `& 6'h3F`, из-за чего unit 88..103 алиасились в
  24..39 и могли смонтировать том вместо trap. Исправлено на полное 7-битное
  поле (`& 7'h7F`); directed test `e57_assign_m13_88_alias_refused`.
- **P0-2, E57 floor.** 7-битный `ea` переполнялся на отрицательном экспоненте,
  и floor возвращал большое число вместо нуля с `TRAP=0`. Исправлено signed
  `int ea`; directed test `e57_floor_tiny`.
- **E71.** После terminal output добавлен C#-эквивалентный LF.

Exit-критерий: directed-тесты на M[13] 88..103 (trap, без mount) и floor с
экспонентой 0 / старшими битами мантиссы (ноль, без false done); lint не вырос;
Slang 0 errors / 0 problems; повтор BEMSH и `NUMBER=10` exact. Mapped synthesis
из этих проверок не следует.

### P1 — width/address/data-path риски

Не все подтверждённые баги: это места, где ширина выражает реальный адресный
или data-path замысел и требует явного решения, assertion или equivalence-теста.

- **P1-1, `merge48` → узкие CSR.** 48-битный byte-lane merge присваивается в
  16-битный `uart_baud_q`, 32-битный `sup_service_q[79:48]` и 13-битный
  `mmu_page_q`. Запись может пройти `width_ok` и ничего не обновить. Нужен
  контракт byte lanes: явный slice + assert нулевых невалидных lanes либо merge
  только полей; directed-тест по каждому byte enable.
- **P1-2, `A := M[...]`.** 15-битные `selected_m`/`m_read[]` неявно
  zero-extend'ятся в 48-битный `a_next`. Сверить с C# и сделать расширение
  явным (`{33'b0, ...}`); sign extension был бы реальной ошибкой.
- **P1-3, media-адреса.** 21-битный внешний адрес собирается из 32-битной
  арифметики и сужается; диапазоны сейчас проходят, но доказательство размазано
  по control-проверкам. Явно задать ширины localparams/времянок, формировать
  адрес после range-check, добавить assertions: `c_zone < DISK_ZONES`,
  `c_disk_slot < DISK_SLOTS`, `c_disk_idx < 16`, `e70_cur_addr < MEDIA_WORDS`.
- **P1-4, делители hosted math.** 82-битные `num / {41'd0, rb}` и `%`, а также
  192-битные `v / den` и `%` дают риск огромного комбинационного делителя.
  Решить, входит ли hosted math в synthesizable release; если да —
  конвейеризовать или заменить bounded restoring divider и перепроверить
  area/timing. Это отдельно от lint.

Exit-критерий: у каждой адресной времянки явная ширина и range assertion;
поведение byte lanes документировано и покрыто тестами; `A := M` сверен с C#;
все `WIDTHTRUNC` в address/data-путях удалены или закрыты обоснованным waiver.

### P2 — style/noise и waiver debt

- Slang async-load `p_attach.i`: объявить/инициализировать переменную цикла вне
  clocked-процесса либо использовать `for (int i = ...)`.
- `besm6_print.sv:97`: `localparam logic [3:0] LINEW = 128` обрезает 128 в 0;
  параметр не используется — удалить или расширить.
- `head + count` и `% QUEUE_DEPTH` в mem_controller: явная 4-битная
  арифметика/индексы.
- Age-сравнения в bus/guest_mmio/service_arbiter: sized-константы вместо int.
- `fault_index_i` vs `fault_count_q`, loop index → 3-битный selector,
  `LAST_INDEX`: явные slice/zero-extension.
- Truncation-группы в math/fpu/print/media: явные ширины и assertions вместо
  неявного доказательства инвариантами.

Exit-критерий: `-Strict` проходит при коротком review-списке waivers либо
достигнут согласованный warning budget; **0 warnings удерживается как
regression gate**; Slang — 0 errors, 0 problems и 0 warnings либо
документированный waiver на известный `p_attach.i`; waivers — по классам и
причинам, без blanket `-Wno-WIDTH`.

### Проверка после каждой партии изменений

1. `run_verilator_lint.ps1` — зафиксировать total и счётчики по классам.
2. `run_slang_check.ps1` — 0 errors и `0 problems`; записать warnings.
3. `run_yosys.ps1` — зафиксировать ограничение native frontend (`import` в
   `besm6_decoder.sv`), не называть это mapped synthesis.
4. `python -X utf8 -m unittest discover -s tests` — полная регрессия.
5. BEMSH и `NUMBER=10` — сравнить регистры, 32768 слов и вывод с C#.
6. Только после отдельного решения по target/library — mapped synthesis + STA.

### Что уже чисто

Нет `LATCH`, `BLKSEQ`, `COMBDLY`, `MULTIDRIVEN`, `UNOPTFLAT`, `UNDRIVEN`,
`CASEINCOMPLETE`, `IMPLICIT` и `%Error` в complete-top lint. Нет
synthesizable `initial`/`$display`/`$readmem`/file I/O/delay/assertion; единственный
`initial`/`$value$plusargs` — в `besm6_media.sv:422-462` за
`BESM6_SIM_PRELOAD`, и complete-top `.f` этот макрос не определяет. У media
attachment один владелец процесса (`p_attach`); FSM-регистры имеют reset. Media
directed-тест проходит, но два P0-случая в него не входили — теперь добавлены.

## Явные не-заявки

- `verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.
- Нет mapped netlist, STA, timing/area closure, CDC/RDC signoff, fmax и
  потребления; generic-ячейки — не LUT, не µm² и не площадь кристалла.
- Нет coverage closure: formal 36 задач — safety-доказательства, а 8 FAIL —
  ожидаемые negative controls; прямой монолитный PDR очереди памяти остаётся
  UNKNOWN.
- Hosted math/print/media не объявляются историческими аппаратными
  контроллерами; guest MMIO/DMA ABI остаётся provisional.
- Full native MONSYS OS boot, FPGA/board, pinout, BOM, PCB, электрическая
  квалификация и сертификация не входят в текущий scope.
- Микрокодовый E64 finish остановлен и в остаток не входит; прежние 180/184/
  204/206 lint и старые проценты готовности — исторические, не текущий статус.

## Заменённые файлы

Настоящий документ заменяет три исторических источника (они слиты сюда и
удалены из дерева):

- `rtl-100-plan.md` — DoD, потоки F/N/M/Q/S/H, gates, зависимости.
- `effort-forecast.md` — база, интервалы, критический путь.
- `rtl-quality-backlog.md` — P0–P2, lint/Slang, проверки.

## Следующий этап: оптимизация без ухудшения производительности

Текущий приоритет — **площадь/транзисторы и чистота docs/artifacts**, а не
заявка на fmax, timing signoff или рост производительности. Любая оптимизация
считается улучшением только при сохранении точной функциональности и
неухудшении CPI/тактов. Golden-прогон — эталон-оракул, а не материал для
подгонки RTL под его внутренности.

### Протокол измерения

До и после каждого изменения, на одном хосте, с одинаковыми флагами и
tool versions, измеряются четыре реперные точки:

| Сценарий | Что фиксировать |
|---|---|
| `assem` (hosted job) | retired, cycles, CPI = cycles/retired, wall-clock отдельно |
| `b/hello` | то же; проверить, что это тот же golden-сценарий, не сокращённый |
| `bemsh` (`tapes/bemsh.739`) | retired, cycles, CPI, STOP, вывод |
| Dhrystone `NUMBER=10` | retired, cycles, CPI; ожидаемая база 7 018 051 / 28 843 429 |

Требования к зачёту:

1. **13/13 golden `.dub` — exact state / 32768 memory / output**, без
   TIMEOUT/UNSUPPORTED/TOOL_ERROR и без изменения `+EXPECT`/`+DEBUGCONT`.
2. Для каждого сценария — before/after таблица с абсолютными значениями и
   дельтой; CPI и cycles не должны вырасти.
3. **No PASS without evidence**: без лога, команды, коммита и артефакта
   сравнения результат не считается прохождением. Повторный прогон обязателен
   при любом подозрении на шум; wall-clock не подменяет cycles/CPI.
4. Отдельно фиксируются lint (0 warnings), Slang (0 errors / 0 problems) и
   отсутствие новых formal-регрессий; functional exactness важнее любого
   area-выигрыша.

### Кандидатные оптимизации

- Удалить неиспользуемый/мёртвый RTL и дублирующиеся mux'ы; каждое удаление
  подтверждать reachability-анализом и регрессией, а не только синтезом.
- Разделять/переиспользовать adders и ALU там, где выигрыш по площади больше
  стоимости дополнительных mux'ов и удлинения critical path.
- Уточнить inference памяти: SRAM вместо flop-массивов, проверив порты,
  byte enables, reset/init и точные 32768 слов; inference не должен менять
  видимое поведение.
- Заменить mux-feedback на clock-enable, где это убирает flop'ы/mux'ы и не
  вносит новых reset/X-различий.
- Убрать debug-only пути из release-конфигурации (трассы, счётчики,
  `BESM6_SIM_PRELOAD`-ветки), сохранив их в sim-конфигурациях.
- Сокращать critical path FPU/ALU ретаймингом/перестройкой **без изменения
  числа тактов** и без изменения округления/результатов.
- Golden оставить только эталоном сравнения; не оптимизировать под его
  внутренние адреса, порядок или тайминги.

### Измеренные выигрыши

| Изменение | Площадь | Проверка |
|---|---|---|
| FPU: объединены 4 вызова `fpu_add` и 4 ветви `fpu_add_exponent` (`besm6_fpu_unit.sv`) | **90 176 → 59 840 cells (−30 336, −33,6 %)** | `test_besm6_fpu_unit` 3844 checks, pipeline lockstep 41–49, `assem` PASS, cycles 2 631 970 без изменений |
| Pipeline: logic-only ALU, FPU width trims, store-tag 15→12 | ожидается ~−1,4K gates и −66 FF | lockstep/units PASS, `assem` PASS, cycles 2 631 970 без изменений |

### Release/area config

В `besm6_xc_wrapper.sv` добавлен `BESM6_EXTERNAL_SERVICES`: при нём
`besm6_math`, `besm6_print` и `besm6_media` не инстанцируются, их выходы
tie-off, а dispatcher трапает сервисные extracodes. Default (без define)
остаётся точной RTL-конфигурацией для 13/13.

| Конфигурация | Defines | Назначение |
|---|---|---|
| default/signoff | — (или `BESM6_PIPE_CORE`) | 13/13 exact, реальные math/print/media |
| area/release | `BESM6_PIPE_CORE` + `BESM6_EXTERNAL_SERVICES` | CPU + dispatch без сервисных блоков |

Площадь area-конфига измеряется generic-синтезом (`synth -noabc -noshare`,
cells/FF), **не** LUT/fmax. Dense media (1 966 080 слов ≈ 94,4 Mb) в любом
случае остаётся external/host; на кристалле её нет.

### Жёсткое правило

**Любое изменение, которое увеличивает CPI/cycles хотя бы на одном из
четырёх сценариев или ломает exactness (state/32768 memory/output, 13/13),
подлежит откату.** Компромисс «площадь в обмен на такты» не принимается
молча: он либо отклоняется, либо оформляется отдельным явным решением с
зафиксированным baseline и повторным замером. Пока такого решения нет,
действует точная и неизменная по производительности версия; приоритет —
площадь/транзисторы и приведение docs/artifacts в порядок, а не fmax-заявки.
