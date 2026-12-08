#!/usr/bin/env python3
"""Aggregate Yosys mapped cell counts per hierarchy block.

Read-only, deterministic JSON parser.  It expects a Yosys ``write_json``
netlist that still contains module instances (i.e. a synthesis run that did
*not* run ``flatten``).  For each module instance under the top it sums the
local LUT1..LUT4 cells (and DFF*/BSRAM when present) and groups them by a
configurable module-name mapping.

A flattened netlist (the normal measurement flow) has no hierarchy; the tool
then reports only the flat total and says so, rather than inventing a split.

Usage:
    python tools/lut_by_block.py synth.json --top besm6_tang138k_vga_board_top
    python tools/lut_by_block.py synth.json --json-out blocks.json

The numbers are per this flow.  They are not additive with standalone OOC
numbers for the same modules (different boundaries, shared logic and ABC9
optimisation).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any


LUT_TYPES = ("LUT1", "LUT2", "LUT3", "LUT4")
BSRAM_RE = re.compile(r"^(SP|DP|SDP|SPX|DPX|SDPX)")
# Tech/library models also appear as JSON modules.  Do not treat them as
# design hierarchy (they are leaf cells, not blocks).
LIBRARY_RE = re.compile(
    r"^(\$|LUT|DFF|ALU|MUX|BUF|IBUF|OBUF|TBUF|IOBUF|RAM|DP|SP|SDP|GND|VCC|"
    r"GSR|PINCFG|CLKDIV|PLL|OSER|IDES|ODDR|IDDR|DQ)")


def is_design_module(name: str, modules: dict[str, Any]) -> bool:
    return name in modules and not LIBRARY_RE.match(name)


def _is_dff(t: str) -> bool:
    return t.startswith("DFF")


def _is_bsram(t: str) -> bool:
    return bool(BSRAM_RE.match(t))


# Module-name prefix -> report group.  First match wins; the order is from the
# most specific service blocks to the generic CPU/board glue.
GROUPS: list[tuple[str, str]] = [
    ("besm6_math", "math (E50..E56)"),
    ("besm6_fp_core", "FPU unit (inside math)"),
    ("besm6_print", "print (E64)"),
    ("besm6_media", "media (E57/E70/E71)"),
    ("besm6_xc_wrapper", "xc wrapper / dispatch"),
    ("besm6_supervisor", "supervisor"),
    ("besm6_mmu", "MMU/TLB"),
    ("besm6_core_pipe", "CPU core (pipeline)"),
    ("besm6_core", "CPU core"),
    ("besm6_alu", "CPU alu"),
    ("besm6_decoder", "CPU decoder"),
    ("besm6_address_unit", "CPU address unit"),
    ("besm6_arch_regs", "CPU arch regs"),
    ("besm6_extracode", "CPU extracode"),
    ("besm6_cpu_top", "CPU top glue"),
    ("besm6_bus", "bus"),
    ("besm6_mem", "memory controller/BSRAM"),
    ("besm6_dram", "memory controller/BSRAM"),
    ("besm6_sd_", "SD/FAT loader/menu"),
    ("besm6_fat", "SD/FAT loader/menu"),
    ("besm6_job", "SD/FAT loader/menu"),
    ("besm6_file_list", "SD/FAT loader/menu"),
    ("besm6_dub_menu", "SD/FAT loader/menu"),
    ("besm6_tang_sd_menu", "SD/FAT loader/menu"),
    ("besm6_video", "video text + UI/page RAM"),
    ("besm6_font", "video text + UI/page RAM"),
    ("besm6_tang_video", "video text + UI/page RAM"),
    ("besm6_cdc", "CDC/RTC/input"),
    ("besm6_rtc", "CDC/RTC/input"),
    ("besm6_timer", "CDC/RTC/input"),
    ("besm6_uart", "CDC/RTC/input"),
    ("besm6_ps2", "CDC/RTC/input"),
    ("besm6_ui_keys", "CDC/RTC/input"),
    ("besm6_input", "CDC/RTC/input"),
    ("besm6_tang_input", "CDC/RTC/input"),
    ("besm6_boot", "boot/ROM"),
    ("besm6_periph", "peripheral bridge"),
    ("besm6_irq", "IRQ"),
    ("besm6_soc", "SoC glue"),
    ("besm6_tang138k", "board/CST/glue/top"),
    ("besm6_tang_clock", "board/CST/glue/top"),
    ("besm6_hdmi", "board/CST/glue/top"),
    ("besm6_tmds", "board/CST/glue/top"),
]


def group_for(module: str) -> str:
    for prefix, group in GROUPS:
        if module.startswith(prefix):
            return group
    return "other/glue"


def _counts(module: dict[str, Any]) -> tuple[int, int, int, int]:
    lut = dff = bsram = 0
    lut4 = 0
    for cell in module.get("cells", {}).values():
        t = cell.get("type", "")
        if t.startswith("LUT"):
            lut += 1
            if t == "LUT4":
                lut4 += 1
        elif _is_dff(t):
            dff += 1
        elif _is_bsram(t):
            bsram += 1
    return lut, lut4, dff, bsram


def aggregate(design: dict[str, Any], top: str) -> dict[str, dict[str, int]]:
    modules = design.get("modules", {})
    if top not in modules:
        raise SystemExit(f"top module {top!r} not in JSON")
    result: dict[str, dict[str, int]] = {}
    seen: set[str] = set()

    def walk(name: str, path: str) -> None:
        mod = modules.get(name)
        if mod is None:
            return
        key = path or "."
        if key in seen:
            return
        seen.add(key)
        lut, lut4, dff, bsram = _counts(mod)
        g = group_for(re.split(r"[.$]", name)[-1])
        row = result.setdefault(g, {"lut": 0, "lut4": 0, "dff": 0,
                                    "bsram": 0, "modules": 0})
        row["lut"] += lut
        row["lut4"] += lut4
        row["dff"] += dff
        row["bsram"] += bsram
        row["modules"] += 1
        for cname, cell in mod.get("cells", {}).items():
            t = cell.get("type", "")
            if is_design_module(t, modules):
                walk(t, f"{path}/{cname}".strip("/"))

    walk(top, "")
    return result


def flat_total(design: dict[str, Any], top: str) -> dict[str, int]:
    mod = design["modules"][top]
    lut, lut4, dff, bsram = _counts(mod)
    return {"lut": lut, "lut4": lut4, "dff": dff, "bsram": bsram}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("json", type=Path)
    ap.add_argument("--top", default=None,
                    help="top module (default: the module marked top)")
    ap.add_argument("--json-out", type=Path, default=None)
    ap.add_argument("--csv", action="store_true")
    args = ap.parse_args(argv)

    design = json.loads(args.json.read_text(encoding="utf-8"))
    modules = design.get("modules", {})
    top = args.top
    if top is None:
        for name, mod in modules.items():
            if mod.get("attributes", {}).get("top"):
                top = name
                break
    if top is None:
        raise SystemExit("no --top and no module with a top attribute")

    # Detect a flattened netlist: no cell whose type is a design module.
    top_mod = modules[top]
    has_children = any(is_design_module(c.get("type", ""), modules)
                       for c in top_mod.get("cells", {}).values())
    if not has_children:
        total = flat_total(design, top)
        print(f"# {args.json.name}: flattened netlist (no hierarchy)")
        print("| Group | LUT1-4 | LUT4 | DFF | BSRAM |")
        print("|---|---:|---:|---:|---:|")
        print(f"| **flat total** | {total['lut']:,} | {total['lut4']:,} | "
              f"{total['dff']:,} | {total['bsram']:,} |")
        if args.json_out:
            args.json_out.write_text(json.dumps(
                {"top": top, "flattened": True, "total": total}, indent=2) + "\n",
                encoding="utf-8")
        return 0

    rows = aggregate(design, top)
    order = sorted(rows, key=lambda g: (-rows[g]["lut"], g))
    print(f"# {args.json.name}: hierarchy from {top}")
    print("| Group | LUT1-4 | LUT4 | DFF | BSRAM | modules |")
    print("|---|---:|---:|---:|---:|---:|")
    tot = {"lut": 0, "lut4": 0, "dff": 0, "bsram": 0}
    for g in order:
        r = rows[g]
        for k in tot:
            tot[k] += r[k]
        print(f"| {g} | {r['lut']:,} | {r['lut4']:,} | {r['dff']:,} | "
              f"{r['bsram']:,} | {r['modules']} |")
    print(f"| **sum** | {tot['lut']:,} | {tot['lut4']:,} | {tot['dff']:,} | "
          f"{tot['bsram']:,} | |")
    if args.json_out:
        args.json_out.write_text(json.dumps(
            {"top": top, "flattened": False, "groups": rows}, indent=2) + "\n",
            encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
