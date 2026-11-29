# Явные допущения крупных gate-блоков

Дата: 29.11.2026. Пользователь разрешил дополнять недостающие детали схем
предположениями. Ниже перечислены именно предположения, а не паспортные
сведения. Они нужны, чтобы gate-контур был проверяемым, но **не** дают права
называть модель электрически подтверждённой или historical-accurate.

| Блок | Допущение | Статус | Что требуется для снятия |
|---|---|---|---|
| `microsequence` | Последовательность `RPK → SPOP → IZOP → retire`; битовая раскладка 48-битного `UCOMMAND`; адрес = `opcode_index*4 + stage` | `assumption`, унаследовано от общего кодека `microcode_block.py` | Первичный microprogram/K573 ROM или авторитетные детали C# `ArithmeticPipelineControl` |
| `alu52` | 52-битный rippled NAND adder и raw flags `carry/zero/negative`; нет mantissa/exponent, нормализации и округления | `assumption`, логический zero-delay контур | Паспорт transistor/ALU implementation + floating-path specification |
| `dram_control` | Геометрия row/column, например 256×128×50; фиксированный приоритет арбитража CPU/DMA/refresh; частота refresh | `assumption`, проверяется только геометрия 32768×50 | Первичные спецификации К565РУ5, refresh/timing, pinout, electrical model |
| `guest_io` | Кодировка векторов 0x140/0x141/0x170/0x171 и статусов, правила dispatch guest words | `assumption`, data-only oracle из `native_supervisor.py` | Реальный guest handler ABI из образа ОС; не host callback |
| `arch_address` | M0 — проводной ноль без DFF; `C/M16` — одна каноническая 15-битная клетка; EA = `addr + M[reg] + (ApplyC ? C : 0)` с отбрасыванием 15-битного переноса; EA фиксируется стробом `RPK` | `assumption`, project register/EA contract; oracle `AddressUnit.effective` на граничных и random векторах | Сверка A/Y/R/C/ApplyC/M/K/H с S7 на полных тактовых границах и реальные writeback-стробы |
| `arch_address` | 16:1 modifier mux и два ripple adder — zero-delay four-state NAND; write-порты A/Y/R/C/ApplyC/M в композите зафиксированы в ноль, standalone slice проверяет их capture | `assumption`, логическая модель без электрики | Паспорта, event-driven timing, полный control-store writeback |
| `composite` | `RPK` захватывает адрес и EA, `IZOP` пишет память, `retire` пишет BRZ; H выбирает левую/правую 24-битную половину; биты 48/49 слова наблюдения не использует; в `atx` источником данных служит `arch_a` | `assumption`, project routing contract | Сверка с S7 на архитектурных границах и полными чекпоинтами; остальные опкоды |
| `composite` link order | Межблочные `root_links` применяются до внутренних `child_links`; child-порты остаются в `external_inputs`, чтобы Evaluate мог читать их как source | `assumption`, исправлено после обнаружения stale `fault/completion_held` | Явный v3 link schedule с фазами готовности/ожидания, без синтетических port source |
| `opdecode` | Передний NAND-декодер читает те же DFF `fd_w`, что и срез `fetch_decode`, чтобы opcode был доступен в mid-фазе; raw `us_microfront.rpk` фиксирует `dop`, `dvalid` и write-разрешения в DFF для SPOP/RETIRE. Это обход ограничения v2 «блок 0 → mid → остальные», а не исторический control store | `assumption`, project pipeline contract; 7 диагностических случаев сверены с oracle | Полная микропрограмма 80 опкодов и согласованные тактовые границы |
| `store-control` | Запись в память разрешена только конъюнкцией `IZOP` и декодированного `write_memory` (`atx`/`stx`); mid-link повторно подаёт `mem_word_select.write`, потому что внутренний pre-link memory-среза копирует устаревший драйвер до mid-фазы | `assumption`, v2 link-order workaround | Явный v3 link schedule с фазами ready/hold/clear, без дублирования драйвера |
| `alu_operand` | B-операнд выбирается встроенным в front-блок NAND 8:1 mux из DFF `mem_word0b..7b` по защёлке `mem_phys0..2`; выбранное слово mid-линком подаётся в `alu_io.b`. Причина: отдельный front-mux не может питать другой front-блок в v2, а back-mux был бы поздно. Physical latch в тестbench засевается, потому что SPOP читает его на такт раньше распространения текущего EA | `assumption`, `executed` для адресов 2/5/7; таблица истинности на 8 слов и X в `tests/test_gate_alu52.py` | Gate-level mux от живого EA/приписки/защиты до входа ALU без засева адреса тестом и сверка на всех адресах |
| Команды `atx/aax/aex/aox` | Диагностический `--machine-command <name> --machine-address <n>` засевает gate-owned `fd_w/hw`, `fd_ea/arch_ea`, `arch_a/arch_y/arch_r`, `mem_phys0..2` и все восемь `mem_word0b..7b` (невыбранные — sentinel-значения), подменяет синтетические порты testbench и проверяет границу за 5 half-step; пятый фронт нужен для фиксации строба `retire` | `assumption`, `executed`; четыре команды / семь случаев не являются полной ISA-программой | Полная связка команд, прерывания и сверка с S7 на архитектурных границах |
| Все блоки | NAND2 как 4-state функция без задержек; packages — формальная раскладка 4 секции на корпус | `provisional` | Паспорта, event-driven timing, fan-out, power, pinout, routing, BOM |

Не добавлять `verified` на основании этих допущений. Каждый новый срез обязан
перечислять `ASSUMPTIONS` и `UNMODELLED` в модуле; в отчётах указывать
`verified=false`, `hardwareOsBootProven=false`, `timingStatus="unknown"`.
