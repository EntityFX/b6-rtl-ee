# Extracode: контракт CPU ↔ сервисы и именование `c_active`

Дата: 30.11.2026. Это рабочий контракт для параллельной реализации
экстракодов в `sv/rtl/`. Он не заменяет C#/Python эталон и не является
доказательством загрузки ОС. Вторая часть документа фиксирует переименование
C-active (историческое `ApplyC`) → `c_active`.

## Режим

- Все 80 канонических кодов декодера уже декодируются; архитектурный набор —
  50 команд.
- **CPU не содержит сервисную семантику экстракодов.** Он только распознаёт
  экстракод, фиксирует ABI-состояние (`M14 = EA`, возврат K/H, supervisor) и
  передаёт управление: либо на гостевой вектор `0x140 + opcode` (и `0x170/0x171`
  для `*20/*21`), либо на внешнюю сервисную обёртку по явному `ext_req/done`
  handshake.
- Математика, печать, ленты/диски и терминал — **внешние блоки**
  (`besm6_math`, `besm6_print`, `besm6_media`) или гостевые обработчики ОС.
  В `besm6_core` они не инстанцируются.
- `ij`, `mod`, `ext`, `*33`, `*46`, `*47` — supervisor/vector boundary; не
  подменяются host-вызовом.
- Сложные устройства упрощаются до загрузки образов лент/дисков и
  word/sector-транзакций. Математика (`*50..*56`) и печать (`*64`) должны
  соответствовать C#/Python семантике, а не быть заглушкой.

## Общая шина сервиса

Каждый сервисный модуль (`besm6_math`, `besm6_print`, `besm6_media`) имеет
одинаковые порты:

```systemverilog
input  logic        clk;
input  logic        rst;
input  logic        clear_i;
input  logic        start_i;
input  logic [6:0]  opcode_i;
input  logic [14:0] ea_i;
input  logic [47:0] a_i;
input  logic [5:0]  r_i;
input  logic [14:0] m14_i;

output logic        busy_o;
output logic        done_o;
output logic [47:0] a_o;
output logic        a_we_o;
output logic [47:0] y_o;
output logic        y_we_o;
output logic [5:0]  r_o;
output logic        r_we_o;
output logic [14:0] m14_o;
output logic        m14_we_o;
output logic        halt_o;
output logic        trap_o;
output logic        unsupported_o;

// Character/terminal output (print *64 and terminal *71).  Unused services
// keep char_we_o low.
output logic [7:0]  char_o;
output logic        char_we_o;

output logic        mem_req_o;
output logic        mem_write_o;
output logic [14:0] mem_addr_o;
output logic [47:0] mem_wdata_o;
input  logic [47:0] mem_rdata_i;
input  logic        mem_ready_i;
```

`besm6_extracode` — диспетчер. Он владеет общим FSM, выбирает сервис,
мультиплексирует шину памяти и формирует итоговый `done`.

## Разделение файлов

| Владелец | Файлы |
|---|---|
| CPU trap/vector | `sv/rtl/besm6_extracode.sv`, правки `besm6_core.sv`, `besm6_control.sv`, `besm6_pkg.sv`, `besm6_arch_regs.sv`, `tests/test_besm6_rtl.py` |
| external math/print | `sv/rtl/besm6_math.sv`, `sv/rtl/besm6_print.sv`, `sv/tb/tb_besm6_math.sv`, `sv/tb/tb_besm6_print.sv` |
| external media | `sv/rtl/besm6_media.sv`, `sv/tb/besm6_media_tb.sv`, `sv/tb/fixtures/*` |

Не менять чужие файлы. Не делать git commit/push из параллельной задачи.
`besm6_math/print/media` не инстанцируются внутри `besm6_core`; их подключает
машинная обёртка или верхний уровень.

## Распределение опкодов

CPU trap/vector:

- `*20`, `*21` — vector boundary `0x170/0x171`, без сервисной семантики;
- `*74` — ABI halt;
- `*60`, `*62`, `*66` — explicit reserved trap;
- `mod`, `ext`, `*33`, `*46`, `*47`, `ij` — supervisor/vector boundary;
- остальные extracode-опкоды — `M14=EA`, сохранение возврата, вектор
  `0x140 + opcode`, supervisor; без math/print/media логики внутри CPU.

Внешняя обёртка (не CPU):

- `*50..*56` — math, exact `HostedMathService` table/parser/formatter;
- `*64` — print/formatting;
- `*57` — simplified tape/file assignment and read/write;
- `*70` — drum/disk word transfer, units 0/1 drum и 24..39 disk;
- `*71` — simplified terminal output;
- `*61`, `*63`, `*65`, `*67`, `*72`, `*73`, `*75`, `*76` — external system
  service or guest handler, not CPU-internal tables.

## C-active (историческое ApplyC) → `c_active`

### Решение

В RTL и внутренних инструментах флаг, который раньше назывался `apply_c`
(`ApplyC`), переименован в **`c_active`**.

Историческое имя `ApplyC` остаётся только там, где оно является внешним
контрактом:

- JSON-поле `applyC` от C#-эталона;
- исторические отчёты и цитаты;
- документация, где явно сказано «историческое ApplyC».

### Семантика

`C` (в оригинале — М16) — регистр изменения следующей команды. Если
`c_active = 1`, к адресному полю следующей инструкции прибавляется `C`:

```text
effective_address = ea_field + M[reg] + (c_active ? C : 0)
```

`c_active` — не «применить регистр C» как действие, а **состояние**: C
участвует в формировании адреса следующей инструкции. Флаг потребляется
следующей инструкцией и обновляется только на commit:

```text
c_active_next = write_c
```

Поэтому имя `c_active` точнее, чем глагольное `ApplyC`.

### Таблица переименования

| Было | Стало |
|---|---|
| `apply_c_i` / `apply_c_o` | `c_active_i` / `c_active_o` |
| `apply_c_q` | `c_active_q` |
| `dbg_hold_apply_c_i` | `dbg_hold_c_active_i` |
| `sup_irq_apply_c` | `sup_irq_c_active` |
| `id_apply_c` | `id_c_active` |
| `arch_apply_c` | `arch_c_active` |
| `dbg_hold_apply_c` | `dbg_hold_c_active` |
| Python `apply_c` в snapshot | `c_active` |
| JSON `applyC` (C#) | **не меняется**, остаётся внешним alias |

### Почему `c_active`

1. Это термин микропрограммной модели БЭСМ-6: в MESM-6 соответствующий
   управляющий бит называется `c_active`.
2. `ApplyC` читается как команда «применить C», хотя это флаг состояния.
3. `c_active` однозначно говорит, что C участвует в адресе следующей
   инструкции.
4. Короткое имя удобно для портов, регистров и trace-полей.

### План миграции

1. RTL: `besm6_address_unit.sv`, `besm6_arch_regs.sv`, `besm6_core.sv`,
   `besm6_core_pipe.sv`, `besm6_cpu_top*.sv`.
2. TB/tests/tools: `sv/tb/*`, `tests/*`, `tools/pipeline_lockstep_compare.py`,
   `tools/rtl_retire_compare.py`, `tools/export_rtl_fixture.py`.
3. Docs/paper: заменить `ApplyC` на `c_active` с пометкой «историческое
   ApplyC» при первом упоминании.
4. Внешний JSON `applyC` и C#-мост **не трогать**; в инструментах оставить
   явный mapping `applyC → c_active`.
5. После переименования — полный suite, 13 `.dub`, lint/Slang.

Переименование механическое, но затрагивает `besm6_core_pipe.sv`, поэтому его
делали **после** слияния ветки FPU (`fpu-pipeline`) и после закрытия 13/13
pipeline-прогона. До этого в новых текстах использовалась формулировка
**«C-active (историческое ApplyC)»**.

## Проверки

- Каждый модуль должен компилироваться Icarus Verilog 12 (`-g2012`).
- Добавить targeted testbench/векторы; сравнивать с Python/C# oracle там, где
  он есть.
- Не выдавать `done` при неподдержанной операции: только `trap`/`unsupported`.
- **Не добавлять host-вызовы в RTL.** Сервисная семантика живёт во внешних
  блоках или гостевых обработчиках; CPU только формирует ABI и вектор.

## Заменённые файлы

- `docs/extracode-rtl-contract.md`
- `docs/naming.md`
