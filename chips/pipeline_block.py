"""БАК/БРЗ block: arithmetic command queue and deferred store buffer.

Source contract: TO-3 §§3.2–3.8 via `ArithmeticCommandBuffer.cs`,
`ArithmeticPipelineControl.cs`, `ArithmeticCommandWord.cs` and
`ArithmeticCommandEncoding.cs`; TO-2 §4.19 via `MappedMemoryBackend.Hardware.cs`
and the `AddressBuffer` of `MappedMemoryBackend.cs`. This is a logical block
with explicit NAND gates, no delays, pin numbers or certified chip properties.

Boundary: 17-bit command words and 50-bit BRZ words plus 15-bit BAZ targets
are cells of the single register registry. Ring pointers, permission/prepared/
active state, BRZ recency, version tags and the 16-bit request tag are
sequencer state of this block; their physical register widths are not yet
confirmed. Address translation and publication are supplied by callbacks: this
block never owns `memory.mapping` or MRAM. The physical target is frozen at
admission, so a later RP change cannot redirect an accepted write.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from address_unit import IntCell  # noqa: E402
from frontend import PackageNetlist  # noqa: E402
from netlist import Circuit, Logic, and2, bus_inputs  # noqa: E402
from register_map import RegisterBank  # noqa: E402

BAK_CAPACITY = 4
BRZ_CAPACITY = 8
MASK15 = 0x7FFF
MASK16 = 0xFFFF
MASK17 = (1 << 17) - 1
MASK50 = (1 << 50) - 1

# TO-3 table 1.1 / §3.8: the sixteen commands of the shared staged handler.
OPCODE_TO_AU = {
    "a+x": 0x04, "a-x": 0x05, "x-a": 0x06, "amx": 0x07,
    "aax": 0x09, "aex": 0x0A, "avx": 0x0C, "aox": 0x0D,
    "a/x": 0x0E, "a*x": 0x0F, "apx": 0x10, "aux": 0x11,
    "e+x": 0x14, "e-x": 0x15, "e+n": 0x1C, "e-n": 0x1D,
}
IMMEDIATE_OPS = frozenset(("e+n", "e-n"))
BUFFER_KINDS = {0: "write_results", 8: "read_numbers",
                16: "special_registers", 32: "console_devices"}


class PipelineError(RuntimeError):
    pass


class StoreAcceptance(Enum):
    """`BufferedStoreAcceptance` of `MappedMemoryBackend.Hardware.cs`."""
    WAITING_FOR_SLOT = "WaitingForSlot"
    ACCEPTED = "Accepted"
    ACCEPTED_WITH_PUBLICATION = "AcceptedWithPublication"
    ACCEPTED_ZERO = "AcceptedZero"  # a zero operand bypasses БРЗ entirely


@dataclass(frozen=True)
class CommandWord:
    """Decoded 17-bit БАК interface word; no guest instruction is inferred."""
    raw: int
    source: str
    operation_code: int
    index_operand: int
    immediate_operand: int
    buffer_number: int
    buffer_class_flags: int
    writes_control_registers: bool
    control_flags: int
    external_read: bool
    suppresses_external_control: bool
    external_address: int


@dataclass(frozen=True)
class Writeback:
    """A frozen publication lease; a newer value in the slot invalidates it."""
    slot: int
    request: int
    physical: int
    raw: int
    version: int


def _not(c, wire):
    return c.nand(wire, wire)


def _and3(c, a, b, d):
    return and2(c, and2(c, a, b), d)


def _and4(c, a, b, d, e):
    return and2(c, _and3(c, a, b, d), e)


def _or3(c, a, b, d):
    return _not(c, and2(c, _not(c, a), and2(c, _not(c, b), _not(c, d))))


def build_pipeline_circuit():
    """NAND network for queue acceptance, PVR/SPOP prerequisites and BRZ space."""
    c = Circuit("besm6-bak-brz")
    count = c.input_bus("count", 3)
    rpk = c.input("rpk")
    operand_ready = c.input("operand_ready")
    prepared = c.input("prepared")
    active = c.input("active")
    brz_count = c.input_bus("brz_count", 4)

    # The counters are 0..4 and 0..8; only the terminal value blocks.
    is_full = _and3(c, count[2], _not(c, count[1]), _not(c, count[0]))
    has_command = _or3(c, count[0], count[1], count[2])
    c.output("can_receive", _not(c, is_full))
    c.output("has_command", has_command)

    # PVR needs RPK, a ready operand, no prepared command and a queued command.
    prerequisites = and2(c, rpk, operand_ready)
    prepared_ok = and2(c, _not(c, prepared), has_command)
    c.output("pvr", and2(c, prerequisites, prepared_ok))
    # SPOP needs a prepared operation and no active predecessor.
    c.output("spop", and2(c, prepared, _not(c, active)))

    is_waiting = _and4(c, brz_count[3], _not(c, brz_count[2]),
                       _not(c, brz_count[1]), _not(c, brz_count[0]))
    c.output("brz_has_space", _not(c, is_waiting))
    c.output("brz_wait", is_waiting)
    return c


def decode_command(raw):
    if type(raw) is not int or not 0 <= raw <= MASK17:
        raise ValueError("Command word must fit 17 bits")
    if (raw & 0x10000) != 0:
        source = "external_device"
    elif (raw & 0x8000) != 0:
        source = "index_register"
    elif (raw & 0x100) != 0:
        source = "immediate"
    elif (raw & 0x80) != 0:
        source = "buffer_write"
    else:
        source = "buffer_read"
    return CommandWord(
        raw=raw,
        source=source,
        operation_code=(raw >> 9) & 0x3F,
        index_operand=raw & 0x7FFF,
        immediate_operand=raw & 0x7F,
        buffer_number=raw & 7,
        buffer_class_flags=(raw >> 3) & 7,
        writes_control_registers=source == "buffer_write" and (raw & 0x40) != 0,
        control_flags=raw & 7,
        external_read=source == "external_device" and (raw & 0x800) != 0,
        suppresses_external_control=source == "external_device" and (raw & 0x8000) != 0,
        external_address=raw & 0x7FF,
    )


def encode_command(name, immediate=0, buffer_kind=None, number=0):
    """Build a 17-bit interface word from a guest mnemonic and its operand."""
    try:
        code = OPCODE_TO_AU[name]
    except KeyError:
        raise ValueError(f"No staged AU encoding for {name!r}") from None
    if type(immediate) is not int or immediate < 0:
        raise ValueError("Immediate operand must be non-negative")
    if type(number) is not int or not 0 <= number <= 7:
        raise IndexError("Buffer number must be 0..7")
    base = code << 9
    if name in IMMEDIATE_OPS:
        if buffer_kind is not None or immediate > 127:
            raise ValueError("Immediate formation needs 7 bits and no buffer")
        return base | 0x100 | immediate
    if buffer_kind not in BUFFER_KINDS or immediate != 0:
        raise ValueError("Memory arithmetic needs a BRUS slot and no immediate")
    return base | buffer_kind | number


class BakBrzBlock:
    def __init__(self, bank=None, translate=None, publication=None):
        self.registers = bank or RegisterBank(IntCell)
        self._bak = tuple(self.registers.register("BAK", i) for i in range(BAK_CAPACITY))
        self._brz = tuple(self.registers.register("BRZ", i) for i in range(BRZ_CAPACITY))
        self._baz = tuple(self.registers.register("BAZ", i) for i in range(BRZ_CAPACITY))
        # The only paths from memory.mapping and to MRAM; never owned here.
        self.translate = translate or (lambda request: request & MASK15)
        self.publication = publication
        self.reserve_slot = False
        self.receive = 0
        self.issue = 0
        self.count = 0
        self.permission = False
        self.prepared = None
        self.active = None
        # MRU-first list of (slot, request), plus a version per physical slot.
        self._recency = []
        self._versions = [0] * BRZ_CAPACITY
        self.circuit = build_pipeline_circuit()
        self.packages = PackageNetlist(self.circuit)

    def _evaluate(self, operand_ready=False):
        if not 0 <= self.count <= BAK_CAPACITY:
            raise PipelineError("BAK count outside 0..4")
        if not 0 <= len(self._recency) <= BRZ_CAPACITY:
            raise PipelineError("BRZ count outside 0..8")
        inputs = {}
        inputs.update(bus_inputs("count", 3, self.count))
        inputs["rpk"] = int(self.permission)
        inputs["operand_ready"] = int(operand_ready)
        inputs["prepared"] = int(self.prepared is not None)
        inputs["active"] = int(self.active is not None)
        inputs.update(bus_inputs("brz_count", 4, len(self._recency)))
        return self.circuit.evaluate(inputs)

    @staticmethod
    def _bit(outputs, name):
        level = outputs[name]
        if level not in (Logic.ZERO, Logic.ONE):
            raise ValueError(f"Output {name} is not deterministic: {level}")
        return 1 if level is Logic.ONE else 0

    # --- БАК: four 17-bit command registers ---------------------------------
    def try_receive(self, command):
        if type(command) is not int or not 0 <= command <= MASK17:
            raise ValueError("Arithmetic command must fit 17 bits")
        if not self._bit(self._evaluate(), "can_receive"):
            return False
        self._bak[self.receive].clock(command)
        self.receive = (self.receive + 1) % BAK_CAPACITY
        self.count += 1
        return True

    def peek(self):
        if self.count == 0:
            return None
        return self._bak[self.issue].value

    def snapshot(self):
        return [self._bak[(self.issue + i) % BAK_CAPACITY].value
                for i in range(self.count)]

    def grant_permission(self):
        """RPK indication; never inferred from construction or IZOP."""
        self.permission = True

    def _accept(self):
        command = self.peek()
        if command is None:
            raise PipelineError("PVR requires a command in the selected register")
        self._bak[self.issue].clock(0)
        self.issue = (self.issue + 1) % BAK_CAPACITY
        self.count -= 1
        return command

    def try_accept_operand(self, operand_ready):
        """PVR: frees the БАК slot; slot release is not arithmetic completion."""
        if type(operand_ready) is not bool:
            raise TypeError("operand_ready must be bool")
        if not self._bit(self._evaluate(operand_ready=operand_ready), "pvr"):
            return False
        self.prepared = self._accept()
        self.permission = False
        return True

    def try_reject_operand(self):
        if not (self.permission and self.prepared is None
                and self._bit(self._evaluate(), "has_command")):
            return False
        self._accept()
        self.permission = False
        return True

    def try_start(self):
        """SPOP: start a prepared operation only after IZOP of its predecessor."""
        if not self._bit(self._evaluate(), "spop"):
            return False
        self.active = self.prepared
        self.prepared = None
        return True

    def complete(self):
        """IZOP: independent of whether a successor has been prepared."""
        if self.active is None:
            raise PipelineError("IZOP requires an active arithmetic operation")
        command = self.active
        self.active = None
        return command

    def discard_logical_request(self):
        """Host cancellation, not a hardware pulse."""
        while self.peek() is not None:
            self._accept()
        self.prepared = self.active = None
        self.permission = False

    def general_clear(self):
        """Actual general-clear signal; both rings return to the first register."""
        for cell in self._bak:
            cell.clock(0)
        self.receive = self.issue = self.count = 0
        self.prepared = self.active = None
        self.permission = False

    # --- БРЗ: eight deferred 50-bit stores ----------------------------------
    def brz_find(self, request):
        if type(request) is not int or not 0 <= request <= MASK16:
            raise ValueError("Request must fit 16 bits")
        for index, (_slot, tag) in enumerate(self._recency):
            if tag == request:
                return index
        return None

    def brz_has_space(self):
        return bool(self._bit(self._evaluate(), "brz_has_space"))

    def enable_supervisor_write_publication(self):
        """TO-2 §4.19: reserve a slot by publishing the oldest write."""
        if len(self._recency) == BRZ_CAPACITY:
            raise PipelineError("Publish pending writes before enabling reservation")
        self.reserve_slot = True

    def enqueue_store(self, request, raw):
        """Accept a store with the same outcomes as `AcceptHardwareStore`."""
        if type(request) is not int or not 0 <= request <= MASK16:
            raise ValueError("Request must fit 16 bits")
        if type(raw) is not int or not 0 <= raw <= MASK50:
            raise ValueError("Raw word must fit 50 bits")
        if (request & MASK15) == 0:
            return StoreAcceptance.ACCEPTED_ZERO
        index = self.brz_find(request)
        if index is None and not self.brz_has_space():
            return StoreAcceptance.WAITING_FOR_SLOT
        if index is None:
            used = {slot for slot, _ in self._recency}
            slot = next(i for i in range(BRZ_CAPACITY) if i not in used)
            self._recency.insert(0, (slot, request))
        else:
            slot, _tag = self._recency.pop(index)
            self._recency.insert(0, (slot, request))
        self._versions[slot] += 1
        self._brz[slot].clock(raw)
        self._baz[slot].clock(self.translate(request) & MASK15)
        if self.reserve_slot and len(self._recency) == BRZ_CAPACITY:
            self._publish_oldest()
            return StoreAcceptance.ACCEPTED_WITH_PUBLICATION
        return StoreAcceptance.ACCEPTED

    def _publish_oldest(self):
        lease = self.capture_oldest_write()
        if lease is None:
            return
        if self.publication is None:
            raise PipelineError("Publication sink required for a reserved slot")
        self.publication(lease.physical, lease.raw)
        self.complete_write(lease)

    def brz_register(self, slot):
        """Physical BRZ cell, independent of tag validity (host observation)."""
        if type(slot) is not int or not 0 <= slot < BRZ_CAPACITY:
            raise IndexError("Store slot must be 0..7")
        return self._brz[slot].value

    def brz_read(self, request):
        index = self.brz_find(request)
        if index is None:
            return None
        slot, _tag = self._recency[index]
        # A hit updates recency but does not change the stored word or version.
        if index:
            self._recency.insert(0, self._recency.pop(index))
        return self._brz[slot].value

    def capture_oldest_write(self):
        """Freeze a publication lease; a newer value in the slot invalidates it."""
        if not self._recency:
            return None
        slot, request = self._recency[-1]
        return Writeback(slot, request, self._baz[slot].value,
                         self._brz[slot].value, self._versions[slot])

    def complete_write(self, lease):
        if not isinstance(lease, Writeback):
            raise TypeError("Expected a Writeback lease")
        if not 0 <= lease.slot < BRZ_CAPACITY:
            raise IndexError("Store slot out of range")
        if self._versions[lease.slot] != lease.version:
            return False
        for index, (slot, _tag) in enumerate(self._recency):
            if slot == lease.slot:
                self._recency.pop(index)
                return True
        return False

    def flush_oldest(self, memory):
        """Publish the oldest write to memory.write_raw and free its slot."""
        lease = self.capture_oldest_write()
        if lease is None:
            return None
        memory.write_raw(lease.physical, lease.raw)
        if not self.complete_write(lease):
            raise PipelineError("BRZ version changed during publication")
        return lease

    def clear_stores(self):
        for cell in (*self._brz, *self._baz):
            cell.clock(0)
        self._recency.clear()
        self._versions = [0] * BRZ_CAPACITY

    def reset(self):
        self.general_clear()
        self.clear_stores()
        self.reserve_slot = False

    # --- reporting ----------------------------------------------------------
    def resources(self):
        gates = self.circuit.resources()
        packages = self.packages.report()
        return {
            "nand_gates": gates["nand_gates"],
            "packages": packages["packages"],
            "part": packages["part"],
            "unused_nand_sections": packages["unused_sections"],
            "max_logic_depth": gates["max_logic_depth"],
            "owners": {name: sorted(self.registers.blocks[name])
                       for name in ("au.queue", "memory.store")},
            "unmodelled": ["request tag RAM width", "BAK pointer register width",
                           "gate delays", "pinout", "electrical BOM"],
            "scope": "logical БАК/БРЗ block; no pinout, delays or electrical BOM",
        }

    def export_netlist(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(self.circuit.export(), indent=2) + "\n")
        return path

    def verify(self):
        """Cross-check every NAND output against independent boolean formulas."""
        checked = 0
        for count in range(BAK_CAPACITY + 1):
            for rpk in (0, 1):
                for operand_ready in (0, 1):
                    for prepared in (0, 1):
                        for active in (0, 1):
                            inputs = dict(bus_inputs("count", 3, count))
                            inputs.update({"rpk": rpk, "operand_ready": operand_ready,
                                           "prepared": prepared, "active": active})
                            inputs.update(bus_inputs("brz_count", 4, 0))
                            out = self.circuit.evaluate(inputs)
                            expected = {
                                "can_receive": count != 4,
                                "has_command": count != 0,
                                "pvr": bool(rpk and operand_ready and not prepared and count),
                                "spop": bool(prepared and not active),
                            }
                            for name, value in expected.items():
                                if self._bit(out, name) != int(value):
                                    raise AssertionError(f"{name} mismatch at count={count}")
                                checked += 1
        for brz_count in range(BRZ_CAPACITY + 1):
            inputs = dict(bus_inputs("count", 3, 0))
            inputs.update({"rpk": 0, "operand_ready": 0, "prepared": 0, "active": 0})
            inputs.update(bus_inputs("brz_count", 4, brz_count))
            out = self.circuit.evaluate(inputs)
            if self._bit(out, "brz_has_space") != int(brz_count != 8):
                raise AssertionError("BRZ space mismatch")
            if self._bit(out, "brz_wait") != int(brz_count == 8):
                raise AssertionError("BRZ wait mismatch")
            checked += 2
        return {"checked": checked, "gates": len(self.circuit.gates)}


def main():
    block = BakBrzBlock()
    print(json.dumps({"resources": block.resources(),
                      "verification": block.verify()}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
