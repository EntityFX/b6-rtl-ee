# SoC: top, память и блоки

Сводный документ по SoC: официальный top-level, карта памяти/IRQ/DMA и
инвентарь блоков с интеграционным статусом. Адреса — **словные** (48-битное
слово), не байтовые.

Схемы SoC и процессора — [`architecture.md`](architecture.md); актуальная
матрица доказательств — [`verification.md`](verification.md).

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
(`sv/rtl/soc/besm6_soc_complete_top.sv`). Только `besm6_soc_complete_top` является
официальной целью интеграции: его список источников, тестбенч
`sv/tb/tb_besm6_soc_complete.sv` и `tests/test_besm6_soc_complete.py` задают
контракт SoC.

`besm6_soc_complete_top` объединяет в одном топе:

- CPU (`besm6_cpu_top`/`besm6_core`) с fetch/data MMU;
- `besm6_bus` + `besm6_mem_controller` + SRAM;
- boot ROM (`besm6_boot_rom`), boot copy (`besm6_boot_copy`) и service arbiter;
- hosted wrapper (`besm6_xc_wrapper`) с math/print/media;
- IRQ controller и supervisor;
- peripheral bridge с реальными UART и timer.

Остальные SoC top-ы ниже — **validation/legacy слайсы**. Они сохраняются для
регрессии и изолированной отладки, но не являются официальной целью интеграции.
Новые работы по SoC ведутся в `besm6_soc_complete_top` и его листовых блоках;
slice-топы не должны получать новую функциональность «в обход» complete top.

### Валидационные/legacy слайсы

| Топ | Тип | Назначение | Граница |
|---|---|---|---|
| `besm6_soc_top` | validation/legacy слайс | Первый интеграционный срез: `besm6_cpu_top → besm6_bus → besm6_mem_controller → SRAM`, boot ROM read-overlay, IRQ/supervisor/MMU как статус/bypass. | Не содержит hosted-сервисов, реальной периферии и MMU в address path; не official target. |
| `besm6_soc_full_top` | validation/legacy slice | `besm6_soc_top` + `besm6_xc_wrapper` + внешняя media-memory: проверка hosted-сервисов через CPU xc-порт. | Нет boot copy, MMU path и реальной периферии; не official target. |
| `besm6_soc_boot_top` | validation/legacy slice | Cold-start plumbing: ROM → `besm6_boot_copy` → service bus → RAM → CPU start `K=1032/H=0`, 21 слово. | Доказывает только 21-словный bootstrap, не MONSYS OS boot; не official target. |
| `besm6_soc_mmu_top` | validation/legacy slice | MMU в реальном address path: две `besm6_mmu` (fetch/data) между CPU и bus, registered fault response, remap/protection. | Нет сервисов, периферии и boot copy; не official target. |
| `besm6_soc_periph_top` | validation/legacy slice | `besm6_soc_top` + bridge + реальные UART/timer + timer IRQ → CPU, vector `0x141`. | `sys_*`-доступ к CSR; нет hosted media/boot copy; не official target. |
| `besm6_soc_dram_top` | validation/legacy slice | `besm6_soc_top` + `besm6_dram_ctrl` + DRAM pins/CSR: functional DRAM integration, refresh, arbitration. | Не JEDEC-complete, без ECC/electrical signoff; не official target. |
| `besm6_soc_monsys_top` | validation wrapper | Оборачивает complete top и подключает конфигурацию MONSYS-диска для loader-теста. | Не отдельный official integration target и не доказательство полного OS boot. |

Все перечисленные top-ы — **validation/legacy слайсы**, а не альтернативные
официальные SoC-топы.

### Правила согласованности

- Если slice-топ и `besm6_soc_complete_top` расходятся, приоритет у complete top.
- Slice-топы не удаляются, пока их directed-тесты входят в baseline; их можно
  пометить legacy и вывести из активной интеграции позже.
- Документация не должна называть slice-топ «главным» или «официальным» SoC.
- Карта памяти, IRQ и DMA-контракт — в разделе 2 этого документа.
- Разделение synthesizable RTL, hosted-моделей и simulation-only конструкций —
  в [`verification.md`](verification.md).

### Provisional: сервисная фабрика

Guest MMIO и внешний DMA добавлены в `besm6_soc_complete_top` через
`besm6_service_arbiter.sv` и `besm6_guest_mmio.sv`, но этот ABI считается
**provisional**: источник истины — `sv/rtl/soc/besm6_soc_complete_top.sv` (секции
Service/DMA и Peripheral bridge), `sv/rtl/services/besm6_service_arbiter.sv`,
`sv/rtl/soc/besm6_guest_mmio.sv` и `sv/rtl/services/besm6_xc_wrapper.sv` (`*77`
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

### Периферийный мост / MMIO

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

### Часы реального времени (RTC)

`sv/rtl/soc/besm6_rtc.sv` — свободно идущие часы/календарь для `E50 067`
(`DATE*`) и `CTIME/STIME`:

- BCD-слово `E50_Date_Time`: decisec, sec, min, hour, day, month, year;
- `CLK_HZ` делится до 10 Гц; carry decisecond → second → minute → hour →
  day → month → year, с високосным февралём;
- `DATE_INIT` задаёт стартовую дату/время (по умолчанию
  `04.07.2024 23:45:56`, как в C# `HostedClockService` без wall clock);
- `besm6_math` получает `date_word_i` и `time_seconds_i`; `E50 067`
  возвращает дату RTC, `CTIME/STIME` — счётчик прошедших секунд;
- RTC встроен в `besm6_xc_wrapper` (параметр `CLK_HZ`, по умолчанию
  25 МГц). На плате без батарейки/CSR установки времени дата после
  включения стартует с `DATE_INIT` и идёт от сброса; для реальной даты
  нужен параметр сборки или отдельный CSR/порт установки;
- directed test: `tests/test_besm6_rtc.py` (нормальный день, 29.02.2024,
  01.03.2023, decisecond carry).

### Путь IRQ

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
`sv/rtl/soc/besm6_soc_complete_top.sv` (секции Service/DMA bus ownership и
Peripheral bridge), `sv/rtl/services/besm6_service_arbiter.sv`,
`sv/rtl/soc/besm6_guest_mmio.sv`, `sv/rtl/services/besm6_xc_wrapper.sv` (`*77`). Тест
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
| Шина + контроллер памяти | `besm6_bus.sv`, `besm6_mem_controller.sv` | арбитр fetch/data/service, refresh-hook с наивысшим приоритетом и starvation promotion, один outstanding, 32K×48, 8-записная posted store queue, store-to-load forwarding, hook write-protect/refresh | directed `tb_besm6_bus`: **119 проверок**; короткие фикстуры через `besm6_soc_top` | подключён в первый SoC-срез (CPU fetch/data + SRAM); хуки refresh/service/page пока tie-off/наружу |
| MMU / защита | `besm6_mmu.sv` | 64 записи page map (из 15-битного адреса доступны 0..31), read/write/execute/supervisor, ROM-window write fault, комбинационный lookup без TLB/page walk | directed `tb_besm6_mmu`: **40 проверок**; MMU status/bypass в `besm6_soc_top` | интегрирован в SoC как статус/bypass; трансляция в fetch/data path — отдельный трек |
| IRQ + supervisor | `besm6_irq_ctrl.sv`, `besm6_supervisor.sv` | 8 level-источников с синхронизацией, mask/pending/priority/vector; profile native/hosted, service-present bitmap, privilege save/restore, fault log; native IRQ entry/return в CPU | `tb_besm6_irq`: **18 cases**; `tb_besm6_irq_native` PASS; `tb_besm6_soc_irq` PASS; timer IRQ в complete top | IRQ controller подключён в `besm6_soc_top` и `besm6_soc_complete_top`; supervisor — hosted/status; полный live privilege cycle ещё не замкнут |
| DRAM | `besm6_dram_ctrl.sv` | closed-row RAS/CAS, CSR tRCD/tRAS/tRP/tCAS, CBR refresh по 4 банкам, арбитраж CPU/DMA со starvation promotion, wait-state интерфейс | directed `tb_besm6_dram`: **60 проверок**; `tb_besm6_soc_dram` smoke+refresh PASS | подключён в `besm6_soc_dram_top` (CPU→bus→MC→DRAM); не JEDEC-complete и не hardware timing; в complete top не включён |
| UART + timer | `besm6_uart.sv`, `besm6_timer.sv` | 8N1 RX/TX с CSR-делителем и frame-error; 64-bit free-running counter, compare и sticky IRQ | directed `tb_besm6_periph`: **24 случая** | реальные UART/timer подключены в `besm6_soc_periph_top` и `besm6_soc_complete_top` (окна `0xFF0B00`/`0xFF0C00`) |
| Boot ROM + copy | `besm6_boot_rom.sv`, `besm6_boot_copy.sv` | 12 loader-слов (1032..1043) + 9 table-слов (1536..1544), reset vector `K=1032, H=0`, overlay read port, copy loader через service-шину | `tb_besm6_boot`: **271 проверка**; `tb_besm6_boot_copy` PASS; `tb_besm6_soc_boot` PASS | overlay и copy подключены в `besm6_soc_boot_top` и `besm6_soc_complete_top`; 21-словный cold-start, native MONSYS boot ещё не доказан |
| CPU top | `besm6_cpu_top.sv` | замороженная граница вокруг `besm6_core`: fetch/data req-ready, xc-порт, debug E67, retire/halt/trap, native IRQ entry/return | unit + smoke; `tb_besm6_irq_native` PASS | Шаг 1: только полные 48-битные слова, упрощённый fetch error path; IRQ закрыт directed-тестом |
| Pipeline CPU (экспериментальный) | `besm6_core_pipe.sv`, `besm6_cpu_top_pipe.sv`, `besm6_pipe_hazard.sv`, `besm6_pipe_if.sv`, `besm6_pipe_mem_if.sv` | IF/ID/EX/MEM-WB, fetch redirect на всё время extracode, operand store buffer, IRQ/debug/fault/STOP | **30** pipeline-тестов; **80/80** канонических кодов декодера; **13/13** pipeline `.dub` PASS exact (10 до retimed FPU, 3 Dhrystone после) | экспериментальный, не default (`-DBESM6_PIPE_CORE`); **13/13** real pipeline `.dub`; агрегатный CPI 2,776 |
| SoC top | `besm6_soc_top.sv` | `besm6_cpu_top → besm6_bus → besm6_mem_controller → SRAM`; ROM overlay, IRQ controller, supervisor status, MMU bypass | `tb_besm6_soc`: short fixtures; `tb_besm6_soc_irq` PASS | validation/legacy слайс; IRQ/supervisor/MMU-status интегрированы; hosted-сервисы, MMU path и полная периферия ещё не в топе |
| SoC DRAM top | `besm6_soc_dram_top.sv` | `besm6_soc_top` + `besm6_dram_ctrl` + DRAM pins/CSR | `tb_besm6_soc_dram`: smoke через DRAM, refresh, 0 нарушений timing | validation/legacy слайс; функциональная интеграция; нет JEDEC/ECC/electrical signoff |
| Peripheral bridge | `besm6_periph_bridge.sv` | один system-bus slave, 6 CSR-окон, unmapped error, byte/half enables, request/done к math/print/media/UART/timer | directed `tb_besm6_periph_bridge`: **78 случаев** | подключён в `besm6_soc_periph_top` и `besm6_soc_complete_top`; guest MMIO — provisional ABI service-fabric |
| Full SoC + hosted services | `besm6_soc_full_top.sv` | `besm6_soc_top` + `besm6_xc_wrapper` + внешняя media-memory; CPU xc → wrapper → service memory | `tb_besm6_soc_full`: hello `2D 42 FE`, smoke data | validation/legacy слайс; сервисы подключены в один top; boot copy/MMU path/периферия пока отдельными топами |
| Cold boot top | `besm6_soc_boot_top.sv` | boot ROM → `besm6_boot_copy` → service bus → RAM → CPU start `K=1032/H=0` | `tb_besm6_soc_boot`: 21 слово, первый fetch из RAM, 0 trap | validation/legacy слайс; доказывает cold-start plumbing, а не полный MONSYS OS boot |
| MMU path top | `besm6_soc_mmu_top.sv` | две MMU (fetch/data) между CPU и bus, регистровый ответ на fault, remap/защита чтения/записи страниц | `tb_besm6_soc_mmu`: bypass, translation, remap, FC_READ/FC_WRITE | validation/legacy слайс; MMU реально в address path; объединение с сервисами/периферией — в complete top |
| Peripheral SoC top | `besm6_soc_periph_top.sv` | `besm6_soc_top` + bridge + real UART/timer + timer IRQ → CPU | `tb_besm6_soc_periph`: 52 cases, ack=1 vector=0x141 | validation/legacy слайс; CSR-доступ через `sys_*`; guest MMIO — provisional |
| **Unified complete SoC** | `besm6_soc_complete_top.sv` | CPU + MMU fetch/data + bus/MC + boot ROM/copy + hosted wrapper/media + IRQ/supervisor + bridge/UART/timer в одном топе | `tb_besm6_soc_complete`: boot 21 слово, hello `2D 42 FE`, MMU remap, timer IRQ `ack=1 vector=0x141`; 10 тестов | **официальный top / official integration target**; guest MMIO и внешний DMA ABI — provisional, source of truth `besm6_soc_complete_top.sv` |
| Hosted сервисные тайлы | `besm6_math.sv`, `besm6_print.sv`, `besm6_media.sv` | `*50..*56`, `*64` line buffering + отложенный finish, `*57/*70/*71` disk/drum; media через внешний memory-port, параметризуемый каталог E57, file catalog, unit'ы 24..55, lazy E70 mount, E57 floor, register-relative E71 | media TB PASS (динамический каталог, привязка файлов, lazy mount, unit'ы 24..55, physIo, E57 floor/E71 regs); print TB **58 проверок**; wrapper/machine hello/smoke | media-массивы убраны; full/complete top с сервисами собран; это functional/hosted модель, а не hardware peripheral |

### Ключевые результаты

Ключевой результат: полный Dhrystone `NUMBER=1` **без `+DEBUGCONT`** проходит
через реальные `*67`/E67 watchpoints: 28 631 843 такта, 7 001 021 retired,
память 32768 слов, 0 отличий, GOST pass line. Это hosted/diagnostic fixture
boot, не native MONSYS boot. См. [`verification.md`](verification.md).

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

## 4. Extracodes: контракт CPU ↔ сервисы

Экстракод — единственный механизм, которым CPU выходит за пределы ISA. CPU не
содержит сервисную семантику: он фиксирует ABI-состояние и передаёт управление
на гостевой вектор либо на внешнюю сервисную обёртку. Математика, печать,
ленты/диски и терминал — внешние блоки или гостевые обработчики; в
`besm6_core` они не инстанцируются.

### 4.1. Правила

- Все 80 канонических кодов декодера декодируются; архитектурный набор —
  50 команд.
- CPU распознаёт экстракод, фиксирует `M14 = EA`, возврат K/H и supervisor,
  затем передаёт управление:
  - native profile — гостевой вектор `0x140 + opcode` (`0x170/0x171` для
    `*20/*21`);
  - hosted profile — внешний math/print/media service, если service-present
    bit = 1;
  - service-present bit = 0 — **trap**, не silent success.
- `ij`, `mod`, `ext`, `*33`, `*46`, `*47` — supervisor/vector boundary; они не
  подменяются host-вызовом.
- Сложные устройства упрощаются до загрузки образов лент/дисков и
  word/sector-транзакций. `*50..*56` и `*64` обязаны соответствовать C#/Python
  семантике, а не быть заглушкой.

### 4.2. Общая шина сервиса

`besm6_math`, `besm6_print`, `besm6_media` имеют одинаковые порты:

```systemverilog
input  logic        clk, rst, clear_i, start_i;
input  logic [6:0]  opcode_i;
input  logic [14:0] ea_i, m14_i;
input  logic [47:0] a_i;
input  logic [5:0]  r_i;

output logic        busy_o, done_o;
output logic [47:0] a_o, y_o;
output logic        a_we_o, y_we_o;
output logic [5:0]  r_o;
output logic        r_we_o;
output logic [14:0] m14_o;
output logic        m14_we_o, halt_o, trap_o, unsupported_o;
output logic [7:0]  char_o;
output logic        char_we_o;

output logic        mem_req_o, mem_write_o;
output logic [14:0] mem_addr_o;
output logic [47:0] mem_wdata_o;
input  logic [47:0] mem_rdata_i;
input  logic        mem_ready_i;
```

`besm6_extracode` — диспетчер: владеет общим FSM, выбирает сервис,
мультиплексирует шину памяти и формирует итоговый `done`.

### 4.3. Разделение файлов

| Владелец | Файлы |
|---|---|
| CPU trap/vector | `sv/rtl/services/besm6_extracode.sv`, правки `besm6_core.sv`, `besm6_control.sv`, `besm6_pkg.sv`, `besm6_arch_regs.sv`, `tests/test_besm6_rtl.py` |
| external math/print | `sv/rtl/services/besm6_math.sv`, `sv/rtl/services/besm6_print.sv`, `sv/tb/tb_besm6_math.sv`, `sv/tb/tb_besm6_print.sv` |
| external media | `sv/rtl/services/besm6_media.sv`, `sv/tb/besm6_media_tb.sv`, `sv/tb/fixtures/*` |

`besm6_math/print/media` не инстанцируются внутри `besm6_core`; их подключает
машинная обёртка или верхний уровень.

### 4.4. Распределение опкодов

CPU trap/vector:

- `*20`, `*21` — vector boundary `0x170/0x171`, без сервисной семантики;
- `*74` — ABI halt;
- `*60`, `*62`, `*66` — explicit reserved trap;
- `mod`, `ext`, `*33`, `*46`, `*47`, `ij` — supervisor/vector boundary;
- остальные extracode-опкоды — `M14=EA`, сохранение возврата, вектор
  `0x140 + opcode`, supervisor; без math/print/media логики внутри CPU.

Внешняя обёртка (не CPU):

- `*50..*56` — math, точные table/parser/formatter `HostedMathService`;
- `*64` — print/форматирование;
- `*57` — упрощённое назначение лент/файлов и чтение/запись;
- `*70` — перенос слов барабан/диск, unit'ы 0/1 барабан и 24..39 диск;
- `*71` — упрощённый вывод на терминал;
- `*61`, `*63`, `*65`, `*67`, `*72`, `*73`, `*75`, `*76` — внешний системный
  сервис или гостевой обработчик, а не CPU-внутренние таблицы.

### 4.5. `c_active` (историческое ApplyC)

В RTL и внутренних инструментах флаг, который раньше назывался `apply_c`
(`ApplyC`), переименован в **`c_active`**. Историческое имя остаётся только
там, где оно является внешним контрактом: JSON-поле `applyC` от C#-эталона,
исторические отчёты/цитаты и текст с явной пометкой «историческое ApplyC».

Семантика: `C` (в оригинале М16) — регистр изменения следующей команды. Если
`c_active = 1`, к адресному полю следующей инструкции прибавляется `C`:

```text
effective_address = ea_field + M[reg] + (c_active ? C : 0)
c_active_next     = write_c
```

`c_active` — состояние, а не действие: флаг потребляется следующей инструкцией
и обновляется только на commit. Поэтому имя точнее глагольного `ApplyC`; оно
также совпадает с термином микропрограммной модели БЭСМ-6 (в MESM-6
соответствующий управляющий бит называется `c_active`).

| Было | Стало |
|---|---|
| `apply_c_i` / `apply_c_o` | `c_active_i` / `c_active_o` |
| `apply_c_q` | `c_active_q` |
| `dbg_hold_apply_c_i` | `dbg_hold_c_active_i` |
| `sup_irq_apply_c` | `sup_irq_c_active` |
| `id_apply_c` | `id_c_active` |
| `arch_apply_c` | `arch_c_active` |
| `dbg_hold_apply_c` | `dbg_hold_c_active` |
| Python `apply_c` в snapshot | `c_active` |
| JSON `applyC` (C#) | **не меняется**, остаётся внешним alias |

Миграция: RTL (`besm6_address_unit.sv`, `besm6_arch_regs.sv`, `besm6_core.sv`,
`besm6_core_pipe.sv`, `besm6_cpu_top*.sv`) → TB/tests/tools → docs/paper.
Внешний JSON `applyC` и C#-мост не трогаются; в инструментах остаётся явный
mapping `applyC → c_active`. Переименование механическое, но затрагивает
`besm6_core_pipe.sv`, поэтому выполнено после слияния ветки FPU и закрытия
13/13 pipeline-прогона.

### 4.6. Проверки

- Каждый модуль компилируется Icarus Verilog 12 (`-g2012`).
- Есть targeted testbench/векторы; сравнение с Python/C# oracle там, где он
  есть.
- Неподдержанная операция даёт `trap`/`unsupported`, не `done`.
- **Не добавлять host-вызовы в RTL.** Сервисная семантика живёт во внешних
  блоках или гостевых обработчиках; CPU только формирует ABI и вектор.

## 5. Paging / swap

Документ фиксирует, как paging/swapping работал в БЭСМ-6, что реально
реализует C#-эталон `besm6.net`, и какой дизайн выбран для FPGA-профилей
(32/64/128K SRAM + SD media).

### 5.1. Историческая БЭСМ-6

Источники: `besm6.net/book/02-architecture.md` §2.2.3, §2.3.2–2.3.3;
`book/06-peripherals.md` §6.1.2–6.1.3; `book/specs/БЭСМ6-ТО-IX-описание-системы-команд.md`
§8.32; `book/specs/БЭСМ6-ТО-III.I-часть1-устройство-управления.md` §3.3;
`book/fortran-1976/01-besm6.md` (`*70`, TAPE, DRUM); `docs/besm6-sdd.md`
appendix Б.4 (M17).

- 15-битный **математический (виртуальный) адрес** = **5-битный номер листа**
  (`addr[14:10]`) + **10-битный offset** (`addr[9:0]`).
- Лист = **1024 слова**; математическое пространство = **32 листа** = 32K слов.
  В оригинальной спецификации «страница»/«лист» — 1024 слова, не 64.
- **Регистр приписки (РП)** — 32 регистра, по одному на математический лист.
  Каждый хранит **физический номер листа**, более широкий, чем 5-битный
  математический: 6 бит для 64K, 7 бит для 128K.
- Трансляция: `paddr = (physical_sheet << 10) | offset`.
- Нулевой регистр приписки означает «лист закрыт»; обращение вызывает
  protection interrupt. Отдельные 4×8-битные регистры защиты (РЗ) управляют
  operand/fetch доступом; supervisor загружает РП/РЗ командой `ЗпР (002)`.
- Более широкий физический номер листа — причина, по которой фиксированный
  15-битный адрес программы достигает 64K/128K физической памяти: 32K видны
  напрямую, остальное выбирается регистрами приписки под управлением
  supervisor.
- **Ассоциативная память** — 16 записей (tag + 48-битное слово + busy), кэш
  перед main memory; это не page table.

> Некоторые вторичные описания (например, `besm6.net/book/02-architecture.md`
> §2.2.3) дают 512 страниц по 64 слова с 9-битным физическим номером. Это
> противоречит оригинальному ТО и RTL/C#-модели репозитория, которые
> используют 32 × 1024-словных листа.

Защита и M17:

- Защита page-based: read/write/execute/supervisor. User mode не может менять
  РПА; только supervisor.
- `M17` (decimal 17, octal `M21B`): bit 0 `AssignmentBlocked` — direct
  physical; bit 1 `ProtectionBlocked`; bit 2 `StopOnInternalInterrupt`;
  bit 3 `StopOnControlInterrupt`; bit 4 `MatchWriteAddress`;
  bit 10 `ExternalInterruptsBlocked`; bit 11 `AutomaticB`.
- M17 не содержит bank/page bits; расширение 512K — в таблице приписки
  (RP/RZ groups).

Барабаны, диски, swapping:

- Барабаны (НМБ-50, 50–500K слов, 10–20 ms) использовались для раннего
  swapping и системных программ; диски (НМД-50, 30–100 ms) — файлы и page
  swapping.
- `*70` (also `TAPE`, `DRUM`) — extracode внешней памяти; политику paging
  владеет ОС («Дубна»/ДИСПАК).
- Историческая `033` (`ОВУ`) с EA `0001..0007` несёт exchange control word
  (`БЭСМ6-ТО-IX` §8.32): bit 18 — направление; **bit 19 — обмен страницами с
  барабанами (1) vs обмен секторами (0)**; bits 8–10 — номер барабана; bits
  3–7 — дорожка; bits 1–2 — сектор; bits 13–17 — страница основной памяти;
  bits 11–12 — параграф; bit 21 — только служебные слова; bit 22 — блочные
  записи при ошибке; bit 23 — код overlay-чтения.
- Fortran-MADLEN: массив страниц `P` — **1024-aligned**; массив секторов `S` —
  **256-aligned**.

### 5.2. Что реализует `besm6.net`

C# reference — **модель**, не историческое 32×1024 assignment hardware.

- `PageAssignment.cs`: `PageSize = 1024`, `PageCount = 32` → 32 × 1024 = 32K
  виртуальных; `PhysicalPageCount` = 32 (`Classical32K`) или **512**
  (`Simh512K`). `SetPhysicalPage`, `ImportAssignmentGroup` (RP0..RP7, четыре
  страницы на группу), `ImportProtectionGroup` (RZ0..RZ3). Трансляция:
  `paddr = physical_page * 1024 + (vaddr % 1024)`. `AssignmentBlocked` → direct
  physical; страница инструкций 0 закрыта для выборки; защита операндов
  постранично.
  **Нет present/modified/referenced и page-fault**: назначение задаёт host или
  guest OS. `Simh512K` использует SIMH RP-кодирование (5 младших бит +
  чередующиеся старшие биты, mask 511) — compatibility contract, не
  историческая проводка.
- `PhysicalMemory.cs`: 32K или 512K слов; 50-битное storage word (2 control +
  48 data); без timing/DRAM/automatic swap. `MemoryConfiguration.cs`:
  `Classical32K` / `Simh512K`; 128K не является named configuration, но
  выражается как 128 physical pages.
- E70 (`HostedStorageService.Transfers.cs`): disk units 24..55 —
  `zone = ctrl[11:0]`, `page = ctrl[34:30]`, `memAddr = page << 10`, transfer
  **1024 слова**; drum — `tract = ctrl[4:0]`, `sector = ctrl[7:6]`,
  `paragraph = ctrl[25:24]`, `sectIo = ctrl[47]`, `physIo = ctrl[38]`,
  `rawSect = ctrl[35]`; full page или 256-словный sector. `TapeImage`:
  1024 слова/page, 6 байт/слово; sector = 256 слов; disk = 288 зон.
- Модель двигает **1024-словные страницы** и **256-словные сектора**;
  политика paging явная, не fault-driven.

### 5.3. Gap в текущем RTL

- `besm6_mmu.sv`: **32 pages × 1024**, 64 entries, protection и ROM window;
  paddr 19-битный внутри модуля, но SoC top обрезает до 15 бит.
- Нет present/modified/referenced, page-fault, swap, TLB.
- `besm6_media.sv` E70 поддерживает disk zone/sector и drum tract/sector;
  покрытие control word нужно сверять с C# E70 decoder.
- M17 `AssignmentBlocked`/`ProtectionBlocked` — не полные RTL-биты.
- `besm6_mem_controller`/`sram_addr_o` 15-битные; 32/64/128K требует 17-битной
  физической адресации.

### 5.4. Выбранный дизайн

**Гранулярность:** 1024-словные страницы (C#/media-совместимо), не
исторические 64 слова. Page = 1024 слова = 6144 B = **12 SD sectors**;
sector = 256 слов = 1536 B = **3 SD sectors**; disk = 288 zones × 1024 слова.
Это осознанная модернизация: историческая 64-словная страница меньше одного
SD-сектора и тратила бы SD-полосу. **Механизм** (fault → swap → PTE update)
сохранён.

**PTE** для `PHYS_PAGES = 32/64/128`, `PAGE_SIZE = 1024`:

```text
PTE = { present, modified, referenced, r, w, x, supervisor, ppn[6:0] }
```

`ppn` width = `$clog2(PHYS_PAGES)` (5/6/7 бит); `present=0` → page fault;
`modified` ставится при записи; `referenced` ставится при чтении/записи/
выборке; защита проверяется, если не `protection_blocked` (M17 bit 1);
`assignment_blocked` (M17 bit 0) → direct physical address.

**Page-fault и swap:** новые выходы `page_fault_o`, `fault_addr_o[14:0]`,
`fault_cause_o` (not-present/protection/supervisor/ROM-write). Обработчик
OS/host меняет страницу через E70: page = 12 SD sectors; write-back только при
`modified`; сброс `modified` после write-back; загрузка новой страницы и
`present=1`. CPU-side MMU никогда не выдумывает service result: отсутствующая
страница — fault.

**RP/RZ import:** CSR/MMIO, совместимые с C#: `RP0..RP7` — четыре 5-битных
page number на группу (7 бит для 128 страниц); `RZ0..RZ3` — восемь protection
бит на группу; на запись — flush/invalidate page-translation buffers (если TLB
есть) и publication buffers.

**TLB:** опциональный 16-entry TLB (tag vpage + PTE), не обязателен для
функционального paging. Историческая ассоциативная память — data cache, не
TLB; их не смешивать.

### 5.5. RTL-интерфейс (planned `besm6_mmu_paged`)

```systemverilog
module besm6_mmu_paged #(
  parameter int PAGE_SIZE   = 1024,
  parameter int VIRT_PAGES  = 32,
  parameter int PHYS_PAGES  = 32,   // 32/64/128
  parameter int PHYS_ADDR_W = 15    // 15/16/17
) (
  input  logic clk, rst, clear_i,
  input  logic [14:0] vaddr_i,
  input  logic        fetch_i, write_i,
  input  logic        supervisor_i,
  input  logic        assignment_blocked_i,
  input  logic        protection_blocked_i,
  output logic [PHYS_ADDR_W-1:0] paddr_o,
  output logic        fault_o,
  output logic [1:0]  fault_cause_o,
  output logic [14:0] fault_addr_o,
  input  logic        pte_we_i,
  input  logic [4:0]  pte_index_i,
  input  logic [15:0] pte_wdata_i,
  output logic [15:0] pte_rdata_o,
  input  logic        rp_we_i,
  input  logic [2:0]  rp_group_i,
  input  logic [47:0] rp_wdata_i,
  input  logic        rz_we_i,
  input  logic [1:0]  rz_group_i,
  input  logic [47:0] rz_wdata_i
);
```

Это **новый модуль**; существующий `besm6_mmu` остаётся default для 13/13.
Paged SoC top выбирает новый модуль и выводит fault.

### 5.6. FPGA-интеграция (32/64/128K + SD)

| Профиль | 32K | 64K | 128K | Paging |
|---|---|---|---|---|
| A200T | BSRAM | BSRAM | BSRAM | paged MMU + SD swap |
| Zynq-7020 | BRAM | BRAM | external SRAM/PS DDR | paged MMU + PS SD |
| Tang 138K | BSRAM | BSRAM | DDR3/external | paged MMU + RISC-V SD |

Основная память 32/64/128 страниц × 1024 слова. Media: `besm6_media` external
`mem_rd_*`/`mem_wr_*` → SD backend (SPI или сервис RISC-V/ARM). Page swap: E70
страница (12 секторов) / сектор (3 сектора). SD-образ: 6 байт/слово, 1024
слова/страница.

### 5.7. План верификации

- Directed: трансляция, present/modified/referenced, причины page-fault,
  защита, supervisor bypass, assignment_blocked, ROM-window.
- Импорт RP/RZ: 8 групп RP, 4 группы RZ, round-trip.
- 32/64/128 страниц: тесты identity и remap.
- E70 swap: чтение/запись страницы, dirty write-back, перенос сектора, границы.
- Регресс: default 32K 13/13 exact остаётся неизменным; новые paging-тесты
  аддитивны.
- Никаких заявлений о native OS boot; paging/swapping — функциональный
  механизм.

### 5.8. Реализованный `besm6_mmu_paged`

`sv/rtl/soc/besm6_mmu_paged.sv` реализует контракт как новый модуль; default
`besm6_mmu` и `besm6_soc_complete_top` не изменены.

- Параметры: `PAGE_SIZE=1024`, `VIRT_PAGES=32`, `PHYS_PAGES=32/64/128`,
  `PHYS_ADDR_W=15/16/17`.
- PTE (младшие биты 16-битного CSR): `{present, modified, referenced, supervisor,
  x, w, r, ppn[PPN_W-1:0]}`, `PPN_W = $clog2(PHYS_PAGES)`.
- Трансляция: `paddr = ppn*PAGE_SIZE + (vaddr % PAGE_SIZE)`.
- Причины fault: none, not-present, protection, supervisor, ROM-write, bad
  access. `paddr_o` = 0 при fault; `fault_addr_o` — виртуальный адрес.
- `protection_blocked_i` пропускает проверки r/w/x и RZ. `supervisor_i`
  удовлетворяет supervisor-only бит PTE, но сам по себе не обходит r/w/x или
  RZ. ROM-окно по виртуальным страницам отклоняет записи независимо от режима
  супервизора и бита w в PTE.
- `assignment_blocked_i` — режим совместимости (`paddr = vaddr`, без lookup
  PTE, без fault). Reset default = 1; software инициализирует PTEs/RZ и затем
  сбрасывает. PTEs сбрасываются в present=0 (все unmapped).
- `referenced` ставится любой успешной paged-выборкой/чтением/записью,
  `modified` — успешной paged-записью. Прямые обращения совместимости не меняют
  PTEs.
- PTE CSR: `pte_we_i`/`pte_index_i`/`pte_wdata_i`/`pte_rdata_o`.
- RP0..RP7: группа `g` покрывает виртуальные страницы `4g..4g+3`; страница
  `4g+j` берёт `rp_wdata_i[j*PPN_W +: PPN_W]` (5 бит для 32 страниц, 7 для
  128). Записи RP меняют только PPN; present/permissions не меняются.
- RZ0..RZ3: группа `g` — это `rz_wdata_i[7:0]`, один бит на виртуальную
  страницу; бит `n` защищает страницу `8g+n` для чтения/записи операндов
  (выборка не затрагивается).

Проверки: `tests/test_besm6_mmu_paged.py` (Icarus, 32/64/128), плюс
`synth/paging/besm6_paging.f` для standalone-элаборации Slang/Yosys.

SoC-интеграция (**не сделана в этой ветке**):

- Заменить две `besm6_mmu` в `besm6_soc_mmu_top`/`besm6_soc_complete_top` на
  `besm6_mmu_paged` с `PHYS_PAGES`/`PHYS_ADDR_W` выбранного профиля.
- Zero-extend `paddr_o` до 24-битного bus address; memory controller и SRAM
  adapter должны принимать широкий физический адрес для 64/128K.
- Вести оба instance одинаковыми PTE/RP/RZ write ports и SoC CSR
  `assignment_blocked`/`protection_blocked` (M17 bits 0/1). Reset
  assignment-blocked = 1.
- Два instance — две копии PTE array. Запись data-side ставит `modified`
  только в data copy; чтение fetch-side — `referenced` только в fetch copy.
  Нужно OR-merge ref/mod на чтениях PTE CSR (записи broadcast) либо одна общая
  PTE table с двумя lookup ports. Software не должен видеть половину status
  bits.
- Latch `fault_o`/`fault_cause_o`/`fault_addr_o` на fetch/data request,
  отвечать ready+error (как текущий MMU top), выставлять cause/address
  обработчику page-fault/swap.
- `besm6_mmu` остаётся default для регресса 13/13.

### 5.9. Non-claims

- Это не native OS boot proof.
- Историческая 32×1024 assignment table **не** воспроизведена бит-в-бит;
  выбранная модель — 1024-словная C#/media-совместимая страница с добавленным
  fault/swap.
- Нет DRAM timing, seek latency, ECC или physical controller claims.

---

## Sources merged

Этот документ консолидирует и заменяет:

- `docs/official-top.md` — официальный `besm6_soc_complete_top`,
  validation/legacy slices, правила согласованности, provisional service
  fabric;
- `docs/memory-map.md` — память CPU, MMU, boot ROM, media, MMIO, IRQ и DMA;
- `docs/soc-blocks.md` — инвентарь блоков, результаты, non-claims и gate-и;
- `docs/extracode.md` — контракт CPU ↔ сервисы, распределение опкодов,
  переименование C-active → `c_active`;
- `docs/paging-swap.md` — историческая модель, C#-эталон, выбранный paging
  design и `besm6_mmu_paged`.

Содержимое сохранено без изменения контрактов: адреса, константы и имена
блоков перенесены как есть.
