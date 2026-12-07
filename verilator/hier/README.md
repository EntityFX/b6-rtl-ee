# Иерархический стенд Verilator для полной машины

Собирает `besm6_machine_tb` с `besm6_media` как Verilator `hier_block`.
Media остаётся RTL; это не гибридный путь/путь чёрного ящика.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hier/build_hier_machine.ps1
```

Опции: `-BuildRoot`, `-Jobs` (верхний уровень, по умолчанию **1**), `-Opt` (по умолчанию 0),
`-Force` и `-SkipGenerate` / `-SkipMedia` / `-SkipTop` для переиспользования стадий.
Вывод по умолчанию — `%TEMP%\opencode\vlmachine\hier\build`.

`-Fast` — включаемый по желанию профиль разработчика с тем же `-O0`: более тонкое разделение вывода
(`500/100`), учитывающее память значение `-Jobs` по умолчанию, без трассировки и отдельный стабильный
корень `%TEMP%\opencode\vlmachine\hier_fast\build`.  Рецепт по умолчанию с одной задачей
`1000/200` не изменён.  `-Trace` задаётся явно и никогда не подразумевается
`-Fast`.  См. [`../FAST_DEV.md`](../FAST_DEV.md).  Это всё ещё не обычный
цикл разработки; обычный — гибридная модель.

**Память.** Сгенерированный верхний уровень огромен; `--output-split 1000` /
`--output-split-cfuncs 200` включены по умолчанию. С `-Jobs 1` пик —
~4–5 GB; с `-Jobs 4` измерено около **14 GB**, и на машине с 24 GB начнётся thrashing swap.
Скрипт предупреждает, когда свободная RAM < 2 + 3.5·Jobs GB.

**Это не цикл разработки.** Используйте гибридную модель (`verilator/hybrid`,
~2 GB, ~9× быстрее Icarus) для обычной регрессии; запускайте эту сборку полного RTL
только для проверок точной эквивалентности, когда ничего другого тяжёлого не работает. На
хосте Windows с 24 GB предпочитайте `-Jobs 1` или запускайте под WSL2 с ограничением памяти
~20 GB. Добавьте каталог сборки в исключения Windows Defender.

Запуск фикстуры:

```powershell
$exe = "$env:TEMP\opencode\vlmachine\hier\build\Vbesm6_machine_tb.exe"
& $exe "+MEM=$PWD/sv/tb/fixtures/hello.mem" "+EXPECT=1"
& $exe "+MEM=$PWD/sv/tb/fixtures/smoke.mem" "+EXPECT=2"
```

`makewrap.c` — инфраструктура сборки для иерархических makefile Verilator в
Windows. Результаты, стоимость и оговорки — в
`docs/verilator.md`.
