"""Explicit hardware-extracode dispatch table.

This module is a scaffold for the future hardware path.  It deliberately does
*not* call, import or fall back to :class:`block_io.BlockIo`: the hosted block
I/O is a separate functional boundary.  An extracode is dispatched only when a
hardware callback was explicitly registered for that name; otherwise the call
fails with :class:`UnsupportedExtracode`.

Source contract for the table:

* ``../besm6.net/src/Besm6.Architecture/Isa/Extracode.cs`` -- opcode numbers.
* ``../besm6.net/src/Besm6.Processor/Execution/ExtracodeInstructionExecutor.cs``
  -- effective address is delivered in M14 (and M14 is set by the processor).
* ``../besm6.net/src/Besm6.Runtime/Extracodes/ExtracodeHandler.cs`` -- the
  hosted service split (math, terminal, storage, system, print).
* ``chips/supervisor_block.py::extracode_vector`` -- the supervisor entry
  vector, ``0x140 + opcode``.
* ``chips/uvu_block.py`` -- independent ``*70`` control-word field decoder.
* ``chips/block_io.py`` -- hosted behaviour and its explicit limitations.  It
  is referenced only as provenance, never called.

Dispositions used by the table:

``hardware``
    The effect is a device transfer or processor/machine control that the
    target hardware path must perform through an explicitly registered
    callback (``*61``, ``*64``, ``*67``, ``*70``, ``*75``).

``hosted``
    The reference keeps the operation as a host computation or OS query
    (``*50``..``*56``, ``*63``, ``*65``, ``*72``, ``*76``).  A callback may
    still be registered explicitly, but it is never substituted automatically.

``unsupported``
    No implementation is claimed.  The category is part of the contract even
    when the current table has no such entry.

``halt``
    ``*74`` stops the machine.  It returns an explicit halt result instead of
    raising a host ``ProcessorException`` and never runs a callback.

``*74`` is the only name that may be dispatched without a callback.  Every
other name requires one, including names classified as ``hosted``.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from supervisor_block import extracode_vector  # noqa: E402

MASK15 = (1 << 15) - 1
MASK48 = (1 << 48) - 1

HARDWARE = "hardware"
HOSTED = "hosted"
UNSUPPORTED = "unsupported"
HALT = "halt"
ALLOWED_KINDS = (HARDWARE, HOSTED, UNSUPPORTED, HALT)

SUPPORT_FULL = "full"
SUPPORT_PARTIAL = "partial"
SUPPORT_NONE = "none"
ALLOWED_SUPPORT = (SUPPORT_FULL, SUPPORT_PARTIAL, SUPPORT_NONE)

_MISSING = object()


class ExtracodeDispatchError(RuntimeError):
    """Base class for explicit dispatch failures."""


class UnsupportedExtracode(ExtracodeDispatchError):
    """An extracode has no explicitly registered hardware callback.

    This is the normal result for a hosted-only entry and for every entry when
    the dispatcher has no callback for it.  It is never turned into a silent
    no-op or a fake success.
    """

    def __init__(self, name: str, reason: str, kind: str | None = None):
        self.name = name
        self.reason = reason
        self.kind = kind
        super().__init__(f"{name}: {reason}")


class UnknownExtracode(UnsupportedExtracode):
    """The name is not part of the hardware-extracode table."""


class ExtracodeArgumentError(ExtracodeDispatchError, ValueError):
    """A required argument is missing or has an invalid value."""

    def __init__(self, name: str, argument: str, reason: str):
        self.name = name
        self.argument = argument
        self.reason = reason
        super().__init__(f"{name} argument {argument!r}: {reason}")


class MissingExtracodeArgument(ExtracodeArgumentError):
    """A required argument could not be supplied by args or the machine."""

    def __init__(self, name: str, argument: str):
        super().__init__(name, argument, "missing required argument")


class InvalidExtracodeArgument(ExtracodeArgumentError):
    """A supplied argument is outside the declared field width."""

    def __init__(self, name: str, argument: str, value: Any, bits: int):
        self.value = value
        self.bits = bits
        super().__init__(
            name, argument,
            f"expected an integer in 0..{(1 << bits) - 1}, got {value!r}")


class CallbackRegistrationError(ExtracodeDispatchError, ValueError):
    """A callback cannot be registered for this entry or at this time."""


@dataclass(frozen=True)
class ArgumentSpec:
    """One input the hardware callback needs for an extracode."""

    key: str
    bits: int
    source: str
    required: bool = True
    aliases: tuple[str, ...] = ()
    description: str = ""


@dataclass(frozen=True)
class ExtracodeEntry:
    """One row of the dispatch table; immutable and report-friendly."""

    name: str
    opcode: int
    kind: str
    vector: int
    arguments: tuple[ArgumentSpec, ...]
    side_effects: str
    source: str
    support: str = SUPPORT_FULL
    limitations: str = ""

    @property
    def required_arguments(self) -> tuple[str, ...]:
        return tuple(spec.key for spec in self.arguments if spec.required)

    @property
    def opcode_octal(self) -> str:
        return f"0{self.opcode:o}"

    @property
    def vector_octal(self) -> str:
        return f"0{self.vector:o}"


@dataclass(frozen=True)
class DispatchResult:
    """Successful dispatch or the explicit ``*74`` halt signal.

    ``status`` is ``"completed"`` after a callback returned, or ``"halt"`` for
    ``*74``.  A callback returning ``None`` is still an explicit completion;
    a missing callback raises :class:`UnsupportedExtracode` before this object
    can exist.
    """

    name: str
    kind: str
    vector: int
    status: str
    halted: bool
    callback: str | None
    arguments: dict[str, Any]
    value: Any = None

    @property
    def completed(self) -> bool:
        return self.status == "completed"

    @property
    def is_halt(self) -> bool:
        return self.status == "halt"


HardwareCallback = Callable[[ExtracodeEntry, Mapping[str, Any], Any], Any]


_EFF = ArgumentSpec(
    "eff", 15,
    "M14/effective address delivered by the processor "
    "(C# ExtracodeCall.EffectiveAddress)",
    aliases=("effective_address", "m14", "address"),
    description="15-bit selector / pointer; M16 is the same value in C#.",
)
_A = ArgumentSpec(
    "a", 48,
    "accumulator A",
    aliases=("accumulator",),
    description="48-bit accumulator input.",
)
_CONTROL_WORD = ArgumentSpec(
    "control_word", 48,
    "*70: A when eff == 0, otherwise raw M[eff]; *67: raw M[eff]",
    aliases=("control", "ctrl", "word"),
    description="48-bit control/debug word; read raw, not via operand zero lookup.",
)

_ALIASES = {
    alias: spec.key
    for spec in (_EFF, _A, _CONTROL_WORD)
    for alias in (spec.key, *spec.aliases)
}


def _entry(opcode, kind, arguments, side_effects, source, *,
           support=SUPPORT_FULL, limitations=""):
    if kind not in ALLOWED_KINDS:
        raise ValueError(f"Unknown disposition {kind!r}")
    if support not in ALLOWED_SUPPORT:
        raise ValueError(f"Unknown support level {support!r}")
    name = f"*{opcode:02o}"
    return ExtracodeEntry(
        name=name,
        opcode=opcode,
        kind=kind,
        vector=extracode_vector(opcode),
        arguments=tuple(arguments),
        side_effects=side_effects,
        source=source,
        support=support,
        limitations=limitations,
    )


_TABLE = (
    _entry(
        0o50, HOSTED, (_EFF, _A),
        "Selects service 0o000..0o017 by eff (M16); writes A (and Y/M14 for "
        "parse/format).  Services 0o066/0o067 change plotter page/date; "
        "listed OS no-ops leave A unchanged.",
        "HostedMathService.Operations.cs E50; HostedMathService.E50.cs",
        support=SUPPORT_PARTIAL,
        limitations=("Hosted subcommand table only; unlisted subcommands raise "
                     "ProcessorException in C#."),
    ),
    _entry(
        0o51, HOSTED, (_EFF, _A),
        "A = sin(A) for eff == 0; A = cos(A) for eff == 1.",
        "HostedMathService.Operations.cs E51",
        limitations="eff values other than 0 and 1 raise in C#.",
    ),
    _entry(
        0o52, HOSTED, (_EFF, _A),
        "A = cos(A); eff must be 0.",
        "HostedMathService.Operations.cs E52",
        limitations="Non-zero eff raises in C#.",
    ),
    _entry(
        0o53, HOSTED, (_EFF, _A),
        "A = atan(A); eff must be 0.",
        "HostedMathService.Operations.cs E53",
        limitations="Non-zero eff raises in C#.",
    ),
    _entry(
        0o54, HOSTED, (_EFF, _A),
        "A = asin(A); eff must be 0.",
        "HostedMathService.Operations.cs E54",
        limitations="Non-zero eff raises in C#.",
    ),
    _entry(
        0o55, HOSTED, (_EFF, _A),
        "A = log(A); eff must be 0.",
        "HostedMathService.Operations.cs E55",
        limitations="Non-zero eff raises in C#.",
    ),
    _entry(
        0o56, HOSTED, (_EFF, _A),
        "A = exp(A); eff must be 0.",
        "HostedMathService.Operations.cs E56",
        limitations="Non-zero eff raises in C#.",
    ),
    _entry(
        0o57, HOSTED, (_EFF, _A),
        "Tape/file mount/query and plotter/page control (E57).  C# handles "
        "addr 0/2/3/5/7, tape ASSIGN/RELEASE/FIND and 077777 file operations.",
        "HostedStorageService.Files.cs E57",
        support=SUPPORT_PARTIAL,
        limitations=("BlockIo currently implements only no-op/explicit-unsupported "
                     "subcommands; tape/file mount semantics are not fully ported. "
                     "No silent host success."),
    ),
    _entry(
        0o60, UNSUPPORTED, (_EFF,),
        "Reserved extracode in C# enum; C# ExtracodeHandler default returns "
        "false (not handled).  No semantics claimed.",
        "Besm6.Architecture/Isa/Extracode.cs E60; ExtracodeHandler.cs default",
        support=SUPPORT_NONE,
        limitations="Reserved/unsupported; explicit refusal required.",
    ),
    _entry(
        0o61, HARDWARE, (_EFF, _A),
        "eff == 0o77777: plotter output from A/memory; all other eff values "
        "reset A to zero.  Vector 0x171 is the supervisor extracode entry.",
        "HostedTerminalService.Operations.cs E61",
        support=SUPPORT_PARTIAL,
        limitations=("Plotter output is not ported in BlockIo; the hardware "
                     "callback must supply the real device effect."),
    ),
    _entry(
        0o62, UNSUPPORTED, (_EFF,),
        "Reserved extracode in C# enum; C# ExtracodeHandler default returns "
        "false (not handled).  No semantics claimed.",
        "Besm6.Architecture/Isa/Extracode.cs E62; ExtracodeHandler.cs default",
        support=SUPPORT_NONE,
        limitations="Reserved/unsupported; explicit refusal required.",
    ),
    _entry(
        0o63, HOSTED, (_EFF,),
        "OS query by eff (M16): writes A for listed subcommands, is a no-op "
        "for 3 and 12273; unlisted subcommands raise in C#.",
        "HostedSystemService.Operations.cs E63",
        support=SUPPORT_PARTIAL,
        limitations="Only the explicitly listed subcommands are implemented.",
    ),
    _entry(
        0o64, HARDWARE, (_EFF,),
        "Text/print output selected by eff (M16); format-dependent memory "
        "reads and host output.  This is a printer/device boundary, not a "
        "BESM instruction transfer.",
        "HostedPrintService.Entry.cs E64; HostedPrintService.E64*.cs",
        support=SUPPORT_PARTIAL,
        limitations=("Host text formatting and output are not a hardware "
                     "transfer; a callback must provide the device effect."),
    ),
    _entry(
        0o65, HOSTED, (_EFF,),
        "Panel-switch/ALLTOISO query by eff (M16); writes A for listed "
        "subcommands and switch addresses 0o700..0o757.",
        "HostedSystemService.Operations.cs E65",
        support=SUPPORT_PARTIAL,
        limitations=("ALLTOISO range 3072..3199 is not ported in BlockIo and "
                     "raises there."),
    ),
    _entry(
        0o66, UNSUPPORTED, (_EFF,),
        "Reserved extracode in C# enum; C# ExtracodeHandler default returns "
        "false (not handled).  No semantics claimed.",
        "Besm6.Architecture/Isa/Extracode.cs E66; ExtracodeHandler.cs default",
        support=SUPPORT_NONE,
        limitations="Reserved/unsupported; explicit refusal required.",
    ),
    _entry(
        0o67, HARDWARE, (_EFF, _CONTROL_WORD),
        "Reads the 48-bit debug control word at eff, arms a fetch/memory watch "
        "and transfers to xfer; returns the continuation K.",
        "HostedSystemService.Operations.cs E67; machine_core.arm_debug_watch",
    ),
    _entry(
        0o70, HARDWARE, (_EFF, _CONTROL_WORD),
        "Disk/drum transfer from the 48-bit control word: read/write bit 39, "
        "physIo 38, sectIo 47, rawSect 35, unit 12, tract 0..4, sector 6, "
        "paragraph 24, memory page 30.  Memory and device data change.",
        "HostedStorageService.Transfers.cs E70; uvu_block.decode_e70",
        support=SUPPORT_PARTIAL,
        limitations=("Mounted media, channel handshakes and device timing are "
                     "outside this table; a hardware callback must perform the "
                     "transfer."),
    ),
    _entry(
        0o71, HOSTED, (_EFF, _CONTROL_WORD),
        "Terminal/puncher I/O (E71).  C# reads control word at M16 and handles "
        "flags: puncher(1), terminal output(4), terminal input(6).",
        "HostedTerminalService.Operations.cs E71",
        support=SUPPORT_PARTIAL,
        limitations=("BlockIo currently has no terminal/puncher device model; "
                     "subcommands are explicitly unsupported until ported. "
                     "No silent host success."),
    ),
    _entry(
        0o72, HOSTED, (_EFF,),
        "Memory-page OS query: eff == 4 or eff >= 8 is a no-op; other "
        "subcommands raise in C#.",
        "HostedSystemService.Operations.cs E72",
        support=SUPPORT_PARTIAL,
        limitations="Only eff 4 and eff >= 8 are implemented.",
    ),
    _entry(
        0o73, HOSTED, (),
        "ITM/ASS no-op in C# ExtracodeHandler (returns true).",
        "ExtracodeHandler.cs E73",
        support=SUPPORT_FULL,
        limitations="No-op; no device/OS side effects modelled.",
    ),
    _entry(
        0o74, HALT, (),
        "Halt signal: sets machine.halted when a machine is supplied and "
        "returns status 'halt'.  No A/M14/memory write and no host exception.",
        "ExtracodeHandler.cs case E74 (C# raises ProcessorException; this "
        "dispatcher intentionally returns a halt result instead)",
    ),
    _entry(
        0o75, HARDWARE, (_EFF, _A),
        "If eff > 0, store A into M[eff] (raw command memory); eff == 16 also "
        "enables the C# intercept.  eff == 0 is a no-op.",
        "HostedSystemService.Operations.cs E75",
    ),
    _entry(
        0o76, HOSTED, (_EFF,),
        "Kernel-routine selector: eff 0, 1 or >= 10 is a no-op; eff 2..9 "
        "raise in C#.",
        "HostedSystemService.Operations.cs E76",
        support=SUPPORT_PARTIAL,
        limitations="Only eff 0, 1 and >= 10 are implemented.",
    ),
    _entry(
        0o200, HOSTED, (),
        "Reserved/no-op in C# ExtracodeHandler (E20, returns true).",
        "ExtracodeHandler.cs E20; Extracode.cs E20=128",
        support=SUPPORT_FULL,
        limitations="No-op; no semantics modelled beyond C# no-op.",
    ),
    _entry(
        0o210, HOSTED, (),
        "Lock/release semaphores no-op in C# ExtracodeHandler (E21, returns true).",
        "ExtracodeHandler.cs E21; Extracode.cs E21=136",
        support=SUPPORT_FULL,
        limitations="No-op; semaphore semantics not modelled.",
    ),
)

DISPATCH_TABLE = MappingProxyType({entry.name: entry for entry in _TABLE})
TABLE = DISPATCH_TABLE


def canonical_name(name):
    """Return the table spelling ``*NN`` for a name or octal opcode.

    Strings are interpreted as octal because extracode numbers are octal.
    Unknown but syntactically valid names are returned unchanged so dispatch
    can report them as unsupported instead of raising a parsing error.
    """
    if type(name) is int:
        if name < 0:
            raise UnknownExtracode(str(name), "negative extracode opcode")
        return f"*{name:02o}"
    if not isinstance(name, str):
        raise TypeError("Extracode name must be a string or integer opcode")
    text = name.strip().lower()
    if text.startswith("*"):
        text = text[1:]
    if not text:
        raise UnknownExtracode(name, "empty extracode name")
    try:
        opcode = int(text, 8)
    except ValueError:
        raise UnknownExtracode(name, "not an octal extracode name") from None
    if opcode < 0:
        raise UnknownExtracode(name, "negative extracode opcode")
    return f"*{opcode:02o}"


def _callback_name(callback):
    name = getattr(callback, "__qualname__", None)
    if name is None:
        name = getattr(callback, "__name__", None)
    if name is None:
        return type(callback).__qualname__
    return name


class ExtracodeDispatch:
    """Hardware-only dispatch with an explicit callback registry.

    The class owns no machine state and no hosted service.  ``dispatch`` only
    invokes a callback that the caller registered for that exact name.  The
    callback protocol is::

        callback(entry, arguments, machine)

    where ``entry`` is :class:`ExtracodeEntry`, ``arguments`` is a validated
    dictionary of the entry's required arguments plus any caller extras, and
    ``machine`` is the object passed to :meth:`dispatch`.
    """

    def __init__(self):
        self._callbacks: dict[str, HardwareCallback] = {}

    # -- table access ------------------------------------------------------
    @property
    def table(self):
        return DISPATCH_TABLE

    @property
    def names(self):
        return tuple(DISPATCH_TABLE)

    @property
    def callbacks(self):
        return MappingProxyType(dict(self._callbacks))

    @property
    def registered_callbacks(self):
        return tuple(sorted(self._callbacks))

    def __contains__(self, name):
        try:
            return canonical_name(name) in DISPATCH_TABLE
        except (TypeError, ExtracodeDispatchError):
            return False

    def entry(self, name):
        canonical = canonical_name(name)
        try:
            return DISPATCH_TABLE[canonical]
        except KeyError:
            raise UnknownExtracode(
                canonical, "not in the hardware-extracode table") from None

    # -- callback registry -------------------------------------------------
    def register(self, name, callback, *, replace=False):
        """Register an explicit hardware callback for one extracode.

        ``hosted`` entries may be opted into the hardware path here; this is
        always an explicit act.  ``halt`` and ``unsupported`` entries may not
        have callbacks.  Returns the callback so this can be used as a
        decorator.
        """
        entry = self.entry(name)
        canonical = entry.name
        if not callable(callback):
            raise TypeError("Hardware callback must be callable")
        if entry.kind == HALT:
            raise CallbackRegistrationError(
                f"{canonical}: *74 is a halt signal, not a callback target")
        if entry.kind == UNSUPPORTED:
            raise CallbackRegistrationError(
                f"{canonical}: entry is marked unsupported")
        if canonical in self._callbacks and not replace:
            raise CallbackRegistrationError(
                f"{canonical}: a callback is already registered")
        self._callbacks[canonical] = callback
        return callback

    register_callback = register

    def unregister(self, name):
        canonical = canonical_name(name)
        if canonical not in self._callbacks:
            raise CallbackRegistrationError(
                f"{canonical}: no callback is registered")
        return self._callbacks.pop(canonical)

    def clear_callbacks(self):
        self._callbacks.clear()

    # -- dispatch ----------------------------------------------------------
    def dispatch(self, name, args, machine):
        """Dispatch one extracode or return the explicit halt result.

        ``args`` may be ``None``, a mapping of already-resolved arguments, or
        a partial mapping.  Missing required values may be taken from
        ``machine`` (M14, A and the raw control word); there is no fallback to
        ``BlockIo`` or any other hosted service.
        """
        entry = self.entry(name)
        canonical = entry.name
        provided = self._coerce_args(args)

        if entry.kind == HALT:
            self._signal_halt(machine)
            return DispatchResult(
                name=canonical,
                kind=entry.kind,
                vector=entry.vector,
                status="halt",
                halted=True,
                callback=None,
                arguments=dict(provided),
                value=None,
            )

        callback = self._callbacks.get(canonical)
        if callback is None:
            if entry.kind == HOSTED:
                reason = ("hosted extracode has no explicit hardware callback; "
                          "BlockIo is not substituted")
            elif entry.kind == UNSUPPORTED:
                reason = "entry is marked unsupported"
            else:
                reason = "no hardware callback is registered"
            raise UnsupportedExtracode(canonical, reason, entry.kind)

        arguments = self._resolve_arguments(entry, provided, machine)
        value = callback(entry, arguments, machine)
        return DispatchResult(
            name=canonical,
            kind=entry.kind,
            vector=entry.vector,
            status="completed",
            halted=False,
            callback=_callback_name(callback),
            arguments=dict(arguments),
            value=value,
        )

    # -- argument resolution ----------------------------------------------
    @staticmethod
    def _coerce_args(args):
        if args is None:
            return {}
        if not isinstance(args, Mapping):
            raise TypeError("Extracode args must be a mapping or None")
        result = {}
        for key, value in args.items():
            if not isinstance(key, str):
                raise TypeError("Extracode argument names must be strings")
            result[key] = value
        return result

    @staticmethod
    def _lookup(entry, provided, spec):
        found = []
        for key in (spec.key, *spec.aliases):
            if key in provided:
                found.append((key, provided[key]))
        if not found:
            return _MISSING
        _, first_value = found[0]
        for key, value in found[1:]:
            if value != first_value:
                raise InvalidExtracodeArgument(
                    entry.name, spec.key, value, spec.bits)
        return first_value

    def _resolve_arguments(self, entry, provided, machine):
        resolved = {}
        consumed = set()
        for spec in entry.arguments:
            value = self._lookup(entry, provided, spec)
            if value is _MISSING:
                value = self._machine_value(
                    entry, spec.key, resolved, provided, machine)
            if value is _MISSING:
                raise MissingExtracodeArgument(entry.name, spec.key)
            if type(value) is not int or not 0 <= value < (1 << spec.bits):
                raise InvalidExtracodeArgument(
                    entry.name, spec.key, value, spec.bits)
            resolved[spec.key] = value
            for key in (spec.key, *spec.aliases):
                consumed.add(key)

        # Keep callback-specific extras, but do not leave a second spelling of
        # a required argument behind.
        for key, value in provided.items():
            if key in consumed:
                continue
            if _ALIASES.get(key) in resolved:
                continue
            resolved[key] = value
        return resolved

    @staticmethod
    def _machine_value(entry, key, resolved, provided, machine):
        if key == "eff":
            if machine is None:
                return _MISSING
            address = getattr(machine, "address", None)
            getter = getattr(address, "get_m", None)
            if callable(getter):
                return getter(14)
            for attr in ("m14", "effective_address"):
                if hasattr(machine, attr):
                    return getattr(machine, attr)
            return _MISSING
        if key == "a":
            if "a" in provided:
                return provided["a"]
            if "accumulator" in provided:
                return provided["accumulator"]
            if machine is None:
                return _MISSING
            accumulator = getattr(machine, "a", None)
            if accumulator is None:
                return _MISSING
            return getattr(accumulator, "value", accumulator)
        if key == "control_word":
            eff = resolved.get("eff")
            if eff is None:
                return _MISSING
            if entry.name == "*70" and eff == 0:
                return ExtracodeDispatch._machine_value(
                    entry, "a", resolved, provided, machine)
            if machine is None:
                return _MISSING
            memory = getattr(machine, "memory", None)
            reader = getattr(memory, "read_math", None)
            if callable(reader):
                return reader(eff)
            return _MISSING
        return _MISSING

    @staticmethod
    def _signal_halt(machine):
        if machine is None:
            return
        try:
            machine.halted = True
        except (AttributeError, TypeError):
            # The returned DispatchResult is still the halt signal.
            pass

    # -- report ------------------------------------------------------------
    def report(self):
        table = {}
        for name, entry in DISPATCH_TABLE.items():
            callback = self._callbacks.get(name)
            table[name] = {
                "name": name,
                "opcode": entry.opcode,
                "opcode_octal": entry.opcode_octal,
                "vector": entry.vector,
                "vector_octal": entry.vector_octal,
                "kind": entry.kind,
                "required_arguments": list(entry.required_arguments),
                "arguments": [asdict(spec) for spec in entry.arguments],
                "side_effects": entry.side_effects,
                "support": entry.support,
                "limitations": entry.limitations,
                "source": entry.source,
                "callback": None if callback is None else _callback_name(callback),
            }

        kinds = {kind: 0 for kind in ALLOWED_KINDS}
        support = {level: 0 for level in ALLOWED_SUPPORT}
        for entry in DISPATCH_TABLE.values():
            kinds[entry.kind] += 1
            support[entry.support] += 1

        return {
            "scope": ("explicit hardware-extracode dispatch; no BlockIo "
                      "substitution, no hosted service, no device execution"),
            "table": table,
            "names": list(DISPATCH_TABLE),
            "counts": {
                "total": len(DISPATCH_TABLE),
                "kinds": kinds,
                "support": support,
                **kinds,
                "registered_callbacks": len(self._callbacks),
                "callback_names": list(self.registered_callbacks),
            },
            "assumptions": [
                "Every extracode row receives M14/the effective address; the "
                "processor sets it before dispatch (C# ExtracodeCall).",
                "Required arguments may be supplied explicitly in args; if "
                "absent, only M14, A and the raw control word are read from "
                "machine.  No other hidden service is used.",
                "*70 control_word is A when eff == 0 and raw M[eff] otherwise; "
                "*67 control_word is raw M[eff].  Raw memory is used so the "
                "operand zero rule cannot erase word 0.",
                "A callback is the only hardware effect.  A callback returning "
                "None is still an explicit completion; a missing callback is "
                "UnsupportedExtracode, never a no-op.",
                "Hosted rows remain hosted by default.  Registering a callback "
                "opts a row into the hardware path explicitly; no automatic "
                "BlockIo fallback exists.",
                "No row is wholly unsupported in this table; partial "
                "subcommand/device coverage is reported by support and "
                "limitations.  An unregistered callback is still reported as "
                "UnsupportedExtracode.",
                "*74 returns a halt result and sets machine.halted when "
                "possible.  It is not a host exception and never calls a "
                "callback.",
                "Supervisor vectors are 0x140 + opcode and are reported only; "
                "this dispatcher does not enter the vector or save M23/M26.",
                "Table dispositions follow the C# service split: hardware "
                "means a device/processor effect that the target path must "
                "perform; hosted means a host computation or OS query.",
            ],
            "unmodelled": [
                "actual hardware callbacks (none are registered by default)",
                "device channel handshakes, transfer timing and completion "
                "interrupts",
                "disk/drum media mounting and the physIo drum-to-disk policy",
                "guest OS extracode handler, vector entry and return path",
                "hosted math, print, terminal, panel-switch and OS-query "
                "results",
                "plotter output and the *65 ALLTOISO table",
                "subcommands that raise in the C# reference",
                "pinout, electrical BOM and timing from datasheets",
            ],
            "provenance": {
                "opcodes": "Besm6.Architecture/Isa/Extracode.cs",
                "effective_address": ("ExtracodeInstructionExecutor.cs "
                                      "(effective address in M14)"),
                "handler_split": "Besm6.Runtime/Extracodes/ExtracodeHandler.cs",
                "vectors": "chips/supervisor_block.py::extracode_vector",
                "e70_fields": ("HostedStorageService.Transfers.cs and "
                               "chips/uvu_block.py::decode_e70"),
                "hosted_limits": "chips/block_io.py (provenance only; not called)",
            },
        }
