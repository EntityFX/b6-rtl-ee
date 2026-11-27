"""Opt-in installation of source-backed guest words into the physical bridge.

This module is a *data consumer*: the caller passes an already parsed handler
map dict.  It never reads files, never imports a map-producing module and never
executes guest code.  It has no second word array; every write goes through
:meth:`PhysicalMemoryBridge.replace_physical_from_host`.

The final MONSYS map (:class:`SCHEMA`) is deliberately not installable: it has
``installable=false`` and ``control_bits=absent-in-functional-memory-do-not-invent``.
Both :meth:`GuestImage.install` and :meth:`GuestImage.verify` refuse it before
touching the bridge; no PKL/PKP is inferred from a functional 48-bit dump.
Synthetic control bits are accepted only in an explicitly marked ``test_only``
fixture with ``control_policy="test-only-declared"`` and are never reported as
guest evidence.

Source contract: ``../besm6.net/src/Besm6.Architecture/Memory/MemoryWord50.cs:7-45``
and ``Besm6.Processor/Memory/PageAssignment.cs:143-154`` (supervisor instruction
resolution is direct).  ``hardwareOsBootProven`` stays false and electrical
timing stays unknown.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from memory_block import MASK15, PAGE_WORDS  # noqa: E402
from memory_control_policy import MASK48, Word50Policy  # noqa: E402
from physical_memory_bridge import (  # noqa: E402
    ControlBitsAbsent, MemoryProtectionFault,
)

SCHEMA = "besm6-monsys-guest-handler-map-v1"
PROFILE = "w2-guest-image"
TIMING_STATUS = "unknown"
ABSENT_CONTROL = "absent-in-functional-memory-do-not-invent"
TEST_ONLY_CONTROL = "test-only-declared"
SOURCE_RAW50_CONTROL = "source-declared-raw50"
HEX_DIGITS = frozenset("0123456789abcdef")
PANEL_REGISTERS = frozenset(range(1, 8))
KNOWN_VECTORS = frozenset((0x140, 0x141, 0x170, 0x171)) | frozenset(
    0x140 + opcode for opcode in range(0x28, 0x40))

SUPPORTED = (
    "schema_checked_preflight_before_write",
    "identical_vector_entry_words_sha256_dedupe",
    "explicit_refusal_when_installable_false_or_control_absent",
    "control_bits_only_from_declared_policy_or_source_raw50",
    "payload_sha256_word48_be6_and_separate_control_sha256",
    "supervisor_direct_physical_identity_for_handler_vectors",
    "trusted_install_through_replace_physical_from_host",
    "read_only_verify_with_diffs",
)

UNMODELLED = (
    "guest instruction execution",
    "host-free OS boot and device routes",
    "deriving control bits from a functional 48-bit dump",
    "RAS/CAS, refresh, arbitration, gate delays and pinout",
)


class GuestImageError(RuntimeError):
    """Base class for a guest map the installer must refuse."""


class GuestMapSchemaError(GuestImageError):
    """The map does not satisfy the frozen schema or vector contract."""


class GuestMapBlocked(GuestImageError):
    """Top-level gates forbid installation (status/installable/control)."""

    def __init__(self, reasons, *, vector=None):
        self.reasons = tuple(reasons)
        self.vector = vector
        super().__init__("guest map refuses installation: " + "; ".join(reasons))


class GuestVectorConflict(GuestImageError):
    """One vector carries different data in two deduplicated records."""

    def __init__(self, vector, keys):
        self.vector = vector
        self.keys = tuple(keys)
        super().__init__(f"conflicting data for vector 0x{vector:03X}")


class GuestSha256Mismatch(GuestImageError):
    """Declared payload digest differs from the canonical word48-be6 digest."""


class GuestControlMismatch(GuestImageError):
    """Declared source raw50 control does not equal the re-formed control."""


class GuestMappingConflict(GuestImageError):
    """Direct supervisor fetch and trusted host write would use different cells."""


class GuestAddressRefused(GuestImageError):
    """An entry/word address is outside the admissible handler space."""


@dataclass(frozen=True)
class WordSpec:
    data: int
    hex48: str
    invert_left: bool | None
    invert_right: bool | None
    control_source: str

    @property
    def control_present(self):
        return self.invert_left is not None and self.invert_right is not None


@dataclass(frozen=True)
class CanonicalVector:
    vector: int
    entry: int
    hex_words: tuple[str, ...]
    sha256: str
    opcodes: tuple[int, ...]
    return_values: tuple[int, ...]
    role_unverified: bool
    evidence: object
    dedupe_count: int
    records: tuple[dict, ...]


@dataclass(frozen=True)
class PlannedWord:
    address: int
    physical: int
    data: int
    raw: int
    invert_left: bool
    invert_right: bool
    vector: int
    control_source: str


@dataclass(frozen=True)
class Plan:
    words: tuple[PlannedWord, ...]
    vectors: tuple[dict, ...]
    dedupe: dict
    metadata: dict
    guest_evidence: bool
    test_only: bool


def _normalize_hex48(value, where):
    if isinstance(value, str):
        text = value.strip().lower()
        if text.startswith("0x"):
            text = text[2:]
        if len(text) != 12 or any(char not in HEX_DIGITS for char in text):
            raise GuestMapSchemaError(f"{where}: expected 48-bit hex word")
        return f"{int(text, 16):012x}"
    if type(value) is int:
        if not 0 <= value <= MASK48:
            raise GuestMapSchemaError(f"{where}: integer word exceeds 48 bits")
        return f"{value:012x}"
    raise GuestMapSchemaError(f"{where}: word must be hex48 string or int")


def _parse_word(word, where):
    """Normalise a word without ever inventing control bits."""
    if isinstance(word, (str, int)) and not isinstance(word, bool):
        hex48 = _normalize_hex48(word, where)
        return WordSpec(int(hex48, 16), hex48, None, None, "absent")
    if not isinstance(word, dict):
        raise GuestMapSchemaError(f"{where}: word must be hex48 or an object")
    if "raw50" in word:
        raw = word["raw50"]
        Word50Policy.validate_raw(raw)
        data = raw & MASK48
        hex48 = f"{data:012x}"
        if word.get("control") != SOURCE_RAW50_CONTROL:
            return WordSpec(data, hex48, None, None, "absent")
        # A raw50 dump already carries its control bits.  Extracting the
        # inversion flags from those same bits would be circular; the policy
        # must be declared separately by the source.
        invert_left = word.get("invert_left")
        invert_right = word.get("invert_right")
        if type(invert_left) is not bool or type(invert_right) is not bool:
            raise GuestMapSchemaError(
                f"{where}: source-declared-raw50 requires explicit inversion")
        control_policy = word.get("control_policy")
        if control_policy not in (None, SOURCE_RAW50_CONTROL, TEST_ONLY_CONTROL):
            raise GuestMapSchemaError(
                f"{where}: unknown control_policy {control_policy!r}")
        if Word50Policy.form(data, invert_left, invert_right) != raw:
            raise GuestControlMismatch(
                f"{where}: raw50 control does not match declared inversion")
        return WordSpec(data, hex48, invert_left, invert_right,
                        control_policy or SOURCE_RAW50_CONTROL)
    if "functional48" in word and "data" not in word:
        word = dict(word, data=word["functional48"])
    if "data" in word:
        data = int(_normalize_hex48(word["data"], where), 16)
        invert_left = word.get("invert_left")
        invert_right = word.get("invert_right")
        if type(invert_left) is bool and type(invert_right) is bool:
            Word50Policy.form(data, invert_left, invert_right)
            source = word.get("control_policy")
            if source not in (None, TEST_ONLY_CONTROL):
                raise GuestMapSchemaError(
                    f"{where}: unknown control_policy {source!r}")
            return WordSpec(data, f"{data:012x}", invert_left, invert_right,
                            source or "declared")
        return WordSpec(data, f"{data:012x}", None, None, "absent")
    raise GuestMapSchemaError(f"{where}: word has no 48-bit payload")


def _vector_of_opcode(opcode):
    if type(opcode) is not int:
        return None
    if 0x28 <= opcode <= 0x3F:
        return 0x140 + opcode
    if opcode == 0x80:
        return 0x170
    if opcode == 0x88:
        return 0x171
    return None


def _payload_sha(data_words):
    return sha256(b"".join(data.to_bytes(6, "big")
                           for data in data_words)).hexdigest()


def _control_sha(specs):
    return sha256(b"".join(bytes((int(spec.invert_left),
                                  int(spec.invert_right))) for spec in specs
                           if spec.control_present)).hexdigest()


def _canonicalize(handler_map):
    if not isinstance(handler_map, dict):
        raise GuestMapSchemaError("handler_map must be a dict")
    if handler_map.get("schema") != SCHEMA:
        raise GuestMapSchemaError(f"unsupported schema {handler_map.get('schema')!r}")
    if handler_map.get("status") not in ("extracted", "blocked"):
        raise GuestMapSchemaError("status must be extracted or blocked")
    sources = handler_map.get("sources")
    if not isinstance(sources, (list, tuple)) or not sources:
        raise GuestMapSchemaError("sources must be a non-empty list")
    records = handler_map.get("vectors")
    if not isinstance(records, (list, tuple)) or not records:
        raise GuestMapSchemaError("vectors must be a non-empty list")

    groups = {}
    seen_vector = {}
    for index, record in enumerate(records):
        where = f"vectors[{index}]"
        if not isinstance(record, dict):
            raise GuestMapSchemaError(f"{where}: vector must be an object")
        vector = record.get("vector")
        if type(vector) is not int or not 0 < vector <= MASK15:
            raise GuestMapSchemaError(f"{where}: vector must fit 15 bits, nonzero")
        entry = record.get("entry", vector)
        if type(entry) is not int or not 0 < entry <= MASK15:
            raise GuestMapSchemaError(f"{where}: entry must fit 15 bits, nonzero")
        words = record.get("words")
        if not isinstance(words, (list, tuple)) or not words:
            raise GuestMapSchemaError(f"{where}: words must be a non-empty list")
        hex_words = tuple(
            _parse_word(word, f"{where}.words[{word_index}]").hex48
            for word_index, word in enumerate(words))
        digest = record.get("sha256")
        if not isinstance(digest, str) or len(digest) != 64 or any(
                char not in HEX_DIGITS for char in digest.lower()):
            raise GuestMapSchemaError(f"{where}: sha256 must be 64 hex digits")
        key = (vector, entry, hex_words, digest.lower())
        if vector in seen_vector and seen_vector[vector] != key:
            raise GuestVectorConflict(vector, (seen_vector[vector], key))
        seen_vector[vector] = key
        groups.setdefault(key, []).append(record)

    canonical = []
    for key, items in groups.items():
        vector, entry, hex_words, digest = key
        first = items[0]
        opcodes = tuple(sorted({item["opcode"] for item in items
                                if type(item.get("opcode")) is int}))
        returns = tuple(sorted({item["return_ij"] for item in items
                                if type(item.get("return_ij")) is int}))
        evidence = first.get("evidence")
        if evidence is None or evidence == [] or evidence == {}:
            raise GuestMapSchemaError(
                f"vector 0x{vector:03X}: evidence must be non-empty")
        canonical.append(CanonicalVector(
            vector=vector, entry=entry, hex_words=hex_words, sha256=digest,
            opcodes=opcodes, return_values=returns,
            role_unverified=any(item.get("role_unverified") is True
                                for item in items),
            evidence=evidence, dedupe_count=len(items) - 1,
            records=tuple(items)))
    return canonical


def _dedupe_summary(canonical):
    return {
        "vectors": len(canonical),
        "duplicates_removed": sum(vector.dedupe_count for vector in canonical),
        "opcode_aliases": {
            f"0x{vector.vector:03X}": list(vector.opcodes)
            for vector in canonical if vector.opcodes},
        "ambiguous_return_ij": [
            f"0x{vector.vector:03X}" for vector in canonical
            if len(vector.return_values) > 1],
        "role_unverified": [
            f"0x{vector.vector:03X}" for vector in canonical
            if vector.role_unverified],
    }


def _gate(handler_map, canonical):
    reasons = []
    status = handler_map.get("status")
    if status == "blocked":
        reasons.append("status=blocked")
    installable = handler_map.get("installable")
    if type(installable) is not bool:
        raise GuestMapSchemaError("installable must be a bool")
    if not installable:
        reasons.append("installable=false")

    control_bits = handler_map.get("control_bits")
    if not isinstance(control_bits, str) or not control_bits:
        raise GuestMapSchemaError("control_bits must be a declared string")
    test_only = handler_map.get("test_only") is True
    if control_bits == TEST_ONLY_CONTROL and not test_only:
        raise GuestMapSchemaError("test-only control requires test_only=true")
    if test_only and control_bits != TEST_ONLY_CONTROL:
        raise GuestMapSchemaError("test_only=true requires test-only control policy")
    if control_bits == ABSENT_CONTROL:
        reasons.append(f"control_bits={ABSENT_CONTROL}")

    verified = handler_map.get("verified")
    if type(verified) is not bool:
        raise GuestMapSchemaError("verified must be a bool")
    coverage = handler_map.get("coverage")
    if not isinstance(coverage, str) or not coverage:
        raise GuestMapSchemaError("coverage must be a string")
    # A test-only fixture may carry declared synthetic control and is never
    # evidence; evidence flags gate only production maps.
    if not test_only:
        if not verified:
            reasons.append("verified=false")
        if coverage == "partial":
            reasons.append("coverage=partial")

    absent = []
    for vector in canonical:
        specs = tuple(_parse_word(word, "words")
                      for word in vector.records[0]["words"])
        if any(not spec.control_present for spec in specs):
            absent.append(f"0x{vector.vector:03X}")
    if absent:
        reasons.append("control bits absent for vectors " + ",".join(absent))
    if not reasons:
        return

    cause = None
    if control_bits == ABSENT_CONTROL or absent:
        cause = ControlBitsAbsent(
            "functional 48-bit words have no declared control bits")
    error = GuestMapBlocked(reasons)
    if cause is not None:
        raise error from cause
    raise error


def _metadata(handler_map):
    return {
        "status": handler_map.get("status"),
        "coverage": handler_map.get("coverage"),
        "verified": handler_map.get("verified"),
        "installable": handler_map.get("installable"),
        "control_bits": handler_map.get("control_bits"),
        "extraction_boundary": handler_map.get("extraction_boundary"),
        "encoded_words_source": handler_map.get("encoded_words_source"),
    }


class GuestImage:
    """Preflight, install and verify guest words without a shadow array."""

    def inspect(self, handler_map):
        """Pure dedupe/refusal inspection; no bridge and no mutation."""
        canonical = _canonicalize(handler_map)
        summary = _dedupe_summary(canonical)
        summary.update(_metadata(handler_map))
        try:
            _gate(handler_map, canonical)
            summary["refusal"] = None
        except GuestMapBlocked as error:
            summary["refusal"] = {
                "error": type(error).__name__,
                "reasons": list(error.reasons),
                "cause": (type(error.__cause__).__name__
                          if error.__cause__ is not None else None),
            }
        return summary

    def preflight(self, bridge, handler_map) -> Plan:
        """Validate everything before a single bridge mutation."""
        canonical = _canonicalize(handler_map)
        dedupe = _dedupe_summary(canonical)
        _gate(handler_map, canonical)
        metadata = _metadata(handler_map)
        test_only = handler_map.get("test_only") is True
        guest_evidence = (not test_only
                          and metadata["control_bits"] != ABSENT_CONTROL
                          and metadata["verified"] is True)

        planned = []
        vector_reports = []
        address_owner = {}
        covered = set()
        for vector in canonical:
            for opcode in vector.opcodes:
                if _vector_of_opcode(opcode) != vector.vector:
                    raise GuestMapSchemaError(
                        f"vector 0x{vector.vector:03X}: opcode {opcode:#x} "
                        "derives a different vector")
            if not vector.opcodes and vector.vector not in KNOWN_VECTORS:
                raise GuestMapSchemaError(
                    f"vector 0x{vector.vector:03X} has no source-backed entry")
            return_ij = None
            if len(vector.return_values) == 1:
                return_ij = vector.return_values[0]
                if return_ij not in (2, 3):
                    raise GuestMapSchemaError("return_ij must be 2 or 3")
                expected = 2 if vector.opcodes else 3
                if return_ij != expected:
                    raise GuestMapSchemaError(
                        f"vector 0x{vector.vector:03X}: return_ij {return_ij} "
                        f"conflicts with expected {expected}")
            specs = tuple(_parse_word(word, f"0x{vector.vector:03X}.words")
                          for word in vector.records[0]["words"])
            absent = [f"0x{vector.vector:03X}" for spec in specs
                      if not spec.control_present]
            if absent:
                raise ControlBitsAbsent(
                    f"control bits absent for vectors {','.join(absent)}")
            digest = _payload_sha([spec.data for spec in specs])
            if digest != vector.sha256:
                raise GuestSha256Mismatch(
                    f"vector 0x{vector.vector:03X}: expected "
                    f"{vector.sha256}, computed {digest}")
            control_digest = _control_sha(specs)
            for offset, spec in enumerate(specs):
                address = vector.entry + offset
                if address <= 0 or address > MASK15 or address in PANEL_REGISTERS:
                    raise GuestAddressRefused(
                        f"vector 0x{vector.vector:03X}: address {address:#x}")
                if address in address_owner:
                    raise GuestAddressRefused(
                        f"address {address:#x} owned by both "
                        f"0x{address_owner[address]:03X} and "
                        f"0x{vector.vector:03X}")
                address_owner[address] = vector.vector
                covered.add(address)
                physical = bridge.mapping.translate(address)
                # Supervisor fetches resolve directly, so the trusted host write
                # must land in that same physical cell (RP identity).
                if physical != address:
                    raise GuestMappingConflict(
                        f"address {address:#x} maps to physical {physical:#x}; "
                        "supervisor-direct fetch requires identity")
                if bridge.mapping.is_protected(address // PAGE_WORDS):
                    raise MemoryProtectionFault(address // PAGE_WORDS,
                                                "guest-install")
                raw = Word50Policy.form(spec.data, spec.invert_left,
                                        spec.invert_right)
                planned.append(PlannedWord(
                    address=address, physical=physical, data=spec.data,
                    raw=raw, invert_left=spec.invert_left,
                    invert_right=spec.invert_right, vector=vector.vector,
                    control_source=spec.control_source))
            vector_reports.append({
                "vector": vector.vector,
                "entry": vector.entry,
                "opcode_aliases": list(vector.opcodes),
                "return_ij": return_ij,
                "ambiguous_return_ij": len(vector.return_values) > 1,
                "role_status": ("unverified" if vector.role_unverified
                                else "declared"),
                "sha256": vector.sha256,
                "control_sha256": control_digest,
                "addresses": [vector.entry + offset
                              for offset in range(len(specs))],
                "physical": [vector.entry + offset
                             for offset in range(len(specs))],
                "dedupe_count": vector.dedupe_count,
                "evidence": vector.evidence,
            })
        for vector in canonical:
            if vector.vector not in covered:
                raise GuestAddressRefused(
                    f"vector 0x{vector.vector:03X} is not covered by words")
        return Plan(
            words=tuple(planned), vectors=tuple(vector_reports), dedupe=dedupe,
            metadata=metadata, guest_evidence=guest_evidence,
            test_only=test_only)

    def install(self, bridge, handler_map):
        """Install declared words through the bridge's trusted host path."""
        plan = self.preflight(bridge, handler_map)
        published = bridge.flush_all()
        for word in plan.words:
            bridge.replace_physical_from_host(word.address, word.raw)
        return {
            "profile": PROFILE,
            "schema": SCHEMA,
            "addresses": [word.address for word in plan.words],
            "physical": [word.physical for word in plan.words],
            "vectors": list(plan.vectors),
            "dedupe": dict(plan.dedupe),
            "metadata": dict(plan.metadata),
            "preflush_publications": published,
            "installed_words": len(plan.words),
            "test_only": plan.test_only,
            "guest_evidence": plan.guest_evidence,
            "control_source": sorted({word.control_source
                                      for word in plan.words}),
            "hardwareOsBootProven": False,
            "timing_status": TIMING_STATUS,
        }

    def verify(self, bridge, handler_map):
        """Read-only comparison; refusals are diffs and never success."""
        try:
            plan = self.preflight(bridge, handler_map)
        except GuestImageError as error:
            return False, [{
                "kind": "refusal",
                "error": type(error).__name__,
                "message": str(error),
                "reasons": list(getattr(error, "reasons", ())),
                "cause": (type(error.__cause__).__name__
                          if error.__cause__ is not None else None),
                "bridge_writes": 0,
            }]
        diffs = []
        snapshot = bridge.snapshot()
        for word in plan.words:
            try:
                actual = bridge.read_raw(word.physical)
            except ControlBitsAbsent as error:
                diffs.append({
                    "kind": "control_absent", "address": word.address,
                    "physical": word.physical, "message": str(error)})
                continue
            if actual != word.raw:
                diffs.append({
                    "kind": "raw", "address": word.address,
                    "physical": word.physical,
                    "expected": word.raw, "actual": actual})
            actual_control = (bool(actual & (1 << 49)),
                              bool(actual & (1 << 48)))
            # The declared invert flags are a policy; the raw word stores the
            # parity-derived control bits produced by Word50Policy.form().
            expected_control = (bool(word.raw & (1 << 49)),
                                bool(word.raw & (1 << 48)))
            if actual_control != expected_control:
                diffs.append({
                    "kind": "control", "address": word.address,
                    "physical": word.physical,
                    "expected": expected_control, "actual": actual_control})
            if word.physical in snapshot["functional_absent"]:
                diffs.append({
                    "kind": "functional_absent", "address": word.address,
                    "physical": word.physical})
        for address, physical, raw in snapshot["brz"]:
            for word in plan.words:
                if word.physical == physical:
                    diffs.append({
                        "kind": "brz_alias", "address": word.address,
                        "physical": physical, "raw": raw})
        for index, (physical, raw) in enumerate(snapshot["brs"]):
            for word in plan.words:
                if word.physical == physical and raw != word.raw:
                    diffs.append({
                        "kind": "brs_stale", "address": word.address,
                        "physical": physical, "expected": word.raw,
                        "actual": raw, "tag": snapshot["brs_tags"][index]})
        return not diffs, diffs

    def report(self):
        return {
            "profile": PROFILE,
            "schema": SCHEMA,
            "supported": list(SUPPORTED),
            "unmodelled": list(UNMODELLED),
            "timing_status": TIMING_STATUS,
            "hardwareOsBootProven": False,
        }


if __name__ == "__main__":  # pragma: no cover - diagnostic only
    import json
    print(json.dumps(GuestImage().report(), indent=2))
