import random
import sys
from pathlib import Path
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from floating import ME, alu_add  # noqa: E402
from floating_block import (  # noqa: E402
    Alignment, FloatingAligner,
    LOW40_MASK, MANTISSA_MASK, MANTISSA_SIGN, MAX_EXPONENT, MAX_SHIFT,
    build_barrel_shifter, build_exponent_compare, build_mantissa_flags,
)
from netlist import Logic, bus_inputs, bus_value  # noqa: E402


def _inputs(prefix, width, value):
    return bus_inputs(prefix, width, value)


class CircuitShapeTests(unittest.TestCase):
    def test_exponent_compare_ports_and_resource_arithmetic(self):
        circuit = build_exponent_compare()
        self.assertEqual(circuit.name, "besm6-exponent-compare")
        expected_inputs = ({f"ea{i}" for i in range(7)}
                           | {f"eb{i}" for i in range(7)})
        self.assertEqual(set(circuit.inputs), expected_inputs)
        expected_outputs = {"eq", "a_gt_b", "b_gt_a"}
        expected_outputs |= {f"diff{i}" for i in range(7)}
        expected_outputs |= {f"max_exp{i}" for i in range(7)}
        self.assertEqual(set(circuit.outputs), expected_outputs)
        resources = circuit.resources()
        self.assertGreater(resources["nand_gates"], 0)
        self.assertGreater(resources["max_logic_depth"], 0)
        self.assertEqual(
            resources["quad_nand_packages"] * 4
            - resources["unused_nand_sections"],
            resources["nand_gates"])

    def test_mantissa_flags_ports_and_resource_arithmetic(self):
        circuit = build_mantissa_flags()
        self.assertEqual(circuit.name, "besm6-mantissa-flags")
        self.assertEqual(set(circuit.inputs), {f"m{i}" for i in range(42)})
        self.assertEqual(set(circuit.outputs),
                         {"negative", "denormal", "zero"})
        resources = circuit.resources()
        self.assertGreater(resources["nand_gates"], 0)
        self.assertEqual(
            resources["quad_nand_packages"] * 4
            - resources["unused_nand_sections"],
            resources["nand_gates"])

    def test_barrel_shifter_ports_and_resource_arithmetic(self):
        circuit = build_barrel_shifter()
        self.assertEqual(circuit.name, "besm6-barrel-shift41")
        expected_inputs = ({f"m{i}" for i in range(41)}
                           | {f"shift{i}" for i in range(6)})
        self.assertEqual(set(circuit.inputs), expected_inputs)
        expected_outputs = {f"shifted{i}" for i in range(41)}
        expected_outputs |= {f"shift_count{i}" for i in range(6)}
        expected_outputs.add("too_large")
        self.assertEqual(set(circuit.outputs), expected_outputs)
        resources = circuit.resources()
        self.assertGreater(resources["nand_gates"], 0)
        self.assertEqual(
            resources["quad_nand_packages"] * 4
            - resources["unused_nand_sections"],
            resources["nand_gates"])


class ExponentCompareTests(unittest.TestCase):
    def setUp(self):
        self.aligner = FloatingAligner()

    def test_boundaries_equal_and_unequal_orders(self):
        cases = [
            (0, 0, 1, 0, 0, 0, 0),
            (0, 1, 0, 0, 1, 1, 1),
            (1, 0, 0, 1, 0, 1, 1),
            (0, MAX_EXPONENT, 0, 0, 1, 127, 127),
            (MAX_EXPONENT, 0, 0, 1, 0, 127, 127),
            (MAX_EXPONENT, MAX_EXPONENT, 1, 0, 0, 0, 127),
            (64, 63, 0, 1, 0, 1, 64),
            (63, 64, 0, 0, 1, 1, 64),
            (1, 127, 0, 0, 1, 126, 127),
            (127, 1, 0, 1, 0, 126, 127),
        ]
        for ea, eb, eq, a_gt_b, b_gt_a, diff, max_exp in cases:
            with self.subTest(ea=ea, eb=eb):
                result = self.aligner.compare((ea, eb))
                self.assertEqual(result.eq, eq)
                self.assertEqual(result.a_gt_b, a_gt_b)
                self.assertEqual(result.b_gt_a, b_gt_a)
                self.assertEqual(result.diff, diff)
                self.assertEqual(result.max_exp, max_exp)

    def test_random_vectors_match_integer_oracle(self):
        rng = random.Random(0xBEC6)
        for _ in range(200):
            ea = rng.randrange(MAX_EXPONENT + 1)
            eb = rng.randrange(MAX_EXPONENT + 1)
            with self.subTest(ea=ea, eb=eb):
                result = self.aligner.compare([ea, eb])
                self.assertEqual(result.eq, int(ea == eb))
                self.assertEqual(result.a_gt_b, int(ea > eb))
                self.assertEqual(result.b_gt_a, int(ea < eb))
                self.assertEqual(result.diff, abs(ea - eb))
                self.assertEqual(result.max_exp, max(ea, eb))

    def test_matches_floating_me_exponents(self):
        rng = random.Random(0x4841)
        words = [0, 1, (MAX_EXPONENT << 41) | 1,
                 (64 << 41) | (1 << 39)]
        words += [rng.getrandbits(48) for _ in range(40)]
        for word in words:
            me = ME(word)
            with self.subTest(word=word):
                result = self.aligner.compare((me.exponent, me.exponent))
                self.assertEqual(result.eq, 1)
                self.assertEqual(result.diff, 0)
                self.assertEqual(result.max_exp, me.exponent)


class MantissaFlagsTests(unittest.TestCase):
    def setUp(self):
        self.aligner = FloatingAligner()

    def test_zero_denormal_and_sign_boundaries(self):
        cases = [
            # value, negative, denormal, zero
            (0, 0, 0, 1),
            (1, 0, 0, 0),
            (LOW40_MASK, 0, 0, 0),
            (MANTISSA_SIGN, 1, 1, 1),
            (MANTISSA_SIGN | 1, 1, 1, 0),
            (-1, 1, 0, 0),
            (-MANTISSA_SIGN, 1, 0, 1),
            (-MANTISSA_SIGN - 1, 0, 1, 0),
            ((1 << 41) - 1, 1, 1, 0),
            (-(1 << 41), 0, 1, 1),
        ]
        for value, negative, denormal, zero in cases:
            with self.subTest(value=value):
                result = self.aligner.flags(value)
                self.assertEqual(result.negative, negative)
                self.assertEqual(result.denormal, denormal)
                self.assertEqual(result.zero, zero)

    def test_matches_floating_me_on_words(self):
        rng = random.Random(0xF1A6)
        words = [0, 1, MANTISSA_SIGN, (1 << 41) | 1,
                 (MAX_EXPONENT << 41) | MANTISSA_SIGN,
                 (MAX_EXPONENT << 41) | 1]
        words += [rng.getrandbits(48) for _ in range(60)]
        for word in words:
            me = ME(word)
            result = self.aligner.flags(me.mantissa)
            with self.subTest(word=word):
                self.assertEqual(result.negative, int(me.is_negative()))
                self.assertEqual(result.denormal, int(me.is_denormal()))
                self.assertEqual(result.zero,
                                 int((me.mantissa & LOW40_MASK) == 0))

    def test_random_literal_equations(self):
        rng = random.Random(0x51A6)
        for _ in range(120):
            value = rng.randrange(-(1 << 41), 1 << 41)
            result = self.aligner.flags(value)
            with self.subTest(value=value):
                self.assertEqual(result.negative, (value >> 40) & 1)
                self.assertEqual(result.denormal,
                                 ((value >> 40) ^ (value >> 41)) & 1)
                self.assertEqual(result.zero,
                                 int((value & LOW40_MASK) == 0))


class AlignmentTests(unittest.TestCase):
    def setUp(self):
        self.aligner = FloatingAligner()

    def test_shift_boundaries_and_saturation(self):
        mantissas = [0, 1, 2, (1 << 39), MANTISSA_SIGN, MANTISSA_MASK]
        shifts = [0, 1, 2, 39, 40, 41, 63]
        for mantissa in mantissas:
            for shift in shifts:
                expected_count = min(shift, MAX_SHIFT)
                with self.subTest(mantissa=mantissa, shift=shift):
                    result = self.aligner.align(mantissa, shift)
                    self.assertEqual(result.shifted41,
                                     mantissa >> expected_count)
                    self.assertEqual(result.shift_count6, expected_count)
                    self.assertEqual(result.too_large,
                                     int(shift > MAX_SHIFT))

    def test_shift_zero_is_identity_and_shift_40_keeps_sign(self):
        self.assertEqual(self.aligner.align(MANTISSA_MASK, 0).shifted41,
                         MANTISSA_MASK)
        result = self.aligner.align(MANTISSA_MASK, 40)
        self.assertEqual(result.shifted41, 1)
        self.assertEqual(result.shift_count6, 40)
        self.assertEqual(result.too_large, 0)

    def test_shift_41_saturates_at_40_not_zero(self):
        result = self.aligner.align((1 << 41) - 1, 41)
        self.assertEqual(result.shifted41, 1)
        self.assertEqual(result.shift_count6, 40)
        self.assertEqual(result.too_large, 1)

        beyond = self.aligner.align((1 << 41) - 1, 63)
        self.assertEqual(beyond.shifted41, 1)
        self.assertEqual(beyond.shift_count6, 40)
        self.assertEqual(beyond.too_large, 1)

    def test_random_vectors_match_shift_formula(self):
        rng = random.Random(0xA119)
        for _ in range(160):
            mantissa = rng.getrandbits(41)
            shift = rng.randrange(64)
            expected_count = min(shift, MAX_SHIFT)
            with self.subTest(mantissa=mantissa, shift=shift):
                result = self.aligner.align(mantissa, shift)
                self.assertEqual(result.shifted41,
                                 mantissa >> expected_count)
                self.assertEqual(result.shift_count6, expected_count)
                self.assertEqual(result.too_large,
                                 int(shift > MAX_SHIFT))

    def test_unknown_netlist_output_is_not_zero(self):
        circuit = build_barrel_shifter()
        inputs = {**_inputs("m", 41, 0), **_inputs("shift", 6, 0)}
        inputs["m0"] = "X"
        outputs = circuit.evaluate(inputs)
        self.assertIs(outputs["shifted0"], Logic.X)
        with self.assertRaises(ValueError):
            bus_value(outputs, "shifted", 41)


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.aligner = FloatingAligner()

    def test_compare_rejects_bad_shapes_and_values(self):
        for bad in ((), (0,), (0, 1, 2), 5, "01", {0: 1, 1: 2},
                    (0, 128), (128, 0), (-1, 0), (None, 0), (0, "1"),
                    (True, 0), (0, 1.0)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.aligner.compare(bad)

    def test_flags_rejects_non_integers_and_out_of_range(self):
        for bad in (None, "X", "0", 1.0, True,
                    -(1 << 41) - 1, 1 << 41):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.aligner.flags(bad)

    def test_align_rejects_non_integers_and_out_of_range(self):
        for mantissa, shift in ((-1, 0), (MANTISSA_MASK + 1, 0),
                                (None, 0), ("0", 0), (True, 0), (0, 1.0),
                                (0, -1), (0, 64), (0, None)):
            with self.subTest(mantissa=mantissa, shift=shift), \
                    self.assertRaises(ValueError):
                self.aligner.align(mantissa, shift)


class ResourcesAndVerifyTests(unittest.TestCase):
    def setUp(self):
        self.aligner = FloatingAligner()

    def test_resources_are_real_nodes_and_totals(self):
        resources = self.aligner.resources()
        parts = ("exponent_compare", "mantissa_flags", "barrel_shifter")
        for part in parts:
            with self.subTest(part=part):
                self.assertGreater(resources[part]["nand_gates"], 0)
                self.assertGreater(resources[part]["max_logic_depth"], 0)
                self.assertEqual(
                    resources[part]["quad_nand_packages"] * 4
                    - resources[part]["unused_nand_sections"],
                    resources[part]["nand_gates"])
        self.assertEqual(resources["nand_gates"],
                         sum(resources[p]["nand_gates"] for p in parts))
        self.assertEqual(
            resources["quad_nand_packages"],
            sum(resources[p]["quad_nand_packages"] for p in parts))
        self.assertEqual(
            resources["unused_nand_sections"],
            sum(resources[p]["unused_nand_sections"] for p in parts))
        self.assertEqual(resources["max_logic_depth"],
                         max(resources[p]["max_logic_depth"] for p in parts))
        self.assertEqual(self.aligner.packages,
                         resources["quad_nand_packages"])
        self.assertIn("no pinout", resources["scope"])

    def test_verify_cross_checks_report(self):
        report = self.aligner.verify(vectors=8)
        resources = self.aligner.resources()
        self.assertTrue(report["verified"])
        self.assertEqual(report["timing"], "zero-delay-topological")
        self.assertIn("not a complete ALU", report["scope"])
        self.assertGreater(report["exponent_vectors"], 0)
        self.assertGreater(report["flag_vectors"], 0)
        self.assertGreater(report["align_vectors"], 0)
        self.assertEqual(report["alu_add_alignment_cases"], MAX_SHIFT)
        self.assertGreaterEqual(
            report["vectors"],
            report["exponent_vectors"] + report["flag_vectors"]
            + report["align_vectors"])
        self.assertEqual(report["nand_gates"], resources["nand_gates"])
        self.assertEqual(report["quad_nand_packages"],
                         resources["quad_nand_packages"])
        self.assertEqual(report["max_logic_depth"],
                         resources["max_logic_depth"])

    def test_verify_detects_wrong_alignment(self):
        aligner = FloatingAligner()
        aligner.align = lambda mantissa, shift: Alignment(0, 0, 0)
        with self.assertRaises(AssertionError):
            aligner.verify(vectors=0)

    def test_verify_rejects_bad_vector_count(self):
        for bad in (-1, 1.0, None, "8", True):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.aligner.verify(vectors=bad)


class AluAddCrossCheckTests(unittest.TestCase):
    def setUp(self):
        self.aligner = FloatingAligner()

    def test_one_bit_mantissa_alignment_matches_alu_add(self):
        # alu_add shifts the lower-exponent operand by |e_a - e_b|.  With a
        # one-bit mantissa the normalized sum is 2^39 + 2^(39-d), or 2^39
        # when d == 40.  This exercises only the alignment rule, not the ALU.
        for d in (1, 2, 10, 39, 40):
            high = (64 << 41) | 1
            low = ((64 - d) << 41) | 1
            with self.subTest(d=d):
                comparison = self.aligner.compare((64, 64 - d))
                self.assertEqual(comparison.diff, d)
                self.assertEqual(comparison.a_gt_b, 1)
                aligned = self.aligner.align(1, d)
                self.assertEqual(aligned.shifted41, 0)
                self.assertEqual(aligned.shift_count6, d)
                self.assertEqual(aligned.too_large, 0)

                accumulator, _, _, _ = alu_add(high, low, False, False, 0, 0)
                me = ME(accumulator)
                expected = (1 << 39) | ((1 << (39 - d)) if d < 40 else 0)
                self.assertEqual(me.mantissa, expected)
                self.assertEqual(me.exponent, 64 - 39)

    def test_flags_are_input_flags_not_alu_results(self):
        # The module exposes no arithmetic result, so a successful flag check
        # must not be read as a complete ALU result.
        report = self.aligner.verify(vectors=2)
        self.assertTrue(report["verified"])
        self.assertNotIn("alu_result", report)
        self.assertNotIn("result", report)


if __name__ == "__main__":
    unittest.main()
