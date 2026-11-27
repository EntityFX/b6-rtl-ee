"""Read-only physical/procurement BOM delta report.

Compares sourced numbers from existing artifacts without inventing new
quantities:
- explicit NAND BOM from reports/bom.json
- planning full-machine estimates computed from chips/chip_budget.py
- missing-for-physical categories from docs/archive/bom-planning.md

No file writes by default. Not a procurement BOM.
"""
from __future__ import annotations

from pathlib import Path
import argparse
import json
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CHIPS = ROOT / "chips"
for path in (str(CHIPS), str(ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

import chip_budget  # noqa: E402

SCHEMA = "besm6-physical-bom-delta-v1"
BOM_JSON = ROOT / "reports" / "bom.json"
DELTA_DOC = "docs/archive/bom-planning.md"
BOM_PROPOSED_DOC = "docs/archive/bom-planning.md"


def _load_bom():
    with BOM_JSON.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _planning_total(include_assoc: bool) -> dict:
    rows = chip_budget.machine_blocks(include_assoc=include_assoc, ram_words=32768)
    logic = sum(x[1] for x in rows)
    ffs = sum(x[2] for x in rows)
    alu_bits = sum(x[3] for x in rows)
    ram_bits = sum(x[5] for x in rows)
    rom_cells = sum(x[6] for x in rows)
    chips = chip_budget.pack(logic, ffs, alu_bits, 32768, ram_bits, rom_cells)
    return {
        "include_assoc": include_assoc,
        "total_packages": sum(chips.values()),
        "breakdown": chips,
        "source": "chips/chip_budget.py: machine_blocks(..., ram_words=32768) + pack(...)",
    }


def _explicit_blocks(bom: dict) -> list[str]:
    blocks = []
    seen = set()
    for subsystem in bom.get("subsystems", []):
        for block in subsystem.get("blocks", []):
            if block not in seen:
                seen.add(block)
                blocks.append(block)
    return blocks


def collect() -> dict:
    """Collect sourced physical-BOM delta status. Read-only, no writes."""
    bom = _load_bom()
    totals = bom["totals"]
    explicit_blocks = _explicit_blocks(bom)
    no_assoc = _planning_total(include_assoc=False)
    with_assoc = _planning_total(include_assoc=True)

    missing_categories = [
        {
            "id": "passports_pinout",
            "title": "Паспорта/pinout и B-verified evidence",
            "source": f"{DELTA_DOC} §2.1; reports/bom.json unknowns[0]",
        },
        {
            "id": "register_storage_package_selection",
            "title": "Register storage package selection (2027 bits inventory-only)",
            "source": f"{DELTA_DOC} §2.2; reports/bom.json registers/unknowns[5]/unmodelled",
        },
        {
            "id": "rom_type_contents",
            "title": "ROM type/contents",
            "source": f"{DELTA_DOC} §2.3; reports/bom.json alternatives.memory_k573rf2/unknowns[6]",
        },
        {
            "id": "carry_select_mux",
            "title": "Carry-select mux",
            "source": f"{DELTA_DOC} §2.4; reports/bom.json alternatives.alu_k1531/unknowns[4]",
        },
        {
            "id": "connectors_power_cooling_pcb",
            "title": "Connectors / power / cooling / PCB",
            "source": f"{DELTA_DOC} §2.5; reports/bom.json unknowns[7]/unmodelled/totals",
        },
        {
            "id": "clock_tree_fanout",
            "title": "Clock tree / fan-out",
            "source": f"{DELTA_DOC} §2.6; reports/bom.json unmodelled; docs/b-verified-evidence-pack.md",
        },
        {
            "id": "d4_host_free_hardware",
            "title": "D4 host-free hardware",
            "source": f"{DELTA_DOC} §2.7; docs/d4-hardware-os-boot-groundwork.md",
        },
    ]

    return {
        "schema": SCHEMA,
        "scope": "read-only delta report; not a physical/procurement BOM",
        "explicit_nand_bom": {
            "source": "reports/bom.json",
            "schema": bom.get("schema"),
            "design": bom.get("design"),
            "generated_from": bom.get("generated_from"),
            "sections_used": totals["sections_used"],
            "packages": totals["packages"],
            "spare_sections": totals["spare_sections"],
            "explicit_netlist_blocks": len(explicit_blocks),
            "explicit_netlist_block_ids": explicit_blocks,
            "package_part": bom["items"][0]["part"] if bom.get("items") else None,
            "sections_per_package": (
                bom["items"][0]["sections_per_package"] if bom.get("items") else None
            ),
            "counted_in_totals_rule": "per-block ceil(NAND/4); alternatives/registers not summed into totals",
        },
        "planning_full_machine_estimates": {
            "source_primary": "chips/chip_budget.py",
            "source_doc": BOM_PROPOSED_DOC,
            "note": "Alternative planning estimates; do not sum them together.",
            "modes": [
                {
                    "id": "no_assoc",
                    "label": "--no-assoc",
                    "total_packages": no_assoc["total_packages"],
                    "breakdown": no_assoc["breakdown"],
                    "source": no_assoc["source"],
                },
                {
                    "id": "with_assoc_buffers",
                    "label": "default with associative/cache buffers",
                    "total_packages": with_assoc["total_packages"],
                    "breakdown": with_assoc["breakdown"],
                    "source": with_assoc["source"],
                },
            ],
        },
        "missing_for_physical_bom": missing_categories,
        "no_new_numbers_policy": (
            "All quantities are read from reports/bom.json or computed by chips/chip_budget.py; "
            "missing categories cite existing docs/reports."
        ),
    }


def report(status: dict | None = None) -> str:
    if status is None:
        status = collect()
    explicit = status["explicit_nand_bom"]
    planning = status["planning_full_machine_estimates"]
    missing = status["missing_for_physical_bom"]

    lines = [
        "BESM-6 physical/procurement BOM delta",
        f"schema: {status['schema']}",
        f"scope: {status['scope']}",
        "",
        "Explicit NAND BOM (sourced):",
        f"  source: {explicit['source']} (schema={explicit['schema']}, design={explicit['design']})",
        f"  sections_used: {explicit['sections_used']}",
        f"  packages: {explicit['packages']}",
        f"  spare_sections: {explicit['spare_sections']}",
        f"  explicit_netlist_blocks: {explicit['explicit_netlist_blocks']}",
        f"  package_part: {explicit['package_part']}",
        f"  sections_per_package: {explicit['sections_per_package']}",
        f"  rule: {explicit['counted_in_totals_rule']}",
        "",
        "Planning full-machine estimates (sourced, alternatives - do not sum):",
        f"  source_primary: {planning['source_primary']}",
        f"  source_doc: {planning['source_doc']}",
    ]
    for mode in planning["modes"]:
        lines.append(
            f"  - {mode['label']}: total_packages={mode['total_packages']} (source: {mode['source']})"
        )
        for part, qty in mode["breakdown"].items():
            if qty:
                lines.append(f"      {part}: {qty}")
    lines.extend([
        "",
        "Missing for physical/procurement BOM (no new numbers):",
    ])
    for item in missing:
        lines.append(f"  - {item['title']} [{item['source']}]")
    lines.extend([
        "",
        f"policy: {status['no_new_numbers_policy']}",
    ])
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Read-only delta between explicit NAND BOM, planning estimates, and physical/procurement BOM gaps."
    )
    parser.add_argument(
        "--json", action="store_true", help="Print JSON report instead of text."
    )
    args = parser.parse_args(argv)
    status = collect()
    if args.json:
        print(json.dumps(status, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(report(status), end="")


if __name__ == "__main__":
    main()
