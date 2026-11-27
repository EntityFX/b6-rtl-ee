"""Arithmetic block: 52-bit transaction over a configurable narrow datapath.

The arithmetic primitives are the gate-level experiments from
candidate_models.FoldedALU52. Flags here are raw block flags; BESM mantissa/
exponent flags require the separate floating-arithmetic block.

In addition to the folded behavioural datapath, the block exposes an explicit
zero-delay NAND netlist (`build_alu_circuit`) for the full 52-bit adder.  The
folded datapath remains the reference/fast path and is untouched.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from candidate_models import FoldedALU52  # noqa: E402
from netlist import Circuit, adder, bus_inputs, bus_value, Logic  # noqa: E402
from vcore import ADD, SUB, REVSUB, PASS_A, PASS_B, AND, OR, XOR  # noqa: E402

MASK52 = (1 << 52) - 1
OPS = {ADD, SUB, REVSUB, PASS_A, PASS_B, AND, OR, XOR}
ALU_WIDTH = 52


def build_alu_circuit(width=ALU_WIDTH):
    """Build an explicit ripple-carry NAND adder/subtractor.

    The circuit is exactly the generic ``netlist.adder`` over ``width`` bits,
    with an exposed ``carry_in``.  Subtraction is *not* a separate structure:
    the caller complements B (or A for reverse subtraction) and asserts
    ``carry_in=1``, which is what the gate_sub/gate_revsub helpers do.
    """
    if type(width) is not int or width < 1:
        raise ValueError("Adder width must be positive")
    circuit = Circuit(f"alu{width}")
    a = circuit.input_bus(f"a{width}", width)
    b = circuit.input_bus(f"b{width}", width)
    carry_in = circuit.input("carry_in")
    total, carry_out = adder(circuit, a, b, carry_in)
    circuit.output_bus(f"sum{width}", total)
    circuit.output("carry_out", carry_out)
    return circuit


@dataclass(frozen=True)
class AluResult:
    value: int
    carry: int
    zero: bool
    negative: bool
    cycles: int
    op: int


class AluBlock:
    def __init__(self, width=4):
        self.width = width
        self.datapath = FoldedALU52(width)
        self.completed = 0
        self._circuit = None

    @property
    def busy(self):
        return self.datapath.busy

    # ── explicit NAND circuit ───────────────────────────────────────────────
    @property
    def circuit(self):
        """Lazily built 52-bit NAND adder, independent of the folded width."""
        if self._circuit is None:
            self._circuit = build_alu_circuit(ALU_WIDTH)
        return self._circuit

    @property
    def packages(self):
        """Count of quad 2NAND packages implied by the explicit netlist."""
        return self.resources()["quad_nand_packages"]

    def resources(self):
        """Gate/package/depth resources of the explicit 52-bit circuit."""
        return self.circuit.resources()

    def _eval_circuit(self, a, b, carry_in):
        inputs = {}
        inputs.update(bus_inputs(f"a{ALU_WIDTH}", ALU_WIDTH, a))
        inputs.update(bus_inputs(f"b{ALU_WIDTH}", ALU_WIDTH, b))
        inputs["carry_in"] = carry_in
        outputs = self.circuit.evaluate(inputs)
        value = bus_value(outputs, f"sum{ALU_WIDTH}", ALU_WIDTH)
        carry = int(outputs["carry_out"] is Logic.ONE)
        return value, carry

    def gate_add(self, a, b, carry=0):
        """Evaluate the explicit 52-bit NAND adder on integer operands."""
        if carry not in (0, 1):
            raise ValueError("carry must be 0 or 1")
        return self._eval_circuit(a & MASK52, b & MASK52, int(carry))

    def gate_sub(self, a, b):
        """a - b as a + ~b + 1: B complement plus carry_in=1, no subtractor."""
        return self.gate_add(a, (~b) & MASK52, 1)

    def gate_revsub(self, a, b):
        """b - a through the same complement/carry path (REVSUB)."""
        return self.gate_add(b, (~a) & MASK52, 1)

    def verify(self, vectors=32):
        """Cross-check the explicit netlist against FoldedALU52.

        Covers edges and pseudorandom 52-bit operands for ADD, SUB and REVSUB.
        ``verified`` is only returned after every assertion has passed; the
        vector/operation counts are reported separately from that claim.
        """
        if type(vectors) is not int or vectors < 0:
            raise ValueError("vectors must be a non-negative integer")
        rng = random.Random(1989)
        edges = [
            (0, 0), (0, MASK52), (MASK52, 0), (MASK52, 1), (1, MASK52),
            (MASK52, MASK52), (1 << 51, 0), (0, 1 << 51),
            (1 << 51, 1 << 51), ((1 << 51) - 1, 1),
        ]
        pairs = edges + [(rng.getrandbits(ALU_WIDTH), rng.getrandbits(ALU_WIDTH))
                         for _ in range(vectors)]
        reference = FoldedALU52(ALU_WIDTH)
        checked = 0
        for a, b in pairs:
            value, carry = self.gate_add(a, b)
            expected = reference.compute(a, b, ADD)
            assert value == expected and carry == reference.carry, (ADD, a, b)
            checked += 1

            value, carry = self.gate_sub(a, b)
            expected = reference.compute(a, b, SUB)
            assert value == expected and carry == reference.carry, (SUB, a, b)
            checked += 1

            value, carry = self.gate_revsub(a, b)
            expected = reference.compute(a, b, REVSUB)
            assert value == expected and carry == reference.carry, (REVSUB, a, b)
            checked += 1

        resources = self.resources()
        return {
            "width": ALU_WIDTH,
            "vectors": len(pairs),
            "operations_checked": checked,
            "nand_gates": resources["nand_gates"],
            "quad_nand_packages": resources["quad_nand_packages"],
            "max_logic_depth": resources["max_logic_depth"],
            "all_52_bits": True,
            "timing": "zero-delay-topological",
            "verified": True,
        }

    # ── folded reference/fast path (behaviour unchanged) ────────────────────
    def compute(self, a, b, op):
        if op not in OPS:
            raise ValueError("Unknown ALU operation")
        value = self.datapath.compute(a, b, op)
        self.completed += 1
        return AluResult(value & MASK52, self.datapath.carry,
                         value == 0, bool(value & (1 << 51)),
                         self.datapath.cycles, op)

    def start(self, a, b, op):
        if op not in OPS:
            raise ValueError("Unknown ALU operation")
        self.datapath.start(a, b, op)

    def tick(self):
        if not self.datapath.busy:
            return None
        if self.datapath.tick():
            self.completed += 1
            value = self.datapath.result
            return AluResult(value & MASK52, self.datapath.carry,
                             value == 0, bool(value & (1 << 51)),
                             self.datapath.cycles, self.datapath.op)
        return None
