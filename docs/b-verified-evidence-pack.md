# B-verified evidence pack (user-accepted provisional)

Статус: **user-accepted provisional** (explicit contract relaxation by user directive, 2026-11-27).  
Назначение: зафиксировать принятие доступных локальных сканов/внешнего каталога как рабочей evidence-базы для B-verified, при этом честно сохранять пробелы provenance/полноты.

**Обновление 29.11.2026:** КР1554ЛА3 добавлен отдельной карточкой со статусом
ровно **`provisional-secondary`**. Принятие 2026-11-27 на него
**не распространяется**: КР1554ЛА3 не является `user_accepted`, не имеет
первичного ТУ/паспорта и не помечается `verified`. `timingStatus="unknown"`,
временного закрытия нет, `verified=false`, `hardwareOsBootProven=false`.
Готовность остаётся **38.4% → 38.4%** (29.11.2026).

## Граница

- Пользователь явно запросил ослабление контракта: “даташиты крайне сложно, считай что verified будет”.
- В репо это отражено как `schema=besm6-b-verified-evidence-v2`, `status=user_accepted_provisional`, `verified=true`, `user_accepted=true` — и относится только к 11 типам этой схемы. КР1554ЛА3 в неё не входит и остаётся `verified=false`.
- Это **не** означает, что каждый параметр подтверждён первичным паспортом/TU со страницей/рисунком/таблицей. Многие поля остаются технически недодокументированными; gaps фиксируются в `note/forbidden` полях evidence JSON.
- Не выдумывать отсутствующие ns/V/mA/pinout/timing значения. Не подменять советские факты аналогами 74xx/ALS/F/AS/ACT без явной пометки.
- K565RU7/2164A/аналоги не сливать в K565RU5 как Soviet primary facts.

## Источники

- Машиночитаемый evidence и принятые пользователем параметры:
  `chip_specs/evidence/b-verified-requirements.json`, а также карточки
  `chip_specs/*.json`.
- Первичные и пользовательские материалы (локальные сканы
  `C:\projects\sim\scans\`, внешний каталог, search parameters, field-status
  matrix, update 2, consolidated intake и update 3 от 27.11.2026) были
  сведены в этот JSON; подробные intake/capture/даташит-заметки удалены при
  чистке 29.11.2026. Citation-маркеры остаются `unresolved_markers`/
  `missing_detail`; page/figure/table не выдумываются.
- Исторические scan citation/gap reports: `reports/bv-refine/*.md`
  (артефакты, не исходники).
- Требования/шаблоны: `docs/b-acceptance.md`, `chip_specs/README.md`.
- КР1554 (provisional-secondary, 29.11.2026): `chip_specs/kr1554la3.json`,
  `chips/specs/kr1554la3.md`, `chips/specs/kr1554-series.md`; [Bitran
  каталог](https://bitran.ru/documentation/mikroskhemy/kr1554la3/),
  [hosted datasheet-style PDF](https://bitran.ru/upload/iblock/881/oa3syrr8mdso4djbbjtml5gcwvc1p4c4.pdf),
  [eandc каталог](https://eandc.ru/catalog/kr1554la3/),
  [texnic.ru](https://www.texnic.ru/data/ims1554/),
  [qrz.ru](https://lib.qrz.ru/book/export/html/5476),
  [riostat.ru](https://riostat.ru/spravochnik/ttl_2-6.php). Первичный
  TU/manufacturer passport не найден.

## Приоритет уточнения (директива 2026-11-27)

Директива пользователя: **"Добавляй что есть, верить мне"**. Принятые значения зафиксированы в `chip_specs/evidence/b-verified-requirements.json` как `acceptance_priority` + `user_accepted_parameters`, и продублированы в `chip_specs/*.json` как `user_accepted_parameters`. Citation-маркеры остаются `unresolved_markers`/`missing_detail`; page/figure/table не выдумываются.

1. **K1531IP16** — почти нет первичных данных; самый слабый тип. Принято: 24-pin, analog 74F882N/AS882A-TI, package `2142.24-4`; function/polarity/timing/supply — `missing_detail`.
2. **K565RU5** — принято: `tRC 230..460нс`, `tRAS 120..250нс`, `tCAS 70..150нс`, refresh `2мс` (`D:1мс`), access `200..500нс`, VCC `5В±5%`, package `2103.16-5`; полный RAS/CAS AC и полярности остаются gap; конфликт 128/256 строк открыт.
3. **K584VM1** — принято: 48-pin (`4134.48-2`/`244.48-8`) с детальным назначением из ТУ, цикл `400..1000нс`, `2МГц`, supply-конфликт `1.2..5В / 180мА±15% или 130мА / 8..12Вт`; полная таблица микроинструкций не найдена.
4. **K573RF2** — принято: таблица режимов read/write/deselect/storage/inhibit/verify, `-CE/-OE` active low, VPP `24В`, VCC `5В±10%`, `Icc<=110мА`, package `210Б.24-5`/`2120.24-12`; точные read/program AC и VOL/VOH не найдены; два ТУ не смешивать.
5. **K155TM2 / K1533TM2** — setup/hold/recovery/removal явно зафиксировано как **"не нормируется в доступном листе"**; сохранены задержки/fmax/DC, указанные пользователем.

## КР1554ЛА3: provisional-secondary (29.11.2026)

Статус ровно **`provisional-secondary`**. Первичный ТУ/manufacturer passport
**не найден**; `timingStatus="unknown"`, нет timing closure, нет pinout-
верификации. Запись не входит в `user_accepted_parameters` схемы v2 и не даёт
оснований для `verified=true` или `hardwareOsBootProven=true`.

### Secondary факты, которые можно использовать с оговоркой

- Серия КР1554: КМОП, 2–6 В; нормирование 3.3 В ±0.3 В и 5 В ±10 %;
  −45..+85 °C; DIP 14/16/20; V+ на старшем выводе, GND на выводе с номером
  половины корпуса. Подтверждение правила V+/GND и выходного драйва —
  [qrz.ru](https://lib.qrz.ru/book/export/html/5476) и
  [riostat.ru](https://riostat.ru/spravochnik/ttl_2-6.php).
- КР1554ЛА3: 4 независимых 2-входовых И-НЕ; корпус 201.14-1,
  ТУ АДБК.431200.005-01ТУ, 74AC00-аналог — [eandc](https://eandc.ru/catalog/kr1554la3/);
  прикреплённый PDF только изображение, OCR/визуальная сверка не выполнена.
- [Bitran каталог](https://bitran.ru/documentation/mikroskhemy/kr1554la3/) и
  [hosted PDF](https://bitran.ru/upload/iblock/881/oa3syrr8mdso4djbbjtml5gcwvc1p4c4.pdf):
  входы — 1, 2, 4, 5, 9, 10, 12, 13; выходы — 3, 6, 8, 11; GND — 7; V+ — 14.
  Расшифровка имен сигналов конкретных вентилей ненадёжна: **не заявлять
  проверенные per-gate names**.
- Те же secondary-условия из hosted PDF (не паспорт, не переносятся в timing):
  питание 5 В ±10 %; VIL ≤ 1.65 В и VIH ≥ 3.85 В при Cn=50 пФ / Up=5.5 В;
  VOL ≤ 0.32 В и VOH ≥ 4.86 В при Iout=−24 mA **как напечатано** (полярность
  требует проверки оригинальным сканом); Ipot ≤ 4 мкА при 5.5 В; Cin=4.5 пФ;
  Cn ≤ 500 пФ; tpd ≤ 6.5 нс (включение) и ≤ 8 нс (выключение) при
  Cn=50 пФ / Up=4.5 В.
- [texnic.ru](https://www.texnic.ru/data/ims1554/) сообщает 8.5 нс без условий.
  Конфликт с условными 6.5/8 нс **не объединяется**; ни одно число не считается
  паспортным.
- Другие типы КР1554 перечислены только вторично, точные pinout не найдены:
  КР1554ТЛ2 = 74AC14, 6 инвертирующих триггеров Шмитта, 2102.14-1,
  ТУ АДБК.431200.005ТУ; КР1554КП2 = 74AC153, корпуса 402.16-32 / 5119.16-А,
  ТУ АЕЯР.431200.182-11ТУ; КР1554ИР40 = 74AC533, 20 выводов,
  ТУ АЕЯР.431200.182-14ТУ, fmax 60 MHz (secondary); КР1554ИР41 = 74AC534,
  20 выводов, тот же ТУ, fmax 100 MHz (secondary).

### Запрещённая интерпретация

Не помечать КР1554ЛА3 как `user_accepted`, `verified` или passport-подтверждённый
корпус; не изобретать недостающие pinout/timing/power; не подставлять
74AC00-аналог как советский primary факт. Готовность не повышается:
**38.4% → 38.4%**, дата **29.11.2026**.

## Легенда статусов (v2)

| Статус | Значение |
|---|---|
| `user_accepted` | Принято по директиве пользователя; есть локальный скан/внешний каталог/ссылка. Может требовать OCR/visual review/уточнения page/figure/table. |
| `provisional-secondary` | Вторичные/каталожные сведения, пригодные только для функционального учёта. Не `user_accepted`, не паспорт, не `verified`. Тайминги остаются `unknown`. |
| `missing` | Нет принятого evidence даже в user-accepted режиме. |

## Покрытие типов

| Type | Local scan | Status | Главные gaps |
|---|---|---|---|
| K155LA3 | `scans/k155la3.pdf` | user_accepted | provenance/catalog-sheet; explicit truth table/measurement conditions need review |
| K1533IP3 | none | user_accepted | no local scan; external reference sheet; timing/analog conflict |
| K1533IP4 | none | user_accepted | no local scan; carry equations/polarity secondary/analog conflict |
| K1531IP3 | `scans/kr1531ip3.pdf` | user_accepted | image-only scan, OCR/manual review required |
| K1531IP4 | none | user_accepted | no Soviet primary; analog-derived acceptance |
| K1531IP16 | none | user_accepted | no Soviet primary; analog/catalog-derived acceptance |
| K565RU5 | `scans/k565ru5.pdf` | user_accepted | full RAS/CAS AC missing; K565RU7 not merged |
| K573RF2 | `scans/k573rf2.pdf` | user_accepted | strong TU candidate; mode table/polarity/program timing need visual citation refinement |
| K584VM1 | `scans/k584vm1.pdf` | user_accepted | image-heavy/partial; pinout/microinstruction/AC incomplete |
| K155TM2 | `scans/k155tm2.pdf` | user_accepted | setup/hold/recovery/removal absent in sheet |
| K1533TM2 | `scans/kr1533tm2.pdf` | user_accepted | setup/hold/recovery/removal/fmax absent in sheet |
| KR1554LA3 | none (secondary catalog/PDF only) | **provisional-secondary** | no primary TU/passport; pin/polarity per-gate names unreliable; conditional electrical/timing figures only; conflict 6.5/8 ns vs 8.5 ns; not user_accepted |

## Обязательные поля

Для каждого типа в evidence JSON присутствуют: `pinout`, `function_table`, `polarity`, `setup_hold_recovery_removal`, `ras_cas_ac`, `supply`, `package`, `source_scan_page`.

## Глобальные правила / конфликты (consolidated intake 2026-11-27)

- **never_merge**: `K565RU5 + K565RU3/RU7/2164A`; `K573RF2 TU 6КО.348.422-02 + бК0.347.222-02`.
- **never_use_as_verified**: `74F/AS/ACT/ALS/74LS analogs`, `catalog reprints`, `kazus.run`, `solit.su VM1 card`, `KR1554LA3 provisional-secondary` (до первичного ТУ/паспорта и проверки pinout/timing); не помечать его и как `user_accepted`.
- **RU5_ROWS**: 256 (Lebedev, twice) vs 128 (2164A/ZX practice) — конфликт сохранён; policy: keep both, RAS-only x256 covers both.
- **IP3_1533_ANALOG**: ALS181 (4 sources) vs LS181 (1993 ref) — conflict documented, do not resolve.
- **IP4_1533_ANALOG**: ALS182 (4 sources) vs S182 (1993 ref; S182=K531IP4) — conflict documented.
- **ALS74A_FMAX**: National 34 MHz vs TI 70 MHz — conservative 34 with both refs.

## Запрещённые действия

- Не добавлять выдуманные числовые параметры там, где scan/catalog не даёт значения.
- Не помечать analog/cross-type данные как Soviet primary факт.
- Не удалять конфликтные заметки (RU5 128/256 rows, K1533 ALS/LS/S, ALS74A fmax conflict, K573RF2 TU variants).
- При дальнейшем уточнении — улучшать цитаты `file+page+figure/table`, не ослабляя честность заметок.

## Machine-readable companion

`chip_specs/evidence/b-verified-requirements.json` — schema v2,
`user_accepted_provisional`, все 11 типов присутствуют, поля имеют
`user_accepted/missing` и `primary_source` citation/reference objects.
КР1554ЛА3 **не входит** в это принятие: его запись лежит в
`chip_specs/kr1554la3.json` как `provisional-secondary` и не меняет
`verified=false` / `hardwareOsBootProven=false`.