import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import machine_netlist  # noqa: E402
from timing import GateTiming  # noqa: E402
import timing_paths  # noqa: E402
import timing_json  # noqa: E402
from timing_json import build_timing, export  # noqa: E402

PERIODS = [100.0, 66.67, 50.0]


def _by_id(paths):
    return {path["id"]: path for path in paths}


def _path_ns_values(path):
    """Yield every nanosecond leaf on one path."""
    for key in ("delay_ns", "slack_ns"):
        for corner in ("min", "typ", "max"):
            yield f"{key}.{corner}", path[key][corner]
    for key in ("setup_ns", "hold_ns", "skew_ns", "margin_ns"):
        yield f"{key}.value", path[key]["value"]


class TimingJsonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.document = build_timing()
        cls.paths = _by_id(cls.document["paths"])
        cls.blocks = machine_netlist.collect()

    def test_schema_structure_and_block_coverage(self):
        data = self.document
        self.assertEqual(data["schema"], "besm6-timing-v1")
        self.assertEqual(data["generated_from"], "netlist+chip_specs")
        self.assertEqual(data["design"], "besm6-k155")

        clock = data["clock"]
        self.assertEqual(clock["target_hz"], 10_000_000.0)
        self.assertEqual(clock["period_ns"], 100.0)
        self.assertEqual(clock["period_status"], "estimate")
        self.assertEqual(len(clock["domains"]), 1)
        self.assertEqual(clock["domains"][0]["name"], "cpu")
        self.assertIsNone(clock["domains"][0]["skew_ns"]["value"])
        self.assertEqual(clock["domains"][0]["skew_ns"]["status"], "unknown")
        self.assertIsNone(clock["domains"][0]["jitter_ns"]["value"])
        self.assertEqual(
            [row["period_ns"] for row in clock["period_scenarios"]],
            PERIODS)
        self.assertAlmostEqual(
            clock["period_scenarios"][0]["frequency_mhz"], 10.0)
        self.assertAlmostEqual(
            clock["period_scenarios"][1]["frequency_mhz"], 15.0, delta=0.01)
        self.assertAlmostEqual(
            clock["period_scenarios"][2]["frequency_mhz"], 20.0)
        for row in clock["period_scenarios"]:
            self.assertEqual(row["basis"], "assumption")
            self.assertEqual(row["status"], "assumption")
            self.assertTrue(row["source"].startswith("assumption:"))

        self.assertEqual(data["conditions"]["temperature_c"], 25)
        self.assertEqual(data["conditions"]["voltage_v"], 5.0)
        self.assertEqual(data["conditions"]["load_pf"], 50)
        self.assertEqual(data["conditions"]["corner"], "max")

        expected_blocks = {block["id"] for block in self.blocks}
        self.assertEqual({path["block"] for path in data["paths"]},
                         expected_blocks)
        expected_paths = sum(len(block["circuits"])
                             for block in self.blocks)
        self.assertEqual(len(data["paths"]), expected_paths)
        ids = [path["id"] for path in data["paths"]]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(len(ids), len(set(ids)))
        for path in data["paths"]:
            for key in ("id", "block", "start", "end", "elements"):
                self.assertIn(key, path)
            self.assertIsInstance(path["elements"], int)
            self.assertGreaterEqual(path["elements"], 0)
            self.assertIn(path["result"], {"pass", "fail", "unknown"})
            self.assertIn("delay_ns", path)
            for key in ("setup_ns", "hold_ns", "skew_ns", "margin_ns"):
                self.assertIn(key, path)
            self.assertIn("slack_ns", path)

        summary = data["summary"]
        self.assertEqual(summary["paths_total"], len(data["paths"]))
        self.assertEqual(
            summary["paths_pass"] + summary["paths_fail"]
            + summary["paths_unknown"], summary["paths_total"])
        self.assertTrue(data["violations"])
        self.assertTrue(data["unknowns"])
        self.assertTrue(data["assumptions"])
        self.assertTrue(data["unmodelled"])
        self.assertTrue(data["sources"])
        self.assertIsNone(data["scenario_report"])

    def test_paths_match_explicit_netlist(self):
        circuits = {}
        for block in self.blocks:
            for circuit in block["circuits"]:
                circuits[(block["id"], circuit.name)] = circuit

        for path in self.document["paths"]:
            with self.subTest(path=path["id"]):
                circuit = circuits[(path["block"], path["circuit"])]
                reference = timing_paths.report(circuit, None)
                self.assertEqual(path["gates"], len(circuit.gates))
                self.assertEqual(
                    path["depth"],
                    circuit.resources()["max_logic_depth"])
                self.assertEqual(path["depth"], reference["depth"])
                self.assertEqual(path["end"],
                                 reference["worst_path"]["output"])
                self.assertEqual(path["elements"],
                                 reference["worst_path"]["gate_count"])
                self.assertEqual(path["start"],
                                 reference["worst_path"]["wires"][0])
                self.assertIsNone(reference["path_delay_ns"])
                self.assertIsNone(path["delay_ns"]["min"])
                self.assertIsNone(path["delay_ns"]["typ"])
                self.assertIsNone(path["delay_ns"]["max"])

    def test_unknown_statuses_without_gate_timing(self):
        data = self.document
        for path in data["paths"]:
            with self.subTest(path=path["id"]):
                self.assertEqual(path["delay_ns"]["status"], "unknown")
                self.assertEqual(
                    path["delay_ns"]["source_quality"], "not_specified")
                self.assertEqual(path["delay_ns"]["sources"], [])
                for name, value in _path_ns_values(path):
                    self.assertIsNone(value, f"{path['id']}.{name}")
                for key in ("setup_ns", "hold_ns", "skew_ns", "margin_ns"):
                    self.assertEqual(path[key]["status"], "unknown")
                    self.assertEqual(path[key]["source_quality"],
                                     "not_specified")
                self.assertEqual(path["slack_ns"]["status"], "unknown")
                self.assertEqual(path["result"], "unknown")
                self.assertEqual(path["timing_status"], "unknown")

        summary = data["summary"]
        self.assertIsNone(summary["worst_path_ns"])
        self.assertIsNone(summary["max_frequency_hz"])
        self.assertIsNone(summary["meets_target"])
        self.assertEqual(summary["paths_pass"], 0)
        self.assertEqual(summary["paths_fail"], 0)
        self.assertEqual(summary["paths_unknown"], len(data["paths"]))
        self.assertEqual(summary["timing_status"], "unknown")
        self.assertEqual(summary["frequency_status"], "unknown")

        unknown_paths = {row["path"] for row in data["violations"]
                         if row["status"] == "unknown"}
        self.assertTrue(set(self.paths) <= unknown_paths)
        self.assertTrue(any(row["type"] == "memory_ac"
                            for row in data["violations"]))

    def test_no_fake_frequency(self):
        for target in (1.0, 10_000_000.0, 100_000_000.0):
            with self.subTest(target_hz=target):
                data = build_timing(target_hz=target)
                self.assertEqual(data["clock"]["target_hz"], target)
                self.assertIsNone(data["summary"]["max_frequency_hz"])
                self.assertIsNone(data["summary"]["meets_target"])
                self.assertIsNone(data["summary"]["worst_path_ns"])
                for path in data["paths"]:
                    self.assertEqual(path["result"], "unknown")
                    for _name, value in _path_ns_values(path):
                        self.assertIsNone(value)

        # An explicit assumption scenario is arithmetic only; it must not turn
        # the datasheet path rows into a frequency claim.
        scenario = build_timing(scenario_gate_delay_ns=1.0)
        self.assertIsNotNone(scenario["scenario_report"])
        self.assertIsNone(scenario["summary"]["max_frequency_hz"])
        self.assertIsNone(scenario["summary"]["meets_target"])
        self.assertEqual(scenario["summary"]["paths_unknown"],
                         len(scenario["paths"]))

        zero = build_timing(scenario_gate_delay_ns=0.0)
        self.assertIsNone(zero["summary"]["max_frequency_hz"])
        self.assertIsNone(zero["summary"]["meets_target"])
        for entry in zero["scenario_report"]["circuits"]:
            self.assertEqual(entry["worst_path_ns"], 0.0)

    def test_scenario_report_is_explicit_assumption(self):
        data = build_timing(scenario_gate_delay_ns=2.0,
                            scenario_source="test fixture")
        scenario = data["scenario_report"]
        self.assertEqual(scenario["schema"], "besm6-timing-scenario-v1")
        self.assertEqual(scenario["basis"], "assumption")
        self.assertEqual(scenario["timing_status"], "assumption")
        self.assertTrue(scenario["scenario_only"])
        self.assertFalse(scenario["frequency_proof"])
        self.assertEqual(scenario["gate_delay_ns"], 2.0)
        self.assertEqual(scenario["period_ns"], 100.0)
        self.assertEqual(scenario["frequency_mhz"], 10.0)
        self.assertTrue(
            scenario["gate_timing_source"].startswith("assumption:"))
        self.assertGreater(scenario["circuit_count"], 0)
        self.assertGreater(scenario["gates"], 0)

        for entry in scenario["circuits"]:
            with self.subTest(circuit=entry["id"]):
                self.assertEqual(entry["basis"], "assumption")
                self.assertEqual(entry["timing_status"], "assumption")
                self.assertEqual(entry["gate_delay_ns"], 2.0)
                self.assertTrue(entry["gate_timing_source"].startswith(
                    "assumption:"))
                for label in entry["timing_sources"]:
                    self.assertTrue(label.startswith("assumption:"), label)
                self.assertIsNotNone(entry["worst_path_ns"])
                self.assertIsNotNone(entry["slack_ns"])
                self.assertEqual(
                    [row["period_ns"] for row in entry["frequency_scenarios"]],
                    PERIODS)
                for row in entry["frequency_scenarios"]:
                    self.assertEqual(row["timing_status"], "assumption")
                    self.assertEqual(row["basis"], "assumption")
                    self.assertEqual(row["timing_paths_status"], "known")
                    self.assertAlmostEqual(
                        row["slack_ns"],
                        row["period_ns"] - row["path_delay_ns"])
                self.assertAlmostEqual(
                    entry["frequency_scenarios"][0]["frequency_mhz"], 10.0)
                self.assertAlmostEqual(
                    entry["frequency_scenarios"][1]["frequency_mhz"], 15.0,
                    delta=0.01)
                self.assertAlmostEqual(
                    entry["frequency_scenarios"][2]["frequency_mhz"], 20.0)

        joined = " ".join([scenario["scope"], *scenario["assumptions"]])
        self.assertIn("not a frequency proof", joined.lower())

        alias = build_timing(gate_delay_ns=2.0, scenario_source="test fixture")
        self.assertEqual(alias["scenario_report"]["gate_delay_ns"], 2.0)
        with self.assertRaises(ValueError):
            build_timing(scenario_gate_delay_ns=1.0, gate_delay_ns=1.0)

    def test_complete_data_enables_frequency(self):
        timings = {
            path["id"]: [
                GateTiming(0.1, source="test: complete fixture")
                for _ in range(path["gates"])
            ]
            for path in self.document["paths"]
        }
        complete = build_timing(
            gate_timings=timings,
            setup_ns=0, hold_ns=0, skew_ns=0, margin_ns=0)

        summary = complete["summary"]
        self.assertEqual(summary["timing_status"], "known")
        self.assertIsNotNone(summary["worst_path_ns"])
        self.assertIsNotNone(summary["max_frequency_hz"])
        self.assertIs(summary["meets_target"],
                      summary["max_frequency_hz"] >= summary["target_hz"])
        self.assertEqual(summary["paths_pass"], len(complete["paths"]))
        self.assertEqual(summary["paths_fail"], 0)
        self.assertEqual(summary["paths_unknown"], 0)
        worst = max(path["delay_ns"]["max"]
                    for path in complete["paths"])
        self.assertAlmostEqual(summary["worst_path_ns"], worst)
        self.assertAlmostEqual(summary["max_frequency_hz"],
                               1_000_000_000.0 / worst)
        self.assertFalse(any(row["status"] == "unknown"
                             for row in complete["violations"]
                             if row["type"] == "setup"))

        for path in complete["paths"]:
            self.assertEqual(path["delay_ns"]["status"], "known")
            self.assertIsNotNone(path["delay_ns"]["min"])
            self.assertIsNotNone(path["delay_ns"]["typ"])
            self.assertIsNotNone(path["delay_ns"]["max"])
            self.assertEqual(path["setup_ns"]["status"], "assumption")
            self.assertEqual(path["slack_ns"]["status"], "known")
            self.assertEqual(path["result"], "pass")

        # Declared delays without the complete penalty set are not enough for
        # slack, pass/fail, worst_path_ns or a frequency.
        partial_penalty = build_timing(gate_timings=timings)
        self.assertEqual(partial_penalty["summary"]["timing_status"], "known")
        self.assertIsNone(partial_penalty["summary"]["worst_path_ns"])
        self.assertIsNone(partial_penalty["summary"]["max_frequency_hz"])
        self.assertIsNone(partial_penalty["summary"]["meets_target"])
        self.assertEqual(partial_penalty["summary"]["paths_unknown"],
                         len(partial_penalty["paths"]))

        # One missing path keeps the machine total conservative.
        missing = dict(timings)
        missing.pop(next(iter(missing)))
        partial = build_timing(
            gate_timings=missing,
            setup_ns=0, hold_ns=0, skew_ns=0, margin_ns=0)
        self.assertEqual(partial["summary"]["timing_status"], "partial")
        self.assertIsNone(partial["summary"]["worst_path_ns"])
        self.assertIsNone(partial["summary"]["max_frequency_hz"])
        self.assertIsNone(partial["summary"]["meets_target"])
        self.assertEqual(partial["summary"]["paths_unknown"], 1)

    def test_memory_fields_are_separate_and_honest(self):
        memory = self.document["memory"]
        self.assertEqual(memory["part"], "K565RU5")
        self.assertEqual(memory["part_id"], "k565ru5")
        self.assertEqual(memory["designation"], "К565РУ5")
        self.assertEqual(memory["package"]["pin_count"], 16)
        self.assertEqual(memory["organization"], "65536x1")
        self.assertEqual(memory["grades"], ["Б", "В", "Г", "Д"])
        self.assertIsNone(memory["grade"])
        self.assertEqual(memory["grade_status"], "not_selected")

        self.assertEqual(memory["tcac_ns"]["by_grade"],
                         {"Б": 70.0, "В": 90.0, "Г": 120.0, "Д": 150.0})
        self.assertEqual(memory["tdf_ns"]["by_grade"],
                         {"Б": 35.0, "В": 40.0, "Г": 60.0, "Д": 90.0})
        self.assertIsNone(memory["tcac_ns"]["value"])
        self.assertIsNone(memory["tdf_ns"]["value"])
        self.assertEqual(memory["tcac_ns"]["status"], "secondary")
        self.assertEqual(memory["tdf_ns"]["status"], "secondary")

        self.assertEqual(memory["trc_ns"]["value"], 230.0)
        self.assertEqual(memory["trc_ns"]["status"], "secondary")
        for name in ("trac_ns", "tras_ns", "trp_ns", "tcas_ns", "trcd_ns"):
            with self.subTest(field=name):
                self.assertIsNone(memory[name]["value"])
                self.assertEqual(memory[name]["status"], "not_specified")
        self.assertNotEqual(memory["trac_ns"]["value"], 0)

        self.assertEqual(memory["refresh"]["rows"], 256)
        self.assertEqual(memory["refresh"]["interval_ms"], 2.0)
        self.assertEqual(memory["refresh"]["status"], "secondary")
        self.assertIsNone(memory["page_mode"]["supported"])
        self.assertEqual(memory["page_mode"]["status"], "unknown")
        self.assertEqual(memory["page_mode"]["source_quality"], "estimate")
        for name in ("setup_ns", "hold_ns", "tasr_ns", "trah_ns",
                     "tasc_ns", "tcah_ns"):
            self.assertIsNone(memory["constraints"][name]["value"])
            self.assertEqual(memory["constraints"][name]["status"],
                             "not_specified")
        self.assertTrue(memory["sources"])

    def test_export_is_create_only_and_deterministic(self):
        document = build_timing()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "nested" / "timing.json"
            second = root / "second.json"
            third = root / "default.json"

            self.assertEqual(export(first, document), first)
            text = first.read_text(encoding="utf-8")
            self.assertEqual(json.loads(text), document)
            self.assertNotIn("timestamp", text.lower())
            self.assertNotIn("generated_at", text.lower())
            self.assertTrue(text.endswith("\n"))

            self.assertEqual(export(second, document), second)
            self.assertEqual(second.read_text(encoding="utf-8"), text)

            self.assertEqual(export(third), third)
            self.assertEqual(third.read_text(encoding="utf-8"), text)

            with self.assertRaises(FileExistsError):
                export(first, document)
            self.assertEqual(first.read_text(encoding="utf-8"), text)

            bad = root / "bad.json"
            with self.assertRaises(TypeError):
                export(bad, {"value": object()})
            self.assertFalse(bad.exists())

            nan = root / "nan.json"
            with self.assertRaises(ValueError):
                export(nan, {"value": math.nan})
            self.assertFalse(nan.exists())

            with self.assertRaises(TypeError):
                export(root / "not-a-mapping.json", ["not", "a", "mapping"])

    def test_invalid_arguments(self):
        for target in (0, -1, math.inf, math.nan, "100", True):
            with self.subTest(target_hz=target):
                with self.assertRaises((TypeError, ValueError)):
                    build_timing(target_hz=target)

        for delay in (-1, math.inf, math.nan, "1", True):
            with self.subTest(scenario_gate_delay_ns=delay):
                with self.assertRaises((TypeError, ValueError)):
                    build_timing(scenario_gate_delay_ns=delay)

        for source in ("", "   ", None, 5):
            with self.subTest(scenario_source=source):
                with self.assertRaises((TypeError, ValueError)):
                    build_timing(scenario_gate_delay_ns=1.0,
                                 scenario_source=source)

        for name in ("setup_ns", "hold_ns", "skew_ns", "margin_ns"):
            for value in (-1, math.inf, math.nan, "0", True):
                with self.subTest(penalty=name, value=value):
                    with self.assertRaises((TypeError, ValueError)):
                        build_timing(**{name: value})

        first = self.document["paths"][0]
        for bad in ([], "timings", 5):
            with self.subTest(gate_timings=type(bad).__name__):
                with self.assertRaises(TypeError):
                    build_timing(gate_timings=bad)
        with self.assertRaises(ValueError):
            build_timing(gate_timings={"no-such-path": []})
        with self.assertRaises(TypeError):
            build_timing(gate_timings={1: []})
        with self.assertRaises(ValueError):
            build_timing(gate_timings={
                first["id"]: [GateTiming(1.0, source="test")]})
        with self.assertRaises(TypeError):
            build_timing(gate_timings={
                first["id"]: [object() for _ in range(first["gates"])]})

        generator_timings = {
            first["id"]: (
                GateTiming(1.0, source="test: generator fixture")
                for _ in range(first["gates"])
            )
        }
        generated = build_timing(
            gate_timings=generator_timings,
            setup_ns=0, hold_ns=0, skew_ns=0, margin_ns=0)
        generated_path = _by_id(generated["paths"])[first["id"]]
        self.assertEqual(generated_path["delay_ns"]["status"], "known")
        self.assertIsNotNone(generated_path["delay_ns"]["max"])

        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(FileNotFoundError):
                build_timing(chip_specs_dir=directory)

    def test_build_is_deterministic(self):
        first = json.dumps(build_timing(), ensure_ascii=False, sort_keys=True)
        second = json.dumps(build_timing(), ensure_ascii=False, sort_keys=True)
        self.assertEqual(first, second)
        self.assertNotIn("timestamp", first.lower())
        self.assertNotIn("generated_at", first.lower())


if __name__ == "__main__":
    unittest.main()
