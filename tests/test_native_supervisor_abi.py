"""W1 native supervisor ABI tests: differential vectors against C# formulas.

The expected values are recomputed here from the C# field layout, not imported
from ``supervisor_block.reference_saved``.  No guest code is executed and no
hosted service is called.
"""

from hashlib import sha256
from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from machine_core import BlockMachine  # noqa: E402
from native_supervisor import (  # noqa: E402
    GUEST_ENTRY_STATUS_EXTRACTED, GUEST_ENTRY_STATUS_INSTALLED,
    GUEST_MAP_CONTROL_BITS_ABSENT, GUEST_MAP_SCHEMA,
    GuestExecutionRefused, GuestFault, GuestMapRefused, GuestReturnMismatch,
    GuestVectorEntry, GuestVectorRefused, GuestVectorUnavailable,
    NativeSupervisor, NativeSupervisorError, UnsupportedVector,
    describe_guest_fault, load_guest_map,
)
from supervisor_block import SupervisorHalt  # noqa: E402

MASK15 = 0x7FFF
KNOWN_MASK = 0xC1F


def capture(status, mode, apply_c, right):
    return ((status & 0x403) | ((mode & 3) << 2)
            | (0x10 if apply_c else 0) | (0x100 if right else 0))


def saved_for(kind, status, mode, apply_c, right, supplied=0):
    value = capture(status, mode, apply_c, right)
    if kind == "external":
        return value & MASK15
    if kind == "extracode":
        return value & ~0x130 & MASK15
    return ((value & ~0x300) | (supplied & 0x330)) & MASK15


def halt_expected(status, signal, blocked):
    arithmetic = bool(signal & (3 << 21))
    control = bool(signal & ((1 << 20) | (1 << 14)))
    stop = 0x00C if arithmetic else (0x008 if control else 0x004)
    return (not arithmetic or not blocked) and bool(status & stop)


class NativeSupervisorAbiTests(unittest.TestCase):
    def setUp(self):
        self.machine = BlockMachine()
        self.sup = self.machine.supervisor_block
        self.native = NativeSupervisor(self.sup, machine=self.machine)

    def _set_state(self, status, mode, apply_c, right):
        self.sup.status = status & KNOWN_MASK
        self.sup.mode = mode
        self.machine.address.apply_c = bool(apply_c)
        self.machine.fetch.half = 1 if right else 0
        self.sup.registers.clock({
            ("M23", 0): 0, ("M26", 0): 0, ("M27", 0): 0,
        })

    def _check_common(self, status, mode, expected_kind):
        self.assertEqual(self.sup.status, (status & KNOWN_MASK) | 0x403)
        self.assertEqual(self.machine.fetch.half, 0)
        self.assertFalse(self.machine.address.apply_c)
        self.assertEqual(self.sup.saved_flags,
                         saved_for(expected_kind, status, mode,
                                   self._apply_c, self._right,
                                   self._saved_flags))

    def _extracode(self, opcode, status, mode, apply_c, right, rw, ea,
                   vector, label):
        self._set_state(status, mode, apply_c, right)
        self._apply_c, self._right, self._saved_flags = apply_c, right, 0
        transfer = self.native.enter_extracode(opcode, ea, rw)
        self.assertEqual(transfer.k, vector, label)
        self.assertEqual(self.sup.saved_flags,
                         saved_for("extracode", status, mode, apply_c, right),
                         label)
        self.assertEqual(self.sup.registers.register("M26", 0).value, rw, label)
        self.assertEqual(self.sup.status, (status & KNOWN_MASK) | 0x403, label)
        self.assertFalse(transfer.right)
        self.assertFalse(transfer.apply_c)
        self.assertEqual(transfer.extracode_address, ea, label)
        self.native.commit_extracode_address(transfer)
        self.assertEqual(self.machine.address.get_m(14), ea, label)

    def _external(self, status, mode, apply_c, right, current_k, label):
        self._set_state(status, mode, apply_c, right)
        self.machine.address.set_m(14, 0o7777)
        transfer = self.native.enter_external(current_k)
        self.assertIsNotNone(transfer, label)
        self.assertEqual(transfer.k, 0x141, label)
        self.assertEqual(self.sup.saved_flags,
                         saved_for("external", status, mode, apply_c, right),
                         label)
        self.assertEqual(self.sup.registers.register("M27", 0).value,
                         current_k, label)
        self.assertEqual(self.machine.address.get_m(14), 0o7777,
                         "C# external entry must not clear M14")
        self.assertEqual(self.sup.status, (status & KNOWN_MASK) | 0x403, label)

    def _internal(self, status, mode, apply_c, right, signal, rw, flags,
                  blocked, label):
        self._set_state(status, mode, apply_c, right)
        self.sup.arithmetic_stop_blocked = blocked
        if halt_expected(status, signal, blocked):
            with self.assertRaises(SupervisorHalt, msg=label):
                self.native.enter_internal(signal, rw, flags)
            self.assertEqual(self.sup.internal_interrupts, 0, label)
            return
        transfer = self.native.enter_internal(signal, rw, flags)
        self.assertEqual(transfer.k, 0x140, label)
        self.assertEqual(self.sup.saved_flags,
                         saved_for("internal", status, mode, apply_c, right,
                                   flags), label)
        self.assertEqual(self.sup.registers.register("M27", 0).value, rw, label)
        self.assertEqual(self.sup.internal_interrupts & signal, signal, label)
        self.assertEqual(self.sup.status, (status & KNOWN_MASK) | 0x403, label)


# E1..E8: extracode vectors and saved flags.
_EXTRACODE_VECTORS = (
    ("E1", 0x28, 0x81C, 2, 0, 0, 9, 130, 0x168),
    ("E2", 0x28, 0x81C, 2, 0, 1, 9, 130, 0x168),
    ("E3", 0x3F, 0x81C, 2, 0, 0, 9, 130, 0x17F),
    ("E4", 0x80, 0x81C, 2, 0, 0, 9, 130, 0x170),
    ("E5", 0x88, 0x81C, 2, 0, 1, 9, 130, 0x171),
    ("E6", 0x28, 0x40F, 2, 1, 1, 9, 128, 0x168),
    ("E7", 0x33, 0x000, 2, 0, 0, 8, 123, 0x173),
    ("E8", 0x33, 0x000, 0, 0, 0, 8, 123, 0x173),
)
for _label, _op, _s, _m, _a, _h, _rw, _ea, _vec in _EXTRACODE_VECTORS:
    def _case(self, op=_op, s=_s, m=_m, a=_a, h=_h, rw=_rw, ea=_ea,
              vec=_vec, label=_label):
        self._extracode(op, s, m, a, h, rw, ea, vec, label)
    setattr(NativeSupervisorAbiTests, f"test_{_label}_extracode", _case)

# X1/X2: C# external entry at 0x141 (the legacy InterruptDelivery still refuses).
_EXTERNAL_VECTORS = (
    ("X1", 0x81C, 0, 1, 1, 668),
    ("X2", 0x40F, 2, 0, 0, 8192),
)
for _label, _s, _m, _a, _h, _k in _EXTERNAL_VECTORS:
    def _case(self, s=_s, m=_m, a=_a, h=_h, k=_k, label=_label):
        self._external(s, m, a, h, k, label)
    setattr(NativeSupervisorAbiTests, f"test_{_label}_external", _case)

# I1..I12: internal entry, stop policy computed independently.
_INTERNAL_VECTORS = (
    ("I1", 0x403, 1, 1, 1, 1 << 20, 668, 0x030, True),
    ("I2", 0x403, 1, 1, 0, 1 << 20, 668, 0x330, True),
    ("I3", 0x000, 0, 0, 0, (1 << 19) | (32 << 4), 1025, 0x200, True),
    ("I4", 0x000, 0, 0, 1, (1 << 19) | (32 << 4), 1025, 0x300, True),
    ("I5", 0x403, 2, 0, 1, 1 << 11, 11, 0x200, True),
    ("I6", 0x413, 2, 0, 0, 1 << 15, 8, 0x200, True),
    ("I7", 0x403, 0, 0, 0, 1 << 13, 0, 0x300, True),
    ("I8", 0x000, 0, 0, 0, 1 << 12, 8, 0x100, True),
    ("I9", 0x403, 0, 0, 0, 1 << 14, 8, 0x100, True),
    ("I10", 0x000, 0, 0, 0, 7 << 20, 8, 0x100, True),
    ("I11", 0xC1F, 2, 1, 1, 3 << 20, 9, 0x330, False),
    ("I12", 0x000, 0, 0, 1, 3 << 20, 8, 0x000, True),
)
for _label, _s, _m, _a, _h, _sig, _rw, _flags, _blocked in _INTERNAL_VECTORS:
    def _case(self, s=_s, m=_m, a=_a, h=_h, sig=_sig, rw=_rw, fl=_flags,
              blocked=_blocked, label=_label):
        self._internal(s, m, a, h, sig, rw, fl, blocked, label)
    setattr(NativeSupervisorAbiTests, f"test_{_label}_internal", _case)


class NativeSupervisorBoundaryTests(unittest.TestCase):
    def test_unsupported_opcode_refused_before_mutation(self):
        machine = BlockMachine()
        native = NativeSupervisor(machine.supervisor_block, machine=machine)
        before = native.snapshot()
        with self.assertRaises(UnsupportedVector) as caught:
            native.enter_extracode(0x01, 1, 2)
        self.assertEqual(caught.exception.vector, 0x141)
        self.assertEqual(native.snapshot(), before)

    def test_external_abi_ignores_m17_gate(self):
        # C# EnterExternal has no status gate; M17.0x400 is a delivery decision.
        machine = BlockMachine()
        native = NativeSupervisor(machine.supervisor_block, machine=machine)
        machine.supervisor_block.status = 0xC1F
        transfer = native.enter_external(0o100)
        self.assertEqual(transfer.k, 0x141)
        self.assertEqual(native.snapshot().m27, 0o100)

    def test_internal_entry_without_stale_m14_clear(self):
        machine = BlockMachine()
        native = NativeSupervisor(machine.supervisor_block, machine=machine)
        machine.address.set_m(14, 0o555)
        machine.supervisor_block.status = 0x403
        transfer = native.enter_internal(1 << 20, 8, 0)
        native.apply_transfer(transfer)
        self.assertEqual(machine.address.get_m(14), 0o555)
        self.assertEqual(machine.fetch.k, 0x140)

    def test_return_from_interrupt_uses_existing_selector_rule(self):
        machine = BlockMachine()
        native = NativeSupervisor(machine.supervisor_block, machine=machine)
        machine.supervisor_block.status = 0x403
        transfer = native.enter_external(0o1234)
        native.apply_transfer(transfer)
        machine.address.set_m(14, 0o777)
        returned = native.return_from_interrupt(3)
        self.assertEqual(returned.k, 0o1234)
        self.assertEqual(machine.address.get_m(14), 0o777)

    def test_guest_and_host_callbacks_are_explicitly_refused(self):
        machine = BlockMachine()
        native = NativeSupervisor(machine.supervisor_block, machine=machine)
        with self.assertRaises(GuestExecutionRefused):
            native.execute_guest(0x140)
        with self.assertRaises(GuestExecutionRefused):
            native.call_host_service("*70")

    def test_report_is_not_boot_proof(self):
        machine = BlockMachine()
        report = NativeSupervisor(machine.supervisor_block,
                                  machine=machine).report()
        self.assertFalse(report["hardwareOsBootProven"])
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIn("external_entry_0x141", report["supported"])
        self.assertIn("guest_handler_execution", report["unsupported"])


def _guest_map_json():
    """Minimal copy of agent 1's extracted artifact fields, built in memory."""
    return {
        "schema": GUEST_MAP_SCHEMA,
        "status": "extracted",
        "verified": False,
        "installable": False,
        "control_bits": GUEST_MAP_CONTROL_BITS_ABSENT,
        "status_vocab": ["extracted", "blocked"],
        "word_encoding": "hex48-lowercase",
        "byte_format": "word48-be6",
        "vectors": [
            {"vector": "0x168", "opcode": "0x28", "entry": "0x168",
             "words": ["da016a00817a"],
             "sha256": "bacfcc211d1dca2ba1ff6241da4f215961c125adbf9e60bee634dfe0c9432708",
             "return_ij": 2, "status": "extracted",
             "evidence": "guest word matches monsys.9 zone 0o35"},
            {"vector": "0x170", "opcode": "0x30", "entry": "0x170",
             "words": ["e0800500000e"],
             "sha256": "ae41b22cfb6888a4d8cdca1964f733bc6d822d9c0e9ba52f307682dbe69a2e4c",
             "return_ij": 2, "status": "extracted",
             "evidence": "same address also mapped from opcode 0x80"},
            {"vector": "0x170", "opcode": "0x80", "entry": "0x170",
             "words": ["e0800500000e"],
             "sha256": "ae41b22cfb6888a4d8cdca1964f733bc6d822d9c0e9ba52f307682dbe69a2e4c",
             "return_ij": 2, "status": "extracted", "role_unverified": True,
             "dedupe_key": "0x170",
             "evidence": "ABI vector from SupervisorControl; dedupe by vector"},
            {"vector": "0x171", "opcode": "0x31", "entry": "0x171",
             "words": ["e0800600100f"],
             "sha256": "10b9910722b5997f81b53fc9ae0fdbb44dc6774394ccd9c55da7869750f18e44",
             "return_ij": 2, "status": "extracted",
             "evidence": "same address also mapped from opcode 0x88"},
            {"vector": "0x171", "opcode": "0x88", "entry": "0x171",
             "words": ["e0800600100f"],
             "sha256": "10b9910722b5997f81b53fc9ae0fdbb44dc6774394ccd9c55da7869750f18e44",
             "return_ij": 2, "status": "extracted", "role_unverified": True,
             "dedupe_key": "0x171",
             "evidence": "ABI vector from SupervisorControl; dedupe by vector"},
            {"vector": "0x178", "opcode": "0x38", "entry": "0x178",
             "words": ["000000000008"],
             "sha256": "33935bd20b29e71c259688628b274310649244541a297726019eb69c5c4b7c57",
             "return_ij": 2, "status": "blocked",
             "evidence": "tape data, not a handler entry"},
            {"vector": "0x140", "opcode": None, "entry": None,
             "words": [], "sha256": None, "return_ij": 3,
             "status": "blocked", "evidence": "zero in guest memory"},
        ],
    }


def _digest(words):
    return sha256(b"".join(word.to_bytes(6, "big") for word in words)).hexdigest()


def _installed_entry(vector, opcode, *, words=(0x1234,), return_ij=2):
    words = tuple(words)
    return GuestVectorEntry(
        vector=vector, opcode=opcode, entry=vector, words=words,
        sha256=_digest(words), return_ij=return_ij,
        status=GUEST_ENTRY_STATUS_INSTALLED,
        evidence="test: words installed by an explicit integrator step",
        guest_words_installed=True,
    )


class NativeGuestMapTests(unittest.TestCase):
    def setUp(self):
        self.machine = BlockMachine()
        self.native = NativeSupervisor(self.machine.supervisor_block,
                                       machine=self.machine)

    def test_load_extracted_map_skips_blocked_and_dedupes_abi_vectors(self):
        mapping = load_guest_map(_guest_map_json())
        self.assertEqual(sorted(mapping), [0x168, 0x170, 0x171])
        self.assertEqual(mapping[0x170].opcode, 0x80)
        self.assertEqual(mapping[0x171].opcode, 0x88)
        self.assertEqual(mapping[0x168].words, (int("da016a00817a", 16),))
        self.assertEqual(mapping[0x168].sha256,
                         "bacfcc211d1dca2ba1ff6241da4f215961c125adbf9e60bee634dfe0c9432708")
        for entry in mapping.values():
            self.assertEqual(entry.status, GUEST_ENTRY_STATUS_EXTRACTED)
            self.assertFalse(entry.guest_words_installed)

    def test_only_blocked_rows_load_as_empty_map(self):
        payload = _guest_map_json()
        payload["vectors"] = [row for row in payload["vectors"]
                              if row["status"] == "blocked"]
        self.assertEqual(load_guest_map(payload), {})

    def test_top_level_flags_and_schema_are_fail_closed(self):
        for key, value in (("schema", "bad-schema"), ("verified", True),
                           ("installable", True), ("control_bits", "invented")):
            with self.subTest(key=key):
                payload = _guest_map_json()
                payload[key] = value
                with self.assertRaises(GuestMapRefused):
                    load_guest_map(payload)

    def test_digest_and_duplicate_conflicts_are_refused(self):
        payload = _guest_map_json()
        payload["vectors"][0]["sha256"] = "0" * 64
        with self.assertRaises(GuestMapRefused):
            load_guest_map(payload)
        payload = _guest_map_json()
        other = "000000000001"
        payload["vectors"][2]["words"] = [other]
        payload["vectors"][2]["sha256"] = _digest((int(other, 16),))
        with self.assertRaises(GuestMapRefused):
            load_guest_map(payload)

    def test_callable_fields_are_refused_by_loader(self):
        payload = _guest_map_json()
        payload["vectors"][0]["evidence"] = lambda: "host service"
        with self.assertRaises(GuestMapRefused):
            load_guest_map(payload)

    def test_extracted_map_cannot_dispatch_before_mutation(self):
        mapping = load_guest_map(_guest_map_json())
        before = self.native.snapshot()
        with self.assertRaises(GuestVectorUnavailable):
            self.native.enter_extracode(0x28, 9, 130, guest_map=mapping)
        self.assertEqual(self.native.snapshot(), before)
        self.assertEqual(self.native.events, [])

    def test_callable_map_is_refused_before_mutation(self):
        before = self.native.snapshot()
        with self.assertRaises(GuestVectorRefused):
            self.native.enter_extracode(
                0x28, 9, 130, guest_map=lambda vector: None)
        self.assertEqual(self.native.snapshot(), before)
        self.assertEqual(self.native.events, [])

    def test_installed_extracode_entry_dispatches_and_returns_with_ij2(self):
        entry = _installed_entry(0x168, 0x28)
        transfer = self.native.enter_extracode(
            0x28, 9, 130, guest_map={0x168: entry})
        self.assertEqual(transfer.k, 0x168)
        self.assertIsNotNone(transfer.guest_dispatch)
        self.assertEqual(transfer.guest_dispatch.vector, 0x168)
        self.assertEqual(transfer.guest_dispatch.executor, "machine.fetch")
        self.assertFalse(transfer.guest_dispatch.host_callback)
        events = [event["event"] for event in self.native.events]
        self.assertIn("guest_dispatch", events)
        returned = self.native.return_from_interrupt(2)
        self.assertEqual(returned.k, 130)
        self.assertEqual(self.native.snapshot().guest_dispatch_depth, 0)

    def test_installed_external_and_internal_entries_dispatch_with_ij3(self):
        external = self.native.enter_external(
            0o1234, guest_map={0x141: _installed_entry(0x141, None, return_ij=3)})
        self.assertEqual(external.k, 0x141)
        self.assertIsNotNone(external.guest_dispatch)
        self.assertEqual(self.native.return_from_interrupt(3).k, 0o1234)

        native = NativeSupervisor(self.machine.supervisor_block,
                                  machine=self.machine)
        self.machine.supervisor_block.status = 0
        internal = native.enter_internal(
            1 << 12, 0o567, 0,
            guest_map={0x140: _installed_entry(0x140, None, return_ij=3)})
        self.assertEqual(internal.k, 0x140)
        self.assertIsNotNone(internal.guest_dispatch)
        self.assertEqual(native.return_from_interrupt(3).k, 0o567)

    def test_return_ij_mismatch_refuses_before_mutation(self):
        self.native.enter_extracode(
            0x28, 9, 130, guest_map={0x168: _installed_entry(0x168, 0x28)})
        before = self.native.snapshot()
        event_count = len(self.native.events)
        with self.assertRaises(GuestReturnMismatch):
            self.native.return_from_interrupt(3)
        self.assertEqual(self.native.snapshot(), before)
        self.assertEqual(len(self.native.events), event_count)

    def test_report_marks_extraction_not_installable(self):
        report = self.native.report()
        self.assertEqual(report["guest_map_schema"], GUEST_MAP_SCHEMA)
        self.assertTrue(report["guest_dispatch_requires_installed_words"])
        self.assertFalse(report["extracted_words_are_installable"])
        self.assertIn("installed_guest_words_from_extraction_map",
                      report["unsupported"])
        self.assertFalse(report["hardwareOsBootProven"])


class NativeGuestFaultTests(unittest.TestCase):
    def setUp(self):
        self.machine = BlockMachine()
        self.native = NativeSupervisor(self.machine.supervisor_block,
                                       machine=self.machine)

    @staticmethod
    def _fault(kind, *, right=False, boundary="serial", **fields):
        return GuestFault(kind=kind, boundary=boundary, start=100,
                          right=right, **fields)

    def test_fault_table_on_both_boundaries(self):
        cases = (
            ("watch_command", {}, 1 << 11, 0x300, 0x200),
            ("watch_read", {}, 1 << 15, 0x200, 0x300),
            ("watch_write", {}, 1 << 16, 0x200, 0x300),
            ("protection_command", {}, 1 << 13, 0x300, 0x200),
            ("protection_operand", {"mathematical_page": 31},
             (1 << 19) | (31 << 4), 0x200, 0x300),
            ("control_command", {}, 1 << 14, 0x100, 0),
            ("control_operand", {"physical_address": 0x1F3,
                                 "register_read": True},
             (1 << 20) | 3, 0x100, 0),
            ("control_operand", {"buffered": True, "operand_buffer_index": 5},
             (1 << 20) | 5, 0x100, 0),
            ("control_operand", {"physical_address": 0x123},
             (1 << 20) | 11, 0x100, 0),
            ("processor_illegal", {}, 1 << 12, 0x100, 0),
            ("processor_division", {}, 7 << 20, 0x100, 0),
            ("processor_overflow", {}, 3 << 20, 0x100, 0),
        )
        for boundary in ("serial", "preparation"):
            for kind, fields, signal, left_flags, right_flags in cases:
                for right in (False, True):
                    with self.subTest(kind=kind, boundary=boundary,
                                      right=right):
                        fault = self._fault(kind, right=right,
                                            boundary=boundary, **fields)
                        description = describe_guest_fault(fault)
                        self.assertEqual(description.signal, signal)
                        self.assertEqual(description.return_word,
                                         101 if right else 100)
                        self.assertEqual(description.saved_flags,
                                         right_flags if right else left_flags)

    def test_preparation_fault_uses_boundary_position_not_current_k(self):
        self.machine.supervisor_block.status = 0
        self.machine.fetch.k = 777
        self.machine.fetch.half = 0
        fault = GuestFault(
            kind="protection_operand", boundary="preparation",
            start=200, right=True, mathematical_page=5)
        result = self.native.interrupt_failed_step(fault)
        self.assertEqual(result.fault.return_word, 201)
        self.assertEqual(result.fault.signal, (1 << 19) | (5 << 4))
        self.assertEqual(result.fault.saved_flags, 0x300)
        self.native.apply_transfer(result)
        self.assertEqual(self.machine.fetch.k, 0x140)
        self.assertFalse(self.native.last_step_completed)

    def test_serial_fault_sets_last_step_completed_and_saves_state(self):
        self.machine.supervisor_block.status = 0
        fault = self._fault("processor_illegal")
        result = self.native.interrupt_failed_step(fault)
        self.native.apply_transfer(result)
        self.assertEqual(result.k, 0x140)
        self.assertEqual(result.fault.signal, 1 << 12)
        self.assertEqual(result.fault.saved_flags, 0x100)
        # SupervisorBlock composes M23 from captured mode/status bits plus the
        # fault flags; only the fault-owned 0x330 field is asserted here.
        self.assertEqual(self.machine.supervisor_block.saved_flags & 0x330,
                         0x100)
        self.assertEqual(self.machine.supervisor_block.registers.register(
            "M27", 0).value, 100)
        self.assertEqual(self.machine.supervisor_block.internal_interrupts
                         & (1 << 12), 1 << 12)
        self.assertFalse(self.native.last_step_completed)
        events = [event["event"] for event in self.native.events]
        self.assertIn("cancel_instruction_trace", events)
        self.assertIn("interrupt_failed_step", events)

    def test_fault_halt_propagates_without_supervisor_mutation(self):
        self.machine.supervisor_block.status = 0x004
        before = self.native.snapshot().as_dict()
        with self.assertRaises(SupervisorHalt):
            self.native.interrupt_failed_step(self._fault("processor_illegal"))
        after = self.native.snapshot().as_dict()
        before.pop("last_step_completed")
        after.pop("last_step_completed")
        self.assertEqual(after, before)
        self.assertFalse(self.native.last_step_completed)
        self.assertEqual(self.native.events[-1]["event"], "fault_halt")

    def test_cancel_instruction_only_changes_boundary_flag(self):
        before = self.native.snapshot().as_dict()
        self.native.cancel_instruction()
        after = self.native.snapshot().as_dict()
        before.pop("last_step_completed")
        after.pop("last_step_completed")
        self.assertEqual(after, before)
        self.assertFalse(self.native.last_step_completed)

    def test_machine_data_adapter_accepts_integrator_field_names(self):
        fault = GuestFault.from_machine_data({
            "kind": "control_operand", "boundary": "serial",
            "start": 100, "right": False,
            "physicalAddress": 0x123, "registerRead": False,
            "buffered": False, "operandBufferIndex": None,
        })
        self.assertEqual(fault.physical_address, 0x123)
        self.assertFalse(fault.register_read)
        self.assertFalse(fault.buffered)
        self.assertIsNone(fault.operand_buffer_index)
        self.assertEqual(describe_guest_fault(fault).signal,
                         (1 << 20) | 11)


if __name__ == "__main__":
    unittest.main()
