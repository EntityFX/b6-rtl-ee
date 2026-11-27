"""Targeted tests for the explicit logical CLK/reset NAND network."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from clock_reset import (  # noqa: E402
    DEFAULT_PHASES, RESET_ASSERTED, RESET_RELEASING, RESET_RELEASED,
    ClockReset,
)
from clock_reset_netlist import (  # noqa: E402
    MAX_HOLD, MAX_PHASES, SCHEMA, ClockResetNetlist, UnsupportedSequence,
    UnsatisfiableHold, build_circuit, make_inputs, probe, probe_step, snapshot,
)
from netlist import Circuit, Logic  # noqa: E402


class CircuitShapeTests(unittest.TestCase):
    def test_build_circuit_is_fresh_and_acyclic(self):
        first, second = build_circuit(), build_circuit()
        self.assertIsInstance(first, Circuit)
        self.assertIsNot(first, second)
        self.assertIsNot(first.inputs["phase0"], second.inputs["phase0"])
        self.assertEqual(first.resources(), second.resources())
        outputs = {gate.y.index for gate in first.gates}
        self.assertEqual(len(outputs), len(first.gates))
        for gate in first.gates:
            self.assertLess(gate.a.index, gate.y.index)
            self.assertLess(gate.b.index, gate.y.index)
        exported = first.export()
        self.assertEqual(exported["schema"], "besm6-nand-netlist-v1")
        self.assertTrue(all(g["type"] == "NAND2" for g in exported["gates"]))
        self.assertFalse(exported["physical_pinout_verified"])
        self.assertEqual(exported, build_circuit().export())

    def test_resources_match_the_built_gates(self):
        net = ClockResetNetlist()
        resources = net.resources()
        self.assertEqual(resources["part"], "K155LA3")
        self.assertEqual(resources["sections_per_package"], 4)
        self.assertEqual(resources["nand_gates"], len(net.circuit.gates))
        self.assertEqual(resources["packages"],
                         (resources["nand_gates"] + 3) // 4)
        self.assertEqual(resources["unused_nand_sections"],
                         resources["packages"] * 4 - resources["nand_gates"])
        self.assertEqual(resources["depth"],
                         net.circuit.resources()["max_logic_depth"])

    def test_x_and_z_propagate_instead_of_becoming_zero(self):
        net = ClockResetNetlist()
        snap = net.snapshot()
        inputs = make_inputs(snap, "tick")
        inputs["reset_asserted"] = "X"
        raw = net.circuit.evaluate(inputs)
        self.assertIs(raw["asserted_next"], Logic.X)

        inputs = make_inputs(snap, "tick")
        inputs["phase0"] = "Z"
        raw = net.circuit.evaluate(inputs)
        self.assertTrue(any(raw[f"phase_next{i}"] is Logic.X
                            for i in range(MAX_PHASES)))
        with self.assertRaises(ValueError):
            probe(inputs)  # decoding refuses non-binary outputs
        with self.assertRaises(ValueError):
            make_inputs(dict(snap, hold="X"), "tick")
        with self.assertRaises(ValueError):
            make_inputs(dict(snap, clock_enable="Z"), "tick")


class LogicalPhaseTests(unittest.TestCase):
    def test_phase_order_and_full_cycle(self):
        net = ClockResetNetlist()
        clock = ClockReset()
        seen = []
        for _ in range(4):
            seen.append(probe_step(net.snapshot(clock), "tick")["phase_next_index"])
            clock.tick()
        self.assertEqual(seen, [1, 2, 3, 0])
        snap = net.snapshot(clock)
        got = probe_step(snap, "tick")
        self.assertEqual(got["step_taken"], 1)
        self.assertEqual(got["cycle_done"], 0)
        self.assertEqual(got["phase_next_index"], 1)

        clock.phase = "P4"
        got = probe_step(net.snapshot(clock), "tick")
        self.assertEqual(got["phase_next_index"], 0)
        self.assertEqual(got["cycle_done"], 1)

    def test_enable_stop_and_alignment_gate_steps(self):
        net = ClockResetNetlist()
        clock = ClockReset()
        clock.stop()
        got = probe_step(net.snapshot(clock), "tick")
        self.assertEqual(got["step_taken"], 0)
        self.assertEqual(got["gated"], 1)
        self.assertEqual(got["phase_next_index"], 0)
        self.assertEqual(got["stopped_next"], 1)
        got = probe_step(net.snapshot(clock), "start")
        self.assertEqual(got["step_taken"], 0)
        self.assertEqual(got["stopped_next"], 0)

        clock.start()
        clock.clock_enable = False
        got = probe_step(net.snapshot(clock), "tick")
        self.assertEqual(got["gated"], 1)
        self.assertEqual(got["enabled_next"], 0)
        got = probe_step(net.snapshot(clock), "enable")
        self.assertEqual(got["enabled_next"], 1)

        clock.clock_enable = True
        got = probe_step(net.snapshot(clock), "align", target_phase="P3")
        self.assertEqual(got["step_taken"], 0)
        self.assertEqual(got["phase_aligned"], 1)
        self.assertEqual(got["phase_next_index"], 2)
        self.assertEqual(got["cycle_done"], 0)

    def test_hold_decrement_and_release_share_the_wrap_step(self):
        net = ClockResetNetlist()
        clock = ClockReset()
        clock.reset(1)
        clock.release_reset()  # pending while the hold is still active
        clock.phase = "P4"
        got = probe_step(net.snapshot(clock), "tick")
        self.assertEqual(got["step_taken"], 1)
        self.assertEqual(got["cycle_done"], 1)
        self.assertEqual(got["hold_decrement"], 1)
        self.assertEqual(got["hold_expired"], 1)
        self.assertEqual(got["at_release_phase"], 1)
        self.assertEqual(got["release_done"], 1)
        self.assertEqual(got["pending_release"], 0)
        self.assertEqual(got["asserted_next"], 0)
        self.assertEqual(got["reset_state"], RESET_RELEASED)

    def test_pending_release_waits_for_release_phase(self):
        net = ClockResetNetlist()
        clock = ClockReset(release_phase="P3")
        clock.reset(1)
        clock.release_reset()
        for _ in range(4):
            clock.tick()
        self.assertEqual(clock.reset_hold_remaining, 0)
        self.assertEqual(clock.phase, "P1")

        got = probe_step(net.snapshot(clock), "tick")  # P2, still pending
        self.assertEqual(got["phase_next_index"], 1)
        self.assertEqual(got["release_done"], 0)
        self.assertEqual(got["pending_release"], 1)
        self.assertEqual(got["reset_state"], RESET_RELEASING)

        clock.tick()  # observation above did not advance the canonical clock
        got = probe_step(net.snapshot(clock), "tick")  # P3 releases
        self.assertEqual(got["phase_next_index"], 2)
        self.assertEqual(got["release_done"], 1)
        self.assertEqual(got["pending_release"], 0)
        self.assertEqual(got["reset_state"], RESET_RELEASED)

    def test_general_clear_realigns_and_clears_pending(self):
        net = ClockResetNetlist()
        clock = ClockReset(release_phase="P3")
        clock.reset(1)
        clock.release_reset()
        clock.phase = "P3"
        got = probe_step(net.snapshot(clock), "reset", cycles=3)
        self.assertEqual(got["general_clear"], 1)
        self.assertEqual(got["pending_cleared"], 1)
        self.assertEqual(got["phase_aligned"], 1)
        self.assertEqual(got["step_taken"], 0)
        self.assertEqual(got["cycle_done"], 0)
        self.assertEqual(got["hold_next_index"], 3)
        self.assertEqual(got["hold_expired"], 0)
        self.assertEqual(got["phase_next_index"], 0)
        self.assertEqual(got["pending_release"], 0)
        self.assertEqual(got["asserted_next"], 1)
        self.assertEqual(got["reset_state"], RESET_ASSERTED)


class CanonicalComparisonTests(unittest.TestCase):
    def test_directed_sequences_match_and_do_not_mutate_a_caller(self):
        caller = ClockReset(phases=("A", "B", "C"), release_phase="B")
        caller.reset(2)
        before, before_report = snapshot(caller), caller.report()
        net = ClockResetNetlist()
        net.compare_directed()
        self.assertEqual(snapshot(caller), before)
        self.assertEqual(caller.report(), before_report)

        report = net.report()
        self.assertGreater(report["compared"], 0)
        self.assertEqual(report["mismatches"], [])
        self.assertGreater(net.snapshot()["tick_count"], 0)
        self.assertIs(net.canonical, net.canonical)
        self.assertIsInstance(net.canonical, ClockReset)

    def test_boundary_sequences_match(self):
        net = ClockResetNetlist()
        net.compare_boundary()
        report = net.report()
        self.assertGreater(report["compared"], 0)
        self.assertEqual(report["mismatches"], [])
        self.assertGreater(report["commands"].get("reset", 0), 0)
        self.assertEqual(report["phases"], list(DEFAULT_PHASES))

    def test_repeated_reset_clears_pending_release(self):
        net = ClockResetNetlist()
        net.compare_repeated_reset()
        report = net.report()
        self.assertEqual(report["commands"]["reset"], 3)
        self.assertEqual(report["mismatches"], [])
        self.assertFalse(net.snapshot()["reset_asserted"])
        self.assertEqual(net.snapshot()["reset_releases"], 2)
        self.assertEqual(net.snapshot()["reset_assertions"], 3)

    def test_pseudorandom_sequence_is_deterministic(self):
        first, second = ClockResetNetlist(), ClockResetNetlist()
        first.compare_pseudorandom(seed=6, steps=120)
        second.compare_pseudorandom(seed=6, steps=120)
        one, two = first.report(), second.report()
        self.assertEqual(one["compared"], two["compared"])
        self.assertEqual(one["commands"], two["commands"])
        self.assertEqual(one["mismatches"], two["mismatches"])
        self.assertGreater(one["compared"], 0)
        self.assertEqual(one["mismatches"], [])

        third = ClockResetNetlist()
        third.compare_pseudorandom(seed=6, steps=120)
        again = third.report()
        self.assertEqual(again["compared"], one["compared"])
        self.assertEqual(again["commands"], one["commands"])
        self.assertEqual(again["mismatches"], one["mismatches"])
        self.assertEqual(third.snapshot()["tick_count"],
                         first.snapshot()["tick_count"])

    def test_impossible_hold_is_refused_explicitly(self):
        net = ClockResetNetlist()
        refusals = net.compare_impossible_hold()
        self.assertEqual(len(refusals), 3)
        self.assertEqual({item["error"] for item in refusals},
                         {"UnsupportedSequence", "UnsatisfiableHold"})
        self.assertEqual(len([item for item in refusals
                              if item["error"] == "UnsatisfiableHold"]), 2)
        self.assertEqual(net.report()["mismatches"], [])
        with self.assertRaises(UnsatisfiableHold):
            net.compare_hold_budget(3, 4)
        with self.assertRaises(UnsupportedSequence):
            net.compare_hold_budget(MAX_HOLD + 1, 64)
        before = net.snapshot()
        with self.assertRaises(UnsupportedSequence):
            net.step("release")
        self.assertEqual(net.snapshot(), before)

    def test_mismatch_is_recorded_not_silently_patched(self):
        net = ClockResetNetlist()
        net.step("tick", overrides={"step_taken": 0, "cycle_done": 1})
        report = net.report()
        self.assertEqual(len(report["mismatches"]), 2)
        fields = {item["field"]: item for item in report["mismatches"]}
        self.assertEqual(fields["step_taken"]["expected"], 0)
        self.assertEqual(fields["step_taken"]["observed"], 1)
        self.assertEqual(fields["cycle_done"]["expected"], 1)
        self.assertEqual(fields["cycle_done"]["observed"], 0)
        # The canonical clock still advanced: a mismatch never rewrites state.
        self.assertEqual(net.snapshot()["tick_count"], 1)
        self.assertEqual(net.snapshot()["clock_cycles"], 0)

        net.reset_observations()
        net.step("tick")
        self.assertEqual(net.report()["mismatches"], [])
        self.assertEqual(net.snapshot()["tick_count"], 2)

    def test_unsupported_commands_and_holds_are_refused(self):
        with self.assertRaises(TypeError):
            ClockResetNetlist(phases=42)
        with self.assertRaises(ValueError):
            ClockResetNetlist(phases=("P1", "P1"))
        net = ClockResetNetlist()
        before = net.snapshot()
        for arguments in (
                {"command": "bogus"},
                {"command": "align"},
                {"command": "reset", "cycles": True},
                {"command": "reset", "cycles": 0},
                {"command": "reset", "cycles": MAX_HOLD + 1},
                {"command": "tick", "cycles": 1}):
            with self.subTest(arguments=arguments):
                with self.assertRaises((TypeError, UnsupportedSequence)):
                    net.step(**arguments)
        self.assertEqual(net.snapshot(), before)
        self.assertEqual(net.report()["mismatches"], [])

    def test_report_schema_resources_and_create_only_export(self):
        net = ClockResetNetlist()
        net.step("tick")
        report = net.report()
        for key in ("schema", "block", "compared", "mismatches", "resources",
                    "assumptions", "unmodelled", "timing_status", "verified"):
            self.assertIn(key, report)
        self.assertEqual(report["schema"], SCHEMA)
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIs(report["verified"], False)
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        for key in ("nand_gates", "packages", "depth", "unused_nand_sections"):
            self.assertIn(key, report["resources"])

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "clock_reset_report.json"
            self.assertEqual(net.export(path), path)
            written = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(written["schema"], SCHEMA)
            self.assertEqual(written["compared"], report["compared"])
            self.assertEqual(written["resources"], report["resources"])
            with self.assertRaises(FileExistsError):
                net.export(path)
        self.assertEqual(net.report(), report)

    def test_no_physical_clock_claims_or_second_scheduler(self):
        net = ClockResetNetlist()
        report = net.report()
        text = json.dumps(report)
        self.assertNotIn("MHz", text)
        self.assertNotIn("frequency_hz", text)
        self.assertNotIn("clock_period", text)
        self.assertIn("second event scheduler", text)
        self.assertFalse(any(name.startswith(("ns", "freq", "pin"))
                             for name in net.circuit.inputs))
        self.assertFalse(any(name.startswith(("ns", "freq", "pin"))
                             for name in net.circuit.outputs))
        self.assertFalse(any(hasattr(net, name)
                             for name in ("schedule", "advance", "event_loop")))
        self.assertEqual(report["network"]["event_order"],
                         "reset > align > tick; decrement before release")
        self.assertEqual(report["state_owner"],
                         "chips.clock_reset.ClockReset (private instance)")


if __name__ == "__main__":
    unittest.main()
