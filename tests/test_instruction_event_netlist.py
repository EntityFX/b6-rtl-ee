"""Targeted tests for the observe-only instruction-event NAND slice."""
import json
from dataclasses import replace
from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
sys.path.insert(0, str(SIM / "tools"))

import instruction_event_netlist as N  # noqa: E402
from instruction_event import (  # noqa: E402
    InstructionEventUnit, UnsupportedInstruction, register_bank,
)
from instruction_event_equivalence import (  # noqa: E402
    InstructionEventEquivalence, encode_half, MASK48,
)

MASK15 = 0x7FFF


class InstructionEventNetlistTests(unittest.TestCase):
    # ── circuit shape / resources ───────────────────────────────────────────
    def test_build_circuit_is_fresh_acyclic_and_resources_match_circuit(self):
        first = N.build_circuit()
        second = N.build_circuit()

        self.assertIsNot(first, second)
        self.assertIsNot(first._owner, second._owner)
        self.assertIsNot(first.gates, second.gates)
        self.assertEqual(set(first.inputs), set(second.inputs))
        self.assertEqual(set(first.outputs), set(second.outputs))
        for gate in first.gates:
            # Wires are assigned monotonically; an input always precedes its
            # gate, so this graph cannot contain combinational feedback.
            self.assertLess(gate.a.index, gate.y.index)
            self.assertLess(gate.b.index, gate.y.index)

        resources = first.resources()
        summary = N.resource_summary()
        packages = (resources["nand_gates"] + 3) // 4
        for key in ("nand_gates", "packages", "depth", "unused_nand_sections"):
            self.assertIn(key, summary)
        self.assertEqual(summary["nand_gates"], resources["nand_gates"])
        self.assertEqual(summary["packages"], packages)
        self.assertEqual(summary["quad_nand_packages"], packages)
        self.assertEqual(summary["depth"], resources["max_logic_depth"])
        self.assertEqual(summary["unused_nand_sections"],
                         packages * 4 - resources["nand_gates"])
        self.assertEqual(summary["part"], "K155LA3")
        self.assertEqual(summary["sections_per_package"], 4)
        self.assertGreater(summary["nand_gates"], 0)
        self.assertGreater(summary["depth"], 0)
        self.assertEqual(summary, N.resource_summary())
        self.assertEqual(second.resources()["nand_gates"],
                         resources["nand_gates"])

    # ── 201-field cross-check ───────────────────────────────────────────────
    def test_default_equivalence_matches_serial_with_201_comparisons(self):
        result = N.check_equivalence()
        report = result.report()

        self.assertEqual(report["schema"], N.SCHEMA)
        self.assertEqual(report["block"], "instruction_event")
        self.assertEqual(report["compared"], 201)
        self.assertEqual(report["vectors"], 14)
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["mismatch_count"], 0)
        self.assertEqual(set(report["supported"]), set(N.SUPPORTED_OPS))
        self.assertEqual(report["unsupported"], ["uj"])
        self.assertEqual(report["resources"], N.resource_summary())
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIs(report["verified"], False)
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        for key in ("schema", "block", "compared", "mismatches", "resources",
                    "assumptions", "unmodelled", "timing_status", "verified"):
            self.assertIn(key, report)
        json.dumps(report)

    # ── arithmetic, carry and K/H ───────────────────────────────────────────
    def test_add_wrap_carry_and_borrow(self):
        bank = register_bank()
        bank.clock({("A", 0): MASK48, ("K", 0): MASK15, ("H", 0): 1,
                    ("C", 0): 0, ("ApplyC", 0): 0})
        before = bank.snapshot()

        add = N.step(bank, encode_half("a+x", 0o10, 0), operand=1)
        self.assertEqual(add.alu_result, 0)
        self.assertEqual(add.alu_carry, 0)
        self.assertEqual(add.writes, (("A", 0, 0),))
        self.assertEqual((add.next_k, add.next_h), (0, 0))
        self.assertEqual(bank.snapshot(), before)

        bank.clock({("A", 0): 5, ("K", 0): 0o100, ("H", 0): 0})
        sub = N.step(bank, encode_half("a-x", 0o10, 0), operand=3)
        self.assertEqual(sub.alu_result, 2)
        self.assertEqual(sub.alu_carry, 1)
        self.assertEqual(sub.writes, (("A", 0, 2),))

        borrow = N.step(bank, encode_half("a-x", 0o10, 0), operand=6)
        self.assertEqual(borrow.alu_result, MASK48)
        self.assertEqual(borrow.alu_carry, 0)

    def test_vjm_next_kh_pair_matches_the_event_oracle(self):
        bank = register_bank()
        bank.clock({("K", 0): 0o1000, ("H", 0): 0, ("M3", 0): 0o40,
                    ("C", 0): 0o7, ("ApplyC", 0): 1})
        before = bank.snapshot()
        halfword = encode_half("vjm", 0o2000, 3)

        actual = N.step(bank, halfword)
        oracle = InstructionEventUnit(bank).step(halfword)
        self.assertEqual((actual.next_k, actual.next_h),
                         (oracle.next_k, oracle.next_h))
        self.assertEqual((actual.next_k, actual.next_h), (0o2007, 0))
        self.assertEqual(actual.jump, 0o2007)
        self.assertEqual(actual.ea, (0o2000 + 0o40 + 0o7) & MASK15)
        self.assertEqual(actual.writes, (("M", 3, 0o1001),))
        self.assertEqual(bank.snapshot(), before)

    # ── four-state boundary ─────────────────────────────────────────────────
    def test_x_and_z_operands_stay_unknown_and_produce_no_write(self):
        bank = register_bank()
        bank.clock({("A", 0): 5, ("R", 0): 0o7})
        before = bank.snapshot()

        for level in ("X", "Z"):
            with self.subTest(operation="a+x", level=level):
                event = N.step(bank, encode_half("a+x", 0o20, 0),
                               operand=level)
                self.assertIsNone(event.operand)
                self.assertIsNone(event.alu_result)
                self.assertIsNone(event.alu_carry)
                self.assertIn("operand", event.unknown)
                self.assertIn("alu_result", event.unknown)
                self.assertEqual(event.writes, ())

        xta = N.step(bank, encode_half("xta", 0o20, 0), operand="Z")
        self.assertIsNone(xta.alu_result)
        self.assertIn("alu_result", xta.unknown)
        self.assertEqual(xta.writes, ())

        xtr = N.step(bank, encode_half("xtr", 0o20, 0), operand="X")
        self.assertIsNone(xtr.r_next)
        self.assertIn("r_next", xtr.unknown)
        self.assertEqual(xtr.writes, ())
        self.assertEqual(bank.snapshot(), before)

        harness = InstructionEventEquivalence()
        comparison = harness.compare(encode_half("a+x", 0o20, 0), "X",
                                     state=((("A", 0), 5),))
        self.assertEqual(comparison.mismatches, ())

    # ── explicit refusal ────────────────────────────────────────────────────
    def test_unsupported_opcode_and_stack_pop_raise_explicitly(self):
        bank = register_bank()
        bank.clock({("M15", 0): 0o100, ("C", 0): 0, ("ApplyC", 0): 0})
        before = bank.snapshot()

        with self.assertRaises(UnsupportedInstruction) as caught:
            N.step(bank, encode_half("uj", 0o100, 1))
        self.assertIn("uj", str(caught.exception))

        with self.assertRaises(UnsupportedInstruction) as caught:
            N.step(bank, encode_half("xta", 0, 15), operand=1)
        self.assertIn("stack-pop", str(caught.exception))
        self.assertEqual(bank.snapshot(), before)

        check = N.check_equivalence(bank)
        self.assertEqual(check.compared, 201)
        self.assertEqual(check.mismatches, ())
        self.assertEqual(check.unsupported, ("uj",))
        self.assertEqual(bank.snapshot(), before)

    # ── no second state owner ───────────────────────────────────────────────
    def test_steps_and_check_equivalence_never_mutate_the_bank(self):
        bank = register_bank()
        bank.clock({
            ("A", 0): 0o1234,
            ("K", 0): 0o100,
            ("H", 0): 1,
            ("M2", 0): 0o44,
            ("M5", 0): 0o321,
            ("C", 0): 0o6,
            ("ApplyC", 0): 1,
            ("R", 0): 0o3,
        })
        before = bank.snapshot()
        vectors = (
            ("a+x", 0o300, 2, 7), ("a-x", 0o300, 2, 3),
            ("ita", 0o5, 2, None), ("vjm", 0o300, 2, None),
            ("xta", 0o500, 1, 0o777), ("xtr", 0o100, 2, 1 << 42),
        )
        for name, addr, reg, operand in vectors:
            with self.subTest(operation=name):
                event = N.step(bank, encode_half(name, addr, reg),
                               operand=operand)
                self.assertTrue(event.writes)
        self.assertEqual(bank.snapshot(), before)

        self.assertEqual(N.check_equivalence(bank).mismatches, ())
        self.assertEqual(bank.snapshot(), before)

    # ── mismatches are recorded, not smoothed over ─────────────────────────
    def test_oracle_mismatch_is_recorded_explicitly(self):
        bank = register_bank()
        harness = InstructionEventEquivalence(bank)
        good = harness.serial_reference

        def bad_reference(halfword, operand=None):
            reference = good(halfword, operand)
            if reference.alu_result is not None:
                reference = replace(
                    reference, alu_result=(reference.alu_result + 1) & MASK48)
            return reference

        report = N.check_equivalence(bank, reference=bad_reference).report()
        self.assertEqual(report["compared"], 201)
        self.assertGreater(report["mismatch_count"], 0)
        fields = [entry["field"] for entry in report["mismatches"]]
        self.assertIn("oracle.alu_result", fields)
        for entry in report["mismatches"]:
            self.assertIn("field", entry)
            self.assertIn("expected", entry)
            self.assertIn("actual", entry)
        json.dumps(report)


if __name__ == "__main__":
    unittest.main()
