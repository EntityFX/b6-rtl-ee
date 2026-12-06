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
    def test_root_has_no_implementations(self):
        # The migration is complete: every RTL source lives in a layer, and
        # the root keeps only the canonical filelist.
        roots = list(Path(str(RTL)).glob("*.sv"))
        self.assertEqual(roots, [], "root RTL files must be moved into layers")
        self.assertTrue((Path(str(RTL)) / "besm6_rtl.f").is_file())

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

    def test_formal_jobs_use_layered_sources(self):
        jobs = ROOT / "synth" / "formal"
        checked = 0
        for job in jobs.glob("*.sby"):
            text = job.read_text(encoding="utf-8")
            for reference in re.findall(r"(?m)^\.\./\.\./sv/rtl/[^\s]+\.sv$", text):
                with self.subTest(job=job.name, reference=reference):
                    source = (job.parent / reference).resolve()
                    self.assertTrue(source.is_file(), str(source))
                    relative = source.relative_to(Path(str(RTL)))
                    self.assertIn(relative.parts[0], LAYERS,
                                  f"formal source is not in a layer: {source}")
                    checked += 1
        self.assertGreater(checked, 0, "no formal RTL inputs checked")


if __name__ == "__main__":
    unittest.main()
