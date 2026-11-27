"""D4.3 contract tests: supervisor save/restore and interrupt/extracode ABI boundaries.

Grounded in supervisor_block.py / interrupt_delivery.py contracts only.
No boot proof, no host substitution, no 0x141 remap, no S7 path changes.
"""

from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from interrupt_delivery import (  # noqa: E402
    EXTERNAL_VECTOR,
    INTERNAL_VECTOR,
    InterruptDelivery,
    UnsupportedDelivery,
)
from supervisor_block import (  # noqa: E402
    ADDRESS_CONTROL_MASK,
    EXTRACODE,
    INTERRUPT,
    KIND_EXTERNAL,
    KIND_EXTRACODE,
    KIND_INTERNAL,
    MATHEMATICAL,
    SAVED_FLAGS_MASK,
    SupervisorBlock,
    capture_flags,
    reference_saved,
)


class CaptureFlagsAndReferenceSavedTests(unittest.TestCase):
    def test_capture_flags_layout(self):
        # Bits 0,1,10 from status ADDRESS_CONTROL_MASK (0x403); 2-3 mode;
        # 4 apply_c; 8 right. Other bits in KNOWN_MASK are not captured.
        status = 0xC1F
        self.assertEqual(
            capture_flags(status, mode=INTERRUPT, apply_c=True, right=True),
            (status & ADDRESS_CONTROL_MASK) | (INTERRUPT << 2) | 0x10 | 0x100,
        )
        self.assertEqual(
            capture_flags(0, mode=MATHEMATICAL, apply_c=False, right=False), 0)

    def test_reference_saved_external_is_captured_flags(self):
        captured = capture_flags(0x40F, INTERRUPT, True, True)
        self.assertEqual(
            reference_saved(KIND_EXTERNAL, 0x40F, INTERRUPT, True, True, 0x73F),
            captured & 0x7FFF,
        )

    def test_reference_saved_extracode_masks_0x130(self):
        captured = capture_flags(0x40F, INTERRUPT, True, True)
        self.assertEqual(
            reference_saved(KIND_EXTRACODE, 0x40F, INTERRUPT, True, True, 0x73F),
            captured & ~0x130 & 0x7FFF,
        )

    def test_reference_saved_internal_or_semantics(self):
        # Internal: (captured & ~0x300) | (saved_flags & 0x330).
        # Bits 8,9 come from saved_flags; bits 4,5 are ORed with captured.
        status = 0x403
        mode = EXTRACODE
        captured = capture_flags(status, mode, apply_c=True, right=False)
        # captured has bit4 set, bit8 clear
        self.assertTrue(captured & 0x10)
        self.assertFalse(captured & 0x100)
        saved_flags = 0x320  # bits 5,8,9 set
        expected = ((captured & ~0x300) | (saved_flags & 0x330)) & 0x7FFF
        got = reference_saved(KIND_INTERNAL, status, mode, True, False, saved_flags)
        self.assertEqual(got, expected)
        # bit4 ORed: captured had it, saved_flags did not -> still set
        self.assertTrue(got & 0x10)
        # bit5 ORed from saved_flags
        self.assertTrue(got & 0x20)
        # bits 8,9 from saved_flags only
        self.assertTrue(got & 0x100)
        self.assertTrue(got & 0x200)


class SupervisorSaveRestoreContractTests(unittest.TestCase):
    def _new_supervisor(self, *, status=0, mode=MATHEMATICAL, apply_c=False,
                        right=False):
        sup = SupervisorBlock()
        sup.status = status & 0xC1F
        sup.mode = mode
        sup.registers.clock({("ApplyC", 0): 1 if apply_c else 0})
        sup.registers.clock({("H", 0): 1 if right else 0})
        return sup

    def test_enter_internal_saves_m23_m27_sets_mode_and_vector(self):
        sup = self._new_supervisor(status=0x403, mode=EXTRACODE,
                                   apply_c=True, right=True)
        saved_flags = 0x330
        before_grp = sup.internal_interrupts
        signal = 1 << 20
        transfer = sup.enter_internal(signal, return_word=0o1234,
                                      saved_flags=saved_flags)

        self.assertEqual(transfer.k, INTERNAL_VECTOR)
        self.assertFalse(transfer.right)
        self.assertFalse(transfer.apply_c)
        self.assertIsNone(transfer.extracode_address)

        expected_m23 = reference_saved(
            KIND_INTERNAL, 0x403, EXTRACODE, True, True, saved_flags)
        self.assertEqual(sup.saved_flags, expected_m23 & SAVED_FLAGS_MASK)
        self.assertEqual(sup.registers.register("M27").value, 0o1234)
        self.assertEqual(sup.mode, INTERRUPT)
        self.assertEqual(sup.status & ADDRESS_CONTROL_MASK, ADDRESS_CONTROL_MASK)
        self.assertEqual(sup.internal_interrupts, before_grp | signal)

    def test_enter_extracode_saves_m23_m26_sets_mode_and_vector(self):
        sup = self._new_supervisor(status=0x403, mode=MATHEMATICAL,
                                   apply_c=False, right=True)
        transfer = sup.enter_extracode(opcode=0o70, effective_address=0o321,
                                       return_word=0o4567)

        self.assertEqual(transfer.k, 0o570)
        self.assertFalse(transfer.right)
        self.assertFalse(transfer.apply_c)
        self.assertEqual(transfer.extracode_address, 0o321)

        expected_m23 = reference_saved(
            KIND_EXTRACODE, 0x403, MATHEMATICAL, False, True, 0)
        self.assertEqual(sup.saved_flags, expected_m23 & SAVED_FLAGS_MASK)
        self.assertEqual(sup.registers.register("M26").value, 0o4567)
        self.assertEqual(sup.mode, EXTRACODE)
        self.assertEqual(sup.status & ADDRESS_CONTROL_MASK, ADDRESS_CONTROL_MASK)

    def test_return_from_interrupt_selector3_restores_from_m23_and_m27(self):
        sup = self._new_supervisor(status=0x403, mode=EXTRACODE,
                                   apply_c=True, right=False)
        saved_flags = 0o320  # bit8 right + bit5 + bit4 apply_c
        sup.enter_internal(0o12, return_word=0o765, saved_flags=saved_flags)
        expected_m23 = reference_saved(
            KIND_INTERNAL, 0x403, EXTRACODE, True, False, saved_flags)
        self.assertEqual(sup.saved_flags, expected_m23 & SAVED_FLAGS_MASK)

        # Mutate status bits outside ADDRESS_CONTROL_MASK to verify they are preserved.
        sup.status = (sup.status | 0x010) & 0xC1F  # set bit4 in M17 status word
        status_before_return = sup.status

        transfer = sup.return_from_interrupt(3)  # selector 3 -> M27
        self.assertEqual(transfer.k, 0o765)
        self.assertEqual(transfer.right, bool(expected_m23 & 0x100))
        self.assertEqual(transfer.apply_c, bool(expected_m23 & 0x10))
        self.assertEqual(sup.mode, (expected_m23 >> 2) & 3)
        self.assertEqual(
            sup.status & ADDRESS_CONTROL_MASK,
            expected_m23 & ADDRESS_CONTROL_MASK,
        )
        self.assertEqual(
            sup.status & ~ADDRESS_CONTROL_MASK,
            status_before_return & ~ADDRESS_CONTROL_MASK,
        )
        # M23 is preserved after return (no clear).
        self.assertEqual(sup.saved_flags, expected_m23 & SAVED_FLAGS_MASK)

    def test_return_from_interrupt_selector2_uses_m26(self):
        sup = self._new_supervisor(status=0, mode=MATHEMATICAL,
                                   apply_c=False, right=False)
        sup.enter_extracode(opcode=0o70, effective_address=0, return_word=0o2345)
        transfer = sup.return_from_interrupt(2)
        self.assertEqual(transfer.k, 0o2345)
        self.assertEqual(sup.registers.register("M26").value, 0o2345)

    def test_return_from_interrupt_other_selector_returns_zero(self):
        # Selectors other than 2/3 return k=0; M23/mode/status restore still apply.
        for selector in (0, 1, 4, 7):
            sup = self._new_supervisor()
            sup.enter_internal(1, return_word=0o111, saved_flags=0)
            transfer = sup.return_from_interrupt(selector)
            self.assertEqual(transfer.k, 0)

    def test_return_from_interrupt_requires_supervisor_mode(self):
        sup = self._new_supervisor(mode=MATHEMATICAL)
        # Force mode to mathematical; return_from_interrupt must refuse.
        sup.mode = MATHEMATICAL
        with self.assertRaises(Exception) as caught:
            sup.return_from_interrupt(3)
        self.assertEqual(type(caught.exception).__name__, "PrivilegeViolation")

    def test_enter_internal_composes_m23_with_circuit_equivalence(self):
        # Cross-check SupervisorBlock._saved (NAND circuit path) against
        # reference_saved for representative internal cases.
        cases = [
            (0x403, EXTRACODE, True, False, 0o330),
            (0x000, MATHEMATICAL, False, False, 0),
            (0x40F, INTERRUPT, True, True, 0x73F),
        ]
        for status, mode, apply_c, right, saved_flags in cases:
            sup = self._new_supervisor(status=status, mode=mode,
                                       apply_c=apply_c, right=right)
            sup.enter_internal(0, return_word=0, saved_flags=saved_flags)
            expected = reference_saved(
                KIND_INTERNAL, status, mode, apply_c, right, saved_flags)
            self.assertEqual(sup.saved_flags, expected & SAVED_FLAGS_MASK)


class InterruptBoundaryNoRemapContractTests(unittest.TestCase):
    def test_0x141_signal_refused_no_mutation_no_remap(self):
        sup = SupervisorBlock()
        sup.status = 0
        delivery = InterruptDelivery(supervisor=sup)
        before = sup.registers.snapshot()
        mode_before = sup.mode

        with self.assertRaises(UnsupportedDelivery) as caught:
            delivery.deliver_signal(
                1 << 20, 0o100, 0x300, vector=EXTERNAL_VECTOR, source="external")

        self.assertEqual(caught.exception.vector, EXTERNAL_VECTOR)
        self.assertNotEqual(caught.exception.vector, INTERNAL_VECTOR)
        self.assertEqual(sup.registers.snapshot(), before)
        self.assertEqual(sup.mode, mode_before)
        self.assertEqual(sup.internal_interrupts, 0)
        self.assertEqual(delivery.report()["delivered"], 0)
        self.assertEqual(delivery.report()["unsupported_total"], 1)

    def test_supervisor_vector_constants_are_distinct(self):
        # Contract pin: internal 0x140, external 0x141; no remap.
        self.assertEqual(INTERNAL_VECTOR, 0x140)
        self.assertEqual(EXTERNAL_VECTOR, 0x141)


if __name__ == "__main__":
    unittest.main()
