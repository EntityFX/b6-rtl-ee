# Changelog

Формат — [Keep a Changelog](https://keepachangelog.com/ru/1.1.0/).
Версии не тегированы; даты — по фактическим изменениям.

## Unreleased

### Added

- Paged MMU (`besm6_mmu_paged`): PTE present/modified/referenced, r/w/x,
  supervisor, `ppn`, page-fault, RP/RZ import; 147 checks.
- FPGA-профили A200T, Zynq-7020, Tang 138K: 32/64/128K, SD media, paged MMU
  (opt-in), общий параметризуемый memory/SD-слой.
- SD SPI (`besm6_sd_spi`) и media-store (`besm6_media_sd_store`):
  6 байт/слово, page = 12 секторов, E70 sector = 3 сектора.
- Архитектурные схемы: SoC, paging, процессор, три платы (SVG + PNG,
  ELK-ортогональная трассировка).
- `docs/status.md` — матрица verified/measured/estimate/not claimed.
- ECP5-85F post-route timing: 7,65 МГц baseline; 18,37 МГц с 2-stage FPU;
  fetch-FIFO retime — 21,65 МГц (ветка).
- Sky130 HD mapped area: 88 609 cells / 2 960 FF / 0,507 мм².

### Changed

- Документация консолидирована: README, docs index, status, regression gate.
- Репозиторий: `archive/` для закрытого microcode-пилота, `hardware/` для
  chip specs, `tapes/manifest.json`, `tapes/local/` для локальных образов.
- Добавлены `CONTRIBUTING.md`, `.gitattributes`, `.editorconfig`.

### Fixed

- Полный `unittest discover`: 359 ran, OK, 6 skipped.
- Hosted gate: 13/13 exact, агрегат 203 522 738 cycles / CPI 4,190.

## 2026-12-02

- Pipeline 13/13 exact, CPI 2,776; hybrid Verilator 13/13 exact (~9,1×).
- 13/13 golden exact; BEMSH и MONSYS `*assem` exact.

## 2026-11-30

- Базовый RTL/SoC, MMU, IRQ, supervisor, debug, boot, периферия.
