# Чеклист готовности Gate машины

Дата: 29.11.2026. Документ — рабочий журнал перехода от изолированных
gate-level срезов к машине, которая сама загружает гостевую ОС и выполняет
Dhrystone. Поопкодная матрица «что gated, что нет» находится в
[`gate-opcode-checklist.md`](gate-opcode-checklist.md). Отмеченный чекбокс [`x`]
означает **только** то, что указанное доказательство получено; он не повышает
`verified` и не означает hardware boot. Для пунктов без доказательства статус
остаётся `[ ]`.

Правила отметки:

- `[x] executed` — прогон воспроизведён, сравнение/тест приведён, но граница
  полной машины или железа не доказана;
- `[x] verified` — только если есть независимый эталон на согласованных
  границах и явно указан Comparative scope;
- `[ ] blocked` — нет реализации, нет доказательства или есть принципиальное
  ограничение текущего контура;
- native ISA boot (`13376911` half-steps, `1337/1337`) — отдельный
  диагностический путь и **не** является gate-level/hardware boot.

## 1. Структурные блоки

- [x] `adder` — 4-битный NAND-сумматор → register → DFF; 58 NAND, 16 link,
  4 DFF; Python↔C# trace 20 half-steps, `stateSha256 =
  a5c3dd48facf21ed5f916d0ae979091fead570e6aea6c1d8038d1f68b26fa51f`.
- [x] `kh` — NAND K(15)+H(1) next-state; 312 NAND, 64 link, 16 DFF;
  Python↔C# trace, `stateSha256 =
  b18ff078089b719715e6ad40459ad6d6cf3642910e499ec65f826b33a90db999`.
- [x] `fetch_decode` — NAND decode 80 опкодов, K/H/W/opcode/EA/reg/long;
  263 NAND, 107 link, 67 DFF; oracle `DecodeBlock`/`FetchUnit`;
  `stateSha256 =
  1d5e2dfc24ed551d56e08f9a91e0323e725dd4b9d6aed903deacc70701ed096e`.
- [x] `memory` — NAND 32:1 приписки/защиты, 8:1 mux, 8×50 слов; 673 DFF;
  стресс 323 такта, 235 550 сравнений состояний; `status=executed`, не
  `verified`, потому что `prot` наблюдается, но не запрещает запись.
- [x] `address_bridge` — EA/RP/RZ/phys/prot, 223 DFF, 207 pre / 223 post;
  page-map oracle; `stateSha256 =
  bd6f1785fc0de5879dd62824966cdddf2b58712ebc3b26558351dec797620f7c`.
- [x] `register_file` — 8×50 `BRZ` + 50-битный mux чтения, 450 DFF;
  oracle `RegisterBank(IntCell)`; `stateSha256 =
  d2b6d32df6970e5293345423d93023cdcc090117da3c86d96431752b44ccb6a3`.
- [x] `microsequence` — 71 DFF: стадия, opcode, kind, 7 стробов, 4 флага,
  48-битный `UCOMMAND`; 1376 NAND, 14 pre / 13 mid / 71 post; oracle
  `MicrocodeBlock`/`ControlStore`/`decoder`; trace hash
  `f921373126f991e9565d72dd6e0b7efed41cf17357cf0736a13eecaae140e49e`.
- [x] `alu52` — 165 DFF: A/B/result/op/raw flags; 5636 NAND, 386 link
  (116 pre / 105 mid / 165 post); oracle `AluBlock.gate_*`, 72 differential
  step; trace hash `41f1bf8f73b8eb0ef5b3e94c02d8ef5336354b6cca5b9457319e4662a240d362`.
- [x] `dram_control` — 148 DFF: addr/write-data/read-data/RAS/CAS/WE,
  row/col/refresh, arbiter, status; 2804 NAND, 329 link; 320 тактов против
  integer-oracle; trace hash
  `85b80fcf1cd5aa0604d76072cc0a2f83389c359fb5788c392fd9254ca99006ea`.
- [x] `guest_io` — 165 DFF: vector/command/guest word/status/flags/accom;
  1138 NAND, 234 link; data-only oracle `native_supervisor`; hosted `*64/*50/*70`
  дают `unsupported=1`; trace hash
  `61ea28f953fd7d7d73298a4e9ebe592d0e85366d4826c27befcefa1491a25f03`.
- [x] `arch_address` — 358 DFF: A/Y 48+48, R 6, канонический C 15, ApplyC 1,
   M1..M15 15×15 и EA 15; M0 — проводной ноль, C/M16 не дублируется;
   979 NAND, 874 link; oracle `AddressUnit.effective` на граничных и
   псевдослучайных векторах; Python↔C# trace
   `762af90fb02c014bee012e5b74bbca8e916346483749df5802ff420cc3adc95a`.

## 2. Интеграция в одну gate-машину

- [x] Единый v2 формат `BESMGATE`, `version=2`, явный `slice.kind` и
  `front_blocks` в манифесте; старые v2-манифесты без `kind` читаются как
  `adder`.
- [x] CPU-only композит `chips/gate_composite.py`: 37 схем, 2102 DFF, 40 395
  NAND, 6879 links, 7117 портов, `front_blocks=14`; устройства и guest-I/O
  вынесены из NetList и остаются программными.
- [x] Явные cross-block link: `fd_ea/fd_reg → arch_io`, gate-вычисленный
  `arch_ea → mem_io.a/dram_io.addr`, `arch_a → mem_io.d/rf_io.data`,
  `mem_dout → dram_io.data`, `mem_phys0..2 → alu_operand.sel`,
  `mem_word0b..7b → alu_operand.w0..w7`, `alu_operand.b → alu_io.b` (mid),
  `rf_dout → store.reg/alu_io.a`, `alu_r → store.alu`, microsequence
  strobes→load/write/start, reset→все clear. Дополнительные execution-glue
  читают `fd_op/fd_reg/fd_ea` и M/C/ApplyC, комбинационно вычисляют EA и
  управляют A/Y/R/M writeback, branch, stack-address и halt/trap.
- [x] Два дополнительных DFF-	registration latch: 24-bit half-word и 50-bit
  store word, чтобы обойти единственную глобальную mid-фазу v2. Это проектное
  допущение, не скрытый Python-регистр.
- [x] Порядок link-фаз исправлен: межблочные `root_links` применяются **до**
  внутренних `child_links`, иначе микропоследователь читал синтетические
  `fault/completion_held` до переопределения реальными сигналами.
- [x] Python reference и C# runner дают одинаковый 20-step trace;
  `stateSha256 = be9ff8c0d1f8ff35c32579437a041dba164cc8d72e51e92056b02e7916b0e835`,
  binary SHA-256
  `ef057244b5ba7bc114b98a4ab9b61650a3bd059e2344d634ec65a994dfe7bd52`,
  `frontBlocks=14`, `guestExecution="none"`, `verified=false`,
  `hardwareOsBootProven=false`, `timingStatus="unknown"`.
- [x] C# `--machine-verify` — основной structural NetList verifier: topology,
  single-driver wires, ports, external inputs, DFF load/hold/clear и
  repeatable state в `MachineNetlistVerifier`; Python в этом вызове не
  исполняется. `tests/test_gate_csharp_netlist_verify.py` — 2 OK.
- [x] C# `--machine-phase-check` — `GatePhaseContract` снимает
  RPK/PVR/SPOP/IZOP/RETIRE, `fd_w/fd_op/fd_ea/fd_reg`, `fetch_data`,
  `mem_dout/mem_phys` и возвращает машинно-читаемые ошибки фазового контракта.
  Разделённая шина `root.fetch_data` зафиксирована в NetList.
- [x] `Host/GateSoftwareMemory.cs` — программная 32K×48 память для gate CPU:
  заполняет 8-словное окно из текущего EA и переносит `us_izop`-запись обратно.
  Это device-слой, не второй ISA-исполнитель; полного 32K×50 с RAS/CAS/refresh
  в gate NetList по-прежнему нет.
- [x] Name-based composite driver mirror Python↔C# проверен отдельным тестом
  `tests/test_gate_composite_driver.py`.
- [x] `executed`: 7 command-boundary в `tests/test_gate_one_command.py` —
  `atx`, `aax`, `aex`, `aox`, `atx5`, `aax5`, `aox7`. Functional oracle
  `besm6_core.execute_half` сверяет A/Y/R и память; тест засевает gate-владельцев
  `arch_a/arch_y/arch_r`, `fd_w/hw/fd_op`, `fd_ea/arch_ea`, все восемь
  `mem_word0b..7b` и `mem_phys0..2`. 5-step Python↔C# trace совпадает;
  финальные hashes: `atx dfd877…`, `aax 60052b…`, `aex 5724f4…`,
  `aox 22782a…`, `atx5 54b4ee…`, `aax5 c87ba4…`, `aox7 5755bb…`.
- [x] `executed`: 10 команд в `tests/test_gate_extended_commands.py` —
  `utm`, `ati`, `ita`, `uj`, `uza`, `u1a`, `vlm`, `stop`, `asn` (gate trap),
  `ntr`; oracle/архитектурные поля и Python↔C# trace.
- [x] `executed`: 80/80 опкодов распознаются NAND-матрицей; 17 исполняются на
  command boundary, 14 частично, 3 дают gate halt, 46 дают explicit gate trap.
  Это не `verified` полной ISA-программы.
- [ ] Полный тактовый/конвейерный протокол между блоками согласован не только
  по link-фазам, но и по реальным стробам готовности/ожидания/фиксации
  результата.
- [ ] Композитная машина исполняет полный набор из 80 опкодов с записью
  результата в BRZ/память и сверкой с C# oracle на архитектурной границе.
  Сейчас 17 команд `executed`, 14 частично, 46 дают trap; C/M/ApplyC и
  BRZ-write проверены не на всех командах. Встроенный NAND mux физического
  адреса структурно готов и проверен отдельной таблицей истинности, но в
  композитном контуре физический адрес засевается тестом.
- [ ] Композитная машина исполняет связку команд, brush/переходы и
  самомодификацию без host-помощи.

## 3. Память и адресация

- [x] Логическая page-map/приписка/защита проверена NAND-наблюдениями и
  адресным мостом.
- [x] Драма-FSM проверяет геометрию 256×128×50 = 32 768×50 и арбитраж как
  `assumption`.
- [ ] Реальный массив 32К×50 слов с RAS/CAS и refresh подключён к композитной
  машине, а не заменён 8-словным logical memory slice.
- [ ] Электрические RAS/CAS timing, pinout и конфликты арбитража подтверждены
  спецификацией или измерением.
- [ ] Store buffer, защита и приписка запрещают запись/чтение на гарвардской
  границе, а не только формируют наблюдаемый бит `prot`.

## 4. Управление и ISA

- [x] Микропоследовательность RPK/PVR/SPOP/IZOP/retire и 48-bit `UCOMMAND`
  собраны в NAND и сверены с project codec.
- [ ] Историческая/полная микропрограмма для всех 80 opcodes зафиксирована как
  gate-level ROM/control store и проверена на всех переходах.
- [ ] Исполнение команд (АУ, floating, сдвиги, сравнения, переходы,writes,
  extracode) идёт внутри gate-контура, а не через Python/C# handler.
- [ ] Неподдержанные команды, режимы и прерывания завершаются явной
  диагностикой Gauss/S7-совместимым образом.

## 5. Guest I/O и загрузка

- [x] Guest-I/O slice остаётся отдельным data-only диагностическим срезом и
  **не входит** в CPU NetList; устройства, media, handlers и обвязка к ним
  программные, как сейчас.
- [ ] Gate-машина загружает реальный загрузочный образ через гостевой handler,
  а не через экспорт C# boot state в Python-память.
- [ ] Initial registers/память/носители/режим получения данных сверены с
  C# export на границе `prepared → executed`.
- [ ] Extracode передаёт управление гостевому обработчику ОС без вызова
  Python/C#-сервиса дляguest-работы.
- [ ] Gate-level boot доходит до устойчивого состояния после задания:
  воспроизводимая загрузка, выполненное задание, проверенный вывод, состояние
  носителей, работоспособность после задания. Сейчас C# gate CPU + 32K software
  memory загружает fixture и проходит первые half-steps; интерфейс разделён
  на `root.fetch_data` и operand-окно SPOP, но C# `--machine-phase-check`
  фиксирует рассогласование `fd_w/fd_op` и `mem_dout/mem_phys`. Это не
  boot/Dhrystone.
- [ ] POLY/Functional S7 results не подменяются hardware boot; разница между
  `executed` и `verified` отражена в отчёте.

## 6. Dhrystone

- [ ] Образ Dhrystone выбран, источник/контрольные суммы и формат зафиксированы.
- [ ] Dhrystone загружен в gate-машину тем же путём, что и ОС/пользовательская
  программа, без host-side вычисления результата.
- [ ] Программа выполнена до терминального состояния, вывод и счётчики
  сравнены с C# oracle/functional harness на согласованных границах.
- [ ] Результат воспроизводим при повторном прогоне и не зависит от
  name-based synthetic driver или hosted-пути.
- [ ] Отдельно указаны такты/полушаги, тактовая модель и границы сравнения.

## 7. Отчётность и готовность

- [x] Все gate-отчёты имеют `guestExecution="none"`,
  `hardwareOsBootProven=false`, `verified=false`, `timingStatus="unknown"`.
- [x] Явные допущения собраны в [`gate-block-assumptions.md`](gate-block-assumptions.md)
  и в `ASSUMPTIONS`/`UNMODELLED` каждого нового блока.
- [x] hex/timestamp/BOM и pinout не выдаются за паспорт; `K155/K584/K565/K573`
  остаются кандидатами без подтверждённого корпуса/таймингов.
- [x] Готовность пересчитана по `docs/effort-forecast.md` **в конце этой задачи**:
  **38.4% → 38.4%**, дата **29.11.2026**. Доказательства: полный
  `unittest discover` **202 OK** (`1003.291s`), C# build `0/0`;
  80/80 decode, 17 команд `executed`, 14 частично, 3 halt, 46 trap;
  C# `--machine-verify` и software-memory fixture прошли. Это `executed`, а не
  `verified` ОС/Dhrystone.
- [ ] Полный hardware acceptance plan с BOM, timing_paths, fan-out и мощностью
  закрыт по [`hardware-implementation-plan.md`](hardware-implementation-plan.md).

## 8. Что считается закрытием основной цели

Основная цель считается достигнутой только когда **все** пункты раздела 5 и 6
имеют `[x] verified` или явно помеченный `[x] executed` с объяснением, почему
независимый oracle недоступен, при этом gate-контур не вызывает host для
guest-работы. Настоящий композитный прогон (`stateSha256 = be9ff8…`) является
лишь structural integration checkpoint; 19 command-boundary случаев — диагностические
тесты с внешним засевом gate-owned регистров и физического адреса. Непрерывный
Dhrystone прогон через gate CPU + software memory пока **не** является boot:
с разделённым fetch/operand-интерфейсом C# phase-check фиксирует рассогласование
`fd_w/fd_op` и `mem_dout/mem_phys`; reference на 500 инструкций — `K=22357`.
Это зафиксировано как blocker, а не как успех.
