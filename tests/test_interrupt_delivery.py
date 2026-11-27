import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from error_control import ARITHMETIC_CAUSE_MASK  # noqa: E402
from interrupt_controller import (  # noqa: E402
    EXTERNAL_VECTOR, MAIN, PERIPHERAL, PERIPHERAL_INTERRUPT, TIMER_INTERRUPT,
    InterruptDelivery as ControllerDelivery,
)
from interrupt_delivery import (  # noqa: E402
    INTERNAL_VECTOR, InterruptDelivery, UnsupportedDelivery, cause_names,
)
from protection import (  # noqa: E402
    CAUSE_ILLEGAL_INSTRUCTION, CAUSE_INSTRUCTION_PROTECTION,
    CAUSE_OPERAND_PROTECTION, MATHEMATICAL, ProtectionBlock,
)
from supervisor_block import INTERRUPT, SupervisorBlock, SupervisorHalt  # noqa: E402


class SpySupervisor(SupervisorBlock):
    """Record supervisor entries to prove a refusal never enters the guard."""

    def __init__(self):
        super().__init__()
        self.entries = []

    def accept_internal_interrupt(self, signal, return_word, saved_flags):
        self.entries.append((signal, return_word, saved_flags))
        return super().accept_internal_interrupt(signal, return_word, saved_flags)


def make_delivery(status=0):
    supervisor = SupervisorBlock()
    supervisor.status = status
    delivery = InterruptDelivery(supervisor=supervisor)
    return delivery, supervisor, delivery.controller


def make_protection_delivery(status=0):
    supervisor = SupervisorBlock()
    supervisor.status = status
    supervisor.mode = MATHEMATICAL
    delivery = InterruptDelivery(supervisor=supervisor)
    return delivery, supervisor, ProtectionBlock(
        bank=supervisor.registers, supervisor=supervisor)


class SourceContractTests(unittest.TestCase):
    def test_vectors_encodings_and_stop_policy_are_source_backed(self):
        self.assertEqual(INTERNAL_VECTOR, 0x140)
        self.assertEqual(EXTERNAL_VECTOR, 0x141)
        self.assertEqual(ARITHMETIC_CAUSE_MASK, (1 << 21) | (1 << 22))
        report = make_delivery()[0].report()
        self.assertEqual(report["vectors"]["internal"], 0x140)
        self.assertEqual(report["vectors"]["external"], 0x141)
        self.assertEqual(report["vectors"]["peripheral"], 0x141)
        self.assertEqual(report["stop_policy"]["arithmetic_causes"], "0x600000")
        self.assertEqual(report["stop_policy"]["control_causes"], "0x104000")
        self.assertEqual(report["stop_policy"]["flags"]["StopOnInternalInterrupt"],
                         "0x004")
        self.assertEqual(report["timing_status"], "unknown")
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])

    def test_cause_encodings_match_supervisor_dispatcher(self):
        self.assertEqual(CAUSE_ILLEGAL_INSTRUCTION, 1 << 12)
        self.assertEqual(CAUSE_INSTRUCTION_PROTECTION, 1 << 13)
        self.assertEqual(CAUSE_OPERAND_PROTECTION, 1 << 19)
        self.assertIn("instruction_protection", cause_names(1 << 13))
        self.assertIn("positive_overflow", cause_names(1 << 21))
        self.assertIn("arithmetic_overflow", cause_names(3 << 20))
        self.assertEqual(cause_names(0), ())


class MainDeliveryTests(unittest.TestCase):
    def test_main_request_enters_internal_vector_and_latches_cause(self):
        delivery, supervisor, controller = make_delivery()
        cause = 1 << 21
        controller.raise_main(cause)
        result = delivery.deliver_interrupt(return_word=0o100, saved_flags=0x300)
        self.assertIsNotNone(result)
        self.assertEqual(result.source, MAIN)
        self.assertEqual(result.vector, INTERNAL_VECTOR)
        self.assertEqual(result.signal, cause)
        self.assertTrue(result.acknowledged)
        self.assertEqual(result.transfer.k, 0x140)
        self.assertEqual(supervisor.mode, INTERRUPT)
        self.assertEqual(supervisor.internal_interrupts, cause)
        self.assertEqual(supervisor.registers.register("M27").value, 0o100)
        self.assertEqual(delivery.report()["delivered"], 1)
        self.assertEqual(delivery.report()["causes"]["last_signal"], cause)

    def test_already_taken_decision_preserves_no_acknowledge(self):
        delivery, supervisor, controller = make_delivery()
        cause = 1 << 20
        controller.raise_main(cause)
        decision = controller.take(acknowledge=False)
        result = delivery.deliver_decision(
            decision, return_word=0o101, saved_flags=0x200)
        self.assertFalse(result.acknowledged)
        self.assertEqual(controller.main_pending(), cause)
        self.assertEqual(supervisor.registers.register("M27").value, 0o101)
        self.assertEqual(delivery.report()["delivered"], 1)

    def test_generic_delivery_accepts_controller_and_fault_decisions(self):
        delivery, supervisor, controller = make_delivery()
        cause = 1 << 20
        controller.raise_main(cause)
        decision = controller.take(acknowledge=False)
        result = delivery.deliver(
            decision, return_word=0o100, saved_flags=0x300)
        self.assertEqual(result.signal, cause)
        self.assertEqual(result.vector, INTERNAL_VECTOR)

        protection = ProtectionBlock(bank=supervisor.registers,
                                     supervisor=supervisor)
        supervisor.mode = MATHEMATICAL
        fault = protection.evaluate_instruction(
            0x0400, supervisor=False, start_k=0o200).fault
        fault_result = delivery.deliver(fault)
        self.assertEqual(fault_result.signal, CAUSE_INSTRUCTION_PROTECTION)
        self.assertEqual(delivery.report()["delivered"], 2)

    def test_no_request_is_not_a_silent_delivery(self):
        delivery, supervisor, _ = make_delivery()
        self.assertIsNone(delivery.deliver_interrupt(
            return_word=0, saved_flags=0))
        self.assertEqual(delivery.report()["delivered"], 0)
        self.assertEqual(supervisor.internal_interrupts, 0)


class UnsupportedVectorTests(unittest.TestCase):
    def test_peripheral_vector_is_refused_without_take_or_ack(self):
        delivery, supervisor, controller = make_delivery()
        controller.set_external_mask(PERIPHERAL_INTERRUPT)
        controller.set_peripheral_mask(1)
        controller.raise_peripheral(1)
        with self.assertRaises(UnsupportedDelivery) as caught:
            delivery.deliver_interrupt(return_word=0o100, saved_flags=0x300)
        self.assertEqual(caught.exception.vector, 0x141)
        self.assertEqual(caught.exception.source, PERIPHERAL)
        self.assertEqual(controller.peripheral_pending(), 1)
        self.assertEqual(supervisor.internal_interrupts, 0)
        self.assertEqual(delivery.report()["delivered"], 0)
        self.assertEqual(delivery.report()["unsupported"],
                         {"peripheral:0x141": 1})

    def test_external_vector_is_refused_without_ack(self):
        delivery, supervisor, controller = make_delivery()
        controller.set_external_mask(TIMER_INTERRUPT)
        controller.raise_external(TIMER_INTERRUPT)
        with self.assertRaises(UnsupportedDelivery) as caught:
            delivery.deliver_interrupt(return_word=0o100, saved_flags=0x300)
        self.assertEqual(caught.exception.vector, 0x141)
        self.assertEqual(caught.exception.source, "external")
        self.assertEqual(controller.pending_external(), TIMER_INTERRUPT)
        self.assertEqual(supervisor.internal_interrupts, 0)
        self.assertEqual(delivery.report()["unsupported_total"], 1)

    def test_peripheral_decision_is_never_relabelled_as_internal(self):
        delivery, supervisor, controller = make_delivery()
        controller.set_external_mask(PERIPHERAL_INTERRUPT)
        controller.set_peripheral_mask(1)
        controller.raise_peripheral(1)
        decision = controller.take(acknowledge=False)
        self.assertEqual(decision.vector, 0x141)
        with self.assertRaises(UnsupportedDelivery):
            delivery.deliver_decision(
                decision, return_word=0o100, saved_flags=0x300)
        self.assertEqual(supervisor.internal_interrupts, 0)
        self.assertEqual(controller.peripheral_pending(), 1)

    def test_unknown_vector_is_rejected_explicitly(self):
        delivery, _, _ = make_delivery()
        with self.assertRaises(UnsupportedDelivery) as caught:
            delivery.deliver_signal(
                1 << 20, 0o100, 0x300, vector=0x142, source="bogus")
        self.assertEqual(caught.exception.vector, 0x142)
        self.assertEqual(delivery.report()["unsupported"], {"bogus:0x142": 1})

    def test_refusal_does_not_call_supervisor_and_keeps_other_sources(self):
        supervisor = SpySupervisor()
        supervisor.status = 0
        delivery = InterruptDelivery(supervisor=supervisor)
        controller = delivery.controller
        controller.set_peripheral_mask(1)
        controller.set_external_mask(PERIPHERAL_INTERRUPT)
        controller.raise_main(1 << 20)
        controller.raise_peripheral(1)
        result = delivery.deliver_interrupt(
            return_word=0o100, saved_flags=0x300)
        self.assertEqual(result.vector, INTERNAL_VECTOR)
        # Entry re-latches the cause into GRP and sets
        # M17.ExternalInterruptsBlocked; the guest ack/unblock step is explicit
        # so the peripheral request is actually selected for arbitration.
        controller.clear(MAIN, 1 << 20)
        supervisor.status = 0
        with self.assertRaises(UnsupportedDelivery):
            delivery.deliver_interrupt(
                return_word=0o100, saved_flags=0x300)
        self.assertEqual(len(supervisor.entries), 1)
        self.assertEqual(controller.peripheral_pending(), 1)
        self.assertEqual(delivery.report()["delivered"], 1)
        self.assertEqual(delivery.report()["unsupported_total"], 1)


class ProtectionFaultTests(unittest.TestCase):
    def test_instruction_protection_fault_delivers_source_fields(self):
        delivery, supervisor, protection = make_protection_delivery()
        result = protection.evaluate_instruction(
            0x0400, supervisor=False, start_k=0o100)
        fault = result.fault
        self.assertIsNotNone(fault)
        self.assertEqual(fault.vector, INTERNAL_VECTOR)
        delivered = delivery.deliver_fault(fault)
        self.assertEqual(delivered.signal, CAUSE_INSTRUCTION_PROTECTION)
        self.assertEqual(delivered.vector, INTERNAL_VECTOR)
        self.assertEqual(delivered.source, result.reason)
        self.assertIn("instruction_protection", delivered.cause_names)
        self.assertEqual(supervisor.registers.register("M27").value, 0o100)
        self.assertEqual(supervisor.internal_interrupts,
                         CAUSE_INSTRUCTION_PROTECTION)
        self.assertEqual(delivery.report()["delivered"], 1)

    def test_operand_and_privilege_faults_keep_their_return_words(self):
        delivery, supervisor, protection = make_protection_delivery()
        page = 1
        supervisor.registers.clock({("RZ", 0): 1 << page})
        operand = protection.evaluate_operand(
            0x0400, supervisor=False, start_k=0o200, right=True)
        delivered = delivery.deliver_fault(operand.fault)
        self.assertEqual(delivered.signal,
                         CAUSE_OPERAND_PROTECTION | (page << 4))
        self.assertEqual(supervisor.registers.register("M27").value, 0o201)

        privilege = protection.evaluate_privilege(
            True, supervisor=False, start_k=0o300, right=False)
        delivered = delivery.deliver_fault(privilege.fault)
        self.assertEqual(delivered.signal, CAUSE_ILLEGAL_INSTRUCTION)
        self.assertEqual(supervisor.registers.register("M27").value, 0o300)
        self.assertEqual(delivery.report()["causes"]["observed"]
                         ["illegal_instruction"], 1)

    def test_rejects_non_fault_objects(self):
        delivery, _, _ = make_protection_delivery()
        with self.assertRaises(TypeError):
            delivery.deliver_fault(object())
        with self.assertRaises(TypeError):
            delivery.deliver_decision(object(), return_word=0, saved_flags=0)


class HaltPolicyTests(unittest.TestCase):
    def test_stop_classified_main_request_halts_and_is_not_delivered(self):
        delivery, supervisor, controller = make_delivery(status=0x004)
        supervisor.arithmetic_stop_blocked = False
        cause = 1 << 21
        controller.raise_main(cause)
        with self.assertRaises(SupervisorHalt) as caught:
            delivery.deliver_interrupt(
                return_word=0o100, saved_flags=0x300)
        self.assertEqual(caught.exception.signal, cause)
        self.assertEqual(delivery.report()["halted"], 1)
        self.assertEqual(delivery.report()["delivered"], 0)
        self.assertEqual(supervisor.internal_interrupts, cause)
        self.assertEqual(supervisor.registers.register("M27").value, 0)

        supervisor.arithmetic_stop_blocked = True
        result = delivery.deliver_interrupt(
            return_word=0o100, saved_flags=0x300)
        self.assertEqual(result.vector, INTERNAL_VECTOR)
        self.assertEqual(delivery.report()["delivered"], 1)

    def test_protection_fault_uses_stop_on_internal_interrupt(self):
        delivery, supervisor, protection = make_protection_delivery(
            status=0x004)
        result = protection.evaluate_instruction(
            0x0400, supervisor=False, start_k=0o100)
        with self.assertRaises(SupervisorHalt):
            delivery.deliver_fault(result.fault)
        self.assertEqual(delivery.report()["halted"], 1)
        self.assertEqual(supervisor.internal_interrupts, 0)


class NoGuestHandlerTests(unittest.TestCase):
    def test_only_supervisor_entry_cells_change_and_transfer_is_returned(self):
        delivery, supervisor, controller = make_delivery()
        supervisor.registers.clock({
            ("K", 0): 0o777, ("H", 0): 1, ("ApplyC", 0): 1,
        })
        before = supervisor.registers.snapshot()
        controller.raise_main(1 << 20)
        result = delivery.deliver_interrupt(
            return_word=0o100, saved_flags=0x300)
        after = supervisor.registers.snapshot()
        changed = {name for name in before if before[name] != after[name]}
        self.assertEqual(changed, {"M17", "M23", "M27", "GRP"})
        for name in ("K", "H", "ApplyC", "M26"):
            self.assertEqual(before[name], after[name], name)
        self.assertEqual(result.transfer.k, 0x140)
        self.assertFalse(result.transfer.right)
        self.assertFalse(result.transfer.apply_c)
        self.assertEqual(delivery.report()["guest_handler"], "not executed")


class ResetTests(unittest.TestCase):
    def test_reset_clears_observations_but_not_canonical_state(self):
        delivery, supervisor, controller = make_delivery()
        controller.raise_main(1 << 20)
        delivery.deliver_interrupt(return_word=0o100, saved_flags=0x300)
        controller.clear(MAIN, 1 << 20)
        supervisor.status = 0
        controller.set_external_mask(TIMER_INTERRUPT)
        controller.raise_external(TIMER_INTERRUPT)
        with self.assertRaises(UnsupportedDelivery):
            delivery.deliver_interrupt(return_word=0, saved_flags=0)
        snapshot = supervisor.registers.snapshot()
        self.assertIs(delivery.reset(), delivery)
        report = delivery.report()
        self.assertEqual(report["delivered"], 0)
        self.assertEqual(report["halted"], 0)
        self.assertEqual(report["unsupported"], {})
        self.assertEqual(report["causes"]["observed"], {})
        self.assertIsNone(report["last"])
        self.assertEqual(supervisor.registers.snapshot(), snapshot)
        self.assertEqual(controller.pending_external(), TIMER_INTERRUPT)


class InvalidInputTests(unittest.TestCase):
    def test_field_widths_and_flags_are_checked(self):
        delivery, _, _ = make_delivery()
        for bad in (-1, 1 << 15, None, True):
            with self.assertRaises((TypeError, ValueError)):
                delivery.deliver_signal(1 << 20, bad, 0)
            with self.assertRaises((TypeError, ValueError)):
                delivery.deliver_signal(1 << 20, 0, bad)
        with self.assertRaises(TypeError):
            delivery.deliver_interrupt(return_word=0, saved_flags=0,
                                       acknowledge=1)
        with self.assertRaises(TypeError):
            InterruptDelivery(supervisor=SupervisorBlock(),
                              controller=object())


if __name__ == "__main__":
    unittest.main()
