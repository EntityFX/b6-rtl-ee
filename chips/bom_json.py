"""Generate ``bom.json`` (schema ``besm6-bom-v1``) from the real registries.

The only package count in this module comes from
``machine_netlist.collect()``: the thirty-three explicit NAND blocks total
47953 sections, packed four per KR1554LA3 package with per-block rounding
(12003 packages, 59 spare sections).  K155LA3 is kept only as the historical
quad-NAND comparison; it is not the default part.  Register storage is taken from
``register_netlist.collect()`` and is reported as inventory only; storage bits
are never silently turned into DFF/latch packages.

Alternatives (K1533/K1531 ALU and memory) are structural options.  They are
kept in a separate list and are never added to ``totals``.  No price, power,
pinout or fan-out figure is invented: a value is emitted only when the chip
spec carries it and the spec is a verified passport.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import machine_netlist  # noqa: E402
import register_netlist  # noqa: E402
from register_map import BLOCKS  # noqa: E402
from twin_model import load_specs, spec_for_part  # noqa: E402

SCHEMA = "besm6-bom-v1"
DESIGN = "besm6-k155"
GENERATED_FROM = "machine_netlist+register_netlist+chip_specs"

CONFIDENCE = {"verified", "secondary", "provisional"}
SOURCE_QUALITY = {"primary", "secondary", "analog", "estimate", "not_specified"}

# The chip-spec ``designation`` strings for the K155 family are partially
# mangled in the source files ("?155??3").  These are canonical names only;
# they add no electrical, timing or pin data.
_DESIGNATIONS = {
    "k155la3": "К155ЛА3",  # historical quad-NAND comparison, not the default
    "kr1554la3": "КР1554ЛА3",
    "k155tm2": "К155ТМ2",
    "k1533la3": "КР1533ЛА3",
    "k1533tm2": "КР1533ТМ2",
    "k1533ip3": "КР1533ИП3",
    "k1533ip4": "КР1533ИП4",
    "k1531la3": "КР1531ЛА3",
    "k1531tm2": "КР1531ТМ2",
    "k1531ip3": "КР1531ИП3",
    "k1531ip4": "КР1531ИП4",
    "k1531ip16": "КР1531ИП16",
    "k1531im6": "КР1531ИМ6",
    "k565ru5": "К565РУ5",
    "k573rf2": "КР573РФ2",
}

_COUNT_SOURCES = (
    "chips/machine_netlist.py (explicit NAND registry, collect())",
    "chips/register_netlist.py (register inventory, collect())",
    "chips/register_map.py (logical owners and units)",
)


def _part_name(spec):
    return spec.id.upper()


def _designation(spec):
    if spec.id in _DESIGNATIONS:
        return _DESIGNATIONS[spec.id]
    raw = spec.raw.get("designation") or ""
    if raw and "?" not in raw:
        return raw
    return _part_name(spec)


def _package(spec):
    package = spec.raw.get("package") or {}
    kind = package.get("type") or "DIP"
    pins = package.get("pin_count")
    return f"{kind}{pins}" if pins else kind


def _power_mw(spec):
    """Return package power only for a verified passport, never an estimate."""
    if spec.confidence != "verified" or not spec.pins:
        return None
    power = spec.raw.get("power") or {}
    value = power.get("per_package_mw")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _source_quality(spec):
    if spec.confidence == "verified":
        return "primary"
    if spec.confidence == "secondary":
        return "secondary"
    return "estimate"


def _sources(spec):
    return list(spec.raw.get("sources") or [])


def _unique(values):
    return sorted({value for value in values if value})


def _specs(spec_dir):
    directory = Path(spec_dir) if spec_dir is not None else HERE.parent / "chip_specs"
    found = {spec.id: spec for spec in load_specs(directory)}
    required = (
        "kr1554la3",
        "k155la3",  # historical comparison; never used for the main count
        "k1533ip3",
        "k1533ip4",
        "k1531ip3",
        "k565ru5",
        "k573rf2",
    )
    missing = [part for part in required if part not in found]
    if missing:
        raise ValueError(f"Missing chip specs: {missing}")
    return found


def _boards(blocks):
    """Logical units touched by the explicit blocks (not physical boards)."""
    units = set()
    for entry in blocks:
        for owner in entry["owners"]:
            block = BLOCKS.get(owner)
            if block is not None:
                units.add(block.unit)
    return sorted(units)


def _subsystem_rows(blocks):
    """Group package allocations by primary owner unit; sums equal the total."""
    groups = {}
    for entry in blocks:
        owners = entry["owners"]
        if owners and owners[0] in BLOCKS:
            unit = BLOCKS[owners[0]].unit
        else:
            unit = "reference"
        groups.setdefault(unit, []).append(entry)
    rows = []
    for unit in sorted(groups):
        entries = groups[unit]
        rows.append({
            "name": unit,
            "items": [machine_netlist.PACKAGE_PART],
            "packages": sum(entry["packages"] for entry in entries),
            "sections_used": sum(entry["nand_gates"] for entry in entries),
            "status": "partial",
            "note": (
                "logical unit from the first register_map owner; "
                "not a physical board partition"
            ),
            "blocks": [entry["id"] for entry in entries],
        })
    return rows


def _register_section(rows):
    counts = Counter(row["status"] for row in rows)
    return {
        "count": len(rows),
        "storage_bits": sum(row["storage_bits"] for row in rows),
        "status_counts": dict(sorted(counts.items())),
        "open": [row["id"] for row in rows
                 if row["status"] != register_netlist.CLOSED_STATUS],
        "packages": 0,
        "packaging_status": "not_packaged",
        "counted_in_totals": False,
        "items": [
            {
                "id": row["id"],
                "title": row["title"],
                "bits": row["bits"],
                "count": row["count"],
                "storage_bits": row["storage_bits"],
                "owner": row["owner"],
                "unit": row["owner_unit"],
                "status": row["status"],
                "certainty": row["certainty"],
                "package": None,
                "power_mw": None,
                "note": "storage inventory only; no package count inferred",
            }
            for row in rows
        ],
        "note": (
            "Register storage bits are not converted to K155TM2/K1533TM2 or "
            "latch packages. They are intentionally excluded from totals."
        ),
    }


def _alt_item(spec, quantity, note):
    return {
        "part": _part_name(spec),
        "designation": _designation(spec),
        "package": _package(spec),
        "quantity": quantity,
        "power_mw": _power_mw(spec),
        "confidence": spec.confidence,
        "source_quality": _source_quality(spec),
        "sources": _sources(spec),
        "notes": note,
    }


def _alternative(alt_id, description, domain, items, status, notes,
                 extra_sources=()):
    sources = []
    for item in items:
        sources.extend(item["sources"])
    sources.extend(extra_sources)
    return {
        "id": alt_id,
        "description": description,
        "domain": domain,
        "items": items,
        "package_total": sum(item["quantity"] for item in items),
        "status": status,
        "counted_in_totals": False,
        "sources": _unique(sources),
        "notes": notes,
    }


def _alternatives(specs):
    alu_note = (
        "Structural alternative; not selected and not summed into totals. "
        "Pinout/function table carry secondary or analog status."
    )
    k1533_items = [
        _alt_item(
            specs["k1533ip3"], 13,
            "13 four-bit ALU slices cover the 52-bit datapath; "
            "function table/carry polarity remain unextracted."),
        _alt_item(
            specs["k1533ip4"], 5,
            "Four group-lookahead packages plus one group-of-groups package; "
            "the exact IP4 cascade is not confirmed."),
    ]
    k1531_items = [
        _alt_item(
            specs["k1531ip3"], 26,
            "Two 13-slice copies for carry-select; 13 mux packages are not "
            "included because no mux part is selected."),
    ]
    memory_items = [
        _alt_item(
            specs["k565ru5"], 50,
            "50 one-bit planes for a 32Kx50 main store; each 64Kx1 chip is "
            "half-depth at 32K words. Full RAS/CAS AC is missing."),
    ]
    rom_items = [
        _alt_item(
            specs["k573rf2"], 2,
            "Capacity-only candidate for a 512x64 microcode store "
            "(32768 bits / 16384 bits per package). Exact type and contents "
            "are not selected."),
    ]
    return [
        _alternative(
            "alu_k1533",
            "52-bit ALU: K1533IP3 slices + K1533IP4 carry lookahead",
            "alu", k1533_items, "secondary", alu_note,
            extra_sources=("chips/alu_options.py (structural comparison)",)),
        _alternative(
            "alu_k1531",
            "52-bit ALU: K1531IP3 carry-select",
            "alu", k1531_items, "provisional",
            alu_note + " The documented 13 mux packages are excluded.",
            extra_sources=("chips/alu_options.py (structural comparison)",)),
        _alternative(
            "memory_k565ru5",
            "Main store 32Kx50: K565RU5 one-bit DRAM planes",
            "memory", memory_items, "provisional",
            "Memory is a separate alternative; no DRAM AC, refresh or board "
            "timing is claimed. Not summed into totals.",
            extra_sources=("chips/chip_budget.py (32Kx50 planning estimate)",)),
        _alternative(
            "memory_k573rf2",
            "Microcode store capacity candidate: K573RF2 UV ROM",
            "memory", rom_items, "provisional",
            "The K573RF2 type and microprogram contents are not selected; "
            "this is a capacity-based candidate, not a confirmed ROM choice. "
            "Not summed into totals.",
            extra_sources=("docs/archive/bom-planning.md (ROM count placeholder)",)),
    ]


# ``BLOCKS_WITHOUT_NETLIST`` is the full-machine inventory of canonical
# logical blocks.  A canonical block can also own a separate explicit netlist
# (``timer_block`` / ``timer_block_netlist``); it must not be reported as a
# missing gate graph by the BOM.
_NETLIST_INVENTORY_ALIASES = {"floating_arithmetic": "floating"}


def _inventory_id(spec_id):
    base = (spec_id[:-len("_netlist")]
            if spec_id.endswith("_netlist") else spec_id)
    return _NETLIST_INVENTORY_ALIASES.get(base, base)


def _blocks_without_explicit_netlist():
    explicit = {_inventory_id(spec.id) for spec in machine_netlist.BLOCK_SPECS}
    return tuple(
        item for item in machine_netlist.BLOCKS_WITHOUT_NETLIST
        if item["id"] not in explicit)


def _known_unknowns(register_rows, explicit_blocks):
    no_netlist = ", ".join(
        item["id"] for item in _blocks_without_explicit_netlist())
    return [
        "Primary passport/TU for KR1554LA3 (the current functional quad-NAND "
        "package) is not found: it is provisional-secondary, only pin classes "
        "and conditional secondary tpd are published, those delays are not "
        "attached and timingStatus stays unknown; no K155LA3 TTL timing is "
        "reused. The historical K155LA3 and the "
        "K1533IP3/IP4, K1531IP3, K565RU5 and K573RF2 primary passports/TUs "
        "are not attached either; package, pinout and power remain secondary "
        "or absent.",
        "K565RU5 full RAS/CAS AC (tRC, tRAS, tRP, tCAS, tRCD, address "
        "setup/hold) is missing.",
        "K1533IP3 function table and carry polarity are not extracted; "
        "K1533IP4 primary CLA equations and pinout are not extracted.",
        "K1531IP3 carry-select mux type is not selected; its 13 mux "
        "packages are excluded from the alternative.",
        "No register-file/DFF/latch package selection exists; "
        f"{sum(row['storage_bits'] for row in register_rows)} register "
        "storage bits are inventory, not a package count.",
        "Microcode ROM type and contents behind UCOMMAND are not selected; "
        "the K573RF2 row is capacity-only.",
        "No physical board partition, connectors, power distribution, "
        "cooling or wiring is modelled.",
        f"Only the {explicit_blocks} explicit netlist blocks are counted; "
        "blocks without a netlist are not zero-gate hardware: "
        f"{no_netlist}.",
    ]


_ASSUMPTIONS = (
    "The 47953 explicit NAND sections are packed four per KR1554LA3 package "
    "with per-block ceil, giving 12003 packages and 59 spare sections. "
    "This is the same functional allocation previously reported with the "
    "historical K155LA3; no CMOS timing or pinout is implied. "
    "A global 11913-package lower bound is not claimed because spare "
    "sections are not moved across block boundaries.",
    "Only the thirty-three explicit netlist blocks are in the main count; the "
    "full machine (registers, memory, ROM, buffers, connectors) is not.",
    "Alternatives are separate structural options and are never added to "
    "totals.",
    "K565RU5 uses 50 one-bit planes for 32Kx50; half of each 64Kx1 depth "
    "is unused at 32K words.",
    "Subsystem unit assignment uses the first register_map owner and is a "
    "logical grouping, not a physical board layout.",
    "No power or price is derived from gate equivalents or from "
    "non-passport data.",
    "Register storage bits are reported as inventory only and are not "
    "converted to flip-flop or latch packages.",
)


def _unmodelled():
    rows = [
        f"{item['id']} ({item['kind']}): {item['notes']}"
        for item in _blocks_without_explicit_netlist()
    ]
    rows.extend(register_netlist.UNMODELLED)
    rows.extend((
        "package/electrical BOM: pinout, fan-out, power, board wiring, "
        "connectors and thermal design",
        "register storage package allocation: no DFF/latch part selected",
        "DRAM AC, refresh and physical memory organization",
    ))
    return rows


def build_bom(spec_dir=None, blocks=None, registers=None):
    """Build a deterministic ``besm6-bom-v1`` document from real registries.

    ``blocks`` and ``registers`` may be supplied by tests, but the defaults
    call ``machine_netlist.collect()`` and ``register_netlist.collect()``.
    """
    if blocks is None:
        blocks = machine_netlist.collect()
    if registers is None:
        registers = register_netlist.collect()
    specs = _specs(spec_dir)

    sections_per_package = machine_netlist.SECTIONS_PER_PACKAGE
    sections_used = sum(entry["nand_gates"] for entry in blocks)
    packages = sum(entry["packages"] for entry in blocks)
    spare_sections = packages * sections_per_package - sections_used
    if spare_sections < 0:
        raise ValueError("Package allocation is smaller than used sections")

    # The main item follows the registry's functional package (KR1554LA3);
    # the K155LA3 spec stays available only as a historical comparison.
    main_spec = spec_for_part(specs, machine_netlist.PACKAGE_PART)
    main_sources = _sources(main_spec) + list(_COUNT_SOURCES)
    reference_packages = sum(
        entry["packages"] for entry in blocks if not entry["owners"])
    main_item = {
        "part": machine_netlist.PACKAGE_PART,
        "designation": _designation(main_spec),
        "package": _package(main_spec),
        "quantity": packages,
        "sections_used": sections_used,
        "sections_per_package": sections_per_package,
        "spare_sections": spare_sections,
        "boards": _boards(blocks),
        "power_mw": _power_mw(main_spec),
        "confidence": main_spec.confidence,
        # The quantity/section fields come from the explicit netlist, which
        # is this project's primary artifact.  The part-level package/power
        # fields remain secondary and are reported in ``notes``.
        "source_quality": "primary",
        "sources": _unique(main_sources),
        "notes": (
            "Quantity/sections from machine_netlist.collect(): per-block "
            f"ceil(NAND/4), {sections_used} sections used plus "
            f"{spare_sections} spare in {packages} packages. "
            f"{reference_packages} packages are separate reference circuits "
            "without a board owner. Package and power data are secondary; "
            "no pinout, fan-out, delay or power claim is made here."
        ),
    }

    register_section = _register_section(registers)
    alternatives = _alternatives(specs)

    all_sources = list(main_item["sources"])
    for alt in alternatives:
        all_sources.extend(alt["sources"])
    all_sources.extend(_COUNT_SOURCES)

    document = {
        "schema": SCHEMA,
        "generated_from": GENERATED_FROM,
        "design": DESIGN,
        "items": [main_item],
        "subsystems": _subsystem_rows(blocks),
        "registers": register_section,
        "totals": {
            "packages": packages,
            "sections_used": sections_used,
            "spare_sections": spare_sections,
            "power_w": None,
            "power_status": "not_specified",
            "cost_rub": {"min": None, "typ": None, "max": None},
            "cost_status": "not_specified",
        },
        "alternatives": alternatives,
        "unknowns": _known_unknowns(registers, len(blocks)),
        "assumptions": list(_ASSUMPTIONS),
        "unmodelled": _unmodelled(),
        "sources": _unique(all_sources),
    }

    # Guard the schema values without promoting any count to a passport.
    for item in document["items"]:
        if item["confidence"] not in CONFIDENCE:
            raise ValueError(f"Invalid confidence: {item['confidence']}")
        if item["source_quality"] not in SOURCE_QUALITY:
            raise ValueError(
                f"Invalid source_quality: {item['source_quality']}")
        if item["power_mw"] is not None and item["confidence"] != "verified":
            raise ValueError("Power emitted without a verified passport")
    for alt in document["alternatives"]:
        for item in alt["items"]:
            if item["confidence"] not in CONFIDENCE:
                raise ValueError(f"Invalid confidence: {item['confidence']}")
            if item["source_quality"] not in SOURCE_QUALITY:
                raise ValueError(
                    f"Invalid source_quality: {item['source_quality']}")
            if item["power_mw"] is not None and item["confidence"] != "verified":
                raise ValueError("Power emitted without a verified passport")
    return document


def export(path, bom=None):
    """Write ``bom.json`` create-only; an existing file is never overwritten.

    The document is deterministic and contains no timestamp. ``path.open("x")``
    raises ``FileExistsError`` on a repeated export.
    """
    if bom is None:
        bom = build_bom()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(bom, ensure_ascii=False, indent=2, sort_keys=True)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(text + "\n")
    return path


def main():
    print(json.dumps(build_bom(), ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
