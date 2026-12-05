"""Fast checks for the reproducible menu-boot proof tool.

The full proof is a five-case Icarus simulation and is run explicitly with
``python tools/prove_menu_boot.py all`` (see ``docs/menu-boot-proof.md``).
These unit checks cover the deterministic host side: card construction, the
three job images and the transcript checker.  They do not need a simulator.
"""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))

import prove_menu_boot as pmb  # noqa: E402


class MenuBootProofBuildTests(unittest.TestCase):
    def test_card_images_are_deterministic_and_have_three_jobs(self):
        with tempfile.TemporaryDirectory(prefix="menu-boot-test-") as tmp:
            out = Path(tmp)
            first = pmb.build_all(out)
            second = pmb.build_all(out)

            card3 = first["cards"]["card3"]
            self.assertEqual(card3["jobs"], ["HELLO", "AB", "XYZ"])
            self.assertEqual(card3["fat"]["bits"], 16)
            self.assertEqual(card3["mediaBaseLba"], pmb.BASE_SECTOR)
            self.assertEqual(card3["mediaDrumPageSector"], 640)

            names = [f["name"] for f in card3["fat"]["files"]]
            self.assertEqual(names, ["HELLO.JOB", "AB.JOB", "XYZ.JOB",
                                     "LAYOUT.TXT"])

            for key in ("card0", "card2", "card3"):
                self.assertEqual(first["cards"][key]["sha256"],
                                 second["cards"][key]["sha256"],
                                 f"{key} is not deterministic")

            self.assertEqual(first["cards"]["card3"]["sha256"],
                             "899a526134107e3bfd02c1eb1468546975fef74da8ceba8d069db4f997087e69")

    def test_job_words_and_expected_output(self):
        self.assertEqual(pmb.program_words(bytes([0x2D, 0x42]))[-1],
                         0x2D427A000000)
        self.assertEqual(pmb.program_words(bytes([0x41, 0x42]))[-1],
                         0x41427A000000)
        self.assertEqual(pmb.program_words(bytes([0x58, 0x59, 0x5A]))[-1],
                         0x58595A7A0000)
        self.assertEqual(pmb.expected_output(bytes([0x2D, 0x42])),
                         bytes([0x2D, 0x42, 0xFE]))

    def test_transcript_checker(self):
        base_log = (
            "TB_BESM6_MENU_BOOT PASS\n"
            "MENU_BOOT_CARD words=5\n"
            "MENU_BOOT_MEDIA words=5\n"
            "MENU_BOOT_PROGRAM chars=3 2d 42 fe\n"
        )
        ok = {
            "passed": True, "exitCode": 0, "stdout": base_log,
            "transcript": "MENU 3\r\nSEL  1\r\nLOAD  \r\nDONE  \r\n",
        }
        self.assertEqual(pmb.check_transcript("positive_f1", ok), [])

        bad = dict(ok)
        bad["transcript"] = "MENU 3\r\nSEL  2\r\nLOAD  \r\nDONE  \r\n"
        self.assertTrue(pmb.check_transcript("positive_f1", bad))


if __name__ == "__main__":
    unittest.main()
