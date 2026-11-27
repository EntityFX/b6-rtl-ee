"""Targeted tests for the explicit timer/slow-clock NAND reference graph."""
import copy
import json
from pathlib import Path
import random
import re
import sys
import tempfile
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from netlist import Logic  # noqa: E402
from timer_block import (  # noqa: E402
    SLOW_CLOCK_DIVISOR, SLOW_CLOCK_INTERRUPT, TIMER_INTERRUPT, TimerBlock,
)
from timer_block_netlist import (  # noqa: E402
    MAX_ADVANCE_TICKS, MAX_TIME, SCHEMA, TimerBlockNetlist,
    UnsupportedTimerPeriod, UnsupportedTimerVector, build_circuit,
    make_inputs, probe, probe_raw, probe_timer, resources,
)


class CircuitShapeTests(unittest.TestCase):
    def test_build_circuit_is_fresh_and_acyclic(self):
        first, second = build_circuit(), build_circuit()
        self.assertIsNot(first, second)
        self.assertIsNot(first.inputs["period0"], second.inputs["period0"])
        self.assertEqual(first.resources(), second.resources())
        outputs = {gate.y.index for gate in first.gates}
        self.assertEqual(len(outputs), len(first.gates))
        for gate in first.gates:
            self.assertLess(gate.a.index, gate.y.index)
            self.assertLess(gate.b.index, gate.y.index)
        exported = first.export()
        self.assertEqual(exported["schema"], "besm6-nand-netlist-v1")
        self.assertEqual(exported["timing"], "zero-delay-topological")
        self.assertFalse(exported["physical_pinout_verified"])
        self.assertTrue(all(gate["type"] == "NAND2"
                            for gate in exported["gates"]))

    def test_resources_match_gates_and_report(self):
        net = TimerBlockNetlist()
        raw = net.circuit.resources()
        counts = resources(net.circuit)
        report_counts = net.report()["resources"]
        self.assertEqual(counts["nand_gates"], len(net.circuit.gates))
        self.assertEqual(counts["packages"], (len(net.circuit.gates) + 3) // 4)
        self.assertEqual(counts["part"], "K155LA3")
        self.assertEqual(counts["sections_per_package"], 4)
        self.assertEqual(counts["unused_nand_sections"],
                         counts["packages"] * 4 - counts["nand_gates"])
        self.assertEqual(counts["depth"], raw["max_logic_depth"])
        self.assertEqual(report_counts, counts)
        self.assertEqual(resources(), counts)

    def test_source_backed_constants_are_not_invented(self):
        self.assertEqual(TIMER_INTERRUPT, 1 << 39)
        self.assertEqual(SLOW_CLOCK_INTERRUPT, 1 << 9)
        self.assertEqual(SLOW_CLOCK_DIVISOR, 4)
        self.assertEqual(probe(start=1, period=1, request_period=1)["irq_bits"],
                         0)


class InputAndProbeTests(unittest.TestCase):
    def test_start_arms_deadline_and_refuses_zero_period(self):
        started = probe(start=1, period=0, request_period=5, now=7,
                        deadline=7, running=False, slow_enable=True)
        self.assertEqual(started["start_accepted"], 1)
        self.assertEqual(started["zero_period"], 0)
        self.assertEqual(started["cancel_previous"], 1)
        self.assertEqual(started["next_running"], 1)
        self.assertEqual(started["next_period"], 5)
        self.assertEqual(started["next_deadline"], 12)
        self.assertEqual(started["next_phase"], 0)
        self.assertEqual(started["irq_bits"], 0)

        refused = probe(start=1, period=10, request_period=0, now=7,
                        deadline=17, running=True, slow_enable=True, phase=2)
        self.assertEqual(refused["zero_period"], 1)
        self.assertEqual(refused["zero_period_rejected"], 1)
        self.assertEqual(refused["start_accepted"], 0)
        self.assertEqual(refused["cancel_previous"], 0)
        self.assertEqual(refused["next_running"], 1)
        self.assertEqual(refused["next_period"], 10)
        self.assertEqual(refused["next_deadline"], 17)
        self.assertEqual(refused["next_phase"], 2)

    def test_expiry_rearm_and_fourth_pulse_slow_clock(self):
        third = probe(period=5, request_period=5, now=14, deadline=15,
                      running=True, slow_enable=True, phase=2)
        self.assertEqual(third["expiry"], 1)
        self.assertEqual(third["timer_interrupt"], 1)
        self.assertEqual(third["slow_clock_interrupt"], 0)
        self.assertEqual(third["irq_bits"], TIMER_INTERRUPT)
        self.assertEqual(third["next_deadline"], 20)
        self.assertEqual(third["next_phase"], 3)

        fourth = probe(period=5, request_period=5, now=19, deadline=20,
                       running=True, slow_enable=True, phase=3)
        self.assertEqual(fourth["expiry"], 1)
        self.assertEqual(fourth["slow_clock_interrupt"], 1)
        self.assertEqual(fourth["irq_bits"],
                         TIMER_INTERRUPT | SLOW_CLOCK_INTERRUPT)
        self.assertEqual(fourth["next_deadline"], 25)
        self.assertEqual(fourth["next_phase"], 0)

        disabled = probe(period=5, request_period=5, now=19, deadline=20,
                         running=True, slow_enable=False, phase=3)
        self.assertEqual(disabled["slow_clock_interrupt"], 0)
        self.assertEqual(disabled["irq_bits"], TIMER_INTERRUPT)

        idle = probe(period=5, request_period=5, now=13, deadline=15,
                     running=True, slow_enable=True, phase=2)
        self.assertEqual(idle["expiry"], 0)
        self.assertEqual(idle["irq_bits"], 0)
        self.assertEqual(idle["next_phase"], 2)
        self.assertEqual(idle["next_deadline"], 15)

    def test_stop_and_reset_clear_flags(self):
        stopped = probe(period=7, request_period=7, now=14, deadline=21,
                        running=True, slow_enable=True, phase=2, stop=1)
        self.assertEqual(stopped["clear_period"], 1)
        self.assertEqual(stopped["clear_slow_clock"], 1)
        self.assertEqual(stopped["clear_pulse_counter"], 1)
        self.assertEqual(stopped["clear_pending"], 0)
        self.assertEqual(stopped["next_running"], 0)
        self.assertEqual(stopped["next_period"], 0)
        self.assertEqual(stopped["next_slow_enable"], 0)
        self.assertEqual(stopped["next_phase"], 0)
        self.assertEqual(stopped["expiry"], 0)

        reset = probe(period=7, request_period=7, now=14, deadline=21,
                      running=True, slow_enable=True, phase=2, reset=1)
        self.assertEqual(reset["clear_pending"], 1)
        self.assertEqual(reset["next_running"], 0)

    def test_x_and_z_are_not_converted_to_zero(self):
        circuit = build_circuit()
        unknown_request = make_inputs(start=1, period=10, request_period=1,
                                      x_level="request_period0")
        raw = circuit.evaluate(unknown_request)
        self.assertIs(raw["zero_period"], Logic.X)
        self.assertIs(raw["start_accepted"], Logic.X)
        with self.assertRaises(UnsupportedTimerVector):
            probe_raw(unknown_request, circuit=circuit)

        floating_time = make_inputs(period=5, now=9, deadline=10,
                                    running=True, z_level="now0")
        raw = circuit.evaluate(floating_time)
        self.assertIsNot(raw["expiry"], Logic.ZERO)
        self.assertIsNot(raw["expiry"], Logic.ONE)
        with self.assertRaises(UnsupportedTimerVector):
            probe_raw(floating_time, circuit=circuit)

    def test_unsupported_values_are_explicitly_refused(self):
        with self.assertRaises(UnsupportedTimerVector):
            make_inputs(start=1, stop=1)
        with self.assertRaises(UnsupportedTimerPeriod):
            make_inputs(period=-1)
        with self.assertRaises(UnsupportedTimerPeriod):
            make_inputs(period=MAX_TIME + 1)
        with self.assertRaises(TypeError):
            make_inputs(period=True)
        with self.assertRaises(UnsupportedTimerVector):
            make_inputs(x_level="not_an_input")
        with self.assertRaises(UnsupportedTimerVector):
            make_inputs(x_level="now0", z_level="period0")
        with self.assertRaises(TypeError):
            probe_timer(object())


class CanonicalCrossCheckTests(unittest.TestCase):
    def test_directed_start_stop_rearm_script(self):
        net = TimerBlockNetlist()
        net.run([
            ("start", 10, False),
            ("advance", 10),
            ("start", 3, True),
            ("advance", 12),
            ("stop",),
            ("advance", 5),
            ("start", 2, True),
            ("advance", 8),
            ("take",),
            ("reset",),
        ])
        report = net.report()
        self.assertEqual(report["mismatches"], [])
        self.assertGreater(report["compared"], 100)
        starts = [case for case in net._cases if case["operation"] == "start"]
        self.assertEqual(len(starts), 3)
        self.assertEqual(starts[0]["fields"]["next_deadline"]["observed"], 10)
        self.assertEqual(starts[1]["fields"]["next_deadline"]["observed"], 13)
        self.assertEqual(starts[1]["fields"]["next_phase"]["observed"], 0)
        self.assertEqual(starts[2]["outcome"], "accepted")
        stop = [case for case in net._cases if case["operation"] == "stop"][0]
        self.assertEqual(stop["fields"]["clear_pulse_counter"]["observed"], 1)
        self.assertEqual(stop["state_after"]["period_ticks"], 0)
        state = net.state()
        self.assertFalse(state["running"])
        self.assertEqual((state["now"], state["pulses"],
                          state["pending_interrupts"]), (0, 0, 0))

    def test_zero_period_rejection_matches_canonical(self):
        net = TimerBlockNetlist()
        net.start(7, True)
        net.advance(7)
        before = net.state()
        record = net.start(0)
        self.assertEqual(record["outcome"], "rejected_zero_period")
        fields = record["fields"]
        self.assertEqual(fields["zero_period"]["observed"], 1)
        self.assertEqual(fields["zero_period_rejected"]["observed"], 1)
        self.assertEqual(fields["start_accepted"]["observed"], 0)
        self.assertEqual(fields["next_period"]["observed"], 7)
        self.assertEqual(fields["next_phase"]["observed"], 1)
        self.assertEqual(record["state_before"], before)
        self.assertEqual(net.state(), before)
        self.assertIn("canonical_refusal", record)
        self.assertEqual(net.report()["mismatches"], [])

    def test_pulse_count_and_simultaneous_expiry(self):
        net = TimerBlockNetlist()
        net.start(3, True)
        final = net.advance(12)
        pulses = final["canonical_pulses"]
        self.assertEqual([pulse["tick"] for pulse in pulses], [3, 6, 9, 12])
        self.assertEqual([pulse["index"] for pulse in pulses], [1, 2, 3, 4])
        self.assertEqual([pulse["slow_clock"] for pulse in pulses],
                         [0, 0, 0, 1])
        self.assertEqual([pulse["interrupt_bits"] for pulse in pulses],
                         [TIMER_INTERRUPT] * 3
                         + [TIMER_INTERRUPT | SLOW_CLOCK_INTERRUPT])
        expiry_ticks = [case["tick"] for case in net._cases
                        if case["operation"] == "advance.tick"
                        and case["outcome"] == "expiry"]
        self.assertEqual(expiry_ticks, [3, 6, 9, 12])
        self.assertEqual(net.state()["pulses"], 4)
        self.assertEqual(net.state()["pending_interrupts"],
                         TIMER_INTERRUPT | SLOW_CLOCK_INTERRUPT)
        self.assertEqual(net.report()["mismatches"], [])

    def test_reset_and_pending_boundary(self):
        net = TimerBlockNetlist()
        net.start(2, True)
        net.advance(8)
        self.assertEqual(net.state()["pending_interrupts"],
                         TIMER_INTERRUPT | SLOW_CLOCK_INTERRUPT)
        record = net.apply_reset()
        fields = record["fields"]
        self.assertEqual(fields["clear_pending"]["observed"], 1)
        self.assertEqual(fields["clear_period"]["observed"], 1)
        self.assertEqual(fields["clear_pulse_counter"]["observed"], 1)
        state = net.state()
        self.assertEqual((state["now"], state["period_ticks"], state["pulses"],
                          state["total_pulses"], state["pending_interrupts"]),
                         (0, 0, 0, 0, 0))
        self.assertEqual(net.report()["mismatches"], [])

        stopped = TimerBlockNetlist()
        stopped.start(1)
        stopped.advance(1)
        stopped.stop()
        self.assertEqual(stopped.state()["pending_interrupts"],
                         TIMER_INTERRUPT)
        self.assertEqual(stopped.report()["mismatches"], [])

    def test_pseudorandom_script_is_deterministic(self):
        def script(seed):
            random_source = random.Random(seed)
            operations = []
            for _ in range(80):
                choice = random_source.random()
                if choice < 0.35:
                    period = random_source.choice((1, 2, 3, 4, 5, 7, 8, 13))
                    operations.append(("start", period,
                                       bool(random_source.getrandbits(1))))
                elif choice < 0.8:
                    operations.append(("advance", random_source.randint(0, 12)))
                elif choice < 0.9:
                    operations.append(("stop",))
                else:
                    operations.append(("reset",))
            return operations

        operations = script(20261127)
        first, second = TimerBlockNetlist(), TimerBlockNetlist()
        first.run(operations)
        second.run(operations)
        self.assertEqual(first.report(), second.report())
        self.assertEqual(first.report()["mismatches"], [])
        self.assertGreater(first.report()["compared"], 500)
        self.assertEqual(first.state(), second.state())

    def test_probe_timer_does_not_mutate_a_caller_block(self):
        external = TimerBlock()
        external.start(5, True)
        external.advance(20)
        before_report = copy.deepcopy(external.report())
        before_log = list(external.pulse_log)
        observed = probe_timer(external)
        self.assertEqual(observed["next_phase"], external.pulses & 3)
        self.assertEqual(observed["next_deadline"], external.next_pulse_tick)
        self.assertEqual(external.report(), before_report)
        self.assertEqual(external.pulse_log, before_log)

        net = TimerBlockNetlist()
        net.run([("start", 3, True), ("advance", 9), ("stop",)])
        self.assertEqual(external.report(), before_report)

    def test_mismatches_are_recorded_not_patched(self):
        class FlippedCircuit:
            def __init__(self, real):
                self.real = real

            def evaluate(self, inputs):
                outputs = dict(self.real.evaluate(inputs))
                outputs["slow_clock_interrupt"] = (
                    Logic.ZERO if outputs["slow_clock_interrupt"] is Logic.ONE
                    else Logic.ONE)
                return outputs

            def resources(self):
                return self.real.resources()

        net = TimerBlockNetlist()
        net.start(4, True)
        net.circuit = FlippedCircuit(net.circuit)
        net.advance(16)
        mismatches = net.report()["mismatches"]
        slow = [item for item in mismatches
                if item["field"] == "slow_clock_interrupt"]
        self.assertTrue(slow)
        self.assertTrue(any(item["expected"] == 1 and item["observed"] == 0
                            for item in slow))
        self.assertFalse(net.report()["verified"])

    def test_advance_guards_are_explicit(self):
        net = TimerBlockNetlist()
        self.assertEqual(net.state()["now"], 0)
        with self.assertRaises(UnsupportedTimerVector):
            net.advance(MAX_ADVANCE_TICKS)
        with self.assertRaises(UnsupportedTimerVector):
            net.advance(MAX_TIME + 1)
        with self.assertRaises(ValueError):
            net.advance(-1)
        with self.assertRaises(TypeError):
            net.advance(1.0)
        self.assertEqual(net.state()["now"], 0)
        self.assertEqual(net.report()["compared"], 0)


class ReportAndExportTests(unittest.TestCase):
    def test_report_schema_and_no_unsupported_claims(self):
        net = TimerBlockNetlist()
        net.run([("start", 4, True), ("advance", 16)])
        report = net.report()
        for key in ("schema", "block", "compared", "mismatches", "resources",
                    "assumptions", "unmodelled", "timing_status", "verified"):
            self.assertIn(key, report)
        self.assertEqual(report["schema"], SCHEMA)
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIs(report["verified"], False)
        self.assertEqual(report["mismatches"], [])
        for key in ("nand_gates", "packages", "depth",
                    "unused_nand_sections"):
            self.assertIn(key, report["resources"])
        self.assertEqual(report["interrupt_bits"]["timer"], TIMER_INTERRUPT)
        self.assertEqual(report["interrupt_bits"]["slow_clock"],
                         SLOW_CLOCK_INTERRUPT)
        forbidden = re.compile(
            r"\b(ns|Hz|MHz|GHz|nanosecond|frequency|wall-clock|pinout|GE)\b",
            re.IGNORECASE)
        self.assertIsNone(forbidden.search(json.dumps(report)),
                          json.dumps(report))

    def test_export_is_create_only_and_deterministic(self):
        operations = [("start", 5, True), ("advance", 20), ("stop",)]
        first, second = TimerBlockNetlist(), TimerBlockNetlist()
        first.run(operations)
        second.run(operations)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "timer-report.json"
            self.assertEqual(first.export(path), path)
            initial = path.read_text(encoding="utf-8")
            with self.assertRaises(FileExistsError):
                first.export(path)
            self.assertEqual(path.read_text(encoding="utf-8"), initial)
            other = Path(directory) / "timer-report-2.json"
            second.export(other)
            self.assertEqual(other.read_text(encoding="utf-8"), initial)
            payload = json.loads(initial)
            self.assertEqual(payload["schema"], SCHEMA)
            self.assertEqual(payload["netlist"]["schema"],
                             "besm6-nand-netlist-v1")


if __name__ == "__main__":
    unittest.main()
