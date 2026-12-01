#!/usr/bin/env python3
"""Decode the 8-bit GOST-like character stream emitted by the RTL ``*64`` print service.

Usage::

    python -X utf8 tools/gost_decode.py --input reports/.../full.chr
    python -X utf8 tools/gost_decode.py --input reports/.../full.chr --output out.txt

The RTL stream is *not* the same encoding as ``tools/besm6tape._GOST`` (which
indexes its table with decimal keys that actually denote octal GOST positions)
and it is not UTF-8/ASCII.  The table below was derived from lines whose text is
known independently (the C# reference output in
``reports/csharp-dhrystone-num1-full-20261130/reference.json`` plus the symbol
table and the final pass line in the RTL stream itself).

Observed encoding
-----------------
* ``0x00..0x09``  digits ``0..9``
* ``0x0a``        ``+`` (always preceded by ``0x0d`` in this stream)
* ``0x0b``        ``-``
* ``0x0c``        ``/``
* ``0x0d``        ``,`` (but the two-byte sequence ``0x0d 0x0a`` is ``+``)
* ``0x0e``        ``.``
* ``0x0f``        space
* ``0x12 0x13``   ``( )``
* ``0x15``        ``=``
* ``0x16``        ``;``
* ``0x17 0x18``   ``[ ]``
* ``0x19``        ``*``
* ``0x1b``        ``’`` (U+2019, FORTRAN closing quote in the BEMSH listing)
* ``0x1c``        ``≠``
* ``0x1d 0x1e``   ``< >``
* ``0x1f``        ``:``
* ``0x20..0x3f``  BESM-6/GOST mixed uppercase alphabet: Latin homoglyphs
  replace their Cyrillic counterparts (A, B, C, E, K, M, H, O, P, T, X, Y)
  and the remaining Cyrillic letters that occur in the stream are kept.
* ``0x40..0x4c``  the Latin letters absent from the mixed alphabet, in
  alphabetical order: ``F G I J L N Q R S U V W Z``.
* ``0x57``        ``◇`` (U+25C7, BEMSH listing marker)
* ``0x5b``        ``!``
* ``0x5c``        ``"``
* ``0x5f``        ``′`` (U+2032, used as the FORTRAN quote character)
* ``0xfd``        form feed (control, 5 occurrences)
* ``0xfe``        end-of-record / line marker (one newline in the text)

The codes for ``Й``, ``Э`` and ``Ш`` are taken from the C# reference's
``EncodingTables.BuildGostToUnicodeLatTable`` and occur in the MONSYS header.

Known RTL-vs-C# rendering defects in the older captured Dhrystone run (not fixed by this decoder): the RTL stream
overlays two pairs of lines in the print buffer, producing
``RUNNINGNE BEN1HPASSES...(FORTRAN-GDR FOR BESM-6)`` instead of the two lines
``DHRYSTONE BENCHMARK ...`` and ``RUNNING      1 PASSES...``, and
``I1LOC:INT: ... 18)`` instead of the separate ``NEXTP.INT`` and ``I1LOC``
lines.  The header/date block is also overprinted (the stream starts with eight
empty records and replaces the 7-line ``Ж`` logo with one repeated
``ЖЖЖЖЖ`` line), so the header does not match C# character-for-character.  The
final pass line and the other 14 control-value lines are intact.
"""
from __future__ import annotations

import argparse
from pathlib import Path

# byte -> character, derived as described in the module docstring
BYTE_TO_CHAR = {
    0x00: "0", 0x01: "1", 0x02: "2", 0x03: "3", 0x04: "4",
    0x05: "5", 0x06: "6", 0x07: "7", 0x08: "8", 0x09: "9",
    0x0A: "+",
    0x0B: "-",
    0x0C: "/",
    0x0D: ",",
    0x0E: ".",
    0x0F: " ",
    0x12: "(", 0x13: ")",
    0x15: "=",
    0x16: ";",
    0x17: "[", 0x18: "]",
    0x19: "*",
    0x1B: "\u2019",  # ’
    0x1C: "\u2260",  # ≠
    0x1D: "<", 0x1E: ">",
    0x1F: ":",
    # mixed BESM-6/GOST uppercase alphabet
    0x20: "A", 0x21: "\u0411", 0x22: "B", 0x23: "\u0413",
    0x24: "\u0414", 0x25: "E", 0x26: "\u0416", 0x27: "\u0417",
    0x28: "\u0418", 0x29: "\u0419",  # З, И, Й
    0x2A: "K", 0x2B: "\u041B", 0x2C: "M", 0x2D: "H",
    0x2E: "O", 0x2F: "\u041F", 0x30: "P", 0x31: "C",
    0x32: "T", 0x33: "Y", 0x34: "\u0424", 0x35: "X",
    0x36: "\u0426", 0x37: "\u0427",  # Ц, Ч
    0x38: "\u0428", 0x3A: "\u042B", 0x3B: "\u042C",  # Ш, Ы, Ь
    0x3C: "\u042D", 0x3D: "\u042E", 0x3E: "\u042F", 0x3F: "D",
    # remaining Latin letters, alphabetical
    0x40: "F", 0x41: "G", 0x42: "I", 0x43: "J", 0x44: "L",
    0x45: "N", 0x46: "Q", 0x47: "R", 0x48: "S", 0x49: "U",
    0x4A: "V", 0x4B: "W", 0x4C: "Z",
    0x57: "\u25C7",  # ◇ (BEMSH listing marker)
    0x5B: "!", 0x5C: '"',
    0x5E: "\u00B0",  # ° (C# EncodingTables GOST table)
    0x5F: "\u2032",  # ′
    0xC8: " ",       # print-buffer pad byte; C# reference renders it as space
    0xFD: "\f",
}

LINE_MARKER = 0xFE
SPACE = 0x0F
# In this stream every '+' is encoded as the two-byte sequence 0x0d 0x0a.
# A lone 0x0d is an ordinary comma.
PLUS_PREFIX = 0x0D
PLUS_SUFFIX = 0x0A
REPLACEMENT = "\ufffd"


def decode_bytes(data: bytes) -> str:
    """Map an RTL GOST byte stream to readable text.

    ``0xfe`` becomes a newline, ``0x0f`` becomes a space, ``0xfd`` becomes a
    form feed, and the pair ``0x0d 0x0a`` becomes ``+``.  Bytes outside
    :data:`BYTE_TO_CHAR` are rendered as U+FFFD so that missing table entries
    are visible instead of silently dropped.
    """
    out: list[str] = []
    i = 0
    size = len(data)
    while i < size:
        byte = data[i]
        if byte == LINE_MARKER:
            out.append("\n")
            i += 1
            continue
        if (byte == PLUS_PREFIX and i + 1 < size
                and data[i + 1] == PLUS_SUFFIX):
            out.append("+")
            i += 2
            continue
        out.append(BYTE_TO_CHAR.get(byte, REPLACEMENT))
        i += 1
    return "".join(out)


def decode_file(input_path: str | Path, output_path: str | Path | None = None) -> str:
    """Decode *input_path*; optionally write the text to *output_path*."""
    text = decode_bytes(Path(input_path).read_bytes())
    if output_path is not None:
        Path(output_path).write_text(text, encoding="utf-8", newline="")
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Decode the RTL BESM-6 GOST-like *64 character stream.",
    )
    parser.add_argument("--input", required=True, help="raw .chr stream")
    parser.add_argument("--output", help="write decoded UTF-8 text here")
    args = parser.parse_args(argv)
    text = decode_file(args.input, args.output)
    if args.output is None:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
