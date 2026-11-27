"""Targeted tests for the explicit interrupt controller NAND reference graph."""
import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from interrupt_controller import (  # noqa: E402
    EXTERNAL, EXTERNAL_VECTOR, MAIN, MAIN_VECTOR, MASK24, MASK48, PERIPHERAL,
    PERIPHERAL_INTERRUPT, PERIPHERAL_VECTOR, WIRED_INTERRUPTS,
    WIRED_PERIPHERAL, InterruptController,
)
from interrupt_controller_netlist import (  # noqa: E402
    ACK_FIELDS, ACK_KINDS, ARBITRATION_FIELDS, SCHEMA, InterruptControllerNetlist,
    UnsupportedNetlistRequest, build_circuit, check_source, check_vector,
    irq_mask_evidence, make_inputs, notify_external, probe,
)
from netlist import Circuit, Logic, bus_value  # noqa: E402
from supervisor_block import SupervisorBlock  # noqa: E402
from uvu_block import UvuBlock  # noqa: E402

APPROVED_TEMP = Path("C:/Users/sysadm/AppData/Local/Temp/opencode")


class CircuitShapeTests(unittest.TestCase):
    def test_build_circuit_is_fresh_and_acyclic(self):
        first, second = build_circuit(), build_circuit()
        self.assertIsNot(first, second)
        self.assertIsNot(first.inputs["grp0"], second.inputs["grp0"])
        self.assertEqual(first.resources(), second.resources())
        outputs = [gate.y.index for gate in first.gates]
        self.assertEqual(len(outputs), len(set(outputs)))
        for gate in first.gates:
            self.assertLess(gate.a.index, gate.y.index)
            self.assertLess(gate.b.index, gate.y.index)
        self.assertEqual(len(first.inputs), 421)
        exported = first.export()
        self.assertEqual(exported["schema"], "besm6-nand-netlist-v1")
        self.assertTrue(all(gate["type"] == "NAND2"
                            for gate in exported["gates"]))
        self.assertFalse(exported["physical_pinout_verified"])

    def test_resources_match_gates_and_have_no_electrical_claims(self):
        net = InterruptControllerNetlist()
        resources = net.resources()
        gates = net.circuit.resources()
        self.assertEqual(resources["nand_gates"], len(net.circuit.gates))
        self.assertEqual(resources["nand_gates"], gates["nand_gates"])
        self.assertEqual(resources["packages"],
                         (resources["nand_gates"] + 3) // 4)
        self.assertEqual(resources["unused_nand_sections"],
                         resources["packages"] * 4 - resources["nand_gates"])
        self.assertEqual(resources["depth"], gates["max_logic_depth"])
        self.assertEqual(resources["part"], "K155LA3")
        self.assertEqual(resources["sections_per_package"], 4)
        for forbidden in ("ns", "MHz", "frequency", "gate_equivalent", "GE"):
            self.assertNotIn(forbidden, resources)

    def test_no_second_state_or_caller_reference(self):
        net = InterruptControllerNetlist()
        self.assertEqual(set(vars(net)), {
            "circuit", "_compared", "_mismatches", "_cases", "_outcomes"})
        for name in ("registers", "bank", "controller", "supervisor", "uvu"):
            self.assertFalse(hasattr(net, name))
        self.assertIsInstance(net.circuit, Circuit)


class CircuitBehaviourTests(unittest.TestCase):
    def test_irq_mask_view_and_explicit_gated_variant(self):
        circuit = build_circuit()
        plain = probe(circuit=circuit, grp=0x300, irq_mask=0)
        self.assertEqual(plain["main_masked"], 0)
        self.assertEqual(plain["main_candidate"], 0x300)
        self.assertEqual(plain["select_main"], 1)
        gated = probe(circuit=circuit, grp=0x300, irq_mask=0x100,
                      main_mask_gates=True)
        self.assertEqual(gated["main_masked"], 0x100)
        self.assertEqual(gated["main_candidate"], 0x100)
        supervisor = SupervisorBlock()
        supervisor.set_irq_mask(0x100)
        supervisor.latch_internal_cause(0x300)
        self.assertEqual(supervisor.masked_interrupts(), 0x100)
        self.assertEqual(gated["main_masked"],
                         supervisor.masked_interrupts())

    def test_fold_in_bit36_and_external_mask_gate(self):
        circuit = build_circuit()
        folded = probe(circuit=circuit, prp=0b101, prp_mask=0b101,
                       ext=PERIPHERAL_INTERRUPT | (1 << 39),
                       ext_mask=PERIPHERAL_INTERRUPT | (1 << 39))
        self.assertEqual(folded["fold_bit36"], 1)
        self.assertEqual(folded["external_pending"],
                         PERIPHERAL_INTERRUPT | (1 << 39))
        # The aggregate bit is accounted for by the peripheral source only.
        self.assertEqual(folded["external_arbitration"], 1 << 39)
        self.assertEqual(folded["peripheral_arbitration"], 0b101)
        self.assertEqual(folded["select_peripheral"], 1)
        self.assertEqual(notify_external(PERIPHERAL_INTERRUPT, 0, 0), 0)
        self.assertEqual(notify_external(0, 1, 1), PERIPHERAL_INTERRUPT)

    def test_external_blocked_suppresses_delivery_not_pending(self):
        net = InterruptControllerNetlist()
        blocked = net.probe(ext=1 << 39, ext_mask=1 << 39, status=0x400)
        self.assertEqual(blocked["external_blocked"], 1)
        self.assertEqual(blocked["external_pending"], 1 << 39)
        self.assertEqual(blocked["external_present"], 0)
        self.assertEqual(blocked["select_external"], 0)
        unblocked = net.probe(ext=1 << 39, ext_mask=1 << 39, status=0)
        self.assertEqual(unblocked["select_external"], 1)
        peripheral_blocked = net.probe(prp=1, prp_mask=1,
                                       ext_mask=PERIPHERAL_INTERRUPT,
                                       status=0x400)
        self.assertEqual(peripheral_blocked["peripheral_pending"], 1)
        self.assertEqual(peripheral_blocked["select_peripheral"], 0)

    def test_vectors_are_distinct_and_unknown_vectors_are_refused(self):
        net = InterruptControllerNetlist()
        internal = net.compare_case(case="internal", grp=1 << 21, status=0)
        external = net.compare_case(case="external", ext=1 << 39,
                                    ext_mask=1 << 39)
        self.assertEqual(internal["fields"]["vector_140"]["observed"], 1)
        self.assertEqual(internal["fields"]["vector_141"]["observed"], 0)
        self.assertEqual(external["fields"]["vector_140"]["observed"], 0)
        self.assertEqual(external["fields"]["vector_141"]["observed"], 1)
        self.assertEqual(external["fields"]["vector_match"]["observed"], 1)
        self.assertEqual(check_vector(MAIN_VECTOR), MAIN_VECTOR)
        self.assertEqual(check_vector(EXTERNAL_VECTOR), EXTERNAL_VECTOR)
        self.assertEqual((MAIN_VECTOR, EXTERNAL_VECTOR, PERIPHERAL_VECTOR),
                         (0x140, 0x141, 0x141))
        with self.assertRaises(UnsupportedNetlistRequest):
            check_vector(0o777)
        with self.assertRaises(UnsupportedNetlistRequest):
            net.probe(vector=0o777)
        with self.assertRaises(UnsupportedNetlistRequest):
            make_inputs(vector=EXTERNAL_VECTOR + 1)
        with self.assertRaises(UnsupportedNetlistRequest):
            check_source("bogus")

    def test_stop_policy_is_classified_and_suppresses_ack(self):
        net = InterruptControllerNetlist()
        halted = net.compare_case(case="halted", grp=1 << 21, status=0x004,
                                  arith_blocked=False)
        fields = halted["fields"]
        self.assertEqual(fields["arithmetic"]["observed"], 1)
        self.assertEqual(fields["halt"]["observed"], 1)
        self.assertEqual(fields["stop_selected"]["observed"], 1)
        self.assertEqual(fields["next_grp"]["observed"], 1 << 21)
        admitted = net.compare_case(case="admitted", grp=1 << 21,
                                    status=0x004, arith_blocked=True)
        self.assertEqual(admitted["fields"]["halt"]["observed"], 0)
        self.assertEqual(admitted["fields"]["next_grp"]["observed"], 0)
        self.assertEqual(net.report()["mismatches"], [])

    def test_x_and_z_inputs_are_never_converted_to_zero(self):
        circuit = build_circuit()
        inputs = make_inputs(grp=1 << 21, status=0)
        inputs["grp21"] = "X"
        raw = circuit.evaluate(inputs)
        self.assertIs(raw["main_candidate21"], Logic.X)
        self.assertIs(raw["main_present"], Logic.X)
        self.assertIs(raw["select_main"], Logic.X)
        with self.assertRaises(ValueError):
            bus_value(raw, "main_candidate", 48)
        with self.assertRaises(ValueError):
            probe(circuit=circuit, grp=1 << 21, levels={"grp21": "Z"})
        external = make_inputs(ext=1 << 39, ext_mask=1 << 39)
        external["ext39"] = "Z"
        raw_external = circuit.evaluate(external)
        self.assertIs(raw_external["external_pending39"], Logic.X)
        self.assertIs(raw_external["external_arbitration39"], Logic.X)
        with self.assertRaises(UnsupportedNetlistRequest):
            make_inputs(levels={"unknown_pin": "X"})
        with self.assertRaises(UnsupportedNetlistRequest):
            InterruptControllerNetlist().compare_case(levels={"grp0": "X"})

    def test_invalid_inputs_are_refused_not_skipped(self):
        net = InterruptControllerNetlist()
        with self.assertRaises(ValueError):
            make_inputs(grp=1 << 48)
        with self.assertRaises(ValueError):
            make_inputs(prp=1 << 24)
        with self.assertRaises(ValueError):
            make_inputs(status=0x20)
        with self.assertRaises(ValueError):
            make_inputs(status=0x8000)
        with self.assertRaises(ValueError):
            make_inputs(take=2)
        with self.assertRaises(TypeError):
            make_inputs(ext_mask=True)
        with self.assertRaises(UnsupportedNetlistRequest):
            net.compare_ack("port035")
        with self.assertRaises(TypeError):
            net.probe(circuit=object())


class CanonicalCrossCheckTests(unittest.TestCase):
    def test_directed_boundary_and_pseudorandom_vectors(self):
        net = InterruptControllerNetlist()
        net.compare_directed()
        net.compare_boundaries()
        net.compare_pseudorandom(samples=96)
        report = net.report()
        self.assertEqual(report["mismatches"], [])
        self.assertGreater(report["cases"], 50)
        self.assertGreater(report["compared"], 2000)
        for outcome in ("main", "peripheral", "external", "idle"):
            self.assertGreater(report["outcomes"][outcome], 0)

    def test_all_acknowledge_paths_match_private_controller(self):
        net = InterruptControllerNetlist()
        records = net.compare_acks()
        self.assertEqual({record["outcome"] for record in records},
                         set(ACK_KINDS))
        for record in records:
            for field in ACK_FIELDS:
                self.assertEqual(record["fields"][field]["expected"],
                                 record["fields"][field]["observed"])
        self.assertEqual(net.report()["mismatches"], [])

    def test_uvu_register_and_port_views_agree_with_the_graph(self):
        net = InterruptControllerNetlist()

        uvu = UvuBlock()
        uvu.observe_register(30, MASK48, write=True)
        uvu.raise_external((1 << 39) | (1 << 24))
        record = net.compare_ack("reg31", ext=(1 << 39) | (1 << 24),
                                 ext_mask=MASK48, value=0)
        uvu.observe_register(31, value=0, write=True)
        self.assertEqual(uvu.pending_external(), 1 << 24)
        self.assertEqual(record["fields"]["next_ext_pending"]["observed"],
                         uvu.pending_external())

        uvu = UvuBlock()
        causes = (1 << 39) | (1 << 28)
        uvu.raise_external(causes)
        record = net.compare_ack("reg30", ext=causes, ext_mask=0,
                                 value=1 << 39)
        uvu.observe_register(30, value=1 << 39, write=True)
        self.assertEqual(uvu.pending_external(), 1 << 39)
        self.assertEqual(record["fields"]["next_ext_mask"]["observed"],
                         1 << 39)
        self.assertEqual(record["fields"]["next_ext_pending"]["observed"],
                         uvu.pending_external())

        uvu = UvuBlock()
        uvu.observe_register(30, MASK48, write=True)
        uvu.set_mask(1)
        uvu.raise_external(1 << 39)
        uvu.raise_interrupt(0)
        record = net.compare_ack("port030", prp=1, prp_mask=1,
                                 ext=1 << 39, ext_mask=MASK48, value=0)
        uvu.observe_device(0o030, value=0, write=True)
        self.assertEqual(uvu.masked_requests(), 0)
        self.assertEqual(uvu.pending_external(), 1 << 39)
        self.assertEqual(record["fields"]["next_prp_pending"]["observed"], 0)
        self.assertEqual(record["fields"]["next_ext_pending"]["observed"],
                         1 << 39)

        uvu = UvuBlock()
        uvu.set_mask(0)
        uvu.raise_interrupt(0)
        record = net.compare_ack("port034", prp=1, prp_mask=0, value=1)
        uvu.observe_device(0o034, value=1, write=True)
        self.assertEqual(uvu.masked_requests(), 1)
        self.assertEqual(record["fields"]["next_prp_pending"]["observed"], 1)
        self.assertEqual(record["fields"]["next_fold_bit36"]["observed"], 1)
        self.assertEqual(net.report()["mismatches"], [])

    def test_mismatches_are_recorded_with_case_field_and_values(self):
        class BiasedNet(InterruptControllerNetlist):
            def probe(self, **kwargs):
                decision = super().probe(**kwargs)
                decision["select_main"] ^= 1
                decision["halt"] = 1 - decision["halt"]
                return decision

        net = BiasedNet()
        record = net.compare_case(case="biased", grp=1 << 21, status=0)
        self.assertIn("select_main", record["fields"])
        mismatches = net.report()["mismatches"]
        self.assertEqual({item["field"] for item in mismatches},
                         {"select_main", "halt"})
        for item in mismatches:
            self.assertEqual(item["case"], "biased")
            self.assertEqual(item["kind"], "arbitration")
            self.assertNotEqual(item["expected"], item["observed"])
        self.assertEqual(net.report()["compared"], len(ARBITRATION_FIELDS))

    def test_caller_state_and_guest_handler_are_untouched(self):
        caller = InterruptController(status=0)
        caller.set_irq_mask(0x300)
        caller.raise_main(1 << 21)
        caller.set_external_mask(PERIPHERAL_INTERRUPT)
        caller.set_peripheral_mask(1)
        caller.raise_peripheral(1)
        before_bank = caller.registers.snapshot()
        before_report = caller.report()

        supervisor = SupervisorBlock()
        supervisor.registers.clock({("K", 0): 0o777, ("H", 0): 1,
                                    ("ApplyC", 0): 1})
        entries = []
        original = supervisor.accept_internal_interrupt

        def recorder(*args):
            entries.append(args)
            return original(*args)

        supervisor.accept_internal_interrupt = recorder
        supervisor_bank = supervisor.registers.snapshot()

        net = InterruptControllerNetlist()
        net.compare_directed()
        net.compare_acks()
        net.compare_pseudorandom(samples=8)
        root = APPROVED_TEMP if APPROVED_TEMP.is_dir() else None
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            net.export(Path(tmp) / "observe.json")

        self.assertEqual(caller.registers.snapshot(), before_bank)
        self.assertEqual(caller.report(), before_report)
        self.assertEqual(supervisor.registers.snapshot(), supervisor_bank)
        self.assertEqual(entries, [])
        self.assertEqual(net.report()["guest_handler"], "not executed")
        self.assertEqual(net.report()["state_owner"],
                         "canonical InterruptController shared RegisterBank")


class ReportTests(unittest.TestCase):
    def test_report_schema_shape_and_no_verified_claim(self):
        net = InterruptControllerNetlist()
        net.compare_case(grp=1 << 21, status=0)
        report = net.report()
        for key in ("schema", "block", "compared", "mismatches", "resources",
                    "assumptions", "unmodelled", "timing_status", "verified"):
            self.assertIn(key, report)
        self.assertEqual(report["schema"], SCHEMA)
        self.assertEqual(report["schema"], "besm6-interrupt-controller-netlist-v1")
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIs(report["verified"], False)
        self.assertEqual(report["mismatches"], [])
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertEqual(report["vectors"]["internal"], 0x140)
        self.assertEqual(report["vectors"]["external"], 0x141)
        self.assertEqual(report["wired"]["external"], WIRED_INTERRUPTS)
        self.assertEqual(report["wired"]["peripheral"], WIRED_PERIPHERAL)

    def test_irq_mask_evidence_from_registry_and_supervisor(self):
        evidence = irq_mask_evidence()
        self.assertEqual(evidence["status"], "partial")
        self.assertEqual(evidence["owner"], "interrupt.main")
        self.assertEqual(evidence["bits"], 48)
        self.assertEqual(evidence["view"], "GRP & IRQ_MASK")
        self.assertEqual(evidence["supervisor_internal_vector"], MAIN_VECTOR)
        self.assertEqual(evidence["supervisor_external_vector"],
                         EXTERNAL_VECTOR)
        self.assertEqual(InterruptControllerNetlist().report()["irq_mask"],
                         evidence)

    def test_reset_clears_observations_but_keeps_the_circuit(self):
        net = InterruptControllerNetlist()
        circuit = net.circuit
        net.compare_case(grp=1 << 21, status=0)
        net.compare_ack("reg31", ext=1 << 39, ext_mask=MASK48)
        self.assertGreater(net.report()["compared"], 0)
        self.assertIs(net.reset(), net)
        report = net.report()
        self.assertEqual(report["compared"], 0)
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["cases"], 0)
        self.assertEqual(report["outcomes"],
                         {"main": 0, "peripheral": 0, "external": 0,
                          "idle": 0})
        self.assertIs(net.circuit, circuit)
        self.assertEqual(net.probe(grp=1 << 21)["select_main"], 1)

    def test_verify_is_deterministic_and_export_is_create_only(self):
        first = InterruptControllerNetlist()
        second = InterruptControllerNetlist()
        first.verify()
        second.verify()
        self.assertEqual(first.report(), second.report())
        root = APPROVED_TEMP if APPROVED_TEMP.is_dir() else None
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            one = Path(tmp) / "one.json"
            two = Path(tmp) / "two.json"
            self.assertEqual(first.export(one), one)
            self.assertEqual(first.export(two), two)
            self.assertEqual(one.read_bytes(), two.read_bytes())
            text = one.read_text(encoding="utf-8")
            self.assertIn('"schema": "besm6-interrupt-controller-netlist-v1"',
                          text)
            self.assertIn('"timing_status": "unknown"', text)
            with self.assertRaises(FileExistsError):
                first.export(one)
            self.assertEqual(first.report(), second.report())


if __name__ == "__main__":
    unittest.main()
