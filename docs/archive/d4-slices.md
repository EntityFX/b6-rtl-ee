# Архив D4-срезов

Консолидация 28.11.2026. Граничный активный документ — d4-hardware-os-boot-groundwork.md; здесь сохранены детали срезов.

Объединённые документы (расширение `.md` в списке опущено, чтобы исторические ссылки не переписывались):
- `d4-first-monsys-e70`
- `wave11-d4-slice-plan`
- `wave12-d4-coldboot-harness-design`

---

## Источник: d4-first-monsys-e70

# Первый `*70` MONSYS: входы, граница гостевого пути и blocker

Дата: 27.11.2026. Срез: **opt-in тестовый эксперимент, не cold boot**.
Тест: [`test_d4_monsys_first_e70.py`](../tests/test_d4_monsys_first_e70.py).
Штатный S7-путь и исполнитель не изменены.

## Источники и исходное состояние

- [`reports/csharp-fortran/fixture.json`](../reports/csharp-fortran/fixture.json):
  `loadKind=hosted-monsys-bootstrap`, 32К слов `word48-be6`; SHA-256 памяти
  `86d1184237a55ba232194a002ae689d597bea8c4d9985f5b45708b65d1ae5c71`.
  Регистры `K=2010` (здесь и далее адреса восьмеричные), H=0, A/Y/R/C=0,
  ApplyC=0, M0–M15=0. Это **подготовленное C# начальное состояние**, а не
  аппаратный cold reset. Контрольных разрядов физических слов в дампе нет.
- В фикстуре присутствует образ диска unit 24: `word48-be6`, read-only,
  SHA-256 `e26a2036011bc33a2671b052ea63eaa60b6f577235cfe7080837978d1df1118b`.
  Drum 1 — отдельный staged job, не источник первого чтения. C# bootstrap
  задаёт hosted mapping **drum 17 (десятичное) → disk 24 (десятичное)**;
  см. [`monsys-bootstrap.md`](monsys-bootstrap.md).
- `ec_trace.log` (удалён как артефакт; строки сохранены ниже), первые две строки, имеет SHA-256
  `adae28bff67293b6e4a88ef75cac863bcdc5320657863f35fc4c3188fb89ced`:

  ```text
  02011 R: 00 070 3002 *70 3002
  [E70] m16=03002 cw=080C000011081 op=R unit=021 page=00 zone=0201 tract=01 sect=2 par=00 rawSect=0 physIo=1 sectIo=1 -> PHYSIO(drum=011,mapped=011)
  ```

  Трасса не содержит идентификатора фикстуры; связь установлена совпадением
  инструкции и управляющего слова, а не метаданными запуска. `02011` в логе —
  наблюдаемый сдвинутый K; слово фикстуры с инструкцией находится по `2010`,
  правая половина. В `PHYSIO(drum=011,mapped=011)` числа выведены C# в hex:
  это десятичные 17, тогда как `unit=021` — восьмеричное 21, тоже 17.
- Источник семантики: `Besm6.Processor/Execution/InstructionExecutor.Supervisor.cs`
  и `Supervisor/SupervisorControl.cs` в соседнем C#-репозитории; hosted-чтение:
  `Besm6.Runtime/Extracodes/HostedStorageService.Transfers.cs` и
  `Storage/TapeImage.cs`. Ни C#, ни hosted-сервис не вызываются тестом как
  исполнитель; они являются источником контракта и ожидаемой геометрии.

## События и ожидаемые результаты

1. Слово `2010 = 0x1A7FFB038602`: `vtm -5(1)` устанавливает M1=`77773` и
   переводит выборку на правую половину `2010`. Там `*70 3002`, половина
   `0x038602`, без индексирования; эффективный адрес `3002`.
2. `memory[3002] = 0x80C000011081`: чтение, physIo=1, sector-I/O=1,
   raw-sector=0, unit=17 (десятичное), тракт 1, сектор 2, параграф 0,
   адрес памяти 0, длина 256 слов. Это поля логического декодера; тайминг
   и физические контрольные разряды не определены.
3. В **C# supervisor-контракте** переход `*70` идёт на `0570`, M26=`2011`,
   M14=`3002`, сохранённые флаги — в M23. Это ожидаемый контракт, а не
   утверждение, что `BlockMachine.step()` уже сам маршрутизирует этот вызов.
4. В **hosted эталоне**, не в гостевом тракте, mapping ведёт на диск 24,
   зону 1, сектор 2: 256 слов в память начиная с адреса 0. Выбранные исходные
   1536 байт образа имеют SHA-256
   `71dbe8b716ceeaffb7bf99d582d1f791ea7791df60e7ecf1626b09aa87b03699`.
   Это офлайн-контроль входного сектора, **не проверка совершённого DMA**.
5. Теперь opt-in `GuestHandlerAbiHarness.apply_transfer` фиксирует
   `CpuTransfer.extracode_address` в M14 до передачи управления на вектор;
   тест наблюдает M14=`3002` после входа. Для внутреннего прерывания
   stale-адрес M14 сбрасывается; попытка передать `extracode_address` вне
   extracode-входа или с некорректным значением отклоняется до мутации.
   Внешний `0x141` по-прежнему отклоняется и не мутирует состояние.
6. Текущий `UvuAdapter.begin_e70()` для этого слова отказывает
   `UvuAdapterError: physIo/MapDrumToDisk ... not modelled` до запуска
   передачи. Тест проверяет отсутствие pending, перенесённых слов и изменений
   всей памяти на этой границе.

## Что фактически проверяет тест

Он загружает фикстуру в новую машину **без** `BlockIo`, выполняет реальный
`vtm` и декодирует следующий `*70`. Затем **тестовый драйвер вручную**
передаёт opcode/address/return в изолированный `GuestHandlerAbiHarness`.
Фикстура не содержит supervisor-state; тест использует начальные значения
`BlockMachine`: режим INTERRUPT, M17/status=`2017`, а при входе наблюдает
M23=`2013`. Это допущение теста, не восстановленное состояние MONSYS.
В пустой в фикстуре вектор `0570` он заранее записывает синтетическую гостевую
инструкцию `xta 3002`; машина исполняет её и читает исходное управляющее слово.
После этого драйвер отдельно передаёт значение в адаптер и проверяет отказ.
Образ диска читается только офлайн для проверки хеша, не подключается как
устройство. Нет гостевого вызова адаптера, завершения обмена, прерывания,
возврата или реального обработчика MONSYS.

Синтетическая `xta` по-прежнему не является обработчиком MONSYS: она только
демонстрирует, что гостевой код после входа видит M14=`3002`. Это снятие
контрактного разрыва, а не доказательство guest I/O.

Переход в вектор и вызов адаптера **по-прежнему выполняет тестовый драйвер, а
не автоматическое runtime wiring**. `hardwareOsBootProven=false`; эта проверка —
интеграционный диагностический срез нескольких существующих блоков, не
доказательство реального guest I/O или загрузки ОС.

## Следующий шаг

Определить источник и контракт гостевого обработчика и маршрутизации первого
physIo без выдачи hosted mapping за паспорт аппаратного контроллера; затем
проверять перенос эталонного сектора, completion и interrupt/re-entry.

---

## Источник: wave11-d4-slice-plan

# Wave 11 / D4: план срезов hardware OS boot без регрессии S7

Дата: 27.11.2026. Статус: **planning only, D4 не закрыт**.

Этот документ планирует срезы для будущего D4 (холодная загрузка MONSYS/ОС на
целевой аппаратной машине/контуре) без изменения текущего поведения S7. Документ
не является доказательством boot, не включает hosted fallback в hardware path и
не разрешает объявлять `hardwareOsBootProven=true`.

## Границы и инварианты

| Инвариант | Значение |
|---|---|
| `hardwareOsBootProven` | `false`, пока нет воспроизводимого реального cold MONSYS boot evidence на hardware/guest path. |
| S7 gate | `step=1365277`, `halted=True`, `unhandled=()`, `memory_diffs=0`, `PY 2502 CS 2502 equal=True`. Любая регрессия = stop. |
| Default path | `BlockMachine()` / S7 hosted path не меняются по умолчанию. `HardwareIoProfile`/hardware path подключаются только явным opt-in. |
| Host substitution | Никакой silent host substitution, fake success, no-op, auto-fallback в `BlockIo`/`DubnaIO`/host files. |
| Interrupt vectors | Internal supervisor entry `0x140` и external/peripheral `0x141` не смешиваются. `0x141` **не remap-ится** в `0x140`; неподдержанный путь даёт `UnsupportedDelivery`/явный отказ до mutation. |
| Unsupported extracodes | Любой extracode без доказанного hardware/guest path завершаетcя явным `UnsupportedExtracode`/unsupported result, не hosted semantics. |
| Fake boot | Запрещён. Python callback, подменяющий guest handler/OS semantics, не считается D4. |

## Базовые артефакты (read-only context)

- [`d4-hardware-os-boot-groundwork.md`](d4-hardware-os-boot-groundwork.md) — граница hosted vs D4, unsupported points.
- [`s7-boot-status.md`](s7-boot-status.md) — S7 evidence и `hardwareOsBootProven=false`.
- [`hardware-implementation-plan.md`](hardware-implementation-plan.md) — S7/S8/S10, D0–D5, S6/S9 ограничения.
- [`../chips/hardware_io_profile.py`](../chips/hardware_io_profile.py) — opt-in attach, shared `UvuAdapter`, no `BlockIo`/mounts.
- [`../chips/hardware_io_path.py`](../chips/hardware_io_path.py) — E70 disk/drum + E74 halt, explicit unsupported extracodes.
- [`../chips/uvu_transfer.py`](../chips/uvu_transfer.py), [`../chips/uvu_adapter.py`](../chips/uvu_adapter.py), [`../chips/mass_storage.py`](../chips/mass_storage.py) — logical DMA/media/route assumptions.
- [`../chips/interrupt_delivery.py`](../chips/interrupt_delivery.py) — internal `0x140` delivery only; `0x141` unsupported.
- [`../chips/extracode_dispatch.py`](../chips/extracode_dispatch.py) — explicit table/registry, no `BlockIo` substitution.
- [`../chips/block_io.py`](../chips/block_io.py) — hosted boundary; S7 default, не D4 proof.
- [`../chips/machine_core.py`](../chips/machine_core.py) — `extracode is None` by default, BRZ flush before hosted extracode, explicit `attach_block_io()`.

## Срезы

### D4.0 — Contract/gate freeze и observability

| Поле | Содержание |
|---|---|
| Цель | Зафиксировать исполнимые контракты и тесты-гейты до реализации guest boot path. Никакого runtime-поведения по умолчанию не меняется. |
| Предусловия | Текущие docs/code существуют; S7 green. |
| Файлы/контракты | `docs/d4-hardware-os-boot-groundwork.md`, `docs/archive/d4-slices.md`, `tests/test_d4_*` (новые contract tests), read-only assertions around `hardware_io_profile.py`, `hardware_io_path.py`, `interrupt_delivery.py`, `extracode_dispatch.py`, `machine_core.py`. |
| Entry criteria | Есть актуальный S7 baseline; список unsupported D4 points согласован. |
| Exit criteria | Contract tests подтверждают: default `BlockMachine` без hardware profile; `HardwareIoProfile` opt-in only; `attach()` не подменяет существующий `extracode` без `replace_extracode=True`; `0x141` -> `UnsupportedDelivery`; `hardwareOsBootProven`/docs не claim boot; S7 gate green. |
| Тесты-гейты | Точный S7 comparator: `1365277/memory_diffs=0/2502==2502`. Unit/contract tests: `UnsupportedDelivery` for `0x141`, no `BlockIo` import/call in hardware profile/path modules, default extracode unchanged. |
| Rollback/fallback | Только docs/tests; rollback = revert doc/test slice. S7 hosted path остаётся default. |
| Осталось unsupported | Весь D4: guest handler, host-free OS boot extracodes, device completion->interrupt->guest, real MONSYS cold boot, `hardwareOsBootProven=true`. |

### D4.1 — Guest handler ABI contract и изолированный harness spike

| Поле | Содержание |
|---|---|
| Цель | Определить и проверить минимальный контракт guest extracode/interrupt handler без подключения к S7 и без fake boot proof. |
| Предусловия | D4.0 green; S7 green; source-backed contract for `0x140`/`0x141`, M23/M27/GRP/save flags, return word format зафиксирован. |
| Файлы/контракты | Новый opt-in harness/module (например `chips/guest_handler_harness.py` или отдельный test harness), `interrupt_delivery.py`, `supervisor_block.py`, `machine_core.py` integration point only behind explicit opt-in profile; docs update in D4 plan/status. Никаких изменений default S7 path. |
| Entry criteria | Документирован ABI: vector source, saved registers/words, cause encoding, return/re-entry rule, ownership (`SupervisorBlock` entry vs guest code execution). |
| Exit criteria | Изолированный opt-in тест исполняет guest code handler stub через документированный ABI; проверены save/restore/return для internal `0x140` path. `0x141` остаётся unsupported/explicit refusal, если guest external path не реализован. Никакой Python callback не выдаёт себя за guest handler semantics. |
| Тесты-гейты | Новый isolated harness test suite; обязательный S7 regression gate; contract test: `0x141` not remapped. |
| Rollback/fallback | Harness/profile не подключён по умолчанию; rollback = remove opt-in harness/module, keep docs as contract-only. Fallback для S7 — existing hosted `BlockIo`. |
| Осталось unsupported | External/peripheral guest handler, real device completion delivery, host-free boot extracodes beyond spike, real MONSYS image boot, async timing, `hardwareOsBootProven`. |

### D4.2 — Host-free extracode transport для boot-critical subset

| Поле | Содержание |
|---|---|
| Цель | Расширить hardware path с `*70/*74` до минимального boot-critical extracode subset, необходимого реальному MONSYS boot, но только через явный hardware/guest path. |
| Предусловия | D4.1 ABI spike green; инвентаризация boot-critical extracodes по trace MONSYS подтверждена; для каждого extracode выбран owner: hardware device path, guest handler, или explicit unsupported. |
| Файлы/контракты | `hardware_io_path.py`/new hardware extracode handlers, `extracode_dispatch.py` registry entries, `hardware_io_profile.py` wiring, `uvu_adapter.py`/`mass_storage.py`/`uvu_transfer.py` as needed, `machine_core.py` only explicit opt-in integration. `block_io.py` не используется hardware path. |
| Entry criteria | Для каждого boot-critical extracode есть контракт: inputs, memory/register effects, completion, errors, unsupported cases. Нет silent host fallback. |
| Exit criteria | Opt-in hardware profile обрабатывает выбранный boot-critical subset; unsupported extracodes дают `UnsupportedExtracode` с reason; trace/log фиксирует route `hardware/guest/unsupported`; S7 default unchanged. |
| Тесты-гейты | Unit tests per extracode; negative tests for unsupported/fallback prohibition; S7 exact gate; optional MONSYS trace diff in isolated harness (не proof D4). |
| Rollback/fallback | Feature flag/profile-only wiring; rollback = unregister handlers / keep subset unsupported. S7 remains on `BlockIo`. |
| Осталось unsupported | Полный hosted service table equivalence, tape/terminal/printer/mount semantics unless boot-critical and proven, guest OS handler completion loop, real cold boot evidence. |

### D4.3 — Device completion, interrupt delivery, guest re-entry

| Поле | Содержание |
|---|---|
| Цель | Связать logical device/channel completion с interrupt delivery и guest handler re-entry без смешения `0x140/0x141` и без fake timing claims. |
| Предусловия | D4.1 ABI + D4.2 boot-critical transport subset; `UvuTransferEngine`/adapter provide observable completion/ready/error; interrupt controller contract reviewed. |
| Файлы/контракты | `interrupt_delivery.py`, `interrupt_controller.py`/related owners, `uvu_transfer.py`, `uvu_adapter.py`, `hardware_io_profile.py`, opt-in machine integration; docs for acknowledge/save/restore/re-entry. |
| Entry criteria | Определён один source of truth для ready/error/completion; documented acknowledge policy; re-entry condition; explicit timing model (`unknown` unless proven). |
| Exit criteria | В opt-in harness completion генерирует допустимый delivery decision: internal `0x140` path только где source-backed; external/peripheral `0x141` либо реализован отдельным контрактом, либо остаётся `UnsupportedDelivery`. Guest handler получает управление, обрабатывает cause, возвращается по ABI; pending/ack semantics тестированы. |
| Тесты-гейты | Deterministic unit/integration tests for completion->delivery->handler->re-entry; tests that `0x141` is never remapped to `0x140`; no-mutation-before-refusal tests; S7 exact gate. |
| Rollback/fallback | Keep delivery path opt-in; on failure disable hardware interrupt wiring and fall back to D4.1/D4.2 isolated harness only. S7 untouched. |
| Осталось unsupported | Real async latency, electrical/pinout timing, full device controller behavior, real MONSYS cold boot, unsupported external device classes. |

### D4.4 — Cold-boot media/harness и наблюдаемость

| Поле | Содержание |
|---|---|
| Цель | Подготовить воспроизводимый opt-in cold-boot harness для MONSYS image/media и диагностики, не объявляя D4 closed. |
| Предусловия | D4.2/D4.3 sufficient for selected boot path; MONSYS media image and expected checkpoints identified; observability does not mutate S7 default. |
| Файлы/контракты | Opt-in boot harness/tooling under `tools/` or `chips/` test harness, `mass_storage.py`/image adapters, read-only trace/report artifacts under `reports/` or `artifacts/` when run, docs status update. No host mounts/files in hardware execution path except explicit offline image preparation input. |
| Entry criteria | Есть boot scenario spec: cold start state, image/source, checkpoint sequence, stop condition, logs/artifacts, comparison policy. |
| Exit criteria | Harness может запустить opt-in cold boot attempt, собрать route/interrupt/extracode/unsupported trace, и детерминированно остановиться на unsupported/failure/success checkpoint. Никакой PASS без real evidence; reports mark `hardwareOsBootProven=false` until D4.5. |
| Тесты-гейты | Harness smoke tests on synthetic/minimal images; S7 exact gate; artifact schema/report tests. |
| Rollback/fallback | Harness is opt-in; rollback = disable harness entrypoint. No effect on S7 or default machine. |
| Осталось unsupported | Actual successful MONSYS cold boot on target contour, device parity gaps, timing unknowns, full D5 repeatability. |

### D4.5 — Реальное cold MONSYS boot evidence (закрытие D4)

| Поле | Содержание |
|---|---|
| Цель | Получить воспроизводимое доказательство холодной загрузки MONSYS/ОС без hosted BlockIo/DubnaIO semantics substitution. |
| Предусловия | D4.1–D4.4 green; boot-critical extracodes covered; guest handler + completion + interrupt + re-entry proven; media/image path deterministic; all unsupported points either resolved or explicitly out-of-scope for the proven contour. |
| Файлы/контракты | Boot-critical hardware path modules, guest handler path, media/device adapters, reproducible report artifact with command/config/image identity/checkpoints; status docs may set `hardwareOsBootProven=true` only after evidence lands. |
| Entry criteria | Preflight checklist: no BlockIo/DubnaIO in execution path; no silent fallback; `0x141` policy respected; S7 green; deterministic harness. |
| Exit criteria | Reproducible cold MONSYS boot run reaches documented STOP/result checkpoint via guest handler and hardware/guest extracode path. Evidence artifact records image identity, commands, checkpoints, route trace, absence of hosted substitution, and S7 non-regression. Только после этого допускается `hardwareOsBootProven=true` в status docs. |
| Тесты-гейты | Repeated cold boot runs with identical expected checkpoints; S7 exact gate before/after; negative audit for host-service usage; unsupported extracode audit shows no silent fallback. |
| Rollback/fallback | If proof fails, keep `hardwareOsBootProven=false`, retain S7 hosted default, publish failure report with unsupported cause; do not fake success. |
| Осталось unsupported | Anything not covered by the proven contour: full 208 `.dub` D4/D5, real controller electrical/timing/pinout/BOM, tape/terminal/printer parity beyond boot needs, historical timing fidelity. |

## Главные гейты (обязательные на каждом кодовом срезе)

1. **S7 regression:** `python -X utf8 tools/compare_boot.py --fixture reports/csharp-fortran --reference reports/csharp-fortran-reference --max-steps 3000000 --no-loop-detect` даёт `step=1365277 halted=True unhandled=() memory_diffs=0 PY 2502 CS 2502 equal=True`.
2. **Opt-in only:** `BlockMachine()` default не создаёт и не подключает `HardwareIoProfile`/`HardwareIoPath`; existing `extracode` не заменяется без явного `replace_extracode=True`.
3. **No silent host substitution:** hardware path не импортирует/не вызывает `BlockIo`/`DubnaIO`/host mounts/files; unsupported path = explicit error.
4. **Vector contract:** `0x141` external/peripheral не remap-ится в `0x140`; unsupported delivery = `UnsupportedDelivery` до mutation/ack side effects, согласно контракту.
5. **No fake boot:** guest handler execution должен быть гостевым кодом по ABI; Python callback не считается доказательством D4. `hardwareOsBootProven` остаётся `false` до D4.5 evidence.

---

## Источник: wave12-d4-coldboot-harness-design

# Wave 12 / D4: design opt-in cold-boot harness (без runtime кода)

Дата: 27.11.2026. Статус: **design only, не реализовано, D4 не закрыт**.

Документ задаёт контракт будущего opt-in harness для попыток холодной загрузки
MONSYS/ОС по D4-контуру. Он не добавляет runtime-код, не меняет default S7 path,
не подключает `HardwareIoProfile`/`BlockIo`/`DubnaIO` по умолчанию и не даёт
основания выставлять `hardwareOsBootProven=true`.

Связанные артефакты:

- [`archive/d4-slices.md`](archive/d4-slices.md) — D4.4/D4.5, гейты и
  rollback.
- [`d4-hardware-os-boot-groundwork.md`](d4-hardware-os-boot-groundwork.md) —
  hosted boundary, unsupported points, запреты shortcut.
- [`s7-boot-status.md`](s7-boot-status.md) — S7 evidence и
  `hardwareOsBootProven=false`.
- [`../tools/compare_boot.py`](../tools/compare_boot.py) — точный S7 comparator.
- [`../chips/hardware_io_profile.py`](../chips/hardware_io_profile.py),
  [`../chips/hardware_io_path.py`](../chips/hardware_io_path.py),
  [`../chips/interrupt_delivery.py`](../chips/interrupt_delivery.py),
  [`../chips/extracode_dispatch.py`](../chips/extracode_dispatch.py),
  [`../chips/block_io.py`](../chips/block_io.py) — границы контрактов.

## 1. Цель и не-цели

| Поле | Контракт |
|---|---|
| Цель | Определить воспроизводимый, opt-in, наблюдаемый harness для cold MONSYS boot attempts через D4 contour: guest handler + hardware/guest extracode path + device completion/interrupt/re-entry. |
| Не-цель | Не доказать D4. Не реализовывать guest handler, device controller, timing fidelity, full extracode parity. |
| Не-цель | Не менять `BlockMachine()` default, не включать hardware path автоматически, не подменять S7 hosted path. |
| Не-цель | Не генерировать fake PASS/success без реального evidence. |

## 2. Границы безопасности

1. **Explicit opt-in only.** Harness запускается только явной командой/конфигом.
   Импорт или наличие harness не меняет поведение `BlockMachine`,
   `tools/compare_boot.py`, `boot_probe.py`, тестов S7 или default hosted path.
2. **No host substitution.** В execution path холодного boot запрещены
   `BlockIo`, `DubnaIO`, host mounts, host file I/O как семантика extracode,
   Python callbacks, выдающие себя за guest handler/OS/device completion.
3. **No silent fallback.** Любой unsupported extracode/device/interrupt/contract
   даёт явный отказ/diagnostic до mutation, либо детерминированный failure record.
   Авто-переход в hosted path запрещён.
4. **No fake success.** `status=pass` допустим только при выполнении всех
   evidence gates в разделе 8. До D4.5 evidence `hardwareOsBootProven` остаётся
   `false` во всех report/artifact/status outputs.
5. **S7 non-regression.** Любой кодовый срез, связанный с harness, обязан
   сохранять точный S7 gate. Harness design сам по себе код не меняет.

## 3. Предлагаемый CLI / конфиг (design)

Реализация не входит в эту волну. Имена CLI/модулей ниже — контрактные
кандидаты; фактический код должен появиться только в отдельном opt-in срезе.

### 3.1 CLI

Кандидат: `python -X utf8 tools/coldboot_harness.py ...` или эквивалентный
opt-in entrypoint под `tools/`. Не добавлять в default test discovery как
обязательный runtime path.

| Аргумент | Обяз. | Назначение |
|---|---:|---|
| `--config <path>` | да | JSON-конфиг сценария cold boot. Единственный источник истины для scenario/run parameters. |
| `--out <dir>` | да | Каталог артефактов run. Harness создаёт только внутри этого каталога и temp workspace; существующие файлы не перезаписывает без `--force`. |
| `--dry-run` | нет | Только валидация конфига, артефактов, preflight gates, schema; execution не запускается. |
| `--max-steps <int>` | нет | Верхний лимит полуслов/steps; default задаётся конфигом. Обязателен эффективный лимит, unbounded run запрещён. |
| `--checkpoint <id>` | нет | Остановиться после именованного checkpoint для диагностики; не превращает partial run в PASS. |
| `--force` | нет | Явное разрешение перезаписать `--out`/derived artifacts. Без него существующий non-empty out = error. |
| `--report-format json` | нет | Формат machine-readable report; v1 = JSON. Текстовый summary может генерироваться рядом, но JSON обязателен. |
| `--audit-host-paths` | нет | Включить строгий runtime/import audit на BlockIo/DubnaIO/host-service usage; для CI/evidence runs рекомендуется default=true в конфиге. |

CLI не должен иметь флагов вида `--allow-host-fallback`, `--fake-success`,
`--assume-guest-handler`, `--mark-proven`.

### 3.2 Конфиг

Формат: JSON, UTF-8, versioned schema (`schema: "d4-coldboot-harness-v1"`).

```json
{
  "schema": "d4-coldboot-harness-v1",
  "scenario_id": "monsys-coldboot-d4",
  "description": "Opt-in cold MONSYS boot attempt; design/example only",
  "machine": {
    "profile": "hardware_io_profile",
    "guest_handler": {
      "mode": "guest_code",
      "entry_contract": "d4-abi-v1",
      "handler_image": "path-or-artifact-id"
    },
    "interrupts": {
      "internal_vector": "0x140",
      "external_vector": "0x141",
      "external_policy": "unsupported_until_contract"
    },
    "timing_model": "logical_unknown"
  },
  "media": {
    "monsys_image": {
      "path": "reports/.../media-disk-24.bin",
      "sha256": "...",
      "format": "word48-be6",
      "role": "boot_disk",
      "unit": 24,
      "read_only": true
    },
    "drum_image": null
  },
  "execution": {
    "max_steps": 3000000,
    "stop_on_unsupported": true,
    "stop_on_first_failure": true,
    "deterministic": true
  },
  "checkpoints": [
    {"id": "boot_entry", "kind": "pc_or_k", "value": "0o...."},
    {"id": "guest_handler_ready", "kind": "contract_event", "value": "guest_handler_installed"},
    {"id": "monsys_prompt_or_stop", "kind": "output_or_stop", "value": "..."}
  ],
  "gates": {
    "require_s7_regression": true,
    "require_no_host_substitution": true,
    "require_explicit_opt_in": true,
    "allow_hardware_os_boot_proven": false
  }
}
```

Правила конфига:

- Неизвестные поля = validation error, кроме явно зарезервированного
  `extensions` object.
- Пути разрешаются относительно каталога конфига, затем canonicalize; запись
  вне `--out` запрещена.
- `machine.profile` допускает только opt-in hardware profile; значение,
  подразумевающее hosted BlockIo/DubnaIO, недопустимо.
- `guest_handler.mode=guest_code` обязателен для evidence run. Режимы
  `python_callback`, `host_stub`, `noop` недопустимы.
- `gates.allow_hardware_os_boot_proven` может быть только `false` до принятого
  D4.5 evidence process; если конфиг ставит `true`, harness отклоняет run.

## 4. Входные артефакты

| Артефакт | Назначение | Контракт |
|---|---|---|
| Config JSON | Сценарий run | Schema-validated, versioned, no unknown fields. |
| Boot media image(s) | MONSYS/disk/drum input | Явный путь, формат, `sha256`, role, unit, read-only flag. Offline input; runtime execution не читает host files как device service. |
| Guest handler artifact | Гостевой код/образ handler | Требуется, когда сценарий заявляет guest handler path; Python callback не заменяет. Формат/ABI фиксируются отдельным D4.1 contract. |
| Checkpoint spec | Ожидаемые наблюдаемые точки | Именованные checkpoints; каждый имеет kind/value/source. |
| Optional baseline references | Сравнение/диагностика | Только read-only reference; несовпадение не может автоматически становиться PASS. |
| Environment metadata | Воспроизводимость | OS, Python, git revision/dirty state, timestamp, command line, config hash. |

Harness не должен требовать доступ к host-mounted DubnaIO files во время
execution. Любая offline подготовка image выполняется до run и фиксируется как
input artifact с hash.

## 5. Ожидаемые наблюдаемые точки

Harness обязан собирать наблюдаемые точки без мутации S7 default path.

| Категория | Точки наблюдения | Минимальные поля |
|---|---|---|
| Lifecycle | start/end, config validation, preflight, stop reason | `ts`, `event`, `status`, `detail` |
| CPU/state | step, `K`, half, halted, selected registers/memory checkpoints | `step`, `k`, `half`, `halted`, optional `cpu`, `mem_hash/checkpoint` |
| Extracode route | decode/dispatch/execute/refuse | `step`, `opcode`, `route=guest|hardware|unsupported|forbidden`, `reason`, `owner` |
| Interrupt/delivery | source, vector, accept/refuse, ack, re-entry | `step`, `source`, `vector`, `decision`, `reason`, `saved_state_ref`, `reentry_k` |
| Device/channel | request, pending, progress, completion, ready/error | `device`, `unit`, `op`, `state`, `ready`, `error`, `transfer_id` |
| Guest handler ABI | entry, cause, return, violated contract | `entry_vector`, `cause`, `saved_regs`, `return_word`, `result` |
| Checkpoints | expected/observed/missing | `id`, `expected`, `observed`, `pass`, `evidence_ref` |
| Audit | host substitution/import/runtime guard | `audit`, `pass`, `violations[]` |
| S7 gate | comparator result if run as gate | command, step, halted, unhandled, memory_diffs, output equality, pass |

Наблюдаемость не должна подменять отсутствующий контракт. Например, отсутствие
guest handler фиксируется как `missing_guest_handler`, а не как успешный
internal handler callback.

## 6. Формат отчёта

### 6.1 Артефакты run

Кандидат layout:

```text
<out>/
  report.json            # machine-readable, обязательный
  summary.md             # optional human summary, не источник истины
  events.ndjson          # optional event stream
  checkpoints.json       # optional extracted checkpoint results
  audit.json             # optional detailed audit
  input-manifest.json    # hashes/paths/roles resolved inputs
```

### 6.2 `report.json` (v1 contract)

| Поле | Тип/контракт |
|---|---|
| `schema` | `"d4-coldboot-harness-report-v1"` |
| `run_id` | stable unique id |
| `timestamp` | ISO 8601 |
| `config` | path + sha256 + resolved scenario id |
| `inputs` | media/handler/reference manifests with sha256/format/role |
| `environment` | os, python, cwd, git revision/dirty if available |
| `preflight` | gate results; any hard-gate failure => overall not pass |
| `execution` | started, finished, max_steps, steps, halted, stop_reason |
| `checkpoints` | observed/missing/failed with evidence refs |
| `routes` | extracode/interrupt/device route summary; counts by `guest/hardware/unsupported/forbidden` |
| `unsupported` | normalized unsupported/failure records (section 7) |
| `audit` | host-substitution audit, opt-in audit, S7 gate audit |
| `evidence` | references to logs/events/artifacts |
| `result` | `pass | fail | unsupported | blocked | dry_run` |
| `hardwareOsBootProven` | always `false` until D4.5 evidence accepted; design/harness cannot set true |
| `notes` | explicit limitations/unknowns |

### 6.3 Семантика `result`

| Result | Значение |
|---|---|
| `dry_run` | Только validation/preflight, execution не выполнялся. Не PASS. |
| `unsupported` | Достигнут явный unsupported contract; нет silent fallback; не PASS. |
| `blocked` | Не хватает обязательного input/contract/gate (например missing guest handler, missing S7 gate, missing image hash). Не PASS. |
| `fail` | Нарушен контракт, checkpoint mismatch, timeout, audit violation, или nondeterministic/unsafe behaviour. Не PASS. |
| `pass` | Только если выполнены все evidence gates раздела 8. До D4.5 это практически недостижимо и не должно эмулироваться. |

## 7. Гейты

| Gate | Обязательность | PASS критерий | Fail/Block поведение |
|---|---|---|---|
| S7 regression | обязательный для кодовых срезов harness/D4 | `python -X utf8 tools/compare_boot.py --fixture reports/csharp-fortran --reference reports/csharp-fortran-reference --max-steps 3000000 --no-loop-detect` даёт `step=1365277 halted=True unhandled=() memory_diffs=0 PY 2502 CS 2502 equal=True` | Любое отклонение = `fail`; merge/claim запрещён. |
| No host substitution | обязательный | Execution path не использует `BlockIo`, `DubnaIO`, host mounts/files, hosted math/print/terminal/sys semantics; audit clean. | Нарушение = `fail`, severity critical. |
| Explicit opt-in | обязательный | Hardware/guest boot path активируется только явным CLI/config/profile; default paths unchanged. | Неявная активация = `fail`. |
| `hardwareOsBootProven` false until evidence | обязательный | Все reports/docs emitted by harness имеют `hardwareOsBootProven=false`, пока нет D4.5 evidence package. | Любая попытка выставить true без evidence = `fail`. |
| No fake success | обязательный | Нет PASS без checkpoints, route audit, guest handler evidence, no-host-substitution evidence. | Synthetic/pass-through success = `fail`. |
| Deterministic stop | обязательный | Любой unsupported/timeout/error даёт deterministic stop_reason и artifact. | Hang/undefined stop = `fail`. |

## 8. Evidence gates для будущего PASS

Harness может вернуть `pass` только если одновременно истинно:

1. Run использует opt-in hardware/guest path; `BlockIo`/`DubnaIO` не участвовали
   в execution semantics.
2. Guest handler — гостевой код по ABI; нет Python callback substitution.
3. Все boot-critical extracodes на пройденном пути имеют доказанный route
   `hardware` или `guest`; unsupported routes отсутствуют.
4. `0x141` policy соблюдена: не remap в `0x140`; unsupported external delivery
   до реализации остаётся явным отказом.
5. Device completion/interrupt/re-entry зафиксированы в trace/events.
6. Достигнут документированный MONSYS checkpoint/STOP по согласованному сценарию.
7. S7 regression gate зелёный до/после кодового среза.
8. Отчёт содержит hashes входов, command/config, checkpoint evidence, audit.
9. Отдельный D4.5 evidence review принял артефакт; только тогда внешний status
   doc может поменять `hardwareOsBootProven`.

До выполнения всех пунктов harness обязан возвращать `unsupported`, `blocked`
или `fail`, но не `pass`.

## 9. Failure taxonomy

Каждый failure/unsupported record нормализуется:

```json
{
  "code": "unsupported_extracode",
  "severity": "blocker|critical|error|warning",
  "stage": "preflight|boot|extracode|interrupt|device|checkpoint|audit|report",
  "step": 12345,
  "source": "extracode|interrupt|device|config|audit|s7",
  "detail": "human-readable",
  "evidence_ref": "events.ndjson#L..."
}
```

| Code | Когда | Severity | Ожидаемое поведение |
|---|---|---|---|
| `unsupported_extracode` | Встретился extracode без доказанного hardware/guest path. | blocker | Deterministic stop; route=`unsupported`; no host fallback; result `unsupported` или `fail` по policy. |
| `missing_guest_handler` | Сценарий требует guest handler, но ABI/artifact/entry contract отсутствует или не guest_code. | blocker | Preflight или runtime block before fake handling; result `blocked`. |
| `device_timeout` | Device/channel completion не наступил в пределах deterministic limit/budget. | error/blocker | Stop with timeout; record pending state; no success. |
| `device_contract_missing` | Нет owner/contract для ready/error/completion/ack/timing. | blocker | Preflight or explicit refusal before mutation. |
| `interrupt_contract_missing` | Нет контракта для vector/source/ack/save/restore/re-entry. | blocker | `UnsupportedDelivery`/blocked; no remap. |
| `unsupported_interrupt_delivery` | Доставка запрещена контрактом, напр. `0x141` external path не реализован. | blocker | Explicit refusal before mutation/ack side effects. |
| `host_substitution_detected` | Обнаружен BlockIo/DubnaIO/host mount/callback substitution в execution path. | critical | Immediate fail; audit violation. |
| `s7_regression` | S7 gate не совпал с эталоном. | critical | Fail; D4 work cannot claim progress. |
| `checkpoint_missing` | Ожидаемый checkpoint не достигнут. | error | Fail/unsupported depending on cause; never pass. |
| `checkpoint_mismatch` | Checkpoint достигнут, но observed != expected. | error | Fail with evidence. |
| `config_invalid` | Schema/unknown fields/bad hashes/unsafe paths. | error | Preflight fail/block. |
| `nondeterministic_observation` | Повторяемый сценарий дал несовместимые route/checkpoint/audit результаты при одинаковых inputs. | critical | Fail; evidence invalid. |
| `fake_success_attempt` | Попытка пометить PASS/proven без required evidence gates. | critical | Fail; report forced non-pass. |

Taxonomy расширяема, но новые codes не должны ослаблять severity для
host substitution, fake success, S7 regression или unsupported delivery.

## 10. Как harness не подменяет BlockIo/DubnaIO по умолчанию

| Контроль | Контракт |
|---|---|
| Default runtime | `BlockMachine()` по умолчанию не создаёт hardware cold-boot harness/profile. Existing S7/hosted tests и tools не импортируют harness как side effect. |
| Opt-in wiring | Только явный config/CLI создаёт D4 execution context. `attach_block_io()`/hosted services не вызываются execution path. |
| Import/runtime audit | Harness report включает audit: запрещённые modules/symbols/call routes (`BlockIo`, `DubnaIO`, host mount loaders, host print/math/terminal syscall handlers) в execution trace. |
| No silent fallback | При отсутствии hardware/guest route harness фиксирует unsupported и останавливается; он не вызывает hosted extracode как backup. |
| Offline vs execution | Чтение media image с диска хоста допустимо только на этапе offline input preparation/load-before-run; во время execution device semantics идут через D4 media/device contracts, не через DubnaIO/host file callbacks. |
| Evidence labeling | Любой artifact, полученный с hosted path, не маркируется как D4 cold-boot evidence. Harness report имеет отдельное поле `execution_route_class=d4_opt_in` и audit evidence. |
| S7 isolation | S7 fixture/reference и `compare_boot.py` остаются hosted reference flow; harness не переопределяет их loaders/format. |

## 11. Rollback / failure policy

- Harness — opt-in design/tooling. Rollback = не запускать/не подключать/удалить
  opt-in entrypoint; default S7 path не затрагивается.
- Любой fail/unsupported/blocked run оставляет артефакты диагностики и не меняет
  `hardwareOsBootProven`.
- При audit violation или S7 regression дальнейшие D4 claims блокируются до
  устранения причины.

## 12. Ключевые контракты (кратко)

- **Opt-in only**: no default wiring, no side effects on `BlockMachine()`/S7.
- **No host substitution**: no `BlockIo`/`DubnaIO`/host mounts/callback semantics
  in execution path.
- **No silent fallback**: unsupported => explicit deterministic record/stop.
- **No fake success**: `pass` невозможен без real evidence gates; no
  `hardwareOsBootProven=true` until D4.5 evidence.
- **S7 gate mandatory**: exact `compare_boot.py` result must stay green.
- **Vector contract**: `0x141` never remapped to `0x140`; unsupported delivery
  refuses before mutation.
- **Guest handler is guest code**: Python callback is not D4 evidence.
- **Report honesty**: `result` and `hardwareOsBootProven` reflect evidence, not
  intent.

