# STA / проба площади ASIC для `besm6_core_pipe`

Статус: **только площадь, без тайминга.** Не найден и не получен Windows-нативный бинарник
`sta`/`openroad`. Вместо этого выполнен запрошенный для этой задачи запасной вариант: технологическое
отображение Yosys с файлом Liberty Sky130 и ABC (`abc -liberty`). Это
доказывает число и площадь ячеек ASIC в um^2; это **не** даёт путей,
slack, времён прихода или fmax.

Все команды ниже выполнялись из корня репозитория на хосте Windows, без
WSL/Docker/conda. Ничто в `sv/`, `tests/` или `docs/` не изменялось.

## 1. Аудит бинарника STA для Windows (отрицательный)

| Кандидат | Проверка | Результат |
|---|---|---|
| OSS CAD Suite `oss-cad-suite-windows-x64-20261130.tgz` | `tar -tzf` по 16,994 записям | нет `sta.exe`, нет `openroad.exe` |
| OSS CAD Suite `bin/` | прямой листинг | 100+ инструментов (`yosys`, `nextpnr-*`, `sby`, `verilator`, `slang`); нет `sta`, нет `openroad` |
| Последний релиз OSS CAD Suite (тег `2026-12-02`, GitHub API) | активы релиза | только `oss-cad-suite-linux-x64-20261202.tgz` (721.4 MB); актива для Windows нет |
| Релизы OpenROAD на GitHub | GitHub API, все релизы | 1 релиз (`v0.9.0-beta`, 2020), **0 активов** |
| Релизы OpenSTA на GitHub (`parallaxsw/OpenSTA`) | GitHub API | **0 релизов** |
| conda-forge `openroad` / `opensta` | anaconda.org API | 404 (не упаковано) |
| Поиск пакетов MSYS2 `openroad` | packages.msys2.org | нет совпадений |
| PyPI `openroad` | pypi.org JSON | `0.0.1`, только wheel `manylinux_2_38_x86_64`; непригоден без Linux/WSL |
| Локальный диск | `sta.exe` / `openroad.exe` в `C:\Users`, `C:\tools`, `C:\Projects` | нет |

Установленный набор находится в `%TEMP%\opencode\oss-cad\oss-cad-suite`
(`VERSION` = `20261130`), Yosys `0.71+140 (git sha1 0aea618d4)`.

Следствие: реальный прогон STA (OpenSTA/OpenROAD) невозможен на этом хосте
без окружения Linux или сборки Windows из исходников.

### Почему сборка OpenSTA из исходников не продолжалась

На хосте действительно есть MinGW-w64 GCC 16.2.0, CMake 4.4.4, Ninja 1.13.2 и
`mingw32-make` в `C:\mingw64\bin` (не в `PATH`). Чего **нет**:

- `tclsh`, `tcl.h` или библиотеки импорта Tcl (Python 3.14 поставляет только
  `tcl90.dll`; без заголовков или `.lib`);
- SWIG, bison, flex, perl;
- дерева CUDD.

OpenSTA нужны файлы разработки Tcl (его оболочка основана на Tcl) и CUDD, а его
README документирует сборку только для Ubuntu и macOS. Сборка Tcl 9 + CUDD + OpenSTA
с MinGW в Windows — многостадийный перенос исходников, а не ограниченная установка инструмента,
поэтому она остановлена здесь. Это оставшийся блокер для реального тайминга.

## 2. Запасной вариант: Liberty Sky130 + отображение площади Yosys/ABC

### Входы

- Верхний уровень: `besm6_core_pipe` (`sv/rtl/cpu/besm6_core_pipe.sv`, самодостаточен через
  `include`; без обёртки SoC, без памяти в этом верхнем уровне).
- Liberty: `sky130_fd_sc_hd__tt_025C_1v80.lib`
  - источник: `https://raw.githubusercontent.com/The-OpenROAD-Project/OpenROAD-flow-scripts/master/flow/platforms/sky130hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib`
  - 12,800,135 байт, SHA-256
    `EC0E1067A35C8BF20B11E58D1E8AC53326067E4DAC84A125CC1B917A3518D0D9`
  - 428 групп `cell (...)`; значения площади в um^2.
- Фронтенд Yosys: `read_slang` (тот же фронтенд, что в `synth/stat/`),
  потому что RTL использует конструкции SystemVerilog, которые отвергает фронтенд Verilog.

### Поток

```text
read_slang --single-unit -I sv/rtl --top besm6_core_pipe sv/rtl/cpu/besm6_core_pipe.sv
synth -noabc -noshare -top besm6_core_pipe
dfflibmap -liberty <sky130 lib>
abc -liberty <sky130 lib> -script legacy_map.abc
opt_clean
stat -liberty <sky130 lib>
write_verilog -noattr <mapped netlist>
```

`-noabc` в `synth` намеренный: он оставляет обобщённые вентили для последующего
прохода ABC, понимающего Liberty. `dfflibmap` сначала отображает обобщённые DFF, чтобы ABC
отображал только комбинационные облака. Цель задержки `-D` не задана. Сокращённый скрипт
делает один проход `strash; map` и никакого восстановления площади, поэтому число ниже
консервативно (см. «Время выполнения и сокращённый скрипт ABC»).

### Результаты

Дата прогона: 2026-12-03. Yosys 0.71+140, Sky130 HD `tt_025C_1v80`.

| Метрика | Значение |
|---|---:|
| Всего отображённых ячеек | **88,609** |
| Последовательностные ячейки | **2,960** (`sky130_fd_sc_hd__dfrtp_1` x 2,942, `sky130_fd_sc_hd__dfstp_1` x 18) |
| Комбинационные ячейки | **85,649** |
| **Общая отображённая площадь** | **507,197.6928 um^2** |
| Площадь последовательностной логики | 74,093.5616 um^2 (14.61 %) |
| Площадь комбинационной логики | 433,104.1312 um^2 (85.39 %) |

Каждая ячейка в `stat` — это библиотечная ячейка `sky130_fd_sc_hd__*`; в конечном netlist нет
`$lut`, `$_AND_` или другой неотображённой обобщённой ячейки. Наибольшие
вклады дают `nand2_1` (17,967), `nor2_1` (12,796), `o21ai_0`
(12,049), `clkinv_1` (9,251), `a21oi_1` (9,170), `nand3_1` (5,338) и
`xor2_1` (4,136). Мэппер также использовал 15 ячеек `lpflow_inputiso0p_1` как
буферы; их площадь включена.

Сырой вывод находится в `%TEMP%\opencode\sta\work\liberty_area_*.log`; отображённый
netlist также записан туда (11.5 MB Verilog).

### Время выполнения и сокращённый скрипт ABC

Буквальный скрипт по умолчанию `abc -liberty <lib>` (который включает `&fraig -x`,
`dretime` и восстановление площади `&dch -f`) **не завершился** на комбинационном облаке
из 81,839 ячеек: после примерно 8 минут CPU-времени ABC он не выдал
отображённого вывода и был остановлен. Это ограничение времени выполнения инструмента на этом хосте, а не
сбой проекта.

Поэтому сообщённый прогон использует сокращённый детерминированный скрипт ABC:

```text
read_lib -w <sky130 lib>
strash
map
```

Он вызывается как `abc -liberty <lib> -script legacy_map.abc`. Явный
`read_lib` внутри скрипта нужен, потому что в Yosys 0.71 `read_lib`,
который сам Yosys подставляет в начало, не заполняет legacy-мэппер при использовании `-script`
(без него результат — ячейки `$lut` без площади). Этот сокращённый проход
не делает don't-care или восстановления площади, поэтому **507,197.6928 um^2 — консервативное
отображение класса верхней границы, а не минимизированная площадь**. Прогон ABC,
ориентированный на качество, мог бы быть меньше.

Полный прогон занимает около 2-3 минут на этом хосте (большая часть в
`read_slang` + `synth`), против скрипта по умолчанию, который не завершился за
8 минут одного ABC.

## 3. Что числа означают / не означают

- Они **являются** реальным отображением на стандартные ячейки Sky130 HD: каждая ячейка в
  результате имеет значение `area` Liberty, и `stat -liberty` суммирует эти значения.
- Они **не** являются таймингом. Нет размещения, дерева такта, паразитов,
  модели wire-load, SDC, анализа setup/hold. Не цитируйте fmax.
- Площадь относится к одному проходу отображения ABC, а не к оптимизированному результату PPA. Другой
  скрипт ABC, цель `-D`, подмножество ячеек или утилизация изменили бы
  её.
- Верхний уровень не имеет SRAM/макроса; всё состояние — триггеры. Любая большая память в SoC
  вне области охвата здесь.
- Число мощности не заявляется.

## 4. Воспроизведение

Обёртка работает по принципу fail-closed: она выходит с 127, если отсутствуют Yosys, файл Liberty, исходник
верхнего уровня или строка `Chip area`, или если результат содержит `$lut`.

```powershell
# 1. Liberty (already downloaded to %TEMP%\opencode\sta\lib)
New-Item -ItemType Directory -Force "$env:TEMP\opencode\sta\lib" | Out-Null
Invoke-WebRequest -UseBasicParsing `
  -Uri 'https://raw.githubusercontent.com/The-OpenROAD-Project/OpenROAD-flow-scripts/master/flow/platforms/sky130hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib' `
  -OutFile "$env:TEMP\opencode\sta\lib\sky130_fd_sc_hd__tt_025C_1v80.lib"

# 2. Run from the repository root
pwsh -NoProfile -File synth/sta/run_liberty_area.ps1

# Equivalent raw Yosys script (paths shortened):
#   read_slang --single-unit -I sv/rtl --top besm6_core_pipe sv/rtl/cpu/besm6_core_pipe.sv
#   synth -noabc -noshare -top besm6_core_pipe
#   dfflibmap -liberty <sky130 lib>
#   abc -liberty <sky130 lib> -script legacy_map.abc
#   opt_clean
#   stat -liberty <sky130 lib>
```

`legacy_map.abc` генерируется обёрткой и содержит три строки, показанные
в разделе 2. Обёртка печатает полную таблицу `stat -liberty` и
финальную строку `RESULT: MAPPED AREA = ... um^2`.

## 5. Файлы

- `README.md` — этот отчёт.
- `results.txt` — точная таблица `stat -liberty` из сообщённого прогона
  (88,609 экземпляров по 66 типам библиотечных ячеек).
- `run_liberty_area.ps1` — ограниченная обёртка fail-closed; пишет только в
  `%TEMP%\opencode\sta\`.
- Рабочие продукты (liberty, логи, отображённый Verilog) остаются вне репозитория в
  `%TEMP%\opencode\sta\`; ничего не коммитилось.
