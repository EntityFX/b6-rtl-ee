"""Tests for the shared-bank register file access layer."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "chips"))

from address_unit import IntCell
from register_file import RegisterFile
from register_map import BLOCKS, REGISTERS, RegisterBank


def mask(spec):
    return (1 << spec.bits) - 1


class RegisterFileTests(unittest.TestCase):
    def setUp(self):
        self.specs = {spec.id: spec for spec in REGISTERS}
        self.bank = RegisterBank(IntCell)
        self.file = RegisterFile(self.bank)

    # --- construction and shared ownership --------------------------------
    def test_default_bank_uses_requested_cell_factory(self):
        file = RegisterFile()
        self.assertIsInstance(file.bank, RegisterBank)
        self.assertIs(file.registers, file.bank)
        self.assertIsInstance(file.bank.register("A"), IntCell)
        file.write("A", 1)
        self.assertEqual(file.bank.register("A").value, 1)

    def test_shared_bank_has_no_second_shadow(self):
        other = RegisterFile(self.bank)
        self.assertIs(other.bank, self.bank)
        self.assertIs(other.registers, self.bank)
        self.assertIs(self.file.blocks, self.bank.blocks)
        for spec in REGISTERS:
            with self.subTest(register=spec.id):
                bank_cell = self.bank.register(spec.id)
                self.assertIs(self.file.bank.register(spec.id), bank_cell)
                self.assertIs(other.bank.register(spec.id), bank_cell)

        self.file.write("A", 0x123456)
        self.assertEqual(other.read("A"), 0x123456)
        self.assertEqual(self.bank.register("A").value, 0x123456)

        self.bank.register("Y").clock(0x55)
        self.assertEqual(self.file.read("Y"), 0x55)
        self.assertEqual(other.read_group("Y"), (0x55,))
        self.assertEqual(self.file.snapshot()["Y"], (0x55,))
        self.assertEqual(self.file.report()["contents"]["Y"], (0x55,))

    # --- every registry group --------------------------------------------
    def test_all_groups_round_trip(self):
        for spec in REGISTERS:
            with self.subTest(register=spec.id):
                limit = mask(spec)
                if spec.hardwired:
                    values = (limit,) * spec.count
                    self.file.write_group(spec.id, values)
                    self.assertEqual(self.file.read_group(spec.id),
                                     (0,) * spec.count)
                    continue
                values = tuple((index * 17 + 3) & limit
                               for index in range(spec.count))
                self.file.write_group(spec.id, values)
                self.assertEqual(self.file.read_group(spec.id), values)
                for index, value in enumerate(values):
                    self.assertEqual(self.file.read(spec.id, index), value)
                self.assertEqual(self.file.snapshot()[spec.id], values)

    # --- aliases ----------------------------------------------------------
    def test_alias_names_share_the_same_cells(self):
        aliases = {
            "M16": "C",
            "СМ": "A",
            "РМР": "Y",
            "controlFlags": "M17",
        }
        for alias, canonical in aliases.items():
            with self.subTest(alias=alias, canonical=canonical):
                spec = self.specs[canonical]
                value = mask(spec) & 0x2A5
                self.file.write(alias, value)
                self.assertEqual(self.file.read(canonical), value)
                self.assertEqual(self.file.read(alias), value)
                self.assertIs(self.bank.register(alias),
                              self.bank.register(canonical))
                self.assertEqual(self.file.read_group(alias),
                                 self.file.read_group(canonical))

                replacement = 0x11 & mask(spec)
                self.file.write(canonical, replacement)
                self.assertEqual(self.file.read(alias), replacement)

        self.file.write_group("M16", (0x1234,))
        self.assertEqual(self.file.read_group("C"), (0x1234,))
        self.assertEqual(self.file.read("M16"), 0x1234)
        snapshot = self.file.snapshot()
        self.assertNotIn("M16", snapshot)
        self.assertEqual(snapshot["C"], (0x1234,))

    # --- M0 ---------------------------------------------------------------
    def test_m0_is_wired_zero(self):
        cell = self.bank.register("M0")
        self.assertFalse(hasattr(cell, "ff"))
        self.assertFalse(hasattr(cell, "mask"))
        self.assertEqual(self.specs["M0"].storage_bits, 0)

        self.file.write("M0", 0x7FFF)
        self.assertEqual(self.file.read("M0"), 0)
        self.assertEqual(cell.value, 0)

        self.file.write_group("M0", (0x1234,))
        self.assertEqual(self.file.read_group("M0"), (0,))
        self.assertEqual(self.file.snapshot()["M0"], (0,))

        for bad, error in ((1 << 15, ValueError), (-1, ValueError),
                           (None, TypeError), (True, TypeError)):
            with self.subTest(value=bad):
                with self.assertRaises(error):
                    self.file.write("M0", bad)
                self.assertEqual(cell.value, 0)

    # --- boundaries and strict typing ------------------------------------
    def test_scalar_value_boundaries_are_strict(self):
        for spec in REGISTERS:
            with self.subTest(register=spec.id):
                limit = mask(spec)
                self.file.write(spec.id, 0)
                self.assertEqual(self.file.read(spec.id), 0)
                self.file.write(spec.id, limit)
                expected = 0 if spec.hardwired else limit
                self.assertEqual(self.file.read(spec.id), expected)
                if spec.hardwired:
                    continue

                for bad in (limit + 1, -1, 1 << spec.bits):
                    before = self.file.read(spec.id)
                    with self.assertRaises(ValueError):
                        self.file.write(spec.id, bad)
                    self.assertEqual(self.file.read(spec.id), before)

                for bad in (None, 1.0, "1", True, False, 1j):
                    before = self.file.read(spec.id)
                    with self.assertRaises(TypeError):
                        self.file.write(spec.id, bad)
                    self.assertEqual(self.file.read(spec.id), before)

    def test_index_boundaries_are_strict(self):
        for spec in REGISTERS:
            with self.subTest(register=spec.id):
                for bad in (-1, spec.count, spec.count + 1):
                    with self.assertRaises(IndexError):
                        self.file.read(spec.id, bad)
                    with self.assertRaises(IndexError):
                        self.file.write(spec.id, 0, bad)
                for bad in ("0", 1.0, None, True, False):
                    with self.assertRaises(TypeError):
                        self.file.read(spec.id, bad)
                    with self.assertRaises(TypeError):
                        self.file.write(spec.id, 0, bad)

    def test_unknown_register_is_rejected_by_every_entry_point(self):
        for name in ("nope", "", "a", "M16x", None, 0, ("A",)):
            with self.subTest(name=name):
                with self.assertRaises(KeyError):
                    self.file.read(name)
                with self.assertRaises(KeyError):
                    self.file.write(name, 0)
                with self.assertRaises(KeyError):
                    self.file.read_group(name)
                with self.assertRaises(KeyError):
                    self.file.write_group(name, (0,))
                with self.assertRaises(KeyError):
                    self.file.clear([name])

    # --- group atomicity -------------------------------------------------
    def test_group_write_is_atomic(self):
        spec = self.specs["BAK"]
        original = tuple(index + 1 for index in range(spec.count))
        self.file.write_group("BAK", original)

        cases = (
            (original[:-1], ValueError),                 # too short
            (original + (9,), ValueError),               # too long
            (original[:-1] + (1 << spec.bits,), ValueError),
            (original[:-1] + (-1,), ValueError),
            (original[:-1] + (None,), TypeError),
            (original[:-1] + (True,), TypeError),
            (original[:-1] + ("8",), TypeError),
            (7, TypeError),
            ("1234", TypeError),
            (None, TypeError),
        )
        for values, error in cases:
            with self.subTest(values=values):
                with self.assertRaises(error):
                    self.file.write_group("BAK", values)
                self.assertEqual(self.file.read_group("BAK"), original)

        # The alias path has the same all-or-nothing behaviour.
        self.file.write("A", 1)
        with self.assertRaises(ValueError):
            self.file.write_group("СМ", (1 << self.specs["A"].bits,))
        self.assertEqual(self.file.read("A"), 1)

    # --- snapshot --------------------------------------------------------
    def test_snapshot_is_canonical_and_detached(self):
        self.file.write("A", 9)
        self.file.write("M16", 4)
        brz = tuple((index * 5) & mask(self.specs["BRZ"])
                    for index in range(self.specs["BRZ"].count))
        self.file.write_group("BRZ", brz)

        snapshot = self.file.snapshot()
        self.assertEqual(set(snapshot), {spec.id for spec in REGISTERS})
        for spec in REGISTERS:
            self.assertIsInstance(snapshot[spec.id], tuple)
            self.assertEqual(len(snapshot[spec.id]), spec.count)
        self.assertEqual(snapshot["A"], (9,))
        self.assertEqual(snapshot["C"], (4,))
        self.assertEqual(snapshot["BRZ"], brz)
        self.assertNotIn("СМ", snapshot)

        self.file.write("A", 10)
        self.assertEqual(snapshot["A"], (9,))
        self.assertNotEqual(snapshot, self.file.snapshot())

    # --- clear -----------------------------------------------------------
    def test_clear_selected_groups_and_everything(self):
        self.file.write("A", 5)
        self.file.write("Y", 6)
        self.file.write("M16", 7)
        self.file.write("M3", 8)
        self.file.write("M0", 9)

        self.file.clear(["A", "M16"])
        self.assertEqual(self.file.read("A"), 0)
        self.assertEqual(self.file.read("C"), 0)
        self.assertEqual(self.file.read("Y"), 6)
        self.assertEqual(self.file.read("M3"), 8)

        self.file.clear("Y")
        self.assertEqual(self.file.read("Y"), 0)
        self.assertEqual(self.file.read("M3"), 8)

        self.file.write("A", 1)
        self.file.clear(["A", "СМ", "A"])
        self.assertEqual(self.file.read("A"), 0)

        self.file.write("A", 3)
        self.file.clear([])
        self.assertEqual(self.file.read("A"), 3)

        self.file.write("M3", 8)
        self.file.write("Y", 6)
        self.file.clear()
        for spec in REGISTERS:
            self.assertEqual(self.file.read_group(spec.id),
                             (0,) * spec.count)
        self.assertEqual(self.bank.register("M0").value, 0)

    def test_clear_validates_all_names_before_mutating(self):
        self.file.write("A", 11)
        with self.assertRaises(KeyError):
            self.file.clear(["A", "nope"])
        self.assertEqual(self.file.read("A"), 11)

        with self.assertRaises(TypeError):
            self.file.clear(5)
        self.assertEqual(self.file.read("A"), 11)

    # --- report ----------------------------------------------------------
    def test_report_exposes_registry_owners_and_status(self):
        self.file.write("A", 42)
        self.file.write("M16", 7)
        report = self.file.report()

        self.assertEqual(set(report["owners"]), set(BLOCKS))
        for block in BLOCKS:
            expected = sorted(spec.id for spec in REGISTERS
                              if spec.block == block)
            self.assertEqual(report["owners"][block], expected)

        self.assertEqual(set(report["registers"]),
                         {spec.id for spec in REGISTERS})
        for spec in REGISTERS:
            with self.subTest(register=spec.id):
                entry = report["registers"][spec.id]
                self.assertEqual(entry["owner"], spec.block)
                self.assertEqual(entry["status"], spec.certainty)
                self.assertEqual(entry["bits"], spec.bits)
                self.assertEqual(entry["count"], spec.count)
                self.assertEqual(entry["source"], spec.source)
                self.assertEqual(entry["aliases"], list(spec.aliases))
                self.assertIs(entry["hardwired"], spec.hardwired)
                self.assertIn(entry["owner"], BLOCKS)

        self.assertEqual(report["status"],
                         {spec.id: spec.certainty for spec in REGISTERS})
        self.assertEqual(report["contents"], self.file.snapshot())
        self.assertEqual(report["contents"]["A"], (42,))
        self.assertEqual(report["contents"]["C"], (7,))
        self.assertEqual(
            report["allocated_storage_bits"],
            sum(spec.storage_bits for spec in REGISTERS))
        self.assertTrue(report["unmodelled"])
        self.assertIn("allocation", report["scope"])

    def test_report_is_json_ready(self):
        text = json.dumps(self.file.report(), sort_keys=True)
        self.assertTrue(text)
        contents = json.loads(text)["contents"]
        snapshot = self.file.snapshot()
        self.assertEqual(set(contents), set(snapshot))
        for name, values in snapshot.items():
            self.assertEqual(tuple(contents[name]), values)


if __name__ == "__main__":
    unittest.main()
