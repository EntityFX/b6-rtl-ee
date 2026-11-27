"""Logical УВУ channel/transfer engine for disk and drum exchanges.

Source contract: `SupervisorIoController.Exchange.cs` and
`SupervisorIoController.Memory.cs`. The engine owns two disk channels, two
drum channels, pending transfer plans, service/data word lists and ready/error
bits. A transfer moves actual 50-bit words between memory callbacks and an
attached image; it does not use host `BlockIo` and is not wired into the S7
path yet.

This is a channel-level logical model. It deliberately does not provide
electrical timing, pinout, DRAM refresh or historical controller details.
`step()` is one logical DMA beat, never a nanosecond claim. The C# completion
delay is functional and is not copied here.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

MASK48 = (1 << 48) - 1
MASK50 = (1 << 50) - 1
ZONE_WORDS = 1032
PAGE_MODE = 1 << 18
READ_OPERATION = 1 << 17
SYSTEM_DATA_ONLY = 1 << 20
GOOD_STATUS = 0x300100

CHANNEL3_FREE = 1 << 28
CHANNEL4_FREE = 1 << 27
DRUM1_FREE = 1 << 45
DRUM2_FREE = 1 << 44
DISK_FAILURE = (16, 8)
DRUM_FAILURE = (64, 32)


class TransferError(RuntimeError):
    """Unsupported or impossible transfer; never silently skipped."""


@dataclass
class Media:
    words: list[int]
    read_only: bool


@dataclass
class TransferPlan:
    """One pending exchange: service words followed by data words."""

    to_memory: bool
    media: list[int]
    words: list[tuple[int, int]]
    ready_bit: int
    offset: int = 0
    kind: str = "disk"
    index: int = 0

    @property
    def remaining(self):
        return len(self.words) - self.offset


@dataclass
class Channel:
    index: int
    unit: int
    command: int = 0
    memory: int = 0
    zone: int = 0
    half: int = 0
    status: int = 0
    pending: TransferPlan | None = None
    completed: int = 0


@dataclass(frozen=True)
class TransferStep:
    kind: str
    index: int
    memory_address: int
    media_index: int
    remaining: int
    completed: bool


class UvuTransferEngine:
    """Owns channels and performs one real word per `step()`."""

    def __init__(self, read_memory=None, write_memory=None,
                 raise_interrupts=None, clear_interrupts=None, notify=None,
                 memory_words=32768):
        if type(memory_words) is not int or memory_words < 1:
            raise ValueError("memory_words must be positive")
        self.read_memory = read_memory
        self.write_memory = write_memory
        self._raise_callback = raise_interrupts
        self._clear_callback = clear_interrupts
        self._notify_callback = notify
        self.memory_words = memory_words
        self.channels = [Channel(0, 0), Channel(1, 8)]
        self.disks: list[Media | None] = [None] * 16
        self.drums: list[Media | None] = [None] * 2
        self._drum_pending: list[TransferPlan | None] = [None, None]
        self.disk_errors = 0
        self.drum_errors = 0
        self.interrupt_bits = 0
        self.completed_transfers = 0
        self.completed_drum_transfers = 0
        self.completed_header_reads = 0

    # ── media ─────────────────────────────────────────────────────────────
    @staticmethod
    def _validate_words(words, length=None):
        if not isinstance(words, (list, tuple)):
            raise TypeError("Media words must be a list or tuple")
        if not words or (length is not None and len(words) != length):
            raise ValueError("Invalid media length")
        for word in words:
            if type(word) is not int or not 0 <= word <= MASK50:
                raise ValueError("Media word must fit 50 bits")

    def attach_disk(self, unit, words, read_only=True):
        if type(unit) is not int or not 0 <= unit < 16:
            raise IndexError("Disk unit must be in 0..15")
        if len(words) == 0 or len(words) % ZONE_WORDS:
            raise ValueError("Disk image must consist of full zones")
        if self.channels[unit // 8].pending is not None:
            raise TransferError("Cannot replace a disk during an exchange")
        self._validate_words(words)
        self.disks[unit] = Media(list(words), bool(read_only))
        return self.disks[unit]

    def attach_drum(self, controller, words, read_only=False):
        if type(controller) is not int or not 0 <= controller < 2:
            raise IndexError("Drum controller must be 0 or 1")
        if self._drum_pending[controller] is not None:
            raise TransferError("Cannot replace a drum during an exchange")
        self._validate_words(words, 256 * ZONE_WORDS)
        self.drums[controller] = Media(list(words), bool(read_only))
        self._raise(DRUM1_FREE if controller == 0 else DRUM2_FREE)
        self._notify()
        return self.drums[controller]

    def _selected_disk(self, channel):
        return None if channel.unit < 0 else self.disks[channel.unit]

    # ── interrupt plumbing ────────────────────────────────────────────────
    def _raise(self, bits):
        self.interrupt_bits = (self.interrupt_bits | bits) & MASK48
        if self._raise_callback is not None:
            self._raise_callback(bits)

    def _clear(self, bits):
        self.interrupt_bits &= ~bits & MASK48
        if self._clear_callback is not None:
            self._clear_callback(bits)

    def _notify(self):
        if self._notify_callback is not None:
            self._notify_callback()

    # ── disk commands ─────────────────────────────────────────────────────
    def _check_channel(self, index):
        if type(index) is not int or not 0 <= index < 2:
            raise IndexError("Disk channel must be 0 or 1")
        if self.channels[index].pending is not None:
            raise TransferError("Disk channel already has a pending exchange")

    def setup_disk(self, index, command):
        """C# `SetupDisk`: capture address and length, do not start DMA."""
        self._check_channel(index)
        if type(command) is not int or not 0 <= command <= MASK48:
            raise ValueError("Disk command must fit 48 bits")
        channel = self.channels[index]
        page = bool(command & PAGE_MODE)
        block = (command & 0x7800000) >> 8
        page_field = (command & (0x1F000 if page else 0x1F800)) >> 2
        address = block | page_field
        length = 1024 if page else 512
        if address + length > self.memory_words:
            raise TransferError("Disk DMA range exceeds memory")
        channel.command = command
        channel.memory = address
        self.disk_errors &= ~DISK_FAILURE[index]
        self._clear(CHANNEL3_FREE if index == 0 else CHANNEL4_FREE)
        self._notify()
        return channel

    def control_disk(self, index, command):
        """C# `ControlDisk`; only source-backed commands are accepted."""
        self._check_channel(index)
        if type(command) is not int or not 0 <= command <= MASK48:
            raise ValueError("Disk control must fit 48 bits")
        channel = self.channels[index]
        if command & 0x800:
            return self.begin_disk_transfer(
                index, (command >> 1) & 1023, command & 1)
        if command & 0x400:
            mask = command & 255
            if mask == 0:
                channel.unit = -1
                return None
            channel.unit = index * 8 + (mask.bit_length() - 1)
            if self._selected_disk(channel) is None:
                self.disk_errors |= DISK_FAILURE[index]
            self._raise(CHANNEL3_FREE if index == 0 else CHANNEL4_FREE)
            self._notify()
            return None
        if command & 0x100:
            self._raise(CHANNEL3_FREE if index == 0 else CHANNEL4_FREE)
            self._notify()
            return None
        operation = command & 63
        if operation in (0, 1, 2, 3, 4, 6, 35, 36, 40):
            return None
        if operation == 8:
            channel.status = 0
            return None
        if operation == 9:
            channel.status = GOOD_STATUS & 4095 if self._selected_disk(channel) else 0
            return None
        if operation == 25:
            channel.status = GOOD_STATUS >> 12 if self._selected_disk(channel) else 0
            return None
        if operation in (7, 39):
            return self.read_track_header(index)
        raise TransferError(f"Unsupported disk control {operation}")

    def begin_disk_transfer(self, index, zone, half):
        self._check_channel(index)
        channel = self.channels[index]
        image = self._selected_disk(channel)
        if (image is None or zone >= len(image.words) // ZONE_WORDS
                or (not (channel.command & READ_OPERATION) and image.read_only)):
            self.disk_errors |= DISK_FAILURE[index]
            self._notify()
            return False
        command = channel.command
        page = bool(command & PAGE_MODE)
        read = bool(command & READ_OPERATION)
        service_only = bool(command & SYSTEM_DATA_ONLY)
        count = 1024 if page else 512
        service_count = 8 if page else 4
        service_offset = zone * ZONE_WORDS + (0 if page else half * 4)
        data_offset = zone * ZONE_WORDS + 8 + (0 if page else half * 512)
        service_address = (24 if index == 0 else 32) + (0 if page else half * 4)
        channel.zone = zone
        channel.half = half
        data_count = 0 if read and service_only else count
        words = [(service_address + i, service_offset + i)
                 for i in range(service_count)]
        words += [(channel.memory + i, data_offset + i)
                  for i in range(data_count)]
        self._clear(CHANNEL3_FREE if index == 0 else CHANNEL4_FREE)
        channel.pending = TransferPlan(
            to_memory=read, media=image.words, words=words,
            ready_bit=CHANNEL3_FREE if index == 0 else CHANNEL4_FREE,
            kind="disk", index=index)
        self._notify()
        return True

    def _track_header_words(self, index):
        channel = self.channels[index]
        absolute_head = channel.zone * 2 + channel.half
        address_code = ((absolute_head // 10) << 20) | ((absolute_head % 10) << 16)
        if channel.zone >= 1000:
            address_code |= 1 << 29
        a, b = address_code >> 12, address_code >> 24
        while b:
            carry = a & b
            a ^= b
            b = carry >> 1
        address_code |= ~a & 4095
        header = (0xF04000000000 | (address_code << 8), 0x7E0,
                  0x100000003FFF | (address_code << 14), MASK48)
        words = []
        for value in header:
            comb = 0
            for column in range(5):
                for row in range(9):
                    comb |= ((value >> (column * 9 + row)) & 1) << (column + row * 5)
            words.append(comb & MASK50)
        return words

    def read_track_header(self, index):
        self._check_channel(index)
        channel = self.channels[index]
        if self._selected_disk(channel) is None:
            self.disk_errors |= DISK_FAILURE[index]
            self._notify()
            return False
        service_address = (24 if index == 0 else 32) + channel.half * 4
        words = self._track_header_words(index)
        self.disk_errors &= ~DISK_FAILURE[index]
        self._clear(CHANNEL3_FREE if index == 0 else CHANNEL4_FREE)
        channel.pending = TransferPlan(
            to_memory=True, media=words,
            words=[(service_address + i, i) for i in range(4)],
            ready_bit=CHANNEL3_FREE if index == 0 else CHANNEL4_FREE,
            kind="header", index=index)
        self._notify()
        return True

    # ── drum commands ─────────────────────────────────────────────────────
    def transfer_drum(self, controller, command):
        if type(controller) is not int or not 0 <= controller < 2:
            raise IndexError("Drum controller must be 0 or 1")
        if self._drum_pending[controller] is not None:
            raise TransferError("Drum channel already has a pending exchange")
        if type(command) is not int or not 0 <= command <= MASK48:
            raise ValueError("Drum command must fit 48 bits")
        if command & 0x400000 or (not (command & READ_OPERATION)
                                  and command & 0x200000):
            raise TransferError("Drum overlay or malformed-parity write")
        page = bool(command & PAGE_MODE)
        read = bool(command & READ_OPERATION)
        service_only = bool(command & SYSTEM_DATA_ONLY)
        address = ((command & (0x1F000 if page else 0x1FC00)) >> 2
                   | (command & 0x7800000) >> 8)
        count = 1024 if page else 256
        if address + count > self.memory_words:
            raise TransferError("Drum DMA range exceeds memory")
        zone = (command & 0x3FC) >> 2
        sector = 0 if page else command & 3
        service_count = 8 if page else 2
        service_offset = zone * ZONE_WORDS + sector * 2
        data_offset = zone * ZONE_WORDS + 8 + sector * 256
        service_address = (8 if controller == 0 else 16) + sector * 2
        failure = DRUM_FAILURE[controller]
        ready = DRUM1_FREE if controller == 0 else DRUM2_FREE
        image = self.drums[controller]
        if image is None or (not read and image.read_only):
            self.drum_errors |= failure
            self._notify()
            return False
        self.drum_errors &= ~failure
        data_count = 0 if read and service_only else count
        words = [(service_address + i, service_offset + i)
                 for i in range(service_count)]
        words += [(address + i, data_offset + i) for i in range(data_count)]
        self._clear(ready)
        self._drum_pending[controller] = TransferPlan(
            to_memory=read, media=image.words, words=words,
            ready_bit=ready, kind="drum", index=controller)
        self._notify()
        return True

    # ── execution ─────────────────────────────────────────────────────────
    def _active_plans(self):
        for channel in self.channels:
            if channel.pending is not None:
                yield channel.pending
        for plan in self._drum_pending:
            if plan is not None:
                yield plan

    @property
    def pending(self):
        return sum(1 for _ in self._active_plans())

    def _memory_callbacks(self):
        if self.read_memory is None or self.write_memory is None:
            raise TransferError("Memory read/write callbacks are not attached")
        return self.read_memory, self.write_memory

    def _complete(self, plan):
        if plan.kind == "disk":
            self.channels[plan.index].pending = None
            self.channels[plan.index].completed += 1
            self.completed_transfers += 1
        elif plan.kind == "header":
            self.channels[plan.index].pending = None
            self.completed_header_reads += 1
        elif plan.kind == "drum":
            self._drum_pending[plan.index] = None
            self.completed_drum_transfers += 1
        else:
            raise TransferError(f"Unknown transfer kind {plan.kind}")
        self._raise(plan.ready_bit)
        self._notify()

    def step(self):
        """Move one word; return None when no channel is pending."""
        plan = next(self._active_plans(), None)
        if plan is None:
            return None
        read_memory, write_memory = self._memory_callbacks()
        address, media_index = plan.words[plan.offset]
        if plan.to_memory:
            if not 0 <= media_index < len(plan.media):
                raise TransferError("Media index out of range")
            write_memory(address, plan.media[media_index])
        else:
            if not 0 <= media_index < len(plan.media):
                raise TransferError("Media index out of range")
            plan.media[media_index] = read_memory(address) & MASK50
        plan.offset += 1
        remaining = plan.remaining
        completed = remaining == 0
        step = TransferStep(plan.kind, plan.index, address, media_index,
                            remaining, completed)
        if completed:
            self._complete(plan)
        return step

    def tick(self):
        """Alias for one logical DMA beat; no wall-clock meaning."""
        return self.step()

    def run(self, max_steps=1_000_000):
        executed = 0
        while self.pending:
            if executed >= max_steps:
                raise TransferError("Transfer step limit exceeded")
            self.step()
            executed += 1
        return executed

    def status(self):
        return {
            "disk_errors": self.disk_errors,
            "drum_errors": self.drum_errors,
            "interrupts": self.interrupt_bits,
            "pending": self.pending,
            "completed_transfers": self.completed_transfers,
            "completed_drum_transfers": self.completed_drum_transfers,
            "completed_header_reads": self.completed_header_reads,
            "channels": [
                {"unit": channel.unit, "pending": channel.pending is not None,
                 "memory": channel.memory, "zone": channel.zone,
                 "half": channel.half, "status": channel.status,
                 "completed": channel.completed}
                for channel in self.channels
            ],
        }

    def resources(self):
        return {
            "scope": "logical disk/drum channel and DMA transfer engine",
            "netlist": "not built in this slice",
            "source": "SupervisorIoController.Exchange.cs, .Memory.cs",
            "unmodelled": ["electrical timing", "pinout", "DRAM refresh",
                           "host scheduler", "guest OS handler"],
        }
