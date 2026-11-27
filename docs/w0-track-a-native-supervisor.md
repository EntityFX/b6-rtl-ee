# W0, трек A: native supervisor ABI и один владелец исполнения

Дата: 28.11.2026. Источник: C# `C:\Users\SolopiyA\projects\besm6.net` и наш
`C:\Users\SolopiyA\projects\sim`. Только research; runtime и C# не изменялись.
Session: `ses_de1336ecdffdhmPh4AVVTMpXL1`.

## 1. Контракт `SupervisorControl.cs`

| Путь:строка | Контракт |
|---|---|
| `src\Besm6.Processor\Supervisor\SupervisorControl.cs:19-21` | `SavedFlagsMask=0x73F`, `SavedRightHalf=0x100`, `SavedNextInstruction=0x200` |
| там же `:43-46` | `IsSupervisor = Mode != Mathematical`; `ArithmeticStopBlocked=true`, `PanelStopEnabled=true` — host-panel config, не guest M17 |
| там же `:49-60` | `ResetCpu()`: M23/M26/M27/GRP=0, `Status=0x40F`, `Mode=Interrupt`, invert L/R store control; память/RP/RZ/IO сохраняются |
| там же `:62-78` | `Status` применяется к memory control; `Mode` допустим `Extracode|Interrupt`, setting также задаёт `memory.Supervisor` |
| там же `:80-119` | M0=0, M1..M15 обычные; supervisor-only: M16=C, M17=`value & KnownMask`, M23=`value & 0x73F`, M26/M27; M28/M29 write-only comparison addresses, M28 arms delay=5, M29 arms operand watch |
| там же `:127-145` | `CheckInstructionAccess`: signal `1<<11` после delay; `CheckOperandAccess`: read `1<<15`, write `1<<16`, адрес 0 исключён; `CompletedInstruction()` уменьшает delay |
| там же `:157-171` | `EnterExtracode`: `0x28..0x3F → 0x140+op`, `0x80→0x170`, `0x88→0x171`; `M23=CaptureFlags()&~(0x100|0x30)`, `M26=returnWord&0x7FFF`, `M14=EA&0x7FFF` |
| там же `:173-178` | `EnterExternal`: `M23=CaptureFlags()`, `M27=K&0x7FFF`, vector `0x141`, mode Interrupt |
| там же `:181-203` | `LatchInternalCause` ORит cause в GRP; `AcceptInternalInterrupt`: arithmetic=`signal&(3<<21)`, control=`signal&((1<<20)|(1<<14))`; halt только по stop-битам; `EnterInternal`: `M23=(CaptureFlags()&~0x300)|(savedFlags&0x330)`, `M27=returnWord`, vector `0x140` |
| там же `:205-215` | `ReturnFromInterrupt`: требует supervisor; `Status` восстанавливает только `0x403`; `Mode=(M23>>2)&3`; `K=selector==2 ? M26 : selector==3 ? M27 : 0`; `H=M23&0x100`; `ApplyC=M23&0x10` |
| там же `:271-281` | `CaptureFlags=(Status&0x403)|((Mode&3)<<2)|ApplyC*0x10|H*0x100`; `Enter`: `Status|=0x403`, `Mode=mode`, `K=vector`, `H=false`, `ApplyC=false`; A/Y/R/C не трогаются |
| `src\Besm6.Architecture\State\ControlUnitStatus.cs:24-25` | `KnownMask=0xC1F`, `AddressControlMask=0x403` |
| `src\Besm6.Architecture\Supervisor\SupervisorMode.cs:5` | `Mathematical=0`, `Extracode=1`, `Interrupt=2` |

## 2. Есть и нет в наших execution-блоках

| Путь | Есть | Разрыв |
|---|---|---|
| `chips\supervisor_block.py` | watch/stop/M23: `:29-48`, `capture_flags` `:202-204`, `reference_saved` `:207-216`, vectors `:226-235`, `reset_cpu` `:326-338`, `enter_extracode` `:458-471`, `enter_external` `:473-480`, `enter_internal` `:482-491`, `return_from_interrupt` `:499-515` | Нет владельца K/H/ApplyC/M14: block возвращает `CpuTransfer`, применяет caller. `enter_external(current_k)` принимает K аргументом. Нет guest-исполнения и fault-контура Execution |
| `chips\interrupt_delivery.py` | один арбитр: `peek` перед `take`, отказ до мутаций `:238-243,293-302`; `deliver_signal` только `0x140` `:326-331`; общий bank GRP/IRQ_MASK `:202-224` | `0x141` явно не поддерживается; K/H/ApplyC не пишутся |
| `chips\guest_handler_harness.py` | opt-in ABI: `ij`-stub `:250-259`, `apply_transfer` `:261-291`, delivery `:293-356`, run-кейсы `:448-585` | Синтетический guest; `hardwareOsBootProven=False`; `apply_transfer` очищает M14 для non-extracode, чего C# не делает |
| `chips\machine_core.py` | serial execution; `ij` через `supervisor.return_from_interrupt(reg)` `:586-594`; применение `CpuTransfer` `:665-669`; hosted extracode `:624-649` | Нет native supervisor entry; faults не идут в `accept_internal_interrupt`; нет `LastStepCompleted=false`/`CancelInstructionTrace`; external `0x141` не доставлен |

## 3. Точка hosted-подмены и минимальный opt-in native profile

| Путь:строка | Факт |
|---|---|
| `chips\machine_core.py:624-625` | Extracode-ветка для `*61,*63,*64,*65,*67,*72,*74,*75,*76,*50..*56,*70` |
| там же `:626-627` | Без `self.extracode` — `UnsupportedInstruction("hosted service is not attached")` |
| там же `:629-643` | Пишет M14=EA, `flush_buffered_writes()`, `uvu_block.observe(...)` |
| там же `:644` | **Hosted callback:** `jump = self.extracode(name, eff, self)` — подмена гостевого обработчика сервисом |
| `HostedSupervisorBridge.cs:65-72` | C# hosted path после `LastStepCompleted` вызывает `ReturnFromInterrupt(2)`, затем `services.Handle(call)`; native profile не должен повторять этот путь |

Минимальные изменения через интегратора:

1. В `machine_core.py:76-98` добавить `native_supervisor=None` / `native_profile=None`;
   default `BlockMachine()` оставить прежним.
2. В ветке `:624-649` перед `self.extracode(...)` добавить native-ветку:
   `NativeSupervisor.enter_extracode(opcode, eff, return_word)` → `CpuTransfer`;
   не вызывать `self.extracode`, `services.Handle`, Python/C# math.
3. Применять transfer через существующий путь `:665-669`; M14 — только из
   `CpuTransfer.extracode_address`. `ij` использует существующий
   `return_from_interrupt`, новый интерпретатор возврата не создавать.
4. Fault wiring: в `machine_core.py:289-325` и fetch-границе вместо
   `MappingError` формировать fault-descriptor → `accept_internal_interrupt(...)`
   → `CpuTransfer`; default-ветка `MappingError`不变.
5. Gate: S7 `step=1365277`, `memory_diffs=0`, `2502/2502`.

## 4. Fault-таблица и сверка

Источник: `InstructionExecutor.Supervisor.cs:36-41,51-103`; вторая граница —
`InstructionExecutor.Preparation.cs:124-165`.

| Исключение / access | signal | return word | saved flags | Наша реализация |
|---|---:|---:|---:|---|
| HardwareWatch, command `1<<11` | `1<<11` | left `start`, right `start+1` | right `0x200`, left `0x300` | `supervisor_block.py:83-96` совпадает; runtime-доставки нет |
| HardwareWatch, operand read/write | read `1<<15`, write `1<<16` | right `start+1`, left `start` | right `0x300`, left `0x200` | `supervisor_block.py:420-432` совпадает; boundary не подключена |
| MemoryProtection, command | `1<<13` | left `start`, right `start+1` | right `0x200`, left `0x300` | `protection.py:370-381` совпадает |
| MemoryProtection, operand | `(1<<19)|(page<<4)` | left `start`, right `start+1` | right `0x300`, left `0x200` | `protection.py:356-368` совпадает; `machine_core.py:299,313` бросает `MappingError`, не fault |
| MemoryControl, command | `1<<14` | left `start`, right `start+1` | right `0`, left `0x100` | только классификация cause: `error_control.py:55`, `interrupt_delivery.py:68` |
| MemoryControl, operand | `(1<<20)|detail` | left `start`, right `start+1` | right `0`, left `0x100` | `[unknown]` в native runtime |
| ProcessorException illegal/division/overflow | `1<<12`, `7<<20`, `3<<20` | left `start`, right `start+1` | right `0`, left `0x100` | `protection.py:383-394`, `error_control.py:177-207`; единой delivery нет |
| Общая граница fault | `CancelInstructionTrace()`, `LastStepCompleted=false`, `AcceptInternalInterrupt(...)` | — | — | В `BlockMachine` аналог `[unknown]` |

C# testgrounding:
`tests\Besm6.Processor.Tests\SupervisorProcessorTests.cs:117-142,152-195,232-245,252-267,282-300,336-348`,
`MachineBookVectorTests.cs:178-183`.

## 5. 23 differential-вектора

Обозначения: `S/M/A/H` — начальные M17/mode/ApplyC/right half; `RW` — return word;
`RF` — fault saved flags. На entry всегда `H=0`, `ApplyC=0`, `M17'=S|0x403`,
A/Y/R/C сохраняются. M23: external — `Capture`, extracode — `Capture&~0x130`,
internal — `(Capture&~0x300)|(RF&0x330)`. Значения аналитические по указанному
коду, авто-прогон в этой сессии не выполнялся.

| # | Вход | Причина / RF | Ожидаемый entry |
|---|---|---|---|
| E1 | ec `0x28`, `S=0x81C M=2 A=0 H=0`, `RW=9 EA=130` | — | `K=0x168`, `M23=0x008`, `M17'=0xC1F`, `M26=9`, `M14=130` |
| E2 | ec `0x28`, `S=0x81C M=2 A=0 H=1`, `RW=9 EA=130` | — | `K=0x168`, `M23=0x008`, `M17'=0xC1F`, `M26=9`, `M14=130` |
| E3 | ec `0x3F`, `S=0x81C M=2 A=0 H=0`, `RW=9 EA=130` | — | `K=0x17F`, `M23=0x008`, `M17'=0xC1F`, `M26=9` |
| E4 | ec `0x80`, `S=0x81C M=2 A=0 H=0`, `RW=9 EA=130` | — | `K=0x170`, `M23=0x008`, `M17'=0xC1F`, `M26=9` |
| E5 | ec `0x88`, `S=0x81C M=2 A=0 H=1`, `RW=9 EA=130` | — | `K=0x171`, `M23=0x008`, `M17'=0xC1F`, `M26=9` |
| E6 | ec `0x28`, `S=0x40F M=2 A=1 H=1`, `RW=9 EA=128` | — | `K=0x168`, `M23=0x40B`, `M17'=0x40F`, `M26=9`, `M14=128` |
| E7 | STOP, panel-disabled, synthetic `0x33`, `S=0 M=2 A=0 H=0`, `RW=8 EA=123` | — | `K=0x173`, `M23=0x008`, `M17'=0x403`, `M26=8` |
| E8 | STOP, mathematical, synthetic `0x33`, `S=0 M=0 A=0 H=0`, `RW=8 EA=123` | — | `K=0x173`, `M23=0x000`, `M17'=0x403`, `M26=8` |
| X1 | external, `S=0x81C M=0 A=1 H=1`, `curK=668` | — | C#: `K=0x141`, `M23=0x110`, `M27=668`; Python: `UnsupportedDelivery` без мутации |
| X2 | external, `S=0x40F M=2 A=0 H=0`, `curK=8192` | — | C#: `K=0x141`, `M23=0x40B`, `M27=8192`; Python: отказ |
| I1 | internal, `S=0x403 M=1 A=1 H=1`, `RW=668`, blocked | `1<<20`, `RF=0x030` | `K=0x140`, `M23=0x437`, `M27=668` |
| I2 | internal, `S=0x403 M=1 A=1 H=0`, `RW=668`, blocked | `1<<20`, `RF=0x330` | `K=0x140`, `M23=0x737`, `M27=668` |
| I3 | operand protection left, `RW=1025` | `(1<<19)|(32<<4)`, `RF=0x200` | `K=0x140`, `M23=0x200`, `M27=1025` |
| I4 | operand protection right, `RW=1025` | `(1<<19)|(32<<4)`, `RF=0x300` | `K=0x140`, `M23=0x300`, `M27=1025` |
| I5 | command watch right, `RW=11` | `1<<11`, `RF=0x200` | `K=0x140`, `M23=0x60B`, `M27=11` |
| I6 | operand watch read left, `RW=8` | `1<<15`, `RF=0x200` | `K=0x140`, `M23=0x60B`, `M27=8` |
| I7 | instruction protection left, `RW=0` | `1<<13`, `RF=0x300` | `K=0x140`, `M23=0x703`, `M27=0` |
| I8 | illegal instruction left, `RW=8` | `1<<12`, `RF=0x100` | `K=0x140`, `M23=0x100`, `M27=8` |
| I9 | memory control command left, `RW=8` | `1<<14`, `RF=0x100` | `K=0x140`, `M23=0x503`, `M27=8` |
| I10 | division by zero left, `RW=8` | `7<<20`, `RF=0x100` | `K=0x140`, `M23=0x100`, `M27=8` |
| I11 | arithmetic overflow mixed, `RW=9`, unblocked | `3<<20`, `RF=0x330` | `K=0x140`, `M23=0x338`, `M27=9`; при blocked — `SupervisorHalt` |
| I12 | arithmetic overflow right, `RW=8` | `3<<20`, `RF=0` | `K=0x140`, `M23=0x000`, `M27=8` |
| N1 | STOP, panel-disabled, POK=1, `S=0x008` | — | **нет входа**: `K=8`, `H=1`, M23/M26/M27/M17 без мутации |

Расхождение, отменное агентом: C# external/internal оставляют M14, а
`guest_handler_harness.apply_transfer` очищает его. Это нужно решить в native
profile явно, не перенося поведение harness как паспорт.

## 6. Владение реализацией

Исключительная собственность Supervisor-агента:

- `chips\native_supervisor.py`;
- `tests\test_native_supervisor_abi.py`;
- при необходимости `chips\supervisor_block.py`, `chips\interrupt_delivery.py`.

Не трогает: `machine_core.py`, `native_profile.py`, device/memory-файлы, C# repo,
`harness\besm6_core.py`, `tools\CSharpBridge`.

Замороженные интерфейсы:

```text
NativeSupervisor.enter_extracode(opcode, ea, return_word) -> CpuTransfer
NativeSupervisor.enter_external(current_k) -> CpuTransfer
NativeSupervisor.enter_internal(signal, return_word, saved_flags) -> CpuTransfer
NativeSupervisor.return_from_interrupt(reg) -> CpuTransfer
```

## 7. Пересчёт готовности

28.11.2026: **38.4% → 38.4%**. W0-исследование дало контракт и 23 вектора, но
не добавилоVerified-прогона или реализации. Готовность не повышается.
