"""Gate-level digital twins of the canonical BESM-6 registers.

Each :class:`RegisterTwin` owns exactly one :class:`sequential.GateRegister`.
That object is the single storage owner: it keeps the ``TimedRegister`` DFF
cells and the NAND next-state network produced by
:func:`sequential.build_register_circuit`. A twin never caches a second value:
``value()`` always reads the DFF cells, and ``clock()`` always evaluates the
same network against those cells.

Unknown levels are honest. ``None``/``X`` data stays unknown through the
network and is never rewritten as zero; only an explicit clear forces zero.

:func:`build_from_registers` returns one twin per canonical register listed in
:mod:`register_map`. The three 50-bit buffers (BRCH, BRS, BRZ) are materialised
on first access and are explicitly listed as deferred by ``report()``, not
silently omitted.

The model is functional and zero-delay. It makes no claim about physical
pinout, datasheet setup/hold values or electrical properties.
"""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from register_map import REGISTERS  # noqa: E402
from sequential import GateRegister, TimedRegister  # noqa: E402


UNMODELLED = (
    "gate and wire propagation delays",
    "datasheet clock-to-output, setup and hold values",
    "physical pinout and package pin assignment",
    "fan-out limits, output loads, power, routing and unused-section tie-offs",
    "analogue levels and electrical qualification",
)


class RegisterTwin:
    """One canonical register backed by its real gate-level next-state network.

    ``width`` is validated like :class:`GateRegister`; the cells keep
    ``setup_ns``/``hold_ns`` as ``None``, so no timing is invented.
    """

    def __init__(self, width, name=""):
        if type(width) is not int or width < 1:
            raise ValueError("Register width must be positive")
        if not isinstance(name, str):
            raise ValueError("Register name must be a string")
        self.name = name
        # The only storage owner. GateRegister builds one circuit via
        # build_register_circuit(width) and owns the TimedRegister cells.
        self.gate = GateRegister(width)

    @property
    def width(self):
        return self.gate.width

    @property
    def register(self):
        return self.gate.register

    @property
    def cells(self):
        return self.gate.cells

    @property
    def circuit(self):
        return self.gate.circuit

    @property
    def packages(self):
        return self.gate.packages

    def resources(self):
        return self.gate.resources()

    def set_data(self, value, at_ns):
        """Present an integer on the D inputs; ``None``/X is rejected here.

        Use ``clock(..., d=None)`` to present an unknown bus. Silently turning
        ``None`` into zero would hide an undefined level, so this method only
        accepts values that fit the register.
        """
        self.gate.set_data(value, at_ns)

    def clock(self, at_ns, d=None, load=True, clear=False):
        """Clock the NAND-computed next state.

        Returns ``(value, violations)``. ``d=None`` presents an unknown bus;
        ``clear=True`` is synchronous, wins over load, and forces zero even
        when the data bus is unknown. Without a clear, unknown cells or
        unknown data remain unknown (``value()`` is ``None``).
        """
        return self.gate.clock(at_ns, d, load=load, clear=clear)

    def value(self):
        """Read the DFF cells directly; ``None`` means an unknown/high-Z bit."""
        return self.gate.value()

    def clear(self, at_ns=0):
        """Asynchronous clear of all cells; returns the resulting value (0)."""
        self.gate.clear(at_ns)
        return self.value()

    def report(self):
        """Describe the twin without inventing pinout or datasheet timing."""
        resources = self.resources()
        known = self.value()
        return {
            "name": self.name,
            "width": self.width,
            "value": known,
            "defined": known is not None,
            "nand_gates": resources["nand_gates"],
            "quad_nand_packages": resources["quad_nand_packages"],
            "unused_nand_sections": resources["unused_nand_sections"],
            "max_logic_depth": resources["max_logic_depth"],
            "storage": "TimedRegister DFF cells (single owner)",
            "next_state": "build_register_circuit NAND network",
            "model": "zero-delay-topological",
            "unmodelled": list(UNMODELLED),
        }

    def __repr__(self):
        label = self.name or "?"
        return f"RegisterTwin({label!r}, width={self.width})"


# Canonical registers that are cheap enough to materialise eagerly.
# A/Y, C/M16 (alias), R, M1..M15, RK etc. follow register_map widths.
CORE_REGISTER_NAMES = (
    "A", "Y", "K", "H", "C", "ApplyC", "R",
    *(f"M{index}" for index in range(1, 16)),
    "RK", "RR", "PR",
    "GRP", "IRQ_MASK", "PRP", "PRP_MASK", "UCOMMAND",
    "BAK", "BAS", "BAZ",
)

# 50-bit buffers: built on first access, but always visible in report().
DEFERRED_REGISTER_NAMES = ("BRCH", "BRS", "BRZ")


class RegisterTwinBank:
    """Named twins with aliases and explicit lazy construction of 50-bit parts."""

    def __init__(self, specs, eager, deferred):
        self._specs = {
            name: (bits, tuple(aliases))
            for name, (bits, aliases) in specs.items()
        }
        self._order = tuple(eager) + tuple(deferred)
        self._deferred = tuple(deferred)
        self._canonical = {}
        for name, (_, aliases) in self._specs.items():
            self._canonical[name] = name
            for alias in aliases:
                self._canonical[alias] = name
        for name in self._order:
            if name not in self._specs:
                raise ValueError(f"Unknown register in bank: {name!r}")
        self._built = {}
        for name in eager:
            self.build(name)

    def canonical(self, name):
        """Resolve a canonical name or a register_map alias."""
        try:
            return self._canonical[name]
        except (KeyError, TypeError):
            raise KeyError(f"Unknown register twin: {name!r}") from None

    def __contains__(self, name):
        try:
            self.canonical(name)
        except KeyError:
            return False
        return True

    def __len__(self):
        return len(self._order)

    def __iter__(self):
        return iter(self._order)

    def __getitem__(self, name):
        return self.build(name)

    def width(self, name):
        canonical = self.canonical(name)
        return self._specs[canonical][0]

    def is_built(self, name):
        return self.canonical(name) in self._built

    def build(self, name):
        """Return the twin, constructing it on demand for deferred registers."""
        canonical = self.canonical(name)
        twin = self._built.get(canonical)
        if twin is None:
            bits = self._specs[canonical][0]
            twin = RegisterTwin(bits, name=canonical)
            self._built[canonical] = twin
        return twin

    def build_all(self):
        """Materialise every deferred twin; returns ``self`` for chaining."""
        for name in self._order:
            self.build(name)
        return self

    @property
    def names(self):
        return self._order

    @property
    def built_names(self):
        return tuple(name for name in self._order if name in self._built)

    @property
    def deferred_names(self):
        """Deferred registers that have not been materialised yet."""
        return tuple(name for name in self._order if name not in self._built)

    @property
    def lazy_candidates(self):
        return self._deferred

    def values(self):
        """Snapshot of materialised twins; unknown values stay ``None``."""
        return {name: twin.value() for name, twin in self._built.items()}

    def report(self):
        values = self.values()
        nand_gates = sum(
            twin.resources()["nand_gates"] for twin in self._built.values()
        )
        return {
            "kind": "register-twin-bank",
            "canonical_count": len(self._order),
            "eager_names": [name for name in self._order
                            if name not in self._deferred],
            "built_names": list(self.built_names),
            "deferred_names": list(self.deferred_names),
            "lazy_candidates": list(self._deferred),
            "widths": {name: self._specs[name][0] for name in self._order},
            "aliases": {alias: canonical
                        for alias, canonical in self._canonical.items()
                        if alias != canonical},
            "values": values,
            "nand_gates_built": nand_gates,
            "complete": not self.deferred_names,
            "lazy_policy": (
                "50-bit buffers are built on first access and stay listed as "
                "deferred until then; they are not hidden"
            ),
            "unmodelled": list(UNMODELLED),
        }

    def __repr__(self):
        return (f"RegisterTwinBank(built={len(self._built)}, "
                f"deferred={len(self.deferred_names)}, total={len(self)})")


def build_from_registers():
    """Build the canonical twin set from :mod:`register_map`.

    Aliases from the map are accepted by lookup (for example ``M16`` -> ``C``).
    A and Y, RR and PR, GRP and IRQ_MASK, PRP and PRP_MASK, BAS and BAZ remain
    distinct twins because they are distinct storage in the map. M0 is wiring
    and is deliberately absent.
    """
    by_id = {spec.id: spec for spec in REGISTERS}
    specs = {}
    for name in (*CORE_REGISTER_NAMES, *DEFERRED_REGISTER_NAMES):
        try:
            spec = by_id[name]
        except KeyError:
            raise KeyError(
                f"Canonical register missing from register_map: {name}") from None
        specs[name] = (spec.bits, spec.aliases)
    return RegisterTwinBank(specs, CORE_REGISTER_NAMES,
                            DEFERRED_REGISTER_NAMES)


def _patterns(width):
    mask = (1 << width) - 1
    middle = mask >> 1
    alternating = 0
    for index in range(width):
        if index % 2:
            alternating |= 1 << index
    return tuple(dict.fromkeys((0, 1, mask, middle, middle + 1,
                                alternating & mask)))


def _accepts(call):
    try:
        call()
    except (ValueError, TypeError):
        return False
    return True


def _verify_width(width):
    checks = 0

    def check(condition, message):
        nonlocal checks
        if not condition:
            raise AssertionError(f"verify width={width}: {message}")
        checks += 1

    twin = RegisterTwin(width, name=f"verify{width}")

    # Ownership: one circuit, one TimedRegister, cells are the only storage.
    check(isinstance(twin.gate, GateRegister), "twin owns a GateRegister")
    check(isinstance(twin.register, TimedRegister),
          "twin exposes the TimedRegister")
    check(twin.register is twin.gate.register, "no second register shadow")
    check(twin.cells is twin.register.cells, "cells are the only storage")
    check(twin.circuit is twin.gate.circuit, "exactly one next-state circuit")
    check(twin.circuit.name == f"register{width}-next",
          "circuit comes from build_register_circuit")
    resources = twin.resources()
    check(resources["nand_gates"] == 2 + 5 * width,
          f"unexpected NAND count {resources['nand_gates']}")
    check(resources["max_logic_depth"] == 5,
          f"unexpected depth {resources['max_logic_depth']}")
    check(all(cell.timing.setup_ns is None and cell.timing.hold_ns is None
              for cell in twin.cells), "no timing values were invented")

    # Unknown state is None, never 0.
    check(twin.value() is None, "uninitialised register must read None")
    check(twin.report()["value"] is None, "report must preserve unknown state")
    check(twin.clock(0, load=False) == (None, ()),
          "hold of an unknown cell must stay unknown")

    # Clear recovers zero from X, both synchronously and via clear().
    check(twin.clock(1, None, load=True, clear=True) == (0, ()),
          "clear must force zero over unknown data")
    check(twin.clear(2) == 0, "clear() must force zero")
    check(twin.clock(3, load=False)[0] == 0, "hold after clear must stay zero")

    mask = (1 << width) - 1
    patterns = _patterns(width)
    time = 10
    for value in patterns:
        check(twin.clock(time, value) == (value, ()),
              f"load {value} failed")
        time += 1
        check(twin.clock(time, value ^ mask, load=False) == (value, ()),
              f"hold after load {value} failed")
        time += 1
    check(twin.clock(time, mask, load=True, clear=True) == (0, ()),
          "clear must beat load")
    time += 1
    check(twin.clock(time, patterns[-1]) == (patterns[-1], ()),
          "load after clear failed")
    time += 1

    # X through the network and the cells.
    check(twin.clock(time, None, load=True) == (None, ()),
          "d=None must load an unknown bus, not zero")
    check(twin.clock(time + 1, mask, load=False) == (None, ()),
          "hold of an unknown bus must stay unknown")
    check(twin.report()["defined"] is False,
          "report must mark unknown data as undefined")
    check(twin.clock(time + 2, None, load=True, clear=True) == (0, ()),
          "clear must still win over an unknown bus")
    check(twin.clock(time + 3, 1) == (1, ()), "reload after unknown clear")

    # Bounds and validation.
    boundary_values = (-1, 1 << width, True, 1.0, "1")
    for bad in boundary_values:
        check(not _accepts(lambda bad=bad: twin.set_data(bad, 0)),
              f"set_data accepted {bad!r}")
        check(not _accepts(lambda bad=bad: twin.clock(0, bad)),
              f"clock accepted {bad!r}")
    # None is not a number: set_data must reject it, clock must keep it as X.
    check(not _accepts(lambda: twin.set_data(None, 0)),
          "set_data must reject None instead of writing zero")
    check(not _accepts(lambda: twin.clock(-1, 0)), "negative clock time")
    check(not _accepts(lambda: twin.clear(-1)), "negative clear time")
    check(not _accepts(lambda: RegisterTwin(0)), "zero width")
    check(not _accepts(lambda: RegisterTwin(-1)), "negative width")
    check(not _accepts(lambda: RegisterTwin(True)), "bool width")
    check(not _accepts(lambda: RegisterTwin(2, name=3)), "non-string name")

    # Cross-check against the independent TimedRegister behaviour.
    first = patterns[1]
    second = mask ^ first
    gate = RegisterTwin(width, name=f"timed{width}")
    reference = TimedRegister(width)
    gate.set_data(first, 0)
    reference.set_data(first, 0)
    check(gate.clock(10, first) == reference.clock(10),
          "timed load parity")
    check(gate.clock(20, second, load=False)
          == reference.clock(20, load=False),
          "timed hold parity")
    gate.set_data(second, 30)
    reference.set_data(second, 30)
    check(gate.clock(40, second) == reference.clock(40),
          "timed second load parity")
    gate_clear = gate.clock(50, 0, clear=True)
    reference_clear = reference.clock(50, clear=True)
    check(gate_clear == reference_clear and gate_clear[0] == 0,
          "timed clear parity")

    return {
        "width": width,
        "nand_gates": resources["nand_gates"],
        "quad_nand_packages": resources["quad_nand_packages"],
        "unused_nand_sections": resources["unused_nand_sections"],
        "max_logic_depth": resources["max_logic_depth"],
        "single_owner": True,
        "load_hold_clear": True,
        "clear_beats_load": True,
        "x_none": True,
        "boundaries": True,
        "timed_cross_check": True,
        "checks": checks,
        "verified": True,
    }


def verify(widths=(1, 6, 15, 24, 48)):
    """Cross-check the twin for every requested width.

    For each width this covers load/hold/clear, clear priority, unknown
    ``d=None``/X propagation, numeric boundaries, ownership and a timed
    comparison with :class:`TimedRegister`. No pinout or datasheet values are
    produced; the timed comparison is a behavioural equivalence check.
    """
    if not isinstance(widths, (tuple, list)) or not widths:
        raise ValueError("widths must be a non-empty tuple or list")
    results = {}
    checks = 0
    for width in widths:
        if type(width) is not int or width < 1:
            raise ValueError("Register width must be positive")
        entry = _verify_width(width)
        results[width] = entry
        checks += entry["checks"]
    return {
        "verified": all(entry["verified"] for entry in results.values()),
        "widths": results,
        "nand_gates_by_width": {width: entry["nand_gates"]
                                for width, entry in results.items()},
        "checks": checks,
        "model": "zero-delay-topological",
        "unmodelled": list(UNMODELLED),
    }
