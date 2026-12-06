"""Profile manifests describe only the existing build configurations."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import copy
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from tools import rtl_profiles
from tools.run_unittest_no_skip import result_exit_code


class ProfileValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = rtl_profiles.load_manifest()
        cls.by_name = {p["name"]: p for p in cls.manifest["profiles"]}

    def validate_modified(self, change):
        data = copy.deepcopy(self.manifest)
        change(data)
        with tempfile.TemporaryDirectory(prefix="besm6_profiles_") as tmp:
            path = Path(tmp) / "profiles.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            return rtl_profiles.load_manifest(path)

    def test_fixed_profiles_layers_and_actual_boundaries(self):
        self.assertEqual(set(self.by_name), {"core-test", "interactive-138k", "full-138k"})
        self.assertEqual(len(self.manifest["layers"]), 9)
        interactive = self.by_name["interactive-138k"]
        self.assertFalse(interactive["features"]["hosted_math"])
        self.assertEqual(interactive["features"]["keyboard"], "uart")
        self.assertTrue(interactive["features"]["paged_mmu_built"])
        self.assertFalse(interactive["features"]["paging_enabled_at_reset"])
        self.assertEqual(interactive["clock_hz"]["soc_nominal"], 8_333_333)
        full = self.by_name["full-138k"]
        self.assertTrue(full["features"]["hosted_math"])
        self.assertEqual(full["clock_hz"]["soc_nominal"], 25_000_000)
        self.assertIn("measurement", rtl_profiles.TARGETS[full["target"]]["scope"].lower())

    def test_feature_or_clock_mismatch_fails_closed(self):
        changes = (
            lambda d: d["profiles"][1]["features"].update(hosted_math=True),
            lambda d: d["profiles"][1]["features"].update(fpu=False),
            lambda d: d["profiles"][1]["features"].update(sd=False),
            lambda d: d["profiles"][1]["features"].update(keyboard="ps2"),
            lambda d: d["profiles"][1]["features"].update(paged_mmu_built=False),
            lambda d: d["profiles"][1]["clock_hz"].update(soc_nominal=20_000_000),
            lambda d: d["profiles"][2]["features"].update(hosted_math=1),
        )
        for change in changes:
            with self.subTest(change=change), self.assertRaises(rtl_profiles.ProfileError):
                self.validate_modified(change)

    def test_unknown_target_and_extra_features_are_rejected(self):
        for change in (
            lambda d: d["profiles"][0].update(target="invented"),
            lambda d: d["profiles"][0]["features"].update(unknown_flag=False),
            lambda d: d["profiles"].append(copy.deepcopy(d["profiles"][0])),
            lambda d: d["layers"].update(cpu="../../outside"),
            lambda d: d.update(schema_version=2),
        ):
            with self.subTest(change=change), self.assertRaises(rtl_profiles.ProfileError):
                self.validate_modified(change)

    def test_commands_are_fixed_and_require_timing_gate(self):
        core = rtl_profiles.command_for(self.by_name["core-test"])
        self.assertIn("tools/run_unittest_no_skip.py", core)
        self.assertIn("tests.test_besm6_core_pipe_lockstep", core)
        for name, expected in (("interactive-138k", "8m33_vga"), ("full-138k", "full")):
            with self.subTest(name=name):
                cmd = rtl_profiles.command_for(self.by_name[name])
                self.assertIn(expected, cmd)
                self.assertIn("-RequireTimingGate", cmd)

    def test_read_only_commands_never_start_a_build(self):
        with patch.object(rtl_profiles.subprocess, "run") as run:
            for argv in (["list"], ["validate"], ["show", "interactive-138k"]):
                with self.subTest(argv=argv), redirect_stdout(StringIO()):
                    self.assertEqual(rtl_profiles.main(argv), 0)
            run.assert_not_called()

    def test_bad_profile_does_not_start_a_build(self):
        with patch.object(rtl_profiles.subprocess, "run") as run, redirect_stderr(StringIO()):
            self.assertEqual(rtl_profiles.main(["run", "does-not-exist"]), 2)
            run.assert_not_called()

    def test_run_uses_the_fixed_argv_and_propagates_exit(self):
        with patch.object(rtl_profiles.subprocess, "run", return_value=SimpleNamespace(returncode=75)) as run:
            with redirect_stdout(StringIO()):
                self.assertEqual(rtl_profiles.main(["run", "interactive-138k"]), 75)
            self.assertEqual(run.call_args.args[0], rtl_profiles.command_for(self.by_name["interactive-138k"]))
            self.assertEqual(run.call_args.kwargs["cwd"], rtl_profiles.ROOT)
            self.assertNotIn("shell", run.call_args.kwargs)

    def test_recipe_drift_is_rejected(self):
        original = rtl_profiles._source
        recipe = rtl_profiles.TARGETS["tang138k-vga-8m33"]["recipe"]

        def changed(path):
            text = original(path)
            return text.replace("-D BESM6_NO_HOSTED_MATH=1", "") if path == recipe else text

        with patch.object(rtl_profiles, "_source", side_effect=changed):
            with self.assertRaisesRegex(rtl_profiles.ProfileError, "hosted math"):
                rtl_profiles.load_manifest()

    def test_board_clock_drift_is_rejected(self):
        original = rtl_profiles._source
        board = rtl_profiles.TARGETS["tang138k-vga-8m33"]["boundary"]

        def changed(path):
            text = original(path)
            return text.replace("SOC_CLK_DIV = 6", "SOC_CLK_DIV = 4") if path == board else text

        with patch.object(rtl_profiles, "_source", side_effect=changed):
            with self.assertRaisesRegex(rtl_profiles.ProfileError, "SOC_CLK_DIV"):
                rtl_profiles.load_manifest()

    def test_unrecognized_recipe_parameter_override_is_rejected(self):
        original = rtl_profiles._source
        recipe = rtl_profiles.TARGETS["tang138k-vga-8m33"]["recipe"]

        def changed(path):
            text = original(path)
            return text + "\nchparam -set CLK_HZ 20000000 a_top\n" if path == recipe else text

        with patch.object(rtl_profiles, "_source", side_effect=changed):
            with self.assertRaisesRegex(rtl_profiles.ProfileError, "overrides parameters"):
                rtl_profiles.load_manifest()

    def test_service_parameter_default_drift_is_rejected(self):
        original = rtl_profiles._source
        boundary = rtl_profiles.TARGETS["tang138k-vga-8m33"]["boundary"]

        def changed(path):
            text = original(path)
            return text.replace("ENABLE_MEDIA = 1'b1", "ENABLE_MEDIA = 1'b0") if path == boundary else text

        with patch.object(rtl_profiles, "_source", side_effect=changed):
            with self.assertRaisesRegex(rtl_profiles.ProfileError, "ENABLE_MEDIA"):
                rtl_profiles.load_manifest()


class NoSkipRunnerTests(unittest.TestCase):
    def test_skip_and_failure_are_not_success(self):
        class Success(unittest.TestCase):
            def runTest(self):
                pass

        class Skipped(unittest.TestCase):
            @unittest.skip("not available")
            def runTest(self):
                pass

        class Failure(unittest.TestCase):
            def runTest(self):
                self.fail("negative control")

        for test, expected in ((Success(), 0), (Skipped(), 3), (Failure(), 1)):
            with self.subTest(test=type(test).__name__):
                result = unittest.TextTestRunner(stream=StringIO()).run(unittest.TestSuite([test]))
                self.assertEqual(result_exit_code(result), expected)
        empty = unittest.TextTestRunner(stream=StringIO()).run(unittest.TestSuite())
        self.assertEqual(result_exit_code(empty), 2)


if __name__ == "__main__":
    unittest.main()
