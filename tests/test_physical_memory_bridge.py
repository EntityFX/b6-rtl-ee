"""W1 native memory bridge: raw50 control, buffers, DMA and refusals."""

from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from memory_control_policy import MemoryControlFault, Word50Policy  # noqa: E402
from physical_memory_bridge import (  # noqa: E402
    ControlBitsAbsent, MemoryProtectionFault, NativeDmaConflict, PhysicalMemoryBridge,
)


def command_word(data):
    """Command control: both parity bits cleared by Form(False, False)."""
    return Word50Policy.form(data, False, False)


class PhysicalMemoryBridgeTests(unittest.TestCase):
    def setUp(self):
        self.bridge = PhysicalMemoryBridge()
        self.bridge.initialize()

    def test_form_parity_and_independent_validation(self):
        data = (0x123456789ABC ^ 0) & ((1 << 48) - 1)
        raw = Word50Policy.form(data, False, True)
        left_parity = (data >> 24).bit_count() & 1
        right_parity = (data & 0xFFFFFF).bit_count() & 1
        self.assertEqual(raw & ((1 << 48) - 1), data)
        self.assertEqual(raw >> 49, left_parity)
        self.assertEqual((raw >> 48) & 1, right_parity)
        self.assertTrue(Word50Policy.valid_instruction(raw, False))
        self.assertFalse(Word50Policy.valid_instruction(raw, True))
        # Form with different inversions deliberately yields a bad operand.
        self.assertFalse(Word50Policy.valid_operand(raw))
        self.assertTrue(Word50Policy.valid_operand(
            Word50Policy.form(data, True, True)))

    def test_functional_import_has_no_invented_control_bits(self):
        self.bridge.import_functional_48(0o1000, 0x1234)
        with self.assertRaises(ControlBitsAbsent):
            self.bridge.read_math(0o1000)
        raw = self.bridge.declare_functional_control(
            0o1000, invert_left=True, invert_right=True)
        self.assertEqual(self.bridge.read_math(0o1000), 0x1234)
        self.assertEqual(raw, Word50Policy.form(0x1234, True, True))

    def test_brz_capacity_eight_and_oldest_first(self):
        for index in range(9):
            self.bridge.enqueue_store(
                0o2000 + index, index, invert_left=True, invert_right=True)
        snapshot = self.bridge.snapshot()
        self.assertEqual(len(snapshot["brz"]), 8)
        self.assertEqual([entry[0] for entry in snapshot["brz"]],
                         [0o2000 + index for index in range(1, 9)])
        published = self.bridge.flush_all()
        self.assertEqual(published, 8)
        self.assertEqual(self.bridge.read_math(0o2000 + 1), 1)
        self.assertEqual(self.bridge.read_math(0o2000), 0)

    def test_self_modification_invalidates_instruction_buffer(self):
        raw = command_word(0o040100)  # command control, left half valid
        self.bridge.import_raw50(0o2000, raw)
        first = self.bridge.fetch_instruction(0o2000, right=False)
        self.assertEqual(first, 0o040100)
        self.assertEqual(len(self.bridge.snapshot()["brs"]), 1)
        self.bridge.enqueue_store(
            0o2000, 0o040200, invert_left=False, invert_right=False)
        self.bridge.flush_oldest()
        self.assertEqual(self.bridge.snapshot()["brz_publications"], 1)
        self.assertGreaterEqual(self.bridge.snapshot()["brs_invalidations"], 1)
        second = self.bridge.fetch_instruction(0o2000, right=False)
        self.assertEqual(second, 0o040200)

    def test_invalid_instruction_control_is_refused(self):
        data = 0o040100
        raw = Word50Policy.form(data, True, True)
        self.bridge.import_raw50(0o2000, raw)
        with self.assertRaises(MemoryControlFault):
            self.bridge.fetch_instruction(0o2000, right=False)

    def test_panel_one_to_seven_requires_supervisor(self):
        with self.assertRaises(MemoryProtectionFault):
            self.bridge.panel_read(1)
        raw = self.bridge.panel_write(
            1, 0x2A, invert_left=True, invert_right=True, supervisor=True)
        self.assertEqual(self.bridge.panel_read(1, supervisor=True), 0x2A)
        self.assertEqual(raw, Word50Policy.form(0x2A, True, True))

    def test_zero_operand_and_protected_page(self):
        self.assertEqual(self.bridge.read_math(0), 0)
        self.bridge.enqueue_store(
            0, 7, invert_left=True, invert_right=True)
        self.assertEqual(self.bridge.snapshot()["brz"], [])
        self.bridge.mapping.set_protected(1, True)
        with self.assertRaises(MemoryProtectionFault):
            self.bridge.read_math(1024)
        self.assertEqual(self.bridge.read_math(
            1024, protection_blocked=True), 0)

    def test_dma_bypass_uses_raw50_without_operand_control_check(self):
        raw = command_word(0x1234)
        self.bridge.write_raw(0o5000, raw)
        self.assertEqual(self.bridge.dma_read(0o5000, 1), [raw])
        self.bridge.dma_write(0o6000, [raw, raw])
        self.assertEqual(self.bridge.snapshot()["dma_words"], 3)
        self.assertEqual(self.bridge.read_raw(0o6001), raw)

    def test_dma_conflict_refuses_until_explicit_coherence(self):
        old = command_word(0o123)
        new = command_word(0o456)
        self.bridge.import_raw50(0o2000, old)
        self.assertEqual(self.bridge.fetch_instruction(0o2000), 0o123)
        self.bridge.enqueue_store(0o2000, 0o111, invert_left=False, invert_right=False)
        untouched = self.bridge.read_raw(0o1777)
        with self.assertRaises(NativeDmaConflict):
            self.bridge.dma_write(0o1777, [new, new])
        self.assertEqual(self.bridge.read_raw(0o1777), untouched)
        with self.assertRaises(NativeDmaConflict):
            self.bridge.dma_read_word(0o2000)
        self.bridge.flush_all()
        self.assertEqual(self.bridge.fetch_instruction(0o2000), 0o111)
        with self.assertRaisesRegex(NativeDmaConflict, "cached instruction"):
            self.bridge.dma_write_word(0o2000, new)
        self.bridge.invalidate_buffers(0o2000)
        self.bridge.dma_write_word(0o2000, new)
        self.assertEqual(self.bridge.fetch_instruction(0o2000), 0o456)
        with self.assertRaises(ValueError):
            self.bridge.dma_write(32767, [new, new])

    def test_supervisor_direct_fetch_allows_physical_page_zero(self):
        raw = command_word(0o040100)
        self.bridge.import_raw50(0o140, raw)
        with self.assertRaises(MemoryProtectionFault):
            self.bridge.fetch_instruction(0o140)
        self.assertEqual(
            self.bridge.fetch_instruction(0o140, supervisor=True), 0o040100)
        self.assertEqual(len(self.bridge.snapshot()["brs"]), 1)
        self.assertEqual(self.bridge.snapshot()["brs_tags"],
                         [(True, "physical")])
        # protection_blocked does not reopen the ordinary page-zero path.
        with self.assertRaises(MemoryProtectionFault):
            self.bridge.fetch_instruction(0o140, protection_blocked=True)
        with self.assertRaises(TypeError):
            self.bridge.fetch_instruction(0o140, supervisor=1)

    def test_supervisor_direct_fetch_reads_panel_register(self):
        self.bridge.panel_write(
            1, 0x1234, invert_left=False, invert_right=False, supervisor=True)
        self.assertEqual(
            self.bridge.fetch_instruction(1, supervisor=True), 0x1234)
        self.assertEqual(self.bridge.snapshot()["brs_tags"], [(True, "panel")])
        with self.assertRaises(MemoryProtectionFault):
            self.bridge.panel_read(1)

    def test_brs_tags_separate_supervisor_from_mapped_fetch(self):
        raw = command_word(0o040100)
        self.bridge.import_raw50(0o2000, raw)
        self.bridge.fetch_instruction(0o2000, supervisor=True)
        # Mathematical page 3 maps onto the same physical cell as direct 0o2000.
        self.bridge.mapping.set_page(3, 1)
        self.bridge.fetch_instruction(0o6000)
        snapshot = self.bridge.snapshot()
        self.assertEqual(len(snapshot["brs"]), 2)
        self.assertEqual(snapshot["brs_tags"],
                         [(True, "physical"), (False, "physical")])


if __name__ == "__main__":
    unittest.main()
