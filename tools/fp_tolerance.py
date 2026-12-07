#!/usr/bin/env python3
"""Opt-in numerically tolerant comparison helpers for ``dub_regression.py``.

BESM-6 floating point in a 48-bit word
--------------------------------------
The hardware and the C# reference use the same layout (see
``sv/rtl/cpu/besm6_fpu.sv`` and ``sv/rtl/services/besm6_fp_core.sv``)::

    word[47:41]  7-bit exponent, excess-64
    word[40:0]   41-bit two's-complement mantissa (bit 40 is the sign)

A normalised mantissa has magnitude in ``[2**39, 2**40)`` and the encoded
value is::

    value = mantissa * 2 ** (exponent - 104)

(``104 = 40 + 64``: a 40-bit fraction times ``2 ** (exponent - 64)``.)  The
canonical encoder also emits ``mantissa == -2**40`` with ``exponent - 1`` for
``-1.0``; that edge is still treated as a normalised FP word below.

Why only normalised words are tolerated
---------------------------------------
Any 48-bit pattern *can* be read as a float, but BESM-6 memory also holds
integers, instructions, packed text and the ``+``-stuffed print buffers.  A
tolerance that decoded every word would happily hide an integer/text change.
``classify_word`` therefore separates:

``zero``
    mantissa is zero (including the canonical all-zero word);
``fp-normal``
    normalised floating-point value (the only class a tolerance may accept);
``fp-unnormalized``
    nonzero mantissa that is not normalised, e.g. saturation words,
    denormals and integer/instruction data.

Tolerance semantics
-------------------
``compare_words`` accepts a difference only when **both** words are
``fp-normal`` and ``math.isclose`` holds for the requested relative
tolerance.  Zero/NUL words and non-normalised words are always exact.  The
absolute floor is ``rel_tol * 2**-104`` (the smallest positive representable
magnitude) so it can never turn a genuine zero/nonzero difference into a
match.

``compare_output_text`` tokenises the decoded ``*64``/``*71`` text and
tolerates only floating-point-looking numeric tokens (a decimal point or an
exponent).  Integer tokens, line numbers, addresses and every non-numeric
character must still match exactly.
"""
from __future__ import annotations

import math
import re

WORD_MASK = (1 << 48) - 1
MANTISSA_MASK = (1 << 41) - 1
MANTISSA_SIGN = 1 << 40
MANTISSA_NORMAL_MIN = 1 << 39
MANTISSA_NORMAL_EDGE = 1 << 40
EXPONENT_MASK = 0x7F
EXPONENT_BIAS = 64
MANTISSA_POINT = 104  # value = mantissa * 2 ** (exponent - 104)
MIN_POSITIVE = 2.0 ** -104

CLASS_ZERO = "zero"
CLASS_FP_NORMAL = "fp-normal"
CLASS_FP_UNNORMALIZED = "fp-unnormalized"
FP_CLASSES = (CLASS_FP_NORMAL,)

# A numeric token is a standalone run of digits with an optional sign,
# decimal part and exponent.  Alternating letter/digit identifiers (``N1``,
# ``P/2``) and version strings keep their integer digits as separate,
# strictly-compared tokens.
_NUMBER = re.compile(
    r"(?<![A-Za-z0-9_.])"
    r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)"
    r"(?:[Ee][-+]?\d+)?"
    r"(?![A-Za-z0-9_])")


def word_fields(word: int) -> dict:
    """Split a 48-bit word into its encoded fields."""
    word &= WORD_MASK
    exponent = (word >> 41) & EXPONENT_MASK
    mantissa_unsigned = word & MANTISSA_MASK
    mantissa_signed = mantissa_unsigned
    if mantissa_signed & MANTISSA_SIGN:
        mantissa_signed -= 1 << 41
    return {
        "word": word,
        "exponent": exponent,
        "mantissaUnsigned": mantissa_unsigned,
        "mantissaSigned": mantissa_signed,
    }


def decode_word(word: int) -> float:
    """Decode a BESM-6 48-bit word to the double nearest its value."""
    fields = word_fields(word)
    mantissa = fields["mantissaSigned"]
    if mantissa == 0:
        return 0.0
    return mantissa * 2.0 ** (fields["exponent"] - MANTISSA_POINT)


def classify_word(word: int) -> str:
    """Classify a word for tolerance purposes (see the module docstring)."""
    fields = word_fields(word)
    mantissa = fields["mantissaSigned"]
    if mantissa == 0:
        return CLASS_ZERO
    magnitude = abs(mantissa)
    if magnitude == MANTISSA_NORMAL_EDGE:
        return CLASS_FP_NORMAL
    if magnitude & MANTISSA_NORMAL_MIN:
        return CLASS_FP_NORMAL
    return CLASS_FP_UNNORMALIZED


def relative_error(a: float, b: float) -> float:
    """Relative difference scaled by the larger magnitude (0 for equal zeros)."""
    scale = max(abs(a), abs(b))
    if scale == 0.0:
        return 0.0
    return abs(a - b) / scale


def compare_words(rtl_word: int, csharp_word: int,
                  rel_tol: float) -> dict:
    """Compare one RTL/reference word pair.

    Returns a dict with ``equal``, ``tolerated``, both classifications, the
    decoded values and the relative error.  ``tolerated`` is only ever true
    for a nonzero difference between two normalised FP words.
    """
    result = {
        "equal": rtl_word == csharp_word,
        "tolerated": False,
        "rtlClass": classify_word(rtl_word),
        "csharpClass": classify_word(csharp_word),
        "rtlFloat": None,
        "csharpFloat": None,
        "relativeError": None,
    }
    if result["equal"] or rel_tol <= 0.0:
        return result
    if (result["rtlClass"] not in FP_CLASSES
            or result["csharpClass"] not in FP_CLASSES):
        return result
    rtl_value = decode_word(rtl_word)
    csharp_value = decode_word(csharp_word)
    result["rtlFloat"] = rtl_value
    result["csharpFloat"] = csharp_value
    result["relativeError"] = relative_error(rtl_value, csharp_value)
    result["tolerated"] = math.isclose(
        rtl_value, csharp_value, rel_tol=rel_tol,
        abs_tol=rel_tol * MIN_POSITIVE)
    return result


def _tokenize(text: str) -> list[tuple[str, bool, str, int]]:
    """Split *text* into ``(kind, is_number, value, line_number)`` pieces."""
    tokens: list[tuple[str, bool, str, int]] = []
    cursor = 0
    for match in _NUMBER.finditer(text):
        if match.start() > cursor:
            tokens.append(("text", False, text[cursor:match.start()],
                           text.count("\n", 0, cursor) + 1))
        tokens.append(("number", True, match.group(0),
                       text.count("\n", 0, match.start()) + 1))
        cursor = match.end()
    if cursor < len(text):
        tokens.append(("text", False, text[cursor:],
                       text.count("\n", 0, cursor) + 1))
    return tokens


def _is_float_token(token: str) -> bool:
    return "." in token or "e" in token.lower()


def compare_output_text(rtl_text: str, csharp_text: str,
                        rel_tol: float,
                        max_report: int = 10) -> dict:
    """Compare decoded output allowing only floating numeric tokens to drift.

    Non-numeric text and integer tokens are compared exactly.  Returns a dict
    with ``withinTolerance``, the tolerated token list and the maximum
    relative error.  An empty/zero tolerance simply reports exactness.
    """
    report = {
        "relTolerance": rel_tol,
        "exact": rtl_text == csharp_text,
        "withinTolerance": rtl_text == csharp_text,
        "maxRelativeError": None,
        "tolerated": [],
        "toleratedCount": 0,
        "firstDifference": None,
    }
    if report["exact"]:
        return report
    if rel_tol <= 0.0:
        report["firstDifference"] = {
            "kind": "text",
            "rtl": rtl_text[:120],
            "csharp": csharp_text[:120],
            "note": "tolerance disabled",
        }
        return report

    rtl_tokens = _tokenize(rtl_text)
    csharp_tokens = _tokenize(csharp_text)
    tolerated: list[dict] = []
    tolerated_total = 0
    maximum = 0.0
    within = True
    first: dict | None = None

    if len(rtl_tokens) != len(csharp_tokens):
        within = False
        first = {
            "kind": "token-count",
            "rtlTokens": len(rtl_tokens),
            "csharpTokens": len(csharp_tokens),
        }
    else:
        for index, (rtl_token, csharp_token) in enumerate(
                zip(rtl_tokens, csharp_tokens)):
            rtl_kind, rtl_is_number, rtl_value, rtl_line = rtl_token
            cs_kind, cs_is_number, cs_value, _cs_line = csharp_token
            if rtl_kind != cs_kind or rtl_is_number != cs_is_number:
                within = False
                first = {
                    "kind": "token-type",
                    "index": index,
                    "lineNumber": rtl_line,
                    "rtl": rtl_value,
                    "csharp": cs_value,
                }
                break
            if not rtl_is_number:
                if rtl_value != cs_value:
                    within = False
                    first = {
                        "kind": "text",
                        "index": index,
                        "lineNumber": rtl_line,
                        "rtl": rtl_value[:200],
                        "csharp": cs_value[:200],
                    }
                    break
                continue
            if rtl_value == cs_value:
                continue
            float_token = _is_float_token(rtl_value) or _is_float_token(
                cs_value)
            if not float_token:
                within = False
                first = {
                    "kind": "integer",
                    "index": index,
                    "lineNumber": rtl_line,
                    "rtl": rtl_value,
                    "csharp": cs_value,
                }
                break
            try:
                rtl_number = float(rtl_value)
                cs_number = float(cs_value)
            except ValueError:
                within = False
                first = {
                    "kind": "unparseable",
                    "index": index,
                    "lineNumber": rtl_line,
                    "rtl": rtl_value,
                    "csharp": cs_value,
                }
                break
            error = relative_error(rtl_number, cs_number)
            if not math.isclose(rtl_number, cs_number, rel_tol=rel_tol,
                                abs_tol=0.0):
                within = False
                first = {
                    "kind": "numeric",
                    "index": index,
                    "lineNumber": rtl_line,
                    "rtl": rtl_value,
                    "csharp": cs_value,
                    "relativeError": error,
                }
                break
            maximum = max(maximum, error)
            tolerated_total += 1
            if len(tolerated) < max_report:
                tolerated.append({
                    "index": index,
                    "lineNumber": rtl_line,
                    "rtl": rtl_value,
                    "csharp": cs_value,
                    "rtlValue": rtl_number,
                    "csharpValue": cs_number,
                    "relativeError": error,
                })

    report["withinTolerance"] = within
    report["maxRelativeError"] = maximum if tolerated or within else None
    report["tolerated"] = tolerated
    report["toleratedCount"] = tolerated_total if within else 0
    report["firstDifference"] = first
    return report
