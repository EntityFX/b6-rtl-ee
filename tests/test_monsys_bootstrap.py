"""C#-compatible bootstrap preparation; no guest OS boot claim."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "chips"))
sys.path.insert(0, str(ROOT / "harness"))
sys.path.insert(0, str(ROOT / "tools"))
from boot_probe import load_fixture  # noqa: E402
from monsys_bootstrap import (  # noqa: E402
    BOOT_ENTRY, BOOT_TABLE, BOOT_WORDS, TABLE_BASE, prepare_hosted_bootstrap,
)

TAPE = ROOT / "tapes" / "monsys.9"
TAPE_SHA = "e26a2036011bc33a2671b052ea63eaa60b6f577235cfe7080837978d1df1118b"
FIXTURE = Path(os.environ.get("BESM6_FIXTURES_ROOT", ROOT / "reports")) / "csharp-fortran"


class MonsysBootstrapTests(unittest.TestCase):
    def test_explicit_opt_in_and_bad_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp) / "job.dub"
            job.write_text("*name test\n*fortran\n      END\n*execute\n*end file\n", encoding="utf-8")
            tape = Path(tmp) / "monsys.9"
            tape.write_bytes(bytes(1024 * 6))
            with self.assertRaisesRegex(ValueError, "hosted_diagnostic"):
                prepare_hosted_bootstrap(job, tape, expected_sha256="0" * 64)
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                prepare_hosted_bootstrap(job, tape, expected_sha256="0" * 64,
                                         hosted_diagnostic=True)
            self.assertEqual(tape.read_bytes(), bytes(1024 * 6))

    def test_prepare_words_and_source_media_are_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp) / "job.dub"
            job.write_text("*name test\n*fortran\n      END\n*execute\n*end file\n", encoding="utf-8")
            tape = Path(tmp) / "monsys.9"
            tape.write_bytes(bytes(1024 * 6))
            digest = hashlib.sha256(tape.read_bytes()).hexdigest()
            machine, io, info = prepare_hosted_bootstrap(
                job, tape, expected_sha256=digest, hosted_diagnostic=True)
            self.assertEqual(machine.fetch.k, BOOT_ENTRY)
            self.assertEqual(machine.fetch.half, 0)
            self.assertEqual([machine.memory.read_math(BOOT_ENTRY + i)
                              for i in range(len(BOOT_WORDS))], list(BOOT_WORDS))
            self.assertEqual([machine.memory.read_math(TABLE_BASE + i)
                              for i in range(len(BOOT_TABLE))], list(BOOT_TABLE))
            self.assertEqual([machine.address.get_m(i) for i in range(16)], [0] * 16)
            self.assertEqual((machine.a.value, machine.y.value, machine.mode), (0, 0, 0))
            self.assertEqual(io.disk_paths[24], tape)
            self.assertEqual(len(io.drums[1].data), 32768)
            self.assertFalse(info["hardwareOsBootProven"])
            self.assertEqual(hashlib.sha256(tape.read_bytes()).hexdigest(), digest)

    def test_tape_cards_and_raw_jobs_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "job.dub"
            for text in ("*name test\n*tape 30/FOO\n*execute\n",
                         "\ufeff*tape 30/FOO\n*execute\n",
                         "\ufeff*assem\n  ,XTA,1\n",
                         "*name test\n`0000000000000001\n*execute\n"):
                path.write_text(text, encoding="utf-8")
                with self.subTest(text=text), self.assertRaises(ValueError):
                    prepare_hosted_bootstrap(path, Path(tmp) / "absent",
                                             expected_sha256="0" * 64,
                                             hosted_diagnostic=True)

    def test_csharp_fixture_full_initial_state_and_media(self):
        if not FIXTURE.exists() and "BESM6_FIXTURES_ROOT" not in os.environ:
            self.skipTest("C# fixture not installed; see docs/monsys-bootstrap.md")
        fixture = json.loads((FIXTURE / "fixture.json").read_text(encoding="utf-8-sig"))
        machine, io, info = prepare_hosted_bootstrap(
            FIXTURE / "input.dub", TAPE, expected_sha256=TAPE_SHA,
            hosted_diagnostic=True)
        memory = b"".join(machine.memory.read_math(a).to_bytes(6, "big")
                          for a in range(32768))
        self.assertEqual(hashlib.sha256(memory).hexdigest(), fixture["memory"]["sha256"])
        self.assertEqual(memory, (FIXTURE / fixture["memory"]["file"]).read_bytes())
        drum = next(m for m in fixture["media"] if m["kind"] == "Drum" and m["unit"] == 1)
        self.assertEqual(b"".join(w.to_bytes(6, "big") for w in io.drums[1].data),
                         (FIXTURE / drum["file"]).read_bytes())
        cpu = fixture["cpu"]
        self.assertEqual((machine.fetch.k, bool(machine.fetch.half), machine.a.value,
                          machine.y.value, machine.mode, machine.address.c,
                          bool(machine.address.apply_c)),
                         (cpu["k"], cpu["rightHalf"], cpu["a"], cpu["y"],
                          cpu["r"], cpu["c"], cpu["applyC"]))
        self.assertEqual([machine.address.get_m(i) for i in range(16)], cpu["m"])
        self.assertEqual(info["source_sha256"], fixture["source"]["jobSha256"])

    def test_boot_prefix_matches_csharp_prepared_machine(self):
        if not FIXTURE.exists() and "BESM6_FIXTURES_ROOT" not in os.environ:
            self.skipTest("C# fixture not installed; see docs/monsys-bootstrap.md")
        machine, io, _ = prepare_hosted_bootstrap(
            FIXTURE / "input.dub", TAPE, expected_sha256=TAPE_SHA,
            hosted_diagnostic=True)
        reference, reference_io = load_fixture(FIXTURE)
        for _ in range(256):
            self.assertEqual(machine.step(), reference.step())
        machine.flush_buffered_writes()
        reference.flush_buffered_writes()
        self.assertEqual((machine.fetch.k, machine.fetch.half, machine.a.value,
                          machine.y.value, machine.mode, machine.address.c,
                          machine.address.apply_c),
                         (reference.fetch.k, reference.fetch.half, reference.a.value,
                          reference.y.value, reference.mode, reference.address.c,
                          reference.address.apply_c))
        self.assertEqual([machine.address.get_m(i) for i in range(16)],
                         [reference.address.get_m(i) for i in range(16)])
        self.assertEqual([machine.memory.read_math(i) for i in range(32768)],
                         [reference.memory.read_math(i) for i in range(32768)])
        self.assertEqual(io.unhandled, reference_io.unhandled)


if __name__ == "__main__":
    unittest.main()
