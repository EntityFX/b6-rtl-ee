#!/usr/bin/env python3
"""Post-process sv2v output so Yosys 0.71 can synthesise it.

Two normalisations, both semantics-preserving:

* ``input reg`` -> ``input``.  sv2v marks many ANSI input ``logic`` ports as
  ``reg`` when they have a default or are read in an ``always`` block; Yosys
  rejects a register-typed input port (an input is a net for synthesis).

* explicit level-sensitivity lists -> ``always @(*)``.  sv2v writes event lists
  such as ``always @($signed(x[...]) or m_arch or ...)``; Yosys cannot take a
  whole memory (``m_arch``) or a ``$signed(...)`` call in an event expression.
  Any list without ``posedge``/``negedge`` is combinational, so ``@(*)`` is
  equivalent.  A balanced-paren scan is used because the list can contain
  ``$signed(...)`` with nested parentheses.

Usage::

    python -X utf8 tools/sv2v_postprocess.py in.v out.v
"""
from __future__ import annotations

import sys
from pathlib import Path

KEY = "always @("


def postprocess(text: str) -> str:
    text = text.replace("input reg", "input")
    out: list[str] = []
    i = 0
    while True:
        j = text.find(KEY, i)
        if j < 0:
            out.append(text[i:])
            break
        out.append(text[i:j])
        k = j + len(KEY)
        depth = 1
        while k < len(text) and depth > 0:
            ch = text[k]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            k += 1
        body = text[j + len(KEY):k - 1]
        if "posedge" in body or "negedge" in body:
            out.append(text[j:k])
        else:
            out.append("always @(*)")
        i = k
    return "".join(out)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    src, dst = Path(argv[0]), Path(argv[1])
    text = src.read_text(encoding="utf-8", errors="replace")
    dst.write_text(postprocess(text), encoding="ascii", errors="replace")
    print(f"wrote {dst} ({dst.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
