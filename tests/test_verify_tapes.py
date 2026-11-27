import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from verify_tapes import verify  # noqa: E402


class VerifyTapesTests(unittest.TestCase):
    def test_matching_missing_and_corrupted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tape.9"
            data = b"abcdef"
            manifest = {"tapes": [{"name": path.name, "bytes": len(data),
                                   "sha256": hashlib.sha256(data).hexdigest()}]}
            self.assertEqual(verify(manifest, tmp)[0]["status"], "missing")
            path.write_bytes(data)
            self.assertEqual(verify(manifest, tmp)[0]["status"], "ok")
            path.write_bytes(b"abcdeg")
            self.assertEqual(verify(manifest, tmp)[0]["status"], "mismatch")

    def test_invalid_name_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("../outside", "..\\outside", "", ".", ".."):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    verify({"tapes": [{"name": name}]}, tmp)


if __name__ == "__main__":
    unittest.main()
