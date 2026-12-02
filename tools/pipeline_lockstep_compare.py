#!/usr/bin/env python3
"""M0 lockstep comparison skeleton for the four-stage pipeline.

This module is deliberately independent of the RTL simulator.  It defines the
architectural snapshot that the future lockstep TB (M2) will compare at every
``retired`` index, plus a memory-write trace comparison.  The golden core is
the existing multi-cycle ``besm6_core``; cycles differ, so comparisons are by
retired index, never by absolute cycle.

Snapshot fields follow docs/pipeline-plan.md section 8.1:

    retired, K/H, A/Y/R/C, ApplyC, M1..M15 (M0 is implicit zero),
    trap, unsupported, halted

``CoreSnapshot.from_mapping`` accepts the flat output names of the existing
core (``k_o``, ``a_o``, ``m_flat_o``, ...) as well as normalized names.  The
flat M image is 15 fields of 15 bits, M1 in the lowest bits, matching
``besm6_arch_regs.m_flat_o``.

CLI::

    python tools/pipeline_lockstep_compare.py --golden g.json --candidate c.json

The JSON file may be either a flat state object or an object with ``state``
and ``memory`` members.  A memory trace is a list of
``{"retired": ..., "addr": ..., "data": ...}`` records in commit order.  The
CLI prints the differences and ``PIPELINE_LOCKSTEP PASS`` / ``FAIL``.

This is the M0 skeleton only.  It does not drive a simulation, does not build
the real lockstep TB, and does not claim functional equivalence.  The real
driver and seeding belong to M2 (``sv/tb/besm6_core_pipe_lockstep_tb.sv``).
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import json
from pathlib import Path
import sys
from typing import Any, Iterable, Mapping, Sequence


M_COUNT = 16
M_FIELD_BITS = 15
ARCH_FIELDS = (
    "retired",
    "k",
    "h",
    "a",
    "y",
    "r",
    "c",
    "c_active",
    "trap",
    "unsupported",
    "halted",
)


class LockstepMismatch(AssertionError):
    """Raised when a candidate state differs from the golden state."""


def _first(state: Mapping[str, Any], *names: str, default: Any = 0) -> Any:
    for name in names:
        if name in state:
            return state[name]
    return default


def _as_int(value: Any) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        return int(value, 0)
    raise TypeError(f"cannot convert {value!r} to int")


@dataclass(frozen=True)
class CoreSnapshot:
    """Architectural state after a committed instruction."""

    retired: int
    k: int
    h: int
    a: int
    y: int
    r: int
    c: int
    c_active: int
    m: tuple[int, ...] = field(default_factory=lambda: (0,) * M_COUNT)
    trap: int = 0
    unsupported: int = 0
    halted: int = 0

    def __post_init__(self) -> None:
        if len(self.m) != M_COUNT:
            raise ValueError(f"m must have {M_COUNT} entries, got {len(self.m)}")
        if self.m[0] != 0:
            raise ValueError("M0 is constant zero")
        if self.retired < 0:
            raise ValueError("retired must be non-negative")
        if not 0 <= self.k <= 0x7FFF:
            raise ValueError("k must be 15 bits")
        if self.h not in (0, 1):
            raise ValueError("h must be 0 or 1")
        if not 0 <= self.a <= (1 << 48) - 1:
            raise ValueError("a must be 48 bits")
        if not 0 <= self.y <= (1 << 48) - 1:
            raise ValueError("y must be 48 bits")
        if not 0 <= self.r <= 0x3F:
            raise ValueError("r must be 6 bits")
        if not 0 <= self.c <= 0x7FFF:
            raise ValueError("c must be 15 bits")
        for index in range(1, M_COUNT):
            if not 0 <= self.m[index] <= 0x7FFF:
                raise ValueError(f"M{index} must be 15 bits")
        for name in ("c_active", "trap", "unsupported", "halted"):
            if getattr(self, name) not in (0, 1):
                raise ValueError(f"{name} must be 0 or 1")

    @classmethod
    def from_mapping(cls, state: Mapping[str, Any]) -> "CoreSnapshot":
        """Build a snapshot from normalized or raw core output names."""
        raw_m = _first(state, "m", "m_regs", default=None)
        m_values: list[int]
        if raw_m is not None:
            seq = list(raw_m)
            if len(seq) == M_COUNT - 1:
                seq = [0, *seq]
            if len(seq) != M_COUNT:
                raise ValueError("m must contain 15 or 16 entries")
            m_values = [_as_int(v) for v in seq]
        else:
            flat = _first(state, "m_flat", "m_flat_o", default=None)
            if flat is not None:
                flat = _as_int(flat)
                m_values = [0]
                for index in range(1, M_COUNT):
                    m_values.append(
                        (flat >> ((index - 1) * M_FIELD_BITS)) & 0x7FFF
                    )
            else:
                m_values = [0]
                for index in range(1, M_COUNT):
                    m_values.append(_as_int(state.get(f"m{index}", 0)))
        return cls(
            retired=_as_int(_first(state, "retired", "retired_o")),
            k=_as_int(_first(state, "k", "k_o")),
            h=_as_int(_first(state, "h", "h_o")),
            a=_as_int(_first(state, "a", "a_o")),
            y=_as_int(_first(state, "y", "y_o")),
            r=_as_int(_first(state, "r", "r_o")),
            c=_as_int(_first(state, "c", "c_o")),
            c_active=_as_int(_first(state, "c_active", "c_active_o")),
            m=tuple(m_values),
            trap=_as_int(_first(state, "trap", "trap_latched", "trap_o")),
            unsupported=_as_int(
                _first(state, "unsupported", "unsupported_latched",
                       "unsupported_o")
            ),
            halted=_as_int(_first(state, "halted", "halted_o")),
        )


@dataclass(frozen=True)
class MemoryWrite:
    """One committed memory write in program order."""

    retired: int
    addr: int
    data: int

    def __post_init__(self) -> None:
        if self.retired < 0:
            raise ValueError("retired must be non-negative")
        if not 0 <= self.addr <= 0x7FFF:
            raise ValueError("addr must be 15 bits")
        if not 0 <= self.data <= (1 << 48) - 1:
            raise ValueError("data must be 48 bits")

    @classmethod
    def from_mapping(cls, record: Mapping[str, Any]) -> "MemoryWrite":
        return cls(
            retired=_as_int(
                _first(record, "retired", "commit", "retired_index")
            ),
            addr=_as_int(_first(record, "addr", "address", "ea")),
            data=_as_int(_first(record, "data", "value", "wdata")),
        )


def _diff_value(name: str, golden: int, candidate: int) -> list[str]:
    if golden == candidate:
        return []
    return [f"{name}: golden=0x{golden:X} candidate=0x{candidate:X}"]


def diff_snapshots(
    golden: CoreSnapshot | Mapping[str, Any],
    candidate: CoreSnapshot | Mapping[str, Any],
) -> list[str]:
    """Return human-readable differences; empty list means equal."""
    g = golden if isinstance(golden, CoreSnapshot) else CoreSnapshot.from_mapping(golden)
    c = candidate if isinstance(candidate, CoreSnapshot) else CoreSnapshot.from_mapping(candidate)
    diffs: list[str] = []
    for name in ARCH_FIELDS:
        diffs.extend(_diff_value(name, getattr(g, name), getattr(c, name)))
    for index in range(1, M_COUNT):
        diffs.extend(
            _diff_value(f"M{index}", g.m[index], c.m[index])
        )
    return diffs


def diff_memory_traces(
    golden: Sequence[MemoryWrite | Mapping[str, Any]],
    candidate: Sequence[MemoryWrite | Mapping[str, Any]],
) -> list[str]:
    """Compare memory writes in commit order (not bus-cycle order)."""
    g = [
        item if isinstance(item, MemoryWrite) else MemoryWrite.from_mapping(item)
        for item in golden
    ]
    c = [
        item if isinstance(item, MemoryWrite) else MemoryWrite.from_mapping(item)
        for item in candidate
    ]
    diffs: list[str] = []
    if len(g) != len(c):
        diffs.append(f"memory write count: golden={len(g)} candidate={len(c)}")
    for index, (gw, cw) in enumerate(zip(g, c)):
        if gw != cw:
            diffs.append(
                f"memory[{index}]: golden=({gw.retired},0x{gw.addr:X},"
                f"0x{gw.data:X}) candidate=({cw.retired},0x{cw.addr:X},"
                f"0x{cw.data:X})"
            )
    return diffs


def compare_core_state(
    golden: CoreSnapshot | Mapping[str, Any],
    candidate: CoreSnapshot | Mapping[str, Any],
    golden_memory: Sequence[MemoryWrite | Mapping[str, Any]] = (),
    candidate_memory: Sequence[MemoryWrite | Mapping[str, Any]] = (),
) -> list[str]:
    """Compare one retired state plus optional memory traces."""
    return diff_snapshots(golden, candidate) + diff_memory_traces(
        golden_memory, candidate_memory
    )


def _snapshot(state: CoreSnapshot | Mapping[str, Any]) -> CoreSnapshot:
    if isinstance(state, CoreSnapshot):
        return state
    return CoreSnapshot.from_mapping(state)


class LockstepComparator:
    """Buffered by-retired comparator used by the M2 lockstep TB.

    The golden core may run ahead.  ``observe`` stores each golden snapshot by
    its retired index and compares the candidate as soon as it reaches the same
    index.  It never compares different retired indexes.
    """

    def __init__(self) -> None:
        self._golden: dict[int, CoreSnapshot] = {}
        self.compared = 0
        self.last_retired = -1

    def observe(
        self,
        golden: CoreSnapshot | Mapping[str, Any],
        candidate: CoreSnapshot | Mapping[str, Any],
    ) -> bool:
        g = _snapshot(golden)
        c = _snapshot(candidate)
        self._golden[g.retired] = g
        if c.retired > g.retired:
            raise LockstepMismatch(
                f"candidate retired {c.retired} is ahead of golden {g.retired}"
            )
        if c.retired not in self._golden:
            # Candidate is behind; wait for the golden snapshot to arrive.
            return False
        reference = self._golden[c.retired]
        diffs = diff_snapshots(reference, c)
        if diffs:
            raise LockstepMismatch(
                "retired %d differs: %s" % (c.retired, "; ".join(diffs))
            )
        # Discard snapshots older than the candidate; they can never be
        # compared again.
        for index in [r for r in self._golden if r < c.retired]:
            del self._golden[index]
        self.compared += 1
        self.last_retired = c.retired
        return True


def _load_state(path: Path) -> tuple[Mapping[str, Any], list[Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, Mapping):
        raise ValueError(f"{path}: top-level JSON must be an object")
    if "state" in payload:
        return payload["state"], list(payload.get("memory", []))
    memory = list(payload.pop("memory", []))
    return payload, memory


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--golden", required=True, type=Path)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument(
        "--golden-mem", type=Path,
        help="optional memory trace JSON (overrides embedded 'memory')",
    )
    parser.add_argument(
        "--candidate-mem", type=Path,
        help="optional memory trace JSON (overrides embedded 'memory')",
    )
    args = parser.parse_args(argv)

    try:
        g_state, g_mem = _load_state(args.golden)
        c_state, c_mem = _load_state(args.candidate)
        if args.golden_mem:
            g_mem = json.loads(args.golden_mem.read_text(encoding="utf-8"))
        if args.candidate_mem:
            c_mem = json.loads(args.candidate_mem.read_text(encoding="utf-8"))
        diffs = compare_core_state(g_state, c_state, g_mem, c_mem)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"PIPELINE_LOCKSTEP ERROR: {exc}", file=sys.stderr)
        return 2

    if diffs:
        for diff in diffs:
            print(diff)
        print("PIPELINE_LOCKSTEP FAIL")
        return 1
    print("PIPELINE_LOCKSTEP PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
