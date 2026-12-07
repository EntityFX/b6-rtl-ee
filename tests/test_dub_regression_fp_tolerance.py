"""Tests for the opt-in ``--fp-tolerance`` mode of ``tools/dub_regression.py``.

The decode/compare and CLI-contract tests are pure Python.  The two
integration tests reuse the prebuilt hybrid Verilator executable plus the C#
reference and are skipped when either is unavailable on the host:

* Whetstone (floating point) must report ``WITHIN_TOLERANCE`` with
  ``--fp-tolerance 1e-8``, not ``PASS``;
* ``assem`` (integer/text) must stay ``PASS`` and bit-exact both with and
  without the flag.
"""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import dub_regression as dr  # noqa: E402
import fp_tolerance as fpt  # noqa: E402

# Words from the saved Whetstone reference run (see the task notes), used here
# as real 48-bit decode fixtures rather than synthetic bit patterns.
CHECK_SUM_CSHARP = 150563242599065      # 14.98354280962667
CHECK_SUM_RTL = 150563242599061         # 14.983542809568462
N2_CSHARP = 144512541573318             # -1.1332181986545038
N2_RTL = 144512541573122                # -1.1332181990110257

HYBRID_EXE = ROOT / "verilator" / "hybrid" / "dist" / "Vbesm6_machine_tb.exe"
CSHARP_REPO = ROOT.parent / "besm6.net"
SLOW_RUN_READY = (
    HYBRID_EXE.is_file()
    and (CSHARP_REPO / "tapes").is_dir()
    and (CSHARP_REPO / "src").is_dir()
    and shutil.which("dotnet") is not None
)
SLOW_RUN_REASON = (
    "needs verilator/hybrid/dist/Vbesm6_machine_tb.exe, ../besm6.net and dotnet")


class DecodeTests(unittest.TestCase):
    def test_decode_known_words(self):
        self.assertAlmostEqual(fpt.decode_word(CHECK_SUM_CSHARP),
                               14.98354280962667, places=12)
        self.assertAlmostEqual(fpt.decode_word(CHECK_SUM_RTL),
                               14.983542809568462, places=12)
        self.assertAlmostEqual(fpt.decode_word(N2_CSHARP),
                               -1.1332181986545038, places=12)
        self.assertAlmostEqual(fpt.decode_word(N2_RTL),
                               -1.1332181990110257, places=12)

    def test_decode_zero_and_sign(self):
        self.assertEqual(fpt.decode_word(0), 0.0)
        # exponent 64 and mantissa 2**39 => 2**39 * 2**(64-104) = 0.5
        word = (64 << 41) | (1 << 39)
        self.assertEqual(fpt.decode_word(word), 0.5)
        # Same mantissa with the sign bit set is -0.5.
        self.assertEqual(fpt.decode_word(word | (1 << 40)), -0.5)

    def test_word_fields(self):
        fields = fpt.word_fields(CHECK_SUM_CSHARP)
        self.assertEqual(fields["exponent"], 68)
        self.assertGreater(fields["mantissaSigned"], 0)
        self.assertEqual(fields["mantissaSigned"] & 0x1FFFFFFFFFF,
                         fields["mantissaUnsigned"])

    def test_classification_distinguishes_zero_and_non_fp(self):
        self.assertEqual(fpt.classify_word(0), fpt.CLASS_ZERO)
        self.assertEqual(fpt.classify_word(64 << 41), fpt.CLASS_ZERO)
        self.assertEqual(fpt.classify_word(CHECK_SUM_CSHARP),
                         fpt.CLASS_FP_NORMAL)
        # A small integer and a denormal-style word are not normalised FP.
        self.assertEqual(fpt.classify_word(12),
                         fpt.CLASS_FP_UNNORMALIZED)
        self.assertEqual(fpt.classify_word((64 << 41) | 1),
                         fpt.CLASS_FP_UNNORMALIZED)


class CompareWordsTests(unittest.TestCase):
    def test_normalised_fp_drift_is_tolerated(self):
        result = fpt.compare_words(CHECK_SUM_RTL, CHECK_SUM_CSHARP, 1e-8)
        self.assertFalse(result["equal"])
        self.assertTrue(result["tolerated"])
        self.assertLess(result["relativeError"], 1e-8)

    def test_zero_versus_nonzero_is_never_tolerated(self):
        result = fpt.compare_words(CHECK_SUM_RTL, 0, 1e-8)
        self.assertFalse(result["tolerated"])
        self.assertEqual(result["csharpClass"], fpt.CLASS_ZERO)

    def test_non_fp_words_stay_exact(self):
        result = fpt.compare_words(12, 13, 1e-8)
        self.assertFalse(result["tolerated"])
        self.assertEqual(result["rtlClass"], fpt.CLASS_FP_UNNORMALIZED)
        self.assertEqual(result["csharpClass"], fpt.CLASS_FP_UNNORMALIZED)

    def test_tolerance_zero_is_bit_exact(self):
        self.assertFalse(
            fpt.compare_words(CHECK_SUM_RTL, CHECK_SUM_CSHARP,
                              0.0)["tolerated"])


class CompareMemoryTests(unittest.TestCase):
    def test_default_is_unchanged(self):
        report = dr.compare_memory(
            [CHECK_SUM_RTL, 1, 12], [CHECK_SUM_CSHARP, 1, 13], 10)
        self.assertEqual(report["mismatches"], 2)
        self.assertEqual(report["toleratedCount"], 0)
        self.assertIsNone(report["maxRelativeError"])

    def test_fp_drift_is_reported_separately(self):
        report = dr.compare_memory(
            [CHECK_SUM_RTL], [CHECK_SUM_CSHARP], 10, fp_tolerance=1e-8)
        self.assertEqual(report["mismatches"], 0)
        self.assertEqual(report["toleratedCount"], 1)
        self.assertEqual(report["tolerated"][0]["address"], 0)
        self.assertLess(report["maxRelativeError"], 1e-8)
        self.assertGreater(report["maxRelativeError"], 0.0)

    def test_zero_and_integer_mismatches_remain_failures(self):
        report = dr.compare_memory(
            [0, 12, CHECK_SUM_RTL], [CHECK_SUM_CSHARP, 13, CHECK_SUM_CSHARP],
            10, fp_tolerance=1e-8)
        self.assertEqual(report["mismatches"], 2)
        self.assertEqual(report["toleratedCount"], 1)
        classes = {(item.get("rtlClass"), item.get("csharpClass"))
                   for item in report["first"]}
        self.assertIn((fpt.CLASS_ZERO, fpt.CLASS_FP_NORMAL), classes)
        self.assertIn((fpt.CLASS_FP_UNNORMALIZED, fpt.CLASS_FP_UNNORMALIZED),
                      classes)

    def test_size_difference_is_still_a_mismatch(self):
        report = dr.compare_memory(
            [CHECK_SUM_RTL], [CHECK_SUM_CSHARP, 0], 10, fp_tolerance=1e-8)
        self.assertEqual(report["mismatches"], 1)
        self.assertFalse(report["sizeMatch"])


class CompareOutputTextTests(unittest.TestCase):
    def test_floating_tokens_are_tolerated_but_text_is_not(self):
        rtl = ("N1 FLOATING POINT   -1.1332394370E+00\n"
               "OPERATIONS N1..N8    15869\n")
        csharp = ("N1 FLOATING POINT   -1.1332394368E+00\n"
                  "OPERATIONS N1..N8    15869\n")
        report = fpt.compare_output_text(rtl, csharp, 1e-8)
        self.assertTrue(report["withinTolerance"])
        self.assertEqual(report["toleratedCount"], 1)
        self.assertLess(report["maxRelativeError"], 1e-8)

    def test_non_numeric_text_must_match(self):
        rtl = "N1 FLOATING POINT   -1.1332394370E+00\n"
        csharp = "N1 FLOATING POIN    -1.1332394368E+00\n"
        report = fpt.compare_output_text(rtl, csharp, 1e-8)
        self.assertFalse(report["withinTolerance"])
        self.assertEqual(report["firstDifference"]["kind"], "text")

    def test_integer_tokens_must_match(self):
        rtl = "OPERATIONS N1..N8    15869\n"
        csharp = "OPERATIONS N1..N8    15870\n"
        report = fpt.compare_output_text(rtl, csharp, 1e-8)
        self.assertFalse(report["withinTolerance"])
        self.assertEqual(report["firstDifference"]["kind"], "integer")

    def test_numeric_outside_tolerance_fails(self):
        rtl = "N1 FLOATING POINT   -1.1332400000E+00\n"
        csharp = "N1 FLOATING POINT   -1.1332394368E+00\n"
        report = fpt.compare_output_text(rtl, csharp, 1e-8)
        self.assertFalse(report["withinTolerance"])
        self.assertEqual(report["firstDifference"]["kind"], "numeric")


class ArgumentTests(unittest.TestCase):
    def test_default_is_bit_exact(self):
        args = dr.parse_args(["--list"])
        self.assertEqual(args.fp_tolerance, 0.0)

    def test_positive_tolerance_is_accepted(self):
        args = dr.parse_args(["--list", "--fp-tolerance", "1e-8"])
        self.assertEqual(args.fp_tolerance, 1e-8)

    def test_negative_and_non_finite_tolerances_are_rejected(self):
        for value in ("-1e-8", "nan", "inf", "1.0"):
            with self.assertRaises(SystemExit, msg=value):
                dr.parse_args(["--list", "--fp-tolerance", value])


def run_hybrid_job(filter_name: str, *extra: str) -> tuple[int, dict, str]:
    """Run one job through the hybrid executable and return its record."""
    with tempfile.TemporaryDirectory(prefix="dub_fptol_") as temp:
        out_root = Path(temp) / "out"
        command = [
            "--hybrid-exe", str(HYBRID_EXE),
            "--only", filter_name,
            "--out-root", str(out_root),
            "--sim-timeout", "1200",
            *extra,
        ]
        captured = io.StringIO()
        with contextlib.redirect_stdout(captured), \
                contextlib.redirect_stderr(captured):
            code = dr.main(command)
        runs = [path for path in out_root.iterdir() if path.is_dir()]
        if not runs:
            raise AssertionError(
                f"no run directory; output was:\n{captured.getvalue()}")
        summary = json.loads(
            (runs[0] / "summary.json").read_text(encoding="utf-8"))
        return code, summary["jobs"][0], captured.getvalue()


@unittest.skipUnless(SLOW_RUN_READY, SLOW_RUN_REASON)
class WhetstoneToleranceTests(unittest.TestCase):
    def test_whetstone_reports_within_tolerance(self):
        code, record, output = run_hybrid_job(
            "whetstone-baseline", "--fp-tolerance", "1e-8")
        self.assertEqual(code, 0, output)
        self.assertEqual(record["status"],
                         dr.STATUS_WITHIN_TOLERANCE, record.get("reason"))
        self.assertNotEqual(record["status"], dr.STATUS_PASS)
        self.assertTrue(record["checks"]["state"])
        self.assertTrue(record["checks"]["stop"])
        tolerance = record["fpTolerance"]
        self.assertGreater(tolerance["memoryWordsTolerated"], 0)
        self.assertGreater(tolerance["outputTokensTolerated"], 0)
        self.assertLessEqual(tolerance["maxRelativeError"], 1e-8)
        self.assertTrue(record["memory"]["tolerated"])
        self.assertTrue(record["output"]["tolerance"]["tolerated"])


@unittest.skipUnless(SLOW_RUN_READY, SLOW_RUN_REASON)
class IntegerJobBitExactTests(unittest.TestCase):
    def assert_bit_exact(self, record: dict, output: str) -> None:
        self.assertEqual(record["status"], dr.STATUS_PASS,
                         record.get("reason") or output)
        self.assertEqual(record["memory"]["mismatches"], 0)
        self.assertEqual(record["memory"]["toleratedCount"], 0)
        self.assertTrue(record["output"]["match"])

    def test_assem_stays_bit_exact_without_flag(self):
        code, record, output = run_hybrid_job("assem")
        self.assertEqual(code, 0, output)
        self.assert_bit_exact(record, output)

    def test_assem_stays_bit_exact_with_flag(self):
        code, record, output = run_hybrid_job(
            "assem", "--fp-tolerance", "1e-8")
        self.assertEqual(code, 0, output)
        self.assert_bit_exact(record, output)


if __name__ == "__main__":
    unittest.main()
