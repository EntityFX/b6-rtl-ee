import json
from dataclasses import replace
from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
sys.path.insert(0, str(SIM / "tools"))

from instruction_event import register_bank  # noqa: E402
from instruction_event_equivalence import (  # noqa: E402
    DEFAULT_SCENARIOS, MASK48, SUPPORTED_OPS,
    InstructionEventEquivalence, encode_half,
)


class InstructionEventEquivalenceTests(unittest.TestCase):
    def test_directed_scenarios_match_serial_executor(self):
        harness = InstructionEventEquivalence()
        for scenario in DEFAULT_SCENARIOS:
            with self.subTest(label=scenario.label,
                              halfword=scenario.halfword):
                result = harness.check_scenario(scenario)
                self.assertEqual(result.mismatches, ())
                self.assertGreater(result.compared, 0)
                if scenario.label == "unsupported opcode":
                    self.assertFalse(result.supported)
                else:
                    self.assertTrue(result.supported)

        report = harness.report()
        self.assertEqual(report["mismatch_count"], 0)
        self.assertEqual(set(report["supported"]), set(SUPPORTED_OPS))
        self.assertEqual(report["unsupported"], ["uj"])
        self.assertEqual(report["timing_status"], "unknown")

    def test_decode_fields_and_effective_address(self):
        harness = InstructionEventEquivalence()
        result = harness.compare(
            encode_half("xta", 0o7000, 2), 1,
            state=((("C", 0), 0o5), (("ApplyC", 0), 1)))

        self.assertEqual(result.mismatches, ())
        fields = result.observed["event"]["fields"]
        self.assertEqual(fields["name"], "xta")
        self.assertEqual(fields["addr"], 0o7000)
        self.assertEqual(fields["reg"], 2)
        self.assertFalse(fields["is_long"])
        self.assertEqual(result.observed["event"]["ea"],
                         (0o7000 + 0o5) & 0x7FFF)

    def test_wrap_and_carry_use_the_serial_integer_alu(self):
        harness = InstructionEventEquivalence()

        add = harness.compare(
            encode_half("a+x", 0o10, 0), 1,
            state=((("A", 0), MASK48),))
        self.assertEqual(add.mismatches, ())
        self.assertEqual(add.observed["event"]["alu"]["result"], 0)
        self.assertEqual(add.observed["event"]["alu"]["carry"], 0)

        borrow = harness.compare(
            encode_half("a-x", 0o10, 0), 1)
        self.assertEqual(borrow.mismatches, ())
        self.assertEqual(borrow.observed["event"]["alu"]["result"], MASK48)
        self.assertEqual(borrow.observed["event"]["alu"]["carry"], 0)

        carry = harness.compare(
            encode_half("a-x", 0o10, 0), 3,
            state=((("A", 0), 5),))
        self.assertEqual(carry.mismatches, ())
        self.assertEqual(carry.observed["event"]["alu"]["result"], 2)
        self.assertEqual(carry.observed["event"]["alu"]["carry"], 1)

    def test_x_and_z_operands_are_unknown_not_zero(self):
        for level in ("X", "Z"):
            with self.subTest(level=level):
                harness = InstructionEventEquivalence()
                result = harness.compare(
                    encode_half("a+x", 0o20, 0), level,
                    state=((("A", 0), 5),))
                event = result.observed["event"]

                self.assertEqual(result.mismatches, ())
                self.assertIsNone(event["operand"])
                self.assertIsNone(event["alu"]["result"])
                self.assertIn("operand", event["unknown"])
                self.assertIn("alu_result", event["unknown"])
                self.assertEqual(event["writes"], [])
                self.assertIsNone(result.observed["serial"])

        harness = InstructionEventEquivalence()
        result = harness.compare(encode_half("xta", 0o20, 0), "Z")
        self.assertEqual(result.mismatches, ())
        self.assertEqual(result.observed["event"]["writes"], [])

    def test_unsupported_and_stack_pop_are_recorded_not_guessed(self):
        harness = InstructionEventEquivalence()

        result = harness.compare(encode_half("uj", 0o100, 1))
        self.assertFalse(result.supported)
        self.assertEqual(result.unsupported, ("uj",))
        self.assertEqual(result.mismatches, ())

        stack = harness.compare(
            encode_half("xta", 0, 15), 1,
            state=((("M15", 0), 0o100),))
        self.assertFalse(stack.supported)
        self.assertEqual(stack.unsupported, ("xta",))
        self.assertIn("stack", stack.detail)

        report = harness.report()
        self.assertIn("uj", report["unsupported"])
        self.assertIn("xta", report["unsupported"])

    def test_passed_bank_is_not_mutated(self):
        bank = register_bank()
        bank.clock({
            ("A", 0): 0o1234,
            ("K", 0): 0o100,
            ("H", 0): 1,
            ("M3", 0): 0o44,
            ("M15", 0): 0o55,
            ("C", 0): 0o6,
            ("ApplyC", 0): 1,
            ("R", 0): 0o3,
        })
        before = bank.snapshot()
        harness = InstructionEventEquivalence(bank)
        harness.run_scenarios()
        self.assertEqual(bank.snapshot(), before)

    def test_mismatch_record_is_explicit(self):
        harness = InstructionEventEquivalence()
        good = harness.serial_reference

        def bad_reference(halfword, operand=None):
            reference = good(halfword, operand)
            return replace(reference,
                           alu_result=(reference.alu_result + 1) & MASK48)

        halfword = encode_half("a+x", 0o300, 2)
        result = harness.compare(
            halfword, 7, state=((("A", 0), 100),),
            reference=bad_reference)

        self.assertEqual(len(result.mismatches), 1)
        mismatch = result.mismatches[0]
        self.assertEqual(mismatch.field, "alu_result")
        self.assertEqual(mismatch.expected, 108)
        self.assertEqual(mismatch.actual, 107)
        self.assertEqual(mismatch.detail, "a+x")

        report = harness.report()
        self.assertEqual(report["mismatch_count"], 1)
        self.assertEqual(report["mismatches"][0]["field"], "alu_result")

    def test_report_contract(self):
        harness = InstructionEventEquivalence()
        harness.compare(encode_half("a+x", 0o30, 0), 2)

        report = harness.report()
        for key in ("compared", "mismatches", "supported", "unsupported",
                    "assumptions", "unmodelled", "timing_status"):
            self.assertIn(key, report)
        self.assertGreater(report["compared"], 0)
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["supported"], ["a+x"])
        self.assertEqual(report["unsupported"], [])
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertEqual(report["timing_status"], "unknown")
        json.dumps(report)


if __name__ == "__main__":
    unittest.main()
