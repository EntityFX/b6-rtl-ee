import sys
from pathlib import Path
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from address_unit import (  # noqa: E402
    AddressUnit, IntCell, MASK15, build_address_circuit,
)
from netlist import Circuit, bus_inputs, bus_value  # noqa: E402
from register_map import RegisterBank  # noqa: E402


def net_effective(circuit, address, modifier, c_value, apply_c):
    inputs = {}
    inputs.update(bus_inputs("addr", 15, address))
    inputs.update(bus_inputs("m", 15, modifier))
    inputs.update(bus_inputs("c", 15, c_value))
    inputs["apply_c"] = int(bool(apply_c))
    return bus_value(circuit.evaluate(inputs), "ea", 15)


class AddressUnitTests(unittest.TestCase):
    def setUp(self):
        self.unit = AddressUnit()

    def test_m0_is_wired_zero(self):
        self.unit.set_m(0, 12345)
        self.assertEqual(self.unit.get_m(0), 0)
        with self.assertRaises(TypeError):
            self.unit.set_m(0, None)

    def test_index_bounds(self):
        for index in (-1, 16):
            with self.assertRaises(IndexError):
                self.unit.get_m(index)
            with self.assertRaises(IndexError):
                self.unit.set_m(index, 0)
            with self.assertRaises(IndexError):
                self.unit.effective(0, index)

    def test_effective_address_wraps_15_bits(self):
        self.unit.set_m(3, 0x7FFF)
        self.assertEqual(self.unit.effective(1, 3), 0)
        self.assertEqual(self.unit.effective(0x7FFF, 0), MASK15)

    def test_c_is_m16_and_apply_flag(self):
        self.unit.c = 10
        self.assertEqual(self.unit.registers.register("M16").value, 10)
        self.unit.set_m(2, 3)
        self.assertEqual(self.unit.effective(5, 2), 8)
        self.unit.apply_c = True
        self.assertEqual(self.unit.effective(5, 2), 18)
        self.unit.apply_c = False
        self.assertEqual(self.unit.effective(5, 2), 8)

    def test_page_and_clear(self):
        self.unit.set_m(1, 1)
        self.unit.c = 1
        self.unit.apply_c = True
        self.assertEqual(self.unit.page(1024), 1)
        self.unit.clear()
        self.assertEqual(self.unit.get_m(1), 0)
        self.assertFalse(self.unit.apply_c)
        self.assertEqual(self.unit.c, 0)

    def test_address_bounds(self):
        for address in (-1, 1 << 15):
            with self.assertRaises(ValueError):
                self.unit.effective(address)
            with self.assertRaises(ValueError):
                self.unit.page(address)
            with self.assertRaises(ValueError):
                self.unit.evaluate_effective(address)

    def test_external_register_bank_is_shared(self):
        bank = RegisterBank(IntCell)
        unit = AddressUnit(bank)
        unit.set_m(4, 42)
        self.assertEqual(bank.register("M4").value, 42)
        bank.clock({("C", 0): 7})
        self.assertEqual(unit.c, 7)

    def test_circuit_ports_and_resources(self):
        circuit = self.unit.circuit
        self.assertIsInstance(circuit, Circuit)
        self.assertEqual(circuit.name, "besm6-address")
        expected_inputs = ({f"addr{i}" for i in range(15)} |
                           {f"m{i}" for i in range(15)} |
                           {f"c{i}" for i in range(15)} | {"apply_c"})
        self.assertEqual(set(circuit.inputs), expected_inputs)
        self.assertEqual(set(circuit.outputs), {f"ea{i}" for i in range(15)})
        self.assertEqual(self.unit.packages.circuit, circuit)
        report = self.unit.resources()
        netlist = circuit.resources()
        self.assertEqual(report["nand_gates"], len(circuit.gates))
        self.assertEqual(report["nand_gates"], netlist["nand_gates"])
        self.assertEqual(report["packages"], (len(circuit.gates) + 3) // 4)
        self.assertEqual(report["packages"], self.unit.packages.report()["packages"])
        self.assertEqual(report["part"], "K155LA3")
        self.assertNotIn("delay_ns", report)
        self.assertEqual(report["owners"]["cu.address"][0], "ApplyC")
        self.assertIn("M0", report["owners"]["cu.address"])

    def test_build_address_circuit_standalone(self):
        circuit = build_address_circuit()
        self.assertIsInstance(circuit, Circuit)
        cases = (
            (0, 0, 0, 0, 0),
            (1, 2, 3, 0, 3),
            (1, 2, 3, 1, 6),
            (0x7FFF, 0x7FFF, 0, 0, 0x7FFE),
            (0x7FFF, 0x7FFF, 0x7FFF, 1, 0x7FFD),
            (0x1234, 0x00FF, 0x0100, 0, 0x1333),
        )
        for address, modifier, c_value, apply_c, expected in cases:
            self.assertEqual(
                net_effective(circuit, address, modifier, c_value, apply_c),
                expected)

    def test_evaluate_effective_matches_effective_on_real_cells(self):
        unit = self.unit
        boundaries = (0, 1, 2, 0x3FFF, 0x4000, 0x7FFE, MASK15)
        values = (0, 1, 0x7FFE, MASK15)
        for position, address in enumerate(boundaries):
            for index in range(16):
                if index:
                    unit.set_m(index, values[(position + index) % 4])
                for c_value in values:
                    unit.c = c_value
                    for flag in (False, True):
                        unit.apply_c = flag
                        self.assertEqual(
                            unit.evaluate_effective(address, index),
                            unit.effective(address, index))

    def test_evaluate_effective_reads_shared_bank_without_mutating_it(self):
        bank = RegisterBank(IntCell)
        unit = AddressUnit(bank)
        bank.clock({("M5", 0): 0o123, ("C", 0): 0o456, ("ApplyC", 0): 1})
        before = bank.snapshot()
        self.assertEqual(unit.evaluate_effective(0o100, 5),
                         (0o100 + 0o123 + 0o456) & MASK15)
        self.assertEqual(bank.snapshot(), before)
        bank.clock({("M5", 0): 1, ("ApplyC", 0): 0})
        self.assertEqual(unit.evaluate_effective(0o100, 5), 0o101)

    def test_m0_has_zero_weight_through_circuit(self):
        unit = self.unit
        unit.set_m(0, MASK15)
        unit.c = 5
        unit.apply_c = True
        self.assertEqual(unit.get_m(0), 0)
        self.assertEqual(unit.evaluate_effective(7, 0), 12)
        self.assertEqual(unit.registers.register("M0").value, 0)
        self.assertFalse(hasattr(unit.registers.register("M0"), "mask"))

    def test_apply_c_override_observes_without_changing_cell(self):
        unit = self.unit
        unit.set_m(1, 2)
        unit.c = 9
        unit.apply_c = False
        self.assertEqual(unit.evaluate_effective(1, 1, True), 12)
        self.assertEqual(unit.evaluate_effective(1, 1, False), 3)
        self.assertFalse(unit.apply_c)
        unit.apply_c = True
        self.assertEqual(unit.evaluate_effective(1, 1, False), 3)
        self.assertEqual(unit.evaluate_effective(1, 1, True), 12)
        self.assertTrue(unit.apply_c)

    def test_overflow_wraps_at_15_bits_through_circuit(self):
        unit = self.unit
        unit.set_m(1, MASK15)
        unit.c = MASK15
        for flag, expected in ((False, 0x7FFE), (True, 0x7FFD)):
            unit.apply_c = flag
            self.assertEqual(unit.evaluate_effective(MASK15, 1), expected)
            self.assertEqual(unit.evaluate_effective(MASK15, 1), unit.effective(MASK15, 1))

    def test_evaluate_effective_index_bounds(self):
        for index in (-1, 16):
            with self.assertRaises(IndexError):
                self.unit.evaluate_effective(0, index)

    def test_verify_reports_comparisons_and_restores_cells(self):
        unit = self.unit
        unit.set_m(2, 0x1234)
        unit.c = 0x0F0F
        unit.apply_c = True
        before = [cell.value for cell in (unit.registers.register(f"M{i}")
                                          for i in range(16))]
        report = unit.verify(samples=64)
        self.assertEqual(report["gates"], len(unit.circuit.gates))
        self.assertGreater(report["checked"], 500)
        self.assertEqual(report["checked"], report["vectors"])
        after = [cell.value for cell in (unit.registers.register(f"M{i}")
                                         for i in range(16))]
        self.assertEqual(before, after)
        self.assertEqual(unit.c, 0x0F0F)
        self.assertTrue(unit.apply_c)


if __name__ == "__main__":
    unittest.main()
