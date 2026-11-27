"""Targeted vectors for the additive .dub verification classifier.

Run only this file:
    python -B -X utf8 tests/test_dub_verified_matrix.py -v
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "tools"))
import dub_suite as DS  # noqa: E402
import block_suite as BS  # noqa: E402

HELLO = SIM / "dubs" / "hello.dub"
MANIFEST = DS.builtin_manifest()
TARGET = DS.resolve_target(HELLO, MANIFEST)
if "BESM6_FIXTURES_ROOT" in os.environ:
    root = Path(os.environ["BESM6_FIXTURES_ROOT"]) / "csharp-hello"
    TARGET = {**TARGET, "reference": str(root / "reference.json"),
              "fixture": str(root / "fixture.json")}
ORACLE_AVAILABLE = DS._oracle_path(TARGET["reference"]).exists()
EXPECTED = DS.expected_from_target(TARGET) if ORACLE_AVAILABLE else None


@unittest.skipUnless(ORACLE_AVAILABLE or "BESM6_FIXTURES_ROOT" in os.environ,
                     "C# hello fixture not installed; see docs/monsys-bootstrap.md")
class DubVerifiedMatrixTests(unittest.TestCase):
    def setUp(self):
        self.base = DS.make_functional_snapshot(HELLO, max_halves=50_000)
        self.assertEqual(self.base["output"], "HI\n")
        self.assertTrue(self.base["halted"])

    def evaluate(self, replay=(), **overrides):
        snapshot = dict(self.base)
        snapshot.update(overrides)
        return DS.evaluate_snapshot(snapshot, TARGET, replay)

    # ── positive vectors ─────────────────────────────────────────────────────

    def test_functional_hello_is_verified_with_stable_replay(self):
        replays = [DS.make_functional_snapshot(HELLO, max_halves=50_000)
                   for _ in range(1)]
        result = DS.evaluate_snapshot(self.base, TARGET, replays)
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["scope"], DS.SCOPE_CSHARP)
        self.assertEqual(result["boundary"], "stop_after_output_flush_v1")
        self.assertEqual(result["replay_count"], 2)
        self.assertEqual(result["evidence"]["output"], "HI\n")
        self.assertEqual(result["evidence"]["source_sha256"],
                         EXPECTED["source_sha256"])
        self.assertEqual(result["evidence"]["words_sha256"],
                         EXPECTED["words_sha256"])
        self.assertEqual(result["evidence"]["memory_sha256"],
                         EXPECTED["memory_sha256"])
        self.assertEqual(result["unhandled"], [])
        self.assertEqual(result["unverified_reason"], [])
        # ChipCPU has no R/ApplyC cells; they are declared, never invented.
        self.assertIn("r", result["unmapped_fields"])
        self.assertIn("applyC", result["unmapped_fields"])
        self.assertIn("k", result["compared_fields"])
        self.assertIn("h", result["compared_fields"])

    def test_block_hello_matches_full_csharp_register_vector(self):
        replays = [BS.make_block_snapshot(HELLO, 50_000, True)]
        first = BS.make_block_snapshot(HELLO, 50_000, True)
        result = DS.evaluate_snapshot(first, TARGET, replays)
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["scope"], DS.SCOPE_CSHARP)
        self.assertEqual(set(result["compared_fields"]), set(DS.STATE_FIELDS))
        self.assertEqual(result["unmapped_fields"], [])
        self.assertEqual(first["state"]["r"], 4)
        self.assertEqual(first["state"]["h"], 1)

    # ── negative vectors: STOP is never sufficient ───────────────────────────

    def test_wrong_output_stays_unverified(self):
        result = self.evaluate(output="HI\r\n")
        self.assertEqual(result["status"], "unverified")
        self.assertIn("output_mismatch", result["unverified_reason"])

    def test_unhandled_service_stays_unverified_even_with_stop(self):
        result = self.evaluate(unhandled=["*70 drum unit 0"])
        self.assertEqual(result["status"], "unverified")
        self.assertIn("unhandled", result["unverified_reason"])

    def test_source_hash_mismatch_fails_closed(self):
        result = self.evaluate(source_sha256="0" * 64)
        self.assertEqual(result["status"], "unverified")
        self.assertIn("source_sha256_mismatch", result["unverified_reason"])

    def test_words_hash_mismatch_fails_closed(self):
        result = self.evaluate(words_sha256="0" * 64)
        self.assertEqual(result["status"], "unverified")
        self.assertIn("words_sha256_mismatch", result["unverified_reason"])

    def test_memory_digest_mismatch_fails_closed(self):
        result = self.evaluate(memory_sha256="0" * 64)
        self.assertEqual(result["status"], "unverified")
        self.assertIn("memory_sha256_mismatch", result["unverified_reason"])

    def test_media_digest_mismatch_fails_closed(self):
        result = self.evaluate(media_digest="0" * 64)
        self.assertEqual(result["status"], "unverified")
        self.assertIn("media_digest_mismatch", result["unverified_reason"])

    def test_register_mismatch_fails_closed(self):
        state = dict(self.base["state"])
        state["m"] = list(state["m"])
        state["m"][14] = 0
        result = self.evaluate(state=state)
        self.assertEqual(result["status"], "unverified")
        self.assertIn("state_digest_mismatch", result["unverified_reason"])

    def test_not_halted_and_execution_error_are_unverified(self):
        stopped = self.evaluate(halted=False, timeout=True)
        self.assertEqual(stopped["status"], "unverified")
        self.assertIn("not_halted", stopped["unverified_reason"])
        failed = self.evaluate(error="ValueError: bad", halted=False)
        self.assertEqual(failed["status"], "unverified")
        self.assertIn("execution_error", failed["unverified_reason"])

    def test_replay_divergence_is_unverified(self):
        divergent = dict(self.base)
        divergent["output"] = ""
        result = self.evaluate([divergent])
        self.assertEqual(result["status"], "unverified")
        self.assertIn("replay_divergence", result["unverified_reason"])

    def test_bad_oracle_fails_closed(self):
        snapshot = dict(self.base)
        result = DS.evaluate_snapshot(
            snapshot,
            {"scope": DS.SCOPE_CSHARP,
             "reference": "reports/does-not-exist/reference.json"},
        )
        self.assertEqual(result["status"], "unverified")
        self.assertTrue(any(reason.startswith("reference_error:")
                            for reason in result["unverified_reason"]))

    # ── scope / regression vectors ───────────────────────────────────────────

    def test_stale_golden_leading_newline_is_not_truth(self):
        self.assertEqual(BS.GOLDEN["hello.dub"], "\nHI\n")
        result = self.evaluate(output=BS.GOLDEN["hello.dub"])
        self.assertNotEqual(result["status"], "verified")
        self.assertIn("output_mismatch", result["unverified_reason"])

    def test_sibling_regression_and_timeout_scopes(self):
        sibling = DS.classify_verification(
            SIM / "dubs" / "transport_tape-source.dub",
            {**self.base, "load_kind": "compiled-sibling:transport_tape.dub"},
            MANIFEST,
        )
        self.assertEqual(sibling["scope"], DS.SCOPE_SIBLING)
        self.assertNotEqual(sibling["status"], "verified")

        golden = DS.classify_verification(
            SIM / "examples" / "assem.dub",
            {**self.base, "load_kind": "raw-words"}, MANIFEST)
        self.assertEqual(golden["scope"], DS.SCOPE_REGRESSION)
        self.assertNotEqual(golden["status"], "verified")

        timeout = DS.classify_verification(
            SIM / "examples" / "topc.dub",
            {**self.base, "halted": False, "timeout": True}, MANIFEST)
        self.assertEqual(timeout["scope"], DS.SCOPE_TIMEOUT)
        self.assertNotEqual(timeout["status"], "verified")

    def test_verified_never_exceeds_executed(self):
        records = [
            {"executed": True, "verification": {"status": "verified"}},
            {"executed": False, "verification": {"status": "verified"}},
            {"executed": True, "verification": {"status": "unverified"}},
        ]
        summary = DS.verification_summary(records)
        self.assertEqual(summary["verified"], 1)
        self.assertLessEqual(summary["verified"],
                             sum(r["executed"] for r in records))
        self.assertEqual(summary["statuses"]["verified"], 2)

    def test_additive_cli_flags_and_json_key(self):
        self.assertTrue(DS.verification_disabled()["enabled"] is False)
        self.assertEqual(DS.verification_disabled()["status"], "not_requested")
        self.assertTrue(DS.BOUNDARY == BS.BOUNDARY == "stop_after_output_flush_v1")
        for module in (DS, BS):
            source = Path(module.__file__).read_text(encoding="utf-8")
            for flag in ("--verify", "--manifest", "--replay", "--fail-unverified"):
                self.assertIn(flag, source)
            self.assertIn('"verification"', source)

    def test_custom_manifest_can_check_explicit_expected_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest_path = Path(tmp) / "manifest.json"
            manifest_path.write_text(json.dumps({
                "schema": "besm6-dub-verification-manifest-v1",
                "boundary": DS.BOUNDARY,
                "targets": {
                    "dubs/hello.dub": {
                        "scope": DS.SCOPE_CSHARP,
                        "source_sha256": self.base["source_sha256"],
                        "words_sha256": self.base["words_sha256"],
                        "output": "HI\n",
                        "memory_sha256": self.base["memory_sha256"],
                        "media_digest": self.base["media_digest"],
                        "state": EXPECTED["state"],
                    },
                },
            }), encoding="utf-8")
            manifest = DS.load_manifest(manifest_path)
            result = DS.classify_verification(HELLO, self.base, manifest)
            self.assertEqual(result["status"], "verified")
            self.assertNotIn("reference_error", result["unverified_reason"])
            # Source identity is still derived from the file bytes, not copied
            # from the snapshot at run time.
            self.assertEqual(
                hashlib.sha256(HELLO.read_bytes()).hexdigest(),
                self.base["source_sha256"],
            )


if __name__ == "__main__":
    unittest.main()
