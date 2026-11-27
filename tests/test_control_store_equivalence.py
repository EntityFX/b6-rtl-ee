import json
import sys
import tempfile
import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from address_unit import IntCell  # noqa: E402
from control_store import (  # noqa: E402
    ADDRESS_BITS, CAPACITY, MASK48, NEXT_STAGE, OPCODE_COUNT, STAGE_COUNT,
    STAGE_NAMES, STAGE_STROBES, TRANSITIONS, ControlStore,
)
from control_store_equivalence import (  # noqa: E402
    ASSUMPTIONS, COUNTER_VECTORS, SCHEMA, STAGE_TRANSITIONS, UNMODELLED,
    ControlStoreEquivalence, counter_vectors, expected_strobe,
)
from decoder import all_opcodes, kind_of  # noqa: E402
from microcode_block import (  # noqa: E402
    MicrocodeBlock, decode_control_word, encode_control_word,
)
from register_map import RegisterBank  # noqa: E402


class ControlStoreEquivalenceTests(unittest.TestCase):
    def test_all_320_entries_compare_without_mismatches(self):
        equivalence = ControlStoreEquivalence()
        report = equivalence.report()
        self.assertEqual(SCHEMA, report["schema"])
        self.assertEqual("cu.control_store_equivalence", report["block"])
        self.assertEqual(CAPACITY, report["entries"])
        self.assertEqual(320, report["entries"])
        self.assertEqual(0, report["mismatch_count"])
        self.assertEqual([], report["mismatches"])
        self.assertGreaterEqual(report["compared"], 320 * 20)
        self.assertEqual(list(STAGE_NAMES), report["stages"])
        self.assertEqual(9, report["address_bits"])
        self.assertEqual(48, report["word_bits"])
        vectors = [vector for vector in report["vectors"]
                   if vector["label"] == "entry"]
        self.assertEqual(320, len(vectors))
        self.assertEqual(list(range(CAPACITY)),
                         [vector["address"] for vector in vectors])

    def test_every_opcode_and_stage_address_stage_and_word(self):
        store = ControlStore()
        vectors = [vector for vector in ControlStoreEquivalence().report()["vectors"]
                   if vector["label"] == "entry"]
        names = all_opcodes()
        self.assertEqual(80, len(names))
        self.assertEqual(80, OPCODE_COUNT)
        self.assertEqual(4, STAGE_COUNT)
        for index, name in enumerate(names):
            for stage in range(STAGE_COUNT):
                with self.subTest(opcode=name, stage=stage):
                    address = index * STAGE_COUNT + stage
                    strobe = expected_strobe(stage)
                    next_stage = (stage + 1) % STAGE_COUNT
                    expected_word = encode_control_word(
                        stage, next_stage, frozenset((strobe,)), index)
                    entry = store.lookup(index, stage)

                    self.assertEqual(address, entry.address)
                    self.assertEqual(address, store.address_for(name, stage))
                    self.assertTrue(0 <= entry.address < (1 << ADDRESS_BITS))
                    self.assertTrue(0 <= entry.word <= MASK48)
                    self.assertEqual(index, entry.opcode_index)
                    self.assertEqual(name, entry.opcode)
                    self.assertEqual(kind_of(name), entry.kind)
                    self.assertEqual(stage, entry.stage)
                    self.assertEqual(STAGE_NAMES[stage], entry.stage_name)
                    self.assertEqual(frozenset((strobe,)), entry.strobes)
                    self.assertEqual(next_stage, entry.next_stage)
                    self.assertEqual(index * 4 + next_stage,
                                     entry.next_address)
                    self.assertEqual(expected_word, entry.word)
                    self.assertEqual(expected_word, vectors[address]["word"])

                    decoded = decode_control_word(entry.word)
                    self.assertEqual(stage, decoded["stage"])
                    self.assertEqual(next_stage, decoded["next_stage"])
                    self.assertEqual(index, decoded["opcode_index"])
                    self.assertEqual(frozenset((strobe,)), decoded["strobes"])
                    self.assertEqual(0, decoded["reserved"])

    def test_transitions_and_clear_are_project_assumptions(self):
        self.assertEqual((("rpk", 1), ("spop", 2), ("izop", 3), ("retire", 0)),
                         STAGE_TRANSITIONS)
        self.assertEqual({0: "rpk", 1: "spop", 2: "izop", 3: "retire"},
                         STAGE_STROBES)
        self.assertEqual({0: 1, 1: 2, 2: 3, 3: 0}, NEXT_STAGE)
        for stage, (strobe, next_stage) in enumerate(STAGE_TRANSITIONS):
            self.assertEqual((strobe, next_stage),
                             (TRANSITIONS[stage][1], TRANSITIONS[stage][2]))
        report = ControlStoreEquivalence().report()
        self.assertEqual(list(ASSUMPTIONS), report["assumptions"])
        self.assertTrue(any("not a reconstructed historical microsequence" in item
                            for item in report["assumptions"]))
        self.assertTrue(any("General clear" in item
                            for item in report["assumptions"]))
        self.assertEqual(list(UNMODELLED), report["unmodelled"])
        self.assertTrue(any("historical BESM-6 microprogram" in item
                            for item in report["unmodelled"]))
        self.assertTrue(any("gate delays" in item
                            for item in report["unmodelled"]))

    def test_general_clear_and_reset_are_explicit_vectors(self):
        report = ControlStoreEquivalence().report()
        vectors = {vector["label"]: vector for vector in report["vectors"]
                   if vector["label"] in ("general_clear", "reset")}
        self.assertEqual({"general_clear", "reset"}, set(vectors))
        clear = vectors["general_clear"]
        self.assertEqual(encode_control_word(0, 0, frozenset(("clear",)), 0),
                         clear["word"])
        self.assertEqual((0, 0, 0),
                         (clear["stage"], clear["next_stage"],
                          clear["opcode_index"]))
        self.assertEqual(["clear"], clear["strobes"])
        self.assertIs(clear["source_backed"], True)
        self.assertIs(clear["historical"], False)
        reset = vectors["reset"]
        self.assertEqual(encode_control_word(0, 0, frozenset(), 0),
                         reset["word"])
        self.assertEqual([], reset["strobes"])
        self.assertIs(reset["source_backed"], False)
        # A fresh test-owned block confirms the reset word is the codec word.
        block = MicrocodeBlock(bank=RegisterBank(IntCell))
        self.assertEqual(reset["word"], block.read_control_word())

    def test_comparison_does_not_mutate_store_block_or_bank(self):
        bank = RegisterBank(IntCell)
        block = MicrocodeBlock(bank=bank)
        block.issue(3, "memory")
        block.tick(queued=True, operand_ready=True)
        store = ControlStore()
        store.jump(42)

        bank_before = bank.snapshot()
        block_before = (block.stage, block.opcode_index, block.kind,
                        block.read_control_word())
        entries_before = deepcopy(store.entries)
        address_before = store.address
        names_before = tuple(store.names)

        equivalence = ControlStoreEquivalence(store=store)
        equivalence.compare()
        equivalence.report()
        equivalence.compare()

        self.assertEqual(bank_before, bank.snapshot())
        self.assertEqual(block_before,
                         (block.stage, block.opcode_index, block.kind,
                          block.read_control_word()))
        self.assertEqual(entries_before, store.entries)
        self.assertEqual(address_before, store.address)
        self.assertEqual(names_before, tuple(store.names))
        self.assertEqual(["UCOMMAND"], list(bank.blocks["cu.microcode"]))
        self.assertFalse(hasattr(equivalence, "registers"))
        self.assertFalse(hasattr(equivalence, "block"))

    def test_reset_jump_and_counter_vectors(self):
        self.assertEqual(7, len(COUNTER_VECTORS))
        self.assertEqual(COUNTER_VECTORS, counter_vectors())
        report_vectors = [vector for vector in ControlStoreEquivalence().report()["vectors"]
                          if vector["label"] == "counter"]
        self.assertEqual(list(COUNTER_VECTORS), report_vectors)

        store = ControlStore()
        for vector in COUNTER_VECTORS:
            with self.subTest(action=vector["action"], argument=vector["argument"]):
                action = vector["action"]
                if action == "reset":
                    actual = store.reset()
                elif action == "jump":
                    actual = store.jump(vector["argument"])
                elif action == "next":
                    actual = store.next_address()
                else:
                    self.fail(f"Unexpected counter action: {action!r}")
                self.assertEqual(vector["address"], actual)
                self.assertEqual(actual, store.address)
                self.assertEqual(actual, store.current_address)
                self.assertLess(vector["address"], 1 << ADDRESS_BITS)
                self.assertLess(vector["address"], CAPACITY)
        self.assertEqual(0, store.address)
        with self.assertRaises(TypeError):
            store.jump(None)
        with self.assertRaises(IndexError):
            store.jump(CAPACITY)

    def test_report_is_deterministic_and_export_is_create_only(self):
        equivalence = ControlStoreEquivalence()
        first = equivalence.report()
        second = equivalence.report()
        self.assertEqual(first, second)
        self.assertEqual(json.dumps(first, sort_keys=True),
                         json.dumps(second, sort_keys=True))

        first["vectors"][0]["word"] = -1
        first["mismatches"].append({"fake": True})
        self.assertNotEqual(first, equivalence.report())

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "nested" / "equivalence.json"
            self.assertEqual(path, equivalence.export_json(path))
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["schema"], SCHEMA)
            self.assertEqual(payload["report"], equivalence.report())
            with self.assertRaises(FileExistsError):
                equivalence.export_json(path)
            with tempfile.TemporaryDirectory() as other:
                other_path = Path(other) / "equivalence.json"
                equivalence.export_json(other_path)
                self.assertEqual(path.read_bytes(), other_path.read_bytes())

    def test_differences_are_reported_and_never_silently_fixed(self):
        canonical = ControlStore()
        bad_address = 7
        bad_word = canonical.entries[bad_address].word ^ (1 << 20)
        corrupt = ControlStore()
        entries = list(corrupt.entries)
        entries[bad_address] = replace(entries[bad_address], word=bad_word)
        corrupt.entries = tuple(entries)

        report = ControlStoreEquivalence(store=corrupt).report()
        self.assertGreater(report["mismatch_count"], 0)
        self.assertEqual(report["mismatch_count"], len(report["mismatches"]))
        encoded = [item for item in report["mismatches"]
                   if item["field"] == "encoded_word"]
        self.assertEqual(1, len(encoded))
        self.assertEqual(bad_address, encoded[0]["address"])
        self.assertEqual(bad_word, encoded[0]["actual"])
        self.assertEqual(canonical.entries[bad_address].word,
                         encoded[0]["expected"])
        fields = {item["field"] for item in report["mismatches"]}
        self.assertTrue({"encoded_word", "decoded_reserved",
                         "encode_decode_round_trip"} <= fields)
        self.assertEqual(bad_word, corrupt.entries[bad_address].word)
        self.assertEqual(canonical.entries[bad_address].word,
                         ControlStore().entries[bad_address].word)

    def test_no_fake_verified_or_execution_claim(self):
        equivalence = ControlStoreEquivalence()
        report = equivalence.report()
        self.assertIs(report["verified"], False)
        self.assertEqual("unknown", report["timing_status"])
        self.assertIs(report["historical_microprogram"], False)
        self.assertEqual("assumption", report["confidence"])
        self.assertIn("not a historical", report["source"])
        self.assertFalse(hasattr(equivalence, "execute"))
        self.assertFalse(hasattr(equivalence, "run"))
        self.assertFalse(hasattr(equivalence.store, "execute"))
        self.assertFalse(any(vector.get("verified") for vector
                             in report["vectors"]))


if __name__ == "__main__":
    unittest.main()
