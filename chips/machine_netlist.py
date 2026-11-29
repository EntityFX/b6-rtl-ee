"""Explicit-netlist registry for the BESM-6 machine blocks.

Every row is measured from the real ``netlist.Circuit`` objects that the block
modules build; nothing is copied from a hand-maintained grand total.  The
registry only describes functional NAND graphs: there are no gate delays,
pinout data, power figures or board-qualified electrical properties.

Integration status has three explicit values:

``integrated``
    The block and its registers participate in ``machine_core.BlockMachine``.
    Some of the explicit circuits are still observation paths beside a fast
    integer formula; the per-block note says which path executes.
``observe-only``
    The block is attached to the machine but deliberately records/observes
    only; it never drives guest-visible semantics.
``separate``
    The netlist is a standalone reference/helper that BlockMachine does not
    instantiate (for example the S4 register primitive and the floating
    alignment helper).

Blocks with no explicit netlist at all are listed separately so a BOM never
silently treats them as zero-gate hardware.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from address_unit import AddressUnit  # noqa: E402
from alu_block import AluBlock  # noqa: E402
from clock_reset_netlist import (  # noqa: E402
    build_circuit as build_clock_reset_circuit,
)
from console_io_netlist import (  # noqa: E402
    build_circuit as build_console_io_circuit,
)
from control_store_decoder_netlist import (  # noqa: E402
    build_circuit as build_control_store_decoder_circuit,
)
from decode_block import DecodeBlock  # noqa: E402
from extracode_decode_netlist import (  # noqa: E402
    build_circuit as build_extracode_decode_circuit,
)
from instruction_event_netlist import (  # noqa: E402
    build_circuit as build_instruction_event_circuit,
)
from interrupt_controller_netlist import (  # noqa: E402
    build_circuit as build_interrupt_controller_circuit,
)
from interrupt_delivery_netlist import (  # noqa: E402
    build_circuit as build_interrupt_delivery_circuit,
)
from memory_arbiter_netlist import (  # noqa: E402
    build_circuit as build_memory_arbiter_circuit,
)
from mass_storage_netlist import (  # noqa: E402
    build_circuit as build_mass_storage_circuit,
)
from memory_buffers_netlist import (  # noqa: E402
    build_circuit as build_memory_buffers_circuit,
)
from memory_refresh_netlist import (  # noqa: E402
    build_circuit as build_memory_refresh_circuit,
)
from floating_arithmetic_netlist import (  # noqa: E402
    build_circuit as build_floating_arithmetic_circuit,
)
from floating_block import FloatingAligner  # noqa: E402
from frontend import FetchUnit  # noqa: E402
from memory_block import PageMap  # noqa: E402
from microcode_block import MicrocodeBlock  # noqa: E402
from netlist import Circuit  # noqa: E402
from panel_block_netlist import (  # noqa: E402
    build_circuit as build_panel_block_circuit,
)
from pipeline_block import BakBrzBlock  # noqa: E402
from pipeline_control_netlist import (  # noqa: E402
    build_circuit as build_pipeline_control_circuit,
)
from error_control_netlist import (  # noqa: E402
    build_circuit as build_error_control_circuit,
)
from event_loop_netlist import (  # noqa: E402
    build_circuit as build_event_loop_circuit,
)
from extracode_dispatch_netlist import (  # noqa: E402
    build_circuit as build_extracode_dispatch_circuit,
)
from hardware_io_path_netlist import (  # noqa: E402
    build_circuit as build_hardware_io_path_circuit,
)
from protection_decision_netlist import (  # noqa: E402
    build_circuit as build_protection_decision_circuit,
)
from sequential import GateRegister  # noqa: E402
from supervisor_block import SupervisorBlock  # noqa: E402
from timer_block_netlist import (  # noqa: E402
    build_circuit as build_timer_block_circuit,
)
from uvu_block import UvuBlock  # noqa: E402
from uvu_transfer_netlist import (  # noqa: E402
    build_circuit as build_uvu_transfer_circuit,
)
from vcore_netlist import build_circuit as build_vcore_circuit  # noqa: E402

SCHEMA = "besm6-machine-netlist-registry-v1"
PACKAGE_PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4
STATUSES = ("integrated", "observe-only", "separate")

# Modules that are deliberately behavioural/logical and expose no explicit
# Circuit.  ``uvu_transfer`` is called out first because it is a real machine
# block whose transfer engine is not a netlist.
BLOCKS_WITHOUT_NETLIST = (
    {
        "id": "uvu_transfer",
        "module": "chips.uvu_transfer",
        "kind": "logical transfer engine",
        "notes": "channel/DMA engine for disk and drum; no explicit NAND circuit",
    },
    {
        "id": "block_io",
        "module": "chips.block_io",
        "kind": "logical hosted I/O",
        "notes": "extracode dispatch and hosted services; no explicit NAND circuit",
    },
    {
        "id": "decoder",
        "module": "chips.decoder",
        "kind": "ISA oracle",
        "notes": "mnemonic/field decoder used as the Python oracle; no NAND graph",
    },
    {
        "id": "floating",
        "module": "chips.floating",
        "kind": "behavioural arithmetic",
        "notes": "FloatingAlu executes in Python; alignment netlists live in floating_block",
    },
    {
        "id": "register_map",
        "module": "chips.register_map",
        "kind": "logical inventory",
        "notes": "register ownership/width metadata only; storage comes from callers",
    },
    {
        "id": "machine_core",
        "module": "chips.machine_core",
        "kind": "integration",
        "notes": "BlockMachine wiring and executor; owns no explicit netlist",
    },
    {
        "id": "drum",
        "module": "chips.drum",
        "kind": "logical media",
        "notes": "drum image helper; no explicit NAND circuit",
    },
    {
        "id": "vcore",
        "module": "chips.vcore",
        "kind": "logical arithmetic",
        "notes": "operation codes and folded arithmetic primitives",
    },
    {
        "id": "candidate_models",
        "module": "chips.candidate_models",
        "kind": "behavioural models",
        "notes": "folded ALU/RU5 reference models, not gate graphs",
    },
    {
        "id": "timer_block",
        "module": "chips.timer_block",
        "kind": "logical timer",
        "notes": "functional timer scheduling; no netlist",
    },
    {
        "id": "clock_reset",
        "module": "chips.clock_reset",
        "kind": "logical control",
        "notes": "clock/reset contracts; no netlist",
    },
    {
        "id": "error_control",
        "module": "chips.error_control",
        "kind": "logical control",
        "notes": "error/control checking model; no netlist",
    },
    {
        "id": "memory_refresh",
        "module": "chips.memory_refresh",
        "kind": "logical memory control",
        "notes": "refresh scheduler; DRAM timing and RAS/CAS remain unmodelled",
    },
    {
        "id": "pipeline_control",
        "module": "chips.pipeline_control",
        "kind": "logical control",
        "notes": "staged pipeline control model; no explicit netlist",
    },
    {
        "id": "console_io",
        "module": "chips.console_io",
        "kind": "logical I/O",
        "notes": "console/paper/tape devices; no netlist",
    },
    {
        "id": "disk_format",
        "module": "chips.disk_format",
        "kind": "logical media",
        "notes": "disk image format helpers; no netlist",
    },
)


@dataclass(frozen=True)
class BlockSpec:
    """Static metadata plus the builder that creates the real block."""

    id: str
    title: str
    module: str
    builder_name: str
    builder: object
    status: str
    owners: tuple
    notes: str


def _build_decode():
    block = DecodeBlock()
    return block, (block.circuit,)


def _build_supervisor():
    block = SupervisorBlock()
    return block, (block.circuit,)


def _build_pipeline():
    block = BakBrzBlock()
    return block, (block.circuit,)


def _build_microcode():
    block = MicrocodeBlock()
    return block, (block.circuit,)


def _build_uvu():
    block = UvuBlock()
    return block, (block.circuit,)


def _build_alu():
    block = AluBlock()
    return block, (block.circuit,)


def _build_memory():
    block = PageMap()
    return block, (block.circuit,)


def _build_address():
    block = AddressUnit()
    return block, (block.circuit,)


def _build_fetch():
    block = FetchUnit()
    return block, (block.circuit, block.kh_circuit)


def _build_sequential():
    block = GateRegister(width=6)
    return block, (block.circuit,)


def _build_floating():
    block = FloatingAligner()
    return block, (block.compare_circuit, block.flags_circuit,
                   block.shift_circuit)


def _build_control_store_decoder():
    circuit = build_control_store_decoder_circuit()
    return circuit, (circuit,)


def _build_protection_decision():
    circuit = build_protection_decision_circuit()
    return circuit, (circuit,)


def _build_memory_arbiter():
    circuit = build_memory_arbiter_circuit()
    return circuit, (circuit,)


def _build_interrupt_delivery():
    circuit = build_interrupt_delivery_circuit()
    return circuit, (circuit,)


def _build_extracode_decode():
    circuit = build_extracode_decode_circuit()
    return circuit, (circuit,)


def _build_instruction_event():
    circuit = build_instruction_event_circuit()
    return circuit, (circuit,)


def _build_interrupt_controller():
    circuit = build_interrupt_controller_circuit()
    return circuit, (circuit,)


def _build_pipeline_control():
    circuit = build_pipeline_control_circuit()
    return circuit, (circuit,)


def _build_memory_refresh():
    circuit = build_memory_refresh_circuit()
    return circuit, (circuit,)


def _build_clock_reset():
    circuit = build_clock_reset_circuit()
    return circuit, (circuit,)


def _build_error_control():
    circuit = build_error_control_circuit()
    return circuit, (circuit,)


def _build_timer_block():
    circuit = build_timer_block_circuit()
    return circuit, (circuit,)


def _build_console_io():
    circuit = build_console_io_circuit()
    return circuit, (circuit,)


def _build_memory_buffers():
    circuit = build_memory_buffers_circuit()
    return circuit, (circuit,)


def _build_panel_block():
    circuit = build_panel_block_circuit()
    return circuit, (circuit,)


def _build_hardware_io_path():
    circuit = build_hardware_io_path_circuit()
    return circuit, (circuit,)


def _build_event_loop():
    circuit = build_event_loop_circuit()
    return circuit, (circuit,)


def _build_extracode_dispatch():
    circuit = build_extracode_dispatch_circuit()
    return circuit, (circuit,)


def _build_mass_storage():
    circuit = build_mass_storage_circuit()
    return circuit, (circuit,)


def _build_uvu_transfer():
    circuit = build_uvu_transfer_circuit()
    return circuit, (circuit,)


def _build_floating_arithmetic():
    circuit = build_floating_arithmetic_circuit()
    return circuit, (circuit,)


def _build_vcore():
    circuit = build_vcore_circuit()
    return circuit, (circuit,)


BLOCK_SPECS = (
    BlockSpec(
        "decode", "Instruction decode and opcode table",
        "chips.decode_block", "DecodeBlock()", _build_decode, "integrated",
        ("cu.decode",),
        "NAND field extraction drives decode(); opcode ROM packages are not selected",
    ),
    BlockSpec(
        "supervisor", "Modes, traps, returns, watches and interrupt latch",
        "chips.supervisor_block", "SupervisorBlock()", _build_supervisor,
        "integrated",
        ("cu.supervisor", "interrupt.main"),
        "Attached to BlockMachine; combinational watch/stop/saved networks are not on every step",
    ),
    BlockSpec(
        "pipeline", "БАК queue and БРЗ deferred store buffer",
        "chips.pipeline_block", "BakBrzBlock()", _build_pipeline, "integrated",
        ("au.queue", "memory.store"),
        "Queue prerequisites and BRZ space are evaluated on real machine operations",
    ),
    BlockSpec(
        "microcode", "Control-word microsequencer",
        "chips.microcode_block", "MicrocodeBlock()", _build_microcode,
        "observe-only", ("cu.microcode",),
        "UCOMMAND records each issued instruction; it grants no real RPK/PVR/SPOP/IZOP",
    ),
    BlockSpec(
        "uvu", "УВУ extracode decoder, interrupt arbitration and port nets",
        "chips.uvu_block", "UvuBlock()", _build_uvu, "observe-only",
        ("io.interrupt",),
        "Records E70 words and port accesses; no device is driven and no transfer runs",
    ),
    BlockSpec(
        "alu", "52-bit explicit NAND adder/subtractor",
        "chips.alu_block", "AluBlock()", _build_alu, "integrated",
        ("au.datapath",),
        "Folded datapath remains the execution path; the 52-bit NAND graph is the gate reference",
    ),
    BlockSpec(
        "memory_mapping", "32-page map and protection mux",
        "chips.memory_block", "PageMap()", _build_memory, "integrated",
        ("memory.mapping",),
        "Fast translate/is_protected executes; the NAND mux is observed and cross-checked",
    ),
    BlockSpec(
        "address", "M0-M15, C/ApplyC and effective-address adder",
        "chips.address_unit", "AddressUnit()", _build_address, "integrated",
        ("cu.address",),
        "Fast integer formula executes; the 15-bit NAND network is an observation path",
    ),
    BlockSpec(
        "fetch", "Half-word selection and K/H next-state",
        "chips.frontend", "FetchUnit()", _build_fetch, "integrated",
        ("cu.fetch",),
        "Two independent circuits: half-word mux plus K/H increment and branch",
    ),
    BlockSpec(
        "sequential_register6", "Generic 6-bit load/hold/clear register primitive",
        "chips.sequential", "GateRegister(width=6)", _build_sequential,
        "separate", (),
        "S4 next-state experiment; BlockMachine does not instantiate it",
    ),
    BlockSpec(
        "floating", "Exponent compare, mantissa flags and 41-bit barrel shifter",
        "chips.floating_block", "FloatingAligner()", _build_floating,
        "separate", ("au.datapath",),
        "Three independent circuits; FloatingAlu arithmetic itself is logical, not this netlist",
    ),
    BlockSpec(
        "control_store_decoder_netlist",
        "NAND decoder for the 320-entry control store",
        "chips.control_store_decoder_netlist", "build_circuit()",
        _build_control_store_decoder, "separate", ("cu.control_store",),
        "Reference decoder cross-checked against all 320 project words; no "
        "historical microprogram or K573 ROM part is claimed",
    ),
    BlockSpec(
        "protection_decision_netlist",
        "NAND decision network for RZ/RP/M17 protection faults",
        "chips.protection_decision_netlist", "build_circuit()",
        _build_protection_decision, "separate", ("memory.protection",),
        "Observe-only decision graph; canonical ProtectionBlock remains the "
        "executor and the shared bank is restored after each case",
    ),
    BlockSpec(
        "memory_arbiter_netlist",
        "NAND grant and store-buffer publication network",
        "chips.memory_arbiter_netlist", "build_circuit()",
        _build_memory_arbiter, "separate", ("memory.subsystem",),
        "Reference arbiter over the one existing memory bank; no RAS/CAS, "
        "nanoseconds or second memory array",
    ),
    BlockSpec(
        "interrupt_delivery_netlist",
        "NAND vector/stop/entry network for internal interrupt delivery",
        "chips.interrupt_delivery_netlist", "build_circuit()",
        _build_interrupt_delivery, "separate", ("interrupt.delivery",),
        "Only vector 0x140 is admitted; 0x141 is unsupported, ack/retain stays "
        "with InterruptController and no guest handler runs",
    ),
    BlockSpec(
        "extracode_decode_netlist",
        "NAND classification of the hosted E70/E74 extracode boundary",
        "chips.extracode_decode_netlist", "build_circuit()",
        _build_extracode_decode, "separate", ("io.profile",),
        "Reference classification only; BlockIo, host files, tape and guest "
        "handlers are not imported or substituted",
    ),
    BlockSpec(
        "instruction_event_netlist",
        "NAND datapath/sequence slice for six integer instructions",
        "chips.instruction_event_netlist", "build_circuit()",
        _build_instruction_event, "separate", ("cu.equivalence",),
        "Reads the shared bank and proposes writes for a+x, a-x, ita, vjm, xta "
        "and xtr; all other opcodes are rejected",
    ),
    BlockSpec(
        "interrupt_controller_netlist",
        "NAND arbiter for main, peripheral and external interrupt requests",
        "chips.interrupt_controller_netlist", "build_circuit()",
        _build_interrupt_controller, "separate", ("interrupt.main",),
        "Reference masks/ack/vector network; wired priority is an assumption, "
        "no guest handler or device I/O is executed",
    ),
    BlockSpec(
        "pipeline_control_netlist",
        "NAND valid/ready, stall/flush and register scoreboard lattice",
        "chips.pipeline_control_netlist", "build_circuit()",
        _build_pipeline_control, "separate", ("s4.pipeline",),
        "Reference control signals at logical steps; Basket/Brz pulses and "
        "command words are not replaced",
    ),
    BlockSpec(
        "memory_refresh_netlist",
        "NAND refresh scheduling and grant network for one memory bank",
        "chips.memory_refresh_netlist", "build_circuit()",
        _build_memory_refresh, "separate", ("memory.refresh",),
        "8x64 logical refresh rows and logical grant ticks only; MemoryBlock "
        "remains the sole data owner, no RAS/CAS or K565RU5 claims",
    ),
    BlockSpec(
        "clock_reset_netlist",
        "NAND phase/clock-enable/reset sequencing network",
        "chips.clock_reset_netlist", "build_circuit()",
        _build_clock_reset, "separate", ("clk.reset",),
        "Logical phase order and reset hold/release only; no quartz, divider, "
        "frequency, ns or second scheduler",
    ),
    BlockSpec(
        "error_control_netlist",
        "NAND arithmetic-error latching, completion policy and cause network",
        "chips.error_control_netlist", "build_circuit()",
        _build_error_control, "separate", ("au.error",),
        "One combinational transition; ArithmeticErrorControl remains the "
        "state owner and no guest handler runs",
    ),
    BlockSpec(
        "timer_block_netlist",
        "NAND timer start/stop/rearm and slow-clock pulse network",
        "chips.timer_block_netlist", "build_circuit()",
        _build_timer_block, "separate", ("io.timer",),
        "Logical tick domains with a 2-bit pulse phase; full counter stays "
        "with TimerBlock, no wall clock or host timer",
    ),
    BlockSpec(
        "console_io_netlist",
        "NAND console/printer/paper-tape/serial FIFO and readiness network",
        "chips.console_io_netlist", "build_circuit()",
        _build_console_io, "separate", ("io.console",),
        "Logical 4x8 FIFO boundaries and order only; host devices, files, "
        "wrap adapters and physical character time are unmodelled",
    ),
    BlockSpec(
        "memory_buffers_netlist",
        "NAND BRCH/BRS/BAS grant, tag and replacement network",
        "chips.memory_buffers_netlist", "build_circuit()",
        _build_memory_buffers, "separate", ("memory.buffers",),
        "MemoryBuffers remains the sole cell owner; 0x7FFF is an empty tag "
        "and conflict/equal-rank rules are declared assumptions",
    ),
    BlockSpec(
        "panel_block_netlist",
        "NAND panel controls, debounce and register-lamp network",
        "chips.panel_block_netlist", "build_circuit()",
        _build_panel_block, "separate", ("panel",),
        "Logical scans and one-hot debounce only; physical switches, RC, "
        "lamp drive and electrical pinout are absent",
    ),
    BlockSpec(
        "hardware_io_path_netlist",
        "NAND classification of E70/E74 hardware I/O and raw callbacks",
        "chips.hardware_io_path_netlist", "build_circuit()",
        _build_hardware_io_path, "separate", ("io.hardware",),
        "Reference classification with explicit unit refusals; BlockIo, "
        "DubnaIO, host files and guest handlers are not substituted",
    ),
    BlockSpec(
        "event_loop_netlist",
        "NAND equal-time ordering, delta steps and past-event refusal",
        "chips.event_loop_netlist", "build_circuit()",
        _build_event_loop, "separate", ("simulation.event",),
        "Canonical EventLoop owns time and queue; reset is a fresh private "
        "instance and no wall clock or second scheduler is introduced",
    ),
    BlockSpec(
        "extracode_dispatch_netlist",
        "NAND supported/unsupported extracode decision network",
        "chips.extracode_dispatch_netlist", "build_circuit()",
        _build_extracode_dispatch, "separate", ("io.extracode",),
        "Explicit refusals for unhosted opcodes and unit bounds; guest "
        "handlers and the S7 hosted path are unchanged",
    ),
    BlockSpec(
        "mass_storage_netlist",
        "NAND E70 disk/drum unit and service/data exchange network",
        "chips.mass_storage_netlist", "build_circuit()",
        _build_mass_storage, "separate", ("storage.mass",),
        "Reference facade decisions only; MassStorage owns the media state, "
        "host files, mounts, real seek/ECC and guest handlers are absent",
    ),
    BlockSpec(
        "uvu_transfer_netlist",
        "NAND УВУ channel/unit transfer planning network",
        "chips.uvu_transfer_netlist", "build_circuit()",
        _build_uvu_transfer, "separate", ("io.transfer",),
        "Order-preserving pending plans are observed; UvuTransfer stays the "
        "sole executor and no host device or guest transport is introduced",
    ),
    BlockSpec(
        "floating_arithmetic_netlist",
        "NAND exponent/mantissa order, normalisation and flag network",
        "chips.floating_arithmetic_netlist", "build_circuit()",
        _build_floating_arithmetic, "separate", ("au.datapath",),
        "FloatingAlu owns results and state; the three aligner circuits are "
        "not duplicated, and bias 64 plus saturated alignment are assumptions",
    ),
    BlockSpec(
        "vcore_netlist",
        "NAND ADD/SUB/REVSUB/PASS/AND/OR/XOR primitive network",
        "chips.vcore_netlist", "build_circuit()",
        _build_vcore, "separate", ("au.arithmetic",),
        "GateCore/VRegister and au.datapath remain the state owners; X/Z stay "
        "unknown and the ALU options are not replaced",
    ),
)

_SPECS_BY_ID = {spec.id: spec for spec in BLOCK_SPECS}
if len(_SPECS_BY_ID) != len(BLOCK_SPECS):
    raise ValueError("Duplicate machine netlist block id")


def _circuit_record(circuit):
    resources = circuit.resources()
    return {
        "name": circuit.name,
        "nand_gates": resources["nand_gates"],
        "packages": resources["quad_nand_packages"],
        "max_logic_depth": resources["max_logic_depth"],
        "max_internal_input_loads": resources["max_internal_input_loads"],
    }


def _collect_one(spec):
    block, circuits = spec.builder()
    if not isinstance(circuits, tuple) or not circuits:
        raise TypeError(f"{spec.id}: builder returned no circuits")
    for circuit in circuits:
        if not isinstance(circuit, Circuit):
            raise TypeError(f"{spec.id}: builder returned a non-Circuit")
    parts = [circuit.resources() for circuit in circuits]
    nand_gates = sum(part["nand_gates"] for part in parts)
    packages = sum(part["quad_nand_packages"] for part in parts)
    depth = max(part["max_logic_depth"] for part in parts)
    if sum(part["quad_nand_packages"] for part in parts) * SECTIONS_PER_PACKAGE < nand_gates:
        raise AssertionError(f"{spec.id}: package allocation is inconsistent")
    return {
        "id": spec.id,
        "title": spec.title,
        "module": spec.module,
        "builder": spec.builder,
        "builder_name": spec.builder_name,
        "block": block,
        "circuits": circuits,
        "circuit": circuits[0] if len(circuits) == 1 else tuple(circuits),
        "nand_gates": nand_gates,
        "packages": packages,
        "unused_nand_sections":
            packages * SECTIONS_PER_PACKAGE - nand_gates,
        "depth": depth,
        "status": spec.status,
        "owners": spec.owners,
        "notes": spec.notes,
    }


def collect():
    """Build and measure one fresh registry row per explicit-netlist block.

    Counts are derived from ``Circuit.resources()`` of the freshly built
    circuits, never from a stored total.  Calling ``collect()`` twice yields
    independent block/circuit instances with equal measurements.
    """
    blocks = [_collect_one(spec) for spec in BLOCK_SPECS]
    ids = [entry["id"] for entry in blocks]
    if len(ids) != len(set(ids)):
        raise AssertionError("Duplicate block id in collected registry")
    return blocks


def _totals(blocks):
    nand_gates = sum(entry["nand_gates"] for entry in blocks)
    packages = sum(entry["packages"] for entry in blocks)
    return {
        "blocks": len(blocks),
        "circuits": sum(len(entry["circuits"]) for entry in blocks),
        "nand_gates": nand_gates,
        "packages": packages,
        "unused_nand_sections":
            packages * SECTIONS_PER_PACKAGE - nand_gates,
        "max_logic_depth": max(entry["depth"] for entry in blocks),
    }


def summary(blocks=None):
    """Machine totals, per-status counts and the no-netlist inventory."""
    if blocks is None:
        blocks = collect()
    status_counts = Counter(entry["status"] for entry in blocks)
    return {
        **(_totals(blocks)),
        "status_counts": {
            status: status_counts.get(status, 0) for status in STATUSES
        },
        "package_part": PACKAGE_PART,
        "sections_per_package": SECTIONS_PER_PACKAGE,
        "per_block": [
            {
                "id": entry["id"],
                "status": entry["status"],
                "nand_gates": entry["nand_gates"],
                "packages": entry["packages"],
                "depth": entry["depth"],
            }
            for entry in blocks
        ],
        "blocks_without_netlist": [dict(item) for item in BLOCKS_WITHOUT_NETLIST],
        "scope": "functional NAND package allocation; not an electrical BOM",
    }


def _export_blocks(blocks):
    return [
        {
            "id": entry["id"],
            "title": entry["title"],
            "module": entry["module"],
            "builder": entry["builder_name"],
            "status": entry["status"],
            "owners": list(entry["owners"]),
            "notes": entry["notes"],
            "circuits": [_circuit_record(circuit)
                          for circuit in entry["circuits"]],
            "nand_gates": entry["nand_gates"],
            "packages": entry["packages"],
            "unused_nand_sections": entry["unused_nand_sections"],
            "depth": entry["depth"],
        }
        for entry in blocks
    ]


def export(path, blocks=None):
    """Write a new JSON registry; an existing file is never overwritten.

    The document is deterministic and contains no build timestamp.
    ``path.open("x")`` makes a repeated export raise ``FileExistsError``.
    """
    if blocks is None:
        blocks = collect()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    document = {
        "schema": SCHEMA,
        "package_part": PACKAGE_PART,
        "sections_per_package": SECTIONS_PER_PACKAGE,
        "blocks": _export_blocks(blocks),
        "totals": _totals(blocks),
        "status_counts": summary(blocks)["status_counts"],
        "blocks_without_netlist": [dict(item) for item in BLOCKS_WITHOUT_NETLIST],
        "scope": "functional NAND package allocation; not an electrical BOM",
    }
    text = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(text + "\n")
    return path


def report(blocks=None):
    """Human-readable registry and BOM-ready structure summary."""
    if blocks is None:
        blocks = collect()
    totals = _totals(blocks)
    status_counts = Counter(entry["status"] for entry in blocks)
    lines = [
        "BESM-6 explicit netlist registry",
        f"schema: {SCHEMA}",
        (f"blocks: {totals['blocks']}  circuits: {totals['circuits']}  "
         f"NAND: {totals['nand_gates']}  packages: {totals['packages']} "
         f"({PACKAGE_PART}, {SECTIONS_PER_PACKAGE} sections)  "
         f"unused sections: {totals['unused_nand_sections']}  "
         f"max depth: {totals['max_logic_depth']}"),
        "status: " + "  ".join(
            f"{status}={status_counts.get(status, 0)}" for status in STATUSES),
        "",
        f"{'id':22} {'status':12} {'NAND':>5} {'pkg':>4} {'depth':>5}  circuits",
    ]
    for entry in blocks:
        circuit_names = ", ".join(circuit.name for circuit in entry["circuits"])
        lines.append(
            f"{entry['id']:22} {entry['status']:12} "
            f"{entry['nand_gates']:5d} {entry['packages']:4d} "
            f"{entry['depth']:5d}  {circuit_names}")
        if entry["owners"]:
            lines.append(f"  owners: {', '.join(entry['owners'])}")
        lines.append(f"  note: {entry['notes']}")
    lines.extend((
        "",
        "BOM totals (sum of per-block package allocations):",
        f"  {PACKAGE_PART}: {totals['packages']} packages, "
        f"{totals['nand_gates']} NAND gates, "
        f"{totals['unused_nand_sections']} unused sections",
        "",
        "Blocks without explicit netlist (not counted as zero-gate hardware):",
    ))
    for item in BLOCKS_WITHOUT_NETLIST:
        lines.append(f"  - {item['id']} ({item['kind']}): {item['notes']}")
    lines.extend((
        "",
        "Scope: functional four-NAND package allocation only; no pinout, gate",
        "delays, power, routing or electrical qualification is claimed.",
    ))
    return "\n".join(lines) + "\n"


def main():
    print(report())


if __name__ == "__main__":
    main()
