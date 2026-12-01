# sv/tb — RTL simulation harnesses

Два стенда:

- `besm6_tb` — CPU + 32K×48 RAM, без внешних сервисов;
- `besm6_machine_tb` — CPU + `besm6_xc_wrapper` + math/print/media + RAM,
  записывает GOST-поток `*64/*71`.

Оба — функциональная RTL-симуляция; синтез, DRAM RAS/CAS/refresh, тайминги,
гостевой OS handler и загрузка ОС не доказаны.

## Запуск

Нужен `iverilog`/`vvp` (Icarus Verilog, `-g2012`). Если он не в `PATH`:

```powershell
$env:IVERILOG_BIN = "C:\iverilog\bin"

# CPU smoke
python -X utf8 tools/rtl_sim.py --mem sv/tb/fixtures/smoke.mem

# Machine hello: *64 -> GOST 2D 42 FE
python -X utf8 tools/rtl_sim.py --top besm6_machine `
  --mem sv/tb/fixtures/hello.mem --expect 1

# Machine load/store smoke
python -X utf8 tools/rtl_sim.py --top besm6_machine `
  --mem sv/tb/fixtures/smoke.mem --expect 2
```

Ожидаемые результаты:

```text
RTL_HALT cycles=13 retired=3 K=1001 H=1 A=123456789abc
RTL_MEM1=123456789abc

MACHINE_CHARS n=3 2d 42 fe
MACHINE_HALT cycles=42 retired=2 K=1001 H=1 A=000000000000
MACHINE_TB PASS expect=1
```

## Fixtures

- `fixtures/hello.mem`, `fixtures/smoke.mem` — короткие программы;
- `tools/export_rtl_fixture.py` — C# fixture → `memory.hex`, disk/drum hex;
- media-образы генерируются из C#-фикстуры, а не хранятся в git.

Dhrystone: `+BOOTK=1032`, `+DISK=<disk-24.hex>`, `+DRUM1=<drum-1.hex>`.
Для C#-подобного жизненного цикла E64 добавьте `+PRINT_DEFERRED=1`: буфер
сохраняется между вызовами, на STOP тестбенч ожидает его сброс. По умолчанию
сохраняется прежнее завершение печати после каждого вызова.
Полный STOP проверяется отдельным прогоном; короткие срезы сверяются с C#
через `tools/rtl_retire_compare.py`.

## Ограничения

- `besm6_media` — упрощённая dense-модель, не исторический контроллер.
- media device-port внутри machine/wrapper пока 15-битный; полный диск
  загружается через `+DISK`.
- CPU ISA расширен stack/floating/shift/rte/yta; Dhrystone пока timeout, не STOP.
- Нет сравнения RTL с C# на произвольной трассе и нет `verified`.

Подробности: [`docs/systemverilog-export.md`](../../docs/systemverilog-export.md).
