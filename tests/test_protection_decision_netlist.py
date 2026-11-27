"""Targeted tests for the explicit protection decision NAND network."""
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from address_unit import IntCell  # noqa: E402
from netlist import Logic, bus_value  # noqa: E402
from protection import MASK15, PAGE_WORDS  # noqa: E402
from protection_decision_netlist import (  # noqa: E402
    CAUSE_WIDTH, FLAGS_WIDTH, KIND_CODES, KIND_INSTRUCTION, KIND_OPERAND,
    KIND_PRIVILEGE, KIND_UNSUPPORTED, RETURN_WIDTH, VECTOR_WIDTH,
    ProtectionDecisionNetlist, build_circuit, decision_inputs, resources,
)
from protection_equivalence import (  # noqa: E402
    COVERAGE_KEYS, IDENTITY_RP, EquivalenceCase, RegisterState,
)
from register_map import RegisterBank  # noqa: E402


def evaluate_case(harness, case):
    """Evaluate one case with the same input builder as the harness."""
    state = case.state
    inputs = decision_inputs(
        address=0 if case.address is None else case.address,
        pages=state.rp, protection=state.rz, m17=state.m17,
        supervisor=case.supervisor, kind=KIND_CODES[case.kind],
        write=case.write, right=harness._right_input(case),
        privileged=case.privileged,
        start_k=state.k if case.start_k is None else case.start_k,
    )
    return harness.circuit.evaluate(inputs)


class CircuitStructureTests(unittest.TestCase):
    def test_build_circuit_is_fresh_and_acyclic(self):
        first, second = build_circuit(), build_circuit()
        self.assertIsNot(first, second)
        self.assertEqual(first.name, second.name)
        self.assertEqual(len(first.gates), len(second.gates))
        self.assertEqual(set(first.inputs), set(second.inputs))
        for gate in first.gates:
            # Circuit.nand only reads wires created earlier: no feedback.
            self.assertLess(gate.a.index, gate.y.index)
            self.assertLess(gate.b.index, gate.y.index)
        drivers = [gate.y.index for gate in first.gates]
        self.assertEqual(len(drivers), len(set(drivers)))
        self.assertEqual(len(first.gates) + len(first.inputs) + 2,
                         len(first._names))

    def test_resources_are_measured_from_the_circuit(self):
        circuit = build_circuit()
        measured = circuit.resources()
        reported = resources(circuit)
        self.assertEqual(reported["nand_gates"], len(circuit.gates))
        self.assertEqual(reported["nand_gates"], measured["nand_gates"])
        self.assertEqual(reported["packages"],
                         (reported["nand_gates"] + 3) // 4)
        self.assertEqual(reported["unused_nand_sections"],
                         reported["packages"] * 4 - reported["nand_gates"])
        self.assertEqual(reported["depth"], measured["max_logic_depth"])
        self.assertEqual(reported["part"], "K155LA3")
        self.assertEqual(reported["sections_per_package"], 4)
        self.assertGreater(reported["nand_gates"], 0)
        self.assertGreater(reported["depth"], 0)
        self.assertNotIn("timing_ns", reported)

    def test_unsupported_kind_is_a_real_output_not_a_silent_skip(self):
        inputs = decision_inputs(
            address=5, pages=IDENTITY_RP, protection=0, m17=0,
            supervisor=False, kind=KIND_UNSUPPORTED)
        outputs = build_circuit().evaluate(inputs)
        self.assertIs(outputs["unsupported"], Logic.ONE)
        with self.assertRaisesRegex(ValueError, "unsupported request kind"):
            decision_inputs(
                address=5, pages=IDENTITY_RP, protection=0, m17=0,
                supervisor=False, kind=7)
        with self.assertRaisesRegex(ValueError, "15 bits"):
            decision_inputs(
                address=1 << 15, pages=IDENTITY_RP, protection=0, m17=0,
                supervisor=False, kind=KIND_OPERAND)
        with self.assertRaises(ValueError):
            decision_inputs(
                address=5, pages=IDENTITY_RP, protection=0, m17=0,
                supervisor=3, kind=KIND_OPERAND)


class DecisionRunTests(unittest.TestCase):
    def setUp(self):
        self.harness = ProtectionDecisionNetlist(random_cases=80)

    def test_directed_boundary_and_random_vectors_agree(self):
        report = self.harness.run()
        self.assertEqual(report["schema"],
                         "besm6-protection-decision-netlist-v1")
        self.assertIn("protection decision", report["block"])
        self.assertFalse(report["verified"])
        self.assertEqual(report["timing_status"], "unknown")
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["mismatch_count"], 0)
        self.assertGreater(report["cases"], 200)
        self.assertGreater(report["compared"], report["cases"] * 15)
        self.assertEqual(report["equivalence"]["mismatches"], 0)
        self.assertGreater(report["equivalence"]["compared"], 0)
        for key in COVERAGE_KEYS:
            self.assertGreater(report["equivalence"]["coverage"][key], 0, key)
        self.assertEqual(report["resources"]["part"], "K155LA3")
        self.assertNotIn("timing_ns", report)
        for record in report["restore_checks"]:
            self.assertTrue(record["ok"], record)
        self.assertTrue(any("panel register data" in item
                            for item in report["unmodelled"]))
        self.assertTrue(any("device I/O" in item
                            for item in report["unmodelled"]))
        self.assertTrue(any("guest" in item for item in report["unmodelled"]))
        self.assertIn("guest handler execution", report["unsupported"])

    def test_zero_operand_and_rz_boundaries(self):
        cases = [case for case in self.harness.build_directed_cases()
                 if case.name.startswith(("zero_operand", "operand_boundary",
                                          "instruction_boundary"))]
        report = self.harness.run(cases)
        self.assertEqual(report["mismatches"], [])
        self.assertGreater(report["equivalence"]["coverage"]["zero_operand"], 1)
        self.assertGreater(report["equivalence"]["coverage"]["operand_rz_protection"], 0)

    def test_m17_flags_and_supervisor_addresses_one_to_seven(self):
        cases = [case for case in self.harness.build_directed_cases()
                 if "m17" in case.name or "supervisor_address" in case.name]
        report = self.harness.run(cases)
        self.assertEqual(report["mismatches"], [])
        coverage = report["equivalence"]["coverage"]
        self.assertGreater(coverage["assignment_blocked"], 0)
        self.assertGreater(coverage["protection_blocked"], 0)
        self.assertGreater(coverage["operand_panel_register"], 0)
        self.assertGreater(coverage["instruction_panel_register"], 0)
        self.assertGreater(coverage["supervisor_panel_exemption"], 0)
        self.assertGreater(coverage["supervisor_addresses_1_7"], 0)

    def test_privilege_and_instruction_zero_assignment_fault_fields(self):
        cases = [case for case in self.harness.build_directed_cases()
                 if case.name.startswith(("privilege", "instruction_zero"))]
        report = self.harness.run(cases)
        self.assertEqual(report["mismatches"], [])
        coverage = report["equivalence"]["coverage"]
        self.assertGreater(coverage["privilege_denied"], 0)
        self.assertGreater(coverage["privilege_cause"], 0)
        self.assertGreater(coverage["instruction_cause"], 0)
        self.assertGreater(coverage["instruction_zero_assignment"], 0)

    def test_gate_level_spot_checks_for_fault_descriptors(self):
        operand = EquivalenceCase(
            name="spot_operand", kind="operand", address=5,
            state=RegisterState(rz=1), supervisor=False,
            start_k=MASK15, right=True)
        out = evaluate_case(self.harness, operand)
        self.assertIs(out["fault_valid"], Logic.ONE)
        self.assertIs(out["allowed"], Logic.ZERO)
        self.assertEqual(bus_value(out, "reason_code", 2), 1)
        self.assertEqual(bus_value(out, "cause", CAUSE_WIDTH), 0x80000)
        self.assertEqual(bus_value(out, "vector", VECTOR_WIDTH), 0x140)
        self.assertEqual(bus_value(out, "return_word", RETURN_WIDTH), 0)
        self.assertEqual(bus_value(out, "saved_flags", FLAGS_WIDTH), 0x300)
        self.assertEqual(bus_value(out, "access_code", 2), 2)

        closed = tuple(0 if page == 2 else page for page in range(32))
        instruction = EquivalenceCase(
            name="spot_instruction", kind="instruction",
            address=2 * PAGE_WORDS + 9,
            state=RegisterState(rp=closed), supervisor=False,
            right_half=True, start_k=MASK15)
        out = evaluate_case(self.harness, instruction)
        self.assertEqual(bus_value(out, "cause", CAUSE_WIDTH), 0x2000)
        self.assertEqual(bus_value(out, "return_word", RETURN_WIDTH), 0)
        self.assertEqual(bus_value(out, "saved_flags", FLAGS_WIDTH), 0x200)
        self.assertEqual(bus_value(out, "access_code", 2), 1)

        privilege = EquivalenceCase(
            name="spot_privilege", kind="privilege", address=None,
            state=RegisterState(), supervisor=False, privileged=True,
            start_k=0o1000, right=False)
        out = evaluate_case(self.harness, privilege)
        self.assertEqual(bus_value(out, "cause", CAUSE_WIDTH), 0x1000)
        self.assertEqual(bus_value(out, "return_word", RETURN_WIDTH), 0o1000)
        self.assertEqual(bus_value(out, "saved_flags", FLAGS_WIDTH), 0x100)
        self.assertIs(out["access_valid"], Logic.ZERO)

    def test_zero_operand_and_panel_direct_paths(self):
        zero = EquivalenceCase(
            name="spot_zero", kind="operand", address=0,
            state=RegisterState(rz=1, m17=3), supervisor=False)
        out = evaluate_case(self.harness, zero)
        self.assertIs(out["zero_operand"], Logic.ONE)
        self.assertIs(out["allowed"], Logic.ONE)
        self.assertIs(out["fault_valid"], Logic.ZERO)
        self.assertIs(out["physical_valid"], Logic.ZERO)
        self.assertEqual(bus_value(out, "cause", CAUSE_WIDTH), 0)

        remapped = (17,) + IDENTITY_RP[1:]
        panel = EquivalenceCase(
            name="spot_panel", kind="operand", address=5,
            state=RegisterState(rz=1, rp=remapped, m17=1), supervisor=True)
        out = evaluate_case(self.harness, panel)
        self.assertIs(out["allowed"], Logic.ONE)
        self.assertIs(out["panel_register"], Logic.ONE)
        self.assertIs(out["physical_valid"], Logic.ZERO)
        self.assertIs(out["rz_protected"], Logic.ONE)

    def test_supervisor_modes_are_one_resolved_flag(self):
        inputs0 = decision_inputs(
            address=5, pages=IDENTITY_RP, protection=1, m17=0,
            supervisor=0, kind=KIND_OPERAND)
        inputs1 = decision_inputs(
            address=5, pages=IDENTITY_RP, protection=1, m17=0,
            supervisor=1, kind=KIND_OPERAND)
        inputs2 = decision_inputs(
            address=5, pages=IDENTITY_RP, protection=1, m17=0,
            supervisor=2, kind=KIND_OPERAND)
        self.assertEqual(inputs0["supervisor"], 0)
        self.assertEqual(inputs1["supervisor"], 1)
        self.assertEqual(inputs2["supervisor"], 1)

    def test_x_and_z_inputs_are_not_coerced_to_zero(self):
        inputs = decision_inputs(
            address=5, pages=IDENTITY_RP, protection=1, m17=0,
            supervisor=False, kind=KIND_OPERAND)
        for unknown in (Logic.X, Logic.Z):
            perturbed = dict(inputs, supervisor=unknown)
            out = self.harness.circuit.evaluate(perturbed)
            self.assertIs(out["fault_valid"], Logic.X, unknown)
            with self.assertRaises(ValueError):
                bus_value(out, "cause", CAUSE_WIDTH)

        fault_inputs = decision_inputs(
            address=PAGE_WORDS + 5, pages=IDENTITY_RP, protection=1 << 1,
            m17=0, supervisor=False, kind=KIND_OPERAND, start_k=0)
        fault_inputs["start150"] = Logic.X
        out = self.harness.circuit.evaluate(fault_inputs)
        with self.assertRaises(ValueError):
            bus_value(out, "return_word", RETURN_WIDTH)


class HarnessCareTests(unittest.TestCase):
    def setUp(self):
        self.bank = RegisterBank(IntCell)
        self.bank.register("RZ").clock(0xA5A5A5A5)
        for page in range(32):
            self.bank.register("RP", page).clock((page * 7 + 3) % 32)
        self.bank.register("M17").clock(0x0321)
        self.bank.register("K").clock(0o1777)
        self.bank.register("H").clock(1)
        self.before = self.bank.snapshot()

    def test_borrowed_bank_is_restored_and_run_is_repeatable(self):
        harness = ProtectionDecisionNetlist(bank=self.bank, random_cases=24)
        self.assertEqual(self.bank.snapshot(), self.before)
        cases = harness.build_directed_cases()[:16]
        first = harness.run(cases)
        self.assertEqual(self.bank.snapshot(), self.before)
        self.assertEqual(first["mismatches"], [])
        self.assertEqual(first["bank_source"], "caller_supplied")
        second = harness.run(cases)
        self.assertEqual(self.bank.snapshot(), self.before)
        self.assertEqual(first["compared"], second["compared"])
        self.assertEqual(first["cases"], second["cases"])
        self.assertEqual(second["mismatches"], [])
        self.assertEqual(len(second["restore_checks"]), 1)
        self.assertTrue(all(record["ok"]
                            for record in second["restore_checks"]))

    def test_unsupported_kind_and_out_of_range_address_are_refused(self):
        harness = ProtectionDecisionNetlist(bank=self.bank)
        unsupported = EquivalenceCase(
            name="bad_kind", kind="unsupported", address=5,
            state=RegisterState())
        with self.assertRaisesRegex(ValueError, "unsupported case kind"):
            harness.run([unsupported])
        bad_address = EquivalenceCase(
            name="bad_address", kind="operand", address=1 << 15,
            state=RegisterState())
        with self.assertRaisesRegex(ValueError, "outside"):
            harness.run([bad_address])
        self.assertEqual(self.bank.snapshot(), self.before)

    def test_disagreement_is_recorded_without_patching_the_oracle(self):
        harness = ProtectionDecisionNetlist(bank=self.bank)
        case = EquivalenceCase(
            name="injected", kind="operand", address=5,
            state=RegisterState(rz=1), supervisor=False)
        original = harness._oracle

        def broken(requested):
            expected = original(requested)
            expected["cause"] = 0x123
            return expected

        with patch.object(harness, "_oracle", broken):
            report = harness.run([case])
        self.assertEqual(self.bank.snapshot(), self.before)
        self.assertGreater(report["mismatch_count"], 0)
        records = [item for item in report["mismatches"]
                   if item["field"] == "cause"]
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["expected"], 0x123)
        self.assertEqual(records[0]["observed"], 0x80000)
        harness.reset()
        self.assertEqual(harness.report()["mismatches"], [])


if __name__ == "__main__":
    unittest.main()
