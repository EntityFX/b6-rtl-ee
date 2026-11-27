import json
import sys
import tempfile
import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from control_store import (  # noqa: E402
    ADDRESS_BITS, CAPACITY, MASK48, STAGE_COUNT, ControlStore,
)
from control_store_decoder_netlist import (  # noqa: E402
    ASSUMPTIONS, BLOCK, SCHEMA, STAGE_TRANSITIONS, UNMODELLED,
    ControlStoreDecoderNetlist, build_circuit, canonical_words,
    expected_word, resources,
)
from microcode_block import decode_control_word, encode_control_word  # noqa: E402
from netlist import (  # noqa: E402
    Circuit, Logic, NandGate, bus_inputs, bus_value,
)

WORD_BITS = 48


class ControlStoreDecoderNetlistTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.checker = ControlStoreDecoderNetlist()
        cls.report_data = cls.checker.report()
        cls.circuit = build_circuit()

    def test_all_320_addresses_bits_entries_and_codec(self):
        self.assertEqual(0, self.report_data["mismatch_count"])
        vectors = [vector for vector in self.report_data["vectors"]
                   if vector["label"] == "entry"]
        self.assertEqual(CAPACITY, len(vectors))
        self.assertEqual(list(range(CAPACITY)),
                         [vector["address"] for vector in vectors])

        store = ControlStore()
        for address in range(CAPACITY):
            with self.subTest(address=address):
                outputs = self.circuit.evaluate(
                    bus_inputs("a", ADDRESS_BITS, address))
                word = bus_value(outputs, "word", WORD_BITS)
                index, stage = divmod(address, STAGE_COUNT)
                strobe, next_stage = STAGE_TRANSITIONS[stage]
                encoded = expected_word(stage, index)
                entry = store.entries[address]

                self.assertEqual(encoded, entry.word)
                self.assertEqual(encoded, word)
                self.assertEqual(encoded, vectors[address]["word"])
                self.assertLessEqual(word, MASK48)
                self.assertIs(outputs["supported"], Logic.ONE)
                self.assertIs(outputs["unsupported"], Logic.ZERO)

                # All 48 output wires, not just the whole integer word.
                for bit in range(WORD_BITS):
                    expected_bit = (encoded >> bit) & 1
                    self.assertEqual(expected_bit, (word >> bit) & 1)
                    self.assertEqual(expected_bit, (entry.word >> bit) & 1)

                decoded = decode_control_word(word)
                self.assertEqual(stage, decoded["stage"])
                self.assertEqual(next_stage, decoded["next_stage"])
                self.assertEqual(index, decoded["opcode_index"])
                self.assertEqual(frozenset((strobe,)), decoded["strobes"])
                self.assertEqual(0, decoded["reserved"])
                again = decode_control_word(entry.word)
                self.assertEqual(word, encode_control_word(
                    again["stage"], again["next_stage"], again["strobes"],
                    again["opcode_index"]))

    def test_report_schema_honesty_and_comparison_count(self):
        report = self.report_data
        self.assertEqual(SCHEMA, report["schema"])
        self.assertEqual(BLOCK, report["block"])
        self.assertEqual([], report["mismatches"])
        self.assertEqual(0, report["mismatch_count"])
        self.assertGreaterEqual(report["compared"], CAPACITY * WORD_BITS)
        self.assertEqual(CAPACITY, report["capacity"])
        self.assertEqual(ADDRESS_BITS, report["address_bits"])
        self.assertEqual(WORD_BITS, report["word_bits"])
        self.assertEqual(list(ASSUMPTIONS), report["assumptions"])
        self.assertEqual(list(UNMODELLED), report["unmodelled"])
        self.assertTrue(any("historical" in item for item in report["assumptions"]))
        self.assertTrue(any("K573" in item for item in report["unmodelled"]))
        self.assertTrue(any("gate delays" in item for item in report["unmodelled"]))
        self.assertEqual("unknown", report["timing_status"])
        self.assertIs(report["verified"], False)
        self.assertIs(report["historical_microprogram"], False)
        self.assertNotIn("ns", report)
        self.assertFalse(any(key.endswith("_ns") for key in report))

    def test_resources_match_real_circuit_and_are_fresh(self):
        measured = resources(self.circuit)
        self.assertEqual(self.report_data["resources"], measured)
        raw = self.circuit.resources()
        gates = len(self.circuit.gates)
        self.assertEqual(gates, raw["nand_gates"])
        self.assertEqual(gates, measured["nand_gates"])
        self.assertEqual((gates + 3) // 4, measured["packages"])
        self.assertEqual(raw["quad_nand_packages"], measured["packages"])
        self.assertEqual(measured["packages"] * 4 - gates,
                         measured["unused_nand_sections"])
        self.assertEqual(raw["unused_nand_sections"],
                         measured["unused_nand_sections"])
        self.assertEqual(raw["max_logic_depth"], measured["depth"])
        self.assertEqual("K155LA3", measured["package_part"])
        self.assertEqual(4, measured["sections_per_package"])

        # Real NAND2 gates only; every gate reads earlier wires, so the graph
        # is acyclic and has a single driver per output wire.
        self.assertTrue(all(isinstance(gate, NandGate)
                            for gate in self.circuit.gates))
        self.assertTrue(all(gate.y.index > gate.a.index
                            and gate.y.index > gate.b.index
                            for gate in self.circuit.gates))
        self.assertEqual(gates, len({gate.y.index for gate in self.circuit.gates}))

        other = build_circuit()
        self.assertIsInstance(other, Circuit)
        self.assertIsNot(other, self.circuit)
        self.assertEqual(measured, resources(other))
        self.assertTrue(set(self.circuit.gates).isdisjoint(other.gates))

    def test_determinism_and_create_only_export(self):
        fresh = ControlStoreDecoderNetlist().report()
        self.assertEqual(self.report_data, fresh)
        self.assertEqual(json.dumps(self.report_data, sort_keys=True),
                         json.dumps(fresh, sort_keys=True))

        mutated = deepcopy(self.report_data)
        mutated["vectors"][0]["word"] = -1
        mutated["mismatches"].append({"fake": True})
        self.assertNotEqual(mutated, self.checker.report())

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "nested" / "decoder.json"
            self.assertEqual(path, self.checker.export_json(path))
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(SCHEMA, payload["schema"])
            self.assertEqual(self.report_data, payload["report"])
            with self.assertRaises(FileExistsError):
                self.checker.export_json(path)
            with tempfile.TemporaryDirectory() as other_folder:
                other_path = Path(other_folder) / "decoder.json"
                self.checker.export_json(other_path)
                self.assertEqual(path.read_bytes(), other_path.read_bytes())

    def test_mismatches_are_recorded_and_never_silently_fixed(self):
        bad_address, bad_bit = 7, 11
        canonical = ControlStore()
        bad_word = canonical.entries[bad_address].word ^ (1 << bad_bit)

        corrupt_store = ControlStore()
        entries = list(corrupt_store.entries)
        entries[bad_address] = replace(entries[bad_address], word=bad_word)
        corrupt_store.entries = tuple(entries)

        store_report = ControlStoreDecoderNetlist(store=corrupt_store).report()
        self.assertGreater(store_report["mismatch_count"], 0)
        self.assertEqual(store_report["mismatch_count"],
                         len(store_report["mismatches"]))
        word_mismatches = [item for item in store_report["mismatches"]
                           if item["field"] == "entry_word"]
        self.assertEqual(1, len(word_mismatches))
        self.assertEqual(bad_address, word_mismatches[0]["address"])
        self.assertEqual(canonical.entries[bad_address].word,
                         word_mismatches[0]["expected"])
        self.assertEqual(bad_word, word_mismatches[0]["actual"])
        bit_mismatches = [item for item in store_report["mismatches"]
                          if item["field"] == "entry_word_bit"
                          and item["address"] == bad_address]
        self.assertEqual([bad_bit], [item["bit"] for item in bit_mismatches])
        self.assertEqual(bad_word, corrupt_store.entries[bad_address].word)
        self.assertEqual(canonical.entries[bad_address].word,
                         ControlStore().entries[bad_address].word)

        words = list(canonical_words())
        words[31] ^= 1 << bad_bit
        rom_report = ControlStoreDecoderNetlist(words=words).report()
        rom_fields = {item["field"] for item in rom_report["mismatches"]}
        self.assertTrue({"encoded_word", "word_bit", "entry_word_bit",
                         "decoded_opcode_index"} <= rom_fields)
        self.assertNotIn("programmed_word", rom_fields)
        self.assertTrue(all(item["address"] == 31
                            for item in rom_report["mismatches"]))
        self.assertEqual(0, self.checker.report()["mismatch_count"])

    def test_unsupported_and_unknown_addresses_are_explicit(self):
        unsupported = [vector for vector in self.report_data["vectors"]
                       if vector["label"] == "unsupported"]
        self.assertEqual((1 << ADDRESS_BITS) - CAPACITY, len(unsupported))
        self.assertEqual(list(range(CAPACITY, 1 << ADDRESS_BITS)),
                         [vector["address"] for vector in unsupported])
        self.assertTrue(all(vector["unsupported"] == 1
                            and vector["supported"] == 0
                            for vector in unsupported))

        unknown = [vector for vector in self.report_data["vectors"]
                   if vector["label"] == "unknown_address"]
        self.assertEqual(2 * ADDRESS_BITS, len(unknown))
        self.assertTrue(all(vector["unsupported"] == "X"
                            and all(level == "X" for level in vector["word_levels"])
                            for vector in unknown))

        for address in (CAPACITY - 1, CAPACITY, (1 << ADDRESS_BITS) - 1):
            with self.subTest(address=address):
                outputs = self.circuit.evaluate(
                    bus_inputs("a", ADDRESS_BITS, address))
                self.assertIs(outputs["unsupported"],
                              Logic.ZERO if address < CAPACITY else Logic.ONE)
        for level in ("X", "Z"):
            for bit in range(ADDRESS_BITS):
                with self.subTest(level=level, bit=bit):
                    inputs = bus_inputs("a", ADDRESS_BITS, 0)
                    inputs[f"a{bit}"] = level
                    outputs = self.circuit.evaluate(inputs)
                    self.assertIs(outputs["unsupported"], Logic.X)
                    for word_bit in range(WORD_BITS):
                        self.assertIs(outputs[f"word{word_bit}"], Logic.X)

    def test_no_mutation_of_store_or_module_state(self):
        store = ControlStore()
        store.jump(42)
        entries_before = deepcopy(store.entries)
        names_before = tuple(store.names)
        address_before = store.address
        checker = ControlStoreDecoderNetlist(store=store)
        checker.compare()
        checker.report()
        checker.compare()

        self.assertEqual(entries_before, store.entries)
        self.assertEqual(names_before, tuple(store.names))
        self.assertEqual(address_before, store.address)
        self.assertEqual([], checker._mismatches)
        self.assertFalse(any(hasattr(checker, name)
                             for name in ("registers", "bank", "block",
                                          "tick", "reset", "execute", "run",
                                          "clock")))
        self.assertEqual(list(ASSUMPTIONS), self.report_data["assumptions"])
        self.assertEqual(list(UNMODELLED), self.report_data["unmodelled"])
        self.assertEqual(320, len(canonical_words()))


if __name__ == "__main__":
    unittest.main()
