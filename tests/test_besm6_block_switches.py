"""Elaboration-time block switches at the board and input boundaries.

The test compiles the shared Tang top twice with Icarus: once with every block
enabled and once with video/input/HDMI/SD removed.  This is an elaboration and
tie-off check only; it does not run synthesis, timing or a board.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "sv" / "rtl"
TANG = RTL / "platform" / "besm6_tang138k_top.sv"
INPUT = RTL / "input" / "besm6_input_frontend.sv"
FILELIST = ROOT / "fpga" / "tang138k" / "besm6_tang138k.f"

PARAMS = (
    "ENABLE_MATH", "ENABLE_PRINT", "ENABLE_MEDIA",
    "VIDEO_ENABLE", "ENABLE_INPUT", "ENABLE_HDMI", "ENABLE_SD",
)


def find_iverilog() -> tuple[Path, Path] | None:
    candidates = []
    env_bin = os.environ.get("IVERILOG_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    which = shutil.which("iverilog")
    if which:
        candidates.append(Path(which).parent)
    candidates.append(Path(tempfile.gettempdir()) / "iverilog-portable" / "app" / "bin")
    for directory in candidates:
        iverilog = directory / ("iverilog.exe" if os.name == "nt" else "iverilog")
        vvp = directory / ("vvp.exe" if os.name == "nt" else "vvp")
        if iverilog.is_file() and vvp.is_file():
            return iverilog, vvp
    return None


class BlockSwitchSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tang = TANG.read_text(encoding="utf-8")
        cls.tang += "\n" + "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted((RTL / "platform").glob("besm6_tang138k_*.svh"))
        )
        cls.frontend = INPUT.read_text(encoding="utf-8")
        cls.filelist = FILELIST.read_text(encoding="utf-8")

    def test_board_parameters_are_exposed(self):
        for name in PARAMS:
            self.assertIn(name, self.tang, f"missing {name}")

    def test_input_frontend_is_optional_and_in_filelist(self):
        self.assertIn("parameter bit ENABLE", self.frontend)
        self.assertIn("g_no_input", self.frontend)
        self.assertIn("sv/rtl/input/besm6_input_frontend.sv", self.filelist)

    def test_disabled_branches_tie_outputs(self):
        for token in ("g_no_hdmi", "g_no_sd", "g_no_video_ui"):
            self.assertIn(token, self.tang, f"missing tie-off block {token}")


class BlockSwitchIcarusTests(unittest.TestCase):
    def test_tang_top_elaborates_full_and_minimal(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("Icarus not found; set IVERILOG_BIN")
        iverilog, _ = sim
        cases = (
            ("full", []),
            ("minimal", [
                "-Pbesm6_tang138k_top.VIDEO_ENABLE=0",
                "-Pbesm6_tang138k_top.ENABLE_INPUT=0",
                "-Pbesm6_tang138k_top.ENABLE_HDMI=0",
                "-Pbesm6_tang138k_top.ENABLE_SD=0",
                "-Pbesm6_tang138k_top.ENABLE_MATH=0",
                "-Pbesm6_tang138k_top.ENABLE_PRINT=0",
                "-Pbesm6_tang138k_top.ENABLE_MEDIA=0",
            ]),
        )
        with tempfile.TemporaryDirectory(prefix="besm6_block_switches_") as tmp:
            for name, extra in cases:
                with self.subTest(case=name):
                    out = Path(tmp) / f"{name}.vvp"
                    cmd = [
                        str(iverilog), "-g2012",
                        "-I", str(RTL),
                        "-s", "besm6_tang138k_top",
                        "-o", str(out),
                        *extra,
                        "-f", str(FILELIST),
                    ]
                    built = subprocess.run(
                        cmd, cwd=ROOT, capture_output=True, text=True,
                        errors="replace", timeout=300,
                    )
                    self.assertEqual(
                        built.returncode, 0, built.stdout + built.stderr
                    )
                    self.assertTrue(out.is_file())


if __name__ == "__main__":
    unittest.main()
