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
(`RETIRE_OK`/`MEMORY_OK`). Срезы **500 000** и **1 000 000** инструкций
совпали по всем регистрам и 32768 словам памяти.

`NUMBER=1`: RTL **7 001 021 retired**, **28 535 783 такта**, `K=0o430`,
`A=0`, `C=0o1742`; в GOST-потоке есть
`ALL 18 CONTROL VALUES MATCH THE DHRYSTONE 2.1 SPEC`. Финал памяти
отличается от C# только физическим словом 0 (DMA/media); CPU-операнд 0
остаётся нулевым. `*67` использует диагностический `+DEBUGCONT` — полноценные
fetch/memory watchpoints не реализованы.

## Чтение GOST-потока `*64`

RTL `*64` выдаёт 8-битные коды, не совпадающие с `tools/besm6tape._GOST`
(там таблица индексируется десятичными ключами, которые обозначают
восьмеричные позиции ГОСТ) и не UTF-8. Декодер: `tools/gost_decode.py`.

```powershell
python -X utf8 tools/gost_decode.py `
  --input reports/rtl-dhrystone-num1-debug2-20261130/full.chr `
  --output $env:TEMP\rtl_full.txt
```

Соответствия: `0x00..0x09` — цифры, `0x0f` — пробел, `0xfe` — конец
записи/перевод строки, `0xfd` — form feed, `0x0d 0x0a` — `+` (одиночный
`0x0d` — запятая). `0x20..0x3f` — смешанный набор BESM-6/ГОСТ: латинские
гомоглифы `A,B,C,E,K,M,H,O,P,T,X,Y` и встречающаяся кириллица;
`0x40..0x4c` — остальные латинские буквы `F,G,I,J,L,N,Q,R,S,U,V,W,Z`.
Таблица выведена из известных строк (таблица символов и финальная строка
`ALL 18 CONTROL VALUES MATCH ...`), а не из `_GOST`.

Проверка: `python -X utf8 -m unittest tests.test_dhrystone_output -v`
(тест пропускается, если захваченных отчётов нет). В текущем RTL-потоке две
пары строк перекрыты в буфере печати: `NEXTP.INT`/`I1LOC` и
`RUNNING`/`DHRYSTONE BENCHMARK`. Шапка (дата/`MOHИTOPHAЯ`) и баннер `Ж`
также склеены/упрощены и не совпадают с C#-эталоном посимвольно. Остальные
14 строк контрольных значений и финальная строка совпадают с C#-эталоном;
значения `5` и `18` перекрытой пары в потоке сохраняются.

## Границы

- Нет синтеза, таймингов, pinout и электрической квалификации.
- `besm6_media` — функциональная dense-модель, не исторический контроллер.
- Нет DRAM RAS/CAS/refresh/арбитража.
- `verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.

```text
readiness 38.4% → 38.4%
date 30.11.2026
```
