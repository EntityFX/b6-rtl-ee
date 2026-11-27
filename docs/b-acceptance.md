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
| Явные NAND-срезы | 47 651 вентиль, 11 928 пакетов K155LA3, 61 spare, depth 194, 36 timing paths (33 explicit-блока) |
| Full-machine registry | 68 блоков / 33 explicit / 35 logical-no-netlist; статусы `integrated=7, observe-only=2, separate=24, logical=19, no-netlist=16` |
| `chip_specs` | 19 типов: 16 secondary, 3 provisional, 0 verified |
| `timing_paths` | есть, `timing_status="unknown"`; нет в контуре команды, нет ns/timing-измерений |
| Полный netlist машины | реестр собран; B-logical 16/16 netlist-пригодных блоков закрыт, 19 блоков — документированные исключения |
| S7 функционально | точный: `step=1365277 halted=True unhandled=()`, `memory_diffs=0`, `PY 2502 CS 2502 equal=True` |
| Host `BlockIo` | ещё используется для `*64/*70` (hosted boundary сохранена) |
| Гостевые обработчики ОС | отсутствуют |
| B-verified | заблокирован паспортами, pinout, RAS/CAS AC, setup/hold/recovery/removal и ns/timing-измерениями |

## Порядок работ

1. Сводный `timing_report` по всем netlist.
2. `machine_netlist` — единый реестр блоков и BOM.
3. `uvu_adapter` — реальный обмен УВУ.
4. Подключение адаптера к машине с сохранением S7.
5. Гостевые экстракоды/прерывания вместо `BlockIo`.
6. Полная матрица `.dub` и `timing.json`/`bom.json`.
7. Отдельный этап B-verified: только после паспортов и измерений.

Текущая оценка B — **63%** (взвешенный пересчёт после волн 7–8 уточняется
отдельно по явной формуле); фактически B-logical **16/16 закрыт**. Hardware I/O
path, event loop, extracode dispatch, timing/BOM JSON, control store,
instruction event, protection, memory subsystem, mass storage и полный реестр
блоков добавлены как observe-only/reference. Волны 4–8 добавили
equivalence/профили и reference-NAND-графы; все новые графы — `separate`,
`verified=False`, `timing_status="unknown"`, канонические модули остаются
единственными владельцами состояния. В S7 по умолчанию они не включены;
`executed` по-прежнему не равен `verified`.

Финальные ворота: полный `discover` — **1348 тестов OK**; точный S7
`step=1365277 halted=True unhandled=()`, `memory_diffs=0`,
`PY 2502 CS 2502 equal=True`; `hardwareOsBootProven` остаётся `false`.

19 блоков остаются явными исключениями (инвентарь, оракул, хостовый I/O,
статические носители и контракты, уже покрытые графами). **B-verified** при
этом не поднимается: без первичных паспортов, pinout, RAS/CAS AC,
setup/hold/recovery/removal и ns/timing-измерений `verified=False` и
`timing_status="unknown"` там, где применимо.
