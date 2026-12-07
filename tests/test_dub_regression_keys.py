"""Offline contract tests for scripted terminal input (``--keys``).

These never run the C# bridge or the simulator.  They lock down the cache key
(a keys-run must not reuse a no-keys reference) and the CLI plumbing that
forwards ``--keys``/``--plusarg``.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import dub_regression  # noqa: E402


class CsharpKeysCacheKeyTests(unittest.TestCase):
    def key(self, keys: str | None) -> str:
        job = ROOT / "examples" / "games" / "2048.dub"
        return dub_regression.csharp_reference_key(
            job, 20_000_000, "ref", "tapes", keys)

    def test_no_keys_matches_explicit_none(self):
        self.assertEqual(self.key(None), self.key(None))

    def test_key_changes_with_keys(self):
        self.assertNotEqual(self.key(None), self.key("W,A,S,D,Q"))
        self.assertNotEqual(self.key("W,Q"), self.key("W,A,S,D,Q"))


class ParseKeysArgumentsTests(unittest.TestCase):
    def test_keys_and_plusarg_are_parsed(self):
        args = dub_regression.parse_args([
            "--out-root", "x",
            "--keys", "W,A,S,D,Q",
            "--plusarg", "+HEADLESS=1",
            "--plusarg", "+TEXT_OUT=t.txt",
        ])
        self.assertEqual(args.keys, "W,A,S,D,Q")
        self.assertEqual(args.plusarg, ["+HEADLESS=1", "+TEXT_OUT=t.txt"])

    def test_keys_default_is_none(self):
        args = dub_regression.parse_args(["--out-root", "x"])
        self.assertIsNone(args.keys)
        self.assertEqual(args.plusarg, [])


if __name__ == "__main__":
    unittest.main()
