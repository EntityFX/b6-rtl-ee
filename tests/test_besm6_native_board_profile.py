"""First-class native extracode build configuration for the Tang 138K board.

These are source/structure checks for the additional native profile.  They do
not run synthesis or P&R; the measured native-vs-hosted numbers live in the
build log.  The hosted profile and its recipe must stay unchanged.
"""
from __future__ import annotations

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
FPGA = ROOT / "fpga" / "tang138k"


class NativeBoardProfileSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.vga = (FPGA / "besm6_tang138k_vga_board_top.sv").read_text(
            encoding="utf-8")
        cls.full = (FPGA / "besm6_tang138k_full_top.sv").read_text(
            encoding="utf-8")
        cls.platform = (
            ROOT / "sv" / "rtl" / "platform" / "besm6_tang138k_top.sv"
        ).read_text(encoding="utf-8")
        cls.soc_inst = (
            ROOT / "sv" / "rtl" / "platform" / "besm6_tang138k_soc.svh"
        ).read_text(encoding="utf-8")
        cls.runner = (FPGA / "run_138k_full.ps1").read_text(encoding="utf-8")
        cls.recipe = (FPGA / "besm6_tang138k_vga_board_8m33_native.ys").read_text(
            encoding="utf-8")
        cls.hosted_recipe = (
            FPGA / "besm6_tang138k_vga_board_8m33.ys"
        ).read_text(encoding="utf-8")

    def test_board_tops_expose_the_native_switch(self) -> None:
        for name, text in (("vga", self.vga), ("full", self.full)):
            with self.subTest(top=name):
                self.assertIn("BESM6_NATIVE_XC", text)
                self.assertRegex(text, r"parameter\s+bit\s+NATIVE_XC")
        # The vga board top forwards NATIVE_XC to the full machine top, which
        # forwards it to the shared platform top.
        self.assertRegex(self.vga, r"\.NATIVE_XC\s*\(\s*NATIVE_XC\s*\)")
        self.assertRegex(self.full, r"\.NATIVE_XC\s*\(\s*NATIVE_XC\s*\)")

    def test_full_machine_ties_profile_hosted_low(self) -> None:
        self.assertRegex(self.platform,
                         r"parameter\s+bit\s+NATIVE_XC\s*=\s*1'b0")
        self.assertIn(".profile_hosted_i(~NATIVE_XC)", self.soc_inst)
        self.assertIn(".sup_profile_hosted_i(~NATIVE_XC)", self.soc_inst)
        # Native keeps the service-present bitmap all ones; the math sub-op
        # mask is the authoritative E50..E56 selector, so clearing the bitmap
        # would wrongly mask a compiled-in sqrt/RTC service.
        self.assertIn(".service_present_i({80{1'b1}})", self.soc_inst)
        self.assertIn(".sup_service_present_i({80{1'b1}})", self.soc_inst)

    def test_native_recipe_ties_services_and_uses_the_vga_top(self) -> None:
        active = "\n".join(
            line for line in self.recipe.splitlines()
            if not line.lstrip().startswith("#")
        )
        self.assertIn("-D BESM6_NATIVE_XC=1", active)
        self.assertIn("-D BESM6_EXTERNAL_SERVICES=1", active)
        self.assertIn("-G NATIVE_XC=1", active)
        self.assertIn("--top besm6_tang138k_vga_board_top", active)
        self.assertIn("fpga/tang138k/besm6_tang138k.f", active)
        self.assertIn("logs/138k-8m33-vga-native", active)
        self.assertIn("tang138k_dock_vga_rgb666.cst", self.runner)
        # Same clock recipe as the hosted 8m33_vga board build.
        self.assertIn("tang138k_8m33_vga.sdc", self.runner)

    def test_hosted_recipe_is_unchanged(self) -> None:
        active = "\n".join(
            line for line in self.hosted_recipe.splitlines()
            if not line.lstrip().startswith("#")
        )
        self.assertNotIn("BESM6_NATIVE_XC", active)
        self.assertNotIn("BESM6_EXTERNAL_SERVICES", active)
        self.assertIn("BESM6_NO_HOSTED_MATH=1", active)
        self.assertIn("--top besm6_tang138k_vga_board_top", active)

    def test_runner_has_the_native_profile(self) -> None:
        match = re.search(
            r"\[ValidateSet\(([^\n]+)\)\]\s*\[string\]\$Profile", self.runner)
        self.assertIsNotNone(match)
        self.assertIn("8m33_vga_native", match.group(1))

        case = re.search(
            r"(?ms)^  '8m33_vga_native' \{\s*\n(.*?)^  \}", self.runner)
        self.assertIsNotNone(case, "missing 8m33_vga_native runner case")
        body = case.group(1)
        self.assertIn("besm6_tang138k_vga_board_8m33_native.ys", body)
        self.assertIn("logs\\138k-8m33-vga-native", body)
        self.assertIn("'besm6_tang138k_vga_board_8m33_native.json'",
                      self.runner)
        self.assertIn("besm6_tang138k_vga_board_top", body)

    def test_native_profile_uses_the_8m33_timing_gate(self) -> None:
        self.assertIn(
            "$Profile -eq '8m33_vga_native'", self.runner)
        # 8.333 MHz SoC / 25 MHz pixel gate table.
        self.assertRegex(
            self.runner,
            r"\$gateProfile\s*=\s*if\s*\([^)]*'8m33_vga'[^)]*'8m33_32k'[^)]*\)\s*\{\s*'8m33'\s*\}")
        self.assertIn("elseif ($Profile -eq '8m33_vga_native') { '8m33' }",
                      self.runner)
        self.assertIn("elseif ($Profile -eq '8m33_vga_sqrt') { '8m33' }",
                      self.runner)
        self.assertIn("elseif ($Profile -eq '8m33_vga_mathfull') { '8m33' }",
                      self.runner)
        self.assertIn("-Sdc", self.runner)
        sdc = FPGA / "tang138k_8m33_vga.sdc"
        self.assertTrue(sdc.is_file())
        self.assertIn("8.333", sdc.read_text(encoding="utf-8"))

    def test_math_policy_measurement_profiles(self) -> None:
        specs = {
            "8m33_vga_sqrt": (
                "besm6_tang138k_vga_board_8m33_sqrt.ys",
                "logs\\138k-8m33-vga-sqrt",
                "BESM6_MATH_HW_MASK=6'b100001",
            ),
            "8m33_vga_mathfull": (
                "besm6_tang138k_vga_board_8m33_mathfull.ys",
                "logs\\138k-8m33-vga-mathfull",
                "BESM6_MATH_HW_MASK=6'b111111",
            ),
            "8m33_vga_native": (
                "besm6_tang138k_vga_board_8m33_native.ys",
                "logs\\138k-8m33-vga-native",
                "BESM6_EXTERNAL_SERVICES=1",
            ),
        }
        for profile, (recipe, outdir, marker) in specs.items():
            with self.subTest(profile=profile):
                case = re.search(
                    rf"(?ms)^  '{re.escape(profile)}' \{{\s*\n(.*?)^  \}}",
                    self.runner)
                self.assertIsNotNone(case, f"missing {profile} runner case")
                self.assertIn(recipe, case.group(1))
                self.assertIn(outdir, case.group(1))
                text = (FPGA / recipe).read_text(encoding="utf-8")
                active = "\n".join(
                    line for line in text.splitlines()
                    if not line.lstrip().startswith("#"))
                self.assertIn(marker, active)
                self.assertIn("--top besm6_tang138k_vga_board_top", active)

    def test_attribution_recipes_keep_hierarchy(self) -> None:
        for name in ("attrib_sqrt", "attrib_mathfull", "attrib_alloff"):
            with self.subTest(recipe=name):
                path = FPGA / f"besm6_tang138k_vga_board_8m33_{name}.ys"
                self.assertTrue(path.is_file())
                active = "\n".join(
                    line for line in path.read_text(encoding="utf-8").splitlines()
                    if not line.lstrip().startswith("#"))
                self.assertNotIn("\nflatten\n", active)
                self.assertIn("--top besm6_tang138k_vga_board_top", active)


if __name__ == "__main__":
    unittest.main()
