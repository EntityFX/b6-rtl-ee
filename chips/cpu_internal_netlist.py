"""Gate-level CPU-internal slice used by the C# sequential gate runner.

This module builds an explicit, acyclic NAND datapath with explicit DFF
capture and explicit inter-block links: an adder feeds a load/hold/clear
register, and the register output feeds both the adder and the next state.

It is a *slice*, not a complete CPU: no instruction decode, memory, I/O or
guest boot.  All storage is in DFF records; the NAND graph itself has no
combinational feedback.  Timing stays ``unknown`` and nothing here is claimed
as an electrically qualified or verified machine.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from netlist import Circuit, Logic, logic  # noqa: E402
from sequential import build_register_circuit  # noqa: E402

SCHEMA = "besm6-cpu-internal-slice-v1"


@dataclass(frozen=True)
class SliceSpec:
    width: int
    circuits: tuple  # (id, Circuit)
    links: tuple     # (kind, source, target)
    dff: tuple       # dicts with name/d/q/load/hold/clear/initial
    external_inputs: tuple

    def circuit_map(self):
        return dict(self.circuits)


def build_slice(width: int = 4) -> SliceSpec:
    """Build adder -> register -> DFF with explicit links between the blocks."""
    if type(width) is not int or not 1 <= width <= 52:
        raise ValueError("width must be an integer in 1..52")

    from netlist import build_adder

    adder = build_adder(width)
    register = build_register_circuit(width)

    links = []
    dff = []
    for index in range(width):
        # Pre links read captured state before combinational gates evaluate.
        links.append(("pre", f"q{index}", f"adder.a{index}"))
        links.append(("pre", f"q{index}", f"reg.q{index}"))
        # Mid links are applied after the adder block's gates and before the
        # register block's gates, so no stale sum is sampled.
        links.append(("mid", f"adder.sum{index}", f"reg.d{index}"))
        links.append(("post", f"reg.next{index}", f"d{index}"))
        dff.append({
            "name": f"q{index}",
            "d": f"d{index}",
            "q": f"q{index}",
            # The register's NAND network already resolves load/hold/clear into
            # ``next``; the DFF itself is a transparent D capture.
            "load": "reg.$one",
            "hold": "reg.$zero",
            "clear": "reg.$zero",
            "initial": 0,
        })

    external = tuple([f"adder.b{index}" for index in range(width)]
                     + ["adder.cin", "reg.load", "reg.clear"])
    return SliceSpec(
        width=width,
        circuits=(("adder", adder), ("reg", register)),
        links=tuple(links),
        dff=tuple(dff),
        external_inputs=external,
    )


def step_inputs(step: int, width: int) -> dict:
    """Deterministic input pattern shared by the Python and C# runners."""
    if type(step) is not int or step < 0:
        raise ValueError("step must be a non-negative integer")
    result = {}
    for index in range(width):
        result[f"adder.b{index}"] = Logic.ONE if ((step + index) & 1) else Logic.ZERO
    result["adder.cin"] = Logic.ONE if (step & 1) else Logic.ZERO
    result["reg.load"] = Logic.ZERO if step % 7 == 0 else Logic.ONE
    result["reg.clear"] = Logic.ONE if step % 11 == 0 else Logic.ZERO
    return result


def _capture_next(d: Logic, load: Logic, hold: Logic, clear: Logic, old: Logic) -> Logic:
    """Independent four-state next-state reference for one DFF."""

    def options(level):
        return (0, 1) if level in (Logic.X, Logic.Z) else (level.value,)

    outcomes = set()
    for clear_bit in options(clear):
        for hold_bit in options(hold):
            for load_bit in options(load):
                for data_bit in options(d):
                    for old_bit in options(old):
                        if clear_bit:
                            outcomes.add(0)
                        elif hold_bit:
                            outcomes.add(old_bit)
                        elif load_bit:
                            outcomes.add(data_bit)
                        else:
                            outcomes.add(old_bit)
    if outcomes == {0}:
        return Logic.ZERO
    if outcomes == {1}:
        return Logic.ONE
    return Logic.X


class GateMachineReference:
    """Python reference for the v2 C# gate machine.

    It evaluates the original ``Circuit`` objects directly; it does not parse
    the exported binary.  A matching C# hash therefore checks both the export
    and the sequential runner, not two copies of one executor.
    """

    def __init__(self, spec: SliceSpec):
        self.spec = spec
        self.circuits = spec.circuit_map()
        self.q = tuple(Logic.ZERO for _ in range(spec.width))
        self.steps = 0

    def state(self):
        return self.q

    def step(self, inputs=None):
        inputs = step_inputs(self.steps, self.spec.width) if inputs is None else inputs
        adder = self.circuits["adder"]
        register = self.circuits["reg"]
        adder_inputs = {
            f"a{index}": self.q[index] for index in range(self.spec.width)
        }
        adder_inputs.update({
            f"b{index}": inputs[f"adder.b{index}"] for index in range(self.spec.width)
        })
        adder_inputs["cin"] = inputs["adder.cin"]
        sums = adder.evaluate(adder_inputs)

        reg_inputs = {
            f"d{index}": sums[f"sum{index}"] for index in range(self.spec.width)
        }
        reg_inputs.update({
            f"q{index}": self.q[index] for index in range(self.spec.width)
        })
        reg_inputs["load"] = inputs["reg.load"]
        reg_inputs["clear"] = inputs["reg.clear"]
        next_bits = register.evaluate(reg_inputs)
        self.q = tuple(
            _capture_next(next_bits[f"next{index}"],
                          Logic.ONE, Logic.ZERO, Logic.ZERO,
                          self.q[index])
            for index in range(self.spec.width)
        )
        self.steps += 1
        return self.q


def state_hash(levels) -> str:
    token = "".join(
        {Logic.ZERO: "0", Logic.ONE: "1", Logic.X: "X", Logic.Z: "Z"}[logic(level)]
        for level in levels
    )
    return hashlib.sha256(token.encode("ascii")).hexdigest()
