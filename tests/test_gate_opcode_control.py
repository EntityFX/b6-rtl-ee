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
        cls.index = {name: code for code, name in enumerate(cls.names)}
        cls.resources = cls.circuit.resources()

    def evaluate(self, opcode, r, a):
        inputs = {f"op{bit}": level(opcode, bit) for bit in range(OC.OPCODE_BITS)}
        inputs.update({f"r{bit}": level(r, bit) for bit in range(OC.R_BITS)})
        inputs.update({f"a{bit}": level(a, bit) for bit in range(OC.A_BITS)})
        return self.circuit.evaluate(inputs)

    @staticmethod
    def _flag(outputs, name, selected):
        return outputs[name] == (
            Logic.ONE if selected else Logic.ZERO)

    def test_all_eighty_project_opcodes_are_recognised(self):
        self.assertEqual(len(self.names), 80)
        implemented = set(OC.GATE_IMPLEMENTED_NAMES)
        for code, name in enumerate(self.names):
            outputs = self.evaluate(code, 0, 0)
            self.assertEqual(outputs["valid"], Logic.ONE, name)
            self.assertEqual(outputs["unsupported"], Logic.ZERO, name)
            self.assertEqual(
                outputs["trap"],
                Logic.ONE if name not in implemented else Logic.ZERO,
                name,
            )
        for code in range(80, 1 << OC.OPCODE_BITS):
            outputs = self.evaluate(code, 0, 0)
            self.assertEqual(outputs["valid"], Logic.ZERO)
            self.assertEqual(outputs["unsupported"], Logic.ONE)
            self.assertEqual(outputs["trap"], Logic.ZERO)

    def test_every_valid_opcode_has_a_non_trap_verdict(self):
        # "All instructions" here means every registry opcode has an explicit
        # owner: ordinary gate datapath, extracode request, supervisor boundary
        # or the single gate halt.  A generic trap is never the default verdict.
        self.assertEqual(set(OC.GATE_IMPLEMENTED_NAMES), set(self.names))
        self.assertEqual(OC.HALT_NAMES, ("stop",))
        self.assertEqual(len(OC.EXTRACODE_NAMES), 30)
        self.assertEqual(len(OC.SUPERVISOR_NAMES), 6)
        self.assertEqual(len(OC.MULDIV_NAMES), 2)
        for name in self.names:
            outputs = self.evaluate(self.index[name], 0, 0)
            self.assertEqual(outputs["trap"], Logic.ZERO, name)
            self.assertEqual(outputs["halt"],
                             Logic.ONE if name == "stop" else Logic.ZERO, name)

    def test_alu_mapping_is_exhaustive_over_seven_bit_opcode_space(self):
        for opcode in range(1 << OC.OPCODE_BITS):
            outputs = self.evaluate(opcode, 0, 0)
            code = OC.OPCODE_ALU_MAP.get(
                self.names[opcode] if opcode < len(self.names) else None)
            self.assertEqual(word(outputs, "aluop", OC.ALU_OP_BITS),
                             0 if code is None else code, f"opcode {opcode}")

    def test_execution_flags_match_the_declared_gate_subset(self):
        for name, opcode in self.index.items():
            outputs = self.evaluate(opcode, 0, 0)
            self.assertTrue(self._flag(outputs, "write_memory",
                                       name in OC.MEMORY_WRITE_NAMES), name)
            self.assertTrue(self._flag(outputs, "write_a",
                                       name in OC.WRITE_A_NAMES), name)
            self.assertTrue(self._flag(outputs, "write_y",
                                       name in OC.WRITE_Y_NAMES), name)
            self.assertTrue(self._flag(outputs, "write_r",
                                       name in OC.WRITE_R_NAMES), name)
            self.assertTrue(self._flag(outputs, "m_write",
                                       name in OC.M_WRITE_NAMES), name)
            self.assertTrue(self._flag(outputs, "branch",
                                       name in OC.BRANCH_NAMES), name)
            self.assertTrue(self._flag(outputs, "halt",
                                       name in OC.HALT_NAMES), name)
            self.assertTrue(self._flag(outputs, "m15_stack",
                                       name in OC.M15_FROM_STACK_NAMES), name)
            self.assertTrue(self._flag(outputs, "pc_write",
                                       name in OC.PC_WRITE_NAMES), name)
            self.assertTrue(self._flag(outputs, "m_target_from_eff",
                                       name in OC.M_TARGET_FROM_EFF_NAMES), name)
            self.assertTrue(self._flag(outputs, "y_from_a",
                                       name in OC.Y_FROM_A_NAMES), name)
            self.assertEqual(word(outputs, "a_source", OC.A_SOURCE_BITS),
                             OC.A_SOURCE.get(name, 0), name)
            self.assertEqual(word(outputs, "m_source", OC.M_SOURCE_BITS),
                             OC.M_SOURCE.get(name, 0), name)
            self.assertEqual(word(outputs, "branch_source",
                                  OC.BRANCH_SOURCE_BITS),
                             OC.BRANCH_SOURCE.get(name, 0), name)
            self.assertEqual(word(outputs, "r_source", OC.R_SOURCE_BITS),
                             OC.R_SOURCE.get(name, 0), name)
            self.assertEqual(word(outputs, "stack_op", OC.STACK_BITS),
                             OC.STACK_SOURCE.get(name, 0), name)

    def test_logical_mode_and_y_rules(self):
        a = 0xA5A5A5A5A5A5
        r = 0x2B  # bits 0,1,3,4,5 set; R_LOG bit 2 clear
        expected_r = (r & ~(0x04 | 0x10 | 0x20)) | 0x04
        for name, code in OC.OPCODE_ALU_MAP.items():
            opcode = self.index[name]
            outputs = self.evaluate(opcode, r, a)
            self.assertEqual(word(outputs, "aluop", OC.ALU_OP_BITS), code)
            self.assertEqual(word(outputs, "rmode", OC.R_BITS), expected_r)
            expected_y = a if name == "aex" else 0
            self.assertEqual(word(outputs, "wy", OC.A_BITS), expected_y)
            self.assertEqual(outputs["y_from_a"],
                             Logic.ONE if name == "aex" else Logic.ZERO)

    def test_only_three_mnemonics_are_mapped_to_the_alu(self):
        self.assertEqual(OC.OPCODE_ALU_MAP, {"aax": AND, "aex": XOR, "aox": OR})
        self.assertGreater(self.resources["nand_gates"], 500)
        self.assertEqual(len(self.circuit.inputs), OC.OPCODE_BITS + OC.R_BITS + OC.A_BITS)

    def test_x_input_propagates_instead_of_becoming_zero(self):
        # aox index 13 = 0b0001101.  Replacing its required bit 2 with X leaves
        # the other minterms deterministically false but makes this one X.
        opcode = self.index["aox"]
        inputs = {f"op{bit}": level(opcode, bit) for bit in range(OC.OPCODE_BITS)}
        inputs.update({f"r{bit}": Logic.ZERO for bit in range(OC.R_BITS)})
        inputs.update({f"a{bit}": Logic.ZERO for bit in range(OC.A_BITS)})
        inputs["op2"] = Logic.X
        outputs = self.circuit.evaluate(inputs)
        self.assertEqual(outputs["valid"], Logic.X)
        self.assertEqual(outputs["unsupported"], Logic.X)


if __name__ == "__main__":
    unittest.main()
