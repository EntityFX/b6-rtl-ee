"""Offline contract tests for the ``tools/dub_regression.py`` fast path.

These never run the C# bridge, Icarus or Verilator.  They lock down the
content-addressed reference cache, the bounded-trace decision function and the
parallelism argument bounds.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import dub_regression  # noqa: E402


class CsharpCacheKeyTests(unittest.TestCase):
    def key(self, job: Path, limit: int = 20_000_000,
            reference: str = "ref", tapes: str = "tapes") -> str:
        return dub_regression.csharp_reference_key(
            job, limit, reference, tapes)

    def test_key_is_stable_for_identical_inputs(self):
        job = ROOT / "examples" / "assem.dub"
        self.assertEqual(self.key(job), self.key(job))

    def test_key_changes_with_instruction_limit(self):
        job = ROOT / "examples" / "assem.dub"
        self.assertNotEqual(self.key(job, 20_000_000),
                            self.key(job, 20_000_001))

    def test_key_changes_with_reference_or_tapes(self):
        job = ROOT / "examples" / "assem.dub"
        self.assertNotEqual(self.key(job, reference="ref-a"),
                            self.key(job, reference="ref-b"))
        self.assertNotEqual(self.key(job, tapes="tapes-a"),
                            self.key(job, tapes="tapes-b"))

    def test_key_changes_with_job_content(self):
        with tempfile.TemporaryDirectory() as temp:
            job = Path(temp) / "job.dub"
            job.write_text("*name A\n", encoding="utf-8")
            first = self.key(job)
            job.write_text("*name B\n", encoding="utf-8")
            self.assertNotEqual(first, self.key(job))


class CsharpCacheStoreTests(unittest.TestCase):
    def test_store_and_load_restores_fixture_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cache = dub_regression.CsharpCache(root / "cache")
            source = root / "source"
            source.mkdir()
            (source / "fixture.json").write_text(
                json.dumps({"schema": "fixture"}), encoding="utf-8")
            (source / "reference.json").write_text(
                json.dumps({"output": "ok"}), encoding="utf-8")
            (source / "reference-memory.bin").write_bytes(b"\x00" * 6)
            cache.store("key", source, {"dub": "examples/assem.dub"})

            destination = root / "destination"
            self.assertTrue(cache.load("key", destination))
            self.assertEqual(
                json.loads((destination / "reference.json").read_text(
                    encoding="utf-8"))["output"], "ok")
            self.assertTrue((destination / "cache-meta.json").is_file())
            # A second load must not reuse an existing destination.
            self.assertFalse(cache.load("key", destination))

    def test_incomplete_entry_is_not_loaded(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cache = dub_regression.CsharpCache(root / "cache")
            entry = root / "cache" / "broken"
            entry.mkdir(parents=True)
            (entry / "fixture.json").write_text("{}", encoding="utf-8")
            (entry / "cache-meta.json").write_text(
                json.dumps({"schema": dub_regression.CSHARP_CACHE_SCHEMA,
                            "complete": False}), encoding="utf-8")
            self.assertFalse(cache.load("broken", root / "destination"))

    def test_missing_reference_memory_is_not_stored(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cache = dub_regression.CsharpCache(root / "cache")
            source = root / "source"
            source.mkdir()
            (source / "fixture.json").write_text("{}", encoding="utf-8")
            (source / "reference.json").write_text("{}", encoding="utf-8")
            cache.store("key", source, {})
            self.assertFalse((root / "cache" / "key").exists())


class RunCommandTests(unittest.TestCase):
    def test_captures_output_log_and_peak_rss(self):
        with tempfile.TemporaryDirectory() as temp:
            log = Path(temp) / "command.log"
            result = dub_regression.run_command(
                [sys.executable, "-c", "print('hello from child')"],
                cwd=ROOT, timeout=30, log_path=log)
            self.assertEqual(result.returncode, 0)
            self.assertIn("hello from child", result.stdout)
            self.assertTrue(log.is_file())
            self.assertIn("[exit 0", log.read_text(encoding="utf-8"))
            if dub_regression.psutil is not None:
                self.assertIsNotNone(result.peak_rss_mb)


class BoundedTraceTests(unittest.TestCase):
    def test_no_retired_count_skips_without_running(self):
        result = dub_regression.run_bounded_trace(
            job_dir=Path("."), rtl_dir=Path("."), cpu={"k": 0},
            media_plusargs=[], config={"maxc": 1, "sim_timeout": 1,
                                       "trace_window": 10,
                                       "trace_max_lines": 5},
            hybrid_exe=Path("missing.exe"), vvp=None, vvp_path=None,
            retired=None)
        self.assertEqual(result, {"skipped": "no retired count"})


class ParallelismArgumentTests(unittest.TestCase):
    def test_jobs_zero_is_rejected(self):
        with self.assertRaises(SystemExit):
            dub_regression.parse_args(
                ["--list", "--jobs", "0"])

    def test_jobs_above_bound_is_rejected(self):
        with self.assertRaises(SystemExit):
            dub_regression.parse_args(
                ["--list", "--jobs", "17"])

    def test_jobs_two_is_accepted(self):
        args = dub_regression.parse_args(["--list", "--jobs", "2"])
        self.assertEqual(args.jobs, 2)


if __name__ == "__main__":
    unittest.main()
