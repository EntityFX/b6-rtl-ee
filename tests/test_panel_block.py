import json
import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from address_unit import IntCell  # noqa: E402
from panel_block import (  # noqa: E402
    ASSUMPTIONS, BUTTONS, CONTROL_KINDS, CONTROLS, DEFAULT_DEBOUNCE_TICKS,
    PANEL_REGISTER_BITS, PANEL_REGISTER_ORDER, SWITCHES, TIMING_STATUS,
    TIMING_UNIT, UNMODELLED, ControlKindError, PanelBlock, PanelCommand,
    ReadOnlyRegister, UnknownControl, UnknownRegister,
)
from register_map import RegisterBank  # noqa: E402


class ControlTests(unittest.TestCase):
    def test_defaults_and_control_kinds(self):
        block = PanelBlock()
        self.assertEqual(CONTROLS, ("START", "STOP", "RESET", "STEP", "LOAD"))
        self.assertEqual(BUTTONS, ("START", "RESET", "STEP"))
        self.assertEqual(SWITCHES, ("STOP", "LOAD"))
        self.assertEqual(set(CONTROL_KINDS), set(CONTROLS))
        for name in CONTROLS:
            self.assertFalse(block.control_level(name), name)
        self.assertEqual(block.take_commands(), ())
        self.assertEqual(block.tick_count, 0)
        self.assertEqual(block.debounce_ticks, DEFAULT_DEBOUNCE_TICKS)

    def test_momentary_button_emits_one_press_edge(self):
        block = PanelBlock()
        block.press("START")
        self.assertTrue(block.control_level("START"))
        self.assertEqual(
            block.take_commands(),
            (PanelCommand("START", "button", True, 0),))

        block.tick(3)
        self.assertEqual(block.take_commands(), ())
        block.press("START")  # already held; no repeated request
        self.assertEqual(block.take_commands(), ())

        block.release("START")
        self.assertFalse(block.control_level("START"))
        self.assertEqual(block.take_commands(), ())  # release is not a request

        block.press("START")
        self.assertEqual(
            block.take_commands(),
            (PanelCommand("START", "button", True, 3),))

    def test_toggle_switch_emits_both_positions(self):
        block = PanelBlock()
        block.set_switch("STOP", True)
        self.assertTrue(block.control_level("STOP"))
        self.assertEqual(
            block.take_commands(),
            (PanelCommand("STOP", "switch", True, 0),))

        block.toggle("STOP")
        self.assertFalse(block.control_level("STOP"))
        self.assertEqual(
            block.take_commands(),
            (PanelCommand("STOP", "switch", False, 0),))

        block.set_switch("LOAD", True)
        self.assertEqual(block.take_commands(),
                         (PanelCommand("LOAD", "switch", True, 0),))
        self.assertEqual(block.pending_commands, ())

    def test_switch_helpers_reject_momentary_buttons(self):
        block = PanelBlock()
        for name in ("START", "RESET", "STEP"):
            with self.assertRaises(ControlKindError):
                block.toggle(name)
            with self.assertRaises(ControlKindError):
                block.set_switch(name, True)
        with self.assertRaises(TypeError):
            block.set_switch("STOP", 1)

    def test_debounce_is_explicit_logical_tick_delay(self):
        block = PanelBlock(debounce_ticks=2)
        block.press("RESET")
        self.assertEqual(block.pending_commands, ())
        self.assertEqual(block.tick(), 1)
        self.assertEqual(block.pending_commands, ())
        self.assertEqual(block.tick(), 2)
        self.assertEqual(
            block.pending_commands,
            (PanelCommand("RESET", "button", True, 2),))

    def test_debounce_rejects_a_short_bounce(self):
        block = PanelBlock(debounce_ticks=3)
        block.press("STEP")
        block.tick(2)
        block.release("STEP")
        block.tick(10)
        self.assertEqual(block.take_commands(), ())
        self.assertFalse(block.control_level("STEP"))

    def test_held_debounced_button_emits_only_once(self):
        block = PanelBlock(debounce_ticks=1)
        block.press("STEP")
        block.tick(20)
        self.assertEqual(
            block.take_commands(),
            (PanelCommand("STEP", "button", True, 1),))

    def test_reset_button_is_only_a_request(self):
        block = PanelBlock()
        block.write_register("K", 0o1234)
        block.latch()
        before = block.read_register("K")

        block.press("RESET")
        self.assertEqual(
            block.take_commands(),
            (PanelCommand("RESET", "button", True, 0),))
        # No supervisor halt, no register/memory clear and no lamp clear.
        self.assertEqual(block.read_register("K"), before)
        self.assertEqual(block.read_display("K"), before)
        self.assertFalse(hasattr(block, "halted"))
        self.assertFalse(hasattr(block, "halt"))

    def test_step_requests_are_repeatable_and_ordered(self):
        block = PanelBlock()
        for _ in range(2):
            block.press("STEP")
            block.release("STEP")
            block.tick()
        commands = block.take_commands()
        self.assertEqual([command.control for command in commands],
                         ["STEP", "STEP"])
        self.assertEqual([command.value for command in commands], [True, True])
        self.assertEqual([command.tick for command in commands], [0, 1])

    def test_panel_reset_does_not_touch_machine_registers(self):
        block = PanelBlock()
        block.write_register("A", 0x1234)
        block.set_switch("STOP", True)
        block.press("START")
        block.tick(4)
        block.latch()

        block.reset_panel()
        self.assertEqual(block.read_register("A"), 0x1234)
        self.assertEqual(block.read_display("A"), None)
        self.assertEqual(block.tick_count, 0)
        self.assertEqual(block.pending_commands, ())
        for name in CONTROLS:
            self.assertFalse(block.control_level(name), name)


class RegisterTests(unittest.TestCase):
    def test_panel_uses_the_shared_canonical_bank(self):
        bank = RegisterBank(IntCell)
        block = PanelBlock(bank=bank)
        block.write_register("K", 0o1234)
        block.write_register("H", 1)
        block.write_register("A", (1 << 47) + 5)
        block.write_register("Y", 0x123456789ABC)
        block.write_register("M3", 0o777)
        block.write_register("M", 0o123, 7)

        self.assertEqual(bank.register("K").value, 0o1234)
        self.assertEqual(bank.register("H").value, 1)
        self.assertEqual(bank.register("A").value, (1 << 47) + 5)
        self.assertEqual(bank.register("Y").value, 0x123456789ABC)
        self.assertEqual(bank.register("M3").value, 0o777)
        self.assertEqual(bank.register("M7").value, 0o123)
        self.assertEqual(block.read_register("K"), 0o1234)
        self.assertEqual(block.read_register("M", 3), 0o777)

    def test_m0_is_hardwired_and_read_only(self):
        block = PanelBlock()
        self.assertEqual(block.read_register("M0"), 0)
        with self.assertRaises(ReadOnlyRegister):
            block.write_register("M0", 0)
        # ReadOnlyRegister is also an explicit ValueError subclass.
        self.assertTrue(issubclass(ReadOnlyRegister, ValueError))

    def test_register_values_are_range_checked_not_masked(self):
        block = PanelBlock()
        with self.assertRaises(ValueError):
            block.write_register("K", 1 << 15)
        with self.assertRaises(ValueError):
            block.write_register("K", -1)
        with self.assertRaises(ValueError):
            block.write_register("H", 2)
        with self.assertRaises(ValueError):
            block.write_register("A", 1 << 48)
        with self.assertRaises(ValueError):
            block.write_register("Y", 1 << 48)
        with self.assertRaises(TypeError):
            block.write_register("K", True)
        with self.assertRaises(TypeError):
            block.write_register("K", 1.0)
        with self.assertRaises(TypeError):
            block.write_register("K", "1")

    def test_invalid_register_names_and_indices(self):
        block = PanelBlock()
        with self.assertRaises(UnknownRegister):
            block.read_register("R")
        with self.assertRaises(UnknownRegister):
            block.write_register("M16", 0)
        with self.assertRaises(TypeError):
            block.read_register("M")
        with self.assertRaises(TypeError):
            block.read_register("M", True)
        with self.assertRaises(ValueError):
            block.read_register("M", 16)
        with self.assertRaises(ValueError):
            block.read_register("M3", 1)
        with self.assertRaises(TypeError):
            block.read_register(3)

    def test_live_reads_and_latched_display_are_distinct(self):
        block = PanelBlock()
        block.write_register("K", 0b101)
        self.assertEqual(block.latch(["K"]), {"K": 0b101})
        block.write_register("K", 0b10010)

        self.assertEqual(block.read_register("K"), 0b10010)
        self.assertEqual(block.read_display("K"), 0b101)
        self.assertEqual(block.lamps()["K"][:3], (True, False, True))

        block.clear()
        self.assertIsNone(block.read_display("K"))
        self.assertIsNone(block.lamps()["K"])
        self.assertEqual(block.read_register("K"), 0b10010)

    def test_partial_latch_and_clear(self):
        block = PanelBlock()
        block.write_register("A", 7)
        block.write_register("Y", 9)
        block.latch(["A"])
        self.assertEqual(block.read_display("A"), 7)
        self.assertIsNone(block.read_display("Y"))
        block.clear(["A"])
        self.assertIsNone(block.read_display("A"))
        self.assertEqual(block.latch_count, 1)
        self.assertEqual(block.clear_count, 1)

    def test_lamp_bits_are_lsb_first_and_m0_has_a_real_zero_snapshot(self):
        block = PanelBlock()
        block.write_register("K", 0b101)
        block.write_register("H", 1)
        block.latch(["K", "H", "M0"])
        lamps = block.lamps()

        self.assertEqual(len(lamps["K"]), 15)
        self.assertEqual(lamps["K"][:4], (True, False, True, False))
        self.assertEqual(lamps["H"], (True,))
        self.assertEqual(lamps["A"], None)
        self.assertEqual(lamps["M0"], (False,) * 15)
        self.assertEqual(block.lamp_count(), 3)

    def test_latch_rejects_bad_names_atomically(self):
        block = PanelBlock()
        block.write_register("K", 1)
        with self.assertRaises(UnknownRegister):
            block.latch(["K", "R"])
        self.assertIsNone(block.read_display("K"))
        with self.assertRaises(TypeError):
            block.latch(123)
        with self.assertRaises(UnknownRegister):
            block.read_display("NOPE")


class InvalidInputTests(unittest.TestCase):
    def test_unknown_and_mistyped_controls(self):
        block = PanelBlock()
        with self.assertRaises(UnknownControl):
            block.press("RUN")
        with self.assertRaises(TypeError):
            block.press(1)
        with self.assertRaises(TypeError):
            block.set_control("START", 1)

    def test_tick_and_debounce_arguments(self):
        with self.assertRaises(ValueError):
            PanelBlock(debounce_ticks=-1)
        with self.assertRaises(TypeError):
            PanelBlock(debounce_ticks=True)
        with self.assertRaises(TypeError):
            PanelBlock(debounce_ticks=1.0)
        block = PanelBlock()
        with self.assertRaises(ValueError):
            block.tick(-1)
        with self.assertRaises(TypeError):
            block.tick(True)
        with self.assertRaises(TypeError):
            block.tick(1.0)


class ReportTests(unittest.TestCase):
    def test_report_has_required_sections_and_unknown_timing(self):
        block = PanelBlock()
        block.write_register("K", 0o17)
        block.press("STEP")
        block.latch(["K"])
        report = block.report()

        self.assertEqual(report["block"], "PANEL")
        self.assertEqual(report["timing_status"], "unknown")
        self.assertEqual(report["timing_status"], TIMING_STATUS)
        self.assertEqual(report["timing_unit"], TIMING_UNIT)
        for key in ("state", "buttons", "lamps", "assumptions", "unmodelled"):
            self.assertIn(key, report)
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertEqual(report["assumptions"], list(ASSUMPTIONS))
        self.assertEqual(report["unmodelled"], list(UNMODELLED))

        self.assertEqual(tuple(report["buttons"]), CONTROLS)
        self.assertEqual(tuple(report["lamps"]), PANEL_REGISTER_ORDER)
        self.assertEqual(report["state"]["display_latched"], ["K"])
        self.assertEqual(report["state"]["tick"], 0)
        self.assertEqual(report["state"]["pending_commands"], 1)

        self.assertEqual(report["lamps"]["K"]["width"], 15)
        self.assertEqual(report["lamps"]["K"]["value"], 0o17)
        self.assertTrue(report["lamps"]["K"]["latched"])
        self.assertIsNone(report["lamps"]["A"]["bits"])
        self.assertFalse(report["lamps"]["A"]["latched"])

        json.dumps(report)  # the report contains only plain JSON values

    def test_report_is_deterministic_for_equal_event_sequences(self):
        def scenario():
            block = PanelBlock(debounce_ticks=2)
            block.write_register("A", 0xABC)
            block.press("START")
            block.tick()
            block.press("RESET")
            block.tick(3)
            block.set_switch("STOP", True)
            block.release("START")
            block.tick(2)
            block.latch(["A", "K"])
            return block.report()

        first = json.dumps(scenario(), sort_keys=True)
        second = json.dumps(scenario(), sort_keys=True)
        self.assertEqual(first, second)

    def test_report_tracks_dark_rows_and_lamp_count(self):
        block = PanelBlock()
        report = block.report()
        self.assertFalse(any(row["latched"] for row in report["lamps"].values()))
        self.assertEqual(block.lamp_count(), 0)
        block.write_register("H", 1)
        block.latch()
        report = block.report()
        self.assertEqual(report["state"]["display_latched"], list(PANEL_REGISTER_ORDER))
        self.assertEqual(report["lamps"]["H"]["value"], 1)
        self.assertTrue(report["lamps"]["H"]["bits"][0])
        self.assertEqual(block.lamp_count(), 1)

    def test_report_register_widths_match_panel_register_map(self):
        report = PanelBlock().report()
        self.assertEqual(
            report["state"]["register_widths"], dict(PANEL_REGISTER_BITS))
        self.assertEqual(report["lamps"]["A"]["width"], 48)
        self.assertEqual(report["lamps"]["H"]["width"], 1)


if __name__ == "__main__":
    unittest.main()
