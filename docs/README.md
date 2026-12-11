# Документация BESM-6-FPGA

**Дата: 2026-12-11.** Единственный индекс документации. Проект — RTL-реализация
БЭСМ-6 на FPGA: точная ISA, hosted/диагностический стенд, профили MIN (Tang 60K)
и FULL (Tang 138K), VGA/PS-2/SD.

> Набор намеренно сокращён: исторические отчёты, препринты, учебные материалы и
> сгенерированные P&R-логи удалены из рабочего дерева (доступны в истории git).
> Правило: один слой = один документ; новый per-milestone отчёт не создаётся.

## С чего начать

1. [`verification.md`](verification.md) §0 — живой снимок: что доказано, чем.
2. [`architecture.md`](architecture.md) — слои, boot dataflow, профили, карта памяти.
3. [`boot.md`](boot.md) — процесс загрузки ОС/задачи (hosted / меню→MONSYS / native).
4. [`release-checklist.md`](release-checklist.md) — приёмка R0 и открытые NOT CHECKED.

## Канонические слои

| Слой | Документ | Примечание |
|---|---|---|
| ISA | [`isa.md`](isa.md) | регистры, форматы, 80 кодов, stack/extracode |
| System | [`architecture.md`](architecture.md) | слои/контракты, boot, профили, память |
| Microarchitecture | [`microarchitecture.md`](microarchitecture.md) | IF/ID/EX/MEM-WB, hazard, FPU, CPI |
| SoC / bus / MMU / extracodes | [`soc.md`](soc.md) | топ, память/IRQ/DMA, extracode ABI |
| Storage | [`dub-loader.md`](dub-loader.md) | SD/FAT, `.JOB`, барабаны/диски |
| Boot / MONSYS | [`boot.md`](boot.md) | меню → drum1 → MONSYS → job |
| Video / UI | [`video-text.md`](video-text.md) | текст 80×30/128×48, страницы, VGA |
| Input | [`keyboard-input.md`](keyboard-input.md) | PS/2, UART-терминал, 3 клавиши |
| Debug | [`menu-ui-design.md`](menu-ui-design.md) | E67 watch/E75 intercept, DEBUG/МЕМ UI |
| Boards | [`boards.md`](boards.md) | Tang 60K/138K, A200T, Zynq, MIN/FULL |
| Verification | [`verification.md`](verification.md) | регресс, CDC, P&R, Verilator, RTL |
| Performance | [`performance.md`](performance.md) | area/fmax, бюджеты, DSP, экономика |
| Roadmap | [`roadmap.md`](roadmap.md) | 13 фаз, gates, critical path, ADR |
| Frequencies | [`roadmap-frequency.md`](roadmap-frequency.md) | 25/33/50/66 МГц, канон 50 МГц |

## Загрузка ОС «Дубна» / MONSYS

- [`boot.md`](boot.md) — процесс и доказательства (единственный вход в слой Boot).
- [`os-dubna-boot-plan.md`](os-dubna-boot-plan.md) — нативный запуск: `M0..M6`, MMU, `002/033/032`, пульт.
- [`os-dubna-native-soc.md`](os-dubna-native-soc.md) — нативный SoC и L1-стенд.
- [`monsys.md`](monsys.md) — hosted bootstrap MONSYS.
- [`menu-boot-proof.md`](menu-boot-proof.md) — evidence меню → drum1 → SoC-stub.
- [`hybrid-dub-regression.md`](hybrid-dub-regression.md) — hosted `.dub` регрессия (13/13).
- [`os-dubna-dd-source-map.md`](os-dubna-dd-source-map.md) — карта исходников диспетчера DD.
- [`osdubna-images.md`](osdubna-images.md) — образы ОС Дубна и их раскладка.
- [`pult.md`](pult.md) — пульт БЭСМ-6, ТР1–ТР7, программа 9.
- [`native-io.md`](native-io.md) — нативные `032/033` устройства.
- [`native-mmu-integration.md`](native-mmu-integration.md) — интеграция MMU.
- [`mmu-rp.md`](mmu-rp.md) — РП/РЗ, адресация, защита, свёртка.

## Поддерживающие

- [`status.md`](status.md) — генерируемый снимок из `status.json` (руками не править).
- [`release-checklist.md`](release-checklist.md) — единственная приёмка R0.
- [`build-profiles.md`](build-profiles.md) — профили сборки и команды.
- [`repo-inventory.md`](repo-inventory.md) — снимок worktree/веток/артефактов.
- [`rtl-layers.md`](rtl-layers.md) — карта RTL по 8 слоям и правила зависимостей.
- [`csharp-coverage.md`](csharp-coverage.md) — какие `.dub` исполняет C#-референс.
- [`diagrams/DESIGN.md`](diagrams/DESIGN.md) — правила схем.

## Легенда доказательств

| Уровень | Значение |
|---|---|
| **verified** | exact-симуляция / lockstep / formal safety |
| **measured** | вывод конкретного инструмента на указанной цели |
| **estimate** | оценка/арифметика без измерения |
| **projection** | арифметика из измеренных чисел, не fit |
| **not claimed** | не заявляется (нет EDA/платы/кремния) |

Правила: `verified=false`, `hardwareOsBootProven=false`; generic cells/AIG/CMOS —
не LUT/µm²/fmax; hosted `.dub` — функциональный гейт, не native OS; hybrid
Verilator — pre-screen, не cycle-accurate; board-level fmax/bitstream не заявляются.
