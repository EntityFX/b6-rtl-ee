# Инвентаризация агрессивной очистки `sim`

Дата: **29.11.2026**. Решение пользователя: «агрессивно», сохранить
**simulation + gates + specs + boot**, делать в отдельной ветке/worktree.
База: коммит `5246813` (`master`). Работа выполнена в worktree `core-cleanup`,
ветка `cleanup/core-aggressive`; затем по явной директиве пользователя всё
слито в `C:\Users\SolopiyA\projects\sim` fast-forward: `d43d45c` (чистка) и
`e2a2af8` (gate-level slice). Исходные образы лент, пользовательские документы
вне `sim`, `reports/` и сгенерированные `bin/`/`obj/` не трогались.

Результат базового коммита `d43d45c`: **597 → 451** отслеживаемых файлов,
удалено **146** (по областям: docs 18, tests 113, tools 15). После коммита
добавлены 6 файлов последовательного gate-level среза машины
(chips/tools/tests/C#), текущий состав — **457** отслеживаемых файлов в
`master`.

## Что сохранено

| Группа | Файлов | Причина |
|---|---:|---|
| `examples/` | 234 | примеры заданий и ожидаемые данные, загрузка ОС |
| `chips/` | 107 | симуляция: блоки, netlist, sequential, floating, machine core, gate-level slice |
| `tools/` | 38 | `dub_suite`, `block_suite`, `boot_probe`, экспорт/self-check gate-формата, `GateSimCSharp`, `CSharpBridge`, v2 gate-machine exporter |
| `chip_specs/` | 22 | спецификации и evidence, включая guest-handler map |
| `docs/` | 13 | рабочие документы, без архива и отчётов волн |
| `tests/` | 13 | минимальные smoke/контрактные тесты сохранённого пути и gate-среза |
| `dubs/` | 14 | локальный приёмочный набор |
| `harness/` | 7 | единый вход `.dub`, functional reference, machinery |
| `tapes/` | 6 | исходные образы носителей |
| root | 3 | `AGENTS.md`, `manifest.json`, `.gitignore` |

Список сохранённых тестов: `test_register_map.py`, `test_netlist.py`,
`test_machine_core.py`, `test_machine_dubs.py`, `test_s7_boot.py`,
`test_dub_verified_matrix.py`, `test_csharp_fixture.py`,
`test_gatesim_exporter.py`, `test_gatesim_hardware_contracts.py`,
`test_twin_model.py`, `test_verify_tapes.py`, `test_generate_gatesim_csharp.py`,
`test_gate_machine.py`.

## Что удалено

| Область | Удалено | Обоснование |
|---|---:|---|
| `tests/` | 113 | legacy-, experiment- и volume-тесты; сохранены только 12 контрактных и smoke-тестов |
| `docs/` (верхний уровень) | 12 | `alu-options`, `candidate-experiments`, `d4-hardware-os-boot-groundwork`, `full-machine-gap-analysis`, `monsys-guest-handler-map`, `parallel-workplan`, `three-hour-runbook`, `w0-track-a…d`, `w1-native-profile` — промежуточные отчёты, не рабочие спецификации |
| `docs/archive/` | 6 | `bom-planning`, `bv-captures`, `bv-intake`, `d4-slices`, `datasheet-notes`, `parallel-waves` — консолидированы ранее, вторичные источники |
| `tools/NativeDeviceOracle/` | 2 | диагностический оракул 28.11.2026, не целевой путь |
| `tools/GeneratedGateSim/` | 5 | экспериментальный straight-line генератор; генератор `tools/generate_gatesim_csharp.py` и результаты оставлены |
| прочие `tools/*.py` | 8 | `b_logical_status`, `chip_spec_evidence_lint`, `compare_boot`, `guest_handoff_probe`, `guest_handoff_reference`, `monsys_job_probe`, `native_device_differential`, `physical_bom_delta` — probe/experiment-инструменты без сохранённых тестов |

Исключение: `tools/boot_probe.py` был включён в список удаления, но **возвращён** —
`tests/test_s7_boot.py` импортирует `load_fixture`; без него С7-регрессия не
запускается.

## Исправленные ссылки

После удаления в сохранённых файлах не осталось ссылок на несуществующие
рабочие файлы. Все упоминания удалённых инструментов явно помечены как
исторические (`docs/effort-forecast.md`, `docs/s7-boot-status.md`,
`docs/hardware-implementation-plan.md`, `docs/monsys-bootstrap.md`,
`docs/csharp-gatesim-plan.md`, `docs/json-schemas.md`,
`docs/b-verified-evidence-pack.md`, `docs/logical-machine.md`,
`docs/block-machine.md`, `harness/README.md`).

Проверка markdown-ссылок: две отсутствующие цели — `reports/csharp-fortran/`
и `reports/csharp-fortran-reference/`. Это ожидаемые внешние C#-фикстуры,
не хранящиеся в репозитории; `test_s7_boot.py` пропускается без
`BESM6_FIXTURES_ROOT`.

## Проверки после чистки

- `python -X utf8 -m compileall -q chips harness tools tests` — exit `0`
  (Python 3.12.14 из `C:\Users\SolopiyA\.cache\codex-runtimes\...`).
- Импорт всех 13 тестовых модулей (12 после чистки + `test_gate_machine.py`)
  — `13 OK, 0 failed`; это проверка связности импортов, **не** прогон тестов.
- `dotnet build tools/GateSimCSharp -c Release` — `0` предупреждений, `0` ошибок.
- Экспорт netlist в новый временный каталог: 33 блока / 36 схем / 52 298 проводов /
  47 953 NAND / 12 003 корпуса, SHA-256 бинарника
  `e738c157c75f5127356db98b22f771250db16fa280ed177befee30485505214b`.
- Gate self-test: `015a7be01535967e4728d5b9c7d89eda8ac72bf3b0b26c302aff7fb0ab5c3808`.
- Contracts self-test (`--native-profile native --contracts-self-test`):
  `9b0e4e63980ff09f82962d522d894092330c579809b4a46c1dafe2bba5c3e8f1`.
- Gate-level slice: `tests/test_gate_machine.py` — **4 OK**; Python и C#
  совпадают по всем восьми хэшам состояний, экспорт детерминирован, подмена
  SHA manifest отклоняется. v2 netlist: 58 NAND, 16 link, 4 DFF.
- `dotnet build tools/CSharpBridge -c Release` в исходном worktree не
  выполнялся: csproj ссылается на соседний `..\..\..\besm6.net`, которого нет
  по пути worktree. После переноса работы в `C:\Users\SolopiyA\projects\sim`
  сборка прошла: `0` предупреждений, `0` ошибок. `besm6.net` остаётся external
  oracle, не целевым исполнителем.
- После fast-forward в `C:\Users\SolopiyA\projects\sim` повторены: `compileall`
  exit `0`, `tests/test_gate_machine.py` **4 OK**, `GateSimCSharp` `0/0`,
  `CSharpBridge` `0/0`, gate self-test и contracts self-test с прежними хэшами.
- Полный Python `unittest discover` намеренно не запускался по решению
  пользователя; текущий результат не заявляется.

## Готовность

**38.4% → 38.4%**, 29.11.2026. Чистка сократила состав репозитория и убрала
висячие ссылки; добавленный gate-level slice проверен на уровне NAND/DFF/link,
но не является полной машиной и не добавляет verified gate-level или hardware
boot. `hardwareOsBootProven=false`, `timingStatus="unknown"`.
