"""Run from sim/: python -m unittest discover -s tests -p 'test_*.py'."""
import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "chips"))

import chip_budget
from register_map import BLOCKS, REGISTERS, RegisterBank, validate_register_map
from vcore import GateCore, VRegister


class RegisterMapTests(unittest.TestCase):
    def setUp(self):
        self.specs = {r.id: r for r in REGISTERS}
        self.bank = RegisterBank(VRegister)

    def test_owners(self):
        expected = {
            "A": "au.datapath", "Y": "au.datapath", "BAK": "au.queue",
            "K": "cu.fetch", "H": "cu.fetch", "C": "cu.address",
            "M15": "cu.address", "R": "cu.supervisor", "M27": "cu.supervisor",
            "RK": "cu.decode", "VR": "cu.decode", "BRCH": "memory.operand",
            "BRS": "memory.instruction", "BRZ": "memory.store",
            "RZ": "memory.mapping", "RP": "memory.mapping",
            "GRP": "interrupt.main", "PRP": "io.interrupt",
        }
        for name, owner in expected.items():
            with self.subTest(name=name):
                self.assertEqual(self.specs[name].block, owner)

    def test_each_register_has_one_logical_owner(self):
        owned = [name for entries in self.bank.blocks.values() for name in entries]
        self.assertCountEqual(owned, self.specs)
        for r in REGISTERS:
            self.assertIn(r.block, BLOCKS)
            self.assertTrue(r.source)
            self.assertIs(self.bank.blocks[r.block][r.id][0], self.bank.register(r.id))

    def test_aliases_share_storage_and_m0_has_no_flip_flops(self):
        self.assertIs(self.bank.register("C"), self.bank.register("M16"))
        self.assertIs(self.bank.register("M17"), self.bank.register("controlFlags"))
        self.bank.register("M16").clock(123)
        self.assertEqual(self.bank.register("C").value, 123)
        self.bank.register("M0").clock(123)
        self.assertEqual(self.bank.register("M0").value, 0)
        self.assertFalse(hasattr(self.bank.register("M0"), "ff"))

    def test_confirmed_widths(self):
        for name, bits, count in (("R", 6, 1), ("BAK", 17, 4), ("RZ", 32, 1),
                                  ("RP", 5, 32), ("BRCH", 50, 4),
                                  ("BRS", 50, 4), ("BRZ", 50, 8), ("GRP", 48, 1)):
            self.assertEqual((self.specs[name].bits, self.specs[name].count), (bits, count))
        self.assertNotIn("M+", self.specs)

    def test_storage_width_and_independent_array_slots(self):
        self.bank.register("BRZ", 3).clock((1 << 51) | 7)
        self.assertEqual(self.bank.register("BRZ", 3).value, 7)
        self.assertEqual(self.bank.register("BRZ", 2).value, 0)
        for index in (-1, 8):
            with self.assertRaises(IndexError):
                self.bank.register("BRZ", index)

    def test_register_load_hold(self):
        r = VRegister(6, 17)
        r.clock(35, load=0)
        self.assertEqual(r.value, 17)
        r.clock(35, load=1)
        self.assertEqual(r.value, 35)
        r.clock(0xFF)
        self.assertEqual(r.value, 63)

    def test_commit_holds_other_cells_and_supports_state_swap(self):
        self.bank.clock({("A", 0): 10, ("Y", 0): 20})
        old = self.bank.snapshot()
        self.bank.clock({("A", 0): old["Y"][0], ("Y", 0): old["A"][0]})
        self.assertEqual(self.bank.register("A").value, 20)
        self.assertEqual(self.bank.register("Y").value, 10)
        self.assertEqual(self.bank.register("K").value, 0)

    def test_bad_commit_does_not_partially_change_state(self):
        for updates, error in (({("A", 0): 123, ("unknown", 0): 0}, KeyError),
                               ({("A", 0): 123, ("BAK", 4): 0}, IndexError),
                               ({("C", 0): 1, ("M16", 0): 2}, ValueError),
                               ({("A", 0): 123, ("Y", 0): None}, TypeError)):
            before = self.bank.snapshot()
            with self.assertRaises(error):
                self.bank.clock(updates)
            self.assertEqual(self.bank.snapshot(), before)

    def test_map_validation_rejects_bad_metadata(self):
        r = REGISTERS[0]
        for invalid in (replace(r, block="rack.slot"), replace(r, bits=0),
                        replace(r, count=0), replace(r, aliases=(r.id,))):
            with self.assertRaises(ValueError):
                validate_register_map((invalid,))

    def test_budget_uses_same_registers_and_owners(self):
        logical = chip_budget.logical_blocks()
        for r in REGISTERS:
            rows = [row for row in logical[r.block] if row[0].startswith(r.id + " (")]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0][2], r.storage_bits)
        unit_rows = chip_budget.unit_blocks()
        self.assertFalse(any(row[0].startswith("A (") for row in unit_rows["БРУС"]))
        self.assertTrue(any(row[0].startswith("A (") for row in unit_rows["АУ"]))
        self.assertEqual(sum(len(rows) for rows in logical.values()),
                         sum(len(rows) for rows in unit_rows.values()))
        self.assertEqual(sum(bits * count for _, bits, count, _ in chip_budget.REGISTER_SET),
                         sum(r.storage_bits for r in REGISTERS))

    def test_gate_core_has_no_second_register_state(self):
        core = GateCore([0] * 16)
        core.a = 42
        core.y = 100
        core.k = 7
        core.mode = 0xFF
        core.half = 1
        core.setm(3, 55)
        core.setm(0, 55)
        self.assertEqual(core.blocks["au.datapath"]["A"][0].value, 42)
        self.assertEqual(core.blocks["au.datapath"]["Y"][0].value, 100)
        self.assertEqual(core.blocks["cu.fetch"]["K"][0].value, 7)
        self.assertEqual(core.blocks["cu.fetch"]["H"][0].value, 1)
        self.assertEqual(core.blocks["cu.supervisor"]["R"][0].value, 63)
        self.assertEqual(core.blocks["cu.address"]["M3"][0].value, 55)
        self.assertEqual(core.getm(0), 0)
        core.registers.register("A").clock(99)
        self.assertEqual(core.a, 99)

    def test_gate_core_does_not_silently_skip_missing_instruction(self):
        import harness as H
        core = GateCore([0] * 16)
        word = H.encode_word(("a*x", 0), ("stop", 0))
        with self.assertRaises(NotImplementedError):
            core.step_half(word >> 24)


if __name__ == "__main__":
    unittest.main()
