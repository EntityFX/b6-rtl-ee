"""Release/area config contract.

The default machine must keep the exact RTL math/print/media services.  The
area config is opt-in via ``BESM6_EXTERNAL_SERVICES`` and must not leak into
the default filelist or tools.
"""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / "sv" / "rtl" / "services" / "besm6_xc_wrapper.sv"
FILELIST = ROOT / "sv" / "rtl" / "besm6_rtl.f"
ROADMAP = ROOT / "docs" / "roadmap.md"


class AreaConfigSourceTests(unittest.TestCase):
    def test_external_services_guard_is_present(self):
        text = WRAPPER.read_text(encoding="utf-8")
        self.assertIn("`ifdef BESM6_EXTERNAL_SERVICES", text)
        self.assertIn("`else", text)
        self.assertIn("`endif  // BESM6_EXTERNAL_SERVICES", text)
        self.assertIn("assign math_trap = 1'b1;", text)
        self.assertIn("assign print_finished_o = 1'b1;", text)
        self.assertIn("assign media_trap = 1'b1;", text)

    def test_default_filelist_keeps_real_services(self):
        text = FILELIST.read_text(encoding="utf-8")
        for name in ("besm6_math.sv", "besm6_print.sv", "besm6_media.sv",
                     "besm6_xc_wrapper.sv"):
            self.assertIn(name, text)
        self.assertNotIn("BESM6_EXTERNAL_SERVICES", text)

    def test_external_services_is_not_defined_by_default(self):
        offenders = []
        me = Path(__file__).resolve()
        for pattern in ("tools/*.py", "tests/*.py", "sv/rtl/**/*.sv",
                        "sv/tb/*.sv", "verilator/*.ps1", "synth/**/*.ps1"):
            for path in ROOT.glob(pattern):
                if path.resolve() == me or path == WRAPPER:
                    continue
                # The wrapper's own guard text is checked above; no other file
                # may define the area switch.
                try:
                    text = path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                if "`define BESM6_EXTERNAL_SERVICES" in text:
                    offenders.append(str(path.relative_to(ROOT)))
        self.assertEqual(offenders, [])

    def test_area_switch_is_documented(self):
        text = ROADMAP.read_text(encoding="utf-8")
        self.assertIn("BESM6_EXTERNAL_SERVICES", text)
        self.assertIn("area/release", text)


if __name__ == "__main__":
    unittest.main()
