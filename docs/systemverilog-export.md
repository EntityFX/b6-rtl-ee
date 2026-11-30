# SystemVerilog RTL

## Состав

| Файл | Назначение |
|---|---|
| `besm6_pkg.sv` | типы, 80 опкодов, коды АЛУ и режимов |
| `besm6_decoder.sv` | декодер с `valid/unsupported/trap/extracode` |
| `besm6_alu.sv` | 52-битное АЛУ и флаги |
| `besm6_address_unit.sv` | M0=0, C/M16, ApplyC, 15-битный адрес |
| `besm6_arch_regs.sv` | A/Y/R/K/H/C/ApplyC/M1..M15, RETIRE |
| `besm6_memory_if.sv` | `req/ready`, 8×50 store buffer, нулевой операнд |
| `besm6_control.sv` | RPK → PVR → SPOP → IZOP → RETIRE |
| `besm6_core.sv` | соединение CPU-блоков и extracode-граница |
| `besm6_fpu.sv` | BESM-6 floating, нормализация, mul/div, сдвиги |
| `besm6_extracode.sv` | CPU-side vector/trap/halt, без сервисов |
| `besm6_math.sv` | внешние `*50..*56` |
| `besm6_print.sv` | внешний `*64` |
| `besm6_media.sv` | внешние `*57/*70/*71`, disk 288×1024, drum 0/1/14/16/17 |
| `besm6_xc_wrapper.sv` | внешняя обёртка сервисов |
| `besm6_machine.sv` | CPU + wrapper + внешняя память |

## Фазовый контракт

1. RPK/IDLE — выборка полуслова и декодирование.
2. PVR — фиксация W и последовательное продвижение K/H.
3. SPOP — адрес операнда, `req`, ожидание `ready`.
4. IZOP — АЛУ/FPU, store, extracode.
5. RETIRE — публикация A/Y/R/C/M, ветвление, `retired`.

`C/ApplyC` применяется к адресному полю до формирования эффективного адреса и
ветвления. Левый экстракод после RETIRE пропускает правую половину слова
(`K+1, H=0`). Адрес 0 читается как ноль, запись по нему игнорируется.

## Проверка

```powershell
$env:IVERILOG_BIN = "$env:TEMP\iverilog-portable\app\bin"
python -X utf8 -m unittest tests.test_besm6_rtl -v
python -X utf8 -m unittest tests.test_besm6_xc_wrapper -v
python -X utf8 tools/rtl_sim.py --top besm6_machine `
  --mem sv/tb/fixtures/hello.mem --expect 1
python -X utf8 tools/rtl_sim.py --top besm6_machine `
  --mem sv/tb/fixtures/smoke.mem --expect 2
```

RTL retire-трасса (`+TRACE=1`) и память (`+DUMPMEM=...`) сравниваются с
C#-типизированной трассой через `tools/rtl_retire_compare.py`
(`RETIRE_OK`/`MEMORY_OK`). Текущий подтверждённый срез: **1 000 000**
инструкций, **32768** слов памяти, 0 расхождений. Полный STOP Dhrystone —
отдельный прогон.

## Границы

- Нет синтеза, таймингов, pinout и электрической квалификации.
- `besm6_media` — функциональная dense-модель, не исторический контроллер.
- Нет DRAM RAS/CAS/refresh/арбитража.
- `verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.

```text
readiness 38.4% → 38.4%
date 30.11.2026
```
