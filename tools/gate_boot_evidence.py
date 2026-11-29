#!/usr/bin/env python3
"""Validate an evidence bundle for a gate-level BESM-6 OS boot claim.

The validator is deliberately conservative.  It checks the *shape* and the
claimed provenance of the evidence; it never computes guest work, never runs a
C#/Python service as a substitute for the gate CPU, and never raises a claim by
itself.  Every claim defaults to ``verified=false``,
``hardwareOsBootProven=false`` and ``timingStatus="unknown"``.

A C# load-time export may appear only as a source of initial bytes.  A device
bridge or software memory may appear only as an explicitly marked diagnostic
layer and is never accepted as proof of gate execution.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Mapping

SCHEMA = "besm6-gate-boot-evidence-v1"
SUPPORTED_NETLIST_FORMATS = ("besm6-gate-machine-netlist-v3",)
SOURCE_PROVENANCE = ("csharp-export", "original-tape-image", "assembler-source")
DATA_ACQUISITION = (
    "csharp-load-time-export",
    "original-tape-read",
    "operator-recorded",
)
TIMING_STATUSES = ("unknown", "estimated", "verified")
MEDIA_KINDS = ("Disk", "Drum", "Tape")

_GATE_RUNNER = "gate-cpu"
_GUEST_HANDLER = "guest-os-handler"
_EXTERNAL_ORACLE = "external-csharp-oracle"
_BOOT_ENTRY = 1032
_MEMORY_WORDS = 32768
_HASH_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_MISSING = object()

# Tokens that identify a host executor when they appear in a proof-carrying
# field.  The same tokens are legal in an *oracle* field (for example
# task.output.reference="external-csharp-oracle"), hence the whitelist is
# applied only to the execution paths below.
_HOST_TOKENS = (
    "python", "csharp", "c#", "host", "service", "bridge", "software",
    "interpreter", "native-isa", "emulat",
)

ERROR_CODES = {
    "SCHEMA_UNSUPPORTED": "Bundle schema is not the supported evidence schema.",
    "MISSING_FIELD": "A required evidence field is absent.",
    "WRONG_TYPE": "A required evidence field has the wrong JSON type.",
    "BAD_SHA256": "A hash field is not a 64-digit hexadecimal SHA-256.",
    "BAD_VALUE": "A field value is outside its declared domain.",
    "CLAIM_WITHOUT_EVIDENCE": "A true claim has no matching required evidence.",
    "HOST_SUBSTITUTION": "Guest work was assigned to a Python/C#/host executor.",
    "TAPE_PREFIX_ONLY": "Arbitrary tape-prefix execution was offered as boot proof.",
    "DIAGNOSTIC_AS_PROOF": "A diagnostic device/software layer was used as gate proof.",
    "CHECKPOINT_MISMATCH": "Reproduced checkpoints do not all match the reference.",
    "TIMING_UNPROVEN": "timingStatus=verified without primary datasheet evidence.",
}

# Evidence flags that must be literally true before ``verified=true`` can be
# accepted.  Field whitelists (runner, handler, hashes, route) are checked as
# separate rules; these are the explicit yes/no gates.
EVIDENCE_FLAGS = (
    "execution.coldStart.performed",
    "execution.extracodeHandoff.performed",
    "boot.monsys.reproduced",
    "task.executed",
    "task.completed",
    "task.output.verified",
    "task.mediaAfter.verified",
    "task.mediaAfter.matchesExpected",
    "task.healthAfter.working",
)

RULES: tuple[dict[str, Any], ...] = (
    {"path": "netlist.format", "type": "enum", "allowed": SUPPORTED_NETLIST_FORMATS},
    {"path": "netlist.schema", "type": "enum", "allowed": SUPPORTED_NETLIST_FORMATS},
    {"path": "netlist.exported.binary.sha256", "type": "hash"},
    {"path": "netlist.exported.manifest.sha256", "type": "hash"},
    {"path": "sourceImage.sha256", "type": "hash"},
    {"path": "sourceImage.provenance", "type": "enum", "allowed": SOURCE_PROVENANCE},
    {"path": "sourceImage.role", "type": "enum", "allowed": ("source-only",)},
    {"path": "initial.registers", "type": "registers"},
    {"path": "initial.memory.sha256", "type": "hash"},
    {"path": "initial.memory.words", "type": "int", "equals": _MEMORY_WORDS},
    {"path": "initial.memory.format", "type": "enum", "allowed": ("word48-be6",)},
    {"path": "initial.media", "type": "mediaList"},
    {"path": "initial.dataAcquisition", "type": "enum", "allowed": DATA_ACQUISITION},
    {"path": "execution.runner", "type": "enum", "allowed": (_GATE_RUNNER,)},
    {"path": "execution.guestExecutor", "type": "enum", "allowed": (_GUEST_HANDLER,)},
    {"path": "execution.hostSubstitution", "type": "bool"},
    {"path": "execution.coldStart.performed", "type": "bool"},
    {"path": "execution.coldStart.entryAddress", "type": "int", "equals": _BOOT_ENTRY},
    {"path": "execution.extracodeHandoff.performed", "type": "bool"},
    {"path": "execution.extracodeHandoff.handler", "type": "enum", "allowed": (_GUEST_HANDLER,)},
    {"path": "execution.extracodeHandoff.vectors", "type": "stringList"},
    {"path": "boot.tapePrefixOnly", "type": "bool"},
    {"path": "boot.bootRoute", "type": "enum", "allowed": ("cold-start-fixture",)},
    {"path": "boot.monsys.reproduced", "type": "bool"},
    {"path": "boot.monsys.checkpointCount", "type": "int", "min": 1},
    {"path": "boot.monsys.checkpointsMatched", "type": "int", "min": 0},
    {"path": "boot.monsys.checkpointSha256", "type": "hash"},
    {"path": "boot.monsys.reference", "type": "enum", "allowed": (_EXTERNAL_ORACLE,)},
    {"path": "task.name", "type": "enum", "allowed": ("Dhrystone",)},
    {"path": "task.executed", "type": "bool"},
    {"path": "task.executedBy", "type": "enum", "allowed": (_GATE_RUNNER,)},
    {"path": "task.completed", "type": "bool"},
    {"path": "task.output.sha256", "type": "hash"},
    {"path": "task.output.verified", "type": "bool"},
    {"path": "task.output.reference", "type": "enum", "allowed": (_EXTERNAL_ORACLE,)},
    {"path": "task.mediaAfter.sha256", "type": "hash"},
    {"path": "task.mediaAfter.verified", "type": "bool"},
    {"path": "task.mediaAfter.matchesExpected", "type": "bool"},
    {"path": "task.mediaAfter.media", "type": "mediaList"},
    {"path": "task.healthAfter.working", "type": "bool"},
    {"path": "task.healthAfter.check", "type": "nonemptyString"},
    {"path": "verified", "type": "bool"},
    {"path": "hardwareOsBootProven", "type": "bool"},
    {"path": "timingStatus", "type": "enum", "allowed": TIMING_STATUSES},
)


@dataclass(frozen=True)
class Issue:
    """A single machine-readable validation finding."""

    code: str
    path: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "path": self.path, "message": self.message}


@dataclass(frozen=True)
class ValidationResult:
    """Outcome of a bundle check.  Claims are never inferred from absence."""

    status: str
    ok: bool
    verified: bool
    hardwareOsBootProven: bool
    timingStatus: str
    evidenceComplete: bool
    errors: tuple[Issue, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "ok": self.ok,
            "verified": self.verified,
            "hardwareOsBootProven": self.hardwareOsBootProven,
            "timingStatus": self.timingStatus,
            "evidenceComplete": self.evidenceComplete,
            "errors": [issue.as_dict() for issue in self.errors],
        }


def default_bundle() -> dict[str, Any]:
    """Minimal skeleton: no evidence and all claims at conservative defaults."""

    return {
        "schema": SCHEMA,
        "verified": False,
        "hardwareOsBootProven": False,
        "timingStatus": "unknown",
    }


def contract() -> dict[str, Any]:
    """JSON-schema-like description of the accepted bundle (no dependency)."""

    return {
        "schema": SCHEMA,
        "type": "object",
        "defaults": {
            "verified": False,
            "hardwareOsBootProven": False,
            "timingStatus": "unknown",
        },
        "supportedNetlistFormats": list(SUPPORTED_NETLIST_FORMATS),
        "supportedValues": {
            "sourceImage.provenance": list(SOURCE_PROVENANCE),
            "sourceImage.role": ["source-only"],
            "initial.dataAcquisition": list(DATA_ACQUISITION),
            "execution.runner": [_GATE_RUNNER],
            "execution.guestExecutor": [_GUEST_HANDLER],
            "execution.extracodeHandoff.handler": [_GUEST_HANDLER],
            "boot.bootRoute": ["cold-start-fixture"],
            "boot.monsys.reference": [_EXTERNAL_ORACLE],
            "task.executedBy": [_GATE_RUNNER],
            "task.output.reference": [_EXTERNAL_ORACLE],
            "timingStatus": list(TIMING_STATUSES),
        },
        "requiredRules": [dict(rule) for rule in RULES],
        "evidenceFlags": list(EVIDENCE_FLAGS),
        "optionalSections": {
            "execution.diagnosticLayers": (
                "May list GateDeviceBridge/GateSoftwareMemory only with "
                "role='diagnostic-only' and usedForProof=false."
            ),
            "timingEvidence": (
                "Required only when timingStatus='verified'; must contain "
                "primaryDatasheetsVerified=true and closed=true."
            ),
        },
        "errorCodes": dict(ERROR_CODES),
    }


def sha256_file(path: str | Path, *, chunk_size: int = 1 << 20) -> str:
    """Helper for bundle producers; hashing a file is not validation of it."""

    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _get(data: Any, path: str) -> Any:
    current = data
    for part in path.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return _MISSING
        current = current[part]
    return current


def _is_bool(value: Any) -> bool:
    return type(value) is bool


def _is_int(value: Any) -> bool:
    return type(value) is int


class _Collector:
    def __init__(self) -> None:
        self.errors: list[Issue] = []

    def add(self, code: str, path: str, message: str) -> None:
        self.errors.append(Issue(code=code, path=path, message=message))

    def check_hash(self, value: Any, path: str) -> None:
        if not isinstance(value, str) or not _HASH_RE.fullmatch(value):
            self.add("BAD_SHA256", path, "expected 64 hex digits of SHA-256")

    def check_int(self, value: Any, path: str, rule: Mapping[str, Any]) -> None:
        if not _is_int(value):
            self.add("WRONG_TYPE", path, "expected an integer")
            return
        if "equals" in rule and value != rule["equals"]:
            self.add("BAD_VALUE", path, f"expected {rule['equals']}, got {value}")
        if "min" in rule and value < rule["min"]:
            self.add("BAD_VALUE", path, f"expected >= {rule['min']}, got {value}")
        if "max" in rule and value > rule["max"]:
            self.add("BAD_VALUE", path, f"expected <= {rule['max']}, got {value}")

    def check_registers(self, value: Any, path: str) -> None:
        if not isinstance(value, Mapping):
            self.add("WRONG_TYPE", path, "expected an object")
            return
        widths = {"a": 48, "y": 48, "k": 15, "c": 15, "r": 6}
        for name, width in widths.items():
            field_path = f"{path}.{name}"
            if name not in value:
                self.add("MISSING_FIELD", field_path, "register value is absent")
            else:
                self.check_int(value[name], field_path, {"max": (1 << width) - 1, "min": 0})
        for name in ("h", "applyC"):
            field_path = f"{path}.{name}"
            if name not in value:
                self.add("MISSING_FIELD", field_path, "register value is absent")
            elif not _is_bool(value[name]):
                self.add("WRONG_TYPE", field_path, "expected a boolean")
        m = value.get("m", _MISSING)
        if m is _MISSING:
            self.add("MISSING_FIELD", f"{path}.m", "M register bank is absent")
        elif not isinstance(m, list):
            self.add("WRONG_TYPE", f"{path}.m", "expected a list of 16 integers")
        else:
            if len(m) != 16:
                self.add("BAD_VALUE", f"{path}.m", f"expected 16 words, got {len(m)}")
            for index, word in enumerate(m):
                self.check_int(word, f"{path}.m[{index}]", {"min": 0, "max": (1 << 15) - 1})
            if m and m[0] == 0:
                return
            self.add("BAD_VALUE", f"{path}.m[0]", "M0 must be a wired zero")

    def check_media(self, value: Any, path: str) -> None:
        if not isinstance(value, list) or not value:
            self.add("WRONG_TYPE", path, "expected a non-empty list of media descriptions")
            return
        seen: set[tuple[str, int]] = set()
        for index, item in enumerate(value):
            item_path = f"{path}[{index}]"
            if not isinstance(item, Mapping):
                self.add("WRONG_TYPE", item_path, "expected an object")
                continue
            kind = item.get("kind")
            if kind not in MEDIA_KINDS:
                self.add("BAD_VALUE", f"{item_path}.kind", f"expected one of {MEDIA_KINDS}")
            unit = item.get("unit")
            if not _is_int(unit) or unit < 0:
                self.add("BAD_VALUE", f"{item_path}.unit", "expected a non-negative integer")
            self.check_hash(item.get("sha256"), f"{item_path}.sha256")
            key = (kind, unit)
            if key in seen:
                self.add("BAD_VALUE", item_path, "duplicate media kind/unit")
            seen.add(key)

    def check_string_list(self, value: Any, path: str) -> None:
        if not isinstance(value, list) or not value:
            self.add("WRONG_TYPE", path, "expected a non-empty list of strings")
            return
        for index, item in enumerate(value):
            if not isinstance(item, str) or not item.strip():
                self.add("WRONG_TYPE", f"{path}[{index}]", "expected a non-empty string")

    def check_rule(self, bundle: Any, rule: Mapping[str, Any]) -> None:
        path = rule["path"]
        value = _get(bundle, path)
        if value is _MISSING:
            self.add("MISSING_FIELD", path, "required evidence field is absent")
            return
        kind = rule["type"]
        if kind == "hash":
            self.check_hash(value, path)
        elif kind == "bool":
            if not _is_bool(value):
                self.add("WRONG_TYPE", path, "expected a boolean")
        elif kind == "int":
            self.check_int(value, path, rule)
        elif kind in ("enum", "nonemptyString"):
            if not isinstance(value, str) or not value:
                self.add("WRONG_TYPE", path, "expected a non-empty string")
            elif kind == "enum" and value not in rule["allowed"]:
                self.add("BAD_VALUE", path, f"expected one of {list(rule['allowed'])}")
        elif kind == "registers":
            self.check_registers(value, path)
        elif kind == "mediaList":
            self.check_media(value, path)
        elif kind == "stringList":
            self.check_string_list(value, path)
        else:  # pragma: no cover - guarded by the static rule table
            raise AssertionError(f"unknown rule type {kind}")


def _looks_like_host(value: Any) -> bool:
    return isinstance(value, str) and any(
        token in value.lower() for token in _HOST_TOKENS
    )


def _check_execution(bundle: Any, collector: _Collector) -> None:
    for path in (
        "execution.runner",
        "execution.guestExecutor",
        "execution.extracodeHandoff.handler",
        "task.executedBy",
        "sourceImage.role",
    ):
        value = _get(bundle, path)
        if value is not _MISSING and _looks_like_host(value):
            collector.add(
                "HOST_SUBSTITUTION", path,
                f"host executor {value!r} cannot prove gate-level guest work",
            )

    for path in ("execution.hostSubstitution", "task.hostSubstituted"):
        value = _get(bundle, path)
        if value is True:
            collector.add("HOST_SUBSTITUTION", path, "host substitution is explicitly declared")

    layers = _get(bundle, "execution.diagnosticLayers")
    if layers is _MISSING:
        layers = []
    if not isinstance(layers, list):
        collector.add("WRONG_TYPE", "execution.diagnosticLayers", "expected a list")
        layers = []
    proof_paths = {
        "execution.runner": _get(bundle, "execution.runner"),
        "execution.guestExecutor": _get(bundle, "execution.guestExecutor"),
        "execution.extracodeHandoff.handler": _get(bundle, "execution.extracodeHandoff.handler"),
        "task.executedBy": _get(bundle, "task.executedBy"),
    }
    for index, layer in enumerate(layers):
        layer_path = f"execution.diagnosticLayers[{index}]"
        if not isinstance(layer, Mapping):
            collector.add("WRONG_TYPE", layer_path, "expected an object")
            continue
        name = layer.get("name")
        if not isinstance(name, str) or not name:
            collector.add("BAD_VALUE", f"{layer_path}.name", "expected a non-empty string")
            name = ""
        if layer.get("role") != "diagnostic-only":
            collector.add(
                "DIAGNOSTIC_AS_PROOF", f"{layer_path}.role",
                "device/software layers must be marked diagnostic-only",
            )
        if layer.get("usedForProof") is not False:
            collector.add(
                "DIAGNOSTIC_AS_PROOF", f"{layer_path}.usedForProof",
                "device/software layers must set usedForProof=false",
            )
        if name and any(name == value for value in proof_paths.values()):
            collector.add(
                "DIAGNOSTIC_AS_PROOF", layer_path,
                f"{name} cannot occupy a gate-proof execution field",
            )

    vectors = _get(bundle, "execution.extracodeHandoff.vectors")
    if isinstance(vectors, list):
        for index, vector in enumerate(vectors):
            if _looks_like_host(vector):
                collector.add(
                    "HOST_SUBSTITUTION",
                    f"execution.extracodeHandoff.vectors[{index}]",
                    "extracode vector must be delivered to the guest handler",
                )


def _check_boot(bundle: Any, collector: _Collector) -> None:
    tape_only = _get(bundle, "boot.tapePrefixOnly")
    route = _get(bundle, "boot.bootRoute")
    if tape_only is True or route == "tape-prefix":
        collector.add(
            "TAPE_PREFIX_ONLY", "boot",
            "arbitrary tape-prefix execution is not an OS boot proof",
        )
    count = _get(bundle, "boot.monsys.checkpointCount")
    matched = _get(bundle, "boot.monsys.checkpointsMatched")
    if _is_int(count) and _is_int(matched) and count > 0 and matched != count:
        collector.add(
            "CHECKPOINT_MISMATCH", "boot.monsys.checkpointsMatched",
            f"matched {matched} of {count} checkpoints",
        )


def _check_timing(bundle: Any, collector: _Collector) -> None:
    status = _get(bundle, "timingStatus")
    if status != "verified":
        return
    evidence = _get(bundle, "timingEvidence")
    if not isinstance(evidence, Mapping):
        collector.add(
            "TIMING_UNPROVEN", "timingEvidence",
            "timingStatus=verified needs an explicit timingEvidence object",
        )
        return
    for field in ("primaryDatasheetsVerified", "closed"):
        if evidence.get(field) is not True:
            collector.add(
                "TIMING_UNPROVEN", f"timingEvidence.{field}",
                "primary datasheets and timing closure must both be true",
            )


def validate_bundle(bundle: Any) -> ValidationResult:
    """Validate a bundle mapping without mutating or executing anything."""

    collector = _Collector()
    if not isinstance(bundle, Mapping):
        collector.add("WRONG_TYPE", "$", "bundle must be a JSON object")
        snapshot: dict[str, Any] = default_bundle()
    else:
        snapshot = deepcopy(dict(bundle))

    if isinstance(bundle, Mapping):
        schema = bundle.get("schema")
        if schema != SCHEMA:
            collector.add("SCHEMA_UNSUPPORTED", "schema", f"expected {SCHEMA}")
        for rule in RULES:
            collector.check_rule(bundle, rule)
        _check_execution(bundle, collector)
        _check_boot(bundle, collector)
        _check_timing(bundle, collector)

        flag_values = {path: _get(bundle, path) for path in EVIDENCE_FLAGS}
        flags_ok = all(value is True for value in flag_values.values())
        claim_verified = bundle.get("verified") is True
        claim_hardware = bundle.get("hardwareOsBootProven") is True

        if claim_verified and not flags_ok:
            for path, value in flag_values.items():
                if value is not True:
                    collector.add(
                        "CLAIM_WITHOUT_EVIDENCE", path,
                        "verified=true requires this evidence flag to be true",
                    )
        if claim_verified and collector.errors:
            collector.add(
                "CLAIM_WITHOUT_EVIDENCE", "verified",
                "verified=true requires a complete, error-free bundle",
            )
        if claim_hardware and (not claim_verified or not flags_ok or collector.errors):
            collector.add(
                "CLAIM_WITHOUT_EVIDENCE", "hardwareOsBootProven",
                "hardwareOsBootProven=true requires a verified gate boot bundle",
            )

        timing_status = bundle.get("timingStatus")
        if timing_status not in TIMING_STATUSES:
            timing_status = "unknown"
        verified = bool(
            claim_verified and flags_ok and not collector.errors
        )
        hardware = bool(claim_hardware and verified and not collector.errors)
    else:
        flags_ok = False
        timing_status = "unknown"
        verified = False
        hardware = False

    # Conservative defaults are reported even when the input omits the fields.
    verified = verified and snapshot.get("verified") is True
    hardware = hardware and snapshot.get("hardwareOsBootProven") is True
    errors = tuple(collector.errors)
    ok = not errors
    if errors:
        status = "rejected"
    elif verified:
        status = "verified"
    else:
        status = "executed-not-verified"
    return ValidationResult(
        status=status,
        ok=ok,
        verified=verified,
        hardwareOsBootProven=hardware,
        timingStatus=timing_status,
        evidenceComplete=flags_ok and ok,
        errors=errors,
    )


def validate_file(path: str | Path) -> ValidationResult:
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    return validate_bundle(data)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", nargs="?", type=Path, help="evidence bundle JSON")
    parser.add_argument("--contract", action="store_true", help="print the JSON contract")
    parser.add_argument("--defaults", action="store_true", help="print the conservative skeleton")
    parser.add_argument("--require-verified", action="store_true",
                        help="exit non-zero unless a fully evidenced verified bundle is supplied")
    args = parser.parse_args(argv)

    if args.contract:
        print(json.dumps(contract(), ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    if args.defaults:
        print(json.dumps(default_bundle(), ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    if args.bundle is None:
        parser.error("a bundle path is required unless --contract/--defaults is used")

    try:
        result = validate_file(args.bundle)
    except (OSError, ValueError) as error:
        print(json.dumps(
            {"status": "rejected", "error": f"{type(error).__name__}: {error}"},
            ensure_ascii=False,
        ))
        return 2
    print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2, sort_keys=True))
    if result.status == "rejected":
        return 2
    if args.require_verified and not result.verified:
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
