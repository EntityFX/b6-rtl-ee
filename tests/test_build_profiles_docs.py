"""Keep the build-profile guide aligned with checked-in build recipes.

These are lightweight source checks: they do not run synthesis, timing, or
simulate the machine.  In particular, they are not evidence of an FPGA fit.
"""
from __future__ import annotations

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "build-profiles.md"
FPGA = ROOT / "fpga" / "tang138k"


class BuildProfileDocumentationTests(unittest.TestCase):
    def test_documented_profiles_and_commands_exist(self):
        doc = DOC.read_text(encoding="utf-8")
        for name in (
            "core", "soc", "r0-138k", "r0-138k-vga", "r0-138k-32k",
            "full-138k", "sim-fast", "sim-rtl",
        ):
            with self.subTest(profile=name):
                self.assertIn(f"**{name}**", doc)

        for path in (
            "tests/test_besm6_core_pipe_lockstep.py",
            "tests/test_besm6_soc_complete.py",
            "fpga/tang138k/run_138k_full.ps1",
            "verilator/hybrid/build_hybrid_machine.ps1",
            "verilator/hier/build_hier_machine.ps1",
            "tools/dub_regression.py",
        ):
            with self.subTest(path=path):
                self.assertTrue((ROOT / path).is_file(), path)

        self.assertIn('-PipeCore -Opt 2 -CxxOpt "-O2"', doc)
        self.assertIn("--hybrid-exe", doc)
        self.assertIn("skip не является", doc)

    def test_fpga_profile_commands_match_harness_and_recipes(self):
        doc = DOC.read_text(encoding="utf-8")
        harness = (FPGA / "run_138k_full.ps1").read_text(encoding="utf-8")
        match = re.search(
            r"\[ValidateSet\(([^\n]+)\)\]\s*\[string\]\$Profile", harness
        )
        self.assertIsNotNone(match, "Profile ValidateSet missing from harness")
        accepted = set(re.findall(r"'([^']+)'", match.group(1)))

        profiles = {
            "8m33": ("besm6_tang138k_full_meas_8m33.ys", True),
            "8m33_vga": ("besm6_tang138k_vga_board_8m33.ys", True),
            "8m33_32k": ("besm6_tang138k_full_meas_8m33_32k.ys", True),
            "full": ("besm6_tang138k_full_meas.ys", False),
        }
        for profile, (recipe, math_off) in profiles.items():
            with self.subTest(profile=profile):
                self.assertIn(profile, accepted)
                self.assertIn(
                    f"-Profile {profile} -Stage All -RequireTimingGate", doc
                )
                if profile == "full":
                    # The default recipe is selected before the switch.
                    default_section = harness.split("switch ($Profile)", 1)[0]
                    self.assertIn(recipe, default_section)
                else:
                    section = re.search(
                        rf"(?ms)^  '{re.escape(profile)}' \{{\s*\n(.*?)^  \}}",
                        harness,
                    )
                    self.assertIsNotNone(section, f"missing switch case: {profile}")
                    self.assertIn(recipe, section.group(1))
                text = (FPGA / recipe).read_text(encoding="utf-8")
                # Inspect only active lines: comments may mention other profiles.
                active = "\n".join(
                    line for line in text.splitlines()
                    if not line.lstrip().startswith("#")
                )
                self.assertEqual("-D BESM6_NO_HOSTED_MATH=1" in active, math_off)
                filelists = re.findall(r"-f\s+(fpga/\S+\.f)", active)
                self.assertTrue(filelists, f"no filelist in {recipe}")
                for name in filelists:
                    self.assertTrue((ROOT / name).is_file(), name)
                if profile == "8m33_32k":
                    self.assertIn("chparam -set MEM_PROFILE 0", active)

    def test_math_on_profile_does_not_claim_8m33(self):
        doc = DOC.read_text(encoding="utf-8")
        row = next(line for line in doc.splitlines() if "**full-138k**" in line)
        self.assertIn("25 МГц", row)
        self.assertNotIn("8.333", row)
        self.assertIn("measurement top", row)


if __name__ == "__main__":
    unittest.main()
