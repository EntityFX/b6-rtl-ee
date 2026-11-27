"""Package count from an explicit NAND circuit (S3 start).

This is a functional package allocation, not an electrical BOM. It can only use
a package section count from a validated ChipSpec; provisional specs keep the
result marked provisional.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from netlist import build_adder  # noqa: E402
from twin_model import load_specs  # noqa: E402


def count_packages(used_sections, sections_per_package=4, spare_sections=0):
    if type(used_sections) is not int or used_sections < 0:
        raise ValueError("used_sections must be a non-negative integer")
    if type(sections_per_package) is not int or sections_per_package < 1:
        raise ValueError("sections_per_package must be positive")
    if type(spare_sections) is not int or spare_sections < 0:
        raise ValueError("spare_sections must be non-negative")
    total = used_sections + spare_sections
    packages = (total + sections_per_package - 1) // sections_per_package
    return {
        "used_sections": used_sections,
        "spare_sections": spare_sections,
        "sections_per_package": sections_per_package,
        "packages": packages,
        "unused_sections": packages * sections_per_package - total,
    }


def bom_for_circuit(circuit, part="K155LA3", sections_per_package=4, spare_sections=0,
                    confidence="provisional"):
    count = count_packages(len(circuit.gates), sections_per_package, spare_sections)
    return {
        "part": part,
        "circuit": circuit.name,
        "nand_gates": len(circuit.gates),
        **count,
        "confidence": confidence,
        "scope": "functional package allocation from explicit NAND netlist; "
                 "not timing, fanout, power or board-qualified BOM",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--circuit", choices=("adder15", "adder48", "adder52"),
                        default="adder15")
    parser.add_argument("--spec-dir", type=Path,
                        default=Path(__file__).resolve().parents[1] / "chip_specs")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    # Use the package capacity declared by the K155LA3 twin, not an invented one.
    specs = {spec.id: spec for spec in load_specs(args.spec_dir)}
    if "k155la3" not in specs:
        raise ValueError("K155LA3 twin is required")
    sections = specs["k155la3"].sections
    width = int(args.circuit[5:])
    circuit = build_adder(width)
    report = bom_for_circuit(circuit, sections_per_package=sections,
                             confidence=specs["k155la3"].confidence)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
