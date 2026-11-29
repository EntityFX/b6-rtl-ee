"""BOM and timing report from explicit netlist circuits.

Package counts are exact for the current gate graph. Nanosecond timing is null
because no certified chip delays are attached; logic depth and load counts are
reported separately.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from bom import bom_for_circuit  # noqa: E402
from frontend import PackageNetlist  # noqa: E402
from netlist import FUNCTIONAL_PART, build_adder, build_control_checker  # noqa: E402

CIRCUITS = {
    "adder15": lambda: build_adder(15),
    "adder48": lambda: build_adder(48),
    "adder52": lambda: build_adder(52),
    "control-checker": build_control_checker,
}


def report(name):
    if name not in CIRCUITS:
        raise ValueError(f"Unknown circuit: {name}")
    circuit = CIRCUITS[name]()
    packages = PackageNetlist(circuit, part=FUNCTIONAL_PART,
                              sections_per_package=4)
    resources = circuit.resources()
    bom = bom_for_circuit(circuit, part=FUNCTIONAL_PART, sections_per_package=4,
                          confidence="provisional")
    timing = {
        "worst_path_ns": None,
        "logic_depth": resources["max_logic_depth"],
        "max_input_loads": resources["max_internal_input_loads"],
        "delay_source": "unknown: no certified chip delay attached",
        "fanout_limit": None,
        "fanout_violations": [],
        "confidence": "provisional",
    }
    return {
        "schema": "besm6-netlist-report-v1",
        "circuit": name,
        "gates": len(circuit.gates),
        "bom": bom,
        "packages": packages.report(),
        "timing": timing,
        "limitations": ["physical pinout", "gate delays/loads", "power",
                        "routing", "board qualification"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--circuit", choices=tuple(CIRCUITS), default="adder15")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    data = report(args.circuit)
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
