# M4b2c: устранение stale-prefetch после extracode (`examples/b/hello.dub`)

Дата: 02.12.2026. Базовая точка: `cc1f4dd` (`Run assem.dub on pipeline core
and record WTC blocker`). Коммита нет. Изменены только pipeline-файлы и их
тесты/документация:

| Файл | Роль |
|---|---|
| `sv/rtl/besm6_core_pipe.sv` | redirect/flush fetch-потока на всё время extracode |
| `sv/tb/besm6_core_pipe_lockstep_tb.sv` | directed-программа 40 и модель service-write |
| `tests/test_besm6_core_pipe_lockstep.py` | программа 40 в directed lockstep |
| `docs/pipeline-m4b2c.md` | этот документ |

Golden `besm6_core.sv`, `besm6_cpu_top.sv`, `besm6_cpu_top_pipe.sv`,
golden-значения TB, `synth/**`, CI и остальные 13 `.dub` не менялись.

## 1. Итог

- Найдена и исправлена причина блока `b/hello`: **внешний сервис S70
  переписывает следующие слова кода во время extracode, а конвейер уже
  спекулятивно их выбрал**. Правка — в `besm6_core_pipe.sv`; граница
  `besm6_cpu_top_pipe.sv` не менялась.
- До правки directed-программа 40 падает с точным STI-подобным симптомом;
  после правки проходит.
- Все 28 pipeline-тестов зелёные, Verilator `exit 0`.
- `examples/b/hello.dub` на `--pipe-core`: **PASS**, `retired=5 735 543`,
  `cycles=17 348 234`, CPI `3.025` (golden 4.315), memory/output exact.
- `examples/assem.dub` на `--pipe-core`: **PASS**, CPI `2.916` (без
  регрессии).
- Golden-путь по умолчанию не затронут: правка только в pipeline core.

## 2. Корневая причина

### 2.1. Что делает S70 в `hello.dub`

C# memory-watch по адресам `0o7404,0o7405,0o7406` показывает, что сервис S70
на шаге `5143117` **записывает в память следующие слова кода**:

```text
step=5116502 addr=3845 (0o7405) value=0xB61A6E000000   ; старое слово
step=5116507 addr=3846 (0o7406) value=0xC32BE7CA1B40   ; старое слово
step=5143117 addr=3845 (0o7405) value=0x098E7EFA0000   ; WTC ; VTM 15,0
step=5143117 addr=3846 (0o7406) value=0x00817D01E038   ; XTA ; ASN
```

То есть S70 — это не «пустой» сервис: он загружает/переписывает код, который
исполняется сразу после него. Golden core неспекулятивен: он выбирает эти
слова только после завершения сервиса и поэтому видит `0x098E7E` (WTC).

### 2.2. Почему pipeline исполнял STI

Pipeline в момент входа S70 в EX уже успел выбрать слово `0o7405` из
**старого** образа памяти. Старое слово `0xB61A6E_000000` имеет левую
половину `0xB61A6E`, а это ровно `STI reg=11, addr=0xA6E`:

```text
0xB61A6E: bit19=0, opcode[17:12]=100001 = 0o41 = STI
EA = addr(0xA6E) + M11(0o7427=3879) = 6549; 6549 & 15 = 5
STI: M5 <- A_low15 (A=0), load addr = M15-1, M15 <- M15-1
```

Это в точности наблюдаемое в M4b2b состояние после ошибочного коммита:

```text
C#    after: K=0o7405/H=1 C=0o53401 M5=6320 M15=22273
RTL   after: K=0o7405/H=1 C=0o7404  M5=0    M15=22272
```

`C` не записан (WTC не исполнялся), `M5` обнулён старой `A`, `M15`
уменьшен на 1 — это следствие `STI`, а не WTC.

### 2.3. Асимметрия half-skip

В M4b2b IF сбрасывался/редиректился только для **левой** половины
extracode:

```systemverilog
assign ex_ext_skip_redirect = ex_ext_active && !id_ex_h_q;
```

Для левой половины это верно: она «съедает» весь word. Но S70 в `hello`
стоит в **правой** половине word `0o7404`. При `id_ex_h_q=1` условие ложно,
поэтому во время долгого сервиса (в трассе ~2057 тактов) IF продолжал
выбирать вперёд и наполнял fetch FIFO старыми словами `0o7405/0o7406`.
После завершения сервиса именно они попадали в ID/EX/MEM-WB.

Левая и правая половины на самом деле имеют один и тот же следующий адрес
`K+1/H=0`: левая половина пропускает правую, правая просто переходит к
следующему word. Поэтому redirect можно применять к **любому** extracode.

## 3. Исправление

В `sv/rtl/besm6_core_pipe.sv`:

```diff
-    assign ex_ext_skip_redirect = ex_ext_active && !id_ex_h_q;
+    assign ex_ext_redirect      = ex_ext_active;
```

`ex_ext_redirect` (бывший `ex_ext_skip_redirect`) входит в `int_redirect`,
поэтому на всё время удержания extracode в EX:

- IF редиректится на `id_ex_k_q + 1`, `H=0`;
- `hazard branch_i` очищает IF/ID;
- `fifo_flush` очищает fetch FIFO;
- выборка не возобновляется до завершения сервиса, то есть уже после
  service-write в память.

Extracode itself остаётся в EX (`ext_redirect_kill` не включает
`int_redirect`), а архитектурный `ext_skip_half` для `besm6_arch_regs`
по-прежнему формируется только для левой половины (`ex_wb_ext_skip_q`).
Для правой половины обычное последовательное `K/H`-продвижение уже даёт
`K+1/H=0`, поэтому дублирования skip нет.

Комментарии в `besm6_core_pipe.sv` обновлены: причина — не только «съедание»
правой половины, а неспекулятивность сервиса и возможная запись кода.

## 4. Directed repro (программа 40)

В `besm6_core_pipe_lockstep_tb.sv` добавлена программа 40. Она повторяет
точную форму из C#-трассы `hello`:

```text
WTC -> C=0o7404, ApplyC; UJ с ApplyC -> 0o7404
word 0o7404: [left] VTM 11,3879   [right] S70,EA=327
word 0o7405: [left] WTC,EA=3710   [right] VTM 15,0
word 0o7406: [left] XTA,EA=381    [right] ASN,EA=56
word 0o7407: [left] YTA,0         [right] VTM 12,3089
```

S70 в TB моделируется как обычный завершённый сервис (`svc_plain_s70`,
без terminal trap программ 15/16). Сервис удерживается 48 тактов; на
`wait>=8` он, как и реальный S70, переписывает слова `0o7405/0o7406` в
`gmem`/`dmem`:

```text
0o7405 <- 0x098E7EFA0000   (WTC ; VTM 15,0)
0o7406 <- 0x00817D01E038   (XTA ; ASN)
```

До записи в памяти лежит stale-образ `0o7405 = 0x00210005FA0000`
(`STI reg=0,addr=5 ; VTM 15,0`). Этого достаточно, чтобы до правки pipeline
выбрал и исполнил `STI` вместо `WTC`.

### 4.1. До правки

Прогон со старым `besm6_core_pipe.sv` (HEAD `cc1f4dd`):

```text
FIRST_DIVERGENCE retired=7 field=a golden=0x123456789ab candidate=0x0
PIPE_LOCKSTEP FAIL prog=40 retired=24
FATAL: ... PIPE_LOCKSTEP FAIL
```

`candidate A=0` — это `STI`, загрузивший `A` из памяти вместо сервисного
`A=0x0123456789AB`; далее расходятся `C`, `M5`, `M15` (как в `hello`).

### 4.2. После правки

```text
PIPE_LOCKSTEP PASS prog=40 retired=24 memory_writes=0
```

TB также требует положительного события: если service-write не произошёл,
программа 40 падает с `S70 service code write missing`.

## 5. Регрессии

Directed-программы 1–40 и обязательные pipeline-тесты:

```text
python -X utf8 -m unittest -v \
  tests.test_besm6_pipeline_units \
  tests.test_besm6_core_pipe_lockstep \
  tests.test_besm6_core_pipe_random \
  tests.test_besm6_core_pipe_isa_sweep \
  tests.test_besm6_cpu_top_pipe_lockstep \
  tests.test_besm6_machine_pipe \
  tests.test_pipeline_lockstep_compare
```

Результат:

```text
Ran 28 tests ... OK
RANDOM_DEBUG_LOCKSTEP PASS sequences=100 retires=64 seeds=0..99 e67_watch=0x029 irq=1
RANDOM_LOCKSTEP PASS sequences=100 retires=64 seeds=0..99 irq=1
RANDOM_READY_LOCKSTEP PASS sequences=100 retires=64 seeds=0..99 ready=mode6
ISA_SWEEP PASS opcodes=80/80 excluded=[] retires=16/7
```

Verilator:

```text
verilator_bin.exe --lint-only -Wall -Wno-fatal \
  -Wno-UNUSEDPARAM -Wno-UNUSEDSIGNAL -Wno-DECLFILENAME \
  --top-module besm6_core_pipe -Isv/rtl ...
```

`exit 0`, новых warning'ов из pipeline-файлов нет.

## 6. `examples/b/hello.dub` на `--pipe-core`

Команда:

```powershell
python -X utf8 tools/dub_regression.py `
  --out-root "$env:TEMP\opencode\b6-m4b2c-run" --run-id hello-pipe-2 `
  --pattern "examples/b/hello.dub" --pipe-core `
  --instr-limit 8000000 --maxc 30000000
```

Результат:

```text
examples/b/hello.dub  PASS  5735543  17348234  ok  0  ok
PASS: STOP; state, memory and output match C#
counts: PASS=1
```

Сравнение с C#:

| Проверка | Результат |
|---|---|
| STOP | да, `stopped=true`, инструкций C# 5 735 542 |
| state | `diffs=[]`, `mDiffs=[]`; K=`0o430`, H=0, A=1, Y=1, R=7, C=`0o53417`, ApplyC=0 |
| память | `0/32768` расхождений |
| вывод | `EXACT`, 2386/2386 символов, 54 строки, 0 различий |

CPI:

```text
pipeline: 17 348 234 / 5 735 543 = 3.025 CPI
golden:   24 747 285 / 5 735 543 = 4.315 CPI
```

То есть pipeline не только прошёл `hello` точно по state/memory/output, но и
на ~30% быстрее golden по тактам TB. До правки M4b2b этот же job трапал на
`retired=5 143 120 / cycles=15 591 589`.

### 6.1. `examples/assem.dub` (контроль регрессии)

```text
examples/assem.dub  PASS  880206  2566819  ok  0  ok
PASS: STOP; state, memory and output match C#
```

`CPI = 2 566 819 / 880 206 = 2.916`, memory `0/32768`, output `EXACT`.
До правки было `2 566 302` тактов; консервативная заморозка fetch на время
extracode добавила 517 тактов (+0.02%), архитектурный результат не изменился.

## 7. Ограничения и что дальше

- Правка консервативна: любой extracode теперь замораживает fetch на всё
  время сервиса, как это делает golden core. Это может немного увеличить
  CPI на программах с правополушинными extracode, но не меняет архитектуру.
- Прогонялись `b/hello` и `assem` (плюс directed/regression набор);
  остальные 11 `.dub`, Dhrystone/BEMSH и полный набор 13 не запускались.
- За время работы HEAD сдвинулся с `cc1f4dd` до `6f8ded0` из-за коммитов
  других агентов (`c577dcf` “Clean media width warnings”, `26bae12`,
  `3cfca76`, `4df9292`, `6f8ded0`). Единственное RTL-изменение в этом
  диапазоне — `sv/rtl/besm6_media.sv` (ширинные cast'ы); pipeline/golden
  core, decoder и TB не менялись. `hello`/`assem` запускались на текущем
  дереве `6f8ded0` + незакоммиченные правки M4b2c. Чужие файлы не
  редактировались.
- MMU/IRQ/debug/supervisor/store-queue ограничения M4b2b остаются в силе;
  здесь они не затрагивались.
