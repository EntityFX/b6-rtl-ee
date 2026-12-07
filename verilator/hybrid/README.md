# Гибридная машина: полный RTL + C++-модель media

Собирает `besm6_machine_tb` с **полным RTL CPU/шины/MMU/print/math** и
сервисом media, заменённым C++-моделью, скопированной в `hybrid/vendor/` из
бывшего отдельного рабочего дерева `b6-rtl-ee-media-cpp`. RTL `besm6_media` на Icarus остаётся
эталоном signoff; этот путь — стенд скорости, а не media signoff.

Это **быстрый функциональный цикл**. Четыре цикла симуляции,
правило media-signoff и политика дешёвой диагностики — в
[`docs/simulation-loops.md`](../../docs/simulation-loops.md).

Статус (исторический, до слияния `e0ec171`; согласованное повторное измерение
добавлено после следующего окна тяжёлых задач):

| Фикстура | Результат | Примечания |
| --- | --- | --- |
| `smoke.mem` | PASS | состояние, 32768 слов, символы точно; циклы 12 против 13 у Icarus |
| `hello.mem` | PASS | состояние, 32768 слов, символы `2d 42 fe` точно; циклы 43 против 44 |
| `examples/assem.dub` | PASS | retired 880206, K=1002/H=0/A=09817bea0000/Y=0/R=06/C=1000; 32768/32768 слов и 1302/1302 выходных байт точно; вариант D — 2,600,947 циклов (вариант A 3,706,434 против 3,737,457 у Icarus) |

Wall clock варианта D (конвейер + O2) для `assem`: **24.4 s против 220.3 s у Icarus** на
этом хосте (~9.0x); все **13/13** hosted-файлов `.dub` точны через
`--hybrid-exe` (**1284.5 s против 11717.2 s, ~9.1x**). Вариант A с golden-ядром —
~99 s. Иерархический путь Verilator с полным RTL — ~333 s для того же прогона.

## Сборка

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hybrid/build_hybrid_machine.ps1
```

По умолчанию: `-Opt 1`, 4 задачи сборки, вывод в
`%TEMP%\opencode\vlmachine\hybrid\build`. Используйте `-Force` для пересборки.

Для цикла правка/компиляция/запуск добавьте `-Fast`:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hybrid/build_hybrid_machine.ps1 -Fast
```

Это использует C++ `-O1`, `--output-split 1000/100`, учитывающий память
`--build-jobs`, без `--trace` и отдельный стабильный корень
`%TEMP%\opencode\vlmachine\hybrid_fast\build`.  Отпечаток учитывает флаги
FAST, поэтому исполняемый файл по умолчанию/signoff и запись кэша не затронуты.
Ожидаемое сокращение времени сборки ~35-50%; см.
[`../FAST_DEV.md`](../FAST_DEV.md).  `-Trace` включается явно и никогда не включается
`-Fast`.

### Клавиатурный вариант (`-Keyboard` / `-Interactive`)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hybrid/build_hybrid_machine.ps1 `
  -Keyboard -BuildRoot "$env:TEMP\opencode\vlmachine\hybrid_kbd"
```

`-Keyboard` — отдельный custom-main путь: добавляет
`verilator/hybrid/sim_hybrid_main.cpp`, `-DBESM6_HYBRID_KEYBOARD`, Win32-окно,
сборку строки по Enter и живой KOI-7 рендер.  `-Interactive` — псевдоним.
Обычный вызов без этих флагов по-прежнему использует `--binary --main` и
batch `+EXPECT`/`+CHAROUT`; его поведение не меняется.

Input-путь: `sim_hybrid_main.cpp` → `besm6_media_dpi_push_line()` →
`MediaModel::terminal_input_` → E71 `flags = 6` в
`hybrid/vendor/media_model.cpp` → KOI-7 + NUL в гостевую память.  Шим
`besm6_media_dpi.sv` ждёт строку в `S_IN_WAIT`, поэтому `eval()` не
блокируется.  `+KEYS=W,A,S,D,Q` и `+HEADLESS=1` позволяют прогнать тот же
путь без окна; `+MAXC=0` означает «без лимита» в интерактивном режиме.

Историческая стоимость на этом хосте (24 GB RAM / 8 потоков, до слияния `e0ec171`):

| Стадия | Значение |
| --- | ---: |
| Wall сборки | ~53-76 s (разброс от прогона к прогону) |
| Пиковый RSS | ~2.0-2.1 GB |
| Сгенерированный C++ | 20.7 MB в 19 файлах (крупнейшая TU 15.71 MB) |
| Исполняемый файл | 4.28 MB (статический runtime MinGW) |

Для сравнения, иерархическая сборка media с полным RTL — ~7.5 min и 14.2 GB
пиковой памяти. Гибрид исключает `besm6_media.sv` и `besm6_media_mem_sim.sv`; компилируются только
компактный DPI-шим и C++-модель.

### Кэш сборки по отпечатку

Сборка адресуется по содержимому. Перед любыми действиями она хеширует:

- список файлов RTL и каждый `.sv`/`.svh`, достижимый через `` `include ``
  (media — это DPI-шим, а не `besm6_media.sv`);
- `sv/tb/besm6_ram.sv` и `sv/tb/besm6_machine_tb.sv`;
- `hybrid/media_dpi.*`, `hybrid/vendor/media_*.{h,cpp}` и замыкание их include;
- определения `-D`, `-PipeCore`, `-Opt`, `-CxxOpt`, жёстко заданные CFLAGS/
  LDFLAGS и сам скрипт сборки;
- версии Verilator, g++ и make.

20-шестнадцатеричный отпечаток печатается, записывается в `build-info.txt` и
`fingerprint.txt` и используется как ключ общего кэша ниже
`<parent-of-BuildRoot>\hybrid-cache\<fingerprint>`. Тот же ключ переиспользует
исполняемый файл (локальный или общий кэш); любой изменённый вход вызывает чистую пересборку
и обновляет кэш. Именно это не даёт нескольким рабочим деревьям молча
запускать exe, собранный из другого RTL. Используйте `-CacheRoot`, чтобы переместить общий
кэш, `-NoCache` чтобы отключить его, или `-PrintFingerprint` чтобы проверить ключ
без сборки.

Сторожевой таймер сборки теперь сэмплирует **только дерево процессов этой сборки** (корень
`verilator`/`make` и его потомков). Он больше не сканирует каждый `g++`,
`cc1plus`, `make` или `verilator_bin` на хосте, поэтому параллельная сборка или
задача P&R не относится на счёт этой сборки и не убивается ею. `generate:` и
`make:` сообщают пик сэмплированного дерева отдельно; `build total` сообщает
wall time сборки.

## Более быстрые варианты

Скрипт сборки предоставляет два независимых рычага:

```powershell
# A: current hybrid (golden core, Verilator -O1, default C++ OPT_*)
...\build_hybrid_machine.ps1 -BuildRoot <A> -Force

# B: pipeline CPU core
...\build_hybrid_machine.ps1 -BuildRoot <B> -PipeCore -Force

# C: Verilator -O2 plus C++ OPT_FAST/OPT_SLOW/OPT_GLOBAL=-O2
...\build_hybrid_machine.ps1 -BuildRoot <C> -Opt 2 -CxxOpt -O2 -Force

# D: pipeline + O2
...\build_hybrid_machine.ps1 -BuildRoot <D> -PipeCore -Opt 2 -CxxOpt -O2 -Force
```

Те же настройки можно задать через окружение:
`BESM6_PIPE_CORE=1`, `BESM6_OPT_LEVEL=2`, `BESM6_CXX_OPT=-O2`.

Когда задан `-CxxOpt`, скрипт генерирует с `--cc --exe --main --timing`
и затем сам запускает сгенерированный makefile, потому что Verilator жёстко назначает
`OPT_FAST`/`OPT_SLOW`/`OPT_GLOBAL`; простой `-CFLAGS -O2` переопределяется
`OPT_FAST=-Os` в строке компиляции.

Измерено на `examples/assem.dub` против существующего эталона полного RTL Icarus
(тот же HEAD `e0ec171`; Icarus ~229 s, во время этого измерения не перезапускался). Хост
тогда также выполнял отдельную полную гибридную задачу 13 (тот прогон теперь завершён: 13/13
точно), поэтому wall time шумные; один прогон на вариант.

| Вариант | Wall time сборки | Пиковый RSS | Exe | `assem` wall | Циклы | Точно |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| A golden, по умолчанию | 55.9 s | 2022 MB | 4.28 MB | 97.72 s | 3,706,434 | да |
| B конвейер | 48.7 s | 2089 MB | 4.28 MB | 52.81 s | 2,600,947 | да |
| C golden + O2 | 52.6 s | 2023 MB | 3.98 MB | 37.34 s | 3,706,434 | да |
| D конвейер + O2 | 53.6 s | 2065 MB | 3.97 MB | **25.67 s** | 2,600,947 | да |

"Точно" означает, что строка состояния (без учёта `cycles`), все 32768 слов RAM и
поток символов 1302 байта совпадают с Icarus; `hello` также совпадает по состоянию, 32768
словам и `2d 42 fe` для каждого варианта. Ускорения: B 1.85x, C 2.62x, D 3.81x
относительно A; D примерно в 8.9x быстрее эталона Icarus ~229 s. Циклы гибрида с конвейером
выше, чем у чистого RTL конвейера (2,566,819), потому что сервис media DPI не является
цикло-точным; архитектурные результаты не затронуты.

Рекомендуемый самый быстрый точный вариант: **D (конвейер + O2)**. Второй прогон
`assem` для D дал 25.4 s, поэтому результат стабилен. Полный набор 13 hosted `.dub`
проходит точно с D через `--hybrid-exe` (13/13; всего 1284.5 s). Гибрид
по-прежнему не является media signoff и не является цикло-точным; запускайте полный набор 13 на Icarus для
signoff.

### Math-off прогон (R0.5)

Для быстрой проверки math-off заданий без полного SD/FAT/меню-пути:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hybrid/build_hybrid_machine.ps1 `
  -BuildRoot "$env:TEMP\opencode\vlmachine\hybrid-D-nomath" `
  -PipeCore -Opt 2 -CxxOpt -O2 -NoHostedMath
```

`-NoHostedMath` добавляет `-DBESM6_NO_HOSTED_MATH`; fingerprint меняется, поэтому сборка math-on не переиспользуется. Запуск идёт на готовом fixture (`memory.hex`, `drum-1.hex`, `disk-24.hex`), то есть **после** загрузчика: это проверка выполнения job, а не SD/FAT/menu signoff.

Измерено 2026-12-07 на этом хосте (variant D, math-off):

| Job | Wall | Cycles | Retired | K | H | Trap |
|---|---:|---:|---:|---:|---:|---:|
| `algol` | 1.8 s | 217,448 | 70,748 | 1526 | 0 | 1 |
| `forex` | 1.6 s | 217,448 | 70,748 | 1526 | 0 | 1 |
| `fortran` | 1.7 s | 217,448 | 70,748 | 1526 | 0 | 1 |

У трёх fixture разные `drum-1.hex`, но trap происходит в прологе MONSYS до чтения job. Полный Icarus menu-путь для `algol`/`forex` даёт тот же `retired=70,748`, `K=1526` за ~7–9 мин. Гибрид ускоряет проверку в ~250–330 раз, но не заменяет signoff-путь и не покрывает SD/FAT/меню.

## GUI-харнесс (graphics + keyboard)

Двойной клик по `verilator/hybrid/dist/run_menu.cmd` (или
`python -X utf8 verilator/hybrid/menu_gui.py`). Окно: список 13 `.dub`,
`Up/Down`, `Enter`/двойной клик, `F1..F3` — быстрый запуск; CPU hybrid идёт в
фоне, правый pane — RTL `*64`/АЦПУ, отрендеренный кодом (без pixel RTL).
`run_menu.cmd` держит консоль при ошибке (`pause`); сам
`Vbesm6_machine_tb.exe` — batch-модель и без `+MEM`-фикстуры завершается
сразу, его нужно запускать через GUI/меню/раннер.

Справа в панели есть селектор **«кодек»**: `GOST` (по умолчанию, `*64`-печать,
как раньше), `KOI-7` (E71/unit 54 — так печатают игры, включая 2048) и `auto`
(эвристика по потоку: `0xFE`/`0xFD` → GOST, иначе CR/LF/ASCII-пробел → KOI-7).
То же самое из командной строки — `--decode`, см. ниже.

Вкладка **«Производительность»** — счётчик скорости: `cycles/s`, `%` от
реального SoC-клока, `slowdown`, `retired/s` и CPI. Профиль выбирается
выпадающим списком в верхней панели (8.33/10/12.5/16.67/25/33.33/66.67 MHz)
или через `--profile`/`--clk-hz`; при смене профиля счётчик пересчитывается.
Пример (`bemsh`): ≈ 60.7k циклов/с ≈ **0.73 %** от 8.333 MHz (замедление
~137×), ≈ **0.36 %** от 16.667 MHz (замедление ~275×).

## Быстрый выбор теста (menu_runner)

```powershell
python -X utf8 verilator/hybrid/menu_runner.py        # text-меню 13 .dub
python -X utf8 verilator/hybrid/menu_runner.py --job assem
python -X utf8 verilator/hybrid/menu_runner.py --list
# KOI-7 вместо GOST для АЦПУ (игры/2048); auto — по эвристике потока
python -X utf8 verilator/hybrid/menu_runner.py --job assem --decode auto
```

Раннер вызывает `tools/dub_regression.py --hybrid-exe` для выбранного `.dub`,
печатает `status/cycles/retired/rtl_s` и рендерит `*64`-поток в
`reports/fast-menu-<job>.png` (АЦПУ, code-rendered). Меню/дисплей — текстовые,
пиксельный video RTL не симулируется. Измерено: `assem` ~28 с (2.64M циклов),
Dhrystone ~187 с (16.1M). SD/FAT/меню RTL остаётся отдельным signoff-путём
(`tools/prove_menu_job_run.py`).

`--decode gost|koi7|auto` (по умолчанию `gost`) выбирает декодер текста:
`gost` — прежний `*64`-поток (`tools/gost_decode.py`), `koi7` — E71/unit 54
(`tools/koi7_decode.py`), `auto` — по маркерам `0xFE`/`0xFD` и CR/LF.

Игры из `examples/games` намеренно **не** входят в `DEFAULT_JOBS`: 2048
читает клавиатуру и не завершается, а раннер ждёт halt. Пункт меню для
board-top SD-карты и KOI-7-декодер готовы (см. `verilator/fpga_like/README.md`);
запуск 2048 в hybrid появится вместе с клавиатурным путём E71 (отдельная
in-flight задача). Сырой поток можно посмотреть уже сейчас:

```powershell
python -X utf8 tools/koi7_decode.py --input <run>/rtl-output.chr
```

## Запуск

```powershell
$exe = "$env:TEMP\opencode\vlmachine\hybrid\build\Vbesm6_machine_tb.exe"
& $exe "+MEM=$PWD/sv/tb/fixtures/hello.mem" "+EXPECT=1"
& $exe "+MEM=$PWD/sv/tb/fixtures/smoke.mem" "+EXPECT=2"
```

Для `assem` используйте обычную фикстуру `dub_regression`/`export_rtl_fixture` и
те же plusarg, что и эталон Icarus:

```powershell
& $exe "+MEM=<fixture>\memory.hex" "+EXPECT=3" "+BOOTK=1032" `
  "+MAXC=40000000" "+PRINT_DEFERRED=1" `
  "+CHAROUT=<out>.chr" "+DUMPMEM=<out>.mem" `
  "+DRUM1=<fixture>\drum-1.hex" "+DISK=<fixture>\disk-24.hex" `
  "+TAPE_ID=B6FBB3E73009" "+DISK_RW=0"
```

Чтобы прогнать весь hosted-набор через предварительно собранный гибридный exe, раннер пропускает
компиляцию Icarus и сохраняет те же plusarg и сравнения:

```powershell
python -X utf8 tools/dub_regression.py `
  --out-root "$env:TEMP\opencode\dub-hybrid-D" `
  --hybrid-exe "$env:TEMP\opencode\vlmachine\hybrid-D\build\Vbesm6_machine_tb.exe" `
  --jobs 2
```

### Параллельные задачи и кэш эталона C#

Раннер собирает `CSharpBridge` один раз до любого рабочего процесса и компилирует
машину Icarus один раз (не используется с `--hybrid-exe`). Затем `--jobs N` запускает до
N независимых задач, каждая со своим каталогом и результатом. Начните с
`--jobs 2` на хосте с 4 ядрами/8 потоками; сравните A/B с `--jobs 4`, прежде чем повышать
для нового набора задач.

Результат эталона C# кэшируется в `--cache-dir` (по умолчанию
`%TEMP%\opencode\besm6-dub-cache`). Ключ охватывает байты `.dub`, образы
лент, идентичность исходника/исполняемого файла эталона, лимит инструкций и
`BESM6_EXECUTION_MODEL`/`BESM6_MONBOOT_ONLY`. Попадание восстанавливает точный
каталог `csharp-fixture`, поэтому экспорт, планирование media и сравнения
не изменяются. Удалите каталог кэша, чтобы принудительно выполнить свежие прогоны эталона; используйте
`--no-cache` для однократного прогона без кэша.

### Диагностика по умолчанию дешёвая

Без VCD/FST, без трассировки по инструкциям и без периодического дампа памяти. Требуемое
свидетельство — одна финальная строка состояния, один финальный образ памяти из 32768 слов и
декодированный вывод. При задаче не-PASS `--trace-on-fail` включает один ограниченный
повтор: `+TRACEFROM` привязан к retired-счётчику сбоя,
`--trace-window` (по умолчанию 20000) ограничивает покрытые инструкции, а
`--trace-max-lines` (по умолчанию 4000) ограничивает лог через шаг. Исходное
свидетельство вывода/памяти не перезаписывается. У тестбенча машины нет
snapshot/restore, поэтому этот ограниченный повтор хвоста — поддерживаемая форма; когда
доступен checkpoint, восстановите его и повторите только сбойный сегмент.

## Проверка

Smoke/hello (запускает Icarus и гибрид, сравнивает состояние, все 32768 слов и
поток символов):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hybrid/check_hybrid.ps1
```

`assem` (эталон Icarus + гибрид + сравнение состояния/памяти/вывода; передавайте
`-NoIcarus`, только когда файлы эталона уже есть в `-WorkRoot`):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hybrid/check_assem_hybrid.ps1 `
  -FixtureDir "$env:TEMP\opencode\assem-hybrid\run1\assem\rtl-fixture"
```

Самопроверка отдельного DPI-шима/модели (байты E71, floor/delay/Forex E57,
неподдерживаемые trap):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hybrid/run_media_dpi_selftest.ps1
```

## Структура

| Путь | Назначение |
| --- | --- |
| `sv/rtl/services/besm6_media_dpi.sv` | Совместимый по портам DPI-шим; загружает запланированные гостевые диапазоны, вызывает модель, записывает обратно изменённые слова, сливает байты E71 |
| `hybrid/media_dpi.h/.cpp` | Адаптер C ABI: жизненный цикл модели, гостевая теневая копия, план загрузки, список изменённых слов, загрузчики hex |
| `hybrid/vendor/media_model.*` | Полная C++-модель media (скопирована без изменений) |
| `hybrid/vendor/media_capi.*` | Вендорский C ABI (переименован из `media_dpi.*`, чтобы избежать совпадения базового имени объектного файла) |
| `hybrid/minimal/*` | Более ранняя минимальная модель, сохранена для справки, не собирается |
| `verilator/hybrid/*.ps1` | Скрипты сборки/проверки/самопроверки |
| `docs/hybrid-media-dpi.md` | Детали API DPI и интеграции |

## Циклы и signoff media

| Цикл | Что запускается | Для чего |
| --- | --- | --- |
| Быстрый функциональный (этот каталог) | полный RTL CPU/шины/MMU/print/math + C++ media DPI | регрессия hosted `.dub`, предварительный отбор CPU/print/math/bus/MMU |
| CPU/FPU | Verilator ядра + lockstep TB, без media | decoder/ALU/FPU/hazard/pipeline/CPI |
| Периферия | маленькие направленные стенды RTL (Icarus) | SD/FAT, media router/store, video/scrollback, клавиатура, RTC, DMA, boot/loader |
| Интеграция | полный RTL / Icarus с реальным `besm6_media`; иерархический Verilator полного RTL | media sign-off, финальное доказательство `.dub`, цикло-точная media |

**Правило media.** Любое изменение семантики media всегда требует теста media на реальном
RTL. Гибридный PASS на `assem`, примерах B или Dhrystone не является
свидетельством того, что изменение E57/E70/E71, барабана, диска, ленты, SD или FAT корректно.
Запускайте направленные стенды media и набор `.dub` полного RTL Icarus, прежде чем
заявлять, что изменение media проверено. Гибридный PASS также не заменяет
интеграцию/P&R верхнего уровня платы, протокол SD или пути video/scrollback/HDMI/
клавиатуры.

## Оговорки

- Не signoff media полного RTL, не синтез/тайминг, не DRAM/ECC.
- DPI-шим не является цикло-точным. Финальное состояние/память/вывод точны для
  фикстур выше; числа циклов отличаются.
- Семантика E57/E70/E71 происходит из отдельной модели; см. её таблицу
  поддерживаемого/неподдерживаемого в `hybrid/vendor/README.md`.
- Нет файлового I/O хоста. Файловые каталоги заполняются из plusarg стенда; байты
  файлов должны уже находиться в назначенном плотном слоте.
- Вендорская модель — копия; перекопируйте её, если отдельная модель изменится.
