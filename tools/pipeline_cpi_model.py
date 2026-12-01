#!/usr/bin/env python3
"""First-order CPI model for a proposed in-order BESM-6 pipeline.

This is a planning model, not a cycle-accurate simulator and not a timing
analysis.  It answers one narrow question: given an instruction mix, a fetch
reuse factor, a memory-port count, a fetch-FIFO depth, a branch penalty and an
extracode latency, what steady-state CPI should an in-order single-issue
pipeline be expected to reach?

The primary profile is the fixed **4-stage** pipeline
``IF / ID / EX / MEM-WB``.  The model's default one-cycle load-use penalty and
one/two-cycle branch penalty correspond to that profile.  A future 5-stage
split is only a sensitivity check (usually ``--load-use-penalty 2`` and
``--branch-penalty 2``); it is not the recommended implementation.

The model is deliberately transparent.  Each term is reported separately so a
reviewer can replace it with a measured number later:

    CPI = max(1, port demand)
          + fetch/data port collision
          + load-use stalls
          + branch penalty
          + extracode drain latency

Definitions
-----------
* ``fetch_words_per_instruction = 1 / (1 + fetch_reuse)``.  A BESM-6 word
  contains two 24-bit halves, so perfect reuse (``fetch_reuse=1``) costs half a
  fetch word per instruction; no reuse (``fetch_reuse=0``) costs one word.
* Data words per instruction are ``load + store``.  Stack forms that perform
  two data transactions are represented by a larger load/store fraction, not
  by changing the model shape.
* Single port: fetch and data share one word port, so the structural floor is
  ``data + fetch``.  Dual port: fetch and data have separate ports, so the
  floor is ``max(data, fetch)``.
* A fetch FIFO can hide latency but cannot reduce the number of words read.
  Its effect is modelled as a residual collision wait
  ``data * fetch / (depth + 1)`` on a single port.  Depth 0 means no FIFO.
* Every load costs one load-use bubble at the default ``load_use_penalty=1``.
* ``branch_penalty`` is cycles lost per branch (redirect plus refill).
* An extracode stalls the pipeline for ``extracode_latency`` cycles; one of
  those cycles is already the instruction's own issue slot, so the extra cost
  is ``max(0, latency - 1)`` per extracode.

The model is deterministic and uses only the Python standard library.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass, asdict
from typing import Dict, Iterable, List, Mapping, Sequence, Tuple

DEFAULT_MEASURED_CPI = 4.2
DEFAULT_EXTRACODE_LATENCY = 8.0
DEFAULT_LOAD_USE_PENALTY = 1.0
DEFAULT_PIPELINE_STAGES = 4
STAGE_PROFILE = "IF/ID/EX/MEM-WB"
EPS = 1e-9


@dataclass(frozen=True)
class InstructionMix:
    """Fractional instruction mix.  Unspecified remainder is register-only."""

    register: float = 0.0
    load: float = 0.0
    store: float = 0.0
    branch: float = 0.0
    extracode: float = 0.0

    def normalized(self) -> "InstructionMix":
        """Validate and return a copy whose fractions sum to exactly one.

        A sum below one is treated as register/compute work.  A sum above one
        is an input error: it would silently double-count instructions.
        """
        values = {
            "register": float(self.register),
            "load": float(self.load),
            "store": float(self.store),
            "branch": float(self.branch),
            "extracode": float(self.extracode),
        }
        for name, value in values.items():
            if not math.isfinite(value) or value < 0.0:
                raise ValueError(f"{name} fraction must be finite and >= 0")
        total = sum(values.values())
        if total > 1.0 + EPS:
            raise ValueError(
                f"instruction fractions sum to {total:.6f}, which exceeds 1"
            )
        values["register"] += max(0.0, 1.0 - total)
        # Remove tiny floating-point crumbs so JSON and tests are stable.
        cleaned = {name: max(0.0, round(value, 12)) for name, value in values.items()}
        return InstructionMix(**cleaned)

    @property
    def total(self) -> float:
        return (self.register + self.load + self.store + self.branch
                + self.extracode)

    @property
    def data_accesses(self) -> float:
        """Data words touched per instruction (loads plus stores)."""
        return self.load + self.store


# Approximate mixes requested for the planning exercise.  These are not
# trace-derived measurements; see docs/pipeline-plan.md.
PRESETS: Mapping[str, InstructionMix] = {
    "dhrystone": InstructionMix(
        register=0.54, load=0.20, store=0.10, branch=0.15, extracode=0.01
    ),
    "memory-heavy": InstructionMix(
        register=0.30, load=0.35, store=0.20, branch=0.15, extracode=0.00
    ),
    "register-heavy": InstructionMix(
        register=0.70, load=0.10, store=0.05, branch=0.10, extracode=0.05
    ),
    "bemsh-io": InstructionMix(
        register=0.50, load=0.20, store=0.10, branch=0.00, extracode=0.20
    ),
}


@dataclass(frozen=True)
class CpiResult:
    """Breakdown of one model evaluation.  All cycles are per instruction."""

    cpi: float
    cycles_per_instruction: float
    speedup_vs_measured: float
    measured_cpi: float
    port_floor: float
    fetch_collision_stall: float
    load_use_stall: float
    branch_stall: float
    extracode_stall: float
    fetch_words_per_instruction: float
    data_words_per_instruction: float
    port_words_per_instruction: float
    mix: Mapping[str, float]
    memory_ports: int
    fetch_fifo_depth: float
    branch_penalty: float
    extracode_latency: float
    load_use_penalty: float
    fetch_reuse: float
    pipeline_stages: int
    stage_profile: str

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)

    def cycles_for(self, instruction_count: int) -> float:
        if instruction_count < 0:
            raise ValueError("instruction_count must be >= 0")
        return self.cycles_per_instruction * float(instruction_count)


def fetch_words_per_instruction(fetch_reuse: float) -> float:
    """Return fetch words per instruction for a two-half word format."""
    if not math.isfinite(fetch_reuse) or not (0.0 <= fetch_reuse <= 1.0):
        raise ValueError("fetch_reuse must be finite and in [0, 1]")
    return 1.0 / (1.0 + fetch_reuse)


def estimate_cpi(
    mix: InstructionMix,
    *,
    fetch_reuse: float = 1.0,
    memory_ports: int = 1,
    fetch_fifo_depth: int = 4,
    branch_penalty: float = 1.0,
    extracode_latency: float = DEFAULT_EXTRACODE_LATENCY,
    load_use_penalty: float = DEFAULT_LOAD_USE_PENALTY,
    measured_cpi: float = DEFAULT_MEASURED_CPI,
    pipeline_stages: int = DEFAULT_PIPELINE_STAGES,
) -> CpiResult:
    """Evaluate the first-order pipeline CPI model.

    Parameters are intentionally explicit so a later calibrated model can keep
    the same call shape.  The reported case is the fixed 4-stage profile; the
    model rejects other depths so a 5-stage experiment cannot be mistaken for
    the recommendation.
    """
    if pipeline_stages != DEFAULT_PIPELINE_STAGES:
        raise ValueError(
            "this planning model reports the fixed 4-stage profile only; "
            "use branch_penalty/load_use_penalty for a future sensitivity check"
        )
    if memory_ports not in (1, 2):
        raise ValueError("memory_ports must be 1 or 2")
    if not isinstance(fetch_fifo_depth, int) or fetch_fifo_depth < 0:
        raise ValueError("fetch_fifo_depth must be a non-negative integer")
    for name, value in (
        ("branch_penalty", branch_penalty),
        ("extracode_latency", extracode_latency),
        ("load_use_penalty", load_use_penalty),
        ("measured_cpi", measured_cpi),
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
        # Residual wait above the structural floor.  Deeper FIFO absorbs more
        # of the fetch/data interleaving, but never removes a word access.
        fetch_collision = (data_words * fetch_words) / float(fetch_fifo_depth + 1)
        port_words = data_words + fetch_words
    else:
        port_floor = max(1.0, data_words, fetch_words)
        fetch_collision = 0.0
        port_words = max(data_words, fetch_words)

    load_use = norm.load * load_use_penalty
    branch = norm.branch * branch_penalty
    extracode = norm.extracode * max(0.0, extracode_latency - 1.0)

    cpi = port_floor + fetch_collision + load_use + branch + extracode
    if not math.isfinite(cpi) or cpi < 1.0 - EPS:
        raise AssertionError("model produced an invalid CPI")
    # Do not clamp to exactly 1.0 silently if a future term becomes negative;
    # validation above keeps every term non-negative.
    cpi = max(1.0, cpi)
    speedup = measured_cpi / cpi if cpi > 0.0 else float("inf")

    return CpiResult(
        cpi=cpi,
        cycles_per_instruction=cpi,
        speedup_vs_measured=speedup,
        measured_cpi=measured_cpi,
        port_floor=port_floor,
        fetch_collision_stall=fetch_collision,
        load_use_stall=load_use,
        branch_stall=branch,
        extracode_stall=extracode,
        fetch_words_per_instruction=fetch_words,
        data_words_per_instruction=data_words,
        port_words_per_instruction=port_words,
        mix={
            "register": norm.register,
            "load": norm.load,
            "store": norm.store,
            "branch": norm.branch,
            "extracode": norm.extracode,
        },
        memory_ports=memory_ports,
        fetch_fifo_depth=float(fetch_fifo_depth),
        branch_penalty=branch_penalty,
        extracode_latency=extracode_latency,
        load_use_penalty=load_use_penalty,
        fetch_reuse=fetch_reuse,
        pipeline_stages=pipeline_stages,
        stage_profile=STAGE_PROFILE,
    )


def estimate_matrix(
    mixes: Mapping[str, InstructionMix],
    *,
    ports: Sequence[int] = (1, 2),
    fifo_depths: Sequence[int] = (2, 4, 8),
    branch_penalties: Sequence[float] = (1.0, 2.0),
    extracode_latency: float = DEFAULT_EXTRACODE_LATENCY,
    fetch_reuse: float = 1.0,
    load_use_penalty: float = DEFAULT_LOAD_USE_PENALTY,
    measured_cpi: float = DEFAULT_MEASURED_CPI,
    pipeline_stages: int = DEFAULT_PIPELINE_STAGES,
) -> List[Tuple[str, CpiResult]]:
    """Return deterministic ``(mix_name, result)`` rows for a parameter sweep."""
    rows: List[Tuple[str, CpiResult]] = []
    for mix_name in mixes:
        for port_count in ports:
            for depth in fifo_depths:
                for penalty in branch_penalties:
                    rows.append((
                        mix_name,
                        estimate_cpi(
                            mixes[mix_name],
                            fetch_reuse=fetch_reuse,
                            memory_ports=port_count,
                            fetch_fifo_depth=depth,
                            branch_penalty=penalty,
                            extracode_latency=extracode_latency,
                            load_use_penalty=load_use_penalty,
                            measured_cpi=measured_cpi,
                            pipeline_stages=pipeline_stages,
                        ),
                    ))
    return rows


def _format_table(rows: Iterable[Tuple[str, CpiResult]]) -> str:
    columns = (
        "mix              ports fifo branch  CPI   speedup  "
        "port  fetch  load  br    xc"
    )
    header = (
        "4-stage IF/ID/EX/MEM-WB model estimates (not STA)\n" + columns
    )
    lines = [header, "-" * len(columns)]
    for name, r in rows:
        lines.append(
            f"{name:<16} {r.memory_ports:>5} {int(r.fetch_fifo_depth):>4} "
            f"{r.branch_penalty:>6.1f} {r.cpi:>5.3f} {r.speedup_vs_measured:>8.3f} "
            f"{r.port_floor:>5.3f} {r.fetch_collision_stall:>6.3f} "
            f"{r.load_use_stall:>5.3f} {r.branch_stall:>5.3f} "
            f"{r.extracode_stall:>5.3f}"
        )
    return "\n".join(lines)


def _mix_from_args(args: argparse.Namespace) -> Tuple[str, InstructionMix]:
    explicit = any(value is not None for value in (
        args.register, args.load, args.store, args.branch, args.extracode
    ))
    if args.mix and explicit:
        raise SystemExit("--mix cannot be combined with explicit fractions")
    if explicit:
        mix = InstructionMix(
            register=args.register or 0.0,
            load=args.load or 0.0,
            store=args.store or 0.0,
            branch=args.branch or 0.0,
            extracode=args.extracode or 0.0,
        )
        return "custom", mix
    if args.mix:
        if args.mix not in PRESETS:
            raise SystemExit(
                f"unknown mix {args.mix!r}; choose from {', '.join(PRESETS)}"
            )
        return args.mix, PRESETS[args.mix]
    return "dhrystone", PRESETS["dhrystone"]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="First-order CPI model for a proposed BESM-6 pipeline. "
                    "Model estimate only; not STA and not a cycle simulator."
    )
    parser.add_argument("--mix", choices=sorted(PRESETS),
                        help="named approximate instruction mix")
    parser.add_argument("--register", type=float, help="register-only fraction")
    parser.add_argument("--load", type=float, help="load fraction")
    parser.add_argument("--store", type=float, help="store fraction")
    parser.add_argument("--branch", type=float, help="branch fraction")
    parser.add_argument("--extracode", type=float, help="extracode fraction")
    parser.add_argument("--fetch-reuse", type=float, default=1.0,
                        help="0..1; 1 means both halves of a word are used")
    parser.add_argument("--ports", type=int, choices=(1, 2), default=1,
                        help="memory ports: 1 shared or 2 (fetch + data)")
    parser.add_argument("--fifo", type=int, default=4,
                        help="fetch FIFO depth in words (0 = no FIFO)")
    parser.add_argument("--branch-penalty", type=float, default=1.0,
                        help="lost cycles per branch")
    parser.add_argument("--extracode-latency", type=float,
                        default=DEFAULT_EXTRACODE_LATENCY,
                        help="extracode boundary latency in cycles")
    parser.add_argument("--load-use-penalty", type=float,
                        default=DEFAULT_LOAD_USE_PENALTY,
                        help="stall cycles per load-use dependency")
    parser.add_argument("--measured-cpi", type=float,
                        default=DEFAULT_MEASURED_CPI,
                        help="reference CPI for relative speedup")
    parser.add_argument("--matrix", action="store_true",
                        help="sweep all four mixes, 1/2 ports, FIFO 2/4/8, "
                             "branch penalty 1/2")
    parser.add_argument("--json", action="store_true",
                        help="emit JSON instead of a text table")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.matrix:
        rows = estimate_matrix(
            PRESETS,
            extracode_latency=args.extracode_latency,
            fetch_reuse=args.fetch_reuse,
            load_use_penalty=args.load_use_penalty,
            measured_cpi=args.measured_cpi,
        )
    else:
        name, mix = _mix_from_args(args)
        result = estimate_cpi(
            mix,
            fetch_reuse=args.fetch_reuse,
            memory_ports=args.ports,
            fetch_fifo_depth=args.fifo,
            branch_penalty=args.branch_penalty,
            extracode_latency=args.extracode_latency,
            load_use_penalty=args.load_use_penalty,
            measured_cpi=args.measured_cpi,
        )
        rows = [(name, result)]

    if args.json:
        payload = {
            "model": "pipeline_cpi_model",
            "claim": "first-order planning estimate; not STA",
            "rows": [
                {"mix_name": name, **result.to_dict()}
                for name, result in rows
            ],
        }
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(_format_table(rows))
        print()
        print("CPI and speedup are model estimates, not synthesized fmax or "
              "measured hardware.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
