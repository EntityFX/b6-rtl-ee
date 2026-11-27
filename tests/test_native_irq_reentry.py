"""Phase 2: native IRQ delivery at B0..B4, without guest synthesis.

These targeted tests exercise the opt-in delivery owner and the existing
supervisor/machine return path.  No guest instruction words are installed, no
guest code is fetched and no hosted service is called.  ``guest_instruction``
is therefore explicitly left unconfirmed.
"""

from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from machine_core import BlockMachine  # noqa: E402
from native_irq_delivery import (  # noqa: E402
    EXTERNAL_VECTOR,
    EXTERNAL_INTERRUPTS_BLOCKED,
    EXTRACODE_88_VECTOR,
    INTERNAL_VECTOR,
    GuestAckMissing,
    GuestIoPortUnsupported,
    InvalidIrqDescriptor,
    InvalidReturnSelector,
    NativeIrqDelivery,
    VectorMismatch,
)
from native_supervisor import NativeSupervisor  # noqa: E402
from supervisor_block import (  # noqa: E402
    CpuTransfer,
    EXTRACODE,
    INTERRUPT,
    MATHEMATICAL,
    SupervisorHalt,
)

MASK15 = 0x7FFF
ADDRESS_CONTROL_MASK = 0x403
READY_BITS = 1 << 28


def encode_ij(selector):
    """Long halfword ``ij <selector>`` (opcode 0o320), no memory write."""
    return ((selector & 0xF) << 20) | (1 << 19) | (0o320 << 12)


def capture(status, mode, apply_c, right):
    return ((status & ADDRESS_CONTROL_MASK) | ((mode & 3) << 2)
            | (0x10 if apply_c else 0) | (0x100 if right else 0))


def saved_external(status, mode, apply_c, right):
    return capture(status, mode, apply_c, right) & MASK15


def saved_internal(status, mode, apply_c, right, supplied):
    captured = capture(status, mode, apply_c, right)
    return ((captured & ~0x300) | (supplied & 0x330)) & MASK15


def irq_descriptor(**changes):
    descriptor = {
        "vector": EXTERNAL_VECTOR,
        "source": "peripheral",
        "kind": "disk",
        "index": 0,
        "ready_bits": READY_BITS,
        "peripheral_interrupt_bit": 1 << 36,
        "current_k": 0o1000,
        "timing_status": "unknown",
    }
    descriptor.update(changes)
    return descriptor


class FakeIo:
    """Bridge protocol only: peek descriptor and consume it once."""

    def __init__(self, irq=None):
        self.irq = None if irq is None else dict(irq)
        self.peeks = 0
        self.takes = 0
        self.taken = []

    def pending_irq(self):
        self.peeks += 1
        return None if self.irq is None else dict(self.irq)

    def take_pending_irq(self):
        self.takes += 1
        irq = self.irq
        self.irq = None
        if irq is not None:
            self.taken.append(dict(irq))
        return irq


class RecordingSupervisor:
    """Thin spy over the real NativeSupervisor ABI."""

    def __init__(self, native):
        self.native = native
        self.external_calls = []
        self.internal_calls = []

    @property
    def status(self):
        return self.native.status

    @property
    def mode(self):
        return self.native.mode

    def enter_external(self, current_k):
        self.external_calls.append(current_k)
        return self.native.enter_external(current_k)

    def enter_internal(self, signal, return_word, saved_flags):
        self.internal_calls.append((signal, return_word, saved_flags))
        return self.native.enter_internal(signal, return_word, saved_flags)


class StubSupervisor:
    """Vector-mismatch spy; no canonical state is mutated."""

    status = 0x00F
    mode = INTERRUPT

    def __init__(self, vector):
        self.vector = vector
        self.calls = []

    def enter_external(self, current_k):
        self.calls.append(current_k)
        return CpuTransfer(self.vector, False, False, None)

    def enter_internal(self, signal, return_word, saved_flags):
        self.calls.append((signal, return_word, saved_flags))
        return CpuTransfer(self.vector, False, False, None)


def snapshot(machine, supervisor):
    """B0..B4 comparison set: canonical registers plus raw50 memory."""
    reg = machine.address.registers
    return {
        "k": machine.fetch.k,
        "h": int(machine.fetch.half),
        "a": reg.register("A").value,
        "y": reg.register("Y").value,
        "r": reg.register("R").value,
        "c": reg.register("C").value,
        "apply_c": int(bool(machine.address.apply_c)),
        "m": tuple(reg.register(f"M{i}").value for i in range(16)),
        "m14": reg.register("M14").value,
        "m17": reg.register("M17").value,
        "m23": reg.register("M23").value,
        "m26": reg.register("M26").value,
        "m27": reg.register("M27").value,
        "m28": reg.register("M28").value,
        "m29": reg.register("M29").value,
        "grp": reg.register("GRP").value,
        "irq_mask": reg.register("IRQ_MASK").value,
        "mode": supervisor.mode,
        "halted": bool(machine.halted),
        "memory": tuple(machine.memory.read_raw(i) for i in range(32768)),
    }


def event_names(delivery):
    return [event["event"] for event in delivery.events]


class NativeIrqDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.machine = BlockMachine()
        self.sup = self.machine.supervisor_block
        self.native = NativeSupervisor(self.sup, machine=self.machine)
        self.spy = RecordingSupervisor(self.native)
        self.io = FakeIo(irq_descriptor())
        self.delivery = NativeIrqDelivery(io=self.io)

    def _set_context(self, *, status=0x00F, mode=MATHEMATICAL, apply_c=True,
                     right=True, m14=0o7777):
        self.sup.status = status
        self.sup.mode = mode
        self.machine.address.apply_c = bool(apply_c)
        self.machine.fetch.half = 1 if right else 0
        self.machine.address.set_m(14, m14)
        self.sup.registers.clock({
            ("M26", 0): 0o111, ("M27", 0): 0o222,
        })
        self.machine.a.clock(0x123456789ABC)
        self.machine.y.clock(0x00ABCDEF0123)
        self.sup.rounding_mode = 0o12
        self.machine.address.c = 0o345

    def test_b0_gate_blocked_returns_none_and_retains_latch(self):
        self._set_context(status=0xC1F)  # reset-shaped: 0x400 set
        self.machine.fetch.k = 0o1000
        before = snapshot(self.machine, self.native)

        result = self.delivery.deliver_external(
            self.spy, current_k=self.machine.fetch.k)

        self.assertIsNone(result)
        self.assertEqual(self.spy.external_calls, [])
        self.assertEqual(self.io.takes, 0)
        self.assertIsNotNone(self.io.pending_irq())
        self.assertEqual(snapshot(self.machine, self.native), before)
        self.assertEqual(event_names(self.delivery)[:3],
                         ["completion", "latch", "gate"])
        gate = self.delivery.events[2]
        self.assertEqual(gate["result"], "blocked")
        self.assertEqual(gate["mask"], EXTERNAL_INTERRUPTS_BLOCKED)
        self.assertTrue(gate["latch_retained"])
        self.assertNotIn("vector", event_names(self.delivery))

        # B0 release: the very same descriptor may be delivered unblocked.
        self.sup.status = 0x00F
        transfer = self.delivery.deliver_external(self.spy, current_k=0o1000)
        self.assertEqual(transfer.k, EXTERNAL_VECTOR)
        self.assertEqual(self.spy.external_calls, [0o1000])
        self.assertEqual(self.io.takes, 1)

    def test_b1_passed_external_abi_and_single_take(self):
        self._set_context()
        before = snapshot(self.machine, self.native)
        expected_m23 = saved_external(
            before["m17"], before["mode"], before["apply_c"], before["h"])

        transfer = self.delivery.deliver_external(self.spy, current_k=0o567)
        after = snapshot(self.machine, self.native)

        self.assertIsInstance(transfer, CpuTransfer)
        self.assertEqual(transfer.k, EXTERNAL_VECTOR)
        self.assertFalse(transfer.right)
        self.assertFalse(transfer.apply_c)
        self.assertIsNone(transfer.extracode_address)
        # The delivery block itself does not write K/H/ApplyC.
        self.assertEqual(after["k"], before["k"])
        self.assertEqual(after["h"], before["h"])
        self.assertEqual(after["apply_c"], before["apply_c"])
        # Supervisor-owned cells follow the C# EnterExternal formulas.
        self.assertEqual(after["m27"], 0o567)
        self.assertEqual(after["m23"], expected_m23)
        self.assertEqual(after["m17"], before["m17"] | ADDRESS_CONTROL_MASK)
        self.assertEqual(after["mode"], INTERRUPT)
        self.assertEqual(after["grp"], before["grp"])
        self.assertEqual(after["m14"], before["m14"])
        self.assertEqual(after["m26"], before["m26"])
        for name in ("a", "y", "r", "c", "m", "m28", "m29", "irq_mask",
                     "memory"):
            self.assertEqual(after[name], before[name], name)
        self.assertEqual(snapshot(self.machine, self.native)["halted"], False)

        self.assertEqual(self.io.takes, 1)
        self.assertEqual(self.spy.external_calls, [0o567])
        self.assertTrue(self.delivery.snapshot()["ack_required"])
        self.assertEqual(event_names(self.delivery),
                         ["completion", "latch", "gate", "vector"])
        self.assertEqual(self.delivery.events[2]["result"], "passed")
        self.assertEqual(self.delivery.events[3]["vector"], EXTERNAL_VECTOR)

        # Caller-owned apply boundary: K/H/ApplyC now reach canonical cells.
        self.native.apply_transfer(transfer)
        self.assertEqual(self.machine.fetch.k, EXTERNAL_VECTOR)
        self.assertEqual(self.machine.fetch.half, 0)
        self.assertFalse(self.machine.address.apply_c)
        self.assertEqual(self.machine.address.get_m(14), before["m"][14])

    def test_repeat_before_guest_ack_is_refused_before_mutation(self):
        self._set_context()
        self.delivery.deliver_external(self.spy, current_k=0o567)
        self.io.irq = dict(irq_descriptor())  # same descriptor replayed
        before = snapshot(self.machine, self.native)
        calls = list(self.spy.external_calls)
        takes = self.io.takes
        gates = sum(e["event"] == "gate" for e in self.delivery.events)

        with self.assertRaises(GuestAckMissing):
            self.delivery.deliver_external(self.spy, current_k=0o111)

        self.assertEqual(self.spy.external_calls, calls)
        self.assertEqual(self.io.takes, takes)
        self.assertEqual(snapshot(self.machine, self.native), before)
        self.assertEqual(sum(e["event"] == "gate"
                             for e in self.delivery.events), gates)
        missing = [e for e in self.delivery.events
                   if e["event"] == "guest_ack" and e["status"] == "missing"]
        self.assertEqual(len(missing), 1)

    def test_guest_io_ack_is_explicit_refusal_not_silent_reuse(self):
        self._set_context()
        self.delivery.deliver_external(self.spy, current_k=0o567)
        before = snapshot(self.machine, self.native)

        with self.assertRaises(GuestIoPortUnsupported):
            self.delivery.guest_ack(port=0o30, value=0)

        self.assertTrue(self.delivery.snapshot()["ack_required"])
        self.assertEqual(snapshot(self.machine, self.native), before)
        refusal = [e for e in self.delivery.events
                   if e["event"] == "guest_ack" and e["status"] == "unsupported"]
        self.assertEqual(len(refusal), 1)
        self.assertEqual(refusal[0]["vector"], EXTERNAL_VECTOR)
        self.io.irq = dict(irq_descriptor())
        with self.assertRaises(GuestAckMissing):
            self.delivery.deliver_external(self.spy, current_k=0o567)

    def test_internal_delivery_uses_0x140_and_stop_policy_is_not_swallowed(self):
        self._set_context(status=0x403)
        before = snapshot(self.machine, self.native)
        signal = 1 << 20
        transfer = self.delivery.deliver_internal(
            self.spy, signal, return_word=0o55, saved_flags=0o330)
        after = snapshot(self.machine, self.native)

        self.assertEqual(transfer.k, INTERNAL_VECTOR)
        self.assertFalse(transfer.right)
        self.assertFalse(transfer.apply_c)
        self.assertIsNone(transfer.extracode_address)
        self.assertEqual(after["m27"], 0o55)
        self.assertEqual(after["grp"], before["grp"] | signal)
        self.assertEqual(after["m23"], saved_internal(
            before["m17"], before["mode"], before["apply_c"], before["h"],
            0o330))
        self.assertEqual(after["m14"], before["m14"])
        self.assertEqual(after["memory"], before["memory"])
        self.assertEqual(self.io.takes, 0)
        self.assertEqual(self.spy.internal_calls, [(signal, 0o55, 0o330)])
        self.assertEqual(self.delivery.events[-1]["event"], "vector")
        self.assertEqual(self.delivery.events[-1]["vector"], INTERNAL_VECTOR)

        stopped = BlockMachine()
        stopped.supervisor_block.status = 0x00F  # StopOnControlInterrupt set
        stopped_native = NativeSupervisor(stopped.supervisor_block,
                                          machine=stopped)
        stopped_delivery = NativeIrqDelivery()
        grp_before = stopped.supervisor_block.internal_interrupts
        with self.assertRaises(SupervisorHalt):
            stopped_delivery.deliver_internal(
                stopped_native, signal, 0o55, 0)
        self.assertEqual(stopped.supervisor_block.internal_interrupts,
                         grp_before)
        self.assertEqual(event_names(stopped_delivery), ["internal_halt"])

    def test_latch_vector_0x140_is_refused_before_any_mutation(self):
        self.io.irq = irq_descriptor(vector=INTERNAL_VECTOR)
        self._set_context(status=0x00F)
        before = snapshot(self.machine, self.native)

        with self.assertRaises(InvalidIrqDescriptor):
            self.delivery.deliver_external(self.spy, current_k=0o567)

        self.assertEqual(self.spy.external_calls, [])
        self.assertEqual(self.io.takes, 0)
        self.assertEqual(snapshot(self.machine, self.native), before)
        self.assertEqual(self.delivery.events, [])

    def test_supervisor_vector_mismatch_is_explicit_before_latch_take(self):
        stub = StubSupervisor(INTERNAL_VECTOR)
        with self.assertRaises(VectorMismatch) as caught:
            self.delivery.deliver_external(stub, current_k=0o567)
        self.assertIn("0x140", str(caught.exception))
        self.assertEqual(stub.calls, [0o567])
        self.assertEqual(self.io.takes, 0)
        self.assertNotIn("vector", event_names(self.delivery))

    def test_b3_ij3_after_0x141_restores_context_without_guest_synthesis(self):
        self._set_context()
        self.machine.fetch.k = 0o1234
        before_entry = snapshot(self.machine, self.native)
        expected_m23 = saved_external(
            before_entry["m17"], before_entry["mode"],
            before_entry["apply_c"], before_entry["h"])

        transfer = self.delivery.deliver_external(self.spy, current_k=0o1234)
        self.native.apply_transfer(transfer)
        at_vector = snapshot(self.machine, self.native)
        self.assertEqual(at_vector["k"], EXTERNAL_VECTOR)
        self.assertEqual(at_vector["m23"], expected_m23)
        self.assertEqual(at_vector["m27"], 0o1234)

        step = self.machine.step(half=encode_ij(3))
        self.assertEqual(step.name, "ij")
        self.delivery.observe_ij(3, supervisor=self.spy,
                                 k=self.machine.fetch.k)
        after = snapshot(self.machine, self.native)

        self.assertEqual(after["k"], at_vector["m27"])
        self.assertEqual(after["h"], 1 if (expected_m23 & 0x100) else 0)
        self.assertEqual(after["apply_c"], 1 if (expected_m23 & 0x10) else 0)
        self.assertEqual(after["mode"], (expected_m23 >> 2) & 3)
        self.assertEqual(
            after["m17"],
            (at_vector["m17"] & ~ADDRESS_CONTROL_MASK)
            | (expected_m23 & ADDRESS_CONTROL_MASK))
        self.assertEqual(after["m23"], expected_m23)
        self.assertEqual(after["m27"], 0o1234)
        for name in ("a", "y", "r", "c", "m", "m14", "grp", "memory"):
            if name == "m":
                self.assertEqual(after[name], at_vector[name], name)
            else:
                self.assertEqual(after[name], at_vector[name], name)
        self.assertFalse(after["halted"])
        self.assertNotIn("guest_instruction", event_names(self.delivery))
        ij_events = [e for e in self.delivery.events if e["event"] == "IJ"]
        self.assertEqual(len(ij_events), 1)
        self.assertEqual(ij_events[0]["selector"], 3)
        self.assertEqual(ij_events[0]["status"], "accepted")

    def test_0x171_requires_ij2_before_ij3(self):
        self._set_context(status=0x00F, mode=EXTRACODE)
        before = snapshot(self.machine, self.native)
        delivery = NativeIrqDelivery()

        self.assertEqual(delivery.note_extracode(EXTRACODE_88_VECTOR),
                         EXTRACODE_88_VECTOR)
        with self.assertRaises(InvalidReturnSelector):
            delivery.validate_ij(3, supervisor=self.spy)
        self.assertEqual(snapshot(self.machine, self.native), before)
        self.assertTrue(delivery.snapshot()["pending_extracode_return"])

        delivery.observe_ij(2, supervisor=self.spy, k=0o500)
        self.assertFalse(delivery.snapshot()["pending_extracode_return"])
        self.sup.mode = INTERRUPT  # model the IJ 2 side effect, not guest code
        delivery.observe_ij(3, supervisor=self.spy, k=0o600)

        events = [(e["event"], e.get("vector"), e.get("selector"),
                   e.get("status")) for e in delivery.events]
        self.assertEqual(events, [
            ("vector", EXTRACODE_88_VECTOR, None, None),
            ("IJ", None, 3, "refused"),
            ("IJ", None, 2, "accepted"),
            ("IJ", None, 3, "accepted"),
        ])

        direct = NativeIrqDelivery()
        self.sup.mode = EXTRACODE
        with self.assertRaises(InvalidReturnSelector):
            direct.validate_ij(3, supervisor=self.spy)

    def test_report_marks_unproven_boundaries_and_default_machine_is_untouched(self):
        machine = BlockMachine()
        self.assertIsNone(machine.native_profile)
        report = NativeIrqDelivery().report()
        self.assertEqual(report["profile"], "w1-native-irq-delivery")
        self.assertEqual(report["timing_status"], "unknown")
        self.assertFalse(report["hardwareOsBootProven"])
        self.assertEqual(report["vectors"]["external"], EXTERNAL_VECTOR)
        self.assertEqual(report["vectors"]["internal"], INTERNAL_VECTOR)
        self.assertEqual(report["vectors"]["extracode_88"],
                         EXTRACODE_88_VECTOR)
        self.assertEqual(report["gate"]["blocked_result"],
                         "None with gate(blocked), latch retained")
        self.assertIn("guest_io_port_acknowledgement", report["unsupported"])
        self.assertIn("single_owner_external_delivery_0x141",
                      report["supported"])
        self.assertIn("not synthesised", report["guest_instruction"])


if __name__ == "__main__":
    unittest.main()
