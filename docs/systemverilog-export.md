# SystemVerilog export gate-машины

## Назначение

Этот документ описывает экспорт gate-машины BESM-6 в SystemVerilog как
**производный артефакт** из замороженного v3 gate-netlist. Экспорт нужен для
чтения, внешнего анализа и будущих инструментальных экспериментов; сам по себе
он **не** является доказательством симуляции, синтеза, временной корректности
или аппаратной загрузки ОС.

## Источник истины

- Источник истины: v3 gate-machine netlist, экспортированный
  `tools/export_gate_machine.py` из gate composite.
- Замороженный артефакт — бинарный netlist и manifest; их SHA-256 фиксируют
  состав экспортируемой машины.
- SV exporter потребляет этот артефакт и **не должен** пересчитывать guest
  semantics, декодирование команд, поведение ОС или результаты исполнения.

## Область модели

Текущий экспортируемый CPU-only gate composite (контрольная точка):

| Параметр | Значение |
|---|---:|
| circuits/blocks | 43 |
| DFF | 2103 |
| NAND2 | 219099 |
| links | 8336 |
| ports | 9039 |
| wires | 229726 |
| KR1554LA3-equivalent packages | 54788 |
| front_blocks | 18 |
| early_blocks | 13 |
| binary SHA-256 | `acfbff82...150b29` (полный: `acfbff8240252f2d4d8bb0f7c391977299e9e394d4fbd5092b0093403a150b29`) |
| 20-step state SHA-256 | `531359...2f8e` (полный: `5313595fa9e35a412fba56431b8bd00f83bd6b7a8bb8128139723f0c61222f8e`) |

Это **не** полный компьютер:

- нет guest OS handler;
- нет device controllers;
- нет реальной DRAM с RAS/CAS/refresh/arbitration;
- нет verified output;
- нет доказанной загрузки гостевой ОС или Dhrystone на gate-контуре.

## Семантика фаз

Одна half-step модель соответствует C# `GateMachine.Evaluate()`/`Capture()`:

1. `pre` links
2. early gates
3. `early` links
4. remaining front gates
5. `mid` links
6. back gates
7. `post` links
8. DFF capture

Важно: использование этой модели как RTL/синтезируемого описания **не создаёт**
само по себе wall-clock timing и **не доказывает** синтезируемость или
электрическую корректность.

## Семантика DFF

Экспорт должен сохранять семантику C# `ResolveNext`:

- экспортируются initial levels;
- учитываются `reset`/`clear`, `hold`, `load` и приоритеты C# `ResolveNext`;
- используется 4-state propagation `0/1/X/Z` там, где это задано моделью;
- неизвестные/конфликтные комбинации не должны тихо сводиться к произвольному
  булеву значению.

## Элементная база и timing

- KR1554LA3 используется как функциональный эквивалент 4×2И-НЕ.
- Статус KR1554LA3: `provisional-secondary`; первичный ТУ/паспорт не подтверждён.
- Attached delays отсутствуют; `timingStatus=unknown`.
- В SV нет gate delays; экспорт **не** является electrical/timing verification.

## Воспроизведение

Используйте переносимый путь к Python; команды запускать из корня репозитория.
На локальной машине можно задать:

```powershell
$PY = "C:\Users\SolopiyA\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
```

1. Экспортировать v3 netlist-артефакт:

```powershell
& $PY -X utf8 tools/export_gate_machine.py --kind composite --output-dir sv/generated/composite/netlist
```

2. Экспортировать SystemVerilog из замороженного артефакта:

```powershell
& $PY -X utf8 tools/export_gate_machine_sv.py `
  --netlist-dir sv/generated/composite/netlist `
  --out sv/generated/composite/besm6_gate_machine.sv `
  --summary sv/generated/composite/besm6_gate_machine.summary.json
```

`sv/generated/` по умолчанию в `.gitignore`: это сгенерированный производный
артефакт. По явной просьбе пользователя текущий `sv/generated/composite/`
добавлен в локальный коммит через `git add -f`; это исключение для одного
замороженного среза, а не общее правило.
Exporter проверяет `schema=machine-v3`, magic `BESMGATE`, version 3 и SHA-256
бинарного netlist из manifest. Имена внешних входов/output-портов получаются
из иерархических имён заменой неалфавитных символов на `_`; при коллизии
к входу добавляется суффикс `_in`, к выходу — `_out`. Guest semantics не
пересчитываются.

3. Целевые тесты exporter'а:

```powershell
& $PY -X utf8 -m unittest tests.test_export_gate_machine_sv -v
```

Тесты текстового уровня: проверяют детерминизм, состав портов, порядок gate/link,
DFF-capture и консервативные статусные поля. Локально нет `verilator`,
`iverilog` или `yosys`; симуляция, синтез и тайминг не выполнялись.

## Статус

```text
verified=false
hardwareOsBootProven=false
timingStatus=unknown
readiness 38.4% -> 38.4%
date 30.11.2026
```

Этот статус фиксирует, что SV export — документированный производный артефакт.
Он не повышает готовность и не закрывает S7/S8.