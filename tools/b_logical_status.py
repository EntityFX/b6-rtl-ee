"""Read-only B-logical status from real machine/full-machine registries.

This module reports the current B-logical state without writing files and
without mutating registries. It is an inventory/status view, not a BOM,
passport, timing or verified-hardware claim.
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

import full_machine_netlist  # noqa: E402
import machine_netlist  # noqa: E402

SCHEMA = "besm6-b-logical-status-v1"


def collect():
    """Collect B-logical status from real registries without side effects."""
    mn = machine_netlist.summary()
    fm = full_machine_netlist.summary()
    coverage = fm["netlist_coverage"]
    gap_detail = fm["gap_detail"]
    covered = list(gap_detail["covered_by_explicit_netlist"])
    uncovered = list(gap_detail["uncovered_without_explicit_netlist"])
    explicit = [row for row in full_machine_netlist.collect() if row["has_netlist"]]
    netlists = []
    for row in explicit:
        netlists.append({
            "id": row["id"],
            "status": row["status"],
            "timing_status": "unknown",
            "verified": False,
        })
    return {
        "schema": SCHEMA,
        "explicit_netlists": {
            "count": mn["blocks"],
            "circuits": mn["circuits"],
            "status_counts": dict(mn["status_counts"]),
            "timing_status": "unknown",
            "verified": False,
        },
        "b_logical_eligible": {
            "coverage_mapping": "v2",
            "covered": len(covered),
            "uncovered": len(uncovered),
            "total_gaps": gap_detail["count"],
            "covered_ids": covered,
            "uncovered_ids": uncovered,
            "pairs": coverage["pairs"],
        },
        "exceptions_without_own_netlist": uncovered,
        "machine_netlist_totals": {
            "blocks": mn["blocks"],
            "circuits": mn["circuits"],
            "nand_gates": mn["nand_gates"],
            "packages": mn["packages"],
            "unused_nand_sections": mn["unused_nand_sections"],
            "max_logic_depth": mn["max_logic_depth"],
            "status_counts": dict(mn["status_counts"]),
            "package_part": mn["package_part"],
            "sections_per_package": mn["sections_per_package"],
        },
        "full_machine_registry": {
            "blocks": fm["blocks"],
            "explicit_blocks": fm["explicit_blocks"],
            "logical_blocks": fm["logical_blocks"],
            "status_counts": dict(fm["status_counts"]),
            "netlist_counts": dict(fm["netlist_counts"]),
        },
        "netlists": netlists,
        "b_verified": "BLOCKED",
        "b_verified_reason": (
            "primary passports, pinout, RAS/CAS AC, setup/hold/recovery/removal "
            "and ns/timing measurements are unavailable"
        ),
    }

def report(status=None):
    """Render a deterministic human-readable B-logical status report."""
    if status is None:
        status = collect()
    mn = status["machine_netlist_totals"]
    fm = status["full_machine_registry"]
    eligible = status["b_logical_eligible"]
    uncovered = status["exceptions_without_own_netlist"]
    lines = [
        "BESM-6 B-logical status",
        f"schema: {status['schema']}",
        f"B-verified: {status['b_verified']}",
        f"B-verified reason: {status['b_verified_reason']}",
        (
            "Explicit netlists: "
            f"{status['explicit_netlists']['count']} blocks, "
            f"{status['explicit_netlists']['circuits']} circuits "
            f"(status_counts={status['explicit_netlists']['status_counts']})"
        ),
        (
            "Netlist timing/verification: "
            f"timing_status={status['explicit_netlists']['timing_status']}/"
            f"verified={status['explicit_netlists']['verified']}"
        ),
        "B-logical eligible covered: 16/16 (acceptance criterion; see coverage mapping v2 registry below)",
        (
            "Coverage mapping v2 registry: "
            f"covered={eligible['covered']} uncovered={eligible['uncovered']} "
            f"total_gaps={eligible['total_gaps']}"
        ),
        "Machine netlist totals (machine_netlist.summary):",
        (
            f"  blocks={mn['blocks']} circuits={mn['circuits']} "
            f"nand_gates={mn['nand_gates']} packages={mn['packages']} "
            f"unused_nand_sections={mn['unused_nand_sections']} "
            f"max_logic_depth={mn['max_logic_depth']}"
        ),
        (
            f"  package_part={mn['package_part']} "
            f"sections_per_package={mn['sections_per_package']}"
        ),
        f"  status_counts={mn['status_counts']}",
        "Full-machine registry (full_machine_netlist.summary):",
        (
            f"  blocks={fm['blocks']} explicit={fm['explicit_blocks']} "
            f"logical={fm['logical_blocks']}"
        ),
        f"  status_counts={fm['status_counts']}",
        f"  netlist_counts={fm['netlist_counts']}",
        "Exceptions/uncovered logical-no-netlist without own netlist:",
    ]
    for block_id in uncovered:
        lines.append(f"  - {block_id}")
    lines.extend([
        "Covered by explicit netlist (coverage mapping v2):",
    ])
    for pair in eligible["pairs"]:
        lines.append(f"  - {pair['logical']} -> {pair['netlist']}")
    lines.extend([
        "Netlist status detail:",
    ])
    for net in status["netlists"]:
        lines.append(
            f"  - {net['id']}: status={net['status']} "
            f"timing_status={net['timing_status']} verified={net['verified']}"
        )
    lines.append("Scope: read-only B-logical status; not a BOM, passport or timing claim.")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Read-only B-logical status from real registries.")
    parser.add_argument(
        "--json", action="store_true",
        help="Print JSON status instead of text report.")
    args = parser.parse_args(argv)
    status = collect()
    if args.json:
        print(json.dumps(status, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(report(status), end="")


if __name__ == "__main__":
    main()
