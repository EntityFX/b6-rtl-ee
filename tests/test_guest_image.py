"""W2 guest image: refusals, dedupe, control policy, supervisor-direct install."""

from hashlib import sha256
from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from guest_image import (  # noqa: E402
    ABSENT_CONTROL, SCHEMA, SOURCE_RAW50_CONTROL, TEST_ONLY_CONTROL,
    GuestControlMismatch, GuestImage, GuestMapBlocked, GuestMapSchemaError,
    GuestMappingConflict, GuestAddressRefused, GuestSha256Mismatch,
    GuestVectorConflict,
)
from memory_control_policy import Word50Policy  # noqa: E402
from physical_memory_bridge import (  # noqa: E402
    ControlBitsAbsent, PhysicalMemoryBridge,
)

MASK48 = (1 << 48) - 1


def hex48(value):
    return f"{value:012x}"


def payload_sha(values):
    return sha256(b"".join(value.to_bytes(6, "big")
                           for value in values)).hexdigest()


def test_word(value, invert_left=False, invert_right=False):
    """Synthetic control bits: test-only, never guest evidence."""
    return {
        "data": hex48(value),
        "control_policy": TEST_ONLY_CONTROL,
        "invert_left": invert_left,
        "invert_right": invert_right,
    }


def test_vector(vector, values, *, words=None, opcode=None, entry=None,
                return_ij=None, evidence=None):
    if words is None:
        words = [test_word(value) for value in values]
    return {
        "vector": vector,
        "entry": vector if entry is None else entry,
        "opcode": opcode,
        "words": words,
        "sha256": payload_sha(values),
        "return_ij": (2 if opcode is not None else 3)
        if return_ij is None else return_ij,
        "evidence": {"test_only": True} if evidence is None else evidence,
    }


def test_map(vectors, **overrides):
    handler_map = {
        "schema": SCHEMA,
        "status": "extracted",
        "coverage": "test-only",
        "verified": False,
        "installable": True,
        "control_bits": TEST_ONLY_CONTROL,
        "test_only": True,
        "extraction_boundary": "test-only-fixture",
        "encoded_words_source": "test-only fixture",
        "sources": [{"file": "test-only", "sha256": "0" * 64}],
        "vectors": vectors,
    }
    handler_map.update(overrides)
    return handler_map


def absent_control_map(values, *, vector=0x170, opcode=0x30, entry=None):
    data = [hex48(value) for value in values]
    record = {
        "vector": vector,
        "entry": vector if entry is None else entry,
        "opcode": opcode,
        "words": data,
        "sha256": payload_sha(values),
        "return_ij": 2 if opcode is not None else 3,
        "evidence": {"source": "final functional guest memory"},
    }
    return test_map([record], coverage="partial", test_only=False,
                    control_bits=ABSENT_CONTROL,
                    extraction_boundary="stop_completed",
                    encoded_words_source="final functional guest memory")


def final_agent1_map():
    """Shape reported by agent 1: partial, unverified, non-installable."""
    left = [0x1A7FFB038602, 0x0080FF000608]
    right = [0xDA016A00817A, 0x000000000008]
    base_left = {
        "vector": 0x170, "entry": 0x170, "words": [hex48(w) for w in left],
        "sha256": payload_sha(left), "return_ij": 2,
        "evidence": {"source": "tapes/monsys.9", "offsets": [30048, 66144]},
    }
    base_right = {
        "vector": 0x171, "entry": 0x171, "words": [hex48(w) for w in right],
        "sha256": payload_sha(right), "return_ij": 2,
        "evidence": {"source": "tapes/monsys.9", "offsets": [30048, 66144]},
    }
    vectors = [
        dict(base_left, opcode=0x30, dedupe_key="op30", role_unverified=True),
        dict(base_left, opcode=0x80, dedupe_key="op80", role_unverified=True),
        dict(base_right, opcode=0x31, dedupe_key="op31", role_unverified=True),
        dict(base_right, opcode=0x88, dedupe_key="op88", role_unverified=True),
    ]
    return {
        "schema": SCHEMA,
        "status": "extracted",
        "coverage": "partial",
        "verified": False,
        "installable": False,
        "control_bits": ABSENT_CONTROL,
        "extraction_boundary": "stop_completed",
        "encoded_words_source": "final functional guest memory",
        "sources": [{"file": "tapes/monsys.9", "sha256": "0" * 64}],
        "vectors": vectors,
    }


class GuestImageTests(unittest.TestCase):
    def setUp(self):
        self.bridge = PhysicalMemoryBridge()
        self.bridge.initialize()
        self.image = GuestImage()

    def test_final_agent1_map_is_refused_before_any_write(self):
        handler_map = final_agent1_map()
        inspection = self.image.inspect(handler_map)
        self.assertEqual(inspection["duplicates_removed"], 2)
        self.assertEqual(inspection["vectors"], 2)
        self.assertEqual(inspection["opcode_aliases"], {
            "0x170": [0x30, 0x80], "0x171": [0x31, 0x88]})
        self.assertEqual(inspection["refusal"]["cause"], "ControlBitsAbsent")
        self.assertIn("installable=false", inspection["refusal"]["reasons"])

        before_events = list(self.bridge.events)
        before_words = [self.bridge.read_raw(0x170), self.bridge.read_raw(0x171)]
        with self.assertRaises(GuestMapBlocked) as caught:
            self.image.install(self.bridge, handler_map)
        self.assertIsInstance(caught.exception.__cause__, ControlBitsAbsent)
        self.assertEqual(self.bridge.events, before_events)
        self.assertEqual([self.bridge.read_raw(0x170),
                          self.bridge.read_raw(0x171)], before_words)

        ok, diffs = self.image.verify(self.bridge, handler_map)
        self.assertFalse(ok)
        self.assertEqual(diffs[0]["kind"], "refusal")
        self.assertEqual(diffs[0]["cause"], "ControlBitsAbsent")
        self.assertEqual(self.bridge.events, before_events)

    def test_identical_duplicates_deduped_and_conflict_refused(self):
        values = [0x111111, 0x222222]
        first = test_vector(0x170, values, opcode=0x30, return_ij=2)
        first["dedupe_key"] = "op30"
        alias = dict(first, opcode=0x80, dedupe_key="op80",
                     role_unverified=True)
        report = self.image.install(self.bridge, test_map([first, alias]))
        self.assertEqual(report["dedupe"]["duplicates_removed"], 1)
        self.assertEqual(report["vectors"][0]["opcode_aliases"], [0x30, 0x80])
        self.assertFalse(report["guest_evidence"])
        self.assertFalse(report["hardwareOsBootProven"])

        changed = dict(first, opcode=0x80,
                       words=[hex48(0x333333), hex48(values[1])],
                       sha256=payload_sha([0x333333, values[1]]))
        with self.assertRaises(GuestVectorConflict):
            self.image.install(self.bridge, test_map([first, changed]))

    def test_absent_control_refuses_even_when_installable_true(self):
        handler_map = absent_control_map([0x1234])
        before_events = list(self.bridge.events)
        with self.assertRaises(GuestMapBlocked) as caught:
            self.image.install(self.bridge, handler_map)
        self.assertIsInstance(caught.exception.__cause__, ControlBitsAbsent)
        ok, diffs = self.image.verify(self.bridge, handler_map)
        self.assertFalse(ok)
        self.assertEqual(diffs[0]["error"], "GuestMapBlocked")
        self.assertEqual(self.bridge.events, before_events)

    def test_functional48_import_is_not_promoted(self):
        self.bridge.import_functional_48(0x170, 0x1234)
        self.assertIn(0x170, self.bridge.snapshot()["functional_absent"])
        with self.assertRaises(GuestMapBlocked):
            self.image.install(self.bridge, absent_control_map([0x1234]))
        self.assertIn(0x170, self.bridge.snapshot()["functional_absent"])

    def test_control_bits_come_only_from_declared_form(self):
        values = [0x123456789ABC, 0xABCDEFABCDEF]
        inverts = [(False, False), (True, True)]
        words = [test_word(value, *pair) for value, pair in zip(values, inverts)]
        handler_map = test_map([test_vector(
            0x170, values, words=words, opcode=0x30, return_ij=2)])
        report = self.image.install(self.bridge, handler_map)
        self.assertEqual(report["addresses"], [0x170, 0x171])
        for offset, (value, (left, right)) in enumerate(zip(values, inverts)):
            expected = Word50Policy.form(value, left, right)
            self.assertEqual(self.bridge.read_raw(0x170 + offset), expected)
            # form() XORs declared inversion into half parity; the stored
            # control bits are derived parity, not the inversion flags.
            derived_left = ((value >> 24).bit_count() & 1) ^ left
            derived_right = (
                1 ^ ((value & ((1 << 24) - 1)).bit_count() & 1)) ^ right
            self.assertEqual(Word50Policy.left_control_bit(expected),
                             derived_left)
            self.assertEqual(Word50Policy.right_control_bit(expected),
                             derived_right)
        ok, diffs = self.image.verify(self.bridge, handler_map)
        self.assertTrue(ok)
        self.assertEqual(diffs, [])

        self.bridge.write_raw(0x170, Word50Policy.form(values[0], True, True))
        ok, diffs = self.image.verify(self.bridge, handler_map)
        self.assertFalse(ok)
        self.assertTrue(any(diff["kind"] in ("raw", "control") for diff in diffs))

    def test_control_change_with_same_payload_sha_is_detected(self):
        value = 0x55AA55AA55AA
        first = test_map([test_vector(
            0x170, [value], words=[test_word(value)], opcode=0x30,
            return_ij=2)])
        changed = test_map([test_vector(
            0x170, [value],
            words=[test_word(value, invert_left=True, invert_right=True)],
            opcode=0x30, return_ij=2)])
        self.image.install(self.bridge, first)
        plan_first = self.image.preflight(self.bridge, first)
        plan_changed = self.image.preflight(self.bridge, changed)
        self.assertEqual(plan_first.vectors[0]["sha256"],
                         plan_changed.vectors[0]["sha256"])
        self.assertNotEqual(plan_first.vectors[0]["control_sha256"],
                            plan_changed.vectors[0]["control_sha256"])
        ok, diffs = self.image.verify(self.bridge, changed)
        self.assertFalse(ok)
        self.assertTrue(any(diff["kind"] == "control" for diff in diffs))

    def test_source_declared_raw50_control_is_revalidated(self):
        value = 0x1234
        raw = Word50Policy.form(value, True, True)
        word = {"raw50": raw, "control": SOURCE_RAW50_CONTROL,
                "control_policy": SOURCE_RAW50_CONTROL,
                "invert_left": True, "invert_right": True}
        handler_map = test_map([test_vector(
            0x170, [value], words=[word], opcode=0x30, return_ij=2)])
        self.image.install(self.bridge, handler_map)
        self.assertEqual(self.bridge.read_raw(0x170), raw)

        missing = {"raw50": raw, "control": SOURCE_RAW50_CONTROL,
                   "control_policy": SOURCE_RAW50_CONTROL}
        with self.assertRaises(GuestMapSchemaError):
            self.image.install(self.bridge, test_map([test_vector(
                0x170, [value], words=[missing], opcode=0x30, return_ij=2)]))

        bad = dict(word, raw50=raw ^ (1 << 49))
        with self.assertRaises(GuestControlMismatch):
            self.image.install(self.bridge, test_map([test_vector(
                0x170, [value], words=[bad], opcode=0x30, return_ij=2)]))

    def test_payload_sha_mismatch_refuses_before_write(self):
        record = test_vector(0x170, [0x1234], opcode=0x30, return_ij=2)
        record["sha256"] = "0" * 64
        before_events = list(self.bridge.events)
        with self.assertRaises(GuestSha256Mismatch):
            self.image.install(self.bridge, test_map([record]))
        self.assertEqual(self.bridge.events, before_events)

    def test_address_identity_and_panel_refusals(self):
        record = test_vector(0x170, [0x1234], opcode=0x30, return_ij=2)
        self.bridge.mapping.set_page(0, 4)
        with self.assertRaises(GuestMappingConflict):
            self.image.install(self.bridge, test_map([record]))
        self.bridge.mapping.set_page(0, 0)
        with self.assertRaises(GuestAddressRefused):
            self.image.install(self.bridge, test_map([test_vector(
                0x170, [0x1234], entry=1, opcode=0x30, return_ij=2)]))
        with self.assertRaises(GuestAddressRefused):
            self.image.install(self.bridge, test_map([test_vector(
                0x170, [0x1234], entry=0x171, opcode=0x30, return_ij=2)]))

    def test_opcode_and_return_ij_contract(self):
        with self.assertRaises(GuestMapSchemaError):
            self.image.install(self.bridge, test_map([test_vector(
                0x170, [0x1234], opcode=0x30, return_ij=3)]))
        with self.assertRaises(GuestMapSchemaError):
            self.image.install(self.bridge, test_map([test_vector(
                0x170, [0x1234], opcode=0x70, return_ij=2)]))
        report = self.image.install(self.bridge, test_map([test_vector(
            0x141, [0x1234], return_ij=3)]))
        self.assertEqual(report["addresses"], [0x141])

    def test_brz_alias_and_guest_self_modification(self):
        self.bridge.enqueue_store(
            0x170, 0x1111, invert_left=True, invert_right=True)
        values = [0x2222]
        handler_map = test_map([test_vector(
            0x170, values, opcode=0x30, return_ij=2)])
        report = self.image.install(self.bridge, handler_map)
        self.assertGreaterEqual(report["preflush_publications"], 1)
        self.assertEqual(
            self.bridge.fetch_instruction(0x170, supervisor=True), 0x2222)
        self.assertEqual(len(self.bridge.snapshot()["brs"]), 1)

        self.bridge.enqueue_store(
            0x170, 0x3333, invert_left=False, invert_right=False)
        self.bridge.flush_oldest()
        self.assertGreaterEqual(self.bridge.snapshot()["brs_invalidations"], 1)
        self.assertEqual(
            self.bridge.fetch_instruction(0x170, supervisor=True), 0x3333)
        ok, diffs = self.image.verify(self.bridge, handler_map)
        self.assertFalse(ok)
        self.assertTrue(any(diff["kind"] == "raw" for diff in diffs))

    def test_verify_is_read_only_and_has_no_shadow_storage(self):
        record = test_vector(0x170, [0x1234], opcode=0x30, return_ij=2)
        handler_map = test_map([record])
        self.image.install(self.bridge, handler_map)
        before_events = list(self.bridge.events)
        before_snapshot = self.bridge.snapshot()
        ok, diffs = self.image.verify(self.bridge, handler_map)
        self.assertTrue(ok)
        self.assertEqual(diffs, [])
        self.assertEqual(self.bridge.events, before_events)
        self.assertEqual(self.bridge.snapshot(), before_snapshot)
        self.assertFalse(hasattr(self.image, "storage"))
        self.assertFalse(hasattr(self.image, "words"))
        report = self.image.report()
        self.assertFalse(report["hardwareOsBootProven"])
        self.assertEqual(report["timing_status"], "unknown")


if __name__ == "__main__":
    unittest.main()
