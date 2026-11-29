"""Explicit NAND netlist for the internal interrupt delivery contract.

The graph covers exactly four observes from
``chips/interrupt_delivery.py`` and ``SupervisorBlock.accept_internal_interrupt``:

* vector 0x140 check, with 0x141 detected as an explicit unsupported signal;
* the cause value presented to the GRP latch on supervisor entry;
* the shared arithmetic/control stop decision (M17 0x004/0x008);
* the supervisor entry enable (``request_present & vector_ok & ~halt``).

This is a fresh, acyclic, zero-delay reference circuit.  It stores no state:
``latch_cause`` is a gated value strobe, not a second GRP cell.  Acknowledge and
retain stay with ``InterruptController``; the guest handler is not executed.
Canonical classes are used only to cross-check the circuit outputs; mismatches
are recorded in :meth:`InterruptDeliveryNetlist.report`, never patched away.
"""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from interrupt_controller import (  # noqa: E402
    EXTERNAL, EXTERNAL_VECTOR, MAIN, PERIPHERAL, PERIPHERAL_INTERRUPT,
)
from interrupt_delivery import InterruptDelivery, UnsupportedDelivery  # noqa: E402
from netlist import (  # noqa: E402
    Circuit, Logic, and2, bus_inputs, bus_value, mux2, not1, or2, xor2,
)
from protection import ProtectionFault  # noqa: E402
from supervisor_block import (  # noqa: E402
    INTERNAL_VECTOR, SupervisorBlock, SupervisorHalt,
)

SCHEMA = "besm6-interrupt-delivery-netlist-v1"
BLOCK = "interrupt delivery (vector check, cause latch, stop, entry enable)"
PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4
TIMING_STATUS = "unknown"

VECTOR_WIDTH = 15          # K is a 15-bit register; 0x140/0x141 both fit.
SIGNAL_WIDTH = 48          # same width as the canonical GRP cause latch
STATUS_WIDTH = 15          # M17, of which bits 2 and 3 drive the stop policy
MASK48 = (1 << SIGNAL_WIDTH) - 1

COMPARE_FIELDS = (
    "vector_ok", "vector_141", "unsupported_vector", "arithmetic", "control",
    "halt", "entry_enable", "halt_entry", "latch_cause",
)

ASSUMPTIONS = (
    "Vector 0x140 is the only value accepted by "
    "SupervisorBlock.accept_internal_interrupt; 0x141 (peripheral/external) "
    "is detected as unsupported and is never relabelled or substituted.",
    "The 48-bit latch_cause bus is the value strobe offered to the canonical "
    "GRP latch on entry; the circuit has no storage and is not a second "
    "owner of GRP.",
    "Stop policy is copied bit-for-bit from the supervisor NAND network: "
    "arithmetic = signal[21]|signal[22], control = signal[20]|signal[14], "
    "M17.0x004/0x008, arithmetic_stop_blocked from M17 register 0x40/0x41.",
    "entry_enable = request_present & vector_ok & !halt; "
    "halt_entry = request_present & vector_ok & halt.  A stop-classified or "
    "absent request therefore never reaches supervisor entry; request_present "
    "is the controller's peek/select result, not an arbitration model.",
    "Acknowledge/retain and cross-source priority are owned by "
    "InterruptController; this netlist has no ack, retain, mask or pending "
    "state pins and never clears a cause.",
    "Return word and saved flags are caller-supplied snapshots; the circuit "
    "checks their width only through the canonical comparator, it invents no "
    "hardware defaults.",
    "Cross-checks use private SupervisorBlock/InterruptController harnesses "
    "so an observe run never mutates a caller's register bank.",
    "KR1554LA3 is the functional four-section NAND package used for the count; "
    "no pinout, tpd/setup/hold or fan-out is claimed.",
)

UNMODELLED = (
    "external entry vector 0x141 / SupervisorControl.EnterExternal",
    "guest handler execution, instruction fetch and K/H/ApplyC commit",
    "controller acknowledge, retain masks, wired-bit survival and arbitration",
    "device I/O, PRP/PRP_MASK mutation and UvuBlock channel state",
    "instruction-boundary sample instant, request skew and overlap",
    "gate delays, clock cycles, pinout, power and electrical timing",
)


class UnsupportedNetlistVector(RuntimeError):
    """Explicit refusal of a vector the supervisor entry cannot express."""

    def __init__(self, vector, source=None):
        self.vector = vector
        self.source = source
        origin = "" if source is None else f" from {source}"
        super().__init__(
            f"unsupported delivery vector 0x{vector:03X}{origin}: "
            "supervisor entry accepts 0x140 only")


def check_vector(vector, source=None):
    """Return 0x140 or raise; 0x141 is never silently treated as internal."""
    if type(vector) is not int:
        raise TypeError("vector must be an integer")
    if vector != INTERNAL_VECTOR:
        raise UnsupportedNetlistVector(vector, source)
    return vector


def _or_reduce(c, wires):
    current = list(wires)
    if not current:
        return c.zero
    while len(current) > 1:
        following = [or2(c, current[i], current[i + 1])
                     for i in range(0, len(current) - 1, 2)]
        if len(current) % 2:
            following.append(current[-1])
        current = following
    return current[0]


def _equal_constant(c, wires, value):
    """XNOR each bit against a constant and AND-reduce, all in NAND gates."""
    differences = [
        xor2(c, wire, c.one if (value >> i) & 1 else c.zero)
        for i, wire in enumerate(wires)
    ]
    return not1(c, _or_reduce(c, differences))


def build_circuit():
    """Build a fresh acyclic NAND network for one delivery decision."""
    c = Circuit("besm6-interrupt-delivery")
    vector = c.input_bus("vector", VECTOR_WIDTH)
    signal = c.input_bus("signal", SIGNAL_WIDTH)
    status = c.input_bus("status", STATUS_WIDTH)
    arith_blocked = c.input("arith_blocked")
    request_present = c.input("request_present")

    # Vector check: both constants are detected, neither is substituted.
    vector_ok = _equal_constant(c, vector, INTERNAL_VECTOR)
    vector_141 = _equal_constant(c, vector, EXTERNAL_VECTOR)
    unsupported = not1(c, vector_ok)

    # Shared stop policy of InterruptDelivery/SupervisorBlock.
    arithmetic = or2(c, signal[21], signal[22])
    control = or2(c, signal[20], signal[14])
    stop_internal, stop_control = status[2], status[3]
    arith_stop = or2(c, stop_internal, stop_control)
    halt_arithmetic = and2(c, arith_stop, not1(c, arith_blocked))
    halt_control = and2(c, control, stop_control)
    halt_non_arithmetic = mux2(c, control, stop_internal, halt_control)
    halt = mux2(c, arithmetic, halt_non_arithmetic, halt_arithmetic)

    # Entry/latch gating.  The latch output is a value, not stored state.
    selected_vector = and2(c, request_present, vector_ok)
    entry_enable = and2(c, selected_vector, not1(c, halt))
    halt_entry = and2(c, selected_vector, halt)
    latch = tuple(and2(c, bit, entry_enable) for bit in signal)

    c.output("vector_ok", vector_ok)
    c.output("vector_141", vector_141)
    c.output("unsupported_vector", unsupported)
    c.output("arithmetic", arithmetic)
    c.output("control", control)
    c.output("halt", halt)
    c.output("entry_enable", entry_enable)
    c.output("halt_entry", halt_entry)
    c.output_bus("latch_cause", latch)
    return c


def make_inputs(vector, signal, status, arith_blocked, request_present=True):
    """Complete input map for ``Circuit.evaluate`` (also used in X/Z tests)."""
    if type(arith_blocked) not in (bool, int) or arith_blocked not in (0, 1):
        raise ValueError("arith_blocked must be a single bit")
    if (type(request_present) not in (bool, int)
            or request_present not in (0, 1)):
        raise ValueError("request_present must be a single bit")
    inputs = {}
    inputs.update(bus_inputs("vector", VECTOR_WIDTH, vector))
    inputs.update(bus_inputs("signal", SIGNAL_WIDTH, signal))
    inputs.update(bus_inputs("status", STATUS_WIDTH, status))
    inputs["arith_blocked"] = int(arith_blocked)
    inputs["request_present"] = int(request_present)
    return inputs


def _bit(outputs, name):
    level = outputs[name]
    if level not in (Logic.ZERO, Logic.ONE):
        raise ValueError(f"Output {name} is not deterministic: {level!r}")
    return 1 if level is Logic.ONE else 0


def _decision(outputs, vector):
    return {
        "vector": vector,
        "vector_ok": _bit(outputs, "vector_ok"),
        "vector_141": _bit(outputs, "vector_141"),
        "unsupported_vector": _bit(outputs, "unsupported_vector"),
        "arithmetic": _bit(outputs, "arithmetic"),
        "control": _bit(outputs, "control"),
        "halt": _bit(outputs, "halt"),
        "entry_enable": _bit(outputs, "entry_enable"),
        "halt_entry": _bit(outputs, "halt_entry"),
        "latch_cause": bus_value(outputs, "latch_cause", SIGNAL_WIDTH),
        "timing_status": TIMING_STATUS,
    }


def probe(vector=INTERNAL_VECTOR, signal=0, status=0, arith_blocked=True, *,
          request_present=True, circuit=None):
    """Evaluate one decision; pass ``circuit`` to reuse a built network."""
    circuit = build_circuit() if circuit is None else circuit
    if not isinstance(circuit, Circuit):
        raise TypeError("circuit must be a netlist.Circuit")
    outputs = circuit.evaluate(
        make_inputs(vector, signal, status, arith_blocked, request_present))
    return _decision(outputs, vector)


class InterruptDeliveryNetlist:
    """Observe-only cross-check of the delivery NAND graph.

    No canonical bank is borrowed or mutated: each comparison constructs its
    own private supervisor/controller pair and compares the resulting outcome
    with the output of this object's circuit.
    """

    def __init__(self):
        self.circuit = build_circuit()
        self.reset()

    # ------------------------------------------------------------ observation
    def reset(self):
        """Clear comparison observations only; the circuit is left intact."""
        self._compared = 0
        self._mismatches = []
        self._cases = []
        self._outcomes = {
            name: 0 for name in ("delivered", "halted", "unsupported", "idle")
        }
        return self

    def probe(self, vector=INTERNAL_VECTOR, signal=0, status=0,
              arith_blocked=True, request_present=True):
        return probe(vector, signal, status, arith_blocked,
                     request_present=request_present, circuit=self.circuit)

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

    # -------------------------------------------------------------- comparisons
    @staticmethod
    def _call_canonical(action):
        try:
            return "delivered", action()
        except UnsupportedDelivery:
            return "unsupported", None
        except SupervisorHalt:
            return "halted", None

    @staticmethod
    def _expected(outcome, vector, signal, stop):
        expected = {
            "vector_ok": int(vector == INTERNAL_VECTOR),
            "vector_141": int(vector == EXTERNAL_VECTOR),
            "unsupported_vector": int(vector != INTERNAL_VECTOR),
            "arithmetic": int(bool(stop["arithmetic"])),
            "control": int(bool(stop["control"])),
            "halt": int(bool(stop["halt"])),
            "entry_enable": 0,
            "halt_entry": 0,
            "latch_cause": 0,
        }
        if outcome == "delivered":
            expected["entry_enable"] = 1
            # The exact bus value handed to accept_internal_interrupt, which
            # enter_internal offers to the GRP latch.
            expected["latch_cause"] = signal
        elif outcome == "halted":
            expected["halt_entry"] = 1
        return expected

    def _record(self, case, outcome, vector, signal, expected, observed,
                fields=COMPARE_FIELDS):
        self._outcomes[outcome] = self._outcomes.get(outcome, 0) + 1
        compared = {}
        for field in fields:
            want, got = expected[field], observed[field]
            compared[field] = {"expected": want, "observed": got}
            self._compared += 1
            if want != got:
                self._mismatches.append({
                    "case": case, "outcome": outcome, "vector": vector,
                    "field": field, "expected": want, "observed": got,
                })
        record = {
            "case": case, "outcome": outcome, "vector": vector,
            "signal": signal, "fields": compared,
        }
        self._cases.append(record)
        return record

    def compare_signal(self, signal, *, vector=INTERNAL_VECTOR,
                       source="internal", return_word=0o100,
                       saved_flags=0x300, status=0, arith_blocked=True):
        """Compare one explicit signal/return/flags triple."""
        supervisor = SupervisorBlock()
        supervisor.status = status
        supervisor.arithmetic_stop_blocked = arith_blocked
        delivery = InterruptDelivery(supervisor=supervisor)
        stop = supervisor.stop_decision(signal)
        observed = self.probe(vector=vector, signal=signal, status=status,
                              arith_blocked=arith_blocked)
        outcome, _ = self._call_canonical(
            lambda: delivery.deliver_signal(
                signal, return_word, saved_flags, vector=vector, source=source))
        expected = self._expected(outcome, vector, signal, stop)
        return self._record(f"signal:{source}:0x{signal:X}", outcome, vector,
                            signal, expected, observed)

    def compare_fault(self, fault, *, status=0, arith_blocked=True):
        """Compare a source-shaped ``ProtectionFault`` descriptor."""
        if not isinstance(fault, ProtectionFault):
            raise TypeError("fault must be a ProtectionFault")
        supervisor = SupervisorBlock()
        supervisor.status = status
        supervisor.arithmetic_stop_blocked = arith_blocked
        delivery = InterruptDelivery(supervisor=supervisor)
        vector, signal = fault.vector, fault.cause
        stop = supervisor.stop_decision(signal)
        observed = self.probe(vector=vector, signal=signal, status=status,
                              arith_blocked=arith_blocked)
        outcome, _ = self._call_canonical(lambda: delivery.deliver_fault(fault))
        expected = self._expected(outcome, vector, signal, stop)
        return self._record(f"fault:{fault.reason}:0x{signal:X}", outcome,
                            vector, signal, expected, observed)

    def compare_controller(self, source, bits, *, status=0,
                           arith_blocked=True, acknowledge=True,
                           return_word=0o100, saved_flags=0x300, mask=None):
        """Compare one controller-selected main/peripheral/external request."""
        if source not in (MAIN, PERIPHERAL, EXTERNAL):
            raise ValueError(f"unknown interrupt source: {source!r}")
        supervisor = SupervisorBlock()
        supervisor.status = status
        supervisor.arithmetic_stop_blocked = arith_blocked
        delivery = InterruptDelivery(supervisor=supervisor,
                                     acknowledge=acknowledge)
        controller = delivery.controller
        if source == MAIN:
            controller.raise_main(bits)
        elif source == PERIPHERAL:
            controller.set_external_mask(PERIPHERAL_INTERRUPT)
            controller.set_peripheral_mask(bits if mask is None else mask)
            controller.raise_peripheral(bits)
        else:
            controller.set_external_mask(bits if mask is None else mask)
            controller.raise_external(bits)

        request = controller.peek()
        if request is None:
            # No request is an explicit idle observation, not a silent skip.
            vector, signal = None, 0
            outcome = "idle"
            observed = self.probe(vector=INTERNAL_VECTOR, signal=signal,
                                  status=status, arith_blocked=arith_blocked,
                                  request_present=False)
            expected = {"entry_enable": 0, "latch_cause": 0}
            fields = ("entry_enable", "latch_cause")
        else:
            vector, signal = request.vector, request.bits
            stop = supervisor.stop_decision(signal)
            observed = self.probe(vector=vector, signal=signal, status=status,
                                  arith_blocked=arith_blocked)
            outcome, _ = self._call_canonical(
                lambda: delivery.deliver_interrupt(
                    return_word=return_word, saved_flags=saved_flags))
            expected = self._expected(outcome, vector, signal, stop)
            fields = COMPARE_FIELDS
        record = self._record(f"controller:{source}:0x{bits:X}", outcome,
                              vector, signal, expected, observed, fields)
        record["controller"] = {
            "pending": controller.pending(source),
            "acknowledge_argument": acknowledge,
        }
        return record

    # ------------------------------------------------------------------ report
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
            "vectors": {
                "internal": INTERNAL_VECTOR,
                "external": EXTERNAL_VECTOR,
                "delivered": INTERNAL_VECTOR,
                "rejected": [EXTERNAL_VECTOR],
            },
            "network": {
                "vector_check": "NAND XNOR against 0x140 and 0x141",
                "cause_latch": "48-bit value gated by entry_enable (no storage)",
                "stop_decision": "arithmetic/control policy from M17 bits 2/3",
                "entry_enable": "request_present & vector_ok & !halt",
                "timing": "zero-delay topological, no ns claim",
            },
            "ack_retain_owner": "InterruptController",
            "guest_handler": "not executed",
            "scope": ("observe/reference NAND graph; canonical controller and "
                      "supervisor remain the only state owners"),
            "sources": [
                "chips/interrupt_delivery.py",
                "chips/supervisor_block.py",
                "chips/interrupt_controller.py",
                "chips/protection.py",
                "chips/netlist.py",
            ],
        }


__all__ = [
    "ASSUMPTIONS", "BLOCK", "COMPARE_FIELDS", "EXTERNAL_VECTOR",
    "INTERNAL_VECTOR", "PART", "SCHEMA", "SECTIONS_PER_PACKAGE",
    "SIGNAL_WIDTH", "STATUS_WIDTH", "TIMING_STATUS", "UNMODELLED",
    "VECTOR_WIDTH", "InterruptDeliveryNetlist", "UnsupportedNetlistVector",
    "build_circuit", "check_vector", "make_inputs", "probe",
]
