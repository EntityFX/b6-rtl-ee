# W0, трек C: E70 → device completion → IRQ → guest re-entry

Дата: 28.11.2026. Источник: C# `C:\Users\SolopiyA\projects\besm6.net` и наш
`C:\Users\SolopiyA\projects\sim`. Только research;runtime и C# не изменялись.
Session: `ses_de1336ec2ffe0rRjLjsjUMPewW`.

## 1. Эталонная цепочка в C#

Hosted-часть — только oracle, не целевой тракт:

| Шаг | Класс.метод | Путь:строка | Действие |
|---|---|---|---|
| 1 | `MonsysBootstrapper.Boot` | `src\Besm6.Runtime\Loading\MonsysBootstrapper.cs:39` | mount unit 24, `MapDrumToDisk(17,24)` |
| 2 | `ExtracodeHandler.Handle`, `case E70` | `src\Besm6.Runtime\Extracodes\ExtracodeHandler.cs:95-97` | `E70=56`; hosted dispatch |
| 3 | `HostedStorageService.E70` | `src\Besm6.Runtime\Extracodes\HostedStorageService.Transfers.cs:11-119` | decode, physIo-ветка 72-107 |
| 4 | `TapeImage` | `src\Besm6.Runtime\Devices\TapeImage.cs:73-90` | `word_idx = 1024*zone + 256*sector` |
| 5 | `HostedSupervisorBridge` | `src\Besm6.Runtime\Execution\HostedSupervisorBridge.cs:25-29,32-75` | hosted-статус поднимает IRQ; не device controller |

Аппаратный контур, который нужно воспроизвести:

| Шаг | Класс.метод | Путь:строка | Сигнал |
|---|---|---|---|
| 6 | `SupervisorIoController` | `src\Besm6.Runtime\Devices\SupervisorIoController.cs:21-34` | `PeripheralInterrupt=1<<36`, `Drum1Free=1<<45`, `Drum2Free=1<<44`, `TimerInterrupt=1<<39`; `PendingExternalInterrupts=_interrupts & ExternalInterruptMask` (`:46`) |
| 7 | `ReadRegister`/`WriteRegister` | там же `:99-109` | REG31 = `_interrupts`, REG30 = mask, запись REG31 — ack |
| 8 | `WriteDevice` → `TransferDrum`/`BeginTransfer` | `SupervisorIoController.Exchange.cs:242-282`, `:162-197` | порты 1/2/3/4 (барабан), 19/20/24/25/28 (диск) |
| 9 | `ScheduleIo` | `SupervisorIoController.Calendar.cs:76-98` | `UseHardwareTiming` `:39-47`; `TransferMedia` в `.Memory.cs:8-31` |
| 10 | `TimedSupervisorDma.Transfer` → `Returned()` | `src\Besm6.Runtime\Devices\TimedSupervisorDma.cs:25-74`, `:47-55` | пословный DMA; `remaining==0` ⇒ `completed()` |
| 11 | `RaiseInterrupts(ready)` → `NotifyInterrupts()` | `Exchange.cs:193,278`; `SupervisorIoController.cs:177-182` | готовность → peripheral interrupt |
| 12 | опрос CPU | `InstructionExecutor.Supervisor.cs:19-21`, `InstructionExecutor.Preparation.cs:57-60` | pending IRQ и не заблокирован `M17 & 0x400` → `EnterExternal()` |
| 13 | `SupervisorControl.EnterExternal` | `SupervisorControl.cs:173-178` | вектор `0x141`, `M27=K`, `M23=CaptureFlags()` |
| 14 | `ReturnFromInterrupt` | там же `:205-215` | `IJ 3` → `M27` → возврат в K |
| 15 | `EnterExtracode` | там же `:157-171` | `*70` → `0x140+0x38 = 0x178` (`0o570`) |

Владелец исполнения: `MachineCore.cs:209` передаёт no-op `externalInterruptChanged`;
координация аренды CPU — `ProcessorExecutionOwnership.cs:14-57`, lease —
`HardwareProcessorModel.MemoryExecution.cs:39` и `HardwareProcessorModel.Execution.cs:282`.

## 2. Первое E70-слово

`0x80C000011081`:

| Поле | Значение |
|---|---|
| `sectIo` | 1 (bit 47) |
| `seek` | 0 (bit 40) |
| `read` | 1 (bit 39) |
| `physIo` | 1 (bit 38) |
| `rawSect` | 0 (bit 35) |
| `unit` | 17 decimal = `021` octal (bits 12-17) |
| `tract` | 1 |
| `sector` | 2 |
| `paragraph` | 0 |
| `page` | 0 |
| `mem` | 0 |
| `words` | 256 |

## 3. Что уже есть и чего не хватает

| Модуль | Есть | Разрыв |
|---|---|---|
| `chips\uvu_adapter.py:167-187` | decode E70, `begin_e70`, отказ mapped-route | нет host-free обработки `physIo` (`:178-181`) |
| `chips\uvu_transfer.py:370-384,386-408` | пословный DMA, `_complete()` поднимает ready и вызывает `_notify()` | ready не превращается в IRQ/вектор |
| `chips\hardware_io_path.py:338-348` | фиксирует `ready_after` в записях | только observer, без последствий |
| `chips\interrupt_controller.py`, `interrupt_delivery.py:238-243,282-302` | арбитраж, `peek` → `take` | `0x141` отвергается до ack; refusal не должен терять запрос |
| `chips\guest_handler_harness.py:91-125,358-389` | ABI harness, кодирование `IJ` | внешний путь ожидает отказа |

Отсутствующий callback:

```text
on_transfer_complete(transfer)
  → latch_irq(vector=0x141, return_word=K, saved_flags)
  → gate !(M17 & 0x400)
  → ack через REG31
  → NativeSupervisor.enter_external(current_k)
  → guest ISR → IJ 3 → return_from_interrupt(3)
```

Сейчас этой цепочки в runtime нет.

## 4. host-free route для `physIo/MapDrumToDisk(17,24)`

1. E70 исполняет **гость** по вектору `0x178`. Python/C# не вычисляет обмен
   за гостевой обработчик.
2. Замена 17 → 24 в C# — политика hosted service
   (`HostedStorageService.cs:15-22`). Аппаратный регистр remap в доступных
   артефактах не найден — `[unknown]`.
3. Наш контур должен реализовать порты 1/2/3/4/19/20/24/25/28/30/31,
   DMA, ready и IRQ; `HostedStorageService` не вызывается.
4. Геометрия oracle: 1024-словные зоны, смещение `1024*zone + 256*sector`
   (zone 1/sector 2 = 1536 слов = 9216 байт). Наш `UvuTransferEngine` использует
   `ZONE_WORDS=1032` (`chips\uvu_transfer.py:26`). Отождествлять эти геометрии
   нельзя без явного преобразования.
5. Verify-oracle: memory SHA `86d11842…5c71`, disk unit 24 SHA
   `e26a2036…118b`, sector SHA `71dbe8b7…3699`, `K=0o2010`. Соответствие
   guest-сектора физическому индексу при remap — `[unknown]` без слов ISR.

## 5. Ожидаемые события для `0x80C000011081`

| Событие | Сейчас | host-free контракт |
|---|---|---|
| `begin_e70` | `UvuAdapterError: physIo/MapDrumToDisk ... not modelled`, память не изменена | приём E70 гостевым кодом, без host service |
| Планирование 256 слов | нет | канал выбран, pending создан, media прочитана/записана |
| Ready | поднимается битом канала | ready + бит 36 `PeripheralInterrupt` |
| Latch IRQ | явный отказ `0x141` | вектор `0x141`, `M27=K`, `M23=flags`, ack REG31 |
| Вход в ISR | `[unknown]` | слова по `0x141` исполняет гость |
| `IJ 3` | `[unknown]` | `M27` → возврат в точку после E70 |
| Наблюдаемые состояния | — | A/Y/R/C/ApplyC/M/K/H, память, порты, носитель, готовность после задания |

Hosted `E70` и functional journal не являются доказательством hardware boot.

## 6. Владение реализацией

| Агент | Исключительная собственность | Не трогает |
|---|---|---|
| A Supervisor | `chips\native_supervisor.py`, `tests\test_native_supervisor_abi.py`; при необходимости `supervisor_block.py`, `interrupt_delivery.py` | `machine_core.py`, device/memory |
| B Guest image | `docs\monsys-guest-handler-map.md`, `chips\guest_image.py` только если слова найдены | runtime, device/memory/supervisor |
| C Device/IRQ | `chips\native_io_bridge.py`, `chips\uvu_adapter.py`, `tests\test_native_io_bridge.py` | `machine_core.py`, supervisor/memory |
| D Memory/DMA | `chips\physical_memory_bridge.py`, `tests\test_physical_memory_bridge.py`; при необходимости `memory_block.py`, `pipeline_block.py` | `machine_core.py`, supervisor/device |
| Интегратор | `chips\native_profile.py`, `machine_core.py`, `tests\test_native_integration.py`, docs | C# repo, `harness\besm6_core.py`, `tools\CSharpBridge` |

## 7. Пересчёт готовности

28.11.2026: **38.4% → 38.4%**. Трек C уточнил контракт и выявил отсутствующий
IRQ-callback, но не добавил реализованного host-free обмена или boot-доказательства.
Файлы runtime/C# не изменялись.
