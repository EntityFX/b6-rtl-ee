import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from netlist import Circuit, build_adder  # noqa: E402
from timing import GateTiming  # noqa: E402
import timing_paths  # noqa: E402
from timing_report import (  # noqa: E402
    CIRCUIT_BUILDERS,
    collect_circuits,
    scenario_report,
    timing_report,
    write_json,
)

EXPECTED_IDS = {
    "adder15", "adder48", "adder52", "control-former", "control-checker",
    "alu52", "address", "fetch-halfword", "fetch-kh", "decode", "supervisor",
    "bak-brz", "microcode", "io-uvu", "memory-mapping", "exponent-compare",
    "mantissa-flags", "barrel-shift41",
}


def _ns_fields(value, prefix=""):
    """Yield (path, value) for every JSON key whose name ends in '_ns'."""
    if isinstance(value, dict):
        for key, item in value.items():
            path = f"{prefix}.{key}" if prefix else key
            if isinstance(key, str) and key.endswith("_ns"):
                yield path, item
            else:
                yield from _ns_fields(item, path)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _ns_fields(item, f"{prefix}[{index}]")


class TimingReportTests(unittest.TestCase):
    def test_collect_circuits_uses_real_module_builders(self):
        collected = collect_circuits()
        self.assertEqual(set(collected), EXPECTED_IDS)
        self.assertEqual(set(collected), set(CIRCUIT_BUILDERS))
        for circuit_id, entry in collected.items():
            with self.subTest(circuit=circuit_id):
                self.assertEqual(entry["id"], circuit_id)
                self.assertIsInstance(entry["circuit"], Circuit)
                self.assertEqual(entry["circuit_name"],
                                 entry["circuit"].name)
                self.assertEqual(entry["gates"],
                                 len(entry["circuit"].gates))
                self.assertEqual(
                    entry["depth"],
                    entry["circuit"].resources()["max_logic_depth"])
                self.assertIsInstance(entry["builder"], str)
                self.assertTrue(entry["builder"])

        # These values come from the existing real builders, not from a
        # duplicated table in timing_report.
        self.assertEqual(collected["adder15"]["gates"], 135)
        self.assertEqual(collected["adder15"]["depth"], 34)
        self.assertEqual(collected["alu52"]["gates"], 468)
        self.assertEqual(collected["address"]["gates"], 300)

        # Every call builds fresh circuits: no mutable module-level cache.
        second = collect_circuits()
        self.assertIsNot(collected["adder15"]["circuit"],
                         second["adder15"]["circuit"])

    def test_no_timings_means_no_nanoseconds(self):
        report = timing_report()
        self.assertEqual(report["schema"], "besm6-timing-report-v1")
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIsNone(report["period_ns"])
        self.assertFalse(report["clock_frequency_claimed"])
        self.assertFalse(report["frequency_proof"])
        self.assertEqual(report["circuit_count"], len(EXPECTED_IDS))
        self.assertGreater(report["gates"], 0)
        for entry in report["circuits"]:
            self.assertEqual(entry["timing_status"], "unknown")
            self.assertIsNone(entry["period_ns"])
            self.assertIsNone(entry["slack_ns"])
            self.assertIsNone(entry["required_stages"])
            self.assertIsNone(entry["stages"])
            self.assertEqual(entry["unknown_gate_indices"],
                             list(range(entry["gates"])))
        for path, value in _ns_fields(report):
            self.assertIsNone(value, path)

    def test_unspecified_and_partial_gate_timings_stay_unknown(self):
        circuit = build_adder(2)
        timings = [GateTiming() for _ in circuit.gates]

        data = timing_report({"adder2": circuit},
                             gate_timings={"adder2": timings})
        entry = data["circuits"][0]
        self.assertEqual(entry["timing_status"], "unknown")
        self.assertEqual(entry["unknown_gate_indices"],
                         list(range(len(circuit.gates))))
        for path, value in _ns_fields(entry):
            self.assertIsNone(value, path)

        timings[0] = GateTiming(1.0, source="datasheet: test-fixture")
        data = timing_report({"adder2": circuit},
                             gate_timings={"adder2": timings})
        entry = data["circuits"][0]
        self.assertEqual(entry["timing_status"], "partial")
        self.assertEqual(entry["unknown_gate_indices"],
                         list(range(1, len(circuit.gates))))
        for path, value in _ns_fields(entry):
            self.assertIsNone(value, path)

    def test_declared_timings_delegate_to_timing_paths(self):
        circuit = build_adder(2)
        timings = [GateTiming(1.5, source="datasheet: test-fixture")
                   for _ in circuit.gates]
        reference = timing_paths.report(circuit, timings)

        data = timing_report({"adder2": circuit},
                             gate_timings={"adder2": timings})
        entry = data["circuits"][0]
        self.assertEqual(data["timing_status"], "known")
        self.assertEqual(entry["timing_status"], "known")
        self.assertEqual(entry["gates"], reference["gates"])
        self.assertEqual(entry["depth"], reference["depth"])
        self.assertEqual(entry["worst_path_ns"],
                         reference["worst_path_ns"])
        self.assertEqual(entry["worst_path"], reference["worst_path"])
        self.assertEqual(entry["timing_sources"],
                         {"datasheet: test-fixture": len(circuit.gates)})

        # No period was supplied, so slack/stages must not be invented even
        # though the worst path is now known.
        self.assertIsNotNone(entry["worst_path_ns"])
        self.assertIsNone(entry["period_ns"])
        self.assertIsNone(entry["stage_budget_ns"])
        self.assertIsNone(entry["slack_ns"])
        self.assertIsNone(entry["required_stages"])
        self.assertIsNone(entry["stages"])

    def test_missing_per_circuit_timing_is_not_borrowed(self):
        first, second = build_adder(2), build_adder(3)
        timings = [GateTiming(1.0, source="datasheet: test-fixture")
                   for _ in first.gates]
        data = timing_report({"first": first, "second": second},
                             gate_timings={"first": timings})
        entries = {entry["id"]: entry for entry in data["circuits"]}
        self.assertEqual(entries["first"]["timing_status"], "known")
        self.assertIsNotNone(entries["first"]["worst_path_ns"])
        self.assertEqual(entries["second"]["timing_status"], "unknown")
        self.assertIsNone(entries["second"]["worst_path_ns"])
        self.assertEqual(data["timing_status"], "partial")

    def test_scenario_report_is_explicitly_assumed(self):
        data = scenario_report(gate_delay_ns=0.5, source="test fixture")
        self.assertEqual(data["schema"], "besm6-timing-scenario-v1")
        self.assertEqual(data["basis"], "assumption")
        self.assertEqual(data["timing_status"], "assumption")
        self.assertTrue(data["scenario_only"])
        self.assertFalse(data["frequency_proof"])
        self.assertEqual(data["period_ns"], 100.0)
        self.assertEqual(data["frequency_mhz"], 10.0)
        self.assertEqual(data["gate_delay_ns"], 0.5)
        self.assertTrue(data["gate_timing_source"].startswith("assumption:"))
        self.assertEqual(data["circuit_count"], len(EXPECTED_IDS))
        self.assertGreater(data["gates"], 0)

        for entry in data["circuits"]:
            with self.subTest(circuit=entry["id"]):
                self.assertEqual(entry["basis"], "assumption")
                self.assertEqual(entry["timing_status"], "assumption")
                self.assertTrue(entry["scenario_only"])
                self.assertFalse(entry["frequency_proof"])
                self.assertEqual(entry["gate_delay_ns"], 0.5)
                self.assertTrue(
                    entry["gate_timing_source"].startswith("assumption:"))
                self.assertTrue(entry["timing_sources"])
                for label in entry["timing_sources"]:
                    self.assertTrue(label.startswith("assumption:"), label)
                self.assertIsNotNone(entry["worst_path_ns"])
                self.assertIsNotNone(entry["slack_ns"])
                self.assertGreaterEqual(entry["required_stages"], 1)
                self.assertEqual(
                    [row["period_ns"] for row in entry["frequency_scenarios"]],
                    [100.0, 66.67, 50.0])
                self.assertAlmostEqual(
                    entry["frequency_scenarios"][0]["frequency_mhz"], 10.0)
                self.assertAlmostEqual(
                    entry["frequency_scenarios"][1]["frequency_mhz"], 15.0,
                    delta=0.01)
                self.assertAlmostEqual(
                    entry["frequency_scenarios"][2]["frequency_mhz"], 20.0)
                for row in entry["frequency_scenarios"]:
                    self.assertEqual(row["timing_status"], "assumption")
                    self.assertEqual(row["basis"], "assumption")
                    self.assertEqual(row["timing_paths_status"], "known")

        joined = " ".join([data["scope"], *data["assumptions"]]).lower()
        self.assertIn("not a frequency proof", joined)
        self.assertIn("physically achievable", joined)

    def test_scenario_explicit_zero_and_fifteen_mhz(self):
        data = scenario_report(period_ns=66.67, gate_delay_ns=0.0,
                               source="explicit zero")
        self.assertAlmostEqual(data["frequency_mhz"], 15.0, delta=0.01)
        self.assertEqual(data["gate_delay_ns"], 0.0)
        for entry in data["circuits"]:
            with self.subTest(circuit=entry["id"]):
                self.assertEqual(entry["worst_path_ns"], 0.0)
                self.assertAlmostEqual(entry["slack_ns"], 66.67)
                self.assertEqual(entry["required_stages"], 1)
                self.assertEqual(
                    [row["period_ns"] for row in entry["frequency_scenarios"]],
                    [100.0, 66.67, 50.0])
                self.assertAlmostEqual(
                    entry["frequency_scenarios"][1]["frequency_mhz"], 15.0,
                    delta=0.01)
                self.assertAlmostEqual(
                    entry["frequency_scenarios"][2]["frequency_mhz"], 20.0)

    def test_write_json_is_create_only_and_deterministic(self):
        report = timing_report({"adder2": build_adder(2)})
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "nested" / "timing.json"
            second = root / "second.json"

            self.assertEqual(write_json(first, report), first)
            text = first.read_text(encoding="utf-8")
            self.assertEqual(json.loads(text), report)
            self.assertNotIn("timestamp", text.lower())
            self.assertNotIn("generated_at", text.lower())

            self.assertEqual(write_json(second, report), second)
            self.assertEqual(second.read_text(encoding="utf-8"), text)

            with self.assertRaises(FileExistsError):
                write_json(first, report)
            self.assertEqual(first.read_text(encoding="utf-8"), text)

            bad = root / "bad.json"
            with self.assertRaises(TypeError):
                write_json(bad, {"circuit": build_adder(2)})
            self.assertFalse(bad.exists())

            nan = root / "nan.json"
            with self.assertRaises(ValueError):
                write_json(nan, {"value": math.nan})
            self.assertFalse(nan.exists())

    def test_empty_and_broken_inputs(self):
        empty = timing_report(circuits={})
        self.assertEqual(empty["circuits"], [])
        self.assertEqual(empty["circuit_count"], 0)
        self.assertEqual(empty["gates"], 0)
        self.assertEqual(empty["timing_status"], "empty")
        self.assertTrue(empty["assumptions"])

        for bad in ({"bad": object()}, {"bad": "not-a-circuit"},
                    {"bad": 1}, object()):
            with self.subTest(value=type(bad).__name__):
                with self.assertRaises(TypeError):
                    timing_report(circuits=bad)

        circuit = build_adder(2)
        single = timing_report(circuits=circuit)
        self.assertEqual(single["circuit_count"], 1)
        self.assertEqual(single["circuits"][0]["id"], circuit.name)
        self.assertEqual(single["timing_status"], "unknown")

        listed = timing_report(circuits=[circuit])
        self.assertEqual(listed["circuit_count"], 1)
        self.assertEqual(listed["circuits"][0]["id"], circuit.name)

        with self.assertRaises(TypeError):
            timing_report(circuits=[circuit, object()])
        with self.assertRaises(ValueError):
            timing_report(circuits=[circuit, circuit])
        with self.assertRaises(TypeError):
            timing_report(circuits={"a": circuit, "b": build_adder(3)},
                          gate_timings=[GateTiming(1.0,
                                                   source="datasheet: x")])

    def test_scenario_rejects_bad_arguments(self):
        for period in (0, -1, math.inf, math.nan, "100", True, None):
            with self.subTest(period=period):
                with self.assertRaises((TypeError, ValueError)):
                    scenario_report(period_ns=period, gate_delay_ns=1.0)
        for delay in (-1, math.inf, math.nan, "1", True):
            with self.subTest(delay=delay):
                with self.assertRaises((TypeError, ValueError)):
                    scenario_report(gate_delay_ns=delay)
        with self.assertRaises(ValueError):
            scenario_report()  # no explicit gate-delay assumption
        for source in ("", "   ", None, 5):
            with self.subTest(source=source):
                with self.assertRaises((TypeError, ValueError)):
                    scenario_report(gate_delay_ns=1.0, source=source)

    def test_reports_do_not_mutate_circuits(self):
        collected = collect_circuits()

        def snapshot(circuit):
            return (
                circuit.name,
                len(circuit.gates),
                tuple(circuit.inputs.items()),
                tuple(circuit.outputs.items()),
                tuple((gate.a.index, gate.b.index, gate.y.index)
                      for gate in circuit.gates),
                circuit.resources()["max_logic_depth"],
            )

        before = {circuit_id: snapshot(entry["circuit"])
                  for circuit_id, entry in collected.items()}
        structural = {circuit_id: (entry["gates"], entry["depth"])
                      for circuit_id, entry in collected.items()}

        timing_report(circuits=collected)
        timings = {
            "adder15": [
                GateTiming(2.0, source="datasheet: test-fixture")
                for _ in collected["adder15"]["circuit"].gates
            ],
        }
        second = timing_report(circuits=collected, gate_timings=timings)
        statuses = {entry["id"]: entry["timing_status"]
                    for entry in second["circuits"]}
        self.assertEqual(statuses["adder15"], "known")

        after = {circuit_id: snapshot(entry["circuit"])
                 for circuit_id, entry in collected.items()}
        self.assertEqual(before, after)
        self.assertEqual(
            structural,
            {circuit_id: (entry["gates"], entry["depth"])
             for circuit_id, entry in collected.items()})


if __name__ == "__main__":
    unittest.main()
