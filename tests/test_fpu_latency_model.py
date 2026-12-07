"""Unit tests for the first-order FPU latency/throughput/CPI model.

These tests exercise the model only.  They do not compile RTL, do not run a
simulator and make no timing/fmax claim.  The latency numbers in the model are
explicit structural planning guesses, not STA results.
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
TOOL = TOOLS / "fpu_latency_model.py"
sys.path.insert(0, str(TOOLS))

import fpu_latency_model as model  # noqa: E402


class TestInstructionMix(unittest.TestCase):
    def test_presets_are_valid_and_sum_to_one(self):
        for name, mix in model.PRESETS.items():
            with self.subTest(mix=name):
                norm = mix.normalized()
                self.assertAlmostEqual(norm.total, 1.0, places=9)
                self.assertGreaterEqual(norm.fp_fraction, 0.0)
                self.assertLessEqual(norm.fp_fraction, 1.0)
                for field in model.ALL_FRACTIONS:
                    self.assertGreaterEqual(getattr(norm, field), 0.0)

    def test_preset_fpu_fractions(self):
        self.assertAlmostEqual(
            model.PRESETS["dhrystone"].normalized().fp_fraction,
            0.005, places=12)
        self.assertAlmostEqual(
            model.PRESETS["bemsh-like"].normalized().fp_fraction,
            0.05, places=12)
        self.assertAlmostEqual(
            model.PRESETS["fpu-heavy"].normalized().fp_fraction,
            0.55, places=12)

    def test_residual_is_treated_as_integer_work(self):
        mix = model.InstructionMix(load=0.20, store=0.10).normalized()
        self.assertAlmostEqual(mix.integer, 0.70, places=9)
        self.assertAlmostEqual(mix.total, 1.0, places=9)

    def test_fraction_sum_above_one_is_rejected(self):
        mix = model.InstructionMix(integer=0.80, load=0.20, fp_add=0.10)
        with self.assertRaises(ValueError):
            mix.normalized()

    def test_negative_or_nonfinite_fraction_is_rejected(self):
        for bad in (
            model.InstructionMix(load=-0.01),
            model.InstructionMix(fp_div=float("nan")),
            model.InstructionMix(fp_mul=float("inf")),
        ):
            with self.assertRaises(ValueError):
                bad.normalized()

    def test_unknown_fp_class_is_rejected(self):
        mix = model.PRESETS["fpu-heavy"].normalized()
        with self.assertRaises(ValueError):
            mix.fp_fraction_of("fp_sqrt")


class TestOpcodeMapping(unittest.TestCase):
    def test_all_twenty_decoder_fpu_opcodes_are_mapped(self):
        expected = {
            "FPU_ADD", "FPU_SUB", "FPU_REVSUB", "FPU_AMX",
            "FPU_MUL", "FPU_DIV",
            "FPU_EXP_MEM_ADD", "FPU_EXP_MEM_SUB",
            "FPU_EXP_IMM_ADD", "FPU_EXP_IMM_SUB",
            "FPU_CHSIGN", "FPU_SHIFT_MEM", "FPU_SHIFT_IMM",
            "FPU_PACK", "FPU_UNPACK", "FPU_CYCLIC", "FPU_COUNT",
            "FPU_ANX", "FPU_YTA", "FPU_RTE",
        }
        self.assertEqual(set(model.BESM6_FPU_OP_CLASS), expected)
        self.assertEqual(len(model.BESM6_FPU_OP_CLASS), 20)
        for opcode, fp_class in model.BESM6_FPU_OP_CLASS.items():
            with self.subTest(opcode=opcode):
                self.assertIn(fp_class, model.FPU_CLASSES)

    def test_add_group_has_four_opcodes_and_div_is_alone(self):
        classes = list(model.BESM6_FPU_OP_CLASS.values())
        self.assertEqual(classes.count("fp_add"), 4)
        self.assertEqual(classes.count("fp_div"), 1)
        self.assertEqual(classes.count("fp_mul"), 1)


class TestOptionTables(unittest.TestCase):
    def test_every_option_covers_every_class(self):
        for name, option in model.OPTIONS.items():
            with self.subTest(option=name):
                self.assertEqual(set(option.latency), set(model.FPU_CLASSES))
                self.assertEqual(set(option.interval), set(model.FPU_CLASSES))

    def test_interval_never_exceeds_latency(self):
        for name, option in model.OPTIONS.items():
            for cls in model.FPU_CLASSES:
                with self.subTest(option=name, cls=cls):
                    self.assertGreaterEqual(option.latency[cls], 1.0)
                    self.assertGreaterEqual(option.interval[cls], 1.0)
                    self.assertLessEqual(
                        option.interval[cls], option.latency[cls])

    def test_combinational_option_is_issue_every_cycle(self):
        option = model.OPTIONS["comb"]
        for cls in model.FPU_CLASSES:
            with self.subTest(cls=cls):
                self.assertEqual(option.interval[cls], 1.0)
                self.assertEqual(option.latency[cls], 2.0)

    def test_retimed_mul_has_its_own_product_stage(self):
        # The implemented besm6_fpu_unit split: operand magnitudes, partial
        # products, fpu_multiply prologue, fpu_norm.  MUL is one cycle longer
        # than the other fast ops; the FPU unit TB pins the same contract.
        option = model.OPTIONS["retimed"]
        self.assertEqual(option.latency["fp_mul"], 3.0)
        self.assertEqual(option.interval["fp_mul"], 1.0)
        for cls in ("fp_add", "fp_exp", "fp_misc"):
            with self.subTest(cls=cls):
                self.assertEqual(option.latency[cls], 2.0)
                self.assertEqual(option.interval[cls], 1.0)

    def test_multicycle_option_is_fully_serialised(self):
        option = model.OPTIONS["mc"]
        for cls in model.FPU_CLASSES:
            with self.subTest(cls=cls):
                self.assertEqual(option.interval[cls], option.latency[cls])

    def test_pipelined_fast_path_is_issue_every_cycle(self):
        for name in ("pipe2", "pipe3"):
            option = model.OPTIONS[name]
            for cls in ("fp_add", "fp_mul", "fp_exp", "fp_misc"):
                with self.subTest(option=name, cls=cls):
                    self.assertEqual(option.interval[cls], 1.0)
                    self.assertGreater(option.latency[cls], 1.0)

    def test_slow_divider_is_not_issue_every_cycle(self):
        for name in ("retimed", "pipe2", "pipe3"):
            with self.subTest(option=name):
                self.assertGreater(
                    model.OPTIONS[name].latency["fp_div"], 1.0)
                self.assertGreater(
                    model.OPTIONS[name].interval["fp_div"], 1.0)

    def test_latency_table_shape(self):
        rows = model.latency_table("pipe2")
        self.assertEqual(len(rows), len(model.FPU_CLASSES))
        self.assertEqual(rows[0]["class"], "fp_add")
        for row in rows:
            self.assertAlmostEqual(
                row["ops_per_cycle"], 1.0 / row["interval"], places=12)

    def test_unknown_option_is_rejected(self):
        with self.assertRaises(ValueError):
            model.estimate(model.PRESETS["dhrystone"], "magic")

    def test_interval_above_latency_is_rejected(self):
        bad = model.FpuOption(
            name="bad",
            title="bad",
            latency={cls: 2.0 for cls in model.FPU_CLASSES},
            interval={cls: 3.0 for cls in model.FPU_CLASSES},
            area_index=1.0,
            ff_delta=0,
            fmax_note="",
            verification_note="",
        )
        with self.assertRaises(ValueError):
            model.estimate(model.PRESETS["dhrystone"], bad)


class TestModelBounds(unittest.TestCase):
    def test_all_integer_mix_has_no_fpu_stall(self):
        mix = model.InstructionMix(integer=1.0)
        for name in model.OPTIONS:
            with self.subTest(option=name):
                result = model.estimate(mix, name)
                self.assertEqual(result.fp_fraction, 0.0)
                self.assertAlmostEqual(result.fpu_stall, 0.0, places=12)
                self.assertAlmostEqual(result.cpi, 1.0, places=12)

    def test_known_dhrystone_like_cases(self):
        expected = {
            "comb": 1.45125,
            "mc": 1.482,
            "retimed": 1.46625,
            "pipe2": 1.464,
            "pipe3": 1.462,
        }
        for name, value in expected.items():
            with self.subTest(option=name):
                result = model.estimate(
                    model.PRESETS["dhrystone"], name)
                self.assertAlmostEqual(result.cpi, value, places=9)
                self.assertAlmostEqual(result.base_cpi, 1.45, places=9)

    def test_known_bemsh_like_cases(self):
        expected = {
            "comb": 2.6925,
            "mc": 3.000,
            "retimed": 2.8425,
            "pipe2": 2.820,
            "pipe3": 2.800,
        }
        for name, value in expected.items():
            with self.subTest(option=name):
                result = model.estimate(
                    model.PRESETS["bemsh-like"], name)
                self.assertAlmostEqual(result.cpi, value, places=9)
                self.assertAlmostEqual(result.base_cpi, 2.68, places=9)

    def test_known_fpu_heavy_cases(self):
        expected = {
            "comb": 1.3575,
            "mc": 4.520,
            "retimed": 2.8025,
            "pipe2": 2.600,
            "pipe3": 2.435,
        }
        for name, value in expected.items():
            with self.subTest(option=name):
                result = model.estimate(
                    model.PRESETS["fpu-heavy"], name)
                self.assertAlmostEqual(result.cpi, value, places=9)
                self.assertAlmostEqual(result.base_cpi, 1.22, places=9)

    def test_pipelined_beats_multicycle_on_fpu_heavy(self):
        heavy = model.PRESETS["fpu-heavy"]
        results = {
            name: model.estimate(heavy, name).cpi
            for name in model.OPTIONS
        }
        self.assertLess(results["pipe3"], results["pipe2"])
        self.assertLess(results["pipe2"], results["retimed"])
        self.assertLess(results["retimed"], results["mc"])
        self.assertLess(results["comb"], results["pipe3"])

    def test_all_presets_respect_the_same_ordering(self):
        for mix_name, mix in model.PRESETS.items():
            with self.subTest(mix=mix_name):
                comb = model.estimate(mix, "comb").cpi
                pipe3 = model.estimate(mix, "pipe3").cpi
                pipe2 = model.estimate(mix, "pipe2").cpi
                retimed = model.estimate(mix, "retimed").cpi
                mc = model.estimate(mix, "mc").cpi
                self.assertLessEqual(comb, pipe3 + 1e-12)
                self.assertLessEqual(pipe3, pipe2 + 1e-12)
                self.assertLessEqual(pipe2, retimed + 1e-12)
                self.assertLessEqual(retimed, mc + 1e-12)

    def test_more_fpu_fraction_raises_stall(self):
        low = model.estimate(
            model.InstructionMix(integer=0.90, fp_add=0.10), "mc")
        high = model.estimate(
            model.InstructionMix(integer=0.40, fp_add=0.60), "mc")
        self.assertGreater(high.fpu_stall, low.fpu_stall)
        self.assertGreater(high.cpi, low.cpi)

    def test_more_divide_work_raises_retimed_stall(self):
        low = model.estimate(
            model.InstructionMix(integer=0.90, fp_div=0.10), "retimed")
        high = model.estimate(
            model.InstructionMix(integer=0.90, fp_add=0.10), "retimed")
        self.assertGreater(low.fpu_stall, high.fpu_stall)

    def test_dependency_rate_zero_removes_comb_fpu_hazard(self):
        heavy = model.PRESETS["fpu-heavy"]
        no_dep = model.estimate(heavy, "comb", dependency_rate=0.0)
        self.assertAlmostEqual(no_dep.fpu_stall, 0.0, places=12)
        self.assertAlmostEqual(no_dep.cpi, no_dep.base_cpi, places=12)

    def test_dependency_rate_raises_pipelined_cpi(self):
        heavy = model.PRESETS["fpu-heavy"]
        low = model.estimate(heavy, "pipe2", dependency_rate=0.0)
        high = model.estimate(heavy, "pipe2", dependency_rate=1.0)
        self.assertGreater(high.fpu_stall, low.fpu_stall)
        self.assertGreater(high.cpi, low.cpi)

    def test_serialised_option_is_insensitive_to_dependency_rate(self):
        heavy = model.PRESETS["fpu-heavy"]
        low = model.estimate(heavy, "mc", dependency_rate=0.0)
        high = model.estimate(heavy, "mc", dependency_rate=1.0)
        self.assertAlmostEqual(low.fpu_stall, high.fpu_stall, places=12)
        self.assertAlmostEqual(low.cpi, high.cpi, places=12)

    def test_no_negative_or_nan_over_grid(self):
        for mix in model.PRESETS.values():
            for option in model.OPTIONS:
                for dep in (0.0, 0.25, 1.0):
                    for ports in (1, 2):
                        result = model.estimate(
                            mix, option, dependency_rate=dep,
                            memory_ports=ports)
                        self.assertTrue(math.isfinite(result.cpi))
                        self.assertGreaterEqual(result.cpi, 1.0)
                        self.assertGreaterEqual(result.fpu_stall, 0.0)
                        self.assertTrue(math.isfinite(result.fpu_stall))
                        self.assertAlmostEqual(
                            result.cpi,
                            result.base_cpi + result.fpu_stall,
                            places=12)

    def test_per_class_breakdown_sums_to_stall(self):
        for mix in model.PRESETS.values():
            for option in model.OPTIONS:
                result = model.estimate(mix, option)
                self.assertAlmostEqual(
                    sum(result.fpu_cycles_by_class.values()),
                    result.fpu_stall, places=12)


class TestBaseCpi(unittest.TestCase):
    def test_single_port_formula(self):
        mix = model.InstructionMix(
            integer=0.50, load=0.20, store=0.10,
            branch=0.10, extracode=0.10).normalized()
        breakdown = model.base_cpi(mix, memory_ports=1, fetch_fifo_depth=4)
        fetch = 0.5
        data = 0.30
        self.assertAlmostEqual(
            breakdown["port_floor"], max(1.0, data + fetch), places=12)
        self.assertAlmostEqual(
            breakdown["fetch_collision_stall"],
            data * fetch / 5.0, places=12)
        self.assertAlmostEqual(breakdown["load_use_stall"], 0.20, places=12)
        self.assertAlmostEqual(breakdown["branch_stall"], 0.10, places=12)
        self.assertAlmostEqual(breakdown["extracode_stall"], 0.70, places=12)

    def test_fpu_fraction_does_not_change_base_cpi(self):
        without = model.InstructionMix(integer=0.40, load=0.10)
        with_fpu = model.InstructionMix(
            integer=0.40, load=0.10, fp_add=0.20, fp_div=0.20, fp_pack=0.10)
        a = model.estimate(without, "comb")
        b = model.estimate(with_fpu, "comb")
        self.assertAlmostEqual(a.base_cpi, b.base_cpi, places=12)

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
            {"dependency_rate": -0.1},
            {"dependency_rate": 1.1},
            {"dependency_rate": float("nan")},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    model.estimate(mix, "comb", **kwargs)


class TestModelApi(unittest.TestCase):
    def test_deterministic(self):
        first = model.estimate(model.PRESETS["fpu-heavy"], "pipe2")
        second = model.estimate(model.PRESETS["fpu-heavy"], "pipe2")
        self.assertEqual(first.to_dict(), second.to_dict())

    def test_cycles_for(self):
        result = model.estimate(model.PRESETS["bemsh-like"], "comb")
        self.assertAlmostEqual(
            result.cycles_for(1000), result.cpi * 1000.0, places=9)
        with self.assertRaises(ValueError):
            result.cycles_for(-1)

    def test_matrix_is_complete_and_deterministic(self):
        rows = model.estimate_matrix()
        self.assertEqual(len(rows), len(model.PRESETS) * len(model.OPTIONS))
        self.assertEqual(rows[0][0], "dhrystone")
        self.assertEqual(rows[0][1].option, "comb")
        self.assertEqual(rows[-1][0], "fpu-heavy")
        self.assertEqual(rows[1][1].option, "mc")
        again = model.estimate_matrix()
        self.assertEqual(
            [(name, result.to_dict()) for name, result in rows],
            [(name, result.to_dict()) for name, result in again],
        )

    def test_matrix_can_select_one_mix_and_option(self):
        rows = model.estimate_matrix(
            {"fpu-heavy": model.PRESETS["fpu-heavy"]}, ("pipe3",))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1].option, "pipe3")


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
            "--mix", "fpu-heavy", "--option", "pipe2",
            "--dependency-rate", "0.25", "--json")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        payload = json.loads(run.stdout)
        self.assertIn("not STA", payload["claim"])
        self.assertEqual(len(payload["rows"]), 1)
        row = payload["rows"][0]
        self.assertEqual(row["mix_name"], "fpu-heavy")
        self.assertEqual(row["option"], "pipe2")
        self.assertAlmostEqual(row["cpi"], 2.600, places=9)
        self.assertAlmostEqual(row["fpu_stall"], 1.380, places=9)
        self.assertAlmostEqual(row["fp_fraction"], 0.55, places=12)

    def test_matrix_json_counts_and_labels(self):
        run = self._run("--matrix", "--json")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertNotIn("NaN", run.stdout)
        self.assertNotIn("nan", run.stdout)
        payload = json.loads(run.stdout)
        self.assertEqual(payload["model"], "fpu_latency_model")
        self.assertIn("not STA", payload["claim"])
        self.assertEqual(set(payload["options"]), set(model.OPTIONS))
        rows = payload["rows"]
        self.assertEqual(len(rows), 15)
        self.assertEqual({row["mix_name"] for row in rows},
                         set(model.PRESETS))
        self.assertEqual({row["option"] for row in rows}, set(model.OPTIONS))
        for row in rows:
            self.assertTrue(math.isfinite(row["cpi"]))
            self.assertGreaterEqual(row["cpi"], 1.0)
            self.assertGreaterEqual(row["fpu_stall"], 0.0)

    def test_matrix_text_mentions_four_stage_and_fpu(self):
        run = self._run("--matrix")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("4-stage IF/ID/EX/MEM-WB", run.stdout)
        self.assertIn("dhrystone", run.stdout)
        self.assertIn("bemsh-like", run.stdout)
        self.assertIn("fpu-heavy", run.stdout)
        self.assertIn("not STA", run.stdout)

    def test_op_table(self):
        run = self._run("--op-table", "pipe3")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("pipe3:", run.stdout)
        for cls in model.FPU_CLASSES:
            self.assertIn(cls, run.stdout)
        self.assertIn("area_index=", run.stdout)
        self.assertIn("ff_delta=", run.stdout)


if __name__ == "__main__":
    unittest.main()
