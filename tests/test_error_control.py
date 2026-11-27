import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from error_control import (  # noqa: E402
    ARITHMETIC_CAUSE_MASK, CAUSE_INTERRUPTION_BIT, CAUSE_INVALID_DIVISOR_BIT,
    CAUSE_POSITIVE_OVERFLOW_BIT, CONTROL_CAUSE_MASK, ContinueAndReport,
    ContinueArithmeticErrors, InputControl, InputControlOnly, Interruption,
    InvalidDivisor, MASK50, PositiveOverflow, STOP_ON_CONTROL_INTERRUPT,
    STOP_ON_INTERNAL_INTERRUPT, Stop, ArithmeticErrorControl,
    ArithmeticErrorControlError, ArithmeticErrorMode, ArithmeticErrorPolicy,
    ArithmeticErrorSignal, ArithmeticInterruptionSample,
    arithmetic_stop_decision, encode_interruption, has_valid_operand_control,
)


def control(mode=ArithmeticErrorMode.STOP, stop_on_input=True, supervisor=None):
    return ArithmeticErrorControl(
        ArithmeticErrorPolicy(mode, stop_on_input), supervisor=supervisor)


class SignalAndPolicyTests(unittest.TestCase):
    def test_explicit_signal_values_and_source_aliases(self):
        self.assertEqual(int(ArithmeticErrorSignal.NONE), 0)
        self.assertEqual(int(Interruption), 1)
        self.assertEqual(int(PositiveOverflow), 2)
        self.assertEqual(int(InvalidDivisor), 4)
        self.assertEqual(int(InputControl), 8)
        self.assertIs(Interruption, ArithmeticErrorSignal.INTERRUPTION)
        self.assertIs(Stop, ArithmeticErrorMode.STOP)
        self.assertIs(ContinueAndReport, ArithmeticErrorMode.CONTINUE_AND_REPORT)
        self.assertIs(ContinueArithmeticErrors,
                      ArithmeticErrorMode.CONTINUE_ARITHMETIC_ERRORS)
        self.assertIs(InputControlOnly, ArithmeticErrorMode.INPUT_CONTROL_ONLY)

    def test_unknown_policy_and_bad_fields_are_rejected(self):
        with self.assertRaises(ValueError):
            ArithmeticErrorPolicy("unknown")
        with self.assertRaises(TypeError):
            ArithmeticErrorPolicy(ArithmeticErrorMode.STOP, 1)
        with self.assertRaises(ValueError):
            ArithmeticErrorPolicy(99)
        with self.assertRaises(ValueError):
            ArithmeticErrorMode("bogus")
        with self.assertRaises(TypeError):
            ArithmeticErrorControl("stop")
        with self.assertRaises(TypeError):
            ArithmeticErrorPolicy(mode=ArithmeticErrorMode.STOP,
                                  stop_on_input_control=0)


class CauseAndMaskTests(unittest.TestCase):
    def test_input_control_parity_is_odd_over_the_whole_word(self):
        self.assertFalse(has_valid_operand_control(0))
        self.assertTrue(has_valid_operand_control(1))
        self.assertFalse(has_valid_operand_control(3))
        self.assertTrue(has_valid_operand_control(7))
        self.assertFalse(has_valid_operand_control(0b11 << 48))
        self.assertTrue(has_valid_operand_control((1 << 49) | (1 << 48) | 1))
        with self.assertRaises(ValueError):
            has_valid_operand_control(MASK50 + 1)

    def test_cause_encoding_bits_and_unknown_values(self):
        self.assertEqual(encode_interruption(ArithmeticInterruptionSample(
            ArithmeticErrorSignal.NONE)), 0)
        self.assertEqual(encode_interruption(ArithmeticInterruptionSample(
            PositiveOverflow)), 0)
        self.assertEqual(encode_interruption(ArithmeticInterruptionSample(
            Interruption | PositiveOverflow)), 1 << 21 | 1 << 20)
        self.assertEqual(encode_interruption(ArithmeticInterruptionSample(
            Interruption | PositiveOverflow | InvalidDivisor | InputControl,
            15)),
            (1 << 20) | (1 << 21) | (1 << 22) | 15)
        self.assertEqual(CAUSE_INTERRUPTION_BIT, 20)
        self.assertEqual(CAUSE_POSITIVE_OVERFLOW_BIT, 21)
        self.assertEqual(CAUSE_INVALID_DIVISOR_BIT, 22)
        self.assertEqual(ARITHMETIC_CAUSE_MASK, (1 << 21) | (1 << 22))
        self.assertEqual(CONTROL_CAUSE_MASK, (1 << 20) | (1 << 14))
        with self.assertRaises(ValueError):
            ArithmeticInterruptionSample(ArithmeticErrorSignal(16))
        with self.assertRaises(ValueError):
            ArithmeticInterruptionSample(Interruption, 16)
        with self.assertRaises(TypeError):
            encode_interruption("bad")

    def test_stop_flags_and_arithmetic_control_classification(self):
        both = STOP_ON_INTERNAL_INTERRUPT | STOP_ON_CONTROL_INTERRUPT
        for cause in (1 << 21, 1 << 22):
            decision = arithmetic_stop_decision(cause, 0x00C)
            self.assertTrue(decision["arithmetic"])
            self.assertFalse(decision["control"])
            self.assertEqual(decision["stop_flags"], both)
            self.assertTrue(decision["stop"])
        combined = (1 << 20) | (1 << 21) | (1 << 22)
        decision = arithmetic_stop_decision(combined, 0x004)
        self.assertTrue(decision["arithmetic"])
        self.assertTrue(decision["control"])
        self.assertEqual(decision["stop_flags"], both)
        self.assertTrue(decision["stop"])
        for status in (0x004, 0x008):
            self.assertTrue(arithmetic_stop_decision(1 << 21, status)["stop"])
        self.assertFalse(arithmetic_stop_decision(1 << 21, 0)["stop"])
        self.assertFalse(arithmetic_stop_decision(
            1 << 21, 0x00C, arithmetic_stop_blocked=True)["stop"])
        for cause in (1 << 20, 1 << 14, (1 << 20) | (1 << 14)):
            decision = arithmetic_stop_decision(cause, 0x008)
            self.assertFalse(decision["arithmetic"])
            self.assertTrue(decision["control"])
            self.assertEqual(decision["stop_flags"], STOP_ON_CONTROL_INTERRUPT)
            self.assertTrue(decision["stop"])
            self.assertTrue(arithmetic_stop_decision(
                cause, 0x008, arithmetic_stop_blocked=True)["stop"])
            self.assertFalse(arithmetic_stop_decision(cause, 0x004)["stop"])
        decision = arithmetic_stop_decision(0, 0x004)
        self.assertFalse(decision["arithmetic"])
        self.assertFalse(decision["control"])
        self.assertEqual(decision["stop_flags"], STOP_ON_INTERNAL_INTERRUPT)
        self.assertTrue(decision["stop"])
        self.assertFalse(arithmetic_stop_decision(0, 0x008)["stop"])
        with self.assertRaises(ValueError):
            arithmetic_stop_decision(0, 0x20)
        with self.assertRaises(ValueError):
            arithmetic_stop_decision(1 << 48, 0)
        with self.assertRaises(TypeError):
            arithmetic_stop_decision(0, 0, arithmetic_stop_blocked=1)

    def test_control_stop_decision_uses_pending_cause(self):
        unit = control(ArithmeticErrorMode.STOP)
        unit.begin_operation()
        unit.complete_operation(True)
        self.assertEqual(unit.pending_cause, 0x300000)
        self.assertTrue(unit.stop_decision(0x00C)["stop"])
        self.assertFalse(unit.stop_decision(0x00C, True)["stop"])
        self.assertTrue(unit.stop_decision(0x004)["stop"])
        self.assertTrue(unit.stop_decision(0x008)["stop"])
        self.assertFalse(unit.stop_decision(0)["stop"])
        self.assertEqual(unit.take_interruption(), 0x300000)
        self.assertFalse(unit.stop_decision(0x00C, False, 0)["arithmetic"])


class CompletionPolicyTests(unittest.TestCase):
    def test_overflow_policies_keep_cause_and_completion_distinct(self):
        cases = {
            ArithmeticErrorMode.STOP: (True, True, True, 0x300000),
            ArithmeticErrorMode.CONTINUE_AND_REPORT: (False, True, True, 0x300000),
            ArithmeticErrorMode.CONTINUE_ARITHMETIC_ERRORS: (False, True, True, 0x300000),
            ArithmeticErrorMode.INPUT_CONTROL_ONLY: (False, False, False, 0),
        }
        for mode, (held, reports, has_sample, cause) in cases.items():
            with self.subTest(mode=mode):
                unit = control(mode)
                unit.begin_operation()
                sample = unit.complete_operation(True)
                self.assertEqual(unit.completion_held, held)
                self.assertTrue(unit.signals & PositiveOverflow)
                self.assertEqual(unit.blocks_next_operation, reports)
                self.assertEqual(sample is not None, has_sample)
                self.assertEqual(unit.pending_cause, cause)
                self.assertEqual(unit.received_samples, 1 if reports else 0)
                if held:
                    self.assertEqual(unit.pending_release_count, 0)
                    self.assertEqual(unit.blocks_next_operation, True)
                    unit.release()
                else:
                    self.assertEqual(unit.pending_release_count, 1)
                    self.assertEqual(unit.blocks_next_operation, reports)
                    unit.apply_release_signal()
                self.assertEqual(unit.signals, ArithmeticErrorSignal.NONE)
                self.assertFalse(unit.blocks_next_operation)
                self.assertEqual(unit.take_interruption(), cause)

    def test_invalid_divisor_all_policies_and_izop_udo_end(self):
        for mode in ArithmeticErrorMode:
            with self.subTest(mode=mode):
                unit = control(mode)
                unit.begin_operation()
                unit.indicate_invalid_divisor()
                arithmetic = PositiveOverflow | InvalidDivisor
                self.assertEqual(unit.signals & arithmetic, arithmetic)
                reports = mode is not ArithmeticErrorMode.INPUT_CONTROL_ONLY
                self.assertEqual(bool(unit.signals & Interruption), reports)
                sample = unit.complete_operation(False)
                held = mode is ArithmeticErrorMode.STOP
                self.assertEqual(unit.completion_held, held)
                self.assertEqual(bool(unit.signals & InvalidDivisor), held)
                if reports:
                    self.assertIsNotNone(sample)
                    self.assertEqual(sample.signals & arithmetic, arithmetic)
                    self.assertEqual(unit.pending_cause, 0x700000)
                else:
                    self.assertIsNone(sample)
                    self.assertEqual(unit.pending_cause, 0)
                if held:
                    self.assertTrue(unit.blocks_next_operation)
                    unit.release()
                else:
                    self.assertEqual(unit.blocks_next_operation, reports)
                    unit.apply_release_signal()
                self.assertEqual(unit.signals, ArithmeticErrorSignal.NONE)
                self.assertFalse(unit.blocks_next_operation)

    def test_input_control_error_latches_interruption_and_source(self):
        unit = control(ArithmeticErrorMode.STOP)
        unit.check_input(0, 11)  # Even parity: independently bad.
        self.assertEqual(unit.signals, ArithmeticErrorSignal.NONE)
        self.assertFalse(unit.blocks_next_operation)
        unit.begin_operation()
        self.assertTrue(unit.input_control_permission)
        self.assertEqual(unit.signals, InputControl | Interruption)
        self.assertTrue(unit.blocks_next_operation)
        sample = unit.complete_operation(False)
        self.assertTrue(unit.completion_held)
        self.assertEqual(sample.signals, InputControl | Interruption)
        self.assertEqual(sample.input_source, 11)
        self.assertEqual(unit.last_sample, sample)
        self.assertEqual(unit.pending_cause, 0x100000 | 11)
        self.assertEqual(unit.latched_input_source, 11)
        unit.release()
        self.assertEqual(unit.signals, ArithmeticErrorSignal.NONE)
        self.assertEqual(unit.take_interruption(), 0x100000 | 11)

    def test_good_or_inhibited_input_creates_no_error(self):
        for word, enabled in ((1, True), (0, False), (1, False)):
            with self.subTest(word=word, enabled=enabled):
                unit = control()
                unit.check_input(word, 3, enabled=enabled)
                unit.begin_operation()
                self.assertEqual(unit.signals, ArithmeticErrorSignal.NONE)
                self.assertIsNone(unit.complete_operation(False))
                self.assertFalse(unit.completion_held)
                self.assertEqual(unit.pending_release_count, 0)
                self.assertEqual(unit.received_samples, 0)
                self.assertEqual(unit.pending_cause, 0)

    def test_first_failing_input_source_survives_later_valid_input(self):
        unit = control(ArithmeticErrorMode.STOP)
        unit.begin_operation()
        unit.check_input(0, 6)
        self.assertEqual(unit.latched_input_source, 6)
        unit.check_input(1, 7)  # Later valid input cannot erase the latch.
        sample = unit.complete_operation(False)
        self.assertEqual(sample.input_source, 6)
        self.assertEqual(unit.pending_cause, 0x100000 | 6)
        self.assertTrue(unit.completion_held)

    def test_late_input_sample_waits_for_operation_permission(self):
        unit = control(ArithmeticErrorMode.STOP)
        unit.check_input(0, 9)
        self.assertEqual(unit.signals, ArithmeticErrorSignal.NONE)
        self.assertFalse(unit.blocks_next_operation)
        unit.begin_operation()
        self.assertEqual(unit.signals, InputControl | Interruption)
        sample = unit.complete_operation(False)
        self.assertEqual(sample.input_source, 9)
        self.assertEqual(unit.pending_cause, 0x100000 | 9)
        unit.release()

    def test_input_stop_setting_is_independent_of_arithmetic_suppression(self):
        for mode in (ArithmeticErrorMode.CONTINUE_ARITHMETIC_ERRORS,
                     ArithmeticErrorMode.INPUT_CONTROL_ONLY):
            for stop in (True, False):
                with self.subTest(mode=mode, stop=stop):
                    unit = control(mode, stop_on_input=True if stop else False)
                    unit.check_input(0, 9)
                    unit.begin_operation()
                    sample = unit.complete_operation(True)  # Suppressed by input error.
                    self.assertEqual(unit.completion_held, stop)
                    self.assertEqual(sample.signals, InputControl | Interruption)
                    self.assertEqual(sample.input_source, 9)
                    self.assertEqual(unit.pending_cause, 0x100000 | 9)
                    self.assertFalse(unit.signals & PositiveOverflow)
                    if stop:
                        unit.release()
                    else:
                        self.assertTrue(unit.blocks_next_operation)
                        unit.apply_release_signal()
                    self.assertEqual(unit.signals, ArithmeticErrorSignal.NONE)
                    self.assertFalse(unit.blocks_next_operation)


class ReleaseAndRestartTests(unittest.TestCase):
    def test_continue_and_report_releases_then_restarts(self):
        unit = control(ArithmeticErrorMode.CONTINUE_AND_REPORT)
        unit.begin_operation()
        first = unit.complete_operation(True)
        self.assertTrue(unit.blocks_next_operation)
        self.assertEqual(unit.pending_release_count, 1)
        unit.apply_release_signal()
        self.assertEqual(unit.signals, ArithmeticErrorSignal.NONE)
        self.assertFalse(unit.blocks_next_operation)
        unit.begin_operation()
        self.assertIsNone(unit.complete_operation(False))
        self.assertEqual(unit.received_samples, 1)
        self.assertEqual(unit.last_sample, first)
        self.assertEqual(unit.pending_cause, 0x300000)
        self.assertTrue(unit.take_interruption())

    def test_stop_requires_release_and_preserves_delivered_cause(self):
        unit = control(ArithmeticErrorMode.STOP)
        unit.begin_operation()
        sample = unit.complete_operation(True)
        self.assertTrue(unit.blocks_next_operation)
        with self.assertRaises(ArithmeticErrorControlError):
            unit.begin_operation()
        unit.release()
        self.assertFalse(unit.blocks_next_operation)
        self.assertEqual(unit.last_sample, sample)
        self.assertEqual(unit.pending_cause, 0x300000)
        unit.begin_operation()
        unit.complete_operation(False)
        self.assertEqual(unit.received_samples, 1)
        self.assertEqual(unit.last_sample, sample)

    def test_release_sequencing_errors_are_explicit(self):
        unit = control()
        with self.assertRaises(ArithmeticErrorControlError):
            unit.release()
        with self.assertRaises(ArithmeticErrorControlError):
            unit.apply_release_signal()
        unit.begin_operation()
        with self.assertRaises(ArithmeticErrorControlError):
            unit.release()
        unit.complete_operation(False)
        with self.assertRaises(ArithmeticErrorControlError):
            unit.release()
        with self.assertRaises(ArithmeticErrorControlError):
            unit.apply_release_signal()

    def test_general_clear_resets_control_but_preserves_external_cause(self):
        unit = control(ArithmeticErrorMode.STOP)
        unit.begin_operation()
        sample = unit.complete_operation(True)
        self.assertEqual(unit.pending_cause, 0x300000)
        unit.apply_general_clear_signal()
        self.assertEqual(unit.signals, ArithmeticErrorSignal.NONE)
        self.assertFalse(unit.operation_active)
        self.assertFalse(unit.input_control_permission)
        self.assertFalse(unit.completion_held)
        self.assertFalse(unit.blocks_next_operation)
        self.assertFalse(unit.input_checked)
        self.assertEqual(unit.last_sample, sample)
        self.assertEqual(unit.pending_cause, 0x300000)
        self.assertEqual(unit.received_samples, 1)
        unit.begin_operation()
        unit.complete_operation(False)
        self.assertEqual(unit.take_interruption(), 0x300000)
        self.assertEqual(unit.take_interruption(), 0)

    def test_general_clear_cancels_pending_release_and_input_state(self):
        unit = control(ArithmeticErrorMode.CONTINUE_AND_REPORT)
        unit.begin_operation()
        unit.complete_operation(True)
        self.assertEqual(unit.pending_release_count, 1)
        unit.check_input(0, 5)
        self.assertTrue(unit.input_checked)
        unit.apply_general_clear_signal()
        self.assertEqual(unit.pending_release_count, 0)
        with self.assertRaises(ArithmeticErrorControlError):
            unit.apply_release_signal()
        unit.begin_operation()
        self.assertEqual(unit.signals, ArithmeticErrorSignal.NONE)
        self.assertIsNone(unit.complete_operation(False))

    def test_previous_release_cannot_erase_a_newer_indication(self):
        unit = control(ArithmeticErrorMode.INPUT_CONTROL_ONLY)
        unit.begin_operation()
        unit.complete_operation(True)  # Overflow only; next SPOP is not blocked.
        self.assertEqual(unit.pending_release_count, 1)
        self.assertFalse(unit.blocks_next_operation)
        unit.begin_operation()
        unit.indicate_invalid_divisor()
        self.assertEqual(unit.signals & (PositiveOverflow | InvalidDivisor),
                         PositiveOverflow | InvalidDivisor)
        unit.apply_release_signal()  # Old release sees newer versions.
        self.assertEqual(unit.signals & (PositiveOverflow | InvalidDivisor),
                         PositiveOverflow | InvalidDivisor)
        unit.complete_operation(False)
        self.assertEqual(unit.signals, PositiveOverflow)  # UDO ends at IZOP.
        self.assertEqual(unit.pending_release_count, 1)
        unit.apply_release_signal()
        self.assertEqual(unit.signals, ArithmeticErrorSignal.NONE)

    def test_repeated_operation_rechecks_unchanged_bad_input(self):
        unit = control(ArithmeticErrorMode.STOP)
        unit.check_input(0, 4)
        unit.begin_operation()
        unit.complete_operation(False)
        self.assertTrue(unit.completion_held)
        unit.release()
        unit.begin_operation()  # Stored mismatch is checked again.
        self.assertEqual(unit.signals, InputControl | Interruption)
        self.assertTrue(unit.blocks_next_operation)
        unit.apply_general_clear_signal()
        unit.begin_operation()
        self.assertEqual(unit.signals, ArithmeticErrorSignal.NONE)

    def test_discard_request_preserves_latched_signals_and_cause(self):
        unit = control(ArithmeticErrorMode.STOP)
        unit.begin_operation()
        unit.check_input(0, 4)
        self.assertEqual(unit.signals, InputControl | Interruption)
        unit.discard_logical_request()
        self.assertFalse(unit.operation_active)
        self.assertFalse(unit.input_control_permission)
        self.assertTrue(unit.input_checked)
        self.assertEqual(unit.signals, InputControl | Interruption)
        self.assertEqual(unit.latched_input_source, 4)
        with self.assertRaises(ArithmeticErrorControlError):
            unit.complete_operation(False)
        unit.apply_general_clear_signal()
        self.assertEqual(unit.signals, ArithmeticErrorSignal.NONE)

    def test_supervisor_receives_cause_at_completion(self):
        received = []

        class Supervisor:
            def latch_internal_cause(self, cause):
                received.append(cause)

        unit = control(ArithmeticErrorMode.STOP, supervisor=Supervisor())
        unit.begin_operation()
        unit.complete_operation(True)
        self.assertEqual(received, [0x300000])
        self.assertEqual(unit.pending_cause, 0x300000)
        with self.assertRaises(TypeError):
            ArithmeticErrorControl(ArithmeticErrorPolicy(), supervisor=object())


class ValidationAndReportTests(unittest.TestCase):
    def test_missing_operation_and_double_start_are_rejected(self):
        unit = control()
        with self.assertRaises(ArithmeticErrorControlError):
            unit.complete_operation(False)
        with self.assertRaises(ArithmeticErrorControlError):
            unit.indicate_invalid_divisor()
        unit.begin_operation()
        with self.assertRaises(ArithmeticErrorControlError):
            unit.begin_operation()
        unit.complete_operation(False)
        with self.assertRaises(ArithmeticErrorControlError):
            unit.complete_operation(False)
        with self.assertRaises(ArithmeticErrorControlError):
            unit.indicate_invalid_divisor()

    def test_invalid_input_arguments_do_not_mutate_state(self):
        unit = control()
        for args in ((-1, 0), (MASK50 + 1, 0), (0, -1), (0, 16)):
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    unit.check_input(*args)
                self.assertEqual(unit.signals, ArithmeticErrorSignal.NONE)
                self.assertFalse(unit.input_checked)
        with self.assertRaises(TypeError):
            unit.check_input(0, 0, enabled=1)
        with self.assertRaises(TypeError):
            unit.check_input(0.0, 0)
        with self.assertRaises(TypeError):
            unit.complete_operation(1)

    def test_report_separates_confirmed_assumptions_and_unknowns(self):
        report = control().report()
        confirmed = report["confirmed"]
        self.assertEqual(confirmed["signals"], {
            "Interruption": 1, "PositiveOverflow": 2,
            "InvalidDivisor": 4, "InputControl": 8})
        self.assertEqual(confirmed["cause_bits"]["interruption"], 20)
        self.assertEqual(confirmed["cause_bits"]["positive_overflow"], 21)
        self.assertEqual(confirmed["cause_bits"]["invalid_divisor"], 22)
        self.assertEqual(confirmed["cause_bits"]["input_source_mask"], 0x0F)
        self.assertEqual(confirmed["stop_flags"], {
            "StopOnInternalInterrupt": 0x004,
            "StopOnControlInterrupt": 0x008})
        self.assertIn("stop", confirmed["policies"])
        self.assertIn("continue_arithmetic_errors", confirmed["policies"])
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unknown"])
        self.assertIn("no netlist", report["scope"])
        self.assertNotIn("delay_ns", report)


if __name__ == "__main__":
    unittest.main()
