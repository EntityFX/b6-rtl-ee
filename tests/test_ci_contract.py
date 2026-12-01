"""Static and behavioural contract tests for ``tools/ci_run.py`` and CI YAML.

These tests are deliberately fast and self-contained: they never run the full
unittest discovery, Icarus, the C# bridge or any ``.dub`` job.  They lock down
the properties that make the CI useful:

* fast mode has compile checks plus a small unit subset;
* full mode uses ``unittest discover`` and declares report/fixture prerequisites;
* skipped tests and host timeouts are not PASS;
* an existing output directory is refused rather than overwritten;
* the workflow defaults to fast mode, has a manual full mode, uses PowerShell
  and uploads artifacts even after a failed step.
"""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import ci_run  # noqa: E402


class CiRunnerContractTests(unittest.TestCase):
    def test_fast_mode_compiles_python_and_runs_a_unit_subset(self):
        compile_cmd = ci_run.compile_command()
        self.assertIn("-m", compile_cmd)
        self.assertIn("compileall", compile_cmd)
        self.assertIn("tests", compile_cmd)
        self.assertIn("tools", compile_cmd)

        fast_cmd = ci_run.unittest_command("fast")
        self.assertIn("unittest", fast_cmd)
        self.assertNotIn("discover", fast_cmd)
        for module in ci_run.FAST_TESTS:
            self.assertIn(module, fast_cmd)
        # The contract test itself must stay in the fast subset.
        self.assertIn("tests.test_ci_contract", ci_run.FAST_TESTS)

    def test_full_mode_uses_discover_only_behind_prerequisites(self):
        full_cmd = ci_run.unittest_command("full")
        self.assertIn("unittest", full_cmd)
        self.assertIn("discover", full_cmd)
        self.assertIn("-s", full_cmd)
        self.assertIn("tests", full_cmd)

        with tempfile.TemporaryDirectory(prefix="besm6_ci_contract_") as tmp:
            missing = ci_run.missing_prerequisites("full", Path(tmp))
        joined = "\n".join(missing).replace("\\", "/")
        for expected in (
            "csharp-dhrystone-reference-200-20261129",
            "csharp-dhrystone-reference-500-trace.jsonl",
            "rtl-dhrystone-num1-debug2-20261130/full.chr",
            "csharp-dhrystone-num1-full-20261130/reference.json",
        ):
            self.assertIn(expected, joined)
        # Fast mode does not depend on reports/ at all.
        self.assertEqual(ci_run.missing_prerequisites("fast", Path(tmp)), [])

    def test_skipped_tests_are_never_pass(self):
        output = (
            "test_one (some.Case.test_one) ... skipped 'fixture missing'\n"
            "Ran 1 test in 0.001s\n\n"
            "OK (skipped=1)\n"
        )
        summary = ci_run.classify_unittest_output(output, returncode=0)
        self.assertEqual(summary.status, ci_run.STATUS_SKIPPED)
        self.assertEqual(summary.exit_code, ci_run.EXIT_SKIPPED)
        self.assertNotEqual(summary.exit_code, ci_run.EXIT_PASS)
        self.assertEqual(summary.skipped, 1)

    def test_timeout_is_never_pass(self):
        summary = ci_run.classify_unittest_output("", returncode=0,
                                                  timed_out=True)
        self.assertEqual(summary.status, ci_run.STATUS_TIMEOUT)
        self.assertEqual(summary.exit_code, ci_run.EXIT_TIMEOUT)
        self.assertNotEqual(summary.exit_code, ci_run.EXIT_PASS)

    def test_unittest_failure_and_success_are_classified(self):
        ok = ci_run.classify_unittest_output(
            "Ran 2 tests in 0.001s\n\nOK\n", returncode=0)
        self.assertEqual(ok.status, ci_run.STATUS_PASS)
        self.assertEqual(ok.exit_code, ci_run.EXIT_PASS)
        failed = ci_run.classify_unittest_output(
            "Ran 2 tests in 0.001s\n\nFAILED (failures=1)\n", returncode=1)
        self.assertEqual(failed.status, ci_run.STATUS_FAIL)
        self.assertEqual(failed.exit_code, ci_run.EXIT_FAIL)

    def test_failure_dominates_skip_and_timeout_dominates_failure(self):
        def step(name: str, status: str, code: int) -> ci_run.StepResult:
            return ci_run.StepResult(
                name=name, command=[name], returncode=None, status=status,
                exit_code=code, duration_seconds=0.0, log=name)

        passed = step("pass", ci_run.STATUS_PASS, ci_run.EXIT_PASS)
        skipped = step("skip", ci_run.STATUS_SKIPPED, ci_run.EXIT_SKIPPED)
        failed = step("fail", ci_run.STATUS_FAIL, ci_run.EXIT_FAIL)
        timed_out = step("timeout", ci_run.STATUS_TIMEOUT, ci_run.EXIT_TIMEOUT)

        self.assertEqual(ci_run.overall_status([passed, skipped]),
                         (ci_run.STATUS_SKIPPED, ci_run.EXIT_SKIPPED))
        self.assertEqual(ci_run.overall_status([passed, skipped, failed]),
                         (ci_run.STATUS_FAIL, ci_run.EXIT_FAIL))
        self.assertEqual(ci_run.overall_status([failed, timed_out]),
                         (ci_run.STATUS_TIMEOUT, ci_run.EXIT_TIMEOUT))

    def test_existing_output_directory_is_refused_not_overwritten(self):
        with tempfile.TemporaryDirectory(prefix="besm6_ci_contract_") as tmp:
            existing = Path(tmp) / "run"
            existing.mkdir()
            sentinel = existing / "keep.txt"
            sentinel.write_text("must survive\n", encoding="utf-8")
            with self.assertRaises(ci_run.OutputDirectoryError):
                ci_run.prepare_output_dir(existing)
            self.assertEqual(sentinel.read_text(encoding="utf-8"),
                             "must survive\n")

            fresh = Path(tmp) / "new" / "nested"
            created = ci_run.prepare_output_dir(fresh)
            self.assertTrue(created.is_dir())

    def test_runner_declares_no_skip_and_no_timeout_pass(self):
        source = (ROOT / "tools" / "ci_run.py").read_text(encoding="utf-8")
        self.assertIn('"skipsArePass": False', source)
        self.assertIn('"timeoutsArePass": False', source)
        self.assertIn("refusing to reuse existing output directory", source)
        self.assertIn("manifest.json", source)
        self.assertIn("summary.txt", source)
        self.assertIn("classify_unittest_output", source)
        # All non-PASS exit codes are distinct and nonzero.
        for code in (ci_run.EXIT_FAIL, ci_run.EXIT_PREREQUISITE,
                     ci_run.EXIT_SKIPPED, ci_run.EXIT_TIMEOUT):
            self.assertNotEqual(code, ci_run.EXIT_PASS)
        self.assertEqual(
            len({ci_run.EXIT_FAIL, ci_run.EXIT_PREREQUISITE,
                 ci_run.EXIT_SKIPPED, ci_run.EXIT_TIMEOUT}), 4)

    def test_workflow_contract(self):
        workflow_path = ROOT / ".github" / "workflows" / "ci.yml"
        workflow = workflow_path.read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch", workflow)
        self.assertIn("default: fast", workflow)
        self.assertIn("inputs.mode == 'fast'", workflow)
        self.assertIn("inputs.mode == 'full'", workflow)
        self.assertIn("tools/ci_run.py --mode fast", workflow)
        self.assertIn("tools/ci_run.py --mode full", workflow)
        self.assertIn("--out-dir", workflow)
        self.assertIn("shell: pwsh", workflow)
        self.assertIn("actions/upload-artifact@v4", workflow)
        self.assertIn("if: ${{ always() }}", workflow)
        self.assertIn("actions/setup-python@v5", workflow)
        self.assertIn("--media", workflow)
        self.assertIn("--monsys-smoke", workflow)
        self.assertIn("--assem-smoke", workflow)
        # Step failure must stop the job; artifact upload is the only always().
        self.assertNotIn("continue-on-error", workflow)
        # No machine/user-specific absolute paths in the checked-in workflow.
        self.assertNotIn("C:\\Users", workflow)
        self.assertNotIn("C:/Users", workflow)
        self.assertNotIn("/home/", workflow)

    def test_optional_smokes_use_a_new_child_output_directory(self):
        with tempfile.TemporaryDirectory(prefix="besm6_ci_contract_") as tmp:
            out_dir = Path(tmp) / "run"
            monsys = ci_run.monsys_command(out_dir, None, count=10,
                                           max_cycles=100)
            assem = ci_run.assem_command(out_dir, None, count=10,
                                         max_cycles=100)
        self.assertIn(str(out_dir / "smoke" / "monsys"), monsys)
        self.assertIn(str(out_dir / "smoke" / "assem"), assem)
        self.assertIn("examples/assem.dub", assem)
        self.assertIn("--allow-stop", assem)
        # The runner refuses reused directories; smokes therefore get new ones.
        self.assertIn("--output", monsys)
        self.assertIn("--output", assem)


if __name__ == "__main__":
    unittest.main()
