# Прогноз трудозатрат и матрица готовности

Дата: 27.11.2026, обновлено 30.11.2026. Оценка в человеко-днях для одного инженера; это прогноз, не обязательство. AI-оценка отдельно: [`ai-effort-forecast.md`](ai-effort-forecast.md).

## Текущий срез

- **Общая готовность: ~38.4%** (пересчёт по P50-весам: `209.79 / 546`).
- Контуры: **A 68%**, **B ~66%** (`user_accepted_provisional`), **C 3%**.
- **S7: 15%**; `hardwareOsBootProven=false`. D4.1/D4.2 — ABI harness (internal `0x140`/M27 + extracode M26/`ij 2`, `0x141` refuse, без remap). D4.3 — contract-test slices (interrupt/extracode dispatch, hardware I/O profile/path, groundwork boundaries); не boot proof, не guest handler wiring.
- **B-logical 16/16 закрыт**; 19 блоков — документированные исключения. Графы `separate`, `verified=False`, `timing_status="unknown"`.
- **B-verified принят по директиве пользователя** как `user_accepted_provisional`: 11/11 типов, evidence v2, consolidated intake + update3. Первичная provenance/page/figure/table не полностью валидирована; технические gaps сохранены.
- Ворота: по явному указанию пользователя 30.11.2026 все Python-тесты кроме RTL удалены; текущий `unittest discover -s tests` — **53 OK**: CPU/ISA, math/print, media, machine wrapper и Icarus-симуляции. Исторический результат до удаления — **203 OK** (`995.142s`, 29.11.2026 после CPU-only composite, `asn` shifter, C# NetList verifier и software memory); он больше не воспроизводится в текущем дереве. `dotnet build tools/GateSimCSharp -c Release` — **0 предупреждений / 0 ошибок**. Исторический полный прогон до aggressive cleanup — **1640 OK** (`885.873s`). Точный S7 подтверждён повторно без изменений: `step=1365277 halted=True unhandled=()`, `memory_diffs=0`, `PY 2502 CS 2502 equal=True`. Вентильного OS boot и непрерывного gate-Dhrystone нет: `verified=false`, `hardwareOsBootProven=false`, `timingStatus="unknown"`.
- CPU-only gate composite (не реестровый netlist): **43 схемы**, **2103 DFF**, **219 099 NAND**, **8336 link**, **54 788 корпуса**, `front_blocks=18`, `early_blocks=13`; binary SHA-256 `acfbff8240252f2d4d8bb0f7c391977299e9e394d4fbd5092b0093403a150b29`, 20-step `stateSha256 = 5313595fa9e35a412fba56431b8bd00f83bd6b7a8bb8128139723f0c61222f8e`. Опкоды: **80/80 распознано**; **47 ordinary**, **26 extracode request**, **6 supervisor boundary**, **1 gate halt**; generic trap для валидных 80 — 0. C# `MachineNetlistVerifier` — основная structural-проверка; `GateSoftwareMemory` 32K×48 и `GateDeviceBridge` `*70/*57` остаются device-слоем, не вторым ISA-исполнителем.
- Netlist реестра блоков (не gate composite): **47 651 NAND**, **11 928 пакетов КР1554ЛА3** (функциональный 4×2И-НЕ, замена K155LA3 в учёте корпусов), 61 spare, depth 194, 36 timing paths. Registry: 68 блоков / 33 explicit / 35 logical-no-netlist; coverage 21 пара, 14 uncovered.
- Целевая элементная база переведена на серию КР1554 (КМОП, 2–6 В, нормирование 3.3 В ±0.3 В и 5 В ±10 %, −45..+85 °C, DIP 14/16/20, V+ на старшем выводе, GND на выводе с номером половины корпуса; КР1554ЛА3 = 4×2И-НЕ; также КР1554ТЛ2, КР1554КП2, КР1554ИР40/ИР41). КР1554ЛА3 используется как функциональный четырёх-NAND корпус в подсчётах пакетов; первичный datasheet не подтверждён, задержки распространения не изобретаются, `timingStatus="unknown"`.
- D4/runtime: default path не изменён; host substitution и fake boot запрещены.
- W0/W1: отчёты параллельных треков удалены при агрессивной чистке
  29.11.2026. Итоговые факты (opt-in native profile, `hardwareOsBootProven=false`,
  guest handler и `MapDrumToDisk` как blocker'ы) остались в этом документе и в
  [`csharp-gatesim-plan.md`](csharp-gatesim-plan.md); 45 targeted-тестов в
  текущем урезанном наборе не сохранялись.
- Hosted E57/E50 (28.11.2026): C#-эквивалентный `*57` и полный `*50` портированы
  как явный диагностический сервис; `tests/test_block_io_e57.py` — **3 OK**,
  `tests/test_hosted_math_service.py` — **14 OK**. Dhrystone после E57 дошёл до
  `*50 70200` (4 447 253 шага); пробел закрыт, полный повторный прогон ещё не
  завершён. S7/D4 и hardware boot статус не изменены.

## Правило пересчёта

Готовность пересчитывается по проверяемым доказательствам: тесты, block-матрица, netlist/BOM, S7, evidence-контракты. Не повышать процент за саму выполненную работу без результата.

Формула: `Σ(P50_weight_i × ready_i) / Σ(P50_weight_i)`.

| Версия | Пересчёт |
|---|---|
| после S6 | 9.8% → 25.5% |
| после S7 | 25.5% → 27.8% |
| после волн 5–8 (B-logical) | 32.7% → 36.5% |
| текущий срез | 36.5% → **38.4%** |
| MONSYS job staging, 28.11.2026 | **38.4% → 38.4%** |
| Dhrystone hosted diagnostic, 28.11.2026 | **38.4% → 38.4%** |
| Native synthetic device differential, 28.11.2026 | **38.4% → 38.4%** |
| Hosted E57/E50 service port, 28.11.2026 | **38.4% → 38.4%** |
| C# native ISA differential, 29.11.2026 | **38.4% → 38.4%** |
| Агрессивная чистка (worktree `core-cleanup`, слита в `master`), 29.11.2026 | **38.4% → 38.4%** |
| Gate-level sequential slice CPU internals, 29.11.2026 | **38.4% → 38.4%** |
| K/H gate-level next-state slice, 29.11.2026 | **38.4% → 38.4%** |
| Fetch + gate-level instruction decode slice, 29.11.2026 | **38.4% → 38.4%** |
| Logical memory slice (page map + 8×50 array), 29.11.2026 | **38.4% → 38.4%** |
| Gate composite + diagnostic `atx` boundary, 29.11.2026 | **38.4% → 38.4%** |
| Arch address/register owner in gate composite, 29.11.2026 | **38.4% → 38.4%** |
| Opcode decode + four command boundaries, 29.11.2026 | **38.4% → 38.4%** |
| Научная статья о миграции на советские ИС, 29.11.2026 | **38.4% → 38.4%** |
| Аудит gate composite + диагностический Dhrystone, 29.11.2026 | **38.4% → 38.4%** |
| Разнесение по блокам и завершение набора инструкций, 29.11.2026 | **38.4% → 38.4%** |
| Приоритеты gate-готовности и инфраструктура доказательств, 29.11.2026 | **38.4% → 38.4%** |
| P1 GatePhaseContract и SystemVerilog export, 30.11.2026 | **38.4% → 38.4%** |
| Рукописный RTL вместо плоского gate dump, 30.11.2026 | **38.4% → 38.4%** |

Причина текущего прироста: B-verified v2 user-accepted + consolidated/update3 intake (S1/S3/S9) и D4.1/D4.2 ABI contract slices (S7). Физическая машина и hardware boot не подтверждены.

Для записи 28.11.2026: девять тестов подготовки задания, включая точное
совпадение drum 1 с C# S7-фикстурой и 256 шагов; Dhrystone drum совпал с
отдельным C# load-time экспортом, выполнено 100000 hosted шагов без STOP;
выведено начало заголовка MONSYS.
Нового verified запуска задания или аппаратной загрузки нет, поэтому вес S7
и общий процент не повышены. Полный hosted прогон S7 с подготовленным Python
барабаном дошёл до STOP за 1365277 шагов; вывод 2502 знака равен C#. CPU,
память и носители в этом отдельном прогоне не сравнивались.

Диагностический запуск Dhrystone на 5000 проходов остановился после 315137
шагов перед неподдержанным `*57`. Контрольный раздел на Python не получен;
C# с тем же исходником завершился с 18 контрольными значениями. Результат не
является verified и не повышает готовность. Интеграционные тесты допускают
внешний каталог фикстур; отсутствие стандартных образов отмечается skip.
Пять оригинальных лент проверены по SHA-256 и совпадают с C#-источником;
тесты проверяющего инструмента пройдены (2 OK). Фоновые попытки полного
discover завершились ошибкой инфраструктуры `Shell.NotFoundError`; нового
полного результата нет.

Проверка решета `examples/ftn.dub`: C# завершил, Python остановился перед
`*57` после 315168 шагов. Фоновый запуск копии с `*fortran` завершился ошибкой
инфраструктуры `Shell.NotFoundError`, результат не получен. Готовность
**38.4% → 38.4%**, 28.11.2026.

Native vector entry и прямой supervisor fetch: 5 направленных тестов OK,
дополнительно native integration 5, supervisor ABI 45, memory bridge 11,
default machine 7 и D4 boundary 6 OK. Слово вектора с ленты использовалось
с test-only control-битами и синтетическим `IJ`; реальный FIND и host-free
загрузка не доказаны. Фоновые попытки S7 regression/comparator завершились
ошибкой инфраструктуры `Shell.NotFoundError`; нового точного результата нет. Готовность
**38.4% → 38.4%**, 28.11.2026.

На Dhrystone до `*57` отдельно сверены CPU-поля и все 32768 слов с C#:
совпадают после барьера шести записей. 48-битная диагностика из hosted
снимка прошла через вектор `0o557` и реальные слова до вложенного `*70`, где
остановлена до I/O. Физические control-биты и начальный supervisor-state не
подтверждены; FIND и результат benchmark не получены. Это не native boot и
готовность остаётся **38.4% → 38.4%**, 28.11.2026.

Исторический (28.11.2026) синтетический host-free differential
`tools/native_device_differential.py` и независимый C#-оракул
`tools/NativeDeviceOracle` удалены при агрессивной чистке 29.11.2026 как
экспериментальные инструменты; ниже сохранён их результат как архивная запись,
не как воспроизводимая команда. Прогон проходил через
`*57 → guest vector → *70 → EXT-порты → DMA → IRQ 0x141 → IJ2/IJ3` без вызова
hosted-сервиса. Оракул и Python совпали на 24 согласованных границах по
K/H/A/Y/R/C/ApplyC, M0..M15, M14/M23/M26/M27 и I/O-полям; расхождений памяти
(32768 слов, SHA-256 `fc3a5e5d63d0465f3b42be442f899b2b4813c12dec627ef4d9b83494ec165abd`)
и носителя (1032 слова, SHA-256
`bbc1fb06dc044f7c8757b16455d966b8702a70805e8755721d68e179df3476c1`) нет,
host-вызовов 0. Это синтетическая программа, а не реальный MONSYS: обработчик
FIND, первый настоящий `*70`, подтверждённый guest-acknowledge и аппаратная
загрузка ОС по-прежнему отсутствуют. После изменений полный `discover` —
**1620 OK**, точный S7-компаратор — `step=1365277 halted=True unhandled=()`,
`memory_diffs=0`, `PY 2502 CS 2502 equal=True`. `hardwareOsBootProven=false`;
вес S7 и общая готовность не повышены: **38.4% → 38.4%**, 28.11.2026.

Hosted E57/E50, 28.11.2026: `*57` FIND/ASSIGN/RELEASE и файловые подкоманды
портированы по `HostedStorageService.Files.cs`, полный `*50` — по
`HostedMathService.Operations.cs`/`E50.cs` и `HostedClockService*.cs`.
Доказательства: `tests/test_block_io_e57.py` **3 OK**,
`tests/test_hosted_math_service.py` **14 OK**, расширенная observing-таблица
`uvu_block` и targeted decoder/native/diagnostics зелёные. Dhrystone с `*57`
дошёл до `*50 70200` и полного листинга компилятора; затем service reply
`28800` добавлен. После изменений полный `unittest discover` подтверждён:
**1640 OK** (`885.873s`). Повторный Dhrystone-прогон до STOP завершился ошибкой
инфраструктуры `Shell.NotFoundError`, результата нет; guest handler/native
I/O/hardware boot отсутствуют, поэтому веса S7/S8 и общая готовность не
повышены: **38.4% → 38.4%**, 28.11.2026.

Bootstrap из `MonsysBootstrapper.Boot` подготовлен в Python с явным hosted
opt-in, проверкой хеша и без C# fixture: 5 тестов OK, включая полное начальное
состояние и 256 шагов против C# fixture. Dhrystone вновь остановился на `*57`
после 315137 шагов; реальный FIND и native boot не доказаны. Готовность
**38.4% → 38.4%**, 28.11.2026.

Переносимость дополнительно проверена на архиве Git tree без `reports/`:
три автономных теста bootstrap и два теста 48-битной диагностики прошли,
два C#-зависимых bootstrap-теста корректно пропущены; пример MONSYS прошёл
256 шагов без ошибок. Это не проверка полного выполнения ОС.

## Сводный прогноз

| Показатель | Low | P50 | P80 | P90 |
|---|---:|---:|---:|---:|
| Без резерва | 322 | **546** | 700 | 820 |
| С резервом 20% | 386 | **655** | 850 | 1000 |

Ориентир: 1 инженер — P50 ≈ 3 года; 2 инженера — ≈ 1.5 года; 3 инженера — ≈ 1 год, но нужны роли HDL/verification, PCB, OS/compiler.

## WBS и остаток

| Этап | P50 | Готово | Остаток P50 | Комментарий |
|---|---:|---:|---:|---|
| S0 Инвентаризация | 3 | 90% | 0 | — |
| S1 Двойники/паспорта | 25 | 58% | 11 | B-verified user-accepted; primary gaps остаются |
| S2 Событийное ядро | 25 | 33% | 17 | — |
| S3 Примитивы/timing | 18 | 48% | 9 | учтена часть user-accepted таймингов |
| S4 DFF/БАК/setup | 25 | 42% | 15 | без измеренных setup/hold |
| S5 CPU/память | 70 | 78% | 15 | B-logical 16/16; S7 default path |
| S6 Машина без host-экстракодов | 65 | 100% | 0 | D2 закрыт |
| S7 ОС/компиляторы/D4 | 110 | 15% | 94 | D4.1/D4.2 ABI + D4.3 contract slices (interrupt/extracode/IO boundaries), 0x141 refuse; boot не доказан |
| S8 Все .dub/D0–D5 | 40 | 27% | 29 | — |
| S9 BOM/макет | 75 | 22% | 59 | пользовательские спецификации приняты, физики нет |
| S10 Железо/приёмка | 90 | 2% | 88 | — |
| **Итого** | **546** | **38.4%** | **337** | 20% резерв → 655 дней |

Разбор взвешенной суммы:

```text
0.90×3 + 0.58×25 + 0.33×25 + 0.48×18 + 0.42×25 +
0.78×70 + 1.00×65 + 0.15×110 + 0.27×40 + 0.22×75 + 0.02×90
= 209.79
209.79 / 546 = 38.4%
```

## Контуры

| Контур | Готовность | Что есть | Главный блокер |
|---|---:|---|---|
| A Functional `.dub` | 68% | 14/14 локальных STOP, 208 принято, 37 подготовлено, 32 исполнено | S7/S8 |
| B Chip simulator | ~66% | B-logical 16/16, B-verified user-accepted provisional, netlist/BOM/timing, S7 functional | не primary-валидированные паспорта; hardware OS boot |
| C Physical machine | 3% | планы/оценки | нет плат, подтверждённых паспортов, измерений |

Ключевые B-подсистемы: регистры 85%, комбинаторика 75%, control word 80%, цифровые двойники 60%, event core 55%, sequential 47%, БАК 55%, ALU 59%, memory 55%, microcode 32%, interrupts/IO 62%, BOM/timing 55%.

## Критический путь и риски

```text
S1 → S2/S3 → S4 → S5 → S6 → S7 → S8 → S9 → S10
```

1. **S7** — гостевая ОС/компиляторы и реальный cold boot: 94 дня остатка; `hardwareOsBootProven=false`.
2. **S5** — CPU/память: 15 дней остатка по текущей оценке, но высокая цена ошибок конвейера.
3. **S10** — физическая сборка: 88 дней; зависит от паспортов/закупки/измерений.

Риски: analog/cross-type данные не становятся Soviet primary; 74xx/2164A/K565RU7 не merge; C# — оракул, не целевая машина; частоты/корпуса не финальны до primary validation; полный резерв не покрывает отсутствие бумажных паспортов.

## Следующий шаг

Карта разрывов `full-machine-gap-analysis.md` удалена при чистке 29.11.2026;
текущая граница зафиксирована в
[`csharp-gatesim-plan.md`](csharp-gatesim-plan.md) и в разделе «Ограничения»
`docs/block-machine.md`. Порядок срезов (все новые режимы — opt-in/native
profile, default S7 не трогается):

1. **Shadow baseline:** сохранить S7 gate и полный `unittest discover`
   (**202 OK**) как отправную точку; новые режимы только opt-in/native.
2. **Один супервизорный владелец:** в native profile перенести контракт
   `SupervisorControl` (вектора `0x140+op`/`0x170`/`0x171`/`0x141`, M14/M23/M26/M27,
   `IJ 2/3`, fault-таблицу), без `HostedSupervisorBridge`.
3. **Реальный гостевой обработчик:** получить из лент MONSYS слова по векторам
   и зафиксировать адреса/SHA; при отсутствии источника — explicit blocker.
4. **Host-free первый `*70`:** реализовать или явно отклонить drum 17 → disk 24
   как device route; проверить перенос 256 слов эталонного сектора.
5. **Completion → interrupt → re-entry:** замкнуть ready → `0x141` → guest ISR →
   `IJ 3`; hosted/Python-обработчик не подменяет гостевой код.
6. **Остальные экстракоды и физическая память:** guest/hardware владельцы вместо
   hosted-сервисов; 50-битные control-биты, BRZ/BRS, RP/RZ, DMA/refresh/арбитраж.
7. **B-verified:** при необходимости primary-валидации — визуальный съём RU5
   табл. 2.13 (колонки РУ5) и Шахнов 1988 т.1 с.214–222; IP16 остаётся unresolved.

Пересчёт 27.11.2026: **38.4% → 38.4%**. Доказательства: trace-bound тест,
перенос extracode address в M14, отрицательные тесты конфликтов,
`test_d4*.py` — **58 OK**, targeted netlist — **31 OK**, S7 gate сохранён,
полный `discover` — **1445 OK**. Анализ C# и карта разрывов подтверждают,
что guest transport, автоматическая маршрутизация и загрузка ОС не добавлены;
веса/проценты этапов не повышены.

Пересчёт 28.11.2026: **38.4% → 38.4%**. Добавлены research-отчёты W0 C и D:
IRQ-callback `on_transfer_complete` отсутствует; control-bit политика `Form`
и physical DMA bypass не реализованы. Файлы runtime/C# не изменялись, новых
verified-тестов нет; готовность не повышается.

Финальный пересчёт 28.11.2026 (W1 + очистка): **38.4% → 38.4%**.
Доказательства: полный `unittest discover` **1490 OK** (`628.325s`),
S7 comparator `step=1365277 halted=True unhandled=()`, `memory_diffs=0`,
`PY 2502 CS 2502 equal=True` — гейт сохранён; 45 новых W1-тестов зелёные;
консолидация Markdown **29 → 6** архивных файлов и удаление мусора не меняют
функциональную готовность. `hardwareOsBootProven=false`, реальный guest handler,
RAS/CAS/refresh, паспорта и физическая сборка по-прежнему не подтверждены;
веса этапов не повышаются.

Итоговый пересчёт текущей задачи, 28.11.2026: **38.4% → 38.4%**.
Доказательства: `*57` hosted opt-in и полный `*50` портированы по C#,
`tests/test_block_io_e57.py` **3 OK**, `tests/test_hosted_math_service.py`
**14 OK**, Dhrystone дошёл до `*50 70200` и полного листинга компилятора.
Полный `discover` после изменений — **1640 OK** (`885.873s`); повторный
Dhrystone до STOP завершился `Shell.NotFoundError` инфраструктуры, без
verified-совпадения вывода/счётчиков с C# и без hardware boot веса S7/S8 не
повышаются. `hardwareOsBootProven=false`.

Финальный пересчёт задачи C# GateSim, 29.11.2026: **38.4% → 38.4%**.
Доказательства: `dotnet build tools/GateSimCSharp -c Release` — `0` ошибок и
предупреждений; opt-in `--native-profile native --native-boot` выполнил
`13376911` half-steps, дал `1337/1337` контрольных точек и `verified=true`
по финальным CPU/памяти/выводу/носителям; контрактный self-test
`9b0e4e63980ff09f82962d522d894092330c579809b4a46c1dafe2bba5c3e8f1`,
gate self-test `015a7be01535967e4728d5b9c7d89eda8ac72bf3b0b26c302aff7fb0ab5c3808`.
Полный Python `unittest discover` был остановлен по явному решению
пользователя, поэтому его текущий результат не заявляется. Полученный
результат относится к C# ISA-порту `chips/machine_core.py` и не является
вентильным или аппаратным boot: `guestExecution="executed"`,
`hardwareOsBootProven=false`, `timingStatus="unknown"`. Веса S7/S8 не
повышаются.

Пересчёт задачи Aggressive cleanup, 29.11.2026: **38.4% → 38.4%**.
Доказательства: `597 → 451` отслеживаемых файлов, удалено 146 (docs 18,
tests 113, tools 15); сохранены simulation/gates/specs/boot и 12 контрактных
тестов; `compileall` exit `0`, импорт 12/12 тестовых модулей, сборка
`GateSimCSharp` `0/0`, gate self-test
`015a7be01535967e4728d5b9c7d89eda8ac72bf3b0b26c302aff7fb0ab5c3808`,
contracts self-test `9b0e4e63980ff09f82962d522d894092330c579809b4a46c1dafe2bba5c3e8f1`.
Чистка убрала висячие ссылки и experiment-инструменты, но не добавила
verified-результатов gate-level или hardware boot; полный Python `unittest
discover` не запускался по решению пользователя. Подробности —
[`cleanup-inventory.md`](cleanup-inventory.md).

Пересчёт задачи Gate-level sequential slice, 29.11.2026: **38.4% → 38.4%**.
Доказательства: v2 netlist (`chips/cpu_internal_netlist.py`,
`tools/export_gate_machine.py`) с 58 NAND, 16 явными link (8 pre / 4 mid /
4 post) и 4 DFF; C# `GateMachine` отделён от `NativeMachine`/`NativeIsa`;
`tests/test_gate_machine.py` — **4 OK**, включая посемейное совпадение восьми
SHA-256 состояний Python/C# и отказ при подменённом SHA manifest. Сборка
`GateSimCSharp` — `0/0`. Это последовательный adder/register slice
без decode, памяти, I/O, guest execution, задержек и pinout; он не заменяет
C# ISA boot и не доказывает hardware/gate OS boot. `hardwareOsBootProven=false`,
`timingStatus="unknown"`; веса S5/S7/S8 не повышаются. Подробности —
[`csharp-gatesim-plan.md`](csharp-gatesim-plan.md), раздел 8.

Пересчёт после переноса всей работы в `C:\Users\SolopiyA\projects\sim`,
29.11.2026: **38.4% → 38.4%**. Доказательства: `master` переведён с
`5246813` на `e2a2af8` fast-forward (`d43d45c` cleanup + `e2a2af8` gate slice),
457 отслеживаемых файлов, рабочее дерево чистое до правки отчётности;
`compileall` exit `0`, `tests/test_gate_machine.py` **4 OK**,
`dotnet build tools/GateSimCSharp` и `tools/CSharpBridge` — `0/0`,
gate self-test `015a7be01535967e4728d5b9c7d89eda8ac72bf3b0b26c302aff7fb0ab5c3808`,
contracts self-test `9b0e4e63980ff09f82962d522d894092330c579809b4a46c1dafe2bba5c3e8f1`.
Перенос расположения и документации не добавляет verified gate-level/hardware
boot; `hardwareOsBootProven=false`, `timingStatus="unknown"`. Полный Python
`unittest discover` по-прежнему не заявляется как запущенный.

Пересчёт задачи K/H gate-level next-state slice, 29.11.2026: **38.4% → 38.4%**.
Доказательства: v2-срез `build_kh_slice()` с 312 NAND, 64 явными link
(32 pre / 16 mid / 16 post) и 16 DFF; `slice.kind` в manifest и чтение старых
v2-manifest без этого поля как `adder`; `tests/test_gate_machine.py` — **9 OK**,
включая oracle `FetchUnit`, контракт clear/hold/load и 20-шаговое посемейное
совпадение SHA-256 состояний Python/C#. `compileall` exit `0`,
`dotnet build tools/GateSimCSharp` и `tools/CSharpBridge` — `0/0`; gate
self-test `015a7be01535967e4728d5b9c7d89eda8ac72bf3b0b26c302aff7fb0ab5c3808`,
contracts self-test
`9b0e4e63980ff09f82962d522d894092330c579809b4a46c1dafe2bba5c3e8f1`.
Это K/H-срез без decode, памяти, I/O, guest execution, задержек и pinout; он не
доказывает hardware/gate OS boot. `hardwareOsBootProven=false`,
`timingStatus="unknown"`; веса S5/S7/S8 не повышаются. Подробности —
[`csharp-gatesim-plan.md`](csharp-gatesim-plan.md), раздел 8.1.

Пересчёт задачи fetch + gate-level decode slice, 29.11.2026:
**38.4% → 38.4%**. Доказательства: v2-срез `build_fetch_decode_slice()` с
263 NAND, 107 явными link (40 pre / 0 mid / 67 post), 67 DFF и единственным
владельцем состояний K/H/W/opcode/EA/reg/long; `tests/test_gate_machine.py` —
**12 OK**, включая посемейное сравнение каждого поля с `DecodeBlock` и
20-шаговое совпадение SHA-256 состояний Python/C#. `compileall` exit `0`,
`dotnet build tools/GateSimCSharp` — `0/0`. Срез декодирует внешне поданное
полуслово и сдвигает K/H, но не исполняет команды, не читает память, не имеет
I/O, guest boot, задержек и pinout; `hardwareOsBootProven=false`,
`timingStatus="unknown"`. Веса S5/S7/S8 не повышаются. Подробности —
[`csharp-gatesim-plan.md`](csharp-gatesim-plan.md), раздел 8.2.

Пересчёт задачи logical memory slice, 29.11.2026: **38.4% → 38.4%**.
Доказательства: v2-срез `build_memory_slice()` с 2023 NAND, 1287 явными link
(608 pre / 6 mid / 673 post), 673 DFF и единственным владельцем RP/RZ/адреса/физического
адреса/защиты/массива 8×50/выходного регистра; oracle сверяет каждый бит с
`PageMap` (включая NAND-наблюдение) и `FoldedRU5Memory(lanes=50)`.
`tests/test_gate_machine.py` — **16 OK**, включая 20-шаговое совпадение
SHA-256 состояний Python/C#, проверку clear/hold/load и исправление
инициализации эталона из `record["initial"]`. `compileall` exit `0`,
`dotnet build tools/GateSimCSharp` — `0/0`; gate/contracts self-test хэши
без изменений. Binary SHA-256
`f66f5b494fbcda2f9b5e3cb06bdcc16683376ce4145c8790b79411ffa86b69a7`,
финальный `stateSha256 =
8ca7444038dfac7137e4cc846d244345e2b6a8e598dfd30f69a8a7a3b5b76cca`.
Это логический срез: 8 слов вместо 32К×50, нет RAS/CAS, refresh, арбитража,
задержек, pinout, исполнения команд, I/O и guest boot. `verified=false`,
`hardwareOsBootProven=false`, `timingStatus="unknown"`; веса S5/S7/S8 не
повышаются. Подробности — [`csharp-gatesim-plan.md`](csharp-gatesim-plan.md),
раздел 8.3.

Пересчёт задачи параллельных gate-срезов и интеграции, 29.11.2026:
**38.4% → 38.4%**. Доказательства: `address_bridge` — 563 NAND, 430 link
(207 pre / 0 mid / 223 post), 223 DFF, binary SHA-256
`844110fb9a2af93d9e7b22e63fe48c8add37b6ecbfff4722590d693d34843b87`,
`stateSha256 = bd6f1785fc0de5879dd62824966cdddf2b58712ebc3b26558351dec797620f7c`;
`register_file` — 1113 NAND, 857 link (401 pre / 6 mid / 450 post), 450 DFF,
binary SHA-256 `fde60ef0276e0ae365b233bbd4370c9fdb843d20a9d683262a3720791b7f77d5`,
`stateSha256 = d2b6d32df6970e5293345423d93023cdcc090117da3c86d96431752b44ccb6a3`.
Экспортёр и C#-читатель приняли оба kind; внешние имена адресного моста
приведены к реальным портам `io.*`, поэтому trace не изменился. Целевые тесты:
`tests.test_gate_machine` **16 OK**, `test_gate_address_bridge` **4 OK**,
`test_gate_register_file` **6 OK**, `test_gate_memory_stress` **4 OK**,
`test_gate_machine_integration` **2 OK** — итого **32 OK**; `compileall` exit
`0`, `dotnet build tools/GateSimCSharp -c Release` — `0/0`; gate self-test
`015a7be01535967e4728d5b9c7d89eda8ac72bf3b0b26c302aff7fb0ab5c3808` и
contracts self-test
`9b0e4e63980ff09f82962d522d894092330c579809b4a46c1dafe2bba5c3e8f1` без
изменений. Стресс памяти：`docs/gate-memory-audit.md`, 323 такта, STATUS
`executed`. Это всё ещё изолированные логические срезы: нет композитного
раннера, связи EA→memory, исполнения команд, полной 32К×50 памяти с
RAS/CAS/refresh, gate-level I/O и guest boot. `verified=false`,
`hardwareOsBootProven=false`, `timingStatus="unknown"`; веса S5/S7/S8 не
повышаются. Подробности — [`csharp-gatesim-plan.md`](csharp-gatesim-plan.md),
разделы 8.4–8.5, и [`gate-boot-blockers.md`](gate-boot-blockers.md).

Пересчёт задачи gate composite + диагностический `atx`, 29.11.2026:
**38.4% → 38.4%**. Доказательства: композит из 7 children, 27 circuits,
1813 DFF, 3984 link (2041 pre / 130 mid / 1813 post), 14 649 NAND,
20 587 проводов, 3 669 packages, depth 129, `front_blocks=7`; binary SHA-256
`4dc76f412751671ed2441a03f8c33cfdb9c700f239ff9755e1584209b84346ec`,
20-step `stateSha256 = fdf0dedf6076ec108835de58364ae6778f636190b8e96dd276401889e0bef178`.
Найден и исправлен дефект порядка линков: `root_links + child_links`, иначе
микропоследователь читал синтетические `fault/completion_held` вместо
межблочных сигналов. Добавлены `StepInputs()` для `microsequence`, `alu52`,
`dram_control`, `guest_io`; таргетированная Python↔C# серия — **64/64 OK**.
`--machine-command atx` с oracle `besm6_core.execute_half` и тестом
`tests/test_gate_one_command.py` дал `memoryWord2 = brz0 = 0x123456789ABC`,
`retire=One`, `hold=Zero`, `stage=00`, 4-step trace
`794d2512cbb70ca25d5f369199af6a590fe39c0a3ee933386c0f4c8a8e5027c5`.
Сборка `dotnet build tools/GateSimCSharp -c Release` — `0` предупреждений,
`0` ошибок; полный Python `unittest discover` после изменений — **156 OK**
(`605.198s`). Это boundary test с внешним засевом A/BRZ: gate-контур всё ещё
не владеет A/Y/R/C/ApplyC/M0..M15, нет полной ISA-команды, guest boot и
электрической квалификации. Отчёты сохраняют `guestExecution="none"`,
`verified=false`, `hardwareOsBootProven=false`, `timingStatus="unknown"`;
веса S5/S7/S8 не повышаются. Подробности —
[`gate-readiness-checklist.md`](gate-readiness-checklist.md),
[`csharp-gatesim-plan.md`](csharp-gatesim-plan.md) §5.2 и
[`gate-boot-blockers.md`](gate-boot-blockers.md).

Пересчёт задачи arch address/register owner в gate composite, 29.11.2026:
**38.4% → 38.4%**. Доказательства: новый срез `arch_address` — 358 DFF,
979 NAND, 874 link; A/Y 2×48, R 6, C 15, ApplyC 1, M1..M15 15×15 и EA 15,
M0 — проводной ноль, C/M16 не дублируется. EA сверяется с
`AddressUnit.effective` на граничных и псевдослучайных векторах; Python↔C#
trace `762af90fb02c014bee012e5b74bbca8e916346483749df5802ff420cc3adc95a`.
Композит вырос до 8 children, 30 circuits, 2171 DFF, 4885 link, 15 628 NAND,
922 портов, `front_blocks=8`; binary SHA-256
`a56c7cbc1f0d7a4fc0e0ec477cc1ebd4f9311940b4099406058eea1b7d868268`,
20-step `stateSha256 =
601ad8c3b747affcd5e3ec7bf6d07fa0d1ea52f3a10954c55ed4738b8e9316d9`.
Диагностический `atx` теперь засевает только gate-owned `arch_a` и `fd_ea`,
а не BRZ/ALU, и занимает 5 half-step: `archA = ea = memoryWord2 = brz0 =
0x123456789ABC`, `rpk=One`, `pvr=One`, `retire=Zero`, `hold=Zero`, `stage=01`,
trace `2c9eb9667d003dfff4c871747e69c89f8199c925712d02e7bcfe248e08c07416`.
Таргетированная серия — **15 OK**; `compileall` exit `0`;
`dotnet build tools/GateSimCSharp -c Release` — `0/0`; полный Python
`unittest discover` — **163 OK** (`516.745s`). Write-стробы регистров в
композите ещё held, opcode→ALU-operation не декодирован, полной ISA-команды,
guest boot и электрической квалификации нет. `verified=false`,
`hardwareOsBootProven=false`, `timingStatus="unknown"`; веса S5/S7/S8 не
повышаются.

Пересчёт задачи opcode decode + четыре command-boundary, 29.11.2026:
**38.4% → 38.4%**. Доказательства: новый explicit NAND-декодер
`chips/gate_opcode_control.py` и front-схемы `opdecode`/`store-control` в
композите. Композит вырос до 8 children + 2 front circuits, 34 схем, 2233 DFF,
5142 link, 16 880 NAND, 922 портов, `front_blocks=10`; binary SHA-256
`0c7d31c2f3f9247fca305fbd8113a68e1ef193f5c3db29642c85acd9a45c45ee`, 20-step
`stateSha256 =
d95936f3e9430dfa55d570a20738d52b93f864523a5157958c01be678f52a9c0`.
`aax/aex/aox` выбирают AND/XOR/OR, `atx/stx` только разрешают запись в память,
остальные опкоды дают `unsupported` и запрещают writeback; DFF `dop`,
`dvalid`, `dwrite_*` фиксируются на raw RPK. Четыре диагностические команды в
`tests/test_gate_one_command.py` сверены с `besm6_core.execute_half` в Python и
C#: `atx`
`acd94d5504b33ca1e11c20509731dd3712b5c833005748eb3ad1cbba9b3641b1`,
`aax` `e9df0286e84c2be262bdb5f7fc8357dd39fbc785c5c565ea5f67ec1a5c18fb6c`,
`aex` `12a9adb4f0ba01219b156b8ce0342f1f71c30bdc0bf9c76a4d6ed87a82c46822`,
`aox` `2d2d63766e3c16485523afdee6e784e9fb42893428cd81daa40c97170df8c89e`.
Таргетированная серия — **22 OK**; полный Python `unittest discover` — **170 OK**
(`563.591s`); `compileall` exit `0`;
`dotnet build tools/GateSimCSharp -c Release` — `0/0`. Экспорт детерминирован
только при ordered tuples в декодере; set-итерация меняла binary SHA-256 между
процессами. B-операнд логических команд по-прежнему берётся прямо из
`mem_word2b` (адрес 2), а не через общий EA→physical operand mux; C/M/ApplyC и
BRZ-arbitration, арифметика/floating, 76 остальных опкодов, guest boot и
электрическая квалификация отсутствуют. `verified=false`,
`hardwareOsBootProven=false`, `timingStatus="unknown"`; веса S5/S7/S8 не
повышаются.

Пересчёт задачи fused 8:1 operand mux + адреса 2/5/7, 29.11.2026:
**38.4% → 38.4%**. Доказательства: `build_composite_operand_circuit()` в
`chips/gate_alu52.py` и его включение в front-блок композита; восемь слов
`mem_word0b..7b` и `mem_phys0..2` связаны с `alu_operand.w*/sel*`, выбранное
слово mid-линком идёт в `alu_io.b`. Заменён прямой testbench-источник
`mem_word2b`. Композит: 34 схемы, 2233 DFF, 5492 link, 17 933 NAND, 922 порта,
`front_blocks=10`; binary SHA-256
`5ff99e8d95a1a8d3e14f364b09995335036bc7211d175b83274ff6191c9fb5cb`, 20-step
`stateSha256 =
d95936f3e9430dfa55d570a20738d52b93f864523a5157958c01be678f52a9c0`
(не изменился: синтетические входы не различают слова в нулевом состоянии).
Семь диагностических случаев в `tests/test_gate_one_command.py` сверены с
`besm6_core.execute_half` в Python и C#: `atx`
`f08c77afbaae181700ba190952f82a5d76897a152f22bec61d61502384019a4b`,
`aax` `ad5a740d528d741ebea9f8fc3790ba195a85260961a0adbf474abf9dfa54dc5c`,
`aex` `c6f4f50e38e4a2593360d977f02e811e5747b9b4b155044470ab37d036a607b3`,
`aox` `f68eb91d457a17cb9a83e725c0de6953efd21549fb7fdbff5cb46e307fb8dc87`,
`atx5` `ee4e2892e1ad81d1b7a7d817e69f6f5932c19046958500bdf9a139d9a2fd3564`,
`aax5` `2cbd21e949a18ccf0c2db3f4ffc02200e1e0c135f3de8dd6e7e90a4cece2ba53`,
`aox7` `2f3cd8861732d9a83c34391cc8c83b15acc6e4ad580b1063f03f7320d8607e04`.
Прямой NAND-тест в `tests/test_gate_alu52.py` проходит все восемь слов и
X-распространение. Таргетированная серия — **22 OK**; полный Python
`unittest discover` — **174 OK** (`566.088s`); `compileall` exit `0`;
`dotnet build tools/GateSimCSharp -c Release` — `0/0`. Физический адрес в
композитном показе по-прежнему засевается тестом; живой путь
`fd_ea → mem_phys` без засева, C/M/ApplyC и BRZ-arbitration, арифметика/floating,
76 остальных опкодов, guest boot и электрическая квалификация отсутствуют.
`verified=false`, `hardwareOsBootProven=false`, `timingStatus="unknown"`; веса
S5/S7/S8 не повышаются.

Итоговый пересчёт задачи научной статьи о миграции на советские ИС,
29.11.2026: **38.4% → 38.4%**. Доказательства: подготовлен абстрактный обзор
методологии симуляции, элементной базы, оценок корпусов, компоновки и примеров
загрузки без новых исполнительных проверок. Использованы существующие факты:
полный прогон **174 OK**, точный S7 `step=1365277`, `memory_diffs=0`,
`PY 2502 CS 2502 equal=True`, архитектурная diagnostic проверка `13376911`
полушагов и `1337/1337` точек, hosted Dhrystone до `4 447 253` шагов без
verified-результата. Седьмые command-boundary и композит остаются `executed`;
`hardwareOsBootProven=false`, `timingStatus="unknown"`, веса S5/S7/S8 не
повышаются.

Пересчёт CPU-only gate + C# NetList + software memory + `asn`,
29.11.2026: **38.4% → 38.4%**. Доказательства: C# `MachineNetlistVerifier`
(`--machine-verify`) проверяет структуру и repeatable state; `GateSoftwareMemory`
подкачивает 32K×48 fixture в 8-словное gate-окно; `GateDeviceBridge` вызывает
`*70/*57` software-слой; `chips/gate_shift.py` — 96-битный NAND barrel shifter,
все `-64..63` совпали с `floating.alu_shift`; `asn` переведён из trap в
`executed`. Композит: 37 circuits, 2102 DFF, 40 395 NAND, 6879 link, 7117
портов, `front_blocks=14`; binary `ef057244b5ba7bc114b98a4ab9b61650a3bd059e2344d634ec65a994dfe7bd52`,
20-step `be9ff8c0d1f8ff35c32579437a041dba164cc8d72e51e92056b02e7916b0e835`.
80/80 decode, 17 executed, 14 частично, 3 halt, 46 trap. Полный `unittest
discover` — **203 OK** (`995.142s`), C# build `0/0`. Непрерывный Dhrystone
gate-прогон с разделённым fetch/operand-интерфейсом **не boot**: C# phase-check
фиксирует рассогласование `fd_w/fd_op` и `mem_dout/mem_phys`, reference на 500
инструкций — `K=22357`; `verified=false`,
`hardwareOsBootProven=false`. Веса S5/S7/S8 не повышаются.

Пересчёт задачи аудита gate composite и диагностического Dhrystone,
29.11.2026: **38.4% → 38.4%**. Запись уточняет предыдущую (та же дата) и
фиксирует границу без новых verified-результатов. Доказательства: полный Python
`unittest discover` — **203 OK** (`995.142s`); сборка
`dotnet build tools/GateSimCSharp -c Release` —
**0 предупреждений / 0 ошибок**. CPU-only gate composite: **37 схем**,
**2102 DFF**, **40 395 NAND**, **6879 link**, **7117 портов**,
`front_blocks=14`; binary SHA-256
`ef057244b5ba7bc114b98a4ab9b61650a3bd059e2344d634ec65a994dfe7bd52`, 20-step
`stateSha256 =
be9ff8c0d1f8ff35c32579437a041dba164cc8d72e51e92056b02e7916b0e835`. C#
`MachineNetlistVerifier` (`--machine-verify`) — основная structural-проверка;
добавлен C# `GatePhaseContract` (`--machine-phase-check`) для RPK/PVR/SPOP/
IZOP/RETIRE, `fd_w/fd_op` и `fetch_data/mem_dout`; разделённая шина
`root.fetch_data` зафиксирована в NetList. Непрерывный boot всё ещё не
доказан
topology/ports/DFF load-hold-clear и repeatable state; Python остаётся
инструментальной обвязкой. `GateSoftwareMemory` (32K×48 fixture в 8-словном
gate-окне) и `GateDeviceBridge` для `*70/*57` — device-слой, не второй
ISA-исполнитель. Добавлен NAND barrel shifter для `asn`; все сдвиги `-64..63`
совпали с `floating.alu_shift`. Опкоды: **80/80 распознано NAND-матрицей**;
**17 executed** — `atx`, `aax`, `aex`, `aox`, `asn`, `xta`, `vtm`, `utm`,
`ati`, `ita`, `utc`, `uj`, `uza`, `u1a`, `vlm`, `stop`, `ntr`; **14 частично**;
**3 gate halt**; **46 explicit trap**. Dhrystone fixture и reference получены,
но непрерывного gate-исполнения нет: диагностический прогон — 2 000 half-steps,
`retired=500`, gate `K=30705`; `CSharpBridge` на 500 инструкций — `K=22357`,
`A=29670709822392`, `R=7`. Расхождение локализовано в fetch/decode и
operand-read фазе (`fd_w`/`fd_op`, `mem_dout`/`mem_phys`), а не в device
service. Явные blockers: несовпадение полярности полуслова H в старом
диагностическом пути; общий `control.load` для `hw`/`fd_w`/`fd_op`; единственный
адресный путь памяти; отсутствие gate-level OS boot и Dhrystone. Отчёты
сохраняют `verified=false`, `hardwareOsBootProven=false`,
`timingStatus="unknown"`; веса S5/S7/S8 не повышаются. Подробности —
[`csharp-gatesim-plan.md`](csharp-gatesim-plan.md) §§5.4 и 6,
[`gate-opcode-checklist.md`](gate-opcode-checklist.md),
[`gate-boot-blockers.md`](gate-boot-blockers.md).

Пересчёт задачи разнесения по блокам и завершения набора инструкций,
29.11.2026: **38.4% → 38.4%**. Доказательства: CPU-only composite разнесён на
43 схемы, 2103 DFF, 219099 NAND, 8336 links, 54788 корпуса КР1554ЛА3,
`front_blocks=18`, `early_blocks=13`; binary SHA-256
`acfbff8240252f2d4d8bb0f7c391977299e9e394d4fbd5092b0093403a150b29`, 20-step
state SHA-256
`5313595fa9e35a412fba56431b8bd00f83bd6b7a8bb8128139723f0c61222f8e`. Формат v3:
`LinkKind.Early=3`, фаза `early`, `early_blocks`; Python и C# применяют
pre/early/mid/post в одном порядке. Опкоды: 80/80 распознаны; семантика
47 ordinary, 26 extracode_request (`*20,*21,*50..*77`), 6 supervisor boundary
(`mod, ext, *33, *46, *47, ij`), 1 gate halt (`stop`), 0 generic traps для
валидных 80. `alu_arith`, `alu_exp`, `alu_muldiv` — отдельные front-схемы до
`execution_source`; `extracode_control` формирует M14=EA, вектор 0x140+opcode
для коротких экстракодов и 0x170/0x171 для `*20/*21`, а также
`gate_extracode_request/halt/trap` outputs; CPU не исполняет гостевой handler и
не вычисляет host-математику. `a*x`/`a/x` — correctness-first комбинаторный
NAND reference, не финальный hardware/timing; последовательная оптимизация
остаётся открытой. Наблюдаемые локально тесты: opcode control 6 OK; arith 11 OK;
exp 14 OK; muldiv module 30 OK; extracode module 21 OK; extended commands
additive+multiplicative 2 OK; extracode command cases 2 OK; integration+machine
23/24 OK (единственный провал — устаревший hardcoded `frontBlocks=14`,
исправляется отдельно). Полный `unittest discover` не заявляется. Новых
verified-результатов OS boot/timing/hardware нет: `verified=false`,
`hardwareOsBootProven=false`, `timingStatus="unknown"`; веса S5/S7/S8 не
повышаются. Воспроизведение:

```powershell
python -X utf8 -m unittest tests.test_gate_opcode_control -v
python -X utf8 -m unittest tests.test_gate_alu_arith -v
python -X utf8 -m unittest tests.test_gate_alu_exp -v
python -X utf8 -m unittest tests.test_gate_alu_muldiv -v
python -X utf8 -m unittest tests.test_gate_extracode_control -v
python -X utf8 -m unittest tests.test_gate_extended_commands -v
python -X utf8 -m unittest tests.test_gate_extracode_commands -v
```

Пересчёт задачи «Приоритеты gate-готовности и инфраструктура доказательств»,
29.11.2026: **38.4% → 38.4%**. Доказательства зафиксированы в
[`gate-readiness-priorities.md`](gate-readiness-priorities.md): P0 — сведение и
проверки; P1 — `GatePhaseContract.ok=true` без seed-подстановок; P2 — retire-diff
comparer; P3 — валидатор boot-пакета; P4 — квалификация КР1554; P5 — muldiv после
P2/P3. Завершены P2, P3, P4 и КР1554-миграция. Functional four-NAND allocation
теперь использует `KR1554LA3` с `status="provisional-secondary"`; все delay-поля
`null`, вторичные 6.5/8 нс и 8.5 нс не перенесены в netlist,
`timingStatus="unknown"`. Подтверждённые targeted-прогоны в текущей сессии: boot-evidence
9 OK, retire-comparer 9 OK, КР1554-набор 65 OK, opcode-control 7 OK. Ранее
зафиксированные arith/exp/muldiv/extracode module-тесты остаются в силе, но не
являются OS-boot доказательством. P1 ещё не завершён: `GatePhaseContract.ok=true`
не подтверждён, полный `unittest discover` не пройден (попытка ушла в timeout и
не считается успехом), remote-прогон и коммит не выполнены. Comparer и валидатор
проверены только на синтетических/неполных пакетах и не повышают `verified`.
Новых верифицированных gate/OS-boot/timing/hardware результатов нет:
`verified=false`, `hardwareOsBootProven=false`, `timingStatus="unknown"`; веса
S5/S7/S8 не повышаются. Воспроизведение:

```powershell
python -X utf8 -m unittest tests.test_gate_boot_evidence -v
python -X utf8 -m unittest tests.test_gate_retire_comparer -v
python -X utf8 -m unittest tests.test_twin_model tests.test_kr1554_transition tests.test_netlist -v
python -X utf8 -m unittest tests.test_gate_opcode_control -v
```

Пересчёт задачи «P1 GatePhaseContract и SystemVerilog export», 30.11.2026:
**38.4% → 38.4%**. P1 закрыт как gate-level phase evidence: живой
`--machine-phase-check` на фикстуре даёт `phaseContract.ok=true`, `samples=12`,
`errors=[]`, `retired=3`, exit `0`; `--machine-seed-first` остаётся отдельной
диагностикой `ok=false`. Исправление сделано в gate-контуре: `root.phase_fetch`
выбирает комбинационный RPK-вердикт для capture, decode/EA и стробовы остаются
gate-owned. Текущий v3 composite: 43 схемы, 2103 DFF, 219099 NAND, 8336 links,
9039 ports, 229726 wires, 54788 функциональных корпусов КР1554ЛА3,
`frontBlocks=18`, `earlyBlocks=13`; binary SHA-256
`acfbff8240252f2d4d8bb0f7c391977299e9e394d4fbd5092b0093403a150b29`, 20-step
state SHA-256 `5313595fa9e35a412fba56431b8bd00f83bd6b7a8bb8128139723f0c61222f8e`.
SystemVerilog сгенерирован как производный артефакт из этого бинарного netlist
и manifest: `tools/export_gate_machine_sv.py`, 219099 gate-строк, 8336 link,
2103 DFF capture, 2618 output assign; сгенерированные файлы
`sv/generated/composite/` включаются в локальный коммит по явной просьбе
пользователя, push не выполняется. SV экспортер проверен 7 targeted-тестами
(детерминизм, порты, фазы, DFF, SHA). C# `dotnet build tools/GateSimCSharp -c
Release --nologo` после P1: 0 предупреждений / 0 ошибок. Полный `unittest
discover` и remote-прогон ещё не зафиксированы; из девяти обновлённых stale
golden command-boundary тестов повторно проверен `atx` (OK, 289.833 s), остальные
ожидают прогона из-за высокой стоимости каждого запуска. SV —
текстовое описание: нет симуляции, синтеза, тайминга, pinout, guest boot или
Dhrystone. `verified=false`, `hardwareOsBootProven=false`,
`timingStatus="unknown"`; веса S5/S7/S8 не повышаются. Воспроизведение:

```powershell
python -X utf8 -m unittest tests.test_gate_phase_contract tests.test_gate_machine_integration -v
python -X utf8 -m unittest tests.test_export_gate_machine_sv -v
dotnet build tools/GateSimCSharp -c Release --nologo
```

Пересчёт задачи «Рукописный RTL вместо плоского gate dump», 30.11.2026:
**38.4% → 38.4%**. Плоский `sv/generated/composite/besm6_gate_machine.sv`,
exporter `tools/export_gate_machine_sv.py` и их тесты удалены как superseded.
Вместо них добавлен source-controlled RTL в `sv/rtl/`: декодер всех 80 opcode,
52-битное АЛУ с восемью операциями и флагами, адресный узел с M0/C/M16/ApplyC,
регистровый файл с единственным хранением и clear-приоритетом, memory handshake
с 8×50 store buffer, четырёхфазный control и top-level с явными extracode/memory
границами. W-защёлка отделяет выборку от исполнения, K/H последовательно
продвигается на PVR, ветвление применяется на RETIRE, SPOP/IZOP ждут `mem_ready`.
`uza/u1a` используют режим R, `utc/wtc` ставят C только ненулевым значением,
`atx` инкрементирует M[reg] только для формы addr=0/reg=15, `vlm` — только при
взятом переходе. Многоцикловые stack-формы (`stx/xts/ita/its/sti`), floating
арифметика/экспонента/сдвиг и `rte/yta` явно трапают, а не выполняются частично.
Остальные Python-тесты удалены по явному указанию пользователя; оставлен
минимальный RTL-набор `tests/test_besm6_rtl` — **7 OK**: модульность, 80/80
opcode-таблица, выходы декодера, порты инстансов, ALU/address/register/memory
contracts, W-защёлка/ветвление/phase order, консервативный статус и опциональный
Icarus smoke. Добавлены `sv/tb/besm6_tb.sv`, `sv/tb/besm6_ram.sv`,
`sv/tb/fixtures/{smoke,hello}.mem` и `tools/rtl_sim.py`. Icarus Verilog 12
компилирует RTL (`-g2012`): smoke `xta 0/atx 1/stop` даёт `A=0x123456789abc`
и `M[1]` с тем же словом; `hello.dub` доходит до `stop` (`retired=3`,
`K=0o1001`, `H=1`) без trap/unsupported. Это симуляция CPU+RAM, **не** полный
`.dub`/ОС: `*64`/`ij` остаются границей extracode, `HI` не печатается, `R=0`
против C# hosted `R=4`. `verilator`, `yosys`, `slang`, `svlint` отсутствуют;
синтез/тайминги/эквивалентность v3 и guest boot не доказаны.
`verified=false`, `hardwareOsBootProven=false`, `timingStatus="unknown"`; веса
S5/S7/S8 не повышаются. Воспроизведение:

```powershell
python -X utf8 -m unittest tests.test_besm6_rtl -v
python -X utf8 tools/rtl_sim.py --mem sv/tb/fixtures/smoke.mem
python -X utf8 tools/rtl_sim.py --mem sv/tb/fixtures/hello.mem
```

Пересчёт задачи «RTL C/ApplyC, extracode word skip, zero operand и 2000-инструкционный differential», 30.11.2026: **38.4% → 38.4%**. Доказательства: `tools/rtl_retire_compare.py` на свежей C#-фикстуре `dhrystone-baseline-ftn` даёт `RETIRE_OK instructions=2000` и `MEMORY_OK words=32768` с нулём расхождений по K/H/A/Y/R/C/ApplyC/M0..M15 и памяти; `tests.test_besm6_rtl` — **9 OK**; hello/smoke — PASS. Исправлены: применение C/ApplyC к адресным полям ветвлений/индексных записей, `vjm` return PC, пропуск правого полуслова левым экстракодом, логический R экстракода с сохранением флагов, нулевой операнд адреса 0. Это проверенный префикс загрузки, но не STOP Dhrystone, не полный `unittest discover` и не аппаратная загрузка ОС; синтез/тайминги не выполнены, поэтому веса S5/S7/S8 не повышаются.

Пересчёт этапа «ОС + Dhrystone на RTL», 30.11.2026: **38.4% → 38.4%**.
Добавлены внешний `besm6_xc_wrapper`, `besm6_machine`, CPU FPU/stack/shift
(`besm6_fpu.sv`), полные math/print/media, ISA/machine tests. `unittest
discover` — **53 OK**. `hello` через CPU+wrapper печатает GOST `2d 42 fe`
(`HI`+EOL), `smoke` сохраняет A/M[1]. Media: `MapDrumToDisk(17→24)`, disk
288×1024, drum 0/1/16/17. Dhrystone fixture `K=1032` с media: на 2 000 000
тактов `retired=497552`, `trap=0`, `unsupported=0`, timeout; на 500 000 —
`retired=122552`. STOP и сравнение с reference не получены, поэтому это
`timeout-no-pass-claim`, не pass. `verified=false`,
`hardwareOsBootProven=false`, `timingStatus="unknown"`; синтез/тайминги и
гостевой OS handler не доказаны.


