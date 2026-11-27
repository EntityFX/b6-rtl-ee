"""Targeted tests for the observe-only pipeline-control NAND graph."""
import json
import random
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
import sys

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import pipeline_control_netlist as N  # noqa: E402
from netlist import Logic  # noqa: E402
from pipeline_control import (  # noqa: E402
    PipelineControl, PipelineControlError, PipelineOp, REGISTERS,
)


def occupied_control(n_stages=2, resource=None):
    control = PipelineControl(n_stages=n_stages, bypass_stages=(n_stages - 1,))
    control.submit(PipelineOp(tag=1, writes=("A",), resource=resource))
    control.step()
    control.submit(PipelineOp(tag=2, reads=("A",), writes=("Y",)))
    control.step()
    return control


class CircuitTests(unittest.TestCase):
    def test_build_circuit_is_fresh_acyclic_and_resources_match(self):
        first = N.build_circuit()
        second = N.build_circuit()

        self.assertIsNot(first, second)
        self.assertIsNot(first.gates, second.gates)
        self.assertIsNot(first._owner, second._owner)
        self.assertEqual(set(first.inputs), set(second.inputs))
        self.assertEqual(set(first.outputs), set(second.outputs))
        for gate in first.gates:
            self.assertLess(gate.a.index, gate.y.index)
            self.assertLess(gate.b.index, gate.y.index)

        raw = first.resources()
        summary = N.resources()
        packages = (raw["nand_gates"] + 3) // 4
        for key in ("nand_gates", "packages", "depth",
                    "unused_nand_sections"):
            self.assertIn(key, summary)
        self.assertEqual(summary["nand_gates"], len(first.gates))
        self.assertEqual(summary["packages"], packages)
        self.assertEqual(summary["quad_nand_packages"], packages)
        self.assertEqual(summary["depth"], raw["max_logic_depth"])
        self.assertEqual(summary["unused_nand_sections"],
                         packages * 4 - raw["nand_gates"])
        self.assertEqual(summary["part"], "K155LA3")
        self.assertEqual(summary["sections_per_package"], 4)
        self.assertGreater(summary["nand_gates"], 0)
        self.assertGreater(summary["depth"], 0)
        self.assertEqual(summary, N.resources())
        self.assertEqual(N.PipelineControlNetlist().resources(), summary)
        custom = N.build_circuit(2, ("A", "Y"), bypass_stages=(0,))
        self.assertEqual(set(custom.inputs), set(N.build_circuit(
            2, ("A", "Y"), bypass_stages=(0,)).inputs))
        self.assertLess(len(custom.gates), len(first.gates))

    def test_binary_vectors_match_the_combinational_reference(self):
        checked = 0
        rng = random.Random(314159)
        for n_stages in (1, 2, 4):
            circuit = N.build_circuit(n_stages)
            control = PipelineControl(n_stages=n_stages)
            base = N.snapshot_inputs(control)
            for _ in range(60):
                values = dict(base)
                for index in range(n_stages):
                    values[f"s{index}_valid"] = rng.randrange(2)
                    values[f"s{index}_resource_au"] = rng.randrange(2)
                    values[f"s{index}_resource_mem"] = rng.randrange(2)
                    values[f"s{index}_result_ready"] = rng.randrange(2)
                    values[f"s{index}_accepted"] = rng.randrange(2)
                    for name in REGISTERS:
                        values[f"s{index}_w{name}"] = rng.randrange(2)
                values["inbox_valid"] = rng.randrange(2)
                values["inbox_accepted"] = rng.randrange(2)
                for position in range(len(REGISTERS)):
                    values[f"inbox_read{position}"] = rng.randrange(2)
                values["retire_ready"] = rng.randrange(2)
                values["resource_au"] = rng.randrange(2)
                values["resource_mem"] = rng.randrange(2)
                outputs = circuit.evaluate(values)
                expected = N._reference_step(
                    values, n_stages, REGISTERS, (n_stages - 1,))
                for name in N.step_output_names(n_stages, REGISTERS):
                    self.assertEqual(N._level(outputs[name]), expected[name],
                                     (n_stages, values, name))
                    checked += 1
        self.assertEqual(checked, sum(
            60 * len(N.step_output_names(n)) for n in (1, 2, 4)))


class EquivalenceTests(unittest.TestCase):
    def test_directed_boundary_and_random_report_matches_canonical(self):
        report = N.report()
        self.assertEqual(report["schema"], N.SCHEMA)
        self.assertEqual(report["block"], "pipeline_control")
        self.assertEqual(report["compared"], 12847)
        self.assertEqual(report["mismatch_count"], 0)
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["sequences"], 28)
        self.assertEqual(report["resources"], N.resources())
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIs(report["verified"], False)
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        for key in ("schema", "block", "compared", "mismatches", "resources",
                    "assumptions", "unmodelled", "timing_status", "verified"):
            self.assertIn(key, report)
        json.dumps(report)
        self.assertEqual(report, N.report())
        self.assertEqual(N.check_equivalence(), report)

    def test_fifo_order_and_no_loss_under_structural_stall(self):
        net = N.PipelineControlNetlist(n_stages=2)
        for tag in (1, 2):
            self.assertTrue(net.submit(N.OpSpec(tag).operation()))
            self.assertEqual(net.step().issued, tag)
        self.assertTrue(net.submit(N.OpSpec(3).operation()))
        net.set_retire_ready(False)
        for _ in range(2):
            outcome = net.step()
            self.assertTrue(outcome.stalled)
            self.assertEqual(outcome.retired, ())
        self.assertEqual(net.control.stage_tags(), (2, 1))
        self.assertEqual(net.control.inbox.tag, 3)
        self.assertEqual(net.last_outputs["inbox_structural_stall"],
                         Logic.ONE)
        net.set_retire_ready(True)
        self.assertEqual(net.drain(), (1, 2, 3))
        self.assertTrue(net.control.is_empty)
        self.assertTrue(net.fifo_ok)
        self.assertEqual(net.mismatches, ())

    def test_dependency_resolution_and_forwarding_are_proposals_only(self):
        producer = N.OpSpec(1, writes=("A",))
        consumer = N.OpSpec(2, reads=("A",), writes=("Y",))
        net = N.PipelineControlNetlist(n_stages=4)
        net.submit(producer.operation())
        self.assertEqual(net.step().issued, 1)
        net.submit(consumer.operation())
        for index in range(3):
            outcome = net.step()
            self.assertEqual(outcome.causes, ("dependency",))
            self.assertEqual(net.last_outputs["inbox_dependency_stall"],
                             Logic.ONE)
            self.assertEqual(net.last_inputs[f"s{index}_valid"], 1)
        outcome = net.step()
        self.assertEqual(outcome.forwarded, ((2, "A", 1),))
        self.assertEqual(net.last_outputs[f"forward_A_s{index + 1}"],
                         Logic.ONE)
        self.assertEqual(net.last_outputs["forward_A"], Logic.ONE)
        self.assertEqual(net.control.find(2).forwarded, {"A": 1})
        self.assertEqual(producer, N.OpSpec(1, writes=("A",)))
        self.assertEqual(consumer, N.OpSpec(
            2, reads=("A",), writes=("Y",)))
        self.assertEqual(net.drain(), (1, 2))
        self.assertTrue(net.fifo_ok)

        bypassed = N.PipelineControlNetlist(n_stages=4,
                                            bypass_stages=(2, 3))
        bypassed.submit(producer.operation())
        bypassed.step()
        bypassed.submit(consumer.operation())
        bypassed.step()
        bypassed.step()
        self.assertEqual(bypassed.step().forwarded, ((2, "A", 1),))
        self.assertEqual(bypassed.mismatches, ())

    def test_flush_preserves_accepted_write_and_reset_is_proposed(self):
        net = N.PipelineControlNetlist(n_stages=4)
        store = N.OpSpec(10, writes=("M",), writes_memory=True)
        net.submit(store.operation())
        net.step()
        self.assertTrue(net.accept_write(10))
        net.submit(N.OpSpec(11).operation())
        net.step()
        result = net.flush_younger_than(2, reason="branch")
        self.assertEqual(result.flushed, (11,))
        self.assertEqual(result.preserved, (10,))
        self.assertEqual(net.last_outputs["flush_effect0"], Logic.ONE)
        self.assertEqual(net.last_outputs["preserve1"], Logic.ONE)
        self.assertEqual(net.control.stage_tags(), (None, 10, None, None))

        self.assertEqual(net.drain(), (10,))
        net.submit(N.OpSpec(12).operation())
        net.step()
        net.reset()
        self.assertTrue(net.control.is_empty)
        for name in N.reset_output_names(4):
            self.assertEqual(net.last_outputs[name], Logic.ONE)
        self.assertTrue(net.submit(N.OpSpec(10).operation()))
        self.assertEqual(net.mismatches, ())

    def test_oracle_mismatch_is_recorded_not_smoothed(self):
        def bad_reference(outcome):
            return replace(outcome, issued=999)

        report = N.report(reference=bad_reference)
        self.assertEqual(report["compared"], 12847)
        self.assertGreater(report["mismatch_count"], 0)
        fields = {entry["field"] for entry in report["mismatches"]}
        self.assertIn("issue", fields)
        for entry in report["mismatches"]:
            for key in ("operation", "field", "expected", "actual",
                        "detail", "index"):
                self.assertIn(key, entry)
        json.dumps(report)
        self.assertEqual(N.report()["mismatches"], [])

    def test_no_mutation_of_caller_control_or_operation(self):
        control = PipelineControl(n_stages=3)
        caller_op = PipelineOp(tag=7, reads=("A",), writes=("M",),
                               writes_memory=True)
        self.assertTrue(control.submit(caller_op))
        before_control = control.report()
        before_op = (caller_op.tag, caller_op.reads, caller_op.writes,
                     caller_op.result_ready, dict(caller_op.forwarded),
                     caller_op.write_accepted)

        inputs = N.snapshot_inputs(control)
        inputs["retire_ready"] = "X"
        N.build_circuit(3).evaluate(inputs)
        N.evaluate_step(control)
        self.assertEqual(control.report(), before_control)
        self.assertEqual((caller_op.tag, caller_op.reads, caller_op.writes,
                          caller_op.result_ready, dict(caller_op.forwarded),
                          caller_op.write_accepted), before_op)

        net = N.PipelineControlNetlist(n_stages=3)
        self.assertTrue(net.submit(caller_op))
        net.step()
        self.assertTrue(net.accept_write(7))
        net.drain()
        self.assertEqual((caller_op.tag, caller_op.reads, caller_op.writes,
                          caller_op.result_ready, dict(caller_op.forwarded),
                          caller_op.write_accepted), before_op)
        self.assertEqual(control.report(), before_control)
        self.assertEqual(N.check_equivalence()["mismatches"], [])

    def test_export_is_deterministic_and_create_only(self):
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "first.json"
            second = Path(directory) / "second.json"
            self.assertEqual(N.export_json(first), first)
            with self.assertRaises(FileExistsError):
                N.export_json(first)
            N.export_json(second)
            self.assertEqual(first.read_text(encoding="utf-8"),
                             second.read_text(encoding="utf-8"))
            payload = json.loads(first.read_text(encoding="utf-8"))
            self.assertEqual(payload["schema"], N.SCHEMA)
            self.assertEqual(payload["report"], N.report())


class BoundaryTests(unittest.TestCase):
    def test_x_and_z_levels_are_not_coerced_to_zero(self):
        control = occupied_control(2, resource="au")
        before = control.report()

        unknown = N.evaluate_step(control, x_level="retire_ready")
        for name in ("stage_serviceable1", "stage_advance1", "retire",
                     "stall_output1"):
            self.assertIs(unknown[name], Logic.X, name)
        self.assertNotIn(Logic.Z, unknown.values())

        unknown_resource = N.evaluate_step(control, x_level="resource_au")
        self.assertIs(unknown_resource["stage_serviceable1"], Logic.X)
        self.assertIs(unknown_resource["issue"], Logic.X)
        self.assertIs(unknown_resource["retire"], Logic.X)

        high_z = N.evaluate_step(control, z_level="retire_ready")
        self.assertIs(high_z["stage_serviceable1"], Logic.X)
        self.assertIs(high_z["retire"], Logic.X)
        self.assertNotIn(Logic.Z, high_z.values())
        self.assertEqual(control.report(), before)

        with self.assertRaises(N.UnsupportedSignalError):
            N.require_binary("retire", 1, N._level(unknown["retire"]))
        with self.assertRaises(N.UnsupportedSignalError):
            N._level("X")

    def test_unsupported_signals_and_vectors_fail_explicitly(self):
        control = PipelineControl(n_stages=2)
        control.submit(PipelineOp(tag=1))
        with self.assertRaises(TypeError):
            N.snapshot_inputs("not a control")
        with self.assertRaises(N.UnsupportedSignalError):
            N.snapshot_inputs(control, x_level="no_such_input")
        with self.assertRaises(ValueError):
            N.snapshot_inputs(control, x_level="retire_ready",
                              z_level="resource_au")
        with self.assertRaises(ValueError):
            N.build_circuit(n_stages=0)
        with self.assertRaises(ValueError):
            N.build_circuit(2, ("A", "A"))
        with self.assertRaises(ValueError):
            N.build_circuit(2, bypass_stages=(2,))
        with self.assertRaises(ValueError):
            N.flush_inputs(N.snapshot_inputs(control), 2, 3, True)
        with self.assertRaises(TypeError):
            N.PipelineControlNetlist(reference=object())
        with self.assertRaises(TypeError):
            N.PipelineControlNetlist().submit("op")
        with self.assertRaises(ValueError):
            N._run_script("bad", 2, None,
                          (N.Action("unknown_action"),), None)
        with self.assertRaises(N.UnsupportedSignalError):
            N.require_binary("field", 1, "X")
        with self.assertRaises(PipelineControlError):
            N.PipelineControlNetlist().accept_write(99)

    def test_report_rejects_clock_and_pinout_claims(self):
        report = N.report()
        forbidden = ("clock", "ge", "pinout", "frequency")
        for key in report:
            self.assertFalse(any(token in key.lower() for token in forbidden),
                             key)
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIs(report["verified"], False)


if __name__ == "__main__":
    unittest.main()
