"""Unit tests for the mixed *64/*71 output comparison tool.

These tests build synthetic byte streams and never invoke the C# bridge or the
RTL simulator.  When the last B-example run is present under
``%TEMP%/opencode/b6-b-final-*`` its hello/fibonacci captures are also checked.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from mixed_output_compare import (  # noqa: E402
    GOST_BYTE_TO_CHAR,
    KOI7_BYTE_TO_CHAR,
    Segment,
    compare_stream_bytes,
    decode_gost_bytes,
    decode_koi7_bytes,
    segment_stream,
)

_GOST_REVERSE = {char: byte for byte, char in GOST_BYTE_TO_CHAR.items()}
FE = 0xFE


def gost(text: str) -> bytes:
    """Encode *text* with the documented RTL *64 byte conventions."""
    out = bytearray()
    for char in text:
        if char == "\n":
            out.append(FE)
        elif char == "+":
            out.extend((0x0D, 0x0A))
        else:
            out.append(_GOST_REVERSE[char])
    return bytes(out)


def e71(text: str) -> bytes:
    """Encode Latin *71 text (KOI-7 is ASCII-compatible in this range)."""
    return text.encode("ascii")


def compare(stream: bytes, reference: str, **kwargs) -> dict:
    return compare_stream_bytes(stream, reference, **kwargs)["comparison"]


class DecoderTests(unittest.TestCase):
    def test_gost_plus_pair_and_record_marker(self):
        stream = gost("A = A + 1") + bytes([FE])
        text, unknown = decode_gost_bytes(stream)
        self.assertEqual(text, "A = A + 1\n")
        self.assertEqual(unknown, [])

    def test_koi7_table(self):
        text, unknown = decode_koi7_bytes(b"HELLO, B!\r\n")
        self.assertEqual(text, "HELLO, B!\r\n")
        self.assertEqual(unknown, [])
        # KOI-7 0x61/0x62 are Cyrillic A/B, not ASCII a/b.
        self.assertEqual(decode_koi7_bytes(b"\x61\x62")[0], "\u0410\u0411")

    def test_gost_unknown_byte_is_reported(self):
        text, unknown = decode_gost_bytes(b"\x7f\xfe")
        self.assertEqual(unknown, [0])
        self.assertEqual(text[0], "\ufffd")


class SegmentationTests(unittest.TestCase):
    def test_pure_gost_plus_is_not_terminal_output(self):
        stream = gost("A = A + 1") + bytes([FE])
        segments, _warnings = segment_stream(stream)
        self.assertEqual([segment.encoding for segment in segments], ["gost"])

    def test_ascii_banner_split_from_gost(self):
        stream = (gost("*TRANS-MAIN:40020"))
        stream += e71("B COMPILER FOR BESM-6, VERSION 04/2025\r\n")
        stream += bytes([FE])
        stream += gost("OVERLAY OT 25/04/25") + bytes([FE])
        segments, _warnings = segment_stream(stream)
        kinds = [(segment.encoding, segment.start, segment.length)
                 for segment in segments]
        self.assertEqual(kinds[0][0], "gost")
        self.assertEqual(kinds[1][0], "koi7")
        self.assertEqual(kinds[1][1:], (len(gost("*TRANS-MAIN:40020")),
                                        len(e71("B COMPILER FOR BESM-6, "
                                                "VERSION 04/2025\r\n"))))
        self.assertIn(segments[1].confidence, ("high", "medium"))

    def test_letter_only_run_is_low_confidence_with_alternative(self):
        # "<I><N> 0x0D 0x0A 0xFE" is either KOI-7 "IN\n" or GOST "IN+".
        stream = bytes([0x42, 0x45, 0x0D, 0x0A, FE])
        segments, warnings = segment_stream(stream)
        koi7 = [segment for segment in segments if segment.encoding == "koi7"]
        self.assertEqual(len(koi7), 1)
        self.assertEqual(koi7[0].confidence, "low")
        self.assertTrue(koi7[0].alternatives)
        self.assertEqual(koi7[0].alternatives[0]["encoding"], "gost")
        self.assertTrue(any("GOST alternative" in warning for warning in warnings))
        comparison = compare(stream, "IN+\n")
        self.assertEqual(comparison["classification"], "UNKNOWN")

    def test_explicit_map_can_resolve_ambiguity(self):
        stream = bytes([0x42, 0x45, 0x0D, 0x0A, FE])
        segments = [Segment(0, len(stream), "gost", "explicit", "explicit", "high")]
        comparison = compare(stream, "IN+\n", segments=segments)
        self.assertEqual(comparison["classification"], "EXACT")

    def test_segment_map_json_round_trip(self):
        from mixed_output_compare import load_segment_map

        stream = bytes([0x42, 0x45, 0x0D, 0x0A, FE])
        with tempfile.TemporaryDirectory(prefix="mixed_map_") as tmp:
            path = Path(tmp) / "segments.json"
            path.write_text(json.dumps({"segments": [
                {"offset": 0, "length": len(stream), "encoding": "gost"}]}),
                encoding="utf-8")
            segments, _warnings = load_segment_map(path, stream)
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0].encoding, "gost")
        self.assertEqual(compare(stream, "IN+\n", segments=segments)["classification"],
                         "EXACT")

    def test_segment_map_accepts_segments_out_shape(self):
        from mixed_output_compare import load_segment_map

        stream = gost("LINE1") + bytes([FE]) + e71("TERM OK\r\n")
        with tempfile.TemporaryDirectory(prefix="mixed_map_") as tmp:
            path = Path(tmp) / "segments.json"
            path.write_text(json.dumps({"segments": [
                {"start": 0, "length": len(gost("LINE1")) + 1,
                 "encoding": "gost"},
                {"start": len(gost("LINE1")) + 1,
                 "length": len(e71("TERM OK\r\n")), "encoding": "koi7"},
            ]}), encoding="utf-8")
            segments, warnings = load_segment_map(path, stream)
        self.assertEqual(warnings, [])
        self.assertEqual([segment.encoding for segment in segments],
                         ["gost", "koi7"])
        self.assertEqual(compare(stream, "LINE1\nTERM OK\n",
                                 segments=segments)["classification"], "EXACT")


class ClassificationTests(unittest.TestCase):
    def test_exact(self):
        stream = gost("LINE1") + bytes([FE]) + e71("TERM OK\r\n")
        comparison = compare(stream, "LINE1\nTERM OK\n")
        self.assertEqual(comparison["classification"], "EXACT")
        self.assertTrue(comparison["strictExact"])

    def test_content_equal_order_diff(self):
        stream = gost("LINE1") + e71("TERM OK\r\n") + bytes([FE])
        stream += gost("LINE2") + bytes([FE])
        comparison = compare(stream, "LINE1\nLINE2\nTERM OK\n")
        self.assertEqual(comparison["classification"],
                         "CONTENT_EQUAL_ORDER_DIFF")
        self.assertTrue(comparison["nonBlankContentEqual"])
        self.assertEqual(comparison["missingFromRtl"], [])
        self.assertEqual(comparison["extraInRtl"], [])
        self.assertTrue(comparison["printSequenceSubsequence"])
        self.assertTrue(comparison["terminalSequenceSubsequence"])
        self.assertFalse(comparison["strictExact"])

    def test_mismatch_reports_missing_content(self):
        stream = gost("LINE1") + bytes([FE])
        comparison = compare(stream, "LINE1\nEXTRA\n")
        self.assertEqual(comparison["classification"], "MISMATCH")
        self.assertEqual(
            comparison["missingFromRtl"], [{"line": "EXTRA", "count": 1}])
        self.assertFalse(comparison["nonBlankContentEqual"])

    def test_unknown_byte_forces_unknown(self):
        comparison = compare(b"\x7f\xfe", "\ufffd\n")
        self.assertEqual(comparison["classification"], "UNKNOWN")
        self.assertTrue(comparison["warnings"] is not None)

    def test_order_diff_not_reported_as_pass(self):
        stream = gost("A1") + e71("TERM OK\r\n") + bytes([FE])
        stream += gost("B2") + bytes([FE])
        report = compare_stream_bytes(stream, "A1\nB2\nTERM OK\n")
        self.assertEqual(report["comparison"]["classification"],
                         "CONTENT_EQUAL_ORDER_DIFF")
        self.assertNotEqual(report["comparison"]["classification"], "EXACT")


class BArtifactTests(unittest.TestCase):
    """Compare the real B captures when the previous run is still on disk."""

    def find_run(self) -> Path | None:
        base = Path(tempfile.gettempdir()) / "opencode"
        candidates = sorted(base.glob("b6-b-final-*"))
        for candidate in reversed(candidates):
            hello = candidate / "run-*" / "b__hello" / "rtl-output.chr"
            if any(candidate.glob("run-*/b__hello/rtl-output.chr")):
                return candidate
        return None

    def run_dir(self, root: Path, name: str) -> Path:
        matches = sorted(root.glob(f"run-*/{name}"))
        return matches[-1]

    @unittest.skipUnless(
        (Path(tempfile.gettempdir()) / "opencode").exists(),
        "no %TEMP%/opencode directory")
    def test_b_hello_and_fibonacci_are_content_equal_with_interleave(self):
        root = self.find_run()
        if root is None:
            self.skipTest("no b6-b-final-* B run available")
        for name, expected_terminal in (
                ("b__hello", "HELLO, B!"),
                ("b__fibonacci", "55")):
            with self.subTest(name=name):
                job = self.run_dir(root, name)
                stream = (job / "rtl-output.chr").read_bytes()
                reference = json.loads(
                    (job / "csharp-fixture" / "reference.json")
                    .read_text(encoding="utf-8"))["output"]
                report = compare_stream_bytes(stream, reference)
                comparison = report["comparison"]
                self.assertEqual(comparison["classification"],
                                 "CONTENT_EQUAL_ORDER_DIFF")
                self.assertTrue(comparison["nonBlankContentEqual"])
                self.assertEqual(comparison["missingFromRtl"], [])
                self.assertEqual(comparison["extraInRtl"], [])
                self.assertTrue(comparison["printSequenceSubsequence"])
                self.assertTrue(comparison["terminalSequenceSubsequence"])
                self.assertEqual(report["decoded"]["unknownBytes"], [])
                terminal_lines = report["decoded"]["terminalLines"]
                self.assertIn(expected_terminal, terminal_lines)
                self.assertIn("B COMPILER FOR BESM-6, VERSION 04/2025",
                              terminal_lines)
                self.assertFalse(comparison["strictExact"])


if __name__ == "__main__":
    unittest.main()
