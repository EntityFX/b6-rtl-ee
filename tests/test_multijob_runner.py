"""Fast tests for the Phase 0 sequential multi-job runner.

The tests use a tiny fake simulator, not Icarus, Verilator or the C# bridge.
They lock down the queue/timeout/summary contract:

* jobs run in the requested order, one child process at a time;
* a fresh work directory and separate stdout/stderr logs exist per job;
* retired/cycles/CPI are parsed from simulator output;
* a host timeout is reported as TIMEOUT and is never a PASS;
* a simulator failure is not a PASS, and the queue can continue or fail fast;
* --dry-run renders commands but executes nothing;
* directory and manifest inputs resolve relative paths correctly.
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
RUNNER = TOOLS / "run_jobs.py"

sys.path.insert(0, str(TOOLS))

import run_jobs  # noqa: E402


FAKE_SIMULATOR = '''\
import json
from pathlib import Path
import sys
import time

dub = Path(sys.argv[1])
workdir = Path(sys.argv[2])
name = dub.stem

print("RETIRE_OK instructions=12345")
print("cycles=54321")
print("OUTPUT_OK chars=9")
print(f"fake stdout for {name}")
print(f"fake stderr for {name}", file=sys.stderr)

if "evidence" in name:
    (workdir / "summary.json").write_text(json.dumps({
        "jobs": [{
            "status": "PASS",
            "retired": 222,
            "cycles": 888,
            "checks": {"state": True, "memory": True},
        }]
    }), encoding="utf-8")
if "marker" in name:
    (workdir / "executed").write_text("yes\\n", encoding="utf-8")
if "slow" in name:
    time.sleep(30)
if "fail" in name:
    print("MACHINE_TB FAIL fake simulator", file=sys.stderr)
    raise SystemExit(7)
raise SystemExit(0)
'''


class MultiJobRunnerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="besm6_multijob_")
        self.tmp = Path(self._tmp.name)
        self.simulator = self.tmp / "fake_sim.py"
        self.simulator.write_text(FAKE_SIMULATOR, encoding="utf-8")
        # A JSON token array avoids all Windows shlex/quoting ambiguity while
        # still exercising placeholder substitution.
        self.template = json.dumps([
            sys.executable, str(self.simulator), "{dub}", "{workdir}"])

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _job(self, name: str, directory: Path | None = None) -> Path:
        directory = directory or self.tmp
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{name}.dub"
        path.write_text(f"*NAME {name.upper()}\n", encoding="utf-8")
        return path

    def _run(self, *args: str, timeout: float = 60.0) -> subprocess.CompletedProcess[str]:
        command = [sys.executable, "-X", "utf8", str(RUNNER), *args]
        return subprocess.run(
            command, cwd=ROOT, capture_output=True, text=True,
            timeout=timeout, encoding="utf-8", errors="replace")

    def _results(self, out: Path) -> dict:
        return json.loads((out / "results.json").read_text(encoding="utf-8"))

    def test_sequential_order_counters_logs_and_markdown(self) -> None:
        first = self._job("first")
        second = self._job("second")
        out = self.tmp / "out"

        result = self._run(
            "--out", str(out),
            "--jobs", str(first), "--jobs", str(second),
            "--sim-command", self.template,
            "--timeout", "30")
        self.assertEqual(result.returncode, run_jobs.EXIT_PASS,
                         result.stdout + result.stderr)

        data = self._results(out)
        self.assertEqual(data["phase"], 0)
        self.assertEqual(data["mode"], "sequential")
        self.assertEqual(data["concurrency"], 1)
        self.assertFalse(data["isMultiprogramming"])
        self.assertEqual(data["counts"], {"PASS": 2})

        jobs = data["jobs"]
        self.assertEqual([job["name"] for job in jobs], ["first", "second"])
        for job in jobs:
            self.assertEqual(job["status"], "PASS")
            self.assertEqual(job["exitCode"], 0)
            self.assertEqual(job["retired"], 12345)
            self.assertEqual(job["cycles"], 54321)
            self.assertAlmostEqual(job["cpi"], 4.4, places=3)
            self.assertTrue(Path(job["workDir"]).is_dir())
            self.assertTrue(Path(job["stdoutLog"]).is_file())
            self.assertTrue(Path(job["stderrLog"]).is_file())

        first_log = Path(jobs[0]["stdoutLog"]).read_text(encoding="utf-8")
        second_log = Path(jobs[1]["stdoutLog"]).read_text(encoding="utf-8")
        self.assertIn("fake stdout for first", first_log)
        self.assertNotIn("fake stdout for second", first_log)
        self.assertIn("fake stdout for second", second_log)
        self.assertIn(
            "fake stderr for first",
            Path(jobs[0]["stderrLog"]).read_text(encoding="utf-8"))

        markdown = (out / "summary.md").read_text(encoding="utf-8")
        self.assertIn("Sequential batch execution, not multiprogramming", markdown)
        self.assertIn("| 1 | `", markdown)
        self.assertIn("first", markdown)
        self.assertIn("second", markdown)

    def test_simulator_summary_json_evidence_is_merged(self) -> None:
        evidence_job = self._job("evidence")
        out = self.tmp / "out-evidence"
        result = self._run(
            "--out", str(out),
            "--jobs", str(evidence_job),
            "--sim-command", self.template,
            "--timeout", "30")
        self.assertEqual(result.returncode, run_jobs.EXIT_PASS,
                         result.stdout + result.stderr)
        job = self._results(out)["jobs"][0]
        self.assertEqual(job["status"], "PASS")
        self.assertEqual(job["simStatus"], "PASS")
        self.assertEqual(job["retired"], 222)
        self.assertEqual(job["cycles"], 888)
        self.assertAlmostEqual(job["cpi"], 4.0, places=3)
        self.assertTrue(job["evidence"].endswith("summary.json"))

    def test_host_timeout_is_reported_and_killed(self) -> None:
        slow = self._job("slow")
        out = self.tmp / "out-timeout"

        started = time.monotonic()
        result = self._run(
            "--out", str(out),
            "--jobs", str(slow),
            "--sim-command", self.template,
            "--timeout", "0.3",
            timeout=20)
        elapsed = time.monotonic() - started
        self.assertEqual(result.returncode, run_jobs.EXIT_TIMEOUT,
                         result.stdout + result.stderr)
        self.assertLess(elapsed, 15.0)

        data = self._results(out)
        job = data["jobs"][0]
        self.assertEqual(job["status"], "TIMEOUT")
        self.assertTrue(job["timedOut"])
        self.assertEqual(data["counts"], {"TIMEOUT": 1})
        self.assertIn("TIMEOUT", (out / "summary.md").read_text(encoding="utf-8"))

    def test_failure_is_not_pass_and_queue_continues_or_fails_fast(self) -> None:
        failing = self._job("fail")
        passing = self._job("passing")
        out = self.tmp / "out-fail"

        result = self._run(
            "--out", str(out),
            "--jobs", str(failing), "--jobs", str(passing),
            "--sim-command", self.template,
            "--timeout", "30")
        self.assertEqual(result.returncode, run_jobs.EXIT_FAIL,
                         result.stdout + result.stderr)
        data = self._results(out)
        self.assertEqual([job["status"] for job in data["jobs"]],
                         ["FAIL", "PASS"])
        self.assertEqual(data["jobs"][0]["exitCode"], 7)
        self.assertIn("MACHINE_TB FAIL",
                      (out / "summary.md").read_text(encoding="utf-8"))

        out_fast = self.tmp / "out-fail-fast"
        result = self._run(
            "--out", str(out_fast),
            "--jobs", str(failing), "--jobs", str(passing),
            "--sim-command", self.template,
            "--timeout", "30", "--fail-fast")
        self.assertEqual(result.returncode, run_jobs.EXIT_FAIL,
                         result.stdout + result.stderr)
        fast = self._results(out_fast)
        self.assertEqual(len(fast["jobs"]), 1)
        self.assertEqual(fast["jobs"][0]["status"], "FAIL")

    def test_dry_run_renders_but_does_not_execute(self) -> None:
        marker = self._job("marker")
        out = self.tmp / "out-dry"

        result = self._run(
            "--out", str(out), "--dry-run",
            "--jobs", str(marker),
            "--sim-command", self.template,
            "--timeout", "30")
        self.assertEqual(result.returncode, run_jobs.EXIT_PASS,
                         result.stdout + result.stderr)

        data = self._results(out)
        job = data["jobs"][0]
        self.assertEqual(job["status"], "DRY_RUN")
        self.assertTrue(data["dryRun"])
        self.assertIn("fake_sim.py", " ".join(job["command"]))
        self.assertFalse((out / "jobs" / "001-marker" / "executed").exists())
        self.assertFalse((out / "jobs" / "001-marker").exists())

    def test_directory_and_manifest_discovery(self) -> None:
        nested = self.tmp / "jobs" / "nested"
        self._job("alpha", self.tmp / "jobs")
        self._job("beta", nested)
        out_dir = self.tmp / "out-dir"
        result = self._run(
            "--out", str(out_dir), "--dry-run",
            "--directory", str(self.tmp / "jobs"),
            "--sim-command", self.template)
        self.assertEqual(result.returncode, run_jobs.EXIT_PASS,
                         result.stdout + result.stderr)
        discovered = {
            job["name"] for job in self._results(out_dir)["jobs"]}
        self.assertEqual(discovered, {"alpha", "beta"})

        manifest = self.tmp / "manifest" / "jobs.json"
        manifest.parent.mkdir()
        self._job("one", manifest.parent)
        self._job("two", manifest.parent)
        manifest.write_text(json.dumps({
            "jobs": [
                {"dub": "one.dub", "name": "First"},
                "two.dub",
            ]
        }), encoding="utf-8")
        out_manifest = self.tmp / "out-manifest"
        result = self._run(
            "--out", str(out_manifest), "--dry-run",
            "--manifest", str(manifest),
            "--sim-command", self.template)
        self.assertEqual(result.returncode, run_jobs.EXIT_PASS,
                         result.stdout + result.stderr)
        jobs = self._results(out_manifest)["jobs"]
        self.assertEqual([job["name"] for job in jobs], ["First", "two"])
        self.assertEqual([Path(job["dub"]).name for job in jobs],
                         ["one.dub", "two.dub"])

    def test_external_job_requires_a_custom_template(self) -> None:
        external = self._job("external")  # temp dir is outside the repository
        out = self.tmp / "out-external"
        result = self._run(
            "--out", str(out), "--dry-run",
            "--jobs", str(external))
        self.assertEqual(result.returncode, run_jobs.EXIT_USAGE,
                         result.stdout + result.stderr)
        self.assertIn("default simulator command", result.stderr)
        self.assertFalse((out / "results.json").exists())

    def test_unknown_placeholder_is_a_usage_error(self) -> None:
        job = self._job("bad-template")
        out = self.tmp / "out-bad"
        result = self._run(
            "--out", str(out), "--dry-run",
            "--jobs", str(job),
            "--sim-command", "{python} {does_not_exist}")
        self.assertEqual(result.returncode, run_jobs.EXIT_USAGE,
                         result.stdout + result.stderr)
        self.assertIn("unknown placeholder", result.stderr)
        self.assertFalse((out / "results.json").exists())


if __name__ == "__main__":
    unittest.main()
