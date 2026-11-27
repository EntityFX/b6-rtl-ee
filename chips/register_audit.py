"""Register ownership audit for the canonical BESM-6 register inventory.

The audit answers three questions for every row of :mod:`register_map`:

* is a real cell allocated in the canonical :class:`RegisterBank`;
* does the declared owner block actually reference that cell in its code;
* is there a test that proves shared-bank ownership, and an explicit netlist.

Nothing is inferred from a register's title.  ``has_owner_logic`` comes from an
AST scan of the owner module (plus the explicit ``f"M{i}"`` bank access in the
address unit).  ``has_shared_bank_test`` comes from scanning the actual test
sources for an external-bank construction or a shared-machine-bank assertion.
``has_nand`` comes from the owners declared in :mod:`machine_netlist`.

Status precedence is deliberate:

``missing``
    No cell is allocated for the canonical row.
``observe-only``
    The owner block is registered as observe-only in the machine netlist (its
    register may be written by the block API, but ``BlockMachine`` only observes).
``allocated-not-connected``
    The cell exists, but the declared owner module never references it.
``partial``
    The owner drives the cell but one proof is absent: a shared-bank test, an
    explicit netlist, or an already documented integration gate (VR, IRQ_MASK).
``ready``
    Cell, owner logic, shared-bank test and explicit netlist are all present.

This module is read-only with respect to the bank: it inspects cell widths and
never clocks or replaces a cell.
"""
from __future__ import annotations

import ast
from collections import Counter
from functools import lru_cache
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from address_unit import IntCell  # noqa: E402
from machine_netlist import BLOCKS_WITHOUT_NETLIST, BLOCK_SPECS  # noqa: E402
from register_map import REGISTERS, RegisterBank  # noqa: E402

SCHEMA = "besm6-register-audit-v1"
STATUSES = ("ready", "partial", "observe-only", "allocated-not-connected",
            "missing")

# The block that owns each canonical register is declared in register_map.
# These are the modules that must reference the cell for "owner logic" to be
# true.  machine_core is included because it can bind cells directly (A/Y) or
# supply the bank to an owner block (FetchUnit K/H).
OWNER_MODULES = {
    "au.datapath": ("alu_block.py", "machine_core.py"),
    "cu.fetch": ("frontend.py", "machine_core.py"),
    "cu.address": ("address_unit.py",),
    "cu.supervisor": ("supervisor_block.py",),
    "cu.decode": ("decode_block.py",),
    "au.queue": ("pipeline_block.py",),
    "memory.operand": ("memory_buffers.py",),
    "memory.instruction": ("memory_buffers.py",),
    "memory.store": ("pipeline_block.py",),
    "memory.mapping": ("memory_block.py",),
    "interrupt.main": ("supervisor_block.py",),
    "io.interrupt": ("uvu_block.py",),
    "cu.microcode": ("microcode_block.py",),
}

# Each pattern proves that a test puts the block on an externally supplied
# canonical bank (or on BlockMachine's one shared bank).  No pattern means the
# block has no such test, not that sharing is impossible.
BANK_TEST_PATTERNS = {
    "cu.address": (r"AddressUnit\(\s*bank",),
    "au.datapath": (
        r"machine\.a,\s*bank\.register\(\"A\"\)",
        r"machine\.y,\s*bank\.register\(\"Y\"\)",
    ),
    "cu.fetch": (
        r"fetch\._k_cell,\s*bank\.register\(\"K\"\)",
        r"fetch\._h_cell,\s*bank\.register\(\"H\"\)",
    ),
    "cu.decode": (
        r"decode_block\.registers,\s*bank",
        r"decode_block\.registers,\s*machine\.address\.registers",
    ),
    "cu.supervisor": (
        r"supervisor_block\.registers,\s*bank",
        r"supervisor_block\.registers,\s*machine\.address\.registers",
    ),
    "interrupt.main": (
        r"supervisor_block\.registers,\s*bank",
        r"supervisor_block\.registers,\s*machine\.address\.registers",
    ),
    "au.queue": (
        r"pipeline_block\.registers,\s*bank",
        r"pipeline_block\.registers,\s*machine\.address\.registers",
    ),
    "memory.store": (
        r"pipeline_block\.registers,\s*bank",
        r"pipeline_block\.registers,\s*machine\.address\.registers",
    ),
    "memory.operand": (r"MemoryBuffers\(\s*bank",),
    "memory.instruction": (r"MemoryBuffers\(\s*bank",),
    "memory.mapping": (r"PageMap\(\s*bank",),
    "io.interrupt": (r"UvuBlock\(\s*bank",),
    "cu.microcode": (r"MicrocodeBlock\(\s*bank",),
}

# No register-owner pattern for au.datapath (AluBlock has no bank) or cu.fetch
# (FetchUnit stores k/half as plain integers).  Those absences are the finding.

UNMODELLED = (
    {
        "scope": "A,Y",
        "reason": ("BlockMachine binds a/y to the canonical bank cells, but no "
                   "integration test asserts that shared-cell identity; the "
                   "audit keeps the rows partial until that proof exists"),
    },
    {
        "scope": "K,H",
        "reason": ("FetchUnit accepts the shared bank and drives K/H through its "
                   "properties, but no test constructs it with a bank; the audit "
                   "keeps the rows partial until that proof exists"),
    },
    {
        "scope": "VR",
        "reason": ("observation latch only: load_input/clear_input and the vr "
                   "property exist, while decode() consumes RR/PR"),
    },
    {
        "scope": "IRQ_MASK",
        "reason": ("storage, set/get/clear and a masked view exist, but interrupt "
                   "acceptance and BlockMachine dispatch never consult the mask"),
    },
    {
        "scope": "BRCH,BRS,BAS",
        "reason": ("logical cells only: no explicit NAND netlist, fetch "
                   "admission, BRS refill, tag search, recency/replacement and "
                   "valid/ready are not modelled"),
    },
    {
        "scope": "UCOMMAND",
        "reason": ("observe-only control word: layout is an assumption and "
                   "BlockMachine grants no real RPK/PVR/SPOP/IZOP pulse"),
    },
    {
        "scope": "PRP,PRP_MASK",
        "reason": ("BlockMachine observes E70 but never drives a device; "
                   "peripheral interrupt delivery and arbitration are not wired"),
    },
    {
        "scope": "GRP",
        "reason": ("cause latch is modelled, but external interrupt priority, "
                   "delivery and panel wiring are not"),
    },
    {
        "scope": "BAK,BRZ,BAZ",
        "reason": ("logical queue/buffer cells: no gate delays, publication "
                   "timing, or real RPK/PVR/SPOP/IZOP pulses"),
    },
    {
        "scope": "RP,RZ",
        "reason": ("logical translation/protection only; DRAM RAS/CAS/refresh "
                   "and gate delays are not modelled"),
    },
    {
        "scope": "*",
        "reason": ("no pinout, gate delays, fan-out, power or electrical BOM "
                   "is claimed by this audit"),
    },
)


def _relative(path):
    """Stable POSIX-style reference relative to sim/."""
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


# A literal only counts as owner logic when it is an argument of one of these
# bank-access calls.  This rejects report dictionaries and docstrings that
# merely mention a register name.
_BANK_CALLS = frozenset(("register", "clock", "_cell"))


def _call_name(node):
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return None


@lru_cache(maxsize=None)
def _scan_module(path_text):
    """Return (bank-call literal -> lines, f-string M-register lines)."""
    path = Path(path_text)
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    literals = {}

    def visit(node, ancestors):
        if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                and any(isinstance(parent, ast.Call) and
                        _call_name(parent.func) in _BANK_CALLS
                        for parent in ancestors)):
            literals.setdefault(node.value, []).append(node.lineno)
        for child in ast.iter_child_nodes(node):
            visit(child, ancestors + (node,))

    visit(tree, ())
    dynamic_m = [
        number for number, line in enumerate(source.splitlines(), 1)
        if re.search(r'register\(\s*f["\']M\{', line)
    ]
    return literals, tuple(dynamic_m)


def _owner_logic_evidence(spec):
    """Source references that prove the owner module touches this cell."""
    return list(_owner_logic_refs(spec))


@lru_cache(maxsize=None)
def _owner_logic_refs(spec):
    references = []
    for module in OWNER_MODULES.get(spec.block, ()):
        path = HERE / module
        if not path.is_file():
            continue
        literals, dynamic_m = _scan_module(str(path))
        for name in (spec.id, *spec.aliases):
            for line in literals.get(name, ()):
                references.append(f"{_relative(path)}:{line}")
        if re.fullmatch(r"M(?:[0-9]|1[0-5])", spec.id):
            for line in dynamic_m:
                references.append(f"{_relative(path)}:{line}")
    # Preserve order but remove duplicate references (id plus alias can hit the
    # same line, and M0-M15 share the one dynamic f-string access).
    return tuple(dict.fromkeys(references))


@lru_cache(maxsize=None)
def _test_sources():
    return tuple(
        (_relative(path), path.read_text(encoding="utf-8"))
        for path in sorted((ROOT / "tests").glob("test_*.py"))
    )


def _bank_test_evidence(spec):
    """Test references proving canonical-bank ownership for this owner block."""
    return list(_bank_test_refs(spec))


@lru_cache(maxsize=None)
def _bank_test_refs(spec):
    patterns = tuple(re.compile(p) for p in BANK_TEST_PATTERNS.get(spec.block, ()))
    if not patterns:
        return ()
    references = []
    for relative, source in _test_sources():
        for number, line in enumerate(source.splitlines(), 1):
            if any(pattern.search(line) for pattern in patterns):
                references.append(f"{relative}:{number}")
    return tuple(references)


def _netlist_index():
    """owner block -> list of declared machine-netlist specs."""
    index = {}
    for spec in BLOCK_SPECS:
        for owner in spec.owners:
            index.setdefault(owner, []).append(spec)
    return index


NETLIST_BY_BLOCK = _netlist_index()


def _netlist_status(specs):
    statuses = {spec.status for spec in specs}
    for status in ("integrated", "observe-only", "separate"):
        if status in statuses:
            return status
    return None


def _netlist_evidence(spec):
    specs = NETLIST_BY_BLOCK.get(spec.block, ())
    if not specs:
        return []
    return [f"chips/machine_netlist.py:{item.id} ({item.status})"
            for item in specs]


def _cell_bits(cell):
    bits = getattr(cell, "bits", None)
    return bits if bits is not None else getattr(cell, "n", None)


def _has_cells(bank, spec):
    cells = bank.blocks.get(spec.block, {}).get(spec.id)
    if cells is None or len(cells) != spec.count:
        return False
    return all(_cell_bits(cell) == spec.bits for cell in cells)


# Two registers have complete storage/owner evidence but are deliberately not
# promoted to "ready".  These are semantic findings backed by the cited code
# and tests, not name-based guesses:
#   VR is latched and observable, but decode() consumes RR/PR, never VR.
#   IRQ_MASK has a masked view, but interrupt acceptance ignores the mask.
STATUS_OVERRIDES = {
    "VR": {
        "status": "observe-only",
        "reason": ("load_input/clear_input and the vr property only latch/observe; "
                   "DecodeBlock.decode() reads RR/PR, never VR"),
        "evidence": (
            "chips/decode_block.py:DecodeBlock.vr",
            "chips/decode_block.py:DecodeBlock.decode",
            "tests/test_decode_block.py:test_vr_is_independent_of_rk_rr_pr",
        ),
    },
    "IRQ_MASK": {
        "status": "partial",
        "reason": ("set/get/clear and masked_interrupts() exist, but interrupt "
                   "acceptance and BlockMachine dispatch never consult the mask"),
        "evidence": (
            "chips/supervisor_block.py:SupervisorBlock.masked_interrupts",
            "chips/supervisor_block.py:SupervisorBlock.accept_internal_interrupt",
            "tests/test_supervisor_block.py:test_mask_applies_only_to_the_masked_view",
        ),
    },
    "UCOMMAND": {
        "status": "observe-only",
        "reason": ("BlockMachine calls observe() with queued=False and grants no "
                   "real RPK/PVR/SPOP/IZOP strobe; the word is recorded, not "
                   "executed"),
        "evidence": (
            "chips/microcode_block.py:MicrocodeBlock.observe",
            "chips/machine_core.py:BlockMachine._execute_step",
            "tests/test_block_integration.py:"
            "test_microcode_observation_does_not_become_a_second_executor",
        ),
    },
}


def _classify(row):
    if not row["has_cells"]:
        return "missing"
    override = STATUS_OVERRIDES.get(row["id"])
    if override is not None:
        return override["status"]
    if row["netlist_status"] == "observe-only":
        return "observe-only"
    if not row["has_owner_logic"]:
        return "allocated-not-connected"
    if not (row["has_shared_bank_test"] and row["has_nand"]):
        return "partial"
    return "ready"


def audit(bank=None):
    """Return one factual audit row per canonical register, in map order.

    ``bank`` may be supplied to audit an existing machine bank.  The bank is
    read only: widths and object identities are inspected, never changed.
    """
    if bank is None:
        bank = RegisterBank(IntCell)
    rows = []
    seen_ids = set()
    seen_names = set()
    for spec in REGISTERS:
        if spec.id in seen_ids:
            raise ValueError(f"Duplicate register id in audit: {spec.id}")
        seen_ids.add(spec.id)
        for name in (spec.id, *spec.aliases):
            if name in seen_names:
                raise ValueError(f"Duplicate register/alias in audit: {name}")
            seen_names.add(name)

        netlist_specs = NETLIST_BY_BLOCK.get(spec.block, ())
        logic_refs = _owner_logic_evidence(spec)
        bank_refs = _bank_test_evidence(spec)
        netlist_refs = _netlist_evidence(spec)
        row = {
            "id": spec.id,
            "title": spec.title,
            "block": spec.block,
            "owner": spec.block,
            "rack": spec.rack,
            "bits": spec.bits,
            "count": spec.count,
            "storage_bits": spec.storage_bits,
            "aliases": list(spec.aliases),
            "hardwired": spec.hardwired,
            "has_cells": _has_cells(bank, spec),
            "has_owner_logic": bool(logic_refs),
            "has_shared_bank_test": bool(bank_refs),
            "has_nand": bool(netlist_specs),
            "netlist_status": _netlist_status(netlist_specs),
            "netlist_blocks": [item.id for item in netlist_specs],
            "evidence": {
                "source": spec.source,
                "cells": f"chips/register_map.py:{spec.id}",
                "logic": logic_refs,
                "bank_test": bank_refs,
                "netlist": netlist_refs or [
                    f"chips/machine_netlist.py:no netlist for {spec.block}"
                ],
            },
            "status_reason": STATUS_OVERRIDES.get(spec.id, {}).get("reason"),
            "status_evidence": list(
                STATUS_OVERRIDES.get(spec.id, {}).get("evidence", ())),
        }
        row["status"] = _classify(row)
        rows.append(row)
    return rows


def _blocks_without_netlist():
    """Registry no-netlist inventory plus register-owner gaps found here.

    ``memory_buffers`` owns BRCH/BRS/BAS but is absent from the machine
    registry's ``BLOCKS_WITHOUT_NETLIST`` list, so the audit records it as a
    discovered gap instead of silently treating the cells as zero-gate hardware.
    """
    entries = [dict(item, source="machine_netlist")
               for item in BLOCKS_WITHOUT_NETLIST]
    known = {item["id"] for item in entries}
    owner_blocks = {spec.block for spec in REGISTERS}
    missing_owner_blocks = sorted(owner_blocks - set(NETLIST_BY_BLOCK))
    if missing_owner_blocks and "memory_buffers" not in known:
        entries.append({
            "id": "memory_buffers",
            "module": "chips.memory_buffers",
            "kind": "logical storage",
            "notes": ("BRCH/BRS/BAS cell owner; no explicit NAND circuit and "
                      "not listed in machine_netlist.BLOCKS_WITHOUT_NETLIST"),
            "owner_blocks": missing_owner_blocks,
            "source": "register_audit",
        })
    return entries


def summary(rows=None):
    """Counts and gap lists for the audit, including no-netlist blocks."""
    if rows is None:
        rows = audit()
    counts = Counter(row["status"] for row in rows)
    status_counts = {status: counts.get(status, 0) for status in STATUSES}
    missing_ids = [row["id"] for row in rows if row["status"] == "missing"]
    gaps = [row["id"] for row in rows if row["status"] != "ready"]
    return {
        "total": len(rows),
        "ready": status_counts["ready"],
        "partial": status_counts["partial"],
        "missing": status_counts["missing"],
        "status_counts": status_counts,
        "missing_ids": missing_ids,
        "gaps": gaps,
        "blocks_without_netlist": _blocks_without_netlist(),
        "unmodelled": [dict(item) for item in UNMODELLED],
    }


def _compact_row(row):
    return {
        "id": row["id"],
        "block": row["block"],
        "owner": row["owner"],
        "status": row["status"],
        "has_cells": row["has_cells"],
        "has_owner_logic": row["has_owner_logic"],
        "has_shared_bank_test": row["has_shared_bank_test"],
        "has_nand": row["has_nand"],
        "netlist_status": row["netlist_status"],
        "evidence": row["evidence"],
        "status_reason": row["status_reason"],
        "status_evidence": row["status_evidence"],
    }


def report(rows=None):
    """Deterministic docs/CLI structure; no timestamp or wall-clock field."""
    if rows is None:
        rows = audit()
    summary_data = summary(rows)
    return {
        "schema": SCHEMA,
        "totals": {
            "registers": len(rows),
            "storage_bits": sum(row["storage_bits"] for row in rows),
            "hardwired_registers": sum(1 for row in rows if row["hardwired"]),
        },
        "status_counts": summary_data["status_counts"],
        "ready": summary_data["ready"],
        "partial": summary_data["partial"],
        "missing": summary_data["missing"],
        "registers": [_compact_row(row) for row in rows],
        "gaps": {
            "missing": summary_data["missing_ids"],
            "allocated_not_connected": [
                row["id"] for row in rows
                if row["status"] == "allocated-not-connected"
            ],
            "not_ready": summary_data["gaps"],
        },
        "blocks_without_netlist": summary_data["blocks_without_netlist"],
        "unmodelled": summary_data["unmodelled"],
        "scope": ("read-only ownership/evidence audit of logical register cells; "
                  "not an electrical BOM or a timing model"),
    }


def main():
    import json
    print(json.dumps(report(), ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
