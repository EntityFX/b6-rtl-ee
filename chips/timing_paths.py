"""Static timing paths and frequency budget over explicit NAND circuits.

This is a thin analysis layer over :class:`netlist.Circuit` and
:class:`timing.GateTiming`.  It does not introduce a second event simulator:
the headline path delay is delegated to
:meth:`timing.TimedCircuit.path_delay_ns`, and one acyclic pass is used only to
name the worst path and to report logic depth.

Only delays carried by the supplied ``GateTiming`` objects are used.  A
placeholder source (the ``GateTiming`` default is ``"unspecified"``) is not
silently converted to zero: the timing status becomes ``"unknown"`` (or
``"partial"`` when only some gates are declared) and every nanosecond result is
``None``.  A frequency scenario is arithmetic on a supplied period; it is not a
claim that a 10/20 MHz clock is physically achievable.

The public helpers are:

* :func:`path_delay_ns` - maximum arrival over all outputs;
* :func:`slack_ns` - period budget minus path delay and per-stage penalties;
* :func:`required_stages` - ideal balanced pipeline division of the path;
* :func:`frequency_scenarios` - budget table for several periods;
* :func:`report` - gates, depth, worst path, slack, stages and assumptions.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from netlist import Circuit  # noqa: E402
from timing import GateTiming, TimedCircuit  # noqa: E402


SCHEMA = "besm6-timing-paths-v1"

CORNER_MIN = "min"
CORNER_NOMINAL = "nominal"
CORNER_MAX = "max"
CORNERS = (CORNER_MIN, CORNER_NOMINAL, CORNER_MAX)

# Source labels that mean "no declared delay".  The list is deliberately
# conservative: an engineering guess is not a passport and must stay unknown.
PLACEHOLDER_SOURCES = frozenset({
    "", "none", "unspecified", "unknown", "default", "zero-default",
    "assumed", "assume", "estimate", "estimated", "engineering-assumption",
    "placeholder",
})

UNMODELLED = (
    "interconnect and wire delay",
    "fan-out-dependent gate delay and drive strength",
    "clock-tree distribution and jitter (only the supplied skew_ns is used)",
    "real register setup/hold and clock-to-Q (only the supplied setup_ns is used)",
    "temperature/voltage corners beyond supplied min/max fields",
    "DRAM RAS/CAS/refresh and external I/O timing",
    "crosstalk, power delivery and board qualification",
)

BASE_ASSUMPTIONS = (
    "Only supplied timing.GateTiming objects are used; no default, datasheet "
    "or 'typical' delay is invented.",
    "timing_status is label-based: a placeholder source such as 'unspecified' "
    "or 'assumed' makes the result unknown, not zero.",
    "A declared source with delay_ns=0.0 is treated as an explicit zero-delay "
    "declaration; it is not evidence that a real gate has zero delay.",
    "One delay per NAND gate; the circuit is acyclic and gates are in "
    "topological order.",
    "slack_ns = period_ns - setup_ns - skew_ns - margin_ns - path_delay_ns; "
    "setup/skew/margin are per-stage penalties.",
    "required_stages = max(1, ceil(path_delay_ns / (period_ns - setup_ns - "
    "skew_ns - margin_ns))) for an ideal balanced division; it does not choose "
    "register boundaries or model unequal stage delays.",
    "depth is the maximum output logic depth; worst_path.depth is the gate "
    "count on the selected path (maximum arrival when timing is known, "
    "maximum logic depth otherwise).",
    "Frequency scenarios are arithmetic from the supplied periods; they do not "
    "assert that a clock is physically achievable.",
)


@dataclass(frozen=True)
class _Analysis:
    circuit: Circuit
    gates: int
    depth: int
    timing_status: str
    unknown_gates: tuple[int, ...]
    source_counts: dict
    delays_ns: tuple[float, ...] | None
    path_delay_ns: float | None
    worst_path: dict | None
    output_delays_ns: dict | None


def _real(value, name, *, positive=False):
    """Validate a finite real number and return it as float."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a real number, not {type(value).__name__}")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    if positive and result <= 0:
        raise ValueError(f"{name} must be positive")
    if not positive and result < 0:
        raise ValueError(f"{name} must be non-negative")
    return result


def _overhead_ns(setup_ns, skew_ns, margin_ns):
    setup = _real(setup_ns, "setup_ns")
    skew = _real(skew_ns, "skew_ns")
    margin = _real(margin_ns, "margin_ns")
    return setup + skew + margin


def _check_corner(corner):
    if corner not in CORNERS:
        raise ValueError(f"corner must be one of {CORNERS}, not {corner!r}")
    return corner


def _check_circuit(circuit):
    if not isinstance(circuit, Circuit):
        raise TypeError("circuit must be a netlist.Circuit")
    return circuit


def _timing_tuple(circuit, gate_timings):
    """Return a validated tuple of GateTiming, or None when not supplied."""
    if gate_timings is None:
        return None
    if isinstance(gate_timings, (str, bytes, bytearray)):
        raise TypeError("gate_timings must be an iterable of timing.GateTiming")
    try:
        timings = tuple(gate_timings)
    except TypeError as exc:
        raise TypeError(
            "gate_timings must be an iterable of timing.GateTiming") from exc
    if len(timings) != len(circuit.gates):
        raise ValueError(
            f"gate_timings has {len(timings)} entries for "
            f"{len(circuit.gates)} gates; one entry per gate is required")
    for index, timing in enumerate(timings):
        if not isinstance(timing, GateTiming):
            raise TypeError(
                f"gate_timings[{index}] is not timing.GateTiming")
        _real(timing.delay_ns, f"gate_timings[{index}].delay_ns")
        if timing.delay_min_ns is not None:
            _real(timing.delay_min_ns,
                  f"gate_timings[{index}].delay_min_ns")
        if timing.delay_max_ns is not None:
            _real(timing.delay_max_ns,
                  f"gate_timings[{index}].delay_max_ns")
        if (timing.delay_min_ns is not None
                and timing.delay_max_ns is not None
                and timing.delay_min_ns > timing.delay_max_ns):
            raise ValueError(
                f"gate_timings[{index}]: delay_min_ns exceeds delay_max_ns")
        if not isinstance(timing.source, str):
            raise TypeError(
                f"gate_timings[{index}].source must be a string")
    return timings


def _source_declared(source):
    return source.strip().lower() not in PLACEHOLDER_SOURCES


def _timing_status(timings, gate_count):
    if gate_count == 0:
        return "known", (), {"<no gates>": 0}
    if timings is None:
        return "unknown", tuple(range(gate_count)), {"<not supplied>": gate_count}
    source_counts = {}
    unknown = []
    for index, timing in enumerate(timings):
        label = timing.source.strip() or "<empty>"
        source_counts[label] = source_counts.get(label, 0) + 1
        if not _source_declared(timing.source):
            unknown.append(index)
    if not unknown:
        status = "known"
    elif len(unknown) == gate_count:
        status = "unknown"
    else:
        status = "partial"
    return status, tuple(unknown), source_counts


def _corner_delay(timing, corner):
    if corner == CORNER_MAX:
        value = (timing.delay_max_ns if timing.delay_max_ns is not None
                 else timing.delay_ns)
    elif corner == CORNER_MIN:
        value = (timing.delay_min_ns if timing.delay_min_ns is not None
                 else timing.delay_ns)
    else:
        value = timing.delay_ns
    return float(value)


def _trace(circuit, delays_ns):
    """One acyclic pass: arrival, logic depth and predecessor pointers.

    ``delays_ns is None`` means timing is unknown; arrival values stay None and
    predecessors are chosen by logic depth only.
    """
    names = circuit._names  # netlist has no public wire-name accessor
    count = len(names)
    arrival = [0.0] * count if delays_ns is not None else [None] * count
    depth = [0] * count
    predecessor_gate = [None] * count
    predecessor_wire = [None] * count
    for gate_index, gate in enumerate(circuit.gates):
        a, b = gate.a.index, gate.b.index
        depth[gate.y.index] = max(depth[a], depth[b]) + 1
        predecessor_gate[gate.y.index] = gate_index
        if delays_ns is None:
            predecessor_wire[gate.y.index] = (
                gate.a if depth[a] >= depth[b] else gate.b)
        else:
            da, db = arrival[a], arrival[b]
            arrival[gate.y.index] = max(da, db) + delays_ns[gate_index]
            predecessor_wire[gate.y.index] = gate.a if da >= db else gate.b
    return arrival, depth, predecessor_gate, predecessor_wire


def _worst_path(circuit, arrival, depth, predecessor_gate, predecessor_wire,
                delays_ns, corner):
    outputs = list(circuit.outputs.items())
    if not outputs:
        return None
    if delays_ns is None:
        output_name, output_wire = max(
            outputs, key=lambda item: depth[item[1].index])
        criterion = "max_logic_depth"
        value = None
        basis = "unknown"
    else:
        output_name, output_wire = max(
            outputs, key=lambda item: (arrival[item[1].index],
                                       depth[item[1].index]))
        criterion = "max_arrival"
        value = arrival[output_wire.index]
        basis = corner

    gate_indices = []
    wire_names = [circuit._names[output_wire.index]]
    current = output_wire
    while predecessor_gate[current.index] is not None:
        gate_indices.append(predecessor_gate[current.index])
        current = predecessor_wire[current.index]
        wire_names.append(circuit._names[current.index])
    gate_indices.reverse()
    wire_names.reverse()
    return {
        "output": output_name,
        "delay_ns": value,
        "depth": len(gate_indices),
        "gate_count": len(gate_indices),
        "gate_indices": gate_indices,
        "wires": wire_names,
        "criterion": criterion,
        "delay_basis": basis,
    }


def _analyse(circuit, gate_timings, corner):
    _check_circuit(circuit)
    _check_corner(corner)
    timings = _timing_tuple(circuit, gate_timings)
    status, unknown, source_counts = _timing_status(
        timings, len(circuit.gates))

    delays = None
    if status == "known":
        source = timings if timings is not None else ()
        delays = tuple(_corner_delay(timing, corner) for timing in source)

    arrival, depth, predecessor_gate, predecessor_wire = _trace(
        circuit, delays)
    path_delay = None
    output_delays = None
    if delays is not None:
        path_delay = max(
            (arrival[wire.index] for wire in circuit.outputs.values()),
            default=0.0)
        output_delays = {
            name: arrival[wire.index]
            for name, wire in circuit.outputs.items()
        }
        # Delegate the headline recurrence to the existing timing engine.  No
        # events are scheduled; this is the same static arrival pass used by
        # TimedCircuit.path_delay_ns.
        adjusted = [
            GateTiming(delay_ns=delay, source=timing.source)
            for delay, timing in zip(delays, timings or ())
        ]
        canonical = TimedCircuit(
            circuit, gate_timing=adjusted).path_delay_ns()
        if not math.isclose(canonical, path_delay,
                            rel_tol=1e-12, abs_tol=1e-12):
            raise RuntimeError(
                "static arrival disagrees with TimedCircuit.path_delay_ns: "
                f"{path_delay!r} != {canonical!r}")

    return _Analysis(
        circuit=circuit,
        gates=len(circuit.gates),
        depth=max((depth[wire.index] for wire in circuit.outputs.values()),
                  default=0),
        timing_status=status,
        unknown_gates=unknown,
        source_counts=source_counts,
        delays_ns=delays,
        path_delay_ns=path_delay,
        worst_path=_worst_path(circuit, arrival, depth, predecessor_gate,
                               predecessor_wire, delays, corner),
        output_delays_ns=output_delays,
    )


def _period_tuple(periods_ns):
    if isinstance(periods_ns, (str, bytes, bytearray)):
        raise TypeError("periods_ns must be an iterable of real numbers")
    try:
        periods = tuple(periods_ns)
    except TypeError as exc:
        raise TypeError(
            "periods_ns must be an iterable of real numbers") from exc
    if not periods:
        raise ValueError("periods_ns must contain at least one period")
    return tuple(
        _real(period, f"periods_ns[{index}]", positive=True)
        for index, period in enumerate(periods))


def _assumptions(analysis, corner, period_supplied):
    assumptions = list(BASE_ASSUMPTIONS)
    assumptions.append(
        f"Delay corner '{corner}': max/min use delay_max_ns/delay_min_ns when "
        "present and fall back to delay_ns; nominal always uses delay_ns.")
    assumptions.append(
        "timing_status='known' means the caller supplied a non-placeholder "
        "source label; it is not an independent datasheet audit.")
    if analysis.timing_status == "unknown":
        assumptions.append(
            "No complete set of declared gate timings: path_delay_ns, "
            "slack_ns and required_stages are None, not zero.")
    elif analysis.timing_status == "partial":
        assumptions.append(
            f"{len(analysis.unknown_gates)} of {analysis.gates} gates have "
            "placeholder sources: the total path remains unknown.")
    if not period_supplied:
        assumptions.append(
            "No period_ns supplied: slack and stage count are not computed; "
            "no clock frequency is assumed.")
    return assumptions


def path_delay_ns(circuit, gate_timings, corner=CORNER_MAX):
    """Maximum static arrival over all outputs, in ns.

    Uses only the supplied ``timing.GateTiming`` delays.  Returns ``None`` when
    the timing status is ``"unknown"`` or ``"partial"``; it never substitutes
    zero for a missing datasheet.  ``corner='max'`` is the conservative budget
    default and falls back to ``delay_ns`` when ``delay_max_ns`` is absent.
    """
    return _analyse(circuit, gate_timings, corner).path_delay_ns


def slack_ns(circuit, gate_timings, period_ns, setup_ns=0, skew_ns=0,
             margin_ns=0, corner=CORNER_MAX):
    """Slack of the worst path against a single-stage period budget.

    ``slack = period - setup - skew - margin - path_delay``.  Returns ``None``
    when the path delay is unknown.  The penalties are per-stage numbers; they
    are not inferred from chip datasheets.
    """
    period = _real(period_ns, "period_ns", positive=True)
    overhead = _overhead_ns(setup_ns, skew_ns, margin_ns)
    analysis = _analyse(circuit, gate_timings, corner)
    if analysis.path_delay_ns is None:
        return None
    return period - overhead - analysis.path_delay_ns


def required_stages(circuit, gate_timings, period_ns, setup_ns=0, skew_ns=0,
                    margin_ns=0, corner=CORNER_MAX):
    """Ideal number of balanced pipeline stages for a period budget.

    Each stage gets ``stage_budget = period - setup - skew - margin``.  An ideal
    equal division needs ``ceil(path_delay / stage_budget)`` stages, with a
    minimum of one stage.  Returns ``None`` when the path delay is unknown and
    raises ``ValueError`` when the per-stage budget is not positive (no finite
    stage count can meet it).  Register placement and unequal stage delays are
    not modelled.
    """
    period = _real(period_ns, "period_ns", positive=True)
    overhead = _overhead_ns(setup_ns, skew_ns, margin_ns)
    stage_budget = period - overhead
    if stage_budget <= 0:
        raise ValueError(
            "period_ns does not exceed setup_ns + skew_ns + margin_ns; "
            "no finite stage count can meet the budget")
    analysis = _analyse(circuit, gate_timings, corner)
    if analysis.path_delay_ns is None:
        return None
    if analysis.path_delay_ns <= 0:
        return 1
    return max(1, math.ceil(analysis.path_delay_ns / stage_budget))


def _scenarios(analysis, periods, overhead, corner):
    scenarios = []
    for period in periods:
        stage_budget = period - overhead
        if analysis.path_delay_ns is None:
            slack = None
            stages = None
            meets = None
        else:
            slack = stage_budget - analysis.path_delay_ns
            meets = slack >= 0
            if stage_budget > 0:
                stages = (1 if analysis.path_delay_ns <= 0
                          else max(1, math.ceil(
                              analysis.path_delay_ns / stage_budget)))
            else:
                stages = None
        scenarios.append({
            "period_ns": period,
            "frequency_mhz": 1000.0 / period,
            "stage_budget_ns": stage_budget,
            "timing_status": analysis.timing_status,
            "path_delay_ns": analysis.path_delay_ns,
            "slack_ns": slack,
            "required_stages": stages,
            "meets_budget": meets,
        })
    assumptions = _assumptions(analysis, corner, period_supplied=True)
    assumptions.append(
        "Each scenario row evaluates its own period_ns; no single clock "
        "period is assumed.")
    return {
        "circuit": analysis.circuit.name,
        "corner": corner,
        "timing_status": analysis.timing_status,
        "path_delay_ns": analysis.path_delay_ns,
        "scope": ("period-budget arithmetic only; a positive slack is not a "
                  "claim that the corresponding clock is achievable"),
        "assumptions": assumptions,
        "scenarios": scenarios,
    }


def frequency_scenarios(circuit, gate_timings, periods_ns=(100, 66.67, 50),
                        setup_ns=0, skew_ns=0, margin_ns=0,
                        corner=CORNER_MAX):
    """Arithmetic frequency-budget scenarios for the supplied periods.

    The default periods are 100, 66.67 and 50 ns (nominally 10, 15 and 20 MHz),
    but these are only inputs.  A positive slack here does not assert that the
    corresponding clock is achievable: clock distribution, real register
    setup/hold, I/O and memory timing are unmodelled.
    """
    periods = _period_tuple(periods_ns)
    overhead = _overhead_ns(setup_ns, skew_ns, margin_ns)
    analysis = _analyse(circuit, gate_timings, corner)
    return _scenarios(analysis, periods, overhead, corner)


def report(circuit, gate_timings, period_ns=None, setup_ns=0, skew_ns=0,
           margin_ns=0, corner=CORNER_MAX, periods_ns=(100, 66.67, 50)):
    """Full timing-path/budget report.

    Always contains gate count, logic depth, the worst path, assumptions and a
    frequency-scenario table.  ``slack_ns``/``required_stages`` are present only
    as numbers when ``period_ns`` is supplied and the timing is known; otherwise
    they are ``None`` with an explanatory assumption.
    """
    analysis = _analyse(circuit, gate_timings, corner)
    overhead = _overhead_ns(setup_ns, skew_ns, margin_ns)
    periods = _period_tuple(periods_ns)

    period = None
    stage_budget = None
    slack = None
    stages = None
    if period_ns is not None:
        period = _real(period_ns, "period_ns", positive=True)
        stage_budget = period - overhead
        if analysis.path_delay_ns is not None:
            slack = stage_budget - analysis.path_delay_ns
            if stage_budget > 0:
                stages = (1 if analysis.path_delay_ns <= 0
                          else max(1, math.ceil(
                              analysis.path_delay_ns / stage_budget)))

    assumptions = _assumptions(analysis, corner,
                               period_supplied=period is not None)
    if period is not None and stage_budget is not None and stage_budget <= 0:
        assumptions.append(
            "period_ns does not exceed setup_ns + skew_ns + margin_ns: no "
            "finite stage count can meet the budget.")

    return {
        "schema": SCHEMA,
        "circuit": analysis.circuit.name,
        "scope": ("static path/budget analysis only; gate delays come from "
                  "the supplied GateTiming objects and no clock is claimed"),
        "gates": analysis.gates,
        "depth": analysis.depth,
        "worst_path_ns": analysis.path_delay_ns,
        "path_delay_ns": analysis.path_delay_ns,
        "worst_path": analysis.worst_path,
        "output_delays_ns": analysis.output_delays_ns,
        "timing_status": analysis.timing_status,
        "timing_sources": analysis.source_counts,
        "unknown_gate_indices": list(analysis.unknown_gates),
        "corner": corner,
        "period_ns": period,
        "stage_budget_ns": stage_budget,
        "slack_ns": slack,
        "required_stages": stages,
        "stages": stages,
        "frequency_scenarios": _scenarios(
            analysis, periods, overhead, corner)["scenarios"],
        "assumptions": assumptions,
        "unmodelled": list(UNMODELLED),
    }
