"""Supervisor block: modes, traps, returns, watches and interrupt latch.

Source contract: TO-8 §§3.55–3.60, 6.16, 6.35, 7.5–7.21 as implemented by
`../besm6.net/src/Besm6.Processor/Supervisor/SupervisorControl.cs` and
`ControlUnitStatus.cs`. This is a logical block with explicit gates; it has no
gate delays, pin numbers or certified chip properties.

Boundary: this block owns the decision logic and the supervisor cells of the
single register registry. K/H and M14 stay with `cu.fetch`/`cu.address`; the
block returns an explicit `CpuTransfer` that the caller must apply. Memory
buffers, RP/RZ assignment and peripheral devices stay with their own blocks
and raise `UnsupportedRegister` here instead of being silently emulated.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
import random
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from address_unit import IntCell  # noqa: E402
from frontend import PackageNetlist  # noqa: E402
from netlist import Circuit, Logic, and2, bus_inputs, bus_value, mux2, not1, or2, xor2  # noqa: E402
from register_map import RegisterBank  # noqa: E402

MASK15 = 0x7FFF
MASK16 = 0xFFFF
MASK24 = 0xFFFFFF
MASK48 = (1 << 48) - 1
KNOWN_MASK = 0xC1F
ADDRESS_CONTROL_MASK = 0x403
SAVED_FLAGS_MASK = 0x73F
SAVED_RIGHT_HALF = 0x100
SAVED_NEXT_INSTRUCTION = 0x200
SAVED_MODE_BITS = 0x30

MATHEMATICAL = 0
EXTRACODE = 1
INTERRUPT = 2
EXTERNAL_VECTOR = 0x141
INTERNAL_VECTOR = 0x140

KIND_EXTERNAL = 0
KIND_EXTRACODE = 1
KIND_INTERNAL = 2


class SupervisorError(RuntimeError):
    pass


class PrivilegeViolation(SupervisorError):
    pass


class UnsupportedModifier(SupervisorError):
    pass


class UnsupportedRegister(SupervisorError):
    pass


class SupervisorHalt(SupervisorError):
    """Shared stop policy of serial faults and hardware input (УУ)."""

    def __init__(self, signal):
        self.signal = signal
        super().__init__(f"Supervisor stopped on internal hardware signal {signal:06o}")


class HardwareWatch(SupervisorError):
    """Address comparison matched; signal and return position are explicit."""

    def __init__(self, signal, command):
        self.signal = signal
        self.command = bool(command)
        super().__init__(f"Hardware address comparison matched: {signal:06o}")

    def describe(self, start_k, right):
        """C# DescribeSupervisorFailure for watch faults."""
        if type(start_k) is not int or not 0 <= start_k <= MASK15:
            raise ValueError("Instruction address must fit 15 bits")
        if type(right) is not bool:
            raise TypeError("right must be bool")
        next_word = (start_k + 1) & MASK15
        if self.command:
            return FaultDescription(
                self.signal, start_k if not right else next_word,
                0x200 if right else 0x300)
        return FaultDescription(
            self.signal, next_word if right else start_k,
            0x300 if right else 0x200)


@dataclass(frozen=True)
class FaultDescription:
    signal: int
    return_word: int
    saved_flags: int


@dataclass(frozen=True)
class CpuTransfer:
    """Values the caller must commit to `cu.fetch`/`cu.address`."""
    k: int
    right: bool
    apply_c: bool
    extracode_address: int | None = None


def _bit(outputs, name):
    level = outputs[name]
    if level not in (Logic.ZERO, Logic.ONE):
        raise ValueError(f"Output {name} is not deterministic: {level}")
    return 1 if level is Logic.ONE else 0


def _or_reduce(c, wires):
    current = list(wires)
    if not current:
        return c.zero
    while len(current) > 1:
        following = [or2(c, current[i], current[i + 1])
                     for i in range(0, len(current) - 1, 2)]
        if len(current) % 2:
            following.append(current[-1])
        current = following
    return current[0]


def build_supervisor_circuit():
    """NAND network for watch equality, stop policy and saved flags.

    All three combinational results used by the block are computed here; the
    Python methods only select operands and commit the registered outputs.
    """
    c = Circuit("besm6-supervisor")
    cmp_bus = c.input_bus("cmp", 16)
    req_bus = c.input_bus("req", 16)
    signal = c.input_bus("signal", 24)
    status = c.input_bus("status", 15)
    arith_blocked = c.input("arith_blocked")
    cur_mode = c.input_bus("cur_mode", 2)
    apply_c = c.input("apply_c")
    right = c.input("right")
    saved_in = c.input_bus("saved_in", 15)
    kind = c.input_bus("kind", 2)

    # Equality of the 16-bit encoded request and the armed comparison address.
    differences = [xor2(c, cmp_bus[i], req_bus[i]) for i in range(16)]
    c.output("eq", not1(c, _or_reduce(c, differences)))

    # AcceptInternalInterrupt: arithmetic (21/22), control (20/14), other.
    arithmetic = or2(c, signal[21], signal[22])
    control = or2(c, signal[20], signal[14])
    arith_stop = or2(c, status[2], status[3])
    halt_arithmetic = and2(c, arith_stop, not1(c, arith_blocked))
    halt_control = and2(c, control, status[3])
    halt_other = status[2]
    halt_non_arithmetic = mux2(c, control, halt_other, halt_control)
    c.output("arith", arithmetic)
    c.output("control", control)
    c.output("halt", mux2(c, arithmetic, halt_non_arithmetic, halt_arithmetic))

    # M23 composition: external = CaptureFlags, extracode = without 0x130,
    # internal = without 0x300 plus the supplied 0x130/0x300 bits.
    use_internal = kind[1]
    use_extracode = and2(c, kind[0], not1(c, kind[1]))
    saved = []
    for i in range(15):
        if i in (0, 1, 10):
            capture = status[i]
        elif i == 2:
            capture = cur_mode[0]
        elif i == 3:
            capture = cur_mode[1]
        elif i == 4:
            capture = apply_c
        elif i == 8:
            capture = right
        else:
            capture = c.zero
        extracode = c.zero if i in (4, 5, 8) else capture
        # Internal entry masks only 0x300 from CaptureFlags, then ORs the
        # supplied 0x330 bits: bits 4/5 are combined, not replaced.
        if i in (8, 9):
            internal = saved_in[i]
        elif i in (4, 5):
            internal = or2(c, capture, saved_in[i])
        else:
            internal = capture
        middle = mux2(c, use_extracode, capture, extracode)
        saved.append(mux2(c, use_internal, middle, internal))
    c.output_bus("saved", tuple(saved))
    return c


def capture_flags(status, mode, apply_c, right):
    return ((status & ADDRESS_CONTROL_MASK) | ((mode & 3) << 2) |
            (0x10 if apply_c else 0) | (0x100 if right else 0))


def reference_saved(kind, status, mode, apply_c, right, saved_flags):
    """Independent Python formula for cross-checking the NAND network."""
    captured = capture_flags(status, mode, apply_c, right)
    if kind == KIND_EXTERNAL:
        return captured & MASK15
    if kind == KIND_EXTRACODE:
        return captured & ~0x130 & MASK15
    if kind == KIND_INTERNAL:
        return ((captured & ~0x300) | (saved_flags & 0x330)) & MASK15
    raise ValueError(f"Unknown saved-flags kind: {kind}")


def reference_halt(signal, status, blocked):
    arithmetic = (signal & (3 << 21)) != 0
    control = (signal & ((1 << 20) | (1 << 14))) != 0
    stop = (0x004 | 0x008) if arithmetic else (0x008 if control else 0x004)
    return bool((not arithmetic or not blocked) and (status & stop))


def extracode_vector(opcode):
    if type(opcode) is not int:
        raise TypeError("Opcode must be an integer")
    if 0x28 <= opcode <= 0x3F:
        return 0x140 + opcode
    if opcode == 0x80:
        return 0x170
    if opcode == 0x88:
        return 0x171
    raise ValueError(f"Opcode has no supervisor vector: {opcode:o}")


class SupervisorBlock:
    def __init__(self, bank=None, io=None):
        self.registers = bank or RegisterBank(IntCell)
        self.io = io
        # `interrupt.main` owns the cause latch and the canonical 48-bit mask;
        # both are real cells of the shared bank, not shadow state.
        self._grp = self.registers.register("GRP")
        self._irq_mask = self.registers.register("IRQ_MASK")
        self.circuit = build_supervisor_circuit()
        self.packages = PackageNetlist(self.circuit)
        # Mode and the watch/control flags are machine state, not registry
        # cells; their saved image lives in M23 as specified by TO-8.
        self.mode = MATHEMATICAL
        self.arithmetic_stop_blocked = True
        self.panel_stop_enabled = True
        self.instruction_watch_active = False
        self.operand_watch_active = False
        self.instruction_watch_delay = 0
        self.invert_left_store = True
        self.invert_right_store = True
        self.reset_cpu()

    def _cell(self, name, index=0):
        return self.registers.register(name, index)

    @property
    def status(self):
        return self._cell("M17").value

    @status.setter
    def status(self, value):
        if type(value) is not int or value < 0 or value & ~KNOWN_MASK:
            raise ValueError(f"Unknown control flag bits in {value!r}")
        self.registers.clock({("M17", 0): value})

    @property
    def rounding_mode(self):
        """R (6 бит): арифметический режим, владелец — `cu.supervisor`."""
        return self._cell("R").value

    @rounding_mode.setter
    def rounding_mode(self, value):
        if type(value) is not int or value < 0:
            raise ValueError("R must be a non-negative integer")
        self.registers.clock({("R", 0): value & 0x3F})

    @property
    def internal_interrupts(self):
        return self._grp.value

    @property
    def irq_mask(self):
        """Canonical 48-bit mask of main interrupts (`IRQ_MASK`)."""
        return self._irq_mask.value

    @irq_mask.setter
    def irq_mask(self, value):
        self.set_irq_mask(value)

    def set_irq_mask(self, value):
        if type(value) is not int or not 0 <= value <= MASK48:
            raise ValueError("Interrupt mask must fit 48 bits")
        self._irq_mask.clock(value)

    def masked_interrupts(self):
        """Logical `GRP & IRQ_MASK` view; GRP itself is not modified.

        This is the only path where the mask is applied. `accept_internal_interrupt`,
        `enter_internal`, register reads/writes and S7 keep the raw cause latch.
        """
        return self._grp.value & self._irq_mask.value

    def clear(self):
        """Zero `IRQ_MASK`; latched `GRP` causes are intentionally preserved."""
        self._irq_mask.clock(0)

    @property
    def saved_flags(self):
        return self._cell("M23").value

    @property
    def is_supervisor(self):
        return self.mode != MATHEMATICAL

    def require_supervisor(self):
        if not self.is_supervisor:
            raise PrivilegeViolation("Register access requires supervisor mode")

    def reset_cpu(self):
        """Software bootstrap: preserve memory/RP/RZ/IO, clear supervisor state."""
        for name in ("M23", "M26", "M27", "M28", "M29", "GRP"):
            self._cell(name).clock(0)
        self.clear()
        self.status = 0x40F
        self.mode = INTERRUPT
        self.arithmetic_stop_blocked = True
        self.instruction_watch_active = False
        self.operand_watch_active = False
        self.instruction_watch_delay = 0
        self.invert_left_store = True
        self.invert_right_store = True

    def read_modifier(self, register):
        if type(register) is not int or not 0 <= register <= 31:
            raise IndexError("Modifier number must be 0..31")
        if register < 16:
            return 0 if register == 0 else self._cell(f"M{register}").value
        self.require_supervisor()
        if register == 16:
            return self._cell("C").value
        if register in (17, 28, 29):
            raise UnsupportedModifier(
                f"Special modifier {register} is write-only (TO-8 §§7.8, 7.19, 7.21)")
        if register in (23, 26, 27):
            return self._cell(f"M{register}").value
        raise UnsupportedModifier(f"Special modifier {register} is not implemented")

    def write_modifier(self, register, value):
        if type(register) is not int or not 0 <= register <= 31:
            raise IndexError("Modifier number must be 0..31")
        if type(value) is not int:
            raise TypeError("Modifier value must be an integer")
        value &= MASK15
        if register < 16:
            if register != 0:
                self.registers.clock({(f"M{register}", 0): value})
            return
        self.require_supervisor()
        if register == 16:
            self.registers.clock({("C", 0): value})
        elif register == 17:
            self.status = value & KNOWN_MASK
        elif register == 23:
            self.registers.clock({("M23", 0): value & SAVED_FLAGS_MASK})
        elif register in (26, 27):
            self.registers.clock({(f"M{register}", 0): value})
        elif register in (28, 29):
            # The comparison address retains assignment mode at its write.
            stored = value | (0x8000 if self.status & 0x001 else 0)
            self.registers.clock({(f"M{register}", 0): stored})
            if register == 28:
                self.instruction_watch_active = True
                self.instruction_watch_delay = 5
            else:
                self.operand_watch_active = True
        else:
            raise UnsupportedModifier(f"Special modifier {register} is not implemented")

    def completed_instruction(self):
        if self.instruction_watch_delay > 0:
            self.instruction_watch_delay -= 1

    def _evaluate(self, cmp_value=0, req_value=0, signal=0, saved_in=0,
                  kind=KIND_EXTERNAL, status=None, mode=None, apply_c=None,
                  right=None, arith_blocked=None):
        inputs = {}
        inputs.update(bus_inputs("cmp", 16, cmp_value & MASK16))
        inputs.update(bus_inputs("req", 16, req_value & MASK16))
        inputs.update(bus_inputs("signal", 24, signal & MASK24))
        inputs.update(bus_inputs("status", 15,
                                 self.status if status is None else status))
        inputs["arith_blocked"] = int(
            self.arithmetic_stop_blocked if arith_blocked is None else arith_blocked)
        inputs.update(bus_inputs("cur_mode", 2,
                                 self.mode if mode is None else mode))
        inputs["apply_c"] = int(
            self._cell("ApplyC").value if apply_c is None else apply_c)
        inputs["right"] = int(
            self._cell("H").value if right is None else right)
        inputs.update(bus_inputs("saved_in", 15, saved_in & MASK15))
        inputs.update(bus_inputs("kind", 2, kind))
        return self.circuit.evaluate(inputs)

    def check_instruction_access(self, request):
        if type(request) is not int or not 0 <= request <= MASK16:
            raise ValueError("Encoded request address must fit 16 bits")
        comparison = self._cell("M28").value
        outputs = self._evaluate(cmp_value=comparison, req_value=request)
        if (self.instruction_watch_active and self.instruction_watch_delay == 0
                and _bit(outputs, "eq") == 1):
            raise HardwareWatch(1 << 11, command=True)

    def check_operand_access(self, request, write):
        if type(request) is not int or not 0 <= request <= MASK16:
            raise ValueError("Encoded request address must fit 16 bits")
        if type(write) is not bool:
            raise TypeError("write must be bool")
        if request == 0:
            return
        comparison = self._cell("M29").value
        outputs = self._evaluate(cmp_value=comparison, req_value=request)
        watch_write = (self.status & 0x010) != 0
        if (self.operand_watch_active and watch_write == write
                and _bit(outputs, "eq") == 1):
            raise HardwareWatch(1 << (16 if write else 15), command=False)

    def stop_decision(self, signal):
        if type(signal) is not int or signal < 0:
            raise ValueError("Interrupt signal must be non-negative")
        outputs = self._evaluate(signal=signal)
        return {
            "arithmetic": bool(_bit(outputs, "arith")),
            "control": bool(_bit(outputs, "control")),
            "halt": bool(_bit(outputs, "halt")),
        }

    def _saved(self, kind, saved_flags=0):
        outputs = self._evaluate(saved_in=saved_flags, kind=kind)
        return bus_value(outputs, "saved", 15)

    def _enter(self, vector, mode):
        self.status = self.status | ADDRESS_CONTROL_MASK
        self.mode = mode
        return CpuTransfer(k=vector, right=False, apply_c=False)

    def latch_internal_cause(self, flags):
        if type(flags) is not int or not 0 <= flags <= MASK48:
            raise ValueError("Interrupt flags must fit 48 bits")
        self._grp.clock(self._grp.value | flags)

    def enter_extracode(self, opcode, effective_address, return_word):
        vector = extracode_vector(opcode)
        if type(effective_address) is not int or not 0 <= effective_address <= MASK15:
            raise ValueError("Effective address must fit 15 bits")
        if type(return_word) is not int or not 0 <= return_word <= MASK15:
            raise ValueError("Return word must fit 15 bits")
        saved = self._saved(KIND_EXTRACODE)
        self.registers.clock({
            ("M23", 0): saved,
            ("M26", 0): return_word & MASK15,
        })
        transfer = self._enter(vector, EXTRACODE)
        return CpuTransfer(transfer.k, transfer.right, transfer.apply_c,
                           effective_address & MASK15)

    def enter_external(self, current_k):
        if type(current_k) is not int or not 0 <= current_k <= MASK15:
            raise ValueError("Instruction address must fit 15 bits")
        self.registers.clock({
            ("M23", 0): self._saved(KIND_EXTERNAL),
            ("M27", 0): current_k & MASK15,
        })
        return self._enter(EXTERNAL_VECTOR, INTERRUPT)

    def enter_internal(self, signal, return_word, saved_flags):
        if type(return_word) is not int or not 0 <= return_word <= MASK15:
            raise ValueError("Return word must fit 15 bits")
        self.latch_internal_cause(signal)
        composed = self._saved(KIND_INTERNAL, saved_flags)
        self.registers.clock({
            ("M23", 0): composed,
            ("M27", 0): return_word & MASK15,
        })
        return self._enter(INTERNAL_VECTOR, INTERRUPT)

    def accept_internal_interrupt(self, signal, return_word, saved_flags):
        decision = self.stop_decision(signal)
        if decision["halt"]:
            raise SupervisorHalt(signal)
        return self.enter_internal(signal, return_word, saved_flags)

    def return_from_interrupt(self, instruction_register):
        self.require_supervisor()
        if type(instruction_register) is not int:
            raise TypeError("Instruction register must be an integer")
        saved = self.saved_flags
        self.status = (self.status & ~ADDRESS_CONTROL_MASK) | (
            saved & ADDRESS_CONTROL_MASK)
        self.mode = (saved >> 2) & 3
        selector = instruction_register & 7
        if selector == 2:
            k = self._cell("M26").value
        elif selector == 3:
            k = self._cell("M27").value
        else:
            k = 0
        return CpuTransfer(k=k, right=bool(saved & SAVED_RIGHT_HALF),
                           apply_c=bool(saved & 0x10))

    def read_register(self, register):
        self.require_supervisor()
        register &= 0x7F
        if register == 0x1F:
            attached = self.io.read_register(register) if self.io else 0
            return (self.internal_interrupts | attached) & MASK48
        raise UnsupportedRegister(
            f"Supervisor register {register:02X} belongs to memory/IO blocks")

    def write_register(self, register, value):
        self.require_supervisor()
        register &= 0x7F
        if type(value) is not int:
            raise TypeError("Register value must be an integer")
        value &= MASK48
        if 0x40 <= register <= 0x5F:
            self.arithmetic_stop_blocked = (register & 1) != 0
            self.invert_right_store = (register & 2) != 0
            self.invert_left_store = (register & 4) != 0
            return
        if register == 0x1F:
            self._grp.clock(self._grp.value & value)
            if self.io:
                self.io.write_register(register, value)
            return
        raise UnsupportedRegister(
            f"Supervisor register {register:02X} belongs to memory/IO blocks")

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
                       for name in ("cu.supervisor", "interrupt.main")},
            "scope": "logical supervisor block; no pinout, delays or electrical BOM",
        }

    def report(self):
        """Resource report including canonical `interrupt.main` owners."""
        return self.resources()

    def export_netlist(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(self.circuit.export(), indent=2) + "\n")
        return path

    def verify(self, samples=512):
        """Cross-check all three NAND results with independent formulas."""
        checked = 0
        rng = random.Random(0xA53C)
        requests = [0, 1, 0xFFFF, rng.getrandbits(16)]
        requests.extend(rng.getrandbits(16) for _ in range(samples))
        for request in requests:
            for match in (request, request ^ 1, (request + 1) & MASK16):
                outputs = self._evaluate(cmp_value=match, req_value=request)
                expected = int(match == request)
                if _bit(outputs, "eq") != expected:
                    raise AssertionError(f"watch equality mismatch: {match:04X}/{request:04X}")
                checked += 1
        for blocked in (False, True):
            for bit2 in (0, 1):
                for bit3 in (0, 1):
                    for arith in (0, 1, 2, 3):
                        for control in (0, 1, 2, 3):
                            signal = (arith << 21) | (control & 1) << 14 | (control & 2) << 19
                            status = (bit2 << 2) | (bit3 << 3)
                            outputs = self._evaluate(
                                signal=signal, status=status, arith_blocked=blocked)
                            if bool(_bit(outputs, "halt")) != reference_halt(
                                    signal, status, blocked):
                                raise AssertionError("stop policy mismatch")
                            checked += 1
        for kind in (KIND_EXTERNAL, KIND_EXTRACODE, KIND_INTERNAL):
            cases = [(0, 0, False, False, 0),
                     (0x40F, INTERRUPT, True, True, 0x733),
                     (0xC1F, EXTRACODE, False, True, 0x73F)]
            cases.extend((rng.getrandbits(11), rng.randrange(4),
                          bool(rng.getrandbits(1)), bool(rng.getrandbits(1)),
                          rng.getrandbits(15)) for _ in range(samples))
            for status, mode, apply_c, right, saved_flags in cases:
                status &= KNOWN_MASK
                outputs = self._evaluate(status=status, mode=mode,
                                         apply_c=apply_c, right=right,
                                         saved_in=saved_flags, kind=kind)
                actual = bus_value(outputs, "saved", 15)
                expected = reference_saved(kind, status, mode, apply_c,
                                           right, saved_flags)
                if actual != expected:
                    raise AssertionError(
                        f"saved flags mismatch kind={kind}: {actual:04o} != {expected:04o}")
                checked += 1
        return {"checked": checked, "gates": len(self.circuit.gates)}


def main():
    block = SupervisorBlock()
    report = {"resources": block.resources(),
              "verification": block.verify(samples=256)}
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
