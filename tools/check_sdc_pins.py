#!/usr/bin/env python3
"""Fail-closed check that every SDC create_clock target exists in the netlist.

nextpnr-himbaechel binds ``create_clock ... [get_pins {cell/pin}]`` by exact
name.  ``get_pins`` only logs a warning ("cell pin '...' not found") and drops
the object, so a renamed register silently leaves the domain on the ``--freq``
fallback.  This tool parses the profile SDC and verifies each target against
the synthesized JSON before P&R, then exits non-zero if anything is unbound.

Supported SDC forms (the only forms nextpnr-himbaechel implements):
    create_clock -name <name> -period <ns> [get_ports {port}]
    create_clock -name <name> -period <ns> [get_pins {cell/pin}]

Anything else (create_generated_clock, set_clock_groups, ...) is rejected
because the installed nextpnr errors out on it.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

CLOCK_RE = re.compile(
    r"create_clock\s+(?:-name\s+\S+\s+)?(?:-period\s+([0-9.]+)\s+)?"
    r"\[\s*get_(ports|pins)\s*\{\s*([^}]+?)\s*\}\s*\]"
)
UNSUPPORTED = re.compile(r"\b(create_generated_clock|set_clock_groups|set_max_delay|multiply_by|divide_by)\b")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", required=True, type=Path, help="synthesized nextpnr JSON")
    ap.add_argument("--sdc", required=True, type=Path, help="profile SDC")
    args = ap.parse_args(argv)

    sdc = args.sdc.read_text(encoding="utf-8")
    # Strip comments so documentation mentions of unsupported commands do not
    # trip the checks.
    sdc = "\n".join(line.split("#", 1)[0] for line in sdc.splitlines())
    for bad in UNSUPPORTED.findall(sdc):
        print(f"ERROR: unsupported SDC construct {bad!r} (nextpnr-himbaechel rejects it)", file=sys.stderr)
        return 2

    decls = []
    for m in CLOCK_RE.finditer(sdc):
        period, kind, target = m.group(1), m.group(2), m.group(3).strip()
        decls.append((period, kind, target))
    if not decls:
        print("ERROR: no create_clock declarations found", file=sys.stderr)
        return 2

    print(f"loading {args.json} ...", flush=True)
    d = json.loads(args.json.read_text(encoding="utf-8"))
    # The netlist is flattened; the top module is the one with the 'top' attr
    # or the only module that has cells.
    mods = [m for m in d.get("modules", {}).values() if m.get("cells")]
    if not mods:
        print("ERROR: no module with cells in JSON", file=sys.stderr)
        return 2
    # The flattened top has by far the most cells; vendor/lib modules are small.
    m = max(mods, key=lambda x: len(x.get("cells", {})))
    ports = m.get("ports", {})
    cells = m.get("cells", {})

    bad = 0
    print(f"{'period(ns)':>10}  {'kind':5}  {'target':70}  bound")
    for period, kind, target in decls:
        ok = False
        if kind == "ports":
            ok = target in ports
        else:
            if "/" in target:
                cell, pin = target.rsplit("/", 1)
                c = cells.get(cell)
                ok = bool(c) and pin in c.get("port_directions", {})
        if not ok:
            bad += 1
        print(f"{period or '?':>10}  {kind:5}  {target[:70]:70}  {'yes' if ok else 'NO'}")
    if bad:
        print(f"\nERROR: {bad} create_clock target(s) not bound; refusing to fall back to --freq", file=sys.stderr)
        return 1
    print("\nall create_clock targets bound")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
