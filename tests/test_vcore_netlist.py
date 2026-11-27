"""Targeted tests for the explicit vcore NAND observe/reference network."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import vcore as canonical_vcore  # noqa: E402
import vcore_netlist as N  # noqa: E402
from netlist import Logic, bus_inputs, bus_value  # noqa: E402
from vcore import (  # noqa: E402
    ADD, AND, MASK15, MASK48, MASK52, OR, PASS_A, PASS_B, REVSUB, SUB, XOR,
    GateCore, FULL_ADD as VCORE_FULL_ADD, NAND as VCORE_NAND,
    NOT as VCORE_NOT, AND2 as VCORE_AND2, OR2 as VCORE_OR2,
    MUX2 as VCORE_MUX2, XOR2 as VCORE_XOR2,
)


class CircuitTests(unittest.TestCase):
    def test_build_circuit_is_fresh_acyclic_and_wired(self):
        first, second = N.build_circuit(), N.build_circuit()
        self.assertIsNot(first, second)
        self.assertIsNot(first._owner, second._owner)
        self.assertIsNot(first.gates, second.gates)
        self.assertEqual(set(first.inputs), set(second.inputs))
        self.assertEqual(set(first.outputs), set(second.outputs))
        for gate in first.gates:
            self.assertLess(gate.a.index, gate.y.index)
            self.assertLess(gate.b.index, gate.y.index)

        expected_inputs = {"bit_a", "bit_b", "bit_cin", "bit_sel", "reset",
                           "op0", "op1", "op2", "op3"}
        expected_inputs |= {f"a{i}" for i in range(52)}
        expected_inputs |= {f"b{i}" for i in range(52)}
        expected_inputs |= {f"m_index{i}" for i in range(4)}
        for prefix, width in N.REG_WIDTHS.items():
            name = N.REG_PREFIX[prefix]
            expected_inputs.add(f"{name}_load")
            expected_inputs |= {f"{name}_q{i}" for i in range(width)}
            expected_inputs |= {f"{name}_d{i}" for i in range(width)}
        self.assertEqual(set(first.inputs), expected_inputs)

        expected_outputs = {"unsupported_op", "alu_carry", "m0_next",
                            "reset_clear"}
        expected_outputs |= {f"result{i}" for i in range(52)}
        for prefix, width in N.REG_WIDTHS.items():
            expected_outputs |= {f"{N.REG_PREFIX[prefix]}_next{i}"
                                 for i in range(width)}
        self.assertTrue(expected_outputs <= set(first.outputs))

        exported = first.export()
        self.assertEqual(exported["schema"], "besm6-nand-netlist-v1")
        self.assertTrue(all(gate["type"] == "NAND2"
                            for gate in exported["gates"]))
        self.assertFalse(exported["physical_pinout_verified"])

    def test_resources_are_measured_from_fresh_circuit(self):
        circuit = N.build_circuit()
        got = N.resources()
        self.assertEqual(got, N.resources(circuit))
        self.assertEqual(got, N.VCoreNetlist().resources())
        self.assertEqual(got["nand_gates"], len(circuit.gates))
        self.assertEqual(got["packages"], (len(circuit.gates) + 3) // 4)
        self.assertEqual(got["quad_nand_packages"], got["packages"])
        self.assertEqual(got["depth"], circuit.resources()["max_logic_depth"])
        self.assertEqual(got["max_logic_depth"], got["depth"])
        self.assertEqual(got["unused_nand_sections"],
                         got["packages"] * 4 - got["nand_gates"])
        self.assertEqual(got["part"], "K155LA3")
        self.assertEqual(got["sections_per_package"], 4)
        self.assertGreater(got["depth"], 0)


class PrimitiveTests(unittest.TestCase):
    def test_primitives_match_canonical_vcore_exhaustively(self):
        net = N.VCoreNetlist()
        checked = 0
        for av in (0, 1):
            for bv in (0, 1):
                for cin in (0, 1):
                    for sel in (0, 1):
                        got = net.probe(net.make_inputs(
                            bit_a=av, bit_b=bv, bit_cin=cin, bit_sel=sel))
                        total = av + bv + cin
                        expected = {
                            "primitive_nand": VCORE_NAND(av, bv),
                            "primitive_not": VCORE_NOT(av),
                            "primitive_and": VCORE_AND2(av, bv),
                            "primitive_or": VCORE_OR2(av, bv),
                            "primitive_xor": VCORE_XOR2(av, bv),
                            "primitive_mux": VCORE_MUX2(sel, av, bv),
                            "primitive_sum": total & 1,
                            "primitive_carry": total >> 1,
                        }
                        self.assertEqual(VCORE_FULL_ADD(av, bv, cin),
                                         (total & 1, total >> 1))
                        for field, value in expected.items():
                            self.assertEqual(got[field], value,
                                             (av, bv, cin, sel, field))
                            checked += 1
        self.assertEqual(checked, 16 * 8)

    def test_x_and_z_levels_are_not_coerced_to_zero(self):
        net = N.VCoreNetlist()
        inputs = net.make_inputs(op=PASS_A, a=0, b=0)
        inputs["a17"] = "X"
        raw = net.circuit.evaluate(inputs)
        self.assertIs(raw["result17"], Logic.X)
        self.assertNotIn(Logic.Z, raw.values())
        with self.assertRaises(ValueError):
            bus_value(raw, "result", N.WORD_BITS)
        with self.assertRaises(N.UnsupportedVCoreCase):
            N.require_binary("result17", 0, N._level(raw["result17"]))
        with self.assertRaises(N.UnsupportedVCoreCase):
            net.probe(inputs)

        inputs = net.make_inputs(op=PASS_B)
        inputs["b9"] = "Z"
        raw = net.circuit.evaluate(inputs)
        self.assertIs(raw["result9"], Logic.X)
        self.assertNotIn(Logic.Z, raw.values())

        inputs = net.make_inputs(bit_a=0, bit_b=1)
        inputs["bit_a"] = "X"
        raw = net.circuit.evaluate(inputs)
        self.assertIs(raw["primitive_nand"], Logic.X)
        self.assertIs(raw["primitive_and"], Logic.X)

        inputs = net.make_inputs(bit_a=0, bit_b=0)
        inputs["bit_a"] = "X"
        raw = net.circuit.evaluate(inputs)
        self.assertIs(raw["primitive_or"], Logic.X)
        self.assertIs(raw["primitive_xor"], Logic.X)

        inputs = net.make_inputs(
            reset=0, write=N.RegisterWrite("A", 1))
        inputs["reset"] = "X"
        raw = net.circuit.evaluate(inputs)
        self.assertIs(raw["reset_clear"], Logic.X)
        self.assertIs(raw["regA_next0"], Logic.X)
        self.assertNotIn(Logic.Z, raw.values())


class OperationTests(unittest.TestCase):
    def test_all_eight_operations_match_private_canonical_core(self):
        net = N.VCoreNetlist()
        cases = tuple(N.OperationCase(f"directed:{name}", code, 10, 20)
                      for code, name in zip(N.OP_ORDER, N.OP_NAMES))
        report = net.run(cases)
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["operations"],
                         {name: 1 for name in N.OP_NAMES})
        self.assertGreater(report["compared"], 0)
        self.assertEqual(report["outcomes"]["refused"], 0)

    def test_boundary_operands_match_for_every_operation(self):
        net = N.VCoreNetlist()
        _directed, boundary = net.build_operation_cases()
        report = net.run(tuple(boundary))
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["coverage"]["boundary"], len(boundary))
        for name in N.OP_NAMES:
            self.assertGreaterEqual(report["operations"][name], 14)

    def test_pseudorandom_vectors_are_deterministic(self):
        first, second = N.VCoreNetlist(seed=99), N.VCoreNetlist(seed=99)
        report_one, report_two = first.run(), second.run()
        self.assertEqual(report_one, report_two)
        self.assertEqual(report_one["mismatches"], [])
        self.assertEqual(report_one["coverage"]["random"], 44)
        self.assertGreater(report_one["compared"], 0)

    def test_alu_options_and_canonical_entry_points_are_unchanged(self):
        original_alu52 = canonical_vcore.alu52
        original_compute = GateCore.compute
        self.assertEqual(N.report()["mismatches"], [])
        self.assertIs(canonical_vcore.alu52, original_alu52)
        self.assertIs(GateCore.compute, original_compute)
        folded = GateCore([0] * 16, alu_width=4)
        self.assertIsNotNone(folded.datapath)
        self.assertEqual(folded.compute(10, 20, ADD), (10 + 20) & MASK52)
        self.assertGreater(folded.alu_ticks, 0)

    def test_wrong_reference_mismatch_is_recorded_not_patched(self):
        def bad_reference(core, a, b, op):
            return (core.compute(a, b, op) + 1) & MASK52

        report = N.report(reference=bad_reference)
        self.assertGreater(report["mismatch_count"], 0)
        self.assertEqual({item["field"] for item in report["mismatches"]},
                         {"result"})
        for entry in report["mismatches"]:
            self.assertNotEqual(entry["expected"], entry["observed"])
            self.assertEqual(set(entry), {"case", "field", "expected",
                                          "observed", "index"})
        self.assertEqual(N.report()["mismatches"], [])


class RegisterTests(unittest.TestCase):
    def test_register_writes_and_holds_match_private_core(self):
        net = N.VCoreNetlist()
        directed, boundary, random_cases = net.build_register_cases()
        report = net.run(tuple(directed) + tuple(boundary)
                         + tuple(random_cases[:4]))
        self.assertEqual(report["mismatches"], [])
        self.assertGreater(report["compared"], 0)
        self.assertEqual(report["outcomes"]["refused"], 0)

    def test_m0_is_hardwired_zero_even_for_a_named_write(self):
        core = GateCore([0] * 32)
        core.setm(1, 77)
        before = N.snapshot(core)
        net = N.VCoreNetlist()
        got = net.probe(net.make_inputs(
            before, write=N.RegisterWrite("M", 999, index=0)))
        self.assertEqual(got["regM_next"], 0)
        self.assertEqual(got["m0_next"], 0)
        self.assertEqual(core.getm(1), 77)
        self.assertEqual(N.snapshot(core), before)

    def test_reset_proposal_zregisters_and_uses_canonical_writes(self):
        core = GateCore([0] * 32)
        core.a = 0x123456789ABC
        core.y = MASK48
        core.k = MASK15
        core.setm(7, MASK15)
        core.half = 1
        core.mode = MASK15
        before = N.snapshot(core)
        net = N.VCoreNetlist()
        got = net.probe(net.make_inputs(before, reset=1))
        self.assertEqual(got["reset_clear"], 1)
        self.assertEqual(got["regA_next"], 0)
        self.assertEqual(got["regY_next"], 0)
        self.assertEqual(got["regK_next"], 0)
        self.assertEqual(got["regM_next"], 0)
        self.assertEqual(got["regH_next"], 0)
        self.assertEqual(got["regR_next"], 0)
        report = net.run((N.ResetCase(),))
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["coverage"]["directed"], 2)

    def test_caller_gatecore_state_is_never_mutated(self):
        caller = GateCore([0] * 16)
        caller.a = 123
        caller.y = 456
        caller.k = 7
        caller.setm(2, 9)
        caller.half = 1
        caller.mode = 3
        before = N.snapshot(core=caller)
        memory_before = list(caller.mem)

        net = N.VCoreNetlist()
        inputs = net.make_inputs(before, op=ADD, a=5, b=6,
                                 write=N.RegisterWrite("A", MASK52))
        net.probe(inputs)
        inputs["a3"] = "X"
        net.circuit.evaluate(inputs)
        N.check_equivalence()

        self.assertEqual(N.snapshot(caller), before)
        self.assertEqual(caller.mem, memory_before)


class ReportAndRefusalTests(unittest.TestCase):
    def test_report_schema_and_no_timing_or_pinout_claims(self):
        report = N.report()
        for key in ("schema", "block", "compared", "mismatches", "resources",
                    "assumptions", "unmodelled", "timing_status", "verified"):
            self.assertIn(key, report)
        self.assertEqual(report["schema"], N.SCHEMA)
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIs(report["verified"], False)
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["resources"], N.resources())
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertGreater(report["compared"], 0)
        forbidden_exact = {"clock", "frequency", "pinout", "ge", "ns",
                           "timing_ns", "gate_delay_ns"}
        for key in report:
            lowered = key.lower()
            self.assertNotIn(lowered, forbidden_exact)
            self.assertFalse(any(token in lowered for token in (
                "clock", "frequency", "pinout")), key)
        self.assertEqual(report["state_owner"],
                         "chips.vcore.GateCore / chips.register_map.RegisterBank")
        json.dumps(report)

    def test_unknown_operation_is_an_explicit_refusal(self):
        for bad in (8, 99, "ADDX", True, None):
            with self.subTest(bad=bad):
                with self.assertRaises(N.UnsupportedVCoreCase):
                    N.operation_code(bad)
        with self.assertRaises(N.UnsupportedVCoreCase):
            N.OperationCase("bad", 8, 0, 0)
        with self.assertRaises(N.UnsupportedVCoreCase):
            N.VCoreNetlist().make_inputs(op="UNKNOWN")

        net = N.VCoreNetlist()
        inputs = net.make_inputs(op=PASS_A)
        inputs.update(bus_inputs("op", N.OP_BITS, 8))
        raw = net.circuit.evaluate(inputs)
        self.assertIs(raw["unsupported_op"], Logic.ONE)
        with self.assertRaises(N.UnsupportedVCoreCase):
            net.probe(inputs)

    def test_bad_case_objects_and_operands_fail_explicitly(self):
        with self.assertRaises(ValueError):
            N.OperationCase("bad", ADD, -1, 0)
        with self.assertRaises(ValueError):
            N.OperationCase("bad", ADD, 0, 1 << N.WORD_BITS)
        with self.assertRaises(ValueError):
            N.RegisterWrite("A", -1)
        with self.assertRaises(ValueError):
            N.RegisterWrite("M", 1, index=16)
        with self.assertRaises(ValueError):
            N.RegisterWrite("A", 1, load=2)
        with self.assertRaises(TypeError):
            N.snapshot("not a core")
        with self.assertRaises(TypeError):
            N.VCoreNetlist().run(("bad",))

    def test_export_is_deterministic_and_create_only(self):
        temp_root = Path("C:/Users/sysadm/AppData/Local/Temp/opencode")
        with tempfile.TemporaryDirectory(
                dir=str(temp_root) if temp_root.is_dir() else None) as folder:
            first = Path(folder) / "vcore_first.json"
            second = Path(folder) / "vcore_second.json"
            self.assertEqual(N.export_json(first), first)
            with self.assertRaises(FileExistsError):
                N.export_json(first)
            N.export_json(second)
            self.assertEqual(first.read_text(encoding="utf-8"),
                             second.read_text(encoding="utf-8"))
            payload = json.loads(first.read_text(encoding="utf-8"))
            self.assertEqual(payload["schema"], N.SCHEMA)
            self.assertEqual(payload["report"], N.report())


if __name__ == "__main__":
    unittest.main()
