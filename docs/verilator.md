# Verilator: full-RTL hierarchical и история blocker'а

Этот документ заменяет `verilator-hierarchical-machine.md` и
`verilator-full-machine-blocker.md`. Hybrid-путь с C++ media описан отдельно в
[`hybrid-media-dpi.md`](hybrid-media-dpi.md).

## 1. Итог

| Путь | Статус | Скорость `assem` | Назначение |
|---|---|---:|---|
| `verilator/` core harness (`besm6_core_pipe`, O1) | работает | ~0,38 с (47,7×) | CPU/FPU/CPI |
| Full-RTL hierarchical (`/*verilator hier_block*/`, O0) | работает | **332,8 с** vs Icarus 243,1 с | full-RTL equivalence |
| Hybrid C++ media (DPI) | работает | **24,4 с** vs Icarus 220,3 с (~9,0×) | быстрый pre-screen |

Full-RTL hierarchical **не быстрее Icarus**: O0-медиа-функция доминирует. Это
путь эквивалентностной проверки, не ускорения регрессии. Для скорости —
hybrid; для media signoff — Icarus с RTL `besm6_media`.

## 2. Full-RTL hierarchical: что работает

`besm6_machine_tb` собирается под Verilator на Windows; `besm6_media`
остаётся RTL-модулем, ничего не blackbox'ится.

Изменения, которые сделали путь рабочим:

1. `sv/rtl/besm6_machine.sv` явно драйвит defaulted hosted-service входы:
   `profile_hosted_i=1`, `profile_we_i=0`, `profile_hosted_rst_i=1`,
   `service_present_i={80{1'b1}}`, `service_present_we_i=0`,
   `service_present_rst_i={80{1'b1}}`, `xc_supervisor_i=0`,
   `xc_privileged_i=0`, `supervisor_ret_i=0`; unused `*77` MMIO —
   `mmio_ready_i=1`, `mmio_rdata_i=0`, `mmio_error_i=1`.
   Icarus применял port defaults; Verilator ties unconnected inputs to 0, что
   выбирало native dispatch и теряло hosted `*64/*71`.
2. `sv/rtl/besm6_xc_wrapper.sv` драйвит `media_probe_unit_i=6'd24`.
3. `sv/rtl/besm6_media.sv` содержит `/*verilator hier_block*/`.
4. `sv/tb/besm6_machine_tb.sv` прячет media-internal probes за
   `ifndef BESM6_TB_NO_MEDIA_PROBES`.

CPU/bus/print/math RTL не менялись.

Сборка: `verilator/hier/build_hier_machine.ps1`, wrapper `makewrap.c`
(forward-slash paths, `verilator_bin.exe`, `argv[0]="make"`).

Ключевые флаги:

```text
--cc --exe --main --timing --hierarchical -O0
-DBESM6_SIM_PRELOAD -DBESM6_TB_NO_MEDIA_PROBES
-CFLAGS -D_GLIBCXX_USE_CXX11_ABI=0
```

C++: media model `-O0 -j1`, top `-O0 -j4`, link
`-Wl,--stack,1073741824`.

## 3. Стоимость и результаты

| Stage | Wall | Peak RSS |
|---|---:|---:|
| Verilator generation | 14,4 с | 0,9 ГБ |
| Media C++ compile (`-O0`, j1) | 383,9 с | **14,2 ГБ** |
| Top build/link (`-O0`, j4) | 46,9 с | 1,9 ГБ |
| Total | ~7,5 мин | 14,2 ГБ |

Generated C++: **142,16 МБ / 122 файла**; largest TU
**129,73 МБ** (`Vbesm6_media_..._0.cpp`) — одна неразделяемая функция.

| Fixture | Verilator | Icarus | Comparison |
|---|---|---|---|
| `smoke.mem` | PASS, cycles=12 | PASS, cycles=13 | state exact; one-tick TB artifact |
| `hello.mem` | PASS, chars `2d 42 fe`, cycles=43 | PASS, cycles=44 | chars/state exact; -1 artifact |
| `assem.dub` | PASS | PASS vs C# | retired=880206, K=1002 H=0 A=09817bea0000 Y=0 R=06 C=1000 M14=0; 1302/1302 output SHA equal; 32768/32768 memory equal; cycles 3 737 456 vs 3 737 457 |

`assem`: Verilator **332,8 с** (3 737 456 cycles) vs Icarus **243,1 с**;
~0,73× Icarus. O0 giant media function dominates.

## 4. История blocker'а (flattened build)

До hierarchical route flattened machine давал один root TU
**287,6 МБ** (media ~97 %); `--output-split*` не мог разделить одну
сгенерированную функцию. `-O1 -fgate` re-merge'ил машину в
**301 686 876 байт** root TU (5,13 ГБ Verilator allocation) — не собиралось.
`hello` тогда давал `chars n=0`, `cycles=11` при exact state/memory; причина —
unconnected defaulted inputs (`profile_hosted_rst_i`,
`service_present_rst_i`), а не RTL-баг. Экспериментальные start-hold/reset
правки были откачены; правильное направление — явные connections, которые
теперь и используются.

## 5. Reproduce

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hier/build_hier_machine.ps1

$exe = "$env:TEMP\opencode\vlmachine\hier\build\Vbesm6_machine_tb.exe"
& $exe "+MEM=$PWD\sv\tb\fixtures\hello.mem" "+EXPECT=1"
& $exe "+MEM=$PWD\sv\tb\fixtures\smoke.mem" "+EXPECT=2"
```

`assem` plusargs — как в `dub_regression`: `+MEM`, `+BOOTK=1032`,
`+EXPECT=3`, `+PRINT_DEFERRED=1`, `+DRUM1`, `+DISK`,
`+TAPE_ID=B6FBB3E73009`, `+DISK_RW=0`, `+CHAROUT`, `+DUMPMEM`.

## 6. Caveats

- Full RTL, не hybrid; media — `besm6_media.sv`; это не media signoff.
- TB media-internal probes в этом build отсутствуют (diagnostics only).
- One-cycle разница — Icarus/TB scheduling; архитектурное состояние, память и
  вывод exact.
- Windows-only build plumbing (`makewrap.c`); RTL portable.
- `-O1` для media (~211 МБ) не пытались — вероятно, за пределом памяти хоста.
- Full-RTL hierarchical не заменяет Icarus для media signoff и не даёт fmax
  или synthesis.

## Заменённые файлы

- `verilator-hierarchical-machine.md`
- `verilator-full-machine-blocker.md`
