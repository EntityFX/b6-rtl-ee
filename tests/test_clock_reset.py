import json
import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from clock_reset import (  # noqa: E402
    RESET_ASSERTED, RESET_RELEASING, RESET_RELEASED,
    ClockPhases, ClockReset,
)


class ClockPhasesTests(unittest.TestCase):
    def test_order_lookup_and_wrap(self):
        phases = ClockPhases()
        self.assertEqual(phases.names, ("P1", "P2", "P3", "P4"))
        self.assertEqual(len(phases), 4)
        self.assertEqual(list(phases), ["P1", "P2", "P3", "P4"])
        self.assertIn("P3", phases)
        self.assertNotIn("P9", phases)
        self.assertEqual(phases.index("P3"), 2)
        self.assertEqual(phases.name(0), "P1")
        self.assertEqual(phases.name(3), "P4")
        self.assertEqual(phases.next("P1"), "P2")
        self.assertEqual(phases.next("P4"), "P1")
        self.assertEqual(phases.as_list(), ["P1", "P2", "P3", "P4"])
        self.assertEqual(ClockPhases(["A", "B"]).names, ("A", "B"))

    def test_invalid_phase_arguments_raise(self):
        phases = ClockPhases()
        with self.assertRaises(ValueError):
            phases.index("P9")
        with self.assertRaises(TypeError):
            phases.index(1)
        with self.assertRaises(ValueError):
            phases.name(4)
        with self.assertRaises(ValueError):
            phases.name(-1)
        with self.assertRaises(TypeError):
            phases.name(True)
        with self.assertRaises(ValueError):
            ClockPhases(())
        with self.assertRaises(ValueError):
            ClockPhases(("P1", "P1"))
        with self.assertRaises(ValueError):
            ClockPhases(("P1", " "))
        with self.assertRaises(TypeError):
            ClockPhases(("P1", 2))
        with self.assertRaises(TypeError):
            ClockPhases("P1")


class ClockResetPhaseTests(unittest.TestCase):
    def test_tick_walks_every_phase_in_order(self):
        clock = ClockReset(phases=("A", "B", "C"))
        self.assertEqual(clock.phase, "A")
        seen = []
        for _ in range(6):
            self.assertTrue(clock.tick())
            seen.append(clock.phase)
        self.assertEqual(seen, ["B", "C", "A", "B", "C", "A"])
        self.assertEqual(clock.tick_count, 6)
        self.assertEqual(clock.clock_cycles, 2)
        self.assertEqual(clock.phase_index, 0)

    def test_phase_alignment_is_explicit_and_validated(self):
        clock = ClockReset()
        clock.phase = "P3"
        self.assertEqual(clock.phase, "P3")
        self.assertEqual(clock.phase_index, 2)
        self.assertEqual(clock.tick_count, 0)
        clock.tick()
        self.assertEqual(clock.phase, "P4")
        with self.assertRaises(ValueError):
            clock.phase = "P9"
        with self.assertRaises(TypeError):
            clock.phase = 2
        self.assertEqual(clock.phase, "P4")
        self.assertEqual(clock.tick_count, 1)

    def test_clock_enable_gates_ticks(self):
        clock = ClockReset(clock_enable=False)
        self.assertFalse(clock.is_running)
        state = (clock.phase, clock.tick_count, clock.clock_cycles)
        self.assertFalse(clock.tick())
        self.assertEqual((clock.phase, clock.tick_count, clock.clock_cycles),
                         state)

        clock.clock_enable = True
        self.assertTrue(clock.is_running)
        self.assertTrue(clock.tick())
        self.assertEqual(clock.phase, "P2")
        self.assertEqual(clock.tick_count, 1)

        clock.clock_enable = False
        self.assertFalse(clock.tick())
        self.assertEqual(clock.phase, "P2")
        self.assertEqual(clock.tick_count, 1)
        with self.assertRaises(TypeError):
            clock.clock_enable = 1
        with self.assertRaises(TypeError):
            clock.clock_enable = 0

    def test_stop_then_start_preserves_state(self):
        clock = ClockReset()
        for _ in range(3):
            clock.tick()
        self.assertEqual(clock.phase, "P4")
        self.assertEqual(clock.tick_count, 3)
        self.assertEqual(clock.clock_cycles, 0)

        clock.stop()
        self.assertFalse(clock.is_running)
        state = (clock.phase, clock.tick_count, clock.clock_cycles)
        self.assertFalse(clock.tick())
        self.assertEqual((clock.phase, clock.tick_count, clock.clock_cycles),
                         state)

        clock.start()
        self.assertTrue(clock.is_running)
        self.assertTrue(clock.tick())
        self.assertEqual(clock.phase, "P1")
        self.assertEqual(clock.tick_count, 4)
        self.assertEqual(clock.clock_cycles, 1)


class ClockResetResetTests(unittest.TestCase):
    def test_reset_holds_for_cycles_and_requires_release(self):
        clock = ClockReset()
        clock.reset(2)
        self.assertTrue(clock.reset_asserted)
        self.assertEqual(clock.reset_state, RESET_ASSERTED)
        self.assertEqual(clock.reset_hold_remaining, 2)
        self.assertEqual(clock.phase, "P1")
        self.assertEqual(clock.reset_assertions, 1)

        for _ in range(4):
            self.assertTrue(clock.tick())
        self.assertEqual(clock.phase, "P1")
        self.assertEqual(clock.clock_cycles, 1)
        self.assertEqual(clock.reset_hold_remaining, 1)
        self.assertTrue(clock.reset_asserted)

        for _ in range(4):
            self.assertTrue(clock.tick())
        self.assertEqual(clock.tick_count, 8)
        self.assertEqual(clock.clock_cycles, 2)
        self.assertEqual(clock.reset_hold_remaining, 0)
        self.assertFalse(clock.release_requested)
        # Expiry alone is not a deassertion.
        self.assertTrue(clock.reset_asserted)
        self.assertEqual(clock.reset_state, RESET_ASSERTED)

        self.assertTrue(clock.release_reset())
        self.assertFalse(clock.reset_asserted)
        self.assertEqual(clock.reset_state, RESET_RELEASED)
        self.assertEqual(clock.reset_releases, 1)

    def test_synchronized_release_waits_for_release_phase(self):
        clock = ClockReset(release_phase="P3")
        clock.reset(1)
        self.assertFalse(clock.release_reset())
        self.assertTrue(clock.release_requested)

        for _ in range(4):
            clock.tick()
        self.assertEqual(clock.phase, "P1")
        self.assertEqual(clock.reset_hold_remaining, 0)
        self.assertTrue(clock.reset_asserted)
        self.assertEqual(clock.reset_state, RESET_RELEASING)

        self.assertTrue(clock.tick())  # P2: still synchronized to P3.
        self.assertTrue(clock.reset_asserted)
        self.assertEqual(clock.reset_state, RESET_RELEASING)

        self.assertTrue(clock.tick())  # P3: release now.
        self.assertEqual(clock.phase, "P3")
        self.assertFalse(clock.reset_asserted)
        self.assertFalse(clock.release_requested)
        self.assertEqual(clock.reset_state, RESET_RELEASED)
        self.assertEqual(clock.reset_releases, 1)

    def test_release_request_during_hold_is_serviced_at_boundary(self):
        clock = ClockReset()
        clock.reset(1)
        self.assertFalse(clock.release_reset())  # hold is still one cycle
        for _ in range(4):
            clock.tick()
        self.assertFalse(clock.reset_asserted)
        self.assertEqual(clock.reset_state, RESET_RELEASED)
        self.assertEqual(clock.reset_releases, 1)

    def test_release_at_release_phase_with_expired_hold_is_immediate(self):
        clock = ClockReset()
        clock.reset(1)
        for _ in range(4):
            clock.tick()
        self.assertEqual(clock.phase, "P1")
        self.assertEqual(clock.reset_hold_remaining, 0)
        self.assertTrue(clock.release_reset())
        self.assertFalse(clock.reset_asserted)
        self.assertEqual(clock.reset_state, RESET_RELEASED)

    def test_reset_reasserts_and_clears_pending_release(self):
        clock = ClockReset(release_phase="P2")
        clock.reset(1)
        clock.release_reset()
        self.assertTrue(clock.release_requested)
        clock.reset(3)
        self.assertEqual(clock.reset_hold_remaining, 3)
        self.assertFalse(clock.release_requested)
        self.assertEqual(clock.reset_assertions, 2)
        self.assertEqual(clock.reset_state, RESET_ASSERTED)

    def test_reset_does_not_rewind_clock_counters(self):
        clock = ClockReset()
        for _ in range(7):
            clock.tick()
        self.assertEqual(clock.tick_count, 7)
        self.assertEqual(clock.clock_cycles, 1)
        self.assertEqual(clock.phase, "P4")

        clock.reset(1)
        self.assertEqual(clock.tick_count, 7)
        self.assertEqual(clock.clock_cycles, 1)
        self.assertEqual(clock.phase, "P1")

        # A stopped/disabled clock cannot satisfy the hold either.
        clock.clock_enable = False
        self.assertFalse(clock.tick())
        self.assertEqual(clock.reset_hold_remaining, 1)
        self.assertEqual(clock.tick_count, 7)

        clock.clock_enable = True
        for _ in range(4):
            self.assertTrue(clock.tick())
        self.assertEqual(clock.tick_count, 11)
        self.assertEqual(clock.clock_cycles, 2)
        self.assertEqual(clock.reset_hold_remaining, 0)
        # No release request was made, so reset is still asserted.
        self.assertTrue(clock.reset_asserted)
        self.assertEqual(clock.reset_state, RESET_ASSERTED)


class ClockResetValidationTests(unittest.TestCase):
    def test_invalid_construction_and_reset_arguments_raise(self):
        with self.assertRaises(TypeError):
            ClockReset(phases=42)
        with self.assertRaises(TypeError):
            ClockReset(phases="P1")
        with self.assertRaises(ValueError):
            ClockReset(phases=[])
        with self.assertRaises(ValueError):
            ClockReset(phases=("P1", "P1"))
        with self.assertRaises(ValueError):
            ClockReset(release_phase="P9")
        with self.assertRaises(TypeError):
            ClockReset(clock_enable=1)

        clock = ClockReset()
        with self.assertRaises(TypeError):
            clock.reset(1.0)
        with self.assertRaises(TypeError):
            clock.reset(True)
        with self.assertRaises(ValueError):
            clock.reset(0)
        with self.assertRaises(ValueError):
            clock.reset(-2)
        with self.assertRaises(RuntimeError):
            clock.release_reset()
        with self.assertRaises(ValueError):
            clock.phase = "P9"
        with self.assertRaises(TypeError):
            clock.phase = 0


class ClockResetReportTests(unittest.TestCase):
    def test_report_is_explicitly_unknown_and_tracks_state(self):
        clock = ClockReset(release_phase="P2")
        clock.reset(1)
        self.assertFalse(clock.release_reset())
        report = clock.report()

        self.assertEqual(report["block"], "CLK")
        self.assertEqual(report["timing_status"], "unknown")
        self.assertEqual(report["phases"], ["P1", "P2", "P3", "P4"])
        self.assertEqual(report["phase"], "P1")
        self.assertEqual(report["phase_index"], 0)
        self.assertEqual(report["release_phase"], "P2")
        self.assertTrue(report["clock_enable"])
        self.assertFalse(report["stopped"])
        self.assertTrue(report["is_running"])
        self.assertEqual(report["tick_count"], 0)
        self.assertEqual(report["clock_cycles"], 0)
        self.assertEqual(report["reset_state"], RESET_ASSERTED)
        self.assertTrue(report["reset_asserted"])
        self.assertEqual(report["reset_hold_remaining"], 1)
        self.assertTrue(report["release_requested"])
        self.assertEqual(report["reset_assertions"], 1)
        self.assertEqual(report["reset_releases"], 0)

        # No physical clock claim is attached to the logical report.
        self.assertIsNone(report["frequency_hz"])
        self.assertIsNone(report["clock_period"])
        self.assertIsNone(report["clock_skew"])
        self.assertTrue(report["unmodelled"])
        self.assertTrue(report["assumptions"])
        self.assertNotIn("MHz", json.dumps(report))

        for _ in range(4):
            clock.tick()
        self.assertEqual(clock.report()["reset_state"], RESET_RELEASING)

        clock.tick()  # P2 releases.
        report = clock.report()
        self.assertEqual(report["reset_state"], RESET_RELEASED)
        self.assertFalse(report["reset_asserted"])
        self.assertFalse(report["release_requested"])
        self.assertEqual(report["reset_releases"], 1)
        self.assertEqual(report["tick_count"], 5)


if __name__ == "__main__":
    unittest.main()
