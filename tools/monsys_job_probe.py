#!/usr/bin/env python3
"""Explicit hosted diagnostic: stage .dub on drum 1 and run guest MONSYS.

Uses either a C# load-time fixture or a source-backed Python bootstrap, and
BlockIo. `--stream` writes guest output to stdout as lines are emitted; the
machine-readable summary then goes to stderr. Not a native/hardware boot, not
a verification of job output, and not the default .dub execution path.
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
sys.path.insert(0, str(ROOT / "chips"))
import dubna  # noqa: E402
from monsys_job import DRUM_WORDS, stage_job  # noqa: E402
from boot_probe import load_fixture  # noqa: E402
from monsys_bootstrap import prepare_hosted_bootstrap  # noqa: E402


def prepare(job_path, fixture_path):
    """Create a diagnostic machine; validate inputs before mutating its drum."""
    job_path, fixture_path = Path(job_path), Path(fixture_path)
    data = job_path.read_bytes()
    lines = data.decode("utf-8-sig").splitlines()
    if any(dubna.parse_control_card(line)[0] == "tape" for line in lines
           if line.startswith("*")):
        raise ValueError("job tape cards are not supported by this diagnostic")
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


def run(machine, io, max_steps, stream=False):
    if type(max_steps) is not int or max_steps < 1:
        raise ValueError("max_steps must be positive")
    steps = 0
    error = None
    printed = 0

    def flush_new():
        nonlocal printed
        if not stream:
            return
        lines = io.io.output
        while printed < len(lines):
            sys.stdout.write(lines[printed])
            printed += 1
        sys.stdout.flush()

    try:
        while steps < max_steps and not machine.halted:
            machine.step()
            steps += 1
            flush_new()
            if io.unhandled:
                error = "unhandled extracode: " + ", ".join(io.unhandled)
                break
            if len(machine.trace) >= 4096:
                machine.trace.clear()  # diagnostic bounds memory; not CPU state
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    finally:
        if machine.halted and callable(getattr(io, "finish", None)):
            io.finish()
        flush_new()

    result = {"steps": steps, "halted": machine.halted, "error": error,
              "unhandled": list(io.unhandled), "k_octal": f"{machine.fetch.k:o}",
              "half": machine.fetch.half,
              "output": "".join(io.io.output),
              "verified": False, "hardwareOsBootProven": False}
    if stream:
        summary = {key: value for key, value in result.items() if key != "output"}
        summary["output_streamed"] = True
        print(json.dumps(summary, ensure_ascii=False, indent=2), file=sys.stderr)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--fixture", type=Path)
    source.add_argument("--monsys-tape", type=Path,
                        help="directly prepare C#-equivalent bootstrap from this image")
    parser.add_argument("--expected-tape-sha256",
                        help="required with --monsys-tape")
    parser.add_argument("--max-steps", type=int, default=10000)
    parser.add_argument("--hosted-diagnostic", action="store_true", required=True,
                        help="explicitly opt into hosted extracode services")
    parser.add_argument("--stream", action="store_true",
                        help="print guest output to stdout as soon as it is emitted")
    args = parser.parse_args()
    if args.monsys_tape is not None:
        if args.expected_tape_sha256 is None:
            parser.error("--expected-tape-sha256 is required with --monsys-tape")
        machine, io, info = prepare_hosted_bootstrap(
            args.job, args.monsys_tape, expected_sha256=args.expected_tape_sha256,
            hosted_diagnostic=True)
    else:
        if args.expected_tape_sha256 is not None:
            parser.error("--expected-tape-sha256 is only valid with --monsys-tape")
        machine, io, info = prepare(args.job, args.fixture)
    result = run(machine, io, args.max_steps, stream=args.stream)
    if not args.stream:
        print(json.dumps({**info, **result}, ensure_ascii=False, indent=2))
    return 0 if result["halted"] and not result["error"] and not result["unhandled"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
