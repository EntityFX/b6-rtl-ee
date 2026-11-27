#!/usr/bin/env python3
"""Inventory/execute .dub suites on the current machine.

Default scope is all local sim/dubs plus C# examples. A job is not reported as
executed unless load_job_words produced words and the machine reached STOP.
Host-side preparation is labelled; it is not a guest-OS boot claim.

``--verify`` adds an explicit, additive verification record. It never promotes
STOP alone: a verified result needs source/words identity, exact output, memory
and media state at the agreed boundary, no unhandled services and a stable
replay. The only built-in independent oracle is reports/csharp-hello.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "harness"))
import dubna as D  # noqa: E402
import machine as M  # noqa: E402

DEFAULT_EXAMPLES = SIM / "examples"

BOUNDARY = "stop_after_output_flush_v1"
MASK48 = (1 << 48) - 1
SCOPE_CSHARP = "functional_csharp_equivalence"
SCOPE_REGRESSION = "functional_golden_regression"
SCOPE_SIBLING = "sibling_execution_only"
SCOPE_UNVERIFIED = "unverified_executed"
SCOPE_TIMEOUT = "timeout"
STATE_FIELDS = ("a", "y", "r", "c", "applyC", "m", "k", "h")
CSHARP_TARGET = "dubs/hello.dub"
# Derived from the source pinned by reports/csharp-hello/fixture.json. Stored
# explicitly so --manifest can be checked without consulting the local executor.
BUILTIN_WORDS_SHA256 = "62c0286643d31ddd21d0ec23868563d5294f53981ba1c6600877c628f9afce8c"
# Names mirror tools/block_suite.GOLDEN keys. The stale leading newline in that
# golden table is never treated as truth by this classifier.
REGRESSION_NAMES = frozenset({
    "hello.dub", "io.dub", "assem.dub", "hello-fortran.dub",
    "hello-fortran-source.dub", "sum10.dub", "loops.dub",
    "loops-source.dub", "math.dub", "math-source.dub", "overflow.dub",
    "overflow-source.dub", "transport_tape.dub",
    "transport_tape-source.dub",
})


def discover(paths):
    files = []
    for root in paths:
        root = Path(root)
        if root.is_file() and root.suffix.lower() == ".dub":
            files.append(root.resolve())
        elif root.is_dir():
            files.extend(p.resolve() for p in root.rglob("*.dub"))
    return sorted(set(files))


# ── evidence helpers ─────────────────────────────────────────────────────────

def canonical_bytes(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def canonical_digest(obj):
    return hashlib.sha256(canonical_bytes(obj)).hexdigest()


def words_sha256(words):
    return hashlib.sha256(
        b"".join((int(word) & MASK48).to_bytes(6, "big") for word in words)
    ).hexdigest()


def empty_media_digest():
    return canonical_digest({"disk_images": {}})


def media_digest(disk_images):
    return canonical_digest({
        "disk_images": {
            str(unit): {str(addr): int(word) & MASK48
                        for addr, word in sorted(sectors.items())}
            for unit, sectors in sorted((disk_images or {}).items())
        }
    })


def state_digest(state):
    """Digest only fields that both sides can observe; None means not mapped."""
    return canonical_digest({key: state[key] for key in sorted(state or {})
                             if state[key] is not None})


def compare_state(expected, actual):
    expected = expected or {}
    actual = actual or {}
    compared = sorted(key for key in expected
                      if expected[key] is not None and actual.get(key) is not None)
    unmapped = sorted(key for key in expected
                      if expected[key] is not None and actual.get(key) is None)
    extra = sorted(key for key in actual
                   if actual.get(key) is not None and expected.get(key) is None)
    matched = (canonical_digest({key: expected[key] for key in compared}) ==
               canonical_digest({key: actual[key] for key in compared}))
    return {
        "match": matched,
        "compared": compared,
        "unmapped": unmapped,
        "extra": extra,
        "expected_digest": canonical_digest(
            {key: expected[key] for key in compared}),
        "actual_digest": canonical_digest(
            {key: actual[key] for key in compared}),
    }


def builtin_manifest():
    return {
        "schema": "besm6-dub-verification-manifest-v1",
        "boundary": BOUNDARY,
        "targets": {
            CSHARP_TARGET: {
                "scope": SCOPE_CSHARP,
                "reference": "reports/csharp-hello/reference.json",
                "fixture": "reports/csharp-hello/fixture.json",
                "words_sha256": BUILTIN_WORDS_SHA256,
            },
        },
    }


def load_manifest(path=None):
    if path is None:
        return builtin_manifest()
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("boundary") != BOUNDARY:
        raise ValueError(f"Unsupported verification boundary: {data.get('boundary')!r}")
    if not isinstance(data.get("targets"), dict):
        raise ValueError("Verification manifest has no targets object")
    return data


def resolve_target(path, manifest):
    needle = str(path).replace("\\", "/")
    for key, target in (manifest or {}).get("targets", {}).items():
        key = str(key).replace("\\", "/")
        if needle == key or needle.endswith("/" + key):
            return target
    return None


def _oracle_path(value):
    path = Path(value)
    return path if path.is_absolute() else SIM / path


def expected_from_target(target):
    """Expand a manifest target from the independent C# reference/fixture."""
    expected = dict(target)
    if "reference" in target:
        ref = json.loads(_oracle_path(target["reference"]).read_text(encoding="utf-8"))
        if ref.get("hardwareOsBootProven") is not False:
            raise ValueError("C# reference must not claim hardware OS boot")
        result = ref.get("result", {})
        if not result.get("stopped") or result.get("errorMessage"):
            raise ValueError("C# reference did not stop cleanly")
        expected.setdefault("output", ref["output"])
        expected.setdefault("memory_sha256", ref["memory"]["sha256"])
        cpu = ref["cpu"]
        expected.setdefault("state", {
            "a": int(cpu["a"]), "y": int(cpu["y"]), "r": int(cpu["r"]),
            "c": int(bool(cpu["c"])), "applyC": int(bool(cpu["applyC"])),
            "m": [int(value) for value in cpu["m"]],
            "k": int(cpu["k"]), "h": int(bool(cpu["rightHalf"])),
        })
    if "fixture" in target:
        fixture = json.loads(_oracle_path(target["fixture"]).read_text(encoding="utf-8"))
        if fixture.get("hardwareOsBootProven") is not False:
            raise ValueError("C# fixture must not claim hardware OS boot")
        expected.setdefault("source_sha256", fixture["source"]["jobSha256"])
    expected.setdefault("media_digest", empty_media_digest())
    expected.setdefault("boundary", BOUNDARY)
    expected.setdefault("scope", SCOPE_CSHARP)
    return expected


def scope_for(snapshot):
    if snapshot.get("timeout") or not snapshot.get("halted"):
        return SCOPE_TIMEOUT
    if str(snapshot.get("load_kind") or "").startswith("compiled-sibling:"):
        return SCOPE_SIBLING
    if Path(str(snapshot.get("path", ""))).name in REGRESSION_NAMES:
        return SCOPE_REGRESSION
    return SCOPE_UNVERIFIED


def verification_disabled():
    return {
        "enabled": False, "status": "not_requested", "scope": None,
        "boundary": BOUNDARY, "evidence": {}, "compared_fields": [],
        "unmapped_fields": [], "evidence_limits": [], "unhandled": [],
        "unverified_reason": [], "replay_count": 0,
    }


def _replay_key(snapshot, expected_state):
    state = snapshot.get("state") or {}
    return canonical_digest({
        "source_sha256": snapshot.get("source_sha256"),
        "words_sha256": snapshot.get("words_sha256"),
        "output": snapshot.get("output"),
        "memory_sha256": snapshot.get("memory_sha256"),
        "media_digest": snapshot.get("media_digest"),
        "state": canonical_digest({key: state[key]
                                   for key in expected_state
                                   if state.get(key) is not None}),
        "unhandled": list(snapshot.get("unhandled") or []),
    })


def evaluate_snapshot(snapshot, target, replay_snapshots=()):
    """Pure verification gate. STOP alone never sets status=verified."""
    try:
        expected = expected_from_target(target)
    except Exception as error:  # bad oracle fails closed, never silent
        return {
            "enabled": True, "status": "unverified",
            "scope": target.get("scope", SCOPE_CSHARP), "boundary": BOUNDARY,
            "evidence": {}, "compared_fields": [], "unmapped_fields": [],
            "evidence_limits": [],
            "unhandled": list(snapshot.get("unhandled") or []),
            "unverified_reason": [f"reference_error: {type(error).__name__}: {error}"],
            "replay_count": 1 + len(tuple(replay_snapshots)),
        }

    reasons = []
    if not snapshot.get("halted"):
        reasons.append("not_halted")
    if snapshot.get("error"):
        reasons.append("execution_error")
    if snapshot.get("unhandled"):
        reasons.append("unhandled")
    for field in ("source_sha256", "words_sha256", "output",
                  "memory_sha256", "media_digest"):
        if snapshot.get(field) != expected.get(field):
            reasons.append(f"{field}_mismatch")

    state_info = compare_state(expected.get("state", {}), snapshot.get("state"))
    if not state_info["match"]:
        reasons.append("state_digest_mismatch")

    replay_snapshots = tuple(replay_snapshots)
    keys = [_replay_key(snap, expected.get("state", {}))
            for snap in (snapshot,) + replay_snapshots]
    if len(set(keys)) != 1:
        reasons.append("replay_divergence")

    limits = []
    if state_info["unmapped"]:
        limits.append("C# fields without an executor counterpart: " +
                      ", ".join(state_info["unmapped"]))
    if state_info["extra"]:
        limits.append("executor fields without a C# counterpart: " +
                      ", ".join(state_info["extra"]))
    return {
        "enabled": True,
        "status": "verified" if not reasons else "unverified",
        "scope": expected["scope"],
        "boundary": expected["boundary"],
        "evidence": {
            "source_sha256": snapshot.get("source_sha256"),
            "words_sha256": snapshot.get("words_sha256"),
            "output": snapshot.get("output"),
            "memory_sha256": snapshot.get("memory_sha256"),
            "media_digest": snapshot.get("media_digest"),
            "state_digest": state_info["actual_digest"],
            "expected_state_digest": state_info["expected_digest"],
            "reference": target.get("reference"),
            "fixture": target.get("fixture"),
        },
        "compared_fields": state_info["compared"],
        "unmapped_fields": state_info["unmapped"],
        "evidence_limits": limits,
        "unhandled": list(snapshot.get("unhandled") or []),
        "unverified_reason": reasons,
        "replay_count": 1 + len(replay_snapshots),
    }


def classify_verification(path, snapshot, manifest, replay_snapshots=()):
    target = resolve_target(path, manifest)
    if target is not None:
        return evaluate_snapshot(snapshot, target, replay_snapshots)
    scope = scope_for(snapshot)
    reason = {
        SCOPE_SIBLING: "compiled-sibling parity is not an independent oracle",
        SCOPE_REGRESSION: "local golden baseline is not an independent oracle",
        SCOPE_TIMEOUT: "halt not reached at the agreed boundary",
    }.get(scope, "no independent per-file reference")
    return {
        "enabled": True, "status": scope, "scope": scope,
        "boundary": BOUNDARY, "evidence": {}, "compared_fields": [],
        "unmapped_fields": [], "evidence_limits": [],
        "unhandled": list(snapshot.get("unhandled") or []),
        "unverified_reason": [reason], "replay_count": 0,
    }


def verification_summary(records):
    statuses = {}
    for record in records:
        status = record.get("verification", {}).get("status", "not_requested")
        statuses[status] = statuses.get(status, 0) + 1
    verified = sum(1 for record in records
                   if record.get("executed")
                   and record.get("verification", {}).get("status") == "verified")
    return {"verified": verified, "statuses": dict(sorted(statuses.items()))}


def _load_words(path):
    return D.load_job_words(D.parse_dub(path), path)


def functional_state(cpu):
    """Map ChipCPU to C# field names; None marks an absent executor field.

    C# RightInstruction is the half *after* the executed one; ChipCPU.half is
    the current half (0 left, 1 right). At the STOP boundary the two are
    inverted. ChipCPU has no R or ApplyC cell, so those fields stay None and
    are reported as evidence limits, never invented.
    """
    return {
        "a": int(cpu.a) & MASK48,
        "y": int(cpu.y) & MASK48,
        "r": None,
        "c": int(bool(cpu.overflow)),
        "applyC": None,
        "m": [int(value) & 0x7FFF for value in cpu.m],
        "k": int(cpu.pc) & 0x7FFF,
        "h": 0 if int(cpu.half) else 1,
    }


def make_functional_snapshot(path, max_halves=200_000):
    path = Path(path)
    snapshot = {
        "path": str(path), "executed": False, "halted": False, "halves": 0,
        "output": "", "error": None, "unhandled": [], "timeout": False,
        "source_sha256": "", "words_sha256": "", "memory_sha256": "",
        "media_digest": empty_media_digest(), "state": {}, "load_kind": None,
    }
    try:
        words, kind = _load_words(path)
        snapshot["source_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        snapshot["words_sha256"] = words_sha256(words)
        snapshot["load_kind"] = kind
        result = D.run_dub(path, max_halves=max_halves)
        cpu = result.cpu
        snapshot.update(
            executed=True, halted=result.halted, halves=result.halves,
            output=result.output, timeout=not result.halted,
            unhandled=list(cpu.io.unhandled),
            memory_sha256=words_sha256(cpu.dump_memory(32768)),
            media_digest=media_digest(cpu.io.disk_images),
            state=functional_state(cpu),
        )
    except Exception as error:
        snapshot["error"] = f"{type(error).__name__}: {error}"
    return snapshot


def snapshot_from_record(path, record, job=None):
    words = (job.words if job is not None else [])
    return {
        "path": str(path), "executed": record["executed"],
        "halted": record["halted"], "halves": record["halves"],
        "output": record["output"], "error": record["error"],
        "unhandled": [], "timeout": not record["halted"] and record["executed"],
        "source_sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
        "words_sha256": words_sha256(words), "memory_sha256": "",
        "media_digest": "", "state": {}, "load_kind": record["load_kind"],
    }


# ── inventory / execute ──────────────────────────────────────────────────────

def classify(machine, path, run=False, max_halves=200_000, verify=False,
             manifest=None, replay=2):
    record = {"file": str(path), "name": path.stem, "loaded": False, "load_kind": None,
              "executed": False, "halted": False, "halves": 0, "output": "",
              "error": None, "seconds": 0.0, "verification": verification_disabled()}
    job = None
    start = time.monotonic()
    try:
        job = machine.accept(path)
        record.update(loaded=True, load_kind=job.load_kind, words=len(job.words),
                      base=job.job.trans_main if job.job.trans_main is not None else D.DEFAULT_LOAD_BASE,
                      error=job.error)
        if not job.prepared:
            record["loaded"] = False
        elif run:
            result = machine.run(job, max_halves=max_halves)
            record.update(executed=True, halted=result.halted, halves=result.halves,
                          output=result.output, error=None)
    except Exception as error:  # explicit per-file diagnostic, never hidden
        record["error"] = f"{type(error).__name__}: {error}"
    record["seconds"] = round(time.monotonic() - start, 3)
    if verify:
        if resolve_target(path, manifest) is not None and record["executed"]:
            snapshots = [make_functional_snapshot(path, max_halves)]
            snapshots.extend(make_functional_snapshot(path, max_halves)
                             for _ in range(max(0, int(replay) - 1)))
            record["verification"] = classify_verification(
                path, snapshots[0], manifest, snapshots[1:])
        else:
            record["verification"] = classify_verification(
                path, snapshot_from_record(path, record, job), manifest)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", type=Path,
                        help="files/directories; default: sim/dubs and C# examples")
    parser.add_argument("--run", action="store_true", help="actually execute prepared jobs")
    parser.add_argument("--max-halves", type=int, default=200_000)
    parser.add_argument("--json", type=Path)
    parser.add_argument("--limit-failures", type=int, default=40)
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
    roots = args.paths or [SIM / "dubs", DEFAULT_EXAMPLES]
    files = discover(roots)
    machine = M.Besm6Machine()
    manifest = load_manifest(args.manifest) if args.verify else None
    records = [classify(machine, path, args.run, args.max_halves,
                        args.verify, manifest, args.replay) for path in files]
    summary = {
        "files": len(records),
        "accepted": machine.inventory()["accepted"],
        "loaded": sum(r["loaded"] for r in records),
        "executed": sum(r["executed"] for r in records),
        "halted": sum(r["halted"] for r in records),
        "load_kinds": machine.inventory()["load_kinds"],
        "errors": machine.inventory()["errors"],
        "run": args.run,
        "verify": args.verify,
        "boundary": BOUNDARY if args.verify else None,
        "verification": verification_summary(records),
    }
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps({"summary": summary, "results": records},
                                          ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    failures = [r for r in records if r["error"]]
    for record in failures[:args.limit_failures]:
        print(f"FAIL {record['file']}: {record['error']}")
    if len(failures) > args.limit_failures:
        print(f"... {len(failures) - args.limit_failures} more failures (see JSON)")
    if args.fail_unverified and args.verify:
        unverified = [r for r in records
                      if r["verification"]["status"] != "verified"]
        for record in unverified[:args.limit_failures]:
            print(f"UNVERIFIED {record['file']}: "
                  f"{'; '.join(record['verification']['unverified_reason'])}")
        if len(unverified) > args.limit_failures:
            print(f"... {len(unverified) - args.limit_failures} more unverified (see JSON)")
        return 0 if not failures and not unverified else 1
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
