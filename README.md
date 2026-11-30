# БЭСМ-6: RTL и Dhrystone

Рукописный SystemVerilog RTL БЭСМ-6 и минимальный стенд для загрузки MONSYS,
исполнения Dhrystone и сверки с C#-эталоном `C:\projects\besm6.net`.

## Состав

- `sv/rtl/` — RTL: CPU, память, экстракоды, math/print/media, верхний уровень;
- `sv/tb/` — тестбенчи, RAM, фикстуры и проверки;
- `tests/` — два RTL-набора: `test_besm6_rtl.py` и `test_besm6_xc_wrapper.py`;
- `chip_specs/` — JSON-спецификации советских микросхем;
- `chips/specs/`, `chips/MICROCIRCUITS-AND-PRIMITIVES.md` — описания серий;
- `tools/` — минимальные утилиты: Icarus, экспорт фикстур, retire-компаратор,
  C#-мост, проверка лент;
- `tapes/` — исходные образы MONSYS и библиотек;
- `examples/` — Dhrystone и небольшие программы на Fortran, Pascal, Algol,
  ассемблере, BESM-shell и FOREX для проверки RTL.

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

## Статус

- RTL компилируется и проходит Icarus-симуляцию.
- Срезы Dhrystone 500 000 и 1 000 000 инструкций сверены с C# по
  K/H/A/Y/R/C/ApplyC/M0..M15 и памяти без расхождений.
- `NUMBER=1` доходит до STOP: **7 001 021 retired**, **28 535 783 такта**,
  `K=0o430`, `A=0`, `C=0o1742`; в GOST-потоке присутствует
  `ALL 18 CONTROL VALUES MATCH THE DHRYSTONE 2.1 SPEC`.
- Финальная память отличается от C# только физическим словом 0, которое
  пишет DMA/media; CPU-операнд по адресу 0 остаётся нулевым.
- `*67` использует диагностический `+DEBUGCONT`; полноценные fetch/memory
  watchpoints ещё не реализованы, поэтому это функциональный, а не
  полностью независимый native boot.
- Нет синтеза, паспортных таймингов, pinout и электрической квалификации.
- `verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.
