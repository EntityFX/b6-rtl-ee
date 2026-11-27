import json
from pathlib import Path
import sys
import tempfile
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
import dub_coverage as C  # noqa: E402


class LocalDubCoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = C.scan(SIM / "dubs")
        cls.by_file = {row["file"]: row for row in cls.rows}
        cls.summary = C.summary(cls.rows)

    def test_all_fourteen_local_dubs_are_scanned(self):
        self.assertEqual(len(self.rows), 14)
        self.assertEqual(
            [row["file"] for row in self.rows],
            sorted(row["file"] for row in self.rows),
        )
        self.assertEqual(self.summary["files"], 14)
        self.assertEqual(
            set(self.by_file),
            {
                "assem.dub",
                "hello-fortran-source.dub",
                "hello-fortran.dub",
                "hello.dub",
                "io.dub",
                "loops-source.dub",
                "loops.dub",
                "math-source.dub",
                "math.dub",
                "overflow-source.dub",
                "overflow.dub",
                "sum10.dub",
                "transport_tape-source.dub",
                "transport_tape.dub",
            },
        )

    def test_accepted_count_includes_all_prepared_jobs(self):
        self.assertEqual(self.summary["accepted"], 14)
        self.assertEqual(self.summary["prepared"], 14)
        self.assertEqual(self.summary["unsupported"], 0)
        self.assertEqual(self.summary["failed"], 0)
        for row in self.rows:
            with self.subTest(file=row["file"]):
                self.assertTrue(row["accepted"])
                self.assertTrue(row["prepared"])
                self.assertEqual(row["parse_status"], "ok")

    def test_local_matrix_statuses_are_prepared_only(self):
        self.assertEqual(
            set(self.summary["status_counts"]), set(C.STATUSES))
        self.assertEqual(self.summary["status_counts"]["prepared"], 14)
        for status in ("accepted", "executed", "verified",
                       "unsupported", "failed"):
            self.assertEqual(self.summary["status_counts"][status], 0)
        for row in self.rows:
            with self.subTest(file=row["file"]):
                self.assertEqual(row["local_matrix_status"], "prepared")
                self.assertIn(row["local_matrix_status"], C.STATUSES)
                self.assertIsNone(row["blocker"])
        self.assertEqual(self.summary["blocker_none"], 14)

    def test_executed_is_never_reported_as_verified(self):
        self.assertEqual(self.summary["executed"], 0)
        self.assertEqual(self.summary["verified"], 0)
        self.assertTrue(self.summary["static_only"])
        for row in self.rows:
            with self.subTest(file=row["file"]):
                self.assertFalse(row["executed"])
                self.assertFalse(row["verified"])
                self.assertNotEqual(row["local_matrix_status"], "executed")
                self.assertNotEqual(row["local_matrix_status"], "verified")
        encoded = json.dumps(C.report(self.rows), ensure_ascii=False)
        self.assertNotIn('"verified": true', encoded)
        self.assertNotIn('"executed": true', encoded)

    def test_records_carry_size_entry_and_requirements(self):
        for row in self.rows:
            with self.subTest(file=row["file"]):
                self.assertGreater(row["size"], 0)
                self.assertIsNone(row["parse_error"])
                self.assertIsNone(row["prepare_error"])
                self.assertIsInstance(row["extracodes"], list)
                self.assertIsInstance(row["required_devices"], list)
                self.assertEqual(row["extracodes"],
                                 sorted(row["extracodes"],
                                        key=C._code_key))

        self.assertEqual(self.by_file["sum10.dub"]["trans_main"], 0o1000)
        self.assertIsNone(self.by_file["assem.dub"]["trans_main"])
        self.assertIn("*64", self.by_file["sum10.dub"]["extracodes"])
        self.assertIn("printer", self.by_file["sum10.dub"]["required_devices"])
        self.assertEqual(self.by_file["math.dub"]["extracodes"],
                         ["*50", "*64"])
        self.assertEqual(self.by_file["io.dub"]["extracodes"], ["*70"])
        self.assertEqual(self.by_file["io.dub"]["required_devices"],
                         ["storage"])
        self.assertIn("tape",
                      self.by_file["transport_tape.dub"]["required_devices"])
        self.assertEqual(
            self.by_file["transport_tape-source.dub"]["load_kind"],
            "compiled-sibling:transport_tape.dub",
        )

    def test_export_is_deterministic_and_create_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "coverage.json"
            second = Path(tmp) / "nested" / "coverage.json"

            self.assertEqual(C.export(first, self.rows), first)
            C.export(second, self.rows)
            self.assertEqual(first.read_bytes(), second.read_bytes())

            data = json.loads(first.read_text(encoding="utf-8"))
            self.assertEqual(data, C.report(self.rows))
            self.assertEqual(data["schema"], C.SCHEMA)
            self.assertEqual(data["summary"]["files"], 14)
            self.assertEqual(data["summary"]["executed"], 0)
            self.assertEqual(data["summary"]["verified"], 0)

            with self.assertRaises(FileExistsError):
                C.export(first, self.rows)

    def test_missing_or_non_directory_is_an_exception(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "absent"
            with self.assertRaises(FileNotFoundError):
                C.scan(missing)
            with self.assertRaises(NotADirectoryError):
                C.scan(SIM / "dubs" / "hello.dub")

    def test_parse_failure_and_empty_directory_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "bad.dub").write_text(
                "*name bad\n*trans-main:1000\n`888888888888\n",
                encoding="utf-8",
            )
            rows = C.scan(root)
            self.assertEqual(len(rows), 1)
            row = rows[0]
            self.assertEqual(row["file"], "bad.dub")
            self.assertEqual(row["parse_status"], "failed")
            self.assertFalse(row["accepted"])
            self.assertFalse(row["prepared"])
            self.assertEqual(row["local_matrix_status"], "failed")
            self.assertEqual(row["blocker"], "unknown")
            self.assertIn("ValueError", row["parse_error"])

            counts = C.summary(rows)
            self.assertEqual(counts["files"], 1)
            self.assertEqual(counts["accepted"], 0)
            self.assertEqual(counts["failed"], 1)

            empty = root / "empty"
            empty.mkdir()
            empty_rows = C.scan(empty)
            self.assertEqual(empty_rows, [])
            self.assertEqual(C.summary(empty_rows)["files"], 0)

    def test_blockers_are_classified_static_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "algol.dub").write_text(
                "*name algol\n*algol\n        BEGIN INTEGER X;\n"
                "*execute\n*end file\n",
                encoding="utf-8",
            )
            (root / "empty.dub").write_text(
                "*name empty\n*execute\n*end file\n",
                encoding="utf-8",
            )
            (root / "extra.dub").write_text(
                "*name extra\n*trans-main:1000\n"
                "`0077000000000000\n`0330000000000000\n"
                "*execute\n*end file\n",
                encoding="utf-8",
            )
            rows = {row["file"]: row for row in C.scan(root)}

            self.assertEqual(rows["algol.dub"]["local_matrix_status"],
                             "unsupported")
            self.assertEqual(rows["algol.dub"]["blocker"],
                             "missing-compiler")
            self.assertEqual(rows["empty.dub"]["local_matrix_status"],
                             "unsupported")
            self.assertEqual(rows["empty.dub"]["blocker"], "missing-os")
            self.assertEqual(rows["extra.dub"]["local_matrix_status"],
                             "prepared")
            self.assertIn("*77", rows["extra.dub"]["extracodes"])
            self.assertEqual(rows["extra.dub"]["blocker"],
                             "unsupported-extracode")


if __name__ == "__main__":
    unittest.main()
