# БЭСМ-6: RTL-реализация и стенд сверки

Рукописный SystemVerilog RTL советской ЭВМ БЭСМ-6 и стенд, который сравнивает
его с независимым C#-эталоном. Проект отвечает на практический вопрос: можно ли
воспроизвести архитектуру БЭСМ-6 в современном RTL и доказать совпадение
состояния, памяти и вывода на реальных программах.

Это **функциональная RTL-симуляция и hosted/diagnostic-стенд**. Это не нативная
загрузка ОС, не готовая FPGA-платформа и не подписанный кремний.

## Архитектура

Общая схема SoC. Подробнее — [`docs/architecture-diagrams.md`](docs/architecture-diagrams.md);
исходники, SVG и PDF — [`docs/diagrams/`](docs/diagrams/README.md).

![Общая схема SoC](docs/diagrams/01-general-soc.png)

## Что уже работает

- **Hosted-функционал:** 13 из 13 `.dub` программ проходят exact — STOP,
  `K/H/A/Y/R/C`, все 32K слов памяти и декодированный вывод совпадают с C#.
  Подтверждено двумя независимыми полными прогонами.
- **BEMSH** с реальным образом `tapes/bemsh.739`: 1 043 000 retired, exact
  state/memory/output, 2138/2138 символов.
- **MONSYS `*assem`:** 880 206 retire-границ, `MEMORY_OK words=32768`,
  `OUTPUT_OK chars=1302`, включая `HELLO, WORLD!`.
- **CPU и SoC:** 50 архитектурных команд; декодер перечисляет 80 кодовых
  значений (64 коротких + 16 длинных), включая резерв/экстракоды. FPU
  E50–E56, extracodes E57/E64/E70/E71, MMU, IRQ, debug/watchpoints,
  supervisor, boot ROM/copy, bus/arbiter, memory controller, DRAM controller,
  UART/timer, peripheral bridge.
- **Конвейер:** 4-стадийный вариант с lockstep на 80/80 канонических кодах
  декодера. На реальных примерах `assem` даёт CPI 2,916, `b/hello` — 3,025.
  Все **13/13** pipeline `.dub` прошли exact, без блокеров; 10 примеров
  (включая `dhrystone-baseline-ftn`) — до retimed FPU, последние 3 Dhrystone —
  уже с ним.
- **Верификация:** directed-тесты блоков, lockstep, seeded-random, formal,
  Verilator lint и generic synthesis.
- **Документация:** включая препринт [`docs/paper-besm6-chip.md`](docs/paper-besm6-chip.md).

> **Про «80 опкодов».** Архитектурный набор БЭСМ-6 — **50 команд**. Число
> **64** — размер 6-битного поля кода операции короткого формата, **16** —
> размер 4-битного поля длинного формата. Наш декодер перечисляет все **80**
> кодовых значений (64 + 16), включая резерв и экстракоды; это не 80 разных
> исторических инструкций.

## Аналоги и место проекта

**MESM-6 — ближайший аналог:** совместимый с БЭСМ-6 процессор на
Verilog/SystemVerilog. Реализован пользовательский режим, есть компилятор
Pascal и демонстрации на Basys 3 и DE10-Lite; проект изначально FPGA-first.
Ссылки: [статья на Хабре](https://habr.com/ru/post/450502),
[Hackaday](https://hackaday.com/2019/05/03/add-a-bit-of-soviet-era-super-computing-to-your-fpga),
[исходники](https://github.com/besm6/mesm6).

Эмуляторная линия — [SIMH-эмулятор БЭСМ-6](https://github.com/besm6/simh) и
независимый C#-эталон [`besm6.net`](https://github.com/EntityFX/besm6.net);
последний используется здесь как oracle для сверки.

**Чем отличается b6-rtl-ee.** Реализована полная машина, а не только
пользовательский режим: supervisor, MMU, экстракоды, IRQ и debug/watchpoints.
Hosted-сверка с C#-эталоном дифференциальная и точная на 13 программах `.dub` —
состояние, все 32 768 слов памяти и декодированный вывод. Добавлены формальные
safety-доказательства (не coverage closure). При этом b6-rtl-ee **не FPGA-first**
и не заявляет аппаратную готовность: это функциональная RTL-симуляция и
hosted/diagnostic-стенд. MESM-6 остаётся ближайшим аналогом; отличие — в
полноте машины и способе доказательства соответствия эталону.

## Чего пока нет

| Направление | Статус |
|---|---|
| Hosted 13 `.dub` | **13/13 PASS exact** |
| BEMSH | **PASS exact** |
| MONSYS `*assem` | **PASS exact** |
| Pipeline `.dub` | **13/13 PASS exact** (10 до retimed FPU, 3 Dhrystone с ним) |
| Formal | **36 задач:** 26 PASS, 2 UNKNOWN, 8 expected FAIL |
| Verilator lint | **0 warnings** |
| Generic synthesis | 218 153 cell SoC, 180 831 cell CPU |
| Mapped synthesis / STA | **заблокировано** — нет Liberty/OpenSTA/SDC |
| FPGA / board | **исключено** |
| Native MONSYS OS boot | **вне scope** по принятому решению |
| Физическая лента | контроллера нет; media — dense-модель |

Generic-числа ячеек не являются LUT, µm², fmax или площадью. Никаких
timing/area-заявлений без mapped netlist и STA нет.

## Быстрый старт

Нужны Python 3, Icarus Verilog 12 и .NET 8 для C#-эталона.

```powershell
$env:IVERILOG_BIN = "$env:TEMP\iverilog-portable\app\bin"

# Быстрый smoke
python -X utf8 -m unittest tests.test_besm6_rtl -v
python -X utf8 tools/rtl_sim.py --top besm6_machine `
  --mem sv/tb/fixtures/hello.mem --expect 1
python -X utf8 tools/rtl_sim.py --top besm6_machine `
  --mem sv/tb/fixtures/smoke.mem --expect 2
```

Полная сверка примеров:

```powershell
python -X utf8 tools/dub_regression.py `
  --out-root "$env:TEMP\opencode\b6-regression" `
  --pattern "examples/**/*.dub"
```

Тот же прогон на конвейере:

```powershell
python -X utf8 tools/dub_regression.py `
  --out-root "$env:TEMP\opencode\b6-pipeline" `
  --only b/hello --pipe-core
```

Полный `unittest discover` на текущем дереве: **348 ran, 346 OK, 2 skipped,
0 failures/errors**. Оба skip — opt-in long pipeline `.dub` (`BESM6_PIPE_DUB=1`,
`BESM6_PIPE_DUB_HELLO=1`), не отсутствующие фикстуры. Clean checkout:
**345 ran, 337 OK, 8 skipped, 0 failures**; fast CI: **24 ran, 0 skipped**.

## Как устроен проект

```text
CPU core (golden 4-фазный или 4-stage pipeline)
   │
   ├── MMU (fetch/data)
   ├── bus / service arbiter
   │      ├── memory controller ──► SRAM 32K×48
   │      ├── boot ROM / boot copy
   │      ├── IRQ controller / timer / UART / peripheral bridge
   │      └── xc wrapper ──► math / print / media
   └── supervisor / debug / native dispatch
```

- **Golden core** — явный четырёхфазный автомат
  `RPK → PVR → SPOP → IZOP → RETIRE`; он остаётся эталоном для сверки.
- **Pipeline core** — `IF → ID → EX → MEM/WB` с fetch FIFO, forwarding,
  store buffer и точным commit.
- **Официальный SoC top** — `besm6_soc_complete_top`. Остальные SoC top-ы —
  validation/legacy slices, их границы описаны в
  [`docs/soc.md`](docs/soc.md).

### Структура репозитория

| Каталог | Что внутри |
|---|---|
| `sv/rtl/` | RTL: CPU, SoC, MMU, память, сервисы, boot, периферия |
| `sv/tb/` | тестбенчи, RAM, media-memory sim, фикстуры |
| `tests/` | unit/directed/lockstep/formal-обвязка |
| `tools/` | Icarus-обвязка, C#-мост, regression-runner, компараторы |
| `examples/` | Dhrystone, Fortran, Pascal, Algol, BESM-shell, FOREX |
| `tapes/` | образы MONSYS и библиотек |
| `docs/` | архитектура, память, верификация, план, статья |
| `synth/` | generic synthesis, formal, readiness |
| `microcode/` | экспериментальный microcode-каркас (пилот закрыт NO-GO) |
| `verilator/` | быстрый C++-harness для `besm6_core_pipe` + Icarus-эталон |
| `hybrid/` | C++ media-модель и DPI-шим для hybrid Verilator |

## Проверки и результаты

### Hosted-прогоны

13/13 `.dub` проходят с exact state/memory/output. Отдельно проверены BEMSH
и MONSYS `*assem`; подробная таблица — в
[`docs/regression.md`](docs/regression.md).

### Конвейер

- 80/80 канонических кодов декодера в lockstep;
- 30 pipeline-тестов (включая retimed-FPU unit);
- **13/13** pipeline `.dub` PASS exact; агрегатный CPI 2,776 (2,504–3,172);
  10 примеров — до retimed FPU, 3 Dhrystone — после. Доказательство — union
  трёх прогонов (main 6, small 5 с дубликатом `bemsh`, remaining Dhrystone 3),
  не один `summary.json`;
- `assem` — CPI 2,916; `b/hello` — CPI 3,025;
- таблица и run roots — [`docs/regression.md`](docs/regression.md);
  история stale-prefetch — [`docs/pipeline.md`](docs/pipeline.md).

Важно: конвейер улучшает архитектурный CPI, но **не ускоряет event-driven
симуляцию Icarus**. На раннем `assem` (до M4b2c) wall-clock вырос с 276 до
652 секунд; после retimed FPU не перемерялся.

### Verilator

Для ускорения RTL-регрессии есть отдельный harness для `besm6_core_pipe`:
C++-модель, память 32K×48, bounded-программы и независимый Icarus-эталон.

Измерено на одной и той же программе (50 000 retire / 100 000 тактов):

```text
Icarus     18,1 с   ~5 500 тактов/с
Verilator   0,38 с  ~264 000 тактов/с
ускорение  ~47,8×
```

Это **bounded core workload**, а не полная машина и не 13 `.dub`. Icarus
остаётся для directed/X/debug, full-machine `.dub` и финального signoff;
Verilator — для быстрых итераций CPU/FPU и CPI.

**Промежуточная стратегия:** core-harness собирается с `OPT_*=-O1`
(build ~15 с, A/B в [`verilator/README.md`](verilator/README.md)); полные
`.dub` идут на Icarus.

Full-RTL hierarchical Verilator **работает** и даёт exact на `smoke`, `hello`
и `assem` (1302/1302 output, 32768/32768 memory), но на O0 сборка занимает
~7,5 мин при пике ~14,2 ГБ, а `assem` идёт **333 с против 243 с у Icarus**.
Это путь для эквивалентностной проверки, не для ускорения регрессии:
[`docs/verilator.md`](docs/verilator.md).

**Hybrid Verilator:** CPU/шина/MMU/print/math — RTL, `besm6_media` заменена
C++-моделью через DPI. Быстрый вариант **D (pipeline core + O2)**: на `assem`
— exact state/32768 memory/output SHA, **24,4 с против 220,3 с у Icarus
(~9,0×)**; все **13/13** hosted `.dub` прошли exact через `--hybrid-exe`,
суммарно **1284,5 с против 11 717,2 с (~9,1×)**. Сборка ~54–73 с при пике
~2,0–2,1 ГБ, exe 3,97 МБ. Это **не** full-RTL media signoff и **не**
cycle-accurate: media RTL остаётся референсом на Icarus, а hybrid — быстрый
pre-screen. Детали —
[`docs/hybrid-media-dpi.md`](docs/hybrid-media-dpi.md).

### Formal

36 задач: 26 PASS, 2 UNKNOWN (SMT induction), 8 expected FAIL
(negative controls). Очередь памяти доказана unbounded композиционным PDR;
прямой монолитный PDR остаётся UNKNOWN и задокументирован. Это
safety-доказательства, не coverage closure. Детали — [`synth/formal/README.md`](synth/formal/README.md).

### Lint и synthesis

Verilator — **0 warnings**. Yosys+Slang проходит CPU-only и full-top
structural `check`; full-top даёт **1 warning** (async load `p_attach.i` в
`besm6_media.sv:1121`), 0 problems; CPU-only — 0 warnings / 0 problems;
получен generic netlist. Mapped synthesis и STA
заблокированы отсутствием Liberty, OpenSTA, SDC и mapped netlist. Детали —
[`synth/complete/README.md`](synth/complete/README.md).

## Документация

- Архитектура и карта памяти — [`docs/soc.md`](docs/soc.md);
- блоки SoC — [`docs/soc.md`](docs/soc.md);
- границы RTL/моделей — [`docs/rtl-status.md`](docs/rtl-status.md);
- соглашение об именовании (C-active (историческое ApplyC) → `c_active`) — [`docs/extracode.md`](docs/extracode.md);
- план и критерии приёмки — [`docs/roadmap.md`](docs/roadmap.md);
- статус примеров — [`docs/regression.md`](docs/regression.md);
- план конвейера — [`docs/pipeline.md`](docs/pipeline.md);
- микроархитектура CPU/SoC — [`docs/microarchitecture.md`](docs/microarchitecture.md);
- подкачка/выкачка и page-fault — [`docs/paging-swap.md`](docs/paging-swap.md);
- FPGA-профили A200T/Zynq/Tang — [`docs/fpga-profiles.md`](docs/fpga-profiles.md);
- архитектурные схемы (общая и по платам) — [`docs/architecture-diagrams.md`](docs/architecture-diagrams.md);
- система команд (ISA reference) — [`docs/isa.md`](docs/isa.md);
- formal — [`synth/formal/README.md`](synth/formal/README.md);
- synthesis readiness — [`docs/rtl-status.md`](docs/rtl-status.md);
- native boot blocker — [`docs/monsys.md`](docs/monsys.md);
- microcode-пилот — [`microcode/phase1-report.md`](microcode/phase1-report.md);
- Verilator-harness — [`verilator/README.md`](verilator/README.md);
- full-machine Verilator: hierarchical path и его цена — [`docs/verilator.md`](docs/verilator.md);
- hybrid Verilator с C++ media: [`docs/hybrid-media-dpi.md`](docs/hybrid-media-dpi.md);
- препринт — [`docs/paper-besm6-chip.md`](docs/paper-besm6-chip.md).

## Статус

```text
verified=false
hardwareOsBootProven=false
timingStatus=unknown
```

Функциональная RTL-часть, hosted-сверка, pipeline-прогон 13/13, hybrid-прогон
13/13 и полная регрессия (**348 ran / 346 OK / 2 opt-in skips**) закрыты.
Дальше — только при наличии внешних входов — mapped synthesis/STA. FPGA/board
и native OS boot остаются вне scope.

## Лицензия

Проект распространяется по лицензии [MIT](LICENSE).
