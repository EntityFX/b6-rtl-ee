"""Tang board-wrapper integration test for the SD menu loader.

This is the board-facing wrapper (`besm6_tang_sd_menu`) test.  It builds the
same compact MBR/FAT16 card as ``test_besm6_sd_loader.py`` but instantiates the
new wrapper, so the media-facing port, UART pins, ownership/busy status and the
boot-release signal used by the Tang top are exercised together.

The run is a real Icarus simulation of the SPI engines and the media page
cache.  It is not a real-card or board test.
"""
from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"
TOOLS = ROOT / "tools"

# Must match tb_besm6_tang_sd_menu.sv.
BASE_SECTOR = 256
CARD_SECTORS = 1024

sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(TOOLS))
import test_besm6_sd_loader as base  # noqa: E402


class TangSdMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sim = base.find_iverilog()

    def _require_sim(self):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        return self.sim

    def test_wrapper_fat_menu_job_and_handover(self):
        tmp = Path(tempfile.mkdtemp(prefix="tang-sd-menu-"))
        try:
            card_hex, expect_hex, words, manifest = base.build_compact_card(tmp)
            self.assertGreater(words, 0)
            names = [entry["name"].upper() for entry in manifest["files"]]
            self.assertIn("ASSEM.JOB", names)

            iverilog, vvp = self._require_sim()
            out = tmp / "tb_tang_sd_menu.vvp"
            sources = [
                RTL / "besm6_uart.sv",
                RTL / "besm6_uart_key.sv",
                RTL / "besm6_sd_spi.sv",
                RTL / "besm6_sd_sector_buf.sv",
                RTL / "besm6_sd_arbiter.sv",
                RTL / "besm6_fat_dir_reader.sv",
                RTL / "besm6_fat_file_stream.sv",
                RTL / "besm6_job_image_loader.sv",
                RTL / "besm6_media_sd_store.sv",
                RTL / "besm6_file_list.sv",
                RTL / "besm6_dub_menu.sv",
                RTL / "besm6_sd_loader_top.sv",
                RTL / "besm6_tang_sd_menu.sv",
                TB / "tb_besm6_tang_sd_menu.sv",
            ]
            compile_cmd = [str(iverilog), "-g2012",
                           "-s", "tb_besm6_tang_sd_menu",
                           "-I", str(RTL), "-o", str(out),
                           *map(str, sources)]
            proc = subprocess.run(compile_cmd, cwd=ROOT,
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

            run = subprocess.run(
                [str(vvp), str(out),
                 f"+IMAGE={card_hex.as_posix()}",
                 f"+SECTORS={CARD_SECTORS}",
                 f"+EXPECT={expect_hex.as_posix()}",
                 f"+WORDS={words}"],
                cwd=ROOT, capture_output=True, text=True, timeout=900,
            )
            log = run.stdout + run.stderr
            self.assertEqual(run.returncode, 0, log)
            self.assertIn("TB_BESM6_TANG_SD_MENU PASS", log)
            self.assertNotIn("SD_MENU_ERROR", log)
            self.assertIn(f"SD_MENU_CARD words={words}", log)
            self.assertIn(f"SD_MENU_READBACK words={words}", log)

            owner_line = [line for line in log.splitlines()
                          if line.startswith("SD_MENU_OWNER")]
            self.assertTrue(owner_line, log)
            fields = dict(item.split("=", 1)
                          for item in owner_line[0].split()[1:])
            self.assertEqual(int(fields["owner"]), 2,
                             "media store must own the bus after handover")
            self.assertEqual(fields["idle_seen"], "1",
                             "the arbiter must expose an idle owner before load")
            self.assertEqual(fields["busy"], "0",
                             "the menu loader must be idle after handover")
            self.assertGreaterEqual(int(fields["cmd0"]), 3,
                                    "expected a handover re-initialisation")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()


