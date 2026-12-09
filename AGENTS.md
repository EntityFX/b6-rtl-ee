# БЭСМ-6: RTL

> **Язык документации.** Вся Markdown-документация в этом репозитории пишется
> на русском языке. Код, команды, пути, имена файлов, идентификаторы, URL и
> технические имена собственные не переводятся.

## Цель

Рукописный SystemVerilog RTL БЭСМ-6: загрузка MONSYS, выполнение Dhrystone и
проверка поведения по C#-эталону `C:\projects\besm6.net`. C# — только эталон и
источник образов; в соседний репозиторий не вносить изменения без отдельной
задачи.

## Что входит в проект

- `sv/rtl/` — RTL: CPU, память, экстракоды, сервисы, верхний уровень;
- `sv/tb/` — тестбенчи, RAM, фикстуры;
- `tests/` — RTL-тесты;
- `hardware/chip_specs/`, `hardware/chips/specs/`, `hardware/chips/MICROCIRCUITS-AND-PRIMITIVES.md` —
  спецификации микросхем;
- `tools/rtl_sim.py`, `tools/export_rtl_fixture.py`,
  `tools/rtl_retire_compare.py`, `tools/monsys_retire_compare.py`,
  `tools/native_monsys_proof.py`, `tools/dub_loader_image.py`,
  `tools/CSharpBridge/`, `tools/besm6tape.py`;
- `tapes/` и `examples/` — ленты и небольшие задания на разных языках,
  включая Dhrystone;
- `docs/papers/paper-besm6-chip.md` и `docs/paper-besm6-chip.bib` — статья о
  разработке и библиография;
- `fpga/` — FPGA-профили, board wrappers, constraints и скрипты сборки.

Python-модели, gate-композиты, harness и старые планы удалены. Не возвращать
их без явной задачи.

Официальная цель интеграции — только `besm6_soc_complete_top`. Остальные
SoC-топы, в том числе `besm6_soc_monsys_top`, — validation/legacy slices.
Карта и ограничения — `docs/architecture.md`, `docs/soc.md`;
доказательная база и статус — `docs/verification.md`;
профили плат и измеренные сборки — `docs/boards.md`;
текущий прогноз работ и план приёмки — `docs/roadmap.md`.
Индекс и правила документации — `docs/README.md`: один слой — один
канонический документ, без новых per-milestone дубликатов.

## План оптимизации полной машины

Канонический план от 2026-12-06 — `docs/performance.md`, §8
«План оптимизации полной машины с видео, клавиатурой и SD».
Текущий статус исполнения — §8.0 (обновление документа в `3019dde`);
перед работой сверяться с ним, а не только с историческими таблицами.
Это план, не свидетельство выполненных работ и не разрешение автоматически
реализовывать все этапы вне текущей задачи пользователя.

- Основная цель максимальной конфигурации — Tang 138K, `PIPE_CORE=1`,
  64K×48 в BSRAM, настоящие print/media, SD для барабанов/дисков/лент,
  текстовое видео 128×48 и клавиатура. Tang 60K — отдельный компактный профиль.
- Порядок: **P0** воспроизводимый baseline и счётчики → **P1** полный
  synthesis/P&R, clocks/CDC и сервисы → **P2** SD-кэш/передачи → **P3** CPU/FPU
  и частота → **P4** видео и guest-visible ввод → **P5** аппаратная проверка.
- Оптимизировать время реальных заданий с включённой периферией, не только
  fmax. Сравнивать одинаковые commit/параметры/defines/constraints и сохранять
  версии инструментов. Wall-clock симулятора не равен производительности FPGA.
- Первый bitstream-кандидат — `besm6_tang138k_full_8m33_top`:
  SoC **8,33 МГц**, pixel **25 МГц**, math-off
  (`BESM6_NO_HOSTED_MATH`). Это bring-up, не достигнутый максимум;
  завершённые routed JSON/bitstream в снимке §8.0 ещё не получены.
- Частоты повышать поэтапно: **8,33 → 12,5/16,67 → 20 МГц (vendor PLL) →
  25/33 МГц**, только по реальному routed fmax и timing closure.
  Stub 50/N не даёт равномерные 20 МГц; чередование периодов не заменяет PLL
  и не позволяет ограничивать timing одним средним периодом 50 нс.
- **20,31/21,37 МГц — core-only OOC**, не полная машина.
  Для полной 138K-конфигурации пока есть только pre-route оценка **9,09 МГц**,
  не измеренная routed fmax. P&R с target 25 МГц — измерительный прогон,
  не доказательство работы на 25 МГц.
- В §8.0 зафиксированы RTC synchronous reset/narrow BCD после отказа
  Gowin `dfflegalize` на async-reset + `DATE_INIT` и LUT-аудит ветки:
  **−6 316 LUT1–4 / −4 704 packed LUT4**. Ожидаемые **~76–77k packed LUT4**
  вместо ~80,6k — прогноз, не итог полного synthesis/P&R и не merged-результат.
  Не считать промежуточные block/pack-измерения полным routed fit.
- Оценки частот для 28 нм в `docs/performance.md` — экстраполяция,
  не STA, не измерение и не гарантия производительности ASIC.
- Горячие код и данные держать в BSRAM. SD — внешняя память/backing store;
  paged MMU сам по себе не реализует политику swap.
- Потоковый `besm6_sd_spi_stream` уже используется в
  `sv/rtl/storage/besm6_media_sd_store.sv`. Не повторять устаревший пункт §3
  `docs/performance.md` об удалении секторных регистров как новую задачу
  для этого backend; legacy whole-sector wrapper проверять отдельно.
- Расширение SD-кэша, CMD18/CMD25 и prefetch принимать по измерениям.
  Сохранять dirty до успешной записи, проверять flush/handover, ошибки и
  переходы 6-байтных слов через границы 512-байтных секторов.
- Видео не должно незаметно терять вывод; клавиатуру проверять по пути
  «клавиша → очередь → guest-visible ввод», не только по отображению на TERM.
  Пиксельная графика — отдельное расширение, не существующий текстовый режим.
- После изменения CPU/FPU: lockstep, FPU-тесты, ISA sweep и 13/13 `.dub`.
  Для SD/UI — профильные directed/integration-тесты; для частоты/площади —
  свежий полный synthesis/P&R. `--timing-allow-fail` не является timing closure.
- DSP-вариант FPU уже существует, но его включение требует рабочего
  bitstream-flow; DDR3 backend остаётся заглушкой. Не выдавать отключение
  сервисов (`BESM6_EXTERNAL_SERVICES`) за оптимизацию полной машины.
- Различать exact-симуляцию, mapping, pack, placement, routing, bitstream и
  физическую проверку. Не складывать площади вложенных block-level scopes.

## Архитектурные требования

- CPU конвейерный; блок — логический владелец состояния.
- `C/M16` — один регистр, `M0` — константа ноль.
- Межблочные интерфейсы явно задают данные, load/hold/clear, готовность,
  ожидание и фиксацию результата.
- После завершения level-запроса к шине мастер снимает `req` минимум на один
  такт перед следующей транзакцией; не допускаются двойные completion.
- C# `ModifiedInstructionAddress` применяется ко всем адресным полям, включая
  `vlm/vzm/v1m/vjm/vtm`.
- Левый экстракод потребляет всё слово: `K+1, H=0`.
- Адрес 0 — нулевой операнд: чтение 0, запись игнорируется.
- Экстракоды завершаются в логическом режиме с сохранением флагов R.
- Неподдержанные команды/режимы дают явный trap/unsupported, а не ложный успех.
- Не заявлять `verified` без сравнения с эталоном и без прохождения тестов.
- Guest `*77` MMIO и внешний DMA ABI реализованы, но остаются provisional;
  произвольный неподдержанный адрес или режим не должен давать ложный успех.

## Проверка

```powershell
$env:IVERILOG_BIN = "$env:TEMP\iverilog-portable\app\bin"
python -X utf8 -m unittest tests.test_besm6_rtl -v
python -X utf8 -m unittest tests.test_besm6_xc_wrapper -v
python -X utf8 -m unittest discover -s tests
python -X utf8 tools/rtl_sim.py --top besm6_machine `
  --mem sv/tb/fixtures/hello.mem --expect 1
python -X utf8 tools/rtl_sim.py --top besm6_machine `
  --mem sv/tb/fixtures/smoke.mem --expect 2
```

Дифференциальная проверка: `tools/rtl_retire_compare.py` и
`BESM6_TYPED_TRACE` (см. `README.md`). Сравнивать K/H/A/Y/R/C-active
(историческое ApplyC; сигнал `c_active`)/M0..M15, retired-границы и память
32K×48.

Для ограниченного cold-start MONSYS с пустым барабаном и полным сравнением до
STOP (нужен C#-эталон и собранный bridge; каталог вывода должен быть новым):

```powershell
python -X utf8 tools/monsys_retire_compare.py `
  --output "$env:TEMP\opencode\monsys-compare-new" `
  --count 100000 --max-cycles 1500000 --allow-stop
```

Исторический снимок suite: **348 ran, 346 OK, 2 skipped, 0 failures/errors**.
Оба skip — opt-in long pipeline `.dub` (`BESM6_PIPE_DUB=1`,
`BESM6_PIPE_DUB_HELLO=1`), не отсутствующие фикстуры. Clean checkout:
**345 ran, 337 OK, 8 skipped, 0 failures**; fast CI: **24 ran, 0 skipped**.
Эти числа не являются результатом нового прогона текущего checkout.
Более поздний документированный прогон 2026-12-03: **359 ran, OK, 6 skipped**
(`docs/verification.md`). Для новой задачи сообщать фактически выполненные
проверки и не переносить исторический PASS на изменённую конфигурацию.

Статус-числа (13/13, CPI, fmax, площадь, formal, счётчики тестов, non-claims)
живут в единственном источнике [`docs/status.json`](docs/status.json), а
человекочитаемый снимок — в генерируемом [`docs/status.md`](docs/status.md) и
блоке `README.md`. Не дублировать эти числа вручную: менять JSON и запускать
`python -X utf8 tools/docs_status.py --write`, проверка — `--check`
(входит в fast CI). Документационный lint (`tools/docs_lint.py --check`) держит
бюджет корневых `docs/*.md`, журнал решений D1–D20 и допустимые счётчики
прогонов.

## Ограничения

- Yosys/Slang прошёл CPU-only и complete-top word-level `check -assert`
  (full-top: 1 warning — async load `p_attach.i` в `besm6_media.sv:1121`,
  0 problems; CPU-only: 0 warnings / 0 problems); это не mapped synthesis.
  Verilator lint текущего дерева — **0 warning'ов**
  (`c577dcf`, media width cleanup); исторический счёт 204 не является текущим.
  Остаточные риски — `docs/roadmap.md`.
- Formal: **36 задач — 26 PASS, 2 UNKNOWN (SMT induction), 8 ожидаемых FAIL**
  (negative controls); контур на `c4da371` — расширение 26-задачного на
  `4df9292` задачами fetch-FIFO/hazard. Очередь памяти доказана unbounded
  композиционным PDR, прямой монолитный PDR остаётся UNKNOWN. Это safety, не
  coverage closure. Детали — `synth/formal/README.md`.
- Mapped netlist и timing-измерения существуют для отдельных конфигураций:
  ECP5/Gowin core-only OOC, Sky130 area и урезанные Tang 60K console-сборки
  с P&R/bitstream. Это не signoff полной машины с видео и всеми сервисами;
  аппаратная работоспособность не доказана. Актуальные границы —
  `docs/boards.md`, `docs/performance.md`, `docs/verification.md`.
  Исторический generic netlist: SoC 218 153 ячейки, CPU 180 831 ячейка /
  1 238 FF, конвейер с retimed FPU — 106 915 ячеек / 2 986 FF;
  это не LUT, не µm² и не fmax.
- Pinout, BOM и PCB вне текущей задачи; без отдельной просьбы их не трогать.
- `besm6_media` — упрощённая dense-модель, не исторический контроллер.
  E57 ASSIGN использует внешний каталог из трёх томов и точный `tape_id`;
  отсутствие тома/запрет записи дают trap. Три слота — текущая граница.
- Внешняя media-память включает отдельную writable physIo-копию bootstrap-
  диска; внешняя среда должна инициализировать её до работы, RTL сам её не
  копирует.
- Пустой MONSYS достиг STOP с 76174 совпадающими retire-границами, памятью и
  202 символами вывода; полный OS boot/запуск задания через SoC не доказан.
- `NUMBER=10` на hosted-стенде на текущем RTL дошёл до STOP без
  `+DEBUGCONT`: 7 018 051 retired, конечные регистры/M, 0/32768 отличий памяти
  и 40 636/40 636 символов вывода совпали с C#; это не hardware boot.
- BEMSH на hosted-стенде с реальным `tapes/bemsh.739` дошёл до STOP:
  1 043 000 retired, K/H/A/Y/R/C и M0..M15 совпали, 0 отличий в 32768 словах
  памяти, 2138/2138 символов вывода совпали с C#. Это hosted fixture, не
  native MONSYS OS boot. E57 `EA=0` (floor) и E71 register-relative output
  теперь реализованы. Native RTL dispatch/ABI done; full native MONSYS OS boot
  вне текущего scope и blocked в C# reference media/bootstrap path — см.
  `docs/monsys.md`. Acceptance native-направления — dispatch/ABI
  tests; functional acceptance — hosted MONSYS/примеры (boot/печать/счёт).
- Golden hosted `.dub`: **13/13 PASS** exact на `b8b964d` и `97f8a70`,
  0 TIMEOUT/UNSUPPORTED/TOOL_ERROR. Прежние bounded `+MAXC=15000000` TIMEOUT
  на `75864fb` — исторические; `*71` выдаёт KOI7/ASCII, а не GOST `*64`.
- Конвейер M1–M4b2c закоммичен: 80/80 канонических кодов декодера, 30 pipeline-тестов;
  **13/13** real pipeline `.dub` PASS exact (10 до retimed FPU, 3 Dhrystone
  после), агрегатный CPI 2,776 (исторический pre-FPU-split baseline).
  На `fpu-div-pack` документированы 13/13 exact и CPI **2,9194**;
  не смешивать эти конфигурации (`docs/microarchitecture.md`, §13).
  Доказательство старого baseline — union трёх прогонов: main
  6 PASS, small 5 PASS (`bemsh` дублирует main), remaining Dhrystone 3 PASS;
  это не один `summary.json`. Wall-clock Icarus на раннем `assem`: 276,22 s
  golden против 651,89 s pipeline — историческая точка до M4b2c; после retimed
  FPU не перемерялся.
- Hybrid Verilator (C++ media через DPI): быстрый вариант **D (pipeline core +
  O2)**, `assem` — exact state/32768 memory/output SHA, **24,4 s против 220,3 s
  у Icarus (~9,0×)**; все **13/13** hosted `.dub` прошли exact через
  `--hybrid-exe`, суммарно **1284,5 s против 11 717,2 s (~9,1×)**. Сборка
  ~54–73 s при пике ~2,0–2,1 ГБ, exe 3,97 МБ. Это не full-RTL media signoff и
  не cycle-accurate; RTL `besm6_media` на Icarus остаётся референсом.
- Микрокод E64 finish — **NO-GO** (+31.7 % cells, +59.1 % FF); трек остановлен.
- MONSYS cold boot с реальным `examples/assem.dub` job (drum 1 + MONSYS disk)
  прошёл полностью: 880 206 retire-границ, память и 1302 символа вывода
  совпали. Это hosted job path, не native OS boot.
- Нет реальной DRAM-микросхемы/электрической модели; `besm6_dram_ctrl` —
  функциональный CSR-контроллер, не JEDEC/electrical signoff.
- `verified=false`, `hardwareOsBootProven=false`; timing полной целевой машины
  не закрыт. Измеренные timing-результаты отдельных OOC/console-конфигураций
  указывать только с их scope, параметрами и инструментом.

## Git

Коммитить RTL, тесты, спецификации и минимальные tools. Не добавлять
`reports/`, `bin/`, `obj/`, `*.pyc`, `__pycache__`, большие медиа. Push —
только по явной просьбе.
