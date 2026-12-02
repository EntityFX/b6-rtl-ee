# M4b2a: выбор pipeline-ядра в реальной `besm6_machine` по compile-time switch

Дата: 02.12.2026. Базовый HEAD: `cae743d` (`Add pipeline CPU wrapper and
controller integration`). Изменены только `sv/rtl/besm6_rtl.f`,
`sv/rtl/besm6_machine.sv` и добавлены новые `tests/test_besm6_machine_pipe.py`
и этот документ. `besm6_core.sv`, `besm6_cpu_top.sv`, `besm6_control.sv`,
`besm6_arch_regs.sv`, golden TB, `synth/**`, CI и golden-путь не менялись.
Коммит не создавался.

## 1. Итог

`besm6_machine` теперь умеет собираться с `-DBESM6_PIPE_CORE`: в этом режиме
CPU-границей становится `besm6_cpu_top_pipe`. Без define остаётся прежний
`besm6_core u_core`, поэтому golden-поведение по умолчанию сохраняется.

Smoke-фикстура и hello-фикстура дают на pipeline-сборке то же архитектурное
состояние, `retired`, символы, terminal-флаги и все 32768 слов RAM, что и
golden-сборка. Отличается только счётчик тактов TB (`cycles`), что ожидаемо:
это не CPI и не архитектурное состояние.

Ключевые строки (обе сборки):

```text
MACHINE_CHARS n=0
MACHINE_HALT cycles=13 retired=3 K=1001 H=1 A=123456789abc Y=000000000000 R=04 C=0 M14=0 trap=0 unsupported=0 xc_unsupported=0
MACHINE_TB PASS expect=2
```

```text
MACHINE_CHARS n=3 2d 42 fe
MACHINE_HALT cycles=44 retired=2 K=1001 H=1 A=000000000000 Y=000000000000 R=04 C=0 M14=1002 trap=0 unsupported=0 xc_unsupported=0
MACHINE_TB PASS expect=1
```

Для hello pipeline-сборка печатает `cycles=45` вместо `44`; все остальные
поля строки `MACHINE_HALT` совпадают. Полные дампы памяти `+DUMPMEM` для обеих
фикстур совпали построчно: `34816` строк (32768 слов + адресные строки
`$writememh`), `diff=0`.

## 2. Файлы

| Файл | Роль |
|---|---|
| `sv/rtl/besm6_rtl.f` | **изменён**: добавлены `besm6_core_pipe.sv` и `besm6_cpu_top_pipe.sv` |
| `sv/rtl/besm6_machine.sv` | **изменён**: `ifdef BESM6_PIPE_CORE` вокруг CPU-инстанса, golden-ветка не тронута |
| `tests/test_besm6_machine_pipe.py` | **новый**: source-checks, golden/pipeline компиляция и сравнение smoke/hello |
| `docs/pipeline-m4b2a.md` | этот отчёт |

В filelist перечислены только `besm6_core_pipe.sv` и
`besm6_cpu_top_pipe.sv`. Помощники (`besm6_pipe_if.sv`,
`besm6_pipe_mem_if.sv`, `besm6_pipe_hazard.sv`, `besm6_fetch_fifo.sv`) не
дублируются: их подтягивает `besm6_core_pipe.sv` через include с guard-ами.
`besm6_cpu_top_pipe.sv` в свою очередь include-ит `besm6_core_pipe.sv`, поэтому
явное перечисление обоих файлов безвредно.

## 3. Семантика switch

```systemverilog
`ifdef BESM6_PIPE_CORE
  besm6_cpu_top_pipe u_cpu ( ... );
  assign ext_req_o = ext_req;
`else
  besm6_core u_core ( ... существующий golden-инстанс ... );
`endif
```

- **Без define** — golden-путь: `besm6_core u_core`, старый handshake
  `phase_fetch_i`/`fetch_valid_i`/`fault_i`/`completion_held_i`, выходы
  `extracode_req_o` и т.д. Текст golden-ветки оставлен без изменений.
- **С `-DBESM6_PIPE_CORE`** — `besm6_cpu_top_pipe u_cpu`; внешние порты
  машины и wrapper-а остаются прежними.

Важное отличие от формулировки задачи: на этом HEAD `besm6_machine` вообще не
использует `besm6_cpu_top` — golden-ветка напрямую инстанцирует `besm6_core`
со старым core-handshake. Замена golden-ветки на `besm6_cpu_top u_cpu` была
бы изменением golden-поведения и сломала бы существующий TB. Поэтому
`besm6_cpu_top` в switch не добавлялся, а golden-ветка сохранена как есть.
Pipeline-ветка действительно использует `besm6_cpu_top_pipe`.

## 4. Отображение портов pipeline-ветки

| `besm6_machine` / CPU-сигнал | `besm6_cpu_top_pipe` | Примечание |
|---|---|---|
| `clk`, `rst`, `clear_i`, `privileged_i`, `boot_load_i`, `boot_k_i`, `boot_h_i` | одноимённые | прямое соединение |
| `phase_fetch_i`, `fetch_valid_i` | `fetch_ready_i = fetch_valid_i && phase_fetch_i` | сохраняет старую семантику «фаза + valid» |
| `fetch_data_i` | `fetch_data_i` | прямое соединение |
| `fault_i` | `fetch_error_i` | fault трактуется как ошибка выборки |
| `fetch_addr_o` | `fetch_addr_o` | прямое соединение |
| `cpu_mem_req/write/addr/wdata` | `mem_req_o/mem_write_o/mem_addr_o/mem_wdata_o` | data-порт конвейера |
| `cpu_mem_ready` | `mem_ready_i` | арбитраж wrapper-а сохранён |
| `mem_rdata_i` | `mem_rdata_i` | прямое соединение |
| — | `mem_be_o`, `mem_size_o` | не подключены: только полное слово |
| — | `mem_error_i` | `1'b0`: у машины нет отдельного bus-error входа |
| `ext_req/opcode/ea/m14/a` | `xc_req_o/opcode_o/ea_o/m14_o/a_o` | clean extracode ABI |
| `ext_done/a_result/a_we/r_result/r_we/halt/trap/unsup` | `xc_done_i/a_i/a_we_i/r_i/r_we_i/halt_i/trap_i/unsupported_i` | прямое соединение |
| `ext_return_k/h` | `xc_return_k_o/xc_return_h_o` | идут в wrapper как `dbg_k_i/dbg_h_i` |
| `xc_intercept_set` | `xc_intercept_set_i` | E75(16) |
| `dbg_arm_*`, `dbg_*_o` | одноимённые | прямой debug-watch проход |
| `halted_o`, `trap_o`, `unsupported_o`, `retired_o`, `opcode_o`, `stage_o`, `a_o`…`m_flat_o` | `halt_o`, `trap_o`, `unsupported_o`, `retired_o`, `opcode_o`, `stage_o`, `a_o`…`m_flat_o` | архитектурная наблюдаемость |
| `ext_req_o` (legacy machine output) | — | `assign ext_req_o = ext_req;` как alias golden-ядра |
| — | IRQ/`sup_*`/`xc_supervisor_o`/`xc_privileged_o`/`xc_r_o` | не подключены: M4b2b |

Ограничения pipeline-ветки, важные для M4b2b:

- `completion_held_i` не доходит до `besm6_cpu_top_pipe` (внутри обёртки он
  tied off), поэтому сценарии, где машина удерживает completion, в этом
  режиме не проверены;
- `privileged_i` принимается обёрткой, но M4a-ядро пока не имеет privilege-
  входа;
- `ea_o`/`effective_addr_o` — tie-off `0` на границе `besm6_cpu_top_pipe`;
- `xc_supervisor_o`, `xc_privileged_o`, `xc_return_k/h` не публикуются в
  wrapper полностью, IRQ-входы машины в этой ветке tied off нулями;
- `xc_r_o` не используется: wrapper по-прежнему получает архитектурный `r_o`,
  как и в golden-машине.

## 5. Точные результаты

### 5.1 `smoke.mem` (`+EXPECT=2`)

Golden и pipeline:

```text
MACHINE_CHARS n=0
MACHINE_HALT cycles=13 retired=3 K=1001 H=1 A=123456789abc Y=000000000000 R=04 C=0 M14=0 trap=0 unsupported=0 xc_unsupported=0
MACHINE_TB PASS expect=2
```

- `retired=3`, `K=0o1001`, `H=1`, `A=0x123456789ABC`;
- `Y=0`, `R=0o04`, `C=0`, `M14=0`;
- `trap=0`, `unsupported=0`, `xc_unsupported=0`;
- 32768 слов памяти: `diff=0`.

### 5.2 `hello.mem` (`+EXPECT=1`, внешний сервис *64)

Golden:

```text
MACHINE_CHARS n=3 2d 42 fe
MACHINE_HALT cycles=44 retired=2 K=1001 H=1 A=000000000000 Y=000000000000 R=04 C=0 M14=1002 trap=0 unsupported=0 xc_unsupported=0
MACHINE_TB PASS expect=1
```

Pipeline:

```text
MACHINE_CHARS n=3 2d 42 fe
MACHINE_HALT cycles=45 retired=2 K=1001 H=1 A=000000000000 Y=000000000000 R=04 C=0 M14=1002 trap=0 unsupported=0 xc_unsupported=0
MACHINE_TB PASS expect=1
```

Все поля, кроме `cycles`, совпадают; память: `diff=0`.

## 6. Несовпадение интерфейса существующего TB

Существующий `sv/tb/besm6_machine_tb.sv` содержит три
**диагностических** hierarchical reference в golden-ядро:

```text
dut.u_core.pvr_o      (строка 164, захват PC для +TRACE)
dut.u_core.w_q        (строка 183, +TRACEMEM)
dut.u_core.retire_o   (строка 208, +TRACE)
```

Поэтому компиляция **неизменённого** TB с `-DBESM6_PIPE_CORE` падает на
elaboration:

```text
sv/tb/besm6_machine_tb.sv:164: error: Unable to bind wire/reg/memory `dut.u_core.pvr_o' in `besm6_machine_tb'
sv/tb/besm6_machine_tb.sv:164: error: Unable to elaborate condition expression.
sv/tb/besm6_machine_tb.sv:183: error: Unable to bind wire/reg/memory `dut.u_core.w_q' in `besm6_machine_tb'
sv/tb/besm6_machine_tb.sv:208: error: Unable to bind wire/reg/memory `dut.u_core.retire_o' in `besm6_machine_tb'
```

`tests/test_besm6_machine_pipe.py` сначала компилирует именно неизменённый TB,
фиксирует эти три имени, а затем компилирует тот же исходник с заменой только
этих диагностических ссылок:

```text
dut.u_core.pvr_o    -> 1'b0
dut.u_core.w_q      -> 24'd0
dut.u_core.retire_o -> dut.u_cpu.commit_o
```

Функциональная часть TB (`+EXPECT`, `+MEM`, `+DUMPMEM`, сравнение состояния и
памяти) не меняется. Это единственное расхождение с требованием «скомпилировать
существующий TB без изменений»; golden-путь при этом остаётся полностью
рабочим. В M4b2b нужно либо публиковать эквиваленты `pvr_o`/`w_q`/`retire_o`
на границе обёртки, либо заменить эти trace-хуки на официальные порты.

## 7. Тесты и команды

Icarus 14, `%TEMP%\opencode\oss-cad\oss-cad-suite`:

```powershell
$suite = "$env:TEMP\opencode\oss-cad\oss-cad-suite"
$env:PATH = "$suite\bin;$suite\lib;$env:PATH"
$env:IVERILOG_BIN = "$suite\bin"
```

Новый тест:

```powershell
python -X utf8 -m unittest -v tests.test_besm6_machine_pipe
```

Результат: **4 tests OK**.

Обязательная пара регрессий вместе с новым тестом:

```powershell
python -X utf8 -m unittest -v tests.test_besm6_rtl `
  tests.test_besm6_cpu_top_pipe_lockstep tests.test_besm6_machine_pipe
```

Результат: **Ran 20 tests, OK**.

Дополнительно golden machine-тест через filelist (без define):

```powershell
python -X utf8 -m unittest -v `
  tests.test_besm6_xc_wrapper.TestMachineIcarus.test_hello_and_smoke_through_cpu_wrapper_and_ram
```

Результат: **1 test OK**.

## 8. Verilator

```powershell
$env:VERILATOR_ROOT = "$suite\share\verilator"
verilator_bin.exe --lint-only -Wall -Wno-fatal `
  -Wno-UNUSEDPARAM -Wno-UNUSEDSIGNAL -Wno-DECLFILENAME `
  -Isv/rtl --top-module besm6_machine -f sv/rtl/besm6_rtl.f
# и та же команда с -DBESM6_PIPE_CORE
```

Результат:

- без define: **exit 0**, 122 warning, 0 error;
- с `BESM6_PIPE_CORE`: **exit 0**, 96 warning, 0 error.

Предупреждения унаследованные: `WIDTHEXPAND` (51), `WIDTHTRUNC` (18),
`PINCONNECTEMPTY` (14); `PINMISSING` — 39 в golden и 13 в pipeline. Разница по
`PINMISSING` объясняется тем, что `u_cpu` перечисляет все порты обёртки, тогда
как golden `u_core` исторически оставляет часть наблюдательных выходов
неподключёнными. Новых `UNDRIVEN`/`Error` нет; после добавления alias
`ext_req_o = ext_req` предупреждение `UNDRIVEN` исчезло.

## 9. Yosys

Команда из M4b1, адаптированная под machine и define:

```powershell
yosys -Q -m slang -p "read_slang --single-unit -j 1 --unroll-limit 10000 `
  -I sv/rtl -D BESM6_PIPE_CORE -F sv/rtl/besm6_rtl.f --top besm6_machine; `
  synth -top besm6_machine -noabc -noshare; check; stat -top besm6_machine"
```

Результат: **exit 1**, `check` не достигнут. Это не регрессия от switch:
точно та же ошибка воспроизводится без define.

```text
sv/rtl/besm6_media.sv:1098: Warning: asynchronous load value missing for variable '\u_wrapper.u_media.p_attach.i'
sv/rtl/besm6_machine.sv:453: ERROR: condition cannot be matched to any signal from the event list
ERROR: Design elaboration failed
```

Причина — существующий `always_ff @(posedge clk or posedge rst)` с условием
`if (rst || clear_i)` в `besm6_machine.sv`; slang не может сопоставить
`clear_i` с event list. Запасной `read_verilog -sv` frontend тоже не подходит:
падает на `besm6_decoder.sv:59: ERROR: syntax error, unexpected TOK_IMPORT`.
Поэтому корректного `check` на всей машине с define получить нельзя без
изменения унаследованного RTL; **0 problems не заявляется**.

## 10. Что должен добавить M4b2b

1. **MMU / page / protection / refresh**: провести fetch/data `mem_error_i`,
   page fault, write-protect и refresh-busy через реальные хуки
   `besm6_mem_controller`; сейчас `mem_error_i` в машине tied off, а `fault_i`
   идёт только в fetch-side.
2. **IRQ/debug/supervisor**: подключить внешний IRQ-контроллер вместо
   `irq_i=0`, проверить E67 arm/debug transport, `sup_*`, `xc_supervisor_o`,
   `xc_privileged_o`, `xc_return_k/h`, `privileged_i` и `completion_held_i`.
3. **EA/privilege observability**: заполнить `ea_o`, `effective_addr_o`,
   `xc_return_k/h`, `xc_privileged_o`; сейчас на границе
   `besm6_cpu_top_pipe` это tie-off.
4. **Queue/arbitration**: специфицировать posted-write queue-full stall
   MEM-WB commit, drain ordering, store acknowledgement, согласованность
   внутреннего store buffer с очередью контроллера и арбитраж fetch/data без
   голодания; отдельно проверить приоритет wrapper-а над CPU.
5. **13 `.dub` + Dhrystone/BEMSH**: прогнать полный набор с точными
   `retired`, directed IRQ/debug/MMU/fault/STOP; сейчас проверены только
   `smoke.mem` и `hello.mem`.
6. **CPI**: `cycles=13/44/45` в этом отчёте — только счётчик TB, не CPI.
   Нужна отдельная методика измерения CPI на длинных программах.
7. **Trace-интерфейс**: убрать зависимость TB от `dut.u_core.pvr_o/w_q/retire_o`
   (официальные trace-порты или эквиваленты на обёртке), чтобы существующий
   TB компилировался с define без source-преобразования.
8. **Полная интеграция machine/SoC**: по желанию заменить compile-time define
   на явный параметр/выбор в SoC-топах, сохранив golden default, и обновить
   synthesis-скрипты с учётом выбранного ядра.
