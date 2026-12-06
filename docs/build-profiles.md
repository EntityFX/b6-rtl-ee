# Сборочные профили

**Дата: 2026-12-07.** Профиль описывает top, filelist/defines, инструменты,
ограничения, команду проверки и явный список того, что он **не** доказывает.
Ниже — описания и шаблон manifest, а не заполненные результаты прогонов.
Профили не заменяют друг друга; `sim-fast` не является media-signoff, а
`r0-138k` — машиной с hosted math.

## Профили

| Профиль | Top / состав | Клоки | Defines / параметры | Команда | Назначение при успешной проверке | Чего не доказывает |
|---|---|---|---|---|---|---|
| **core** | `besm6_core_pipe`, directed lockstep | testbench | — | `python -X utf8 -m unittest tests.test_besm6_core_pipe_lockstep -v` | Directed lockstep на выбранных программах | Полную ISA/FPU-регрессию, SoC, периферию, плату |
| **soc** | `besm6_soc_complete_top` | testbench | Значения testbench/default; не подразумевается `PIPE_CORE=1` | `python -X utf8 -m unittest tests.test_besm6_soc_complete -v` | Directed-сценарии шины, MMU, boot и сервисов | Board-обвязку, fit и полный регресс pipeline |
| **r0-138k** | measurement top, 64K, full video, SD/print | SoC 8.333 / pixel 25 МГц — цели | `BESM6_NO_HOSTED_MATH=1` | См. команду `8m33` ниже | Измерительный route и `.fs` measurement-топа | Board-пины, hardware, math-on и timing closure без успешного timing gate |
| **r0-138k-vga** | `besm6_tang138k_vga_board_top`, 40-pin RGB666 | SoC 8.333 / pixel 25 МГц — цели | `BESM6_NO_HOSTED_MATH=1` | См. команду `8m33_vga` ниже | Board-top артефакт и проверку назначений CST | Монитор/SD/UART на железе; предложенные RGB666-пины требуют проверки |
| **r0-138k-32k** | measurement top, `MEM_PROFILE=0`, full video | SoC 8.333 / pixel 25 МГц — цели | `BESM6_NO_HOSTED_MATH=1` | См. команду `8m33_32k` ниже | Эксперимент с 32K и routing | Программы, требующие 64K; аппаратную работоспособность |
| **full-138k** | measurement top с реальными сервисами | SoC / pixel 25 МГц — цели default wrapper | без `BESM6_NO_HOSTED_MATH` | См. команду `full` ниже | Синтез и измерение конфигурации с math | Релиз: ранее math OOM в techmap; нужен новый успешный прогон |
| **sim-fast** | `besm6_machine_tb`, hybrid Verilator, media → C++ | testbench | `-PipeCore -Opt 2 -CxxOpt "-O2"` | См. команду сборки ниже | Hosted функциональный регресс после отдельного запуска и сравнения | Media RTL, cycle-accurate media, SD-протокол, видео, board timing |
| **sim-rtl** | `besm6_machine_tb`, full-RTL hierarchical Verilator | testbench | См. `verilator/hier/README.md` | `pwsh -NoProfile -File verilator/hier/build_hier_machine.ps1 -Jobs 1` | Сборка RTL-модели; результаты fixture — только после отдельного запуска и сравнения | Автоматический полный exact-регресс, board timing и аппаратную проверку |

Команды выполняются из корня репозитория. `test_besm6_soc_complete` может
пропустить Icarus-сценарии без установленного симулятора; skip не является
PASS. Для Windows задайте `IVERILOG_BIN` согласно `AGENTS.md`.

### Команды сборки

FPGA-сборки ресурсоёмки; `-Stage All` запускает синтез и P&R и может ждать
общий heavy-job lock. `-RequireTimingGate` не подменяет проверку hold, CDC и
I/O, которые следует оценивать отдельно. Не запускать тяжёлую сборку, пока
другая владеет ресурсами, без согласования.

```powershell
pwsh -NoProfile -File fpga/tang138k/run_138k_full.ps1 -Profile 8m33 -Stage All -RequireTimingGate
pwsh -NoProfile -File fpga/tang138k/run_138k_full.ps1 -Profile 8m33_vga -Stage All -RequireTimingGate
pwsh -NoProfile -File fpga/tang138k/run_138k_full.ps1 -Profile 8m33_32k -Stage All -RequireTimingGate
pwsh -NoProfile -File fpga/tang138k/run_138k_full.ps1 -Profile full -Stage All -RequireTimingGate
```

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

## Manifest (шаблон)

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
   сравниваются без явной оговорки (OOC ≠ full SoC, pre-route ≠ routed).
2. `r0-138k` и `r0-138k-32k` **не** доказывают выполнение реальных MONSYS-job:
   для `*50` нужен `full-138k` (R1-MATH).
3. `sim-fast` PASS **не** заменяет RTL-тесты media и полный machine-top.
4. Для `full-138k` документирован OOM; не считать проблему закрытой без нового
   успешного синтеза той же конфигурации. Math не является отключённой функцией
   этого профиля.
5. Board-профиль (`r0-138k-vga`) требует проверки CST на железе; без платы
   статус остаётся **NOT CHECKED**.
