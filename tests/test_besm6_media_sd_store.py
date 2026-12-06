"""Directed Icarus test for the SD media page cache."""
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
TB = ROOT / "sv" / "tb"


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
        Path("C:/tools/b6-toolchain/iverilog-portable/app/bin"),
        Path("C:/iverilog/bin"),
    ]
    for directory in candidates:
        iverilog = directory / ("iverilog.exe" if os.name == "nt" else "iverilog")
        vvp = directory / ("vvp.exe" if os.name == "nt" else "vvp")
        if iverilog.is_file() and vvp.is_file():
            return iverilog, vvp
    return None


class MediaSdStoreIcarusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = find_iverilog()

    def _require_sim(self):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        return self.sim

    def test_page_load_read_write_flush_and_evict(self):
        iverilog, vvp = self._require_sim()
        out = Path(tempfile.gettempdir()) / "tb_besm6_media_sd_store.vvp"
        cmd = [str(iverilog), "-g2012", "-s", "tb_besm6_media_sd_store",
               "-I", str(RTL), "-o", str(out),
               str(RTL / "besm6_sd_spi.sv"),
               str(RTL / "besm6_media_sd_store.sv"),
               str(TB / "tb_besm6_media_sd_store.sv")]
        compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)
        run = subprocess.run([str(vvp), str(out)], cwd=ROOT,
                             capture_output=True, text=True, timeout=600)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("SD_STORE_INIT_OK", run.stdout)
        self.assertIn("TB_BESM6_MEDIA_SD_STORE PASS", run.stdout)
        self.assertNotIn("SD_STORE_ERROR", run.stdout)

    def test_streaming_read_with_backpressure(self):
        """The byte-stream core must not lose data when the sink stalls."""
        iverilog, vvp = self._require_sim()
        out = Path(tempfile.gettempdir()) / "tb_besm6_sd_spi_stream.vvp"
        cmd = [str(iverilog), "-g2012", "-s", "tb_besm6_sd_spi_stream",
               "-I", str(RTL), "-o", str(out),
               str(RTL / "besm6_sd_spi.sv"),
               str(TB / "tb_besm6_sd_spi_stream.sv")]
        compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)
        run = subprocess.run([str(vvp), str(out)], cwd=ROOT,
                             capture_output=True, text=True, timeout=600)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("SD_STREAM_INIT_OK", run.stdout)
        self.assertIn("TB_BESM6_SD_SPI_STREAM PASS", run.stdout)
        self.assertNotIn("SD_STREAM_ERROR", run.stdout)

    def test_base_sector_is_preserved(self):
        iverilog, vvp = self._require_sim()
        out = Path(tempfile.gettempdir()) / "tb_besm6_media_sd_store_base.vvp"
        cmd = [str(iverilog), "-g2012", "-s", "tb_besm6_media_sd_store_base",
               "-I", str(RTL), "-o", str(out),
               str(RTL / "besm6_sd_spi.sv"),
               str(RTL / "besm6_media_sd_store.sv"),
               str(TB / "tb_besm6_media_sd_store_base.sv")]
        compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)
        run = subprocess.run([str(vvp), str(out)], cwd=ROOT,
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("TB_BESM6_MEDIA_SD_STORE_BASE PASS", run.stdout)
        self.assertNotIn("SD_BASE_ERROR", run.stdout)


if __name__ == "__main__":
    unittest.main()
