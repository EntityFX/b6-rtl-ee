"""D4 contract tests: interrupt delivery/extracode dispatch boundaries.

Pins current, safe behavior only:
- 0x141/external/peripheral delivery is refused by InterruptDelivery with
  UnsupportedDelivery and no supervisor/controller mutation.
- 0x140 internal delivery follows the existing SupervisorBlock path.
- Extracode dispatch is explicit: no registered callback means
  UnsupportedExtracode, never silent success or host substitution.
"""

from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from extracode_dispatch import (  # noqa: E402
    DISPATCH_TABLE, HALT, HOSTED, ExtracodeDispatch, UnsupportedExtracode,
)
from interrupt_controller import (  # noqa: E402
    EXTERNAL_VECTOR, MAIN, PERIPHERAL, PERIPHERAL_INTERRUPT, TIMER_INTERRUPT,
)
from interrupt_delivery import (  # noqa: E402
    INTERNAL_VECTOR, InterruptDelivery, UnsupportedDelivery,
)
from supervisor_block import INTERRUPT, SupervisorBlock  # noqa: E402


class _SpySupervisor(SupervisorBlock):
    def __init__(self):
        super().__init__()
        self.entries = []

    def accept_internal_interrupt(self, signal, return_word, saved_flags):
        self.entries.append((signal, return_word, saved_flags))
        return super().accept_internal_interrupt(signal, return_word, saved_flags)


class InterruptDeliveryBoundaryContractTests(unittest.TestCase):
    def test_vectors_are_distinct_and_internal_only(self):
        # Contract: internal is 0x140, external/peripheral is 0x141.
        # InterruptDelivery must not remap 0x141 to 0x140.
        self.assertEqual(INTERNAL_VECTOR, 0x140)
        self.assertEqual(EXTERNAL_VECTOR, 0x141)
        self.assertNotEqual(INTERNAL_VECTOR, EXTERNAL_VECTOR)

    def test_external_signal_vector_0x141_is_refused_without_mutation(self):
        supervisor = _SpySupervisor()
        supervisor.status = 0
        delivery = InterruptDelivery(supervisor=supervisor)
        before = supervisor.registers.snapshot()

        with self.assertRaises(UnsupportedDelivery) as caught:
            delivery.deliver_signal(
                1 << 20, 0o100, 0x300, vector=EXTERNAL_VECTOR, source="external")

        exc = caught.exception
        self.assertEqual(exc.vector, 0x141)
        self.assertEqual(exc.source, "external")
        self.assertIn("0x140", str(exc))
        self.assertEqual(supervisor.entries, [])
        self.assertEqual(supervisor.registers.snapshot(), before)
        self.assertEqual(delivery.report()["delivered"], 0)
        self.assertEqual(delivery.report()["unsupported_total"], 1)

    def test_pending_peripheral_request_is_refused_without_take_or_ack(self):
        supervisor = _SpySupervisor()
        supervisor.status = 0
        delivery = InterruptDelivery(supervisor=supervisor)
        controller = delivery.controller
        controller.set_external_mask(PERIPHERAL_INTERRUPT)
        controller.set_peripheral_mask(1)
        controller.raise_peripheral(1)
        before = supervisor.registers.snapshot()

        with self.assertRaises(UnsupportedDelivery) as caught:
            delivery.deliver_interrupt(return_word=0o100, saved_flags=0x300)

        self.assertEqual(caught.exception.vector, 0x141)
        self.assertEqual(caught.exception.source, PERIPHERAL)
        # Refusal must not acknowledge or consume the peripheral request.
        self.assertEqual(controller.peripheral_pending(), 1)
        self.assertEqual(supervisor.entries, [])
        self.assertEqual(supervisor.registers.snapshot(), before)
        self.assertEqual(delivery.report()["delivered"], 0)
        self.assertEqual(delivery.report()["unsupported"]["peripheral:0x141"], 1)

    def test_pending_external_request_is_refused_without_ack(self):
        supervisor = _SpySupervisor()
        supervisor.status = 0
        delivery = InterruptDelivery(supervisor=supervisor)
        controller = delivery.controller
        controller.set_external_mask(TIMER_INTERRUPT)
        controller.raise_external(TIMER_INTERRUPT)
        before = supervisor.registers.snapshot()

        with self.assertRaises(UnsupportedDelivery) as caught:
            delivery.deliver_interrupt(return_word=0o100, saved_flags=0x300)

        self.assertEqual(caught.exception.vector, 0x141)
        self.assertEqual(caught.exception.source, "external")
        self.assertEqual(controller.pending_external(), TIMER_INTERRUPT)
        self.assertEqual(supervisor.entries, [])
        self.assertEqual(supervisor.registers.snapshot(), before)
        self.assertEqual(delivery.report()["delivered"], 0)

    def test_internal_0x140_signal_delivers_through_supervisor_entry(self):
        supervisor = SupervisorBlock()
        supervisor.status = 0
        delivery = InterruptDelivery(supervisor=supervisor)
        cause = 1 << 20

        result = delivery.deliver_signal(
            cause, 0o100, 0x300, vector=INTERNAL_VECTOR, source="internal")

        self.assertEqual(result.vector, INTERNAL_VECTOR)
        self.assertEqual(result.signal, cause)
        self.assertEqual(result.transfer.k, INTERNAL_VECTOR)
        self.assertFalse(result.acknowledged)
        self.assertEqual(supervisor.mode, INTERRUPT)
        self.assertEqual(supervisor.internal_interrupts, cause)
        self.assertEqual(supervisor.registers.register("M27").value, 0o100)
        self.assertEqual(delivery.report()["delivered"], 1)

    def test_internal_main_controller_request_delivers_at_0x140(self):
        supervisor = SupervisorBlock()
        supervisor.status = 0
        delivery = InterruptDelivery(supervisor=supervisor)
        controller = delivery.controller
        cause = 1 << 21
        controller.raise_main(cause)

        result = delivery.deliver_interrupt(return_word=0o100, saved_flags=0x300)

        self.assertIsNotNone(result)
        self.assertEqual(result.source, MAIN)
        self.assertEqual(result.vector, INTERNAL_VECTOR)
        self.assertEqual(result.signal, cause)
        self.assertTrue(result.acknowledged)
        self.assertEqual(result.transfer.k, 0x140)
        self.assertEqual(supervisor.internal_interrupts, cause)


class ExtracodeDispatchBoundaryContractTests(unittest.TestCase):
    def test_no_callback_is_explicit_unsupported_not_silent_success(self):
        dispatch = ExtracodeDispatch()
        machine = object()
        for name, entry in DISPATCH_TABLE.items():
            if entry.kind == HALT:
                continue
            with self.subTest(name=name):
                with self.assertRaises(UnsupportedExtracode) as caught:
                    dispatch.dispatch(name, {}, machine)
                self.assertEqual(caught.exception.name, name)
                self.assertTrue(caught.exception.reason)

    def test_hosted_entries_have_no_implicit_blockio_substitution(self):
        dispatch = ExtracodeDispatch()
        # Hosted entries must not silently succeed without explicit callback.
        hosted = [name for name, e in DISPATCH_TABLE.items() if e.kind == HOSTED]
        self.assertTrue(hosted)
        for name in hosted:
            with self.subTest(name=name):
                with self.assertRaises(UnsupportedExtracode) as caught:
                    dispatch.dispatch(name, {}, None)
                self.assertEqual(caught.exception.name, name)
                self.assertEqual(caught.exception.kind, HOSTED)
                self.assertIn("no explicit hardware callback", caught.exception.reason)

    def test_unknown_extracode_is_explicitly_unsupported(self):
        dispatch = ExtracodeDispatch()
        with self.assertRaises(UnsupportedExtracode) as caught:
            dispatch.dispatch("*57", {}, None)
        self.assertEqual(caught.exception.name, "*57")

    def test_halt_is_explicit_result_not_silent_success(self):
        dispatch = ExtracodeDispatch()

        class _Machine:
            halted = False

        machine = _Machine()
        result = dispatch.dispatch("*74", {}, machine)

        self.assertEqual(result.name, "*74")
        self.assertEqual(result.kind, HALT)
        self.assertEqual(result.status, "halt")
        self.assertTrue(result.halted)
        self.assertFalse(result.completed)
        self.assertIsNone(result.callback)
        self.assertTrue(machine.halted)


if __name__ == "__main__":
    unittest.main()
