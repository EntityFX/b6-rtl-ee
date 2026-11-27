"""Targeted tests for the explicit АУ error-control NAND network."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from error_control import (  # noqa: E402
    MASK50, ArithmeticErrorControl, ArithmeticErrorControlError,
    ArithmeticErrorMode, ArithmeticErrorPolicy, ArithmeticErrorSignal,
    ArithmeticInterruptionSample, arithmetic_stop_decision,
)
from error_control_netlist import (  # noqa: E402
    CAUSE_WIDTH, EVENT_BITS, EVENT_CODES, MODE_CODES, SCHEMA, SIGNAL_COUNT,
    Case, ErrorControlNetlist, Step, UnsupportedErrorControlCase,
    build_circuit, resources,
)
from netlist import Logic, bus_inputs, bus_value  # noqa: E402


class _Recorder:
    """Private supervisor double: records causes, executes no guest code."""

    def __init__(self):
        self.causes = []

    def latch_internal_cause(self, cause):
        self.causes.append(cause)


def zero_state():
    return {
        "signals": 0, "versions": (0,) * SIGNAL_COUNT,
        "op_active": False, "permission": False, "held": False,
        "mismatch": False, "input_checked": False, "input_source": 0,
        "latched_source": 0, "release_valid": False,
        "release_versions": (0,) * SIGNAL_COUNT, "cause": 0, "received": 0,
    }


def stop_probe(net, cause, status, blocked):
    inputs = net.make_inputs(
        zero_state(), Step("take"), mode=ArithmeticErrorMode.STOP,
        stop_on_input=True, status=status, arith_blocked=blocked)
    inputs.update(bus_inputs("cause", CAUSE_WIDTH, cause))
    return net.probe(inputs)


class CircuitShapeTests(unittest.TestCase):
    def test_build_circuit_is_fresh_and_acyclic(self):
        first, second = build_circuit(), build_circuit()
        self.assertIsNot(first, second)
        self.assertIsNot(first.inputs["signal0"], second.inputs["signal0"])
        self.assertEqual(first.resources(), second.resources())
        self.assertEqual(len({gate.y.index for gate in first.gates}),
                         len(first.gates))
        for gate in first.gates:
            self.assertLess(gate.a.index, gate.y.index)
            self.assertLess(gate.b.index, gate.y.index)
        exported = first.export()
        self.assertEqual(exported["schema"], "besm6-nand-netlist-v1")
        self.assertTrue(all(gate["type"] == "NAND2"
                            for gate in exported["gates"]))
        self.assertFalse(exported["physical_pinout_verified"])

    def test_resources_match_the_built_gates(self):
        net = ErrorControlNetlist()
        got = net.resources()
        self.assertEqual(got["part"], "K155LA3")
        self.assertEqual(got["sections_per_package"], 4)
        self.assertEqual(got["nand_gates"], len(net.circuit.gates))
        self.assertEqual(got["packages"], (got["nand_gates"] + 3) // 4)
        self.assertEqual(got["unused_nand_sections"],
                         got["packages"] * 4 - got["nand_gates"])
        self.assertEqual(got["depth"],
                         net.circuit.resources()["max_logic_depth"])
        self.assertEqual(got, resources(net.circuit))

    def test_report_schema_and_no_timing_claim(self):
        net = ErrorControlNetlist()
        net.run(net.build_directed_cases()[:2])
        report = net.report()
        for key in ("schema", "block", "compared", "mismatches", "resources",
                    "assumptions", "unmodelled", "timing_status", "verified"):
            self.assertIn(key, report)
        self.assertEqual(report["schema"], SCHEMA)
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIs(report["verified"], False)
        self.assertEqual(report["mismatches"], [])
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertEqual(report["guest_handler"], "not executed")
        for key in ("nand_gates", "packages", "depth",
                    "unused_nand_sections"):
            self.assertIn(key, report["resources"])
        self.assertGreater(report["compared"], 0)


class InputAndRefusalTests(unittest.TestCase):
    def test_unknown_event_word_source_and_mode_are_refused(self):
        with self.assertRaises(ValueError):
            Step("bogus")
        with self.assertRaises(ValueError):
            Step("check", word=-1)
        with self.assertRaises(ValueError):
            Step("check", word=MASK50 + 1)
        with self.assertRaises(ValueError):
            Step("check", source=16)
        with self.assertRaises(TypeError):
            Step("check", enabled=1)
        with self.assertRaises(TypeError):
            Step("complete", positive_overflow=0)
        with self.assertRaises(TypeError):
            ErrorControlNetlist.snapshot(object())
        with self.assertRaises(UnsupportedErrorControlCase):
            ErrorControlNetlist.make_inputs(
                zero_state(), Step("take"), mode="bogus",
                stop_on_input=True)
        with self.assertRaises(TypeError):
            Case(name="bad", mode="stop", steps=(Step("begin"),))
        with self.assertRaises(ValueError):
            Case(name="bad", mode=ArithmeticErrorMode.STOP,
                 steps=(Step("begin"),), status=0x20)
        with self.assertRaises(ValueError):
            ArithmeticInterruptionSample(ArithmeticErrorSignal(16))
        self.assertEqual(EVENT_CODES["take"], max(EVENT_CODES.values()))
        self.assertLess(max(EVENT_CODES.values()), 1 << EVENT_BITS)
        self.assertEqual(set(MODE_CODES.values()), {0, 1, 2, 3})

    def test_x_and_z_inputs_are_not_converted_to_zero(self):
        net = ErrorControlNetlist()
        inputs = net.make_inputs(
            zero_state(), Step("check", word=1, enabled=True),
            mode=ArithmeticErrorMode.STOP, stop_on_input=True)
        inputs["word0"] = "X"
        raw = net.circuit.evaluate(inputs)
        self.assertIs(raw["parity"], Logic.X)
        self.assertIs(raw["mismatch_new"], Logic.X)
        with self.assertRaises(ValueError):
            net.probe(inputs)

        inputs = net.make_inputs(
            zero_state(), Step("begin"), mode=ArithmeticErrorMode.STOP,
            stop_on_input=True)
        inputs["signal0"] = "Z"
        raw = net.circuit.evaluate(inputs)
        self.assertIs(raw["blocks_next"], Logic.X)
        with self.assertRaises(ValueError):
            bus_value(raw, "signal_next", SIGNAL_COUNT)

        with self.assertRaises(ValueError):
            net.make_inputs(zero_state(), Step("check", word="X"),
                            mode=ArithmeticErrorMode.STOP, stop_on_input=True)

    def test_unsupported_event_code_is_explicit(self):
        net = ErrorControlNetlist()
        inputs = net.make_inputs(
            zero_state(), Step("take"), mode=ArithmeticErrorMode.STOP,
            stop_on_input=True)
        inputs.update(bus_inputs("event", EVENT_BITS, 15))
        self.assertEqual(net.probe(inputs)["unsupported_event"], 1)


class NetlistLogicTests(unittest.TestCase):
    def test_parity_and_input_control_permission_inputs(self):
        net = ErrorControlNetlist()
        for word, enabled, want_mismatch in (
                (0, True, 1), (1, True, 0), (3, True, 1),
                (MASK50, True, 1), (0, False, 0), (MASK50 - 1, True, 0)):
            with self.subTest(word=word, enabled=enabled):
                got = net.probe(net.make_inputs(
                    zero_state(), Step("check", word=word, enabled=enabled),
                    mode=ArithmeticErrorMode.STOP, stop_on_input=True))
                self.assertEqual(got["parity"], word.bit_count() & 1)
                self.assertEqual(got["mismatch_new"], want_mismatch)

    def test_cause_encoding_bits_and_input_source(self):
        net = ErrorControlNetlist()
        state = zero_state()
        state.update({
            "signals": 0b1011,  # interruption + overflow + input control
            "versions": (1, 1, 0, 1),
            "latched_source": 9, "input_source": 3,
        })
        inputs = net.make_inputs(
            state, Step("complete"), mode=ArithmeticErrorMode.STOP,
            stop_on_input=True, status=0x00C)
        got = net.probe(inputs)
        self.assertEqual(got["delivery_valid"], 1)
        self.assertEqual(got["delivery_signals"], 0b1011)
        self.assertEqual(got["delivery_source"], 9)
        self.assertEqual(got["delivery_cause"],
                         (1 << 20) | (1 << 21) | 9)
        inputs = net.make_inputs(
            state, Step("complete"),
            mode=ArithmeticErrorMode.INPUT_CONTROL_ONLY, stop_on_input=True)
        got = net.probe(inputs)
        self.assertEqual(got["delivery_signals"], 0b1001)
        self.assertEqual(got["delivery_cause"], (1 << 20) | 9)

        state["signals"] = 0b0100  # invalid divisor only, no interruption
        inputs = net.make_inputs(
            state, Step("complete"), mode=ArithmeticErrorMode.STOP,
            stop_on_input=True)
        got = net.probe(inputs)
        self.assertEqual(got["delivery_valid"], 0)
        self.assertEqual(got["delivery_cause"], 0)

        state["signals"] = 0b1111
        inputs = net.make_inputs(
            state, Step("complete"), mode=ArithmeticErrorMode.STOP,
            stop_on_input=True)
        got = net.probe(inputs)
        self.assertEqual(got["delivery_cause"],
                         (1 << 20) | (1 << 21) | (1 << 22) | 9)

    def test_stop_classification_matches_canonical_rule(self):
        net = ErrorControlNetlist()
        statuses = (0x000, 0x004, 0x008, 0x00C, 0x40F)
        causes = (0, 1 << 21, 1 << 22, (1 << 21) | (1 << 22),
                  1 << 20, 1 << 14, (1 << 20) | (1 << 21) | 15)
        for cause in causes:
            for status in statuses:
                for blocked in (False, True):
                    with self.subTest(cause=cause, status=status,
                                      blocked=blocked):
                        want = arithmetic_stop_decision(cause, status, blocked)
                        got = stop_probe(net, cause, status, blocked)
                        self.assertEqual(got["arithmetic"],
                                         int(want["arithmetic"]))
                        self.assertEqual(got["control"], int(want["control"]))
                        self.assertEqual(got["stop_internal"],
                                         int(bool(status & 0x004)))
                        self.assertEqual(got["stop_control"],
                                         int(bool(status & 0x008)))
                        self.assertEqual(
                            got["stop_flags"],
                            ((1 if want["stop_flags"] & 0x004 else 0)
                             | (2 if want["stop_flags"] & 0x008 else 0)))
                        self.assertEqual(got["halt"], int(want["stop"]))

    def test_hold_release_and_clear_transition_outputs(self):
        net = ErrorControlNetlist()
        for mode in ArithmeticErrorMode:
            with self.subTest(mode=mode):
                state = zero_state()
                state.update({
                    "signals": 0b0011,
                    "versions": (1, 2, 0, 0),
                    "op_active": True, "permission": True,
                })
                got = net.probe(net.make_inputs(
                    state, Step("complete", positive_overflow=True),
                    mode=mode, stop_on_input=True))
                want_hold = mode is ArithmeticErrorMode.STOP
                self.assertEqual(got["held_next"], int(want_hold))
                self.assertEqual(got["op_active_next"], 0)
                self.assertEqual(got["permission_next"], 0)
                self.assertEqual(got["release_valid_next"], int(not want_hold))
                want_cause = (1 << 20)
                if mode is not ArithmeticErrorMode.INPUT_CONTROL_ONLY:
                    want_cause |= 1 << 21
                self.assertEqual(got["cause_next"], want_cause)

                held_state = dict(state, held=True)
                released = net.probe(net.make_inputs(
                    held_state, Step("release_single"), mode=mode,
                    stop_on_input=True))
                self.assertEqual(released["signal_next"], 0)
                self.assertEqual(released["held_next"], 0)
                self.assertEqual(released["cause_next"], 0)

                cleared = net.probe(net.make_inputs(
                    held_state, Step("clear"), mode=mode, stop_on_input=True))
                self.assertEqual(cleared["signal_next"], 0)
                self.assertEqual(cleared["held_next"], 0)
                self.assertEqual(cleared["input_checked_next"], 0)
                self.assertEqual(cleared["version_next"], 0x21)


class CanonicalCrossCheckTests(unittest.TestCase):
    def test_directed_sequences_match_the_private_canonical_block(self):
        net = ErrorControlNetlist()
        net.run(net.build_directed_cases())
        report = net.report()
        self.assertEqual(report["mismatches"], [])
        self.assertGreater(report["compared"], 0)
        self.assertEqual(report["coverage"]["directed"],
                         len(net.build_directed_cases()))
        self.assertEqual(report["outcomes"]["refused"], 0)

    def test_boundary_and_pseudorandom_sequences_match(self):
        net = ErrorControlNetlist(random_cases=32)
        net.run()
        report = net.report()
        self.assertEqual(report["mismatches"], [])
        self.assertGreater(report["compared"], 1000)
        self.assertEqual(report["coverage"]["boundary"],
                         len(net.build_boundary_cases()))
        self.assertEqual(report["coverage"]["random"], 32)
        self.assertEqual(report["outcomes"]["refused"], 0)

    def test_simultaneous_causes_include_all_cause_bits(self):
        recorder = _Recorder()
        unit = ArithmeticErrorControl(
            ArithmeticErrorPolicy(ArithmeticErrorMode.STOP, True),
            supervisor=recorder)
        unit.check_input(0, 15)
        unit.begin_operation()
        unit.indicate_invalid_divisor()
        sample = unit.complete_operation(True)
        self.assertIsNotNone(sample)
        cause = (1 << 20) | (1 << 21) | (1 << 22) | 15
        self.assertEqual(recorder.causes, [cause])
        self.assertEqual(unit.pending_cause, cause)
        self.assertTrue(unit.completion_held)

        net = ErrorControlNetlist()
        net.run([Case(
            name="simultaneous:targeted", mode=ArithmeticErrorMode.STOP,
            steps=(Step("check", word=0, source=15), Step("begin"),
                   Step("udo"), Step("complete", positive_overflow=True),
                   Step("release_single"), Step("take")))])
        self.assertEqual(net.report()["mismatches"], [])
        self.assertGreater(net.report()["compared"], 0)

    def test_release_hold_reset_and_version_race_match(self):
        net = ErrorControlNetlist()
        net.run([
            Case(name="hold", mode=ArithmeticErrorMode.STOP,
                 steps=(Step("begin"), Step("complete", positive_overflow=True),
                        Step("release_single"), Step("begin"),
                        Step("complete"))),
            Case(name="clear",
                 mode=ArithmeticErrorMode.CONTINUE_AND_REPORT,
                 steps=(Step("begin"), Step("complete", positive_overflow=True),
                        Step("check", word=0, source=5), Step("clear"),
                        Step("begin"), Step("complete"))),
            Case(name="race", mode=ArithmeticErrorMode.INPUT_CONTROL_ONLY,
                 steps=(Step("begin"), Step("complete", positive_overflow=True),
                        Step("begin"), Step("udo"), Step("release_queued"),
                        Step("complete"), Step("release_queued"))),
        ])
        report = net.report()
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["outcomes"]["applied"], 18)
        self.assertEqual(report["outcomes"]["refused"], 0)

    def test_mismatches_are_recorded_not_patched(self):
        net = ErrorControlNetlist()
        # An illegal release is an explicit canonical refusal, not a skip.
        net.run([Case(name="bad-sequence", mode=ArithmeticErrorMode.STOP,
                      steps=(Step("release_queued"),))])
        report = net.report()
        self.assertEqual(report["outcomes"]["refused"], 1)
        self.assertEqual(len(report["mismatches"]), 1)
        self.assertEqual(report["mismatches"][0]["field"], "canonical_action")
        self.assertEqual(report["mismatches"][0]["case"], "bad-sequence")
        self.assertIn("refused", report["mismatches"][0]["observed"])

    def test_caller_state_is_not_mutated_and_guest_handler_absent(self):
        caller_supervisor = _Recorder()
        caller = ArithmeticErrorControl(
            ArithmeticErrorPolicy(ArithmeticErrorMode.CONTINUE_AND_REPORT),
            supervisor=caller_supervisor)
        caller.begin_operation()
        caller.complete_operation(True)
        state_before = ErrorControlNetlist.snapshot(caller)
        causes_before = list(caller_supervisor.causes)
        cause_before = caller.pending_cause

        net = ErrorControlNetlist(random_cases=8)
        net.run()
        self.assertEqual(ErrorControlNetlist.snapshot(caller), state_before)
        self.assertEqual(caller_supervisor.causes, causes_before)
        self.assertEqual(caller.pending_cause, cause_before)
        self.assertEqual(net.report()["mismatches"], [])
        self.assertEqual(net.report()["guest_handler"], "not executed")
        self.assertEqual(net.report()["state_owner"],
                         "chips.error_control.ArithmeticErrorControl")

        with self.assertRaises(ArithmeticErrorControlError):
            caller.begin_operation()
        caller.apply_release_signal()
        caller.begin_operation()
        self.assertIsNone(caller.complete_operation(False))

    def test_reset_clears_observations_only_and_runs_are_deterministic(self):
        first, second = ErrorControlNetlist(random_cases=12), ErrorControlNetlist(random_cases=12)
        report_one = first.run()
        report_two = second.run()
        self.assertEqual(report_one, report_two)
        circuit = first.circuit
        self.assertIs(first.reset(), first)
        report = first.report()
        self.assertEqual(report["compared"], 0)
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["cases"], 0)
        self.assertEqual(report["coverage"],
                         {"directed": 0, "boundary": 0, "random": 0})
        self.assertIs(first.circuit, circuit)
        self.assertGreater(circuit.resources()["nand_gates"], 0)

    def test_export_is_create_only(self):
        net = ErrorControlNetlist()
        temp_root = Path("C:/Users/sysadm/AppData/Local/Temp/opencode")
        with tempfile.TemporaryDirectory(
                dir=str(temp_root) if temp_root.is_dir() else None) as folder:
            path = Path(folder) / "error_control_netlist.json"
            self.assertEqual(net.export_netlist(path), path)
            with path.open(encoding="utf-8") as stream:
                exported = json.load(stream)
            self.assertEqual(exported["schema"], "besm6-nand-netlist-v1")
            self.assertEqual(len(exported["gates"]), len(net.circuit.gates))
            with self.assertRaises(FileExistsError):
                net.export_netlist(path)


if __name__ == "__main__":
    unittest.main()
