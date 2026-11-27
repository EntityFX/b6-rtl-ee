"""Targeted tests for the explicit floating-arithmetic NAND decision graph."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from floating import (  # noqa: E402
    MASK48, R_ADD, R_LOG, R_MULT, R_NORM_DISABLE, R_OVF_DISABLE,
    R_ROUND_DISABLE, FloatingAlu,
)
from floating_arithmetic_netlist import (  # noqa: E402
    COMPARE_FIELDS, OP_CODES, SCHEMA, TIMING_STATUS, Case,
    FloatingArithmeticNetlist, UnsupportedFloatingCase, Vector,
    _word, build_circuit, resources,
)
from floating_block import FloatingAligner  # noqa: E402
from netlist import Circuit, Logic, bus_inputs  # noqa: E402


def probe_vector(net, vector, op="add", circuit=None):
    """Read one decision set through a private canonical pair."""
    alu, aligner = FloatingAlu(), FloatingAligner()
    result = net.apply(alu, vector, op)
    facts = net.facts_for(vector, op, result, aligner)
    inputs = net.make_inputs(vector, op, facts)
    return net.probe(inputs, circuit), facts, result


class CircuitShapeTests(unittest.TestCase):
    def test_build_circuit_is_fresh_and_acyclic(self):
        first, second = build_circuit(), build_circuit()
        self.assertIsNot(first, second)
        self.assertIsNot(first.inputs["exp_a0"], second.inputs["exp_a0"])
        self.assertEqual(first.resources(), second.resources())
        self.assertEqual(len({gate.y.index for gate in first.gates}),
                         len(first.gates))
        for gate in first.gates:
            self.assertLess(gate.a.index, gate.y.index)
            self.assertLess(gate.b.index, gate.y.index)
        exported = first.export()
        self.assertEqual(exported["schema"], "besm6-nand-netlist-v1")
        self.assertTrue(all(gate["type"] == "NAND2"
                            for gate in exported["gates"]))
        self.assertFalse(exported["physical_pinout_verified"])
        self.assertEqual(set(exported["inputs"]), set(first.inputs))
        self.assertEqual(set(exported["outputs"]), set(first.outputs))

    def test_resources_are_measured_from_a_fresh_circuit(self):
        measured = build_circuit().resources()
        got = resources()
        net = FloatingArithmeticNetlist()
        self.assertEqual(got, net.resources())
        self.assertEqual(got["nand_gates"], measured["nand_gates"])
        self.assertEqual(got["quad_nand_packages"],
                         (measured["nand_gates"] + 3) // 4)
        self.assertEqual(got["packages"], got["quad_nand_packages"])
        self.assertEqual(got["depth"], measured["max_logic_depth"])
        self.assertEqual(got["max_logic_depth"], got["depth"])
        self.assertEqual(got["part"], "K155LA3")
        self.assertEqual(got["sections_per_package"], 4)
        self.assertEqual(got["unused_nand_sections"],
                         got["packages"] * 4 - got["nand_gates"])
        self.assertIn("not an electrically qualified BOM", got["scope"])
        with self.assertRaises(TypeError):
            resources(object())

    def test_report_schema_and_no_timing_claim(self):
        net = FloatingArithmeticNetlist(random_vectors=0)
        net.run(net.build_directed_cases()[:3])
        report = net.report()
        for key in ("schema", "block", "compared", "mismatches", "resources",
                    "assumptions", "unmodelled", "timing_status", "verified"):
            self.assertIn(key, report)
        self.assertEqual(report["schema"], SCHEMA)
        self.assertEqual(report["timing_status"], TIMING_STATUS)
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIs(report["verified"], False)
        self.assertEqual(report["mismatches"], [])
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertGreater(report["compared"], 0)
        self.assertEqual(report["state_owner"], "chips.floating.FloatingAlu")
        self.assertEqual(report["aligner_owner"],
                         "chips.floating_block.FloatingAligner")
        for key in ("nand_gates", "packages", "depth", "part",
                    "sections_per_package", "unused_nand_sections"):
            self.assertIn(key, report["resources"])


class InputAndRefusalTests(unittest.TestCase):
    def test_vector_case_and_operation_validation(self):
        for kwargs in ({"acc": -1}, {"acc": MASK48 + 1}, {"val": "0"},
                       {"r": -1}, {"r": 64}, {"mid_m": 1 << 41},
                       {"mid_m": -(1 << 41) - 1}, {"prev_y": MASK48 + 1},
                       {"negate_a": 1}, {"negate_val": None}):
            values = {"acc": 0, "val": 0, "mid_m": 0}
            values.update(kwargs)
            with self.subTest(kwargs=kwargs), \
                    self.assertRaises(UnsupportedFloatingCase):
                Vector(**values)
        with self.assertRaises(UnsupportedFloatingCase):
            Case("bad", "shift", (Vector(0, 0, 0),))
        with self.assertRaises(ValueError):
            Case("bad", "add", (Vector(0, 0, 0),), family="other")
        with self.assertRaises(ValueError):
            Case("bad", "add", ())
        net = FloatingArithmeticNetlist()
        vector = Vector(0, 0, 0)
        facts = net.facts_for(vector, "add",
                              net.apply(FloatingAlu(), vector, "add"),
                              FloatingAligner())
        with self.assertRaises(TypeError):
            net.make_inputs("not-a-vector", "add", facts)
        with self.assertRaises(UnsupportedFloatingCase):
            net.make_inputs(vector, "bogus", facts)
        with self.assertRaises(TypeError):
            net.apply(object(), vector, "add")
        with self.assertRaises(TypeError):
            net.facts_for(vector, "add", net.apply(FloatingAlu(), vector,
                                                   "add"), object())

    def test_x_and_z_inputs_are_not_converted_to_zero(self):
        net = FloatingArithmeticNetlist()
        vector = Vector(_word(64, 1), _word(64, 1), 0)
        _, facts, _ = probe_vector(net, vector)
        inputs = net.make_inputs(vector, "add", facts)
        inputs["mant_a0"] = "X"
        raw = net.circuit.evaluate(inputs)
        self.assertIs(raw["mant_diff0"], Logic.X)
        self.assertIs(raw["lower_mantissa0"], Logic.X)
        with self.assertRaises(ValueError):
            net.probe(inputs)

        inputs = net.make_inputs(vector, "add", facts)
        inputs["result_a0"] = "Z"
        raw = net.circuit.evaluate(inputs)
        self.assertIs(raw["result_word0"], Logic.X)
        with self.assertRaises(ValueError):
            net.probe(inputs)

        inputs = net.make_inputs(vector, "add", facts)
        inputs["a_gt_b"] = "X"
        raw = net.circuit.evaluate(inputs)
        self.assertIs(raw["exp_a_gt_b"], Logic.X)
        with self.assertRaises(ValueError):
            net.probe(inputs)

    def test_unknown_opcode_is_reported_not_skipped(self):
        net = FloatingArithmeticNetlist()
        vector = Vector(0, 0, 0)
        _, facts, _ = probe_vector(net, vector, op="reset")
        inputs = net.make_inputs(vector, "reset", facts)
        self.assertEqual(net.probe(inputs)["unsupported_op"], 0)
        inputs.update(bus_inputs("op", 4, 15))
        observed = net.probe(inputs)
        self.assertEqual(observed["unsupported_op"], 1)
        self.assertEqual(observed["is_reset"], 0)
        self.assertNotIn(15, OP_CODES.values())

    def test_refusal_is_recorded_as_a_mismatch(self):
        class Refusing(FloatingArithmeticNetlist):
            def probe(self, inputs, circuit=None):
                raise ValueError("deliberate refusal")

        net = Refusing(random_vectors=0)
        report = net.run(net.build_directed_cases()[:1])
        self.assertEqual(report["mismatch_count"], 1)
        self.assertEqual(report["outcomes"]["refused"], 1)
        self.assertEqual(report["mismatches"][0]["field"], "canonical_action")
        self.assertIn("deliberate refusal",
                      report["mismatches"][0]["observed"])


class DecisionTests(unittest.TestCase):
    def setUp(self):
        self.net = FloatingArithmeticNetlist(random_vectors=0)

    def observed(self, vector, op="add", overrides=None):
        _, facts, _ = probe_vector(self.net, vector, op)
        inputs = self.net.make_inputs(vector, op, facts)
        if overrides:
            inputs.update(overrides)
        return self.net.probe(inputs)

    def test_exponent_and_signed_mantissa_order(self):
        all_ones = (1 << 41) - 1
        cases = (
            # vector, exp(a>b,b>a,eq), mant(a>b,b>a,eq), order(a,b,eq)
            (Vector(_word(64, 1), _word(63, 1), 0), (1, 0, 0), (0, 0, 1), (1, 0, 0)),
            (Vector(_word(63, 1), _word(64, 1), 0), (0, 1, 0), (0, 0, 1), (0, 1, 0)),
            (Vector(_word(64, 1), _word(64, 2), 0), (0, 0, 1), (0, 1, 0), (0, 1, 0)),
            (Vector(_word(64, 2), _word(64, 1), 0), (0, 0, 1), (1, 0, 0), (1, 0, 0)),
            (Vector(_word(64, 1), _word(64, 1), 0), (0, 0, 1), (0, 0, 1), (0, 0, 1)),
            (Vector(_word(64, all_ones), _word(64, 1), 0),
             (0, 0, 1), (0, 1, 0), (0, 1, 0)),
        )
        for vector, exp, mant, order in cases:
            with self.subTest(acc=vector.acc, val=vector.val):
                got = self.observed(vector, op="compare")
                self.assertEqual(
                    (got["exp_a_gt_b"], got["exp_b_gt_a"], got["exp_equal"]),
                    exp)
                self.assertEqual(
                    (got["mant_a_gt_b"], got["mant_b_gt_a"], got["mant_equal"]),
                    mant)
                self.assertEqual(
                    (got["order_a_first"], got["order_b_first"],
                     got["order_equal"]), order)

    def test_exponent_bias_and_alignment_regions(self):
        pairs = (
            (64, 64, 0), (64, 63, 1), (64, 24, 40), (127, 87, 40),
            (127, 86, 41), (127, 47, 80), (127, 46, 81), (127, 0, 127),
        )
        for exp_a, exp_b, diff in pairs:
            with self.subTest(exp_a=exp_a, exp_b=exp_b):
                got = self.observed(Vector(_word(exp_a, 1), _word(exp_b, 1), 0))
                self.assertEqual(got["exp_diff_out"], diff)
                self.assertEqual(got["exp_a_at_bias"], int(exp_a == 64))
                self.assertEqual(got["exp_b_at_bias"], int(exp_b == 64))
                self.assertEqual(got["exp_diff_zero"], int(diff == 0))
                self.assertEqual(got["exp_diff_le_40"], int(diff <= 40))
                self.assertEqual(got["exp_diff_gt_40"], int(diff > 40))
                self.assertEqual(got["exp_diff_le_80"], int(diff <= 80))
                self.assertEqual(got["exp_diff_gt_80"], int(diff > 80))

    def test_alignment_round_and_saturation(self):
        cases = (
            (Vector(_word(64, 1), _word(64, 3), 0), 0, 0, 0, 0),
            (Vector(_word(64, 1), _word(63, 1), 0), 1, 0, 0, 1),
            (Vector(_word(64, 1), _word(63, 0), 0), 1, 0, 0, 0),
            (Vector(_word(64, 1), _word(24, 1), 0), 40, 1, 0, 1),
            (Vector(_word(64, 1), _word(23, 1), 0), 40, 1, 1, 1),
        )
        for vector, shift, ge_40, saturated, rounded in cases:
            with self.subTest(acc=vector.acc, val=vector.val):
                got = self.observed(vector)
                self.assertEqual(got["shift_count_gate"], shift)
                self.assertEqual(got["shift_zero"], int(shift == 0))
                self.assertEqual(got["shift_ge_40"], ge_40)
                self.assertEqual(got["shift_saturate"], saturated)
                self.assertEqual(got["align_round"], rounded)

    def test_normalization_and_intermediate_flags(self):
        base = Vector(_word(64, 0), 0, 0, r=0)
        _, facts, _ = probe_vector(self.net, base)
        inputs = self.net.make_inputs(base, "add", facts)
        got = self.net.probe(inputs)
        self.assertEqual(got["norm_needed"], 1)
        self.assertEqual(got["norm_zero"], 1)
        self.assertEqual(got["mid_zero"], 1)
        self.assertEqual(got["mid_denormal"], 0)

        disabled = Vector(_word(64, 0), 0, 0, r=R_NORM_DISABLE)
        self.assertEqual(self.observed(disabled)["norm_needed"], 0)

        denormal = Vector(_word(64, 0), 0, 1 << 40, r=0)
        got = self.observed(denormal)
        self.assertEqual(got["mid_denormal"], 1)
        self.assertEqual(got["mid_negative"], 1)
        self.assertEqual(got["norm_needed"], 0)

        ones = Vector(_word(64, 0), 0, -1, r=0)
        _, facts, _ = probe_vector(self.net, ones)
        self.assertEqual(facts["mid_all_ones"], 1)
        inputs = self.net.make_inputs(ones, "add", facts)
        self.assertEqual(self.net.probe(inputs)["norm_zero"], 0)
        inputs.update(bus_inputs("result_y", 48, (1 << 40) - 1))
        got = self.net.probe(inputs)
        self.assertEqual(got["norm_needed"], 1)
        self.assertEqual(got["norm_zero"], 1)

    def test_branch_modes_and_mode_priority(self):
        vector = Vector(_word(64, 1), _word(64, 1), 0)
        checks = (
            (0, 0, 0, 0),
            (R_ADD, 0, 1, 0),
            (R_ADD, 1 << 40, 0, 1),
            (R_MULT, 0, 0, 1),
            (R_MULT, 1 << 47, 1, 0),
            (R_LOG, 0, 1, 0),
            (R_LOG, 1, 0, 1),
            (R_ADD | R_MULT, 1 << 40, 0, 1),
            (R_ADD | R_ROUND_DISABLE, 0, 1, 0),
        )
        for mode, word, zero, one in checks:
            with self.subTest(mode=mode, word=word):
                overrides = {**bus_inputs("result_a", 48, word),
                             **bus_inputs("r", 6, mode)}
                got = self.observed(vector, overrides=overrides)
                self.assertEqual(got["branch_zero"], zero)
                self.assertEqual(got["branch_one"], one)

    def test_reset_gates_every_decision(self):
        vector = Vector(_word(10, 1), _word(3, 2), 1,
                        r=R_ADD | R_OVF_DISABLE, prev_y=MASK48)
        got = self.observed(vector, op="reset")
        self.assertEqual(got["is_reset"], 1)
        self.assertEqual(got["unsupported_op"], 0)
        for field in COMPARE_FIELDS:
            if field in ("is_reset", "unsupported_op"):
                continue
            with self.subTest(field=field):
                self.assertEqual(got[field], 0)

    def test_result_fields_are_observations_of_canonical_output(self):
        vector = Vector(_word(64, 1), _word(64, 1), 0, r=R_ROUND_DISABLE)
        got, facts, result = probe_vector(self.net, vector)
        self.assertEqual(got["result_word"], result.a)
        self.assertEqual(got["result_round"], int(result.round_on_output))
        self.assertEqual(got["result_overflow"], int(result.overflow))
        self.assertEqual(got["result_word_zero"], int(result.a == 0))
        self.assertEqual(got["overflow_enabled"], 1)
        self.assertEqual(got["round_disabled"], 1)
        self.assertEqual(got["result_zero"], facts["result_zero"])
        self.assertEqual(got["result_negative"], facts["result_negative"])


class CrossCheckTests(unittest.TestCase):
    def test_directed_boundary_and_random_cases_match(self):
        net = FloatingArithmeticNetlist()
        report = net.run()
        self.assertGreater(report["compared"], 0)
        self.assertEqual(report["mismatch_count"], 0)
        self.assertEqual(report["mismatches"], [])
        self.assertGreater(report["cases"], 200)
        self.assertEqual(report["vectors"], report["cases"])
        for family in ("directed", "boundary", "random"):
            self.assertGreater(report["coverage"][family], 0)
        for op in ("reset", "compare", "add", "sub", "multiply", "divide"):
            self.assertGreater(report["operations"][op], 0)
        self.assertEqual(report["outcomes"]["applied"], report["vectors"])
        self.assertEqual(report["outcomes"]["refused"], 0)
        self.assertEqual(net.compared,
                         report["vectors"] * len(COMPARE_FIELDS))

    def test_reports_are_deterministic(self):
        first = FloatingArithmeticNetlist()
        second = FloatingArithmeticNetlist()
        left = first.run(first.build_cases())
        right = second.run(second.build_cases())
        self.assertEqual(left, right)

    def test_no_caller_instance_is_mutated(self):
        net = FloatingArithmeticNetlist()
        alu, aligner = FloatingAlu(), FloatingAligner()
        vector = Vector(_word(64, 1), _word(63, 1), 3, r=R_ADD)
        result = net.apply(alu, vector, "add")
        net.facts_for(vector, "add", result, aligner)
        aligner.resources()

        def snapshot():
            return (dict(vars(alu)), aligner.resources(),
                    aligner.compare((64, 63)), aligner.flags(3),
                    aligner.align(1, 3))

        before = snapshot()
        net.run(net.build_cases())
        self.assertEqual(snapshot(), before)

    def test_mismatch_records_the_wrong_field(self):
        class Flipped(FloatingArithmeticNetlist):
            def probe(self, inputs, circuit=None):
                observed = super().probe(inputs, circuit)
                observed["exp_equal"] = 1 - observed["exp_equal"]
                return observed

        net = Flipped(random_vectors=0)
        report = net.run(net.build_directed_cases()[:3])
        self.assertEqual(report["compared"], 3 * len(COMPARE_FIELDS))
        self.assertEqual(report["mismatch_count"], 3)
        self.assertTrue(all(item["field"] == "exp_equal"
                            for item in report["mismatches"]))
        self.assertTrue(all(item["expected"] != item["observed"]
                            for item in report["mismatches"]))
        self.assertTrue(all(item["family"] == "directed"
                            for item in report["mismatches"]))


class ExportTests(unittest.TestCase):
    def test_export_is_create_only(self):
        net = FloatingArithmeticNetlist()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "floating.json"
            self.assertEqual(net.export_netlist(path), path)
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["schema"], "besm6-nand-netlist-v1")
            self.assertEqual(payload["name"], "besm6-floating-arithmetic")
            self.assertEqual(len(payload["gates"]),
                             net.resources()["nand_gates"])
            self.assertFalse(payload["physical_pinout_verified"])
            with self.assertRaises(FileExistsError):
                net.export_netlist(path)


if __name__ == "__main__":
    unittest.main()
