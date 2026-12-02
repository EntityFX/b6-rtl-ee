# M3a: обычный набор инструкций в четырёхстадийном конвейере

Дата: 02.12.2026. HEAD: `3e23964` (`Add four-stage pipeline M2 datapath and
lockstep`). Рабочее дерево содержит незавершённые файлы других агентов
(`synth/formal/**`); они не затрагивались. Изменялись только pipeline-файлы,
перечисленные ниже. Коммита нет.

M3a закрывает обычный (не extracode, не FPU, не привилегированный) набор
инструкций, stack-формы, C/ApplyC и store-to-fetch coherence. M3b остаётся
границей extracode/IRQ/debug/MMU/fault/STOP/supervisor/native.

## 1. Файлы

| Файл | Статус | Назначение |
|---|---|---|
| `sv/rtl/besm6_core_pipe.sv` | изменён | реальный M3a datapath; `LEGACY_M1_SKELETON` удалён |
| `sv/tb/besm6_core_pipe_lockstep_tb.sv` | изменён | directed-программы 1–7, 9; seed/`$readmemh` для random |
| `sv/tb/besm6_pipe_units_tb.sv` | изменён | только FIFO/IF/hazard; полный core больше не инстанцируется |
| `tests/test_besm6_pipeline_units.py` | изменён | компилирует только FIFO/IF/hazard + unit TB |
| `tests/test_besm6_core_pipe_lockstep.py` | изменён | запускает directed-программы 1–7, 9 |
| `tests/test_besm6_core_pipe_random.py` | новый | seeded-random генератор и lockstep |
| `docs/pipeline-m3a.md` | новый | этот документ |

`besm6_pipe_ctrl.sv` не понадобился: MEM-WB micro-sequence stack-форм и
store-to-fetch controller реализованы внутри `besm6_core_pipe.sv`. Golden
`besm6_core.sv`, `besm6_control.sv`, `besm6_arch_regs.sv`, decoder/ALU/FPU/
memory_if, filelists, `synth/**`, CI и существующие тесты не редактировались.
Новые модули по-прежнему не подключены к SoC и `besm6_rtl.f`.

## 2. Что реализовано

### 2.1. Полный обычный набор опкодов

Поддержаны все опкоды decoder'а, кроме extracode/FPU/privileged/STOP:

```text
ATX STX XTS XTA AAX AEX AOX XTR NTR ATI STI ITA ITS MTJ J_PLUS_M
VTM UTM UTC WTC UJ VJM VZM V1M S36 VLM UZA U1A
```

Всего 27 опкодов. Всё остальное по-прежнему помечается unsupported в ID и
становится терминальным trap в MEM-WB: никакой записи A/Y/R/C/M, памяти или
`retired_o` после этого нет. Это не NOP.

### 2.2. Stack-формы

`STX/XTS/ITS/STI` выполняются в MEM-WB как точная micro-последовательность
golden-ядра:

| Форма | Шаг 0 | Шаг 1 | Публикация на commit |
|---|---|---|---|
| `STX` | write `A` по `EA` | read по `M15-1` | `M15 <- M15-1`, `A <- read`, `R` logical |
| `XTS` | write `A` по `M15` | read по `EA` (для `reg=15` с `M15+1`) | `M15 <- M15+1`, `A <- read`, `R` logical |
| `ITS` | write `A` по `M15` | — | `M15 <- M15+1`, `A <- M[EA&15]`, `R` logical |
| `STI` | read по `A[14:0]` при `EA[3:0]=15`, иначе по `M15-1` | — | `M15 <- A[14:0]` или `M15-1`; второй M-порт `M[EA&15] <- A[14:0]` |

Между write и read вставлен один gap-такт, как в golden
(`mem_step_gap_q`). `STI` с `EA[3:0]=15` не пишет второй M-порт, а primary
M15 получает старое `A[14:0]` — ровно как `sti_target15` golden-ядра.

Дополнительно поддержаны:

- stack pre-decrement (`d_stack_load && c_applied==0 && reg==15`): чтение по
  `M15-1` и `M15 <- M15-1` в одном commit; проверено на `XTA reg=15`;
- `ATX reg=15, addr=0`: запись `A` по `M15` и `M15 <- M15+1`;
- второй M write port (`STI`) на commit.

Значения stack-форм в MEM-WB пересчитываются из архитектурного состояния
(`arch_a`, `m_arch`, `arch_c`, `arch_apply_c`). MEM-WB — самая старшая
инструкция, поэтому все более старые инструкции уже закоммичены, и
спекулятивное forwarding не может протечь в stack-форму. Пока stack-форма
находится в EX/WB, younger ID заморожен (`ext_stall`/`stack_id_hold`), поэтому
он не захватывает старые A/M/C. После commit он пересчитывается уже с новым
архитектурным состоянием.

### 2.3. C / ApplyC

`UTC/WTC` пишут C только при ненулевом новом значении:

- `UTC`: `C <- effective_addr`;
- `WTC`: `C <- operand[14:0]`;
- при нулевом новом значении C не меняется, но ApplyC всё равно потребляется;
- на каждом retire `apply_c_o <= write_c_i`, то есть не-writer очищает ApplyC.

ApplyC следующей инструкции вычисляется как `write_c` её непосредственного
предшественника: приоритет EX, затем MEM-WB, иначе `apply_c_o`. Если writer
находится в EX, ID замораживается на один такт (C финален только на commit),
после чего C/ApplyC форвардится из WB. Это проверено на загрузке, `ITA`,
`UTC` (address writer сам использует старый ApplyC) и на цели ветвления.
E67 debug-hold ApplyC не реализован, потому что E67 — extracode и входит в
M3b; для обычного subset это различие не проявляется.

### 2.4. Store-to-fetch coherence

Любой закоммиченный ненулевой store (обычный `ATX` или write-шаг stack-формы)
инвалидирует спекулятивный fetch-поток. Реализована консервативная, но точная
политика:

- если в EX/ID/IF есть younger-инструкция, весь younger-поток сбрасывается
  (`IF/ID`, `ID/EX`, FIFO) и fetch перезапускается с адреса самой старшей
  younger-инструкции;
- если younger-инструкций в стадиях нет, но FIFO непуст, fetch перезапускается
  с головы FIFO, а FIFO очищается;
- если younger-инструкций нет вовсе, ничего не делается: будущий fetch
  прочитает уже новое слово.

Store в адрес 0 по-прежнему отбрасывается и coherence не запускает. Политика
намеренно сбрасывает younger-поток на **каждом** store, а не только при
совпадении адреса. Это дороже по тактам, но не оставляет stale half-word и
точно покрывает self-modifying code; directed-тесты 6 и 9 действительно
падают, если coherence отключить (negative control).

### 2.5. Удаление M1 skeleton

Параметр `LEGACY_M1_SKELETON` удалён. `besm6_core_pipe` теперь всегда является
реальным M3a-ядром. `besm6_pipe_units_tb.sv` больше не инстанцирует полный
core: он проверяет только `besm6_fetch_fifo`, `besm6_pipe_if` и
`besm6_pipe_hazard`. Unit TB печатает **62 PASS** и `PIPE_UNITS_TB PASS`.
`tests/test_besm6_pipeline_units.py` компилирует только эти три модуля.

## 3. Явно не поддержано (M3b)

Всё перечисленное распознаётся как unsupported/trap (или вообще не
генерируется decoder'ом) и не подделывается:

- **Extracode/привилегированные:** `MOD`, `EXT`, `S33`, `S46`, `S47`, `IJ`,
  `S20`, `S21`, все `S50`–`S77` (E50–E77). Нет внешней границы, вектора,
  сервиса, `ext_skip_half`, M14-extracode публикации.
- **FPU:** `A+X`, `A-X`, `X-A`, `AMX`, `A*X`, `A/X`, `E+X`, `E-X`, `E+N`,
  `E-N`, `AVX`, `ARX`, `APX`, `AUX`, `ACX`, `ANX`, `ASX`, `ASN`, `RTE`, `YTA`.
- **STOP/halt** (`OP_STOP`), trap/unsupported halt semantics,
  `completion_held`.
- **OS-слой:** IRQ entry/return, debug watch, MMU/fetch/data fault,
  supervisor/IJ/mod, native dispatch.
- **Branch-to-memory** `BS_MEMORY`: decoder его не порождает; путь не
  реализован.
- **Store queue/backpressure:** lockstep TB подаёт `data_ready_i=1`; MEM-WB
  корректно удерживает stack-step при `!ready`, но реальная queue/backpressure
  и SoC-арбитраж остаются M3b.
- **C/ApplyC для E67** (debug-hold) — только вместе с debug watch в M3b.

## 4. Directed lockstep

`sv/tb/besm6_core_pipe_lockstep_tb.sv`, `+RETIRES=160`:

| PROG | Содержание | Результат |
|---:|---|---|
| 1 | ALU/register chain, RAW/WAW, M forwarding/target, `VJM` | `PIPE_LOCKSTEP PASS prog=1 retired=160 memory_writes=0` |
| 2 | load-use, store, store→load, memory operand, zero operand | `PIPE_LOCKSTEP PASS prog=2 retired=160 memory_writes=3` |
| 3 | H-half, taken/not-taken, `UZA/U1A`, `VLM` loop | `PIPE_LOCKSTEP PASS prog=3 retired=160 memory_writes=0` |
| 4 | `STX/XTS/ITS/STI`, `XTS reg=15`, `STI target15`, predec, `ATX` stack | `PIPE_LOCKSTEP PASS prog=4 retired=160 memory_writes=4` |
| 5 | `UTC/WTC`, zero/nonzero C, ApplyC на load/`ITA`/`UTC`/branch/stack | `PIPE_LOCKSTEP PASS prog=5 retired=160 memory_writes=1` |
| 6 | self-modifying обычный `ATX` store в уже выбранное слово | `PIPE_LOCKSTEP PASS prog=6 retired=160 memory_writes=1` |
| 7 | `XTR`, `NTR`, `S36`, `VLM/V1M` not-taken, `VZM`, `UTM` | `PIPE_LOCKSTEP PASS prog=7 retired=160 memory_writes=0` |
| 9 | self-modifying stack `STX` store в слово, уже лежащее в FIFO | `PIPE_LOCKSTEP PASS prog=9 retired=160 memory_writes=1` |

Directed-покрытие всех 27 обычных опкодов: prog 1–7 и 9 вместе берут каждый
опкод хотя бы один раз (см. разделы 2.1–2.4). При расхождении TB печатает
ровно один `FIRST_DIVERGENCE retired=N field=...` и затем FAIL; в финальном
прогоне первого расхождения нет.

Negative control store-to-fetch:

- при `store_coh_valid = 0` prog 6 даёт
  `FIRST_DIVERGENCE retired=5 field=M6 golden=0xaa candidate=0x1111`;
- при `store_coh_valid = 0` prog 9 даёт
  `FIRST_DIVERGENCE retired=39 field=M4 golden=0x2aaa candidate=0x0`.

То есть directed-тесты действительно проверяют coherence, а не проходят
случайно.

## 5. Seeded-random lockstep

`tests/test_besm6_core_pipe_random.py` — детерминированный генератор:

- код: слова `0x0020..0x009F` (128 слов, обе половины);
- данные: `0x0800..0x0FFF`; `M15` стартует в `0x0A00`;
- preamble инициализирует M1..M15 и A через `VTM`/`XTA`;
- генерируются только 27 поддержанных опкодов;
- store-инструкции используют `reg=0` и адрес в data-окне;
- branch-инструкции используют `reg=0` и цель в code-окне;
- после C-writer следующая инструкция берётся только из C-safe подмножества
  (ALU/load/`XTR`/`NTR`/`VTM`/`UTM`/`ITA` без M15 и без ветвлений);
- `M15`-меняющие формы ограничены по количеству; за 64 retire дрейф M15
  остаётся внутри data-окна;
- последнее слово: `VTM reg=0` (поглощает возможный ApplyC) + `UJ` на себя.

Каждый seed пишется в sparse `$readmemh`-файл, TB запускается с
`+PROG=8 +SEED=<seed> +RETIRES=64 +IMEM=<file>`.

Фактический прогон:

```text
RANDOM_LOCKSTEP PASS sequences=100 retires=64 seeds=0..99
```

То есть **100 последовательностей по 64 retire**, seed base 0, ни одного
`FIRST_DIVERGENCE`. Генератор детерминирован: одинаковый seed даёт одинаковый
образ (отдельный unit-тест).

## 6. Команды

Icarus (PowerShell; OSS CAD Suite в `%TEMP%\opencode\oss-cad\oss-cad-suite`):

```powershell
$suite = "$env:TEMP\opencode\oss-cad\oss-cad-suite"
$env:PATH = "$suite\bin;$suite\lib;$env:PATH"

iverilog -g2012 -s besm6_core_pipe_lockstep_tb -I sv/rtl `
  -o "$env:TEMP\opencode\pipe_m3a.vvp" `
  sv/rtl/besm6_pkg.sv sv/rtl/besm6_control.sv sv/rtl/besm6_decoder.sv `
  sv/rtl/besm6_address_unit.sv sv/rtl/besm6_alu.sv `
  sv/rtl/besm6_arch_regs.sv sv/rtl/besm6_memory_if.sv `
  sv/rtl/besm6_fetch_fifo.sv sv/rtl/besm6_pipe_if.sv `
  sv/rtl/besm6_pipe_hazard.sv sv/rtl/besm6_core.sv `
  sv/rtl/besm6_core_pipe.sv sv/tb/besm6_core_pipe_lockstep_tb.sv

foreach ($p in 1,2,3,4,5,6,7,9) {
  vvp "$env:TEMP\opencode\pipe_m3a.vvp" +PROG=$p +RETIRES=160
}
```

Unit TB:

```powershell
iverilog -g2012 -s besm6_pipe_units_tb -I sv/rtl `
  -o "$env:TEMP\opencode\pipe_units_m3a.vvp" `
  sv/rtl/besm6_fetch_fifo.sv sv/rtl/besm6_pipe_if.sv `
  sv/rtl/besm6_pipe_hazard.sv sv/tb/besm6_pipe_units_tb.sv
vvp "$env:TEMP\opencode\pipe_units_m3a.vvp"
# PIPE_UNITS_TB PASS, 62 PASS, 0 FAIL
```

Python-тесты (полный suite не запускался; formal/media других агентов не
трогались):

```powershell
python -X utf8 -m unittest -v `
  tests.test_besm6_pipeline_units `
  tests.test_besm6_core_pipe_lockstep `
  tests.test_besm6_core_pipe_random `
  tests.test_pipeline_lockstep_compare
```

Итог: **15 tests OK**, включая `RANDOM_LOCKSTEP PASS sequences=100
retires=64 seeds=0..99`. Отдельный тест генератора проверяет, что на seeds
0..99 в коде встречаются все 27 обычных опкодов.

### 6.1. Verilator

```powershell
$env:VERILATOR_ROOT = "$suite\share\verilator"
verilator_bin.exe --lint-only -Wall -Wno-fatal `
  --top-module besm6_core_pipe -Isv/rtl `
  sv/rtl/besm6_pkg.sv sv/rtl/besm6_decoder.sv `
  sv/rtl/besm6_address_unit.sv sv/rtl/besm6_alu.sv `
  sv/rtl/besm6_arch_regs.sv sv/rtl/besm6_fetch_fifo.sv `
  sv/rtl/besm6_pipe_if.sv sv/rtl/besm6_pipe_hazard.sv `
  sv/rtl/besm6_core_pipe.sv
```

`LEGACY_M1_SKELETON` больше нет. Новые pipeline-файлы дают **0 warning'ов**.
Полный `-Wall` даёт 34 warning'а только из уже существующих и не
редактировавшихся файлов:

- `besm6_pkg.sv` — 21 (`UNUSEDPARAM`/`UNUSEDSIGNAL` пакета и функций);
- `besm6_fpu.sv` — 12 (`UNUSEDSIGNAL`/`UNUSEDPARAM` FPU);
- `besm6_arch_regs.sv` — 1 (`UNUSEDSIGNAL`).

Команда с явным исключением этих унаследованных категорий:

```powershell
verilator_bin.exe --lint-only -Wall -Wno-fatal `
  -Wno-UNUSEDPARAM -Wno-UNUSEDSIGNAL -Wno-DECLFILENAME `
  --top-module besm6_core_pipe -Isv/rtl `
  sv/rtl/besm6_pkg.sv sv/rtl/besm6_decoder.sv `
  sv/rtl/besm6_address_unit.sv sv/rtl/besm6_alu.sv `
  sv/rtl/besm6_arch_regs.sv sv/rtl/besm6_fetch_fifo.sv `
  sv/rtl/besm6_pipe_if.sv sv/rtl/besm6_pipe_hazard.sv `
  sv/rtl/besm6_core_pipe.sv
# exit 0, 0 warnings
```

### 6.2. Yosys generic check/stat

Используется `slang`-frontend (native Yosys frontend не принимает
module-level `import besm6_pkg::*` из decoder'а):

```powershell
yosys -Q -m slang -p "read_slang -j 1 --unroll-limit 10000 --single-unit `
  -I sv/rtl --top besm6_core_pipe `
  sv/rtl/besm6_pkg.sv sv/rtl/besm6_decoder.sv `
  sv/rtl/besm6_address_unit.sv sv/rtl/besm6_alu.sv `
  sv/rtl/besm6_arch_regs.sv sv/rtl/besm6_fetch_fifo.sv `
  sv/rtl/besm6_pipe_if.sv sv/rtl/besm6_pipe_hazard.sv `
  sv/rtl/besm6_core_pipe.sv; `
  synth -top besm6_core_pipe; check; stat -top besm6_core_pipe"
```

Результат M3a:

- `check`: **0 problems**;
- **11736 cells**;
- **1369 FF** (`$_DFFE_PP0P_` 1087, `$_DFFE_PP1P_` 2, `$_DFF_PP0_` 280).

Это структурные generic-числа, не area и не fmax; STA не выполнялась. Для
сравнения, M2 давал 8102 cells / 1277 FF. Рост объясняется вторым M-портом,
stack micro-sequence, C/ApplyC forwarding и store-to-fetch controller'ом.
ABC в `synth` печатает обычные «network is combinational» warning'и; они не
являются `check` problems.

## 7. Что должен добавить M3b

1. **Extracode boundary E50–E77:** `ext_req/done`, `ext_a/r`, `ext_halt/trap`,
   `ext_skip_half`, M14, vector/handshake; `BESM6` ABI. Сейчас всё это trap.
2. **IRQ/debug/MMU/fault:** IRQ entry/return (`irq_take`, M27/M23), debug
   watch (fetch/mem hit, `cont`, PreviousDebugAbort, E67 `dbg_hold_apply_c`),
   `fault_i`/page/data fault, supervisor/IJ/mod, native dispatch.
3. **STOP/halt/trap/clear/completion_held** с точным приоритетом на MEM-WB.
4. **FPU:** multi-cycle/pipelined `besm6_fpu_pkg` и stall/forwarding для
   `AS_FPU`, `YS_FPU`, `XTR`/`R`-зависимостей.
5. **Store queue/backpressure:** реальная очередь, `data_ready`-задержки,
   один SRAM-порт fetch/data, SoC-арбитраж, store-to-load forwarding.
6. **Full-ISA lockstep** против golden на всех 80 опкодах и 13 `.dub`,
   Dhrystone/BEMSH, измеренный CPI.
7. **Formal:** commit/flush/forwarding/fetch-FIFO/store-to-fetch свойства,
   BMC + PDR, negative controls.
8. **Интеграция:** filelist `sv/rtl/besm6_rtl.f`, SoC, CI; сейчас ядро
   намеренно не подключено.

## 8. Ограничения и честность

- Store-to-fetch реализован консервативным полным flush/refetch younger-потока
  на каждом store. Это точно, но не оптимально по тактам; оптимизация
  «инвалидировать только совпавшие записи FIFO» оставлена на этап
  производительности.
- Stack-формы удерживают younger ID на всё время micro-sequence. Это также
  консервативно; forwarding/overlap не делались.
- `data_ready_i=1` в lockstep TB: удержание stack-step при `!ready` написано,
  но реальная backpressure не проверялась.
- ApplyC/debug-hold для E67 не реализован, потому что E67 — extracode.
- Все числа cells/FF — generic Yosys, не area/fmax.
- Коммита нет.
