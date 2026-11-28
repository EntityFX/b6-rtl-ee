"""Block-level machine core with integrated control and store blocks.

By default `DecodeBlock`, `SupervisorBlock` and `BakBrzBlock` share the address
unit's register bank: the decode ROM issues every step, R belongs to the
supervisor and deferred stores belong to БРЗ. `decoder.decode` remains the ISA
oracle for the legacy `hardware_blocks=False` path and comparisons.

This is still a deliberately small instruction subset, not the full BESM-6
executor: integer memory/index/control operations and hosted extracode dispatch.
Floating arithmetic is present. Larger B-logical blocks (control store,
instruction event, protection, memory subsystem and mass storage) and their
read-only equivalence twins can be attached observe-only by
`observe_modules=True`; they are off by default so the exact S7 path is
unchanged. `HardwareIoProfile`, `InterruptDelivery` and the W1 `NativeProfile` are explicit
opt-in profiles and are never installed implicitly. Unsupported opcodes raise;
they are never silently skipped.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "tools"))
from address_unit import AddressUnit  # noqa: E402
from alu_block import AluBlock  # noqa: E402
from decode_block import DecodeBlock  # noqa: E402
from decoder import NATIVE_EXTRACODES, decode  # noqa: E402
from microcode_block import MicrocodeBlock  # noqa: E402
from pipeline_block import BakBrzBlock, StoreAcceptance  # noqa: E402
from supervisor_block import SupervisorBlock  # noqa: E402
from uvu_block import UvuBlock  # noqa: E402
from floating import (  # noqa: E402
    BITS40, BITS41, R_ADD, R_LOG, R_MULT, SATURATE, FloatingAlu,
    besm6_count_ones, besm6_highest_bit, cyclic_add, is_logical, pack,
    set_mode, unpack,
)
from frontend import FetchUnit  # noqa: E402
from memory_block import MappingError, MemoryBlock, PAGE_WORDS  # noqa: E402
from memory_buffers import MemoryBuffers  # noqa: E402
from vcore import ADD, SUB, REVSUB, AND, OR, XOR  # noqa: E402

MASK15 = (1 << 15) - 1
MASK48 = (1 << 48) - 1

# C# MemoryInstructionExecutor.PrepareStack: loads with address field 0 and
# register 15 pop the data stack before forming the operand address.
STACK_LOAD_OPS = {
    "xta", "a+x", "a-x", "x-a", "amx", "a*x", "a/x", "avx", "asx", "xtr",
    "aax", "aex", "arx", "aox", "apx", "aux", "acx", "anx", "e+x", "e-x",
    "wtc",
}


class UnsupportedInstruction(RuntimeError):
    pass


class DebugWatchAbort(RuntimeError):
    """C# DebugWatchAbortException: abandon the current instruction."""

    pass


@dataclass
class StepResult:
    name: str
    eff: int
    jump: int | None
    halted: bool


class BlockMachine:
    def __init__(self, alu_width=4, memory=None, extracode=None, floating_add=True,
                 auto_io=False, hardware_blocks=True, observe_modules=False,
                 native_profile=None):
        if memory is None:
            # One bank for address/index cells and memory mapping (RZ/RP).
            self.address = AddressUnit()
            self.memory = MemoryBlock(lanes=32, bank=self.address.registers)
        else:
            self.memory = memory
            bank = getattr(memory, "registers", None)
            self.address = AddressUnit(bank=bank) if bank is not None else AddressUnit()
        self.alu = AluBlock(width=alu_width)
        self.floating = FloatingAlu()
        self.floating_add = floating_add
        self.fetch = FetchUnit(bank=self.address.registers)
        # A/Y/K/H use the same canonical cells as the block bank.
        self.a = self.address.registers.register("A")
        self.y = self.address.registers.register("Y")
        self._mode = 0
        self.hardware_blocks = None
        self.observe_modules = None
        self.overflow = False
        self.extracode = extracode
        self.halted = False
        self.trace = []
        # C# ProcessorDebugWatch/DebugState, triggered by *67.
        self.debug_fetch_armed = False
        self.debug_fetch_address = 0
        self.debug_fetch_continuation = 0
        self.debug_fetch_print_info = False
        self.debug_memory_armed = False
        self.debug_memory_address = 0
        self.debug_memory_continuation = 0
        self.debug_memory_print_info = False
        self.debug_memory_mode = 0
        self.debug_watch_suppressed = False
        self.previous_debug_abort = 0
        if hardware_blocks:
            self.attach_hardware_blocks()
        if auto_io:
            self.attach_block_io()
        if observe_modules:
            self.attach_observe_modules()
        # Opt-in W1 native contour.  A default BlockMachine keeps native_profile
        # None and therefore keeps the exact S7/hosted path.
        self.native_profile = None
        if native_profile is not None:
            profile = (native_profile(self) if callable(native_profile)
                       else native_profile)
            self.attach_native_profile(profile)

    def attach_native_profile(self, profile):
        """Install an opt-in native profile with a single owner per boundary."""
        if self.native_profile is not None:
            raise RuntimeError("a native profile is already attached")
        if getattr(profile, "machine", None) is not self:
            raise RuntimeError("native profile belongs to another machine")
        if getattr(profile, "supervisor", None) is None or getattr(
                getattr(profile.supervisor, "supervisor", None),
                "registers", None) is not self.address.registers:
            raise RuntimeError(
                "native supervisor must own the machine's register bank")
        if getattr(getattr(profile, "memory", None), "backing", None) is not self.memory:
            raise RuntimeError("native memory bridge must own the machine memory")
        self.native_profile = profile
        return profile

    def attach_hardware_blocks(self):
        """Share one register bank between all hardware blocks of the machine.

        Decode supplies the real command fields; supervisor owns R/M17/M23/
        M26–M29/GRP/IRQ_MASK; БАК/БРЗ owns deferred stores, `memory_buffers`
        owns BRCH/BRS/BAS, `memory.mapping` owns RZ/RP. `cu.microcode` records the
        project control word in UCOMMAND but only observes the serial executor:
        it does not grant real RPK/PVR/SPOP/IZOP pulses. Operand translation and
        MRAM publication stay with `memory.mapping`/`MemoryBlock` callbacks.
        `io.interrupt` decodes УВУ requests and observes extracodes but never
        drives a device or replaces the hosted service.
        """
        bank = self.address.registers
        self.decode_block = DecodeBlock(bank=bank)
        self.supervisor_block = SupervisorBlock(bank=bank)
        self.pipeline_block = BakBrzBlock(
            bank=bank,
            translate=lambda request: self.memory.mapping.translate(request & MASK15),
            publication=lambda physical, raw: self.memory.write_raw(physical, raw))
        self.microcode_block = MicrocodeBlock(bank=bank)
        self.memory_buffers = MemoryBuffers(bank=bank)
        self.uvu_block = UvuBlock(bank=bank)
        self.hardware_blocks = (self.decode_block, self.supervisor_block,
                                self.pipeline_block, self.microcode_block,
                                self.memory_buffers, self.uvu_block)
        return self.hardware_blocks

    def attach_observe_modules(self):
        """Attach larger B-logical blocks as observers, never as executors.

        Every module reads the existing machine state or the existing memory;
        none of them replaces decode, supervisor, БРЗ, hosted extracodes or the
        serial step loop.  Equivalence twins borrow the same store, bank or
        subsystem and restore any temporary writes.  `HardwareIoProfile` and
        `InterruptDelivery` are deliberately not attached here: they require an
        explicit call in a separate profile.  This is deliberately opt-in: the
        exact S7 machine keeps ``observe_modules=False`` and is byte-for-byte
        unchanged.
        """
        if self.observe_modules is not None:
            return self.observe_modules
        if self.hardware_blocks is None:
            raise RuntimeError(
                "observe modules require the integrated hardware-block profile")
        if not callable(getattr(self.memory, "read_math", None)) or not callable(
                getattr(self.memory, "write_math", None)):
            raise TypeError("machine.memory must provide read_math/write_math")
        from control_store import ControlStore
        from control_store_equivalence import ControlStoreEquivalence
        from instruction_event import InstructionEventUnit
        from instruction_event_equivalence import InstructionEventEquivalence
        from protection import ProtectionBlock
        from protection_equivalence import ProtectionEquivalence
        from memory_subsystem import MemorySubsystem
        from memory_subsystem_equivalence import MemorySubsystemEquivalence
        from mass_storage import MassStorage

        bank = self.address.registers
        control_store = ControlStore()
        memory_subsystem = MemorySubsystem(memory=self.memory)
        modules = {
            "control_store": control_store,
            "control_store_equivalence": ControlStoreEquivalence(
                store=control_store),
            "instruction_event": InstructionEventUnit(bank),
            "instruction_event_equivalence": InstructionEventEquivalence(
                bank=bank),
            "protection": ProtectionBlock(
                bank=bank, page_map=self.memory.mapping,
                supervisor=self.supervisor_block),
            "protection_equivalence": ProtectionEquivalence(bank=bank),
            "memory_subsystem": memory_subsystem,
            "memory_subsystem_equivalence": MemorySubsystemEquivalence(
                subsystem=memory_subsystem),
            "mass_storage": MassStorage(
                read_raw=self.memory.read_math, write_raw=self.memory.write_math,
                uvu_block=self.uvu_block),
        }
        self.observe_modules = modules
        return modules

    @property
    def mode(self):
        """R is owned by `cu.supervisor`; a plain int is kept without blocks."""
        if self.hardware_blocks is not None:
            return self.supervisor_block.rounding_mode
        return self._mode

    @mode.setter
    def mode(self, value):
        if self.hardware_blocks is not None:
            self.supervisor_block.rounding_mode = value
        else:
            self._mode = value

    def flush_buffered_writes(self):
        """Publish all accepted БРЗ stores before a serial observation point.

        Hosted extracodes touch raw host memory (see `BlockIo._RamShim`), so the
        machine must publish accepted writes at that boundary. This is an
        explicit host barrier, not a claim about an original hardware signal.
        """
        if self.native_profile is not None:
            return self.native_profile.flush()
        if self.hardware_blocks is None:
            return 0
        published = 0
        while self.pipeline_block.flush_oldest(self.memory) is not None:
            published += 1
        return published

    def attach_block_io(self, job=None):
        """Attach the internal block-level I/O; no external callback is used."""
        from block_io import BlockIo
        self.extracode = BlockIo(self, job=job)
        return self.extracode

    def arm_debug_watch(self, xfer, print_info, mode, watch, cont):
        """Exact C# ProcessorDebugWatch.ArmDebugWatch semantics for *67."""
        xfer &= MASK15
        watch &= MASK15
        cont &= MASK15
        if xfer == 0:
            xfer = self.previous_debug_abort or cont
        if mode == 0:
            self.debug_fetch_armed = True
            self.debug_fetch_address = watch
            self.debug_fetch_continuation = cont
            self.debug_fetch_print_info = print_info
        elif mode in (1, 2):
            self.debug_memory_armed = True
            self.debug_memory_address = watch
            self.debug_memory_continuation = cont
            self.debug_memory_print_info = print_info
            self.debug_memory_mode = mode
        else:
            raise ValueError("Bad debug watchpoint mode")
        self.fetch.branch(xfer)

    def _debug_fire(self, cont):
        self.debug_watch_suppressed = True
        try:
            # TraceInstruction callback is intentionally absent; print_info only
            # controls that optional host trace in C#.
            self.previous_debug_abort = cont
            self.fetch.branch(cont)
            self.address.apply_c = False
            self.address.c = 0
        finally:
            self.debug_watch_suppressed = False

    def _check_debug_memory(self, address, mode):
        if (self.debug_watch_suppressed or not self.debug_memory_armed or
                self.debug_memory_mode != mode or
                self.debug_memory_address != (address & MASK15)):
            return
        self.debug_memory_armed = False
        self._debug_fire(self.debug_memory_continuation)
        raise DebugWatchAbort()

    def load_words(self, words, base=0o1000):
        if not 0 <= base <= MASK15:
            raise ValueError("Load base must fit 15 bits")
        for index, word in enumerate(words):
            if type(word) is not int or not 0 <= word <= MASK48:
                raise ValueError("Program word must fit 48 bits")
            address = (base + index) & MASK15
            self.memory.write_math(address, word)
        self.fetch.branch(base)
        return base

    def read(self, address):
        address &= MASK15
        if self.native_profile is not None:
            return self.native_profile.read_math(address)
        self._check_debug_memory(address, 2)
        # C# PageAssignment.ResolveOperand: address 0 is the zero operand.
        if address == 0:
            return 0
        if self.hardware_blocks is not None:
            # A BRZ hit observes the accepted value before MRAM publication.
            page = address // PAGE_WORDS
            if self.memory.mapping.is_protected(page):
                raise MappingError(f"Protected page {page}")
            buffered = self.pipeline_block.brz_read(address)
            if buffered is not None:
                return buffered
        return self.memory.read_math(address)

    def write(self, address, value):
        address &= MASK15
        if self.native_profile is not None:
            self.native_profile.write_math(address, value)
            return
        self._check_debug_memory(address, 1)
        if address == 0:
            return
        if self.hardware_blocks is not None:
            page = address // PAGE_WORDS
            if self.memory.mapping.is_protected(page):
                raise MappingError(f"Protected page {page}")
            raw = value & ((1 << 50) - 1)
            outcome = self.pipeline_block.enqueue_store(address, raw)
            if outcome is StoreAcceptance.WAITING_FOR_SLOT:
                # TO-2 §4.19: the oldest accepted write is published to make
                # room; the new store keeps the translation fixed at admission.
                self.pipeline_block.flush_oldest(self.memory)
                outcome = self.pipeline_block.enqueue_store(address, raw)
            if outcome not in (StoreAcceptance.ACCEPTED,
                               StoreAcceptance.ACCEPTED_WITH_PUBLICATION):
                raise RuntimeError(f"BRZ did not accept a store: {outcome}")
            return
        self.memory.write_math(address, value & MASK48)

    def _fetch_word(self, address):
        # Instruction fetch does not use the zero-operand shortcut.
        if self.native_profile is not None:
            return self.native_profile.fetch_word(address & MASK15)
        return self.memory.read_math(address & MASK15)

    def _effective(self, address, index):
        return self.address.effective(address, index)

    def _arith(self, op, operand):
        result = self.alu.compute(self.a.value, operand, op)
        self.a.clock(result.value & MASK48)
        return result

    def _float(self, method, operand, **kwargs):
        result = getattr(self.floating, method)(
            self.a.value, operand, r=self.mode, prev_y=self.y.value, **kwargs)
        self.a.clock(result.a)
        self.y.clock(result.y)
        self.overflow = self.overflow or result.overflow
        if result.overflow:
            self.a.clock(SATURATE)
        return result

    def step(self, half=None):
        if self.halted:
            raise RuntimeError("Machine is halted")
        if (half is None and self.debug_fetch_armed and
                not self.debug_watch_suppressed and self.fetch.half == 0 and
                self.fetch.k == self.debug_fetch_address):
            self.debug_fetch_armed = False
            self._debug_fire(self.debug_fetch_continuation)
            return StepResult("<debug-watch>", 0, None, False)
        if half is None and self.native_profile is not None:
            # Device completion is sampled at an instruction boundary.  The
            # native profile enters vector 0x141 through the supervisor; the
            # following step executes the guest word at that vector.
            entry = self.native_profile.deliver_external_if_pending()
            if entry is not None:
                return StepResult("<external-entry>", 0, entry["k"], False)
        try:
            return self._execute_step(half)
        except DebugWatchAbort:
            return StepResult("<debug-watch>", 0, None, False)

    def _execute_step(self, half=None):
        if self.halted:
            raise RuntimeError("Machine is halted")
        if half is None:
            half = self.fetch.fetch(self._fetch_word)
        if half is None:
            self.halted = True
            return None
        # The real fetch → decode path uses the NAND netlist and opcode ROM of
        # `cu.decode`; `decoder.decode` remains the ISA oracle for fallback and
        # comparison, not a second executor.
        instruction = (self.decode_block.decode(half, latch=True)
                       if self.hardware_blocks is not None else decode(half))
        name, addr, reg = instruction.name, instruction.addr, instruction.reg
        if self.hardware_blocks is not None:
            # Observation only: UCOMMAND reflects the issued opcode, while the
            # serial executor below remains the sole owner of guest semantics.
            self.microcode_block.observe(instruction.index, instruction.kind)
        # Supervisor vector entry is opt-in and does not claim the vector has
        # an installed guest handler. Default/hosted support stays unchanged.
        native_extra = self.native_profile is not None and name in NATIVE_EXTRACODES
        # E57 stays outside the default block-support matrix. Only an explicitly
        # attached hosted service may opt in; native *57 remains a guest vector.
        hosted_e57 = name == "*57" and bool(getattr(self.extracode, "hosted_e57", False))
        native_device = self.native_profile is not None and name in ("ext", "*33")
        native_register = self.native_profile is not None and name == "mod"
        if (native_device or native_register) and not self.supervisor_block.is_supervisor:
            raise UnsupportedInstruction(f"{name}: device access requires supervisor mode")
        if (native_device or native_register) and self.native_profile.device_ports is None:
            raise UnsupportedInstruction(f"{name}: native device ports are not attached")
        if (not instruction.block_supported and not native_extra and not hosted_e57
                and not native_device and not native_register):
            raise UnsupportedInstruction(
                f"{name}: not in block-machine support matrix ({instruction.kind})")
        # C# BeginFetchedInstruction applies C/ApplyC to the instruction's
        # address field BEFORE dispatch. Indexing is added by each executor.
        addr = self.address.effective(addr, 0)
        if addr == 0 and reg == 15 and name in STACK_LOAD_OPS:
            self.address.set_m(15, (self.address.get_m(15) - 1) & MASK15)
        eff = (addr + self.address.get_m(reg)) & MASK15
        # C/ApplyC modifies exactly the next fetched instruction and is then
        # consumed, even if that instruction is UTC/WTC and installs a new C.
        self.address.apply_c = False
        jump = None
        halted = False
        long_instruction = False
        cpu_transfer = None
        if name == "stop":
            halted = True
        elif name == "xta":
            self.a.clock(self.read(eff))
            self.mode = set_mode(self.mode, R_LOG)
        elif name == "atx":
            self.write(eff, self.a.value)
            if addr == 0 and reg == 15:
                self.address.set_m(15, self.address.get_m(15) + 1)
        elif name == "a+x":
            self.mode = set_mode(self.mode, R_ADD)
            if self.floating_add:
                self._float("add", self.read(eff))
            else:
                self._arith(ADD, self.read(eff))
        elif name == "a-x":
            self.mode = set_mode(self.mode, R_ADD)
            if self.floating_add:
                self._float("sub", self.read(eff))
            else:
                self._arith(SUB, self.read(eff))
        elif name == "x-a":
            self.mode = set_mode(self.mode, R_ADD)
            if self.floating_add:
                self._float("revsub", self.read(eff))
            else:
                self._arith(REVSUB, self.read(eff))
        elif name == "amx":
            self.mode = set_mode(self.mode, R_ADD)
            self._float("add", self.read(eff), negate_a=True, negate_val=True)
        elif name == "a*x":
            self.mode = set_mode(self.mode, R_MULT)
            self._float("multiply", self.read(eff))
        elif name == "a/x":
            self.mode = set_mode(self.mode, R_MULT)
            self._float("divide", self.read(eff))
        elif name == "e+x":
            self.mode = set_mode(self.mode, R_ADD)
            exponent = (self.read(eff) >> 41) & 0x7F
            # C# ExecuteExponentFromMemory: AddExponent(exponent - 64).
            self._float("add_exponent", exponent - 64)
        elif name == "e-x":
            self.mode = set_mode(self.mode, R_ADD)
            exponent = (self.read(eff) >> 41) & 0x7F
            self._float("add_exponent", 64 - exponent)
        elif name == "e+n":
            self.mode = set_mode(self.mode, R_ADD)
            # C# ExecuteExponentImmediate: AddExponent((eff & 0x7F) - 64).
            self._float("add_exponent", (eff & 0x7F) - 64)
        elif name == "e-n":
            self.mode = set_mode(self.mode, R_ADD)
            self._float("add_exponent", 64 - (eff & 0x7F))
        elif name == "avx":
            self.mode = set_mode(self.mode, R_ADD)
            self._float("change_sign", (self.read(eff) >> 40) & 1)
        elif name == "asx":
            self.mode = set_mode(self.mode, R_LOG)
            a, y = self.floating.shift(self.a.value, self.y.value,
                                       ((self.read(eff) >> 41) & 0x7F) - 64)
            self.a.clock(a)
            self.y.clock(y)
        elif name == "asn":
            self.mode = set_mode(self.mode, R_LOG)
            a, y = self.floating.shift(self.a.value, self.y.value, (eff & 0x7F) - 64)
            self.a.clock(a)
            self.y.clock(y)
        elif name == "aax":
            self.mode = set_mode(self.mode, R_LOG)
            self._arith(AND, self.read(eff))
            self.y.clock(0)
        elif name == "aex":
            self.mode = set_mode(self.mode, R_LOG)
            self.y.clock(self.a.value)
            self._arith(XOR, self.read(eff))
        elif name == "aox":
            self.mode = set_mode(self.mode, R_LOG)
            self._arith(OR, self.read(eff))
            self.y.clock(0)
        elif name == "arx":
            self.mode = set_mode(self.mode, R_MULT)
            self.a.clock(cyclic_add(self.a.value, self.read(eff)))
            self.y.clock(0)
        elif name == "apx":
            self.mode = set_mode(self.mode, R_LOG)
            self.a.clock(pack(self.a.value, self.read(eff)))
            self.y.clock(0)
        elif name == "aux":
            self.mode = set_mode(self.mode, R_LOG)
            self.a.clock(unpack(self.a.value, self.read(eff)))
            self.y.clock(0)
        elif name == "acx":
            self.mode = set_mode(self.mode, R_LOG)
            self.a.clock(cyclic_add(besm6_count_ones(self.a.value), self.read(eff)))
            self.y.clock(0)
        elif name == "anx":
            self.mode = set_mode(self.mode, R_LOG)
            word = self.read(eff)
            if self.a.value != 0:
                bit = besm6_highest_bit(self.a.value)
                a, y = self.floating.shift(self.a.value, self.y.value, 48 - bit)
                self.a.clock(bit)
                self.y.clock(y)
            else:
                self.y.clock(0)
            self.a.clock(cyclic_add(self.a.value, word))
        elif name == "yta":
            if is_logical(self.mode):
                self.a.clock(self.y.value)
            else:
                saved_y = self.y.value
                a = (self.a.value & ~BITS41) | (saved_y & BITS40)
                result = self.floating.add_exponent(
                    a, (eff & 0x7F) - 64, self.mode, saved_y)
                self.a.clock(SATURATE if result.overflow else result.a)
                self.y.clock(saved_y)
                self.overflow = self.overflow or result.overflow
        elif native_register:
            if eff & 0x80:
                self.a.clock(self.native_profile.read_device_register(eff))
                self.mode = set_mode(self.mode, R_LOG)
            else:
                self.native_profile.write_device_register(eff, self.a.value)
        elif native_device:
            # C# DispatchSupervisor routes EXT/*33 to device ports; bit 0x800
            # selects read. This is a logical device transaction, not *70.
            if eff & 0x800:
                self.a.clock(self.native_profile.read_device(eff))
                self.mode = set_mode(self.mode, R_LOG)
            else:
                self.native_profile.write_device(eff, self.a.value)
        elif name == "ita":
            if self.native_profile is not None and self.supervisor_block.is_supervisor:
                self.a.clock(self.supervisor_block.read_modifier(eff & 0x1F))
            else:
                self.a.clock(self.address.get_m(eff & 0xF))
            self.mode = set_mode(self.mode, R_LOG)
        elif name == "ati":
            if self.native_profile is not None and self.supervisor_block.is_supervisor:
                self.supervisor_block.write_modifier(eff & 0x1F, self.a.value & MASK15)
            else:
                self.address.set_m(eff & 0xF, self.a.value & MASK15)
        elif name == "j+m":
            if self.native_profile is not None and self.supervisor_block.is_supervisor:
                target = addr & 0x1F
                value = self.address.get_m(reg)
                if target < 16:
                    value += self.supervisor_block.read_modifier(target)
                self.supervisor_block.write_modifier(target, value & MASK15)
            else:
                target = addr & 0xF
                self.address.set_m(target, self.address.get_m(target) +
                                    self.address.get_m(reg))
        elif name == "mtj":
            if self.native_profile is not None and self.supervisor_block.is_supervisor:
                self.supervisor_block.write_modifier(addr & 0x1F, self.address.get_m(reg))
            else:
                self.address.set_m(addr & 0xF, self.address.get_m(reg))
        elif name == "vtm":
            if self.native_profile is not None and self.supervisor_block.is_supervisor and reg == 0:
                self.supervisor_block.status = (self.supervisor_block.status & ~0x403) | (addr & 0x403)
            else:
                self.address.set_m(reg, addr)
        elif name == "utm":
            if self.native_profile is not None and self.supervisor_block.is_supervisor and reg == 0:
                self.supervisor_block.status = (self.supervisor_block.status & ~0x403) | (addr & 0x403)
            else:
                self.address.set_m(reg, eff)
        elif name == "uj":
            jump = eff
        elif name == "uza":
            self.y.clock(self.a.value)
            if self.floating.branch_zero(self.mode, self.a.value):
                jump = eff
        elif name == "u1a":
            self.y.clock(self.a.value)
            if self.floating.branch_one(self.mode, self.a.value):
                jump = eff
        elif name == "vzm":
            if self.address.get_m(reg) == 0:
                jump = addr
        elif name == "v1m":
            if self.address.get_m(reg) != 0:
                jump = addr
        elif name == "vlm":
            if self.address.get_m(reg) != 0:
                self.address.set_m(reg, self.address.get_m(reg) + 1)
                jump = addr
        elif name == "stx":
            self.write(eff, self.a.value)
            self.address.set_m(15, (self.address.get_m(15) - 1) & MASK15)
            self.a.clock(self.read(self.address.get_m(15)))
            self.mode = set_mode(self.mode, R_LOG)
        elif name == "xts":
            # C# ExecuteXts stores at the old M15, increments M15, then forms
            # the second operand address with the NEW M15 (BeginSecondXts).
            m15 = self.address.get_m(15)
            self.write(m15, self.a.value)
            self.address.set_m(15, (m15 + 1) & MASK15)
            self.a.clock(self.read((addr + self.address.get_m(reg)) & MASK15))
            self.mode = set_mode(self.mode, R_LOG)
        elif name == "its":
            m15 = self.address.get_m(15)
            self.write(m15, self.a.value)
            self.address.set_m(15, m15 + 1)
            if self.native_profile is not None and self.supervisor_block.is_supervisor:
                self.a.clock(self.supervisor_block.read_modifier(eff & 0x1F))
            else:
                self.a.clock(self.address.get_m(eff & 0xF))
            self.mode = set_mode(self.mode, R_LOG)
        elif name == "sti":
            # C# BeginSti/FinishSti: the popped stack pointer (or A for M15)
            # supplies the load address; the target register receives the
            # ORIGINAL accumulator's low 15 bits.
            saved_a = self.a.value
            native_supervisor = (self.native_profile is not None and
                                 self.supervisor_block.is_supervisor)
            target = eff & (0x1F if native_supervisor else 0xF)
            if target == 15:
                load_address = saved_a & MASK15
            else:
                self.address.set_m(15, (self.address.get_m(15) - 1) & MASK15)
                load_address = self.address.get_m(15)
            if native_supervisor:
                popped = self.read(load_address)
                self.supervisor_block.write_modifier(target, saved_a & MASK15)
                self.a.clock(popped)
            else:
                self.address.set_m(target, saved_a & MASK15)
                self.a.clock(self.read(load_address))
            self.mode = set_mode(self.mode, R_LOG)
        elif name == "vjm":
            # C# advances the instruction half before execution, so the saved
            # return point is always K+1 (not the currently fetched half).
            self.address.set_m(reg, (self.fetch.k + 1) & MASK15)
            jump = addr
        elif name == "ij":
            # Return from interrupt/extracode: supervisor_block selects M26/M27
            # by instruction_register & 7, restores M23 status/mode, returns a
            # CpuTransfer (k, right, apply_c). Requires supervisor mode.
            supervisor = getattr(self, "supervisor_block", None)
            if supervisor is None:
                raise UnsupportedInstruction(f"{name}: supervisor block is not attached")
            if self.native_profile is not None:
                cpu_transfer = self.native_profile.supervisor.return_from_interrupt(reg)
            else:
                cpu_transfer = supervisor.return_from_interrupt(reg)
            long_instruction = True
        elif name == "*36":
            if self.address.get_m(reg) == 0:
                jump = addr
        elif name == "rte":
            self.a.clock(((self.mode & eff & 0x7F) << 41) & MASK48)
            self.mode = set_mode(self.mode, R_LOG)
        elif name == "ntr":
            # Mode is not yet a full block; keep the explicit value for tests.
            self.mode = addr & 0x3F
        elif name == "xtr":
            self.mode = (self.read(eff) >> 41) & 0x3F
        elif name == "wtc":
            # FinalizeInstruction without a supervisor: a zero NextC clears
            # ApplyC but leaves the previous C register untouched.
            value = self.read(eff) & MASK15
            if value:
                self.address.c = value
                self.address.apply_c = True
            else:
                self.address.apply_c = False
        elif name == "utc":
            # C/ApplyC is not a jump; it modifies this instruction's address
            # field too. UTC then installs the resulting effective address.
            # A zero result only disables modification (no supervisor here).
            if eff:
                self.address.c = eff
                self.address.apply_c = True
            else:
                self.address.apply_c = False
        elif native_extra or hosted_e57 or name in ("*61", "*63", "*64", "*65", "*67", "*72", "*74", "*75", "*76",
                                      "*50", "*51", "*52", "*53", "*54", "*55", "*56", "*70"):
            if self.native_profile is not None:
                # Native ABI: no hosted callback, no Python/C# service math.
                # C# advances K/H before DispatchSupervisor, then saves K+H.
                # For either original half this is the next word.
                return_word = (self.fetch.k + 1) & MASK15
                cpu_transfer = self.native_profile.enter_extracode(
                    name, eff, return_word)
            else:
                if self.extracode is None:
                    raise UnsupportedInstruction(
                        f"{name}: hosted service is not attached")
                # C#/functional ABI: extracodes receive the effective address
                # in M14.
                self.address.set_m(14, eff)
                # Hosted services read raw memory; publish accepted BRZ writes
                # at this explicit boundary before any service observes RAM.
                self.flush_buffered_writes()
                if self.hardware_blocks is not None:
                    # Observe only: `io.interrupt` decodes E70 and records both
                    # the Python M14 address and the C# M16 address without
                    # driving a device or executing the hosted service.
                    control = None
                    control_address = None
                    if name == "*70":
                        control_address = self.address.c & MASK15
                        control = (self.a.value if control_address == 0
                                   else self.memory.read_math(control_address) & MASK48)
                    self.uvu_block.observe(name, eff, control, control_address)
                jump = self.extracode(name, eff, self)
                # Functional C# ExtracodeInstructionExecutor sets logical R;
                # native DispatchSupervisor does not perform this operation.
                self.mode = set_mode(self.mode, R_LOG)
            # Extracodes are long instructions: the second half-word is consumed.
            long_instruction = True
            if name == "*74" and self.native_profile is None:
                halted = True
        elif name.startswith("*"):
            raise UnsupportedInstruction(f"{name}: extracode not implemented in block machine")
        else:
            raise UnsupportedInstruction(f"{name}: instruction not implemented in block machine")
        if halted:
            # C# advances the instruction half in BeginFetchedInstruction before
            # dispatch. An extracode then consumes its second half, so *74 stops
            # at K+1; an ordinary STOP stops on the advanced half.
            self.flush_buffered_writes()
            self.halted = True
            if long_instruction:
                self.fetch.branch((self.fetch.k + 1) & MASK15)
            else:
                self.fetch.advance()
            self.fetch.stop()
        elif cpu_transfer is not None:
            self.fetch.k = cpu_transfer.k & MASK15
            self.fetch.half = 1 if cpu_transfer.right else 0
            self.address.apply_c = bool(cpu_transfer.apply_c)
            jump = cpu_transfer.k & MASK15
        elif jump is not None:
            self.fetch.branch(jump & MASK15)
        elif long_instruction:
            self.fetch.branch((self.fetch.k + 1) & MASK15)
        else:
            self.fetch.advance()
        result = StepResult(name, eff, jump, self.halted)
        self.trace.append(result)
        return result

    def run(self, max_steps=10000):
        steps = 0
        while not self.halted and steps < max_steps:
            self.step()
            steps += 1
        if not self.halted:
            raise TimeoutError("Block machine did not reach STOP")
        return steps
