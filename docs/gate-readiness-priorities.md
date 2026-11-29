# Приоритеты gate-готовности (29.11.2026)

Этот файл фиксирует рабочий порядок задач по gate-контуру. Он не добавляет
новых `verified`-результатов и не меняет готовность: **38.4% → 38.4%**.

## Принцип

Инструкции уже классифицированы (80/80: 47 ordinary, 26 extracode_request,
6 supervisor boundary, 1 gate halt, 0 generic traps). Дальше нельзя повышать
готовность за счёт числа опкодов, количества корпусов или вторичных параметров
КР1554. Нужен доказуемый непрерывный путь fetch → decode → EA → operand →
execute → writeback и проверенная загрузка ОС.

## Приоритеты

| ID | Приоритет | Владелец | Что делать | Критерий acceptance |
|---|---|---|---|---|
| P0 | Сработка текущих правок | основной агент | Свести КР1554-миграцию и очистку docs, прогнать сборку C#, targeted и полный `unittest discover`, повторить на удалённой машине в отдельной папке, закоммитить без push | 0 warnings/0 errors, полный suite без скрытых skip, согласованные hash/числа, чистый diff |
| P1 | **GatePhaseContract** | агент gate-phase | Сделать `GatePhaseContract.ok=true`: `fd_w/fd_op`, `fd_ea/fd_reg`, `fetch_data → fd_w`, `mem_dout → mem_phys`, стробы `RPK/PVR/SPOP/IZOP/RETIRE`, `ready/hold/clear/commit` без seed-подстановок | acceptance-тест требует `contract["ok"] is True`; диагностический режим отделён от pass-режима |
| P2 | Архитектурный comparer | агент retire-diff | Подготовить независимое сравнение A/Y/R/C/ApplyC/M/K/H, памяти и аппаратных событий на retire-границах; обе половины, перенос, банки, самомодификация, IRQ | Сравнение с C#-эталоном, а не только хэшом 20 тактов; `verified` только для реально пройденных границ |
| P3 | Boot-доказательство | агент boot-evidence | Зафиксировать формат пакета доказательства: SHA образа, начальные регистры/память, носители, режим obtaining, проверенный вывод, состояние после задания. Валидатор должен отказывать в `verified` без полного состава | `hardwareOsBootProven=false` до реального gate-level boot; произвольный префикс ленты не принимается |
| P4 | Электрическая квалификация | агент kr1554-qual | Свести вторичные данные КР1554 и список открытых первичных артефактов: ТУ/паспорт, pinout, tpd при 3.3/5 В, fan-out, power, RAS/CAS/refresh/арбитраж | `timingStatus="unknown"`; secondary-задержки не считаются timing closure |
| P5 | Muldiv и площадь | основной агент, после P2/P3 | Рассмотреть последовательный `a*x`/`a/x` только после стабильных архитектурных границ | Netlist/владелец Writeback не меняется; reference остаётся явно помеченным |

## Статус на 30.11.2026

- **P1 закрыт как gate-level phase evidence:** живой fixture-прогон
  `--machine-phase-check` даёт `phaseContract.ok=true`, `samples=12`,
  `errors=[]`, `retired=3`, exit `0`. Gate-контур выбирает комбинационный
  RPK-вердикт для capture; decode/EA остаются gate-owned. Режим
  `--machine-seed-first` остаётся явной диагностикой с `ok=false`.
- **P2/P3/P4 закрыты как инфраструктура:** retire-comparer, boot-валидатор и
  трекер КР1554 работают на синтетических/неполных данных; они не дают
  `verified` boot.
- **P0 остаётся открытым до полного suite/remote/коммита**; SV export является
  производным артефактом из v3 binary+manifest, а не новым доказательством.
- Категорически не закрыты S7/S8: gate OS boot, Dhrystone, pinout/timing и
  hardware assembly отсутствуют.

## Запреты

- Не ставить `verified`, `hardwareOsBootProven` или `timingStatus=verified`
  без независимых gate/OS-boot/паспортных доказательств.
- Не использовать host-математику, `GateDeviceBridge` и программную память как
  часть gate-процессора.
- Не повышать готовность за счёт документации, КР1554-спецификации или
  command-boundary seed-тестов.

## Пересчёт готовности

- Старый процент: **38.4%**
- Новый процент: **38.4%**
- Дата: **30.11.2026**
- Причина: P1 дал gate-level phase evidence, P2/P3/P4 и SV export —
  инфраструктура/производный артефакт. Независимого OS-boot, Dhrystone,
  pinout/timing или hardware-доказательства нет; `verified=false`,
  `hardwareOsBootProven=false`, `timingStatus="unknown"`.
