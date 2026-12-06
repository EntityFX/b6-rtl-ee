"""Fine-grained hosted-service build options in ``besm6_xc_wrapper``.

The 60B console needs to build with print but without media (the recommended
reduced configuration) and, for experiments, media without print.  These are
source-level + Icarus elaboration checks only: no full synth, no fit claim.

* the default (no define) still instantiates math, print and media;
* ``BESM6_PRINT_ONLY`` elaborates a print-only SoC-facing wrapper;
* ``BESM6_MEDIA_ONLY`` elaborates a media-only SoC-facing wrapper;
* ``BESM6_PRINT_NO_REAL`` keeps the default real formatter unless defined.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
SYNTH = ROOT / "synth" / "experimental"


def find_iverilog() -> tuple[Path, Path] | None:
    candidates = []
    env_bin = os.environ.get("IVERILOG_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    which = shutil.which("iverilog")
    if which:
        candidates.append(Path(which).parent)
    candidates += [
        Path(tempfile.gettempdir()) / "iverilog-portable" / "app" / "bin",
        Path("C:/iverilog/bin"),
        Path("C:/tools/b6-toolchain/oss-cad-suite/bin"),
    ]
    for directory in candidates:
        iverilog = directory / ("iverilog.exe" if os.name == "nt" else "iverilog")
        if iverilog.is_file():
            return iverilog, directory
    return None


class ServiceBuildOptionSourceTests(unittest.TestCase):
    def test_wrapper_documents_fine_grained_defines(self):
        wrapper = (RTL / "besm6_xc_wrapper.sv").read_text(encoding="utf-8")
        for define in ("BESM6_PRINT_ONLY", "BESM6_MEDIA_ONLY",
                       "BESM6_EXTERNAL_SERVICES", "BESM6_NO_HOSTED_MATH"):
            self.assertIn(define, wrapper)
        self.assertIn("mutually exclusive", wrapper)

    def test_default_instantiation_is_unchanged(self):
        wrapper = (RTL / "besm6_xc_wrapper.sv").read_text(encoding="utf-8")
        # Default path still has one of each real service instance.
        self.assertEqual(wrapper.count("besm6_math u_math"), 1)
        self.assertEqual(wrapper.count("besm6_print u_print"), 1)
        self.assertEqual(wrapper.count("besm6_media u_media"), 1)
        # The fine-grained options only tie off the other service.
        self.assertIn("`ifdef BESM6_MEDIA_ONLY", wrapper)
        self.assertIn("`ifdef BESM6_PRINT_ONLY", wrapper)
        # Defaults keep all three instances; parameters and legacy options
        # independently control their elaboration.
        for name in ("MATH", "PRINT", "MEDIA"):
            self.assertIn(f"if (ENABLE_{name} && LEGACY_{name}_ENABLED)", wrapper)

    def test_print_noreal_is_opt_in(self):
        text = (RTL / "besm6_print.sv").read_text(encoding="utf-8")
        text += "\n" + "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted((RTL / "services" / "print").glob("*.svh"))
        )
        self.assertIn("BESM6_PRINT_NO_REAL", text)
        # The default block carries the sequential decimal real engine (the
        # 192-bit combinational dec_scale chain was replaced; see
        # docs/138k-full-machine.md).  Keep the engine and its BCD helper in
        # the source so the default is a real formatter.
        self.assertIn("S_REAL_EXP", text)
        self.assertIn("bcd_add3", text)
        # The opt-in branch replaces the real formats with an unsupported trap.
        pre, sep, post = text.partition("`ifdef BESM6_PRINT_NO_REAL")
        self.assertTrue(sep)
        self.assertIn("S_REAL_EXP", post)
        self.assertIn("unsupported_o <= 1'b1", post)

    def test_disabled_media_does_not_create_implicit_probe_nets(self):
        wrapper = (RTL / "besm6_xc_wrapper.sv").read_text(encoding="utf-8")
        disabled = wrapper.split("begin : g_media_disabled", 1)[1].split("endgenerate", 1)[0]
        # Probe masks are not ports of the wrapper. Assigning to those names
        # here would silently create implicit one-bit nets in permissive tools.
        for name in ("media_valid_mask_o", "media_writable_mask_o",
                     "media_findable_mask_o", "media_slot_owned_mask_o"):
            self.assertNotIn(f"assign {name}", disabled)


class ServiceBuildOptionElaborationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sim = find_iverilog()

    def _compile(self, defines: list[str], top: str, sources: list[Path]):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, _ = self.sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_service_opts_"))
        out = tmp / f"{top}.vvp"
        cmd = [str(iverilog), "-g2012", "-I", str(RTL), "-s", top,
               *defines, "-o", str(out), *[str(p) for p in sources]]
        done = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr[-4000:])

    def test_default_wrapper_elaborates_all_services(self):
        self._compile(
            [], "besm6_xc_wrapper",
            [RTL / "besm6_pkg.sv", RTL / "besm6_rtc.sv", RTL / "besm6_xc_wrapper.sv",
             RTL / "besm6_math.sv", RTL / "besm6_print.sv",
             RTL / "besm6_media.sv"],
        )

    def test_print_only_wrapper_elaborates(self):
        self._compile(
            ["-DBESM6_PRINT_ONLY"], "besm6_print_wrapper_ooc",
            [RTL / "besm6_pkg.sv", SYNTH / "besm6_print_wrapper_ooc.sv",
             RTL / "besm6_rtc.sv", RTL / "besm6_xc_wrapper.sv", RTL / "besm6_print.sv"],
        )

    def test_media_only_wrapper_elaborates(self):
        self._compile(
            ["-DBESM6_MEDIA_ONLY"], "besm6_media_wrapper_ooc",
            [RTL / "besm6_pkg.sv", SYNTH / "besm6_media_wrapper_ooc.sv",
             RTL / "besm6_rtc.sv", RTL / "besm6_xc_wrapper.sv", RTL / "besm6_media.sv"],
        )

    def test_print_only_noreal_wrapper_elaborates(self):
        self._compile(
            ["-DBESM6_PRINT_ONLY", "-DBESM6_PRINT_NO_REAL"],
            "besm6_print_wrapper_ooc",
            [RTL / "besm6_pkg.sv", SYNTH / "besm6_print_wrapper_ooc.sv",
             RTL / "besm6_rtc.sv", RTL / "besm6_xc_wrapper.sv", RTL / "besm6_print.sv"],
        )


if __name__ == "__main__":
    unittest.main()
