# Pipeline: план, история, FPU

Консолидированная замена 14 документов по четырёхстадийному конвейеру
`besm6_core_pipe` и FPU. Дата сведения: 02.12.2026; UTF-8.

## Как читать

- Это **инженерная история и текущий статус**, а не signoff. Все `cells/FF` —
  generic pre-ABC Yosys; **STA не выполнялась**, МГц и area не заявляются.
- Все CPI ниже — измеренные такты TB/симулятора на конкретных `.dub`, если не
  сказано «модель». Модельные оценки плана (1.45–2.63 CPI) не являются gate.
- 13/13 pipeline — это объединение трёх прогонов, а не один `summary.json`;
  десять примеров сняты до retimed FPU, три Dhrystone — после. Это смешанный
  снимок, а не «retimed на всех 13».

## 1. Архитектура

Принят фиксированный конвейер **IF / ID / EX / MEM-WB**. Пятистадийный
`IF/ID/EX/MEM/WB` — только будущий эксперимент: больше forwarding, branch
penalty 2, load-use 2, а память и так узкое место. Разделять MEM и WB имеет
смысл после STA, если критическим станет memory-mux/register-file путь.

| Стадия | Прошлые фазы | Работа |
|---|---|---|
| **IF** | RPK/fetch | Спекулятивный fetch по `if_pc_k/h`, выбор половины по `H`, fetch-watchpoint, FIFO, redirect PC. Выходы: `if_id_valid/w/k/h/word_addr/word_valid/fetch_fault` |
| **ID** | PVR + адресная часть SPOP | Декод `W`; чтение A/Y/R/C/M; `c_applied_addr = ea_field + (apply_c ? C : 0)`; address unit; предусловие ветви; hazard/forwarding. Выходы: `id_ex_*` (управления, операнды, `ea`, `selected_m`, `m_reg_val`, `m_target_val`, K/H) |
| **EX** | SPOP-чтение + ранний IZOP | Load/operand-read по `ea`; store держит адрес/данные; ALU/FPU для регистровых источников; branch resolve; старт stack; extracode intent без commit. Выходы: `ex_mem_*` |
| **MEM-WB** | IZOP-завершение + RETIRE | Захват ответа памяти; второй цикл memory-операнда/stack; финальный ALU/FPU; extracode wait/done; приоритет debug/fault/IRQ; **единственная** запись архитектуры и `retired_o++`; redirect fetch |

### 1.1. Ключевые решения

- **Единственный commit — MEM-WB.** IF/ID/EX не пишут A/Y/R/C/M/K/H/ApplyC и не
  меняют память; одна инструкция за такт, строго по порядку, без частичного
  commit. `retired_o` инкрементируется только здесь, `clear_i` сбрасывает его.
- **Load выдаётся в EX, данные захватываются на границе EX/MEM-WB**, ALU/FPU и
  commit — в MEM-WB. Memory-операнд стоит два цикла MEM-WB
  (`load_use_penalty = 1`), регистровый — один. Store не спекулятивен: на
  MEM-WB попадает в 8-записную очередь контроллера, store-data — `A` именно
  коммитящейся инструкции; полная очередь удерживает commit.
- **Ветвь разрешается в EX, коммитится в MEM-WB**, цель всегда `H=0`; младшие
  IF/ID и FIFO сбрасываются. `BS_MEMORY` декодер не порождает; если появится —
  resolution только в MEM-WB, penalty 2. `besm6_arch_regs` остаётся единственным
  владельцем состояния: на MEM-WB идут `retire_i = fetch_capture_i = 1` и поля
  коммитящейся инструкции. Спекулятивный `if_pc` — отдельный регистр, не
  архитектурный K/H.
- **Один SRAM-порт:** 32K × 48, 15-битный word address, 8-записная posted-write
  queue, store-to-load forwarding, page/protection/refresh hooks. В ядре —
  fetch-FIFO глубины 4 (entry 65 бит: `{word[47:0], word_addr[14:0], h,
  fetch_fault}`), 4/8 поддерживаются. Приоритет после начатого SRAM-цикла, без
  preemption: data-read → store enqueue на commit → fetch при FIFO ≤ low-water →
  fetch при неполном FIFO → drain (anti-starvation); на redirect/FIFO flush
  очередь очищается, refill с цели.
- **Store-to-fetch coherence** консервативна: любой закоммиченный ненулевой
  store сбрасывает и перечитывает younger-поток (IF/ID, ID/EX, FIFO); если
  younger нет, FIFO очищается и fetch идёт с её головы. Дороже инвалидации
  только совпавших записей, но точно. Store по адресу 0 отбрасывается.
- **Zero-operand:** EA == 0 не выдаёт data-транзакцию; load = 0, store
  отбрасывается, инструкция коммитится. Golden `memory_if` иногда ждёт
  `ext_mem_ready_i`; pipeline этот цикл не делает (эквивалентно C#
  `ProcessorMemoryAccess`).
- **C/ApplyC — commit-time.** `UTC/WTC` пишут C только при ненулевом новом
  значении; при нуле C не меняется, ApplyC потребляется. На каждом retire
  `apply_c_o <= write_c_i`; из EX C не форвардится (запись C в EX даёт stall);
  E67 `dbg_hold_apply_c` сохраняет ApplyC через retire.
- **Stack-формы** `STX/XTS/ITS/STI` — micro-последовательность в MEM-WB с одним
  gap-тактом (`mem_step_gap_q`), вторым M-портом для `STI`, `M15±1`,
  stack-predec и `sti_target15`; younger ID заморожен, значения пересчитываются
  из архитектурного состояния.
- **Hazard/forwarding:** RAW — приоритет EX над WB; неготовый EX-производитель
  (load/FPU/extracode) даёт stall, а не старое значение из WB. WAW не создаёт
  отдельного stall при in-order issue/commit, но выбирается самый младший
  производитель. M сравнивается по обоим портам (`STI`), M0 не пишется и не
  форвардится. K/H не форвардятся, кроме `MS_PC` (VJM/VLM).

### 1.2. Приоритет и flush

Приоритет MEM-WB: `clear > debug abort > halt/trap/fault/extracode/debug
transfer > IJ return > IRQ > normal branch`. Точные правила:

| Событие | Retire | Что сбрасывается / куда redirect |
|---|---|---|
| Branch taken (EX) | да, на MEM-WB | IF/ID, младший EX; цель, H=0 |
| `ext_skip_half` | да | правая половина слова; K+1, H=0 |
| Extracode vector | да | IF/ID/EX/младший WB; `0x140+opcode` (`0x170/0x171` для E20/E21), H=0 |
| IRQ entry | да | младшие + FIFO; `irq_vector_i`, H=0, ApplyC=0, M27/M23 |
| Debug abort | **нет** | инструкция и младшие; `cont`, H=0, C=0, ApplyC=0 |
| Fault/trap | нет | инструкция и младшие; `pipe_fault_o` latched |
| STOP/halt | да | младшие + FIFO, затем halt |
| `clear_i` | нет | всё, K=0/H=0, `retired_o=0` |
| `completion_held_i` | отложен | commit удерживается, без flush |

### 1.3. Про fmax

Сам конвейер **не гарантирует** рост fmax: он режет путь только там, где стоит
регистр. Комбинационный `besm6_fpu_pkg` остался внутри одного MEM-WB такта;
forwarding-мультиплексоры A/Y/M могут даже удлинить путь. Рост возможен только
после отдельного retiming/pipelining FPU и STA. Формулировка «fmax не ниже
текущего» допустима только по результатам STA.

## 2. Модель CPI плана

Модель `tools/pipeline_cpi_model.py` (27 тестов) — прозрачная, но **не
cycle-accurate**: не моделирует stack-формы, RMW, реальную задержку SRAM и не
заменяет STA.

```text
fetch_words = 1 / (1 + fetch_reuse)
data_words  = load + store
port_floor  = 1 порт: max(1, data_words + fetch_words)
              2 порта: max(1, data_words, fetch_words)
collision   = 1 порт: data_words * fetch_words / (fifo_depth + 1); иначе 0
CPI         = port_floor + collision
              + load * load_use_penalty
              + branch * branch_penalty
              + extracode * max(0, extracode_latency - 1)
```

При FIFO 4 и branch penalty 1 модель давала 1.450 CPI на Dhrystone-like,
1.605 на memory-heavy, 1.565 на register-heavy, 2.630 на BEMSH-like. Реальные
измерения на `.dub` — 2.5–3.17 CPI (раздел 4). Разница — stack-формы, RMW,
удержания FPU/extracode, store-to-fetch flush и реальная память; модель была
оптимистичной и для gate не использовалась.

Практические выводы модели: FIFO 8 против 2 даёт 0.017–0.061 CPI (1.1–3.7%);
FIFO 4 — почти всё преимущество при меньшей площади. Dual-port даёт
0.015–0.142 CPI (1–8.6%), то есть меньше, чем разница между плохой и хорошей
реализацией hazard/forwarding. Поэтому dual-port не главный рычаг.

## 3. Milestone-история M1..M4b2c

Каждая строка: базовая точка → коммит результата. В задачах M2–M4b2c коммит
создавался отдельно; в отчётах он указан как «коммита нет» на момент работы.
`cells/FF` — generic Yosys `synth -noabc -noshare`, не area/fmax.

| Этап | База → коммит | Содержание | Ключевой результат |
|---|---|---|---|
| **M1** | `2269567` → `d9bc61e` | FIFO, IF, hazard helper, skeleton `besm6_core_pipe`; без commit/decode | 73 PASS, 7 tests; 1964 cells / 405 FF |
| **M2** | `d9bc61e` → `3e23964` | ID/EX/MEM-WB datapath, decoder/ALU/address unit, forward A/Y/R/M, load-use, branch, единственный commit | directed prog 1–3 ×160 PASS; 11 tests; 8102 / 1277 |
| **M3a** | `3e23964` → `6b85562` | 27 обычных опкодов, stack-формы, C/ApplyC, store-to-fetch; удалён `LEGACY_M1_SKELETON` | prog 1–7,9 PASS; random 100×64; 15 tests; 11736 / 1369 |
| **M3b1** | `6b85562` → `d01ba3f` | 20 FPU-опкодов, extracode E50–E77, M14, `ext_skip_half`, vector/halt/trap | prog 10–17 PASS; 15 tests; 190365 / 1625 |
| **M3b2a** | `d01ba3f` → `a60bf2c` | STOP/clear/`completion_held`, precise fetch/data fault, supervisor entry/return, native vector, E75 intercept | 79/80 sweep (исключён E67); prog 18–28 + fault 27/28; 17 tests; 187648 / 1655 |
| **M3b2b** | `a60bf2c` → `74d50cb` | IRQ entry/return, E67 debug watch, финальный commit priority | 80/80 sweep; prog 29–36; IRQ/E67 random 2×100×64; 18 tests; 188484 / 1789 |
| **M4a** | `74d50cb` → `41c6603` | `besm6_pipe_mem_if`: 8-slot store buffer, tag-checked forwarding, valid/ready, accepted-transaction flags | prog 37–39; ready modes 0–7; random jitter 100×64; 190925 / 2351 |
| **M4b1** | `41c6603` → `cae743d` | `besm6_cpu_top_pipe`: порты golden `besm6_cpu_top`, реальные `besm6_mem_controller` + `besm6_ram` | lockstep 17 retired/17 commits, 32768 слов; 190696 / 2351 |
| **M4b2a** | `cae743d` → `97f8a70` | `-DBESM6_PIPE_CORE` в `besm6_machine`; filelist; golden default сохранён | smoke/hello exact, memory `diff=0`; cycles 13/44/45; 4 tests |
| **M4b2b** | `97f8a70` → `cc1f4dd` | реальные `.dub` на pipeline-машине; runner flags `--pipe-core`, `--define` | `assem` PASS 2.916 CPI; `b/hello` BLOCKED на `retired=5 143 118` (WTC после S70) |
| **M4b2c** | `cc1f4dd` → `765cebe` | redirect/flush fetch на **всё** время extracode, а не только для левой половины | `b/hello` PASS 3.025 CPI; `assem` 2.916; 28 tests |

### 3.1. Что именно закрывали milestones

- **M1:** FIFO/IF/hazard отдельными модулями, skeleton без архитектурного
  commit; negative control comparator'а ловил подмену A/M5/K.
- **M2:** реальный integer/control subset; всё вне subset — терминальный
  unsupported/trap, не NOP. MEM-WB уже был единственной точкой commit.
- **M3a:** 27 обычных опкодов, stack-формы, store-to-fetch. Directed 6 и 9
  падают при отключённой coherence — это negative control, а не случайный PASS.
- **M3b1:** FPU комбинационно в MEM-WB по `fpu_exec`; extracode получает
  реальную границу req/done, M14 = EA, vector/skip, терминальные halt/trap.
  Внешний сервис в TB — детерминированная заглушка.
- **M3b2a/b:** STOP — обычная коммитящаяся инструкция; precise fault не пишет
  архитектуру и не инкрементирует `retired_o`; supervisor `IJ reg=2/3`; E75
  intercept приоритетнее branch. IRQ принимается только на RETIRE, с
  pre-advance K/H, чтобы неизменённый `besm6_arch_regs` сохранил golden M27/M23.
  E67 владеет one-shot fetch/mem watch, abort без retire, `cont`; sweep 80/80
  включает opcode 55.
- **M4a/b1:** store buffer — теневая копия committed stores, совпадение по
  полному 15-битному адресу (`tag_q[addr[2:0]] == addr`), чтобы
  `0x0300`/`0x0308` не алиасились; zero-address не занимает порт. Обёртка
  `besm6_cpu_top_pipe` сохраняет 84 порта/1039 бит, golden и pipeline идут
  через **свои** реальные контроллеры и RAM; совпали K/H/A/Y/R/C/ApplyC/
  M1..M15, `retired_o`, halt/trap/unsupported и все 32768 слов.
- **M4b2a/b/c:** compile-time switch, golden default не тронут; старый
  `besm6_machine_tb` имел три hierarchical reference в `u_core`, в
  pipeline-ветке они заменены через `ifdef` без runtime-патчинга. Реальный
  блокер `hello`: после S70 pipeline исполнил `STI` из старого слова
  `0xB61A6E` на `retired=5 143 118`, не записал C, обнулил M5, уменьшил M15;
  S70 переписывает следующие слова кода, а fetch уже выбрал их спекулятивно.
  Фикс — redirect/flush fetch на всё время extracode
  (`ex_ext_redirect = ex_ext_active`), а не только для левой половины; prog 40
  воспроизводит форму `hello`, до фикса `FIRST_DIVERGENCE ... A=0`, после — PASS.

## 4. 13/13 pipeline: доказательство и CPI

Финальный pipeline-прогон: **13/13 PASS exact** — STOP, state, память
(0/32768 расхождений) и декодированный вывод совпали с C#.

Доказательство — объединение трёх корней, не один `summary.json`:

| Корень | PASS | Примеры |
|---|---:|---|
| `%TEMP%\opencode\b6-all13-pipe-20261202\run-20261202-110758-11400` | 6 | algol, assem, b/fibonacci, b/hello, bemsh, dhrystone-baseline-ftn |
| `%TEMP%\opencode\b6-small-pipe-20261202b\run-20261202-123334-80592` | 5 | bemsh, forex, fortran, ftn, pascal; `bemsh` дублирует main |
| `%TEMP%\opencode\b6-dhry-remaining-20261202\run-20261202-152153-25252` | 3 | dhrystone-baseline, dhrystone-num1-ftn, dhrystone-num10-ftn |

Итого `6 + (5 − 1 duplicate) + 3 = 13`. Десять примеров (6 main + 4 уникальных
small) сняты **до** retimed FPU; три Dhrystone — **после** (дерево `c8d90fc`).
Поэтому агрегат ниже — производное число по 13 строкам, а не чистый
retimed-результат.

| Пример | retired | cycles | CPI | FPU |
|---|---:|---:|---:|---|
| algol | 787 666 | 2 407 585 | 3.057 | до retimed |
| assem | 880 206 | 2 566 819 | 2.916 | до retimed |
| b/fibonacci | 7 887 113 | 22 842 539 | 2.896 | до retimed |
| b/hello | 5 735 543 | 17 348 234 | 3.025 | до retimed |
| bemsh | 1 043 000 | 3 308 079 | 3.172 | до retimed |
| dhrystone-baseline-ftn | 6 998 824 | 17 526 573 | 2.504 | до retimed |
| dhrystone-baseline | 5 623 553 | 15 699 599 | 2.792 | retimed |
| dhrystone-num1-ftn | 7 001 021 | 18 378 756 | 2.625 | retimed |
| dhrystone-num10-ftn | 7 018 051 | 18 422 964 | 2.625 | retimed |
| forex | 1 326 148 | 3 911 154 | 2.949 | до retimed |
| fortran | 1 365 277 | 4 073 469 | 2.984 | до retimed |
| ftn | 1 309 483 | 3 785 981 | 2.891 | до retimed |
| pascal | 1 600 097 | 4 593 925 | 2.871 | до retimed |
| **Итого** | **48 575 982** | **134 865 677** | **2.776** | смешанный |

Диапазон по девяти не-Dhrystone — **2.871–3.172**; по Dhrystone — **2.504–2.792**.
Для сравнения, golden baseline на тех же программах — 4.11–4.37 CPI.

### 4.1. `assem`: до и после retimed FPU

| Вариант | cycles | retired | CPI | Примечание |
|---|---:|---:|---:|---|
| M4b2b, до фикса M4b2c | 2 566 302 | 880 206 | 2.916 | самый первый PASS |
| M4b2c, после фикса extracode | 2 566 819 | 880 206 | 2.916 | +517 тактов, архитектура та же |
| retimed FPU (`c8d90fc`) | 2 631 970 | 880 206 | 2.990 | +2.5% к 2.916 |

`hello` после retimed FPU не перемерялся: длинный Icarus-прогон отменён, а
machine-level Verilator harness не был готов. `hello` 3.025 — это результат
M4b2c на комбинационном FPU.

## 5. FPU: план, retimed-реализация, результаты

### 5.1. Почему FPU — главный риск fmax

`besm6_fpu_pkg` — большой комбинационный автомат. Самый вероятный лимитер —
`nr_div` (40-итерационный non-restoring цикл с ранним `stop`, на порядок длиннее
`fpu_add`), затем 48-итерационные `fpu_pack`/`fpu_unpack`/`fpu_count_ones`/
`fpu_highest_bit` (`ANX` использует последние два), затем `me_multiply` и
`fpu_add`+`fpu_norm` (общий хвост ADD/SUB/MUL/DIV/EXP/CHSIGN). Общий `case` на
20 операций и SAT-мультиплексор мешают бесплатно делить ресурсы.

Трансцендентных sin/cos/log/sqrt нет: `ANX` — нормализация/старший бит,
`YTA` — экспонента, `RTE` — упаковка; резать нужно целочисленные циклы и
нормализацию. Формат: 7-битная экспонента `[47:41]` + 41-битная знаковая
мантисса `[40:0]`; результат `fpu_exec`: `[96]=overflow`, `[95:48]=Y`,
`[47:0]=A` (A уже SAT). Вызов был `assign wb_fpu_res = fpu_exec(...)` прямо в
MEM-WB: путь FF(`arch_a/y/r`) → comb → FF(`arch_regs`). FPU load-like: младший
потребитель A/Y/R/M получает такт stall, форвард только из MEM-WB.

### 5.2. Варианты плана

Модель рассматривала A (`comb`, ничего не менять), B (`mc`, multi-cycle
in-place), C (`retimed`, div/pack за stall), D (`pipe2`, 2-стадийный fast path +
отдельные div/pack) и E (`pipe3`, 3 стадии + radix-4). Модельные CPI
Dhrystone/BEMSH/FPU-heavy: A 1.451/2.693/1.358; B 1.482/3.000/4.520; C
1.466/2.840/2.765; D 1.464/2.820/2.600; E 1.462/2.800/2.435. Оценки fmax при
успешном STA: B +1.2–1.8×, C +1.15–1.40×, D +1.35–1.75×, E +1.45–1.95×.

Рекомендация: **D (`pipe2`) внедрять в два шага через C (`retimed`)**. B —
fallback: дёшев по площади, но FPU-heavy CPI 4.52 и слабый fmax, если после
удаления div/pack критическим станет add/norm. C — минимальный риск: убирает
самый вероятный длинный путь и позволяет по STA решить, нужен ли D. E — только
если D не хватило. Фазы: 0 — STA baseline (FPU в top-3 и ≥25% задержки — go);
1 — retimed; 2 — pipe2; 3 — pipe3 по результату фазы 2. Оценка C+D без formal —
15–25 pd.

### 5.3. Retimed-реализация (`c8d90fc`)

`besm6_fpu_unit` — pipeline-only, за `-DBESM6_PIPE_CORE`; golden `besm6_core` и
`besm6_fpu_pkg` не менялись. Порты: `clk/rst/clear_i`, `issue_valid_i`,
`issue_ready_o`, `op_i[4:0]`, `acc_i/val_i/prev_y_i[47:0]`, `r_i[5:0]`,
`imm_i[14:0]`, `ack_i`, `result_valid_o`, `busy_o`, `result_o[96:0]`.
`issue_ready_o = !busy && !result_valid`; `result_valid_o` — held level до
`ack_i`/`clear_i`, `result_o` стабилен; `busy_o` высок только на медленной
операции; `clear_i` отменяет её без частичного результата. Fast path — локальный
`fpu_fast_exec`, зеркало не-медленных ветвей `fpu_exec`; комбинационный
`fpu_exec` намеренно не инстанциируется, чтобы синтез не оставил unrolled
divider/битовые циклы в fast path.

Медленный путь — FSM, одна итерация на такт: DIV — 40-итерационный
non-restoring `nr_div` с тем же early `stop` и 2^39 shortcut, затем
`fpu_norm`/zero-divisor/SAT; PACK/UNPACK — 48 условных сдвигов; COUNT — 48
инкрементов; ANX — 48-битный high-to-low priority scan. Все архитектурные
правила — из `besm6_fpu_pkg` (`fpu_norm`, `fpu_shift`, `fpu_cyclic_add`,
`R_LOG`, rounding/normalization disable, overflow/SAT, zero-result `prev_y`).

Интеграция: в MEM-WB инструкция самая старшая, `a_o`/`arch_y`/`wb_operand`
совпадают с тем, что golden передал бы в `fpu_exec` на RETIRE.
`fpu_pending = wb_fpu_instr && !result_valid && !abort` входит в `wb_hold` и
`pipe_hold`; MEM-WB/ID/EX/IF-ID заморожены. `retire` — единственный `ack`, одна
инструкция коммитится ровно один раз. `fpu_abort = clear_i || flush_all_i ||
dbg_abort_commit || wb_fault_hit` отменяет unit. IRQ pre-advance требует
`!fpu_pending`; debug abort сохраняет приоритет; overflow/div-zero intercept
считаются только по retiring-инструкции и требуют `fpu_result_valid`;
`wb_fpu_ready` заставляет младшего потребителя stall'иться в ID вместо форварда
stale WB.

Latency (из RTL FSM, issue edge → `result_valid` → commit):

| Класс | Операции | Result-valid | Commit | Примечание |
|---|---|---:|---:|---|
| `fp_add` | ADD/SUB/REVSUB/AMX | 0 | 1 | fast path; 2 цикла MEM-WB против 1 baseline |
| `fp_mul` | MUL | 0 | 1 | fast path |
| `fp_exp` | EXP_*, YTA | 0 | 1 | fast path |
| `fp_misc` | CHSIGN/SHIFT_*/CYCLIC/RTE | 0 | 1 | fast path |
| `fp_div` | DIV | 41 | 42 | 40 итераций + finalize + register; 2^39 — 1 цикл |
| `fp_pack` | PACK/UNPACK/COUNT/ANX | 49 | 50 | 48 итераций + finalize + register |

Fast path — одна комбинационная оценка + result register; это стоит один
дополнительный MEM-WB hold на каждую FPU-инструкцию, но делает
completion/fault hold после issue безопасным без второго result buffer.

### 5.4. Верификация retimed FPU

**30 tests OK**. Ключевые строки: `RETIMED_FPU_LOCKSTEP PASS programs=41..49`,
`FPU_UNIT_TB PASS ops=21 checks=3844`, random IRQ/E67/ready 3×100×64,
`ISA_SWEEP PASS opcodes=80/80`. Positive control `u_dut.u_fpu.busy_o` падает,
если multi-cycle путь не задействован.

Directed 41–49: back-to-back DIV→PACK→UNPACK→COUNT→ANX→DIV; каждый slow
результат потреблён следующей FPU; DIV busy с ATX/XTA/STX/XTS/ITS/STI; IRQ на
первой slow DIV; E67 watch + slow DIV; periodic `fault_i`/`completion_held_i`;
`clear_i` во время DIV; 2^39, div-zero, overflow, маски 0/all-ones, COUNT
all-ones, ANX zero/nonzero. Unit TB: 21 opcode (0..19 + default), **3844
checks**, exact equality с `fpu_exec`; zero/all-ones/SAT/max exponent/negative
mantissa; 2^39; zero/tiny divisor; result-held-until-ack; clear busy DIV без
частичного результата и recovery.

Verilator: 8 образов (2 старых + 6 FPU-heavy) совпали с Icarus line-for-line на
500 retires (`ALL COMPARISONS PASS`), FPU-образы — и на 2000. C++ harness не
менялся для busy/done; clear/IRQ/debug/fault покрыты Icarus lockstep. Скорость
(2000 retires): `prog_fpu_div` 15.9×, `prog_fpu_back2back` 15.8×,
`prog_fpu_busy` 28.4×, integer `prog_mem` 61.3×.

### 5.5. CPI и площадь retimed FPU

| Метрика | Значение |
|---|---|
| `assem` CPI | **2.990** (2 631 970 / 880 206), было 2.916; +0.074 |
| `hello` CPI | не перемерялся после retimed; 3.025 — до retimed |
| Yosys cells / FF | **106 915 / 2 986** (`$_DFFE_PP0P_` 2 676, `PP1P_` 17, `$_DFF_PP0_` 292, `PP1_` 1) |
| Baseline M4a | 190 925 / 2 351 |
| Delta | **−84 010 cells / +635 FF** |

Падение cells ожидаемо: 40-итерационный divider и 48-итерационные
pack/unpack/count/anx больше не unrolled combinational logic. +635 FF — FSM и
result state, выше оценки плана +150, но ограничено. Это generic pre-ABC, не
area/fmax.

FPU-насыщенные stress-образы (не представительные mixture): cycles/retire —
div 23.4, pack 30.7, count 29.9, back2back 39.3, dependent 24.5, busy 10.0.

### 5.6. Что осталось по FPU

- **pipe2:** разрезать fast path на два регистровых каскада
  (unpack/align → compute/normalize) + result-valid/scoreboard; затем STA
  (ABC + target/SDC, top paths, slack, frequency). Сейчас fmax не заявлен.
- **DIV latency:** завершать FSM по early `stop` и/или radix-4; сейчас всегда
  40 итераций. Опционально коммитить fast ops в issue-цикле и убрать лишний
  MEM-WB hold.
- **Калибровка/Verilator:** заменить структурные L/II в
  `tools/fpu_latency_model.py` на измеренные (fast 2, DIV 42,
  PACK/UNPACK/COUNT/ANX 50); расширить `verilator/sim_main.cpp`/plusargs для
  clear/IRQ/debug/fault во время FPU; machine-level Verilator не готов,
  `hello` после retimed не прогонялся, завершён только `assem`.

## 6. Воспроизведение

Инструменты: Icarus 14 / Verilator / Yosys+slang из OSS CAD Suite,
`%TEMP%\opencode\oss-cad\oss-cad-suite` (PowerShell:

```powershell
$suite = "$env:TEMP\opencode\oss-cad\oss-cad-suite"
$env:PATH = "$suite\bin;$suite\lib;$env:PATH"
```

Основной pipeline-набор:

```powershell
python -X utf8 -m unittest -v `
  tests.test_besm6_pipeline_units `
  tests.test_besm6_core_pipe_lockstep `
  tests.test_besm6_core_pipe_random `
  tests.test_besm6_core_pipe_isa_sweep `
  tests.test_besm6_cpu_top_pipe_lockstep `
  tests.test_besm6_machine_pipe `
  tests.test_pipeline_lockstep_compare `
  tests.test_besm6_fpu_unit
```

Ожидаемо: 30 tests OK, `ISA_SWEEP 80/80`, три random PASS, `FPU_UNIT_TB PASS
ops=21 checks=3844`.

`13/13` через pipeline-машину:

```powershell
python -X utf8 tools/dub_regression.py `
  --out-root "$env:TEMP\opencode\b6-all13-pipe" --pipe-core `
  --instr-limit 8000000 --maxc 40000000
```

`PASS` требует STOP и точного совпадения state, всех 32768 слов и вывода.
Один `retired`/`cycles` PASS не считается.

Основные RTL-файлы: `besm6_core_pipe.sv`, `besm6_fetch_fifo.sv`,
`besm6_pipe_if.sv`, `besm6_pipe_hazard.sv`, `besm6_pipe_mem_if.sv`,
`besm6_cpu_top_pipe.sv`, `besm6_fpu_unit.sv`; golden `besm6_core.sv`,
`besm6_control.sv`, `besm6_arch_regs.sv`, decoder/ALU/FPU и
`besm6_memory_if.sv` не редактировались. Полные Icarus-команды и списки файлов
сохранены в истории git (`docs/pipeline-m*.md`, `docs/fpu-retimed.md`).

## 7. Ограничения и честность

- **Смешанный снимок 13/13.** 10 примеров — до retimed FPU, 3 Dhrystone — после
  (`c8d90fc`). Агрегат 2.776 — производное по 13 строкам, не чистый
  retimed-результат. Нельзя заявлять «retimed FPU на всех 13».
- **Hybrid Verilator не cycle-accurate.** Вариант D (pipeline + O2 через DPI)
  дал exact state/память/output на `assem` и всех 13 hosted `.dub`, 24.4 с
  против 220.3 с у Icarus (~9.0×), суммарно 1284.5 с против 11771.7 с (~9.1×).
  Но DPI-шим не воспроизводит такты и латентность сервисов; это pre-screen, а
  не full-RTL media signoff. Full-RTL hierarchical Verilator на O0 идёт 333 с
  против 243 с у Icarus — путь эквивалентности, не ускорения.
- **Никакого STA/fmax.** Все cells/FF — generic pre-ABC; «+1.2–1.8×» и
  «+1.35–1.75×» — сценарии при условии, что STA подтвердит FPU лимитером.
  МГц не заявляются.
- **Модель CPI не cycle-accurate.** Не учитывает stack-формы, RMW, реальную
  SRAM, fill/drain, forwarding-мультиплексоры. Её 1.45–2.63 CPI не совпали с
  измеренными 2.5–3.17.
- **Store-to-fetch консервативен:** полный flush/refetch younger-потока на
  каждом store, а не инвалидация только совпавших FIFO-записей. Точно, но
  дороже по тактам.
- **Известные непокрытые углы:** E67, поставленный на watch при уже armed
  старшем watch; memory watch на extracode operand read (логика есть, directed
  только ordinary load); вторая транзакция two-step stack watch; supervisor
  `VTM/UTM reg=0` reserved trap (pipeline использует `privileged_i=0`);
  `irq_return_apply_c` не сохраняется (golden тоже не потребляет); queue-full/
  drain latency и DMA/external invalidation store buffer'а не моделировались в
  lockstep TB (в 13/13 используется реальный контроллер, но без DMA).
- **`hello` после retimed FPU не проверен.** 3.025 — комбинационный FPU;
  retimed проверен на `assem` (2.990) и FPU stress-образах.
- **`cells/FF` в истории milestones** — разные конфигурации (skeleton/full
  FPU/store buffer/retimed), сравнивать их как area нельзя.

## 8. История и заменённые файлы

Этот документ заменяет следующие 14 файлов; они остаются в истории git, но
дальнейшее сопровождение — здесь.

| Файл | Что было |
|---|---|
| `docs/pipeline-plan.md` | исходный план 4 стадий: архитектура, регистры, hazard matrix, FIFO/порт, модель CPI, M0–M5, риски |
| `docs/pipeline-m1.md` | M1: FIFO/IF/hazard/skeleton, 73 PASS, 1964 cells / 405 FF |
| `docs/pipeline-m2.md` | M2: integer/control datapath, lockstep prog 1–3, 8102 / 1277 |
| `docs/pipeline-m3a.md` | M3a: 27 обычных опкодов, stack, C/ApplyC, store-to-fetch, 11736 / 1369 |
| `docs/pipeline-m3b1.md` | M3b1: 20 FPU + extracode E50–E77, prog 10–17, 190365 / 1625 |
| `docs/pipeline-m3b2a.md` | M3b2a: STOP/clear/fault/supervisor/E75, sweep 79/80, 187648 / 1655 |
| `docs/pipeline-m3b2b.md` | M3b2b: IRQ/E67, sweep 80/80, prog 29–36, 188484 / 1789 |
| `docs/pipeline-m4a.md` | M4a: store buffer, valid/ready, zero-rule, prog 37–39, 190925 / 2351 |
| `docs/pipeline-m4b1.md` | M4b1: `besm6_cpu_top_pipe`, реальный контроллер+RAM, 17 retired/32768 слов |
| `docs/pipeline-m4b2a.md` | M4b2a: `-DBESM6_PIPE_CORE`, smoke/hello exact, golden default |
| `docs/pipeline-m4b2b.md` | M4b2b: `assem` PASS 2.916, `hello` BLOCKED, точный WTC/S70 blocker |
| `docs/pipeline-m4b2c.md` | M4b2c: redirect fetch на весь extracode, `hello` PASS 3.025, 28 tests |
| `docs/fpu-pipeline-plan.md` | FPU-план: анализ путей, варианты A–E, `pipe2` через `retimed`, модель, фазы |
| `docs/fpu-retimed.md` | retimed FPU: unit/FSM, latency, 30 tests, 106915 / 2986, `assem` 2.990 |
