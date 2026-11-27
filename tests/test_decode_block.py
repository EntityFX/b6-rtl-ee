import json
import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
sys.path.insert(0, str(SIM / "tools"))
from decode_block import DecodeBlock, OpcodeTable, build_decode_circuit  # noqa: E402
from decoder import _zero_half, decoded_table  # noqa: E402
from netlist import Logic, bus_inputs, bus_value  # noqa: E402


class DecodeBlockTests(unittest.TestCase):
    def setUp(self):
        self.block = DecodeBlock()

    def test_all_80_opcodes_match_reference_decoder(self):
        table = decoded_table()
        self.assertEqual(len(table), 80)
        for name, reference in table.items():
            with self.subTest(name=name):
                command = self.block.decode(reference.half)
                self.assertEqual(command.name, name)
                self.assertEqual(command.addr, reference.addr)
                self.assertEqual(command.reg, reference.reg)
                self.assertEqual(command.is_long, reference.is_long)
                self.assertEqual(command.kind, reference.kind)
                self.assertEqual(command.block_supported, reference.block_supported)
                self.assertEqual(command.index, self.block.table.index_of(name))

    def test_register_and_address_sweep_matches_decoder(self):
        report = self.block.verify_against_isa(samples=2048)
        self.assertGreaterEqual(report["checked"], 80 * 20)
        self.assertEqual(report["first_opcode"], 80)

    def test_rk_rr_pr_are_owned_by_cu_decode(self):
        self.assertIn("cu.decode", self.block.registers.blocks)
        owner = self.block.registers.blocks["cu.decode"]
        for name in ("RK", "RR", "PR", "VR"):
            self.assertIn(name, owner)
        word = (0o123456 << 24) | 0o765432
        self.assertEqual(self.block.load_word(word), word)
        self.assertEqual(self.block.select_half(), 0o123456)
        self.assertEqual(self.block.select_half(right=True), 0o765432)
        self.assertEqual(self.block.strobe(), 0o765432)
        snapshot = self.block.registers.snapshot()
        self.assertEqual(snapshot["RK"], (word,))
        self.assertEqual(snapshot["RR"], (0o765432,))
        self.assertEqual(snapshot["PR"], (0o765432,))
        command = self.block.decode(latch=True)
        self.assertEqual(self.block.registers.register("PR").value, command.half)
        self.block.clear()
        self.assertEqual(self.block.registers.register("PR").value, 0)

    def test_resource_report_comes_from_gates(self):
        report = self.block.resources()
        self.assertEqual(report["nand_gates"], len(self.block.circuit.gates))
        self.assertGreater(report["nand_gates"], 0)
        self.assertEqual(report["packages"], (report["nand_gates"] + 3) // 4)
        self.assertEqual(report["part"], "K155LA3")
        self.assertIsNone(report["microcode"]["packages"])
        self.assertLess(report["max_logic_depth"], report["nand_gates"] + 1)
        self.assertNotIn("delay_ns", report)

    def test_netlist_export_is_new_file_and_evaluates(self):
        circuit = build_decode_circuit()
        with tempfile.TemporaryDirectory() as directory:
            path = self.block.export_netlist(Path(directory) / "decode.json")
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["schema"], "besm6-nand-netlist-v1")
            self.assertEqual(len(data["gates"]), len(circuit.gates))
            self.assertFalse(data["physical_pinout_verified"])
            with self.assertRaises(FileExistsError):
                self.block.export_netlist(path)
        half = _zero_half("stop") | 0o123
        outputs = circuit.evaluate(bus_inputs("h", 24, half))
        self.assertEqual(bus_value(outputs, "addr", 15), 0o123)
        self.assertEqual(bus_value(outputs, "op", 7), self.block.table.index_of("stop"))
        self.assertEqual(outputs["long"], Logic.ONE)

    def test_vr_cell_is_owned_by_the_shared_bank(self):
        owner = self.block.registers.blocks["cu.decode"]
        self.assertIs(self.block._vr, owner["VR"][0])
        self.assertEqual(self.block._vr.bits, 48)
        self.assertEqual(self.block.vr, 0)
        self.assertEqual(self.block.input_word, 0)

    def test_vr_write_read_and_clear(self):
        word = (0o123456 << 24) | 0o765432
        self.assertEqual(self.block.load_input(word), word)
        self.assertEqual(self.block.vr, word)
        self.assertEqual(self.block.input_word, word)
        self.assertEqual(self.block.registers.snapshot()["VR"], (word,))
        self.assertEqual(self.block.clear_input(), 0)
        self.assertEqual(self.block.vr, 0)
        self.assertEqual(self.block.input_word, 0)
        self.block.load_input(word)
        self.block.clear()
        self.assertEqual(self.block.vr, 0)

    def test_vr_accepts_only_48_bit_words(self):
        top = (1 << 48) - 1
        for word in (0, 1, 1 << 47, top):
            with self.subTest(word=word):
                self.assertEqual(self.block.load_input(word), word)
                self.assertEqual(self.block.vr, word)
        self.block.load_input(0o123)
        for bad in (-1, 1 << 48, 1 << 49, 1.0, True):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    self.block.load_input(bad)
        self.assertEqual(self.block.vr, 0o123)

    def test_vr_is_independent_of_rk_rr_pr(self):
        vr_word = (0o701234 << 24) | 0o567012
        word = (0o123456 << 24) | 0o765432
        self.block.load_input(vr_word)
        self.assertEqual(self.block.load_word(word), word)
        self.block.select_half()
        self.block.select_half(right=True)
        self.block.decode(latch=True)
        self.block.strobe()
        self.assertEqual(self.block.vr, vr_word)
        self.assertEqual(self.block.registers.snapshot()["VR"], (vr_word,))

        snapshot = self.block.registers.snapshot()
        self.block.load_input(word)
        current = self.block.registers.snapshot()
        self.assertEqual(current["RK"], snapshot["RK"])
        self.assertEqual(current["RR"], snapshot["RR"])
        self.assertEqual(current["PR"], snapshot["PR"])
        self.block.clear_input()
        current = self.block.registers.snapshot()
        self.assertEqual(current["RK"], snapshot["RK"])
        self.assertEqual(current["RR"], snapshot["RR"])
        self.assertEqual(current["PR"], snapshot["PR"])
        self.assertEqual(current["VR"], (0,))

    def test_opcode_table_is_data_not_an_executor(self):
        table = OpcodeTable()
        self.assertEqual(table.report()["entries"], 80)
        self.assertEqual(table.report()["short"], 64)
        self.assertEqual(table.report()["long"], 16)
        self.assertEqual(table.select(0)["name"], "atx")
        self.assertEqual(table.select(79)["name"], "vlm")
        with self.assertRaises(IndexError):
            table.select(80)
        with self.assertRaises(KeyError):
            table.index_of("not-an-opcode")

    def test_invalid_inputs_are_rejected(self):
        with self.assertRaises(ValueError):
            self.block.decode(1 << 24)
        with self.assertRaises(ValueError):
            self.block.load_word(1 << 48)
        with self.assertRaises(TypeError):
            self.block.select_half(right=1)


if __name__ == "__main__":
    unittest.main()
