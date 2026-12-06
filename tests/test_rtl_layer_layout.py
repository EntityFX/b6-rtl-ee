"""Structural checks for the transitional RTL layer layout.

These checks do not establish RTL functionality or synthesis equivalence.
"""
from pathlib import Path
import re
import tempfile
import unittest

from tests.rtl_paths import RtlRoot


ROOT = Path(__file__).resolve().parents[1]
RTL = RtlRoot(ROOT / "sv" / "rtl")
LAYERS = ("common", "cpu", "soc", "services", "storage", "video", "input", "platform")


class RtlLayerLayoutTests(unittest.TestCase):
    def test_every_root_entry_has_one_existing_implementation(self):
        facades = list(Path(str(RTL)).glob("*.sv"))
        self.assertGreater(len(facades), 0)
        for facade in facades:
            with self.subTest(facade=facade.name):
                text = facade.read_text(encoding="utf-8")
                match = re.fullmatch(
                    r'// Compatibility entry point; the implementation lives in '
                    r'([a-z/]+)/\.\n`include "([^"\n]+)"\n', text,
                )
                self.assertIsNotNone(match, f"not a transitional facade: {facade}")
                target = (Path(str(RTL)) / match.group(2)).resolve()
                self.assertTrue(target.is_file(), str(target))
                self.assertEqual(target.name, facade.name)
                self.assertEqual(RTL / facade.name, target)

    def test_all_layers_exist_and_have_unique_source_names(self):
        sources = []
        for layer in LAYERS:
            directory = Path(str(RTL)) / layer
            self.assertTrue(directory.is_dir(), str(directory))
            sources.extend(directory.glob("*.sv"))
        sources.extend((ROOT / "sv" / "tb" / "system").glob("*.sv"))
        names = [path.name for path in sources]
        self.assertEqual(len(names), len(set(names)), "duplicate implementation basename")

    def test_resolver_rejects_ambiguous_implementations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = RtlRoot(tmp)
            for layer in ("cpu", "soc"):
                directory = Path(tmp) / layer
                directory.mkdir()
                (directory / "besm6_example.sv").write_text("", encoding="utf-8")
            with self.assertRaises(ValueError):
                _ = root / "besm6_example.sv"

    def test_formal_jobs_copy_real_sources_not_facades(self):
        jobs = ROOT / "synth" / "formal"
        checked = 0
        for job in jobs.glob("*.sby"):
            text = job.read_text(encoding="utf-8")
            for reference in re.findall(r"(?m)^\.\./\.\./sv/rtl/[^\s]+\.sv$", text):
                with self.subTest(job=job.name, reference=reference):
                    source = (job.parent / reference).resolve()
                    self.assertTrue(source.is_file(), str(source))
                    self.assertNotIn("// Compatibility entry point;", source.read_text(encoding="utf-8"))
                    checked += 1
        self.assertGreater(checked, 0, "no formal RTL inputs checked")


if __name__ == "__main__":
    unittest.main()
