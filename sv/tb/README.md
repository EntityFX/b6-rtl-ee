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

Dhrystone/BEMSH: `+BOOTK=1032`, `+DISK=<disk-24.hex>`,
`+DRUM1=<absolute drum-1 hex>`, `+MAP_DRUM=17`, `+PRINT_DEFERRED=1`.
Для C#-подобного жизненного цикла E64 буфер сохраняется между вызовами, на
STOP тестбенч ожидает его сброс. По умолчанию сохраняется прежнее завершение
печати после каждого вызова. Полный STOP проверяется отдельным прогоном;
короткие срезы сверяются с C# через `tools/rtl_retire_compare.py`.

Динамические E57-тома задаются `+VOLUME0..2=<hex>`,
`+VOLUME<n>_ID=<hex>`, `+VOLUME<n>_RW=0|1`, `+VOLUME<n>_PRESENT=0|1`.
Legacy `+DISK` загружает slot 0 и независимую physIo-копию. Для BEMSH:
`+VOLUME1=<bemsh-739.hex> +VOLUME1_ID=929CF08636D9`.

## Ограничения

- `besm6_media` — упрощённая dense-модель, не исторический контроллер.
- Каталог E57 содержит три слота; большее число требует расширения модели.
- `+DRUM1` и другие drum-образы должны нести абсолютные адреса банка
  (например `@008000` для drum 1); disk/volume-образы могут быть relative.
- BEMSH и Dhrystone доходят до STOP на hosted fixture; native MONSYS OS boot
  не доказан, synthesis/STA отсутствуют, `verified=false`.

Подробности: [`docs/systemverilog-export.md`](../../docs/systemverilog-export.md).
