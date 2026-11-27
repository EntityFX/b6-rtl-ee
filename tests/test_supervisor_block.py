import json
import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
sys.path.insert(0, str(SIM / "tools"))
from supervisor_block import (  # noqa: E402
    EXTRACODE, INTERRUPT, MATHEMATICAL, SAVED_FLAGS_MASK,
    HardwareWatch, PrivilegeViolation, SupervisorBlock, SupervisorHalt,
    UnsupportedModifier, UnsupportedRegister, extracode_vector,
)


class SupervisorBlockTests(unittest.TestCase):
    def setUp(self):
        self.block = SupervisorBlock()

    def test_reset_matches_supervisor_control_initial_state(self):
        block = self.block
        self.assertEqual(block.status, 0x40F)
        self.assertEqual(block.mode, INTERRUPT)
        self.assertTrue(block.is_supervisor)
        self.assertTrue(block.arithmetic_stop_blocked)
        for name in ("M23", "M26", "M27", "M28", "M29", "GRP"):
            self.assertEqual(block.registers.register(name).value, 0, name)
        self.assertFalse(block.instruction_watch_active)
        self.assertFalse(block.operand_watch_active)
        self.assertEqual(block.instruction_watch_delay, 0)
        self.assertTrue(block.invert_left_store)
        self.assertTrue(block.invert_right_store)

    def test_modifier_privilege_masks_and_aliases(self):
        block = self.block
        block.mode = MATHEMATICAL
        self.assertEqual(block.read_modifier(0), 0)
        block.write_modifier(0, 777)
        self.assertEqual(block.read_modifier(0), 0)
        block.registers.clock({("M3", 0): 0o123})
        self.assertEqual(block.read_modifier(3), 0o123)
        with self.assertRaises(PrivilegeViolation):
            block.read_modifier(23)
        with self.assertRaises(PrivilegeViolation):
            block.write_modifier(26, 1)

        block.mode = INTERRUPT
        for reg in (17, 28, 29):
            with self.assertRaises(UnsupportedModifier):
                block.read_modifier(reg)
        with self.assertRaises(UnsupportedModifier):
            block.read_modifier(31)
        with self.assertRaises(UnsupportedModifier):
            block.write_modifier(30, 1)

        # 0x20 (bit 5) is unwired; KnownMask 0xC1F drops it.
        block.write_modifier(17, 0x0022)
        self.assertEqual(block.status, 0x0002)
        block.write_modifier(23, 0x77FF)
        self.assertEqual(block.saved_flags, 0x73F)
        block.write_modifier(16, 0o456)
        self.assertEqual(block.read_modifier(16), 0o456)
        self.assertEqual(block.registers.register("C").value, 0o456)

    def test_comparison_address_keeps_assignment_bit_at_write(self):
        block = self.block
        block.status = 0
        block.write_modifier(28, 0x1234)
        self.assertEqual(block.registers.register("M28").value, 0x1234)
        self.assertEqual(block.instruction_watch_delay, 5)
        block.status = 0x001
        block.write_modifier(28, 0x1234)
        self.assertEqual(block.registers.register("M28").value, 0x9234)
        block.write_modifier(29, 0o777)
        self.assertEqual(block.registers.register("M29").value, 0x8000 | 0o777)

    def test_instruction_watch_delay_and_fault_descriptor(self):
        block = self.block
        block.status = 0
        block.write_modifier(28, 0x1234)
        # The write completes, then four more instructions must complete.
        for _ in range(5):
            block.completed_instruction()
        with self.assertRaises(HardwareWatch) as caught:
            block.check_instruction_access(0x1234)
        watch = caught.exception
        self.assertEqual(watch.signal, 1 << 11)
        self.assertTrue(watch.command)
        self.assertEqual(watch.describe(0o100, False).return_word, 0o100)
        self.assertEqual(watch.describe(0o100, False).saved_flags, 0x300)
        self.assertEqual(watch.describe(0o100, True).return_word, 0o101)
        self.assertEqual(watch.describe(0o100, True).saved_flags, 0x200)
        block.completed_instruction()
        with self.assertRaises(HardwareWatch):
            block.check_instruction_access(0x1234)

    def test_operand_watch_direction_and_zero_address(self):
        block = self.block
        block.status = 0
        block.write_modifier(29, 0x55)
        block.check_operand_access(0, True)
        block.check_operand_access(0x56, False)
        with self.assertRaises(HardwareWatch) as caught:
            block.check_operand_access(0x55, False)
        self.assertEqual(caught.exception.signal, 1 << 15)
        self.assertEqual(caught.exception.describe(0o200, False).saved_flags, 0x200)
        self.assertEqual(caught.exception.describe(0o200, True).return_word, 0o201)

        block.status = 0x010
        with self.assertRaises(HardwareWatch) as caught:
            block.check_operand_access(0x55, True)
        self.assertEqual(caught.exception.signal, 1 << 16)
        self.assertEqual(caught.exception.describe(0o200, True).saved_flags, 0x300)

    def test_all_extracode_vectors_and_saved_flags(self):
        block = self.block
        for opcode in range(0x28, 0x40):
            self.assertEqual(extracode_vector(opcode), 0x140 + opcode)
        self.assertEqual(extracode_vector(0x80), 0x170)
        self.assertEqual(extracode_vector(0x88), 0x171)
        for bad in (0x27, 0x40, 0x81):
            with self.assertRaises(ValueError):
                extracode_vector(bad)

        block.status = 0x40F
        block.mode = INTERRUPT
        block.registers.clock({("H", 0): 1, ("ApplyC", 0): 1})
        transfer = block.enter_extracode(0x32, 0o777, 0o123)
        # CaptureFlags = 0x403 | 0x08 | 0x10 | 0x100; mask 0x130.
        self.assertEqual(block.saved_flags, 0x40B)
        self.assertEqual(block.registers.register("M26").value, 0o123)
        self.assertEqual(transfer.k, 0x172)
        self.assertEqual(transfer.extracode_address, 0o777)
        self.assertFalse(transfer.right)
        self.assertFalse(transfer.apply_c)
        self.assertEqual(block.mode, EXTRACODE)
        self.assertEqual(block.status & 0x403, 0x403)

    def test_external_entry_saves_instruction_address(self):
        block = self.block
        block.status = 0x40F
        block.mode = MATHEMATICAL
        block.registers.clock({("H", 0): 1, ("ApplyC", 0): 1})
        transfer = block.enter_external(0o123)
        self.assertEqual(block.saved_flags, 0x513)
        self.assertEqual(block.registers.register("M27").value, 0o123)
        self.assertEqual(transfer.k, 0x141)
        self.assertEqual(block.mode, INTERRUPT)

    def test_stop_policy_truth_table_matches_control_flags(self):
        block = self.block
        for blocked in (False, True):
            for bit2 in (0, 1):
                for bit3 in (0, 1):
                    for arith in (0, 1, 2, 3):
                        for control in (0, 1, 2, 3):
                            signal = ((arith << 21) | ((control & 1) << 14) |
                                      ((control & 2) << 19))
                            status = (bit2 << 2) | (bit3 << 3)
                            block.arithmetic_stop_blocked = blocked
                            block.status = status
                            decision = block.stop_decision(signal)
                            expected_arith = arith != 0
                            expected_control = control != 0
                            stop = (0x004 | 0x008) if expected_arith else (
                                0x008 if expected_control else 0x004)
                            expected = ((not expected_arith or not blocked) and
                                        (status & stop) != 0)
                            self.assertEqual(decision["arithmetic"], expected_arith)
                            self.assertEqual(decision["control"], expected_control)
                            self.assertEqual(decision["halt"], expected)

    def test_accept_interrupt_stop_policy_and_entry(self):
        block = self.block
        block.status = 0x004
        block.arithmetic_stop_blocked = False
        with self.assertRaises(SupervisorHalt) as caught:
            block.accept_internal_interrupt(1 << 21, 0o100, 0x300)
        self.assertEqual(caught.exception.signal, 1 << 21)
        self.assertEqual(block.internal_interrupts, 0)

        block.arithmetic_stop_blocked = True
        transfer = block.accept_internal_interrupt(1 << 21, 0o100, 0x300)
        self.assertEqual(transfer.k, 0x140)
        self.assertEqual(block.internal_interrupts, 1 << 21)
        self.assertEqual(block.registers.register("M27").value, 0o100)

    def test_internal_entry_composes_saved_bits_and_latches_cause(self):
        block = self.block
        block.status = 0x40F
        block.mode = MATHEMATICAL
        block.registers.clock({("H", 0): 0, ("ApplyC", 0): 1})
        transfer = block.enter_internal(0x1234, 0o456, 0x133)
        # capture 0x413 (bit 10, not bit 8); mask 0x300 clears nothing here;
        # OR saved & 0x330 (0x120) gives 0x533.
        self.assertEqual(block.saved_flags, 0x533)
        self.assertEqual(block.registers.register("M27").value, 0o456)
        self.assertEqual(block.internal_interrupts, 0x1234)
        self.assertEqual(transfer.k, 0x140)

    def test_return_from_interrupt_selectors_and_restore(self):
        block = self.block
        block.status = 0
        saved = 0x403 | (INTERRUPT << 2) | 0x10 | 0x100
        block.registers.clock({
            ("M23", 0): saved, ("M26", 0): 0o123, ("M27", 0): 0o456,
        })
        transfer = block.return_from_interrupt(2)
        self.assertEqual(transfer.k, 0o123)
        self.assertTrue(transfer.right)
        self.assertTrue(transfer.apply_c)
        self.assertEqual(block.status, 0x403)
        self.assertEqual(block.mode, INTERRUPT)
        self.assertEqual(block.return_from_interrupt(3).k, 0o456)
        self.assertEqual(block.return_from_interrupt(0).k, 0)
        block.mode = MATHEMATICAL
        with self.assertRaises(PrivilegeViolation):
            block.return_from_interrupt(2)

    def test_grp_mask_and_supervisor_register_space_boundary(self):
        block = self.block
        block.latch_internal_cause(0x1234)
        self.assertEqual(block.read_register(0x1F), 0x1234)
        block.write_register(0x1F, 0x0F00)
        self.assertEqual(block.internal_interrupts, 0x0200)
        block.write_register(0x40, 0)
        self.assertFalse(block.arithmetic_stop_blocked)
        block.write_register(0x41, 0)
        self.assertTrue(block.arithmetic_stop_blocked)
        block.write_register(0x44, 0)
        self.assertTrue(block.invert_left_store)
        self.assertFalse(block.invert_right_store)
        for reg in (0x00, 0x10, 0x20, 0x60):
            with self.assertRaises(UnsupportedRegister):
                block.read_register(reg)
            with self.assertRaises(UnsupportedRegister):
                block.write_register(reg, 0)
        block.mode = MATHEMATICAL
        with self.assertRaises(PrivilegeViolation):
            block.read_register(0x1F)

    def test_invalid_inputs_and_unknown_control_flags_rejected(self):
        block = self.block
        with self.assertRaises(ValueError):
            block.status = 0x20
        with self.assertRaises(IndexError):
            block.read_modifier(-1)
        with self.assertRaises(IndexError):
            block.write_modifier(32, 0)
        with self.assertRaises(ValueError):
            block.check_instruction_access(1 << 16)
        with self.assertRaises(TypeError):
            block.check_operand_access(0x10, 1)
        with self.assertRaises(ValueError):
            block.latch_internal_cause(1 << 48)
        with self.assertRaises(TypeError):
            block.return_from_interrupt(None)

    def test_irq_mask_is_a_shared_bank_cell_owned_by_interrupt_main(self):
        block = self.block
        cell = block.registers.register("IRQ_MASK")
        self.assertIs(block._irq_mask, cell)
        self.assertIs(block.registers.blocks["interrupt.main"]["IRQ_MASK"][0], cell)
        self.assertIs(block._grp, block.registers.register("GRP"))
        self.assertEqual(cell.bits, 48)
        self.assertEqual(block.irq_mask, 0)
        self.assertEqual(block.masked_interrupts(), 0)

    def test_irq_mask_set_read_and_48_bit_boundaries(self):
        block = self.block
        block.set_irq_mask(0x0123456789AB)
        self.assertEqual(block.irq_mask, 0x0123456789AB)
        self.assertEqual(block.registers.register("IRQ_MASK").value, 0x0123456789AB)
        block.irq_mask = 0xFEDCBA987654
        self.assertEqual(block.irq_mask, 0xFEDCBA987654)
        maximum = (1 << 48) - 1
        block.irq_mask = maximum
        self.assertEqual(block.irq_mask, maximum)
        for invalid in (-1, 1 << 48, 1 << 63):
            with self.assertRaises(ValueError):
                block.set_irq_mask(invalid)
            self.assertEqual(block.irq_mask, maximum)
        with self.assertRaises(ValueError):
            block.irq_mask = None
        with self.assertRaises(ValueError):
            block.set_irq_mask(True)
        self.assertEqual(block.irq_mask, maximum)

    def test_mask_applies_only_to_the_masked_view(self):
        block = self.block
        block.latch_internal_cause(0x123456789ABC)
        block.set_irq_mask(0xFFFF0000FFFF)
        self.assertEqual(block.internal_interrupts, 0x123456789ABC)
        self.assertEqual(block.masked_interrupts(), 0x123400009ABC)
        self.assertEqual(block.read_register(0x1F), 0x123456789ABC)
        self.assertEqual(block.internal_interrupts, 0x123456789ABC)
        block.set_irq_mask(0)
        self.assertEqual(block.masked_interrupts(), 0)
        self.assertEqual(block.internal_interrupts, 0x123456789ABC)

    def test_mask_does_not_change_accept_halt_or_register_semantics(self):
        block = self.block
        cause = 1 << 47
        block.latch_internal_cause(cause)
        block.set_irq_mask(0)
        self.assertEqual(block.internal_interrupts, cause)
        self.assertEqual(block.masked_interrupts(), 0)

        block.status = 0x004
        block.arithmetic_stop_blocked = False
        block.set_irq_mask((1 << 48) - 1)
        with self.assertRaises(SupervisorHalt):
            block.accept_internal_interrupt(1 << 21, 0o100, 0x300)
        self.assertEqual(block.internal_interrupts, cause)

        block.status = 0
        block.arithmetic_stop_blocked = True
        block.set_irq_mask(0x300)
        transfer = block.accept_internal_interrupt(1 << 21, 0o101, 0x300)
        self.assertEqual(transfer.k, 0x140)
        self.assertEqual(block.internal_interrupts, cause | (1 << 21))
        self.assertEqual(block.masked_interrupts(), 0)

        block.write_register(0x1F, cause | (1 << 21))
        self.assertEqual(block.internal_interrupts, cause | (1 << 21))
        self.assertEqual(block.masked_interrupts(), 0)
        block.latch_internal_cause(0x300)
        self.assertEqual(block.masked_interrupts(), 0x300)

    def test_clear_zeroes_mask_and_preserves_grp_while_reset_clears_both(self):
        block = self.block
        block.latch_internal_cause(0xDEADBEEF)
        block.set_irq_mask((1 << 48) - 1)
        block.clear()
        self.assertEqual(block.irq_mask, 0)
        self.assertEqual(block.masked_interrupts(), 0)
        self.assertEqual(block.internal_interrupts, 0xDEADBEEF)
        self.assertEqual(block.registers.register("IRQ_MASK").value, 0)
        block.set_irq_mask(0x1234)
        block.reset_cpu()
        self.assertEqual(block.irq_mask, 0)
        self.assertEqual(block.internal_interrupts, 0)

    def test_resources_come_from_gates_and_registry(self):
        block = self.block
        report = block.resources()
        self.assertEqual(report["nand_gates"], len(block.circuit.gates))
        self.assertEqual(report["packages"], (len(block.circuit.gates) + 3) // 4)
        self.assertEqual(report["part"], "K155LA3")
        self.assertNotIn("delay_ns", report)
        self.assertEqual(report["owners"]["cu.supervisor"],
                         ["M17", "M23", "M26", "M27", "M28", "M29", "R"])
        self.assertEqual(report["owners"]["interrupt.main"], ["GRP", "IRQ_MASK"])
        self.assertEqual(block.report()["owners"], report["owners"])

    def test_cross_check_and_netlist_export(self):
        report = self.block.verify(samples=256)
        self.assertGreater(report["checked"], 1000)
        self.assertEqual(report["gates"], len(self.block.circuit.gates))
        with tempfile.TemporaryDirectory() as directory:
            path = self.block.export_netlist(Path(directory) / "supervisor.json")
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["schema"], "besm6-nand-netlist-v1")
            self.assertEqual(len(data["gates"]), len(self.block.circuit.gates))
            self.assertFalse(data["physical_pinout_verified"])
            with self.assertRaises(FileExistsError):
                self.block.export_netlist(path)


if __name__ == "__main__":
    unittest.main()
