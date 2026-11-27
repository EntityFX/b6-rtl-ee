# W0, трек D: физическая память, BRZ/BRS, DMA и timing

Дата: 28.11.2026. Источник: C# `C:\Users\SolopiyA\projects\besm6.net` и наш
`C:\Users\SolopiyA\projects\sim`. Только research; runtime и C# не изменялись.
Session: `ses_de1336ebfffefCVKxmGjWbxxjw`.

## 1. 48-битный functional dump и физическое 50-битное слово

### 1.1. Что теряется

| Аспект | Факт | Путь:строка |
|---|---|---|
| Физическое слово | 48 информационных бит + 2 контрольных; в коде биты 49 и 48 | `src\Besm6.Architecture\Memory\MemoryWord50.cs:7-18` |
| PKL/PKP | `left = popcount(data >> 24) & 1`; `right = 1 ^ (popcount(data & 0xFFFFFF) & 1)`; XOR с инверсиями; укладка в биты 49/48 | там же `:28-39` |
| Инверсии | `false/false` — команда, `true/true` — число, смешанные — bad operand control | там же `:28-31` |
| Проверка команды | чётность левой половины + control == 0; правой == 1 | там же `:41-43` |
| Проверка операнда | `popcount(raw50) & 1 == 1` | там же `:45` |
| Raw-конструктор | сохраняет любые биты 49/48; отвергает только `raw > Mask50` | там же `:20-26` |

Из 48-битного payload нельзя однозначно восстановить два контрольных бита:
существует четыре комбинации, и проверки команды/операнда зависят от выбранной
политики. «Додумывать» биты 49/48 из functional dump запрещено.

### 1.2. Где C# задаёт raw50 явно

| Источник | Что задаётся | Путь:строка |
|---|---|---|
| `MachineJobConfiguration` | `MemoryWords[].Raw50`, panel, адрес; единственный найденный raw50-import | `src\Besm6.Runtime\Loading\MachineJobConfiguration.cs:15-16,25,71-77,84-86,94-99` |
| Инициализация MRAM | все слова `Form(0,true,true)`, panel 1..7 `Form(0,false,false)` | `src\Besm6.Processor\Memory\MappedMemoryBackend.cs:43-53` |
| SIMH disk image | tag `1` → команда, tag `2` → число | `src\Besm6.Runtime\Devices\SupervisorIoController.Exchange.cs:27-45` |
| Scratch disk/drum | `Form(...,true,true)` для служебных слов | там же `:53-74,86-92` |
| `PhysicalMemory.Store` | `WriteRaw(addr, Form(data,invertLeft,invertRight))` | `src\Besm6.Processor\Memory\PhysicalMemory.cs:56-65` |

### 1.3. Что экспортирует `sim`

| Артефакт | Формат / ограничение | Путь:строка |
|---|---|---|
| `initial-memory.bin` | `word48-be6`, control-биты не попадают | `tools\CSharpBridge\Program.cs:57-67` |
| `media-*.bin` | `word48-be6` | там же `:70-79` |
| `fixture.json` | `physicalControlBits = "absent-in-functional-memory-do-not-invent"`, `hardwareOsBootProven=false` | там же `:81-90` |
| `RunOutput` | 6 байт/слово, hash только по 48 битам | `src\Besm6.Cli\RunOutput.cs:35-41,56-75` |

### 1.4. Корректная процедура импорта/экспорта

Должны быть три раздельных режима, смешивать которые нельзя:

1. `functional-48` — upper 2 бита — placeholders, `physical_control_bits_present=False`,
   `loaded-not-executed`;
2. `raw50-explicit` — адрес/panel/диапазон проверяются, raw сохраняется как есть;
3. `derived-by-declared-PKL-PKP` — control computed по объявленной инверсии.

Если manifest содержит не то значение `physicalControlBits`, импорт обязан
отказать (`tools\csharp_fixture.py:63-70`). Сейчас `chips\machine_core.py:305-325`
просто маскирует запись до 50 бит и не задаёт политику `Form` — это существенный gap.

## 2. Контракт `MappedMemoryBackend` и наши расхождения

### 2.1. C#-контракт

| Элемент | Поведение | Путь:строка |
|---|---|---|
| Ёмкости | BRZ=8, BRS=4, panel=8 | `MappedMemoryBackend.cs:15-18` |
| Инициализация | 32K `Form(0,true,true)`; panel 1..7 `Form(0,false,false)` | там же `:43-53` |
| Panel | только 1..7; вне диапазона — exception | там же `:79-80,236-239` |
| Operand read | zero → `Word48.Zero`; panel → check; BRZ hit/touch; miss → physical raw50; control-check | там же `:82-94` |
| Operand write | zero игнорируется; panel — oldest-first publication; обычная запись в BRZ `Form(...,invert flags)`; full → `FlushOldest` | там же `:96-115` |
| Instruction fetch | `ResolveInstruction`; BRS hit/touch; control-check выбранной половины; fault содержит физический адрес и source | там же `:117-142` |
| Publication | oldest = `Count-1`; translation под текущим RP; `WriteRaw`; remove | там же `:204-212` |
| Host barrier | `SetPhysicalPage`/`ImportAssignmentGroup`: invalidate → flush → изменить RP | там же `:150-166` |
| `StoreCommand` | flush всех old alias → `ReplacePhysicalFromHost(...,Form(word,false,false))` | там же `:168-181` |
| `ReplacePhysicalFromHost` | invalidate hardware → WriteRaw → удалить записи и из BRZ, и из BRS | там же `:225-234` |
| Hardware lease | epoch/slot/version, заморозка физической цели; control-check на complete | `MappedMemoryBackend.Hardware.cs:7-15,19-46,48-64,66-129,131-148` |
| Page/RZ/RP | page 0 command closed; addr 0 operand = zero **до** RP/RZ; panel-exemption только supervisor && 1..7; RZ проверяется до RP | `PageAssignment.cs:130-169` |
| Банки | `GetBank=address&7`, `GetBankOffset=address>>3`; 32768 — exception, без wrap | `PhysicalMemory.cs:67-89` |

### 2.2. Наши расхождения

| Тема | Наш код | Оценка |
|---|---|---|
| 32K×50 и RP/RZ | `FoldedRU5Memory` хранит 50 бит (`candidate_models.py:115-143`), `PageMap` — RP/RZ (`memory_block.py:118-182`) | геометрия есть, signal/timing нет |
| BRZ 8 записей | `pipeline_block.py:328-352,379-408` — 8 слотов, recency, version, oldest publication | близко |
| BRS 4 записи | `memory_buffers.py:1-13,35-45` — только ячейки без tag/recency/invalidate | расхождение |
| Zero operand | `machine_core.py:292-294` — addr 0; `pipeline_block.py:334` ловит и 32768 | частичное расхождение |
| Panel 1..7 | в `machine_core.py`/`memory_block.py` не найдено | отсутствует |
| Control bits при записи | `machine_core.py:314` — `value & ((1<<50)-1)` без `Form` | существенный gap |
| Store buffer ownership | есть `pipeline_block.BRZ` и `memory_block.StoreBuffer`; machine использует BRZ | выбрать одного владельца |
| Момент фиксации цели | C#: host — под текущим RP, timed — при capture; наш `pipeline_block.py:348` фиксирует при enqueue | семантика смешана |
| Invalidate BRS после self-modification | в `flush_oldest()` нет | расхождение |
| RP/RZ import | `set_page/set_protected` есть, group-import/барьера нет | расхождение |
| AssignmentBlocked/Supervisor | `memory_block.py:309-319` всегда применяет RP/RZ | расхождение |
| Hardware lease | slot+version есть, epoch и invalidate-связи нет | частично |

## 3. Hardware DMA и timing

### 3.1. C# hardware contour

| Компонент | Моделирует | Явно не утверждает | Путь:строка |
|---|---|---|---|
| `MramPortConfiguration` | bank cycle, read latency, write visibility, FIFO per bank | «logical approximations, not electrical priority» | `Timing\Memory\MramMemoryPort.cs:7-18` |
| `MramMemoryPort` | общий PhysicalMemory, 8 FIFO, время видимости записи, cancel | нет buffer ownership, mapping, parity, CPU deadlines | там же `:32-37,57-70,72-83,99-121,136-169` |
| `MramReadTiming` | минимум 2000 ns, latency 900 ns; `DataReady` и `BankAvailable` различаются | нет queue/arbitration/write visibility/CPU integration | `Timing\Memory\MramReadTiming.cs:7-21,32-47,49-71` |
| `HardwareBufferedMemory` | timed BRZ/BRS bridge, oldest writeback, invalidate | не parallel cache, не guest arithmetic | `Modeling\HardwareBufferedMemory.cs:21-25,64-83,85-125,127-142` |
| `HardwareTimeline` | ns-календарь, токены, cancel, boundary | не host clock | `Timing\Calendar\HardwareTimeline.cs:5-42,48-82,98-140` |
| `SupervisorIoHardwareTiming` | `DmaIssueInterval=0` — burst | durations caller-selected | `Timing\Devices\SupervisorIoHardwareTiming.cs:5-31` |
| `TimedSupervisorDma` | физические адреса, raw50, общий MRAM FIFO | **no RP/RZ, no CPU buffer flush, no parity conversion** | `Devices\TimedSupervisorDma.cs:10-14,22-74` |

C# «hardware» — timed logical model, не вентильный/электрический DRAM
controller. RAS/CAS/refresh там тоже нет.

### 3.2. Наш contour

| Файл | Есть | Остаётся unknown |
|---|---|---|
| `chips\timing.py` | event-driven NAND, 0/1/X/Z, fanout, trace, `path_delay_ns()` | не electrical analog; нет RAS/CAS, refresh, bank calendar, DMA |
| `chips\netlist_report.py` | gates/packages/logic depth | `worst_path_ns=null`, `delay_source=unknown` |
| `chips\memory_block.py` | 32K×50, RP/RZ NAND mux, StoreBuffer |DRAM RAS/CAS/refresh, gate delays, pinout |
| `chips\memory_refresh.py` | логический arbiter: 8 banks × 64 rows, refresh every 64 ticks | `TIMING_STATUS="unknown"`, ras/cas/we и ns не заданы |
| `chips\memory_subsystem.py` | CPU/DMA FIFO через общий arbiter | `dma_read/dma_write` идут через mapping/store_buffer — **не** physical bypass |
| `chip_specs\k565ru5.json` | pinout, tCAC/tDF, питание | `full_ras_cas_ac`, `page_mode`, setup/hold — null; confidence=secondary |

### 3.3. Итог

| Вопрос | Статус |
|---|---|
| ns-календарь с `DataReady`/`BankAvailable` | C# есть, у нас нет |
| FIFO per bank + write visibility | частично |
| DMA physical bypass RP/RZ/CPU buffers | у нас **несовместимо** с C# |
| RAS/CAS/WE и refresh | blocker с обеих сторон; differential против C# невозможен |
| Паспортные AC К565РУ5 | blocker |
| Полная electrical BOM | blocker |

## 4. Минимальный набор differential-тестов

| ID | Граница | Ожидаемое observable |
|---|---|---|
| D1 | control formation | точные raw50 для data `0,1,0x1000000,0x1000001,Mask48` и всех 4 режимов инверсий |
| D2 | побитовый контроль | инверсия каждого бита 0..49 меняет валидность только соответствующей половины |
| D3 | raw range | `Mask50` принят, `1<<50` и `ulong.MaxValue` — exception |
| D4 | halves команды | command — обе половины OK; number — обе fault; mixed — ровно одна fault |
| D5 | operand control | fault source = Panel/PhysicalMemory/OperandBuffer, без мутации |
| D6 | zero operand vs page0 command | addr 0 operand — zero без RP/RZ; page 0 command — protection даже при тёплом BRS |
| D7 | panel 1..7 | 1..7 — panel только supervisor; 0/8 — не panel |
| D8 | банки/конец памяти | `GetBank(7)=7`, `GetBank(8)=0`, 32768 — exception без wrap |
| D9 | срезы 23/24, 47/48 | полный 50-bit readback, control-биты не обнуляются |
| D10 | BRZ oldest-first | 9-я запись вытесняет вторую, первая остаётся; pending 8→0 |
| D11 | alias/self-modification | alias не forward до publication; `StoreCommand` инвалидирует BRS |
| D12 | RP/RZ import | raw RP публикует под старым mapping; coordinated — после flush |
| D13 | stale lease | completion возвращает `false`, новое значение survive |
| D14 | DMA bypass | CPU BRZ/BRS snapshots неизменны, физическая ячейка обновлена raw |
| D15 | timed BRZ publication | 8-slot barrier ждёт timed publication |
| D16 | read sampling | `AtCycleStart` и `AtDataReturn` дают разные `DataReady`/`BankAvailable` |

D15/D16 — только как model-level проверки; refresh/RAS/CAS против C# —
`blocker`, а не PASS.

## 5. Владение реализацией

Дополнительно к `docs\parallel-workplan.md` трек D получает:

| Файл | Отвечает за |
|---|---|
| `chips\physical_memory_bridge.py` | raw50 in/out, control policy, zero/panel, RP/RZ import, StoreCommand, BRZ/BRS invalidation |
| `chips\memory_control_policy.py` | единственная политика `Form`/PKL/PKP/fault taxonomy |
| `chips\memory_timing_model.py` | RAS/CAS/refresh/arbiter отдельным слоем; ns только после паспорта |
| `tests\test_physical_memory_bridge.py` | D1–D14 |
| `tests\test_memory_timing_boundaries.py` | D15/D16 + явный blocker для RAS/CAS/refresh |
| `reports\d-memory-open-questions.md` | таблица unknown: `full_ras_cas_ac`, `page_mode`, setup/hold, refresh rows, BOM |

`chips\memory_block.py` и `chips\pipeline_block.py` трогаются только при
необходимости и последовательно. `machine_core.py` и `native_profile.py`
остаются за интегратором.

## 6. Пересчёт готовности

28.11.2026: **38.4% → 38.4%**. Трек D зафиксировал разрывы и blocker'ы, но не
устранил их и не добавил verified-тестов. Главные blocker'ы: нет control-bit
политики в machine path, нет panel 1..7, Python DMA не эквивалентен C# physical
DMA, RAS/CAS/refresh и паспортные AC К565РУ5 отсутствуют.
