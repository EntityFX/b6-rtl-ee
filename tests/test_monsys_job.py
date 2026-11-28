"""MONSYS job staging: independent C# fixture and fail-closed inputs."""
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(os.environ.get("BESM6_FIXTURES_ROOT", ROOT / "reports")) / "csharp-fortran"


def require_fixture():
    if not FIXTURE.exists() and "BESM6_FIXTURES_ROOT" not in os.environ:
        raise unittest.SkipTest("C# fixture not installed; see docs/monsys-bootstrap.md")
    return FIXTURE
sys.path.insert(0, str(ROOT / "harness"))
import monsys_job as job  # noqa: E402
sys.path.insert(0, str(ROOT / "tools"))
from boot_probe import load_fixture  # noqa: E402
from monsys_job_probe import prepare, run  # noqa: E402


class MonsysJobTests(unittest.TestCase):
    def test_csharp_fortran_drum_matches_all_words(self):
        root = require_fixture()
        fixture = json.loads((root / "fixture.json").read_text(encoding="utf-8"))
        source = (root / "input.dub").read_bytes()
        self.assertEqual(hashlib.sha256(source).hexdigest(),
                         fixture["source"]["jobSha256"])
        media = next(m for m in fixture["media"]
                     if m["kind"] == "Drum" and m["unit"] == 1)
        reference = (root / media["file"]).read_bytes()
        self.assertEqual(hashlib.sha256(reference).hexdigest(), media["sha256"])
        words = job.stage_job(source.decode("utf-8-sig").splitlines())
        actual = b"".join(w.to_bytes(6, "big") for w in words)
        actual += bytes(len(reference) - len(actual))
        self.assertEqual(actual, reference)

    def test_golden_cosy_end_file_and_space_packing(self):
        self.assertEqual(job.encode_cosy_line("*end file"),
                         b"*END\x81FILE\xca\n\n")
        self.assertEqual(job.encode_cosy_line(""), b"\xd3\n   \n")
        self.assertEqual(job.encode_cosy_line("a  b"), b"A\x82B\xcf\n\n")

    def test_koi7_and_unicode_refusal(self):
        self.assertEqual(job.koi7("Привет, мир!"), b"pPiBET, MiP!")
        with self.assertRaises(ValueError):
            job.koi7("emoji: 🐈")
        with self.assertRaises(ValueError):
            job.koi7("`")

    def test_raw_word_and_appended_end(self):
        self.assertEqual(job.stage_job(["`1234567012345670"])[0],
                         0o1234567012345670)
        self.assertEqual(job.stage_job([]), [int.from_bytes(
            b"*END\x81F", "big"), int.from_bytes(b"ILE\xca\n\n", "big")])
        for line in ("`", "`8", "`" + "7" * 17):
            with self.subTest(line=line), self.assertRaises(ValueError):
                job.stage_job([line])

    def test_capacity_checked_before_caller_can_modify_media(self):
        with self.assertRaises(ValueError):
            job.stage_job(["a"], capacity=1)
        with self.assertRaises(ValueError):
            job.stage_job([], capacity=-1)
        with self.assertRaises(ValueError):
            job.encode_cosy_line(" " * 128)

    def test_staged_s7_boot_prefix_matches_fixture(self):
        root = require_fixture()
        staged, io, info = prepare(root / "input.dub", root)
        reference, reference_io = load_fixture(root)
        self.assertEqual(io.drums[1].data, reference_io.drums[1].data)
        self.assertEqual(info["staged_words"], 26)
        actual = run(staged, io, 256)
        expected = run(reference, reference_io, 256)
        self.assertEqual(actual, expected)
        self.assertEqual(actual["steps"], 256)
        self.assertFalse(actual["halted"])
        self.assertIsNone(actual["error"])
        self.assertFalse(actual["verified"])
        self.assertFalse(actual["hardwareOsBootProven"])

    def test_tape_card_refused_before_machine_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "input.dub"
            path.write_text("*name x\n*tape 30/FOO\n*end file\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "tape cards"):
                prepare(path, ROOT / "reports" / "csharp-fortran")

    def test_fixture_is_optional_only_if_not_explicitly_configured(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing"
            with patch.dict(os.environ, {}, clear=True), patch(
                    f"{__name__}.FIXTURE", missing):
                with self.assertRaises(unittest.SkipTest):
                    require_fixture()
                with patch.dict(os.environ, {"BESM6_FIXTURES_ROOT": tmp}):
                    self.assertEqual(require_fixture(), missing)

    def test_unhandled_service_stops_probe(self):
        class Machine:
            halted = False
            trace = []
            fetch = type("Fetch", (), {"k": 0, "half": 0})()

            def step(self):
                io.unhandled.append("*50 777")

        class IO:
            unhandled = []
            io = type("Printer", (), {"output": []})()

        io = IO()
        result = run(Machine(), io, 10)
        self.assertEqual(result["steps"], 1)
        self.assertIn("unhandled extracode", result["error"])
        self.assertFalse(result["verified"])

    def test_stream_writes_output_before_the_probe_finishes(self):
        class IO:
            def __init__(self):
                self.unhandled = []
                self.io = type("Printer", (), {"output": []})()

            def finish(self):
                self.io.output.append("[end]\n")

        class Machine:
            def __init__(self):
                self.halted = False
                self.trace = []
                self.fetch = type("Fetch", (), {"k": 0, "half": 0})()
                self.count = 0

            def step(self):
                self.count += 1
                io.io.output.append(f"L{self.count}\n")
                self.halted = self.count == 2

        io = IO()
        buffer = StringIO()
        with patch("sys.stdout", buffer):
            result = run(Machine(), io, 10, stream=True)
        self.assertEqual(buffer.getvalue(), "L1\nL2\n[end]\n")
        self.assertEqual(result["output"], "L1\nL2\n[end]\n")
        self.assertTrue(result["halted"])


if __name__ == "__main__":
    unittest.main()
