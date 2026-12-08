# Сборочные профили

**Дата: 2026-12-07.** Профиль описывает top, filelist/defines, инструменты,
ограничения, команду проверки и явный список того, что он **не** доказывает.
Манифест заполнен для трёх фиксированных профилей и проверяется статически;
это описание конфигураций, а не отчёт о прогонах.
Профили не заменяют друг друга; `sim-fast` не является media-signoff, а
`r0-138k` — машиной с hosted math.

## Профили

### Машиночитаемые профили

`config/rtl_profiles.json` и `tools/rtl_profiles.py` описывают первые три
зафиксированные конфигурации:

| Имя | Реальная точка сборки | Важная граница |
|---|---|---|
| `core-test` | Icarus directed lockstep pipeline + golden | Не отдельная машина и не полный ISA-регресс |
| `interactive-138k` | `run_138k_full.ps1 -Profile 8m33_vga` | Math-off; UART-ввод; PS/2 на board-обёртке привязан к idle; пины RGB666 требуют проверки |
| `full-138k` | `run_138k_full.ps1 -Profile full` | Math-on measurement-top, SoC/pixel 25 МГц как цели; не готово для платы |

```powershell
python -X utf8 tools/rtl_profiles.py list
python -X utf8 tools/rtl_profiles.py validate
python -X utf8 tools/rtl_profiles.py show interactive-138k
# Реальный запуск directed lockstep; skip даёт exit 3, не PASS:
$env:IVERILOG_BIN = "$env:TEMP\iverilog-portable\app\bin"
python -X utf8 tools/rtl_profiles.py run core-test
# Для FPGA: только по готовности к тяжёлому synthesis/P&R:
# python -X utf8 tools/rtl_profiles.py run interactive-138k
```

`list`, `validate` и `show` **не запускают сборку**; `run` запускает именно
существующий runner выбранного target. Для FPGA это `-Stage All` с
`-RequireTimingGate`; ограничения и качество timing/CDC/hold/I/O остаются
условиями соответствующего инструмента и release-gate.

Манифест является описанием **поддерживаемых фиксированных targets**, а не
генератором произвольных параметров. Он не меняет RTL при редактировании JSON:
валидатор отклоняет неподдерживаемые сочетания и проверяет известные привязки
к рецепту, параметрам по умолчанию и границам top. Это статические проверки, не
формальное доказательство состава или функциональности сборки. Для новой
комбинации нужно сначала реализовать и проверить отдельный target, затем
добавить его в registry и манифест.

`paged_mmu_built` и `paging_enabled_at_reset` разделены намеренно: Tang RTL
инстанцирует paged MMU, но в выбранных обёртках запуск начинается с paging
выключенным и bypass включённым. Клавиатура `uart` означает только входную
линию на границе, а не доказанный ввод в произвольную гостевую программу.
FPU ядра присутствует в обоих профилях платы независимо от hosted math.

### Независимое включение сервисов в RTL

`besm6_xc_wrapper`, `besm6_soc_complete_top`, общий Tang top и обёртки
`besm6_tang138k_full_top`, `besm6_tang138k_full_meas_top`,
`besm6_tang138k_vga_board_top`, `besm6_tang60k_top` принимают параметры
`ENABLE_MATH`, `ENABLE_PRINT`, `ENABLE_MEDIA` (по умолчанию `1`). Это
настройки **времени элаборации**: отключённый сервис не инстанцируется.

```systemverilog
besm6_soc_complete_top #(
  .ENABLE_MATH (1'b0),
  .ENABLE_PRINT(1'b1),
  .ENABLE_MEDIA(1'b1)
) u_soc (/* обычные порты */);
```

Старые define-макросы сохранены и имеют приоритет: эффективное значение —
параметр **И** разрешение устаревшей конфигурации. Например,
`BESM6_NO_HOSTED_MATH` отключает math даже при `ENABLE_MATH=1`; оба
`BESM6_PRINT_ONLY` и `BESM6_MEDIA_ONLY` вместе по-прежнему отключают все три
сервиса. Отключённый сервис должен завершать запрос явным trap/unsupported;
если print отключён, его flush считается завершённым, потому что буфер
отсутствует.

### Блочные выключатели

Помимо сервисов, верхние модули принимают выключатели крупных блоков времени
элаборации. Отключённый блок не инстанцируется, а его выходы переводятся
в idle/error-состояние.

| Параметр | Модуль | значение по умолчанию | Что делает `0` |
|---|---|---|---|
| `ENABLE_MATH` | `besm6_xc_wrapper`, `besm6_soc_complete_top`, Tang top | 1 | math не инстанцируется; запрос → trap/unsupported |
| `ENABLE_PRINT` | то же | 1 | print не инстанцируется; `print_finished_o=1` |
| `ENABLE_MEDIA` | то же | 1 | media не инстанцируется; граница media в состоянии покоя |
| `ENABLE_INPUT` | Tang top, board-обёртки → `besm6_input_frontend` (`ENABLE`) | 1 | клавиши/PS/2/UART-ввод не инстанцируются, входы idle |
| `ENABLE_HDMI` | Tang top, board-обёртки | 1 | TMDS/HDMI wrapper не инстанцируется; VGA остаётся |
| `ENABLE_SD` | Tang top, board-обёртки | 1 | пины SD idle, disk-доступ → error; барабаны идут в on-chip store |
| `VIDEO_ENABLE` | Tang top, обёртки full/meas/8m33 | 1 | text video/UI не инстанцируется; VGA-выходы idle |
| `PIPE_CORE` | `besm6_soc_complete_top` | 0 | остаётся golden core |
| `PAGED_MMU` | `besm6_soc_complete_top` | 0 | остаётся базовая MMU |

Устаревшие define-макросы (`BESM6_NO_HOSTED_MATH`, `BESM6_PRINT_ONLY`,
`BESM6_MEDIA_ONLY`, `BESM6_EXTERNAL_SERVICES`) по-прежнему имеют приоритет
над параметрами сервисов. Блочные выключатели не меняют JSON-манифест: новый
target всё равно должен быть отдельно реализован и проверен.

### Проброс блочных выключателей в board-обёртки

Чтобы эксперименты по площади и времени компиляции не требовали правки RTL,
board-обёртки теперь принимают и передают в общий `besm6_tang138k_top`
следующие параметры. Значения по умолчанию не изменены, поэтому существующие
сборки и рецепты собирают ту же конфигурацию.

| Обёртка | `ENABLE_INPUT` | `ENABLE_HDMI` | `ENABLE_SD` | `VIDEO_COMPACT` | `VIDEO_WIDE128` |
|---|---|---|---|---|---|
| `besm6_tang138k_full_top` | да | да | да | да | да |
| `besm6_tang138k_full_meas_top` / `..._8m33_top` | да | да | да | да | да |
| `besm6_tang138k_full_8m33_top` / `..._16m67_top` / `..._20m_pll_top` | да | да | да | да | да |
| `besm6_tang138k_vga_board_top` | да | да | да | нет (фиксировано 0) | нет (фиксировано 1) |
| `besm6_tang138k_full_8m33_32k_top` | да | да | да | нет (фиксировано 0) | нет (фиксировано 1) |
| `besm6_tang60k_top` | да | да | да | нет (фиксировано 1) | да |
| `besm6_tang60k_min_top` / `..._console_top` | да | да | да | нет | нет |

`vga_board_top` и compact-обёртки 32K/60K намеренно оставляют видео-профиль
литеральным: это фиксированные артефакты платы/эксперимента, и их проверки
ожидают конкретный `VIDEO_COMPACT`/`VIDEO_WIDE128`. У `full_meas_top` и
обёрток 8m33/16m67/20m видео-параметры можно переопределять.

Пример локального эксперимента с копией рецепта (не изменяя
`config/rtl_profiles.json` и не запуская сборку здесь):

```text
# в копии .ys перед proc, для math-off 8m33 top:
chparam -set ENABLE_INPUT 0 -set ENABLE_HDMI 0 -set ENABLE_SD 0 \
        -set VIDEO_COMPACT 1 besm6_tang138k_full_meas_8m33_top
hierarchy -check -top besm6_tang138k_full_meas_8m33_top
```

Манифест остаётся тремя фиксированными профилями: `tools/rtl_profiles.py`
проверяет только существующие рецепты и не передаёт `chparam`; добавлять
варианты «компактный/без HDMI/без входа/без SD» в JSON без нового
рецепта/runner и без ослабления проверок нельзя. `BESM6_PRINT_NO_REAL` — это
define-макрос, а не параметр; модель профиля не поддерживает произвольные
defines, поэтому профиль print-no-real здесь не заводится.

Параметры сами по себе не исключают независимый SD-бэкенд или видео: их
конфигурация задаётся отдельно. Изменение JSON не передаёт эти параметры в
runner: три registry-target остаются фиксированными. Внешний размер/частоту
для нового сочетания нужно измерять отдельной полной сборкой, а не выводить из
названия параметров.

### Другие документированные профили

| Профиль | Top / состав | Клоки | Define-макросы / параметры | Команда | Назначение при успешной проверке | Чего не доказывает |
|---|---|---|---|---|---|---|
| **core** | `besm6_core_pipe`, directed lockstep | testbench | — | `python -X utf8 -m unittest tests.test_besm6_core_pipe_lockstep -v` | Directed lockstep на выбранных программах | Полную ISA/FPU-регрессию, SoC, периферию, плату |
| **soc** | `besm6_soc_complete_top` | testbench | Значения testbench/по умолчанию; не подразумевается `PIPE_CORE=1` | `python -X utf8 -m unittest tests.test_besm6_soc_complete -v` | Directed-сценарии шины, MMU, boot и сервисов | Обвязку платы, fit и полный регресс pipeline |
| **r0-138k** | measurement top, 64K, полное видео, SD/print | SoC 8.333 / pixel 25 МГц — цели | `BESM6_NO_HOSTED_MATH=1` | См. команду `8m33` ниже | Измерительная маршрутизация и `.fs` measurement-топа | Пины платы, hardware, math-on и timing closure без успешного timing gate |
| **r0-138k-16m67** | measurement top, 64K, полное видео, SD/print | SoC 16.667 / pixel 25 МГц — цели | `BESM6_NO_HOSTED_MATH=1`; `SOC_CLK_DIV=3` через slang `-G` | См. команду `16m67` ниже | Следующий шаг тайминга после 8.33 МГц на том же измерительном нетлисте | Timing closure, P&R и плату: статус станет PASS только после завершённого прогона с fmax/WNS |
| **r0-138k-vga** | `besm6_tang138k_vga_board_top`, 40-контактный RGB666 | SoC 8.333 / pixel 25 МГц — цели | `BESM6_NO_HOSTED_MATH=1` | См. команду `8m33_vga` ниже | Артефакт board-top и проверку назначений CST | Монитор/SD/UART на железе; предложенные RGB666-пины требуют проверки |
| **r0-138k-32k** | measurement top, `MEM_PROFILE=0`, полное видео | SoC 8.333 / pixel 25 МГц — цели | `BESM6_NO_HOSTED_MATH=1` | См. команду `8m33_32k` ниже | Эксперимент с 32K и маршрутизацией | Программы, требующие 64K; аппаратную работоспособность |
| **full-138k** | measurement top с реальными сервисами | SoC / pixel 25 МГц — цели обёртки по умолчанию | без `BESM6_NO_HOSTED_MATH` | См. команду `full` ниже | Синтез и измерение конфигурации с math | Релиз: ранее math исчерпывал память (OOM) в techmap; нужен новый успешный прогон |
| **sim-fast** | `besm6_machine_tb`, hybrid Verilator, media → C++ | testbench | `-PipeCore -Opt 2 -CxxOpt "-O2"` | См. команду сборки ниже | Hosted функциональный регресс после отдельного запуска и сравнения | Media RTL, cycle-accurate media, SD-протокол, видео, timing платы |
| **sim-rtl** | `besm6_machine_tb`, full-RTL hierarchical Verilator | testbench | См. `verilator/hier/README.md` | `pwsh -NoProfile -File verilator/hier/build_hier_machine.ps1 -Jobs 1` | Сборка RTL-модели; результаты фикстуры — только после отдельного запуска и сравнения | Автоматический полный exact-регресс, timing платы и аппаратную проверку |

Команды выполняются из корня репозитория. `test_besm6_soc_complete` может
пропустить Icarus-сценарии без установленного симулятора; skip не является
PASS. Для Windows задайте `IVERILOG_BIN` согласно `AGENTS.md`.

### Команды сборки

FPGA-сборки ресурсоёмки; `-Stage All` запускает синтез и P&R и может ждать
общую блокировку тяжёлых job'ов. `-RequireTimingGate` не подменяет проверку
hold, CDC и I/O, которые следует оценивать отдельно. Не запускать тяжёлую
сборку, пока другая владеет ресурсами, без согласования.

```powershell
pwsh -NoProfile -File fpga/tang138k/run_138k_full.ps1 -Profile 8m33 -Stage All -RequireTimingGate
pwsh -NoProfile -File fpga/tang138k/run_138k_full.ps1 -Profile 8m33_vga -Stage All -RequireTimingGate
pwsh -NoProfile -File fpga/tang138k/run_138k_full.ps1 -Profile 8m33_32k -Stage All -RequireTimingGate
pwsh -NoProfile -File fpga/tang138k/run_138k_full.ps1 -Profile 16m67 -Stage All -RequireTimingGate
pwsh -NoProfile -File fpga/tang138k/run_138k_full.ps1 -Profile full -Stage All -RequireTimingGate
```

Профиль `16m67` выбирает рецепт `besm6_tang138k_full_16m67.ys`
(`-G SOC_CLK_DIV=3 -G CLK_HZ=16666666`, `BESM6_NO_HOSTED_MATH=1`) и
`tang138k_16m67.sdc` с периодами 20/40/60 нс. Это измерительный нетлист
(верхний модуль рецепта — `besm6_tang138k_full_meas_top`), а не board-обёртка
`besm6_tang138k_full_16m67_top`: у последней 24-битный RGB/TMDS, для которого
нет проверенного CST Dock. Профиль не доказывает закрытие — это делает только
завершённый P&R с неотрицательным WNS и гейтом по доменам.

Текущий `-Profile full` выбирает исходный **25 МГц math-on measurement top**,
а не 8,33 МГц профиль. Измерений full math-on для заявленной 8,33 МГц
конфигурации эта команда не создаёт. Числа timing и статус каждого профиля —
в `release-checklist.md` и соответствующем отчёте, а не следуют из команды.

Быстрый hosted-вариант D собирается так:

```powershell
$build = "$env:TEMP\opencode\vlmachine\hybrid-D"
pwsh -NoProfile -File verilator/hybrid/build_hybrid_machine.ps1 `
  -BuildRoot $build -PipeCore -Opt 2 -CxxOpt "-O2" -Jobs 4
python -X utf8 tools/dub_regression.py `
  --out-root "$env:TEMP\opencode\dub-hybrid-D-new" `
  --hybrid-exe "$build\build\Vbesm6_machine_tb.exe"
```

Выходной каталог регрессии должен быть новым. Сборка exe не означает, что
задания уже прошли; второй шаг выполняет сравнение с C#-эталоном.

## Манифест (шаблон)

```yaml
profile: r0-138k
git_sha: <sha>
tree: clean | dirty(<diff sha>)
top: besm6_tang138k_full_meas_8m33_top
parameters: { MEM_PROFILE: 1, SOC_CLK_DIV: 6, VIDEO_WIDE128: 1 }
defines: [BESM6_NO_HOSTED_MATH=1]
filelist: fpga/tang138k/besm6_tang138k_full_meas.f
filelist_sha256: <sha>
tools: { yosys: <ver>, nextpnr: <ver>, gowin_pack: <ver>, chipdb: <sha> }
constraints: { sdc: tang138k_8m33.sdc, sdc_sha256: <sha>, cst: <file/sha> }
run: { seed: 1, beta: 0.5, threads: 4, target_mhz: 8.333 }
check: pwsh fpga/tang138k/run_138k_full.ps1 -Profile 8m33 -Stage All -RequireTimingGate
result: { status: PASS|FAIL|NOT CHECKED, wns_ns: <>, fmax_mhz: {} }
artifacts: { fs: <path>, fs_sha256: <sha>, routed_json: <path> }
scope: measurement top, math off, no board
limits: [no hardware, no real jobs, pixel target 25]
```

## Правила

1. Любой отчёт обязан указывать профиль; числа из разных профилей не
   сравниваются без явной оговорки (OOC ≠ полный SoC, pre-route ≠ routed).
2. `r0-138k` и `r0-138k-32k` **не** доказывают выполнение реальных MONSYS-job:
   для `*50` нужен `full-138k` (R1-MATH).
3. `sim-fast` PASS **не** заменяет RTL-тесты media и полный machine-top.
4. Для `full-138k` документировано исчерпание памяти (OOM); не считать
   проблему закрытой без нового успешного синтеза той же конфигурации. Math не
   является отключённой функцией этого профиля.
5. Профиль платы (`r0-138k-vga`) требует проверки CST на железе; без платы
   статус остаётся **NOT CHECKED**.
