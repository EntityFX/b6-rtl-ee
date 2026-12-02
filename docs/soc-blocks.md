# SoC-блоки: текущий инвентарь и статус

Дата: 02.12.2026. Текущий HEAD: `e0ec171`. Полный suite на текущем дереве —
**348 ran, 346 OK, 2 skipped, 0 failures/errors**; clean checkout —
**345 ran, 337 OK, 8 skipped, 0 failures**; fast CI — **24 ran, 0 skipped**.
Статус ниже — по исходникам, компиляции Icarus и directed/unit-тестам; это
**не** синтез, **не** timing closure и **не** доказательство hardware boot.
Слова «wired» означают «собран в проверенный top»; официальный SoC top —
`besm6_soc_complete_top`, остальные SoC top-ы — validation/legacy slices
([`official-top.md`](official-top.md)).

Текущее рабочее дерево: `python -X utf8 -m unittest discover -s tests` →
**348 ran, 346 OK, 2 skipped, 0 failures/errors**. Оба skip — opt-in long
pipeline `.dub` (`BESM6_PIPE_DUB=1`, `BESM6_PIPE_DUB_HELLO=1`), не missing
fixtures. Ранее полный Dhrystone
`NUMBER=1` без `+DEBUGCONT` — **PASS**: 28 631 843 такта, 7 001 021 retired,
память 32768 слов, 0 отличий. В рабочем дереве service-fabric тесты и media
directed-тест с динамическими томами проходят; pipeline-прогон Dhrystone после
retimed FPU закрыт (13/13, см. ниже).

Golden hosted `.dub`: **13/13 PASS** exact на двух независимых полных прогонах
(`b8b964d`, `97f8a70`), 0 TIMEOUT/UNSUPPORTED/TOOL_ERROR. Verilator lint
текущего дерева — **0 warning'ов** (`c577dcf`); исторические 180/204 — не
текущий статус. Full-top Slang — 1 warning (async load `p_attach.i` в
`besm6_media.sv:1121`), 0 problems; CPU-only — 0/0.

Терминология: C-active — историческое ApplyC; сигнал в RTL — `c_active`.

## Инвентарь

| Группа | RTL | Что реализовано | Проверка | Статус |
|---|---|---|---|---|
| Функциональное ядро / базовый RTL | `besm6_pkg.sv`, `besm6_decoder.sv`, `besm6_alu.sv`, `besm6_address_unit.sv`, `besm6_arch_regs.sv`, `besm6_memory_if.sv`, `besm6_control.sv`, `besm6_core.sv`, `besm6_fpu.sv`, `besm6_extracode.sv`, `besm6_xc_wrapper.sv`, `besm6_machine.sv` | 50 архитектурных команд; 80 канонических кодов декодера, фазы RPK→PVR→SPOP→IZOP→RETIRE, 52-битное АЛУ/FPU, архитектурные регистры, store buffer, hosted service boundary; реальные `*67`/E67 watchpoints (arm, fetch/memory hit, abort redirect) в `besm6_core` + `besm6_xc_wrapper` | базовые RTL/ISA/smoke-тесты; 3 unit-теста E67 (`mode0 fetch`, `mode1 store/redirect`, `C/C-active`); исторически 65→80 unittest OK, 2 skipped | **Функциональный RTL** в hosted/diagnostic-стенде; не native boot, не синтезирован |
| Шина + контроллер памяти | `besm6_bus.sv`, `besm6_mem_controller.sv` | arbiter fetch/data/service, refresh hook с наивысшим приоритетом и starvation promotion, один outstanding, 32K×48, 8-entry posted store queue, store-to-load forwarding, hook write-protect/refresh | directed `tb_besm6_bus`: **119 checks**; короткие фикстуры через `besm6_soc_top` | wired в первый SoC-срез (CPU fetch/data + SRAM); refresh/service/page hooks пока tie-off/наружу |
| MMU / защита | `besm6_mmu.sv` | 64 записи page map (из 15-битного адреса доступны 0..31), read/write/execute/supervisor, ROM-window write fault, комбинационный lookup без TLB/page walk | directed `tb_besm6_mmu`: **40 checks**; MMU status/bypass в `besm6_soc_top` | интегрирован в SoC как статус/bypass; трансляция в fetch/data path — отдельный трек |
| IRQ + supervisor | `besm6_irq_ctrl.sv`, `besm6_supervisor.sv` | 8 level-источников с синхронизацией, mask/pending/priority/vector; profile native/hosted, service-present bitmap, privilege save/restore, fault log; native IRQ entry/return в CPU | `tb_besm6_irq`: **18 cases**; `tb_besm6_irq_native` PASS; `tb_besm6_soc_irq` PASS; timer IRQ в complete top | IRQ controller wired в `besm6_soc_top` и `besm6_soc_complete_top`; supervisor — hosted/status; полный live privilege cycle ещё не замкнут |
| DRAM | `besm6_dram_ctrl.sv` | closed-row RAS/CAS, CSR tRCD/tRAS/tRP/tCAS, CBR refresh по 4 банкам, арбитраж CPU/DMA со starvation promotion, wait-state интерфейс | directed `tb_besm6_dram`: **60 checks**; `tb_besm6_soc_dram` smoke+refresh PASS | wired в `besm6_soc_dram_top` (CPU→bus→MC→DRAM); не JEDEC-complete и не hardware timing; в complete top не включён |
| UART + timer | `besm6_uart.sv`, `besm6_timer.sv` | 8N1 RX/TX с CSR-делителем и frame-error; 64-bit free-running counter, compare и sticky IRQ | directed `tb_besm6_periph`: **24 cases** | реальные UART/timer wired в `besm6_soc_periph_top` и `besm6_soc_complete_top` (окна `0xFF0B00`/`0xFF0C00`) |
| Boot ROM + copy | `besm6_boot_rom.sv`, `besm6_boot_copy.sv` | 12 loader-слов (1032..1043) + 9 table-слов (1536..1544), reset vector `K=1032, H=0`, overlay read port, copy loader через service-шину | `tb_besm6_boot`: **271 checks**; `tb_besm6_boot_copy` PASS; `tb_besm6_soc_boot` PASS | overlay и copy wired в `besm6_soc_boot_top` и `besm6_soc_complete_top`; 21-словный cold-start, native MONSYS boot ещё не доказан |
| CPU top | `besm6_cpu_top.sv` | frozen boundary вокруг `besm6_core`: fetch/data req-ready, xc-порт, debug E67, retire/halt/trap, native IRQ entry/return | unit + smoke; `tb_besm6_irq_native` PASS | Step 1: только полные 48-битные слова, упрощённый fetch error path; IRQ закрыт directed-тестом |
| Pipeline CPU (экспериментальный) | `besm6_core_pipe.sv`, `besm6_cpu_top_pipe.sv`, `besm6_pipe_hazard.sv`, `besm6_pipe_if.sv`, `besm6_pipe_mem_if.sv` | IF/ID/EX/MEM-WB, fetch redirect на всё время extracode, operand store buffer, IRQ/debug/fault/STOP | **30** pipeline-тестов; **80/80** канонических кодов декодера; **13/13** pipeline `.dub` PASS exact (10 до retimed FPU, 3 Dhrystone после) | экспериментальный, не default (`-DBESM6_PIPE_CORE`); **13/13** real pipeline `.dub`; агрегатный CPI 2,776 |
| SoC top | `besm6_soc_top.sv` | `besm6_cpu_top → besm6_bus → besm6_mem_controller → SRAM`; ROM overlay, IRQ controller, supervisor status, MMU bypass | `tb_besm6_soc`: short fixtures; `tb_besm6_soc_irq` PASS | validation/legacy slice; IRQ/supervisor/MMU-status интегрированы; hosted services, MMU path, полная периферия ещё не в топе |
| SoC DRAM top | `besm6_soc_dram_top.sv` | `besm6_soc_top` + `besm6_dram_ctrl` + DRAM pins/CSR | `tb_besm6_soc_dram`: smoke через DRAM, refresh, 0 timing violations | validation/legacy slice; functional integration; нет JEDEC/ECC/electrical signoff |
| Peripheral bridge | `besm6_periph_bridge.sv` | один system-bus slave, 6 CSR window, unmapped error, byte/half enables, request/done к math/print/media/UART/timer | directed `tb_besm6_periph_bridge`: **78 cases** | wired в `besm6_soc_periph_top` и `besm6_soc_complete_top`; guest MMIO — provisional service-fabric ABI |
| Full SoC + hosted services | `besm6_soc_full_top.sv` | `besm6_soc_top` + `besm6_xc_wrapper` + внешняя media-memory; CPU xc → wrapper → service memory | `tb_besm6_soc_full`: hello `2D 42 FE`, smoke data | validation/legacy slice; сервисы wired в один top; boot copy/MMU path/peripherals пока отдельными топами |
| Cold boot top | `besm6_soc_boot_top.sv` | boot ROM → `besm6_boot_copy` → service bus → RAM → CPU start `K=1032/H=0` | `tb_besm6_soc_boot`: 21 слово, первый fetch из RAM, 0 trap | validation/legacy slice; доказывает cold-start plumbing, не полный MONSYS OS boot |
| MMU path top | `besm6_soc_mmu_top.sv` | две MMU (fetch/data) между CPU и bus, registered fault response, page remap/read/write protection | `tb_besm6_soc_mmu`: bypass, translation, remap, FC_READ/FC_WRITE | validation/legacy slice; MMU реально в address path; объединение с сервисами/периферией — в complete top |
| Peripheral SoC top | `besm6_soc_periph_top.sv` | `besm6_soc_top` + bridge + real UART/timer + timer IRQ → CPU | `tb_besm6_soc_periph`: 52 cases, ack=1 vector=0x141 | validation/legacy slice; CSR-доступ через `sys_*`; guest MMIO — provisional |
| **Unified complete SoC** | `besm6_soc_complete_top.sv` | CPU + MMU fetch/data + bus/MC + boot ROM/copy + hosted wrapper/media + IRQ/supervisor + bridge/UART/timer в одном топе | `tb_besm6_soc_complete`: boot 21 слово, hello `2D 42 FE`, MMU remap, timer IRQ `ack=1 vector=0x141`; 10 тестов | **официальный top / official integration target**; guest MMIO и внешний DMA ABI — provisional, source of truth `besm6_soc_complete_top.sv` |
| Hosted сервисные тайлы | `besm6_math.sv`, `besm6_print.sv`, `besm6_media.sv` | `*50..*56`, `*64` line buffering + deferred finish, `*57/*70/*71` disk/drum; media через внешний memory-port, parameterized E57 catalog, file catalog, units 24..55, lazy E70 mount, E57 floor, register-relative E71 | media TB PASS (dynamic catalog, file binding, lazy mount, units 24..55, physIo, E57 floor/E71 regs); print TB **58 checks**; wrapper/machine hello/smoke | media-массивы убраны; full/complete top с сервисами собран; это functional/hosted модель, не hardware peripheral |

Ключевой результат: полный Dhrystone `NUMBER=1` **без `+DEBUGCONT`** проходит
через реальные `*67`/E67 watchpoints: 28 631 843 такта, 7 001 021 retired,
память 32768 слов, 0 отличий, GOST pass line. Это hosted/diagnostic fixture
boot, не native MONSYS boot. См. [`systemverilog-export.md`](systemverilog-export.md)
и [`dmips.md`](dmips.md).

BEMSH на hosted machine-стенде с динамическим томом `tapes/bemsh.739` также
дошёл до STOP: 1 043 000 retired, K/H/A/Y/R/C и M0..M15 совпали, 0 отличий в
32768 словах памяти, 2138/2138 символов вывода совпали с C#. Это проверка
функциональной hosted-модели, а не native MONSYS OS boot.

MONSYS cold boot с реальным job `examples/assem.dub` (drum 1 job-card + MONSYS
disk) прошёл полностью: **880 206 retire-границ**, `MEMORY_OK words=32768`,
`OUTPUT_OK chars=1302`, включая `HELLO, WORLD!`. Это hosted job path, не native
OS boot; native dispatch/IRQ/guest handlers ещё не доказаны.

Конвейер M1–M4b2c закоммичен: **80/80** канонических кодов декодера, **30** pipeline-
тестов; `examples/assem.dub` PASS CPI **2.916**, `examples/b/hello.dub` PASS
CPI **3.025** на `--pipe-core`; **13 из 13** real pipeline `.dub` PASS exact
(10 до retimed FPU, 3 Dhrystone после), агрегатный CPI **2,776**; это union
трёх прогонов (main 6, small 5 с дубликатом `bemsh`, remaining Dhrystone 3),
не один `summary.json`. Wall-clock
Icarus на раннем `assem`: golden **276,22 s** против pipeline **651,89 s**
(3 737 457 и 2 566 302 такта, CPI 4.246 против 2.916) — историческая точка до
M4b2c; после retimed FPU не перемерялся. Конвейер улучшает архитектурный CPI,
но не event-driven wall-clock.

Formal-контур (`c4da371`, расширение 26-задачного на `4df9292`): **36 задач —
26 PASS, 2 UNKNOWN (SMT induction), 8 ожидаемых FAIL** (negative controls).
Очередь памяти доказана unbounded композиционным PDR
(`mem_queue_inv_pdr` + `mem_queue_prove_pdr`); прямой монолитный PDR остаётся
UNKNOWN. Это safety, не coverage closure.

Микрокодовый пилот E64 finish — **NO-GO** (+31.7 % generic-ячеек, +59.1 % FF,
+4..+5 тактов на символ); микрокодовый трек остановлен.

## Что не доказано

- native MONSYS boot и полный аппаратный cold boot; native MONSYS OS boot
  официально **вне scope** (решение 01.12.2026);
- интегрированный CPU + шина + MMU path + DRAM + все peripherals;
- синтез, STA/timing closure, fmax, площадь, pinout, BOM;
- electrical qualification и chip/board readiness; FPGA/board исключены,
  физического ленточного контроллера нет (`besm6_media` — dense-модель);
- mapped synthesis/STA заблокированы отсутствием Liberty, OpenSTA, SDC и
  mapped netlist. Generic-числа: SoC 218 153 ячейки, CPU 180 831 ячейка /
  1 238 FF, конвейер с retimed FPU — 106 915 ячеек / 2 986 FF; это не LUT,
  не µm² и не fmax.

Флаги остаются: `verified=false`, `hardwareOsBootProven=false`,
`timingStatus=unknown`.

## Остаток работ

Актуальная оценка оставшихся человеко-дней, область и допущения —
[`effort-forecast.md`](effort-forecast.md). Прежние проценты не имеют общей
измеряемой шкалы для текущего RTL/SoC и не являются критерием приёмки.

Блокеры, удерживающие оценку: guest MMIO и DMA реализованы и проходят directed
тесты, но ABI остаётся provisional; loader MONSYS при пустом барабане достиг
STOP и 76 174 границы сверены с C# по регистрам, памяти и 202 символам вывода;
полный OS boot не доказан; `NUMBER=10` в deferred-print режиме совпадает по
регистрам, памяти и полному тексту; BEMSH с реальным динамическим томом
совпадает по регистрам/M/памяти/выводу. Golden all-`.dub` и pipeline-прогон
закрыты **13/13** (`b8b964d`, `97f8a70` для golden; 10 примеров до retimed FPU
и 3 Dhrystone после для pipeline); hybrid-прогон 13/13 (вариант D) закрыт как
pre-screen; нет mapped synthesis/STA/FPGA results. Native boot, timing и
chip/board readiness не заявляются.

Легаси-метрика `readiness 38.4% → 38.4%` в `systemverilog-export.md` — старый
счётчик другого scope, не текущая оценка.

## Следующие gate-и

1. Согласовать provisional guest MMIO и DMA ownership/completion ABI.
2. Продлить эталонную сверку MONSYS и доказать OS boot или установить blocker.
3. Golden и pipeline all-`.dub` закрыты (13/13); hybrid-прогон 13/13 (вариант D)
   закрыт как pre-screen.
4. Устранить блокеры синтеза и выполнить STA с библиотекой и netlist; lint
   текущего дерева уже 0 warning'ов.
