# SoC-блоки: текущий инвентарь и статус

Дата: 30.11.2026. HEAD: `b3f2064`.
Статус ниже — по исходникам, компиляции Icarus и directed/unit-тестам; это
**не** синтез, **не** timing closure и **не** доказательство hardware boot.
Слова «wired» означают «собран в проверенный SoC-топ».

Текущий baseline: `python -X utf8 -m unittest discover -s tests` → **133 tests
OK, 2 skipped**. Полный Dhrystone `NUMBER=1` без `+DEBUGCONT` — **PASS**:
28 536 611 тактов, 7 001 021 retired, память 32768 слов, 0 отличий.

## Инвентарь

| Группа | RTL | Что реализовано | Проверка | Статус |
|---|---|---|---|---|
| Функциональное ядро / базовый RTL | `besm6_pkg.sv`, `besm6_decoder.sv`, `besm6_alu.sv`, `besm6_address_unit.sv`, `besm6_arch_regs.sv`, `besm6_memory_if.sv`, `besm6_control.sv`, `besm6_core.sv`, `besm6_fpu.sv`, `besm6_extracode.sv`, `besm6_xc_wrapper.sv`, `besm6_machine.sv` | 80 опкодов, фазы RPK→PVR→SPOP→IZOP→RETIRE, 52-битное АЛУ/FPU, архитектурные регистры, store buffer, hosted service boundary; реальные `*67`/E67 watchpoints (arm, fetch/memory hit, abort redirect) в `besm6_core` + `besm6_xc_wrapper` | базовые RTL/ISA/smoke-тесты; 3 unit-теста E67 (`mode0 fetch`, `mode1 store/redirect`, `C/ApplyC`); 65→80 unittest OK, 2 skipped | **Функциональный RTL** в hosted/diagnostic-стенде; не native boot, не синтезирован |
| Шина + контроллер памяти | `besm6_bus.sv`, `besm6_mem_controller.sv` | arbiter fetch/data/service, refresh hook с наивысшим приоритетом и starvation promotion, один outstanding, 32K×48, 8-entry posted store queue, store-to-load forwarding, hook write-protect/refresh | directed `tb_besm6_bus`: **119 checks**; короткие фикстуры через `besm6_soc_top` | wired в первый SoC-срез (CPU fetch/data + SRAM); refresh/service/page hooks пока tie-off/наружу |
| MMU / защита | `besm6_mmu.sv` | 64 записи page map (из 15-битного адреса доступны 0..31), read/write/execute/supervisor, ROM-window write fault, комбинационный lookup без TLB/page walk | directed `tb_besm6_mmu`: **40 checks**; MMU status/bypass в `besm6_soc_top` | интегрирован в SoC как статус/bypass; трансляция в fetch/data path — отдельный трек |
| IRQ + supervisor | `besm6_irq_ctrl.sv`, `besm6_supervisor.sv` | 8 level-источников с синхронизацией, mask/pending/priority/vector; profile native/hosted, service-present bitmap, privilege save/restore, fault log; native IRQ entry/return в CPU | `tb_besm6_irq`: **18 cases**; `tb_besm6_irq_native` PASS; `tb_besm6_soc_irq` PASS | IRQ controller wired в `besm6_soc_top`; supervisor — hosted/status; полный live privilege cycle ещё не замкнут |
| DRAM | `besm6_dram_ctrl.sv` | closed-row RAS/CAS, CSR tRCD/tRAS/tRP/tCAS, CBR refresh по 4 банкам, арбитраж CPU/DMA со starvation promotion, wait-state интерфейс | directed `tb_besm6_dram`: **60 checks**; `tb_besm6_soc_dram` smoke+refresh PASS | wired в `besm6_soc_dram_top` (CPU→bus→MC→DRAM); не JEDEC-complete и не hardware timing |
| UART + timer | `besm6_uart.sv`, `besm6_timer.sv` | 8N1 RX/TX с CSR-делителем и frame-error; 64-bit free-running counter, compare и sticky IRQ | directed `tb_besm6_periph`: **24 cases** | standalone peripherals; SoC peripheral top с bridge/IRQ — в работе |
| Boot ROM + copy | `besm6_boot_rom.sv`, `besm6_boot_copy.sv` | 12 loader-слов (1032..1043) + 9 table-слов (1536..1544), reset vector `K=1032, H=0`, overlay read port, copy loader через service-шину | `tb_besm6_boot`: **271 checks**; `tb_besm6_boot_copy` PASS | overlay wired в `besm6_soc_top`; copy master готов; полный cold-start top — в работе, native MONSYS boot ещё не доказан |
| CPU top | `besm6_cpu_top.sv` | frozen boundary вокруг `besm6_core`: fetch/data req-ready, xc-порт, debug E67, retire/halt/trap, native IRQ entry/return | unit + smoke; `tb_besm6_irq_native` PASS | Step 1: только полные 48-битные слова, упрощённый fetch error path; IRQ закрыт directed-тестом |
| SoC top | `besm6_soc_top.sv` | `besm6_cpu_top → besm6_bus → besm6_mem_controller → SRAM`; ROM overlay, IRQ controller, supervisor status, MMU bypass | `tb_besm6_soc`: short fixtures; `tb_besm6_soc_irq` PASS | IRQ/supervisor/MMU-status интегрированы; hosted services, MMU path, полная периферия ещё не в топе |
| SoC DRAM top | `besm6_soc_dram_top.sv` | `besm6_soc_top` + `besm6_dram_ctrl` + DRAM pins/CSR | `tb_besm6_soc_dram`: smoke через DRAM, refresh, 0 timing violations | functional integration; нет JEDEC/ECC/electrical signoff |
| Peripheral bridge | `besm6_periph_bridge.sv` | один system-bus slave, 6 CSR window, unmapped error, byte/half enables, request/done к math/print/media/UART/timer | directed `tb_besm6_periph_bridge`: **78 cases** | wired в `besm6_soc_periph_top`; guest MMIO через service dispatcher ещё не сделан |
| Full SoC + hosted services | `besm6_soc_full_top.sv` | `besm6_soc_top` + `besm6_xc_wrapper` + внешняя media-memory; CPU xc → wrapper → service memory | `tb_besm6_soc_full`: hello `2D 42 FE`, smoke data | сервисы wired в один top; boot copy/MMU path/peripherals пока отдельными топами |
| Cold boot top | `besm6_soc_boot_top.sv` | boot ROM → `besm6_boot_copy` → service bus → RAM → CPU start `K=1032/H=0` | `tb_besm6_soc_boot`: 21 слово, первый fetch из RAM, 0 trap | доказывает cold-start plumbing, не полный MONSYS OS boot |
| MMU path top | `besm6_soc_mmu_top.sv` | две MMU (fetch/data) между CPU и bus, registered fault response, page remap/read/write protection | `tb_besm6_soc_mmu`: bypass, translation, remap, FC_READ/FC_WRITE | MMU реально в address path; объединение с сервисами/периферией — финальный трек |
| Peripheral SoC top | `besm6_soc_periph_top.sv` | `besm6_soc_top` + bridge + real UART/timer + timer IRQ → CPU | `tb_besm6_soc_periph`: 52 cases, ack=1 vector=0x141 | CSR-доступ через `sys_*`; guest MMIO ещё future |
| **Unified complete SoC** | `besm6_soc_complete_top.sv` | CPU + MMU fetch/data + bus/MC + boot ROM/copy + hosted wrapper/media + IRQ/supervisor + bridge/UART/timer в одном топе | `tb_besm6_soc_complete`: boot 21 слово, hello `2D 42 FE`, MMU remap, timer IRQ `ack=1 vector=0x141`; 10 тестов | главный SoC-топ; guest MMIO и внешний DMA/service arbiter ещё future |
| Hosted сервисные тайлы | `besm6_math.sv`, `besm6_print.sv`, `besm6_media.sv` | `*50..*56`, `*64` line buffering + deferred finish, `*57/*70/*71` disk/drum; media через внешний memory-port | media TB **50 cases**; print TB **58 checks**; wrapper/machine hello/smoke | media-массивы убраны; full-top с сервисами собран; это не hardware peripheral |

Ключевой результат: полный Dhrystone `NUMBER=1` **без `+DEBUGCONT`** проходит
через реальные `*67`/E67 watchpoints: 28 536 611 тактов, 7 001 021 retired,
память 32768 слов, 0 отличий, GOST pass line. Это hosted/diagnostic fixture
boot, не native MONSYS boot. См. [`systemverilog-export.md`](systemverilog-export.md)
и [`dmips.md`](dmips.md).

## Что не доказано

- native MONSYS boot и полный аппаратный cold boot;
- интегрированный CPU + шина + MMU path + DRAM + все peripherals;
- синтез, STA/timing closure, fmax, площадь, pinout, BOM;
- electrical qualification и chip/board readiness.

Флаги остаются: `verified=false`, `hardwareOsBootProven=false`,
`timingStatus=unknown`.

## Оценка готовности

Инженерная оценка, не измерение и не обещание:

| Область | Оценка | Обоснование |
|---|---:|---|
| Функциональный RTL | ~90% | ядро, native IRQ, watchpoints, media external memory, print finish, чистый Dhrystone, cold-start plumbing и unified SoC закрыты; остаются guest MMIO и полный MONSYS loader |
| SoC-интеграция | ~80% | `besm6_soc_complete_top` объединяет boot, MMU path, services, IRQ и периферию; guest MMIO и внешний DMA/service arbiter ещё future |
| Синтез / FPGA | ~15% | есть source lists/elaboration, но нет успешного synthesis/timing/FPGA results |
| Кристалл / плата | ~7% | есть только спецификации и qualification tracker; нет pinout/BOM/измерений |
| **Итог** | **~72%** | не выше из-за guest MMIO, полного MONSYS loader/OS boot и отсутствия synthesis/STA |

Блокеры, удерживающие оценку: guest MMIO через service dispatcher не сделан;
полный MONSYS loader/OS boot не прогнан; нет чистого `NUMBER=10`/всех `.dub`;
нет synthesis/STA/FPGA results. Пока они не закрыты, native boot, timing и
chip/board readiness не заявляются.

Легаси-метрика `readiness 38.4% → 38.4%` в `systemverilog-export.md` — старый
счётчик hosted-functional readiness; это не итоговая оценка выше.

## Следующие gate-и

1. Провести guest MMIO через service dispatcher к `sys_*`/peripheral bridge.
2. Добавить внешний DMA/service arbiter и ownership/completion protocol.
3. Прогнать полный MONSYS loader/OS boot, а не только 21-словный cold-start.
4. Чистый `NUMBER=10`, все `.dub`, затем первый реальный synthesis/lint run.
