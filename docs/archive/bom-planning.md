# Архив BOM-оценок и физических разрывов

Консолидация 28.11.2026. Planning-оценки не являются закупочной спецификацией; исходные числа сохранены.

Объединённые документы (расширение `.md` в списке опущено, чтобы исторические ссылки не переписывались):
- `bom-proposed`
- `bom-cost-assumptions`
- `physical-bom-delta`

---

## Источник: bom-proposed

# Предлагаемый перечень микросхем и количество

Это **планировочный BOM**, не закупочная спецификация. Точная разбивка по
типономиналам появится только после полного синтеза netlist, паспортных
pinout/fan-out и выбора памяти.

## 1. Что уже подтверждено явными netlist-срезами

Сейчас реализовано **28 609 NAND-вентилей** в 23 явных блоках:

`decode`, `supervisor`, `БАК/БРЗ`, `microcode`, `io.interrupt`, `АЛУ`,
`memory.mapping`, `cu.address`, `cu.fetch`, `s4.sequential`, `au.aligner`
(волны 1–3) плюс двенадцать reference-графов волн 5–6: control store decoder,
protection decision, memory arbiter, interrupt delivery, extracode decode,
instruction event, interrupt controller, pipeline control, memory refresh,
clock/reset, error control, timer block.

Если упаковывать только эту логику в 4×2И-НЕ с округлением по блоку:

| Позиция | Количество | Примечание |
|---|---:|---|
| К155ЛА3 или КР1533ЛА3 | **7 164 корпуса** | 28 609 NAND / 4 секции, 47 запасных секций; глобальный минимум 7 153 не используется |
| Триггеры, ОЗУ, ПЗУ, К584 | не входят | учитываются в полной смете ниже |

Число точно совпадает с `reports/bom.json`; графы волн 5–6 остаются
`separate` и не становятся вторым исполнителем.

Это **не полная машина**: здесь нет всех регистров, памяти, ПЗУ, буферов,
разъёмов и питания.

## 2. Полная машина: верхняя оценка

Два варианта `chip_budget.py` — это альтернативные оценки, их нельзя
складывать.

### Без дополнительной ассоциативной памяти

`python -X utf8 chips/chip_budget.py --no-assoc`

| Позиция | Количество |
|---|---:|
| Логика (2И-НЕ и пр.) | **4 593** |
| К155ТМ2 / КР1533ТМ2-эквивалент | **1 127** |
| К584 (АЛУ-срезы) | **13** |
| Перенос (тип не выбран) | **4** |
| К565РУ5 (32К×50) | **50** |
| К573РФ (ПЗУ) | **2** |
| **Итого** | **5 789** |

### С опциональной ассоциативной памятью и буферами

`python -X utf8 chips/chip_budget.py`

| Позиция | Количество |
|---|---:|
| Логика (2И-НЕ и пр.) | **6 655** |
| К155ТМ2 / КР1533ТМ2-эквивалент | **1 656** |
| К584 (АЛУ-срезы) | **13** |
| Перенос (тип не выбран) | **4** |
| К565РУ5 (32К×50) | **50** |
| К573РФ (ПЗУ) | **2** |
| **Итого** | **8 380** |

Для скоростной машины с кэшем ближе второй вариант; для минимального
исторического варианта — первый.

## 3. Предлагаемый быстрый вариант: K1533 + K1531

| Группа | Предлагаемая серия/тип | Количество | Статус |
|---|---|---:|---|
| Основная логика | КР1533ЛА3/ЛА1/ЛА4/ЛН1/ЛИ1/ЛЕ1 | внутри 4 593–6 655 логических корпусов | разбивка после синтеза |
| MUX/дешифраторы/счётчики | КР1533КП/ИД/ИЕ | внутри той же группы | разбивка после синтеза |
| Регистры/защёлки | КР1533ИР22/ИР23/ИР27 | внутри той же группы | разбивка после синтеза |
| D-триггеры | КР1533ТМ8/ТМ9 (4 DFF) | **≈564** без кэша, **≈828** с кэшем | вместо 1 127/1 656 ТМ2 |
| АЛУ-A, 52 бита | КР1533ИП3 (4-битный срез) | **13** | provisional |
| Ускоренный перенос | КР1533ИП4 | **4–5** | provisional |
| Критический путь 20 МГц | КР1531ИП3 + ИП16/ИП4 | **13–26 АЛУ + 2–5 переноса** | stretch, цена/наличие неизвестны |
| ОЗУ | К565РУ5 | **50** | на 32К×50 |
| ПЗУ | К573РФ | **2** | точный тип не выбран |
| К584 | К584ВМ1 | **0** при переходе на ИП3; **13** в старом варианте | альтернатива |

Количество логических корпусов **4 593–6 655** — это общая группа; произвольно
делить её на ЛА3/КП/ИД/ИР нельзя. Для закупки нужен синтез по блокам.

## 4. Что важно

- КР1533ТМ8/ТМ9 (4 триггера) roughly вдвое сокращают число корпусов
  триггеров по сравнению с ТМ2.
- КР1533ИП3/ИП4 дают 52-битное АЛУ из 13 срезов + перенос.
- КР1531 нужен только на критическом пути 20 МГц; остальное — К1533.
- К565РУ5 остаётся 50 корпусов; для 20 МГц обязателен быстрый кэш.
- Цены и порядок стоимости — в [`archive/bom-planning.md`](archive/bom-planning.md).
- Пока нет `verified` ChipSpec, это **не окончательный BOM**.

---

## Источник: bom-cost-assumptions

# Стоимость BOM: диапазоны-допущения

Это **не коммерческое предложение и не окончательный BOM**. Цены на советские
ТТЛ-микросхемы сильно зависят от типономинала, года, продавца, партии и
состояния. Значения ниже — планировочные диапазоны для порядка стоимости.

## Ориентиры по КР1533

По розничным/вторичным данным на конец 2026 года:

| Категория | Диапазон, ₽/шт | Комментарий |
|---|---:|---|
| Ходовые логические КР1533 | 25–200 | ЛА/ЛН/ИЕ/ТР/КП и т.п. |
| Редкие функциональные узлы | 200–400 | зависит от типономинала и года |
| Вторичка, массовые позиции | 20–50 | лоты, состояние и наличие не гарантированы |
| Коллекционные/«золотые» | 500–3000 за лот | не использовать как закупочную цену |

КР1531 (74F) и К1500/ЭСЛ по этим данным **не имеют надёжного массового
диапазона**: их нужно котировать отдельно, позиция за позицией.

## Оценка вариантов АЛУ

| Вариант | Корпусов, оценка | Диапазон только за АЛУ, ₽ | Комментарий |
|---|---:|---:|---|
| K1533 + CLA | 18 | 450–3 600 | по 25–200 ₽/шт |
| K1531 carry-select | 39 | неизвестно | КР1531 реже; цену надо запрашивать |
| K1500/ЭСЛ | не определено | неизвестно | плюс преобразователи уровней и питание |

Это только АЛУ. Конвейерные регистры, MUX, управление, обвязка, разъёмы,
питание и платы сюда не входят; для первой платы реальная сумма будет выше.

## Оценка полной машины

По верхней смете `chip_budget.py --units` — около **5 934 корпусов** плюс
**50 × К565РУ5**. Если грубо считать все корпуса по 50–150 ₽/шт, получается
**≈ 0,3–0,9 млн ₽ только за микросхемы**. С редкими позициями, памятью,
разъёмами, PCB, сборкой, питанием и охлаждением реалистичный порядок —
**0,5–2 млн ₽**, но это очень широкая вилка, а не смета.

## Практические выводы

- Закупать КР1533 лучше партиями: ходовые позиции дешевле, редкие — отдельно.
- КР1531/ЭСЛ сначала проверить на доступность и цену, потом включать в BOM.
- Не закладывать коллекционные лоты и «золотые» корпуса в цену электроники.
- Для каждого типономинала нужны: цена, год, корпус, продавец, минимальная
  партия и дата запроса.
- Пока нет подтверждённых `ChipSpec`, цену полной машины нельзя считать
  окончательной.

Связанные документы:

- [`alu-options.md`](alu-options.md) — структурное сравнение вариантов АЛУ;
- [`archive/bom-planning.md`](archive/bom-planning.md) — предлагаемый перечень микросхем и
  количества по текущим оценкам.

---

## Источник: physical-bom-delta

# Дельта между явным NAND-BOM, planning-оценкой и физическим/закупочным BOM

Статус: **рабочий аналитический документ, не закупочная спецификация**.  
Назначение: зафиксировать разницу между уже посчитанными явными NAND-графами, planning-оценкой полной машины и тем, чего не хватает до физического/закупочного BOM. Новые числа здесь не изобретаются: каждое число берётся из существующего отчёта/скрипта/документа и сопровождается источником.

## Источники чисел

| Источник | Что даёт |
|---|---|
| `reports/bom.json` | Явный NAND-BOM: `totals.packages=12003`, `totals.sections_used=47953`, `totals.spare_sections=59`; 33 явных netlist-блока; правило упаковки 4 секции на К155ЛА3 с per-block `ceil`; регистры: `2027` storage bits, `packaging_status=not_packaged`, `counted_in_totals=false`. |
| `chips/chip_budget.py` | Planning GE-модель полной машины: `GE_PER_LOGIC_CHIP=3`, `FF_PER_CHIP=2`, `ALU_SLICE_BITS=4`, `CARRY_PER_4_SLICES=1`, `RAM_BITS_PER_CHIP=1` (К565РУ5 64К×1), `ROM_CELLS_PER_CHIP=16384`; режимы `--no-assoc` и по умолчанию с ассоциативной памятью. |
| `docs/archive/bom-planning.md` | Зафиксированные planning-итоги `chip_budget.py`: без ассоциативной памяти `5789` корпусов; с ассоциативной памятью/буферами `8380` корпусов; явный срез 28 609 NAND / 7 164 корпуса упоминается как неполная машина. |
| `docs/b-verified-evidence-pack.md` | Блокировка B-verified: отсутствуют первичные паспорта/ТУ/сканы страниц для критичных типов; без них нельзя поднимать поля до verified/primary. |
| `docs/d4-hardware-os-boot-groundwork.md` | D4/host-free граница: холодная загрузка ОС на целевой аппаратной машине не закрыта; hosted `BlockIo`/extracode services остаются host barrier. |

## 1. Три слоя чисел

### 1.1 Явный NAND BOM (арифметика явных графов)

Источник: `reports/bom.json` (`schema=besm6-bom-v1`, `generated_from=machine_netlist+register_netlist+chip_specs`, `design=besm6-k155`).

| Показатель | Значение | Источник |
|---:|---:|---|
| Явные NAND-секции | `47953` | `reports/bom.json: totals.sections_used` |
| Корпуса К155ЛА3 | `12003` | `reports/bom.json: totals.packages`, `items[0].quantity` |
| Запасные секции | `61` | `reports/bom.json: totals.spare_sections`, `items[0].spare_sections` |
| Секций на корпус | `4` | `reports/bom.json: items[0].sections_per_package` |
| Явные netlist-блоки в счёте | `33` | `reports/bom.json: assumptions/subsystems` (33 explicit netlist blocks) |

Правило упаковки: per-block `ceil(NAND/4)`, итого `47953` использованных + `61` запасная секция в `12003` корпусах. Глобальный нижний предел `11913` не заявляется, потому что запасные секции не переносятся между границами блоков (`reports/bom.json: assumptions[0]`).

Граница: это **только явные NAND-графы**. В основной счёт не входят регистры как физические пакеты, память, ROM, буферы, разъёмы, питание, board/wiring/timing. Alternatives в `reports/bom.json` имеют `counted_in_totals=false` и не суммируются с totals.

### 1.2 Planning full-machine estimate (`chip_budget.py`)

Источник: `chips/chip_budget.py`, зафиксированные итоги в `docs/archive/bom-planning.md`.

`chip_budget.py` — GE/planning-модель, не минимизированный netlist/BOM (`chips/chip_budget.py`: GE-примитивы, упаковка `GE_PER_LOGIC_CHIP=3`, `FF_PER_CHIP=2`, оценочные overheads 15%/5%, опциональная ассоциативная память, ОЗУ 32К×50, ПЗУ 512×64).

| Режим | Логика | Триггеры ТМ2-экв. | К584 | Перенос (тип не выбран) | К565РУ5 | К573РФ | Итого | Источник |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `--no-assoc` | `4593` | `1127` | `13` | `4` | `50` | `2` | `5789` | `docs/archive/bom-planning.md`, `chips/chip_budget.py` |
| с ассоц./буферами (default) | `6655` | `1656` | `13` | `4` | `50` | `2` | `8380` | `docs/archive/bom-planning.md`, `chips/chip_budget.py` |

Эти два варианта — **альтернативные оценки**, их нельзя складывать (`docs/archive/bom-planning.md`).

### 1.3 Разница между слоями

| Слой | Что считает | Число | Что не считает |
|---|---|---:|---|
| Explicit NAND BOM | Упакованные секции явных NAND-графов 33 блоков | `12003` корпусов К155ЛА3, `47953` NAND, `61` spare | Физические регистры/память/ROM/буферы/разъёмы/питание/clock tree/fan-out/PCB/timing/procurement |
| Planning full-machine estimate | GE-модель полной машины с упрощённой упаковкой и оценками | `5789` или `8380` корпусов | Реальный синтез, первичные паспорта, pinout/fan-out, физическая раскладка, проверенный timing closure, закупочные part numbers/цены/наличие |
| Physical/procurement BOM | Должен описывать реально собираемое изделие | **нет числа в этом документе** | Нельзя вывести из текущих данных без закрытия gaps ниже |

Ключевые причины расхождения:

1. **Разный объект счёта.** `12003` — корпуса К155ЛА3 только для явных NAND-секций; `5789/8380` — смешанная planning-смета полной машины по нескольким классам корпусов (`docs/archive/bom-planning.md`, `chip_budget.py`).
2. **Разная модель упаковки.** Явный BOM считает реальные секции NAND по блокам (`4` секции/корпус, per-block ceil). Planning-модель использует GE-упаковку `GE_PER_LOGIC_CHIP=3` и отдельную упаковку триггеров `FF_PER_CHIP=2` (`chip_budget.py`).
3. **Разная полнота покрытия.** Planning-модель включает регистры, АЛУ/УУ/адресный тракт, ОЗУ 32К×50, ПЗУ 512×64, опциональную ассоц. память и overhead буферов/синхро; но остаётся оценкой, не синтезом (`chip_budget.py`, `docs/archive/bom-planning.md`).
4. **Явный BOM не превращает регистры в корпуса.** `reports/bom.json` фиксирует `2027` register storage bits как inventory-only, `packaging_status=not_packaged`, `packages=0`, `counted_in_totals=false`.

## 2. Чего не хватает до физического/закупочного BOM

Ниже — обязательные gaps. Их закрытие требует evidence/дизайн-решений; этот документ их не закрывает.

### 2.1 Паспорта/pinout и B-verified evidence

- Первичные паспорта/ТУ/сканы страниц для критичных типов отсутствуют или неполны; поля остаются `missing/secondary-only/blocked` (`docs/b-verified-evidence-pack.md`).
- `reports/bom.json: unknowns[0]` прямо фиксирует: primary passports/TUs for K155LA3, K1533IP3/IP4, K1531IP3, K565RU5, K573RF2 not attached; package/pinout/power remain secondary or absent.
- Без этого нельзя утверждать verified pinout/function table/polarity/timing/supply/package для закупки или timing closure.

### 2.2 Register storage package selection (2027 bits inventory-only)

- `reports/bom.json: registers.storage_bits=2027`, `registers.packaging_status=not_packaged`, `registers.packages=0`, `registers.counted_in_totals=false`.
- `reports/bom.json: unknowns[5]`: no register-file/DFF/latch package selection exists; 2027 register storage bits are inventory, not a package count.
- Для физического BOM нужен выбор физической реализации: DFF/latch/register file, read/write ports, address decoding, load/hold/clear strobes, clock distribution (`reports/bom.json: unmodelled` содержит "a selected physical register file..." и "register storage package allocation...").

### 2.3 ROM type/contents

- `reports/bom.json: alternatives.memory_k573rf2` — capacity-only candidate for 512x64 microcode store; exact type and contents are not selected; `counted_in_totals=false`.
- `reports/bom.json: unknowns[6]`: Microcode ROM type and contents behind UCOMMAND are not selected; K573RF2 row is capacity-only.
- `docs/archive/bom-planning.md` также отмечает ПЗУ `К573РФ` как позицию с невыбранным точным типом.

### 2.4 Carry-select mux

- `reports/bom.json: alternatives.alu_k1531` — structural alternative, `counted_in_totals=false`; notes: "13 mux packages are not included because no mux part is selected".
- `reports/bom.json: unknowns[4]`: K1531IP3 carry-select mux type is not selected; its 13 mux packages are excluded from the alternative.
- Следствие: любой carry-select вариант неполон без выбранного mux part и его verified pinout/timing.

### 2.5 Connectors / power / cooling / PCB

- `reports/bom.json: unknowns[7]`: No physical board partition, connectors, power distribution, cooling or wiring is modelled.
- `reports/bom.json: unmodelled` включает "package/electrical BOM: pinout, fan-out, power, board wiring, connectors and thermal design".
- `reports/bom.json: totals.power_status=not_specified`, `cost_status=not_specified`, `power_w=null`, `cost_rub` null.

### 2.6 Clock tree / fan-out

- Явный BOM не моделирует gate/wire/setup-hold/clock-to-output timing, pinout and electrical BOM (`reports/bom.json: unmodelled`).
- Для физической реализации нужен clock tree, fan-out budget, буферизация, reset distribution, timing constraints по первичным паспортам; текущие secondary/passport gaps не дают закрыть этот пункт (`docs/b-verified-evidence-pack.md`).

### 2.7 D4 host-free hardware

- D4 (холодная загрузка ОС на целевой аппаратной машине) не закрыт; hosted `BlockIo`/DubnaIO/extracode services являются host barrier (`docs/d4-hardware-os-boot-groundwork.md`).
- Для физического/host-free BOM нужен аппаратный транспорт/устройства/контроллеры, заменяющие hosted сервисы на boot path; их состав, package selection, wiring и timing в текущих BOM-артефактах не специфицированы. Этот документ не назначает им числа.

## 3. Итоговый статус

- **Есть:** явная арифметика NAND-графов (`47953/12003/61`, `reports/bom.json`) и planning GE-оценка полной машины (`5789/8380`, `chip_budget.py` + `docs/archive/bom-planning.md`).
- **Нет:** физического/закупочного BOM. До него не хватает как минимум verified passports/pinout, register storage package selection, ROM type/contents, carry-select mux selection, connectors/power/cooling/PCB, clock tree/fan-out и D4 host-free hardware.
- Любое использование этих чисел вне их границы (особенно как закупочный объём или готовность к изготовлению) некорректно.

