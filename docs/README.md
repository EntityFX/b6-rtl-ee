# Документация BESM-6-FPGA

**Дата: 2026-12-09.** Единственный индекс документации. Проект — RTL-реализация
БЭСМ-6 на FPGA: точная ISA, hosted/диагностический стенд, профили MIN (Tang
60K) и FULL (Tang 138K), VGA/PS-2/SD. Документы организованы **по слоям
архитектуры**, а не по вехам.

> **Правило:** один архитектурный слой = один документ. Никаких per-milestone
> дубликатов. Исторические отчёты слиты в канонический документ и удалены; в
> конце каждого merged-документа есть короткий список **Sources merged**.
>
> **2026-12-09:** планы частот (25/33/50/66 МГц) сведены в
> [`roadmap-frequency.md`](roadmap-frequency.md); P&R-аналитика
> (hold/fanout/timing-gate/packer/boardtop) — в [`performance.md`](performance.md).

## С чего начать

1. [`verification.md`](verification.md) §0 — живой снимок: что доказано, чем
   измерено и что не заявляется.
2. [`architecture.md`](architecture.md) — слои, boot dataflow, профили MIN/FULL,
   карта памяти и схемы.
3. [`verification.md`](verification.md) — уровни доказательств, 13/13, CPI, CDC, P&R,
   Verilator, RTL status.
4. [`edu/README.md`](edu/README.md) — руководство студента,
   [`edu/quick-reference.md`](edu/quick-reference.md) и
   [`edu/lab1.md`](edu/lab1.md).
5. [`release-checklist.md`](release-checklist.md) — единственный документ
   приёмки R0: таблица гейтов, evidence и открытые NOT CHECKED; R1-MATH и
   R1-FAST — отдельные релизы.

## Легенда доказательств

| Уровень | Значение |
|---|---|
| **verified** | exact-симуляция / lockstep / formal safety |
| **measured** | вывод конкретного инструмента на указанной цели (ECP5, Gowin OOC, Sky130, P&R) |
| **estimate** | оценка/арифметика без измерения |
| **projection** | арифметика из измеренных чисел, не fit |
| **not claimed** | не заявляется (нет EDA/платы/кремния) |

Правила чтения:

- `verified=false`, `hardwareOsBootProven=false`; `timingStatus`: ECP5 и Gowin
  **core-only OOC** — measured, Xilinx/Tang board/ASIC — unknown.
- Generic cells, AIG и CMOS-proxy — **не** LUT, не µm² и не fmax.
- Hosted `.dub` — функциональный гейт, **не** native MONSYS OS boot.
- Hybrid Verilator — быстрый pre-screen, не cycle-accurate и не media signoff.
- Board-level fmax/bitstream/monitor/SD/keyboard не заявляются без платы.

## Архитектурная карта

| Слой | Канонический документ | Примечание |
|---|---|---|
| ISA | [`isa.md`](isa.md) | регистры, форматы, 80 кодов, stack/extracode |
| System | [`architecture.md`](architecture.md) | слои/контракты, boot, профили, карта памяти, схемы |
| Microarchitecture | [`microarchitecture.md`](microarchitecture.md) | IF/ID/EX/MEM-WB, hazard, FPU, CPI, история конвейера |
| SoC / bus / MMU / extracodes | [`soc.md`](soc.md) | official top, память/IRQ/DMA, extracode ABI, paging/swap |
| Storage | `storage.md` [planned] → [`dub-loader.md`](dub-loader.md) | SD/FAT, `.JOB`, барабаны/диски/ленты; пока in-flight loader |
| Boot / MONSYS | `boot.md` [planned] → [`monsys.md`](monsys.md) | меню → COSY drum → MONSYS → транслятор; evidence — [`menu-boot-proof.md`](menu-boot-proof.md) |
| Video / UI | `video.md` [planned] → [`video-text.md`](video-text.md) | текст 80×30/128×48, страницы, VGA; in-flight |
| Input | `input.md` [planned] → [`keyboard-input.md`](keyboard-input.md) | PS/2, UART-терминал, 3 клавиши; in-flight |
| Debug | `debug.md` [planned] → [`menu-ui-design.md`](menu-ui-design.md) | E67 watch/E75 intercept + DEBUG/МЕМ UI; in-flight |
| Boards | [`boards.md`](boards.md) | Tang 60K/138K, A200T, Zynq: матрица, пины, MIN/FULL, VGA/HDMI/PS-2, bring-up |
| Verification | [`verification.md`](verification.md) | регресс, CDC, P&R, Verilator, multi-job, RTL/export |
| C#-покрытие | [csharp-coverage.md](csharp-coverage.md) | какие .dub исполняет C#-референс: 162/194 OK при 100M, причины TOOL_ERROR/LIMIT |
| Performance | [`performance.md`](performance.md) | area/fmax, 60K/138K бюджеты, backlog, DSP, print/media, economics; сведены hold/fanout/timing-gate/packer/boardtop |
| Roadmap | [`roadmap.md`](roadmap.md) | 13 фаз, gates, MIN/FULL, critical path, quality backlog; ADR/audit/cleanup/deferred dispatcher (§15–§17) |
| Frequencies | [`roadmap-frequency.md`](roadmap-frequency.md) | 25/33/50/66 МГц: канон — 50 МГц + `pix_en`; конвейер, память, vendor PLL/DSP, ворота |
| Education | [`edu/README.md`](edu/README.md) | студенческое руководство, лабы, quick reference |
| Diagrams | [`diagrams/README.md`](diagrams/README.md) | SVG/PNG, генерация, дизайн-система |
| Publications | [`papers/paper-fpga-besm6.md`](papers/paper-fpga-besm6.md), [`papers/paper-fpga-besm6-response.md`](papers/paper-fpga-besm6-response.md), [`papers/paper-besm6-chip.md`](papers/paper-besm6-chip.md), [`papers/paper-fpga-besm6-peer-review.md`](papers/paper-fpga-besm6-peer-review.md) | препринты и рецензия; не архитектурные документы |

`[planned]` — слой ещё не выделен в отдельный файл; ссылка ведёт на временный
in-flight документ. После его слияния `[planned]` заменяется на прямой адрес, а
старый файл удаляется.

### Поддерживающие документы

Они не являются отдельными архитектурными слоями и не должны разрастаться:

- [`status.md`](status.md) — генерируемый снимок статуса из [`status.json`](status.json);
  не редактировать вручную, править JSON и запускать `tools/docs_status.py --write`.
- [`verification.md`](verification.md) §0 — бывший `status.md`, живой снимок
  доказательств.
- [`release-checklist.md`](release-checklist.md) — единственная приёмка R0:
  PASS/FAIL/NOT CHECKED по гейтам, SHA артефактов и открытые пункты; не
  дублирует `performance.md`/`boards.md`. R1-MATH и R1-FAST — отдельные
  релизы.
- [`build-profiles.md`](build-profiles.md) — профили сборки (core, soc,
  r0-138k, r0-138k-vga, r0-138k-32k, full-138k, sim-fast, sim-rtl), команды и
  шаблон evidence manifest; фиксирует, что каждый профиль **не** доказывает.
- [`repo-inventory.md`](repo-inventory.md) — датированный снимок worktree,
  веток, незакоммиченных файлов и артефактов вне Git; правила, что нельзя
  удалять автоматически.
- [`rtl-layers.md`](rtl-layers.md) — карта RTL по 8 слоям
  (common/cpu/soc/services/storage/video/input/platform), правила зависимостей
  и волны миграции A–G; перенос выполнен, корневые фасады удалены
  (89 `.sv` и 94 `.svh`-фрагмента).
- [`verification.md`](verification.md) §5.2 — hybrid C++ media через DPI
  (бывший `hybrid-media-dpi.md`); ограниченная hosted-регрессия `.dub` и её
  воспроизводимый скрипт — [`hybrid-dub-regression.md`](hybrid-dub-regression.md).
- [`menu-boot-proof.md`](menu-boot-proof.md) — simulation proof меню → drum 1 →
  SoC-stub; evidence к `boot.md` (временно остаётся до Wave 2).
- [`pult.md`](pult.md) — пульт БЭСМ-6: ТР1–ТР7, запаянная программа 9,
  точные слова ПЗУ, последовательность загрузки DD, риск 32/35 зон и точки
  интеграции (panel mux, native I/O drum DMA, старт `1000`).
- [`tang138k-clocking.md`](tang138k-clocking.md) — SoC/pixel делители Tang 138K,
  порядок 8,33 → 16,67 → 20 (PLL) → 25/33 МГц, UART/SD/RTC-делители и
  рекомендуемый первый bitstream (8,33 МГц); плюс 32K-вариант
  (`besm6_tang138k_full_8m33_32k_top`, `MEM_PROFILE=0`) — реальная машина
  32768 слов, эксперимент по routing/fmax; supporting к `boards.md` §2.1.
- [`ddr3-integration.md`](ddr3-integration.md) — протокол app-интерфейса
  Gowin DDR3, адаптер 48-битное слово ↔ 256-битный beat (8-байтные слоты,
  маски, beat-кэш), карта 1 МиБ региона 128K, вендорные шаги и bring-up gate;
  проверен только адаптер с поведенческой моделью, не железо.
- [`os-dubna-dd-source-map.md`](os-dubna-dd-source-map.md) — карта исходников
  диспетчера DD (`besmdisp/*.dd*`): блок контекста `M33/M32/M27`, save/restore,
  `TASKSAV`, `WAIT/LPWAIT/OPENWAIT`; привязка к адресам трасс по
  последовательностям инструкций (адресной карты нет). Read-only справочник.
- [`performance.md`](performance.md) §«Сведённые P&R/аналитические отчёты» —
  hold на `clk_pix`, fan-out, тайминговый гейт, готовность packer и board-top
  (бывшие `hold-109-analysis`, `fanout-report`, `timing-gate`,
  `packer-readiness`, `boardtop-readiness`); не является fit/bitstream/closure.
- [`tangconsole-138k-pinout.md`](tangconsole-138k-pinout.md) — публичный
  pinout-ресёрч Sipeed для Dock/Console 138K: точные HDMI/RGB666-LCD balls,
  PMOD/Console UNKNOWN, proposed `tang138k_dock_rgb666_lcd.cst`; не fit.
- [`pipe-if-redirect-analysis.md`](pipe-if-redirect-analysis.md) — карта
  комбинационного пути `if_redirect` → `besm6_pipe_if` → `u_fetch_fifo`
  push/pop/PC, сравнение с branch-decision конусом, разбор flag-forwarding и
  ranked options; **анализ**, не STA/fmax. Рекомендация: fetch-работы
  припаркованы, пока лимитер — `besm6_media`.
- [`diagrams/DESIGN.md`](diagrams/DESIGN.md) — правила схем.

## Порядок чтения

### Студент

1. [`edu/README.md`](edu/README.md) — включение, меню, клавиши, страницы,
   восьмеричный формат, `M0..M15`, АЦПУ-128.
2. [`edu/quick-reference.md`](edu/quick-reference.md) — шпаргалка.
3. [`edu/lab1.md`](edu/lab1.md) — первая лаба.
4. [`isa.md`](isa.md) — справочник команд (по мере необходимости).
5. [`architecture.md`](architecture.md) §2 и §5 — как загружается `.dub` и как
   читать схему.

### RTL-контрибьютор

1. [`architecture.md`](architecture.md) — границы слоёв и инварианты.
2. [`isa.md`](isa.md) — архитектурный контракт.
3. [`microarchitecture.md`](microarchitecture.md) — стадии, hazard, FPU, CPI.
4. [`soc.md`](soc.md) — top, bus/MMU/IRQ/DMA, extracodes, paging.
5. [`verification.md`](verification.md) — как проверять (13/13, lockstep,
   directed, CDC, P&R).
6. [`boards.md`](boards.md) — если меняется board top/CST.
7. [`performance.md`](performance.md) — бюджеты и цена изменения.
8. [`roadmap.md`](roadmap.md) §5 и §15–§17 — что делать дальше, ADR-лог и
   почему приняты текущие решения.

### Ревьюер

1. [`release-checklist.md`](release-checklist.md) — таблица гейтов R0 и что
   остаётся NOT CHECKED.
2. [`verification.md`](verification.md) §0 — текущая матрица evidence.
3. [`verification.md`](verification.md) — чем именно доказано.
4. [`architecture.md`](architecture.md) — соответствие слоёв и non-claims.
5. [`boards.md`](boards.md) — board-level результаты и границы.
6. [`performance.md`](performance.md) — area/fmax и что не измерено.
7. [`roadmap.md`](roadmap.md) §5 и §12–§14 — 13 фаз, DoD, gates, остаток.
8. [`roadmap.md`](roadmap.md) §15–§17 — audit/cleanup и отложенные решения.
9. [`papers/`](papers/paper-fpga-besm6.md) — публикации (не источник текущего
   статуса).

## Правила документации

- **Один слой — один документ.** Целевой набор — ровно **14** канонических
  `.md` в корне `docs/` (см. карту); `edu/`, `diagrams/`, `papers/` — подпапки
  вне этого счёта. Новый per-milestone отчёт не создаётся; он сливается в
  канонический документ, а старый файл удаляется.
  Исключение — [`release-checklist.md`](release-checklist.md): это
  единственный документ приёмки R0 (гейты и evidence), а не архитектурный
  слой; он не разрастается в per-milestone отчёты.
- **Wave 1:** 9 канонических root-документов + in-flight документы, которые
  ещё не слиты. **Wave 2** создаёт `storage.md`/`boot.md`/`video.md`/`input.md`/
  `debug.md` и удаляет in-flight, после чего root-документов ровно 14.
- Каждый merged-документ заканчивается списком **Sources merged** с именами
  старых файлов.
- Любая цифра имеет метку verified/measured/estimate/projection/not claimed.
  Нельзя смешивать generic cells, LUT, µm² и fmax.
- Нельзя складывать block-level scopes (core, SD store, video core, video/UI
  integration) — это разные netlist-границы.
- Плановые документы помечены `[planned]` и временно ссылаются на in-flight
  файл; после слияния ссылка обновляется.
- In-flight документы (`video-text.md`, `tang-video-ui.md`, `vga-board.md`,
  `menu-ui-design.md`, `keyboard-input.md`, `monsys.md`, `dub-loader.md`,
  `edu/**`) не редактируются параллельными агентами.
  `menu-boot-proof.md` временно остаётся как boot-evidence для Wave 2; он не
  входит в финальные 14 и будет слит в `boot.md`.
