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
)

UNSUPPORTED = (
    "hosted_service_dispatch",
    "guest_handler_word_installation",
    "first_monsys_e70_map_drum_to_disk_route",
    "guest_device_port_instructions",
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
        self.io = io
        if io is not None and getattr(io, "machine", None) not in (None, machine):
            raise NativeProfileError("I/O bridge belongs to another machine")
        self.events = []

    # ------------------------------------------------------------- metadata
    def _record(self, event, **fields):
        record = {"event": event, **fields}
        self.events.append(record)
        return record

    def attach_io(self, io):
        if not isinstance(io, NativeIoBridge):
            raise TypeError("io must be a NativeIoBridge")
        if getattr(io, "machine", None) not in (None, self.machine):
            raise NativeProfileError("I/O bridge belongs to another machine")
        self.io = io
        self._record("attach_io", profile=io.report()["profile"])
        return io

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
        irq = self.io.pending_irq
        if irq is None:
            return None
        if self.supervisor.status & EXTERNAL_INTERRUPTS_BLOCKED:
            self._record("external_blocked", ready_bits=irq["ready_bits"])
            return None
        k = self.machine.fetch.k if current_k is None else current_k
        transfer = self.supervisor.enter_external(k)
        if transfer is None:
            return None
        self.supervisor.apply_transfer(transfer)
        self.io.take_interrupt()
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
            "events": [dict(event) for event in self.events],
        }
