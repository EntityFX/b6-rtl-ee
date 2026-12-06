#!/usr/bin/env python3
"""Audit an RTL directory migration without modifying either checkout.

Files are matched by basename across sv/rtl and sv/tb/system.  A two-line
compatibility facade is ignored only when it names an existing matching file.
Identical content at a different path is a move; changing an `include path is
reported separately. This is not an HDL equivalence proof: compile, functional,
synthesis and timing gates remain necessary.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys


RTL_DIRS = (Path("sv/rtl"), Path("sv/tb/system"))
INCLUDE = re.compile(rb'(?m)^(\s*`include\s+")([^"\r\n]+)("[^\r\n]*)$')
FACADE = re.compile(
    rb'\A// Compatibility entry point; the implementation lives in '
    rb'([a-z]+)/\.\r?\n`include "([a-z]+)/(besm6_[a-z0-9_]+\.sv)"\r?\n\Z'
)


def _is_compatibility_facade(path: Path, rtl: Path) -> bool:
    """Recognize only our exact root-level shim with a real in-tree target."""
    if path.parent != rtl:
        return False
    content = path.read_bytes()
    if path.name == "besm6_machine.sv":
        expected = (
            b'// Compatibility entry point; the implementation lives in tb/system/.\n'
            b'`include "../tb/system/besm6_machine.sv"\n'
        )
        return content.replace(b"\r\n", b"\n") == expected and (
            rtl.parent / "tb" / "system" / path.name
        ).is_file()
    match = FACADE.fullmatch(content)
    if not match:
        return False
    layer, include_layer, filename = (part.decode("ascii") for part in match.groups())
    return layer == include_layer and filename == path.name and (rtl / layer / filename).is_file()


def _index(root: Path) -> tuple[dict[str, Path], dict[str, list[str]]]:
    """Index SystemVerilog sources, reporting duplicate basenames explicitly."""
    found: dict[str, list[Path]] = {}
    rtl = root / "sv" / "rtl"
    for relative in RTL_DIRS:
        directory = root / relative
        if directory.is_dir():
            for path in directory.rglob("*.sv"):
                if path.is_file() and not _is_compatibility_facade(path, rtl):
                    found.setdefault(path.name, []).append(path)
    unique = {name: paths[0] for name, paths in found.items() if len(paths) == 1}
    duplicates = {
        name: sorted(path.relative_to(root).as_posix() for path in paths)
        for name, paths in found.items() if len(paths) > 1
    }
    return unique, duplicates


def _normalize_include_paths(content: bytes) -> bytes:
    """Mask only directory components in literal, single-line `include paths."""
    def replace(match: re.Match[bytes]) -> bytes:
        name = match.group(2).replace(b"\\", b"/").rsplit(b"/", 1)[-1]
        return match.group(1) + name + match.group(3)

    return INCLUDE.sub(replace, content)


def audit(baseline: Path, candidate: Path) -> dict:
    baseline = baseline.resolve()
    candidate = candidate.resolve()
    for root in (baseline, candidate):
        if not (root / "sv" / "rtl").is_dir():
            raise ValueError(f"missing sv/rtl directory: {root}")
    before, duplicates_before = _index(baseline)
    after, duplicates_after = _index(candidate)
    # Never treat an ambiguous filename as either a match or a simple addition.
    ambiguous = set(duplicates_before) | set(duplicates_after)
    names_before = set(before) - ambiguous
    names_after = set(after) - ambiguous
    files = []
    for name in sorted(names_before & names_after):
        old_path, new_path = before[name], after[name]
        old, new = old_path.read_bytes(), new_path.read_bytes()
        if old == new:
            status = "identical"
        elif _normalize_include_paths(old) == _normalize_include_paths(new):
            status = "include-path-only"
        else:
            status = "changed"
        files.append({
            "name": name,
            "baseline": old_path.relative_to(baseline).as_posix(),
            "candidate": new_path.relative_to(candidate).as_posix(),
            "baseline_sha256": hashlib.sha256(old).hexdigest(),
            "candidate_sha256": hashlib.sha256(new).hexdigest(),
            "status": status,
        })
    return {
        "baseline": str(baseline),
        "candidate": str(candidate),
        "files": files,
        "missing": sorted(names_before - names_after),
        "added": sorted(names_after - names_before),
        "duplicate_baseline": duplicates_before,
        "duplicate_candidate": duplicates_after,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument(
        "--allow-include-path-changes", action="store_true",
        help="accept include-directory-only edits; does not validate resolution",
    )
    parser.add_argument("--json", action="store_true", help="emit full JSON to stdout")
    args = parser.parse_args(argv)
    try:
        result = audit(args.baseline, args.candidate)
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    counts = {
        status: sum(item["status"] == status for item in result["files"])
        for status in ("identical", "include-path-only", "changed")
    }
    moved = sum(item["baseline"] != item["candidate"] for item in result["files"])
    ok = not (
        result["missing"] or result["added"] or result["duplicate_baseline"]
        or result["duplicate_candidate"] or counts["changed"]
        or (counts["include-path-only"] and not args.allow_include_path_changes)
    )
    result["summary"] = {**counts, "moved": moved, "pass": ok}
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"baseline: {result['baseline']}\ncandidate: {result['candidate']}")
        print("matched: " + ", ".join(f"{key}={value}" for key, value in counts.items()))
        print(f"moved={moved}")
        for item in result["files"]:
            if item["status"] != "identical":
                print(f"{item['status']}: {item['baseline']} -> {item['candidate']}")
        for key in ("missing", "added", "duplicate_baseline", "duplicate_candidate"):
            if result[key]:
                print(f"{key}: {json.dumps(result[key], ensure_ascii=False)}")
        print("PASS" if ok else "FAIL")
        print("Source integrity only; include resolution and RTL equivalence not proven.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
