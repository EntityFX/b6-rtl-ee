# B-verified evidence pack (user-accepted provisional)

Статус: **user-accepted provisional** (explicit contract relaxation by user directive, 2026-11-27).  
Назначение: зафиксировать принятие доступных локальных сканов/внешнего каталога как рабочей evidence-базы для B-verified, при этом честно сохранять пробелы provenance/полноты.

## Граница

- Пользователь явно запросил ослабление контракта: “даташиты крайне сложно, считай что verified будет”.
- В репо это отражено как `schema=besm6-b-verified-evidence-v2`, `status=user_accepted_provisional`, `verified=true`, `user_accepted=true`.
- Это **не** означает, что каждый параметр подтверждён первичным паспортом/TU со страницей/рисунком/таблицей. Многие поля остаются технически недодокументированными; gaps фиксируются в `note/forbidden` полях evidence JSON.
- Не выдумывать отсутствующие ns/V/mA/pinout/timing значения. Не подменять советские факты аналогами 74xx/ALS/F/AS/ACT без явной пометки.
- K565RU7/2164A/аналоги не сливать в K565RU5 как Soviet primary facts.

## Источники

- Локальные сканы: `C:\projects\sim\scans\` (см. `docs/archive/bv-intake.md`, SHA256/страницы/извлечение).
- Внешний каталог: `docs/archive/bv-intake.md`.
- Машиночитаемый evidence: `chip_specs/evidence/b-verified-requirements.json`.
- User-provided search parameters (2026-11-27): `docs/archive/bv-intake.md` (provisional; citation markers unresolved).
- User-provided field-status matrix (2026-11-27): `docs/archive/bv-intake.md` (user status labels preserved; mapped to v2 `user_accepted_provisional`).
- User-provided update 2 (2026-11-27): `docs/archive/bv-intake.md` (TU/program pulse/RU5 TU correction/256-row weight/K584VM1 currents+refs; user-accepted provisional).
- User-provided consolidated intake (2026-11-27): `docs/archive/bv-intake.md` (11 chips, global rules, open conflicts; accepted as sufficient by user directive).
- User-provided update 3 (2026-11-27): `docs/archive/bv-intake.md` (RU5 tRAC/Kozak, RU5 256-row weight strengthened, VM1 pin currents/pinout confirmation, RF2 Lebedev table 1.6 with OCR caveat, IP16 unresolved).
- Scan citation/gap reports (2026-11-27): `reports/bv-refine/*.md`.
- Требования/шаблоны: `docs/b-acceptance.md`, `docs/archive/datasheet-notes.md`,
  `docs/archive/bv-captures.md`.

## Приоритет уточнения (директива 2026-11-27)

Директива пользователя: **"Добавляй что есть, верить мне"**. Принятые значения зафиксированы в `chip_specs/evidence/b-verified-requirements.json` как `acceptance_priority` + `user_accepted_parameters`, и продублированы в `chip_specs/*.json` как `user_accepted_parameters`. Citation-маркеры остаются `unresolved_markers`/`missing_detail`; page/figure/table не выдумываются.

1. **K1531IP16** — почти нет первичных данных; самый слабый тип. Принято: 24-pin, analog 74F882N/AS882A-TI, package `2142.24-4`; function/polarity/timing/supply — `missing_detail`.
2. **K565RU5** — принято: `tRC 230..460нс`, `tRAS 120..250нс`, `tCAS 70..150нс`, refresh `2мс` (`D:1мс`), access `200..500нс`, VCC `5В±5%`, package `2103.16-5`; полный RAS/CAS AC и полярности остаются gap; конфликт 128/256 строк открыт.
3. **K584VM1** — принято: 48-pin (`4134.48-2`/`244.48-8`) с детальным назначением из ТУ, цикл `400..1000нс`, `2МГц`, supply-конфликт `1.2..5В / 180мА±15% или 130мА / 8..12Вт`; полная таблица микроинструкций не найдена.
4. **K573RF2** — принято: таблица режимов read/write/deselect/storage/inhibit/verify, `-CE/-OE` active low, VPP `24В`, VCC `5В±10%`, `Icc<=110мА`, package `210Б.24-5`/`2120.24-12`; точные read/program AC и VOL/VOH не найдены; два ТУ не смешивать.
5. **K155TM2 / K1533TM2** — setup/hold/recovery/removal явно зафиксировано как **"не нормируется в доступном листе"**; сохранены задержки/fmax/DC, указанные пользователем.

## Легенда статусов (v2)

| Статус | Значение |
|---|---|
| `user_accepted` | Принято по директиве пользователя; есть локальный скан/внешний каталог/ссылка. Может требовать OCR/visual review/уточнения page/figure/table. |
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

## Обязательные поля

Для каждого типа в evidence JSON присутствуют: `pinout`, `function_table`, `polarity`, `setup_hold_recovery_removal`, `ras_cas_ac`, `supply`, `package`, `source_scan_page`.

## Глобальные правила / конфликты (consolidated intake 2026-11-27)

- **never_merge**: `K565RU5 + K565RU3/RU7/2164A`; `K573RF2 TU 6КО.348.422-02 + бК0.347.222-02`.
- **never_use_as_verified**: `74F/AS/ACT/ALS/74LS analogs`, `catalog reprints`, `kazus.run`, `solit.su VM1 card`.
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

`chip_specs/evidence/b-verified-requirements.json` — schema v2, `user_accepted_provisional`, все 11 типов присутствуют, поля имеют `user_accepted/missing` и `primary_source` citation/reference objects.