"""Hardware extracode I/O path: E70 disk/drum and E74 halt.

This is the hardware-side alternative to the hosted ``BlockIo`` boundary.
Only extracodes with a modelled hardware path are executed:

* ``*70`` is decoded and moved through :class:`UvuAdapter` /
  :class:`UvuTransferEngine` with real machine-memory callbacks.  Disk and
  drum media are caller-supplied word lists; no ``BlockIo``, ``DubnaIO``,
  host tape/disk file or volume mount is imported or called.
* ``*74`` is an ABI halt (the C# service throws ``ProcessorException``).  It
  never touches a device or a host service.

Everything else -- in particular ``*64`` (hosted print/formatting), ``*50``
(hosted math) and ``*61`` (hosted terminal) -- raises
:class:`UnsupportedExtracode`.  ``console_io`` models supervisor ports, not
the complete E64 line-formatting/terminal contract, so it is not used as a
substitute and no fake success is returned.

The E70 control word address is the ABI ``eff`` argument.  ``machine_core``
writes that value into M14 before dispatch; C# reads the same cell as
``GetM(M16)`` with ``M16 == 14``.  The actual M14 cell is recorded next to
the ABI argument so a divergence is visible instead of being silently
resolved.
"""
from __future__ import annotations

import copy
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from uvu_adapter import UvuAdapter  # noqa: E402
from uvu_block import (  # noqa: E402
    CHANNEL3_FREE, CHANNEL4_FREE, DRUM1_FREE, DRUM2_FREE,
)
from uvu_transfer import MASK48, MASK50  # noqa: E402

MASK15 = (1 << 15) - 1
MEMORY_WORDS = 32768

TIMING_STATUS = "unknown"

SUPPORTED = {
    "*70": ("E70 disk/drum exchange through UvuAdapter + UvuTransferEngine "
            "with raw machine-memory callbacks"),
    "*74": "ABI halt/exception; no device and no host service",
}

UNSUPPORTED = {
    "*50": "hosted math service; no hardware math extracode path in this slice",
    "*51": "hosted math elementary function; no hardware path",
    "*52": "hosted math elementary function; no hardware path",
    "*53": "hosted math elementary function; no hardware path",
    "*54": "hosted math elementary function; no hardware path",
    "*55": "hosted math elementary function; no hardware path",
    "*56": "hosted math elementary function; no hardware path",
    "*57": "hosted tape/file mount service (E57); no hardware path in this slice",
    "*60": "reserved extracode; no C# handler semantics, no hardware path",
    "*61": ("hosted terminal service; console_io models supervisor ports, "
            "not the complete E61 terminal protocol"),
    "*62": "reserved extracode; no C# handler semantics, no hardware path",
    "*63": "hosted system service; its subcommand table is not a device",
    "*64": ("hosted print/formatting service; console_io models supervisor "
            "ports but does not provide the complete E64 contract"),
    "*65": "hosted system service; ALLTOISO table is not modelled",
    "*66": "reserved extracode; no C# handler semantics, no hardware path",
    "*67": "hosted debug-watch service; no hardware path",
    "*71": "hosted terminal service; no hardware path",
    "*72": "hosted system service; no hardware path",
    "*73": "hosted no-op service; no hardware path",
    "*75": "hosted system service (store A into M14); no hardware path",
    "*76": "hosted system service; no hardware path",
    "*200": "hosted no-op service (E20); no hardware path",
    "*210": "hosted semaphore no-op service (E21); no hardware path",
}

_GENERIC_UNSUPPORTED = (
    "no hardware service is modelled for this extracode; the hosted "
    "BlockIo/DubnaIO path is not substituted")

ASSUMPTIONS = (
    "The E70 control word address is the ABI eff argument, which "
    "machine_core writes into M14 (C# M16 == register 14); address 0 selects "
    "A, otherwise a 48-bit control word is read from raw memory.",
    "The M14 cell is recorded beside the ABI argument so a divergence is "
    "reported instead of being silently resolved.",
    "*70 is executed as a complete logical DMA sequence inside one call when "
    "auto_run is enabled; no completion delay or interrupt latency is claimed.",
    "Disk units 24..39 map to engine disk units 0..15 and only drum units 0 "
    "and 1 are attached; this is adapter routing policy, not a hardware "
    "passport.",
    "Memory callbacks use raw 15-bit mathematical addresses, so address 0 is "
    "a real DMA target, not the zero operand.",
    "The adapter moves channel service words before payload words; C# hosted "
    "E70 moves payload only.  This side effect is inherited from the adapter.",
    "Ready bits are read from UvuTransferEngine.interrupt_bits; UvuBlock "
    "external bits are an observation record, not the authority.",
    "No BlockIo, DubnaIO, host file, mount or console/printer device is "
    "consulted by this path.",
)

UNMODELLED = (
    "host tape/disk files and volume mounts (deliberately absent)",
    "MapDrumToDisk/physIo policy (adapter rejects it)",
    "E70 disk head seek (control bit 40)",
    "asynchronous completion delay, interrupt latency and electrical timing",
    "DMA/memory arbitration, DRAM refresh and pinout",
    "*63/*65/*67/*72/*75/*76 hosted system services",
    "*50..*56 hosted math services",
    "*61/*71 hosted terminal services",
    "*64 hosted print/formatting service",
    "guest OS extracode/interrupt handler and S7 boot integration",
)


class HardwareIoPathError(RuntimeError):
    """Base class: an unsupported or impossible hardware I/O action."""


class UnsupportedExtracode(HardwareIoPathError):
    """The extracode has no hardware service and is refused explicitly."""

    def __init__(self, name, reason=None):
        self.name = name
        self.reason = _GENERIC_UNSUPPORTED if reason is None else reason
        super().__init__(f"{name}: {self.reason}")


class HardwareHalt(HardwareIoPathError):
    """``*74`` raised as an exception instead of the ABI halt return."""

    def __init__(self, eff, machine):
        self.eff = eff
        self.machine = machine
        super().__init__(
            f"*74: ABI halt/exception at eff={eff:#06o}; no host service")


class HardwareIoPath:
    """Execute hardware-backed extracodes for one :class:`BlockMachine`.

    ``machine.extracode = HardwareIoPath(machine)`` is the intended use.
    Each call has the same ``(name, eff, machine)`` signature as
    ``BlockMachine.extracode``.
    """

    def __init__(self, machine=None, *, auto_run=True, e74_exception=False,
                 max_steps_per_transfer=1_000_000):
        if type(auto_run) is not bool:
            raise TypeError("auto_run must be bool")
        if type(e74_exception) is not bool:
            raise TypeError("e74_exception must be bool")
        if (type(max_steps_per_transfer) is not int
                or max_steps_per_transfer < 1):
            raise ValueError("max_steps_per_transfer must be positive")
        self.machine = None
        self.adapter = None
        self.auto_run = auto_run
        self.e74_exception = e74_exception
        self.max_steps_per_transfer = max_steps_per_transfer
        self.transfers = []
        self.control_words = []
        self.rejected_calls = []
        self.halts = []
        self.halted = False
        if machine is not None:
            self.bind(machine)

    # ── binding and media ─────────────────────────────────────────────────
    def bind(self, machine):
        """Attach the path to a machine and create its UVU adapter once."""
        if machine is None:
            raise TypeError("machine must not be None")
        if self.machine is not None:
            if self.machine is machine:
                return self.adapter
            raise HardwareIoPathError(
                "HardwareIoPath is bound to one machine; create a second "
                "path for another machine")
        memory = getattr(machine, "memory", None)
        if not callable(getattr(memory, "read_math", None)) or not callable(
                getattr(memory, "write_math", None)):
            raise TypeError("machine.memory must provide read_math/write_math")
        if not callable(getattr(getattr(machine, "address", None), "get_m",
                                None)):
            raise TypeError("machine.address must provide get_m")
        if getattr(machine, "a", None) is None:
            raise TypeError("machine must provide A")
        self.machine = machine
        self.adapter = UvuAdapter(
            self._read_raw,
            self._write_raw,
            uvu_block=getattr(machine, "uvu_block", None),
            memory_words=MEMORY_WORDS,
        )
        return self.adapter

    def _ensure(self, machine):
        if self.machine is None:
            return self.bind(machine)
        if self.machine is not machine:
            raise HardwareIoPathError(
                "HardwareIoPath received a different machine than it is "
                "bound to")
        return self.adapter

    # ── real memory callbacks ─────────────────────────────────────────────
    def _read_raw(self, address):
        return self.machine.memory.read_math(address & MASK15) & MASK50

    def _write_raw(self, address, value):
        self.machine.memory.write_math(address & MASK15, value & MASK50)

    # ── media attachment (engine units, not E70 unit numbers) ─────────────
    def attach_disk(self, engine_unit, words, read_only=True):
        """Attach a disk image: engine unit 0..15 == E70 unit 24..39."""
        if self.adapter is None:
            raise HardwareIoPathError(
                "bind a machine before attaching disk media")
        return self.adapter.attach_disk(engine_unit, words,
                                        read_only=read_only)

    def attach_drum(self, controller, words, read_only=False):
        """Attach a drum image to controller 0 or 1 (E70 drum unit 0/1)."""
        if self.adapter is None:
            raise HardwareIoPathError(
                "bind a machine before attaching drum media")
        return self.adapter.attach_drum(controller, words,
                                        read_only=read_only)

    # ── E70 control word ──────────────────────────────────────────────────
    def _read_control(self, eff, machine):
        """Resolve the *70 control word and record its source explicitly."""
        abi_eff = eff & MASK15
        try:
            m14_cell = machine.address.get_m(14) & MASK15
        except (AttributeError, IndexError):
            m14_cell = None
        if abi_eff == 0:
            control = machine.a.value & MASK48
            source = "A (M14/C# M16 == 0)"
        else:
            control = machine.memory.read_math(abi_eff) & MASK48
            source = f"memory[M14/C# M16 == {abi_eff:#06o}]"
        return control, {
            "register": "M14 (C# M16 == 14)",
            "abi_eff": abi_eff,
            "m14_cell": m14_cell,
            "m14_matches_abi": (None if m14_cell is None
                                else m14_cell == abi_eff),
            "source": source,
            "value": control,
            "accepted": None,
        }

    # ── dispatch ──────────────────────────────────────────────────────────
    def __call__(self, name, eff, machine):
        if name == "*70":
            return self._e70(eff, machine)
        if name == "*74":
            return self._e74(eff, machine)
        reason = UNSUPPORTED.get(name, _GENERIC_UNSUPPORTED)
        self.rejected_calls.append(
            {"name": name, "eff": eff, "reason": reason})
        raise UnsupportedExtracode(name, reason)

    def _e70(self, eff, machine):
        adapter = self._ensure(machine)
        control, fixation = self._read_control(eff, machine)
        self.control_words.append(fixation)
        try:
            transfer = adapter.begin_e70(control)
        except Exception:
            fixation["accepted"] = False
            raise
        fixation["accepted"] = True

        route = dict(adapter.last_route or {})
        kind = route.get("route")
        if kind == "disk":
            channel = route["channel"]
            ready_bit = CHANNEL3_FREE if channel == 0 else CHANNEL4_FREE
            completed_before = adapter.engine.channels[channel].completed
            words_planned = 8 + 1024  # service words + full zone payload
            route_key = ("disk", channel)
        elif kind == "drum":
            controller = route["controller"]
            ready_bit = DRUM1_FREE if controller == 0 else DRUM2_FREE
            completed_before = adapter.engine.completed_drum_transfers
            service = 2 if transfer.sect_io else 8
            words_planned = service + transfer.words
            route_key = ("drum", controller)
        else:
            raise HardwareIoPathError(f"adapter returned unknown route {kind!r}")

        record = {
            "name": "*70",
            "route": kind,
            "unit": transfer.unit,
            "engine_unit": route.get("engine_unit"),
            "channel": route.get("channel"),
            "controller": route.get("controller"),
            "is_read": transfer.is_read,
            "zone": route.get("zone"),
            "sector": route.get("sector"),
            "memory_address": transfer.mem_address,
            "words_planned": words_planned,
            "words": 0,
            "ready_bit": ready_bit,
            "ready_after": None,
            "completed": False,
            "control": copy.deepcopy(fixation),
            "_route_key": route_key,
            "_completed_before": completed_before,
        }
        self.transfers.append(record)
        if self.auto_run:
            self._run_pending_records()
        return None

    def _e74(self, eff, machine):
        self.halted = True
        self.halts.append({"name": "*74", "eff": eff})
        if getattr(machine, "halted", None) is not None:
            machine.halted = True
        if self.e74_exception:
            raise HardwareHalt(eff, machine)
        return None

    # ── execution and ready state ─────────────────────────────────────────
    def _counter(self, route_key):
        kind, index = route_key
        if kind == "disk":
            return self.adapter.engine.channels[index].completed
        return self.adapter.engine.completed_drum_transfers

    def _refresh_records(self):
        if self.adapter is None:
            return
        bits = self.adapter.engine.interrupt_bits
        for record in self.transfers:
            if record["completed"]:
                continue
            if self._counter(record["_route_key"]) > record["_completed_before"]:
                record["completed"] = True
                record["words"] = record["words_planned"]
                record["ready_after"] = bool(bits & record["ready_bit"])

    def _run_pending_records(self):
        executed = self.adapter.run(self.max_steps_per_transfer)
        self._refresh_records()
        return executed

    def run_pending(self, max_steps=None):
        """Drive scheduled transfers; returns the number of logical beats."""
        if self.adapter is None or not self.adapter.engine.pending:
            return 0
        if max_steps is None:
            max_steps = self.max_steps_per_transfer
        before = self.adapter.transferred_words
        self.adapter.run(max_steps)
        executed = self.adapter.transferred_words - before
        self._refresh_records()
        return executed

    def ready(self):
        """Ready bits from the transfer engine (authoritative in this slice)."""
        if self.adapter is None:
            return {
                "bound": False,
                "channel3_free": False,
                "channel4_free": False,
                "drum1_free": False,
                "drum2_free": False,
                "bits": 0,
            }
        result = dict(self.adapter.ready())
        result["bound"] = True
        return result

    def status(self):
        adapter = self.adapter
        return {
            "bound": adapter is not None,
            "pending": 0 if adapter is None else adapter.engine.pending,
            "transfers": len(self.transfers),
            "transferred_words": (0 if adapter is None
                                  else adapter.transferred_words),
            "ready": self.ready(),
            "halted": self.halted,
        }

    # ── reporting ─────────────────────────────────────────────────────────
    @staticmethod
    def _public_record(record):
        return {key: copy.deepcopy(value)
                for key, value in record.items()
                if not key.startswith("_")}

    def report(self):
        adapter = self.adapter
        return {
            "scope": ("hardware extracode path: E70 disk/drum through the "
                      "logical UVU channel engine, E74 ABI halt; no hosted "
                      "block I/O"),
            "timing_status": TIMING_STATUS,
            "host_services": ("none: BlockIo/DubnaIO, host files and mounts "
                              "are not imported or called"),
            "bound": adapter is not None,
            "supported": dict(SUPPORTED),
            "unsupported": dict(UNSUPPORTED),
            "transfers": [self._public_record(record)
                          for record in self.transfers],
            "transfer_count": len(self.transfers),
            "transferred_words": (0 if adapter is None
                                  else adapter.transferred_words),
            "pending": 0 if adapter is None else adapter.engine.pending,
            "ready": self.ready(),
            "control_words": [copy.deepcopy(item)
                              for item in self.control_words],
            "halts": [dict(item) for item in self.halts],
            "halted": self.halted,
            "rejected_calls": [dict(item) for item in self.rejected_calls],
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "sources": [
                "HostedStorageService.Transfers.cs (E70 field decode)",
                "SupervisorIoController.Exchange.cs (UvuTransferEngine)",
                "uvu_adapter.py (route mapping)",
                "machine_core.py (M14/C# M16 extracode ABI)",
            ],
        }


def main():
    import json
    print(json.dumps(HardwareIoPath().report(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
