import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "chips"))
from candidate_models import FoldedALU52, FoldedRU5Memory, MemoryGeometry, verify
from vcore import ADD, SUB, REVSUB, GateCore


class CandidateTests(unittest.TestCase):
    def test_gate_arithmetic_against_independent_integer_oracle(self):
        result = verify(vectors=30)
        self.assertTrue(result["passed"])
        self.assertEqual(result["memory_geometries"], 7)

    def test_serial_carry_crosses_clock_boundary(self):
        for op, a, b, expected in ((ADD, 0xFFFF, 1, 0x10000),
                                    (SUB, 0x10000, 1, 0xFFFF),
                                    (REVSUB, 1, 0x10000, 0xFFFF)):
            alu = FoldedALU52(4)
            self.assertEqual(alu.compute(a, b, op), expected)
            self.assertEqual(alu.cycles, 13)

    def test_busy_input_cannot_replace_inflight_transaction(self):
        alu = FoldedALU52(4)
        alu.start(15, 1, ADD)
        with self.assertRaises(RuntimeError):
            alu.start(42, 100, ADD)
        for _ in range(12):
            self.assertFalse(alu.tick())
        self.assertTrue(alu.tick())
        self.assertEqual(alu.result, 16)
        self.assertFalse(alu.tick())

    def test_geometries_and_storage_package_count(self):
        self.assertEqual(MemoryGeometry(50).packages, 50)
        for lanes in (1, 2, 4, 8, 16, 32):
            self.assertEqual(MemoryGeometry(lanes).packages, 32)
        self.assertEqual(MemoryGeometry(16).beats, 4)
        self.assertEqual(MemoryGeometry(32).beats, 2)
        self.assertEqual(MemoryGeometry(16).locate(16384, 49), (17, 3))

    def test_narrow_datapath_executes_gate_core_program(self):
        import harness as H
        # Integer demonstration, not floating BESM arithmetic.
        memory = [0] * 32
        memory[0] = H.encode_word(("xta", 16), ("a+x", 17))
        memory[1] = H.encode_word(("atx", 18), ("stop", 0))
        memory[16], memory[17] = 0xFFFF, 1
        parallel = GateCore(memory.copy())
        narrow = GateCore(memory.copy(), alu_width=4)
        parallel.run()
        narrow.run()
        self.assertEqual(narrow.mem, parallel.mem)
        self.assertEqual(narrow.a, 0x10000)
        self.assertEqual(narrow.alu_ticks, 13)
        self.assertEqual(parallel.alu_ticks, 1)

    def test_both_control_bits_survive_and_do_not_alias(self):
        mem = FoldedRU5Memory(16)
        for bit in (0, 23, 24, 47, 48, 49):
            mem.write_raw(16383, 1 << bit)
            mem.write_raw(16384, ((1 << 50) - 1) ^ (1 << bit))
            self.assertEqual(mem.read_raw(16383), 1 << bit)
            self.assertEqual(mem.read_raw(16384), ((1 << 50) - 1) ^ (1 << bit))

    def test_no_silent_word_or_address_wrap(self):
        mem = FoldedRU5Memory()
        mem.write_raw(0, 123)
        for address in (-1, 32768):
            with self.assertRaises(IndexError):
                mem.write_raw(address, 0)
            with self.assertRaises(IndexError):
                mem.read_raw(address)
        for value in (-1, 1 << 50, None):
            with self.assertRaises(ValueError):
                mem.write_raw(0, value)
        self.assertEqual(mem.read_raw(0), 123)


if __name__ == "__main__":
    unittest.main()
