# SoC-блоки: текущий инвентарь и статус

Дата: 30.11.2026. HEAD: `0fbdab3`. Статус ниже — по исходникам, компиляции
Icarus и directed/unit-тестам; это **не** синтез, **не** timing closure и
**не** доказательство hardware boot. Слова «wired» означают «собран в
проверенный SoC-топ»: сейчас wired только первый срез
`besm6_cpu_top → besm6_bus → besm6_mem_controller → SRAM` с ROM-overlay;
остальные блоки существуют отдельно.

В базовом наборе до новых SoC-агентов: **65 tests OK, 2 skipped**. На HEAD
`0fbdab3`: `python -X utf8 -m unittest discover -s tests -v` → **80 tests OK,
2 skipped** (пропуски — нет C#-фикстуры/reference trace для двух
Dhrystone-тестов). Незавершённый directed-тест native IRQ entry/return в этот
baseline не входит и пока не объявляется проходящим.

## Инвентарь

| Группа | RTL | Что реализовано | Проверка | Статус |
|---|---|---|---|---|
| Функциональное ядро / базовый RTL | `besm6_pkg.sv`, `besm6_decoder.sv`, `besm6_alu.sv`, `besm6_address_unit.sv`, `besm6_arch_regs.sv`, `besm6_memory_if.sv`, `besm6_control.sv`, `besm6_core.sv`, `besm6_fpu.sv`, `besm6_extracode.sv`, `besm6_xc_wrapper.sv`, `besm6_machine.sv` | 80 опкодов, фазы RPK→PVR→SPOP→IZOP→RETIRE, 52-битное АЛУ/FPU, архитектурные регистры, store buffer, hosted service boundary; реальные `*67`/E67 watchpoints (arm, fetch/memory hit, abort redirect) в `besm6_core` + `besm6_xc_wrapper` | базовые RTL/ISA/smoke-тесты; 3 unit-теста E67 (`mode0 fetch`, `mode1 store/redirect`, `C/ApplyC`); 65→80 unittest OK, 2 skipped | **Функциональный RTL** в hosted/diagnostic-стенде; не native boot, не синтезирован |
| Шина + контроллер памяти | `besm6_bus.sv`, `besm6_mem_controller.sv` | arbiter fetch/data/service, refresh hook с наивысшим приоритетом и starvation promotion, один outstanding, 32K×48, 8-entry posted store queue, store-to-load forwarding, hook write-protect/refresh | directed `tb_besm6_bus`: **119 checks**; короткие фикстуры через `besm6_soc_top` | wired в первый SoC-срез (CPU fetch/data + SRAM); refresh/service/page hooks пока tie-off/наружу |
| MMU / защита | `besm6_mmu.sv` | 64 записи page map (из 15-битного адреса доступны 0..31), read/write/execute/supervisor, ROM-window write fault, комбинационный lookup без TLB/page walk | directed `tb_besm6_mmu`: **40 checks** | отдельный блок; не подключён к шине/CPU |
| IRQ + supervisor | `besm6_irq_ctrl.sv`, `besm6_supervisor.sv` | 8 level-источников с синхронизацией, mask/pending/priority/vector; profile native/hosted, service-present bitmap, privilege save/restore, fault log | directed `tb_besm6_irq`: **18 cases** | отдельные блоки; на HEAD interrupt-порт `besm6_cpu_top` tie-off, в рабочем дереве native IRQ entry/return добавлен, directed-тест in progress и в baseline не входит; контроллер к CPU не подключён |
| DRAM | `besm6_dram_ctrl.sv` | closed-row RAS/CAS, CSR tRCD/tRAS/tRP/tCAS, CBR refresh по 4 банкам, арбитраж CPU/DMA со starvation promotion, wait-state интерфейс | directed `tb_besm6_dram` с абстрактной DRAM-моделью: **60 checks** | отдельный блок; не wired к bus/memory controller, не hardware timing |
| UART + timer | `besm6_uart.sv`, `besm6_timer.sv` | 8N1 RX/TX с CSR-делителем и frame-error; 64-bit free-running counter, compare и sticky IRQ | directed `tb_besm6_periph`: **24 cases** | standalone peripherals; консольный мост в SoC ещё не собран |
| Boot ROM | `besm6_boot_rom.sv` | синтезируемый образ 12 loader-слов (1032..1043) + 9 table-слов (1536..1544), reset vector `K=1032, H=0`, overlay read port и copy loader | directed `tb_besm6_boot`: **271 checks** | read-overlay wired в `besm6_soc_top`; copy loader не подключён; **не доказывает** cold boot или native MONSYS boot |
| CPU top | `besm6_cpu_top.sv` | frozen boundary вокруг `besm6_core`: fetch/data req-ready, xc-порт, debug E67, retire/halt/trap и observable registers. На HEAD IRQ-порт tie-off; в рабочем дереве добавлены native IRQ entry/return (`irq_ack_o`, return K/H, `irq_supervisor_o`) | unit + smoke (`tb_besm6_cpu_top`, fixtures) | Step 1: только полные 48-битные слова, упрощённый fetch error path; IRQ-интеграция in progress, directed-тест не входит в baseline 80/2 и не заявлен проходящим |
| Первый SoC top + boot ROM overlay | `besm6_soc_top.sv`, `besm6_boot_rom.sv` | `besm6_cpu_top → besm6_bus → besm6_mem_controller → SRAM`; ROM read-overlay 12+9 слов, reset vector `K=1032, H=0`; refresh/service/DMA и page hooks выведены наружу | `tb_besm6_soc`: 5 тестов (3 source/wiring, elaboration, smoke/hello/zero через шину) | первый срез; MMU, IRQ-controller, DRAM, UART/timer, bridge и hosted-тайлы не включены, полного MONSYS-прогона нет |
| Peripheral bridge | `besm6_periph_bridge.sv` | один system-bus slave, 6 CSR window, unmapped error, byte/half enables, request/done к math/print/media/UART/timer | directed `tb_besm6_periph_bridge`: **78 cases** | не в `besm6_rtl.f`, не wired в SoC; нет host-call/DPI |
| Hosted сервисные тайлы | `besm6_math.sv`, `besm6_print.sv`, `besm6_media.sv` | `*50..*56`, `*64` line buffering, `*57/*70/*71` disk/drum (dense functional model); на HEAD media-образы лежат во внутренних word-массивах | hosted Icarus TB + сверка GOST-потока с C# | функциональные модели для симуляции, не исторические контроллеры и не hardware peripheral; перевод media на внешнюю память — следующий gate |

Ключевой диагностический нюанс: последний полный Dhrystone STOP исторически
получен hosted-прогоном с testbench-plusarg **`+DEBUGCONT`**. Это не RTL-логика
и не обычный boot path. Реальные `*67` watchpoints уже реализованы и
unit-тестированы; полный 7M-прогон **без `+DEBUGCONT`** — pending/in progress.
См. [`systemverilog-export.md`](systemverilog-export.md) и
[`dmips.md`](dmips.md).

## Что не доказано

- native MONSYS boot и аппаратный cold boot;
- интегрированный запуск CPU + шина + MMU + DRAM + peripherals;
- синтез, STA/timing closure, fmax, площадь, pinout, BOM;
- electrical qualification и chip/board readiness.

Флаги остаются: `verified=false`, `hardwareOsBootProven=false`,
`timingStatus=unknown`.

## Оценка готовности

Инженерная оценка, не измерение и не обещание:

| Область | Оценка | Обоснование |
|---|---:|---|
| Функциональный RTL | ~74% | ядро, сервисы и watchpoints покрыты симуляцией, есть первый SoC-срез; остаются native IRQ-путь, media external memory и незакрытые расхождения hosted-потока |
| SoC-интеграция | ~40% | CPU+bus+memory controller+ROM overlay собраны в `besm6_soc_top` и проходят короткие фикстуры; MMU/IRQ/DRAM/периферия не интегрированы |
| Синтез / FPGA | ~12% | есть исходники и сценарии в `synth/cpu`, но только elaboration-логи, нет успешного synthesis/timing/FPGA results |
| Кристалл / плата | ~7% | есть только спецификации и qualification tracker; нет pinout/BOM/измерений |
| **Итог** | **~46%** | не выше из-за отсутствия native boot, синтеза/STA и полного integrated SoC run |

Блокеры, удерживающие оценку: незакрытый directed-тест native IRQ entry/return;
media external memory не завершена; полный 7M Dhrystone без `+DEBUGCONT` не
прогнан; MMU/IRQ/DRAM/периферия не собраны в SoC; нет synthesis/STA/FPGA
results. Пока они не закрыты, native boot, timing и chip/board readiness не
заявляются.

Легаси-метрика `readiness 38.4% → 38.4%` в `systemverilog-export.md` — старый
счётчик hosted-functional readiness; это не итоговая оценка выше.

## Следующие gate-и

1. Завершить directed-тест native IRQ entry/return в `besm6_cpu_top`
   (`tb_besm6_irq_native`); до зелёного результата он не входит в baseline.
2. Перевести media-образы на внешнюю память вместо внутренних word-массивов
   `besm6_media`.
3. Полный Dhrystone 7M **без `+DEBUGCONT`**, сверка retire trace и памяти с C#.
4. Интегрировать в `besm6_soc_top` периферию, IRQ-controller и MMU
   (`besm6_periph_bridge`, `besm6_irq_ctrl`, `besm6_mmu`), затем прогнать
   короткие фикстуры через CSR/IRQ/MMU paths.
5. Первый реальный synthesis run CPU (`synth/cpu`), затем — native MONSYS
   vectors.
