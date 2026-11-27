"""Consolidated timing report over every explicit NAND netlist block.

This is an aggregation layer, not a second simulator and not a second netlist
source.  :func:`collect_circuits` builds each circuit with the builder function
exported by its owning module, and every depth/path/slack/stage number is
delegated to :mod:`timing_paths` (which in turn delegates the headline arrival
to :class:`timing.TimedCircuit`).

The two report levels are deliberately separate:

* :func:`timing_report` reports only what the caller declares.  With no
  ``GateTiming`` objects every nanosecond field is ``None`` and the status is
  ``"unknown"``; no "typical" delay is invented and no clock period is assumed.
* :func:`scenario_report` performs explicit arithmetic with a caller-supplied
  per-gate delay.  Every gate gets an ``"assumption: ..."`` source label.  A
  positive slack there is not evidence that a clock frequency is achievable.

``write_json`` writes deterministic, create-only JSON and never adds a
timestamp.
"""
from __future__ import annotations

from collections.abc import Mapping
import json
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from address_unit import build_address_circuit  # noqa: E402
from alu_block import build_alu_circuit  # noqa: E402
from decode_block import build_decode_circuit  # noqa: E402
from floating_block import (  # noqa: E402
    build_barrel_shifter,
    build_exponent_compare,
    build_mantissa_flags,
)
from frontend import build_halfword_circuit, build_kh_circuit  # noqa: E402
from memory_block import build_mapping_circuit  # noqa: E402
from microcode_block import build_microcode_circuit  # noqa: E402
from netlist import (  # noqa: E402
    Circuit,
    build_adder,
    build_control_checker,
    build_control_former,
)
from pipeline_block import build_pipeline_circuit  # noqa: E402
from supervisor_block import build_supervisor_circuit  # noqa: E402
import timing_paths  # noqa: E402
from timing import GateTiming  # noqa: E402
from uvu_block import build_uvu_circuit  # noqa: E402

SCHEMA = "besm6-timing-report-v1"
SCENARIO_SCHEMA = "besm6-timing-scenario-v1"

# 10, 15 and 20 MHz respectively; these are inputs to arithmetic, not a claim.
DEFAULT_PERIODS_NS = (100.0, 66.67, 50.0)

# Stable id -> (real builder, owning label).  Gate counts and depths are never
# stored here: they are read from the Circuit returned by the builder.
CIRCUIT_BUILDERS = {
    "adder15": (lambda: build_adder(15), "netlist.build_adder(15)"),
    "adder48": (lambda: build_adder(48), "netlist.build_adder(48)"),
    "adder52": (lambda: build_adder(52), "netlist.build_adder(52)"),
    "control-former": (build_control_former, "netlist.build_control_former"),
    "control-checker": (build_control_checker, "netlist.build_control_checker"),
    "alu52": (build_alu_circuit, "alu_block.build_alu_circuit"),
    "address": (build_address_circuit, "address_unit.build_address_circuit"),
    "fetch-halfword": (build_halfword_circuit, "frontend.build_halfword_circuit"),
    "fetch-kh": (build_kh_circuit, "frontend.build_kh_circuit"),
    "decode": (build_decode_circuit, "decode_block.build_decode_circuit"),
    "supervisor": (build_supervisor_circuit,
                   "supervisor_block.build_supervisor_circuit"),
    "bak-brz": (build_pipeline_circuit, "pipeline_block.build_pipeline_circuit"),
    "microcode": (build_microcode_circuit,
                  "microcode_block.build_microcode_circuit"),
    "io-uvu": (build_uvu_circuit, "uvu_block.build_uvu_circuit"),
    "memory-mapping": (build_mapping_circuit, "memory_block.build_mapping_circuit"),
    "exponent-compare": (build_exponent_compare,
                         "floating_block.build_exponent_compare"),
    "mantissa-flags": (build_mantissa_flags,
                       "floating_block.build_mantissa_flags"),
    "barrel-shift41": (build_barrel_shifter,
                       "floating_block.build_barrel_shifter"),
}

BASE_ASSUMPTIONS = (
    "Only supplied timing.GateTiming objects are used; no default, datasheet "
    "or 'typical' gate delay is substituted.",
    "Without a complete declared timing set every nanosecond field is None and "
    "timing_status is 'unknown' or 'partial', never zero.",
    "timing_report supplies no period_ns: slack_ns, required_stages and stages "
    "stay None and no clock frequency is assumed. Use scenario_report for "
    "explicit period arithmetic.",
    "gates and depth are structural values of the explicit NAND netlist; they "
    "are not a performance estimate.",
    "Path, slack and stage calculations are delegated to chips/timing_paths.py, "
    "which is the single analysis implementation.",
)

UNMODELLED = tuple(timing_paths.UNMODELLED) + (
    "folded/behavioural Python datapaths are not part of the explicit gate graph",
    "package, connector and backplane routing",
    "scan/test paths, asynchronous inputs and metastability",
    "microcode/ROM access time and device firmware durations",
)

SCENARIO_ASSUMPTIONS = (
    "Every gate is assigned the same caller-supplied delay; the label starts "
    "with 'assumption:' and is not a datasheet value.",
    "The numbers are arithmetic on the assumed delay and the requested period; "
    "they are not evidence that the corresponding clock is physically "
    "achievable.",
    "10/15/20 MHz are represented by 100/66.67/50 ns periods; a positive slack "
    "in any row does not certify that row.",
    "No separate min/max corners, setup/hold, clock-tree jitter, I/O or memory "
    "timing are included unless supplied as penalties; none are supplied here.",
)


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


def _builder_label(circuit_id):
    source = CIRCUIT_BUILDERS.get(circuit_id)
    return source[1] if source is not None else None


def collect_circuits():
    """Build one fresh instance of every registered explicit circuit.

    Returns a dict keyed by stable id.  Each entry contains the real
    ``netlist.Circuit`` object, its owning builder label, structural gate count
    and maximum logic depth.  The circuits themselves come from the module
    builders; no gate count or depth is hard-coded in this registry.
    """
    registry = {}
    for circuit_id in sorted(CIRCUIT_BUILDERS):
        builder, source = CIRCUIT_BUILDERS[circuit_id]
        circuit = builder()
        if not isinstance(circuit, Circuit):
            raise TypeError(f"{source} did not return a netlist.Circuit")
        resources = circuit.resources()
        registry[circuit_id] = {
            "id": circuit_id,
            "builder": source,
            "circuit": circuit,
            "circuit_name": circuit.name,
            "gates": len(circuit.gates),
            "depth": resources["max_logic_depth"],
        }
    return registry


def _row_from_value(circuit_id, value):
    """Normalise one registry value to ``(id, builder, Circuit)``."""
    if isinstance(value, Circuit):
        return (circuit_id,
                _builder_label(circuit_id) or _builder_label(value.name),
                value)
    if isinstance(value, Mapping):
        circuit = value.get("circuit")
        if not isinstance(circuit, Circuit):
            raise TypeError(
                f"circuits[{circuit_id!r}] must contain a netlist.Circuit")
        builder = value.get("builder")
        if builder is not None and not isinstance(builder, str):
            raise TypeError(
                f"circuits[{circuit_id!r}]['builder'] must be a string or None")
        return (circuit_id,
                builder if builder is not None else _builder_label(circuit_id),
                circuit)
    raise TypeError(
        f"circuits[{circuit_id!r}] must be a netlist.Circuit or a registry entry")


def _normalise_circuits(circuits):
    """Return sorted ``(id, builder, Circuit)`` rows with unique ids."""
    if circuits is None:
        return [
            (circuit_id, entry["builder"], entry["circuit"])
            for circuit_id, entry in sorted(collect_circuits().items())
        ]
    rows = []
    if isinstance(circuits, Circuit):
        rows.append((circuits.name, _builder_label(circuits.name), circuits))
    elif isinstance(circuits, Mapping):
        for circuit_id, value in circuits.items():
            if not isinstance(circuit_id, str) or not circuit_id:
                raise TypeError("Circuit id must be a non-empty string")
            rows.append(_row_from_value(circuit_id, value))
    else:
        if isinstance(circuits, (str, bytes, bytearray)):
            raise TypeError(
                "circuits must be a mapping, an iterable of circuits, or None")
        try:
            items = list(circuits)
        except TypeError as exc:
            raise TypeError(
                "circuits must be a mapping, an iterable of circuits, or None"
            ) from exc
        for item in items:
            if isinstance(item, Circuit):
                circuit_id = item.name
                rows.append((circuit_id, _builder_label(circuit_id), item))
            elif isinstance(item, Mapping):
                circuit = item.get("circuit")
                if not isinstance(circuit, Circuit):
                    raise TypeError(
                        "Each circuit entry must contain a netlist.Circuit")
                circuit_id = item.get("id") or circuit.name
                if not isinstance(circuit_id, str) or not circuit_id:
                    raise TypeError("Circuit id must be a non-empty string")
                builder = item.get("builder")
                if builder is not None and not isinstance(builder, str):
                    raise TypeError("Circuit builder must be a string or None")
                rows.append((circuit_id, builder, circuit))
            else:
                raise TypeError(
                    "Each iterable item must be a netlist.Circuit or an entry")

    seen = set()
    for circuit_id, _builder, _circuit in rows:
        if circuit_id in seen:
            raise ValueError(f"Duplicate circuit id: {circuit_id!r}")
        seen.add(circuit_id)
    return sorted(rows, key=lambda row: row[0])


def _timings_for(gate_timings, circuit_id, circuit, single):
    """Resolve one circuit's GateTiming iterable without inventing entries."""
    if gate_timings is None:
        return None
    if isinstance(gate_timings, Mapping):
        if circuit_id in gate_timings:
            return gate_timings[circuit_id]
        # Accept the netlist name as an alias for callers that key by name.
        return gate_timings.get(circuit.name)
    if callable(gate_timings):
        return gate_timings(circuit_id, circuit)
    if isinstance(gate_timings, (str, bytes, bytearray)):
        raise TypeError(
            "gate_timings must be None, a mapping, a callable, or a timing "
            "sequence for a single circuit")
    if not single:
        raise TypeError(
            "A bare gate_timings sequence is ambiguous for several circuits; "
            "supply a mapping keyed by circuit id")
    return gate_timings


def _aggregate_status(statuses):
    """Conservative status for a set of circuit statuses."""
    if not statuses:
        return "empty"
    if all(status == "known" for status in statuses):
        return "known"
    if all(status == "unknown" for status in statuses):
        return "unknown"
    return "partial"


def timing_report(circuits=None, gate_timings=None):
    """Static timing report for explicit circuits, with no assumed delays.

    ``circuits`` is ``None`` (all registered circuits), a mapping id -> Circuit
    or registry entry, a single Circuit, or an iterable of those.  ``gate_timings``
    is ``None``, a mapping id -> per-gate ``GateTiming`` iterable, a callable
    ``(id, circuit)``, or a bare iterable when exactly one circuit is supplied.

    No period is taken, so ``slack_ns``/``required_stages``/``stages`` are
    ``None`` by construction.  Use :func:`scenario_report` for explicit period
    arithmetic.
    """
    rows = _normalise_circuits(circuits)
    single = len(rows) == 1
    entries = []
    statuses = []
    total_gates = 0

    for circuit_id, builder, circuit in rows:
        timings = _timings_for(gate_timings, circuit_id, circuit, single)
        data = timing_paths.report(circuit, timings)
        statuses.append(data["timing_status"])
        total_gates += data["gates"]
        entries.append({
            "id": circuit_id,
            "builder": builder,
            "circuit": data["circuit"],
            "gates": data["gates"],
            "depth": data["depth"],
            "timing_status": data["timing_status"],
            "worst_path_ns": data["worst_path_ns"],
            "path_delay_ns": data["path_delay_ns"],
            "worst_path": data["worst_path"],
            "period_ns": None,
            "stage_budget_ns": None,
            "slack_ns": None,
            "required_stages": None,
            "stages": None,
            "timing_sources": data["timing_sources"],
            "unknown_gate_indices": data["unknown_gate_indices"],
            "assumptions": data["assumptions"],
            "unmodelled": data["unmodelled"],
        })

    assumptions = list(BASE_ASSUMPTIONS)
    if not entries:
        assumptions.append(
            "No circuits were supplied: the report is empty, not a zero-delay "
            "result.")
    return {
        "schema": SCHEMA,
        "scope": ("static structural/path report over explicit NAND circuits; "
                  "only supplied GateTiming objects are used and no clock is "
                  "claimed"),
        "timing_status": _aggregate_status(statuses),
        "circuit_count": len(entries),
        "gates": total_gates,
        "period_ns": None,
        "clock_frequency_claimed": False,
        "frequency_proof": False,
        "circuits": entries,
        "assumptions": assumptions,
        "unmodelled": list(UNMODELLED),
    }


def _assumption_source(source):
    """Enforce an explicit assumption label on every scenario GateTiming."""
    if not isinstance(source, str):
        raise TypeError("source must be a string")
    text = source.strip()
    if not text:
        raise ValueError("source must not be empty")
    if text.lower().startswith("assumption"):
        return text
    return f"assumption: {text}"


def _assumption_scenarios(rows):
    """Relabel timing_paths scenario rows as assumptions, keeping its status."""
    labelled = []
    for row in rows:
        item = dict(row)
        item["timing_paths_status"] = item.get("timing_status")
        item["timing_status"] = "assumption"
        item["basis"] = "assumption"
        labelled.append(item)
    return labelled


def scenario_report(period_ns=100, gate_delay_ns=None,
                    source="assumption: uniform per-gate scenario; not a datasheet"):
    """Explicit scenario arithmetic over all registered circuits.

    Every gate gets ``GateTiming(gate_delay_ns, source=labelled_source)``.  The
    source label is forced to start with ``"assumption"`` and every entry is
    marked ``timing_status="assumption"``.  This is not a frequency proof and
    does not upgrade any circuit to a declared datasheet timing.

    ``period_ns=100`` is 10 MHz; 66.67 ns is 15 MHz and 50 ns is 20 MHz.  The
    per-circuit table evaluates all three periods regardless of the primary
    period.
    """
    period = _real(period_ns, "period_ns", positive=True)
    if gate_delay_ns is None:
        raise ValueError(
            "scenario_report requires an explicit gate_delay_ns assumption")
    delay = _real(gate_delay_ns, "gate_delay_ns")
    label = _assumption_source(source)

    registry = collect_circuits()
    entries = []
    total_gates = 0
    for circuit_id, entry in sorted(registry.items()):
        circuit = entry["circuit"]
        timings = [GateTiming(delay_ns=delay, source=label)
                   for _ in circuit.gates]
        data = timing_paths.report(circuit, timings, period_ns=period,
                                   periods_ns=DEFAULT_PERIODS_NS)
        total_gates += data["gates"]
        entries.append({
            "id": circuit_id,
            "builder": entry["builder"],
            "circuit": data["circuit"],
            "gates": data["gates"],
            "depth": data["depth"],
            "basis": "assumption",
            "timing_status": "assumption",
            # timing_paths' label-based status for the assumption labels; it
            # is not promoted to a datasheet claim.
            "timing_paths_status": data["timing_status"],
            "scenario_only": True,
            "frequency_proof": False,
            "gate_delay_ns": delay,
            "gate_timing_source": label,
            "timing_sources": data["timing_sources"],
            "period_ns": data["period_ns"],
            "frequency_mhz": 1000.0 / data["period_ns"],
            "stage_budget_ns": data["stage_budget_ns"],
            "worst_path_ns": data["worst_path_ns"],
            "path_delay_ns": data["path_delay_ns"],
            "worst_path": data["worst_path"],
            "slack_ns": data["slack_ns"],
            "required_stages": data["required_stages"],
            "stages": data["stages"],
            "frequency_scenarios": _assumption_scenarios(
                data["frequency_scenarios"]),
            "assumptions": data["assumptions"],
            "unmodelled": data["unmodelled"],
        })

    assumptions = list(SCENARIO_ASSUMPTIONS)
    assumptions.append(
        f"Each of the {total_gates} gates uses delay_ns={delay:g} with "
        f"source={label!r}.")
    return {
        "schema": SCENARIO_SCHEMA,
        "scope": ("explicit scenario arithmetic over explicit NAND circuits; "
                  "assumed per-gate delays only, not a frequency proof"),
        "basis": "assumption",
        "timing_status": "assumption",
        "scenario_only": True,
        "frequency_proof": False,
        "period_ns": period,
        "frequency_mhz": 1000.0 / period,
        "gate_delay_ns": delay,
        "gate_timing_source": label,
        "circuit_count": len(entries),
        "gates": total_gates,
        "circuits": entries,
        "assumptions": assumptions,
        "unmodelled": list(UNMODELLED) + [
            "any real part/gate delay (the scenario delay is an assumption)"],
    }


def write_json(path, report):
    """Write a deterministic JSON report to a new file, never overwriting.

    The serialization uses ``sort_keys=True`` and LF newlines; no timestamp or
    other run-dependent field is added.  An existing target raises
    ``FileExistsError``.  Serialization is attempted before the file is opened,
    so an unserializable report cannot leave a partial file behind.
    """
    target = Path(path)
    text = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True,
                      allow_nan=False) + "\n"
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
    return target
