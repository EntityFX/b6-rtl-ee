import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from pipeline_control import (  # noqa: E402
    REGISTERS, FlushResult, PipelineControl, PipelineControlError, PipelineOp,
    STALL_CAUSES, StepOutcome, TIMING_STATUS,
)


def op(tag, reads=(), writes=(), **kwargs):
    return PipelineOp(tag=tag, reads=reads, writes=writes, **kwargs)


def fill(control, operations):
    """Submit independent operations and step until each reaches a stage."""
    for operation in operations:
        assert control.submit(operation) is True
        assert control.step().issued == operation.tag
    return control


class PipelineControlTests(unittest.TestCase):
    def test_fill_and_drain_preserves_order(self):
        control = PipelineControl(n_stages=3)
        first, second, third = (op(tag) for tag in (1, 2, 3))

        self.assertTrue(control.submit(first))
        self.assertTrue(control.inbox_valid)
        self.assertEqual(control.stage_tags(), (None, None, None))
        outcome = control.step()
        self.assertEqual(outcome.issued, 1)
        self.assertEqual(control.stage_tags(), (1, None, None))

        self.assertTrue(control.submit(second))
        control.step()
        self.assertEqual(control.stage_tags(), (2, 1, None))
        self.assertTrue(control.submit(third))
        control.step()
        self.assertEqual(control.occupancy(), (1, 1, 1))
        self.assertTrue(control.is_full)
        self.assertFalse(control.inbox_valid)

        retired = []
        for _ in range(3):
            retired.append(control.step().retired)
        self.assertEqual(retired, [(1,), (2,), (3,)])
        self.assertTrue(control.is_empty)
        self.assertEqual(control.occupancy(), (0, 0, 0))
        report = control.report()
        self.assertEqual(report["progress"]["issued"], 3)
        self.assertEqual(report["progress"]["retired"], 3)
        self.assertEqual(report["progress"]["retired_tags"], [1, 2, 3])
        self.assertEqual(report["occupancy"]["max_observed"], 3)

    def test_structural_stall_holds_chain_without_loss(self):
        control = PipelineControl(n_stages=2)
        control.submit(op(1))
        control.step()
        control.submit(op(2))
        control.step()
        control.submit(op(3))
        self.assertEqual(control.stage_tags(), (2, 1))

        control.retire_ready = False
        outcome = control.step()
        self.assertTrue(outcome.stalled)
        self.assertIn("output", outcome.causes)
        self.assertIn("structural", outcome.causes)
        self.assertEqual(control.stage_tags(), (2, 1))
        self.assertEqual(control.inbox.tag, 3)
        self.assertEqual(set(control.in_flight_tags()) | {control.inbox.tag},
                         {1, 2, 3})
        self.assertGreaterEqual(
            control.report()["stalls"]["by_cause"]["output"], 1)

        control.retire_ready = True
        retired = []
        while not control.is_empty:
            retired.extend(control.step().retired)
        self.assertEqual(retired, [1, 2, 3])
        self.assertEqual(control.report()["stalls"]["total"] > 0, True)

    def test_output_stall_waits_for_a_ready_result(self):
        control = PipelineControl(n_stages=2)
        operation = op(1, writes=("A",))
        operation.result_ready = False
        control.submit(operation)
        control.step()
        control.step()
        self.assertEqual(control.stage_tags(), (None, 1))
        outcome = control.step()
        self.assertTrue(outcome.stalled)
        self.assertEqual(outcome.causes, ("output",))
        self.assertEqual(control.stage_tags(), (None, 1))

        operation.result_ready = True
        self.assertEqual(control.step().retired, (1,))
        self.assertTrue(control.is_empty)

    def test_resource_stall_for_au_and_memory(self):
        for resource in ("au", "memory"):
            with self.subTest(resource=resource):
                control = PipelineControl(n_stages=3)
                operation = op(1, writes=("A",), resource=resource)
                control.submit(operation)
                control.step()
                self.assertEqual(control.stage_tags(), (1, None, None))

                control.set_resource_ready(resource, False)
                outcome = control.step()
                self.assertTrue(outcome.stalled)
                self.assertIn("resource", outcome.causes)
                self.assertEqual(control.stage_tags(), (1, None, None))
                self.assertGreaterEqual(
                    control.report()["stalls"]["by_cause"]["resource"], 1)

                control.set_resource_ready(resource, True)
                while not control.is_empty:
                    control.step()
                self.assertEqual(control.report()["progress"]["retired_tags"], [1])

    def test_dependency_stall_then_forwarding(self):
        control = PipelineControl(n_stages=4)
        producer = op(1, writes=("A",))
        consumer = op(2, reads=("A",), writes=("Y",))
        control.submit(producer)
        control.step()
        control.submit(consumer)

        for _ in range(3):
            outcome = control.step()
            self.assertTrue(outcome.stalled)
            self.assertEqual(outcome.causes, ("dependency",))
            self.assertEqual(control.inbox.tag, 2)

        self.assertEqual(
            control.report()["stalls"]["last_dependency_block"][:3],
            (2, "A", 1))
        outcome = control.step()
        self.assertEqual(outcome.forwarded, ((2, "A", 1),))
        self.assertEqual(consumer.forwarded, {"A": 1})
        self.assertEqual(control.report()["forwarding"]["by_register"]["A"], 1)
        self.assertEqual(control.report()["forwarding"]["total"], 1)

        while not control.is_empty:
            control.step()
        self.assertEqual(control.report()["progress"]["retired_tags"], [1, 2])

    def test_configurable_bypass_stage(self):
        control = PipelineControl(n_stages=4, bypass_stages=(2, 3))
        producer = op(1, writes=("A",))
        consumer = op(2, reads=("A",))
        control.submit(producer)
        control.step()
        control.submit(consumer)
        control.step()
        control.step()
        # The producer is now in bypass stage 2 and the consumer enters.
        outcome = control.step()
        self.assertEqual(outcome.forwarded, ((2, "A", 1),))
        self.assertEqual(consumer.forwarded, {"A": 1})

    def test_flush_clears_only_younger_stages(self):
        control = PipelineControl(n_stages=4)
        fill(control, [op(tag) for tag in (1, 2, 3, 4)])
        self.assertEqual(control.stage_tags(), (4, 3, 2, 1))

        result = control.flush_branch(2)
        self.assertIsInstance(result, FlushResult)
        self.assertEqual(result.reason, "branch")
        self.assertEqual(result.flushed, (4, 3))
        self.assertEqual(result.preserved, ())
        self.assertEqual(result.inbox_flushed, None)
        self.assertEqual(control.stage_tags(), (None, None, 2, 1))
        report = control.report()
        self.assertEqual(report["flushes"]["count"], 1)
        self.assertEqual(report["flushes"]["operations"], 2)

        self.assertEqual(control.flush_younger_than(0).flushed, ())
        self.assertEqual(control.stage_tags(), (None, None, 2, 1))
        result = control.flush_younger_than(4)
        self.assertEqual(result.flushed, (2, 1))
        self.assertEqual(control.stage_tags(), (None, None, None, None))

    def test_branch_flush_clears_inbox_by_default(self):
        control = PipelineControl(n_stages=3)
        fill(control, [op(1), op(2)])
        self.assertTrue(control.submit(op(3)))
        self.assertEqual(control.stage_tags(), (2, 1, None))

        result = control.flush_branch(1)
        self.assertEqual(result.flushed, (2,))
        self.assertEqual(result.inbox_flushed, 3)
        self.assertEqual(control.stage_tags(), (None, 1, None))
        self.assertFalse(control.inbox_valid)

        self.assertTrue(control.submit(op(4)))
        result = control.flush_branch(1, include_inbox=False)
        self.assertEqual(result.flushed, ())
        self.assertIsNone(result.inbox_flushed)
        self.assertEqual(control.inbox.tag, 4)

    def test_accepted_write_survives_flush_and_retirement(self):
        control = PipelineControl(n_stages=4)
        store = op(10, writes=("M",), kind="atx", writes_memory=True)
        control.submit(store)
        control.step()
        self.assertTrue(control.accept_write(10))
        self.assertFalse(control.accept_write(10))
        self.assertTrue(store.write_accepted)

        control.submit(op(11))
        control.step()
        self.assertEqual(control.stage_tags(), (11, 10, None, None))

        result = control.flush_younger_than(2)
        self.assertEqual(result.flushed, (11,))
        self.assertEqual(result.preserved, (10,))
        self.assertEqual(control.stage_tags(), (None, 10, None, None))
        self.assertIsNotNone(control.find(10))

        while not control.is_empty:
            control.step()
        report = control.report()
        self.assertEqual(report["progress"]["accepted_writes"], [10])
        self.assertEqual(report["flushes"]["preserved"], 1)
        self.assertEqual(report["progress"]["retired_tags"], [10])

    def test_inbox_accepted_write_survives_flush_all(self):
        control = PipelineControl(n_stages=3)
        store = op(20, writes=("M",), writes_memory=True)
        control.submit(store)
        self.assertTrue(control.accept_write(20))
        result = control.flush_all()
        self.assertEqual(result.flushed, ())
        self.assertEqual(result.preserved, (20,))
        self.assertEqual(control.inbox.tag, 20)

        while not control.is_empty:
            control.step()
        self.assertEqual(control.report()["progress"]["accepted_writes"], [20])
        self.assertEqual(control.report()["progress"]["retired_tags"], [20])

    def test_retired_store_is_auto_accepted(self):
        control = PipelineControl(n_stages=1)
        store = op(1, writes=("M",), writes_memory=True)
        control.submit(store)
        control.step()
        self.assertEqual(control.step().retired, (1,))
        self.assertTrue(store.write_accepted)
        self.assertEqual(control.report()["progress"]["accepted_writes"], [1])
        control.flush_all()
        self.assertEqual(control.report()["progress"]["accepted_writes"], [1])

    def test_submit_backpressure_and_tag_uniqueness(self):
        control = PipelineControl(n_stages=2)
        self.assertTrue(control.submit(op(1)))
        self.assertFalse(control.submit(op(2)))
        self.assertIsNone(control.find(2))
        self.assertEqual(control.inbox.tag, 1)

        control.step()
        self.assertTrue(control.submit(op(2)))
        with self.assertRaises(PipelineControlError):
            control.submit(op(1))

        control.flush_all()
        # A tag is unique for the lifetime of the controller, even after flush.
        with self.assertRaises(PipelineControlError):
            control.submit(op(2))
        self.assertTrue(control.submit(op(5)))
        control.reset()
        self.assertTrue(control.submit(op(4)))

    def test_constructor_and_operation_boundaries(self):
        for value in (0, -1, 3.5):
            with self.assertRaises(ValueError):
                PipelineControl(n_stages=value)
        with self.assertRaises(ValueError):
            PipelineControl(n_stages=3, stage_names=("a", "b"))
        with self.assertRaises(ValueError):
            PipelineControl(n_stages=2, stage_names=("x", "x"))
        with self.assertRaises(ValueError):
            PipelineControl(n_stages=2, bypass_stages=(2,))
        with self.assertRaises(ValueError):
            PipelineControl(n_stages=2, bypass_stages=(-1,))

        with self.assertRaises(ValueError):
            PipelineOp(tag=None)
        with self.assertRaises(TypeError):
            PipelineOp(tag=1, reads="A")
        with self.assertRaises(ValueError):
            PipelineOp(tag=1, kind="")
        with self.assertRaises(TypeError):
            PipelineOp(tag=1, is_branch=1)
        with self.assertRaises(TypeError):
            PipelineOp(tag=1, forwarded=[])

        control = PipelineControl(n_stages=2)
        with self.assertRaises(TypeError):
            control.submit("operation")
        with self.assertRaises(ValueError):
            control.submit(PipelineOp(tag=1, reads=("Q",)))
        with self.assertRaises(ValueError):
            control.submit(PipelineOp(tag=2, resource="disk"))
        with self.assertRaises(IndexError):
            control.stage(2)
        with self.assertRaises(TypeError):
            control.stage("0")

    def test_flush_and_indication_boundaries(self):
        control = PipelineControl(n_stages=2)
        with self.assertRaises(ValueError):
            control.flush_younger_than(-1)
        with self.assertRaises(ValueError):
            control.flush_younger_than(3)
        with self.assertRaises(TypeError):
            control.flush_younger_than("1")
        with self.assertRaises(TypeError):
            control.flush_younger_than(1, include_inbox=1)
        with self.assertRaises(ValueError):
            control.flush_younger_than(1, reason="")

        with self.assertRaises(TypeError):
            control.retire_ready = 1
        with self.assertRaises(ValueError):
            control.set_resource_ready("disk", False)
        with self.assertRaises(TypeError):
            control.set_resource_ready("au", 0)
        with self.assertRaises(ValueError):
            control.resource_ready("disk")

        with self.assertRaises(PipelineControlError):
            control.accept_write(99)
        self.assertTrue(control.submit(op(1)))
        with self.assertRaises(PipelineControlError):
            control.accept_write(1)

    def test_reset_clears_state_and_statistics(self):
        control = PipelineControl(n_stages=2)
        store = op(1, writes=("M",), writes_memory=True)
        control.submit(store)
        control.step()
        control.accept_write(1)
        control.submit(op(2))
        control.set_resource_ready("au", False)
        control.retire_ready = False
        control.step()
        control.step()
        control.flush_all()
        self.assertTrue(control.report()["stalls"]["total"] > 0)

        control.reset()
        self.assertTrue(control.is_empty)
        self.assertEqual(control.stage_tags(), (None, None))
        self.assertEqual(control.occupancy(), (0, 0))
        self.assertTrue(control.retire_ready)
        self.assertTrue(control.resource_ready("au"))
        self.assertTrue(control.resource_ready("memory"))
        report = control.report()
        self.assertEqual(report["stalls"]["total"], 0)
        self.assertEqual(report["flushes"]["count"], 0)
        self.assertEqual(report["forwarding"]["total"], 0)
        self.assertEqual(report["progress"]["steps"], 0)
        self.assertEqual(report["progress"]["accepted_writes"], [])

        control.submit(op(1))
        control.step()
        self.assertEqual(control.stage_tags(), (1, None))

    def test_report_contract(self):
        control = PipelineControl(n_stages=3)
        control.submit(op(1, reads=("A",), writes=("A",), kind="a+x"))
        control.step()
        report = control.report()
        self.assertEqual(report["timing_status"], TIMING_STATUS)
        self.assertEqual(report["timing_status"], "unknown")
        for key in ("stages", "occupancy", "stalls", "flushes",
                    "assumptions", "unmodelled", "forwarding", "parameters"):
            self.assertIn(key, report)
        self.assertEqual(len(report["stages"]), 3)
        self.assertEqual(report["stages"][0]["tag"], 1)
        self.assertEqual(report["stages"][0]["reads"], ["A"])
        self.assertEqual(report["occupancy"]["capacity"], 3)
        self.assertEqual(report["occupancy"]["used"], 1)
        self.assertEqual(report["parameters"]["registers"], list(REGISTERS))
        self.assertEqual(report["parameters"]["bypass_stages"], [2])
        self.assertEqual(set(report["stalls"]["by_cause"]), set(STALL_CAUSES))
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertIn("S7", report["scope"])
        self.assertNotIn("ns", report)
        self.assertNotIn("cycle", report)

    def test_step_outcome_shape_and_isinstance(self):
        control = PipelineControl(n_stages=1)
        control.submit(op(1))
        outcome = control.step()
        self.assertIsInstance(outcome, StepOutcome)
        self.assertEqual(outcome.issued, 1)
        self.assertEqual(outcome.retired, ())
        self.assertFalse(outcome.stalled)
        self.assertEqual(outcome.causes, ())
        self.assertEqual(outcome.forwarded, ())
        self.assertEqual(outcome.occupancy, (1,))
        self.assertEqual(control.step().retired, (1,))


if __name__ == "__main__":
    unittest.main()
