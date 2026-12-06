#!/usr/bin/env python3
"""Stream a Yosys JSON netlist and report mapped cells grouped by source.

The Tang 138K full-machine flow flattens the design, so the instance hierarchy
is mostly gone from cell names.  Every mapped cell still carries a Yosys `src`
attribute whose first `|`-separated component is the original RTL location,
for example `sv\\rtl\\besm6_print.sv:123.4-125.9|.../cells_map.v:...`.
This tool groups mapped cells by that source file (and optionally by line
range) without loading the multi-hundred-MB JSON into memory.

Usage:
    python analyze_json.py NETLIST.json --by-src
    python analyze_json.py NETLIST.json --by-src --top 80 --lines

Output is a TSV table.
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter, defaultdict

CELL_RE = re.compile(
    rb'"([^"]+)"\s*:\s*\{\s*"hide_name"\s*:\s*[01]\s*,\s*"type"\s*:\s*"([^"]+)"'
    rb'(.*?)"port_directions"',
    re.S,
)
SRC_RE = re.compile(rb'"src"\s*:\s*"(.*?)"')
CHUNK = 32 * 1024 * 1024
OVERLAP = 4096

LUT_TYPES = {"LUT1", "LUT2", "LUT3", "LUT4"}
MUX_TYPES = {"MUX2_LUT5", "MUX2_LUT6", "MUX2_LUT7", "MUX2_LUT8"}
BSRAM_RE = re.compile(r"^(SP|SPX9|SPX16|DPX9|DPX9B|DPX16|SDPX9B|SDPX16)$")


def family(cell_type: str) -> str:
    if cell_type in LUT_TYPES:
        return cell_type
    if cell_type == "ALU":
        return "ALU"
    if cell_type.startswith("DFF") or cell_type.startswith("SDFF"):
        return "DFF"
    if cell_type in MUX_TYPES:
        return "MUX"
    if BSRAM_RE.match(cell_type):
        return "BSRAM"
    return "other"


def parse_src(blob: bytes) -> tuple[str, int]:
    m = SRC_RE.search(blob)
    if not m:
        return ("<no-src>", 0)
    first = m.group(1).decode("utf8", "replace").split("|")[0]
    # Normalise Windows separators and strip the line/column suffix.
    path = first.replace("\\", "/")
    if ":" in path:
        path, _, rest = path.partition(":")
        try:
            line = int(rest.split(".")[0].split("-")[0])
        except ValueError:
            line = 0
    else:
        line = 0
    # Keep the last two path components (dir/file.sv) for readability.
    parts = [p for p in path.split("/") if p]
    key = "/".join(parts[-2:]) if len(parts) >= 2 else path
    return (key, line)


def class_name(name: str, ctype: str) -> str:
    if BSRAM_RE.match(ctype):
        # Memory instance prefixes such as `dut.g_video_ui.u_video_ui.u_video.page0_mem.0.0`
        if ".u_video." in name:
            mem = name.split(".u_video.", 1)[1].split(".", 1)[0]
            return f"BSRAM:{mem}"
        if ".u_mem." in name:
            return "BSRAM:main"
        if "sd_menu" in name:
            return "BSRAM:sd_menu"
        return "BSRAM:other"
    return ctype


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("netlist")
    ap.add_argument("--by-src", action="store_true")
    ap.add_argument("--lines", action="store_true", help="also show per-line buckets")
    ap.add_argument("--top", type=int, default=60)
    ap.add_argument("--filter", default="")
    args = ap.parse_args()

    counts: dict[str, Counter] = defaultdict(Counter)
    line_counts: Counter = Counter()

    tail = b""
    with open(args.netlist, "rb") as fh:
        while True:
            chunk = fh.read(CHUNK)
            if not chunk:
                break
            data = tail + chunk
            for m in CELL_RE.finditer(data):
                name = m.group(1).decode("ascii", "replace")
                ctype = m.group(2).decode("ascii", "replace")
                if args.filter and args.filter not in name:
                    continue
                src, line = parse_src(m.group(3))
                key = class_name(name, ctype) if BSRAM_RE.match(ctype) else src
                counts[key][family(ctype)] += 1
                counts[key]["cells"] += 1
                if BSRAM_RE.match(ctype):
                    counts[key][ctype] += 1
                elif line:
                    line_counts[(src, line)] += 1
            tail = data[-OVERLAP:]

    print("source\tcells\tLUT1\tLUT2\tLUT3\tLUT4\tLUT_all\tALU\tDFF\tMUX\tBSRAM\tBSRAM_parts")
    rows = sorted(counts.items(), key=lambda kv: -kv[1]["cells"])
    for src, c in rows[: args.top]:
        if c["cells"] == 0:
            continue
        lut_all = sum(c.get(t, 0) for t in LUT_TYPES)
        parts = ",".join(
            f"{k}={v}" for k, v in sorted(c.items()) if BSRAM_RE.match(k) and v
        )
        print(
            f"{src}\t{c['cells']}\t{c.get('LUT1',0)}\t{c.get('LUT2',0)}\t"
            f"{c.get('LUT3',0)}\t{c.get('LUT4',0)}\t{lut_all}\t{c.get('ALU',0)}\t"
            f"{c.get('DFF',0)}\t{c.get('MUX',0)}\t{c.get('BSRAM',0)}\t{parts}"
        )
    if args.lines:
        print("\ntop source lines by mapped-cell count:")
        for (src, line), n in line_counts.most_common(args.top):
            print(f"{src}:{line}\t{n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
