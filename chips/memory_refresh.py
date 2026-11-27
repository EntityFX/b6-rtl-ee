"""Logical request arbitration and refresh scheduling for 32K x 50 memory.

This is a controller-side experiment. It owns no storage and never reads or
writes a word: `memory_block.MemoryBlock` remains the data owner. A grant here
only says that a request may start at the returned logical tick.

All intervals and durations are *logical arbitration ticks*, not nanoseconds.
No K565RU5 passport interval, RAS/CAS/WE sequence, row count or temperature
limit is asserted. `timing_status` is therefore ``"unknown"``.

Deterministic default assumptions:
  * 8 logical banks, 64 refresh rows per bank (512 rows, 64 words per row);
  * refresh every 64 ticks, occupying the whole memory for 2 ticks;
  * one CPU read or write occupies 1 tick;
  * CPU read/write queue capacity is 16 entries.

Refresh is granted before CPU whenever it is due. CPU reads and writes share
one FIFO, so a grant cannot silently reorder or drop a request. A full queue
returns ``False``; invalid addresses and request kinds raise.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from collections import deque

WORDS = 32768
WORD_BITS = 50
MASK15 = WORDS - 1

READ = "read"
WRITE = "write"
REFRESH = "refresh"
REQUEST_KINDS = (READ, WRITE)

TIMING_STATUS = "unknown"

DEFAULT_BANKS = 8
DEFAULT_ROWS_PER_BANK = 64
DEFAULT_REFRESH_INTERVAL_TICKS = 64
DEFAULT_REFRESH_DURATION_TICKS = 2
DEFAULT_CPU_DURATION_TICKS = 1
DEFAULT_QUEUE_CAPACITY = 16

UNMODELLED = (
    "RAS/CAS/WE and row/column address multiplexing",
    "nanosecond/electrical timing and K565RU5 passport values",
    "datasheet refresh row count, interval and temperature limits",
    "bank-level overlap, row-buffer policy and multi-port concurrency",
    "data path, 50-bit word transfer and data-ready latency",
    "DMA or other bus masters",
    "ECC/control-bit handling",
    "pinout and electrical BOM",
    "anti-starvation policy when interval <= refresh duration",
)


def _positive_int(name, value):
    if type(value) is not int:
        raise TypeError(f"{name} must be an integer")
    if value < 1:
        raise ValueError(f"{name} must be positive")
    return value


@dataclass(frozen=True)
class MemoryArbiterConfig:
    """Explicit logical assumptions; none of these is a passport value."""
    banks: int = DEFAULT_BANKS
    rows_per_bank: int = DEFAULT_ROWS_PER_BANK
    refresh_interval_ticks: int = DEFAULT_REFRESH_INTERVAL_TICKS
    refresh_duration_ticks: int = DEFAULT_REFRESH_DURATION_TICKS
    cpu_duration_ticks: int = DEFAULT_CPU_DURATION_TICKS
    queue_capacity: int = DEFAULT_QUEUE_CAPACITY

    def __post_init__(self):
        for name in ("banks", "rows_per_bank", "refresh_interval_ticks",
                     "refresh_duration_ticks", "cpu_duration_ticks",
                     "queue_capacity"):
            _positive_int(name, getattr(self, name))
        if WORDS % (self.banks * self.rows_per_bank) != 0:
            raise ValueError(
                "banks * rows_per_bank must divide the 32K word count exactly")

    @property
    def refresh_rows(self):
        return self.banks * self.rows_per_bank

    @property
    def row_words(self):
        return WORDS // self.refresh_rows

    def assumptions(self):
        return [
            "All intervals and durations are logical ticks, not nanoseconds; "
            "no K565RU5 passport timing is asserted.",
            f"Logical geometry: {self.banks} banks x {self.rows_per_bank} "
            f"refresh rows = {self.refresh_rows} rows of {self.row_words} "
            "words. This is a project assumption, not a chip geometry.",
            "CPU bank is address % banks; row is (address // banks) // "
            "row_words. This is a logical interleave, not a pinout.",
            f"Refresh is due every {self.refresh_interval_ticks} ticks and "
            f"occupies the whole memory for {self.refresh_duration_ticks} "
            "ticks.",
            "Refresh is granted before CPU whenever it is due; one global "
            "grant port means bank overlap/pipelining is not modelled.",
            f"A CPU read or write occupies {self.cpu_duration_ticks} tick(s); "
            "data-ready latency is not modelled.",
            f"CPU reads and writes share one FIFO of {self.queue_capacity} "
            "entries; overflow returns False and counts a rejection.",
            "Refresh sweeps banks and rows round-robin; the epoch increments "
            "when the index wraps.",
            "Default values are deterministic project assumptions, not "
            "passport data.",
        ]


@dataclass(frozen=True)
class RefreshTarget:
    index: int
    bank: int
    row: int


@dataclass(frozen=True)
class MemoryGrant:
    """Permission to start; it carries no data and does not publish a value."""
    kind: str
    address: int | None
    bank: int
    row: int
    start_tick: int
    done_tick: int
    refresh_index: int | None = None


class RefreshController:
    """Refresh counter and round-robin bank/row index, without a data path."""

    def __init__(self, config=None):
        if config is None:
            config = MemoryArbiterConfig()
        elif not isinstance(config, MemoryArbiterConfig):
            raise TypeError("config must be MemoryArbiterConfig or None")
        self.config = config
        self.ticks_since_refresh = 0
        self.refresh_index = 0
        self.epoch = 0
        self.manual_request = False
        self.grants = 0

    @property
    def total_rows(self):
        return self.config.refresh_rows

    @property
    def due(self):
        return (self.manual_request or
                self.ticks_since_refresh >=
                self.config.refresh_interval_ticks)

    @property
    def pending(self):
        return self.due

    def next_target(self):
        bank, row = divmod(self.refresh_index, self.config.rows_per_bank)
        return RefreshTarget(self.refresh_index, bank, row)

    def request(self):
        """Make a refresh due now; return False if one was already requested."""
        newly = not self.manual_request
        self.manual_request = True
        return newly

    def advance_tick(self):
        self.ticks_since_refresh += 1

    def take(self):
        """Consume one due refresh and advance bank/row round-robin."""
        if not self.due:
            raise RuntimeError("No refresh request is due")
        target = self.next_target()
        self.ticks_since_refresh = 0
        self.manual_request = False
        self.grants += 1
        self.refresh_index += 1
        if self.refresh_index == self.total_rows:
            self.refresh_index = 0
            self.epoch += 1
        return target

    def reset(self):
        self.ticks_since_refresh = 0
        self.refresh_index = 0
        self.epoch = 0
        self.manual_request = False
        self.grants = 0


class MemoryArbiter:
    """One FIFO of CPU requests plus a periodic refresh requester.

    `tick()` advances logical time by one tick and grants at most one request.
    The arbiter never touches `MemoryBlock`: callers must apply the granted
    read/write through their own data path.
    """

    def __init__(self, config=None):
        if config is None:
            config = MemoryArbiterConfig()
        elif not isinstance(config, MemoryArbiterConfig):
            raise TypeError("config must be MemoryArbiterConfig or None")
        self.config = config
        self.refresh = RefreshController(config)
        self._queue = deque()
        self.now = 0
        self._busy_until = 0
        self.grants = 0
        self.cpu_grants = 0
        self.read_grants = 0
        self.write_grants = 0
        self.stalls = 0
        self.cpu_stalls = 0
        self.refresh_stalls = 0
        self.rejected_enqueues = 0
        self.last_grant = None

    @property
    def busy(self):
        return self._busy_until > self.now

    @property
    def busy_until(self):
        return self._busy_until

    @property
    def refresh_grants(self):
        return self.refresh.grants

    @property
    def refresh_index(self):
        return self.refresh.refresh_index

    @property
    def refresh_counter(self):
        return self.refresh.ticks_since_refresh

    @property
    def refresh_pending(self):
        return self.refresh.due

    @property
    def pending_cpu(self):
        return len(self._queue)

    @property
    def pending_reads(self):
        return sum(1 for kind, _ in self._queue if kind == READ)

    @property
    def pending_writes(self):
        return sum(1 for kind, _ in self._queue if kind == WRITE)

    @property
    def pending(self):
        return self.pending_cpu + (1 if self.refresh_pending else 0)

    @staticmethod
    def _validate_address(address):
        if type(address) is not int:
            raise TypeError("Address must be an integer")
        if not 0 <= address <= MASK15:
            raise ValueError(f"Address must be in 0..{MASK15}")

    def locate(self, address):
        """Logical (bank, row) of an address; not a physical pin mapping."""
        self._validate_address(address)
        return (address % self.config.banks,
                (address // self.config.banks) // self.config.row_words)

    def enqueue(self, kind, address):
        """Append a CPU request; return False on a full queue, never drop."""
        if kind not in REQUEST_KINDS:
            raise ValueError(f"Unknown request kind: {kind!r}")
        self._validate_address(address)
        if len(self._queue) >= self.config.queue_capacity:
            self.rejected_enqueues += 1
            return False
        self._queue.append((kind, address))
        return True

    def enqueue_read(self, address):
        return self.enqueue(READ, address)

    def enqueue_write(self, address):
        return self.enqueue(WRITE, address)

    def request_refresh(self):
        """Force a refresh request; return False if it was already pending."""
        return self.refresh.request()

    def tick(self):
        """Advance one tick; return a MemoryGrant or None when only time passed."""
        self.refresh.advance_tick()
        cpu_waiting = bool(self._queue)
        refresh_waiting = self.refresh.due

        if self.now < self._busy_until:
            if cpu_waiting:
                self.cpu_stalls += 1
            if refresh_waiting:
                self.refresh_stalls += 1
            if cpu_waiting or refresh_waiting:
                self.stalls += 1
            self.now += 1
            return None

        if refresh_waiting:
            target = self.refresh.take()
            grant = MemoryGrant(
                REFRESH, None, target.bank, target.row,
                self.now, self.now + self.config.refresh_duration_ticks,
                target.index)
            self._busy_until = grant.done_tick
            self.grants += 1
            self.last_grant = grant
            if cpu_waiting:
                # Refresh has priority, so the queued CPU request waits.
                self.cpu_stalls += 1
                self.stalls += 1
            self.now += 1
            return grant

        if cpu_waiting:
            kind, address = self._queue.popleft()
            bank, row = self.locate(address)
            grant = MemoryGrant(
                kind, address, bank, row,
                self.now, self.now + self.config.cpu_duration_ticks)
            self._busy_until = grant.done_tick
            self.grants += 1
            self.cpu_grants += 1
            if kind == READ:
                self.read_grants += 1
            else:
                self.write_grants += 1
            self.last_grant = grant
            self.now += 1
            return grant

        self.now += 1
        return None

    def step(self):
        return self.tick()

    def drain(self, max_ticks=100_000):
        """Tick until the CPU queue is empty and the grant port is free.

        Periodic refresh grants may interleave with CPU grants. Refresh that is
        merely due at the end is left pending rather than consuming CPU time.
        """
        if type(max_ticks) is not int:
            raise TypeError("max_ticks must be an integer")
        if max_ticks < 0:
            raise ValueError("max_ticks must be non-negative")
        grants = []
        executed = 0
        while self._queue or self.busy:
            if executed >= max_ticks:
                raise RuntimeError("Arbitration tick limit exceeded")
            grant = self.tick()
            executed += 1
            if grant is not None:
                grants.append(grant)
        return grants

    def reset(self):
        self._queue.clear()
        self.now = 0
        self._busy_until = 0
        self.grants = 0
        self.cpu_grants = 0
        self.read_grants = 0
        self.write_grants = 0
        self.stalls = 0
        self.cpu_stalls = 0
        self.refresh_stalls = 0
        self.rejected_enqueues = 0
        self.last_grant = None
        self.refresh.reset()

    def report(self):
        target = self.refresh.next_target()
        return {
            "scope": "logical CPU/refresh arbitration only; no data read or write",
            "timing_status": TIMING_STATUS,
            "words": WORDS,
            "word_bits": WORD_BITS,
            "parameters": {
                "banks": self.config.banks,
                "rows_per_bank": self.config.rows_per_bank,
                "refresh_rows": self.config.refresh_rows,
                "row_words": self.config.row_words,
                "refresh_interval_ticks": self.config.refresh_interval_ticks,
                "refresh_duration_ticks": self.config.refresh_duration_ticks,
                "cpu_duration_ticks": self.config.cpu_duration_ticks,
                "queue_capacity": self.config.queue_capacity,
            },
            "now_tick": self.now,
            "busy": self.busy,
            "busy_until_tick": self._busy_until,
            "pending": self.pending,
            "pending_cpu": self.pending_cpu,
            "pending_reads": self.pending_reads,
            "pending_writes": self.pending_writes,
            "refresh_pending": self.refresh_pending,
            "grants": self.grants,
            "cpu_grants": self.cpu_grants,
            "read_grants": self.read_grants,
            "write_grants": self.write_grants,
            "refresh_grants": self.refresh_grants,
            "stalls": self.stalls,
            "cpu_stalls": self.cpu_stalls,
            "refresh_stalls": self.refresh_stalls,
            "rejected_enqueues": self.rejected_enqueues,
            "refresh_index": target.index,
            "refresh": {
                "counter_ticks": self.refresh.ticks_since_refresh,
                "interval_ticks": self.config.refresh_interval_ticks,
                "duration_ticks": self.config.refresh_duration_ticks,
                "next_index": target.index,
                "next_bank": target.bank,
                "next_row": target.row,
                "epoch": self.refresh.epoch,
                "total_rows": self.refresh.total_rows,
                "grants": self.refresh_grants,
            },
            "last_grant": (None if self.last_grant is None
                           else asdict(self.last_grant)),
            "assumptions": self.config.assumptions(),
            "unmodelled": list(UNMODELLED),
        }
