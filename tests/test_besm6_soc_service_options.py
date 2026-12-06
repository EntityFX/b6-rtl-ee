"""Complete-SoC service option matrix.

The directed testbench ``tb_besm6_soc_service_options`` drives one real
extracode through the normal SRAM/direct-entry boundary and observes the
``besm6_xc_wrapper`` seam.  It covers two independent controls:

* the ``ENABLE_MATH``/``ENABLE_PRINT``/``ENABLE_MEDIA`` parameters; and
* the legacy ``BESM6_*`` defines, which must win over an enabled parameter.

An enabled service must answer successfully (print also emits the three
hello bytes, media mounts unit 24).  A disabled service must answer with a
terminal trap and leave every media/print boundary quiescent.  Compilation is
the only expensive part; each configuration is built once and reused.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
TB = ROOT / "sv" / "tb"
TB_TOP = TB / "tb_besm6_soc_service_options.sv"

from tests.test_besm6_soc_complete import (  # noqa: E402
    SOURCES as COMPLETE_SOURCES,
    TB_TOP as COMPLETE_TB_TOP,
    find_iverilog,
)

SOURCES = [path for path in COMPLETE_SOURCES if path != COMPLETE_TB_TOP] + [TB_TOP]

PARAM_PREFIX = "-Ptb_besm6_soc_service_options."
DEFAULT_MATH = PARAM_PREFIX + "EXPECT_MATH=0"
DEFAULT_PRINT = PARAM_PREFIX + "EXPECT_PRINT=0"
DEFAULT_MEDIA = PARAM_PREFIX + "EXPECT_MEDIA=0"

# name -> (compile extra args, {service: enabled}, {service: expected chars})
CONFIGS = {
    "all-enabled": (
        [],
        {0: 1, 1: 1, 2: 1},
        {0: 0, 1: 3, 2: 0},
    ),
    "param-math-off": (
        [PARAM_PREFIX + "MATH=0", DEFAULT_MATH],
        {0: 0},
        {0: 0},
    ),
    "param-print-off": (
        [PARAM_PREFIX + "PRINT=0", DEFAULT_PRINT],
        {1: 0},
        {1: 0},
    ),
    "param-media-off": (
        [PARAM_PREFIX + "MEDIA=0", DEFAULT_MEDIA],
        {2: 0},
        {2: 0},
    ),
    "define-math-off": (
        ["-DBESM6_NO_HOSTED_MATH", "-DSOC_OPTION_DEFAULTS", DEFAULT_MATH],
        {0: 0},
        {0: 0},
    ),
    "define-print-only": (
        ["-DBESM6_PRINT_ONLY", "-DSOC_OPTION_DEFAULTS",
         DEFAULT_MATH, DEFAULT_MEDIA],
        {0: 0, 1: 1, 2: 0},
        {0: 0, 1: 3, 2: 0},
    ),
    "define-media-only": (
        ["-DBESM6_MEDIA_ONLY", "-DSOC_OPTION_DEFAULTS",
         DEFAULT_MATH, DEFAULT_PRINT],
        {1: 0, 2: 1},
        {1: 0, 2: 0},
    ),
    "define-external-services": (
        ["-DBESM6_EXTERNAL_SERVICES", "-DSOC_OPTION_DEFAULTS",
         DEFAULT_MATH, DEFAULT_PRINT, DEFAULT_MEDIA],
        {0: 0, 1: 0, 2: 0},
        {0: 0, 1: 0, 2: 0},
    ),
}


class ServiceOptionSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not TB_TOP.is_file():
            raise AssertionError(f"missing {TB_TOP}")
        cls.tb = TB_TOP.read_text(encoding="utf-8")

    def test_testbench_covers_parameters_and_legacy_defines(self):
        for text in (
            "ENABLE_MATH", "ENABLE_PRINT", "ENABLE_MEDIA",
            "LEGACY_MATH_ENABLED", "LEGACY_PRINT_ENABLED",
            "LEGACY_MEDIA_ENABLED", "SOC_SERVICE_OPTIONS PASS",
            "disabled service falsely completed successfully",
            "disabled media boundary not quiescent",
        ):
            self.assertIn(text, self.tb, f"testbench does not mention {text}")

    def test_direct_entry_not_forced_service_handshake(self):
        # Instructions enter through SRAM; hierarchy is observation only.
        self.assertIn("mem[15'h200]", self.tb)
        self.assertNotIn("force dut.xc_", self.tb)
        self.assertNotIn("force dut.u_xc", self.tb)


class ServiceOptionIcarusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = find_iverilog()
        cls.tmp = Path(tempfile.mkdtemp(prefix="besm6_soc_service_options_"))
        cls.outputs: dict[str, Path] = {}
        cls.compile_logs: dict[str, tuple[int, str]] = {}
        if cls.sim is None:
            return
        iverilog, _ = cls.sim
        for name, (extra, _expected, _chars) in CONFIGS.items():
            out = cls.tmp / f"{name}.vvp"
            cmd = [
                str(iverilog), "-g2012",
                "-s", "tb_besm6_soc_service_options",
                "-I", str(ROOT / "sv" / "rtl"),
                "-o", str(out),
                *extra,
                *map(str, SOURCES),
            ]
            try:
                compiled = subprocess.run(
                    cmd, cwd=ROOT, capture_output=True, text=True,
                    timeout=300,
                )
                rc = compiled.returncode
                log = compiled.stdout + compiled.stderr
            except subprocess.TimeoutExpired as exc:
                rc = -1
                log = f"compile timeout: {exc}"
            cls.outputs[name] = out
            cls.compile_logs[name] = (rc, log)

    def _require_sim(self):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        return self.sim

    def _compile(self, name: str) -> None:
        self._require_sim()
        rc, log = self.compile_logs[name]
        self.assertEqual(rc, 0, f"{name} compile failed:\n{log}")

    def _run(self, name: str, service: int) -> tuple[int, str]:
        self._compile(name)
        _, vvp = self.sim
        run = subprocess.run(
            [str(vvp), str(self.outputs[name]), f"+SERVICE={service}"],
            cwd=ROOT, capture_output=True, text=True, timeout=300,
        )
        return run.returncode, run.stdout + run.stderr

    def test_matrix(self):
        self._require_sim()
        for name, (_extra, expected, expected_chars) in CONFIGS.items():
            self._compile(name)
            for service, enabled in expected.items():
                with self.subTest(config=name, service=service):
                    rc, out = self._run(name, service)
                    self.assertEqual(rc, 0, out)
                    self.assertNotIn("FATAL", out, out)
                    match = re.search(
                        r"SOC_SERVICE_OPTIONS PASS service=(\d+) "
                        r"enabled=(\d+) completion=(\d+) chars=(\d+)",
                        out,
                    )
                    self.assertIsNotNone(match, out)
                    self.assertEqual(int(match.group(1)), service, out)
                    self.assertEqual(int(match.group(2)), enabled, out)
                    self.assertEqual(int(match.group(3)), 1, out)
                    self.assertEqual(
                        int(match.group(4)),
                        expected_chars[service],
                        out,
                    )


if __name__ == "__main__":
    unittest.main()
