from pathlib import Path
import math
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from netlist import Circuit, build_adder  # noqa: E402
from timing import GateTiming, TimedCircuit  # noqa: E402
from timing_paths import (  # noqa: E402
    frequency_scenarios,
    path_delay_ns,
    report,
    required_stages,
    slack_ns,
)

SOURCE = "test-fixture"


def nand_chain(length, name=None):
    c = Circuit(name or f"nand-chain-{length}")
    wire = c.input("a")
    for _ in range(length):
        wire = c.nand(wire, wire)
    c.output("y", wire)
    return c


def uniform(circuit, delay=5.0, source=SOURCE):
    return [GateTiming(delay, source=source) for _ in circuit.gates]


class TimingPathsTests(unittest.TestCase):
    def test_nand_chain_path_depth_and_slack(self):
        circuit = nand_chain(4)
        timings = uniform(circuit, 2.5)
        self.assertEqual(path_delay_ns(circuit, timings), 10.0)
        self.assertEqual(slack_ns(circuit, timings, 12.0), 2.0)
        self.assertEqual(required_stages(circuit, timings, 12.0), 1)
        self.assertEqual(required_stages(circuit, timings, 6.0), 2)
        self.assertEqual(required_stages(circuit, timings, 4.0), 3)

        data = report(circuit, timings, period_ns=12.0)
        self.assertEqual(data["gates"], 4)
        self.assertEqual(data["depth"], 4)
        self.assertEqual(data["worst_path_ns"], 10.0)
        self.assertEqual(data["worst_path"]["output"], "y")
        self.assertEqual(data["worst_path"]["gate_indices"], [0, 1, 2, 3])
        self.assertEqual(data["worst_path"]["wires"],
                         ["a", "$n0", "$n1", "$n2", "$n3"])
        self.assertEqual(data["slack_ns"], 2.0)
        self.assertEqual(data["required_stages"], 1)
        self.assertEqual(data["stages"], 1)
        # The headline recurrence must agree with the existing engine.
        self.assertEqual(
            path_delay_ns(circuit, timings),
            TimedCircuit(circuit, gate_timing=timings).path_delay_ns())

    def test_maximum_is_taken_over_all_outputs(self):
        circuit = Circuit("two-outputs")
        a = circuit.input("a")
        short = circuit.nand(a, a)
        long = circuit.nand(short, short)
        circuit.output("short", short)
        circuit.output("long", long)
        timings = uniform(circuit, 5.0)

        self.assertEqual(path_delay_ns(circuit, timings), 10.0)
        data = report(circuit, timings, period_ns=12.0)
        self.assertEqual(data["output_delays_ns"],
                         {"short": 5.0, "long": 10.0})
        self.assertEqual(data["worst_path"]["output"], "long")
        self.assertEqual(data["worst_path"]["gate_indices"], [0, 1])
        self.assertEqual(data["worst_path"]["wires"], ["a", "$n0", "$n1"])

    def test_adder_path_and_depth(self):
        circuit = build_adder(4)
        timings = uniform(circuit, 5.0)
        self.assertEqual(len(circuit.gates), 36)
        self.assertEqual(path_delay_ns(circuit, timings), 60.0)
        self.assertEqual(TimedCircuit(circuit, gate_timing=timings).path_delay_ns(),
                         60.0)
        data = report(circuit, timings, period_ns=100.0)
        self.assertEqual(data["depth"], 12)
        self.assertEqual(data["depth"],
                         circuit.resources()["max_logic_depth"])
        self.assertEqual(data["worst_path"]["delay_ns"], 60.0)
        self.assertEqual(data["slack_ns"], 40.0)
        self.assertEqual(data["required_stages"], 1)

    def test_alu_address_and_fetch_blocks(self):
        from alu_block import build_alu_circuit
        from address_unit import build_address_circuit
        from frontend import build_halfword_circuit

        cases = (
            ("alu", build_alu_circuit, 468, 108, 108),
            ("address", build_address_circuit, 300, 40, 40),
            ("halfword", build_halfword_circuit, 73, 3, 3),
        )
        for name, builder, gates, path, depth in cases:
            with self.subTest(block=name):
                circuit = builder()
                timings = uniform(circuit, 1.0)
                self.assertEqual(len(circuit.gates), gates)
                self.assertEqual(path_delay_ns(circuit, timings), path)
                self.assertEqual(
                    TimedCircuit(circuit, gate_timing=timings).path_delay_ns(),
                    path)
                data = report(circuit, timings, period_ns=200.0)
                self.assertEqual(data["timing_status"], "known")
                self.assertEqual(data["gates"], gates)
                self.assertEqual(data["depth"], depth)
                self.assertEqual(data["worst_path_ns"], path)
                self.assertGreater(data["slack_ns"], 0)

    def test_negative_slack_and_equal_period(self):
        circuit = nand_chain(2)
        timings = uniform(circuit, 5.0)
        self.assertEqual(path_delay_ns(circuit, timings), 10.0)

        # Equal period: zero slack, exactly one stage.
        self.assertEqual(slack_ns(circuit, timings, 10.0), 0.0)
        self.assertEqual(required_stages(circuit, timings, 10.0), 1)

        # Short period: negative slack, two balanced stages.
        self.assertEqual(slack_ns(circuit, timings, 8.0), -2.0)
        self.assertEqual(required_stages(circuit, timings, 8.0), 2)
        self.assertFalse(
            frequency_scenarios(circuit, timings, periods_ns=(8.0,))
            ["scenarios"][0]["meets_budget"])

        # Per-stage penalties enter both slack and the stage budget.
        self.assertEqual(slack_ns(circuit, timings, 20.0, setup_ns=1.0,
                                  skew_ns=2.0, margin_ns=3.0), 4.0)
        self.assertEqual(required_stages(circuit, timings, 12.0, setup_ns=1.0,
                                         skew_ns=2.0, margin_ns=3.0), 2)

    def test_zero_delay_is_explicit_not_default(self):
        circuit = nand_chain(3)
        explicit_zero = [GateTiming(0.0, source="explicit-zero")
                         for _ in circuit.gates]
        self.assertEqual(path_delay_ns(circuit, explicit_zero), 0.0)
        self.assertEqual(slack_ns(circuit, explicit_zero, 50.0), 50.0)
        self.assertEqual(required_stages(circuit, explicit_zero, 50.0), 1)

        # GateTiming() defaults to 0.0 but its source is "unspecified": the
        # zero must not be mistaken for a declared delay.
        default_zero = [GateTiming() for _ in circuit.gates]
        self.assertIsNone(path_delay_ns(circuit, default_zero))
        self.assertEqual(report(circuit, default_zero)["timing_status"],
                         "unknown")

    def test_unknown_and_partial_timings_are_not_zero(self):
        circuit = nand_chain(3)
        self.assertIsNone(path_delay_ns(circuit, None))
        self.assertIsNone(slack_ns(circuit, None, 100.0))
        self.assertIsNone(required_stages(circuit, None, 100.0))
        # An exhausted stage budget is invalid even when timing is unknown.
        with self.assertRaises(ValueError):
            required_stages(circuit, None, 5.0, setup_ns=5.0)
        data = report(circuit, None)
        self.assertEqual(data["timing_status"], "unknown")
        self.assertIsNone(data["worst_path_ns"])
        self.assertIsNone(data["worst_path"]["delay_ns"])
        self.assertEqual(data["worst_path"]["criterion"], "max_logic_depth")
        self.assertEqual(data["worst_path"]["depth"], 3)

        partial = [
            GateTiming(5.0, source="datasheet: test"),
            GateTiming(5.0),  # unspecified
            GateTiming(5.0, source="datasheet: test"),
        ]
        self.assertIsNone(path_delay_ns(circuit, partial))
        self.assertEqual(report(circuit, partial)["timing_status"], "partial")
        self.assertEqual(report(circuit, partial)["unknown_gate_indices"], [1])

        assumed = [GateTiming(5.0, source="assumed") for _ in circuit.gates]
        self.assertIsNone(path_delay_ns(circuit, assumed))
        self.assertEqual(report(circuit, assumed)["timing_status"], "unknown")

    def test_corner_uses_only_supplied_min_max(self):
        circuit = nand_chain(2)
        timings = [GateTiming(delay_ns=5.0, delay_min_ns=3.0,
                              delay_max_ns=8.0, source=SOURCE)
                   for _ in circuit.gates]
        self.assertEqual(path_delay_ns(circuit, timings), 16.0)  # max default
        self.assertEqual(path_delay_ns(circuit, timings, corner="nominal"), 10.0)
        self.assertEqual(path_delay_ns(circuit, timings, corner="min"), 6.0)
        self.assertEqual(slack_ns(circuit, timings, 20.0), 4.0)
        self.assertEqual(report(circuit, timings)["corner"], "max")

        # Fallback to delay_ns when a min/max field is absent.
        nominal_only = uniform(circuit, 5.0)
        self.assertEqual(path_delay_ns(circuit, nominal_only, corner="max"), 10.0)

    def test_frequency_scenarios_are_budget_only(self):
        circuit = nand_chain(2)
        timings = uniform(circuit, 5.0)
        table = frequency_scenarios(circuit, timings)
        self.assertEqual(table["timing_status"], "known")
        self.assertEqual(table["path_delay_ns"], 10.0)
        self.assertEqual([item["period_ns"] for item in table["scenarios"]],
                         [100.0, 66.67, 50.0])
        for item, expected in zip(table["scenarios"], (90.0, 56.67, 40.0)):
            self.assertAlmostEqual(item["slack_ns"], expected)
        self.assertEqual([item["required_stages"] for item in table["scenarios"]],
                         [1, 1, 1])
        self.assertEqual([item["meets_budget"] for item in table["scenarios"]],
                         [True, True, True])
        self.assertEqual(table["scenarios"][0]["frequency_mhz"], 10.0)
        self.assertEqual(table["scenarios"][2]["frequency_mhz"], 20.0)
        joined = " ".join(table["assumptions"]).lower()
        self.assertIn("do not assert", joined)
        self.assertIn("physically achievable", joined)
        self.assertIn("not a claim", table["scope"])
        self.assertNotIn("not computed", joined)
        self.assertIn("no single clock period", joined)

        custom = frequency_scenarios(circuit, timings, periods_ns=(12.0, 10.0,
                                                                    8.0))
        self.assertEqual([item["slack_ns"] for item in custom["scenarios"]],
                         [2.0, 0.0, -2.0])
        self.assertEqual(
            [item["required_stages"] for item in custom["scenarios"]],
            [1, 1, 2])
        self.assertEqual(
            [item["meets_budget"] for item in custom["scenarios"]],
            [True, True, False])

        unknown = frequency_scenarios(circuit, None)
        for item in unknown["scenarios"]:
            self.assertIsNone(item["slack_ns"])
            self.assertIsNone(item["required_stages"])
            self.assertIsNone(item["meets_budget"])

        # A period smaller than the penalties has no finite stage budget.
        exhausted = frequency_scenarios(circuit, timings, periods_ns=(5.0,),
                                        setup_ns=3.0, skew_ns=2.0)
        item = exhausted["scenarios"][0]
        self.assertEqual(item["stage_budget_ns"], 0.0)
        self.assertIsNone(item["required_stages"])
        self.assertFalse(item["meets_budget"])

    def test_report_without_period_does_not_assume_a_clock(self):
        circuit = nand_chain(2)
        data = report(circuit, uniform(circuit, 5.0))
        self.assertIsNone(data["period_ns"])
        self.assertIsNone(data["slack_ns"])
        self.assertIsNone(data["required_stages"])
        self.assertIn("No period_ns supplied",
                      " ".join(data["assumptions"]))
        self.assertTrue(data["assumptions"])
        self.assertTrue(data["unmodelled"])

    def test_invalid_arguments_are_rejected(self):
        circuit = nand_chain(2)
        timings = uniform(circuit, 5.0)
        one = [timings[0]]

        with self.assertRaises(TypeError):
            path_delay_ns("not-a-circuit", timings)
        with self.assertRaises(ValueError):
            path_delay_ns(circuit, one)
        with self.assertRaises(TypeError):
            path_delay_ns(circuit, [timings[0], 5.0])
        with self.assertRaises(TypeError):
            path_delay_ns(circuit, "ab")
        with self.assertRaises(ValueError):
            path_delay_ns(circuit, [GateTiming(-1.0, source=SOURCE),
                                    GateTiming(1.0, source=SOURCE)])
        with self.assertRaises(ValueError):
            path_delay_ns(circuit, [GateTiming(math.nan, source=SOURCE),
                                    GateTiming(1.0, source=SOURCE)])
        with self.assertRaises(ValueError):
            path_delay_ns(circuit, [GateTiming(1.0, delay_min_ns=5.0,
                                               delay_max_ns=3.0, source=SOURCE),
                                    timings[1]])
        with self.assertRaises(TypeError):
            path_delay_ns(circuit, [GateTiming(1.0, source=None), timings[1]])
        with self.assertRaises(ValueError):
            path_delay_ns(circuit, timings, corner="typical")

        for bad_period in (0, -1, math.inf, math.nan, "10", None, True):
            with self.subTest(period=bad_period):
                with self.assertRaises((TypeError, ValueError)):
                    slack_ns(circuit, timings, bad_period)

        for name in ("setup_ns", "skew_ns", "margin_ns"):
            with self.subTest(penalty=name):
                with self.assertRaises(ValueError):
                    slack_ns(circuit, timings, 10.0, **{name: -1.0})
                with self.assertRaises(TypeError):
                    slack_ns(circuit, timings, 10.0, **{name: "1"})

        with self.assertRaises(ValueError):
            required_stages(circuit, timings, 5.0, setup_ns=5.0)
        with self.assertRaises(ValueError):
            required_stages(circuit, timings, 5.0, setup_ns=6.0)

        with self.assertRaises(ValueError):
            frequency_scenarios(circuit, timings, periods_ns=())
        with self.assertRaises(ValueError):
            frequency_scenarios(circuit, timings, periods_ns=(0.0,))
        with self.assertRaises(TypeError):
            frequency_scenarios(circuit, timings, periods_ns="100")
        with self.assertRaises(ValueError):
            report(circuit, timings, period_ns=0.0)
        with self.assertRaises(ValueError):
            report(circuit, timings, periods_ns=(0.0,))

    def test_report_has_the_required_sections(self):
        circuit = nand_chain(3)
        data = report(circuit, uniform(circuit, 2.0), period_ns=10.0)
        for key in ("gates", "depth", "worst_path", "worst_path_ns",
                    "slack_ns", "required_stages", "stages", "assumptions",
                    "timing_status", "corner", "unmodelled"):
            self.assertIn(key, data)
        self.assertEqual(data["gates"], 3)
        self.assertEqual(data["depth"], 3)
        self.assertEqual(data["worst_path"]["gate_count"], 3)
        self.assertEqual(data["slack_ns"], 4.0)
        self.assertEqual(data["required_stages"], 1)
        self.assertEqual(data["schema"], "besm6-timing-paths-v1")


if __name__ == "__main__":
    unittest.main()
