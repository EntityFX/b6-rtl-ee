"""Gate-level feasibility study for BESM-6 ``a*x`` and ``a/x``.

Decision recorded by this module: a *combinational* ``build_muldiv`` is not a
practical gate block for this project.  A full 41x41 mantissa multiplier plus a
41-step divider plus the shared normalization network costs roughly 60 000 NAND
sections (about 15 000 K155LA3 packages) with a logic depth in the thousands of
gate levels, i.e. more than the whole current composite CPU (40 395 NAND,
depth 129) for one operation.  The practical approach is a sequential
multi-cycle block that reuses one 42-bit adder, one shifter and a small FSM.

This module therefore does **not** pretend to implement the operation with a
Python integer function.  ``build_muldiv`` refuses with ``NotImplementedError``
and points at ``docs/gate-alu-muldiv-plan.md``.  What the module *does* provide
are real, evaluated NAND archetypes used to measure the two candidate costs:

* ``build_unsigned_array_multiplier`` -- unsigned shift-add array multiplier;
* ``build_restoring_divider``         -- unsigned restoring divider array;
* ``build_leading_one_detector``      -- leading-bit priority detector;
* ``build_barrel_shifter``            -- right-shifting barrel shifter;
* ``build_adder``                     -- a plain ripple adder of any width.

The archetypes are cost proxies, not the BESM algorithm: they contain no
exponent handling, no signed correction, no normalization and no rounding.
They are built from the same explicit NAND primitives as the rest of the
project, and the test file cross-checks their integer results so the reported
gate counts describe working circuits rather than dead netlists.

No gate delays, fan-out, pinout, power or electrical qualification is claimed.
``chips/floating.py`` is deliberately not imported here; it is an oracle for the
test file only.
"""
from __future__ import annotations

from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from netlist import Circuit, adder, and2, mux2, not1, or2  # noqa: E402

WORD_BITS = 48
MANTISSA_BITS = 41
MAGNITUDE_BITS = 40
EXPONENT_BITS = 7
R_BITS = 6
SCHEMA = "besm6-gate-alu-muldiv-feasibility-v1"

# Measured on 29.11.2026 with the builders below.  The numbers are a
# structural count of a real Circuit, not a GE estimate.
COMPOSITE_REFERENCE = {
    "source": "chips/gate_composite.py build_composite_slice()",
    "dff": 2102,
    "circuits": 37,
    "nand_gates": 40395,
    "quad_nand_packages": 10109,
    "max_logic_depth": 129,
}

SEQUENTIAL_ITEMS = (
    ("adder42", 378, "measured build_adder(42)"),
    ("operand complement/select", 210, "42-bit subtract complement + 2:1 mux"),
    ("product shift/load mux", 328, "82-bit 2:1 mux"),
    ("multiplicand shift/load mux", 168, "42-bit 2:1 mux"),
    ("serial normalizer mux", 328, "82-bit 1-bit shift mux"),
    ("leading one/zero detect", 492, "2 x 246 measured detector"),
    ("exponent 8-bit add/sub", 144, "two 8-bit ripple adders"),
    ("sign/zero/round/overflow", 250, "detectors and gating"),
    ("FSM and 6-bit counter", 150, "state decode and load strobes"),
)

BARREL_EXTRA = (
    ("barrel normalizer 82x6", 1968, "measured 80x6 barrel; 82 bits"),
    ("remove serial normalizer", -328, "the serial mux is replaced"),
)


def _resources(circuit: Circuit) -> dict:
    measured = circuit.resources()
    return {
        "nand_gates": measured["nand_gates"],
        "quad_nand_packages": measured["quad_nand_packages"],
        "unused_nand_sections": measured["unused_nand_sections"],
        "max_logic_depth": measured["max_logic_depth"],
        "max_internal_input_loads": measured["max_internal_input_loads"],
    }


def build_adder(width: int) -> Circuit:
    """Unsigned ripple adder with carry-out; used as the shared datapath."""
    if type(width) is not int or width < 1:
        raise ValueError("width must be a positive integer")
    circuit = Circuit(f"muldiv-adder{width}")
    a = circuit.input_bus("a", width)
    b = circuit.input_bus("b", width)
    total, carry = adder(circuit, a, b, circuit.zero)
    circuit.output_bus("sum", total)
    circuit.output("cout", carry)
    return circuit


def build_unsigned_array_multiplier(width: int) -> Circuit:
    """Unsigned ``width x width`` array multiplier, 2*width-bit product.

    Each row forms one partial product with NAND and2 gates and adds it to the
    running accumulator with a ripple adder.  This is the straightforward
    shift-add array; a Wallace tree would change the depth but not the order of
    the gate count.
    """
    if type(width) is not int or width < 1:
        raise ValueError("width must be a positive integer")
    circuit = Circuit(f"muldiv-umul{width}")
    a = circuit.input_bus("a", width)
    b = circuit.input_bus("b", width)
    accumulator = [circuit.zero] * (2 * width)
    for row in range(width):
        partial = [and2(circuit, a[bit], b[row]) for bit in range(width)]
        addend = ([circuit.zero] * row + partial
                  + [circuit.zero] * (width - row))[:2 * width]
        accumulator, _carry = adder(circuit, accumulator, addend, circuit.zero)
    circuit.output_bus("p", accumulator)
    return circuit


def build_restoring_divider(width: int) -> Circuit:
    """Unsigned restoring divider: ``x / d`` and ``x % d`` for width-bit x,d.

    The remainder is ``width + 1`` bits.  One unrolled stage is emitted per
    quotient bit, which is the expensive combinational form: a sequential block
    reuses a single subtract/select stage instead.
    """
    if type(width) is not int or width < 1:
        raise ValueError("width must be a positive integer")
    circuit = Circuit(f"muldiv-udiv{width}")
    divisor = circuit.input_bus("d", width)
    dividend = circuit.input_bus("x", width)
    divisor_ext = tuple(divisor) + (circuit.zero,)
    divisor_bar = tuple(not1(circuit, bit) for bit in divisor_ext)
    remainder = [circuit.zero] * (width + 1)
    quotient = []
    for stage in range(width):
        # remainder = (remainder << 1) | dividend[width-1-stage]
        shifted = [circuit.zero] + remainder[:width]
        shifted[0] = dividend[width - 1 - stage]
        difference, ge = adder(circuit, tuple(shifted), divisor_bar, circuit.one)
        quotient.append(ge)
        remainder = [mux2(circuit, ge, shifted[bit], difference[bit])
                     for bit in range(width + 1)]
    # quotient was assembled most-significant first; output_bus is LSB-first.
    circuit.output_bus("q", list(reversed(quotient)))
    circuit.output_bus("r", remainder)
    return circuit


def build_leading_one_detector(width: int) -> Circuit:
    """One-hot highest set bit plus an ``any`` flag.

    ``oh[i]`` is high exactly when bit ``i`` is the most significant one.
    A leading-zero detector is the same circuit fed with inverted data.
    """
    if type(width) is not int or width < 1:
        raise ValueError("width must be a positive integer")
    circuit = Circuit(f"muldiv-lod{width}")
    data = circuit.input_bus("x", width)
    one_hot = [circuit.zero] * width
    higher = circuit.zero
    for bit in range(width - 1, -1, -1):
        one_hot[bit] = and2(circuit, data[bit], not1(circuit, higher))
        higher = or2(circuit, higher, data[bit])
    circuit.output("any", higher)
    circuit.output_bus("oh", one_hot)
    return circuit


def build_barrel_shifter(width: int, stages: int = 6) -> Circuit:
    """Right shifter by a ``stages``-bit amount, zero fill.

    For the normalizer ``width`` is the concatenated mantissa/low-register pair
    and the low bits shifted out become the sticky/round information; that
    sticky collection is *not* part of this cost proxy.
    """
    if type(width) is not int or width < 1:
        raise ValueError("width must be a positive integer")
    if type(stages) is not int or not 1 <= stages <= 8:
        raise ValueError("stages must be an integer in 1..8")
    circuit = Circuit(f"muldiv-barrel{width}x{stages}")
    data = circuit.input_bus("x", width)
    select = circuit.input_bus("s", stages)
    current = list(data)
    for level in range(stages):
        amount = 1 << level
        following = []
        for bit in range(width):
            high = current[bit + amount] if bit + amount < width else circuit.zero
            following.append(mux2(circuit, select[level], current[bit], high))
        current = following
    circuit.output_bus("y", current)
    return circuit


def combinational_cost(width: int = MANTISSA_BITS) -> dict:
    """Measure the real combinational archetypes at ``width`` bits."""
    if type(width) is not int or width < 2:
        raise ValueError("width must be an integer >= 2")
    multiplier = build_unsigned_array_multiplier(width)
    divider = build_restoring_divider(width)
    adder42 = build_adder(width + 1)
    leading = build_leading_one_detector(width)
    barrel = build_barrel_shifter(2 * width, 6)
    multiplier_cost = _resources(multiplier)
    divider_cost = _resources(divider)
    # Signed correction, exponent and rounding are not in the archetypes; add
    # the measured shared blocks as a declared allowance instead of pretending
    # the raw array is the full operation.
    shared = {
        "adder42": _resources(adder42),
        "leading_one": _resources(leading),
        "barrel_normalizer": _resources(barrel),
    }
    total_gates = (multiplier_cost["nand_gates"]
                   + divider_cost["nand_gates"]
                   + shared["adder42"]["nand_gates"]
                   + shared["leading_one"]["nand_gates"]
                   + shared["barrel_normalizer"]["nand_gates"])
    total_packages = (multiplier_cost["quad_nand_packages"]
                      + divider_cost["quad_nand_packages"]
                      + shared["adder42"]["quad_nand_packages"]
                      + shared["leading_one"]["quad_nand_packages"]
                      + shared["barrel_normalizer"]["quad_nand_packages"])
    total_depth = max(multiplier_cost["max_logic_depth"],
                      divider_cost["max_logic_depth"]) + 200
    return {
        "width": width,
        "multiplier_core": multiplier_cost,
        "divider_core": divider_cost,
        "shared_blocks": shared,
        "unmodelled_signed_exponent_rounding_allowance": 2500,
        "estimated_total_nand_gates":
            total_gates + 2500,
        "estimated_total_quad_packages":
            total_packages + 625,
        "estimated_max_logic_depth": total_depth,
        "scope": ("working NAND archetypes plus a declared allowance for the "
                  "signed/exponent/rounding glue; not a complete opcode netlist"),
    }


def sequential_estimate() -> dict:
    """Derive the sequential block budget from the measured sub-blocks."""
    serial_gates = sum(item[1] for item in SEQUENTIAL_ITEMS)
    barrel_gates = serial_gates + sum(item[1] for item in BARREL_EXTRA)
    state_bits = {
        "product_accumulator": 82,
        "multiplier_quotient": 41,
        "multiplicand_divisor": 42,
        "exponent": 8,
        "iteration_counter": 6,
        "fsm_state": 3,
        "sign_sticky_round_zero_overflow_flags": 8,
    }
    return {
        "state_bits": state_bits,
        "total_state_bits": sum(state_bits.values()),
        "serial_normalizer": {
            "nand_gates": serial_gates,
            "quad_nand_packages": (serial_gates + 3) // 4,
            "cycles": {"multiply_worst": 86, "divide_worst": 85,
                       "typical": 46},
        },
        "barrel_normalizer": {
            "nand_gates": barrel_gates,
            "quad_nand_packages": (barrel_gates + 3) // 4,
            "cycles": {"multiply_worst": 52, "divide_worst": 51,
                       "typical": 46},
        },
        "recommendation": "serial-normalizer variant: fewer packages",
        "items": [{"name": name, "nand_gates": gates, "basis": basis}
                  for name, gates, basis in SEQUENTIAL_ITEMS],
        "barrel_extra": [{"name": name, "nand_gates": gates, "basis": basis}
                         for name, gates, basis in BARREL_EXTRA],
    }


def feasibility_report() -> dict:
    """A JSON-ready decision record for the plan and for the test file."""
    combinational = combinational_cost()
    sequential = sequential_estimate()
    return {
        "schema": SCHEMA,
        "decision": "sequential-multi-cycle",
        "word_bits": WORD_BITS,
        "mantissa_bits": MANTISSA_BITS,
        "magnitude_bits": MAGNITUDE_BITS,
        "exponent_bits": EXPONENT_BITS,
        "r_bits": R_BITS,
        "combinational": combinational,
        "sequential": sequential,
        "composite_reference": COMPOSITE_REFERENCE,
        "ratio_combinational_to_composite_gates":
            round(combinational["estimated_total_nand_gates"]
                  / COMPOSITE_REFERENCE["nand_gates"], 3),
        "ratio_sequential_to_composite_gates":
            round(sequential["serial_normalizer"]["nand_gates"]
                  / COMPOSITE_REFERENCE["nand_gates"], 3),
        "build_muldiv_status": "refused: combinational contract not met",
        "plan": "docs/gate-alu-muldiv-plan.md",
        "assumptions": [
            "The array multiplier and restoring divider are cost archetypes, "
            "not the BESM signed/exponent algorithm.",
            "The adder, leading-one detector and barrel shifter counts are "
            "measured from explicit NAND circuits of the stated widths.",
            "Sequential gate counts are an itemised estimate from those "
            "measured sub-blocks; no sequential slice is built here.",
            "Cycle counts assume one iteration per clock and a serial 0..40 "
            "normalizer; the barrel variant trades packages for cycles.",
        ],
        "not_claimed": [
            "verified a*x or a/x execution",
            "gate timing, fan-out, pinout or electrical qualification",
            "integration into gate_composite or the microsequence",
            "reconstruction of the historical cycle count",
        ],
    }


def build_muldiv(c, op_hits, a, b, r, y):
    """Refuse the combinational contract instead of faking a Python model.

    A gate implementation with this signature would have to place the whole
    41x41 multiplier, the 41-step divider and the shared normalizer in one
    zero-delay graph.  Measured cost is about 60 000 NAND sections and a logic
    depth in the thousands, which is neither the practical design nor something
    this project should hide behind an integer function.
    """
    raise NotImplementedError(
        "build_muldiv is deliberately not implemented: a combinational "
        "48x48 multiplier/divider is impractical (about 60k NAND sections, "
        "depth in the thousands, more than the whole composite CPU). "
        "Use the sequential multi-cycle design in docs/gate-alu-muldiv-plan.md; "
        "this module only provides measured NAND cost archetypes and refuses "
        "to fake the opcode with Python arithmetic."
    )


def main() -> None:
    print(json.dumps(feasibility_report(), indent=2))


if __name__ == "__main__":
    main()
