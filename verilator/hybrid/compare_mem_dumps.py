#!/usr/bin/env python3
"""Compare two $writememh dumps, ignoring address/comment formatting.

Icarus writes `// 0x...` address comments; Verilator writes bare words.  Both
use one 12-hex-digit 48-bit word per line, so a line-based parser is stable.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

WORD = re.compile(r"^[0-9a-fA-F]{12}$")


def words(path: Path) -> list[str]:
    out: list[str] = []
    for line in path.read_text(encoding="ascii", errors="ignore").splitlines():
        s = line.strip()
        if WORD.fullmatch(s):
            out.append(s.lower())
    return out


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: compare_mem_dumps.py A.mem B.mem", file=sys.stderr)
        return 2
    a_path, b_path = Path(sys.argv[1]), Path(sys.argv[2])
    a, b = words(a_path), words(b_path)
    print(f"{a_path.name}: {len(a)} words")
    print(f"{b_path.name}: {len(b)} words")
    if len(a) != len(b):
        print("DIFF word count")
        return 1
    diff = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
    if diff:
        i = diff[0]
        print(f"DIFF {len(diff)} words; first at {i:05o}: {a[i]} != {b[i]}")
        return 1
    print(f"EXACT {len(a)}/{len(a)} words")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
