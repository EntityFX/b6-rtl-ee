"""Logical operator panel: controls, register lamps, read/write and latches.

This block is the *logical* console/panel of the БЭСМ-6 model. It owns the
contact state of five controls (START, STOP, RESET, STEP, LOAD), an explicit
debounce counter in abstract panel ticks, an observation latch for the
canonical registers K/H/A/Y/M0..M15, and a queue of control *requests*.

Boundary (deliberately narrow):

* Registers are not duplicated. K/H/A/Y and M0..M15 are the canonical cells of
  the single :class:`register_map.RegisterBank`; the panel reads and writes that
  bank. M0 is hardwired zero and therefore read-only.
* The panel does not halt or start the CPU. START/STOP/RESET/STEP/LOAD produce
  :class:`PanelCommand` records; applying them to ``SupervisorControl``, the
  clock, S7 bootstrap or ``machine_core`` is the caller's decision. In
  particular, STOP is not an alias for ``machine.halted`` and RESET does not
  clear memory or the register bank.
* ``latch()`` copies a register snapshot into display latches. ``clear()``
  blanks those lamps only; it never clears architectural registers.
* No nanoseconds, bounce waveform, electrical contact, lamp current or scan
  matrix is modelled. ``tick()`` is one abstract panel scan; the optional
  debounce is an explicit number of those scans. Debounce of zero means the
  contact level commits immediately.

Historical button placement, lamp colours and rack wiring are not claimed.
``timing_status`` is ``"unknown"``.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from address_unit import IntCell  # noqa: E402
from register_map import RegisterBank  # noqa: E402

TIMING_STATUS = "unknown"
TIMING_UNIT = "logical panel ticks"

DEFAULT_DEBOUNCE_TICKS = 0

# Contact kinds are project choices, not a historical panel drawing.
CONTROL_KINDS = {
    "START": "button",
    "STOP": "switch",
    "RESET": "button",
    "STEP": "button",
    "LOAD": "switch",
}
CONTROLS = tuple(CONTROL_KINDS)
BUTTONS = tuple(name for name, kind in CONTROL_KINDS.items() if kind == "button")
SWITCHES = tuple(name for name, kind in CONTROL_KINDS.items() if kind == "switch")

MASK15 = (1 << 15) - 1
MASK48 = (1 << 48) - 1

PANEL_REGISTER_BITS = {
    "K": 15,
    "H": 1,
    "A": 48,
    "Y": 48,
    **{f"M{i}": 15 for i in range(16)},
}
PANEL_REGISTER_ORDER = ("K", "H", "A", "Y", *(f"M{i}" for i in range(16)))
READ_ONLY_REGISTERS = frozenset({"M0"})

PANEL_SCOPE = (
    "logical panel controls, request queue and register observation lamps; "
    "no CPU halt/START logic, S7 bootstrap, electrical contacts or lamp drive"
)

ASSUMPTIONS = (
    "The five control names and their button/switch split are project choices; "
    "no historical panel layout or contact polarity is asserted.",
    "One tick() is one abstract panel scan. It is not a clock phase, a "
    "nanosecond or a wall-clock interval.",
    "Debounce is a logical hold count in whole panel ticks. Zero means an "
    "immediate commit; N means the new contact level must survive N ticks.",
    "Momentary buttons emit a request only on the stable 0->1 press edge. "
    "Toggle switches emit a request on every stable position change.",
    "Control requests are informational outputs. The caller decides whether "
    "and when to apply START/STOP/RESET/STEP/LOAD to other blocks.",
    "K/H/A/Y/M0..M15 are canonical register-bank cells; the panel adds no "
    "shadow copy of them. M0 is hardwired zero from register_map.",
    "latch() copies a snapshot into display latches; clear() removes that "
    "snapshot and never writes the register bank.",
    "The displayed bit tuple is least-significant bit first. Visual ordering "
    "on the real lamp panel is a renderer concern.",
)

UNMODELLED = (
    "electrical contact bounce, pull-up/pull-down networks and contact wetting",
    "panel scan matrix, multiplexing, lamp drive current, brightness and "
    "persistence of vision",
    "nanoseconds, sampling phase, metastability and asynchronous input capture",
    "supervisor halt/START policy, RUN/STOP machine state and S7 bootstrap",
    "clock phase, frequency, period and CPU timing (timing_status is unknown)",
    "physical panel layout, rack/tier placement, button legends and pinout",
    "write protection, privilege checks and concurrent access by the CPU",
    "registers outside K/H/A/Y/M0..M15 (BRCh/BRS/BRZ/RZ/RP/GRP/PRP and others)",
)


class PanelError(ValueError):
    """Invalid panel input; reported explicitly rather than ignored."""


class UnknownControl(PanelError):
    pass


class ControlKindError(PanelError):
    pass


class UnknownRegister(PanelError):
    pass


class ReadOnlyRegister(PanelError):
    pass


@dataclass(frozen=True)
class PanelCommand:
    """One stable control event for the caller to route.

    ``value`` is always True for a momentary button (press edge) and is the new
    position for a toggle switch. The panel itself applies nothing.
    """

    control: str
    kind: str
    value: bool
    tick: int


@dataclass
class _Control:
    name: str
    kind: str
    contact: bool = False
    stable: bool = False
    pending: int = 0
    changes: int = 0


def _require_bool(name, value):
    if type(value) is not bool:
        raise TypeError(f"{name} must be bool")
    return value


def _require_count(name, value):
    if type(value) is not int:
        raise TypeError(f"{name} must be an integer")
    if value < 0:
        raise ValueError(f"{name} must be non-negative")
    return value


def _bits(value, width):
    """Least-significant-bit-first lamp tuple for ``width`` bits."""
    return tuple(bool(value & (1 << bit)) for bit in range(width))


class PanelBlock:
    """Deterministic logical panel sharing a canonical register bank.

    Parameters
    ----------
    bank:
        Optional :class:`register_map.RegisterBank`. Pass the machine's bank in
        an integrated model; a private bank is created only for standalone use.
    debounce_ticks:
        Whole abstract scans a new contact level must survive before it becomes
        stable. ``0`` (default) commits immediately. No electrical debounce is
        simulated.
    """

    def __init__(self, bank=None, debounce_ticks=DEFAULT_DEBOUNCE_TICKS):
        _require_count("debounce_ticks", debounce_ticks)
        self.registers = bank if bank is not None else RegisterBank(IntCell)
        self.debounce_ticks = debounce_ticks
        self.tick_count = 0
        self.commands_issued = 0
        self.latch_count = 0
        self.clear_count = 0
        self._controls = {
            name: _Control(name=name, kind=CONTROL_KINDS[name])
            for name in CONTROLS
        }
        self._commands = []
        self._display = {name: None for name in PANEL_REGISTER_ORDER}

    # ---- controls --------------------------------------------------------
    def _control(self, name):
        if type(name) is not str:
            raise TypeError("Control name must be a string")
        try:
            return self._controls[name]
        except KeyError:
            raise UnknownControl(f"Unknown panel control: {name!r}") from None

    def set_control(self, name, level):
        """Set the raw contact level of a control (debounced if configured).

        This is the low-level input used by ``press``/``release`` and by the
        switch helpers. Repeated assignment of the same level is a no-op.
        """
        control = self._control(name)
        _require_bool("level", level)
        if control.contact == level:
            control.pending = 0
            return
        control.contact = level
        control.pending = 0
        if self.debounce_ticks == 0:
            self._commit(control)

    def press(self, name):
        """Apply a contact closure / switch-on level."""
        self.set_control(name, True)

    def release(self, name):
        """Apply a contact opening / switch-off level."""
        self.set_control(name, False)

    def toggle(self, name):
        """Flip a switch control; momentary buttons reject this operation."""
        control = self._control(name)
        if control.kind != "switch":
            raise ControlKindError(
                f"{name} is a momentary button, not a toggle switch")
        self.set_control(name, not control.contact)

    def set_switch(self, name, on):
        """Set a switch position; momentary buttons reject this operation."""
        control = self._control(name)
        if control.kind != "switch":
            raise ControlKindError(
                f"{name} is a momentary button, not a toggle switch")
        _require_bool("on", on)
        self.set_control(name, on)

    def control_level(self, name):
        """Return the debounced/stable level (True = closed or on)."""
        return self._control(name).stable

    def _commit(self, control):
        if control.stable == control.contact:
            control.pending = 0
            return
        control.stable = control.contact
        control.pending = 0
        control.changes += 1
        if control.kind == "button" and not control.stable:
            # A momentary release is only a contact state, not a request.
            return
        command = PanelCommand(
            control=control.name,
            kind=control.kind,
            value=control.stable,
            tick=self.tick_count,
        )
        self._commands.append(command)
        self.commands_issued += 1

    def tick(self, scans=1):
        """Advance ``scans`` abstract panel scans and settle debounce counters.

        The return value is the new ``tick_count``. No clock phase, timer or
        wall-clock time is advanced.
        """
        _require_count("scans", scans)
        for _ in range(scans):
            self.tick_count += 1
            for control in self._controls.values():
                if control.contact == control.stable:
                    control.pending = 0
                    continue
                control.pending += 1
                if control.pending >= self.debounce_ticks:
                    self._commit(control)
        return self.tick_count

    # ---- request queue ---------------------------------------------------
    @property
    def pending_commands(self):
        return tuple(self._commands)

    def take_commands(self):
        """Return and clear the queued control requests, in event order."""
        commands = tuple(self._commands)
        self._commands.clear()
        return commands

    # ---- registers -------------------------------------------------------
    def _resolve_register(self, name, index=None):
        if type(name) is not str:
            raise TypeError("Register name must be a string")
        if name == "M":
            if type(index) is not int or isinstance(index, bool):
                raise TypeError("Register index must be an integer")
            if not 0 <= index < 16:
                raise ValueError(f"Modifier index out of range: {index}")
            return f"M{index}"
        if name not in PANEL_REGISTER_BITS:
            raise UnknownRegister(f"Register is not on this panel: {name!r}")
        if index is not None and index != 0:
            raise ValueError(f"{name} has a single element; index {index} invalid")
        return name

    def _resolve_names(self, names):
        if names is None:
            return PANEL_REGISTER_ORDER
        if isinstance(names, str):
            return (self._resolve_register(names),)
        try:
            items = tuple(names)
        except TypeError:
            raise TypeError("names must be a register name or an iterable") from None
        return tuple(self._resolve_register(name) for name in items)

    def read_register(self, name, index=None):
        """Read the live canonical bank cell (not the display latch)."""
        key = self._resolve_register(name, index)
        return self.registers.register(key).value

    def write_register(self, name, value, index=None):
        """Write a live canonical bank cell after explicit range validation.

        ``name`` is a canonical panel name. ``read_register("M", 3)`` and
        ``write_register("M", value, 3)`` address M3 by explicit index; the
        direct name ``"M3"`` is equivalent. The value is not silently masked:
        a negative, oversized or non-integer value raises. M0 is hardwired zero
        and rejects writes.
        """
        key = self._resolve_register(name, index)
        if key in READ_ONLY_REGISTERS:
            raise ReadOnlyRegister(f"{key} is hardwired zero and read-only")
        if type(value) is not int:
            raise TypeError("Register value must be an integer")
        limit = (1 << PANEL_REGISTER_BITS[key]) - 1
        if not 0 <= value <= limit:
            raise ValueError(
                f"{key} value must fit {PANEL_REGISTER_BITS[key]} bits: {value!r}")
        self.registers.clock({(key, 0): value})
        return value

    def snapshot(self):
        """Return live values of every panel register in display order."""
        return {name: self.read_register(name) for name in PANEL_REGISTER_ORDER}

    # ---- display latches and lamps --------------------------------------
    def latch(self, names=None):
        """Copy live register values into the display latches.

        With ``names=None`` every panel register is latched. Returns the newly
        latched values for the selected registers.
        """
        keys = self._resolve_names(names)
        values = {}
        for key in keys:
            value = self.registers.register(key).value
            self._display[key] = value
            values[key] = value
        self.latch_count += 1
        return values

    def clear(self, names=None):
        """Blank display latches without touching the register bank.

        With ``names=None`` every lamp row goes dark. The live register values
        remain readable through ``read_register()``.
        """
        keys = self._resolve_names(names)
        for key in keys:
            self._display[key] = None
        self.clear_count += 1

    def read_display(self, name, index=None):
        """Return a latched lamp value, or ``None`` when the row is dark."""
        key = self._resolve_register(name, index)
        return self._display[key]

    def lamps(self):
        """Return ``{register: bit tuple or None}`` for every panel register.

        Each tuple is least-significant bit first and contains exactly the
        canonical register width. ``None`` means "no snapshot / lamps off",
        which is distinct from a genuine zero.
        """
        return {
            name: (None if self._display[name] is None
                   else _bits(self._display[name], PANEL_REGISTER_BITS[name]))
            for name in PANEL_REGISTER_ORDER
        }

    def lamp_count(self):
        """Number of currently lit lamps in the display latches."""
        return sum(
            sum(bits) for bits in self.lamps().values() if bits is not None)

    # ---- state and report ------------------------------------------------
    def reset_panel(self):
        """Reset the panel only: controls, queue, debounce and display latches.

        Canonical registers, memory, clock counters and supervisor state are
        deliberately untouched. This is not the RESET button command.
        """
        for control in self._controls.values():
            control.contact = False
            control.stable = False
            control.pending = 0
            control.changes = 0
        self._commands.clear()
        self.tick_count = 0
        self.commands_issued = 0
        self.latch_count = 0
        self.clear_count = 0
        self._display = {name: None for name in PANEL_REGISTER_ORDER}

    def controls_report(self):
        return {
            name: {
                "kind": control.kind,
                "contact": control.contact,
                "active": control.stable,
                "changes": control.changes,
                "pending_ticks": control.pending,
            }
            for name, control in self._controls.items()
        }

    def report(self):
        """Deterministic snapshot: state, buttons, lamps, assumptions, gaps."""
        latched = [name for name in PANEL_REGISTER_ORDER
                   if self._display[name] is not None]
        lamps = self.lamps()
        return {
            "block": "PANEL",
            "scope": PANEL_SCOPE,
            "timing_status": TIMING_STATUS,
            "timing_unit": TIMING_UNIT,
            "state": {
                "tick": self.tick_count,
                "debounce_ticks": self.debounce_ticks,
                "commands_issued": self.commands_issued,
                "pending_commands": len(self._commands),
                "latch_count": self.latch_count,
                "clear_count": self.clear_count,
                "controls": {name: control.stable
                             for name, control in self._controls.items()},
                "contact_levels": {name: control.contact
                                   for name, control in self._controls.items()},
                "display_latched": latched,
                "display_dark": [name for name in PANEL_REGISTER_ORDER
                                 if name not in latched],
                "register_widths": dict(PANEL_REGISTER_BITS),
            },
            "buttons": self.controls_report(),
            "lamps": {
                name: {
                    "width": PANEL_REGISTER_BITS[name],
                    "latched": self._display[name] is not None,
                    "value": self._display[name],
                    "bits": lamps[name],
                }
                for name in PANEL_REGISTER_ORDER
            },
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
        }


__all__ = (
    "ASSUMPTIONS", "BUTTONS", "CONTROL_KINDS", "CONTROLS",
    "DEFAULT_DEBOUNCE_TICKS", "PANEL_REGISTER_BITS", "PANEL_REGISTER_ORDER",
    "TIMING_STATUS", "TIMING_UNIT", "UNMODELLED",
    "ControlKindError", "PanelBlock", "PanelCommand", "PanelError",
    "ReadOnlyRegister", "SWITCHES", "UnknownControl", "UnknownRegister",
)
