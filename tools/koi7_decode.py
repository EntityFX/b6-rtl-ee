#!/usr/bin/env python3
"""Decode the KOI-7 (GOST 13052) text stream emitted through E71 unit 54.

Usage::

    python -X utf8 tools/koi7_decode.py --input reports/.../rtl-output.chr
    python -X utf8 tools/koi7_decode.py --input rtl-output.chr --output out.txt

The ``*64`` printer path (``gost_decode.py``) is GOST-like and tags lines with
``0xFE``; the ``*71``/E71 terminal path used by ``write (54, ...)`` is KOI-7 and
ends each line with ``0x0A`` (C# ``HostedTerminalService`` LF suffix).  The
interactive games in ``examples/games`` print through unit 54, so their text
must be rendered with this table, not with the GOST printer table.

Table
-----
``0x20..0x5F`` is ASCII-compatible (digits, Latin capitals, punctuation).
``0x60..0x7E`` is the KOI-7 Cyrillic block (``0x61`` = ``А``, ..., ``0x7A`` =
``Я``).  The bytes are verbatim from
``besm6.net/src/Besm6.Runtime/Encoding/EncodingTables.cs``
(``Koi7ToUnicodeTable``); the table is reused from
``tools/mixed_output_compare.py`` so there is a single copy in the tree.

Stream handling
---------------
* ``0x0A`` -- newline;
* ``0x0D`` -- carriage return, dropped (the E71 stream is CR/LF terminated);
* ``0x09`` -- tab, kept for the renderer to expand;
* ``0x00`` -- NUL padding, dropped;
* ``0xFE`` -- ``*64`` line marker, treated as a newline so a mixed stream is
  still readable;
* ``0xFD`` -- form feed;
* ``0x20..0x7E`` -- printable KOI-7 (see above);
* other bytes become U+FFFD so they are visible.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

try:  # imported as ``tools.koi7_decode``/from the repository root
    from mixed_output_compare import KOI7_BYTE_TO_CHAR
except ImportError:  # run as ``python tools/koi7_decode.py``
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from mixed_output_compare import KOI7_BYTE_TO_CHAR

LINE_FEED = 0x0A
CARRIAGE_RETURN = 0x0D
TAB = 0x09
NUL = 0x00
GOST_LINE_MARKER = 0xFE
GOST_FORM_FEED = 0xFD
REPLACEMENT = "\ufffd"


def decode_bytes(data: bytes) -> str:
    """Map a KOI-7/E71 byte stream to readable text."""
    out: list[str] = []
    for byte in data:
        if byte == LINE_FEED or byte == GOST_LINE_MARKER:
            out.append("\n")
        elif byte == CARRIAGE_RETURN or byte == NUL:
            continue
        elif byte == TAB:
            out.append("\t")
        elif byte == GOST_FORM_FEED:
            out.append("\f")
        elif 0x20 <= byte <= 0x7E:
            out.append(KOI7_BYTE_TO_CHAR[byte])
        else:
            # 0x01..0x08, 0x0B/0x0C, 0x0E..0x1F, 0x7F and 0x80..0xFC/0xFF
            # are outside the printable KOI-7 range of a terminal stream.
            out.append(REPLACEMENT)
    return "".join(out)


def detect_encoding(data: bytes) -> str:
    """Guess ``"gost"`` or ``"koi7"`` for an untagged ``char_o`` stream.

    The ``*64`` printer stream contains ``0xFE`` line markers (and may contain
    ``0xFD`` form feeds); the E71/KOI-7 stream uses CR/LF and ASCII spaces.
    This is a stream-level heuristic, not a per-byte tag -- the RTL output port
    carries both sources without attribution.
    """
    if GOST_LINE_MARKER in data or GOST_FORM_FEED in data:
        return "gost"
    if CARRIAGE_RETURN in data or LINE_FEED in data:
        return "koi7"
    if 0x20 in data and 0x0F not in data:
        return "koi7"
    return "gost"


def decode_file(input_path: str | Path,
                output_path: str | Path | None = None) -> str:
    """Decode *input_path*; optionally write the text to *output_path*."""
    text = decode_bytes(Path(input_path).read_bytes())
    if output_path is not None:
        Path(output_path).write_text(text, encoding="utf-8", newline="")
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Decode the BESM-6 KOI-7 (E71/unit 54) text stream.",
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
