"""Opt-in hardware I/O profile for :class:`machine_core.BlockMachine`.

This module is a standalone factory: it attaches an existing
:class:`hardware_io_path.HardwareIoPath` and an existing
:class:`mass_storage.MassStorage` to one machine through the machine's own raw
memory callbacks.  It does not patch ``machine_core``, does not import
``block_io``/``dubna``/``drum`` and never opens a host file or performs a mount.
Importing this module or constructing a :class:`BlockMachine` changes nothing;
the profile exists only after an explicit ``HardwareIoProfile(machine)`` or
``HardwareIoProfile().attach(machine)`` call.

Both objects share one :class:`uvu_adapter.UvuAdapter` (and therefore one
``UvuTransferEngine``): ``HardwareIoPath`` owns the extracode ABI dispatch and
the control-word fixation, while ``MassStorage`` owns the logical disk/drum
image facade.  Every payload word moves through the same
``machine.memory.read_math``/``write_math`` callbacks, so address 0 is a real
DMA cell even though ``machine.read(0)`` remains the zero operand.
"""
from __future__ import annotations

import copy
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from hardware_io_path import (  # noqa: E402
    ASSUMPTIONS as PATH_ASSUMPTIONS,
    MEMORY_WORDS,
    SUPPORTED as PATH_SUPPORTED,
    TIMING_STATUS as PATH_TIMING_STATUS,
    UNMODELLED as PATH_UNMODELLED,
    UNSUPPORTED as PATH_UNSUPPORTED,
    HardwareIoPath,
)
from mass_storage import (  # noqa: E402
    ASSUMPTIONS as STORAGE_ASSUMPTIONS,
    SUPPORTED as STORAGE_SUPPORTED,
    UNMODELLED as STORAGE_UNMODELLED,
    UNSUPPORTED as STORAGE_UNSUPPORTED,
    MassStorage,
)

PROFILE = "hardware-io"
TIMING_STATUS = PATH_TIMING_STATUS
HOST_SERVICES = (
    "none: BlockIo/DubnaIO, host files, mounts and hosted print/math/terminal "
    "services are not imported or called")

SUPPORTED = {
    "*70": PATH_SUPPORTED["*70"],
    "*74": PATH_SUPPORTED["*74"],
    "disk": STORAGE_SUPPORTED["disk"],
    "drum": STORAGE_SUPPORTED["drum"],
    "media": ("in-memory disk/drum images attached by MassStorage on the "
              "same UvuAdapter/UvuTransferEngine as the E70 dispatch"),
}

UNSUPPORTED = dict(PATH_UNSUPPORTED)
UNSUPPORTED["tape"] = STORAGE_UNSUPPORTED["tape"]
UNSUPPORTED["disk_units_40_55"] = STORAGE_UNSUPPORTED["disk_units_40_55"]
UNSUPPORTED["drum_units_2_23"] = STORAGE_UNSUPPORTED["drum_units_2_23"]

ROUTES = {
    "disk": ("*70 E70 unit 24..39 -> UvuAdapter engine unit 0..15 -> "
             "disk channel 0/1 -> raw machine-memory callbacks"),
    "drum": ("*70 E70 unit 0/1 -> UvuAdapter drum controller 0/1 -> "
             "raw machine-memory callbacks"),
    "halt": "*74 -> ABI halt/exception; no device, no host service",
    "unsupported": ("*64, *50, *61, *57, *71, *20/*21 and every other non-hardware "
                    "extracode -> explicit UnsupportedExtracode"),
}

PROFILE_ASSUMPTIONS = (
    "The profile is opt-in: importing this module, creating a BlockMachine "
    "and the default S7 path are unchanged until attach() is called.",
    "HardwareIoPath and MassStorage share one UvuAdapter and one "
    "UvuTransferEngine; E70 dispatch and media snapshots see the same engine.",
    "The callbacks are the machine's existing memory.read_math/write_math "
    "bound methods; no host file, mount, BlockIo or DubnaIO is involved.",
    "machine.extracode is replaced only by an explicit attach; an already "
    "attached service requires replace_extracode=True instead of being "
    "silently substituted.",
    "The *70 control word address is the ABI eff argument written to M14 "
    "(C# M16 == register 14); eff == 0 selects A, and raw address 0 is a real "
    "DMA target.",
    "A transfer is a complete logical DMA sequence inside one call when "
    "auto_run is enabled; no completion delay or interrupt latency is "
    "claimed.",
)

PROFILE_UNMODELLED = (
    "BlockIo, DubnaIO and S7 boot integration (deliberately absent)",
    "host disk/tape files, volume mounts and guest device drivers",
    "guest OS extracode/interrupt handler and the hosted service table",
    "asynchronous completion delay, interrupt latency and electrical timing",
)


def _unique(items):
    seen = set()
    result = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return tuple(result)


ASSUMPTIONS = _unique(
    PROFILE_ASSUMPTIONS + PATH_ASSUMPTIONS + STORAGE_ASSUMPTIONS)
UNMODELLED = _unique(
    PROFILE_UNMODELLED + PATH_UNMODELLED + STORAGE_UNMODELLED)

UNBOUND_READY = {
    "bound": False,
    "channel3_free": False,
    "channel4_free": False,
    "drum1_free": False,
    "drum2_free": False,
    "bits": 0,
}


def _public(record):
    return {key: copy.deepcopy(value)
            for key, value in record.items()
            if not key.startswith("_")}


def _describe_service(service):
    kind = type(service)
    return f"{kind.__module__}.{kind.__name__}"


class HardwareIoProfileError(RuntimeError):
    """The profile cannot be attached to this machine or used unbound."""


class HardwareIoProfile:
    """Attach the hardware I/O path and mass-storage facade to one machine.

    ``profile = HardwareIoProfile(machine)`` or
    ``profile = HardwareIoProfile(); profile.attach(machine)`` installs the
    path as ``machine.extracode``.  Without that explicit call the machine,
    including the S7 boot path, is untouched.
    """

    def __init__(self, machine=None, *, auto_run=True, e74_exception=False,
                 max_steps_per_transfer=1_000_000,
                 memory_words=MEMORY_WORDS, replace_extracode=False):
        if type(auto_run) is not bool:
            raise TypeError("auto_run must be bool")
        if type(e74_exception) is not bool:
            raise TypeError("e74_exception must be bool")
        if type(replace_extracode) is not bool:
            raise TypeError("replace_extracode must be bool")
        if (type(max_steps_per_transfer) is not int
                or max_steps_per_transfer < 1):
            raise ValueError("max_steps_per_transfer must be positive")
        if type(memory_words) is not int or memory_words < 1:
            raise ValueError("memory_words must be positive")
        self.auto_run = auto_run
        self.e74_exception = e74_exception
        self.max_steps_per_transfer = max_steps_per_transfer
        self.memory_words = memory_words
        self.replace_extracode = replace_extracode
        self.machine = None
        self.path = None
        self.storage = None
        self.attached = False
        self.replaced_extracode = None
        self.callbacks = {
            "attached": False,
            "read_raw": None,
            "write_raw": None,
            "read_callable": False,
            "write_callable": False,
            "shared_adapter": False,
            "adapter_owner": None,
            "uvu_block": None,
            "memory_words": memory_words,
        }
        if machine is not None:
            self.attach(machine)

    # ── explicit installation ─────────────────────────────────────────────
    def attach(self, machine):
        """Install the profile on ``machine``; idempotent for the same one."""
        if machine is None:
            raise TypeError("machine must not be None")
        if self.machine is not None:
            if self.machine is machine:
                return self.path
            raise HardwareIoProfileError(
                "HardwareIoProfile is attached to one machine; create a "
                "second profile for another machine")
        memory = getattr(machine, "memory", None)
        if (not callable(getattr(memory, "read_math", None))
                or not callable(getattr(memory, "write_math", None))):
            raise TypeError("machine.memory must provide read_math/write_math")
        if not callable(getattr(getattr(machine, "address", None), "get_m",
                                None)):
            raise TypeError("machine.address must provide get_m")
        if getattr(machine, "a", None) is None:
            raise TypeError("machine must provide A")

        existing = getattr(machine, "extracode", None)
        if existing is not None and not self.replace_extracode:
            raise HardwareIoProfileError(
                f"machine.extracode is already {_describe_service(existing)}; "
                "pass replace_extracode=True to replace it explicitly")

        read_raw = memory.read_math
        write_raw = memory.write_math
        storage = MassStorage(
            read_raw=read_raw,
            write_raw=write_raw,
            memory_words=self.memory_words,
            uvu_block=getattr(machine, "uvu_block", None),
        )
        path = HardwareIoPath(
            machine,
            auto_run=self.auto_run,
            e74_exception=self.e74_exception,
            max_steps_per_transfer=self.max_steps_per_transfer,
        )
        # One engine for the ABI dispatch and the media facade.  The path's
        # freshly created adapter is discarded before any transfer is made.
        path.adapter = storage.adapter

        self.machine = machine
        self.path = path
        self.storage = storage
        self.attached = True
        self.replaced_extracode = (None if existing is None
                                   else _describe_service(existing))
        self.callbacks = {
            "attached": True,
            "read_raw": "machine.memory.read_math",
            "write_raw": "machine.memory.write_math",
            "read_callable": callable(read_raw),
            "write_callable": callable(write_raw),
            "shared_adapter": True,
            "adapter_owner": "MassStorage.adapter (shared with HardwareIoPath)",
            "uvu_block": ("machine.uvu_block" if getattr(machine, "uvu_block",
                                                         None) is not None
                          else "UvuBlock owned by MassStorage"),
            "memory_words": self.memory_words,
        }
        machine.extracode = path
        return path

    def _require(self):
        if self.storage is None or self.path is None:
            raise HardwareIoProfileError(
                "attach a machine before using the hardware I/O profile")
        return self.storage

    # ── media (logical images, no host files or mounts) ───────────────────
    def attach_disk(self, unit, words=None, read_only=None, scratch=False,
                    volume=None):
        return self._require().attach_disk(
            unit, words, read_only=read_only, scratch=scratch, volume=volume)

    def attach_drum(self, controller, words=None, read_only=None,
                    scratch=False):
        return self._require().attach_drum(
            controller, words, read_only=read_only, scratch=scratch)

    def snapshot_disk(self, unit):
        return self._require().snapshot_disk(unit)

    def snapshot_drum(self, controller):
        return self._require().snapshot_drum(controller)

    def images(self):
        return self._require().images()

    # ── execution state ───────────────────────────────────────────────────
    def run_pending(self, max_steps=None):
        return 0 if self.path is None else self.path.run_pending(max_steps)

    def ready(self):
        return copy.deepcopy(UNBOUND_READY) if self.path is None \
            else self.path.ready()

    def status(self):
        if self.path is None:
            return {
                "profile": PROFILE,
                "attached": False,
                "pending": 0,
                "transfers": 0,
                "transferred_words": 0,
                "ready": copy.deepcopy(UNBOUND_READY),
            }
        result = dict(self.path.status())
        result["profile"] = PROFILE
        result["attached"] = True
        result["storage"] = self.storage.status()
        return result

    # ── report ────────────────────────────────────────────────────────────
    def report(self):
        path = self.path
        storage = self.storage
        adapter = None if path is None else path.adapter
        transfers = [] if path is None else [
            _public(record) for record in path.transfers]
        storage_report = None
        if storage is not None:
            storage_report = {
                "images": storage.images(),
                "transfers": len(storage.transfers),
                "header_reads": len(storage.header_reads),
                "errors": storage.errors(),
            }
        return {
            "profile": PROFILE,
            "attached": self.attached,
            "machine": (None if self.machine is None
                        else type(self.machine).__name__),
            "extracode": (None if path is None
                          else _describe_service(path)),
            "replaced_extracode": self.replaced_extracode,
            "routes": dict(ROUTES),
            "last_route": (None if adapter is None
                           else copy.deepcopy(adapter.last_route)),
            "callbacks": copy.deepcopy(self.callbacks),
            "transfers": transfers,
            "transfer_count": len(transfers),
            "storage_transfers": (0 if storage is None
                                  else len(storage.transfers)),
            "transferred_words": (0 if adapter is None
                                  else adapter.transferred_words),
            "pending": 0 if adapter is None else adapter.engine.pending,
            "ready": self.ready(),
            "control_words": ([] if path is None
                              else copy.deepcopy(path.control_words)),
            "halts": [] if path is None else [dict(item) for item in path.halts],
            "halted": False if path is None else path.halted,
            "rejected_calls": ([] if path is None
                               else [dict(item) for item in path.rejected_calls]),
            "storage": storage_report,
            "supported": dict(SUPPORTED),
            "unsupported": dict(UNSUPPORTED),
            "host_services": HOST_SERVICES,
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "timing_status": TIMING_STATUS,
            "sources": [
                "hardware_io_path.py (E70 ABI dispatch and control word)",
                "mass_storage.py (disk/drum image facade)",
                "uvu_adapter.py / uvu_transfer.py (routes and logical DMA)",
                "machine_core.py (M14/C# M16 extracode ABI, raw callbacks)",
            ],
        }


def main():
    import json
    print(json.dumps(HardwareIoProfile().report(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
