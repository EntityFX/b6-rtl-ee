# Инвентаризация очистки `sim`

Этап S0 единого плана. Действие по каждому файлу: **keep**, **migrate**,
**archive**, **remove-later**. Ничего не удаляется, пока новый путь не имеет
эквивалентных тестов. Исходные образы, пользовательские PDF/PPTX и чужие
изменения не затрагиваются.

Фактическая очистка выполнена 28.11.2026: удалены корневые `*.bin`,
`ec_trace.log`, кэши Python; 29 устаревших/промежуточных `.md` объединены в
6 архивных документов в `docs/archive/`. Ссылки в коде, тестах и JSON
перенаправлены на новые пути.

## Целевое ядро

| Путь | Действие | Причина |
|---|---|---|
| `AGENTS.md` | keep | правила проекта и актуальный вход |
| `manifest.json` | keep | контрольные суммы исходных лент |
| `docs/hardware-implementation-plan.md` | keep | единый план |
| `docs/logical-machine.md` | keep | блоки и конвейер |
| `docs/dub-loading-status.md` | keep | фактическое покрытие `.dub` |
| `docs/candidate-experiments.md` | keep | проверенные гипотезы кандидатов |
| `chips/register_map.py` | keep | единственный реестр регистров |
| `chips/netlist.py` | keep | базовые NAND-сети и контроль слова |
| `chips/chip_budget.py` | keep | предварительная смета; заменить BOM из netlist |
| `chips/candidate_models.py` | keep | эксперименты АЛУ/памяти |
| `chips/specs/*.md` | keep | карточки элементной базы |
| `chip_specs/*` | keep | цифровые двойники, S1 |
| `harness/machine.py` | keep | единый вход `.dub` |
| `harness/dubna.py` | keep до S7 | загрузчик/экстракоды; заменить гостевым |
| `harness/besm6_core.py` | keep до S7 | независимый функциональный эталон |
| `tools/dub_suite.py` | keep | матрица `.dub` |
| `tools/besm6tape.py` | keep | разбор лент |
| `tools/csharp_fixture.py` | keep | импорт начального состояния C# |
| `tools/CSharpBridge/` | keep | внешний оракул/экспорт, не целевой исполнитель |
| `dubs/` | keep | локальный приёмочный набор |
| `examples/` | keep | 194 локальные копии примеров |
| `tapes/` | keep | исходные образы |
| `tests/test_register_map.py` | keep | реестр/алиасы |
| `tests/test_netlist.py` | keep | комбинационные примитивы |
| `tests/test_candidate_models.py` | keep | геометрия/АЛУ |
| `tests/test_csharp_fixture.py` | keep | импорт/контроль |
| `tests/test_machine_dubs.py` | keep | локальные `.dub` |

## Legacy: сохранить, затем изолировать

| Путь | Действие | Условие |
|---|---|---|
| `chips/k584.py` | migrate → `legacy/` | после замены `dubna.py`/`machine.py` новым путём |
| `chips/vcore.py` | migrate → `legacy/` | после переноса примитивов и тестов в timing/netlist |
| `harness/harness.py` | migrate → `legacy/` | после переноса уровней 0–15 в новый тестовый набор |
| `harness/transport_compile.py` | migrate → `legacy/` | после сохранения сгенерированного задания/ленты |
| `tests/Besm6.Runtime.Tests/Besm6MathAndTapeTests.cs` | archive | если не используется локальными тестами |

Правило: legacy не импортируется целевым путём. Два источника истины для
регистров, слова или арифметики не допускаются.

## Артефакты и сгенерированное

| Путь | Действие | Причина |
|---|---|---|
| `chips/__pycache__/`, `harness/__pycache__/` | remove-later | кэш Python, не исходник |
| `tests/__pycache__/`, `tools/__pycache__/` | remove-later | кэш Python, не исходник |
| `reports/` | migrate → `artifacts/` | результаты прогонов, не исходники |
| `reports/*.json`, `reports/*.txt` | archive | исторические измерения |
| `besm6_disk.bin` | removed 28.11.2026 | нет ссылок в целевом пути |
| `besm6_drum.bin` | removed 28.11.2026 | нет ссылок в целевом пути |
| `ec_trace.log` | removed 28.11.2026 | фрагмент перенесён в `docs/archive/d4-slices.md` |
| `.pytest_cache/`, `__pycache__/` | removed 28.11.2026 | сгенерированные кэши, добавлены в `.gitignore` |
| `punch.out`, `stdarray.out` | remove-later | временный вывод C#-проверки |
| `examples/**/*.json` | keep | конфигурации/примеры, не артефакты |
| `examples/**/*.pas`, `*.f`, `*.txt` | keep | исходники/ожидаемые данные заданий |

## Не трогать

- `C:\projects\besm6.net\docs\Solopiy_Gibadullin_BESM6_SSI.pdf`;
- `C:\projects\besm6.net\docs\ЭВМ БЭСМ-6 - AI.pptx`;
- `C:\projects\besm6.net\docs\ЭВМ БЭСМ-6 - FINAL.pptx`;
- любые пользовательские файлы вне `sim`.

## Порядок выполнения

1. Зафиксировать baseline тестов и матрицу `.dub`.
2. Создать `legacy/` и `artifacts/`, перенести без изменения содержимого.
3. Заменить импорты целевого пути; тесты должны проходить без legacy.
4. Удалить кэш/временные файлы.
5. Проверить, что все команды из `AGENTS.md` работают из `sim` без
   `besm6.net`.
6. Зафиксировать результат в `docs/dub-loading-status.md` и BOM.

## Фактическая консолидация Markdown (28.11.2026)

| Архив | Поглощено файлов | Что вошло |
|---|---:|---|
| `docs/archive/bv-intake.md` | 8 | B-verified intake, field-матрицы, search/scan/catalog, wave11 workpackages |
| `docs/archive/bv-captures.md` | 7 | capture-отчёты и шаблон wave12 |
| `docs/archive/parallel-waves.md` | 6 | параллельные планы волн 4–8 |
| `docs/archive/d4-slices.md` | 3 | первый `*70`, wave11 D4, wave12 coldboot design |
| `docs/archive/bom-planning.md` | 3 | BOM-оценки, цены, физический delta |
| `docs/archive/datasheet-notes.md` | 2 | даташит-исследования и wanted-список |

Итого: **29 → 6** файлов, чистое сокращение на **23**. Активные документы
(`AGENTS.md`, `effort-forecast.md`, `hardware-implementation-plan.md`,
`logical-machine.md`, `block-machine.md`, `b-verified-evidence-pack.md`,
`b-acceptance.md`, `json-schemas.md`, `alu-options.md`, W0/W1-отчёты,
карточки спецификаций) сохранены.

## Критерий завершения S0

- каждый файл имеет действие;
- нет импортов legacy в целевом пути;
- `reports/` не считается исходником;
- тесты запускаются из `sim`;
- удаление не затронуло исходные образы и пользовательские документы.
