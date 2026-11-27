"""Targeted tests for the explicit interrupt delivery NAND network."""
import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from interrupt_controller import (  # noqa: E402
    EXTERNAL, EXTERNAL_VECTOR, MAIN, PERIPHERAL, PERIPHERAL_INTERRUPT,
    TIMER_INTERRUPT,
)
from interrupt_delivery import (  # noqa: E402
    INTERNAL_VECTOR, InterruptDelivery, UnsupportedDelivery,
)
from interrupt_delivery_netlist import (  # noqa: E402
    SCHEMA, SIGNAL_WIDTH, InterruptDeliveryNetlist,
    UnsupportedNetlistVector, build_circuit, check_vector, make_inputs, probe,
)
from netlist import Logic, bus_value  # noqa: E402
from protection import (  # noqa: E402
    CAUSE_INSTRUCTION_PROTECTION, MATHEMATICAL, ProtectionBlock,
    ProtectionFault,
)
from supervisor_block import SupervisorBlock  # noqa: E402


class CircuitShapeTests(unittest.TestCase):
    def test_build_circuit_is_fresh_and_acyclic(self):
        first, second = build_circuit(), build_circuit()
        self.assertIsNot(first, second)
        self.assertIsNot(first.inputs["vector0"], second.inputs["vector0"])
        self.assertEqual(first.resources(), second.resources())
        outputs = {gate.y.index for gate in first.gates}
        self.assertEqual(len(outputs), len(first.gates))
        for gate in first.gates:
            self.assertLess(gate.a.index, gate.y.index)
            self.assertLess(gate.b.index, gate.y.index)
        exported = first.export()
        self.assertEqual(exported["schema"], "besm6-nand-netlist-v1")
        self.assertTrue(all(g["type"] == "NAND2" for g in exported["gates"]))
        self.assertFalse(exported["physical_pinout_verified"])

    def test_resources_match_the_built_gates(self):
        net = InterruptDeliveryNetlist()
        resources = net.resources()
        self.assertEqual(resources["part"], "K155LA3")
        self.assertEqual(resources["sections_per_package"], 4)
        self.assertEqual(resources["nand_gates"], len(net.circuit.gates))
        self.assertEqual(resources["packages"],
                         (resources["nand_gates"] + 3) // 4)
        self.assertEqual(resources["unused_nand_sections"],
                         resources["packages"] * 4 - resources["nand_gates"])
        self.assertEqual(resources["depth"],
                         net.circuit.resources()["max_logic_depth"])


class VectorDecisionTests(unittest.TestCase):
    def test_vector_140_enabled_and_141_explicitly_rejected(self):
        net = InterruptDeliveryNetlist()
        internal = net.probe(vector=INTERNAL_VECTOR)
        external = net.probe(vector=EXTERNAL_VECTOR)
        self.assertEqual(internal["vector_ok"], 1)
        self.assertEqual(internal["vector_141"], 0)
        self.assertEqual(internal["unsupported_vector"], 0)
        self.assertEqual(internal["entry_enable"], 1)
        self.assertEqual(external["vector_ok"], 0)
        self.assertEqual(external["vector_141"], 1)
        self.assertEqual(external["unsupported_vector"], 1)
        self.assertEqual(external["entry_enable"], 0)
        self.assertEqual(external["latch_cause"], 0)
        self.assertEqual(check_vector(INTERNAL_VECTOR), INTERNAL_VECTOR)
        with self.assertRaises(UnsupportedNetlistVector) as caught:
            check_vector(EXTERNAL_VECTOR, PERIPHERAL)
        self.assertEqual(caught.exception.vector, 0x141)
        self.assertEqual(caught.exception.source, PERIPHERAL)

    def test_stop_policy_matches_supervisor(self):
        net = InterruptDeliveryNetlist()
        cases = (
            (0, 0x000, True),
            (1 << 21, 0x004, False),
            (1 << 21, 0x004, True),
            (1 << 22, 0x008, False),
            (1 << 20, 0x008, True),
            (1 << 14, 0x008, True),
            ((1 << 21) | (1 << 20), 0x004, False),
            ((3 << 20), 0x00C, False),
            (1 << 13, 0x004, True),
        )
        for signal, status, blocked in cases:
            with self.subTest(signal=signal, status=status, blocked=blocked):
                supervisor = SupervisorBlock()
                supervisor.status = status
                supervisor.arithmetic_stop_blocked = blocked
                expected = supervisor.stop_decision(signal)
                got = net.probe(signal=signal, status=status,
                                arith_blocked=blocked)
                self.assertEqual(got["arithmetic"],
                                 int(expected["arithmetic"]))
                self.assertEqual(got["control"], int(expected["control"]))
                self.assertEqual(got["halt"], int(expected["halt"]))

    def test_latch_cause_is_a_gated_value_not_storage(self):
        net = InterruptDeliveryNetlist()
        cause = (1 << 21) | (1 << 13) | (1 << 39)
        admitted = net.probe(signal=cause)
        self.assertEqual(admitted["latch_cause"], cause)
        halted = net.probe(signal=cause, status=0x004, arith_blocked=False)
        self.assertEqual(halted["latch_cause"], 0)
        self.assertEqual(halted["halt_entry"], 1)
        refused = net.probe(signal=cause, vector=EXTERNAL_VECTOR)
        self.assertEqual(refused["latch_cause"], 0)
        self.assertEqual(refused["unsupported_vector"], 1)
        absent = net.probe(signal=cause, request_present=False)
        self.assertEqual(absent["entry_enable"], 0)
        self.assertEqual(absent["latch_cause"], 0)

    def test_x_and_z_are_not_converted_to_zero(self):
        circuit = build_circuit()
        vector_inputs = make_inputs(INTERNAL_VECTOR, 1 << 20, 0, True)
        vector_inputs["vector0"] = "X"
        raw = circuit.evaluate(vector_inputs)
        self.assertIs(raw["vector_ok"], Logic.X)
        self.assertIs(raw["unsupported_vector"], Logic.X)
        signal_inputs = make_inputs(INTERNAL_VECTOR, 0, 0, True)
        signal_inputs["signal5"] = "Z"
        raw = circuit.evaluate(signal_inputs)
        self.assertIs(raw["latch_cause5"], Logic.X)
        with self.assertRaises(ValueError):
            bus_value(raw, "latch_cause", SIGNAL_WIDTH)


class CanonicalCrossCheckTests(unittest.TestCase):
    def test_main_request_is_delivered_and_compared(self):
        net = InterruptDeliveryNetlist()
        record = net.compare_controller(MAIN, 1 << 20)
        self.assertEqual(record["outcome"], "delivered")
        self.assertEqual(record["vector"], INTERNAL_VECTOR)
        self.assertEqual(record["fields"]["entry_enable"]["observed"], 1)
        self.assertEqual(record["fields"]["latch_cause"]["observed"], 1 << 20)
        report = net.report()
        self.assertEqual(report["mismatches"], [])
        self.assertGreater(report["compared"], 0)

    def test_peripheral_and_external_are_explicitly_rejected(self):
        net = InterruptDeliveryNetlist()
        for source, bits, extra in (
                (PERIPHERAL, 1, {"mask": 1}), (EXTERNAL, TIMER_INTERRUPT, {})):
            with self.subTest(source=source):
                record = net.compare_controller(source, bits, **extra)
                self.assertEqual(record["outcome"], "unsupported")
                self.assertEqual(record["vector"], 0x141)
                self.assertEqual(
                    record["fields"]["unsupported_vector"]["observed"], 1)
                self.assertEqual(record["fields"]["entry_enable"]["observed"], 0)
                self.assertEqual(record["fields"]["latch_cause"]["observed"], 0)
        report = net.report()
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["outcomes"]["unsupported"], 2)

    def test_refusal_neither_acknowledges_nor_enters_supervisor(self):
        class Recorder(SupervisorBlock):
            def __init__(self):
                super().__init__()
                self.entries = []

            def accept_internal_interrupt(self, signal, return_word, flags):
                self.entries.append((signal, return_word, flags))
                return super().accept_internal_interrupt(signal, return_word,
                                                         flags)

        supervisor = Recorder()
        supervisor.status = 0
        delivery = InterruptDelivery(supervisor=supervisor)
        controller = delivery.controller
        controller.set_external_mask(PERIPHERAL_INTERRUPT)
        controller.set_peripheral_mask(1)
        controller.raise_peripheral(1)
        with self.assertRaises(UnsupportedDelivery) as caught:
            delivery.deliver_interrupt(return_word=0o100, saved_flags=0x300)
        self.assertEqual(caught.exception.vector, 0x141)
        self.assertEqual(supervisor.entries, [])
        self.assertEqual(controller.peripheral_pending(), 1)
        self.assertEqual(supervisor.internal_interrupts, 0)
        self.assertEqual(delivery.report()["unsupported"],
                         {"peripheral:0x141": 1})
        self.assertEqual(probe(vector=0x141)["unsupported_vector"], 1)

    def test_protection_fault_is_delivered_and_compared(self):
        net = InterruptDeliveryNetlist()
        supervisor = SupervisorBlock()
        supervisor.status = 0
        supervisor.mode = MATHEMATICAL
        protection = ProtectionBlock(bank=supervisor.registers,
                                     supervisor=supervisor)
        fault = protection.evaluate_instruction(
            0x0400, supervisor=False, start_k=0o100).fault
        self.assertIsNotNone(fault)
        record = net.compare_fault(fault)
        self.assertEqual(record["outcome"], "delivered")
        self.assertEqual(record["fields"]["latch_cause"]["observed"],
                         CAUSE_INSTRUCTION_PROTECTION)
        rejected = ProtectionFault(
            address=fault.address, page=fault.page, access=fault.access,
            cause=fault.cause, vector=EXTERNAL_VECTOR,
            return_word=fault.return_word, saved_flags=fault.saved_flags)
        record = net.compare_fault(rejected)
        self.assertEqual(record["outcome"], "unsupported")
        self.assertEqual(record["fields"]["entry_enable"]["observed"], 0)
        self.assertEqual(net.report()["mismatches"], [])

    def test_halt_policy_and_blocking_are_compared(self):
        net = InterruptDeliveryNetlist()
        halted = net.compare_signal(1 << 21, status=0x004,
                                    arith_blocked=False)
        self.assertEqual(halted["outcome"], "halted")
        self.assertEqual(halted["fields"]["halt"]["observed"], 1)
        self.assertEqual(halted["fields"]["entry_enable"]["observed"], 0)
        self.assertEqual(halted["fields"]["latch_cause"]["observed"], 0)
        admitted = net.compare_signal(1 << 21, status=0x004,
                                      arith_blocked=True)
        self.assertEqual(admitted["outcome"], "delivered")
        self.assertEqual(admitted["fields"]["entry_enable"]["observed"], 1)
        self.assertEqual(net.report()["mismatches"], [])

    def test_no_request_is_an_explicit_idle_observation(self):
        net = InterruptDeliveryNetlist()
        record = net.compare_controller(MAIN, 0)
        self.assertEqual(record["outcome"], "idle")
        self.assertEqual(record["fields"]["entry_enable"]["observed"], 0)
        self.assertEqual(record["fields"]["latch_cause"]["observed"], 0)
        self.assertEqual(net.report()["outcomes"]["idle"], 1)
        self.assertEqual(net.report()["mismatches"], [])

    def test_acknowledge_and_retain_stay_with_the_controller(self):
        net = InterruptDeliveryNetlist()
        for acknowledge in (True, False):
            with self.subTest(acknowledge=acknowledge):
                record = net.compare_controller(MAIN, 1 << 20,
                                                acknowledge=acknowledge)
                self.assertEqual(record["outcome"], "delivered")
        self.assertEqual(net.report()["mismatches"], [])
        self.assertEqual(net.report()["ack_retain_owner"], "InterruptController")
        self.assertFalse(any("ack" in name or "retain" in name
                             for name in net.circuit.inputs))
        self.assertFalse(any("ack" in name or "retain" in name
                             for name in net.circuit.outputs))

        supervisor = SupervisorBlock()
        supervisor.status = 0
        delivery = InterruptDelivery(supervisor=supervisor)
        controller = delivery.controller
        controller.raise_main((1 << 20) | (1 << 21))
        before = net.probe(signal=controller.main_pending())
        controller.ack(MAIN, retain_mask=1 << 21)
        self.assertEqual(controller.main_pending(), 1 << 21)
        self.assertEqual(net.probe(signal=controller.main_pending())["arithmetic"],
                         before["arithmetic"])
        self.assertEqual(net.probe(signal=(3 << 20)), before)

    def test_guest_handler_is_not_executed_and_bank_untouched(self):
        net = InterruptDeliveryNetlist()
        supervisor = SupervisorBlock()
        supervisor.registers.clock({("K", 0): 0o777, ("H", 0): 1,
                                    ("ApplyC", 0): 1})
        before = supervisor.registers.snapshot()
        net.compare_signal(1 << 20)
        self.assertEqual(supervisor.registers.snapshot(), before)

        supervisor.status = 0
        delivery = InterruptDelivery(supervisor=supervisor)
        snapshot = supervisor.registers.snapshot()
        result = delivery.deliver_signal(1 << 20, 0o100, 0x300)
        after = supervisor.registers.snapshot()
        changed = {name for name in snapshot if snapshot[name] != after[name]}
        self.assertEqual(changed, {"M17", "M23", "M27", "GRP"})
        self.assertEqual(result.transfer.k, INTERNAL_VECTOR)
        self.assertFalse(result.transfer.right)
        self.assertFalse(result.transfer.apply_c)
        self.assertEqual(net.report()["guest_handler"], "not executed")

    def test_reset_clears_observations_only(self):
        net = InterruptDeliveryNetlist()
        circuit = net.circuit
        net.compare_controller(MAIN, 1 << 20)
        net.compare_controller(PERIPHERAL, 1, mask=1)
        self.assertGreater(net.report()["compared"], 0)
        self.assertIs(net.reset(), net)
        report = net.report()
        self.assertEqual(report["compared"], 0)
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["cases"], 0)
        self.assertEqual(report["outcomes"],
                         {"delivered": 0, "halted": 0,
                          "unsupported": 0, "idle": 0})
        self.assertIs(net.circuit, circuit)
        self.assertEqual(net.probe(vector=INTERNAL_VECTOR)["entry_enable"], 1)

    def test_report_schema_and_resources(self):
        net = InterruptDeliveryNetlist()
        net.compare_signal(1 << 20)
        report = net.report()
        for key in ("schema", "block", "compared", "mismatches", "resources",
                    "assumptions", "unmodelled", "timing_status", "verified"):
            self.assertIn(key, report)
        self.assertEqual(report["schema"], SCHEMA)
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIs(report["verified"], False)
        self.assertEqual(report["mismatches"], [])
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        for key in ("nand_gates", "packages", "depth", "unused_nand_sections"):
            self.assertIn(key, report["resources"])
        self.assertEqual(report["resources"]["nand_gates"],
                         len(net.circuit.gates))


if __name__ == "__main__":
    unittest.main()
