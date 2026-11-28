# Карта blockers полного gate-level boot БЭСМ-6

Дата: 29.11.2026. Это инженерная карта незакрытых границ, а не отчёт о
выполнении и не повышение готовности. Источники: `AGENTS.md`,
[`hardware-implementation-plan.md`](hardware-implementation-plan.md),
[`csharp-gatesim-plan.md`](csharp-gatesim-plan.md) §§8–8.5,
[`s7-boot-status.md`](s7-boot-status.md), [`monsys-bootstrap.md`](monsys-bootstrap.md),
`chips/cpu_internal_netlist.py`, `tools/GateSimCSharp/GateMachine.cs`,
`tools/GateSimCSharp/MachineNetlistReader.cs`, `chips/machine_core.py`,
`chips/memory_block.py`, `chips/decoder.py`, `chips/block_io.py`,
`chips/native_supervisor.py`.

## 1. Краткий статус

**Реализовано как gate-level slice** — шесть изолированных срезов v2
(`besm6-gate-machine-netlist-v2`, magic `BESMGATE`, version 2): четыре в
`chips/cpu_internal_netlist.py`, адресный мост в `chips/gate_address_bridge.py`
и регистровый файл в `chips/gate_register_file.py`:

| Срез | Что есть | Граница проверки |
|---|---|---|
| `adder` | NAND-сумматор → register → DFF; экспорт по умолчанию `width=4` | 8 совпавших хэшей состояний Python↔C#, 20 half-steps |
| `kh` | NAND K(15)+H(1) next-state → register → 16 DFF; `FetchUnit` — oracle | 20 half-steps Python↔C# |
| `fetch_decode` | K/H + защёлка W(24) + NAND-декод полей; 67 DFF (K15, H1, W24, opcode7, EA15, reg4, long1) | 20 half-steps; decode читает **предыдущее** W через `pre`-link |
| `memory` | NAND 32:1 приписки/защиты + 8:1 mux + 8 слов × 50 бит; 673 DFF | 20 half-steps; oracle `PageMap.translate()/is_protected()`, `FoldedRU5Memory(lanes=50)`; стресс 323 такта, 235 550 сравнений состояний |
| `address_bridge` | NAND 32:1 приписки/защиты, EA/RP/RZ/phys/prot; 223 DFF | 20 half-steps Python↔C#, 24 шага oracle; 207 pre / 223 post link |
| `register_file` | 8×50 `BRZ` + 50-битный mux чтения; 450 DFF | 20 half-steps Python↔C#, oracle `RegisterBank(IntCell)`, 401 pre / 6 mid / 450 post link |

Общее для срезов: всё хранение — в DFF-записях, NAND-граф ацикличен, фазы
`pre`/`mid`/`post` заданы явно; задержки равны нулю, топологический порядок
проверяется загрузчиком. Входные воздействия — **детерминированные синтетические
шаблоны** `step_inputs()` / `GateMachine.StepInputs()`, а не гостевые слова.
Отчёт C# `--machine-dir` явно содержит `guestExecution="none"`,
`hardwareOsBootProven=false`, `verified=false`, `timingStatus="unknown"`.
`MachineNetlistReader` допускает шесть `kind` и фиксированные ширины
(16/67/673/223/450); композитный раннер всё равно отсутствует, поэтому связь
между срезами по-прежнему возможна только через синтетические входы.

**Только функциональный / native oracle:**

- `chips/machine_core.py::BlockMachine` исполняет команды Python-кодом; `cu.decode`
  выдаёт поля, `cu.supervisor` владеет R, БАК/БРЗ и hosted-экстракоды работают в
  serial-исполнителе. `cu.microcode` и `io.interrupt` — observe-only.
- S7: `step=1365277`, `memory_diffs=0` (все 32768 слов), `PY 2502 CS 2502`,
  `hardwareOsBootProven=false`. Это функциональное совпадение Python↔внешний C#,
  **не** сравнение gate-level машины с S7.
- C# `--native-profile native --native-boot`: 13 376 911 half-steps, 1337/1337
  контрольных точек, `guestExecution="executed"` — отдельный ISA-контур
  (`NativeIsa`/`NativeMachine`), не `GateMachine`, не вентильный и не аппаратный
  boot.
- `chips/native_supervisor.py` — data-only адаптер векторов 0x140/0x141/0x170/
  0x171 с проверкой SHA-256 гостевых слов; `execute_guest()` и
  `call_host_service()` явно отказывают. Извлечённые слова имеют статус
  `extracted_not_installable`, что зафиксировано в `UNSUPPORTED`.
- `chips/block_io.py` — hosted-сервисы `*64/*50/*70/*57` и явные отказы на
  `*71`, `*76` (часть подкоманд), `*72`, `*60/*62/*66`; не контроллер УВУ и не
  гостевой обработчик.

## 2. Таблица blockers

Заголовок «отсутствующий интерфейс» означает отсутствующий интерфейс, который надо
добавить, а не уже существующий сигнал.

| Блок | текущее состояние | отсутствующий интерфейс | критерий приёмки | зависимость |
|---|---|---|---|---|
| Исполнение команд и микропоследовательность | В gate-level контуре нет исполнения: `fetch_decode` только фиксирует opcode/EA/reg/long; `GateMachine.StepHalf()` делает `Evaluate()`→`Capture()` по синтетическим входам. В `machine_core.py` команды исполняются Python-ветвями; `cu.microcode` (48-битный `UCOMMAND`, 4 стадии × 7 классов) observe-only, раскладка слова и переходы — явное допущение, без реальных стробов РПК/ПВР/СПОП/ИЗОП. | Gate-узел issue/execute/retire с входами `valid/ready/hold/clear`, реальными стробами стадий и `busy`; обобщённый link schedule вместо жёсткого «блок 0 → mid → блоки 1..N»; явный отказ на неподдержанный опкод из 80. | Каждая команда проходит gate-level path от fetch до фиксации результата; halted/unhandled/illegal дают явные события; полный 80-опкодный набор либо исполнен, либо явно помечен как неподдержанный; микропоследовательность сверена с oracle на архитектурных границах, а не только хэшом 20 тактов. | От format/reader (`MachineNetlistReader` whitelist kind), от общего register bank, от EA→memory link; `decoder.py` остаётся oracle, не вторым исполнителем. |
| Связь `fetch_decode` → `memory` | Срезы существуют отдельно; `address_bridge` проверяет ту же page-map логику, но не подключён к EA. EA(15) живёт в DFF `fetch_decode`; адрес `memory.io.a[15]` в C#/Python задаётся формулой `((step//8)%32)*1024+((step*37)&0x3ff)`. Прямой link между срезами нет. | `ea[15] → memory.addr[15]` через фазы `pre/mid`; `data[50]`, `write`, `load_addr`, `load_rz`, `clear`, плюс `ready/valid` и фиксация результата на фронте; согласование полуслов длинной команды и самомодификации. | A/Y/R/C/ApplyC/M/K/H и память совпадают с S7-эталоном на согласованных границах; обе половины слова, границы страниц/банков, запись в только что считанную команду, задержка занятого АУ без потери команды. | От microsequence (кто выдаёт `valid/write`), от register file (кто владеет EA и M), от полной памяти; требует нового composite-среза, а не изменения синтетического `step_inputs()`. |
| Полная память 32К×50 с RAS/CAS/refresh и арбитражем | `build_memory_slice()` содержит 32:1 NAND-приписку, защиту, 3-битный дешифратор и **8** слов × 50 бит в DFF. `chips/memory_block.py` использует `FoldedRU5Memory(lanes=32)` как Python-хранилище; `PageMap` владеет RP/RZ. RAS/CAS/WE, refresh, арбитраж, задержки и pinout явно перечислены в `unmodelled`. | Gate-level DRAM-контроллер: RAS/CAS/WE, счётчик refresh и арбитраж между CPU, DMA и устройствами, выходные защёлки, проверка контроля, таймауты; сохранение физической цели записи при смене РП; явная процедура физических 50-битных слов (48 данных + 2 контроля) без выдумывания разрядов для функционального 48-битного дампа. | Все 32768 адресов и 50 разрядов доступны и сверяются с C#-дампом; границы 32 страниц × 1024; refresh/DMA не портят данные и не конфликтуют с CPU; ошибки контроля/защиты дают аппаратную диагностику, а не молчаливый пропуск. | От EA link и store buffer; от паспортов К565РУ5 для частот; до паспортов можно проверять только логику и геометрию, не тайминги. |
| Register file / writeback | Изолированный `register_file` slice владеет 8×50 `BRZ` и mux чтения, но не подключён к общему реестру: остальные срезы имеют локальные DFF (`q*`, `w*`, `word*b*`, `dout*`). A/Y/R/C/ApplyC/M0–M15/K/H живут в `AddressUnit.registers` функциональной машины. `StoreBuffer` в `memory_block.py` и БРЗ в `pipeline_block.py` — Python-структуры. | Один gate-level владелец регистров: алиасы не создают хранение, `C/M16` — одна клетка, M0 — проводной ноль; writeback-арбитраж с `hold/clear`, фиксацией физической цели и publish-сигналом; BRZ hit/read-after-write. | Дифференциальное сравнение A/Y/R/C/ApplyC/M/K/H на каждом согласованном шаге; нет второго источника истины для регистра; пропуск publish не меняет результат S7; проверены edge/hold/reset и конфликтные события. | От microsequence и EA link; от полной памяти (ADR/RAW); от отсутствия hosted-барьера `flush_buffered_writes()` в целевом контуре. |
| ALU 52 бит | Срез `adder` — последовательный перенос ширины 1..52, но проверен только `width=4`. Полные операции (A/Y, логика, сдвиг, порядок, `FloatingAlu`, 52-битный NAND-сумматор в `alu_block.py`) живут в Python/других графах и в v2-раннер не входят. | Gate-level 52-битный datapath с `carry_in`/raw flags/R-режимом, узкий пошаговый тракт с `busy/ready` и сохранением контекста между half-steps; явные входы A/Y и результат в общий register file; умножение/деление/нормализация/округление либо gate-путь, либо явный отказ. | Перенос через границы срезов и тактов, обе половины слова, логические/арифметические режимы, переполнение и насыщение, округление — совпадают с oracle на граничных и псевдослучайных векторах и в полном прогоне. | От register file/writeback и microsequence; BOM/такт — после паспортов. |
| Защита / приписка / прерывания | NAND-приписка и RZ-защита есть в `memory` slice и в `PageMap`; `cu.supervisor` и `native_supervisor.py` задают вектора 0x140/0x141/0x170/0x171, PRP/PRP_MASK, `last_step_completed`, `ij 2/ij 3`. В `machine_core.py` `io.interrupt` observe-only; guest map — данные с `guest_words_installed` и SHA-проверкой. | Gate-level path для GRP/M17/M23/M26/M27/IRQ_MASK, приоритета и acknowledge, сохранения причины, возврата и генерации стробов; защита команды и операнда, привилегированные `mod`/`ext`, отказ без гостевых слов; не потеря прерывания при занятом АУ/памяти. | Все режимы и вектора воспроизводимы в gate-level контуре; return `ij 2`/`ij 3` и `last_step_completed=false` сверены с C#; защищённая страница и приписка дают одинаковый результат с S7; неподдержанные режимы — явная диагностика. | От full memory/арбитража, register bank и guest handler wiring; `native_supervisor.py` остаётся эталоном границ, а не исполнителем гостя. |
| Block I/O и гостевые обработчики экстракодов | `BlockIo` host-сервисы `*64/*50/*57/*70`; `MapDrumToDisk` — hosted mount; `uvu_transfer.py`/`uvu_adapter.py` переносят слова, но к `BlockMachine` не подключены; `UvuBlock` observe-only. В gate-level раннере I/O отсутствует полностью. | Gate-эквивалент УВУ: каналы, ready/ack, сервисные и данные слова `*64/*50/*70`, прерывания, состояния носителей; guest words для экстракодов, установленные из реального образа, без host callback; гостевой код печати/математики/обмена исполняется целевой машиной, а не Python/C#-сервисом. | MONSYS-задание до STOP и проверенный вывод с совпадением финальных носителей; `*70` unit 17→disk 24 через guest/hardware path; `*57`/`*50` не подменяются hosted-ответами; сервисы не эмулируют математику гостя. | От boot-фикстуры и guest map; от S7-эталона как внешнего comparer; требуется сохранить opt-in границу hosted-режима. |
| Boot-фикстуры | `GateMachine.StepInputs()` выдаёт формулы от `step`; загрузчика фикстуры в gate-раннере нет. C# boot — программная подготовка: 12 слов по 1032…1043, таблица 1536…1544, unit 24, drum 1, `MapDrumToDisk(17,24)`, K=1032. `BlockMachine` проходит S7 только с hosted fixture/BlockIo. | Gate-level fixture loader с фиксацией формата, SHA-256, начальных регистров/памяти/подключённых носителей и режима получения; холодный старт без host-подстановки экстракодов; явная проверка несовпадения SHA и отсутствия `*tape`/raw путей. | Воспроизводимая начальная загрузка MONSYS, выполнение задания, проверенный вывод, состояние носителей и работоспособность после задания (D4/D5); ни один произвольный префикс ленты не считается доказательством boot. | От guest handler и block I/O, от general-purpose inputs вместо `StepInputs`, от CSharpBridge как источника образов (не как исполнителя). |
| Gate-level checkpoint comparison 1337/1337 | 1337/1337 и `verified=true` относятся к `--native-profile native --native-boot` (ISA-порт `chips/machine_core.py`); gate runner сверяет лишь короткие trace state SHA (по 20 half-steps на срез) с Python reference. Общего формата чекпоинтов между `GateMachine` и `CSharpBridge` нет. | Checkpoint writer/reader для gate-edge границ: K/H/A/Y/R/C/ApplyC/M, W/EA/PR, память, вывод, носители; сравнение на тех же 1337 точках, что и native-контур, но с гейт-исполнителем; разделение `executed` и `verified`. | Полный 13 376 911 half-step gate-level прогон с 1337/1337 совпавшими checkpoint и финальными CPU/memory/output/media; расхождение локализуется по такту и блоку; S7-компаратор остаётся внешним. | От всех предыдущих блоков; от неизменного functional S7/oracle; проверка логическая, не электрическая. |
| Тайминги / pinout / BOM | Манифест v2: `physical_pinout_verified=false`, `verified=false`, `timing_status="unknown"`; оценка вентилей топологическая, zero-delay. `GateMachine` считает NAND как функцию 0/1/X/Z, `ResolveNext()` перебирает X/Z как оба значения. Исходные спецификации двойников provisory/unknown; `bom.py` и `netlist_report.py` выдают packages/глубину, но ns=`null`. | Паспортные `full_designation`, корпус, pin/polarity, питание/уровни, `tPLH/tPHL` min/typ/max, setup/hold, fan-out, recovery/removal; event-driven модель с дельта-циклами и конфликтами драйверов; BOM = ChipInstance + резерв секций + память/ROM/refresh/буферы/разъёмы, с перечислением исключённых компонентов. | Ни одно число ns/частоты не выдумано; для каждого корпуса указан источник и confidence; timing.json/slack рассчитан или явно `unknown`; BOM подготовлена из полной netlist, а не из GE/условной оценки. | Не блокирует логический gate boot, но блокирует электрическую сборку и любую claims частоты/hardware readiness; требует заморозки netlist после интеграции. |

## 3. Порядок интеграции

Строго последовательный хребет (каждый шаг меняет владельца состояния только в
одном месте):

1. **Интерфейсный каркас v2 → v3.** Расширить формат и читатель: новый `kind`,
   явные порты `data/valid/ready/hold/clear`, несколько link phases вместо
   фиксированной схемы «блок 0, mid, rest»; добавить общий checkpoint schema.
   Без этого любой новый срез всё равно не будет принят `MachineNetlistReader`.
2. **Composite `fetch_decode → memory`.** EA из DFF подаётся в адресные входы
   memory slice; W подаётся из памяти, а не из `StepInputs`; приём/передача обеих
   половин long command, самомодификация, store buffer с физической целью.
3. **Микропоследовательность и исполнение команд.** gate-level control slice
   должен реально выдавать стробы, а `cu.microcode` остаётся только oracle;
   полный 80-опкодный набор с матрицей явных отказов.
4. **Register file/writeback и 52-битный ALU.** Один владелец A/Y/R/C/ApplyC/M/K/H,
   M0 как константа, C/M16 как одна клетка; `valid/ready/busy` и перенос через
   такты/срезы.
5. **Память 32К×50 как DRAM-подсистема.** RAS/CAS/refresh/арбитраж, 32768 слов,
   контроль слов; проверка geometry сама по себе недостаточна.
6. **Защита/прерывания, УВУ и гостевые обработчики.** Вектора 0x140/0x141,
   guest words installed, реальный обмен экстракодов вместо hosted; только после
   шагов 2–4 можно требовать совпадения с S7.
7. **Boot-фикстура и полное сравнение.** Холодная загрузка, задание, носители,
   повторный запуск; затем gate-level 1337/1337 против внешнего эталона.
8. **Электрическая квалификация.** Паспорта → event-driven задержки → pinout →
   fanout → timing/BOM → только потом макет/PCB и S10.

### Параллельные дорожки без конфликтов по файлам

- **A — формат и runner (один владелец):** `tools/export_gate_machine.py`,
  `tools/GateSimCSharp/MachineNetlistFormat.cs`,
  `tools/GateSimCSharp/MachineNetlistReader.cs`,
  `tools/GateSimCSharp/GateMachine.cs`, checkpoint writer в `tools/GateSimCSharp/`.
  В том числе новые `StepInputs()` для новых kind — только здесь, чтобы не
  править runner из дорожки B.
- **B — gate-срезы (один владелец):** `chips/cpu_internal_netlist.py`, новые
  `chips/gate_*_netlist.py`, новые `tests/test_gate_machine_*.py`. Срез поставляет
  netlist и Python-oracle, но не трогает C#-читатель и не меняет functional path.
- **C — паспорта/времена/BOM (один владелец):** `chips/specs/*.md`,
  `chip_specs/*.json`, `chips/timing.py`, `chips/bom.py`,
  `chips/netlist_report.py`. Можно вести с первого дня; итоговые числа
  публикуются только после заморозки netlist дорожкой B.
- **D — фикстуры и носители (один владелец):** новый загрузчик в
  `tools/GateSimCSharp/Host/`, новые тесты фикстуры; `tools/CSharpBridge/` и
  `tapes/` только читать. Исходные образы носителей не перезаписываются.
- **E — functional oracle (без изменений в этой задаче):**
  `chips/machine_core.py`, `chips/memory_block.py`, `chips/decoder.py`,
  `chips/block_io.py`, `chips/native_supervisor.py` остаются эталоном. Любая
  правка здесь требует отдельной задачи и повторного S7-прогона, иначе теряется
  независимое сравнение.

Дорожки A–D независимы по файлам на всём протяжении; они сходятся только на
шаге 7 в общем чекпоинт-формате. Шаги 2–6 внутри дорожки B идут последовательно:
следующий срез не должен изобретать второй владелец регистра.

## 4. Явное состояние достоверности

- `verified` для gate-level boot: **НЕ достигнут**. Есть только 20-тактные
  Python↔C# trace-совпадения изолированных срезов и vector self-test
  комбинационного графа; это `executed`, не `verified` машины.
- `hardwareOsBootProven`: **false**. 1337/1337 в native ISA-контуре и S7
  `step=1365277`, `memory_diffs=0`, `PY 2502 CS 2502` — диагностические/функциональные
  эталоны, а не вентильная или аппаратная загрузка ОС.
- **Сравнение gate-level машины с S7 пока НЕ достигнуто**: у `GateMachine` нет
  общего с CSharpBridge/checkpoint формата, нет guest input, нет 13 376 911
  half-step прогона. Существующее сравнение S7 — только Python `BlockMachine`
  против внешнего C#-эталона.
- Пересчёт готовности по [`effort-forecast.md`](effort-forecast.md):
  **38.4% → 38.4%**, дата **29.11.2026**. Доказательств для повышения нет: новый
  verified gate-level boot отсутствует, `timingStatus="unknown"`, паспорта и
  electrical BOM не подтверждены. Задача только фиксирует карту blockers.
