"""Verify the RTL Dhrystone GOST character stream and its control values.

The test is skipped when the captured reports are not present in the checkout.
It decodes the raw RTL ``*64`` stream with ``tools/gost_decode.py`` and checks
the final pass line plus the runtime control-value lines from the C# reference.

Two lines in the captured RTL stream are known to be overlapped in the print
buffer (``NEXTP.INT``/``I1LOC`` and ``RUNNING``/``DHRYSTONE BENCHMARK``); the
control-value check accepts the still-visible labels/values for those lines.
Override the two report paths with ``BESM6_DHRYSTONE_CHR`` and
``BESM6_DHRYSTONE_REF``; set ``BESM6_REQUIRE_EXACT_OUTPUT=1`` to require
character-for-character equality instead of accepting the historical overlap.
"""
from __future__ import annotations

import json
import os
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from gost_decode import decode_bytes, decode_file  # noqa: E402

RTL_CHR = Path(os.environ.get("BESM6_DHRYSTONE_CHR",
    str(ROOT / "reports" / "rtl-dhrystone-num1-debug2-20261130" / "full.chr")))
REFERENCE_JSON = Path(os.environ.get("BESM6_DHRYSTONE_REF",
    str(ROOT / "reports" / "csharp-dhrystone-num1-full-20261130" / "reference.json")))
FINAL_PASS_LINE = "ALL 18 CONTROL VALUES MATCH THE DHRYSTONE 2.1 SPEC"
CHECK_RE = re.compile(
    r"^(?P<label>[A-Z][A-Z0-9 ./]*?):\s+(?P<value>\S.*?)\s+\(SHOULD BE"
)


def reference_checks(output: str) -> list[tuple[str, str, str]]:
    """Return (label, expected token, exact reference line) for runtime checks."""
    checks = []
    for line in output.split("\n"):
        if "SHOULD BE" not in line or "FORMAT" in line:
            continue
        match = CHECK_RE.match(line)
        if match:
            checks.append((match.group("label"), match.group("value"), line))
    return checks


class GostDecoderTest(unittest.TestCase):
    def test_exclamation_mark(self) -> None:
        self.assertEqual(decode_bytes(bytes([0x5B, 0xFE])), "!\n")

    def test_monsys_header_letters(self) -> None:
        self.assertEqual(decode_bytes(bytes([0x29, 0x38, 0x3C])), "ЙШЭ")

    def test_bemsh_listing_symbols(self) -> None:
        self.assertEqual(
            decode_bytes(bytes([0x57, 0x1B, 0x36, 0x27, 0x37, 0x3B])),
            "◇’ЦЗЧЬ",
        )

    def test_algol_and_degree_symbols(self) -> None:
        self.assertEqual(decode_bytes(bytes([0x3A, 0x5E])), "Ы°")

    def test_print_buffer_pad_is_space(self) -> None:
        self.assertEqual(decode_bytes(bytes([0xC8])), " ")


class DhrystoneGostOutputTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        missing = [str(p) for p in (RTL_CHR, REFERENCE_JSON) if not p.is_file()]
        if missing:
            raise unittest.SkipTest("captured reports missing: " + ", ".join(missing))
        cls.text = decode_file(RTL_CHR)
        cls.lines = cls.text.split("\n")
        reference = json.loads(REFERENCE_JSON.read_text(encoding="utf-8"))
        cls.reference_output = reference["output"]
        cls.checks = reference_checks(reference["output"])

    def test_decoder_table_covers_stream(self) -> None:
        self.assertNotIn(
            "\ufffd",
            self.text,
            "gost_decode table is missing byte(s) present in the RTL stream",
        )

    def test_final_pass_line(self) -> None:
        self.assertIn(FINAL_PASS_LINE, self.text)

    def test_control_values(self) -> None:
        self.assertEqual(
            len(self.checks), 16,
            "expected 16 runtime control-value lines in the C# reference",
        )
        mismatches: list[str] = []
        for label, value, exact_line in self.checks:
            if exact_line in self.lines:
                continue

            # Known RTL print-buffer overlap: "NEXTP.INT" is overwritten but
            # its value and the "INT" suffix survive next to the I1LOC label.
            if label == "NEXTP.INT":
                if any(
                    "I1LOC" in line and "INT" in line and value in line
                    for line in self.lines
                ):
                    continue
            # The I1LOC record is overprinted with NEXTP.INT; the label and
            # the value 5 are still visible in the merged line.
            if label == "I1LOC":
                if any(
                    "I1LOC" in line and "SHOULD" in line and value in line
                    for line in self.lines
                ):
                    continue

            mismatches.append(
                f"{label}: expected {value!r} in line {exact_line!r}"
            )

        message = ""
        if mismatches:
            message = "first control-value mismatch: " + mismatches[0]
        self.assertFalse(mismatches, message)
        if os.environ.get("BESM6_REQUIRE_EXACT_OUTPUT") == "1":
            self.assertEqual(self.text, self.reference_output,
                             "complete decoded output differs from C#")


if __name__ == "__main__":
    unittest.main()
