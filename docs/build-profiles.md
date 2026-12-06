# Сборочные профили

**Дата: 2026-12-07.** Один профиль = один manifest: top, filelist/defines,
инструменты, ограничения, команда проверки и явный список того, что профиль
**не** доказывает. Профили не заменяют друг друга; `sim-fast` не является
media-signoff, а `r0-138k` — машиной с hosted math.

## Профили

| Профиль | Top / состав | Клоки | Defines | Команда | Что доказывает | Чего не доказывает |
|---|---|---|---|---|---|---|
| **core** | `besm6_core_pipe` + минимальная память | ECP5 OOC | — | `synth/ecp5` OOC P&R | ISA, hazard/forwarding, FPU-пути | SoC, периферию, плату |
| **soc** | `besm6_soc_complete_top` | 25 МГц (sim) | `PIPE_CORE=1` | `pytest tests/test_besm6_soc_complete.py` | шину, MMU, boot, сервисы | board-обвязку, fit |
| **r0-138k** | measurement top, 64K, full video, SD/print | SoC 8.333 / pixel 25 | `BESM6_NO_HOSTED_MATH=1` | `pwsh fpga/tang138k/run_138k_full.ps1 -Profile 8m33 -Stage All` | routed timing и `.fs` measurement-топа | board-пины, реальные jobs (нужен math) |
| **r0-138k-vga** | `besm6_tang138k_vga_board_top`, 40-pin RGB666 | SoC 8.333 / pixel 25 | `BESM6_NO_HOSTED_MATH=1` | `... -Profile 8m33_vga -Stage All` | board-top артефакт и CST | монитор/SD/UART на железе |
| **r0-138k-32k** | `MEM_PROFILE=0` (32K), full video | SoC 8.333 / pixel 25 | `BESM6_NO_HOSTED_MATH=1` | `... -Profile 8m33_32k -Stage All` | 32K-машину и routing-эксперимент | софт, требующий 64K |
| **full-138k** | тот же SoC с реальными сервисами | SoC 8.333 / pixel 25 | без `BESM6_NO_HOSTED_MATH` | `... -Profile full` | полный набор сервисов | **сейчас BLOCKED: math OOM в techmap** |
| **sim-fast** | hybrid Verilator, media → C++ | sim | `-PipeCore -Opt 2` | `verilator/hybrid/build_hybrid_machine.ps1` | быстрый функциональный регресс, CPI | media RTL, SD-протокол, видео, board |
| **sim-rtl** | full-RTL Verilator hier / Icarus | sim | — | `build_hier_machine.ps1 -Jobs 1` или Icarus TB | exact-интеграцию RTL | скорость разработки; требует много RAM |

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
4. `full-138k` сейчас не собирается (OOM); это открытый блокер, а не
   «отключённая функция».
5. Board-профиль (`r0-138k-vga`) требует проверки CST на железе; без платы
   статус остаётся **NOT CHECKED**.
