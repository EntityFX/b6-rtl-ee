"""Host-side contract for the real-.dub menu -> machine harness.

The full run is an Icarus simulation and is started explicitly with
``python tools/prove_menu_job_run.py --out ...``.  These checks cover the
deterministic host side only: the FAT card built from a real ``.dub`` file,
the zeroed drum-1 page, the COSY job image and the MONSYS disk image.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))

import prove_menu_job_run as pmj  # noqa: E402


class MenuJobRunBuildTests(unittest.TestCase):
    def test_assem_card_and_job_image_are_deterministic(self):
        with tempfile.TemporaryDirectory(prefix="menu-job-run-") as tmp:
            out = Path(tmp)
            first = pmj.build_card(
                ROOT / "examples" / "assem.dub", ROOT / "tapes", out)
            second = pmj.build_card(
                ROOT / "examples" / "assem.dub", ROOT / "tapes", out)

            self.assertEqual(first["cardSha256"], second["cardSha256"])
            self.assertEqual(first["jobDrumWords"], 40)
            self.assertEqual(first["mediaPageSector"], 640)
            self.assertEqual(first["jobDrumBe6Sha256"],
                             "b82d5ad24f997c703c637d2e5d1e72d4f136d54dda2e9655a5406d8a6db4ab89")
            self.assertEqual(first["diskSha256"],
                             "e26a2036011bc33a2671b052ea63eaa60b6f577235cfe7080837978d1df1118b")

            # The drum-1 page (sectors 640..651) is zeroed after the host
            # image is built, so a readback can only come from the RTL loader.
            lines = (out / "card.hex").read_text(encoding="ascii").splitlines()
            self.assertEqual(len(lines), pmj.CARD_SECTORS)
            for sector in range(first["mediaPageSector"],
                                first["mediaPageSector"] + 12):
                self.assertEqual(lines[sector], "0" * 1024,
                                 f"sector {sector} is not zeroed")

            # The job image is the host COSY/KOI-7 encoding of assem.dub;
            # it is the same 40-word image the C# JobProgramLoader writes.
            lines = (out / "expect.hex").read_text(
                encoding="ascii").splitlines()
            words = [int(line, 16) for line in lines[1:41]]
            self.assertEqual(words[0], 0x2A4E414D4581)

            manifest = json.loads(
                (out / "host" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["job"]["words"], 40)
            self.assertEqual(manifest["sdImage"]["mediaBaseLba"], 256)


if __name__ == "__main__":
    unittest.main()
