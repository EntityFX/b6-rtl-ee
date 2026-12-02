# Model vs hardware: что синтезируется, что hosted, что только simulation

Дата: 30.11.2026; обновление: 02.12.2026. Официальный top —
`besm6_soc_complete_top` ([`official-top.md`](official-top.md)); карта памяти —
[`memory-map.md`](memory-map.md).

Ниже три явно разделённых слоя. Только первый слой — synthesizable RTL, который
предполагается в железе. Второй слой — functional/hosted модели семантики.
Третий слой — simulation-only конструкции, которых не должно быть в
синтезируемом пути.

## 1. Synthesizable hardware controllers

| Блок | Файлы | Что это |
|---|---|---|
| CPU / core | `besm6_pkg.sv`, `besm6_decoder.sv`, `besm6_alu.sv`, `besm6_address_unit.sv`, `besm6_arch_regs.sv`, `besm6_memory_if.sv`, `besm6_control.sv`, `besm6_core.sv`, `besm6_fpu.sv`, `besm6_extracode.sv`, `besm6_cpu_top.sv` | конвейерные фазы, АЛУ/FPU, регистры, extracode boundary |
| Pipeline CPU (экспериментальный) | `besm6_core_pipe.sv`, `besm6_cpu_top_pipe.sv`, `besm6_pipe_hazard.sv`, `besm6_pipe_if.sv`, `besm6_pipe_mem_if.sv` | IF/ID/EX/MEM-WB, fetch redirect на всё время extracode, operand store buffer; выбирается `-DBESM6_PIPE_CORE` |
| Bus / memory controller | `besm6_bus.sv`, `besm6_mem_controller.sv` | arbiter fetch/data/service/refresh, 32K×48, posted store queue, forwarding |
| MMU | `besm6_mmu.sv` | page map, protection/supervisor fault, ROM-window write fault |
| IRQ / supervisor | `besm6_irq_ctrl.sv`, `besm6_supervisor.sv` | 8 level-источников, mask/pending/vector/ack; профиль, privilege, fault log |
| Boot ROM / copy | `besm6_boot_rom.sv`, `besm6_boot_copy.sv` | 21 слово loader/table, reset `K=1032/H=0`, copy через service bus |
| DRAM controller | `besm6_dram_ctrl.sv` | closed-row RAS/CAS, CBR refresh, CSR timing, CPU/DMA arbitration |
| UART / timer | `besm6_uart.sv`, `besm6_timer.sv` | 8N1 UART с CSR; 64-битный counter/compare/sticky IRQ |
| Peripheral bridge | `besm6_periph_bridge.sv` | единственный system-bus slave, MMIO окна, byte/half enables, error path |

Сюда же относится synthesizable glue `besm6_service_arbiter.sv` и
`besm6_guest_mmio.sv` (ownership/arbitration без CPU-семантики). `besm6_xc_wrapper.sv`
тоже synthesizable RTL, но его сервисная семантика — hosted (см. слой 2).
Эти блоки в рабочем дереве относятся к provisional service-fabric ABI
(`sv/rtl/besm6_soc_complete_top.sv`).

Pipeline CPU не является default: golden-путь собирается без флага, pipeline —
с `-DBESM6_PIPE_CORE`. На нём 80/80 канонических кодов декодера и 30 pipeline-тестов;
`assem`/`b/hello` прошли точно (CPI 2,916/3,025), а весь набор **13/13** real
pipeline `.dub` — PASS exact (10 примеров до retimed FPU, 3 Dhrystone после;
агрегатный CPI 2,776). Wall-clock Icarus на раннем `assem` хуже golden
(651,89 s против 276,22 s) при лучшем архитектурном CPI; после retimed FPU
не перемерялся.

## 2. Functional / hosted models

| Модель | Где | Что моделирует | Чем не является |
|---|---|---|---|
| Math / print / media | `besm6_math.sv`, `besm6_print.sv`, `besm6_media.sv` | семантика `*50..*56`, `*64`, `*57/*70/*71`, line buffering, deferred finish, drum/disk transfers | не исторические контроллеры и не hardware peripheral; нет электрики/таймингов лент |
| Media-memory sim | `sv/tb/besm6_media_mem_sim.sv` | backing store внешней media-памяти, preload образов | только testbench, не RTL и не железо |
| DRAM timing model | `besm6_dram_ctrl.sv` + TB-модель | CSR tRCD/tRAS/tRP/tCAS, refresh interval, functional read data | не JEDEC-complete, без ECC/electrical signoff; timing-значения не измерены на кремнии |
| C# fixture bridge | `tools/CSharpBridge`, `tools/rtl_retire_compare.py`, фикстуры | эталонная память, typed retire trace, сравнение с RTL | host-software, не часть RTL и не доказательство загрузки ОС |

Hosted-модели полезны как oracle и как диагностический стенд, но их наличие не
доказывает hardware boot, timing или готовность кристалла.

## 3. Simulation-only constructs

- `$readmemh` / `$value$plusargs` / `$fopen` / `$fwrite` / `$display` в
  тестбенчах (`sv/tb/*_tb.sv`, `sv/tb/besm6_tb.sv`,
  `sv/tb/besm6_machine_tb.sv` и directed TB) — только simulation, не RTL.
- `+MEM=`, `+TRACE=`, `+DEBUGCONT`, `+SCEN=` и подобные plusargs — параметры
  тестбенча, не архитектурные режимы CPU.
- Media preload guard: в `besm6_media.sv` плюсарги `DISK_UNIT=`/`MAP_DRUM=`
  находятся только внутри `` `ifdef BESM6_SIM_PRELOAD ``. В синтезируемом пути
  нет массивов, `initial`, `$readmemh` или file I/O; preload-образы живут в
  `besm6_media_mem_sim.sv`.

Правила:

- `sv/rtl/` не содержит simulation system tasks и `initial` (кроме явно
  guarded конфигурации, не влияющей на синтез).
- Source list для синтеза не включает `sv/tb/` и media-memory sim.
- Hosted-модель нельзя выдавать за synthesizable controller, а
  simulation-only preload — за hardware boot.

## Границы

Разделение слоёв не меняет статус проекта: native MONSYS OS boot официально
**вне scope** (01.12.2026), FPGA/board также исключены, физического ленточного
контроллера нет (`besm6_media` — dense-модель). Синтез/STA/fmax/площадь не
выполнялись; generic-числа (SoC 218 153 ячейки, CPU 180 831 ячейка / 1 238 FF)
не являются LUT, µm² или fmax. Coverage closure не заявлен.
Флаги: `verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.
