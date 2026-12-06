#!/usr/bin/env python3
"""Longest combinational path in a Yosys JSON netlist.

Yosys' built-in ``ltp`` only excludes generic ``$dff``/``$ff`` cells.  A
Gowin-mapped netlist uses ``DFF*``/``SP*``/``DPX*`` primitives, so ``ltp``
traverses registers and block RAM and reports false loops.  This tool builds
the same graph from a Yosys JSON and excludes:

  * ``DFF*`` / ``SDFF*``  (flip-flops are path boundaries)
  * ``IBUF`` / ``OBUF`` / ``IOBUF`` / ``TBUF`` (I/O cells)
  * ``SP*`` / ``DP*`` / ``SDP*`` / ``BSRAM`` / ``RAM*`` (block RAM)

The result is the longest *register-to-register* combinational cell chain,
useful for comparing RTL changes before a full P&R run.  It is a cell-count
estimate, not a delay/ns or fmax number.

Usage:
    python tools/netlist_ltp.py <netlist.json> [--top TOP] [--exclude PREFIX ...]

``--exclude`` drops cells whose instance name starts with the prefix, so a
long path can be attributed by removing one hierarchy at a time.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict, deque


FF_PREFIX = ("DFF", "SDFF", "DFFE", "DFFCE", "DFFPE", "DFFRE", "DFFSE")
IO_PREFIX = ("IBUF", "OBUF", "IOBUF", "TBUF")
MEM_PREFIX = ("SP", "DP", "SDP", "SPX", "DPX", "BSRAM", "RAM")


def is_comb(cell_type: str) -> bool:
    return not (
        cell_type.startswith(FF_PREFIX)
        or cell_type.startswith(IO_PREFIX)
        or cell_type.startswith(MEM_PREFIX)
        or cell_type in ("VCC", "GND")
    )


def longest_path(cells: dict, exclude: tuple[str, ...]) -> list[str]:
    allowed = {
        name
        for name, cell in cells.items()
        if is_comb(cell["type"]) and not any(name.startswith(p) for p in exclude)
    }

    # Net bit -> driving cell.  Only combinational drivers are edges; a RAM or
    # flip-flop output is a path source (the consuming cell starts at distance
    # zero), which matches registered RAM/FF timing.
    driver: dict[int, str] = {}
    for name in allowed:
        cell = cells[name]
        for port, bits in cell.get("connections", {}).items():
            if cell.get("port_directions", {}).get(port) == "output":
                for bit in bits:
                    if isinstance(bit, int) and bit >= 0:
                        driver[bit] = name

    succ: dict[str, list[str]] = defaultdict(list)
    indeg = {name: 0 for name in allowed}
    for name in allowed:
        cell = cells[name]
        seen: set[str] = set()
        for port, bits in cell.get("connections", {}).items():
            if cell.get("port_directions", {}).get(port) != "input":
                continue
            for bit in bits:
                if not (isinstance(bit, int) and bit >= 0 and bit in driver):
                    continue
                pred = driver[bit]
                if pred != name and pred in allowed and pred not in seen:
                    seen.add(pred)
                    succ[pred].append(name)
                    indeg[name] += 1

    queue = deque(name for name, deg in indeg.items() if deg == 0)
    dist = {name: 0 for name in allowed}
    prev: dict[str, str | None] = {name: None for name in allowed}
    order = 0
    while queue:
        name = queue.popleft()
        order += 1
        for nxt in succ[name]:
            if dist[name] + 1 > dist[nxt]:
                dist[nxt] = dist[name] + 1
                prev[nxt] = name
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                queue.append(nxt)

    if not dist:
        return []
    end = max(dist, key=dist.get)
    chain: list[str] = []
    while end is not None:
        chain.append(end)
        end = prev[end]
    chain.reverse()
    print(
        "cells=%d comb=%d processed=%d longest=%d"
        % (len(cells), len(allowed), order, len(chain)),
        file=sys.stderr,
    )
    return chain


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("json", help="Yosys write_json netlist")
    parser.add_argument("--top", default="", help="top module name")
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        help="instance-name prefix to ignore (repeatable)",
    )
    args = parser.parse_args()

    with open(args.json, "r", encoding="utf-8") as handle:
        design = json.load(handle)
    top = args.top or next(iter(design["modules"]))
    cells = design["modules"][top]["cells"]
    chain = longest_path(cells, tuple(args.exclude))

    hierarchy = Counter(".".join(name.split(".")[:4]) for name in chain)
    for prefix, count in hierarchy.most_common(10):
        print("%5d %s" % (count, prefix))
    print()
    for index, name in enumerate(chain):
        print("%4d %-8s %s" % (index, cells[name]["type"], name))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
