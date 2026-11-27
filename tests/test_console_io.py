import json
import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from console_io import (  # noqa: E402
    CONSOLE_INPUT_READY, CONSOLE_PRINT_READY, DISCONNECTED_CARD_READERS,
    PAPER_DONE, PORT_MASK, PRINTER_CHARACTER, PRINTER_STRIKE_PORTS,
    PRINTER_ZERO, SERIAL_INPUT_START, SERIAL_INTERRUPT, TAPE_NOT_READY,
    BufferOverflow, ConsoleIo, ConsoleIoError, ConsolePrinterBlock,
    DeviceRefused, UnsupportedPort,
)


class ConsoleIoTests(unittest.TestCase):
    def setUp(self):
        self.block = ConsoleIo()

    # ── source-backed ports and constants ─────────────────────────────────
    def test_source_backed_constants_and_fixed_port_reads(self):
        self.assertEqual(SERIAL_INTERRUPT, 1 << 18)
        self.assertEqual(SERIAL_INPUT_START, 1 << 30)
        self.assertEqual(PORT_MASK, 0o4177)
        self.assertEqual(PRINTER_STRIKE_PORTS, tuple(range(32, 48)))
        self.assertEqual((CONSOLE_INPUT_READY, CONSOLE_PRINT_READY),
                         ((1 << 11, 1 << 10), (1 << 9, 1 << 8)))
        self.assertEqual((PAPER_DONE, PRINTER_CHARACTER, PRINTER_ZERO),
                         ((1 << 41, 1 << 40), (1 << 47, 1 << 46),
                          (1 << 38, 1 << 37)))

        self.assertEqual(self.block.read_port(0o4102),
                         DISCONNECTED_CARD_READERS)
        self.assertEqual(DISCONNECTED_CARD_READERS, 0x880000)
        for port in (0o4103, 0o4104, 0o4105, 0o4106):
            self.assertEqual(self.block.read_port(port), TAPE_NOT_READY)
        self.assertEqual(TAPE_NOT_READY, 0xFFFFFF)

        # C# applies `address & 0x87F`, so high address bits are not part of
        # the decoded port.
        self.assertEqual(self.block.read_port(0o100000 | 0o4102),
                         DISCONNECTED_CARD_READERS)

        self.assertEqual(self.block.read_port(0o4014), 0)
        self.assertEqual(self.block.read_port(0o4015), 0)
        self.assertEqual(self.block.read_port(0o4100), 0)
        self.assertEqual(self.block.read_port(0o4174), 0)
        self.assertEqual(self.block.read_port(0o4175), 0)
        self.assertEqual(self.block.serial_output_register, 0)

        with self.assertRaises(UnsupportedPort):
            self.block.read_port(0o777)
        with self.assertRaises(UnsupportedPort):
            self.block.write_port(0o777, 0)
        with self.assertRaises(UnsupportedPort):
            self.block.read_port(0o140)  # write-only serial output
        with self.assertRaises(UnsupportedPort):
            self.block.read_port(0o174)  # 0174 is a print command
        with self.assertRaises(UnsupportedPort):
            self.block.read_port(32)     # printer strike is write-only
        with self.assertRaises(UnsupportedPort):
            self.block.write_port(0o4014, 0)  # paper register is read-only
        with self.assertRaises(UnsupportedPort):
            self.block.write_port(0o4100, 0)  # serial input is read-only

    def test_both_class_names_share_one_implementation(self):
        self.assertIs(ConsolePrinterBlock, ConsoleIo)
        block = ConsolePrinterBlock()
        self.assertEqual(block.report()["timing_status"], "unknown")

    def test_csharp_named_aliases_are_the_same_operations(self):
        self.block.configure_console(0)
        self.block.receive_console(0, 1)
        self.assertEqual(self.block.read_port(0o4174), 0x81)
        self.block.configure_printer(0)
        self.block.attach_paper_tape(0, [1])
        self.assertEqual(self.block.read_port(0o4014), 0)
        self.block.configure_serial_terminal(1)
        self.block.receive_serial(1, [2])
        self.assertFalse(self.block.is_serial_idle)
        for _ in range(13):
            self.block.pulse_serial_clock()
        self.assertTrue(self.block.is_serial_idle)

    # ── console queues ────────────────────────────────────────────────────
    def test_console_input_parity_fifo_and_independent_channels(self):
        self.block.connect_console(0)
        self.block.connect_console(1)
        self.assertEqual(self.block.push_console_input(0, 1), 0x81)
        self.assertEqual(self.block.push_console_input(0, 65), 65)
        self.assertEqual(self.block.push_console_input(1, 2), 0x82)

        self.assertEqual(self.block.read_port(0o4174), 0x81)
        self.assertEqual(self.block.read_port(0o4174), 65)
        self.assertEqual(self.block.read_port(0o4174), 0)
        self.assertEqual(self.block.read_port(0o4175), 0x82)
        self.assertEqual(self.block.read_port(0o4175), 0)

        with self.assertRaises(ValueError):
            self.block.push_console_input(0, 128)
        with self.assertRaises(IndexError):
            self.block.push_console_input(2, 0)

    def test_console_output_is_host_bound_queue_and_masks_seven_bits(self):
        self.block.connect_console(0)
        self.block.connect_console(1)
        self.assertEqual(self.block.write_port(0o174, 0xC1), 65)
        self.assertEqual(self.block.write_port(0o174, 0x42), 66)
        self.assertEqual(self.block.write_port(0o175, 0x43), 67)
        self.assertEqual(self.block.drain_console_output(0), (65, 66))
        self.assertEqual(self.block.drain_console_output(0), ())
        self.assertEqual(self.block.drain_console_output(1), (67,))

    def test_disconnected_console_refuses_input_and_output(self):
        with self.assertRaises(DeviceRefused):
            self.block.push_console_input(0, 1)
        with self.assertRaises(DeviceRefused):
            self.block.write_port(0o174, 65)
        self.assertEqual(self.block.read_port(0o4174), 0)
        self.block.connect_console(0)
        self.block.connect_console(0, False)
        with self.assertRaises(DeviceRefused):
            self.block.push_console_input(0, 1)

    def test_console_overflow_is_explicit_and_keeps_state(self):
        block = ConsoleIo(console_input_capacity=2,
                          console_output_capacity=1)
        block.connect_console(0)
        block.push_console_input(0, 1)
        block.push_console_input(0, 2)
        with self.assertRaises(BufferOverflow):
            block.push_console_input(0, 3)
        self.assertEqual(block.report()["consoles"][0]["input_pending"], 2)

        block.write_port(0o174, 65)
        with self.assertRaises(BufferOverflow):
            block.write_port(0o174, 66)
        self.assertEqual(block.drain_console_output(0), (65,))

    # ── paper tape ────────────────────────────────────────────────────────
    def test_paper_reader_modes_fifo_eof_and_no_early_data(self):
        self.block.load_paper_tape(0, [17, 29])
        self.assertEqual(self.block.read_port(0o4014), 0)

        # No data before the motor start/feed sequence, and no silent move.
        with self.assertRaises(DeviceRefused):
            self.block.write_port(8, 5)
        self.assertEqual(self.block.read_port(0o4014), 0)

        self.block.write_port(8, 4)
        self.block.write_port(8, 5)  # motor synchronization row
        self.assertEqual(self.block.read_port(0o4014), 0)
        self.block.write_port(8, 5)
        self.assertEqual(self.block.read_port(0o4014), 17)
        self.block.write_port(8, 5)
        self.assertEqual(self.block.read_port(0o4014), 29)
        self.block.write_port(8, 5)  # end of image
        self.assertEqual(self.block.read_port(0o4014), 0)

        report = self.block.report()["paper_readers"][0]
        self.assertTrue(report["ready"])
        self.assertEqual(report["mode"], 3)
        self.assertTrue(self.block.interrupts & PAPER_DONE[0])

        self.block.write_port(8, 5)  # explicit end-of-tape readiness drop
        report = self.block.report()["paper_readers"][0]
        self.assertFalse(report["ready"])
        self.assertEqual(report["mode"], 0)
        with self.assertRaises(DeviceRefused):
            self.block.write_port(8, 5)

    def test_two_paper_readers_are_independent_and_validate_input(self):
        self.block.load_paper_tape(0, [0x11])
        self.block.load_paper_tape(1, [0x22, 0x33])
        self.block.write_port(8, 4)
        self.block.write_port(8, 5)
        self.block.write_port(8, 5)
        self.block.write_port(9, 4)
        self.block.write_port(9, 5)
        self.block.write_port(9, 5)
        self.assertEqual(self.block.read_port(0o4014), 0x11)
        self.assertEqual(self.block.read_port(0o4015), 0x22)
        self.block.write_port(9, 5)
        self.assertEqual(self.block.read_port(0o4015), 0x33)
        self.assertTrue(self.block.interrupts & PAPER_DONE[1])

        with self.assertRaises(ValueError):
            self.block.load_paper_tape(0, [256])
        with self.assertRaises(TypeError):
            self.block.load_paper_tape(0, "text")
        with self.assertRaises(IndexError):
            self.block.load_paper_tape(2, [])

    def test_paper_control_rejects_unknown_and_unattached(self):
        with self.assertRaises(DeviceRefused):
            self.block.write_port(8, 0)
        self.block.load_paper_tape(0, [1])
        self.block.write_port(8, 4)
        with self.assertRaises(ConsoleIoError):
            self.block.write_port(8, 7)
        self.assertEqual(self.block.report()["paper_readers"][0]["register"],
                         0)

    # ── printer ───────────────────────────────────────────────────────────
    def test_printer_strikes_overprints_and_immediate_line_flush(self):
        self.block.connect_printer(0)
        self.block.write_port(12, 4)
        self.assertEqual(self.block.pulse_printer_character(0), 1)
        self.assertTrue(self.block.interrupts & PRINTER_CHARACTER[0])

        self.block.write_port(32, 3)  # positions 0 and 8
        self.assertEqual(self.block.pulse_printer_character(0), 2)
        self.block.write_port(32, 1)  # overprint position 0
        self.block.write_port(0, 0xFFFF)  # solenoid release is a no-op

        line = self.block.write_port(12, 1)
        self.assertEqual(len(line), 2)          # two overprints
        self.assertEqual(len(line[0]), 9)       # positions 0..8
        self.assertEqual(line[0][0], 0)
        self.assertEqual(line[0][8], 0)
        self.assertEqual(line[0][1], 255)       # blank cell
        self.assertEqual(line[1][0], 1)
        self.assertEqual(self.block.drain_printer_output(0), (line,))
        self.assertEqual(self.block.drain_printer_output(0), ())

    def test_second_printer_is_independent_and_zero_event_resets_character(self):
        self.block.connect_printer(0)
        self.block.connect_printer(1)
        self.block.write_port(13, 4)
        self.block.pulse_printer_character(1)
        self.block.write_port(40, 1)  # decimal 40 -> printer 1, position 0
        line = self.block.write_port(13, 1)
        self.assertEqual(line[0][0], 0)
        self.assertEqual(self.block.report()["printers"][0]["length"], 0)

        self.block.write_port(12, 4)
        for _ in range(96):
            self.block.pulse_printer_character(0)
        self.assertEqual(self.block.report()["printers"][0]["character"], 96)
        self.assertEqual(self.block.pulse_printer_character(0), 0)
        self.assertTrue(self.block.interrupts & PRINTER_ZERO[0])

    def test_printer_refusals_unknown_control_and_output_overflow(self):
        with self.assertRaises(DeviceRefused):
            self.block.write_port(32, 1)
        with self.assertRaises(DeviceRefused):
            self.block.write_port(12, 4)

        self.block.connect_printer(0)
        with self.assertRaises(DeviceRefused):
            self.block.pulse_printer_character(0)  # not running yet
        with self.assertRaises(ConsoleIoError):
            self.block.write_port(12, 3)

        block = ConsoleIo(printer_output_capacity=1)
        block.connect_printer(0)
        block.write_port(12, 4)
        block.pulse_printer_character(0)
        block.write_port(32, 1)
        self.assertEqual(len(block.write_port(12, 1)), 1)
        block.write_port(32, 1)
        with self.assertRaises(BufferOverflow):
            block.write_port(12, 1)
        self.assertEqual(block.report()["printers"][0]["length"], 1)
        self.assertEqual(len(block.drain_printer_output(0)), 1)

    # ── serial input ──────────────────────────────────────────────────────
    def test_serial_input_needs_explicit_clock_and_follows_framing(self):
        self.block.connect_serial_line(24)
        self.block.set_interrupt_mask(SERIAL_INTERRUPT)
        self.assertEqual(self.block.push_serial_input(24, [1]), 1)
        self.assertEqual(self.block.read_port(0o4100), 0)  # no invented byte
        self.assertEqual(self.block.report()["serial"]["lines"][23]
                         ["input_pending"], 1)

        self.assertEqual(self.block.pulse_serial_clock(), 1)
        self.assertTrue(self.block.interrupts & SERIAL_INPUT_START)
        self.assertTrue(self.block.pending_interrupts & SERIAL_INTERRUPT)
        self.assertEqual(self.block.pulse_serial_clock(), 0)  # data bit 0 = 1
        for _ in range(6):  # data bits 1..6 are zero, inverted to ones
            self.assertEqual(self.block.pulse_serial_clock(), 1)
        self.assertEqual(self.block.pulse_serial_clock(), 0)  # odd parity
        for _ in range(3):
            self.assertEqual(self.block.pulse_serial_clock(), 0)  # stop bits
        self.assertEqual(self.block.pulse_serial_clock(), 0)  # stage 12 restart
        self.assertTrue(self.block.serial_idle)

    def test_serial_input_validation_is_atomic_and_queue_is_bounded(self):
        block = ConsoleIo(serial_input_capacity=2)
        with self.assertRaises(DeviceRefused):
            block.push_serial_input(1, [1])
        block.connect_serial_line(1)
        with self.assertRaises(ValueError):
            block.push_serial_input(1, [1, 128])
        self.assertEqual(block.report()["serial"]["lines"][0]
                         ["input_pending"], 0)
        self.assertEqual(block.push_serial_input(1, [1, 2]), 2)
        with self.assertRaises(BufferOverflow):
            block.push_serial_input(1, [3])
        with self.assertRaises(IndexError):
            block.push_serial_input(0, [1])
        with self.assertRaises(IndexError):
            block.push_serial_input(25, [1])

    # ── serial output ─────────────────────────────────────────────────────
    def test_serial_output_frames_only_at_stop_bit_and_matches_csharp(self):
        self.block.connect_serial_line(1)
        mask = 1 << 23
        code = 65

        self.block.write_port(0o140, mask)
        self.block.pulse_serial_clock()  # start
        for bit in range(7):
            wire = mask if (code & (1 << bit)) == 0 else 0
            self.block.write_port(0o140, wire)
            self.block.pulse_serial_clock()
        self.block.write_port(0o140, mask)
        self.block.pulse_serial_clock()  # even parity of inverted data
        self.assertEqual(self.block.serial_output(), ())  # no early byte
        self.block.write_port(0o140, 0)
        self.block.pulse_serial_clock()  # stop
        self.assertEqual(self.block.pending_serial_output, ((1, code),))
        self.assertEqual(self.block.serial_output(), ((1, code),))
        self.assertEqual(self.block.serial_output(), ())

        self.block.write_port(0o140, 0x1234567)
        self.assertEqual(self.block.serial_output_register, 0x234567)
        self.assertTrue(self.block.serial_idle)

    def test_serial_framing_error_is_reported_not_fabricated(self):
        self.block.connect_serial_line(1)
        mask = 1 << 23
        self.block.write_port(0o140, mask)
        self.block.pulse_serial_clock()
        for _ in range(7):
            self.block.write_port(0o140, 0)
            self.block.pulse_serial_clock()
        self.block.write_port(0o140, 0)
        self.block.pulse_serial_clock()  # parity
        self.block.write_port(0o140, mask)
        self.block.pulse_serial_clock()  # bad stop bit
        self.assertEqual(self.block.serial_output(), ())
        self.assertEqual(self.block.report()["serial"]["framing_errors"], [1])

        self.block.write_port(0o140, 0)
        self.block.pulse_serial_clock()
        self.assertEqual(len(self.block.serial_output()), 1)

    def test_serial_output_overflow_refuses_before_state_change(self):
        block = ConsoleIo(serial_output_capacity=1)
        block.connect_serial_line(1)
        mask = 1 << 23
        block.write_port(0o140, mask)
        block.pulse_serial_clock()
        for _ in range(7):
            block.write_port(0o140, 0)
            block.pulse_serial_clock()
        block.write_port(0o140, 0)
        block.pulse_serial_clock()
        block.write_port(0o140, 0)
        block.pulse_serial_clock()
        self.assertEqual(block.report()["serial"]["output_pending"], 1)

        block.write_port(0o140, mask)
        block.pulse_serial_clock()
        for _ in range(7):
            block.write_port(0o140, 0)
            block.pulse_serial_clock()
        block.write_port(0o140, 0)
        block.pulse_serial_clock()
        block.write_port(0o140, 0)
        with self.assertRaises(BufferOverflow):
            block.pulse_serial_clock()
        self.assertEqual(block.report()["serial"]["output_pending"], 1)
        self.assertEqual(block.serial_output(), ((1, 127),))

    # ── interrupts, reset and report ──────────────────────────────────────
    def test_interrupt_mask_acknowledge_and_reset(self):
        self.block.set_interrupt_mask(SERIAL_INTERRUPT)
        self.block.connect_console(0)
        self.block.push_console_input(0, 1)
        self.block.connect_serial_line(1)
        self.block.push_serial_input(1, [3])
        self.block.pulse_serial_clock()
        self.assertNotEqual(self.block.pending_interrupts, 0)

        self.block.acknowledge_interrupts(0)
        self.assertEqual(self.block.pending_interrupts, 0)
        with self.assertRaises(ValueError):
            self.block.set_interrupt_mask(1 << 48)
        with self.assertRaises(ValueError):
            self.block.acknowledge_interrupts(-1)

        capacities = self.block.report()["capacities"]
        self.block.reset()
        report = self.block.report()
        self.assertEqual(report["timing_status"], "unknown")
        self.assertEqual(capacities, report["capacities"])
        self.assertEqual(self.block.serial_output_register, 0)
        self.assertEqual(self.block.serial_input_register, 0)
        self.assertEqual(self.block.interrupts, 0)
        self.assertEqual(self.block.interrupt_mask, 0)
        self.assertTrue(self.block.serial_idle)
        self.assertEqual(self.block.drain_console_output(0), ())
        self.assertEqual(self.block.drain_printer_output(0), ())
        self.assertEqual(self.block.serial_output(), ())
        self.assertEqual(self.block.read_port(0o4174), 0)
        self.assertEqual(self.block.read_port(0o4014), 0)
        self.assertEqual(self.block.read_port(0o4100), 0)
        self.assertEqual(self.block.read_port(0o4102),
                         DISCONNECTED_CARD_READERS)
        for console in report["consoles"]:
            self.assertFalse(console["connected"])
        for reader in report["paper_readers"]:
            self.assertFalse(reader["loaded"])
        for printer in report["printers"]:
            self.assertFalse(printer["connected"])

    def test_report_separates_source_assumptions_and_unmodelled_parts(self):
        report = self.block.report()
        self.assertEqual(report["timing_status"], "unknown")
        self.assertEqual(json.loads(json.dumps(report)), report)
        self.assertIn("04174", report["ports"]["read"])
        self.assertIn("0140", report["ports"]["write"])
        self.assertEqual(report["ports"]["fixed_reads"]["04102"], 0x880000)
        provenance = report["provenance"]
        self.assertTrue(any("SupervisorIoController.Serial.cs" in item
                            for item in provenance["source_backed"]))
        self.assertTrue(any("FIFO" in item
                            for item in provenance["assumptions"]))
        self.assertTrue(any("CompletionDelayTicks" in item
                            for item in provenance["unmodelled"]))
        self.assertTrue(any("host console" in item
                            for item in provenance["unmodelled"]))

    def test_invalid_addresses_values_and_directions(self):
        for address in (-1, 1 << 48):
            with self.assertRaises(ValueError):
                self.block.read_port(address)
            with self.assertRaises(ValueError):
                self.block.write_port(address, 0)
        for value in (-1, 1 << 48, True):
            with self.assertRaises(ValueError):
                self.block.write_port(0o140, value)
        with self.assertRaises(IndexError):
            self.block.connect_console(2)
        with self.assertRaises(IndexError):
            self.block.connect_printer(-1)
        with self.assertRaises(IndexError):
            self.block.connect_serial_line(0)
        with self.assertRaises(IndexError):
            self.block.connect_serial_line(25)
        with self.assertRaises(ValueError):
            ConsoleIo(console_input_capacity=0)


if __name__ == "__main__":
    unittest.main()
