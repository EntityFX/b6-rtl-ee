"""Full-machine block registry: explicit netlists, logical blocks and gaps.

The existing :mod:`machine_netlist` registry measures the thirty-three explicit
NAND circuits (eleven earlier blocks, six wave-5, six wave-6, six wave-7 and
four wave-8 reference netlists) and separately names the blocks that have no
netlist.  It deliberately
does not describe the newer logical blocks (panel, interrupt arbiter, hardware
I/O path, event loop, extracode dispatcher, coverage scan) nor the no-netlist
``memory_buffers`` storage owner discovered by :mod:`register_audit`.

This module is a *registry*, not a second netlist builder.  It imports
:mod:`machine_netlist` and reuses its freshly built rows byte-for-byte for the
explicit part.  Every other row is inventory only:

* ``gates`` and ``packages`` are ``None`` for a logical block.  A logical
  module is never converted into zero-gate hardware and never enters the NAND
  or package totals.
* a logical row still records its owner, source module, real test files and an
  explicit ``unmodelled`` list, so a BOM cannot silently omit it.
* register storage comes from :mod:`register_netlist` as inventory only.  No
  DFF/latch package count is invented, and the gate-level register twins in
  :mod:`register_twin` remain a local behavioural cross-check rather than a
  package or passport claim.

Status meanings
---------------

``integrated`` / ``observe-only`` / ``separate``
    Taken unchanged from :mod:`machine_netlist` for explicit circuits.
``no-netlist``
    A block declared in ``machine_netlist.BLOCKS_WITHOUT_NETLIST``: a real
    logical module/engine, but no explicit NAND circuit.
``logical``
    A logical block registered by this module (including the ``memory_buffers``
    storage owner) that has no explicit NAND circuit.

``netlist`` is independently ``"explicit"`` or ``"none"``.  This keeps the
"netlist presence" question separate from the functional integration status.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import machine_netlist  # noqa: E402
import register_netlist  # noqa: E402

SCHEMA = "besm6-full-machine-netlist-v2"

PACKAGE_PART = machine_netlist.PACKAGE_PART
SECTIONS_PER_PACKAGE = machine_netlist.SECTIONS_PER_PACKAGE

STATUSES = (
    "integrated",
    "observe-only",
    "separate",
    "logical",
    "no-netlist",
)
EXPLICIT_STATUSES = tuple(machine_netlist.STATUSES)
NETLIST_KINDS = ("explicit", "none")

SCOPE = (
    "full-machine block inventory: explicit NAND circuits plus logical and "
    "no-netlist blocks; not an electrical BOM"
)

# Every explicit block must have a real test reference and an explicit
# unmodelled note.  Missing metadata raises instead of silently dropping a
# block from the full-machine inventory.
_EXPLICIT_TESTS = {
    "decode": ("tests/test_decode_block.py", "tests/test_block_integration.py"),
    "supervisor": ("tests/test_supervisor_block.py",
                   "tests/test_block_integration.py"),
    "pipeline": ("tests/test_pipeline_block.py",
                 "tests/test_block_integration.py"),
    "microcode": ("tests/test_microcode_block.py",
                  "tests/test_block_integration.py"),
    "uvu": ("tests/test_uvu_block.py", "tests/test_block_integration.py"),
    "alu": ("tests/test_alu_block.py", "tests/test_block_integration.py"),
    "memory_mapping": ("tests/test_memory_block.py",
                       "tests/test_block_integration.py"),
    "address": ("tests/test_address_unit.py", "tests/test_block_integration.py"),
    "fetch": ("tests/test_frontend.py", "tests/test_block_integration.py"),
    "sequential_register6": ("tests/test_sequential.py",),
    "floating": ("tests/test_floating_block.py",),
    "control_store_decoder_netlist": (
        "tests/test_control_store_decoder_netlist.py",),
    "protection_decision_netlist": (
        "tests/test_protection_decision_netlist.py",),
    "memory_arbiter_netlist": ("tests/test_memory_arbiter_netlist.py",),
    "interrupt_delivery_netlist": (
        "tests/test_interrupt_delivery_netlist.py",),
    "extracode_decode_netlist": ("tests/test_extracode_decode_netlist.py",),
    "instruction_event_netlist": ("tests/test_instruction_event_netlist.py",),
    "interrupt_controller_netlist": (
        "tests/test_interrupt_controller_netlist.py",),
    "pipeline_control_netlist": ("tests/test_pipeline_control_netlist.py",),
    "memory_refresh_netlist": ("tests/test_memory_refresh_netlist.py",),
    "clock_reset_netlist": ("tests/test_clock_reset_netlist.py",),
    "error_control_netlist": ("tests/test_error_control_netlist.py",),
    "timer_block_netlist": ("tests/test_timer_block_netlist.py",),
    "console_io_netlist": ("tests/test_console_io_netlist.py",),
    "memory_buffers_netlist": ("tests/test_memory_buffers_netlist.py",),
    "panel_block_netlist": ("tests/test_panel_block_netlist.py",),
    "hardware_io_path_netlist": ("tests/test_hardware_io_path_netlist.py",),
    "event_loop_netlist": ("tests/test_event_loop_netlist.py",),
    "extracode_dispatch_netlist": (
        "tests/test_extracode_dispatch_netlist.py",),
    "mass_storage_netlist": ("tests/test_mass_storage_netlist.py",),
    "uvu_transfer_netlist": ("tests/test_uvu_transfer_netlist.py",),
    "floating_arithmetic_netlist": (
        "tests/test_floating_arithmetic_netlist.py",),
    "vcore_netlist": ("tests/test_vcore_netlist.py",),
}

_EXPLICIT_COMMON_UNMODELLED = (
    "gate and wire propagation delays are not attached to the graph",
    "pinout, fan-out, power, board wiring and electrical BOM are absent",
)

_EXPLICIT_EXTRA_UNMODELLED = {
    "decode": ("opcode ROM packages and microprogram contents are not selected",),
    "supervisor": ("combinational watch/stop/saved networks do not run on every "
                   "logical step",),
    "pipeline": ("RPK/PVR/SPOP/IZOP pulse timing is not modelled",),
    "microcode": ("the real RPK/PVR/SPOP/IZOP strobes are not granted",),
    "uvu": ("no device is driven and no transfer runs from the observation "
            "nets",),
    "alu": ("the folded integer datapath is the execution path; the NAND graph "
            "is a reference",),
    "memory_mapping": ("DRAM RAS/CAS, refresh and physical memory organisation "
                       "are not modelled",),
    "address": ("the fast integer formula executes; the NAND network is an "
                "observation path",),
    "fetch": ("branch refetch policy and gate-level next-state timing are not "
              "modelled",),
    "sequential_register6": ("BlockMachine does not instantiate this standalone "
                             "experiment",),
    "floating": ("FloatingAlu arithmetic is logical; only the aligner circuits "
                 "are explicit",),
    "control_store_decoder_netlist": (
        "historical microprogram and a specific K573 ROM part are not claimed",
        "address counter, clock edges and access time are outside the graph",
    ),
    "protection_decision_netlist": (
        "panel/device I/O and peripheral protection are unmodelled",
        "guest handler, supervisor entry and M23/M26/M27 writes are unmodelled",
    ),
    "memory_arbiter_netlist": (
        "RAS/CAS, bank overlap and K565RU5 passport timing are unmodelled",
        "two deferred writes to one physical address can produce a false "
        "mismatch in the canonical equivalence oracle; tests use distinct "
        "addresses and the canonical module is unchanged",
    ),
    "interrupt_delivery_netlist": (
        "external vector 0x141 is explicitly unsupported",
        "ack/retain, arbitration and guest handler execution stay outside",
    ),
    "extracode_decode_netlist": (
        "host files, tape, BlockIo/DubnaIO and guest handlers are absent",
        "only the hosted E70/E74 boundary is classified, not executed",
    ),
    "instruction_event_netlist": (
        "fetch, stack-pop, floating, extracodes, interrupts and protection are "
        "outside this six-opcode slice",
        "X/Z stay unknown and writes are proposals, not bank mutations",
    ),
    "interrupt_controller_netlist": (
        "main > peripheral > external priority is a declared assumption",
        "device I/O, guest handlers, wired electrical behaviour and masks "
        "outside IRQ_MASK are unmodelled",
    ),
    "pipeline_control_netlist": (
        "RPK/PVR/SPOP/IZOP pulses, command word and BRZ slots stay with "
        "BakBrzBlock",
        "no cycle-accurate stage latency or ns claim",
    ),
    "memory_refresh_netlist": (
        "K565RU5 RAS/CAS, row geometry from a primary passport and ns are absent",
        "DMA is a source label in one FIFO, not a separate port or earlier "
        "request priority",
    ),
    "clock_reset_netlist": (
        "quartz, divider ratio, edge rate, electrical clock tree and ns are absent",
        "reset hold is one-hot 0..8 logical cycles and general clear does not "
        "rewind counters",
    ),
    "error_control_netlist": (
        "guest handler and arithmetic completion timing are unmodelled",
        "only one queued release is assumed; unknown signals are refused",
    ),
    "timer_block_netlist": (
        "wall clock, host timers and calendar ticks are absent",
        "only a 2-bit pulse phase is in the graph; the full counter stays with "
        "TimerBlock",
    ),
    "console_io_netlist": (
        "host devices, files, wrap adapters and guest dispatch are absent",
        "completion/pulse delay ticks and physical character time are not "
        "modelled",
    ),
    "memory_buffers_netlist": (
        "0x7FFF is reserved as an empty tag and equal-rank ties prefer the "
        "larger slot index",
        "MemoryBuffers remains the sole cell owner; fetch admission and "
        "write-back stay with the canonical block",
    ),
    "panel_block_netlist": (
        "physical switches, RC debounce, lamp drive and pinout are absent",
        "one-hot 0..4 logical scan debounce is a project choice, not an "
        "electrical measurement",
    ),
    "hardware_io_path_netlist": (
        "BlockIo, DubnaIO, host files, tape and guest handlers are not "
        "substituted",
        "E70 unit 0/1 is drum and 24..39 is disk; physIo/seek/zone are "
        "explicit refusals",
    ),
    "event_loop_netlist": (
        "no wall clock, host timer or second scheduler is introduced",
        "reset is a fresh private instance; canonical EventLoop has no "
        "time rewind",
    ),
    "extracode_dispatch_netlist": (
        "guest handlers, host I/O and the S7 hosted path are unchanged",
        "unhosted opcode groups and unknown codes are explicit refusals",
    ),
    "mass_storage_netlist": (
        "host files, mounts, real seek/rotation/ECC and guest handlers are "
        "absent",
        "disk units 24..39 and drum units 0/1 are boundaries; physIo, seek, "
        "zone, read-only and unknown media are explicit refusals",
    ),
    "uvu_transfer_netlist": (
        "UvuTransfer remains the sole transfer executor; no host device, "
        "guest handler or second scheduler is introduced",
        "channel/unit bounds, pending order and raw-memory word contracts are "
        "logical; unknown channels and formats are refusals",
    ),
    "floating_arithmetic_netlist": (
        "FloatingAlu owns results and state; the three existing aligner "
        "circuits are not duplicated",
        "bias 64 and saturated exponent differences are declared assumptions; "
        "no ns, frequency or pinout is claimed",
    ),
    "vcore_netlist": (
        "GateCore/VRegister and au.datapath remain state owners; ALU options "
        "are not replaced",
        "X/Z remain unknown and an unknown operation is an explicit refusal",
    ),
}

# Explicit netlist rows that cover a canonical/logical inventory row.  The
# mapping is inventory metadata only: it does not turn a logical row into an
# explicit NAND circuit, does not change explicit-netlist totals, and does not
# remove the canonical row from gaps/inventory.  Keys are logical/canonical row
# ids; values are explicit netlist row ids present in machine_netlist.
LOGICAL_NETLIST_COVERAGE = {
    "clock_reset": "clock_reset_netlist",
    "console_io": "console_io_netlist",
    "control_store": "control_store_decoder_netlist",
    "error_control": "error_control_netlist",
    "event_loop": "event_loop_netlist",
    "extracode_dispatch": "extracode_dispatch_netlist",
    "floating_arithmetic": "floating_arithmetic_netlist",
    "hardware_io_path": "hardware_io_path_netlist",
    "instruction_event": "instruction_event_netlist",
    "interrupt_controller": "interrupt_controller_netlist",
    "interrupt_delivery": "interrupt_delivery_netlist",
    "mass_storage": "mass_storage_netlist",
    "memory_buffers": "memory_buffers_netlist",
    "memory_refresh": "memory_refresh_netlist",
    "memory_subsystem": "memory_arbiter_netlist",
    "panel_block": "panel_block_netlist",
    "pipeline_control": "pipeline_control_netlist",
    "protection": "protection_decision_netlist",
    "timer_block": "timer_block_netlist",
    "uvu_transfer": "uvu_transfer_netlist",
    "vcore": "vcore_netlist",
}

_COVERAGE_BY_NETLIST = {
    netlist_id: logical_id
    for logical_id, netlist_id in LOGICAL_NETLIST_COVERAGE.items()
}


@dataclass(frozen=True)
class LogicalSpec:
    """Static metadata for a block that exposes no explicit NAND circuit."""

    id: str
    source_id: str
    title: str
    module: str
    owner: str
    status: str
    kind: str
    tests: tuple
    unmodelled: tuple
    notes: str


# Metadata for the blocks already declared by machine_netlist.  The id
# ``floating`` collides with the explicit ``floating`` aligner block, so the
# logical arithmetic module is registered as ``floating_arithmetic`` while its
# original registry id is retained in ``source_id``.
_NO_NETLIST_META = {
    "uvu_transfer": {
        "title": "УВУ channel and DMA transfer engine",
        "owner": "io.transfer",
        "tests": ("tests/test_uvu_transfer.py", "tests/test_uvu_adapter.py"),
        "unmodelled": (
            "disk/drum channel timing and electrical handshake",
            "DMA arbitration, seek, rotation and media defects",
            "guest interrupt delivery for a completed transfer",
            "pinout and electrical BOM",
        ),
    },
    "block_io": {
        "title": "Hosted block I/O and extracode services",
        "owner": "io.hosted",
        "tests": ("tests/test_block_io.py",),
        "unmodelled": (
            "hosted services are not a hardware device path",
            "complete E50/E61/E64 protocol coverage",
            "pinout and electrical BOM",
        ),
    },
    "decoder": {
        "title": "ISA mnemonic and field oracle",
        "owner": "isa.decode",
        "tests": ("tests/test_decoder.py", "tests/test_machine_instructions.py"),
        "unmodelled": (
            "instruction field semantics only; there is no NAND graph",
            "microcode ROM contents and opcode-table timing",
            "pinout and electrical BOM",
        ),
    },
    "floating": {
        "title": "Behavioural floating-point arithmetic",
        "owner": "au.datapath",
        "tests": ("tests/test_floating.py",),
        "unmodelled": (
            "FloatingAlu executes in Python, not as a gate graph",
            "exponent alignment circuits live in floating_block",
            "gate delays, pinout and electrical BOM",
        ),
    },
    "register_map": {
        "title": "Canonical register allocation inventory",
        "owner": "register.inventory",
        "tests": ("tests/test_register_map.py", "tests/test_register_file.py"),
        "unmodelled": (
            "allocation metadata only; no storage cells or package selection",
            "DFF/latch part selection and clock-to-output timing",
            "physical rack wiring and pinout",
        ),
    },
    "machine_core": {
        "title": "BlockMachine integration and executor",
        "owner": "machine.integration",
        "tests": ("tests/test_machine_core.py", "tests/test_block_integration.py"),
        "unmodelled": (
            "integration wiring only; it owns no explicit netlist",
            "cycle-accurate scheduling and electrical timing",
            "physical board partition and connectors",
        ),
    },
    "drum": {
        "title": "Drum image helper",
        "owner": "io.drum",
        "tests": ("tests/test_drum.py",),
        "unmodelled": (
            "drum media image only; rotation and seek are absent",
            "transfer timing, head settling and media defects",
            "pinout and electrical BOM",
        ),
    },
    "vcore": {
        "title": "Folded arithmetic primitives",
        "owner": "au.arithmetic",
        "tests": ("tests/test_alu_block.py", "tests/test_candidate_models.py",
                  "tests/test_register_map.py"),
        "unmodelled": (
            "folded arithmetic primitives, not a gate-level datapath",
            "carry, overflow and result-publication gate timing",
            "pinout and electrical BOM",
        ),
    },
    "candidate_models": {
        "title": "Folded ALU and RU5 reference models",
        "owner": "au.reference",
        "tests": ("tests/test_candidate_models.py",),
        "unmodelled": (
            "behavioural reference models only, not gate graphs",
            "gate-level realisation, fan-out and timing",
            "pinout and electrical BOM",
        ),
    },
    "timer_block": {
        "title": "Logical timer and slow-clock scheduler",
        "owner": "timer",
        "tests": ("tests/test_timer_block.py",),
        "unmodelled": (
            "nanosecond/hardware timer period and crystal frequency",
            "hardware timeline selection",
            "interrupt mask, acknowledge and guest dispatch",
            "host scheduling delays and wall-clock time",
            "pinout and electrical BOM",
        ),
    },
    "clock_reset": {
        "title": "Logical clock phases and reset sequencing",
        "owner": "clock",
        "tests": ("tests/test_clock_reset.py",),
        "unmodelled": (
            "quartz oscillator, divider ratio, real frequency and period",
            "electrical clock tree, fanout, skew and rise/fall time",
            "setup/hold/recovery/removal and metastability",
            "phase overlap, dead time and minimum pulse width",
            "pinout, package sections and electrical BOM",
        ),
    },
    "error_control": {
        "title": "Arithmetic error control and interruption cause",
        "owner": "au.error",
        "tests": ("tests/test_error_control.py",),
        "unmodelled": (
            "electrical setup/hold and gate delays",
            "simultaneous-source bus priority in an overlapped model",
            "physical location of the register receiving the cause",
            "exact eight-cycle general-clear microsequence",
        ),
    },
    "memory_refresh": {
        "title": "Logical memory arbitration and refresh scheduling",
        "owner": "memory.refresh",
        "tests": ("tests/test_memory_refresh.py",),
        "unmodelled": (
            "RAS/CAS/WE and row/column address multiplexing",
            "nanosecond timing and K565RU5 passport values",
            "datasheet refresh row count, interval and temperature limits",
            "bank overlap, row-buffer policy and multi-port concurrency",
            "data path, 50-bit word transfer and data-ready latency",
            "DMA, ECC/control-bit handling and anti-starvation policy",
            "pinout and electrical BOM",
        ),
    },
    "pipeline_control": {
        "title": "Logical valid/ready pipeline and scoreboard control",
        "owner": "au.pipeline",
        "tests": ("tests/test_pipeline_control.py",),
        "unmodelled": (
            "the physical number and latency of arithmetic stages",
            "clock period, pulse widths, setup/hold and gate delays",
            "scoreboard/tag register widths and their storage",
            "the real БАК/БРЗ protocol and deferred-store slots",
            "interrupts, traps, exceptions and precise recovery",
            "pinout, fan-out, power and electrical BOM",
        ),
    },
    "console_io": {
        "title": "Logical console, printer, paper-tape and serial I/O",
        "owner": "io.console",
        "tests": ("tests/test_console_io.py",),
        "unmodelled": (
            "CompletionDelayTicks, PrinterPulseTicks and PrinterZeroTicks",
            "host console, printer, paper-tape and serial devices",
            "physical baud rate and character time",
            "console print-completion interrupt and its port wiring",
            "GOST prepared-text encoder (AttachPaperTapeText)",
            "pinout and electrical BOM",
        ),
    },
    "disk_format": {
        "title": "KMD/DISPAK disk image value formatter",
        "owner": "io.disk",
        "tests": ("tests/test_disk_format.py",),
        "unmodelled": (
            "guest FORMAT, filesystem structure and metadata",
            "nanosecond timing, rotation, seek, head settling and media defects",
            "RAS/CAS, refresh, physical control-bit provenance and ECC",
            "real controller wiring, S7 boot integration and exchange scheduling",
            "uvu_transfer replacement or driving",
        ),
    },
}

_ADDITIONAL_LOGICAL_SPECS = (
    LogicalSpec(
        "memory_buffers",
        "memory_buffers",
        "BRCH/BRS/BAS canonical storage owner",
        "chips.memory_buffers",
        "memory.buffers",
        "logical",
        "logical storage",
        ("tests/test_memory_buffers.py", "tests/test_block_integration.py"),
        (
            "storage-only BRCH/BRS/BAS cells; no explicit NAND circuit",
            "fetch admission, tag search, recency and replacement",
            "valid/ready and gate-level buffer timing",
            "pinout and electrical BOM",
        ),
        "BRCH/BRS/BAS cells round-trip in the shared bank, but no fetch path "
        "uses them and no explicit netlist exists.",
    ),
    LogicalSpec(
        "panel_block",
        "panel_block",
        "Logical operator panel controls and register lamps",
        "chips.panel_block",
        "panel",
        "logical",
        "logical panel",
        ("tests/test_panel_block.py",),
        (
            "electrical contact bounce, pull-up/pull-down and contact wetting",
            "panel scan matrix, multiplexing and lamp drive current",
            "nanoseconds, sampling phase and metastability",
            "supervisor halt/START policy, RUN/STOP state and S7 bootstrap",
            "clock phase, frequency, period and CPU timing",
            "physical panel layout, legends and pinout",
            "write protection, privilege checks and concurrent access",
        ),
        "Controls, debounce and lamps are logical; applying a command to the "
        "supervisor, clock or machine is the caller's decision.",
    ),
    LogicalSpec(
        "hardware_io_path",
        "hardware_io_path",
        "Hardware E70 disk/drum path and E74 halt",
        "chips.hardware_io_path",
        "io.hardware",
        "logical",
        "logical hardware I/O",
        ("tests/test_hardware_io_path.py",),
        (
            "host tape/disk files and volume mounts (deliberately absent)",
            "MapDrumToDisk/physIo policy",
            "E70 disk head seek",
            "asynchronous completion delay, interrupt latency and timing",
            "DMA/memory arbitration, DRAM refresh and pinout",
            "hosted *50..*56, *61/*64/*71 and *63/*65/*67/*72/*75/*76 services",
            "guest OS extracode/interrupt handler and S7 boot integration",
        ),
        "Only *70 and *74 have a hardware path; every other extracode is "
        "refused explicitly instead of falling back to hosted BlockIo.",
    ),
    LogicalSpec(
        "event_loop",
        "event_loop",
        "Logical event step over existing explicit NAND circuits",
        "chips.event_loop",
        "simulation.event",
        "logical",
        "simulation step",
        ("tests/test_event_loop.py",),
        (
            "interconnect and wire delay",
            "fan-out-dependent gate delay and drive strength",
            "clock-tree distribution, jitter and sequential register state",
            "instruction/command semantics, microcode and block state updates",
            "external device I/O, memory timing and DRAM refresh",
            "temperature/voltage corners beyond supplied min/max fields",
            "crosstalk, power delivery and board qualification",
        ),
        "Feeds decode/ALU/pipeline/UVU circuits; it adds no netlist of its own "
        "and rejects any other named block.",
    ),
    LogicalSpec(
        "interrupt_controller",
        "interrupt_controller",
        "Logical interrupt arbiter for main, peripheral and external requests",
        "chips.interrupt_controller",
        "interrupt.controller",
        "logical",
        "logical interrupt control",
        ("tests/test_interrupt_controller.py",),
        (
            "electrical timing, request skew and instruction-boundary sampling",
            "device I/O, data transfer and guest handler execution",
            "historical priority chain between individual external bits",
            "serial framing/clock event scheduling",
            "netlist, pinout and electrical BOM",
        ),
        "Pending/mask/priority/ack are logical; supervisor entry and device "
        "delivery stay with their existing owners.",
    ),
    LogicalSpec(
        "extracode_dispatch",
        "extracode_dispatch",
        "Explicit hardware-extracode dispatch table",
        "chips.extracode_dispatch",
        "io.extracode",
        "logical",
        "logical dispatch table",
        ("tests/test_extracode_dispatch.py",),
        (
            "actual hardware callbacks (none are registered by default)",
            "device channel handshakes, transfer timing and completion "
            "interrupts",
            "disk/drum media mounting and the physIo drum-to-disk policy",
            "guest OS extracode handler, vector entry and return path",
            "hosted math, print, terminal and OS-query results",
            "plotter output and the *65 ALLTOISO table",
            "pinout, electrical BOM and datasheet timing",
        ),
        "The table names dispositions and vectors; it never calls or substitutes "
        "hosted BlockIo.",
    ),
    LogicalSpec(
        "dub_coverage",
        "dub_coverage",
        "Static coverage audit for Dubna jobs",
        "chips.dub_coverage",
        "dub.coverage",
        "logical",
        "static audit",
        ("tests/test_dub_coverage.py",),
        (
            "execution: no CPU or machine is constructed, so executed is zero",
            "verification: no golden output or external oracle is consulted",
            "guest OS images and handlers are not inspected",
            "extracodes are collected only up to the first stop/*74",
            "required devices are inferred; physical assignment is not checked",
            "only the requested directory is scanned",
        ),
        "Static host-side preparation only; it is a coverage audit, not a "
        "machine block or a netlist.",
    ),
    LogicalSpec(
        "control_store",
        "control_store",
        "Logical microcode control store over 80 opcodes and four stages",
        "chips.control_store",
        "cu.control_store",
        "logical",
        "logical ROM table",
        ("tests/test_control_store.py",),
        (
            "historical BESM-6 microprogram is not reconstructed",
            "specific K573 ROM part, depth, width, CE/OE and access time",
            "gate-level address decoder and instruction counter netlist",
            "pulse delays, clocking and per-opcode control beyond the project "
            "stage template",
            "pinout and electrical BOM",
        ),
        "A deterministic 320-entry project ROM table, not a historical "
        "microprogram or a passport-confirmed PAL/ROM implementation.",
    ),
    LogicalSpec(
        "control_store_equivalence",
        "control_store_equivalence",
        "Read-only equivalence of the control store and UCOMMAND codec",
        "chips.control_store_equivalence",
        "cu.equivalence",
        "logical",
        "logical equivalence",
        ("tests/test_control_store_equivalence.py",),
        (
            "historical microprogram and per-opcode microinstructions",
            "K573 ROM part, depth, width, CE/OE, access time and pinout",
            "gate-level address decoder, NAND sequencer and clock edges",
            "gate delays, ns timing and electrical BOM",
            "guest instruction execution and datapath control",
            "fault/completion_held policy inside MicrocodeBlock.tick()",
        ),
        "Compares all 320 project entries against the shared 48-bit codec "
        "without mutating state; mismatches are reported, never repaired.",
    ),
    LogicalSpec(
        "instruction_event",
        "instruction_event",
        "Logical one-instruction event step over existing NAND circuits",
        "chips.instruction_event",
        "cu.event_instruction",
        "logical",
        "logical instruction step",
        ("tests/test_instruction_event.py",),
        (
            "memory and БРУС access are outside this combinational slice",
            "floating arithmetic, exponents and mode flags",
            "multiply/divide/shift/pack and full opcode sequencing",
            "extracode, protection, interrupts and multiword commands",
            "clocking, hazards and electrical timing",
            "pinout and electrical BOM",
        ),
        "Reads one halfword through decode/address/ALU/KH circuits and returns "
        "proposed writes; it never mutates the shared bank.",
    ),
    LogicalSpec(
        "protection",
        "protection",
        "Operand, instruction and privilege protection decisions",
        "chips.protection",
        "memory.protection",
        "logical",
        "logical protection unit",
        ("tests/test_protection.py",),
        (
            "guest handler execution, supervisor entry and M23/M27 writes",
            "device I/O, panel-register data and peripheral protection",
            "overlapped RK/RR prefetch and the exact fault sample instant",
            "electrical timing and pinout",
            "cause latching and GRP delivery are left to the caller",
        ),
        "Source-shaped checks over canonical RZ/RP/M17/GRP/K/H cells; it "
        "returns a fault for the caller to deliver and never enters the guest OS.",
    ),
    LogicalSpec(
        "memory_subsystem",
        "memory_subsystem",
        "Shared memory, page map, store buffer and CPU/DMA/refresh arbiter",
        "chips.memory_subsystem",
        "memory.subsystem",
        "logical",
        "logical memory arbitration",
        ("tests/test_memory_subsystem.py",),
        (
            "RAS/CAS/WE, address multiplexing and K565RU5 passport timing",
            "row-buffer policy, bank overlap and multi-port concurrency",
            "50-bit data-path delay and data-ready signalling",
            "DMA burst protocol, bus ownership and cache coherence",
            "ECC/parity and control-bit provenance",
            "pinout and electrical BOM",
        ),
        "Wraps the one existing MemoryBlock with logical arbitration; it does "
        "not allocate a second memory array or claim DRAM nanoseconds.",
    ),
    LogicalSpec(
        "mass_storage",
        "mass_storage",
        "Logical E70 disk/drum image attachment and channel exchanges",
        "chips.mass_storage",
        "storage.mass",
        "logical",
        "logical storage facade",
        ("tests/test_mass_storage.py",),
        (
            "tape images, E57 ASSIGN/FIND/RELEASE and tape transfer",
            "host disk/tape files, OS mounts and file paths",
            "MapDrumToDisk/physIo policy and E70 disk seek",
            "asynchronous completion, interrupt latency and electrical timing",
            "rotation, head settling, media defects, ECC and guest FORMAT",
            "guest OS handler and BlockIo/S7 boot integration",
        ),
        "Thin facade over UvuAdapter/UvuTransferEngine/disk_format with "
        "explicit read-only and unsupported-medium refusals; no host mount.",
    ),
    LogicalSpec(
        "protection_equivalence",
        "protection_equivalence",
        "Read-only protection decision equivalence and fault-oracle check",
        "chips.protection_equivalence",
        "memory.equivalence",
        "logical",
        "logical equivalence",
        ("tests/test_protection_equivalence.py",),
        (
            "classical 32K mapping only; SIMH 512K is outside the comparison",
            "panel registers, device I/O and peripheral protection",
            "guest handler execution and supervisor entry",
            "prefetch/timing and exact fault sample instant",
            "simultaneous fault priority and hardware cold reset",
            "netlist, pinout, electrical timing and BOM",
        ),
        "Compares ProtectionBlock with the one page map and a source-shaped "
        "oracle; borrowed banks are restored and mismatches are reported.",
    ),
    LogicalSpec(
        "memory_subsystem_equivalence",
        "memory_subsystem_equivalence",
        "Read-only MemorySubsystem versus fast MemoryBlock equivalence",
        "chips.memory_subsystem_equivalence",
        "memory.equivalence",
        "logical",
        "logical equivalence",
        ("tests/test_memory_subsystem_equivalence.py",),
        (
            "second MemoryBlock, PageMap or register bank",
            "RAS/CAS/WE, address multiplexing and K565RU5 passport timing",
            "physical time, clock edges and bus-level arbitration",
            "DMA burst protocol details, ECC and control-bit provenance",
            "pinout and electrical BOM",
        ),
        "Observes the single existing subsystem and its one memory bank; "
        "results always come from the subsystem, never from a shadow model.",
    ),
    LogicalSpec(
        "instruction_event_equivalence",
        "instruction_event_equivalence",
        "Read-only instruction-event versus serial-step equivalence",
        "chips.instruction_event_equivalence",
        "cu.equivalence",
        "logical",
        "logical equivalence",
        ("tests/test_instruction_event_equivalence.py",),
        (
            "stack-pop instruction forms and floating arithmetic",
            "memory, protection, БРЗ and mode changes outside xtr",
            "fetch sequencing beyond the checked K/H pair",
            "X/Z values remain unknown, never zero",
            "clocking, hazards, electrical timing and BOM",
        ),
        "Covers a+x, a-x, ita, vjm, xta and xtr only; every other opcode is "
        "rejected explicitly and borrowed banks are restored.",
    ),
    LogicalSpec(
        "hardware_io_profile",
        "hardware_io_profile",
        "Explicit opt-in hardware I/O profile for BlockMachine",
        "chips.hardware_io_profile",
        "io.profile",
        "logical",
        "logical profile",
        ("tests/test_hardware_io_profile.py",),
        (
            "not installed by importing the module or constructing a machine",
            "host files, mounts, BlockIo and DubnaIO are never substituted",
            "tape, MapDrumToDisk, disk seek and units outside the E70 map",
            "guest OS handler, S7 boot integration and hosted extracodes",
            "asynchronous completion, interrupt latency and electrical timing",
            "netlist, pinout and BOM",
        ),
        "Explicitly attaches HardwareIoPath and MassStorage to one machine "
        "through raw memory callbacks; *74 halts and all other extracodes fail.",
    ),
    LogicalSpec(
        "interrupt_delivery",
        "interrupt_delivery",
        "Explicit internal-interrupt delivery contract to the supervisor",
        "chips.interrupt_delivery",
        "interrupt.delivery",
        "logical",
        "logical delivery contract",
        ("tests/test_interrupt_delivery.py",),
        (
            "external vector 0x141 is unsupported, not remapped to 0x140",
            "guest handler execution and instruction fetch after entry",
            "device I/O, PRP/UvuBlock and transfer completion",
            "instruction-boundary sampling instant and electrical timing",
            "netlist, pinout and BOM",
        ),
        "Delivers only internal vector 0x140 decisions; ack/retain stays with "
        "InterruptController and the guest handler is never executed.",
    ),
    LogicalSpec(
        "full_machine_netlist",
        "full_machine_netlist",
        "Full-machine block registry and explicit-netlist totals",
        "chips.full_machine_netlist",
        "bom.registry",
        "logical",
        "static inventory",
        ("tests/test_full_machine_netlist.py",),
        (
            "the registry computes package counts only for explicit blocks",
            "logical modules are listed as gaps, not converted to NAND gates",
            "no pinout, gate delay, power or electrical BOM is claimed",
            "register storage stays outside package totals",
            "passport-confirmed status is never assigned by this inventory",
        ),
        "Aggregates explicit circuits, logical modules and register storage "
        "without turning an inventory row into hardware evidence.",
    ),
)


def _logical_specs():
    """Build the no-netlist/logical spec tuple from live registry metadata."""
    specs = []
    seen = set()
    for item in machine_netlist.BLOCKS_WITHOUT_NETLIST:
        source_id = item["id"]
        meta = _NO_NETLIST_META.get(source_id)
        if meta is None:
            raise KeyError(
                f"No full-machine metadata for no-netlist block {source_id!r}")
        block_id = "floating_arithmetic" if source_id == "floating" else source_id
        if block_id in seen:
            raise AssertionError(f"Duplicate logical block id: {block_id}")
        seen.add(block_id)
        specs.append(LogicalSpec(
            id=block_id,
            source_id=source_id,
            title=meta["title"],
            module=item["module"],
            owner=meta["owner"],
            status="no-netlist",
            kind=item["kind"],
            tests=tuple(meta["tests"]),
            unmodelled=tuple(meta["unmodelled"]),
            notes=item["notes"],
        ))
    for spec in _ADDITIONAL_LOGICAL_SPECS:
        if spec.id in seen:
            raise AssertionError(f"Duplicate logical block id: {spec.id}")
        seen.add(spec.id)
        specs.append(spec)
    return tuple(specs)


def _module_path(module):
    relative = module.replace(".", "/") + ".py"
    return ROOT / relative


def _validate_spec(spec):
    if spec.status not in STATUSES:
        raise AssertionError(f"Invalid status for {spec.id}: {spec.status}")
    if not spec.title or not spec.owner or not spec.kind or not spec.notes:
        raise AssertionError(f"Incomplete logical metadata for {spec.id}")
    if not spec.tests:
        raise AssertionError(f"No test reference for {spec.id}")
    if not spec.unmodelled:
        raise AssertionError(f"No unmodelled statement for {spec.id}")
    module = _module_path(spec.module)
    if not module.is_file():
        raise AssertionError(f"Missing module for {spec.id}: {module}")
    for test in spec.tests:
        if not (ROOT / test).is_file():
            raise AssertionError(f"Missing test for {spec.id}: {test}")


def _logical_rows():
    rows = []
    for spec in _logical_specs():
        _validate_spec(spec)
        covered_by = LOGICAL_NETLIST_COVERAGE.get(spec.id)
        notes = spec.notes
        if covered_by is not None:
            notes = (
                notes
                + f" Explicit netlist coverage: {covered_by} (separate graph; "
                "this row remains a non-explicit inventory entry)."
            )
        rows.append({
            "id": spec.id,
            "source_id": spec.source_id,
            "title": spec.title,
            "module": spec.module,
            "owner": spec.owner,
            "owners": [spec.owner],
            "kind": spec.kind,
            "status": spec.status,
            "netlist": "none",
            "has_netlist": False,
            "covered_by": covered_by,
            "covers": None,
            "gates": None,
            "nand_gates": None,
            "packages": None,
            "depth": None,
            "unused_nand_sections": None,
            "circuits": (),
            "tests": list(spec.tests),
            "unmodelled": list(spec.unmodelled),
            "notes": notes,
        })
    return rows


def _explicit_rows():
    rows = []
    for entry in machine_netlist.collect():
        block_id = entry["id"]
        tests = _EXPLICIT_TESTS.get(block_id)
        if tests is None:
            raise KeyError(
                f"No full-machine metadata for explicit block {block_id!r}")
        extra = _EXPLICIT_EXTRA_UNMODELLED.get(block_id, ())
        unmodelled = tuple(extra) + _EXPLICIT_COMMON_UNMODELLED
        owners = tuple(entry["owners"])
        owner = owners[0] if owners else "reference"
        covers = _COVERAGE_BY_NETLIST.get(block_id)
        notes = entry["notes"]
        if covers is not None:
            notes = (
                notes
                + f" Covers logical inventory row: {covers}."
            )
        rows.append({
            "id": block_id,
            "source_id": block_id,
            "title": entry["title"],
            "module": entry["module"],
            "owner": owner,
            "owners": list(owners) if owners else [owner],
            "kind": "explicit netlist",
            "status": entry["status"],
            "netlist": "explicit",
            "has_netlist": True,
            "covered_by": None,
            "covers": covers,
            "gates": entry["nand_gates"],
            "nand_gates": entry["nand_gates"],
            "packages": entry["packages"],
            "depth": entry["depth"],
            "unused_nand_sections": entry["unused_nand_sections"],
            "circuits": tuple(entry["circuits"]),
            "tests": list(tests),
            "unmodelled": list(unmodelled),
            "notes": notes,
        })
        for test in tests:
            if not (ROOT / test).is_file():
                raise AssertionError(f"Missing test for {block_id}: {test}")
        if not _module_path(entry["module"]).is_file():
            raise AssertionError(
                f"Missing module for {block_id}: {entry['module']}")
    return rows


def collect():
    """Return one fresh row for every explicit, logical and no-netlist block.

    Explicit rows are measured by :func:`machine_netlist.collect` on every
    call.  Logical rows carry ``gates = packages = depth = None`` and an empty
    circuit tuple: they are inventory entries, never zero-gate hardware.
    """
    rows = _explicit_rows() + _logical_rows()
    ids = [row["id"] for row in rows]
    if len(ids) != len(set(ids)):
        duplicates = sorted({item for item in ids if ids.count(item) > 1})
        raise AssertionError(f"Duplicate block id(s): {duplicates}")
    modules = [row["module"] for row in rows]
    if len(modules) != len(set(modules)):
        duplicates = sorted(
            {item for item in modules if modules.count(item) > 1})
        raise AssertionError(f"Duplicate module in registry: {duplicates}")
    by_id = {row["id"]: row for row in rows}
    for logical_id, netlist_id in LOGICAL_NETLIST_COVERAGE.items():
        if logical_id not in by_id:
            raise AssertionError(
                f"Coverage logical row missing: {logical_id}")
        if netlist_id not in by_id:
            raise AssertionError(
                f"Coverage netlist row missing: {netlist_id}")
    for row in rows:
        if row["status"] not in STATUSES:
            raise AssertionError(f"Invalid status: {row['id']}")
        if row["netlist"] not in NETLIST_KINDS:
            raise AssertionError(f"Invalid netlist kind: {row['id']}")
        if row["has_netlist"] != (row["netlist"] == "explicit"):
            raise AssertionError(f"Inconsistent netlist flag: {row['id']}")
        if row["has_netlist"]:
            if not row["circuits"] or row["gates"] is None:
                raise AssertionError(f"Explicit block without circuits: {row['id']}")
        elif (row["gates"] is not None or row["packages"] is not None
              or row["depth"] is not None or row["circuits"]):
            raise AssertionError(
                f"Logical block claimed netlist data: {row['id']}")
        covered_by = row.get("covered_by")
        covers = row.get("covers")
        if covered_by is not None:
            if row["has_netlist"]:
                raise AssertionError(
                    f"Explicit block cannot be covered_by: {row['id']}")
            target = by_id.get(covered_by)
            if target is None or not target["has_netlist"]:
                raise AssertionError(
                    f"covered_by must reference explicit netlist: {row['id']}")
            if target.get("covers") != row["id"]:
                raise AssertionError(
                    f"Broken coverage link: {row['id']} -> {covered_by}")
        if covers is not None:
            if not row["has_netlist"]:
                raise AssertionError(
                    f"Logical block cannot cover: {row['id']}")
            target = by_id.get(covers)
            if target is None or target["has_netlist"]:
                raise AssertionError(
                    f"covers must reference logical row: {row['id']}")
            if target.get("covered_by") != row["id"]:
                raise AssertionError(
                    f"Broken coverage link: {row['id']} -> {covers}")
    return rows


def _explicit_totals(rows):
    explicit = [row for row in rows if row["has_netlist"]]
    gates = sum(row["gates"] for row in explicit)
    packages = sum(row["packages"] for row in explicit)
    return {
        "blocks": len(explicit),
        "circuits": sum(len(row["circuits"]) for row in explicit),
        "nand_gates": gates,
        "packages": packages,
        "unused_nand_sections": packages * SECTIONS_PER_PACKAGE - gates,
        "max_logic_depth": max(
            (row["depth"] for row in explicit), default=0),
    }


def _circuit_record(circuit):
    resources = circuit.resources()
    return {
        "name": circuit.name,
        "nand_gates": resources["nand_gates"],
        "packages": resources["quad_nand_packages"],
        "max_logic_depth": resources["max_logic_depth"],
        "max_internal_input_loads": resources["max_internal_input_loads"],
    }


def _register_section():
    rows = register_netlist.collect()
    counts = Counter(row["status"] for row in rows)
    open_ids = [row["id"] for row in rows
                if row["status"] != register_netlist.CLOSED_STATUS]
    return {
        "count": len(rows),
        "storage_bits": sum(row["storage_bits"] for row in rows),
        "status_counts": {
            status: counts.get(status, 0)
            for status in register_netlist.STATUSES
        },
        "open": open_ids,
        "packages": None,
        "gates": None,
        "counted_in_totals": False,
        "note": (
            "Canonical register storage is inventory only. No DFF/latch "
            "package mapping is selected and no storage bit is added to the "
            "NAND totals. Gate-level register twins are a local behavioural "
            "cross-check, not a package or passport claim."
        ),
    }


def summary(rows=None):
    """Totals, status/netlist counts and explicit gaps.

    Only rows with ``netlist == "explicit"`` contribute to ``nand_gates`` and
    ``packages``.  Logical/no-netlist rows appear in ``gaps`` and in the
    per-status counts, never in the hardware totals.
    """
    if rows is None:
        rows = collect()
    totals = _explicit_totals(rows)
    status_counts = Counter(row["status"] for row in rows)
    netlist_counts = Counter(row["netlist"] for row in rows)
    explicit_status_counts = Counter(
        row["status"] for row in rows if row["has_netlist"])
    gaps = [row["id"] for row in rows if not row["has_netlist"]]
    coverage_pairs = [
        {"logical": row["id"], "netlist": row["covered_by"]}
        for row in rows if row.get("covered_by") is not None
    ]
    covered = [pair["logical"] for pair in coverage_pairs]
    uncovered_gaps = [block_id for block_id in gaps if block_id not in set(covered)]
    unmodelled = sorted({
        text for row in rows for text in row["unmodelled"]
    })
    register = _register_section()
    no_test = [row["id"] for row in rows if not row["tests"]]
    return {
        "schema": SCHEMA,
        "blocks": len(rows),
        "explicit_blocks": totals["blocks"],
        "logical_blocks": len(rows) - totals["blocks"],
        "circuits": totals["circuits"],
        "nand_gates": totals["nand_gates"],
        "total_nand_gates": totals["nand_gates"],
        "packages": totals["packages"],
        "total_packages": totals["packages"],
        "unused_nand_sections": totals["unused_nand_sections"],
        "max_logic_depth": totals["max_logic_depth"],
        "status_counts": {
            status: status_counts.get(status, 0) for status in STATUSES
        },
        "explicit_status_counts": {
            status: explicit_status_counts.get(status, 0)
            for status in EXPLICIT_STATUSES
        },
        "netlist_counts": {
            kind: netlist_counts.get(kind, 0) for kind in NETLIST_KINDS
        },
        "gaps": gaps,
        "gap_detail": {
            "blocks_without_explicit_netlist": list(gaps),
            "count": len(gaps),
            "covered_by_explicit_netlist": covered,
            "uncovered_without_explicit_netlist": uncovered_gaps,
            "no_test_blocks": no_test,
            "register_open": list(register["open"]),
            "unmodelled_count": len(unmodelled),
        },
        "netlist_coverage": {
            "pairs": coverage_pairs,
            "covered_logical_blocks": len(covered),
            "uncovered_logical_blocks": len(uncovered_gaps),
        },
        "register_storage": register,
        "unmodelled": unmodelled,
        "package_part": PACKAGE_PART,
        "sections_per_package": SECTIONS_PER_PACKAGE,
        "scope": SCOPE,
    }


def _export_row(row):
    return {
        "id": row["id"],
        "source_id": row["source_id"],
        "title": row["title"],
        "module": row["module"],
        "owner": row["owner"],
        "owners": list(row["owners"]),
        "kind": row["kind"],
        "status": row["status"],
        "netlist": row["netlist"],
        "has_netlist": row["has_netlist"],
        "covered_by": row.get("covered_by"),
        "covers": row.get("covers"),
        "gates": row["gates"],
        "nand_gates": row["nand_gates"],
        "packages": row["packages"],
        "depth": row["depth"],
        "unused_nand_sections": row["unused_nand_sections"],
        "circuits": [_circuit_record(circuit) for circuit in row["circuits"]],
        "tests": list(row["tests"]),
        "unmodelled": list(row["unmodelled"]),
        "notes": row["notes"],
    }


def build_document(rows=None):
    """Build the deterministic JSON document without writing it."""
    if rows is None:
        rows = collect()
    data = summary(rows)
    return {
        "schema": SCHEMA,
        "package_part": PACKAGE_PART,
        "sections_per_package": SECTIONS_PER_PACKAGE,
        "statuses": list(STATUSES),
        "explicit_statuses": list(EXPLICIT_STATUSES),
        "netlist_kinds": list(NETLIST_KINDS),
        "blocks": [_export_row(row) for row in rows],
        "totals": {
            "blocks": data["blocks"],
            "explicit_blocks": data["explicit_blocks"],
            "logical_blocks": data["logical_blocks"],
            "circuits": data["circuits"],
            "nand_gates": data["nand_gates"],
            "packages": data["packages"],
            "unused_nand_sections": data["unused_nand_sections"],
            "max_logic_depth": data["max_logic_depth"],
        },
        "status_counts": data["status_counts"],
        "explicit_status_counts": data["explicit_status_counts"],
        "netlist_counts": data["netlist_counts"],
        "gaps": data["gaps"],
        "gap_detail": data["gap_detail"],
        "netlist_coverage": data["netlist_coverage"],
        "register_storage": data["register_storage"],
        "unmodelled": data["unmodelled"],
        "scope": SCOPE,
    }


def export(path, rows=None):
    """Write a new deterministic JSON registry; never overwrites.

    ``path.open("x")`` raises ``FileExistsError`` for an existing file.  The
    document has no timestamp or build id, so equal inputs produce equal bytes.
    """
    document = build_document(rows)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(text + "\n")
    return path


def report(rows=None):
    """Human-readable full-machine registry and gap report."""
    if rows is None:
        rows = collect()
    data = summary(rows)
    coverage = data["netlist_coverage"]
    lines = [
        "BESM-6 full-machine block registry",
        f"schema: {SCHEMA}",
        (f"blocks: {data['blocks']}  explicit: {data['explicit_blocks']}  "
         f"logical/no-netlist: {data['logical_blocks']}"),
        (f"explicit NAND: {data['nand_gates']}  packages: "
         f"{data['packages']} ({PACKAGE_PART}, {SECTIONS_PER_PACKAGE} sections)  "
         f"unused sections: {data['unused_nand_sections']}  "
         f"max depth: {data['max_logic_depth']}"),
        "status: " + "  ".join(
            f"{status}={data['status_counts'][status]}" for status in STATUSES),
        "netlist: " + "  ".join(
            f"{kind}={data['netlist_counts'][kind]}" for kind in NETLIST_KINDS),
        (f"coverage: covered={coverage['covered_logical_blocks']}  "
         f"uncovered={coverage['uncovered_logical_blocks']}"),
        "",
        f"{'id':24} {'status':12} {'netlist':8} {'gates':>5} {'pkg':>4}  owner / coverage",
    ]
    for row in rows:
        gates = "-" if row["gates"] is None else str(row["gates"])
        packages = "-" if row["packages"] is None else str(row["packages"])
        cov = ""
        if row.get("covered_by"):
            cov = f"  covered_by={row['covered_by']}"
        elif row.get("covers"):
            cov = f"  covers={row['covers']}"
        lines.append(
            f"{row['id']:24} {row['status']:12} {row['netlist']:8} "
            f"{gates:>5} {packages:>4}  {row['owner']}{cov}")
        if row["tests"]:
            lines.append(f"  tests: {', '.join(row['tests'])}")
        lines.append(f"  note: {row['notes']}")
    lines.extend((
        "",
        f"Gaps: {len(data['gaps'])} block(s) without an explicit netlist "
        f"of their own ({coverage['covered_logical_blocks']} covered by a "
        f"separate explicit netlist, "
        f"{coverage['uncovered_logical_blocks']} uncovered):",
    ))
    row_by_id = {row["id"]: row for row in rows}
    for block_id in data["gaps"]:
        row = row_by_id[block_id]
        covered_by = row.get("covered_by")
        suffix = f" [covered_by {covered_by}]" if covered_by else " [uncovered]"
        lines.append(f"  - {block_id}{suffix}")
    register = data["register_storage"]
    lines.extend((
        "",
        (f"Register storage inventory: {register['count']} registers, "
         f"{register['storage_bits']} bits, packages: none "
         "(not in NAND totals)"),
        f"Open register rows: {', '.join(register['open']) or 'none'}",
        "",
        f"Unmodelled statements ({len(data['unmodelled'])}):",
    ))
    for text in data["unmodelled"]:
        lines.append(f"  - {text}")
    lines.extend((
        "",
        "Scope: explicit NAND circuits are counted from fresh "
        "machine_netlist.collect() rows. Logical and no-netlist blocks are",
        "listed with gates/packages = null; they are not zero-gate hardware.",
        "No pinout, gate delay, power, cost or electrical qualification is "
        "claimed.",
    ))
    return "\n".join(lines) + "\n"


def main():
    print(report())


if __name__ == "__main__":
    main()
