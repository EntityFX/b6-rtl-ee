"""SD bus arbiter and FAT-menu -> media handover integration tests.

The host side uses ``tools/dub_loader_image.py`` to build a compact MBR/FAT16
card.  The drum-1 media page is zeroed before the RTL run, so a successful
readback proves that the loader wrote it through ``besm6_media_sd_store`` rather
than inheriting it from the image.

Two benches are covered:

* ``tb_besm6_sd_arbiter``: directed request/grant, exclusive CS, guarded idle
  cycles and MISO broadcast for the two-client pin arbiter;
* ``tb_besm6_sd_loader_integration``: boot -> FAT scan -> UART F1/Enter ->
  ``*.JOB`` stream -> job drum 1 -> flush -> card handover/re-init -> media
  readback, then a post-handover media write/flush/read.

The integration run is a real Icarus simulation of the SPI byte engines and the
media page cache.  It is not a real-card or board test.
"""
from __future__ import annotations

import json
import os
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

# Must match tb_besm6_sd_loader_integration.sv.
BASE_SECTOR = 256
CARD_SECTORS = 1024

sys.path.insert(0, str(TOOLS))
import dub_loader_image as dl  # noqa: E402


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
    ]
    for directory in candidates:
        iverilog = directory / ("iverilog.exe" if os.name == "nt" else "iverilog")
        vvp = directory / ("vvp.exe" if os.name == "nt" else "vvp")
        if iverilog.is_file() and vvp.is_file():
            return iverilog, vvp
    return None


def write_reversed_sector_hex(path: Path, image: bytes) -> int:
    """One 4096-bit sector per line; byte 0 lands in rd_data[7:0]."""
    assert len(image) % 512 == 0
    lines = [image[off:off + 512][::-1].hex()
             for off in range(0, len(image), 512)]
    path.write_text("\n".join(lines) + "\n", encoding="ascii")
    return len(lines)


def build_compact_card(tmp: Path) -> tuple[Path, Path, int, dict]:
    """Build a small MBR/FAT16 card with the host tool, then trim it.

    The raw media map is normally 11.25 MiB.  This test only touches the
    first media page of drum 1 (page 32 -> 12 sectors), so a 512 KiB prefix is
    enough.  The page is zeroed to force the RTL loader to write it.
    """
    out = tmp / "out"
    proc = subprocess.run(
        [sys.executable, str(TOOLS / "dub_loader_image.py"), "build",
         "--dub", str(ROOT / "examples" / "assem.dub"),
         "--tapes", str(ROOT / "tapes"), "--out", str(out),
         "--layout", "menu",
         "--media-base-lba", str(BASE_SECTOR),
         "--partition-lba", "1", "--partition-sectors", "128",
         "--sectors-per-cluster", "1", "--fat-bits", "16"],
        cwd=ROOT, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise AssertionError(proc.stdout + proc.stderr)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    if manifest["sdImage"]["mediaBaseLba"] != BASE_SECTOR:
        raise AssertionError(f"unexpected media base: {manifest['sdImage']}")

    blob = bytearray((out / "sd.img").read_bytes())
    media_page_sector = BASE_SECTOR + (dl.DRUM_WORDS * 6) // 512
    for sector in range(media_page_sector, media_page_sector + 12):
        blob[sector * 512:(sector + 1) * 512] = b"\x00" * 512
    blob = blob[:CARD_SECTORS * 512]
    if len(blob) != CARD_SECTORS * 512:
        raise AssertionError("host image is shorter than the test card")

    card_hex = tmp / "card.hex"
    sectors = write_reversed_sector_hex(card_hex, bytes(blob))

    job_le = (out / "job-drum1.le6").read_bytes()
    words = [int.from_bytes(job_le[i:i + 6].ljust(6, b"\x00"), "little")
             for i in range(0, len(job_le), 6)]
    expect_hex = tmp / "expect.hex"
    expect_hex.write_text("\n".join(f"{w:012x}" for w in words) + "\n",
                          encoding="ascii")
    return card_hex, expect_hex, len(words), manifest


class SdLoaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sim = find_iverilog()

    def _require_sim(self):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        return self.sim

    def _compile(self, top: str, sources: list[Path], out: Path):
        iverilog, _ = self._require_sim()
        cmd = [str(iverilog), "-g2012", "-s", top, "-I", str(RTL),
               "-o", str(out), *map(str, sources)]
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def _run(self, vvp: Path, args: list[str], timeout: int = 900):
        _, vvpexe = self._require_sim()
        try:
            return subprocess.run([str(vvpexe), str(vvp), *args], cwd=ROOT,
                                  capture_output=True, text=True,
                                  timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            out = (exc.stdout or "")
            err = (exc.stderr or "")
            if isinstance(out, bytes):
                out = out.decode(errors="replace")
            if isinstance(err, bytes):
                err = err.decode(errors="replace")
            self.fail(f"simulation watchdog: {vvp.name} exceeded {timeout}s\n"
                      f"--- last output ---\n{out[-4000:]}{err[-2000:]}")

    def test_arbiter_request_grant_and_idle(self):
        tmp = Path(tempfile.mkdtemp(prefix="sd-arb-"))
        try:
            vvp = tmp / "tb_arb.vvp"
            self._compile("tb_besm6_sd_arbiter",
                          [RTL / "besm6_sd_arbiter.sv",
                           TB / "tb_besm6_sd_arbiter.sv"], vvp)
            run = self._run(vvp, [])
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn("TB_BESM6_SD_ARBITER PASS", run.stdout)
            self.assertNotIn("ARB_ERROR", run.stdout)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_fat_menu_job_load_and_media_handover(self):
        tmp = Path(tempfile.mkdtemp(prefix="sd-int-"))
        try:
            card_hex, expect_hex, words, manifest = build_compact_card(tmp)
            self.assertGreater(words, 0)
            names = [entry["name"].upper() for entry in manifest["files"]]
            self.assertIn("ASSEM.JOB", names)

            vvp = tmp / "tb_int.vvp"
            self._compile("tb_besm6_sd_loader_integration", [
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
                TB / "tb_besm6_sd_loader_integration.sv",
            ], vvp)
            image = card_hex.as_posix()
            expect = expect_hex.as_posix()
            run = self._run(vvp, [
                f"+IMAGE={image}", f"+SECTORS={CARD_SECTORS}",
                f"+EXPECT={expect}", f"+WORDS={words}",
            ])
            out = run.stdout + run.stderr
            self.assertEqual(run.returncode, 0, out)
            self.assertIn("TB_BESM6_SD_LOADER_INTEGRATION PASS", out)
            self.assertNotIn("SD_INT_ERROR", out)
            self.assertIn(f"SD_INT_CARD words={words}", out)
            self.assertIn(f"SD_INT_READBACK words={words}", out)
            owner_line = [line for line in out.splitlines()
                          if line.startswith("SD_INT_OWNER")]
            self.assertTrue(owner_line, out)
            fields = dict(item.split("=", 1) for item in owner_line[0].split()[1:])
            self.assertEqual(int(fields["owner"]), 2,
                             "media store must own the bus after handover")
            self.assertGreaterEqual(int(fields["cmd0"]), 3,
                                    "expected a handover re-initialisation")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()


