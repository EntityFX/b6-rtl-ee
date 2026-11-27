import json
import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from control_store import (  # noqa: E402
    ADDRESS_BITS, ASSUMED_SIGNALS, CAPACITY, CONTROL_WORD_LAYOUT,
    OPCODE_COUNT, SOURCE_BACKED, STAGE_COUNT, STAGE_NAMES, ControlStore,
    ControlWord,
)
from decoder import all_opcodes, kind_of  # noqa: E402
from microcode_block import CONTROL_NAMES, decode_control_word  # noqa: E402


class ControlStoreTests(unittest.TestCase):
    def setUp(self):
        self.store = ControlStore()

    def test_table_has_80_decoder_opcodes_and_four_stages(self):
        self.assertEqual(OPCODE_COUNT, 80)
        self.assertEqual(STAGE_COUNT, 4)
        self.assertEqual(CAPACITY, 320)
        self.assertEqual(tuple(self.store.names), tuple(all_opcodes()))
        self.assertEqual(len(self.store.names), 80)
        self.assertEqual(len(set(self.store.names)), 80)
        self.assertEqual(len(self.store.entries), 320)
        self.assertEqual(len(self.store), 320)
        self.assertEqual([entry.address for entry in self.store],
                         list(range(CAPACITY)))

    def test_all_entries_are_reachable_by_name_and_by_index(self):
        for index, name in enumerate(all_opcodes()):
            for stage in range(STAGE_COUNT):
                with self.subTest(opcode=name, stage=stage):
                    by_name = self.store.lookup(name, stage)
                    by_index = self.store.lookup(index, stage)
                    self.assertIs(by_name, by_index)
                    self.assertIsInstance(by_name, ControlWord)
                    self.assertEqual(by_name.address, index * 4 + stage)
                    self.assertEqual(by_name.opcode_index, index)
                    self.assertEqual(by_name.opcode, name)
                    self.assertEqual(by_name.kind, kind_of(name))
                    self.assertEqual(by_name.stage, stage)
                    self.assertEqual(by_name.stage_name, STAGE_NAMES[stage])
                    self.assertEqual(
                        self.store.address_for(name, stage), by_name.address)
                    self.assertEqual(
                        self.store.address_for(index, stage), by_name.address)

    def test_control_word_is_48_bits_and_round_trips(self):
        expected = {
            0: frozenset(("rpk",)),
            1: frozenset(("spop",)),
            2: frozenset(("izop",)),
            3: frozenset(("retire",)),
        }
        self.assertEqual(set(CONTROL_NAMES),
                         {"rpk", "pvr", "spop", "izop", "retire", "hold", "clear"})
        self.assertEqual(SOURCE_BACKED,
                         frozenset(("rpk", "pvr", "spop", "izop", "clear")))
        self.assertEqual(ASSUMED_SIGNALS, frozenset(("retire", "hold")))
        for entry in self.store:
            with self.subTest(address=entry.address):
                self.assertGreaterEqual(entry.word, 0)
                self.assertLessEqual(entry.word, (1 << 48) - 1)
                fields = decode_control_word(entry.word)
                self.assertEqual(fields["stage"], entry.stage)
                self.assertEqual(fields["next_stage"], entry.next_stage)
                self.assertEqual(fields["opcode_index"], entry.opcode_index)
                self.assertEqual(fields["strobes"], expected[entry.stage])
                self.assertEqual(fields["reserved"], 0)
                self.assertEqual(entry.strobes, expected[entry.stage])
                self.assertEqual(entry.source_backed,
                                 expected[entry.stage] & SOURCE_BACKED)
                self.assertEqual(entry.assumed,
                                 expected[entry.stage] - SOURCE_BACKED)

    def test_stage_transitions_and_next_address_are_explicit(self):
        self.assertEqual(tuple(STAGE_NAMES),
                         ("IDLE", "PREPARED", "ACTIVE", "COMPLETE"))
        for index, name in enumerate(all_opcodes()):
            for stage in range(STAGE_COUNT):
                with self.subTest(opcode=name, stage=stage):
                    entry = self.store.lookup(name, stage)
                    next_stage = (stage + 1) % STAGE_COUNT
                    self.assertEqual(entry.next_stage, next_stage)
                    self.assertEqual(entry.next_stage_name,
                                     STAGE_NAMES[next_stage])
                    self.assertEqual(entry.next_address,
                                     index * 4 + next_stage)
        # COMPLETE returns to IDLE of the same opcode, not to the next opcode.
        complete = self.store.lookup(79, 3)
        self.assertEqual((complete.next_stage, complete.next_address),
                         (0, 79 * 4))

    def test_reset_and_address_counter(self):
        self.assertEqual(self.store.address, 0)
        self.assertEqual(self.store.current_address, 0)
        self.assertEqual(self.store.next_address(), 1)
        self.assertEqual(self.store.next_address(17), 17)
        self.assertEqual(self.store.address, 17)
        self.assertEqual(self.store.jump(319), 319)
        self.assertEqual(self.store.address, 319)
        self.assertEqual(self.store.next_address(), 0)
        self.assertEqual(self.store.reset(), 0)
        self.assertEqual(self.store.address, 0)
        self.assertEqual(self.store.next_address(), 1)
        self.store.reset()
        self.assertEqual(self.store.address, 0)

    def test_unknown_opcode_and_stage_are_explicit_errors(self):
        with self.assertRaises(KeyError):
            self.store.lookup("not-an-opcode", 0)
        with self.assertRaises(IndexError):
            self.store.lookup(80, 0)
        with self.assertRaises(IndexError):
            self.store.lookup(-1, 0)
        with self.assertRaises(TypeError):
            self.store.lookup(True, 0)
        with self.assertRaises(TypeError):
            self.store.lookup(1.0, 0)
        with self.assertRaises(IndexError):
            self.store.lookup("a+x", 4)
        with self.assertRaises(IndexError):
            self.store.lookup("a+x", -1)
        with self.assertRaises(TypeError):
            self.store.lookup("a+x", 1.0)
        with self.assertRaises(KeyError):
            self.store.address_for("not-an-opcode", 0)
        with self.assertRaises(IndexError):
            self.store.address_for(80, 0)
        with self.assertRaises(IndexError):
            self.store.address_for("a+x", 4)
        with self.assertRaises(IndexError):
            self.store.next_address(320)
        with self.assertRaises(IndexError):
            self.store.next_address(-1)
        with self.assertRaises(TypeError):
            self.store.next_address("1")
        with self.assertRaises(TypeError):
            self.store.jump(None)

    def test_report_is_unverified_and_not_historical(self):
        report = self.store.report()
        self.assertEqual(report["entries"], 320)
        self.assertEqual(report["opcodes"], 80)
        self.assertEqual(report["stages"], list(STAGE_NAMES))
        self.assertEqual(report["capacity"], 320)
        self.assertEqual(report["address_bits"], ADDRESS_BITS)
        self.assertEqual(report["word_bits"], 48)
        self.assertEqual(report["opcode_names"], list(all_opcodes()))
        self.assertEqual(report["control_word_layout"], CONTROL_WORD_LAYOUT)
        self.assertEqual(report["source_backed_signals"],
                         ["rpk", "pvr", "spop", "izop", "clear"])
        self.assertEqual(report["source_backed_labels"],
                         {"clear": "general clear"})
        self.assertEqual(report["assumed_signals"], ["hold", "retire"])
        self.assertIn("pvr", report["conditional_signals"])
        self.assertIn("clear", report["conditional_signals"])
        self.assertIs(report["verified"], False)
        self.assertEqual(report["confidence"], "assumption")
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIs(report["historical_microprogram"], False)
        self.assertEqual(report["storage"]["bits"], 320 * 48)
        self.assertEqual(report["storage"]["depth"], 320)
        self.assertEqual(report["storage"]["width"], 48)
        self.assertIsNone(report["storage"]["part"])
        self.assertIsNone(report["storage"]["packages"])
        self.assertIsNone(report["packages"])
        self.assertIsNone(report["nand_gates"])
        self.assertIn("source-backed", report["source"])
        self.assertIn("not a reconstructed", report["source"].lower())
        self.assertIn("historical", report["source"].lower())
        self.assertIn("historical BESM-6 microprogram", report["unmodelled"])

    def test_export_json_is_create_only(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "control_store.json"
            returned = self.store.export_json(path)
            self.assertEqual(returned, path)
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["schema"], "besm6-control-store-v1")
            self.assertEqual(len(payload["entries"]), 320)
            self.assertEqual(payload["report"], self.store.report())
            self.assertEqual(payload["entries"][0],
                             self.store.lookup(0, 0).as_dict())
            self.assertEqual(payload["entries"][-1],
                             self.store.lookup(79, 3).as_dict())
            with self.assertRaises(FileExistsError):
                self.store.export_json(path)

    def test_no_fake_microcode_or_execution_claim(self):
        patterns = set()
        for entry in self.store:
            with self.subTest(address=entry.address):
                self.assertEqual(entry.confidence, "assumption")
                self.assertEqual(entry.timing_status, "unknown")
                self.assertIn("not a reconstructed", entry.source.lower())
                self.assertNotIn("verified", entry.source.lower())
                patterns.add((entry.stage, entry.strobes))
        # Every opcode has the same four project stage patterns: no invented
        # per-opcode historical microprogram is encoded in the table.
        self.assertEqual(patterns, {
            (0, frozenset(("rpk",))),
            (1, frozenset(("spop",))),
            (2, frozenset(("izop",))),
            (3, frozenset(("retire",))),
        })
        self.assertFalse(hasattr(self.store, "execute"))
        self.assertFalse(hasattr(self.store, "run"))
        self.assertFalse(self.store.report()["verified"])


if __name__ == "__main__":
    unittest.main()
