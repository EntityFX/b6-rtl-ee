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
- **Полный Dhrystone STOP подтверждён без `+DEBUGCONT`**: `NUMBER=1`,
  **7 001 021 retired**, **28 536 611 тактов**, `K=0o430`, `H=0`, `A=0`,
  `R=06`, `C=0o1742`, строка
  `ALL 18 CONTROL VALUES MATCH THE DHRYSTONE 2.1 SPEC`, финальная память
  совпадает с C# (32768 слов, **0 отличий**). Это hosted/diagnostic fixture
  boot, не native MONSYS boot.
- Настоящие `*67`/E67 watchpoints **реализованы** в `besm6_core` и
  `besm6_xc_wrapper` и **покрыты unit-тестами**; чистый прогон подтверждает
  реальный redirect на `K=0o11530`, без тестового `+DEBUGCONT`.
- Инженерная оценка готовности: функциональный RTL **~85%**, SoC-интеграция
  **~55%**, синтез/FPGA **~15%**, кристалл/плата **~7%**, итог **~60%**.
  Блокеры: native cold boot ещё не замкнут, full-top с hosted-сервисами и
  MMU/периферия в пути, нет чистого `NUMBER=10`/всех `.dub`, синтез/STA/FPGA
  не выполнялись. Поэтому native boot, timing и hardware readiness не заявлены.
- `verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.

## Следующие gate-и

1. Замкнуть native cold boot: boot ROM copy → RAM → CPU start без hosted
   fallback.
2. Собрать full-top с hosted-сервисами (`*64`, math, media) и прогнать
   hello/smoke через него.
3. Вставить MMU-трансляцию и protection в реальный fetch/data path.
4. Интегрировать UART/timer/peripheral bridge и IRQ-источники в SoC.
5. Прогнать чистый `NUMBER=10`, все `.dub`-примеры и затем первый реальный
   synthesis/lint run.
