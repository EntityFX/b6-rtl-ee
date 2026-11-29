"""Gate-level OS boot evidence-bundle validator.

No real bundle exists today.  These tests only prove that the validator refuses
incomplete/host-substituted bundles and that even a syntactically complete
bundle stays ``verified=false`` unless every evidence flag is truly present.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SIM = Path(__file__).resolve().parents[1]
TOOLS = SIM / "tools"
sys.path.insert(0, str(TOOLS))

import gate_boot_evidence as G  # noqa: E402


def _sha(label: str) -> str:
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def _media() -> list[dict]:
    return [
        {"kind": "Disk", "unit": 24, "sha256": _sha("monsys-disk")},
        {"kind": "Drum", "unit": 1, "sha256": _sha("staged-job-drum")},
    ]


def _bundle() -> dict:
    """A fully populated *synthetic* bundle; it is not real boot evidence."""

    return {
        "schema": G.SCHEMA,
        "netlist": {
            "format": "besm6-gate-machine-netlist-v3",
            "schema": "besm6-gate-machine-netlist-v3",
            "exported": {
                "binary": {"sha256": _sha("gate-binary")},
                "manifest": {"sha256": _sha("gate-manifest")},
            },
        },
        "sourceImage": {
            "sha256": _sha("source-image"),
            "provenance": "csharp-export",
            "role": "source-only",
        },
        "initial": {
            "registers": {
                "a": 0, "y": 0, "k": 1032, "r": 0, "c": 0,
                "h": False, "applyC": False, "m": [0] * 16,
            },
            "memory": {
                "sha256": _sha("initial-memory"),
                "words": 32768,
                "format": "word48-be6",
            },
            "media": _media(),
            "dataAcquisition": "csharp-load-time-export",
        },
        "execution": {
            "runner": "gate-cpu",
            "guestExecutor": "guest-os-handler",
            "hostSubstitution": False,
            "coldStart": {"performed": True, "entryAddress": 1032},
            "extracodeHandoff": {
                "performed": True,
                "handler": "guest-os-handler",
                "vectors": ["0x140", "0x141", "0x170", "0x171"],
            },
        },
        "boot": {
            "tapePrefixOnly": False,
            "bootRoute": "cold-start-fixture",
            "monsys": {
                "reproduced": True,
                "checkpointCount": 1337,
                "checkpointsMatched": 1337,
                "checkpointSha256": _sha("gate-checkpoints"),
                "reference": "external-csharp-oracle",
            },
        },
        "task": {
            "name": "Dhrystone",
            "executed": True,
            "executedBy": "gate-cpu",
            "completed": True,
            "output": {
                "sha256": _sha("dhrystone-output"),
                "verified": True,
                "reference": "external-csharp-oracle",
            },
            "mediaAfter": {
                "sha256": _sha("media-after-task"),
                "verified": True,
                "matchesExpected": True,
                "media": _media(),
            },
            "healthAfter": {
                "working": True,
                "check": "second task starts after clean re-entry",
            },
        },
        "verified": True,
        "hardwareOsBootProven": True,
        "timingStatus": "unknown",
    }


def _set(bundle: dict, path: str, value) -> None:
    parts = path.split(".")
    current = bundle
    for part in parts[:-1]:
        current = current[part]
    current[parts[-1]] = value


def _codes(result: G.ValidationResult) -> set[str]:
    return {issue.code for issue in result.errors}


class GateBootEvidenceTests(unittest.TestCase):
    def test_incomplete_bundle_is_rejected_with_conservative_defaults(self):
        bundle = _bundle()
        del bundle["initial"]["memory"]
        del bundle["boot"]["monsys"]

        result = G.validate_bundle(bundle)

        self.assertFalse(result.ok)
        self.assertEqual(result.status, "rejected")
        self.assertFalse(result.verified)
        self.assertFalse(result.hardwareOsBootProven)
        self.assertEqual(result.timingStatus, "unknown")
        self.assertIn("MISSING_FIELD", _codes(result))
        self.assertIn("CLAIM_WITHOUT_EVIDENCE", _codes(result))
        paths = {issue.path for issue in result.errors}
        self.assertIn("initial.memory.sha256", paths)
        self.assertIn("boot.monsys.reproduced", paths)

    def test_host_substituted_bundle_is_rejected_even_with_true_claims(self):
        bundle = _bundle()
        _set(bundle, "execution.runner", "python-service")
        _set(bundle, "execution.guestExecutor", "csharp-service")
        _set(bundle, "execution.hostSubstitution", True)
        _set(bundle, "execution.extracodeHandoff.handler", "python-service")
        _set(bundle, "task.executedBy", "csharp-service")
        _set(bundle, "task.hostSubstituted", True)
        bundle["execution"]["diagnosticLayers"] = [
            {"name": "GateDeviceBridge", "role": "gate-executor", "usedForProof": True},
        ]

        result = G.validate_bundle(bundle)

        self.assertEqual(result.status, "rejected")
        self.assertFalse(result.verified)
        self.assertFalse(result.hardwareOsBootProven)
        codes = _codes(result)
        self.assertIn("HOST_SUBSTITUTION", codes)
        self.assertIn("DIAGNOSTIC_AS_PROOF", codes)
        self.assertIn("CLAIM_WITHOUT_EVIDENCE", codes)

    def test_diagnostic_layers_are_not_counted_as_gate_proof(self):
        bundle = _bundle()
        bundle["execution"]["diagnosticLayers"] = [
            {"name": "GateDeviceBridge", "role": "diagnostic-only", "usedForProof": False},
            {"name": "GateSoftwareMemory", "role": "diagnostic-only", "usedForProof": False},
        ]
        accepted = G.validate_bundle(bundle)
        self.assertTrue(accepted.ok)
        self.assertEqual(accepted.status, "verified")

        bundle["execution"]["diagnosticLayers"][0]["usedForProof"] = True
        rejected = G.validate_bundle(bundle)
        self.assertEqual(rejected.status, "rejected")
        self.assertIn("DIAGNOSTIC_AS_PROOF", _codes(rejected))
        self.assertFalse(rejected.verified)

    def test_syntactically_complete_bundle_without_true_flags_is_not_verified(self):
        bundle = _bundle()
        _set(bundle, "verified", False)
        _set(bundle, "hardwareOsBootProven", False)
        for path in G.EVIDENCE_FLAGS:
            _set(bundle, path, False)

        result = G.validate_bundle(bundle)

        self.assertTrue(result.ok, [issue.as_dict() for issue in result.errors])
        self.assertEqual(result.status, "executed-not-verified")
        self.assertFalse(result.evidenceComplete)
        self.assertFalse(result.verified)
        self.assertFalse(result.hardwareOsBootProven)
        self.assertEqual(result.timingStatus, "unknown")
        self.assertEqual(result.errors, ())

    def test_all_evidence_flags_and_true_claims_are_required_for_verified(self):
        bundle = _bundle()
        for path in G.EVIDENCE_FLAGS:
            _set(bundle, path, False)
        _set(bundle, "verified", True)
        _set(bundle, "hardwareOsBootProven", True)
        self.assertFalse(G.validate_bundle(bundle).verified)

        for path in G.EVIDENCE_FLAGS:
            _set(bundle, path, True)
        result = G.validate_bundle(bundle)
        self.assertTrue(result.ok)
        self.assertTrue(result.evidenceComplete)
        self.assertEqual(result.status, "verified")
        self.assertTrue(result.verified)
        self.assertTrue(result.hardwareOsBootProven)

    def test_tape_prefix_execution_is_not_boot_proof(self):
        bundle = _bundle()
        _set(bundle, "boot.tapePrefixOnly", True)
        _set(bundle, "boot.bootRoute", "tape-prefix")

        result = G.validate_bundle(bundle)

        self.assertEqual(result.status, "rejected")
        self.assertIn("TAPE_PREFIX_ONLY", _codes(result))
        self.assertFalse(result.verified)

    def test_hashes_checkpoint_parity_and_timing_claims_are_guarded(self):
        bundle = _bundle()
        _set(bundle, "netlist.exported.binary.sha256", "not-a-sha")
        _set(bundle, "boot.monsys.checkpointsMatched", 1336)
        self.assertEqual(
            _codes(G.validate_bundle(bundle)),
            {"BAD_SHA256", "CHECKPOINT_MISMATCH", "CLAIM_WITHOUT_EVIDENCE"},
        )

        bundle = _bundle()
        _set(bundle, "timingStatus", "verified")
        result = G.validate_bundle(bundle)
        self.assertEqual(result.timingStatus, "verified")
        self.assertIn("TIMING_UNPROVEN", _codes(result))
        self.assertFalse(result.verified)

        bundle["timingEvidence"] = {
            "primaryDatasheetsVerified": True,
            "closed": True,
        }
        self.assertTrue(G.validate_bundle(bundle).verified)

    def test_defaults_and_contract_are_explicit(self):
        result = G.validate_bundle({})
        self.assertEqual(result.status, "rejected")
        self.assertFalse(result.verified)
        self.assertFalse(result.hardwareOsBootProven)
        self.assertEqual(result.timingStatus, "unknown")
        self.assertIn("SCHEMA_UNSUPPORTED", _codes(result))
        self.assertEqual(
            G.default_bundle(),
            {
                "schema": G.SCHEMA,
                "verified": False,
                "hardwareOsBootProven": False,
                "timingStatus": "unknown",
            },
        )
        description = G.contract()
        self.assertEqual(description["schema"], G.SCHEMA)
        self.assertEqual(description["evidenceFlags"], list(G.EVIDENCE_FLAGS))
        self.assertEqual(description["defaults"]["verified"], False)
        self.assertIn("HOST_SUBSTITUTION", description["errorCodes"])

    def test_cli_rejects_incomplete_bundle_and_exposes_contract(self):
        contract_run = subprocess.run(
            [sys.executable, "-X", "utf8", str(TOOLS / "gate_boot_evidence.py"),
             "--contract"],
            capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
        self.assertEqual(contract_run.returncode, 0, contract_run.stderr)
        self.assertEqual(json.loads(contract_run.stdout)["schema"], G.SCHEMA)

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bundle.json"
            bundle = _bundle()
            del bundle["task"]
            path.write_text(json.dumps(bundle), encoding="utf-8")
            rejected = subprocess.run(
                [sys.executable, "-X", "utf8", str(TOOLS / "gate_boot_evidence.py"),
                 str(path)],
                capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(rejected.returncode, 2, rejected.stdout)
            report = json.loads(rejected.stdout)
            self.assertEqual(report["status"], "rejected")
            self.assertFalse(report["verified"])


if __name__ == "__main__":
    unittest.main()
