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
| `composite` | `RPK` захватывает адрес и EA, `IZOP` пишет память, `retire` пишет BRZ; H выбирает левую/правую 24-битную половину; биты 48/49 слова наблюдения не использует; в `atx` источником данных служит `arch_a`, а выбор результата ALU не смоделирован | `assumption`, project routing contract | Сверка с S7 на архитектурных границах и полными чекпоинтами; opcode→ALU decode |
| `composite` link order | Межблочные `root_links` применяются до внутренних `child_links`; child-порты остаются в `external_inputs`, чтобы Evaluate мог читать их как source | `assumption`, исправлено после обнаружения stale `fault/completion_held` | Явный v3 link schedule с фазами готовности/ожидания, без синтетических port source |
| `atx` testbench | Диагностический `--machine-command atx` засевает только `arch_a` и `fd_ea` в gate-owned DFF, подменяет синтетические порты testbench и проверяет границу память/BRZ за 5 half-step; пятый фронт нужен для фиксации строба `retire` | `assumption`, `executed`; gate-владелец регистров есть, но полной ISA-командой это не является | Полная команда с opcode→ALU decode и сверкой с oracle на архитектурной границе |
| Все блоки | NAND2 как 4-state функция без задержек; packages — формальная раскладка 4 секции на корпус | `provisional` | Паспорта, event-driven timing, fan-out, power, pinout, routing, BOM |

Не добавлять `verified` на основании этих допущений. Каждый новый срез обязан
перечислять `ASSUMPTIONS` и `UNMODELLED` в модуле; в отчётах указывать
`verified=false`, `hardwareOsBootProven=false`, `timingStatus="unknown"`.
