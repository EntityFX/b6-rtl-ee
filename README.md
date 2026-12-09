# БЭСМ-6: RTL-реализация и стенд сверки

Рукописный SystemVerilog RTL советской ЭВМ БЭСМ-6 и дифференциальный стенд,
который сравнивает его с независимым C#-эталоном. Проект отвечает на
практический вопрос: можно ли воспроизвести архитектуру БЭСМ-6 в современном
RTL и доказать совпадение состояния, памяти и вывода на реальных программах.

Это **функциональная RTL-симуляция и hosted/diagnostic-стенд**. Это не нативная
загрузка ОС, не подписанный кремний и не готовая плата: FPGA-профили
поставляются как RTL-исходники без fit/bitstream **полного дизайна**; timing
измерен для ECP5-85F, плюс pipeline-core OOC fit на GW5AST-138C (не golden
board top); Sky130 — только площадь.

## Архитектура

![Общая схема SoC](docs/diagrams/01-general-soc.png)

Общая схема SoC. Подробнее — [`docs/architecture.md`](docs/architecture.md);
исходники схем — [`docs/diagrams/`](docs/diagrams/README.md).

## Статус

<!-- docs-status:begin: generated from docs/status.json by tools/docs_status.py; do not edit by hand -->
| Направление | Статус |
|---|---|
| Hosted `.dub` (golden) | **13/13 PASS exact** |
| Pipeline `.dub` | **13/13 PASS exact** (pre-FPU-split); **13/13** на 21,65 МГц; **13/13** на `fpu-div-pack` |
| Paged MMU | 147 проверок + directed FPGA smoke |
| FPGA-профили | A200T / Zynq-7020 / Tang 138K / Tang 60K (RTL) |
| OOC fit pipeline-ядра (OSS) | **20,31 МГц**, 24 967 LUT4, 4 484 FF на GW5AST-138C (`besm6_core_pipe_ooc`, экспериментальный CST; **не** golden Tang top) |
| Timing ECP5-85F | **7,65** baseline; **18,37** 2-stage FPU; **21,65** index-order FIFO; **22,77 МГц** grouped slow FPU¹ |
| Площадь Sky130 HD | **0,507 мм²**, 88 609 cells (без timing) |
| 33 / 77 МГц | **цели**, не достигнуты |
| Native OS boot | **в процессе (Dubna L1): диспетчеризация консоли достигнута, !!! ещё нет** |
<!-- docs-status:end -->

¹ ветки `fpu-pipeline` (`3e2cd4c`) и `fpu-div-pack` (`378e4fd`), block-level OOC harness; `fpu-div-pack` — seeds 1–3 (**22,77 / 20,71 / 22,03 МГц**, медиана 22,03); не Xilinx/Tang и не ASIC.
На обеих подтверждены 13/13 hosted `.dub` (и 13/13 — на pre-FPU-split baseline). Полная матрица
«доказано / измерено / не заявляется» — [`docs/verification.md`](docs/verification.md).

## Что реализовано

- **CPU:** 50 архитектурных команд; декодер перечисляет 80 кодовых значений
  (64 коротких + 16 длинных), включая резерв и экстракоды. Golden core —
  явный четырёхфазный автомат; pipeline core — 4 стадии IF/ID/EX/WB с fetch
  FIFO, forwarding и точным commit.
- **SoC:** MMU fetch/data, bus и service arbiter, memory controller, boot
  ROM/copy, IRQ, supervisor, debug/watchpoints, UART/timer, peripheral bridge.
- **FPU и экстракоды:** E50–E56; E57/E64/E70/E71; math/print/media.
- **Paged MMU:** страницы 1024 слова, PTE `present/modified/referenced`,
  `r/w/x`, supervisor, `ppn`; page-fault с cause/address; RP/RZ import.
- **FPGA-профили:** A200T, Zynq-7020, Tang 138K (32/64/128K), Tang 60K
  (**32K only**); SD media, paged MMU (opt-in), общий параметризуемый слой.
  Барабаны по умолчанию на SD (`DRUM_ON_SD=1`), диски/ленты — SD; DDR3/BSRAM
  — опции. На 60K BSRAM-барабаны не влезают.
- **Верификация:** directed-тесты блоков, lockstep 80/80, seeded-random,
  formal safety, Verilator lint, generic synthesis, ECP5 post-route timing,
  Sky130 mapped area.

> **Про «80 опкодов».** Архитектурный набор БЭСМ-6 — **50 команд**. Число
> **64** — размер 6-битного поля кода операции короткого формата, **16** —
> размер 4-битного поля длинного формата. Декодер перечисляет все **80**
> кодовых значений (64 + 16), включая резерв и экстракоды; это не 80 разных
> исторических инструкций.

## Быстрый старт

Нужны Python 3, Icarus Verilog 12 и .NET 8 для C#-эталона.

```powershell
$env:IVERILOG_BIN = "$env:TEMP\iverilog-portable\app\bin"

python -X utf8 -m unittest tests.test_besm6_rtl -v
python -X utf8 tools/rtl_sim.py --top besm6_machine `
  --mem sv/tb/fixtures/hello.mem --expect 1
python -X utf8 tools/rtl_sim.py --top besm6_machine `
  --mem sv/tb/fixtures/smoke.mem --expect 2

# Полная сверка примеров с C#-эталоном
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

Быстрый CI (Python compile + unit subset + discovery):

```powershell
python -X utf8 tools/ci_run.py --mode fast `
  --out-dir "$env:TEMP\opencode\b6-ci"
```

## Структура репозитория

```text
CPU core (golden 4-фазный или 4-stage pipeline)
   │
   ├── MMU (fetch/data; legacy или paged)
   ├── bus / service arbiter
   │      ├── memory controller ──► SRAM/BRAM 32/64/128K × 48
   │      ├── boot ROM / boot copy
   │      ├── IRQ controller / timer / UART / peripheral bridge
   │      └── xc wrapper ──► math / print / media
   └── supervisor / debug / native dispatch
```

| Каталог | Что внутри |
|---|---|
| `sv/rtl/` | RTL по слоям `common/`, `cpu/`, `soc/`, `services/`, `storage/`, `video/`, `input/`, `platform/`; прямые слоистые пути, корневые фасады удалены |
| `sv/tb/` | тестбенчи, RAM, media-memory sim, фикстуры |
| `tests/` | unit/directed/lockstep/formal-обвязка |
| `tools/` | Icarus-обвязка, C#-мост, regression-runner, компараторы |
| `examples/` | Dhrystone, Fortran, Pascal, Algol, BESM-shell, FOREX; `examples/games/` — 2048, guess, wumpus, hamurabi, startrek, oregon, delmar, quinio, adventure1 |
| `tapes/` | образы MONSYS и библиотек + `manifest.json`; локальные `*.bin` — в `tapes/local/` |
| `docs/` | архитектура, статус, верификация, платы, статья |
| `synth/` | generic synthesis, formal, ECP5, Sky130, readiness |
| `fpga/` | A200T, Zynq-7020, Tang 138K, Tang 60K: top, filelist, constraints, README |
| `hardware/` | chip specs (КР1531/КР1554 и др.) и справочные заметки |
| `archive/microcode/` | экспериментальный microcode-каркас (пилот закрыт NO-GO) |
| `verilator/` | быстрый C++-harness для `besm6_core_pipe` |
| `hybrid/` | C++ media-модель и DPI-шим для hybrid Verilator |

## Доказательная база

### Функциональный гейт

13 из 13 `.dub` проходят exact: STOP, `K/H/A/Y/R/C`, все 32 768 слов памяти
и декодированный вывод совпадают с C#. Отдельно проверены BEMSH
(1 043 000 retired, 2138/2138 символов) и MONSYS `*assem`
(`MEMORY_OK words=32768`, `OUTPUT_OK chars=1302`). Таблица —
[`docs/verification.md`](docs/verification.md).

### Производительность

| Ядро | CPI (13 примеров) | MIPS при 21,65 МГц | MIPS при 33 МГц |
|---|---:|---:|---:|
| Golden | 4,190 | ~5,2 | ~7,9 |
| Pipeline (pre-FPU-split) | 2,776 | ~7,8 | ~11,9 |

`MIPS = f / CPI` — guest-time при immediate-ready памяти; внешняя SRAM/DDR
и wait states снизят реальный throughput. Для 21,65 МГц pipeline-колонка —
композитная оценка: частота измерена на ветке `fpu-pipeline` (`3e2cd4c`),
CPI 2,776 — на pre-FPU-split baseline; CPI новой ветки на всех 13 примерах
не измерен. FPU-pipelining добавляет +1 цикл на fast FPU-операцию; точная
дельта — в `docs/microarchitecture.md`.

### Схемы, paging и платы

- `docs/architecture.md` — SoC, процессор, paging, четыре платы.
- `docs/soc.md` — модель страниц 1024 слова, PTE, paging/swap и карта памяти.
- `docs/boards.md` — A200T/Zynq/Tang 138K/Tang 60K, 32/64/128K, non-claims.

### Timing и площадь

| Цель | Результат | Уровень |
|---|---|---|
| ECP5-85F, baseline FPU | 7,65 МГц post-route | measured |
| ECP5-85F, 2-stage FPU | 18,37 МГц post-route¹ | measured |
| ECP5-85F, index-order FIFO | **21,65 МГц** post-route¹ | measured |
| Sky130 HD, `besm6_core_pipe` | 0,507 мм², 88 609 cells | measured (area) |
| Artix-7 / Zynq PL / Tang | — | not claimed |

¹ block-level OOC harness, legacy ABC без ECP5 delay model; 25/33 МГц не
достигнуты, критический путь после index-order FIFO — EX hazard/flush/redirect.
На ветке 21,65 МГц — 13/13 hosted `.dub`. Детали —
`synth/ecp5/README.md`, `synth/sta/README.md`.

### Formal и lint

36 formal-задач: 26 PASS, 2 UNKNOWN (SMT induction), 8 expected FAIL
(negative controls); очередь памяти доказана unbounded композиционным PDR.
Verilator lint — **0 warnings**. Generic synthesis проходит structural
`check`; full-top даёт 1 warning (async load в `besm6_media.sv`), 0 problems.
Полный `unittest discover` на слитом main — **359 ran, OK, 6 skipped** (417 с).

## FPGA-профили

| Профиль | 32K | 64K | 128K | Paging | Media |
|---|---|---|---|---|---|
| A200T (XC7A200T) | B-SRAM | B-SRAM | B-SRAM | opt-in | SD SPI |
| Zynq-7020 | BRAM | BRAM | external SRAM | opt-in | PS/ARM |
| Tang 138K | B-SRAM | B-SRAM | external / DDR3 seam | opt-in | SD SPI / AE350 |
| Tang 60K (GW5AT-60B) | B-SRAM | — | — | opt-in | SD SPI |

По умолчанию везде — **32K direct/identity**. Paging включается опционально.
Нет Vivado/Gowin EDA, поэтому нет fit/utilization/board-fmax/bitstream
**полного дизайна**; OSS pipeline-core OOC fit на GW5AST-138C даёт 20,31 МГц,
`gowin_pack` — bitstream на tiny-дизайне. Барабаны по умолчанию на SD.

## Документация

- [`docs/README.md`](docs/README.md) — индекс по слоям архитектуры.
- [`docs/verification.md`](docs/verification.md) — доказательная база, §0
  и детальные evidence-разделы.
- [`docs/architecture.md`](docs/architecture.md) — слои, boot, профили, схемы.
- [`docs/soc.md`](docs/soc.md) — официальный SoC top, карта памяти, extracodes,
  paging/swap.
- [`docs/microarchitecture.md`](docs/microarchitecture.md) — стадии, FPU, CPI,
  память/шина/MMU и история конвейера.
- [`docs/isa.md`](docs/isa.md) — ISA reference (LoongArch-style).
- [`docs/boards.md`](docs/boards.md) — четыре платы, пины, MIN/FULL, bring-up.
- [`docs/verification.md`](docs/verification.md) — 13 `.dub`, BEMSH, Dhrystone,
  CDC, P&R, Verilator, RTL status.
- [`docs/performance.md`](docs/performance.md) — area/fmax, бюджеты, backlog,
  DSP, chip economics.
- [`docs/monsys.md`](docs/monsys.md) — native boot blocker.
- [`docs/verification.md`](docs/verification.md) — hybrid media (§5.2).
- [`docs/roadmap.md`](docs/roadmap.md) — 13 фаз, Definition of Done и backlog.
- [`docs/roadmap.md`](docs/roadmap.md) — ADR-лог, audit, cleanup и deferred
  dispatcher (§15–§17).
- [`docs/papers/paper-fpga-besm6.md`](docs/papers/paper-fpga-besm6.md) — «RTL-архитектура и FPGA-профили БЭСМ-6: верификация и измеренные результаты»: RTL, четыре профиля, paged MMU, SD, ECP5/Gowin/Sky130, CPI/IPS.
- [`docs/papers/paper-fpga-besm6-response.md`](docs/papers/paper-fpga-besm6-response.md) — ответ на рецензию (M1–M12, S1–S10).
- [`docs/papers/paper-besm6-chip.md`](docs/papers/paper-besm6-chip.md) — общий RTL/verification companion.
- [`docs/papers/paper-fpga-besm6-peer-review.md`](docs/papers/paper-fpga-besm6-peer-review.md) — peer review.

## Аналоги и место проекта

Ближайший аналог — [MESM-6](https://github.com/besm6/mesm6): совместимый с
БЭСМ-6 процессор на Verilog, пользовательский режим, компилятор Pascal,
демонстрации на Basys 3 и DE10-Lite. Эмуляторная линия —
[SIMH-эмулятор БЭСМ-6](https://github.com/besm6/simh) и C#-эталон
[`besm6.net`](https://github.com/EntityFX/besm6.net), который используется
здесь как oracle.

Отличие b6-rtl-ee — полная машина (supervisor, MMU, экстракоды, IRQ, debug) и
дифференциальная exact-сверка на 13 программах, а не только пользовательский
режим. При этом проект не заявляет аппаратную готовность.

## Ограничения

- Native MONSYS OS boot **не доказан** и вынесен из scope.
- Нет физического ленточного контроллера; media — модель/SD-backend.
- Реальная SD-карта, электрика и hot-plug не проверены.
- Нет fit/bitstream/board-fmax **полного дизайна** для A200T/Zynq/Tang 138K/Tang 60K; OSS pipeline-core OOC fit на GW5AST-138C — 20,31 МГц, `gowin_pack` — tiny bitstream; ASIC timing нет.
- Hybrid Verilator — pre-screen, не cycle-accurate и не media signoff.
- Generic cells и AIG — не LUT, не µm² и не fmax.

## Лицензия

Проект распространяется по лицензии [MIT](LICENSE).
