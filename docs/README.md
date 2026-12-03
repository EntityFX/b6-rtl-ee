# Документация

Канонический набор после консолидации. Исторические per-milestone отчёты
слиты в `pipeline.md`; старые имена файлов заменены.

- `soc.md` — официальный SoC top, карта памяти/MMU/boot/media/MMIO/IRQ/DMA и
  инвентарь блоков.
- `architecture-diagrams.md` — общая схема SoC и board-профилей A200T/Zynq/Tang
  (PNG + Mermaid-исходники).
- `rtl-status.md` — границы RTL/моделей, export/elaboration, synthesis
  readiness, lint и KR1554.
- `pipeline.md` — план, история M1–M4b2c, FPU retimed и 13/13 evidence.
- `microarchitecture.md` — стадии, hazard/forwarding, FPU, память/шина/MMU,
  supervisor/IRQ/debug и измеренные CPI/area.
- `paging-swap.md` — историческая подкачка/выкачка, модель `besm6.net`,
  page-fault/PTE/RP-RZ и SD-свопинг.
- `fpga-profiles.md` — A200T/Zynq-7020/Tang 138K, общий memory/SD/paging слой,
  32/64/128K и границы доказанного.
- `isa.md` — полный ISA reference: регистры, форматы, все 80 кодов,
  stack/extracode и эффекты на состояние.
- `verilator.md` — full-RTL hierarchical Verilator и история blocker'а.
- `hybrid-media-dpi.md` — hybrid C++ media через DPI, `--hybrid-exe`, caveats.
- `roadmap.md` — Definition of Done, effort, quality backlog и следующий этап
  оптимизации.
- `monsys.md` — hosted MONSYS bootstrap и точный native OS boot blocker.
- `regression.md` — 13 `.dub`, golden/pipeline/hybrid таблицы, BEMSH,
  Dhrystone, `dub_regression.py` и DMIPS-границы.
- `extracode.md` — контракт CPU ↔ сервисы, разбиение экстракодов и
  C-active/`c_active` naming.
- `chip-economics.md` — платы, ASIC-процесс, транзисторный бюджет и 33 МГц.
- `paper-besm6-chip.md` — препринт.

## Правила

- `verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.
- Generic cells и AIG — не LUT, не µm² и не fmax.
- Hybrid — быстрый pre-screen, не full-RTL media signoff и не cycle-accurate.
- Native MONSYS OS boot — вне scope; физического ленточного контроллера нет.
