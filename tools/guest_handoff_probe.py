#!/usr/bin/env python3
"""Bounded guest-vector trace from a functional 48-bit snapshot, NOT a boot.

This opt-in diagnostic skips physical control-bit validation: it neither forms
nor claims any raw50 words. It stops before any nested guest extracode. The
caller must supply a snapshot hash and explicitly declare the assumed
supervisor mode. It cannot verify a guest handler, FIND, or hardware boot.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "chips"))
from decoder import NATIVE_EXTRACODES, decode  # noqa: E402
from machine_core import BlockMachine  # noqa: E402
from native_profile import NativeProfile  # noqa: E402
from supervisor_block import MATHEMATICAL  # noqa: E402

MASK48 = (1 << 48) - 1
WORDS = 32768


class _Functional48Memory:
    """Diagnostic view of the machine's one backing store, without raw50."""

    def __init__(self, backing):
        self.backing = backing

    @staticmethod
    def _panel(address, supervisor):
        if supervisor and 1 <= address <= 7:
            raise NotImplementedError("panel state is absent from a 48-bit snapshot")

    def fetch_instruction(self, address, *, right, protection_blocked, supervisor):
        self._panel(address, supervisor)
        if supervisor:
            return self.backing.read_raw(address) & MASK48
        return self.backing.read_math(address, operand=False) & MASK48

    def read_math(self, address, *, supervisor, protection_blocked):
        if address == 0:
            return 0
        self._panel(address, supervisor)
        return self.backing.read_math(address, operand=not protection_blocked) & MASK48

    def write_math(self, address, value, *, invert_left, invert_right,
                   supervisor, protection_blocked):
        self._panel(address, supervisor)
        self.backing.write_math(address, value & MASK48)

    def flush_all(self):
        return 0

    def report(self):
        return {"scope": "functional-48-only", "control_bits": "absent"}


def trace(memory, state, expected_sha256, *, max_steps=20):
    """Return a data-only trace; no I/O, host service or physical parity."""
    if not isinstance(memory, bytes) or len(memory) != WORDS * 6:
        raise ValueError("expected exactly 32768 functional 48-bit words")
    actual = hashlib.sha256(memory).hexdigest()
    if actual != expected_sha256:
        raise ValueError("functional memory SHA-256 mismatch")
    if type(max_steps) is not int or not 1 <= max_steps <= 1000:
        raise ValueError("max_steps must be 1..1000")
    if not isinstance(state, dict):
        raise ValueError("state must be an object")
    limits = {"k": 15, "half": 1, "a": 48, "y": 48, "r": 6, "c": 15}
    for name, bits in limits.items():
        value = state.get(name)
        if type(value) is not int or not 0 <= value < (1 << bits):
            raise ValueError(f"invalid {name}")
    if type(state.get("applyC")) is not bool:
        raise ValueError("invalid applyC")
    indexes = state.get("m")
    if (not isinstance(indexes, list) or len(indexes) != 16 or indexes[0] != 0
            or any(type(x) is not int or not 0 <= x < 32768 for x in indexes)):
        raise ValueError("invalid M registers")

    machine = BlockMachine()
    for address in range(WORDS):
        machine.memory.write_math(address, int.from_bytes(memory[address * 6:address * 6 + 6], "big"))
    machine.a.clock(state["a"])
    machine.y.clock(state["y"])
    machine.mode = state["r"]
    machine.address.c = state["c"]
    machine.address.apply_c = state["applyC"]
    for i, value in enumerate(indexes):
        machine.address.set_m(i, value)
    machine.fetch.branch(state["k"])
    machine.fetch.half = state["half"]
    # Functional C# dumps do not export supervisor state. This is an
    # explicitly declared experiment, not a recovered machine configuration.
    machine.supervisor_block.mode = MATHEMATICAL
    profile = NativeProfile(machine, memory=_Functional48Memory(machine.memory))
    machine.attach_native_profile(profile)

    records = []
    reason = "step_limit"
    try:
        for _ in range(max_steps):
            k, half = machine.fetch.k, machine.fetch.half
            word = profile.fetch_word(k)
            instruction = (word >> 24) if half == 0 else (word & 0xffffff)
            name = decode(instruction).name
            if records and name in NATIVE_EXTRACODES:
                reason = f"before_nested_{name}"
                break
            result = machine.step()
            records.append({"k_octal": f"{k:o}", "half": half,
                            "word_octal": f"{word:016o}", "name": result.name,
                            "effective_octal": f"{result.eff:o}",
                            "next_k_octal": f"{machine.fetch.k:o}",
                            "next_half": machine.fetch.half})
            if result.halted:
                reason = "halted"
                break
    except Exception as exc:
        reason = f"{type(exc).__name__}: {exc}"
    return {"scope": "functional-48-diagnostic-not-hardware",
            "memory_sha256": actual, "physical_control_bits": "absent",
            "initial_supervisor_mode": "assumed-mathematical",
            "hosted_service_calls": 0, "trace": records, "stop_reason": reason,
            "find_verified": False, "hardwareOsBootProven": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--memory", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--expected-sha256", required=True)
    parser.add_argument("--max-steps", type=int, default=20)
    parser.add_argument("--functional-48-diagnostic", action="store_true", required=True)
    args = parser.parse_args()
    result = trace(args.memory.read_bytes(),
                   json.loads(args.state.read_text(encoding="utf-8-sig")),
                   args.expected_sha256, max_steps=args.max_steps)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    # The diagnostic never completes FIND or boots the OS; do not return a
    # success exit status that a job runner could mistake for acceptance.
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
