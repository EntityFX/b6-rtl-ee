# Параллельный план движения к полной машине

Дата: 27.11.2026, обновлено 28.11.2026. Это план координации суб-агентов,
а не подтверждение реализации. C# репозиторий и default S7 path не изменяются.

## Правила параллельности

1. **Один файл — один владелец.** Суб-агенты не редактируют чужие файлы.
2. **Сначала research, потом code.** Фаза W0 — только чтение и отчёты; мутации
   начинаются после того, как все четыре отчёта сверены.
3. **Интегратор единственный.** `chips/machine_core.py` и новый
   `chips/native_profile.py` изменяет только интегратор. Остальные агенты
   предоставляют модули с явными интерфейсами и не трогают runtime.
4. **Opt-in только.** Все новые режимы включаются отдельным native profile.
   S7 gate (`step=1365277`, `memory_diffs=0`, `2502/2502`) должен остаться
   побайтово тем же.
5. **Общее состояние — через существующих владельцев.** Не создавать вторую
   тень регистров, не добавлять алиасы, `C/M16` — один регистр, M0 — ноль.
6. **Explicit refusal.** Неподдержанный vector/device/timing путь — явная
   диагностика, а не молчаливый no-op.

`git worktree` в этом checkout недоступен (репозиторий не git), поэтому
изоляция обеспечивается непересекающимися файлами и одним интегратором.

## Фаза W0 — параллельная разведка (запущена)

| Трек | Session ID | Вопрос | Результат |
|---|---|---|---|
| A. Native supervisor ABI | `ses_de1336ecdffdhmPh4AVVTMpXL1` | Вектора/M14/M23/M26/M27/fault, один владелец исполнения | Готово: [`w0-track-a-native-supervisor.md`](w0-track-a-native-supervisor.md); 23 вектора, hosted-подмена локализована |
| B. Guest handler/bootstrap | `ses_de1336ecbffey0cHUGAqsCfByV` | Есть ли реальные handler-слова MONSYS, контракт `MapDrumToDisk(17,24)` | Готово: [`w0-track-b-guest-handler.md`](w0-track-b-guest-handler.md); слова найдены в более поздней памяти, но boot не доказан |
| C. E70/device/IRQ | `ses_de1336ec2ffe0rRjLjsjUMPewW` | completion → ready → `0x141` → guest ISR → `IJ 3` | Готово: [`w0-track-c-e70-irq.md`](w0-track-c-e70-irq.md); IRQ-callback отсутствует |
| D. Memory/timing/BOM | `ses_de1336ebfffefCVKxmGjWbxxjw` | 50-bit word, BRZ/BRS/RP/RZ, DMA/refresh, паспорта | Готово: [`w0-track-d-memory-timing.md`](w0-track-d-memory-timing.md); control policy и DMA bypass отсутствуют |

Критерий выхода W0: четыре отчёта, сшитые в единый `'native profile contract'`.
Пока отчёты не получены, готовность не пересчитывается.

## Фаза W1 — параллельная реализация

Код W1 реализован и сведён интегратором; details в
[`w1-native-profile.md`](w1-native-profile.md). После W0 каждый
implementation-агент получал только свой file ownership.

| Агент | Владеет (исключительно) | Не трогает | Гейт |
|---|---|---|---|
| A Supervisor | `chips/native_supervisor.py`, `tests/test_native_supervisor_abi.py`; при необходимости `chips/supervisor_block.py`, `chips/interrupt_delivery.py` | `machine_core.py`, device/memory файлы | Дифференциальные векторы из W0, hosted path не вызывается |
| B Guest image | `docs/monsys-guest-handler-map.md`, `chips/guest_image.py` (только если слова найдены), `tests/test_guest_image_fixture.py` | runtime, device/memory/supervisor файлы | SHA/адреса слов; при отсутствии — explicit blocker |
| C Device/IRQ | `chips/native_io_bridge.py`, `chips/uvu_adapter.py`, `tests/test_native_io_bridge.py` | `machine_core.py`, supervisor/memory файлы | Первый E70: 256 слов, ready, irq, `IJ 3`, без host services |
| D Memory/DMA | `chips/physical_memory_bridge.py`, `chips/memory_control_policy.py`, `chips/memory_timing_model.py`, `tests/test_physical_memory_bridge.py`, `tests/test_memory_timing_boundaries.py`, `reports/d-memory-open-questions.md`; при необходимости `chips/memory_block.py`, `chips/pipeline_block.py` | `machine_core.py`, supervisor/device файлы | Control bits, BRZ/BRS, RP/RZ, self-modification, refresh/арбитраж |
| Интегратор | `chips/native_profile.py`, `chips/machine_core.py`, `tests/test_native_integration.py`, docs | C# repo, `harness/besm6_core.py`, `tools/CSharpBridge` | Полный `discover`, S7 gate, one-owner execution |

Общие интерфейсы, которые согласуются до W1 и после этого считаются
замороженными:

```text
NativeSupervisor.enter_extracode(opcode, ea, return_word) -> CpuTransfer
NativeSupervisor.enter_external(current_k) -> CpuTransfer
NativeSupervisor.enter_internal(signal, return_word, saved_flags) -> CpuTransfer
NativeSupervisor.return_from_interrupt(reg) -> CpuTransfer
NativeIoBridge.begin_e70(control) -> transfer
NativeIoBridge.step() -> events
PhysicalMemoryBridge.read_raw/write_raw(address, value)
```

Если трек B докажет отсутствие guest handler'ов, W1 для B завершается с
blocker-документом, а не с синтетическим обработчиком.

## Фаза W2 — последовательная интеграция

1. Интегратор подключает только модули, прошедшие свой гейт W1.
2. Включается opt-in `native_profile`; default `BlockMachine()` остаётся S7.
3. Сверка на согласованных границах:
   `K,H,A,Y,R,C,ApplyC,M0..M31,M23,M26,M27`, память, periphery events, вывод.
4. Полный `unittest discover` и точный S7 comparator.

## Фаза W3 — приёмка boot

Только после W2 и при наличии реальных guest handler'ов из трека B:

1. bootstrap-слова `1032..1043` и `1536..1544` из C# фикстуры;
2. guest dispatch MONSYS из `0x140+op`/`0x141`/`0x170`/`0x171`;
3. задание и проверенный вывод;
4. состояние tape/drum/disk;
5. работоспособность после задания.

`hardwareOsBootProven` пересматривается только по этому гейту.

## Зависимости

```text
W0 A ─┐
W0 C ─┼─> W1 A/C/D ─> W2 интегратор ─> W3 boot
W0 D ─┘
W0 B ──────────────> (blocker для W3, не для W1 A/C/D)
```

A, C и D на W1-independent. B может отсутствовать как код, но его результат
обязателен до W3. Любая попытка подменить B hosted-сервисом запрещена.

## Пересчёт готовности

27.11.2026 → 28.11.2026: **38.4% → 38.4%**. W0-отчёты A/B/C/D готовы, W1-код
и 45 новых targeted-тестов зелёные; полный `discover` — **1490 OK**, S7 gate
сохранён (`memory_diffs=0`, `2502/2502`). Guest handler и boot proof отсутствуют,
поэтому процент не повышен. Дальнейший рост возможен только после W2/W3 по
фактическим verified-результатам.
