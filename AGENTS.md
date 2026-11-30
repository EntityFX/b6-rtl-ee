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
  `tools/rtl_retire_compare.py`, `tools/CSharpBridge/`, `tools/besm6tape.py`;
- `tapes/` и `examples/` — ленты и небольшие задания на разных языках,
  включая Dhrystone.

Python-модели, gate-композиты, harness и старые планы удалены. Не возвращать
их без явной задачи.

## Архитектурные требования

- CPU конвейерный; блок — логический владелец состояния.
- `C/M16` — один регистр, `M0` — константа ноль.
- Межблочные интерфейсы явно задают данные, load/hold/clear, готовность,
  ожидание и фиксацию результата.
- C# `ModifiedInstructionAddress` применяется ко всем адресным полям, включая
  `vlm/vzm/v1m/vjm/vtm`.
- Левый экстракод потребляет всё слово: `K+1, H=0`.
- Адрес 0 — нулевой операнд: чтение 0, запись игнорируется.
- Экстракоды завершаются в логическом режиме с сохранением флагов R.
- Неподдержанные команды/режимы дают явный trap/unsupported, а не ложный успех.
- Не заявлять `verified` без сравнения с эталоном и без прохождения тестов.

## Проверка

```powershell
$env:IVERILOG_BIN = "$env:TEMP\iverilog-portable\app\bin"
python -X utf8 -m unittest tests.test_besm6_rtl -v
python -X utf8 -m unittest tests.test_besm6_xc_wrapper -v
python -X utf8 tools/rtl_sim.py --top besm6_machine `
  --mem sv/tb/fixtures/hello.mem --expect 1
python -X utf8 tools/rtl_sim.py --top besm6_machine `
  --mem sv/tb/fixtures/smoke.mem --expect 2
```

Дифференциальная проверка: `tools/rtl_retire_compare.py` и
`BESM6_TYPED_TRACE` (см. `README.md`). Сравнивать K/H/A/Y/R/C/ApplyC/M0..M15,
retired-границы и память 32K×48.

## Ограничения

- Нет синтеза, таймингов, pinout, BOM и электрической квалификации.
- `besm6_media` — упрощённая dense-модель, не исторический контроллер.
- Нет реальной DRAM с RAS/CAS/refresh/арбитражем.
- `hardwareOsBootProven=false`, `timingStatus=unknown`.

## Git

Коммитить RTL, тесты, спецификации и минимальные tools. Не добавлять
`reports/`, `bin/`, `obj/`, `*.pyc`, `__pycache__`, большие медиа. Push —
только по явной просьбе.
