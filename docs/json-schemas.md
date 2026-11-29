# Схемы отчётов и контрактов

Документ описывает форматы JSON-отчётов и read-only контрактов, которые
генерируются из netlist/реестров, а не заполняются вручную. Любое число имеет
источник и статус. `analog`, `estimate` и `not_specified` нельзя выдавать за
`verified`.

Примеры ниже сохраняют исторические имена K155LA3/K565RU5 как иллюстрацию
формы. Текущий функциональный корпус логики — **КР1554ЛА3** (4×2И-НЕ),
статус ровно `provisional-secondary`: первичный ТУ/паспорт производителя не
найден, `timingStatus="unknown"`, временного закрытия нет. Вторичные источники:
[Bitran](https://bitran.ru/documentation/mikroskhemy/kr1554la3/),
[eandc](https://eandc.ru/catalog/kr1554la3/); полный перечень conditional-
значений и конфликт 6.5/8 нс против 8.5 нс — в
[`b-verified-evidence-pack.md`](b-verified-evidence-pack.md). Готовность
остаётся **38.4% → 38.4%** (29.11.2026), `verified=false`,
`hardwareOsBootProven=false`.

## Общие статусы

| Поле | Значения |
|---|---|
| `source_quality` | `primary`, `secondary`, `analog`, `estimate`, `not_specified` |
| `confidence` | `verified`, `secondary`, `provisional` |
| `status` | `pass`, `fail`, `unknown`, `not_applicable` |

Правила:

- `primary` — заводской паспорт/ТУ или полный даташит производителя;
- `secondary` — справочник, дилерский PDF, сводная таблица;
- `analog` — только 74xx/иностранный аналог, советский документ не найден;
- `estimate` — инженерная оценка/сценарий, не паспорт;
- `not_specified` — параметра нет в документе (не ноль и не «unknown»).

## `timing.json`

```json
{
  "schema": "besm6-timing-v1",
  "generated_from": "netlist+chip_specs",
  "design": "besm6-k155",
  "clock": {
    "target_hz": 10000000,
    "period_ns": 100.0,
    "period_status": "estimate",
    "domains": [
      {
        "name": "cpu",
        "period_ns": 100.0,
        "skew_ns": {"value": null, "status": "unknown"},
        "jitter_ns": {"value": null, "status": "unknown"}
      }
    ]
  },
  "conditions": {
    "temperature_c": 25,
    "voltage_v": 5.0,
    "load_pf": 50,
    "corner": "max"
  },
  "paths": [
    {
      "id": "au.datapath.sum51",
      "block": "au.datapath",
      "start": "A[0]",
      "end": "A[51]",
      "elements": 108,
      "delay_ns": {
        "min": null,
        "typ": null,
        "max": null,
        "status": "unknown",
        "source_quality": "not_specified",
        "sources": []
      },
      "setup_ns": {
        "value": null, "status": "unknown", "source_quality": "not_specified"
      },
      "hold_ns": {
        "value": null, "status": "unknown", "source_quality": "not_specified"
      },
      "skew_ns": {
        "value": null, "status": "unknown", "source_quality": "not_specified"
      },
      "margin_ns": {
        "value": null, "status": "unknown", "source_quality": "not_specified"
      },
      "slack_ns": {
        "min": null, "typ": null, "max": null, "status": "unknown"
      },
      "result": "unknown"
    }
  ],
  "memory": {
    "part": "K565RU5",
    "grade": "B",
    "trac_ns": {"value": null, "status": "not_specified"},
    "trc_ns": {"value": 230.0, "status": "secondary"},
    "refresh": {"rows": 256, "interval_ms": 2.0, "status": "secondary"},
    "page_mode": {"supported": "estimate", "status": "unknown"}
  },
  "violations": [
    {
      "type": "setup",
      "path": "au.datapath.sum51",
      "status": "unknown",
      "detail": "no primary delay/setup data"
    }
  ],
  "summary": {
    "worst_path_ns": null,
    "max_frequency_hz": null,
    "meets_target": null,
    "paths_pass": 0,
    "paths_fail": 0,
    "paths_unknown": 1
  },
  "unknowns": [
    "KR1554LA3 primary TU/passport, pinout and tPLH/tPHL",
    "K155LA3 tPLH/tPHL primary (historical example part)",
    "K155TM2 setup/hold",
    "K565RU5 full RAS/CAS AC"
  ],
  "assumptions": [
    "K155/1533 delays are not substituted by 74xx unless status=analog"
  ],
  "sources": []
}
```

Обязательные правила:

- `paths[].delay_ns` — min/typ/max; отсутствующее значение `null` + статус.
- `slack_ns` не считается, если задержка или setup/hold `unknown`.
- `max_frequency_hz` не выводится из `delay_ns=null`.
- `memory` — отдельный раздел; DRAM AC не смешивается с логикой.
- Для К565РУ5 `tRAC`/`tRC`/`tRAS`/... должны быть отдельными полями.
- `sources` — URL/файл+страница, не «интернет».
- `unknowns` — человекочитаемые блокеры, не дублируют null-поля.

## `bom.json`

```json
{
  "schema": "besm6-bom-v1",
  "generated_from": "machine_netlist+chip_specs",
  "design": "besm6-k155",
  "items": [
    {
      "part": "K155LA3",
      "designation": "К155ЛА3",
      "package": "DIP14",
      "quantity": 944,
      "sections_used": 3751,
      "sections_per_package": 4,
      "spare_sections": 25,
      "boards": ["CPU-F"],
      "power_mw": null,
      "confidence": "secondary",
      "source_quality": "primary",
      "sources": ["https://eandc.ru/pdf/mikroskhema/k155la3.pdf"],
      "notes": "package count from explicit NAND netlist"
    }
  ],
  "subsystems": [
    {
      "name": "CPU",
      "items": ["K155LA3"],
      "packages": 944,
      "status": "partial"
    }
  ],
  "totals": {
    "packages": 944,
    "sections_used": 3751,
    "spare_sections": 25,
    "power_w": null,
    "cost_rub": {"min": null, "typ": null, "max": null}
  },
  "alternatives": [
    {
      "id": "alu_k1533",
      "description": "K1533IP3 + K1533IP4",
      "items": [
        {"part": "K1533IP3", "quantity": 13, "confidence": "secondary"},
        {"part": "K1533IP4", "quantity": 5, "confidence": "secondary"}
      ],
      "status": "secondary"
    }
  ],
  "unknowns": [
    "pinout/package for K1533IP3 not primary",
    "K565RU5 full AC missing"
  ],
  "assumptions": [],
  "sources": []
}
```

Числа в примере иллюстративны и отражают базу волны 4. Более поздняя
историческая точка волны 6 — 7 164 корпуса, 28 609 секций, 47 запасных секций.
Текущий реестровый netlist (другой scope, не CPU composite): 47 651 NAND и
11 928 функциональных корпусов КР1554ЛА3; CPU-only composite v3 — 219 099
NAND и 54 788 функциональных корпуса. Все эти числа — функциональный учёт
из netlist, не электрический/закупочный BOM.

Обязательные правила:

- `quantity` — целое; `sections_used`/`spare_sections` отдельно.
- `confidence` — по `chip_specs`; `source_quality` — по конкретному полю.
- `power_mw` не считается по GE; только по паспорту.
- `alternatives` не суммируются с основным BOM.
- `cost_rub` — только диапазон, без ложной точности.
- `boards` — логическая/физическая принадлежность, если известна.
- `unknowns` — блокеры BOM.

## `reports/full-machine.json`

`reports/full-machine.json` — инвентарный отчёт полного реестра блоков: явные
NAND-netlist, логические/no-netlist блоки и покрытие между ними. Это не
электрический BOM и не паспортная верификация.

```json
{
  "schema": "besm6-full-machine-netlist-v2",
  "scope": "full-machine block inventory: explicit NAND circuits plus logical and no-netlist blocks; not an electrical BOM",
  "blocks": [
    {
      "id": "control_store_decoder_netlist",
      "source_id": "control_store_decoder_netlist",
      "title": "NAND decoder for the 320-entry control store",
      "module": "chips.control_store_decoder_netlist",
      "owner": "cu.control_store",
      "owners": ["cu.control_store"],
      "kind": "explicit netlist",
      "status": "separate",
      "netlist": "explicit",
      "has_netlist": true,
      "covered_by": null,
      "covers": "control_store",
      "gates": 12006,
      "nand_gates": 12006,
      "packages": 3002,
      "depth": 32,
      "unused_nand_sections": 2,
      "circuits": [{"name": "...", "nand_gates": 12006, "packages": 3002, "max_logic_depth": 32, "max_internal_input_loads": 257}],
      "tests": ["tests/test_control_store_decoder_netlist.py"],
      "unmodelled": ["..."],
      "notes": "..."
    },
    {
      "id": "control_store",
      "has_netlist": false,
      "netlist": "none",
      "covered_by": "control_store_decoder_netlist",
      "covers": null,
      "gates": null,
      "nand_gates": null,
      "packages": null,
      "depth": null,
      "unused_nand_sections": null,
      "circuits": []
    }
  ],
  "statuses": ["integrated", "observe-only", "separate", "logical", "no-netlist"],
  "explicit_statuses": ["integrated", "observe-only", "separate"],
  "status_counts": {"integrated": 7, "logical": 19, "no-netlist": 16, "observe-only": 2, "separate": 24},
  "netlist_kinds": ["explicit", "none"],
  "netlist_counts": {"explicit": 33, "none": 35},
  "gaps": ["uvu_transfer", "block_io", "..."],
  "gap_detail": {
    "blocks_without_explicit_netlist": ["..."],
    "count": 35,
    "covered_by_explicit_netlist": ["..."],
    "uncovered_without_explicit_netlist": ["..."],
    "no_test_blocks": [],
    "register_open": ["A", "...", "UCOMMAND"],
    "unmodelled_count": 216
  },
  "netlist_coverage": {
    "pairs": [{"logical": "control_store", "netlist": "control_store_decoder_netlist"}],
    "covered_logical_blocks": 21,
    "uncovered_logical_blocks": 14
  },
  "register_storage": {
    "count": 46,
    "storage_bits": 2027,
    "status_counts": {"allocated-not-connected": 0, "integrated": 34, "missing": 0, "observe-only": 4, "partial": 8},
    "open": ["A", "...", "UCOMMAND"],
    "packages": null,
    "gates": null,
    "counted_in_totals": false,
    "note": "..."
  },
  "totals": {
    "blocks": 68,
    "circuits": 36,
    "explicit_blocks": 33,
    "logical_blocks": 35,
    "max_logic_depth": 194,
    "nand_gates": 47651,
    "packages": 11928,
    "unused_nand_sections": 61
  },
  "package_part": "KR1554LA3",
  "sections_per_package": 4,
  "unmodelled": ["..."]
}
```

Обязательные правила/факты:

- `schema` — `besm6-full-machine-netlist-v2`.
- `blocks[]` содержит и явные, и логические/no-netlist строки. Для явных
  netlist есть `circuits`, числовые `gates`/`nand_gates`/`packages`/`depth`/
  `unused_nand_sections`; для логических/no-netlist эти поля `null`/пустые, а
  `has_netlist=false`, `netlist="none"`.
- `covered_by` и `covers` связывают логическую строку и явный reference netlist.
  Связь инвентарная: она не превращает логическую строку в явную NAND-схему и не
  удаляет её из gaps/inventory.
- `netlist_coverage` фиксирует покрытие: `pairs[]` (`logical`, `netlist`),
  `covered_logical_blocks`, `uncovered_logical_blocks`.
- `gap_detail` фиксирует разрыв инвентаря: `blocks_without_explicit_netlist`,
  `count`, `covered_by_explicit_netlist`, `uncovered_without_explicit_netlist`,
  `no_test_blocks`, `register_open`, `unmodelled_count`.
- `register_storage` — инвентарь регистрового хранения; `packages`/`gates`
  остаются `null`, `counted_in_totals=false`. Это не DFF/latch BOM.
- `totals`/top-level package counts относятся к явным netlist; логические блоки
  не дают нулевых gate/package totals.
- Числа в этом примере приведены к текущему реестровому учёту
  (47 651 / 11 928, `package_part=KR1554LA3`). Ранняя пара 47 953 / 12 003
  относится к отдельному регистровому netlist и не является итогом машины;
  `confidence` для КР1554ЛА3 — `provisional-secondary`, не `verified`.

> Удалено при чистке 29.11.2026: read-only инструмент `tools/b_logical_status.py`
> и его JSON-контракт `besm6-b-logical-status-v1`. Актуальные статусы netlist
> берутся напрямую из `chips/machine_netlist.py` и
> `chips/full_machine_netlist.py`; `timing_status="unknown"` и `verified=false`
> без primary passports/pinout/RAS-CAS AC/setup-hold-recovery-removal остаются в силе.

## `not_specified` vs `null` vs `unknown`

- `not_specified` — документ есть, параметра в нём нет (например, `tDF` К573РФ2).
- `unknown` — документ не найден или поле не проверено.
- `null` — техническое отсутствие значения в JSON; всегда сопровождается статусом.

## Запрещено

- подставлять 74xx-числа как советский `verified`;
- считать `max_frequency` из нулевых/неизвестных задержек;
- смешивать `analog` и `primary` в одном статусе;
- писать `verified`, если нет pins/delays;
- помечать КР1554ЛА3 как passport `verified` или `user_accepted` без первичного
  ТУ: вторичные conditional-числа из hosted PDF остаются secondary;
- генерировать BOM из GE без netlist.
