"""Explicit zero-delay NAND circuits for BESM-6 building blocks.

Source contract: MICROCIRCUITS-AND-PRIMITIVES.md. No device timing, physical
pin numbers or certified Soviet-chip electrical properties are inferred.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from enum import Enum
import json
from pathlib import Path

# Functional quad-NAND package assumption for every count in this module.
# The KR1554LA3 twin is provisional (chip_specs/kr1554la3.json): four sections
# are used for counting only, with no pinout or delay claim.
FUNCTIONAL_PART = "KR1554LA3"
FUNCTIONAL_SECTIONS = 4


class Logic(Enum):
    ZERO = 0
    ONE = 1
    X = "X"
    Z = "Z"

    def __bool__(self):
        raise TypeError("Use explicit four-state logic, not Python truthiness")


def logic(value) -> Logic:
    if isinstance(value, Logic):
        return value
    if type(value) in (int, bool) and value in (0, 1):
        return Logic.ONE if value == 1 else Logic.ZERO
    if type(value) is str and value in ("0", "1", "X", "Z"):
        return {"0": Logic.ZERO, "1": Logic.ONE, "X": Logic.X, "Z": Logic.Z}[value]
    raise ValueError(f"Invalid logic level: {value!r}")


def nand_level(a, b) -> Logic:
    a, b = logic(a), logic(b)
    if a is Logic.ZERO or b is Logic.ZERO:
        return Logic.ONE
    if a is Logic.ONE and b is Logic.ONE:
        return Logic.ZERO
    return Logic.X


@dataclass(frozen=True)
class BusResolution:
    value: Logic
    active_drivers: int
    multiple_drivers: bool
    conflicting_levels: bool


def resolve_bus(drivers) -> BusResolution:
    active = [level for raw in drivers if (level := logic(raw)) is not Logic.Z]
    conflicting = Logic.ZERO in active and Logic.ONE in active
    if not active:
        value = Logic.Z
    elif conflicting or Logic.X in active:
        value = Logic.X
    else:
        value = active[0]
    return BusResolution(value, len(active), len(active) > 1, conflicting)


@dataclass(frozen=True)
class Wire:
    index: int
    owner: object


@dataclass(frozen=True)
class NandGate:
    a: Wire
    b: Wire
    y: Wire


class Circuit:
    """Acyclic single-driver netlist, built from actual connected NAND nodes.

    Gates can only read existing wires. Thus a combinational feedback loop or
    multiple assignment cannot be introduced through the construction API.
    """
    def __init__(self, name: str):
        self.name = name
        self._owner = object()
        self._names = []
        self.inputs = {}
        self.outputs = {}
        self.gates = []
        self.zero = self._wire("$zero")
        self.one = self._wire("$one")

    def _wire(self, name):
        wire = Wire(len(self._names), self._owner)
        self._names.append(name)
        return wire

    def _check(self, wire):
        if not isinstance(wire, Wire) or wire.owner is not self._owner:
            raise ValueError("Wire belongs to a different circuit")
        if not 0 <= wire.index < len(self._names):
            raise ValueError("Wire is not defined")

    def input(self, name):
        if not isinstance(name, str) or not name or name.startswith("$") or name in self.inputs:
            raise ValueError(f"Invalid/duplicate input: {name!r}")
        wire = self._wire(name)
        self.inputs[name] = wire
        return wire

    def input_bus(self, name, width):
        if type(width) is not int or width < 1:
            raise ValueError("Bus width must be positive")
        return tuple(self.input(f"{name}{i}") for i in range(width))

    def nand(self, a, b):
        self._check(a)
        self._check(b)
        y = self._wire(f"$n{len(self.gates)}")
        self.gates.append(NandGate(a, b, y))
        return y

    def output(self, name, wire):
        self._check(wire)
        if not isinstance(name, str) or not name or name in self.outputs:
            raise ValueError(f"Invalid/duplicate output: {name!r}")
        self.outputs[name] = wire

    def output_bus(self, name, wires):
        for i, wire in enumerate(wires):
            self.output(f"{name}{i}", wire)

    def evaluate(self, inputs):
        if set(inputs) != set(self.inputs):
            missing = sorted(set(self.inputs) - set(inputs))
            extra = sorted(set(inputs) - set(self.inputs))
            raise ValueError(f"Input mismatch: missing={missing}, extra={extra}")
        values = [Logic.X] * len(self._names)
        values[self.zero.index], values[self.one.index] = Logic.ZERO, Logic.ONE
        for name, wire in self.inputs.items():
            values[wire.index] = logic(inputs[name])
        for gate in self.gates:
            values[gate.y.index] = nand_level(values[gate.a.index], values[gate.b.index])
        return {name: values[wire.index] for name, wire in self.outputs.items()}

    def resources(self):
        loads = [0] * len(self._names)
        depth = [0] * len(self._names)
        for gate in self.gates:
            # Two tied NAND inputs are two physical input loads, not one.
            loads[gate.a.index] += 1
            loads[gate.b.index] += 1
            depth[gate.y.index] = max(depth[gate.a.index], depth[gate.b.index]) + 1
        count = len(self.gates)
        packages = (count + FUNCTIONAL_SECTIONS - 1) // FUNCTIONAL_SECTIONS
        return {
            "nand_gates": count,
            "quad_nand_packages": packages,
            "unused_nand_sections": packages * FUNCTIONAL_SECTIONS - count,
            "max_logic_depth": max((depth[w.index] for w in self.outputs.values()), default=0),
            "max_internal_input_loads": max(loads, default=0),
            "loads": {name: loads[i] for i, name in enumerate(self._names)},
            "scope": "functional four-NAND package allocation, not electrically qualified BOM",
        }

    def export(self):
        def name(wire):
            return self._names[wire.index]
        return {
            "schema": "besm6-nand-netlist-v1", "name": self.name,
            "timing": "zero-delay-topological", "physical_pinout_verified": False,
            "constants": {name(self.zero): 0, name(self.one): 1},
            "inputs": {port: name(wire) for port, wire in self.inputs.items()},
            "outputs": {port: name(wire) for port, wire in self.outputs.items()},
            "gates": [{"id": f"G{i}", "type": "NAND2", "a": name(g.a),
                       "b": name(g.b), "y": name(g.y),
                       "package": f"U{i // FUNCTIONAL_SECTIONS + 1}",
                       "section": i % FUNCTIONAL_SECTIONS + 1}
                      for i, g in enumerate(self.gates)],
            "resources": self.resources(),
            "unmodelled": ["gate delays", "fan-out limits", "output loads", "power",
                           "routing", "unused section tie-offs", "electrical pinout"],
        }


def not1(c, a):
    return c.nand(a, a)


def and2(c, a, b):
    return not1(c, c.nand(a, b))


def or2(c, a, b):
    return c.nand(not1(c, a), not1(c, b))


def xor2(c, a, b):
    common = c.nand(a, b)
    return c.nand(c.nand(a, common), c.nand(b, common))


def mux2(c, select, a, b, select_bar=None):
    if select_bar is None:
        select_bar = not1(c, select)
    return c.nand(c.nand(a, select_bar), c.nand(b, select))


def full_adder(c, a, b, carry):
    ab = c.nand(a, b)
    axb = c.nand(c.nand(a, ab), c.nand(b, ab))
    ac = c.nand(axb, carry)
    result = c.nand(c.nand(axb, ac), c.nand(carry, ac))
    return result, c.nand(ab, ac)


def adder(c, a, b, carry=None):
    if len(a) != len(b) or not a:
        raise ValueError("Adder buses must have equal positive width")
    if carry is None:
        carry = c.zero
    result = []
    for av, bv in zip(a, b):
        bit, carry = full_adder(c, av, bv, carry)
        result.append(bit)
    return tuple(result), carry


def xor_reduce(c, wires):
    current = list(wires)
    if not current:
        return c.zero
    while len(current) > 1:
        following = [xor2(c, current[i], current[i + 1]) for i in range(0, len(current) - 1, 2)]
        if len(current) % 2:
            following.append(current[-1])
        current = following
    c._check(current[0])
    return current[0]


def build_adder(width):
    c = Circuit(f"adder{width}")
    a, b = c.input_bus("a", width), c.input_bus("b", width)
    result, carry = adder(c, a, b, c.input("cin"))
    c.output_bus("sum", result)
    c.output("cout", carry)
    return c


def build_control_former():
    c = Circuit("besm6-control-former")
    data = c.input_bus("d", 48)
    invert_left, invert_right = c.input("invert_left"), c.input("invert_right")
    left = xor2(c, xor_reduce(c, data[24:]), invert_left)
    right = not1(c, xor2(c, xor_reduce(c, data[:24]), invert_right))
    c.output("left", left)
    c.output("right", right)
    return c


def build_control_checker():
    c = Circuit("besm6-control-checker")
    raw = c.input_bus("r", 50)
    left = xor_reduce(c, (*raw[24:48], raw[49]))
    right = xor_reduce(c, (*raw[:24], raw[48]))
    c.output("left_instruction_ok", not1(c, left))
    c.output("right_instruction_ok", right)
    c.output("operand_ok", xor2(c, left, right))
    return c


def bus_inputs(prefix, width, value):
    if type(value) is not int or not 0 <= value < (1 << width):
        raise ValueError("Value does not fit input bus")
    return {f"{prefix}{i}": (value >> i) & 1 for i in range(width)}


def bus_value(outputs, prefix, width):
    value = 0
    for i in range(width):
        level = outputs[f"{prefix}{i}"]
        if level not in (Logic.ZERO, Logic.ONE):
            raise ValueError("Output contains unknown/high-impedance state")
        if level is Logic.ONE:
            value |= 1 << i
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--primitive", choices=("adder15", "adder48", "adder52", "control-former", "control-checker"),
                        default="control-checker")
    parser.add_argument("--output", type=Path, help="write a new JSON netlist")
    args = parser.parse_args()
    if args.primitive.startswith("adder"):
        circuit = build_adder(int(args.primitive[5:]))
    elif args.primitive == "control-former":
        circuit = build_control_former()
    else:
        circuit = build_control_checker()
    text = json.dumps(circuit.export(), indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(text + "\n")
    summary = {name: value for name, value in circuit.resources().items() if name != "loads"}
    print(json.dumps({"name": circuit.name, **summary}, indent=2))


if __name__ == "__main__":
    main()
