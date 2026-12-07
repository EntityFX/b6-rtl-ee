#!/usr/bin/env python3
"""First-order FPU latency/throughput/CPI model for the BESM-6 pipeline.

This is a planning model, not a cycle-accurate simulator and not a timing
analysis.  It answers one narrow question: for a retired-instruction mix and a
candidate FPU implementation, how much extra CPI does the FPU structure add on
top of the existing 4-stage IF/ID/EX/MEM-WB core model?

The base CPI term is deliberately the same first-order model as
``tools/pipeline_cpi_model.py`` (single/dual memory port, fetch FIFO, load-use,
branch penalty, extracode latency).  The new term is FPU occupancy:

    CPI = base_cpi + FPU_stall

    FPU_stall = sum over FPU classes of
                    f_c * (II_c - 1)                      # issue occupancy
                  + dependency_rate * f_c * (L_c - II_c)  # consumer wait

where

* ``f_c`` is the fraction of retired instructions in FPU class ``c``;
* ``II_c`` is the initiation interval: the minimum number of cycles between
  two independent operations of that class in the same execution unit;
* ``L_c`` is the result latency: cycles from issue until a dependent
  instruction can consume the result;
* ``dependency_rate`` is the estimated fraction of FPU operations whose next
  instruction consumes A/Y/R (default 0.25).

For a fully serialized in-place FPU ``II == L``: every operation waits its own
latency and the dependency term is already included.  For a pipelined unit
``II < L``: independent operations can overlap, but a dependent consumer waits.
For the current combinational FPU ``II == 1`` and ``L == 2``: the result is
ready at MEM-WB commit, and an immediately following consumer still takes the
existing one-cycle load-like hazard.

All latency/interval numbers below are **planning estimates derived from the
RTL structure** (40-iteration ``nr_div`` loop, 48-iteration
``fpu_pack``/``fpu_unpack`` loops, leading-zero detector plus variable shifter
in ``fpu_norm``, partial-product multiplier in ``me_multiply``).  They are not
STA results and must be replaced by measured cycles and a real critical path
after the RTL exists.

The model is deterministic and uses only the Python standard library.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Mapping, Sequence, Tuple

# ---------------------------------------------------------------------------
# FPU operation classes
# ---------------------------------------------------------------------------

# Fractions used by the instruction-mix presets.  ``fp_misc`` covers cheap
# normalisation/shift/format operations, ``fp_pack`` covers the 48-iteration
# pack/unpack/count/anx loops, and ``fp_exp`` covers exponent-only operations.
FPU_CLASSES: Tuple[str, ...] = (
    "fp_add",
    "fp_mul",
    "fp_div",
    "fp_exp",
    "fp_pack",
    "fp_misc",
)
NON_FPU_CLASSES: Tuple[str, ...] = (
    "integer",
    "load",
    "store",
    "branch",
    "extracode",
)
ALL_FRACTIONS: Tuple[str, ...] = NON_FPU_CLASSES + FPU_CLASSES

# BESM-6 decoder FPU opcodes mapped to model classes.  Names match
# ``besm6_fpu_pkg`` localparams; the groups follow the datapath each opcode
# actually exercises.  ``YTA`` is an exponent operation, not a transcendental.
BESM6_FPU_OP_CLASS: Mapping[str, str] = {
    "FPU_ADD": "fp_add",
    "FPU_SUB": "fp_add",
    "FPU_REVSUB": "fp_add",
    "FPU_AMX": "fp_add",
    "FPU_MUL": "fp_mul",
    "FPU_DIV": "fp_div",
    "FPU_EXP_MEM_ADD": "fp_exp",
    "FPU_EXP_MEM_SUB": "fp_exp",
    "FPU_EXP_IMM_ADD": "fp_exp",
    "FPU_EXP_IMM_SUB": "fp_exp",
    "FPU_YTA": "fp_exp",
    "FPU_CHSIGN": "fp_misc",
    "FPU_SHIFT_MEM": "fp_misc",
    "FPU_SHIFT_IMM": "fp_misc",
    "FPU_RTE": "fp_misc",
    "FPU_PACK": "fp_pack",
    "FPU_UNPACK": "fp_pack",
    "FPU_CYCLIC": "fp_pack",
    "FPU_COUNT": "fp_pack",
    "FPU_ANX": "fp_pack",
}

EPS = 1e-9
DEFAULT_DEPENDENCY_RATE = 0.25
DEFAULT_EXTRACODE_LATENCY = 8.0
DEFAULT_LOAD_USE_PENALTY = 1.0
DEFAULT_BRANCH_PENALTY = 1.0
DEFAULT_FETCH_REUSE = 1.0
DEFAULT_MEMORY_PORTS = 1
DEFAULT_FETCH_FIFO_DEPTH = 4
MODEL_CLAIM = (
    "first-order FPU planning estimate; latencies are structural guesses, "
    "not STA and not measured cycles"
)


# ---------------------------------------------------------------------------
# Instruction mix
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class InstructionMix:
    """Fractional retired-instruction mix.

    A sum below one is treated as integer/register work.  A sum above one is
    rejected instead of silently double-counting instructions.
    """

    integer: float = 0.0
    load: float = 0.0
    store: float = 0.0
    branch: float = 0.0
    extracode: float = 0.0
    fp_add: float = 0.0
    fp_mul: float = 0.0
    fp_div: float = 0.0
    fp_exp: float = 0.0
    fp_pack: float = 0.0
    fp_misc: float = 0.0

    def normalized(self) -> "InstructionMix":
        values = {name: float(getattr(self, name)) for name in ALL_FRACTIONS}
        for name, value in values.items():
            if not math.isfinite(value) or value < 0.0:
                raise ValueError(f"{name} fraction must be finite and >= 0")
        total = sum(values.values())
        if total > 1.0 + EPS:
            raise ValueError(
                f"instruction fractions sum to {total:.6f}, which exceeds 1"
            )
        values["integer"] += max(0.0, 1.0 - total)
        cleaned = {
            name: max(0.0, round(value, 12)) for name, value in values.items()
        }
        return InstructionMix(**cleaned)

    @property
    def total(self) -> float:
        return sum(getattr(self, name) for name in ALL_FRACTIONS)

    @property
    def fp_fraction(self) -> float:
        return sum(getattr(self, name) for name in FPU_CLASSES)

    @property
    def data_accesses(self) -> float:
        return self.load + self.store

    def fp_fraction_of(self, fp_class: str) -> float:
        if fp_class not in FPU_CLASSES:
            raise ValueError(f"unknown FPU class {fp_class!r}")
        return float(getattr(self, fp_class))


# Approximate mixes.  They are planning presets, not trace-derived counts.
# The Dhrystone-like mix is FPU-poor, BEMSH-like is dominated by system/IO and
# extracode work, and FPU-heavy is a scientific-kernel stress mix.
PRESETS: Mapping[str, InstructionMix] = {
    "dhrystone": InstructionMix(
        integer=0.535,
        load=0.20,
        store=0.10,
        branch=0.15,
        extracode=0.01,
        fp_add=0.002,
        fp_mul=0.001,
        fp_div=0.0005,
        fp_exp=0.0005,
        fp_pack=0.0005,
        fp_misc=0.0005,
    ),
    "bemsh-like": InstructionMix(
        integer=0.40,
        load=0.20,
        store=0.10,
        branch=0.05,
        extracode=0.20,
        fp_add=0.02,
        fp_mul=0.01,
        fp_div=0.005,
        fp_exp=0.005,
        fp_pack=0.005,
        fp_misc=0.005,
    ),
    "fpu-heavy": InstructionMix(
        integer=0.20,
        load=0.15,
        store=0.05,
        branch=0.05,
        extracode=0.00,
        fp_add=0.25,
        fp_mul=0.15,
        fp_div=0.05,
        fp_exp=0.03,
        fp_pack=0.04,
        fp_misc=0.03,
    ),
}


# ---------------------------------------------------------------------------
# Candidate FPU structures
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FpuOption:
    """A candidate FPU structure.

    ``latency`` and ``interval`` map every FPU class to cycles.  ``area_index``
    is a relative generic-cell estimate (current combinational FPU = 1.0) and
    ``ff_delta`` is an absolute flip-flop delta against the current core.  Both
    are planning estimates, not synthesis output.
    """

    name: str
    title: str
    latency: Mapping[str, float]
    interval: Mapping[str, float]
    area_index: float
    ff_delta: int
    fmax_note: str
    verification_note: str
    description: str = ""

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


# Current design: fpu_exec is combinational in MEM-WB.  L=2 means "result is
# committed at the end of the owning cycle; an immediate consumer still takes
# the load-like one-cycle hazard".  II=1 because issue is once per cycle.
_COMB_L = 2.0
_COMB_II = 1.0

# Multi-cycle in place: one operation owns the unit for its whole latency and
# the whole 4-stage core is held (II == L).  Radix-2 divider, 6 bits/cycle
# pack/unpack, 2-cycle multiplier, 2-cycle normaliser.
_MC = {
    "fp_add": (3.0, 3.0),
    "fp_mul": (4.0, 4.0),
    "fp_div": (40.0, 40.0),
    "fp_exp": (3.0, 3.0),
    "fp_pack": (8.0, 8.0),
    "fp_misc": (3.0, 3.0),
}

# Partial retiming / registered sub-blocks: keep one-cycle add/sub but
# register the long divider and pack/unpack loops.  The fast path still has a
# two-cycle result visibility for add/exp/misc.  MUL keeps one extra stage:
# the operand magnitudes (41-bit abs/negate), the magnitude partial products,
# the fpu_multiply prologue and fpu_norm each own a cycle, so its result
# latency is 3.  This matches besm6_fpu_unit and its TB contract.
_RETIMED = {
    "fp_add": (2.0, 1.0),
    "fp_mul": (3.0, 1.0),
    "fp_exp": (2.0, 1.0),
    "fp_div": (24.0, 24.0),
    "fp_pack": (8.0, 8.0),
    "fp_misc": (2.0, 1.0),
}

# 2-stage pipelined fast path (unpack/align, then compute+normalise/round)
# with the divider and pack/unpack kept as serialised slow units.
_PIPE2 = {
    "fp_add": (3.0, 1.0),
    "fp_mul": (3.0, 1.0),
    "fp_exp": (3.0, 1.0),
    "fp_div": (20.0, 20.0),
    "fp_pack": (6.0, 6.0),
    "fp_misc": (3.0, 1.0),
}

# 3-stage fully pipelined fast path; radix-4 divider, 8-bit/cycle pack.
_PIPE3 = {
    "fp_add": (4.0, 1.0),
    "fp_mul": (4.0, 1.0),
    "fp_exp": (4.0, 1.0),
    "fp_div": (16.0, 16.0),
    "fp_pack": (4.0, 4.0),
    "fp_misc": (4.0, 1.0),
}


def _expand(spec: Mapping[str, Tuple[float, float]]) -> Tuple[Dict[str, float],
                                                               Dict[str, float]]:
    latency = {name: float(spec[name][0]) for name in FPU_CLASSES}
    interval = {name: float(spec[name][1]) for name in FPU_CLASSES}
    return latency, interval


_COMB_LAT, _COMB_INT = _expand(
    {name: (_COMB_L, _COMB_II) for name in FPU_CLASSES}
)
_MC_LAT, _MC_INT = _expand(_MC)
_RET_LAT, _RET_INT = _expand(_RETIMED)
_P2_LAT, _P2_INT = _expand(_PIPE2)
_P3_LAT, _P3_INT = _expand(_PIPE3)


OPTIONS: Mapping[str, FpuOption] = {
    "comb": FpuOption(
        name="comb",
        title="Keep combinational FPU in MEM-WB",
        latency=_COMB_LAT,
        interval=_COMB_INT,
        area_index=1.00,
        ff_delta=0,
        fmax_note=(
            "no change; FPU path remains the likely fmax limiter. Any fmax "
            "claim needs STA."
        ),
        verification_note=(
            "no RTL change; existing FPU lockstep remains the reference."
        ),
        description=(
            "Current design.  fpu_exec is evaluated from architectural A/Y/R "
            "in MEM-WB; divide and pack/unpack loops are fully unrolled."
        ),
    ),
    "mc": FpuOption(
        name="mc",
        title="Multi-cycle in-place FPU with explicit stall/ready",
        latency=_MC_LAT,
        interval=_MC_INT,
        area_index=0.55,
        ff_delta=250,
        fmax_note=(
            "largest cell reduction; relative fmax gain is STA-gated and "
            "bounded by the remaining add/normalise path (estimate 1.2-1.8x "
            "only if that path is also split)."
        ),
        verification_note=(
            "new busy/done FSM, one operation in flight, result captured at "
            "done; lockstep by retire must be unchanged, plus stall/ready "
            "directed tests and random back-to-back FPU."
        ),
        description=(
            "One operation owns the FPU for its whole latency, MEM-WB holds "
            "the owning instruction and freezes younger work.  Divide is "
            "radix-2 (<=40 cycles), pack/unpack 6 bits/cycle, multiplier 4 "
            "cycles, add/normalise 3 cycles."
        ),
    ),
    "retimed": FpuOption(
        name="retimed",
        title="Partial retiming: fast ops mostly comb, long loops registered",
        latency=_RET_LAT,
        interval=_RET_INT,
        area_index=0.75,
        ff_delta=150,
        fmax_note=(
            "removes the divider and pack/unpack loops from the critical "
            "path; the multiplier pre-cone is split into magnitude and "
            "partial-product stages (MUL latency 3), add/normalise are still "
            "one stage each (estimate 1.15-1.40x, STA-gated)."
        ),
        verification_note=(
            "smallest RTL delta: a ready/stall wrapper around the long "
            "operations, fast operations unchanged.  Lockstep plus slow-op "
            "stall tests."
        ),
        description=(
            "Keep one-cycle add/sub/exp/misc and a two-stage MUL (operand "
            "magnitudes, then partial products) behind the fast-path "
            "registers; register the 40-iteration divider and 48-iteration "
            "pack/unpack loops behind a multi-cycle stall.  Lowest risk if "
            "STA shows divide/pack dominate."
        ),
    ),
    "pipe2": FpuOption(
        name="pipe2",
        title="2-stage pipelined FPU fast path + serialised div/pack",
        latency=_P2_LAT,
        interval=_P2_INT,
        area_index=0.80,
        ff_delta=300,
        fmax_note=(
            "two registered fast-path stages cut add/mul/normalise; separate "
            "slow units keep divide/pack out of the fast path (estimate "
            "1.35-1.75x, STA-gated)."
        ),
        verification_note=(
            "adds a result-valid pipeline and a dependency/scoreboard "
            "handshake.  Needs FPU-to-FPU forwarding or a fixed bubble, plus "
            "back-to-back and dependent FPU directed tests."
        ),
        description=(
            "S0 unpack/align/exponent, S1 compute + normalise/round for "
            "add/mul/exp/misc.  Divide is a 20-cycle radix-4 unit and "
            "pack/unpack 6 cycles; both still stall issue."
        ),
    ),
    "pipe3": FpuOption(
        name="pipe3",
        title="3-stage pipelined FPU fast path + radix-4 div/pack",
        latency=_P3_LAT,
        interval=_P3_INT,
        area_index=0.90,
        ff_delta=450,
        fmax_note=(
            "best fast-path split but highest FF/control cost; the serialised "
            "divider is still the ceiling for divide-heavy code (estimate "
            "1.45-1.95x, STA-gated)."
        ),
        verification_note=(
            "most control state: three valid stages, in-order result queue, "
            "scoreboard, precise stalls on exceptions/extracode.  Full "
            "lockstep plus pipeline-drain/exception tests."
        ),
        description=(
            "S0 unpack/align, S1 multiply array or significand add, S2 "
            "normalise/round/pack.  Radix-4 divide (16 cycles), 4-cycle "
            "pack/unpack.  Highest throughput but most hazard logic."
        ),
    ),
}


# ---------------------------------------------------------------------------
# Result structures
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FpuResult:
    option: str
    mix_name: str
    cpi: float
    base_cpi: float
    fpu_stall: float
    fpu_issue_stall: float
    fpu_dependency_stall: float
    fp_fraction: float
    inst_per_cycle: float
    cycles_per_instruction: float
    fetch_words_per_instruction: float
    data_words_per_instruction: float
    port_words_per_instruction: float
    port_floor: float
    fetch_collision_stall: float
    load_use_stall: float
    branch_stall: float
    extracode_stall: float
    memory_ports: int
    fetch_fifo_depth: float
    branch_penalty: float
    extracode_latency: float
    load_use_penalty: float
    fetch_reuse: float
    dependency_rate: float
    fpu_cycles_by_class: Mapping[str, float] = field(default_factory=dict)
    mix: Mapping[str, float] = field(default_factory=dict)
    claim: str = MODEL_CLAIM

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)

    def cycles_for(self, instruction_count: int) -> float:
        if instruction_count < 0:
            raise ValueError("instruction_count must be >= 0")
        return self.cycles_per_instruction * float(instruction_count)


def fetch_words_per_instruction(fetch_reuse: float) -> float:
    if not math.isfinite(fetch_reuse) or not (0.0 <= fetch_reuse <= 1.0):
        raise ValueError("fetch_reuse must be finite and in [0, 1]")
    return 1.0 / (1.0 + fetch_reuse)


def base_cpi(
    mix: InstructionMix,
    *,
    fetch_reuse: float = DEFAULT_FETCH_REUSE,
    memory_ports: int = DEFAULT_MEMORY_PORTS,
    fetch_fifo_depth: int = DEFAULT_FETCH_FIFO_DEPTH,
    branch_penalty: float = DEFAULT_BRANCH_PENALTY,
    extracode_latency: float = DEFAULT_EXTRACODE_LATENCY,
    load_use_penalty: float = DEFAULT_LOAD_USE_PENALTY,
) -> Dict[str, float]:
    """Existing non-FPU first-order CPI breakdown."""
    if memory_ports not in (1, 2):
        raise ValueError("memory_ports must be 1 or 2")
    if not isinstance(fetch_fifo_depth, int) or fetch_fifo_depth < 0:
        raise ValueError("fetch_fifo_depth must be a non-negative integer")
    for name, value in (
        ("branch_penalty", branch_penalty),
        ("extracode_latency", extracode_latency),
        ("load_use_penalty", load_use_penalty),
    ):
        if not math.isfinite(value) or value < 0.0:
            raise ValueError(f"{name} must be finite and >= 0")
    if extracode_latency < 1.0:
        raise ValueError("extracode_latency must be >= 1 (one issue cycle)")

    norm = mix.normalized()
    fetch_words = fetch_words_per_instruction(fetch_reuse)
    data_words = norm.data_accesses
    if memory_ports == 1:
        port_floor = max(1.0, data_words + fetch_words)
        collision = (data_words * fetch_words) / float(fetch_fifo_depth + 1)
        port_words = data_words + fetch_words
    else:
        port_floor = max(1.0, data_words, fetch_words)
        collision = 0.0
        port_words = max(data_words, fetch_words)

    load_use = norm.load * load_use_penalty
    branch = norm.branch * branch_penalty
    extracode = norm.extracode * max(0.0, extracode_latency - 1.0)
    total = port_floor + collision + load_use + branch + extracode
    return {
        "cpi": max(1.0, total),
        "port_floor": port_floor,
        "fetch_collision_stall": collision,
        "load_use_stall": load_use,
        "branch_stall": branch,
        "extracode_stall": extracode,
        "fetch_words_per_instruction": fetch_words,
        "data_words_per_instruction": data_words,
        "port_words_per_instruction": port_words,
    }


def estimate(
    mix: InstructionMix,
    option: FpuOption | str,
    *,
    mix_name: str = "custom",
    fetch_reuse: float = DEFAULT_FETCH_REUSE,
    memory_ports: int = DEFAULT_MEMORY_PORTS,
    fetch_fifo_depth: int = DEFAULT_FETCH_FIFO_DEPTH,
    branch_penalty: float = DEFAULT_BRANCH_PENALTY,
    extracode_latency: float = DEFAULT_EXTRACODE_LATENCY,
    load_use_penalty: float = DEFAULT_LOAD_USE_PENALTY,
    dependency_rate: float = DEFAULT_DEPENDENCY_RATE,
) -> FpuResult:
    """Evaluate one mix/FPU-structure pair.

    The result is a steady-state CPI estimate.  Pipeline fill/drain at the
    start and end of a program is folded into the latency terms only
    approximately; real fill is a per-run cost, not a per-instruction cost.
    """
    if isinstance(option, str):
        try:
            option = OPTIONS[option]
        except KeyError as exc:
            raise ValueError(
                f"unknown option {option!r}; choose from {', '.join(OPTIONS)}"
            ) from exc
    if not math.isfinite(dependency_rate) or not (0.0 <= dependency_rate <= 1.0):
        raise ValueError("dependency_rate must be finite and in [0, 1]")
    for cls in FPU_CLASSES:
        latency = float(option.latency[cls])
        interval = float(option.interval[cls])
        if not math.isfinite(latency) or latency < 1.0:
            raise ValueError(f"{option.name}.{cls} latency must be >= 1")
        if not math.isfinite(interval) or interval < 1.0:
            raise ValueError(f"{option.name}.{cls} interval must be >= 1")
        if interval > latency + EPS:
            raise ValueError(
                f"{option.name}.{cls} interval {interval} exceeds latency "
                f"{latency}"
            )

    norm = mix.normalized()
    base = base_cpi(
        norm,
        fetch_reuse=fetch_reuse,
        memory_ports=memory_ports,
        fetch_fifo_depth=fetch_fifo_depth,
        branch_penalty=branch_penalty,
        extracode_latency=extracode_latency,
        load_use_penalty=load_use_penalty,
    )

    issue = 0.0
    dependency = 0.0
    by_class: Dict[str, float] = {}
    for cls in FPU_CLASSES:
        f = norm.fp_fraction_of(cls)
        latency = float(option.latency[cls])
        interval = float(option.interval[cls])
        cls_issue = f * max(0.0, interval - 1.0)
        cls_dep = dependency_rate * f * max(0.0, latency - interval)
        issue += cls_issue
        dependency += cls_dep
        by_class[cls] = cls_issue + cls_dep

    fpu_stall = issue + dependency
    cpi = max(1.0, base["cpi"] + fpu_stall)
    if not math.isfinite(cpi):
        raise AssertionError("model produced a non-finite CPI")

    return FpuResult(
        option=option.name,
        mix_name=mix_name,
        cpi=cpi,
        base_cpi=base["cpi"],
        fpu_stall=fpu_stall,
        fpu_issue_stall=issue,
        fpu_dependency_stall=dependency,
        fp_fraction=norm.fp_fraction,
        inst_per_cycle=1.0 / cpi,
        cycles_per_instruction=cpi,
        fetch_words_per_instruction=base["fetch_words_per_instruction"],
        data_words_per_instruction=base["data_words_per_instruction"],
        port_words_per_instruction=base["port_words_per_instruction"],
        port_floor=base["port_floor"],
        fetch_collision_stall=base["fetch_collision_stall"],
        load_use_stall=base["load_use_stall"],
        branch_stall=base["branch_stall"],
        extracode_stall=base["extracode_stall"],
        memory_ports=memory_ports,
        fetch_fifo_depth=float(fetch_fifo_depth),
        branch_penalty=branch_penalty,
        extracode_latency=extracode_latency,
        load_use_penalty=load_use_penalty,
        fetch_reuse=fetch_reuse,
        dependency_rate=dependency_rate,
        fpu_cycles_by_class=by_class,
        mix={name: getattr(norm, name) for name in ALL_FRACTIONS},
    )


def estimate_matrix(
    mixes: Mapping[str, InstructionMix] = PRESETS,
    options: Sequence[str] | Mapping[str, FpuOption] = tuple(OPTIONS),
    **kwargs,
) -> List[Tuple[str, FpuResult]]:
    """Return deterministic ``(mix_name, result)`` rows for every pair."""
    rows: List[Tuple[str, FpuResult]] = []
    option_names = list(options)
    for mix_name in mixes:
        for option_name in option_names:
            rows.append((
                mix_name,
                estimate(mixes[mix_name], option_name,
                         mix_name=mix_name, **kwargs),
            ))
    return rows


def latency_table(option: FpuOption | str) -> List[Dict[str, object]]:
    """Return per-class latency/interval rows for one option."""
    if isinstance(option, str):
        option = OPTIONS[option]
    rows = []
    for cls in FPU_CLASSES:
        rows.append({
            "class": cls,
            "latency": float(option.latency[cls]),
            "interval": float(option.interval[cls]),
            "ops_per_cycle": 1.0 / float(option.interval[cls]),
        })
    return rows


# ---------------------------------------------------------------------------
# Text/CLI
# ---------------------------------------------------------------------------


def _format_matrix(rows: Sequence[Tuple[str, FpuResult]]) -> str:
    columns = (
        "mix           option    fp%   base   fpu    CPI   IPC   "
        "issue   dep"
    )
    lines = [
        "FPU planning model - 4-stage IF/ID/EX/MEM-WB (not STA)",
        columns,
        "-" * len(columns),
    ]
    for name, r in rows:
        lines.append(
            f"{name:<13} {r.option:<8} {100.0 * r.fp_fraction:>5.1f} "
            f"{r.base_cpi:>5.3f} {r.fpu_stall:>5.3f} {r.cpi:>5.3f} "
            f"{r.inst_per_cycle:>5.3f} {r.fpu_issue_stall:>5.3f} "
            f"{r.fpu_dependency_stall:>5.3f}"
        )
    return "\n".join(lines)


def _format_latency(option_name: str) -> str:
    option = OPTIONS[option_name]
    lines = [
        f"{option_name}: {option.title}",
        "class     latency  interval  ops/cycle",
        "-" * 40,
    ]
    for row in latency_table(option):
        lines.append(
            f"{row['class']:<9} {row['latency']:>7.1f} {row['interval']:>8.1f} "
            f"{row['ops_per_cycle']:>10.2f}"
        )
    lines.append(f"area_index={option.area_index:.2f} "
                 f"ff_delta={option.ff_delta:+d}")
    lines.append(option.fmax_note)
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="First-order FPU latency/throughput/CPI planning model. "
                    "Estimates only; not STA and not a cycle simulator."
    )
    parser.add_argument("--mix", choices=sorted(PRESETS),
                        help="named instruction mix (default: all in --matrix)")
    parser.add_argument("--option", choices=sorted(OPTIONS),
                        help="candidate FPU structure (default: all)")
    parser.add_argument("--matrix", action="store_true",
                        help="sweep all presets x all options")
    parser.add_argument("--op-table", choices=sorted(OPTIONS),
                        help="print per-class latency/interval for one option")
    parser.add_argument("--dependency-rate", type=float,
                        default=DEFAULT_DEPENDENCY_RATE,
                        help="fraction of FPU ops followed by a dependent "
                             "consumer (0..1, default 0.25)")
    parser.add_argument("--ports", type=int, choices=(1, 2),
                        default=DEFAULT_MEMORY_PORTS)
    parser.add_argument("--fifo", type=int, default=DEFAULT_FETCH_FIFO_DEPTH)
    parser.add_argument("--branch-penalty", type=float,
                        default=DEFAULT_BRANCH_PENALTY)
    parser.add_argument("--extracode-latency", type=float,
                        default=DEFAULT_EXTRACODE_LATENCY)
    parser.add_argument("--load-use-penalty", type=float,
                        default=DEFAULT_LOAD_USE_PENALTY)
    parser.add_argument("--fetch-reuse", type=float, default=DEFAULT_FETCH_REUSE)
    parser.add_argument("--json", action="store_true",
                        help="emit JSON instead of a text table")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.op_table:
        print(_format_latency(args.op_table))
        return 0

    common = dict(
        fetch_reuse=args.fetch_reuse,
        memory_ports=args.ports,
        fetch_fifo_depth=args.fifo,
        branch_penalty=args.branch_penalty,
        extracode_latency=args.extracode_latency,
        load_use_penalty=args.load_use_penalty,
        dependency_rate=args.dependency_rate,
    )

    if args.matrix or (args.mix is None and args.option is None):
        mixes = PRESETS
        options = tuple(OPTIONS)
    else:
        mixes = {args.mix: PRESETS[args.mix]} if args.mix else PRESETS
        options = (args.option,) if args.option else tuple(OPTIONS)

    rows = estimate_matrix(mixes, options, **common)

    if args.json:
        payload = {
            "model": "fpu_latency_model",
            "claim": MODEL_CLAIM,
            "dependency_rate": args.dependency_rate,
            "options": {
                name: {
                    "title": opt.title,
                    "latency": dict(opt.latency),
                    "interval": dict(opt.interval),
                    "area_index": opt.area_index,
                    "ff_delta": opt.ff_delta,
                    "fmax_note": opt.fmax_note,
                }
                for name, opt in OPTIONS.items()
            },
            "rows": [
                {"mix_name": name, **result.to_dict()}
                for name, result in rows
            ],
        }
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(_format_matrix(rows))
        print()
        print("All latencies/intervals are structural planning estimates; "
              "CPI is a model, not measured cycles, and no fmax is claimed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
