# БЭСМ-6: RTL и Dhrystone

Рукописный SystemVerilog RTL БЭСМ-6 и **hosted/diagnostic**-стенд для загрузки
фикстуры MONSYS из C#-эталона `C:\projects\besm6.net`, исполнения Dhrystone и
сверки трасс. Это не нативная загрузка ОС и не аппаратная готовность.

## Официальный SoC top

Официальный (единственный) top-level — **`besm6_soc_complete_top`**. Только он
является official integration target. Все остальные SoC top-ы
(`besm6_soc_top`, `besm6_soc_full_top`, `besm6_soc_boot_top`,
`besm6_soc_mmu_top`, `besm6_soc_periph_top`, `besm6_soc_dram_top`) —
validation/legacy slices; их назначение и границы перечислены в
[`docs/official-top.md`](docs/official-top.md).

## Состав

- `sv/rtl/` — RTL: CPU/core, шина и контроллер памяти, MMU,
  IRQ/supervisor, boot ROM/copy, DRAM controller, UART/timer, peripheral
  bridge, extracode boundary, hosted math/print/media wrapper и официальный
  `besm6_soc_complete_top`;
- `sv/tb/` — тестбенчи, RAM, media-memory sim, фикстуры и проверки;
- `tests/` — RTL-наборы: базовые `test_besm6_rtl.py`,
  `test_besm6_xc_wrapper.py` и directed-тесты SoC-блоков;
- `chip_specs/` — JSON-спецификации советских микросхем;
- `chips/specs/`, `chips/MICROCIRCUITS-AND-PRIMITIVES.md` — описания серий;
- `tools/` — минимальные утилиты: Icarus, экспорт фикстур, retire-компаратор,
  C#-мост, проверка лент;
- `tapes/` — исходные образы MONSYS и библиотек;
- `examples/` — Dhrystone и небольшие программы на Fortran, Pascal, Algol,
  ассемблере, BESM-shell и FOREX для проверки RTL.

Карта памяти/IRQ/DMA — [`docs/memory-map.md`](docs/memory-map.md); разделение
synthesizable RTL, hosted-моделей и simulation-only —
[`docs/model-vs-hardware.md`](docs/model-vs-hardware.md); инвентарь блоков —
[`docs/soc-blocks.md`](docs/soc-blocks.md); план до 100% RTL и критерии
приёмки — [`docs/rtl-100-plan.md`](docs/rtl-100-plan.md).

## Быстрый запуск

Нужны Python 3, Icarus Verilog 12, .NET 8 и соседний C#-эталон.

```powershell
$env:IVERILOG_BIN = "$env:TEMP\iverilog-portable\app\bin"

python -X utf8 -m unittest tests.test_besm6_rtl -v
python -X utf8 tools/rtl_sim.py --top besm6_machine `
  --mem sv/tb/fixtures/hello.mem --expect 1
python -X utf8 tools/rtl_sim.py --top besm6_machine `
  --mem sv/tb/fixtures/smoke.mem --expect 2
```

Полный набор на закоммиченном baseline — `python -X utf8 -m unittest discover
-s tests -v` (**133 tests OK, 2 skipped** на `75864fb`). Для состояния,
описываемого ниже: **225 tests OK, 2 skipped**.

## Сверка с C#

C#-мост экспортирует загрузочную фикстуру и типизированную retire-трассу:

```powershell
dotnet build tools/CSharpBridge -c Release

$env:BESM6_TYPED_TRACE = "$PWD\reports\csharp-typed.jsonl"
dotnet tools/CSharpBridge/bin/Release/net8.0/CSharpBridge.dll `
  C:\projects\besm6.net examples\dhrystone-baseline-ftn.dub `
  reports\csharp-fixture 20000
```

RTL-трасса включается `+TRACE=1`; сравнение выполняет:

```powershell
python -X utf8 tools/rtl_retire_compare.py `
  --rtl reports\rtl-trace.txt `
  --csharp reports\csharp-typed.jsonl `
  --memory-rtl reports\rtl-memory.hex `
  --memory-csharp reports\csharp-fixture\reference-memory.bin
```

Сверка холодного MONSYS без загруженного задания на барабане (новый каталог
артефактов обязателен; нужен собранный `CSharpBridge`):

```powershell
python -X utf8 tools/monsys_retire_compare.py `
  --output "$env:TEMP\opencode\monsys-compare" --count 20000

# Более длинный прогон разрешает совпадающий STOP до лимита:
python -X utf8 tools/monsys_retire_compare.py `
  --output "$env:TEMP\opencode\monsys-stop" `
  --count 100000 --max-cycles 1500000 --allow-stop

# Cold boot с реальным job на drum 1 (*assem):
python -X utf8 tools/monsys_retire_compare.py `
  --output "$env:TEMP\opencode\monsys-assem" `
  --job examples/assem.dub --count 900000 --max-cycles 8000000 --allow-stop
```

Это сравнение границ исполнения и памяти с hosted C#-эталоном, не доказательство
загрузки всей ОС.

## Статус (база aa04645, проверка 01.12.2026)

Это функциональная RTL-симуляция и hosted/diagnostic-проверки. Не показаны:
native MONSYS boot, аппаратный cold boot, полный MONSYS OS boot через
`besm6_soc_complete_top`, синтез и timing closure, площадь/fmax/pinout/BOM,
готовность кристалла или платы.

- RTL компилируется и проходит Icarus-симуляцию. Проверенный набор
  полный `unittest discover`: **225 tests OK, 2 skipped** (пропуски —
  отсутствующие C#-фикстуры/reference trace).
- Directed-проверки блоков: bus **119 checks**, DRAM **60**, boot ROM **271**,
  peripherals **24**, peripheral bridge **78**, MMU **40**,
  IRQ/supervisor **18**. Инвентарь — в [`docs/soc-blocks.md`](docs/soc-blocks.md).
- `besm6_soc_complete_top` — официальный интеграционный top: CPU + MMU
  fetch/data + bus/MC + boot ROM/copy + hosted wrapper/media + IRQ/supervisor +
  bridge/UART/timer. Directed TB проверяет cold boot 21 словом, hello
  `2D 42 FE`, MMU remap и timer IRQ `ack=1 vector=0x141` (10 тестов). Это
  функциональный directed-прогон, не полный MONSYS OS boot.
- Guest MMIO и внешний DMA ABI — **provisional**; directed-тесты проходят;
  source of truth — `sv/rtl/besm6_soc_complete_top.sv`,
  `sv/rtl/besm6_service_arbiter.sv`, `sv/rtl/besm6_guest_mmio.sv`,
  `sv/rtl/besm6_xc_wrapper.sv` (`*77`).
- MONSYS: из нулевой SRAM копируются 21 слово и выполняется loader с образом
  `tapes/monsys.9`; XTS на `K=0o53425/H=1` завершается. При пустом барабане
  **76 174 retire-границы до STOP** сверены с C# по K/H/A/Y/R/C/ApplyC/M0..M15
  и полуслову инструкции; память совпадает во всех 32K словах. После исправления
  E64 декодированный вывод тоже совпадает с C# посимвольно (202 символа, включая
  сообщение об отсутствующем `*NAME`). Это ограниченный hosted-сценарий, не доказательство
  полной загрузки ОС или исполнения задания на official SoC.
- MONSYS cold boot с реальным job `examples/assem.dub` (drum 1 + MONSYS disk)
  прошёл полностью: **880 206 retire-границ**, `MEMORY_OK words=32768`,
  `OUTPUT_OK chars=1302`, включая `HELLO, WORLD!`. Это hosted job path; native
  dispatch/IRQ/guest handlers ещё не проверены.
- BEMSH с реальным динамическим E57-томом `tapes/bemsh.739` дошёл до STOP:
  1 043 000 retired, K/H/A/Y/R/C и M0..M15 совпали с C#, **0 отличий** в
  32768 словах памяти и **2138/2138** символов вывода совпали. Это hosted
  fixture, не native MONSYS OS boot. Каталог E57 содержит три тома; отсутствие
  тома или write на read-only — явный trap.
- Checkers bus/MMU/IRQ/boot проходят directed-сценарии и отрицательные
  контроли (`tests/test_besm6_assertions.py`); это не полное coverage.
- Verilator lint для текущего рабочего дерева завершается с 204 предупреждениями;
  приоритетный backlog —
  [`docs/rtl-quality-backlog.md`](docs/rtl-quality-backlog.md);
  Yosys останавливается на `import` в `besm6_decoder.sv:59`. STA заблокирован:
  отсутствуют OpenSTA, библиотека ячеек и отображённый netlist. Подробности —
  [`synth/complete/README.md`](synth/complete/README.md).
- Yosys со Slang проходит CPU-only hierarchy/opt/check; full-top
  `check -assert` завершился с кодом 0, без ошибок и предупреждений frontend.
  Это word-level netlist, не технологически отображённый синтез.
- Срезы Dhrystone 500 000 и 1 000 000 инструкций сверены с C# по
  K/H/A/Y/R/C/ApplyC/M0..M15 и памяти без расхождений.
- **Полный Dhrystone STOP ранее подтверждён без `+DEBUGCONT`**: `NUMBER=1`,
  **7 001 021 retired**, **28 631 843 такта**, `K=0o430`, `H=0`, `A=0`,
  `R=06`, `C=0o1742`, строка
  `ALL 18 CONTROL VALUES MATCH THE DHRYSTONE 2.1 SPEC`, финальная память
  совпадает с C# (32768 слов, **0 отличий**). Это hosted/diagnostic fixture
  boot, не native MONSYS boot. После изменения ядра в текущем рабочем дереве
  этот длительный прогон и полная сверка памяти повторно не выполнялись.
- `NUMBER=10` в `+PRINT_DEFERRED=1` подтверждён на текущем RTL: STOP,
  7 018 051 retired, 28 843 429 тактов, K/H/A/Y/R/C/ApplyC и M0..M15 совпали,
  0/32768 отличий памяти, весь декодированный вывод совпал посимвольно
  (40 636/40 636 символов). Это hosted/diagnostic fixture, не hardware boot.
  Состояние всех `.dub` и известные blockers — в
  [`docs/example-regression.md`](docs/example-regression.md).
- Настоящие `*67`/E67 watchpoints **реализованы** в `besm6_core` и
  `besm6_xc_wrapper` и **покрыты unit-тестами**; чистый прогон подтверждает
  реальный redirect на `K=0o11530`, без тестового `+DEBUGCONT`.
- Остаток работ и допущения — в [`docs/effort-forecast.md`](docs/effort-forecast.md).
  Прежние проценты не являются измерением и не перенесены на текущий scope.
  Native boot, timing и hardware readiness не заявлены.
- `verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.

## Что не доказано

Не доказаны: native MONSYS boot и полный аппаратный cold boot; полный MONSYS
OS boot через complete top; синтез, STA/timing closure, fmax, площадь, pinout,
BOM; electrical qualification и chip/board readiness. Native RTL dispatch/ABI
реализованы, но full native MONSYS blocked в C# reference media/bootstrap path
([`docs/native-monsys-blocker.md`](docs/native-monsys-blocker.md)). Флаги
остаются `verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.

## Следующие gate-и

1. Проверить и согласовать provisional guest MMIO/external DMA ABI.
2. Продлить эталонную сверку MONSYS и установить следующий blocker либо
   доказать полный OS boot.
3. Повторно прогнать все `.dub`-примеры на текущем RTL.
4. Устранить блокеры синтеза, разобраться с lint-предупреждениями и выполнить
   STA с реальной библиотекой; только после этого обсуждать fmax/площадь.
