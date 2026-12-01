# M2: datapath четырёхстадийного конвейера и lockstep

Дата: 02.12.2026. HEAD: `d9bc61e` (`Add four-stage pipeline M1 foundation`).
Рабочее дерево содержит незавершённые файлы других агентов (formal); они не
затрагивались. Изменялся только новый pipeline-файл
`sv/rtl/besm6_core_pipe.sv`; golden `besm6_core.sv`, `besm6_control.sv`,
`besm6_arch_regs.sv`, существующие тесты, filelists, `synth/**`, CI и прочие
docs не редактировались. Коммита нет. Ядро по-прежнему **не** подключено к SoC
и не добавлено в `sv/rtl/besm6_rtl.f`.

M2 — это ограниченный, но точный integer/control subset. Всё, что в него не
входит, помечается как unsupported и становится терминальным trap: никакой
записи в A/Y/R/C/M, память или `retired_o` после этого не происходит. Это не
NOP и не «примерно похожее» поведение.

## 1. Файлы

| Файл | Статус | Назначение |
|---|---|---|
| `sv/rtl/besm6_core_pipe.sv` | изменён | реальный ID/EX/MEM-WB datapath; IF/FIFO из M1; единственная точка commit |
| `sv/tb/besm6_core_pipe_lockstep_tb.sv` | новый | lockstep golden `besm6_core` против DUT на трёх directed-программах |
| `tests/test_besm6_core_pipe_lockstep.py` | новый | Icarus-обёртка (skip без симулятора) + Python negative control |
| `docs/pipeline-m2.md` | новый | этот документ |

Новые модули не добавлены в filelist. `besm6_core_pipe.sv` для обратной
совместимости с замороженным M1 unit-harness сам подключает `besm6_pkg.sv`,
`besm6_decoder.sv`, `besm6_address_unit.sv`, `besm6_alu.sv` и
`besm6_arch_regs.sv` через include-гарды. Канонический filelist может
перечислять их и явно — повторного определения не будет.

### 1.1. Параметр `LEGACY_M1_SKELETON`

M1 unit-тест `sv/tb/besm6_pipe_units_tb.sv` инстанцирует `besm6_core_pipe`
без M2 data/retire-портов и проверяет старое skeleton-поведение (стадии всегда
заполняются, нет decode-driven redirect/stall/commit). Чтобы не редактировать
существующий тест, у модуля есть параметр:

```text
LEGACY_M1_SKELETON = 1  // по умолчанию: совместимость с M1 harness
LEGACY_M1_SKELETON = 0  // реальный M2 datapath
```

M2 lockstep TB, Verilator и Yosys **явно** используют `0`. В legacy-режиме
отключены только decode-driven stall/redirect/commit и запись в память; IF,
FIFO, H-half и внешний `redirect_i`/`flush_all_i` работают как в M1. После
обновления M1 harness этот параметр надо удалить; сейчас он — единственная
причина, по которой default-инстанс не является M2-конфигурацией.

## 2. Реализованный subset

Точный список опкодов, которые декодируются и исполняются. Всё остальное —
unsupported.

### 2.1. Logical ALU (memory operand + load-use)

| Опкод | Семантика golden |
|---|---|
| `AAX` | `A <- A & X`, `Y <- 0`, `R <- logical` |
| `AEX` | `A <- A ^ X`, `Y <- old A`, `R <- logical` |
| `AOX` | `A <- A \| X`, `Y <- 0`, `R <- logical` |

`X` — слово памяти по `effective_addr = ea_field + M[reg] + ApplyC*C`.
Если `effective_addr == 0`, читается ноль без data-транзакции (zero-operand).
Опкод есть в `stack_load`-списке декодера; специальный stack-pop
(`ea_field==0 && reg==15`) **исключён** и трапуется, а не подменяется на M15.

### 2.2. Move / index / mode-register

| Опкод | Семантика golden |
|---|---|
| `XTA` | `A <- M[EA]`, `R <- logical`, load-use |
| `ATX` | полное 48-битное слово `A` в `M[EA]`; при `EA==0` запись отбрасывается |
| `ITA` | `A <- M[EA & 15]`, `R <- logical`; без data-транзакции |
| `XTR` | `R <- operand[46:41]`; при `EA==0` operand = 0 |
| `NTR` | `R <- c_applied_addr[5:0]` |
| `ATI` | `M[EA & 15] <- A[14:0]` |
| `MTJ` | `M[c_applied & 15] <- M[reg]` |
| `J_PLUS_M` | `M[c_applied & 15] <- M[c_applied & 15] + M[reg]` |
| `VTM` | `M[reg] <- c_applied_addr` |
| `UTM` | `M[reg] <- effective_addr` |

### 2.3. Branches

| Опкод | Условие golden | Цель |
|---|---|---|
| `UJ` | всегда | `effective_addr` |
| `VJM` | всегда; `M[reg] <- K+1` | `c_applied_addr` |
| `VZM`, `S36` | `M[reg] == 0` | `c_applied_addr` |
| `V1M`, `VLM` | `M[reg] != 0`; `VLM` ещё `M[reg] <- M[reg]+1` | `c_applied_addr` |
| `UZA` | по `R[4]/R[3]/R[2]` и A | `effective_addr`, `Y <- old A` |
| `U1A` | инверсия `UZA` | `effective_addr`, `Y <- old A` |

`S36` намеренно повторяет `VZM`, как в golden decoder/RTL, а не вводит
«собственную» семантику. Ветвь разрешается в EX, младшие IF/ID и FIFO
сбрасываются; сама ветвь доходит до MEM-WB и коммитится там. Цель ветви всегда
`H=0`, как в `besm6_arch_regs`.

### 2.4. H-half, K/H и zero-operand

- IF выдаёт половины `H=0/H=1` как M1; ID/EX/WB несут `K/H/W` инструкции.
- Commit в `besm6_arch_regs` идёт с `fetch_capture_i = retire_i = 1` и полями
  именно коммитящейся инструкции. Sequential-переход K/H, branch override,
  `MS_PC` для `VJM` и `MS_M_PLUS_1` для `VLM` совпадают с golden.
- `effective_addr == 0`: load даёт 0 без запроса, store отбрасывается, но
  инструкция всё равно коммитится; M-запись (например, `ATX` stack-форма)
  выполняется по общим правилам.

## 3. Явно не поддержано

Всё перечисленное распознаётся в ID как unsupported или как запрещённый
декодером класс. В MEM-WB ставится sticky `pipe_unsupported_o` и
`pipe_trap_o`; commit/запись памяти/`retired_o++` после этого не выполняются.

- **Extracode/privileged**: `MOD`, `EXT`, `S33`, `S46`, `S47`, `IJ`,
  `S20`, `S21`, все `S50`–`S77` (E50–E77). Никакой внешней границы,
  вектора или сервиса нет.
- **FPU**: `A+X`, `A-X`, `X-A`, `AMX`, `A*X`, `A/X`, `E+X`, `E-X`, `E+N`,
  `E-N`, `AVX`, `ARX`, `APX`, `AUX`, `ACX`, `ANX`, `ASX`, `ASN`, `RTE`,
  `YTA` (включая FPU-«сдвиги»).
- **Stack-формы**: `STX`, `XTS`, `ITS`, `STI`; второй M-порт; `M15--/M15++`;
  stack-predec для `stack_load` (`c_applied==0 && reg==15`).
- **C/ApplyC writers**: `UTC`, `WTC`. C читается адресным блоком, но в M2
  никто его не пишет; после reset `ApplyC=0`, поэтому CA == ea_field.
- **STOP/halt** (`OP_STOP`), trap/unsupported halt semantics.
- **OS-слой**: interrupts, IRQ vector/return, debug watch, MMU/data fault,
  supervisor/IJ/mod, native dispatch.
- **Branch-to-memory** `BS_MEMORY`: декодер его сейчас не порождает; путь
  оставлен только как явно неподдержанный.
- **Self-modifying store-to-fetch flush**: вход `invalidate_*` проброшен в
  FIFO, но если store попал в уже выданную younger-инструкцию, M2 не делает
  flush/refetch. Это M3.

Отдельно про store: по `docs/pipeline-plan.md` §5.2 обычный store БЭСМ-6 —
полное 48-битное слово, архитектурного read-modify-write у него нет. Поэтому
`ATX` в M2 — write-only. «Read+write RMW» в этом проекте есть только у
stack-форм (`STX/XTS/ITS/STI`) и у SRAM-макроса; stack-формы исключены, RMW
не подделывается.

## 4. Поведение стадий

### IF
`besm6_pipe_if` + `besm6_fetch_fifo` из M1. Один fetch на половину слова;
правая половина того же слова читается повторно (reuse не делается).
`flush_all_i` чистит FIFO и stage-регистры, но не архитектурные регистры.
Внешние `redirect_i`/`ext_skip_half_i` сохранены. Ветвь из EX сама подаёт
redirect и чистит FIFO + IF/ID.

### ID
- `besm6_decoder` по `W`, `besm6_address_unit`, `ea_field`, `reg_field`.
- Чтение A/Y/R/C и M[reg] (m0) + динамического M[EA&15]/M[c_applied&15]
  (m1). Forwarding A/Y/R/M0/M1 из EX и MEM-WB; приоритет EX, но load-like EX
  не форвардится и даёт ровно один bubble.
- Для `ITA` и `J_PLUS_M` m1-индекс зависит от уже вычисленного EA, поэтому
  hazard-порты специально разделены на m0 (`reg_field`) и m1 (динамический
  индекс).
- C/ApplyC — commit-time; в M2 нет C-writer'ов, так что forward C не нужен.

### EX
- `besm6_alu` для logical-группы; `Y`/`R` источники по декодеру.
- Load (`operand_read`, EA!=0) выдаёт `data_req_o` по EA; данные
  захватываются на границе EX/MEM-WB.
- Store-data — forwarded A именно этой инструкции; адрес — EA; сама запись
  только в MEM-WB.
- Ветвь разрешается в EX по forwarded A/R/selected_m; формируются
  `redirect_i/redirect_k_i/redirect_h_i`-эквиваленты внутри ядра.
- M next/адрес/разрешение записи вычисляются здесь. `VLM` пишет только при
  taken, `ATX` — только для stack-формы (`c_applied==0 && reg==15`).

### MEM-WB
- Один data-порт: committing nonzero store имеет приоритет; EX-read ждёт один
  цикл (store-to-load сериализация). Store с адресом 0 не занимает порт.
- Load-result: для load-like инструкций ALU/Y/R-часть пересчитывается в WB по
  захваченному operand; для остальных используются результаты из EX.
- Единственная запись архитектурного состояния: `besm6_arch_regs` с
  `fetch_capture_i=retire_i=1`, полями committing-инструкции, branch override;
  `retired_o` инкрементируется только здесь.
- A/Y/R/M пишутся с теми же масками/семантикой, что в golden:
  `RS_LOG/RS_ADD/RS_MULT`, `MS_*`, `write_m` gating, M0 не пишется.
- `pipe_unsupported_o/trap_o` — sticky; после trap нет commit/store/retire.

## 5. Lockstep-стенд

`sv/tb/besm6_core_pipe_lockstep_tb.sv`:

- golden `besm6_core` и DUT `besm6_core_pipe #(.LEGACY_M1_SKELETON(0))`
  работают на **независимых** копиях одной и той же простой памяти
  (комбинационное чтение, синхронная запись). Это исключает влияние одного
  ядра на timing другого.
- Снимок берётся по `retired`: `K/H/A/Y/R/C/ApplyC/M1..M15`,
  `trap/unsupported/halted`. Сравнение идёт по retired-индексу, не по такту.
- Записи памяти сравниваются в порядке commit, плюс финальный образ
  `0x000..0x5FF`. Ключ записи — `retired_before + 1`.
- `+RETIRES=N` останавливает оба ядра на фиксированном числе commit'ов;
  программы заканчиваются поддержанной ветвью на себя, без STOP.
- `+PROG=1/2/3` выбирает directed-программу.

Покрытие:

1. **prog=1, register/ALU chain.** `XTA`, `AAX/AEX/AOX`, `ATI` (M index),
   `AAX reg=1` (M RAW), `VTM` (M WAW), `MTJ`, `J_PLUS_M`, `UTM`, `VJM`;
   затем `VJM` на себя. Есть RAW/WAW по A, load-use, forwarding M из EX/WB,
   M-target/index.
2. **prog=2, memory.** load-use, store, store→load на тот же адрес (портовая
   сериализация), memory operand, `VTM`+`ITA` (M[EA&15]), store/load по
   адресу 0, store нуля, затем `UJ` на себя. Три реальных memory write.
3. **prog=3, branch/H-half.** Пары инструкций в одной слове (H=0/H=1),
   `V1M` not-taken, `VZM` taken, `UZA` taken по `R`-режиму и `A==0`, `U1A`
   not-taken, `VLM` taken с инкрементом M1 и циклом на word 0x40.

Фактический прогон (Icarus, `RETIRES=160`):

```text
PIPE_LOCKSTEP PASS prog=1 retired=160 memory_writes=0
PIPE_LOCKSTEP PASS prog=2 retired=160 memory_writes=3
PIPE_LOCKSTEP PASS prog=3 retired=160 memory_writes=0
```

При расхождении TB печатает ровно один `FIRST_DIVERGENCE retired=N field=...`
с golden/candidate значениями и затем `PIPE_LOCKSTEP FAIL`. В этой задаче
первого расхождения в финальном прогоне нет.

Negative control (pure Python, тот же
`tools/pipeline_lockstep_compare.py`): pristine snapshot проходит
`diff_snapshots`; порча `M5`, `K`, `H`, `A`, `Y`, `R`, `C` или `ApplyC`
отвергается, `LockstepComparator.observe` бросает `LockstepMismatch`.

## 6. Команды

Icarus (PowerShell; OSS CAD Suite в `%TEMP%\opencode\oss-cad\oss-cad-suite`):

```powershell
$suite = "$env:TEMP\opencode\oss-cad\oss-cad-suite"
$env:PATH = "$suite\bin;$suite\lib;$env:PATH"

iverilog -g2012 -s besm6_core_pipe_lockstep_tb -I sv/rtl `
  -o "$env:TEMP\opencode\pipe_lockstep_m2.vvp" `
  sv/rtl/besm6_pkg.sv sv/rtl/besm6_control.sv sv/rtl/besm6_decoder.sv `
  sv/rtl/besm6_address_unit.sv sv/rtl/besm6_alu.sv `
  sv/rtl/besm6_arch_regs.sv sv/rtl/besm6_memory_if.sv `
  sv/rtl/besm6_fetch_fifo.sv sv/rtl/besm6_pipe_if.sv `
  sv/rtl/besm6_pipe_hazard.sv sv/rtl/besm6_core.sv `
  sv/rtl/besm6_core_pipe.sv sv/tb/besm6_core_pipe_lockstep_tb.sv

foreach ($p in 1,2,3) {
  vvp "$env:TEMP\opencode\pipe_lockstep_m2.vvp" +PROG=$p +RETIRES=160
}
```

Unit-тесты (полный suite не запускался; dirty formal/media не трогались):

```powershell
python -X utf8 -m unittest `
  tests.test_besm6_core_pipe_lockstep `
  tests.test_besm6_pipeline_units `
  tests.test_pipeline_lockstep_compare -v
```

Итог: **11 tests OK** (M2 TB + negative control + M1 unit + comparator).

### 6.1. Verilator

```powershell
$env:VERILATOR_ROOT = "$suite\share\verilator"
verilator_bin.exe --lint-only -Wall -Wno-fatal `
  -GLEGACY_M1_SKELETON=0 --top-module besm6_core_pipe -Isv/rtl `
  sv/rtl/besm6_pkg.sv sv/rtl/besm6_decoder.sv `
  sv/rtl/besm6_address_unit.sv sv/rtl/besm6_alu.sv `
  sv/rtl/besm6_arch_regs.sv sv/rtl/besm6_fetch_fifo.sv `
  sv/rtl/besm6_pipe_if.sv sv/rtl/besm6_pipe_hazard.sv `
  sv/rtl/besm6_core_pipe.sv
```

Для **новых pipeline-файлов** — 0 warning'ов. Полный `-Wall` даёт 34
warning'а только из уже существующих и не редактировавшихся
`besm6_pkg.sv` / `besm6_fpu.sv` / `besm6_arch_regs.sv` (1×DECLFILENAME,
22×UNUSEDPARAM, 11×UNUSEDSIGNAL). Команда с явным исключением этих
унаследованных категорий даёт 0:

```powershell
verilator_bin.exe --lint-only -Wall -Wno-fatal `
  -Wno-UNUSEDPARAM -Wno-UNUSEDSIGNAL -Wno-DECLFILENAME `
  -GLEGACY_M1_SKELETON=0 --top-module besm6_core_pipe -Isv/rtl `
  sv/rtl/besm6_pkg.sv sv/rtl/besm6_decoder.sv `
  sv/rtl/besm6_address_unit.sv sv/rtl/besm6_alu.sv `
  sv/rtl/besm6_arch_regs.sv sv/rtl/besm6_fetch_fifo.sv `
  sv/rtl/besm6_pipe_if.sv sv/rtl/besm6_pipe_hazard.sv `
  sv/rtl/besm6_core_pipe.sv
# exit 0, 0 warnings
```

### 6.2. Yosys generic check/stat

Используется `slang`-frontend (native Yosys frontend не принимает
module-level `import besm6_pkg::*` из существующего decoder'а):

```powershell
yosys -Q -m slang -p "read_slang -j 1 --unroll-limit 10000 --single-unit `
  -I sv/rtl --top besm6_core_pipe -G LEGACY_M1_SKELETON=0 `
  sv/rtl/besm6_pkg.sv sv/rtl/besm6_decoder.sv `
  sv/rtl/besm6_address_unit.sv sv/rtl/besm6_alu.sv `
  sv/rtl/besm6_arch_regs.sv sv/rtl/besm6_fetch_fifo.sv `
  sv/rtl/besm6_pipe_if.sv sv/rtl/besm6_pipe_hazard.sv `
  sv/rtl/besm6_core_pipe.sv; `
  synth -top besm6_core_pipe; check; stat -top besm6_core_pipe"
```

Результат M2-конфигурации: `check` — **0 problems**; **8102 cells**;
**1277 FF** (995 `$_DFFE_PP0P_`, 2 `$_DFFE_PP1P_`, 280 `$_DFF_PP0_`).
Это структурные generic-числа, не area и не fmax; STA не делалась. Для
сравнения, M1 skeleton давал 1964 cells / 405 FF.

## 7. Что остаётся M3/M4

M2 закрыл больше, чем план отводил M2: кроме ID/EX здесь уже есть
MEM-WB commit, `retired_o`, store и forward из WB. Поэтому остаток M3/M4:

1. **M3, точные исключения и память:**
   - stack-формы `STX/XTS/ITS/STI`, второй M-порт, `M15--/M15++`,
     stack-predec для `stack_load`;
   - self-modifying store-to-fetch: flush уже выданных younger-инструкций,
     а не только FIFO-invalidate;
   - `UTC/WTC` + ApplyC, включая нулевой C и C-forwarding на commit;
   - `BS_MEMORY`, RMW/двухшаговые последовательности, store-queue и
     backpressure;
   - формальные commit/flush/forwarding-свойства и seeded-random lockstep.
2. **M4, полная ISA/OS-граница:**
   - extracode boundary E50–E77 и векторный/сервисный handshake;
   - IRQ entry/return, debug watch, MMU/fetch/data fault, supervisor/IJ/mod,
     native dispatch;
   - STOP/halt/trap/clear, `completion_held`;
   - full-ISA lockstep, 13 `.dub`, Dhrystone/BEMSH, измеренный CPI.
3. **Интеграция:** только после M3/M4 — filelist, SoC, один SRAM-порт
   fetch/data, store-to-fetch, CI и performance/STA.
4. **Убрать `LEGACY_M1_SKELETON`** после обновления M1 unit-harness; сейчас
   default-инстанс остаётся M1-совместимым, а M2 включается параметром `0`.
