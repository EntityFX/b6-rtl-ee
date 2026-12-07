# Базовая линия элаборации среза SoC

Этот каталог — первый набор исходников, ориентированный на синтез, для интегрированного среза SoC:

```text
besm6_cpu_top
  -> besm6_bus
  -> besm6_mem_controller
  -> external SRAM pins
besm6_boot_rom (read overlay)
```

Он **не** включает hosted-тайлы `math`/`print`/`media`, обёртку machine,
интеграцию MMU/IRQ/DRAM/периферии или верхний уровень платы. Это
отдельные этапы интеграции.

## Список исходников

`besm6_soc.f` — авторитетный список исходников. Пути относительны
корня репозитория. `besm6_fpu.sv` подтягивается через `besm6_pkg.sv`, поэтому каталог include
должен быть виден.

## Проверки

Элаборация Icarus — доступная в настоящее время базовая линия:

```powershell
$env:IVERILOG_BIN = Join-Path $env:TEMP 'iverilog-portable\app\bin'
pwsh -NoProfile -File archive/synth/soc/run_iverilog_elab.ps1
```

Yosys и Verilator не установлены в текущем окружении. Не заявляйте
число ячеек, площадь или fmax, пока один из них действительно не запущен на этом списке.
