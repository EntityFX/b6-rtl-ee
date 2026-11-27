#!/usr/bin/env python3
"""Explicit hosted diagnostic: stage .dub on drum 1 and run guest MONSYS.

Uses a C# load-time bootstrap fixture and BlockIo. Not a native/hardware boot,
not a verification of job output, and not the default .dub execution path.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness"))
sys.path.insert(0, str(ROOT / "tools"))
import dubna  # noqa: E402
from monsys_job import DRUM_WORDS, stage_job  # noqa: E402
from boot_probe import load_fixture  # noqa: E402


def prepare(job_path, fixture_path):
    """Create a diagnostic machine; validate inputs before mutating its drum."""
    job_path, fixture_path = Path(job_path), Path(fixture_path)
    data = job_path.read_bytes()
    parsed = dubna.parse_dub(job_path)
    if any(directive == "tape" for directive, _ in parsed.cards):
        raise ValueError("job tape cards are not supported by this diagnostic")
    lines = data.decode("utf-8-sig").splitlines()
    words = stage_job(lines)
    manifest = json.loads((fixture_path / "fixture.json").read_text(encoding="utf-8-sig"))
    if manifest.get("loadKind") != "hosted-monsys-bootstrap":
        raise ValueError("fixture is not a MONSYS bootstrap")
    for descriptor in [manifest["memory"], *manifest["media"]]:
        file = fixture_path / descriptor["file"]
        if hashlib.sha256(file.read_bytes()).hexdigest() != descriptor["sha256"]:
            raise ValueError(f"fixture checksum mismatch: {file}")
    machine, io = load_fixture(fixture_path)
    io.load_drum(1, words + [0] * (DRUM_WORDS - len(words)))
    return machine, io, {"source_sha256": hashlib.sha256(data).hexdigest(),
                         "staged_words": len(words),
                         "scope": "hosted-diagnostic-not-hardware-boot"}


def run(machine, io, max_steps):
    if type(max_steps) is not int or max_steps < 1:
        raise ValueError("max_steps must be positive")
    steps = 0
    error = None
    try:
        while steps < max_steps and not machine.halted:
            machine.step()
            steps += 1
            if io.unhandled:
                error = "unhandled extracode: " + ", ".join(io.unhandled)
                break
            if len(machine.trace) >= 4096:
                machine.trace.clear()  # diagnostic bounds memory; not CPU state
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    output = io.finish() if machine.halted else "".join(io.io.output)
    return {"steps": steps, "halted": machine.halted, "error": error,
            "unhandled": list(io.unhandled), "k_octal": f"{machine.fetch.k:o}",
            "half": machine.fetch.half, "output": output,
            "verified": False, "hardwareOsBootProven": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--max-steps", type=int, default=10000)
    parser.add_argument("--hosted-diagnostic", action="store_true", required=True,
                        help="explicitly opt into hosted extracode services")
    args = parser.parse_args()
    machine, io, info = prepare(args.job, args.fixture)
    result = run(machine, io, args.max_steps)
    print(json.dumps({**info, **result}, ensure_ascii=False, indent=2))
    return 0 if result["halted"] and not result["error"] and not result["unhandled"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
