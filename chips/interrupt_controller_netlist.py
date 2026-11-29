"""Explicit observe/reference NAND network for the logical interrupt arbiter.

The graph is a fresh, acyclic, zero-delay translation of the observable
contract of :mod:`chips.interrupt_controller` (and the port/register view of
:mod:`chips.uvu_block`).  It covers main GRP/IRQ_MASK, peripheral PRP/PRP_MASK,
external causes and masks, the C# peripheral fold-in to bit 36, the
``ExternalInterruptsBlocked`` (M17 bit 0x400) gate, priority selection with
vectors 0x140/0x141, the shared stop policy, and the next-state value strobes
of registers 30/31 and ports 030/034.

Boundary: this is a second, *observing* graph.  It stores nothing, owns no
register bank, never acknowledges a real cause and never runs a guest handler.
The canonical ``InterruptController`` (with its shared ``RegisterBank`` and
UvuBlock/SupervisorBlock owners) remains the only state owner.  Cross-checks
build private canonical instances from plain integers and record every field
difference; they never accept or mutate a caller's block.  There is no timing,
pinout, frequency or electrical BOM claim.
"""
from __future__ import annotations

from pathlib import Path
import json
import random
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from error_control import KNOWN_CONTROL_MASK  # noqa: E402
from interrupt_controller import (  # noqa: E402
    EXTERNAL, EXTERNAL_INTERRUPTS_BLOCKED, EXTERNAL_VECTOR, MAIN,
    MAIN_VECTOR, MASK24, MASK48, PERIPHERAL, PERIPHERAL_INTERRUPT,
    PERIPHERAL_VECTOR, SOURCES, WIRED_INTERRUPTS, WIRED_PERIPHERAL,
    InterruptController,
)
from netlist import (  # noqa: E402
    Circuit, Logic, and2, bus_inputs, bus_value, logic, mux2, not1, or2, xor2,
)
from register_netlist import collect as register_rows  # noqa: E402
from supervisor_block import (  # noqa: E402
    EXTERNAL_VECTOR as SUPERVISOR_EXTERNAL_VECTOR,
    INTERNAL_VECTOR as SUPERVISOR_INTERNAL_VECTOR,
)

SCHEMA = "besm6-interrupt-controller-netlist-v1"
BLOCK = "interrupt controller (observe/reference NAND arbiter)"
PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4
TIMING_STATUS = "unknown"

STATUS_WIDTH = 15
VECTOR_WIDTH = 15
CAUSE_WIDTH = 48
PERIPHERAL_WIDTH = 24

ACK_KINDS = ("reg30", "reg31", "port030", "port034")
PRIORITY = (MAIN, PERIPHERAL, EXTERNAL)

ARBITRATION_FIELDS = (
    "main_masked", "main_candidate", "main_present",
    "peripheral_pending", "external_pending", "fold_bit36",
    "peripheral_arbitration", "external_arbitration",
    "external_blocked", "peripheral_present", "external_present",
    "select_main", "select_peripheral", "select_external",
    "vector_140", "vector_141", "vector_match", "vector_unsupported",
    "arithmetic", "control", "halt", "stop_selected",
    "next_grp", "next_ext_pending", "next_ext_mask",
    "next_prp_pending", "next_prp_mask", "next_fold_bit36",
)
ACK_FIELDS = (
    "next_grp", "next_ext_pending", "next_ext_mask",
    "next_prp_pending", "next_prp_mask", "next_fold_bit36",
)

ASSUMPTIONS = (
    "The default cross-source priority is main > peripheral > external.  C# "
    "defines no numeric cross-source priority; this order is the canonical "
    "InterruptController default and is an explicit model assumption.",
    "IRQ_MASK is the canonical 48-bit GRP view (register_netlist status "
    "'partial').  It does not gate acceptance by default; the "
    "main_mask_gates input selects the explicit gated variant.",
    "A pending peripheral request folds into external bit 36 exactly as "
    "NotifyInterrupts does.  The ext input pin is the post-notify external "
    "cause register: bit 36 is overwritten by the fold-in, not ORed.",
    "Peripheral delivery additionally requires external mask bit 36, because "
    "the CPU observes the masked external register; wired peripheral/external "
    "bits survive acknowledge in the C# retain-mask spelling.",
    "M17 bit 0x400 (ExternalInterruptsBlocked) suppresses external and "
    "peripheral delivery only; pending cause registers are not cleared.",
    "Registers 30/31 and ports 030/034 are next-state value strobes: reg30 "
    "loads the external mask, reg31 acknowledges external causes, port 030 "
    "acknowledges PRP and port 034 loads PRP_MASK.  No write strobe leaves "
    "the corresponding input value unchanged; the graph has no storage.",
    "Stop classification is copied from the supervisor NAND policy "
    "(arithmetic bits 21/22, control bits 20/14, M17 bits 0x004/0x008 and "
    "arithmetic_stop_blocked).  A halted main request is classified but is "
    "not acknowledged by take().",
    "Vectors 0x140 and 0x141 are compared as distinct entry points; any other "
    "vector is refused explicitly and is never substituted or silent-skipped.",
    "Cross-checks use private InterruptController instances built from plain "
    "integers; caller-owned banks, supervisors and controllers are never "
    "borrowed or mutated.",
    "KR1554LA3 is the functional four-section NAND package used for the count; "
    "no pinout, tpd/setup/hold, fan-out or frequency is claimed.",
)

UNMODELLED = (
    "gate delays, clock cycles, request skew and the instruction-boundary "
    "sample instant",
    "device I/O, data transfers and guest handler execution",
    "supervisor entry state, M23/M27 saving and K/H/ApplyC commit",
    "non-default priority permutations (the graph has the fixed default order)",
    "historical priority between individual bits inside one source",
    "physical register-file ports, pinout and electrical BOM",
)


class InterruptControllerNetlistError(RuntimeError):
    """Invalid netlist observation; never a silent skip."""


class UnsupportedNetlistRequest(InterruptControllerNetlistError):
    """A vector, source or input the reference graph cannot express."""


def _require_int(name, value, high):
    if type(value) is not int:
        raise TypeError(f"{name} must be an integer")
    if not 0 <= value <= high:
        raise ValueError(f"{name} must be in 0..{high:#x}")
    return value


def _require_bit(name, value):
    if type(value) is bool:
        return int(value)
    if type(value) is not int or value not in (0, 1):
        raise ValueError(f"{name} must be a single bit")
    return value


def _require_status(value):
    _require_int("status", value, 0x7FFF)
    if value & ~KNOWN_CONTROL_MASK:
        raise ValueError("status contains unknown control flags")
    return value


def check_vector(vector, source=None):
    """Accept only the two supervisor entry vectors; refuse everything else."""
    if type(vector) is not int:
        raise TypeError("vector must be an integer")
    if vector not in (MAIN_VECTOR, EXTERNAL_VECTOR):
        origin = "" if source is None else f" from {source}"
        raise UnsupportedNetlistRequest(
            f"unsupported interrupt vector 0x{vector:X}{origin}: "
            f"only 0x{MAIN_VECTOR:X} and 0x{EXTERNAL_VECTOR:X} are modelled")
    return vector


def check_source(source):
    """Reject unknown sources instead of treating them as an empty case."""
    if source not in SOURCES:
        raise UnsupportedNetlistRequest(f"unknown interrupt source: {source!r}")
    return source


def notify_external(ext, prp, prp_mask):
    """Post-notify external causes: bit 36 is set to the peripheral fold."""
    _require_int("ext", ext, MASK48)
    _require_int("prp", prp, MASK24)
    _require_int("prp_mask", prp_mask, MASK24)
    folded = (prp & prp_mask) != 0
    return ((ext & ~PERIPHERAL_INTERRUPT & MASK48)
            | (PERIPHERAL_INTERRUPT if folded else 0))


def irq_mask_evidence():
    """Status/owner of IRQ_MASK from the canonical register inventory."""
    if (SUPERVISOR_INTERNAL_VECTOR != MAIN_VECTOR
            or SUPERVISOR_EXTERNAL_VECTOR != EXTERNAL_VECTOR):
        raise AssertionError("supervisor and controller entry vectors diverge")
    row = next((row for row in register_rows() if row["id"] == "IRQ_MASK"),
               None)
    if row is None:
        raise AssertionError("IRQ_MASK is missing from register_netlist")
    return {
        "status": row["status"],
        "owner": row["owner"],
        "bits": row["bits"],
        "view": "GRP & IRQ_MASK",
        "acceptance_gate": "off by default; main_mask_gates input",
        "supervisor_internal_vector": SUPERVISOR_INTERNAL_VECTOR,
        "supervisor_external_vector": SUPERVISOR_EXTERNAL_VECTOR,
    }


def _and_tree(c, wires):
    level = list(wires)
    if not level:
        return c.zero
    while len(level) > 1:
        level = [and2(c, level[i], level[i + 1])
                 if i + 1 < len(level) else level[i]
                 for i in range(0, len(level), 2)]
    return level[0]


def _or_tree(c, wires):
    if not wires:
        return c.zero
    return not1(c, _and_tree(c, [not1(c, wire) for wire in wires]))


def _equal_constant(c, wires, value):
    differences = [
        xor2(c, wire, c.one if (value >> i) & 1 else c.zero)
        for i, wire in enumerate(wires)
    ]
    return not1(c, _or_tree(c, differences))


def build_circuit():
    """Build a fresh acyclic NAND network; all reads precede their writes."""
    c = Circuit("besm6-interrupt-controller-netlist")
    grp = c.input_bus("grp", CAUSE_WIDTH)
    irq_mask = c.input_bus("irq_mask", CAUSE_WIDTH)
    prp = c.input_bus("prp", PERIPHERAL_WIDTH)
    prp_mask = c.input_bus("prp_mask", PERIPHERAL_WIDTH)
    ext = c.input_bus("ext", CAUSE_WIDTH)
    ext_mask = c.input_bus("ext_mask", CAUSE_WIDTH)
    status = c.input_bus("status", STATUS_WIDTH)
    vector = c.input_bus("vector", VECTOR_WIDTH)
    arith_blocked = c.input("arith_blocked")
    main_mask_gates = c.input("main_mask_gates")
    take = c.input("take")
    reg30_write = c.input("reg30_write")
    reg31_write = c.input("reg31_write")
    port030_write = c.input("port030_write")
    port034_write = c.input("port034_write")
    reg30_value = c.input_bus("reg30_value", CAUSE_WIDTH)
    reg31_value = c.input_bus("reg31_value", CAUSE_WIDTH)
    port030_value = c.input_bus("port030_value", PERIPHERAL_WIDTH)
    port034_value = c.input_bus("port034_value", PERIPHERAL_WIDTH)

    # Main: canonical masked view plus the explicit optional gated candidate.
    main_masked = tuple(and2(c, grp[i], irq_mask[i]) for i in range(CAUSE_WIDTH))
    gate_bar = not1(c, main_mask_gates)
    main_candidate = tuple(
        mux2(c, main_mask_gates, grp[i], main_masked[i], gate_bar)
        for i in range(CAUSE_WIDTH))

    # Peripheral and external masked views; the raw peripheral view is the
    # fold-in signal that NotifyInterrupts writes into external bit 36.
    peripheral_pending = tuple(
        and2(c, prp[i], prp_mask[i]) for i in range(PERIPHERAL_WIDTH))
    external_pending = tuple(
        and2(c, ext[i], ext_mask[i]) for i in range(CAUSE_WIDTH))
    fold_bit36 = _or_tree(c, peripheral_pending)

    blocked = status[EXTERNAL_INTERRUPTS_BLOCKED.bit_length() - 1]
    not_blocked = not1(c, blocked)
    not_folded = not1(c, fold_bit36)
    fold_bit = PERIPHERAL_INTERRUPT.bit_length() - 1
    allow_external_fold = and2(c, not_folded, not_blocked)
    allow_peripheral = and2(c, not_blocked, external_pending[fold_bit])
    # Only the aggregate bit 36 is removed from the external arbitration view
    # when a peripheral request is pending; other external bits stay visible.
    external_arbitration = tuple(
        and2(c, external_pending[i], allow_external_fold if i == fold_bit
             else not_blocked) for i in range(CAUSE_WIDTH))
    peripheral_arbitration = tuple(
        and2(c, peripheral_pending[i], allow_peripheral)
        for i in range(PERIPHERAL_WIDTH))

    main_present = _or_tree(c, main_candidate)
    peripheral_present = _or_tree(c, peripheral_arbitration)
    external_present = _or_tree(c, external_arbitration)
    not_main = not1(c, main_present)
    not_peripheral = not1(c, peripheral_present)
    select_main = main_present
    select_peripheral = and2(c, not_main, peripheral_present)
    select_external = and2(c, and2(c, not_main, not_peripheral), external_present)
    sel_main_bar = not1(c, select_main)
    sel_peripheral_bar = not1(c, select_peripheral)
    sel_external_bar = not1(c, select_external)
    any_selected = or2(c, select_main, or2(c, select_peripheral, select_external))
    any_bar = not1(c, any_selected)

    # Selected request bits: peripheral is zero-extended from 24 to 48 bits.
    extended_peripheral = peripheral_arbitration + (c.zero,) * (
        CAUSE_WIDTH - PERIPHERAL_WIDTH)
    selected_bits = []
    for i in range(CAUSE_WIDTH):
        value = mux2(c, select_peripheral, main_candidate[i],
                     extended_peripheral[i], sel_peripheral_bar)
        value = mux2(c, select_external, value, external_arbitration[i],
                     sel_external_bar)
        selected_bits.append(
            mux2(c, any_selected, c.zero, value, any_bar))

    # Shared stop policy; a halted main request is reported, not acknowledged.
    arithmetic = or2(c, main_candidate[21], main_candidate[22])
    control = or2(c, main_candidate[20], main_candidate[14])
    stop_internal, stop_control = status[2], status[3]
    arith_stop = or2(c, stop_internal, stop_control)
    halt_arithmetic = and2(c, arith_stop, not1(c, arith_blocked))
    halt_control = and2(c, control, stop_control)
    halt_non_arithmetic = mux2(c, control, stop_internal, halt_control)
    halt = mux2(c, arithmetic, halt_non_arithmetic, halt_arithmetic)
    stop_selected = and2(c, halt, select_main)

    vector_140 = _equal_constant(c, vector, MAIN_VECTOR)
    vector_141 = _equal_constant(c, vector, EXTERNAL_VECTOR)
    external_entry = or2(c, select_peripheral, select_external)
    vector_match = or2(c, and2(c, vector_140, select_main),
                       and2(c, vector_141, external_entry))
    vector_unsupported = not1(c, or2(c, vector_140, vector_141))

    # Next-state value strobes.  reg31 keeps bits named by its retain mask plus
    # wired bits; port 030 does the same on 24-bit PRP.  Any notify write
    # overwrites external bit 36 with the (possibly new) peripheral fold.
    reg30_bar, reg31_bar = not1(c, reg30_write), not1(c, reg31_write)
    port030_bar, port034_bar = not1(c, port030_write), not1(c, port034_write)
    notify = or2(c, or2(c, reg30_write, reg31_write),
                 or2(c, port030_write, port034_write))
    notify_bar = not1(c, notify)

    wired_prp = tuple(c.one if (WIRED_PERIPHERAL >> i) & 1 else c.zero
                      for i in range(PERIPHERAL_WIDTH))
    next_prp = []
    for i in range(PERIPHERAL_WIDTH):
        retained = or2(c, port030_value[i], wired_prp[i])
        next_prp.append(mux2(c, port030_write, prp[i],
                             and2(c, prp[i], retained), port030_bar))
    next_prp_mask = tuple(
        mux2(c, port034_write, prp_mask[i], port034_value[i], port034_bar)
        for i in range(PERIPHERAL_WIDTH))
    next_prp_pending = tuple(
        and2(c, next_prp[i], next_prp_mask[i]) for i in range(PERIPHERAL_WIDTH))
    next_fold_bit36 = _or_tree(c, next_prp_pending)

    wired_ext = tuple(c.one if (WIRED_INTERRUPTS >> i) & 1 else c.zero
                      for i in range(CAUSE_WIDTH))
    acked_ext = tuple(
        and2(c, ext[i], or2(c, reg31_value[i], wired_ext[i]))
        for i in range(CAUSE_WIDTH))
    base_ext = tuple(
        mux2(c, reg31_write, ext[i], acked_ext[i], reg31_bar)
        for i in range(CAUSE_WIDTH))
    next_ext = tuple(
        mux2(c, notify, base_ext[i], next_fold_bit36, notify_bar)
        if i == fold_bit else base_ext[i] for i in range(CAUSE_WIDTH))
    next_ext_mask = tuple(
        mux2(c, reg30_write, ext_mask[i], reg30_value[i], reg30_bar)
        for i in range(CAUSE_WIDTH))
    next_ext_pending = tuple(
        and2(c, next_ext[i], next_ext_mask[i]) for i in range(CAUSE_WIDTH))

    # take() clears only the selected main bits and only when stop is quiet.
    no_ack_main = and2(c, select_main, not1(c, halt))
    take_bar = not1(c, take)
    next_grp = []
    for i in range(CAUSE_WIDTH):
        clear = and2(c, and2(c, selected_bits[i], take), no_ack_main)
        next_grp.append(and2(c, grp[i], not1(c, clear)))

    c.output_bus("main_masked", main_masked)
    c.output_bus("main_candidate", main_candidate)
    c.output_bus("peripheral_pending", peripheral_pending)
    c.output_bus("external_pending", external_pending)
    c.output_bus("peripheral_arbitration", peripheral_arbitration)
    c.output_bus("external_arbitration", external_arbitration)
    c.output_bus("selected_bits", selected_bits)
    c.output_bus("next_grp", next_grp)
    c.output_bus("next_ext", next_ext)
    c.output_bus("next_ext_mask", next_ext_mask)
    c.output_bus("next_prp", next_prp)
    c.output_bus("next_prp_mask", next_prp_mask)
    c.output_bus("next_ext_pending", next_ext_pending)
    c.output_bus("next_prp_pending", next_prp_pending)
    for name, wire in (
            ("main_present", main_present),
            ("peripheral_present", peripheral_present),
            ("external_present", external_present),
            ("fold_bit36", fold_bit36),
            ("external_blocked", blocked),
            ("select_main", select_main),
            ("select_peripheral", select_peripheral),
            ("select_external", select_external),
            ("vector_140", vector_140),
            ("vector_141", vector_141),
            ("vector_match", vector_match),
            ("vector_unsupported", vector_unsupported),
            ("arithmetic", arithmetic),
            ("control", control),
            ("halt", halt),
            ("stop_selected", stop_selected),
            ("next_fold_bit36", next_fold_bit36)):
        c.output(name, wire)
    return c


def make_inputs(*, grp=0, irq_mask=0, prp=0, prp_mask=0, ext=0, ext_mask=0,
                status=0, vector=MAIN_VECTOR, arith_blocked=True,
                main_mask_gates=False, take=0, reg30_value=0, reg31_value=0,
                port030_value=0, port034_value=0, reg30_write=0,
                reg31_write=0, port030_write=0, port034_write=0,
                levels=None):
    """Complete, validated input map.  ``levels`` may inject X/Z explicitly."""
    inputs = {}
    inputs.update(bus_inputs("grp", CAUSE_WIDTH,
                             _require_int("grp", grp, MASK48)))
    inputs.update(bus_inputs("irq_mask", CAUSE_WIDTH,
                             _require_int("irq_mask", irq_mask, MASK48)))
    inputs.update(bus_inputs("prp", PERIPHERAL_WIDTH,
                             _require_int("prp", prp, MASK24)))
    inputs.update(bus_inputs("prp_mask", PERIPHERAL_WIDTH,
                             _require_int("prp_mask", prp_mask, MASK24)))
    inputs.update(bus_inputs("ext", CAUSE_WIDTH,
                             _require_int("ext", ext, MASK48)))
    inputs.update(bus_inputs("ext_mask", CAUSE_WIDTH,
                             _require_int("ext_mask", ext_mask, MASK48)))
    inputs.update(bus_inputs("status", STATUS_WIDTH, _require_status(status)))
    inputs.update(bus_inputs("vector", VECTOR_WIDTH,
                             check_vector(vector)))
    inputs.update(bus_inputs("reg30_value", CAUSE_WIDTH,
                             _require_int("reg30_value", reg30_value, MASK48)))
    inputs.update(bus_inputs("reg31_value", CAUSE_WIDTH,
                             _require_int("reg31_value", reg31_value, MASK48)))
    inputs.update(bus_inputs("port030_value", PERIPHERAL_WIDTH,
                             _require_int("port030_value", port030_value, MASK24)))
    inputs.update(bus_inputs("port034_value", PERIPHERAL_WIDTH,
                             _require_int("port034_value", port034_value, MASK24)))
    for name in ("arith_blocked", "main_mask_gates", "take",
                 "reg30_write", "reg31_write", "port030_write",
                 "port034_write"):
        inputs[name] = _require_bit(name, locals()[name])
    if levels is not None:
        if not isinstance(levels, dict):
            raise TypeError("levels must be a dict")
        unknown = sorted(set(levels) - set(inputs))
        if unknown:
            raise UnsupportedNetlistRequest(f"unknown input pins: {unknown}")
        for name, level in levels.items():
            inputs[name] = logic(level)
    return inputs


def _bit(outputs, name):
    level = outputs[name]
    if level not in (Logic.ZERO, Logic.ONE):
        raise ValueError(f"Output {name} is not deterministic: {level!r}")
    return 1 if level is Logic.ONE else 0


def read_decision(outputs):
    """Convert deterministic outputs to integers; X/Z raises, never 0."""
    decision = {
        name: _bit(outputs, name) for name in (
            "main_present", "peripheral_present", "external_present",
            "fold_bit36", "external_blocked",
            "select_main", "select_peripheral", "select_external",
            "vector_140", "vector_141", "vector_match", "vector_unsupported",
            "arithmetic", "control", "halt", "stop_selected",
            "next_fold_bit36")
    }
    for name, width in (
            ("main_masked", CAUSE_WIDTH),
            ("main_candidate", CAUSE_WIDTH),
            ("peripheral_pending", PERIPHERAL_WIDTH),
            ("external_pending", CAUSE_WIDTH),
            ("peripheral_arbitration", PERIPHERAL_WIDTH),
            ("external_arbitration", CAUSE_WIDTH),
            ("selected_bits", CAUSE_WIDTH),
            ("next_grp", CAUSE_WIDTH),
            ("next_ext", CAUSE_WIDTH),
            ("next_ext_mask", CAUSE_WIDTH),
            ("next_prp", PERIPHERAL_WIDTH),
            ("next_prp_mask", PERIPHERAL_WIDTH),
            ("next_ext_pending", CAUSE_WIDTH),
            ("next_prp_pending", PERIPHERAL_WIDTH)):
        decision[name] = bus_value(outputs, name, width)
    decision["timing_status"] = TIMING_STATUS
    return decision


def probe(circuit=None, **kwargs):
    """Evaluate one decision; ``circuit`` may be a caller-built fresh graph."""
    circuit = build_circuit() if circuit is None else circuit
    if not isinstance(circuit, Circuit):
        raise TypeError("circuit must be a netlist.Circuit")
    inputs = make_inputs(**kwargs)
    if set(inputs) != set(circuit.inputs):
        raise AssertionError("probe input set diverged from the circuit")
    return read_decision(circuit.evaluate(inputs))


class InterruptControllerNetlist:
    """Observe-only cross-check of the explicit arbitration NAND graph."""

    def __init__(self):
        self.circuit = build_circuit()
        self.reset()

    def reset(self):
        """Clear observations only; neither the graph nor a bank is changed."""
        self._compared = 0
        self._mismatches = []
        self._cases = []
        self._outcomes = {name: 0 for name in (*PRIORITY, "idle")}
        return self

    def probe(self, **kwargs):
        return probe(circuit=self.circuit, **kwargs)

    def resources(self):
        raw = self.circuit.resources()
        return {
            "nand_gates": raw["nand_gates"],
            "packages": raw["quad_nand_packages"],
            "depth": raw["max_logic_depth"],
            "unused_nand_sections": raw["unused_nand_sections"],
            "part": PART,
            "sections_per_package": SECTIONS_PER_PACKAGE,
            "max_internal_input_loads": raw["max_internal_input_loads"],
            "scope": "functional KR1554LA3 allocation; not an electrical BOM",
        }

    def _record(self, case, outcome, kind, expected, observed, fields):
        self._outcomes[outcome] = self._outcomes.get(outcome, 0) + 1
        compared = {}
        for field in fields:
            want, got = expected[field], observed[field]
            compared[field] = {"expected": want, "observed": got}
            self._compared += 1
            if want != got:
                self._mismatches.append({
                    "case": case, "outcome": outcome, "kind": kind,
                    "field": field, "expected": want, "observed": got,
                })
        record = {
            "case": case, "outcome": outcome, "kind": kind,
            "fields": compared,
        }
        self._cases.append(record)
        return record

    @staticmethod
    def _new_controller(*, grp=0, irq_mask=0, prp=0, prp_mask=0, ext=0,
                        ext_mask=0, status=0, arith_blocked=True,
                        main_mask_gates=False):
        """Private canonical instance; never accepts caller-owned state."""
        controller = InterruptController(
            status=status, main_mask_gates=main_mask_gates,
            arithmetic_stop_blocked=arith_blocked)
        controller.set_mask(MAIN, irq_mask)
        controller.set_mask(PERIPHERAL, prp_mask)
        controller.set_mask(EXTERNAL, ext_mask)
        controller.raise_main(grp)
        controller.raise_peripheral(prp)
        controller.raise_external(ext)
        return controller

    def compare_case(self, *, grp=0, irq_mask=0, prp=0, prp_mask=0, ext=0,
                     ext_mask=0, status=0, vector=None, arith_blocked=True,
                     main_mask_gates=False, take=1, case="case", levels=None):
        """Compare one arbitration/ack decision with a private controller."""
        if levels:
            raise UnsupportedNetlistRequest(
                "X/Z levels cannot be compared with the two-state oracle")
        take = _require_bit("take", take)
        controller = self._new_controller(
            grp=grp, irq_mask=irq_mask, prp=prp, prp_mask=prp_mask,
            ext=ext, ext_mask=ext_mask, status=status,
            arith_blocked=arith_blocked, main_mask_gates=main_mask_gates)
        report = controller.report()
        request = controller.peek()
        probe_vector = request.vector if vector is None and request else (
            MAIN_VECTOR if vector is None else check_vector(vector))
        probe_vector = check_vector(probe_vector)
        main_candidate = (report["pending"]["main_masked_view"]
                          if main_mask_gates else report["pending"]["main"])
        stop = controller.stop_decision(main_candidate)
        # Next-state register/port strobes are observed at the same pre-take
        # boundary as the arbitration fields: all write strobes are zero here.
        # Only next_grp is the value offered to GRP by take().
        pre_take_ext_pending = report["pending"]["external"]
        pre_take_ext_mask = report["masks"]["external"]
        pre_take_prp_pending = report["pending"]["peripheral"]
        pre_take_prp_mask = report["masks"]["peripheral"]
        if take:
            controller.take()

        peripheral_pending = report["pending"]["peripheral"]
        peripheral_arbitration = report["pending"]["peripheral_arbitration_view"]
        external_arbitration = report["pending"]["external_arbitration_view"]
        expected = {
            "main_masked": report["pending"]["main_masked_view"],
            "main_candidate": main_candidate,
            "main_present": int(main_candidate != 0),
            "peripheral_pending": peripheral_pending,
            "external_pending": report["pending"]["external"],
            "fold_bit36": int(peripheral_pending != 0),
            "peripheral_arbitration": peripheral_arbitration,
            "external_arbitration": external_arbitration,
            "external_blocked": int(bool(controller.external_blocked)),
            "peripheral_present": int(peripheral_arbitration != 0),
            "external_present": int(external_arbitration != 0),
            "select_main": int(request is not None and request.source == MAIN),
            "select_peripheral": int(request is not None
                                     and request.source == PERIPHERAL),
            "select_external": int(request is not None
                                   and request.source == EXTERNAL),
            "vector_140": int(probe_vector == MAIN_VECTOR),
            "vector_141": int(probe_vector == EXTERNAL_VECTOR),
            "vector_match": int(request is not None
                                and request.vector == probe_vector),
            "vector_unsupported": int(probe_vector not in (
                MAIN_VECTOR, EXTERNAL_VECTOR)),
            "arithmetic": int(bool(stop["arithmetic"])),
            "control": int(bool(stop["control"])),
            "halt": int(bool(stop["halt"])),
            "stop_selected": int(bool(request is not None and request.stop)),
            "next_grp": controller.main_pending(),
            "next_ext_pending": pre_take_ext_pending,
            "next_ext_mask": pre_take_ext_mask,
            "next_prp_pending": pre_take_prp_pending,
            "next_prp_mask": pre_take_prp_mask,
            "next_fold_bit36": int(pre_take_prp_pending != 0),
        }
        observed = self.probe(
            grp=grp, irq_mask=irq_mask, prp=prp, prp_mask=prp_mask,
            ext=notify_external(ext, prp, prp_mask), ext_mask=ext_mask,
            status=status, vector=probe_vector, arith_blocked=arith_blocked,
            main_mask_gates=main_mask_gates, take=take)
        outcome = request.source if request is not None else "idle"
        return self._record(case, outcome, "arbitration", expected,
                            observed, ARBITRATION_FIELDS)

    def compare_ack(self, kind, *, grp=0, irq_mask=0, prp=0, prp_mask=MASK24,
                    ext=0, ext_mask=MASK48, value=0, status=0,
                    arith_blocked=True, main_mask_gates=False,
                    case="ack"):
        """Compare one register 30/31 or port 030/034 acknowledge strobe."""
        if kind not in ACK_KINDS:
            raise UnsupportedNetlistRequest(f"unsupported acknowledge target: {kind!r}")
        controller = self._new_controller(
            grp=grp, irq_mask=irq_mask, prp=prp, prp_mask=prp_mask,
            ext=ext, ext_mask=ext_mask, status=status,
            arith_blocked=arith_blocked, main_mask_gates=main_mask_gates)
        writes = {name: 0 for name in (
            "reg30_write", "reg31_write", "port030_write", "port034_write")}
        values = {"reg30_value": 0, "reg31_value": 0,
                  "port030_value": 0, "port034_value": 0}
        if kind == "reg30":
            writes["reg30_write"], values["reg30_value"] = 1, value
            controller.set_mask(EXTERNAL, value)
        elif kind == "reg31":
            writes["reg31_write"], values["reg31_value"] = 1, value
            controller.ack(EXTERNAL, value)
        elif kind == "port030":
            writes["port030_write"], values["port030_value"] = 1, value
            controller.ack(PERIPHERAL, value)
        else:
            writes["port034_write"], values["port034_value"] = 1, value
            controller.set_mask(PERIPHERAL, value)
        expected = {
            "next_grp": controller.main_pending(),
            "next_ext_pending": controller.pending_external(),
            "next_ext_mask": controller.external_mask,
            "next_prp_pending": controller.peripheral_pending(),
            "next_prp_mask": controller.peripheral_mask,
            "next_fold_bit36": int(controller.peripheral_pending() != 0),
        }
        observed = self.probe(
            grp=grp, irq_mask=irq_mask, prp=prp, prp_mask=prp_mask,
            ext=notify_external(ext, prp, prp_mask), ext_mask=ext_mask,
            status=status, arith_blocked=arith_blocked,
            main_mask_gates=main_mask_gates, take=0,
            **writes, **values)
        return self._record(f"{case}:{kind}", kind, "acknowledge", expected,
                            observed, ACK_FIELDS)

    def compare_directed(self):
        """Source-backed directed cases, including stop and blocking."""
        cases = [
            dict(case="main-plain", grp=1 << 21, irq_mask=0, status=0),
            dict(case="main-masked-view", grp=0x300, irq_mask=0, status=0),
            dict(case="main-gated", grp=0x300, irq_mask=0x100, status=0,
                 main_mask_gates=True),
            dict(case="main-stop", grp=1 << 21, status=0x004,
                 arith_blocked=False),
            dict(case="main-control-stop", grp=1 << 20, status=0x008),
            dict(case="peripheral-basic", prp=0b111, prp_mask=0b101,
                 ext_mask=PERIPHERAL_INTERRUPT),
            dict(case="peripheral-unmasked", prp=0b010, prp_mask=0,
                 ext_mask=PERIPHERAL_INTERRUPT),
            dict(case="peripheral-wired", prp=1 << 14, prp_mask=1 << 14,
                 ext_mask=PERIPHERAL_INTERRUPT),
            dict(case="external-basic", ext=(1 << 39) | (1 << 28),
                 ext_mask=1 << 39),
            dict(case="external-opaque", ext=1, ext_mask=1),
            dict(case="external-wired", ext=1 << 24, ext_mask=1 << 24),
            dict(case="external-blocked", ext=1 << 39, ext_mask=1 << 39,
                 status=EXTERNAL_INTERRUPTS_BLOCKED),
            dict(case="peripheral-blocked", prp=1, prp_mask=1,
                 ext_mask=PERIPHERAL_INTERRUPT,
                 status=EXTERNAL_INTERRUPTS_BLOCKED),
            dict(case="all-sources", grp=1 << 21, prp=1, prp_mask=1,
                 ext=(1 << 39) | PERIPHERAL_INTERRUPT,
                 ext_mask=(1 << 39) | PERIPHERAL_INTERRUPT),
            dict(case="wrong-vector", grp=1 << 21, vector=EXTERNAL_VECTOR,
                 status=0),
        ]
        return [self.compare_case(**case) for case in cases]

    def compare_boundaries(self):
        """Zero/all-ones and single-bit boundary vectors for each source."""
        positions = (0, 1, 14, 20, 21, 22, 23, 24, 27, 28, 36, 39, 44, 45, 47)
        cases = [dict(case="all-zero")]
        for bit in positions:
            cause = 1 << bit
            cases.append(dict(case=f"grp-bit{bit}", grp=cause,
                              irq_mask=cause, status=0))
            if bit < PERIPHERAL_WIDTH:
                cases.append(dict(case=f"prp-bit{bit}", prp=cause,
                                  prp_mask=cause, ext_mask=cause
                                  | PERIPHERAL_INTERRUPT))
            cases.append(dict(case=f"ext-bit{bit}", ext=cause, ext_mask=cause))
        cases.extend((
            dict(case="grp-all", grp=MASK48, irq_mask=MASK48),
            dict(case="prp-all", prp=MASK24, prp_mask=MASK24,
                 ext_mask=MASK48),
            dict(case="ext-all", ext=MASK48, ext_mask=MASK48),
            dict(case="wired-all", grp=MASK48, prp=MASK24, prp_mask=MASK24,
                 ext=MASK48, ext_mask=MASK48, irq_mask=MASK48),
            dict(case="reset-status", status=0x40F, grp=1 << 21,
                 ext=1 << 39, ext_mask=1 << 39),
        ))
        return [self.compare_case(**case) for case in cases]

    def compare_pseudorandom(self, samples=64, seed=0x5A17):
        """Deterministic pseudorandom vectors over all observed input buses."""
        rng = random.Random(seed)
        statuses = (0, 0x004, 0x008, 0x00C, 0x400, 0x40F, 0xC1F)
        records = []
        for index in range(samples):
            records.append(self.compare_case(
                case=f"random-{index}",
                grp=rng.getrandbits(CAUSE_WIDTH),
                irq_mask=rng.getrandbits(CAUSE_WIDTH),
                prp=rng.getrandbits(PERIPHERAL_WIDTH),
                prp_mask=rng.getrandbits(PERIPHERAL_WIDTH),
                ext=rng.getrandbits(CAUSE_WIDTH),
                ext_mask=rng.getrandbits(CAUSE_WIDTH),
                status=rng.choice(statuses),
                arith_blocked=bool(rng.getrandbits(1)),
                main_mask_gates=bool(rng.getrandbits(1)),
                take=bool(rng.getrandbits(1)),
            ))
        return records

    def compare_acks(self):
        """Reach every acknowledge target with wired bits and retain masks."""
        records = []
        records.append(self.compare_ack("reg30", value=PERIPHERAL_INTERRUPT
                                       | (1 << 39), ext=1 << 24))
        records.append(self.compare_ack("reg31", value=0, ext=(1 << 39)
                                       | (1 << 24)))
        records.append(self.compare_ack("reg31", value=1 << 39,
                                        ext=(1 << 39) | (1 << 24)))
        records.append(self.compare_ack("port030", value=0, prp=(1 << 14)
                                       | 1, prp_mask=(1 << 14) | 1))
        records.append(self.compare_ack("port034", value=1 << 14, prp=1,
                                        prp_mask=0))
        return records

    def verify(self):
        """Run the directed, boundary, pseudorandom and acknowledge sweeps."""
        self.compare_directed()
        self.compare_boundaries()
        self.compare_pseudorandom()
        self.compare_acks()
        return self.report()

    def report(self):
        return {
            "schema": SCHEMA,
            "block": BLOCK,
            "compared": self._compared,
            "mismatches": list(self._mismatches),
            "cases": len(self._cases),
            "outcomes": dict(self._outcomes),
            "resources": self.resources(),
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "timing_status": TIMING_STATUS,
            "verified": False,
            "priority": list(PRIORITY),
            "vectors": {
                "internal": MAIN_VECTOR,
                "external": EXTERNAL_VECTOR,
                "peripheral": PERIPHERAL_VECTOR,
                "unsupported": "explicit refusal",
            },
            "wired": {
                "external": WIRED_INTERRUPTS,
                "peripheral": WIRED_PERIPHERAL,
                "fold_in_bit": PERIPHERAL_INTERRUPT.bit_length() - 1,
                "blocked_bit": EXTERNAL_INTERRUPTS_BLOCKED.bit_length() - 1,
            },
            "irq_mask": irq_mask_evidence(),
            "acknowledge": {
                "reg30": "external mask load",
                "reg31": "external retain-mask acknowledge",
                "port030": "peripheral retain-mask acknowledge",
                "port034": "peripheral mask load",
                "owner": "canonical InterruptController / UvuBlock",
            },
            "guest_handler": "not executed",
            "state_owner": "canonical InterruptController shared RegisterBank",
            "scope": ("observe/reference NAND graph; no state mutation, "
                      "supervisor entry or guest dispatch"),
            "sources": [
                "chips/interrupt_controller.py",
                "chips/supervisor_block.py",
                "chips/register_netlist.py",
                "chips/uvu_block.py",
                "chips/netlist.py",
            ],
        }

    def export(self, path):
        """Deterministic, create-only JSON export; never overwrites."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        document = {
            "schema": SCHEMA,
            "report": self.report(),
            "netlist": self.circuit.export(),
        }
        text = json.dumps(document, ensure_ascii=False, indent=2,
                          sort_keys=True)
        with path.open("x", encoding="utf-8") as stream:
            stream.write(text + "\n")
        return path


__all__ = [
    "ACK_FIELDS", "ACK_KINDS", "ARBITRATION_FIELDS", "ASSUMPTIONS", "BLOCK",
    "CAUSE_WIDTH", "PART", "PERIPHERAL_WIDTH", "PRIORITY", "SCHEMA",
    "SECTIONS_PER_PACKAGE", "STATUS_WIDTH", "TIMING_STATUS", "UNMODELLED",
    "VECTOR_WIDTH", "InterruptControllerNetlist",
    "InterruptControllerNetlistError", "UnsupportedNetlistRequest",
    "build_circuit", "check_source", "check_vector", "irq_mask_evidence",
    "make_inputs", "notify_external", "probe", "read_decision",
]
