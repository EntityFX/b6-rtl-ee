#!/usr/bin/env python3
"""dub_diff_report.py - compact diagnosis of a failed `.dub` hybrid/RTL run.

Usage::

    python -X utf8 tools/dub_diff_report.py <run-dir-or-result.json>

Reads the `result.json` (and sibling `mixed-output.json`) produced by
`tools/dub_regression.py` and prints the *useful* part of a FAIL/BLOCKED:

* status / retired / cycles / state;
* a memory-diff table with octal address, RTL vs C#, and a class
  (missing-store = RTL 0, value, or fp);
* the first output difference (line, char, RTL vs C#) and extra RTL lines;
* a one-line verdict.

This is read-only. It does not re-run anything.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys


def find_result(path: Path) -> Path | None:
    if path.is_file():
        return path
    hits = list(path.rglob("result.json"))
    return hits[0] if hits else None


def word48(v: int) -> str:
    # print as 16 hex digits and as 6 octal 4-digit groups (BESM-6 style)
    groups = []
    for i in range(5, -1, -1):
        groups.append("%04o" % ((v >> (12 * i)) & 0o7777))
    return "0x%012X  %s" % (v, " ".join(groups))


def classify(rtl: int, csh: int) -> str:
    if rtl == csh:
        return "equal"
    if rtl == 0:
        return "**missing-store** (RTL=0)"
    if csh == 0:
        return "**extra-store** (C#=0)"
    return "value"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    rp = find_result(Path(argv[1]))
    if rp is None:
        print("result.json not found", file=sys.stderr)
        return 2
    r = json.loads(rp.read_text(encoding="utf-8", errors="replace"))
    status = r.get("status") or r.get("reason")
    print("=" * 72)
    print("result: %s" % rp)
    print("status: %s" % status)
    print("retired=%s cycles=%s fpTolerance=%s" %
          (r.get("retired"), r.get("cycles"), r.get("fpTolerance")))
    state = r.get("state")
    if isinstance(state, dict):
        print("state: %s" % json.dumps(state, ensure_ascii=False)[:200])

    mem = r.get("memory") or {}
    if mem:
        n = mem.get("mismatches", 0)
        print("\nMEMORY: %d mismatching word(s) of %s "
              "(tolerated=%d, maxRelErr=%s)" %
              (n, mem.get("comparedWords"), mem.get("toleratedCount", 0),
               mem.get("maxRelativeError")))
        for w in (mem.get("first") or [])[:40]:
            a = int(w.get("address"))
            rtl = int(w.get("rtl") or 0)
            csh = int(w.get("csharp") or 0)
            print("  0o%06o (%6d)  [%s]" % (a, a, classify(rtl, csh)))
            print("      RTL: %s" % word48(rtl))
            print("      C# : %s" % word48(csh))

    out = r.get("output") or {}
    if out:
        print("\nOUTPUT: match=%s  rtlChars=%s csharpChars=%s  kind=%s  reason=%s" %
              (out.get("match"), out.get("rtlChars"),
               out.get("csharpChars"), out.get("differenceKind"),
               out.get("reason")))
        fd = out.get("firstDiff") or {}
        if fd:
            print("  first diff: line=%s char=%s kind=%s" %
                  (fd.get("lineNumber"), fd.get("charIndex"), fd.get("kind")))
            if fd.get("csharp") is not None:
                print("    C# : %r" % str(fd.get("csharp"))[:160])
            if fd.get("rtl") is not None:
                print("    RTL: %r" % str(fd.get("rtl"))[:160])
        mixed = out.get("mixed") or {}
        extra = mixed.get("extraInRtl") or []
        if extra:
            print("  extra lines in RTL (%d):" % len(extra))
            for e in extra[:10]:
                print("    + %r" % str(e.get("line"))[:160])

    print("\nVERDICT: %s" % status)
    print("=" * 72)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
