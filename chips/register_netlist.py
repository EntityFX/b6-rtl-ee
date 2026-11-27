"""Canonical register inventory with an evidence-based netlist status.

``register_map.py`` is the single allocation registry: it says *which* cells a
``RegisterBank`` owns and which logical block is their owner.  It deliberately
does not claim that the owning block is implemented or connected.  This module
adds that missing distinction without allocating a second copy of any register.

Status meanings (all statuses are derived from real block code and tests, not
just from the registry):

``integrated``
    The canonical cells are read or written by a block that is on the
    ``BlockMachine`` execution path, and tests exercise that path.
``partial``
    Real storage and an owning module exist, but only part of the register's
    semantics is connected (for example storage-only buffers, or a mask with a
    read-only view but no interrupt-acceptance path).
``observe-only``
    The block records or exposes the register but never drives guest-visible
    machine state.
``allocated-not-connected``
    A cell exists in the bank, but no implemented block drives or consumes it.
``missing``
    The register has no implemented storage/owner code at all.

The four registers touched by the recent work are intentionally not promoted
just because cells exist:

* ``VR`` is a latch with an observation API; decode still uses RK/RR/PR.
* ``RZ``/``RP`` are now the authoritative storage of ``PageMap`` translation and
  protection, so they are ``integrated``.
* ``IRQ_MASK`` is a real shared cell with a masked read view, but interrupt
  acceptance does not consult it and the machine has no interrupt dispatch.
* ``BRCH``/``BRS``/``BAS`` round-trip through ``MemoryBuffers``, but fetch
  admission, tag search, recency and replacement are not implemented.

Only logical, zero-delay status is described.  No pinout, timing, electrical
BOM or physical register-file port is claimed.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from register_map import BLOCKS, REGISTERS  # noqa: E402

SCHEMA = "besm6-register-netlist-v1"
STATUSES = (
    "integrated",
    "partial",
    "observe-only",
    "allocated-not-connected",
    "missing",
)
CLOSED_STATUS = "integrated"

UNMODELLED = (
    "a selected physical register file: read/write ports, address decoding, "
    "load/hold/clear strobes and clock distribution",
    "gate, wire, setup/hold and clock-to-output timing; pinout and electrical BOM",
    "the gate-level next-state network is a generic register twin, not a "
    "board-qualified implementation of each row",
    "A/Y and K/H canonical cells are bypassed by BlockMachine's private "
    "48-bit IntCells and plain FetchUnit k/half attributes",
    "VR is an observation latch; the decode circuit consumes RR/PR, not VR",
    "IRQ_MASK does not gate interrupt acceptance; only a masked read view exists",
    "BRCH/BRS fetch admission, BRS/BAS tag search, recency and replacement",
    "the physical microprogram and ROM type behind UCOMMAND",
    "peripheral data transfer and guest interrupt handlers behind PRP/PRP_MASK",
)


def _rule(status, module, test, evidence, modules=(), tests=()):
    return {
        "status": status,
        "module": module,
        "modules": (module, *modules),
        "test": test,
        "tests": (test, *tests),
        "evidence": evidence,
    }


_M_ADDRESS = tuple(f"M{index}" for index in range(1, 16))

# The explicit table is the audit result.  Every canonical id must appear in
# exactly one rule; ``collect`` raises rather than silently defaulting a row.
_RULES = {}

def _add(ids, rule):
    for name in ids:
        if name in _RULES:
            raise AssertionError(f"Duplicate classification rule: {name}")
        _RULES[name] = rule


_add(("A", "Y"), _rule(
    "partial",
    "chips/vcore.py",
    "tests/test_register_map.py",
    "GateCore binds canonical A/Y cells in the shared bank, but BlockMachine "
    "keeps a/y as private 48-bit IntCells; the integrated datapath does not "
    "read or write the canonical cells.",
    modules=("chips/machine_core.py",),
    tests=("tests/test_csharp_fixture.py",),
))

_add(("K", "H"), _rule(
    "partial",
    "chips/vcore.py",
    "tests/test_register_map.py",
    "GateCore and the C# fixture drive canonical K/H, but BlockMachine's "
    "FetchUnit keeps plain k/half attributes and uses its own NAND next-state "
    "network; the canonical cells are not driven by the integrated fetch step.",
    modules=("chips/frontend.py", "chips/machine_core.py"),
    tests=("tests/test_csharp_fixture.py", "tests/test_frontend.py"),
))

_add(("C", "ApplyC", *_M_ADDRESS), _rule(
    "integrated",
    "chips/address_unit.py",
    "tests/test_address_unit.py",
    "AddressUnit owns and drives M1..M15, C and ApplyC from the shared bank; "
    "BlockMachine uses those cells for effective-address formation and consumes "
    "ApplyC on the next instruction.  M16 is an alias of C.",
    tests=("tests/test_block_integration.py", "tests/test_register_map.py"),
))

_add(("M0",), _rule(
    "integrated",
    "chips/address_unit.py",
    "tests/test_register_map.py",
    "M0 is the bank's hardwired ConstantZero; writes are validated and ignored, "
    "so it is implemented wiring with zero storage bits, not a missing register.",
    tests=("tests/test_register_file.py", "tests/test_address_unit.py"),
))

_add(("R", "M17", "M23", "M26", "M27", "M28", "M29"), _rule(
    "integrated",
    "chips/supervisor_block.py",
    "tests/test_supervisor_block.py",
    "SupervisorBlock owns these canonical cells in the shared bank: R is the "
    "machine mode, M17 the control flags, M23 the saved flags/mode, M26/M27 "
    "the return words and M28/M29 the watch comparators.  The block is attached "
    "to BlockMachine.",
    tests=("tests/test_block_integration.py", "tests/test_register_map.py"),
))

_add(("RK", "RR", "PR"), _rule(
    "integrated",
    "chips/decode_block.py",
    "tests/test_decode_block.py",
    "DecodeBlock binds RK/RR/PR to the shared bank; BlockMachine latches PR on "
    "every integrated decode step, and the block tests cover word, half-word "
    "and decoded-field latching.",
    tests=("tests/test_block_integration.py", "tests/test_register_map.py"),
))

_add(("VR",), _rule(
    "observe-only",
    "chips/decode_block.py",
    "tests/test_decode_block.py",
    "VR is a real 48-bit shared cell with load_input/clear_input, but DecodeBlock "
    "explicitly documents it as observation only: decode() reads the RR/PR path, "
    "and the VR tests assert independence from RK/RR/PR.",
))

_add(("BAK", "BRZ", "BAZ"), _rule(
    "integrated",
    "chips/pipeline_block.py",
    "tests/test_pipeline_block.py",
    "BakBrzBlock owns the four 17-bit BAK cells, eight 50-bit BRZ cells and eight "
    "15-bit BAZ targets.  BlockMachine accepts writes into BRZ, reads buffered "
    "stores and publishes the oldest entry through BAZ; BAZ remains an estimate "
    "in the registry but is driven by real code.",
    tests=("tests/test_block_integration.py",),
))

_add(("BRCH", "BRS", "BAS"), _rule(
    "partial",
    "chips/memory_buffers.py",
    "tests/test_memory_buffers.py",
    "MemoryBuffers owns and round-trips the canonical BRCH/BRS/BAS cells in the "
    "shared bank, and BlockMachine attaches the block, but no fetch/admission "
    "path uses them: BRS/BAS tag search, recency, replacement, validity and "
    "ready/stall are explicitly unmodelled.  Storage is not fetch logic.",
    tests=("tests/test_block_integration.py",),
))

_add(("RZ", "RP"), _rule(
    "integrated",
    "chips/memory_block.py",
    "tests/test_memory_block.py",
    "PageMap binds RZ (32-bit protection mask) and all 32 five-bit RP fields to "
    "the shared bank.  translate()/is_protected() are the authoritative fast path "
    "and BlockMachine uses them for reads, writes and protection errors; the NAND "
    "page/protection mux is cross-checked against the same cells.",
    tests=("tests/test_block_integration.py", "tests/test_register_map.py"),
))

_add(("GRP",), _rule(
    "integrated",
    "chips/supervisor_block.py",
    "tests/test_supervisor_block.py",
    "GRP is the shared cause latch: SupervisorBlock latches internal causes and "
    "exposes the raw value; the block is attached to BlockMachine.  Full guest "
    "interrupt dispatch is not the same claim and remains outside the machine.",
    tests=("tests/test_block_integration.py",),
))

_add(("IRQ_MASK",), _rule(
    "partial",
    "chips/supervisor_block.py",
    "tests/test_supervisor_block.py",
    "IRQ_MASK is a canonical 48-bit shared cell with set/get/clear and a "
    "masked_interrupts() view (GRP & IRQ_MASK).  Interrupt acceptance deliberately "
    "ignores the mask and BlockMachine has no interrupt dispatch, so only the "
    "storage and read view are implemented; full mask gating is not.",
))

_add(("PRP", "PRP_MASK"), _rule(
    "observe-only",
    "chips/uvu_block.py",
    "tests/test_uvu_block.py",
    "UvuBlock owns the 24-bit PRP/PRP_MASK cells and records port/interrupt "
    "observations, but BlockMachine's io.interrupt path is observe-only: no "
    "device is driven, no transfer runs and no guest handler is invoked.",
    tests=("tests/test_block_integration.py", "tests/test_register_map.py"),
))

_add(("UCOMMAND",), _rule(
    "observe-only",
    "chips/microcode_block.py",
    "tests/test_microcode_block.py",
    "MicrocodeBlock clocks UCOMMAND from its NAND sequencer on every integrated "
    "step, but BlockMachine passes queued=False and the block grants no real "
    "RPK/PVR/SPOP/IZOP strobe.  It records the control word and does not execute.",
    tests=("tests/test_block_integration.py",),
))

_CANONICAL_IDS = tuple(spec.id for spec in REGISTERS)
_MISSING_RULES = sorted(set(_CANONICAL_IDS) - set(_RULES))
_UNKNOWN_RULES = sorted(set(_RULES) - set(_CANONICAL_IDS))
if _MISSING_RULES or _UNKNOWN_RULES:
    raise AssertionError(
        f"Register classification mismatch: missing={_MISSING_RULES}, "
        f"unknown={_UNKNOWN_RULES}"
    )


def _entry(spec):
    """Build one fresh, detached report row for a registry spec."""
    rule = _RULES[spec.id]
    block = BLOCKS[spec.block]
    status = rule["status"]
    if status not in STATUSES:
        raise AssertionError(f"Invalid status for {spec.id}: {status}")
    return {
        "id": spec.id,
        "title": spec.title,
        "bits": spec.bits,
        "count": spec.count,
        "storage_bits": spec.storage_bits,
        "block": spec.block,
        "rack": spec.rack,
        "owner": spec.block,
        "owner_unit": block.unit,
        "owner_title": block.title,
        "certainty": spec.certainty,
        "status": status,
        "module": rule["module"],
        "modules": list(rule["modules"]),
        "test": rule["test"],
        "tests": list(rule["tests"]),
        "evidence": rule["evidence"],
        "aliases": list(spec.aliases),
        "hardwired": spec.hardwired,
        "source": spec.source,
    }


def collect():
    """Return one evidence-backed row per canonical register.

    The result is freshly built on every call, contains canonical ids only (no
    alias rows), and never mutates ``REGISTERS`` or ``BLOCKS``.
    """
    rows = [_entry(spec) for spec in REGISTERS]
    ids = [row["id"] for row in rows]
    if len(ids) != len(set(ids)):
        raise AssertionError("Duplicate canonical register id in report")
    if sum(row["storage_bits"] for row in rows) != sum(
            spec.storage_bits for spec in REGISTERS):
        raise AssertionError("Storage total diverged from register_map")
    return rows


def _counts_by_status(rows):
    counts = Counter(row["status"] for row in rows)
    return {status: counts.get(status, 0) for status in STATUSES}


def _counts_by_owner(rows):
    counts = Counter(row["owner"] for row in rows)
    return {block: counts.get(block, 0) for block in BLOCKS}


def _bits_by_status(rows):
    result = {status: 0 for status in STATUSES}
    for row in rows:
        result[row["status"]] += row["storage_bits"]
    return result


def _bits_by_owner(rows):
    result = {block: 0 for block in BLOCKS}
    for row in rows:
        result[row["owner"]] += row["storage_bits"]
    return result


def summary(rows=None):
    """Totals, status/owner counts and the explicit open-register list.

    ``open`` contains every register that is not ``integrated``.  It is an id
    list in canonical registry order; ``open_entries`` carries the status and
    owner of each unresolved register.
    """
    if rows is None:
        rows = collect()
    total_bits = sum(row["storage_bits"] for row in rows)
    open_rows = [row for row in rows if row["status"] != CLOSED_STATUS]
    by_status = _counts_by_status(rows)
    by_owner = _counts_by_owner(rows)
    bits_status = _bits_by_status(rows)
    bits_owner = _bits_by_owner(rows)
    open_ids = [row["id"] for row in open_rows]
    return {
        "schema": SCHEMA,
        "registers": len(rows),
        "total_registers": len(rows),
        "total_storage_bits": total_bits,
        "storage_bits": total_bits,
        "status_counts": by_status,
        "counts_by_status": dict(by_status),
        "owner_counts": by_owner,
        "counts_by_owner": dict(by_owner),
        "storage_bits_by_status": bits_status,
        "storage_bits_by_owner": bits_owner,
        "open": open_ids,
        "open_ids": list(open_ids),
        "open_count": len(open_ids),
        "open_registers": [
            {
                "id": row["id"],
                "status": row["status"],
                "owner": row["owner"],
                "block": row["block"],
                "storage_bits": row["storage_bits"],
            }
            for row in open_rows
        ],
        "unmodelled": list(UNMODELLED),
        "scope": (
            "logical register storage and its integration status; allocation "
            "alone is never counted as implementation"
        ),
    }


def export(path, rows=None):
    """Write a deterministic, create-only JSON report; never overwrites.

    ``path.open("x")`` raises ``FileExistsError`` for an existing file.  The
    document contains no timestamp or build id, so equal inputs produce equal
    bytes.
    """
    if rows is None:
        rows = collect()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    document = {
        "schema": SCHEMA,
        "registers": rows,
        "summary": summary(rows),
        "unmodelled": list(UNMODELLED),
        "scope": summary(rows)["scope"],
    }
    text = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(text + "\n")
    return path


if __name__ == "__main__":
    print(json.dumps(summary(), ensure_ascii=False, indent=2, sort_keys=True))
