#!/usr/bin/env python3
"""Rank nets in a Yosys JSON netlist by fan-out.

This is a *static* structural analysis: it counts how many cell input pins
each driven net bit reaches.  It does not estimate delay, capacitance or fmax;
it only finds control nets that the router has to distribute very widely.

Usage::

    python tools/netlist_fanout.py netlist.json --top my_top --top-n 30
    python tools/netlist_fanout.py netlist.json --top my_top --markdown out.md

The netlist is the JSON written by ``write_json`` after Gowin technology
mapping (the file used by nextpnr), so cell types are ``DFFCE``, ``LUT4`` ...
and each bit ID is one physical net.

Columns in the report:

  loads    number of input pins driven by the net
  class    structural class inferred from the *consumer pins* first
           (CLEAR/PRESET/SET => reset, CE => clock-enable, CLK => clock)
           and from the name only as a fallback
  clock    clock domain of the driving register (``-`` for combinational
           drivers); for a combinational net the domain is inferred from the
           most common clock of the loads instead
  source   RTL source of the driver when available, else the most common RTL
           source file among the loads (hierarchy names alone are unreliable
           after ``flatten``)
  net      human-readable net alias (the shortest non-hidden name)

Only nets with a real driver are ranked; constants (VCC/GND) are skipped.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

FF_PREFIX = (
    "DFF",
    "SDFF",
    "DFFE",
    "DFFCE",
    "DFFPE",
    "DFFRE",
    "DFFSE",
    "DFFSR",
)
CLOCK_PREFIX = ("BUFG", "BUF", "DCS", "PLL", "rPLL")
CONST_TYPES = ("VCC", "GND")

RESET_PINS = {
    "CLEAR",
    "CLR",
    "PRESET",
    "PRE",
    "SET",
    "RESET",
    "RESETB",
    "RESETN",
    "ARST",
    "RST",
    "RSTB",
    "RSTN",
    "RN",
    "SN",
}
CE_PINS = {"CE", "CLKEN", "EN", "GATE", "CKE"}
CLOCK_PINS = {"CLK", "C", "CK", "CLKA", "CLKB", "HCLKIN"}

CATEGORY_PATTERNS = (
    ("reset", re.compile(r"(^|[_\.])(rst|reset|clear|clr|por)([_\.]|$)", re.I)),
    ("clock-enable", re.compile(r"(^|[_\.])(ce|clk_en|clken|enable|en|send|valid)([_\.]|$)", re.I)),
    ("clock", re.compile(r"(^|[_\.])(clk|clock)([_\.]|$)", re.I)),
    ("page-select", re.compile(r"page_sel|pagesel|page_q", re.I)),
    ("menu", re.compile(r"menu", re.I)),
)

RTL_SRC_RE = re.compile(r"(sv[\\/]rtl[\\/][^|:]+?\.sv)(?::|\||$)")


def _short_name(names: list[tuple[str, int]]) -> str:
    """Pick the friendliest alias for a bit."""
    visible = [n for n, hide in names if not hide and not n.startswith("$")]
    pool = visible or [n for n, _hide in names]
    if not pool:
        return ""
    return min(pool, key=lambda n: (len(n), n))


def _name_category(name: str) -> str:
    for label, pattern in CATEGORY_PATTERNS:
        if pattern.search(name):
            return label
    return ""


def _pin_category(pins: Counter[str]) -> str:
    total = sum(pins.values())
    if not total:
        return ""
    reset = sum(count for pin, count in pins.items() if pin.upper() in RESET_PINS)
    ce = sum(count for pin, count in pins.items() if pin.upper() in CE_PINS)
    clock = sum(count for pin, count in pins.items() if pin.upper() in CLOCK_PINS)
    # A reset net is usually CLEAR on most consumers; CE and CLK likewise.
    if reset * 2 >= total:
        return "reset"
    if ce * 2 >= total:
        return "clock-enable"
    if clock * 2 >= total:
        return "clock"
    # If the consumers are mostly LUT/MUX data pins, it is a logic net even
    # when a generated instance name happens to contain "CE".
    if reset + ce + clock < total // 2:
        return "logic"
    return ""


def _rtl_source(src: str) -> str:
    match = RTL_SRC_RE.search(src or "")
    if not match:
        return ""
    path = match.group(1).replace("\\", "/")
    return path.rsplit("/", 1)[-1]


class Netlist:
    def __init__(self, module: dict[str, Any]) -> None:
        self.cells: dict[str, dict[str, Any]] = module["cells"]
        self.bit_driver: dict[int, tuple[str, str]] = {}
        self.bit_loads: dict[int, list[tuple[str, str]]] = defaultdict(list)
        self.bit_names: dict[int, list[tuple[str, int]]] = defaultdict(list)

        for name, net in module.get("netnames", {}).items():
            hide = int(net.get("hide_name", 0))
            for bit in net.get("bits", []):
                self.bit_names[bit].append((name, hide))

        for cell_name, cell in self.cells.items():
            directions = cell.get("port_directions", {})
            for port, bits in cell.get("connections", {}).items():
                direction = directions.get(port)
                for bit in bits:
                    if not isinstance(bit, int):
                        continue
                    if direction == "output":
                        self.bit_driver.setdefault(bit, (cell_name, port))
                    elif direction in ("input", "inout"):
                        self.bit_loads[bit].append((cell_name, port))

        self._clock_cache: dict[int, str] = {}

    def name(self, bit: int) -> str:
        return _short_name(self.bit_names.get(bit, []))

    def cell_type(self, cell_name: str) -> str:
        return self.cells[cell_name]["type"]

    def clock_of_cell(self, cell_name: str) -> str:
        conns = self.cells[cell_name].get("connections", {})
        for port in ("CLK", "C", "CK", "CLKA", "CLKB"):
            if port in conns:
                bits = [b for b in conns[port] if isinstance(b, int)]
                if bits:
                    return self.name(bits[0]) or f"bit{bits[0]}"
        return ""

    def resolve_clock(self, bit: int, seen: set[int] | None = None) -> str:
        """Follow clock buffers back from a clock pin to a named clock."""
        if bit in self._clock_cache:
            return self._clock_cache[bit]
        seen = seen or set()
        if bit in seen:
            return ""
        seen.add(bit)
        driver = self.bit_driver.get(bit)
        label = self.name(bit)
        if driver is None:
            self._clock_cache[bit] = label
            return label
        cell_name, _port = driver
        ctype = self.cell_type(cell_name)
        if ctype.startswith(CLOCK_PREFIX):
            cell = self.cells[cell_name]
            for port, bits in cell.get("connections", {}).items():
                if cell.get("port_directions", {}).get(port) == "input":
                    for b in bits:
                        if isinstance(b, int):
                            resolved = self.resolve_clock(b, seen)
                            if resolved:
                                self._clock_cache[bit] = resolved
                                return resolved
        self._clock_cache[bit] = label
        return label

    def domain_for_net(self, bit: int) -> str:
        driver = self.bit_driver.get(bit)
        if driver is not None:
            cell_name, _port = driver
            ctype = self.cell_type(cell_name)
            if ctype.startswith(FF_PREFIX):
                return self.clock_of_cell(cell_name) or "-"
        clocks: Counter[str] = Counter()
        for load_cell, _port in self.bit_loads.get(bit, []):
            if self.cell_type(load_cell).startswith(FF_PREFIX):
                clock = self.clock_of_cell(load_cell)
                if clock:
                    clocks[clock] += 1
        if clocks:
            return clocks.most_common(1)[0][0]
        return "-"

    def source_for_net(self, bit: int) -> str:
        driver = self.bit_driver.get(bit)
        if driver is not None:
            cell_name, _port = driver
            rtl = _rtl_source(self.cells[cell_name].get("attributes", {}).get("src", ""))
            if rtl:
                return rtl
        files: Counter[str] = Counter()
        for load_cell, _port in self.bit_loads.get(bit, []):
            rtl = _rtl_source(self.cells[load_cell].get("attributes", {}).get("src", ""))
            if rtl:
                files[rtl] += 1
        if files:
            name, count = files.most_common(1)[0]
            return f"{name} (x{count})"
        return "(techmap)"

    def classify(self, bit: int, name: str) -> str:
        pins = Counter(port for _cell, port in self.bit_loads.get(bit, []))
        pin_class = _pin_category(pins)
        if pin_class in ("reset", "clock-enable", "clock"):
            return pin_class
        name_class = _name_category(name)
        if name_class in ("page-select", "menu"):
            return name_class
        return pin_class or name_class or "logic"

    def fanout_table(self, top_n: int, grep: str | None = None) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        needle = grep.lower() if grep else None
        for bit, loads in self.bit_loads.items():
            driver = self.bit_driver.get(bit)
            if driver is None:
                continue
            cell_name, port = driver
            ctype = self.cell_type(cell_name)
            if ctype in CONST_TYPES or not loads:
                continue
            name = self.name(bit)
            if needle and needle not in name.lower() and needle not in cell_name.lower():
                continue
            rows.append(
                {
                    "bit": bit,
                    "loads": len(loads),
                    "driver_type": ctype,
                    "driver_cell": cell_name,
                    "driver_port": port,
                    "name": name,
                    "clock": self.domain_for_net(bit),
                    "category": self.classify(bit, name),
                    "source": self.source_for_net(bit),
                }
            )
        rows.sort(key=lambda row: (-row["loads"], row["name"]))
        return rows[:top_n]


def _md_escape(text: str) -> str:
    return text.replace("|", r"\|")


def _truncate(text: str, limit: int = 72) -> str:
    if len(text) <= limit:
        return text
    return text[: limit // 2] + "..." + text[-(limit // 2 - 3) :]


def write_markdown(rows: list[dict[str, Any]], path: Path, source: str, top: str) -> None:
    lines = [
        "# Static net fan-out report",
        "",
        f"Source netlist: `{source}`  ",
        f"Top module: `{top}`",
        "",
        "Loads are input-pin connections in the mapped Yosys netlist. This is a",
        "static structural count, not a delay or fmax measurement.",
        "",
        "| # | loads | class | clock | net | driver | source |",
        "|---:|---:|---|---|---|---|---|",
    ]
    for index, row in enumerate(rows, 1):
        name = _md_escape(_truncate(row["name"] or f"bit{row['bit']}"))
        driver = _md_escape(
            _truncate(f"{row['driver_type']} {row['driver_cell']}.{row['driver_port']}")
        )
        lines.append(
            f"| {index} | {row['loads']:,} | {row['category']} | "
            f"`{_md_escape(row['clock'])}` | `{name}` | `{driver}` | "
            f"`{_md_escape(row['source'])}` |"
        )
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("netlist", type=Path, help="Yosys JSON netlist")
    parser.add_argument("--top", help="top module name (default: pick the largest)")
    parser.add_argument("--top-n", type=int, default=30, help="rows to print (default 30)")
    parser.add_argument("--grep", help="only nets whose name or driver contains this text")
    parser.add_argument("--markdown", type=Path, help="also write a Markdown table here")
    args = parser.parse_args(argv)

    with args.netlist.open("r", encoding="utf-8") as handle:
        data = json.load(handle)

    modules = data["modules"]
    if args.top:
        if args.top not in modules:
            print(f"error: module {args.top!r} not found", file=sys.stderr)
            return 2
        top = args.top
    else:
        top = max(modules, key=lambda name: len(modules[name].get("cells", {})))

    netlist = Netlist(modules[top])
    rows = netlist.fanout_table(args.top_n, args.grep)

    header = (
        f"{'#':>3}  {'loads':>7}  {'class':<13}  {'clock':<11}  "
        f"{'source':<28}  driver / net"
    )
    print(f"top module: {top}")
    print(header)
    print("-" * len(header))
    for index, row in enumerate(rows, 1):
        driver = _truncate(
            f"{row['driver_type']} {row['driver_cell']}.{row['driver_port']}", 60
        )
        print(
            f"{index:>3}  {row['loads']:>7,}  {row['category']:<13}  "
            f"{row['clock']:<11}  {row['source']:<28}  {driver} -> "
            f"{_truncate(row['name'] or 'bit' + str(row['bit']), 60)}"
        )

    if args.markdown:
        write_markdown(rows, args.markdown, str(args.netlist), top)
        print(f"\nwrote {args.markdown}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
