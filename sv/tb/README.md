# sv/tb — RTL simulation smoke harness

Минимальный стенд для `besm6_core`: CPU + 32K×48 RAM + загрузка K/H.
Он **не** моделирует drum/disk/принтер, DRAM RAS/CAS/refresh, гостевые
экстракоды и ОС.

## Запуск

Нужен `iverilog`/`vvp` (Icarus Verilog, `-g2012`). Если он не в `PATH`:

```powershell
$env:IVERILOG_BIN = "C:\iverilog\bin"
python -X utf8 tools/rtl_sim.py --mem sv/tb/fixtures/smoke.mem
python -X utf8 tools/rtl_sim.py --mem sv/tb/fixtures/hello.mem
```

Ожидаемый smoke-результат:

```text
RTL_HALT cycles=13 retired=3 K=1001 H=1 A=123456789abc ...
RTL_MEM1=123456789abc
```

`hello.mem` — 5 слов `dubs/hello.dub` по адресу `0o1000`; RTL доходит до
`stop`, но `*64` остаётся границей extracode и не печатает `HI`. Это
исполнение CPU-тракта, а не полная загрузка `.dub`/ОС.

## Ограничения

- `besm6_memory_if` — один `req/ready`, без DRAM-таймингов.
- `extracode_req_o` — только запрос; гостевой обработчик не реализован.
- 25 опкодов явно трапают (stack-формы, floating, exponent/shift, rte/yta).
- Нет сравнения RTL с C# на произвольной трассе и нет `verified`.

Подробности: [`docs/systemverilog-export.md`](../../docs/systemverilog-export.md).
