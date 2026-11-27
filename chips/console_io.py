"""Logical console, printer, paper-tape and serial-I/O block.

Source contract: `../besm6.net/src/Besm6.Runtime/Devices/`:
`SupervisorIoController.Console.cs`, `SupervisorIoController.Serial.cs`,
`SupervisorIoController.Printer.cs`, `SupervisorIoController.PaperTape.cs` and
the port table in `SupervisorIoController.cs:21-42,99-174` (pinned SIMH BESM6
configuration).  The block owns the logical queues/registers of two parallel
consoles, two paper readers, two printers and twenty-four serial lines.

Boundary: no host console, printer, tape drive or serial device is called.  A
guest-visible byte is only produced from data that the caller explicitly put
into a queue, or from a fixed wiring constant of the C# port table.  C#
`CompletionDelayTicks`, `PrinterPulseTicks` and `PrinterZeroTicks` are
functional scheduler periods; they are not ported and no duration is claimed.
`timing_status` is therefore `"unknown"`.

Two caller-driven steps are provided because they are source-backed state
transitions without any elapsed time: `pulse_serial_clock()` is one logical bit
time of `SupervisorIoController.Serial.cs:63-117`, and
`pulse_printer_character()` is one character event of
`SupervisorIoController.Printer.cs:59-74`.  Calling them is a logical action,
not a claim that a physical device completed anything.

This block is not `BlockIo`, is not connected to the S7 path, and does not
replace the supervisor interrupt arbiter.  It only exposes the serial interrupt
bits named by the C# source.
"""
from __future__ import annotations

from collections import deque

MASK24 = (1 << 24) - 1
MASK48 = (1 << 48) - 1

# SupervisorIoController.cs:28-29.
SERIAL_INTERRUPT = 1 << 18
SERIAL_INPUT_START = 1 << 30

# SupervisorIoController.cs:67-70 and PaperTape.cs:103.
PAPER_DONE = (1 << 41, 1 << 40)
# SupervisorIoController.Printer.cs:67,70.
PRINTER_CHARACTER = (1 << 47, 1 << 46)
PRINTER_ZERO = (1 << 38, 1 << 37)
# SupervisorIoController.Console.cs:18,30,44 (console peripheral bits).
CONSOLE_INPUT_READY = (1 << 11, 1 << 10)
CONSOLE_PRINT_READY = (1 << 9, 1 << 8)

# C# `address & 0x87F`; 0o4177.
PORT_MASK = 0x87F

# C# decimal port indices from `SupervisorIoController.cs:119-174`.
PORT_READ_PAPER = (2060, 2061)          # 04014/04015
PORT_READ_SERIAL_INPUT = 2112           # 04100
PORT_READ_CARD_READERS = 2114           # 04102
PORT_READ_TAPE_STATUS = (2115, 2116, 2117, 2118)  # 04103..04106
PORT_READ_CONSOLE = (2172, 2173)        # 04174/04175
PORT_WRITE_SERIAL_OUTPUT = 96           # 0140
PORT_WRITE_CONSOLE = (124, 125)         # 0174/0175
PORT_WRITE_PAPER_CONTROL = (8, 9)
PORT_WRITE_PRINTER_CONTROL = (12, 13)
PORT_WRITE_PRINTER_RELEASE = 0
PRINTER_STRIKE_PORTS = tuple(range(32, 48))  # decimal 32..47, octal 040..057

# Fixed wiring responses of the selected SIMH/DISPAK configuration.
DISCONNECTED_CARD_READERS = 0x880000    # SupervisorIoController.cs:131
TAPE_NOT_READY = 0xFFFFFF               # SupervisorIoController.cs:132

TIMING_STATUS = "unknown"

PORT_READ_NAMES = {
    2060: "paper reader 0 byte (04014)",
    2061: "paper reader 1 byte (04015)",
    2112: "serial input register (04100)",
    2114: "disconnected card readers, fixed 0x880000 (04102)",
    2115: "tape 0 not ready, fixed 0xFFFFFF (04103)",
    2116: "tape 1 not ready, fixed 0xFFFFFF (04104)",
    2117: "tape 2 not ready, fixed 0xFFFFFF (04105)",
    2118: "tape 3 not ready, fixed 0xFFFFFF (04106)",
    2172: "console input 0 (04174)",
    2173: "console input 1 (04175)",
}

PORT_WRITE_NAMES = {
    0: "printer solenoid release (no observable effect)",
    8: "paper reader 0 control",
    9: "paper reader 1 control",
    12: "printer 0 control",
    13: "printer 1 control",
    96: "serial output bits (0140)",
    124: "console print 0 (0174)",
    125: "console print 1 (0175)",
    **{port: f"printer {1 if port >= 40 else 0} strike "
              f"position block {port & 7} (0{port:o})"
       for port in PRINTER_STRIKE_PORTS},
}


class ConsoleIoError(RuntimeError):
    """Base error: an unsupported or impossible console-I/O action."""


class UnsupportedPort(ConsoleIoError):
    """The supervisor port is unknown, wrong-direction, or not implemented."""


class BufferOverflow(ConsoleIoError):
    """A logical queue would exceed its declared capacity."""


class DeviceRefused(ConsoleIoError):
    """The requested action is explicitly refused instead of silently dropped."""


def _octal(port):
    return "0" + format(port, "o")


def _check_index(value, count, what):
    if type(value) is not int or not 0 <= value < count:
        raise IndexError(f"{what} must be in 0..{count - 1}")


def _check_line(line):
    if type(line) is not int or not 1 <= line <= 24:
        raise IndexError("Serial line must be in 1..24")


def _check_capacity(value, what):
    if type(value) is not int or value < 1:
        raise ValueError(f"{what} must be a positive integer")
    return value


class _ConsoleState:
    __slots__ = ("connected", "input", "output")

    def __init__(self):
        self.connected = False
        self.input = deque()
        self.output = deque()


class _PaperReaderState:
    __slots__ = ("data", "mode", "register", "ready")

    def __init__(self):
        self.data = None
        self.mode = 0
        self.register = 0
        self.ready = False


class _PrinterState:
    __slots__ = ("connected", "running", "character", "feed", "length",
                 "overprints", "strikes", "output")

    def __init__(self):
        self.connected = False
        self.output = deque()
        self._clear()

    def _clear(self):
        self.running = False
        self.character = 0
        self.feed = 0
        self.length = 0
        self.overprints = 0
        self.strikes = [[0] * 10 for _ in range(128)]

    def clear_strikes(self):
        for row in self.strikes:
            row[:] = [0] * 10
        self.length = 0
        self.overprints = 0


class _SerialLineState:
    __slots__ = ("connected", "output_stage", "output", "input_stage",
                 "input_byte", "input")

    def __init__(self):
        self.connected = False
        self.input = deque()
        self._clear()

    def _clear(self):
        self.output_stage = 0
        self.output = 0
        self.input_stage = 0
        self.input_byte = 0


class ConsoleIo:
    """Logical owner of console/printer/paper/serial queues and registers."""

    def __init__(self, console_input_capacity=64, console_output_capacity=256,
                 serial_input_capacity=256, serial_output_capacity=256,
                 printer_output_capacity=64):
        self.console_input_capacity = _check_capacity(
            console_input_capacity, "console_input_capacity")
        self.console_output_capacity = _check_capacity(
            console_output_capacity, "console_output_capacity")
        self.serial_input_capacity = _check_capacity(
            serial_input_capacity, "serial_input_capacity")
        self.serial_output_capacity = _check_capacity(
            serial_output_capacity, "serial_output_capacity")
        self.printer_output_capacity = _check_capacity(
            printer_output_capacity, "printer_output_capacity")
        self.timing_status = TIMING_STATUS
        self.reset()

    # ── reset and attachment ─────────────────────────────────────────────
    def reset(self):
        """Return to the C# initial state: no attached host device."""
        self.timing_status = TIMING_STATUS
        self._consoles = [_ConsoleState() for _ in range(2)]
        self._paper_readers = [_PaperReaderState() for _ in range(2)]
        self._printers = [_PrinterState() for _ in range(2)]
        self._serial_lines = [_SerialLineState() for _ in range(24)]
        self._serial_out = 0
        self._serial_in = 0
        self._serial_output = deque()
        self.serial_framing_errors = []
        self.interrupts = 0
        self.interrupt_mask = 0

    def connect_console(self, channel, connected=True):
        """C# `ConfigureConsole`: attachment is explicit, not simulated."""
        _check_index(channel, 2, "Console channel")
        if type(connected) is not bool:
            raise TypeError("connected must be bool")
        state = self._consoles[channel]
        state.connected = connected
        state.input.clear()
        if not connected:
            state.output.clear()

    def connect_printer(self, printer, connected=True):
        """C# `ConfigurePrinter`: clear counters and strike matrix."""
        _check_index(printer, 2, "Printer")
        if type(connected) is not bool:
            raise TypeError("connected must be bool")
        state = self._printers[printer]
        state.connected = connected
        state._clear()

    def connect_serial_line(self, line, connected=True):
        """C# `ConfigureSerialTerminal`: clear framing and queued input."""
        _check_line(line)
        if type(connected) is not bool:
            raise TypeError("connected must be bool")
        state = self._serial_lines[line - 1]
        state.connected = connected
        state._clear()
        state.input.clear()
        self._serial_in &= ~(1 << (24 - line)) & MASK24

    # Source-method aliases, so callers need not guess the new spelling.
    configure_console = connect_console
    configure_printer = connect_printer
    configure_serial_terminal = connect_serial_line

    # ── interrupt helpers (serial bits only) ─────────────────────────────
    def set_interrupt_mask(self, mask):
        if type(mask) is not int or not 0 <= mask <= MASK48:
            raise ValueError("Interrupt mask must fit 48 bits")
        self.interrupt_mask = mask

    def acknowledge_interrupts(self, mask):
        if type(mask) is not int or not 0 <= mask <= MASK48:
            raise ValueError("Interrupt acknowledge mask must fit 48 bits")
        self.interrupts &= mask & MASK48

    @property
    def pending_interrupts(self):
        return self.interrupts & self.interrupt_mask

    # ── console ───────────────────────────────────────────────────────────
    def push_console_input(self, channel, seven_bit_code):
        """Queue one host code; C# stores even parity in bit 7."""
        _check_index(channel, 2, "Console channel")
        if type(seven_bit_code) is not int or not 0 <= seven_bit_code <= 127:
            raise ValueError("Console code must be a 7-bit integer")
        state = self._consoles[channel]
        if not state.connected:
            raise DeviceRefused("Parallel console is disconnected")
        if len(state.input) >= self.console_input_capacity:
            raise BufferOverflow("Console input queue is full")
        value = seven_bit_code | (
            (seven_bit_code.bit_count() & 1) << 7)
        state.input.append(value)
        return value

    receive_console = push_console_input

    def drain_console_output(self, channel):
        """Take the bytes accepted for this console; host device is not run."""
        _check_index(channel, 2, "Console channel")
        state = self._consoles[channel]
        output = tuple(state.output)
        state.output.clear()
        return output

    def _read_console(self, channel):
        state = self._consoles[channel]
        if not state.connected or not state.input:
            return 0
        # Logical FIFO extension: one read consumes one received code.  C#
        # keeps one cell until the next ReceiveConsole call.
        return state.input.popleft()

    def _write_console(self, channel, value):
        state = self._consoles[channel]
        if not state.connected:
            raise DeviceRefused("Parallel console is disconnected")
        if len(state.output) >= self.console_output_capacity:
            raise BufferOverflow("Console output queue is full")
        code = value & 127  # C# PrintConsole masks with 127.
        state.output.append(code)
        return code

    # ── paper reader ──────────────────────────────────────────────────────
    def load_paper_tape(self, reader, holes):
        """Attach a prepared hole image; unlike C#, no text encoder is run."""
        _check_index(reader, 2, "Paper reader")
        if isinstance(holes, str):
            raise TypeError("Paper tape holes must be bytes or integers")
        try:
            values = list(holes)
        except TypeError as error:
            raise TypeError("Paper tape holes must be bytes or integers") from error
        for value in values:
            if type(value) is not int or not 0 <= value <= 255:
                raise ValueError("Paper tape hole byte must fit 8 bits")
        state = self._paper_readers[reader]
        state.data = deque(values)
        state.mode = 0
        state.register = 0
        state.ready = True
        return len(values)

    attach_paper_tape = load_paper_tape

    def paper_control(self, reader, command):
        """C# `ControlPaperReader` without `CompletionDelayTicks`."""
        _check_index(reader, 2, "Paper reader")
        if type(command) is not int or not 0 <= command <= 7:
            raise ValueError("Paper reader control must fit 3 bits")
        state = self._paper_readers[reader]
        if state.data is None:
            raise DeviceRefused("Paper reader has no attached tape")
        if not state.ready:
            raise DeviceRefused("Paper reader motor is not ready")
        if command == 0:
            state.mode = 0
            return state.register
        if command == 4:
            state.mode = 1
            return state.register
        if command != 5:
            raise ConsoleIoError(
                f"Unsupported paper reader control {command}")
        if state.mode == 0:
            # C# returns silently: no feed without a running motor.  This
            # model refuses explicitly instead of pretending that tape moved.
            raise DeviceRefused("Paper feed requested with stopped motor")
        if state.mode == 3:
            state.ready = False
            state.mode = 0
            return state.register
        if state.mode == 1:
            state.register = 0
            state.mode = 2
        elif state.data:
            state.register = state.data.popleft()
        else:
            state.register = 0
            state.mode = 3
        self.interrupts |= PAPER_DONE[reader]
        return state.register

    # ── printer ───────────────────────────────────────────────────────────
    def printer_control(self, printer, command):
        """C# `ControlPrinter` with immediate line flush, no pulse schedule."""
        _check_index(printer, 2, "Printer")
        if type(command) is not int or not 0 <= command <= 15:
            raise ValueError("Printer control must fit 4 bits")
        state = self._printers[printer]
        if not state.connected:
            raise DeviceRefused("Printer is disconnected")
        if command == 1:
            line = tuple(
                tuple((state.strikes[position][overprint] - 1) & 0xFF
                      for position in range(state.length))
                for overprint in range(state.overprints))
            if len(state.output) >= self.printer_output_capacity:
                raise BufferOverflow("Printer output queue is full")
            state.output.append(line)
            state.clear_strikes()
            state.feed = 1
            return line
        if command == 4:
            state.running = True
            state.feed = 1
            return None
        if command in (2, 8, 10):
            state.running = False
            return None
        raise ConsoleIoError(f"Unsupported printer control {command}")

    def pulse_printer_character(self, printer):
        """One logical printer character event; caller supplies the time."""
        _check_index(printer, 2, "Printer")
        state = self._printers[printer]
        if not state.connected:
            raise DeviceRefused("Printer is disconnected")
        if not state.running:
            raise DeviceRefused("Printer is not running")
        if state.character < 96:
            state.character += 1
            self.interrupts |= PRINTER_CHARACTER[printer]
            if state.feed != 0:
                state.feed -= 1
        else:
            state.character = 0
            self.interrupts |= PRINTER_ZERO[printer]
        return state.character

    def _strike_printer(self, printer, position, mask):
        state = self._printers[printer]
        while mask:
            if mask & 1:
                overprint = 0
                while (overprint < 10
                       and state.strikes[position][overprint] != 0):
                    overprint += 1
                if overprint < 10:
                    state.strikes[position][overprint] = (
                        state.character & 0xFF)
                    state.length = max(state.length, position + 1)
                    state.overprints = max(state.overprints, overprint + 1)
            mask >>= 1
            position += 8

    def drain_printer_output(self, printer):
        _check_index(printer, 2, "Printer")
        state = self._printers[printer]
        output = tuple(state.output)
        state.output.clear()
        return output

    # ── serial ────────────────────────────────────────────────────────────
    def push_serial_input(self, line, seven_bit_codes):
        """Queue host serial codes; no bit is visible until a clock pulse."""
        _check_line(line)
        state = self._serial_lines[line - 1]
        if not state.connected:
            raise DeviceRefused("Serial terminal is disconnected")
        if isinstance(seven_bit_codes, str):
            raise TypeError("Serial input must be bytes or integers")
        try:
            values = list(seven_bit_codes)
        except TypeError as error:
            raise TypeError("Serial input must be bytes or integers") from error
        for value in values:
            if type(value) is not int or not 0 <= value <= 127:
                raise ValueError("Serial code must be a 7-bit integer")
        if len(state.input) + len(values) > self.serial_input_capacity:
            raise BufferOverflow("Serial input queue is full")
        state.input.extend(values)
        return len(values)

    receive_serial = push_serial_input

    def pulse_serial_clock(self):
        """One logical bit time, exactly `SerialClockElapsed`'s state machine."""
        would_emit = any(
            line.connected and line.output_stage == 9
            and (self._serial_out & (1 << (23 - index))) == 0
            for index, line in enumerate(self._serial_lines))
        if (would_emit
                and len(self._serial_output) >= self.serial_output_capacity):
            raise BufferOverflow("Serial output queue is full")
        self._serial_in = 0
        for index, line in enumerate(self._serial_lines):
            if not line.connected:
                continue
            mask = 1 << (23 - index)
            bit = (self._serial_out & mask) != 0
            if line.output_stage == 0:
                if bit:
                    line.output_stage = 1
            elif line.output_stage == 9:
                if bit:
                    self.serial_framing_errors.append(index + 1)
                else:
                    self._serial_output.append(
                        (index + 1, (~line.output) & 127))
                    line.output_stage = 0
                    line.output = 0
            else:
                if bit:
                    line.output |= 1 << (line.output_stage - 1)
                line.output_stage += 1
            if line.input_stage == 0:
                if line.input:
                    line.input_byte = line.input.popleft()
                    line.input_stage = 1
                    self._serial_in |= mask
                    self.interrupts |= SERIAL_INPUT_START
            elif line.input_stage <= 7:
                if (line.input_byte & (1 << (line.input_stage - 1))) == 0:
                    self._serial_in |= mask
                line.input_stage += 1
            elif line.input_stage == 8:
                if (line.input_byte.bit_count() & 1) == 0:
                    self._serial_in |= mask
                line.input_stage += 1
            elif line.input_stage == 12:
                line.input_stage = 0
            else:
                line.input_stage += 1
        self.interrupts |= self.interrupt_mask & SERIAL_INTERRUPT
        self.interrupts &= MASK48
        return self._serial_in

    def serial_output(self):
        """Drain decoded host-bound serial frames as ``(line, code)`` pairs."""
        frames = tuple(self._serial_output)
        self._serial_output.clear()
        return frames

    def drain_serial_output(self):
        return self.serial_output()

    @property
    def pending_serial_output(self):
        return tuple(self._serial_output)

    @property
    def serial_output_register(self):
        return self._serial_out

    @property
    def serial_input_register(self):
        return self._serial_in

    @property
    def serial_idle(self):
        for index, line in enumerate(self._serial_lines):
            if line.connected and (
                    line.output_stage != 0 or line.input_stage != 0
                    or line.input
                    or (self._serial_out & (1 << (23 - index))) != 0):
                return False
        return True

    is_serial_idle = serial_idle

    # ── supervisor ports ──────────────────────────────────────────────────
    def read_port(self, address):
        """Read one C# device address; unknown or write-only raises."""
        if type(address) is not int or not 0 <= address <= MASK48:
            raise ValueError("Device address must fit 48 bits")
        port = address & PORT_MASK
        if port == PORT_READ_SERIAL_INPUT:
            return self._serial_in
        if port == PORT_READ_CARD_READERS:
            return DISCONNECTED_CARD_READERS
        if port in PORT_READ_TAPE_STATUS:
            return TAPE_NOT_READY
        if port in PORT_READ_PAPER:
            return self._paper_readers[port - 2060].register
        if port in PORT_READ_CONSOLE:
            return self._read_console(port - 2172)
        if port in PORT_WRITE_NAMES:
            raise UnsupportedPort(f"Port {_octal(port)} is write-only")
        raise UnsupportedPort(
            f"Unsupported supervisor device read: {_octal(port)}")

    def write_port(self, address, value):
        """Write one C# device address; unknown/overflow raises explicitly."""
        if type(address) is not int or not 0 <= address <= MASK48:
            raise ValueError("Device address must fit 48 bits")
        if type(value) is not int or not 0 <= value <= MASK48:
            raise ValueError("Device word must fit 48 bits")
        port = address & PORT_MASK
        if port == PORT_WRITE_SERIAL_OUTPUT:
            self._serial_out = value & MASK24
            return self._serial_out
        if port in PORT_WRITE_CONSOLE:
            return self._write_console(port - 124, value)
        if port in PORT_WRITE_PAPER_CONTROL:
            return self.paper_control(port - 8, value & 7)
        if port in PORT_WRITE_PRINTER_CONTROL:
            return self.printer_control(port - 12, value & 15)
        if port == PORT_WRITE_PRINTER_RELEASE:
            return None  # C# retains completed strikes, no observable effect.
        if port in PRINTER_STRIKE_PORTS:
            printer = 1 if port >= 40 else 0
            state = self._printers[printer]
            if not state.connected:
                raise DeviceRefused("Printer is disconnected")
            self._strike_printer(printer, port & 7, value & 0xFFFF)
            return None
        if port in PORT_READ_NAMES:
            raise UnsupportedPort(f"Port {_octal(port)} is read-only")
        raise UnsupportedPort(
            f"Unsupported supervisor device write: {_octal(port)}")

    # ── report ────────────────────────────────────────────────────────────
    def report(self):
        """Observable state and explicit provenance; no host status is faked."""
        return {
            "timing_status": self.timing_status,
            "ports": {
                "read": {_octal(port): name
                         for port, name in PORT_READ_NAMES.items()},
                "write": {_octal(port): name
                          for port, name in PORT_WRITE_NAMES.items()},
                "mask": _octal(PORT_MASK),
                "fixed_reads": {
                    _octal(2114): DISCONNECTED_CARD_READERS,
                    "04103..04106": TAPE_NOT_READY,
                },
            },
            "consoles": [
                {
                    "channel": channel,
                    "connected": state.connected,
                    "input_pending": len(state.input),
                    "output_pending": len(state.output),
                }
                for channel, state in enumerate(self._consoles)
            ],
            "paper_readers": [
                {
                    "reader": reader,
                    "loaded": state.data is not None,
                    "remaining": len(state.data) if state.data else 0,
                    "mode": state.mode,
                    "register": state.register,
                    "ready": state.ready,
                }
                for reader, state in enumerate(self._paper_readers)
            ],
            "printers": [
                {
                    "printer": printer,
                    "connected": state.connected,
                    "running": state.running,
                    "character": state.character,
                    "feed": state.feed,
                    "length": state.length,
                    "overprints": state.overprints,
                    "output_pending": len(state.output),
                }
                for printer, state in enumerate(self._printers)
            ],
            "serial": {
                "output_register": self._serial_out,
                "input_register": self._serial_in,
                "output_pending": len(self._serial_output),
                "idle": self.serial_idle,
                "framing_errors": list(self.serial_framing_errors),
                "lines": [
                    {
                        "line": index + 1,
                        "connected": state.connected,
                        "input_pending": len(state.input),
                        "output_stage": state.output_stage,
                        "input_stage": state.input_stage,
                    }
                    for index, state in enumerate(self._serial_lines)
                ],
            },
            "interrupts": self.interrupts,
            "interrupt_mask": self.interrupt_mask,
            "pending_interrupts": self.pending_interrupts,
            "capacities": {
                "console_input": self.console_input_capacity,
                "console_output": self.console_output_capacity,
                "serial_input": self.serial_input_capacity,
                "serial_output": self.serial_output_capacity,
                "printer_output": self.printer_output_capacity,
            },
            "provenance": {
                "source_backed": [
                    "ports and constants: SupervisorIoController.cs:21-42,99-174",
                    "console parity/attachment: SupervisorIoController.Console.cs",
                    "paper reader mode sequence: SupervisorIoController.PaperTape.cs:79-107",
                    "printer strikes/overprints/control: SupervisorIoController.Printer.cs:24-96",
                    "serial 24-bit framing: SupervisorIoController.Serial.cs:63-117",
                ],
                "assumptions": [
                    "FIFO queues replace one console input cell and per-channel host callbacks",
                    "reading 04174/04175 consumes one queued console code",
                    "disconnected writes and invalid control sequences are refused, not dropped",
                    "printer line flush happens immediately on control 1",
                    "printer stores at most ten overprints per position, as C#",
                    "paper feed advances immediately on control 5",
                    "serial framed bytes appear only after an explicit pulse_serial_clock()",
                    "printer character position advances only on an explicit pulse_printer_character()",
                ],
                "unmodelled": [
                    "CompletionDelayTicks, PrinterPulseTicks and PrinterZeroTicks",
                    "host console, printer, paper-tape and serial devices",
                    "physical baud rate and character time",
                    "console print-completion interrupt and 04030/04031/04034/04035 wiring",
                    "GOST prepared-text encoder (AttachPaperTapeText)",
                    "pinout and electrical BOM",
                ],
            },
        }


# The task names both spellings; keep one implementation, not two owners.
ConsolePrinterBlock = ConsoleIo


def main():
    import json
    print(json.dumps(ConsoleIo().report(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
