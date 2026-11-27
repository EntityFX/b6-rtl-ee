import json
from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "harness"))
import dubna as D  # noqa: E402
from machine import Besm6Machine  # noqa: E402


class LocalDubMachineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.machine = Besm6Machine()
        cls.jobs = cls.machine.accept_all([SIM / "dubs"])

    def test_every_local_job_is_accepted(self):
        self.assertEqual(len(self.jobs), 14)
        self.assertTrue(all(job.accepted for job in self.jobs))

    def test_every_local_job_prepares_and_halts(self):
        for job in self.jobs:
            with self.subTest(job=job.path.name):
                self.assertTrue(job.prepared, job.error)
                result = self.machine.run(job, max_halves=50_000)
                self.assertTrue(result.halted)
                self.assertGreater(result.halves, 0)
                self.assertIsNotNone(result.cpu)

    def test_compiled_sibling_is_explicit(self):
        job = next(j for j in self.jobs if j.path.name == "transport_tape-source.dub")
        self.assertEqual(job.load_kind, "compiled-sibling:transport_tape.dub")
        result = self.machine.run(job, max_halves=50_000)
        self.assertIn("TAPE READBACK OK", result.output)
        self.assertIn("DONE", result.output)

    def test_strict_classifier_rejects_complex_fortran(self):
        complex_dub = SIM / "examples" / "ai" / "01_perceptron.dub"
        if not complex_dub.is_file():
            self.skipTest("copied examples are not available")
        with self.assertRaises(ValueError):
            D.load_job_words(D.parse_dub(complex_dub), complex_dub)

    def test_half_word_limit_is_not_reported_as_success(self):
        job = next(j for j in self.jobs if j.path.name == "overflow.dub")
        with self.assertRaises(TimeoutError):
            self.machine.run(job, max_halves=3)


if __name__ == "__main__":
    unittest.main()
