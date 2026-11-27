# Архив параллельных волн 4–8

Консолидация 28.11.2026. Планы волн superseded единым hardware-implementation-plan.md и parallel-workplan.md.

Объединённые документы (расширение `.md` в списке опущено, чтобы исторические ссылки не переписывались):
- `parallel-wave-plan`
- `parallel-wave-4-plan`
- `parallel-wave-5-plan`
- `parallel-wave-6-plan`
- `parallel-wave-7-plan`
- `parallel-wave-8-plan`

---

## Источник: parallel-wave-plan

# Параллельная волна B-logical: задание

Дата: 27.11.2026. Исходная база: **774 теста OK**, S7 `step=1365277`,
`memory_diffs=0`, block-матрица 14 executed / 1 verified. Контур B — 52%.

**Результат волны:** A–F приняты, observe-only профиль подключён по флагу
`observe_modules=True`, S7 не изменён. Итог: **908 тестов OK**, S7
`step=1365277`, `memory_diffs=0`, block-матрица 14 executed / 1 verified,
глобальная готовность **35,0%**, контур B **55%**.

## Принцип

Параллелизм работает только при **разных неопределённостях и разных файлах**.
Нельзя запускать несколько агентов на один `machine_core.py`, один
`register_map.py` или одну и ту же проблему паспортов.

Схема волны:

- **6 независимых owners** — новые модули и их тесты;
- **1 integration owner** — только `machine_core.py`, `test_block_integration.py`,
  `test_s7_boot.py`;
- интеграция последовательная, по одному модулю;
- S7 остаётся locked-эталоном.

## Матрица владения

| Owner | Новые файлы | Не трогает |
|---|---|---|
| A. Control store | `chips/control_store.py`, `tests/test_control_store.py` | всё остальное |
| B. Instruction event | `chips/instruction_event.py`, `tests/test_instruction_event.py` | всё остальное |
| C. Protection | `chips/protection.py`, `tests/test_protection.py` | всё остальное |
| D. Memory subsystem | `chips/memory_subsystem.py`, `tests/test_memory_subsystem.py` | всё остальное |
| E. Mass storage | `chips/mass_storage.py`, `tests/test_mass_storage.py` | всё остальное |
| F. Full netlist | `chips/full_machine_netlist.py`, `tests/test_full_machine_netlist.py` | всё остальное |
| Integration | `chips/machine_core.py`, `tests/test_block_integration.py`, `tests/test_s7_boot.py` | новые модули не переписывает |

Агенты не пишут docs, не меняют `register_map.py`, `chip_specs/*.json`,
`block_io.py`, `uvu_adapter.py`, `hardware_io_path.py` без отдельного задания.

## Общие контракты

1. Один источник состояния — `RegisterBank`; вторая тень запрещена.
2. Новый модуль имеет `report()` и явные `assumptions`/`unmodelled`.
3. Нет паспортных ns — `timing_status="unknown"`, числа `None`.
4. `analog`/`secondary`/`estimate` не выдаются за `verified`.
5. Неизвестное — исключение/явный отказ, не silent skip.
6. Тесты только целевые; полный `discover` запускает интегратор.
7. S7 не трогать; `hardware_blocks=False` не ломать.

## Задачи

### A. Control store / microcode ROM

Сделать `ControlStore`:

- 80 опкодов из decode-таблицы;
- 48-битное контрольное слово, 4 стадии;
- адресный счётчик/переход/сброс;
- ROM-таблица как **проектное допущение**, не историческая микропрограмма;
- `report()`: 80 entries, address sequence, ROM packages (тип не выбран);
- тесты: все 80, reset, stage, illegal/unknown, deterministic.

Закрывает: S5/S6 microcode gap.

### B. Instruction event step

Сделать `InstructionEvent`:

- один шаг через `event_loop` + decode/address/ALU/pipeline;
- входы: halfword, K/H, M/C/ApplyC, R;
- выходы: decoded fields, effective address, ALU result, trace;
- без второго интерпретатора опкодов и без `machine_core`;
- тесты: 3–5 простых команд, X/Z, delta, unsupported.

Закрывает: S3/S6 event-core в контуре команды.

### C. Protection and exceptions

Сделать `ProtectionBlock`:

- защита операнда/команды по RZ/RP;
- границы адреса, привилегии, исключения;
- vector/cause/return;
- без подмены supervisor и без гостевого обработчика;
- тесты: разрешено/запрещено, границы, cause, reset, no silent skip.

Закрывает: S5 protection gap.

### D. Memory subsystem

Сделать `MemorySubsystem`:

- `MemoryBlock` + `PageMap` + `StoreBuffer` + `memory_refresh`;
- CPU read/write, DMA request, refresh priority;
- защита и публикация записи;
- без `machine_core`;
- тесты: read/write, remap, protected, refresh stall, DMA, no loss.

Закрывает: S5 memory/arbitration gap.

### E. Mass storage

Сделать `MassStorage`:

- disk/drum/tape images через `uvu_adapter`/`disk_format`;
- attach/mount, read/write, service-only, errors;
- без `BlockIo`, host mounts и S7;
- тесты: disk/drum read/write, header, read-only, missing image, unsupported unit.

Закрывает: S5/УВУ gap.

### F. Full machine netlist

Сделать `FullMachineNetlist`:

- агрегирует `machine_netlist`, новые модули, `register_netlist`;
- статусы integrated/observe-only/separate/no-netlist;
- package totals и gaps;
- JSON create-only;
- тесты: все блоки, суммы, отсутствие дублей, no fake verified.

Закрывает: S1/S5 BOM-обзор.

## Интеграция

Порядок:

1. Принять модуль A–F по отдельности (targeted tests).
2. Подключить control store/instruction event как observe-only.
3. Подключить protection/memory subsystem в отдельный профиль.
4. Подключить mass storage через `HardwareIoPath` только по флагу.
5. После каждого шага: `test_block_integration`, `test_s7_boot`.
6. В конце: полный `discover`, exact S7, block suite.

## Ворота приёмки

- targeted tests нового модуля — OK;
- нет изменений S7-файлов у агентов;
- `report()` честный: `unknown` не равен 0;
- интегратор: 908 tests OK;
- S7: `step=1365277`, `memory_diffs=0`, 2502/2502;
- block: 14/14, 0 errors;
- docs обновлены только после интеграции.

## Фактический эффект

- B-logical: **52% → 55%**, глобальная готовность **33,6% → 35,0%**;
- B-verified не изменился: паспорта, pinout, setup/hold и измерения не получены;
- S7 остался точным: `step=1365277`, `memory_diffs=0`, 2502/2502;
- все observe-модули подключены только по флагу, legacy-путь не затронут.

## Шаблон задания агенту

```text
Работай в C:\projects\sim. Python-модель БЭСМ-6; C# в C:\projects\besm6.net —
эталон, менять нельзя. База: 908 тестов OK, S7 step=1365277, memory_diffs=0.

Задача: <A–F>.
Разрешено менять ТОЛЬКО:
- <новый chips-файл>
- <новый tests-файл>
Не меняй machine_core.py, register_map.py, chip_specs, docs, чужие блоки.

Сначала прочитай: <файлы>.
Требования: <контракт>.
Тесты: только `python -X utf8 -m unittest tests.<target> -q`.
Верни: файлы, tests, assumptions, unmodelled. Не пиши docs.
```

## Stop conditions

Остановить волну, если:

- агент меняет чужой файл;
- появляется вторая тень состояния;
- targeted tests падают;
- S7 расходится;
- модуль выдаёт `verified` без pins/delays.

---

## Источник: parallel-wave-4-plan

# Волна 4: эквивалентность и безопасные профили

Дата: 27.11.2026. База: **908 тестов OK**, S7 `step=1365277`,
`memory_diffs=0`, 2502/2502; block-матрица 14 executed / 1 verified;
глобальная готовность **35,0%**, контур B **55%**. Итог после волны:
**989 тестов OK**, готовность **35,2%**, контур B **57%** (см. § «Итог интеграции»).

## Цель

Третья волна дала много observe-модулей. Четвёртая должна превратить их из
«-separate логики» в **доказательно сверенные двойники** и подготовить
безопасные профили включения, не ломая S7.

Принцип: новый модуль не заменяет исполнитель молча. Он сравнивает решение с
уже проверенным источником и сообщает расхождения. Всё, что нельзя сравнить,
остаётся `unsupported`/`unmodelled`.

## Матрица владения

| Owner | Новые файлы | Не трогает |
|---|---|---|
| A | `chips/control_store_equivalence.py`, `tests/test_control_store_equivalence.py` | всё остальное |
| B | `chips/protection_equivalence.py`, `tests/test_protection_equivalence.py` | всё остальное |
| C | `chips/memory_subsystem_equivalence.py`, `tests/test_memory_subsystem_equivalence.py` | всё остальное |
| D | `chips/instruction_event_equivalence.py`, `tests/test_instruction_event_equivalence.py` | всё остальное |
| E | `chips/hardware_io_profile.py`, `tests/test_hardware_io_profile.py` | всё остальное |
| F | `chips/interrupt_delivery.py`, `tests/test_interrupt_delivery.py` | всё остальное |
| Integration | `chips/machine_core.py`, `tests/test_block_integration.py`, docs, отчёты | новые модули не переписывает |

Агенты не пишут docs, не меняют `register_map.py`, `chip_specs/*.json`,
`machine_core.py`, `block_io.py`, `uvu_adapter.py`, чужие блоки и S7-тесты.

## Общие правила

1. Один владелец состояния — существующий `RegisterBank`/`MemoryBlock`.
2. Новый модуль имеет `report()`, `assumptions`, `unmodelled` и честный
   `timing_status`.
3. Сравнение не мутирует канонические клетки и память, если это явно не
   профиль включения.
4. `unknown` не превращается в `0`; `executed` не становится `verified`.
5. Неизвестный opcode/unit/callback — явное исключение, не silent skip.
6. Только targeted tests у агентов; полный `discover`, S7 и block suite —
   интегратор.

## Задачи

### A. Control store equivalence

`ControlStoreEquivalence`:

- сравнить 320 записей `ControlStore` с `MicrocodeBlock.encode_control_word` /
  `decode_control_word`;
- проверить 9-битную адресацию, 48-битное слово, 4 стадии и transition-символы;
- сообщать расхождения, а не исправлять их молча;
- `report()`: compared, mismatches, assumptions/unmodelled, `timing_status=unknown`;
- тесты: 320 записей, адреса, стадии, reset/jump, детерминизм.

### B. Protection equivalence

`ProtectionEquivalence`:

- сравнить `ProtectionBlock.evaluate_operand/evaluate_instruction` с
  `MemoryBlock.mapping.translate/is_protected` и source-backed правилами
  `PageAssignment.cs`;
- покрыть zero operand, RZ/RP, M17 AssignmentBlocked/ProtectionBlocked,
  supervisor addresses 1..7, границы адреса, privilege/cause/vector/return;
- panel registers и device I/O — явные `unmodelled` или `unsupported`;
- `report()`: compared, mismatches, cases, assumptions/unmodelled;
- тесты: направленные векторы + детерминированный pseudorandom поток.

### C. Memory subsystem equivalence

`MemorySubsystemEquivalence`:

- shadow-сравнение `MemorySubsystem` с быстрым `MemoryBlock` на read/write,
  remap, protection, store-buffer publication, DMA/refresh grant;
- только один `MemoryBlock`, только один bank;
- логические тики без ns; переполнение/защита — явный отказ без потери запроса;
- `report()`: grants, stalls, mismatches, assumptions/unmodelled;
- тесты: read/write, remap, protected, refresh priority, DMA, store buffer, reset.

### D. Instruction event equivalence

`InstructionEventEquivalence`:

- сравнить `InstructionEventUnit.step` с serial executor и C#-оракулом для
  `vjm`, `xtr`, `xta`, `a+x`, `a-x`, `ita`;
- сравнивать decoded fields, EA, ALU result/carry, next K/H, proposed writes;
- не второй интерпретатор: только явно поддерживаемые операции;
- X/Z остаются unknown; банк не мутируется;
- `report()`: compared, mismatches, supported, unsupported, assumptions/unmodelled;
- тесты: направленные команды, wrap/carry, X/Z, unsupported, no mutation.

### E. Hardware I/O profile

`HardwareIoProfile`:

- standalone factory для `BlockMachine`: attaching `HardwareIoPath` +
  `MassStorage` через существующие raw memory callbacks;
- `*70` disk/drum идёт только через `UvuAdapter`, `*74` — halt;
- `*64`, `*50`, `*61` и прочие — явный `UnsupportedExtracode`;
- никаких imports `BlockIo`, `DubnaIO`, host-файлов, скрытых S7-изменений;
- `report()`: profile, routes, callbacks, assumptions/unmodelled;
- тесты: disk/drum read/write, raw control word из M14, halt, unsupported,
  отсутствие BlockIo, изменения памяти.

### F. Interrupt delivery

`InterruptDelivery`:

- принять решение `InterruptController.take()` / `ProtectionBlock` fault и
  передать его в `SupervisorBlock.accept_internal_interrupt`;
- только delivery-контракт: vector `0x140`, cause, return word, saved flags,
  stop-decision; гостевой обработчик не выполняется;
- source-backed из `SupervisorControl.cs` / `InstructionExecutor.Supervisor.cs`;
- приоритет и simultaneous-source policy — явные assumptions;
- `report()`: delivered, halted, causes, assumptions/unmodelled;
- тесты: main/peripheral/external, ProtectionFault, halt policy, reset,
  no guest handler, no silent skip.

## Интеграция

1. Принять A–F по одному: только targeted tests.
2. Добавить новые строки в `full_machine_netlist` и пересчитать totals/gaps.
3. Подключить equivalence-модули к `observe_modules` как вторую группу.
4. `HardwareIoProfile` и `InterruptDelivery` оставить **выключенными** по
   умолчанию; включение только явным вызовом в отдельном профиле.
5. После каждого шага: `test_block_integration`, `test_s7_boot`.
6. Финал: полный `discover`, exact S7, block suite, docs/readiness.

## Ворота приёмки

- targeted tests каждого модуля — OK;
- S7: `step=1365277`, `memory_diffs=0`, 2502/2502;
- block: 14/14, 0 errors;
- полный набор: 908+ tests OK;
- `verified` не повышается без паспортов;
- `hardwareOsBootProven` остаётся `false`.

## Стоп-условия

Остановить волну, если агент меняет чужой файл, появляется вторая тень
состояния, targeted tests падают, S7 расходится или модуль выдаёт
`verified`/ns без паспорта.

## Итог интеграции (27.11.2026)

- A–F приняты по одному; все агенты изменили только свои два файла.
- Targeted: control 9, protection 10, memory 17, instruction 8,
  hardware I/O 17, interrupt 19 — итого **80 новых тестов OK**.
- `test_block_integration`: **15 тестов OK**; equivalence-двойники не мутируют
  общий банк, профили `HardwareIoProfile`/`InterruptDelivery` не включаются
  неявно.
- Реестр: **46 блоков**, из них **35 без явного netlist**; явные totals
  неизменны: 3751 NAND / 944 пакета / 25 запасных секций / depth 108.
- `observe_modules=True` теперь добавляет четыре twin-модуля эквивалентности:
  control store, protection, memory subsystem, instruction event.
- `HardwareIoProfile` и `InterruptDelivery` остаются выключенными по умолчанию.
- S7-путь по умолчанию не тронут; финальные ворота пройдены: точный
  S7-компаратор `step=1365277`, `memory_diffs=0`, `PY 2502 CS 2502 equal=True`;
  полный `python -X utf8 -m unittest discover -s tests -q` — **989 тестов OK**.
- Отчёты перегенерированы под реестр 46/35: `reports/timing.json`,
  `reports/bom.json`, `reports/full-machine.json`; явные totals неизменны.
  `verified` не повышался, `hardwareOsBootProven` остаётся `false`.

---

## Источник: parallel-wave-5-plan

# Волна 5: явные netlist для доказанных логических блоков

Дата: 27.11.2026. База волны 4: 6 owner-ов приняты, 80 targeted-тестов OK,
15 тестов интеграции OK; финальные вороты закрыты: полный `discover` —
**989 тестов OK**, точный S7 `step=1365277`, `memory_diffs=0`, 2502/2502.
Реестр волны 4 — **46 блоков** (35 без явного netlist), явные totals
3751 NAND / 944 пакета / 25 запасных секций / depth 108. Волна 5 не меняет
S7-путь.

## Цель

Волна 4 доказала логическую эквивалентность, но seaworthy ли это железо —
нужны **явные NAND-графы**, а не оценки GE. Волна 5 превращает отобранные
twin-контракты в netlist-модули с честными `resources()` и cross-check на
канонический путь. Модуль остаётся reference/observe, пока не доказана
интеграция; `verified` не присваивается.

## Матрица владения

| Owner | Новые файлы | Не трогает |
|---|---|---|
| A | `chips/control_store_decoder_netlist.py`, `tests/test_control_store_decoder_netlist.py` | всё остальное |
| B | `chips/protection_decision_netlist.py`, `tests/test_protection_decision_netlist.py` | всё остальное |
| C | `chips/memory_arbiter_netlist.py`, `tests/test_memory_arbiter_netlist.py` | всё остальное |
| D | `chips/interrupt_delivery_netlist.py`, `tests/test_interrupt_delivery_netlist.py` | всё остальное |
| E | `chips/extracode_decode_netlist.py`, `tests/test_extracode_decode_netlist.py` | всё остальное |
| F | `chips/instruction_event_netlist.py`, `tests/test_instruction_event_netlist.py` | всё остальное |
| Integration | `chips/machine_netlist.py`, `chips/full_machine_netlist.py`, `chips/machine_core.py`, `tests/*integration*`, docs, отчёты | новые модули не переписывает |

Агенты **не** меняют `netlist.py`, `register_map.py`, `chip_specs/*.json`,
`machine_core.py`, S7-тесты, docs, чужие блоки и файлы волны 4.

## Общие правила

1. Сначала прочитать `.opencode/skills/digital-twin-netlist/SKILL.md` и
   `docs/b-acceptance.md`; guideline — skill, а не догадка.
2. Использовать реальный `chips/netlist.py`: `Circuit`, `nand`, `mux2`,
   `bus_inputs`, `Logic`. Никаких combinational feedback и «виртуальных вентилей».
3. Один владелец состояния — существующий `RegisterBank`/`MemoryBlock`/store.
   Новый netlist — observe/reference; он не подменяет канонический путь.
4. `build_circuit()` возвращает свежий `Circuit`; `resources()` даёт
   `nand_gates`, `packages`, `depth`, `unused_nand_sections` (K155LA3, 4 секции).
   Никаких GE-оценок и ns без паспорта.
5. `report()` содержит schema, block, compared/mismatches, resources,
   assumptions, unmodelled, `timing_status="unknown"`, `verified=False`.
6. X/Z не превращаются в 0. Неподдерживаемый opcode/unit/vector — явный
   отказ/отдельный unsupported-сигнал, не silent skip.
7. Только targeted tests; полный `discover`, S7 и block suite — интегратор.

## Задачи

### A. Control store decoder/ROM

- Явная NAND-сеть адреса 9 бит → 320 строк × 48 бит_CONTROL_WORD, сверка со
  всеми 320 записями `ControlStore` и `encode_control_word`.
- Историческая микропрограмма и конкретный K573 не заявляются; только проектное
  допущение RPK→SPOP→IZOP→retire и general clear.
- Тесты: 320 адресов, все 48 битов, round-trip encode/decode, детерминизм,
  mismatch-запись, create-only export, отсутствие мутаций.

### B. Protection decision network

- NAND-сеть для zero operand, RZ/RP, M17 AssignmentBlocked/ProtectionBlocked,
  supervisor 1..7, privilege/cause/vector/return word/saved flags.
- Сверка с `ProtectionEquivalence` и `MemoryBlock.mapping`; panel/device I/O —
  явные unmodelled/unsupported; guest handler не выполняется.
- Тесты: направленные векторы, границы, pseudorandom поток, no mutation.

### C. Memory arbiter network

- NAND-сеть грантов CPU/DMA/refresh и публикации store buffer; один
  `MemoryBlock`/банк, логические тики, без ns.
- Сверка с `MemorySubsystemEquivalence`: read/write, remap, protected,
  refresh priority, DMA, store buffer, no loss, reset.
- Тесты: grant/stall vectors, FIFO order, mismatch record, no second memory.
- Известное ограничение канонического `MemorySubsystemEquivalence`: два
  отложенных write в один физический адрес дают ложный `tick.deferred`
  mismatch. Волна 5 не меняет канонический модуль; её тесты используют разные
  адреса, а ограничение остаётся явным unmodelled-пунктом, не `verified`.

### D. Interrupt delivery network

- NAND-сеть для проверки vector 0x140, latch cause, stop-decision и supervisor
  entry enable; 0x141 отклоняется явно, не подменяется.
- Сверка с `InterruptDelivery` и `SupervisorBlock.accept_internal_interrupt`;
  ack/retain остаётся за контроллером, guest handler не исполняется.
- Тесты: main/peripheral/external, ProtectionFault, halt policy, reset,
  unsupported vector, no silent skip.

### E. Extracode decode network

- NAND-сеть классификации `*70` disk/drum, `*74` halt и явных unsupported
  `*64/*50/*61/*51..*56/*63/*65/*67/*71..*73/*75/*76`.
- Диски 24–39, барабаны 0/1; control word из eff/M14 (eff==0 → A) по ABI.
- Сверка с `HardwareIoProfile`, `HardwareIoPath` и `UvuBlock`; host-устройства,
  BlockIo и tape не imports/не подменяются.
- Тесты: supported/unsupported, unit boundaries, M14/A, raw memory callbacks,
  no host file, mismatch record.

### F. Instruction event ALU/sequence network

- NAND-сеть только для `a+x`, `a-x`, `ita`, `vjm`, `xta`, `xtr`: decoded fields,
  EA, ALU result/carry, next K/H, proposed writes.
- X/Z остаются unknown; остальные opcode — `UnsupportedInstruction`.
- Сверка с `InstructionEventEquivalence` (201 сравнение) и serial executor.
- Тесты: carry/wrap, K/H pair, X/Z, unsupported, no bank mutation.

## Интеграция

1. Принять A–F по одному: только targeted tests.
2. Добавить explicit-строки в `machine_netlist` и `/_EXPLICIT_TESTS` в
   `full_machine_netlist`; пересчитать totals/gaps.
3. Обновить `tests/test_full_machine_netlist.py` и, если нужно,
   `tests/test_block_integration.py`; registry-тесты остаются честными.
4. Подключение к `BlockMachine` — только после отдельного доказательства, что
   netlist не становится вторым исполнителем. По умолчанию status `separate`
   или `observe-only`.
5. Финал: полный `discover`, exact S7, block suite, docs/readiness, artifacts.

## Ворота приёмки

- targeted tests каждого модуля — OK;
- S7: `step=1365277`, `memory_diffs=0`, 2502/2502;
- block: 14/14, 0 errors;
- реестр: 17 explicit netlist-блоков, явные totals пересчитаны из Circuit;
- полный набор: без падений;
- `verified` не повышается без паспортов;
- `hardwareOsBootProven` остаётся `false`.

## Стоп-условия

Остановить волну, если агент меняет чужой файл, netlist содержит обратную
связь, resources() не совпадает с Circuit, расхождения исправляются молча,
появляется ns/timing без паспорта или S7 расходится.

## Итог интеграции (27.11.2026)

- A–F приняты по одному; каждый агент изменил только свои два файла.
- Targeted: control 7, protection 14, memory 20, interrupt 16, extracode 10,
  instruction event 8 — итого **75 новых тестов OK**. Сверки: 37117 /
  14229 / 456 / 47 / 32 / 201 сравнение, `mismatches=0`.
- Интеграция в `machine_netlist.py`, `full_machine_netlist.py`, `bom_json.py`
  и тесты реестра: **71 тест OK**. Новые строки — `separate` observer-графы,
  не подключённые к `BlockMachine`; S7-путь не изменён.
- Реестр: **52 блока**, из них **17 explicit** и **35 без явного netlist**;
  явные totals из свежих `Circuit`: **22135 NAND / 5542 пакета K155LA3 /
  33 запасные секции / 20 цепей / max depth 136**.
- Отчёты перегенерированы: `reports/full-machine.json` (52/17/35),
  `reports/bom.json` (5542/22135/33), `reports/timing.json` (20 paths).
- `verified` не повышался, `timing_status="unknown"` у всех шести графов,
  `hardwareOsBootProven` остаётся `false`; `verified=False` у каждого.
- Финальные вороты пройдены: точный S7 `step=1365277 halted=True unhandled=()`,
  `memory_diffs=0`, `PY 2502 CS 2502 equal=True`; полный
  `python -X utf8 -m unittest discover -s tests -q` — **1064 теста OK**
  (989 базы + 75 новых). `tests.test_block_integration` и `tests.test_s7_boot`
  отдельно: **20 тестов OK**.

---

## Источник: parallel-wave-6-plan

# Волна 6: B-logical 100% — явные netlist для оставшихся управляющих блоков

Дата: 27.11.2026. База: волна 5 закрыта — **1064 теста OK**, точный S7
`step=1365277`, `memory_diffs=0`, 2502/2502; реестр **52 блока**, из них
17 explicit; явные totals **22135 NAND / 5542 пакета K155LA3 / 33 spare /
depth 136 / 20 цепей**. Глобальная готовность **36,0%**, контур B **60%**,
S7 **12%**, `hardwareOsBootProven: false`.

## Цель и граница «100%»

Цель пользователя — **B-logical 100%**, то есть 100% явных netlist-графов
и сверок для всех блоков, которые имеют смысл как цифровая логика целевой
машины. Это **не** B-verified: первичные паспорта, pinout, RAS/CAS,
setup/hold и ns-задержки по-прежнему отсутствуют, поэтому `verified` и
`hardwareOsBootProven` не поднимаются.

Классификация 35 блоков без явного netlist на базе волны 5:

### Netlist-пригодные: 16 блоков (цель 100%)

| Волна | Блоки |
|---|---|
| 6 | `interrupt_controller`, `pipeline_control`, `memory_refresh`, `clock_reset`, `error_control`, `timer_block` |
| 7 | `console_io`, `memory_buffers`, `panel_block`, `hardware_io_path`, `event_loop`, `extracode_dispatch` |
| 8 | `mass_storage`, `uvu_transfer`, `floating_arithmetic`, `vcore` |

### Явные исключения: 19 блоков

| Категория | Блоки | Почему не netlist |
|---|---|---|
| Инвентарь/оракул/интеграция | `decoder`, `register_map`, `machine_core`, `candidate_models`, `dub_coverage`, `full_machine_netlist` | хостовый справочник, статический аудит или склейка, а не логический блок машины |
| Хостовый сервис | `block_io` | `*64/*70` остаются hosted; их hardware-классификация уже дана `extracode_decode_netlist` |
| Уже покрыты графами волны 5 | `control_store`, `instruction_event`, `protection`, `memory_subsystem`, `control_store_equivalence`, `protection_equivalence`, `memory_subsystem_equivalence`, `instruction_event_equivalence`, `hardware_io_profile`, `interrupt_delivery` | контракт каждого уже сверен явным NAND-графом (A–F волны 5); второй граф был бы вторым исполнителем |
| Статические носители | `drum`, `disk_format` | образы и формат зон/заголовков — данные, а не вентили; логика доступа уже в `mass_storage`/`uvu_transfer` |

Исключения остаются в реестре как `no-netlist`/`logical` с честными
`unmodelled`, а не превращаются в блоки с нулевым числом вентилей.

## Матрица владения волны 6

| Owner | Новые файлы (только эти два) | Канонический образец для сверки |
|---|---|---|
| A | `chips/interrupt_controller_netlist.py`, `tests/test_interrupt_controller_netlist.py` | `chips.interrupt_controller`, тесты `tests/test_interrupt_controller.py` |
| B | `chips/pipeline_control_netlist.py`, `tests/test_pipeline_control_netlist.py` | `chips.pipeline_control`, `tests/test_pipeline_control.py` |
| C | `chips/memory_refresh_netlist.py`, `tests/test_memory_refresh_netlist.py` | `chips.memory_refresh`, `tests/test_memory_refresh.py` |
| D | `chips/clock_reset_netlist.py`, `tests/test_clock_reset_netlist.py` | `chips.clock_reset`, `tests/test_clock_reset.py` |
| E | `chips/error_control_netlist.py`, `tests/test_error_control_netlist.py` | `chips.error_control`, `tests/test_error_control.py` |
| F | `chips/timer_block_netlist.py`, `tests/test_timer_block_netlist.py` | `chips.timer_block`, `tests/test_timer_block.py` |
| Integration | `chips/machine_netlist.py`, `chips/full_machine_netlist.py`, `chips/bom_json.py`, тесты реестра, docs, отчёты | новые модули owner-ов не переписывает |

Агенты **не** меняют `netlist.py`, канонические блоки, `chip_specs/*.json`,
`machine_core.py`, S7-тесты, docs, чужие файлы и файлы волн 4–5.

## Общие правила (наследуют волну 5)

1. Прочитать `.opencode/skills/digital-twin-netlist/SKILL.md` и
   `docs/b-acceptance.md`.
2. Реальный `chips/netlist.py`: `Circuit`, `nand`, `mux2`, `bus_inputs`, `Logic`.
   Никаких combinational feedback и «виртуальных вентилей».
3. Один владелец состояния — существующий блок/`RegisterBank`. Новый граф —
   observe/reference, не подменяет канонический путь; записи — только proposals,
   если блок канонически не владеет записью.
4. `build_circuit()` возвращает свежий `Circuit`; `resources()` даёт
   `nand_gates`, `packages`, `depth`, `unused_nand_sections` (K155LA3, 4 секции).
   Никаких GE-оценок, ns или частотных утверждений без паспорта.
5. `report()` содержит `schema`, `block`, `compared`, `mismatches`,
   `resources`, `assumptions`, `unmodelled`, `timing_status="unknown"`,
   `verified=False`; детерминизм и create-only export.
6. X/Z не превращаются в 0. Неподдерживаемый сигнал/вектор — явный отказ,
   не silent skip.
7. Только targeted tests; полный `discover`, S7 и block suite — интегратор.

## Ворота приёмки

- targeted-тесты каждого owner-а — OK; сверка с каноническим блоком без мутаций;
- registry-тесты после интеграции — OK, totals пересчитаны из свежих `Circuit`;
- S7: `step=1365277`, `memory_diffs=0`, 2502/2502; block: 14/14, 0 errors;
- полный `discover`: 1064 + новые тесты, без падений;
- `verified` не повышается, `hardwareOsBootProven` остаётся `false`.

## Стоп-условия

Остановить волну, если агент меняет чужой файл, граф содержит обратную связь,
`resources()` не совпадает с `Circuit`, расхождения исправляются молча,
появляется ns/timing без паспорта, второй граф начинает исполнять логику или
S7 расходится.

## Итог интеграции (27.11.2026)

- A–F приняты по одному; каждый агент изменил только свои два файла.
- Targeted: interrupt controller 19, pipeline control 12, memory refresh 19,
  clock/reset 17, error control 18, timer block 18 — итого **103 новых теста OK**.
  Сверки: 3446 / 12847 / 1920 / 7920 / 22077 / 5470 сравнений, `mismatches=0`.
- Реестр: **58 блоков**, из них **23 explicit** и **35 без явного netlist**;
  явные totals из свежих `Circuit`: **28609 NAND / 7164 пакета K155LA3 /
  47 запасных секций / 26 цепей / max depth 136**. Registry-тесты **71 OK**.
- B-logical-покрытие: **6 из 16** netlist-пригодных блоков; 19 блоков остаются
  явными исключениями. Графы `separate`, `verified=False`,
  `timing_status="unknown"`; S7-путь не тронут.
- Отчёты перегенерированы: `reports/full-machine.json` (58/23/35),
  `reports/bom.json` (7164/28609/47), `reports/timing.json` (26 paths).
- Финальные вороты пройдены: точный S7 `step=1365277 halted=True unhandled=()`,
  `memory_diffs=0`, `PY 2502 CS 2502 equal=True`; полный
  `python -X utf8 -m unittest discover -s tests -q` — **1167 тестов OK**
  (1064 базы + 103 новых). `verified` и `hardwareOsBootProven` не подняты.

---

## Источник: parallel-wave-7-plan

# Волна 7: B-logical 100% — I/O, события и диспетчирование

Дата: 27.11.2026. План следующей волны после волны 6. Волна 6 принята: 103
targeted-теста OK, реестр 58 блоков / 23 explicit, B-logical-покрытие 6 из 16;
правила и ворота те же, что в
[`archive/parallel-waves.md`](archive/parallel-waves.md).

## Цель

Закрыть ещё шесть netlist-пригодных блоков из 16:
`console_io`, `memory_buffers`, `panel_block`, `hardware_io_path`,
`event_loop`, `extracode_dispatch`. После волны 8 останутся четыре
(`mass_storage`, `uvu_transfer`, `floating_arithmetic`, `vcore`) и будет
достигнут B-logical 100% для всех netlist-пригодных блоков реестра.

## Матрица владения

| Owner | Новые файлы (только эти два) | Канонический образец |
|---|---|---|
| A | `chips/console_io_netlist.py`, `tests/test_console_io_netlist.py` | `chips.console_io`, `tests/test_console_io.py` |
| B | `chips/memory_buffers_netlist.py`, `tests/test_memory_buffers_netlist.py` | `chips.memory_buffers`, `tests/test_memory_buffers.py` |
| C | `chips/panel_block_netlist.py`, `tests/test_panel_block_netlist.py` | `chips.panel_block`, `tests/test_panel_block.py` |
| D | `chips/hardware_io_path_netlist.py`, `tests/test_hardware_io_path_netlist.py` | `chips.hardware_io_path`, `tests/test_hardware_io_path.py` |
| E | `chips/event_loop_netlist.py`, `tests/test_event_loop_netlist.py` | `chips.event_loop`, `tests/test_event_loop.py` |
| F | `chips/extracode_dispatch_netlist.py`, `tests/test_extracode_dispatch_netlist.py` | `chips.extracode_dispatch`, `tests/test_extracode_dispatch.py` |

## Специфика задач

- **A console_io**: FIFO/порты консолей, принтеров, перфоленты и serial;
  границы буфера, order-preserving приём/передача, без host-устройств и ns.
  Host-файлы и wrap-адаптеры остаются unmodelled.
- **B memory_buffers**: BRCH/BRS/BAS как единственный владелец ячеек;
  explicit grant/valid/ready, tag search, recency/replacement в виде NAND-решений;
  второй буфер/кэш не создаётся, fetch admission остаётся за каноническим блоком.
- **C panel_block**: logical panel controls и register lamps, debounce как
  логические такты (не RC/напряжения), скошенные/неопределённые входы не
  превращаются в 0; физические переключатели и подсветка — unmodelled.
- **D hardware_io_path**: явная классификация пути E70 disk/drum и `*74`,
  unit-границы, raw-memory callbacks; BlockIo/DubnaIO/host-файлы/tape не
  импортируются; сверка с `hardware_io_path` и `hardware_io_profile` без
  подмены S7.
- **E event_loop**: детерминированный порядок равновременных событий,
  монотонность времени, отказ от scheduling в прошлом, delta-шаги; без
  wall-clock, таймеров ОС и второго планировщика.
- **F extracode_dispatch**: таблица диспетчеризации и классификация
  supported/unsupported, явный отказ для
  `*64/*50/*61/*51..*56/*63/*65/*67/*71..*73/*75/*76`, права доступа и
  unit-границы; гостевые обработчики не исполняются.

## Общие правила и ворота

Как в [`archive/parallel-waves.md`](archive/parallel-waves.md): только два файла
на owner, реальный `Circuit`, без combinational feedback, `verified=False`,
`timing_status="unknown"`, `resources()` из свежего `Circuit`, `report()` с
`compared/mismatches/resources/assumptions/unmodelled`, детерминизм и
create-only export, только targeted-тесты. Интеграцию, полный `discover`,
S7-компаратор и отчёты делает главная сессия; `hardwareOsBootProven` не меняется.

## Стоп-условия

Те же: чужой файл, обратная связь, расхождение resources, молчаливое
исправление mismatch, ns/timing без паспорта, второй исполнитель или расхождение
S7 — волна останавливается.

---

## Источник: parallel-wave-8-plan

# Волна 8: B-logical 100% — носители, транспорт и арифметика

Дата: 27.11.2026. План завершающей волны B-logical. База уточняется по факту
приёма волн 6–7; правила и ворота те же, что в
[`archive/parallel-waves.md`](archive/parallel-waves.md).

## Статус: принято

Все четыре owner-а приняты и интегрированы в реестр:

| Owner | Блок | Тесты | compared | NAND | пакеты | depth | spare |
|---|---|---:|---:|---:|---:|---:|---:|
| A | `mass_storage_netlist` | 17 OK | 7619, 0 mismatches | 1657 | 415 | 78 | 3 |
| B | `uvu_transfer_netlist` | 16 OK | 1547, 0 mismatches | 2094 | 524 | 56 | 2 |
| C | `floating_arithmetic_netlist` | 19 OK | 12950, 0 mismatches | 2733 | 684 | 194 | 3 |
| D | `vcore_netlist` | 17 OK | 1532, 0 mismatches | 4384 | 1096 | 132 | 0 |

Итого по волне 8: **69 targeted-тестов OK**. Вместе с волнами 5–7 это закрывает
**B-logical 16/16** netlist-пригодных блоков. Все графы `separate`,
`timing_status="unknown"`, `verified=False`; канонические модули — единственные
владельцы состояния. 19 блоков остаются явными исключениями.

Финальные ворота после волн 7–8: полный `discover` — **1348 тестов OK**;
точный S7 `step=1365277 halted=True unhandled=()`, `memory_diffs=0`,
`PY 2502 CS 2502 equal=True`; full-machine registry **68 блоков / 33 explicit /
35 logical-no-netlist** (статусы `integrated=7, observe-only=2, separate=24,
logical=19, no-netlist=16`); explicit NAND BOM **47953 NAND / 12003 пакетов
K155LA3 / 59 spare / depth 194 / 36 timing paths**. **B-verified не закрыт**:
паспорта, pinout, RAS/CAS, setup/hold и ns недоступны; `hardwareOsBootProven`
остаётся `false`.

## Цель

Закрыть последние четыре netlist-пригодных блока:
`mass_storage`, `uvu_transfer`, `floating_arithmetic`, `vcore`. После приёмки
все 16 блоков из классификации волны 6 получили явные NAND-графы; 19 блоков
остались честно помеченными исключениями. Это **B-logical 100%**, не B-verified.

## Матрица владения

| Owner | Новые файлы (только эти два) | Канонический образец |
|---|---|---|
| A | `chips/mass_storage_netlist.py`, `tests/test_mass_storage_netlist.py` | `chips.mass_storage`, `tests/test_mass_storage.py` |
| B | `chips/uvu_transfer_netlist.py`, `tests/test_uvu_transfer_netlist.py` | `chips.uvu_transfer`, `tests/test_uvu_transfer.py` |
| C | `chips/floating_arithmetic_netlist.py`, `tests/test_floating_arithmetic_netlist.py` | `chips.floating_block`, `tests/test_floating_block.py` |
| D | `chips/vcore_netlist.py`, `tests/test_vcore_netlist.py` | `chips.vcore`, `tests/test_alu_block.py`, `tests/test_register_map.py` |

## Специфика задач

- **A mass_storage**: E70 disk/drum facade, выбор unit, каналы, read-only и
  unsupported — явные отказы; host-образы, монтирования и файлы остаются
  unmodelled, гостевой обработчик не исполняется.
- **B uvu_transfer**: явная NAND-сеть переноса сервисных/данных слов по
  каналам УВУ с сохранением hosted-границы S7; никакой подстановки гостевого
  кода, host-устройств и реальных таймингов.
- **C floating_arithmetic**: порядок exponent/mantissa, нормализация, flags и
  сравнение как явные решения; канонический `FloatingAlu` остаётся владельцем
  состояния, три уже существующие aligner-цепи не дублируются.
- **D vcore**: логические примитивы `GateCore`/`VRegister` и операции
  ADD/SUB/REVSUB/PASS_A/PASS_B/AND/OR/XOR как NAND-граф; 52-битный `au.datapath`
  и ALU-опции не заменяются, X/Z сохраняются.

## Общие правила и ворота

Как в [`archive/parallel-waves.md`](archive/parallel-waves.md): только два файла
на owner, реальный `Circuit`, без combinational feedback, `verified=False`,
`timing_status="unknown"`, `resources()` из свежего `Circuit`, `report()` с
`compared/mismatches/resources/assumptions/unmodelled`, детерминизм и
create-only export, только targeted-тесты. Интеграцию, полный `discover`,
S7-компаратор и отчёты делает главная сессия; `hardwareOsBootProven` не меняется.

## Стоп-условия

Те же: чужой файл, обратная связь, расхождение resources, молчаливое
исправление mismatch, ns/timing без паспорта, второй исполнитель или расхождение
S7 — волна останавливается.

