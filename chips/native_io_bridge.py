"""Opt-in device route and completion latch for the first MONSYS E70 (W1/W2).

The bridge wraps :class:`chips.uvu_adapter.UvuAdapter` and
:class:`chips.uvu_transfer.UvuTransferEngine`; it owns no second channel state
and reads/writes only through caller-supplied raw50 callbacks.  On a real
transfer completion it latches one external interrupt descriptor at vector
``0x141``.  Delivery belongs exclusively to ``NativeIrqDelivery``: this module
never calls ``enter_external``, never mutates supervisor registers and never
executes the guest handler.

C# source contract: ``SupervisorIoController.cs:21-46,99-109,177-182``,
``SupervisorIoController.Exchange.cs:162-197,242-282``,
``TimedSupervisorDma.cs:25-74``, ``SupervisorControl.cs:173-178``,
``HostedStorageService.cs:18-22``, ``HostedStorageService.Transfers.cs:86-108``
and ``Storage/TapeImage.cs:73-90``.  The drum 17 -> disk 24 remap is an opt-in
assumption inferred from the hosted C# policy; no hardware remap register is
present in the available artifacts.  ``verified`` is therefore never claimed,
``timing_status`` stays ``unknown`` and ``hardwareOsBootProven`` stays false.
Delays, RAS/CAS/refresh, bus arbitration and guest I/O port execution are
outside scope.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from uvu_adapter import (  # noqa: E402
    DISK_UNIT_BASE, DISK_UNIT_LIMIT, UvuAdapter, UvuAdapterError,
)
from uvu_block import (  # noqa: E402
    CHANNEL3_FREE, CHANNEL4_FREE, DRUM1_FREE, DRUM2_FREE, PERIPHERAL_INTERRUPT,
    decode_e70,
)
from uvu_transfer import (  # noqa: E402
    MASK48, MASK50, TransferPlan, ZONE_WORDS,
)

EXTERNAL_VECTOR = 0x141
READY_BITS = CHANNEL3_FREE | CHANNEL4_FREE | DRUM1_FREE | DRUM2_FREE
PROFILE = "w1-native-io-bridge"
MAPPED_ROUTE_NAME = "mapped_drum_disk"
TIMING_STATUS = "unknown"

# TapeImage.cs uses dense 1024-word zones; UvuTransferEngine uses 1032-word
# zones.  The mapped route explicitly keeps the dense geometry and refuses any
# other length.
DENSE_ZONE_WORDS = 1024
SECTOR_WORDS = 256
DEFAULT_MAX_ZONES = 32
DRUM_ZONE_STRIDE = 32
HEX_DIGITS = frozenset("0123456789abcdefABCDEF")

SUPPORTED = (
    "e70_decode",
    "host_free_word_transfer",
    "completion_ready_bit",
    "external_interrupt_latch_0x141",
    "opt_in_mapped_drum_disk_route",
    "session_lock_and_route_firewall",
    "dense1024_sector_sha256_gate",
    "separate_control_bit_sha256_gate",
    "read_only_irq_handoff",
)

UNSUPPORTED = (
    "physIo/MapDrumToDisk(17,24) as a verified hardware passport",
    "supervisor_delivery_and_enter_external",
    "guest_handler_execution_and_device_port_writes",
    "host_tape_mounts_and_service_callbacks",
    "timed_completion_delay_and_bus_arbitration",
    "invented_50_bit_control_bits",
    "hardware_os_boot",
)

ROUTE_SOURCE = "C# MapDrumToDisk policy; hardware passport unknown"


class NativeIoError(RuntimeError):
    """Base class for an I/O path the native bridge cannot admit."""


class GuestHandlerRefused(NativeIoError):
    """The bridge latches interrupts; it never executes guest code."""


class NativeIoFirewallError(NativeIoError, UvuAdapterError):
    """A mapped route violation; no transfer state may be changed."""


class UnconfiguredRoute(NativeIoFirewallError):
    """The E70 word needs a route that has not been configured."""


class RouteSessionLocked(NativeIoFirewallError):
    """The locked drum/disk pair cannot be replaced in this session."""


class RouteFirewall(NativeIoFirewallError):
    """The E70 word does not match the configured device route."""


class RouteChecksumError(NativeIoFirewallError):
    """The configured sector digest does not match the attached media."""


def payload_sha256(words):
    """SHA256 over 48-bit payload words in ``word48-be6`` byte order."""
    digest = sha256()
    for word in words:
        if type(word) is not int or not 0 <= word <= MASK50:
            raise ValueError("Digest word must be a raw50 integer")
        digest.update((word & MASK48).to_bytes(6, "big"))
    return digest.hexdigest()


def control_sha256(words):
    """SHA256 over the declared two control bits, one byte per word.

    This is a diagnostic digest of caller-supplied raw50 control bits.  No
    control bit is synthesized from a 48-bit image: callers without raw50
    control bits leave the expected control digest unconfigured.
    """
    digest = sha256()
    for word in words:
        if type(word) is not int or not 0 <= word <= MASK50:
            raise ValueError("Digest word must be a raw50 integer")
        digest.update(bytes(((word >> 48) & 0b11,)))
    return digest.hexdigest()


def _normalise_digest_map(value, label):
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise TypeError(f"{label} must be a dict keyed by (drum, zone, sector)")
    result = {}
    for key, digest in value.items():
        if (not isinstance(key, tuple) or len(key) != 3
                or any(type(part) is not int for part in key)):
            raise ValueError(
                f"{label} keys must be (drum:int, zone:int, sector:int)")
        if (not isinstance(digest, str) or len(digest) != 64
                or any(char not in HEX_DIGITS for char in digest)):
            raise ValueError(f"{label} value must be a 64-character hex SHA256")
        result[key] = digest.lower()
    return dict(result)


@dataclass(frozen=True)
class DrumDiskMapping:
    """The immutable command produced by ``map_drum_to_disk``."""

    drum: int
    disk: int
    zone_words: int = DENSE_ZONE_WORDS
    sector_words: int = SECTOR_WORDS
    max_zones: int = DEFAULT_MAX_ZONES

    def as_dict(self):
        return {
            "drum": self.drum,
            "disk": self.disk,
            "zone_words": self.zone_words,
            "sector_words": self.sector_words,
            "max_zones": self.max_zones,
        }


class DrumDiskRoute:
    """Session-locked firewall for the drum 17 -> disk 24 device route."""

    def __init__(self, *, expected_sector_sha256=None,
                 control_sector_sha256=None, zone_words=DENSE_ZONE_WORDS,
                 sector_words=SECTOR_WORDS, max_zones=DEFAULT_MAX_ZONES):
        for name, value in (
                ("zone_words", zone_words), ("sector_words", sector_words),
                ("max_zones", max_zones)):
            if type(value) is not int or value <= 0:
                raise ValueError(f"{name} must be a positive integer")
        if sector_words > zone_words:
            raise ValueError("sector_words cannot exceed zone_words")
        self.zone_words = zone_words
        self.sector_words = sector_words
        self.max_zones = max_zones
        self._payload_sha = _normalise_digest_map(
            expected_sector_sha256, "expected_sector_sha256")
        self._control_sha = _normalise_digest_map(
            control_sector_sha256, "control_sector_sha256")
        self._mapping = None

    @property
    def mapping(self):
        return self._mapping

    @property
    def locked(self):
        return self._mapping is not None

    def map_drum_to_disk(self, drum, disk):
        """Fix one drum/disk pair; different pairs are refused in this session."""
        if type(drum) is not int or not 0 <= drum < 64:
            raise ValueError("drum must be an integer in 0..63")
        if type(disk) is not int or not DISK_UNIT_BASE <= disk < DISK_UNIT_LIMIT:
            raise ValueError(
                f"disk must be in {DISK_UNIT_BASE}..{DISK_UNIT_LIMIT - 1}")
        if self._mapping is not None:
            if (self._mapping.drum, self._mapping.disk) != (drum, disk):
                raise RouteSessionLocked(
                    f"device route is locked to drum {self._mapping.drum} -> "
                    f"disk {self._mapping.disk}")
            return self._mapping
        self._mapping = DrumDiskMapping(
            drum, disk, self.zone_words, self.sector_words, self.max_zones)
        return self._mapping

    def checksums_for(self, drum, zone, sector):
        key = (drum, zone, sector)
        expected = self._payload_sha.get(key)
        if expected is None:
            raise RouteChecksumError(
                f"no payload SHA256 configured for drum {drum} zone {zone} "
                f"sector {sector}")
        return expected, self._control_sha.get(key)

    def configured_sectors(self):
        return sorted(set(self._payload_sha) | set(self._control_sha))

    def report(self):
        return {
            "locked": self.locked,
            "mapping": self._mapping.as_dict() if self._mapping else None,
            "source": ROUTE_SOURCE,
            "verified": False,
            "payload_sector_sha256": dict(self._payload_sha),
            "control_sector_sha256": dict(self._control_sha),
        }


class NativeIoBridge:
    """Completion-to-IRQ adapter over the existing УВУ channel engine.

    A configured :class:`DrumDiskRoute` admits one 256-word physIo sector into
    the existing disk channel.  Every payload word is moved by
    :class:`UvuTransferEngine`; this bridge only decodes, firewalls, checks
    declared digests and publishes the latched descriptor.
    """

    def __init__(self, read_raw, write_raw, *, uvu_block=None, machine=None,
                 drum_disk_route=None):
        self.machine = machine
        self.events = []
        self._irq_latch = None
        self.completed_transfers = 0
        self.drum_disk_route = drum_disk_route
        self._dense_media = {}
        self.last_command = None
        if drum_disk_route is not None and not callable(
                getattr(drum_disk_route, "map_drum_to_disk", None)):
            raise TypeError(
                "drum_disk_route must provide map_drum_to_disk(drum, disk)")
        self.adapter = UvuAdapter(
            read_raw, write_raw, uvu_block=uvu_block, notify=self._notify)

    # ---------------------------------------------------------------- media
    def attach_disk(self, unit, words, read_only=True, *, layout="zone1032",
                    sha256=None):
        """Attach a zone-1032 engine image or a dense 1024-word/zone image."""
        if layout == "zone1032":
            if sha256 is not None:
                raise ValueError("sha256 is meaningful only for layout='dense1024'")
            self.last_command = None
            return self.adapter.attach_disk(unit, words, read_only)
        if layout != "dense1024":
            raise ValueError("layout must be 'zone1032' or 'dense1024'")
        if type(unit) is not int or not DISK_UNIT_BASE <= unit < DISK_UNIT_LIMIT:
            raise ValueError(
                f"disk unit must be in {DISK_UNIT_BASE}..{DISK_UNIT_LIMIT - 1}")
        if not isinstance(words, (list, tuple)):
            raise TypeError("Media words must be a list or tuple")
        if not words or len(words) % DENSE_ZONE_WORDS:
            raise ValueError("Dense disk image must consist of 1024-word zones")
        for word in words:
            if type(word) is not int or not 0 <= word <= MASK50:
                raise ValueError("Media word must fit 50 bits")
        actual = payload_sha256(words)
        if sha256 is not None:
            if (not isinstance(sha256, str) or len(sha256) != 64
                    or any(char not in HEX_DIGITS for char in sha256)):
                raise ValueError("sha256 must be a 64-character hex SHA256")
            if actual != sha256.lower():
                raise ValueError(f"dense disk SHA256 mismatch: {actual}")
        media = {
            "words": list(words),
            "read_only": bool(read_only),
            "layout": layout,
            "zones": len(words) // DENSE_ZONE_WORDS,
            "sha256": actual,
        }
        self._dense_media[unit] = media
        self._record(
            "attach_dense_disk", unit=unit, words=len(words),
            zones=media["zones"], read_only=media["read_only"],
            sha256=actual)
        return media

    def attach_drum(self, controller, words, read_only=False):
        return self.adapter.attach_drum(controller, words, read_only)

    # ------------------------------------------------------------ observation
    def _record(self, event, **fields):
        record = {"event": event, **fields}
        self.events.append(record)
        return record

    def _notify(self):
        self._record("engine_notify", pending=self.adapter.engine.pending)

    def _refuse(self, reason, transfer, **fields):
        self._record(
            "route_refused", control=transfer.control & MASK48,
            unit=transfer.unit, reason=reason, **fields)
        raise RouteFirewall(reason)

    # ---------------------------------------------------------------- command
    def begin_e70(self, control, service_only=False):
        """Decode and start a transfer; mapped routes are opt-in and gated."""
        if type(service_only) is not bool:
            raise ValueError("service_only must be bool")
        transfer = decode_e70(control)
        if self.adapter.engine.pending or self._irq_latch is not None:
            self._record(
                "route_refused", control=transfer.control & MASK48,
                unit=transfer.unit, reason="a transfer or IRQ is already pending")
            raise RouteFirewall("a transfer or IRQ is already pending")
        self.last_command = None
        if transfer.mapped_disk:
            self._begin_mapped(transfer, service_only)
        else:
            self.adapter.begin_e70(control, service_only=service_only)
        command = self.last_command or {}
        self._record(
            "begin_e70", control=transfer.control,
            route=(command.get("name") or self.adapter.last_route
                   .get("route") if self.adapter.last_route else None),
            words=transfer.words, unit=transfer.unit, tract=transfer.tract,
            sector=transfer.sector, mem_address=transfer.mem_address,
            is_read=transfer.is_read,
            drum=command.get("drum"), disk=command.get("disk"),
            payload_sha256=command.get("payload_sha256"))
        return transfer

    def begin_e70_refusing_mapped_route(self, control):
        """Diagnostic alias for an E70 word that must be explicitly admitted."""
        return self.begin_e70(control)

    def _begin_mapped(self, transfer, service_only):
        route = self.drum_disk_route
        mapping = None if route is None else route.mapping
        if mapping is None:
            self._record(
                "route_refused", control=transfer.control & MASK48,
                unit=transfer.unit, reason="mapped route is not configured")
            raise UnconfiguredRoute(
                "physIo/MapDrumToDisk route is not configured for this bridge")
        if service_only:
            self._refuse("service_only is not a mapped sector transfer", transfer)
        if not transfer.is_read:
            self._refuse("mapped writes are not admitted by this route", transfer)
        if not transfer.sect_io or transfer.words != SECTOR_WORDS:
            self._refuse("only a 256-word sectIo mapped transfer is admitted",
                         transfer, words=transfer.words)
        if transfer.control & (1 << 40):
            self._refuse("E70 seek is not a mapped data transfer", transfer)
        if transfer.unit != mapping.drum:
            self._refuse(
                f"E70 drum unit {transfer.unit} differs from locked drum "
                f"{mapping.drum}", transfer)
        disk_zone = transfer.tract + (
            (transfer.unit - mapping.drum) * DRUM_ZONE_STRIDE)
        if not 0 <= disk_zone < mapping.max_zones:
            self._refuse(
                f"disk zone {disk_zone} exceeds the locked route range",
                transfer, disk_zone=disk_zone)
        media = self._dense_media.get(mapping.disk)
        if media is None:
            self._refuse(
                f"dense disk {mapping.disk} is not attached", transfer)
        media_index = (disk_zone * mapping.zone_words
                       + transfer.sector * mapping.sector_words)
        if media_index + mapping.sector_words > len(media["words"]):
            self._refuse("sector exceeds the attached dense image", transfer,
                         media_index=media_index)
        try:
            expected_payload, expected_control = route.checksums_for(
                mapping.drum, disk_zone, transfer.sector)
        except RouteChecksumError as exc:
            self._record(
                "route_refused", control=transfer.control & MASK48,
                unit=transfer.unit, reason="no payload SHA256 configured",
                detail=str(exc))
            raise
        sector_words = media["words"][media_index:
                                     media_index + mapping.sector_words]
        actual_payload = payload_sha256(sector_words)
        if actual_payload != expected_payload:
            self._record(
                "route_refused", control=transfer.control & MASK48,
                unit=transfer.unit, reason="payload_sha256_mismatch",
                expected=expected_payload, actual=actual_payload)
            raise RouteChecksumError(
                f"payload SHA256 mismatch for drum {mapping.drum} zone "
                f"{disk_zone} sector {transfer.sector}")
        control_status = "unavailable"
        control_digest = None
        if expected_control is not None:
            control_digest = control_sha256(sector_words)
            if control_digest != expected_control:
                self._record(
                    "route_refused", control=transfer.control & MASK48,
                    unit=transfer.unit, reason="control_sha256_mismatch",
                    expected=expected_control, actual=control_digest)
                raise RouteChecksumError("control SHA256 mismatch for sector")
            control_status = "match"
        engine = self.adapter.engine
        engine_unit = mapping.disk - DISK_UNIT_BASE
        channel = engine_unit // 8
        ready_bit = CHANNEL3_FREE if channel == 0 else CHANNEL4_FREE
        command_word = UvuAdapter._disk_command(transfer, False)
        channel_state = engine.channels[channel]
        channel_state.unit = engine_unit
        channel_state.command = command_word
        channel_state.memory = transfer.mem_address
        engine._clear(ready_bit)
        engine._notify()
        words = [(transfer.mem_address + index, media_index + index)
                 for index in range(mapping.sector_words)]
        plan = TransferPlan(
            to_memory=True, media=media["words"], words=words,
            ready_bit=ready_bit, kind="disk", index=channel)
        channel_state.pending = plan
        command = {
            "name": MAPPED_ROUTE_NAME,
            "drum": mapping.drum,
            "disk": mapping.disk,
            "disk_zone": disk_zone,
            "sector": transfer.sector,
            "channel": channel,
            "engine_unit": engine_unit,
            "media_index": media_index,
            "mem_address": transfer.mem_address,
            "words": mapping.sector_words,
            "payload_sha256": actual_payload,
            "control_sha256": control_digest,
            "control_status": control_status,
            "ready_bit": ready_bit,
            "assumption": True,
            "verified": False,
            "source": ROUTE_SOURCE,
        }
        self.last_command = command
        self.adapter.last_route = command

    # ------------------------------------------------------------- execution
    def step(self):
        """Move one logical DMA word and return the events it produced."""
        start = len(self.events)
        step = self.adapter.engine.step()
        if step is None:
            return []
        command = self.last_command or {}
        route = command.get("name")
        if route is None and self.adapter.last_route:
            route = self.adapter.last_route.get("route")
        self._record(
            "dma_word", kind=step.kind, index=step.index,
            memory_address=step.memory_address,
            media_index=step.media_index, remaining=step.remaining,
            route=route)
        if step.completed:
            self._latch_completion(step, command)
        return [dict(event) for event in self.events[start:]]

    def run(self, max_steps=1_000_000):
        executed = 0
        while self.adapter.engine.pending:
            if executed >= max_steps:
                raise NativeIoError("Native DMA step limit exceeded")
            if not self.step():
                raise NativeIoError("DMA step made no progress")
            executed += 1
        return executed

    def _latch_completion(self, step, command):
        bits = self.adapter.engine.interrupt_bits & READY_BITS
        irq = {
            "vector": EXTERNAL_VECTOR,
            "source": "peripheral",
            "kind": step.kind,
            "index": step.index,
            "ready_bits": bits,
            "peripheral_interrupt_bit": PERIPHERAL_INTERRUPT,
            "current_k": self.machine.fetch.k if self.machine is not None else None,
            "words": command.get("words"),
            "drum": command.get("drum"),
            "disk": command.get("disk"),
            "payload_sha256": command.get("payload_sha256"),
            "control_sha256": command.get("control_sha256"),
            "control_status": command.get("control_status", "unavailable"),
            "timing_status": TIMING_STATUS,
        }
        self.completed_transfers += 1
        self._irq_latch = irq
        self._record("transfer_complete", **irq)
        self._record("irq_latch", **irq)
        return irq

    # ---------------------------------------------------------- IRQ handoff
    def pending_irq(self):
        """Return a copy of the latch; ownership stays with this bridge."""
        return None if self._irq_latch is None else dict(self._irq_latch)

    def take_pending_irq(self):
        """Hand the latch to the single delivery owner; no supervisor is touched."""
        irq = self._irq_latch
        if irq is None:
            return None
        self._irq_latch = None
        self._record(
            "irq_take", vector=irq["vector"], source=irq["source"],
            ready_bits=irq["ready_bits"])
        return dict(irq)

    # -------------------------------------------------------------- refusals
    def execute_guest_handler(self, *args, **kwargs):
        raise GuestHandlerRefused(
            "guest handler words at 0x141 must be executed by machine fetch")

    # ----------------------------------------------------------------- report
    def report(self):
        route = self.drum_disk_route
        return {
            "profile": PROFILE,
            "supported": list(SUPPORTED),
            "unsupported": list(UNSUPPORTED),
            "timing_status": TIMING_STATUS,
            "hardwareOsBootProven": False,
            "completed_transfers": self.completed_transfers,
            "pending_irq": self.pending_irq(),
            "engine": self.adapter.engine.status(),
            "last_command": dict(self.last_command) if self.last_command else None,
            "dense_media": {
                str(unit): {key: value for key, value in media.items()
                            if key != "words"}
                for unit, media in sorted(self._dense_media.items())
            },
            "mapped_route": route.report() if route is not None else None,
            "events": [dict(event) for event in self.events],
        }


def main():
    import json
    print(json.dumps({
        "profile": PROFILE,
        "supported": list(SUPPORTED),
        "unsupported": list(UNSUPPORTED),
        "mapped_route": DrumDiskRoute().report(),
        "timing_status": TIMING_STATUS,
        "hardwareOsBootProven": False,
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
