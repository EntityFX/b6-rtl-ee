from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from alu_block import build_alu_circuit  # noqa: E402
from decode_block import build_decode_circuit  # noqa: E402
from event_loop import (  # noqa: E402
    EventLoop, EventLoopError, EventStep, Unsupported, supported_blocks,
)
from netlist import Circuit, Logic, bus_inputs, bus_value  # noqa: E402
from pipeline_block import build_pipeline_circuit  # noqa: E402
from timing import GateTiming  # noqa: E402

MASK52 = (1 << 52) - 1


def nand_chain(length=2, name="event-chain"):
    circuit = Circuit(name)
    wire = circuit.input("a")
    for _ in range(length):
        wire = circuit.nand(wire, wire)
    circuit.output("y", wire)
    return circuit


def pipeline_inputs(count=0, rpk=0, operand_ready=0, prepared=0, active=0,
                    brz_count=0):
    inputs = dict(bus_inputs("count", 3, count))
    inputs.update({
        "rpk": rpk,
        "operand_ready": operand_ready,
        "prepared": prepared,
        "active": active,
    })
    inputs.update(bus_inputs("brz_count", 4, brz_count))
    return inputs


def uvu_inputs(ctrl=0, prp=0, mask=0, ext=0, extmask=0, port=0, rw=0):
    inputs = {}
    inputs.update(bus_inputs("ctrl", 48, ctrl))
    inputs.update(bus_inputs("prp", 24, prp))
    inputs.update(bus_inputs("mask", 24, mask))
    inputs.update(bus_inputs("ext", 48, ext))
    inputs.update(bus_inputs("extmask", 48, extmask))
    inputs.update(bus_inputs("port", 12, port))
    inputs["rw"] = rw
    return inputs


class EventLoopTests(unittest.TestCase):
    def test_supported_blocks_are_connected(self):
        self.assertEqual(set(supported_blocks()),
                         {"decode", "alu", "pipeline", "uvu"})
        for name in supported_blocks():
            loop = EventLoop(name)
            self.assertGreater(len(loop.circuit.gates), 0)

    def test_decode_matches_static_nand_evaluation(self):
        loop = EventLoop("decode")
        reference = build_decode_circuit()
        for half in (0, 0x1234, 0x7FFFFF, 0x812345):
            inputs = bus_inputs("h", 24, half)
            step = loop.step(inputs)
            self.assertIsInstance(step, EventStep)
            self.assertEqual(step.outputs, reference.evaluate(inputs))
            self.assertEqual(step.unknown_outputs, ())

    def test_alu_addition_over_existing_52_bit_circuit(self):
        loop = EventLoop(build_alu_circuit())
        for a, b in ((0, 0), (5, 7), (MASK52, 1), (1 << 51, (1 << 51) - 1)):
            inputs = {}
            inputs.update(bus_inputs("a52", 52, a))
            inputs.update(bus_inputs("b52", 52, b))
            inputs["carry_in"] = 0
            step = loop.step(inputs)
            total = a + b
            self.assertEqual(bus_value(step.outputs, "sum52", 52),
                             total & MASK52)
            self.assertIs(
                step.outputs["carry_out"],
                Logic.ONE if total > MASK52 else Logic.ZERO)
            self.assertEqual(step.unknown_outputs, ())

    def test_pipeline_acceptance_and_brz_space(self):
        loop = EventLoop(build_pipeline_circuit())
        full = loop.step(pipeline_inputs(count=4, brz_count=8))
        self.assertIs(full.outputs["can_receive"], Logic.ZERO)
        self.assertIs(full.outputs["has_command"], Logic.ONE)
        self.assertIs(full.outputs["brz_has_space"], Logic.ZERO)
        self.assertIs(full.outputs["brz_wait"], Logic.ONE)

        pvr = loop.step(pipeline_inputs(count=1, rpk=1, operand_ready=1))
        self.assertIs(pvr.outputs["pvr"], Logic.ONE)
        self.assertIs(pvr.outputs["spop"], Logic.ZERO)

        spop = loop.step(pipeline_inputs(prepared=1, active=0))
        self.assertIs(spop.outputs["spop"], Logic.ONE)

    def test_uvu_circuit_is_supported(self):
        loop = EventLoop("uvu")
        idle = loop.step(uvu_inputs())
        self.assertIs(idle.outputs["irq"], Logic.ZERO)
        self.assertIs(idle.outputs["system_irq"], Logic.ZERO)

        pending = loop.step(uvu_inputs(prp=1, mask=1))
        self.assertIs(pending.outputs["pending0"], Logic.ONE)
        self.assertIs(pending.outputs["irq"], Logic.ONE)
        self.assertIs(pending.outputs["system_irq"], Logic.ONE)

    def test_x_and_z_are_preserved(self):
        circuit = Circuit("probe-xz")
        a = circuit.input("a")
        b = circuit.input("b")
        circuit.output("y", circuit.nand(a, b))
        circuit.output("pass", a)
        loop = EventLoop(
            circuit,
            gate_timing=[GateTiming(0.0, source="declared-zero")],
        )

        z_step = loop.step({"a": "Z", "b": 0})
        self.assertIs(z_step.outputs["pass"], Logic.Z)
        self.assertIn("pass", z_step.unknown)
        self.assertIs(z_step.outputs["y"], Logic.ONE)

        x_step = loop.step({"a": "X", "b": 1})
        self.assertIs(x_step.outputs["y"], Logic.X)
        self.assertIn("y", x_step.unknown_outputs)
        self.assertIsNot(x_step.outputs["y"], Logic.ZERO)

    def test_delta_cycles_keep_four_state_changes(self):
        loop = EventLoop(nand_chain(2))
        step = loop.step({"a": 1})
        self.assertEqual([event.delta for event in step.trace], [0, 1, 2])
        self.assertEqual(step.delta, 2)
        self.assertIs(step.outputs["y"], Logic.ONE)
        self.assertTrue(all(event.time_ns is None for event in step.trace))

    def test_horizon_uses_only_declared_delays(self):
        circuit = nand_chain(2)
        loop = EventLoop(circuit, gate_timing=[
            GateTiming(2.0, source="test-declared"),
            GateTiming(2.0, source="test-declared"),
        ])
        step = loop.step({"a": 1})
        self.assertEqual(step.horizon_ns, 4.0)
        self.assertEqual([event.time_ns for event in step.trace],
                         [0.0, 2.0, 4.0])
        self.assertEqual([event.delta for event in step.trace], [0, 0, 0])
        self.assertIs(step.outputs["y"], Logic.ONE)
        self.assertTrue(step.quiescent)

    def test_horizon_can_stop_before_quiescence(self):
        loop = EventLoop(nand_chain(2), gate_timing=[
            GateTiming(2.0, source="test-declared"),
            GateTiming(2.0, source="test-declared"),
        ])
        partial = loop.step({"a": 1}, horizon_ns=2.0)
        self.assertFalse(partial.quiescent)
        self.assertGreater(partial.pending_events, 0)
        self.assertEqual(partial.horizon_ns, 2.0)
        self.assertIs(partial.outputs["y"], Logic.X)

        finished = loop.step(horizon_ns=100.0)
        self.assertTrue(finished.quiescent)
        self.assertEqual(finished.horizon_ns, 4.0)
        self.assertIs(finished.outputs["y"], Logic.ONE)

    def test_horizon_is_rejected_without_declared_timing(self):
        loop = EventLoop(nand_chain(1))
        with self.assertRaises(ValueError):
            loop.step({"a": 1}, horizon_ns=1.0)

    def test_no_fake_nanoseconds(self):
        loop = EventLoop(nand_chain(2))
        step = loop.step({"a": 1})
        self.assertEqual(loop.timing_status, "unknown")
        self.assertIsNone(step.horizon_ns)
        self.assertTrue(all(event.time_ns is None for event in step.trace))
        report = loop.report()
        self.assertIsNone(report["horizon_ns"])
        self.assertIsNone(report["horizon"])
        self.assertIsNone(report["horizon_detail"]["ns"])
        self.assertEqual(report["unknown_gate_indices"], [0, 1])

        default_timing = EventLoop(nand_chain(2), gate_timing=[
            GateTiming(), GateTiming(),
        ])
        self.assertEqual(default_timing.timing_status, "unknown")
        self.assertIsNone(default_timing.step({"a": 1}).horizon_ns)

    def test_partial_timing_reports_no_nanoseconds(self):
        loop = EventLoop(nand_chain(2), gate_timing=[
            GateTiming(1.0, source="measured"),
            GateTiming(0.0, source="unspecified"),
        ])
        step = loop.step({"a": 1})
        self.assertEqual(loop.timing_status, "partial")
        self.assertIsNone(step.horizon_ns)
        self.assertTrue(all(event.time_ns is None for event in step.trace))
        self.assertIsNone(loop.report()["horizon_ns"])

    def test_declared_zero_is_explicit_zero(self):
        loop = EventLoop(nand_chain(2), gate_timing=[
            GateTiming(0.0, source="declared-zero"),
            GateTiming(0.0, source="declared-zero"),
        ])
        step = loop.step({"a": 1})
        self.assertEqual(loop.timing_status, "known")
        self.assertEqual(step.horizon_ns, 0.0)
        self.assertIsNotNone(step.horizon_ns)

    def test_unknown_outputs_are_reported(self):
        loop = EventLoop("decode")
        inputs = bus_inputs("h", 24, 0)
        inputs["h0"] = "X"
        step = loop.step(inputs)
        self.assertIs(step.outputs["addr0"], Logic.X)
        self.assertIn("addr0", step.unknown_outputs)
        self.assertIn("addr0", loop.report()["unknown_outputs"])

    def test_unsupported_named_block_is_explicit(self):
        for name in ("supervisor", "memory", "display", ""):
            with self.assertRaises(Unsupported):
                EventLoop(name)

    def test_report_has_required_sections(self):
        loop = EventLoop(build_pipeline_circuit())
        loop.step(pipeline_inputs())
        report = loop.report()
        for key in ("circuit", "events", "horizon", "unknown_outputs",
                    "assumptions", "unmodelled", "timing_status"):
            self.assertIn(key, report)
        self.assertEqual(report["circuit"], "besm6-bak-brz")
        self.assertGreaterEqual(report["events"], 1)
        self.assertIsInstance(report["assumptions"], list)
        self.assertIsInstance(report["unmodelled"], list)
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertEqual(report["unknown_outputs"], [])

    def test_event_limit_is_reported(self):
        loop = EventLoop(nand_chain(2), max_events=1)
        with self.assertRaises(EventLoopError):
            loop.step({"a": 1})


if __name__ == "__main__":
    unittest.main()
