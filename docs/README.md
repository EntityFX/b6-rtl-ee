# Документация

- `official-top.md` — единственный официальный SoC top и список validation/legacy slices.
- `memory-map.md` — контракт памяти, MMU-карты, boot ROM, media, MMIO, IRQ и DMA.
- `model-vs-hardware.md` — synthesizable RTL vs functional/hosted модели vs simulation-only.
- `soc-blocks.md` — инвентарь блоков, статус интеграции и gate-план.
- `effort-forecast.md` — оценка оставшегося effort по RTL/SoC и допущения.
- `rtl-100-plan.md` — Definition of Done, gate'ы и план до 100% RTL.
- `systemverilog-export.md` — состав RTL, фазы, запуск и границы проверки.
- `extracode-rtl-contract.md` — контракт CPU ↔ внешние сервисы.
- `monsys-bootstrap.md` — что делает C#-загрузчик MONSYS и что нужно RTL.
- `native-monsys-blocker.md` — точный внешний blocker native MONSYS и необходимые reference changes.
- `kr1554-qualification-tracker.md` — состояние квалификации КР1554.
- `dmips.md` — методика и результаты Dhrystone/DMIPS на RTL.
- `example-regression.md` — актуальные/исторические результаты NUMBER=10 и `.dub`, включая BEMSH, с границами и блокерами.
- `dub-regression.md` — воспроизводимый runner для всех `.dub` и формат evidence-таблицы.
- `rtl-quality-backlog.md` — lint/width/quality audit и приоритеты до synthesizable release.

Старые gate-планы и архивные прогнозы удалены; текущая оценка ограничена
рукописным RTL/SoC и не включает физическую сборку.
