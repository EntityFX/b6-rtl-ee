# План приёмки gate-level загрузки ОС: пакет доказательств

Дата: **29.11.2026**. Приоритет P3 из
[`gate-readiness-priorities.md`](gate-readiness-priorities.md).
Валидатор: [`../tools/gate_boot_evidence.py`](../tools/gate_boot_evidence.py),
тесты: [`../tests/test_gate_boot_evidence.py`](../tests/test_gate_boot_evidence.py).

Это **формат и процедура приёмки**, а не отчёт о успешной загрузке. Реального
пакета доказательств сегодня нет. Любой отсутствующий артефакт оставляет
`verified=false`, `hardwareOsBootProven=false`, `timingStatus="unknown"`.

## 1. Граница валидатора

Валидатор проверяет форму пакета, полноту полей, согласованность enabled-флагов
и запрещённые подстановки. Он **не исполняет** гостевой код, не запускает C# и
Python как вычислитель ЭКС, не проверяет подлинность файла по пути и не повышает
готовность.

- C#-экспорт допустим **только как источник** начальных слов (`sourceImage`,
  `initial.dataAcquisition="csharp-load-time-export"`). Он не может занимать
  поле `execution.runner`, `execution.guestExecutor`,
  `execution.extracodeHandoff.handler` или `task.executedBy`.
- `GateDeviceBridge`, `GateSoftwareMemory`, hosted `BlockIo` и программная
  память могут присутствовать только в `execution.diagnosticLayers` с
  `role="diagnostic-only"` и `usedForProof=false`. Такие слои **не считаются**
  gate-доказательством.
- Произвольный префикс ленты (`boot.tapePrefixOnly=true` или
  `boot.bootRoute="tape-prefix"`) отвергается с кодом `TAPE_PREFIX_ONLY`.
- `verified=true` принимается только при полном наборе полей, всех истинных
  evidence-флагах и отсутствии ошибок. Иначе выставляется консервативное
  значение по умолчанию.
- `hardwareOsBootProven=true` невозможен без принятого `verified=true`.
- `timingStatus="verified"` требует отдельного `timingEvidence` с
  `primaryDatasheetsVerified=true` и `closed=true`; без этого — `TIMING_UNPROVEN`.

## 2. Контракт пакета (схема `besm6-gate-boot-evidence-v1`)

| Путь | Требование |
|---|---|
| `schema` | строго `besm6-gate-boot-evidence-v1` |
| `netlist.format`, `netlist.schema` | `besm6-gate-machine-netlist-v3` |
| `netlist.exported.binary.sha256`, `netlist.exported.manifest.sha256` | SHA-256 экспортированного gate-binary и manifest, 64 hex |
| `sourceImage.sha256`, `sourceImage.provenance`, `sourceImage.role` | хэш образа, происхождение (`csharp-export` / `original-tape-image` / `assembler-source`), роль только `source-only` |
| `initial.registers` | `a,y` (48), `k,c` (15), `r` (6), `h`/`applyC` (bool), `m[0..15]` (15, `m[0]=0`) |
| `initial.memory` | `words=32768`, `format="word48-be6"`, `sha256` |
| `initial.media` | непустой список `{kind, unit, sha256}`; `kind` — `Disk`/`Drum`/`Tape`; уникальная пара kind/unit |
| `initial.dataAcquisition` | `csharp-load-time-export` / `original-tape-read` / `operator-recorded` |
| `execution.runner`, `execution.guestExecutor` | только `gate-cpu` и `guest-os-handler` |
| `execution.hostSubstitution` | только `false`; `true` даёт `HOST_SUBSTITUTION` |
| `execution.coldStart` | `performed=true`, `entryAddress=1032` (начало загрузчика MONSYS) |
| `execution.extracodeHandoff` | `performed=true`, `handler="guest-os-handler"`, непустой список `vectors` |
| `execution.diagnosticLayers` | необязательно; только `role="diagnostic-only"`, `usedForProof=false` |
| `boot.tapePrefixOnly`, `boot.bootRoute` | `false` и `cold-start-fixture` |
| `boot.monsys` | `reproduced=true`, `checkpointCount>0`, `checkpointsMatched==checkpointCount`, `checkpointSha256`, `reference="external-csharp-oracle"` |
| `task.name`, `task.executed`, `task.executedBy`, `task.completed` | `Dhrystone`, `true`, `gate-cpu`, `true` |
| `task.output` | `sha256`, `verified=true`, `reference="external-csharp-oracle"` |
| `task.mediaAfter` | `sha256`, `verified=true`, `matchesExpected=true`, список носителей |
| `task.healthAfter` | `working=true`, непустое описание проверки `check` |
| `verified`, `hardwareOsBootProven`, `timingStatus` | явные поля; значения по умолчанию `false`, `false`, `"unknown"` |

Полный machine-readable контракт (все обязательные пути, домены и коды) печатается
командой `gate_boot_evidence.py --contract`.

### Обязательные truth-флаги

`execution.coldStart.performed`, `execution.extracodeHandoff.performed`,
`boot.monsys.reproduced`, `task.executed`, `task.completed`,
`task.output.verified`, `task.mediaAfter.verified`,
`task.mediaAfter.matchesExpected`, `task.healthAfter.working`.

Если `verified=true`, а какой-то из этих флагов отсутствует или равен `false`,
валидатор выдаёт `CLAIM_WITHOUT_EVIDENCE`, а результат остаётся `verified=false`.

### Коды ошибок

| Код | Значение |
|---|---|
| `SCHEMA_UNSUPPORTED` | неизвестная схема пакета |
| `MISSING_FIELD` | отсутствует обязательное поле |
| `WRONG_TYPE` | неверный JSON-тип поля |
| `BAD_SHA256` | поле не является 64-разрядным hex SHA-256 |
| `BAD_VALUE` | значение вне объявленного домена |
| `CLAIM_WITHOUT_EVIDENCE` | `true`-утверждение без соответствующего доказательства |
| `HOST_SUBSTITUTION` | гостевая работа отдана Python/C#/host-исполнителю |
| `TAPE_PREFIX_ONLY` | префикс ленты выдан за загрузку ОС |
| `DIAGNOSTIC_AS_PROOF` | диагностический device/software-слой использован как доказательство |
| `CHECKPOINT_MISMATCH` | число совпавших чекпоинтов меньше ожидаемого |
| `TIMING_UNPROVEN` | `timingStatus="verified"` без первичных паспортов и закрытия timing |

## 3. Точная последовательность приёмки D4/D5

1. **Заморозка netlist.** Экспортировать gate-машину формата v3, зафиксировать
   `format/schema` и SHA-256 бинарного файла и manifest в `netlist.exported`.
   Без полной netlist (не изолированного среза) пакет не принимается.
2. **Фиксация источника.** Выбрать исходный образ, записать `sourceImage.sha256`
   и `provenance`. C#-экспорт допустим как источник; поле `role` обязательно
   `source-only`. Режим получения данных зафиксирован в `initial.dataAcquisition`.
3. **Снимок начального состояния.** Сохранить `initial.registers`, SHA-256 и
   геометрию `initial.memory`, перечень `initial.media` с хэшами носителей.
   Проверить `m[0]=0` и отсутствие второго владельца `C/M16`.
4. **Холодный старт.** Запустить с `entryAddress=1032` из зафиксированного
   снимка (`boot.bootRoute="cold-start-fixture"`). Запрещено подменять старт
   произвольным префиксом ленты и засевом `StepInputs()`. Записать
   `execution.coldStart.performed=true`.
5. **Передача экстракодов гостю.** Для векторов `0x140`, `0x141`, `0x170`,
   `0x171` (и остальных запросов) подтвердить, что управление получает
   `guest-os-handler`, а не hosted-сервис; `hostSubstitution=false`. Все
   подмены математики/печати/обмена host-сервисом зафиксированы как
   `HOST_SUBSTITUTION`.
6. **Воспроизводимая загрузка MONSYS.** Прогнать gate-контур от холодного старта
   до рабочего состояния ОС; сравнить чекпоинты на gate-edge границах с
   внешним эталоном. Записать `checkpointCount`, `checkpointsMatched`,
   `checkpointSha256`. Текущие 1337/1337 относятся к native ISA-контуру и
   **не подходят** как gate-доказательство.
7. **Задание Dhrystone.** Guest-программа исполняется gate CPU и гостевым
   обработчиком. Зафиксировать `task.executed/executedBy/completed`, хэш вывода
   и его сверку с внешним оракулом (`task.output.verified=true`).
8. **Состояние после задания.** Снять `task.mediaAfter` (хэши носителей),
   подтвердить `matchesExpected=true` и выполнить `task.healthAfter`: повторный
   вход/следующее задание без потери состояния. Это закрывает D5.
9. **Явные утверждения.** Только после шагов 1–8 выставить `verified=true` и,
   если есть отдельные доказательства аппаратной загрузки,
   `hardwareOsBootProven=true`. `timingStatus` остаётся `unknown` до шага 10.
10. **Электрическая квалификация (отдельная задача).** Первичные паспорта →
    pinout/уровни → `tPLH/tPHL`, setup/hold, fan-out → event-driven задержки →
    BOM из полной netlist → макет/PCB. Только после этого можно требовать
    `timingStatus="verified"`; вторичные данные КР1554 и нулевые задержки
    недостаточны.

### Команды проверки (Windows, портативный Python)

```powershell
$PY = 'C:\Users\SolopiyA\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
& $PY -X utf8 tools/gate_boot_evidence.py --contract
& $PY -X utf8 tools/gate_boot_evidence.py --defaults
& $PY -X utf8 tools/gate_boot_evidence.py reports/gate-boot-bundle.json
& $PY -X utf8 tools/gate_boot_evidence.py reports/gate-boot-bundle.json --require-verified
& $PY -X utf8 -m unittest tests.test_gate_boot_evidence -v
```

Код возврата `0` — пакет принят структурой; `2` — отклонён; `3` — при
`--require-verified` доказательство не полное. Результат всегда содержит явные
поля `status`, `verified`, `hardwareOsBootProven`, `timingStatus` и список
`errors` с кодами.

## 4. Что сегодня НЕ принимается как доказательство

- Изолированные gate-срезы и 20-тактные Python↔C# trace-совпадения, включая
  `arch_address`, `memory`, `microsequence`, `alu52`, `guest_io`.
- 19 command-boundary случаев (`atx/aax/aex/aox`, `atx5/aax5/aox7`,
  `utm/ati/ita/uj/uza/u1a/vlm/stop/asn/ntr`) и 80/80 распознанных опкодов:
  это `executed` на диагностической границе.
- CPU-only композит v3: 43 схемы, 2103 DFF, 219 099 NAND, 8336 link,
  54 788 функциональных корпуса КР1554ЛА3, binary SHA-256
  `acfbff8240252f2d4d8bb0f7c391977299e9e394d4fbd5092b0093403a150b29`,
  20-step state `5313595fa9e35a412fba56431b8bd00f83bd6b7a8bb8128139723f0c61222f8e`.
- Функциональный S7: `step=1365277`, `memory_diffs=0`, `PY 2502 CS 2502
  equal=True`. Это Python↔внешний C#, а не gate-машина.
- Native ISA-контур: `13 376 911` полушагов и `1337/1337` точек с
  `guestExecution="executed"`. Это не `GateMachine`, не вентильный boot.
- Hosted `*57`/`*50`, `GateDeviceBridge`, `GateSoftwareMemory` и программные
  32K×48-фикстуры — устройства и диагностика, не второй ISA-исполнитель.
- Запуск MONSYS на `BlockMachine` без gate-ядра и без гостевого обработчика.
- Любая попытка назвать `verified` результат, у которого нет хэша вывода,
  состояния носителей после задания и проверки работоспособности после него.

Открытые blockers перечислены в
[`gate-boot-blockers.md`](gate-boot-blockers.md): непрерывный gate fetch →
decode → EA → operand → execute → writeback, полная память 32К×50 с
RAS/CAS/refresh/арбитражем, защита/прерывания, реальный гостевой обработчик
экстракодов, host-free первый `*70`, общий формат чекпоинтов GateMachine↔C#,
gate-level Dhrystone и первичные паспорта с таймингами.

## 5. Результат текущей задачи

Реализованы три новых файла: валидатор с declarative contract и кодами ошибок,
9 направленных тестов и данный план. Прогон:

```text
python -X utf8 -m unittest tests.test_gate_boot_evidence -v
Ran 9 tests in 0.801s — OK
```

Проверены: отклонение неполного пакета, отклонение host-подстановки, отказ
считать диагностический слой доказательством, отказ от tape-prefix, требование
истинных флагов, проверка хэшей/чекпоинтов/timing и консервативные значения по
умолчанию. Ни один тест не запускал гостевую ОС и не создавал boot-доказательства.

### Пересчёт готовности

- Старый процент: **38.4%**
- Новый процент: **38.4%**
- Дата: **29.11.2026**
- Доказательства: только контракт валидатора и 9 зелёных тестов инструмента.
  Новых verified gate-level, OS-boot или electrical-результатов нет; статусы
  остаются `verified=false`, `hardwareOsBootProven=false`,
  `timingStatus="unknown"`. Веса S5/S7/S8 не повышаются.
