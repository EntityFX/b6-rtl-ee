from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from register_twin import (  # noqa: E402
    CORE_REGISTER_NAMES, DEFERRED_REGISTER_NAMES, RegisterTwin,
    RegisterTwinBank, build_from_registers, verify,
)
from sequential import GateRegister, TimedRegister  # noqa: E402


EXPECTED_WIDTHS = {
    "A": 48,
    "Y": 48,
    "K": 15,
    "H": 1,
    "C": 15,
    "ApplyC": 1,
    "R": 6,
    **{f"M{index}": 15 for index in range(1, 16)},
    "RK": 48,
    "RR": 24,
    "PR": 24,
    "GRP": 48,
    "IRQ_MASK": 48,
    "PRP": 24,
    "PRP_MASK": 24,
    "UCOMMAND": 48,
    "BAK": 17,
    "BAS": 15,
    "BAZ": 15,
    "BRCH": 50,
    "BRS": 50,
    "BRZ": 50,
}


class OwnershipTests(unittest.TestCase):
    def test_one_gate_register_and_one_circuit(self):
        twin = RegisterTwin(6, "R")
        self.assertEqual(set(vars(twin)), {"name", "gate"})
        self.assertFalse(hasattr(twin, "_value"))
        self.assertIsInstance(twin.gate, GateRegister)
        self.assertIsInstance(twin.register, TimedRegister)
        self.assertIs(twin.register, twin.gate.register)
        self.assertIs(twin.cells, twin.register.cells)
        self.assertIs(twin.circuit, twin.gate.circuit)
        self.assertEqual(twin.circuit.name, "register6-next")
        self.assertEqual(twin.width, 6)
        self.assertEqual(twin.packages, 8)

    def test_value_comes_only_from_the_cells(self):
        twin = RegisterTwin(4)
        self.assertIsNone(twin.value())
        twin.clock(0, 0b1010)
        self.assertEqual(twin.value(), 0b1010)
        self.assertEqual(twin.register.value(), 0b1010)
        self.assertEqual(twin.gate.value(), 0b1010)
        twin.clear(1)
        self.assertEqual(twin.value(), 0)
        self.assertEqual(twin.register.value(), 0)
        self.assertEqual(twin.gate.value(), 0)

    def test_resources_are_the_single_network(self):
        twin = RegisterTwin(15, "K")
        resources = twin.resources()
        self.assertEqual(resources["nand_gates"], 2 + 5 * 15)
        self.assertEqual(resources["max_logic_depth"], 5)
        self.assertEqual(twin.packages, (resources["nand_gates"] + 3) // 4)


class NextStateTests(unittest.TestCase):
    def test_load_hold_and_clear_priority(self):
        twin = RegisterTwin(6)
        self.assertEqual(twin.clock(0, 0b101010), (0b101010, ()))
        self.assertEqual(twin.clock(1, 0b010101, load=False),
                         (0b101010, ()))
        self.assertEqual(twin.clock(2, 0b111111, load=True, clear=True),
                         (0, ()))
        self.assertEqual(twin.clock(3, 0b000011), (0b000011, ()))
        self.assertEqual(twin.clock(4, 0b111100, load=False),
                         (0b000011, ()))

    def test_next_state_reads_old_q_not_the_new_data(self):
        twin = RegisterTwin(3)
        self.assertEqual(twin.clock(0, 0b101), (0b101, ()))
        # Holding must use q even though a different d is offered.
        self.assertEqual(twin.clock(1, 0b010, load=False), (0b101, ()))
        self.assertEqual(twin.clock(2, 0b010, load=True), (0b010, ()))

    def test_single_bit_boundaries(self):
        twin = RegisterTwin(1)
        self.assertEqual(twin.clock(0, 0), (0, ()))
        self.assertEqual(twin.clock(1, 1), (1, ()))
        self.assertEqual(twin.clock(2, 1, load=True, clear=True), (0, ()))
        self.assertEqual(twin.clock(3, 0, load=False), (0, ()))

    def test_set_data_feeds_the_dff_d_inputs(self):
        twin = RegisterTwin(4)
        twin.set_data(0b0101, 0)
        self.assertIsNone(twin.value())
        self.assertEqual(twin.clock(10, 0b0101), (0b0101, ()))
        self.assertEqual(twin.clock(20, 0b1010, load=False), (0b0101, ()))


class ClearTests(unittest.TestCase):
    def test_clear_recovers_from_unknown_and_known_state(self):
        twin = RegisterTwin(4)
        self.assertIsNone(twin.value())
        self.assertEqual(twin.clear(0), 0)
        self.assertEqual(twin.value(), 0)
        twin.clock(1, 0b1111)
        self.assertEqual(twin.clear(2), 0)
        self.assertEqual(twin.value(), 0)

    def test_synchronous_clear_returns_zero(self):
        twin = RegisterTwin(3)
        self.assertEqual(twin.clock(0, 0b101), (0b101, ()))
        self.assertEqual(twin.clock(1, 0b010, load=True, clear=True),
                         (0, ()))
        self.assertEqual(twin.value(), 0)

    def test_negative_clear_time_is_rejected(self):
        twin = RegisterTwin(2)
        with self.assertRaises(ValueError):
            twin.clear(-1)


class UnknownTests(unittest.TestCase):
    def test_initial_value_and_default_clock_are_unknown(self):
        twin = RegisterTwin(6)
        self.assertIsNone(twin.value())
        self.assertEqual(twin.clock(0), (None, ()))
        self.assertEqual(twin.clock(1, 0, load=False), (None, ()))
        self.assertIsNone(twin.value())

    def test_none_data_is_not_zero(self):
        twin = RegisterTwin(6)
        self.assertEqual(twin.clock(0, None, load=True), (None, ()))
        self.assertEqual(twin.clock(1, None, load=False), (None, ()))
        self.assertEqual(twin.clock(2, 0b110011), (0b110011, ()))
        self.assertEqual(twin.clock(3, None, load=True), (None, ()))

    def test_clear_is_the_only_way_from_x_to_zero(self):
        twin = RegisterTwin(4)
        self.assertEqual(twin.clock(0, None, load=True), (None, ()))
        self.assertEqual(twin.clock(1, 0b1111, load=False), (None, ()))
        self.assertEqual(twin.clock(2, None, load=True, clear=True), (0, ()))
        self.assertEqual(twin.value(), 0)

    def test_set_data_rejects_none_and_out_of_range(self):
        twin = RegisterTwin(4)
        for bad in (None, -1, 16, True, 1.0, "1"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    twin.set_data(bad, 0)


class BoundaryTests(unittest.TestCase):
    def test_width_validation(self):
        for bad in (0, -1, True, 2.5, "6", None):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    RegisterTwin(bad)
        with self.assertRaises(ValueError):
            RegisterTwin(2, name=3)

    def test_values_above_the_mask_are_rejected(self):
        for width in (1, 6, 15):
            with self.subTest(width=width):
                twin = RegisterTwin(width)
                mask = (1 << width) - 1
                self.assertEqual(twin.clock(0, mask), (mask, ()))
                with self.assertRaises(ValueError):
                    twin.clock(1, mask + 1)
                with self.assertRaises(ValueError):
                    twin.set_data(mask + 1, 1)
                with self.assertRaises(ValueError):
                    twin.clock(2, -1)

    def test_wide_register_boundaries(self):
        for width in (24, 48):
            with self.subTest(width=width):
                twin = RegisterTwin(width)
                mask = (1 << width) - 1
                self.assertEqual(twin.clock(0, mask), (mask, ()))
                self.assertEqual(twin.clock(1, mask, load=False), (mask, ()))
                self.assertEqual(twin.clock(2, 0, load=True, clear=True),
                                 (0, ()))
                with self.assertRaises(ValueError):
                    twin.clock(3, mask + 1)

    def test_negative_clock_time_is_rejected(self):
        twin = RegisterTwin(2)
        with self.assertRaises(ValueError):
            twin.clock(-1, 0)


class LazyBankTests(unittest.TestCase):
    def setUp(self):
        self.bank = build_from_registers()

    def test_names_widths_and_aliases(self):
        self.assertEqual(len(self.bank), len(EXPECTED_WIDTHS))
        self.assertEqual(set(self.bank.names), set(EXPECTED_WIDTHS))
        self.assertEqual(self.bank.report()["widths"], EXPECTED_WIDTHS)
        self.assertIsInstance(self.bank, RegisterTwinBank)

        # Aliases point at the same twin, never a copy.
        self.assertIs(self.bank["M16"], self.bank["C"])
        self.assertIs(self.bank["СМ"], self.bank["A"])
        self.assertIs(self.bank["РМР"], self.bank["Y"])
        self.assertEqual(self.bank.width("M16"), 15)

        # Distinct storage stays distinct.
        self.assertIsNot(self.bank["A"], self.bank["Y"])
        self.assertIsNot(self.bank["RR"], self.bank["PR"])
        self.assertIsNot(self.bank["GRP"], self.bank["IRQ_MASK"])
        self.assertIsNot(self.bank["PRP"], self.bank["PRP_MASK"])
        self.assertIsNot(self.bank["BAS"], self.bank["BAZ"])

    def test_m0_is_wiring_not_a_twin(self):
        self.assertNotIn("M0", self.bank)
        with self.assertRaises(KeyError):
            self.bank["M0"]

    def test_deferred_registers_are_listed_not_hidden(self):
        report = self.bank.report()
        self.assertEqual(tuple(report["deferred_names"]),
                         DEFERRED_REGISTER_NAMES)
        self.assertEqual(tuple(report["lazy_candidates"]),
                         DEFERRED_REGISTER_NAMES)
        self.assertFalse(report["complete"])
        for name in DEFERRED_REGISTER_NAMES:
            self.assertFalse(self.bank.is_built(name))
            self.assertNotIn(name, report["built_names"])
            self.assertNotIn(name, report["values"])
        self.assertEqual(report["canonical_count"], len(EXPECTED_WIDTHS))
        self.assertEqual(set(report["eager_names"]),
                         set(CORE_REGISTER_NAMES))

    def test_first_access_builds_only_that_50_bit_twin(self):
        before = self.bank.report()
        nand_before = before["nand_gates_built"]
        twin = self.bank["BRCH"]
        self.assertEqual(twin.width, 50)
        self.assertIs(self.bank["BRCH"], twin)
        self.assertTrue(self.bank.is_built("BRCH"))
        self.assertFalse(self.bank.is_built("BRS"))
        self.assertFalse(self.bank.is_built("BRZ"))
        after = self.bank.report()
        self.assertEqual(after["nand_gates_built"], nand_before + 2 + 5 * 50)
        self.assertIn("BRCH", after["values"])
        self.assertIsNone(after["values"]["BRCH"])
        self.assertNotIn("BRS", after["values"])
        self.assertFalse(after["complete"])

    def test_build_all_materialises_every_deferred_twin(self):
        self.bank.build_all()
        report = self.bank.report()
        self.assertEqual(report["deferred_names"], [])
        self.assertTrue(report["complete"])
        self.assertEqual(set(report["built_names"]), set(EXPECTED_WIDTHS))
        expected_nand = sum(
            2 + 5 * width for width in EXPECTED_WIDTHS.values())
        self.assertEqual(report["nand_gates_built"], expected_nand)

    def test_unknown_name_raises_key_error(self):
        with self.assertRaises(KeyError):
            self.bank["NOPE"]
        with self.assertRaises(KeyError):
            self.bank.width("NOPE")


class ReportTests(unittest.TestCase):
    def test_single_twin_report(self):
        twin = RegisterTwin(15, "K")
        report = twin.report()
        self.assertEqual(report["name"], "K")
        self.assertEqual(report["width"], 15)
        self.assertIsNone(report["value"])
        self.assertFalse(report["defined"])
        self.assertEqual(report["nand_gates"], 77)
        self.assertEqual(report["quad_nand_packages"], 20)
        self.assertEqual(report["max_logic_depth"], 5)
        self.assertEqual(report["model"], "zero-delay-topological")
        self.assertTrue(report["unmodelled"])
        self.assertNotIn("pinout", report)
        self.assertNotIn("setup_ns", report)
        self.assertNotIn("hold_ns", report)

        twin.clock(0, 0b101010101010101)
        report = twin.report()
        self.assertEqual(report["value"], 0b101010101010101)
        self.assertTrue(report["defined"])

    def test_bank_report_preserves_unknowns(self):
        bank = build_from_registers()
        report = bank.report()
        self.assertEqual(report["kind"], "register-twin-bank")
        self.assertFalse(report["complete"])
        self.assertEqual(report["lazy_candidates"],
                         list(DEFERRED_REGISTER_NAMES))
        self.assertEqual(set(report["values"]), set(CORE_REGISTER_NAMES))
        self.assertTrue(all(value is None
                            for value in report["values"].values()))
        self.assertEqual(report["aliases"]["M16"], "C")
        self.assertTrue(report["unmodelled"])
        self.assertNotIn("pinout", report)


class VerifyTests(unittest.TestCase):
    def test_default_verify_covers_required_widths(self):
        self.assertEqual(verify.__defaults__, ((1, 6, 15, 24, 48),))
        result = verify()
        self.assertTrue(result["verified"])
        self.assertEqual(set(result["widths"]), {1, 6, 15, 24, 48})
        self.assertEqual(result["nand_gates_by_width"],
                         {1: 7, 6: 32, 15: 77, 24: 122, 48: 242})
        for width, entry in result["widths"].items():
            with self.subTest(width=width):
                self.assertTrue(entry["verified"])
                self.assertEqual(entry["width"], width)
                self.assertEqual(entry["nand_gates"], 2 + 5 * width)
                self.assertEqual(entry["quad_nand_packages"],
                                 (2 + 5 * width + 3) // 4)
                self.assertEqual(entry["max_logic_depth"], 5)
                self.assertGreater(entry["checks"], 0)
                self.assertTrue(entry["single_owner"])
                self.assertTrue(entry["load_hold_clear"])
                self.assertTrue(entry["clear_beats_load"])
                self.assertTrue(entry["x_none"])
                self.assertTrue(entry["boundaries"])
                self.assertTrue(entry["timed_cross_check"])
                self.assertNotIn("pinout", entry)
        self.assertGreater(result["checks"], 0)
        self.assertTrue(result["unmodelled"])

    def test_custom_widths(self):
        result = verify(widths=(1, 6))
        self.assertTrue(result["verified"])
        self.assertEqual(set(result["widths"]), {1, 6})
        self.assertEqual(set(result["nand_gates_by_width"]), {1, 6})

    def test_invalid_widths_are_rejected(self):
        for bad in ((), [], (0,), (-1,), (2.5,), (True,), "1"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    verify(widths=bad)


if __name__ == "__main__":
    unittest.main()
