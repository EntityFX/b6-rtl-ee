# Карта blockers полного gate-level boot БЭСМ-6

Дата: 29.11.2026. Это инженерная карта незакрытых границ, а не отчёт о
выполнении и не повышение готовности. Источники: `AGENTS.md`,
[`hardware-implementation-plan.md`](hardware-implementation-plan.md),
[`csharp-gatesim-plan.md`](csharp-gatesim-plan.md) §§8–8.5,
[`s7-boot-status.md`](s7-boot-status.md), [`monsys-bootstrap.md`](monsys-bootstrap.md),
`chips/cpu_internal_netlist.py`, `tools/GateSimCSharp/GateMachine.cs`,
`tools/GateSimCSharp/MachineNetlistReader.cs`, `chips/machine_core.py`,
`chips/memory_block.py`, `chips/decoder.py`, `chips/block_io.py`,
`chips/native_supervisor.py`, `chips/gate_composite.py`,
`chips/gate_extracode_control.py`, `chips/gate_alu_muldiv.py`.

## 1. Краткий статус

**Реализовано как gate-level slice** — одиннадцать изолированных срезов v2
(`besm6-gate-machine-netlist-v2`, magic `BESMGATE`, version 2) и CPU-only
композит формата v3 (`besm6-gate-machine-netlist-v3`, фазы
`pre/early/mid/post`, `LinkKind.Early=3`). Композит разнесён на 43 схемы:
четыре базовых в `chips/cpu_internal_netlist.py`, адресный мост в
`chips/gate_address_bridge.py`, регистровый файл в
`chips/gate_register_file.py`, `microsequence`/`alu52`/`dram_control`
в отдельных модулях, а также отдельные front-схемы `alu_arith`, `alu_exp`,
`alu_muldiv` и `extracode_control`. `guest_io` остаётся
отдельным data-only диагностическим срезом и в CPU NetList не входит:

| Срез | Что есть | Граница проверки |
|---|---|---|
| `adder` | NAND-сумматор → register → DFF; экспорт по умолчанию `width=4` | 8 совпавших хэшей состояний Python↔C#, 20 half-steps |
| `kh` | NAND K(15)+H(1) next-state → register → 16 DFF; `FetchUnit` — oracle | 20 half-steps Python↔C# |
| `fetch_decode` | K/H + защёлка W(24) + NAND-декод полей; 67 DFF (K15, H1, W24, opcode7, EA15, reg4, long1) | 20 half-steps; decode читает **предыдущее** W через `pre`-link |
| `memory` | NAND 32:1 приписки/защиты + 8:1 mux + 8 слов × 50 бит; 673 DFF | 20 half-steps; oracle `PageMap.translate()/is_protected()`, `FoldedRU5Memory(lanes=50)`; стресс 323 такта, 235 550 сравнений состояний |
| `address_bridge` | NAND 32:1 приписки/защиты, EA/RP/RZ/phys/prot; 223 DFF | 20 half-steps Python↔C#, 24 шага oracle; 207 pre / 223 post link |
| `register_file` | 8×50 `BRZ` + 50-битный mux чтения; 450 DFF | 20 half-steps Python↔C#, oracle `RegisterBank(IntCell)`, 401 pre / 6 mid / 450 post link |
| `microsequence` | 71 DFF: стадия, opcode/kind, RPK/PVR/SPOP/IZOP/retire/hold/clear, 48-bit `UCOMMAND` | 20 half-steps, `f921373126f991e9565d72dd6e0b7efed41cf17357cf0736a13eecaae140e49e`; oracle `MicrocodeBlock`/`ControlStore` |
| `alu52` | 165 DFF: 52-bit A/B/result/op, raw carry/zero/negative/busy/ready/unsupported | 20 half-steps, `41f1bf8f73b8eb0ef5b3e94c02d8ef5336354b6cca5b9457319e4662a240d362`; 72 differential steps |
| `dram_control` | 148 DFF: addr/write-data/read-data, RAS/CAS/WE, row/col/refresh/arbiter | 320 cycles против integer-oracle; `85b80fcf1cd5aa0604d76072cc0a2f83389c359fb5788c392fd9254ca99006ea` |
| `guest_io` | 165 DFF: vector/command/guest word/status/flags/accom; hosted `*64/*50/*70` дают `unsupported` | 20 half-steps, `61ea28f953fd7d7d73298a4e9ebe592d0e85366d4826c27befcefa1491a25f03`; data-only oracle |
| `arch_address` | 358 DFF: A/Y/R/C/ApplyC/M1..M15 + EA latch; 979 NAND, 874 link; M0 = wired zero, C/M16 = one cell | 20 half-steps, `762af90fb02c014bee012e5b74bbca8e916346483749df5802ff420cc3adc95a`; oracle `AddressUnit.effective` на граничных и random векторах |
| `composite` | CPU-only, формат v3: 43 схемы, 2103 DFF, 219 099 NAND, 8336 link, 54 788 функциональных корпуса КР1554ЛА3 (4×2И-НЕ, provisional/secondary, не электрический BOM), `front_blocks=18`, `early_blocks=13`; отдельные `alu_arith`/`alu_exp`/`alu_muldiv`/`extracode_control`; execution-glue для A/Y/R/M, branch, stack и stop/supervisor boundary; NAND barrel shifter для `asn` | 20 half-steps, `5313595fa9e35a412fba56431b8bd00f83bd6b7a8bb8128139723f0c61222f8e`; binary `acfbff82…150b29`; 19 command-boundary случаев; C# `--machine-verify` |

Общее для срезов: всё хранение — в DFF-записях, NAND-граф ацикличен, фазы
`pre`/`mid`/`post` заданы явно; задержки равны нулю, топологический порядок
проверяется загрузчиком. Входные воздействия — **детерминированные синтетические
шаблоны** `step_inputs()` / `GateMachine.StepInputs()`, а не гостевые слова.
Отчёт C# `--machine-dir` явно содержит `guestExecution="none"`,
`hardwareOsBootProven=false`, `verified=false`, `timingStatus="unknown"`.
`MachineNetlistReader` поддерживает v3 с фазами `pre/early/mid/post`;
композитный раннер связывает блоки через `root_links + child_links`.
Межблочные источники применяются до внутренних линков детей. Диагностические
команды `--machine-command <name>` засевают только gate-owned
`fd_w/hw/fd_op`, `fd_ea`, `arch_a/arch_y/arch_r`, `arch_ea`, все восемь
`mem_word0b..7b` и `mem_phys0..2`, не BRZ/ALU. Покрыты 19 command-boundary
случаев (7 старых + 12 extended). Все 80/80 опкодов распознаны NAND-матрицей:
47 ordinary (включая `*36` как CPU-ветвь), 26 extracode_request
(`*20`, `*21`, `*50..*77`), 6 supervisor boundary (`mod`, `ext`, `*33`,
`*46`, `*47`, `ij`), 1 gate halt (`stop`), 0 generic traps для валидных 80.
Привилегированные команды дают trap только в математическом режиме; в
привилегированном режиме это supervisor handoff, а не halt. Полная
ISA-программа ещё не исполняется gate-контуром. Устройства и guest-I/O
в CPU NetList не входят.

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
| Исполнение команд и микропоследовательность | Композит содержит `microsequence` с RPK/PVR/SPOP/IZOP/retire/hold и 48-bit `UCOMMAND`; front-схема `opdecode` декодирует `fd_w` в той же front-фазе, `store-control` разрешает запись только для `atx/stx`, а DFF `dop/dvalid/dwrite_*` фиксируются на raw RPK. Семь диагностических случаев (`atx/aax/aex/aox`, `atx5/aax5/aox7`) доведены до A/Y/R/BRZ/памяти и сверены с oracle. Полного исполнения нет: C/M/ApplyC-write, BRZ-arbitration и полная floating-арифметика остаются открытыми. Все 80 опкодов классифицированы отдельной front-схемой `extracode_control`: 47 ordinary, 26 extracode_request, 6 supervisor boundary, 1 halt (`stop`), 0 generic traps для валидных кодов. В `machine_core.py` команды исполняются Python-ветвями; `cu.microcode` остаётся oracle. | Gate-узел issue/execute/retire с входами `valid/ready/hold/clear`, реальными стробами стадий и `busy`; обобщённый link schedule вместо жёсткого «блок 0 → mid → блоки 1..N»; полная микропрограмма и явный отказ на каждый неподдержанный опкод из 80. | Каждая команда проходит gate-level path от fetch до фиксации результата; `stop` даёт halt, привилегированные команды в математическом режиме — trap, `*NN` — запрос гостевому handler, а не generic trap; матрица 47/26/6/1 сверена с C#-классификацией; микропоследовательность сверена с oracle на архитектурных границах, а не только хэшом 20 тактов. | От format/reader kind whitelist, от общего register bank, от EA→memory link; `decoder.py` остаётся oracle, не вторым исполнителем. |
| Связь `fetch_decode` → `memory` | В композите явно связаны `fd_ea/fd_reg → arch_io`, gate-вычисленный `arch_ea[15] → mem_io.a[15]` и `arch_ea[15] → dram_io.addr[15]`, `arch_a[48] → mem_io.d[48]` (биты 48/49 — ноль); `store-control` разрешает `IZOP` декодированным `write_memory`, `us_rpk → mem_io.load_addr/load_ea`. `atx` записал gate-owned `A` в `memory[2]`. Остаётся логическая память на 8 слов и синтетические порты; writeback M/C и полный command loop не связаны с EA. | `ea[15] → memory.addr[15]` через фазы `pre/mid`; `data[50]`, `write`, `load_addr`, `load_rz`, `clear`, плюс `ready/valid` и фиксация результата на фронте; согласование полуслов длинной команды и самомодификации; проверка полного EA→physical path вместо засева `mem_phys` тестом. | A/Y/R/C/ApplyC/M/K/H и память совпадают с S7-эталоном на согласованных границах; обе половины слова, границы страниц/банков, запись в только что считанную команду, задержка занятого АУ без потери команды. | От microsequence (кто выдаёт `valid/write`), от register file (кто владеет EA и M), от полной памяти; требует полного gate-level register owner, а не только семи диагностических случаев. |
| Полная память 32К×50 с RAS/CAS/refresh и арбитражем | `build_memory_slice()` содержит 32:1 NAND-приписку, защиту, 3-битный дешифратор и **8** слов × 50 бит в DFF. `Host/GateSoftwareMemory.cs` даёт программные 32K×48 и подкачивает 8-словное окно, но это device-слой, а не gate DRAM. `chips/memory_block.py` использует `FoldedRU5Memory(lanes=32)` как Python-хранилище; `PageMap` владеет RP/RZ. RAS/CAS/WE, refresh, арбитраж, задержки и pinout явно перечислены в `unmodelled`. | Gate-level DRAM-контроллер: RAS/CAS/WE, счётчик refresh и арбитраж между CPU, DMA и устройствами, выходные защёлки, проверка контроля, таймауты; сохранение физической цели записи при смене РП; явная процедура физических 50-битных слов (48 данных + 2 контроля) без выдумывания разрядов для функционального 48-битного дампа. | Все 32768 адресов и 50 разрядов доступны и сверяются с C#-дампом; границы 32 страниц × 1024; refresh/DMA не портят данные и не конфликтуют с CPU; ошибки контроля/защиты дают аппаратную диагностику, а не молчаливый пропуск. | От EA link и store buffer; от паспортов К565РУ5 для частот; до паспортов можно проверять только логику и геометрию, не тайминги. |
| Register file / writeback | Композит владеет 8×50 `BRZ` DFF и mux чтения; `atx` сохраняет `brz0=0x123456789ABC`, а `aax/aex/aox` — A/Y/R на архитектурной границе. `arch_address` владеет A/Y/R/C/ApplyC/M1..M15/EA как DFF, M0 — проводной ноль, C/M16 — одна клетка; декодированные write-стробы A/Y/R теперь активны, но C/M/ApplyC-write и общий writeback-арбитраж отсутствуют. K/H остаются в `fetch_decode`, `AddressUnit.registers` functional path — только oracle; `StoreBuffer` и БРЗ в functional path — Python-структуры. | Один gate-level владелец регистров: алиасы не создают хранение, `C/M16` — одна клетка, M0 — проводной ноль; writeback-арбитраж с `hold/clear`, фиксацией физической цели и publish-сигналом; BRZ hit/read-after-write. | Дифференциальное сравнение A/Y/R/C/ApplyC/M/K/H на каждом согласованном шаге; нет второго источника истины для регистра; пропуск publish не меняет результат S7; проверены edge/hold/reset и конфликтные события. | От microsequence и EA link; от полной памяти (ADR/RAW); от отсутствия hosted-барьера `flush_buffered_writes()` в целевом контуре. |
| ALU 52 бит | Композит содержит `alu52` (165 DFF, 5636 NAND) и RAW flags; `adder` проверен отдельно на `width=4`. `opdecode` заменяет сырые биты `fd_op0..2`: `aax/aex/aox` преобразуются в AND/XOR/OR и фиксируются на RPK; `a+x` и другие целочисленные операции вынесены в отдельную front-схему `alu_arith`, exponent-операции — в `alu_exp`, `a*x`/`a/x` — в `alu_muldiv` как correctness-first комбинаторный NAND reference; последовательная оптимизация умножения/деления не выполнена. B-операнд выбирается встроенным NAND 8:1 mux из восьми слов по защёлканому `mem_phys0..2`, которое засевается тестом; нет R-режима для арифметики, mantissa/exponent, нормализации и округления. | Gate-level 52-битный datapath с полным opcode→ALU decode, `carry_in`/raw flags/R-режимом, узкий пошаговый тракт с `busy/ready` и сохранением контекста между half-steps; полный EA→physical path на входе B без засева тестом и результат в общий register file; умножение/деление/нормализация/округление либо gate-путь, либо явный отказ. | Перенос через границы срезов и тактов, обе половины слова, логические/арифметические режимы, переполнение и насыщение, округление — совпадают с oracle на граничных и псевдослучайных векторах и в полном прогоне. | От register file/writeback и microsequence; BOM/такт — после паспортов. |
| Защита / приписка / прерывания | NAND-приписка и RZ-защита есть в `memory` slice и в `PageMap`; `cu.supervisor` и `native_supervisor.py` задают вектора 0x140/0x141/0x170/0x171, PRP/PRP_MASK, `last_step_completed`, `ij 2/ij 3`. В `machine_core.py` `io.interrupt` observe-only; guest map — данные с `guest_words_installed` и SHA-проверкой. | Gate-level path для GRP/M17/M23/M26/M27/IRQ_MASK, приоритета и acknowledge, сохранения причины, возврата и генерации стробов; защита команды и операнда, привилегированные `mod`/`ext`, отказ без гостевых слов; не потеря прерывания при занятом АУ/памяти. | Все режимы и вектора воспроизводимы в gate-level контуре; return `ij 2`/`ij 3` и `last_step_completed=false` сверены с C#; защищённая страница и приписка дают одинаковый результат с S7; неподдержанные режимы — явная диагностика. | От full memory/арбитража, register bank и guest handler wiring; `native_supervisor.py` остаётся эталоном границ, а не исполнителем гостя. |
| Block I/O и гостевые обработчики экстракодов | `BlockIo` host-сервисы `*64/*50/*57/*70`; `MapDrumToDisk` — hosted mount; `uvu_transfer.py`/`uvu_adapter.py` переносят слова, но к `BlockMachine` не подключены; `UvuBlock` observe-only. `guest_io` остаётся отдельным data-only диагностическим срезом, но в CPU NetList не входит; реальных каналов, IRQ acknowledge и guest handler нет. | Gate-эквивалент УВУ: каналы, ready/ack, сервисные и данные слова `*64/*50/*70`, прерывания, состояния носителей; guest words для экстракодов, установленные из реального образа, без host callback; гостевой код печати/математики/обмена исполняется целевой машиной, а не Python/C#-сервисом. | MONSYS-задание до STOP и проверенный вывод с совпадением финальных носителей; `*70` unit 17→disk 24 через guest/hardware path; `*57`/`*50` не подменяются hosted-ответами; сервисы не эмулируют математику гостя. | От boot-фикстуры и guest map; от S7-эталона как внешнего comparer; требуется сохранить opt-in границу hosted-режима. |
| Boot-фикстуры | `GateMachine.StepInputs()` выдаёт формулы от `step`; `FixtureLoader` + `GateFixtureBridge` уже импортируют CSharpBridge fixture и `Host/GateSoftwareMemory.cs` подкачивает 32K×48 в 8-словное gate-окно. `GateDeviceBridge` вызывает software-сервисы `*70/*57` и возвращает управление. C# boot — программная подготовка: 12 слов по 1032…1043, таблица 1536…1544, unit 24, drum 1, `MapDrumToDisk(17,24)`, K=1032. `BlockMachine` проходит S7 только с hosted fixture/BlockIo. Интерфейс памяти разделён на `root.fetch_data` и operand-окно SPOP; C# `--machine-phase-check` показывает оставшееся рассогласование `fd_w/fd_op` и `mem_dout/mem_phys`, поэтому boot не доказан. | Gate-level fixture loader с фиксацией формата, SHA-256, начальных регистров/памяти/подключённых носителей и режима получения; холодный старт без host-подстановки экстракодов; явная проверка несовпадения SHA и отсутствия `*tape`/raw путей. | Воспроизводимая начальная загрузка MONSYS, выполнение задания, проверенный вывод, состояние носителей и работоспособность после задания (D4/D5); ни один произвольный префикс ленты не считается доказательством boot. | От guest handler и block I/O, от general-purpose inputs вместо `StepInputs`, от CSharpBridge как источника образов (не как исполнителя). |
| Gate-level checkpoint comparison 1337/1337 | 1337/1337 и `verified=true` относятся к `--native-profile native --native-boot` (ISA-порт `chips/machine_core.py`); gate runner сверяет короткие trace state SHA (20 half-steps на срез, композит `531359…`) и 19 command-boundary случаев (7 старых + 12 extended) с Python reference. Общего формата чекпоинтов между `GateMachine` и `CSharpBridge` нет. | Checkpoint writer/reader для gate-edge границ: K/H/A/Y/R/C/ApplyC/M, W/EA/PR, память, вывод, носители; сравнение на тех же 1337 точках, что и native-контур, но с гейт-исполнителем; разделение `executed` и `verified`. | Полный 13 376 911 half-step gate-level прогон с 1337/1337 совпавшими checkpoint и финальными CPU/memory/output/media; расхождение локализуется по такту и блоку; S7-компаратор остаётся внешним. | От всех предыдущих блоков; от неизменного functional S7/oracle; проверка логическая, не электрическая. |
| Тайминги / pinout / BOM | Манифест v3: `physical_pinout_verified=false`, `verified=false`, `timing_status="unknown"`; оценка вентилей топологическая, zero-delay. `GateMachine` считает NAND как функцию 0/1/X/Z. Целевая логика — КР1554ЛА3 (4×2И-НЕ), принятая функционально как provisional/secondary; первичный datasheet, pinout и задержки не подтверждены, ns не изобретаются. `bom.py` и `netlist_report.py` выдают packages/глубину, но ns=`null`. | Паспортные `full_designation`, корпус, pin/polarity, питание/уровни, `tPLH/tPHL` min/typ/max, setup/hold, fan-out, recovery/removal; event-driven модель с дельта-циклами и конфликтами драйверов; BOM = ChipInstance + резерв секций + память/ROM/refresh/буферы/разъёмы, с перечислением исключённых компонентов. | Ни одно число ns/частоты не выдумано; для каждого корпуса указан источник и confidence; timing.json/slack рассчитан или явно `unknown`; BOM подготовлена из полной netlist, а не из GE/условной оценки. | Не блокирует логический gate boot, но блокирует электрическую сборку и любую claims частоты/hardware readiness; требует заморозки netlist после интеграции. |

### Статус источников по элементной базе

КР1554ЛА3 — **только `provisional-secondary`**: первичный ТУ/паспорт
производителя не найден, `timingStatus="unknown"`, временного закрытия нет.
Вторичные описания: [Bitran каталог](https://bitran.ru/documentation/mikroskhemy/kr1554la3/)
и [hosted PDF](https://bitran.ru/upload/iblock/881/oa3syrr8mdso4djbbjtml5gcwvc1p4c4.pdf)
(выводы 1,2,4,5,9,10,12,13 — входы; 3,6,8,11 — выходы; 7 — GND; 14 — V+;
расшифровка имен сигналов по вентилям ненадёжна), [eandc](https://eandc.ru/catalog/kr1554la3/)
(4×2И-НЕ, корпус 201.14-1, ТУ АДБК.431200.005-01ТУ, −45..+85 °C, аналог
74AC00; PDF только изображение). Условные вторичные числа из hosted PDF
(5 В ±10 %, VIL ≤ 1.65 В / VIH ≥ 3.85 В при Cn=50 пФ, Up=5.5 В; VOL ≤ 0.32 В /
VOH ≥ 4.86 В при Iout=−24 mA как напечатано; Ipot ≤ 4 мкА; Cin=4.5 пФ;
Cn ≤ 500 пФ; tpd ≤ 6.5/8 нс при Cn=50 пФ, Up=4.5 В) не являются паспортом и
не переносятся в timing. [texnic.ru](https://www.texnic.ru/data/ims1554/) даёт
8.5 нс без условий — конфликт не объединяется с условными цифрами выше. Подтверждение правила V+ на старшем
выводе и нагрузочной способности — [qrz.ru](https://lib.qrz.ru/book/export/html/5476),
[riostat.ru](https://riostat.ru/spravochnik/ttl_2-6.php). Ничего из этого не
позволяет писать `verified` или `hardwareOsBootProven=true`.

## 3. Порядок интеграции

Строго последовательный хребет (каждый шаг меняет владельца состояния только в
одном месте):

1. **Интерфейсный каркас v3 (фаза `early` выполнена, протокол — нет).** Формат
   `besm6-gate-machine-netlist-v3` и `MachineNetlistReader` уже применяют
   `pre/early/mid/post`, `LinkKind.Early=3`, `early_blocks=13`; Python и C#
   согласованы. Осталось добавить явные порты `data/valid/ready/hold/clear`
   и общий checkpoint schema — без этого новый срез не будет принят
   `MachineNetlistReader`.
2. **Composite `fetch_decode → memory`.** EA из DFF подаётся в адресные входы
   memory slice; W подаётся из памяти, а не из `StepInputs`; приём/передача обеих
   половин long command, самомодификация, store buffer с физической целью.
3. **Микропоследовательность и исполнение команд.** gate-level control slice
   должен реально выдавать стробы, а `cu.microcode` остаётся только oracle;
   матрица на 80 опкодов уже разделяет 47 ordinary, 26 extracode_request,
   6 supervisor boundary и 1 halt вместо generic trap; следующий шаг — довести
   каждый класс до архитектурной границы.
4. **Register file/writeback и 52-битный ALU.** `arch_address` добавил владельца
   A/Y/R/C/ApplyC/M1..M15/EA с M0 как константой и C/M16 как одной клеткой;
   `opdecode` уже декодирует `aax/aex/aox`, а `atx` и логические команды доведены
   до архитектурной границы; `alu_arith`/`alu_exp`/`alu_muldiv` — отдельные
   front-схемы. Остаются K/H в `fetch_decode`, полный writeback-арбитраж для
   C/M/ApplyC и BRZ, `valid/ready/busy`, полное исполнение 47 ordinary-опкодов
   и перенос через такты/срезы; `a*x`/`a/x` остаются correctness-first reference
   в `alu_muldiv`.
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

- `verified` для gate-level boot: **НЕ достигнут**. Есть 20-тактные
  Python↔C# trace-совпадения изолированных срезов, включая `arch_address`, и
  композитный trace `531359…` (binary `acfbff82…150b29`), плюс 19
  command-boundary случаев (`atx/aax/aex/aox`, `atx5/aax5/aox7`,
  `utm/ati/ita/uj/uza/u1a/vlm/stop/asn/ntr`) против `besm6_core.execute_half`;
  это `executed` на диагностической границе, не `verified` машины.
- `hardwareOsBootProven`: **false**. 1337/1337 в native ISA-контуре и S7
  `step=1365277`, `memory_diffs=0`, `PY 2502 CS 2502` — диагностические/функциональные
  эталоны, а не вентильная или аппаратная загрузка ОС.
- **Сравнение gate-level машины с S7 пока НЕ достигнуто**: у `GateMachine` нет
  общего с CSharpBridge/checkpoint формата, нет guest input, нет 13 376 911
  half-step прогона. Существующее сравнение S7 — только Python `BlockMachine`
  против внешнего C#-эталона.
- Пересчёт готовности по [`effort-forecast.md`](effort-forecast.md):
  **38.4% → 38.4%**, дата **30.11.2026**. Новых verified OS boot/timing/hardware
  результатов нет: `verified=false`, `hardwareOsBootProven=false`,
  `timingStatus="unknown"`. Текущий CPU-only композит v3 — 43 схемы, 2103 DFF,
  219 099 NAND, 8336 link, 54 788 функциональных корпуса КР1554ЛА3
  (`provisional-secondary`), `front_blocks=18`, `early_blocks=13`; binary
  `acfbff82…150b29`, 20-step state `531359…`. Все 80/80 опкодов распознаны:
  47 ordinary, 26 extracode_request, 6 supervisor boundary, 1 gate halt,
  0 generic traps; привилегированные команды дают trap только в математическом
  режиме. `a*x`/`a/x` — correctness-first комбинаторный NAND reference в
  отдельном `alu_muldiv`; последовательная оптимизация остаётся открытой. Ранее
  зафиксированный полный `unittest discover` **203 OK** (`995.142s`) —
  историческая контрольная точка; в текущей задаче полный прогон не заявляется.
  30.11.2026 P1 закрыт как gate-level phase evidence: живой
  `--machine-phase-check` даёт `ok=true`, `samples=12`, `errors=[]`,
  `retired=3`, exit `0`; `--machine-seed-first` остаётся диагностикой
  `ok=false`. Непрерывный Dhrystone gate-прогон по-прежнему не совпадает с
  guest-эталоном (reference `K=22357` на 500 инструкций), поэтому boot/Dhrystone
  не доказаны. Полная ISA-программа, guest boot, real retire-traces и electrical
  qualification остаются blockers.
