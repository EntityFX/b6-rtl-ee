# Участие в проекте

> **Язык документации.** Вся Markdown-документация в этом репозитории пишется
> на русском языке. Код, команды, пути, имена файлов, идентификаторы, URL и
> технические имена собственные не переводятся.

## Область

Проект — функциональный RTL БЭСМ-6 и дифференциальный стенд сверки с
C#-эталоном. Главный критерий корректности — hosted `.dub` exact: STOP,
`K/H/A/Y/R/C`, все 32K слов памяти и декодированный вывод.

Правила доказательств:

- не выдавать оценку за измерение;
- не заявлять fmax/area/bitstream без вывода конкретного инструмента;
- generic cells и AIG — не LUT, не µm² и не fmax;
- hybrid Verilator — pre-screen, не cycle-accurate и не media signoff.

## Требования

- Python 3.10+;
- Icarus Verilog 12;
- .NET 8 — для C#-эталона и `tools/CSharpBridge`;
- опционально: Verilator, Yosys/Slang, `nextpnr-ecp5`, OSS CAD Suite.

## Быстрые проверки

```powershell
$env:IVERILOG_BIN = "$env:TEMP\iverilog-portable\app\bin"

python -X utf8 -m unittest tests.test_besm6_rtl -v
python -X utf8 tools/rtl_sim.py --top besm6_machine `
  --mem sv/tb/fixtures/hello.mem --expect 1
python -X utf8 tools/ci_run.py --mode fast `
  --out-dir "$env:TEMP\opencode\b6-ci"
```

Полная сверка:

```powershell
python -X utf8 tools/dub_regression.py `
  --out-root "$env:TEMP\opencode\b6-regression" `
  --pattern "examples/**/*.dub"
```

## Структура

```text
sv/rtl/        RTL (CPU, SoC, MMU, память, сервисы, периферия, FPGA-топы)
sv/tb/         тестбенчи и фикстуры
tests/         unit/directed/lockstep/formal-обвязка
tools/         Icarus-обвязка, C#-мост, regression-runner
examples/      hosted-программы (.dub)
tapes/         образы + manifest.json
docs/          документация (см. docs/README.md)
synth/         synthesis, formal, ECP5, Sky130
fpga/          board-профили
hardware/      chip specs и справочные заметки
archive/       закрытые пилоты (microcode)
```

## Стиль

- SystemVerilog: 2 пробела, `logic`, явные ширины, без simulation-задач в RTL.
- Python: 4 пробела, `python -X utf8`, пути через `pathlib`.
- Документация: русский, короткие разделы, явные non-claims.
- Схемы: `docs/diagrams/gen_svgs.py` (ELK, ортогональная трассировка),
  SVG + PNG; не редактировать PNG вручную.

## Коммиты

- Один логический change set на коммит.
- Сообщение: `area: imperative summary` (например, `fpga: add Tang 128K seam`).
- Перед коммитом: fast CI + затронутые тесты; для RTL — targeted Icarus.
- Не коммитить `*.bin`, `*.vvp`, `*.vcd`, `__pycache__`, `node_modules`.

## Доказательства

Любое изменение статуса фиксируется в [`docs/rtl-status.md`](docs/rtl-status.md):
уровень (verified / measured / estimate / not claimed), инструмент, цель.
