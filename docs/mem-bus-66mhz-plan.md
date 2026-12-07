# Память/шина для CPU 66.666 МГц: pipelined single-port план

**Статус: анализ + конкретный план, RTL не изменялся.** Ветка `opt/mem66`,
база `9ad8ffc`. Полный 138K synthesis/P&R не запускался. Все «измерено» ниже —
это либо directed-симуляция Icarus на RTL, либо существующие отчёты репозитория;
это не fmax, не fit и не bitstream. Документ дополняет
[`docs/domain-split-66mhz.md`](domain-split-66mhz.md), а не заменяет его.

---

## 0. Короткий вывод

1. **Текущий путь для чтения действительно 3 такта / 4 такта выдачи.** Это
   подтверждается и RTL, и directed-симуляцией: запрос в цикле N, `ready` high
   в N+3, следующий запрос возможен в N+4. Источник — такт `besm6_bus`
   (`ST_IDLE → ST_ACTIVE`), такт `besm6_mem_controller` (`CS_IDLE → CS_FETCH/
   CS_LOAD`) и такт BSRAM. Для 66.666 МГц это 16.7 млн слов/с на чтение.
2. **Для записи путь лучше, чем в документе.** Store — posted: контроллер
   отвечает в том же цикле, когда запись принята в очередь; через шину CPU
   видит `ready` на следующем цикле после запроса, а не через 3–4. Очередь
   глубиной 8 сглаживает burst. «3/4 такта» — это путь **чтения**, а не всех
   транзакций.
3. **Для default-ядра `PIPE_CORE=1` текущий путь ещё хуже, чем 3/4:**
   в `besm6_bus` есть latch «no re-issue» (`fetch_done_q`), который требует,
   чтобы мастер **снял `req`** после `ready`. `besm6_pipe_if` держит
   `fetch_req_o` высоким между выборками. Directed-симуляция показывает: после
   одной выборки шина блокирует fetch-мастера, `if_req` остаётся 1, `f_ready`=0,
   `bus_state=IDLE` — то есть шина простаивает, а мастер заблокирован. Разблокировка
   происходит только когда IF снимает `req` (redirect/extracode/переполнение
   FIFO). Для прямолинейного кода это liveness-баг, а не просто «медленно».
   Короткие boot/hello-тесты его не ловят, потому что там есть redirect/extracode.
4. **RTL не делает half-word reuse.** `besm6_pipe_if` делает отдельную выборку
   на каждую половину слова (H=0 и H=1). Поэтому `w_fetch = 1.0` слово/инструкцию,
   а не 0.5, как в `tools/pipeline_cpi_model.py` по умолчанию. Тезис документа
   «fetch-only недостаточен» верен, но следствие сильнее: при 4-тактной выдаче
   потолок — **16.7 MIPS** (CPI ≥ 4.0), а не 23 MIPS. Таблица `w_max` в
   `domain-split-66mhz.md` §3.3 предполагает reuse и поэтому оптимистична.
5. **Целевая микроархитектура — 2-стадийный single-port pipe:** 1 запрос/такт,
   2 outstanding, in-order. `MMU_PIPE` — это регистр `paddr` на входе pipe,
   который одновременно является входным регистром запроса; он изолирует
   32:1 PTE-мукс от BSRAM. Регистр `paddr` **не добавляет** такт к латентности,
   если он же является стадией выдачи адреса в BSRAM. Целевая латентность
   чтения — 2 такта, выдача — 1 такт.
6. **Память перестаёт быть ограничителем при CPI ~2.9–3.2**, но это не даёт
   66.666 МГц: OOC-ядро измерено на 20.31 МГц, и его конвейеризация — отдельная
   работа. После pipe память даёт запас ~2.4–3.5× по словам/такт при CPI 2.9–3.2.

---

## 1. Текущий путь: точный RTL-разбор

### 1.1 Карта пути

```
CPU fetch/data
  → besm6_mmu_paged (комбинационный 32:1 lookup + protection + paddr)
  → besm6_bus (арбитраж fetch/data/service, 1 outstanding)
  → besm6_mem_controller (FSM + posted write queue + forwarding)
  → besm6_mem_debug_mux (debug-чтение только в idle-цикле CPU)
  → besm6_mem_bsram (inferred SP BSRAM, registered read)
```

Файлы и ключевые места:

| Блок | Файл | Ключевые строки |
|---|---|---|
| Арбитр/шина | `sv/rtl/soc/besm6_bus.sv` | `issue_fire` 166, `mc_req_o` 172, no-reissue latches 218–238, FSM 262–302 |
| Контроллер | `sv/rtl/soc/besm6_mem_controller.sv` | forwarding 127–141, `store_fire` 149, `load_done`/`fetch_done` 154–155, `data_ready` 157, `mem_*` 170–176, FSM 232–247, queue depth 86 |
| BSRAM | `sv/rtl/soc/besm6_mem_bsram.sv` | registered read 41–46, `ready_q <= req_i` 48–53 |
| Paged MMU | `sv/rtl/soc/besm6_mmu_paged.sv` | combinational lookup 155–232, ref/mod 250–256 |
| Direct MMU | `sv/rtl/soc/besm6_mmu.sv` | «Lookup is COMBINATIONAL by choice» 16–18, 171–235 |
| Debug mux | `sv/rtl/soc/besm6_mem_debug_mux.sv` | `dbg_accept` 60, `cpu_ready` 69, комментарий 9–17 |
| SoC-обвязка | `sv/rtl/soc/besm6_soc_bus.svh` | bus+controller 4–94 |
| SoC boot | `sv/rtl/soc/besm6_soc_boot.svh` | CPU ready/data mux 237–247, drain 93–102 |
| CPU IF | `sv/rtl/cpu/besm6_pipe_if.sv` | `fetch_req_o` 85–86, push 88, PC 100–125, stall 97–98 |
| Fetch FIFO | `sv/rtl/cpu/besm6_fetch_fifo.sv` | entry format 5–8, 78, 139–160 |
| CPU data port | `sv/rtl/cpu/besm6_core_pipe_ex_wb.svh` | `port_read`/`port_store` 20–54, `ex_read_wait` 49 |
| CPU data mem | `sv/rtl/cpu/besm6_pipe_mem_if.sv` | forwarding 60–71, store 86–90 |
| CPU core wiring | `sv/rtl/cpu/besm6_core_pipe.sv` | `data_req_o` 515–518, `u_data_mem` 523–538, holds 544–551 |

### 1.2 Циклы: чтение

Пусть запрос CPU выставлен в цикле N.

| Цикл | `besm6_bus` | `besm6_mem_controller` | BSRAM | CPU видит |
|---|---|---|---|---|
| N | `ST_IDLE`, `sel=FETCH/DATA`, `issue_fire=1` | `CS_IDLE` | — | req |
| N+1 | `ST_ACTIVE`, `mc_req_o=1`, `q_addr` | видит `mc_*`, переходит в `CS_FETCH/CS_LOAD` | — | — |
| N+2 | ждёт `mc_ready` | `CS_FETCH/CS_LOAD`, `mem_req_o=1`, адрес | сэмплирует адрес | — |
| N+3 | `complete=1`, `ready_o=1` | `fetch_done/load_done=1` | `ready_o=1`, `rdata` | `ready=1`, данные |
| N+4 | `ST_IDLE` (новый запрос возможен) | `CS_IDLE` | — | — |

Итого: **латентность 3 такта** (ready-high в N+3), **интервал выдачи 4 такта**
(следующий запрос в N+4). Это ровно то, что утверждает
`domain-split-66mhz.md` §3.2. Directed TB (не закоммичен) на
`besm6_bus + besm6_mem_controller + besm6_mem_bsram` даёт:
`ISSUE cyc=6`, `ARRAY_RD cyc=8`, `FREADY cyc=9`; при снятии `req` на один такт
следующий `ISSUE` — 12 (с учётом удержания/снятия мастером; «сырой» интервал
шины — 4).

### 1.3 Циклы: запись (posted)

Store не ждёт BSRAM: контроллер ставит его в очередь и отвечает сразу.

| Цикл | Шина | Контроллер | CPU |
|---|---|---|---|
| N | `issue_fire`, `sel=DATA`, `q_write=1` | `CS_IDLE` | `data_req_o=1` |
| N+1 | `mc_req_o=1`, `mc_write=1` | `store_fire=1` (есть место), `data_ready_o=1` | `ready=1` |
| N+2 | `ST_IDLE` | `CS_IDLE` (запись ещё в очереди) | — |

Итого: **завершение store — на следующем цикле** (posted), интервал выдачи
store через шину — 2 такта, а не 4. Очередь глубиной 8 (строка 86
контроллера) и `count`/`head` (100–101) сглаживают burst. Но реальный слив в
BSRAM идёт через FSM контроллера, по одному слову на memory cycle (в текущем
пути ~2–3 такта), и конкурирует с fetch/load; sustained store throughput
ниже, чем acceptance. Поэтому «16.7 M слов/с» — это потолок **чтения**, а не
записи. Это важная поправка к документу.

### 1.4 Циклы: service/DMA

Service использует тот же путь, что data: запись — posted, чтение — 3/4.
Арбитр `besm6_service_arbiter` добавляет ещё один уровень no-reissue latch
(`*_done_q`, строки 260–274), но boot-copy и wrapper снимают `req` между
транзакциями, поэтому для них это не проблема. Для внешнего DMA, который
держит `req`, поведение такое же, как у шины: одно завершение на снятие.
Это отдельный риск, не входящий в первую очередь.

### 1.5 Критично: no-reissue latch против pipelined IF

`besm6_bus`:

```systemverilog
// besm6_bus.sv:132
fetch_ok = fetch_req_i && !fetch_done_q;
// besm6_bus.sv:218-221
if (!fetch_req_i)              fetch_done_q <= 1'b0;
else if (complete && sel_q==SEL_FETCH) fetch_done_q <= 1'b1;
```

`besm6_pipe_if`:

```systemverilog
// besm6_pipe_if.sv:85-86
assign fetch_req_o = !flush_i && !redirect_i && !ext_skip_half_i &&
                     !fifo_full_i;
```

После завершения выборки IF не снимает `fetch_req_o`: у него уже есть
следующий PC, а FIFO не полон (в ней 1 запись, глубина 4). Значит
`fetch_done_q` остаётся 1, `fetch_ok` = 0, и шина больше не выдаёт fetch.
Разблокировка — только `!fetch_req_i`, то есть redirect/flush/extracode или
переполнение FIFO. Но FIFO не может переполниться, потому что в ней не может
оказаться больше одной записи: вторая выборка не выдаётся.

Directed TB (IF + fetch FIFO + bus + controller + BSRAM, потребитель FIFO
читает каждый цикл, 200 циклов):

```
fetch pushes/pops = 1, fifo_count=0, if_req=1, f_ready=0, bus_state=IDLE
```

То есть шина **простаивает**, а fetch-мастер **заблокирован**. Второй TB, где
`req` держится 20 циклов и снимается на 1 цикл, даёт ровно 4 выборки за 89
циклов — по одной на снятие `req`. Это не «4 такта на слово», это «1 слово на
redirect».

**Следствие.** Тезис документа «3/4 такта» описывает golden-ядро
(`PIPE_CORE=0`) или мастера, который снимает `req`. Для default-профиля
Tang 138K (`PIPE_CORE=1`, `besm6_tang138k_top.sv:82`) текущая связка
`besm6_pipe_if` + `besm6_bus` не является рабочей для прямолинейного кода.
Существующие тесты (`COMPLETE_BOOT_FETCH`, `COMPLETE_HELLO`) проверяют один
fetch или программу с extracode/redirect, поэтому баг не виден. Это надо
исправить **до** любой работы над 66.666 МГц: новый интерфейс должен быть
`valid/accept`, а не level/no-reissue.

Тот же latch есть для data/service (`data_done_q`, `service_done_q`,
`besm6_bus.sv:223-238`): back-to-back load/store, у которых мастер удерживает
`req` с новым payload, тоже блокируется до снятия `req`. В новом pipe
bus-wide latch нет; `req_done_q` остаётся только в MMU-обёртке для blocking
data/service и снимается вместе с `req`.

### 1.6 Пропускная способность и CPI: честная арифметика

Реальный RTL делает одну выборку на **полуслово** (`besm6_pipe_if.sv:100-125`):
H=0 → выборка слова, затем H=1 → ещё одна выборка того же слова. Значит
`fetch_words_per_instruction = 1.0`, а не 0.5. Directed lockstep TB на
`besm6_pipe_lockstep` (17 retired) даёт **38 fetch-транзакций** (2.24/инстр;
лишнее — redirect/refill), что подтверждает отсутствие reuse.

| Параметр | Значение |
|---|---:|
| Такт CPU | 15 нс (66.666 МГц) |
| Чтение: латентность / интервал | 3 / 4 такта |
| Потолок чтения | **16.67 M слов/с** |
| Fetch-транзакций на инструкцию (RTL) | **1.0** (без reuse) |
| Потолок по fetch | **16.67 MIPS**, CPI ≥ **4.0** |
| Store: завершение / интервал | 1 / 2 такта (posted) |
| Store: слив массива (текущий controller) | 1 слово / memory cycle (~2–3 такта), конкурирует с чтением |
| Store: слив массива (новый pipe) | 1 слово/такт |
| Измеренный CPI 2.9194 | machine TB с controller + **комбинационной** RAM, не SoC-шина |

Поправка к `domain-split-66mhz.md` §3.3: таблица `w_max` при 16.7 M слов/с
даёт 0.73 при CPI 2.9, но это при `w_fetch=0.5`. В RTL `w_fetch=1.0`, поэтому
текущий путь не тянет **даже fetch-only** при CPI 2.9; потолок — CPI 4.0.
Документ прав в выводе «нужен pipelined single-port», но недооценивает разрыв.

Измеренный CPI 2.9194 (`docs/performance.md`, `docs/verification.md`) получен
на `.dub`-прогонах с immediate-ready памятью (machine TB: `besm6_ram` с
`ready_o = req_i`, `rdata_o` комбинационный, `sv/tb/besm6_ram.sv:24-28`).
Это **не** CPI полного SoC с `besm6_bus` + BSRAM. Для 66.666 МГц его нельзя
использовать как достижимую цель без переделки шины.

---

## 2. Целевая микроархитектура

### 2.1 Две стадии, два outstanding

```
        +--------------------------- stage R (request/issue) ---------------------------+
CPU/MMU |  {src, paddr, write, wdata, be, size, fwd, fwd_data, fault}  (1 entry)        |
        +------------------------------------+-------------------------------------------+
                                             | combinational: BSRAM addr/data mux
                                             v
                                      besm6_mem_bsram (1-cycle registered read)
                                             |
        +--------------------------- stage S (response) -------------------------------+
        |  {src, fault, fwd, fwd_data}  (1 entry)                                      |
        +------------------------------------+-------------------------------------------+
                                             |
                          ready/rdata/error к fetch / data / service
```

- **1 запрос/такт.** Stage R принимает новый запрос каждый цикл, если он не
  stalled (refresh/clear).
- **2 outstanding.** В stage R — запрос, который сейчас адресует BSRAM; в
  stage S — тег запроса, данные которого BSRAM выдаст на следующем такте.
  Больше двух одновременно быть не может: BSRAM одно-портовая и read latency 1.
- **In-order.** Ответы возвращаются в порядке выдачи. Для fetch это важно:
  IF хранит очередь тегов {K,H} глубины 2 и разбирает ответы по порядку.
- **Тег ответа — только источник** (fetch/data/service) + `fault`/`fwd` +
  48-битные forwarded data. K/H в pipe не нужны: их хранит IF.
- **Store не занимает stage R.** Store принимается в posted write queue и
  подтверждается в том же/следующем цикле; в BSRAM он попадает позже через
  drain-слот. Это сохраняет текущую дешёвую семантику store и не тратит
  latency чтения.

### 2.2 Handshake: valid/accept для fetch, req/ready для data/service

- **Fetch (decoupled valid/accept):** `fetch_valid_o` (адрес) →
  `fetch_accept_i` (pipe взял) → позже `fetch_ready_o` +
  `fetch_rdata_o`/`fetch_error_o`. IF продвигает PC на `accept`, а не на
  `ready`, и хранит {K,H} в in-flight queue. После `accept` IF **меняет**
  адрес на следующий; поэтому MMU-обёртка fetch не должна блокировать
  повторный захват по удержанию `req`.
- **Data/service (blocking req/ready):** CPU держит `data_req_o`/адрес/данные
  до `data_ready_i` (как сейчас). MMU-обёртка захватывает запрос один раз и
  **не перезахватывает** его, пока `req_i` не снят (`req_done_q`). Pipe
  принимает запрос один раз (`data_busy_q`), потом отвечает. Отдельный
  `data_accept_o` нужен только MMU-обёртке; CPU его не видит.
- **Service:** level `req` до `ready`, один outstanding; та же логика
  `req_done_q`/busy, чтобы не принять тот же запрос дважды.
- **Никаких bus-wide `*_done_q` «no re-issue»** в новом pipe: мастер, у
  которого приняли запрос, может выставить следующий на следующем такте.
  `req_done_q` остаётся только там, где мастер по контракту **держит** тот же
  payload (data/service), и снимается вместе с `req`.

### 2.3 MMU_PIPE: регистр paddr как входной регистр pipe

`MMU_PIPE=1` — это не «ещё одна стадия после MMU», а **слияние** регистра
`paddr` с входным регистром запроса:

```
цикл N:   CPU vaddr ──> comb MMU (32:1 PTE + protection + add)
                       └──> register {paddr, fault, cause, addr}  (stage R)
цикл N+1: stage R ──> arbiter mux ──> BSRAM address
цикл N+2: BSRAM rdata ──> stage S ──> ready/rdata
```

- Длинный путь `vaddr → PTE mux → paddr` заканчивается на регистре stage R.
- Путь `paddr register → arbiter mux → BSRAM address` короткий.
- Латентность чтения — **2 такта**, выдача — **1 такт**, 2 outstanding.
- `MMU_PIPE=0` (identity/bypass или очень быстрый lookup) может выдавать адрес
  в BSRAM комбинационно из цикла N: латентность 1, но путь
  `CPU vaddr → MMU → arbiter → BSRAM` должен закрыться на 15 нс. Это
  «быстрый, но рискованный» режим; для paged MMU рекомендуется `MMU_PIPE=1`.
- Регистр `paddr` также несёт `fault/cause/addr`. Fault — такой же запрос в
  pipe (без обращения к BSRAM), поэтому порядок fault-ответов и нормальных
  ответов сохраняется.
- `referenced/modified` обновляются на цикле **accept** (когда MMU-обёртка
  захватывает запрос), а не каждый цикл удержания. Это сохраняет текущую
  семантику: успешный lookup → ref; store → mod.

### 2.4 Очередь записей и forwarding

- 8-entry circular queue: `q_addr[ADDR_W]`, `q_data[48]`, `q_be[6]`,
  `head`, `tail`, `count`. Store принимается, если `count < 8` и не blocked.
- **Store-to-load forwarding**: load/fetch с `paddr`, совпавшим с самой новой
  записью в очереди, не идёт в BSRAM; его данные берутся из очереди и
  возвращаются через stage S. Это нужно и для CPU load (на случай, если
  внутренний store buffer ядра уже вытеснил запись), и для **fetch**
  (self-modifying code).
- **Store-to-fetch forwarding обязателен.** Store коммитится и попадает в
  очередь; ядро сразу делает redirect/refetch. Если fetch уйдёт в BSRAM
  раньше, чем drain записи, он прочитает старое слово. Текущий контроллер
  этого не делает (forwarding только для data), поэтому в новом pipe
  forwarding для fetch — не оптимизация, а условие ISA-точности.
- **Drain policy**: приоритет refresh > fetch > load > service > drain;
  age-счётчики, как в `besm6_bus`, чтобы service не голодал. При
  `count >= HIGH_WATER` (например 6) drain получает слот чаще, чтобы очередь
  не переполнялась на store-тяжёлом коде. Точная политика — параметр; тесты
  проверяют отсутствие потерь и starvation.
- Forwarding scan — **параллельный**: 8 компараторов + priority encoder + mux,
  без последовательного цикла с зависимостью `fwd_hit`. Если не закрывается
  на 15 нс, разрешается зарегистрировать `fwd_hit` и добавить 1 такт только
  на forward-hit (редкий случай), сохранив 1/такт.

### 2.5 Что меняется в CPU

- **Fetch accept:** IF продвигает PC на `fetch_req_o && fetch_accept_i`,
  хранит до 2 тегов {K,H}. Ответ `fetch_ready_i` разбирает самый старый тег и
  кладёт `{data, K, H, fault}` в `besm6_fetch_fifo`.
- **Резерв места в FIFO:** IF не выдаёт новый fetch, если
  `fifo_count + inflight_count >= DEPTH` (DEPTH=4). Это резервирует место под
  все in-flight ответы; иначе два ответа могут прийти в полную FIFO.
- **Redirect/flush:** IF очищает in-flight queue; pipe получает
  `fetch_flush_i` и отменяет ответы для уже выданных fetch. Иначе «призрак»
  старого fetch будет принят за новый.
- **Half-word reuse (P2, опционально):** текущий RTL делает 2 выборки на слово.
  При 1 запросе/такт это не нужно для CPI ~2.9 (спрос 0.345 fetch/такт при
  CPI 2.9 против 1.0/такт). Если делать reuse, то только как «word fetch +
  push both halves» с корректной обработкой `ext_skip_half_i` (левый
  extracode должен выбросить правую половину из FIFO). Это отдельный этап,
  не блокирующий 66.666.
- **Локальный store-to-load forward (P2):** `besm6_pipe_mem_if` уже возвращает
  forwarded data, но всё равно ждёт `ext_ready_i`. Можно добавить
  `forward_available_o` и завершать load в том же цикле, suppress-я
  `data_req_o`. Это убирает 1–2 такта на store→load hit; опционально, за
  отдельным define и directed-тестом.
- **Минимальный вариант:** если `FETCH_PIPE=1` откладывается, pipe может
  работать с blocking fetch (`req` до `ready` + `fetch_done_q` в MMU-обёртке).
  Это даёт 0.5 fetch/такт и уже устраняет текущий liveness-баг, но не 1/такт.
  Полный target — `FETCH_PIPE=1`; минимальный вариант — страховка на случай,
  если изменения CPU-ядра не успевают.

---

## 3. Точные RTL-изменения

### 3.1 Новый модуль `sv/rtl/soc/besm6_mem_pipe.sv`

Заменяет `besm6_bus` + `besm6_mem_controller` для `MEM_PIPE=1`. Старые модули
не трогаются.

```systemverilog
module besm6_mem_pipe #(
  parameter int ADDR_W            = 15,
  parameter int QUEUE_DEPTH       = 8,
  parameter int STARVE_LIMIT      = 8,
  parameter int DRAIN_HIGH_WATER  = 6
) (
  input  logic clk, rst, clear_i,

  // Fetch: valid/accept из MMU_PIPE, ответ — ready/rdata/error.
  input  logic              fetch_valid_i,
  input  logic              fetch_fault_i,
  input  logic [ADDR_W-1:0] fetch_addr_i,
  output logic              fetch_accept_o,   // consume MMU output
  output logic              fetch_ready_o,    // 1-cycle response
  output logic [47:0]       fetch_rdata_o,
  output logic              fetch_error_o,
  input  logic              fetch_flush_i,    // cancel outstanding fetch

  // Data: blocking req/ready; accept — только для MMU-обёртки.
  input  logic              data_valid_i,
  input  logic              data_fault_i,
  input  logic              data_write_i,
  input  logic [ADDR_W-1:0] data_addr_i,
  input  logic [47:0]       data_wdata_i,
  input  logic [5:0]        data_be_i,
  input  logic [1:0]        data_size_i,
  output logic              data_accept_o,
  output logic              data_ready_o,
  output logic [47:0]       data_rdata_o,
  output logic              data_error_o,

  // Service/DMA: physical, blocking.
  input  logic              service_req_i,
  input  logic              service_write_i,
  input  logic [23:0]       service_addr_i,
  input  logic [47:0]       service_wdata_i,
  input  logic [5:0]        service_be_i,
  input  logic [1:0]        service_size_i,
  output logic              service_ready_o,
  output logic [47:0]       service_rdata_o,
  output logic              service_error_o,

  // Single-port BSRAM.
  output logic              mem_req_o,
  output logic              mem_write_o,
  output logic [ADDR_W-1:0] mem_addr_o,
  output logic [47:0]       mem_wdata_o,
  output logic [5:0]        mem_be_o,
  input  logic [47:0]       mem_rdata_i,
  input  logic              mem_error_i,

  // Hooks/status.
  input  logic              page_write_protect_i,
  input  logic              refresh_busy_i,
  output logic [8:0]        page_index_o,
  output logic              page_fault_o,
  output logic              write_error_o,
  output logic              idle_o,          // queue empty + stages empty
  output logic [3:0]        queue_count_o
);
```

Внутренние регистры/сигналы:

```systemverilog
// Stage R (issue)
logic              r_valid_q;
logic [1:0]        r_src_q;       // FETCH/DATA/SERVICE/DRAIN
logic              r_write_q;
logic [ADDR_W-1:0] r_addr_q;
logic [47:0]       r_wdata_q;
logic [5:0]        r_be_q;
logic [1:0]        r_size_q;
logic              r_fwd_q;
logic [47:0]       r_fwd_data_q;
logic              r_fault_q;

// Stage S (response)
logic              s_valid_q;
logic [1:0]        s_src_q;
logic              s_fault_q;
logic              s_fwd_q;
logic [47:0]       s_fwd_data_q;

// Posted write queue
logic [ADDR_W-1:0] q_addr_q [0:QUEUE_DEPTH-1];
logic [47:0]       q_data_q [0:QUEUE_DEPTH-1];
logic [5:0]        q_be_q   [0:QUEUE_DEPTH-1];
logic [2:0]        q_head_q, q_tail_q;
logic [3:0]        q_count_q;

// Arbitration ages
logic [7:0]        fetch_age_q, data_age_q, service_age_q;
```

**Важно про stage R и `MMU_PIPE=1`.** Регистр `paddr` в `besm6_mmu_pipe`
**является** stage R для fetch/data. Pipe не должен защёлкивать
`fetch_addr_i`/`data_addr_i` ещё раз, иначе латентность станет 3 такта.
`r_*_q` в pipe — это входной регистр для service/drain (и для fetch/data
только при `MMU_PIPE=0`, когда MMU комбинационный). Адресный мукс BSRAM
выбирает `fetch_addr_i`/`data_addr_i` напрямую, когда выбран соответствующий
`valid_i`; `s_src_q`/`s_fault_q`/`s_fwd_q` защёлкиваются на том же ребре, на
котором BSRAM сэмплирует адрес. Иначе получится лишний такт и 3 outstanding.

Основные assign (эскиз, не финальный RTL):

```systemverilog
// Store path bypasses the issue slot: queue accept + posted ack.
// data_store_done_q prevents a held store req from being queued twice;
// it clears when data_valid_i drops.
assign store_space   = (q_count_q < QUEUE_DEPTH);
assign store_blocked = data_valid_i && data_write_i && !data_store_done_q &&
                       page_write_protect_i && (data_addr_i[23:15] != 9'd0);
assign store_accept  = data_valid_i && data_write_i && !data_fault_i &&
                       !store_blocked && store_space && !data_store_done_q;
// Faulted store is routed through stage R/S like a faulted load, so fault
// responses stay ordered with normal reads. It is never written to the queue.
assign store_fault_accept = data_valid_i && data_write_i && data_fault_i &&
                            !data_store_done_q;

// Load/fault enter the issue slot; data_busy_q covers the response latency.
assign load_accept   = data_valid_i && !data_write_i && !data_fault_i &&
                       !data_busy_q && issue_load;
assign load_fault_accept = data_valid_i && !data_write_i && data_fault_i &&
                           !data_busy_q;
assign data_fault_accept = load_fault_accept || store_fault_accept;

assign data_accept_o = store_accept || store_blocked || store_fault_accept ||
                       load_accept || data_fault_accept;

// Posted store/page-protect ack is in the accept cycle; load/fault data
// comes from stage S one cycle later.
assign data_ready_o  = store_accept || store_blocked ||
                       (s_valid_q && (s_src_q == SRC_DATA));
assign data_error_o  = store_blocked ||
                       (s_valid_q && (s_src_q == SRC_DATA) &&
                        (s_fault_q || mem_error_i));
assign data_rdata_o  = (s_valid_q && (s_src_q == SRC_DATA))
                       ? (s_fwd_q ? s_fwd_data_q : mem_rdata_i) : 48'd0;

// Fetch accept is decoupled: the IF may present a new address next cycle.
// A faulted fetch is also accepted, but goes through stage R/S with fault=1
// (no BSRAM access), so fault and normal responses stay ordered.
assign fetch_fault_accept = fetch_valid_i && fetch_fault_i && issue_fetch_fault;
assign fetch_accept_o = (fetch_valid_i && !fetch_fault_i && issue_fetch) ||
                        fetch_fault_accept;
assign fetch_ready_o  = s_valid_q && (s_src_q == SRC_FETCH);
assign fetch_rdata_o  = s_fwd_q ? s_fwd_data_q : mem_rdata_i;
assign fetch_error_o  = fetch_ready_o && (s_fault_q || mem_error_i);

// BSRAM port is driven combinationally from stage R.
assign mem_req_o   = r_valid_q && !r_fault_q && !r_fwd_q;
assign mem_write_o = r_write_q;
assign mem_addr_o  = r_addr_q;
assign mem_wdata_o = r_wdata_q;
assign mem_be_o    = r_be_q;
```

`data_busy_q` ставится на accept load/fault и снимается на ответе stage S;
`data_store_done_q` ставится на accept store/blocked и снимается, когда
`data_valid_i` падает. Это позволяет CPU держать `data_req_o` до `ready`, но
не даёт pipe принять тот же store дважды. Для service — аналогичные
`service_busy_q`/`service_done_q` (service write тоже posted).

Порядок работы:

1. **Такт N.** Арбитр выбирает один из `fetch_valid_i`, `data_valid_i`
   (load), `service_req_i` (read), `q_count_q != 0` (drain), либо fault.
   Store (`data_write_i`) и service-write принимаются в очередь независимо
   от арбитража (один store/такт; data имеет приоритет над service).
2. **Edge N→N+1.** В stage R пишется `{src, addr/write/wdata/be, fwd/fault}`.
   Для store в очередь пишутся `q_addr/q_data/q_be`, `q_tail++`, `q_count++`;
   `data_ready_o` — posted ack. Для drain `q_head++`, `q_count--`.
3. **Такт N+1.** Stage R адресует BSRAM (read или write) комбинационно.
   BSRAM сэмплирует адрес на edge N+1→N+2. В stage S пишется тег stage R.
4. **Такт N+2.** BSRAM `rdata` валиден; stage S выдаёт `ready/rdata/error`
   источнику. Для forwarded/fault запроса BSRAM не адресуется, данные берутся
   из `s_fwd_data_q`/нуля.

**Fault как запрос.** `fetch_valid_i && fetch_fault_i` или
`data_valid_i && data_fault_i` принимаются в stage R с `fault=1`, BSRAM не
адресуется, stage S возвращает `ready+error` через 2 такта. Это сохраняет
порядок fault/нормальных ответов и убирает `*_fault_seen_q` из top для
`MEM_PIPE=1`.

**Fetch cancel.** `fetch_flush_i` инвалидирует все outstanding fetch-теги
(2-битная маска или epoch). Ответ для отменённого fetch не выдаёт
`fetch_ready_o`; IF уже очистил свою in-flight queue. Новые fetch после
flush не отменяются. Отдельно: fetch, который уже принят в выходной регистр
MMU, но ещё не выдан в BSRAM, при flush **поглощается** (`fetch_accept_o=1`,
но без ответа и без адресации BSRAM); иначе он станет «призраком» после
redirect. Это же относится к faulted fetch в MMU-регистре.

**Reset/clear.** `clear_i` сбрасывает stage R/S, очередь и маски; запись,
уже принятая BSRAM, может остаться (как в текущем контроллере, строки 197–207).

### 3.2 Новый модуль `sv/rtl/soc/besm6_mmu_pipe.sv`

Обёртка над `besm6_mmu_paged`/`besm6_mmu`, добавляющая один регистр и
elastic handshake.

```systemverilog
module besm6_mmu_pipe #(
  parameter int PHYS_ADDR_W = 15,
  parameter int PHYS_PAGES  = 32,
  parameter int PAGE_SIZE   = 1024,
  parameter int VIRT_PAGES  = 32,
  parameter bit PIPE        = 1,
  // 1 = fetch: producer may change payload after accept (valid/accept).
  // 0 = data/service: producer holds payload until ready (req/ready).
  parameter bit DECOUPLED   = 0
) (
  input  logic clk, rst, clear_i,

  // CPU-side request (held until accept_o).
  input  logic              req_i,
  input  logic [14:0]       vaddr_i,
  input  logic              fetch_i,
  input  logic              write_i,
  input  logic              supervisor_i,
  input  logic              assignment_blocked_i,
  input  logic              protection_blocked_i,
  output logic              accept_o,       // request captured

  // Registered output to the memory pipe.
  output logic              valid_o,
  output logic [PHYS_ADDR_W-1:0] paddr_o,
  output logic              fault_o,
  output logic [2:0]        fault_cause_o,
  output logic [14:0]       fault_addr_o,
  input  logic              consume_i,      // pipe took the output

  // CSR/RP/RZ/ROM (same as the underlying MMU)
  ...
);
```

- `PIPE=1`: на `req_i && accept_o` захватываются комбинационные выходы MMU и
  `valid_q<=1`; на `consume_i` `valid_q<=0`. `paddr_o` — регистр.
- `DECOUPLED=1` (fetch): `accept_o = (!valid_q || consume_i)`; producer
  (IF) обязан сменить адрес после accept. Повторный захват того же `req` не
  блокируется — это и есть 1 fetch/такт.
- `DECOUPLED=0` (data/service): `accept_o = (!valid_q || consume_i) &&
  !req_done_q`; `req_done_q` ставится на accept и снимается, когда `req_i`
  падает. Это не даёт перезахватить удерживаемый запрос после `consume_i`,
  пока CPU/service не увидит `ready` и не снимет `req`.
- `PIPE=0`: `accept_o = req_i`; `valid_o = req_i`; выходы комбинационные
  (текущее поведение); `req_done_q` не нужен.
- В `besm6_mmu_paged` добавить вход `update_i` (или `accept_i`) и заменить
  `if (hit)` на `if (hit && update_i)` в блоке 250–256. Обёртка подаёт
  `update_i = (PIPE==0) ? 1'b1 : (req_i && accept_o)`. Для `PIPE=0` это
  сохраняет текущую семантику (обновление на любом `hit`); для `PIPE=1` —
  ровно одно обновление на принятый запрос, а не на каждый цикл удержания.
  Для faulted lookup `hit=0`, обновления нет.
- CSR-порты (PTE/RP/RZ/ROM) пробрасываются в underlying MMU; регистр не влияет
  на CSR-чтение/запись.
- Для direct MMU (`PAGED_MMU=0`) обёртка регистрирует и `sys_addr_o` (или top
  собирает его из `paddr_o`); иначе observability-адрес будет на такт раньше
  `paddr_o`.
- Fault-выход регистрируется вместе с paddr; top использует `valid_o & fault_o`
  для sticky `page_fault_q`.

### 3.3 SoC top и `besm6_soc_bus.svh`

Добавить параметры `besm6_soc_complete_top`:

```systemverilog
parameter bit MEM_PIPE = 1'b0,   // 1 = besm6_mem_pipe вместо bus+controller
parameter bit MMU_PIPE = 1'b0    // 1 = registered paddr в MMU-обёртке
```

`besm6_soc_paged_mmu.svh`: заменить прямые инстансы MMU на
`besm6_mmu_pipe #(.PIPE(MMU_PIPE))`; добавить сигналы
`fetch_mmu_valid`, `data_mmu_valid`, `fetch_mmu_consume`, `data_mmu_consume`.
Для `PAGED_MMU=0` — то же для `besm6_mmu`.

`besm6_soc_bus.svh`: generate

```systemverilog
if (MEM_PIPE) begin : g_mem_pipe
  besm6_mem_pipe #(.ADDR_W(PHYS_ADDR_W)) u_pipe (
    .clk(clk), .rst(rst_mem), .clear_i(clear_i),
    .fetch_valid_i(fetch_mmu_valid),
    .fetch_fault_i(fetch_mmu_fault),
    .fetch_addr_i(fetch_mmu_paddr),
    .fetch_accept_o(fetch_mmu_consume),
    .fetch_ready_o(bus_fetch_ready),
    .fetch_rdata_o(bus_fetch_rdata),
    .fetch_error_o(bus_fetch_error),
    .fetch_flush_i(fetch_flush),
    .data_valid_i(data_mmu_valid),
    .data_fault_i(data_mmu_fault),
    .data_write_i(cpu_mem_write),
    .data_addr_i(data_mmu_paddr),
    .data_wdata_i(cpu_mem_wdata),
    .data_be_i(cpu_mem_be),
    .data_size_i(cpu_mem_size),
    .data_accept_o(data_mmu_consume),
    .data_ready_o(bus_data_ready),
    .data_rdata_o(bus_data_rdata),
    .data_error_o(bus_data_error),
    .service_req_i(service_req),
    .service_write_i(service_write),
    .service_addr_i(service_addr),
    .service_wdata_i(service_wdata),
    .service_be_i(service_be),
    .service_size_i(service_size),
    .service_ready_o(service_ready),
    .service_rdata_o(service_rdata),
    .service_error_o(service_error),
    .mem_req_o(sram_req_o),
    .mem_write_o(sram_write_o),
    .mem_addr_o(sram_addr_o),
    .mem_wdata_o(sram_wdata_o),
    .mem_be_o(sram_be_o),
    .mem_rdata_i(sram_rdata_i),
    .mem_error_i(sram_error_i),
    .page_write_protect_i(1'b0),
    .refresh_busy_i(dram_refresh_busy_i),
    .page_index_o(page_index_o),
    .page_fault_o(page_fault_o),
    .write_error_o(write_error_o),
    .idle_o(mem_pipe_idle),
    .queue_count_o(mem_queue_count)
  );
end else begin : g_mem_legacy
  // текущие besm6_bus + besm6_mem_controller, без изменений
end
```

Дополнительно:

- `bus_fetch_req`/`bus_data_req` и `fetch_fault_now`/`data_fault_now` —
  только legacy. В `MEM_PIPE=1` fault идёт через pipe (см. §3.1), а top
  формирует `page_fault_q` из `fetch_mmu_valid & fetch_mmu_fault` /
  `data_mmu_valid & data_mmu_fault`.
- `cpu_fetch_ready`/`cpu_mem_ready`:
  - `MEM_PIPE=1`: `cpu_fetch_ready = bus_fetch_ready`;
    `cpu_fetch_error = bus_fetch_error`;
    `cpu_mem_ready = bus_data_ready`; `cpu_mem_error = bus_data_error`.
  - `MEM_PIPE=0`: текущая формула с `*_fault_seen_q` (без изменений).
- Boot overlay mux на `cpu_fetch_data`/`cpu_mem_rdata` сохраняется; overlay
  только подменяет данные, не handshake.
- `fetch_flush`: новый выход CPU-ядра (`fetch_flush_o`, см. §3.4), в
  `MEM_PIPE=1` идёт в `u_pipe.fetch_flush_i`; в legacy не используется.
- **Boot drain:** в `besm6_soc_boot.svh` (строки 93–102) `ST_DRAIN` сейчас
  ждёт 4 idle-цикла service-шины. Для posted queue этого недостаточно.
  Добавить `mem_pipe_idle` в условие: `ST_DRAIN` завершается только при
  `drain_q==3 && mem_pipe_idle` (в legacy — как сейчас). Иначе CPU может
  стартовать, пока последние 21 слово ещё в очереди.
- `refresh_req_i`/`refresh_ack_o`: для BSRAM-профиля tie 0; `MEM_PIPE=1` не
  поддерживает refresh-транзакцию (она не нужна). Для DDR3/ext (128K)
  `MEM_PIPE=0`.
- `besm6_mem_debug_mux` не меняется: он по-прежнему вставляет debug-чтение
  только в цикл, где `mem_req_o=0`. При 1 запросе/такт таких циклов меньше;
  страница MEMORY обновляется реже, функциональной потери нет. `cpu_ready_o`
  debug-mux для pipe не используется: pipe валидирует ответ своим stage S,
  а не `sram_ready_i`, поэтому «чужой» ready от debug-чтения не может
  завершить CPU-транзакцию.
- `sram_ready_i` для pipe можно не использовать (оставить для legacy/debug);
  `sram_error_i` сэмплируется вместе с stage S.
- `besm6_mem_bsram` не меняется: `req_i` каждый такт → `rdata` на следующем
  такте, `ready_o` — задержанный `req_i`.

### 3.4 CPU: `besm6_cpu_top_pipe`, `besm6_core_pipe`, `besm6_pipe_if`

Новые порты/параметры:

```systemverilog
// besm6_cpu_top_pipe / besm6_core_pipe
parameter bit FETCH_PIPE = 1'b0;   // 0 = текущее поведение
input  logic fetch_accept_i = 1'b0;
output logic fetch_flush_o;
```

`besm6_pipe_if`:

```systemverilog
parameter int INFLIGHT = 2;
input  logic fetch_accept_i;
input  logic [CNT_W-1:0] fifo_count_i;

logic [ADDR_W-1:0] tag_k_q [0:INFLIGHT-1];
logic              tag_h_q [0:INFLIGHT-1];
logic [1:0]        tag_count_q;

// Issue condition in FETCH_PIPE=1:
//   space = (fifo_count_i + tag_count_q) < DEPTH;
//   fetch_req_o = !flush && !redirect && !ext_skip &&
//                 !fifo_full_i && space && (tag_count_q < INFLIGHT);

// On fetch_accept_i: push {pc_k_q, pc_h_q}; advance PC.
// On fetch_ready_i: pop tag, push {fetch_data_i, tag_k, tag_h, fetch_fault_i}
//                   into the fetch FIFO.
```

- В `FETCH_PIPE=0` — текущая логика (PC на `fetch_ready_i`, без in-flight
  queue). Это сохраняет standalone TB и golden-путь.
- `fetch_flush_o` = `flush_all_i || clear_i || if_redirect` (или отдельный
  вход из core). Top заводит его в pipe.
- `fifo_count_i` подключается к `fifo_count_o` ядра. Резерв 2 слота
  гарантирует, что два in-flight ответа всегда поместятся, даже если ядро
  стоит.
- `stalled_o` включает `!space`, `tag_count==INFLIGHT` и
  `fetch_req_o && !fetch_accept_i`.
- `fetch_ready_i` в pipe-режиме — это ответ; IF не продвигает PC на нём.
  Поэтому «призрак» после redirect не может сдвинуть PC: IF уже очистил
  очередь тегов, а pipe подавил ready через `fetch_flush`.
- **Accept и ready могут быть в одном цикле** (ответ на fetch N и приём
  fetch N+2). Очередь тегов должна поддерживать одновременные push/pop;
  `tag_count` при этом не меняется. Это же относится к push/pop
  `besm6_fetch_fifo` (уже поддерживается).

**Half-word reuse (P2).** Если делать, то в word-fetch варианте: IF выдаёт
один fetch на слово, а на ответ кладёт в FIFO одну или две половины в
зависимости от стартового H; `ext_skip_half_i` должен выбросить правую
половину из FIFO (новый `fifo_skip_half`), а не менять PC. Это отдельный
этап с отдельными directed-тестами; для 66.666 он не обязателен, потому что
1 fetch/такт уже даёт запас.

**Локальный store-to-load forward (P2).** В `besm6_pipe_mem_if`:

```systemverilog
assign forward_available_o = req_i && !write_i && hit;
assign ready_o = req_i && (forward_available_o || ext_ready_i);
// core: data_req_o = mem_req_pending && !forward_available_o;
```

Это убирает внешнюю транзакцию на hit; требует directed-теста на
store→load с полным совпадением тега и на zero-operand.

### 3.5 Параметры, reset, совместимость

| Параметр | Где | Значение |
|---|---|---|
| `MEM_PIPE` | `besm6_soc_complete_top`, platform top | 0 = legacy; 1 = новый pipe (только BSRAM 32K/64K) |
| `MMU_PIPE` | `besm6_soc_complete_top`, platform top | 0 = comb; 1 = registered paddr |
| `FETCH_PIPE` | `besm6_cpu_top_pipe`/`core_pipe` | 0 = legacy IF; 1 = accept/in-flight |
| `FWD_LOCAL` (P2) | `besm6_pipe_mem_if` | 0/1 |
| `QUEUE_DEPTH` | `besm6_mem_pipe` | 8 (как сейчас) |
| `DRAIN_HIGH_WATER` | `besm6_mem_pipe` | 6 (настраиваемо) |

- `MEM_PIPE=1` требует `PIPE_CORE=1` и BSRAM-профиль (`MEM_PROFILE<2`);
  добавить elaboration-check в platform top.
- `MEM_PIPE=0` — полный откат: старые `besm6_bus`/`besm6_mem_controller`/
  комбинационные MMU, все существующие тесты и 8.33-профиль без изменений.
- `clear_i` сбрасывает stage R/S, очередь, маски fetch; `rst` — асинхронный.
  BSRAM-массив без reset.

---

## 4. Латентность, CPI и ISA-точность

### 4.1 Сводная таблица

| Путь | Fetch latency/interval | Load latency/interval | Store completion | Fetch capacity | CPI floor (1 fetch/instr) |
|---|---|---|---:|---:|---:|
| Текущий SoC: bus+controller+BSRAM | 3 / 4 | 3 / 4 | 1 такт (posted) | 0.25/такт | **4.0** |
| Текущий controller+BSRAM (без bus) | 2 / 3 | 2 / 3 | 1 такт | 0.333/такт | 3.0 |
| Machine TB: controller+comb RAM | 1 / 2 | 1 / 2 | 1 такт | 0.5/такт | 2.0 |
| Новый pipe, `MMU_PIPE=1` | **2 / 1** | **2 / 1** | 1 такт | **1/такт** | **1.0** |
| Новый pipe + half reuse (P2) | 2 / 1 | 2 / 1 | 1 такт | 1/такт (0.5 слова/инстр) | 0.5 |

`latency` — «ready-high в N+latency»; `interval` — минимальный шаг между
запросами. Для нового pipe латентность 2 — это stage R + BSRAM; выдача 1 —
новый запрос принимается каждый такт.

### 4.2 CPI: что реально изменится

Измеренный CPI 2.9194 — это controller + комбинационная RAM, не SoC-шина.
Для полного SoC текущий путь даёт fetch-потолок CPI ≥ 4.0 (без reuse), а с
no-reissue latch для `PIPE_CORE=1` — ещё хуже. После нового pipe:

- Fetch: 1 запрос/такт, спрос при CPI 2.9 — 0.345 fetch/такт; запас ~2.9×.
- Load: латентность 2 вместо 1 в machine-модели → +1 такт на load. При доле
  load 0.20 это +0.20 CPI → ориентир **~3.12**.
- Store: posted, без изменения CPI (очередь 8, drain 1/такт).
- Service/DMA: не на критическом пути; age-счётчики.
- Суммарный спрос на память при CPI 3.12: fetch 0.32 + load 0.064 +
  store 0.032 ≈ **0.42 слова/такт** против 1.0/такт → запас 2.4×.
- С half-reuse: ~0.26 слова/такт → запас 3.8×.

Вывод: **память перестаёт быть ограничителем при CPI ~2.9–3.2**, но
латентность load (2 такта) добавляет ~0.2 CPI к идеальной модели. Чтобы
получить CPI < 3.0, нужен либо 1-тактовый load (комбинационный MMU/bypass),
либо локальный forward store→load, либо работа над ядром (branch/hazard).
Это честная граница: pipe решает fetch и пропускную способность, но не все
задержки ядра.

### 4.3 ISA-точность: инварианты

1. **Один outstanding на master.** Fetch — до 2 (tag queue), data — 1,
   service — 1. Ответы in-order; источник определяется тегом.
2. **Store posted, order preserved.** Очередь сливается head-first; load/fetch
   forward из самой новой записи; store не может обогнать store.
3. **Store→fetch.** Коммит store вызывает redirect/refetch; fetch, попавший в
   очередь, получает новое слово через forward; иначе — stale. Это главный
   риск; directed-тест обязателен.
4. **Fault order.** Fault идёт через тот же stage R/S, что и чтение; ответы
   не обгоняют друг друга. `page_fault_q` — sticky, как сейчас.
5. **Zero operand.** Address 0 обрабатывается в `besm6_pipe_mem_if`/
   `besm6_memory_if` до pipe; физический 0 — обычная память. Не менять.
6. **MMU.** `paddr = ppn*1024 + offset`, protection/supervisor/ROM/RZ —
   без изменений; меняется только регистрация выхода и момент ref/mod.
7. **Boot.** CPU не освобождается, пока очередь pipe не пуста; первый fetch
   после overlay-off — из SRAM, как сейчас.
8. **Self-modifying code.** Redirect/flush очищает fetch in-flight queue и
   отменяет pipe-ответы; fetch после store forward-ится из очереди.
9. **Data-ответ после flush.** Старый load может вернуться после redirect.
   Новая load-инструкция не может дойти до EX раньше, чем через fetch+ID
   (≥2–3 такта), а старый ответ приходит через 2 такта; поэтому он не должен
   быть принят за новый. Это надо подтвердить directed-тестом (load →
   redirect → load); если гонка возможна, добавить `data_flush`/epoch по
   аналогии с fetch.
10. **Debug.** Debug-чтение только в idle-цикле массива; не завершает
    CPU-транзакцию; страница MEMORY может обновляться реже.

---

## 5. Тесты и измеримые ворота

### 5.1 Существующие тесты (имена в этой ветке)

В этой ветке **нет** `tests/test_besm6_mem_controller.py` и
`tests/test_besm6_mem_bsram.py`. Фактические ближайшие:

- `tests/test_besm6_bus.py` — `besm6_bus` + `besm6_mem_controller`
  (SOURCES: `besm6_bus.sv`, `besm6_mem_controller.sv`; TB `tb_besm6_bus.sv`).
  Покрывает арбитраж, no-reissue, backpressure, fetch priority, write payload.
- `tests/test_besm6_bsram_gowin.py` — измеренный Gowin mapping `besm6_mem_bsram`
  (Yosys `synth_gowin`): 3 SPX9 на 1024 слова и 96 SP на 32K; 192 SP для 64K —
  арифметика/полная машина, тест сам 64K не синтезирует.
- `tests/test_besm6_mmu.py`, `tests/test_besm6_mmu_paged.py`,
  `tests/test_besm6_soc_mmu.py` — MMU lookup/protection/fault/CSR.
- `tests/test_besm6_debug_mem.py` — debug mux/BSRAM.
- `tests/test_besm6_soc_complete.py`, `test_besm6_soc_boot.py`,
  `test_besm6_soc_full.py`, `test_besm6_soc.py` — SoC/ boot/ service.
- `tests/test_besm6_core_pipe_lockstep.py`,
  `test_besm6_core_pipe_isa_sweep.py`, `test_besm6_core_pipe_random.py`,
  `test_besm6_cpu_top_pipe_lockstep.py`, `test_besm6_machine_pipe.py` —
  ISA-точность.
- `tests/test_besm6_flow_control.py`, `test_besm6_assertions.py` — SVA/
  source-контракты.
- `tests/test_pipeline_cpi_model.py` — модель CPI (reuse=1.0 по умолчанию).

Команда (адаптированная под реальные имена):

```powershell
$env:IVERILOG_BIN = 'C:\tools\b6-toolchain\iverilog-portable\app\bin'
python -X utf8 -m pytest `
  tests/test_besm6_bus.py `
  tests/test_besm6_mmu.py `
  tests/test_besm6_mmu_paged.py `
  tests/test_besm6_soc_mmu.py `
  tests/test_besm6_soc_complete.py `
  tests/test_besm6_soc_boot.py `
  tests/test_besm6_bsram_gowin.py `
  tests/test_besm6_debug_mem.py -q
```

Долгие ворота (opt-in):

```powershell
$env:BESM6_PIPE_DUB = '1'
python -X utf8 -m pytest tests/test_besm6_machine_pipe_dub.py -q
```

### 5.2 Новые тесты

1. **`tests/test_besm6_mem_pipe.py` + `sv/tb/tb_besm6_mem_pipe.sv`**
   (главный тест нового pipe):
   - непрерывный fetch: новый адрес каждый такт, 200+ циклов, ровно
     `accept==ready` по одному в такт, без deadlock (это тест на текущий
     no-reissue баг);
   - load: латентность 2, интервал 1; back-to-back fetch+load;
   - store: posted ack, очередь, drain, порядок;
   - store→load и store→fetch forwarding (включая самый новый из двух store
     по одному адресу);
   - service read/write, арбитраж, starvation;
   - fault: нормальный fetch, затем fault, затем нормальный — порядок
     ответов; faulted store не попадает в очередь;
   - `page_write_protect`, `refresh_busy`, `clear`, queue full;
   - scoreboard 64K: случайный трафик, каждое чтение/запись сверяется,
     ни одна запись не потеряна/не продублирована.
2. **`tests/test_besm6_mmu_pipe.py`** (или расширение `test_besm6_mmu_paged.py`):
   - `PIPE=0` vs `PIPE=1`: одинаковые `paddr/fault/cause/addr` для потока
     `vaddr/access`;
   - латентность 1 (registered), `accept/valid/consume`;
   - ref/mod выставляются ровно один раз; CSR-запись во время удержания;
   - fault-адрес/код совпадают с comb-версией; `clear`.
3. **`tests/test_besm6_soc_fetch_stream.py`**:
   - полный `besm6_soc_complete_top` с `MEM_PIPE=1`, `MMU_PIPE=1`,
     `PIPE_CORE=1`, 64K BSRAM; программа из 8+ прямолинейных инструкций без
     redirect/extracode; проверка, что CPU не зависает и retired корректен.
     Это регрессия на найденный баг.
4. **`tests/test_besm6_selfmod_fetch.py`** (или расширение lockstep):
   - store в слово, которое ещё в очереди, сразу fetch этого слова; новая
     инструкция исполняется; старая — нет;
   - store в слово, затем fetch другого слова; нет ложного forward.
5. **`tests/test_besm6_soc_boot_drain.py`**:
   - cold boot 21 слово; `boot_done` только после `pipe_idle`; первый fetch
     из SRAM; ни одно слово не потеряно.
6. **Расширение `tests/test_besm6_bus.py`** (legacy):
   - сохранить тесты no-reissue для старой шины; добавить комментарий, что
     новый pipe использует valid/accept и не требует снятия `req`.

### 5.3 Ворота (измеримые)

| Ворота | Метрика | Цель |
|---|---|---|
| G1 Latency | fetch/load request→ready | 2 такта при `MMU_PIPE=1`; 1 такт только в `MMU_PIPE=0` при закрытом пути |
| G2 Throughput | один master, 1024 слова | ≥ 0.95 слова/такт; mixed fetch+load+store ≥ 0.95 транзакций/такт |
| G3 No deadlock | непрерывный fetch 200+ циклов | ровно 1 accept и 1 ready/такт, без снятия `req` |
| G4 CPI | полный SoC 64K, `assem`/`dhrystone` | ≤ 3.2 на `assem`; ≥ 20 % лучше текущего SoC-пути; **не** заявлять 2.9194 |
| G5 ISA | lockstep/ISA sweep/random | бит-в-бит; все существующие тесты PASS |
| G6 Area | BSRAM/LUT/FF | main 192 SP; всего ≤ 235/340; ΔLUT < 1 % (OOC mapping) |
| G7 OOC chain | `tools/netlist_ltp.py` | ни одна новая цепь не длиннее текущего лимитера ядра; MMU→reg и reg→BSRAM измерены |
| G8 MMU | paged/direct equivalence | fault/cause/addr/ref/mod совпадают; fault-порядок |
| G9 Boot | cold boot | 21 слово, drain, первый fetch `1A7FFB038602` |
| G10 Debug | debug mux | debug-чтение не завершает CPU-транзакцию; страница обновляется |

---

## 6. Риски и mitigation

| # | Риск | Вероятность/эффект | Mitigation |
|---|---|---|---|
| 1 | **BSRAM не держит 66.666 МГц** (макрос, не RTL-контракт) | средняя/блокер | vendor STA BSRAM; fallback: 2-тактовое чтение (1 слово/2 такта, всё ещё 2× лучше текущего); не заявлять 1/такт до отчёта |
| 2 | **MMU 32:1 + protection + add не закрывается на 15 нс** | средняя/блокер | `MMU_PIPE=1` (регистр paddr); если не хватает — разбить на 2 стадии (vpn reg → PTE reg), +1 такт, in-flight queue 3 |
| 3 | **Forwarding scan 8×48 не закрывается** | средняя | параллельные компараторы + priority mux; fallback: регистр `fwd_hit` + 1 такт только на hit |
| 4 | **Store→fetch stale** (self-modifying) | высокая/ISA-баг | forward fetch из очереди + flush in-flight fetch; directed-тест; boot |
| 5 | **Fault-порядок** (fault обгоняет нормальный ответ) | средняя/ISA | fault как запрос через stage R/S; тест mixed fault/normal |
| 6 | **Boot drain** (CPU стартует до слива очереди) | средняя/ boot | `mem_pipe_idle` в `ST_DRAIN`; тест 21 слова |
| 7 | **Ghost fetch после redirect** | средняя/ ISA | `fetch_flush_i` + маска/epoch; IF очищает теги; тест branch после fetch |
| 8 | **Текущий `PIPE_CORE=1` + bus уже не работает** | высокая/ liveness | это и есть P0: valid/accept вместо no-reissue; тест G3 |
| 9 | **CPU-ядро 20.31 МГц OOC** | высокая/ вне scope | память не даёт 66.666; отдельная конвейеризация ядра; не заявлять fmax |
| 10 | **OSS flow не умеет 66.666/PLL/clock groups** | высокая/ вне scope | vendor Gowin EDA для S4; в OSS — только simulation/OOC на низкой частоте |
| 11 | **Area/DFF** | низкая | новый pipe заменяет bus+controller; queue та же; измерить OOC mapping |
| 12 | **Service/DMA no-reissue** | средняя | busy-флаг в pipe; старый arbiter сохраняет latch; тест DMA, который держит req |
| 13 | **Debug starvation** | низкая | документировать; страница MEMORY обновляется реже; не функциональная потеря |
| 14 | **Reset/clear ghost** | средняя | `clear_i` чистит stage/queue/маски; тест reset во время транзакции |

---

## 7. Этапы внедрения и откат

| Этап | Что | Ворота |
|---|---|---|
| **P0** | `besm6_mem_pipe` + `besm6_mmu_pipe` + `fetch_accept`/in-flight + `MEM_PIPE=1`/`MMU_PIPE=1` для 64K BSRAM | G1–G3, G5 (lockstep), G9; directed TB |
| **P1** | Boot drain (`mem_pipe_idle`), fault-through-pipe, fetch_flush, debug compatibility, service/DMA | G8–G10; `test_besm6_soc_complete`, boot, service |
| **P2** | Half-word reuse (word-fetch + dual-half push + `fifo_skip_half`), локальный store→load forward | отдельные directed-тесты; CPI/энергия; не блокирует P0 |
| **P3** | Vendor STA BSRAM/MMU/pipe; CPU-domain OOC; 66.666 PLL | vendor setup/hold; **без полного 138K P&R в этой работе** |

Откат: `MEM_PIPE=0`, `MMU_PIPE=0`, `FETCH_PIPE=0` возвращают текущую машину
байт-в-байт; старые `besm6_bus`/`besm6_mem_controller`/MMU не меняются.
Новые модули и тесты остаются в дереве, но не инстанцируются.

---

## Приложение A. Измеренные эксперименты (не закоммичены)

Все TB — временные, в `%TEMP%\opencode`; RTL не менялся.

1. **`besm6_bus + controller + BSRAM`, одиночные fetch/load/store:**
   `FETCH start=5 ready=9` (4 фронта = ready-high в N+3), `LOAD start=27
   ready=31`, `STORE start=23 ready=25` (posted). Интервал шины при снятии
   `req` на 1 такт — 4.
2. **`controller + BSRAM` без bus:** fetch `edges=2`, load `edges=3` в этом
   TB (load стартует сразу после fetch и может ждать IDLE); в установившемся
   режиме RTL-контроллер — 2 такта latency / 3 такта интервал. Подтверждает,
   что bus добавляет такт(ы).
3. **`besm6_bus` с удержанием `req` 20 циклов:** 4 fetch за 89 циклов, по
   одной на снятие `req`; подтверждает no-reissue latch.
4. **`besm6_pipe_if + fetch FIFO + bus + controller + BSRAM`, 200 циклов,
   потребитель читает каждый цикл:** 1 push/pop, `fifo_count=0`, `if_req=1`,
   `f_ready=0`, `bus_state=IDLE`; подтверждает liveness-баг для
   `PIPE_CORE=1`.
5. **Lockstep TB `besm6_cpu_top_pipe_lockstep` с controller + comb RAM:**
   17 retired, 38 fetch-транзакций, 100 циклов; подтверждает отсутствие
   half-reuse и то, что 2.9194 — не SoC-шина.

## Приложение B. Точные сигналы/порты, которые надо добавить

| Модуль | Новые сигналы |
|---|---|
| `besm6_mem_pipe` | `fetch_valid_i`, `fetch_accept_o`, `fetch_ready_o`, `fetch_flush_i`, `data_valid_i`, `data_accept_o`, `service_*`, `mem_*`, `idle_o`, `queue_count_o` |
| `besm6_mmu_pipe` | `accept_o`, `valid_o`, `consume_i`, `paddr_o`, `fault_o/cause/addr`, CSR |
| `besm6_mmu_paged` | `update_i` (гейт ref/mod) |
| `besm6_soc_complete_top` | `MEM_PIPE`, `MMU_PIPE`; `fetch_mmu_valid/consume`, `data_mmu_valid/consume`, `mem_pipe_idle`, `fetch_flush` |
| `besm6_cpu_top_pipe`/`core_pipe` | `fetch_accept_i`, `fetch_flush_o`, `FETCH_PIPE` |
| `besm6_pipe_if` | `fetch_accept_i`, `fetch_flush` (вход), `fifo_count_i`, in-flight tags |
| `besm6_pipe_mem_if` (P2) | `forward_available_o` |

---

## Приложение C. Почему не dual-port BSRAM

`besm6_mem_debug_mux.sv:3-5` документирует: true dual-port удваивает блоки
(32K×48: 96 → 192 DPB). Для 64K это 192 → 384 блока, а бюджет 138K — 340.
Поэтому единственный путь — pipelined single-port. Новый pipe не добавляет
BSRAM: main 64K остаётся 192 SP, суммарно 235/340 (запас 105). Это не
меняется.

---

## Приложение D. Что не входит в эту работу

- 66.666 PLL/PLLA, BUFG/HCLK, `create_generated_clock`/clock groups — vendor
  EDA; см. `docs/domain-split-66mhz.md` §5–6.
- Конвейеризация CPU-ядра с 20.31 МГц OOC до 66.666 — отдельная программа.
- Полный 138K synthesis/P&R — запрещён в этой задаче.
- DDR3/ext SRAM 128K — остаётся на legacy `besm6_mem_controller`.
- Half-word reuse и локальный forward — P2, не блокируют P0.
