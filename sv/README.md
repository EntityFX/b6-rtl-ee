# sv/

`sv/rtl/` — рукописный SystemVerilog RTL БЭСМ-6 под контролем версий.
Он разделён на декодер, АЛУ, адресный узел, регистры, интерфейс памяти,
управление фазами и верхний уровень. См. [`docs/systemverilog-export.md`](../docs/systemverilog-export.md),
там же логическая схема блоков и явный список подключённых/трапающих опкодов.

## Что здесь есть

- `besm6_pkg.sv` — 80 канонических кодов декодера (50 архитектурных команд) и типы управления;
- `besm6_decoder.sv` — декодер с явными `valid`/`unsupported`/`trap`/`extracode`;
- `besm6_alu.sv` — 52-битное АЛУ и флаги;
- `besm6_address_unit.sv` — M0/C/M16/C-active (историческое ApplyC; `c_active`) и эффективный адрес;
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

## Границы

Плоские gate-netlist-дампы и Python-модели удалены; текущий проверяемый контур —
рукописный RTL. RTL компилируется и симулируется в Icarus, не синтезирован,
не имеет паспортного pinout/timing и не доказывает аппаратную загрузку ОС.
Короткие срезы Dhrystone сверяются с C# по retire-трассе и памяти; полный STOP
фиксируется отдельным прогоном.

Статус: `verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.
Единой процентной готовности нет; текущая оценка — в
[`docs/effort-forecast.md`](../docs/effort-forecast.md), фактические прогоны —
в [`docs/example-regression.md`](../docs/example-regression.md).
