# Verilator: menu/job testbench

Этот каталог содержит быстрый Verilator-путь для **полного** menu/job-тестбенча
`sv/tb/tb_besm6_menu_job_run.sv`: SD-карта -> FAT/меню -> загрузчик -> media
drum 1 -> `besm6_soc_monsys_top` -> `*64`/STOP.

Icarus остаётся эталоном signoff для media/SD/menu. Verilator-путь — ускоритель
функционального цикла; он не заменяет Icarus-доказательства.

## Сборка

```powershell
pwsh -NoProfile -File verilator/menu/build_menu_job.ps1
```

По умолчанию: `--binary --timing`, Verilator `-O1`, 4 задачи сборки, вывод в
`%TEMP%\opencode\vmenu-tb`. Для math-off (R1-FAST):

```powershell
pwsh -NoProfile -File verilator/menu/build_menu_job.ps1 -NoHostedMath `
  -OutDir "$env:TEMP\opencode\vmenu-tb-nomath"
```

Скрипт сам подкладывает `make.exe` (копию `mingw32-make`), `sh.exe` из Git и
forward-slash `VERILATOR_ROOT`; без этого POSIX `sh` съедает `C:\...` в путях.
Сборка также использует `-D_GLIBCXX_USE_CXX11_ABI=0` и `-static`, как hybrid-путь.

## Запуск

```powershell
$exe = "$env:TEMP\opencode\vmenu-tb\Vtb_besm6_menu_job_run.exe"
python -X utf8 tools/prove_menu_job_run.py `
  --job examples/assem.dub `
  --out "$env:TEMP\opencode\assem-vl" `
  --verilator-exe $exe `
  --reference "$env:TEMP\opencode\r0-assem-ref" `
  --maxc 40000000
```

`--verilator-exe` пропускает Icarus-компиляцию; плюсарги, разбор лога и
сравнение с C#-референсом остаются теми же.

## Измерено 2026-12-07

| Прогон | Время |
|---|---:|
| Сборка (O1, 4 jobs) | ~33 s |
| `assem.dub`, полный menu-путь | ~45 s |
| `assem.dub`, Icarus menu-путь | ~7–9 min (math-off trap) / полный math-on не завершался |

## Текущий блокер

На math-on `assem.dub` Verilator-путь доходит до STOP, но гость MONSYS печатает
`NONBINARY CARD` (строка есть в `tapes/monsys.9`) и останавливается на
`retired=76,271`, `K=430`, вместо эталонных `retired=880,206`, `K=1002`.
Первый дифф — на 148-м символе: эталон C# содержит графический баннер, RTL
выводит `NONBINARY CARD`. Это функциональное расхождение menu/карты, а не
артефакт Verilator; его нужно разбирать отдельно (тип job-карты/передача
drum 1).
