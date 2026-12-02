# M3b1: FPU и граница extracode в четырёхстадийном конвейере

Дата: 02.12.2026. HEAD: `6b85562` (`Close four-stage pipeline ordinary ISA`).
Рабочее дерево содержит незавершённые файлы других агентов (`synth/formal/**`
и др.); они не затрагивались. Изменялись только pipeline-файлы, перечисленные
ниже. Коммита нет.

M3b1 добавляет в `besm6_core_pipe` две вещи: комбинационный FPU-набор
(`A+X … YTA`) и реальную границу extracode E50–E77 с внешним req/done,
M14 = EA, `ext_skip_half`, A/R-результатами и терминальными halt/trap.
Lockstep доказан directed-программами и seeded-random на детерминированной
модели сервиса, одинаковой для golden и DUT. IRQ/debug/MMU/fault/STOP/
supervisor/native остаются M3b2; full-ISA не заявляется.

## 1. Файлы

| Файл | Статус | Назначение |
|---|---|---|
| `sv/rtl/besm6_core_pipe.sv` | изменён | FPU в MEM-WB, extracode boundary, hold/forwarding, M14/skip/vector |
| `sv/tb/besm6_core_pipe_lockstep_tb.sv` | изменён | детерминированная модель сервиса, directed 10–17 |
| `tests/test_besm6_core_pipe_lockstep.py` | изменён | directed 1–7, 9–17 с точными retire-счётчиками |
| `tests/test_besm6_core_pipe_random.py` | изменён | FPU/extracode mix в seeded-random |
| `docs/pipeline-m3b1.md` | новый | этот документ |

`besm6_extracode.sv` переиспользован как есть (через include), новые helper RTL
не понадобились. Golden `besm6_core.sv`, `besm6_control.sv`,
`besm6_arch_regs.sv`, decoder/ALU/FPU, memory_if, filelists, `synth/**`, CI и
существующие тесты не редактировались. Ядро по-прежнему не подключено к SoC и
`besm6_rtl.f`.

## 2. Что реализовано

### 2.1. FPU execution

Поддержаны все 20 FPU-опкодов decoder'а:

```text
A+X  A-X  X-A  AMX  A*X  A/X  E+X  E-X  E+N  E-N
AVX  ARX  APX  AUX  ACX  ANX  ASX  ASN  RTE  YTA
```

Семантика — ровно `besm6_fpu_pkg::fpu_exec`, без второго мнения:

- операнд из памяти захватывается на границе EX/MEM-WB (как load), а сам
  `fpu_exec` вычисляется в MEM-WB из архитектурных `A`, `Y`, `R` и `EA`;
- к моменту MEM-WB инструкция самая старшая, поэтому `a_o/y_o/r_o` — это те же
  значения, которые golden core передаёт в `fpu_exec` на RETIRE;
- `RTE` использует входящий `R` для поля экспоненты, но публикует `R` через
  `SetLogical`; остальные FPU используют `rmode` decoder'а;
- `Y` пишется для всех FPU, кроме `RTE` и `YTA`; `A` пишется для всех;
- FPU помечен load-like для hazard unit: младший потребитель `A/Y/R/M`
  stall'ится на один такт, а затем форвардится из MEM-WB. Спекулятивный
  EX-результат FPU никогда не форвардится;
- overflow-бит `fpu_res[96]` сохранён живым, но arithmetic intercept —
  M3b2; здесь он не создаёт fault.

### 2.2. Extracode boundary E50–E77

Инстанцирован `besm6_extracode`; pipeline владеет только моментом старта и
коммита:

- **старт в EX**: `ext_start` поднимается, когда extracode стоит в EX, а
  контроллер в `EX_IDLE`; ABI-поля (`opcode/EA/A/R`, следующие K/H) берутся из
  ID/EX;
- **ожидание**: пока граница не дошла до `EX_DONE`, EX удерживается
  (`ex_ext_hold`), IF/ID заморожены; EX/MEM-WB не захватывает инструкцию;
- **коммит только в MEM-WB**: A/R пишутся из ответа сервиса, `M14 = EA`,
  `ext_skip_half` для левой половины, vector-branch для `E20/E21` и
  supervisor-форм;
- **сериализация**: пока предыдущий extracode ещё в MEM-WB, следующий не
  может занять ABI-защёлки контроллера (добавлен hold по
  `ex_wb_extracode_q`);
- **forwarding**: результат A/R из MEM-WB форвардится младшей инструкции
  (`wb_a_next/wb_r_next`); в EX A/R помечены pending, поэтому hazard не
  пропускает younger-инструкцию раньше commit;
- **skip/vector redirect**: левая половина extracode сразу redirect'ит
  спекулятивный fetch на `K+1/H=0`; vector-переход разрешается в MEM-WB и
  redirect'ит IF/ID на `0x140+opcode` (или `0x170/0x171` для `E20/E21`);
- **терминальность**: `ext_halt/ext_trap/ext_unsupported` остаются
  границей; инструкция коммитится (M14/R по контракту), после чего
  `fatal_q/halted_seen_q/trap_seen_q` останавливают младшие инструкции.
  Локального «успешного» результата нет.

`E67` (debug-watch arm, `dbg_hold_apply_c`) намеренно **не** включён: golden
сохраняет ApplyC и передаёт arm во внешний wrapper; это M3b2.

### 2.3. Детерминированная модель сервиса в TB

Одна и та же комбинационная модель подключена к golden и DUT:

- `ext_done = ext_req` (один такт ожидания), фиксированные
  `A = 0x0123456789AB`, `R = 6'b101010`;
- `E70` → `ext_trap`, `E71` → `ext_halt`; `E60/E62/E66` трапятся внутри
  `besm6_extracode`, `E74` — внутренний halt;
- если wrapper не отвечает, `ext_req` остаётся высоким, инструкция не
  коммитится — это не «fake success», а stall/timeout;
- `ext_vector_i = 0`, поэтому `E20/E21` и supervisor-формы используют
  CPU-owned vector, а не внешний сервис.

### 2.4. Поддержано / не поддержано

| Класс | Статус M3b1 | Lockstep-покрытие |
|---|---|---|
| FPU `A+X … YTA` (20) | реализовано | directed prog 10, seeded-random |
| `E50–E56` (S50–S56) | реализовано | directed prog 11, random |
| `E57` / `E64` boundary | реализовано | directed prog 11, random |
| Прочие внешние сервисы (`E61,E63,E65,E72,E73,E75–E77`) | тот же путь | не directed отдельно; `E75` intercept — M3b2 |
| `E70` trap / `E71` halt (stub) | реализовано | directed prog 15/16 |
| `E60/E62/E66` reserved trap | реализовано | `E60` directed prog 14 |
| `E74` halt | реализовано | directed prog 13 |
| `E20/E21` guest vector | ветвление реализовано | `E20` directed prog 17 |
| `E67` debug arm | **нет** | исключён (M3b2) |
| `MOD/EXT/S33/S46/S47/IJ` supervisor/native | граница есть, полный supervisor state/return — нет | не заявляется (M3b2) |
| `STOP` | **нет**: сейчас terminal trap, не halt | M3b2 |
| IRQ/debug/MMU/fault/clear/completion_held | **нет** | M3b2 |
| Arithmetic intercept (overflow/div-zero/E75) | **нет** | M3b2 |
| Unknown opcode (вне 80) | latched trap; недостижим каноническим decoder'ом | — |

## 3. Directed lockstep

TB: `+RETIRES=160` для программ 1–12 и 17; `+RETIRES=3` для halt/trap 13–16.

| PROG | Содержание | PASS |
|---:|---|---|
| 1 | ALU/register, RAW/WAW, M forwarding | `PIPE_LOCKSTEP PASS prog=1 retired=160 memory_writes=0` |
| 2 | load-use, store, memory/zero operand | `PIPE_LOCKSTEP PASS prog=2 retired=160 memory_writes=3` |
| 3 | H-half, branches, `VLM` loop | `PIPE_LOCKSTEP PASS prog=3 retired=160 memory_writes=0` |
| 4 | stack forms + second M port | `PIPE_LOCKSTEP PASS prog=4 retired=160 memory_writes=4` |
| 5 | UTC/WTC + ApplyC | `PIPE_LOCKSTEP PASS prog=5 retired=160 memory_writes=1` |
| 6 | self-modifying ATX | `PIPE_LOCKSTEP PASS prog=6 retired=160 memory_writes=1` |
| 7 | XTR/NTR/S36, remaining branches | `PIPE_LOCKSTEP PASS prog=7 retired=160 memory_writes=0` |
| 9 | self-modifying stack STX | `PIPE_LOCKSTEP PASS prog=9 retired=160 memory_writes=1` |
| 10 | all 20 FPU, zero/edge exponents, A/Y/R deps | `PIPE_LOCKSTEP PASS prog=10 retired=160 memory_writes=0` |
| 11 | E50–E56 + E57/E64 service, M14 | `PIPE_LOCKSTEP PASS prog=11 retired=160 memory_writes=0` |
| 12 | left-half `ext_skip_half` vs right-half ext | `PIPE_LOCKSTEP PASS prog=12 retired=160 memory_writes=0` |
| 13 | S74 halt | `PIPE_LOCKSTEP PASS prog=13 retired=3 memory_writes=0` |
| 14 | E60 reserved trap | `PIPE_LOCKSTEP PASS prog=14 retired=3 memory_writes=0` |
| 15 | stub-reported E70 trap | `PIPE_LOCKSTEP PASS prog=15 retired=3 memory_writes=0` |
| 16 | stub-reported E71 halt | `PIPE_LOCKSTEP PASS prog=16 retired=3 memory_writes=0` |
| 17 | E20 vector to 0x170, right half skipped | `PIPE_LOCKSTEP PASS prog=17 retired=160 memory_writes=0` |

При расхождении TB печатает один `FIRST_DIVERGENCE retired=N field=...` и
FAIL; в финальных прогонах первого расхождения нет.

## 4. Seeded-random lockstep

`tests/test_besm6_core_pipe_random.py`: 100 последовательностей по 64 retire,
seed base 0. Генератор дополнительно выдаёт FPU (все 20) и сервисные
`E50–E57/E64`; halt/trap и debug-формы исключены, чтобы последовательность не
обрезалась. Память данных и код остаются детерминированными.

```text
RANDOM_LOCKSTEP PASS sequences=100 retires=64 seeds=0..99
```

Отдельный unit-тест проверяет, что на seeds 0..99 в коде встречаются все
поддержанные опкоды (27 обычных + 20 FPU + 10 extracode).

## 5. Команды

Icarus (PowerShell; OSS CAD Suite в `%TEMP%\opencode\oss-cad\oss-cad-suite`):

```powershell
$suite = "$env:TEMP\opencode\oss-cad\oss-cad-suite"
$env:PATH = "$suite\bin;$suite\lib;$env:PATH"

iverilog -g2012 -s besm6_core_pipe_lockstep_tb -I sv/rtl `
  -o "$env:TEMP\opencode\pipe_m3b1.vvp" `
  sv/rtl/besm6_pkg.sv sv/rtl/besm6_control.sv sv/rtl/besm6_decoder.sv `
  sv/rtl/besm6_address_unit.sv sv/rtl/besm6_alu.sv `
  sv/rtl/besm6_arch_regs.sv sv/rtl/besm6_memory_if.sv `
  sv/rtl/besm6_fetch_fifo.sv sv/rtl/besm6_pipe_if.sv `
  sv/rtl/besm6_pipe_hazard.sv sv/rtl/besm6_core.sv `
  sv/rtl/besm6_core_pipe.sv sv/tb/besm6_core_pipe_lockstep_tb.sv

foreach ($p in 1,2,3,4,5,6,7,9,10,11,12,17) {
  vvp "$env:TEMP\opencode\pipe_m3b1.vvp" +PROG=$p +RETIRES=160
}
foreach ($p in 13,14,15,16) {
  vvp "$env:TEMP\opencode\pipe_m3b1.vvp" +PROG=$p +RETIRES=3
}
```

Python (полный suite не запускался):

```powershell
python -X utf8 -m unittest -v `
  tests.test_besm6_pipeline_units `
  tests.test_besm6_core_pipe_lockstep `
  tests.test_besm6_core_pipe_random `
  tests.test_pipeline_lockstep_compare
```

Итог: **15 tests OK**, включая `RANDOM_LOCKSTEP PASS sequences=100
retires=64 seeds=0..99`.

### 5.1. Verilator

```powershell
$env:VERILATOR_ROOT = "$suite\share\verilator"
verilator_bin.exe --lint-only -Wall -Wno-fatal `
  -Wno-UNUSEDPARAM -Wno-UNUSEDSIGNAL -Wno-DECLFILENAME `
  --top-module besm6_core_pipe -Isv/rtl `
  sv/rtl/besm6_pkg.sv sv/rtl/besm6_decoder.sv `
  sv/rtl/besm6_address_unit.sv sv/rtl/besm6_alu.sv `
  sv/rtl/besm6_arch_regs.sv sv/rtl/besm6_fetch_fifo.sv `
  sv/rtl/besm6_pipe_if.sv sv/rtl/besm6_pipe_hazard.sv `
  sv/rtl/besm6_core_pipe.sv
```

`exit 0`, 0 warning'ов. Полный `-Wall` без исключений даёт **31 warning**
только из унаследованных файлов: `besm6_pkg.sv` — 18, `besm6_fpu.sv` — 12,
`besm6_arch_regs.sv` — 1. Новых warning'ов из pipeline-файлов нет.

### 5.2. Yosys generic check/stat

Полный default `synth` с SAT resource sharing на комбинационном FPU в
bounded-прогонах не завершился (`synth -noabc` без `-noshare` тоже не успел
за 15 минут), поэтому воспроизводимый generic-прогон сделан с
`-noabc -noshare` (тот же slang-frontend):

```powershell
yosys -Q -m slang -p "read_slang -j 1 --unroll-limit 10000 --single-unit `
  -I sv/rtl --top besm6_core_pipe `
  sv/rtl/besm6_pkg.sv sv/rtl/besm6_decoder.sv `
  sv/rtl/besm6_address_unit.sv sv/rtl/besm6_alu.sv `
  sv/rtl/besm6_arch_regs.sv sv/rtl/besm6_fetch_fifo.sv `
  sv/rtl/besm6_pipe_if.sv sv/rtl/besm6_pipe_hazard.sv `
  sv/rtl/besm6_core_pipe.sv; `
  synth -top besm6_core_pipe -noabc -noshare; check; stat -top besm6_core_pipe"
```

Результат:

- `check`: **0 problems**;
- **190365 cells** (pre-ABC generic: `$_MUX_` 75544, `$_AND_` 49291,
  `$_OR_` 27471, `$_XOR_` 24510, `$_NOT_` 11924);
- **1625 FF** (`$_DFFE_PP0P_` 1327, `$_DFFE_PP1P_` 12, `$_DFF_PP0_` 285,
  `$_DFF_PP1_` 1).

Это структурные generic-числа, **не** area и не fmax. Они выше M3a
(11736 cells / 1369 FF) главным образом из-за комбинационного FPU
(нормализация, умножение/деление, сдвиги) и pre-ABC mapping; с ABC число
будет другим, но полный synth в этом прогоне не доводился до конца.

## 6. Что должен добавить M3b2

1. **IRQ entry/return**: `irq_i/irq_vector_i`, `irq_ack`, `irq_return_k/h`,
   сохранение/восстановление M27/M23, ApplyC, приоритет на MEM-WB.
2. **Debug watch**: E67 arm, fetch/mem watchpoints, `PreviousDebugAbort`,
   `cont`, `dbg_hold_apply_c`, `clear_i`/`completion_held_i`.
3. **MMU/fault**: `fault_i`, page/data fault, точные исключения, отсутствие
   частичных записей.
4. **STOP/halt**: `OP_STOP` как настоящий halt (сейчас terminal trap),
   общий halt/clear контракт.
5. **Supervisor/IJ/native**: полный `IJ` return, supervisor mode, M26/M27,
   `MOD/EXT/S33/S46/S47`, native dispatch; текущий vector-путь — только
   граница.
6. **Arithmetic intercept**: E75 `xc_intercept_set_i`, overflow/div-zero,
   `intercept_addr`, приоритет над branch/IRQ.
7. **Full-ISA lockstep** на всех 80 опкодах и exception-путях, 13 `.dub`,
   Dhrystone/BENCH, измеренный CPI.
8. **Store queue/backpressure**, реальный SoC single-port арбитраж,
   filelist/SoC wiring, CI.
9. **Formal**: commit/flush/forwarding/fetch-FIFO/store-to-fetch свойства,
   BMC + PDR, negative controls.
10. **FPU fmax**: multi-cycle/pipelined FPU или явный stall, если STA
    покажет, что комбинационный `besm6_fpu_pkg` — критический путь.

## 7. Ограничения и честность

- FPU вычисляется комбинационно в MEM-WB; это точно по семантике golden, но
  не является pipelined/multi-cycle FPU и не обещает fmax.
- External service в TB — детерминированная заглушка (fixed A/R, E70 trap,
  E71 halt). Реальные сервисы, media/print/tape и system tables не
  моделируются.
- `E67`, supervisor return, IRQ/debug/MMU/fault/STOP и native dispatch не
  реализованы; corresponding opcodes либо идут по vector-пути без полного
  supervisor state, либо остаются terminal trap.  В частности, после
  `E20/E21` arch_regs сохраняет M26/M23, но pipeline не использует
  supervisor mode для последующих privileged-reg0 форм — это M3b2.
- Store-to-fetch по-прежнему консервативный полный flush younger-потока;
  store queue/backpressure и SoC-арбитраж не проверялись.
- Все числа cells/FF — generic Yosys pre-ABC, не area/fmax.
- Коммита нет.
