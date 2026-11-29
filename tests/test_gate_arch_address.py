"""Standalone architectural-register / effective-address gate slice.

The slice owns A/Y/R/C/ApplyC/M1..M15 and an EA latch in 358 DFF records.
``AddressUnit.effective`` is an independent integer oracle; it is never called
by the gate path.  M0 has no storage and C/M16 is one canonical cell.  This is
a logical slice, not guest execution, electrical timing or a verified machine.
"""
from __future__ import annotations

from pathlib import Path
import random
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import cpu_internal_netlist as CIN  # noqa: E402
import gate_arch_address as GA  # noqa: E402
from address_unit import AddressUnit  # noqa: E402
from netlist import Logic  # noqa: E402
from register_map import RegisterBank  # noqa: E402

TRACE_SHA256 = (
    "762af90fb02c014bee012e5b74bbca8e916346483749df5802ff420cc3adc95a"
)
STEPS = 20


class GateArchAddressTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = GA.build_arch_address_slice()
        cls.index = {record["name"]: position
                     for position, record in enumerate(cls.spec.dff)}

    @staticmethod
    def _word(state, index, prefix, width):
        value = 0
        for bit in range(width):
            if state[index[f"{prefix}{bit}"]] == Logic.ONE:
                value |= 1 << bit
        return value

    def _inputs(self, *, address, register, load_ea=True, loads=False):
        result = {name: Logic.ZERO for name in self.spec.external_inputs}
        for bit in range(GA.EA_BITS):
            result[f"io.addr{bit}"] = (
                Logic.ONE if (address >> bit) & 1 else Logic.ZERO)
        for bit in range(GA.REG_BITS):
            result[f"io.reg{bit}"] = (
                Logic.ONE if (register >> bit) & 1 else Logic.ZERO)
        result["io.load_ea"] = Logic.ONE if load_ea else Logic.ZERO
        for name in ("load_a", "load_y", "load_r", "load_c", "load_applyc",
                     "load_m"):
            result[f"io.{name}"] = Logic.ONE if loads else Logic.ZERO
        return result

    def _ea(self, state):
        return self._word(state, self.index, "ea", GA.EA_BITS)

    def test_structure_and_canonical_register_map(self):
        self.assertEqual(self.spec.kind, "arch_address")
        self.assertEqual(len(self.spec.dff), 358)
        self.assertEqual(sum(len(circuit.gates)
                             for _, circuit in self.spec.circuits), 979)
        self.assertEqual(len(self.spec.links), 874)
        names = set(self.index)
        self.assertNotIn("m0b0", names)
        self.assertFalse(any(name.startswith("m16") for name in names))
        self.assertEqual(RegisterBank(int)._canonical["M16"], "C")
        self.assertEqual(
            sum(name.startswith("c") and name[1:].isdigit() for name in names),
            GA.C_BITS)

    def test_ea_matches_address_unit_on_boundary_and_random_vectors(self):
        boundary_addresses = (0, 1, 0x3FFF, 0x4000, 0x7FFE, 0x7FFF)
        operands = (0, 1, 0x7FFE, 0x7FFF)
        vectors = []
        for address in boundary_addresses:
            for register in range(16):
                vectors.append((address, register, 0, 0,
                                {index: operands[(address + index) % 4]
                                 for index in range(1, 16)}))
        rng = random.Random(0xEA5C)
        for _ in range(64):
            vectors.append((
                rng.randrange(1 << 15), rng.randrange(16),
                rng.randrange(1 << 15), rng.randrange(2),
                {index: rng.randrange(1 << 15) for index in range(1, 16)},
            ))
        for address, register, c_value, apply_c, m_values in vectors:
            oracle = AddressUnit()
            oracle.c = c_value
            oracle.apply_c = apply_c
            for index, value in m_values.items():
                oracle.set_m(index, value)
            state = GA.seed_arch_state(
                self.spec, a=0x123456789ABC, y=0xFEDCBA987654, r=0x2A,
                c=c_value, apply_c=apply_c, m=m_values)
            next_state = GA.arch_address_reference(
                self.spec, self._inputs(address=address, register=register),
                state)
            self.assertEqual(
                self._ea(next_state), oracle.effective(address, register),
                f"addr={address:04X} reg={register} C={c_value:04X} "
                f"ApplyC={apply_c}")

    def test_m0_is_wired_zero(self):
        all_ones = (1 << GA.M_BITS) - 1
        state = GA.seed_arch_state(
            self.spec, c=all_ones, apply_c=0,
            m={index: all_ones for index in range(1, 16)})
        next_state = GA.arch_address_reference(
            self.spec, self._inputs(address=0x1234, register=0), state)
        self.assertEqual(self._ea(next_state), 0x1234)

    def test_15_bit_overflow_is_dropped(self):
        all_ones = (1 << GA.M_BITS) - 1
        state = GA.seed_arch_state(
            self.spec, c=all_ones, apply_c=1, m={1: all_ones})
        next_state = GA.arch_address_reference(
            self.spec, self._inputs(address=all_ones, register=1), state)
        self.assertEqual(self._ea(next_state), (3 * all_ones) & GA.MASK15)

    def test_register_write_ports_capture_new_values(self):
        values = {
            "a": 0x123456789ABC, "y": 0xFEDCBA987654, "r": 0x3F,
            "c": 0x5432, "applyc": 1,
            "m": {index: index * 0x111 for index in range(1, 16)},
        }
        inputs = self._inputs(address=0, register=1, loads=True)
        inputs["io.w_a0"] = Logic.ONE if values["a"] & 1 else Logic.ZERO
        for bit in range(GA.A_BITS):
            inputs[f"io.w_a{bit}"] = (
                Logic.ONE if (values["a"] >> bit) & 1 else Logic.ZERO)
        for bit in range(GA.Y_BITS):
            inputs[f"io.w_y{bit}"] = (
                Logic.ONE if (values["y"] >> bit) & 1 else Logic.ZERO)
        for bit in range(GA.R_BITS):
            inputs[f"io.w_r{bit}"] = (
                Logic.ONE if (values["r"] >> bit) & 1 else Logic.ZERO)
        for bit in range(GA.C_BITS):
            inputs[f"io.w_c{bit}"] = (
                Logic.ONE if (values["c"] >> bit) & 1 else Logic.ZERO)
        inputs["io.w_applyc"] = Logic.ONE
        for index, value in values["m"].items():
            for bit in range(GA.M_BITS):
                inputs[f"io.w_m{index}b{bit}"] = (
                    Logic.ONE if (value >> bit) & 1 else Logic.ZERO)
        next_state = GA.arch_address_reference(self.spec, inputs, None)
        self.assertEqual(self._word(next_state, self.index, "a", GA.A_BITS),
                         values["a"])
        self.assertEqual(self._word(next_state, self.index, "y", GA.Y_BITS),
                         values["y"])
        self.assertEqual(self._word(next_state, self.index, "r", GA.R_BITS),
                         values["r"])
        self.assertEqual(self._word(next_state, self.index, "c", GA.C_BITS),
                         values["c"])
        self.assertEqual(next_state[self.index["applyc"]], Logic.ONE)
        for index, value in values["m"].items():
            self.assertEqual(
                self._word(next_state, self.index, f"m{index}b", GA.M_BITS),
                value)

    def test_deterministic_trace_hash(self):
        state = GA.arch_address_initial_state(self.spec)
        trace = []
        for step in range(STEPS):
            state = GA.arch_address_reference(
                self.spec, GA.arch_address_inputs(step), state)
            trace.append(CIN.state_hash(state))
        self.assertEqual(trace[-1], TRACE_SHA256)


if __name__ == "__main__":
    unittest.main()
