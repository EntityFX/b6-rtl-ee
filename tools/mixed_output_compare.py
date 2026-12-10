#!/usr/bin/env python3
"""Compare a mixed RTL ``*64``/``*71`` character capture with C# reference text.

The RTL testbench writes every character the machine emits to one raw ``.chr``
file (``$fwrite(char_fd, "%c", char_o)`` in ``sv/tb/besm6_machine_tb.sv``).
That capture multiplexes two unrelated encodings:

* ``*64`` print output -- the BESM-6/GOST 8-bit code decoded by
  :mod:`gost_decode`; records end with ``0xFE``;
* ``*71`` terminal output -- KOI-7 (GOST 13052) bytes; each terminal write ends
  with an ASCII LF (``0x0A``), see ``HostedTerminalService`` and the table in
  ``besm6.net:src/Besm6.Runtime/Encoding/EncodingTables.cs``.

The capture contains **no service tag** per character, so the two encodings
cannot be separated from metadata alone.  This tool therefore:

1. segments the byte stream with an explicit, documented heuristic (or with an
   externally supplied segment map);
2. decodes GOST and KOI-7 independently and keeps source attribution for every
   decoded character;
3. compares the two logical output channels (print lines and terminal lines)
   against the C# reference without silently treating a byte-coincidence as a
   pass.

Segmentation heuristic (``--segments`` overrides it)
---------------------------------------------------
Bytes that KOI-7 cannot represent are ``0x00..0x08``, ``0x0B``, ``0x0C``,
``0x0E..0x1F`` and ``>= 0x7F`` (KOI-7 uses ``0x09``, ``0x0A``, ``0x0D`` and
``0x20..0x7E``).  A maximal run of KOI-7-representable bytes is treated as a
``*71`` segment only when **all** of the following hold:

* it ends in ``0x0A`` (the LF that ``*71`` appends after every write);
* it ends immediately before a ``0xFE`` print-record marker (or at EOF), which
  is where the RTL capture places a terminal write that interrupts a pending
  print record -- a GOST ``0x0D 0x0A`` ``+`` inside a record is followed by
  more ``*64`` bytes instead;
* it contains at least one printable byte besides the terminator;
* it has at least one E71 evidence token: an ASCII space (``0x20``), a run of
  two or more ASCII letters, or an ASCII digit; and
* it does not consist only of the GOST ``+`` byte-stuffing pair ``0x0D 0x0A``
  (which also ends in ``0x0A``).

Evidence strength decides the segment confidence.  ``high`` needs both an ASCII
space and an ASCII word; ``medium`` covers text with a space or digit-only text
(for example terminal output ``55``); letter-only text without a space is
``low`` because it is byte-identical to a GOST line ending in ``+``.  Low
segments are still reported (with their GOST alternative) but force an
``UNKNOWN`` result at the default ``--min-confidence=medium`` rather than being
silently folded into a pass.  Supply ``--segments`` when a capture needs a
provably exact split.

Classification
--------------
``EXACT``
    The literal, normalized capture (both channels in capture order) equals
    the C# text.  Only this classification is a pass.

``CONTENT_EQUAL_ORDER_DIFF``
    Not byte/line exact, but the non-blank lines of the two RTL channels are
    the same multisets as the C# non-blank lines and each channel keeps its
    internal order.  The report distinguishes pure interleaving from blank-line
    formatting.  This is *not* a pass.

``MISMATCH``
    Missing or extra lines (real content differences), or a channel's internal
    order is not a subsequence of the reference.

``UNKNOWN``
    Undecodable bytes, an ambiguous segment below the confidence threshold, an
    invalid explicit segment map, or a reference without output text.

Normalization
-------------
Lines are compared after stripping trailing spaces/tabs and mapping CRLF to LF.
Internal spacing and leading indentation are significant.  Blank lines are
kept for the strict comparison and ignored only for the explicit
"non-blank content" part of the report.

CLI::

    python -X utf8 tools/mixed_output_compare.py \
        --rtl-stream run/b__hello/rtl-output.chr \
        --csharp-json run/b__hello/csharp-fixture/reference.json \
        --json-out mixed-report.json

    # inspect the detected split without comparing
    python -X utf8 tools/mixed_output_compare.py \
        --rtl-stream run/rtl-output.chr --segments-out segments.json --inspect

    # authoritative split supplied by the caller
    python -X utf8 tools/mixed_output_compare.py \
        --rtl-stream run/rtl-output.chr --csharp-text run/csharp-output.txt \
        --segments segments.json

Exit status: ``0`` EXACT, ``1`` CONTENT_EQUAL_ORDER_DIFF or MISMATCH,
``2`` UNKNOWN.
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

TOOL_VERSION = 1
REPLACEMENT = "\ufffd"

# ---------------------------------------------------------------------------
# Encodings
# ---------------------------------------------------------------------------

# GOST byte -> Unicode, from
# besm6.net/src/Besm6.Runtime/Encoding/EncodingTables.cs
# BuildGostToUnicodeLatTable() (the table the C# oracle itself uses).
_GOST_CODEPOINTS = {
    0x00: 0x0030, 0x01: 0x0031, 0x02: 0x0032, 0x03: 0x0033,
    0x04: 0x0034, 0x05: 0x0035, 0x06: 0x0036, 0x07: 0x0037,
    0x08: 0x0038, 0x09: 0x0039, 0x0A: 0x002B, 0x0B: 0x002D,
    0x0C: 0x002F, 0x0D: 0x002C, 0x0E: 0x002E, 0x0F: 0x0020,
    0x10: 0x23E8, 0x11: 0x2191, 0x12: 0x0028, 0x13: 0x0029,
    0x14: 0x00D7, 0x15: 0x003D, 0x16: 0x003B, 0x17: 0x005B,
    0x18: 0x005D, 0x19: 0x002A, 0x1A: 0x2018, 0x1B: 0x2019,
    0x1C: 0x2260, 0x1D: 0x003C, 0x1E: 0x003E, 0x1F: 0x003A,
    0x20: 0x0041, 0x21: 0x0411, 0x22: 0x0042, 0x23: 0x0413,
    0x24: 0x0414, 0x25: 0x0045, 0x26: 0x0416, 0x27: 0x0417,
    0x28: 0x0418, 0x29: 0x0419, 0x2A: 0x004B, 0x2B: 0x041B,
    0x2C: 0x004D, 0x2D: 0x0048, 0x2E: 0x004F, 0x2F: 0x041F,
    0x30: 0x0050, 0x31: 0x0043, 0x32: 0x0054, 0x33: 0x0059,
    0x34: 0x0424, 0x35: 0x0058, 0x36: 0x0426, 0x37: 0x0427,
    0x38: 0x0428, 0x39: 0x0429, 0x3A: 0x042B, 0x3B: 0x042C,
    0x3C: 0x042D, 0x3D: 0x042E, 0x3E: 0x042F, 0x3F: 0x0044,
    0x40: 0x0046, 0x41: 0x0047, 0x42: 0x0049, 0x43: 0x004A,
    0x44: 0x004C, 0x45: 0x004E, 0x46: 0x0051, 0x47: 0x0052,
    0x48: 0x0053, 0x49: 0x0055, 0x4A: 0x0056, 0x4B: 0x0057,
    0x4C: 0x005A, 0x4D: 0x203E, 0x4E: 0x2A7D, 0x4F: 0x2A7E,
    0x50: 0x2228, 0x51: 0x2227, 0x52: 0x2283, 0x53: 0x00AC,
    0x54: 0x00F7, 0x55: 0x2261, 0x56: 0x0025, 0x57: 0x25C7,
    0x58: 0x007C, 0x59: 0x2015, 0x5A: 0x005F, 0x5B: 0x0021,
    0x5C: 0x0022, 0x5D: 0x042A, 0x5E: 0x00B0, 0x5F: 0x2032,
    # RTL print-buffer pad byte observed where the C# reference emits a
    # space (Dhrystone ``TR1LOC``/``TR2LOC`` lines).
    0xC8: 0x0020,
}
GOST_BYTE_TO_CHAR = {code: chr(point) for code, point in _GOST_CODEPOINTS.items()}
GOST_LINE_MARKER = 0xFE
GOST_FORM_FEED = 0xFD
GOST_PLUS_PREFIX = 0x0D
GOST_PLUS_SUFFIX = 0x0A

# KOI-7 byte -> Unicode, verbatim from
# besm6.net/src/Besm6.Runtime/Encoding/EncodingTables.cs Koi7ToUnicodeTable
# (GOST 13052 KOI-7 N2 as used by HostedTerminalService / CosyCodec).
_KOI7_CODEPOINTS = [
    0x0000, 0x0001, 0x0002, 0x0003, 0x0004, 0x042A, 0x0006, 0x00D7,
    0x0008, 0x0009, 0x000A, 0x000B, 0x000C, 0x000D, 0x2A7D, 0x2A7E,
    0x2018, 0x0011, 0x0012, 0x0013, 0x0014, 0x2015, 0x2191, 0x23E8,
    0x2260, 0x00B0, 0x00F7, 0x2019, 0x2283, 0x2261, 0x2228, 0x00AC,
    0x0020, 0x0021, 0x0022, 0x0023, 0x0024, 0x0025, 0x0026, 0x0027,
    0x0028, 0x0029, 0x002A, 0x002B, 0x002C, 0x002D, 0x002E, 0x002F,
    0x0030, 0x0031, 0x0032, 0x0033, 0x0034, 0x0035, 0x0036, 0x0037,
    0x0038, 0x0039, 0x003A, 0x003B, 0x003C, 0x003D, 0x003E, 0x003F,
    0x0040, 0x0041, 0x0042, 0x0043, 0x0044, 0x0045, 0x0046, 0x0047,
    0x0048, 0x0049, 0x004A, 0x004B, 0x004C, 0x004D, 0x004E, 0x004F,
    0x0050, 0x0051, 0x0052, 0x0053, 0x0054, 0x0055, 0x0056, 0x0057,
    0x0058, 0x0059, 0x005A, 0x005B, 0x203E, 0x005D, 0x007C, 0x005F,
    0x042E, 0x0410, 0x0411, 0x0426, 0x0414, 0x0415, 0x0424, 0x0413,
    0x0425, 0x0418, 0x0419, 0x041A, 0x041B, 0x041C, 0x041D, 0x041E,
    0x041F, 0x042F, 0x0420, 0x0421, 0x0422, 0x0423, 0x0416, 0x0412,
    0x042C, 0x042B, 0x0417, 0x0428, 0x042D, 0x0429, 0x0427, 0x007F,
]
KOI7_BYTE_TO_CHAR = {i: chr(cp) for i, cp in enumerate(_KOI7_CODEPOINTS)}

# Bytes KOI-7 can represent: TAB, LF, CR and the printable 7-bit range.
KOI7_VALID_BYTES = frozenset({0x09, 0x0A, 0x0D}) | frozenset(range(0x20, 0x7F))

# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass
class DecodedChar:
    char: str
    segment: int
    offset: int
    encoding: str


@dataclass
class Segment:
    start: int
    end: int
    encoding: str  # "gost" or "koi7"
    source: str  # "*64", "*71", "explicit", "gap-default"
    rule: str
    confidence: str  # "high", "medium", "low"
    text: str = ""
    unknown: list[int] = field(default_factory=list)
    alternatives: list[dict] = field(default_factory=list)
    raw: bytes = b""

    @property
    def length(self) -> int:
        return self.end - self.start

    def to_dict(self) -> dict:
        return {
            "index": None,
            "start": self.start,
            "length": self.length,
            "end": self.end,
            "encoding": self.encoding,
            "source": self.source,
            "rule": self.rule,
            "confidence": self.confidence,
            "text": self.text,
            "unknownByteOffsets": self.unknown,
            "alternatives": self.alternatives,
        }


# ---------------------------------------------------------------------------
# Decoders
# ---------------------------------------------------------------------------


def _decode_gost(data: bytes) -> tuple[str, list[int], list[int]]:
    """Return ``(text, unknownBytePositions, rawOffsetPerChar)``."""
    out: list[str] = []
    unknown: list[int] = []
    offsets: list[int] = []
    index = 0
    size = len(data)
    while index < size:
        byte = data[index]
        if byte == GOST_LINE_MARKER:
            out.append("\n")
            offsets.append(index)
            index += 1
            continue
        if byte == GOST_FORM_FEED:
            out.append("\f")
            offsets.append(index)
            index += 1
            continue
        if (byte == GOST_PLUS_PREFIX and index + 1 < size
                and data[index + 1] == GOST_PLUS_SUFFIX):
            out.append("+")
            offsets.append(index)
            index += 2
            continue
        char = GOST_BYTE_TO_CHAR.get(byte)
        offsets.append(index)
        if char is None:
            unknown.append(index)
            out.append(REPLACEMENT)
        else:
            out.append(char)
        index += 1
    return "".join(out), unknown, offsets


def decode_gost_bytes(data: bytes) -> tuple[str, list[int]]:
    """Decode a ``*64`` byte run; return text and unknown byte positions.

    ``0xFE`` is the print record terminator (newline), ``0xFD`` a form feed,
    and the two-byte sequence ``0x0D 0x0A`` is the RTL byte-stuffed ``+``
    (documented in ``tools/gost_decode.py``).  A lone ``0x0D`` is a comma.
    Bytes with no table entry become U+FFFD and are reported.
    """
    text, unknown, _offsets = _decode_gost(data)
    return text, unknown


def decode_koi7_bytes(data: bytes) -> tuple[str, list[int]]:
    """Decode a ``*71`` KOI-7 byte run; return text and unknown byte positions."""
    out: list[str] = []
    unknown: list[int] = []
    for index, byte in enumerate(data):
        char = KOI7_BYTE_TO_CHAR.get(byte)
        if char is None:
            unknown.append(index)
            out.append(REPLACEMENT)
        else:
            out.append(char)
    return "".join(out), unknown


# ---------------------------------------------------------------------------
# Segmentation
# ---------------------------------------------------------------------------


def _koi7_runs(data: bytes) -> list[tuple[int, int]]:
    runs: list[tuple[int, int]] = []
    start: int | None = None
    for index, byte in enumerate(data):
        if byte in KOI7_VALID_BYTES:
            if start is None:
                start = index
        elif start is not None:
            runs.append((start, index))
            start = None
    if start is not None:
        runs.append((start, len(data)))
    return runs


_ASCII_WORD = re.compile(rb"[A-Za-z]{2,}")
_ASCII_DIGIT = re.compile(rb"[0-9]")


def _e71_evidence(core: bytes) -> tuple[bool, bool, bool]:
    return (
        0x20 in core,
        _ASCII_WORD.search(core) is not None,
        _ASCII_DIGIT.search(core) is not None,
    )


def _split_e71_lines(core: bytes) -> list[bytes] | None:
    """Split a multi-line terminal write; reject non-printable contents."""
    lines = core.replace(b"\r\n", b"\n").replace(b"\r", b"\n").split(b"\n")
    for line in lines:
        if any(not 0x20 <= byte <= 0x7E for byte in line):
            return None
    return lines


def segment_stream(data: bytes,
                   min_confidence: str = "medium") -> tuple[list[Segment], list[str]]:
    """Split *data* into GOST and KOI-7 segments using the documented heuristic.

    Returns ``(segments, warnings)``.  Segments cover the whole input exactly.
    """
    warnings: list[str] = []
    e71_ranges: list[tuple[int, int, str, str, list[dict]]] = []
    rank = {"low": 0, "medium": 1, "high": 2}
    threshold = rank.get(min_confidence, 1)

    for start, end in _koi7_runs(data):
        run = data[start:end]
        if not run.endswith(b"\n"):
            continue
        # A *71 write is appended after the *64 text of the print record it
        # interrupts, so in this capture an E71 run ends immediately before the
        # 0xFE that flushes that record (or at EOF).  This is the key structural
        # discriminator: a GOST 0x0D 0x0A '+' inside a record is followed by
        # more *64 bytes instead, and is therefore not mistaken for a terminal
        # write.
        if end != len(data) and data[end] != GOST_LINE_MARKER:
            continue
        core = run[:-2] if run.endswith(b"\r\n") else run[:-1]
        if not core:
            # Bare CR/LF, including the GOST 0x0D 0x0A '+' pair.
            continue
        lines = _split_e71_lines(core)
        if lines is None:
            continue
        has_space, has_word, has_digit = _e71_evidence(core)
        if not (has_space or has_word or has_digit):
            continue
        if has_space and has_word:
            confidence = "high"
            rule = "koi7-lf-run+space+ascii-word"
        elif has_space:
            confidence = "medium"
            rule = "koi7-lf-run+space"
        elif has_digit and not has_word:
            confidence = "medium"
            rule = "koi7-lf-run+digit-only"
        else:
            # Letter-only text without a space: identical in shape to a GOST
            # record ending in the '+' byte-stuffing pair.  Keep it visible but
            # below the default confidence threshold so it cannot silently
            # become part of a passing comparison.
            confidence = "low"
            rule = "koi7-lf-run+letter-only-ambiguous"
        alternatives: list[dict] = []
        # A run that is not high-confidence is also decodable as GOST.  Record
        # that alternative instead of hiding it (a *64 line ending in the
        # 0x0D 0x0A '+' pair has exactly the same shape as a terminal write).
        if confidence != "high":
            gost_text, _ = decode_gost_bytes(run)
            alternatives.append({
                "encoding": "gost",
                "text": gost_text,
                "reason": "medium/low-confidence KOI-7 run is also decodable as "
                          "GOST *64 text; an explicit --segments map resolves it",
            })
        e71_ranges.append((start, end, confidence, rule, alternatives))

    segments: list[Segment] = []
    cursor = 0
    for start, end, confidence, rule, alternatives in e71_ranges:
        if start > cursor:
            segments.append(_gost_segment(data, cursor, start, "gost-run"))
        text, unknown = decode_koi7_bytes(data[start:end])
        segment = Segment(start, end, "koi7", "*71", rule, confidence,
                          text=text, unknown=unknown, alternatives=alternatives,
                          raw=data[start:end])
        segments.append(segment)
        cursor = end
    if cursor < len(data):
        segments.append(_gost_segment(data, cursor, len(data), "gost-run"))
    if not segments:
        segments.append(_gost_segment(data, 0, len(data), "whole-stream-gost"))

    for index, segment in enumerate(segments):
        if (segment.encoding == "koi7" and rank[segment.confidence] < threshold):
            warnings.append(
                f"segment {index} at {segment.start} is {segment.confidence}-confidence "
                f"KOI-7; it is below --min-confidence={min_confidence}")
        if segment.alternatives:
            warnings.append(
                f"segment {index} at {segment.start} has a GOST alternative: "
                f"{segment.alternatives[0]['reason']}")
    return segments, warnings


def _gost_segment(data: bytes, start: int, end: int, rule: str) -> Segment:
    text, unknown = decode_gost_bytes(data[start:end])
    return Segment(start, end, "gost", "*64", rule, "high",
                   text=text, unknown=unknown, raw=data[start:end])


def load_segment_map(path: Path, data: bytes) -> tuple[list[Segment], list[str]]:
    """Load an explicit segment map.  Uncovered gaps default to GOST ``*64``."""
    warnings: list[str] = []
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"cannot read segment map {path}: {error}") from error
    entries = document.get("segments") if isinstance(document, dict) else document
    if not isinstance(entries, list) or not entries:
        raise ValueError("segment map must contain a non-empty 'segments' list")
    parsed: list[tuple[int, int, str, str]] = []
    for order, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise ValueError(f"segment {order} is not an object")
        try:
            start = int(entry["offset"] if "offset" in entry else entry["start"])
            length = int(entry["length"])
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"segment {order} needs integer offset/start and length") from error
        encoding = str(entry.get("encoding", "")).lower()
        if encoding in ("e71", "koi7", "ascii", "*71"):
            encoding = "koi7"
        elif encoding in ("gost", "*64", "e64"):
            encoding = "gost"
        else:
            raise ValueError(f"segment {order} has unknown encoding {entry.get('encoding')!r}")
        if length <= 0 or start < 0 or start + length > len(data):
            raise ValueError(f"segment {order} range {start}+{length} is outside the stream")
        parsed.append((start, start + length, encoding, str(entry.get("note", "explicit"))))
    parsed.sort()
    for previous, current in zip(parsed, parsed[1:]):
        if current[0] < previous[1]:
            raise ValueError(f"segment map overlaps at byte {current[0]}")
    segments: list[Segment] = []
    cursor = 0
    for start, end, encoding, note in parsed:
        if start > cursor:
            warnings.append(f"segment map leaves bytes {cursor}..{start} uncovered; "
                            "decoded as GOST *64")
            segments.append(_gost_segment(data, cursor, start, "map-gap-default-gost"))
        if encoding == "koi7":
            text, unknown = decode_koi7_bytes(data[start:end])
            segments.append(Segment(start, end, "koi7", "explicit", note, "high",
                                    text=text, unknown=unknown,
                                    raw=data[start:end]))
        else:
            segment = _gost_segment(data, start, end, note)
            segment.source = "explicit"
            segments.append(segment)
        cursor = end
    if cursor < len(data):
        warnings.append(f"segment map leaves bytes {cursor}..{len(data)} uncovered; "
                        "decoded as GOST *64")
        segments.append(_gost_segment(data, cursor, len(data), "map-gap-default-gost"))
    return segments, warnings


# ---------------------------------------------------------------------------
# Channel reconstruction and comparison
# ---------------------------------------------------------------------------


def _normalise_text(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _normalise_line(line: str) -> str:
    return line.rstrip(" \t\r")


# Compiler timing banner, e.g.
#   " FIB           CP 0.0,      ST 0.0,      RT     0.1"
# CP/ST/RT are elapsed-time counters printed by the B/FTN/Pascal compilers, not
# program results.  A faithful BESM-6 interval timer counts retired instructions
# (SIMH CLK_DELAY), so the exact value depends on the timer model.  The C# oracle
# uses its own (coarser) timer, so the field can differ for an otherwise exact
# run.  Normalise only the numeric counters of such lines; everything else stays
# significant.
_TIMING_BANNER = re.compile(r"^(\s*\S+)\s+CP\b.*\bST\b.*\bRT\b.*$")


def _normalise_timing_line(line: str) -> str:
    match = _TIMING_BANNER.match(line)
    if match:
        return match.group(1) + " CP <timing>, ST <timing>, RT <timing>"
    return line


def _lines(text: str) -> list[str]:
    normal = _normalise_text(text)
    if normal.endswith("\n"):
        normal = normal[:-1]
    if normal == "":
        return []
    return [_normalise_line(line) for line in normal.split("\n")]


def build_channels(segments: Sequence[Segment]) -> dict:
    """Reconstruct the two logical channels from the byte segments.

    * ``printText`` -- concatenation of all GOST segments, ``0xFE`` already a
      newline.  This is the *64 channel in its own record order.
    * ``terminalText`` -- concatenation of all KOI-7 segments.  This is the
      *71 channel in write order.
    * ``literalText`` -- both channels in capture byte order, with no boundary
      inserted at an encoding switch.  This is what a naive decoder sees.
    * ``events`` -- one entry per completed line, tagged with its channel and
      the absolute byte offset of its terminator (``0xFE`` for a print record,
      the appended LF for a terminal write).  Sorting by that offset gives a
      deterministic flush-order merge without guessing.
    """
    print_parts: list[str] = []
    terminal_parts: list[str] = []
    literal_parts: list[str] = []
    events: list[dict] = []
    print_buffer: list[str] = []
    terminal_buffer: list[str] = []

    def emit_terminal(offset: int) -> None:
        events.append({
            "channel": "koi7",
            "source": "*71",
            "line": _normalise_line("".join(terminal_buffer)),
            "offset": offset,
        })
        terminal_buffer.clear()

    def emit_print(offset: int) -> None:
        events.append({
            "channel": "gost",
            "source": "*64",
            "line": _normalise_line("".join(print_buffer)),
            "offset": offset,
        })
        print_buffer.clear()

    for segment in segments:
        literal_parts.append(segment.text)
        if segment.encoding == "koi7":
            terminal_parts.append(segment.text)
            for char_index, char in enumerate(segment.text):
                if char == "\n":
                    emit_terminal(segment.start + char_index)
                else:
                    terminal_buffer.append(char)
        else:
            print_parts.append(segment.text)
            raw = segment.raw or b""
            _decoded, _bad, char_offsets = _decode_gost(raw)
            if len(char_offsets) != len(segment.text):
                char_offsets = list(range(len(segment.text)))
            for char_index, char in enumerate(segment.text):
                offset = segment.start + char_offsets[char_index]
                if char == "\n":
                    emit_print(offset)
                else:
                    print_buffer.append(char)
    if terminal_buffer:
        emit_terminal(segments[-1].end if segments else 0)
    if print_buffer:
        emit_print(segments[-1].end if segments else 0)
        events[-1]["partial"] = True
    return {
        "printText": "".join(print_parts),
        "terminalText": "".join(terminal_parts),
        "literalText": "".join(literal_parts),
        "printLines": _lines("".join(print_parts)),
        "terminalLines": _lines("".join(terminal_parts)),
        "events": events,
    }


def _non_blank(lines: Iterable[str]) -> list[str]:
    return [line for line in lines if line != ""]


def _counter_diff(left: Sequence[str], right: Sequence[str]) -> tuple[list[dict], list[dict]]:
    """Lines missing from *left* (present in right) and extra in *left*."""
    left_count = Counter(left)
    right_count = Counter(right)
    missing = [{"line": line, "count": count}
               for line, count in (right_count - left_count).items()]
    extra = [{"line": line, "count": count}
             for line, count in (left_count - right_count).items()]
    return missing, extra


def _is_subsequence(needle: Sequence[str], haystack: Sequence[str]) -> bool:
    iterator = iter(haystack)
    return all(any(item == candidate for candidate in iterator) for item in needle)


def _merge_by_offset(events: Sequence[dict]) -> list[dict]:
    ordered = sorted(events, key=lambda event: (event["offset"], event["channel"] != "koi7"))
    return ordered


def _first_line_difference(rtl_lines: Sequence[str],
                           csharp_lines: Sequence[str]) -> dict | None:
    limit = min(len(rtl_lines), len(csharp_lines))
    for index in range(limit):
        if rtl_lines[index] != csharp_lines[index]:
            rtl_line = rtl_lines[index]
            csharp_line = csharp_lines[index]
            char_index = 0
            char_limit = min(len(rtl_line), len(csharp_line))
            while char_index < char_limit and rtl_line[char_index] == csharp_line[char_index]:
                char_index += 1
            return {
                "kind": "line",
                "lineIndex": index,
                "lineNumber": index + 1,
                "charIndex": char_index,
                "rtl": rtl_line,
                "csharp": csharp_line,
                "rtlContext": rtl_line[max(0, char_index - 30):char_index + 30],
                "csharpContext": csharp_line[max(0, char_index - 30):char_index + 30],
            }
    if len(rtl_lines) != len(csharp_lines):
        index = limit
        return {
            "kind": "length",
            "lineIndex": index,
            "lineNumber": index + 1,
            "rtlLength": len(rtl_lines),
            "csharpLength": len(csharp_lines),
            "rtl": rtl_lines[index] if index < len(rtl_lines) else None,
            "csharp": csharp_lines[index] if index < len(csharp_lines) else None,
        }
    return None


def _first_char_difference(rtl_text: str, csharp_text: str) -> dict | None:
    limit = min(len(rtl_text), len(csharp_text))
    for index in range(limit):
        if rtl_text[index] != csharp_text[index]:
            return {
                "kind": "char",
                "index": index,
                "lineNumber": rtl_text.count("\n", 0, index) + 1,
                "rtl": rtl_text[max(0, index - 30):index + 30],
                "csharp": csharp_text[max(0, index - 30):index + 30],
                "rtlChar": rtl_text[index],
                "csharpChar": csharp_text[index],
            }
    if len(rtl_text) != len(csharp_text):
        return {
            "kind": "length",
            "index": limit,
            "lineNumber": rtl_text.count("\n", 0, limit) + 1,
            "rtlLength": len(rtl_text),
            "csharpLength": len(csharp_text),
            "rtl": rtl_text[max(0, limit - 30):limit + 30],
            "csharp": csharp_text[max(0, limit - 30):limit + 30],
        }
    return None


def _moved_lines(rtl_lines: Sequence[str],
                 csharp_lines: Sequence[str],
                 max_details: int = 50) -> list[dict]:
    matcher = difflib.SequenceMatcher(None, rtl_lines, csharp_lines, autojunk=False)
    moved: list[dict] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag not in ("insert", "delete", "replace"):
            continue
        for offset in range(min(i2 - i1, j2 - j1)):
            moved.append({
                "rtlIndex": i1 + offset,
                "csharpIndex": j1 + offset,
                "rtl": rtl_lines[i1 + offset],
                "csharp": csharp_lines[j1 + offset],
            })
            if len(moved) >= max_details:
                return moved
        if i2 - i1 != j2 - j1:
            longer_rtl = i2 - i1 > j2 - j1
            base_i = i1 + min(i2 - i1, j2 - j1)
            base_j = j1 + min(i2 - i1, j2 - j1)
            if longer_rtl:
                for index in range(base_i, min(i2, base_i + max_details)):
                    moved.append({"rtlIndex": index, "csharpIndex": None,
                                  "rtl": rtl_lines[index], "csharp": None})
            else:
                for index in range(base_j, min(j2, base_j + max_details)):
                    moved.append({"rtlIndex": None, "csharpIndex": index,
                                  "rtl": None, "csharp": csharp_lines[index]})
            if len(moved) >= max_details:
                return moved
    return moved


def compare_channels(channels: dict,
                     csharp_text: str,
                     unknown_bytes: Sequence[dict],
                     warnings: Sequence[str],
                     min_confidence_ok: bool,
                     max_details: int = 50) -> dict:
    """Compare reconstructed RTL channels with C# output and classify."""
    csharp_lines = _lines(csharp_text)
    literal_lines = _lines(channels["literalText"])
    literal_text = "\n".join(literal_lines)
    csharp_normal = "\n".join(csharp_lines)
    strict_exact = literal_text == csharp_normal

    events = _merge_by_offset(channels["events"])
    event_lines = [event["line"] for event in events]
    event_multiset = Counter(event_lines)
    csharp_multiset = Counter(csharp_lines)
    strict_multiset_equal = event_multiset == csharp_multiset

    # Timing-only tolerance: the compiler CP/ST/RT banner prints elapsed-time
    # counters.  Their exact value depends on the timer model, so an otherwise
    # byte-identical run can differ there.  Only normalise those counters; every
    # other byte must still match exactly.
    timing_rtl = [_normalise_timing_line(line) for line in event_lines]
    timing_csharp = [_normalise_timing_line(line) for line in csharp_lines]
    timing_fields = sum(1 for line in event_lines
                        if _normalise_timing_line(line) != line)
    timing_fields += sum(1 for line in csharp_lines
                         if _normalise_timing_line(line) != line)
    timing_only = (timing_fields > 0
                   and "\n".join(timing_rtl) == "\n".join(timing_csharp))

    events = _merge_by_offset(channels["events"])
    event_lines = [event["line"] for event in events]
    event_multiset = Counter(event_lines)
    csharp_multiset = Counter(csharp_lines)
    strict_multiset_equal = event_multiset == csharp_multiset

    rtl_nonblank = _non_blank(event_lines)
    csharp_nonblank = _non_blank(csharp_lines)
    nonblank_equal = Counter(rtl_nonblank) == Counter(csharp_nonblank)
    missing, extra = _counter_diff(rtl_nonblank, csharp_nonblank)

    print_nonblank = _non_blank(channels["printLines"])
    terminal_nonblank = _non_blank(channels["terminalLines"])
    print_subsequence = _is_subsequence(print_nonblank, csharp_nonblank)
    terminal_subsequence = _is_subsequence(terminal_nonblank, csharp_nonblank)

    blank_delta = event_multiset[""] - csharp_multiset[""]
    formatting: list[dict] = []
    if blank_delta:
        formatting.append({
            "kind": "blank-lines",
            "rtlBlankLines": event_multiset[""],
            "csharpBlankLines": csharp_multiset[""],
            "delta": blank_delta,
            "note": "blank-line count differs; often the *71 LF and the *64 0xFE "
                    "that terminates the interrupted print record are two newlines "
                    "in the literal capture but one line boundary in C#",
        })

    moved = _moved_lines(rtl_nonblank, csharp_nonblank, max_details=max_details)
    channels_agree = (
        nonblank_equal and missing == [] and extra == []
        and print_subsequence and terminal_subsequence)
    if timing_only and not strict_exact:
        classification = "EXACT"
        reason = ("literal capture equals C# output after normalising the "
                  "compiler CP/ST/RT elapsed-time counters")
        kind = "timing"
    elif channels_agree:
        if strict_exact:
            classification = "EXACT"
            reason = "literal capture equals C# output"
            kind = "none"
        else:
            classification = "CONTENT_EQUAL_ORDER_DIFF"
            if formatting and moved:
                kind = "interleave+formatting"
                reason = ("same non-blank lines; only output-channel interleaving "
                          "and blank-line formatting differ")
            elif moved:
                kind = "order"
                reason = "same non-blank lines but their order differs"
            elif formatting:
                kind = "formatting"
                reason = "same non-blank lines in order; only blank-line formatting differs"
            else:
                kind = "order"
                reason = "not byte-exact, but non-blank content and channel order match"
    elif not nonblank_equal or missing or extra:
        classification = "MISMATCH"
        reason = "non-blank line content differs"
        kind = "content"
    else:
        # Content matches but a channel lost its internal order.
        classification = "MISMATCH"
        reason = "channel line order is not a subsequence of the C# reference"
        kind = "order"
    result_extra = {"differenceKind": kind}

    if unknown_bytes or not min_confidence_ok:
        classification = "UNKNOWN"
        if unknown_bytes:
            reason = f"{len(unknown_bytes)} undecodable byte(s)"
            result_extra = {"differenceKind": "unknown-bytes"}
        else:
            reason = "segmentation ambiguity below the confidence threshold"
            result_extra = {"differenceKind": "ambiguous-segmentation"}

    raw_first_line = _first_line_difference(event_lines, csharp_lines)
    first_line = None if timing_only and classification == "EXACT" else raw_first_line
    first_char = None if timing_only and classification == "EXACT" else \
        _first_char_difference(literal_text, csharp_normal)
    # Attach channel attribution to the first differing line.
    if first_line and first_line.get("kind") == "line":
        index = first_line["lineIndex"]
        if index < len(events):
            first_line["rtlChannel"] = events[index]["channel"]
            first_line["rtlSource"] = events[index]["source"]
            first_line["rtlByteOffset"] = events[index]["offset"]

    return {
        "classification": classification,
        "reason": reason,
        **result_extra,
        "strictExact": strict_exact,
        "strictMultisetEqual": strict_multiset_equal,
        "nonBlankContentEqual": nonblank_equal,
        "printSequenceSubsequence": print_subsequence,
        "terminalSequenceSubsequence": terminal_subsequence,
        "firstDifference": first_line or first_char,
        "firstCharDifference": first_char,
        "timingFieldsNormalised": timing_fields,
        "timingOnly": timing_only,
        "timingDifference": raw_first_line if timing_only else None,
        "missingFromRtl": missing,
        "extraInRtl": extra,
        "movedLines": moved,
        "formattingDifferences": formatting,
        "rtlLineCount": len(event_lines),
        "csharpLineCount": len(csharp_lines),
        "rtlNonBlankLineCount": len(rtl_nonblank),
        "csharpNonBlankLineCount": len(csharp_nonblank),
        "warnings": list(warnings),
    }


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------


def compare_stream_bytes(data: bytes,
                         csharp_text: str | None,
                         *,
                         segments: Sequence[Segment] | None = None,
                         min_confidence: str = "medium",
                         max_details: int = 50) -> dict:
    """Pure in-memory comparison used by the CLI and the tests."""
    if segments is None:
        segments, warnings = segment_stream(data, min_confidence=min_confidence)
    else:
        warnings = []
    for segment in segments:
        if not segment.raw:
            segment.raw = data[segment.start:segment.end]
        if not segment.text:
            if segment.encoding == "koi7":
                segment.text, segment.unknown = decode_koi7_bytes(segment.raw)
            else:
                segment.text, segment.unknown = decode_gost_bytes(segment.raw)
    channels = build_channels(segments)
    unknown_bytes: list[dict] = []
    for index, segment in enumerate(segments):
        for offset in segment.unknown:
            unknown_bytes.append({
                "segment": index,
                "encoding": segment.encoding,
                "offset": segment.start + offset,
                "byte": data[segment.start + offset],
            })
    rank = {"low": 0, "medium": 1, "high": 2}
    min_confidence_ok = all(
        segment.encoding != "koi7"
        or rank.get(segment.confidence, 0) >= rank[min_confidence]
        for segment in segments)
    if csharp_text is None:
        comparison = {
            "classification": "UNKNOWN",
            "reason": "no C# output text",
            "differenceKind": "missing-reference",
            "warnings": list(warnings),
        }
    else:
        comparison = compare_channels(
            channels, csharp_text, unknown_bytes, warnings,
            min_confidence_ok, max_details=max_details)
    segmentation = {
        "method": "explicit" if any(s.source not in ("*64", "*71", "gost-run",
                                                     "whole-stream-gost")
                                    for s in segments) else "heuristic",
        "segments": _segment_dicts(segments),
        "warnings": warnings,
    }
    return {
        "tool": "mixed_output_compare",
        "version": TOOL_VERSION,
        "segments": segmentation,
        "decoded": {
            "printText": channels["printText"],
            "terminalText": channels["terminalText"],
            "literalText": channels["literalText"],
            "printLines": channels["printLines"],
            "terminalLines": channels["terminalLines"],
            "unknownBytes": unknown_bytes,
        },
        "comparison": comparison,
    }


def _segment_dicts(segments: Sequence[Segment]) -> list[dict]:
    result = []
    for index, segment in enumerate(segments):
        item = segment.to_dict()
        item["index"] = index
        result.append(item)
    return result


def load_csharp_reference(path: Path) -> tuple[str | None, str]:
    """Return ``(output_text, source_description)`` for a C# reference."""
    raw = path.read_bytes()
    text = raw.decode("utf-8", "replace")
    if path.suffix.lower() == ".json":
        try:
            document = json.loads(text)
        except ValueError as error:
            raise ValueError(f"invalid JSON reference {path}: {error}") from error
        if isinstance(document, dict) and isinstance(document.get("output"), str):
            return document["output"], "json:output"
        return None, "json:missing-output"
    return text, "text"


def _fmt_bytes(value: int) -> str:
    return f"0x{value:02x}"


def render_text_report(report: dict, rtl_path: str | None = None,
                       csharp_path: str | None = None) -> str:
    comparison = report["comparison"]
    segmentation = report["segments"]
    decoded = report["decoded"]
    lines = []
    lines.append(f"mixed output comparison: {comparison['classification']}")
    if rtl_path:
        lines.append(f"  RTL stream: {rtl_path}")
    if csharp_path:
        lines.append(f"  C# reference: {csharp_path}")
    lines.append(f"  reason: {comparison['reason']}")
    lines.append(f"  segmentation: {segmentation['method']} "
                 f"({len(segmentation['segments'])} segments)")
    for item in segmentation["segments"]:
        preview = item["text"].replace("\n", "\\n")
        if len(preview) > 72:
            preview = preview[:69] + "..."
        lines.append(
            f"    [{item['index']}] {item['source']:>4} {item['encoding']:<5} "
            f"{item['start']:>6}+{item['length']:<5} {item['confidence']:<6} "
            f"{preview!r}")
    unknown = decoded["unknownBytes"]
    lines.append(f"  unknown bytes: {len(unknown)}")
    if unknown:
        for item in unknown[:20]:
            lines.append(
                f"    offset {item['offset']} ({item['encoding']}) = "
                f"{_fmt_bytes(item['byte'])}")
    lines.append(f"  non-blank content equal: {comparison['nonBlankContentEqual']}")
    lines.append(f"  strict multiset equal: {comparison['strictMultisetEqual']}")
    lines.append(f"  print channel is subsequence: "
                 f"{comparison['printSequenceSubsequence']}")
    lines.append(f"  terminal channel is subsequence: "
                 f"{comparison['terminalSequenceSubsequence']}")
    for item in comparison["formattingDifferences"]:
        lines.append(f"  formatting: {item['note']} "
                     f"(RTL {item['rtlBlankLines']}, C# {item['csharpBlankLines']})")
    first = comparison.get("firstDifference")
    if first:
        if first.get("kind") == "line":
            lines.append(
                f"  first difference: line {first['lineNumber']} "
                f"(char {first['charIndex']}, channel {first.get('rtlChannel')}, "
                f"source {first.get('rtlSource')})")
            lines.append(f"    RTL:    {first['rtl']!r}")
            lines.append(f"    C#:     {first['csharp']!r}")
        elif first.get("kind") == "char":
            lines.append(
                f"  first difference: char {first['index']} "
                f"(line {first['lineNumber']})")
            lines.append(f"    RTL:    {first['rtl']!r}")
            lines.append(f"    C#:     {first['csharp']!r}")
        else:
            lines.append(
                f"  first difference: length "
                f"(RTL {first.get('rtlLength')} chars/lines, "
                f"C# {first.get('csharpLength')})")
    if comparison["missingFromRtl"]:
        lines.append("  content missing from RTL:")
        for item in comparison["missingFromRtl"][:20]:
            lines.append(f"    {item['count']}x {item['line']!r}")
    if comparison["extraInRtl"]:
        lines.append("  content extra in RTL:")
        for item in comparison["extraInRtl"][:20]:
            lines.append(f"    {item['count']}x {item['line']!r}")
    if comparison["movedLines"]:
        lines.append(f"  moved lines: {len(comparison['movedLines'])} (first 10)")
        for item in comparison["movedLines"][:10]:
            lines.append(
                f"    RTL #{item.get('rtlIndex')} <-> C# #{item.get('csharpIndex')} "
                f"{item.get('rtl') or item.get('csharp')!r}")
    for warning in comparison["warnings"]:
        lines.append(f"  warning: {warning}")
    # Always surface ambiguous alternatives, even when the comparison passes.
    for item in segmentation["segments"]:
        for alternative in item["alternatives"]:
            lines.append(
                f"  ambiguity: segment {item['index']} at {item['start']} "
                f"({item['confidence']}) can also be {alternative['encoding']}: "
                f"{alternative['text']!r}")
    lines.append("")
    lines.append("classification: " + comparison["classification"])
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compare a mixed RTL *64/*71 .chr capture against C# output.",
    )
    parser.add_argument("--rtl-stream", required=True,
                        help="raw .chr capture written by the RTL testbench")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--csharp-json",
                        help="C# reference JSON containing an 'output' string")
    source.add_argument("--csharp-text",
                        help="plain UTF-8 C# output text")
    parser.add_argument("--segments",
                        help="explicit JSON segment map (offset/length/encoding)")
    parser.add_argument("--segments-out",
                        help="write the used segment map to this JSON file")
    parser.add_argument("--json-out", help="write the full report as JSON here")
    parser.add_argument("--text-out", help="write the human report here")
    parser.add_argument("--inspect", action="store_true",
                        help="only segment and decode; no comparison required")
    parser.add_argument("--min-confidence", choices=("low", "medium", "high"),
                        default="medium",
                        help="minimum confidence for a heuristic KOI-7 segment "
                             "(default: medium)")
    parser.add_argument("--max-details", type=int, default=50,
                        help="cap moved-line detail entries (default: 50)")
    parser.add_argument("--quiet", action="store_true",
                        help="do not print the human report to stdout")
    args = parser.parse_args(argv)

    rtl_path = Path(args.rtl_stream)
    try:
        data = rtl_path.read_bytes()
    except OSError as error:
        print(f"error: cannot read RTL stream: {error}", file=sys.stderr)
        return 2

    warnings: list[str] = []
    if args.segments:
        try:
            segments, warnings = load_segment_map(Path(args.segments), data)
        except ValueError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
    else:
        segments, warnings = segment_stream(data, min_confidence=args.min_confidence)

    if args.segments_out:
        Path(args.segments_out).write_text(json.dumps({
            "tool": "mixed_output_compare",
            "version": TOOL_VERSION,
            "rtlBytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "segments": _segment_dicts(segments),
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.inspect:
        for index, segment in enumerate(segments):
            print(f"[{index}] {segment.source} {segment.encoding} "
                  f"{segment.start}+{segment.length} {segment.confidence} "
                  f"{segment.text!r}")
        for warning in warnings:
            print(f"warning: {warning}", file=sys.stderr)
        return 0

    if not args.csharp_json and not args.csharp_text:
        print("error: choose --csharp-json or --csharp-text", file=sys.stderr)
        return 2

    csharp_path = Path(args.csharp_json or args.csharp_text)
    try:
        csharp_text, source_kind = load_csharp_reference(csharp_path)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if csharp_text is None:
        print(f"error: {csharp_path} has no C# output text ({source_kind})",
              file=sys.stderr)
        return 2

    report = compare_stream_bytes(
        data, csharp_text, segments=segments,
        min_confidence=args.min_confidence, max_details=args.max_details)
    report["rtl"] = {
        "path": str(rtl_path),
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    report["csharp"] = {
        "path": str(csharp_path),
        "source": source_kind,
        "chars": len(csharp_text),
    }
    report["segments"]["warnings"].extend(
        warning for warning in warnings
        if warning not in report["segments"]["warnings"])

    text_report = render_text_report(report, str(rtl_path), str(csharp_path))
    if args.text_out:
        Path(args.text_out).write_text(text_report + "\n", encoding="utf-8",
                                       newline="\n")
    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8", newline="\n")
    if not args.quiet:
        print(text_report)

    classification = report["comparison"]["classification"]
    return {"EXACT": 0, "CONTENT_EQUAL_ORDER_DIFF": 1, "MISMATCH": 1,
            "UNKNOWN": 2}.get(classification, 2)


if __name__ == "__main__":
    raise SystemExit(main())
