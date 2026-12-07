# Путь захвата видео на Verilator

Быстрый дополнительный путь Verilator для захвата видео/UI БЭСМ-6 640x480.
Icarus остаётся независимым контролем.

**Только симуляция.** Образ Verilator — всё ещё образ симуляции.  Ни плата,
ни разъём VGA, ни монитор, ни PLL, ни sign-off тайминга не заявляются.

## Что здесь есть

| файл | назначение |
| --- | --- |
| `video_capture_top.sv` | дополнительная обёртка: реальный `besm6_tang_video_ui`, общая сцена, модель отладочной памяти симуляции |
| `video_scene.sv` | проигрыватель стимулов уровня тактов (print CDC, клавиши UART, снимок MENU, ожидания кадров) |
| `video_scene_rom.svh` | сгенерированный ROM команд, используемый **обоими** симуляторами |
| `gen_scene.py` | пересоздаёт ROM из направленных сцен |
| `sim_video_main.cpp` | C++-стенд Verilator: бинарный буфер RGB, один PPM после полного кадра, метрики wall/RSS |
| `tb_video_capture_icarus.sv` | независимый контроль Icarus с той же обёрткой и сценой |
| `build_video.ps1` | собирает модели Verilator `full` (640x480) и `short` (350x250) |
| `compare_capture.py` | собирает/запускает оба пути, сравнивает PPM побайтно, пишет `report.md`/`compare.json` |

Существующие `sv/tb/tb_besm6_sim_capture.sv`, `tools/capture_sim_screens.py`
и `docs/images/sim/` не изменены.  Путь Verilator — только новые файлы.

## Направленные сцены

ROM сцены проигрывается **одним и тем же** модулем `video_scene` в Verilator и
Icarus, поэтому входная последовательность идентична по построению.

| сцена | id | геометрия | содержимое |
| --- | ---: | --- | --- |
| `acpu_early` | 0 | полный 640x480 | 30 записей ACPU, реальный захват приёма полного кадра sync/DE |
| `menu` | 1 | short 350x250 | страница MENU, смоделированный снимок FAT-OK на 194 записи, UART F4 |
| `debug_mem` | 2 | short 350x250 | DEBUG > MEMORY, UART F3 + M, сканирование дампа/CDC |
| `scroll_new` | 3 | short 350x250 | самое новое окно ACPU после 60 записей |
| `scroll_home` | 4 | short 350x250 | те же 60 записей, затем UART Home в сохранённую историю |
| `term` | 5 | short 350x250 | страница TERM, подаваемая через путь клавиши/терминала UART |
| `debug_regs` | 6 | short 350x250 | страница регистров DEBUG через UART F3 |

Короткая модель сохраняет реальные счётчики пикселей и реальный тайминг sync/DE; меньше
только видимое окно (`800x525` -> `510x295` всего).  Это не
программно отрендеренная замена, и она не пропускает такты DUT.  Сцена приёма
всегда прогоняет полный кадр `640x480` видимых / `800x525` всего.

Как и в эталонном стенде, SoC работает на 10 MHz, пиксельный такт на 100 MHz,
а `VID_CLK_HZ` установлен в 1 MHz чисто как параметр временной базы видеоядра.  Это
настройки скорости симуляции, а не заявления о частоте аппаратуры; счётчики пикселей sync/DE — реальный
тайминг 640x480.

## Сборка

Тяжёлая сборка Verilator/g++ не должна запускаться, пока работает P&R 8.33 MHz
(`nextpnr`/`yosys`).  Сборки используют `-Jobs 4` по умолчанию.

```powershell
cd C:\projects\b6-rtl-ee
powershell -NoProfile -ExecutionPolicy Bypass -File verilator\video\build_video.ps1
# or one variant:
powershell -NoProfile -ExecutionPolicy Bypass -File verilator\video\build_video.ps1 -Variant full
```

Переопределения окружения совпадают с `verilator/build.ps1`: `OSS_CAD_SUITE`,
`MINGW_BIN`, `VERILATOR_JOBS`, `VERILATOR_OPT` (по умолчанию `1`).

Для цикла разработки `-Fast` использует `-O1`, `--output-split 1000/100`,
учитывающий память `make -j`, без трассировки и отдельные стабильные каталоги
`build_full_fast` / `build_short_fast`.  Выходы по умолчанию ниже
не изменены.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File verilator\video\build_video.ps1 -Fast
python -X utf8 verilator\video\compare_capture.py --fast
```

См. [`../FAST_DEV.md`](../FAST_DEV.md).

Выходы (путь по умолчанию):

* `verilator/video/build_full/Vvideo_capture_top.exe`
* `verilator/video/build_short/Vvideo_capture_top.exe`

Пересоздайте ROM сцены после редактирования `gen_scene.py`:

```powershell
python -X utf8 verilator\video\gen_scene.py
```

## Запуск и сравнение

```powershell
cd C:\projects\b6-rtl-ee
python -X utf8 verilator\video\compare_capture.py
# use prebuilt models:
python -X utf8 verilator\video\compare_capture.py --no-build
# one scene:
python -X utf8 verilator\video\compare_capture.py --no-build --only acpu_early
# record the Icarus reference only (no Verilator build/run):
python -X utf8 verilator\video\compare_capture.py --icarus-only
```

Скрипт сравнения:

1. запускает исполняемый файл Verilator для каждой сцены;
2. компилирует и запускает контроль Icarus с теми же параметрами;
3. сравнивает файлы P6 побайтно и сообщает первый различающийся байт
   (x, y, канал) и число различающихся байт;
4. записывает wall time каждого кадра Verilator, общий wall time и пиковый RSS, а
   также wall time и пиковый RSS Icarus;
5. пишет `artifacts/video_verilator/report.md` и `compare.json`.

Ручной запуск Verilator:

```powershell
.\verilator\video\build_full\Vvideo_capture_top.exe `
  --scene acpu_early `
  --out artifacts\video_verilator\acpu_early.verilator.ppm
```

Ручной контроль Icarus:

```powershell
$env:IVERILOG_BIN = "$env:TEMP\iverilog-portable\app\bin"
python -X utf8 verilator\video\compare_capture.py --no-build --only acpu_early
```

## Утверждение об эквивалентности

* Оба пути запускают **один и тот же RTL** (`besm6_tang_video_ui` и его реальные
  подмодули), одну и ту же модель отладочной памяти симуляции и одну и ту же общую
  стимуляцию `video_scene`.
* Оба пути тактируют каждый реальный фронт SoC и пикселя.  Стенд Verilator
  планирует posedge SoC 10 MHz между posedge пикселя 5 и 6 каждой
  группы из 10 пикселей, что соответствует свободно бегущим тактам Icarus.
* Направленные кадры сравниваются **побитно**.  Любое различие сообщается
  с точным байтом, пикселем и каналом.
* Verilator — симулятор с двумя состояниями.  Он не может представлять `X`/`Z`, поэтому путь
  Verilator не может обнаружить X в потоке пикселей.  Контроль Icarus
  считает X и падает при любом X; отчёт сравнения включает число X
  Icarus.
* Ручное тактирование Verilator цикло-эквивалентно для этого проекта в том виде, как его
  задействуют направленные сцены.  Это не заявление, что каждая возможная конструкция RTL
  или каждая возможная фаза CDC эквивалентна; контроль Icarus остаётся
  независимой проверкой.
* Ни один такт DUT не пропускается, и ни одно изображение не рендерится программно.  Единственное
  ускорение — сам симулятор (и меньшее видимое окно для
  направленных тестов MENU/scroll).

## Политика ресурсов

* Одна тяжёлая сборка за раз; не запускайте `build_video.ps1`, пока
  работает `nextpnr`/`yosys`.
* Также учитывайте `%TEMP%\opencode\heavy-job.lock`: если есть живой держатель,
  очередь P&R всё ещё активна, даже когда `nextpnr` временно не виден.
* В workflow этого репозитория дождитесь устойчивого тихого окна (>= 10
  минут без `nextpnr`/`yosys` и без живого держателя блокировки), объявите
  сборку и затем запустите её.  Во время P&R разрешены только лёгкие тесты Icarus.
* `-Jobs 4` по умолчанию.
* Без дампа VCD/FST; кадры хранятся в бинарном буфере, и записываются только завершённые
  кадры.
* Полный прогон приёма — один кадр; короткие сцены используют меньше ожиданий кадров и
  уменьшенное видимое окно.

## Измеренные результаты

### Эталон контроля Icarus (записан без Verilator)

Это финальные числа `--icarus-only` для семи направленных сцен,
измеренные на этом хосте, пока был активен P&R 8.33 MHz (поэтому wall time
чувствительны к нагрузке).  Сцена полного приёма — `acpu_early` 640x480:

* `DE=307200` (ровно 640x480), `blank_nz=0`, `X=0`
* hsync период `800` / `96` низкого, vsync период `420000` / `1600` низкого
* wall `75.27 s` для всего процесса; захват кадра `11.29 s`
* пиковый RSS `15.9 MiB`
* кадр буферизуется и записывается один раз, а не потоково по пикселям
* более ранний прогон при меньшей нагрузке измерил `68.9 s` wall для того же
  контроля полного кадра; оба прогона имеют идентичные счётчики DE/sync/X/blank

| сцена | геометрия | Icarus wall | wall time кадра | пиковый RSS | DE | X | sync |
| --- | --- | ---: | ---: | ---: | ---: | ---: | :---: |
| `acpu_early` | 640x480 | 75.27 s | 11.29 s | 15.9 MiB | 307200 | 0 | 800/96 420000/1600 |
| `menu` | 350x250 | 34.64 s | 4.24 s | 12.6 MiB | 87500 | 0 | 510/96 150450/1020 |
| `debug_mem` | 350x250 | 43.47 s | 4.35 s | 12.6 MiB | 87500 | 0 | 510/96 150450/1020 |
| `scroll_new` | 350x250 | 28.03 s | 4.35 s | 12.6 MiB | 87500 | 0 | 510/96 150450/1020 |
| `scroll_home` | 350x250 | 40.91 s | 4.40 s | 12.7 MiB | 87500 | 0 | 510/96 150450/1020 |
| `term` | 350x250 | 27.10 s | 4.27 s | 12.6 MiB | 87500 | 0 | 510/96 150450/1020 |
| `debug_regs` | 350x250 | 27.85 s | 4.27 s | 12.6 MiB | 87500 | 0 | 510/96 150450/1020 |

Кадры `scroll_new` и `scroll_home` различаются на 11549 байт, поэтому Home
действительно сдвинул окно сохранённой истории.

Существующая базовая линия галереи Icarus (из `docs/images/sim/manifest.txt`)
приводится только для масштаба: широкий прогон 435.1 s / 8 кадров / пиковый RSS 10.6 MiB,
узкий прогон 129.6 s / 2 кадра / пиковый RSS 10.4 MiB, пиковый RSS компиляции 18.1 MiB.
Новый контроль буферизует кадр и записывает его один раз; старый путь галереи
потоково делал один `$fwrite` на пиксель.

### Verilator против Icarus

Заполняется `compare_capture.py` после запуска сборки Verilator; см.
`artifacts/video_verilator/report.md`.

| сцена | геометрия | Verilator wall | кадр Verilator | пиковый RSS Verilator | Icarus wall | кадр Icarus | пиковый RSS Icarus | побитно точно |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| _заполняется прогоном сравнения_ | | | | | | | | |

## Известные ограничения

* Только симуляция; без заявлений об аппаратуре.
* У широкого MENU `128x48` всё ещё есть известная ошибка, задокументированная в
  `tools/capture_sim_screens.py` (список файлов повторяется под футером).  Короткое
  окно MENU показывает строки 0..24, т.е. до футера, и обрезает
  строки ниже него.  Сравнение проверяет побитную точность, а не исправление ошибки.
* Модель Verilator по умолчанию собирается с `-O1`; время сборки и RAM масштабируются
  с `VERILATOR_OPT`.
* Пиковый RSS — пиковый рабочий набор процесса в Windows (`GetProcessMemoryInfo`);
  пиковый RSS Icarus сэмплируется через `psutil`.
