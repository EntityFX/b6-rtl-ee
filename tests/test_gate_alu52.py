"""Standalone 52-bit ALU gate slice: structure, oracle, edges, handshake, trace.

The slice is NOT integrated into the v2 CPU runner and is not an electrically
qualified design.  All state lives in the 165 DFF records; arithmetic is
compared with the independent ``AluBlock`` NAND oracle, logical operations with
a separate Python function.  Raw flags only: no mantissa/exponent semantics.
"""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import cpu_internal_netlist as CIN  # noqa: E402
import gate_alu52 as GA  # noqa: E402
from alu_block import AluBlock, build_alu_circuit  # noqa: E402
from netlist import Logic  # noqa: E402
from vcore import ADD, AND, OR, PASS_A, PASS_B, REVSUB, SUB, XOR  # noqa: E402

TRACE_SHA256 = (
    "41f1bf8f73b8eb0ef5b3e94c02d8ef5336354b6cca5b9457319e4662a240d362"
)
STEPS = 72  # at least 64 differential steps
TRACE_STEPS = 20
A_OFFSET = 0
B_OFFSET = 52
R_OFFSET = 104
OP_OFFSET = 156
FLAG_OFFSET = 159

LOW_HALF = (1 << 26) - 1
HIGH_HALF = LOW_HALF << 26


def _bits_int(levels, offset=0, count=52):
    value = 0
    for index, level in enumerate(levels[offset:offset + count]):
        if level == Logic.ONE:
            value |= 1 << index
        elif level != Logic.ZERO:
            raise AssertionError(f"Unexpected level at {offset + index}: {level!r}")
    return value


def _logic_op(op, a, b):
    """Independent Python reference for non-arithmetic ALU codes."""
    return {
        PASS_A: lambda: a,
        PASS_B: lambda: b,
        AND: lambda: a & b,
        OR: lambda: a | b,
        XOR: lambda: a ^ b,
    }[op]()


def _expected(op, a, b, carry_in, oracle):
    if op == ADD:
        return oracle.gate_add(a, b, carry_in)
    if op == SUB:
        return oracle.gate_sub(a, b)
    if op == REVSUB:
        return oracle.gate_revsub(a, b)
    return _logic_op(op, a, b), 0


def _forced_state(a, b):
    """DFF levels with the given A/B already captured; rest held at zero."""
    levels = []
    for value in (a, b, 0):
        levels.extend(Logic.ONE if (value >> bit) & 1 else Logic.ZERO
                      for bit in range(52))
    levels.extend(Logic.ZERO for _ in range(3 + len(GA.FLAG_NAMES)))
    assert len(levels) == GA.DFF_COUNT
    return tuple(levels)


def _forced_inputs(a, b, op, carry_in=0, clear=0, start=1):
    inputs = {}
    for bit in range(52):
        inputs[f"io.a{bit}"] = Logic.ONE if (a >> bit) & 1 else Logic.ZERO
        inputs[f"io.b{bit}"] = Logic.ONE if (b >> bit) & 1 else Logic.ZERO
    for bit in range(3):
        inputs[f"io.op{bit}"] = Logic.ONE if (op >> bit) & 1 else Logic.ZERO
    inputs["io.carry_in"] = Logic.ONE if carry_in else Logic.ZERO
    inputs["io.load"] = Logic.ONE
    inputs["io.clear"] = Logic.ONE if clear else Logic.ZERO
    inputs["io.start"] = Logic.ONE if start else Logic.ZERO
    return inputs


class GateAlu52Tests(unittest.TestCase):
    @staticmethod
    def _level_int(level):
        if level == Logic.ONE:
            return 1
        if level == Logic.ZERO:
            return 0
        raise AssertionError(f"Unexpected logic level: {level!r}")

    def test_slice_structure_is_explicit(self):
        spec = GA.build_alu52_slice()
        self.assertEqual(spec.kind, "alu52")
        self.assertEqual(GA.SLICE_KIND, "alu52")
        self.assertEqual(GA.SLICE_WIDTH, 52)
        self.assertEqual(spec.width, 165)
        self.assertEqual(GA.DFF_COUNT, 165)
        self.assertEqual(GA.FLAG_COUNT, 6)
        self.assertEqual(GA.OP_BITS, 3)
        self.assertEqual(GA.FLAG_NAMES,
                         ("carry", "zero", "negative", "busy", "ready",
                          "unsupported"))
        self.assertEqual(len(spec.dff), 165)
        self.assertEqual([name for name, _ in spec.circuits],
                         ["operand", "alu", "control", "io"])

        circuits = spec.circuit_map()
        base = build_alu_circuit(52)
        self.assertEqual(GA.ALU_CORE_GATE_COUNT, len(base.gates))
        # Wire objects belong to different Circuit instances, so compare the
        # first 468 gates by their topology indices inside each circuit.
        topology = lambda gate: (gate.a.index, gate.b.index, gate.y.index)
        self.assertEqual(
            [topology(gate) for gate in
             circuits["alu"].gates[:len(base.gates)]],
            [topology(gate) for gate in base.gates],
        )
        self.assertGreater(len(circuits["operand"].gates), 0)
        self.assertGreater(len(circuits["alu"].gates), len(base.gates))
        self.assertGreater(len(circuits["control"].gates), 0)
        self.assertEqual(circuits["io"].gates, [])

        links = {kind: 0 for kind in ("pre", "mid", "post")}
        for kind, _, _ in spec.links:
            links[kind] += 1
        self.assertEqual(links, {"pre": 116, "mid": 105, "post": 165})
        self.assertEqual(len(spec.links), 386)

        expected_external = (
            [f"io.a{bit}" for bit in range(52)]
            + [f"io.b{bit}" for bit in range(52)]
            + [f"io.op{bit}" for bit in range(3)]
            + ["io.carry_in", "io.load", "io.clear", "io.start"]
        )
        self.assertEqual(list(spec.external_inputs), expected_external)
        self.assertEqual(len(spec.external_inputs), 111)
        self.assertEqual(set(GA.alu52_inputs(0)), set(expected_external))

        names = [record["name"] for record in spec.dff]
        self.assertEqual(len(set(names)), 165)
        self.assertEqual(names[0], "a0")
        self.assertEqual(names[51], "a51")
        self.assertEqual(names[52], "b0")
        self.assertEqual(names[103], "b51")
        self.assertEqual(names[104], "r0")
        self.assertEqual(names[155], "r51")
        self.assertEqual(names[156:159], ["op0", "op1", "op2"])
        self.assertEqual(names[159:], [f"flag_{flag}"
                                       for flag in GA.FLAG_NAMES])
        self.assertEqual(GA.alu52_initial_state(spec), (Logic.ZERO,) * 165)

        for record in spec.dff:
            self.assertEqual(record["load"], "control.load_data")
            self.assertEqual(record["hold"], "io.$zero")
            self.assertEqual(record["clear"], "io.clear")
            self.assertEqual(record["initial"], 0)
            self.assertNotIn(".", record["q"])

        # Exporter-style single-driver rule: only circuit inputs and DFF D
        # wires may be link targets, and each D wire has exactly one driver.
        d_wires = {record["d"] for record in spec.dff}
        input_ports = {
            f"{name}.{port}" for name, circuit in spec.circuits
            for port in circuit.inputs
        }
        targets = [target for _, _, target in spec.links]
        self.assertEqual(len(targets), len(set(targets)))
        self.assertTrue(set(targets) <= d_wires | input_ports)
        for record in spec.dff:
            self.assertEqual(targets.count(record["d"]), 1)
        for name, circuit in spec.circuits:
            input_wires = set(circuit.inputs.values())
            for port, wire in circuit.outputs.items():
                endpoint = f"{name}.{port}"
                if endpoint in targets:
                    self.assertIn(
                        wire, input_wires,
                        f"gate output used as link target: {endpoint}",
                    )

    def test_composite_operand_mux_selects_all_words_and_propagates_x(self):
        """Direct NAND truth table for the fused 8:1 composite B mux."""
        circuit = GA.build_composite_operand_circuit()
        self.assertEqual(circuit.name, "alu52-composite-operand")
        mask50 = (1 << 50) - 1
        words = [((word + 1) * 0x010101010101) & mask50 for word in range(8)]
        self.assertEqual(len(set(words)), 8)

        def evaluate(select, override=None):
            levels = {bit: Logic.ONE if (select >> bit) & 1 else Logic.ZERO
                      for bit in range(3)}
            if override is not None:
                levels.update(override)
            inputs = {f"sel{bit}": levels[bit] for bit in range(3)}
            for word in range(8):
                for bit in range(50):
                    inputs[f"w{word}{bit}"] = (
                        Logic.ONE if (words[word] >> bit) & 1 else Logic.ZERO)
            for bit in range(52):
                inputs[f"a{bit}"] = Logic.ZERO
            for bit in range(3):
                inputs[f"op{bit}"] = (
                    Logic.ONE if bit == PASS_B else Logic.ZERO)
            inputs["carry_in"] = Logic.ZERO
            return circuit.evaluate(inputs)

        for select in range(8):
            output = evaluate(select)
            for bit in range(52):
                expected = ((Logic.ONE if (words[select] >> bit) & 1
                             else Logic.ZERO) if bit < 50 else Logic.ZERO)
                self.assertEqual(output[f"b{bit}"], expected)
                self.assertEqual(output[f"alu_b{bit}"], expected)

        # An unknown select bit with differing data must produce X, never a
        # silently chosen default word.
        output = evaluate(0, override={0: Logic.X})
        self.assertEqual(output["b0"], Logic.X)
        self.assertEqual(output["alu_b0"], Logic.X)

    def test_seventy_two_steps_match_arithmetic_and_logical_oracles(self):
        spec = GA.build_alu52_slice()
        oracle = AluBlock()
        q = None
        for step in range(STEPS):
            inputs = GA.alu52_inputs(step)
            op = sum(_logic_op_bit(inputs, bit) << bit for bit in range(3))
            carry_in = self._level_int(inputs["io.carry_in"])
            self.assertEqual(self._level_int(inputs["io.load"]), 1)
            self.assertEqual(self._level_int(inputs["io.clear"]), 0)

            old_a = _bits_int(q, A_OFFSET) if q is not None else 0
            old_b = _bits_int(q, B_OFFSET) if q is not None else 0
            value, carry = _expected(op, old_a, old_b, carry_in, oracle)

            q = GA.alu52_reference(spec, inputs, q)
            self.assertEqual(len(q), 165)
            self.assertEqual(_bits_int(q, R_OFFSET), value,
                             f"step {step} op {op} result")
            self.assertEqual(
                self._level_int(q[FLAG_OFFSET]), carry,
                f"step {step} op {op} carry",
            )
            self.assertEqual(
                self._level_int(q[FLAG_OFFSET + 1]), int(value == 0),
                f"step {step} op {op} zero",
            )
            self.assertEqual(
                self._level_int(q[FLAG_OFFSET + 2]), (value >> 51) & 1,
                f"step {step} op {op} negative",
            )
            self.assertEqual(q[FLAG_OFFSET + 3], inputs["io.start"],
                             f"step {step} busy")
            self.assertEqual(
                q[FLAG_OFFSET + 4],
                Logic.ZERO if inputs["io.start"] == Logic.ONE else Logic.ONE,
                f"step {step} ready",
            )
            self.assertEqual(q[FLAG_OFFSET + 5], Logic.ZERO,
                             f"step {step} unsupported")

            for bit in range(52):
                self.assertEqual(q[A_OFFSET + bit], inputs[f"io.a{bit}"],
                                 f"step {step} A latch bit {bit}")
                self.assertEqual(q[B_OFFSET + bit], inputs[f"io.b{bit}"],
                                 f"step {step} B latch bit {bit}")
            for bit in range(3):
                self.assertEqual(q[OP_OFFSET + bit], inputs[f"io.op{bit}"],
                                 f"step {step} op latch bit {bit}")

    def test_boundary_vectors_include_carry_across_bit_51_and_both_halves(self):
        spec = GA.build_alu52_slice()
        oracle = AluBlock()
        vectors = (
            (0, 0, ADD, 0),
            (0, 0, ADD, 1),
            (GA.MASK52, 0, ADD, 1),
            (0, GA.MASK52, ADD, 0),
            (1 << 51, 1 << 51, ADD, 0),                    # carry out of 51
            ((1 << 51) - 1, 1, ADD, 0),                    # carry into 51
            (GA.MASK52, 1, ADD, 0),                        # word-wide carry
            (LOW_HALF, 0, ADD, 0),                         # low half only
            (0, LOW_HALF, ADD, 0),
            (HIGH_HALF, 1 << 51, ADD, 0),                  # high half only
            (LOW_HALF, HIGH_HALF, ADD, 0),                 # both halves
            (1, 0, SUB, 0),
            (0, 1, SUB, 0),
            (GA.MASK52, 0, SUB, 0),
            (1 << 51, 1, REVSUB, 0),
            (GA.MASK52, GA.MASK52, XOR, 0),
            (LOW_HALF, LOW_HALF, AND, 0),
            (HIGH_HALF, LOW_HALF, OR, 0),
            (HIGH_HALF | 1, LOW_HALF | 1, PASS_A, 0),
            (HIGH_HALF | 1, LOW_HALF | 1, PASS_B, 0),
        )
        for a, b, op, carry_in in vectors:
            with self.subTest(a=a, b=b, op=op, carry_in=carry_in):
                state = _forced_state(a, b)
                inputs = _forced_inputs(a, b, op, carry_in)
                value, carry = _expected(op, a, b, carry_in, oracle)
                q = GA.alu52_reference(spec, inputs, state)
                self.assertEqual(_bits_int(q, R_OFFSET), value)
                self.assertEqual(self._level_int(q[FLAG_OFFSET]), carry)
                self.assertEqual(self._level_int(q[FLAG_OFFSET + 1]),
                                 int(value == 0))
                self.assertEqual(self._level_int(q[FLAG_OFFSET + 2]),
                                 (value >> 51) & 1)

    def test_unsupported_code_is_diagnosed_and_clear_has_priority(self):
        spec = GA.build_alu52_slice()
        q = None
        for step in range(3):
            q = GA.alu52_reference(spec, GA.alu52_inputs(step), q)
        self.assertTrue(any(level == Logic.ONE for level in q))

        # An undefined logic level on the op bus is not silently accepted:
        # the one-hot decoder finds no valid code, unsupported is X (not 0)
        # and the gated capture propagates X into the result latch.
        inputs = dict(GA.alu52_inputs(3))
        inputs["io.op0"] = Logic.X
        rejected = GA.alu52_reference(spec, inputs, q)
        self.assertEqual(rejected[FLAG_OFFSET + 5], Logic.X)
        self.assertEqual(rejected[R_OFFSET:R_OFFSET + 52], (Logic.X,) * 52)

        # Clear wins over load, data, start and even an undefined op code.
        cleared_inputs = dict(inputs)
        cleared_inputs["io.clear"] = Logic.ONE
        for bit in range(52):
            cleared_inputs[f"io.a{bit}"] = Logic.ONE
            cleared_inputs[f"io.b{bit}"] = Logic.ONE
        cleared = GA.alu52_reference(spec, cleared_inputs, q)
        self.assertEqual(cleared, (Logic.ZERO,) * GA.DFF_COUNT)

        # All 8 defined 3-bit codes must leave unsupported at zero.
        for code in range(8):
            valid = _forced_inputs(0, 0, code)
            state = GA.alu52_reference(spec, valid,
                                       (Logic.ZERO,) * GA.DFF_COUNT)
            self.assertEqual(state[FLAG_OFFSET + 5], Logic.ZERO,
                             f"code {code}")

    def test_twenty_step_state_hash_is_reproducible(self):
        spec = GA.build_alu52_slice()
        q = None
        hashes = []
        for step in range(TRACE_STEPS):
            q = GA.alu52_reference(spec, GA.alu52_inputs(step), q)
            hashes.append(CIN.state_hash(q))
        digest = hashes[-1]
        print(f"\nalu52 20-step state hash: {digest}")
        self.assertEqual(len(hashes), TRACE_STEPS)
        self.assertTrue(all(len(value) == 64 for value in hashes))
        self.assertEqual(digest, TRACE_SHA256)
        self.assertEqual(len(set(hashes)), TRACE_STEPS)

        repeat = None
        repeated = []
        for step in range(TRACE_STEPS):
            repeat = GA.alu52_reference(
                spec, GA.alu52_inputs(step), repeat)
            repeated.append(CIN.state_hash(repeat))
        self.assertEqual(hashes, repeated)


def _logic_op_bit(inputs, bit):
    return 1 if inputs[f"io.op{bit}"] == Logic.ONE else 0


if __name__ == "__main__":
    unittest.main()
