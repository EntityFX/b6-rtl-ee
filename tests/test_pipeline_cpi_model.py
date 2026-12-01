"""Unit tests for the first-order 4-stage pipeline CPI model.

These tests exercise the model only.  They do not compile RTL, they do not run
a simulator and they make no timing/fmax claim.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
TOOL = TOOLS / "pipeline_cpi_model.py"
sys.path.insert(0, str(TOOLS))

import pipeline_cpi_model as model  # noqa: E402


class TestInstructionMix(unittest.TestCase):
    def test_presets_are_valid_and_sum_to_one(self):
        for name, mix in model.PRESETS.items():
            with self.subTest(mix=name):
                norm = mix.normalized()
                self.assertAlmostEqual(norm.total, 1.0, places=9)
                for value in (
                    norm.register, norm.load, norm.store,
                    norm.branch, norm.extracode,
                ):
                    self.assertGreaterEqual(value, 0.0)

    def test_residual_is_treated_as_register_work(self):
        mix = model.InstructionMix(load=0.20, store=0.10).normalized()
        self.assertAlmostEqual(mix.register, 0.70, places=9)
        self.assertAlmostEqual(mix.total, 1.0, places=9)

    def test_fraction_sum_above_one_is_rejected(self):
        mix = model.InstructionMix(
            register=0.80, load=0.20, store=0.10,
        )
        with self.assertRaises(ValueError):
            mix.normalized()

    def test_negative_or_nonfinite_fraction_is_rejected(self):
        for bad in (
            model.InstructionMix(load=-0.01),
            model.InstructionMix(store=float("nan")),
            model.InstructionMix(branch=float("inf")),
        ):
            with self.assertRaises(ValueError):
                bad.normalized()


class TestFetchWords(unittest.TestCase):
    def test_two_half_reuse(self):
        self.assertAlmostEqual(
            model.fetch_words_per_instruction(1.0), 0.5, places=12)
        self.assertAlmostEqual(
            model.fetch_words_per_instruction(0.5), 2.0 / 3.0, places=12)
        self.assertAlmostEqual(
            model.fetch_words_per_instruction(0.0), 1.0, places=12)

    def test_reuse_out_of_range_is_rejected(self):
        for bad in (-0.1, 1.1, float("nan")):
            with self.assertRaises(ValueError):
                model.fetch_words_per_instruction(bad)


class TestModelBounds(unittest.TestCase):
    def test_default_profile_is_four_stage(self):
        result = model.estimate_cpi(model.PRESETS["dhrystone"])
        self.assertEqual(result.pipeline_stages, 4)
        self.assertEqual(result.stage_profile, "IF/ID/EX/MEM-WB")

    def test_five_stage_is_not_the_reported_profile(self):
        with self.assertRaises(ValueError):
            model.estimate_cpi(
                model.PRESETS["dhrystone"], pipeline_stages=5)

    def test_known_dhrystone_case(self):
        result = model.estimate_cpi(
            model.PRESETS["dhrystone"],
            memory_ports=1,
            fetch_fifo_depth=4,
            branch_penalty=1.0,
        )
        self.assertAlmostEqual(result.cpi, 1.450, places=9)
        self.assertAlmostEqual(
            result.speedup_vs_measured, 4.2 / 1.450, places=9)

    def test_single_port_floor_and_breakdown(self):
        for name, mix in model.PRESETS.items():
            norm = mix.normalized()
            fetch_words = model.fetch_words_per_instruction(1.0)
            expected_floor = max(1.0, norm.data_accesses + fetch_words)
            for depth in (2, 4, 8):
                with self.subTest(mix=name, depth=depth):
                    result = model.estimate_cpi(
                        mix, memory_ports=1, fetch_fifo_depth=depth)
                    self.assertAlmostEqual(
                        result.port_floor, expected_floor, places=12)
                    self.assertAlmostEqual(
                        result.port_words_per_instruction,
                        norm.data_accesses + fetch_words, places=12)
                    self.assertGreaterEqual(result.cpi, expected_floor)

    def test_dual_port_floor_and_breakdown(self):
        for name, mix in model.PRESETS.items():
            norm = mix.normalized()
            fetch_words = model.fetch_words_per_instruction(1.0)
            expected_floor = max(1.0, norm.data_accesses, fetch_words)
            for depth in (2, 4, 8):
                with self.subTest(mix=name, depth=depth):
                    result = model.estimate_cpi(
                        mix, memory_ports=2, fetch_fifo_depth=depth)
                    self.assertAlmostEqual(
                        result.port_floor, expected_floor, places=12)
                    self.assertAlmostEqual(
                        result.port_words_per_instruction,
                        max(norm.data_accesses, fetch_words), places=12)
                    self.assertGreaterEqual(result.cpi, expected_floor)

    def test_no_negative_or_nan_over_grid(self):
        for mix in model.PRESETS.values():
            for ports in (1, 2):
                for depth in (0, 2, 4, 8):
                    for penalty in (1.0, 2.0):
                        with self.subTest(
                            ports=ports, depth=depth, penalty=penalty
                        ):
                            result = model.estimate_cpi(
                                mix,
                                memory_ports=ports,
                                fetch_fifo_depth=depth,
                                branch_penalty=penalty,
                                extracode_latency=8.0,
                            )
                            self.assertTrue(math.isfinite(result.cpi))
                            self.assertGreaterEqual(result.cpi, 1.0)
                            self.assertNotEqual(result.cpi, float("nan"))
                            self.assertTrue(math.isfinite(
                                result.speedup_vs_measured))
                            for value in (
                                result.port_floor,
                                result.fetch_collision_stall,
                                result.load_use_stall,
                                result.branch_stall,
                                result.extracode_stall,
                            ):
                                self.assertGreaterEqual(value, 0.0)
                                self.assertTrue(math.isfinite(value))


class TestModelSensitivity(unittest.TestCase):
    def test_dual_port_improves_or_equals_single_port(self):
        for name, mix in model.PRESETS.items():
            for depth in (2, 4, 8):
                for penalty in (1.0, 2.0):
                    with self.subTest(
                        mix=name, depth=depth, penalty=penalty
                    ):
                        single = model.estimate_cpi(
                            mix, memory_ports=1,
                            fetch_fifo_depth=depth,
                            branch_penalty=penalty,
                        )
                        dual = model.estimate_cpi(
                            mix, memory_ports=2,
                            fetch_fifo_depth=depth,
                            branch_penalty=penalty,
                        )
                        self.assertLessEqual(dual.cpi, single.cpi + 1e-12)
                        # All supplied presets have both fetch and data
                        # traffic, so the single-port collision term is real.
                        self.assertLess(dual.cpi, single.cpi)

    def test_deeper_fetch_fifo_reduces_single_port_cpi(self):
        for name, mix in model.PRESETS.items():
            with self.subTest(mix=name):
                cpi2 = model.estimate_cpi(
                    mix, memory_ports=1, fetch_fifo_depth=2).cpi
                cpi4 = model.estimate_cpi(
                    mix, memory_ports=1, fetch_fifo_depth=4).cpi
                cpi8 = model.estimate_cpi(
                    mix, memory_ports=1, fetch_fifo_depth=8).cpi
                self.assertGreater(cpi2, cpi4)
                self.assertGreater(cpi4, cpi8)

    def test_dual_port_has_no_steady_state_fifo_effect(self):
        for name, mix in model.PRESETS.items():
            with self.subTest(mix=name):
                values = {
                    depth: model.estimate_cpi(
                        mix, memory_ports=2,
                        fetch_fifo_depth=depth).cpi
                    for depth in (2, 4, 8)
                }
                self.assertAlmostEqual(values[2], values[4], places=12)
                self.assertAlmostEqual(values[4], values[8], places=12)

    def test_branch_penalty_raises_cpi_when_branches_exist(self):
        for name in ("dhrystone", "memory-heavy", "register-heavy"):
            with self.subTest(mix=name):
                low = model.estimate_cpi(
                    model.PRESETS[name], branch_penalty=1.0)
                high = model.estimate_cpi(
                    model.PRESETS[name], branch_penalty=2.0)
                self.assertGreater(high.cpi, low.cpi)

    def test_branch_penalty_has_no_effect_without_branches(self):
        low = model.estimate_cpi(
            model.PRESETS["bemsh-io"], branch_penalty=1.0)
        high = model.estimate_cpi(
            model.PRESETS["bemsh-io"], branch_penalty=2.0)
        self.assertAlmostEqual(low.cpi, high.cpi, places=12)

    def test_more_extracode_work_raises_cpi(self):
        low = model.estimate_cpi(
            model.InstructionMix(
                register=0.54, load=0.20, store=0.10,
                branch=0.15, extracode=0.01,
            ),
            extracode_latency=8.0,
        )
        high = model.estimate_cpi(
            model.InstructionMix(
                register=0.34, load=0.20, store=0.10,
                branch=0.15, extracode=0.21,
            ),
            extracode_latency=8.0,
        )
        self.assertGreater(high.cpi, low.cpi)

    def test_higher_extracode_latency_raises_cpi(self):
        mix = model.PRESETS["bemsh-io"]
        short = model.estimate_cpi(mix, extracode_latency=4.0)
        long = model.estimate_cpi(mix, extracode_latency=16.0)
        self.assertGreater(long.cpi, short.cpi)

    def test_load_use_penalty_raises_cpi(self):
        mix = model.PRESETS["dhrystone"]
        low = model.estimate_cpi(mix, load_use_penalty=0.0)
        high = model.estimate_cpi(mix, load_use_penalty=2.0)
        self.assertGreater(high.cpi, low.cpi)


class TestModelApi(unittest.TestCase):
    def test_deterministic(self):
        first = model.estimate_cpi(
            model.PRESETS["memory-heavy"],
            memory_ports=1, fetch_fifo_depth=4, branch_penalty=2.0,
        )
        second = model.estimate_cpi(
            model.PRESETS["memory-heavy"],
            memory_ports=1, fetch_fifo_depth=4, branch_penalty=2.0,
        )
        self.assertEqual(first.to_dict(), second.to_dict())

    def test_cycles_for(self):
        result = model.estimate_cpi(model.PRESETS["dhrystone"])
        self.assertAlmostEqual(
            result.cycles_for(1000), result.cpi * 1000.0, places=9)
        with self.assertRaises(ValueError):
            result.cycles_for(-1)

    def test_invalid_parameters_are_rejected(self):
        mix = model.PRESETS["dhrystone"]
        for kwargs in (
            {"memory_ports": 3},
            {"fetch_fifo_depth": -1},
            {"fetch_fifo_depth": 2.5},
            {"fetch_reuse": -0.1},
            {"fetch_reuse": 1.1},
            {"branch_penalty": -1.0},
            {"extracode_latency": 0.5},
            {"load_use_penalty": -1.0},
            {"measured_cpi": -4.2},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    model.estimate_cpi(mix, **kwargs)

    def test_matrix_is_complete_and_deterministic(self):
        rows = model.estimate_matrix(model.PRESETS)
        self.assertEqual(len(rows), 4 * 2 * 3 * 2)
        self.assertEqual(rows[0][0], "dhrystone")
        self.assertEqual(rows[-1][0], "bemsh-io")
        again = model.estimate_matrix(model.PRESETS)
        self.assertEqual(
            [(name, result.to_dict()) for name, result in rows],
            [(name, result.to_dict()) for name, result in again],
        )


class TestCommandLine(unittest.TestCase):
    def _run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-X", "utf8", str(TOOL), *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def test_single_evaluation_json(self):
        run = self._run(
            "--mix", "memory-heavy", "--ports", "2", "--fifo", "8",
            "--branch-penalty", "2", "--json",
        )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        payload = json.loads(run.stdout)
        self.assertEqual(payload["claim"],
                         "first-order planning estimate; not STA")
        self.assertEqual(len(payload["rows"]), 1)
        row = payload["rows"][0]
        self.assertEqual(row["mix_name"], "memory-heavy")
        self.assertEqual(row["memory_ports"], 2)
        self.assertEqual(row["fetch_fifo_depth"], 8.0)
        self.assertEqual(row["pipeline_stages"], 4)
        self.assertAlmostEqual(row["cpi"], 1.650, places=9)

    def test_matrix_json_counts_and_labels(self):
        run = self._run("--matrix", "--json")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertNotIn("NaN", run.stdout)
        self.assertNotIn("nan", run.stdout)
        payload = json.loads(run.stdout)
        self.assertIn("first-order", payload["claim"])
        rows = payload["rows"]
        self.assertEqual(len(rows), 48)
        self.assertEqual({row["memory_ports"] for row in rows}, {1, 2})
        self.assertEqual({row["fetch_fifo_depth"] for row in rows},
                         {2.0, 4.0, 8.0})
        self.assertEqual({row["branch_penalty"] for row in rows},
                         {1.0, 2.0})
        self.assertEqual({row["stage_profile"] for row in rows},
                         {"IF/ID/EX/MEM-WB"})
        for row in rows:
            self.assertTrue(math.isfinite(row["cpi"]))
            self.assertGreaterEqual(row["cpi"], 1.0)

    def test_matrix_text_mentions_four_stage(self):
        run = self._run("--matrix")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("4-stage IF/ID/EX/MEM-WB", run.stdout)
        self.assertIn("dhrystone", run.stdout)
        self.assertIn("bemsh-io", run.stdout)
        self.assertIn("model estimates, not synthesized fmax", run.stdout)


if __name__ == "__main__":
    unittest.main()
