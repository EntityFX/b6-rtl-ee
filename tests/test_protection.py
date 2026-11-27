import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from protection import (  # noqa: E402
    ASSIGNMENT_BLOCKED, CAUSE_ILLEGAL_INSTRUCTION,
    CAUSE_INSTRUCTION_PROTECTION, CAUSE_OPERAND_PROTECTION, EXTRACODE,
    INTERNAL_VECTOR, INTERRUPT, MATHEMATICAL, PROTECTION_BLOCKED,
    AccessKind, AddressBoundsError, InstructionProtectionFault,
    OperandProtectionFault, PrivilegeFault, ProtectionBlock, ProtectionFault,
    protection_stop_decision,
)
from address_unit import IntCell  # noqa: E402
from memory_block import PAGES, PAGE_WORDS, PageMap  # noqa: E402
from register_map import RegisterBank  # noqa: E402
from supervisor_block import (  # noqa: E402
    EXTRACODE as SUP_EXTRACODE, INTERNAL_VECTOR as SUP_INTERNAL_VECTOR,
    INTERRUPT as SUP_INTERRUPT, MATHEMATICAL as SUP_MATHEMATICAL,
    SupervisorBlock,
)


def bind_identity(bank):
    for page in range(PAGES):
        bank.register("RP", page).clock(page)


class LiveMode:
    def __init__(self, mode):
        self.mode = mode


class LiveFlag:
    def __init__(self, flag):
        self.is_supervisor = flag


class CanonicalStateTests(unittest.TestCase):
    def setUp(self):
        self.bank = RegisterBank(IntCell)
        bind_identity(self.bank)
        self.block = ProtectionBlock(bank=self.bank)

    def test_binds_canonical_cells_without_second_storage(self):
        block, bank = self.block, self.bank
        self.assertIs(block.registers, bank)
        self.assertIs(block._rz, bank.register("RZ"))
        self.assertIs(block._m17, bank.register("M17"))
        self.assertIs(block._grp, bank.register("GRP"))
        self.assertIs(block._k, bank.register("K"))
        self.assertIs(block._h, bank.register("H"))
        for page in range(PAGES):
            self.assertIs(block._rp[page], bank.register("RP", page))
        self.assertEqual(len(bank.blocks["memory.mapping"]["RP"]), PAGES)

    def test_own_bank_starts_with_identity_rp_and_clear_rz(self):
        block = ProtectionBlock()
        self.assertIsInstance(block.registers, RegisterBank)
        self.assertEqual(
            [block.registers.register("RP", p).value for p in range(PAGES)],
            list(range(PAGES)))
        self.assertEqual(block.registers.register("RZ").value, 0)
        self.assertEqual(block.registers.register("M17").value, 0)
        self.assertTrue(block.default_supervisor)

    def test_canonical_cell_writes_change_decisions_immediately(self):
        block, bank = self.block, self.bank
        result = block.check_operand(5, supervisor=False)
        self.assertEqual(result.physical_address, 5)

        bank.register("RZ").clock(1 << 0)
        with self.assertRaises(OperandProtectionFault):
            block.check_operand(5, supervisor=False)
        bank.register("RZ").clock(0)

        bank.register("RP", 0).clock(7)
        result = block.check_operand(5, supervisor=False)
        self.assertEqual(result.physical_address, 7 * PAGE_WORDS + 5)

        bank.register("RZ").clock(1 << 0)
        bank.register("M17").clock(PROTECTION_BLOCKED)
        result = block.check_operand(5, supervisor=False)
        self.assertEqual(result.physical_address, 7 * PAGE_WORDS + 5)
        self.assertTrue(result.protection_blocked)

        bank.register("M17").clock(0)
        bank.register("RZ").clock(1 << 2)
        bank.register("K").clock(0o1000)
        bank.register("H").clock(1)
        with self.assertRaises(OperandProtectionFault) as caught:
            block.check_operand(2 * PAGE_WORDS + 1, supervisor=False)
        self.assertEqual(caught.exception.return_word, 0o1001)
        self.assertEqual(caught.exception.saved_flags, 0x300)


class OperandProtectionTests(unittest.TestCase):
    def setUp(self):
        self.bank = RegisterBank(IntCell)
        bind_identity(self.bank)
        self.block = ProtectionBlock(bank=self.bank)

    def test_allowed_operand_read_and_write(self):
        block = self.block
        read = block.check_operand(0x1234, False, supervisor=False)
        self.assertTrue(read.allowed)
        self.assertEqual(read.access, AccessKind.OPERAND_READ)
        self.assertEqual(read.page, 0x1234 >> 10)
        self.assertEqual(read.physical_address, 0x1234)
        self.assertFalse(read.zero_operand)
        self.assertFalse(read.panel_register)
        self.assertEqual(read.cause, 0)
        self.assertIsNone(read.fault)

        write = block.check_operand(0x1234, True, supervisor=False)
        self.assertTrue(write.allowed)
        self.assertEqual(write.access, AccessKind.OPERAND_WRITE)
        self.assertEqual(write.physical_address, 0x1234)

    def test_zero_operand_bypasses_protection(self):
        self.bank.register("RZ").clock(1 << 0)
        result = self.block.check_operand(0, False, supervisor=False)
        self.assertTrue(result.allowed)
        self.assertTrue(result.zero_operand)
        self.assertIsNone(result.physical_address)
        self.assertFalse(result.panel_register)
        self.assertTrue(result.rz_protected)

    def test_zero_assignment_does_not_close_an_operand_page(self):
        self.bank.register("RP", 1).clock(0)
        result = self.block.check_operand(PAGE_WORDS + 3, supervisor=False)
        self.assertTrue(result.allowed)
        self.assertFalse(result.page_assigned)
        self.assertEqual(result.physical_address, 3)

    def test_protected_page_read_and_write_are_denied(self):
        self.bank.register("RZ").clock(1 << 2)
        address = 2 * PAGE_WORDS + 5
        for write, kind in ((False, AccessKind.OPERAND_READ),
                            (True, AccessKind.OPERAND_WRITE)):
            with self.assertRaises(OperandProtectionFault) as caught:
                self.block.check_operand(address, write, supervisor=False)
            fault = caught.exception
            self.assertIsInstance(fault, ProtectionFault)
            self.assertEqual(fault.access, kind)
            self.assertEqual(fault.address, address)
            self.assertEqual(fault.page, 2)
            self.assertEqual(fault.cause, CAUSE_OPERAND_PROTECTION | (2 << 4))
            self.assertEqual(fault.vector, INTERNAL_VECTOR)

    def test_other_pages_remain_allowed(self):
        self.bank.register("RZ").clock(1 << 2)
        result = self.block.check_operand(3 * PAGE_WORDS + 1, supervisor=False)
        self.assertTrue(result.allowed)
        self.assertEqual(result.physical_address, 3 * PAGE_WORDS + 1)

    def test_m17_protection_blocked_bypasses_rz(self):
        self.bank.register("RZ").clock(1 << 2)
        self.bank.register("M17").clock(PROTECTION_BLOCKED)
        result = self.block.check_operand(2 * PAGE_WORDS, supervisor=False)
        self.assertTrue(result.allowed)
        self.assertTrue(result.protection_blocked)
        self.assertTrue(result.rz_protected)
        self.assertEqual(result.physical_address, 2 * PAGE_WORDS)

    def test_supervisor_panel_exemption_only_suppresses_rz(self):
        self.bank.register("RZ").clock(1 << 0)
        self.bank.register("RP", 0).clock(7)
        with self.assertRaises(OperandProtectionFault):
            self.block.check_operand(5, supervisor=False)
        result = self.block.check_operand(5, supervisor=True)
        self.assertTrue(result.allowed)
        self.assertFalse(result.panel_register)
        self.assertEqual(result.physical_address, 7 * PAGE_WORDS + 5)

        # Supervisor mode does not exempt a non-panel mathematical address.
        self.bank.register("RZ").clock(1 << 1)
        with self.assertRaises(OperandProtectionFault):
            self.block.check_operand(PAGE_WORDS, supervisor=True)

    def test_assignment_blocked_selects_direct_resolution_not_protection(self):
        self.bank.register("RP", 0).clock(9)
        self.bank.register("M17").clock(ASSIGNMENT_BLOCKED)
        panel = self.block.check_operand(5, supervisor=False)
        self.assertTrue(panel.allowed)
        self.assertTrue(panel.panel_register)
        self.assertIsNone(panel.physical_address)
        direct = self.block.check_operand(2 * PAGE_WORDS, supervisor=False)
        self.assertEqual(direct.physical_address, 2 * PAGE_WORDS)
        self.assertFalse(direct.panel_register)

        # AssignmentBlocked does not bypass RZ.
        self.bank.register("RZ").clock(1 << 0)
        with self.assertRaises(OperandProtectionFault):
            self.block.check_operand(5, supervisor=False)
        self.bank.register("M17").clock(
            ASSIGNMENT_BLOCKED | PROTECTION_BLOCKED)
        allowed = self.block.check_operand(5, supervisor=False)
        self.assertTrue(allowed.allowed)
        self.assertTrue(allowed.panel_register)

    def test_denied_operand_has_no_fallback_address(self):
        self.bank.register("RZ").clock(1 << 2)
        result = self.block.evaluate_operand(
            2 * PAGE_WORDS + 1, supervisor=False)
        self.assertFalse(result.allowed)
        self.assertIsNone(result.physical_address)
        self.assertIsNotNone(result.fault)
        self.assertEqual(result.reason, "operand_protection")


class InstructionProtectionTests(unittest.TestCase):
    def setUp(self):
        self.bank = RegisterBank(IntCell)
        bind_identity(self.bank)
        self.block = ProtectionBlock(bank=self.bank)

    def test_mathematical_instruction_uses_rp_and_ignores_rz(self):
        self.bank.register("RP", 2).clock(11)
        self.bank.register("RZ").clock(1 << 2)
        address = 2 * PAGE_WORDS + 9
        result = self.block.check_instruction(address, supervisor=False)
        self.assertTrue(result.allowed)
        self.assertEqual(result.physical_address, 11 * PAGE_WORDS + 9)
        self.assertTrue(result.rz_protected)

    def test_zero_assignment_denies_left_and_right_command_access(self):
        self.bank.register("RP", 2).clock(0)
        self.bank.register("K").clock(0o1000)
        address = 2 * PAGE_WORDS + 9

        left = self.block.evaluate_instruction(
            address, False, supervisor=False)
        self.assertFalse(left.allowed)
        self.assertIsNone(left.physical_address)
        self.assertEqual(left.access, AccessKind.INSTRUCTION_LEFT)
        self.assertEqual(left.cause, CAUSE_INSTRUCTION_PROTECTION)
        self.assertEqual(left.vector, INTERNAL_VECTOR)
        self.assertEqual(left.return_word, 0o1000)
        self.assertEqual(left.saved_flags, 0x300)

        right = self.block.evaluate_instruction(
            address, True, supervisor=False)
        self.assertFalse(right.allowed)
        self.assertEqual(right.access, AccessKind.INSTRUCTION_RIGHT)
        self.assertEqual(right.return_word, 0o1001)
        self.assertEqual(right.saved_flags, 0x200)

        with self.assertRaises(InstructionProtectionFault):
            self.block.check_instruction(address, supervisor=False)

    def test_supervisor_instruction_bypasses_zero_assignment(self):
        self.bank.register("RP", 0).clock(0)
        for address in (0, 1, 7):
            result = self.block.check_instruction(address, supervisor=True)
            self.assertTrue(result.allowed, address)
        self.assertTrue(self.block.check_instruction(1, supervisor=True)
                        .panel_register)
        self.assertTrue(self.block.check_instruction(7, supervisor=True)
                        .panel_register)
        self.assertFalse(self.block.check_instruction(0, supervisor=True)
                         .panel_register)

        physical = self.block.check_instruction(
            2 * PAGE_WORDS + 9, supervisor=True)
        self.assertTrue(physical.allowed)
        self.assertEqual(physical.physical_address, 2 * PAGE_WORDS + 9)

    def test_instruction_denial_is_not_a_silent_skip(self):
        self.bank.register("RP", 4).clock(0)
        address = 4 * PAGE_WORDS
        rz_before = self.bank.register("RZ").value
        with self.assertRaises(InstructionProtectionFault):
            self.block.check_instruction(address, supervisor=False)
        self.assertEqual(self.bank.register("RZ").value, rz_before)
        self.assertEqual(self.block.report()["denied"], 1)
        self.assertEqual(
            self.block.report()["causes"]["instruction_zero_assignment"], 1)


class PrivilegeTests(unittest.TestCase):
    def setUp(self):
        self.bank = RegisterBank(IntCell)
        bind_identity(self.bank)
        self.block = ProtectionBlock(bank=self.bank)

    def test_privileged_in_mathematical_mode_is_illegal_instruction(self):
        self.bank.register("K").clock(0o1000)
        self.bank.register("H").clock(0)
        with self.assertRaises(PrivilegeFault) as caught:
            self.block.check_privilege(True, supervisor=MATHEMATICAL)
        fault = caught.exception
        self.assertEqual(fault.cause, CAUSE_ILLEGAL_INSTRUCTION)
        self.assertEqual(fault.vector, INTERNAL_VECTOR)
        self.assertEqual(fault.return_word, 0o1000)
        self.assertEqual(fault.saved_flags, 0x100)
        self.assertIsNone(fault.access)
        self.assertIsNone(fault.address)

        self.bank.register("H").clock(1)
        with self.assertRaises(PrivilegeFault) as caught:
            self.block.check_privilege(True, supervisor=MATHEMATICAL)
        self.assertEqual(caught.exception.return_word, 0o1001)
        self.assertEqual(caught.exception.saved_flags, 0)

    def test_unprivileged_and_supervisor_modes_are_allowed(self):
        self.block.check_privilege(False, supervisor=MATHEMATICAL)
        self.block.check_privilege(True, supervisor=EXTRACODE)
        self.block.check_privilege(True, supervisor=INTERRUPT)
        self.block.check_privilege(True, supervisor=True)
        self.block.check_privilege(True, supervisor=LiveFlag(True))
        self.block.check_privilege(True, supervisor=LiveMode(INTERRUPT))

    def test_live_supervisor_source_is_not_cached(self):
        live = LiveMode(MATHEMATICAL)
        block = ProtectionBlock(bank=self.bank, supervisor=live)
        with self.assertRaises(PrivilegeFault):
            block.check_privilege(True)
        live.mode = INTERRUPT
        result = block.check_privilege(True)
        self.assertTrue(result.allowed)
        self.assertTrue(result.supervisor)

        self.bank.register("RZ").clock(1 << 0)
        live.mode = MATHEMATICAL
        with self.assertRaises(OperandProtectionFault):
            block.check_operand(5)
        live.mode = INTERRUPT
        # Supervisor address 5 is the panel exemption even though RZ bit 0 is set.
        self.assertTrue(block.check_operand(5).allowed)

    def test_invalid_modes_and_arguments_are_rejected(self):
        for mode in (3, -1, "2", 1.0):
            with self.assertRaises((TypeError, ValueError)):
                self.block.check_privilege(True, supervisor=mode)
        with self.assertRaises(TypeError):
            self.block.check_privilege(1)
        with self.assertRaises(ValueError):
            self.block.check_privilege(True, supervisor=LiveMode(3))


class BoundsAndValidationTests(unittest.TestCase):
    def setUp(self):
        self.bank = RegisterBank(IntCell)
        bind_identity(self.bank)
        self.block = ProtectionBlock(bank=self.bank)

    def test_out_of_range_address_is_a_host_error_without_counters(self):
        for address in (-1, 1 << 15):
            with self.assertRaises(AddressBoundsError):
                self.block.check_operand(address, supervisor=False)
            with self.assertRaises(AddressBoundsError):
                self.block.check_instruction(address, supervisor=False)
        for address in (1.5, "0", None, True):
            with self.assertRaises(TypeError):
                self.block.check_operand(address, supervisor=False)
            with self.assertRaises(TypeError):
                self.block.check_instruction(address, supervisor=False)
        report = self.block.report()
        self.assertEqual(report["checked"], 0)
        self.assertEqual(report["denied"], 0)
        self.assertEqual(report["causes"],
                         {"operand_protection": 0,
                          "instruction_zero_assignment": 0,
                          "privileged_instruction": 0})
        self.assertIsNone(report["last_fault"])

    def test_invalid_types_are_rejected_before_any_decision(self):
        with self.assertRaises(TypeError):
            self.block.evaluate_operand(1, write=1, supervisor=False)
        with self.assertRaises(TypeError):
            self.block.evaluate_instruction(1, right_half=1,
                                            supervisor=False)
        self.assertEqual(self.block.report()["checked"], 0)

    def test_bad_start_snapshot_does_not_record_a_fault(self):
        self.bank.register("RZ").clock(1 << 2)
        with self.assertRaises(ValueError):
            self.block.evaluate_operand(2 * PAGE_WORDS + 1, supervisor=False,
                                        start_k=1 << 15)
        with self.assertRaises(TypeError):
            self.block.evaluate_operand(2 * PAGE_WORDS + 1, supervisor=False,
                                        right=1)
        report = self.block.report()
        self.assertEqual(report["checked"], 0)
        self.assertEqual(report["denied"], 0)
        self.assertIsNone(report["last_fault"])


class CauseVectorReturnTests(unittest.TestCase):
    def setUp(self):
        self.bank = RegisterBank(IntCell)
        bind_identity(self.bank)
        self.block = ProtectionBlock(bank=self.bank)

    def test_constants_match_the_supervisor_source(self):
        self.assertEqual(INTERNAL_VECTOR, SUP_INTERNAL_VECTOR)
        self.assertEqual(INTERNAL_VECTOR, 0x140)
        self.assertEqual(MATHEMATICAL, SUP_MATHEMATICAL)
        self.assertEqual(EXTRACODE, SUP_EXTRACODE)
        self.assertEqual(INTERRUPT, SUP_INTERRUPT)
        self.assertEqual(CAUSE_INSTRUCTION_PROTECTION, 0x2000)
        self.assertEqual(CAUSE_ILLEGAL_INSTRUCTION, 0x1000)
        self.assertEqual(CAUSE_OPERAND_PROTECTION, 0x80000)

    def test_operand_cause_encodes_every_mathematical_page(self):
        for page in range(PAGES):
            self.bank.register("RZ").clock(1 << page)
            address = page * PAGE_WORDS + 1
            with self.assertRaises(OperandProtectionFault) as caught:
                self.block.check_operand(address, supervisor=False)
            expected = CAUSE_OPERAND_PROTECTION | (page << 4)
            self.assertEqual(caught.exception.cause, expected, page)
            self.assertEqual(caught.exception.page, page)
            self.assertEqual(caught.exception.vector, INTERNAL_VECTOR)

    def test_operand_return_word_and_saved_flags_follow_the_serial_descriptor(self):
        self.bank.register("RZ").clock(1 << 2)
        self.bank.register("K").clock(0o1000)
        address = 2 * PAGE_WORDS
        self.bank.register("H").clock(0)
        with self.assertRaises(OperandProtectionFault) as caught:
            self.block.check_operand(address, supervisor=False)
        self.assertEqual(caught.exception.return_word, 0o1001)
        self.assertEqual(caught.exception.saved_flags, 0x200)

        self.bank.register("H").clock(1)
        with self.assertRaises(OperandProtectionFault) as caught:
            self.block.check_operand(address, supervisor=False)
        self.assertEqual(caught.exception.return_word, 0o1001)
        self.assertEqual(caught.exception.saved_flags, 0x300)

    def test_instruction_return_word_and_saved_flags_follow_the_serial_descriptor(self):
        self.bank.register("RP", 2).clock(0)
        self.bank.register("K").clock(0o1000)
        address = 2 * PAGE_WORDS
        with self.assertRaises(InstructionProtectionFault) as caught:
            self.block.check_instruction(address, False, supervisor=False)
        self.assertEqual(caught.exception.return_word, 0o1000)
        self.assertEqual(caught.exception.saved_flags, 0x300)
        with self.assertRaises(InstructionProtectionFault) as caught:
            self.block.check_instruction(address, True, supervisor=False)
        self.assertEqual(caught.exception.return_word, 0o1001)
        self.assertEqual(caught.exception.saved_flags, 0x200)

    def test_privilege_return_word_and_saved_flags(self):
        with self.assertRaises(PrivilegeFault) as caught:
            self.block.check_privilege(True, supervisor=False,
                                       start_k=0o1000, right=False)
        self.assertEqual(caught.exception.return_word, 0o1000)
        self.assertEqual(caught.exception.saved_flags, 0x100)
        with self.assertRaises(PrivilegeFault) as caught:
            self.block.check_privilege(True, supervisor=False,
                                       start_k=0o1000, right=True)
        self.assertEqual(caught.exception.return_word, 0o1001)
        self.assertEqual(caught.exception.saved_flags, 0)


class ResetAndReportTests(unittest.TestCase):
    def setUp(self):
        self.bank = RegisterBank(IntCell)
        bind_identity(self.bank)
        self.block = ProtectionBlock(bank=self.bank)

    def test_reset_clears_only_observations_not_canonical_cells(self):
        self.bank.register("RZ").clock(1 << 2)
        self.bank.register("M17").clock(ASSIGNMENT_BLOCKED)
        self.bank.register("GRP").clock(0x1234)
        self.block.check_operand(3 * PAGE_WORDS, supervisor=False)
        with self.assertRaises(OperandProtectionFault):
            self.block.check_operand(2 * PAGE_WORDS, supervisor=False)
        with self.assertRaises(PrivilegeFault):
            self.block.check_privilege(True, supervisor=False)
        self.assertEqual(self.block.report()["checked"], 3)
        self.assertEqual(self.block.report()["denied"], 2)

        rz = self.bank.register("RZ").value
        rp = [self.bank.register("RP", p).value for p in range(PAGES)]
        m17 = self.bank.register("M17").value
        grp = self.bank.register("GRP").value
        returned = self.block.reset()
        self.assertIs(returned, self.block)
        self.assertEqual(self.bank.register("RZ").value, rz)
        self.assertEqual(
            [self.bank.register("RP", p).value for p in range(PAGES)], rp)
        self.assertEqual(self.bank.register("M17").value, m17)
        self.assertEqual(self.bank.register("GRP").value, grp)

        report = self.block.report()
        self.assertEqual(report["checked"], 0)
        self.assertEqual(report["denied"], 0)
        self.assertEqual(set(report["causes"].values()), {0})
        self.assertIsNone(report["last_fault"])
        with self.assertRaises(OperandProtectionFault):
            self.block.check_operand(2 * PAGE_WORDS, supervisor=False)

    def test_report_has_counts_causes_state_and_unknown_timing(self):
        self.bank.register("RZ").clock(1 << 2)
        self.bank.register("GRP").clock(0x55)
        self.block.check_operand(3 * PAGE_WORDS, supervisor=False)
        with self.assertRaises(OperandProtectionFault):
            self.block.check_operand(2 * PAGE_WORDS, supervisor=False)
        with self.assertRaises(PrivilegeFault):
            self.block.check_privilege(True, supervisor=False)

        report = self.block.report()
        self.assertEqual(report["checked"], 3)
        self.assertEqual(report["denied"], 2)
        self.assertEqual(report["checked_by_kind"],
                         {"operand": 2, "instruction": 0, "privilege": 1})
        self.assertEqual(report["denied_by_kind"],
                         {"operand": 1, "instruction": 0, "privilege": 1})
        self.assertEqual(report["causes"],
                         {"operand_protection": 1,
                          "instruction_zero_assignment": 0,
                          "privileged_instruction": 1})
        self.assertEqual(report["timing_status"], "unknown")
        self.assertEqual(report["last_fault"]["reason"],
                         "privileged_instruction")
        self.assertEqual(report["last_fault"]["cause_hex"], "0x001000")
        self.assertEqual(report["canonical_state"]["rz"], 1 << 2)
        self.assertEqual(report["canonical_state"]["grp"], 0x55)
        self.assertIn("rp", report["canonical_state"])
        self.assertEqual(len(report["canonical_state"]["rp"]), PAGES)
        self.assertIn("operand_protection", report["cause_encodings"])
        self.assertTrue(report["assumptions"])
        self.assertTrue(any("device I/O" in item
                            for item in report["unmodelled"]))
        self.assertTrue(any("guest interrupt handler" in item
                            for item in report["unmodelled"]))
        self.assertIn("scope", report)
        self.assertNotIn("delay_ns", report)

    def test_report_reads_canonical_m17_and_grp(self):
        self.bank.register("M17").clock(
            ASSIGNMENT_BLOCKED | PROTECTION_BLOCKED)
        self.bank.register("GRP").clock(0xAB)
        state = self.block.report()["canonical_state"]
        self.assertEqual(state["m17"],
                         ASSIGNMENT_BLOCKED | PROTECTION_BLOCKED)
        self.assertTrue(state["assignment_blocked"])
        self.assertTrue(state["protection_blocked"])
        self.assertEqual(state["grp"], 0xAB)

    def test_last_fault_dictionary_carries_cause_vector_and_return(self):
        self.bank.register("RZ").clock(1 << 5)
        self.bank.register("K").clock(0o2000)
        self.bank.register("H").clock(0)
        with self.assertRaises(OperandProtectionFault):
            self.block.check_operand(5 * PAGE_WORDS, supervisor=False)
        last = self.block.report()["last_fault"]
        self.assertEqual(last["cause"], CAUSE_OPERAND_PROTECTION | (5 << 4))
        self.assertEqual(last["vector"], INTERNAL_VECTOR)
        self.assertEqual(last["return_word"], 0o2001)
        self.assertEqual(last["saved_flags"], 0x200)
        self.assertEqual(last["access"], "OPERAND_READ")
        self.assertEqual(last["timing_status"], "unknown")


class StopPolicyTests(unittest.TestCase):
    def setUp(self):
        self.bank = RegisterBank(IntCell)
        bind_identity(self.bank)
        self.block = ProtectionBlock(bank=self.bank)

    def test_protection_causes_use_stop_on_internal_interrupt(self):
        causes = (CAUSE_ILLEGAL_INSTRUCTION, CAUSE_INSTRUCTION_PROTECTION,
                  CAUSE_OPERAND_PROTECTION | (5 << 4))
        for cause in causes:
            decision = protection_stop_decision(cause, 0)
            self.assertFalse(decision["stop"])
            self.assertFalse(decision["arithmetic"])
            self.assertFalse(decision["control"])
            self.assertEqual(decision["stop_flags"], 0x004)
            self.assertTrue(protection_stop_decision(cause, 0x004)["stop"])
            self.assertFalse(protection_stop_decision(cause, 0x008)["stop"])

    def test_stop_decision_uses_canonical_m17(self):
        self.bank.register("RZ").clock(1 << 2)
        with self.assertRaises(OperandProtectionFault) as caught:
            self.block.check_operand(2 * PAGE_WORDS, supervisor=False)
        fault = caught.exception
        self.bank.register("M17").clock(0)
        self.assertFalse(self.block.stop_decision(fault)["stop"])
        self.bank.register("M17").clock(0x004)
        self.assertTrue(self.block.stop_decision(fault)["stop"])
        self.assertTrue(self.block.stop_decision(fault.cause)["stop"])

    def test_invalid_stop_inputs_are_rejected(self):
        with self.assertRaises(ValueError):
            protection_stop_decision(1 << 48, 0)
        with self.assertRaises(ValueError):
            protection_stop_decision(CAUSE_ILLEGAL_INSTRUCTION, 0x8000)
        with self.assertRaises(TypeError):
            protection_stop_decision(CAUSE_ILLEGAL_INSTRUCTION, 0, 1)
        with self.assertRaises(TypeError):
            self.block.stop_decision("cause")


class PageMapAndSupervisorIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.bank = RegisterBank(IntCell)
        bind_identity(self.bank)

    def test_page_map_is_a_read_only_view_of_the_same_bank(self):
        mapping = PageMap(bank=self.bank)
        block = ProtectionBlock(page_map=mapping)
        self.assertIs(block.registers, self.bank)
        self.assertIs(block.page_map, mapping)

        mapping.set_page(3, 17)
        mapping.set_protected(3)
        rz_before = self.bank.register("RZ").value
        rp_before = [self.bank.register("RP", p).value for p in range(PAGES)]
        with self.assertRaises(OperandProtectionFault):
            block.check_operand(3 * PAGE_WORDS + 1, supervisor=False)
        allowed = block.check_operand(4 * PAGE_WORDS + 1, supervisor=False)
        self.assertEqual(allowed.physical_address, 4 * PAGE_WORDS + 1)
        self.assertEqual(self.bank.register("RZ").value, rz_before)
        self.assertEqual(
            [self.bank.register("RP", p).value for p in range(PAGES)],
            rp_before)

    def test_page_map_bank_mismatch_is_rejected(self):
        with self.assertRaises(ValueError):
            ProtectionBlock(bank=self.bank, page_map=PageMap())
        with self.assertRaises(TypeError):
            ProtectionBlock(page_map=object())

    def test_supervisor_bank_controls_m17_and_live_mode(self):
        supervisor = SupervisorBlock(bank=self.bank)
        block = ProtectionBlock(bank=self.bank, supervisor=supervisor)
        self.bank.register("RZ").clock(1 << 1)
        # SupervisorBlock reset writes M17=0x40F: ProtectionBlocked is set,
        # so RZ is bypassed even though the access is not a panel address.
        result = block.check_operand(PAGE_WORDS, supervisor=None)
        self.assertTrue(result.allowed)
        self.assertTrue(result.protection_blocked)
        self.assertEqual(block.report()["canonical_state"]["m17"], 0x40F)
        self.assertTrue(block.report()["canonical_state"]["supervisor"])

        supervisor.status = 0
        with self.assertRaises(OperandProtectionFault):
            block.check_operand(PAGE_WORDS, supervisor=None)

    def test_default_supervisor_does_not_disable_rz(self):
        block = ProtectionBlock(bank=self.bank)
        self.bank.register("RZ").clock(1 << 1)
        with self.assertRaises(OperandProtectionFault):
            block.check_operand(PAGE_WORDS)


if __name__ == "__main__":
    unittest.main()
