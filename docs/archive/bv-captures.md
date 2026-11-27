# Архив B-verified: capture-отчёты и шаблон захвата

Консолидация 28.11.2026. Исходные тексты сохранены без изменений; ссылки внутри перенаправлены в этот файл.

Объединённые документы (расширение `.md` в списке опущено, чтобы исторические ссылки не переписывались):
- `bv-capture-k1531`
- `bv-capture-k1533`
- `bv-capture-k155la3`
- `bv-capture-k565ru5`
- `bv-capture-k573rf2-k584vm1`
- `bv-capture-tm2-dff`
- `wave12-b-verified-source-capture`

---

## Источник: bv-capture-k1531

# Wave 13 / Owner C — B-verified capture package: K1531IP3 / K1531IP4 / K1531IP16

Status: **capture-package / B-verified blocked**, not verified-claim.  
Scope: `K1531IP3`, `K1531IP4`, `K1531IP16` (critical-path F-series).  
Artifact boundary: this document only; no code, tests, reports, or `chip_specs/*` changes.

## 1. Boundary and hard rules

- B-verified is **blocked** for all three types until a primary Soviet/Russian passport, TU, manufacturer full datasheet, or equivalent primary document is obtained and field-level extraction is completed with page/figure/table citations.
- Secondary catalogs, summaries, encyclopedias, forum posts, C# reference behavior, and analog-family documents are **not** primary evidence.
- **Explicit prohibition:** do not transfer 74F/AS/ACT/ALS/Fast/Advanced Schottky/FACT data as verified Soviet facts for K1531IP3/IP4/IP16. This includes pinout, function/opcode tables, carry polarity, timing, V/I levels, fanout, package variant details, and any numeric ns/V/mA values.
- Do not invent missing values. Do not fill gaps with "plausible" estimates. Do not promote `confidence`/`status` to verified.
- `ras_cas_ac` is not applicable to these non-DRAM devices; do not assert RAS/CAS/AC parameters.

Inputs reviewed:
- `docs/b-verified-evidence-pack.md`
- `docs/archive/bv-captures.md`
- `chip_specs/evidence/b-verified-requirements.json`
- `chip_specs/k1531ip3.json`
- `chip_specs/k1531ip4.json`
- `chip_specs/k1531ip16.json`

## 2. Required B-verified fields

Per `chip_specs/evidence/b-verified-requirements.json` required fields:

| Field | Capture requirement | Primary artifact |
|---|---|---|
| `pinout` | Pin numbers, signal names, directions, VCC/GND/NC, package orientation. | Pin configuration/top-view figure or pin table with page. |
| `function_table` | Complete operation/truth/carry equation table as printed in primary source. | Function/operation table, equation table, or equivalent figure. |
| `polarity` | Active-high/low, inversion bubbles/overbars, carry/generate/propagate polarity, A=B polarity. | Pinout symbols + function/timing tables/diagrams where polarity is stated. |
| `setup_hold_recovery_removal` | Setup/hold/recovery/removal/min pulse/clock width/fmax constraints if applicable; if combinational, primary must support timing-contract statement. | Timing requirements/AC characteristics/timing diagram pages. |
| `ras_cas_ac` | Not applicable for non-DRAM. Capture only as N/A after primary review; no RAS/CAS AC claims. | N/A by device class; do not assert DRAM AC. |
| `supply` | VCC range/nominal, VIH/VIL/VOH/VOL, IIH/IIL/IOH/IOL/Icc, test/load conditions as present. | Recommended operating conditions/DC electrical characteristics tables. |
| `package` | DIP type, pin count, package drawing/code/TU variant/marking as present. | Package/mechanical/ordering/title page. |
| `source_scan_page` | Repo-local scan/PDF/photo path or stable URL plus page/figure/table for every extracted field. | Readable scan with visible page/table/figure identifiers. |

## 3. Capture storage and citation convention

Store primary captures under:

```text
chip_specs/evidence/primary/<type_id>/
```

Naming convention (from wave12 template):

```text
<type_id>__<doc_id>__p<page>__<kind>__<detail>.<ext>
```

- `<type_id>`: `k1531ip3`, `k1531ip4`, `k1531ip16`
- `<doc_id>`: stable ASCII id, e.g. `tu-bk0.347...`, `passport-<maker>-<year>`, `datasheet-<maker>-<part>`
- `<kind>`: `pinout`, `function-table`, `timing-table`, `timing-diagram`, `dc-table`, `package`, `cover`, `fullpage`, `photo`
- `<ext>`: `pdf`, `png`, `jpg`, `tif`, `webp`

Citation format:

```text
doc_id=<doc_id>; title=<title/TU/passport>; file=<repo-relative path or URL>; page=<page>; figure=<figure or ->; table=<table or ->; field=<evidence-field>; notes=<short note>
```

No field may be promoted without a page/figure/table citation. A whole-document link without field location is insufficient.

## 4. Current evidence snapshot (as-is, non-verified)

| Type | Spec confidence | B-verified | pinout | function_table | polarity | setup/hold/recovery/removal | ras_cas_ac | supply | package | source_scan_page |
|---|---|---|---|---|---|---|---|---|---|---|
| K1531IP3 | secondary | blocked | missing | missing | blocked | blocked | blocked (N/A, no DRAM AC) | secondary_only | secondary_only | missing |
| K1531IP4 | secondary | blocked | missing | secondary_only | blocked | blocked | blocked (N/A, no DRAM AC) | missing | secondary_only | missing |
| K1531IP16 | provisional | blocked | missing | missing | missing | blocked | blocked (N/A, no DRAM AC) | missing | secondary_only | missing |

Statuses above mirror `chip_specs/evidence/b-verified-requirements.json`; they are evidence statuses, not verified chip parameters.

## 5. Per-type capture cards

### 5.1 K1531IP3 (`chip_specs/k1531ip3.json`, 74F181 class, DIP24)

**Current spec facts (secondary/provisional, not B-verified):**
- Package declared as DIP24, `pinout_status=unverified`; `pins` empty.
- Function table unknown; carry mode unverified; analog class 74F181.
- Secondary timing/electrical fragments present in spec: tPD DI->F 10-14 ns, DI->CRG/CRP 8-8.5 ns, SEn->F 9.5-11.5 ns, A=B 13.5 ns; VCC 5.0 V nominal; IIL(SEn) <= -2.4 mA; Icc <= 65 mA. Load conditions and most DC levels/currents/fanout missing.
- Sources are secondary PDF/summary links; no primary scan/page evidence.

**Required primary capture:**

| Evidence field | What to capture | Suggested kind/detail | Blockers / forbidden |
|---|---|---|---|
| `pinout` | Full 24-pin DIP pin configuration: A0-A3/B0-B3/S0-S3/M/Cn/F0-F3/A=B/P/G/Cn+4 or actual Soviet naming as printed, VCC/GND/NC. | `pinout__dip24` | Missing. Do not reconstruct from 74F181 pinout. |
| `function_table` | Complete ALU function table: S/M/Cn select encoding, arithmetic/logic modes, active-high/low data conventions as stated, outputs/carry behavior. | `function-table__alu-ops` | Missing. Do not import 74F181/74S181/74ALS181 table as Soviet verified fact. |
| `polarity` | Active levels for carry, generate/propagate, A=B, control/data polarity conventions. | `pinout__dip24`, `function-table__alu-ops`, `timing-diagram__*` | Blocked. No primary polarity confirmation. |
| `setup_hold_recovery_removal` | Any timing constraints if primary defines them; otherwise explicit primary statement/absence handling per review. | `timing-table__propagation`, `timing-diagram__paths` | Blocked. Do not assert constraints from analog timing. |
| `ras_cas_ac` | N/A for non-DRAM. | - | Blocked as DRAM AC claim; do not assert. |
| `supply` | Full DC/electrical: VIH/VIL/VOH/VOL/IOH/IOL/IIH/IIL/Icc, input load/fanout, test conditions. Existing secondary numbers are not enough. | `dc-table__electrical` | Secondary-only. Do not promote existing secondary ns/mA values to verified. |
| `package` | DIP24 package drawing/code/TU variant (239.24-1 mentioned secondarily; confirm primary). | `package__dip24`, `cover__*` | Secondary-only. Do not claim verified package/TU. |
| `source_scan_page` | Readable scan/photo/PDF page for every extracted field. | `fullpage__*` plus field crops | Missing. No primary scan/page in evidence. |

**K1531IP3 key blockers:** missing primary pinout; missing primary function table/opcodes; carry/control polarity unconfirmed; supply only secondary fragments; no primary scan/page.

### 5.2 K1531IP4 (`chip_specs/k1531ip4.json`, 74F182 class, DIP16)

**Current spec facts (secondary/analog-only, not B-verified):**
- Package declared as DIP16, `pinout_status=analog-only`; `pins` empty.
- Function table marked `74F182-equations`; carry mode `74F182-analog`; analog class 74F182.
- Delay has `propagation_ns.typ=5.0` from 74F182 analog; no Soviet electrical/fanout data; load conditions null.
- Sources explicitly state 74F182 analog datasheets and "Soviet KR1531IP4 document not found".

**Required primary capture:**

| Evidence field | What to capture | Suggested kind/detail | Blockers / forbidden |
|---|---|---|---|
| `pinout` | Full 16-pin DIP pin configuration: P0-P3/G0-G3/Cn/Cn+x/Cn+y/Cn+z/P/G or actual Soviet naming, VCC/GND/NC. | `pinout__dip16` | Missing. Do not use 74F182 pin map as verified Soviet pinout. |
| `function_table` | Primary CLA equations/function table and carry output definitions exactly as printed. | `function-table__cla` | Secondary-only by class/analog equations. Do not claim primary-verified CLA equations for KR1531IP4. |
| `polarity` | Active levels/inversions for /P,/G,Cn,Cn+x/y/z,P,G as printed in primary. | `function-table__cla`, `pinout__dip16` | Blocked. No primary Soviet polarity confirmation. |
| `setup_hold_recovery_removal` | Timing constraints if any; combinational timing contract only from primary. | `timing-table__carry-paths` | Blocked. Do not assert from 74F182. |
| `ras_cas_ac` | N/A for non-DRAM. | - | Blocked as DRAM AC claim; do not assert. |
| `supply` | Soviet DC electrical contract: VIH/VIL/VOH/VOL/IIH/IIL/IOH/IOL/Icc, fanout/input load, test conditions. | `dc-table__electrical` | Missing. Do not copy 74F182 IOH/IOL/fanout/supply/timing as verified Soviet data. |
| `package` | DIP16 package drawing/code/TU variant. | `package__dip16`, `cover__*` | Secondary-only. Do not claim verified package/TU. |
| `source_scan_page` | Readable primary Soviet document page for every extracted field. | `fullpage__*` plus field crops | Missing. Soviet primary document not found. |

**K1531IP4 key blockers:** no Soviet primary document; missing primary pinout; CLA equations/polarity only analog-class; supply/electrical missing; no primary scan/page.

### 5.3 K1531IP16 (`chip_specs/k1531ip16.json`, 74F882 class, DIP24, provisional)

**Current spec facts (provisional/class-only, not B-verified):**
- Package declared as DIP24, `pinout_status=unknown`; `pins` empty.
- Function table unknown; carry mode unknown; analog class 74F882.
- No timing, no electrical, no VCC, no fanout values; delays/constraints/electrical mostly null.
- Sources state class only (74F882, 24-pin package 2142.24-4) and "no Soviet or primary KR1531IP16 document found". Notes explicitly forbid AS882/ACT11882 estimates.

**Required primary capture:**

| Evidence field | What to capture | Suggested kind/detail | Blockers / forbidden |
|---|---|---|---|
| `pinout` | Full 24-pin pin configuration and signal assignment. | `pinout__24pin` | Missing. Do not infer from 74F882/AS882/ACT11882. |
| `function_table` | Complete carry/lookahead/group function table/behavior as printed in primary. | `function-table__carry` | Missing. Do not claim function/carry grouping from analog family. |
| `polarity` | Active levels/inversions for all control/carry/group signals. | `pinout__24pin`, `function-table__carry` | Missing. No primary polarity evidence. |
| `setup_hold_recovery_removal` | Any timing constraints/timing contract in primary. | `timing-table__propagation` | Blocked. No primary timing contract; do not estimate. |
| `ras_cas_ac` | N/A for non-DRAM. | - | Blocked as DRAM AC claim; do not assert. |
| `supply` | VCC, VIH/VIL/VOH/VOL, IOH/IOL/IIH/IIL/Icc, fanout/load conditions. | `dc-table__electrical` | Missing. Do not use analog electrical data. |
| `package` | 24-pin package drawing/code/TU variant (2142.24-4 mentioned secondarily; confirm primary). | `package__24pin`, `cover__*` | Secondary-only. Do not claim verified package/TU. |
| `source_scan_page` | Readable primary scan/page for every extracted field. | `fullpage__*` plus field crops | Missing. No Soviet/primary document found. |

**K1531IP16 key blockers:** no primary/Soviet document; pinout/function/polarity/supply/timing all missing or unconfirmed; package only secondary class mention; no scan/page.

## 6. Scan-page capture checklist

For each type, obtain and store readable scans before any status promotion:

- [ ] Cover/title/TU page showing part designation, manufacturer/association, document id/year, and package variant where present.
- [ ] Pin configuration figure/table page.
- [ ] Function/operation/carry equation table page.
- [ ] DC electrical characteristics / recommended operating conditions page.
- [ ] AC/timing/propagation characteristics and timing diagram pages (if present).
- [ ] Package mechanical drawing/ordering/package code page.
- [ ] For every extracted field, record citation with `file`, `page`, `figure/table`, and `field`.

Minimum expected filenames (templates, create only when real primary scan exists):

```text
chip_specs/evidence/primary/k1531ip3/k1531ip3__<doc_id>__p<page>__pinout__dip24.<ext>
chip_specs/evidence/primary/k1531ip3/k1531ip3__<doc_id>__p<page>__function-table__alu-ops.<ext>
chip_specs/evidence/primary/k1531ip3/k1531ip3__<doc_id>__p<page>__dc-table__electrical.<ext>
chip_specs/evidence/primary/k1531ip3/k1531ip3__<doc_id>__p<page>__timing-table__propagation.<ext>
chip_specs/evidence/primary/k1531ip3/k1531ip3__<doc_id>__p<page>__package__dip24.<ext>

chip_specs/evidence/primary/k1531ip4/k1531ip4__<doc_id>__p<page>__pinout__dip16.<ext>
chip_specs/evidence/primary/k1531ip4/k1531ip4__<doc_id>__p<page>__function-table__cla.<ext>
chip_specs/evidence/primary/k1531ip4/k1531ip4__<doc_id>__p<page>__dc-table__electrical.<ext>
chip_specs/evidence/primary/k1531ip4/k1531ip4__<doc_id>__p<page>__timing-table__carry-paths.<ext>
chip_specs/evidence/primary/k1531ip4/k1531ip4__<doc_id>__p<page>__package__dip16.<ext>

chip_specs/evidence/primary/k1531ip16/k1531ip16__<doc_id>__p<page>__pinout__24pin.<ext>
chip_specs/evidence/primary/k1531ip16/k1531ip16__<doc_id>__p<page>__function-table__carry.<ext>
chip_specs/evidence/primary/k1531ip16/k1531ip16__<doc_id>__p<page>__dc-table__electrical.<ext>
chip_specs/evidence/primary/k1531ip16/k1531ip16__<doc_id>__p<page>__timing-table__propagation.<ext>
chip_specs/evidence/primary/k1531ip16/k1531ip16__<doc_id>__p<page>__package__24pin.<ext>
```

## 7. Forbidden claims (must remain until primary extraction + review)

- No `verified`/`primary` status for K1531IP3/IP4/IP16 or any of their required fields without primary page/figure/table citation.
- No 74F181/74F182/74F882/AS882/ACT11882/74AS/74ALS/74ACT/other analog-family pinout, function, polarity, timing, electrical, or package data presented as verified Soviet fact.
- No copying K1531IP4 `typ 5.0 ns` analog propagation or K1531IP3 secondary timing/electrical fragments into verified fields.
- No reconstructed pin maps, no inferred carry polarities, no guessed VIL/VIH/VOH/VOL/IOH/IOL/fanout, no guessed setup/hold/recovery/removal.
- No RAS/CAS/AC claims for these non-DRAM parts.
- No BOM/timing/netlist closure marked B-verified on the basis of this package.

## 8. Exit criteria for future B-verified promotion

A type may move out of blocked only when:

1. Primary passport/TU/datasheet scan is stored under `chip_specs/evidence/primary/<type_id>/` with readable pages.
2. Every required field has a citation with page and figure/table where applicable.
3. Extracted values are transcribed literally with units/conditions/speed grade/package variant.
4. `chip_specs/<id>.json`, `chip_specs/evidence/b-verified-requirements.json`, and `docs/b-verified-evidence-pack.md` are updated consistently.
5. Review confirms no secondary-only or analog-only gaps remain in required fields.
6. Relevant validation/tests pass after any future spec updates.

Until then, B-verified remains **blocked** for K1531IP3, K1531IP4, and K1531IP16.

---

## Источник: bv-capture-k1533

# BV Capture Package — K1533IP3 / K1533IP4 (Wave 13, Owner B)

Статус: **capture-template / evidence-pack only**, не verified-claim.  
B-verified: **blocked** для обоих типов. Этот документ не повышает статус до `verified`/`primary`.

## Граница

- Рабочая область: только `docs/archive/bv-captures.md`; код, тесты, отчёты, `chip_specs/*` не изменялись.
- Источники требований: `docs/b-verified-evidence-pack.md`, `docs/archive/bv-captures.md`, `chip_specs/evidence/b-verified-requirements.json`, `docs/b-acceptance.md`, `docs/json-schemas.md`.
- Текущее состояние spec: `chip_specs/k1533ip3.json` и `chip_specs/k1533ip4.json` — `confidence=secondary`; обязательные B-verified поля закрыты не полностью.
- Запреты: no invented data; no analogs as verified facts; no secondary/catalog/74xx numbers promoted to primary/verified; no B-verified closure while any required field is `missing`/`secondary_only`/`blocked`.

## Целевые типы

| ID | Part | Spec | Confidence | B-verified |
|---|---|---|---|---|
| `k1533ip3` | КР1533ИП3 | `chip_specs/k1533ip3.json` | `secondary` | `blocked` |
| `k1533ip4` | КР1533ИП4 | `chip_specs/k1533ip4.json` | `secondary` | `blocked` |

## Обязательные поля evidence

Поля по `chip_specs/evidence/b-verified-requirements.json`: `pinout`, `function_table`, `polarity`, `setup_hold_recovery_removal`, `ras_cas_ac`, `supply`, `package`, `source_scan_page`.

`ras_cas_ac` для не-DRAM К1533ИП3/ИП4 неприменим как DRAM AC contract; нельзя утверждать RAS/CAS/AC параметры. Статус остаётся `blocked` по vocab evidence-pack до явной primary фиксации неприменимости в рамках процесса review.

## Текущее состояние полей (из b-verified-requirements.json)

### K1533IP3

| Поле | Статус | Primary source | Текущее secondary evidence (не verified) | Запрещено утверждать |
|---|---|---|---|---|
| `pinout` | `secondary_only` | `null` | 24-pin pinout в spec, package 4118.24-1, ТУ бК0.347.364-03ТУ; pinout_status=secondary. | Verified pinout, verified netlist/BOM pin mapping. |
| `function_table` | **`blocked`** | `null` | 181-class/16 ops известны вторично; `function_table=unverified`, `carry_mode=unverified`; X/Y не подтверждены. | Verified ALU function table, opcodes S/M/Cn, выходы F/A=B/X/Y, carry behavior. |
| `polarity` | **`blocked`** | `null` | Active-low имена `/CRn`, `/CRn+4` есть в secondary pinout; carry/output/control polarity не подтверждена первично. | Verified carry/output/control polarity, active levels, polarity A=B/X/Y. |
| `setup_hold_recovery_removal` | `blocked` | `null` | Комбинаторный АЛУ; setup/hold не определены первично. | Verified setup/hold/recovery/removal timing contract; любые числовые оценки. |
| `ras_cas_ac` | `blocked` | `null` | Не DRAM. | Любые RAS/CAS/AC параметры. |
| `supply` | `secondary_only` | `null` | Secondary: VCC 5V nominal, VOH min 2.5V, VOL max 0.4V, IOL min -60/max -10 mA, IIH [20,60,80,100] uA, IIL min -1.0/max -0.2 mA, Icc typ 21/max 22 mA; IOH/VIH/VIL/fanout null. | Verified electrical/power, verified DC contract, закрытие отсутствующих полей оценками. |
| `package` | `secondary_only` | `null` | DIP24 4118.24-1; ТУ вариант требует primary paper check (бК0.347.364-03ТУ vs 6К0.348.806-03ТУ по note spec). | Verified package/TU variant/procurement data. |
| `source_scan_page` | `missing` | `null` | Нет primary scan/page reference в evidence-pack. | Любая пометка K1533IP3 field как primary/verified без primary scan/page. |

### K1533IP4

| Поле | Статус | Primary source | Текущее secondary evidence (не verified) | Запрещено утверждать |
|---|---|---|---|---|
| `pinout` | `secondary_only` | `null` | 16-pin pinout в spec, package 402.16-32, ТУ бК0.347.364-09ТУ; pinout_status=secondary. | Verified pinout, verified netlist/BOM pin mapping. |
| `function_table` | `secondary_only` | `null` | CLA equations в canonical 74x182 positive-logic form помечены `secondary-analog-equations`; Soviet primary table не извлечена. | Primary-verified CLA equations/function table, verified carry polarities/Cn+x/y/z behavior без primary table. |
| `polarity` | **`blocked`** | `null` | `/G` и carry names следуют из secondary/class; polarity не подтверждена primary table. | Verified polarity/active levels, verified /G/Cn+x/Cn+y/Cn+z/P polarity. |
| `setup_hold_recovery_removal` | `blocked` | `null` | Комбинаторная схема; setup/hold не определены первично. | Verified setup/hold/recovery/removal timing contract; любые числовые оценки. |
| `ras_cas_ac` | `blocked` | `null` | Не DRAM. | Любые RAS/CAS/AC параметры. |
| `supply` | `secondary_only` | `null` | Secondary: VCC 5V nominal, VOH min 2.5V, VOL max 0.4V, IO min -112/max -10 mA, IIH 20 uA, IIL -0.2 mA, Icc max 15 mA; IOH/VIH/VIL/fanout null. | Verified electrical/power, verified DC contract. |
| `package` | `secondary_only` | `null` | DIP16 402.16-32, ТУ бК0.347.364-09ТУ secondary. | Verified package/TU variant. |
| `source_scan_page` | `missing` | `null` | Нет primary scan/page reference в evidence-pack. | Любая пометка K1533IP4 field как primary/verified без primary scan/page. |

## Особо отмеченные блокеры (wave 13 focus)

1. **K1533IP3 `function_table` = blocked**: нет primary таблицы операций 181-class. Нельзя утверждать 16 операций, коды S0-S3, M, Cn, значения F0-F3/A=B/X/Y//CRn+4, арифметические/логические режимы.
2. **K1533IP3 `polarity` = blocked**: нет primary подтверждения полярности переносов и управляющих/выходных сигналов. Нельзя утверждать active levels/polarity для /CRn, /CRn+4, A=B, X, Y, F outputs beyond secondary naming.
3. **K1533IP4 `polarity` = blocked**: нет primary подтверждения полярности CLA выходов. Нельзя утверждать verified polarity/active levels для /G, Cn+x, Cn+y, Cn+z, P; нельзя подтверждать exact carry polarities из secondary-analog equations.
4. **Оба: `source_scan_page` = missing**: ни одно поле не имеет primary scan/page citation. Это блокирует любое повышение до primary/verified.
5. **Оба: B-verified blocked**: наличие secondary pinout/timing/electrical не снимает блокировку. Analog class (SN74ALS181/SN74ALS182) разрешён только как secondary class resolution; analog datasheets/74xx numbers не являются Soviet primary evidence.

## Capture scope: что нужно снять/извлечь

### K1533IP3 (DIP24, 181-class ALU)

| Capture | Required pages/figures/tables | kind/detail naming | Evidence fields |
|---|---|---|---|
| Pinout/package | Package top view/pin configuration; pin names/numbers; VCC/GND; NC; package drawing/code/TU variant. | `pinout__dip24`, `package__dip24` | `pinout`, `package`, `polarity`, `source_scan_page` |
| Function table | Full ALU operation table: S3-S0, M, Cn, arithmetic/logic modes, F outputs, carry/generate/propagate/equality behavior. | `function-table__alu-ops` | `function_table`, `polarity`, `source_scan_page` |
| Carry/polarity | Explicit active levels for /CRn, /CRn+4, A=B, X, Y; polarity conventions in table/diagram/title. | `function-table__alu-ops`, `timing-diagram__paths`, `fullpage__polarity-notes` | `polarity`, `function_table`, `source_scan_page` |
| AC/timing | Propagation delays by path (A/B/S/M/Cn -> F/P/G/Cn+4/A=B/X/Y as present), test/load conditions, units. | `timing-table__propagation`, `timing-diagram__paths` | `setup_hold_recovery_removal` (applicability/contract by primary), `source_scan_page` |
| DC/supply | DC electrical: VIH/VIL/VOH/VOL/IIH/IIL/IOH/IOL/Icc, conditions, absolute/recommended limits as present. | `dc-table__electrical` | `supply`, `source_scan_page` |

### K1533IP4 (DIP16, 182-class CLA)

| Capture | Required pages/figures/tables | kind/detail naming | Evidence fields |
|---|---|---|---|
| Pinout/package | Package top view/pin configuration; P0-P3,G0-G3,Cn,Cn+x/y/z,P,/G; VCC/GND; package drawing/code/TU. | `pinout__dip16`, `package__dip16` | `pinout`, `package`, `polarity`, `source_scan_page` |
| Function table | CLA truth/equation table or equivalent primary function description; carry generate/propagate/group outputs. | `function-table__cla` | `function_table`, `polarity`, `source_scan_page` |
| Carry/polarity | Explicit polarity of /G, Cn+x, Cn+y, Cn+z, P; active levels and logic convention. | `function-table__cla`, `timing-diagram__carry-paths` | `polarity`, `function_table`, `source_scan_page` |
| AC/timing | Propagation delays by path (Cn/P/G -> Cn+x/y/z/P,/G as present), load conditions. | `timing-table__carry-paths`, `timing-diagram__carry-paths` | `setup_hold_recovery_removal` (applicability/contract by primary), `source_scan_page` |
| DC/supply | DC electrical: VIH/VIL/VOH/VOL/IIH/IIL/IOH/IOL/IO/Icc, conditions. | `dc-table__electrical` | `supply`, `source_scan_page` |

## Scan/file naming convention

Store primary captures under `chip_specs/evidence/primary/<type_id>/` (not created by this capture doc; create only when primary evidence is obtained).

```text
<type_id>__<doc_id>__p<page>__<kind>__<detail>.<ext>
```

Examples (templates, not real files):

```text
chip_specs/evidence/primary/k1533ip3/k1533ip3__tu-bk0-347-364-03__p001__pinout__dip24.png
chip_specs/evidence/primary/k1533ip3/k1533ip3__tu-bk0-347-364-03__p002__function-table__alu-ops.png
chip_specs/evidence/primary/k1533ip3/k1533ip3__tu-bk0-347-364-03__p003__timing-table__propagation.png
chip_specs/evidence/primary/k1533ip3/k1533ip3__tu-bk0-347-364-03__p004__dc-table__electrical.png
chip_specs/evidence/primary/k1533ip4/k1533ip4__tu-bk0-347-364-09__p001__pinout__dip16.png
chip_specs/evidence/primary/k1533ip4/k1533ip4__tu-bk0-347-364-09__p002__function-table__cla.png
chip_specs/evidence/primary/k1533ip4/k1533ip4__tu-bk0-347-364-09__p003__timing-table__carry-paths.png
chip_specs/evidence/primary/k1533ip4/k1533ip4__tu-bk0-347-364-09__p004__dc-table__electrical.png
```

## Citation format (for future primary extraction)

```text
doc_id=<doc_id>; title=<паспорт/ТУ/даташит>; file=<repo-relative path or URL>; page=<page>; figure=<figure or ->; table=<table or ->; field=<evidence-field>; notes=<short note>
```

Rules:
- Citation must point to the exact page/figure/table where the field is extracted.
- Local repo-relative scan path is preferred; URL only as supplemental note.
- Do not cite secondary catalogs, analog datasheets, or 74xx family references as `primary_source`.
- No citation/page = no primary/verified promotion.

## Verification gate (do not mark verified until)

- [ ] Primary passport/TU/manufacturer datasheet scan obtained for each required field.
- [ ] Readable scan/page/figure/table stored with naming convention.
- [ ] Citation includes `doc_id`, `title`, `file`, `page`, `figure/table`, `field`.
- [ ] Values transcribed literally with units/conditions/variant; no analog/estimate fill.
- [ ] K1533IP3 `function_table` extracted from primary table, including S/M/Cn/F/carry semantics.
- [ ] K1533IP3 `polarity` extracted from primary notation/table/diagram.
- [ ] K1533IP4 `polarity` extracted from primary notation/table/diagram; carry polarities not inferred from secondary equations.
- [ ] `source_scan_page` filled with primary scan/page references in evidence JSON/spec during review.
- [ ] `chip_specs/evidence/b-verified-requirements.json` and `chip_specs/<id>.json` updated consistently in a separate change after review.
- [ ] Schema/validation/tests affected by type changes are green.

## Explicit non-actions

- No changes to `chip_specs/k1533ip3.json`, `chip_specs/k1533ip4.json`, or `chip_specs/evidence/b-verified-requirements.json`.
- No code/test/report/chip_spec edits.
- No invented ns/V/mA/pin/polarity/function values.
- No 74ALS181/74ALS182 or other analog data promoted as verified Soviet facts.
- No B-verified closure.

---

## Источник: bv-capture-k155la3

# B-verified capture package — K155LA3 (wave 13)

Статус: **capture-package / planning, not verified-claim**.  
Назначение: зафиксировать, какие первичные источники и доказательства нужны для снятия B-verified блокировки по `K155LA3`, без изменения runtime, S7, BOM generator, `chip_specs/*.json` и evidence JSON.

## Граница и запреты

- B-verified по `K155LA3` остаётся **blocked** до получения и ревью первичного источника.
- Разрешённые primary-источники для B-verified: заводской паспорт, ТУ, полный даташит производителя или эквивалентный первичный документ, достаточный для извлечения обязательных полей.
- Вторичные источники (eandc summary/PDF без подтверждённой primary-страницы извлечения в evidence-pack, каталоги, энциклопедии, пересказы, аналоги 74xx/7400, C#-эталон) **не** повышают статус до `primary/verified`.
- **Запрещено**: выдумывать ns/V/mA/pin numbers/pinout/package facts; переносить 74xx/secondary значения как verified советские параметры; ставить `confidence=verified`/`status=verified`; закрывать timing/BOM/frequency как verified при missing/secondary-only/blocked полях.
- Этот документ не добавляет verified-данные. Он описывает только процесс захвата и требования к доказательствам.

## Контекст (текущее состояние, не verified)

| Поле | Значение |
|---|---|
| Type ID | `k155la3` |
| Part / designation | `K155LA3` / `К155ЛА3` |
| Spec | `chip_specs/k155la3.json` |
| Evidence requirements | `chip_specs/evidence/b-verified-requirements.json` (`types[].id == "k155la3"`) |
| Spec confidence | `secondary` |
| B-verified status | `blocked` |
| Текущие evidence-статусы | `pinout=secondary_only`, `function_table=secondary_only`, `polarity=secondary_only`, `setup_hold_recovery_removal=blocked`, `ras_cas_ac=blocked` (не DRAM, не утверждать), `supply=secondary_only`, `package=secondary_only`, `source_scan_page=missing` |

Все текущие значения в spec считаются secondary/provisional evidence до primary extraction + review. Их нельзя переписывать как verified без citation на страницу/рисунок/таблицу первичного документа.

## Требуемые первичные источники

Нужен хотя бы один первичный источник, покрывающий обязательные поля. Предпочтительно иметь паспорт/ТУ производителя с читаемыми страницами.

| Источник | Приоритет | Что должен покрыть | Статус |
|---|---:|---|---|
| Заводской паспорт / ТУ на К155ЛА3 (например, ТУ, указанный в spec как secondary reference: БК0.034.80.06-01) | P0 | Pinout, function/truth table, polarity, electrical/supply, package, timing/propagation conditions; явные страницы/рисунки/таблицы | missing primary scan/page in evidence-pack |
| Полный даташит производителя / первичный заводской datasheet | P0 | Те же обязательные поля; допустим как primary, если это оригинальный производственный документ | missing |
| Эквивалентный первичный документ (официальный заводской/ведомственный документ с теми же таблицами/рисунками) | P1 | Только поля, явно присутствующие в документе | missing |

Если источник найден, сохранять исходный PDF/scan и извлечённые страницы/фрагменты. Не использовать вторичный eandc/summary как замену `source_scan_page`.

## Обязательные поля и цель захвата

| Поле | Текущий статус | Что требуется от primary | Что запрещено без primary |
|---|---|---|---|
| `pinout` | `secondary_only` | Рисунок/таблица цоколевки DIP14: номера выводов, имена 1A/1B/1Y...4Y, VCC/GND, NC (если есть), ориентация корпуса. | Не утверждать verified/primary pinout, verified package pin mapping, BOM/netlist pin mapping как B-verified. |
| `function_table` | `secondary_only` | Таблица истинности NAND2/4×2И-НЕ: состояния входов/выхода для элемента; если таблица общая, явная привязка к К155ЛА3. | Не утверждать primary-verified function table; не дополнять строки по аналогии с 7400. |
| `polarity` | `secondary_only` | Подтверждение NAND polarity/active levels из primary (обозначения выводов, таблица истинности, условные графические обозначения). | Не утверждать verified polarity/active levels; не выводить verified semantics из secondary class. |
| `setup_hold_recovery_removal` | `blocked` | Явный timing contract из primary: для комбинаторной NAND — отсутствие применимых setup/hold/recovery/removal должно быть подтверждено primary формулировкой/контекстом, либо зафиксированы реальные требования, если они есть. Любые числовые timing поля только если явно в primary. | Не утверждать verified timing contract; не подставлять ns/условия; не переносить 7400 timing как советский verified. |
| `ras_cas_ac` | `blocked` | N/A для не-DRAM: primary должен однозначно относиться к логической К155ЛА3; RAS/CAS/AC не извлекать и не утверждать. | Не утверждать любые RAS/CAS/AC параметры. |
| `supply` | `secondary_only` | DC/electrical table: VCC/условия, VIH/VIL/VOH/VOL/IIH/IIL/IOH/IOL/Icc/Isc/fanout/load conditions — только те поля, которые явно присутствуют. | Не утверждать verified supply/levels/currents/power; не заполнять отсутствующие поля нулями/оценками. |
| `package` | `secondary_only` | Package outline/mechanical/ordering info: DIP14, обозначение корпуса (201.14-1/201.14-8 или как в primary), pin count, вариант исполнения. | Не утверждать verified package/procurement/fab data без primary page. |
| `source_scan_page` | `missing` | Для каждого извлечённого поля: файл/URL + номер страницы + рисунок/таблица. | Не помечать любое поле K155LA3 как primary/verified без primary scan/page reference. |

## Какие страницы/рисунки/таблицы нужны

| Цель | Что искать в primary | kind/detail (рекомендуется) | Обязательность |
|---|---|---|---|
| Обложка/титул/идентификация документа | Название, тип, год, изготовитель/ведомство, обозначение К155ЛА3/ТУ, ревизия | `cover__id` | P0 |
| Цоколевка / pin configuration | Рисунок/top view DIP14, нумерация выводов, VCC/GND, имена входов/выходов | `pinout__dip14` | P0 |
| Таблица истинности / function table | NAND2 truth table, логическая функция, условия входов/выходов | `function-table__nand2` | P0 |
| DC electrical characteristics | VOH/VOL/VIH/VIL/IIH/IIL/IOH/IOL/Icc/Isc, условия измерения, температура/VCC | `dc-table__electrical` | P0 |
| Timing / switching characteristics | tPLH/tPHL/propagation delays, test/load conditions, diagram если есть | `timing-table__propagation`, `timing-diagram__io` | P0 |
| Package / mechanical / ordering | DIP14 package code/outline, 201.14-1/201.14-8 или primary-эквивалент, размеры/вариант | `package__dip14` | P0 |
| Absolute maximum / recommended operating conditions | Пределы питания/температуры/нагрузок, если есть | `dc-table__max-ratings`, `dc-table__recommended` | P1 (если влияет на supply/timing contract) |
| Notes/measurement conditions | Нагрузочная схема, условия измерения задержек/уровней | `fullpage__test-conditions` | P1 |

Если нужная таблица отсутствует в primary, поле остаётся `missing`/`blocked` (по смыслу) — не закрывать из secondary.

## Именование файлов

Сохранять в `chip_specs/evidence/primary/k155la3/` (каталог создавать только при реальном захвате; этот документ его не создаёт).

Формат:

```text
<type_id>__<doc_id>__p<page>__<kind>__<detail>.<ext>
```

Правила:
- `type_id`: `k155la3`.
- `doc_id`: стабильный ASCII slug, `[a-z0-9-]`, например `tu-bk0034800601`, `passport-k155la3-<year>`, `datasheet-manufacturer-k155la3`.
- `p<page>`: номер страницы документа/PDF; `p000-cover` если нет номера; диапазон `p12-13`.
- `kind`: `cover`, `pinout`, `function-table`, `dc-table`, `timing-table`, `timing-diagram`, `package`, `fullpage`, `photo`.
- `detail`: короткий slug (`dip14`, `nand2`, `electrical`, `propagation`, `max-ratings`).
- `ext`: `pdf`, `png`, `jpg`, `tif`, `webp`.

Примеры-шаблоны (не реальные файлы):

```text
chip_specs/evidence/primary/k155la3/k155la3__tu-bk0034800601__p001__cover__id.png
chip_specs/evidence/primary/k155la3/k155la3__tu-bk0034800601__p002__pinout__dip14.png
chip_specs/evidence/primary/k155la3/k155la3__tu-bk0034800601__p003__function-table__nand2.png
chip_specs/evidence/primary/k155la3/k155la3__tu-bk0034800601__p004__dc-table__electrical.png
chip_specs/evidence/primary/k155la3/k155la3__tu-bk0034800601__p005__timing-table__propagation.png
chip_specs/evidence/primary/k155la3/k155la3__tu-bk0034800601__p006__package__dip14.png
```

## Формат цитаты

Каждое извлечённое поле должно иметь citation, указывающую на конкретное место primary.

Канонический формат:

```text
doc_id=<doc_id>; title=<название/ТУ/паспорт>; file=<repo-relative path or URL>; page=<page>; figure=<figure or ->; table=<table or ->; field=<evidence-field>; notes=<optional short note>
```

Правила:
- `file` — repo-relative путь в `chip_specs/evidence/primary/k155la3/...` или стабильный URL первичного источника; если есть оба, локальный путь основной, URL в `notes`.
- `page` обязательна при наличии нумерации.
- `figure`/`table` — номер/название из документа; иначе `-`.
- `field` — одно из: `pinout`, `function_table`, `polarity`, `setup_hold_recovery_removal`, `ras_cas_ac`, `supply`, `package`, `source_scan_page` (или конкретный подтип в notes/spec).
- Не ссылаться на весь документ без страницы/рисунка, если поле извлечено из конкретного места.

Пример-шаблон (плейсхолдер):

```text
doc_id=tu-bk0034800601; title=ТУ ... К155ЛА3; file=chip_specs/evidence/primary/k155la3/k155la3__tu-bk0034800601__p004__dc-table__electrical.png; page=4; figure=-; table=2; field=supply; notes=VOH/VOL/Icc/load conditions as printed
```

## Что транскрибировать после получения primary

### В `chip_specs/evidence/b-verified-requirements.json` (только по процессу review)

- `types[id=k155la3].fields.<field>.status`: обновлять только при наличии primary citation; не повышать автоматически.
- `types[id=k155la3].fields.<field>.primary_source`: citation/структурированная ссылка на конкретную страницу/рисунок/таблицу.
- `types[id=k155la3].fields.<field>.forbidden`: сохранять/уточнять, пока поле не закрыто.
- `types[id=k155la3].b_verified_status`: остаётся `blocked`, пока не закрыты все обязательные поля и не пройден review.

### В `chip_specs/k155la3.json` (только из primary)

| Область | Что можно транскрибировать | Условие |
|---|---|---|
| `sources[]` | Primary источник с doc id, страницей/рисунком/таблицей. | Явная страница/figure/table для извлечённого поля. |
| `pins[]`, `package` | Номера, имена, direction/function, package type/pin_count/code/variant. | Только как напечатано в primary pinout/package. |
| `functions[]` | NAND2/sections/inputs/outputs/analog class только если подтверждено primary; иначе не менять семантику без evidence. | Не дополнять по аналогии. |
| `delays`, `constraints` | tPLH/tPHL и др. только с условиями нагрузки/измерения из primary. | Не копировать secondary/74xx числа как verified. |
| `electrical`, `power` | Только явно указанные VCC/levels/currents/Icc/fanout/load conditions. | Не заполнять отсутствующие min/typ/max выдуманными значениями. |
| `confidence`, `status`, `notes` | Обновлять только после review и закрытия обязательных полей. | Не ставить `verified` при любых missing/secondary-only/blocked обязательных полях. |

## Чеклист готовности к B-verified review (K155LA3)

- [ ] Есть читаемый primary scan/PDF/фото с идентификацией документа.
- [ ] Для каждого обязательного поля есть citation с `doc_id`, `file`, `page`, `figure/table`, `field`.
- [ ] `pinout` подтверждён primary рисунком/таблицей цоколевки DIP14.
- [ ] `function_table` подтверждена primary таблицей истинности/функции.
- [ ] `polarity` подтверждена primary обозначениями/таблицей.
- [ ] `supply` подтверждён primary DC/electrical таблицей с условиями измерения.
- [ ] `package` подтверждён primary package/mechanical/ordering данными.
- [ ] Timing/constraints извлечены только из primary; неприменимость/отсутствие явно зафиксирована.
- [ ] `source_scan_page` заполнен для всех извлечённых полей.
- [ ] Нет переноса 74xx/secondary чисел как verified.
- [ ] Evidence JSON и spec обновлены согласованно и прошли review/validation.

## Ключевые блокеры (текущие)

1. **Нет primary scan/page**: `source_scan_page=missing`; ни одно поле нельзя поднять до primary/verified.
2. **Pinout/function/polarity/supply/package secondary-only**: текущие данные из secondary источников; нужны primary страницы/рисунки/таблицы.
3. **Timing contract не подтверждён primary**: `setup_hold_recovery_removal=blocked`; существующие delay/electrical числа в spec нельзя считать B-verified.
4. **RAS/CAS AC не применимы, но требуют явной границы**: `ras_cas_ac=blocked` как запрет на утверждение DRAM AC; primary должен однозначно идентифицировать устройство как логическую К155ЛА3.
5. **B-verified остаётся blocked** до полного закрытия обязательных полей и review.

---

## Источник: bv-capture-k565ru5

# B-verified capture packet — K565RU5 (DRAM 64K×1)

Статус: **capture-template / evidence-gap**, не verified-claim.  
Owner: **D**. Wave: **13 B-verified**.  
Назначение: зафиксировать, какие первичные источники и поля нужно снять для K565RU5, чтобы снять блокировку B-verified. Документ не добавляет verified-данные, не меняет runtime/S7/BOM/timing и не заменяет первичный паспорт/ТУ.

## Граница

- B-verified для `K565RU5` **blocked**: нет полного первичного паспорта/ТУ/скана страниц, достаточного для извлечения обязательных полей.
- Вторичные справочники, каталоги, пересказы, аналоги 2164A/4116/других DRAM, C#-эталон и оценки **не являются** primary evidence и не повышают статус до `verified`.
- **DRAM AC отсутствует как verified/complete contract и blocked.** Не выдумывать ns, не переносить числа из аналогов, не закрывать пробелы «правдоподобными» значениями.
- Частичные вторичные упоминания timing-полей в `chip_specs/k565ru5.json` не закрывают B-verified и не дают права утверждать timing closure, refresh/page-mode behavior или verified `timing.json`.

## Входные артефакты

- `docs/b-verified-evidence-pack.md` — K565RU5: `pinout/function_table/polarity/supply/package` secondary-only; `setup_hold_recovery_removal` missing; `ras_cas_ac` blocked; `source_scan_page` missing.
- `docs/archive/bv-captures.md` — шаблон захвата, именование, citation, чеклист verified.
- `chip_specs/evidence/b-verified-requirements.json` — machine-readable статус K565RU5: `b_verified_status=blocked`.
- `chip_specs/k565ru5.json` — текущий spec: `confidence=secondary`, `status=domestic-datasheet-partial`, pinout/polarity/supply/package secondary; полный AC/constraints отсутствуют.

## Текущее состояние evidence (K565RU5)

| Поле | Статус | Primary source | Что запрещено утверждать |
|---|---|---|---|
| `pinout` | `secondary_only` | `null` | Нельзя утверждать primary-verified pinout / pin mapping. |
| `function_table` | `secondary_only` | `null` | Нельзя утверждать verified полный DRAM mode/function table. |
| `polarity` | `secondary_only` | `null` | Нельзя утверждать verified control polarity. |
| `setup_hold_recovery_removal` | `missing` | `null` | Нельзя утверждать verified setup/hold/recovery/removal/address timing margins. |
| `ras_cas_ac` | `blocked` | `null` | Нельзя утверждать full verified RAS/CAS AC, refresh/page-mode closure или verified timing.json. |
| `supply` | `secondary_only` | `null` | Нельзя утверждать verified supply/electrical/power. |
| `package` | `secondary_only` | `null` | Нельзя утверждать verified package. |
| `source_scan_page` | `missing` | `null` | Нельзя помечать любое поле K565RU5 как primary/verified без scan/page reference. |

## DRAM AC / timing capture — ключевой блокер

**Статус: BLOCKED / MISSING. Не выдумывать ns.**

Нужен полный первичный AC/timing contract из заводского паспорта/ТУ/полного datasheet производителя. Для каждого параметра требуется citation: `file + page + figure/table + speed grade/conditions`.

| Параметр / группа | Требуемый primary артефакт | Статус | Запрет |
|---|---|---|---|
| `tRC` (random read/write cycle time) | AC characteristics table + read/write cycle timing diagram | **missing/blocked** | Не утверждать ns; не считать secondary context verified. |
| `tRAS` (RAS pulse width) | AC characteristics table + timing diagrams | **missing/blocked** | Не утверждать ns. |
| `tRP` (RAS precharge time) | AC characteristics table + timing diagrams | **missing/blocked** | Не утверждать ns. |
| `tCAS` (CAS pulse width) | AC characteristics table + timing diagrams | **missing/blocked** | Не утверждать ns. |
| `tRCD` (RAS to CAS delay) | AC characteristics table + timing diagrams | **missing/blocked** | Не утверждать ns. |
| `tRSH` (/RAS hold time relative to /CAS) | Timing requirements/AC table + diagram | **missing/blocked** | Не утверждать ns. |
| `tCSH` (/CAS hold time relative to /RAS) | Timing requirements/AC table + diagram | **missing/blocked** | Не утверждать ns. |
| `tCRP` (/CAS to /RAS precharge) | Timing requirements/AC table + diagram | **missing/blocked** | Не утверждать ns. |
| `tRWL` (write command to /RAS lead time) | Write cycle timing table/diagram | **missing/blocked** | Не утверждать ns. |
| Address setup/hold: `tASR`, `tRAH`, `tASC`, `tCAH` и др. | Timing requirements table + address/timing diagrams | **missing** | Не утверждать setup/hold/recovery/removal/address margins. |
| Refresh: interval, row count, /RAS-only, /CAS-before-/RAS, hidden/page refresh modes as specified | Refresh description/table/diagrams + AC table | **blocked/incomplete** | Не утверждать refresh/page-mode closure как verified. |
| Доп. AC: `tRAC`, `tCAC`, `tAA`, `tCPA`, `tOFF`/`tDF`, `tOE`, `tWR`, `tWCR`, `tRCS`, page-mode timing | Full AC table(s), read/write/read-modify-write/page-mode diagrams | **blocked/incomplete** | Не утверждать полный AC без primary page/table. |

Примечание: в `chip_specs/k565ru5.json` есть вторичные частичные поля (`tcac_ns`, `tdf_ns`, `trc_ns` с пометкой secondary/estimate context), но они **не являются primary-verified**, не покрывают полный AC contract и не снимают блокировку. Любое продвижение требует primary scan/page для конкретной таблицы/рисунка и speed grade.

## Pinout capture

| Что снять | Kind/detail | Статус | Транскрипция после primary |
|---|---|---|---|
| Цоколевка DIP16: A0-A7 multiplexed, DI, DO, /RAS, /CAS, /WE, VCC, GND, NC | `pinout__dip16` | secondary-only | `pins[]`, `package`, evidence `pinout/polarity/package/source_scan_page` |
| Обозначения active-low/полярность на pinout/diagram | `pinout__dip16`, `timing-diagram__*` | secondary-only | `polarity`, notes; только по primary. |
| Top view/orientation, pin 1 marker | `pinout__dip16` / `package__dip16` | secondary-only | `package`, `pins[]` orientation note if present. |

## Package capture

| Что снять | Kind/detail | Статус | Транскрипция после primary |
|---|---|---|---|
| DIP16 package outline/mechanical drawing, вариант корпуса | `package__dip16` | secondary-only | `package.type/pin_count/variant` only as primary states. |
| Marking/speed grade dots (Б/В/Г/Д), если есть в primary | `fullpage__marking` / `package__dip16` | blocked/unconfirmed | notes/speed-grade map only with primary citation. |
| TU/part variant designation on cover/title/package table | `cover__*`, `package__dip16` | missing | `sources[]`, `package`, evidence `package/source_scan_page`. |

## Supply / electrical capture

| Что снять | Kind/detail | Статус | Транскрипция после primary |
|---|---|---|---|
| VCC, VIH/VIL, VOH/VOL, input leakage, Cin/Cout | `dc-table__electrical` | secondary-only | `electrical`, evidence `supply`. |
| Idd/ICC operating/standby/refresh currents, conditions/cycle rate | `dc-table__idd` / `dc-table__electrical` | secondary-only | `power`, `electrical`, evidence `supply`; не смешивать dynamic/static без условий. |
| Absolute maximum ratings / recommended operating conditions | `dc-table__max-ratings`, `dc-table__operating` | missing | only if explicitly present in primary; do not invent. |
| Output drive/load conditions for timing tests | `dc-table__test-conditions` | missing | timing conditions notes; no guessed loads. |

## Function / mode table capture

| Что снять | Kind/detail | Статус | Транскрипция после primary |
|---|---|---|---|
| DRAM mode table: read, early/late write, read-modify-write, /RAS-only refresh, /CAS-before-/RAS refresh, hidden refresh, page mode | `function-table__dram-modes` | secondary-only | `functions[]`/notes/mode table with exact primary rows. |
| Truth/condition table for /RAS,/CAS,/WE, address mux timing relation | `function-table__control`, `timing-diagram__*` | secondary-only | evidence `function_table`, `polarity`; no inferred rows. |

## Source scan/page capture targets

Сохранять в `chip_specs/evidence/primary/k565ru5/` (только при реальном захвате; этот документ не создаёт сканы).

| Целевой файл (шаблон) | Содержимое | Закрывает |
|---|---|---|
| `k565ru5__<doc_id>__p000-cover__cover__datasheet.<ext>` | Обложка/титул, часть/ТУ, производитель, дата/редакция | `source_scan_page`, provenance |
| `k565ru5__<doc_id>__p<nn>__pinout__dip16.<ext>` | Pin configuration/top view | `pinout`, `polarity`, `package` |
| `k565ru5__<doc_id>__p<nn>__function-table__dram-modes.<ext>` | Mode/function table | `function_table`, `polarity` |
| `k565ru5__<doc_id>__p<nn>__ac-table__ras-cas.<ext>` | Full AC characteristics by speed grade | `ras_cas_ac`, `setup_hold_recovery_removal` |
| `k565ru5__<doc_id>__p<nn>__timing-diagram__read-cycle.<ext>` | Read cycle timing diagram | `ras_cas_ac`, `setup_hold_recovery_removal` |
| `k565ru5__<doc_id>__p<nn>__timing-diagram__write-cycle.<ext>` | Write cycle timing diagram | `ras_cas_ac`, `setup_hold_recovery_removal` |
| `k565ru5__<doc_id>__p<nn>__timing-diagram__refresh.<ext>` | Refresh cycles / CBR / RAS-only | `ras_cas_ac`, refresh behavior |
| `k565ru5__<doc_id>__p<nn>__dc-table__electrical.<ext>` | DC/recommended operating/IDD | `supply` |
| `k565ru5__<doc_id>__p<nn>__package__dip16.<ext>` | Package/mechanical/marking | `package` |

## Citation format

Каждое извлечённое поле должно иметь citation:

```text
doc_id=<doc_id>; title=<паспорт/ТУ/datasheet>; file=<repo-relative path or URL>; page=<page>; figure=<figure or ->; table=<table or ->; field=<evidence-field>; notes=<speed grade/conditions>
```

Правила:
- Не использовать secondary URL как `primary_source`.
- Не ссылаться на весь документ без страницы/рисунка/таблицы, если поле извлечено из конкретного места.
- Для speed-graded AC указывать grade/variant и условия измерения.

## Checklist: можно / нельзя помечать verified

### Можно только если

- [ ] Есть первичный паспорт/ТУ/полный datasheet производителя для K565RU5.
- [ ] Для каждого обязательного поля есть читаемый scan/page/figure/table и citation.
- [ ] Полный DRAM AC contract извлечён из primary: `tRC,tRAS,tRP,tCAS,tRCD,tRSH,tCSH,tCRP,tRWL` и требуемые address setup/hold/refresh параметры, с условиями и speed grades.
- [ ] Pinout, package, supply, mode table извлечены из primary, без догадок.
- [ ] `chip_specs/evidence/b-verified-requirements.json` и `chip_specs/k565ru5.json` обновлены согласованно после review.
- [ ] Валидация/тесты, затронутые типом, зелёные; review пройден.

### Нельзя

- [ ] Нельзя ставить `verified`/primary при отсутствии primary scan/page.
- [ ] Нельзя выдумывать ns/V/mA/pin numbers/package details.
- [ ] Нельзя переносить 2164A/4116/иные DRAM тайминги как verified K565RU5.
- [ ] Нельзя утверждать timing closure, refresh/page-mode closure или verified `timing.json` при blocked/missing `ras_cas_ac` или `setup_hold_recovery_removal`.
- [ ] Нельзя использовать secondary-only данные как основание для B-verified.

## Ключевые блокеры

1. **Нет primary scan/page**: `source_scan_page=missing` для всех обязательных полей.
2. **DRAM AC blocked**: полный RAS/CAS AC contract не подтверждён primary; `ras_cas_ac=blocked`. Нельзя утверждать `tRC,tRAS,tRP,tCAS,tRCD,tRSH,tCSH,tCRP,tRWL` и полный AC closure.
3. **Setup/hold/recovery/removal missing**: `tASR/tRAH/tASC/tCAH` и address timing margins отсутствуют как primary evidence.
4. **Refresh/page-mode not closed**: refresh behavior/modes не подтверждены полным primary extraction; нельзя считать verified.
5. **Остальные поля secondary-only**: pinout, function table, polarity, supply, package требуют primary page/figure/table для повышения статуса.
6. **B-verified status remains blocked** до закрытия всех обязательных полей и review.

---

## Источник: bv-capture-k573rf2-k584vm1

# Wave 13 / Owner E - B-verified capture package: K573RF2, K584VM1

Статус: **capture / B-verified BLOCKED**. Не verified-claim.  
Scope: только capture-пакет для `k573rf2`, `k584vm1`. Код, тесты, отчёты и `chip_specs/*` не изменялись.

## Источники и правила

Прочитано:
- `docs/b-verified-evidence-pack.md` (разделы 8, 9)
- `docs/archive/bv-captures.md` (шаблон capture, разделы 5.8, 5.9)
- `chip_specs/evidence/b-verified-requirements.json` (`k573rf2`, `k584vm1`)
- `chip_specs/k573rf2.json`
- `chip_specs/k584vm1.json`

Правила:
- B-verified допускается только по первичному паспорт/ТУ/скан с указанием страницы/рисунка/таблицы.
- Вторичные сводки, datasheet-копии без извлечённой страницы, аналоги, пересказы, C#-код и «типичные» значения **не являются** primary evidence.
- Все поля ниже требуют primary scan/page citation перед любым переходом в `verified`.
- Никаких выдуманных pinout, polarity, timing, supply, package, mode/function данных. Отсутствующее = `missing`/`blocked`/`secondary_only`.

## Сводка

| Type ID | Part | Spec confidence | B-verified status | Primary scan/page captured |
|---|---|---:|---:|---:|
| `k573rf2` | К573РФ2 | secondary | **blocked** | no (`source_scan_page=missing`) |
| `k584vm1` | К584ВМ1 / КР584ВМ1 | secondary | **blocked** | no (`source_scan_page=missing`) |

Machine-readable evidence status: `chip_specs/evidence/b-verified-requirements.json`. Этот документ не меняет его и не повышает статусы.

## 1. K573RF2 (EPROM 2Kx8, UV)

Spec: `chip_specs/k573rf2.json` (`confidence=secondary`, `status=primary-tu-partial`, `pinout_status=unverified`).  
B-verified requirement status: `blocked` по всем обязательным полям до primary extraction/citation.

### 1.1 Required capture fields

| Field | Evidence status | Secondary evidence observed in spec (NOT verified) | Primary scan/page required | Forbidden |
|---|---:|---|---|---|
| `pinout` | missing | `pins=[]`; package noted as 24-pin DIP with UV window; pinout must be taken from TU figure. | Primary pinout figure/table: DIP24 pin numbers, A0-A10, D0-D7, /CE, /OE/VPP or /PGM per primary, VCC/GND, NC. Citation: `doc_id; title; file/URL; page; figure/table; field`. | Do not claim pinout/pin numbers/CE-OE-WR pin mapping as verified. |
| `function_table` | blocked | Organization 2048x8, UV erasable, output enable/programming VPP noted; full mode table missing in spec. | Primary mode/function table: read, output disable, standby, program, program verify/inhibit as present in primary. Include exact control states and outputs. | Do not claim verified full mode/function table or read/program/standby behavior. |
| `polarity` | blocked | Constraints note `ce_oe_polarity=active-low-secondary`, `wr_rd_polarity=read-low-write-24.5V-secondary`; not primary-extracted. | Primary evidence for /CE, /OE, program/write control polarity and active levels, tied to mode table/pinout. | Do not claim verified CE/OE/WR/program polarity. |
| `setup_hold_recovery_removal` | missing | `setup_ns=null`, `hold_ns=null`, `write_pulse_ns=null`; no setup/hold/write pulse in available excerpt. | Primary timing table/diagram for read and programming: address/data setup/hold, write/program pulse, recovery/removal where specified. | Do not claim verified setup/hold/recovery/removal/write timing. |
| `ras_cas_ac` | blocked (N/A) | Not a DRAM. | Not applicable; do not capture RAS/CAS AC. If any AC is present, map to read/program AC, not RAS/CAS. | Do not claim RAS/CAS/AC parameters. |
| `supply` | secondary_only | Secondary: VCC 5V +/-5%, VPP 24.5 +/-0.5V, VOH>=2.4V @ IOH -0.4mA, VOL<=0.40/0.45V @ IOL 2.1mA, Icc read 80/100mA, standby 20/25mA, -45..+70C. VIH/VIL/max IOH/IOL/fanout missing. | Primary DC/read/program electrical tables: VCC, VPP, VIH/VIL/VOH/VOL, IOH/IOL test conditions, Icc/Ipp, leakage, operating conditions, absolute maxima as present. | Do not claim verified full electrical contract. |
| `package` | secondary_only | Secondary: DIP24 with UV erase window. | Primary package outline/mechanical drawing/code, pin count confirmation, window/variant marking if present. | Do not claim verified package. |
| `source_scan_page` | missing | Spec sources list TU/datasheet copy URLs (`kontest.ru`, `eandc.ru`) and secondary transcription note; no extracted page/figure/table citation in evidence pack. | Primary scan/PDF page citations for every extracted field. Store scans under `chip_specs/evidence/primary/k573rf2/` using wave12 naming convention when captured. | Do not mark any K573RF2 field primary/verified without primary TU page/figure reference for the extracted field. |

### 1.2 Requested AC/program/read timing capture

| Timing item | Current state | Primary scan/page required |
|---|---:|---|
| Read access `tACC/tA(addr)` | secondary in spec: max 450 ns | Primary read timing table/diagram page + load/test conditions |
| Read `tCE` | secondary in spec: max 450 ns | Primary read timing table/diagram page |
| Read `tOE` | secondary in spec: max 200 ns | Primary read timing table/diagram page |
| Output float `tDF` | null / not specified in spec | Primary timing table/diagram; if absent in primary, keep missing with citation to checked page/table |
| Read/program setup/hold/write pulse | missing | Primary program/read timing diagram/table: tAS/tDS/tDH/tPW/tOES/tAH etc. only as named in primary |
| Mode-control timing conditions | missing/blocked | Primary mode table + timing notes; no inferred CE/OE/PGM sequencing |

## 2. K584VM1 (4-bit CPU slice, I2L)

Spec: `chip_specs/k584vm1.json` (`confidence=secondary`, `status=secondary-partial-pinout-microcode-incomplete`, `pinout_status=incomplete`).  
B-verified requirement status: `blocked`.

### 2.1 Required capture fields

| Field | Evidence status | Secondary evidence observed in spec (NOT verified) | Primary scan/page required | Forbidden |
|---|---:|---|---|---|
| `pinout` | missing | `pin_count=null`, `pins=[]`, pinout incomplete. | Primary pinout/package figure: pin count, package type, signal assignment, control/data/bus pins, power/injector pins. | Do not claim pinout/package pins/signal assignment as verified. |
| `function_table` | missing | BIT_SLICE4, 4-bit, I2L; microinstruction set/internal registers unknown; 459 operations mentioned in notes but not extracted. | Primary microinstruction/function table: opcode/microinstruction fields, ALU/register/control semantics, carry/shift behavior as present in primary. Do not summarize as “459 operations” without extracted table. | Do not claim verified microinstruction/function table/register model/operation semantics. |
| `polarity` | missing | No extracted control polarity. | Primary active-level/polarity evidence for clocks, controls, buses, carry/signals as present. | Do not claim verified active levels/polarity. |
| `setup_hold_recovery_removal` | missing | `setup_ns=null`, `hold_ns=null`, `fmax_mhz=null`; cycle groups noted as microinstruction cycle, not gate delay. | Primary timing requirements: setup/hold/recovery/removal, clock width, fmax/cycle constraints, propagation conditions. Clearly separate cycle from gate delay. | Do not claim verified setup/hold/recovery/removal/fmax/timing closure. |
| `ras_cas_ac` | blocked (N/A) | Not a DRAM. | Not applicable; do not capture RAS/CAS AC. | Do not claim RAS/CAS/AC parameters. |
| `supply` | secondary_only | Secondary: VCC 5V nominal, injector 180mA, IIH 0.6mA, IOH/IOL groups (A,P,G,ALU COUT 20/0.05mA; DO 10/0.05mA; other 5/0.6mA), power 216mW, cycle group A 400ns/B 1000ns. VIH/VIL/VOH/VOL missing. | Primary DC/electrical tables: supply/injector conditions, input/output levels, currents by pin group, power, absolute maxima/recommended conditions. | Do not claim verified full electrical contract; cycle is not gate delay. |
| `package` | missing | `pin_count=null`, package type incomplete. | Primary package/mechanical drawing/code and pin count. | Do not claim verified package/pin count. |
| `source_scan_page` | missing | Spec source mentions `https://155la3.ru/datafiles/k584vm1.pdf` as “primary scan, 7 pages; main parameters on p.7”, but no page/figure/table extraction is recorded in evidence pack/requirements. | Extract and cite specific pages/figures/tables for each field; store local scan/crops under `chip_specs/evidence/primary/k584vm1/` and add citation entries before any status upgrade. | Do not mark any K584VM1 field primary/verified without primary scan/page reference for the extracted field. |

### 2.2 Requested microinstruction/function/timing capture

| Item | Current state | Primary scan/page required |
|---|---:|---|
| Microinstruction/function table | missing; not extracted | Primary microinstruction/ALU/function table pages with figure/table numbers and field mapping |
| Pinout/signal assignment | missing | Primary pin configuration/package figure page |
| Polarity/active levels | missing | Primary legend/table/diagram pages showing active levels |
| Setup/hold/AC timing | missing | Primary timing requirements/characteristics tables and timing diagrams; include test conditions and cycle-vs-delay distinction |
| Supply/electrical by group | secondary_only | Primary DC/electrical characteristics pages; confirm pin-group mapping from primary |
| Package | missing | Primary package outline/mechanical page |

## 3. Capture checklist (for future primary extraction)

For each field promoted out of missing/secondary_only/blocked:
1. Obtain primary passport/TU/datasheet scan.
2. Save artifact as `chip_specs/evidence/primary/<type_id>/<type_id>__<doc_id>__p<page>__<kind>__<detail>.<ext>`.
3. Record citation: `doc_id=<...>; title=<...>; file=<repo-relative or URL>; page=<...>; figure=<...|->; table=<...|->; field=<...>; notes=<...>`.
4. Update `chip_specs/<id>.json` and `chip_specs/evidence/b-verified-requirements.json` only after review; do not mark `verified` while any required field remains missing/secondary_only/blocked.
5. Keep 74xx/analog/secondary values out of verified fields.

## 4. Key blockers

- **K573RF2 `pinout` missing**: no primary DIP24 pin-number figure/table extracted; CE/OE/VPP/PGM pin mapping unverified.
- **K573RF2 `function_table` blocked**: full read/program/standby/verify/inhibit mode table not primary-extracted.
- **K573RF2 `polarity` blocked**: CE/OE/WR/program polarity only secondary notes; no primary citation.
- **K573RF2 `setup_hold_recovery_removal` missing**: no primary read/program setup/hold/write pulse timing extraction.
- **K573RF2 `supply` secondary_only**: partial electrical values present in spec but not primary-cited; VIH/VIL/max IOH/IOL/fanout absent.
- **K573RF2 `package` secondary_only**: DIP24 UV window noted secondarily; no primary package drawing citation.
- **K573RF2 `source_scan_page` missing**: TU/datasheet copy URLs exist in spec, but no extracted page/figure/table citations in evidence pack.
- **K573RF2 read/program AC incomplete**: tACC/tCE/tOE are secondary-only; tDF/setup/hold/program pulse not primary-captured.
- **K584VM1 `pinout` missing**: pin count/signal assignment absent; no primary package pin figure.
- **K584VM1 `function_table` missing**: microinstruction/register/ALU semantics not extracted; “459 operations” cannot be treated as verified table.
- **K584VM1 `polarity` missing**: no primary active-level evidence.
- **K584VM1 `setup_hold_recovery_removal` missing**: no primary setup/hold/fmax/timing closure; cycle values must not be used as gate delay.
- **K584VM1 `supply` secondary_only**: injector/current/power/group IO values are secondary; VIH/VIL/VOH/VOL missing.
- **K584VM1 `package` missing**: pin count/package unknown.
- **K584VM1 `source_scan_page` missing**: scan URL mentioned in spec, but no field-level page/figure/table extraction recorded; cannot promote to B-verified.
- **Program-wide blocker**: `b_verified_status=blocked` for both types in `chip_specs/evidence/b-verified-requirements.json`; no status promotion without primary citations and review.

---

## Источник: bv-capture-tm2-dff

# Wave 13 / Owner F — capture-пакет B-verified для К155ТМ2 / КР1533ТМ2 (dual DFF)

Статус: **capture-package / planning**, не verified-claim.  
B-verified: **BLOCKED** для `k155tm2` и `k1533tm2`.

Назначение: зафиксировать пакет захвата первичных источников для снятия блокировки B-verified по двум dual D flip-flop типам. Документ не добавляет verified-данные, не меняет runtime/S7/BOM generator, `chip_specs/*.json`, `chip_specs/evidence/*`, тесты и отчёты.

## Граница

- B-verified заблокирован до получения первичного паспорта/ТУ/полного datasheet производителя (или эквивалентного первичного документа) для каждого типа, с извлечением обязательных полей и citation `file + page/figure/table`.
- Вторичные каталоги, eandc PDF-сводки, пересказы, C#-эталон, а также аналоги 74xx/74LS/74ALS/SN7474/DM74ALS74A/SN74ALS74A **не заменяют** primary evidence.
- **74xx/ALS estimates запрещены как verified facts.** Любые числа setup/hold/recovery/removal/min pulse/clock width/fmax, перенесённые из 74xx/ALS аналогов, остаются secondary/estimate и не могут поднимать поле до primary/verified.
- Отсутствующие значения не заполняются «правдоподобными» оценками. Если primary не содержит поле, поле остаётся `missing`/`blocked`.

Входные артефакты (только чтение):
- `docs/b-verified-evidence-pack.md`
- `docs/archive/bv-captures.md`
- `chip_specs/evidence/b-verified-requirements.json`
- `chip_specs/k155tm2.json`
- `chip_specs/k1533tm2.json`

## Обязательные поля evidence

Для обоих типов проверяются 8 полей: `pinout`, `function_table`, `polarity`, `setup_hold_recovery_removal`, `ras_cas_ac`, `supply`, `package`, `source_scan_page`.

| Поле | Требование primary capture | Применимость к TM2 |
|---|---|---|
| `pinout` | Цоколевка DIP14, номера выводов, D/C/S/R/Q/Q̅ для двух триггеров, VCC/GND, NC при наличии. | Применимо. |
| `function_table` | Таблица истинности/режимов DFF: D, CLK edge, /S, /R, Q, /Q̅, запрещённые/нестабильные состояния, если указаны. | Применимо. |
| `polarity` | Active-low/high для /S,/R,/Q̅; положительный/отрицательный фронт C; уровни/инверсии по primary. | Применимо. |
| `setup_hold_recovery_removal` | tSU, tH, tREC/recovery, tREM/removal, min clock width, min pulse width, fmax/timing constraints — только явно присутствующие в primary. | Применимо; **критичный missing contract**. |
| `ras_cas_ac` | DRAM RAS/CAS AC. | Не применимо (не DRAM). Нельзя утверждать RAS/CAS/AC. |
| `supply` | VCC, VIH/VIL/VOH/VOL, IOH/IOL, IIH/IIL, Icc/Isc/power, условия измерения/нагрузки. | Применимо. |
| `package` | DIP14, package code/ТУ/исполнение/чертёж корпуса по primary. | Применимо. |
| `source_scan_page` | Локальный файл/URL + page/figure/table, где извлечено каждое поле. | Применимо; блокирует любой primary/verified статус. |

## Статусы полей (текущее evidence, не verified)

| Тип | pinout | function_table | polarity | setup_hold_recovery_removal | ras_cas_ac | supply | package | source_scan_page | B-verified |
|---|---|---|---|---|---|---|---|---|---|
| `k155tm2` / К155ТМ2 | `secondary_only` | `secondary_only` | `secondary_only` | `missing` | `blocked` (N/A) | `secondary_only` | `secondary_only` | `missing` | **BLOCKED** |
| `k1533tm2` / КР1533ТМ2 | `secondary_only` | `secondary_only` | `secondary_only` | `missing` | `blocked` (N/A) | `secondary_only` | `secondary_only` | `missing` | **BLOCKED** |

Статусы синхронизированы с `chip_specs/evidence/b-verified-requirements.json` и `docs/b-verified-evidence-pack.md`. Изменение статуса в сторону verified допустимо только после primary capture + review.

## 1. K155TM2 / К155ТМ2 (7474-class, TTL)

### 1.1 Текущее secondary evidence (не primary, не verified)

Источник в spec: `https://eandc.ru/pdf/mikroskhema/k155tm2.pdf` (secondary), `docs/archive/datasheet-notes.md`.

| Область | Secondary snapshot из `chip_specs/k155tm2.json` | Статус | Запрет |
|---|---|---|---|
| Pinout | DIP14: 1 /R1,2 D1,3 C1,4 /S1,5 Q1,6 /Q1,7 GND,8 /Q2,9 Q2,10 /S2,11 C2,12 D2,13 /R2,14 VCC. В notes отмечена OCR-опечатка `Q7` в источнике. | `secondary_only` | Нельзя утверждать primary-verified pinout/package pin mapping. |
| Function table | Dual positive-edge DFF, 2 sections, async set/clear active-low, analog class 7474. Полная truth table не извлечена из primary. | `secondary_only` | Нельзя утверждать verified DFF truth/function table. |
| Polarity | /S,/R active-low; C positive edge; /Q complementary. | `secondary_only` | Нельзя утверждать verified polarity/edge. |
| Setup/hold/recovery/removal/min pulse/fmax | `delays`: tPLH<=40ns, tPHL<=25ns aggregate; clock-to-Q/async-to-Q не разделены; load conditions null. `constraints`: setup 20ns, hold 5ns, fmax 15MHz помечены как `secondary: SN7474-class; not present in the Soviet passport`; min_clock_width/min_pulse/recovery/removal null. Notes: setup/hold/recovery/removal/min pulse/clock width NOT in datasheet, secondary SN7474 estimates deliberately not adopted. | `missing` (timing contract not primary-closed) | Нельзя утверждать verified setup/hold/recovery/removal/min pulse/clock width/fmax. Нельзя подставлять 74xx estimates как verified facts. |
| RAS/CAS AC | Не DRAM. | `blocked` (N/A) | Нельзя утверждать RAS/CAS/AC. |
| Supply | VCC 5V±5%, VOH>=2.4V, VOL<=0.4V, IIH data 40uA / set,clock 80uA, IIL data,set -1.6mA / clock,reset -3.2mA, Isc -55..-18mA, Icc<=30mA, power 78.75mW/FF, 157.5mW/pkg. VIH/VIL/IOH/IOL/fanout/input load null. В notes отмечено расхождение power figures. | `secondary_only` | Нельзя утверждать verified supply/electrical/power; нельзя закрывать отсутствующие VIH/VIL/IOH/IOL/fanout. |
| Package | DIP14, 201.14-1, alternate 201.14-8. | `secondary_only` | Нельзя утверждать verified package/procurement data. |
| Source scan/page | Нет primary scan/page reference. | `missing` | Нельзя помечать любое поле K155TM2 как primary/verified без file+page/figure/table. |

### 1.2 Internal consistency blocker (spec)

В `chip_specs/k155tm2.json` есть внутреннее противоречие: `constraints.setup_ns=20`, `hold_ns=5`, `fmax_mhz=15`, `setup_hold_source="secondary: SN7474-class..."` присутствуют как значения, но `notes` одновременно говорит, что setup/hold/recovery/removal/min pulse/clock width отсутствуют в datasheet и secondary SN7474 estimates deliberately not adopted. Это **blocker для evidence interpretation**: до primary capture нельзя трактовать эти поля как verified; перед любым статусным повышением нужно разрешить противоречие в spec через primary evidence/review (этот capture-пакет код/спеки не меняет).

### 1.3 Capture targets (primary)

| Область | Что захватить | Именование (шаблон) | Evidence fields |
|---|---|---|---|
| Cover/title | Титул/обложка/первая страница паспорта/ТУ с обозначением К155ТМ2, изготовителем, датой/ТУ. | `k155tm2__<doc_id>__p000-cover__cover__k155tm2.<ext>` | `source_scan_page` |
| Pinout | Рисунок цоколевки DIP14, нумерация, VCC/GND, D/C/S/R/Q/Q̅. | `k155tm2__<doc_id>__p<page>__pinout__dip14.<ext>` | `pinout`, `package`, `polarity`, `source_scan_page` |
| Function table | Таблица истинности/режимов DFF. | `k155tm2__<doc_id>__p<page>__function-table__dff.<ext>` | `function_table`, `polarity`, `source_scan_page` |
| Timing table | Setup/hold, recovery/removal, min clock/pulse width, fmax, clock-to-Q, async-to-Q, условия. | `k155tm2__<doc_id>__p<page>__timing-table__setup-hold.<ext>`; `...__timing-table__propagation.<ext>` | `setup_hold_recovery_removal`, `source_scan_page` |
| Timing diagram | Диаграммы CLK/D/S/R/Q timing, если есть. | `k155tm2__<doc_id>__p<page>__timing-diagram__clock.<ext>` | `setup_hold_recovery_removal`, `polarity`, `source_scan_page` |
| DC/electrical | VIH/VIL/VOH/VOL/IOH/IOL/IIH/IIL/Icc/Isc/power, условия нагрузки. | `k155tm2__<doc_id>__p<page>__dc-table__electrical.<ext>` | `supply`, `source_scan_page` |
| Package | Чертёж корпуса 201.14-1/201.14-8, ТУ/исполнение. | `k155tm2__<doc_id>__p<page>__package__dip14.<ext>` | `package`, `source_scan_page` |

### 1.4 Missing timing contracts (must be closed by primary or remain blocked)

| Contract | Current state | Required primary evidence | If absent |
|---|---|---|---|
| Setup time (D before CLK) | Not primary-confirmed; spec has secondary 7474-class value conflicting with note. | Timing requirements table/diagram with tSU, conditions. | Keep `missing`; do not claim verified. |
| Hold time (D after CLK) | Not primary-confirmed; conflicting secondary value in spec. | tH with conditions. | Keep `missing`. |
| Recovery (async release to CLK) | Null/missing. | tREC/recovery with conditions. | Keep `missing`. |
| Removal (CLK to async release) | Null/missing. | tREM/removal with conditions. | Keep `missing`. |
| Min clock/pulse width | Null/missing. | tw(CLK), tw(S), tw(R) or equivalent. | Keep `missing`. |
| fmax | Secondary 15MHz in spec; no primary page citation. | fmax/max clock frequency with conditions. | Keep `missing`/not verified. |
| Clock-to-Q path | Aggregate tPD only; not separated. | tPLH/tPHL CLK->Q with load conditions. | Keep unresolved; no estimate. |
| Async-to-Q path | Not separated. | tPLH/tPHL S/R->Q with conditions. | Keep unresolved; no estimate. |

## 2. K1533TM2 / КР1533ТМ2 (74ALS74-class, ALS TTL)

### 2.1 Текущее secondary evidence (не primary, не verified)

Источник в spec: `https://eandc.ru/pdf/mikroskhema/kr1533tm2.pdf` (secondary; 74ALS74, 14-pin pinout).

| Область | Secondary snapshot из `chip_specs/k1533tm2.json` | Статус | Запрет |
|---|---|---|---|
| Pinout | DIP14: 1 /R1,2 D1,3 C1,4 /S1,5 Q1,6 /Q1,7 GND,8 /Q2,9 Q2,10 /S2,11 C2,12 D2,13 /R2,14 VCC. | `secondary_only` | Нельзя утверждать primary-verified pinout. |
| Function table | Dual positive-edge DFF, 2 sections, async set/clear active-low, analog class 74ALS74. Полная truth table не извлечена из primary. | `secondary_only` | Нельзя утверждать verified DFF truth/function table. |
| Polarity | /S,/R active-low; C positive edge; /Q complementary by class/pin names. | `secondary_only` | Нельзя утверждать verified polarity/edge. |
| Setup/hold/recovery/removal/min pulse/fmax | `delays`: C->Q tPLH<=18/tPHL<=16ns, R/S->Q tPLH<=15/tPHL<=13ns, load conditions null. `constraints`: setup 15ns, hold 0ns, min_clock_width 14.5ns, recovery 10ns, removal null, fmax 34MHz (conservative National DM74ALS74A), fmax_note mentions TI SN74ALS74A 70MHz; setup_hold_source secondary DM74ALS74A. Notes: setup/hold/fmax/max clock/min pulse width absent from source and remain null; secondary ALS74 estimates deliberately not adopted; no 30/70/100 MHz accepted as design guarantee. | `missing` (timing contract not primary-closed) | Нельзя утверждать verified setup/hold/recovery/removal/min pulse/fmax guarantee. Нельзя брать 30/70/100 MHz или ALS estimates как design guarantee или verified fact. |
| RAS/CAS AC | Не DRAM. | `blocked` (N/A) | Нельзя утверждать RAS/CAS/AC. |
| Supply | VCC 5V nominal; IIH 20uA; IIL set,reset -0.4mA, data,clock -0.2mA; Icc max 4mA. VIH/VIL/VOH/VOL/IOH/IOL/input load/fanout/power per package null. | `secondary_only` | Нельзя утверждать verified full electrical contract; нельзя закрывать отсутствующие VIH/VIL/VOH/VOL/IOH/IOL/fanout. |
| Package | DIP14, package code не указан в spec. | `secondary_only` | Нельзя утверждать verified package. |
| Source scan/page | Нет primary scan/page reference. | `missing` | Нельзя помечать любое поле K1533TM2 как primary/verified без file+page/figure/table. |

### 2.2 Internal consistency blocker (spec)

В `chip_specs/k1533tm2.json` есть внутреннее противоречие: `constraints` содержит числовые secondary ALS74 estimates (setup 15ns, hold 0ns, min_clock_width 14.5ns, recovery 10ns, fmax 34MHz, source DM74ALS74A), но `notes` утверждает, что setup/hold/fmax/maximum clock/minimum pulse width absent from the source and remain null; secondary ALS74 estimates deliberately not adopted. Также `fmax_note` упоминает TI 70MHz, а notes запрещает 30/70/100 MHz как design guarantee. Это **blocker для evidence interpretation**: до primary capture значения нельзя трактовать как verified/primary; перед любым статусным повышением нужно разрешить противоречие через primary evidence/review (capture-пакет код/спеки не меняет).

### 2.3 Capture targets (primary)

| Область | Что захватить | Именование (шаблон) | Evidence fields |
|---|---|---|---|
| Cover/title | Титул/обложка/первая страница паспорта/ТУ с обозначением КР1533ТМ2, изготовителем, датой/ТУ. | `k1533tm2__<doc_id>__p000-cover__cover__k1533tm2.<ext>` | `source_scan_page` |
| Pinout | Рисунок цоколевки DIP14, нумерация, VCC/GND, D/C/S/R/Q/Q̅. | `k1533tm2__<doc_id>__p<page>__pinout__dip14.<ext>` | `pinout`, `package`, `polarity`, `source_scan_page` |
| Function table | Таблица истинности/режимов DFF, включая запрещённые состояния /S=/R=0 если есть. | `k1533tm2__<doc_id>__p<page>__function-table__dff.<ext>` | `function_table`, `polarity`, `source_scan_page` |
| Timing table | Setup/hold, recovery/removal, min clock/pulse width, fmax, clock-to-Q, async-to-Q, условия нагрузки/температуры/питания. | `k1533tm2__<doc_id>__p<page>__timing-table__setup-hold.<ext>`; `...__timing-table__propagation.<ext>` | `setup_hold_recovery_removal`, `source_scan_page` |
| Timing diagram | Диаграммы CLK/D/S/R/Q timing. | `k1533tm2__<doc_id>__p<page>__timing-diagram__clock.<ext>` | `setup_hold_recovery_removal`, `polarity`, `source_scan_page` |
| DC/electrical | VIH/VIL/VOH/VOL/IOH/IOL/IIH/IIL/Icc, условия измерения. | `k1533tm2__<doc_id>__p<page>__dc-table__electrical.<ext>` | `supply`, `source_scan_page` |
| Package | Чертёж корпуса DIP14, код корпуса/ТУ/исполнение. | `k1533tm2__<doc_id>__p<page>__package__dip14.<ext>` | `package`, `source_scan_page` |

### 2.4 Missing timing contracts (must be closed by primary or remain blocked)

| Contract | Current state | Required primary evidence | If absent |
|---|---|---|---|
| Setup time (D before CLK) | Not primary-confirmed; secondary DM74ALS74A estimate present in spec but contradicted by note. | tSU with conditions. | Keep `missing`; do not claim verified. |
| Hold time (D after CLK) | Not primary-confirmed; conflicting secondary value. | tH with conditions. | Keep `missing`. |
| Recovery (async release to CLK) | Not primary-confirmed; conflicting secondary value. | tREC with conditions. | Keep `missing`. |
| Removal (CLK to async release) | Null/missing. | tREM with conditions. | Keep `missing`. |
| Min clock/pulse width | Not primary-confirmed; conflicting secondary value; min_pulse null. | tw(CLK), tw(S), tw(R) or equivalent. | Keep `missing`. |
| fmax / max clock | Not primary-confirmed; 34MHz secondary DM74ALS74A, 70MHz mentioned for TI SN74ALS74A, notes forbid 30/70/100 MHz as guarantee. | fmax/max clock with conditions. | Keep `missing`/not verified; no MHz guarantee. |
| Load conditions | Null. | Test/load conditions for timing table. | Keep unresolved. |

## 3. Source scan / citation format

Сканы/фото/PDF хранить в `chip_specs/evidence/primary/<type_id>/` (вне scope этого capture-пакета; здесь только шаблон). Не перезаписывать исходники без причины.

Именование:

```text
<type_id>__<doc_id>__p<page>__<kind>__<detail>.<ext>
```

- `<type_id>`: `k155tm2` или `k1533tm2`.
- `<doc_id>`: стабильный ASCII id, напр. `tu-<number>`, `passport-<maker>-<year>`, `datasheet-ussr-k155tm2`.
- `p<page>`: номер страницы/PDF/листа; `p000-cover` если нет номера.
- `<kind>`: `pinout`, `function-table`, `timing-table`, `timing-diagram`, `dc-table`, `package`, `cover`, `fullpage`, `photo`.
- `<ext>`: `pdf`, `png`, `jpg`, `tif`, `webp`.

Citation template:

```text
doc_id=<doc_id>; title=<название/ТУ/паспорт>; file=<repo-relative path or URL>; page=<page>; figure=<figure or ->; table=<table or ->; field=<evidence-field>; notes=<optional short note>
```

Правила citation:
- Каждое извлечённое поле требует page/figure/table, где оно присутствует.
- Локальный repo-relative путь предпочтителен; URL можно указать в notes.
- Secondary URL не записывать как `primary_source`.
- Нельзя ссылаться на весь документ без страницы/рисунка, если поле извлечено из конкретного места.

## 4. Forbidden claims (must not assert until primary capture+review)

- Нельзя помечать `k155tm2` или `k1533tm2` как `verified` / B-verified / primary-verified.
- Нельзя использовать 74xx/SN7474/DM74ALS74A/SN74ALS74A/74ALS74 numbers as verified facts for Soviet parts.
- Нельзя утверждать verified setup/hold/recovery/removal/min pulse/clock width/fmax.
- Нельзя принимать 30/70/100 MHz (или любой MHz rating из analog) как design guarantee для КР1533ТМ2.
- Нельзя закрывать отсутствующие VIH/VIL/VOH/VOL/IOH/IOL/fanout/load conditions оценками.
- Нельзя утверждать verified pinout/function table/polarity/supply/package без primary scan/page.
- Нельзя считать timing closure/BOM/frequency verified при `missing/secondary_only/blocked` обязательных полях.
- Нельзя использовать этот документ как основание для изменения runtime/S7/BOM generator behavior.

## 5. B-verified blockers (summary)

| Blocker | K155TM2 | K1533TM2 | Impact |
|---|---|---|---|
| No primary scan/page reference | Yes (`source_scan_page=missing`) | Yes (`source_scan_page=missing`) | Cannot mark any field primary/verified. |
| Setup/hold/recovery/removal/min pulse/fmax not primary-closed | Yes (`setup_hold_recovery_removal=missing`) | Yes (`setup_hold_recovery_removal=missing`) | Timing contract unverified; no timing closure. |
| 74xx/ALS estimates present in spec context | Yes: constraints contain SN7474-class setup/hold/fmax while notes reject adoption | Yes: constraints contain DM74ALS74A/SN74ALS74A-derived values while notes reject adoption; 30/70/100 MHz explicitly not a guarantee | Evidence interpretation conflict; requires primary capture+review before any promotion. |
| Supply contract incomplete for verification | Yes: VIH/VIL/IOH/IOL/fanout/load null | Yes: VIH/VIL/VOH/VOL/IOH/IOL/fanout/load/package power null | Full electrical contract not verified. |
| Pinout/function/polarity/package secondary-only | Yes | Yes | Cannot claim primary-verified identity/behavior/package. |
| RAS/CAS AC not applicable | N/A, blocked from assertion | N/A, blocked from assertion | Must not assert DRAM AC fields. |

**Overall: B-verified BLOCKED for both K155TM2 and K1533TM2.** No field may be promoted to primary/verified until primary passport/TU scans with page/figure/table citations are captured, transcribed, reconciled with existing spec inconsistencies, and reviewed.

---

## Источник: wave12-b-verified-source-capture

# Wave 12 / Owner A — шаблон захвата первичных источников для B-verified

Статус: **capture-template / planning**, не verified-claim.  
Назначение: практический шаблон съёмки/сканирования и транскрипции первичных источников для снятия блокировки B-verified по критичным типам. Документ не добавляет verified-данные и не заменяет первичный паспорт/ТУ.

## Граница

- B-verified заблокирован до получения первичного источника для каждого типа: заводской паспорт, ТУ, полный даташит производителя или эквивалентный первичный документ, достаточный для извлечения обязательных полей.
- Вторичные справочники, каталоги, энциклопедии, пересказы, аналоги 74xx/F/ALS/AS/LS, C#-эталон и «правдоподобные» оценки **не являются** primary evidence и не повышают статус до `verified`.
- Электрические значения, задержки, pinout, polarity, setup/hold/recovery/removal, RAS/CAS AC, supply, package и fan-out не выдумываются. Если поле отсутствует в первичном источнике, оно остаётся `missing`/`blocked`/`secondary_only` по правилам evidence-pack.
- Этот файл задаёт процесс захвата. Он не изменяет runtime, S7, BOM generator, `chip_specs/*.json` и `chip_specs/evidence/b-verified-requirements.json`.

Входные артефакты:
- `docs/b-verified-evidence-pack.md`
- `docs/archive/bv-intake.md`
- `chip_specs/evidence/b-verified-requirements.json`
- `docs/b-acceptance.md`
- `docs/json-schemas.md`

## 1. Обязательные поля evidence

Для каждого типа проверяются 8 полей (как в `b-verified-requirements.json`):

| Поле | Что должно быть в первичном источнике | Типичный артефакт |
|---|---|---|
| `pinout` | Номера выводов, имена/назначения, питание/земля, NC, ориентация корпуса. | Рисунок/таблица цоколевки, package top view/pin configuration. |
| `function_table` | Таблица истинности/режимов/операций/микрокоманд; для DRAM — режимы read/write/refresh/CAS before RAS и др., если есть в паспорте. | Function/truth/mode/operation table. |
| `polarity` | Active-low/high, фронт/уровень, инверсии, полярность переноса/управления. | Обозначения в pinout, таблице функций, timing diagram, условные обозначения. |
| `setup_hold_recovery_removal` | Setup/hold/recovery/removal/min pulse/clock width/fmax/timing constraints, если применимо. | Timing requirements table, timing diagram, switching characteristics notes. |
| `ras_cas_ac` | Для DRAM: RAS/CAS AC/timing contract (tRAC/tRAS/tRP/tCAS/tRCD/tCAC/tRC/tAA и др., только те, что есть в primary). Для не-DRAM: явно не применять; не утверждать RAS/CAS AC. | DRAM AC characteristics table, read/write/refresh timing diagrams. |
| `supply` | Питание, уровни VIH/VIL/VOH/VOL, токи/нагрузки, Icc/Idd, VPP для EPROM, абсолютные/предельные режимы — только поля, присутствующие в primary. | DC electrical characteristics, recommended operating conditions, absolute maximum ratings. |
| `package` | Тип корпуса, число выводов, чертёж/обозначение корпуса, вариант исполнения/ТУ, если указан. | Package outline, mechanical data, ordering/package table, cover/title page where package variant is stated. |
| `source_scan_page` | Явная ссылка на файл/URL + страница/рисунок/таблица, где извлечено поле. | Имя файла скана/фото + citation. |

## 2. Именование сканов/фото

Сохранять исходники в `chip_specs/evidence/primary/<type_id>/`. Не перезаписывать существующие файлы без явной причины; добавлять новый файл с датой/ревизией, если источник другой.

Формат имени:

```text
<type_id>__<doc_id>__p<page>__<kind>__<detail>.<ext>
```

Где:
- `<type_id>` — нижний регистр, как в `chip_specs/evidence/b-verified-requirements.json`: `k155la3`, `k1533ip3`, `k1533ip4`, `k1531ip3`, `k1531ip4`, `k1531ip16`, `k565ru5`, `k573rf2`, `k584vm1`, `k155tm2`, `k1533tm2`.
- `<doc_id>` — короткий стабильный идентификатор документа: `tu-<number>`, `passport-<maker>-<year>`, `datasheet-<maker>-<part>`, `scan-<archive>-<id>`. Только ASCII, `[a-z0-9-]`.
- `p<page>` — номер страницы в документе/PDF или листе скана. Для нескольких страниц: `p12-13`. Для обложки/без номера: `p000-cover`.
- `<kind>` — тип артефакта: `pinout`, `function-table`, `timing-table`, `timing-diagram`, `dc-table`, `ac-table`, `package`, `cover`, `fullpage`, `photo`.
- `<detail>` — короткий уточняющий slug: `dip14`, `read-cycle`, `mode-table`, `ras-cas`, `max-ratings`, `pin-config`.
- `<ext>` — `pdf`, `png`, `jpg`, `tif`, `webp`.

Примеры (шаблоны, не реальные файлы):

```text
chip_specs/evidence/primary/k565ru5/k565ru5__datasheet-ussr-k565ru5__p003__pinout__dip16.png
chip_specs/evidence/primary/k565ru5/k565ru5__datasheet-ussr-k565ru5__p007__ac-table__ras-cas.png
chip_specs/evidence/primary/k573rf2/k573rf2__tu-6ko348422-02__p005__timing-diagram__read-cycle.jpg
chip_specs/evidence/primary/k584vm1/k584vm1__scan-155la3-k584vm1__p004__function-table__microinstruction.png
```

Правила захвата:
- Скан/фото должен быть читаемым: видны номера страниц, названия таблиц/рисунков, единицы измерения, обозначения выводов.
- Для фото: ровный ракурс, без обрезанных краёв таблицы, без бликов на цифрах; при необходимости две фотографии одной страницы.
- Для PDF: сохранять исходный PDF и, при извлечении, PNG/JPG конкретной страницы/рисунка.
- Не редактировать значения в изображении. Допустима только обрезка/поворот для читаемости; оригинал сохранять.
- Рядом можно хранить `.txt`/`.md` заметку с тем же basename, но заметка не является primary source.

## 3. Формат цитаты

Каждое извлечённое поле должно иметь citation, пригодную для `primary_source` и для заметок в `chip_specs/<id>.json`.

Канонический формат строки citation:

```text
doc_id=<doc_id>; title=<название/ТУ/паспорт>; file=<repo-relative path or URL>; page=<page>; figure=<figure or ->; table=<table or ->; field=<evidence-field>; notes=<optional short note>
```

Правила:
- `doc_id` — тот же, что в имени файла.
- `file` — repo-relative путь к скану/PDF в `chip_specs/evidence/primary/...` или стабильный URL первичного источника. Если есть и локальный файл, и URL, указывать локальный файл первым, URL — в notes.
- `page` — обязательна, если в документе есть нумерация. Если нумерации нет, указать `p000-cover`/`sheet-N` и объяснить в notes.
- `figure`/`table` — номер/название рисунка или таблицы, если есть; иначе `-`.
- `field` — одно из обязательных полей evidence или более конкретный подтип (`supply.voh`, `ras_cas_ac.trac` и т.п.) в notes/spec; в `primary_source` достаточно привязки к evidence-полю.
- Цитата должна указывать именно на то место, где значение/таблица присутствует. Не ссылаться на весь документ без страницы/рисунка, если поле извлечено из конкретного места.

Пример шаблона citation (плейсхолдеры):

```text
doc_id=tu-example; title=ТУ ...; file=chip_specs/evidence/primary/k573rf2/k573rf2__tu-example__p005__timing-table__read-cycle.png; page=5; figure=-; table=3; field=setup_hold_recovery_removal; notes=read cycle timing parameters
```

## 4. Какие поля транскрибировать в evidence JSON

### 4.1 `chip_specs/evidence/b-verified-requirements.json`

Для каждого типа `<id>` обновлять только соответствующий объект в `types[]`:

| JSON-путь | Что писать | Запрет |
|---|---|---|
| `types[].b_verified_status` | `blocked`, пока не закрыты все обязательные primary поля и не пройден review. Менять только по процессу проекта. | Не ставить `verified` автоматически после одного скана. |
| `types[].fields.<field>.status` | `missing` / `secondary_only` / `blocked` / состояние, принятое процессом после primary extraction. При подтверждённом primary extraction фиксировать по принятому в проекте workflow. | Не повышать статус без citation на primary страницу/рисунок. |
| `types[].fields.<field>.primary_source` | Citation строка или структурированная ссылка по формату выше; `null`, если primary нет. | Не подставлять secondary URL как primary_source. |
| `types[].fields.<field>.forbidden` | Сохранять/уточнять запрет, если поле остаётся незакрытым. | Не удалять запреты, скрывая пробел. |

### 4.2 `chip_specs/<id>.json`

Транскрибировать только то, что явно присутствует в primary:

| Область spec | Что транскрибировать | Требование |
|---|---|---|
| `sources[]` | Добавить primary источник с doc id, страницей/рисунком/таблицей. | Явная страница/рисунок для каждого извлечённого поля. |
| `confidence` / `status` | Обновлять только после review и закрытия обязательных полей. | Не ставить `verified` при любых missing/blocked/secondary-only обязательных полях. |
| `pins[]` / `package` | Номера выводов, имена, направление, active level, тип корпуса, pin count, package code. | Только из primary pinout/package figure/table. |
| `functions[]` / truth tables / mode tables | Режимы, операции, коды, условия, выходы. | Не дополнять отсутствующие строки «по аналогии». |
| `delays` / `constraints` / timing fields | Только значения, явно указанные в primary timing table/diagram. | Не конвертировать analog/secondary числа; не угадывать единицы. |
| `electrical` / `power` / supply fields | VIH/VIL/VOH/VOL, токи, ёмкости, VCC/VPP, Icc/Idd и т.п., только если в primary. | Не заполнять отсутствующие min/typ/max нулями или оценками. |
| `notes` | Коротко фиксировать, что извлечено, откуда, и что осталось не извлечено. | Не писать «verified» без закрытого evidence-pack. |

### 4.3 Политика статусов

- `missing` — поля/источника нет.
- `secondary_only` — есть вторичный источник, но нет primary scan/page.
- `blocked` — нельзя подтвердить до primary evidence или поле противоречиво/неполно; также для неприменимых RAS/CAS AC у не-DRAM — не утверждать AC.
- Любое повышение в сторону verified требует: primary citation с page/figure/table, извлечённые значения, согласованное обновление evidence JSON + spec + review.

## 5. Карточки захвата по типам

Ниже для каждого типа указаны нужные страницы/таблицы/рисунки, именование и поля транскрипции. Это шаблон захвата: он не утверждает наличие этих данных.

### 5.1 K155LA3 (`k155la3`, TTL, 4×2И-НЕ)

| Область | Что нужно захватить | kind/detail | Транскрипция |
|---|---|---|---|
| Pinout | Цоколевка DIP14, номера выводов, VCC/GND, входы/выходы 4 элементов. | `pinout__dip14` | `pins[]`, `package.pin_count/type`, evidence `pinout`, `package`, `polarity`. |
| Function table | Таблица истинности NAND2/элемента, состояния входов/выходов. | `function-table__nand2` | `functions[]`, evidence `function_table`, `polarity`. |
| Timing | Таблица задержек переключения/диаграмма, условия нагрузки; если в primary нет setup/hold/recovery/removal — зафиксировать явную неприменимость/отсутствие только по primary. | `timing-table__propagation`, `timing-diagram__io` | `delays`, `constraints`, evidence `setup_hold_recovery_removal`. |
| AC/DC | DC electrical characteristics: VOH/VOL/VIH/VIL/IIH/IIL/IOH/IOL/Icc, условия измерения. | `dc-table__electrical` | `electrical`, `power`, evidence `supply`. |
| Package | Чертёж/обозначение корпуса 201.14-1/201.14-8 или эквивалент, размерность/исполнение, если в primary. | `package__dip14` | `package`, evidence `package`. |

Evidence JSON поля: `pinout`, `function_table`, `polarity`, `setup_hold_recovery_removal`, `ras_cas_ac` (не DRAM; не утверждать), `supply`, `package`, `source_scan_page`.

### 5.2 K1533IP3 (`k1533ip3`, ALU 181-class)

| Область | Что нужно захватить | kind/detail | Транскрипция |
|---|---|---|---|
| Pinout | Цоколевка DIP24, A/B/S/M/Cn, F, A=B, P/G или эквивалентные выводы, питание. | `pinout__dip24` | `pins[]`, `package`, evidence `pinout`, `package`, `polarity`. |
| Function table | Таблица операций АЛУ: коды S, M, Cn, режимы логики/арифметики, выходы/перенос. | `function-table__alu-ops` | `functions[]`, mode/op table notes, evidence `function_table`, `polarity`. |
| Timing | Задержки по путям A/B/S/M/Cn -> F/P/G/Cn+4 и условия нагрузки. | `timing-table__propagation`, `timing-diagram__paths` | `delays`, evidence `setup_hold_recovery_removal` (применимость/contract по primary). |
| AC/DC | VOH/VOL/VIH/VIL/IIH/IIL/IOH/IOL/Icc, входные/выходные нагрузки. | `dc-table__electrical` | `electrical`, `power`, evidence `supply`. |
| Package | Корпус DIP24, вариант ТУ/исполнения. | `package__dip24` | `package`, evidence `package`. |

Evidence JSON поля: все 8; `ras_cas_ac` не применим к не-DRAM, не утверждать AC.

### 5.3 K1533IP4 (`k1533ip4`, CLA 182-class)

| Область | Что нужно захватить | kind/detail | Транскрипция |
|---|---|---|---|
| Pinout | Цоколевка DIP16, P/G входы, Cn, Cn+x/y/z, P*/G* или эквивалент, питание. | `pinout__dip16` | `pins[]`, `package`, evidence `pinout`, `package`, `polarity`. |
| Function table | Таблица/уравнения CLA, поведение переносов, условия генерации/распространения. | `function-table__cla` | `functions[]`, notes, evidence `function_table`, `polarity`. |
| Timing | Задержки P/G/Cn -> Cn+x/y/z/P*/G* по primary. | `timing-table__carry-paths` | `delays`, evidence `setup_hold_recovery_removal`. |
| AC/DC | DC electrical characteristics. | `dc-table__electrical` | `electrical`, `power`, evidence `supply`. |
| Package | Корпус DIP16, вариант ТУ/исполнения. | `package__dip16` | `package`, evidence `package`. |

Evidence JSON поля: все 8; `ras_cas_ac` не DRAM.

### 5.4 K1531IP3 (`k1531ip3`, F-series ALU)

| Область | Что нужно захватить | kind/detail | Транскрипция |
|---|---|---|---|
| Pinout | Полная цоколевка DIP24. Текущий spec имеет пустой pinout — нужен primary рисунок/таблица выводов. | `pinout__dip24` | `pins[]`, `package`, evidence `pinout`, `package`, `polarity`. |
| Function table | Таблица операций/кодов АЛУ, выходы, перенос. | `function-table__alu-ops` | `functions[]`, evidence `function_table`, `polarity`. |
| Timing | Таблица задержек по путям; не переносить 74F181. | `timing-table__propagation` | `delays`, evidence `setup_hold_recovery_removal`. |
| AC/DC | Полный DC contract: уровни, токи, Icc, нагрузки. | `dc-table__electrical` | `electrical`, `power`, evidence `supply`. |
| Package | DIP24, обозначение корпуса/ТУ. | `package__dip24` | `package`, evidence `package`. |

Evidence JSON поля: все 8; особое внимание `pinout`, `function_table`, `source_scan_page` — сейчас missing.

### 5.5 K1531IP4 (`k1531ip4`, F-series CLA)

| Область | Что нужно захватить | kind/detail | Транскрипция |
|---|---|---|---|
| Pinout | Полная цоколевка DIP16. Не брать analog 74F182 pin map как Soviet fact. | `pinout__dip16` | `pins[]`, `package`, evidence `pinout`, `package`. |
| Function table | CLA equations/table, carry polarities, P*/G* поведение по primary. | `function-table__cla` | `functions[]`, evidence `function_table`, `polarity`. |
| Timing | Задержки переносов/выходов. | `timing-table__carry-paths` | `delays`, evidence `setup_hold_recovery_removal`. |
| AC/DC | Soviet DC/electrical contract; не копировать 74F182 IOH/IOL/fanout. | `dc-table__electrical` | `electrical`, `power`, evidence `supply`. |
| Package | DIP16, корпус/ТУ. | `package__dip16` | `package`, evidence `package`. |

Evidence JSON поля: все 8; `supply` сейчас missing — не закрывать аналогом.

### 5.6 K1531IP16 (`k1531ip16`, F-series carry/lookahead, provisional)

| Область | Что нужно захватить | kind/detail | Транскрипция |
|---|---|---|---|
| Pinout | Полная цоколевка 24-pin, назначение каждого вывода. | `pinout__24pin` | `pins[]`, `package.pin_count`, evidence `pinout`, `package`. |
| Function table | Таблица функций, группировка переносов, поведение выходов. | `function-table__carry` | `functions[]`, evidence `function_table`. |
| Timing | Любые задержки/условия, явно указанные в primary. | `timing-table__propagation` | `delays`, evidence `setup_hold_recovery_removal`. |
| AC/DC | VCC/VIH/VIL/VOH/VOL/IOH/IOL/Icc/fanout по primary. | `dc-table__electrical` | `electrical`, `power`, evidence `supply`. |
| Package | 24-pin package drawing/code/ТУ. | `package__24pin` | `package`, evidence `package`. |

Evidence JSON поля: все 8; большинство полей missing/provisional — не использовать AS882/ACT11882/74F882 как verified facts.

### 5.7 K565RU5 (`k565ru5`, DRAM 64K×1)

| Область | Что нужно захватить | kind/detail | Транскрипция |
|---|---|---|---|
| Pinout | Цоколевка DIP16, A0-A7 multiplexed, DI/DO, /RAS,/CAS,/WE, VCC/GND, NC. | `pinout__dip16` | `pins[]`, `package`, evidence `pinout`, `package`, `polarity`. |
| Function table | Таблица режимов DRAM: read, write, read-modify-write, /RAS-only refresh, /CAS-before-/RAS refresh, hidden refresh, page mode — только те режимы, что явно есть в primary. | `function-table__dram-modes` | `functions[]`, notes/mode table, evidence `function_table`, `polarity`. |
| Timing diagram/table | Timing diagrams для read/write/refresh cycles; timing requirements: tASR/tRAH/tASC/tCAH/tCRP/tRCS/tWCR/tRCD и др., только если в primary. | `timing-diagram__read-cycle`, `timing-diagram__write-cycle`, `timing-diagram__refresh`, `timing-table__ac` | `constraints`, `delays`, evidence `setup_hold_recovery_removal`, `ras_cas_ac`. |
| AC/DC | AC characteristics: tRAC/tCAC/tAA/tRAS/tRP/tCAS/tRCD/tRC/tPC и др. по speed grade; DC: VIH/VIL/VOH/VOL/IIL/IOL/IOH/Idd/leakage/Cin/Cout. | `ac-table__ras-cas`, `dc-table__electrical` | `delays`, `electrical`, `power`, evidence `ras_cas_ac`, `supply`. |
| Package | DIP16 package outline, marking/speed grade dots если в primary. | `package__dip16` | `package`, notes, evidence `package`. |

Evidence JSON поля: все 8; `ras_cas_ac` и `setup_hold_recovery_removal` критичны — не считать timing.json verified без полного primary AC.

### 5.8 К573РФ2 / K573RF2 (`k573rf2`, EPROM 2K×8)

| Область | Что нужно захватить | kind/detail | Транскрипция |
|---|---|---|---|
| Pinout | Цоколевка DIP24 с UV window: A0-A10, D0-D7, /CE, /OE/VPP или /PGM в зависимости от primary, VCC/GND. Текущий spec pins пустой. | `pinout__dip24` | `pins[]`, `package`, evidence `pinout`, `package`, `polarity`. |
| Function table | Таблица режимов: read, output disable, standby, program, program verify, inhibit — только как в primary. | `function-table__modes` | `functions[]`, mode table, evidence `function_table`, `polarity`. |
| Timing diagram/table | Read cycle timing: tACC/tCE/tOE/tDF/tOH; programming timing: tPW/tAS/tDS/tDH/tOES и др., если есть. | `timing-diagram__read-cycle`, `timing-table__read`, `timing-table__program` | `delays`, `constraints`, evidence `setup_hold_recovery_removal`. |
| AC/DC | DC/read/program electrical: VCC, VPP, VIH/VIL/VOH/VOL, Icc, Ipp, leakage, load conditions. | `dc-table__read`, `dc-table__program` | `electrical`, `power`, evidence `supply`. |
| Package | DIP24 with UV window, mechanical drawing/package code. | `package__dip24-uv` | `package`, evidence `package`. |

Evidence JSON поля: все 8; `pinout` missing, `function_table`/`polarity` blocked — не утверждать CE/OE/WR polarity без primary.

### 5.9 К584ВМ1 / K584VM1 (`k584vm1`, 4-bit CPU slice, I2L)

| Область | Что нужно захватить | kind/detail | Транскрипция |
|---|---|---|---|
| Pinout | Полная цоколевка, число выводов, назначение всех сигналов, питание/инжектор/шины. Текущий spec pin_count null, pins пустой. | `pinout__package` | `pins[]`, `package.pin_count/type`, evidence `pinout`, `package`, `polarity`. |
| Function table | Таблица микрокоманд/операций/ALU functions/register model/управляющих полей — только то, что извлечено из primary. Не сводить к «459 операций» без извлечения. | `function-table__microinstructions`, `function-table__alu` | `functions[]`, notes, evidence `function_table`. |
| Timing diagram/table | Timing requirements/characteristics: setup/hold, clock, propagation, fmax/cycle constraints как в primary. Различать cycle и gate delay. | `timing-table__ac`, `timing-diagram__clock` | `delays`, `constraints`, `cycle` (с пометкой, что cycle != gate delay), evidence `setup_hold_recovery_removal`. |
| AC/DC | DC characteristics: уровни, токи по группам выводов, injection current, Icc/power. | `dc-table__electrical`, `dc-table__io-groups` | `electrical`, `power`, evidence `supply`. |
| Package | Корпус, число выводов, mechanical/package drawing. | `package__dip` | `package`, evidence `package`. |

Evidence JSON поля: все 8; большинство missing — не утверждать pinout/microcode/package/fmax без primary.

### 5.10 К155ТМ2 / K155TM2 (`k155tm2`, dual D flip-flop, 7474-class)

| Область | Что нужно захватить | kind/detail | Транскрипция |
|---|---|---|---|
| Pinout | Цоколевка DIP14: D, C, /S, /R, Q, /Q для двух триггеров, VCC/GND. | `pinout__dip14` | `pins[]`, `package`, evidence `pinout`, `package`, `polarity`. |
| Function table | Таблица истинности/режимов DFF: D, CLK edge, /S, /R, Q, /Q, запрещённые состояния. | `function-table__dff` | `functions[]`, evidence `function_table`, `polarity`. |
| Timing diagram/table | Setup/hold, recovery/removal для async S/R, min clock/pulse width, clock-to-Q, async-to-Q, fmax — только primary. | `timing-table__setup-hold`, `timing-table__propagation`, `timing-diagram__clock` | `constraints`, `delays`, evidence `setup_hold_recovery_removal`. |
| AC/DC | VOH/VOL/VIH/VIL/IIH/IIL/IOH/IOL/Icc/Isc, power. | `dc-table__electrical` | `electrical`, `power`, evidence `supply`. |
| Package | DIP14 201.14-1/201.14-8 или эквивалент по primary. | `package__dip14` | `package`, evidence `package`. |

Evidence JSON поля: все 8; `setup_hold_recovery_removal` missing — не подставлять 74xx estimates.

### 5.11 КР1533ТМ2 / K1533TM2 (`k1533tm2`, dual D flip-flop, 74ALS74-class)

| Область | Что нужно захватить | kind/detail | Транскрипция |
|---|---|---|---|
| Pinout | Цоколевка DIP14: D, C, /S, /R, Q, /Q, VCC/GND. | `pinout__dip14` | `pins[]`, `package`, evidence `pinout`, `package`, `polarity`. |
| Function table | Таблица истинности/режимов DFF. | `function-table__dff` | `functions[]`, evidence `function_table`, `polarity`. |
| Timing diagram/table | Setup/hold, recovery/removal, min pulse, clock-to-Q, async-to-Q, fmax guarantee — только primary. | `timing-table__setup-hold`, `timing-table__propagation`, `timing-diagram__clock` | `constraints`, `delays`, evidence `setup_hold_recovery_removal`. |
| AC/DC | Полный electrical contract: VIH/VIL/VOH/VOL/IOH/IOL/IIH/IIL/Icc и др. | `dc-table__electrical` | `electrical`, `power`, evidence `supply`. |
| Package | DIP14, обозначение корпуса/ТУ. | `package__dip14` | `package`, evidence `package`. |

Evidence JSON поля: все 8; `setup_hold_recovery_removal` missing, `supply` incomplete secondary-only — не брать 74ALS74 estimates или MHz ratings как design guarantee.

## 6. Чеклист «можно / нельзя помечать verified»

### Можно помечать поле/тип как primary-verified только если

- [ ] Есть первичный источник: заводской паспорт, ТУ, полный даташит производителя или эквивалентный первичный документ.
- [ ] Сохранён читаемый скан/фото/PDF страницы, где находится поле; файл назван по convention из раздела 2.
- [ ] Citation заполнен: `doc_id`, `title`, `file`, `page`, `figure/table`, `field`.
- [ ] Значение/таблица извлечены буквально из primary; единицы, условия измерения и speed grade/variant сохранены.
- [ ] Для каждого обязательного поля типа есть primary citation или явная отметка, что поле отсутствует в primary и почему оно остаётся blocked/missing.
- [ ] `chip_specs/evidence/b-verified-requirements.json` и `chip_specs/<id>.json` обновлены согласованно.
- [ ] Прошёл review evidence-pack: нет secondary-only gaps по обязательным полям.
- [ ] Метаданные/валидация/тесты, затронутые типом, зелёные.

### Нельзя помечать verified если

- [ ] Нет первичного скана/страницы/рисунка/таблицы для поля.
- [ ] Источник только secondary: каталог, справочник, энциклопедия, пересказ, форум, аналог 74xx/F/ALS/AS/LS, C#-эталон.
- [ ] Число/пин/полярность/режим перенесены «по аналогии» или «правдоподобно».
- [ ] Для DRAM K565RU5 нет полного AC/timing contract — нельзя ставить verified timing/timing.json closure.
- [ ] Для K573RF2 pinout/function/polarity/timing извлечены не из primary page/figure.
- [ ] Для K584VM1 нет primary pinout/microinstruction/timing/package — cycle не заменяет gate delay.
- [ ] Для DFF (K155TM2/K1533TM2) setup/hold/recovery/removal/min pulse/fmax взяты из 74xx/ALS estimates.
- [ ] Для F-series (K1531IP3/IP4/IP16) pinout/function/supply/package взяты из 74F/AS882/ACT11882 аналогов.
- [ ] Любое обязательное поле остаётся `missing`, `secondary_only` или `blocked`.
- [ ] Изменение не прошло review или ломает schema/validation/tests.

## 7. Минимальный workflow захвата

1. Выбрать тип из `chip_specs/evidence/b-verified-requirements.json`.
2. Найти первичный документ (паспорт/ТУ/полный datasheet производителя). Зафиксировать `doc_id`.
3. Сохранить скан/PDF/фото в `chip_specs/evidence/primary/<type_id>/` по naming convention.
4. Для каждого обязательного поля извлечь страницу/рисунок/таблицу; записать citation.
5. Транскрибировать значения в `chip_specs/<id>.json` только из primary. Не заполнять пробелы оценками.
6. Обновить `fields.<field>.status` и `primary_source` в `chip_specs/evidence/b-verified-requirements.json`.
7. Обновить `docs/b-verified-evidence-pack.md` при изменении статуса evidence.
8. Прогнать валидацию/тесты, затронутые типом; запросить review.
9. Только после закрытия всех обязательных полей и review рассматривать снятие B-verified block для данного типа.

