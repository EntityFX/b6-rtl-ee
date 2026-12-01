# БЭСМ-6: RTL

## Цель

Рукописный SystemVerilog RTL БЭСМ-6: загрузка MONSYS, выполнение Dhrystone и
проверка поведения по C#-эталону `C:\projects\besm6.net`. C# — только эталон и
источник образов; в соседний репозиторий не вносить изменения без отдельной
задачи.

## Что входит в проект

- `sv/rtl/` — RTL: CPU, память, экстракоды, сервисы, верхний уровень;
- `sv/tb/` — тестбенчи, RAM, фикстуры;
- `tests/` — RTL-тесты;
- `chip_specs/`, `chips/specs/`, `chips/MICROCIRCUITS-AND-PRIMITIVES.md` —
  спецификации микросхем;
- `tools/rtl_sim.py`, `tools/export_rtl_fixture.py`,
  `tools/rtl_retire_compare.py`, `tools/monsys_retire_compare.py`,
  `tools/CSharpBridge/`, `tools/besm6tape.py`;
- `tapes/` и `examples/` — ленты и небольшие задания на разных языках,
  включая Dhrystone.

Python-модели, gate-композиты, harness и старые планы удалены. Не возвращать
их без явной задачи.

Официальная цель интеграции — только `besm6_soc_complete_top`. Остальные
SoC-топы, в том числе `besm6_soc_monsys_top`, — validation/legacy slices.
Карта и ограничения — `docs/official-top.md`, `docs/memory-map.md`,
`docs/model-vs-hardware.md`; текущий прогноз работ — `docs/effort-forecast.md`;
план приёмки до 100% RTL — `docs/rtl-100-plan.md`.

## Архитектурные требования

- CPU конвейерный; блок — логический владелец состояния.
- `C/M16` — один регистр, `M0` — константа ноль.
- Межблочные интерфейсы явно задают данные, load/hold/clear, готовность,
  ожидание и фиксацию результата.
- После завершения level-запроса к шине мастер снимает `req` минимум на один
  такт перед следующей транзакцией; не допускаются двойные completion.
- C# `ModifiedInstructionAddress` применяется ко всем адресным полям, включая
  `vlm/vzm/v1m/vjm/vtm`.
- Левый экстракод потребляет всё слово: `K+1, H=0`.
- Адрес 0 — нулевой операнд: чтение 0, запись игнорируется.
- Экстракоды завершаются в логическом режиме с сохранением флагов R.
- Неподдержанные команды/режимы дают явный trap/unsupported, а не ложный успех.
- Не заявлять `verified` без сравнения с эталоном и без прохождения тестов.
- Guest `*77` MMIO и внешний DMA ABI реализованы, но остаются provisional;
  произвольный неподдержанный адрес или режим не должен давать ложный успех.

## Проверка

```powershell
$env:IVERILOG_BIN = "$env:TEMP\iverilog-portable\app\bin"
python -X utf8 -m unittest tests.test_besm6_rtl -v
python -X utf8 -m unittest tests.test_besm6_xc_wrapper -v
python -X utf8 -m unittest discover -s tests
python -X utf8 tools/rtl_sim.py --top besm6_machine `
  --mem sv/tb/fixtures/hello.mem --expect 1
python -X utf8 tools/rtl_sim.py --top besm6_machine `
  --mem sv/tb/fixtures/smoke.mem --expect 2
```

Дифференциальная проверка: `tools/rtl_retire_compare.py` и
`BESM6_TYPED_TRACE` (см. `README.md`). Сравнивать K/H/A/Y/R/C/ApplyC/M0..M15,
retired-границы и память 32K×48.

Для ограниченного cold-start MONSYS с пустым барабаном и полным сравнением до
STOP (нужен C#-эталон и собранный bridge; каталог вывода должен быть новым):

```powershell
python -X utf8 tools/monsys_retire_compare.py `
  --output "$env:TEMP\opencode\monsys-compare-new" `
  --count 100000 --max-cycles 1500000 --allow-stop
```

Локально с сохранёнными `reports/`: 225 тестов OK, 2 skipped. Чистая копия
после последних изменений не перепроверялась; пропущенные проверки не считать
пройденными.

## Ограничения

- Yosys/Slang прошёл CPU-only и complete-top word-level `check -assert`;
  это не mapped synthesis. Verilator показывает 204 предупреждения разрядности;
  backlog — `docs/rtl-quality-backlog.md`.
- Нет mapped netlist, OpenSTA/библиотеки, STA/timing closure и FPGA signoff.
- Pinout, BOM и PCB вне текущей задачи; без отдельной просьбы их не трогать.
- `besm6_media` — упрощённая dense-модель, не исторический контроллер.
  E57 ASSIGN использует внешний каталог из трёх томов и точный `tape_id`;
  отсутствие тома/запрет записи дают trap. Три слота — текущая граница.
- Внешняя media-память включает отдельную writable physIo-копию bootstrap-
  диска; внешняя среда должна инициализировать её до работы, RTL сам её не
  копирует.
- Пустой MONSYS достиг STOP с 76174 совпадающими retire-границами, памятью и
  202 символами вывода; полный OS boot/запуск задания через SoC не доказан.
- `NUMBER=10` на hosted-стенде на текущем RTL дошёл до STOP без
  `+DEBUGCONT`: 7 018 051 retired, конечные регистры/M, 0/32768 отличий памяти
  и 40 636/40 636 символов вывода совпали с C#; это не hardware boot.
- BEMSH на hosted-стенде с реальным `tapes/bemsh.739` дошёл до STOP:
  1 043 000 retired, K/H/A/Y/R/C и M0..M15 совпали, 0 отличий в 32768 словах
  памяти, 2138/2138 символов вывода совпали с C#. Это hosted fixture, не
  native MONSYS OS boot. E57 `EA=0` (floor) и E71 register-relative output
  теперь реализованы. Native RTL dispatch/ABI done; full native MONSYS OS boot
  вне текущего scope и blocked в C# reference media/bootstrap path — см.
  `docs/native-monsys-blocker.md`. Acceptance native-направления — dispatch/ABI
  tests; functional acceptance — hosted MONSYS/примеры (boot/печать/счёт).
- B-примеры больше не падают на E57 ASSIGN, но bounded `+MAXC=15000000`
  даёт TIMEOUT без trap; C# доходит до STOP на 5.7M/7.9M инструкций. Нужен
  больший лимит и полная сверка. `*71` выдаёт KOI7/ASCII, а не GOST `*64`.
- MONSYS cold boot с реальным `examples/assem.dub` job (drum 1 + MONSYS disk)
  прошёл полностью: 880 206 retire-границ, память и 1302 символа вывода
  совпали. Это hosted job path, не native OS boot.
- Нет реальной DRAM с RAS/CAS/refresh/арбитражем.
- `verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.

## Git

Коммитить RTL, тесты, спецификации и минимальные tools. Не добавлять
`reports/`, `bin/`, `obj/`, `*.pyc`, `__pycache__`, большие медиа. Push —
только по явной просьбе.
