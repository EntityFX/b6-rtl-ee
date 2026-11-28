"""Small-size check for the experimental netlist-to-C# generator."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "chips"))
sys.path.insert(0, str(ROOT / "tools"))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


exporter = _load("export_gatesim_netlist", ROOT / "tools" / "export_gatesim_netlist.py")
generator = _load("generate_gatesim_csharp", ROOT / "tools" / "generate_gatesim_csharp.py")
selfcheck = _load("gatesim_selfcheck", ROOT / "tools" / "gatesim_selfcheck.py")
from netlist import build_adder  # noqa: E402


class TestGenerateGateSimCSharp(unittest.TestCase):
    def test_small_netlist_generates_matching_csharp_program(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            netlist_dir = root / "small-netlist"
            exporter.export_blocks([{
                "id": "au.test",
                "title": "Small adder",
                "module": "tests",
                "builder_name": "build_adder",
                "status": "integrated",
                "circuits": (build_adder(3),),
            }], netlist_dir)

            expected = json.loads(subprocess.run(
                [sys.executable, "-B", "-X", "utf8",
                 str(ROOT / "tools" / "gatesim_selfcheck.py"),
                 "--netlist-dir", str(netlist_dir)],
                cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                timeout=60, check=True,
            ).stdout)["output_sha256"]

            generated_dir = root / "generated"
            summary = generator.generate(netlist_dir, generated_dir, chunk_size=10)
            self.assertEqual(summary["gates"], 27)
            self.assertEqual(summary["chunks"], 3)
            self.assertEqual(summary["self_test_sha256"], expected)
            self.assertEqual(summary["guest_execution"], "none")
            self.assertEqual(summary["timing_status"], "unknown")

            source = (generated_dir / "Generated.cs").read_text(encoding="utf-8")
            self.assertIn("private static void EvaluateChunk2(byte[] s)", source)
            self.assertNotIn("--native-profile", source)

            dotnet = shutil.which("dotnet")
            if dotnet is None:
                self.skipTest("dotnet is not installed")
            build = subprocess.run(
                [dotnet, "build", str(generated_dir / "GeneratedGateSim.csproj"),
                 "-c", "Release"],
                cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                timeout=180)
            self.assertEqual(build.returncode, 0, build.stderr)
            run = subprocess.run(
                [dotnet, str(generated_dir / "bin" / "Release" / "net9.0"
                             / "GeneratedGateSim.dll"), "1000"],
                cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                timeout=60)
            self.assertEqual(run.returncode, 0, run.stderr)
            report = json.loads(run.stdout)
            self.assertEqual(report["gates"], 27)
            self.assertEqual(report["ticks"], 1000)
            self.assertEqual(report["selfTest"], expected)
            self.assertEqual(
                hashlib.sha256((netlist_dir / "gatesim-netlist.bin").read_bytes()).hexdigest(),
                summary["netlist_sha256"])

    def test_generator_refuses_to_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            netlist_dir = root / "small-netlist"
            exporter.export_blocks([{
                "id": "au.test",
                "title": "Small adder",
                "module": "tests",
                "builder_name": "build_adder",
                "status": "integrated",
                "circuits": (build_adder(3),),
            }], netlist_dir)
            generated_dir = root / "generated"
            generator.generate(netlist_dir, generated_dir)
            with self.assertRaises(FileExistsError):
                generator.generate(netlist_dir, generated_dir)

    def test_all_generation_styles_keep_the_oracle_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            netlist_dir = root / "small-netlist"
            exporter.export_blocks([{
                "id": "au.test",
                "title": "Small adder",
                "module": "tests",
                "builder_name": "build_adder",
                "status": "integrated",
                "circuits": (build_adder(3),),
            }], netlist_dir)
            expected = json.loads(subprocess.run(
                [sys.executable, "-B", "-X", "utf8",
                 str(ROOT / "tools" / "gatesim_selfcheck.py"),
                 "--netlist-dir", str(netlist_dir)],
                cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                timeout=60, check=True,
            ).stdout)["output_sha256"]

            for style, marker in (
                ("ternary", " == 0 || s["),
                ("locals", "byte left = s["),
                ("product", "uint product = (uint)s["),
            ):
                with self.subTest(style=style):
                    generated_dir = root / style
                    summary = generator.generate(
                        netlist_dir, generated_dir, chunk_size=10, style=style)
                    self.assertEqual(summary["style"], style)
                    self.assertEqual(summary["self_test_sha256"], expected)
                    self.assertIn(marker,
                                  (generated_dir / "Generated.cs").read_text(
                                      encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
