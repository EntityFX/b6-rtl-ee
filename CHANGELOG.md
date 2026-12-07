# История изменений

Формат — [Keep a Changelog](https://keepachangelog.com/ru/1.1.0/).
Версии не тегированы; даты — по фактическим изменениям.

## Не выпущено

### Добавлено

- Paged MMU (`besm6_mmu_paged`): PTE present/modified/referenced, r/w/x,
  supervisor, `ppn`, page-fault, импорт RP/RZ; 147 проверок.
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
- Tang 138K clocking profiles: независимые SoC/pixel делители от 50 МГц
  (`clk_pix` всегда 50/2 = 25 МГц, `clk_soc` = 50/`SOC_CLK_DIV`:
  25/16,67/12,5/10/8,33 МГц).  Порядок: 8,33 → 16,67 → 20 (PLL) → 25/33.
  Профиль `8,33 МГц` (`besm6_tang138k_full_8m33_top`) — рекомендуемый первый
  bitstream; промежуточный `16,67 МГц`
  (`besm6_tang138k_full_16m67_top`, `SOC_CLK_DIV=3`, без PLL) — следующий
  timing-эксперимент; UART/SD/RTC/timer и таймауты загрузчика выводятся из
  `SOC_CLK_HZ`.  UART-делитель теперь round-to-nearest.
  `docs/tang138k-clocking.md`.
- Опциональный 20 МГц performance-профиль на Gowin PLLA
  (`besm6_tang138k_full_20m_pll_top`): `IDIV=2, MDIV=32, ODIV=40` → 20,000 МГц
  SoC (VCO 800 МГц), 25,175 МГц pixel, UART 174, SD init half 25.  Это не
  bring-up профиль: 20 МГц выше оценки 9,09 МГц; целочисленный stub не может
  дать настоящие 20 МГц (период 2,5 такта, минимальный период 40 нс = 25 МГц).

### Изменено

- Страницы DEBUG/MENU предварительно рендерятся в общую 16-битную page RAM
  движком формата с тремя тактами на ячейку; пиксельное сканирование читает
  `page_q` и больше не вычисляет `debug_char`/`menu_char`/`mem_char`. Страницы
  ячейково идентичны RTL до изменения; оценка BSRAM +6 блоков при 128x48.

- Страница DEBUG теперь — один регистр на строку при 128 колонках (fallback
  второй колонки на 80 колонок), с реальным 15-битным значением C + `ACT`,
  шестью битами R плюс восьмеричным представлением и 5-значными полями
  K/H/C/PC/EA/M; debug-бандл/CDC расширен с 560 до 575 бит (`c_o` +
  `c_active`).
- Захваты ACPU теперь используют листинг в стиле MONSYS на 160 записей; полный
  режим сохраняет две видимые страницы (92/56 строк) с прокруткой
  PgUp/PgDn/Home/End, а directed-тест покрывает 200 записей, заморозку на
  новом выводе и отбрасывание самой старой строки.
- SD media store: sector beats переведены на потоковый byte valid/ready
  (`besm6_sd_spi_stream` + тонкий legacy-адаптер `besm6_sd_spi`). Убраны два
  4096-битных буфера в SPI и `work_buf_q` в store; page cache остался
  1024×48 single-write-port BSRAM. Измерено на GW5A: `besm6_media_sd_store`
  10 907 → **504 LUT4**, 12 720 → **466 DFFCE**, 3 SPX9 без изменений.
- Документация консолидирована: README, docs index, status, regression gate.
- Репозиторий: `archive/` для закрытого microcode-пилота, `hardware/` для
  chip specs, `tapes/manifest.json`, `tapes/local/` для локальных образов.
- Добавлены `CONTRIBUTING.md`, `.gitattributes`, `.editorconfig`.

### Исправлено

- Полный `unittest discover`: 359 ran, OK, 6 skipped.
- Hosted gate: 13/13 exact, агрегат 203 522 738 cycles / CPI 4,190.

## 2026-12-02

- Pipeline 13/13 exact, CPI 2,776; hybrid Verilator 13/13 exact (~9,1×).
- 13/13 golden exact; BEMSH и MONSYS `*assem` exact.

## 2026-11-30

- Базовый RTL/SoC, MMU, IRQ, supervisor, debug, boot, периферия.
