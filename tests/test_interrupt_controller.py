import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from interrupt_controller import (  # noqa: E402
    CHANNEL3_FREE, CHANNEL4_FREE, DEFAULT_PRIORITY, DRUM1_FREE, DRUM2_FREE,
    EXTERNAL, EXTERNAL_VECTOR, MAIN, MAIN_VECTOR, MASK24, MASK48, PERIPHERAL,
    PERIPHERAL_INTERRUPT, PERIPHERAL_VECTOR, SERIAL_INTERRUPT,
    SLOW_CLOCK_INTERRUPT, SOURCE_BITS, SOURCES, TIMER_INTERRUPT,
    WIRED_INTERRUPTS, WIRED_PERIPHERAL, InterruptController,
    InterruptControllerError,
)
from address_unit import IntCell  # noqa: E402
from register_map import RegisterBank  # noqa: E402
from supervisor_block import SupervisorBlock  # noqa: E402
from uvu_block import UvuBlock  # noqa: E402


class SourceContractTests(unittest.TestCase):
    def test_named_bits_match_supervisor_io_controller(self):
        self.assertEqual(CHANNEL3_FREE, 1 << 28)
        self.assertEqual(CHANNEL4_FREE, 1 << 27)
        self.assertEqual(TIMER_INTERRUPT, 1 << 39)
        self.assertEqual(SLOW_CLOCK_INTERRUPT, 1 << 9)
        self.assertEqual(PERIPHERAL_INTERRUPT, 1 << 36)
        self.assertEqual(DRUM1_FREE, 1 << 45)
        self.assertEqual(DRUM2_FREE, 1 << 44)
        self.assertEqual(SERIAL_INTERRUPT, 1 << 18)
        self.assertEqual(WIRED_INTERRUPTS, (3 << 44) | (15 << 32) | (31 << 24))
        self.assertEqual(WIRED_PERIPHERAL, (3 << 20) | (15 << 14))
        self.assertEqual(SOURCE_BITS["TimerInterrupt"], TIMER_INTERRUPT)
        self.assertEqual(SOURCE_BITS["SlowClockInterrupt"], SLOW_CLOCK_INTERRUPT)
        self.assertEqual(SOURCE_BITS["PeripheralInterrupt"], PERIPHERAL_INTERRUPT)
        self.assertEqual(SOURCE_BITS["Drum1Free"], DRUM1_FREE)
        self.assertEqual(SOURCE_BITS["Drum2Free"], DRUM2_FREE)
        self.assertEqual(SOURCE_BITS["Channel3Free"], CHANNEL3_FREE)
        self.assertEqual(SOURCE_BITS["Channel4Free"], CHANNEL4_FREE)

    def test_vectors_and_default_priority(self):
        self.assertEqual(MAIN_VECTOR, 0x140)
        self.assertEqual(EXTERNAL_VECTOR, 0x141)
        self.assertEqual(PERIPHERAL_VECTOR, 0x141)
        self.assertEqual(SOURCES, (MAIN, PERIPHERAL, EXTERNAL))
        self.assertEqual(DEFAULT_PRIORITY, (MAIN, PERIPHERAL, EXTERNAL))


class MainSourceTests(unittest.TestCase):
    def setUp(self):
        # status 0 keeps the arithmetic stop policy quiet for the plain path.
        self.block = InterruptController(status=0)

    def test_raise_peek_next_vector_and_take(self):
        block = self.block
        cause = 1 << 21
        block.raise_main(cause)
        self.assertEqual(block.main_pending(), cause)
        self.assertEqual(block.main_pending_masked(), 0)
        self.assertEqual(block.pending(MAIN), cause)
        self.assertEqual(block.next_vector(), MAIN_VECTOR)
        request = block.peek()
        self.assertEqual(request.source, MAIN)
        self.assertEqual(request.vector, MAIN_VECTOR)
        self.assertEqual(request.bits, cause)
        self.assertFalse(request.stop)
        self.assertEqual(request.timing_status, "unknown")

        delivery = block.take()
        self.assertEqual(delivery.source, MAIN)
        self.assertEqual(delivery.vector, MAIN_VECTOR)
        self.assertEqual(delivery.bits, cause)
        self.assertTrue(delivery.acknowledged)
        self.assertFalse(delivery.stop)
        self.assertEqual(block.main_pending(), 0)
        self.assertIsNone(block.peek())
        self.assertIsNone(block.next_vector())
        self.assertEqual(block.report()["last_vector"], MAIN_VECTOR)
        self.assertEqual(block.report()["last_source"], MAIN)

    def test_main_mask_is_a_view_by_default(self):
        block = self.block
        block.raise_main(0x300)
        block.set_irq_mask(0)
        self.assertEqual(block.irq_mask, 0)
        self.assertEqual(block.main_pending_masked(), 0)
        self.assertEqual(block.main_pending(), 0x300)
        # register_netlist.py: IRQ_MASK does not gate acceptance.
        self.assertEqual(block.next_vector(), MAIN_VECTOR)
        block.take()
        self.assertEqual(block.main_pending(), 0)

    def test_explicit_gated_main_variant_retains_unmasked_bits(self):
        block = InterruptController(status=0, main_mask_gates=True)
        block.raise_main(0x300)
        block.set_irq_mask(0)
        self.assertIsNone(block.next_vector())
        block.set_irq_mask(0x100)
        request = block.peek()
        self.assertEqual(request.bits, 0x100)
        self.assertEqual(request.masked_bits, 0x100)
        block.take()
        self.assertEqual(block.main_pending(), 0x200)

    def test_stop_policy_reports_without_acknowledging(self):
        block = InterruptController(
            status=0x004, arithmetic_stop_blocked=False)
        cause = 1 << 21
        block.raise_main(cause)
        self.assertTrue(block.peek().stop)
        delivery = block.take()
        self.assertTrue(delivery.stop)
        self.assertFalse(delivery.acknowledged)
        self.assertEqual(block.main_pending(), cause)
        self.assertEqual(block.report()["counts"]["main"]["stopped"], 1)

        block.arithmetic_stop_blocked = True
        delivery = block.take()
        self.assertFalse(delivery.stop)
        self.assertTrue(delivery.acknowledged)
        self.assertEqual(block.main_pending(), 0)


class PeripheralSourceTests(unittest.TestCase):
    def setUp(self):
        self.block = InterruptController(status=0)
        self.block.set_external_mask(PERIPHERAL_INTERRUPT)

    def test_raise_masked_request_and_fold_into_external_bit_36(self):
        block = self.block
        block.set_external_mask(PERIPHERAL_INTERRUPT)
        block.set_peripheral_mask(0b101)
        block.raise_peripheral(0b111)
        self.assertEqual(block.peripheral_pending(), 0b101)
        self.assertEqual(block.pending(PERIPHERAL), 0b101)
        self.assertEqual(block.pending_external() & PERIPHERAL_INTERRUPT,
                         PERIPHERAL_INTERRUPT)
        self.assertEqual(block.next_vector(), PERIPHERAL_VECTOR)
        request = block.peek()
        self.assertEqual(request.source, PERIPHERAL)
        self.assertEqual(request.bits, 0b101)

        delivery = block.take()
        self.assertEqual(delivery.source, PERIPHERAL)
        self.assertEqual(delivery.vector, PERIPHERAL_VECTOR)
        self.assertTrue(delivery.acknowledged)
        self.assertEqual(block.peripheral_pending(), 0)
        self.assertEqual(block.pending_external() & PERIPHERAL_INTERRUPT, 0)
        # Bit 1 was masked out at delivery and must not be lost.
        block.set_peripheral_mask(0b111)
        self.assertEqual(block.peripheral_pending(), 0b010)

    def test_zero_mask_hides_requests_until_enabled(self):
        block = self.block
        block.raise_peripheral(1)
        self.assertIsNone(block.next_vector())
        block.set_peripheral_mask(1)
        self.assertEqual(block.next_vector(), PERIPHERAL_VECTOR)

    def test_peripheral_wired_bits_survive_acknowledge(self):
        block = self.block
        wired = 1 << 14
        block.set_peripheral_mask(wired)
        block.raise_peripheral(wired)
        block.ack(PERIPHERAL, 0)
        self.assertEqual(block.peripheral_pending(), wired)


class ExternalSourceTests(unittest.TestCase):
    def setUp(self):
        self.block = InterruptController(status=0)

    def test_raise_mask_and_take(self):
        block = self.block
        block.set_external_mask(TIMER_INTERRUPT | DRUM1_FREE)
        block.raise_external(TIMER_INTERRUPT | CHANNEL3_FREE)
        self.assertEqual(block.pending_external(), TIMER_INTERRUPT)
        self.assertEqual(block.pending(EXTERNAL), TIMER_INTERRUPT)
        self.assertEqual(block.next_vector(), EXTERNAL_VECTOR)
        request = block.peek()
        self.assertEqual(request.source, EXTERNAL)
        self.assertEqual(request.bits, TIMER_INTERRUPT)

        delivery = block.take()
        self.assertEqual(delivery.source, EXTERNAL)
        self.assertEqual(delivery.vector, EXTERNAL_VECTOR)
        self.assertTrue(delivery.acknowledged)
        self.assertEqual(block.pending_external(), 0)
        # The masked-out channel bit remains and is visible when unmasked.
        block.set_external_mask(CHANNEL3_FREE)
        self.assertEqual(block.pending_external(), CHANNEL3_FREE)

    def test_zero_mask_hides_requests_until_enabled(self):
        block = self.block
        block.raise_external(TIMER_INTERRUPT)
        self.assertIsNone(block.next_vector())
        block.set_external_mask(TIMER_INTERRUPT)
        self.assertEqual(block.next_vector(), EXTERNAL_VECTOR)

    def test_in_range_opaque_external_bit_is_accepted(self):
        # C# RaiseInterrupts accepts any 48-bit pattern; SOURCE_BITS is only
        # the named, source-backed subset.
        block = self.block
        block.raise_external(1)
        block.set_external_mask(1)
        self.assertEqual(block.pending_external(), 1)
        self.assertEqual(block.next_vector(), EXTERNAL_VECTOR)

    def test_external_wired_bits_survive_acknowledge(self):
        block = self.block
        wired = 1 << 24
        block.set_external_mask(wired)
        block.raise_external(wired)
        block.ack(EXTERNAL, 0)
        self.assertEqual(block.pending_external(), wired)

    def test_external_block_suppresses_delivery_not_pending(self):
        block = InterruptController(status=0x400)
        block.set_external_mask(TIMER_INTERRUPT)
        block.raise_external(TIMER_INTERRUPT)
        self.assertTrue(block.external_blocked)
        self.assertEqual(block.pending_external(), TIMER_INTERRUPT)
        self.assertIsNone(block.next_vector())
        block.status = 0
        self.assertFalse(block.external_blocked)
        self.assertEqual(block.next_vector(), EXTERNAL_VECTOR)

    def test_external_block_also_suppresses_peripheral_delivery(self):
        block = InterruptController(status=0x400)
        block.set_external_mask(PERIPHERAL_INTERRUPT)
        block.set_peripheral_mask(1)
        block.raise_peripheral(1)
        self.assertEqual(block.pending(PERIPHERAL), 1)
        self.assertIsNone(block.next_vector())
        block.status = 0
        self.assertEqual(block.next_vector(), PERIPHERAL_VECTOR)


class PriorityTests(unittest.TestCase):
    def _ready(self, **kwargs):
        block = InterruptController(status=0, **kwargs)
        block.set_peripheral_mask(1)
        block.set_external_mask(TIMER_INTERRUPT | PERIPHERAL_INTERRUPT)
        block.raise_main(1 << 21)
        block.raise_peripheral(1)
        block.raise_external(TIMER_INTERRUPT)
        return block

    def test_default_priority_main_then_peripheral_then_external(self):
        block = self._ready()
        self.assertEqual(block.peek().source, MAIN)
        self.assertEqual(block.take().source, MAIN)
        self.assertEqual(block.peek().source, PERIPHERAL)
        self.assertEqual(block.take().source, PERIPHERAL)
        self.assertEqual(block.peek().source, EXTERNAL)
        self.assertEqual(block.take().source, EXTERNAL)
        self.assertIsNone(block.peek())

    def test_priority_is_configurable(self):
        block = self._ready(priority=(EXTERNAL, MAIN, PERIPHERAL))
        self.assertEqual(block.take().source, EXTERNAL)
        self.assertEqual(block.take().source, MAIN)
        self.assertEqual(block.take().source, PERIPHERAL)

    def test_peripheral_bit_is_not_double_reported_as_external(self):
        block = InterruptController(status=0)
        block.set_external_mask(PERIPHERAL_INTERRUPT)
        block.set_peripheral_mask(1)
        block.raise_peripheral(1)
        self.assertEqual(block.peek().source, PERIPHERAL)
        block.take()
        self.assertIsNone(block.peek())
        self.assertIsNone(block.next_vector())


class AckAndNoLossTests(unittest.TestCase):
    def test_main_retain_mask_matches_csharp_register_semantics(self):
        block = InterruptController(status=0)
        block.raise_main(0b1010)
        block.ack(MAIN, 0b0010)
        self.assertEqual(block.main_pending(), 0b0010)
        block.clear(MAIN, 0b0010)
        self.assertEqual(block.main_pending(), 0)

    def test_take_without_acknowledge_leaves_causes_latched(self):
        block = InterruptController(status=0)
        cause = 1 << 21
        block.raise_main(cause)
        delivery = block.take(acknowledge=False)
        self.assertFalse(delivery.acknowledged)
        self.assertEqual(block.main_pending(), cause)
        self.assertEqual(block.take().source, MAIN)
        self.assertEqual(block.main_pending(), 0)

    def test_taking_one_source_does_not_lose_another(self):
        block = InterruptController(status=0)
        block.set_peripheral_mask(1)
        block.set_external_mask(TIMER_INTERRUPT | PERIPHERAL_INTERRUPT)
        block.raise_peripheral(1)
        block.raise_external(TIMER_INTERRUPT)
        block.take()
        self.assertEqual(block.peripheral_pending(), 0)
        self.assertEqual(block.pending_external(), TIMER_INTERRUPT)
        self.assertEqual(block.next_vector(), EXTERNAL_VECTOR)

    def test_masked_bits_survive_acknowledge(self):
        block = InterruptController(status=0)
        block.raise_external(TIMER_INTERRUPT | DRUM1_FREE)
        block.set_external_mask(TIMER_INTERRUPT)
        block.take()
        self.assertEqual(block.pending_external(), 0)
        block.set_external_mask(DRUM1_FREE)
        self.assertEqual(block.pending_external(), DRUM1_FREE)


class ResetTests(unittest.TestCase):
    def test_reset_clears_cells_masks_counts_and_last_vector(self):
        block = InterruptController(status=0)
        block.set_irq_mask(MASK48)
        block.set_peripheral_mask(MASK24)
        block.set_external_mask(MASK48)
        block.raise_main(1 << 21)
        block.raise_peripheral(1)
        block.raise_external(TIMER_INTERRUPT)
        block.take()
        block.reset()
        self.assertEqual(block.main_pending(), 0)
        self.assertEqual(block.peripheral_pending(), 0)
        self.assertEqual(block.pending_external(), 0)
        self.assertEqual(block.irq_mask, 0)
        self.assertEqual(block.peripheral_mask, 0)
        self.assertEqual(block.external_mask, 0)
        self.assertEqual(block.status, 0x40F)
        self.assertIsNone(block.report()["last_vector"])
        for source in SOURCES:
            self.assertEqual(
                block.report()["counts"][source],
                {"raised": 0, "taken": 0, "acked": 0, "stopped": 0})

    def test_reset_does_not_replace_attached_supervisor_status(self):
        supervisor = SupervisorBlock()
        supervisor.status = 0x004
        block = InterruptController(
            bank=supervisor.registers, supervisor=supervisor)
        block.reset()
        self.assertEqual(supervisor.status, 0x004)
        self.assertEqual(block.status, 0x004)


class InvalidInputTests(unittest.TestCase):
    def setUp(self):
        self.block = InterruptController()

    def test_invalid_raise_bits_and_sources(self):
        block = self.block
        for bad in (-1, 1 << 48, 1 << 63):
            with self.assertRaises(ValueError):
                block.raise_main(bad)
            with self.assertRaises(ValueError):
                block.raise_external(bad)
        with self.assertRaises(ValueError):
            block.raise_peripheral(1 << 24)
        for bad in (True, None, "1"):
            with self.assertRaises(TypeError):
                block.raise_main(bad)
        with self.assertRaises(ValueError):
            block.raise_interrupt("bogus", 0)

    def test_invalid_masks_and_acks(self):
        block = self.block
        with self.assertRaises(ValueError):
            block.set_mask(MAIN, 1 << 48)
        with self.assertRaises(ValueError):
            block.set_mask(PERIPHERAL, 1 << 24)
        with self.assertRaises(ValueError):
            block.set_mask(EXTERNAL, -1)
        with self.assertRaises(TypeError):
            block.set_mask(MAIN, True)
        with self.assertRaises(ValueError):
            block.ack("bogus", 0)
        with self.assertRaises(ValueError):
            block.ack(MAIN, 1 << 48)
        with self.assertRaises(ValueError):
            block.ack(PERIPHERAL, 1 << 24)
        with self.assertRaises(TypeError):
            block.ack(MAIN, True)
        with self.assertRaises(ValueError):
            block.clear(EXTERNAL, 1 << 48)

    def test_invalid_priority_and_construction(self):
        for bad in ((MAIN, MAIN, EXTERNAL),
                    (MAIN, PERIPHERAL),
                    (MAIN, PERIPHERAL, "bogus")):
            with self.assertRaises(ValueError):
                InterruptController(priority=bad)
        with self.assertRaises(TypeError):
            InterruptController(priority=None)
        with self.assertRaises(TypeError):
            InterruptController(main_mask_gates=1)
        with self.assertRaises(ValueError):
            InterruptController(status=0x20)
        with self.assertRaises(ValueError):
            InterruptController(status=0x8000)
        with self.assertRaises(TypeError):
            InterruptController(status=True)
        with self.assertRaises(TypeError):
            self.block.take(acknowledge=1)

    def test_attached_blocks_must_share_the_bank(self):
        supervisor = SupervisorBlock()
        uvu = UvuBlock()
        with self.assertRaises(ValueError):
            InterruptController(bank=supervisor.registers, uvu=uvu)
        with self.assertRaises(ValueError):
            InterruptController(bank=uvu.registers, supervisor=supervisor)


class IntegrationTests(unittest.TestCase):
    def test_shared_canonical_cells_with_supervisor_block(self):
        supervisor = SupervisorBlock()
        block = InterruptController(
            bank=supervisor.registers, supervisor=supervisor)
        self.assertIs(block.registers.register("GRP"),
                      supervisor.registers.register("GRP"))
        self.assertIs(block.registers.register("IRQ_MASK"),
                      supervisor.registers.register("IRQ_MASK"))

        block.raise_main(1 << 21)
        self.assertEqual(supervisor.internal_interrupts, 1 << 21)
        block.take()
        self.assertEqual(supervisor.internal_interrupts, 0)
        with self.assertRaises(InterruptControllerError):
            block.status = 0

    def test_supervisor_stop_callback_is_used_without_shadowing(self):
        supervisor = SupervisorBlock()
        supervisor.status = 0x004
        supervisor.arithmetic_stop_blocked = False
        block = InterruptController(
            bank=supervisor.registers, supervisor=supervisor)
        block.raise_main(1 << 21)
        self.assertTrue(block.peek().stop)
        delivery = block.take()
        self.assertTrue(delivery.stop)
        self.assertEqual(supervisor.internal_interrupts, 1 << 21)
        with self.assertRaises(InterruptControllerError):
            block.arithmetic_stop_blocked = True

    def test_shared_canonical_cells_with_uvu_block(self):
        uvu = UvuBlock()
        block = InterruptController(bank=uvu.registers, uvu=uvu, status=0)
        self.assertIs(block.registers.register("PRP"),
                      uvu.registers.register("PRP"))
        self.assertIs(block.registers.register("PRP_MASK"),
                      uvu.registers.register("PRP_MASK"))

        block.set_external_mask(TIMER_INTERRUPT | PERIPHERAL_INTERRUPT)
        block.raise_external(TIMER_INTERRUPT)
        self.assertEqual(block.pending_external(), TIMER_INTERRUPT)
        block.set_peripheral_mask(1)
        block.raise_peripheral(1)
        self.assertEqual(
            uvu.registers.register("PRP").value, 1)
        self.assertEqual(block.take().source, PERIPHERAL)
        self.assertEqual(uvu.masked_requests(), 0)
        self.assertEqual(block.pending_external(), TIMER_INTERRUPT)

    def test_uvu_reset_is_delegated_by_public_path(self):
        uvu = UvuBlock()
        block = InterruptController(bank=uvu.registers, uvu=uvu)
        block.raise_external(TIMER_INTERRUPT)
        block.set_external_mask(TIMER_INTERRUPT)
        block.reset()
        self.assertEqual(block.pending_external(), 0)
        self.assertEqual(uvu.masked_requests(), 0)


class ReportTests(unittest.TestCase):
    def test_report_shape_and_counts(self):
        block = InterruptController(status=0)
        block.set_external_mask(PERIPHERAL_INTERRUPT)
        block.set_peripheral_mask(1)
        block.raise_peripheral(1)
        block.take()
        report = block.report()
        self.assertEqual(report["timing_status"], "unknown")
        self.assertEqual(report["priority"], list(DEFAULT_PRIORITY))
        self.assertEqual(report["pending"]["main"], 0)
        self.assertEqual(report["pending"]["peripheral"], 0)
        self.assertEqual(report["pending"]["external"], 0)
        self.assertEqual(report["masks"]["peripheral"], 1)
        self.assertEqual(report["vectors"]["main"], MAIN_VECTOR)
        self.assertEqual(report["vectors"]["peripheral"], PERIPHERAL_VECTOR)
        self.assertEqual(report["vectors"]["external"], EXTERNAL_VECTOR)
        self.assertEqual(report["last_vector"], PERIPHERAL_VECTOR)
        self.assertEqual(report["last_source"], PERIPHERAL)
        self.assertEqual(report["counts"][PERIPHERAL]["raised"], 1)
        self.assertEqual(report["counts"][PERIPHERAL]["taken"], 1)
        self.assertEqual(report["counts"][PERIPHERAL]["acked"], 1)
        self.assertEqual(report["counts"][PERIPHERAL]["stopped"], 0)
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertIn("interrupt controller", report["block"])
        self.assertIn("timing", report["scope"])

    def test_report_exposes_view_and_arbitration_external_pending(self):
        block = InterruptController(status=0)
        block.set_external_mask(PERIPHERAL_INTERRUPT)
        block.set_peripheral_mask(1)
        block.raise_peripheral(1)
        report = block.report()
        self.assertEqual(report["pending"]["peripheral"], 1)
        self.assertEqual(report["pending"]["external"] & PERIPHERAL_INTERRUPT,
                         PERIPHERAL_INTERRUPT)
        self.assertEqual(report["pending"]["external_arbitration_view"], 0)

    def test_report_external_state_marker(self):
        standalone = InterruptController()
        self.assertIn("controller logical state",
                      standalone.report()["external_state"])
        uvu = UvuBlock()
        attached = InterruptController(bank=uvu.registers, uvu=uvu)
        self.assertIn("UvuBlock", attached.report()["external_state"])


class BankOwnershipTests(unittest.TestCase):
    def test_standalone_controller_allocates_one_canonical_bank(self):
        block = InterruptController()
        self.assertIsInstance(block.registers, RegisterBank)
        self.assertIs(block.registers.register("GRP"),
                      block.registers.blocks["interrupt.main"]["GRP"][0])
        self.assertIs(block.registers.register("IRQ_MASK"),
                      block.registers.blocks["interrupt.main"]["IRQ_MASK"][0])
        self.assertIs(block.registers.register("PRP"),
                      block.registers.blocks["io.interrupt"]["PRP"][0])
        self.assertIs(block.registers.register("PRP_MASK"),
                      block.registers.blocks["io.interrupt"]["PRP_MASK"][0])

    def test_explicit_bank_cells_are_not_recreated(self):
        bank = RegisterBank(IntCell)
        block = InterruptController(bank=bank)
        self.assertIs(block.registers, bank)
        self.assertIs(block.registers.register("GRP"), bank.register("GRP"))

    def test_constructing_from_supervisor_uses_its_bank(self):
        supervisor = SupervisorBlock()
        block = InterruptController(supervisor=supervisor)
        self.assertIs(block.registers, supervisor.registers)

    def test_constructing_from_uvu_uses_its_bank(self):
        uvu = UvuBlock()
        block = InterruptController(uvu=uvu)
        self.assertIs(block.registers, uvu.registers)


if __name__ == "__main__":
    unittest.main()
