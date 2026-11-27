"""Tests for the protection equivalence harness (test-only code)."""
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from address_unit import IntCell  # noqa: E402
from protection_equivalence import (  # noqa: E402
    COVERAGE_KEYS, EquivalenceCase, ProtectionEquivalence, RegisterState,
)
from register_map import RegisterBank  # noqa: E402


class EquivalenceRunTests(unittest.TestCase):
    def setUp(self):
        self.equivalence = ProtectionEquivalence()

    def test_directed_and_random_streams_have_no_mismatches(self):
        report = self.equivalence.run()
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["mismatch_count"], 0)
        self.assertGreater(report["cases"], 200)
        self.assertGreater(report["compared"], report["cases"] * 10)
        self.assertEqual(report["timing_status"], "unknown")
        self.assertEqual(report["bank_source"], "private_test_harness")
        self.assertIn("not hardware state", report["bank_state"])
        for key in COVERAGE_KEYS:
            self.assertGreater(report["coverage"][key], 0, key)
        self.assertTrue(any("mode 0 (mathematical)" in item
                            for item in report["assumptions"]))
        self.assertTrue(any("panel register" in item
                            for item in report["unmodelled"]))
        self.assertTrue(any("device I/O" in item
                            for item in report["unmodelled"]))
        self.assertTrue(any("guest interrupt handler" in item
                            for item in report["unmodelled"]))
        self.assertIn("guest handler execution", report["unsupported"])

    def test_pseudorandom_stream_is_deterministic_and_seed_sensitive(self):
        first = ProtectionEquivalence()
        second = ProtectionEquivalence()
        self.assertEqual(first.build_random_cases(24),
                         second.build_random_cases(24))
        self.assertNotEqual(first.build_random_cases(24, seed=1),
                            first.build_random_cases(24, seed=2))
        cases = first.build_directed_cases()[:12] + first.build_random_cases(24)
        left = first.run(cases)
        right = second.run(cases)
        self.assertEqual(left["cases"], right["cases"])
        self.assertEqual(left["compared"], right["compared"])
        self.assertEqual(left["mismatches"], [])
        self.assertEqual(right["mismatches"], [])

    def test_zero_operand_and_address_zero_boundary(self):
        cases = [case for case in self.equivalence.build_directed_cases()
                 if case.name.startswith(("zero_operand",
                                          "operand_boundary_0000",
                                          "instruction_boundary_0000"))]
        report = self.equivalence.run(cases)
        self.assertEqual(report["mismatches"], [])
        self.assertGreaterEqual(report["coverage"]["zero_operand"], 2)

    def test_m17_flags_and_supervisor_addresses_one_to_seven(self):
        cases = [case for case in self.equivalence.build_directed_cases()
                 if "m17" in case.name or "supervisor_address" in case.name]
        report = self.equivalence.run(cases)
        self.assertEqual(report["mismatches"], [])
        coverage = report["coverage"]
        self.assertGreater(coverage["assignment_blocked"], 0)
        self.assertGreater(coverage["protection_blocked"], 0)
        self.assertGreater(coverage["operand_panel_register"], 0)
        self.assertGreater(coverage["instruction_panel_register"], 0)
        self.assertGreater(coverage["supervisor_panel_exemption"], 0)
        self.assertGreater(coverage["supervisor_addresses_1_7"], 0)

    def test_privilege_cause_vector_return_and_flags(self):
        cases = [case for case in self.equivalence.build_directed_cases()
                 if case.name.startswith("privilege")]
        report = self.equivalence.run(cases)
        self.assertEqual(report["mismatches"], [])
        self.assertGreater(report["coverage"]["privilege_denied"], 0)
        self.assertGreater(report["coverage"]["privilege_cause"], 0)


class BankRestorationTests(unittest.TestCase):
    def test_supplied_bank_is_snapshotted_and_restored(self):
        bank = RegisterBank(IntCell)
        bank.register("RZ").clock(0xA5A5A5A5)
        for page in range(32):
            bank.register("RP", page).clock((page * 3 + 5) % 32)
        bank.register("M17").clock(0x0321)
        bank.register("K").clock(0o1777)
        bank.register("H").clock(1)
        bank.register("GRP").clock(0x1234)
        before = bank.snapshot()

        harness = ProtectionEquivalence(bank=bank)
        self.assertEqual(bank.snapshot(), before,
                         "construction must not leave PageMap defaults")
        self.assertIs(harness.protection.registers, bank)
        self.assertIs(harness.memory.registers, bank)

        report = harness.run()
        self.assertEqual(bank.snapshot(), before)
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["bank_source"], "caller_supplied")
        self.assertEqual(len(report["restore_checks"]), 2)
        for record in report["restore_checks"]:
            self.assertTrue(record["ok"], record)
            self.assertEqual(record["differences"], [])
        self.assertEqual(report["restores_verified"], 2)

    def test_private_bank_is_declared_as_test_harness(self):
        harness = ProtectionEquivalence()
        report = harness.run(harness.build_directed_cases()[:4])
        self.assertEqual(report["bank_source"], "private_test_harness")
        self.assertIn("test harness container only", report["bank_state"])
        self.assertEqual(report["restore_checks"], [])
        self.assertEqual(report["mismatches"], [])


class ResetTests(unittest.TestCase):
    def test_reset_clears_observations_without_mutating_cells(self):
        harness = ProtectionEquivalence()
        cases = harness.build_directed_cases()[:24]
        first = harness.run(cases)
        cells_after_run = harness.bank.snapshot()

        self.assertIs(harness.reset(), harness)
        cleared = harness.report()
        self.assertEqual(cleared["cases"], 0)
        self.assertEqual(cleared["compared"], 0)
        self.assertEqual(cleared["mismatches"], [])
        self.assertEqual(harness.protection.report()["checked"], 0)
        self.assertEqual(harness.bank.snapshot(), cells_after_run)

        second = harness.run(cases)
        self.assertEqual(second["cases"], first["cases"])
        self.assertEqual(second["compared"], first["compared"])
        self.assertEqual(second["mismatches"], [])
        self.assertEqual(harness.protection.report()["checked"],
                         second["cases"])


class MismatchReportingTests(unittest.TestCase):
    def test_disagreement_is_recorded_and_bank_is_still_restored(self):
        bank = RegisterBank(IntCell)
        before = bank.snapshot()
        harness = ProtectionEquivalence(bank=bank)
        case = EquivalenceCase(
            name="injected_oracle_disagreement", kind="operand", address=5,
            state=replace(RegisterState(), rz=1), supervisor=False)
        original = harness._operand_expectation

        def broken_expectation(requested):
            expected = original(requested)
            expected["cause"] = 0x123
            return expected

        with patch.object(harness, "_operand_expectation", broken_expectation):
            report = harness.run([case])

        self.assertEqual(bank.snapshot(), before)
        self.assertEqual(report["cases"], 1)
        self.assertGreater(report["mismatch_count"], 0)
        self.assertEqual(report["mismatch_count"], len(report["mismatches"]))
        cause_records = [record for record in report["mismatches"]
                         if record["field"] == "cause"]
        self.assertEqual(len(cause_records), 1)
        self.assertEqual(cause_records[0]["case"],
                         "injected_oracle_disagreement")
        self.assertEqual(cause_records[0]["kind"], "operand")
        self.assertEqual(cause_records[0]["expected"], 0x123)
        self.assertEqual(cause_records[0]["observed"], 0x80000)
        self.assertEqual(cause_records[0]["address"], 5)

    def test_reset_clears_recorded_mismatches(self):
        harness = ProtectionEquivalence()
        case = EquivalenceCase(name="injected", kind="operand", address=5,
                               state=RegisterState(), supervisor=False)
        original = harness._operand_expectation

        def broken_expectation(requested):
            expected = original(requested)
            expected["allowed"] = False
            return expected

        with patch.object(harness, "_operand_expectation", broken_expectation):
            harness.run([case])
        self.assertGreater(harness.report()["mismatch_count"], 0)
        harness.reset()
        self.assertEqual(harness.report()["mismatches"], [])


if __name__ == "__main__":
    unittest.main()
