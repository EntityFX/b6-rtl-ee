from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from netlist import Circuit, Logic, not1  # noqa: E402
from timing import GateTiming, TimedCircuit  # noqa: E402


def nand_chain(length):
    c = Circuit(f"nand-chain-{length}")
    wire = c.input("a")
    for _ in range(length):
        wire = c.nand(wire, wire)
    c.output("y", wire)
    return c


class TimingTests(unittest.TestCase):
    def test_gate_delay_and_trace(self):
        c = Circuit("nand")
        c.output("y", c.nand(c.input("a"), c.input("b")))
        timed = TimedCircuit(c, default_delay_ns=5)
        result = timed.settle({"a": 0, "b": 1})
        self.assertIs(result["y"], Logic.ONE)
        self.assertEqual(timed.now, 5)
        self.assertIn(("$n0", Logic.X, Logic.ONE),
                      [(e[1], e[2], e[3]) for e in timed.trace])

    def test_chain_delay_is_sum_of_gates(self):
        timed = TimedCircuit(nand_chain(2), default_delay_ns=5)
        self.assertIs(timed.settle({"a": 0})["y"], Logic.ZERO)
        self.assertEqual(timed.path_delay_ns(), 10)

    def test_inertial_delay_filters_short_pulse(self):
        c = Circuit("pulse")
        a = c.input("a")
        c.output("y", c.nand(a, a))
        timed = TimedCircuit(c, default_delay_ns=5)
        timed.settle({"a": 0})
        before = timed.trace.copy()
        timed.schedule_input("a", 1, 10)
        timed.schedule_input("a", 0, 12)
        timed.settle()
        output_changes = [event for event in timed.trace[len(before):] if event[1] == "y"]
        self.assertEqual(output_changes, [])

    def test_unknown_propagates_and_is_not_zero(self):
        c = Circuit("unknown")
        c.output("y", c.nand(c.input("a"), c.input("b")))
        timed = TimedCircuit(c, default_delay_ns=5)
        result = timed.settle({"a": "X", "b": 0})
        self.assertIs(result["y"], Logic.ONE)
        result = timed.settle({"a": "X", "b": 1})
        self.assertIs(result["y"], Logic.X)

    def test_fanout_limit_reports_real_wire_load(self):
        c = Circuit("fanout")
        a = c.input("a")
        outputs = [not1(c, a) for _ in range(4)]
        c.output_bus("y", outputs)
        timed = TimedCircuit(c, default_delay_ns=1, max_fanout=2)
        self.assertEqual(timed.fanout_violations()[0]["wire"], "a")
        self.assertEqual(timed.fanout_violations()[0]["loads"], 8)

    def test_path_delay_uses_supplied_gate_timings(self):
        c = nand_chain(2)
        timed = TimedCircuit(c, gate_timing=[GateTiming(3), GateTiming(7)])
        self.assertEqual(timed.path_delay_ns(), 10)
        self.assertEqual(timed.report()["gates"], 2)

    def test_negative_or_past_events_are_rejected(self):
        timed = TimedCircuit(nand_chain(1), default_delay_ns=5)
        with self.assertRaises(ValueError):
            timed.schedule_input("a", 0, -1)
        timed.settle({"a": 0})
        with self.assertRaises(ValueError):
            timed.schedule_input("a", 1, 0)


if __name__ == "__main__":
    unittest.main()
