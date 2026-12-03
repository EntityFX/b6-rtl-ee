# RTL status: границы моделей, export, synthesis readiness

Сводный статус на 02.12.2026. Документ объединяет четыре прежних среза:
границы RTL/hosted/simulation, состав SystemVerilog и export/elaboration flow,
результаты lint и generic synthesis, qualification-трекер КР1554. Официальный
top — `besm6_soc_complete_top`; карта памяти и инвентарь — в
[`soc.md`](soc.md).

> **Обновление 03.12.2026.** Добавлены FPGA-профили A200T/Zynq-7020/Tang 138K
> и paged MMU; измерены ECP5 timing (7,65 → 18,37 МГц) и Sky130 area
> (0,507 мм²). Актуальная матрица — [`status.md`](status.md).

Коротко: это рукописный функциональный RTL и hosted/diagnostic-стенды. Есть
чистый Slang/Verilator lint и generic Yosys-оценки, но **нет** mapped netlist,
Liberty, OpenSTA, STA/timing closure, площади, fmax, FPGA/board bring-up и
native MONSYS OS boot. Флаги: `verified=false`,
`hardwareOsBootProven=false`, `timingStatus=unknown`.

## 1. Границы: RTL, functional/hosted, simulation-only

Три слоя разделены явно. Только первый — synthesizable RTL. Второй —
functional/hosted модели семантики. Третий — simulation-only конструкции,
которых не должно быть в синтезируемом пути.

### 1.1. Synthesizable hardware controllers

| Блок | Роль |
|---|---|
| CPU / core | конвейерные фазы, АЛУ/FPU, регистры, extracode boundary |
| Pipeline CPU (экспериментальный) | IF/ID/EX/MEM-WB, fetch redirect на extracode, operand store buffer; `-DBESM6_PIPE_CORE` |
| Bus / memory | arbiter fetch/data/service/refresh, 32K×48, posted store queue, forwarding |
| MMU | page map, protection/supervisor fault, ROM-window write fault |
| IRQ / supervisor | 8 level-источников, mask/pending/vector/ack; профиль, privilege, fault log |
| Boot ROM / copy | 21 слово loader/table, reset `K=1032/H=0`, copy через service bus |
| DRAM controller | closed-row RAS/CAS, CBR refresh, CSR timing, CPU/DMA arbitration |
| UART / timer | 8N1 UART с CSR; 64-битный counter/compare/sticky IRQ |
| Peripheral bridge | единственный system-bus slave, MMIO окна, byte/half enables, error path |

Сюда же — synthesizable glue `besm6_service_arbiter.sv` и
`besm6_guest_mmio.sv` (ownership/arbitration без CPU-семантики).
`besm6_xc_wrapper.sv` тоже synthesizable RTL, но его сервисная семантика —
hosted (см. 1.2). В рабочем дереве эти блоки относятся к provisional
service-fabric ABI (`sv/rtl/besm6_soc_complete_top.sv`).

Pipeline CPU не default: golden-путь собирается без флага, pipeline — с
`-DBESM6_PIPE_CORE`. На нём 80/80 канонических кодов декодера и 30
pipeline-тестов; `assem`/`b/hello` прошли точно (CPI 2,916/3,025), весь
набор **13/13** real pipeline `.dub` — PASS exact (10 примеров до retimed FPU,
3 Dhrystone после; агрегатный CPI 2,776). Это union трёх прогонов, не один
`summary.json`. Wall-clock Icarus на раннем `assem` хуже golden (651,89 s
против 276,22 s) при лучшем архитектурном CPI; после retimed FPU не
перемерялся.

### 1.2. Functional / hosted models

| Модель | Где | Что моделирует | Чем не является |
|---|---|---|---|
| Math / print / media | `besm6_math.sv`, `besm6_print.sv`, `besm6_media.sv` | семантика `*50..*56`, `*64`, `*57/*70/*71`, line buffering, deferred finish, drum/disk transfers | не исторические контроллеры и не hardware peripheral; нет электрики/таймингов лент |
| Media-memory sim | `sv/tb/besm6_media_mem_sim.sv` | backing store внешней media-памяти, preload образов | только testbench, не RTL и не железо |
| DRAM timing model | `besm6_dram_ctrl.sv` + TB-модель | CSR tRCD/tRAS/tRP/tCAS, refresh interval, functional read data | не JEDEC-complete, без ECC/electrical signoff; timing не измерен на кремнии |
| C# fixture bridge | `tools/CSharpBridge`, `tools/rtl_retire_compare.py`, фикстуры | эталонная память, typed retire trace, сравнение с RTL | host-software, не часть RTL и не доказательство загрузки ОС |

Hosted-модели полезны как oracle и диагностический стенд, но их наличие не
доказывает hardware boot, timing или готовность кристалла. `besm6_media`
хранит образы во внешней media-памяти и имеет 3-slot E57 catalog; три слота —
текущая граница, не полный файловый сервис. PhysIo clone независим.

### 1.3. Simulation-only constructs

- `$readmemh` / `$value$plusargs` / `$fopen` / `$fwrite` / `$display` в
  тестбенчах (`sv/tb/*_tb.sv`, `sv/tb/besm6_tb.sv`,
  `sv/tb/besm6_machine_tb.sv` и directed TB) — только simulation, не RTL.
- `+MEM=`, `+TRACE=`, `+DEBUGCONT`, `+SCEN=` и подобные plusargs — параметры
  тестбенча, не архитектурные режимы CPU.
- Media preload guard: в `besm6_media.sv` плюсарги `DISK_UNIT=`/`MAP_DRUM=`
  только внутри `` `ifdef BESM6_SIM_PRELOAD ``. В синтезируемом пути нет
  массивов, `initial`, `$readmemh` или file I/O; preload-образы живут в
  `besm6_media_mem_sim.sv`.

Правила: `sv/rtl/` не содержит simulation system tasks и `initial` (кроме явно
guarded конфигурации, не влияющей на синтез); source list для синтеза не
включает `sv/tb/` и media-memory sim; hosted-модель нельзя выдавать за
synthesizable controller, а simulation-only preload — за hardware boot.

### 1.4. Внешние границы

Native MONSYS OS boot официально **вне scope** (01.12.2026), FPGA/board также
исключены, физического ленточного контроллера нет (`besm6_media` —
dense-модель). Синтез/STA/fmax/площадь не выполнялись; coverage closure не
заявлен. Исторические hosted-прогоны (`NUMBER=1` — 7 001 021 retired; MONSYS
job — 880 206 retire-границ; BEMSH — 1 043 000 retired) доказывают
функциональную семантику на стенде, но **не** native OS boot.

## 2. RTL source list и export/elaboration flow

### 2.1. Состав RTL

Source list CPU — `archive/synth/cpu/besm6_cpu.f`; полного top —
`synth/complete/besm6_complete.f`. Группы файлов:

- **CPU/core:** `besm6_pkg.sv`, `besm6_decoder.sv`, `besm6_alu.sv`,
  `besm6_address_unit.sv`, `besm6_arch_regs.sv`, `besm6_memory_if.sv`,
  `besm6_control.sv`, `besm6_core.sv`, `besm6_fpu.sv`, `besm6_extracode.sv`,
  `besm6_cpu_top.sv`.
- **Pipeline:** `besm6_core_pipe.sv`, `besm6_cpu_top_pipe.sv`,
  `besm6_pipe_hazard.sv`, `besm6_pipe_if.sv`, `besm6_pipe_mem_if.sv`.
- **Hosted:** `besm6_math.sv`, `besm6_print.sv`, `besm6_media.sv`,
  `besm6_xc_wrapper.sv`, `besm6_machine.sv`.
- **SoC:** `besm6_bus.sv`, `besm6_mem_controller.sv`, `besm6_mmu.sv`,
  `besm6_irq_ctrl.sv`, `besm6_supervisor.sv`, `besm6_dram_ctrl.sv`,
  `besm6_uart.sv`, `besm6_timer.sv`, `besm6_boot_rom.sv`,
  `besm6_periph_bridge.sv`, `besm6_service_arbiter.sv`,
  `besm6_guest_mmio.sv`, `besm6_boot_copy.sv`, `besm6_soc_top.sv`,
  `besm6_soc_complete_top.sv`.

`besm6_soc_top` — первый срез: `besm6_cpu_top` → `besm6_bus` →
`besm6_mem_controller` → SRAM + boot ROM read-overlay. MMU, IRQ, DRAM,
UART/timer, bridge и hosted-тайлы в него не включены; `besm6_periph_bridge` и
новые SoC-блоки пока не входят в `besm6_rtl.f`. `besm6_soc_complete_top`
объединяет CPU, MMU path, hosted-сервисы, IRQ и периферию — это официальный
top для synthesis readiness.

### 2.2. Фазовый контракт CPU

1. RPK/IDLE — выборка полуслова и декодирование.
2. PVR — фиксация W и последовательное продвижение K/H.
3. SPOP — адрес операнда, `req`, ожидание `ready`.
4. IZOP — АЛУ/FPU, store, extracode.
5. RETIRE — публикация A/Y/R/C/M, ветвление, `retired`.

C-active (историческое ApplyC) применяется к адресному полю до формирования
эффективного адреса и ветвления. Левый экстракод после RETIRE пропускает
правую половину слова (`K+1, H=0`). Адрес 0 читается как ноль, запись по нему
игнорируется.

### 2.3. Export/elaboration

Штатный путь — Yosys + Slang plugin. Native Yosys frontend не проходит
`import` в `sv/rtl/besm6_decoder.sv:59`; это ограничение frontend, не
доказательство невозможности mapping. Slang-путь обходит его.

```powershell
# CPU-only: -f archive/synth/cpu/besm6_cpu.f --top besm6_core -> besm6_cpu_generic_gates.v
# Full top: -f synth/complete/besm6_complete.f --top besm6_soc_complete_top
yosys -Q -m slang -p "read_slang -j 1 --unroll-limit 16000 --single-unit -f <source-list>; hierarchy -check -top <top>; proc; opt -full; memory_map; opt; techmap; opt; check; stat; write_verilog -noexpr -noattr <out>.v"
```

CPU-only проходит; full top на текущем дереве падает до записи netlist (см.
§4).

`read_slang` **flatten-ит** SoC в один модуль, поэтому hosted-сервисы нельзя
black-box-нуть после elaboration. Bounded full-SoC идёт через `sv2v`
(сохраняет иерархию), затем native Yosys и `blackbox`:

```powershell
$files = Get-Content synth/complete/besm6_complete.f |
  ForEach-Object { $_.Trim() } |
  Where-Object { $_ -match '^sv/.*\.sv$' }
sv2v -I sv/rtl @files > all_sv2v.v

yosys -Q -l generic_bb_sv2v.log -p `
  "read_verilog -sv all_sv2v.v; hierarchy -check -top besm6_soc_complete_top; blackbox besm6_math; blackbox besm6_print; blackbox besm6_media; proc; opt -full; memory_map; opt; techmap; opt; check; stat -hierarchy; stat -tech cmos; write_verilog -noexpr -noattr besm6_soc_complete_generic_bb_sv2v.v"
```

Generic netlist читается обратно с `share/yosys/simcells.v` + blackbox stubs
(0 problems). Это structural readback, не standalone Verilog для OpenSTA: в
нём `$_AND_`, `$_MUX_`, `$_DFF_*` и другие внутренние ячейки Yosys. Mapped
flow потребует `abc -liberty` (или vendor mapper) и реальной Liberty; сейчас
Liberty отсутствует.

### 2.4. Функциональная проверка

Текущий full suite на дереве `41b89c8` — **348 ran, 346 OK, 2 skipped, 0
failures/errors** (оба skip — opt-in long pipeline `.dub`); HEAD `0fbdab3` —
80 tests OK, 2 skipped. Directed: bus 119, DRAM 60, boot ROM 271, UART/timer
24, bridge 78, MMU 40, IRQ/supervisor 18, первый SoC top — 5. Retire-трасса
(`+TRACE=1`) и память (`+DUMPMEM=...`) сравниваются с C#-трассой через
`tools/rtl_retire_compare.py`; срезы 500 000/1 000 000 инструкций совпали по
регистрам и 32768 словам. Исторический `NUMBER=1` STOP (7 001 021 retired,
`K=0o430`) использовал `+DEBUGCONT` — plusarg тестбенча, не RTL и не native
boot; 7M-прогон без него — pending. `*67` watchpoints покрыты unit-тестами.

## 3. Lint и структурная проверка

| Проверка | Статус |
|---|---|
| Full-top Slang structural check | **PASS** на audit snapshot: 0 errors, **1 warning, 0 problems** |
| CPU-only Slang | **0 warnings / 0 problems** |
| Verilator full-top lint, текущее дерево | **0 warnings**, 0 `%Error` (`c577dcf`, media width cleanup) |
| Native Yosys frontend | **FAIL**: `import` at `sv/rtl/besm6_decoder.sv:59` |
| OpenSTA (`sta`) | **MISSING** |
| Timing Liberty | **MISSING** |
| Mapped gate-level netlist | **MISSING** |
| Non-placeholder target SDC | **MISSING** (только старый placeholder) |
| STA actually run | **No** |
| Timing/area/fmax claim | **None** |

```powershell
pwsh -NoProfile -File synth/complete/run_slang_check.ps1
pwsh -NoProfile -File synth/complete/run_verilator_lint.ps1
pwsh -NoProfile -File synth/complete/audit_synth_tools.ps1
```

`run_slang_check.ps1` — exit 0, `Build succeeded: 0 errors, 1 warning`,
`check -assert` — 0 problems; `run_verilator_lint.ps1` — exit 0, текущее
дерево 0 warnings; `run_yosys.ps1` — exit 1 на native frontend. Единственное
full-top Slang warning:

```text
sv\rtl\besm6_media.sv:1121: Warning: asynchronous load value missing for variable
  '\u_xc.u_media.p_attach.i'
```

Исторические 180/204 Verilator warnings — снимки (`a81ba8f` / до cleanup),
**не** текущий статус. Текущий lint — не coverage и не timing closure;
остаточные P1/P2 риски — в [`roadmap.md`](roadmap.md).
Slang `check -assert` — word-level structural evidence, не доказательство
timing, reset-domain корректности или synthesizability.

## 4. Generic synthesis: числа и границы

Все числа — **generic Yosys cells**, не LUT, не µm², не вентили и не fmax.
CMOS-proxy (`stat -tech cmos`) — встроенная оценка Yosys, не library area.
Mapped netlist и STA отсутствуют.

| Объект | Cells | FF | Условия |
|---|---:|---:|---|
| CPU `besm6_core` | **180 831** | **1 238** | Yosys + Slang, CPU-only, lean generic; readback clean |
| SoC `besm6_soc_complete_top` | **218 153** | **5 640** | sv2v + native Yosys, math/print/media black-boxed; 218 150 generic + 3 black-box |
| Pipeline `besm6_core_pipe` (retimed FPU) | **106 915** | **2 986** | текущий pipeline, generic pre-ABC |
| Pipeline M4a (история) | 190 925 | 2 351 | до retimed FPU |

M4a → retimed FPU: **−84 010 cells / +635 FF** — длинные DIV/PACK циклы
перестали быть комбинационной логикой, добавилось состояние FSM/результата.
Это generic pre-ABC delta, не area. Рост от M3a — комбинационный FPU,
extracode и pre-ABC mapping. E64 finish (микрокод) — **NO-GO**: +31,7 %
cells, +59,1 % FF; трек остановлен.

### 4.1. Новый pre-ABC9 AIG data point

Для `besm6_core` CPU-only mapping перед ABC9 получено **308 176 AIG AND
gates**. ABC9 не завершился примерно за **3 часа**, поэтому результата
технологического mapping нет.

Это **не** mapped LUT/fmax результат и не площадь: 308 176 — размер AIG
(AND-узлы) до ABC9, а не число LUT, не задержка и не slack. Грубая оценка
после LUT6-mapping — порядка **50–80 тыс. LUT6**; это **оценка**, не
измерение. Она не должна попадать в заявления о площади, fmax или timing
closure без реального `abc -liberty` + STA.

### 4.2. Ограничения full-SoC generic flow

| Flow | Результат |
|---|---|
| Yosys + Slang, CPU-only (`besm6_core`), lean | **PASS** (generic cells, readback clean) |
| Yosys + Slang, full SoC, `synth -noabc` | **FAIL** — `0xC00000FD` stack overflow в SAT `share` после ~2 ч 50 мин |
| Yosys + Slang, full SoC, lean | **FAIL** — exit 3 внутри `techmap` (192-bit math lowering) |
| То же с 64 MiB-stack Yosys | **FAIL** — идентичный exit 3, значит не stack depth |
| sv2v → native Yosys, full SoC, hosted black-boxed | **PASS** (generic cells, readback clean) |

Full-SoC netlist получен только bounded путём с black-box
`besm6_math`/`besm6_print`/`besm6_media`; их логика **не синтезирована**.
Это first gate, не full-design closure. Warnings: 17 (memory inferred as
registers, два non-constant async reset); `sv2v` — 48-bit literal truncation
в `besm6_core.sv:926`. Они не устранены.

## 5. Mapped synthesis / STA gate

### 5.1. Статус и первый шаг

```powershell
pwsh -NoProfile -File synth/complete/audit_synth_tools.ps1 -Strict
# exit 127: first mapped-netlist gate is not ready
```

Первый реальный work item внешний по отношению к RTL: выбрать target,
получить matching Liberty и рабочий OpenSTA, заполнить
`synth/complete/targets/<target>.json`. Пока этих входов нет, любая попытка
получить timing numbers останавливается на `RESULT: BLOCKED`.

### 5.2. Требуемые входы gate

`synth/complete/run_sta.ps1` отказывается работать, пока все пункты не
присутствуют и не валидны.

1. **Completed target manifest.** Копия `targets/target.example.json`;
   нужны `targetName`, `kind` (`asic`/`fpga`), `top`/`netlist.topModule`,
   `technology` (libraryId, corner, libertyFiles; voltage/temp для ASIC или
   device/package/speedGrade для FPGA), `netlist` (path, producer, version,
   `mapped=true`), `constraints` (SDC, clock/reset/I/O, false paths),
   `blackBoxPolicy`, `memoryPolicy`, optional `tool.opensta`. Example
   намеренно содержит nulls и даёт `RESULT: BLOCKED` со списком missing
   fields.
2. **Real Liberty file.** Должен соответствовать ячейкам netlist и содержать
   `library (...)`. Generic Yosys cells (`$_AND_`, `$_DFF_`, `$_MUX_`,
   `$_NOT_`, `$_OR_`, `$_XOR_`) отвергаются; `.lib`, не соответствующий
   netlist, — не usable input.
3. **Mapped gate-level netlist.** Объявляет `module besm6_soc_complete_top`
   (или manifest `top`), произведён реальным mapping (`yosys` + `abc
   -liberty`, Vivado, Quartus, ...), не содержит `$_*` cells и линкуется с
   Liberty, включая black boxes. Сейчас такого файла нет.
4. **Target constraints (SDC).** Генерируются:
   `pwsh -NoProfile -File synth/complete/New-TargetSdc.ps1 -TargetSpec
   synth/complete/targets/<target>.json`. Нужны реальные значения, не
   placeholder `synth/complete/besm6_complete.sdc` (100 MHz, 0.25 ns
   uncertainty, 2 ns I/O). `run_sta.ps1` отвергает `PLACEHOLDER`, `TODO`,
   `TBD`, `@TOKEN@`. Uniform I/O budget — не signoff set (разные
   SRAM/DMA/media/UART/IRQ/debug интерфейсы).
5. **OpenSTA.** Рабочий `sta` executable. В Windows OSS CAD Suite его нет;
   WSL/Docker fallback отсутствует. Установка/сборка — отдельный
   prerequisite; репозиторий его не поставляет.
6. **Black-box policy для hosted math/print/media.** Инстансы
   `u_xc.u_math`, `u_xc.u_print`, `u_xc.u_media`. Режимы:
   `synthesize-all` (единственный, который может поддержать claim, что
   hosted-service logic timed), `hosted-services` (black-box три модуля;
   отчёт исключает эти paths и должен это сказать), `explicit-module-list`
   (каждый black box + justification). Black-box не снимает необходимость
   линковки остального netlist с Liberty; это не full-design timing closure.
7. **Memory mapping policy.** Main SRAM — top-level `sram_*`
   (`external-top-ports`); media image — `media_mem_*`
   (`external-top-ports`); boot ROM — constant `localparam`/`case`, без
   `$readmemh`/`initial` (`inferred-rom`/`constant-logic`); scratch arrays —
   math buffers (64 B × 3), print line buffer (128 B), memory-controller
   queue, MMU page tables (`inferred-distributed-ram`,
   `inferred-block-ram`/`technology-macro`). Block RAM/macro требует model и
   wrapper в gate inputs. Текущий top оставляет large SRAM и media image вне
   RTL, поэтому external SRAM macro для первого gate не нужен.

### 5.3. Fail-closed `run_sta.ps1`

```powershell
pwsh -NoProfile -File synth/complete/audit_synth_tools.ps1          # 0, shows gaps
pwsh -NoProfile -File synth/complete/audit_synth_tools.ps1 -Strict  # 127 today
pwsh -NoProfile -File synth/complete/run_sta.ps1                    # 127 today
pwsh -NoProfile -File synth/complete/run_sta.ps1 `
  -TargetSpec synth/complete/targets/target.example.json -PreflightOnly
```

Exit codes: `0` — STA completed и report содержит slack values; `3` — OpenSTA
exited 0, но slack report не produced; `127` — blocked in preflight
(missing/invalid input); other — OpenSTA failed, см. log. Exit 0 значит
«report produced», **не** «timing closed». Legacy `run_opensta.ps1` остаётся
diagnostic: проверяет четыре файла, но не требует target manifest, не
отвергает placeholder SDC и не требует mapped (non-`$_*`) netlist. Это **не**
readiness gate и не основание для timing claim.

### 5.4. Tool audit

Портативные инструменты — в user TEMP; system-wide изменений нет.
`audit_synth_tools.ps1` выставляет `YOSYSHQ_ROOT`, `VERILATOR_ROOT` и suite
`bin`/`lib` только для своего процесса.

**Available:** Yosys `0.71+140` (git `0aea618d4`), Yosys Slang plugin и Slang
standalone `12.1.0+42710c788`, Verilator `5.055 devel`
(`v5.054-449-g0697660a6`), sv2v `0.0.13`, Icarus `12.0 (devel)` (project
baseline) и `14.0 (devel)` (suite), SBY `v0.71-7-gb21f778`, nextpnr-ice40
`0.11.1-134-ge8cf7979`, ABC `1.01` (2026-11-28).

**MISSING:** OpenSTA (не входит в Windows OSS CAD Suite 20261130), Liberty
(нет `.lib`/`.liberty` в `synth/`, `hardware/chips/`, `hardware/chip_specs/`, suite `share/`),
mapped netlist (нет под `synth/`), Vivado, Quartus, WSL/Docker (нет fallback
Linux OpenSTA path). Suite: `oss-cad-suite-windows-x64-20261130.tgz`.

### 5.5. Порядок работ

Clean snapshot → выбрать library и получить Liberty/OpenSTA → заполнить
manifest и сгенерировать SDC → mapped netlist (`abc -liberty` или vendor) →
black-box/memory policy → запуск gate и triage link/clock/reset → исправление
RTL → CDC/RDC, multi-corner, back-annotation и hardware signoff. До первого
STA-отчёта грубо 4–20+ рабочих дней; signoff — отдельный этап. Короткий путь —
ASIC-style open-source flow (Yosys + OpenSTA + matching open-cell Liberty),
потому что Vivado, Quartus и OpenSTA не установлены. FPGA flow всё равно
требует реальной timing model; vendor place-and-route report — другой claim.

### 5.6. Explicit non-claims

Нет mapped synthesis/technology mapping/area/µm²/fmax: 218 153-cell SoC,
180 831/1 238 CPU и 308 176 AIG AND gates до ABC9 — не mapped результаты;
~50–80K LUT6 — только оценка. OpenSTA не запускался, `timingStatus=unknown`.
Slang `check -assert` — word-level structural evidence. Verilator 0 warnings —
lint, не coverage/timing. Native Yosys failure — frontend limitation. Native
MONSYS OS boot, FPGA/board bring-up и physical tape controller исключены; это
не hardware boot/silicon signoff.

## 6. КР1554: qualification state

Статус: **`provisional-secondary`**. `timingStatus="unknown"`,
`hardwareOsBootProven=false`. Вторичные/пользовательские сведения отделены от
того, что требует первичного артефакта. Вторичные задержки **не являются**
закрытием тайминга и не переносятся в netlist.

### 6.1. Известно с оговоркой «secondary/user-supplied»

**Серия КР1554 (не паспорт):** КМОП, питание 2–6 В; нормирование при
3.3 В ±0.3 В и 5 В ±10 %; −45..+85 °C. Статический ток ≤4 мкА для простых
схем, ≤8 мкА для MSI. Выходной драйв ≥24 мА при 4.5 В / 3.86 В и ≥12 мА при
3 В / 2.56 В. Корпуса DIP 14/16/20; V+ на старшем выводе, GND на выводе с
номером, равным половине старшего. Источники: пользовательские сведения,
[lib.qrz.ru](https://lib.qrz.ru/book/export/html/5476),
[riostat.ru](https://riostat.ru/spravochnik/ttl_2-6.php).

**КР1554ЛА3 (не паспорт):** 4 независимых 2-входовых И-НЕ; корпус 201.14-1;
ТУ `АДБК.431200.005-01ТУ`; вторичный аналог 74AC00 — eandc. Из Bitran-hosted
PDF известны только классы выводов: входы 1, 2, 4, 5, 9, 10, 12, 13;
выходы 3, 6, 8, 11; GND 7; V+ 14. Имена сигналов конкретных вентилей
ненадёжны и **не утверждаются**. Условные значения из PDF: `VIL ≤ 1.65 В`,
`VIH ≥ 3.85 В` при `Cn=50 пФ, Up=5.5 В`; `VOL ≤ 0.32 В`, `VOH ≥ 4.86 В` при
`Iout=−24 мА` **как напечатано** (полярность требует проверки оригинальным
сканом); `Ipot ≤ 4 мкА` при 5.5 В; `Cin=4.5 пФ`; `Cn ≤ 500 пФ`. Задержки
Bitran: ≤6.5 нс включения и ≤8 нс выключения при `Cn=50 пФ, Up=4.5 В`.
[texnic.ru](https://www.texnic.ru/data/ims1554/) даёт 8.5 нс без условий;
конфликт не объединяется. Ни одно число не подключено к netlist.

### 6.2. Источники и классификация

Источники: [Bitran catalog](https://bitran.ru/documentation/mikroskhemy/kr1554la3/)
/ [PDF](https://bitran.ru/upload/iblock/881/oa3syrr8mdso4djbbjtml5gcwvc1p4c4.pdf)
— вторичная hosted-копия (pinout-классы, уровни, tpd с условиями);
[eandc catalog](https://eandc.ru/catalog/kr1554la3/) /
[PDF](https://eandc.ru/pdf/mikroskhema/kr1554la3.pdf) — вторичная
hosted-страница/PDF-изображение (4×2 И-НЕ, 201.14-1, ТУ, −45..+85 °C,
74AC00); [lib.qrz.ru](https://lib.qrz.ru/book/export/html/5476),
[riostat.ru](https://riostat.ru/spravochnik/ttl_2-6.php) — справочники серии
(питание, драйв); [texnic.ru](https://www.texnic.ru/data/ims1554/) — 8.5 нс
без условий, конфликт. Первичный ТУ/паспорт **не найден**: поиски
`АДБК.431200.005-01ТУ` и `АЕЯР.431200.182-07ТУ` не дали доступного PDF.

### 6.3. Кандидатные типы — заметки, не pinout

КР1554ТЛ2 (74AC14, 6 Schmitt-инверторов; 2102.14-1; ТУ
`АДБК.431200.005ТУ`); КР1554КП2 (74AC153; 402.16-32 или 5119.16-А; ТУ
`АЕЯР.431200.182-11ТУ`); КР1554ИР40 (74AC533, 20 выводов; ТУ
`АЕЯР.431200.182-14ТУ`; fmax 60 МГц, secondary); КР1554ИР41 (74AC534,
20 выводов; то же ТУ; fmax 100 МГц, secondary). Точный pinout не найден;
недостающие номера выводов не выдумываются, двойники не создаются.

### 6.4. Открытые первичные артефакты

- [ ] Скан паспорта/ТУ производителя с точным pinout и полярностями.
- [ ] Условия и `tPLH/tPHL` min/typ/max при 3.3 В и 5 В.
- [ ] Fan-out / нагрузочная способность и ёмкостные ограничения.
- [ ] Пределы мощности и тока по температуре.
- [ ] Код корпуса и код заказа.
- [ ] Данные сборки и квалификации.

### 6.5. Board-level чеклист

- [ ] DRAM RAS/CAS и их AC-времена.
- [ ] Регенерация и арбитраж доступа.
- [ ] Буферы шин, направление и реальная нагрузка.
- [ ] Тактирование, сброс, последовательность включения питания.
- [ ] Timing closure полного netlist с паспортными задержками;
      secondary-значения 6.5/8/8.5 нс сюда не принимаются.

### 6.6. Пересчёт готовности

- Старый процент: **38.4%**; новый: **38.4%**; дата: **29.11.2026**.
- Доказательства: создан только трекер вторичных сведений; первичного
  ТУ/паспорта, gate-level boot, электрических измерений и timing closure нет.
  `verified` не повышается, `hardwareOsBootProven=false`,
  `timingStatus="unknown"`.

## Заменённые файлы

Документ консолидирует и заменяет:

- `docs/model-vs-hardware.md` — границы synthesizable / hosted /
  simulation-only.
- `docs/systemverilog-export.md` — исторический срез состава RTL, фазовый
  контракт, проверки и export.
- `docs/synthesis-readiness.md` — lint, generic synthesis, mapped/STA gate,
  tool audit.
- `docs/kr1554-qualification-tracker.md` — qualification-трекер КР1554.
