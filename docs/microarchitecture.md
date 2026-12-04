# BESM-6 microarchitecture

Дополнение к [`isa.md`](isa.md), [`pipeline.md`](pipeline.md) и
[`soc.md`](soc.md). Здесь — **как устроен CPU/SoC внутри**: стадии, тракты,
hazard/forwarding, FPU, память/шина/MMU, supervisor/IRQ/debug и измеренные
CPI/area. Схема процессора — [`architecture-diagrams.md`](architecture-diagrams.md) §3.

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

## 3. Pipeline: IF / ID / EX / MEM-WB

```text
IF -> IF/ID -> ID -> ID/EX -> EX -> EX/MEM-WB -> MEM-WB
```

| Стадия | Основная работа | Выходы |
|---|---|---|
| **IF** | спекулятивный `if_pc_k/h`, выбор половины, fetch-watchpoint, FIFO, redirect | `if_id_valid/w/k/h/word_addr/word_valid/fetch_fault` |
| **ID** | декод `W`, чтение A/Y/R/C/M, `c_applied_addr`, address unit, branch precondition, hazard | `id_ex_*` |
| **EX** | load issue по `ea`, store addr/data, ALU/FPU, branch resolve, stack start, extracode intent | `ex_mem_*` |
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

### 3.4. EX: ALU, ветвь, load/store

- ALU: PASS/AND/OR/XOR (pipeline decoder не эмитит ADD/SUB/REVSUB; поэтому в
  `besm6_core_pipe` стоит logic-only ALU).
- FPU: fast path стартует в EX, результат фиксируется в MEM-WB.
- Branch resolve в EX; цель всегда `H=0`; младший IF/ID и FIFO сбрасываются.
- Store не спекулятивен: данные и адрес фиксируются, commit — в MEM-WB.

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
| `FWD_EX` | результат EX (самый молодой производитель) |
| `FWD_WB` | результат MEM-WB (старший производитель) |

Правила:

- RAW: **EX всегда приоритетнее WB**. Если EX-производитель не готов
  (load/FPU/extracode), ID **stall**, а не читает старое WB-значение.
- WAW: отдельного stall нет (in-order), выбирается самый молодой производитель.
- M: два write-порта (STI); сравниваются оба EX и оба WB; `I[0]` не пишется/не
  форвардится.
- C/ApplyC: commit-time; C-writer в EX даёт ровно один stall.
- K/H: не форвардятся, кроме `MS_PC` (VJM/VLM).

Flush/stall:

| Событие | Действие |
|---|---|
| `commit_flush_i` | flush IF/ID, ID/EX, EX/MEM-WB; без stall |
| `branch_i` | flush IF/ID; branch доходит до MEM-WB |
| `ext_stall_i` | freeze IF/ID, без flush |
| load/RAW stall | freeze IF/ID + bubble в ID/EX |

## 5. FPU

`besm6_fpu_unit.sv` (pipeline-only; golden использует `besm6_fpu.sv`).

### 5.1. Fast path

Два регистровых каскада (было — один комбинационный такт):

```text
S1: fpu_add / fpu_multiply / fpu_add_exponent / fpu_change_sign prologue
    -> защёлкиваются {ex, man, y, rflag} либо готовый bypass-результат
S2: неизменённый fpu_norm + round / overflow / SAT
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
(−0.52 %); таблица — `docs/pipeline.md` §5.7. Подробности и логи —
`synth/ecp5/README.md`.

### 5.2. Slow path

Multi-cycle, `busy_o`/`result_valid_o`/`ack_i`:

```text
DIV, PACK, UNPACK, COUNT, ANX
```

- DIV — 40 итераций non-restoring, **2 итерации за такт** (radix-4
  группировка), тот же early `stop` и 2^39 shortcut; early `stop` завершает
  FSM сразу, поэтому result-valid 1..21 такт (обычно 21), commit +1;
- PACK/UNPACK — 48-битные циклы по **8 бит за такт** (6 групп), один общий
  group-datapath на операцию; result-valid 7, commit 8;
- COUNT — параллельный popcount (дерево), ANX — параллельный leading-one
  (6 × 8-битных приоритетных шифраторов) + `fpu_shift`; result-valid 1,
  commit 2 (как fast path);
- результат удерживается до `ack_i`; `clear_i` отменяет без частичного результата.

Групповые функции — дословная развёртка битовых итераций `besm6_fpu_pkg`
(`nr_div`, `fpu_pack`, `fpu_unpack`): архитектурный результат бит-идентичен
`fpu_exec`. Подробности и before/after — `docs/pipeline.md` §5.7.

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

### 6.5. Boot

`besm6_boot_rom`:

- 12 loader-слов `1032..1043` (octal `2010..2023`);
- 9 table-слов `1536..1544` (octal `3000..3010`);
- reset vector `K=1032, H=0`.

`besm6_boot_copy` превращает copy-stream в 21 service-bus write
(`be=6'h3F`). Overlay-порт позволяет ROM подменять stale RAM при cold start.

## 7. Supervisor, extracode, IRQ, debug

### 7.1. Extracode boundary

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

### 7.4. E75 intercept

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
- 13/13 golden/pipeline exact — [`regression.md`](regression.md).

## 11. Ограничения

- Нет mapped synthesis/STA/fmax; ECP5 `nextpnr` — отдельная оценка, не Xilinx.
- Нет cycle-accurate модели памяти/DRAM/refresh.
- Hybrid media — pre-screen, не full-RTL media signoff.
- Native MONSYS OS boot — вне scope.
- CMOS-proxy — приблизительный transistor proxy, не площадь кремния.
