# Микроархитектура БЭСМ-6

Дополнение к [`isa.md`](isa.md) и [`soc.md`](soc.md). Здесь — **как устроен
CPU/SoC внутри**: стадии, тракты, hazard/forwarding, FPU, память/шина/MMU,
supervisor/IRQ/debug и измеренные CPI/area. Схема процессора —
[`architecture.md`](architecture.md) §5.3. План, история и доказательства
конвейера — §12–§14 этого документа.

> **Границы.** Это функциональная RTL-микроархитектура, не timing sign-off.
> `verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.
> Generic cells/FF и CMOS-proxy — не LUT, не µm² и не fmax.

## 1. Общая картина

```text
                 +-------------------------------------------+
                 |                SoC top                    |
                 |                                           |
  K/H ---> MMU fetch ---> bus ---> mem_controller ---> SRAM |
  addr ---> MMU data  --->     \        (posted writes,     |
                 |             \        store-to-load fwd)  |
                 |              +--> service_arbiter        |
                 |                     |  boot_copy          |
                 |                     |  xc_wrapper         |
                 |                     +--> periph_bridge    |
                 |                                           |
                 |  CPU core                                 |
                 |  golden: RPK/PVR/SPOP/IZOP/RETIRE          |
                 |  pipeline: IF/ID/EX/MEM-WB                 |
                 |                                           |
                 |  supervisor / irq_ctrl / debug             |
                 |  boot_rom / boot_copy                      |
                 +-------------------------------------------+
```

Два CPU-ядра:

| Ядро | Файл | Назначение |
|---|---|---|
| **Golden** | `besm6_core.sv` | эталон, 4-фазный FSM, комбинационный FPU |
| **Pipeline** | `besm6_core_pipe.sv` | 4-стадийный in-order, retimed FPU |

Оба используют один `besm6_arch_regs` / decoder / ALU / address unit. В SoC
top по умолчанию стоит golden; машинный TB выбирает pipeline через
`-DBESM6_PIPE_CORE`.

## 2. Golden core: 4 фазы

```text
RPK -> PVR -> SPOP -> IZOP -> RETIRE
```

| Фаза | Что делает |
|---|---|
| **RPK** | fetch полуслова, выбор `H`, watchpoint |
| **PVR** | декод `W`, захват K/H, адресная подготовка |
| **SPOP** | чтение A/Y/R/C/M, address unit, memory operand |
| **IZOP** | ALU/FPU/extracode/service, stack-последовательность |
| **RETIRE** | единственная запись A/Y/R/C/M/K/H, `retired_o++` |

Golden не имеет спекулятивного fetch и forwarding-сети; он остаётся
оракулом для lockstep.

## 3. Конвейер: IF / ID / EX1 / EX2 / MEM-WB

```text
IF -> IF/ID -> ID -> ID/EX -> EX1 -> EX1/EX2 -> EX2/MEM-WB -> MEM-WB
```

M3.1 разнёс старый EX на две ступени. **EX1** — комбинационный
48-битный ALU/адрес/условие ветки; **EX1/EX2** — регистр, с которого
читают forwarding-мультиплексы, redirect и MEM-WB. Поэтому ALU-конус не
входит в петлю forwarding/hazard и в путь redirect -> FIFO. Цена — один
дополнительный регистр и один лишний RAW/load-use bubble.

| Стадия | Основная работа | Выходы |
|---|---|---|
| **IF** | спекулятивный `if_pc_k/h`, выбор половины, fetch-watchpoint, FIFO, redirect | `if_id_valid/w/k/h/word_addr/word_valid/fetch_fault` |
| **ID** | декод `W`, чтение A/Y/R/C/M, `c_applied_addr`, address unit, branch precondition, hazard | `id_ex_*` |
| **EX1** | 48-бит ALU (logic), EA/address, M-target, branch condition, load issue, store data, stack/extracode intent | `ex1_*` |
| **EX1/EX2** | регистр M3.1: ALU/условие/адрес, write-enables, store/load snapshot | `ex2_*` |
| **EX2** | result-select A/Y/R/M, redirect ветки из регистра, граница forwarding | `ex_wb_*` |
| **MEM-WB** | memory wait/capture, финальный ALU/FPU, extracode wait/done, приоритеты, **единственный** commit, `retired_o++`, redirect | `retire_*` |

### 3.1. Единственный commit

- IF/ID/EX **не пишут** A/Y/R/C/M/K/H/ApplyC и не меняют память.
- Одна инструкция за такт, строго по порядку.
- `retired_o` инкрементируется только в MEM-WB.
- `clear_i` сбрасывает `retired_o` и всё состояние.
- `completion_held_i` удерживает commit без flush.

### 3.2. IF и fetch FIFO

- FIFO глубины 4 (4/8 поддерживаются), entry = `{word[47:0], addr[14:0], h, fetch_fault}` (65 бит).
- `entries[0]` — самый старый; push/pop в одном такте оба применяются.
- `invalidate` по адресу — для self-modifying code; уже находящиеся в IF/ID/EX younger инструкции сбрасываются владельцем store.
- Redirect/branch/IRQ flush очищает FIFO, refill с цели.

### 3.3. ID: адрес и операнды

```text
c_applied = addr_field + (c_active ? C : 0)
EA        = c_applied + I[r]
```

- `I[0] = 0`; `I[15]` — стек.
- Stack load (`addr=0, r=15`) читает `I[15]-1`; store пишет `I[15]+1`.
- C/ApplyC — **commit-time**: из EX не форвардятся; запись C в EX даёт stall.

### 3.4. EX1 / EX2: ALU, ветвь, load/store

- EX1: 48-битный logic-only ALU (PASS/AND/OR/XOR; decoder не эмитит
  ADD/SUB/REVSUB), EA/M-target арифметика, 48-битное условие ветки,
  store-data, load issue, stack/extracode intent. Результаты не
  форвардятся напрямую.
- EX1/EX2: регистр между ALU/условием и result-select. С него читают
  ID-forwarding, redirect и MEM-WB.
- EX2: result-select A/Y/R/M. Branch resolve уже защёлкнут в EX1/EX2;
  redirect применяется из регистра (на такт позже), цель всегда `H=0`;
  младшие IF/ID, EX1 и FIFO сбрасываются.
- FPU: fast path стартует в EX1, результат фиксируется в MEM-WB.
- Store не спекулятивен: данные и адрес фиксируются, commit — в MEM-WB.
  Store, стоящий в EX2, блокирует read младшего load на один такт, чтобы
  store-to-load forwarding не обгонялся (M3.1).

### 3.5. MEM-WB: commit и приоритеты

Приоритет (высокий → низкий):

```text
clear > debug abort > halt/trap/fault/extracode/debug transfer
      > IJ return > IRQ > normal branch
```

- Branch taken, `ext_skip_half`, extracode vector, IRQ entry, STOP/halt,
  supervisor return — коммитятся и сбрасывают младшие стадии/FIFO.
- Debug abort и precise fault **не** коммитятся: инструкция и младшие
  сбрасываются, fault latched в `pipe_fault_o`.
- Extracode vector: `0x140 + opcode`; `0x170/0x171` для `*20/*21`.

## 4. Hazard/forwarding

`besm6_pipe_hazard.sv` — чисто комбинационный:

| Select | Значение |
|---|---|
| `FWD_NONE` | значение из `besm6_arch_regs` |
| `FWD_EX` | результат EX2 (EX1/EX2 register, самый молодой forwardable) |
| `FWD_WB` | результат MEM-WB (старший производитель) |

Правила:

- RAW: **EX2 всегда приоритетнее WB**. Если EX2-производитель не готов
  (load/FPU/extracode), ID **stall**, а не читает старое WB-значение.
- EX1 (комбинационный ALU/условие) не форвардится: зависимость от него
  даёт ровно один stall, пока он не перейдёт в EX1/EX2.
- WAW: отдельного stall нет (in-order), выбирается самый молодой производитель.
- M: два write-порта (STI); сравниваются оба EX2 и оба WB; `I[0]` не
  пишется/не форвардится.
- C/ApplyC: commit-time; C-writer в EX1/EX2 даёт stall до commit.
- K/H: не форвардятся, кроме `MS_PC` (VJM/VLM).

Flush/stall:

| Событие | Действие |
|---|---|
| `commit_flush_i` | flush IF/ID, ID/EX, EX1/EX2, EX2/MEM-WB; без stall |
| `branch_i` (в EX2) | flush IF/ID + ID/EX; branch доходит до MEM-WB |
| `ext_stall_i` | freeze IF/ID, без flush |
| load/RAW stall | freeze IF/ID + bubble в ID/EX |
| store-coherence redirect | flush EX1/EX2 + ID/EX + IF/ID, refetch с младшей younger |

## 5. FPU

`besm6_fpu_unit.sv` (pipeline-only; golden использует `besm6_fpu.sv`).

### 5.1. Быстрый путь

Три регистровых каскада (исходно один комбинационный такт, затем два
регистровых каскада):

```text
S1: защёлкиваются операнды и сырые модуль-произведения {hi, lo} + знак
    (me_multiply_pre; tail — me_multiply_finish)
S2: fpu_add / fpu_multiply / fpu_add_exponent / fpu_change_sign prologue
    -> защёлкиваются {ex, man, y, rflag} либо готовый bypass-результат
S3: неизменённый fpu_norm + round / overflow / SAT
```

Покрытие: `ADD, SUB, REVSUB, AMX, MUL, E+X, E-X, E+N, E-N,
CHSIGN, ASX, ASN, CYCLIC, YTA, RTE`.

S1 повторяет ровно те вычисления, которые `besm6_fpu_pkg` делает до вызова
`fpu_norm`; S2 вызывает тот же `fpu_norm`. Архитектурный результат
бит-идентичен `fpu_exec`. Одна операция в полёте: `issue_ready_o` удерживается
низким на время S2, `busy_o` остаётся низким (это не итерация медленного
FSM). Относительно прежней retimed-версии fast-операция стоит **+1 такт** до
`result_valid_o` и **+1 такт** до commit.

ECP5 block-level OOC harness (seed 1): **21.65 MHz** post-route, WNS
**−15.88 ns**. Критический путь теперь **не в FPU и не в компакции FIFO**:
`ex_wb_opcode_q` → EX/MEM-WB hazard/forwarding-конус →
`u_fetch_fifo.count_q`/`entry_q` write-enable, 46.18 ns (12.51 ns logic +
33.15 ns routing). Старый FPU-путь `ex_wb_opcode_q` → `u_fpu.result_q`
(7.65 MHz, 130.65 ns) и путь компакции fetch FIFO (18.37 MHz, 54.44 ns)
ушли из критического пути. После группового slow path (§5.2) — **22.77 MHz**
(43.92 ns, WNS −13.62 ns; seeds 1–3: 20.71–22.77 MHz, медиана 22.03), 14 242 LUT4 + 1 651 CCU2C + 4 484 FF; критический
путь остался hazard/fetch-FIFO, не FPU. Полный `.dub`-гейт на `fpu-div-pack`
(та же RTL): **13/13 PASS exact**, CPI **2.9194** против 2.9347 baseline
(−0.52 %); таблица — §13.3. Подробности и логи — `synth/ecp5/README.md`.

### 5.2. Медленный путь

Multi-cycle, `busy_o`/`result_valid_o`/`ack_i`:

```text
DIV, PACK, UNPACK, COUNT, ANX
```

### 5.2.1. Историческая модель АУ (важно для сравнения)

Оригинальная БЭСМ-6 имела **переменную** длительность сложения в АУ: до 128
тактов на выравнивание порядков, ~40 полутактов на сложение, до 128 тактов на
нормализацию влево, плюс ~4 на начало/конец — до **~276** тактов; минимум 5,
в среднем **~11** при такте 9 МГц (`≈818 тыс. оп/с`, реально ~800 тыс.).

Наш FPU — **фиксированный конвейер** (3 ступени, `II=1`), без зависимости от
Δпорядка и без 128-тактовой нормализации. Поэтому FP-IPS/CPI нашей машины
**не cycle-faithful** к оригиналу; целочисленные/текстовые бенчмарки ближе.
Для fidelity-сравнений предусмотрен только опциональный режим
`FPU_HISTORICAL=1` (не default, не быстрый путь). Подробнее —
[`performance.md`](performance.md), раздел «историческая модель АУ».

- DIV — 40 итераций non-restoring, **1 итерация за такт**
  (`DIV_STEPS_PER_CYCLE=1`; раньше 2 — это была самая длинная цепочка ядра,
  134 ячейки), тот же early `stop` и 2^39 shortcut; early `stop` завершает
  FSM сразу, поэтому result-valid 1..41 такт (обычно 41), commit +1;
- PACK/UNPACK — 48-битные циклы по **8 бит за такт** (6 групп), один общий
  group-datapath на операцию; result-valid 7, commit 8;
- COUNT — параллельный popcount (дерево), ANX — параллельный leading-one
  (6 × 8-битных приоритетных шифраторов) + `fpu_shift`; result-valid 1,
  commit 2 (как fast path);
- результат удерживается до `ack_i`; `clear_i` отменяет без частичного результата.

Групповые функции — дословная развёртка битовых итераций `besm6_fpu_pkg`
(`nr_div`, `fpu_pack`, `fpu_unpack`): архитектурный результат бит-идентичен
`fpu_exec`. Подробности и before/after — §13.3.

### 5.3. Площадь после оптимизации

Исторические generic-cell числа (до 2-каскадного fast path; mapped ECP5 —
`synth/ecp5/README.md`):

| Блок | Cells | CMOS-proxy |
|---|---:|---:|
| `besm6_fpu_unit` | **59 821** | **562 476+** |

Было 90 176 cells; объединение 4×`fpu_add` и 4×`fpu_add_exponent` дало
−30 355 cells (−33,7 %) без изменения тактов.

## 6. Память и шина

### 6.1. SRAM и контроллер

- 32K × 48, один SRAM-порт, 15-битный word address.
- 8-записная posted-write queue; ready — как только есть слот.
- Store-to-load forwarding из newest matching queue entry.
- Fetch имеет приоритет над drain; начатая запись не преемптится.
- Zero-operand: адрес 0 читается как 0, store отбрасывается (правило CPU).

### 6.2. Шина

`besm6_bus.sv` — single-outstanding арбитр:

```text
refresh > fetch > data > service/DMA
```

- Возрастные счётчики + `STARVE_LIMIT` для anti-starvation.
- `ready` — однотактовый completion pulse; payload стабилен до ready.
- `mc_src_o` показывает владельца транзакции.

### 6.3. Service arbiter

`besm6_service_arbiter.sv`:

```text
boot_copy > xc_wrapper > external DMA
```

- Во время boot активен только boot_copy (21 слово).
- Starvation escape для DMA.
- Один outstanding transaction.

### 6.4. MMU

`besm6_mmu.sv`:

| Поле | Биты |
|---|---|
| vpage | `vaddr[14:10]` (5 бит, 32 страницы) |
| offset | `vaddr[9:0]` (1024 слова) |
| entry | `{supervisor, execute, write, read, ppn[8:0]}` = 13 бит |
| paddr | `{ppn[8:0], offset[9:0]}` = 19 бит |

- 64 записи физически, 0..31 достижимы 15-битным vaddr.
- Lookup комбинационный; page walk/TLB нет.
- Unmapped = все permission/supervisor биты равны нулю.
- ROM-window: запись в `[rom_base, rom_end]` → `FC_ROM_WRITE`.
- Supervisor bypass: проверки R/W/X снимаются, но mapped и ROM-write
  проверяются.

### 6.5. Загрузка

`besm6_boot_rom`:

- 12 loader-слов `1032..1043` (octal `2010..2023`);
- 9 table-слов `1536..1544` (octal `3000..3010`);
- reset vector `K=1032, H=0`.

`besm6_boot_copy` превращает copy-stream в 21 service-bus write
(`be=6'h3F`). Overlay-порт позволяет ROM подменять stale RAM при cold start.

## 7. Супервизор, экстракод, IRQ, отладка

### 7.1. Граница экстракодов

`besm6_xc_wrapper.sv` + `besm6_service_dispatch`/`besm6_supervisor`:

```text
CPU xc_req/opcode/ea/a
  -> native profile: guest vector 0x140+opcode
  -> hosted profile: math/print/media service, если service-present bit=1
  -> service-present bit=0: trap, не silent success
```

- `I[14] = EA` перед передачей;
- `*20/*21` → `0x170/0x171`;
- `*50..*56` math, `*57` tape/file, `*64` print, `*70/*71` media;
- `*77` guest MMIO через `besm6_periph_bridge`;
- `*74` halt; `*60/*62/*66` explicit trap.

### 7.2. IRQ

`besm6_irq_ctrl.sv`:

- 8 асинхронных level-входов, 2-флоп синхронизатор;
- sticky pending на rising edge;
- mask gates request, но pending latches;
- priority bit 7 → bit 0;
- `irq_ack_i` очищает старший видимый pending;
- vector = base + index.

CPU принимает IRQ только на RETIRE; сохраняет M27/M23, очищает ApplyC,
возврат — `IJ reg=3`.

### 7.3. Debug / E67

- one-shot fetch/memory watch;
- abort без retire, redirect на `cont` (`H=0, C=0, ApplyC=0`);
- `dbg_hold_c_active` сохраняет ApplyC через E67 RETIRE;
- debug abort имеет приоритет выше IRQ/branch.

### 7.4. Перехват E75

- overflow/div-zero detection на retiring FPU-инструкции;
- один armed pending bit;
- redirect на InterceptAddress, `H=0`, `C=0`, ApplyC=0.

## 8. Reset / clear / boot

| Сигнал | Действие |
|---|---|
| `rst` | асинхронный reset всех регистров |
| `clear_i` | синхронный сброс архитектуры, `retired_o=0`, K=0/H=0 |
| `boot_load_i` | загрузка K/H из `boot_k_i/boot_h_i` |
| `completion_held_i` | удержание commit без flush |

Boot: `K=1032/H=0`, ROM overlay/copy 21 слово, затем CPU исполняет loader.

## 9. Производительность и площадь

### 9.1. CPI (измерено на `.dub`)

| Сценарий | Cycles | CPI |
|---|---:|---:|
| `assem` retimed | 2 631 970 | **2.990** |
| Aggregate 13 (mixed snapshot) | 134 865 677 | **2.776** |
| Golden aggregate | 203 522 738 | **4.190** |

Pipeline быстрее golden по CPI в ~1,5×; hybrid Verilator D — ~9,1× по wall-clock
vs Icarus, но не cycle-accurate.

### 9.2. Площадь (generic, текущий flow)

Исторические generic-cell числа до 2-каскадного fast path; mapped ECP5/FF/LUT
для нового netlist — в `synth/ecp5/README.md` (13,647 LUT4 + 1,523 CCU2C +
4,541 FF в harness).

| Блок | Cells | FF | CMOS-proxy |
|---|---:|---:|---:|
| `besm6_core_pipe` | **76 212** | ~2 960 | **705 386+** |
| `besm6_fpu_unit` | **59 821** | ~633 | **562 476+** |
| `besm6_core` golden | **181 304** | ~1 239 | **1 612 718+** |
| `besm6_machine` area | **78 054** | ~3 045 | **721 804+** |

- Pipeline vs golden: **−105 092 cells (−58,0 %)**, CMOS-proxy **−56,3 %**;
- FPU — **78,5 %** pipeline core;
- Это generic cells, не LUT/µm²; mapped STA/fmax нет.

### 9.3. Измеренная частота FPGA (ECP5-85F)

| Конфигурация | fmax post-route | WNS vs 33 МГц |
|---|---:|---:|
| baseline FPU (1-stage) | 7,65 МГц | −100,3 нс |
| 2-stage FPU fast path | **18,37 МГц** | −24,1 нс |
| + index-order fetch FIFO | **21,65 МГц** | −15,9 нс |
| 3-stage (cross-check) | 17,92 МГц | −25,5 нс |

Block-level OOC harness, legacy ABC без ECP5 delay model; 25/33 МГц не
достигнуты. После 2-stage FPU критический путь — fetch FIFO
(`u_fetch_fifo`), после index-order FIFO — EX hazard/flush/redirect-конус.
21,65 МГц — ветка `fpu-pipeline` (`3e2cd4c`); на ней 13/13 hosted `.dub`. Xilinx/Tang fmax не измерен. Детали — `synth/ecp5/README.md`.

## 10. Проверка

- `tests/test_besm6_core_pipe_lockstep.py` — pipeline vs golden, программы 1–49;
- `tests/test_besm6_core_pipe_isa_sweep.py` — 80/80 кодов;
- `tests/test_besm6_pipeline_units.py` — FIFO/hazard/ALU/address;
- `tests/test_besm6_cpu_top_pipe_lockstep.py` — SoC-boundary vs golden;
- `tests/test_besm6_machine_pipe_dub.py` — end-to-end `.dub`;
- 13/13 golden/pipeline exact — [`verification.md`](verification.md).

## 11. Ограничения

- Нет mapped synthesis/STA/fmax; ECP5 `nextpnr` — отдельная оценка, не Xilinx.
- Нет cycle-accurate модели памяти/DRAM/refresh.
- Hybrid media — pre-screen, не full-RTL media signoff.
- Native MONSYS OS boot — вне scope.
- CMOS-proxy — приблизительный transistor proxy, не площадь кремния.

## 12. Pipeline: план, решения, история

Конвейер **IF / ID / EX / MEM-WB** — единственный принятый. Пятистадийный
`IF/ID/EX/MEM/WB` — только будущий эксперимент: больше forwarding, branch
penalty 2, load-use 2, а память и так узкое место. Разделять MEM и WB имеет
смысл после STA, если критическим станет memory-mux/register-file путь.

### 12.1. Ключевые решения

- **Единственный commit — MEM-WB.** IF/ID/EX не пишут A/Y/R/C/M/K/H/ApplyC и
  не меняют память; одна инструкция за такт, строго по порядку, без частичного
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
  queue, store-to-load forwarding, page/protection/refresh hooks. Fetch-FIFO
  глубины 4 (65-битный entry, 4/8 поддерживаются), приоритет после начатого
  SRAM-цикла без preemption.
- **Store-to-fetch coherence** консервативна: любой закоммиченный ненулевой
  store сбрасывает и перечитывает younger-поток; store по адресу 0
  отбрасывается.
- **Zero-operand:** EA == 0 не выдаёт data-транзакцию; load = 0, store
  отбрасывается, инструкция коммитится.
- **C/ApplyC — commit-time.** `UTC/WTC` пишут C только при ненулевом новом
  значении; при нуле C не меняется, ApplyC потребляется. На каждом retire
  `apply_c_o <= write_c_i`; из EX C не форвардится (запись C в EX даёт stall);
  E67 `dbg_hold_c_active` сохраняет ApplyC через retire.
- **Stack-формы** `STX/XTS/ITS/STI` — micro-последовательность в MEM-WB с одним
  gap-тактом, вторым M-портом для `STI`, `M15±1`, stack-predec и
  `sti_target15`; younger ID заморожен.
- **Hazard/forwarding:** RAW — приоритет EX над WB; неготовый EX-производитель
  (load/FPU/extracode) даёт stall, а не старое значение из WB. WAW не создаёт
  отдельного stall при in-order issue/commit. M сравнивается по обоим портам
  (`STI`), M0 не пишется и не форвардится. K/H не форвардятся, кроме `MS_PC`.

Приоритет MEM-WB: `clear > debug abort > halt/trap/fault/extracode/debug
transfer > IJ return > IRQ > normal branch`. Branch taken, `ext_skip_half`,
extracode vector, IRQ entry, STOP/halt и supervisor return коммитятся и
сбрасывают младшие стадии/FIFO. Debug abort и precise fault **не** коммитятся:
инструкция и младшие сбрасываются, fault остаётся latched в `pipe_fault_o`.

**Про fmax:** сам конвейер не гарантирует рост fmax — он режет путь только там,
где стоит регистр. Комбинационный `besm6_fpu_pkg` остался внутри одного MEM-WB
такта; forwarding-мультиплексоры A/Y/M могут даже удлинить путь. Рост возможен
только после отдельного retiming/pipelining FPU и STA.

### 12.2. Модель CPI плана

`tools/pipeline_cpi_model.py` (27 тестов) — прозрачная, но **не
cycle-accurate** модель: не учитывает stack-формы, RMW, реальную задержку SRAM
и не заменяет STA.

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
измерения на `.dub` — 2.5–3.17 CPI, поэтому модель для gate не использовалась.
Практические выводы: FIFO 8 против 2 даёт 0.017–0.061 CPI (1.1–3.7 %), FIFO 4 —
почти всё преимущество при меньшей площади; dual-port даёт 0.015–0.142 CPI
(1–8.6 %). Dual-port не главный рычаг.

### 12.3. Milestone-история M1..M4b2c

Каждая строка: базовая точка → коммит результата. `cells/FF` — generic Yosys
`synth -noabc -noshare`, не area/fmax.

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

Все этапы проверялись lockstep по `retired`-индексу: K/H/A/Y/R/C/ApplyC/
M1..M15, trap/unsupported/halted, supervisor state (mode/M23/M26/M27/status),
ordered memory-write trace и финальные 32768 слов. Negative controls
обязательны: directed 6/9 падают при отключённой store-to-fetch coherence,
comparator ловит подмену A/M5/K, debug/IRQ-прогоны падают без реального
hit/ack.

Ключевые семантические решения: всё вне поддержанного subset — терминальный
unsupported/trap, не NOP; precise fault не пишет архитектуру и не
инкрементирует `retired_o`; STOP коммитится как обычная инструкция. IRQ
принимается только на RETIRE с pre-advance K/H. E67 владеет one-shot
fetch/mem watch, abort без retire, `cont`; sweep 80/80 включает opcode 55.

### 12.4. 13/13 pipeline: доказательство и CPI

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
Агрегат ниже — производное число по 13 строкам, а не чистый retimed-результат.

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
Golden baseline на тех же программах — 4.11–4.37 CPI.

`assem` на 880 206 retired: 2 566 302 такта до фикса M4b2c → 2 566 819 после
фикса (CPI **2.916**, +517 тактов, архитектура та же) → 2 631 970 на retimed
FPU (`c8d90fc`, CPI **2.990**, +2.5 %). `b/hello` после retimed FPU не
перемерялся: 3.025 — результат M4b2c на комбинационном FPU.

## 13. FPU: план, retimed-реализация, evidence

### 13.1. Почему FPU — главный риск fmax

`besm6_fpu_pkg` — большой комбинационный автомат. Самый вероятный лимитер —
`nr_div` (40-итерационный non-restoring цикл с ранним `stop`, на порядок длиннее
`fpu_add`), затем 48-итерационные `fpu_pack`/`fpu_unpack`/`fpu_count_ones`/
`fpu_highest_bit`, затем `me_multiply` и `fpu_add`+`fpu_norm`. Трансцендентных
sin/cos/log/sqrt нет: `ANX` — нормализация/старший бит, `YTA` — экспонента,
`RTE` — упаковка. Формат: 7-битная экспонента `[47:41]` + 41-битная знаковая
мантисса `[40:0]`; `fpu_exec`: `[96]=overflow`, `[95:48]=Y`, `[47:0]=A`
(A уже SAT).

### 13.2. Варианты плана

Модель рассматривала A (`comb`), B (`mc`, multi-cycle in-place), C (`retimed`,
div/pack за stall), D (`pipe2`, 2-стадийный fast path + отдельные div/pack) и
E (`pipe3`, 3 стадии + radix-4). Модельные CPI Dhrystone/BEMSH/FPU-heavy:
A 1.451/2.693/1.358; B 1.482/3.000/4.520; C 1.466/2.840/2.765;
D 1.464/2.820/2.600; E 1.462/2.800/2.435. Оценки fmax при успешном STA:
B +1.2–1.8×, C +1.15–1.40×, D +1.35–1.75×, E +1.45–1.95×.

Рекомендация: **D (`pipe2`) внедрять в два шага через C (`retimed`)**. B —
fallback (дёшев по площади, но FPU-heavy CPI 4.52 и слабый fmax); C —
минимальный риск; E — только если D не хватило. Оценка C+D без formal —
15–25 pd. Итог: реализован 2-каскадный fast path + групповой slow path;
3-стадийный FPU измерен на 17.92 MHz и оставлен как cross-check.

### 13.3. Групповой slow path (2026-12-03, `fpu-div-pack`)

Медленный путь переведён с «одна итерация на такт» на групповую обработку.
Архитектурный результат не изменился: групповые функции — дословная развёртка
циклов `besm6_fpu_pkg`, COUNT/ANX используют параллельные popcount/leading-one.

| Операция | Было result-valid/commit | Стало | Техника |
|---|---:|---:|---|
| DIV | 41 / 42 | **21 / 22** (при early `stop` — меньше) | 2 non-restoring итерации за такт (radix-4), тот же `stop`, 2^39 shortcut |
| PACK / UNPACK | 49 / 50 | **7 / 8** | 6 групп по 8 бит, один общий group-datapath на операцию |
| COUNT | 49 / 50 | **1 / 2** | параллельный popcount (дерево) |
| ANX | 49 / 50 | **1 / 2** | параллельный leading-one (6 × 8-бит) + `fpu_shift` |

Промежуточный вариант с 16-битными группами PACK/UNPACK дал 4/5 такта, но
+4 972 LUT4 (+37.5 %) и fmax **19.89 / 20.16 MHz** (seed 1/2) — ниже baseline
21.65 MHz, поэтому отвергнут. Итоговый 8-битный вариант: ECP5 OOC seed 1 —
**22.77 MHz** (43.92 ns), WNS **−13.62 ns**; seeds 1–3 — **22.77 / 20.71 /
22.03 MHz** (медиана 22.03); критический путь — `id_ex_a_q` →
hazard/forwarding → `u_fetch_fifo.entry_q` CE, **не FPU**. Area: **14 242 LUT4 +
1 651 CCU2C + 4 484 FF** против baseline 13 265 + 1 504 + 4 545:
**+977 LUT4 (+7.4 %), +147 CCU2C (+9.8 %), −61 FF**.

Точность: `FPU_UNIT_TB` — 21 opcode, **23 844** проверки против `fpu_exec`,
включая zero/all-ones/SAT/max exponent/negative mantissa/rounding ties/2^39/
zero/tiny divisor и явную проверку latency (DIV ≤ 21, PACK/UNPACK = 7,
COUNT/ANX/fast = 1); `RETIMED_FPU_LOCKSTEP` programs 41–49; `ISA_SWEEP` 80/80;
random 3 × 100 × 64 (IRQ/E67/ready-jitter). Все PASS.

`.dub` pipeline-core, Icarus (real RTL, не hybrid):

| Job | cycles / retired | CPI | baseline CPI | Δ cycles |
|---|---:|---:|---:|---:|
| `algol` | 2 522 365 / 787 666 | 3.2023 | 3.2278 | −20 094 (−0.79 %) |
| `assem` | 2 673 469 / 880 206 | 3.0373 | 3.0496 | −10 772 (−0.40 %) |
| `b/fibonacci` | 24 134 628 / 7 887 113 | 3.0600 | 3.0643 | −33 623 (−0.14 %) |
| `b/hello` | 18 397 631 / 5 735 543 | 3.2077 | 3.2133 | −32 317 (−0.18 %) |
| `bemsh` | 3 498 439 / 1 043 000 | 3.3542 | 3.5957 | **−251 904 (−6.72 %)** |
| `dhrystone-baseline-ftn` | 19 056 227 / 6 998 824 | 2.7228 | 2.7329 | −70 568 (−0.37 %) |
| `dhrystone-baseline` | 16 186 843 / 5 623 553 | 2.8784 | 2.8903 | −67 145 (−0.41 %) |
| `dhrystone-num1-ftn` | 19 062 302 / 7 001 021 | 2.7228 | 2.7329 | −70 588 (−0.37 %) |
| `dhrystone-num10-ftn` | 19 109 530 / 7 018 051 | 2.7229 | 2.7330 | −70 768 (−0.37 %) |
| `forex` | 4 102 164 / 1 326 148 | 3.0933 | 3.1163 | −30 558 (−0.74 %) |
| `fortran` | 4 254 105 / 1 365 277 | 3.1159 | 3.1370 | −28 812 (−0.67 %) |
| `ftn` | 4 001 581 / 1 309 483 | 3.0558 | 3.0675 | −15 320 (−0.38 %) |
| `pascal` | 4 815 560 / 1 600 097 | 3.0095 | 3.0328 | −37 201 (−0.77 %) |
| **Итого (13)** | **141 814 844 / 48 575 982** | **2.9194** | **2.9347** | **−739 670 (−0.52 %)** |

Все 13 — PASS exact (STOP + state/memory/output), 0 FAIL/TIMEOUT/UNSUPPORTED/
TOOL_ERROR. Наибольший выигрыш — `bemsh` (−6.72 %), потому что он сильнее всех
нагружен slow DIV/PACK/UNPACK/COUNT/ANX. Source:
`%TEMP%\opencode\dub-divpack-final13\run-20261203-195440-12084\summary.json`.

### 13.4. Fast path и latency

Fast path — два регистровых каскада (`fpu_fast_pre` → `fpu_fast_finish`):
S1 повторяет prologue `fpu_add`/`fpu_multiply`/`fpu_add_exponent`/
`fpu_change_sign` и защёлкивает точный `{ex, man, y, rflag}` (или bypass),
S2 вызывает неизменённый `fpu_norm` и делает round/overflow/SAT. Одна операция
в полёте: `issue_ready_o` низкий на время S2, `busy_o` остаётся низким.
Архитектурный результат бит-идентичен `fpu_exec`. Относительно прежней
retimed-версии fast-операция стоит **+1 такт** до `result_valid_o` и **+1 такт**
до commit.

| Класс | Операции | Result-valid | Commit |
|---|---|---:|---:|
| `fp_add` | ADD/SUB/REVSUB/AMX | +1 | +1 |
| `fp_mul` | MUL | +2 | +2 |
| `fp_exp` | EXP_*, YTA | +1 | +1 |
| `fp_misc` | CHSIGN/SHIFT_*/CYCLIC/RTE | +1 | +1 |
| `fp_div` | DIV | 41 | 42 |
| `fp_pack` | PACK/UNPACK/COUNT/ANX | 49 | 50 |

(`fp_div`/`fp_pack` — значения до группового slow path §13.3; после него
DIV 21/22, PACK 7/8, COUNT/ANX 1/2.)

MUL has one extra fast stage: issue registers the operand magnitudes
(41-bit abs/negate), the next stage the magnitude partial products, then the
`fpu_multiply` prologue and `fpu_norm`.  The multiplier pre-cone is therefore
split from the issue operand muxes and from the prologue carry chain.

### 13.5. ECP5 и критический путь

| Конфигурация | fmax post-route | WNS vs 33 МГц |
|---|---:|---:|
| baseline FPU (1-stage) | 7.65 МГц | −100.3 нс |
| 2-stage FPU fast path | **18.37 МГц** | −24.1 нс |
| + index-order fetch FIFO | **21.65 МГц** | −15.9 нс |
| + grouped slow FPU | **22.77 МГц** (seed 1) | −13.6 нс |
| 3-stage (cross-check) | 17.92 МГц | −25.5 нс |

Block-level OOC harness, legacy ABC без ECP5 delay model; 25/33 МГц не
достигнуты. После index-order FIFO критический путь — EX hazard/flush/redirect-
конус, а не FPU и не компакция FIFO; следующий шаг — зарегистрированная
branch/flush/fetch-стадия (ценой +1 такта на taken branch/redirect) и повторный
STA. Детали — `synth/ecp5/README.md`.

## 14. Воспроизведение и ограничения

Инструменты: Icarus 14 / Verilator / Yosys+slang из OSS CAD Suite. Основной
pipeline-набор:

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
ops=21 checks=7844` (в grouped-варианте — 23 844 проверки).

`13/13` через pipeline-машину:

```powershell
python -X utf8 tools/dub_regression.py `
  --out-root "$env:TEMP\opencode\b6-all13-pipe" --pipe-core `
  --instr-limit 8000000 --maxc 40000000
```

`PASS` требует STOP и точного совпадения state, всех 32768 слов и вывода.

Ограничения:

- **Смешанный снимок 13/13:** 10 примеров до retimed FPU, 3 Dhrystone после
  (`c8d90fc`); агрегат 2.776 — производное по 13 строкам.
- **Hybrid Verilator не cycle-accurate:** вариант D (pipeline + O2 через DPI)
  дал exact state/память/output на `assem` и всех 13 hosted `.dub`: 24.4 с
  против 220.3 с у Icarus (~9.0×), суммарно 1284.5 с против 11771.7 с
  (~9.1×). DPI-шим не воспроизводит такты; это pre-screen, не full-RTL media
  signoff. Full-RTL hierarchical Verilator на O0 — 333 с против 243 с у Icarus
  (путь эквивалентности, не ускорения).
- **Никакого STA/fmax для Xilinx/Tang board:** cells/FF — generic pre-ABC;
  диапазоны fmax — сценарии при условии, что STA подтвердит FPU лимитером.
- **Известные непокрытые углы:** E67 на watch при уже armed старшем watch;
  memory watch на extracode operand read; вторая транзакция two-step stack
  watch; supervisor `VTM/UTM reg=0` reserved trap; `irq_return_apply_c` не
  сохраняется; queue-full/drain latency и DMA/external invalidation store
  buffer'а не моделировались в lockstep TB.
- **`b/hello` после retimed FPU не проверен:** 3.025 — комбинационный FPU;
  retimed проверен на `assem` (2.990) и stress-образах.

## Sources merged

- `docs/pipeline.md` — план, модель CPI, история M1–M4b2c, 13/13 evidence,
  retimed/grouped FPU и ECP5-числа. Дублирующие с §5 фрагменты сведены к
  перекрёстным ссылкам.

