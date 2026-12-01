# Memory, IRQ и DMA contract

Дата: 01.12.2026. Коммит-база: `aa04645`. Официальный top —
`besm6_soc_complete_top`; см. [`official-top.md`](official-top.md).
Адреса — **словные** (48-битное слово), не байтовые.

## Память CPU

- Физическая память CPU: **32K × 48** слов (`32768` слов по 48 бит).
- Адрес CPU: **15 бит** (`[14:0]`), это word address.
- Системная шина: **24-битный** word address (`[23:0]`) для service/MMIO.
- `besm6_mem_controller` обслуживает регион 32K слов; адрес 0 в CPU читается
  как ноль, запись по нему подавляется в `besm6_memory_if`.
- Внешняя память media (drum/disk) — отдельное 21-битное пространство, не
  часть CPU-памяти; см. ниже.

## MMU: виртуальная карта страниц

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

## Boot ROM и reset

- Loader: **12 слов** по адресам **1032..1043** (octal `2010..2023`).
- Table: **9 слов** по адресам **1536..1544** (octal `3000..3010`).
- Всего 21 слово; `besm6_boot_rom` хранит их как localparam-константы.
- Reset vector: **`K=1032`, `H=0`** (левая половина слова).
- `besm6_boot_copy` копирует 21 слово в SRAM через service bus; overlay
  read port активен только пока CPU удерживается в bootstrap, и отключается
  до первого fetch из SRAM.

## Media: внешняя карта drum/disk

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

## Peripheral bridge / MMIO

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

## IRQ path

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

## DMA и владение service-шиной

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

### `*77` guest MMIO (provisional)

`EA[3:0]`: 0 — записать `A[23:0]` в регистр адреса, не меняя A; 1 —
записать `A[47:0]` по сохранённому адресу; 2 — прочитать слово в A; 3..15 —
trap/unsupported. `EA[14:4]` игнорируются. Адрес сбрасывается при reset/clear;
перед первым чтением или записью software должен задать его. Неполные доступы
не предусмотрены: `be=6'h3F`, `size=0`. Это hosted service через dispatcher,
не 24-битный load/store CPU и не утверждение о историческом ABI.

### Provisional ABI

Guest MMIO и внешний DMA ABI — **provisional**. Source of truth: `sv/rtl/besm6_soc_complete_top.sv`
(секции Service/DMA bus ownership и Peripheral bridge),
`sv/rtl/besm6_service_arbiter.sv`, `sv/rtl/besm6_guest_mmio.sv`,
`sv/rtl/besm6_xc_wrapper.sv` (`*77`). Тест
`tests/test_besm6_service_fabric.py` проверяет directed-сценарии; это не
исчерпывающая верификация ABI.

## Границы

Это функциональный контракт RTL/симуляции. Нет native MONSYS boot, нет
синтеза/STA/fmax/площади и нет chip/board readiness; флаги
`verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.
