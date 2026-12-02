# SystemVerilog RTL

Исторический срез: состав и статус соответствуют HEAD `0fbdab3` (30.11.2026).
Актуальный инвентарь и текущий статус — [`soc-blocks.md`](soc-blocks.md). Это рукописный
функциональный RTL и hosted/diagnostic-стенды; не синтез, не hardware boot и не
полный интегрированный SoC. Собран только первый SoC-срез. Полный инвентарь
блоков — в [`soc-blocks.md`](soc-blocks.md).

## Состав

| Файл | Назначение |
|---|---|
| `besm6_pkg.sv` | типы, 80 канонических кодов декодера (50 архитектурных команд), коды АЛУ и режимов |
| `besm6_decoder.sv` | декодер с `valid/unsupported/trap/extracode` |
| `besm6_alu.sv` | 52-битное АЛУ и флаги |
| `besm6_address_unit.sv` | M0=0, C/M16, C-active (историческое ApplyC; `c_active`), 15-битный адрес |
| `besm6_arch_regs.sv` | A/Y/R/K/H/C/`c_active`/M1..M15, RETIRE |
| `besm6_memory_if.sv` | `req/ready`, 8×50 store buffer, нулевой операнд |
| `besm6_control.sv` | RPK → PVR → SPOP → IZOP → RETIRE |
| `besm6_core.sv` | соединение CPU-блоков, extracode-граница, реальные `*67` watchpoints и native IRQ entry/return (в рабочем дереве) |
| `besm6_fpu.sv` | BESM-6 floating, нормализация, mul/div, сдвиги |
| `besm6_extracode.sv` | CPU-side vector/trap/halt, без сервисов |
| `besm6_math.sv` | hosted `*50..*56` |
| `besm6_print.sv` | hosted `*64` с построчным буфером |
| `besm6_media.sv` | hosted `*57/*70/*71`, functional dense-модель disk/drum |
| `besm6_xc_wrapper.sv` | внешняя обёртка сервисов и граница E67 watchpoint-arm/observe |
| `besm6_machine.sv` | CPU + wrapper + внешняя память (hosted harness) |
| `besm6_bus.sv` | SoC arbiter fetch/data/service + refresh hook и starvation policy |
| `besm6_mem_controller.sv` | 32K×48, 8-entry posted store queue, store-to-load forwarding, hook защиты/refresh |
| `besm6_mmu.sv` | page map, permission/supervisor fault, ROM-window write fault |
| `besm6_irq_ctrl.sv` | 8 level-источников, mask/pending/priority/vector |
| `besm6_supervisor.sv` | native/hosted profile, privilege, service bitmap, fault log |
| `besm6_dram_ctrl.sv` | RAS/CAS sequencer, CSR timings, CBR refresh, CPU/DMA arbitration |
| `besm6_uart.sv` | 8N1 console UART с CSR divider/status |
| `besm6_timer.sv` | 64-bit counter/compare/sticky IRQ |
| `besm6_boot_rom.sv` | синтезируемый образ MONSYS 12+9 слов, reset vector `K=1032, H=0`, copy loader |
| `besm6_cpu_top.sv` | frozen synthesizable boundary вокруг `besm6_core` (Step 1); в рабочем дереве — native IRQ entry/return |
| `besm6_periph_bridge.sv` | MMIO/CSR bridge: slave port, 6 windows, request/done к peripheral tiles |
| `besm6_soc_top.sv` | первый SoC-срез: `besm6_cpu_top` → `besm6_bus` → `besm6_mem_controller` → SRAM + boot ROM read-overlay |

`besm6_soc_top` собран только из CPU top, bus, memory controller и boot ROM;
MMU, IRQ-controller, DRAM, UART/timer, peripheral bridge и hosted-тайлы в него
не включены. `besm6_periph_bridge` и остальные новые SoC-блоки пока не входят
в `besm6_rtl.f`.

## Фазовый контракт

1. RPK/IDLE — выборка полуслова и декодирование.
2. PVR — фиксация W и последовательное продвижение K/H.
3. SPOP — адрес операнда, `req`, ожидание `ready`.
4. IZOP — АЛУ/FPU, store, extracode.
5. RETIRE — публикация A/Y/R/C/M, ветвление, `retired`.

C-active (историческое ApplyC; `c_active`) применяется к адресному полю до формирования эффективного адреса и
ветвления. Левый экстракод после RETIRE пропускает правую половину слова
(`K+1, H=0`). Адрес 0 читается как ноль, запись по нему игнорируется.

## Проверка

```powershell
$env:IVERILOG_BIN = "$env:TEMP\iverilog-portable\app\bin"
python -X utf8 -m unittest discover -s tests -v
python -X utf8 -m unittest tests.test_besm6_rtl -v
python -X utf8 -m unittest tests.test_besm6_xc_wrapper -v
python -X utf8 tools/rtl_sim.py --top besm6_machine `
  --mem sv/tb/fixtures/hello.mem --expect 1
python -X utf8 tools/rtl_sim.py --top besm6_machine `
  --mem sv/tb/fixtures/smoke.mem --expect 2
```

Исторически на HEAD `0fbdab3` полный набор: **80 tests OK, 2 skipped**; до новых
SoC-блоков было **65 tests OK, 2 skipped**. Пропуски двух Dhrystone-тестов — нет
C#-фикстуры/reference trace в окружении. Текущий полный suite на дереве
`41b89c8` — **348 ran, 346 OK, 2 skipped, 0 failures/errors**; оба skip —
opt-in long pipeline `.dub`. Directed-стенды новых блоков: bus
**119 checks**, DRAM **60**, boot ROM **271**, UART/timer **24**, peripheral
bridge **78**, MMU **40**, IRQ/supervisor **18**; первый SoC top —
**5 тестов** (source/wiring, elaboration и smoke/hello/zero через шину).
Незавершённый directed-тест native IRQ entry/return в baseline не входит и
пока не заявлен проходящим.

RTL retire-трасса (`+TRACE=1`) и память (`+DUMPMEM=...`) сравниваются с
C#-типизированной трассой через `tools/rtl_retire_compare.py`
(`RETIRE_OK`/`MEMORY_OK`). Срезы **500 000** и **1 000 000** инструкций
совпали по всем регистрам и 32768 словам памяти.

`NUMBER=1` (исторический hosted/diagnostic STOP): RTL **7 001 021 retired**,
**28 535 783 такта**, `K=0o430`, `A=0`, `C=0o1742`; в GOST-потоке есть
`ALL 18 CONTROL VALUES MATCH THE DHRYSTONE 2.1 SPEC`. Финальная память
совпадает с C#: **32768 слов, 0 отличий** (CPU-запись по адресу 0 подавлена).

Этот STOP исторически использовал **`+DEBUGCONT`** — plusarg тестбенча
`besm6_machine_tb.sv`, не RTL-логику и не обычный/native boot. Настоящие `*67`
(E67) watchpoints реализованы в `besm6_core` и `besm6_xc_wrapper` и покрыты
unit-тестами `tests/test_besm6_xc_wrapper.py` (fetch-hit, store-hit с redirect,
сохранение C-active (`c_active`)). Полный 7M-прогон **без `+DEBUGCONT`** — pending/in
progress; исторические числа не следует выдавать за результат чистого path.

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

- Нет синтеза, STA/timing closure, fmax, площади, pinout, BOM и электрической
  квалификации; в `synth/cpu` есть только сценарии/исходники, не результат.
- `besm6_media`, `besm6_print`, `besm6_math` — hosted функциональные модели,
  не исторические контроллеры и не hardware peripheral. `besm6_media` хранит
  образы во внешней media-памяти и имеет 3-slot E57 catalog; physIo clone
  независим. Три слота — текущая граница, не полный файловый сервис.
- `besm6_soc_top` собирает только CPU top, bus, memory controller и boot ROM
  read-overlay; короткие фикстуры проходят. `besm6_dram_ctrl`, `besm6_mmu`,
  IRQ/supervisor, UART/timer и bridge существуют и unit-tested, но **не wired**
  в этот топ; полного интегрированного SoC-прогона нет. `besm6_cpu_top` —
  Step 1 boundary: transfer только полными 48-битными словами. Native IRQ
  entry/return есть в рабочем дереве, но directed-тест ещё не входит в baseline.
- Нет native MONSYS boot и аппаратного cold boot; hosted/diagnostic STOP с
  `+DEBUGCONT` не заменяет native-проверку. ROM-overlay в SoC не является
  cold boot.
- `verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.

## Оценка готовности и gate-и

Актуальные границы и оценка оставшейся работы находятся в
[`soc-blocks.md`](soc-blocks.md) и [`effort-forecast.md`](effort-forecast.md).
`besm6_soc_complete_top` объединяет CPU, MMU path, hosted-сервисы, IRQ и
периферию; directed native IRQ-тесты, внешняя media-память и Dhrystone
`NUMBER=1/10` без `+DEBUGCONT` проверены в указанных сценариях. Полный MONSYS
OS boot, технологический синтез и STA остаются открытыми.

Легаси-метрика прежнего gate-проекта (не применяется к текущему RTL/SoC):

```text
readiness 38.4% → 38.4%
date 30.11.2026
```

Текущая суммарная «готовность в процентах» не заявляется: критерии приёмки и
план gate'ов — в [`rtl-100-plan.md`](rtl-100-plan.md).
