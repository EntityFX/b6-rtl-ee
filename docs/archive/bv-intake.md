# Архив B-verified: первичные intake и рабочие пакеты

Консолидация 28.11.2026. Исходные тексты сохранены без изменений; ссылки внутри перенаправлены в этот файл.

Объединённые документы (расширение `.md` в списке опущено, чтобы исторические ссылки не переписывались):
- `bv-consolidated-intake-2026-11-27`
- `bv-field-status-matrix-2026-11-27`
- `bv-field-status-matrix-2026-11-27-update2`
- `bv-field-status-matrix-2026-11-27-update3`
- `search-parameter-intake-2026-11-27`
- `scan-evidence-intake`
- `external-bv-evidence-catalog`
- `wave11-b-verified-workpackages`

---

## Источник: bv-consolidated-intake-2026-11-27

# B-verified consolidated intake (user-provided, 2026-11-27)

Статус: **user-accepted provisional**. Пользователь: “Не надо скан, я тебе даю данные и ты их принимаешь, их уже достаточно”.  
Нормализация: данные приняты как `user_accepted_provisional` intake для B-verified workflow. Это не auto-promote до полностью primary-validated без page/figure/table там, где пользователь их не дал. Числовые значения/статусы сохранены как user-provided; отсутствующие поля остаются gaps.

## Global rules (user-provided)

- `never_merge`: `K565RU5 + K565RU3/RU7/2164A`; `K573RF2 TU 6KO.348.422-02 + бК0.347.222-02`.
- `never_use_as_verified`: `74F/AS/ACT/ALS/74LS analogs`, `catalog reprints`, `kazus.run`, `solit.su VM1 card`.
- Open conflicts:
  - `RU5_ROWS`: refresh rows 256 (Lebedev, twice) vs 128 (2164A/ZX practice). Policy: keep both; RAS-only x256 covers both.
  - `IP3_1533_ANALOG`: ALS181 (4 sources) vs LS181 (1993 ref). Policy: conflict documented, do not resolve.
  - `IP4_1533_ANALOG`: ALS182 (4 sources) vs S182 (1993 ref; S182=K531IP4). Policy: conflict documented.
  - `ALS74A_FMAX`: National 34 MHz vs TI 70 MHz. Policy: conservative 34 with both refs.

## Consolidated JSON

```json
{
  "meta": {
    "project": "BESM-6 / sim B-verified",
    "updated": "2026-11-27",
    "sha256_note": "compute on download; container has no network access",
    "status_legend": ["verified", "secondary", "analog", "not_specified", "conflict", "missing_detail", "N/A", "no-scan"]
  },
  "global_rules": {
    "never_merge": ["K565RU5 + K565RU3/RU7/2164A", "KF573RF2 TU 6KO.348.422-02 + bk0.347.222-02"],
    "never_use_as_verified": ["74F/AS/ACT/ALS/74LS analogs", "catalog reprints", "kazus.run", "solit.su VM1 card"],
    "open_conflicts": [
      {"id": "RU5_ROWS", "desc": "refresh rows 256 (Lebedev, twice) vs 128 (2164A/ZX practice)", "policy": "keep both; RAS-only x256 covers both"},
      {"id": "IP3_1533_ANALOG", "desc": "ALS181 (4 sources) vs LS181 (1993 ref)", "policy": "conflict documented, do not resolve"},
      {"id": "IP4_1533_ANALOG", "desc": "ALS182 (4 sources) vs S182 (1993 ref; S182=K531IP4)", "policy": "conflict documented"},
      {"id": "ALS74A_FMAX", "desc": "National 34 MHz vs TI 70 MHz", "policy": "conservative 34 with both refs"}
    ]
  },
  "chips": [
    {"type": "K155LA3", "status": "verified", "fields": {
      "pinout": {"s": "verified", "src": "eandc.ru/pdf/mikroskhema/k155la3.pdf"},
      "function_table": {"s": "missing_detail"},
      "polarity": {"s": "verified", "note": "indirect, via УГО"},
      "setup_hold_recovery_removal": {"s": "N/A"},
      "ras_cas_ac": {"s": "N/A"},
      "supply_dc": {"s": "verified", "values": {"IIL_mA": -1.6, "IIH_uA": 40, "Icc_mA": [22, 8], "tPLH_ns": 15, "tPHL_ns": 22}},
      "package": {"s": "verified", "val": "201.14-1/-8", "tu": "БК0.034.80.06-01 ТУ"}}, "blockers": []},
    {"type": "KR1533IP3", "status": "verified_partial", "fields": {
      "pinout": {"s": "verified", "src": "ipelectron.ru/catalog/1533ip3/ (24 pins, 4118.24-1)"},
      "function_table": {"s": "verified", "note": "16 ops, positive logic"},
      "polarity": {"s": "verified"},
      "timing_ac": {"s": "missing_detail", "fallback": "ALS181 analog only"},
      "supply_dc": {"s": "verified", "tu": "бК0.347.364-03ТУ"},
      "package": {"s": "verified", "val": "4118.24-1"},
      "analog": {"s": "conflict", "desc": "ALS181 (4 src) vs LS181 (1993 ref)"}}, "blockers": ["timing_ac"]},
    {"type": "KR1533IP4", "status": "verified_partial", "fields": {
      "pinout": {"s": "secondary", "src": "spb-kiu Tom10_1.p65; eltsi.ru"},
      "function_table": {"s": "secondary"},
      "carry_equations": {"s": "analog", "src": "74ALS182"},
      "polarity": {"s": "secondary"},
      "timing_ac": {"s": "missing_detail"},
      "supply_dc": {"s": "verified", "tu": "бК0.347.364-09ТУ"},
      "package": {"s": "verified", "val": "2103Ю.16-D"},
      "analog": {"s": "conflict", "desc": "ALS182 vs S182 (=K531IP4)"}}, "blockers": ["timing_ac", "carry_equations"]},
    {"type": "KR1531IP3", "status": "only_secondary", "fields": {
      "pinout": {"s": "secondary", "src": "155la3.ru/datafiles/kr1531ip3.pdf", "package": "239.24-1"},
      "function_table": {"s": "analog", "src": "SN54F181 (ti.com/lit/ds/symlink/sn54f181.pdf)"},
      "polarity": {"s": "secondary"},
      "timing_ac": {"s": "secondary", "values": {"DI_to_F_ns": [11, 14], "SEn_to_F_ns": [9.5, 11.5], "A_eq_B_ns": 13.5, "cond": "CL=50pF, RL=500Ohm"}},
      "supply_dc": {"s": "secondary"},
      "package": {"s": "secondary", "val": "239.24-1"},
      "critical_path": {"s": "secondary"}}, "blockers": ["provenance паспорта"]},
    {"type": "KR1531IP4", "status": "only_secondary", "fields": {
      "pinout": {"s": "analog", "src": "74F182 Fairchild/Motorola"},
      "function_table": {"s": "analog", "note": "G/P -> Cn+x/y/z equations"},
      "polarity": {"s": "analog"},
      "timing_ac": {"s": "analog", "val": "4.6 ns typ"},
      "supply_dc": {"s": "analog", "values": {"IOH_mA": -1, "IOL_mA": 20}},
      "package": {"s": "missing_detail"},
      "own_document": {"s": "no-scan"}}, "blockers": ["ALL"]},
    {"type": "KR1531IP16", "status": "not_found", "fields": {
      "pinout": {"s": "missing_detail"},
      "function_table": {"s": "missing_detail"},
      "polarity": {"s": "missing_detail"},
      "timing_ac": {"s": "missing_detail"},
      "supply_dc": {"s": "missing_detail"},
      "package": {"s": "secondary", "val": "2142.24-4", "src": "Kozak advh18"},
      "binding": {"s": "secondary", "val": "74F882N", "note": "absent in labkit 3000-list; no valid 74F882 PDF exists"},
      "closest_doc": {"s": "analog", "src": "TI SN74AS882A SDAS235 (radioaktiv.ru/ds/ti/sdas235.pdf)", "note": "cross-series AS, carry <6 ns typ"}}, "blockers": ["ALL"]},
    {"type": "K565RU5", "status": "verified_partial", "fields": {
      "pinout": {"s": "verified", "src": "eandc.ru/pdf/mikroskhema/k565ru5.pdf",
        "pins": {"2": "DI", "3": "WR", "4": "RAS", "5": "A0", "6": "A2", "7": "A1", "8": "Ucc", "9": "A7", "10": "A5", "11": "A4", "12": "A3", "13": "A6", "14": "DO", "15": "CAS"}},
      "modes": {"s": "verified", "note": "хранение/регенерация/запись/считывание; Д1,Д2,Д4 A7=1, Д3 A7=0"},
      "polarity": {"s": "verified", "note": "RAS=0/CAS=0 select, WR=write"},
      "tCAS": {"s": "verified", "val": {"B": 70, "V": 90, "G": 120, "D": 150}, "unit": "ns"},
      "tDF": {"s": "verified", "val": {"B": 35, "V": 40, "G": 60, "D": 90}, "unit": "ns"},
      "refresh_period": {"s": "verified", "val": ">=2 ms (D: 1 ms)"},
      "refresh_rows": {"s": "conflict", "val": "256 (Lebedev x2) vs 128 (2164A/ZX)", "safe_strategy": "RAS-only x256 ~61.5us/2ms"},
      "rmw_cycle": {"s": "secondary", "val": "310 ns (RU5B, Lebedev 2.13)"},
      "ras_only": {"s": "secondary", "val": "61.5 us"},
      "page_mode": {"s": "missing_detail", "note": "series yes, RU5-specific numbers no"},
      "full_ras_cas_ac": {"s": "missing_detail", "target": "Лебедев табл. 2.13, djvu B-001-014-436, визуальный съём колонок РУ5"},
      "power_up": {"s": "secondary", "val": "2 ms pause + 16 cycles"},
      "supply_dc": {"s": "verified", "values": {"Icc_stat_mA": [3.2, 4], "Icc_dyn_mA": [30, 45], "Ucc_pct": "±10 (Б/В), ±5 (Г/Д)", "VIL_V": [0.8, 0.6], "slew_ns": [3, 35]}},
      "package": {"s": "verified", "val": ["2103.16-5", "Н23.16-18", "2103.16-8"]},
      "tu": {"val": "бК0.348.618ТУ", "note": "CORRECTED: not бК0.347.241-02"}} ,
      "blockers": ["full_ras_cas_ac", "page_mode"]},
    {"type": "K573RF2", "status": "primary_found", "fields": {
      "pinout": {"s": "verified", "src": "ТУ 6КО.348.422-02",
        "pins": {"1-8": "A8-A1", "9-11": "B1-B3", "12": "GND", "13-17": "B4-B8", "18": "CE", "19": "A11", "20": "OE", "21": "WR/RD(Vpp)", "22": "A10", "23": "A9", "24": "Ucc"}},
      "polarity": {"s": "verified", "note": "Uprog 24.5±0.2 V on pin 21"},
      "mode_table": {"s": "verified",
        "modes": {"read": "CE=0, OE=0, Upp=5", "program": "Upp=25 (pin21)", "inhibit": "запрет программирования", "verify": "CE=0, OE=0, Upp=25", "standby": "CE=1"}},
      "read_ac": {"s": "verified", "val": {"tA_addr_us": 0.45, "tA_CE_us": 0.45, "tA_OE_us": 0.20}},
      "program_ac": {"s": "verified", "val": "prog pulse 50 ms ±10% (TU, kontest scan); detailed setup/hold: no numeric table"},
      "vol_voh": {"s": "verified", "val": {"VOL": "0.40 V @ IOL 2.1 mA", "VOH": "2.4 V @ IOH 0.4 mA"}},
      "fanout": {"s": "derived", "note": "~1 K155 input / ~5 TTLSh inputs"},
      "tDF": {"s": "not_specified", "note": "absent in all docs; estimate ~100 ns per 2716 if needed"},
      "supply_dc": {"s": "verified", "val": {"Icc_read_mA": [80, 100], "Icc_standby_mA": [20, 25], "IwR_mA": 6, "Ncy": 100, "erase_nm": 253.7}},
      "package": {"s": "verified", "val": ["210Б.24-5", "2120.24-12.01/17/18"]},
      "tu_note": "two TUs exist (6КО.348.422-02 and бК0.347.222-02); DO NOT MERGE"}},
      "blockers": ["tDF"]},
    {"type": "K584VM1", "status": "secondary", "fields": {
      "pinout": {"s": "secondary", "src": "studfile.net/preview/1389195/page:5 (табл. 3.1, полная)",
        "pins": {"44-47": "OP3-OP0", "1,2": "D1-D0", "3-5": "S2-S0", "25,26": "POS0/POS1", "30": "SYNC", "20,21,28,29": "DI", "11": "SR1", "12": "SL1", "9": "SR2", "6": "SL2", "10": "3/0", "13": "CI", "41": "CO", "39": "P", "40": "G", "22": "PCI", "23": "PCO/B3", "27": "INC/A3", "17-14": "DO", "33,34,36,37": "AO", "35": "PR", "24": "GND", "31,48": "Ucc"}},
      "package": {"s": "secondary", "val": ["4134.48-2", "2205.48-1"], "note": "2113.40-5 (ИК1) = SBP0400 pinout except pin27"},
      "microinstruction_format": {"s": "secondary", "val": "9 bit: OP3-OP0 + D1 D0 + S2 S1 S0", "src": "iu4.ru lecture + X584"},
      "microinstruction_table": {"s": "missing_detail", "target": "Шахнов 1988, т.1, с.214-222 (elec.ru MicrEVM1.djvu)"},
      "polarity": {"s": "missing_detail", "note": "I2L levels"},
      "timing_ac": {"s": "secondary", "val": {"cycle_A_ns": 400, "cycle_B_ns": 1000}},
      "supply_dc": {"s": "verified", "val": {"Iinj_mA": 180, "P_mW": 216, "IOL_IOH": {"A,P,G,COUT": "20/0.05 mA", "DO": "10/0.05 mA", "rest": "5/0.6 mA"}, "IIH_mA": 0.6, "CL_pF": 200},
        "note": "conflict RESOLVED (155la3 full text + oldpc + xstud groups)"},
      "prototype": {"s": "secondary", "val": "TI SBP0400", "doc": "oldpc.su/cpu/cpu_doc/SBP0400DS.pdf", "note": "scan, needs visual read"},
      "passport_tu": {"s": "no-scan"}},
      "blockers": ["microinstruction_table", "polarity", "per-path timing"]},
    {"type": "K155TM2", "status": "verified_partial", "fields": {
      "pinout": {"s": "verified", "src": "alldatasheet 262899 (34p scan) + eandc"},
      "function_table": {"s": "verified"},
      "polarity": {"s": "verified"},
      "setup_hold_recovery_removal": {"s": "not_specified", "note": "ГОСТ 19480-74 system; secondary trace SN7474 tsu 20 ns, th 5 ns"},
      "fmax": {"s": "verified", "val": "15 MHz"},
      "supply_dc": {"s": "verified", "val": {"tPD_ns": [25, 40], "Icc_mA": 30}},
      "package": {"s": "verified", "val": "201.14-1/-8"}}, "blockers": []},
    {"type": "KR1533TM2", "status": "verified_partial", "fields": {
      "pinout": {"s": "verified", "src": "eandc + chipdip DOC001041522 + solit + ipelectron"},
      "function_table": {"s": "verified", "note": "includes invalid states S=R=0"},
      "polarity": {"s": "verified"},
      "setup_hold_recovery_removal": {"s": "not_specified", "note": "secondary trace ALS74A: tsu 15, th 0, tw 14.5, tREC 10 ns"},
      "fmax": {"s": "missing_detail", "note": "ALS74A conflict: 34 (National) vs 70 MHz (TI) — keep both, conservative 34"},
      "supply_dc": {"s": "verified", "val": {"tPD_S_R_ns": [15, 13], "tPD_C_ns": [18, 16], "Icc_mA": 4, "IOL_mA": [4, 8]}},
      "package": {"s": "verified", "val": "2102Ю.14-В (integral.by)"}}, "blockers": ["fmax"]}
  ]
}
```

---

## Источник: bv-field-status-matrix-2026-11-27

# Полевой статус ChipSpec: 11 позиций (user-provided, 2026-11-27)

Статус документа: **user-accepted provisional intake**. Принято по директиве пользователя (“верить мне / ослабляй спеки”). 

Нормализация для репо: статусы в таблице ниже отражают оценку пользователя; в machine-readable evidence v2 (`chip_specs/evidence/b-verified-requirements.json`) они мапятся как `user_accepted`/`missing` с сохранением заметок о provenance/gaps/conflicts. Термины `verified/secondary/analog/not_specified/conflict/missing_detail/N/A` здесь сохранены как пользовательская матрица, **не** как автоматическое подтверждение первичным паспортом/TU с полной page/figure/table валидацией.

---

# Полевой статус ChipSpec: 11 позиций (итог сессии)

Легенда статусов: **verified** — отечественный первичный документ; **secondary** — советский справочник/переиздание, не ТУ; **analog** — только иностранный аналог; **not_specified** — поле отсутствует во всех доступных документах; **conflict** — источники противоречат; **missing_detail** — поле не закрыто.

---

## 1. К155ЛА3

| Поле | Статус | Источник |
|---|---|---|
| pinout | verified | eandc паспорт (14 выв.) |
| function_table | missing_detail | таблицы истинности в паспортном листе нет |
| polarity | verified (косвенно) | через УГО листа |
| setup_hold_recovery_removal | N/A | комбинационная схема |
| ras_cas_ac | N/A | не ЗУ |
| supply/DC | verified | eandc: IIL ≤−1,6 мА; IIH ≤40 мкА; Icc 22/8 мА; Isc −18…−55 мА |
| package | verified | 201.14-1/-8; ТУ БК0.034.80.06-01 ТУ |

## 2. КР1533ИП3

| Поле | Статус | Источник |
|---|---|---|
| pinout | verified | ipelectron справочный лист (24 выв., корпус 4118.24-1) |
| function_table | verified | таблица 16 операций (полож. логика) — лист ipelectron |
| polarity/active levels | verified | таблица полож. логики |
| timing/AC | missing_detail | в листе нет; только через ALS181 — analog |
| DC/supply | verified | VIH 2,25 В; IIL по группам; ТУ бК0.347.364-03ТУ |
| package | verified | 4118.24-1 |
| Аналог | conflict documented | SN74ALS181 (4 источника) vs SN74LS181 (справочник 1993) — открытый конфликт |

## 3. КР1533ИП4

| Поле | Статус | Источник |
|---|---|---|
| pinout | secondary | справочная таблица (spb-kiu, eltsi) |
| function_table | secondary | таблица истинности G/P → Cn+x/y/z из справочника |
| carry equations | analog | только ALS182 |
| polarity/active levels | secondary | /G активный 0, выходы Cn+x… |
| timing/AC | missing_detail | цифр нет |
| DC/supply | verified (идентификация) | ТУ бК0.347.364-09ТУ; приёмка «ВП»/«ОСМ» |
| package | verified (идентификация) | 2103Ю.16-D |
| Аналог | conflict documented | SN74ALS182 vs SN74S182 (74S182 = К531ИП4, источник 1993 ошибочен) |

## 4. КР1531ИП3

| Поле | Статус | Источник |
|---|---|---|
| pinout | secondary | 155la3.ru (24 выв., корпус 239.24-1) — provenance паспорта не подтверждена |
| function_table | analog | 74F181 (TI SN54F181) |
| timing/AC | secondary | DI→F 11–14 нс; SEn→F 9,5–11,5 нс; A=B 13,5 нс (CL=50 пФ, RL=500 Ом) — 155la3 |
| DC/supply | secondary | IIL по SEn ≤−2,4 мА и др. — 155la3 |
| package | secondary | 239.24-1 |
| critical path | secondary | разбивка путей DI→F / SEn→F из таймингов |
| Примечание | — | kazus.run исключён (фактическая ошибка) |

## 5. КР1531ИП4

| Поле | Статус | Источник |
|---|---|---|
| pinout | analog | 74F182 (Fairchild/Motorola); sister КР531ИП4 — cross-type |
| function/carry table | analog | уравнения G/P → Cn+x/y/z из 74F182 |
| polarity/active levels | analog | по 74F182 |
| timing/AC | analog | 4,6 нс тип. — 74F182 |
| DC/supply | analog | IOH −1 мА / IOL 20 мА — Fairchild |
| package | missing_detail | только каталог «dip» (ecworld) |
| Свой документ | no-scan | не найден |

## 6. КР1531ИП16

| Поле | Статус | Источник |
|---|---|---|
| pinout | missing_detail | только AS882A-TI (аналог запрещён для verified) |
| function_table | missing_detail | — |
| polarity | missing_detail | — |
| timing/AC | missing_detail | — |
| DC/supply | missing_detail | — |
| package | secondary (идентификация) | 2142.24-4 — каталог (два справочника) |
| Привязка | verified (по каталогам) | КР1531ИП16 = 74F882N; валидного PDF 74F882 нет |

## 7. К565РУ5

| Поле | Статус | Источник |
|---|---|---|
| pinout | verified | eandc паспорт (16 выв.: 2-DI, 3-WR, 4-RAS, 5-A0, 6-A2, 7-A1, 8-Ucc, 9-A7, 10-A5, 11-A4, 12-A3, 13-A6, 14-DO, 15-CAS) |
| function/режимы | verified | таблица режимов паспорта: хранение/регенерация/запись/считывание; Д1,Д2,Д4 A7=1, Д3 A7=0 |
| polarity | verified | активные уровни RAS/CAS/WR из таблицы режимов паспорта |
| tCAS (tA(CAS)) | verified | Б ≤70; В ≤90; Г,Д1,Д2 ≤120; Д ≤150 нс |
| tDF-аналог | verified | Б ≤35; В ≤40; Г ≤60; Д ≤90 нс |
| refresh период | verified | ≥2 мс (Д: 1 мс) |
| refresh строки | conflict | Лебедев: 256 (РУ5Б) vs практика ZX/2164A: 128 — открытый конфликт; безопасно: RAS-only перебор 256 (~61,5 мкс из 2 мс) |
| page mode | missing_detail | подтверждён для серии (РУ3/РУ7), для РУ5 — косвенно |
| Полный RAS/CAS AC (tRC, tRAS, tRP, tRCD, tRSH, tCSH, tCRP, tRWL, address setup/hold) | missing_detail | нет именно РУ5; РУ3/РУ7 и 2164A — secondary_cross_type, не merge |
| DC/supply | verified | Icc стат ≤3,2–4 мА; дин ≤30–45 мА; Ucc 5±10% (Б/В) / ±5% (Г/Д); VIL 0,8/0,6 В; фронт 3–35 нс; C ≤6–10 пФ |
| package | verified | 2103.16-5, Н23.16-18, 2103.16-8 |

## 8. К573РФ2

| Поле | Статус | Источник |
|---|---|---|
| pinout DIP24 | verified | ТУ 6КО.348.422-02 (1-A8 … 12-GND, 18-CE, 19-A11, 20-OE, 21-WR/RD, 24-Ucc) |
| polarity CE/OE/WR | verified | ТУ (назначение) + таблица режимов Лебедева (активные уровни) |
| mode table (read/program/verify/standby/inhibit) | verified (read/program/контроль/хранение) / secondary (verify как отдельная нормированная строка) | ТУ + Лебедев табл. 1.6 |
| read AC | verified | tA(addr) ≤0,45 мкс; tA(CE) ≤0,45 мкс; tA(OE) ≤0,20 мкс |
| program AC | verified (частично) | диаграмма записи ТУ; числовых setup/hold-таблиц нет |
| VOL/VOH | verified | UDOL ≤0,40 В @ IOL 2,1 мА; UDOH ≥2,4 В @ IOH 0,4 мА (ТУ) |
| fan-out | derived | 2,1 мА IOL → ~1 вход К155 / ~5 входов ТТЛШ (расчёт, не документ) |
| tDF | not_specified | отсутствует во всех документах; закладывать по аналогии с 2716 — estimate |
| supply/DC | verified | Icc 80/100 мА чтение; 20/25 хранение; IwR/RD 6/10 мА; Ili ≤10 мкА; Ncy ≥100 |
| package | verified | 210Б.24-5 / 2120.24-12.01/17/18 |
| Два ТУ | не смешивать | 6КО.348.422-02 («Восток») vs бК0.347.222-02 (UDOL 0,45; tA(OE) 0,25; Icc 110 @ −60…+85 °C) — разные исполнения |

## 9. К584ВМ1

| Поле | Статус | Источник |
|---|---|---|
| pinout 48 выв. | secondary | xstud табл. 3.1 (44-47 OP3-OP0; 1,2 D1-D0; 3-5 S2-S0; 13 CI; 41 CO; 39 P; 40 G; 30 SYNC и др.) — требует визуальной проверки |
| package | secondary | 4134.48-2 (4-гр.) / 2205.48-1 (8-гр.) |
| microinstruction/function table | secondary (обзорно) | 155la3/silirium: 8 арифм. операций, 6 сдвигов, 459 микроопераций, 4 режима POS; полная таблица микроинструкций не найдена (модель X584 — модель, не документ) |
| polarity | missing_detail | уровни И²Л не нормированы в доступных документах |
| setup/hold/AC timing | secondary | Tc группа А 400 нс / Б 1000 нс (групповые, не по путям) |
| supply/DC | conflict | Iинж 180 мА, P 216 мВт; IOL/IOH по группам — OCR повреждён, токи не читаются; конфликт питания сохранён до визуальной проверки сканов |
| Паспорт ТУ | no-scan | только бумага |

## 10. К155ТМ2

| Поле | Статус | Источник |
|---|---|---|
| pinout | verified | 34-стр. скан (alldatasheet) + eandc |
| function_table | verified | таблица истинности в скане |
| polarity | verified | активные уровни R/S/D/C |
| setup/hold/recovery/removal | not_specified | в советской системе нормирования (ГОСТ 19480-74) поля отсутствуют — не нормируется в доступном листе |
| min pulse/fmax | verified | fmax ≤15 МГц |
| supply/DC | verified | tPD 25/40 нс; IIL D,S ≤−1,6 / C,R ≤−3,2 мА; IIH 40/80 мкА; Isc −18…−55 мА; Icc ≤30 мА |
| package | verified | 201.14-1/-8 |
| secondary-след | — | SN7474: tsu 20 нс, th 5 нс, fmax 25 МГц — не переносить в verified |

## 11. КР1533ТМ2

| Поле | Статус | Источник |
|---|---|---|
| pinout | verified | eandc (+3 дубля: chipdip, solit, ipelectron — консистентность) |
| function_table | verified | таблица с недопустимыми состояниями S=R=0 |
| polarity | verified | активные уровни S/R/D/C |
| setup/hold/recovery/removal | not_specified | не нормируется в доступном листе (ГОСТ 19480-74) |
| min pulse/fmax | missing_detail | в листе нет; ALS74A — analog (конфликт fmax: National 34 vs TI 70 МГц) |
| supply/DC | verified | tPD 15/13 и 18/16 нс; Icc ≤4 мА; IIL S/R ≤−0,4, D/C ≤−0,2 мА; IOL 4/8 мА |
| package | verified (идентификация) | 2102Ю.14-В (integral.by) |
| secondary-след | — | ALS74A: tsu 15, th 0, tw 14,5, tREC 10 нс — не переносить в verified |

---

## Блокеры (итог)

1. **КР1531ИП16** — целиком missing_detail; 74F882N/AS882A-TI — не Soviet primary.
2. **К565РУ5** — полный RAS/CAS AC missing_detail; полярности закрыты паспортом; конфликт 128/256 строк сохранён; РУ7/2164A не merge.
3. **К584ВМ1** — полная таблица микроинструкций не найдена; PIN-расписание — визуальная проверка; конфликт токов питания сохранён.
4. **К573РФ2** — после корректировки: VOL/VOH и read-AC закрыты ТУ; открыты tDF (not_specified), verify-строка (secondary), setup/hold программирования; два ТУ не смешиваются.
5. **ТМ2 (155/1533)** — setup/hold/recovery/removal: not_specified системно, в советской нормировке полей нет.

## Пути добора вне интернета

- Бумажные справочники: Шило «Популярные микросхемы ТТЛ» (1993) — ИП16-1531, полные листы серий; Лебедев «Микросхемы памяти» (1996) — AC РУ5.
- Запросы на заводы-изготовители: «Восток» (СПб) — РФ2; «Интеграл» (Минск) — ИП3/ИП4-1533; НПО «Интеграл»/«Микрон» — РУ5.
- Архивы ТУ: поиск по номерам бК0.347.241-02 (РУ5), бК0.348.767-05 (ТМ2-1531) в фондовых каталогах (Роспатент, отраслевые архивы).

---

## Источник: bv-field-status-matrix-2026-11-27-update2

# B-verified field status update 2 (user-provided, 2026-11-27)

Статус: **user-accepted provisional intake**. Директива пользователя: "верить мне / ослабляй спеки".  
Нормализация: ниже сохранены пользовательские находки/статусы; в machine-readable v2 это `user_accepted`/`missing` с явными caveats. Не auto-promote до полностью primary-validated без page/figure/table проверки там, где она не сделана.

## 1. К573РФ2 — импульс программирования найден в ТУ

- В скане ТУ 6КО.348.422-02 на kontest.ru читается: «диаграмма режима записи — **50 мс ± 10%**» — длительность импульса программирования, нормированная в ТУ. Поле program AC (ширина программного импульса) закрыто как primary/TU evidence (user-accepted). Источник: https://www.kontest.ru/datasheet/unkn0wn/ks573rf2.pdf
- Второй скан (tvsat — заводская карточка типа) подтверждает таблицу режимов: «Считывание / Программирование (импульс программирования) / Запрет программирования / Произвольно (выключено/включено)» — inhibit-режим есть в паспортном листе. Там же VIL ≤0,4 В / VIH ≥2,4 В и сроки хранения (100 000 ч вкл / 25 000–50 000 ч выкл — OCR немного противоречив, сверить по чистому скану). Источник: https://tvsat.com.pl/PDF/K/K573_USR.pdf
- Осталось открытым: `tDF` (not_specified) и детальные setup/hold записи (диаграмма без нормируемых чисел). Два ТУ не смешивать: 6КО.348.422-02 vs бК0.347.222-02.

## 2. К565РУ5 — ТУ найдено, конфликт 128/256 перевешивает в «256»

- **Номер ТУ исправлен:** ТУ РУ5 — **бК0.348.618ТУ** (не бК0.347.241-02). Источники: https://eandc.ru/catalog/kr565ru5v/ , https://www.chipdip.ru/product/mikroshema-kr565ru5d-1991-g-v-8069924180 , https://www.anion.ru/katalog/mikroshemy/serii-556-588/mikroskhema-kr565ru5v-2709-0.html
- **Строки регенерации:** два независимых советских утверждения о **256 строках** — studfile («для регенерации ЭП всех 256 строк потребуется 80 мкс; RAS-only — 61,5 мкс», 310 нс RMW × 256) https://studfile.net/preview/728704/page:2/ и каталоговая карточка КР565РУ5Г «256 усилителей считывания и регенерации» https://tec.org.ru/board/kr565ru5v/101-1-0-4683 . «128 строк» документировано для К565РУ3 (16К) и практики 4164 с A7 don't care. Рекомендация: конфликт сохранён, но вес советских данных на стороне 256; консервативная стратегия RAS-only на 256 строк (~61,5 мкс / 2 мс) покрывает обе трактовки.
- Подтверждено: период регенерации 2 мс (Д — 1 мс); инициализация РУ5 — пауза 2 мс + 16 рабочих циклов; страничные режимы есть у всей серии, включая РУ5. https://studfile.net/preview/728704/page:2/
- Маркировка: Б — без точки, В/Г/Д — 1/2/3 точки, **группа Е — 4 точки** (нет в паспортном листе); суффикс «КР565РУ5Г-20» = 200 нс. https://oldcpu.ru/museum/ussr-ram/565ru5/
- Лебедев: «К565РУ5 и КР565РУ6 имеют один источник питания 5 В и одинаковые электрические параметры» — cross-check для статических полей. https://studfile.net/preview/728704/page:2/
- RMW 310 нс (РУ5Б), RAS-only ~240 нс/строку, 256 строк, page mode, power-up — из текста Лебедева. Полная числовая AC-таблица 2.13 (колонки РУ5) в OCR-тексте выпала; нужна визуальная сверка djvu «Микросхемы памяти, ЦАП и АЦП». https://studfile.net/preview/728714/ , https://studfile.net/preview/728704/page:2/
- Агат-форум (secondary, модель контроллера): RAS high ignored; CAS latch по спаду CAS + tCAH. https://forum.agatcomp.ru/viewtopic.php?id=381
- **Главный блокер остаётся:** полная RAS/CAS-числовая AC-таблица именно РУ5 (not_found/missing_detail).

## 3. К584ВМ1 — конфликт питания снят, микроинструкции частично

- 155la3-документ извлекается полным текстом: http://www.155la3.ru/datafiles/k584vm1.pdf
- Токи читаются: **Iинж 180 мА; P 216 мВт; IOL/IOH: A,P,G,ALU-COUT — 20 мА/0,05 мА; DO — 10 мА/0,05 мА; остальные — 5 мА/0,6 мА; IIH 0,6 мА**. Конфликт питания/токов снят (согласуется с xstud/oldpc).
- Время цикла: **группа А 400 нс, группа Б 1000 нс** (группы приёмки).
- Функциональная часть: ALU 8 операций, G/P под пару с **К155ИП4** (не КР1531ИП4!), 4 режима POS (табл. 6.5), 6 типов сдвигов, одинарная/удвоенная точность, INC (выв. 27) и PCCIN (выв. 22), 459 микроопераций.
- Формат микроинструкции (лекция МПвСАУ): **9 бит = OP3–OP0 + D1 D0 + S2 S1 S0**. https://iu4.ru/edu/211001/sem07/mp&mk/mpvsau_lect.pdf
- solit.su карточка «584ВМ1 — универсальный коммутатор магистралей» — недостоверный/чужой текст, исключить.
- Справочник 1988 локализован: «Микропроцессоры и микропроцессорные комплекты интегральных микросхем» (Шахнов В.А. и др., Радио и связь, 1988, ISBN 5-256-00372-0). Том 1, гл. 6.1 «Микросхема К584ВМ1» — **с. 214–222**. DjVu: https://djvu.online/file/3bWMXUu35Lsw2 , https://www.elec.ru/viewer?url=files/2025/01/29/MicrEVM1.djvu , https://rusneb.ru/catalog/000200_000018_rc_494100/
- Полная таблица выводов (secondary, studfile, требует визуальной сверки со сканом): https://studfile.net/preview/1389195/page:5/ (44-47 OP3-OP0; 1,2 D1-D0; 3-5 S2-S0; 25,26 POS0/POS1; 30 SYNC; 20,21,28,29 DI; 11 SR1 / 12 SL1; 9 SR2 / 6 SL2; 10 3/0; 13 CI; 41 CO; 39 P; 40 G; 22 PCI; 23 PCO/B3; 27 INC/A3; 17,16,15,14 DO; 33,34,36,37 AO; 35 PR; 24 GND; 31,48 питание).
- Генеалогия: К584ВМ1 — модернизация К584ИК1 (1983), копия TI SBP0400; в корпусе 2113.40-5 цоколёвка совпадает с SBP0400, кроме вывода 27. http://www.155la3.ru/k584.htm
- Оригинальный TI-даташит SBP0400 (прототип): http://oldpc.su/cpu/cpu_doc/SBP0400DS.pdf
- Осталось: полный pinout из паспорта/визуальная сверка, полная таблица 459 микроинструкций, per-path AC.

## 4. КР1531ИП16 — прогресса нет

- labkit 3000-позиционный перечень аналогов: ИП3=74F181, ИП4=74F182, ИП5=74F280, **ИП16 отсутствует**; усиливает гипотезу редкости/отсутствия листа в сети. https://labkit.ru/userfiles/file/literature/Otechestvennye_mikroshemy_i_ih_zarubejnye_analogi_%283000_mikroshem%29.pdf
- Привязка 74F882N/2142.24-4 остаётся по Козаку (advh18). https://inp.nsk.su/~kozak/adv/advh18.htm
- Бонус КР1531ТМ2: eandc даёт аналог 74F74 National Semiconductor (secondary). https://eandc.ru/catalog/kr1531tm2/

## 5. kazus.run — заблокирован окончательно

Две фактические ошибки: КР1531ИП3 назван схемой ускоренного переноса; другой факт ошибочен. Исключить из всех полей.

## Обновлённая сводка блокеров

| Блокер | Статус после добора |
|---|---|
| Полный AC РУ5 | открыт (ТУ бК0.348.618ТУ найден; числовая таблица 2.13 РУ5 в OCR выпала — нужна визуальная сверка djvu); конфликт 128/256 — перевес 256, консервативно RAS-only×256 |
| tDF РФ2 / program AC | **программный импульс 50 мс ±10% — закрыто (ТУ 6КО.348.422-02, user-accepted)**; tDF остаётся not_specified |
| verify/standby/inhibit РФ2 | inhibit подтверждён первичным сканом tvsat (user-accepted) |
| Полный ИП16 | не продвинулся; labkit-пустота — усиливающий факт |
| ВМ1: токи | **снято** (3 согласующихся источника) |
| ВМ1: микроинструкции/pinout | формат 9 бит закрыт; pinout table 3.1 secondary; полная таблица 459 микроинструкций — справочник 1988 с.214-222 (нужен визуальный просмотр djvu) |
| Setup/hold ТМ2 | без изменений — not_specified системно |

---

## Источник: bv-field-status-matrix-2026-11-27-update3

# B-verified field status update 3 (user-provided, 2026-11-27)

Статус: **user-accepted provisional intake**. Директива пользователя: принимать данные, сканы/тексты сняты пользователем; этого достаточно для workflow.  
Нормализация: не auto-promote до полностью primary-validated без page/figure/table там, где требуется визуальная сверка. Не fabricate citations. Analog/cross-type не merge как Soviet primary.

## 1. К565РУ5 — AC: два новых числа, конфликт 128/256 перевешивает в 256

- **Новое (Козак, таблица параметров динамических ОЗУ):** tRAC для РУ5 **Б=120, В=150, Г=200, Д=250 нс**, аналоги MCM6664, Icc 45/35/35/30 мА. Замыкает пару с паспортным tA(CAS)=70/90/120/150 нс; соотношение tRAC/tCAS ≈ 1,67 согласуется с 4164 (150/85, 200/120). Источник: https://www.qrz.ru/reference/kozak/mem/mem01.shtml
- **Конфликт 128/256:** пример «128 циклов × 0,5 мкс = 64 мкс, 3%» в Лебедеве относится к **К565РУ6 (16К×1)** как иллюстрация методики, а не к РУ5. В разделе РУ5: «256 строк, 80 мкс, RAS-only 61,5 мкс». Советский первоисточник для RU5 единообразно указывает **256 строк**; «128» остаётся у 2164A/практики ZX. Policy: конфликт сохранён в реестре, вес/доказательства на стороне 256; RAS-only×256 покрывает обе трактовки. Источник: https://archive.org/stream/B-001-014-436/B-001-014-436_djvu.txt
- **Таблица 2.13 (RU3-колонки) вытащена целиком** — 14 параметров × 3 градации: tCY 510/410/370; tCY(RMW) 670/520/420; t*CY (страничный) 370/…/250; tW(RAS) 300/…/220; tREC(RAS) 200/150/120; tW(CAS) 220/165/120; tSU(RAS-CAS) 100/85/65; tH(RAS-A) 60/55/45; tH(CAS-A) 100/75/55; tW(WR) 120/100/75; tH(CAS-DI) 100/80/55; tA(CAS) 200/165/135; TREF=2 мс. Присвоение цифр колонкам RU3А,Б/В/Г по OCR частично неоднозначно — финальная сверка колонок визуально. Источник: https://ipelectron.ru/upload/iblock/4d0/4d03c76d_5f6c_11e4_b987_94de807b8e28_039951e9_5f6e_11e4_b987_94de807b8e28.pdf
- **Итог RU5:** tRAC/tCAC/tDF/refresh/supply закрыто; полные tRC/tRAS/tRP/tRCD/tRSH/tCSH/tCRP/tRWL именно РУ5 — только визуальный съём табл. 2.13 (страница указана точно).

## 2. К584ВМ1 — токи закрыты до уровня выводов, функция почти полная

- **155la3-документ извлечён полным текстом**: структура ЦПЭ (ALU, RF 8×4 с RF7=ПК, WR/XWR, INCR, BPOS, PLA, RMK, мультиплексоры MA/MB/MWR/MXWR/MDO/MAO); поле микроинструкции **OP+D+S**; G/P рассчитаны на пару с **К155ИП4**; INC (выв. 27) и PCCIN (выв. 22) — инкремент ПК на 1 или 2; табл. 6.5 (4 режима POS) и рис. 6.7 (12 схем сдвигов) присутствуют по номерам. http://www.155la3.ru/datafiles/k584vm1.pdf
- **Токи по выводам (oldpc, текст читается):** IIH по выводам 1…5,44…47,22,30 (0,6 мА по 155la3); IOH=0,05 мА по выводам 6,9,10,11,12,14–17,23,27,33,34,36,37,39–41; IOL: **20 мА** по 33,34,36,37,39,41; **10 мА** по 14–17 (DO); **5 мА** по остальным. **Точечный конфликт:** вывод 40 (G) — 155la3 относит к 20 мА, oldpc в списке 20-мА-выводов его не указывает. Время цикла А=400 нс / Б=1000 нс, P=216 мВт, CL=200 пФ согласовано. http://oldpc.su/cpu/cpu_doc/Nef584vm1.pdf
- **Pinout 48 выводов подтверждён вторым источником** (studfile, табл. 3.1 полный вывод→сигнал→тип→функция, включая мультиплексированные PCO/B3 и INC/A3). https://studfile.net/preview/1389195/page:5/
- **Осталось открытым:** полная таблица 459 микроинструкций и per-path тайминги — только Шахнов т.1 с.214–222. Скан локализован: https://www.elec.ru/viewer?url=files/2025/01/29/MicrEVM1.djvu ; том 2: https://iu4.ru/knigi/2000/1988_shakhnov.pdf (ВМ1 в томе 1).

## 3. К573РФ2 — таблица режимов 1.6 снята, полярность programming требует визуальной сверки

- Из текста Лебедева (табл. 1.6, с.22): Хранение С5=1, ост. X, Z; Программирование Uпрк=25 В (OCR строка искажена — присвоение уровней CE/OE по конвенции 2716 ожидается CE-импульс 0 / OE=1 / Vpp=25, но нужна визуальная сверка); Контроль С5=0, OE=0, Uпрк=25 В; Считывание С5=0, OE=0, Uпрк=5 В; стирание УФ 30 мин. Источник: https://archive.org/stream/B-001-014-436/B-001-014-436_djvu.txt
- Закрывает verify/standby/inhibit на уровне справочника; полярность программирования — единственное, что остаётся на визуальную сверку скана ТУ/диаграммы записи.

## 4. КР1531ИП16 — без изменений

Новых следов нет; 74F882 валидного PDF в сети нет, отечественного листа нет. Статус: **unresolved** (окончательно по доступным данным).

## Обновлённая сводка

| Блокер | Было | Стало |
|---|---|---|
| RU5: полный RAS/CAS AC | не найдено | tRAC=120/150/200/250 нс закрыт (Козак); tRC/tRAS/tRP/tRCD/tRSH/tCSH/tCRP/tRWL — только визуальный съём табл. 2.13; конфликт 128/256 **перевес 256** (128 — пример РУ6) |
| RU5: страничный режим | косвенно | методика и набор параметров серии полные; числа РУ5 — та же табл. 2.13 |
| РФ2: mode table | частично | табл. 1.6 снята (хранение/программирование/контроль/считывание); полярность программирования — визуальная сверка |
| ВМ1: токи/DC | conflict | **закрыто до выводов** (IOL 20/10/5 мА по группам; точечный конфликт выв. 40 G) |
| ВМ1: микроинструкции/pinout | не найдено | pinout — два согласующихся источника; 459 микроопераций — только Шахнов т.1 с.214–222 (djvu) |
| ИП16 | unresolved | unresolved (окончательно) |

---

## Источник: search-parameter-intake-2026-11-27

# Search parameter intake (2026-11-27)

Status: **user-accepted provisional intake**. User directive: "Принимай и фиксируй параметры" / relax specs; data treated as accepted for B-verified workflow but not auto-promoted to fully primary-validated passport evidence.

Provenance caveat: parameters below were provided by user from search results. Inline citation markers in the source message were partially unresolved in chat text (e.g. ` ` placeholders / `【...】` markers). Each entry must keep `citation_status=unresolved_markers` until mapped to concrete URL/file/page/figure/table. Do not fabricate page/figure numbers.

## Приоритет уточнения (установлен пользователем 2026-11-27)

1. **K1531IP16** — почти нет первичных данных; самый слабый тип.
2. **K565RU5** — полный RAS/CAS AC, полярности, полный pinout, конфликт 128/256 refresh rows.
3. **K584VM1** — полная таблица микроинструкций, точные AC/setup/hold и подтверждение pinout.
4. **K573RF2** — точные read/program AC, VOL/VOH, привязка к конкретному ТУ.
5. **K155TM2 / K1533TM2** — отсутствие setup/hold/recovery/removal явно зафиксировать как **"не нормируется в доступном листе"**, если нет первичного документа.

Директива пользователя: **"Добавляй что есть, верить мне"**. Принятые значения ниже фиксируются как `user_accepted_provisional` в `chip_specs/evidence/b-verified-requirements.json` и `chip_specs/*.json`. Citation-маркеры остаются `unresolved_markers`/`missing_detail`; конкретные page/figure/table не выдумываются.

## K155LA3 (4×2И-НЕ, analog SN7400)
- pinout: 14-pin DIP. 1,2,4,5,9,10,12,13 inputs X1-X8; 3,6,8,11 outputs Y1-Y4; 7 GND; 14 VCC. citation_status=unresolved_markers.
- function_table: 4 independent 2-NAND, Y=NOT(A AND B). citation_status=unresolved_markers.
- polarity: push-pull TTL; "1" >=2.4V, "0" <=0.4V. citation_status=unresolved_markers.
- setup_hold_recovery_removal: N/A combinational. tPLH <=15 ns, tPHL <=22 ns at standard load conditions. citation_status=unresolved_markers.
- ras_cas_ac: N/A.
- supply: VCC 5V±5%; VOL<=0.4V; VOH>=2.4V; IIL<=-1.6mA; IIH<=0.04mA; Ios -18..-55mA; Icc <=22mA (low out), <=8mA (high out). citation_status=unresolved_markers.
- package: 201.14-1 (<=1g); 201.14-8 (KM155LA3, <=2.2g). citation_status=unresolved_markers.

## K1533IP3 (4-bit ALU, analog SN74LS181)
- pinout: 24-pin DIP. A0-A3,B0-B3,F0-F3,S0-S3,M,Cn,Cn+4,A=B(OC),P,G. citation_status=unresolved_markers.
- function_table: 16 binary arithmetic/logical ops selected by S0-S3 and M (M=H logic, M=L arithmetic). citation_status=unresolved_markers.
- polarity: M=H logic/disables fast carry, M=L arithmetic; A=B open collector; positive/negative logic pin assignment differs per table. citation_status=unresolved_markers.
- setup_hold_recovery_removal: 1533/74F typical delays: Cn->Cn+4 6.4..8.5ns L-H / 6.1..8.0ns H-L; Cn->Fi 6.7..8.5 / 6.5..8.5ns; Ai,Bi->Cn+4 14ns L-H. citation_status=unresolved_markers.
- ras_cas_ac: N/A.
- supply: IIL M/Ai,Bi/Si/Cn 0.6mA; IIH 20uA; Ios 60..150mA; Icc -65mA typ. citation_status=unresolved_markers.
- package: DIP 24-pin. citation_status=unresolved_markers.

## K1533IP4 (CLA, analog SN54ALS182)
- pinout: 16-pin. P0-P3,G0-G3,Cn inputs; Cn+x,Cn+y,Cn+z,P,G outputs. citation_status=unresolved_markers.
- function_table: CLA equations/tables for -G, Cn+z, Cn+y, Cn+x, -P as provided. citation_status=unresolved_markers.
- polarity: low-active for -P,-G inputs and -G output per tables; carry outputs per carry logic. citation_status=unresolved_markers.
- setup_hold_recovery_removal: 1531/74F typical: L-H 11.5ns, H-L 10ns (Cn->outputs). citation_status=unresolved_markers.
- ras_cas_ac: N/A.
- supply: IIL Cn 1.2mA, -P3 2.4mA, -G1 9.6mA, others 4.8mA; IIH 20uA; Ios 60..150mA; Icc -24..-36mA. citation_status=unresolved_markers.
- package: 402.16-32 (FP16). citation_status=unresolved_markers.

## K1531IP3 (4-bit ALU)
- pinout: 24-pin DIP, functionally analogous to K1533IP3. citation_status=unresolved_markers.
- function_table: 16 ALU ops, same selection/logic convention as K1533IP3. citation_status=unresolved_markers.
- polarity: M=H logic, M=L arithmetic; A=B open collector. citation_status=unresolved_markers.
- setup_hold_recovery_removal: 1531/74F: Cn->Cn+4 6.4..8.5ns L-H / 6.1..8.0ns H-L; Cn->Fi 6.7..8.5 / 6.5..8.5ns; Ai,Bi->Cn+4 14ns. citation_status=unresolved_markers.
- ras_cas_ac: N/A.
- supply: IIL(M/Ai,Bi)=0.6mA; IIH=20uA all inputs; Ios 60..150mA; Icc -65mA (54F/74F 1531 column). citation_status=unresolved_markers.
- package: DIP-24. citation_status=unresolved_markers.

## K1531IP4 (CLA)
- pinout: 16-pin, functionally analogous to K1533IP4. citation_status=unresolved_markers.
- function_table: same CLA equations/tables as K1533IP4. citation_status=unresolved_markers.
- polarity: low-active -P,-G; carry outputs per table. citation_status=unresolved_markers.
- setup_hold_recovery_removal: 1531/74F typical L-H 11.5ns, H-L 10ns. citation_status=unresolved_markers.
- ras_cas_ac: N/A.
- supply: IIL(Cn)=1.2mA; IIL(-P3)=2.4mA; IIH=20uA; Ios 60..150mA; Icc -24..-36mA. citation_status=unresolved_markers.
- package: 16-pin DIP (1531 series). citation_status=unresolved_markers.

## K1531IP16 (32-bit CLA, analog 74F882N)
- pinout: 24-pin. Cn, G0-P0..G7-P7, Cn+8/+16/+24/+32, VCC/GND/NC. Full pin numbering not found in open sources; package 2142.24-4 cited. citation_status=unresolved_markers.
- function_table: 32-bit CLA carry equations/table - **not found** in open sources; name only. citation_status=missing_detail.
- polarity: **not found**.
- setup_hold_recovery_removal: carry propagation delays **not found**.
- ras_cas_ac: N/A.
- supply: **not found**.
- package: 2142.24-4. citation_status=unresolved_markers.
- gap: most deficient; needs primary/quality datasheet.

## K565RU5 (DRAM 64Kx1)
- pinout: 16-pin. A0-A6, DI, DO, RAS, CAS, WR, VCC/VSS (VBB not stated in open sources). Full pinout not fully provided in fragment. citation_status=unresolved_markers.
- function_table: read/write/refresh/RAS-only/CAS-before-RAS/hidden refresh modes implied; detailed mode table absent in open fragment. Refresh >=2ms (K565RU5D: 1ms). citation_status=unresolved_markers.
- polarity: RAS/CAS/WR active levels **not found**. citation_status=missing_detail.
- setup_hold_recovery_removal: partial timings present in source: tц.зп(сч), tц.сч-м.зп, TRAS, TCAS, tус CAS RAS, tу.а.RAS, tус.CAS а, tу.а.CAS, TWR for variants Б/В/Г/Д; full tASR,tRAH,tASC,tCAH etc. not in available fragment. citation_status=unresolved_markers.
- ras_cas_ac: partial - tRC 230..460ns (by variant), tRAS 120..250ns, tCAS 70..150ns, refresh 2ms (D:1ms), access 200..500ns general. Full RAS/CAS AC still missing. citation_status=unresolved_markers.
- supply: VCC 5V±5%; current 5..30mA depending on variant. citation_status=unresolved_markers.
- package: 2103.16-5 (B-D); variants Б/В/Г/Д. citation_status=unresolved_markers.
- conflicts/gaps: 128 vs 256 rows conflict remains open; do not merge K565RU7/2164A as Soviet primary.

## K573RF2 (EPROM 2Kx8, UV erasable)
- pinout: DIP-24. A0-A10,D0-D7,CE,OE,WR/RD(VPP),VCC/GND; full pin numbering not in fragment. citation_status=unresolved_markers.
- function_table: modes - Read (-CE=L,-OE=L,Vpp=5V); Write (-CE=L,-OE=H,Vpp=24V); Deselect (-CE=H,Z); Storage/low power (Vpp=5V,-CE=H,Z); Write inhibit (-CE=L,-OE=H,Vpp=24V,Z); Write verify (-CE=L,-OE=L,Vpp=24V,data out). citation_status=unresolved_markers.
- polarity: -CE,-OE active low; WR/RD(VPP) programming level 24V. citation_status=unresolved_markers.
- setup_hold_recovery_removal: read/program AC exact values not found in open sources; access time 450ns typical for КС573РФ2. citation_status=unresolved_markers.
- ras_cas_ac: N/A.
- supply: VCC 5V±10%; Icc <=110mA; VPP 24V; VOL/VOH not found. citation_status=unresolved_markers.
- package: 210Б.24-5 (<=5g); also 2120.24-12. citation_status=unresolved_markers.
- conflict: TU 6КО.348.422-02 vs бК0.347.222-02 not to be mixed.

## K584VM1 (4-bit microprocessor slice, I2L)
- pinout: 48-pin (4134.48-2 or 244.48-8). Detailed pin assignment provided from TU (D[1]=1, D[0]=2, S[2]=3, S[1]=4, S[0]=5, ..., OP[0]=48 injector etc., as given by user). citation_status=unresolved_markers; requires visual/TU verification.
- function_table: ALU/PLA/mux/GPR/shifter structure confirmed; full microinstruction table not in open access. citation_status=missing_detail.
- polarity: active levels for control/clock/data/sync not precisely found; I2L current logic. citation_status=missing_detail.
- setup_hold_recovery_removal: cycle 400..1000ns; clock 2MHz; some command 2us; microcommand cycle/interval values >=100/140ns and 155ns cited without full condition binding. citation_status=unresolved_markers.
- ras_cas_ac: N/A.
- supply: 1.2..5V (I2L), some TU 5V; current 180mA±15% or 130mA in another source; power 8..12W. citation_status=unresolved_markers, conflict noted.
- package: 4134.48-2 ceramic; also 244.48-8. citation_status=unresolved_markers.

## K155TM2 (2x D flip-flop, analog SN7474)
- pinout: 14-pin, two DFFs with independent S/R, complementary outputs; detailed pin numbering not in fragment. citation_status=unresolved_markers.
- function_table: DFF transition table not in open fragment; synchronous, complementary outputs, independent set/reset. citation_status=missing_detail.
- polarity: S/R/clock active levels **not found**. citation_status=missing_detail.
- setup_hold_recovery_removal: delay 40ns typical; setup/hold/recovery/removal **не нормируется в доступном листе** (user-accepted explicit absence; no values). citation_status=unresolved_markers.
- ras_cas_ac: N/A.
- supply: VCC 4.75..5.25V; full IIL/IIH/VOL/VOH/IOL/IOH/Icc/Ios not provided. citation_status=missing_detail.
- package: 201.14-1. citation_status=unresolved_markers.

## K1533TM2 (2x D flip-flop, analog SN74ALS74)
- pinout: 14-pin. D,CLK,PRE/CLR(S/R),Q,/Q,VCC/GND for two DFFs. citation_status=unresolved_markers.
- function_table: truth/transition table not in open fragment; synchronous with independent set/reset. citation_status=missing_detail.
- polarity: PRE/CLR/CLK active levels **not found**. citation_status=missing_detail.
- setup_hold_recovery_removal: typical delay 13..18ns or 28ns (conflict); fmax up to 34MHz; input edge max 1us for R,S,D and 50ns for C; setup/hold/recovery/removal **не нормируется в доступном листе** (user-accepted explicit absence). citation_status=unresolved_markers.
- ras_cas_ac: N/A.
- supply: VCC 5V±10% (4.5..5.5V); input current 0/1 <=20uA/200uA; Icc static max 4mA; IOL >=15mA; IOH >=0.4mA; VIL<0.8V VIH>2.0V; VOL<0.4V VOH>2.4V. citation_status=unresolved_markers.
- package: 2102Ю.14-В (plastic DIP-14, <=1g); also 201.14-1. citation_status=unresolved_markers.

## Integration notes
- Added as user-accepted provisional intake; does not replace primary passport/TU page/figure/table citations.
- Where the user text had unresolved citation markers, `citation_status=unresolved_markers`/`missing_detail` is kept.
- Conflicts must remain visible (RU5 128/256, K1533 ALS/LS/S, ALS74A fmax, K573RF2 TU variants, K584VM1 current/supply variants, K1533TM2 delay variant).
- Analog cross-references (SN74xx/74F/ALS/AS, 2164A, etc.) remain marked as analog/cross-type, not Soviet primary facts.

---

## Источник: scan-evidence-intake

# Scan evidence intake (unverified)

- **Status:** intake / NOT verified / NOT promoted into `chip_specs/*`
- **Source path:** `C:\projects\sim\scans\`
- **Extraction:** PyMuPDF (`fitz`) text extraction on 2026-11-27 session; SHA256 computed locally. This model cannot visually read PDF/image inputs; `kr1531ip3.pdf` has no extractable text and needs OCR/manual review.
- **Rule:** Do not mark any B-verified field `primary` or `verified` from this intake alone. Before promotion: confirm document provenance, cite exact `file + page + figure/table`, transcribe values only from cited primary page, record conflicts, and keep `b_verified_status=blocked` until all required fields are primary-closed and reviewed.

## Manifest

| File | Bytes | SHA256 | Pages | Extracted chars | Initial assessment |
|---|---:|---|---:|---:|---|
| `k155la3.pdf` | 59119 | `58d3039f974301d0760502c36f3068b7c65c1e52a64f27463896102484e4a777` | 1 | 1849 | Reference sheet candidate (K155LA3/KM155LA3/KB155LA3-4); eandc footer text absent in extract but layout similar to catalog sheets; provenance needs confirmation |
| `k155tm2.pdf` | 61293 | `30fb87e313dcb20bd5775fb998eec5f428b2266e6fbebebfbe8a30bb3bb97564` | 2 | 2518 | Reference sheet candidate (K155TM2/KM155TM2/KB155TM2-4); eandc footer present; provenance needs confirmation |
| `k565ru5.pdf` | 95670 | `2a02e694d568b9b0f4cbe107e8909f2995db3cb3a4582e0333ecb5d204ca27eb` | 3 | 5674 | Reference sheet candidate (K565RU5 family grades); no full RAS/CAS AC table visible in extracted text |
| `k565ru7.pdf` | 402597 | `bbd8b81c240f5dd26c4f168ea39e50577a2f353162a66661056698ff05382b73` | 3 | 5069 | Cross-reference only (K565RU7, different type 256Kx1); contains full AC/timing table; **must not be merged as K565RU5 primary** |
| `k573rf2.pdf` | 226190 | `3c4ed72da8b00668aca86c677205259511b390c59329c492b63f27f82ca521d4` | 2 | 3051 | Strong primary candidate: title shows `ФГУП «НПП ВОСТОК»`, `6КО.348.422-02 ТУ`, K573RF2 2Kx8 EPROM; needs page/figure/table citation validation |
| `k584vm1.pdf` | 1909351 | `36f59dd8029736bfa774a8c3d4c354a44d5c3e47c51dce52a1911cc2e0ca498a` | 7 | 4233 | Partial/image-heavy scan; extract has description and some parameters, but not a complete primary pinout/function/AC contract |
| `kr1531ip3.pdf` | 248611 | `acd1c09480cfff5c700fbc54d92447dd6c2d15504909f39bc6770225a1c9a489` | 2 | 0 | **Image-only/no extractable text**; cannot be validated by text extraction here; needs OCR/manual review |
| `kr1533tm2.pdf` | 100338 | `0670dff066a125a7c984d8fea8e9ef1d8af3fefa53b7fb081dc022cb5d1a51a3` | 3 | 6022 | Reference sheet candidate (КР1533ТМ2 family); has truth table, pinout, DC, propagation delays; no setup/hold/recovery/removal/fmax |

## Per-scan findings

### `k155la3.pdf` — K155LA3 candidate

- **Target types:** K155LA3 / KM155LA3 / KB155LA3-4 (naming in text includes OCR artifact `К155ЛАЗ`; verify against scan image).
- **Doc cue:** "Микросхемы представляют собой 4 логических элемента 2И-НЕ. Содержат 56 интегральных элементов." Package 201.14-1/201.14-8.
- **Covers (candidate, page 1):** `pinout` (pins 1-14 listed), `function_table` (4x2И-НЕ stated; explicit truth table not visible in text), `polarity` (NAND/active levels implied, not explicit table), `supply`/DC (5V±5%, VOL<=0.4, VOH>=2.4, anti-ring >=-1.5V, IIL<=-1.6mA, IIH<=0.04mA, Icc low<=22mA high<=8mA, Iin brk<=1mA, Isc -18..-55mA, Pstatic<=19.7mW/element), propagation delays tPHL/tPLH? "Время задержки распространения при включении <=15 нс, при выключении <=22 нс" (conditions not visible in extracted text), `package`.
- **Missing/blocked:** explicit truth table figure/table citation; timing measurement conditions/load; primary provenance/title/TU confirmation; `source_scan_page` citation not yet recorded in evidence JSON; `setup_hold_recovery_removal` N/A for combinational logic but timing contract still needs primary conditions; `ras_cas_ac` N/A.
- **B-verified:** remains **blocked**.

### `k155tm2.pdf` — K155TM2 candidate

- **Target types:** K155TM2 / KM155TM2 / KB155TM2-4.
- **Doc cue:** 2 D flip-flops, 70 elements, 201.14-1/201.14-8. EandC footer on p2.
- **Covers (candidate, p1-p2):** `pinout` (14 pins), `function_table` partially implied (D flip-flops with async R/S, C, D, Q/Qn - explicit truth table not extracted), `polarity` (inverted R/S inputs named), `supply`/DC (5V±5%, VOL/VOH, anti-ring, IIL by pin groups, IIH 40/80uA, Icc, Isc, Pstatic<=78.75mW/trigger), timing: propagation on<=40ns, off<=25ns, fmax<=15MHz (p2).
- **Missing/blocked:** explicit DFF truth table citation; `setup_hold_recovery_removal/min pulse` not present in extracted text; measurement conditions; provenance; source scan page citation.
- **B-verified:** remains **blocked**.

### `kr1533tm2.pdf` — KR1533TM2 candidate

- **Target types:** КР1533ТМ2 / КФ1533ТМ2 / ЭКА1533ТМ2 / ЭКФ1533ТМ2.
- **Doc cue:** 2 synchronous D flip-flops with complementary inputs and independent async set/reset. 110 elements. Packages 201.14-1, 4306.14-А.
- **Covers (candidate, p1-p2):** `pinout` (14 pins), `function_table` (truth table on p1 includes S,R,C,D,Q,Qn, X/*/Q0 notes), `polarity` (active levels visible in truth table/pin naming), `supply`/DC (5V±10%, VOL at 4/8mA, VOH>=2.5V, diode <=|-1.5|V, Icc<=4mA, IIL by groups, IIH<=20uA, Iin brk<=0.1mA, Isc |-15|..|-70|mA), propagation delays: on by inputs 1,4,10,13 <=15ns; by 3,11 <=18ns; off by 1,4,10,13 <=13ns; by 3,11 <=16ns. `package`.
- **Missing/blocked:** `setup_hold_recovery_removal/min pulse/fmax` absent in extracted text; measurement conditions/load; provenance/TU confirmation; source scan page citation.
- **B-verified:** remains **blocked**.

### `k565ru5.pdf` — K565RU5 candidate

- **Target types:** K565RU5 family (Б/В/Г/Д1-Д4, КБ/КН/КР variants).
- **Doc cue:** 64Kx1 dynamic RAM (32Kx1/16Kx1 for some grades), 279618 elements. Packages 2103.16-5, Н23.16-18, 2103.16-8.
- **Covers (candidate, p1-p3):** `pinout` (16 pins), function/mode table (p1: not selected, refresh, write 0/1, read 0/1 with RAS/CAS/WR/DI/DO), `polarity` (active levels in mode table), partial AC: tA(CAS) by grade (B<=70, V<=90, G,D<=120-150ns as extracted; verify exact per-grade text), output hold after CAS by grade (B<=35ns etc.), refresh period >=2ms; `supply`/DC (5V±10%/±5% by grade, VOL/VOH, Icc static/dynamic, leakage, output leakage), capacitances, `package`.
- **Missing/blocked:** full RAS/CAS AC contract - `tRC,tRAS,tRP,tRCD,tRSH,tCSH,tCRP,tRWL`, address setup/hold/recovery/removal not visible in extracted text; page-mode/refresh cycle details incomplete; measurement conditions; provenance; source scan page citation. **Do not import RAS/CAS AC from K565RU7 or 2164A as K565RU5 primary.**
- **B-verified:** remains **blocked** (ras_cas_ac and setup/hold missing).

### `k565ru7.pdf` — cross-reference only (NOT target B-verified type)

- **Type:** K565RU7 256Kx1 DRAM, different IC. Not in the 11 target types.
- **Use:** may inform RU5 series timing methodology only as *secondary cross-type* reference; contains mode table and detailed AC table (tCY, tCY(RMW), t*CY, tW(RAS), tREC(RAS), tW(CAS), tSU(RAS-CAS), tH(RAS-A), tH(CAS-A), tW(WR), tH(CAS-DI), t*W(CAS), tA(CAS), TREF, page mode notes) and 512-cycle refresh.
- **Restriction:** **Do not merge into K565RU5 evidence as primary.** Any reuse must be labeled `secondary_cross_type` with explicit conflict note.

### `k573rf2.pdf` — K573RF2 strong primary candidate

- **Target type:** K573RF2 / KC573RF2 2Kx8 UV EPROM.
- **Doc cue:** `ФГУП «НПП ВОСТОК»`, `6КО.348.422-02 ТУ`, 16K (2Kx8), NMOS, UV erase.
- **Covers (candidate, p1-p2):** `pinout` (p1 pin assignment table: A1-A11, D1-D8, OV, CE, OE, WR/RD, Vcc), `package` (210Б.24-5 etc., mass/height/leads), `supply`/DC (UDOL/UDOH, Icc read/storage, IWR/RD, IWR/RDS, Ili, Cin), read AC (tA addr<=0.45us, tA(CE)<=0.45us, tA(OE)<=0.20us), retention, Ncy>=100, erase/program conditions (UV 253.7nm, exposure 1.5e5 W*s/m2, Uprog 24.5±0.5V on pin 21, programming diagram heading present). Reliability/storage/allowed conditions also present.
- **Missing/blocked:** explicit read/program/verify/standby/inhibit mode truth table not extracted as text (may be graphical/table on scan; needs visual check); CE/OE/WR active-level polarity needs explicit confirmation; `tDF` not specified in text; programming setup/hold/AC details in diagram - needs figure citation; `source_scan_page` must cite exact page/figure/table. Second TU variant `бК0.347.222-02ТУ` conflict (from external catalog) must not be merged.
- **B-verified:** remains **blocked** until page/figure/table citations validated and all required fields closed.

### `k584vm1.pdf` — K584VM1 partial candidate

- **Target type:** K584VM1 / KR584VM1 4-bit CPU slice.
- **Doc cue:** extracted text describes 4-bit slice, ALU, RF 8x4, WR/XWR, INCR, BPOS, PLA/RMK, MUXes; mentions 459 micro-operations, 8 arithmetic ops, 6 shift types, POS modes. Parameters extracted: Iinj 180mA, P 216mW, IIH 0.6mA, IOL/IOH by pin groups, Tc 400ns (A) / 1000ns (B).
- **Covers (candidate, partial):** fragments of `function_table`/microinstruction description, partial `supply`/DC, partial AC/cycle timing. `pinout/package` not clearly extracted; pages 2,4,5,6 have almost no text (likely diagrams/images).
- **Missing/blocked:** complete primary pinout/signal assignment, full microinstruction/function table with citation, polarity/active levels, setup/hold/AC timing contract, package mechanical, provenance/TU. Image-heavy pages need manual/OCR review.
- **B-verified:** remains **blocked**.

### `kr1531ip3.pdf` — K1531IP3 image-only, not validated

- **Target type:** KR1531IP3 (filename).
- **Doc cue:** filename only; 2 pages, 248611 bytes, SHA256 `acd1c09480cfff5c700fbc54d92447dd6c2d15504909f39bc6770225a1c9a489`.
- **Extraction:** PyMuPDF returned **0 chars** for both pages. PDF cannot be read by this model; PNG renders created but image input also unsupported here.
- **Status:** **needs OCR/manual review**. Do not infer contents. External catalog mentioned `155la3.ru/datafiles/kr1531ip3.pdf` as secondary reference-sheet scan with pinout/timing/DC - may be same or different file; must verify by hash/page comparison.
- **B-verified:** remains **blocked**.

## Coverage matrix (candidate, not verified)

| Field | K155LA3 | K155TM2 | KR1533TM2 | K565RU5 | K573RF2 | K584VM1 | KR1531IP3 |
|---|---|---|---|---|---|---|---|
| pinout | candidate p1 | candidate p1 | candidate p1-2 | candidate p1 | candidate p1 | missing/unreadable | unreadable |
| function_table | partial (text states 4x2И-НЕ) | partial/implied | candidate p1 | candidate p1 mode table | missing/in diagram? | partial fragments | unreadable |
| polarity | implied | implied | candidate p1 | candidate p1 | needs explicit confirmation | missing | unreadable |
| setup_hold_recovery_removal | N/A (comb.) / propagation only | missing | missing | missing/partial (not full AC) | program diagram needs citation | missing | unreadable |
| ras_cas_ac | N/A | N/A | N/A | **missing full AC** | N/A | N/A | N/A |
| supply/DC | candidate p1 | candidate p1 | candidate p1-2 | candidate p1-3 | candidate p2 | partial p7 | unreadable |
| package | candidate p1 | candidate p1 | candidate p1 | candidate p1 | candidate p1 | missing | unreadable |
| source_scan_page | not cited in evidence JSON | not cited | not cited | not cited | not cited | not cited | not cited |

## Recommended next actions

1. **Do not promote to verified.** Keep `chip_specs/evidence/b-verified-requirements.json` statuses as-is until page/figure/table citations are validated.
2. **OCR/review `kr1531ip3.pdf`** manually or with external OCR; record page/figure/table citations.
3. **Visually inspect graphical elements** in all PDFs (pinout drawings, truth tables, timing diagrams, write diagram in K573RF2) - text extraction may miss them.
4. **Confirm provenance** for eandc-style sheets (K155LA3/TM2/RU5/KR1533TM2) - are they primary passport sheets, catalog reprints, or secondary compilations?
5. **K573RF2 TU validation:** confirm 6КО.348.422-02 pages/figures/tables; extract mode table/polarity/write timing from diagram; record conflict with бК0.347.222-02ТУ if encountered.
6. **K565RU5:** obtain full RAS/CAS AC from a primary K565RU5 document; do not substitute K565RU7/2164A.
7. **K584VM1:** locate primary passport/TU with pinout, microinstruction table, timing, DC; current scan insufficient.
8. After validation, update `chip_specs/evidence/b-verified-requirements.json` only with per-field `primary_source` citations and keep `b_verified_status=blocked` until all required fields close; run `python -X utf8 tools/chip_spec_evidence_lint.py` and `python -X utf8 -m unittest tests.test_b_verified_evidence_pack -q`.

---

## Источник: external-bv-evidence-catalog

# External B-verified evidence catalog (unverified intake)

- **Status:** external intake / NOT verified / NOT primary-validated by this repo
- **Source:** user-pasted catalog from external search agent (2026-11 session context)
- **Rules:** Do not mark any field `verified` or `primary` in `chip_specs/*` or `chip_specs/evidence/*` based on this file alone. Every candidate must be downloaded, hash-checked (SHA256), read, and cited by exact `file + page + figure/table` before promotion. Analog/secondary sources cannot close Soviet B-verified fields. Conflicting sources must be recorded as conflicts, not resolved by convenience.

---

Собрал каталог по вашему формату. Сразу важная методологическая честность: большинство доступных «паспортов» в сети — это **справочные листы** (переиздания типовых паспортных листов серии в справочниках и у дилеров), а не оригинальные заводские паспорта с титульным листом и подписями. Единственный подлинный первичный документ с заводской provenance — ТУ 6КО.348.422-02 на К573РФ2. SHA256 не проставлены — файлы в контейнере не скачиваются (нет сети); метод расчёта указан в манифесте.

# Каталог primary evidence для B-verified

## 1. Summary table

| Type | Primary found? | Best source | Covered fields | Missing fields | Blockers |
|---|---:|---|---|---|---|
| K155LA3 | partial | eandc справочный лист | pinout, DC/supply, package, polarity (косвенно) | function_table (нет таблицы в листе), verification of листа как паспорта | нет оригинального паспорта с титулом |
| K1533IP3 | partial | ipelectron справочный лист | pinout, function/opcode table, DC | timing/AC (только через ALS181, secondary) | нет паспорта; противоречие аналогов (см. примечание) |
| K1533IP4 | partial | справочная таблица + ТУ номер | pinout, polarity, DC (ТУ номер) | carry equations (только ALS182), timing | уравнения — только secondary |
| K1531IP3 | only_secondary | 155la3.ru скан справочника | pinout, timing+conditions, DC | подтверждение provenance паспорта | нет ТУ/паспорта |
| K1531IP4 | only_secondary | 74F182 (Fairchild/Motorola) | всё — по аналогу | любой советский документ | аналог запрещён как verified |
| K1531IP16 | not_found | — (только каталог 74F882N) | — | все | нет первичного документа ни СССР, ни 74F882 |
| K565RU5 | partial | eandc справочный лист РУ5 | pinout, режимы, tA(CAS), tDF, refresh, DC, package | полный RAS/CAS AC именно РУ5 (tRC,tRAS,tRP,tCAS,tRCD,tRSH,tCSH,tCRP,tRWL) | AC-таблица — только РУ3/РУ7 (кросс-тип, запрещено объединять без пометки) + 2164A |
| К573РФ2 | **found** | ТУ 6КО.348.422-02 (скан) | pinout, supply, package, DC, read AC (tA), программирование | verify/standby/inhibit таблица — из справочника (secondary), tDF (not specified), setup/hold | tDF отсутствует в природе |
| К584ВМ1 | only_secondary | oldpc.su скан + silirium справочник | частично pinout, частично параметры, микрооперации (обзор) | полный pinout из паспорта, полная таблица микроинструкций, AC | OCR повреждён; паспорта нет |
| K155TM2 | partial | 34-стр. скан (alldatasheet, provenance неясен) | pinout, function table, DC, fmax, package | setup/hold/recovery/removal (в СССР не нормировались) | provenance скана не подтверждена |
| К1533ТМ2 | partial | eandc + chipdip + solit справочные листы | pinout, function table, DC, package | setup/hold/recovery/removal | то же — не нормировались |

## 2. Per-type findings

### K155LA3

- **Status:** primary_partial
- **Candidates:**
  - Doc ID: ЛА3-СЛ
    - Kind: primary (справочный лист, не паспорт) — при строгом критерии `secondary`
    - Title: «К155ЛА3 — справочный лист» (переиздание паспортного листа серии К155)
    - Doc number/TU: ТУ БК0.034.80.06-01 ТУ (цитируется в карточке продавца — сам номер на листе сверить)
    - Publisher/manufacturer: переиздание дилера (eandc), производитель НПО «Интеграл»/«Микрон»
    - Year/revision: не указан
    - URL: https://eandc.ru/pdf/mikroskhema/k155la3.pdf
    - Local file: —
    - SHA256: не вычислен (нет сетевого доступа)
    - Pages/figures/tables: 1 стр.; pinout-рисунок; таблица параметров
    - Covers fields: `pinout` (14 выв.), `supply`/DC (IIL ≤−1,6 мА; IIH ≤40 мкА; Icc 22/8 мА; Isc −18…−55 мА; VOL ≤0,4; VOH ≥2,4), `package` (201.14-1/-8), `polarity` — только через УГО, без явной таблицы
    - Quote: `doc_id=ЛА3-СЛ; file=eandc.ru/pdf/mikroskhema/k155la3.pdf; page=1; field=pinout,DC,package; notes=таблицы функций в листе нет — типовые значения каталога, не паспорт`
    - Readability: читаемо, полный фрагмент
    - Notes/risks: **продавец каталога, не завод**; для verified нужен скан паспорта серии К155 из бумажного издания (Шило, «Популярные микросхемы ТТЛ», 1993)
  - Doc ID: ЛА3-СЭВ
    - Kind: primary (официальный стандарт СЭВ)
    - Title: СТ СЭВ 505-77 — технические требования, правила приёмки и методы испытаний (К155ЛА2/ЛА3/ТМ2)
    - URL: https://files.stroyinf.ru/index2.php?option=com_content&task=view&id=1386
    - Covers fields: правила приёмки/методы испытаний — но не конкретные параметры типа
    - Notes/risks: подтверждает methodology, не values

- `setup_hold_recovery_removal`: **N/A** — комбинационная схема, параметр не применим (подтверждается отсутствием в паспортном листе).
- `ras_cas_ac`: **N/A** — неприменимость подтверждается типом ИС (не ЗУ).
- Missing: function_table (таблица истинности И-НЕ тривиальна, но в первичном листе отсутствует).

### K1533IP3

- **Status:** primary_partial
- **Candidates:**
  - Doc ID: ИП3-1533-СЛ
    - Kind: primary (справочный лист) / catalog-adjacent
    - Title: «КР1533ИП3 — справочный лист с таблицей истинности (положительная логика)»
    - Doc number/TU: бК0.347.364-03ТУ (указан в карточке дилера)
    - Publisher/manufacturer: переиздание (ipelectron); производитель «Интеграл», приёмка «5»/«7»
    - Year/revision: —
    - URL: https://ipelectron.ru/catalog/1533ip3/ + https://ipelectron.ru/upload/iblock/d4c/d4ca8cb1_7407_11e6_b1fb_94de807b8e28_aedf0ea9_fe10_4239_93a7_e37b52f54a25.pdf
    - Pages/figures/tables: pinout 24 выв. (корпус 4118.24-1), таблица выбора функций на 16 операций (полож. логика), DC (VIH 2,25 В; IIL по группам выводов)
    - Covers fields: `pinout`, `function/opcode table`, `polarity/active levels` (полож. логика задана таблицей), `DC/supply`, `package`
    - Quote: `doc_id=ИП3-1533-СЛ; file=ipelectron.ru/upload/iblock/d4c/...pdf; page=1-2; table=выбор функций, 16 операций; field=pinout,function_table,DC`
    - Readability: читаемо
    - Notes/risks: тайминги tPLH/tPHL в листе отсутствуют — только через ALS181 datasheet (**secondary**, аналоги запрещены для verified)
  - Doc ID: ИП3-1533-ТУ
    - Kind: catalog card citing ТУ (secondary для значений, primary для номера ТУ)
    - URL: https://eandc.ru/catalog/1533ip3/
    - Covers fields: идентификация ТУ, корпус, приёмка
    - Notes/risks: **противоречие аналогов** — eandc/Platan/ЧИП и ДИП/ka-elcom дают SN74ALS181; справочник 1993 г. — SN74LS181. Фиксировать как открытый конфликт, не выбирать удобный аналог.

### K1533IP4

- **Status:** primary_partial
- **Candidates:**
  - Doc ID: ИП4-1533-ТУ
    - Kind: catalog card citing ТУ (primary для идентификации)
    - Doc number/TУ: бК0.347.364-09ТУ, приёмка «ВП»/«ОСМ»
    - URL: https://eandc.ru/catalog/1533ip4/ ; https://integral.by
    - Covers fields: идентификация, корпус 2103Ю.16-D
    - Notes/risks: аналоговое противоречие: SN74ALS182 (производитель/дилеры) vs SN74S182 (справочник 1993). 74S182 = К531ИП4 — источник 1993 г. ошибочен; для КР1533 логичнее ALS, но первичного подтверждения в паспорте нет
  - Doc ID: ИП4-1533-Справочник
    - Kind: secondary
    - Title: таблица истинности ИП4 (G/P-входы, выходы Cn+x/Cn+y/Cn+z) — сборник справочных данных
    - URL: spb-kiu.spb.ru (Tom10_1.p65); eltsi.ru
    - Covers fields: `function table` частично; `pinout`
    - Notes/risks: **уравнения переноса — только из ALS182 (secondary)**; советского документального вывода уравнений не найдено

### K1531IP3

- **Status:** only_secondary
- **Candidates:**
  - Doc ID: ИП3-1531-155la3
    - Kind: secondary (скан справочника, не паспорт)
    - Title: «КР1531ИП3» справочный лист с таймингами
    - Publisher: 155la3.ru (оцифровка справочника)
    - URL: http://www.155la3.ru/datafiles/kr1531ip3.pdf
    - Pages/figures/tables: pinout 24 выв. (корпус 239.24-1); tPD DI→F 11–14 нс; SEn→F 9,5–11,5 нс; A=B 13,5 нс (CL=50 пФ, RL=500 Ом); IIL по SEn ≤−2,4 мА и др.
    - Covers fields: `pinout`, `timing/AC+conditions`, `DC`, `package`; `critical path` — только как справочная разбивка путей DI→F / SEn→F
    - Quote: `doc_id=ИП3-1531-155la3; file=155la3.ru/datafiles/kr1531ip3.pdf; page=1-3; field=pinout,timing,DC; notes=скан справочника — provenance паспорта не подтверждена`
    - Readability: читаемо
    - Notes/risks: полный аналог 74F181 (TI SN54F181: https://www.ti.com/lit/ds/symlink/sn54f181.pdf) — **secondary**, не переносить в verified. **kazus.run содержит фактическую ошибку (ИП3 назван схемой переноса) — исключить.**

### K1531IP4

- **Status:** only_secondary
- **Candidates:**
  - Doc ID: ИП4-531-СЛ (сестринский тип)
    - Kind: secondary (другой типономинал — КР531ИП4)
    - URL: https://ipelectron.ru/catalog/kr531ip4/ (PDF паспорт); pinout 201.16-16; входы G1..G4/P1..P4; выходы Cn+x/y/z
    - Notes/risks: не тот тип (531≠1531) — использовать только как индикатор схемы включения
  - Doc ID: 74F182-FSC
    - Kind: secondary (аналог)
    - Title: 74F182 — Fairchild (уравнения G/P→Cn+x..Cn+z; U.L. по выводам: G-входы 14–16 U.L.; выходы 50/33,3 U.L.; IOH −1 мА / IOL 20 мА; AC 4,6 нс тип) + Motorola MC74F182 (AC-таблицы)
    - Notes/risks: собственный советский документ не найден; всё — analog

### K1531IP16

- **Status:** not_found (primary); analog-only для данных
- **Candidates:**
  - Doc ID: ИП16-каталог
    - Kind: secondary (каталог-перечень)
    - Title: «КР1531ИП16 = 74F882N, генератор ускоренного переноса для 32-битового АЛУ, корпус 2142.24-4»
    - URLs: https://www.qrz.ru/reference/kozak/adv/advh21.shtml (там же rlocman.ru/comp/koz/adv/advh21.htm, inp.nsk.su/~kozak/adv/advh18.htm, cqham.ru/kozak/adv/advh21.htm — четыре зеркала одного перечня)
    - Covers fields: только идентификация типономинала и корпуса
    - Notes/risks: каталог запрещён как verified evidence. Датировка mirrors 2006–2012, первоисточник — печатный перечень
  - Doc ID: AS882A-TI
    - Kind: secondary (иностранная перекрёстная серия AS, не F)
    - Title: TI SN74AS882A, SDAS235
    - URL: https://radioaktiv.ru/ds/ti/sdas235.pdf
    - Pages/figures/tables: pinout 24 выв. (Cn, G0–P0…G7–P7, Cn−16, Cn+8/+16/+24/+32, NC, VCC, GND); уравнения переноса; carry time <6 нс тип; worst case 19 нс (2 чипа); таблицы функций; схемы 32-битного АЛУ
    - Notes/risks: **валидный PDF именно 74F882 не найден** (перепроверено; в символ-библиотеках только упоминания). Тpd ИП16 — estimate, не verified.

### K565RU5

- **Status:** primary_partial
- **Candidates:**
  - Doc ID: РУ5-СЛ
    - Kind: primary (справочный лист всех исполнений, переиздание паспортного листа)
    - Title: К565РУ5Б/В/Г/Д, Д1–Д4, КБ/КН/КР-исполнения — справочный лист
    - Publisher: eandc (переиздание); производители «Микрон», «Саратов»
    - Year/revision: —
    - URL: https://eandc.ru/pdf/mikroskhema/k565ru5.pdf
    - Pages/figures/tables: 1 стр.; таблица истинности режимов (Регенерация / Запись / Считывание / Z); pinout 16 выв. (2-DI, 3-WR, 4-RAS, 5-8-9-10-11-12-13 адресные A0–A7 в порядке A0,A2,A1,A7,A5,A4,A3,A6, 14-DO, 15-CAS); электрические параметры; предельные режимы
    - Covers fields: `pinout`, `function/read-write/refresh` (таблица режимов), `polarity` (RAS/CAS/WR активные уровни — из таблицы), `tCAS` (tA(CAS): Б ≤70 / В ≤90 / Г,Д ≤120-150 нс), `tDF`-аналог (Б ≤35 / В ≤40 / Г ≤60 / Д ≤90 нс), `refresh` (период ≥2 мс), `supply` (Ucc 5±10% Б/В; 5±5% Г/Д; Icc стат ≤3,2–4 мА, дин ≤30–45 мА), `package` (2103.16-5, Н23.16-18, 2103.16-8)
    - Quote: `doc_id=РУ5-СЛ; file=eandc.ru/pdf/mikroskhema/k565ru5.pdf; page=1; table=Режимы работы; field=pinout,tCAS,tDF,refresh,supply,package; notes=grade Д: VIL ≤0,6 В (Б/В ≤0,8), Ucc ±5%`
    - Readability: читаемо (текстовый PDF, не скан)
    - Notes/risks: полный набор RAS/CAS-таймингов (tRC, tRAS, tRP, tRCD, tRSH, tCSH, tCRP, tRWL, address setup/hold) в листе РУ5 **отсутствует**
  - Doc ID: РУ3-Методика
    - Kind: secondary (кросс-тип, явная пометка обязательна)
    - Title: паспорт К565РУ3А/Б/В/Г с полной таблицей временных параметров серии
    - URL: https://ipelectron.ru/upload/iblock/4d0/4d03c76d_5f6c_11e4_b987_94de807b8e28_039951e9_5f6e_11e4_b987_94de807b8e28.pdf
    - Pages/figures/tables: таблица: tCY, tCY(RMW), t*CY, tW(RAS), tREC(RAS), tW(CAS), tSU(RAS-CAS), tH(RAS-A), tH(CAS-A), tW(WR), tH(CAS-DI), t*W(CAS), tA(CAS), TREF — со значениями по градациям (например tSU(RAS-CAS) 20–30 нс; tH(RAS-A) 75–100 нс)
    - Covers fields: **перечень** параметров + числа для РУ3; на РУ5 напрямую не переносить без пометки `secondary_cross_type`
    - Notes/risks: пересечение с РУ5 только через общую методику серии — по вашему запрету объединение запрещено
  - Doc ID: РУ7-PageMode
    - Kind: secondary (другой тип, 64К×4)
    - Title: паспорт К565РУ7 со страничным режимом
    - URL: https://www.cxemateka.ru/ftp/k565ru7.pdf
    - Notes/risks: страничный режим РУ5 подтверждается только косвенно
  - Doc ID: 2164A-Intel
    - Kind: secondary (аналог)
    - Title: Intel 2164A, Order 210425-001 — полный RAS/CAS AC + page mode
    - URL: https://minuszerodegrees.net/memory/4164/datasheet_2164A.pdf
    - Covers fields: tRAC/tCAC/tREF/tRP/tRCD/tRSH/tCSH/tRAH/tASC/tCAH/tAR/tOFF + tPC/tPCM/tCP/tRPM1; 128 refresh-циклов, A7 безразличен
    - Notes/risks: **конфликт «128 vs 256 строк»**: справочник Лебедева (archive.org/stream/B-001-014-436, табл. 1.1 и разд. по серии 565) даёт 256 строк для РУ5Б; практика ZX-PK/BK-0010 — 128 строк. Зафиксировать как открытый конфликт; безопасная стратегия — перебор 256 строк RAS-only (~61,5 мкс из 2 мс)

### К573РФ2

- **Status:** primary_found (лучший документ всей подборки)
- **Candidates:**
  - Doc ID: РФ2-ТУ-Восток
    - Kind: **primary** (заводское ТУ, полный скан)
    - Title: ТУ 6КО.348.422-02 ТУ — микросхема К573РФ2/КС573РФ2
    - Doc number/TУ: 6КО.348.422-02ТУ
    - Publisher/manufacturer: ФГУП «НПП Восток» (Санкт-Петербург)
    - Year/revision: см. штамп на скане
    - URLs: https://eandc.ru/pdf/mikroskhema/k573rf2.pdf ; http://rdk.regionsv.ru/orion128dallas/k573rf2.pdf
    - Pages/figures/tables: назначение выводов (18=CE, 20=OE, 21=WR/RD, A1–A11, B1–B8); электрические характеристики (UDOL ≤0,40 В @ IOL 2,1 мА; UDOH ≥2,4 В @ IOH 0,4 мА; Icc чтение ≤80 мА (+25°) / ≤100 мА (−60°); хранение ≤20/≤25 мА; IwR/RD ≤6/≤10 мА; Ili ≤10 мкА; tA(addr) ≤0,45 мкс; tA(CE) ≤0,45 мкс; tA(OE) ≤0,20 мкс; хранение 100 000 ч вкл. / 50 000 ч выкл.; CI ≤8 пФ; Ncy ≥100); диаграмма режима записи; стирание λ=253,7 нм, экспозиция 1,5·10⁵ Вт·с/м²; Uprog 24,5±0,2 В на выв. 21
    - Covers fields: `pinout DIP24`, `polarity CE/OE/WR` (назначение из ТУ; активные уровни — из таблицы режимов ниже), `read AC (tA)`, `program AC` (диаграмма записи), `supply`, `package` (210Б.24-5 / 2120.24-12.01/17/18)
    - Quote: `doc_id=РФ2-ТУ-Восток; tu=6КО.348.422-02; file=eandc.ru/pdf/mikroskhema/k573rf2.pdf; field=pinout,supply,DC,readAC,programAC; notes=подлинник ТУ`
    - Readability: скан читаем; в текстовых версиях полярность CE/OE читается неуверенно
    - Notes/risks: второй ТУ-вариант бК0.347.222-02ТУ (ielekt.ru/datasheet/k573rf2.pdf: UDOL 0,45 @ −60…85 °C; tA(OE) 0,25 мкс; Icc ≤110 мА @ −60°) — **не объединять с 6КО.348.422-02 без явной пометки исполнения**
  - Doc ID: РФ2-Режимы
    - Kind: secondary (справочник Лебедева)
    - Title: «Микросхемы памяти, ЦАП и АЦП», табл. 1.6 — таблица истинности К573РФ2
    - URL: https://archive.org/stream/B-001-014-436/B-001-014-436_djvu.txt
    - Covers fields: `read/program/verify/standby/inhibit mode table`: Хранение CE=1, OE=x, Uпрк=5 В; Программирование Uпрк=25 В (выв. 21); Контроль CE=0, OE=0, Uпрк=25 В; Считывание CE=0, OE=0, Uпрк=5 В; стирание УФ 30 мин
    - Readability: OCR-текст полный (стр. djvu)
    - Notes/risks: `tDF` — **not specified** ни в одном документе; `setup/hold` программирования — только из диаграммы записи ТУ, отдельной таблицы нет

### К584ВМ1

- **Status:** only_secondary
- **Candidates:**
  - Doc ID: ВМ1-oldpc
    - Kind: secondary (скан справочного/описательного документа, provenance паспорта не подтверждена)
    - Title: «K584ВМ1А, К584ВМ1Б… представляют собой 4-разрядную секцию центрального процессора…» — скан описания
    - Publisher: oldpc.su
    - Year/revision: —
    - URL: http://oldpc.su/cpu/cpu_doc/Nef584vm1.pdf
    - Pages/figures/tables: УГО К584ВМ1/КР584ВМ1; 3000 интегральных элементов; исполнения ВМ1А/ВМ1Б
    - Covers fields: частично `package/signal assignment` (УГО), частично `supply/DC`
    - Readability: **OCR повреждён** — токи и точные подписи не читаются; нужен просмотр оригинала
    - Notes/risks: это скан, но не паспорт ТУ — номера ТУ на скане искать при просмотре
  - Doc ID: ВМ1-silirium
    - Kind: secondary
    - Title: справочник серии К584 (гл. по МПК 584) — ALU, RF 8×4, WR/XWR, INCR, BPOS, PLA, RMK; 8 арифметических операций; 6 типов сдвигов (LSR/LSL/ASR/ASL/RSR/RSL, одинарная/удвоенная точность); 459 микроопераций; 4 режима POS; G/P на пару с К155ИП4; Tc 400 нс (А) / 1000 нс (Б); Iинж 180 мА; P 216 мВт; IOL/IOH по группам выводов
    - URL: http://www.silirium.ru/datasheets/ussr-k584vm1.pdf ; дубль структуры: http://www.155la3.ru/datafiles/k584vm1.pdf
    - Covers fields: частично `microinstruction/function table` (обзорно), `AC timing` (групповые Tc), `supply/DC` (частично, OCR)
    - Notes/risks: полный pinout 48 выв. — только из вторичных источников (xstud.org, табл. 3.1); паспорт ТУ серии — только бумага. Симулятор X584 (github.com/kodemeister/X584) даёт полный набор 9-разрядных микроинструкций, но это **модель, не документ**

### K155TM2

- **Status:** primary_partial
- **Candidates:**
  - Doc ID: ТМ2-155-34p
    - Kind: primary (вероятно скан паспорта; provenance загрузчика ETC1 не подтверждена)
    - Title: К155ТМ2 — многостраничный скан
    - Publisher: alldatasheet (загрузчик ETC1)
    - Year/revision: —
    - URL: https://www.alldatasheet.com/html-pdf/125474/ETC1/K155TM2/504/5/K155TM2.html
    - Pages/figures/tables: 34 стр.; pinout; таблица истинности; fmax ≤15 МГц; tPD вкл ≤40 / выкл ≤25 нс; IIL по выводам (D,S ≤−1,6 мА; C,R ≤−3,2 мА); IIH 40/80 мкА; Isc −18…−55 мА; Icc ≤30 мА; корпуса 201.14-1/-8
    - Covers fields: `pinout`, `DFF function table`, `polarity`, `min pulse/fmax` (15 МГц), `supply/DC`, `package`
    - Quote: `doc_id=ТМ2-155-34p; file=alldatasheet.com/.../K155TM2; pages=34; field=pinout,function_table,fmax,DC,package; notes=provenance не подтверждена — сверить титульный лист`
    - Readability: скан читаем (судя по превью — сверить при скачивании)
    - Notes/risks: `setup/hold/recovery/removal` — **в советских паспортах физически отсутствуют** (система нормирования по ГОСТ 19480-74 не включала эти поля); только через SN7474 (secondary: tsu 20 нс, th 5 нс, fmax 25 МГц)
  - Doc ID: ТМ2-155-eandc
    - Kind: primary (справочный лист) / catalog reprint
    - URL: https://eandc.ru/pdf/mikroskhema/k155tm2.pdf
    - Covers fields: дублирует статические данные, добавляет «70 интегральных элементов»

### К1533ТМ2

- **Status:** primary_partial
- **Candidates:**
  - Doc ID: ТМ2-1533-eandc
    - Kind: primary (справочный лист) / catalog reprint
    - Title: КР1533ТМ2 — справочный лист
    - URL: https://eandc.ru/pdf/mikroskhema/kr1533tm2.pdf (дубли: https://static.chipdip.ru/lib/041/DOC001041522.pdf ; http://solit.su/wp-content/uploads/2018/07/sklad/kr1533tm2.pdf ; ipelectron iblock 2a2/…)
    - Pages/figures/tables: pinout 14 выв.; таблица истинности с недопустимыми состояниями (S=R=0); tPD по S/R ≤15/≤13 нс; по C ≤18/≤16 нс; Icc ≤4 мА; IIL: S/R ≤−0,4 мА, D/C ≤−0,2 мА; IIH ≤20 мкА; IOL 4/8 мА; IOH −0,4 мА; корпус 2102Ю.14-В (по integral.by)
    - Covers fields: `pinout`, `DFF function table`, `polarity`, `supply/DC`, `package`
    - Quote: `doc_id=ТМ2-1533-eandc; file=eandc.ru/pdf/mikroskhema/kr1533tm2.pdf; field=pinout,function_table,DC; notes=4 независимых дубля одного листа — консистентность подтверждена`
    - Readability: читаемо
    - Notes/risks: `setup/hold/recovery/removal/min pulse/fmax` — отсутствуют в листе; только ALS74A (**secondary**, с фиксацией конфликта fmax: National DM74ALS74A 34 МГц vs TI 70 МГц). Прототип SN74ALS74 — по карточке производителя integral.by (secondary)

## 3. Raw download manifest

| File/URL | Type | Doc ID | Retrieved date | SHA256 | License/provenance note |
|---|---|---|---|---|---|
| eandc.ru/pdf/mikroskhema/k573rf2.pdf | ТУ (скан) | РФ2-ТУ-Восток | 2026-11 (сессия) | — | подлинное заводское ТУ 6КО.348.422-02; вычислить sha256sum при загрузке |
| rdk.regionsv.ru/orion128dallas/k573rf2.pdf | ТУ (скан) | РФ2-ТУ-Восток (дубль) | 2026-11 | — | сверить с первым сканом побайтово/визуально |
| eandc.ru/pdf/mikroskhema/k565ru5.pdf | справочный лист | РУ5-СЛ | 2026-11 | — | переиздание дилера; дата mtime 2017-09-12 |
| ipelectron.ru/upload/iblock/4d0/4d03c76d…pdf | паспорт (скан) | РУ3-Методика | 2026-07-30 (access) | — | полная AC-таблица серии; mtime 2024-07-10 |
| cxemateka.ru/ftp/k565ru7.pdf | паспорт (скан) | РУ7-PageMode | 2026-11 | — | вторичный для РУ5 |
| minuszerodegrees.net/memory/4164/datasheet_2164A.pdf | datasheet аналога | 2164A-Intel | 2026-11 | — | Intel, 210425-001; secondary |
| archive.org/stream/B-001-014-436/B-001-014-436_djvu.txt | справочник (текст) | РФ2-Режимы / Лебедев | 2026-09-27 | — | полный OCR-текст; табл. 1.6; secondary |
| 155la3.ru/datafiles/kr1531ip3.pdf | справочный лист (скан) | ИП3-1531-155la3 | 2026-11 | — | оцифровка справочника; secondary |
| 155la3.ru/datafiles/k584vm1.pdf | справочный лист (скан) | ВМ1-silirium/155la3 | 2026-11 | — | secondary |
| oldpc.su/cpu/cpu_doc/Nef584vm1.pdf | скан описания | ВМ1-oldpc | 2024-02-19 (access) | — | OCR повреждён; просмотреть оригинал |
| silirium.ru/datasheets/ussr-k584vm1.pdf | справочник | ВМ1-silirium | 2026-11 | — | secondary |
| eandc.ru/pdf/mikroskhema/k155la3.pdf | справочный лист | ЛА3-СЛ | 2026-11 | — | catalog reprint |
| eandc.ru/pdf/mikroskhema/k155tm2.pdf | справочный лист | ТМ2-155-eandc | 2026-11 | — | catalog reprint |
| alldatasheet.com/…/K155TM2.html → PDF (34 стр.) | скан паспорта (предполож.) | ТМ2-155-34p | 2026-11 | — | provenance загрузчика не подтверждена |
| eandc.ru/pdf/mikroskhema/kr1533tm2.pdf | справочный лист | ТМ2-1533-eandc | 2026-11 | — | catalog reprint; 4 дубля |
| static.chipdip.ru/lib/041/DOC001041522.pdf | справочный лист (дубль) | ТМ2-1533-eandc | 2026-11 | — | подтверждение консистентности |
| ipelectron.ru/upload/iblock/d4c/d4ca8cb1…pdf | справочный лист | ИП3-1533-СЛ | 2026-11 | — | таблица функций 16 операций |
| radioaktiv.ru/ds/ti/sdas235.pdf | datasheet (AS) | AS882A-TI | 2026-11 | — | TI SDAS235; secondary, перекрёстная серия |
| files.stroyinf.ru/index2.php?…id=1386 | стандарт СЭВ | ЛА3-СЭВ | 2026-11 | — | СТ СЭВ 505-77; methodology |
| qrz.ru/reference/kozak/adv/advh21.htm (+4 зеркала) | каталог-перечень | ИП16-каталог | 2006–2015 (mtime) | — | каталог запрещён как verified |

## Открытые конфликты и рекомендации

1. **«128 vs 256 строк» РУ5** — Лебедев (первоисточник серии) vs практика ZX. Не закрывать ни той, ни другой стороной; в timing.json держать оба варианта с пометкой.
2. **ИП3/ИП4-1533 аналоги** — ALS (4 источника) vs LS/S (справочник 1993). Не «resolved», а «conflict documented» до появления первичного документа.
3. **fmax ALS74A** — National 34 vs TI 70 МГц. В timing.json — консервативное значение с двумя ссылками.
4. **К573РФ2: два ТУ** (6КО.348.422-02 и бК0.347.222-02) с разными параметрами — привязать к разным исполнениям, не слить.
5. Для «пробивных» позиций (ИП16-1531, ВМ1-паспорт, setup/hold) честный вывод: в открытом доступе первичных документов нет; путь только через бумажные справочники (Шило 1993; «Паспорта серий К584») или запрос на завод-изготовитель.

Могу следующим шагом собрать всё это в структурированный файл (например `primary_evidence.md` + заготовка `chip_evidence.json` со статусами полей) — скажите, если нужно.

---

## Источник: wave11-b-verified-workpackages

# Wave 11 / Owner A — B-verified workpackages

Статус: **planning / blocked** (historical baseline). Принятый пользователем контракт: **user_accepted_provisional** (2026-11-27) для доступных сканов/каталогов/search-intake; original primary-passport WPs below remain as the strict technical baseline and gaps register.

This document does not by itself add verified data; it records the strict source requirements. The user-accepted provisional status and parameter intake are fixed in `docs/b-verified-evidence-pack.md`, `docs/archive/bv-intake.md`, and `chip_specs/evidence/b-verified-requirements.json`.

## Граница и глобальный блокер

- **B-verified остаётся blocked до получения первичных источников** для каждого типа: заводской паспорт, ТУ, полный даташит производителя или эквивалентный первичный документ со сканом/страницей/рисунком, достаточный для извлечения обязательных полей.
- Вторичные справочники, каталоги, энциклопедии, пересказы, аналоги 74xx/F/ALS/AS и C#-эталон **не заменяют** первичный паспорт для B-verified.
- Запрещено invent/подставлять ns, pinout, polarity, setup/hold/recovery/removal, RAS/CAS AC, supply, package, fan-out, verified-статусы или «правдоподобные» оценки.
- Любое поле, не извлечённое из первичного источника с явной ссылкой на страницу/рисунок, остаётся `missing`/`secondary_only`/`blocked` в evidence-pack.

Входные артефакты плана:
- `docs/b-verified-evidence-pack.md`
- `docs/b-acceptance.md`
- `chip_specs/evidence/b-verified-requirements.json`
- `docs/archive/bom-planning.md`
- соответствующие `chip_specs/*.json`

Общий критерий готовности WP: получен первичный источник; обязательные поля извлечены с `source_scan_page` (файл/URL + страница/рисунок); `chip_specs/<id>.json` и `chip_specs/evidence/b-verified-requirements.json` обновлены согласованно; доказательства проходят review без secondary-only gaps; соответствующие тесты/валидация метаданных зелёные. До этого WP не повышает confidence до `verified`.

## WP-BV-01 — K155LA3 (TTL, 4×2И-НЕ)

| Поле | Содержание |
|---|---|
| Цель | Подтвердить первичными данными K155LA3 для B-verified: корпус, выводы, функция, уровни/питание, timing contract. |
| Входные артефакты | Первичный заводской паспорт/ТУ/скан страницы для K155LA3; текущие `chip_specs/k155la3.json`, `chip_specs/evidence/b-verified-requirements.json`, запись в `docs/b-verified-evidence-pack.md`. |
| Обязательные поля для извлечения | `pinout`, `function_table`, `polarity`, `setup_hold_recovery_removal` (для комбинаторного элемента — явный первичный timing contract/применимость), `ras_cas_ac` (не DRAM: явная неприменимость только если подтверждается границей источника; не утверждать AC), `supply`, `package`, `source_scan_page`. |
| Критерий готовности | Все применимые поля извлечены из primary с page/figure; `source_scan_page` заполнен; статусы полей в evidence JSON переходят из blocked/secondary_only/missing в подтверждённое primary-состояние по процессу проекта; spec не содержит invented ns/pinout. |
| Запреты | Не invent ns/pinout/verified. Не повышать до `verified` на secondary eandc/catalog. Не копировать 7400 timing как паспортный факт. |
| Зависимость/блокер | **BLOCKED**: отсутствует первичный scan/page (`source_scan_page=missing`); pinout/function/polarity/supply/package сейчас secondary-only. |
| Тесты/метаданные после источника | Обновить `chip_specs/k155la3.json` (confidence/evidence/provenance/notes), `chip_specs/evidence/b-verified-requirements.json`, `docs/b-verified-evidence-pack.md`; при необходимости обновить `reports/bom.json`/BOM metadata только через подтверждённый pipeline; прогнать schema/validation tests для chip specs и evidence-pack, плюс регрессию BOM/timing report генерации. |

## WP-BV-02 — K1533IP3 / K1533IP4 (ALU + CLA, К1533)

| Поле | Содержание |
|---|---|
| Цель | Закрыть primary evidence для пары АЛУ/ускоренного переноса K1533IP3 и K1533IP4. |
| Входные артефакты | Первичные паспорта/ТУ/сканы страниц для K1533IP3 и K1533IP4 отдельно; `chip_specs/k1533ip3.json`, `chip_specs/k1533ip4.json`, evidence-pack/requirements записи. |
| Обязательные поля для извлечения | Для каждого: `pinout`, `function_table` (IP3: операции/коды S/M/Cn/выходы; IP4: CLA equations/table и carry behaviour), `polarity`, `setup_hold_recovery_removal` (применимость/timing contract), `ras_cas_ac` (не DRAM), `supply`, `package`, `source_scan_page`. |
| Критерий готовности | Оба типа имеют независимые primary page refs; function table и polarity подтверждены первично; нет переноса 74LS181/74S182 чисел/полярностей как советских verified фактов. |
| Запреты | Не invent ns/pinout/verified. Не утверждать verified ALU opcodes/carry polarity по secondary. Не считать analog/class эквивалент достаточным для B-verified. |
| Зависимость/блокер | **BLOCKED**: `source_scan_page=missing` для обоих; IP3 function_table/polarity blocked; IP4 polarity blocked. |
| Тесты/метаданные после источника | Обновить оба `chip_specs/k1533ip*.json`, evidence JSON/MD; пересмотреть metadata зависимых ALU/CLA моделей только после primary extraction; прогнать chip-spec/evidence validation и тесты, затрагивающие ALU/CLA netlist assumptions/timing metadata. |

## WP-BV-03 — K1531IP3 / K1531IP4 / K1531IP16 (F-series ALU/CLA, critical path)

| Поле | Содержание |
|---|---|
| Цель | Получить primary evidence для F-series кандидатов критического пути; без него не заявлять B-verified для 20 MHz stretch path. |
| Входные артефакты | Первичные паспорта/ТУ/сканы для K1531IP3, K1531IP4, K1531IP16; `chip_specs/k1531ip3.json`, `chip_specs/k1531ip4.json`, `chip_specs/k1531ip16.json`, evidence-pack/requirements, `docs/archive/bom-planning.md` (stretch note). |
| Обязательные поля для извлечения | Для каждого: `pinout`, `function_table`, `polarity`, `setup_hold_recovery_removal` (применимость/timing contract), `ras_cas_ac` (не DRAM), `supply`, `package`, `source_scan_page`. Для IP16 особенно: pin assignment, carry grouping/behavior, package/pin count. |
| Критерий готовности | Для каждого типа есть primary scan/page и извлечённые обязательные поля; отсутствующие pinout/function/supply не закрываются аналогами; BOM stretch-вариант может ссылаться только на подтверждённые primary поля. |
| Запреты | Не invent ns/pinout/verified. Не копировать 74F181/74F182/74F882/AS882/ACT11882 числа или pin maps как Soviet verified facts. Не утверждать package/pin count IP16 без первичного документа. |
| Зависимость/блокер | **BLOCKED**: у всех трёх `source_scan_page=missing`; IP3/IP4 pinout missing/blocked; IP16 почти все поля missing; spec confidence IP16 provisional. |
| Тесты/метаданные после источника | Обновить `chip_specs/k1531ip3.json`, `k1531ip4.json`, `k1531ip16.json`, evidence JSON/MD; если появится verified package/pinout, обновить BOM assumptions/timing metadata и связанные validation tests; прогнать schema/evidence tests и любые ALU carry-path tests, использующие эти типы как metadata references. |

## WP-BV-04 — K565RU5 (DRAM 64K×1)

| Поле | Содержание |
|---|---|
| Цель | Собрать primary DRAM evidence для K565RU5, достаточное для B-verified timing/supply/pinout, без закрытия AC gaps оценками. |
| Входные артефакты | Первичный паспорт/ТУ/полный datasheet производителя со страницами по pinout, mode table, AC timing diagrams/таблицам; `chip_specs/k565ru5.json`, evidence-pack/requirements. |
| Обязательные поля для извлечения | `pinout`, `function_table` (DRAM modes: read/write/refresh/page mode как применимо), `polarity` (/RAS,/CAS,/WE и др.), `setup_hold_recovery_removal` (адресные/setup-hold/recovery поля как в паспорте), `ras_cas_ac` (полный требуемый набор AC: tRAC/tRAS/tRP/tCAS/tRCD/tCAC/tRC/refresh и др., только если в primary), `supply`, `package`, `source_scan_page`. |
| Критерий готовности | Полный DRAM AC/timing contract извлечён из primary с page refs; нет частичного "verified timing" при отсутствующих обязательных AC полях; timing/supply/pinout согласованы в spec и evidence. |
| Запреты | Не invent ns/pinout/verified. Не утверждать полный RAS/CAS AC, refresh/page-mode closure или verified `timing.json` по частичным secondary данным. Не переносить аналоговые DRAM timings. |
| Зависимость/блокер | **BLOCKED**: `source_scan_page=missing`; `ras_cas_ac=blocked`; `setup_hold_recovery_removal=missing`; текущие timing данные secondary/partial. |
| Тесты/метаданные после источника | Обновить `chip_specs/k565ru5.json`, evidence JSON/MD; после полного primary AC — обновить timing metadata/generation inputs и отчёты, только если pipeline помечает источник как primary; прогнать chip-spec/evidence validation, timing report/BOM consistency checks, DRAM-related model tests. |

## WP-BV-05 — К573РФ2 / K573RF2 (EPROM 2K×8)

| Поле | Содержание |
|---|---|
| Цель | Подтвердить primary pinout/mode/timing/electrical contract для K573RF2. |
| Входные артефакты | Первичный ТУ/паспорт/скан с страницами для pinout, режимов, временных диаграмм и электрических параметров; `chip_specs/k573rf2.json`, evidence-pack/requirements. |
| Обязательные поля для извлечения | `pinout`, `function_table` (read/program/standby и др. режимы по источнику), `polarity` (CE/OE/WR/VPP control polarity), `setup_hold_recovery_removal` (setup/hold/write pulse/timing как применимо), `ras_cas_ac` (не DRAM), `supply` (включая VCC/VPP/levels/currents по primary), `package`, `source_scan_page`. |
| Критерий готовности | Pin numbers и mode table извлечены из primary; CE/OE/WR polarity подтверждена; timing/electrical поля имеют page refs; отсутствие поля не маскируется secondary. |
| Запреты | Не invent ns/pinout/verified. Не утверждать verified read/program/standby behavior, CE/OE/WR polarity или write timing без primary page. |
| Зависимость/блокер | **BLOCKED**: `source_scan_page=missing`; pinout missing; function_table/polarity blocked; setup/hold/recovery/removal missing. |
| Тесты/метаданные после источника | Обновить `chip_specs/k573rf2.json`, evidence JSON/MD; обновить memory/ROM metadata consumers и provenance; прогнать chip-spec/evidence validation, BOM/report consistency checks, любые ROM/EPROM metadata tests. |

## WP-BV-06 — К584ВМ1 / K584VM1 (4-bit slice)

| Поле | Содержание |
|---|---|
| Цель | Получить primary evidence для микропроцессорной секции K584VM1, где сейчас отсутствуют pinout/function/timing/package. |
| Входные артефакты | Первичный паспорт/ТУ/скан с полным pinout, описанием микрокоманд/режимов, timing и package; `chip_specs/k584vm1.json`, evidence-pack/requirements, `docs/archive/bom-planning.md`. |
| Обязательные поля для извлечения | `pinout`, `function_table` (микрокоманды/операции/register model/режимы по primary), `polarity`, `setup_hold_recovery_removal` (setup/hold/fmax/timing contract как применимо), `ras_cas_ac` (не DRAM), `supply`, `package` (включая pin count/corpus), `source_scan_page`. |
| Критерий готовности | Есть primary page refs для pinout, microinstruction/function semantics, timing и package; cycle data не подменяет gate/timing contract; все обязательные поля имеют явный статус. |
| Запреты | Не invent ns/pinout/verified. Не утверждать verified microinstruction semantics, pin assignment, package/pin count, fmax/setup/hold без primary. Не трактовать cycle как gate delay. |
| Зависимость/блокер | **BLOCKED**: `source_scan_page=missing`; pinout/function/polarity/setup_hold/package missing; supply secondary-only. |
| Тесты/метаданные после источника | Обновить `chip_specs/k584vm1.json`, evidence JSON/MD; обновить BOM/procurement metadata и любые K584-related model assumptions; прогнать chip-spec/evidence validation, BOM report checks, tests covering K584 metadata/selection logic. |

## WP-BV-07 — К155ТМ2 / K155TM2 (dual DFF, TTL)

| Поле | Содержание |
|---|---|
| Цель | Подтвердить primary DFF contract для K155TM2: pinout, truth table, polarity/edge, timing и electrical. |
| Входные артефакты | Первичный паспорт/ТУ/скан K155TM2; `chip_specs/k155tm2.json`, evidence-pack/requirements. |
| Обязательные поля для извлечения | `pinout`, `function_table` (DFF truth/mode table), `polarity` (S/R/CLK/Q polarity and edge), `setup_hold_recovery_removal` (setup, hold, recovery/removal, min pulse/clock width/fmax если есть), `ras_cas_ac` (не DRAM), `supply`, `package`, `source_scan_page`. |
| Критерий готовности | Все timing поля либо извлечены из primary, либо явно отсутствуют в primary с page ref; никакие 74xx estimates не перенесены; pinout/function/polarity/supply/package имеют primary provenance. |
| Запреты | Не invent ns/pinout/verified. Не подставлять 74xx/7474 estimates как verified/presumed Soviet values. Не повышать confidence без primary scan/page. |
| Зависимость/блокер | **BLOCKED**: `source_scan_page=missing`; `setup_hold_recovery_removal=missing`; остальные ключевые поля secondary-only. |
| Тесты/метаданные после источника | Обновить `chip_specs/k155tm2.json`, evidence JSON/MD; обновить timing metadata для DFF consumers после primary extraction; прогнать chip-spec/evidence validation, timing/report generation checks, DFF/register-related tests. |

## WP-BV-08 — КР1533ТМ2 / K1533TM2 (dual DFF, ALS)

| Поле | Содержание |
|---|---|
| Цель | Подтвердить primary DFF contract для K1533TM2, включая отсутствующие timing и полный electrical contract. |
| Входные артефакты | Первичный паспорт/ТУ/скан K1533TM2; `chip_specs/k1533tm2.json`, evidence-pack/requirements. |
| Обязательные поля для извлечения | `pinout`, `function_table` (DFF truth/mode table), `polarity` (S/R/CLK/Q polarity and edge), `setup_hold_recovery_removal` (setup, hold, recovery/removal, min pulse/fmax guarantee как в primary), `ras_cas_ac` (не DRAM), `supply` (полный contract: VIH/VIL/VOH/VOL/IOH/IOL/Icc и др. по primary), `package`, `source_scan_page`. |
| Критерий готовности | Primary page refs покрывают timing и electrical contract; отсутствующие в secondary VIH/VIL/VOH/VOL/IOH/IOL закрыты только primary или явно помечены по первичному источнику; MHz ratings не используются как design guarantee без primary. |
| Запреты | Не invent ns/pinout/verified. Не использовать 74ALS74 estimates, 30/70/100 MHz или аналоговые ratings как verified design guarantee. Не заполнять отсутствующие electrical поля догадками. |
| Зависимость/блокер | **BLOCKED**: `source_scan_page=missing`; `setup_hold_recovery_removal=missing`; supply secondary-only/incomplete. |
| Тесты/метаданные после источника | Обновить `chip_specs/k1533tm2.json`, evidence JSON/MD; обновить timing/electrical metadata consumers; прогнать chip-spec/evidence validation, timing/report generation checks, DFF/register-related tests. |

## Порядок выполнения после разблокировки

1. Получить первичный источник и зафиксировать `source_scan_page` (файл/URL + страница/рисунок) для конкретного поля.
2. Извлечь только поля, явно присутствующие в primary; не переносить analog/secondary числа.
3. Обновить `chip_specs/<id>.json` provenance/confidence/evidence и синхронизировать `chip_specs/evidence/b-verified-requirements.json` + `docs/b-verified-evidence-pack.md`.
4. Прогнать валидацию метаданных/схем и регрессионные тесты, затронутые изменённым типом.
5. Только после закрытия обязательных полей и review рассматривать повышение статуса за пределы blocked/secondary-only; до этого B-verified остаётся blocked.

