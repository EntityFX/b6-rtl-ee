# D4 groundwork: холодная загрузка ОС на целевой аппаратной машине

Дата: 27.11.2026. Статус: **groundwork/контрактный срез, D4 не закрыт**.
D4.1/D4.2 ABI harness slices и D4.3 contract-test slices зафиксированы как
opt-in/isolated contract boundaries; `hardwareOsBootProven` остаётся `false`.

Этот документ фиксирует границу между текущим hosted S7-путём и будущей
аппаратной загрузкой ОС. Он не меняет runtime-поведение по умолчанию, не
подключает guest handler и не объявляет `hardwareOsBootProven`.

Связанные артефакты:

- [`s7-boot-status.md`](s7-boot-status.md) — S7 закрыт на функциональном
  C#-эталоне, `hardwareOsBootProven: false`.
- [`hardware-implementation-plan.md`](hardware-implementation-plan.md) — этапы
  S7/S8/S10 и критерии D0–D5.
- [`../chips/block_io.py`](../chips/block_io.py) — hosted boundary
  `*64/*50/*70/*74/...`.
- [`../chips/machine_core.py`](../chips/machine_core.py) — `BlockMachine`,
  BRZ flush barrier, hosted extracode dispatch.
- [`../chips/hardware_io_profile.py`](../chips/hardware_io_profile.py) —
  opt-in hardware I/O profile, без BlockIo/DubnaIO.
- [`../chips/hardware_io_path.py`](../chips/hardware_io_path.py) — hardware
  extracode path: только `*70` disk/drum и `*74` halt.
- [`../chips/uvu_transfer.py`](../chips/uvu_transfer.py),
  [`../chips/uvu_adapter.py`](../chips/uvu_adapter.py),
  [`../chips/mass_storage.py`](../chips/mass_storage.py) — логический DMA/медиа
  слой E70.
- [`../chips/uvu_block.py`](../chips/uvu_block.py) — observe-only decode/arbitrate
  для УВУ.
- [`../chips/interrupt_delivery.py`](../chips/interrupt_delivery.py) —
  граница internal supervisor entry, без guest handler.
- [`../chips/extracode_dispatch.py`](../chips/extracode_dispatch.py) —
  явная таблица/реестр extracode callbacks, без hosted fallback.
- [`../chips/guest_handler_harness.py`](../chips/guest_handler_harness.py) —
  opt-in isolated D4.1/D4.2 ABI harness; не boot proof, не default path.
- [`../tests/test_d4_guest_handler_abi.py`](../tests/test_d4_guest_handler_abi.py) —
  контрактные тесты ABI harness (D4.1/D4.2).
- [`../tests/test_d4_groundwork_contracts.py`](../tests/test_d4_groundwork_contracts.py) —
  D4 groundwork boundary contracts: hosted/default path, opt-in hardware profile,
  unsupported extracode refusal, 0x141 refusal, docs/hosted boundary markers.
- [`../tests/test_d4_hardware_io_contract.py`](../tests/test_d4_hardware_io_contract.py) —
  hardware I/O profile/path boundary contracts: opt-in attachment, no hosted
  BlockIo/DubnaIO substitution, explicit unsupported extracode rejection, no
  boot-proof claim, no 0x141-remap claim.
- [`../tests/test_d4_interrupt_extracode_contract.py`](../tests/test_d4_interrupt_extracode_contract.py) —
  interrupt delivery / extracode dispatch boundary contracts: 0x141 external/
  peripheral refusal without mutation, 0x140 internal delivery, explicit
  unsupported extracode dispatch, no silent host substitution.

## Статус D4.1/D4.2: ABI harness slices (opt-in, isolated)

Зафиксированы контрактные ABI-срезы D4.1/D4.2 в opt-in isolated harness
[`chips/guest_handler_harness.py`](../chips/guest_handler_harness.py), покрытые
[`tests/test_d4_guest_handler_abi.py`](../tests/test_d4_guest_handler_abi.py).
Это контрактный срез, **не** D4 closeout и **не** hardware OS boot proof.

**Что покрыто:**

- **D4.1, internal `0x140` / M27 / `ij 3`**: internal delivery через
  `InterruptDelivery`/`SupervisorBlock`, применение `CpuTransfer`, исполнение
  guest stub на `0x140`, возврат `ij 3` на `M27` с восстановлением
  `K/H/ApplyC` по контракту `SupervisorBlock.return_from_interrupt`.
- **D4.2, extracode M26 / `ij 2` ABI case**: `SupervisorBlock.enter_extracode`
  (вектор из opcode, `M23` saved, `M26` return word, mode `EXTRACODE`), guest
  stub `ij 2`, возврат на `M26`. Только ABI contract; без host extracode
  semantics и без boot proof.
- **`0x141` refusal**: external/peripheral vector `0x141` явно отклоняется
  `UnsupportedDelivery` до mutation/ack side effects; `0x141` **не**
  remap-ится в `0x140`.
- **Opt-in isolated**: harness не подключает `BlockIo`/`DubnaIO`, не использует
  host files/mounts, не подменяет guest handler Python-callback-ом и не меняет
  default S7 path.

**Ещё не поддерживается / не доказано (D4 остаётся открытым):**

- `hardwareOsBootProven` остаётся **`false`**.
- Холодная загрузка MONSYS/ОС, host-free boot-critical extracode transport,
  device completion → interrupt controller → guest handler wiring — не
  реализованы.
- External/peripheral guest handler path (`0x141`) не реализован; guest handler
  execution для `0x141` не заявляется.
- Timing/latency/instruction-boundary/electrical evidence — `unknown`/не
  заявлены.
- Host substitution/fake boot запрещены; неподдержанные пути должны завершаться
  явным отказом.

## Статус D4.3: contract-test slices (opt-in/isolated boundaries)

Зафиксированы дополнительные D4 contract-test slices. Это контрактные границы,
**не** D4 closeout, **не** hardware OS boot proof и **не** замена hosted S7 path.

**Что покрыто (только по фактически присутствующим тестам):**

- **Interrupt delivery boundary** (`tests/test_d4_interrupt_extracode_contract.py`):
  `EXTERNAL_VECTOR=0x141` и `INTERNAL_VECTOR=0x140` различны; external/peripheral
  signal или pending request через `InterruptDelivery` отклоняется
  `UnsupportedDelivery` без mutation/ack/take side effects; internal `0x140`
  signal и pending MAIN request доставляются через существующий
  `SupervisorBlock`/`InterruptDelivery` path.
- **Extracode dispatch boundary** (`tests/test_d4_interrupt_extracode_contract.py`):
  при отсутствии зарегистрированного callback `ExtracodeDispatch` поднимает
  `UnsupportedExtracode` (включая hosted entries) — без silent success и без
  implicit BlockIo/DubnaIO substitution; unknown extracode отклоняется явно;
  `*74` halt возвращает явный halt-результат.
- **Hardware I/O profile/path boundary** (`tests/test_d4_hardware_io_contract.py`):
  `HardwareIoProfile`/`HardwareIoPath` — opt-in attachment only, default
  `BlockMachine` не изменяется; profile/path modules не экспонируют hosted
  `BlockIo`/`DubnaIO` surfaces; unsupported extracodes отклоняются явно без
  silent fallback и без mutation machine/path observation counters; report
  сохраняет `timing_status=unknown`, явные unsupported/assumptions/unmodelled
  границы и отсутствие boot-proof claim; в profile/path/report нет
  0x141-remap claim.
- **D4 groundwork boundary contracts** (`tests/test_d4_groundwork_contracts.py`):
  default machine не имеет host-free guest OS boot; hosted I/O остаётся explicit
  opt-in; unsupported extracodes не подменяются silently; `0x141` refusal
  зафиксирован; S7/plan/block_io doc markers проверяют hosted/unproven boundary.

**Supervisor save/restore coverage:** контрактный save/restore/return ABI срез
остается в opt-in isolated D4.1/D4.2 harness (`test_d4_guest_handler_abi.py`:
`M27/ij 3`, `M26/ij 2`, M23 mode/status restore invariants). D4.3 contract tests не добавляют guest OS handler execution и не дают
boot-path save/restore proof.

**Ещё не поддерживается / не доказано (D4 остаётся открытым):**

- `hardwareOsBootProven` остаётся **`false`**.
- Guest OS handlers в boot path, host-free boot-critical extracode transport,
  device completion → interrupt controller → guest handler wiring — не
  реализованы и не доказаны.
- Реальная холодная загрузка MONSYS/ОС, реальные УВУ controllers/timing/electrical
  evidence, external/peripheral guest handler path (`0x141`) — не реализованы.
- D4.3 contract tests фиксируют boundaries/refusals/observation counters; они не
  являются evidence device completion, interrupt wiring, или OS boot.

## 1. Текущая hosted boundary

### Что доказано S7

S7 — функциональная эквивалентность гостевого кода MONSYS/Fortran внешнему
C#-эталону: STOP, регистры, все 32768 слов памяти и вывод побайтово совпадают.
Это не аппаратная загрузка ОС.

### Где проходит граница

| Слой | Текущее состояние | Статус для D4 |
|---|---|---|
| `BlockMachine` | По умолчанию `extracode is None`; аппаратные блоки интегрированы, но extracode-сервис не установлен. | Не boot path |
| `BlockMachine.attach_block_io()` | Явно устанавливает `BlockIo(self, job=...)` как `machine.extracode`. | Hosted boundary |
| `BlockIo` / `DubnaIO` | Host-сервисы `*64/*50/*51-56/*70/*74/*75/*61/*67/*76/*72/*63/*65`; tape/disk/print/math/terminal/sys через Python/host files. | Блокирует D4 |
| `machine_core` BRZ flush | Перед hosted extracode вызывается `flush_buffered_writes()`; raw host memory видна сервисам напрямую. | Host barrier, не hardware signal |
| `uvu_block` | Decode `*70`, арбитраж PRP/PRP_MASK, карта портов; observe-only в `BlockMachine`. | Не transport, не handler |
| `uvu_transfer` / `uvu_adapter` / `mass_storage` | Реальный перенос 50-битных слов через raw memory callbacks, logical DMA/channel model, in-memory images. | Полезный groundwork, не OS boot |
| `hardware_io_path` / `hardware_io_profile` | Opt-in профиль: только `*70` disk/drum + `*74`; unsupported extracodes поднимают `UnsupportedExtracode`; нет BlockIo/DubnaIO/mounts/guest handler. | Безопасный opt-in срез |
| `interrupt_delivery` | Только internal supervisor entry `0x140` через `SupervisorBlock.accept_internal_interrupt`; `0x141` external/peripheral явно `UnsupportedDelivery`; guest handler не исполняется. | Контрактная граница |
| `extracode_dispatch` | Таблица/реестр callbacks; по умолчанию callbacks нет; missing callback = `UnsupportedExtracode`, halt = явный результат. | Контрактный scaffold |

### Почему `hardwareOsBootProven=false`

Текущий S7-путь доказывает исполнение гостевого кода через hosted сервисы, а не
холодную загрузку ОС на целевой аппаратной машине. Для D4 не хватает аппаратного
exchange/completion/interrupt/guest-handler контура, поэтому флаг должен
оставаться `false`.

## 2. Что именно блокирует D4

1. **Нет host-free extracode transport для OS boot path.** `HardwareIoPath`
   поддерживает только `*70` и `*74`; `*64`, `*50/*51-56`, `*61`, `*63`, `*65`,
   `*67`, `*72`, `*75`, `*76` остаются unsupported/hosted. OS boot не может быть
   доказан, пока критичные extracode-переходы не проходят через аппаратный или
   явно смоделированный гостевой путь без BlockIo/DubnaIO.
2. **Нет guest extracode/interrupt handler execution в D4 boot path.**
   `InterruptDelivery`/`SupervisorBlock` в runtime path не исполняют guest OS
   handler; `machine_core` не имеет guest OS handler loop. Opt-in isolated
   `guest_handler_harness` фиксирует ABI contract slices (internal `0x140`/M27/
   `ij 3`, extracode M26/`ij 2`, `0x141` refusal). D4.3 contract-test slices
   фиксируют interrupt/extracode/hardware I/O boundaries, но это не boot path,
   не guest OS handler integration и не D4 proof.
3. **Нет полного device/channel completion и interrupt delivery в guest path.**
   `uvu_transfer` моделирует logical ready/error bits и перенос слов, но нет
   доказанного аппаратного пути «completion → interrupt controller → delivery →
   guest handler → продолжение выполнения».
4. **Нет реальных устройств/контроллеров УВУ в boot-критичном контуре.**
   In-memory disk/drum и logical channels не эквивалентны реальным/passport
   контроллерам, носителям, таймингам, arbitration/refresh/pinout.
5. **S7 опирается на hosted BRZ barrier.** `flush_buffered_writes()` перед
   hosted extracode — явный host barrier; D4 должен заменить его аппаратно
   обоснованной границей публикации/видимости.
6. **Нет доказанной холодной загрузки MONSYS.** Отсутствует сценарий D4:
   холодный старт, загрузка ОС с образа, guest handler, реальный exchange,
   повторяемый STOP/результат без host-подстановки extracode semantics.

## 3. Требуемые контракты D4

### 3.1 Guest handler contract

- Явная точка входа guest extracode/interrupt handler: откуда берётся вектор,
  какие регистры/слова состояния сохраняются, как формируется return.
- Разделение ролей: `SupervisorBlock`/delivery layer фиксируют internal entry;
  guest handler исполняется гостевым кодом, а не Python callback-ом, подменяющим
  semantics.
- Для каждого поддержанного класса (`*70` exchange, timer/peripheral/external
  interrupts, fault/internal interrupt) должен быть документирован контракт
  входа/выхода и критерий доказательства.

### 3.2 Host-free extracode transport

- Никаких `BlockIo`, `DubnaIO`, host file mounts, host print/math/terminal
  services в D4 execution path.
- `*70` должен проходить через аппаратно/логически моделируемый УВУ contour:
  control word decode, channel/service/data words, memory callbacks/raw memory
  visibility, completion/ready/error bits.
- Любой extracode, не имеющий hardware/guest path, должен завершаться явным
  unsupported/error результатом; silent fallback запрещён.

### 3.3 Device/channel completion

- Канал/устройство должны иметь явную модель состояний: pending, word/beat
  progress, completed, error, ready.
- Completion должен быть наблюдаемым событием, а не «мгновенным успехом» без
  фиксации состояния. Допустим logical model, но timing/latency должны быть
  помечены `unknown`, если нет паспортов.
- Ready/error bits должны иметь одного владельца/источник истины; `UvuBlock`
  observe state не должен подменять engine/channel authority без явного
  контракта.

### 3.4 Interrupt delivery

- Arbitration/mask/acknowledge отделены от guest handler execution.
- Internal supervisor entry `0x140` и external/peripheral `0x141` не смешиваются
  молча. Неподдержанный путь — `UnsupportedDelivery`/явный отказ до mutation.
- Для D4 нужен документированный путь от device completion/peripheral source до
  доставленного прерывания, включая политику acknowledge, сохранённый return
  word/flags и условие re-entry.

## 4. Явные unsupported points

Ниже перечислено то, что **нельзя** считать закрытым текущим кодом:

- холодная загрузка MONSYS/ОС на целевой аппаратной машине;
- guest extracode/interrupt handler execution в D4 boot path (есть только opt-in
  isolated ABI harness slices: internal `0x140`/M27/`ij 3`, extracode M26/`ij 2`,
  `0x141` refusal; и D4.3 contract-test slices для interrupt/extracode/hardware
  I/O boundaries; это не boot proof);
- host-free реализация `*64`, `*50/*51-56`, `*61`, `*63`, `*65`, `*67`, `*72`,
  `*75`, `*76` для OS boot;
- реальный УВУ controller timing, electrical/pinout/BOM, DMA arbitration,
  DRAM refresh;
- MapDrumToDisk/physIo policy как аппаратно доказанный путь;
- disk units 40..55, drum units 2..23, tape E57/image/mount/protocol;
- async completion latency, instruction-boundary overlap, gate timing;
- замена `BlockIo`/S7 hosted path по умолчанию;
- любое утверждение `hardwareOsBootProven=true`.

## 5. Безопасные срезы groundwork без подмены hosted path

Эти срезы можно делать, пока S7 hosted path остаётся default:

1. **Документация и контрактные тесты.** Фиксировать hosted boundary,
   `hardwareOsBootProven=false`, opt-in hardware profile, unsupported extracodes,
   отсутствие guest handler.
2. **Новые opt-in профили/адаптеры.** Только явное подключение, без изменения
   `BlockMachine()` default и без импорта/вызова BlockIo внутри hardware path.
3. **Логический device/channel/interrupt контракт.** Расширять `uvu_transfer`,
   `hardware_io_path`, `interrupt_delivery` как отдельные модели с явными
   `unknown`/unsupported точками.
4. **Read-only/observe-only диагностика.** Счётчики, отчёты, route/control-word
   фиксация, сравнение с hosted trace — при условии, что S7 результат не меняется.
5. **Guest-handler ABI harness и contract-test slices в изолированном режиме.**
   D4.1/D4.2 opt-in isolated ABI harness (`0x140`/M27/`ij 3`, extracode M26/
   `ij 2`, `0x141` refusal) и D4.3 contract-test slices (interrupt/extracode
   dispatch boundaries, hardware I/O profile/path boundaries, groundwork boundary
   contracts) допустимы как контрактные срезы; они не подключены к S7, не
   подменяют host semantics и не объявляют D4 closed.

## 6. Запрещённые shortcuts

- Не включать HardwareIoProfile/HardwareIoPath по умолчанию в `BlockMachine`.
- Не подменять unsupported extracodes no-op/fake success.
- Не эмулировать guest handler Python-callback-ом и не называть это D4.
- Не удалять/не ломать BlockIo S7 path до доказанной эквивалентности.
- Не выставлять `hardwareOsBootProven=true` без cold MONSYS boot evidence.

## 7. Критерий выхода из groundwork в реальный D4

D4 можно считать закрытым только когда есть воспроизводимый сценарий холодной
загрузки MONSYS/ОС на целевой аппаратной машине/контуре: guest handler
исполняется гостевым кодом, exchange/completion/interrupt проходят без
hosted BlockIo/DubnaIO подстановки semantics, а результат зафиксирован так же
строго, как S7. До этого момента документированные здесь контракты являются
ограничением, а не доказательством готовности.
