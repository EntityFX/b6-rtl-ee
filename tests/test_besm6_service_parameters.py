"""Directed enable/disable and legacy-define precedence matrix for services."""
from __future__ import annotations

from itertools import product
from pathlib import Path
import subprocess
import tempfile
import unittest

from tests.test_besm6_rtl import find_iverilog
from tests.rtl_paths import RtlRoot


ROOT = Path(__file__).resolve().parents[1]
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb" / "tb_besm6_service_parameters.sv"


class ServiceParameterTests(unittest.TestCase):
    def test_parameter_and_legacy_matrix(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("Icarus not found; set IVERILOG_BIN")
        iverilog, vvp = sim
        all_combinations = [
            (bits, (), bits) for bits in product((0, 1), repeat=3)
        ]
        legacy = [
            ((1, 1, 1), ("BESM6_NO_HOSTED_MATH",), (0, 1, 1)),
            ((1, 1, 1), ("BESM6_PRINT_ONLY",), (0, 1, 0)),
            ((1, 1, 1), ("BESM6_MEDIA_ONLY",), (0, 0, 1)),
            ((1, 1, 1), ("BESM6_EXTERNAL_SERVICES",), (0, 0, 0)),
            ((1, 1, 1), ("BESM6_PRINT_ONLY", "BESM6_MEDIA_ONLY"), (0, 0, 0)),
            # Parameters may disable additional services, never re-enable a
            # service that an existing define explicitly disabled.
            ((1, 0, 1), ("BESM6_NO_HOSTED_MATH",), (0, 0, 1)),
        ]
        sources = [
            RTL / "besm6_pkg.sv", RTL / "besm6_rtc.sv",
            RTL / "besm6_math.sv", RTL / "besm6_print.sv",
            RTL / "besm6_media.sv", RTL / "besm6_xc_wrapper.sv", TB,
        ]
        with tempfile.TemporaryDirectory(prefix="besm6_service_params_") as tmp:
            for index, (enabled, defines, expected) in enumerate(all_combinations + legacy):
                with self.subTest(enabled=enabled, defines=defines):
                    output = Path(tmp) / f"case-{index}.vvp"
                    opts = [f"-D{name}" for name in defines]
                    for name, value in zip(("MATH", "PRINT", "MEDIA"), enabled):
                        opts.append(f"-Ptb_besm6_service_parameters.ENABLE_{name}={value}")
                    for name, value in zip(("MATH", "PRINT", "MEDIA"), expected):
                        opts.append(f"-Ptb_besm6_service_parameters.EXPECT_{name}={value}")
                    cmd = [str(iverilog), "-g2012", "-I", str(RTL),
                           "-s", "tb_besm6_service_parameters", *opts,
                           "-o", str(output), *(str(source) for source in sources)]
                    built = subprocess.run(cmd, cwd=ROOT, capture_output=True,
                                           text=True, errors="replace", timeout=120)
                    self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
                    run = subprocess.run([str(vvp), str(output)], cwd=ROOT,
                                         capture_output=True, text=True,
                                         errors="replace", timeout=120)
                    self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                    self.assertIn("SERVICE_PARAMETERS PASS", run.stdout)
                    self.assertNotIn("FAIL", run.stdout)

    def test_disabled_modules_are_not_needed_for_elaboration(self):
        """Icarus can elaborate with no sources for the disabled services."""
        sim = find_iverilog()
        if sim is None:
            self.skipTest("Icarus not found; set IVERILOG_BIN")
        iverilog, vvp = sim
        with tempfile.TemporaryDirectory(prefix="besm6_service_min_") as tmp:
            for index, enabled in enumerate(((0, 0, 0), (1, 0, 0),
                                             (0, 1, 0), (0, 0, 1))):
                with self.subTest(enabled=enabled):
                    output = Path(tmp) / f"case-{index}.vvp"
                    opts = []
                    for name, value in zip(("MATH", "PRINT", "MEDIA"), enabled):
                        opts += [f"-Ptb_besm6_service_parameters.ENABLE_{name}={value}",
                                 f"-Ptb_besm6_service_parameters.EXPECT_{name}={value}"]
                    sources = [RTL / "besm6_pkg.sv", RTL / "besm6_rtc.sv"]
                    for value, filename in zip(enabled, ("besm6_math.sv", "besm6_print.sv",
                                                         "besm6_media.sv")):
                        if value:
                            sources.append(RTL / filename)
                    sources += [RTL / "besm6_xc_wrapper.sv", TB]
                    cmd = [str(iverilog), "-g2012", "-I", str(RTL),
                           "-s", "tb_besm6_service_parameters", *opts,
                           "-o", str(output), *(str(source) for source in sources)]
                    built = subprocess.run(cmd, cwd=ROOT, capture_output=True,
                                           text=True, errors="replace", timeout=120)
                    self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
                    run = subprocess.run([str(vvp), str(output)], cwd=ROOT,
                                         capture_output=True, text=True,
                                         errors="replace", timeout=120)
                    self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                    self.assertIn("SERVICE_PARAMETERS PASS", run.stdout)
                    self.assertNotIn("FAIL", run.stdout)


if __name__ == "__main__":
    unittest.main()
