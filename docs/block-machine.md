# Block machine: исполнитель с интегрированными блоками

`chips/machine_core.py` соединяет крупные блоки в исполняемое ядро. С версии
интеграции `BlockMachine()` по умолчанию строит аппаратные блоки; старый путь
доступен только явным `BlockMachine(hardware_blocks=False)`.

```text
FetchUnit (K/H) → DecodeBlock (ROM, РК/РР/ПР) → AddressUnit (M/C)
                                                   │
                     SupervisorBlock (R, флаги, стоп) │
                                                   ▼
                       БАК/БРЗ → MemoryBlock (32К×50) → AluBlock/FloatingAlu → A/Y
                                      ▲
                                      │ hosted-экстракоды (*64/*70 и др.)
```

`DecodeBlock`, `SupervisorBlock` и `BakBrzBlock` делят один `RegisterBank`
с `AddressUnit`: второго теневого R/БРЗ не существует. ROM `cu.decode` выдаёт
каждую команду интегрированного шага; `decoder.decode` остаётся ISA-оракулом
для legacy-пути и сравнений. R принадлежит клетке `cu.supervisor`, а записи
проходят через БРЗ до явной публикации.

## Поддерживаемое подмножество

Целочисленные и управляющие операции:

`xta`, `atx`, `a+x`, `a-x`, `x-a`, `amx`, `aax`, `aex`, `aox`,
`a*x`, `a/x`, `e+x`, `e-x`, `e+n`, `e-n`, `avx`, `asx`, `asn`, `xtr`,
`arx`, `apx`, `aux`, `acx`, `anx`, `yta`, `rte`,
`ita`, `ati`, `j+m`, `mtj`, `vtm`, `utm`, `uj`, `uza`, `u1a`,
`vzm`, `v1m`, `vlm`, `stx`, `xts`, `its`, `sti`, `vjm`, `*36`,
`ntr`, `wtc`, `utc`, `stop`, `*64`, `*74` (через callback).

`FloatingAlu` реализует мантиссу/порядок, выравнивание, нормализацию,
округление, умножение/деление, сдвиги и режимные переходы. `a+x/a-x/x-a`
по умолчанию используют floating-семантику (`floating_add=True`); integer
режим оставлен явной опцией для экспериментов.

Всё остальное, включая специальные экстракоды и полную семантику
прерываний/защиты, поднимает `UnsupportedInstruction`. Молчаливого пропуска нет.

## Что именно интегрировано

- `attach_hardware_blocks()` создаёт `DecodeBlock`, `SupervisorBlock` и
  `BakBrzBlock` с общим `bank = self.address.registers`.
- Каждый шаг берёт полуслово из `FetchUnit`, а декодирует его NAND-сеть
  `cu.decode` с таблицей 80 опкодов; результат сверяется с `decoder.py`.
- `machine.mode` — свойство клетки R в `cu.supervisor`; legacy-путь хранит
  обычный `int` в `_mode`.
- `machine.read()/write()` — путь через БРЗ: принятая запись видна операндной
  команде до публикации в MRAM. Полный БРЗ публикует самую старую запись.
- STOP публикует все принятые записи; перед каждым hosted-экстракодом
  `flush_buffered_writes()` вызывается явно. Это host-барьер для границы
  `BlockIo`, а не утверждение о сигнале оригинальной машины.
- `hardware_blocks=False` оставляет прежнюю семантику немедленной записи
  в MRAM и декод через `decoder.decode`.

## Декодер и матрица поддержки

`chips/decoder.py` декодирует все 80 опкодов короткой/длинной таблицы и
классифицирует их: memory/index/control/arithmetic/extracode/privileged.
`Instruction.block_supported` — единственный источник решения, что block
machine может исполнять. Всё остальное отвергается до выполнения.
Интегрированный `DecodeBlock` использует ту же таблицу как данные ROM и
проверен на 2112 векторах.

`tools/block_suite.py` прогоняет подготовленные `.dub` через block machine:

```powershell
python -X utf8 tools/block_suite.py dubs --max-steps 200000
```

Текущий результат: 14 подготовлено, **14 исполнено**, **1 verified**
(только записи с golden-регрессией), 0 unsupported, 0 timeout, 0 errors.
Внешний callback не нужен: block-I/O встроен в `BlockMachine` через
`attach_block_io()`. `io.dub` закрыт записью/чтением drum unit 0 и отдельным
roundtrip-тестом. `executed` не выдаётся за `verified`.

S7: MONSYS/Fortran проходит на интегрированном пути до STOP с полным
совпадением регистров, всех 32768 слов памяти и вывода с внешним C#-эталоном
(`step=1365277`, `memory_diffs=0`, 2502/2502 байт). Подробности:
[`s7-boot-status.md`](s7-boot-status.md).

`BlockIo` — явная hosted-граница `*64/*50/*70`, не аппаратный контроллер и
не замена гостевой ОС. Golden-строки взяты из локального функционального
baseline и сравниваются только в режиме `--hosted-io`. Это диагностическая
матрица, не приёмка: `executed` без `verified` не означает правильный вывод.

## Проверки

- `tests/test_decoder.py` — все 80 опкодов, поля, long/short, категории,
  block-support и отказ на неверном полуслове.
- `tests/test_decode_block.py` — NAND-поля и ROM, 2112 векторов.
- `tests/test_supervisor_block.py` — режимы, перехваты, возвраты, стоп-политика.
- `tests/test_pipeline_block.py` — кольца БАК, РПК/ПВР/СПОП/ИЗОП, БРЗ.
- `tests/test_microcode_block.py` — `UCOMMAND`, 93 NAND, 2304 вектора,
  сигналы source-backed vs. проектная раскладка, граница с БАК.
- `tests/test_uvu_block.py` — поля `*70`, 24-битный арбитраж, карта портов
  `SupervisorIoController`, 534 NAND, 134912 векторов, observe-only наблюдение
  экстракодов и wired-подтверждения.
- `tests/test_frontend.py` — NAND-выбор полуслова и K/H, 303 вентиля,
  16 тестов, halt/ветвление/границы.
- `tests/test_address_unit.py` — NAND-сеть эффективного адреса, 300 вентилей,
  16 тестов, M0/ApplyC/переполнение/сверка с общим банком.
- `tests/test_memory_block.py` — NAND-приписка 32 страниц и защита, 563
  вентиля, 1248 сверок, быстрый `translate`/`is_protected` как эталон.
- `tests/test_alu_block.py` — явная 52-битная NAND-сеть, 468 вентилей,
  14 тестов, сверка ADD/SUB/REVSUB с `FoldedALU52`; folded-путь сохранён.
- `tests/test_register_file.py`, `test_register_netlist.py`,
  `test_register_twin.py`, `test_register_audit.py` — реестр/двойники/аудит
  регистров.
- `tests/test_bom_json.py`, `test_timing_json.py` — генерация BOM/timing JSON.
- `tests/test_interrupt_controller.py`, `test_hardware_io_path.py`,
  `test_extracode_dispatch.py`, `test_panel_block.py`, `test_event_loop.py`,
  `test_dub_coverage.py` — арбитраж, hardware path, диспетчер, панель,
  событийный шаг и статический аудит `.dub`.
- `tests/test_control_store.py`, `test_instruction_event.py`, `test_protection.py`,
  `test_memory_subsystem.py`, `test_mass_storage.py`,
  `test_full_machine_netlist.py` — ROM-таблица, событийный шаг команды,
  защита RZ/RP, арбитр памяти, E70-хранилище и реестр блоков.
- `tests/test_control_store_equivalence.py`, `test_protection_equivalence.py`,
  `test_memory_subsystem_equivalence.py`, `test_instruction_event_equivalence.py`
  — read-only сравнение с каноническими путями; расхождения фиксируются, а не
  исправляются молча.
- `tests/test_hardware_io_profile.py`, `test_interrupt_delivery.py` — явные
  профили E70/*74 и внутреннего вектора 0x140; вне явного вызова не включаются.
- `tests/test_block_integration.py` — дополнительно проверяет observe-only
  профиль `BlockMachine(observe_modules=True)` без изменения S7-пути, включая
  четыре twin-модуля эквивалентности и отсутствие неявных профилей.
- `tests/test_error_control.py` — арифметические ошибки, политики, cause-биты,
  25 тестов.
- `tests/test_memory_refresh.py` — refresh/арбитраж и grant-порты, 29 тестов.
- `tests/test_timing_paths.py` — worst path/slack/ступени, 12 тестов.
- `tests/test_console_io.py` — консоль/принтер/перфолента/serial, 21 тест.
- `tests/test_timer_block.py` — таймер и slow clock, 22 теста.
- `tests/test_disk_format.py` — зоны/header/SIMH-слова, 15 тестов.
- `tests/test_pipeline_control.py` — valid/ready, stall/flush, зависимости,
  17 тестов.
- `tests/test_clock_reset.py` — фазы/reset/enable, 14 тестов.
- `tests/test_uvu_transfer.py` — дисковые/барабанные каналы, сервисные и
  данные-слова, read-only/ошибки, границы и побитовый DMA; модуль ещё не
  подключён к `BlockMachine`.
- `tests/test_block_integration.py` — общий банк, ROM на каждом шаге, владение
  R, отложенные записи, публикация на STOP и перед hosted-границей, observe-only
  микрокод и УВУ, legacy-режим.
- `tests/test_s7_boot.py` — 5 регрессий точного C#-эталона, включая проверку,
  что прогон использовал интегрированные блоки, последний `UCOMMAND` — `*74`
  и УВУ наблюдал те же `*70`/финальный `*74`.

Запуск:

```powershell
python -X utf8 -m unittest discover -s tests -q
python -X utf8 tools/compare_boot.py `
  --fixture reports/csharp-fortran `
  --reference reports/csharp-fortran-reference `
  --max-steps 3000000 --no-loop-detect
```

## Ограничения

- Это не полный BESM-6 ISA и не полная машина.
- Execution остаётся Python-исполнителем с присоединёнными блоками:
  `cu.microcode` только записывает `UCOMMAND` на каждом шаге (observe-only),
  не выдавая стробы; нет тактовых фаз, задержек и событийного ядра в контуре
  команды. Историческая микропрограмма не реконструирована.
- `*64`/`*74` и остальные экстракоды — hosted callback, не аппаратные
  экстракоды и не гостевые обработчики ОС. `io.interrupt` только декодирует
  `*70`, арбитрирует запросы и записывает наблюдения, не двигая носители и не
  меняя гостевую семантику.
- Нет полной защиты/прерываний, refresh и реальных контроллеров УВУ: карта
  портов `SupervisorIoController` разобрана, а `chips/uvu_transfer.py` уже
  переносит сервисные/данные-слова через каналы, но модуль не подключён к
  S7-пути и не содержит timing/гостевых обработчиков.
- `sum10` — регрессия ядра (108 шагов до STOP), а не доказательство
  совпадения с C#; таким доказательством является полный S7-прогон.
- 194 внешних `.dub` ещё не проходят через этот путь; `executed` не равен
  `verified`.

Следующие крупные блоки: реальный обмен, каналы и данные устройств УВУ
(`SupervisorIoController`), событийное ядро в контуре команды и расширение
`.dub`-матрицы. Эквивалентность control store, protection, memory subsystem и
instruction event доказана на проектных векторах, но это не делает их
исполнителями: декодер, арбитраж, карта портов и сами twin-модули остаются
observe-only, а профили I/O и прерываний включаются только явно.
