# План 4-стадийного конвейера ядра БЭСМ-6

Дата: 02.12.2026. Базовая точка: `2269567`. Документ описывает **только
план**; RTL в этой задаче не менялся. Все числа CPI и fmax ниже — **оценки
модели**, а не STA, не синтез и не измерение на плате. Измеренная база
(4.11–4.37 CPI) взята из уже выполненных прогонов, а не из нового замера.

Рабочее дерево грязное: другие агенты правят media, formal и Phase 1
microcode. Эти файлы не трогаются. Новые файлы этой задачи:

- `docs/pipeline-plan.md` (этот документ);
- `tools/pipeline_cpi_model.py`;
- `tests/test_pipeline_cpi_model.py`.

Никакого коммита нет.

## 1. Почему сейчас CPI ≈ 4.2

Текущее управление — явная четырёхфазная машина
`RPK -> PVR -> SPOP -> IZOP -> RETIRE` (`sv/rtl/besm6_control.sv`,
`besm6_pkg::ST_IDLE/ST_PREPARED/ST_ACTIVE/ST_COMPLETE`). Минимум — один такт
на фазу, то есть **4 такта на инструкцию**, даже если инструкция не читает
память и не ждёт внешний сервис.

| Фаза | Что происходит | Ключевые сигналы | Минимум |
|---|---|---|---:|
| RPK | Выбор половины слова по `H`, выдача `K` на fetch, декодирование | `rpk_o`, `fetch_half`, `h_o`, `fetch_data_i` | 1 такт |
| PVR | Захват `W`, сдвиг `K/H`, захват `ea`/`reg` | `pvr_o`, `u_regs.fetch_capture_i`, `w_q` | 1 такт |
| SPOP | Чтение операнда из памяти, адрес уже сформирован | `spop_o`, `spop_ready = mem_ready \|\| !d_operand_read` | 1 такт + ожидание `mem_ready` |
| IZOP | Выполнение ALU/FPU, stack-формы, extracode-граница, запись | `izop_o`, `op_done`, `ext_busy`, `mx_q` | 1 такт + память/extracode |
| RETIRE | Публикация A/Y/R/C/M/K/H, branch/IRQ/debug/intercept, `retired_o++` | `retire_o`, `a_next`, `branch_take_final`, `u_regs` | 1 такт |

Почему получается не ровно 4.0:

- `SPOP` ждёт `mem_ready`; при задержке внешней памяти/контроллера это
  добавляет такты.
- `IZOP` ждёт `mem_ready` для store и `op_done` для двухшаговых stack-форм
  (`STX/XTS/ITS/STI`, счётчик `mx_q`, пауза `mem_step_gap_q`). Две транзакции
  дают лишний такт и больше.
- `ext_busy_i` удерживает `IZOP` до завершения extracode-границы; hosted
  сервис может отвечать много тактов.
- `completion_held_i` и `fault_i` удерживают завершение.
- Ветвление само по себе не добавляет фазу: `branch_take_final` применяется
  на RETIRE, и следующий RPK уже читает цель. Но оно не экономит 4 фазы.

Отсюда измеренные 4.11 (Dhrystone `NUMBER=10`: 7 018 051 retired /
28 843 429 тактов), 4.37 (BEMSH), 4.25 (`assem`), 4.32 (`b/hello`). Это
**4 обязательные фазы плюс 0.11–0.37 такта ожиданий** в среднем. То есть
главный резерв — не «убрать редкий stall», а перестать тратить 4 такта на
каждую инструкцию.

Важно: слово содержит две 24-битные половины, но текущая машина всё равно
тратит по 4 фазы на каждую половину. Повторное использование слова даёт
экономию только в конвейере (две инструкции из одного fetch-слова).

На уровне ядра fetch сейчас отделён от data: `fetch_valid_i/fetch_data_i`
против `besm6_memory_if`/`ext_mem_*`. На уровне SoC
`besm6_mem_controller` мультиплексирует fetch и data на **один** SRAM-порт
(32K × 48, 15-битный word address), с 8-записным store-queue и
store-to-load forwarding. План ниже сохраняет этот порт и добавляет
fetch-FIFO в ядре.

## 2. Фиксированный 4-стадийный конвейер

Принято: **IF / ID / EX / MEM-WB**. Это единственный рекомендуемый вариант.
5-стадийный вариант — только будущая заметка в конце раздела, не
рекомендация.

### 2.1. Содержимое стадий

| Стадия | Прошлые фазы | Работа | Выходные регистры |
|---|---|---|---|
| **IF** | RPK (fetch) | Спекулятивный fetch по `if_pc_k/if_pc_h`; выбор половины по `H`; проверка fetch-watchpoint; заполнение очереди/FIFO; последовательное или перенаправленное обновление fetch-PC | `if_id_valid`, `if_id_w[23:0]`, `if_id_k[14:0]`, `if_id_h`, `if_id_word_addr`, `if_id_word_valid` |
| **ID** | PVR + адресная часть SPOP | Декодирование `W`; чтение A/Y/R/C/M; `c_applied_addr = ea_field + (ApplyC ? C : 0)`; `besm6_address_unit`; предварительное условие ветвления; hazard/forwarding; выбор источника | `id_ex_*`: управляющие сигналы декодера, операнды, `ea`, `selected_m`, `m_reg_val`, `m_target_val`, `k/h` инструкции |
| **EX** | SPOP (чтение) + ранний IZOP | Для load/operand-read — выдача data-read по `ea`; для store — удержание адреса и данных; ALU/FPU для регистровых источников; разрешение ветвления и target; старт micro-sequence stack-форм; запрос extracode-границы (но не commit) | `ex_mem_*`: финальные операнды/результаты, адрес, store-data, управления записью, branch decision, extracode intent, micro-step |
| **MEM-WB** | IZOP (завершение) + RETIRE | Захват ответа памяти; второй цикл для «холодного» load/stack-формы; финальный ALU/FPU для memory-операнда; extracode wait/done; приоритет debug/fault/interrupt; **единственная** запись архитектурного состояния и `retired_o++`; redirect fetch-PC | В `besm6_arch_regs`; store queue; fetch redirect/flush |

Ключевое решение по памяти: **load выдаётся в EX, данные захватываются на
границе EX/MEM-WB, а ALU/FPU и commit используют MEM-WB**. Для
memory-операнда (например, `A+X M`) это означает два цикла MEM-WB: захват
данных и публикация. В модели это учтено как `load_use_penalty = 1` на каждый
load. Для регистровых инструкций MEM-WB — один цикл. Это честнее, чем
обещать «любой load за один такт» на синхронной SRAM.

Store не выпускается в спекулятивную память: на MEM-WB старый по программе
инструкция попадает в 8-записный store-queue контроллера. Если очередь
полна, commit стора удерживается (backpressure), но younger-инструкции всё
равно не могут обогнать его.

### 2.2. Переиспользование `besm6_arch_regs`

`besm6_arch_regs` имеет **один** RETIRE-порт записи A/Y/R/C/M и **второй**
M-порт для `STI` (`m_write_i/m_write_addr_i` и
`m_write_b_i/m_write_addr_b_i`). В конвейере он остаётся единственным
владельцем архитектурного состояния. Меняется только момент:

- `fetch_capture_i` больше не подаётся на RPK. Он подаётся **на MEM-WB
  вместе с `retire_i`**, с полями именно коммитящейся инструкции
  (`w_i`, `ea_field_i`, `reg_i`).
- Внутри `besm6_arch_regs` `k_sequential = h_o ? k_o+1 : k_o`, затем
  `branch_take_i`/`ext_skip_half_i` перекрывают последовательный сдвиг. Это
  ровно текущая семантика; при переносе на commit она сохраняется.
- Спекулятивный fetch-PC (`if_pc_k/if_pc_h`) — **новый** регистр в новом
  ядре, не в `besm6_arch_regs`. Он не является архитектурным K/H и при
  flush просто перезагружается из цели/вектора/`cont`.

Такой подход не требует править существующие файлы и сохраняет
`retired_o` как точную границу «инструкция стала архитектурной».

### 2.3. Почему не 5 стадий (только будущая заметка)

5-стадийный `IF/ID/EX/MEM/WB` дал бы более равномерные пути, но для этой
машины сейчас плох: больше forwarding/bypass, branch penalty обычно 2,
load-use — 2, а память и так является узким местом. Разделение MEM и WB
имеет смысл только после STA, если именно memory-mux/register-file путь
станет критическим. Тогда это отдельный эксперимент с
`branch_penalty=2`, `load_use_penalty=2` в модели, а не текущая
рекомендация. Без STA утверждать, что 5 стадий дадут больший fmax, нельзя.

## 3. Содержимое pipeline-регистров

Ниже — concrete-поля, привязанные к существующим сигналам. Имена `*_q` —
новые регистры; имена без `_q` — существующие сигналы, которые входят в
соответствующий регистр.

### 3.1. IF/ID

| Поле | Ширина | Источник/смысл |
|---|---:|---|
| `if_id_valid` | 1 | Есть валидная инструкция |
| `if_id_w` | 24 | Выбранная половина: `h ? fetch_data_i[23:0] : fetch_data_i[47:24]` |
| `if_id_k` | 15 | K этой инструкции (для branch-link `MS_PC`, debug watch, commit) |
| `if_id_h` | 1 | H этой инструкции (левая/правая половина) |
| `if_id_word_addr` | 15 | Адрес слова, из которого взята половина (self-modifying invalidation) |
| `if_id_word_valid` | 1 | Слово было реально прочитано, а не восстановлено из очереди |
| `if_id_fetch_fault` | 1 | MMU/fetch fault, привязанный к этой инструкции |
| `if_id_pred_next_k/h` | 16 | Необязательно: спекулятивный следующий PC для проверки/отладки |

### 3.2. ID/EX

| Поле | Ширина | Источник/смысл |
|---|---:|---|
| `id_ex_valid` | 1 | Валидная инструкция |
| `id_ex_w` | 24 | `W` (сырая половина) |
| `id_ex_k`, `id_ex_h` | 15+1 | Адрес инструкции |
| `id_ex_ea_field` | 15 | `ea_field = address_of(W)` |
| `id_ex_reg_field` | 4 | `W[23:20]` |
| `id_ex_ea` | 15 | `effective_addr_o` из `besm6_address_unit` |
| `id_ex_c_applied_addr` | 15 | `ea_field + (apply_c ? c_o : 0)` |
| `id_ex_selected_m` | 15 | `selected_m` (M[reg], M0=0) |
| `id_ex_m_reg_val` | 15 | `m_read[reg_field]` |
| `id_ex_m_target_val` | 15 | `m_read[target_index]` для `MS_M_TARGET/MS_M_PLUS_M` |
| `id_ex_a`, `id_ex_y` | 48+48 | Прочитанные A/Y (с forwarding) |
| `id_ex_r` | 6 | R (с forwarding) |
| `id_ex_c` | 15 | C/M16 (с forwarding) |
| `id_ex_apply_c` | 1 | ApplyC этой инструкции |
| `id_ex_d_*` | — | Все управления декодера: `d_valid`, `d_unsupported`, `d_trap`, `d_halted`, `d_privileged`, `d_extracode`, `d_write_memory`, `d_write_a/y/r/m/c`, `d_m_target_from_eff/field`, `d_branch`, `d_operand_read`, `d_mem_first_write`, `d_mem_read`, `d_read_addr_sel`, `d_first_addr_sel`, `d_m15_dec/inc`, `d_stack_load`, `d_write_m_extra`, `d_fp_active`, `d_fp_op`, `d_alu_op`, `d_rmode`, `d_a_source`, `d_m_source`, `d_y_source`, `d_branch_source` |
| `id_ex_sup_ret_instr` | 1 | `IJ` в supervisor-контексте; не формирует EA/операнд |
| `id_ex_ext_skip_half` | 1 | `d_extracode && h` — левая половина съедает слово |
| `id_ex_dbg_hold_apply_c` | 1 | E67 сохраняет C/ApplyC |
| `id_ex_branch_take` | 1 | Предварительное условие (A/R/selected_m), уточняется в EX |
| `id_ex_branch_addr` | 15 | `BS_EFFECTIVE`/`BS_FIELD`; для `BS_MEMORY` будет готово только в MEM-WB |
| `id_ex_ext_intent` | 1 | Инструкция является extracode и должна запросить границу в MEM-WB |

### 3.3. EX/MEM-WB

| Поле | Ширина | Источник/смысл |
|---|---:|---|
| `ex_mem_valid` | 1 | Валидная инструкция |
| `ex_mem_w`, `ex_mem_k`, `ex_mem_h`, `ex_mem_reg` | 24+15+1+4 | Для commit в `besm6_arch_regs` |
| `ex_mem_opcode` | 7 | Для commit/исключений/extracode |
| `ex_mem_ea` | 15 | Адрес data-транзакции |
| `ex_mem_a_next`, `ex_mem_y_next`, `ex_mem_r_next`, `ex_mem_c_next` | 48+48+6+15 | Итоговые значения (или выбранный источник) |
| `ex_mem_m_next`, `ex_mem_m_write_addr`, `ex_mem_m_write_en` | 15+4+1 | Основной M-порт |
| `ex_mem_m_next_b`, `ex_mem_m_write_addr_b`, `ex_mem_m_write_b_en` | 15+4+1 | Второй M-порт `STI` |
| `ex_mem_write_a/y/r/m/c` | 5 | Разрешения публикации |
| `ex_mem_write_memory` | 1 | Store intent |
| `ex_mem_store_data` | 48 | `A` этой инструкции (с forwarding), а не «текущий A» |
| `ex_mem_mem_steps`, `ex_mem_mx` | 2+2 | Micro-sequence stack-форм |
| `ex_mem_mem_first_write`, `ex_mem_mem_read`, `ex_mem_read_addr_sel`, `ex_mem_first_addr_sel` | — | Двухшаговые формы |
| `ex_mem_branch_take`, `ex_mem_branch_addr`, `ex_mem_bs_memory` | 1+15+1 | Ветвление; `BS_MEMORY` разрешается в MEM-WB |
| `ex_mem_ext_branch`, `ex_mem_ext_vector_valid`, `ex_mem_ext_vector_addr` | 1+1+9 | Вектор гостя/extracode |
| `ex_mem_ext_skip_half` | 1 | K+1,H=0 после левого extracode |
| `ex_mem_intercept_take` | 1 | Арифметический intercept |
| `ex_mem_dbg_abort`, `ex_mem_dbg_abort_addr` | 1+15 | Debug-watch abort |
| `ex_mem_irq_take`, `ex_mem_irq_vector` | 1+9 | IRQ entry на commit |
| `ex_mem_sup_ext_entry`, `ex_mem_sup_ret_take`, `ex_mem_sup_ret_reg` | 1+1+4 | Supervisor ABI |
| `ex_mem_extracode`, `ex_mem_ext_opcode`, `ex_mem_ext_ea`, `ex_mem_ext_m14`, `ex_mem_ext_a` | 1+7+15+15+48 | Extracode-граница |
| `ex_mem_halted`, `ex_mem_trap`, `ex_mem_unsupported`, `ex_mem_fault` | 4 | Терминальные/исключительные признаки |
| `ex_mem_load_data`, `ex_mem_load_valid` | 48+1 | Ответ памяти, захваченный на границе EX/MEM-WB |

## 4. Forwarding и hazard matrix

Архитектурная запись — **только** на MEM-WB (RETIRE). В `besm6_arch_regs`
один основной порт A/Y/R/C/M и второй M-порт для `STI`; переименования
регистров нет. Поэтому:

- RAW разрешается forwarding'ом из EX (если значение финально в EX) или из
  MEM-WB (всегда финально), иначе stall.
- WAW не создаёт отдельного stall: инструкции выдаются и коммитятся
  по порядку, но hazard unit обязан выбирать **самого младшего из более
  старых** производителей. Если этот производитель ещё не готов (load,
  extracode), нужен stall, а не подстановка более старого значения.
- Любое спекулятивное forwarding безопасно только потому, что при
  branch/fault/debug/interrupt младшие инструкции всё равно сбрасываются.
  Нельзя коммитить младшую инструкцию раньше старшей.

| Регистр/состояние | Производитель | Потребитель | EX→ID | WB→ID | Действие и цена |
|---|---|---|---|---|---|
| **A** | `d_write_a`/`ext_a_we`; `a_next` из ALU/FPU/`AS_MEMORY`/`AS_INDEX_M`/`AS_Y`/`AS_R`/`AS_M_EA`/extracode | ALU `a_i`, FPU `acc`, branch `UZA/U1A`, `YS_A`/`AS_A_HOLD`, store data, `MS_A_LOW` | Только если `a_next` финален в EX: ALU/FPU/`AS_INDEX_M`/`AS_R`/`AS_A_HOLD`/`AS_M_EA`. Для `AS_MEMORY` — нет | Да, включая load и extracode | Forward youngest-ready; иначе 1 bubble. Для store-data нужен A именно этой инструкции |
| **Y** | `d_write_y`; `YS_ALU/YS_A/YS_ZERO/YS_FPU` | `fpu_exec(..., prev_y = y_o)`, `AS_Y`, `YTA` | Да для ALU/A/ZERO/FPU | Да | 1 bubble только если производитель — load/extracode |
| **R** | `d_write_r`, `ext_r_we`; `r_next` из `XTR/NTR/RS_*` | branch `UZA/U1A`, `fpu_r`, `AS_R`, режим | Да, кроме `XTR` (нужен load) и extracode R | Да | `XTR`/extracode → 1 bubble |
| **C / M16 / ApplyC** | `c_write_en` (UTC/WTC), intercept/IRQ/sup-ret; `apply_c_o` на commit | `c_applied_addr`, address unit, branch target `BS_FIELD` | Нет: C/ApplyC финальны только на commit | Да, но `apply_c` — commit-time | UTC/WTC → следующая EA-инструкция: 1 bubble, если нужен C/ApplyC. E67 `dbg_hold_apply_c` не потребляет ApplyC |
| **K/H** | `besm6_arch_regs` на commit; branch/IRQ/debug/intercept | `if_pc`, `MS_PC` (VJM), branch-link, debug watch | Нет | Нет | Отдельный спекулятивный `if_pc`; redirect из EX, commit из MEM-WB. RAW на K/H нет, кроме собственного `MS_PC` |
| **M1..M15** | `m_write_i/m_write_addr_i` + `m_write_b_i/m_write_addr_b_i` (STI) | address unit `selected_m`, `m_reg_val`, `m_target_val`, `MS_*` | Да, если `m_next` финален в EX | Да, оба порта | Динамический индекс: сравнить `m_write_addr`/`_b` с требуемым индексом. Если производитель не готов — stall |
| **M0** | Нет storage | address unit | — | — | Всегда готовый ноль; никогда не писать/не forward'ить |
| **M14** | `ext_m14_we` (extracode) | последующая инструкция/extracode | Нет | Да, на commit | Extracode drain; 1+ такт |
| **WAW A/Y/R/C/M** | Две и более in-flight инструкции | любая младшая | — | — | Не hazard при in-order issue/commit; приоритет по возрасту, stall если младший производитель не готов |
| **Load-use** | Load/operand-read в EX/MEM-WB | следующий потребитель в ID/EX | — | Да, из MEM-WB | 1 bubble; модель `load_use_penalty=1` |
| **Branch/redirect** | Branch в EX | IF/ID/EX младшие | — | — | Flush IF/ID (и EX, если branch разрешён позже); redirect `if_pc`; penalty 1–2 |
| **H-half / `ext_skip_half`** | Fetch/commit | очередь, IF/ID | — | — | На redirect очередь очищается; левый extracode инвалидирует правую половину и ставит K+1,H=0 |
| **Store-to-fetch** | Store на MEM-WB | fetch-FIFO/IF/ID/EX младшие | — | — | Инвалидировать совпавшие FIFO-записи; если адрес совпал с младшей уже выданной инструкцией — flush и refetch |
| **Interrupt** | `irq_pending_q` | commit | — | — | Только на MEM-WB старшей; flush младших; сохранить K/H/ApplyC/M23/M27 |
| **Debug watch** | fetch hit в IF; mem hit в EX/MEM-WB | инструкция и младшие | — | — | Fetch-hit — только левая половина (`!h`); mem-hit — до транзакции; abort без retire, redirect `cont` |
| **MMU fetch/data fault** | `fault_i`, `page_fault_o`, `data_error_o` | commit | — | — | Точная исключительная ситуация на старшей; младшие flush; без частичной записи |
| **Zero-operand** | EA==0 | load/store | — | — | Load возвращает 0 без data-транзакции; store отбрасывается; commit всё равно происходит |
| **STOP/halt** | `d_halted`/`ext_halt` | fetch/commit | — | — | STOP коммитится, `halted_q=1`, младшие flush, fetch остановлен |

Детали, которые легко потерять:

- **A почти всегда пишется.** Поэтому нельзя делать «forward из EX всегда»:
  нужно знать, финален ли `a_next` в EX. Для `AS_MEMORY` (XTA и подобные)
  значение появляется только на MEM-WB.
- **STI** пишет два M-регистра на одном commit. Hazard unit должен
  проверять оба порта; вторичный порт не пишет M15 (`sti_target15`
  обрабатывается основным портом).
- **M-индекс зависит от EA/C.** `m_target_val` использует
  `effective_addr_o[3:0]` или `c_applied_addr[3:0]`, а EA зависит от
  `selected_m` и C. Поэтому hazard «M-индекс» — это не только `reg_field`,
  но и динамический индекс; при неготовом производителе нужен stall.
- **`BS_MEMORY`** (branch-to-memory) в текущем декодере не порождается, но
  путь оставлен. Если он появится, branch разрешается только в MEM-WB,
  penalty 2.
- **`VJM`/`VLM`** сохраняют `K + (H ? 1 : 0)`; в конвейере K/H этой
  инструкции берутся из IF/ID, а не из текущего архитектурного K/H.
- **`ApplyC`** — не обычный регистр: он потребляется следующей инструкцией
  и меняется на commit с учётом intercept/IRQ/E67. Forward'ить его из EX
  нельзя.

## 5. Арбитраж памяти на одном порту

### 5.1. База

`besm6_mem_controller` уже имеет:

- 32K × 48 слов, 15-битный адрес;
- один SRAM-порт (`mem_req_o/mem_ready_i/mem_rdata_i`);
- отдельные fetch/data порты на входе контроллера;
- 8-записный posted-write queue;
- store-to-load forwarding (новее значение);
- в idle **fetch имеет приоритет** над data-read и drain;
- page/protection/refresh hooks (`page_fault_o`, `write_error_o`,
  `refresh_busy_i`).

План: оставить контроллер, но изменить политику в ядре и добавить
fetch-FIFO. Текущий безусловный приоритет fetch хорош только при пустом или
почти пустом FIFO; при заполненном FIFO он может задерживать data-read и
создавать лишние load-use bubbles.

### 5.2. Рекомендуемая политика

- **Глубина fetch-FIFO: 4 слова** (минимум 2, максимум 8). Запись:
  `{valid, addr[14:0], word[47:0]}`. 4 записи ≈ 256 бит состояния, дёшево.
- Refill: по одному слову за свободный порт-цикл; low-water = 1,
  high-water = `depth-1`. Если FIFO пуст/на low-water, fetch получает
  приоритет, чтобы не было underrun.
- Приоритеты (после завершения уже начатого SRAM-цикла, без preemption):
  1. data-read (load/operand), потому что его stall — прямой bubble;
  2. store enqueue на commit (в очередь; если очередь полна — backpressure
     commit, не потеря);
  3. fetch, если FIFO ≤ low-water;
  4. fetch, если FIFO не полон и нет data;
  5. drain store-queue (самый низкий, но с anti-starvation: если очередь
     заполнена, drain обязателен).
- На redirect/branch flush FIFO очищается (проще и безопаснее, чем
  сохранять «похоже последовательные» записи). Refill начинается с цели.
- На store commit сравнить адрес со всеми FIFO-записями; совпавшие
  инвалидировать. Если адрес совпал с already-issued младшей инструкцией
  (IF/ID/EX), её тоже flush и refetch. Это обязательное условие для
  self-modifying code; текущий контроллер умеет store-to-load forwarding,
  но **не** store-to-fetch.
- **Store/RMW:** обычный store БЭСМ-6 — полное 48-битное слово
  (`mem_be=6'h3F`), архитектурного read-modify-write нет. «Два доступа»
  возникают у stack-форм (`STX/XTS/ITS/STI`: запись + чтение) и у любого
  SRAM-макроса, который реализует RMW. Такие формы занимают два цикла
  MEM-WB и два порт-цикла. Если RMW делает сама SRAM, structural floor
  одного порта становится `data_words + stores + fetch_words`; модель
  считает один store-доступ, поэтому фактический CPI на stack-heavy/RMW
  коде будет выше модельного. Это надо измерять, а не прятать.
- **Zero-operand:** EA==0 не выдаёт data-транзакцию; load=0, store
  отбрасывается. Это снижает нагрузку на порт и должно проверяться
  отдельно, потому что `besm6_mem_controller` трактует физический 0 как
  обычную память.

### 5.3. Один порт против двух

Структурный пол:

- один порт: `max(1, data_words + fetch_words)`;
- два порта: `max(1, data_words, fetch_words)`.

При `fetch_reuse=1` (`fetch_words=0.5`) и данных из смесей:

| Смесь | data | fetch | пол 1 порт | пол 2 порта |
|---|---:|---:|---:|---:|
| Dhrystone-like | 0.30 | 0.50 | 1.00 | 1.00 |
| memory-heavy | 0.55 | 0.50 | 1.05 | 1.00 |
| register-heavy | 0.15 | 0.50 | 1.00 | 1.00 |
| BEMSH-like I/O | 0.30 | 0.50 | 1.00 | 1.00 |

Пол почти не различается: fetch-слово на инструкцию мало. Разница в полной
модели — за счёт residual collision и чувствительности к FIFO. Вывод:
**dual-port не является главным рычагом**. Для Dhrystone/register/BEMSH
выигрыш 1–2%, для memory-heavy — около 6.5%. Если цель — минимум площади и
один SRAM-порт, берём один порт + FIFO 4. Dual-port рассматривать только
если memory-heavy профиль подтверждён трассой или если dual-port BRAM уже
есть в целевой FPGA.

## 6. Точный commit и правила flush

- Архитектурное состояние пишет **только MEM-WB**. Именно там:
  - `u_regs.retire_i = 1` и `u_regs.fetch_capture_i = 1` для коммитящейся
    инструкции;
  - публикуются A/Y/R/C/M (основной и второй M-порт), K/H, ApplyC;
  - обновляются supervisor-состояние, `halted_q`, trap/unsupported;
  - `retired_o <= retired_o + 1`.
- Ни IF, ни ID, ни EX не пишут A/Y/R/C/M/K/H/ApplyC и не меняют память.
- Спекулятивно разрешено: fetch, декодирование, EA, чтение регистров,
  ALU/FPU в EX, выдача load, проверка branch. Load может завершиться
  спекулятивно, но его данные не публикуются; store попадает в очередь
  только на commit.
- Одна инструкция коммитится за такт; частичного commit нет. Инструкции
  коммитятся строго по порядку.
- `retired_o` — 64-битный, инкремент только на commit; `clear_i`
  сбрасывает его в 0, как сейчас.

Правила flush/restart:

| Событие | Что сбрасывается | Куда redirect | Что коммитится |
|---|---|---|---|
| Branch taken (EX) | IF, ID, младшие EX | `branch_addr_final`, H=0 | Сама ветвь — на MEM-WB |
| Branch `BS_MEMORY` (MEM-WB) | IF, ID, EX, младшие MEM-WB | target из load, H=0 | Ветвь после получения операнда |
| `ext_skip_half` | Правая половина слова в очереди/IF/ID | K+1, H=0 | Extracode |
| Extracode vector | IF, ID, EX, младшие MEM-WB | `ext_vector_addr_eff`, H=0 | Extracode/вектор |
| Interrupt entry | IF, ID, EX, младшие MEM-WB | `irq_vector_i`, H=0 | Старшая инструкция + entry |
| Debug abort | Инструкция и все младшие | `dbg_abort_addr`, H=0, C=0, ApplyC=0 | Ничего (нет retire) |
| Fault/trap | Инструкция и все младшие | trap/vector | Ничего или trap-запись по контракту |
| STOP/halt | IF, ID, EX, младшие MEM-WB | — | STOP, затем halted |
| `clear_i` | Всё | reset | Ничего, `retired_o=0` |
| `completion_held_i` | Commit удерживается, не flush | — | Позже |

Приоритет на MEM-WB сохраняется как в текущем ядре:
`clear > debug abort > halt/trap/fault/extracode/debug transfer > IJ return >
IRQ > normal branch`. Это надо зафиксировать в SVA, иначе pipeline легко
меняет семантику.

## 7. Модель CPI и результаты

Модель: `tools/pipeline_cpi_model.py`. Она без зависимостей, детерминирована,
имеет CLI и importable API. Входы: доли register/load/store/branch/extracode,
`fetch_reuse` (1.0 = обе половины слова используются), число портов (1/2),
глубина fetch-FIFO, branch penalty, extracode latency, load-use penalty.
Выходы: CPI, cycles/instruction, speedup относительно измеренных 4.2,
разложение по компонентам.

Формула (подробно в docstring файла):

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
speedup     = 4.2 / CPI
```

Это **не** cycle-accurate модель. Она не моделирует stack-формы отдельно,
не моделирует RMW, не моделирует реальную задержку SRAM и не заменяет STA.
Но она прозрачна и позволяет сравнить варианты до RTL.

### 7.1. Главная таблица: 4 стадии, FIFO 4, branch penalty 1

| Смесь | 1 порт CPI | 1 порт speedup | 2 порта CPI | 2 порта speedup |
|---|---:|---:|---:|---:|
| Dhrystone-like | 1.450 | 2.897× | 1.420 | 2.958× |
| memory-heavy | 1.605 | 2.617× | 1.500 | 2.800× |
| register-heavy | 1.565 | 2.684× | 1.550 | 2.710× |
| BEMSH-like I/O | 2.630 | 1.597× | 2.600 | 1.615× |

Читать так: при одном порту и FIFO 4 модель даёт 1.45 CPI на Dhrystone
против измеренных 4.2, то есть ~2.9× по CPI; для memory-heavy — 1.61
(2.6×); для register-heavy — 1.57 (2.7×); для BEMSH-like I/O — 2.63
(1.6×), потому что 20% extracode × 8 такт доминируют. Если реальная
extracode latency меньше 8, BEMSH будет лучше; если больше — хуже.

### 7.2. Полная матрица 4 стадий

Все значения — CPI; в скобках — speedup к 4.2. `P` — branch penalty.
`FIFO` для 2 портов не влияет на steady-state в этой модели.

| Смесь | Порты | FIFO | P=1 | P=2 |
|---|---:|---:|---:|---:|
| Dhrystone | 1 | 2 | 1.470 (2.857×) | 1.620 (2.593×) |
| Dhrystone | 1 | 4 | 1.450 (2.897×) | 1.600 (2.625×) |
| Dhrystone | 1 | 8 | 1.437 (2.923×) | 1.587 (2.647×) |
| Dhrystone | 2 | 2/4/8 | 1.420 (2.958×) | 1.570 (2.675×) |
| memory-heavy | 1 | 2 | 1.642 (2.558×) | 1.792 (2.344×) |
| memory-heavy | 1 | 4 | 1.605 (2.617×) | 1.755 (2.393×) |
| memory-heavy | 1 | 8 | 1.581 (2.657×) | 1.731 (2.427×) |
| memory-heavy | 2 | 2/4/8 | 1.500 (2.800×) | 1.650 (2.545×) |
| register-heavy | 1 | 2 | 1.575 (2.667×) | 1.675 (2.507×) |
| register-heavy | 1 | 4 | 1.565 (2.684×) | 1.665 (2.523×) |
| register-heavy | 1 | 8 | 1.558 (2.695×) | 1.658 (2.533×) |
| register-heavy | 2 | 2/4/8 | 1.550 (2.710×) | 1.650 (2.545×) |
| BEMSH-like I/O | 1 | 2 | 2.650 (1.585×) | 2.650 (1.585×) |
| BEMSH-like I/O | 1 | 4 | 2.630 (1.597×) | 2.630 (1.597×) |
| BEMSH-like I/O | 1 | 8 | 2.617 (1.605×) | 2.617 (1.605×) |
| BEMSH-like I/O | 2 | 2/4/8 | 2.600 (1.615×) | 2.600 (1.615×) |

Наблюдения:

- FIFO 8 против FIFO 2 даёт 0.017–0.061 CPI (1.1–3.7%) на одном порту;
  FIFO 4 — почти всё преимущество при меньшей площади. Рекомендация: 4.
- Branch penalty 2 добавляет ровно `branch_fraction` (0.15 для Dhrystone/
  memory-heavy, 0.10 для register-heavy, 0 для BEMSH).
- Dual-port даёт 0.015–0.142 CPI (1–8.6%) в зависимости от FIFO; при FIFO 4
  — 0.015–0.105 CPI (1–6.5%). Это меньше, чем разница между «плохой» и
  «хорошей» реализацией hazard/forwarding. Поэтому не надо начинать с
  dual-port.
- Модель не включает FPU multi-cycle. Если FPU/деление станут
  multi-cycle, CPI вырастет; это надо измерять после RTL.

### 7.3. Про fmax

**4-стадийный конвейер сам по себе не гарантирует рост fmax.** Он режет
комбинационные пути только там, где появляется регистр. Если в EX остаётся
весь комбинационный `besm6_fpu_pkg` (нормализация, умножение, деление,
циклы `for`), критический путь может остаться тем же или стать хуже из-за
forwarding-мультиплексоров. Рост fmax возможен только после отдельного
retiming/pipelining ALU/FPU и мультиплексоров A/Y/M, а также после STA.
Конкретных МГц не обещаем; допустимая формулировка: «fmax не ниже текущего
только по результатам STA; выигрыш возможен, но не гарантирован, и требует
отдельного этапа».

## 8. Верификация

### 8.1. Lockstep против текущего multi-cycle ядра

До любых изменений поведения нужен lockstep-стенд:

- инстанцировать текущий `besm6_core` (golden) и новый `besm6_core_pipe` в
  одном TB с общей моделью памяти;
- на каждом `retired_o++` сравнивать K/H/A/Y/R/C/ApplyC/M0..M15,
  trap/unsupported/halted, `retired_o`, а также trace записей памяти;
- циклы разные, поэтому сравнивать по номеру retired, а не по такту;
  текущее ядро может уходить вперёд — нужен буфер снимков;
- store-трассу сравнивать по порядку commit, а не по порядку появления на
  шине;
- отдельно проверить, что checker ловит намеренно внесённую ошибку
  (negative control).

### 8.2. Directed-векторы

Обязательный минимум:

- обе половины слова, H=0/1, переход H;
- branch taken/not-taken для `UJ/VJM/VZM/V1M/UZA/U1A/S36/VLM`;
- левый extracode → `ext_skip_half` (пропуск правой половины);
- stack-формы `STX/XTS/ITS/STI` (два шага, второй M-порт);
- `UTC/WTC` + ApplyC, включая нулевое C;
- `E67` arm, fetch-watchpoint, mem-watchpoint, `PreviousDebugAbort`,
  `dbg_hold_apply_c`;
- IRQ entry/return `IJ reg=2/3`, supervisor save/restore;
- arithmetic intercept (overflow/div-zero), приоритет над branch/IRQ;
- zero-address load/store;
- self-modifying code: store в слово, из которого уже стоит fetch-FIFO
  запись; проверка invalidation/refetch;
- STOP, clear, fault, `completion_held`, `ext_halt/ext_trap`.

### 8.3. Seeded random

Генератор валидных инструкций с фиксированным seed: случайные opcode из
поддержанных, случайные reg/EA, случайные H, branch-плотность, stack-формы,
extracode, store-to-fetch. Каждый seed прогоняется на обоих ядрах с
lockstep. Сохранять seed и первые N retired в отчёте. Это даёт
воспроизводимость и не требует внешнего C# на каждом шаге.

### 8.4. Formal properties

Использовать существующий SBY-контур (`synth/formal/`), новые harness'ы:

- commit: ровно один `retire` на инструкцию; `retired_o` монотонен; нет
  записи A/Y/R/C/M/K/H/ApplyC вне MEM-WB;
- flush: после branch/fault/interrupt/debug ни одна младшая инструкция не
  коммитится; `retired_o` не меняется от abort;
- forwarding: для каждого коммита значение регистра равно значению
  последнего по программе производителя (включая load и extracode);
- M-порты: `STI` пишет два разных индекса; M0 не пишется; M-индекс
  hazard не читает старое значение;
- fetch-FIFO: нет потери/дубля слова; invalidation по store; после flush
  очередь пуста/помечена;
- memory: один outstanding data-запрос; store не виден до commit; load
  не публикует данные после flush;
- IRQ/debug/fault: только на старшей инструкции; приоритеты фиксированы;
- zero-operand: EA==0 не выдаёт data-запрос.

BMC + PDR/induction; если SMT даёт UNKNOWN, это фиксируется как UNKNOWN, а
не PASS. Negative controls обязательны.

### 8.5. Финальный gate

Финальный gate — **13 `.dub`** через `tools/dub_regression.py`:
все jobs должны быть `PASS` (STOP, K/H/A/Y/R/C, 32768 слов памяти, вывод
совпали с C#); `TIMEOUT`, `BLOCKED`, `UNSUPPORTED` не считаются
прохождением. Дополнительно: Dhrystone `NUMBER=10` (7 018 051 retired,
28 843 429 тактов на текущем RTL) и BEMSH (1 043 000 retired) — точное
совпадение. Performance-числа измерять на одном RTL, а не брать из модели.

## 9. Milestone-план M0..M5

Оценки — человеко-дни (pd), широкие, не календарь. Файлы — **новые**;
существующие `besm6_core.sv`, `besm6_arch_regs.sv`, decoder/ALU/FPU/
memory_if/mem_controller не редактируются.

| Этап | Содержание | Новые файлы | pd | Gate |
|---|---|---|---:|---|
| **M0** | Заморозить baseline; собрать lockstep-стенд; negative control; записать CPI Dhrystone/BEMSH/assem/b-hello на одном RTL | `sv/tb/besm6_core_pipe_lockstep_tb.sv`, `tools/pipeline_lockstep_compare.py` | 2–4 | G0: baseline green; checker ловит подмену; числа записаны |
| **M1** | IF + fetch-FIFO + спекулятивный `if_pc` + IF/ID; новый top-скелет без commit | `sv/rtl/besm6_core_pipe.sv` (skeleton), `sv/rtl/besm6_fetch_fifo.sv` | 5–8 | G1: fetch-поток и FIFO проходят directed/random; старый core не затронут |
| **M2** | ID/EX: decode, EA, register read, forwarding A/Y/R/M; ALU/FPU; load-use; branch resolve | `sv/rtl/besm6_pipe_hazard.sv` | 7–11 | G2: integer/register subset lockstep 100%; formal commit/forwarding без counterexample |
| **M3** | MEM-WB: commit, точный retire, branch/H/`ext_skip_half`, store-queue, self-modifying invalidation | `sv/rtl/besm6_pipe_ctrl.sv` | 6–9 | G3: branch/half/stack/store-to-fetch lockstep; flush properties |
| **M4** | Extracode boundary, IRQ, debug watch, MMU/fault, STOP/clear, supervisor return | дополнения в `besm6_core_pipe.sv` | 5–8 | G4: full-ISA lockstep; directed exceptions/IRQ/debug |
| **M5** | Formal closure, coverage, 13 `.dub`, Dhrystone/BEMSH, измерение CPI | `synth/formal/pipeline_*_fv_top.sv`, `synth/formal/pipeline_*.sby`, `tests/test_besm6_core_pipe.py` | 6–10 | G5: 13 `.dub` PASS; Dhrystone/BEMSH exact; performance-отчёт |
| **Итого** | 4-stage + lockstep + formal + regression | | **31–50** | +10–20% contingency |

Оценка **31–50 pd** — это именно 4-stage реализация и её проверка, без
media/formal/microcode работ других агентов. Если FPU придётся делать
multi-cycle/pipelined, добавить отдельно 5–15 pd и отдельный gate по STA.

## 10. Go/no-go и риски

### Go/no-go

- **G0 (после M0):** текущая регрессия и CPI-база зафиксированы; lockstep
  checker работает и ловит отрицательный контроль. Без этого не начинать
  RTL.
- **G1 (после M1):** IF/FIFO не теряет и не дублирует слова; fetch watchpoint
  и H-выбор корректны; старый core остаётся default.
- **G2 (после M2):** integer/register subset — 100% lockstep на directed +
  seeded random; formal не находит counterexample в commit/forwarding.
  Если есть mismatch, дальше не идти.
- **G3 (после M3):** branch/half/stack/store-to-fetch lockstep; flush не
  коммитит младших; store не виден до commit.
- **G4 (после M4):** full ISA, IRQ/debug/MMU/fault/STOP lockstep.
- **G5 (после M5):** 13 `.dub` PASS; Dhrystone `NUMBER=10` и BEMSH exact;
  измеренный CPI лучше 4.2 с согласованным запасом (ориентир: ≥1.5× на
  Dhrystone; BEMSH — отдельно, из-за extracode latency). Модельные 1.45/
  2.63 — не gate, а ожидание.

No-go, если: lockstep mismatch не закрыт; formal counterexample в
commit/flush; 13 `.dub` не PASS; измеренный CPI не лучше 4.2; или
FPU/STA показывает, что pipeline ухудшает fmax без пути к retiming.

### Риски

1. **FPU — главный риск fmax.** `besm6_fpu_pkg` комбинационный, с
   нормализацией, умножением, делением и циклами. Конвейер не сделает его
   быстрее. Нужен отдельный multi-cycle/pipelined FPU или явные FPU-stall.
2. **Один порт и fetch-FIFO.** Неправильная политика даёт underrun или
   load-use bubbles; self-modifying code требует invalidation, которой
   сейчас нет.
3. **Точные исключения.** Fault/debug/IRQ/extracode должны быть привязаны
   к старшей инструкции; иначе появляются частичные записи.
4. **Семантика BESM.** H-половины, `ext_skip_half`, ApplyC/C, M14,
   второй M-порт STI, zero-operand — легко сломать при «обычном» RISC-
   конвейере.
5. **Верификация.** Lockstep + formal + 13 `.dub` — основной объём; random
   без seeded-воспроизводимости бесполезен.
6. **Грязное дерево.** media/formal/microcode правятся другими агентами;
   baseline надо фиксировать по commit и не смешивать с их изменениями.
7. **5-stage future.** Если позже понадобится, это отдельный эксперимент:
   branch penalty 2, load-use 2, больше forwarding; не смешивать с текущим
   планом.

## 11. Первый RTL-шаг после зелёного baseline

1. Зафиксировать baseline: `git rev-parse HEAD`, чистый набор новых файлов,
   повторно снять CPI Dhrystone/BEMSH/assem/b-hello на одном RTL. Полный
   unittest suite не гонять, пока media в mid-edit; достаточно targeted
   smoke и нового `tests.test_pipeline_cpi_model`.
2. Сделать **M0**: lockstep TB и comparator. Проверить negative control:
   специально испортить копию состояния/retire и убедиться, что checker
   падает.
3. Только потом — первый pipeline RTL: новый `besm6_fetch_fifo.sv` и
   IF/IF-ID скелет в новом `besm6_core_pipe.sv`, за параметром/отдельным
   top, при этом текущий `besm6_core` остаётся default. Никаких правок
   существующих файлов.

## 12. Команды и результаты этой задачи

Модель:

```powershell
python -X utf8 tools/pipeline_cpi_model.py --matrix
python -X utf8 tools/pipeline_cpi_model.py `
  --mix dhrystone --ports 1 --fifo 4 --branch-penalty 1
```

Тест (только новый, полный suite не запускался):

```powershell
python -X utf8 -m unittest tests.test_pipeline_cpi_model -v
```

Результат: **27 tests OK**. Модель детерминирована, без внешних
зависимостей. Все CPI/speedup выше — оценки модели, не STA и не измерение
fmax.
