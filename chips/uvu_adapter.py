"""Adapter between the E70 decoder, the logical УВУ channels and memory.

The adapter is deliberately the only new glue layer: `UvuBlock` owns the
source-backed `*70` decode and interrupt state, `UvuTransferEngine` owns the
two disk and two drum channels plus the actual word movement, and this class
turns an E70 control word into channel commands.  It moves real 50-bit words
through caller supplied `read_raw`/`write_raw` callbacks; it never reads host
tape files and is not wired into `BlockIo` or the S7 boot path.

Route mapping is adapter policy, not a hardware passport:

* C# `HostedStorageService.E70` selects a disk for units 24..55 and a drum
  (``unit & 31``) below that.  This slice has sixteen disk images, so E70 disk
  units 24..39 map to engine units 0..15 (channel = ``(unit - 24) // 8``).
  Units 40..55 and >=56 are rejected instead of silently skipped.
* The engine has two drum controllers.  Only E70 drum units 0 and 1 map to
  controllers 0 and 1; the other source-visible drum units are rejected.
* `physIo` + drum >= 17 is the C# ``MapDrumToDisk`` policy.  It is not a
  controller passport and is not implemented here; such a word raises.
* E70 never carries the controller "service data only" bit.  `begin_e70`
  accepts it as an explicit adapter argument, never as a decoded E70 field.

The channel model always transfers service words before payload words.  C#'s
hosted E70 transport moves only payload words, so the service-word side effect
is a channel-level assumption, recorded in `report()`.
"""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from uvu_block import (  # noqa: E402
    CHANNEL3_FREE, CHANNEL4_FREE, DRUM1_FREE, DRUM2_FREE,
    UvuBlock, decode_e70,
)
from uvu_transfer import (  # noqa: E402
    MASK48, PAGE_MODE, READ_OPERATION, SYSTEM_DATA_ONLY, TransferError,
    UvuTransferEngine,
)

DISK_UNIT_BASE = 24
DISK_UNIT_LIMIT = 40
DISK_ZONE_LIMIT = 1024
E70_SEEK_BIT = 1 << 40

ASSUMPTIONS = (
    "E70 disk units 24..39 map to engine disk units 0..15 "
    "(channel = (unit - 24) // 8); units 40..55 are not attached in this slice",
    "E70 drum units 0 and 1 map to drum controllers 0 and 1; other drum units "
    "have no image in the two-controller engine",
    "channel service words are transferred before payload words; C# hosted "
    "E70 moves payload only",
    "service_only is an explicit adapter argument modelled on the controller "
    "SYSTEM_DATA_ONLY mode, not a field of *70",
    "disk zone is taken from ctrl & 0xFFF, as in the C# E70 disk path; the "
    "channel can encode zones 0..1023",
    "the E70 disk path always moves a full 1024-word zone; sect_io is ignored "
    "there, as in C#",
    "UvuBlock receives ready raises through raise_external; its wired "
    "external bits cannot be cleared by an acknowledge, so "
    "engine.interrupt_bits is the authoritative ready state",
    "physIo/MapDrumToDisk is C# policy and is rejected, not presented as a "
    "controller passport",
)

UNMODELLED = (
    "host tape/disk files and volume mounts",
    "MapDrumToDisk/physIo policy",
    "disk head seek (E70 bit 40)",
    "completion delay and electrical timing",
    "DMA/memory arbitration, refresh and pinout",
    "24 drum units and disk units 40..55",
    "guest OS handler and BlockIo/S7 integration",
)


class UvuAdapterError(TransferError):
    """Unsupported route/unit or a failure the current slice cannot model."""


class UvuAdapter:
    """Translate E70 words into real disk/drum channel exchanges."""

    def __init__(self, read_raw, write_raw, uvu_block=None, memory_words=32768,
                 notify=None):
        if not callable(read_raw) or not callable(write_raw):
            raise TypeError("read_raw and write_raw must be callable")
        self.read_raw = read_raw
        self.write_raw = write_raw
        self.memory_words = memory_words
        self.uvu_block = UvuBlock() if uvu_block is None else uvu_block
        self.notify = notify
        self.events = []
        self.transferred_words = 0
        self.last_e70 = None
        self.last_route = None
        self.engine = UvuTransferEngine(
            read_memory=read_raw,
            write_memory=write_raw,
            raise_interrupts=self._on_raise,
            clear_interrupts=self._on_clear,
            notify=self._on_notify,
            memory_words=memory_words,
        )

    # ── media ─────────────────────────────────────────────────────────────
    def attach_disk(self, unit, words, read_only=True):
        return self.engine.attach_disk(unit, words, read_only)

    def attach_drum(self, controller, words, read_only=False):
        return self.engine.attach_drum(controller, words, read_only)

    # ── callbacks ─────────────────────────────────────────────────────────
    def _on_raise(self, bits):
        self.events.append(("raise", bits))
        # Only public UvuBlock methods may change the interrupt state.
        self.uvu_block.raise_external(bits)
        self.uvu_block.notify()

    def _on_clear(self, bits):
        self.events.append(("clear", bits))
        # UvuBlock treats the ready lines as wired external bits: an
        # acknowledge cannot clear them.  The engine therefore remains the
        # authoritative owner of the ready state; no private cell is touched.

    def _on_notify(self):
        if self.notify is not None:
            self.notify()

    # ── command encoding ─────────────────────────────────────────────────
    @staticmethod
    def _disk_command(transfer, service_only):
        address = transfer.mem_address
        command = PAGE_MODE
        command |= ((address >> 10) & 0x1F) << 12
        command |= ((address >> 15) & 0xF) << 23
        if transfer.is_read:
            command |= READ_OPERATION
        if service_only:
            command |= SYSTEM_DATA_ONLY
        return command

    @staticmethod
    def _drum_command(transfer, service_only):
        page = not transfer.sect_io
        address = transfer.mem_address
        command = 0
        if page:
            command |= PAGE_MODE
        if transfer.is_read:
            command |= READ_OPERATION
        if service_only:
            command |= SYSTEM_DATA_ONLY
        command |= (transfer.tract & 0xFF) << 2
        if not page:
            command |= transfer.sector & 3
        if page:
            command |= ((address >> 10) & 0x1F) << 12
        else:
            command |= ((address >> 8) & 0x7F) << 10
        command |= ((address >> 15) & 0xF) << 23
        return command

    # ── E70 entry point ───────────────────────────────────────────────────
    def begin_e70(self, control, service_only=False):
        """Decode one E70 word and schedule a real channel exchange.

        Returns the decoded `E70Transfer`; the selected route is available in
        `last_route`.  Unsupported routing raises `UvuAdapterError` before any
        silent no-op can hide it.
        """
        if type(service_only) is not bool:
            raise ValueError("service_only must be bool")
        transfer = decode_e70(control)
        self.last_e70 = transfer
        if transfer.mapped_disk:
            raise UvuAdapterError(
                f"E70 unit {transfer.unit} uses physIo/MapDrumToDisk, "
                "a C# policy that is not modelled")
        if transfer.device == "drum":
            route = self._begin_drum(transfer, service_only)
        else:
            route = self._begin_disk(transfer, service_only)
        self.last_route = route
        return transfer

    def _begin_disk(self, transfer, service_only):
        unit = transfer.unit
        if not DISK_UNIT_BASE <= unit < DISK_UNIT_LIMIT:
            raise UvuAdapterError(
                f"E70 disk unit {unit} is not supported; this adapter maps "
                f"units {DISK_UNIT_BASE}..{DISK_UNIT_LIMIT - 1}")
        if transfer.control & E70_SEEK_BIT:
            raise UvuAdapterError(
                "E70 disk seek (bit 40) is not a data transfer and is not "
                "modelled")
        zone = transfer.control & 0xFFF
        if zone >= DISK_ZONE_LIMIT:
            raise UvuAdapterError(
                f"E70 disk zone {zone} cannot be encoded by the channel")
        engine_unit = unit - DISK_UNIT_BASE
        channel = engine_unit // 8
        command = self._disk_command(transfer, service_only)
        try:
            self.engine.setup_disk(channel, command)
            self.engine.control_disk(
                channel, 0x400 | (1 << (engine_unit % 8)))
            image = self.engine.disks[engine_unit]
            started = self.engine.control_disk(channel, 0x800 | (zone << 1))
        except TransferError as error:
            raise UvuAdapterError(str(error)) from error
        if not started:
            if image is None:
                reason = "is not attached"
            elif not transfer.is_read and image.read_only:
                reason = "is read-only for this write"
            else:
                reason = "selects a zone outside the attached image"
            raise UvuAdapterError(f"E70 disk unit {unit} {reason}")
        return {
            "route": "disk",
            "unit": unit,
            "engine_unit": engine_unit,
            "channel": channel,
            "zone": zone,
            "mem_address": transfer.mem_address,
            "is_read": transfer.is_read,
        }

    def _begin_drum(self, transfer, service_only):
        unit = transfer.unit
        if unit >= 2:
            raise UvuAdapterError(
                f"E70 drum unit {unit} has no image; only units 0 and 1 map "
                "to the two modelled controllers")
        controller = unit
        command = self._drum_command(transfer, service_only)
        image = self.engine.drums[controller]
        try:
            started = self.engine.transfer_drum(controller, command)
        except TransferError as error:
            raise UvuAdapterError(str(error)) from error
        if not started:
            if image is None:
                reason = "is not attached"
            elif not transfer.is_read and image.read_only:
                reason = "is read-only for this write"
            else:
                reason = "cannot be served"
            raise UvuAdapterError(f"E70 drum unit {unit} {reason}")
        return {
            "route": "drum",
            "unit": unit,
            "controller": controller,
            "zone": transfer.tract,
            "sector": transfer.sector,
            "mem_address": transfer.mem_address,
            "is_read": transfer.is_read,
            "words": transfer.words,
        }

    # ── execution ─────────────────────────────────────────────────────────
    def step(self):
        step = self.engine.step()
        if step is not None:
            self.transferred_words += 1
        return step

    def run(self, max_steps=1_000_000):
        executed = 0
        while self.engine.pending:
            if executed >= max_steps:
                raise TransferError("Transfer step limit exceeded")
            self.step()
            executed += 1
        return executed

    # ── state ─────────────────────────────────────────────────────────────
    def ready(self):
        bits = self.engine.interrupt_bits
        return {
            "channel3_free": bool(bits & CHANNEL3_FREE),
            "channel4_free": bool(bits & CHANNEL4_FREE),
            "drum1_free": bool(bits & DRUM1_FREE),
            "drum2_free": bool(bits & DRUM2_FREE),
            "bits": bits,
        }

    def status(self):
        engine_status = self.engine.status()
        return {
            "pending": engine_status["pending"],
            "channels": engine_status["channels"],
            "ready": self.ready(),
            "transferred_words": self.transferred_words,
            "disk_errors": engine_status["disk_errors"],
            "drum_errors": engine_status["drum_errors"],
            "interrupts": engine_status["interrupts"],
            "completed_transfers": engine_status["completed_transfers"],
            "completed_drum_transfers":
                engine_status["completed_drum_transfers"],
            "completed_header_reads": engine_status["completed_header_reads"],
        }

    def report(self):
        result = self.status()
        result.update({
            "scope": "logical E70 -> disk/drum channel adapter with real "
                     "memory callbacks",
            "source": "SupervisorIoController.Exchange.cs; "
                      "HostedStorageService.Transfers.cs; "
                      "uvu_block.py; uvu_transfer.py",
            "timing_status": "unknown",
            "ready_source": "engine.interrupt_bits (UvuBlock external bits "
                            "are wired and not clearable by acknowledge)",
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
        })
        return result


def main():
    import json

    ramp = [0] * 32768

    def read_raw(address):
        return ramp[address]

    def write_raw(address, value):
        ramp[address] = value & MASK48

    adapter = UvuAdapter(read_raw, write_raw)
    print(json.dumps(adapter.report(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
