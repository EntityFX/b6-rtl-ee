"""Logical pipeline and register-dependency control (valid/ready, stall, flush).

This is a behavioural control block, not a cycle-accurate model of the BESM-6
arithmetic unit. It is deliberately independent of `pipeline_block.py`
(БАК/БРЗ): no command word, no BRZ slot and no RPK/PVR/SPOP/IZOP pulse is
owned or replaced here. The C# `ArithmeticPipelineControl` and
`ArithmeticUnitStages` only supply the idea of stages with explicit
acceptance/start/completion boundaries; this module adds a generic N-stage
in-order valid/ready lattice and a register scoreboard for A/Y/M/C/R.

The model works in logical `step()` transitions. No nanoseconds, clock
periods, stage latencies or instruction costs are derived:
``timing_status == "unknown"``.

Explicit rules
--------------
* Stage 0 is the youngest stage, stage N-1 is the oldest. Each stage holds at
  most one `PipelineOp`.
* A stage advances only when the next stage is empty or vacates in the same
  step. This is the structural (occupied-stage) stall.
* An operation declaring ``resource="au"`` or ``resource="memory"`` cannot
  advance while the caller withdraws that resource indication. The caller owns
  the resource schedule; this module never invents one.
* The last stage retires only while ``retire_ready`` is true and the operation
  result is ready. Otherwise the whole younger chain holds.
* An operation enters stage 0 only when every source register is either
  already committed or available through a bypass stage. A blocked operation
  remains in the one-entry input register, so a stall never loses it.
* Forwarding uses the youngest in-flight writer of a register. An older writer
  is never allowed to overtake it. If the youngest writer is not in a bypass
  stage, issue stalls instead of reading a stale value.
* ``flush_younger_than(k)`` clears only stages 0..k-1. The resolving stage and
  all older stages are untouched. An operation whose write was explicitly
  accepted (``accept_write``) is irreversible: flush preserves it and reports
  it, so an accepted store never disappears.
"""
from __future__ import annotations

from dataclasses import dataclass, field

TIMING_STATUS = "unknown"

REGISTERS = ("A", "Y", "M", "C", "R")
RESOURCES = ("au", "memory")
STALL_CAUSES = ("structural", "dependency", "resource", "output")

ASSUMPTIONS = (
    "in-order single-issue pipeline; lower stage index means younger",
    "one logical operation per stage; exactly one stage advance per step()",
    "valid/ready is expressed by occupancy: a stage moves only when the next "
    "stage is empty or advances in the same step",
    "a source register must be committed or forwardable before its consumer "
    "may enter stage 0; otherwise it waits in the one-entry input register",
    "only the youngest in-flight writer of a register is a forwarding candidate",
    "forwarding exists only from configured bypass stages with a ready result",
    "accepted writes are irreversible and survive every flush",
    "flush_younger_than(k) touches only stages 0..k-1",
    "resource and retire indications are supplied by the caller and mean "
    "logical availability, not a measured timing",
    "no clock period, stage latency or instruction cost is derived",
)

UNMODELLED = (
    "the physical number and latency of BESM-6 arithmetic stages",
    "clock period, pulse widths, setup/hold times and gate delays",
    "scoreboard/tag register widths and their physical storage",
    "data values, operands and arithmetic result bits",
    "the real БАК/БРЗ protocol (RPK/PVR/SPOP/IZOP) and deferred-store slots",
    "memory mapping/protection and the actual memory request schedule",
    "branch target calculation, refetch policy and precise recovery",
    "interrupts, traps, exceptions and their precise observation points",
    "S7 boot/device coupling; this block is not attached to S7",
    "pinout, fan-out, power and the electrical BOM",
)


class PipelineControlError(RuntimeError):
    """Invalid logical sequencing in the pipeline control."""


@dataclass
class PipelineOp:
    """One logical operation tracked by the control block.

    ``reads``/``writes`` name abstract registers from ``REGISTERS``. A read and
    a write of the same register are allowed in one operation (read-modify-
    write). ``writes_memory`` marks an operation whose irreversible effect is a
    store; ``accept_write`` then pins it against flush.
    """

    tag: object
    reads: frozenset = frozenset()
    writes: frozenset = frozenset()
    kind: str = "generic"
    resource: str | None = None
    is_branch: bool = False
    writes_memory: bool = False
    result_ready: bool = True
    payload: object = None
    forwarded: dict = field(default_factory=dict)
    write_accepted: bool = False

    def __post_init__(self):
        if self.tag is None:
            raise ValueError("Operation tag must not be None")
        for name in ("reads", "writes"):
            value = getattr(self, name)
            if isinstance(value, str):
                raise TypeError(f"{name} must be an iterable of names, not a string")
            try:
                items = frozenset(value)
            except TypeError:
                raise TypeError(f"{name} must be an iterable of register names") from None
            for item in items:
                if not isinstance(item, str) or not item:
                    raise ValueError(f"{name} must contain non-empty strings")
            setattr(self, name, items)
        if not isinstance(self.kind, str) or not self.kind:
            raise ValueError("kind must be a non-empty string")
        if self.resource is not None and not isinstance(self.resource, str):
            raise TypeError("resource must be a string or None")
        for name in ("is_branch", "writes_memory", "result_ready", "write_accepted"):
            if type(getattr(self, name)) is not bool:
                raise TypeError(f"{name} must be bool")
        if self.forwarded is None:
            self.forwarded = {}
        if not isinstance(self.forwarded, dict):
            raise TypeError("forwarded must be a dict")


@dataclass(frozen=True)
class FlushResult:
    reason: str
    younger_than: int
    include_inbox: bool
    flushed: tuple
    preserved: tuple
    inbox_flushed: object | None


@dataclass(frozen=True)
class StepOutcome:
    issued: object | None
    retired: tuple
    stalled: bool
    causes: tuple
    forwarded: tuple
    occupancy: tuple


class PipelineControl:
    """Logical N-stage valid/ready lattice with A/Y/M/C/R dependencies."""

    def __init__(self, n_stages=4, stage_names=None, registers=REGISTERS,
                 bypass_stages=None):
        if type(n_stages) is not int or n_stages < 1:
            raise ValueError("n_stages must be a positive integer")
        self.n_stages = n_stages
        if stage_names is None:
            stage_names = tuple(f"S{index}" for index in range(n_stages))
        else:
            stage_names = tuple(stage_names)
            if len(stage_names) != n_stages:
                raise ValueError("stage_names length must equal n_stages")
            if any(not isinstance(name, str) or not name for name in stage_names):
                raise ValueError("stage names must be non-empty strings")
            if len(set(stage_names)) != len(stage_names):
                raise ValueError("stage names must be unique")
        self.stage_names = stage_names

        registers = tuple(registers)
        if not registers:
            raise ValueError("At least one register name is required")
        if any(not isinstance(name, str) or not name for name in registers):
            raise ValueError("Register names must be non-empty strings")
        if len(set(registers)) != len(registers):
            raise ValueError("Register names must be unique")
        self.registers = registers

        if bypass_stages is None:
            bypass_stages = (n_stages - 1,)
        else:
            bypass_stages = tuple(bypass_stages)
            for index in bypass_stages:
                if type(index) is not int or not 0 <= index < n_stages:
                    raise ValueError("bypass stage outside 0..n_stages-1")
        self.bypass_stages = tuple(sorted(set(bypass_stages)))

        self._stages = [None] * n_stages
        self._inbox = None
        self._seen_tags = set()
        self._retired = []
        self._accepted_writes = []
        self._retire_ready = True
        self._resource_ready = {name: True for name in RESOURCES}

        self._steps = 0
        self._submitted_total = 0
        self._issued_total = 0
        self._retired_total = 0
        self._max_occupied = 0
        self._stall_ticks = 0
        self._stall_by_cause = {cause: 0 for cause in STALL_CAUSES}
        self._stall_by_stage = [0] * n_stages
        self._last_causes = ()
        self._last_dependency_block = None
        self._forward_by_register = {name: 0 for name in registers}
        self._forward_total = 0
        self._flush_count = 0
        self._flushed_total = 0
        self._preserved_total = 0
        self._flush_events = []

    # --- state observation --------------------------------------------------
    @property
    def inbox(self):
        return self._inbox

    @property
    def inbox_valid(self):
        return self._inbox is not None

    def stage(self, index):
        if type(index) is not int:
            raise TypeError("Stage index must be an integer")
        if not 0 <= index < self.n_stages:
            raise IndexError("Stage index out of range")
        return self._stages[index]

    def stage_tags(self):
        return tuple(None if op is None else op.tag for op in self._stages)

    def occupancy(self):
        return tuple(0 if op is None else 1 for op in self._stages)

    @property
    def occupied(self):
        return sum(self.occupancy())

    @property
    def is_empty(self):
        return self._inbox is None and all(op is None for op in self._stages)

    @property
    def is_full(self):
        return all(op is not None for op in self._stages)

    @property
    def retire_ready(self):
        return self._retire_ready

    @retire_ready.setter
    def retire_ready(self, value):
        if type(value) is not bool:
            raise TypeError("retire_ready must be bool")
        self._retire_ready = value

    def resource_ready(self, resource):
        if resource not in RESOURCES:
            raise ValueError(f"Unknown resource: {resource!r}")
        return self._resource_ready[resource]

    def set_resource_ready(self, resource, ready):
        if resource not in RESOURCES:
            raise ValueError(f"Unknown resource: {resource!r}")
        if type(ready) is not bool:
            raise TypeError("ready must be bool")
        self._resource_ready[resource] = ready

    def find(self, tag):
        """Return the in-flight operation with this tag, including the inbox."""
        if self._inbox is not None and self._inbox.tag == tag:
            return self._inbox
        for op in self._stages:
            if op is not None and op.tag == tag:
                return op
        return None

    def in_flight_tags(self):
        """Stage tags from youngest to oldest; the inbox is not included."""
        return tuple(op.tag for op in self._stages if op is not None)

    # --- admission ----------------------------------------------------------
    def _validate_op(self, op):
        unknown = (op.reads | op.writes) - set(self.registers)
        if unknown:
            raise ValueError(f"Unknown register(s): {sorted(unknown)}")
        if op.resource is not None and op.resource not in RESOURCES:
            raise ValueError(f"Unknown resource: {op.resource!r}")
        try:
            hash(op.tag)
        except TypeError:
            raise TypeError("Operation tag must be hashable") from None

    def submit(self, op):
        """Place an operation in the one-entry input register.

        Returns ``False`` when the input register is already occupied; the
        caller keeps ownership and may retry. No operation is lost.
        """
        if not isinstance(op, PipelineOp):
            raise TypeError("submit expects a PipelineOp")
        self._validate_op(op)
        if op.tag in self._seen_tags:
            raise PipelineControlError(f"Duplicate operation tag {op.tag!r}")
        if self._inbox is not None:
            return False
        self._inbox = op
        self._seen_tags.add(op.tag)
        self._submitted_total += 1
        return True

    try_submit = submit

    def accept_write(self, tag):
        """Pin an in-flight store against flush.

        Returns ``False`` if that write was already accepted. Raises when the
        tag is not in flight or is not a memory-writing operation.
        """
        op = self.find(tag)
        if op is None:
            raise PipelineControlError(f"Unknown in-flight operation {tag!r}")
        if not op.writes_memory:
            raise PipelineControlError(f"Operation {tag!r} does not write memory")
        if op.write_accepted:
            return False
        op.write_accepted = True
        self._accepted_writes.append(tag)
        return True

    # --- dependency and advance helpers ------------------------------------
    def _collect_writers(self):
        """Youngest in-flight writer per register, from stages only."""
        writers = {}
        for index, op in enumerate(self._stages):
            if op is None:
                continue
            for register in op.writes:
                if register not in writers:
                    writers[register] = (index, op)
        return writers

    def _is_forwardable(self, index, op):
        if index not in self.bypass_stages:
            return False
        if not op.result_ready:
            return False
        if op.resource is not None and not self._resource_ready[op.resource]:
            return False
        return True

    def _resolve_sources(self, op, writers):
        """Return ((blocked register, writer stage, writer tag) | None, forwards).

        The forwarding map is only returned when every source is satisfied.
        """
        forwarded = {}
        for register in sorted(op.reads):
            writer = writers.get(register)
            if writer is None:
                continue
            writer_stage, writer_op = writer
            if writer_op.tag == op.tag:
                continue
            if self._is_forwardable(writer_stage, writer_op):
                forwarded[register] = writer_op.tag
            else:
                return (register, writer_stage, writer_op.tag), {}
        return None, forwarded

    def _serviceable(self, index):
        op = self._stages[index]
        if op is None:
            return False
        if op.resource is not None and not self._resource_ready[op.resource]:
            return False
        if index == self.n_stages - 1:
            if not self._retire_ready:
                return False
            if not op.result_ready:
                return False
        return True

    def _advance_mask(self):
        """Which occupied stages move this step; computed oldest first."""
        mask = [False] * self.n_stages
        for index in range(self.n_stages - 1, -1, -1):
            if not self._serviceable(index):
                continue
            if index == self.n_stages - 1:
                mask[index] = True
            else:
                mask[index] = (self._stages[index + 1] is None
                               or mask[index + 1])
        return mask

    def _block_cause(self, index):
        op = self._stages[index]
        if op.resource is not None and not self._resource_ready[op.resource]:
            return "resource"
        if index == self.n_stages - 1:
            return "output"
        return "structural"

    def _retire(self, op):
        self._retired.append(op.tag)
        self._retired_total += 1
        if op.writes_memory and not op.write_accepted:
            # A retired store is accepted by definition; it can never be lost.
            op.write_accepted = True
            self._accepted_writes.append(op.tag)

    # --- logical transition -------------------------------------------------
    def step(self):
        """Advance one logical transition; return a `StepOutcome`."""
        self._steps += 1
        writers_before = self._collect_writers()
        can_advance = self._advance_mask()
        entries = []
        retired = []
        forwarded = []
        self._last_dependency_block = None

        for index, op in enumerate(self._stages):
            if op is None or can_advance[index]:
                continue
            cause = self._block_cause(index)
            entries.append((index, cause, op.tag))
            self._stall_by_cause[cause] += 1
            self._stall_by_stage[index] += 1

        # Oldest stage first: retirement frees the last stage before shifts.
        for index in range(self.n_stages - 1, -1, -1):
            if not can_advance[index]:
                continue
            op = self._stages[index]
            self._stages[index] = None
            if index == self.n_stages - 1:
                self._retire(op)
                retired.append(op.tag)
            else:
                self._stages[index + 1] = op

        issued = None
        if self._inbox is not None:
            if self._stages[0] is not None:
                entries.append((0, "structural", self._inbox.tag))
                self._stall_by_cause["structural"] += 1
                self._stall_by_stage[0] += 1
            else:
                blocked, resolved = self._resolve_sources(self._inbox, writers_before)
                if blocked is not None:
                    register, writer_stage, writer_tag = blocked
                    self._last_dependency_block = (
                        self._inbox.tag, register, writer_tag, writer_stage)
                    entries.append((0, "dependency", self._inbox.tag))
                    self._stall_by_cause["dependency"] += 1
                    self._stall_by_stage[0] += 1
                else:
                    op = self._inbox
                    self._inbox = None
                    self._stages[0] = op
                    op.forwarded = dict(resolved)
                    issued = op.tag
                    self._issued_total += 1
                    for register, producer in sorted(resolved.items()):
                        self._forward_by_register[register] += 1
                        self._forward_total += 1
                        forwarded.append((op.tag, register, producer))

        if entries:
            self._stall_ticks += 1
            self._last_causes = tuple(dict.fromkeys(entry[1] for entry in entries))
        else:
            self._last_causes = ()

        occupancy = self.occupancy()
        self._max_occupied = max(self._max_occupied, sum(occupancy))
        return StepOutcome(
            issued=issued,
            retired=tuple(retired),
            stalled=bool(entries),
            causes=self._last_causes,
            forwarded=tuple(forwarded),
            occupancy=occupancy,
        )

    # --- flush and reset ----------------------------------------------------
    def flush_younger_than(self, stage_index, include_inbox=False, reason="flush"):
        """Clear stages ``0..stage_index-1`` only.

        ``stage_index == 0`` clears no stage; ``stage_index == n_stages``
        clears every stage. A resolving stage and all older stages are never
        touched. Accepted writes are preserved in place and reported.
        """
        if type(stage_index) is not int:
            raise TypeError("stage_index must be an integer")
        if not 0 <= stage_index <= self.n_stages:
            raise ValueError("stage_index outside 0..n_stages")
        if type(include_inbox) is not bool:
            raise TypeError("include_inbox must be bool")
        if not isinstance(reason, str) or not reason:
            raise ValueError("reason must be a non-empty string")

        flushed = []
        preserved = []
        for index in range(stage_index):
            op = self._stages[index]
            if op is None:
                continue
            if op.write_accepted:
                preserved.append(op.tag)
            else:
                flushed.append(op.tag)
                self._stages[index] = None

        inbox_flushed = None
        if include_inbox and self._inbox is not None:
            if self._inbox.write_accepted:
                preserved.append(self._inbox.tag)
            else:
                inbox_flushed = self._inbox.tag
                self._inbox = None

        self._flush_count += 1
        self._flushed_total += len(flushed)
        self._preserved_total += len(preserved)
        event = {
            "reason": reason,
            "younger_than": stage_index,
            "include_inbox": include_inbox,
            "flushed": list(flushed),
            "preserved": list(preserved),
            "inbox_flushed": inbox_flushed,
        }
        self._flush_events.append(event)
        return FlushResult(
            reason=reason,
            younger_than=stage_index,
            include_inbox=include_inbox,
            flushed=tuple(flushed),
            preserved=tuple(preserved),
            inbox_flushed=inbox_flushed,
        )

    def flush_branch(self, stage_index, include_inbox=True):
        """Branch flush: younger stages (and the fetched inbox by default)."""
        return self.flush_younger_than(
            stage_index, include_inbox=include_inbox, reason="branch")

    def flush_all(self, reason="flush"):
        """Clear every stage and the inbox, preserving accepted writes."""
        return self.flush_younger_than(
            self.n_stages, include_inbox=True, reason=reason)

    def reset(self):
        """Return to the initial logical state; counters and statistics reset."""
        self._stages = [None] * self.n_stages
        self._inbox = None
        self._seen_tags.clear()
        self._retired.clear()
        self._accepted_writes.clear()
        self._retire_ready = True
        self._resource_ready = {name: True for name in RESOURCES}
        self._steps = 0
        self._submitted_total = 0
        self._issued_total = 0
        self._retired_total = 0
        self._max_occupied = 0
        self._stall_ticks = 0
        self._stall_by_cause = {cause: 0 for cause in STALL_CAUSES}
        self._stall_by_stage = [0] * self.n_stages
        self._last_causes = ()
        self._last_dependency_block = None
        self._forward_by_register = {name: 0 for name in self.registers}
        self._forward_total = 0
        self._flush_count = 0
        self._flushed_total = 0
        self._preserved_total = 0
        self._flush_events = []

    # --- reporting ----------------------------------------------------------
    def _stage_report(self):
        stages = []
        for index, op in enumerate(self._stages):
            entry = {
                "index": index,
                "name": self.stage_names[index],
                "valid": op is not None,
                "tag": None if op is None else op.tag,
                "kind": None if op is None else op.kind,
                "reads": [] if op is None else sorted(op.reads),
                "writes": [] if op is None else sorted(op.writes),
                "resource": None if op is None else op.resource,
                "forwarded": {} if op is None else dict(op.forwarded),
                "write_accepted": False if op is None else op.write_accepted,
            }
            stages.append(entry)
        return stages

    def report(self):
        occupancy = self.occupancy()
        used = sum(occupancy)
        inbox = self._inbox
        return {
            "scope": ("logical N-stage valid/ready and A/Y/M/C/R dependency "
                      "control; not БАК/БРЗ and not attached to S7"),
            "timing_status": TIMING_STATUS,
            "model": "in-order single-issue logical pipeline",
            "parameters": {
                "n_stages": self.n_stages,
                "stage_names": list(self.stage_names),
                "registers": list(self.registers),
                "resources": list(RESOURCES),
                "bypass_stages": list(self.bypass_stages),
                "retire_ready": self._retire_ready,
                "resource_ready": dict(self._resource_ready),
            },
            "stages": self._stage_report(),
            "input": {
                "valid": inbox is not None,
                "tag": None if inbox is None else inbox.tag,
                "kind": None if inbox is None else inbox.kind,
            },
            "occupancy": {
                "per_stage": list(occupancy),
                "used": used,
                "free": self.n_stages - used,
                "capacity": self.n_stages,
                "max_observed": self._max_occupied,
                "inbox_valid": inbox is not None,
            },
            "stalls": {
                "total": sum(self._stall_by_cause.values()),
                "steps_with_stall": self._stall_ticks,
                "by_cause": dict(self._stall_by_cause),
                "by_stage": list(self._stall_by_stage),
                "last_causes": list(self._last_causes),
                "last_dependency_block": self._last_dependency_block,
            },
            "flushes": {
                "count": self._flush_count,
                "operations": self._flushed_total,
                "preserved": self._preserved_total,
                "events": [dict(event) for event in self._flush_events],
            },
            "forwarding": {
                "bypass_stages": list(self.bypass_stages),
                "total": self._forward_total,
                "by_register": dict(self._forward_by_register),
            },
            "progress": {
                "steps": self._steps,
                "submitted": self._submitted_total,
                "issued": self._issued_total,
                "retired": self._retired_total,
                "retired_tags": list(self._retired),
                "accepted_writes": list(self._accepted_writes),
            },
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
        }


__all__ = [
    "ASSUMPTIONS",
    "FlushResult",
    "PipelineControl",
    "PipelineControlError",
    "PipelineOp",
    "REGISTERS",
    "RESOURCES",
    "STALL_CAUSES",
    "StepOutcome",
    "TIMING_STATUS",
    "UNMODELLED",
]
