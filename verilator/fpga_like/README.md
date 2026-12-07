# FPGA-like Verilator: меню, дисплей, АЦПУ

Два дополнительных пути, оба **только симуляция** (ни плата, ни монитор, ни
SD-карта, ни timing sign-off не заявляются):

1. **Board-top EXE** (`Vtb_besm6_fpga_like.exe`) — полный RTL
   `besm6_tang138k_full_top`: CPU/SoC, SD/FAT/меню, video UI, UART-клавиатура и
   live-окно 640×480. Это FPGA-like картинка/меню, но медленно: ~0.003×
   реального времени.
2. **Быстрый CPU-цикл** (`verilator/hybrid/menu_runner.py`) — полный RTL
   CPU/шина/MMU/print/math с C++-моделью media, text-меню по 13 `.dub` и
   code-rendered АЦПУ (PNG). `assem` ~28 с; Dhrystone ~3 мин.

SD/FAT/меню RTL остаётся signoff-путём для R0 (`tools/prove_menu_job_run.py`);
быстрый раннер — для интерактивного выбора и прогонов тестов.

## Готовые EXE (Windows x86-64, static)

- `verilator/fpga_like/dist/Vtb_besm6_fpga_like.exe` — board-top + live-окно.
- `verilator/hybrid/dist/Vbesm6_machine_tb.exe` — hybrid CPU.

EXE собраны с `-static`; системные DLL — только Windows. Для другого x86-64
Windows-хоста EXE должен запускаться как есть (без `-march=native`).

## Карта SD (13 примеров)

```powershell
python -X utf8 verilator/fpga_like/make_card.py `
  --out "$env:TEMP\opencode\card-all"
```

По умолчанию кладутся 13 `.dub`: `assem`, `algol`, `forex`, `fortran`,
`pascal`, `ftn`, `bemsh`, `b/hello`, `b/fibonacci`, 4× Dhrystone. Карта 32 МиБ,
media base LBA 24576; в каталоге появятся `card.hex`, `card.json`, `host/`.
`--jobs a.dub,b.dub` или `--job a.dub` — свой набор.

## Запуск board-top

```powershell
$card = "$env:TEMP\opencode\card-all"
& verilator\fpga_like\dist\Vtb_besm6_fpga_like.exe `
  "+IMAGE=$card\card.hex" "+SECTORS=65536" `
  "+SIMTIME_MS=600000" `
  "+FRAMEOUT=$card\menu.ppm" "+FRAME_MS=250" `
  "+TRANSCRIPT=$card\menu.uart"
```

Клавиши (окно в фокусе):

| Клавиша | Действие |
|---|---|
| `F1`/`F2`/`F3` или `1`/`2`/`3` | выбор job из меню |
| стрелки, `PgUp`/`PgDn`, `Home`/`End` | навигация |
| `Enter` | загрузить/запустить |
| `R` | пересканировать карту |
| `F12` | сохранить скриншот (`+FRAMEOUT` или `screenshot.ppm`) |
| закрыть окно | выход |

`+WAIT_MS` — пауза до меню, `+SELECT=1..3`/`+NOENTER=1`/`+SCRIPTED=1` — сценарий
без клавиатуры, `+FRAME_MS` — момент автоматического снимка.

![Меню 13 job](docs/menu-13jobs.png)

## Сборка

```powershell
# board-top EXE (полный RTL + окно)
pwsh -NoProfile -File verilator/fpga_like/build_fpga_like.ps1 -Interactive

# быстрее, без video RTL (CPU-only, окно пустое)
pwsh -NoProfile -File verilator/fpga_like/build_fpga_like.ps1 -Interactive -Perf -NoVideo

# O3 + быстрый board-top с video
pwsh -NoProfile -File verilator/fpga_like/build_fpga_like.ps1 -Interactive -Perf
```

`-Perf` — Verilator `-O3`, C++ `-O3`, `--x-assign fast`; `-NoVideo` —
`-GVIDEO_ON=0` (video UI выключен). `-Force` — принудительная пересборка;
`-Jobs`/`-Opt` — параметры сборки.

## Производительность (2026-12-07, этот хост)

| Режим | Wall / sim | fps | Комментарий |
|---|---:|---:|---|
| board-top, video on, O1 | 196 с / 0.60 с | 0.18 | 35 кадров; полный 640×480 RTL |
| board-top, video off, O3 | 105 с / 0.69 с | — | CPU/SoC без pixels |
| hybrid, `assem` | 27.7 с / 2.64M циклов | — | PASS против C#, ~95k циклов/с |
| hybrid, Dhrystone | 187 с / 16.1M циклов | — | ~86k циклов/с |

Вывод: **видео RTL — только для скриншота; тесты — hybrid CPU + code-rendered
АЦПУ/меню**. 640×480 pixel RTL в Verilator на этом SoC даёт ~0.003× real-time.

## Быстрый CPU-цикл

```powershell
python -X utf8 verilator/hybrid/menu_runner.py          # меню 13 job
python -X utf8 verilator/hybrid/menu_runner.py --job assem
python -X utf8 verilator/hybrid/menu_runner.py --list
```

Раннер вызывает `tools/dub_regression.py --hybrid-exe`, печатает
status/cycles/retired и рендерит `*64`-поток в
`reports/fast-menu-<job>.png` (АЦПУ, code-rendered). SD-loader RTL при этом не
используется — это отдельный signoff-путь.

## Ограничения

- Board-top меню/загрузчик может упереться в `NONBINARY CARD` в гостевом
  MONSYS (см. `docs/release-checklist.md`); меню и дисплей при этом работают,
  а быстрый прогон job идёт через hybrid.
- Hybrid media — C++-модель, не media signoff.
- Всё это simulation-only.
