# SoC: top, память и блоки

Сводный документ по SoC: официальный top-level, карта памяти/IRQ/DMA и
инвентарь блоков с интеграционным статусом. Адреса — **словные** (48-битное
слово), не байтовые.

Схемы SoC и процессора — [`architecture-diagrams.md`](architecture-diagrams.md);
актуальная матрица доказательств — [`status.md`](status.md).

Источники и их коммит-базы (сохранены по разделам):

| Раздел | Дата | Коммит-база |
|---|---|---|
| Официальный top | 30.11.2026 | `5c398e0` |
| Память / IRQ / DMA | 01.12.2026 | `aa04645` |
| Блоки и статус | 02.12.2026 | `41b89c8` |

Флаги проекта остаются: `verified=false`, `hardwareOsBootProven=false`,
`timingStatus=unknown`.

---

## 1. Официальный SoC top

### Решение

Официальный (единственный) top-level для интеграции — **`besm6_soc_complete_top`**
(`sv/rtl/besm6_soc_complete_top.sv`). Только `besm6_soc_complete_top` является
official integration target: его source list, тестбенч
`sv/tb/tb_besm6_soc_complete.sv` и `tests/test_besm6_soc_complete.py` задают
контракт SoC.

`besm6_soc_complete_top` объединяет в одном топе:

- CPU (`besm6_cpu_top`/`besm6_core`) с fetch/data MMU;
- `besm6_bus` + `besm6_mem_controller` + SRAM;
- boot ROM (`besm6_boot_rom`), boot copy (`besm6_boot_copy`) и service arbiter;
- hosted wrapper (`besm6_xc_wrapper`) с math/print/media;
- IRQ controller и supervisor;
- peripheral bridge с реальными UART и timer.

Остальные SoC top-ы ниже — **validation/legacy slices**. Они сохраняются для
регрессии и изолированной отладки, но не являются официальной целью интеграции.
Новые работы по SoC ведутся в `besm6_soc_complete_top` и его листовых блоках;
slice-топы не должны получать новую функциональность «в обход» complete top.

### Validation/legacy slices

| Top | Тип | Назначение | Граница |
|---|---|---|---|
| `besm6_soc_top` | validation/legacy slice | Первый интеграционный срез: `besm6_cpu_top → besm6_bus → besm6_mem_controller → SRAM`, boot ROM read-overlay, IRQ/supervisor/MMU как статус/bypass. | Не содержит hosted-сервисов, реальной периферии и MMU в address path; не official target. |
| `besm6_soc_full_top` | validation/legacy slice | `besm6_soc_top` + `besm6_xc_wrapper` + внешняя media-memory: проверка hosted-сервисов через CPU xc-порт. | Нет boot copy, MMU path и реальной периферии; не official target. |
| `besm6_soc_boot_top` | validation/legacy slice | Cold-start plumbing: ROM → `besm6_boot_copy` → service bus → RAM → CPU start `K=1032/H=0`, 21 слово. | Доказывает только 21-словный bootstrap, не MONSYS OS boot; не official target. |
| `besm6_soc_mmu_top` | validation/legacy slice | MMU в реальном address path: две `besm6_mmu` (fetch/data) между CPU и bus, registered fault response, remap/protection. | Нет сервисов, периферии и boot copy; не official target. |
| `besm6_soc_periph_top` | validation/legacy slice | `besm6_soc_top` + bridge + реальные UART/timer + timer IRQ → CPU, vector `0x141`. | `sys_*`-доступ к CSR; нет hosted media/boot copy; не official target. |
| `besm6_soc_dram_top` | validation/legacy slice | `besm6_soc_top` + `besm6_dram_ctrl` + DRAM pins/CSR: functional DRAM integration, refresh, arbitration. | Не JEDEC-complete, без ECC/electrical signoff; не official target. |
| `besm6_soc_monsys_top` | validation wrapper | Оборачивает complete top и подключает конфигурацию MONSYS-диска для loader-теста. | Не отдельный official integration target и не доказательство полного OS boot. |

Все перечисленные top-ы — **validation/legacy slices**, а не альтернативные
официальные SoC-топы.

### Правила согласованности

- Если slice-топ и `besm6_soc_complete_top` расходятся, приоритет у complete top.
- Slice-топы не удаляются, пока их directed-тесты входят в baseline; их можно
  пометить legacy и вывести из активной интеграции позже.
- Документация не должна называть slice-топ «главным» или «официальным» SoC.
- Карта памяти, IRQ и DMA-контракт — в разделе 2 этого документа.
- Разделение synthesizable RTL, hosted-моделей и simulation-only конструкций —
  в [`rtl-status.md`](rtl-status.md).

### Provisional: service fabric

Guest MMIO и внешний DMA добавлены в `besm6_soc_complete_top` через
`besm6_service_arbiter.sv` и `besm6_guest_mmio.sv`, но этот ABI считается
**provisional**: source of truth — `sv/rtl/besm6_soc_complete_top.sv` (секции
Service/DMA и Peripheral bridge), `sv/rtl/besm6_service_arbiter.sv`,
`sv/rtl/besm6_guest_mmio.sv` и `sv/rtl/besm6_xc_wrapper.sv` (`*77`
MMIO_SET_ADDR/MMIO_WRITE/MMIO_READ). `tests/test_besm6_service_fabric.py`
проверяет directed-сценарии, но guest MMIO/DMA остаётся provisional, а не
полностью закрытым контрактом.

---

## 2. Память, MMU, boot ROM, media, MMIO, IRQ и DMA

### Память CPU

- Физическая память CPU: **32K × 48** слов (`32768` слов по 48 бит).
- Адрес CPU: **15 бит** (`[14:0]`), это word address.
- Системная шина: **24-битный** word address (`[23:0]`) для service/MMIO.
- `besm6_mem_controller` обслуживает регион 32K слов; адрес 0 в CPU читается
  как ноль, запись по нему подавляется в `besm6_memory_if`.
- Внешняя память media (drum/disk) — отдельное 21-битное пространство, не
  часть CPU-памяти; см. ниже.

### MMU: виртуальная карта страниц

- Виртуальный адрес: `{vpage[4:0], offset[9:0]}`, 15 бит.
- Физический адрес страницы: `{ppn[8:0], offset[9:0]}`, 19 бит.
- Запись page map: 13 бит `{supervisor, execute, write, read, ppn[8:0]}`.
- Таблица физически хранит 64 записи, но 15-битный `vaddr[14:10]` выбирает
  только записи 0..31; 32..63 зарезервированы/недостижимы.
- Lookup комбинационный: без page walk и TLB. `bypass_i=1` даёт identity map
  без fault-ов.
- Fault-коды: unmapped, supervisor, ROM-write, read/write/execute, bad access.
  При fault `paddr_o`/`sys_addr_o` равны нулю.
- Две MMU (fetch и data) получают одну и ту же CSR-запись, поэтому software
  видит одну карту. `sys_addr_o` — 24-битный системный адрес (zero-extended
  19-битный paddr).

### Boot ROM и reset

- Loader: **12 слов** по адресам **1032..1043** (octal `2010..2023`).
- Table: **9 слов** по адресам **1536..1544** (octal `3000..3010`).
- Всего 21 слово; `besm6_boot_rom` хранит их как localparam-константы.
- Reset vector: **`K=1032`, `H=0`** (левая половина слова).
- `besm6_boot_copy` копирует 21 слово в SRAM через service bus; overlay
  read port активен только пока CPU удерживается в bootstrap, и отключается
  до первого fetch из SRAM.

### Media: внешняя карта drum/disk

- **24 drum** × **32768** слов = `786432` слов = `21'hC0000`.
- Dynamic volume catalog: **3** слота, каждый — dense disk **288** зон ×
  **1024** слова = `294912` слов. Слот `s` начинается с
  `21'hC0000 + s * 294912`.
- Отдельная writable physIo-копия: ещё 294912 слов с базы `21'h198000`.
  Итого `MEDIA_WORDS = 1966080 = 21'h1E0000` слов, 21-битный media-адрес.
  В C# `MapDrumToDisk` создаёт копию bootstrap-диска: E57 RELEASE не снимает
  её, запись в physIo не изменяет обычный диск. Simulation-модель
  инициализирует physIo из `+DISK` (slot 0). На аппаратном интерфейсе
  **внешняя среда должна подготовить обе области**; RTL сам не копирует
  изображение при конфигурации.
- Hosted-отображение по умолчанию: drum unit 17 → physIo-копия bootstrap
  disk 24 (`MapDrumToDisk(17, 24)`); disk units **24..55**. `E57 ASSIGN`
  берёт unit из `M[13]`, затем сканирует внешний каталог через
  `volume_query_req/index/ack`, `volume_query_id/present/writable`.
  Успешный mount возможен только для present-слота с точным `tape_id`;
  отсутствие тома — явный trap, а не успешный ответ. Выбранный слот входит
  в E70 media-адрес; несколько unit’ов могут одновременно ссылаться на
  разные слоты.
- E57 file mounts (`FILE_OPEN`/`SCRATCH_OPEN`) привязываются к dense slot;
  `FILE_SEARCH`/`FILE_OPEN` reply-поля и ошибки `0/8/16` соответствуют C#.
  E70 для file/scratch-изображений использует C#-семантику: чтение за
  границей зоны zero-fill, запись за границей/в read-only drop. Структурные
  ошибки (unit/slot/catalog) остаются trap. E57 ASSIGN с write-битом на
  read-only catalog volume по-прежнему explicit trap.
- E70 на незамонтированный disk unit выполняет C# lazy `MountTape(0, unit)`:
  пустой read-only 288-zone образ в свободном catalog slot; если свободного
  слота нет — trap. Внешний слот-allocator может использовать
  `media_slot_owned_mask_o` и attach/release notifications.
- В симуляторе `besm6_media_mem_sim` слоты задаются
  `+VOLUME0..2=<hex>`, `+VOLUME<n>_ID=<hex>`, `+VOLUME<n>_RW=0|1`,
  `+VOLUME<n>_PRESENT=0|1`; legacy `+DISK` загружает slot 0 и physIo.
  Три слота — явно заданная граница текущей модели; больший каталог требует
  расширения адресов/портов.

### Peripheral bridge / MMIO

- База: **`0xFF0000`**, 24-битные word addresses.
- Декодирование: `addr[23:12] == 12'hFF0`, окно — `addr[11:8]`.
- Окна bridge:

| Окно | Адрес | Назначение |
|---|---|---|
| 0x0 | `0xFF0000` | supervisor CSRs (profile, service bitmap, fault log/status) |
| 0x1 | `0xFF0100` | IRQ CSRs: `+0` mask, `+1` pending (W1C), `+2` vector base, `+3` ack, `+4` status |
| 0x2 | `0xFF0200` | MMU CSRs: page index/entry, control, ROM base/end |
| 0x3 | `0xFF0300` | timer CSR model (count/compare/control/status) |
| 0x4 | `0xFF0400` | UART CSR model (divider/TX/RX/status/control) |
| 0x5 | `0xFF0500` | debug ID/control/status |
| 0x6, 0x7 | `0xFF0600`, `0xFF0700` | reserved → error |
| 0x8 | `0xFF0800` | math peripheral request window |
| 0x9 | `0xFF0900` | print peripheral request window |
| 0xA | `0xFF0A00` | media peripheral request window |
| 0xB | `0xFF0B00` | **реальный UART** request window |
| 0xC | `0xFF0C00` | **реальный timer** request window |
| 0xD..0xF | `0xFF0D00..0xFF0F00` | reserved → error |

- CSR-модели timer/UART (`0xFF0300`, `0xFF0400`) и реальные блоки
  (`0xFF0B00`, `0xFF0C00`) — разные окна; реальные UART/timer подключены к
  request-портам bridge.
- Любой другой 24-битный адрес вне MMIO-карты и вне 32K CPU-региона даёт
  `error_o=1` (не silent success) и попадает в supervisor fault log.
- CPU не имеет 24-битного load/store: MMIO доступен только через
  service/extracode path (см. DMA ниже), не через 15-битный операнд.

### IRQ path

Путь для реального timer:

```text
timer compare/match -> bridge irq_src_i[0] -> bridge aggregate irq
  -> SoC irq_ctrl source 0 -> CPU irq
```

- `besm6_irq_ctrl` — 8 level-источников с синхронизацией, mask, pending,
  приоритетом и vector.
- Внешний vector: **`0x141`** (9-битное поле, octal `0501`); в проверенной
  конфигурации software пишет `0x141` в vector base CSR bridge (`0xFF0102`).
  `irq_vector_o = base + selected_index`; при отсутствии pending
  `irq_valid_o=0`.
- CPU входит в handler на `K=0x141`, `H=0`, `supervisor=1`, возврат — через
  `IJ reg=3` на сохранённый K.
- `mask` (`0xFF0100`): 1 = разрешён; `visible = pending & mask`.
- `pending` (`0xFF0101`): чтение — состояние, запись 1 очищает бит (W1C).
  Pending ставится по фронту/уровню источника после синхронизации.
- `ack` (`0xFF0103`): запись 1 даёт однотактовый `irq_ack`, снимающий
  highest-priority pending. Повторный `ack` при удержании обслуживает
  следующий приоритет.
- `status` (`0xFF0104`): `{valid,index}` выбранного источника.
- Bridge владеет per-source mask/pending/vector CSRs; SoC `irq_ctrl` владеет
  синхронизацией, latching, приоритетом и CPU acknowledge.

### DMA и владение service-шиной

На `besm6_bus` ровно один service master port; им владеет
`besm6_service_arbiter`. Три мастера:

| Приоритет | Мастер | Владение |
|---:|---|---|
| 1 | `besm6_boot_copy` | эксклюзивно во время boot (`boot_active_i=1`); 21 слово не прерывается |
| 2 | `besm6_xc_wrapper` | post-boot hosted service traffic, статический приоритет над внешним DMA |
| 3 | внешний DMA (`ext_service_*`) | post-boot; во время boot ждёт; starvation escape после `STARVE_LIMIT=8` циклов |

- Один outstanding transaction; payload стабилен до `ready`; `ready_o` —
  однотактовый импульс; после completion мастер блокируется, пока не снимет
  `req` (нет двойного completion).
- Service/DMA адреса — физические 24-битные; MMU CPU их не транслирует.
- `owner_o`: 0 = нет владельца, 1 = boot, 2 = wrapper, 3 = внешний DMA.
  `grant_o` — one-hot `{external, wrapper, boot}` в такте выбора; на top
  `ext_service_grant_o` соответствует биту external. `busy_o` отмечает
  активную транзакцию, а не только такт grant.
- Guest MMIO: CPU 15-битный, поэтому используется `*77` ABI
  `MMIO_SET_ADDR` / `MMIO_WRITE` / `MMIO_READ` из `besm6_xc_wrapper`;
  `besm6_guest_mmio` арбитрирует guest path и внешний `sys_*` master на
  единственный slave-порт bridge. Ошибка bridge → trap.

#### `*77` guest MMIO (provisional)

`EA[3:0]`: 0 — записать `A[23:0]` в регистр адреса, не меняя A; 1 —
записать `A[47:0]` по сохранённому адресу; 2 — прочитать слово в A; 3..15 —
trap/unsupported. `EA[14:4]` игнорируются. Адрес сбрасывается при reset/clear;
перед первым чтением или записью software должен задать его. Неполные доступы
не предусмотрены: `be=6'h3F`, `size=0`. Это hosted service через dispatcher,
не 24-битный load/store CPU и не утверждение о историческом ABI.

#### Provisional ABI

Guest MMIO и внешний DMA ABI — **provisional**. Source of truth:
`sv/rtl/besm6_soc_complete_top.sv` (секции Service/DMA bus ownership и
Peripheral bridge), `sv/rtl/besm6_service_arbiter.sv`,
`sv/rtl/besm6_guest_mmio.sv`, `sv/rtl/besm6_xc_wrapper.sv` (`*77`). Тест
`tests/test_besm6_service_fabric.py` проверяет directed-сценарии; это не
исчерпывающая верификация ABI.

### Границы раздела памяти

Это функциональный контракт RTL/симуляции. Нет native MONSYS boot, нет
синтеза/STA/fmax/площади и нет chip/board readiness; флаги
`verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.

---

## 3. Блоки: инвентарь и интеграция

Текущий HEAD: `41b89c8`. Полный suite на текущем дереве —
**348 ran, 346 OK, 2 skipped, 0 failures/errors**; clean checkout —
**345 ran, 337 OK, 8 skipped, 0 failures**; fast CI — **24 ran, 0 skipped**.
Статус ниже — по исходникам, компиляции Icarus и directed/unit-тестам; это
**не** синтез, **не** timing closure и **не** доказательство hardware boot.
Слова «wired» означают «собран в проверенный top»; официальный SoC top —
`besm6_soc_complete_top`, остальные SoC top-ы — validation/legacy slices
(раздел 1).

Текущее рабочее дерево: `python -X utf8 -m unittest discover -s tests` →
**348 ran, 346 OK, 2 skipped, 0 failures/errors**. Оба skip — opt-in long
pipeline `.dub` (`BESM6_PIPE_DUB=1`, `BESM6_PIPE_DUB_HELLO=1`), не missing
fixtures. Ранее полный Dhrystone `NUMBER=1` без `+DEBUGCONT` — **PASS**:
28 631 843 такта, 7 001 021 retired, память 32768 слов, 0 отличий. В рабочем
дереве service-fabric тесты и media directed-тест с динамическими томами
проходят; pipeline-прогон Dhrystone после retimed FPU закрыт (13/13, см. ниже).

Golden hosted `.dub`: **13/13 PASS** exact на двух независимых полных прогонах
(`b8b964d`, `97f8a70`), 0 TIMEOUT/UNSUPPORTED/TOOL_ERROR. Verilator lint
текущего дерева — **0 warning'ов** (`c577dcf`); исторические 180/204 — не
текущий статус. Full-top Slang — 1 warning (async load `p_attach.i` в
`besm6_media.sv:1121`), 0 problems; CPU-only — 0/0.

Терминология: C-active — историческое ApplyC; сигнал в RTL — `c_active`.

### Инвентарь

| Группа | RTL | Что реализовано | Проверка | Статус |
|---|---|---|---|---|
| Функциональное ядро / базовый RTL | `besm6_pkg.sv`, `besm6_decoder.sv`, `besm6_alu.sv`, `besm6_address_unit.sv`, `besm6_arch_regs.sv`, `besm6_memory_if.sv`, `besm6_control.sv`, `besm6_core.sv`, `besm6_fpu.sv`, `besm6_extracode.sv`, `besm6_xc_wrapper.sv`, `besm6_machine.sv` | 50 архитектурных команд; 80 канонических кодов декодера, фазы RPK→PVR→SPOP→IZOP→RETIRE, 52-битное АЛУ/FPU, архитектурные регистры, store buffer, hosted service boundary; реальные `*67`/E67 watchpoints (arm, fetch/memory hit, abort redirect) в `besm6_core` + `besm6_xc_wrapper` | базовые RTL/ISA/smoke-тесты; 3 unit-теста E67 (`mode0 fetch`, `mode1 store/redirect`, `C/C-active`); исторически 65→80 unittest OK, 2 skipped | **Функциональный RTL** в hosted/diagnostic-стенде; не native boot, не синтезирован |
| Шина + контроллер памяти | `besm6_bus.sv`, `besm6_mem_controller.sv` | arbiter fetch/data/service, refresh hook с наивысшим приоритетом и starvation promotion, один outstanding, 32K×48, 8-entry posted store queue, store-to-load forwarding, hook write-protect/refresh | directed `tb_besm6_bus`: **119 checks**; короткие фикстуры через `besm6_soc_top` | wired в первый SoC-срез (CPU fetch/data + SRAM); refresh/service/page hooks пока tie-off/наружу |
| MMU / защита | `besm6_mmu.sv` | 64 записи page map (из 15-битного адреса доступны 0..31), read/write/execute/supervisor, ROM-window write fault, комбинационный lookup без TLB/page walk | directed `tb_besm6_mmu`: **40 checks**; MMU status/bypass в `besm6_soc_top` | интегрирован в SoC как статус/bypass; трансляция в fetch/data path — отдельный трек |
| IRQ + supervisor | `besm6_irq_ctrl.sv`, `besm6_supervisor.sv` | 8 level-источников с синхронизацией, mask/pending/priority/vector; profile native/hosted, service-present bitmap, privilege save/restore, fault log; native IRQ entry/return в CPU | `tb_besm6_irq`: **18 cases**; `tb_besm6_irq_native` PASS; `tb_besm6_soc_irq` PASS; timer IRQ в complete top | IRQ controller wired в `besm6_soc_top` и `besm6_soc_complete_top`; supervisor — hosted/status; полный live privilege cycle ещё не замкнут |
| DRAM | `besm6_dram_ctrl.sv` | closed-row RAS/CAS, CSR tRCD/tRAS/tRP/tCAS, CBR refresh по 4 банкам, арбитраж CPU/DMA со starvation promotion, wait-state интерфейс | directed `tb_besm6_dram`: **60 checks**; `tb_besm6_soc_dram` smoke+refresh PASS | wired в `besm6_soc_dram_top` (CPU→bus→MC→DRAM); не JEDEC-complete и не hardware timing; в complete top не включён |
| UART + timer | `besm6_uart.sv`, `besm6_timer.sv` | 8N1 RX/TX с CSR-делителем и frame-error; 64-bit free-running counter, compare и sticky IRQ | directed `tb_besm6_periph`: **24 cases** | реальные UART/timer wired в `besm6_soc_periph_top` и `besm6_soc_complete_top` (окна `0xFF0B00`/`0xFF0C00`) |
| Boot ROM + copy | `besm6_boot_rom.sv`, `besm6_boot_copy.sv` | 12 loader-слов (1032..1043) + 9 table-слов (1536..1544), reset vector `K=1032, H=0`, overlay read port, copy loader через service-шину | `tb_besm6_boot`: **271 checks**; `tb_besm6_boot_copy` PASS; `tb_besm6_soc_boot` PASS | overlay и copy wired в `besm6_soc_boot_top` и `besm6_soc_complete_top`; 21-словный cold-start, native MONSYS boot ещё не доказан |
| CPU top | `besm6_cpu_top.sv` | frozen boundary вокруг `besm6_core`: fetch/data req-ready, xc-порт, debug E67, retire/halt/trap, native IRQ entry/return | unit + smoke; `tb_besm6_irq_native` PASS | Step 1: только полные 48-битные слова, упрощённый fetch error path; IRQ закрыт directed-тестом |
| Pipeline CPU (экспериментальный) | `besm6_core_pipe.sv`, `besm6_cpu_top_pipe.sv`, `besm6_pipe_hazard.sv`, `besm6_pipe_if.sv`, `besm6_pipe_mem_if.sv` | IF/ID/EX/MEM-WB, fetch redirect на всё время extracode, operand store buffer, IRQ/debug/fault/STOP | **30** pipeline-тестов; **80/80** канонических кодов декодера; **13/13** pipeline `.dub` PASS exact (10 до retimed FPU, 3 Dhrystone после) | экспериментальный, не default (`-DBESM6_PIPE_CORE`); **13/13** real pipeline `.dub`; агрегатный CPI 2,776 |
| SoC top | `besm6_soc_top.sv` | `besm6_cpu_top → besm6_bus → besm6_mem_controller → SRAM`; ROM overlay, IRQ controller, supervisor status, MMU bypass | `tb_besm6_soc`: short fixtures; `tb_besm6_soc_irq` PASS | validation/legacy slice; IRQ/supervisor/MMU-status интегрированы; hosted services, MMU path, полная периферия ещё не в топе |
| SoC DRAM top | `besm6_soc_dram_top.sv` | `besm6_soc_top` + `besm6_dram_ctrl` + DRAM pins/CSR | `tb_besm6_soc_dram`: smoke через DRAM, refresh, 0 timing violations | validation/legacy slice; functional integration; нет JEDEC/ECC/electrical signoff |
| Peripheral bridge | `besm6_periph_bridge.sv` | один system-bus slave, 6 CSR window, unmapped error, byte/half enables, request/done к math/print/media/UART/timer | directed `tb_besm6_periph_bridge`: **78 cases** | wired в `besm6_soc_periph_top` и `besm6_soc_complete_top`; guest MMIO — provisional service-fabric ABI |
| Full SoC + hosted services | `besm6_soc_full_top.sv` | `besm6_soc_top` + `besm6_xc_wrapper` + внешняя media-memory; CPU xc → wrapper → service memory | `tb_besm6_soc_full`: hello `2D 42 FE`, smoke data | validation/legacy slice; сервисы wired в один top; boot copy/MMU path/peripherals пока отдельными топами |
| Cold boot top | `besm6_soc_boot_top.sv` | boot ROM → `besm6_boot_copy` → service bus → RAM → CPU start `K=1032/H=0` | `tb_besm6_soc_boot`: 21 слово, первый fetch из RAM, 0 trap | validation/legacy slice; доказывает cold-start plumbing, не полный MONSYS OS boot |
| MMU path top | `besm6_soc_mmu_top.sv` | две MMU (fetch/data) между CPU и bus, registered fault response, page remap/read/write protection | `tb_besm6_soc_mmu`: bypass, translation, remap, FC_READ/FC_WRITE | validation/legacy slice; MMU реально в address path; объединение с сервисами/периферией — в complete top |
| Peripheral SoC top | `besm6_soc_periph_top.sv` | `besm6_soc_top` + bridge + real UART/timer + timer IRQ → CPU | `tb_besm6_soc_periph`: 52 cases, ack=1 vector=0x141 | validation/legacy slice; CSR-доступ через `sys_*`; guest MMIO — provisional |
| **Unified complete SoC** | `besm6_soc_complete_top.sv` | CPU + MMU fetch/data + bus/MC + boot ROM/copy + hosted wrapper/media + IRQ/supervisor + bridge/UART/timer в одном топе | `tb_besm6_soc_complete`: boot 21 слово, hello `2D 42 FE`, MMU remap, timer IRQ `ack=1 vector=0x141`; 10 тестов | **официальный top / official integration target**; guest MMIO и внешний DMA ABI — provisional, source of truth `besm6_soc_complete_top.sv` |
| Hosted сервисные тайлы | `besm6_math.sv`, `besm6_print.sv`, `besm6_media.sv` | `*50..*56`, `*64` line buffering + deferred finish, `*57/*70/*71` disk/drum; media через внешний memory-port, parameterized E57 catalog, file catalog, units 24..55, lazy E70 mount, E57 floor, register-relative E71 | media TB PASS (dynamic catalog, file binding, lazy mount, units 24..55, physIo, E57 floor/E71 regs); print TB **58 checks**; wrapper/machine hello/smoke | media-массивы убраны; full/complete top с сервисами собран; это functional/hosted модель, не hardware peripheral |

### Ключевые результаты

Ключевой результат: полный Dhrystone `NUMBER=1` **без `+DEBUGCONT`** проходит
через реальные `*67`/E67 watchpoints: 28 631 843 такта, 7 001 021 retired,
память 32768 слов, 0 отличий, GOST pass line. Это hosted/diagnostic fixture
boot, не native MONSYS boot. См. [`rtl-status.md`](rtl-status.md)
и [`regression.md`](regression.md).

BEMSH на hosted machine-стенде с динамическим томом `tapes/bemsh.739` также
дошёл до STOP: 1 043 000 retired, K/H/A/Y/R/C и M0..M15 совпали, 0 отличий в
32768 словах памяти, 2138/2138 символов вывода совпали с C#. Это проверка
функциональной hosted-модели, а не native MONSYS OS boot.

MONSYS cold boot с реальным job `examples/assem.dub` (drum 1 job-card + MONSYS
disk) прошёл полностью: **880 206 retire-границ**, `MEMORY_OK words=32768`,
`OUTPUT_OK chars=1302`, включая `HELLO, WORLD!`. Это hosted job path, не native
OS boot; native dispatch/IRQ/guest handlers ещё не доказаны.

Конвейер M1–M4b2c закоммичен: **80/80** канонических кодов декодера, **30**
pipeline-тестов; `examples/assem.dub` PASS CPI **2.916**, `examples/b/hello.dub`
PASS CPI **3.025** на `--pipe-core`; **13 из 13** real pipeline `.dub` PASS
exact (10 до retimed FPU, 3 Dhrystone после), агрегатный CPI **2,776**; это
union трёх прогонов (main 6, small 5 с дубликатом `bemsh`, remaining Dhrystone
3), не один `summary.json`. Wall-clock Icarus на раннем `assem`: golden
**276,22 s** против pipeline **651,89 s** (3 737 457 и 2 566 302 такта, CPI
4.246 против 2.916) — историческая точка до M4b2c; после retimed FPU не
перемерялся. Конвейер улучшает архитектурный CPI, но не event-driven wall-clock.

Formal-контур (`c4da371`, расширение 26-задачного на `4df9292`): **36 задач —
26 PASS, 2 UNKNOWN (SMT induction), 8 ожидаемых FAIL** (negative controls).
Очередь памяти доказана unbounded композиционным PDR
(`mem_queue_inv_pdr` + `mem_queue_prove_pdr`); прямой монолитный PDR остаётся
UNKNOWN. Это safety, не coverage closure.

Микрокодовый пилот E64 finish — **NO-GO** (+31.7 % generic-ячеек, +59.1 % FF,
+4..+5 тактов на символ); микрокодовый трек остановлен.

### Что не доказано

- native MONSYS boot и полный аппаратный cold boot; native MONSYS OS boot
  официально **вне scope** (решение 01.12.2026);
- интегрированный CPU + шина + MMU path + DRAM + все peripherals;
- синтез, STA/timing closure, fmax, площадь, pinout, BOM;
- electrical qualification и chip/board readiness; FPGA/board исключены,
  физического ленточного контроллера нет (`besm6_media` — dense-модель);
- mapped synthesis/STA заблокированы отсутствием Liberty, OpenSTA, SDC и
  mapped netlist. Generic-числа: SoC 218 153 ячейки, CPU 180 831 ячейка /
  1 238 FF, конвейер с retimed FPU — 106 915 ячеек / 2 986 FF; это не LUT,
  не µm² и не fmax.

Флаги остаются: `verified=false`, `hardwareOsBootProven=false`,
`timingStatus=unknown`.

### Остаток работ и блокеры

Актуальная оценка оставшихся человеко-дней, область и допущения —
[`roadmap.md`](roadmap.md). Прежние проценты не имеют общей
измеряемой шкалы для текущего RTL/SoC и не являются критерием приёмки.

Блокеры, удерживающие оценку: guest MMIO и DMA реализованы и проходят directed
тесты, но ABI остаётся provisional; loader MONSYS при пустом барабане достиг
STOP и 76 174 границы сверены с C# по регистрам, памяти и 202 символам вывода;
полный OS boot не доказан; `NUMBER=10` в deferred-print режиме совпадает по
регистрам, памяти и полному тексту; BEMSH с реальным динамическим томом
совпадает по регистрам/M/памяти/выводу. Golden all-`.dub` и pipeline-прогон
закрыты **13/13** (`b8b964d`, `97f8a70` для golden; 10 примеров до retimed FPU
и 3 Dhrystone после для pipeline); hybrid-прогон 13/13 (вариант D) закрыт как
pre-screen; нет mapped synthesis/STA/FPGA results. Native boot, timing и
chip/board readiness не заявляются.

Легаси-метрика `readiness 38.4% → 38.4%` в `systemverilog-export.md` — старый
счётчик другого scope, не текущая оценка.

### Следующие gate-и

1. Согласовать provisional guest MMIO и DMA ownership/completion ABI.
2. Продлить эталонную сверку MONSYS и доказать OS boot или установить blocker.
3. Golden и pipeline all-`.dub` закрыты (13/13); hybrid-прогон 13/13 (вариант D)
   закрыт как pre-screen.
4. Устранить блокеры синтеза и выполнить STA с библиотекой и netlist; lint
   текущего дерева уже 0 warning'ов.

---

## Заменённые файлы

Этот документ консолидирует и заменяет три файла:

- `docs/official-top.md` — официальный `besm6_soc_complete_top`, validation/legacy
  slices, правила согласованности, provisional service fabric;
- `docs/memory-map.md` — память CPU, MMU, boot ROM, media, MMIO, IRQ и DMA;
- `docs/soc-blocks.md` — инвентарь блоков, результаты, non-claims и gate-и.

Содержимое сохранено без изменения контрактов: адреса, константы и имена
блоков перенесены как есть.
