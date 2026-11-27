"""Mass storage facade for the logical E70 disk/drum path.

This module is deliberately a thin, explicit facade over three existing
pieces:

* :class:`uvu_adapter.UvuAdapter` for the E70 control word, disk/drum routing
  and the real 50-bit word movement through caller supplied memory callbacks;
* :class:`uvu_transfer.UvuTransferEngine` for the channel plans, ready/error
  bits and logical DMA beats (never a nanosecond claim);
* :mod:`disk_format` for scratch disk images and the four track-header words.

It does not import ``BlockIo``/``DubnaIO``, does not open host disk or tape
files, and does not perform an operating-system mount.  A "mount" here is only
the logical attachment of an in-memory image with a read-only flag.

Disk units are the engine units of :class:`UvuAdapter`: engine units 0..15
correspond to E70 disk units 24..39.  Drum controllers 0 and 1 correspond to
E70 drum units 0 and 1.  Any other unit, an unknown zone, an absent image and
a write to a read-only image raise an exception; nothing is skipped silently.

Tape is not a disk/drum substitute: there is no complete tape image format or
E57 tape protocol in this slice, so every tape operation raises
:class:`UnsupportedMedium`.  The disk/drum E70 path is never silently reused
for tape.
"""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from disk_format import (  # noqa: E402
    DEFAULT_VOLUME, FORMATTED_ZONES, MASK50, ZONE_WORDS, DiskFormatError,
    build_scratch_image, decode_simh_image, form_number_word,
    header_service_address, track_header_words, volume_key,
)
from uvu_adapter import (  # noqa: E402
    DISK_UNIT_BASE, UvuAdapter, UvuAdapterError,
)
from uvu_block import (  # noqa: E402
    CHANNEL3_FREE, CHANNEL4_FREE, DRUM1_FREE, DRUM2_FREE,
)
from uvu_transfer import (  # noqa: E402
    DISK_FAILURE, DRUM_FAILURE, MASK48, TransferError,
)

ENGINE_DISK_UNITS = 16
DRUM_CONTROLLERS = 2
DRUM_ZONES = 256
E70_DISK_UNIT_LIMIT = DISK_UNIT_BASE + ENGINE_DISK_UNITS
DISK_READY_BITS = (CHANNEL3_FREE, CHANNEL4_FREE)
DRUM_READY_BITS = (DRUM1_FREE, DRUM2_FREE)
TIMING_STATUS = "unknown"

SUPPORTED = {
    "disk": ("E70 disk units 24..39 -> engine units 0..15; full-zone page "
             "read/write and service-only read"),
    "drum": ("E70 drum units 0..1 -> controllers 0..1; page and sector "
             "read/write and service-only read"),
    "header": ("disk track-header read through the selected disk channel; "
               "the four words are cross-checked against disk_format"),
}

UNSUPPORTED = {
    "tape": ("no complete tape image/protocol in this slice; E57 tape "
             "mount/transfer is never routed through the disk/drum path"),
    "disk_units_40_55": "adapter has only sixteen disk images (units 24..39)",
    "drum_units_2_23": "engine has only two drum controllers",
    "disk_seek": "E70 disk seek (control bit 40) is not a data transfer",
    "physio_mapdrumtodisk": "C# MapDrumToDisk/physIo policy is not modelled",
}

ASSUMPTIONS = (
    "Disk engine units 0..15 correspond to E70 disk units 24..39; drum "
    "controllers 0 and 1 correspond to E70 drum units 0 and 1.",
    "An image is an in-memory 50-bit word list or disk_format SIMH-tagged "
    "bytes; no host path is opened and no operating-system mount is made.",
    "Scratch disks are built by disk_format.build_scratch_image and track "
    "headers by disk_format.track_header_words; disk_format remains the "
    "authority for the selected KMD format.",
    "The header read moves the engine's four words through the real disk "
    "channel, then normalizes only the number-class control bits to "
    "disk_format. A payload divergence is an error, not a silent correction.",
    "Channel service words are transferred before payload words; service_only "
    "suppresses payload only on reads, as in UvuTransferEngine.",
    "Ready bits come from UvuTransferEngine.interrupt_bits. UvuBlock external "
    "bits are an observation record and are not the authority.",
    "Tape is not mapped at all: the slice has neither a complete tape image "
    "nor an E57 tape protocol.",
)

UNMODELLED = (
    "tape images, E57 ASSIGN/FIND/RELEASE and tape transfer",
    "host disk/tape files, OS mounts and file paths",
    "MapDrumToDisk/physIo policy",
    "E70 disk head seek (control bit 40)",
    "asynchronous completion delay, interrupt latency and electrical timing",
    "rotation, head settling, media defects, ECC and guest FORMAT",
    "DMA/memory arbitration, DRAM refresh and pinout",
    "disk units 40..55 and drum units 2..23",
    "guest OS handler and BlockIo/S7 boot integration",
)


class MassStorageError(UvuAdapterError):
    """Base class for a storage action this slice cannot perform."""


class UnsupportedMedium(MassStorageError):
    """A medium (currently tape) has no modelled image/protocol."""


class UnsupportedUnit(MassStorageError):
    """A disk unit or drum controller is outside the attached configuration."""


class UnsupportedZone(MassStorageError):
    """A zone is outside the formatted/attached image geometry."""


class MissingImage(MassStorageError):
    """An operation selected a unit with no attached image."""


class ReadOnlyImage(MassStorageError):
    """A write was attempted on a read-only mounted image."""


class HeaderError(MassStorageError):
    """The engine header payload diverged from the disk_format reference."""


def _is_bytes_like(value):
    return isinstance(value, (bytes, bytearray, memoryview))


class MassStorage:
    """Attach disk/drum images and execute E70 exchanges.

    The constructor takes the same raw memory callbacks as
    :class:`UvuAdapter`; every transferred word passes through them.  The
    adapter is created once and exposed as ``adapter`` for read-only
    inspection.  Mutating its engine directly is outside this facade's
    contract.
    """

    def __init__(self, read_raw, write_raw, memory_words=32768,
                 volume=DEFAULT_VOLUME, notify=None, uvu_block=None):
        if not callable(read_raw) or not callable(write_raw):
            raise TypeError("read_raw and write_raw must be callable")
        try:
            volume_key(volume)
        except DiskFormatError as error:
            raise ValueError(str(error)) from error
        self.read_raw = read_raw
        self.write_raw = write_raw
        self.volume = volume
        self.adapter = UvuAdapter(
            read_raw, write_raw, uvu_block=uvu_block,
            memory_words=memory_words, notify=notify)
        self.transfers = []
        self.header_reads = []
        self.mounts = []
        self.header_normalizations = 0
        self.last_transfer = None
        self.last_e70 = None
        self.last_route = None
        self._errors = []

    # ── reporting helpers ─────────────────────────────────────────────────
    @staticmethod
    def _public_record(record):
        return {key: value for key, value in record.items()
                if not key.startswith("_")}

    def _record_error(self, operation, error, **context):
        message = str(error) if isinstance(error, BaseException) else str(error)
        record = {
            "sequence": len(self._errors) + 1,
            "operation": operation,
            "message": message,
        }
        record.update(context)
        self._errors.append(record)
        return record

    def _unsupported(self, operation, message, **context):
        error = UnsupportedMedium(message)
        self._record_error(operation, error, **context)
        raise error

    @staticmethod
    def _check_engine_disk_unit(unit):
        if type(unit) is not int or not 0 <= unit < ENGINE_DISK_UNITS:
            raise UnsupportedUnit(
                f"disk engine unit {unit!r} is unsupported; this slice has "
                f"units 0..{ENGINE_DISK_UNITS - 1} (E70 "
                f"{DISK_UNIT_BASE}..{E70_DISK_UNIT_LIMIT - 1})")

    @staticmethod
    def _check_drum_controller(controller):
        if type(controller) is not int or not 0 <= controller < DRUM_CONTROLLERS:
            raise UnsupportedUnit(
                f"drum controller {controller!r} is unsupported; this slice "
                f"has controllers 0..{DRUM_CONTROLLERS - 1} (E70 units 0..1)")

    # ── image preparation ─────────────────────────────────────────────────
    def _prepare_words(self, words, kind, scratch, volume):
        if scratch and words is not None:
            raise ValueError("pass either words or scratch=True, not both")
        if words is None:
            if not scratch:
                raise MissingImage(
                    f"{kind} image is absent; attach an image or request a "
                    "scratch image explicitly")
            if kind == "disk":
                selected = self.volume if volume is None else volume
                try:
                    return build_scratch_image(selected)
                except DiskFormatError as error:
                    raise MassStorageError(
                        f"invalid scratch disk volume: {error}") from error
            return [form_number_word(0)] * (DRUM_ZONES * ZONE_WORDS)

        if isinstance(words, (str, Path)) or hasattr(words, "__fspath__"):
            raise TypeError(
                "host paths and OS mounts are not supported; pass 50-bit "
                "words or disk_format SIMH-tagged bytes")
        if _is_bytes_like(words):
            try:
                return decode_simh_image(bytes(words))
            except DiskFormatError as error:
                raise MassStorageError(
                    f"invalid SIMH {kind} image: {error}") from error
        if not isinstance(words, (list, tuple)):
            raise TypeError(
                f"{kind} image must be a list/tuple of words or bytes-like "
                "SIMH data")
        return list(words)

    # ── mounting / media ──────────────────────────────────────────────────
    def attach_disk(self, unit, words=None, read_only=None, scratch=False,
                    volume=None):
        """Attach a disk image to engine unit 0..15 (E70 unit 24..39).

        ``read_only`` defaults to true for a supplied image and false for a
        scratch image.  ``scratch=True`` builds the selected KMD image with
        :func:`disk_format.build_scratch_image`.
        """
        if type(scratch) is not bool:
            raise TypeError("scratch must be bool")
        if read_only is not None and type(read_only) is not bool:
            raise TypeError("read_only must be bool")
        try:
            self._check_engine_disk_unit(unit)
            if read_only is None:
                read_only = not scratch
            prepared = self._prepare_words(words, "disk", scratch, volume)
            media = self.adapter.attach_disk(unit, prepared,
                                             read_only=read_only)
        except MassStorageError as error:
            self._record_error("attach_disk", error, unit=unit)
            raise
        except TypeError as error:
            self._record_error("attach_disk", error, unit=unit)
            raise
        except (TransferError, ValueError, IndexError,
                DiskFormatError) as error:
            self._record_error("attach_disk", error, unit=unit)
            raise MassStorageError(
                f"cannot attach disk engine unit {unit}: {error}") from error
        record = {
            "operation": "attach_disk",
            "unit": unit,
            "e70_unit": unit + DISK_UNIT_BASE,
            "zones": len(media.words) // ZONE_WORDS,
            "words": len(media.words),
            "read_only": media.read_only,
            "scratch": scratch,
        }
        self.mounts.append(record)
        return media

    def mount_disk(self, unit, words=None, read_only=None, scratch=False,
                   volume=None):
        """Alias for :meth:`attach_disk`; mount is logical, not an OS mount."""
        return self.attach_disk(unit, words, read_only=read_only,
                                scratch=scratch, volume=volume)

    def attach_drum(self, controller, words=None, read_only=None,
                    scratch=False):
        """Attach a drum image to controller 0 or 1 (E70 unit 0 or 1)."""
        if type(scratch) is not bool:
            raise TypeError("scratch must be bool")
        if read_only is not None and type(read_only) is not bool:
            raise TypeError("read_only must be bool")
        try:
            self._check_drum_controller(controller)
            if read_only is None:
                read_only = False
            prepared = self._prepare_words(words, "drum", scratch, None)
            media = self.adapter.attach_drum(controller, prepared,
                                             read_only=read_only)
        except MassStorageError as error:
            self._record_error("attach_drum", error, controller=controller)
            raise
        except TypeError as error:
            self._record_error("attach_drum", error, controller=controller)
            raise
        except (TransferError, ValueError, IndexError,
                DiskFormatError) as error:
            self._record_error("attach_drum", error, controller=controller)
            raise MassStorageError(
                f"cannot attach drum controller {controller}: {error}"
            ) from error
        record = {
            "operation": "attach_drum",
            "controller": controller,
            "e70_unit": controller,
            "zones": len(media.words) // ZONE_WORDS,
            "words": len(media.words),
            "read_only": media.read_only,
            "scratch": scratch,
        }
        self.mounts.append(record)
        return media

    def mount_drum(self, controller, words=None, read_only=None,
                   scratch=False):
        """Alias for :meth:`attach_drum`; mount is logical, not an OS mount."""
        return self.attach_drum(controller, words, read_only=read_only,
                                scratch=scratch)

    def create_scratch_disk(self, unit, volume=None, read_only=False):
        """Attach a full disk_format scratch disk (writable by default)."""
        return self.attach_disk(unit, None, read_only=read_only, scratch=True,
                                volume=volume)

    def create_scratch_drum(self, controller, read_only=False):
        """Attach a zero-filled 256-zone drum (writable by default)."""
        return self.attach_drum(controller, None, read_only=read_only,
                                scratch=True)

    def snapshot_disk(self, unit):
        """Return a copy of the attached disk words; no host file is read."""
        try:
            self._check_engine_disk_unit(unit)
        except MassStorageError as error:
            self._record_error("snapshot_disk", error, unit=unit)
            raise
        media = self.adapter.engine.disks[unit]
        if media is None:
            error = MissingImage(f"disk engine unit {unit} has no image")
            self._record_error("snapshot_disk", error, unit=unit)
            raise error
        return list(media.words)

    def snapshot_drum(self, controller):
        """Return a copy of the attached drum words; no host file is read."""
        try:
            self._check_drum_controller(controller)
        except MassStorageError as error:
            self._record_error("snapshot_drum", error,
                               controller=controller)
            raise
        media = self.adapter.engine.drums[controller]
        if media is None:
            error = MissingImage(
                f"drum controller {controller} has no image")
            self._record_error("snapshot_drum", error, controller=controller)
            raise error
        return list(media.words)

    # ── tape is explicitly outside this slice ─────────────────────────────
    def _tape_unsupported(self, operation, unit=None):
        suffix = "" if unit is None else f" on tape unit {unit!r}"
        self._unsupported(
            operation,
            f"tape{suffix} is unsupported: this slice has no complete tape "
            "image format or E57 tape protocol; it is not routed through the "
            "disk/drum E70 path",
            unit=unit)

    def attach_tape(self, unit, image=None, read_only=True):
        self._tape_unsupported("attach_tape", unit)

    def mount_tape(self, unit, image=None, read_only=True):
        self._tape_unsupported("mount_tape", unit)

    def begin_tape(self, unit, control=None, service_only=False):
        self._tape_unsupported("begin_tape", unit)

    def transfer_tape(self, unit, control=None, service_only=False):
        self._tape_unsupported("transfer_tape", unit)

    # ── E70 transfers ─────────────────────────────────────────────────────
    def begin_e70(self, control, service_only=False):
        """Decode one E70 word and schedule the real channel exchange.

        Returns a transfer record; the decoded object is available as
        ``last_e70`` and the route as ``last_route``.  Unsupported units,
        routes, absent images, unknown zones and read-only writes raise
        immediately and are recorded in the error log.
        """
        try:
            transfer = self.adapter.begin_e70(control,
                                              service_only=service_only)
        except UvuAdapterError as error:
            self._record_error("begin_e70", error, control=control,
                               service_only=service_only)
            if "read-only" in str(error):
                raise ReadOnlyImage(str(error)) from error
            raise
        except Exception as error:
            self._record_error("begin_e70", error, control=control,
                               service_only=service_only)
            raise
        route = dict(self.adapter.last_route or {})
        kind = route.get("route")
        if kind == "disk":
            channel = route["channel"]
            counter_key = ("disk", channel)
            completed_before = (
                self.adapter.engine.channels[channel].completed)
            ready_bit = DISK_READY_BITS[channel]
            words_planned = (
                8 if (transfer.is_read and service_only) else ZONE_WORDS)
        elif kind == "drum":
            controller = route["controller"]
            counter_key = ("drum", controller)
            completed_before = (
                self.adapter.engine.completed_drum_transfers)
            ready_bit = DRUM_READY_BITS[controller]
            service_count = 2 if transfer.sect_io else 8
            payload = (0 if (transfer.is_read and service_only)
                       else transfer.words)
            words_planned = service_count + payload
        else:
            error = MassStorageError(
                f"adapter returned unknown route {kind!r}")
            self._record_error("begin_e70", error, control=control)
            raise error

        record = {
            "sequence": len(self.transfers) + 1,
            "name": "*70",
            "route": kind,
            "unit": transfer.unit,
            "e70_unit": transfer.unit,
            "engine_unit": route.get("engine_unit"),
            "channel": route.get("channel"),
            "controller": route.get("controller"),
            "zone": route.get("zone"),
            "sector": route.get("sector"),
            "is_read": transfer.is_read,
            "service_only": service_only,
            "sect_io": transfer.sect_io,
            "memory_address": transfer.mem_address,
            "control": control,
            "ready_bit": ready_bit,
            "words_planned": words_planned,
            "words": 0,
            "completed": False,
            "ready_after": None,
            "_route_key": counter_key,
            "_completed_before": completed_before,
        }
        self.transfers.append(record)
        self.last_transfer = record
        self.last_e70 = transfer
        self.last_route = route
        return record

    def execute_e70(self, control, service_only=False, max_steps=1_000_000):
        """Schedule and run one E70 exchange to completion."""
        record = self.begin_e70(control, service_only=service_only)
        self.run(max_steps=max_steps)
        return record

    # ── track headers ─────────────────────────────────────────────────────
    def header_words(self, zone, half=0):
        """Return the disk_format reference header words for one head."""
        try:
            return track_header_words(zone, half)
        except DiskFormatError as error:
            self._record_error("header_words", error, zone=zone, half=half)
            raise MassStorageError(
                f"unsupported track-header geometry zone={zone!r} "
                f"half={half!r}: {error}") from error

    def read_header(self, unit, zone, half=0, run=True, max_steps=1_000_000):
        """Read a disk track header through the channel and check it.

        The engine's four words are moved to the disk service address by the
        ordinary channel plan.  Only number-class control bits are normalized
        to :func:`disk_format.track_header_words`; a payload difference raises
        :class:`HeaderError` instead of being silently rewritten.
        """
        if type(run) is not bool:
            raise TypeError("run must be bool")
        try:
            self._check_engine_disk_unit(unit)
            expected = track_header_words(zone, half)
            media = self.adapter.engine.disks[unit]
            if media is None:
                raise MissingImage(f"disk engine unit {unit} has no image")
            zones = len(media.words) // ZONE_WORDS
            if zone >= zones:
                raise UnsupportedZone(
                    f"zone {zone} is outside attached disk unit {unit} "
                    f"({zones} zones)")
            channel_index = unit // 8
            channel = self.adapter.engine.channels[channel_index]
            if channel.pending is not None:
                raise MassStorageError(
                    f"disk channel {channel_index} already has a pending "
                    "exchange")
            self.adapter.engine.control_disk(
                channel_index, 0x400 | (1 << (unit % 8)))
            # The controller treats zone/half as selected-head state.  This
            # is the same state C# sets before ReadTrackHeader.
            channel.zone = zone
            channel.half = half
            completed_before = (
                self.adapter.engine.completed_header_reads)
            if not self.adapter.engine.read_track_header(channel_index):
                raise MissingImage(
                    f"disk engine unit {unit} could not start a header read")
        except MassStorageError as error:
            self._record_error("read_header", error, unit=unit, zone=zone,
                               half=half)
            raise
        except (TransferError, DiskFormatError) as error:
            self._record_error("read_header", error, unit=unit, zone=zone,
                               half=half)
            raise MassStorageError(
                f"cannot read header unit={unit} zone={zone} half={half}: "
                f"{error}") from error

        service_address = header_service_address(channel_index, half)
        record = {
            "sequence": len(self.header_reads) + 1,
            "name": "track_header",
            "unit": unit,
            "e70_unit": unit + DISK_UNIT_BASE,
            "channel": channel_index,
            "zone": zone,
            "half": half,
            "service_address": service_address,
            "words_expected": tuple(expected),
            "engine_words": None,
            "words": None,
            "normalized": False,
            "completed": False,
            "ready_after": None,
            "_started": True,
            "_expected": tuple(expected),
            "_completed_before": completed_before,
        }
        self.header_reads.append(record)
        if run:
            self.run(max_steps=max_steps)
        return record

    # ── execution ─────────────────────────────────────────────────────────
    def _refresh_transfers(self):
        engine = self.adapter.engine
        bits = engine.interrupt_bits
        for record in self.transfers:
            if record["completed"]:
                continue
            kind, index = record["_route_key"]
            if kind == "disk":
                counter = engine.channels[index].completed
            else:
                counter = engine.completed_drum_transfers
            if counter > record["_completed_before"]:
                record["completed"] = True
                record["words"] = record["words_planned"]
                record["ready_after"] = bool(bits & record["ready_bit"])

    def _refresh_headers(self):
        engine = self.adapter.engine
        bits = engine.interrupt_bits
        for record in self.header_reads:
            if record["completed"] or record.get("failed"):
                continue
            if engine.completed_header_reads <= record["_completed_before"]:
                continue
            expected = record["_expected"]
            address = record["service_address"]
            actual = tuple(self.read_raw(address + offset) & MASK50
                           for offset in range(len(expected)))
            record["engine_words"] = actual
            if any((got & MASK48) != (want & MASK48)
                   for got, want in zip(actual, expected)):
                record["failed"] = True
                error = HeaderError(
                    f"track-header payload mismatch unit={record['unit']} "
                    f"zone={record['zone']} half={record['half']}")
                self._record_error("read_header", error,
                                   unit=record["unit"],
                                   zone=record["zone"],
                                   half=record["half"])
                raise error
            normalized = actual != expected
            if normalized:
                for offset, value in enumerate(expected):
                    self.write_raw(address + offset, value & MASK50)
                self.header_normalizations += 1
            record["normalized"] = normalized
            record["words"] = tuple(expected)
            record["completed"] = True
            record["ready_after"] = bool(bits & DISK_READY_BITS[
                record["channel"]])

    def step(self):
        """One logical DMA beat; returns the engine's TransferStep or None."""
        result = self.adapter.step()
        self._refresh_transfers()
        self._refresh_headers()
        return result

    def run(self, max_steps=1_000_000):
        """Drive pending exchanges; returns the number of logical beats."""
        try:
            executed = self.adapter.run(max_steps=max_steps)
        except TransferError as error:
            self._record_error("run", error)
            self._refresh_transfers()
            self._refresh_headers()
            raise
        self._refresh_transfers()
        self._refresh_headers()
        return executed

    # ── state ─────────────────────────────────────────────────────────────
    def ready(self):
        result = dict(self.adapter.ready())
        result["disks_attached"] = sum(
            media is not None for media in self.adapter.engine.disks)
        result["drums_attached"] = sum(
            media is not None for media in self.adapter.engine.drums)
        return result

    def errors(self):
        engine = self.adapter.engine
        return {
            "count": len(self._errors),
            "disk_bits": engine.disk_errors,
            "drum_bits": engine.drum_errors,
            "disk_channels": [
                {
                    "channel": index,
                    "failure_bits": DISK_FAILURE[index],
                    "failed": bool(engine.disk_errors & DISK_FAILURE[index]),
                }
                for index in range(len(DISK_FAILURE))
            ],
            "drums": [
                {
                    "controller": index,
                    "failure_bits": DRUM_FAILURE[index],
                    "failed": bool(engine.drum_errors & DRUM_FAILURE[index]),
                }
                for index in range(len(DRUM_FAILURE))
            ],
            "last": (dict(self._errors[-1]) if self._errors else None),
            "log": [dict(item) for item in self._errors],
        }

    def images(self):
        disks = []
        for unit, media in enumerate(self.adapter.engine.disks):
            if media is None:
                continue
            disks.append({
                "engine_unit": unit,
                "e70_unit": unit + DISK_UNIT_BASE,
                "zones": len(media.words) // ZONE_WORDS,
                "words": len(media.words),
                "read_only": media.read_only,
            })
        drums = []
        for controller, media in enumerate(self.adapter.engine.drums):
            if media is None:
                continue
            drums.append({
                "controller": controller,
                "e70_unit": controller,
                "zones": len(media.words) // ZONE_WORDS,
                "words": len(media.words),
                "read_only": media.read_only,
            })
        return {
            "disk_units": ENGINE_DISK_UNITS,
            "drum_controllers": DRUM_CONTROLLERS,
            "e70_disk_unit_base": DISK_UNIT_BASE,
            "formatted_disk_zones": FORMATTED_ZONES,
            "disks": disks,
            "drums": drums,
            "mounted_disks": len(disks),
            "mounted_drums": len(drums),
        }

    def status(self):
        engine = self.adapter.engine
        return {
            "pending": engine.pending,
            "ready": self.ready(),
            "transfers": len(self.transfers),
            "header_reads": len(self.header_reads),
            "transferred_words": self.adapter.transferred_words,
            "completed_transfers": engine.completed_transfers,
            "completed_drum_transfers": engine.completed_drum_transfers,
            "completed_header_reads": engine.completed_header_reads,
            "header_normalizations": self.header_normalizations,
            "errors": len(self._errors),
        }

    def report(self):
        return {
            "scope": ("mass storage facade: E70 disk/drum image attachment "
                      "and logical channel exchanges; no tape, no host "
                      "files/mounts, no BlockIo/S7"),
            "timing_status": TIMING_STATUS,
            "supported": dict(SUPPORTED),
            "unsupported": dict(UNSUPPORTED),
            "images": self.images(),
            "ready": self.ready(),
            "transfers": {
                "count": len(self.transfers),
                "completed": sum(1 for record in self.transfers
                                 if record["completed"]),
                "pending": self.adapter.engine.pending,
                "transferred_words": self.adapter.transferred_words,
                "header_normalizations": self.header_normalizations,
                "records": [self._public_record(record)
                            for record in self.transfers],
                "headers": [self._public_record(record)
                            for record in self.header_reads],
            },
            "errors": self.errors(),
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "sources": [
                "uvu_adapter.py (E70 decode, routing, memory callbacks)",
                "uvu_transfer.py (channels, plans, ready/error bits)",
                "disk_format.py (scratch image and track-header authority)",
                "SupervisorIoController.Exchange.cs; "
                "HostedStorageService.Transfers.cs",
            ],
        }


def main():
    import json

    def read_raw(address):
        del address
        return 0

    def write_raw(address, value):
        del address, value

    storage = MassStorage(read_raw, write_raw)
    print(json.dumps(storage.report(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
