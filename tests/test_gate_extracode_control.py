"""Exhaustive checks for the gate-level extracode/supervisor verdict block.

The expected policy is written out independently of the module under test:
names come from the shared registry, semantics from the C# oracle
(``ExtracodeInstructionExecutor.CanExecute`` = 0x28..0x3F, 0x80, 0x88;
``InstructionExecutor.Supervisor`` = privileged supervisor commands) and from
``harness.besm6_core.execute_half`` for the functional boundary.
"""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
sys.path.insert(0, str(SIM / "harness"))
sys.path.insert(0, str(SIM / "tools"))

import besm6tape as bt  # noqa: E402
import besm6_core as CORE  # noqa: E402
import gate_extracode_control as G  # noqa: E402
from decoder import all_opcodes  # noqa: E402
from netlist import Logic  # noqa: E402

# Independent policy statement.  *50..*77 is the C# short extracode range;
# *20/*21 are the long pair; *36 is the C# Op36 branch, not an extracode.
REQUEST_NAMES = frozenset(
    {"*20", "*21"} | {f"*{value:02o}" for value in range(0o50, 0o100)})
BRANCH_NAMES = frozenset({"*36"})
SUPERVISOR_NAMES = frozenset({"mod", "ext", "*33", "*46", "*47", "ij"})
HALT_NAMES = frozenset({"stop"})
PRIVILEGED_STAR = frozenset({"*33", "*46", "*47"})

VERDICTS = ("ordinary", "extracode_request", "supervisor_request",
            "halt", "unsupported")
EXPECTED_COUNTS = {
    "ordinary": 47, "extracode_request": 26, "supervisor_request": 6,
    "halt": 1, "unsupported": 48,
}

# Besm6.Architecture.Isa.Opcode / Extracode literals, copied from the C# source.
CSHARP_VALUES = {
    "atx": 0x00, "mod": 0x02, "ext": 0x1A, "*33": 0x1B, "ati": 0x20,
    "*46": 0x26, "*47": 0x27, "*50": 0x28, "*74": 0x3C, "*77": 0x3F,
    "*20": 0x80, "*21": 0x88, "utc": 0x90, "*36": 0xF0, "vlm": 0xF8,
    "stop": 0xD8, "ij": 0xD0,
}


def half_word(name: str, addr: int, reg: int) -> int:
    """Encode one half-word exactly as ``besm6tape.decode_half`` expects."""
    if name in bt.SHORT:
        return (bt.SHORT.index(name) << 12) | (reg << 20) | addr
    if name in bt.LONG:
        return ((bt.LONG.index(name) << 3) << 12) | (1 << 19) | (reg << 20) | addr
    raise KeyError(name)


class State:
    """Minimal mutable state object accepted by ``besm6_core.execute_half``."""

    def __init__(self):
        self.a = 0
        self.y = 0
        self.mode = 0
        self.m = [0] * 16
        self.pc = 0o1000
        self.half = False


class GateExtracodeControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.circuit = G.build_extracode_control_circuit()
        cls.names = tuple(all_opcodes())
        cls.index = {name: code for code, name in enumerate(cls.names)}
        cls.resources = cls.circuit.resources()

    def evaluate(self, opcode, eff=0o1234, privileged=0):
        return self.circuit.evaluate(G.inputs_for(opcode, eff, privileged))

    @staticmethod
    def _is(outputs, name, expected):
        return outputs[name] is (Logic.ONE if expected else Logic.ZERO)

    def assert_verdict(self, outputs, verdict):
        asserted = [name for name in VERDICTS if outputs[name] is Logic.ONE]
        self.assertEqual(asserted, [verdict])

    # ── policy / truth table ────────────────────────────────────────────────
    def test_policy_partitions_the_registry(self):
        self.assertEqual(len(self.names), 80)
        self.assertEqual(set(G.EXTRACODE_REQUEST_NAMES), set(REQUEST_NAMES))
        self.assertEqual(set(G.EXTRACODE_BRANCH_NAMES), set(BRANCH_NAMES))
        self.assertEqual(set(G.SUPERVISOR_NAMES), set(SUPERVISOR_NAMES))
        self.assertEqual(set(G.HALT_NAMES), set(HALT_NAMES))
        special = (REQUEST_NAMES | BRANCH_NAMES | SUPERVISOR_NAMES | HALT_NAMES)
        self.assertEqual(len(special), 34)
        stars = {name for name in self.names if name.startswith("*")}
        self.assertEqual(len(stars), 30)
        self.assertEqual(stars, REQUEST_NAMES | BRANCH_NAMES | PRIVILEGED_STAR)
        self.assertEqual(set(G.EXTRACODE_TABLE_NAMES), stars)

    def test_primary_verdict_is_one_hot_over_128_codes_in_both_modes(self):
        for opcode in range(1 << G.OPCODE_BITS):
            name = self.names[opcode] if opcode < len(self.names) else None
            if name in REQUEST_NAMES:
                expected = "extracode_request"
            elif name in SUPERVISOR_NAMES:
                expected = "supervisor_request"
            elif name in HALT_NAMES:
                expected = "halt"
            elif name is None:
                expected = "unsupported"
            else:
                expected = "ordinary"
            for privileged in (0, 1):
                with self.subTest(opcode=opcode, privileged=privileged):
                    outputs = self.evaluate(opcode, privileged=privileged)
                    self.assert_verdict(outputs, expected)
                    # Two-valued inputs must never produce X or Z anywhere.
                    for port, value in outputs.items():
                        self.assertIn(value, (Logic.ZERO, Logic.ONE), port)

    def test_verdict_counts_over_the_code_space(self):
        counts = {name: 0 for name in VERDICTS}
        for opcode in range(1 << G.OPCODE_BITS):
            outputs = self.evaluate(opcode)
            for name in VERDICTS:
                counts[name] += outputs[name] is Logic.ONE
        self.assertEqual(counts, EXPECTED_COUNTS)
        self.assertEqual(sum(counts.values()), 1 << G.OPCODE_BITS)

    def test_trap_is_exactly_the_privileged_violation(self):
        for opcode in range(1 << G.OPCODE_BITS):
            name = self.names[opcode] if opcode < len(self.names) else None
            for privileged in (0, 1):
                outputs = self.evaluate(opcode, privileged=privileged)
                wanted = name in SUPERVISOR_NAMES and not privileged
                self.assertTrue(self._is(outputs, "trap", wanted),
                                (opcode, name, privileged))
                # trap always implies a supervisor handoff, never a bare trap.
                if outputs["trap"] is Logic.ONE:
                    self.assertIs(outputs["supervisor_request"], Logic.ONE)

    # ── required request set ────────────────────────────────────────────────
    def test_requested_opcodes_are_not_nop_and_not_generic_trap(self):
        requested = sorted(REQUEST_NAMES | PRIVILEGED_STAR,
                           key=lambda name: self.index[name])
        self.assertEqual(len(requested), 29)
        for name in requested:
            for privileged in (0, 1):
                with self.subTest(name=name, privileged=privileged):
                    outputs = self.evaluate(self.index[name],
                                            privileged=privileged)
                    self.assertIs(outputs["external_request"], Logic.ONE)
                    self.assertIs(outputs["ordinary"], Logic.ZERO)
                    self.assertIs(outputs["unsupported"], Logic.ZERO)
                    self.assertIs(outputs["halt"], Logic.ZERO)
                    self.assertIs(outputs["extracode_table"], Logic.ONE)
                    if name in REQUEST_NAMES:
                        self.assertIs(outputs["extracode_request"], Logic.ONE)
                        self.assertIs(outputs["supervisor_request"], Logic.ZERO)
                        self.assertIs(outputs["trap"], Logic.ZERO)
                    else:
                        self.assertIs(outputs["supervisor_request"], Logic.ONE)
                        self.assertIs(outputs["extracode_request"], Logic.ZERO)

    def test_supervisor_policy_for_mod_ext_ij(self):
        for name in SUPERVISOR_NAMES:
            outputs = self.evaluate(self.index[name], privileged=0)
            self.assert_verdict(outputs, "supervisor_request")
            self.assertIs(outputs["external_request"], Logic.ONE)
            self.assertIs(outputs["trap"], Logic.ONE)
            self.assertIs(outputs["extracode_request"], Logic.ZERO)
            self.assertIs(outputs["m14_write"], Logic.ZERO)
            code = 0
            for bit in range(G.CODE_BITS):
                if outputs[f"extracode_code{bit}"] is Logic.ONE:
                    code |= 1 << bit
            self.assertEqual(code,
                             self.index[name] if name.startswith("*") else 0,
                             name)
            outputs = self.evaluate(self.index[name], privileged=1)
            self.assert_verdict(outputs, "supervisor_request")
            self.assertIs(outputs["trap"], Logic.ZERO)
        for name in ("mod", "ext", "ij"):
            self.assertIn(name, SUPERVISOR_NAMES)

    def test_star36_is_branch_owned(self):
        outputs = self.evaluate(self.index["*36"])
        self.assert_verdict(outputs, "ordinary")
        self.assertIs(outputs["extracode_branch"], Logic.ONE)
        self.assertIs(outputs["extracode_request"], Logic.ZERO)
        self.assertIs(outputs["supervisor_request"], Logic.ZERO)
        self.assertIs(outputs["external_request"], Logic.ZERO)
        self.assertIs(outputs["m14_write"], Logic.ZERO)
        self.assertIs(outputs["extracode_table"], Logic.ONE)

    def test_stop_is_the_only_halt(self):
        for name in self.names:
            outputs = self.evaluate(self.index[name])
            self.assertTrue(self._is(outputs, "halt", name == "stop"), name)

    def test_no_other_opcode_requests_or_traps(self):
        ordinary = [name for name in self.names
                    if name not in REQUEST_NAMES | BRANCH_NAMES
                    | SUPERVISOR_NAMES | HALT_NAMES]
        self.assertEqual(len(ordinary), 46)
        for name in ordinary:
            outputs = self.evaluate(self.index[name])
            self.assert_verdict(outputs, "ordinary")
            self.assertIs(outputs["external_request"], Logic.ZERO)
            self.assertIs(outputs["trap"], Logic.ZERO)
            self.assertIs(outputs["m14_write"], Logic.ZERO)

    # ── M14 and code ────────────────────────────────────────────────────────
    def test_m14_effective_address_write(self):
        eff = 0o1357
        for name in self.names:
            outputs = self.evaluate(self.index[name], eff=eff)
            write = name in REQUEST_NAMES
            self.assertTrue(self._is(outputs, "m14_write", write), name)
            value = 0
            for bit in range(G.EFF_BITS):
                self.assertIn(outputs[f"m14{bit}"], (Logic.ZERO, Logic.ONE))
                if outputs[f"m14{bit}"] is Logic.ONE:
                    value |= 1 << bit
            self.assertEqual(value, eff if write else 0, name)

    def test_extracode_code_is_the_project_opcode_index(self):
        for name in self.names:
            outputs = self.evaluate(self.index[name])
            value = 0
            for bit in range(G.CODE_BITS):
                self.assertIn(outputs[f"extracode_code{bit}"],
                              (Logic.ZERO, Logic.ONE))
                if outputs[f"extracode_code{bit}"] is Logic.ONE:
                    value |= 1 << bit
            self.assertEqual(value,
                             self.index[name] if name.startswith("*") else 0,
                             name)
        # The 24 short extracodes carry their octal/C# code unchanged.
        for name in REQUEST_NAMES:
            code = G.opcode_index(name)
            if code < 64:
                self.assertEqual(code, int(name[1:], 8), name)
                self.assertEqual(code, G.csharp_opcode(name), name)
            else:
                self.assertIn(name, {"*20", "*21"}, name)
                self.assertEqual(G.csharp_opcode(name),
                                 0x80 | ((code - 64) << 3), name)

    def test_csharp_opcode_translation_matches_the_enum(self):
        for name, value in CSHARP_VALUES.items():
            self.assertEqual(G.csharp_opcode(name), value, name)
        for name in REQUEST_NAMES:
            code = G.opcode_index(name)
            if code < 64:
                self.assertLessEqual(G.csharp_opcode(name), 0x3F)
            else:
                self.assertIn(G.csharp_opcode(name), (0x80, 0x88))
        self.assertEqual(G.csharp_opcode("*36"), 0xF0)  # Opcode.Op36

    # ── X propagation ───────────────────────────────────────────────────────
    def test_x_on_a_required_opcode_bit_is_ambiguous_not_false(self):
        opcode = self.index["*74"]  # 0o74 == 0b111100; clearing bit 2 gives *70
        inputs = G.inputs_for(opcode)
        inputs["op2"] = Logic.X
        outputs = self.circuit.evaluate(inputs)
        self.assertIs(outputs["extracode_request"], Logic.X)
        self.assertIs(outputs["ordinary"], Logic.X)
        self.assertIs(outputs["m14_write"], Logic.X)

    def test_x_on_eff_is_masked_when_no_write_occurs(self):
        inputs = G.inputs_for(self.index["atx"], eff=0o1234)
        inputs["eff7"] = Logic.X
        outputs = self.circuit.evaluate(inputs)
        self.assertIs(outputs["m14_write"], Logic.ZERO)
        for bit in range(G.EFF_BITS):
            self.assertIs(outputs[f"m14{bit}"], Logic.ZERO)
        self.assertIs(outputs["ordinary"], Logic.ONE)

    def test_x_on_privilege_does_not_create_a_spurious_trap(self):
        inputs = G.inputs_for(self.index["stop"])
        inputs["privileged"] = Logic.X
        outputs = self.circuit.evaluate(inputs)
        self.assertIs(outputs["trap"], Logic.ZERO)
        self.assertIs(outputs["halt"], Logic.ONE)
        inputs = G.inputs_for(self.index["mod"])
        inputs["privileged"] = Logic.X
        outputs = self.circuit.evaluate(inputs)
        self.assertIs(outputs["trap"], Logic.X)
        self.assertIs(outputs["supervisor_request"], Logic.ONE)

    # ── C# / harness oracle ─────────────────────────────────────────────────
    def test_supervisor_vectors_agree_with_the_request_set(self):
        """The project supervisor has a vector for exactly the 26 extracodes."""
        from supervisor_block import extracode_vector

        for name in REQUEST_NAMES:
            self.assertIsInstance(extracode_vector(G.csharp_opcode(name)), int)
        for name in ("*33", "*46", "*47", "*36", "mod", "ext", "ij"):
            with self.assertRaises(ValueError, msg=name):
                extracode_vector(G.csharp_opcode(name))

    def test_harness_oracle_extracode_path(self):
        addr, reg = 0o1234, 3
        eff = (addr + 0o77) & 0x7FFF
        fired = set()
        stars = sorted((n for n in self.names if n.startswith("*")),
                       key=self.index.get)
        for name in stars:
            state = State()
            state.m[reg] = 0o77
            calls = []
            result = CORE.execute_half(
                state, half_word(name, addr, reg),
                lambda address: 0, lambda address, word: None,
                lambda code, address: calls.append((code, address)))
            self.assertEqual(calls, [(name, eff)], name)
            self.assertEqual(state.m[14], eff, name)
            self.assertFalse(result.halted, name)
            fired.add(name)
            outputs = self.evaluate(self.index[name])
            if name in REQUEST_NAMES:
                self.assertIs(outputs["extracode_request"], Logic.ONE)
                self.assertIs(outputs["m14_write"], Logic.ONE)
            else:
                # Deliberate, documented divergences from the harness shortcut.
                self.assertIs(outputs["extracode_request"], Logic.ZERO)
                if name == "*36":
                    self.assertIs(outputs["extracode_branch"], Logic.ONE)
                else:
                    self.assertIn(name, PRIVILEGED_STAR)
                    self.assertIs(outputs["supervisor_request"], Logic.ONE)
        self.assertEqual(len(fired), 30)
        self.assertEqual(fired - set(REQUEST_NAMES),
                         {"*36", *PRIVILEGED_STAR})

    def test_harness_oracle_halt_path(self):
        for name in sorted(HALT_NAMES | {"mod", "ext", "ij"}):
            state = State()
            state.m[3] = 0o77
            calls = []
            result = CORE.execute_half(
                state, half_word(name, 0o1234, 3),
                lambda address: 0, lambda address, word: None,
                lambda code, address: calls.append((code, address)))
            self.assertEqual(calls, [], name)
            self.assertTrue(result.halted, name)
            outputs = self.evaluate(self.index[name])
            if name == "stop":
                self.assertIs(outputs["halt"], Logic.ONE)
            else:
                self.assertIs(outputs["supervisor_request"], Logic.ONE)
                self.assertIs(outputs["trap"], Logic.ONE)

    # ── structure, resources, no executor on the evaluated path ─────────────
    def test_inputs_outputs_and_export(self):
        self.assertEqual(set(self.circuit.inputs),
                         {f"op{bit}" for bit in range(G.OPCODE_BITS)}
                         | {f"eff{bit}" for bit in range(G.EFF_BITS)}
                         | {"privileged"})
        self.assertEqual(len(self.circuit.inputs), 23)
        expected_outputs = {
            "valid", "unsupported", "ordinary", "extracode_request",
            "supervisor_request", "external_request", "halt", "trap",
            "extracode_branch", "extracode_table", "m14_write",
        }
        expected_outputs |= {f"m14{bit}" for bit in range(G.EFF_BITS)}
        expected_outputs |= {f"extracode_code{bit}" for bit in range(G.CODE_BITS)}
        self.assertEqual(set(self.circuit.outputs), expected_outputs)
        exported = self.circuit.export()
        self.assertEqual(exported["schema"], "besm6-nand-netlist-v1")
        self.assertEqual(len(exported["gates"]), self.resources["nand_gates"])
        self.assertTrue(all(gate["type"] == "NAND2" for gate in exported["gates"]))

    def test_resources_are_real_nand_sections(self):
        gates = self.resources["nand_gates"]
        packages = self.resources["quad_nand_packages"]
        self.assertGreater(gates, 500)
        self.assertEqual(packages, (gates + 3) // 4)
        self.assertEqual(self.resources["unused_nand_sections"],
                         packages * 4 - gates)
        self.assertGreater(self.resources["max_logic_depth"], 0)
        self.assertEqual(len(self.circuit.gates), gates)

    def test_no_executor_or_host_service_on_the_evaluated_path(self):
        import ast

        source = (SIM / "chips" / "gate_extracode_control.py").read_text(
            encoding="utf-8")
        modules = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                modules.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules.add(node.module)
        self.assertEqual(modules, {"__future__", "argparse", "json",
                                   "pathlib", "sys", "decoder", "netlist"})
        # Evaluation only consumes raw levels; it cannot call an executor.
        outputs = self.evaluate(self.index["*74"])
        self.assertIs(outputs["extracode_request"], Logic.ONE)
        self.assertIs(outputs["trap"], Logic.ZERO)


if __name__ == "__main__":
    unittest.main()
