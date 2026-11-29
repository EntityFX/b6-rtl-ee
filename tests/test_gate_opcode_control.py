"""Exhaustive truth-table checks for the composite opcode-control NAND network."""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import gate_opcode_control as OC  # noqa: E402
from decoder import all_opcodes  # noqa: E402
from netlist import Logic  # noqa: E402
from vcore import AND, OR, XOR  # noqa: E402


def level(value: int, bit: int) -> Logic:
    return Logic.ONE if (value >> bit) & 1 else Logic.ZERO


def word(outputs, prefix, width):
    value = 0
    for bit in range(width):
        if outputs[f"{prefix}{bit}"] == Logic.ONE:
            value |= 1 << bit
    return value


class GateOpcodeControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.circuit = OC.build_opcode_control_circuit()
        cls.names = tuple(all_opcodes())
        cls.mapped = {
            cls.names.index(name): code
            for name, code in OC.OPCODE_ALU_MAP.items()
        }
        cls.resources = cls.circuit.resources()

    def evaluate(self, opcode, r, a):
        inputs = {f"op{bit}": level(opcode, bit) for bit in range(OC.OPCODE_BITS)}
        inputs.update({f"r{bit}": level(r, bit) for bit in range(OC.R_BITS)})
        inputs.update({f"a{bit}": level(a, bit) for bit in range(OC.A_BITS)})
        return self.circuit.evaluate(inputs)

    def test_alu_mapping_is_exhaustive_over_seven_bit_opcode_space(self):
        for opcode in range(1 << OC.OPCODE_BITS):
            outputs = self.evaluate(opcode, 0, 0)
            code = self.mapped.get(opcode)
            self.assertEqual(word(outputs, "aluop", OC.ALU_OP_BITS),
                             0 if code is None else code, f"opcode {opcode}")
            name = self.names[opcode] if opcode < len(self.names) else None
            supported = code is not None or name in OC.MEMORY_WRITE_NAMES
            self.assertEqual(outputs["valid"],
                             Logic.ONE if supported else Logic.ZERO)
            self.assertEqual(outputs["unsupported"],
                             Logic.ZERO if supported else Logic.ONE)
            for flag in ("write_a", "write_y", "write_r"):
                self.assertEqual(outputs[flag],
                                 Logic.ONE if code is not None else Logic.ZERO,
                                 f"{flag} opcode {opcode}")
            self.assertEqual(outputs["write_memory"],
                             Logic.ONE if name in OC.MEMORY_WRITE_NAMES
                             else Logic.ZERO, f"write_memory opcode {opcode}")

    def test_logical_mode_and_y_rules(self):
        a = 0xA5A5A5A5A5A5
        r = 0x2B  # bits 0,1,3,4,5 set; R_LOG bit 2 clear
        expected_r = (r & ~(0x04 | 0x10 | 0x20)) | 0x04
        for name, code in OC.OPCODE_ALU_MAP.items():
            opcode = self.names.index(name)
            outputs = self.evaluate(opcode, r, a)
            self.assertEqual(word(outputs, "aluop", OC.ALU_OP_BITS), code)
            self.assertEqual(word(outputs, "rmode", OC.R_BITS), expected_r)
            expected_y = a if name == "aex" else 0
            self.assertEqual(word(outputs, "wy", OC.A_BITS), expected_y)
            self.assertEqual(outputs["y_from_a"],
                             Logic.ONE if name == "aex" else Logic.ZERO)

    def test_only_three_mnemonics_are_mapped(self):
        self.assertEqual(OC.OPCODE_ALU_MAP, {"aax": AND, "aex": XOR, "aox": OR})
        self.assertGreater(self.resources["nand_gates"], 500)
        self.assertEqual(len(self.circuit.inputs), OC.OPCODE_BITS + OC.R_BITS + OC.A_BITS)

    def test_x_input_propagates_instead_of_becoming_zero(self):
        # aox index 13 = 0b0001101.  Replacing its required bit 2 with X leaves
        # the other minterms deterministically false but makes this one X.
        opcode = self.names.index("aox")
        inputs = {f"op{bit}": level(opcode, bit) for bit in range(OC.OPCODE_BITS)}
        inputs.update({f"r{bit}": Logic.ZERO for bit in range(OC.R_BITS)})
        inputs.update({f"a{bit}": Logic.ZERO for bit in range(OC.A_BITS)})
        inputs["op2"] = Logic.X
        outputs = self.circuit.evaluate(inputs)
        self.assertEqual(outputs["valid"], Logic.X)
        self.assertEqual(outputs["unsupported"], Logic.X)


if __name__ == "__main__":
    unittest.main()
