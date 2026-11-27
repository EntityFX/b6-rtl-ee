import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from timer_block import (  # noqa: E402
    DEFAULT_MAX_PULSES_PER_ADVANCE, SLOW_CLOCK_DIVISOR, SLOW_CLOCK_INTERRUPT,
    TIMER_INTERRUPT, TIMING_STATUS, TIMING_UNIT, TimerAdvanceOverflow,
    TimerBlock, TimerBlockError, TimerCounterOverflow, TimerPulse,
)


def _walk_keys(node):
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from _walk_keys(value)
    elif isinstance(node, (list, tuple)):
        for item in node:
            yield from _walk_keys(item)


class TimerConstantTests(unittest.TestCase):
    def test_source_backed_bits_and_logical_unit(self):
        self.assertEqual(TIMER_INTERRUPT, 1 << 39)
        self.assertEqual(SLOW_CLOCK_INTERRUPT, 1 << 9)
        self.assertEqual(SLOW_CLOCK_DIVISOR, 4)
        self.assertEqual(TIMING_UNIT, "logical ticks")
        self.assertEqual(TIMING_STATUS, "unknown")
        self.assertEqual(DEFAULT_MAX_PULSES_PER_ADVANCE, 1_000_000)

    def test_timer_bit_agrees_with_the_uvu_interrupt_constant(self):
        from uvu_block import TIMER_INTERRUPT as UVU_TIMER_INTERRUPT
        self.assertEqual(TIMER_INTERRUPT, UVU_TIMER_INTERRUPT)


class PeriodTests(unittest.TestCase):
    def setUp(self):
        self.block = TimerBlock()

    def test_period_is_counted_in_logical_ticks(self):
        self.block.start(10)
        self.assertTrue(self.block.running)
        self.assertEqual(self.block.period_ticks, 10)
        self.assertEqual(self.block.next_pulse_tick, 10)
        self.assertEqual(self.block.advance(9), [])
        self.assertEqual((self.block.now, self.block.pulses), (9, 0))
        self.assertEqual(self.block.pending_interrupts, 0)

        pulses = self.block.advance(1)
        self.assertEqual(len(pulses), 1)
        pulse = pulses[0]
        self.assertIsInstance(pulse, TimerPulse)
        self.assertEqual((pulse.index, pulse.tick, pulse.period_ticks),
                         (1, 10, 10))
        self.assertFalse(pulse.slow_clock)
        self.assertEqual(pulse.interrupt_bits, TIMER_INTERRUPT)
        self.assertEqual(self.block.now, 10)
        self.assertEqual(self.block.next_pulse_tick, 20)
        self.assertEqual(self.block.total_pulses, 1)

    def test_single_expiry_latches_timer_interrupt(self):
        self.block.start(10)
        self.block.advance(10)
        self.assertEqual(self.block.pending_interrupts, TIMER_INTERRUPT)
        self.assertEqual(self.block.take_interrupts(), TIMER_INTERRUPT)
        self.assertEqual(self.block.pending_interrupts, 0)
        self.assertEqual(self.block.take_interrupts(), 0)

    def test_several_pulses_in_one_advance(self):
        self.block.start(4)
        pulses = self.block.advance(12)
        self.assertEqual([pulse.tick for pulse in pulses], [4, 8, 12])
        self.assertEqual([pulse.index for pulse in pulses], [1, 2, 3])
        self.assertTrue(all(pulse.period_ticks == 4 for pulse in pulses))
        self.assertTrue(all(pulse.interrupt_bits == TIMER_INTERRUPT
                            for pulse in pulses))
        self.assertTrue(all(not pulse.slow_clock for pulse in pulses))
        self.assertEqual(self.block.pulses, 3)
        self.assertEqual(self.block.total_pulses, 3)
        self.assertEqual(self.block.next_pulse_tick, 16)

        later = self.block.advance(8)
        self.assertEqual([pulse.tick for pulse in later], [16, 20])
        self.assertEqual([pulse.index for pulse in later], [4, 5])

    def test_tick_advances_exactly_one_logical_tick(self):
        self.block.start(3)
        self.assertEqual(self.block.tick(), [])
        self.assertEqual(self.block.tick(), [])
        pulse = self.block.tick()
        self.assertEqual(len(pulse), 1)
        self.assertEqual(pulse[0].tick, 3)
        self.assertEqual(self.block.now, 3)


class SlowClockTests(unittest.TestCase):
    def setUp(self):
        self.block = TimerBlock()

    def test_slow_clock_is_raised_on_every_fourth_pulse(self):
        self.block.start(5, include_slow_clock=True)
        pulses = self.block.advance(20)
        self.assertEqual([pulse.slow_clock for pulse in pulses],
                         [False, False, False, True])
        self.assertEqual([pulse.interrupt_bits for pulse in pulses],
                         [TIMER_INTERRUPT] * 3
                         + [TIMER_INTERRUPT | SLOW_CLOCK_INTERRUPT])
        self.assertEqual(self.block.pending_interrupts,
                         TIMER_INTERRUPT | SLOW_CLOCK_INTERRUPT)
        self.assertEqual(self.block.take_interrupts(),
                         TIMER_INTERRUPT | SLOW_CLOCK_INTERRUPT)

        later = self.block.advance(20)
        self.assertEqual([pulse.index for pulse in later], [5, 6, 7, 8])
        self.assertEqual([pulse.slow_clock for pulse in later],
                         [False, False, False, True])
        self.assertEqual(later[-1].interrupt_bits,
                         TIMER_INTERRUPT | SLOW_CLOCK_INTERRUPT)
        self.assertTrue(all(not (pulse.interrupt_bits & SLOW_CLOCK_INTERRUPT)
                            for pulse in later[:3]))

    def test_slow_clock_disabled_never_raises_the_bit(self):
        self.block.start(2)
        pulses = self.block.advance(40)
        self.assertEqual(len(pulses), 20)
        self.assertTrue(all(not pulse.slow_clock for pulse in pulses))
        self.assertTrue(all(pulse.interrupt_bits == TIMER_INTERRUPT
                            for pulse in pulses))
        self.assertEqual(self.block.pending_interrupts, TIMER_INTERRUPT)

    def test_slow_clock_phase_restarts_after_stop(self):
        self.block.start(10, include_slow_clock=True)
        first = self.block.advance(40)
        self.assertEqual(len(first), 4)
        self.assertTrue(first[3].slow_clock)

        self.block.stop()
        self.assertEqual(self.block.advance(100), [])
        self.assertEqual(self.block.now, 140)
        self.assertEqual(self.block.total_pulses, 4)

        self.block.start(3, include_slow_clock=True)
        self.assertEqual(self.block.next_pulse_tick, 143)
        restarted = self.block.advance(12)
        self.assertEqual([pulse.tick for pulse in restarted],
                         [143, 146, 149, 152])
        self.assertEqual([pulse.index for pulse in restarted], [1, 2, 3, 4])
        self.assertEqual([pulse.slow_clock for pulse in restarted],
                         [False, False, False, True])


class StartStopTests(unittest.TestCase):
    def setUp(self):
        self.block = TimerBlock()

    def test_stop_cancels_and_clears_per_run_state(self):
        self.block.start(10, include_slow_clock=True)
        self.block.advance(40)
        self.assertEqual(self.block.pulses, 4)

        self.block.stop()
        self.assertFalse(self.block.running)
        self.assertEqual(self.block.period_ticks, 0)
        self.assertFalse(self.block.include_slow_clock)
        self.assertIsNone(self.block.next_pulse_tick)
        self.assertEqual(self.block.pulses, 0)
        self.assertEqual(self.block.now, 40)
        self.assertEqual(self.block.total_pulses, 4)
        self.assertEqual(self.block.stops, 1)

        self.assertEqual(self.block.advance(100), [])
        self.assertEqual((self.block.now, self.block.total_pulses), (140, 4))

    def test_restart_replaces_the_old_period(self):
        self.block.start(10)
        self.assertEqual([pulse.tick
                          for pulse in self.block.advance(10)], [10])

        self.block.start(3)
        self.assertEqual(self.block.starts, 2)
        self.assertEqual(self.block.restarts, 1)
        self.assertEqual(self.block.period_ticks, 3)
        self.assertEqual(self.block.next_pulse_tick, 13)
        self.assertEqual(self.block.pulses, 0)

        first = self.block.advance(3)
        self.assertEqual([pulse.tick for pulse in first], [13])
        self.assertEqual(first[0].index, 1)

        # The old deadline (20) must not produce a phantom pulse.
        second = self.block.advance(7)
        self.assertEqual([pulse.tick for pulse in second], [16, 19])
        self.assertNotIn(20, [pulse.tick for pulse in second])

    def test_zero_negative_and_non_integer_periods_are_rejected(self):
        for bad in (0, -1, -100):
            with self.assertRaises(ValueError):
                self.block.start(bad)
        for bad in (1.0, True, None, "10"):
            with self.assertRaises(TypeError):
                self.block.start(bad)
        for bad in (1, 0, None):
            with self.assertRaises(TypeError):
                self.block.start(10, include_slow_clock=bad)
        self.assertFalse(self.block.running)
        self.assertEqual(self.block.starts, 0)
        self.assertEqual(self.block.now, 0)

    def test_pending_bits_survive_start_and_stop(self):
        self.block.start(1)
        self.block.advance(1)
        self.assertEqual(self.block.pending_interrupts, TIMER_INTERRUPT)

        self.block.start(5)
        self.assertEqual(self.block.pulses, 0)
        self.assertEqual(self.block.pending_interrupts, TIMER_INTERRUPT)
        self.block.advance(5)
        self.assertEqual(self.block.pending_interrupts, TIMER_INTERRUPT)

        self.block.stop()
        self.assertEqual(self.block.pending_interrupts, TIMER_INTERRUPT)
        self.assertEqual(self.block.take_interrupts(), TIMER_INTERRUPT)


class CounterAndGuardTests(unittest.TestCase):
    def test_counter_overflow_is_explicit_and_atomic(self):
        block = TimerBlock(counter_bits=2)
        self.assertEqual(block.pulse_counter_max, 3)
        block.start(1)
        self.assertEqual(len(block.advance(3)), 3)
        self.assertEqual((block.now, block.pulses, block.next_pulse_tick),
                         (3, 3, 4))

        with self.assertRaises(TimerCounterOverflow):
            block.advance(1)
        self.assertEqual((block.now, block.pulses, block.next_pulse_tick),
                         (3, 3, 4))
        self.assertEqual(block.total_pulses, 3)
        self.assertEqual(len(block.pulse_log), 3)

        block.stop()
        block.start(1)
        self.assertEqual(block.pulses, 0)
        self.assertEqual(len(block.advance(2)), 2)

    def test_default_counter_width_mirrors_csharp_uint(self):
        block = TimerBlock()
        report = block.report()
        self.assertEqual(report["counter"]["bits"], 32)
        self.assertEqual(report["counter"]["max"], (1 << 32) - 1)
        self.assertIn("TimerCounterOverflow", report["counter"]["overflow"])

    def test_advance_guard_prevents_unbounded_pulse_trains(self):
        block = TimerBlock(max_pulses_per_advance=3)
        block.start(1)
        with self.assertRaises(TimerAdvanceOverflow):
            block.advance(4)
        self.assertEqual((block.now, block.pulses, block.next_pulse_tick),
                         (0, 0, 1))
        self.assertEqual(len(block.advance(3)), 3)

        with self.assertRaises(ValueError):
            TimerBlock(max_pulses_per_advance=0)
        with self.assertRaises(TypeError):
            TimerBlock(max_pulses_per_advance=1.0)
        with self.assertRaises(ValueError):
            TimerBlock(counter_bits=0)
        with self.assertRaises(ValueError):
            TimerBlock(counter_bits=65)
        with self.assertRaises(TypeError):
            TimerBlock(counter_bits=True)
        with self.assertRaises(TypeError):
            TimerBlock(on_pulse=42)
        with self.assertRaises(TypeError):
            TimerBlock(on_interrupt="bits")

    def test_invalid_advance_is_rejected_without_moving_time(self):
        block = TimerBlock()
        block.start(1)
        with self.assertRaises(ValueError):
            block.advance(-1)
        for bad in (1.0, True, None):
            with self.assertRaises(TypeError):
                block.advance(bad)
        self.assertEqual((block.now, block.pulses, block.next_pulse_tick),
                         (0, 0, 1))
        self.assertEqual(block.advance(0), [])
        self.assertEqual(block.now, 0)


class CallbackTests(unittest.TestCase):
    def test_callbacks_receive_pulses_and_bits(self):
        seen, bits = [], []
        block = TimerBlock(on_pulse=seen.append, on_interrupt=bits.append)
        block.start(2, include_slow_clock=True)
        pulses = block.advance(8)
        self.assertEqual(seen, pulses)
        self.assertEqual([pulse.index for pulse in seen], [1, 2, 3, 4])
        self.assertEqual(bits, [TIMER_INTERRUPT] * 3
                         + [TIMER_INTERRUPT | SLOW_CLOCK_INTERRUPT])

        events = []
        other = TimerBlock(
            on_pulse=lambda pulse: events.append(("pulse", pulse.index)),
            on_interrupt=lambda value: events.append(("bits", value)))
        other.start(1)
        other.advance(1)
        self.assertEqual(events, [("pulse", 1), ("bits", TIMER_INTERRUPT)])

    def test_control_calls_inside_a_callback_are_rejected(self):
        actions = (
            ("start", lambda block: block.start(2)),
            ("stop", lambda block: block.stop()),
            ("advance", lambda block: block.advance(1)),
            ("reset", lambda block: block.reset()),
        )
        for name, action in actions:
            holder = {}

            def callback(pulse, holder=holder):
                action(holder["block"])

            holder["block"] = TimerBlock(on_pulse=callback)
            holder["block"].start(1)
            with self.subTest(action=name):
                with self.assertRaises(TimerBlockError):
                    holder["block"].advance(1)

    def test_callback_exception_does_not_duplicate_the_pulse(self):
        def boom(pulse):
            raise LookupError("boom")

        block = TimerBlock(on_pulse=boom)
        block.start(5)
        with self.assertRaises(LookupError):
            block.advance(5)
        self.assertEqual((block.now, block.pulses, block.next_pulse_tick),
                         (5, 1, 10))
        self.assertEqual(block.total_pulses, 1)
        self.assertEqual(len(block.pulse_log), 1)
        self.assertEqual(block.advance(4), [])
        self.assertEqual(block.pulses, 1)


class ReportTests(unittest.TestCase):
    def test_report_and_reset(self):
        block = TimerBlock()
        block.start(7, include_slow_clock=True)
        block.advance(28)
        report = block.report()
        self.assertEqual(report["timing_status"], "unknown")
        self.assertEqual(report["timing_unit"], "logical ticks")
        self.assertEqual(report["period_ticks"], 7)
        self.assertTrue(report["running"])
        self.assertTrue(report["include_slow_clock"])
        self.assertEqual(report["slow_clock_divisor"], 4)
        self.assertEqual(report["now_tick"], 28)
        self.assertEqual(report["next_pulse_tick"], 35)
        self.assertEqual(report["pulses"], 4)
        self.assertEqual(report["total_pulses"], 4)
        self.assertEqual((report["starts"], report["stops"],
                          report["restarts"]), (1, 0, 0))
        self.assertEqual(report["pending_interrupts"],
                         TIMER_INTERRUPT | SLOW_CLOCK_INTERRUPT)
        self.assertEqual(report["timer_interrupt_bit"], TIMER_INTERRUPT)
        self.assertEqual(report["slow_clock_interrupt_bit"],
                         SLOW_CLOCK_INTERRUPT)
        self.assertEqual(report["max_pulses_per_advance"],
                         DEFAULT_MAX_PULSES_PER_ADVANCE)
        last = report["last_pulse"]
        self.assertEqual((last["index"], last["tick"], last["period_ticks"],
                          last["slow_clock"]),
                         (4, 28, 7, True))
        self.assertEqual(last["interrupt_bits"],
                         TIMER_INTERRUPT | SLOW_CLOCK_INTERRUPT)
        for name, value in report["control"].items():
            if name == "advance":
                self.assertTrue(value.startswith("assumption:"))
            else:
                self.assertTrue(value.startswith("source-backed:"), name)
        self.assertTrue(any("logical ticks" in item
                            for item in report["assumptions"]))
        self.assertTrue(any("TimerCounterOverflow" in item
                            for item in report["assumptions"]))
        self.assertTrue(any("nanosecond" in item
                            for item in report["unmodelled"]))

        block.reset()
        cleared = block.report()
        self.assertFalse(cleared["running"])
        self.assertEqual(cleared["period_ticks"], 0)
        self.assertFalse(cleared["include_slow_clock"])
        self.assertIsNone(cleared["next_pulse_tick"])
        self.assertEqual(cleared["now_tick"], 0)
        self.assertEqual(cleared["pulses"], 0)
        self.assertEqual(cleared["total_pulses"], 0)
        self.assertEqual(cleared["pending_interrupts"], 0)
        self.assertIsNone(cleared["last_pulse"])
        self.assertEqual((cleared["starts"], cleared["stops"],
                          cleared["restarts"]), (0, 0, 0))
        self.assertEqual(block.pulse_log, [])
        self.assertEqual(block.take_interrupts(), 0)

    def test_no_invented_nanosecond_or_frequency_values(self):
        block = TimerBlock()
        block.start(10)
        block.advance(9)
        self.assertEqual(block.pulses, 0)
        block.advance(1)
        self.assertEqual(block.pulses, 1)
        report = block.report()
        self.assertEqual(report["timing_unit"], "logical ticks")
        self.assertEqual(report["period_ticks"], 10)
        self.assertNotIn("period_ns", report)
        self.assertNotIn("frequency_hz", report)
        for key in _walk_keys(report):
            self.assertFalse(key.endswith("_ns"), key)
        self.assertTrue(any("not nanoseconds" in item.replace("\n", " ")
                            for item in report["assumptions"]))


if __name__ == "__main__":
    unittest.main()
