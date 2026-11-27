import itertools
import json
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "chips"))
from netlist import (
    Circuit, Logic, adder, and2, build_adder, build_control_checker,
    build_control_former, bus_inputs, bus_value, full_adder, logic, mux2,
    nand_level, not1, or2, resolve_bus, xor2, xor_reduce,
)


class FourStateTests(unittest.TestCase):
    def test_complete_nand_table(self):
        levels = (Logic.ZERO, Logic.ONE, Logic.X, Logic.Z)
        expected = (
            (1, 1, 1, 1),
            (1, 0, "X", "X"),
            (1, "X", "X", "X"),
            (1, "X", "X", "X"),
        )
        for i, a in enumerate(levels):
            for j, b in enumerate(levels):
                self.assertIs(nand_level(a, b), logic(expected[i][j]))

    def test_invalid_levels_and_implicit_truthiness_rejected(self):
        for invalid in (2, -1, 0.0, None, "false", ""):
            with self.assertRaises(ValueError):
                logic(invalid)
        for level in Logic:
            with self.assertRaises(TypeError):
                bool(level)

    def test_bus_resolution_distinguishes_z_x_and_multiple_drivers(self):
        self.assertIs(resolve_bus([]).value, Logic.Z)
        self.assertIs(resolve_bus(["Z", "Z"]).value, Logic.Z)
        self.assertIs(resolve_bus(["Z", 1]).value, Logic.ONE)
        self.assertFalse(resolve_bus(["Z", 1]).multiple_drivers)
        agreeing = resolve_bus([1, 1])
        self.assertIs(agreeing.value, Logic.ONE)
        self.assertTrue(agreeing.multiple_drivers)
        self.assertFalse(agreeing.conflicting_levels)
        conflict = resolve_bus([0, "Z", 1])
        self.assertIs(conflict.value, Logic.X)
        self.assertTrue(conflict.conflicting_levels)
        self.assertIs(resolve_bus([0, "X"]).value, Logic.X)


class NetlistTests(unittest.TestCase):
    def test_truth_tables_and_exact_gate_counts(self):
        for builder, count, oracle in ((and2, 2, lambda a, b: a & b),
                                       (or2, 3, lambda a, b: a | b),
                                       (xor2, 4, lambda a, b: a ^ b)):
            c = Circuit(builder.__name__)
            c.output("y", builder(c, c.input("a"), c.input("b")))
            for a, b in itertools.product((0, 1), repeat=2):
                self.assertIs(c.evaluate({"a": a, "b": b})["y"], logic(oracle(a, b)))
            self.assertEqual(c.resources()["nand_gates"], count)
        c = Circuit("not")
        c.output("y", not1(c, c.input("a")))
        self.assertIs(c.evaluate({"a": 0})["y"], Logic.ONE)
        self.assertIs(c.evaluate({"a": 1})["y"], Logic.ZERO)
        self.assertEqual(c.resources()["nand_gates"], 1)
        self.assertEqual(c.resources()["loads"]["a"], 2)

    def test_mux_all_inputs_and_unknown_selection(self):
        c = Circuit("mux")
        c.output("y", mux2(c, c.input("s"), c.input("a"), c.input("b")))
        for s, a, b in itertools.product((0, 1), repeat=3):
            self.assertIs(c.evaluate({"s": s, "a": a, "b": b})["y"], logic(b if s else a))
        self.assertIs(c.evaluate({"s": 0, "a": 1, "b": "X"})["y"], Logic.ONE)
        self.assertIs(c.evaluate({"s": "X", "a": 0, "b": 1})["y"], Logic.X)
        self.assertEqual(c.resources()["quad_nand_packages"], 1)

    def test_shared_select_reduces_gates_but_exposes_load(self):
        c = Circuit("shared-select")
        select = c.input("s")
        inverted = not1(c, select)
        a, b = c.input_bus("a", 48), c.input_bus("b", 48)
        c.output_bus("y", [mux2(c, select, av, bv, inverted) for av, bv in zip(a, b)])
        resources = c.resources()
        self.assertEqual(resources["nand_gates"], 1 + 48 * 3)
        self.assertEqual(resources["quad_nand_packages"], 37)
        self.assertEqual(resources["loads"]["s"], 50)  # 48 gates + two inverter inputs.
        av, bv = 0x123456789ABC, 0xFEDCBA987654
        for select_value in (0, 1):
            result = c.evaluate({"s": select_value, **bus_inputs("a", 48, av), **bus_inputs("b", 48, bv)})
            self.assertEqual(bus_value(result, "y", 48), bv if select_value else av)

    def test_full_adder_exhaustive(self):
        c = Circuit("full-adder")
        result, carry = full_adder(c, c.input("a"), c.input("b"), c.input("cin"))
        c.output("sum", result)
        c.output("cout", carry)
        for a, b, cin in itertools.product((0, 1), repeat=3):
            result = c.evaluate({"a": a, "b": b, "cin": cin})
            self.assertIs(result["sum"], logic((a + b + cin) & 1))
            self.assertIs(result["cout"], logic((a + b + cin) >> 1))
        self.assertEqual(c.resources()["nand_gates"], 9)
        self.assertEqual(c.resources()["quad_nand_packages"], 3)
        self.assertEqual(c.resources()["unused_nand_sections"], 3)

    def test_four_bit_adder_exhaustive(self):
        c = build_adder(4)
        for a, b, cin in itertools.product(range(16), range(16), (0, 1)):
            result = c.evaluate({**bus_inputs("a", 4, a), **bus_inputs("b", 4, b), "cin": cin})
            self.assertEqual(bus_value(result, "sum", 4), (a + b + cin) & 15)
            self.assertIs(result["cout"], logic((a + b + cin) >> 4))

    def test_besm_width_adders_against_integer_oracle(self):
        rng = random.Random(19671989)
        for width in (15, 48, 52):
            c = build_adder(width)
            mask = (1 << width) - 1
            pairs = [(0, 0), (mask, 1), (mask, mask), (mask >> 1, 1)]
            pairs += [(rng.getrandbits(width), rng.getrandbits(width)) for _ in range(80)]
            for a, b in pairs:
                for cin in (0, 1):
                    result = c.evaluate({**bus_inputs("a", width, a), **bus_inputs("b", width, b), "cin": cin})
                    self.assertEqual(bus_value(result, "sum", width), (a + b + cin) & mask)
                    self.assertIs(result["cout"], logic((a + b + cin) >> width))
            self.assertEqual(c.resources()["nand_gates"], width * 9)

    def test_unknown_is_propagated_not_silently_zeroed(self):
        c = build_adder(15)
        inputs = {**bus_inputs("a", 15, 0), **bus_inputs("b", 15, 0), "cin": 0}
        inputs["a0"] = "X"
        result = c.evaluate(inputs)
        self.assertIs(result["sum0"], Logic.X)
        with self.assertRaises(ValueError):
            bus_value(result, "sum", 15)

    def test_wrong_wiring_ports_and_sizes_are_rejected(self):
        c, other = Circuit("one"), Circuit("two")
        a = c.input("a")
        c.output("y", not1(c, a))
        with self.assertRaises(ValueError):
            c.nand(a, other.one)
        with self.assertRaises(ValueError):
            c.output("foreign", other.one)
        with self.assertRaises(ValueError):
            c.input("a")
        with self.assertRaises(ValueError):
            c.input("$n0")
        with self.assertRaises(ValueError):
            c.output("y", a)
        for wrong in ({}, {"a": 1, "typo": 0}):
            with self.assertRaises(ValueError):
                c.evaluate(wrong)
        with self.assertRaises(ValueError):
            adder(c, (a,), ())
        for value in (-1, 1 << 15):
            with self.assertRaises(ValueError):
                bus_inputs("a", 15, value)

    def test_export_contains_single_driver_and_explicit_package_allocation(self):
        exported = json.loads(json.dumps(build_adder(15).export()))
        self.assertEqual(exported["schema"], "besm6-nand-netlist-v1")
        self.assertFalse(exported["physical_pinout_verified"])
        self.assertEqual(len(exported["gates"]), 135)
        self.assertEqual(exported["resources"]["quad_nand_packages"], 34)
        defined = set(exported["constants"]) | set(exported["inputs"].values())
        slots = set()
        for gate in exported["gates"]:
            self.assertIn(gate["a"], defined)
            self.assertIn(gate["b"], defined)
            self.assertNotIn(gate["y"], defined)
            slot = gate["package"], gate["section"]
            self.assertNotIn(slot, slots)
            slots.add(slot)
            defined.add(gate["y"])
        self.assertTrue(set(exported["outputs"].values()) <= defined)

    def test_empty_parity_is_zero_and_reduction_is_balanced(self):
        c = Circuit("parity")
        c.output("empty", xor_reduce(c, ()))
        c.output("y", xor_reduce(c, c.input_bus("a", 24)))
        self.assertIs(c.evaluate(bus_inputs("a", 24, 0))["empty"], Logic.ZERO)
        self.assertEqual(c.resources()["nand_gates"], 23 * 4)
        self.assertLessEqual(c.resources()["max_logic_depth"], 15)


class MemoryControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.former = build_control_former()
        cls.checker = build_control_checker()

    def test_control_former_against_independent_parity_equations(self):
        rng = random.Random(50)
        words = [0, (1 << 48) - 1, 1 << 23, 1 << 24, 1 << 47]
        words += [rng.getrandbits(48) for _ in range(100)]
        for word in words:
            for left, right in itertools.product((0, 1), repeat=2):
                result = self.former.evaluate({**bus_inputs("d", 48, word),
                                               "invert_left": left, "invert_right": right})
                expected_left = ((word >> 24).bit_count() & 1) ^ left
                expected_right = 1 ^ ((word & 0xFFFFFF).bit_count() & 1) ^ right
                self.assertIs(result["left"], logic(expected_left))
                self.assertIs(result["right"], logic(expected_right))

    def test_checker_against_independent_parity_equations(self):
        rng = random.Random(49)
        words = [0, 1 << 48, 1 << 49, (1 << 50) - 1]
        words += [rng.getrandbits(50) for _ in range(150)]
        for raw in words:
            result = self.checker.evaluate(bus_inputs("r", 50, raw))
            left = ((raw >> 24) & 0xFFFFFF).bit_count() + ((raw >> 49) & 1)
            right = (raw & 0xFFFFFF).bit_count() + ((raw >> 48) & 1)
            self.assertIs(result["left_instruction_ok"], logic(1 ^ (left & 1)))
            self.assertIs(result["right_instruction_ok"], logic(right & 1))
            self.assertIs(result["operand_ok"], logic(raw.bit_count() & 1))

    def test_all_single_bit_faults_and_both_half_controls(self):
        # Known, independently formed command word: zero payload, right control=1.
        good = 1 << 48
        for bit in range(50):
            result = self.checker.evaluate(bus_inputs("r", 50, good ^ (1 << bit)))
            left_fault = 24 <= bit < 48 or bit == 49
            self.assertIs(result["left_instruction_ok"], logic(int(not left_fault)))
            self.assertIs(result["right_instruction_ok"], logic(int(left_fault)))
            self.assertIs(result["operand_ok"], Logic.ZERO)

    def test_number_and_mixed_controls(self):
        # Zero number payload with both invert flags true: left=1, right=0.
        result = self.checker.evaluate(bus_inputs("r", 50, 1 << 49))
        self.assertIs(result["left_instruction_ok"], Logic.ZERO)
        self.assertIs(result["right_instruction_ok"], Logic.ZERO)
        self.assertIs(result["operand_ok"], Logic.ONE)
        for raw in (0, (1 << 49) | (1 << 48)):
            self.assertIs(self.checker.evaluate(bus_inputs("r", 50, raw))["operand_ok"], Logic.ZERO)

    def test_resource_counts_are_for_real_nodes_not_nominal_ge(self):
        self.assertEqual(self.former.resources()["nand_gates"], 193)
        self.assertEqual(self.checker.resources()["nand_gates"], 197)
        self.assertEqual(self.former.resources()["quad_nand_packages"], 49)
        self.assertEqual(self.checker.resources()["quad_nand_packages"], 50)


if __name__ == "__main__":
    unittest.main()
