# Анализ пути к полной поддержке машины

Дата: 27.11.2026. Оракул: `C:\Users\SolopiyA\projects\besm6.net`.
Документ описывает **разрывы и проверяемые срезы**, а не ожидаемую дату
готовности. Исходный C#-репозиторий не изменялся; S7 functional path не меняется.

## 1. Что в C# означает «полная машина»

В C# надо различать три контура. Их нельзя подменять друг другом в отчётах.

| Контур | Владелец | Что исполняет | Статус нашего проекта |
|---|---|---|---|
| Functional/hosted | `MachineCore.UseFunctionalExecution()`, `ExecutionLoop`, `HostedSupervisorBridge`, `ExtracodeHandler` | Guest-программу, но экстракоды подменяются C#-сервисами | Это S7: совпадение с C# получено, но не является загрузкой ОС |
| Native hardware automatic | `MachineCore.UseHardwareExecution(config)`, `HardwareProcessorModel.AutomaticExecution`, `IHardwareSupervisorIo`, `TimedSupervisorDma` | Guest-код из памяти; hosted-сервисы запрещены; устройства и прерывания работают по timestamp | Цель для D4; Guest handler и hardware contour пока не доказаны |
| Physical machine | советские корпуса, паспорта, тактовые фазы, платы | Реальная логика и память | Только планы/оценки; `C=3%` |

Важное уточнение по C#: `HardwareProcessorModel` не вызывает
`ExecuteSupervisor()` напрямую. Владелец супервизорного перехода —
`InstructionExecutor.Execute()` (`InstructionExecutor.cs:60-72`): при наличии
`Processor.Supervisor` он вызывает `ExecuteSupervisor()`, а staged hardware path
только разносит fetch/data/complete (`HardwareProcessorModel.*`,
`InstructionExecutor.Preparation.cs:124-164`). Наш план поэтому должен
переходить к **одному владельцу исполнения**, а не добавлять второй исполнятель.

## 2. Карта разрывов

| Подсистема | C# контракт | Что есть у нас | Разрыв |
|---|---|---|---|
| Исполнение | один `Processor`; `BeginInstructionFetch` → `CompleteInstruction`; fault на обеих границах | `chips/machine_core.py` — serial `execute_half` с явным подмножеством ISA | Нет staging и конвейерных границ; внешние watch/protection/control fault не входят в общий вход |
| Экстракоды/супервизор | `SupervisorControl.EnterExtracode/EnterExternal/EnterInternal`; `0x140+op`, `0x170`, `0x171`, `0x141`, `0x140`; M14/M23/M26/M27; `IJ 2/3` | `supervisor_block.py`, `interrupt_delivery.py`; W1 `native_supervisor.py` и opt-in `native_profile.py` | Default S7 по-прежнему вызывает hosted callback; native entry проверен 28 векторами, но guest handler не исполняется |
| Guest handler | после vector guest-код сам обрабатывает `*50..*76` | Синтетическая `xta` в D4-тесте; W0 B нашёл похожие слова в поздней памяти и на ленте, но на старте векторы нули | Нельзя выдавать Python- или host-обработчик за гостевой; реальный guest-путь не доказан |
| Устройства/УВУ | `SupervisorIoController`, `IHardwareSupervisorIo`, DMA через `MramMemoryPort`, `PendingExternalInterrupts` | `uvu_block.py`, `uvu_transfer.py`, `uvu_adapter.py`; W1 `native_io_bridge.py` latch `0x141` и проверяет M17.0x400 на доставке | Нет guest re-entry и паспортного device route; `physIo/MapDrumToDisk` явно отклоняется |
| Первый bootstrap `*70` | `MonsysBootstrapper.Boot`: mount 24, `MapDrumToDisk(17,24)`, слова `1032..1043`/`1536..1544`, старт `K=1032` | `tests/test_d4_monsys_first_e70.py` фиксиляет слова, трассу, M14=`3002` и отказ адаптера | Нет реального guest-пути и переноса эталонного сектора; `hardwareOsBootProven=false` |
| Память | 48 бит данных + control биты 49/48; BRZ/BRS, RP/RZ, page 0, защита, DMA в обход CPU-буферов | `memory_block.py` 32K×50; W1 `physical_memory_bridge.py` с RAW50 policy, BRZ/BRS и DMA bypass | Timing/refresh/арбитраж и перенос guest-образа не замкнуты |
| Timing/железо | `MachineJobConfiguration` без `Timing` в hardware — ошибка; паспортные задержки обязательны | `timing.py`, `netlist_report.py`, BOM; ns = `null` | Нет pinout/timing паспортов, плат и измерений |

## 3. Порядок работ и критерии выхода

### Шаг 0. Сохранить базовый гейт

Не трогать default S7 path. Фиксировать:

- точный S7: `step=1365277 halted=True unhandled=()`, `memory_diffs=0`,
  `PY 2502 CS 2502 equal=True`;
- полный `unittest discover` зелёный;
- все новые режимы — opt-in или отдельный native profile.

### Шаг 1. Один супервизорный владелец в native profile

Перенести в общий execution contour контракт `SupervisorControl`:

1. `0x28..0x3F → 0x140+op`, `0x80 → 0x170`, `0x88 → 0x171`;
2. `Enter()` очищает right/ApplyC, выставляет адресный контроль;
3. M14=EA, M26/M27, M23=captured flags; `IJ 2/3` возвращает K;
4. fault-таблицу `HardwareWatch`, `MemoryProtection`, `MemoryControl`,
   `ProcessorException` — на обеих границах `ExecuteSupervisor()` и
   `CompleteInstruction()`, с `LastStepCompleted=false`.

Критерий выхода: дифференциальные векторы C# ↔ native profile по
`K,H,A,Y,R,C,ApplyC,M[0..31],M23,M26,M27`, hosted-сервисы не вызываются.

### Шаг 2. Найти и зафиксировать реальный guest handler

Не изобретать обработчик. Нужно из реальных лент/образов MONSYS получить
слова по векторам `0x140+op`, `0x141`, `0x170/0x171`, адреса и контрольные
суммы. Если в доступных артефактах handler'ов нет — это explicit blocker,
а не повод для Python-callback.

Критерий выхода: документ с адресами, словами, SHA и картой «opcode → vector → guest
entry → return IJ», проверенный загрузкой слов в память.

### Шаг 3. Host-free путь первого `*70`

Первый bootstrap `*70 3002` требует `physIo/MapDrumToDisk(17,24)`. Нужно
определить, что в целевой машине является паспортным маршрутом drum 17 → disk
24, и либо реализовать его как device/controller route, либо оставить явный
отказ. Hosted `MapDrumToDisk` не может быть выдан за аппаратный контроллер.

Критерий выхода: E70-слово `0x80C000011081` порождает реальный device command; 256 слов
переносятся в память с проверкой SHA сектора; ни один Python/C# сервис не
вычисляет результат за гостевой обработчик.

### Шаг 4. Completion → interrupt → guest re-entry

Замкнуть: `UvuTransferEngine` finished → ready bit →
`PendingExternalInterrupts & mask` → `EnterExternal()` (`0x141`, M27) →
guest ISR → `IJ 3` → возврат в прерванную точку. Сейчас
`chips/uvu_adapter.py` уже имеет events/ready, но не подключён к runtime.

Критерий выхода: трасса содержит completion, irq, vector, guest instruction и
IJ; состояние памяти и регистров совпадает с C# на согласованных границах.
`WaitingForSignal`
и `GuestFault` не считаются `Halt`.

### Шаг 5. Перенести остальные экстракоды в guest/hardware contour

Группы владельцев из `ExtracodeHandler.cs`:

- `*50..*56` — математика: guest-подпрограммы или hardware unit, не `HostedMathService`;
- `*57`, `*70` — storage: device controller/driver;
- `*61`, `*71` — терминал/перфоратор;
- `*64` — печать;
- `*63,*65,*67,*72,*75,*76` — системные/OС-сервисы;
- `*73,*20,*21` — no-op; `*74` — fault; default — отказ.

Критерий выхода: native profile исполняет `.dub` без `HostedSupervisorBridge`; каждый
неподдержанный путь даёт явную диагностику.

### Шаг 6. Физическая память и DMA

Замкнуть 50-битное слово, control-биты, BRZ oldest-first под текущим RP, BRS
refill/invalidate, RP/RZ import, page 0, защиту, само-модификацию и DMA в обход
CPU-буферов. Для DRAM обязательны RAS/CAS, refresh и арбитраж.

Критерий выхода: дифференциальные тесты на границах банков, срезов, control bits и
self-modification; C# `MappedMemoryBackend` как oracle.

### Шаг 7. Приёмка загрузки ОС

Приёмка — не «лента исполнялась», а:

1. воспроизводимая начальная загрузка bootstrap-слов;
2. guest dispatch MONSYS из vector'ов в native hardware contour;
3. выполненное задание и проверенный вывод;
4. проверенное состояние tape/drum/disk;
5. машина работоспособна после задания.

Только после этого `hardwareOsBootProven` может быть пересмотрен.

### Шаг 8. Timing и железо

Паспорта, pinout, fan-out, setup/hold, tPLH/tPHL, refresh, clock distribution,
BOM из netlist, платы и измерения. Без первичных паспортов ns-задержки остаются
`unknown`, а частота — неподтверждённой.

## 4. Что нельзя делать

- Вызов `besm6_core.execute_half` из двух оболочек не даёт независимый процессор.
- Не подменять guest handler C#/Python сервисом.
- Не называть S7 functional parity hardware boot.
- Не изобретать контрольные разряды для 48-битного functional dump.
- Не повышать готовность без новых verified-результатов.

## 5. Пересчёт готовности

27.11.2026: **38.4% → 38.4%**. Новый результат — анализ и карта разрывов.
Подтверждённые доказательства: S7 gate без изменений, D4-набор **58 OK**,
targeted netlist **31 OK** после исправления тестовых путей и канонического
списка неподдерживаемых opcode, полный `discover` **1445 OK**. Guest transport,
автоматическая маршрутизация и загрузка ОС не добавлены, поэтому готовность
не повышается.

28.11.2026: **38.4% → 38.4%**. W1 добавил opt-in native ABI и 45 тестов;
полный `discover` — **1490 OK**, S7 gate сохранён побайтово. W0/W1-документы
и архивная консолидация не меняют факт: guest handler, host-free boot первого
`*70`, RAS/CAS/refresh и паспорта остаются открытыми. Процент не повышен.
