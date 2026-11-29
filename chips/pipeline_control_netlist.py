"""Explicit NAND observe/reference graph for logical pipeline control.

The graph in :func:`build_circuit` is one fresh acyclic ``Circuit`` that
proposes, at a logical ``step()`` boundary, the whole valid/ready decision of
:class:`pipeline_control.PipelineControl`:

* per-stage serviceability, oldest-first advance mask and structural/output/
  resource stall causes;
* one-entry inbox issue and its structural/dependency stalls;
* an A/Y/M/C/R youngest-writer scoreboard, bypass eligibility and the explicit
  ``(register, writer stage)`` forwarding proposals;
* retirement of the oldest stage and the flush/reset boundary proposals.

All circuit inputs are read-only observations of one private canonical
``PipelineControl`` state before the transition.  Nothing here clocks that
state: :class:`PipelineControlNetlist` delegates every transition to its own
private canonical instance and compares the NAND proposals with the canonical
``StepOutcome``/``FlushResult`` afterwards.  Submitting an operation clones it,
so an object owned by the caller is never mutated.

This is not БАК/БРЗ.  No command word, BRZ slot, RPK/PVR/SPOP/IZOP pulse, data
value or S7 attachment is modelled or replaced.  No gate delay, clock period,
frequency, pinout or package voltage is asserted; ``timing_status`` is
``"unknown"`` and ``verified`` is always ``False``.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import json
import random
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from netlist import (  # noqa: E402
    Circuit, Logic, and2, bus_inputs, mux2, not1, or2,
)
from pipeline_control import (  # noqa: E402
    PipelineControl, PipelineOp, REGISTERS, RESOURCES, TIMING_STATUS,
)

SCHEMA = "besm6-pipeline-control-netlist-v1"
BLOCK = "pipeline_control"
PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4

ASSUMPTIONS = (
    "One private canonical PipelineControl is the only owner of pipeline "
    "state; this NAND graph is an observe/reference proposal, not a second "
    "executor and not a second scoreboard.",
    "Valid/ready is expressed by stage and inbox occupancy at a logical "
    "boundary; lower stage index means younger and in-order single issue.",
    "Stage advance is evaluated oldest first from pre-step occupancy, "
    "resource/result availability and next-stage vacancy; a stall never "
    "drops an operation.",
    "The A/Y/M/C/R scoreboard is a NAND priority network that selects the "
    "youngest in-flight writer per register from observed stage write masks.",
    "Forwarding is proposed only from configured bypass stages with a ready "
    "result and an available caller-supplied resource indication.",
    "Flush is a binary boundary index: only stages below it (and optionally "
    "the inbox) are proposed for removal, while accepted writes are preserved.",
    "Proposed step/flush/reset signals are compared with canonical deltas; "
    "no proposed write is committed by this module.",
    "Operations handed in by a caller are cloned before entering the private "
    "controller, so caller-owned tags, masks and flags are never mutated.",
    "X/Z levels stay unknown in the NAND graph; an unknown output meeting a "
    "binary expectation is an explicit UnsupportedSignalError, never a zero.",
    "Only logical transitions are compared.  No physical timing, package "
    "pinout or measured part datum is claimed.",
)

UNMODELLED = (
    "physical number, latency and clocking of pipeline or BESM-6 stages",
    "gate delays, setup/hold, skew, fan-out and output loading",
    "certified part data, physical pinout, power and an electrical BOM",
    "operand data values, result bits and arithmetic unit behaviour",
    "the real БАК/БРЗ protocol (RPK/PVR/SPOP/IZOP), command word and BRZ slot",
    "memory mapping, protection and the actual memory request schedule",
    "stage/tag register widths and their physical storage cells",
    "branch target calculation, refetch policy and precise recovery",
    "interrupts, traps, exceptions and their precise observation points",
    "S7 boot or device coupling; this graph is not attached to S7",
    "a second controller, register bank or scoreboard (deliberately absent)",
)


class UnsupportedSignalError(RuntimeError):
    """An input name, level or comparison outside the supported four-state domain."""


@dataclass(frozen=True)
class OpSpec:
    """Immutable script description of one :class:`PipelineOp`."""

    tag: object
    reads: tuple = ()
    writes: tuple = ()
    kind: str = "generic"
    resource: str | None = None
    writes_memory: bool = False
    result_ready: bool = True

    def operation(self):
        return PipelineOp(
            tag=self.tag, reads=self.reads, writes=self.writes, kind=self.kind,
            resource=self.resource, writes_memory=self.writes_memory,
            result_ready=self.result_ready,
        )


@dataclass(frozen=True)
class Action:
    """One deterministic script action for the private controller."""

    kind: str
    value: object = None
    flag: object = None
    label: str = ""


def _validate_params(n_stages, registers, bypass_stages):
    if type(n_stages) is not int or n_stages < 1:
        raise ValueError("n_stages must be a positive integer")
    regs = tuple(registers)
    if not regs or any(not isinstance(name, str) or not name for name in regs):
        raise ValueError("register names must be non-empty strings")
    if len(set(regs)) != len(regs):
        raise ValueError("register names must be unique")
    if bypass_stages is None:
        bypass = (n_stages - 1,)
    else:
        bypass = tuple(bypass_stages)
        for index in bypass:
            if type(index) is not int or not 0 <= index < n_stages:
                raise ValueError("bypass stage outside 0..n_stages-1")
        bypass = tuple(sorted(set(bypass)))
    return n_stages, regs, bypass


def _flush_width(n_stages):
    return max(1, int(n_stages).bit_length())


def _or_tree(circuit, wires):
    current = tuple(wires)
    if not current:
        return circuit.zero
    while len(current) > 1:
        current = tuple(
            or2(circuit, current[i], current[i + 1])
            if i + 1 < len(current) else current[i]
            for i in range(0, len(current), 2)
        )
    return current[0]


def _greater_than_constant(circuit, bits, constant):
    """NAND comparator for ``value > constant``; bits are LSB first."""
    if type(constant) is not int or not 0 <= constant < (1 << len(bits)):
        raise ValueError("flush boundary does not fit the input bus")
    equal_higher = circuit.one
    greater = circuit.zero
    for position in range(len(bits) - 1, -1, -1):
        bit = bits[position]
        if (constant >> position) & 1:
            equal_higher = and2(circuit, equal_higher, bit)
        else:
            greater = or2(circuit, greater,
                          and2(circuit, equal_higher, bit))
            equal_higher = and2(circuit, equal_higher, not1(circuit, bit))
    return greater


def build_circuit(n_stages=4, registers=REGISTERS, bypass_stages=None):
    """Build a fresh acyclic NAND graph for one logical step boundary."""
    n_stages, regs, bypass = _validate_params(
        n_stages, registers, bypass_stages)
    c = Circuit("besm6-pipeline-control-netlist")

    inbox_valid = c.input("inbox_valid")
    inbox_accepted = c.input("inbox_accepted")
    inbox_read = c.input_bus("inbox_read", len(regs))
    retire_ready = c.input("retire_ready")
    resource_ready = {
        "au": c.input("resource_au"),
        "memory": c.input("resource_mem"),
    }
    flush_enable = c.input("flush_enable")
    flush_inbox = c.input("flush_inbox")
    flush_index = c.input_bus("flush_index", _flush_width(n_stages))
    reset_enable = c.input("reset_enable")

    stage_valid = tuple(c.input(f"s{index}_valid") for index in range(n_stages))
    stage_req_au = tuple(
        c.input(f"s{index}_resource_au") for index in range(n_stages))
    stage_req_mem = tuple(
        c.input(f"s{index}_resource_mem") for index in range(n_stages))
    stage_result = tuple(
        c.input(f"s{index}_result_ready") for index in range(n_stages))
    stage_accepted = tuple(
        c.input(f"s{index}_accepted") for index in range(n_stages))
    stage_write = {
        name: tuple(c.input(f"s{index}_w{name}") for index in range(n_stages))
        for name in regs
    }

    # Resource requirement is a per-stage operation property; a stage with no
    # resource indication is always serviceable on this axis.
    resource_ok = []
    serviceable = []
    last_stage = []
    result_required = []
    for index in range(n_stages):
        # mux2 selects its second data argument when the select is one.
        au_ok = mux2(c, stage_req_au[index], c.one, resource_ready["au"])
        mem_ok = mux2(c, stage_req_mem[index], c.one,
                      resource_ready["memory"])
        ok = and2(c, au_ok, mem_ok)
        resource_ok.append(ok)
        is_last = c.one if index == n_stages - 1 else c.zero
        last_stage.append(is_last)
        ready = and2(c, retire_ready, stage_result[index])
        result_required.append(ready)
        serviceable.append(and2(
            c, and2(c, stage_valid[index], ok),
            mux2(c, is_last, c.one, ready)))

    # Advance is computed oldest first; a younger stage may move only into a
    # free slot or behind a stage that vacates in the same step.
    advance = [None] * n_stages
    for index in range(n_stages - 1, -1, -1):
        if index == n_stages - 1:
            advance[index] = serviceable[index]
        else:
            advance[index] = and2(
                c, serviceable[index],
                or2(c, not1(c, stage_valid[index + 1]), advance[index + 1]))

    stall_stage = []
    stall_resource = []
    stall_output = []
    stall_structural = []
    for index in range(n_stages):
        blocked = and2(c, stage_valid[index], not1(c, advance[index]))
        resource_fail = and2(c, stage_valid[index],
                             not1(c, resource_ok[index]))
        output_fail = and2(
            c, and2(c, stage_valid[index], resource_ok[index]),
            and2(c, last_stage[index], not1(c, result_required[index])))
        structural_fail = and2(
            c, blocked, not1(c, or2(c, resource_fail, output_fail)))
        stall_stage.append(blocked)
        stall_resource.append(resource_fail)
        stall_output.append(output_fail)
        stall_structural.append(structural_fail)

    # Youngest-writer priority scan; an older writer cannot override a
    # younger one, and stage occupancy gates every write observation.
    writer = {}
    forwardable = []
    for index in range(n_stages):
        eligible = and2(
            c, c.one if index in bypass else c.zero,
            and2(c, stage_result[index], resource_ok[index]))
        forwardable.append(eligible)
    for name in regs:
        younger = c.zero
        per_stage = []
        for index in range(n_stages):
            writes = and2(c, stage_valid[index], stage_write[name][index])
            exclusive = and2(c, writes, not1(c, younger))
            per_stage.append(exclusive)
            younger = or2(c, younger, writes)
        writer[name] = tuple(per_stage)

    dependency = []
    forward = {}
    for position, name in enumerate(regs):
        blocked_by_reg = c.zero
        for index in range(n_stages):
            not_forwardable = and2(
                c, writer[name][index], not1(c, forwardable[index]))
            blocked_by_reg = or2(c, blocked_by_reg, not_forwardable)
        read_dep = and2(c, inbox_read[position], blocked_by_reg)
        dependency.append(read_dep)
    dependency_block = _or_tree(c, dependency)

    # Canonical issue sees stage 0 *after* the oldest-first shifts, so a
    # stage that vacates in this same boundary also frees the inbox.
    stage_zero_free = or2(c, not1(c, stage_valid[0]), advance[0])
    issue = and2(c, and2(c, inbox_valid, stage_zero_free),
                 not1(c, dependency_block))
    inbox_structural = and2(c, inbox_valid, not1(c, stage_zero_free))
    inbox_dependency = and2(c, and2(c, inbox_valid, stage_zero_free),
                            dependency_block)

    for name in regs:
        per_stage_forward = tuple(
            and2(c, and2(c, issue, and2(c, inbox_read[regs.index(name)],
                                        writer[name][index])),
                 forwardable[index])
            for index in range(n_stages)
        )
        forward[name] = per_stage_forward

    flush_stage = []
    flush_effect = []
    flush_preserve = []
    for index in range(n_stages):
        active = and2(c, flush_enable,
                      _greater_than_constant(c, flush_index, index))
        flush_stage.append(active)
        flush_effect.append(and2(
            c, and2(c, active, stage_valid[index]),
            not1(c, stage_accepted[index])))
        flush_preserve.append(and2(
            c, and2(c, active, stage_valid[index]), stage_accepted[index]))
    inbox_flush_active = and2(c, and2(c, flush_enable, flush_inbox),
                              inbox_valid)
    inbox_flush_effect = and2(c, inbox_flush_active,
                              not1(c, inbox_accepted))
    inbox_flush_preserve = and2(c, inbox_flush_active, inbox_accepted)

    # ── outputs ──────────────────────────────────────────────────────────────
    c.output("issue", issue)
    c.output("inbox_structural_stall", inbox_structural)
    c.output("inbox_dependency_stall", inbox_dependency)
    c.output("dependency_block", dependency_block)
    c.output("retire", advance[n_stages - 1])
    for index in range(n_stages):
        c.output(f"stage_serviceable{index}", serviceable[index])
        c.output(f"stage_advance{index}", advance[index])
        c.output(f"stage_stall{index}", stall_stage[index])
        c.output(f"stall_resource{index}", stall_resource[index])
        c.output(f"stall_output{index}", stall_output[index])
        c.output(f"stall_structural{index}", stall_structural[index])
    c.output("stall_resource_any", _or_tree(c, stall_resource))
    c.output("stall_output_any", _or_tree(c, stall_output))
    c.output("stall_structural_any", _or_tree(
        c, (*stall_structural, inbox_structural)))
    c.output("stall_dependency_any", inbox_dependency)
    for name in regs:
        c.output(f"dependency_{name}", dependency[regs.index(name)])
        c.output(f"forward_{name}", _or_tree(c, forward[name]))
        for index in range(n_stages):
            c.output(f"writer_{name}_s{index}", writer[name][index])
            c.output(f"forward_{name}_s{index}", forward[name][index])
    for index in range(n_stages):
        c.output(f"flush_stage{index}", flush_stage[index])
        c.output(f"flush_effect{index}", flush_effect[index])
        c.output(f"preserve{index}", flush_preserve[index])
    c.output("flush_inbox_effect", inbox_flush_effect)
    c.output("preserve_inbox", inbox_flush_preserve)
    reset_clear = and2(c, reset_enable, c.one)
    c.output("reset_clear", reset_clear)
    for index in range(n_stages):
        c.output(f"reset_clear_s{index}", reset_clear)
    return c


def _resource_map(circuit):
    raw = circuit.resources()
    packages = raw["quad_nand_packages"]
    return {
        "nand_gates": raw["nand_gates"],
        "packages": packages,
        "quad_nand_packages": packages,
        "depth": raw["max_logic_depth"],
        "max_logic_depth": raw["max_logic_depth"],
        "unused_nand_sections": raw["unused_nand_sections"],
        "sections_per_package": SECTIONS_PER_PACKAGE,
        "part": PART,
        "max_internal_input_loads": raw["max_internal_input_loads"],
        "scope": ("functional four-NAND package allocation, not an "
                  "electrically qualified BOM"),
    }


def resources(n_stages=4, registers=REGISTERS, bypass_stages=None):
    """Resource totals taken directly from a fresh NAND circuit."""
    return _resource_map(build_circuit(n_stages, registers, bypass_stages))


def step_output_names(n_stages=4, registers=REGISTERS):
    regs = tuple(registers)
    names = [
        "issue", "inbox_structural_stall", "inbox_dependency_stall",
        "dependency_block", "retire", "stall_resource_any",
        "stall_output_any", "stall_structural_any", "stall_dependency_any",
    ]
    for index in range(n_stages):
        names.extend((
            f"stage_serviceable{index}", f"stage_advance{index}",
            f"stage_stall{index}", f"stall_resource{index}",
            f"stall_output{index}", f"stall_structural{index}",
        ))
    for name in regs:
        names.append(f"dependency_{name}")
        names.append(f"forward_{name}")
        for index in range(n_stages):
            names.append(f"writer_{name}_s{index}")
            names.append(f"forward_{name}_s{index}")
    return tuple(names)


def flush_output_names(n_stages=4):
    names = []
    for index in range(n_stages):
        names.extend((f"flush_stage{index}", f"flush_effect{index}",
                      f"preserve{index}"))
    names.extend(("flush_inbox_effect", "preserve_inbox"))
    return tuple(names)


def reset_output_names(n_stages=4):
    return ("reset_clear",) + tuple(
        f"reset_clear_s{index}" for index in range(n_stages))


def logic_value(value):
    if isinstance(value, Logic):
        return value.value
    if type(value) is bool or type(value) is int:
        if value in (0, 1):
            return value
    if type(value) is str and value in ("0", "1"):
        return int(value)
    raise UnsupportedSignalError(f"not a binary logic level: {value!r}")


def snapshot_inputs(control, *, x_level=None, z_level=None):
    """Read-only observation of a canonical state as NAND circuit inputs."""
    if not isinstance(control, PipelineControl):
        raise TypeError("control must be a pipeline_control.PipelineControl")
    n_stages = control.n_stages
    regs = control.registers
    values = {
        "inbox_valid": int(control.inbox_valid),
        "inbox_accepted": int(control.inbox is not None and
                               control.inbox.write_accepted),
        "retire_ready": int(control.retire_ready),
        "resource_au": int(control.resource_ready("au")),
        "resource_mem": int(control.resource_ready("memory")),
        "flush_enable": 0,
        "flush_inbox": 0,
        "reset_enable": 0,
    }
    values.update(bus_inputs("flush_index", _flush_width(n_stages), 0))
    for index in range(n_stages):
        op = control.stage(index)
        values[f"s{index}_valid"] = int(op is not None)
        values[f"s{index}_resource_au"] = int(
            op is not None and op.resource == "au")
        values[f"s{index}_resource_mem"] = int(
            op is not None and op.resource == "memory")
        values[f"s{index}_result_ready"] = int(
            op is not None and op.result_ready)
        values[f"s{index}_accepted"] = int(
            op is not None and op.write_accepted)
        for name in regs:
            values[f"s{index}_w{name}"] = int(
                op is not None and name in op.writes)
    inbox = control.inbox
    read_mask = 0
    if inbox is not None:
        for position, name in enumerate(regs):
            if name in inbox.reads:
                read_mask |= 1 << position
    values.update(bus_inputs("inbox_read", len(regs), read_mask))
    if x_level is not None and z_level is not None:
        raise ValueError("Use either x_level or z_level, not both")
    for name, level in ((x_level, "X"), (z_level, "Z")):
        if name is None:
            continue
        if name not in values:
            raise UnsupportedSignalError(f"unknown circuit input: {name!r}")
        values[name] = level
    return values


step_inputs = snapshot_inputs


def flush_inputs(values, n_stages, stage_index, include_inbox):
    """Add explicit flush boundary bits to one observed input snapshot."""
    if type(stage_index) is not int or not 0 <= stage_index <= n_stages:
        raise ValueError("flush boundary outside 0..n_stages")
    if type(include_inbox) is not bool:
        raise TypeError("include_inbox must be bool")
    result = dict(values)
    result["flush_enable"] = 1
    result["flush_inbox"] = int(include_inbox)
    result.update(bus_inputs("flush_index", _flush_width(n_stages),
                             stage_index))
    return result


def reset_inputs(values):
    """Add the reset proposal to one observed input snapshot."""
    result = dict(values)
    result["reset_enable"] = 1
    return result


def _level(value):
    if value is Logic.ONE:
        return 1
    if value is Logic.ZERO:
        return 0
    if isinstance(value, Logic):
        return value.name
    raise UnsupportedSignalError(f"not a four-state NAND output: {value!r}")


def require_binary(field, expected, actual):
    """Refuse to compare an X/Z NAND output with a binary expectation."""
    if expected not in (0, 1) or actual not in (0, 1):
        raise UnsupportedSignalError(
            f"non-binary comparison in {field}: expected={expected!r}, "
            f"actual={actual!r}")


def evaluate_step(control, *, x_level=None, z_level=None,
                  n_stages=None, registers=None, bypass_stages=None):
    """Evaluate a fresh circuit on a read-only snapshot of ``control``."""
    if not isinstance(control, PipelineControl):
        raise TypeError("control must be a PipelineControl")
    n_stages = control.n_stages if n_stages is None else n_stages
    registers = control.registers if registers is None else registers
    bypass_stages = (control.bypass_stages if bypass_stages is None
                     else bypass_stages)
    circuit = build_circuit(n_stages, registers, bypass_stages)
    return circuit.evaluate(snapshot_inputs(
        control, x_level=x_level, z_level=z_level))


def _reference_step(values, n_stages, registers, bypass_stages):
    """Pure combinational statement of the boundary, without any state."""
    regs = tuple(registers)
    bypass = frozenset(bypass_stages)
    exp = {}
    valid = [values[f"s{i}_valid"] == 1 for i in range(n_stages)]
    req_au = [values[f"s{i}_resource_au"] == 1 for i in range(n_stages)]
    req_mem = [values[f"s{i}_resource_mem"] == 1 for i in range(n_stages)]
    result = [values[f"s{i}_result_ready"] == 1 for i in range(n_stages)]
    resource = {
        "au": values["resource_au"] == 1,
        "memory": values["resource_mem"] == 1,
    }
    retire = values["retire_ready"] == 1
    resource_ok = [
        (not req_au[i] or resource["au"]) and
        (not req_mem[i] or resource["memory"])
        for i in range(n_stages)
    ]
    serviceable = [
        valid[i] and resource_ok[i] and
        ((i == n_stages - 1 and retire and result[i]) or
         i != n_stages - 1)
        for i in range(n_stages)
    ]
    advance = [False] * n_stages
    for index in range(n_stages - 1, -1, -1):
        if not serviceable[index]:
            continue
        advance[index] = (index == n_stages - 1 or
                          not valid[index + 1] or advance[index + 1])
    for index in range(n_stages):
        resource_fail = valid[index] and not resource_ok[index]
        output_fail = (
            valid[index] and resource_ok[index] and
            index == n_stages - 1 and not (retire and result[index]))
        structural_fail = (valid[index] and not advance[index] and
                           not resource_fail and not output_fail)
        exp[f"stage_serviceable{index}"] = int(serviceable[index])
        exp[f"stage_advance{index}"] = int(advance[index])
        exp[f"stage_stall{index}"] = int(valid[index] and not advance[index])
        exp[f"stall_resource{index}"] = int(resource_fail)
        exp[f"stall_output{index}"] = int(output_fail)
        exp[f"stall_structural{index}"] = int(structural_fail)

    forwardable = [
        index in bypass and result[index] and resource_ok[index]
        for index in range(n_stages)
    ]
    for name in regs:
        position = regs.index(name)
        younger = False
        for index in range(n_stages):
            writes = valid[index] and values[f"s{index}_w{name}"] == 1
            exclusive = writes and not younger
            exp[f"writer_{name}_s{index}"] = int(exclusive)
            younger = younger or writes
        dep_reg = any(
            exp[f"writer_{name}_s{index}"] and not forwardable[index]
            for index in range(n_stages))
        exp[f"dependency_{name}"] = int(values[f"inbox_read{position}"] == 1
                                        and dep_reg)
    dependency = any(exp[f"dependency_{name}"] for name in regs)
    inbox_valid = values["inbox_valid"] == 1
    stage_zero_free = not valid[0] or advance[0]
    exp["dependency_block"] = int(dependency)
    exp["issue"] = int(inbox_valid and stage_zero_free and not dependency)
    exp["inbox_structural_stall"] = int(inbox_valid and not stage_zero_free)
    exp["inbox_dependency_stall"] = int(inbox_valid and stage_zero_free
                                        and dependency)
    for name in regs:
        position = regs.index(name)
        for index in range(n_stages):
            exp[f"forward_{name}_s{index}"] = int(
                bool(exp["issue"]) and values[f"inbox_read{position}"] == 1
                and bool(exp[f"writer_{name}_s{index}"])
                and forwardable[index])
        exp[f"forward_{name}"] = int(any(
            exp[f"forward_{name}_s{index}"] for index in range(n_stages)))
    exp["retire"] = int(advance[n_stages - 1])
    exp["stall_resource_any"] = int(any(
        exp[f"stall_resource{i}"] for i in range(n_stages)))
    exp["stall_output_any"] = int(any(
        exp[f"stall_output{i}"] for i in range(n_stages)))
    exp["stall_structural_any"] = int(any(
        exp[f"stall_structural{i}"] for i in range(n_stages)) or
        bool(exp["inbox_structural_stall"]))
    exp["stall_dependency_any"] = exp["inbox_dependency_stall"]
    return exp


def _canonical_step_expectation(values, before_tags, after_tags,
                                before_report, after_report, outcome,
                                n_stages, registers, bypass_stages):
    exp = _reference_step(values, n_stages, registers, bypass_stages)
    exp["issue"] = int(outcome.issued is not None)
    exp["retire"] = int(len(outcome.retired) == 1)
    for index in range(n_stages):
        if index < n_stages - 1:
            moved = (before_tags[index] is not None and
                     after_tags[index + 1] == before_tags[index])
        else:
            moved = (before_tags[index] is not None and
                     before_tags[index] in outcome.retired)
        exp[f"stage_advance{index}"] = int(moved)
        exp[f"stage_stall{index}"] = int(
            before_tags[index] is not None and not moved)
    for name in registers:
        for index in range(n_stages):
            exp[f"forward_{name}_s{index}"] = int(any(
                register == name and producer == before_tags[index]
                for _consumer, register, producer in outcome.forwarded))
        exp[f"forward_{name}"] = int(any(
            register == name for _consumer, register, _producer
            in outcome.forwarded))
    deltas = {
        cause: (after_report["stalls"]["by_cause"][cause] -
                before_report["stalls"]["by_cause"][cause])
        for cause in ("resource", "output", "structural", "dependency")
    }
    exp["stall_resource_any"] = int(deltas["resource"] > 0)
    exp["stall_output_any"] = int(deltas["output"] > 0)
    exp["stall_structural_any"] = int(deltas["structural"] > 0)
    exp["stall_dependency_any"] = int(deltas["dependency"] > 0)
    exp["inbox_dependency_stall"] = int(
        after_report["stalls"]["last_dependency_block"] is not None)
    return exp


def _canonical_flush_expectation(values, n_stages, stage_index,
                                 include_inbox, result):
    exp = {}
    for index in range(n_stages):
        exp[f"flush_stage{index}"] = int(index < stage_index)
        exp[f"flush_effect{index}"] = int(
            values.get(f"stage_tag{index}") in result.flushed)
        exp[f"preserve{index}"] = int(
            values.get(f"stage_tag{index}") in result.preserved)
    inbox_tag = values.get("inbox_tag")
    exp["flush_inbox_effect"] = int(inbox_tag is not None and
                                    inbox_tag == result.inbox_flushed)
    exp["preserve_inbox"] = int(inbox_tag is not None and
                                inbox_tag in result.preserved)
    return exp


class PipelineControlNetlist:
    """Observe one private canonical controller through the NAND graph.

    Every transition is delegated to the private ``PipelineControl`` created
    here.  Submitted operations are cloned, so the caller keeps sole ownership
    of its own objects and controller.
    """

    def __init__(self, *, n_stages=4, stage_names=None, registers=REGISTERS,
                 bypass_stages=None, reference=None):
        n_stages, regs, bypass = _validate_params(
            n_stages, registers, bypass_stages)
        if reference is not None and not callable(reference):
            raise TypeError("reference must be callable or None")
        self.n_stages = n_stages
        self.registers = regs
        self.bypass_stages = bypass
        self.control = PipelineControl(
            n_stages=n_stages, stage_names=stage_names, registers=regs,
            bypass_stages=bypass)
        self.circuit = build_circuit(n_stages, regs, bypass)
        self._reference = reference
        self._compared = 0
        self._mismatches = []
        self._submitted_order = []
        self._cancelled_tags = set()
        self._retired_order = []
        self.last_inputs = None
        self.last_outputs = None
        self.last_expected = None

    @property
    def compared(self):
        return self._compared

    @property
    def mismatches(self):
        return tuple(self._mismatches)

    def resources(self):
        return _resource_map(self.circuit)

    def _record(self, operation, field, expected, actual, detail=""):
        self._mismatches.append({
            "operation": operation,
            "field": field,
            "expected": expected,
            "actual": actual,
            "detail": detail,
            "index": len(self._mismatches),
        })

    def _compare(self, operation, field, expected, actual, detail=""):
        require_binary(field, expected, actual)
        self._compared += 1
        if expected != actual:
            self._record(operation, field, expected, actual, detail)
            return False
        return True

    def _compare_all(self, operation, names, expected, outputs):
        for name in names:
            self._compare(operation, name, expected[name], _level(outputs[name]),
                          operation)

    # --- delegated state transitions ----------------------------------------
    def submit(self, op):
        if not isinstance(op, PipelineOp):
            raise TypeError("submit expects a PipelineOp")
        # The canonical controller mutates forwarded/write_accepted on its
        # stored operation, so only a private clone may be handed to it.
        clone = replace(op, reads=frozenset(op.reads),
                        writes=frozenset(op.writes),
                        forwarded=dict(op.forwarded or {}))
        accepted = self.control.submit(clone)
        if accepted:
            self._submitted_order.append(clone.tag)
        return accepted

    def accept_write(self, tag):
        return self.control.accept_write(tag)

    def set_retire_ready(self, ready):
        self.control.retire_ready = ready

    def set_resource_ready(self, resource, ready):
        self.control.set_resource_ready(resource, ready)

    def set_result_ready(self, tag, ready):
        op = self.control.find(tag)
        if op is None:
            raise ValueError(f"unknown in-flight operation: {tag!r}")
        op.result_ready = ready

    def step(self):
        before = snapshot_inputs(self.control)
        before_tags = self.control.stage_tags()
        before_report = self.control.report()
        values = dict(before)
        for index in range(self.n_stages):
            op = self.control.stage(index)
            values[f"stage_tag{index}"] = None if op is None else op.tag
        values["inbox_tag"] = None if self.control.inbox is None \
            else self.control.inbox.tag
        outputs = self.circuit.evaluate(before)
        outcome = self.control.step()
        expected_outcome = (outcome if self._reference is None
                            else self._reference(outcome))
        if not isinstance(expected_outcome, type(outcome)):
            raise TypeError("reference must return a StepOutcome")
        after_tags = self.control.stage_tags()
        after_report = self.control.report()
        expected = _canonical_step_expectation(
            values, before_tags, after_tags, before_report, after_report,
            expected_outcome, self.n_stages, self.registers,
            self.bypass_stages)
        self._compare_all("step", step_output_names(
            self.n_stages, self.registers), expected, outputs)
        self.last_inputs = before
        self.last_outputs = outputs
        self.last_expected = expected
        self._retired_order.extend(outcome.retired)
        return outcome

    def flush_younger_than(self, stage_index, include_inbox=False,
                           reason="flush"):
        before = snapshot_inputs(self.control)
        values = dict(before)
        for index in range(self.n_stages):
            op = self.control.stage(index)
            values[f"stage_tag{index}"] = None if op is None else op.tag
        values["inbox_tag"] = None if self.control.inbox is None \
            else self.control.inbox.tag
        inputs = flush_inputs(before, self.n_stages, stage_index,
                              include_inbox)
        outputs = self.circuit.evaluate(inputs)
        result = self.control.flush_younger_than(
            stage_index, include_inbox=include_inbox, reason=reason)
        expected = _canonical_flush_expectation(
            values, self.n_stages, stage_index, include_inbox, result)
        self._compare_all("flush", flush_output_names(self.n_stages),
                          expected, outputs)
        self._cancelled_tags.update(result.flushed)
        if result.inbox_flushed is not None:
            self._cancelled_tags.add(result.inbox_flushed)
        self.last_inputs = inputs
        self.last_outputs = outputs
        self.last_expected = expected
        return result

    def flush_branch(self, stage_index, include_inbox=True):
        return self.flush_younger_than(
            stage_index, include_inbox=include_inbox, reason="branch")

    def flush_all(self, reason="flush"):
        return self.flush_younger_than(
            self.n_stages, include_inbox=True, reason=reason)

    def reset(self):
        before = snapshot_inputs(self.control)
        inputs = reset_inputs(before)
        outputs = self.circuit.evaluate(inputs)
        self.control.reset()
        expected = {name: 1 for name in reset_output_names(self.n_stages)}
        self._compare_all("reset", reset_output_names(self.n_stages),
                          expected, outputs)
        self._submitted_order.clear()
        self._cancelled_tags.clear()
        self._retired_order.clear()
        self.last_inputs = inputs
        self.last_outputs = outputs
        self.last_expected = expected

    def drain(self, max_steps=1000):
        for _ in range(max_steps):
            if self.control.is_empty and not self.control.inbox_valid:
                break
            for tag in self.control.in_flight_tags():
                op = self.control.find(tag)
                if op is not None and not op.result_ready:
                    op.result_ready = True
            inbox = self.control.inbox
            if inbox is not None and not inbox.result_ready:
                inbox.result_ready = True
            self.control.retire_ready = True
            self.control.set_resource_ready("au", True)
            self.control.set_resource_ready("memory", True)
            self.step()
        else:
            raise RuntimeError("pipeline drain limit exceeded")
        return tuple(self._retired_order)

    @property
    def fifo_ok(self):
        expected = tuple(tag for tag in self._submitted_order
                         if tag not in self._cancelled_tags)
        return tuple(self._retired_order) == expected

    def report(self):
        return {
            "schema": SCHEMA,
            "block": BLOCK,
            "compared": self._compared,
            "mismatches": [dict(item) for item in self._mismatches],
            "mismatch_count": len(self._mismatches),
            "resources": self.resources(),
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "timing_status": TIMING_STATUS,
            "verified": False,
            "fifo_ok": self.fifo_ok,
        }


# --- deterministic directed / boundary / pseudorandom comparison suite ------

def _directed_scripts():
    o = OpSpec
    a = Action
    scripts = []
    scripts.append(("fill_drain", 3, None, (
        a("submit", o(1)), a("step"),
        a("submit", o(2)), a("step"),
        a("submit", o(3)), a("step"),
        a("step"), a("step"), a("step"), a("step"),
    )))
    scripts.append(("structural_stall", 2, None, (
        a("submit", o(1)), a("step"),
        a("submit", o(2)), a("step"),
        a("submit", o(3)), a("retire", False), a("step"), a("step"),
        a("retire", True), a("step"), a("step"), a("step"),
    )))
    scripts.append(("output_stall", 2, None, (
        a("submit", o(1, writes=("A",), result_ready=False)), a("step"),
        a("step"), a("step"), a("ready", 1, True), a("step"), a("step"),
    )))
    for resource in RESOURCES:
        scripts.append((f"resource_stall_{resource}", 3, None, (
            a("resource", resource, False),
            a("submit", o(1, writes=("A",), resource=resource)),
            a("step"), a("step"), a("step"),
            a("resource", resource, True),
            a("step"), a("step"), a("step"), a("step"),
        )))
    scripts.append(("dependency_forward", 4, None, (
        a("submit", o(1, writes=("A",))), a("step"),
        a("submit", o(2, reads=("A",), writes=("Y",))),
        a("step"), a("step"), a("step"), a("step"),
        a("step"), a("step"), a("step"), a("step"),
    )))
    scripts.append(("bypass_two_stages", 4, (2, 3), (
        a("submit", o(1, writes=("C",))), a("step"),
        a("submit", o(2, reads=("C",), writes=("R",))),
        a("step"), a("step"), a("step"),
        a("step"), a("step"), a("step"), a("step"),
    )))
    scripts.append(("flush_boundaries", 4, None, (
        a("submit", o(1)), a("step"), a("submit", o(2)), a("step"),
        a("submit", o(3)), a("step"), a("submit", o(4)), a("step"),
        a("flush", 2, False, "branch"),
        a("flush", 0, False, "probe"),
        a("flush", 4, False, "probe"),
        a("step"), a("step"),
    )))
    scripts.append(("flush_inbox", 3, None, (
        a("submit", o(1)), a("step"), a("submit", o(2)), a("step"),
        a("submit", o(3)),
        a("flush", 1, True, "branch"),
        a("submit", o(4)),
        a("flush", 1, False, "probe"),
        a("step"), a("step"), a("step"), a("step"),
    )))
    scripts.append(("accepted_write", 4, None, (
        a("submit", o(10, writes=("M",), writes_memory=True)),
        a("step"), a("accept", 10),
        a("submit", o(11)), a("step"),
        a("flush", 2, False, "branch"),
        a("step"), a("step"), a("step"),
    )))
    scripts.append(("reset_and_reuse_tags", 3, None, (
        a("submit", o(1, writes=("M",), writes_memory=True)),
        a("step"), a("accept", 1),
        a("submit", o(2)), a("resource", "au", False),
        a("retire", False), a("step"), a("flush_all", 3, True, "reset"),
        a("reset"),
        a("submit", o(1)), a("step"), a("step"), a("step"), a("step"),
    )))
    return tuple(scripts)


def _boundary_scripts():
    scripts = []
    for n_stages in (1, 2, 5):
        scripts.append((f"empty_{n_stages}", n_stages, None, (
            Action("step"), Action("step"),
            Action("flush", 0, False, "probe"),
            Action("flush", n_stages, True, "probe"),
            Action("reset"), Action("step"),
        )))
        for boundary in range(n_stages + 1):
            label = f"flush_{n_stages}_{boundary}"
            actions = tuple(Action("submit", OpSpec(tag + 1))
                            for tag in range(n_stages))
            actions += tuple(Action("step") for _ in range(n_stages))
            actions += (Action("flush", boundary, True, "probe"),
                        Action("step"))
            scripts.append((label, n_stages, None, actions))
    return tuple(scripts)


def _pseudorandom_script(seed, n_stages, count):
    rng = random.Random(seed)
    actions = []
    tag = 1
    for _ in range(count):
        choice = rng.randrange(5)
        if choice == 0:
            reads = tuple(name for name in REGISTERS if rng.randrange(3) == 0)
            writes = tuple(name for name in REGISTERS if rng.randrange(4) == 0)
            resource = rng.choice((None, None, "au", "memory"))
            actions.append(Action(
                "submit",
                OpSpec(tag, reads=reads, writes=writes,
                       resource=resource, writes_memory=rng.randrange(5) == 0,
                       result_ready=rng.randrange(4) != 0),
            ))
            tag += 1
        elif choice == 1:
            actions.append(Action("step"))
        elif choice == 2:
            actions.append(Action("resource", rng.choice(RESOURCES),
                                  bool(rng.randrange(2))))
        elif choice == 3:
            actions.append(Action("retire", bool(rng.randrange(2))))
        else:
            actions.append(Action("flush", rng.randrange(n_stages + 1),
                                  bool(rng.randrange(2)), "probe"))
    actions.append(Action("drain"))
    return (f"random_{seed}_{n_stages}", n_stages, None, tuple(actions))


def _run_script(label, n_stages, bypass_stages, actions, reference):
    net = PipelineControlNetlist(
        n_stages=n_stages, bypass_stages=bypass_stages, reference=reference)
    for action in actions:
        kind = action.kind
        if kind == "submit":
            net.submit(action.value.operation())
        elif kind == "step":
            net.step()
        elif kind == "retire":
            net.set_retire_ready(action.value)
        elif kind == "resource":
            net.set_resource_ready(action.value, action.flag)
        elif kind == "ready":
            net.set_result_ready(action.value, action.flag)
        elif kind == "accept":
            net.accept_write(action.value)
        elif kind == "flush":
            net.flush_younger_than(action.value, include_inbox=action.flag,
                                   reason=action.label)
        elif kind == "flush_all":
            net.flush_all(reason=action.label)
        elif kind == "reset":
            net.reset()
        elif kind == "drain":
            net.drain()
        else:
            raise ValueError(f"Unknown script action: {kind!r}")
    if not net.fifo_ok:
        net._record(label, "fifo",
                    [tag for tag in net._submitted_order
                     if tag not in net._cancelled_tags],
                    net._retired_order, label)
    return net


def check_equivalence(reference=None):
    """Run directed, boundary and seeded pseudorandom private comparisons."""
    if reference is not None and not callable(reference):
        raise TypeError("reference must be callable or None")
    scripts = (_directed_scripts() + _boundary_scripts() +
               tuple(_pseudorandom_script(seed, n_stages, 40)
                     for seed, n_stages in ((20261127, 2), (20261128, 3),
                                            (20261129, 4))))
    compared = 0
    mismatches = []
    for label, n_stages, bypass, actions in scripts:
        net = _run_script(label, n_stages, bypass, actions, reference)
        compared += net.compared
        mismatches.extend(net.mismatches)
    return {
        "schema": SCHEMA,
        "block": BLOCK,
        "compared": compared,
        "mismatches": mismatches,
        "mismatch_count": len(mismatches),
        "sequences": len(scripts),
        "steps": sum(1 for _script in scripts
                     for action in _script[3] if action.kind == "step"),
        "resources": resources(),
        "assumptions": list(ASSUMPTIONS),
        "unmodelled": list(UNMODELLED),
        "timing_status": TIMING_STATUS,
        "verified": False,
    }


def report(reference=None):
    """Deterministic aggregate report for the observe-only NAND graph."""
    return check_equivalence(reference=reference)


def export_json(path, *, reference=None):
    """Deterministic create-only JSON export; never overwrites a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"schema": SCHEMA, "report": report(reference=reference)}
    text = json.dumps(payload, ensure_ascii=False, indent=2,
                      sort_keys=True) + "\n"
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
    return path


__all__ = (
    "ASSUMPTIONS", "BLOCK", "PART", "SCHEMA", "SECTIONS_PER_PACKAGE",
    "TIMING_STATUS", "UNMODELLED", "Action", "OpSpec",
    "PipelineControlNetlist", "UnsupportedSignalError", "build_circuit",
    "check_equivalence", "evaluate_step", "export_json", "flush_inputs",
    "flush_output_names", "report", "reset_inputs", "reset_output_names",
    "resources", "require_binary", "snapshot_inputs", "step_inputs",
    "step_output_names",
)
