# Чек-лист: что gated, что нет

Дата: 29.11.2026. Это рабочий чек-лист **композитной gate-машины**
(`chips/gate_composite.py`), а не functional/native симулятора. Основной
контур проверки — C# (`tools/GateSimCSharp`): он загружает `MachineNetlist`,
проверяет структуру и исполняет NAND/DFF. Python остаётся toolchain для
генерации NetList, фикстур и векторов.

`x` означает `executed`: команда прошла command-boundary test, oracle и
Python↔C# state trace. Это **не** `verified` гостевой ОС и не hardware boot.

## Обозначения

Первичный вердикт — один на opcode; он уточняется состоянием проверки.

| Знак | Значение |
|---|---|
| `o` | **Ordinary**: CPU-owned команда, распознаётся NAND-матрицей; `*36` — CPU-ветвь (`extracode_branch`), не запрос. |
| `e` | **Extracode request**: `*20`, `*21`, `*50..*77`; CPU только поднимает запрос и фиксирует M14=EA, гостевой handler не исполняется. |
| `s` | **Supervisor boundary**: `mod`, `ext`, `*33`, `*46`, `*47`, `ij`; в математическом режиме — trap, в привилегированном — handoff в supervisor, не halt. |
| `h` | **Gate halt**: только `stop`; это не trap и не IRQ. |
| `x` | Квалификатор состояния: command-boundary `executed` (oracle + Python↔C# trace). |
| `~` | Квалификатор состояния: gate-фрагмент есть, полный command-boundary тест отсутствует. |

Общего вердикта `trap` для валидных 80 опкодов нет: старая trap-default
таблица заменена разделением на ordinary / extracode_request / supervisor
boundary / halt в отдельной front-схеме `extracode_control`. Коды 80..127
вне проектной таблицы остаются `unsupported`.

Декод **всех 80 опкодов** gated: `decode_block` даёт 7-битный opcode, а
`_opcode_support_glue()` сравнивает `fd_op` со всеми 80 минтермами. Отличие
«декодировано» от «исполнено» ниже принципиально.

## Граница gate

Gate-контур — **только процессор**: A/Y/R/C/ApplyC/M/K/H, fetch/decode,
адресный тракт, ALU-подмножество, ветвления, stop/supervisor boundary и
диагностическое 8-словное окно памяти. Устройства, контроллеры, media,
гостевые обработчики экстракодов и обвязка к ним остаются программными/hosted,
как сейчас. Они не входят в этот NetList.

## Сводка

- **80/80 опкодов распознаны**: 47 `o` (включая `*36`), 26 `e`
  (`*20`, `*21`, `*50..*77`), 6 `s` (`mod`, `ext`, `*33`, `*46`, `*47`, `ij`),
  1 `h` (`stop`), **0 generic traps** для валидных кодов. Привилегированные
  команды дают trap только в математическом режиме.
- Диагностические command-boundary случаи: 7 базовых
  (`atx/aax/aex/aox`, `atx5/aax5/aox7`) и 12 extended
  (`utm/ati/ita/xta/utc/uj/uza/u1a/vlm/stop/asn/ntr`) — всего 19; это
  `executed` на границе команды, не полная ISA-программа и не boot.
- `a*x`/`a/x` реализованы как correctness-first комбинаторный NAND reference
  в отдельном блоке `alu_muldiv`; последовательная оптимизация не выполнена.
  `alu_arith`, `alu_exp`, `alu_muldiv`, `extracode_control` — отдельные
  front-схемы, подключённые через `early`-фазу формата v3.

Текущий композит: **43 схемы, 2103 DFF, 219 099 NAND, 8336 links,
54 788 функциональных корпуса КР1554ЛА3**, `front_blocks=18`,
`early_blocks=13`. Binary SHA-256
`acfbff8240252f2d4d8bb0f7c391977299e9e394d4fbd5092b0093403a150b29`;
20-step base state SHA
`5313595fa9e35a412fba56431b8bd00f83bd6b7a8bb8128139723f0c61222f8e`.
Корпус КР1554ЛА3 учитывается как функциональный четырёх-NAND эквивалент
(4×2И-НЕ), **`provisional-secondary`**: первичный ТУ/паспорт не найден,
`timingStatus="unknown"`, задержки и pinout не подтверждены. Вторичные
источники — [Bitran](https://bitran.ru/documentation/mikroskhemy/kr1554la3/),
[eandc](https://eandc.ru/catalog/kr1554la3/); полный перечень и конфликты —
в [`b-verified-evidence-pack.md`](b-verified-evidence-pack.md).

## Матрица по opcode

| # | opcode | class | verdict | состояние / что отсутствует |
|---:|---|---|:---:|---|
| 0 | `atx` | memory | o | `x`: A→memory, oracle + Python/C# trace |
| 1 | `stx` | memory | o | `~`: write-permit и M15 pop; полный A/stack test отсутствует |
| 2 | `mod` | privileged | s | supervisor boundary; trap только в математическом режиме; handoff в supervisor |
| 3 | `xts` | memory | o | `~`: store/push path есть; полный stack test отсутствует |
| 4 | `a+x` | arithmetic | o | `alu_arith`; полного command-boundary теста нет |
| 5 | `a-x` | arithmetic | o | `alu_arith`; полного command-boundary теста нет |
| 6 | `x-a` | arithmetic | o | `alu_arith`; полного command-boundary теста нет |
| 7 | `amx` | arithmetic | o | путь арифметики/`alu_muldiv` есть; полный test отсутствует |
| 8 | `xta` | memory | o | `x`: A←memory, R_LOG; oracle + Python↔C# trace |
| 9 | `aax` | arithmetic | o | `x`: A=A&M[ea], Y=0, R_LOG |
| 10 | `aex` | arithmetic | o | `x`: A=A^M[ea], Y=old A, R_LOG |
| 11 | `arx` | arithmetic | o | `alu_arith`/exp-путь есть; полный test отсутствует |
| 12 | `avx` | arithmetic | o | `alu_arith`; полный test отсутствует |
| 13 | `aox` | arithmetic | o | `x`: A=A|M[ea], Y=0, R_LOG |
| 14 | `a/x` | arithmetic | o | correctness-first комбинаторный NAND reference в `alu_muldiv`; последовательная оптимизация открыта |
| 15 | `a*x` | arithmetic | o | correctness-first комбинаторный NAND reference в `alu_muldiv`; последовательная оптимизация открыта |
| 16 | `apx` | arithmetic | o | путь `alu_arith` есть; полный test отсутствует |
| 17 | `aux` | arithmetic | o | путь `alu_arith` есть; полный test отсутствует |
| 18 | `acx` | arithmetic | o | путь `alu_arith` есть; полный test отсутствует |
| 19 | `anx` | arithmetic | o | путь `alu_arith` есть; полный test отсутствует |
| 20 | `e+x` | arithmetic | o | `alu_exp`; полный test отсутствует |
| 21 | `e-x` | arithmetic | o | `alu_exp`; полный test отсутствует |
| 22 | `asx` | arithmetic | o | сдвиг/округление; полный test отсутствует |
| 23 | `xtr` | unknown | o | `~`: R←memory exponent заведён; отдельного test нет |
| 24 | `rte` | arithmetic | o | `~`: A=(R&ea&0x7F)<<41, R_LOG; не проверено командой |
| 25 | `yta` | arithmetic | o | `~`: A←Y заведён; отдельного test нет |
| 26 | `ext` | privileged | s | supervisor boundary; trap только в математическом режиме |
| 27 | `*33` | extracode | s | привилегированный device read; не гостевой extracode и не generic trap |
| 28 | `e+n` | arithmetic | o | `alu_exp`; полный test отсутствует |
| 29 | `e-n` | arithmetic | o | `alu_exp`; полный test отсутствует |
| 30 | `asn` | arithmetic | o | `x`: 96-bit NAND barrel shifter; A/Y/R_LOG, oracle + Python↔C# trace |
| 31 | `ntr` | control | o | `x`: R←addr&0x3F; oracle + Python/C# trace |
| 32 | `ati` | index | o | `x`: M[eff&0xF]←A[14:0], M0 не хранится |
| 33 | `sti` | index | o | `~`: stack/M/A фрагменты есть; полный test отсутствует |
| 34 | `ita` | index | o | `x`: A←M[eff&0xF], R_LOG; M self-write нейтрален |
| 35 | `its` | index | o | `~`: A←M[eff&0xF] + push; полный test отсутствует |
| 36 | `mtj` | index | o | `~`: M write path есть; отдельного test нет |
| 37 | `j+m` | index | o | `~`: M[target]+M[reg] path есть; отдельного test нет |
| 38 | `*46` | extracode | s | привилегированная special/index операция; supervisor boundary |
| 39 | `*47` | extracode | s | привилегированная special/index операция; supervisor boundary |
| 40 | `*50` | extracode | e | guest-handler request; gate CPU не исполняет handler |
| 41 | `*51` | extracode | e | guest-handler request; gate CPU не исполняет handler |
| 42 | `*52` | extracode | e | guest-handler request; gate CPU не исполняет handler |
| 43 | `*53` | extracode | e | guest-handler request; gate CPU не исполняет handler |
| 44 | `*54` | extracode | e | guest-handler request; gate CPU не исполняет handler |
| 45 | `*55` | extracode | e | guest-handler request; gate CPU не исполняет handler |
| 46 | `*56` | extracode | e | guest-handler request; gate CPU не исполняет handler |
| 47 | `*57` | extracode | e | guest-handler request; gate CPU не исполняет handler |
| 48 | `*60` | extracode | e | guest-handler request; gate CPU не исполняет handler |
| 49 | `*61` | extracode | e | guest-handler request; gate CPU не исполняет handler |
| 50 | `*62` | extracode | e | guest-handler request; gate CPU не исполняет handler |
| 51 | `*63` | extracode | e | guest-handler request; gate CPU не исполняет handler |
| 52 | `*64` | extracode | e | guest-handler request; gate CPU не исполняет handler |
| 53 | `*65` | extracode | e | guest-handler request; gate CPU не исполняет handler |
| 54 | `*66` | extracode | e | guest-handler request; gate CPU не исполняет handler |
| 55 | `*67` | extracode | e | guest-handler request; gate CPU не исполняет handler |
| 56 | `*70` | extracode | e | guest-handler request; gate CPU не исполняет handler |
| 57 | `*71` | extracode | e | guest-handler request; gate CPU не исполняет handler |
| 58 | `*72` | extracode | e | guest-handler request; gate CPU не исполняет handler |
| 59 | `*73` | extracode | e | guest-handler request; gate CPU не исполняет handler |
| 60 | `*74` | extracode | e | ABI finish-job request; не CPU-trap и не halt |
| 61 | `*75` | extracode | e | guest-handler request; gate CPU не исполняет handler |
| 62 | `*76` | extracode | e | guest-handler request; gate CPU не исполняет handler |
| 63 | `*77` | extracode | e | запрос выставляется; отказ сервиса не выдаётся за успех CPU |
| 64 | `*20` | extracode | e | длинный extracode request (0x80); M14=EA |
| 65 | `*21` | extracode | e | длинный extracode request (0x88); M14=EA |
| 66 | `utc` | control | o | `x`: unconditional jump на EA; K/H capture + trace |
| 67 | `wtc` | control | o | `~`: branch source memory low 15 заведён; test нет |
| 68 | `vtm` | index | o | `x`: M[reg]=raw addr на RETIRE; M0 wired zero |
| 69 | `utm` | index | o | `x`: M[reg]=combinational EA; M0 wired zero |
| 70 | `uza` | control | o | `x`: Y=old A, A held, jump по logical-zero |
| 71 | `u1a` | control | o | `x`: Y=old A, A held, jump по logical-one |
| 72 | `uj` | control | o | `x`: unconditional jump на EA; K/H capture |
| 73 | `vjm` | control | o | `~`: M[reg]←PC и branch path есть; test нет |
| 74 | `ij` | control | s | supervisor boundary / return-from-interrupt; не gate halt |
| 75 | `stop` | control | h | `x`: единственный gate halt latch; Python/C# trace |
| 76 | `vzm` | control | o | `~`: branch по M[reg]=0; test нет |
| 77 | `v1m` | control | o | `~`: branch по M[reg]≠0; test нет |
| 78 | `*36` | extracode | o | `~`: CPU-ветвь `extracode_branch` по M[reg]=0; не request, M14 не пишется |
| 79 | `vlm` | control | o | `x`: M[reg]←M[reg]+1, branch по nonzero |

## Что gated структурно, но не как полная команда

- **ALU52 slice** — 52-битный NAND adder и raw flags; в композите подключён
  только для `aax/aex/aox`.
- **alu_arith / alu_exp / alu_muldiv** — отдельные front-схемы формата v3 с
  `early`-связями до `execution_source`. `a*x`/`a/x` — correctness-first
  reference, не оптимизированный последовательный тракт.
- **extracode_control** — отдельная front-схема: 47/26/6/1 вердикты, M14=EA и
  вектор 0x140+opcode / 0x170/0x171 для `*20/*21`; trap только для
  привилегированных команд в математическом режиме.
- **arch_address slice** — A/Y/R/C/ApplyC/M1..M15/EA как DFF; комбинационный EA
  питает M-write, branch и memory-address glue.
- **memory slice** — 8×50 логических слов; полной 32К×50 DRAM с RAS/CAS,
  refresh и арбитражем в gate-контуре нет.
- **microsequence** — RPK/PVR/SPOP/IZOP/retire/hold собраны, но полный
  ready/wait интерфейс не восстановлен.
- **guest_io** — остаётся отдельным data-only диагностическим срезом; в
  CPU NetList не входит, устройства и handlers программные.

## Что точно не gated

1. Полный branch/control store: часть ветвлений заведена, но не все условия и
   временные границы проверены командными тестами.
2. Halt/interrupt/vector path: `stop` — единственный gate halt; `ij` и
   `mod/ext/*33/*46/*47` — supervisor boundary, а не halt; IRQ_MASK, PRP и
   return `ij 2/ij 3` не имеют полного gate-состояния.
3. Guest OS boot и Dhrystone: Functional S7 (`1365277`, `memory_diffs=0`) и
   native ISA (`13376911` half-steps, `1337/1337`) — отдельные доказательства,
   не gate `verified`; `hardwareOsBootProven=false`.
4. Electrical qualification: zero-delay NAND, `timingStatus="unknown"`, нет
   подтверждённого pinout/fan-out/power/паспортного BOM. КР1554ЛА3 —
   `provisional-secondary`, `verified=false`.

## Доказательства

- `tests/test_gate_one_command.py` — 7 command-boundary: `atx`, `aax`, `aex`,
  `aox`, `atx5`, `aax5`, `aox7`; oracle + Python↔C# trace.
- `tests/test_gate_extended_commands.py` — 12 команд: `utm`, `ati`, `ita`,
  `xta`, `utc`, `uj`, `uza`, `u1a`, `vlm`, `stop`, `asn`, `ntr`.
- `tests/test_gate_vtm.py` — 4 теста: raw address writeback, M1≠effective,
  gate-owned support verdict, Python↔C# trace.
- `tests/test_gate_shift.py` — NAND barrel shifter для `asn`: все `-64..63`
  против `floating.alu_shift`, включая краевые слова.
- `tests/test_gate_opcode_control.py`, `test_gate_alu_arith.py`,
  `test_gate_alu_exp.py`, `test_gate_alu_muldiv.py`,
  `test_gate_extracode_control.py` — проверка разделения 47/26/6/1, arith/exp
  и correctness-first muldiv; локальные проходы 6, 11, 14, 30, 21 тест
  соответственно.
- `tests/test_gate_csharp_netlist_verify.py` — C# `--machine-verify`:
  структурная проверка и repeatable state.
- `tests/test_gate_software_memory.py` — C# `GateSoftwareMemory`: 32K×48
  fixture, 8-словное окно, без ложных записей на boot-слове.
- `tests/test_gate_machine_integration.py` — binary SHA и 20-step base trace.

Готовность по `docs/effort-forecast.md` остаётся **38.4% → 38.4%**,
дата **29.11.2026**: новых verified OS boot/timing/hardware результатов нет,
`verified=false`, `hardwareOsBootProven=false`, `timingStatus="unknown"`.
Полный `unittest discover` в текущей задаче не заявляется.
