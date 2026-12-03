# Микрокод для управляющих экстракодов

## Зачем гибрид

Управляющие экстракоды БЭСМ-6 (печать, обмен с внешними устройствами,
сервисные вызовы) — это длинные последовательности проверок, ожиданий и
ветвлений. Гибридная схема оставляет **datapath жёстким** (регистры, АЛУ,
память, счётчики), а **управление** переносит в микропрограмму:

- одна 64-битная микрокоманда вместо десятков состояний FSM;
- поведение видно и правится в `.micro`-файле, а не в `case`-дереве RTL;
- hardwired datapath сохраняет быстрый путь для АЛУ/памяти;
- микрокод можно переиспользовать в E57/E64/E70 и родственных сервисах.

Это архитектурная заготовка. Она **не подключена** к SoC и не заменяет
существующие `besm6_print`/`besm6_media`/`besm6_math`.

## Границы Phase 0

В scope (управляющая часть):

- E57, E64, E70;
- кандидаты на общий микрокод: E63, E65, E72, E75, E76.

Вне scope:

- FPU, АЛУ, медиа-память и каталог;
- E67, E71 — остаются hardwired;
- E75 указан и в списке кандидатов, и в списке hardwired. В Phase 0
  считаем E75 hardwired; возможное расщепление `control` уточняется в
  Phase 1.

## Что сделано в Phase 0

- `archive/microcode/isa.md` — формат 64-битной микрокоманды, opcode/condition,
  семантика 12-битного micro-PC, стека вызовов и WAIT.
- `archive/microcode/rtl/besm6_microsequencer.sv` — синтезируемый секвенсор:
  12-битный PC, стек глубиной 4, `start`/`done`/`fault`, внешний ROM-порт,
  ограниченное ожидание.
- `archive/microcode/tb/besm6_microsequencer_tb.sv` — self-checking Icarus TB.
- `archive/microcode/asm/microcode_asm.py` — автономный ассемблер без зависимостей.
- `archive/microcode/examples/e64_print.micro` — иллюстративный control E64.
- `tests/test_microcode_asm.py`, `tests/test_microcode_sequencer.py`.

Non-goals Phase 0:

- нет интеграции в `besm6_soc_complete_top`, `besm6_core`, filelists,
  `synth/**` или CI;
- нет замены старого E64-пути и нет параметра выбора;
- нет утверждений об area/fmax;
- нет полной функциональной модели E64/E57/E70.

## Запуск

Собрать пример:

```powershell
python -X utf8 archive/microcode/asm/microcode_asm.py `
  archive/microcode/examples/e64_print.micro `
  -o $env:TEMP\e64_print.hex --symbols $env:TEMP\e64_print.json
```

Тесты (только новые модули, без полного `unittest discover`):

```powershell
python -X utf8 -m unittest tests.test_microcode_asm -v
python -X utf8 -m unittest tests.test_microcode_sequencer -v
```

Для Icarus используется `IVERILOG_BIN` или тот же поиск, что и в
`tools/rtl_sim.py`/остальных RTL-тестах. Если Icarus нет, RTL-тест
пропускается (`skipTest`), а ассемблерный тест всё равно работает.

## Ограничения

- **Нет area/fmax.** Для честных чисел нужны Liberty, OpenSTA и mapped
  netlist; сейчас их нет. Любые оценки площади — только порядок величины.
- **ROM может съесть выигрыш.** 64-битная микрокоманда на каждое слово:
  даже маленький E64-пример — это 64 бита × число слов. Для длинных
  контроллеров ROM и decode могут оказаться дороже сэкономленной логики.
- **ROM-интерфейс Phase 0 комбинационный.** `rom_data_i` должен быть валиден
  в том же такте, что и `rom_addr_o`; одна микрокоманда — один такт. Если в
  Phase 1 использовать синхронный ROM/BRAM с латентностью 1, потребуется
  дополнительное состояние fetch (+1 такт на микрокоманду) либо отдельный
  адаптер.
- **Флаги зарезервированы.** Поле `flags[9:0]` кодируется, но в Phase 0
  ассемблер всегда пишет 0; datapath-флаги ещё не подключены.
- **E64-пример иллюстративный.** Он не претендует на точную семантику
  `HostedPrintService`; это только демонстрация управляющей программы.

## Phase 1 (следующий шаг)

Пилот E64 за параметром, старый hardwired путь сохраняется:

1. Обернуть `besm6_print` адаптером `microcode`/legacy switch.
2. Дать микрокомандам доступ к datapath E64 (pending line, position,
   dirty/overprint, char output) через явный интерфейс.
3. Собрать реальный E64 `.micro` из текущей FSM и сравнить с эталоном на
   существующих векторах `tb_besm6_print`.
4. Только после этого оценивать площадь/частоту на mapped netlist.
