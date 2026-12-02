"""Tests for the M0 lockstep comparison skeleton.

The test uses the existing core's output shape (flat ``m_flat_o``, ``k_o``,
...) for both sides.  It proves that an identical state compares clean, a
deliberately corrupted state is rejected, and the CLI reports PASS/FAIL.
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))

import pipeline_lockstep_compare as plc  # noqa: E402


def core_state(retired: int = 123) -> dict:
    """A plausible besm6_core output image (not a simulation run)."""
    m_flat = 0
    for index in range(1, 16):
        m_flat |= (0x100 + index) << ((index - 1) * 15)
    return {
        "retired_o": retired,
        "k_o": 0o2010,
        "h_o": 1,
        "a_o": 0x123456789ABC,
        "y_o": 0x0FEDCBA98765,
        "r_o": 0b101010,
        "c_o": 0x1234,
        "c_active_o": 1,
        "m_flat_o": m_flat,
        "trap_latched": 0,
        "unsupported_latched": 0,
        "halted": 0,
    }


class SnapshotTests(unittest.TestCase):
    def test_self_comparison_accepts_identical_state(self) -> None:
        golden = core_state()
        candidate = dict(golden)
        self.assertEqual(plc.diff_snapshots(golden, candidate), [])
        self.assertEqual(plc.compare_core_state(golden, candidate), [])

        snap = plc.CoreSnapshot.from_mapping(golden)
        self.assertEqual(snap.m[0], 0)
        for index in range(1, 16):
            self.assertEqual(snap.m[index], 0x100 + index)

        comparator = plc.LockstepComparator()
        self.assertTrue(comparator.observe(golden, candidate))
        self.assertEqual(comparator.compared, 1)
        self.assertEqual(comparator.last_retired, 123)

    def test_corrupted_state_is_rejected(self) -> None:
        golden = core_state()
        candidate = dict(golden)
        candidate["a_o"] = 0
        candidate["m_flat_o"] = golden["m_flat_o"] ^ (0x1F << (4 * 15))
        diffs = plc.diff_snapshots(golden, candidate)
        self.assertTrue(any(diff.startswith("a:") for diff in diffs))
        self.assertTrue(any(diff.startswith("M5:") for diff in diffs))

        comparator = plc.LockstepComparator()
        with self.assertRaises(plc.LockstepMismatch):
            comparator.observe(golden, candidate)

    def test_retired_index_must_match(self) -> None:
        golden = core_state(retired=10)
        candidate = core_state(retired=11)
        with self.assertRaises(plc.LockstepMismatch):
            plc.LockstepComparator().observe(golden, candidate)

    def test_comparator_waits_for_slower_candidate(self) -> None:
        comparator = plc.LockstepComparator()
        self.assertFalse(
            comparator.observe(core_state(retired=5),
                               core_state(retired=4))
        )
        self.assertTrue(
            comparator.observe(core_state(retired=4),
                               core_state(retired=4))
        )
        self.assertEqual(comparator.compared, 1)

    def test_memory_trace_compares_in_commit_order(self) -> None:
        writes = [
            {"retired": 1, "addr": 0o100, "data": 0x1111},
            {"retired": 2, "addr": 0o101, "data": 0x2222},
        ]
        self.assertEqual(plc.diff_memory_traces(writes, list(writes)), [])

        swapped = [writes[1], writes[0]]
        self.assertTrue(plc.diff_memory_traces(writes, swapped))

        changed = [dict(writes[0]), dict(writes[1])]
        changed[1]["data"] = 0x3333
        self.assertTrue(plc.diff_memory_traces(writes, changed))


class CliTests(unittest.TestCase):
    def test_cli_pass_and_fail(self) -> None:
        tool = TOOLS / "pipeline_lockstep_compare.py"
        with tempfile.TemporaryDirectory(prefix="besm6_lockstep_") as tmp:
            tmp_path = Path(tmp)
            golden = core_state(retired=7)
            candidate = core_state(retired=7)
            g_path = tmp_path / "golden.json"
            c_path = tmp_path / "candidate.json"
            g_path.write_text(json.dumps(golden), encoding="utf-8")
            c_path.write_text(json.dumps(candidate), encoding="utf-8")

            base = [sys.executable, str(tool),
                    "--golden", str(g_path), "--candidate", str(c_path)]
            ok = subprocess.run(base, cwd=ROOT, capture_output=True,
                                text=True, timeout=15)
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            self.assertIn("PIPELINE_LOCKSTEP PASS", ok.stdout)

            candidate["k_o"] = 0
            c_path.write_text(json.dumps(candidate), encoding="utf-8")
            bad = subprocess.run(base, cwd=ROOT, capture_output=True,
                                 text=True, timeout=15)
            self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
            self.assertIn("PIPELINE_LOCKSTEP FAIL", bad.stdout)
            self.assertIn("k:", bad.stdout)


if __name__ == "__main__":
    unittest.main()
