"""Opt-in physical-memory bridge: 50-bit control policy without shadow RAM (W1).

The bridge wraps an existing :class:`chips.memory_block.MemoryBlock` as the
single owner of physical words and shares its canonical RP/RZ cells.  It adds
the source-backed control-bit policy, panel 1..7, BRZ/BRS buffers and a raw
physical DMA bypass.  It never allocates a second word array.

Source contract: ``../besm6.net/src/Besm6.Architecture/Memory/MemoryWord50.cs:7-45``,
``MappedMemoryBackend.cs:15-18,43-53,82-181,204-239``, ``PageAssignment.cs:130-169``
and ``PhysicalMemory.cs:67-89``.  A functional 48-bit dump has no control bits;
importing one as an executable word is refused with :class:`ControlBitsAbsent`
instead of inventing PKL/PKP.  RAS/CAS, refresh and ns timing are outside scope
(``timing_status = unknown``).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from memory_block import (  # noqa: E402
    MASK15, MASK50, PAGES, PAGE_WORDS, MemoryBlock,
)
from memory_control_policy import (  # noqa: E402
    MASK48, MemoryControlFault, Word50Policy,
)

MEMORY_WORDS = PAGES * PAGE_WORDS
PANEL_REGISTERS = tuple(range(1, 8))
BRZ_CAPACITY = 8
BRS_CAPACITY = 4
PROFILE = "w1-physical-memory-bridge"
TIMING_STATUS = "unknown"

SUPPORTED = (
    "raw50_explicit_import",
    "form_derived_by_declared_pkl_pkp",
    "functional_48_import_with_absent_control",
    "panel_1_to_7_oldest_first_publication",
    "brz_8_oldest_first_under_admission_rp",
    "brs_4_invalidate_on_self_modification",
    "physical_dma_bypass",
    "page_and_zero_operand_boundaries",
    "supervisor_direct_instruction_fetch",
)

UNMODELLED = (
    "deriving control bits from a 48-bit functional dump",
    "RAS/CAS/WE multiplexing, refresh rows and electrical timing",
    "bus arbitration with CPU/DMA/refresh grants",
    "certified K565RU5 AC parameters and pinout",
    "guest handler semantics",
)


class NativeMemoryError(RuntimeError):
    """Base class for a memory operation the bridge must refuse."""


class ControlBitsAbsent(NativeMemoryError):
    """A word was imported as 48-bit functional data and has no raw control."""


class MemoryProtectionFault(NativeMemoryError):
    def __init__(self, page, kind):
        self.page = page
        self.kind = kind
        super().__init__(f"protected page {page} for {kind}")


class NativeDmaConflict(NativeMemoryError):
    """A DMA access conflicts with an unpublished CPU store."""


@dataclass(frozen=True)
class BufferedStore:
    address: int
    physical: int
    raw: int
    version: int


@dataclass(frozen=True)
class InstructionBufferEntry:
    physical: int
    raw: int
    version: int
    supervisor: bool = False
    source: str = "physical"


class PhysicalMemoryBridge:
    """Raw50 policy and buffers over a single backing memory block."""

    def __init__(self, backing=None, bank=None):
        self.backing = backing if backing is not None else MemoryBlock(bank=bank)
        if not callable(getattr(self.backing, "read_raw", None)) or not callable(
                getattr(self.backing, "write_raw", None)):
            raise TypeError("backing must provide read_raw/write_raw")
        self.mapping = getattr(self.backing, "mapping", None)
        if self.mapping is None:
            raise TypeError("backing must own a PageMap")
        self.registers = self.mapping.registers
        self._functional = {}
        self._panel = [None] * 8
        for register in PANEL_REGISTERS:
            self._panel[register] = Word50Policy.form(0, False, False)
        self._panel_pending = []
        self._brz = []
        self._brs = []
        self._version = 0
        self.events = []
        self.brz_publications = 0
        self.brs_invalidations = 0
        self.dma_words = 0

    # ------------------------------------------------------------- observation
    def _record(self, event, **fields):
        record = {"event": event, **fields}
        self.events.append(record)
        return record

    def _physical(self, address):
        if type(address) is not int or not 0 <= address <= MASK15:
            raise ValueError("Mathematical address must fit 15 bits")
        return self.mapping.translate(address)

    def _read_physical(self, physical):
        if physical in self._functional:
            raise ControlBitsAbsent(
                f"physical word {physical:#x} came from a functional 48-bit "
                "import; control bits are absent")
        return self.backing.read_raw(physical)

    def _write_physical(self, physical, raw):
        Word50Policy.validate_raw(raw)
        self._functional.pop(physical, None)
        self.backing.write_raw(physical, raw)

    def _check_protection(self, address, kind, *, protection_blocked=False):
        if protection_blocked:
            return
        page = address // PAGE_WORDS
        if self.mapping.is_protected(page):
            raise MemoryProtectionFault(page, kind)

    # ------------------------------------------------------------- initialise
    def initialize(self, count=MEMORY_WORDS):
        """C# MRAM init: number-zero everywhere, command-zero panel 1..7."""
        if type(count) is not int or not 1 <= count <= MEMORY_WORDS:
            raise ValueError("Memory count must be 1..32768")
        for address in range(count):
            self._write_physical(address, Word50Policy.form(0, True, True))
        for register in PANEL_REGISTERS:
            self._panel[register] = Word50Policy.form(0, False, False)
        self._panel_pending.clear()
        self._brz.clear()
        self._brs.clear()
        self._functional.clear()
        self._record("initialize", words=count, panel=list(PANEL_REGISTERS))

    # ---------------------------------------------------------------- imports
    def import_functional_48(self, address, data):
        """Keep payload only; raw access must refuse until control is declared."""
        Word50Policy.validate_data(data)
        physical = self._physical(address)
        self._functional[physical] = data
        self._record("import_functional_48", address=address & MASK15,
                     physical=physical, control_present=False)
        return physical

    def import_raw50(self, address, raw):
        """Explicit raw50 import; the two control bits are preserved as-is."""
        physical = self._physical(address)
        self._write_physical(physical, raw)
        self.invalidate_buffers(physical)
        self._record("import_raw50", address=address & MASK15,
                     physical=physical, raw=raw)
        return physical

    def declare_functional_control(self, address, *, invert_left,
                                   invert_right):
        """Promote an imported 48-bit word using an explicitly declared policy."""
        if type(invert_left) is not bool or type(invert_right) is not bool:
            raise TypeError("invert_left and invert_right must be bool")
        physical = self._physical(address)
        if physical not in self._functional:
            raise NativeMemoryError(
                f"physical word {physical:#x} was not imported as functional-48")
        raw = Word50Policy.form(
            self._functional.pop(physical), invert_left, invert_right)
        self.backing.write_raw(physical, raw)
        self._record(
            "declare_functional_control", physical=physical, raw=raw,
            invert_left=invert_left, invert_right=invert_right)
        return raw

    def read_functional_48(self, address):
        physical = self._physical(address)
        if physical not in self._functional:
            raise NativeMemoryError("address was not imported as functional-48")
        return self._functional[physical]

    # ------------------------------------------------------------ panel 1..7
    def panel_read(self, register, *, supervisor=False):
        if not supervisor:
            raise MemoryProtectionFault(register, "panel-operand")
        if register not in PANEL_REGISTERS:
            raise ValueError("Panel register must be 1..7")
        raw = self._panel[register]
        if Word50Policy.valid_operand(raw) is False:
            raise MemoryControlFault(raw, "panel-operand")
        return raw & MASK48

    def panel_write(self, register, data, *, invert_left, invert_right,
                    supervisor=False):
        if not supervisor:
            raise MemoryProtectionFault(register, "panel-operand")
        if register not in PANEL_REGISTERS:
            raise ValueError("Panel register must be 1..7")
        raw = Word50Policy.form(data, invert_left, invert_right)
        self._panel_pending.append((register, raw))
        published = None
        if len(self._panel_pending) > 8:
            published = self._panel_pending.pop(0)
            physical = self._physical(published[0])
            self._write_physical(physical, published[1])
            self.invalidate_buffers(physical)
        self._panel[register] = raw
        self._record("panel_write", register=register, raw=raw,
                     published=published[0] if published else None)
        return raw

    # ------------------------------------------------------------------ BRZ
    def _touch_brz(self, index):
        entry = self._brz.pop(index)
        self._brz.append(entry)
        return entry

    def enqueue_store(self, address, data, *, invert_left, invert_right,
                      protection_blocked=False):
        self._check_protection(address, "operand-write",
                               protection_blocked=protection_blocked)
        if address == 0:
            self._record("zero_operand_write_ignored", address=0)
            return "ignored"
        raw = Word50Policy.form(data, invert_left, invert_right)
        physical = self._physical(address)
        for index, entry in enumerate(self._brz):
            if entry.address == address:
                self._version += 1
                entry = BufferedStore(address, physical, raw, self._version)
                self._brz[index] = entry
                self._touch_brz(index)
                self._record("brz_update", address=address, physical=physical,
                             raw=raw, version=self._version)
                return "updated"
        if len(self._brz) >= BRZ_CAPACITY:
            self.flush_oldest()
        self._version += 1
        self._brz.append(BufferedStore(address, physical, raw, self._version))
        self._record("brz_enqueue", address=address, physical=physical,
                     raw=raw, version=self._version)
        return "accepted"

    def flush_oldest(self):
        if not self._brz:
            return None
        entry = self._brz.pop(0)
        if entry.version != next((item.version for item in self._brz
                                  if item.physical == entry.physical), entry.version):
            # A newer store to the same physical cell supersedes this writeback.
            self._record("stale_writeback_dropped", physical=entry.physical,
                         version=entry.version)
            return None
        self._write_physical(entry.physical, entry.raw)
        self.invalidate_buffers(entry.physical)
        self.brz_publications += 1
        self._record("brz_publish", physical=entry.physical, raw=entry.raw,
                     version=entry.version)
        return entry

    def flush_all(self):
        published = 0
        while self._brz:
            if self.flush_oldest() is not None:
                published += 1
        return published

    # ------------------------------------------------------------------ BRS
    def invalidate_buffers(self, physical):
        before = len(self._brs)
        self._brs = [entry for entry in self._brs if entry.physical != physical]
        self.brs_invalidations += before - len(self._brs)
        if before != len(self._brs):
            self._record("brs_invalidate", physical=physical)
        return before - len(self._brs)

    def _read_instruction(self, address, right, *, protection_blocked=False,
                          supervisor=False):
        # C# PageAssignment.ResolveInstruction: supervisor resolves directly,
        # bypassing RP, page-zero command closure and the protection mask.
        # Ordinary instruction fetches keep the W1 mapped path.
        if supervisor:
            physical = address & MASK15
            source = "panel" if physical in PANEL_REGISTERS else "physical"
        else:
            physical = self._physical(address)
            if physical // PAGE_WORDS == 0:
                raise MemoryProtectionFault(physical // PAGE_WORDS, "instruction")
            self._check_protection(address, "instruction",
                                   protection_blocked=protection_blocked)
            source = "physical"
        for index, entry in enumerate(self._brs):
            if (entry.physical == physical and entry.supervisor == supervisor
                    and entry.source == source):
                self._brs.append(self._brs.pop(index))
                raw = entry.raw
                break
        else:
            raw = (self._panel[physical] if source == "panel"
                   else self._read_physical(physical))
            self._version += 1
            if len(self._brs) >= BRS_CAPACITY:
                self._brs.pop(0)
            self._brs.append(InstructionBufferEntry(
                physical, raw, self._version, supervisor, source))
            self._record("brs_fill", physical=physical, raw=raw,
                         supervisor=supervisor, source=source)
        if not Word50Policy.valid_instruction(raw, right):
            raise MemoryControlFault(raw, "instruction-right" if right
                                     else "instruction-left")
        return raw & MASK48

    # --------------------------------------------------------- math accesses
    def read_math(self, address, *, supervisor=False, protection_blocked=False):
        address &= MASK15
        if address == 0:
            return 0
        if supervisor and address in PANEL_REGISTERS:
            return self.panel_read(address, supervisor=True)
        self._check_protection(address, "operand-read",
                               protection_blocked=protection_blocked)
        for entry in self._brz:
            if entry.address == address:
                self._record("brz_hit", address=address, raw=entry.raw)
                return entry.raw & MASK48
        physical = self._physical(address)
        raw = self._read_physical(physical)
        if not Word50Policy.valid_operand(raw):
            raise MemoryControlFault(raw, "operand")
        return raw & MASK48

    def write_math(self, address, data, *, invert_left, invert_right,
                   supervisor=False, protection_blocked=False):
        if supervisor and (address & MASK15) in PANEL_REGISTERS:
            return self.panel_write(
                address & MASK15, data, invert_left=invert_left,
                invert_right=invert_right, supervisor=True)
        return self.enqueue_store(
            address & MASK15, data, invert_left=invert_left,
            invert_right=invert_right,
            protection_blocked=protection_blocked)

    def fetch_instruction(self, address, *, right=False,
                          protection_blocked=False, supervisor=False):
        if type(supervisor) is not bool:
            raise TypeError("supervisor must be bool")
        return self._read_instruction(address & MASK15, bool(right),
                                      protection_blocked=protection_blocked,
                                      supervisor=supervisor)

    # ------------------------------------------------------------- raw/DMA
    def read_raw(self, physical):
        return self._read_physical(physical)

    def write_raw(self, physical, raw):
        self._write_physical(physical, raw)

    def dma_read(self, physical, count):
        self._check_dma_range(physical, count)
        self._check_dma_conflicts(physical, count)
        words = [self.read_raw(physical + index) for index in range(count)]
        self.dma_words += len(words)
        self._record("dma_read", physical=physical, count=count)
        return words

    def dma_write(self, physical, words):
        values = list(words)
        self._check_dma_range(physical, len(values))
        for raw in values:
            Word50Policy.validate_raw(raw)
        self._check_dma_conflicts(physical, len(values))
        if any(physical <= entry.physical < physical + len(values) for entry in self._brs):
            raise NativeDmaConflict(
                "DMA overlaps a cached instruction; explicit coherence is required")
        for offset, raw in enumerate(values):
            address = physical + offset
            self.write_raw(address, raw)
        self.dma_words += len(values)
        self._record("dma_write", physical=physical, count=len(values))
        return len(values)

    def _check_dma_range(self, physical, count):
        if type(physical) is not int or type(count) is not int or count < 0:
            raise ValueError("DMA address and non-negative count must be integers")
        if not 0 <= physical <= MEMORY_WORDS or physical + count > MEMORY_WORDS:
            raise ValueError("DMA range exceeds physical memory")

    def _check_dma_conflicts(self, physical, count):
        if any(physical <= entry.physical < physical + count for entry in self._brz):
            raise NativeDmaConflict(
                "DMA overlaps an unpublished CPU store; arbitration is required")

    def dma_read_word(self, physical):
        return self.dma_read(physical, 1)[0]

    def dma_write_word(self, physical, raw):
        self.dma_write(physical, [raw])

    def store_command(self, address, data):
        """Host/supervisor command store: flush aliases, then command control."""
        self.flush_all()
        physical = self._physical(address & MASK15)
        raw = Word50Policy.form(data, False, False)
        self._write_physical(physical, raw)
        self.invalidate_buffers(physical)
        self._record("store_command", address=address & MASK15,
                     physical=physical, raw=raw)
        return raw

    def replace_physical_from_host(self, address, raw):
        physical = self._physical(address & MASK15)
        self._write_physical(physical, raw)
        self._brz = [entry for entry in self._brz if entry.physical != physical]
        self.invalidate_buffers(physical)
        self._record("replace_physical_from_host", physical=physical, raw=raw)
        return physical

    # ----------------------------------------------------------------- report
    def snapshot(self):
        return {
            "brz": [(entry.address, entry.physical, entry.raw)
                    for entry in self._brz],
            "brs": [(entry.physical, entry.raw) for entry in self._brs],
            "brs_tags": [(entry.supervisor, entry.source) for entry in self._brs],
            "panel": list(self._panel),
            "panel_pending": len(self._panel_pending),
            "functional_absent": sorted(self._functional),
            "brz_publications": self.brz_publications,
            "brs_invalidations": self.brs_invalidations,
            "dma_words": self.dma_words,
        }

    def report(self):
        return {
            "profile": PROFILE,
            "supported": list(SUPPORTED),
            "unmodelled": list(UNMODELLED),
            "timing_status": TIMING_STATUS,
            "hardwareOsBootProven": False,
            "snapshot": self.snapshot(),
        }
