# M4b2b: реальные `.dub` на pipeline-машине

Дата: 02.12.2026. Базовая точка для этих изменений: `97f8a70` (`Wire pipeline
CPU into machine behind compile-time switch`). Во время работы другой агент
добавил `ba45c41` (`Record 13/13 dub result on current tree`), который меняет
только `docs/example-regression.md`; файлы M4b2b он не затрагивает. Коммит
M4b2b не создавался. Изменены только
`sv/tb/besm6_machine_tb.sv`, `tools/rtl_sim.py`,
`tools/dub_regression.py` и добавлены новые `tests/test_besm6_machine_pipe_dub.py`
и этот документ. `besm6_core.sv`, `besm6_cpu_top.sv`, `besm6_core_pipe.sv`,
golden TB, `synth/**`, CI и golden-значения не менялись.

## 1. Итог

- **`examples/assem.dub` на pipeline-ядре: PASS.** STOP, K/H/A/Y/R/C/M1..M15,
  все 32768 слов памяти и весь декодированный вывод совпали с C#.
- **`examples/b/hello.dub` на pipeline-ядре: BLOCKED.** Машина дошла до
  `trap=1` на `retired=5 143 120` вместо STOP; вывод оборван, память
  расходится. Точка первого расхождения и причина приведены в разделе 5.
- Golden-путь по умолчанию не менялся: `tests.test_besm6_rtl` и
  `tests.test_besm6_machine_pipe` зелёные, golden-ветка TB и компиляция без
  define работают как раньше.

## 2. Переключатель и флаги

### 2.1. TB без runtime-патчинга

Три диагностических hierarchical reference в `besm6_machine_tb.sv`
(`dut.u_core.pvr_o`, `dut.u_core.w_q`, `dut.u_core.retire_o`) теперь стоят
только в golden-ветке:

```systemverilog
`ifdef BESM6_PIPE_CORE
  wire        trace_pvr_o    = 1'b0;          // у pipeline нет PVR-трассы
  wire [23:0] trace_w        = 24'd0;         // +TRACEMEM только для golden
  wire        trace_retire_o = dut.u_cpu.commit_o;
`else
  wire        trace_pvr_o    = dut.u_core.pvr_o;
  wire [23:0] trace_w        = dut.u_core.w_q;
  wire        trace_retire_o = dut.u_core.retire_o;
`endif
```

`pvr_o` и `w_q` питают только `+TRACE`/`+TRACEMEM`; архитектурных значений
у них нет, поэтому эквивалент — ноль. `retire_o` заменён на официальный
`commit_o` границы `besm6_cpu_top_pipe`. Функциональная часть TB не менялась,
runtime-замена исходника больше не нужна.

Дополнительно добавлен только диагностический `+TRACESTRIDE=<n>`
(по умолчанию `1`, golden-поведение `+TRACE` не меняется). Он позволяет
печатать каждую n-ю инструкцию и не замедлять длинные прогоны.

### 2.2. Флаги runner-ов

`tools/rtl_sim.py` и `tools/dub_regression.py` получили:

```text
--pipe-core              добавить -DBESM6_PIPE_CORE (по умолчанию выключено)
--define NAME            произвольный -DNAME (повторяемый)
```

Без флагов командная строка компиляции остаётся прежней (golden
`besm6_core u_core`), поэтому поведение по умолчанию не изменилось.

Примеры:

```powershell
python -X utf8 tools/rtl_sim.py --top besm6_machine `
    --mem sv/tb/fixtures/smoke.mem --expect 2 --pipe-core

python -X utf8 tools/dub_regression.py `
    --out-root "$env:TEMP\b6-m4b2b" --only examples/assem.dub `
    --pipe-core --instr-limit 2000000 --maxc 10000000
```

## 3. Методика сравнения

`dub_regression.py` для каждого job-а:

1. запускает C# reference (`tools/CSharpBridge`) и экспортирует load-time
   fixture;
2. компилирует `besm6_machine_tb` один раз с `--pipe-core`;
3. запускает `+EXPECT=3 +BOOTK +MAXC +PRINT_DEFERRED +CHAROUT +DUMPMEM` и
   media-plusargs;
4. сравнивает STOP, K/H/A/Y/R/C, M1..M15, все 32768 слов и декодированный
   `*64`/`*71` вывод.

`PASS` требует STOP и точного совпадения state, memory и output. Один только
`retired`/`cycles` PASS не делает.

## 4. `examples/assem.dub`: PASS

Команда:

```powershell
python -X utf8 tools/dub_regression.py `
  --out-root "$env:TEMP\opencode\b6-m4b2b" --run-id assem-pipe-1 `
  --pattern "examples/assem.dub" --pipe-core `
  --instr-limit 2000000 --maxc 10000000
```

Точные строки:

```text
DHRYSTONE_HALT cycles=2566302 retired=880206 K=1002 H=0 A=09817bea0000 Y=000000000000 R=06 C=1000 M14=0 MFLAT=15c0c00001fc00000e9000026dc4b0e3db12bcfff8000095e50b784bd trap=0 unsupported=0 xc_unsupported=0
PASS: STOP; state, memory and output match C#
```

Сравнение:

| Проверка | Результат |
|---|---|
| STOP | да, `trap=0`, `unsupported=0`, `xc_unsupported=0` |
| K/H/A/Y/R/C | совпали |
| M1..M15 | совпали (`"m": true`) |
| Память | `0/32768` расхождений |
| Вывод | `EXACT`, 1302/1302 символа, 0 replacement |
| C# instructions | 880205, `stopped=true`, limit не превышен |

CPI:

```text
pipeline: 2 566 302 cycles / 880 206 retired = 2.916 CPI
golden:   3 737 457 cycles / 880 206 retired = 4.246 CPI
```

То есть на этой программе pipeline не только корректен, но и на ~31% быстрее
golden по тактам. Это измерение тактов TB, а не синтезированный fmax.

## 5. `examples/b/hello.dub`: BLOCKED

Команда:

```powershell
python -X utf8 tools/dub_regression.py `
  --out-root "$env:TEMP\opencode\b6-m4b2b" --run-id hello-pipe-2 `
  --pattern "examples/b/hello.dub" --pipe-core `
  --instr-limit 8000000 --maxc 40000000
```

Фактический результат:

```text
DHRYSTONE_HALT cycles=15591589 retired=5143120 K=7407 H=0 A=000000000000 Y=000000000000 R=06 C=7404 M14=32305 MFLAT=15c01a62afcf51bc3c9c782818b1830dc9c605000000000cf81a14062 trap=1 unsupported=0 xc_unsupported=0
BLOCKED: RTL halted with trap=1
```

Сравнение с C#:

| Проверка | RTL | C# / golden | Итог |
|---|---|---|---|
| STOP | `trap=1` | STOP | FAIL |
| retired | 5 143 120 | 5 735 543 (golden) | оборвано |
| cycles | 15 591 589 | 24 747 285 (golden) | частично |
| K/H | `K=7407 H=0` | STOP state | FAIL |
| A/Y/R/C | `A=0 Y=0 R=06 C=7404` | STOP state | FAIL |
| M1..M15 | `M14=32305` и др. | STOP state | FAIL |
| память | 12 313 слов расходятся | 0/32768 у golden | FAIL |
| вывод | 920 символов | 2386 символов | FAIL, обрыв после `*MADLEN,L=0` / `MAIN ... RT 1.0*` |

Частичный CPI до trap: `15 591 589 / 5 143 120 = 3.032`, но это не CPI
завершённой программы и не сравним с golden `24 747 285 / 5 735 543 = 4.315`.

### 5.1. Первое расхождение (точная инструкция)

Полная трассировка `+TRACE=1 +TRACEFROM=5000000 +TRACESTRIDE=1` и
C# reference trace (`CSharpBridge ... trace.jsonl 5000000`) дают точку
первого расхождения:

```text
retired/step = 5 143 118
PC           = K=0o7405, H=0  (левый полуслов)
expected op  = WTC (7'd67), raw half = 0x098e7e, EA=0o7176
C# before    = K=0o7405/H=0, C=0o7404, M5=6320, M15=22273
C# after     = K=0o7405/H=1, C=0o53401, M5=6320, M15=22273, A=0, Y=0, R=06
RTL after    = K=0o7405/H=1, C=0o7404,  M5=0,    M15=22272, A=0, Y=0, R=06
```

Сырые строки-доказательства (C# typed trace; `sequence` на 1 меньше
`step`, потому что запись фиксирует инструкцию до следующего step):

```text
seq=5143117 raw=000000098e7e op=Wtc addr=3710 reg=0 before(K=3845,RH=False,A=000000000000,Y=000000000000,R=06,C=07404,EA=07176,M14=327)
   after(K=3845,RH=True,A=000000000000,Y=000000000000,R=06,C=53401,EA=07176,M14=327,M15=22273)
```

```text
TRACE ret=5143117 ... K=7405 HH=0 ... C=7404 ... M14=22511 M15=53401 ... op=41
TRACE ret=5143118 ... K=7405 HH=1 ... C=7404 ... M14=507   M15=53400 ... op=41
```

(M14/M15 здесь напечатаны в восьмеричном виде: `22511` = 9545,
`507` = 327, `53401` = 22273, `53400` = 22272.)

То есть pipeline **не записал C**, обнулил M5 и уменьшил M15; в
`opcode_o` на этом commit видно `STI` (`op=0o41`), а не WTC. Это
stack-подобный эффект вместо WTC. Предшествующая инструкция (retired
5 143 117) — extracode S70 (`op=56`, raw half `0x038147`, M14=EA=327) —
ещё совпала с C# по K/H, C, M5, M14 и M15. Следовательно, расхождение
внесено на следующем полуслове после extracode, а не накоплено ранее.

До этой точки состояние совпадает точно:

- `+TRACESTRIDE=1000` от `ret=2` до `5 142 002` — 5 144 контрольных точки,
  0 расхождений по K/H/A/Y/R/C/M1..M15;
- stride=1 от `ret=5 000 001` до `5 143 117` — 143 117 инструкций,
  0 расхождений.

После этого шага pipeline продолжает по неверному пути. K/H впервые
расходятся на `retired=5 143 120`: RTL `K=0o7407/H=0` против C#
`K=0o7406/H=1`; на этом же шаге RTL уходит в `trap=1`. Это уже следствие,
а не первичная точка. Исправление относится к pipeline core
(`besm6_core_pipe.sv`) / границе `besm6_cpu_top_pipe.sv`, которые в M4b2b
редактировать было запрещено.

## 6. Golden default

После изменений выполнены обязательные регрессии:

```powershell
python -X utf8 -m unittest -v tests.test_besm6_rtl tests.test_besm6_machine_pipe
# Ran 16 tests ... OK

python -X utf8 -m unittest -v `
  tests.test_besm6_machine_pipe_dub.MachinePipeDubSourceTests `
  tests.test_besm6_machine_pipe_dub.MachinePipeCompileTests
# Ran 3 tests ... OK
```

`test_besm6_machine_pipe_dub` заново компилирует **неизменённый**
`besm6_machine_tb.sv` с `-DBESM6_PIPE_CORE` (без source-патча) и сравнивает
smoke/hello fixture с golden-сборкой: state, chars и все 32768 слов совпали.
Длинные `.dub`-тесты в нём включаются только через
`BESM6_PIPE_DUB=1` / `BESM6_PIPE_DUB_HELLO=1` и иначе skip-аются. Проверено:

```powershell
$env:BESM6_PIPE_DUB="1"
python -X utf8 -m unittest -v `
  tests.test_besm6_machine_pipe_dub.MachinePipeDubTests.test_assem_dub_pipe
# Ran 1 test in 476.565s ... OK   (assem: PASS)
```

## 7. Что должен добавить M4b2c/M5

1. **Исправить найденный pipeline-блокер** (раздел 5.1): на retired
   `5 143 118`, `K=0o7405/H=0`, инструкция WTC после extracode S70 получает
   stack-подобный эффект (`C` не записан, M5 обнулён, M15 уменьшен). Это
   работа в `besm6_core_pipe.sv`/`besm6_cpu_top_pipe.sv`, а не в разрешённых
   для M4b2b файлах. После исправления повторить `b/hello` и получить PASS.
2. **Все 13 `.dub`** на `--pipe-core`, а не только `assem`/`hello`; отдельно
   `b/fibonacci`, `bemsh`, `dhrystone-*`, `forex`, `fortran`, `algol`,
   `pascal`, `ftn`.
3. **MMU/IRQ/debug/supervisor**: `mem_error_i`, page fault, write-protect,
   refresh-busy через реальный `besm6_mem_controller`; внешний IRQ вместо
   `irq_i=0`; `xc_return_k/h`, `xc_privileged_o`, `ea_o`/`effective_addr_o`
   сейчас tie-off на границе `besm6_cpu_top_pipe`.
4. **Store/queue/arbitration**: posted-write queue-full stall, drain ordering,
   согласованность store buffer с внешними записями wrapper-а и арбитраж
   fetch/data; отдельно проверить приоритет wrapper-а.
5. **CPI/производительность**: подтвердить CPI на длинных `.dub` и
   Dhrystone, сравнить с golden baseline 4.11–4.37; текущий `assem` даёт
   `2.916`, но одного job-а недостаточно.
6. **FPU**: fmax/formal и эквивалентность; в этом milestone FPU не
   затрагивался.
