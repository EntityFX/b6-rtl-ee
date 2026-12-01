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
`docs/model-vs-hardware.md`; текущий прогноз работ — `docs/effort-forecast.md`.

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

Локально с сохранёнными `reports/`: 155 тестов OK, 2 skipped; в чистой копии
без них: 152 теста OK, 3 skipped. Не считать пропущенные проверки пройденными.

## Ограничения

- Yosys/Slang прошёл CPU-only и complete-top word-level `check -assert`;
  это не mapped synthesis. Verilator показывает 184 предупреждения разрядности.
- Нет mapped netlist, OpenSTA/библиотеки, STA/timing closure и FPGA signoff.
- Pinout, BOM и PCB вне текущей задачи; без отдельной просьбы их не трогать.
- `besm6_media` — упрощённая dense-модель, не исторический контроллер.
- Внешняя media-память включает отдельную writable physIo-копию MONSYS;
  внешняя среда должна инициализировать её до работы, RTL сам её не копирует.
- Пустой MONSYS достиг STOP с 76174 совпадающими retire-границами, памятью и
  202 символами вывода; полный OS boot/запуск задания через SoC не доказан.
- `NUMBER=10` на hosted-стенде дошёл до STOP без `+DEBUGCONT`, конечные
  регистры, 32768 слов памяти и весь вывод совпали с C#; это не hardware boot.
- BEMSH требует динамического подключения `tapes/bemsh.739`; однодисковая
  модель не должна маскировать отсутствие образа успешным ответом.
- Нет реальной DRAM с RAS/CAS/refresh/арбитражем.
- `verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.

## Git

Коммитить RTL, тесты, спецификации и минимальные tools. Не добавлять
`reports/`, `bin/`, `obj/`, `*.pyc`, `__pycache__`, большие медиа. Push —
только по явной просьбе.
