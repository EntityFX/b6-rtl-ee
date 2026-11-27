"""Targeted tests for the explicit event-loop observe/reference NAND graph."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from event_loop import EventLoop, EventLoopError  # noqa: E402
from event_loop_netlist import (  # noqa: E402
    COMPARE_FIELDS, MAX_DELTA, MAX_SEQ, MAX_TIME, SCHEMA, TIMING_STATUS,
    EventLoopNetlist, EventLoopNetlistError, UnsupportedEvent, build_circuit,
    build_probe_circuit, make_inputs, probe, probe_loop, probe_raw, resources,
    snapshot,
)
from netlist import Circuit, Logic  # noqa: E402
from timing import GateTiming  # noqa: E402


def declared_loop(depth=2):
    timings = tuple(GateTiming(2, source="logical-unit") for _ in range(depth))
    return EventLoop(build_probe_circuit(depth), gate_timing=timings)


class CircuitShapeTests(unittest.TestCase):
    def test_build_circuit_is_fresh_acyclic_and_real_nand(self):
        first, second = build_circuit(), build_circuit()
        self.assertIsInstance(first, Circuit)
        self.assertIsNot(first, second)
        self.assertIsNot(first.inputs["candidate0"], second.inputs["candidate0"])
        self.assertEqual(first.resources(), second.resources())
        outputs = {gate.y.index for gate in first.gates}
        self.assertEqual(len(outputs), len(first.gates))
        for gate in first.gates:
            self.assertLess(gate.a.index, gate.y.index)
            self.assertLess(gate.b.index, gate.y.index)
        exported = first.export()
        self.assertEqual(exported["schema"], "besm6-nand-netlist-v1")
        self.assertTrue(all(gate["type"] == "NAND2"
                            for gate in exported["gates"]))
        self.assertFalse(exported["physical_pinout_verified"])
        self.assertEqual(exported, build_circuit().export())

    def test_resources_come_from_a_fresh_circuit(self):
        raw = build_circuit().resources()
        summary = resources()
        net = EventLoopNetlist()
        self.assertEqual(net.resources(), summary)
        self.assertEqual(summary["nand_gates"], raw["nand_gates"])
        self.assertEqual(summary["packages"], raw["quad_nand_packages"])
        self.assertEqual(summary["quad_nand_packages"],
                         raw["quad_nand_packages"])
        self.assertEqual(summary["depth"], raw["max_logic_depth"])
        self.assertEqual(summary["max_logic_depth"], raw["max_logic_depth"])
        self.assertEqual(summary["unused_nand_sections"],
                         raw["unused_nand_sections"])
        self.assertEqual(summary["part"], "K155LA3")
        self.assertEqual(summary["sections_per_package"], 4)
        self.assertEqual(summary["packages"],
                         (summary["nand_gates"] + 3) // 4)
        self.assertEqual(summary["unused_nand_sections"],
                         summary["packages"] * 4 - summary["nand_gates"])
        self.assertEqual(net.report()["resources"], summary)

    def test_x_and_z_propagate_without_becoming_zero(self):
        x_inputs = make_inputs(now=5, candidate=5, schedule=1,
                               x_level="candidate0")
        x_raw = build_circuit().evaluate(x_inputs)
        self.assertIs(x_raw["past_reject"], Logic.X)
        self.assertIs(x_raw["accept"], Logic.X)
        with self.assertRaises(UnsupportedEvent):
            probe_raw(x_inputs)
        z_inputs = make_inputs(now=5, candidate=5, schedule=1,
                               z_level="candidate0")
        z_raw = build_circuit().evaluate(z_inputs)
        self.assertIsNot(z_raw["past_reject"], Logic.ZERO)
        with self.assertRaises(UnsupportedEvent):
            probe_raw(z_inputs)
        with self.assertRaises(UnsupportedEvent):
            probe(x_level="candidate0", z_level="candidate1")


class DecisionNetworkTests(unittest.TestCase):
    def test_past_acceptance_and_monotonicity(self):
        for candidate, expected in ((4, (1, 0, 0)),
                                    (5, (0, 1, 1)),
                                    (6, (0, 1, 1))):
            with self.subTest(candidate=candidate):
                got = probe(now=5, candidate=candidate, schedule=1,
                            declared_timing=1)
                self.assertEqual((got["past_reject"], got["accept"],
                                  got["monotonic_ok"]), expected)

    def test_undeclared_horizon_request_is_refused(self):
        got = probe(now=0, candidate=0, schedule=1, horizon_request=1,
                    declared_timing=0)
        self.assertEqual(got["reject_no_timing"], 1)
        self.assertEqual(got["accept"], 0)
        plain = probe(now=0, candidate=0, schedule=1, declared_timing=0)
        self.assertEqual(plain["reject_no_timing"], 0)
        self.assertEqual(plain["accept"], 1)

    def test_equal_time_tie_breaking(self):
        by_time = probe(time_a=1, time_b=2, delta_a=MAX_DELTA, delta_b=0,
                        seq_a=MAX_SEQ, seq_b=1)
        self.assertEqual((by_time["tie_time_lt"], by_time["tie_first_a"],
                          by_time["tie_first_b"]), (1, 1, 0))
        by_delta = probe(time_a=4, time_b=4, delta_a=2, delta_b=1,
                         seq_a=MAX_SEQ, seq_b=1)
        self.assertEqual((by_delta["tie_time_eq"], by_delta["tie_delta_lt"],
                          by_delta["tie_first_a"]), (1, 0, 0))
        by_sequence = probe(time_a=4, time_b=4, delta_a=2, delta_b=2,
                            seq_a=1, seq_b=2)
        self.assertEqual((by_sequence["tie_delta_eq"],
                          by_sequence["tie_seq_lt"],
                          by_sequence["tie_first_a"]), (1, 1, 1))
        reversed_sequence = probe(time_a=4, time_b=4, delta_a=2, delta_b=2,
                                  seq_a=2, seq_b=1)
        self.assertEqual((reversed_sequence["tie_first_a"],
                          reversed_sequence["tie_first_b"]), (0, 1))

    def test_delta_increment_and_overflow(self):
        stepped = probe(delta_a=2, zero_delay=1)
        self.assertEqual((stepped["delta_next"], stepped["delta_overflow"]),
                         (3, 0))
        held = probe(delta_a=2, zero_delay=0)
        self.assertEqual(held["delta_next"], 2)
        overflow = probe(delta_a=MAX_DELTA, zero_delay=1)
        self.assertEqual((overflow["delta_next"], overflow["delta_overflow"]),
                         (0, 1))

    def test_empty_queue_and_reset_decisions(self):
        empty = probe(now=0, candidate=0, have_pending=0, quiescent=1,
                      schedule=0, zero_delay=0)
        self.assertEqual((empty["queue_empty"], empty["empty_step_ok"],
                          empty["queue_empty_next"], empty["delta_zero"]),
                         (1, 1, 1, 1))
        busy = probe(now=0, candidate=0, have_pending=1, schedule=0)
        self.assertEqual(busy["empty_step_ok"], 0)
        cleared = probe(now=MAX_TIME, candidate=MAX_TIME, reset=1)
        self.assertEqual((cleared["reset_clears"], cleared["time_next"],
                          cleared["queue_empty_next"]), (1, 0, 1))


class CanonicalOrderTests(unittest.TestCase):
    def test_equal_time_sequence_order_matches_canonical_trace(self):
        loop = declared_loop()
        step = loop.step({"b": 1, "a": 0})
        input_events = [event for event in step.trace
                        if event.source == "input"]
        self.assertEqual([event.wire for event in input_events], ["b", "a"])
        self.assertEqual([event.time for event in input_events], [0.0, 0.0])
        self.assertEqual([event.delta for event in input_events], [0, 0])
        first = probe(time_a=0, time_b=0, delta_a=0, delta_b=0,
                      seq_a=1, seq_b=2)
        self.assertEqual((first["tie_time_eq"], first["tie_delta_eq"],
                          first["tie_first_a"]), (1, 1, 1))
        swapped = probe(time_a=0, time_b=0, delta_a=0, delta_b=0,
                        seq_a=2, seq_b=1)
        self.assertEqual(swapped["tie_first_a"], 0)
        loop.report()

    def test_delta_steps_follow_zero_delay_trace(self):
        loop = EventLoop(build_probe_circuit())
        step = loop.step({"a": 1, "b": 0})
        deltas = [event.delta for event in step.trace]
        self.assertEqual(deltas, [0, 0, 1, 2])
        for index in range(len(deltas) - 1):
            increment = int(deltas[index + 1] == deltas[index] + 1)
            got = probe(time_a=0, time_b=0, delta_a=deltas[index],
                        delta_b=deltas[index + 1], seq_a=index + 1,
                        seq_b=index + 2, zero_delay=increment)
            self.assertEqual(got["delta_next"], deltas[index] + increment)
            self.assertEqual(got["tie_delta_lt"],
                             int(deltas[index + 1] > deltas[index]))
            self.assertEqual(got["tie_first_a"], 1)
        self.assertTrue(all(event.time_ns is None for event in step.trace))
        self.assertEqual(loop.timing_status, "unknown")

    def test_monotonic_time_and_past_rejection(self):
        loop = declared_loop()
        loop.step({"a": 1, "b": 0})
        now = snapshot(loop)["now_rank"]
        self.assertGreater(now, 0)
        with self.assertRaises(ValueError) as caught:
            loop.step(horizon_ns=float(now - 1))
        self.assertIn("past", str(caught.exception))
        refused = probe(now=now, candidate=now - 1, schedule=1,
                        horizon_request=1, declared_timing=1)
        self.assertEqual(refused["past_reject"], 1)
        self.assertEqual(refused["accept"], 0)
        accepted = probe(now=now, candidate=now, schedule=1,
                         horizon_request=1, declared_timing=1)
        self.assertEqual((accepted["past_reject"], accepted["accept"]),
                         (0, 1))
        loop.step(horizon_ns=float(now))
        self.assertEqual(snapshot(loop)["now_rank"], now)

        unknown = EventLoop(build_probe_circuit())
        with self.assertRaises(ValueError) as caught:
            unknown.step(horizon_ns=0.0)
        self.assertIn("declared gate timing", str(caught.exception))
        no_timing = probe(now=0, candidate=0, schedule=1,
                          horizon_request=1, declared_timing=0)
        self.assertEqual(no_timing["reject_no_timing"], 1)

    def test_empty_queue_and_fresh_instance(self):
        loop = EventLoop(build_probe_circuit())
        step = loop.step()
        self.assertEqual((step.events, step.delta, step.pending_events),
                         (0, 0, 0))
        self.assertTrue(step.quiescent)
        self.assertEqual(step.trace, ())
        got = probe(now=0, candidate=0, have_pending=0, quiescent=1,
                    schedule=0, zero_delay=0)
        self.assertEqual(got["empty_step_ok"], 1)
        advanced = loop.step({"a": 1, "b": 0})
        self.assertGreater(advanced.events, 0)
        self.assertGreater(advanced.delta, 0)
        self.assertEqual(snapshot(loop)["now_rank"], 0)
        fresh = EventLoop(build_probe_circuit())
        self.assertEqual(snapshot(fresh)["now_rank"], 0)
        self.assertEqual(snapshot(fresh)["steps"], 0)


class ComparisonHarnessTests(unittest.TestCase):
    def test_directed_comparisons_match_without_mismatches(self):
        net = EventLoopNetlist()
        net.compare_directed()
        report = net.report()
        self.assertGreater(report["compared"], 0)
        self.assertGreater(report["cases"], 0)
        self.assertEqual(report["mismatches"], [])
        operations = report["operations"]
        for name in ("step.decision", "step.result", "tie.trace",
                     "delta.step", "empty.queue", "boundary.rank", "reset"):
            self.assertGreater(operations.get(name, 0), 0, name)
        self.assertIsInstance(net.canonical, EventLoop)

    def test_boundary_and_pseudorandom_runs_are_deterministic(self):
        boundary = EventLoopNetlist()
        boundary.compare_boundary()
        self.assertGreater(boundary.report()["compared"], 0)
        self.assertEqual(boundary.report()["mismatches"], [])
        self.assertGreater(len(boundary.report()["refusals"]), 0)

        first, second = EventLoopNetlist(), EventLoopNetlist()
        first.compare_pseudorandom(seed=27, steps=80)
        second.compare_pseudorandom(seed=27, steps=80)
        one, two = first.report(), second.report()
        self.assertEqual(one["compared"], two["compared"])
        self.assertEqual(one["cases"], two["cases"])
        self.assertEqual(one["operations"], two["operations"])
        self.assertEqual(one["mismatches"], two["mismatches"])
        self.assertEqual(one["mismatches"], [])
        self.assertGreater(one["compared"], 0)
        self.assertEqual(snapshot(first.canonical), snapshot(second.canonical))

    def test_mismatch_is_recorded_not_silently_patched(self):
        net = EventLoopNetlist()
        net.step({"a": 1}, overrides={"queue_empty_next": 0,
                                      "empty_step_ok": 1})
        report = net.report()
        self.assertEqual(len(report["mismatches"]), 2)
        fields = {item["field"]: item for item in report["mismatches"]}
        self.assertEqual(fields["queue_empty_next"]["expected"], 0)
        self.assertEqual(fields["queue_empty_next"]["observed"], 1)
        self.assertEqual(fields["empty_step_ok"]["expected"], 1)
        self.assertEqual(fields["empty_step_ok"]["observed"], 0)
        self.assertEqual(len(net.canonical.steps[0].trace), 3)
        net.reset()
        net.step({"a": 1})
        self.assertEqual(net.report()["mismatches"], [])

    def test_unknown_event_and_out_of_domain_vectors_are_refused(self):
        net = EventLoopNetlist()
        before = snapshot(net.canonical)
        with self.assertRaises(UnsupportedEvent):
            net.step({"no_such_input": 1})
        with self.assertRaises(UnsupportedEvent):
            net.step(horizon=MAX_TIME + 1)
        with self.assertRaises(UnsupportedEvent):
            net.probe(delta_a=MAX_DELTA + 1)
        with self.assertRaises(UnsupportedEvent):
            net.probe(seq_a=MAX_SEQ + 1)
        with self.assertRaises(UnsupportedEvent):
            net.probe(schedule=2)
        with self.assertRaises(TypeError):
            net.step("not a mapping")
        self.assertEqual(snapshot(net.canonical), before)
        self.assertGreater(len(net.report()["refusals"]), 0)
        self.assertEqual(net.report()["mismatches"], [])

    def test_reset_uses_fresh_instance_and_leaves_caller_unchanged(self):
        caller = declared_loop()
        caller.step({"a": 1, "b": 0})
        before, caller_report = snapshot(caller), caller.report()
        net = EventLoopNetlist()
        net.step({"a": 1, "b": 0})
        self.assertGreater(snapshot(net.canonical)["now_rank"], 0)
        net.reset()
        self.assertEqual(snapshot(net.canonical)["now_rank"], 0)
        self.assertEqual(snapshot(net.canonical)["steps"], 0)
        self.assertEqual(net.report()["compared"], 0)
        observed = net.probe(reset=1)
        self.assertEqual(observed["reset_clears"], 1)
        self.assertEqual(probe_loop(caller), before)
        self.assertEqual(caller.report(), caller_report)
        net.compare_reset()
        self.assertEqual(probe_loop(caller), before)
        self.assertEqual(caller.report(), caller_report)

    def test_caller_loop_is_never_mutated_by_comparisons(self):
        caller = declared_loop()
        caller.step({"b": 1, "a": 0})
        before, caller_report = snapshot(caller), caller.report()
        vector = {"a": 1, "b": 0}
        net = EventLoopNetlist()
        net.compare_directed()
        self.assertEqual(probe_loop(caller), before)
        self.assertEqual(caller.report(), caller_report)
        self.assertEqual(vector, {"a": 1, "b": 0})
        with self.assertRaises(TypeError):
            probe_loop(object())

    def test_report_schema_resources_and_create_only_export(self):
        net = EventLoopNetlist()
        net.compare_directed()
        report = net.report()
        for key in ("schema", "block", "compared", "mismatches", "resources",
                    "assumptions", "unmodelled", "timing_status", "verified"):
            self.assertIn(key, report)
        self.assertEqual(report["schema"], SCHEMA)
        self.assertEqual(report["timing_status"], TIMING_STATUS)
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIs(report["verified"], False)
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        for key in ("nand_gates", "packages", "quad_nand_packages", "depth",
                    "max_logic_depth", "unused_nand_sections"):
            self.assertIn(key, report["resources"])
        self.assertEqual(set(COMPARE_FIELDS), set(report["compare_fields"]))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "event_loop_report.json"
            self.assertEqual(net.export(path), path)
            written = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(written["schema"], SCHEMA)
            self.assertEqual(written["compared"], report["compared"])
            self.assertEqual(written["resources"], report["resources"])
            with self.assertRaises(FileExistsError):
                net.export(path)
        self.assertEqual(net.report(), report)

    def test_no_wall_clock_nanoseconds_or_second_scheduler(self):
        net = EventLoopNetlist()
        net.compare_directed()
        text = json.dumps(net.report())
        self.assertNotIn("MHz", text)
        self.assertNotIn("frequency_hz", text)
        self.assertNotIn("clock_period", text)
        for name in net.circuit.inputs:
            self.assertFalse(name.startswith(("ns", "freq", "pin", "hz")), name)
        for name in net.circuit.outputs:
            self.assertFalse(name.startswith(("ns", "freq", "pin", "hz")), name)
        for name in ("schedule", "advance", "event_loop"):
            self.assertFalse(hasattr(net, name), name)
        self.assertEqual(net.report()["state_owner"],
                         "event_loop.EventLoop (private instance)")
        self.assertEqual(net.report()["network"]["order_key"],
                         "(time, delta, sequence); lower key first")
        self.assertEqual(net.report()["network"]["time"],
                         "integer event ranks only; no physical quantity")
        self.assertIsInstance(EventLoopNetlistError("x"), RuntimeError)
        self.assertIsInstance(EventLoopError("x"), RuntimeError)


if __name__ == "__main__":
    unittest.main()
