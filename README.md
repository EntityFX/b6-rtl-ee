# БЭСМ-6: RTL и Dhrystone

Рукописный SystemVerilog RTL БЭСМ-6 и минимальный **hosted/diagnostic**-стенд
для загрузки фикстуры MONSYS из C#-эталона `C:\projects\besm6.net`, исполнения
Dhrystone и сверки трасс. Это не нативная загрузка ОС и не аппаратная готовность.

## Состав

- `sv/rtl/` — RTL: CPU, шина и контроллер памяти, MMU, IRQ/supervisor, DRAM,
  UART/timer, boot ROM, peripheral bridge, экстракоды, math/print/media,
  CPU top и первый SoC-топ с ROM-overlay;
- `sv/tb/` — тестбенчи, RAM, фикстуры и проверки;
- `tests/` — RTL-наборы: базовые `test_besm6_rtl.py`, `test_besm6_xc_wrapper.py`
  и directed-тесты новых SoC-блоков;
- `chip_specs/` — JSON-спецификации советских микросхем;
- `chips/specs/`, `chips/MICROCIRCUITS-AND-PRIMITIVES.md` — описания серий;
- `tools/` — минимальные утилиты: Icarus, экспорт фикстур, retire-компаратор,
  C#-мост, проверка лент;
- `tapes/` — исходные образы MONSYS и библиотек;
- `examples/` — Dhrystone и небольшие программы на Fortran, Pascal, Algol,
  ассемблере, BESM-shell и FOREX для проверки RTL.

Актуальный инвентарь блоков, статус интеграции и gate-план:
[`docs/soc-blocks.md`](docs/soc-blocks.md).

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

Полный набор на HEAD — `python -X utf8 -m unittest discover -s tests -v`.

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

## Статус (HEAD 0fbdab3, 30.11.2026)

Это функциональная RTL-симуляция и hosted/diagnostic-проверки. Не показаны:
native MONSYS boot, аппаратный cold boot, полный интегрированный SoC-прогон,
синтез и timing closure, площадь/fmax/pinout/BOM, готовность кристалла или
платы.

- RTL компилируется и проходит Icarus-симуляцию. Исторический базовый набор до
  новых SoC-блоков: **65 tests OK, 2 skipped**; на HEAD `0fbdab3` полный
  `unittest discover`: **80 tests OK, 2 skipped** (пропуски — отсутствующие
  C#-фикстуры/reference trace). В baseline не входит незавершённый directed
  тест native IRQ entry/return — он ещё не считается проходящим.
- Directed-проверки новых блоков: bus **119 checks**, DRAM **60**, boot ROM
  **271**, peripherals **24**, peripheral bridge **78**, MMU **40**,
  IRQ/supervisor **18**. Инвентарь и статус каждого блока — в
  [`docs/soc-blocks.md`](docs/soc-blocks.md).
- Первый SoC-топ `besm6_soc_top` собран только как срез
  `besm6_cpu_top → besm6_bus → besm6_mem_controller → SRAM` с read-overlay
  boot ROM; короткие фикстуры smoke/hello/zero проходят через эту шину.
  MMU, IRQ-controller, DRAM, UART/timer, peripheral bridge и hosted-тайлы в
  топ не включены, полного MONSYS-прогона через него нет.
- Срезы Dhrystone 500 000 и 1 000 000 инструкций сверены с C# по
  K/H/A/Y/R/C/ApplyC/M0..M15 и памяти без расхождений.
- **Последний проверенный полный Dhrystone STOP — исторический
  hosted/diagnostic-прогон**: `NUMBER=1`, **7 001 021 retired**,
  **28 535 783 такта**, `K=0o430`, `A=0`, `C=0o1742`, строка
  `ALL 18 CONTROL VALUES MATCH THE DHRYSTONE 2.1 SPEC`, финальная память
  совпадает с C# (32768 слов, 0 отличий). Этот прогон использовал
  **`+DEBUGCONT`** — plusarg тестбенча `besm6_machine_tb.sv`, не логику RTL
  и не обычный/native boot.
- Настоящие `*67`/E67 watchpoints **реализованы** в `besm6_core` и
  `besm6_xc_wrapper` и **покрыты unit-тестами** (fetch-hit, store-hit с
  redirect, сохранение C/ApplyC). Полный 7M-прогон **без `+DEBUGCONT`** ещё не
  завершён (pending/in progress), поэтому исторический STOP не доказывает
  корректный native boot path.
- Инженерная оценка готовности: функциональный RTL **~74%**, SoC-интеграция
  **~40%** (есть первый срез, нет полной сборки), синтез/FPGA **~12%**,
  кристалл/плата **~7%**, итог **~46%**. Блокеры: native IRQ-путь ещё не
  закрыт тестом; media external memory не завершена; нет полного Dhrystone без
  диагностики; в SoC не интегрированы MMU/IRQ/DRAM/периферия; синтез/STA/FPGA
  не выполнялись. Поэтому native boot, timing и hardware readiness не заявлены.
- `verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.

## Следующие gate-и

1. Завершить directed-тест native IRQ entry/return в CPU top (сейчас
   in progress; в baseline 80 тестов он не входит).
2. Перевести media-образы на внешнюю память вместо внутренних word-массивов
   `besm6_media`.
3. Повторить полный Dhrystone (7M) **без `+DEBUGCONT`** на реальных watchpoints
   и сверить с C#.
4. Интегрировать в `besm6_soc_top` периферию, IRQ-controller и MMU, затем
   прогнать короткие фикстуры через эти пути.
5. Выполнить первый реальный synthesis run CPU (`synth/cpu`), а затем
   проверять native-векторы MONSYS.
