"""Opt-in native machine profile (W1): one owner per execution boundary.

Attaching this profile is the only way the W1 supervisor, memory and device
bridges affect a machine.  A default :class:`chips.machine_core.BlockMachine`
is unchanged: it keeps hosted extracode dispatch and the existing BRZ/pipeline
owner.  In native mode:

* extracodes enter the guest vector through :class:`NativeSupervisor` and never
  call ``self.extracode(...)``;
* operand/instruction accesses go through :class:`PhysicalMemoryBridge`, which
  owns BRZ/BRS and raw50 control policy for this profile;
* device completion latches ``0x141`` in :class:`NativeIoBridge` and the machine
  enters the guest vector at an instruction boundary.

This is an ABI/host-free-contract slice, not an OS boot: no real MONSYS handler
words are installed, no guest I/O port execution is claimed and
``hardwareOsBootProven`` remains ``false``.  Timing status is ``unknown``.
"""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from native_io_bridge import NativeIoBridge  # noqa: E402
from native_irq_delivery import NativeIrqDelivery  # noqa: E402
from native_device_ports import NativeDevicePorts  # noqa: E402
from native_supervisor import (  # noqa: E402
    EXTERNAL_INTERRUPTS_BLOCKED,
    NativeSupervisor,
)
from physical_memory_bridge import PhysicalMemoryBridge  # noqa: E402

PROFILE = "w1-native-profile"
TIMING_STATUS = "unknown"

SUPPORTED = (
    "opt_in_native_extracode_entry",
    "native_50_bit_memory_accesses",
    "device_completion_to_0x141",
    "ij_return_through_existing_machine_path",
    "single_owner_irq_handoff_with_explicit_ack_refusal",
    "opt_in_guest_disk_drum_ports_subset",
)

UNSUPPORTED = (
    "hosted_service_dispatch",
    "guest_handler_word_installation",
    "first_monsys_e70_map_drum_to_disk_route",
    "guest_device_port_instructions_outside_selected_disk_drum_subset",
    "hardware_os_boot",
    "electrical_timing",
)


class NativeProfileError(RuntimeError):
    """The requested native attachment would split an owner or change S7."""


class NativeProfile:
    def __init__(self, machine, *, memory=None, io=None):
        supervisor_block = getattr(machine, "supervisor_block", None)
        if supervisor_block is None:
            raise NativeProfileError(
                "native profile requires the integrated hardware-block machine")
        if getattr(machine, "hardware_blocks", None) is None:
            raise NativeProfileError("machine hardware blocks are not attached")
        self.machine = machine
        self.supervisor = NativeSupervisor(supervisor_block, machine=machine)
        self.memory = memory if memory is not None else PhysicalMemoryBridge(
            backing=machine.memory)
        if getattr(self.memory, "backing", None) is not machine.memory:
            raise NativeProfileError(
                "memory bridge must wrap the machine's single memory owner")
        self.io = None
        self.events = []
        self.irq_delivery = None
        self.device_ports = None
        if io is not None:
            self.attach_io(io)

    # ------------------------------------------------------------- metadata
    def _record(self, event, **fields):
        record = {"event": event, **fields}
        self.events.append(record)
        return record

    def attach_io(self, io):
        if not isinstance(io, NativeIoBridge):
            raise TypeError("io must be a NativeIoBridge")
        if self.io is not None and self.io is not io:
            raise NativeProfileError("native I/O owner is already attached")
        if getattr(io, "machine", None) not in (None, self.machine):
            raise NativeProfileError("I/O bridge belongs to another machine")
        if (not callable(getattr(self.memory, "dma_read_word", None)) or
                not callable(getattr(self.memory, "dma_write_word", None)) or
                io.adapter.read_raw != self.memory.dma_read_word or
                io.adapter.write_raw != self.memory.dma_write_word):
            raise NativeProfileError(
                "I/O DMA callbacks must use the native memory owner's DMA methods")
        if io.adapter.uvu_block is not self.machine.uvu_block:
            raise NativeProfileError("I/O interrupt block must be the machine's owner")
        self.io = io
        self.irq_delivery = NativeIrqDelivery(io)
        self._record("attach_io", profile=io.report()["profile"])
        return io

    def attach_device_ports(self, ports):
        if not isinstance(ports, NativeDevicePorts):
            raise TypeError("ports must be a NativeDevicePorts")
        if self.io is not ports.io:
            raise NativeProfileError("ports must share the attached I/O owner")
        if self.device_ports is not None and self.device_ports is not ports:
            raise NativeProfileError("native device-port owner is already attached")
        self.device_ports = ports
        self._record("attach_device_ports", scope=ports.report()["scope"])
        return ports

    def read_device(self, address):
        self.supervisor.supervisor.require_supervisor()
        if self.device_ports is None:
            raise NativeProfileError("native device ports are not attached")
        return self.device_ports.read(address)

    def write_device(self, address, value):
        self.supervisor.supervisor.require_supervisor()
        if self.device_ports is None:
            raise NativeProfileError("native device ports are not attached")
        ack_pending = (self.irq_delivery is not None and
                       self.irq_delivery.snapshot()["ack_required"])
        return self.device_ports.write(address, value, ack_pending=ack_pending)

    def read_device_register(self, address):
        self.supervisor.supervisor.require_supervisor()
        if self.device_ports is None:
            raise NativeProfileError("native device ports are not attached")
        register = address & 0x7F
        result = self.device_ports.read_register(register)
        # C# SupervisorControl.ReadRegister(037) merges internal and external.
        return (result | self.supervisor.supervisor.internal_interrupts) & ((1 << 48) - 1)

    def write_device_register(self, address, value):
        self.supervisor.supervisor.require_supervisor()
        if self.device_ports is None:
            raise NativeProfileError("native device ports are not attached")
        return self.device_ports.write_register(address & 0x7F, value)

    # ----------------------------------------------------------- memory hooks
    def _invert_store(self):
        return (self.supervisor.supervisor.invert_left_store,
                self.supervisor.supervisor.invert_right_store)

    def read_math(self, address):
        invert_left, invert_right = self._invert_store()
        return self.memory.read_math(
            address, supervisor=self.supervisor.supervisor.is_supervisor,
            protection_blocked=bool(self.supervisor.status & 0x002))

    def write_math(self, address, value):
        invert_left, invert_right = self._invert_store()
        return self.memory.write_math(
            address, value, invert_left=invert_left, invert_right=invert_right,
            supervisor=self.supervisor.supervisor.is_supervisor,
            protection_blocked=bool(self.supervisor.status & 0x002))

    def fetch_word(self, address):
        return self.memory.fetch_instruction(
            address, right=bool(self.machine.fetch.half),
            protection_blocked=bool(self.supervisor.status & 0x002),
            supervisor=self.supervisor.supervisor.is_supervisor)

    def flush(self):
        published = self.memory.flush_all()
        self._record("memory_barrier", published=published)
        return published

    # ----------------------------------------------------------- extracodes
    @staticmethod
    def opcode_from_name(name):
        if not isinstance(name, str) or not name.startswith("*") or len(name) < 2:
            raise NativeProfileError(f"bad extracode name: {name!r}")
        try:
            mnemonic = int(name[1:], 8)
            # Long extracodes are encoded as opcode 0x80/0x88, not 0o20/0o21.
            if mnemonic in (0o20, 0o21):
                return {0o20: 0x80, 0o21: 0x88}[mnemonic]
            return mnemonic
        except ValueError as error:
            raise NativeProfileError(f"bad extracode name: {name!r}") from error

    def enter_extracode(self, name, effective_address, return_word,
                        *, control=None):
        """Enter a guest vector instead of calling a hosted service callback."""
        opcode = self.opcode_from_name(name)
        transfer = self.supervisor.enter_extracode(
            opcode, effective_address, return_word)
        self.supervisor.commit_extracode_address(transfer)
        self._record(
            "enter_extracode", name=name, opcode=opcode,
            vector=transfer.k, effective_address=effective_address,
            return_word=return_word, hosted_callback=False)
        return transfer

    # ------------------------------------------------------------- interrupts
    def deliver_external(self, current_k=None):
        """Take one latched device IRQ and enter the guest at ``0x141``."""
        if self.io is None:
            return None
        if self.irq_delivery is None or self.irq_delivery.io is not self.io:
            self.irq_delivery = NativeIrqDelivery(self.io)
        irq = self.io.pending_irq()
        if irq is None:
            return None
        # A completion is not automatically a pending interrupt in the C#
        # controller: the source must also be enabled by the external mask.
        if isinstance(self.io, NativeIoBridge):
            masked = self.io.adapter.uvu_block.pending_external()
            if not (masked & irq["ready_bits"]):
                self._record("external_mask_blocked", ready_bits=irq["ready_bits"])
                return None
        k = self.machine.fetch.k if current_k is None else current_k
        transfer = self.irq_delivery.deliver_external(self.supervisor, k)
        if transfer is None:
            if self.supervisor.status & EXTERNAL_INTERRUPTS_BLOCKED:
                self._record("external_blocked", ready_bits=irq["ready_bits"])
            return None
        self.supervisor.apply_transfer(transfer)
        record = {
            "event": "external_entry", "vector": transfer.k, "k": k,
            "ready_bits": irq["ready_bits"], "source": irq["source"],
        }
        self.events.append(record)
        return record

    def deliver_external_if_pending(self):
        return self.deliver_external()

    # --------------------------------------------------------------- report
    def report(self):
        return {
            "profile": PROFILE,
            "supported": list(SUPPORTED),
            "unsupported": list(UNSUPPORTED),
            "timing_status": TIMING_STATUS,
            "hardwareOsBootProven": False,
            "supervisor": self.supervisor.report(),
            "memory": self.memory.report(),
            "io": self.io.report() if self.io is not None else None,
            "device_ports": self.device_ports.report() if self.device_ports is not None else None,
            "irq_delivery": self.irq_delivery.report() if self.irq_delivery is not None else None,
            "events": [dict(event) for event in self.events],
        }
