# B: критерии 100% и граница B-logical / B-verified

Контур B — микросхемный симулятор на двойниках. «100% B» нельзя считать
одним числом без разделения двух целей.

## B-logical

Все блоки имеют явную логическую модель/netlist, событийное ядро работает в
контуре команды, машина исполняет гостевой код без host-подстановки
экстракодов. Задержки, pinout и электрические параметры могут быть
`assumption`, но не выдаются за паспорт.

Критерии:

1. Для каждого блока ЦПУ/памяти/УВУ есть явный netlist или явно помеченная
   логическая модель.
2. `cu.decode`, `cu.supervisor`, БАК/БРЗ, АЛУ, адрес, выборка, память и
   прерывания используют один источник состояния.
3. `timing_paths`/`timing.py` строят worst path/slack для каждого блока;
   `timing.json` генерируется из netlist, а не из ручных чисел.
4. `BlockMachine` не вызывает host `BlockIo` для `*64/*70`; экстракоды и УВУ
   идут через аппаратный путь.
5. S7 остаётся точным: `step=1365277`, `memory_diffs=0`, вывод 2502/2502.
6. Полный набор тестов и block-матрица не имеют `unsupported/errors`.

Ожидаемая оценка: достижимо за **блок сессий**, но не за одну.

## B-verified

Дополнительно к B-logical:

- первичные паспорта с pinout, таблицей функций, `tpd`/`tPHL`/`tPLH`,
  setup/hold, fan-out и питанием;
- `ChipSpec` со статусом `verified`;
- `bom.json` и `timing.json` из подтверждённых данных;
- измерения реальной платы/FPGA-прототипа;
- проверка температур/питания/нагрузок.

Без этих данных B-verified **не закрывается**. C#-эталон и вторичные
справочники не заменяют паспорт.

## Текущее состояние

| Критерий | Статус |
|---|---|
| CPU-only gate composite (v3, 29.11.2026) | 43 схемы, 2103 DFF, 219 099 NAND, 8336 link, 54 788 функциональных корпуса КР1554ЛА3, `front_blocks=18`, `early_blocks=13`; binary `acfbff82…150b29`; `verified=false` |
| Реестровый netlist (другой scope, не composite) | 47 651 NAND, 11 928 функциональных корпусов КР1554ЛА3, 61 spare, depth 194, 36 timing paths (33 explicit-блока); более ранняя оценка 47 953 / 12 003 относится к отдельному регистровому netlist и не является итогом машины |
| Full-machine registry | 68 блоков / 33 explicit / 35 logical-no-netlist; статусы `integrated=7, observe-only=2, separate=24, logical=19, no-netlist=16` |
| `chip_specs` | 19 типов схемы v2: 16 secondary, 3 provisional; плюс отдельная карточка КР1554ЛА3 `provisional-secondary`; passport `verified` — 0 |
| `timing_paths` | есть, `timing_status="unknown"`; нет в контуре команды, нет ns/timing-измерений |
| Полный netlist машины | реестр собран; B-logical 16/16 netlist-пригодных блоков закрыт, 19 блоков — документированные исключения |
| S7 функционально | точный: `step=1365277 halted=True unhandled=()`, `memory_diffs=0`, `PY 2502 CS 2502 equal=True` |
| Host `BlockIo` | ещё используется для `*64/*70` (hosted boundary сохранена) |
| Гостевые обработчики ОС | отсутствуют |
| B-verified | заблокирован паспортами, pinout, RAS/CAS AC, setup/hold/recovery/removal и ns/timing-измерениями; КР1554ЛА3 — `provisional-secondary`, не `user_accepted` и не passport verified |
| Опкоды gate composite | 80/80 распознано: 47 ordinary, 26 extracode_request, 6 supervisor boundary, 1 gate halt (`stop`), 0 generic traps; привилегированные — trap только в математическом режиме; guest boot не доказан |

Элементная база логики переведена на КР1554: КМОП 2–6 В, нормирование
3.3 В ±0.3 В и 5 В ±10 %, −45..+85 °C, DIP 14/16/20, V+ на старшем выводе
и GND на выводе с номером половины корпуса. КР1554ЛА3 (4×2И-НЕ) учитывается
только функционально, статус **`provisional-secondary`**: первичного ТУ/паспорта
нет, `timingStatus="unknown"`. Вторичные источники —
[Bitran](https://bitran.ru/documentation/mikroskhemy/kr1554la3/),
[eandc](https://eandc.ru/catalog/kr1554la3/); conditional-значения из
hosted PDF и конфликт 6.5/8 нс против 8.5 нс перечислены в
[`b-verified-evidence-pack.md`](b-verified-evidence-pack.md). Ни один корпус
не помечен `verified`, `hardwareOsBootProven=false`.

## Порядок работ

1. Сводный `timing_report` по всем netlist.
2. `machine_netlist` — единый реестр блоков и BOM.
3. `uvu_adapter` — реальный обмен УВУ.
4. Подключение адаптера к машине с сохранением S7.
5. Гостевые экстракоды/прерывания вместо `BlockIo`.
6. Полная матрица `.dub` и `timing.json`/`bom.json`.
7. Отдельный этап B-verified: только после паспортов и измерений.

Текущая оценка B — **63%** (взвешенный пересчёт после волн 7–8 уточняется
отдельно по явной формуле); фактически B-logical **16/16 закрыт**. Общая
готовность проекта по `effort-forecast.md` на 29.11.2026 — **38.4% → 38.4%**;
новых verified OS boot/timing/hardware результатов нет. Hardware I/O
path, event loop, extracode dispatch, timing/BOM JSON, control store,
instruction event, protection, memory subsystem, mass storage и полный реестр
блоков добавлены как observe-only/reference. Волны 4–8 добавили
equivalence/профили и reference-NAND-графы; все новые графы — `separate`,
`verified=False`, `timing_status="unknown"`, канонические модули остаются
единственными владельцами состояния. В S7 по умолчанию они не включены;
`executed` по-прежнему не равен `verified`.

Исторические финальные ворота волн 7–8: полный `discover` — **1348 тестов OK**; точный S7
`step=1365277 halted=True unhandled=()`, `memory_diffs=0`,
`PY 2502 CS 2502 equal=True`; `hardwareOsBootProven` остаётся `false`.

19 блоков остаются явными исключениями (инвентарь, оракул, хостовый I/O,
статические носители и контракты, уже покрытые графами). **B-verified** при
этом не поднимается: без первичных паспортов, pinout, RAS/CAS AC,
setup/hold/recovery/removal и ns/timing-измерений `verified=False` и
`timing_status="unknown"` там, где применимо.
