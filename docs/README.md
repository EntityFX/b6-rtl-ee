# Документация

- `official-top.md` — единственный официальный SoC top и список validation/legacy slices.
- `memory-map.md` — контракт памяти, MMU-карты, boot ROM, media, MMIO, IRQ и DMA.
- `model-vs-hardware.md` — synthesizable RTL vs functional/hosted модели vs simulation-only.
- `soc-blocks.md` — инвентарь блоков, статус интеграции и gate-план.
- `effort-forecast.md` — оценка оставшегося effort по RTL/SoC и допущения.
- `systemverilog-export.md` — состав RTL, фазы, запуск и границы проверки.
- `extracode-rtl-contract.md` — контракт CPU ↔ внешние сервисы.
- `monsys-bootstrap.md` — что делает C#-загрузчик MONSYS и что нужно RTL.
- `kr1554-qualification-tracker.md` — состояние квалификации КР1554.
- `dmips.md` — методика и результаты Dhrystone/DMIPS на RTL.
- `example-regression.md` — результаты NUMBER=10 и всех `.dub` на `75864fb`, с границами и блокерами.

Старые gate-планы и архивные прогнозы удалены; текущая оценка ограничена
рукописным RTL/SoC и не включает физическую сборку.
