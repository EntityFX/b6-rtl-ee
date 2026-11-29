"""Explicit NAND observe/reference network for the logical console I/O block.

The graph models one boundary decision at a time: FIFO push/pop/flush, buffer
full/empty, order-preserving receive and transmit, device busy/ready, paper
feed and printer/serial character phases, plus the reset clear flags.  It is a
fresh acyclic zero-delay circuit built from ``chips/netlist.py`` primitives; it
never owns queue/register state, never runs a host device and never executes
guest code.

The canonical ``ConsoleIo`` stays the single owner of all queues and
registers.  Every cross-check below builds its own private ``ConsoleIo``; a
caller-owned instance may be read through :func:`probe_console_io` but is never
mutated.  Differences are recorded, never patched away.

All quantities are integer logical codes, queue positions and bit times.
Host files/devices, wrap adapters, physical character time, ns/frequency
claims, electrical pinout and package qualification are out of scope; no
timing or electrical property is asserted.  ``timing_status`` is ``"unknown"``
and ``verified`` is always ``False``.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from netlist import (  # noqa: E402
    Circuit, Logic, adder, and2, bus_inputs, bus_value, mux2, not1, or2,
    xor2, xor_reduce,
)
from console_io import (  # noqa: E402
    PAPER_DONE, PORT_READ_CONSOLE, PORT_READ_PAPER, PORT_READ_SERIAL_INPUT,
    PORT_WRITE_CONSOLE, PORT_WRITE_PAPER_CONTROL, PORT_WRITE_PRINTER_CONTROL,
    PORT_WRITE_SERIAL_OUTPUT, PRINTER_CHARACTER, PRINTER_ZERO,
    SERIAL_INPUT_START, SERIAL_INTERRUPT, BufferOverflow, ConsoleIo,
    ConsoleIoError, DeviceRefused,
)

SCHEMA = "besm6-console-io-netlist-v1"
BLOCK = ("console/printer/paper-tape/serial logical I/O: FIFO ports, buffer "
         "boundaries, order, busy/ready and reset")
PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4
TIMING_STATUS = "unknown"

# Input domains, not physical register widths.  Values outside them are
# refused instead of being truncated or silently skipped.
FIFO_DEPTH = 4
FIFO_WIDTH = 8
COUNT_BITS = 3
STAGE_BITS = 4
CODE_BITS = 7
IRQ_BITS = 48
MAX_COUNT = FIFO_DEPTH
MAX_OUT_STAGE = 9
MAX_IN_STAGE = 12
MAX_CHARACTER = 96

SERIAL_IRQ_BIT = SERIAL_INTERRUPT.bit_length() - 1
INPUT_START_BIT = SERIAL_INPUT_START.bit_length() - 1
CHAR_IRQ_BIT = PRINTER_CHARACTER[0].bit_length() - 1
ZERO_IRQ_BIT = PRINTER_ZERO[0].bit_length() - 1
PAPER_IRQ_BITS = tuple(bit.bit_length() - 1 for bit in PAPER_DONE)
if (SERIAL_IRQ_BIT != 18 or INPUT_START_BIT != 30
        or PAPER_IRQ_BITS != (41, 40) or CHAR_IRQ_BIT != 47
        or ZERO_IRQ_BIT != 38 or IRQ_BITS <= INPUT_START_BIT):
    raise RuntimeError("console-I/O interrupt constants do not match the graph")

ASSUMPTIONS = (
    "One probe is one logical boundary: one FIFO push/pop/flush, one paper "
    "control command, one printer command/character event or one serial bit "
    "time.  Operations are exclusive on their own port.",
    "Queue slots are a four-entry input domain with the head in slot 0; "
    "count 0..4 is validated explicitly.  Larger or malformed states are "
    "refused, never truncated.",
    "FIFO head, consumed byte and flushed slots make receive/transmit order "
    "observable; the graph does not store a second copy of any queue.",
    "Console input codes are seven-bit with even parity added in bit 7, as "
    "the canonical push_console_input does.  Console/serial output codes are "
    "masked to seven bits by the caller before entering the FIFO domain.",
    "Printer flush stores one abstract line cell; the strike matrix and "
    "overprint payload stay in the canonical block.",
    "Serial output FIFO stores the decoded seven-bit code; the emitting line "
    "index is the canonical constant of the line driven by the probe.",
    "Serial bit times are logical steps driven by the caller.  A full output "
    "queue refuses the entire step before any stage or register changes.",
    "Interrupt vectors only drive bit positions taken from the canonical "
    "constants; the graph is not an interrupt pending register.",
    "All cross-checks build private ConsoleIo instances.  "
    "probe_console_io only reads a caller-owned block; no canonical object is "
    "mutated by a comparison.",
    "KR1554LA3 is the functional four-section NAND package used for the count; "
    "no electrical qualification is implied.",
)

UNMODELLED = (
    "host console, printer, paper-tape and serial devices and host files",
    "wrap adapters and any guest-visible device binding",
    "guest code execution, supervisor ports and interrupt dispatch",
    "CompletionDelayTicks, PrinterPulseTicks and PrinterZeroTicks",
    "physical character time, ns and frequency claims, wall-clock time",
    "printer strike matrix, overprints and prepared-text encoding",
    "electrical pinout, load limits, unused NAND section tie-offs and power",
)


class ConsoleIoNetlistError(RuntimeError):
    """An input or operation the console-I/O graph cannot honestly express."""


class UnsupportedConsoleIoVector(ConsoleIoNetlistError):
    """Explicit refusal of an unsupported input vector."""


class UnsupportedFifoState(UnsupportedConsoleIoVector):
    """A queue shape outside the declared logical input domain."""


def _check_int(value, name, low, high, error=UnsupportedConsoleIoVector):
    if type(value) is not int:
        raise TypeError(f"{name} must be an integer")
    if not low <= value <= high:
        raise error(f"{name} must be in {low}..{high}: {value!r}")
    return value


def check_bit(name, value):
    if type(value) not in (int, bool) or value not in (0, 1):
        raise UnsupportedConsoleIoVector(f"{name} must be a single bit")
    return int(value)


def check_byte(value, name="fifo slot"):
    return _check_int(value, name, 0, 255, UnsupportedFifoState)


def check_slots(slots):
    if isinstance(slots, (str, bytes)):
        raise UnsupportedFifoState("slots must be a tuple of integer bytes")
    try:
        values = tuple(slots)
    except TypeError as error:
        raise UnsupportedFifoState("slots must be iterable") from error
    if len(values) > FIFO_DEPTH:
        raise UnsupportedFifoState(
            f"queue deeper than {FIFO_DEPTH} entries is refused")
    for value in values:
        check_byte(value)
    return values


def _check_printer(printer):
    if type(printer) is not int or printer not in (0, 1):
        raise IndexError("Printer must be in 0..1")
    return printer


def _check_serial_line(line):
    if type(line) is not int or not 1 <= line <= 24:
        raise IndexError("Serial line must be in 1..24")
    return line


def _and_reduce(c, wires):
    current = list(wires)
    if not current:
        return c.one
    while len(current) > 1:
        following = [and2(c, current[i], current[i + 1])
                     for i in range(0, len(current) - 1, 2)]
        if len(current) % 2:
            following.append(current[-1])
        current = following
    return current[0]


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


def _eq(c, wires, value):
    """NAND equality of a bus with a small integer constant."""
    width = len(wires)
    if not 0 <= value < (1 << width):
        raise ValueError("equality constant does not fit the bus")
    terms = [wire if (value >> i) & 1 else not1(c, wire)
             for i, wire in enumerate(wires)]
    return _and_reduce(c, terms)


def build_circuit():
    """Build a fresh acyclic NAND graph; gates only read older wires."""
    c = Circuit("besm6-console-io")

    # ── generic FIFO port ─────────────────────────────────────────────────
    fifo_data = c.input_bus("fifo_data", FIFO_WIDTH)
    fifo_count = c.input_bus("fifo_count", COUNT_BITS)
    fifo_slots = [c.input_bus(f"fifo_slot{i}_", FIFO_WIDTH)
                  for i in range(FIFO_DEPTH)]
    fifo_push = c.input("fifo_push")
    fifo_pop = c.input("fifo_pop")
    fifo_flush = c.input("fifo_flush")
    fifo_reset = c.input("fifo_reset")
    fifo_connected = c.input("fifo_connected")
    fifo_parity = c.input("fifo_parity")

    count_is = [_eq(c, fifo_count, value) for value in range(MAX_COUNT + 1)]
    fifo_full = count_is[MAX_COUNT]
    fifo_empty = not1(c, _or_reduce(c, fifo_count))
    fifo_active = and2(c, fifo_connected, not1(c, fifo_reset))
    fifo_push_ok = and2(c, and2(c, fifo_push, fifo_active), not1(c, fifo_full))
    fifo_pop_ok = and2(c, and2(c, fifo_pop, fifo_active), not1(c, fifo_empty))
    fifo_flush_ok = and2(c, fifo_flush, fifo_active)
    fifo_overflow = and2(c, and2(c, fifo_push, fifo_active), fifo_full)
    fifo_underflow = and2(
        c, fifo_pop, or2(c, not1(c, fifo_connected), fifo_empty))
    fifo_other_refusal = and2(
        c, or2(c, fifo_push, or2(c, fifo_pop, fifo_flush)),
        not1(c, fifo_connected))
    fifo_refused = _or_reduce(c, (fifo_overflow, fifo_underflow,
                                  fifo_other_refusal))
    fifo_accepted = _or_reduce(c, (fifo_push_ok, fifo_pop_ok, fifo_flush_ok))
    fifo_ready = and2(c, fifo_active, not1(c, fifo_full))
    fifo_busy = and2(c, fifo_active, fifo_full)
    fifo_clear = or2(c, or2(c, fifo_reset, fifo_flush_ok),
                     not1(c, fifo_connected))

    # Even parity is a NAND XOR tree over the seven-bit code; bit 7 of the
    # incoming data is ignored when the parity flag is set.
    fifo_parity_bit = xor_reduce(c, fifo_data[:CODE_BITS])
    fifo_stored = list(fifo_data[:CODE_BITS]) + [
        mux2(c, fifo_parity, fifo_data[FIFO_WIDTH - 1], fifo_parity_bit)]

    # Pop shifts toward the head; push writes the slot selected by the old
    # count.  Both are excluded at the input boundary.
    fifo_base = []
    for i in range(FIFO_DEPTH):
        following = (fifo_slots[i + 1] if i + 1 < FIFO_DEPTH
                     else (c.zero,) * FIFO_WIDTH)
        fifo_base.append([mux2(c, fifo_pop_ok, old, nxt)
                          for old, nxt in zip(fifo_slots[i], following)])
    fifo_next_slots = []
    for i, row in enumerate(fifo_base):
        write = and2(c, fifo_push_ok, count_is[i])
        fifo_next_slots.append([
            mux2(c, fifo_clear,
                 mux2(c, write, row[bit], fifo_stored[bit]), c.zero)
            for bit in range(FIFO_WIDTH)])

    # count + push_ok - pop_ok, with reset/flush overriding to zero.
    fifo_inc, _ = adder(c, fifo_count, (fifo_push_ok,) + (c.zero,) * (COUNT_BITS - 1), c.zero)
    fifo_dec, _ = adder(c, fifo_inc, (fifo_pop_ok,) * COUNT_BITS, c.zero)
    fifo_next_count = [mux2(c, fifo_clear, bit, c.zero) for bit in fifo_dec]
    fifo_next_nonzero = _or_reduce(c, fifo_next_count)
    fifo_head = [and2(c, bit, not1(c, fifo_empty)) for bit in fifo_slots[0]]
    fifo_consumed = [and2(c, bit, fifo_pop_ok) for bit in fifo_head]
    fifo_next_head = [and2(c, bit, fifo_next_nonzero)
                      for bit in fifo_next_slots[0]]

    # count > i for the four slots, valid on the 0..4 domain.
    fifo_gt = [
        not1(c, fifo_empty),
        or2(c, fifo_count[1], fifo_count[2]),
        or2(c, fifo_count[2], and2(c, fifo_count[1], fifo_count[0])),
        fifo_count[2],
    ]
    fifo_flushed = [
        [and2(c, and2(c, bit, fifo_gt[i]), fifo_flush_ok)
         for bit in fifo_slots[i]]
        for i in range(FIFO_DEPTH)]

    c.output("fifo_full", fifo_full)
    c.output("fifo_empty", fifo_empty)
    c.output("fifo_ready", fifo_ready)
    c.output("fifo_busy", fifo_busy)
    c.output("fifo_push_ok", fifo_push_ok)
    c.output("fifo_pop_ok", fifo_pop_ok)
    c.output("fifo_flush_ok", fifo_flush_ok)
    c.output("fifo_overflow", fifo_overflow)
    c.output("fifo_underflow", fifo_underflow)
    c.output("fifo_refused", fifo_refused)
    c.output("fifo_accepted", fifo_accepted)
    c.output("fifo_clear", fifo_clear)
    c.output_bus("fifo_head", fifo_head)
    c.output_bus("fifo_consumed", fifo_consumed)
    c.output_bus("fifo_stored", fifo_stored)
    c.output_bus("fifo_next_count", fifo_next_count)
    c.output_bus("fifo_next_head", fifo_next_head)
    for i, row in enumerate(fifo_next_slots):
        c.output_bus(f"fifo_next_slot{i}_", row)
    for i, row in enumerate(fifo_flushed):
        c.output_bus(f"fifo_flushed{i}_", row)

    # ── one serial line at one logical bit time ───────────────────────────
    ser_out_stage = c.input_bus("ser_out_stage", STAGE_BITS)
    ser_in_stage = c.input_bus("ser_in_stage", STAGE_BITS)
    ser_out_acc = c.input_bus("ser_out_acc", CODE_BITS)
    ser_code = c.input_bus("ser_code", CODE_BITS)
    ser_connected = c.input("ser_connected")
    ser_pulse = c.input("ser_pulse")
    ser_wire = c.input("ser_wire")
    ser_input_pending = c.input("ser_input_pending")
    ser_output_room = c.input("ser_output_room")
    ser_reset = c.input("ser_reset")

    ser_out_idle = _eq(c, ser_out_stage, 0)
    ser_out_stop = _eq(c, ser_out_stage, MAX_OUT_STAGE)
    ser_in_idle = _eq(c, ser_in_stage, 0)
    ser_in_restart = _eq(c, ser_in_stage, MAX_IN_STAGE)
    ser_data_stage = [_eq(c, ser_in_stage, value)
                      for value in range(1, CODE_BITS + 1)]
    ser_mid_range = _or_reduce(c, ser_data_stage)
    ser_would_emit = and2(
        c, and2(c, and2(c, ser_pulse, ser_connected), ser_out_stop),
        not1(c, ser_wire))
    ser_refused = and2(c, ser_would_emit, not1(c, ser_output_room))
    ser_active = and2(
        c, and2(c, and2(c, ser_pulse, ser_connected), not1(c, ser_reset)),
        not1(c, ser_refused))
    ser_clear = or2(c, ser_reset, not1(c, ser_connected))

    ser_start = and2(c, and2(c, ser_active, ser_in_idle), ser_input_pending)
    ser_selected = _or_reduce(c, [
        and2(c, flag, ser_code[index])
        for index, flag in enumerate(ser_data_stage)])
    ser_data_zero = and2(c, and2(c, ser_active, ser_mid_range),
                         not1(c, ser_selected))
    ser_parity_even = not1(c, xor_reduce(c, ser_code))
    ser_parity_drive = and2(
        c, and2(c, ser_active, _eq(c, ser_in_stage, CODE_BITS + 1)),
        ser_parity_even)
    ser_in_bit = _or_reduce(c, (ser_start, ser_data_zero, ser_parity_drive))

    ser_mid_active = and2(c, ser_active,
                          not1(c, or2(c, ser_out_idle, ser_out_stop)))
    ser_set_bit = and2(c, ser_mid_active, ser_wire)
    ser_next_acc = []
    for bit in range(CODE_BITS):
        selected = and2(c, ser_set_bit, _eq(c, ser_out_stage, bit + 1))
        ser_next_acc.append(mux2(c, selected, ser_out_acc[bit], c.one))
    ser_acc_clear = or2(c, ser_clear, and2(
        c, ser_active, and2(c, ser_out_stop, not1(c, ser_wire))))
    ser_next_acc = [mux2(c, ser_acc_clear, bit, c.zero)
                    for bit in ser_next_acc]
    ser_frame_emit = and2(c, ser_would_emit, ser_output_room)
    ser_frame_error = and2(c, and2(c, ser_active, ser_out_stop), ser_wire)
    ser_frame_code = [and2(c, ser_frame_emit, not1(c, bit))
                      for bit in ser_out_acc]

    ser_in_inc, _ = adder(c, ser_in_stage, (c.one,) + (c.zero,) * (STAGE_BITS - 1), c.zero)
    ser_in_mid_active = and2(
        c, ser_active, not1(c, or2(c, ser_in_idle, ser_in_restart)))
    ser_in_step = [mux2(c, ser_in_mid_active, old, bit)
                   for old, bit in zip(ser_in_stage, ser_in_inc)]
    ser_start_value = (c.one,) + (c.zero,) * (STAGE_BITS - 1)
    ser_in_step = [mux2(c, ser_start, old, value)
                   for old, value in zip(ser_in_step, ser_start_value)]
    ser_in_step = [mux2(c, ser_in_restart, old, c.zero)
                   for old in ser_in_step]
    ser_next_in_stage = [
        mux2(c, ser_clear, mux2(c, ser_active, old, step), c.zero)
        for old, step in zip(ser_in_stage, ser_in_step)]

    ser_out_inc, _ = adder(c, ser_out_stage, (c.one,) + (c.zero,) * (STAGE_BITS - 1), c.zero)
    ser_stop_hold = and2(c, and2(c, ser_active, ser_out_stop), ser_wire)
    ser_stop_clear = and2(c, and2(c, ser_active, ser_out_stop), not1(c, ser_wire))
    ser_out_step = [mux2(c, ser_out_idle, bit, wire)
                    for bit, wire in zip(
                        ser_out_inc, (ser_wire,) + (c.zero,) * (STAGE_BITS - 1))]
    ser_out_step = [mux2(c, ser_stop_hold, bit, old)
                    for old, bit in zip(ser_out_stage, ser_out_step)]
    ser_out_step = [mux2(c, ser_stop_clear, bit, c.zero)
                    for bit in ser_out_step]
    ser_next_out_stage = [
        mux2(c, ser_clear, mux2(c, ser_active, old, step), c.zero)
        for old, step in zip(ser_out_stage, ser_out_step)]

    ser_stage_activity = _or_reduce(c, (*ser_out_stage, *ser_in_stage,
                                        ser_input_pending, ser_wire))
    ser_busy = and2(c, ser_connected, ser_stage_activity)
    ser_ready = not1(c, ser_busy)
    ser_irq_bits = [c.zero] * IRQ_BITS
    ser_irq_bits[SERIAL_IRQ_BIT] = and2(c, ser_pulse, not1(c, ser_refused))
    ser_irq_bits[INPUT_START_BIT] = ser_start

    c.output("ser_busy", ser_busy)
    c.output("ser_ready", ser_ready)
    c.output("ser_input_start", ser_start)
    c.output("ser_in_bit", ser_in_bit)
    c.output("ser_frame_emit", ser_frame_emit)
    c.output("ser_frame_error", ser_frame_error)
    c.output("ser_pulse_refused", ser_refused)
    c.output_bus("ser_frame_code", ser_frame_code)
    c.output_bus("ser_next_out_stage", ser_next_out_stage)
    c.output_bus("ser_next_in_stage", ser_next_in_stage)
    c.output_bus("ser_next_out_acc", ser_next_acc)
    c.output_bus("ser_irq_bits", ser_irq_bits)

        # ── paper-reader control at one command ────────────────────────────────
    pap_mode = c.input_bus("pap_mode", 2)
    pap_cmd = c.input_bus("pap_cmd", 3)
    pap_loaded = c.input("pap_loaded")
    pap_ready = c.input("pap_ready")
    pap_data_pending = c.input("pap_data_pending")
    pap_push = c.input("pap_push")
    pap_reset = c.input("pap_reset")

    pap_mode_is = [_eq(c, pap_mode, value) for value in range(4)]
    pap_cmd_stop = _eq(c, pap_cmd, 0)
    pap_cmd_start = _eq(c, pap_cmd, 4)
    pap_cmd_feed = _eq(c, pap_cmd, 5)
    pap_valid = _or_reduce(c, (pap_cmd_stop, pap_cmd_start, pap_cmd_feed))
    pap_device = and2(c, pap_loaded, pap_ready)
    pap_clear = or2(c, pap_reset, not1(c, pap_loaded))
    pap_stop = and2(c, pap_device, pap_cmd_stop)
    pap_start = and2(c, pap_device, pap_cmd_start)
    pap_feed = and2(c, pap_device, pap_cmd_feed)
    pap_refused_feed = and2(c, pap_feed, pap_mode_is[0])
    pap_end_feed = and2(c, pap_feed, pap_mode_is[3])
    pap_clear_reg = and2(c, pap_feed, pap_mode_is[1])
    pap_advance = and2(c, and2(c, pap_feed, pap_mode_is[2]), pap_data_pending)
    pap_eof = and2(c, and2(c, pap_feed, pap_mode_is[2]),
                   not1(c, pap_data_pending))
    pap_irq = and2(c, pap_feed, or2(c, pap_mode_is[1], pap_mode_is[2]))
    pap_ready_out = and2(c, pap_loaded, pap_ready)
    pap_busy = and2(c, pap_ready_out, pap_mode_is[2])
    pap_unsupported = and2(c, pap_device, not1(c, pap_valid))
    pap_refused = _or_reduce(c, (
        not1(c, pap_loaded),
        and2(c, not1(c, pap_ready), not1(c, pap_push)),
        pap_refused_feed,
    ))
    pap_next_mode = []
    for bit, old in enumerate(pap_mode):
        value = mux2(c, pap_stop, old, c.zero)
        value = mux2(c, pap_start, value, c.one if bit == 0 else c.zero)
        value = mux2(c, pap_end_feed, value, c.zero)
        value = mux2(c, pap_clear_reg, value,
                     c.one if bit == 1 else c.zero)
        value = mux2(c, pap_eof, value, c.one)
        pap_next_mode.append(mux2(c, pap_clear, value, c.zero))
    pap_next_ready = mux2(
        c, pap_clear, mux2(c, pap_end_feed, pap_ready, c.zero), c.zero)

    c.output("pap_stop", pap_stop)
    c.output("pap_start", pap_start)
    c.output("pap_feed", pap_feed)
    c.output("pap_refused", pap_refused)
    c.output("pap_refused_feed", pap_refused_feed)
    c.output("pap_unsupported", pap_unsupported)
    c.output("pap_end_feed", pap_end_feed)
    c.output("pap_clear_register", pap_clear_reg)
    c.output("pap_advance", pap_advance)
    c.output("pap_eof", pap_eof)
    c.output("pap_irq", pap_irq)
    c.output("pap_busy", pap_busy)
    c.output("pap_ready", pap_ready_out)
    c.output("pap_next_ready", pap_next_ready)
    c.output_bus("pap_next_mode", pap_next_mode)

    # ── printer command and character event ───────────────────────────────
    prn_cmd = c.input_bus("prn_cmd", 4)
    prn_char = c.input_bus("prn_char", CODE_BITS)
    prn_connected = c.input("prn_connected")
    prn_running = c.input("prn_running")
    prn_feed = c.input("prn_feed")
    prn_pulse = c.input("prn_pulse")
    prn_output_room = c.input("prn_output_room")
    prn_reset = c.input("prn_reset")

    prn_cmd_flush = _eq(c, prn_cmd, 1)
    prn_cmd_start = _eq(c, prn_cmd, 4)
    prn_cmd_stop = _or_reduce(c, [_eq(c, prn_cmd, value)
                                  for value in (2, 8, 10)])
    prn_valid = _or_reduce(c, (prn_cmd_flush, prn_cmd_start, prn_cmd_stop))
    prn_clear = or2(c, prn_reset, not1(c, prn_connected))
    prn_active = and2(c, and2(c, prn_connected, not1(c, prn_reset)),
                      not1(c, prn_pulse))
    prn_start = and2(c, prn_active, prn_cmd_start)
    prn_stop = and2(c, prn_active, prn_cmd_stop)
    prn_flush = and2(c, prn_active, prn_cmd_flush)
    prn_flush_ok = and2(c, prn_flush, prn_output_room)
    prn_overflow = and2(c, prn_flush, not1(c, prn_output_room))
    prn_unsupported = and2(c, prn_active, not1(c, prn_valid))
    prn_char_last = _eq(c, prn_char, MAX_CHARACTER)
    prn_pulse_active = and2(c, and2(c, prn_pulse, prn_connected), prn_running)
    prn_char_inc = and2(c, prn_pulse_active, not1(c, prn_char_last))
    prn_char_zero = and2(c, prn_pulse_active, prn_char_last)
    prn_refused = _or_reduce(c, (
        not1(c, prn_connected),
        and2(c, prn_pulse, not1(c, prn_running)),
    ))
    prn_busy = and2(c, prn_connected, prn_running)
    prn_ready = and2(c, prn_connected, not1(c, prn_running))

    prn_char_inc_bus, _ = adder(
        c, prn_char, (c.one,) + (c.zero,) * (CODE_BITS - 1), c.zero)
    prn_next_char = [mux2(c, prn_char_inc, old, new)
                     for new, old in zip(prn_char_inc_bus, prn_char)]
    prn_next_char = [mux2(c, prn_char_zero, bit, c.zero)
                     for bit in prn_next_char]
    prn_next_char = [mux2(c, prn_clear, bit, c.zero)
                     for bit in prn_next_char]
    prn_next_running = mux2(c, prn_clear,
                            mux2(c, prn_start,
                                 mux2(c, prn_stop, prn_running, c.zero),
                                 c.one), c.zero)
    prn_feed_next = mux2(
        c, prn_char_inc, prn_feed, mux2(c, prn_feed, prn_feed, c.zero))
    prn_feed_next = mux2(c, or2(c, prn_start, prn_flush),
                         prn_feed_next, c.one)
    prn_feed_next = mux2(c, prn_clear, prn_feed_next, c.zero)

    c.output("prn_start", prn_start)
    c.output("prn_stop", prn_stop)
    c.output("prn_flush", prn_flush)
    c.output("prn_flush_ok", prn_flush_ok)
    c.output("prn_overflow", prn_overflow)
    c.output("prn_unsupported", prn_unsupported)
    c.output("prn_refused", prn_refused)
    c.output("prn_char_interrupt", prn_char_inc)
    c.output("prn_zero_interrupt", prn_char_zero)
    c.output("prn_busy", prn_busy)
    c.output("prn_ready", prn_ready)
    c.output("prn_next_running", prn_next_running)
    c.output("prn_next_feed", prn_feed_next)
    c.output_bus("prn_next_char", prn_next_char)
    return c


def resources(circuit=None):
    """Resource view of a fresh circuit (or a supplied one), in KR1554LA3 units."""
    circuit = build_circuit() if circuit is None else circuit
    if not isinstance(circuit, Circuit):
        raise TypeError("circuit must be a netlist.Circuit")
    raw = circuit.resources()
    return {
        "nand_gates": raw["nand_gates"],
        "packages": raw["quad_nand_packages"],
        "quad_nand_packages": raw["quad_nand_packages"],
        "depth": raw["max_logic_depth"],
        "max_logic_depth": raw["max_logic_depth"],
        "unused_nand_sections": raw["unused_nand_sections"],
        "part": PART,
        "sections_per_package": SECTIONS_PER_PACKAGE,
        "max_internal_input_loads": raw["max_internal_input_loads"],
        "scope": ("functional four-NAND package allocation, not an "
                  "electrically qualified inventory"),
    }


def make_inputs(*, fifo_slots=(), fifo_data=0, fifo_count=None,
                fifo_push=0, fifo_pop=0, fifo_flush=0, fifo_reset=0,
                fifo_connected=1, fifo_parity=0,
                ser_connected=0, ser_pulse=0, ser_wire=0,
                ser_out_stage=0, ser_in_stage=0, ser_out_acc=0, ser_code=0,
                ser_input_pending=0, ser_output_room=1, ser_reset=0,
                pap_loaded=0, pap_ready=0, pap_mode=0, pap_cmd=0,
                pap_data_pending=0, pap_push=0, pap_reset=0,
                prn_connected=0, prn_running=0, prn_feed=0, prn_cmd=0,
                prn_pulse=0, prn_char=0, prn_output_room=1, prn_reset=0,
                x_level=None, z_level=None):
    """Complete, validated input map, including optional X/Z injection."""
    slots = check_slots(fifo_slots)
    count = len(slots) if fifo_count is None else _check_int(
        fifo_count, "fifo_count", 0, MAX_COUNT, UnsupportedFifoState)
    if fifo_count is not None and count != len(slots):
        raise UnsupportedFifoState("fifo_count disagrees with the slot domain")
    fifo_data = _check_int(fifo_data, "fifo_data", 0, 255, UnsupportedFifoState)
    for flag in (fifo_push, fifo_pop, fifo_flush, fifo_reset,
                 fifo_connected, fifo_parity):
        check_bit("fifo flag", flag)
    if fifo_push + fifo_pop + fifo_flush + fifo_reset > 1:
        raise UnsupportedConsoleIoVector("FIFO operations are exclusive")
    ser_out_stage = _check_int(ser_out_stage, "ser_out_stage", 0, MAX_OUT_STAGE)
    ser_in_stage = _check_int(ser_in_stage, "ser_in_stage", 0, MAX_IN_STAGE)
    ser_out_acc = _check_int(ser_out_acc, "ser_out_acc", 0, (1 << CODE_BITS) - 1)
    ser_code = _check_int(ser_code, "ser_code", 0, (1 << CODE_BITS) - 1)
    for flag in (ser_connected, ser_pulse, ser_wire, ser_input_pending,
                 ser_output_room, ser_reset):
        check_bit("serial flag", flag)
    pap_mode = _check_int(pap_mode, "pap_mode", 0, 3)
    pap_cmd = _check_int(pap_cmd, "pap_cmd", 0, 7)
    for flag in (pap_loaded, pap_ready, pap_data_pending, pap_push, pap_reset):
        check_bit("paper flag", flag)
    prn_cmd = _check_int(prn_cmd, "prn_cmd", 0, 15)
    prn_char = _check_int(prn_char, "prn_char", 0, MAX_CHARACTER)
    for flag in (prn_connected, prn_running, prn_feed, prn_pulse,
                 prn_output_room, prn_reset):
        check_bit("printer flag", flag)

    inputs = {}
    inputs.update(bus_inputs("fifo_data", FIFO_WIDTH, fifo_data))
    inputs.update(bus_inputs("fifo_count", COUNT_BITS, count))
    for i in range(FIFO_DEPTH):
        inputs.update(bus_inputs(f"fifo_slot{i}_", FIFO_WIDTH,
                                 slots[i] if i < len(slots) else 0))
    inputs.update({
        "fifo_push": fifo_push, "fifo_pop": fifo_pop,
        "fifo_flush": fifo_flush, "fifo_reset": fifo_reset,
        "fifo_connected": fifo_connected, "fifo_parity": fifo_parity,
    })
    inputs.update(bus_inputs("ser_out_stage", STAGE_BITS, ser_out_stage))
    inputs.update(bus_inputs("ser_in_stage", STAGE_BITS, ser_in_stage))
    inputs.update(bus_inputs("ser_out_acc", CODE_BITS, ser_out_acc))
    inputs.update(bus_inputs("ser_code", CODE_BITS, ser_code))
    inputs.update({
        "ser_connected": ser_connected, "ser_pulse": ser_pulse,
        "ser_wire": ser_wire, "ser_input_pending": ser_input_pending,
        "ser_output_room": ser_output_room, "ser_reset": ser_reset,
    })
    inputs.update(bus_inputs("pap_mode", 2, pap_mode))
    inputs.update(bus_inputs("pap_cmd", 3, pap_cmd))
    inputs.update({
        "pap_loaded": pap_loaded, "pap_ready": pap_ready,
        "pap_data_pending": pap_data_pending, "pap_push": pap_push,
        "pap_reset": pap_reset,
    })
    inputs.update(bus_inputs("prn_cmd", 4, prn_cmd))
    inputs.update(bus_inputs("prn_char", CODE_BITS, prn_char))
    inputs.update({
        "prn_connected": prn_connected, "prn_running": prn_running,
        "prn_feed": prn_feed, "prn_pulse": prn_pulse,
        "prn_output_room": prn_output_room, "prn_reset": prn_reset,
    })

    if x_level is not None and z_level is not None:
        raise UnsupportedConsoleIoVector("use either x_level or z_level")
    for name, level in (("x_level", "X"), ("z_level", "Z")):
        target = x_level if name == "x_level" else z_level
        if target is None:
            continue
        if not isinstance(target, str) or target not in inputs:
            raise UnsupportedConsoleIoVector(f"unknown input to drive: {target!r}")
        inputs[target] = level
    return inputs


def _snapshot(outputs):
    snapshot = {}
    for name, level in outputs.items():
        if level is Logic.ONE:
            snapshot[name] = 1
        elif level is Logic.ZERO:
            snapshot[name] = 0
        else:
            raise UnsupportedConsoleIoVector(
                f"output {name} is not binary: {level!r}")
    return snapshot


def probe_raw(inputs, circuit=None):
    """Evaluate a complete input map; X/Z outputs cause an explicit refusal."""
    circuit = build_circuit() if circuit is None else circuit
    if not isinstance(circuit, Circuit):
        raise TypeError("circuit must be a netlist.Circuit")
    if set(inputs) != set(make_inputs()):
        raise UnsupportedConsoleIoVector("input map does not match the circuit")
    return _snapshot(circuit.evaluate(inputs))


def _fields(snapshot, prefix):
    return {name[len(prefix):]: value for name, value in snapshot.items()
            if name.startswith(prefix)}


def probe_fifo(circuit=None, **inputs):
    return _fields(probe_raw(make_inputs(**inputs), circuit=circuit), "fifo_")


def probe_serial(circuit=None, **inputs):
    return _fields(probe_raw(make_inputs(**inputs), circuit=circuit), "ser_")


def probe_paper(circuit=None, **inputs):
    return _fields(probe_raw(make_inputs(**inputs), circuit=circuit), "pap_")


def probe_printer(circuit=None, **inputs):
    return _fields(probe_raw(make_inputs(**inputs), circuit=circuit), "prn_")


def _console_input_view(block, channel):
    if not isinstance(block, ConsoleIo):
        raise TypeError("block must be a ConsoleIo")
    if type(channel) is not int or channel not in (0, 1):
        raise IndexError("Console channel must be in 0..1")
    state = block._consoles[channel]
    return {
        "fifo_slots": tuple(state.input),
        "fifo_connected": int(state.connected),
    }


def probe_console_io(block, channel=0, circuit=None, **overrides):
    """Read a caller-owned console FIFO without mutating it."""
    inputs = _console_input_view(block, channel)
    inputs.update(overrides)
    return probe_fifo(circuit=circuit, **inputs)


def _serial_line_view(block, line):
    if not isinstance(block, ConsoleIo):
        raise TypeError("block must be a ConsoleIo")
    line = _check_serial_line(line)
    state = block._serial_lines[line - 1]
    mask = 1 << (24 - line)
    return {
        "ser_connected": int(state.connected),
        "ser_out_stage": state.output_stage,
        "ser_in_stage": state.input_stage,
        "ser_out_acc": state.output & ((1 << CODE_BITS) - 1),
        "ser_wire": int((block._serial_out & mask) != 0),
        "ser_input_pending": int(bool(state.input)),
        "ser_code": (state.input[0] if state.input and state.input_stage == 0
                     else state.input_byte),
    }


def probe_serial_line(block, line=1, circuit=None, **overrides):
    """Read a caller-owned serial line at a stable bit boundary."""
    inputs = _serial_line_view(block, line)
    inputs.update(overrides)
    return probe_serial(circuit=circuit, **inputs)


def _bits(value, prefix, width):
    return {f"{prefix}{i}": (value >> i) & 1 for i in range(width)}


def _fifo_expected(before, after, *, push=0, pop=0, flush=0, connected=1,
                   parity=0, data=0):
    """Canonical boundary facts expressed in FIFO output fields."""
    before, after = check_slots(before), check_slots(after)
    full = len(before) == FIFO_DEPTH
    empty = not before
    push_ok = int(bool(push and connected and not full))
    pop_ok = int(bool(pop and connected and not empty))
    flush_ok = int(bool(flush and connected))
    overflow = int(bool(push and connected and full))
    underflow = int(bool(pop and (not connected or empty)))
    other = int(bool((push or pop or flush) and not connected))
    expected = {
        "fifo_full": int(full),
        "fifo_empty": int(empty),
        "fifo_ready": int(bool(connected and not full)),
        "fifo_busy": int(bool(connected and full)),
        "fifo_push_ok": push_ok,
        "fifo_pop_ok": pop_ok,
        "fifo_flush_ok": flush_ok,
        "fifo_overflow": overflow,
        "fifo_underflow": underflow,
        "fifo_refused": int(bool(overflow or underflow or other)),
        "fifo_accepted": int(bool(push_ok or pop_ok or flush_ok)),
        "fifo_clear": int(bool(not connected or flush_ok)),
    }
    expected.update(_bits(before[0] if before else 0, "fifo_head", FIFO_WIDTH))
    expected.update(_bits(before[0] if pop_ok else 0,
                          "fifo_consumed", FIFO_WIDTH))
    expected.update(_bits(data | (((data & 0x7F).bit_count() & 1) << 7)
                          if parity else data, "fifo_stored", FIFO_WIDTH))
    expected.update(_bits(after[0] if after else 0,
                          "fifo_next_head", FIFO_WIDTH))
    expected.update(_bits(len(after), "fifo_next_count", COUNT_BITS))
    for i in range(FIFO_DEPTH):
        value_after = after[i] if i < len(after) else 0
        value_before = before[i] if i < len(before) else 0
        expected.update(_bits(value_after, f"fifo_next_slot{i}_", FIFO_WIDTH))
        expected.update(_bits(value_before if flush_ok else 0,
                              f"fifo_flushed{i}_", FIFO_WIDTH))
    return expected


class ConsoleIoNetlist:
    """Observe-only comparison of the NAND graph with a private ConsoleIo."""

    def __init__(self):
        self.circuit = build_circuit()
        self._io = ConsoleIo(
            console_input_capacity=FIFO_DEPTH,
            console_output_capacity=FIFO_DEPTH,
            serial_input_capacity=FIFO_DEPTH,
            serial_output_capacity=FIFO_DEPTH,
            printer_output_capacity=FIFO_DEPTH,
        )
        self._compared = 0
        self._mismatches = []
        self._cases = []
        self.last_inputs = None
        self.last_outputs = None

    # --------------------------------------------------------------- helpers
    def reset(self):
        """Clear observations and reset the private canonical block."""
        before = self.state()
        self._io.reset()
        inputs = make_inputs(fifo_reset=1, ser_reset=1, pap_reset=1,
                             prn_reset=1)
        expected = {
            "fifo_clear": 1, "fifo_ready": 0, "fifo_busy": 0,
            "fifo_accepted": 0, "fifo_push_ok": 0, "fifo_pop_ok": 0,
            "fifo_flush_ok": 0, "fifo_overflow": 0, "fifo_underflow": 0,
            "fifo_refused": 0,
            "ser_busy": 0, "ser_ready": 1, "ser_in_bit": 0,
            "ser_frame_emit": 0, "ser_frame_error": 0,
            "ser_pulse_refused": 0, "ser_input_start": 0,
            "pap_next_ready": 0, "pap_ready": 0, "pap_busy": 0,
            "pap_start": 0, "pap_feed": 0, "pap_irq": 0,
            "prn_next_running": 0, "prn_next_feed": 0, "prn_busy": 0,
            "prn_ready": 0, "prn_start": 0, "prn_flush": 0,
        }
        for name, width in (("fifo_next_count", COUNT_BITS),
                            ("fifo_next_head", FIFO_WIDTH),
                            ("fifo_head", FIFO_WIDTH),
                            ("fifo_consumed", FIFO_WIDTH),
                            ("fifo_stored", FIFO_WIDTH),
                            ("ser_next_out_stage", STAGE_BITS),
                            ("ser_next_in_stage", STAGE_BITS),
                            ("ser_next_out_acc", CODE_BITS),
                            ("ser_frame_code", CODE_BITS),
                            ("pap_next_mode", 2),
                            ("prn_next_char", CODE_BITS),
                            ("ser_irq_bits", IRQ_BITS)):
            expected.update(_bits(0, name, width))
        for i in range(FIFO_DEPTH):
            expected.update(_bits(0, f"fifo_next_slot{i}_", FIFO_WIDTH))
            expected.update(_bits(0, f"fifo_flushed{i}_", FIFO_WIDTH))
        return self._record("reset", "reset", "cleared", inputs, expected, {
            "state_before": before,
            "state_after": self.state(),
        })

    def state(self):
        """Read-only view of the private canonical block."""
        io = self._io
        return {
            "consoles": [
                {
                    "connected": int(state.connected),
                    "input": tuple(state.input),
                    "output": tuple(state.output),
                }
                for state in io._consoles
            ],
            "paper": [
                {
                    "loaded": state.data is not None,
                    "data": tuple(state.data) if state.data else (),
                    "mode": state.mode,
                    "register": state.register,
                    "ready": int(state.ready),
                }
                for state in io._paper_readers
            ],
            "printers": [
                {
                    "connected": int(state.connected),
                    "running": int(state.running),
                    "character": state.character,
                    "feed": state.feed,
                    "output": tuple(state.output),
                }
                for state in io._printers
            ],
            "serial": {
                "output_register": io._serial_out,
                "input_register": io._serial_in,
                "frames": tuple(io._serial_output),
                "framing_errors": tuple(io.serial_framing_errors),
                "idle": int(io.serial_idle),
                "lines": [
                    {
                        "connected": int(line.connected),
                        "input": tuple(line.input),
                        "output_stage": line.output_stage,
                        "input_stage": line.input_stage,
                        "output": line.output,
                    }
                    for line in io._serial_lines
                ],
            },
            "interrupts": io.interrupts,
            "interrupt_mask": io.interrupt_mask,
        }

    def probe(self):
        """Read the canonical console input FIFO through the NAND graph."""
        return probe_console_io(self._io, circuit=self.circuit)

    def resources(self):
        return resources(self.circuit)

    def _record(self, case, operation, outcome, inputs, expected, extra=None):
        raw = self.circuit.evaluate(inputs)
        self.last_inputs = inputs
        self.last_outputs = raw
        observed = _snapshot(raw)
        fields = {}
        for field, want in expected.items():
            if field not in observed:
                raise UnsupportedConsoleIoVector(f"unknown field: {field}")
            got = observed[field]
            fields[field] = {"expected": want, "observed": got}
            self._compared += 1
            if want != got:
                self._mismatches.append({
                    "index": len(self._mismatches),
                    "case": case,
                    "operation": operation,
                    "outcome": outcome,
                    "field": field,
                    "expected": want,
                    "observed": got,
                })
        record = {
            "index": len(self._cases),
            "case": case,
            "operation": operation,
            "outcome": outcome,
            "fields": fields,
        }
        if extra:
            record.update(extra)
        self._cases.append(record)
        return record

    def _compare_values(self, case, operation, expected, observed,
                        outcome="compared"):
        fields = {}
        for field, want in expected.items():
            got = observed[field]
            fields[field] = {"expected": want, "observed": got}
            self._compared += 1
            if want != got:
                self._mismatches.append({
                    "index": len(self._mismatches),
                    "case": case,
                    "operation": operation,
                    "outcome": outcome,
                    "field": field,
                    "expected": want,
                    "observed": got,
                })
        record = {
            "index": len(self._cases),
            "case": case,
            "operation": operation,
            "outcome": outcome,
            "fields": fields,
        }
        self._cases.append(record)
        return record

    # -------------------------------------------------------------- consoles
    def console_connect(self, channel, connected=True):
        if type(connected) is not bool:
            raise TypeError("connected must be bool")
        before = self.state()
        self._io.connect_console(channel, connected)
        inputs = make_inputs(fifo_slots=tuple(self._io._consoles[channel].input),
                             fifo_connected=int(connected))
        expected = _fifo_expected((), (), connected=int(connected))
        return self._record(f"console_connect:{channel}:{int(connected)}",
                            "console.connect", "attached" if connected else "detached",
                            inputs, expected,
                            {"channel": channel, "state_before": before,
                             "state_after": self.state()})

    def console_input(self, channel, code):
        io = self._io
        if type(channel) is not int or channel not in (0, 1):
            raise IndexError("Console channel must be in 0..1")
        _check_int(code, "seven_bit_code", 0, 127, ValueError)
        state = io._consoles[channel]
        before = tuple(state.input)
        connected = int(state.connected)
        stored = None
        try:
            stored = io.push_console_input(channel, code)
        except (ConsoleIoError, BufferOverflow) as error:
            outcome = "refused"
            reason = str(error)
        else:
            outcome = "accepted"
            reason = None
        after = tuple(state.input)
        inputs = make_inputs(fifo_slots=before, fifo_data=code, fifo_push=1,
                             fifo_connected=connected, fifo_parity=1)
        expected = _fifo_expected(before, after, push=1,
                                  connected=connected, parity=1, data=code)
        extra = {"channel": channel, "code": code, "stored": stored,
                 "state_after": self.state()}
        if reason is not None:
            extra["canonical_refusal"] = reason
        return self._record(f"console_in:{channel}:{code}", "console.input",
                            outcome, inputs, expected, extra)

    def console_read(self, channel):
        io = self._io
        state = io._consoles[channel]
        before = tuple(state.input)
        connected = int(state.connected)
        value = io.read_port(PORT_READ_CONSOLE[channel])
        after = tuple(state.input)
        inputs = make_inputs(fifo_slots=before, fifo_pop=1,
                             fifo_connected=connected)
        expected = _fifo_expected(before, after, pop=1, connected=connected)
        return self._record(f"console_read:{channel}", "console.read",
                            "consumed" if after != before or value else "empty",
                            inputs, expected,
                            {"channel": channel, "value": value,
                             "state_after": self.state()})

    def console_write(self, channel, value):
        io = self._io
        state = io._consoles[channel]
        before = tuple(state.output)
        connected = int(state.connected)
        code = value & 127
        accepted = None
        try:
            accepted = io.write_port(PORT_WRITE_CONSOLE[channel], value)
        except ConsoleIoError as error:
            outcome, reason = "refused", str(error)
        else:
            outcome, reason = "accepted", None
        after = tuple(state.output)
        inputs = make_inputs(fifo_slots=before, fifo_data=code, fifo_push=1,
                             fifo_connected=connected)
        expected = _fifo_expected(before, after, push=1,
                                  connected=connected, data=code)
        extra = {"channel": channel, "value": value, "accepted": accepted,
                 "state_after": self.state()}
        if reason is not None:
            extra["canonical_refusal"] = reason
        return self._record(f"console_out:{channel}:{code}", "console.write",
                            outcome, inputs, expected, extra)

    def console_drain(self, channel):
        io = self._io
        state = io._consoles[channel]
        before = tuple(state.output)
        value = io.drain_console_output(channel)
        after = tuple(state.output)
        inputs = make_inputs(fifo_slots=before, fifo_flush=1,
                             fifo_connected=int(state.connected))
        expected = _fifo_expected(before, after, flush=1,
                                  connected=int(state.connected))
        return self._record(f"console_drain:{channel}", "console.drain",
                            "drained", inputs, expected,
                            {"channel": channel, "value": value,
                             "state_after": self.state()})

        # --------------------------------------------------------- paper reader
    def paper_load(self, reader, holes):
        io = self._io
        if type(reader) is not int or reader not in (0, 1):
            raise IndexError("Paper reader must be in 0..1")
        if len(holes) > FIFO_DEPTH:
            raise UnsupportedConsoleIoVector(
                f"tape image longer than {FIFO_DEPTH} bytes is refused")
        count = io.load_paper_tape(reader, holes)
        state = io._paper_readers[reader]
        inputs = make_inputs(pap_loaded=1, pap_ready=1, pap_push=1,
                             pap_data_pending=int(bool(holes)))
        expected = {
            "pap_ready": 1, "pap_busy": 0, "pap_next_ready": 1,
            "pap_refused": 0, "pap_unsupported": 0,
        }
        expected.update(_bits(0, "pap_next_mode", 2))
        return self._record(f"paper_load:{reader}", "paper.load", "loaded",
                            inputs, expected,
                            {"reader": reader, "bytes": count,
                             "state_after": self.state()})

    def paper_control(self, reader, command):
        io = self._io
        if type(reader) is not int or reader not in (0, 1):
            raise IndexError("Paper reader must be in 0..1")
        _check_int(command, "command", 0, 7)
        state = io._paper_readers[reader]
        before = tuple(state.data) if state.data else ()
        mode, ready, loaded = state.mode, int(state.ready), state.data is not None
        irq_bit = PAPER_DONE[reader]
        irq_before = bool(io.interrupts & irq_bit)
        io.acknowledge_interrupts(0)
        value = None
        refusal = None
        try:
            value = io.paper_control(reader, command)
        except DeviceRefused as error:
            outcome, refusal = "refused", str(error)
        except ConsoleIoError as error:
            outcome, refusal = "unsupported", str(error)
        else:
            outcome = "executed"
        after = tuple(state.data) if state.data else ()
        advanced = int(len(after) < len(before))
        inputs = make_inputs(
            fifo_slots=before, fifo_pop=advanced, fifo_connected=1,
            pap_loaded=int(loaded), pap_ready=ready, pap_mode=mode,
            pap_cmd=command, pap_data_pending=int(bool(before)))
        accepted = int(refusal is None)
        executed_feed = int(bool(command == 5 and loaded and ready))
        expected = _fifo_expected(before, after, pop=advanced, connected=1)
        expected.update({
            "pap_ready": int(loaded and ready),
            "pap_busy": int(bool(loaded and ready and mode == 2)),
            "pap_stop": int(accepted and command == 0 and loaded and ready),
            "pap_start": int(accepted and command == 4 and loaded and ready),
            "pap_feed": executed_feed,
            "pap_refused": int(refusal is not None and outcome == "refused"),
            "pap_unsupported": int(outcome == "unsupported"),
            "pap_refused_feed": int(bool(executed_feed and mode == 0)),
            "pap_next_ready": int(state.ready),
            "pap_irq": int(bool(io.interrupts & irq_bit)),
            "pap_advance": advanced,
            "pap_clear_register": int(bool(executed_feed and mode == 1)),
            "pap_end_feed": int(bool(executed_feed and mode == 3)),
            "pap_eof": int(bool(executed_feed and mode == 2 and not before)),
        })
        expected.update(_bits(state.mode, "pap_next_mode", 2))
        extra = {
            "reader": reader, "command": command, "register": value,
            "state_after": self.state(),
        }
        if refusal is not None:
            extra["canonical_refusal"] = refusal
        return self._record(f"paper_ctrl:{reader}:{command}",
                            "paper.control", outcome, inputs, expected, extra)

    # ------------------------------------------------------------- printer
    def printer_connect(self, printer, connected=True):
        if type(connected) is not bool:
            raise TypeError("connected must be bool")
        self._io.connect_printer(printer, connected)
        inputs = make_inputs(prn_connected=int(connected))
        expected = {
            "prn_ready": int(connected), "prn_busy": 0,
            "prn_next_running": 0, "prn_next_feed": 0,
            "prn_refused": 0,
        }
        expected.update(_bits(0, "prn_next_char", CODE_BITS))
        return self._record(f"printer_connect:{printer}:{int(connected)}",
                            "printer.connect",
                            "attached" if connected else "detached",
                            inputs, expected,
                            {"printer": printer, "state_after": self.state()})

    def _printer_fifo(self, case, before_lines, after_lines):
        """Compare only the abstract one-cell-per-line queue boundary."""
        before = (0,) * len(before_lines)
        after = (0,) * len(after_lines)
        inputs = make_inputs(fifo_slots=before)
        if len(after) > len(before):
            inputs = make_inputs(fifo_slots=before, fifo_data=0, fifo_push=1)
            expected = _fifo_expected(before, after, push=1, connected=1)
        elif len(after) < len(before):
            inputs = make_inputs(fifo_slots=before, fifo_flush=1)
            expected = _fifo_expected(before, after, flush=1, connected=1)
        else:
            expected = _fifo_expected(before, after, connected=1)
        return self._record(case, "printer.fifo", "compared", inputs, expected)

    def printer_control(self, printer, command):
        io = self._io
        printer = _check_printer(printer)
        state = io._printers[printer]
        before_lines = tuple(state.output)
        before = (state.connected, state.running, state.feed,
                  state.character)
        room = int(len(before_lines) < FIFO_DEPTH)
        value = None
        refusal = None
        overflow = False
        try:
            value = io.printer_control(printer, command)
        except BufferOverflow as error:
            outcome, refusal, overflow = "overflow", str(error), True
        except DeviceRefused as error:
            outcome, refusal = "refused", str(error)
        except ConsoleIoError as error:
            outcome, refusal = "unsupported", str(error)
        else:
            outcome = "executed"
        after_lines = tuple(state.output)
        inputs = make_inputs(prn_connected=int(before[0]),
                             prn_running=int(before[1]), prn_feed=int(before[2]),
                             prn_char=before[3], prn_cmd=command,
                             prn_output_room=room)
        accepted = int(refusal is None)
        executed = int(bool(command in (1, 4, 2, 8, 10) and before[0]))
        expected = {
            "prn_start": int(bool(executed and command == 4)),
            "prn_stop": int(bool(executed and command in (2, 8, 10))),
            "prn_flush": int(bool(executed and command == 1)),
            "prn_flush_ok": int(bool(executed and command == 1 and room)),
            "prn_overflow": int(overflow),
            "prn_unsupported": int(outcome == "unsupported"),
            "prn_refused": int(not before[0]),
            "prn_char_interrupt": 0, "prn_zero_interrupt": 0,
            "prn_next_running": int(state.running),
            "prn_next_feed": int(state.feed),
            "prn_busy": int(bool(before[0] and before[1])),
            "prn_ready": int(bool(before[0] and not before[1])),
        }
        expected.update(_bits(state.character, "prn_next_char", CODE_BITS))
        extra = {
            "printer": printer, "command": command, "line": value,
            "state_after": self.state(),
        }
        if refusal is not None:
            extra["canonical_refusal"] = refusal
        record = self._record(f"printer_ctrl:{printer}:{command}",
                              "printer.control", outcome, inputs, expected, extra)
        self._printer_fifo(f"printer_ctrl:{printer}:{command}:fifo",
                           before_lines, after_lines)
        return record

    def printer_pulse(self, printer):
        io = self._io
        printer = _check_printer(printer)
        state = io._printers[printer]
        before_character = state.character
        before_feed = state.feed
        connected, running = int(state.connected), int(state.running)
        char_bit = PRINTER_CHARACTER[printer]
        zero_bit = PRINTER_ZERO[printer]
        char_before = bool(io.interrupts & char_bit)
        zero_before = bool(io.interrupts & zero_bit)
        io.acknowledge_interrupts(0)
        value = None
        refusal = None
        try:
            value = io.pulse_printer_character(printer)
        except DeviceRefused as error:
            outcome, refusal = "refused", str(error)
        else:
            outcome = "executed"
        inputs = make_inputs(prn_connected=connected, prn_running=running,
                             prn_feed=before_feed, prn_char=before_character,
                             prn_pulse=1)
        expected = {
            "prn_next_feed": state.feed,
            "prn_next_running": int(state.running),
            "prn_char_interrupt": int(bool(io.interrupts & char_bit)),
            "prn_zero_interrupt": int(bool(io.interrupts & zero_bit)),
            "prn_refused": int(refusal is not None),
            "prn_busy": int(bool(connected and running)),
            "prn_ready": int(bool(connected and not running)),
            "prn_start": 0, "prn_stop": 0, "prn_flush": 0,
            "prn_flush_ok": 0, "prn_overflow": 0, "prn_unsupported": 0,
        }
        expected.update(_bits(state.character, "prn_next_char", CODE_BITS))
        extra = {"printer": printer, "character": value,
                 "state_after": self.state()}
        if refusal is not None:
            extra["canonical_refusal"] = refusal
        return self._record(f"printer_pulse:{printer}", "printer.pulse",
                            outcome, inputs, expected, extra)

    def printer_drain(self, printer):
        io = self._io
        printer = _check_printer(printer)
        before = tuple(io._printers[printer].output)
        value = io.drain_printer_output(printer)
        after = tuple(io._printers[printer].output)
        self._printer_fifo(f"printer_drain:{printer}", before, after)
        return self._compare_values(
            f"printer_drain:{printer}:value", "printer.drain",
            {"lines": len(before)}, {"lines": len(value)}, outcome="drained")

    # --------------------------------------------------------------- serial
    def serial_connect(self, line, connected=True):
        if type(connected) is not bool:
            raise TypeError("connected must be bool")
        self._io.connect_serial_line(line, connected)
        self._io.set_interrupt_mask(SERIAL_INTERRUPT | SERIAL_INPUT_START)
        inputs = make_inputs(**_serial_line_view(self._io, line))
        expected = {
            "ser_busy": int(not self._io.serial_idle),
            "ser_ready": int(self._io.serial_idle),
            "ser_in_bit": 0,
            "ser_input_start": 0, "ser_frame_emit": 0,
        }
        for name, width in (("ser_next_out_stage", STAGE_BITS),
                            ("ser_next_in_stage", STAGE_BITS),
                            ("ser_next_out_acc", CODE_BITS)):
            expected.update(_bits(0, name, width))
        return self._record(f"serial_connect:{line}:{int(connected)}",
                            "serial.connect",
                            "attached" if connected else "detached",
                            inputs, expected,
                            {"line": line, "state_after": self.state()})

    def serial_push(self, line, codes):
        """One FIFO push per seven-bit code; the caller supplies the codes."""
        line = _check_serial_line(line)
        if isinstance(codes, (str, bytes)):
            raise TypeError("serial codes must be integers")
        try:
            values = tuple(codes)
        except TypeError as error:
            raise TypeError("serial codes must be iterable") from error
        records = []
        for code in values:
            io = self._io
            state = io._serial_lines[line - 1]
            before = tuple(state.input)
            connected = int(state.connected)
            try:
                io.push_serial_input(line, (code,))
            except ConsoleIoError as error:
                outcome, reason = "refused", str(error)
            else:
                outcome, reason = "accepted", None
            after = tuple(state.input)
            inputs = make_inputs(fifo_slots=before, fifo_data=code,
                                 fifo_push=1, fifo_connected=connected)
            expected = _fifo_expected(before, after, push=1,
                                      connected=connected, data=code)
            extra = {"line": line, "code": code, "state_after": self.state()}
            if reason is not None:
                extra["canonical_refusal"] = reason
            records.append(self._record(
                f"serial_push:{line}:{code}", "serial.input", outcome,
                inputs, expected, extra))
        return records

    def serial_write(self, value, line=1):
        io = self._io
        _check_int(value, "value", 0, (1 << 48) - 1, ValueError)
        accepted = io.write_port(PORT_WRITE_SERIAL_OUTPUT, value)
        inputs = make_inputs(**_serial_line_view(io, line))
        expected = {
            "ser_busy": int(not io.serial_idle),
            "ser_ready": int(io.serial_idle),
            "ser_in_bit": 0, "ser_frame_emit": 0, "ser_frame_error": 0,
            "ser_input_start": 0,
        }
        return self._record(f"serial_write:{value & 0xFFFFFF}", "serial.write",
                            "written", inputs, expected,
                            {"line": line, "register": accepted,
                             "state_after": self.state()})

    def serial_pulse(self):
        io = self._io
        io.set_interrupt_mask(SERIAL_INTERRUPT | SERIAL_INPUT_START)
        lines = [index + 1 for index, line in enumerate(io._serial_lines)
                 if line.connected]
        line = lines[0] if lines else 1
        view = _serial_line_view(io, line)
        idle_before = int(io.serial_idle)
        before_frames = tuple(io._serial_output)
        before_errors = tuple(io.serial_framing_errors)
        # Acknowledgement before the pulse makes the graph's single-pulse
        # interrupt vector comparable with the canonical pending register.
        io.acknowledge_interrupts(0)
        refused = None
        try:
            io.pulse_serial_clock()
        except BufferOverflow as error:
            outcome, refused = "refused", str(error)
        else:
            outcome = "pulsed"
        state = io._serial_lines[line - 1]
        after = _serial_line_view(io, line)
        emitted = tuple(io._serial_output)[len(before_frames):]
        frame_code = emitted[0][1] if emitted and emitted[0][0] == line else 0
        mask = 1 << (24 - line)
        inputs = make_inputs(**view)
        inputs["ser_pulse"] = 1
        inputs["ser_output_room"] = int(len(before_frames) < FIFO_DEPTH)
        expected = {
            "ser_busy": int(not idle_before),
            "ser_ready": idle_before,
            "ser_in_bit": int(bool(io._serial_in & mask)),
            "ser_input_start": int(bool(io.interrupts & SERIAL_INPUT_START)),
            "ser_frame_emit": int(bool(emitted)),
            "ser_frame_error": int(len(io.serial_framing_errors)
                                   > len(before_errors)),
            "ser_pulse_refused": int(refused is not None),
        }
        expected.update(_bits(state.output_stage, "ser_next_out_stage",
                              STAGE_BITS))
        expected.update(_bits(state.input_stage, "ser_next_in_stage",
                              STAGE_BITS))
        expected.update(_bits(state.output & ((1 << CODE_BITS) - 1),
                              "ser_next_out_acc", CODE_BITS))
        expected.update(_bits(frame_code, "ser_frame_code", CODE_BITS))
        expected.update(_bits(io.interrupts, "ser_irq_bits", IRQ_BITS))
        extra = {"line": line, "emitted": emitted,
                 "state_after": self.state()}
        if refused is not None:
            extra["canonical_refusal"] = refused
        return self._record("serial_pulse", "serial.pulse", outcome,
                            inputs, expected, extra)

    def serial_drain(self):
        io = self._io
        frames = io.serial_output()
        before = tuple(frame[1] for frame in frames)
        inputs = make_inputs(fifo_slots=before, fifo_flush=1)
        expected = _fifo_expected(before, (), flush=1, connected=1)
        return self._record("serial_drain", "serial.drain", "drained",
                            inputs, expected,
                            {"frames": frames, "state_after": self.state()})

        # ------------------------------------------------------------- sequence
    def run(self, operations):
        """Run a deterministic script of comparisons on the private block."""
        if isinstance(operations, (str, bytes)):
            raise TypeError("operations must be a sequence of tuples")
        for operation in operations:
            if not isinstance(operation, (tuple, list)) or not operation:
                raise UnsupportedConsoleIoVector("invalid operation tuple")
            name = operation[0]
            if name == "console_connect":
                self.console_connect(*operation[1:])
            elif name == "console_in":
                self.console_input(*operation[1:])
            elif name == "console_read":
                self.console_read(*operation[1:])
            elif name == "console_out":
                self.console_write(*operation[1:])
            elif name == "console_drain":
                self.console_drain(*operation[1:])
            elif name == "paper_load":
                self.paper_load(*operation[1:])
            elif name == "paper_ctrl":
                self.paper_control(*operation[1:])
            elif name == "printer_connect":
                self.printer_connect(*operation[1:])
            elif name == "prn_ctrl":
                self.printer_control(*operation[1:])
            elif name == "prn_pulse":
                self.printer_pulse(*operation[1:])
            elif name == "prn_drain":
                self.printer_drain(*operation[1:])
            elif name == "serial_connect":
                self.serial_connect(*operation[1:])
            elif name == "serial_push":
                self.serial_push(*operation[1:])
            elif name == "serial_write":
                self.serial_write(*operation[1:])
            elif name == "serial_pulse":
                self.serial_pulse()
            elif name == "serial_drain":
                self.serial_drain()
            elif name == "reset":
                self.reset()
            else:
                raise UnsupportedConsoleIoVector(f"unknown operation: {name!r}")
        return list(self._cases)

    # --------------------------------------------------------------- report
    def report(self):
        return {
            "schema": SCHEMA,
            "block": BLOCK,
            "compared": self._compared,
            "mismatches": list(self._mismatches),
            "cases": len(self._cases),
            "resources": self.resources(),
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "timing_status": TIMING_STATUS,
            "verified": False,
            "fifo": {
                "depth": FIFO_DEPTH,
                "width": FIFO_WIDTH,
                "count_bits": COUNT_BITS,
                "head_index": 0,
            },
            "interrupt_bits": {
                "serial": SERIAL_INTERRUPT,
                "serial_input_start": SERIAL_INPUT_START,
                "paper": PAPER_DONE,
                "printer_character": PRINTER_CHARACTER,
                "printer_zero": PRINTER_ZERO,
            },
            "state_owner": "ConsoleIo (private instance per netlist object)",
            "caller_blocks": "read-only probe, never mutated",
            "network": {
                "fifo": "count decoder, ripple count and order-preserving shift",
                "parity": "NAND XOR tree over the seven-bit console code",
                "serial": "four-bit stage adders, stage decode and frame decode",
                "paper": "two-bit mode decoder and feed/refusal decisions",
                "printer": "character adder, command decode and feed decisions",
                "timing": "zero-delay topological, no physical quantity",
            },
            "scope": ("observe/reference NAND graph; canonical ConsoleIo "
                      "remains the only queue/register owner"),
            "sources": [
                "chips/console_io.py",
                "chips/netlist.py",
            ],
        }

    def export(self, path):
        """Write a deterministic report once; an existing file is refused."""
        path = Path(path)
        payload = self.report()
        payload["netlist"] = self.circuit.export()
        text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
        with path.open("x", encoding="utf-8") as stream:
            stream.write(text)
        return path


__all__ = [
    "ASSUMPTIONS", "BLOCK", "CODE_BITS", "COUNT_BITS", "FIFO_DEPTH",
    "FIFO_WIDTH", "IRQ_BITS", "MAX_CHARACTER", "PART", "SCHEMA",
    "SECTIONS_PER_PACKAGE", "STAGE_BITS", "TIMING_STATUS", "UNMODELLED",
    "ConsoleIoNetlist", "ConsoleIoNetlistError", "UnsupportedConsoleIoVector",
    "UnsupportedFifoState", "build_circuit", "check_bit", "check_byte",
    "check_slots", "make_inputs", "probe_console_io", "probe_fifo",
    "probe_paper", "probe_printer", "probe_raw", "probe_serial",
    "probe_serial_line", "resources",
]

