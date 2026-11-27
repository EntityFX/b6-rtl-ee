import random
import sys
from pathlib import Path
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from alu_block import (  # noqa: E402
    AluBlock, MASK52, ALU_WIDTH, build_alu_circuit,
)
from candidate_models import FoldedALU52  # noqa: E402
from netlist import Logic, bus_inputs, bus_value  # noqa: E402
from vcore import ADD, SUB, REVSUB, PASS_A, PASS_B, AND, OR, XOR  # noqa: E402


def eval_netlist(circuit, a, b, carry_in=0):
    inputs = {}
    inputs.update(bus_inputs(f"a{ALU_WIDTH}", ALU_WIDTH, a))
    inputs.update(bus_inputs(f"b{ALU_WIDTH}", ALU_WIDTH, b))
    inputs["carry_in"] = carry_in
    outputs = circuit.evaluate(inputs)
    value = bus_value(outputs, f"sum{ALU_WIDTH}", ALU_WIDTH)
    return value, int(outputs["carry_out"] is Logic.ONE)


class AluBlockTests(unittest.TestCase):
    def setUp(self):
        self.alu = AluBlock(width=4)

    def test_arithmetic_and_logical_results(self):
        cases = [
            (ADD, 10, 20, 30),
            (SUB, 20, 30, (20 - 30) & MASK52),
            (REVSUB, 20, 30, (30 - 20) & MASK52),
            (AND, 0xFFFF, 0xF0F0, 0xF0F0),
            (OR, 0xF000, 0x0F00, 0xFF00),
            (XOR, 0xFFFF, 0x0FF0, 0xF00F),
            (PASS_A, 123, 456, 123),
            (PASS_B, 123, 456, 456),
        ]
        for op, a, b, expected in cases:
            with self.subTest(op=op):
                result = self.alu.compute(a, b, op)
                self.assertEqual(result.value, expected)
                self.assertEqual(result.cycles, 13)
                self.assertFalse(result.zero)

    def test_zero_negative_and_carry(self):
        self.assertTrue(self.alu.compute(0, 0, ADD).zero)
        self.assertTrue(self.alu.compute(1 << 51, 0, PASS_A).negative)
        result = self.alu.compute(MASK52, 1, ADD)
        self.assertEqual(result.value, 0)
        self.assertEqual(result.carry, 1)
        self.assertTrue(result.zero)

    def test_busy_transaction_cannot_be_overwritten(self):
        self.alu.start(1, 2, ADD)
        self.assertTrue(self.alu.busy)
        with self.assertRaises(RuntimeError):
            self.alu.start(3, 4, ADD)
        for _ in range(12):
            self.assertIsNone(self.alu.tick())
        result = self.alu.tick()
        self.assertEqual(result.value, 3)
        self.assertFalse(self.alu.busy)
        self.assertIsNone(self.alu.tick())

    def test_unknown_operation_fails(self):
        with self.assertRaises(ValueError):
            self.alu.compute(0, 0, 99)
        with self.assertRaises(ValueError):
            self.alu.start(0, 0, 99)

    def test_parallel_width_has_one_cycle(self):
        alu = AluBlock(width=52)
        result = alu.compute(5, 7, ADD)
        self.assertEqual(result.value, 12)
        self.assertEqual(result.cycles, 1)

    # ── explicit NAND netlist ───────────────────────────────────────────────
    def test_alu_circuit_shape_and_resources(self):
        circuit = build_alu_circuit()
        self.assertEqual(circuit.name, "alu52")
        self.assertEqual(len(circuit.gates), 52 * 9)
        expected_inputs = {f"a52{i}" for i in range(52)}
        expected_inputs |= {f"b52{i}" for i in range(52)}
        expected_inputs.add("carry_in")
        self.assertEqual(set(circuit.inputs), expected_inputs)
        expected_outputs = {f"sum52{i}" for i in range(52)}
        expected_outputs.add("carry_out")
        self.assertEqual(set(circuit.outputs), expected_outputs)
        resources = circuit.resources()
        self.assertEqual(resources["nand_gates"], 468)
        self.assertEqual(resources["quad_nand_packages"], 117)
        self.assertEqual(resources["unused_nand_sections"], 0)
        self.assertEqual(resources["max_logic_depth"], 108)

    def test_netlist_zero_mask52_and_carries(self):
        circuit = build_alu_circuit()
        cases = [
            (0, 0, 0),
            (0, 0, 1),
            (1, 0, 0),
            (0, 1, 0),
            (MASK52, 0, 0),
            (MASK52, 1, 0),
            (MASK52, 0, 1),
            (MASK52, MASK52, 0),
            ((1 << 51) - 1, 1, 0),
            (1 << 51, 1 << 51, 0),
            (MASK52, MASK52, 1),
        ]
        for a, b, carry_in in cases:
            with self.subTest(a=a, b=b, carry_in=carry_in):
                total = a + b + carry_in
                value, carry = eval_netlist(circuit, a, b, carry_in)
                self.assertEqual(value, total & MASK52)
                self.assertEqual(carry, (total >> 52) & 1)

    def test_netlist_random_52_bit_vectors(self):
        circuit = build_alu_circuit()
        rng = random.Random(584)
        for _ in range(24):
            a = rng.getrandbits(52)
            b = rng.getrandbits(52)
            carry_in = rng.getrandbits(1)
            with self.subTest(a=a, b=b, carry_in=carry_in):
                total = a + b + carry_in
                value, carry = eval_netlist(circuit, a, b, carry_in)
                self.assertEqual(value, total & MASK52)
                self.assertEqual(carry, total >> 52)

    def test_gate_add_carry_in(self):
        pairs = [
            (0, 0), (MASK52, 0), (MASK52, 1), (1 << 51, 1 << 51),
            ((1 << 51) - 1, 0), (123456789, 987654321),
        ]
        for a, b in pairs:
            with self.subTest(a=a, b=b):
                total = a + b + 1
                self.assertEqual(self.alu.gate_add(a, b, 1),
                                 (total & MASK52, total >> 52))

    def test_gate_add_sub_revsub_match_folded_reference(self):
        reference = FoldedALU52(52)
        edges = [
            (0, 0), (0, MASK52), (MASK52, 0), (MASK52, 1), (1, MASK52),
            (MASK52, MASK52), (1 << 51, 0), (0, 1 << 51),
            (1 << 51, 1 << 51), ((1 << 51) - 1, 1),
        ]
        rng = random.Random(1989)
        pairs = edges + [(rng.getrandbits(52), rng.getrandbits(52))
                         for _ in range(16)]
        for a, b in pairs:
            with self.subTest(a=a, b=b):
                expected = reference.compute(a, b, ADD)
                self.assertEqual(self.alu.gate_add(a, b),
                                 (expected, reference.carry))
                expected = reference.compute(a, b, SUB)
                self.assertEqual(self.alu.gate_sub(a, b),
                                 (expected, reference.carry))
                expected = reference.compute(a, b, REVSUB)
                self.assertEqual(self.alu.gate_revsub(a, b),
                                 (expected, reference.carry))

    def test_folded_compute_matches_explicit_netlist(self):
        alu = AluBlock(width=52)
        pairs = [(0, 0), (MASK52, 1), (1 << 51, 1 << 51),
                 (123456789, 987654321)]
        for a, b in pairs:
            with self.subTest(a=a, b=b):
                self.assertEqual(alu.compute(a, b, ADD).value,
                                 alu.gate_add(a, b)[0])
                self.assertEqual(alu.compute(a, b, SUB).value,
                                 alu.gate_sub(a, b)[0])
                self.assertEqual(alu.compute(a, b, REVSUB).value,
                                 alu.gate_revsub(a, b)[0])

    def test_block_resources_and_packages(self):
        self.assertEqual(self.alu.circuit.name, "alu52")
        self.assertEqual(self.alu.packages, 117)
        resources = self.alu.resources()
        self.assertEqual(resources["nand_gates"], 468)
        self.assertEqual(resources["quad_nand_packages"], 117)
        self.assertEqual(resources["max_logic_depth"], 108)

    def test_verify_cross_checks_52_bit_operations(self):
        report = self.alu.verify(vectors=8)
        self.assertTrue(report["verified"])
        self.assertEqual(report["width"], 52)
        self.assertEqual(report["vectors"], 18)
        self.assertEqual(report["operations_checked"], 3 * report["vectors"])
        self.assertEqual(report["nand_gates"], 468)
        self.assertEqual(report["quad_nand_packages"], 117)
        self.assertTrue(report["all_52_bits"])

    def test_verify_rejects_wrong_gate_result(self):
        # verify() must not report success for an unchecked/wrong netlist.
        alu = AluBlock(width=4)
        alu.gate_add = lambda a, b, carry=0: (0, 0)
        with self.assertRaises(AssertionError):
            alu.verify(vectors=0)


if __name__ == "__main__":
    unittest.main()
