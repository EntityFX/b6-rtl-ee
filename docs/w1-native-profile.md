# W1: opt-in native profile, реализация и проверенные границы

Дата: 28.11.2026. Объект: [`../chips/native_profile.py`](../chips/native_profile.py)
и только opt-in контур поверх существующего
[`../chips/machine_core.py`](../chips/machine_core.py). C# репозиторий, ленты и
default S7 functional path не изменялись.

## 1. Что реализовано

| Файл | Роль | Что делает |
|---|---|---|
| `chips/native_supervisor.py` | тонкий адаптер над `SupervisorBlock` | `enter_extracode`, `enter_external`, `enter_internal`, `return_from_interrupt`; возвращает существующий `CpuTransfer`; не исполняет гостя и не вызывает hosted callback |
| `chips/memory_control_policy.py` | 50-bit control policy | `Word50Policy.form`, `valid_instruction`, `valid_operand`; исправлена маска payload в `valid_instruction` по `MemoryWord50.cs:41-43` |
| `chips/physical_memory_bridge.py` | физическая память без второй матрицы | BRZ 8 / BRS 4, panel 1..7, RAW50 import, отказ 48-bit import без объявленных control bits, DMA bypass |
| `chips/native_io_bridge.py` | завершение DMA → IRQ | реальные слова через `UvuAdapter`, latch `0x141`, проверка M17.0x400 на уровне доставки, явный отказ `MapDrumToDisk` |
| `chips/native_profile.py` | единственный владелец opt-in контура | связывает supervisor/memory/io; extracode идёт в guest vector, device completion — в `0x141` на instruction boundary |
| `chips/machine_core.py` | интеграция без изменения default | `native_profile=None` по умолчанию; native-ветки в `read`, `write`, `_fetch_word`, `flush_buffered_writes`, `step`, extracode dispatch |

### Важные уточнения контракта

- C# `EnterExternal` не проверяет M17. Бит `ExternalInterruptsBlocked=0x400`
  применяется на уровне выбора/доставки прерывания
  (`InstructionExecutor.Supervisor.cs:19-21`), поэтому `NativeSupervisor`
  по C#-контракту не блокирует entry, а `NativeProfile.deliver_external` и
  `NativeIoBridge.deliver` блокируют доставку. Это исправлено после первого
  targeted-прогона (вектор X2).
- `0x88 → 0x171`, а не `0x178`: C# switch в `SupervisorControl.cs:159-165`.
  Это исправлено после первого targeted-прогона (вектор E5).
- `guest_handler_execution`, `hosted_extracode_or_service_callback`,
  `host_free_os_boot`, timing/pinout/BOM остаются явно неподдержанными.

## 2. Что не утверждается

- Реальные handler-слова MONSYS не устанавливаются в память и не исполняются;
  см. [`w0-track-b-guest-handler.md`](w0-track-b-guest-handler.md).
- Первый MONSYS `*70` по-прежнему даёт
  `UvuAdapterError: physIo/MapDrumToDisk` и не выдаётся за аппаратный маршрут.
- RAS/CAS, refresh, арбитраж, паспортные AC К565РУ5, ns-задержки и BOM
  остаются вне contract; `timing_status = unknown`.
- Default machine без native profile сохраняет hosted `self.extracode(...)`
  и BRZ/pipeline owner.

## 3. Проверки

### Targeted (прогонялись отдельно)

- `tests/test_native_supervisor_abi.py`: **28 OK** — 8 extracode, 2 external,
  12 internal, 6 boundary/refusal vectors; M23/M26/M27/M14/K/H/ApplyC сверены
  с независимыми формулами из C#-контракта.
- `tests/test_physical_memory_bridge.py`: **8 OK** — parity/form, functional
  48 import refusal, BRZ capacity/publication, BRS self-modification,
  invalid instruction control, panel, page 0/protection, DMA bypass.
- `tests/test_native_io_bridge.py`: **4 OK** — DMA completion → `0x141`,
  delivery, M17 gate, explicit `MapDrumToDisk` refusal.
- `tests/test_native_integration.py`: **5 OK** — default hosted path unchanged,
  explicit refusal without host service, native `*70` vector, native fetch via
  bridge, external gating.

### Gate (заполняется после полного прогона)

- Полный `unittest discover`: **1490 OK в 628.325 s** (1445 базовых + 45 новых
  W1-тестов), `FULL_TESTS_OK`.
- Точный S7 comparator: **без изменений** — `step=1365277 halted=True
  unhandled=()`, `memory_diffs=0`, `output: PY 2502 CS 2502 equal=True`.

## 4. Пересчёт готовности

28.11.2026: **38.4% → 38.4%**. W1 дал новый opt-in ABI и 45 targeted-тестов;
полный `discover` — **1490 OK**, S7 gate сохранён побайтово. Boot proof,
guest handler и physical timing по-прежнему отсутствуют, поэтому процент не
повышен. Итог зафиксирован в [`effort-forecast.md`](effort-forecast.md).
