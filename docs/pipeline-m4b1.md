# M4b1: SoC-обёртка конвейера и lockstep через реальный контроллер памяти

Дата: 02.12.2026. Базовый HEAD: `41c6603` (`Add pipeline store buffer and
backpressure`). Добавлены только новые файлы; `besm6_core.sv`,
`besm6_cpu_top.sv`, `besm6_core_pipe.sv`, `besm6_control.sv`,
`besm6_arch_regs.sv`, golden TB, `synth/**`, CI и filelist не изменялись.
Коммит не создавался, в machine/SoC конвейер не включён.

## 1. Итог

`besm6_cpu_top_pipe` имеет тот же внешний порт-лист, что и golden
`besm6_cpu_top`, и внутри содержит только `besm6_core_pipe` с адаптацией
портов. Интеграционный TB запускает golden CPU и pipeline CPU каждый через
**свой настоящий** `besm6_mem_controller` + `besm6_ram` на одинаковом образе
памяти и одинаковом bootstrap K/H. Финальные K/H/A/Y/R/C/ApplyC/M1..M15,
`retired_o`, все 32768 слов памяти и halt/trap/unsupported совпадают.

Ключевая строка:

```text
CPU_TOP_PIPE_LOCKSTEP PASS retired=17 commits=17 K=44 H=1 A=000000000005 Y=000000000000 R=04 C=0 ApplyC=0 M2=443 MEM200=000000000000 memory_words=32768 halt=1 trap=0 unsupported=0 cycles=95
```

`K=44` — восьмеричное `0o44` = `0x24`. `M2=443` — восьмеричное `0o443` =
`0x123`. Счётчик `cycles=95` относится к интеграционному TB и не является
CPI-оценкой.

## 2. Файлы

| Файл | Роль |
|---|---|
| `sv/rtl/besm6_cpu_top_pipe.sv` | **новый** SoC-обёртка с портами golden `besm6_cpu_top`, внутри `besm6_core_pipe` |
| `sv/tb/besm6_cpu_top_pipe_lockstep_tb.sv` | **новый** интеграционный TB: golden и pipeline CPU через реальные `besm6_mem_controller` + `besm6_ram` |
| `tests/test_besm6_cpu_top_pipe_lockstep.py` | **новый** source-checks, компиляция/запуск через `tools/rtl_sim.py`, skip без Icarus |
| `docs/pipeline-m4b1.md` | этот отчёт |

Обёртка self-contained: она `include`-ит `besm6_core_pipe.sv`, поэтому
компилируется и одна, а явное перечисление pipeline-файлов в TB безвредно
(include-guard). В `sv/rtl/besm6_rtl.f` обёртка **не добавлена**.

## 3. Отображение портов

Внешние имена, направления и ширины совпадают с `besm6_cpu_top` (84 порта,
1039 бит). Внутреннее отображение:

| Внешний порт | `besm6_core_pipe` | Примечание |
|---|---|---|
| `fetch_addr_o`, `fetch_data_i` | `fetch_addr_o`, `fetch_data_i` | прямое соединение |
| `fetch_req_o` | `fetch_req_o` | дополнительно маскируется `~rst & ~boot_load_i`, как golden boundary |
| `fetch_ready_i` | `fetch_ready_i` | в ядро идёт `fetch_ready_i & ~rst & ~boot_load_i` |
| `fetch_error_i` | `fetch_fault_i` | ошибка привязывается к выбранному полуслову |
| `mem_req_o`, `mem_write_o`, `mem_addr_o`, `mem_wdata_o` | `data_req_o`, `data_write_o`, `data_addr_o`, `data_wdata_o` | настоящий valid/ready data-порт |
| `mem_ready_i`, `mem_rdata_i` | `data_ready_i`, `data_rdata_i` | прямое соединение |
| `mem_error_i` | `data_fault_i` | точная data-ошибка на владеющей инструкции |
| `mem_be_o` | — | постоянно `6'h3F` |
| `mem_size_o` | — | постоянно `2'd0` |
| `xc_req_o`, `xc_opcode_o`, `xc_ea_o`, `xc_m14_o`, `xc_a_o`, `xc_r_o` | `ext_req_o`, `ext_opcode_o`, `ext_ea_o`, `ext_m14_o`, `ext_a_o`, `ext_r_o` | прямой extracode ABI |
| `xc_done_i`, `xc_a_i`, `xc_a_we_i`, `xc_r_i`, `xc_r_we_i`, `xc_halt_i`, `xc_trap_i`, `xc_vector_i` | `ext_done_i`, `ext_a_i`, `ext_a_we_i`, `ext_r_i`, `ext_r_we_i`, `ext_halt_i`, `ext_trap_i`, `ext_vector_i` | прямой ABI |
| `xc_unsupported_i` | `ext_trap_i` | OR-ится в trap, как в golden boundary |
| `xc_supervisor_o` | `ext_supervisor_o` | прямое соединение |
| `irq_*`, `dbg_*`, `sup_*` | одноимённые | прямое соединение |
| `clear_i`, `boot_load_i`, `boot_k_i`, `boot_h_i` | одноимённые | прямое соединение |
| `commit_o` | `retire_o` | единственная точка commit |
| `halt_o` | `pipe_halted_o` | STOP/terminal halt |
| `trap_o` | `pipe_trap_o` | latched trap/fault |
| `unsupported_o` | `pipe_unsupported_o` | terminal unsupported |
| `retired_o`, `a_o`, `y_o`, `r_o`, `k_o`, `h_o`, `c_o`, `apply_c_o`, `m_flat_o` | одноимённые | прямая архитектурная наблюдаемость |
| `valid_o` | `ex_wb_valid_o` | commit-стадия валидна |
| `hold_o` | `if_stalled_o` | IF stall |
| `stage_o` | производный | 0=idle, 1=IF/ID, 2=ID/EX, 3=EX/MEM-WB |
| `opcode_o` | `opcode_of(ex_wb_w_o)` | декодирование W commit-стадии |

Осознанные ограничения M4b1 (порты есть, значения пока не публикуются):

- `ea_o` и `effective_addr_o` = 0: `besm6_core_pipe` M4a не выносит общий EA
  на границу;
- `xc_return_k_o`, `xc_return_h_o`, `xc_privileged_o` = 0: pipeline-ядро не
  публикует эти поля `besm6_extracode` наружу;
- `privileged_i` принимается, но M4a-ядро пока не имеет privilege-входа;
  привилегированные формы остаются задачей M4b2;
- `xc_r_o` подключён к `ext_r_o` (extracode-граница), а не к
  архитектурному `r_o`, как в golden `besm6_cpu_top`. В M4b1 это не
  проверяется, потому что программа не содержит extracode.

## 4. Интеграционный TB

В TB одновременно существуют два независимых тракта:

```text
u_g_cpu (besm6_cpu_top)      -> u_g_ctrl (besm6_mem_controller) -> u_g_ram (besm6_ram)
u_p_cpu (besm6_cpu_top_pipe) -> u_p_ctrl (besm6_mem_controller) -> u_p_ram (besm6_ram)
```

- Оба RAM инициализируются одним и тем же кодом TB; перед запуском все 32768
  слов сравниваются (`CPU_TOP_PIPE_INIT_DIVERGE` при расхождении).
- Оба CPU получают одинаковые `boot_k_i=0x20`, `boot_h_i=0`,
  `clear_i=0`, `privileged_i=0`.
- IRQ/debug/extracode-входы неактивны; page-protect/refresh контроллеров
  равны 0; SRAM-side `mem_error_i` явно 0 (у функциональной `besm6_ram` нет
  error-порта).
- После halt обоих CPU TB ждёт опустошения очередей обоих контроллеров, затем
  сравнивает полную память.

Направленная программа (обычный ISA, без extracode):

```text
0x20L  VTM  M2 <- 0x0123
0x20R  XTA  A <- [0x100] = +3.0
0x21L  A-X  A <- A - [0x101] = A - 1.0      \
0x21R  ATX  [0x200] <- A                     | цикл
0x22L  NTR  R <- 4 (режим A!=0)              |
0x22R  U1A  0x21, пока A != 0               /
0x23L  XTA  A <- [0x200] (последнее значение 0)
0x23R  AOX  A <- A | [0x102] = 5
0x24L  STOP
```

Данные: `[0x100]=+3.0`, `[0x101]=+1.0`, `[0x102]=5`,
`[0x200]` изначально `0xDEADBEEF` и перезаписывается циклом. Цикл выполняет
три вычитания (`3 -> 2 -> 1 -> 0`), после чего `U1A` не переходит и программа
доходит до `STOP`.

Сравниваются:

- `retired_o` и независимый счётчик импульсов `commit_o`;
- K/H, A/Y/R/C, ApplyC, полный `m_flat_o` (M1..M15);
- halt/trap/unsupported;
- все 32768 слов RAM.

## 5. Результаты

Интеграционный TB:

```text
CPU_TOP_PIPE_LOCKSTEP PASS retired=17 commits=17 K=44 H=1 A=000000000005 Y=000000000000 R=04 C=0 ApplyC=0 M2=443 MEM200=000000000000 memory_words=32768 halt=1 trap=0 unsupported=0 cycles=95
```

- `retired=17`: VTM + XTA + 3 x (A-X, ATX, NTR, U1A) + XTA + AOX + STOP;
- `commits=17` в обоих трактах, совпадает с `retired_o`;
- финальные A=5, Y=0, R=4, C=0, ApplyC=0, M2=0x123;
- `MEM[0x200]=0`, полная память совпала во всех 32768 словах;
- оба CPU дошли до STOP: `halt=1 trap=0 unsupported=0`.

`tests.test_besm6_cpu_top_pipe_lockstep`: **4 tests OK** (1 source/port,
1 widths, 1 mapping, 1 compile+run). Без Icarus тест делает clean skip.

Golden-регрессия (запускалась только запрошенная пара):

```text
tests.test_besm6_cpu_top + tests.test_besm6_rtl: Ran 17 tests, OK
```

Полный suite не запускался.

## 6. Команды

Icarus 14, `%TEMP%\opencode\oss-cad\oss-cad-suite`:

```powershell
$suite = "$env:TEMP\opencode\oss-cad\oss-cad-suite"
$env:PATH = "$suite\bin;$suite\lib;$env:PATH"
$env:IVERILOG_BIN = "$suite\bin"

iverilog -g2012 -s besm6_cpu_top_pipe_lockstep_tb -I sv/rtl `
  -o "$env:TEMP\opencode\cpu_top_pipe.vvp" `
  sv/rtl/besm6_pkg.sv sv/rtl/besm6_control.sv sv/rtl/besm6_decoder.sv `
  sv/rtl/besm6_address_unit.sv sv/rtl/besm6_alu.sv `
  sv/rtl/besm6_arch_regs.sv sv/rtl/besm6_memory_if.sv `
  sv/rtl/besm6_extracode.sv sv/rtl/besm6_core.sv sv/rtl/besm6_cpu_top.sv `
  sv/rtl/besm6_core_pipe.sv sv/rtl/besm6_cpu_top_pipe.sv `
  sv/rtl/besm6_mem_controller.sv sv/tb/besm6_ram.sv `
  sv/tb/besm6_cpu_top_pipe_lockstep_tb.sv
vvp "$env:TEMP\opencode\cpu_top_pipe.vvp"
```

Python:

```powershell
python -X utf8 -m unittest -v tests.test_besm6_cpu_top_pipe_lockstep
python -X utf8 -m unittest -v tests.test_besm6_cpu_top tests.test_besm6_rtl
```

## 7. Verilator и Yosys

Verilator (обёртка компилируется одна, include подтягивает pipeline-файлы):

```powershell
$env:VERILATOR_ROOT = "$suite\share\verilator"
verilator_bin.exe --lint-only -Wall -Wno-fatal `
  -Wno-UNUSEDPARAM -Wno-UNUSEDSIGNAL -Wno-DECLFILENAME `
  -Isv/rtl --top-module besm6_cpu_top_pipe sv/rtl/besm6_cpu_top_pipe.sv
```

Результат: **exit 0, 0 warnings**. Неиспользуемые наблюдательные выходы
pipeline-ядра намеренно оставлены открытыми; для них стоит локальный
`PINCONNECTEMPTY` lint-off.

Yosys generic:

```powershell
yosys -Q -m slang -p "read_slang -j 1 --unroll-limit 10000 --single-unit `
  -I sv/rtl --top besm6_cpu_top_pipe sv/rtl/besm6_cpu_top_pipe.sv; `
  synth -top besm6_cpu_top_pipe -noabc -noshare; `
  check; stat -top besm6_cpu_top_pipe"
```

Результат: `check` — **0 problems**; **190696 cells**, **2351 FF**
(`$_DFFE_PP0P_` 2047, `$_DFFE_PP1P_` 12, `$_DFF_PP0_` 291,
`$_DFF_PP1_` 1). Разбивка комбинационной части: `$_MUX_` 78027,
`$_AND_` 48127, `$_OR_` 27355, `$_XOR_` 23752, `$_NOT_` 11084.

Число FF совпадает с M4a `besm6_core_pipe` (2351): обёртка не добавляет
состояния. Cells чуть меньше M4a-отчёта (190925), потому что неподключённые
наблюдательные выходы ядра после синтеза вычищаются. Это generic pre-ABC
числа, не area и не fmax.

## 8. Границы и что должен добавить M4b2

Сделано в M4b1:

- реальный путь fetch/data через `besm6_mem_controller` + `besm6_ram`;
- полный финальный lockstep архитектуры, счётчика retired и памяти;
- source/mapping тесты и чистый lint/synth обёртки.

Не сделано намеренно:

- обёртка **не** добавлена в `besm6_rtl.f`, machine/SoC и не выбрана по
  умолчанию; golden-путь остаётся нетронутым;
- не проверялись extracode, IRQ, debug-watch, supervisor, MMU/page-fault и
  refresh на интеграционном уровне;
- `ea_o`/`effective_addr_o`/`xc_return_k_o`/`xc_return_h_o`/
  `xc_privileged_o` — tie-off, а `privileged_i` пока не влияет на decode;
- TB ждёт опустошения очередей контроллеров после halt; поведение
  «остановиться с непустой очередью» и queue-full backpressure не
  моделируется;
- нет formal-свойств и нет полного regression.

Чек-лист M4b2:

1. **Machine/SoC selection**: добавить pipeline-обёртку в filelist и
   machine/SoC за явным параметром/переключателем, сохранив golden default.
2. **MMU/page/protection/refresh**: провести fetch/data `mem_error_i`,
   page fault, write-protect и refresh-busy через реальные хуки
   `besm6_mem_controller`, проверить precise fetch/data exceptions.
3. **IRQ/debug wiring**: подключить внешний IRQ-контроллер, E67 arm decode,
   debug transport и supervisor ABI; сейчас порты есть, но интеграционно не
   проверены.
4. **Queue/arbitration**: специфицировать posted-write queue-full stall
   MEM-WB commit, drain ordering, store acknowledgement, согласованность
   внутреннего store buffer с очередью контроллера и арбитраж fetch/data без
   голодания.
5. **Полная регрессия**: 13 `.dub`, Dhrystone/BEMSH с точными retired,
   directed IRQ/debug/MMU/fault/STOP и, при необходимости, формальные
   свойства single-outstanding / no-store-after-flush.
