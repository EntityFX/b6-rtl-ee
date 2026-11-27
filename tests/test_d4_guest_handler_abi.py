"""D4.1 guest-handler ABI contract tests (opt-in, isolated, no boot proof).

These tests verify the isolated guest-handler ABI harness only. They do not
claim D4 hardware OS boot, do not attach BlockIo/DubnaIO, and do not change
default S7 behavior.
"""

from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from guest_handler_harness import (  # noqa: E402
    DEFAULT_HANDLER_ADDR,
    IJ_RETURN_INTERRUPT,
    ExtracodeAddressConflict,
    GuestHandlerAbiHarness,
    encode_ij,
)
from supervisor_block import CpuTransfer  # noqa: E402
from interrupt_delivery import (  # noqa: E402
    EXTERNAL_VECTOR,
    INTERNAL_VECTOR,
    InterruptDelivery,
    UnsupportedDelivery,
)
from machine_core import BlockMachine  # noqa: E402
from supervisor_block import (  # noqa: E402
    ADDRESS_CONTROL_MASK,
    EXTRACODE,
    INTERRUPT,
    KIND_INTERNAL,
    SupervisorBlock,
    reference_saved,
)


class D4GuestHandlerAbiTests(unittest.TestCase):
    def test_opt_in_harness_does_not_touch_default_machine(self):
        machine = BlockMachine()
        before = machine.extracode
        harness = GuestHandlerAbiHarness()
        self.assertIsNone(before)
        self.assertIsNone(machine.extracode)
        self.assertIsNot(harness.machine, machine)
        self.assertIsNone(harness.machine.extracode)
        report = harness.report()
        self.assertFalse(report["hardwareOsBootProven"])
        self.assertEqual(report["profile"], "d4-guest-handler-abi-harness")

    def test_encode_ij_selectors(self):
        self.assertEqual(encode_ij(3), IJ_RETURN_INTERRUPT)
        # ij is long opcode 0320, reg=selector, addr=0
        self.assertEqual(IJ_RETURN_INTERRUPT & 0xFFFFF, 0o320 << 12)
        self.assertEqual((IJ_RETURN_INTERRUPT >> 20) & 0xF, 3)
        self.assertEqual(encode_ij(2) >> 20 & 0xF, 2)

    def test_internal_0x140_guest_stub_executes_and_returns(self):
        harness = GuestHandlerAbiHarness()
        case = harness.run_internal_abi_case(
            signal=0o700000,
            return_word=0o1234,
            saved_flags=0o420,  # bit8/right + bit4/apply_c, both in saved_flags&0x330
            selector=3,
            max_steps=16,
        )
        self.assertTrue(case["ok"], case["checks"])
        run = case["run"]
        self.assertTrue(run["guest_code_executed"])
        self.assertTrue(run["returned"])
        self.assertEqual(run["reason"], "ij_return")
        self.assertTrue(any(step.get("name") == "ij" for step in run["steps"]))
        after = run["after"]
        self.assertEqual(after["k"], 0o1234)
        self.assertEqual(after["h"], 1)
        self.assertEqual(after["apply_c"], 1)
        self.assertEqual(after["m27"], 0o1234)
        self.assertTrue(after["grp"] & 0o700000)
        self.assertFalse(after["halted"])

    def test_internal_delivery_applies_0x140_transfer(self):
        harness = GuestHandlerAbiHarness()
        harness.install_return_stub(selector=3)
        # Allow delivery: default status has stop bits set; ABI contract test
        # exercises delivery/transfer, not stop policy.
        harness.supervisor.status &= ~0x00C
        delivery = harness.deliver_internal(
            signal=1 << 20, return_word=0o55, saved_flags=0)
        self.assertEqual(delivery["vector"], INTERNAL_VECTOR)
        self.assertEqual(delivery["after"]["k"], INTERNAL_VECTOR)
        self.assertEqual(delivery["after"]["mode"], INTERRUPT)
        self.assertEqual(delivery["after"]["m27"], 0o55)
        self.assertTrue(delivery["after"]["grp"] & (1 << 20))

    def test_external_0x141_is_refused_not_remapped_no_mutation(self):
        harness = GuestHandlerAbiHarness()
        before = harness.snapshot().as_dict()
        refusal = harness.refuse_external(signal=1, return_word=0o77, saved_flags=0o7)
        self.assertEqual(refusal["vector"], EXTERNAL_VECTOR)
        self.assertEqual(refusal["error_type"], "UnsupportedDelivery")
        self.assertEqual(refusal["error_vector"], EXTERNAL_VECTOR)
        self.assertFalse(refusal["mutated"])
        self.assertFalse(refusal["remapped_to_0x140"])
        self.assertEqual(harness.snapshot().as_dict(), before)
        # Supervisor/cause state unchanged
        self.assertEqual(harness.supervisor.internal_interrupts, 0)
        self.assertEqual(harness.machine.fetch.k, before["k"])

    def test_external_refusal_via_interrupt_delivery_direct(self):
        sup = SupervisorBlock()
        delivery = InterruptDelivery(supervisor=sup)
        with self.assertRaises(UnsupportedDelivery) as caught:
            delivery.deliver_signal(1, 0, 0, vector=EXTERNAL_VECTOR, source="external")
        self.assertEqual(caught.exception.vector, EXTERNAL_VECTOR)
        self.assertIn("0x140", str(caught.exception))

    def test_report_marks_unproven_and_unsupported(self):
        harness = GuestHandlerAbiHarness()
        harness.run_internal_abi_case()
        report = harness.report()
        self.assertFalse(report["hardwareOsBootProven"])
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIn("external_0x141", report["unsupported"])
        self.assertIn("guest_os_boot", report["unsupported"])
        self.assertIn("internal_0x140", report["supported"])
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertTrue(any(e["event"] == "internal_abi_case" for e in report["events"]))

    def test_extracode_m26_guest_stub_executes_and_returns(self):
        harness = GuestHandlerAbiHarness()
        case = harness.run_extracode_abi_case(
            opcode=0o70,
            effective_address=0o321,
            return_word=0o4567,
            selector=2,
            max_steps=16,
        )
        self.assertTrue(case["ok"], case["checks"])
        self.assertEqual(case["vector"], 0o570)
        run = case["run"]
        self.assertTrue(run["guest_code_executed"])
        self.assertTrue(run["returned"])
        self.assertEqual(run["reason"], "ij_return")
        self.assertTrue(any(step.get("name") == "ij" for step in run["steps"]))
        after = run["after"]
        self.assertEqual(after["k"], 0o4567)
        self.assertEqual(after["m26"], 0o4567)
        self.assertEqual(after["mode"], case["delivery"]["before"]["mode"])
        self.assertFalse(after["halted"])

    def test_extracode_entry_commits_effective_address_to_m14(self):
        harness = GuestHandlerAbiHarness()
        harness.machine.address.set_m(14, 0o7777)
        case = harness.run_extracode_abi_case(
            opcode=0o70, effective_address=0o321, selector=2)
        self.assertTrue(case["ok"], case["checks"])
        delivery = case["delivery"]
        self.assertEqual(delivery["before"]["m14"], 0o7777)
        self.assertEqual(delivery["after"]["m14"], 0o321)
        self.assertEqual(case["run"]["after"]["m14"], 0o321)
        apply_record = next(e for e in harness.events
                            if e["event"] == "apply_transfer")
        self.assertEqual(apply_record["extracode_address"], 0o321)
        self.assertEqual(apply_record["m14_committed"], 0o321)
        self.assertFalse(apply_record["m14_cleared"])

    def test_internal_entry_clears_stale_m14_without_address_argument(self):
        harness = GuestHandlerAbiHarness()
        harness.machine.address.set_m(14, 0o7777)
        harness.supervisor.status &= ~0x00C
        delivery = harness.deliver_internal(
            signal=1, return_word=0o55, saved_flags=0)
        self.assertEqual(delivery["before"]["m14"], 0o7777)
        self.assertEqual(delivery["after"]["m14"], 0)
        apply_record = next(e for e in harness.events
                            if e["event"] == "apply_transfer")
        self.assertIsNone(apply_record["extracode_address"])
        self.assertIsNone(apply_record["m14_committed"])
        self.assertTrue(apply_record["m14_cleared"])

    def test_extracode_address_outside_extracode_entry_is_refused(self):
        harness = GuestHandlerAbiHarness()
        harness.machine.address.set_m(14, 0o7777)
        before = harness.snapshot().as_dict()
        transfer = CpuTransfer(k=0o140, right=False, apply_c=False,
                               extracode_address=0o321)
        with self.assertRaises(ExtracodeAddressConflict):
            harness.apply_transfer(transfer)
        self.assertEqual(harness.snapshot().as_dict(), before)

    def test_extracode_address_conflict_is_refused_before_mutation(self):
        harness = GuestHandlerAbiHarness()
        harness.machine.address.set_m(14, 0o7777)
        before = harness.snapshot().as_dict()
        transfer = CpuTransfer(k=0o140, right=False, apply_c=False,
                               extracode_address=-1)
        with self.assertRaises(ValueError):
            harness.apply_transfer(transfer)
        self.assertEqual(harness.snapshot().as_dict(), before)

    def test_extracode_0o74_guest_stub_executes_and_returns(self):
        harness = GuestHandlerAbiHarness()
        case = harness.run_extracode_abi_case(
            opcode=0o74,
            effective_address=0o12,
            return_word=0o3456,
            selector=2,
            max_steps=16,
        )
        self.assertTrue(case["ok"], case["checks"])
        self.assertEqual(case["vector"], 0o574)
        run = case["run"]
        self.assertTrue(run["returned"])
        self.assertEqual(run["reason"], "ij_return")
        self.assertEqual(run["after"]["k"], 0o3456)
        self.assertEqual(run["after"]["m26"], 0o3456)
        self.assertEqual(run["after"]["mode"], case["delivery"]["before"]["mode"])
        self.assertFalse(run["after"]["halted"])

    def test_internal_m23_mode_status_restore_invariants(self):
        harness = GuestHandlerAbiHarness()
        # Non-default supervisor state: EXTRACODE mode, address-control bits set,
        # right half set, apply_c clear. run_internal_abi_case clears stop bits
        # (0x00C) but preserves address-control and captures current state.
        harness.supervisor.mode = EXTRACODE
        harness.supervisor.status = ADDRESS_CONTROL_MASK  # 0x403, stop bits clear
        harness.machine.fetch.half = 1
        harness.machine.address.apply_c = False
        before = harness.snapshot()
        self.assertEqual(before.mode, EXTRACODE)
        self.assertEqual(before.h, 1)
        self.assertEqual(before.apply_c, 0)

        saved_flags = 0o20  # bit4 apply_c only; bit8/right not requested
        case = harness.run_internal_abi_case(
            signal=0o12,
            return_word=0o765,
            saved_flags=saved_flags,
            selector=3,
            max_steps=16,
        )
        self.assertTrue(case["ok"], case["checks"])

        expected_m23 = reference_saved(
            KIND_INTERNAL, before.m17, before.mode, before.apply_c, before.h,
            saved_flags) & 0x7FFF
        # Internal composition: bits 8,9 from saved_flags, bit4 ORed.
        self.assertEqual(case["delivery"]["after"]["m23"], expected_m23)
        self.assertEqual(case["run"]["after"]["m23"], expected_m23)
        # ij 3 restores from M23.
        self.assertEqual(case["run"]["after"]["mode"], (expected_m23 >> 2) & 3)
        self.assertEqual(case["run"]["after"]["h"], 0)
        self.assertEqual(case["run"]["after"]["apply_c"], 1)
        self.assertEqual(
            case["run"]["after"]["m17"] & ADDRESS_CONTROL_MASK,
            expected_m23 & ADDRESS_CONTROL_MASK)

    def test_harness_module_has_no_host_io_imports(self):
        import guest_handler_harness as mod

        src = Path(mod.__file__).read_text(encoding="utf-8")
        # Check actual import/call patterns, not docstring prose that names
        # forbidden boundaries.
        forbidden = [
            "import block_io",
            "from block_io",
            "BlockIo(",
            "DubnaIO(",
            "import dubna",
            "from dubna",
            "attach_block_io(",
        ]
        for token in forbidden:
            self.assertNotIn(token, src, token)


if __name__ == "__main__":
    unittest.main()