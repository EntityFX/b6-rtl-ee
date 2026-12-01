# M1: фундамент четырёхстадийного конвейера

Дата: 02.12.2026. Базовый HEAD: `2269567` (план конвейера закоммичен
отдельно как `34e52e2`). Рабочее дерево содержит незавершённые правки
других агентов (media, formal, Phase 1 microcode); они не затрагивались.

M1 — это **только новый RTL и unit-проверка**. Существующие
`besm6_core.sv`, `besm6_control.sv`, `besm6_arch_regs.sv`,
`besm6_memory_if.sv`, filelists, SoC, synth/** и существующие тесты не
редактировались. Ни один новый модуль не подключён к SoC или
`besm6_rtl.f`.

## 1. Что реализовано

Канонические имена файлов — из `docs/pipeline-plan.md` §9:

| Файл | Модуль | Назначение |
|---|---|---|
| `sv/rtl/besm6_fetch_fifo.sv` | `besm6_fetch_fifo` | параметризуемая очередь fetched-слов (depth 4 по умолчанию, 8 поддерживается) |
| `sv/rtl/besm6_pipe_if.sv` | `besm6_pipe_if` | IF-стадия: спекулятивный `{K,H}`, fetch handshake, half select, `ext_skip_half`, redirect, fault tag |
| `sv/rtl/besm6_pipe_hazard.sv` | `besm6_pipe_hazard` | комбинационная hazard/forwarding-логика A/Y/R/C/M, stall/flush |
| `sv/rtl/besm6_core_pipe.sv` | `besm6_core_pipe` | структурный skeleton IF/ID/EX/MEM-WB с валидными битами; decode/ALU/memory/commit — TODO M2/M3 |
| `sv/tb/besm6_pipe_units_tb.sv` | `besm6_pipe_units_tb` | self-checking Icarus TB для FIFO/IF/hazard + smoke `core_pipe` |
| `tests/test_besm6_pipeline_units.py` | — | unittest-обёртка Icarus, skip без симулятора |
| `tools/pipeline_lockstep_compare.py` | — | M0 skeleton сравнения state/memory по retired-индексу + CLI |
| `tests/test_pipeline_lockstep_compare.py` | — | self-compare, negative control, CLI PASS/FAIL |

`besm6_pipe_hazard` по плану отнесён к M2. Он сделан уже в M1 как
самостоятельный, полностью протестированный helper, потому что этого
требует объём M1; к decoder'у он пока не подключён.

## 2. Точные интерфейсы

### 2.1. `besm6_fetch_fifo`

Параметры: `DEPTH=4` (4/8), `WORD_W=48`, `ADDR_W=15`, `CNT_W=$clog2(DEPTH+1)`,
`ENTRY_W=WORD_W+ADDR_W+2=65`.

Упаковка entry (совпадает с полями IF/ID из плана §3.1):

```text
entry[64:17] = word[47:0]        // сырое слово
entry[16:2]  = word_addr[14:0]   // K, адрес слова (if_id_word_addr)
entry[1]     = h                 // if_id_h: 0=левая половина, 1=правая
entry[0]     = fetch_fault       // if_id_fetch_fault
```

В плане §5.2 минимальный entry записан как `{valid, addr, word}`; M1
расширяет его полями `h` и `fetch_fault`, без которых IF/ID-поля плана
§3.1 не собираются из одной записи. `valid` здесь — это `!empty_o` и
`if_id_word_valid`.

Порты:

| Направление | Имя | Ширина | Смысл |
|---|---|---:|---|
| in | `clk`, `rst` | 1 | синхронная запись, асинхронный reset |
| in | `flush_i` | 1 | синхронно очистить очередь |
| in | `push_i` | 1 | записать `entry_i`, если есть место |
| in | `entry_i` | 65 | `{word, word_addr, h, fetch_fault}` |
| in | `pop_i` | 1 | удалить голову |
| out | `entry_o` | 65 | голова; `0` при `empty_o` |
| in | `invalidate_valid_i` | 1 | включить инвалидацию по адресу |
| in | `invalidate_addr_i` | 15 | адрес слова для инвалидации |
| out | `full_o`, `empty_o` | 1 | заполнена/пуста |
| out | `count_o` | `CNT_W` | число записей |

Поведение:

- голова читается fall-through из регистра `entry_q[0]`; память очереди
  регистровая, комбинационным является только mux головы;
- push и pop в одном такте работают одновременно; push при полной очереди
  игнорируется (caller обязан смотреть `full_o`);
- `flush_i` очищает всё;
- инвалидация удаляет все записи, у которых `word_addr` равен
  `invalidate_addr_i`. Она применяется к записям, существовавшим в начале
  такта; одновременный push добавляется после инвалидации и выживает даже
  при совпадении адреса. Если store попал в уже выданную younger-инструкцию
  (IF/ID/EX), M3 обязан сделать flush/refetch (план §5.2);
- нет latch'ей: очередь целиком пересчитывается в комбинационном блоке и
  регистрируется в `always_ff`.

### 2.2. `besm6_pipe_if`

Параметры: `WORD_W=48`, `ADDR_W=15`, `ENTRY_W=65`,
`RESET_K=15'o2010`.

| Направление | Имя | Ширина | Смысл |
|---|---|---:|---|
| in | `clk`, `rst` | 1 | — |
| in | `boot_load_i`, `boot_k_i[14:0]`, `boot_h_i` | 1/15/1 | начальный `{K,H}` |
| in | `flush_i` | 1 | подавить fetch и удержать PC; PC не сбрасывается |
| in | `redirect_i`, `redirect_k_i`, `redirect_h_i` | 1/15/1 | redirect из EX/commit, приоритетнее fetch |
| in | `ext_skip_half_i` | 1 | левый extracode съедает правую половину |
| in | `fifo_full_i` | 1 | «в FIFO нет места в этом такте»; core передаёт `full && !pop` |
| out | `fetch_req_o` | 1 | запрос чтения слова |
| out | `fetch_addr_o` | 15 | `K` |
| in | `fetch_ready_i` | 1 | memory accepted |
| in | `fetch_data_i` | 48 | прочитанное слово |
| in | `fetch_fault_i` | 1 | fault tag для этой записи |
| out | `fifo_push_o` | 1 | `fetch_req_o && fetch_ready_i` |
| out | `fifo_entry_o` | 65 | `{fetch_data_i, pc_k_q, pc_h_q, fetch_fault_i}` |
| in | `invalidate_valid_i`, `invalidate_addr_i` | 1/15 | вход от MEM-WB |
| out | `fifo_invalidate_valid_o`, `fifo_invalidate_addr_o` | 1/15 | pass-through в FIFO |
| out | `if_pc_k_o`, `if_pc_h_o` | 15/1 | спекулятивный PC |
| out | `stalled_o` | 1 | FIFO полон или memory не ready |

Приоритеты обновления PC: `rst` > `boot_load_i` > `redirect_i` >
`ext_skip_half_i` > успешный fetch handshake. Обычный fetch: при `H=0`
отдать `{K,0}` и перейти в `{K,1}`; при `H=1` отдать `{K,1}` и перейти в
`{K+1,0}`. Одно и то же слово при двух половинах читается дважды — это
простая модель M1; переиспользование правой половины оставлено M2.

`ext_skip_half_i` при `H=1` переводит PC в `{K+1,0}`; при `H=0` ничего не
меняет, потому что следующий fetch уже идёт из следующего слова. Если
левый extracode уже выдан дальше по конвейеру, M2/M3 обязаны подать
redirect/правильный PC, а не полагаться на текущий спекулятивный PC.

`flush_i` не меняет PC; реальный restart делается через `redirect_i` или
`flush_all_i` в `besm6_core_pipe`. Fetch fault не останавливает IF: fault
прикрепляется к entry, решение принимает commit (M2/M3).

### 2.3. `besm6_pipe_hazard`

Комбинационный модуль, 0 FF. Кодировка forward-select:

```text
2'd0 = FWD_NONE  — читать besm6_arch_regs
2'd1 = FWD_EX    — younger EX
2'd2 = FWD_WB    — MEM-WB
```

Входы:

| Группа | Сигналы |
|---|---|
| valids | `id_valid_i`, `ex_valid_i`, `wb_valid_i` |
| EX destinations | `ex_we_a/y/r/c_i`, `ex_we_m_i`, `ex_m_idx_i[3:0]`, `ex_we_m_b_i`, `ex_m_b_idx_i[3:0]`, `ex_is_load_i` |
| WB destinations | `wb_we_a/y/r/c_i`, `wb_we_m_i`, `wb_m_idx_i[3:0]`, `wb_we_m_b_i`, `wb_m_b_idx_i[3:0]` |
| ID sources | `id_use_a/y/r/c_i`, `id_m0_use_i`, `id_m0_idx_i[3:0]`, `id_m1_use_i`, `id_m1_idx_i[3:0]` |
| control | `branch_i`, `ext_stall_i`, `commit_flush_i` |

Выходы: `fwd_a_o`, `fwd_y_o`, `fwd_r_o`, `fwd_c_o`, `fwd_m0_o`,
`fwd_m1_o` (по 2 бита), `stall_id_o`, `stall_if_o`, `flush_if_id_o`,
`flush_id_ex_o`, `flush_ex_wb_o`.

Правила (план §4):

- RAW: приоритет EX над WB. Если EX пишет тот же регистр, но его результат
  ещё не готов (`ex_is_load_i=1`), ID **не** получает более старое значение
  из WB, а stall'ится на один такт;
- C/ApplyC финальны только на commit: EX никогда не forward'ит C. Запись C
  в EX даёт один stall, запись C в WB forward'ится как `FWD_WB`;
- M: сравниваются оба EX-порта и оба WB-порта (STI пишет два M-регистра);
  M0 не пишется и не forward'ится;
- `branch_i` — taken branch/vector, разрешённый в EX. Сам branch находится
  в ID/EX и должен дойти до MEM-WB, поэтому сбрасывается только IF/ID
  (younger ID); FIFO очищает core. Это соответствует плану §6, где branch
  коммитится на MEM-WB;
- `commit_flush_i` — interrupt/fault/clear на MEM-WB: сбрасываются IF/ID,
  ID/EX и EX/MEM-WB;
- `ext_stall_i` — extracode boundary busy: `stall_id_o=stall_if_o=1`, без
  flush; состояние не теряется;
- приоритет: `commit_flush_i` > `branch_i` > `ext_stall_i` > load-use;
- disabled/empty producer не даёт ни ложного forward, ни ложного stall.

M2 расширит `ex_is_load_i` до per-destination readiness (A при
`AS_MEMORY`, R при `XTR`, FPU/extracode), не меняя остальные порты.

### 2.4. `besm6_core_pipe` (skeleton)

Стадии и регистры:

```text
IF -> IF/ID -> ID -> ID/EX -> EX -> EX/MEM-WB -> MEM-WB
```

IF/ID-поля (план §3.1): `if_id_valid`, `if_id_w[23:0]`, `if_id_k[14:0]`,
`if_id_h`, `if_id_word_addr[14:0]`, `if_id_word_valid`,
`if_id_fetch_fault`, `if_id_pred_next_k/h`.

`if_id_w` — выбранная половина:
`h ? word[23:0] : word[47:24]`. `if_id_word_addr = K` (адрес слова),
`if_id_word_valid` совпадает с valid записи. `pred_next` — необязательное
поле плана: `{K,H}`, которое получится после этой половины.

ID/EX и EX/MEM-WB в M1 несут только `valid`, `w[23:0]`, `k[14:0]`, `h`,
`fetch_fault`. Все поля `id_ex_d_*`, `ea`, `selected_m`, `a/y/r/c`,
`ex_mem_*` — TODO M2/M3; они перечислены в плане §3.2–3.3 и будут
добавлены без изменения имён стадий.

Интерфейс верхнего уровня: `clk/rst`, `boot_load_i/boot_k_i/boot_h_i`,
`flush_all_i`, `redirect_i/redirect_k_i/redirect_h_i`, `ext_skip_half_i`,
fetch-порт `fetch_req_o/fetch_addr_o/fetch_ready_i/fetch_data_i/
fetch_fault_i`, инвалидация `invalidate_valid_i/invalidate_addr_i`,
трассировка `if_pc_*`, `if_id_*`, `id_ex_*`, `ex_wb_*`, FIFO status,
hazard/flush и forward-selects.

`flush_all_i` очищает FIFO и все три stage-регистра; `redirect_i` и
`ext_skip_half_i` очищают FIFO и IF/ID, но не ID/EX (branch/extracode
должны дойти до commit). `fifo_pop` не выдаётся при stall/flush; при
одновременных push и pop FIFO держит steady-state.

Hazard-инстанс в skeleton подключён, но ID source и EX/WB destination
порты пока tied-off (нет decoder'а), поэтому в smoke-тесте он не stall'ит
и не forward'ит. Это отмечено в коде как `TODO(M2)`/`TODO(M3)`.

## 3. Что оставлено M2/M3

- **M2 (ID/EX):** `besm6_decoder` для `W`; `ea_field`, `reg_field`,
  `c_applied_addr`, `besm6_address_unit`; чтение A/Y/R/C/M; mux'ы
  forwarding по `fwd_*`; ALU/FPU; load issue; branch resolve и
  `redirect_i`; реальные `id_use_*`/`id_m*_idx`; per-destination EX ready.
- **M3 (MEM-WB):** `besm6_pipe_ctrl.sv` (новый файл, пока не создан);
  единственный commit в `besm6_arch_regs` (`fetch_capture_i` + `retire_i`);
  store queue; второй M-порт STI; точный `retired_o`; branch/H/
  `ext_skip_half` на commit; IRQ/debug/fault/STOP; self-modifying
  store-to-fetch flush/refetch.
- **M2 lockstep:** реальный `sv/tb/besm6_core_pipe_lockstep_tb.sv` с
  golden `besm6_core`, общей памятью, буфером снимков по retired и
  negative control. `tools/pipeline_lockstep_compare.py` даёт для этого
  API (`CoreSnapshot`, `MemoryWrite`, `LockstepComparator`,
  `compare_core_state`) и CLI, но сам TB ещё не построен.
- **Подключение:** только после M3/M4 добавить новые файлы в
  `sv/rtl/besm6_rtl.f`, SoC и CI. В M1 они намеренно не подключены.

## 4. Покрытие unit-теста

`sv/tb/besm6_pipe_units_tb.sv` печатает PASS/FAIL на каждую проверку,
всего **73 проверки**, и финальную строку `PIPE_UNITS_TB PASS`.

FIFO:

- reset/empty/count, push, заполнение до full, push при full игнорируется;
- pop, одновременные push+pop (в том числе на полной очереди);
- flush, инвалидация по адресу, сохранение порядка, miss, одновременная
  инвалидация и push;
- depth 8: заполнение, full, pop.

IF:

- boot PC; последовательные fetch с H=0/H=1 и переходом K;
- redirect (подавление fetch, загрузка target), redirect приоритетнее
  ext_skip;
- `ext_skip_half` при H=1 (K+1,H=0) и при H=0 (no-op);
- stall при FIFO full и при memory not ready, снятие stall;
- fetch fault tag; flush; pass-through инвалидации.

Hazard:

- RAW A из EX, Y из WB, приоритет EX над WB;
- load-use stall для A и M-индекса, отсутствие ложного stall;
- M forwarding с обоих EX-портов и с WB secondary, M0, несовпадение
  индекса, запрет подстановки старого WB при load в EX;
- R из EX; C только из WB и commit-time stall для C из EX;
- branch flush только IF/ID; commit flush всех стадий; extracode freeze;
  приоритет commit flush; disabled ID.

`core_pipe` smoke: заполнение IF/ID/ID/EX/EX-MEM-WB, отсутствие X,
порядок PC, redirect + refetch, `flush_all` и повторное заполнение.

## 5. Результаты проверки

### 5.1. Icarus Verilog

Команды (PowerShell, OSS CAD Suite в `%TEMP%\opencode\oss-cad\oss-cad-suite`):

```powershell
$suite = "$env:TEMP\opencode\oss-cad\oss-cad-suite"
$env:PATH = "$suite\bin;$suite\lib;$env:PATH"
iverilog -g2012 -s besm6_pipe_units_tb `
  -o "$env:TEMP\pipe_units.vvp" `
  sv/rtl/besm6_fetch_fifo.sv sv/rtl/besm6_pipe_if.sv `
  sv/rtl/besm6_pipe_hazard.sv sv/rtl/besm6_core_pipe.sv `
  sv/tb/besm6_pipe_units_tb.sv
vvp "$env:TEMP\pipe_units.vvp"
```

Итог: `PIPE_UNITS_TB PASS`, 73 PASS, 0 FAIL.

Unit-тесты:

```powershell
python -X utf8 -m unittest -v `
  tests.test_besm6_pipeline_units tests.test_pipeline_lockstep_compare
```

Итог: 7 тестов OK, ~0.6 с. Полный unittest-suite не запускался
(media находится в работе у другого агента).

### 5.2. Verilator

```powershell
$env:VERILATOR_ROOT = "$suite\share\verilator"
verilator_bin.exe --lint-only -Wall -Wno-fatal `
  --top-module besm6_core_pipe `
  sv/rtl/besm6_fetch_fifo.sv sv/rtl/besm6_pipe_if.sv `
  sv/rtl/besm6_pipe_hazard.sv sv/rtl/besm6_core_pipe.sv
```

Итог: **0 warnings**. Новые модули self-contained и не включают
`besm6_pkg.sv`; поэтому в lint не попадают старые warning'и пакета/FPU.
Реальные width/index/latch-замечания исправлены в коде, blanket-suppress
не применялся.

### 5.3. Yosys generic `synth` + `check` + `stat -top`

```powershell
yosys -p "read_verilog -sv sv/rtl/besm6_fetch_fifo.sv `
  sv/rtl/besm6_pipe_if.sv sv/rtl/besm6_pipe_hazard.sv `
  sv/rtl/besm6_core_pipe.sv; `
  synth -top <module>; check; stat -top <module>"
```

| Модуль | Cells | FF | `check` problems |
|---|---:|---:|---:|
| `besm6_fetch_fifo` (depth 4) | 1504 | 263 | 0 |
| `besm6_pipe_if` | 120 | 16 | 0 |
| `besm6_pipe_hazard` | 148 | 0 | 0 |
| `besm6_core_pipe` (включая submodules) | 1964 | 405 | 0 |

FF для FIFO: 4×65 entry + 3 count = 263. FF для IF: 15 K + 1 H = 16.
FF для `core_pipe`: FIFO 263 + IF 16 + три stage-регистра по 42 бита =
405. Это **структурные** числа generic-синтеза, не area и не fmax; STA не
выполнялась.

## 6. M0 lockstep skeleton

`tools/pipeline_lockstep_compare.py`:

- `CoreSnapshot.from_mapping` принимает как нормализованные имена, так и
  выходы существующего ядра (`k_o`, `a_o`, `m_flat_o`, ...); `m_flat_o`
  разбирается как M1..M15 по 15 бит, M0=0;
- `MemoryWrite` и `diff_memory_traces` сравнивают записи памяти в порядке
  commit, а не в порядке появления на шине;
- `LockstepComparator.observe` сравнивает только одинаковый `retired`,
  буферизует golden-снимки и умеет ждать более медленный candidate;
- CLI:

```powershell
python -X utf8 tools/pipeline_lockstep_compare.py `
  --golden golden.json --candidate candidate.json
```

печатает `PIPELINE_LOCKSTEP PASS` или diff'ы + `PIPELINE_LOCKSTEP FAIL`.

Тест `tests/test_pipeline_lockstep_compare.py` сравнивает state существующего
ядра сам с собой (PASS), ломает A/M5/K и проверяет, что сравнение и
`LockstepComparator` отклоняют подмену, проверяет memory trace и CLI
PASS/FAIL. Это negative control для будущего M2 lockstep; полноценный
lockstep TB не строился.

## 7. Что M2 должен подключить

1. `besm6_decoder` в ID, `besm6_address_unit`, чтение A/Y/R/C/M и mux'ы
   forwarding по `fwd_a/y/r/c/m0/m1`.
2. ALU/FPU в EX, выдачу load по `ea`, хранение store-data; branch resolve
   и подачу `redirect_i/redirect_k_i/redirect_h_i`.
3. Реальные `ex_we_*`, `ex_m_idx`, `ex_is_load_i`; `wb_we_*` появятся в M3
   вместе с commit.
4. `besm6_arch_regs` только на MEM-WB с `fetch_capture_i=retire_i=1` и
   полями коммитящейся инструкции; `retired_o`; trap/halted.
5. `besm6_pipe_ctrl.sv` для MEM-WB, store queue, второго M-порта STI,
   branch/H/ext_skip_half на commit, IRQ/debug/fault/STOP.
6. Store-to-fetch: при commit-store инвалидировать FIFO; если адрес
   совпал с уже выданной younger-инструкцией — flush и refetch.
7. Lockstep TB и общий буфер снимков на базе
   `tools/pipeline_lockstep_compare.py`; negative control обязателен.
8. Только после этого — filelist/SoC/CI и полный regression.
