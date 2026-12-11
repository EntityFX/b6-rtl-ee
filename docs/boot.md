# Загрузка ОС «Дубна» и MONSYS: процесс и доказательства

Статус: канонический документ слоя **Boot**. Дата: **2026-12-11**. Заменяет
`[planned]`-указатель `boot.md` из [`README.md`](README.md). Описывает **сам
процесс** загрузки ОС/задачи на трёх путях и что каждый путь доказывает.
Детальная проработка нативного запуска — в
[`os-dubna-boot-plan.md`](os-dubna-boot-plan.md); нативный SoC/L1-стенд — в
[`os-dubna-native-soc.md`](os-dubna-native-soc.md); меню/загрузчик SD — в
[`dub-loader.md`](dub-loader.md).

> **Граница доказательств:** `hardwareOsBootProven=false`, `verified=false`.
> Здесь нет платы, битстрима, P&R, тайминга и native OS boot, кроме явно
> помеченного. «Hosted»-прогон — функциональный гейт, **не** native MONSYS OS
> boot.

## 1. Три пути загрузки

| Путь | Что запускается | Доказательство | Что **не** доказывает |
|---|---|---|---|
| **Hosted `.dub`** | RTL CPU + DPI-media (C++), сверка с C# | 13/13 `.dub` PASS — [`hybrid-dub-regression.md`](hybrid-dub-regression.md) | native OS, media signoff, тайминг |
| **Меню → MONSYS** | SD/FAT меню → барабан 1 → boot ROM → реальный MONSYS | `assem` = точный STOP `ret=880206 K=1002` (`prove_menu_job_run`) | Pascal/файловые job (§4), native OS |
| **Нативный OS Dubna** | гостевой DD/MS на нашем CPU с `002/033/032` | first integration + L1 harness (`tb_besm6_os_boot`) | до `!!!` пока не доходит (§5, план) |

## 2. Процесс загрузки (hosted / меню → MONSYS)

1. **`.dub` — текст, не образ.** Хостовый COSY-энкодер
   [`tools/dub_loader_image.py`](../tools/dub_loader_image.py) пакует строки в
   KOI-7/COSY и выдаёт 6-байтные слова job (little-endian для media SD).
   Сверено побайтно с C#-эталоном.
2. **SD/FAT-карта.** MBR (тип `0x06/0x0C`) + FAT16/32 только для чтения;
   файл `NAME.JOB` — упакованный job; сырая карта media начинается с
   `BASE_SECTOR`. Раскладка — [`dub-loader.md`](dub-loader.md) §2.
3. **RTL-меню.** `besm6_fat_dir_reader` сканирует корень, `besm6_dub_menu`
   показывает записи по UART (F1/F2/F3 — выбор, Enter — загрузка, R — перескан),
   `besm6_fat_file_stream` читает файл, `besm6_job_image_loader` пишет слова в
   media-барабан 1 по `0x008000`.
4. **Передача.** `besm6_media_sd_store` сбрасывает грязные страницы, затем
   реинициализируется; после `menu_done_o` внешний media-порт слова направлен в
   хранилище, и SoC читает оттуда барабан 1.
5. **Boot ROM.** [`sv/rtl/soc/besm6_boot_rom.sv`](../sv/rtl/soc/besm6_boot_rom.sv)
   кладёт **12 слов загрузчика** в `0o2010` (1032) и **9 слов таблицы** в
   `0o3000` (1536), выставляет `K=1032`, `H=0`. Эти 21 слово **точно совпадают**
   с C#-образом `initial-memory` (проверено: ненулевые слова только в
   `1032..1043` и `1536..1544`, значения идентичны).
6. **MONSYS.** `tapes/monsys.9` монтируется как **диск 24** (unit 24); монитор
   читает job с барабана 1, компилирует/исполняет и печатает через `*64`.
   Диск 24 и стартовая память **байт-в-байт равны** C#-фикстуре
   (sha `e26a2036…`), как и первые слова job-барабана.
7. **Стоп.** Сравниваются `reason`, `K/H/A/Y/R/C`, 32K-память и поток `*64` с
   C#-эталоном.

### Раскладка media (слова)

| База слова | Слова | Содержимое |
|---|---:|---|
| `0x000000 + unit*32768` | 24×32768 | барабаны 0..23; **барабан 1 = job** |
| `0x0C0000` | 294912 | диск 24 = **MONSYS** (`monsys.9`) |
| `0x0C0000 + 294912*n` | 294912 | тома (slot n) |
| `0x198000` | 294912 | записываемый physIo-клон диска 24 |

Байтовый порядок media на SD — **6-байтные слова little-endian**
(`ST_ACCESS` кладёт `page_buf[off]` в `rdata[7:0]`); SIMH/`.bin` — big-endian,
хост-инструмент меняет порядок.

## 3. Устройства и сервисы (hosted vs меню)

- В hosted-профиле (`profile_hosted_i=1`) device-экстракоды (`E50..E77`,
  `E70` диск/барабан, `E71` терминал, `E64`/`*64` печать) уходят на **гостевой
  вектор**; их исполняет сам MONSYS. `native_hw_service_mask_i` включает
  аппаратный сервис отдельных устройств.
- **DPI-модель** (`besm6_media_dpi` + `hybrid/media_dpi.cpp`) — полное
  хранилище барабанов/дисков **и** файловый сервис (TapeMountService).
- **`besm6_media_mem_sim`** (menu-TB) — плоская media-память; файловый сервис
  E57 — это stub под `+FILE_CATALOG` (см. §4).
- Штатная последовательность подачи job: `.dub` текст → COSY → барабан 1;
  `*LIBRARY:22` и прочие директивы MONSYS разбирает сам.

## 4. Известные дефекты и исправления

- **`NONTEXT CARD` при menu → MONSYS — ИСПРАВЛЕНО (2026-12-11, коммит `99a41a8`).**
  `besm6_media_sd_store` в `ST_IDLE` повторно принимал **удержанный** запрос в
  такт импульса `rd_ready`, защёлкивая **предыдущий** адрес. Каждое чтение
  барабана 1 отдавало слово со сдвигом на одно (`got = job[addr-1]`), из-за
  чего сдвигалась вся текстовая карта → MONSYS печатал `NONTEXT CARD` и
  останавливался (`HALT ret=76271`). Фикс: приём нового запроса только при
  `!rd_ready_q && !wr_ready_q`. После фикса чтения выровнены, а `assem`
  доходит до **точного** STOP `ret=880206 K=1002`. Регрессии: `prove_menu_boot`
  5/5, `test_besm6_media_sd_store`/`test_besm6_sd_loader` — PASS.
- **Page-cache передача media — открыто.** Гонка передачи page-cache
  `besm6_media_sd_store` (см. `dub-loader.md` §7); интеграционный стенд ограничен
  сектором 0 загруженной страницы.
- **Dhrystone/Pascal в menu-TB — заблокировано моделью устройств.** После
  исправления карты dhrystone (`*pascal`) грузит Pascal-компилятор через
  **E57 (`0o057`, tape/files)**, который в hosted-профиле обслуживает **софт
  MONSYS**, а не SoC-файловый сервис (`file_req` не поднимается). Упрощённой
  `besm6_media_mem_sim` не хватает полной семантики устройств — её даёт только
  DPI/hosted-модель. Поэтому dhrystone **печатается через hosted** (совпадает с
  C#), а «через меню-TB» требует порта полной device-модели (см. §5).

## 5. Нативный OS Dubna (трек L5)

Полная последовательность нативного старта (`1000`) и контрольные точки
`M0..M6` (первый баннер, `!!!`, дата, `T`, `A1P`) описаны в
[`os-dubna-boot-plan.md`](os-dubna-boot-plan.md). Там же — требования к MMU
(`РП`/`РЗ`, физическая выборка supervisor, `бит 16`, ошибки `0500`), `002`,
`033`/`032` (EXT32), ГРП/ПРП, таймер 300 Гц, пульт/ТР1–7 и программа 9,
128K-память.

Текущая реализация нативного SoC/стенда — [`os-dubna-native-soc.md`](os-dubna-native-soc.md)
(`besm6_native_soc_top`, `tb_besm6_os_boot`, `tests/test_besm6_os_boot.py`,
`tools/native_monsys_proof.py`). Статус: **first integration + first honest
boot run**, до `!!!` пока не доведено; `hardwareOsBootProven=false`.

## 6. Как запускать

```powershell
# Меню → MONSYS (быстро, Verilator)
pwsh -NoProfile -File verilator/menu/build_menu_job.ps1   # один раз
python -X utf8 tools/prove_menu_job_run.py --job examples/assem.dub `
  --out "$env:TEMP\opencode\job-assem" `
  --verilator-exe "$env:TEMP\opencode\vmenu-job\Vtb_besm6_menu_job_run.exe"

# Меню → SoC-stub (Icarus-эталон или Verilator)
python -X utf8 tools/prove_menu_boot.py all `
  --verilator-exe "$env:TEMP\opencode\vmenu-boot\Vtb_besm6_menu_boot.exe" `
  --out "$env:TEMP\opencode\menu-boot"

# Hosted .dub ↔ C#
python -X utf8 tools/dub_regression.py --directory examples `
  --hybrid-exe verilator/hybrid/dist/Vbesm6_machine_tb.exe --out "$env:TEMP\opencode\hosted"

# Нативный MONSYS (Icarus, медленно; raw .dub)
python -X utf8 tools/native_monsys_proof.py --job examples/assem.dub `
  --output "$env:TEMP\opencode\native-assem" --no-reference
```

## 7. Что относится к слою

- **Sources merged:** `boot.md` (planned → this), `menu-boot-proof.md` (evidence),
  `monsys.md` (hosted bootstrap), и связка с `dub-loader.md` (storage loader).
- **Связанные документы:** [`os-dubna-boot-plan.md`](os-dubna-boot-plan.md),
  [`os-dubna-native-soc.md`](os-dubna-native-soc.md),
  [`os-dubna-dd-source-map.md`](os-dubna-dd-source-map.md),
  [`pult.md`](pult.md), [`native-io.md`](native-io.md),
  [`hybrid-dub-regression.md`](hybrid-dub-regression.md).
- **Не заявляется:** плата, P&R, fmax, битстрим, native OS boot, реальная SD.
