"""Generate the ``besm6-timing-v1`` document from netlist blocks and chip specs.

This module is a generator, not a second timing engine.  Structural paths come
from the explicit NAND circuits registered by :mod:`machine_netlist`; every
delay/slack/stage calculation is delegated to :mod:`timing_paths`, whose
headline arrival is in turn delegated to :class:`timing.TimedCircuit`.

The default document contains no nanoseconds at all.  A NAND netlist says
nothing about a datasheet propagation delay, so without caller-supplied
``timing.GateTiming`` objects:

* every path delay, setup/hold/skew/margin and slack is ``null`` with status
  ``unknown``;
* ``summary.max_frequency_hz`` and ``summary.meets_target`` are ``null``;
* the K565RU5 memory section reports only the AC fields that the attached spec
  actually contains, with their own statuses.

A uniform-delay scenario is included only when the caller supplies
``scenario_gate_delay_ns`` explicitly.  It is delegated to
:func:`timing_report.scenario_report`, so every gate label starts with
``assumption:`` and the result is not a frequency proof.

``export`` writes deterministic, create-only JSON and never adds a timestamp.
"""
from __future__ import annotations

from collections.abc import Mapping
import json
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import machine_netlist  # noqa: E402
import timing_paths  # noqa: E402
import timing_report  # noqa: E402
from timing import GateTiming  # noqa: E402

SCHEMA = "besm6-timing-v1"
GENERATED_FROM = "netlist+chip_specs"
DESIGN = "besm6-k155"
MEMORY_SPEC_ID = "k565ru5"
NAND_SPEC_ID = "k155la3"

DEFAULT_TARGET_HZ = 10_000_000.0
# 10, 15 and 20 MHz expressed as periods.  These are arithmetic inputs, not a
# claim that any of those clocks can be distributed or achieved.
DEFAULT_PERIODS_NS = (100.0, 66.67, 50.0)
DEFAULT_SCENARIO_SOURCE = (
    "assumption: uniform per-gate scenario; not a datasheet")

CONDITIONS = {
    "temperature_c": 25,
    "voltage_v": 5.0,
    "load_pf": 50,
    "corner": "max",
    "basis": "assumption: analysis conditions, not datasheet test points",
}

UNMODELLED = tuple(timing_report.UNMODELLED) + (
    "placed/routed hardware, package parasitics and board-level qualification",
    "DRAM controller state machines and memory arbitration",
)


def _real(value, name, *, positive=False):
    """Validate a finite real number and return it as float."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(
            f"{name} must be a real number, not {type(value).__name__}")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    if positive and result <= 0:
        raise ValueError(f"{name} must be positive")
    if not positive and result < 0:
        raise ValueError(f"{name} must be non-negative")
    return result


def _optional_ns(value, name):
    """Return ``None`` unchanged; otherwise a validated non-negative number."""
    if value is None:
        return None
    return _real(value, name)


def _unknown_ns(status="unknown", source_quality="not_specified"):
    return {
        "value": None,
        "status": status,
        "source_quality": source_quality,
    }


def _unknown_delay():
    return {
        "min": None,
        "typ": None,
        "max": None,
        "status": "unknown",
        "source_quality": "not_specified",
        "sources": [],
    }


def _unknown_slack():
    return {
        "min": None,
        "typ": None,
        "max": None,
        "status": "unknown",
        "source_quality": "not_specified",
    }


def _source_quality(labels):
    """Conservative field quality inferred from GateTiming source labels.

    A label such as ``datasheet:`` is not an independent audit, so it is never
    promoted to ``primary`` here.  Only ``analog`` labels keep the analog
    status; assumed labels stay ``estimate``.
    """
    if not labels:
        return "not_specified"
    lowered = [label.strip().lower() for label in labels]
    if any("assumption" in label or "estimate" in label
           for label in lowered):
        return "estimate"
    if any("analog" in label for label in lowered):
        return "analog"
    if any(("datasheet" in label or "secondary" in label
            or "passport" in label or "tu " in label)
           for label in lowered):
        return "secondary"
    return "not_specified"


def _penalty(value, name):
    """A per-path penalty is either explicitly supplied or unknown."""
    if value is None:
        return _unknown_ns()
    amount = _real(value, name)
    return {
        "value": amount,
        "status": "assumption",
        "source_quality": "estimate",
        "source": f"assumption: caller-supplied {name}",
    }


def _spec_path(directory, spec_id):
    return Path(directory) / f"{spec_id}.json"


def _load_spec(directory, spec_id):
    path = _spec_path(directory, spec_id)
    if not path.is_file():
        raise FileNotFoundError(f"chip spec not found: {path}")
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: chip spec must be a JSON object")
    if raw.get("schema") != "besm6-chip-spec-v1":
        raise ValueError(f"{path}: invalid chip-spec schema")
    return raw


def _load_optional_spec(directory, spec_id):
    path = _spec_path(directory, spec_id)
    if not path.is_file():
        return None
    return _load_spec(directory, spec_id)


def _grade_values(raw):
    """Extract only the named speed-grade numbers from a delay object."""
    if not isinstance(raw, dict):
        return {}
    result = {}
    for grade in ("Б", "В", "Г", "Д"):
        value = raw.get(grade)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            result[grade] = float(value)
    return result


def _grade_delay(raw, name):
    """A grade-dependent delay with no single value of its own."""
    values = _grade_values(raw)
    if not values:
        return _unknown_ns(status="not_specified")
    return {
        "value": None,
        "by_grade": values,
        "status": "secondary",
        "source_quality": "secondary",
        "note": f"{name} is grade-dependent; no single value is asserted",
    }


def _memory_section(spec):
    delays = spec.get("delays") or {}
    constraints = spec.get("constraints") or {}
    electrical = spec.get("electrical") or {}
    functions = spec.get("functions") or []
    package = spec.get("package") or {}

    tcac = _grade_delay(delays.get("tcac_ns"), "tCAC")
    tdf = _grade_delay(delays.get("tdf_ns"), "tDF")

    trc_raw = delays.get("trc_ns")
    trc_values = _grade_values(trc_raw)
    if trc_values:
        trc_grade = next(iter(trc_values))
        trc = {
            "value": trc_values[trc_grade],
            "by_grade": trc_values,
            "status": (trc_raw.get("status")
                       if isinstance(trc_raw, dict) else "secondary"),
            "source_quality": "secondary",
            "source": (trc_raw.get("source")
                       if isinstance(trc_raw, dict) else None),
            "note": "tRC is a secondary 2164A/RU3-class method, not a "
                    "K565RU5 passport value",
        }
    else:
        trc = _unknown_ns(status="not_specified")

    page_mode = delays.get("page_mode") or {}
    page_report = {
        "supported": None,
        "status": "unknown",
        "source_quality": "estimate",
        "basis": page_mode.get("supported"),
        "note": "page mode is analog-2164A-only and is not asserted for "
                "K565RU5",
    }

    constraint_report = {}
    for name in ("setup_ns", "hold_ns", "tasr_ns", "trah_ns",
                 "tasc_ns", "tcah_ns"):
        constraint_report[name] = _unknown_ns(status="not_specified")
    constraint_report["note"] = constraints.get("note")

    organization = None
    if functions and isinstance(functions[0], dict):
        organization = functions[0].get("organization")

    return {
        "part": "K565RU5",
        "part_id": spec.get("id"),
        "designation": spec.get("designation"),
        "spec_part": spec.get("part"),
        "package": {
            "type": package.get("type"),
            "pin_count": package.get("pin_count"),
            "pinout_status": package.get("pinout_status"),
        },
        "organization": organization,
        "grades": ["Б", "В", "Г", "Д"],
        "grade": None,
        "grade_status": "not_selected",
        "speed_grade_map": delays.get("speed_grade_map") or {},
        "tcac_ns": tcac,
        "tdf_ns": tdf,
        "trac_ns": _unknown_ns(status="not_specified"),
        "trc_ns": trc,
        "tras_ns": _unknown_ns(status="not_specified"),
        "trp_ns": _unknown_ns(status="not_specified"),
        "tcas_ns": _unknown_ns(status="not_specified"),
        "trcd_ns": _unknown_ns(status="not_specified"),
        "refresh": {
            "rows": delays.get("refresh_rows"),
            "interval_ms": delays.get("refresh_interval_ms"),
            "status": "secondary",
            "source_quality": "secondary",
        },
        "page_mode": page_report,
        "constraints": constraint_report,
        "voltage_v": electrical.get("vcc_nominal_v"),
        "confidence": spec.get("confidence"),
        "status": spec.get("status"),
        "notes": spec.get("notes"),
        "sources": list(spec.get("sources") or []),
    }


def _path_records(blocks):
    """Flatten block circuits into stable path rows, sorted by path id."""
    rows = []
    seen = set()
    for block in blocks:
        for circuit in block["circuits"]:
            path_id = f"{block['id']}.{circuit.name}"
            if path_id in seen:
                raise ValueError(f"Duplicate timing path id: {path_id!r}")
            seen.add(path_id)
            rows.append({
                "id": path_id,
                "block": block["id"],
                "block_status": block["status"],
                "block_title": block["title"],
                "builder": block["builder_name"],
                "owners": list(block["owners"]),
                "circuit": circuit,
                "circuit_name": circuit.name,
                "gates": len(circuit.gates),
            })
    return sorted(rows, key=lambda row: row["id"])


def _resolve_timings(gate_timings, path_ids):
    """Validate the mapping envelope; per-sequence checks stay in timing_paths."""
    if gate_timings is None:
        return {}
    if not isinstance(gate_timings, Mapping):
        raise TypeError(
            "gate_timings must be None or a mapping path_id -> GateTiming "
            "iterable")
    bad_keys = [key for key in gate_timings if not isinstance(key, str)]
    if bad_keys:
        raise TypeError("gate_timings keys must be non-empty path-id strings")
    unknown = sorted(set(gate_timings) - set(path_ids))
    if unknown:
        raise ValueError(f"Unknown timing path id(s): {', '.join(unknown)}")
    resolved = {}
    for key, value in gate_timings.items():
        if value is None or isinstance(value, (str, bytes, bytearray)):
            # Leave invalid shapes to timing_paths, which raises a precise
            # TypeError.  Generators are materialized so min/typ/max can be
            # evaluated more than once.
            resolved[key] = value
        else:
            try:
                resolved[key] = tuple(value)
            except TypeError:
                resolved[key] = value
    return resolved


def _path_frequency_rows(periods_ns):
    rows = []
    for period in periods_ns:
        rows.append({
            "period_ns": period,
            "frequency_hz": 1_000_000_000.0 / period,
            "frequency_mhz": 1000.0 / period,
            "basis": "assumption",
            "status": "assumption",
            "source": f"assumption: period scenario {period:g} ns",
        })
    return rows


def _delay_from_reports(circuit, timings, maximum):
    """Return the min/typ/max path delay triple for declared timings."""
    minimum = timing_paths.report(
        circuit, timings, corner=timing_paths.CORNER_MIN)
    nominal = timing_paths.report(
        circuit, timings, corner=timing_paths.CORNER_NOMINAL)
    return (
        minimum["path_delay_ns"],
        nominal["path_delay_ns"],
        maximum["path_delay_ns"],
    )


def _path_entry(row, timings, period_ns, penalties, penalty_complete):
    circuit = row["circuit"]
    maximum = timing_paths.report(circuit, timings)
    status = maximum["timing_status"]
    worst = maximum["worst_path"]

    if status == "known":
        delay_min, delay_typ, delay_max = _delay_from_reports(
            circuit, timings, maximum)
        labels = sorted(maximum["timing_sources"])
        delay = {
            "min": delay_min,
            "typ": delay_typ,
            "max": delay_max,
            "status": "known",
            "source_quality": _source_quality(labels),
            "sources": labels,
        }
    else:
        delay = _unknown_delay()

    setup = dict(penalties["setup_ns"])
    hold = dict(penalties["hold_ns"])
    skew = dict(penalties["skew_ns"])
    margin = dict(penalties["margin_ns"])

    if delay["status"] == "known" and penalty_complete:
        overhead = (setup["value"] + skew["value"] + margin["value"])
        slack = {
            "min": period_ns - delay["max"] - overhead,
            "typ": period_ns - delay["typ"] - overhead,
            "max": period_ns - delay["min"] - overhead,
            "status": "known",
            "source_quality": "estimate",
        }
        result = "pass" if slack["min"] >= 0 else "fail"
    else:
        slack = _unknown_slack()
        result = "unknown"

    if worst is None:
        start = None
        end = None
        elements = 0
    else:
        wires = worst["wires"]
        start = wires[0] if wires else None
        end = worst["output"]
        elements = worst["gate_count"]

    return {
        "id": row["id"],
        "block": row["block"],
        "block_status": row["block_status"],
        "block_title": row["block_title"],
        "builder": row["builder"],
        "owners": row["owners"],
        "circuit": row["circuit_name"],
        "gates": row["gates"],
        "depth": maximum["depth"],
        "start": start,
        "end": end,
        "elements": elements,
        "delay_ns": delay,
        "setup_ns": setup,
        "hold_ns": hold,
        "skew_ns": skew,
        "margin_ns": margin,
        "slack_ns": slack,
        "result": result,
        "timing_status": status,
    }


def _aggregate_status(paths):
    if not paths:
        return "unknown"
    known = sum(1 for path in paths
                if path["delay_ns"]["status"] == "known")
    if known == len(paths):
        return "known"
    if known == 0:
        return "unknown"
    return "partial"


def _violations(paths, memory):
    rows = []
    for path in paths:
        if path["result"] == "unknown":
            rows.append({
                "type": "setup",
                "path": path["id"],
                "status": "unknown",
                "detail": ("no declared delay/complete penalty data; slack is "
                           "not computed"),
            })
        elif path["result"] == "fail":
            rows.append({
                "type": "setup",
                "path": path["id"],
                "status": "fail",
                "detail": (f"worst slack {path['slack_ns']['min']:.3f} ns is "
                           "negative at the target period"),
            })
    rows.append({
        "type": "memory_ac",
        "path": "memory.k565ru5",
        "status": "unknown",
        "detail": ("K565RU5 tRAC/tRAS/tRP/tCAS/tRCD and /RAS//CAS address "
                   "setup/hold are absent from the attached excerpt"),
    })
    if memory.get("page_mode", {}).get("status") != "known":
        rows.append({
            "type": "memory_page_mode",
            "path": "memory.k565ru5",
            "status": "unknown",
            "detail": "page mode is analog-2164A-only and is not asserted",
        })
    return rows


def _summary(paths, target_hz, period_ns, penalty_complete):
    total = len(paths)
    pass_count = sum(1 for path in paths if path["result"] == "pass")
    fail_count = sum(1 for path in paths if path["result"] == "fail")
    unknown_count = sum(1 for path in paths if path["result"] == "unknown")
    all_known = total > 0 and all(
        path["delay_ns"]["status"] == "known" for path in paths)

    worst = None
    max_frequency = None
    meets_target = None
    frequency_status = "unknown"
    if all_known and penalty_complete:
        worst = max(path["delay_ns"]["max"] for path in paths)
        if worst > 0:
            max_frequency = 1_000_000_000.0 / worst
            meets_target = max_frequency >= target_hz
            frequency_status = "known"
        else:
            # An explicit zero delay makes 1/delay unbounded; do not emit inf.
            frequency_status = "not_applicable"

    return {
        "worst_path_ns": worst,
        "max_frequency_hz": max_frequency,
        "meets_target": meets_target,
        "paths_pass": pass_count,
        "paths_fail": fail_count,
        "paths_unknown": unknown_count,
        "paths_total": total,
        "timing_status": _aggregate_status(paths),
        "frequency_status": frequency_status,
        "target_hz": target_hz,
        "clock_period_ns": period_ns,
    }


def _unknowns(paths):
    values = [
        "KR1554LA3 attached tPLH/tPHL remain null; no per-gate min/typ/max "
        "timing set is attached to the NAND netlists. The historical "
        "K155LA3 max-only TTL values are not reused for CMOS.",
        "KR1554LA3 secondary tpd <=6.5/8 ns (Cn=50 pF, Up=4.5 V) and the "
        "unconditioned 8.5 ns figure are not merged or attached as gate "
        "delays; timingStatus stays unknown, not a timing closure.",
        "K155TM2 setup/hold and clock-to-Q are not attached to any path",
        "K565RU5 tRAC/tRAS/tRP/tCAS/tRCD and /RAS//CAS address setup/hold are "
        "missing from the available datasheet excerpt",
        "K565RU5 page mode is analog-2164A-only and remains unasserted",
        "clock-tree skew/jitter, interconnect and board routing are absent",
    ]
    if any(path["delay_ns"]["status"] != "known" for path in paths):
        values.append(
            "not every netlist path has declared GateTiming; its delay, slack "
            "and the machine frequency remain unknown")
    return values


def _assumptions(scenario_included):
    values = [
        "Paths are the structural worst paths of the explicit "
        "machine_netlist NAND circuits; elements is the gate count on the "
        "selected path.",
        "Only caller-supplied timing.GateTiming objects produce nanoseconds; "
        "chip_specs are never converted into typical or datasheet gate delays.",
        "Without a complete declared timing set every delay, setup/hold/skew/"
        "margin and slack field is null and unknown, never zero.",
        "K155/1533 delays are not substituted by 74xx values unless the "
        "source label itself is marked analog.",
        "setup/hold/skew/margin stay unknown unless explicitly supplied by "
        "the caller; no chip-spec or typical value is inserted.",
        "slack_ns and path result use period - delay - setup - skew - margin; "
        "hold_ns is reported but no separate hold-time check is implemented.",
        "max_frequency_hz and meets_target are reported only when every path "
        "has declared delay data and all four penalties are supplied; they "
        "are period arithmetic, not a physical clock claim.",
        "100/66.67/50 ns are 10/15/20 MHz period scenarios and do not assert "
        "an achievable or distributable clock.",
        "25 C, 5.0 V, 50 pF and the max corner are analysis assumptions, not "
        "datasheet test conditions.",
        "DRAM AC fields are kept in the separate memory section and are not "
        "mixed into logic path slack.",
    ]
    if scenario_included:
        values.append(
            "scenario_report uses one explicit uniform gate_delay_ns with an "
            "assumption: source label; it is not datasheet evidence.")
    else:
        values.append(
            "No scenario_gate_delay_ns was supplied, so no uniform-delay "
            "scenario is included.")
    return values


def _sources(memory_spec, nand_spec):
    sources = []
    for spec in (nand_spec, memory_spec):
        if not spec:
            continue
        for source in spec.get("sources") or []:
            if isinstance(source, str) and source and source not in sources:
                sources.append(source)
    return sources


def build_timing(
    chip_specs_dir=None,
    target_hz=DEFAULT_TARGET_HZ,
    scenario_gate_delay_ns=None,
    scenario_source=DEFAULT_SCENARIO_SOURCE,
    gate_timings=None,
    setup_ns=None,
    hold_ns=None,
    skew_ns=None,
    margin_ns=None,
    gate_delay_ns=None,
):
    """Build the ``besm6-timing-v1`` document.

    Parameters
    ----------
    chip_specs_dir:
        Directory with ``k565ru5.json`` and, optionally, ``k155la3.json``.
    target_hz:
        Design clock target used for path slack.  Default 10 MHz (100 ns).
        The value is an input, not a measured or verified capability.
    scenario_gate_delay_ns:
        When supplied, include an explicitly assumed uniform per-gate
        scenario built by :func:`timing_report.scenario_report`.  ``0`` is an
        explicit zero-delay declaration, not a default.
    scenario_source:
        Source text for the scenario.  It is forced to start with
        ``assumption:`` by the existing scenario report.
    gate_timings:
        Optional mapping ``path_id -> iterable of timing.GateTiming``.  Paths
        omitted from the mapping stay unknown.  Supplying a complete mapping
        is the only way path delays become numeric.
    setup_ns, hold_ns, skew_ns, margin_ns:
        Optional caller-supplied per-path penalties.  ``None`` means unknown;
        no value is inferred from chip specs.  All four must be supplied for
        slack, result pass/fail, max frequency and meets_target to be computed.
    gate_delay_ns:
        Alias for ``scenario_gate_delay_ns`` matching the existing
        ``scenario_report(gate_delay_ns=...)`` spelling.  Supplying both names
        is an error.
    """
    target = _real(target_hz, "target_hz", positive=True)
    period_ns = 1_000_000_000.0 / target

    if gate_delay_ns is not None:
        if scenario_gate_delay_ns is not None:
            raise ValueError(
                "supply only one of scenario_gate_delay_ns and gate_delay_ns")
        scenario_gate_delay_ns = gate_delay_ns

    penalties = {
        "setup_ns": _penalty(setup_ns, "setup_ns"),
        "hold_ns": _penalty(hold_ns, "hold_ns"),
        "skew_ns": _penalty(skew_ns, "skew_ns"),
        "margin_ns": _penalty(margin_ns, "margin_ns"),
    }
    penalty_complete = all(
        item["value"] is not None for item in penalties.values())

    if scenario_gate_delay_ns is not None:
        delay = _real(scenario_gate_delay_ns, "scenario_gate_delay_ns")
    else:
        delay = None

    directory = (Path(chip_specs_dir) if chip_specs_dir is not None
                 else HERE.parent / "chip_specs")
    memory_spec = _load_spec(directory, MEMORY_SPEC_ID)
    nand_spec = _load_optional_spec(directory, NAND_SPEC_ID)

    blocks = machine_netlist.collect()
    rows = _path_records(blocks)
    path_ids = [row["id"] for row in rows]
    supplied = _resolve_timings(gate_timings, path_ids)

    paths = []
    for row in rows:
        timings = supplied.get(row["id"])
        paths.append(_path_entry(
            row, timings, period_ns, penalties, penalty_complete))

    memory = _memory_section(memory_spec)
    summary = _summary(paths, target, period_ns, penalty_complete)

    scenario = None
    if delay is not None:
        # Existing implementation provides the assumption label enforcement,
        # the three-period table and the explicit non-proof scope.
        scenario = timing_report.scenario_report(
            period_ns=period_ns,
            gate_delay_ns=delay,
            source=scenario_source,
        )

    return {
        "schema": SCHEMA,
        "generated_from": GENERATED_FROM,
        "design": DESIGN,
        "clock": {
            "target_hz": target,
            "period_ns": period_ns,
            "period_status": "estimate",
            "target_status": "estimate",
            "target_source": "design target; not a datasheet or measured limit",
            "domains": [{
                "name": "cpu",
                "period_ns": period_ns,
                "skew_ns": _unknown_ns(),
                "jitter_ns": _unknown_ns(),
            }],
            "period_scenarios": _path_frequency_rows(DEFAULT_PERIODS_NS),
        },
        "conditions": dict(CONDITIONS),
        "paths": paths,
        "memory": memory,
        "violations": _violations(paths, memory),
        "summary": summary,
        "scenario_report": scenario,
        "unknowns": _unknowns(paths),
        "assumptions": _assumptions(scenario is not None),
        "unmodelled": list(UNMODELLED),
        "sources": _sources(memory_spec, nand_spec),
    }


def export(path, timing=None):
    """Write a deterministic timing document to a new file.

    ``timing`` defaults to a fresh :func:`build_timing` document.  The file is
    serialized before it is opened, so a bad document cannot leave a partial
    target.  An existing target raises ``FileExistsError``; no timestamp or
    other run-dependent field is added.
    """
    target = Path(path)
    document = build_timing() if timing is None else timing
    if not isinstance(document, Mapping):
        raise TypeError("timing document must be a mapping")
    text = json.dumps(
        document, ensure_ascii=False, indent=2, sort_keys=True,
        allow_nan=False) + "\n"
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
    return target
