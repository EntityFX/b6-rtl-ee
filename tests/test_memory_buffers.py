import json
import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from address_unit import IntCell  # noqa: E402
from memory_buffers import (  # noqa: E402
    BAS_BITS, BAS_CAPACITY, BRCH_BITS, BRCH_CAPACITY, BRS_BITS, BRS_CAPACITY,
    MASK15, MASK50, MemoryBuffers,
)
from register_map import RegisterBank  # noqa: E402

OWNED = (
    ("BRCH", "memory.operand", BRCH_BITS, BRCH_CAPACITY),
    ("BRS", "memory.instruction", BRS_BITS, BRS_CAPACITY),
    ("BAS", "memory.instruction", BAS_BITS, BAS_CAPACITY),
)


class MemoryBuffersTests(unittest.TestCase):
    def setUp(self):
        self.bank = RegisterBank(IntCell)
        self.buffers = MemoryBuffers(bank=self.bank)

    def test_cells_come_from_the_shared_bank(self):
        self.assertIs(self.buffers.registers, self.bank)
        for name, block, bits, capacity in OWNED:
            with self.subTest(name=name):
                cells = self.bank.blocks[block][name]
                self.assertEqual(len(cells), capacity)
                self.assertEqual(self.bank.register(name, 0).bits, bits)
                for slot in range(capacity):
                    self.assertIs(cells[slot], self.bank.register(name, slot))
        identities = {
            id(self.bank.register(name, slot))
            for name, _block, _bits, capacity in OWNED
            for slot in range(capacity)
        }
        self.assertEqual(len(identities), 12)

    def test_bank_and_block_observe_the_same_storage(self):
        self.buffers.write_brch(2, 0x12345)
        self.assertEqual(self.bank.register("BRCH", 2).value, 0x12345)
        self.bank.register("BRS", 1).clock(0x000ABC)
        self.assertEqual(self.buffers.read_brs(1), 0x000ABC)
        self.bank.register("BAS", 3).clock(0x4567)
        self.assertEqual(self.buffers.read_bas(3), 0x4567)

    def test_all_four_brch_slots_round_trip(self):
        values = (0, 1, 0x0123456789AB, MASK50)
        for slot, raw in enumerate(values):
            with self.subTest(slot=slot):
                self.buffers.write_brch(slot, raw)
                self.assertEqual(self.buffers.read_brch(slot), raw)
                self.assertEqual(self.bank.register("BRCH", slot).value, raw)
        self.assertEqual([self.buffers.read_brch(slot) for slot in range(4)],
                         list(values))

    def test_all_four_brs_and_bas_slots_round_trip(self):
        words = (0, 7, 0x0FEDCBA98765, MASK50)
        addresses = (0, 1, 0x1234, MASK15)
        for slot in range(4):
            with self.subTest(slot=slot):
                self.buffers.write_brs(slot, words[slot], addresses[slot])
                self.assertEqual(self.buffers.read_brs(slot), words[slot])
                self.assertEqual(self.buffers.read_bas(slot), addresses[slot])
                self.assertEqual(self.bank.register("BRS", slot).value,
                                 words[slot])
                self.assertEqual(self.bank.register("BAS", slot).value,
                                 addresses[slot])
        self.assertEqual([self.buffers.read_brs(slot) for slot in range(4)],
                         list(words))
        self.assertEqual([self.buffers.read_bas(slot) for slot in range(4)],
                         list(addresses))

    def test_slot_indices_are_checked(self):
        bad_slots = (-1, 4, None, "0")
        for slot in bad_slots:
            with self.subTest(slot=slot):
                with self.assertRaises(IndexError):
                    self.buffers.write_brch(slot, 0)
                with self.assertRaises(IndexError):
                    self.buffers.read_brch(slot)
                with self.assertRaises(IndexError):
                    self.buffers.write_brs(slot, 0, 0)
                with self.assertRaises(IndexError):
                    self.buffers.read_brs(slot)
                with self.assertRaises(IndexError):
                    self.buffers.read_bas(slot)

    def test_word_and_address_widths_are_checked_atomically(self):
        self.buffers.write_brs(1, 0x111, 0x222)
        bad_words = (-1, 1 << 50, None, 1.5, True)
        for raw in bad_words:
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    self.buffers.write_brch(0, raw)
                with self.assertRaises(ValueError):
                    self.buffers.write_brs(1, raw, 0)
        bad_addresses = (-1, 1 << 15, None, 1.5, False)
        for address in bad_addresses:
            with self.subTest(address=address):
                with self.assertRaises(ValueError):
                    self.buffers.write_brs(1, 0, address)
        self.assertEqual(self.buffers.read_brch(0), 0)
        self.assertEqual(self.buffers.read_brs(1), 0x111)
        self.assertEqual(self.buffers.read_bas(1), 0x222)

        self.buffers.write_brch(0, MASK50)
        self.buffers.write_brs(0, MASK50, MASK15)
        self.assertEqual(self.buffers.read_brch(0), MASK50)
        self.assertEqual(self.buffers.read_brs(0), MASK50)
        self.assertEqual(self.buffers.read_bas(0), MASK15)

    def test_clear_zeroes_only_owned_cells(self):
        for slot in range(4):
            self.buffers.write_brch(slot, slot + 1)
            self.buffers.write_brs(slot, slot + 5, slot + 9)
        self.bank.register("BRZ", 0).clock(0x55)
        self.bank.register("BAZ", 0).clock(0x77)
        self.bank.register("BAK", 0).clock(0x99)

        self.buffers.clear()

        for name, _block, _bits, capacity in OWNED:
            with self.subTest(name=name):
                self.assertEqual([self.bank.register(name, slot).value
                                  for slot in range(capacity)], [0] * capacity)
        self.assertEqual(self.bank.register("BRZ", 0).value, 0x55)
        self.assertEqual(self.bank.register("BAZ", 0).value, 0x77)
        self.assertEqual(self.bank.register("BAK", 0).value, 0x99)
        self.buffers.clear()

    def test_no_duplicate_or_shadow_cells(self):
        bank_cells = [cell for entries in self.bank.blocks.values()
                      for cells in entries.values() for cell in cells]
        self.assertEqual(len(bank_cells), len({id(cell) for cell in bank_cells}))

        self.buffers.write_brch(1, 0x3FFFFFFFFFF)
        self.assertEqual(self.buffers.read_brch(0), 0)
        self.assertEqual(self.buffers.read_brch(2), 0)
        self.assertEqual(self.buffers.read_brch(3), 0)
        self.assertIsNot(self.bank.register("BRCH", 1),
                          self.bank.register("BRS", 1))

        before = self.bank.snapshot()
        for slot in range(4):
            self.buffers.read_brch(slot)
            self.buffers.read_brs(slot)
            self.buffers.read_bas(slot)
        self.assertEqual(self.bank.snapshot(), before)

    def test_operations_do_not_replace_pipeline_registers(self):
        self.bank.clock({("BRZ", 0): 0x123, ("BAZ", 0): 0x234,
                         ("BAK", 0): 0x345})
        before = self.bank.snapshot()
        self.buffers.write_brch(0, 1)
        self.buffers.write_brs(0, 2, 3)
        self.buffers.clear()
        self.assertEqual(self.bank.snapshot(), before)

    def test_report_is_json_serializable_and_reflects_cells(self):
        self.buffers.write_brch(0, MASK50)
        self.buffers.write_brs(3, 0x0ABC, 0x1DEF)
        report = self.buffers.report()

        text = json.dumps(report)
        self.assertNotIn("delay_ns", text)
        self.assertEqual(report["registers"]["BRCH"],
                         {"bits": 50, "count": 4})
        self.assertEqual(report["registers"]["BRS"],
                         {"bits": 50, "count": 4})
        self.assertEqual(report["registers"]["BAS"],
                         {"bits": 15, "count": 4})
        self.assertEqual(report["storage_bits"], 460)
        self.assertEqual(report["contents"]["BRCH"], [MASK50, 0, 0, 0])
        self.assertEqual(report["contents"]["BRS"], [0, 0, 0, 0x0ABC])
        self.assertEqual(report["contents"]["BAS"], [0, 0, 0, 0x1DEF])
        self.assertEqual(report["owners"],
                         {"memory.operand": ["BRCH"],
                          "memory.instruction": ["BAS", "BRS"]})
        self.assertTrue(report["unmodelled"])
        self.assertIn("timing", report["scope"])

        self.buffers.clear()
        cleared = json.loads(json.dumps(self.buffers.report()))
        for name in ("BRCH", "BRS", "BAS"):
            self.assertEqual(cleared["contents"][name], [0, 0, 0, 0])

    def test_default_bank_is_private_and_usable(self):
        first = MemoryBuffers()
        second = MemoryBuffers()
        self.assertIsInstance(first.registers, RegisterBank)
        self.assertIsNot(first.registers, second.registers)
        self.assertTrue(first.registers.blocks["memory.operand"]["BRCH"])
        first.write_brch(3, 0x123)
        self.assertEqual(first.read_brch(3), 0x123)
        self.assertEqual(second.read_brch(3), 0)


if __name__ == "__main__":
    unittest.main()
