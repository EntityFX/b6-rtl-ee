#!/usr/bin/env python3
"""Read-only lint/CLI for B-verified chip-spec evidence requirements.

Checks structure and forbidden claim patterns in evidence requirements JSON.
This tool never writes files.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SCHEMA_V1 = "besm6-b-verified-evidence-v1"
SCHEMA_V2 = "besm6-b-verified-evidence-v2"
ALLOWED_STATUSES_V1 = {"missing", "secondary_only", "blocked"}
ALLOWED_STATUSES_V2 = {"user_accepted", "missing"}
REQUIRED_FIELDS = {
    "pinout",
    "function_table",
    "polarity",
    "setup_hold_recovery_removal",
    "ras_cas_ac",
    "supply",
    "package",
    "source_scan_page",
}

# Numeric claim patterns in metadata string values. Field names/ids are keys,
# so scanning only string values avoids flagging identifiers like "pinout".
NUMERIC_CLAIM_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:ns|us|ms|mA|uA|µA|A|V|mV|MHz|kHz|Hz|pf|pF|mW|W)\b"
)
TIMING_FIELD_VALUE_RE = re.compile(
    r"\b(?:tPLH|tPHL|tPD|tpd|tRAC|tRC|tRAS|tRP|tCAS|tRCD|tASR|tRAH|tASC|tCAH)\b\s*[:=]\s*\d"
)
PINOUT_CLAIM_RE = re.compile(
    r"\b(?:pin(?:out)?\s*(?:#|no\.?|number)?\s*\d+|\d+\s*-?\s*pin\b|DIP-?\d+)\b",
    re.IGNORECASE,
)


def _iter_string_values(obj, path="$"):
    if isinstance(obj, dict):
        for key, value in obj.items():
            yield from _iter_string_values(value, f"{path}.{key}")
    elif isinstance(obj, list):
        for idx, value in enumerate(obj):
            yield from _iter_string_values(value, f"{path}[{idx}]")
    elif isinstance(obj, str):
        yield path, obj


def lint_data(data, source="<memory>"):
    issues = []
    if not isinstance(data, dict):
        return [f"{source}: top-level JSON value must be an object"]

    schema = data.get("schema", data.get("schema_version"))
    if schema not in (SCHEMA_V1, SCHEMA_V2):
        issues.append(
            f"{source}: schema/schema_version must be {SCHEMA_V1!r} or {SCHEMA_V2!r}, got {schema!r}"
        )

    allowed_statuses = ALLOWED_STATUSES_V2 if schema == SCHEMA_V2 else ALLOWED_STATUSES_V1
    status_vocab = data.get("status_vocab")
    if not isinstance(status_vocab, list):
        issues.append(f"{source}: status_vocab must be a list")
    elif set(status_vocab) != allowed_statuses:
        issues.append(
            f"{source}: status_vocab must be {sorted(allowed_statuses)!r}, got {sorted(status_vocab)!r}"
        )

    if data.get("kind") != "evidence-pack":
        issues.append(f"{source}: kind must be 'evidence-pack'")

    if schema == SCHEMA_V2:
        if data.get("status") != "user_accepted_provisional":
            issues.append(f"{source}: top-level status must be 'user_accepted_provisional' for v2")
        if data.get("verified") is not True:
            issues.append(f"{source}: top-level verified must be true for v2 user-accepted pack")
        if data.get("user_accepted") is not True:
            issues.append(f"{source}: top-level user_accepted must be true for v2")
    else:
        if data.get("verified") is not False:
            issues.append(f"{source}: top-level verified must be false")
        if data.get("status") != "blocked":
            issues.append(f"{source}: top-level status must be 'blocked'")

    required_fields = data.get("required_fields")
    if not isinstance(required_fields, list):
        issues.append(f"{source}: required_fields must be a list")
    elif set(required_fields) != REQUIRED_FIELDS:
        issues.append(
            f"{source}: required_fields must be {sorted(REQUIRED_FIELDS)!r}, got {sorted(required_fields)!r}"
        )

    types = data.get("types")
    if not isinstance(types, list):
        issues.append(f"{source}: types must be a list")
        types = []

    for idx, entry in enumerate(types):
        prefix = f"{source}: types[{idx}]"
        if not isinstance(entry, dict):
            issues.append(f"{prefix}: entry must be an object")
            continue
        type_id = entry.get("id", f"<index {idx}>")
        tprefix = f"{source}: type {type_id!r}"
        expected_bv = "user_accepted" if schema == SCHEMA_V2 else "blocked"
        if entry.get("b_verified_status") != expected_bv:
            issues.append(
                f"{tprefix}: b_verified_status must be {expected_bv!r}, got {entry.get('b_verified_status')!r}"
            )
        if schema != SCHEMA_V2 and entry.get("verified") is True:
            issues.append(f"{tprefix}: verified must not be true")

        fields = entry.get("fields")
        if not isinstance(fields, dict):
            issues.append(f"{tprefix}: fields must be an object")
            continue
        if set(fields.keys()) != REQUIRED_FIELDS:
            missing = sorted(REQUIRED_FIELDS - set(fields.keys()))
            extra = sorted(set(fields.keys()) - REQUIRED_FIELDS)
            if missing:
                issues.append(f"{tprefix}: missing required fields {missing!r}")
            if extra:
                issues.append(f"{tprefix}: unexpected fields {extra!r}")

        for field_name, payload in fields.items():
            fprefix = f"{tprefix}.{field_name}"
            if not isinstance(payload, dict):
                issues.append(f"{fprefix}: field payload must be an object")
                continue
            status = payload.get("status")
            if status not in allowed_statuses:
                issues.append(
                    f"{fprefix}: status must be one of {sorted(allowed_statuses)!r}, got {status!r}"
                )
            if status == "verified" or payload.get("verified") is True:
                issues.append(f"{fprefix}: verified claims are forbidden as field status")
            ps = payload.get("primary_source")
            if schema == SCHEMA_V2:
                if status == "user_accepted" and ps in (None, ""):
                    issues.append(f"{fprefix}: user_accepted field must have primary_source citation/reference object")
            else:
                if ps is not None:
                    issues.append(f"{fprefix}: primary_source must be null in blocked evidence pack")

    # Scan only string values for numeric claims; keys/ids are not scanned.
    # v1 blocked pack forbids numeric electrical/timing/pinout claims in metadata strings.
    # v2 user-accepted pack may contain citation notes; skip aggressive numeric scan.
    if schema != SCHEMA_V2:
        for path, value in _iter_string_values(data):
            if NUMERIC_CLAIM_RE.search(value):
                issues.append(f"{source}: numeric unit claim in string value at {path}: {value!r}")
            if TIMING_FIELD_VALUE_RE.search(value):
                issues.append(f"{source}: timing numeric assignment in string value at {path}: {value!r}")
            if PINOUT_CLAIM_RE.search(value):
                issues.append(f"{source}: pinout/package numeric claim in string value at {path}: {value!r}")

    # Deterministic order and dedupe.
    return sorted(dict.fromkeys(issues))


def lint_file(path):
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [f"{path}: failed to read/parse JSON: {exc}"]
    return lint_data(data, source=str(path))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Read-only lint for chip-spec B-verified evidence requirements JSON."
    )
    parser.add_argument(
        "path",
        nargs="?",
        default=str(Path(__file__).resolve().parents[1] / "chip_specs" / "evidence" / "b-verified-requirements.json"),
        help="Path to evidence requirements JSON (default: repo chip_specs/evidence/b-verified-requirements.json)",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON report")
    args = parser.parse_args(argv)

    issues = lint_file(args.path)
    report = {
        "schema": "besm6-chip-spec-evidence-lint-v1",
        "path": str(Path(args.path)),
        "ok": not issues,
        "issue_count": len(issues),
        "issues": issues,
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        if issues:
            for issue in issues:
                print(issue)
            print(f"FAIL: {len(issues)} issue(s)")
        else:
            print(f"OK: {args.path}")
    return 0 if not issues else 1


if __name__ == "__main__":
    raise SystemExit(main())
