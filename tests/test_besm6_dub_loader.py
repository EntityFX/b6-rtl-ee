"""Host image builder + FAT reader/streamer/job-writer prototype tests."""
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
TOOLS = ROOT / "tools"
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"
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


def write_sector_hex(path: Path, image: bytes) -> int:
    """One 4096-bit sector per line; byte 0 must land in rd_data[7:0]."""
    if len(image) % 512:
        image = image + b"\x00" * (512 - len(image) % 512)
    lines = []
    for off in range(0, len(image), 512):
        sector = image[off:off + 512]
        lines.append(sector[::-1].hex())
    path.write_text("\n".join(lines) + "\n", encoding="ascii")
    return len(lines)


def fnv1a(data: bytes) -> int:
    h = 0xCBF29CE484222325
    for b in data:
        h = ((h ^ b) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return h


def build_superfloppy(fat_bits: int, files: list[dl.FatFile],
                      total_sectors: int, spc: int) -> tuple[bytes, dl.FatImage]:
    img = dl.build_fat(files, total_sectors=total_sectors, fat_bits=fat_bits,
                       sectors_per_cluster=spc, reserved=1,
                       root_entries=64 if fat_bits == 16 else 0,
                       num_fats=2, partition_lba=0)
    return dl.fat_image_bytes(img), img


class HostImageTests(unittest.TestCase):
    def test_cosy_job_matches_csharp_fixture_if_available(self):
        csharp = Path(r"C:\projects\besm6.net")
        if not (csharp / "src" / "Besm6.Runtime" / "Besm6.Runtime.csproj").is_file():
            self.skipTest("C# reference repository is not available")
        dotnet = shutil.which("dotnet")
        if not dotnet:
            self.skipTest("dotnet not found")
        tmp = Path(tempfile.mkdtemp(prefix="dub-cs-"))
        try:
            fixture = tmp / "fixture"
            proc = subprocess.run(
                [dotnet, "run", "--project", str(TOOLS / "CSharpBridge"),
                 "--", str(csharp), str(ROOT / "examples" / "assem.dub"),
                 str(fixture), "0"],
                cwd=ROOT, capture_output=True, text=True, timeout=300)
            if proc.returncode != 0:
                self.skipTest(f"C# bridge failed: {proc.stdout[-500:]}{proc.stderr[-500:]}")
            csharp_job = (fixture / "media-drum-1.bin").read_bytes()
            words = dl.dub_job_words(dl.read_dub_lines(ROOT / "examples" / "assem.dub"))
            python_job = dl.simh_bytes(words)
            self.assertEqual(python_job, csharp_job[:len(python_job)],
                             "Python COSY port must match C# job drum prefix")
            self.assertEqual(set(csharp_job[len(python_job):]), {0},
                             "C# job drum tail must be zero padding")
            # And the media map must match the C# disk-24 image byte order.
            cs_disk = (fixture / "media-disk-24.bin").read_bytes()
            cs_le = b"".join(cs_disk[i:i + 6][::-1]
                             for i in range(0, len(cs_disk), 6))
            media = dl.MediaMap()
            dl.media_from_tapes(ROOT / "tapes", media)
            off = dl.DISK_BASE_WORD * 6
            self.assertEqual(media.data[off:off + len(cs_le)], cs_le)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_menu_image_layout_and_fat_roundtrip(self):
        tmp = Path(tempfile.mkdtemp(prefix="dub-menu-"))
        try:
            out = tmp / "out"
            proc = subprocess.run(
                [sys.executable, str(TOOLS / "dub_loader_image.py"), "build",
                 "--dub", str(ROOT / "examples" / "assem.dub"),
                 "--tapes", str(ROOT / "tapes"), "--out", str(out)],
                cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            manifest = json.loads((out / "manifest.json").read_text())
            blob = (out / "sd.img").read_bytes()
            self.assertEqual(manifest["sdImage"]["mediaBaseLba"],
                             dl.MENU_MEDIA_BASE_LBA)
            media_off = dl.MENU_MEDIA_BASE_LBA * 512
            media = blob[media_off:media_off + dl.MEDIA_TOTAL_BYTES]
            job = (out / "job-drum1.le6").read_bytes()
            drum_off = dl.DRUM_WORDS * 6
            self.assertEqual(media[drum_off:drum_off + len(job)], job)
            self.assertEqual(len(media), dl.MEDIA_TOTAL_BYTES)
            # MONSYS disk + physIo clone must be the same little-endian image.
            disk = media[dl.DISK_BASE_WORD * 6:
                         (dl.DISK_BASE_WORD + dl.DISK_WORDS) * 6]
            clone = media[dl.PHYSIO_BASE_WORD * 6:
                          (dl.PHYSIO_BASE_WORD + dl.DISK_WORDS) * 6]
            self.assertEqual(disk, clone)
            self.assertEqual(len(disk), dl.DISK_WORDS * 6)
            # FAT root entries.
            part_lba = manifest["fat"]["partitionLba"]
            boot = blob[part_lba * 512:(part_lba + 1) * 512]
            self.assertEqual(boot[510:512], b"\x55\xAA")
            self.assertEqual(int.from_bytes(boot[11:13], "little"), 512)
            # verify command must see the expected names.
            verify = subprocess.run(
                [sys.executable, str(TOOLS / "dub_loader_image.py"), "verify",
                 "--sd", str(out / "sd.img")],
                cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(verify.returncode, 0, verify.stdout + verify.stderr)
            data = json.loads(verify.stdout)
            # The menu image intentionally carries the original job card as
            # .SRC (since baf006d/arrow-menu); .DUB now means a pre-encoded
            # image to the RTL menu, never raw text.
            self.assertIn("ASSEM.SRC", data["rootEntries"])
            self.assertIn("ASSEM.JOB", data["rootEntries"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_fat32_menu_builds(self):
        tmp = Path(tempfile.mkdtemp(prefix="dub-fat32-"))
        try:
            out = tmp / "out"
            proc = subprocess.run(
                [sys.executable, str(TOOLS / "dub_loader_image.py"), "build",
                 "--dub", str(ROOT / "examples" / "assem.dub"),
                 "--tapes", str(ROOT / "tapes"), "--out", str(out),
                 "--fat-bits", "32", "--sectors-per-cluster", "1"],
                cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            verify = subprocess.run(
                [sys.executable, str(TOOLS / "dub_loader_image.py"), "verify",
                 "--sd", str(out / "sd.img")],
                cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(verify.returncode, 0, verify.stdout + verify.stderr)
            data = json.loads(verify.stdout)
            self.assertIn("ASSEM.JOB", data["rootEntries"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class IcarusLoaderTests(unittest.TestCase):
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

    def _run(self, vvp: Path, args: list[str], timeout: int = 120):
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

    def test_fat16_root_directory_scan(self):
        tmp = Path(tempfile.mkdtemp(prefix="fat16-dir-"))
        try:
            files = [dl.FatFile("ASSEM.DUB", b"A" * 282),
                     dl.FatFile("ASSEM.JOB", b"B" * 240),
                     dl.FatFile("LAYOUT.TXT", b"C" * 100)]
            image, fat = build_superfloppy(16, files, 256, 1)
            hexpath = tmp / "card.hex"
            sectors = write_sector_hex(hexpath, image)
            vvp = tmp / "tb_fat_dir.vvp"
            self._compile("tb_besm6_fat_dir_reader",
                          [RTL / "besm6_sd_sector_buf.sv",
                           RTL / "besm6_fat_dir_reader.sv",
                           TB / "tb_besm6_fat_dir_reader.sv"], vvp)
            for delay in (0, 2):
                run = self._run(vvp, [f"+IMAGE={hexpath}", f"+SECTORS={sectors}",
                                      f"+DELAY={delay}"])
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                self.assertIn("TB_BESM6_FAT_DIR_READER PASS", run.stdout)
                self.assertNotIn("FAT_ERROR", run.stdout)
                names = []
                for line in run.stdout.splitlines():
                    if line.startswith("FAT_ENTRY"):
                        fields = dict(item.split("=", 1)
                                      for item in line.split()[1:])
                        raw = int(fields["name"], 16).to_bytes(11, "little")
                        names.append(raw.decode("ascii").rstrip())
                self.assertIn("ASSEM   DUB", names)
                self.assertIn("ASSEM   JOB", names)
                self.assertIn("LAYOUT  TXT", names)
                self.assertNotIn("BESM6", names)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_fat32_root_directory_scan(self):
        tmp = Path(tempfile.mkdtemp(prefix="fat32-dir-"))
        try:
            files = [dl.FatFile("ASSEM.DUB", b"A" * 282),
                     dl.FatFile("ASSEM.JOB", b"B" * 240)]
            image, fat = build_superfloppy(32, files, 4096, 1)
            hexpath = tmp / "card.hex"
            sectors = write_sector_hex(hexpath, image)
            vvp = tmp / "tb_fat_dir32.vvp"
            self._compile("tb_besm6_fat_dir_reader",
                          [RTL / "besm6_sd_sector_buf.sv",
                           RTL / "besm6_fat_dir_reader.sv",
                           TB / "tb_besm6_fat_dir_reader.sv"], vvp)
            run = self._run(vvp, [f"+IMAGE={hexpath}", f"+SECTORS={sectors}",
                                  "+DELAY=1"])
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn("TB_BESM6_FAT_DIR_READER PASS", run.stdout)
            self.assertIn("fat32=1", run.stdout)
            names = []
            for line in run.stdout.splitlines():
                if line.startswith("FAT_ENTRY"):
                    fields = dict(item.split("=", 1) for item in line.split()[1:])
                    raw = int(fields["name"], 16).to_bytes(11, "little")
                    names.append(raw.decode("ascii").rstrip())
            self.assertIn("ASSEM   DUB", names)
            self.assertIn("ASSEM   JOB", names)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_fat16_file_stream_multi_cluster(self):
        tmp = Path(tempfile.mkdtemp(prefix="fat16-file-"))
        try:
            payload = bytes((i * 37 + 11) & 0xFF for i in range(1436))
            files = [dl.FatFile("ASSEM.JOB", payload)]
            image, fat = build_superfloppy(16, files, 256, 1)
            f = fat.files[0]
            hexpath = tmp / "card.hex"
            sectors = write_sector_hex(hexpath, image)
            fat_lba = fat.reserved
            data_lba = fat.reserved + fat.num_fats * fat.fat_size_sectors + \
                (fat.root_entries * 32 + 511) // 512
            vvp = tmp / "tb_fat_file.vvp"
            self._compile("tb_besm6_fat_file_stream",
                          [RTL / "besm6_sd_sector_buf.sv",
                           RTL / "besm6_fat_file_stream.sv",
                           TB / "tb_besm6_fat_file_stream.sv"], vvp)
            for delay in (0, 3):
                run = self._run(vvp, [
                    f"+IMAGE={hexpath}", f"+SECTORS={sectors}",
                    f"+DELAY={delay}", f"+CLUSTER={f.cluster}",
                    f"+SIZE={len(payload)}", f"+FATLBA={fat_lba}",
                    f"+DATALBA={data_lba}", "+SPC=1", "+FAT32=0"])
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                self.assertIn("TB_BESM6_FAT_FILE_STREAM PASS", run.stdout)
                result = [line for line in run.stdout.splitlines()
                          if line.startswith("FILE_RESULT")][0]
                fields = dict(item.split("=", 1) for item in result.split()[1:])
                self.assertEqual(int(fields["bytes"]), len(payload))
                self.assertEqual(int(fields["fnv"], 16), fnv1a(payload))
                # 1436 bytes over 1-sector clusters means 3 beats.
                self.assertEqual(int(fields["beats"]), 3)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_job_image_writer(self):
        tmp = Path(tempfile.mkdtemp(prefix="job-writer-"))
        try:
            vvp = tmp / "tb_job.vvp"
            self._compile("tb_besm6_job_image_loader",
                          [RTL / "besm6_job_image_loader.sv",
                           TB / "tb_besm6_job_image_loader.sv"], vvp)
            for delay in (0, 2):
                run = self._run(vvp, [f"+DELAY={delay}"])
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                self.assertIn("TB_BESM6_JOB_IMAGE_LOADER PASS", run.stdout)
                self.assertNotIn("JOB_ERROR", run.stdout)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_sector_buffer_512_byte_beat(self):
        """Directed 512-byte beat: stream fill then byte-addressed readback."""
        tmp = Path(tempfile.mkdtemp(prefix="sd-buf-"))
        try:
            vvp = tmp / "tb_buf.vvp"
            self._compile("tb_besm6_sd_sector_buf",
                          [RTL / "besm6_sd_sector_buf.sv",
                           TB / "tb_besm6_sd_sector_buf.sv"], vvp)
            run = self._run(vvp, [])
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn("TB_BESM6_SD_SECTOR_BUF PASS", run.stdout)
            self.assertNotIn("SD_BUF_ERROR", run.stdout)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_sd_spi_init_and_read(self):
        tmp = Path(tempfile.mkdtemp(prefix="sd-spi-"))
        try:
            vvp = tmp / "tb_sd.vvp"
            self._compile("tb_besm6_sd_spi",
                          [RTL / "besm6_sd_spi.sv",
                           TB / "tb_besm6_sd_spi.sv"], vvp)
            run = self._run(vvp, [])
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn("SD_INIT_OK", run.stdout)
            self.assertIn("SD_READ_OK sector=5 bytes=512", run.stdout)
            self.assertIn("TB_BESM6_SD_SPI PASS", run.stdout)
            self.assertNotIn("SD_ERROR", run.stdout)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
