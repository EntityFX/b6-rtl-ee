"""Sequential contracts for the future chip-level machine (S4).

These are behavioural timing models, not verified K155TM2/K584VM1 twins.
Every unknown datasheet value remains None. A setup/hold violation yields X and
a diagnostic; it is never silently converted to a stable bit.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import product
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from netlist import Circuit, Logic, and2, logic, mux2, not1  # noqa: E402


@dataclass(frozen=True)
class DffTiming:
    clk_to_q_ns: float | None = None
    setup_ns: float | None = None
    hold_ns: float | None = None
    async_to_q_ns: float | None = None
    initial: Logic = Logic.X


@dataclass
class DffResult:
    q: Logic
    violations: tuple[str, ...] = ()
    due_ns: float | None = None


class TimedDff:
    def __init__(self, timing=None):
        self.timing = timing or DffTiming()
        self.q = self.timing.initial
        self.d = Logic.X
        self.last_data_change = None
        self.last_clock = None
        self.last_async = None
        self.violations = []

    def set_data(self, value, at_ns):
        if at_ns < 0:
            raise ValueError("Negative time")
        self.d = logic(value)
        self.last_data_change = at_ns
        if self._hold_violation(at_ns):
            self.q = Logic.X
            self.violations.append("hold")

    def _setup_violation(self, at_ns):
        if self.timing.setup_ns is None or self.last_data_change is None:
            return None
        if at_ns - self.last_data_change < self.timing.setup_ns:
            return "setup"
        return None

    def _hold_violation(self, at_ns):
        if self.timing.hold_ns is None or self.last_clock is None:
            return None
        if at_ns - self.last_clock < self.timing.hold_ns:
            return "hold"
        return None

    def edge(self, at_ns, d=None):
        if at_ns < 0:
            raise ValueError("Negative time")
        if d is not None:
            # Data applied on the edge itself is too late when setup is known.
            self.set_data(d, at_ns)
        violation = self._setup_violation(at_ns)
        self.last_clock = at_ns
        if violation:
            self.q = Logic.X
            return DffResult(self.q, (violation,), at_ns)
        self.q = self.d
        return DffResult(self.q, (), at_ns)

    def async_force(self, set_low, clear_low, at_ns):
        if at_ns < 0:
            raise ValueError("Negative time")
        if set_low and clear_low:
            self.q = Logic.X
            return DffResult(self.q, ("async-conflict",), at_ns)
        if set_low:
            self.q = Logic.ONE
        elif clear_low:
            self.q = Logic.ZERO
        self.last_async = at_ns
        return DffResult(self.q, (), at_ns)

    def value(self):
        return self.q


class TimedRegister:
    """N DFFs sharing a clock, with explicit load/hold/clear."""

    def __init__(self, width, timing=None):
        if type(width) is not int or width < 1:
            raise ValueError("Register width must be positive")
        self.width = width
        self.cells = [TimedDff(timing) for _ in range(width)]
        self.initialized = False

    def set_data(self, value, at_ns):
        if type(value) is not int or not 0 <= value < (1 << self.width):
            raise ValueError("Value does not fit register")
        for index, cell in enumerate(self.cells):
            cell.set_data((value >> index) & 1, at_ns)

    def clear(self, at_ns):
        for cell in self.cells:
            cell.async_force(False, True, at_ns)
        self.initialized = True

    def clock(self, at_ns, load=True, clear=False):
        if clear:
            self.clear(at_ns)
            return self.value(), ()
        if not load:
            return self.value(), ()
        violations = []
        for cell in self.cells:
            result = cell.edge(at_ns)
            if result.violations:
                violations.extend(result.violations)
        self.initialized = True
        return self.value(), tuple(violations)

    def value(self):
        if any(cell.q is Logic.X for cell in self.cells):
            return None
        result = 0
        for index, cell in enumerate(self.cells):
            if cell.q is Logic.ONE:
                result |= 1 << index
        return result


def _resolve_level(level):
    """Open 0/1 domains used by the independent four-state reference."""
    if level is Logic.ZERO:
        return (0,)
    if level is Logic.ONE:
        return (1,)
    # X and Z are both "no known value"; enumerate both resolutions.
    return (0, 1)


def register_next_reference(d, load, clear, q):
    """Specification-level next-state, independent of the NAND structure.

    ``d``/``q`` are tuples of four-state levels; ``load``/``clear`` are levels.
    X/Z inputs are resolved through every possible 0/1 assignment, and an
    output bit stays definite only when all resolutions agree. This mirrors the
    documented gate semantics without reusing the circuit under test.
    """
    width = len(d)
    if len(q) != width:
        raise ValueError("d and q must have equal width")
    domains = [_resolve_level(level) for level in (*d, load, clear, *q)]
    possible = [set() for _ in range(width)]
    for combo in product(*domains):
        data = combo[:width]
        load_value = combo[width]
        clear_value = combo[width + 1]
        held = combo[width + 2:]
        for index in range(width):
            if clear_value:
                possible[index].add(0)
            elif load_value:
                possible[index].add(data[index])
            else:
                possible[index].add(held[index])
    result = []
    for values in possible:
        if values == {0}:
            result.append(Logic.ZERO)
        elif values == {1}:
            result.append(Logic.ONE)
        else:
            result.append(Logic.X)
    return tuple(result)


def build_register_circuit(width=6):
    """Explicit NAND next-state network for one load/hold/clear register.

    Ports: ``d{width}``, ``load``, ``clear`` and the explicit feedback bus
    ``q{width}``; output ``next{width}``. The network is acyclic because the
    old state enters as an input rather than as a gate feedback path.

        clear=1                  -> next = 0
        clear=0, load=1          -> next = d
        clear=0, load=0          -> next = q   (hold)

    Built from ``mux2``/``and2``/``not1``: the load mux selects ``d`` or the
    old ``q``, and the final AND with ``clear_bar`` forces zero, so ``clear``
    has priority over ``load``.
    """
    if type(width) is not int or width < 1:
        raise ValueError("Register width must be positive")
    circuit = Circuit(f"register{width}-next")
    data = circuit.input_bus("d", width)
    load = circuit.input("load")
    clear = circuit.input("clear")
    held = circuit.input_bus("q", width)
    clear_bar = not1(circuit, clear)
    select_bar = not1(circuit, load)
    next_bits = []
    for index in range(width):
        data_or_hold = mux2(circuit, load, held[index], data[index],
                            select_bar=select_bar)
        next_bits.append(and2(circuit, data_or_hold, clear_bar))
    circuit.output_bus("next", next_bits)
    return circuit


class GateRegister:
    """A register whose next state is computed by an explicit NAND network.

    The ``TimedRegister`` cells stay the only storage: the network reads their
    old ``q`` levels, the edge then captures the computed ``next`` levels.
    No timing is fabricated. With the default ``DffTiming()`` the setup/hold
    fields remain ``None`` and an uninitialised cell remains ``X``. When a
    caller supplies real timing, violations reported by the cells (for example
    a setup violation after an explicit ``register.set_data``) are passed on.
    """

    def __init__(self, width=6, timing=None):
        if type(width) is not int or width < 1:
            raise ValueError("Register width must be positive")
        self.width = width
        self.register = TimedRegister(width, timing)
        self.circuit = build_register_circuit(width)

    @property
    def cells(self):
        return self.register.cells

    @property
    def packages(self):
        return self.resources()["quad_nand_packages"]

    def resources(self):
        return self.circuit.resources()

    def value(self):
        return self.register.value()

    def set_data(self, value, at_ns):
        self.register.set_data(value, at_ns)

    def clear(self, at_ns):
        self.register.clear(at_ns)

    def _data_levels(self, d):
        if d is None:
            return (Logic.X,) * self.width
        if type(d) is not int or not 0 <= d < (1 << self.width):
            raise ValueError("Value does not fit register")
        return tuple(logic((d >> index) & 1) for index in range(self.width))

    def clock(self, at_ns, d, load=True, clear=False):
        """Evaluate ``next`` on the old cells, then clock it into the cells.

        ``clear`` and ``load`` are next-state inputs, so clear is synchronous
        here and wins over load. ``d=None`` presents an unknown bus. The
        computed levels are written to the DFF D inputs and the same cells are
        then clocked; the combinational inputs all read the pre-edge state.
        """
        if at_ns < 0:
            raise ValueError("Negative time")
        data = self._data_levels(d)
        load_level = Logic.X if load is None else logic(load)
        clear_level = Logic.X if clear is None else logic(clear)
        inputs = {f"d{index}": level for index, level in enumerate(data)}
        inputs["load"] = load_level
        inputs["clear"] = clear_level
        for index, cell in enumerate(self.cells):
            inputs[f"q{index}"] = cell.q
        outputs = self.circuit.evaluate(inputs)
        for index, cell in enumerate(self.cells):
            cell.d = outputs[f"next{index}"]
        violations = []
        for cell in self.cells:
            result = cell.edge(at_ns)
            if result.violations:
                violations.extend(result.violations)
        self.register.initialized = True
        return self.register.value(), tuple(violations)

    def verify(self):
        """Exhaustive small-width, boundary, four-state and timing cross-check."""
        width = self.width
        resources = self.resources()
        expected_gates = 2 + 5 * width
        if resources["nand_gates"] != expected_gates:
            raise AssertionError(
                f"unexpected gate count {resources['nand_gates']} != {expected_gates}")
        if resources["max_logic_depth"] != 5:
            raise AssertionError(
                f"unexpected logic depth {resources['max_logic_depth']} != 5")

        combinational = 0
        small_widths = {1, 2, 3}
        if width <= 4:
            small_widths.add(width)
        for circuit_width in sorted(small_widths):
            circuit = self.circuit if circuit_width == width else build_register_circuit(circuit_width)
            for load in (0, 1):
                for clear in (0, 1):
                    for data_value in range(1 << circuit_width):
                        for held_value in range(1 << circuit_width):
                            inputs = {f"d{i}": (data_value >> i) & 1
                                      for i in range(circuit_width)}
                            inputs["load"] = load
                            inputs["clear"] = clear
                            inputs.update({f"q{i}": (held_value >> i) & 1
                                           for i in range(circuit_width)})
                            outputs = circuit.evaluate(inputs)
                            for index in range(circuit_width):
                                if clear:
                                    expected = 0
                                elif load:
                                    expected = (data_value >> index) & 1
                                else:
                                    expected = (held_value >> index) & 1
                                if outputs[f"next{index}"] is not logic(expected):
                                    raise AssertionError(
                                        f"next{index} mismatch: width={circuit_width} "
                                        f"load={load} clear={clear} "
                                        f"d={data_value} q={held_value}")
                            combinational += 1

        # Boundaries of the actual width: all-zero/all-one/mixed d and q.
        mask = (1 << width) - 1
        edge_values = sorted({0, 1, mask, mask >> 1, (mask >> 1) + 1,
                              min(0b101010, mask)})
        for load in (0, 1):
            for clear in (0, 1):
                for data_value in edge_values:
                    for held_value in edge_values:
                        inputs = {f"d{i}": (data_value >> i) & 1 for i in range(width)}
                        inputs["load"] = load
                        inputs["clear"] = clear
                        inputs.update({f"q{i}": (held_value >> i) & 1
                                       for i in range(width)})
                        outputs = self.circuit.evaluate(inputs)
                        for index in range(width):
                            if clear:
                                expected = 0
                            elif load:
                                expected = (data_value >> index) & 1
                            else:
                                expected = (held_value >> index) & 1
                            if outputs[f"next{index}"] is not logic(expected):
                                raise AssertionError(
                                    f"boundary next{index} mismatch: load={load} "
                                    f"clear={clear} d={data_value} q={held_value}")
                        combinational += 1

        # All four-state combinations for one- and two-bit buses (X and Z).
        # A NAND mux is deliberately conservative when its select is X: it may
        # return X even where both data branches agree. The contract checked
        # here is soundness: the network may be pessimistic, but it must never
        # emit a definite level that the specification reference rejects.
        levels = (Logic.ZERO, Logic.ONE, Logic.X, Logic.Z)
        four_state = 0
        conservative = 0
        for circuit_width in (1, 2):
            circuit = build_register_circuit(circuit_width)
            for combo in product(levels, repeat=2 * circuit_width + 2):
                data = combo[:circuit_width]
                load_level = combo[circuit_width]
                clear_level = combo[circuit_width + 1]
                held = combo[circuit_width + 2:]
                inputs = {f"d{i}": level for i, level in enumerate(data)}
                inputs["load"] = load_level
                inputs["clear"] = clear_level
                inputs.update({f"q{i}": level for i, level in enumerate(held)})
                outputs = circuit.evaluate(inputs)
                expected = register_next_reference(data, load_level, clear_level, held)
                for index in range(circuit_width):
                    actual = outputs[f"next{index}"]
                    if actual in (Logic.ZERO, Logic.ONE):
                        if actual is not expected[index]:
                            raise AssertionError(
                                f"four-state next{index} is definitely wrong: "
                                f"width={circuit_width} d={data} load={load_level} "
                                f"clear={clear_level} q={held}")
                    elif expected[index] is not Logic.X:
                        conservative += 1
                four_state += 1

        # X/None observation through the register itself.
        probe = GateRegister(min(width, 3))
        if probe.value() is not None:
            raise AssertionError("uninitialised register must read None")
        if probe.clock(0, 0, load=False) != (None, ()):
            raise AssertionError("hold of an X cell must stay unknown")
        if probe.clock(1, 0, clear=True) != (0, ()):
            raise AssertionError("clear must force zero from X")
        data_value = 0b101 & ((1 << probe.width) - 1)
        if probe.clock(2, data_value, load=True) != (data_value, ()):
            raise AssertionError("load after clear failed")
        if probe.clock(3, None, load=True) != (None, ()):
            raise AssertionError("d=None must load an unknown bus")
        if probe.clock(4, 0, load=False) != (None, ()):
            raise AssertionError("hold of an unknown bus must stay unknown")

        # Timing cross-check against TimedRegister on identical cell timing.
        timing = DffTiming(setup_ns=2, hold_ns=1)
        timing_width = min(width, 4)
        timing_mask = (1 << timing_width) - 1
        first = 0b0101 & timing_mask
        second = 0b1010 & timing_mask
        gate_register = GateRegister(timing_width, timing)
        timed_register = TimedRegister(timing_width, timing)
        gate_register.register.set_data(first, 0)
        timed_register.set_data(first, 0)
        if gate_register.clock(10, first, load=True) != timed_register.clock(10, load=True):
            raise AssertionError("timed load diverges from TimedRegister")
        if gate_register.clock(20, second, load=False) != timed_register.clock(20, load=False):
            raise AssertionError("timed hold diverges from TimedRegister")
        gate_register.register.set_data(second, 30)
        timed_register.set_data(second, 30)
        if gate_register.clock(40, second, load=True) != timed_register.clock(40, load=True):
            raise AssertionError("timed second load diverges from TimedRegister")
        gate_clear = gate_register.clock(50, 0, clear=True)
        timed_clear = timed_register.clock(50, clear=True)
        if gate_clear[0] != timed_clear[0] or gate_clear[0] != 0:
            raise AssertionError("timed clear diverges from TimedRegister")
        violation_register = GateRegister(1, timing)
        violation_reference = TimedRegister(1, timing)
        violation_register.register.set_data(1, 10)
        violation_reference.set_data(1, 10)
        actual = violation_register.clock(11, 1, load=True)
        expected = violation_reference.clock(11, load=True)
        if actual != expected or actual[1] != ("setup",):
            raise AssertionError(f"setup violation mismatch: {actual} != {expected}")

        return {
            "width": width,
            "nand_gates": resources["nand_gates"],
            "quad_nand_packages": resources["quad_nand_packages"],
            "unused_nand_sections": resources["unused_nand_sections"],
            "max_logic_depth": resources["max_logic_depth"],
            "load_clear_combinations": 4,
            "combinational_vectors": combinational,
            "four_state_vectors": four_state,
            "four_state_conservative_outputs": conservative,
            "x_none_correspondence": True,
            "clear_beats_load": True,
            "hold_via_q_feedback": True,
            "timing_cross_checked": True,
            "timing": "zero-delay-topological",
            "verified": True,
        }


class ArithmeticCommandBuffer:
    """БАК: four 17-bit command registers, ring receive/issue."""

    def __init__(self, capacity=4, bits=17):
        if capacity < 1 or bits < 1:
            raise ValueError("Invalid BAK geometry")
        self.capacity = capacity
        self.mask = (1 << bits) - 1
        self.slots = [None] * capacity
        self.receive = 0
        self.issue = 0
        self.count = 0

    def try_receive(self, command):
        if type(command) is not int or command < 0 or command & ~self.mask:
            raise ValueError("Arithmetic command must fit 17 bits")
        if self.count == self.capacity:
            return False
        self.slots[self.receive] = command
        self.receive = (self.receive + 1) % self.capacity
        self.count += 1
        return True

    def peek(self):
        return None if not self.count else self.slots[self.issue]

    def accept_operand(self, permission, operand_ready):
        if not permission or not operand_ready or not self.count:
            return None
        command = self.slots[self.issue]
        self.slots[self.issue] = None
        self.issue = (self.issue + 1) % self.capacity
        self.count -= 1
        return command

    def clear(self):
        self.slots = [None] * self.capacity
        self.receive = self.issue = self.count = 0


class ArithmeticPipeline:
    """Logical RPK/PVR/SPOP/IZOP contract; not a hardware timing model."""

    def __init__(self, commands=None):
        self.commands = commands or ArithmeticCommandBuffer()
        self.permission = False
        self.prepared = None
        self.active = None
        self.violations = []

    def grant_permission(self):
        self.permission = True

    def try_accept_operand(self, operand_ready):
        if not self.permission or not operand_ready or self.prepared is not None:
            return False
        command = self.commands.accept_operand(True, True)
        if command is None:
            return False
        self.prepared = command
        self.permission = False
        return True

    def try_start(self):
        if self.active is not None or self.prepared is None:
            return False
        self.active = self.prepared
        self.prepared = None
        return True

    def complete(self):
        if self.active is None:
            raise RuntimeError("IZOP without an active arithmetic operation")
        command = self.active
        self.active = None
        return command

    def clear(self):
        self.commands.clear()
        self.permission = False
        self.prepared = None
        self.active = None
