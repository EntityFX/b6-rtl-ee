# Чек-лист: что gated, что нет

Дата: 29.11.2026. Это рабочий чек-лист **композитной gate-машины**
(`chips/gate_composite.py`), а не functional/native симулятора. Основной
контур проверки — C# (`tools/GateSimCSharp`): он загружает `MachineNetlist`,
проверяет структуру и исполняет NAND/DFF. Python остаётся toolchain для
генерации NetList, фикстур и векторов.

`x` означает `executed`: команда прошла command-boundary test, oracle и
Python↔C# state trace. Это **не** `verified` гостевой ОС и не hardware boot.

## Обозначения

| Знак | Значение |
|---|---|
| `x` | **Gated-executed**: gate-путь + oracle `besm6_core.execute_half` + Python↔C# trace. |
| `~` | **Частично**: gate-фрагмент есть, но полная семантика/тест на границе команды отсутствует. |
| `h` | **Gate halt**: команда завершает CPU в gate-owned halt-защёлке; это не trap и не IRQ. |
| `t` | **Explicit gate trap**: декод есть, но datapath отсутствует; RETIRE выставляет `gate_trap`, без молчаливого NOP и без host callback. |

Декод **всех 80 опкодов** gated: `decode_block` даёт 7-битный opcode, а
`_opcode_support_glue()` сравнивает `fd_op` со всеми 80 минтермами. Отличие
«декодировано» от «исполнено» ниже принципиально.

## Граница gate

Gate-контур — **только процессор**: A/Y/R/C/ApplyC/M/K/H, fetch/decode,
адресный тракт, ALU-подмножество, ветвления, halt/trap и диагностическое
8-словное окно памяти. Устройства, контроллеры, media, гостевые обработчики
экстракодов и обвязка к ним остаются программными/hosted, как сейчас. Они не
входят в этот NetList.

## Сводка

- **Gated-executed (17):** `atx`, `aax`, `aex`, `aox`, `asn`, `xta`, `vtm`,
  `utm`, `ati`, `ita`, `utc`, `uj`, `uza`, `u1a`, `vlm`, `stop`, `ntr`.
- **Частично (14):** `stx`, `xts`, `xtr`, `rte`, `yta`, `sti`, `its`,
  `mtj`, `j+m`, `wtc`, `vjm`, `vzm`, `v1m`, `*36`.
- **Gate halt (3):** `mod`, `ext`, `ij`.
- **Explicit gate trap (46):** остальные арифметические/floating и extracode
  `*NN`; trap проверяется в control-таблице, полного datapath нет.

Текущий композит: **37 circuits, 2102 DFF, 40 395 NAND, 6879 links, 7117 ports,
8457 package slots, `front_blocks=14`, max logic depth 129**. Binary SHA-256
`c18edeb54dd708b411347c887404aa93b01dac69ca5cac9ff7dd86bc9a3fd949`;
20-step base state SHA
`850e772c81181187d13d5db93f8783e34f99e8b8af8532db61d4f1b174e49828`.

## Матрица по opcode

| # | opcode | class | gated | состояние / что отсутствует |
|---:|---|---|:---:|---|
| 0 | `atx` | memory | x | A→memory, oracle + Python/C# trace |
| 1 | `stx` | memory | ~ | write-permit и M15 pop; полный A/stack test отсутствует |
| 2 | `mod` | privileged | h | gate halt; illegal/IRQ диагностика не восстановлена |
| 3 | `xts` | memory | ~ | store/push path есть; полный stack test отсутствует |
| 4 | `a+x` | arithmetic | t | нет gate-сложения; RETIRE trap |
| 5 | `a-x` | arithmetic | t | нет gate-вычитания; RETIRE trap |
| 6 | `x-a` | arithmetic | t | нет gate-вычитания; RETIRE trap |
| 7 | `amx` | arithmetic | t | нет gate-умножения; RETIRE trap |
| 8 | `xta` | memory | x | A←memory, R_LOG; oracle + Python↔C# trace |
| 9 | `aax` | arithmetic | x | A=A&M[ea], Y=0, R_LOG |
| 10 | `aex` | arithmetic | x | A=A^M[ea], Y=old A, R_LOG |
| 11 | `arx` | arithmetic | t | complex arithmetic не смоделирована; trap |
| 12 | `avx` | arithmetic | t | complex arithmetic не смоделирована; trap |
| 13 | `aox` | arithmetic | x | A=A|M[ea], Y=0, R_LOG |
| 14 | `a/x` | arithmetic | t | деление не смоделировано; trap |
| 15 | `a*x` | arithmetic | t | умножение не смоделировано; trap |
| 16 | `apx` | arithmetic | t | нет gate-пути; trap |
| 17 | `aux` | arithmetic | t | нет gate-пути; trap |
| 18 | `acx` | arithmetic | t | нет gate-пути; trap |
| 19 | `anx` | arithmetic | t | нет gate-пути; trap |
| 20 | `e+x` | arithmetic | t | exponent path не смоделирован; trap |
| 21 | `e-x` | arithmetic | t | exponent path не смоделирован; trap |
| 22 | `asx` | arithmetic | t | shifting/rounding не смоделированы; trap |
| 23 | `xtr` | unknown | ~ | R←memory exponent заведён; отдельного test нет |
| 24 | `rte` | arithmetic | ~ | A=(R&ea&0x7F)<<41, R_LOG; не проверено командой |
| 25 | `yta` | arithmetic | ~ | A←Y заведён; отдельного test нет |
| 26 | `ext` | privileged | h | gate halt; illegal диагностика не восстановлена |
| 27 | `*33` | extracode | t | устройства/guest handler остаются software; trap |
| 28 | `e+n` | arithmetic | t | exponent path не смоделирован; trap |
| 29 | `e-n` | arithmetic | t | exponent path не смоделирован; trap |
| 30 | `asn` | arithmetic | x | 96-bit NAND barrel shifter; A/Y/R_LOG, oracle + Python↔C# trace |
| 31 | `ntr` | control | x | R←addr&0x3F; oracle + Python/C# trace |
| 32 | `ati` | index | x | M[eff&0xF]←A[14:0], M0 не хранится |
| 33 | `sti` | index | ~ | stack/M/A фрагменты есть; полный test отсутствует |
| 34 | `ita` | index | x | A←M[eff&0xF], R_LOG; M self-write нейтрален |
| 35 | `its` | index | ~ | A←M[eff&0xF] + push; полный test отсутствует |
| 36 | `mtj` | index | ~ | M write path есть; отдельного test нет |
| 37 | `j+m` | index | ~ | M[target]+M[reg] path есть; отдельного test нет |
| 38 | `*46` | extracode | t | software device path; trap |
| 39 | `*47` | extracode | t | software device path; trap |
| 40 | `*50` | extracode | t | software device path; trap |
| 41 | `*51` | extracode | t | software device path; trap |
| 42 | `*52` | extracode | t | software device path; trap |
| 43 | `*53` | extracode | t | software device path; trap |
| 44 | `*54` | extracode | t | software device path; trap |
| 45 | `*55` | extracode | t | software device path; trap |
| 46 | `*56` | extracode | t | software device path; trap |
| 47 | `*57` | extracode | t | software device path; trap |
| 48 | `*60` | extracode | t | software device path; trap |
| 49 | `*61` | extracode | t | software device path; trap |
| 50 | `*62` | extracode | t | software device path; trap |
| 51 | `*63` | extracode | t | software device path; trap |
| 52 | `*64` | extracode | t | software device path; trap |
| 53 | `*65` | extracode | t | software device path; trap |
| 54 | `*66` | extracode | t | software device path; trap |
| 55 | `*67` | extracode | t | software device path; trap |
| 56 | `*70` | extracode | t | software device path; trap |
| 57 | `*71` | extracode | t | software device path; trap |
| 58 | `*72` | extracode | t | software device path; trap |
| 59 | `*73` | extracode | t | software device path; trap |
| 60 | `*74` | extracode | t | software device path; trap |
| 61 | `*75` | extracode | t | software device path; trap |
| 62 | `*76` | extracode | t | software device path; trap |
| 63 | `*77` | extracode | t | software device path; trap |
| 64 | `*20` | extracode | t | software device path; trap |
| 65 | `*21` | extracode | t | software device path; trap |
| 66 | `utc` | control | x | unconditional jump на EA; K/H capture + trace |
| 67 | `wtc` | control | ~ | branch source memory low 15 заведён; test нет |
| 68 | `vtm` | index | x | M[reg]=raw addr на RETIRE; M0 wired zero |
| 69 | `utm` | index | x | M[reg]=combinational EA; M0 wired zero |
| 70 | `uza` | control | x | Y=old A, A held, jump по logical-zero |
| 71 | `u1a` | control | x | Y=old A, A held, jump по logical-one |
| 72 | `uj` | control | x | unconditional jump на EA; K/H capture |
| 73 | `vjm` | control | ~ | M[reg]←PC и branch path есть; test нет |
| 74 | `ij` | control | h | gate halt; vector/IRQ return не восстановлен |
| 75 | `stop` | control | x | gate halt latch; Python/C# trace |
| 76 | `vzm` | control | ~ | branch по M[reg]=0; test нет |
| 77 | `v1m` | control | ~ | branch по M[reg]≠0; test нет |
| 78 | `*36` | extracode | ~ | branch по M[reg]=0 заведён; test нет |
| 79 | `vlm` | control | x | M[reg]←M[reg]+1, branch по nonzero |

## Что gated структурно, но не как полная команда

- **ALU52 slice** — 52-битный NAND adder и raw flags; в композите подключён
  только для `aax/aex/aox`.
- **arch_address slice** — A/Y/R/C/ApplyC/M1..M15/EA как DFF; комбинационный EA
  теперь питает M-write, branch и memory-address glue.
- **memory slice** — 8×50 логических слов; полной 32К×50 DRAM с RAS/CAS,
  refresh и арбитражем в gate-контуре нет.
- **microsequence** — RPK/PVR/SPOP/IZOP/retire/hold собраны, но полный
  ready/wait интерфейс не восстановлен.
- **guest_io** — остаётся отдельным data-only диагностическим срезом; в
  CPU NetList не входит, устройства и handlers программные.

## Что точно не gated

1. Полный branch/control store: часть ветвлений заведена, но не все условия и
   временные границы проверены командными тестами.
2. Halt/interrupt/vector path: `ij`, IRQ_MASK, PRP и return `ij 2/ij 3` не
   имеют полного gate-состояния.
3. Guest OS boot и Dhrystone: Functional S7 (`1365277`, `memory_diffs=0`) и
   native ISA (`13376911` half-steps, `1337/1337`) — отдельные доказательства,
   не gate `verified`.
4. Electrical qualification: zero-delay NAND, `timingStatus="unknown"`, нет
   pinout/fan-out/power/passport BOM. `verified=false`,
   `hardwareOsBootProven=false`.

## Доказательства

- `tests/test_gate_one_command.py` — 7 command-boundary: `atx`, `aax`, `aex`,
  `aox`, `atx5`, `aax5`, `aox7`; oracle + Python↔C# trace.
- `tests/test_gate_extended_commands.py` — 12 команд: `utm`, `ati`, `ita`,
  `xta`, `utc`, `uj`, `uza`, `u1a`, `vlm`, `stop`, `asn`, `ntr`.
- `tests/test_gate_vtm.py` — 4 теста: raw address writeback, M1≠effective,
  gate-owned support verdict, Python↔C# trace.
- `tests/test_gate_shift.py` — NAND barrel shifter для `asn`: все `-64..63`
  против `floating.alu_shift`, включая краевые слова.
- `tests/test_gate_csharp_netlist_verify.py` — C# `--machine-verify`:
  структурная проверка и repeatable state.
- `tests/test_gate_software_memory.py` — C# `GateSoftwareMemory`: 32K×48
  fixture, 8-словное окно, без ложных записей на boot-слове.
- `tests/test_gate_machine_integration.py` — binary SHA и 20-step base trace.

Готовность по `docs/effort-forecast.md` остаётся **38.4% → 38.4%**,
дата **29.11.2026**: новых `verified` gate-результатов нет.
