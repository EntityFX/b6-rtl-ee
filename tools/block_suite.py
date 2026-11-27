#!/usr/bin/env python3
"""Run prepared .dub programs on the new block machine.

This is a diagnostic, not full acceptance. The naive GOLDEN-based ``verified``
flag is gone: a golden string is a regression baseline with a stale leading
newline, not truth. Only an independent C# reference can set ``verified``, and
the built-in manifest allows exactly reports/csharp-hello for hello.dub.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "tools"))
sys.path.insert(0, str(SIM / "harness"))
sys.path.insert(0, str(SIM / "chips"))
import dubna as D  # noqa: E402
from dub_suite import (  # noqa: E402
    BOUNDARY,
    MASK48,
    SCOPE_CSHARP,
    classify_verification,
    empty_media_digest,
    load_manifest,
    media_digest,
    resolve_target,
    verification_disabled,
    verification_summary,
    words_sha256,
)
from block_io import BlockIo  # noqa: E402
from machine_core import BlockMachine, UnsupportedInstruction  # noqa: E402

# Regression baseline only. The leading newline is stale for the functional
# path; it is deliberately NOT used as truth in the verification classifier.
GOLDEN = {
    "hello.dub": "\nHI\n",
    "io.dub": "",
    "assem.dub": "\n HELLO\n",
    "hello-fortran.dub": "\nHELLO, FORTRAN!\n",
    "hello-fortran-source.dub": "\nHELLO, FORTRAN!\n",
    "sum10.dub": "\n0000000000000000\n",
    "loops.dub": "\nOK 06\n",
    "loops-source.dub": "\nOK 06\n",
    "math.dub": "\n +241421\u23e8+01\n",
    "math-source.dub": "\n +241421\u23e8+01\n",
    "overflow.dub": "\n000077\n",
    "overflow-source.dub": "\n000077\n",
    "transport_tape.dub": "\nFROM TAPE: COST =        170\n"
                          "   20    0   10    0\n"
                          "    0   30    0   10\n"
                          "    0    0   20    0\n"
                          "TAPE READBACK OK\nDONE\n",
}
GOLDEN["transport_tape-source.dub"] = GOLDEN["transport_tape.dub"]


def discover(paths):
    files = []
    for root in paths:
        root = Path(root)
        if root.is_file() and root.suffix.lower() == ".dub":
            files.append(root.resolve())
        elif root.is_dir():
            files.extend(p.resolve() for p in root.rglob("*.dub"))
    return sorted(set(files))


def _load_job(path):
    job = D.parse_dub(path)
    words, kind = D.load_job_words(job, path)
    load_job = job
    if kind.startswith("compiled-sibling:"):
        sibling = path.with_name(kind.split(":", 1)[1])
        load_job = D.parse_dub(sibling)
    return job, words, kind, load_job


def block_state(machine):
    """Full C#-named register vector; block machine owns all of these fields."""
    bank = machine.address.registers
    return {
        "a": int(machine.a.value) & MASK48,
        "y": int(machine.y.value) & MASK48,
        "r": int(bank.register("R").value) & 0x3F,
        "c": int(bool(bank.register("C").value)),
        "applyC": int(bool(bank.register("ApplyC").value)),
        "m": [int(bank.register(f"M{index}").value) & 0x7FFF
              for index in range(16)],
        "k": int(machine.fetch.k) & 0x7FFF,
        "h": int(bool(machine.fetch.half)),
    }


def make_block_snapshot(path, max_steps, hosted_io=True):
    path = Path(path)
    snapshot = {
        "path": str(path), "executed": False, "halted": False, "halves": 0,
        "output": "", "error": None, "unhandled": [], "timeout": False,
        "source_sha256": "", "words_sha256": "", "memory_sha256": "",
        "media_digest": empty_media_digest(), "state": {}, "load_kind": None,
    }
    try:
        _job, words, kind, load_job = _load_job(path)
        snapshot["source_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        snapshot["words_sha256"] = words_sha256(words)
        snapshot["load_kind"] = kind
        machine = BlockMachine()
        machine.load_words(words, load_job.trans_main or 0o1000)
        io = machine.attach_block_io(load_job) if hosted_io else None
        extracodes = []
        if io is None:
            machine.extracode = lambda name, _eff, _m: extracodes.append(name)
        steps = machine.run(max_steps=max_steps)
        output = io.finish() if io is not None else ""
        memory = words_sha256(machine.memory.read_math(i) & MASK48
                              for i in range(32768))
        snapshot.update(
            executed=machine.halted, halted=machine.halted, halves=steps,
            output=output, timeout=not machine.halted,
            unhandled=list(io.unhandled) if io is not None else extracodes,
            memory_sha256=memory,
            media_digest=media_digest(io.io.disk_images) if io is not None
            else empty_media_digest(),
            state=block_state(machine),
        )
    except TimeoutError as error:
        snapshot["timeout"] = True
        snapshot["error"] = f"TimeoutError: {error}"
    except Exception as error:
        snapshot["error"] = f"{type(error).__name__}: {error}"
    return snapshot


def snapshot_from_record(path, record):
    return {
        "path": str(path), "executed": record["executed"],
        "halted": record["executed"], "halves": record["steps"],
        "output": record["output"], "error": record["error"],
        "unhandled": [record["unsupported"]] if record["unsupported"] else [],
        "timeout": record["timeout"], "source_sha256": "",
        "words_sha256": "", "memory_sha256": "", "media_digest": "",
        "state": {}, "load_kind": record.get("load_kind"),
    }


def run_one(path, max_steps, hosted_io=True, verify=False, manifest=None,
            replay=2):
    record = {"file": str(path), "prepared": False, "executed": False,
              "verified": False, "unsupported": None, "timeout": False,
              "steps": 0, "extracodes": [], "error": None, "output": "",
              "load_kind": None, "verification": verification_disabled()}
    try:
        _job, words, kind, load_job = _load_job(path)
        record.update(prepared=True, load_kind=kind)
        machine = BlockMachine()
        machine.load_words(words, load_job.trans_main or 0o1000)
        io = machine.attach_block_io(load_job) if hosted_io else None
        if not hosted_io:
            machine.extracode = lambda name, eff, _m: record["extracodes"].append(name)
        record["steps"] = machine.run(max_steps=max_steps)
        record["executed"] = machine.halted
        if io is not None:
            record["output"] = io.finish()
    except UnsupportedInstruction as error:
        record["unsupported"] = str(error)
    except TimeoutError as error:
        record["timeout"] = True
        record["error"] = str(error)
    except Exception as error:
        record["error"] = f"{type(error).__name__}: {error}"
    if verify:
        if resolve_target(path, manifest) is not None and record["executed"]:
            snapshots = [make_block_snapshot(path, max_steps, hosted_io)]
            snapshots.extend(make_block_snapshot(path, max_steps, hosted_io)
                             for _ in range(max(0, int(replay) - 1)))
            record["verification"] = classify_verification(
                path, snapshots[0], manifest, snapshots[1:])
        else:
            record["verification"] = classify_verification(
                path, snapshot_from_record(path, record), manifest)
        record["verified"] = record["verification"]["status"] == "verified"
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", type=Path, default=None)
    parser.add_argument("--max-steps", type=int, default=200_000)
    parser.add_argument("--hosted-io", action="store_true", default=True,
                        help="attach block-level I/O (default)")
    parser.add_argument("--no-io", action="store_false", dest="hosted_io",
                        help="diagnostic run without internal block I/O")
    parser.add_argument("--json", type=Path)
    parser.add_argument("--verify", action="store_true",
                        help="add the explicit verification classifier")
    parser.add_argument("--manifest", type=Path,
                        help="verification manifest; default: reports/csharp-hello")
    parser.add_argument("--replay", type=int, default=2,
                        help="snapshots compared for determinism (default: 2)")
    parser.add_argument("--fail-unverified", action="store_true",
                        help="exit non-zero when --verify leaves a job unverified")
    args = parser.parse_args()
    if args.replay < 1:
        parser.error("--replay must be >= 1")
    paths = args.paths or [SIM / "dubs", SIM / "examples"]
    manifest = load_manifest(args.manifest) if args.verify else None
    records = [run_one(path, args.max_steps, args.hosted_io, args.verify,
                       manifest, args.replay) for path in discover(paths)]
    summary = {
        "files": len(records),
        "prepared": sum(r["prepared"] for r in records),
        "executed": sum(r["executed"] for r in records),
        "verified": sum(r["verified"] for r in records),
        "unsupported": sum(bool(r["unsupported"]) for r in records),
        "timeout": sum(r["timeout"] for r in records),
        "errors": sum(bool(r["error"]) for r in records),
        "verify": args.verify,
        "boundary": BOUNDARY if args.verify else None,
        "verification": verification_summary(records),
        "semantics": ("block subset; --verify promotes only independent C# oracle "
                      "evidence, never a local golden string"),
    }
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps({"summary": summary, "results": records},
                                          ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    for record in records:
        if record["unsupported"]:
            print(f"UNSUPPORTED {record['file']}: {record['unsupported']}")
        elif record["timeout"]:
            print(f"TIMEOUT {record['file']}")
        elif record["error"]:
            print(f"ERROR {record['file']}: {record['error']}")
    if args.fail_unverified and args.verify:
        unverified = [r for r in records
                      if r["verification"]["status"] != "verified"]
        for record in unverified[:40]:
            print(f"UNVERIFIED {record['file']}: "
                  f"{'; '.join(record['verification']['unverified_reason'])}")
        if len(unverified) > 40:
            print(f"... {len(unverified) - 40} more unverified (see JSON)")
        return 1 if unverified else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
