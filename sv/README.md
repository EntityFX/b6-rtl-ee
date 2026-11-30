# sv/

`sv/rtl/` — рукописный SystemVerilog RTL БЭСМ-6 под контролем версий.
Он разделён на декодер, АЛУ, адресный узел, регистры, интерфейс памяти,
управление фазами и верхний уровень. См. [`docs/systemverilog-export.md`](../docs/systemverilog-export.md),
там же логическая схема блоков и явный список подключённых/трапающих опкодов.

## Что здесь есть

- `besm6_pkg.sv` — 80 opcode-кодов и типы управления;
- `besm6_decoder.sv` — декодер с явными `valid`/`unsupported`/`trap`/`extracode`;
- `besm6_alu.sv` — 52-битное АЛУ и флаги;
- `besm6_address_unit.sv` — M0/C/M16/ApplyC и эффективный адрес;
- `besm6_arch_regs.sv` — единственный владелец архитектурных регистров;
- `besm6_memory_if.sv` — `req/ready`, 8×50 store buffer;
- `besm6_control.sv` — RPK/PVR/SPOP/IZOP/RETIRE и `retired`;
- `besm6_core.sv` — инстанциация блоков и внешние интерфейсы;
- `besm6_extracode.sv` — CPU-side trap/vector, без сервисов;
- `besm6_math.sv` — внешний `*50..*56`, BESM-6 floating + трансцендентные;
- `besm6_print.sv` — внешний `*64`;
- `besm6_media.sv` — внешний `*57/*70/*71`, упрощённые drum/disk;
- `besm6_xc_wrapper.sv` — внешняя обёртка сервисов и `*61/*63/*65/*67/*72/*73/*75/*76`;
- `besm6_machine.sv` — CPU + wrapper + внешняя память/char/media порты;
- `tb/besm6_tb.sv` + `tb/besm6_ram.sv` — CPU smoke;
- `tb/besm6_machine_tb.sv` — hello/smoke/Dhrystone-попытка с внешними сервисами;
- `../tools/rtl_sim.py` — компиляция/запуск через Icarus Verilog;
- `../tools/export_rtl_fixture.py` — C# fixture → `memory.hex` + media meta.

## Что здесь отсутствует

Плоский дамп v3 gate-netlist (`sv/generated/composite/besm6_gate_machine.sv`)
и exporter `tools/export_gate_machine_sv.py` удалены как устаревшее направление.
Замороженный v3 netlist остаётся эталоном Python/C# модели, но не считается
нормальным RTL. RTL прошёл Icarus-симуляцию CPU/сервисов, но не синтезирован,
не имеет паспортного pinout/timing и не доказывает загрузку ОС. Dhrystone
доходит до timeout без trap, но не до STOP; pass не заявляется.

Статус: `verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`,
готовность **38.4% → 38.4%**, 30.11.2026.
