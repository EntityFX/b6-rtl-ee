"""Directed tests for the raw SIMH drum image loader.

The OS Dubna DD helper reads ``drum 10 zone 00`` (controller 1 / dubdrum1)
into memory ``076000..077777`` and then compares the last word with the
sentinel at ``00405``.  The harness must load the full raw ``.bin`` image
(8-byte little-endian words with the parity byte in bits 48..63), not only the
35-zone ``dd-drum25`` extract.
"""
from __future__ import annotations

import struct
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot

RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"

sys.path.insert(0, str(ROOT / "tools"))
import rtl_sim  # noqa: E402

ZONES = 256
ZONE_WORDS = 1032


class OsMediaSourceTests(unittest.TestCase):
    def test_media_has_raw_bin_loader(self) -> None:
        media = (TB / "besm6_os_media.sv").read_text(encoding="utf-8")
        self.assertIn("task automatic load_bin", media)
        self.assertIn("$fread", media)
        # The .bin is little-endian; the parity byte must be dropped.
        self.assertIn("word64[23:16]", media)

    def test_boot_tb_loads_full_drums(self) -> None:
        tb = (ROOT / "sv" / "tb" / "tb_besm6_os_boot.sv").read_text(
            encoding="utf-8")
        self.assertIn("DRUM1_BIN", tb)
        self.assertIn("DRUM2_BIN", tb)
        self.assertIn("u_media.load_bin(0", tb)
        self.assertIn("u_media.load_bin(1", tb)


@unittest.skipUnless(rtl_sim.locate_simulator() is not None,
                     "iverilog/vvp not found; install Icarus")
class OsMediaDirectedTests(unittest.TestCase):
    def test_load_bin_little_endian_and_parity(self) -> None:
        iverilog, vvp = rtl_sim.locate_simulator()
        z0_w0 = 0x0000_1234_5678_9ABC
        z0_p0 = 0x0000_D78C_0DE1_2345
        z28_p0 = 0x0000_ABCD_EF01_2345
        hdr0 = 0x0000_AAAABBBBCCCC

        with tempfile.TemporaryDirectory(prefix="besm6_media_") as tmp:
            tmp_path = Path(tmp)
            bin_path = tmp_path / "drum.bin"
            # 29 zones so zone 28 is present; the loader stops at EOF.
            words = [0x0000_0000_0000_0001] * (29 * ZONE_WORDS)
            # SIMH images carry parity in the high byte (0x01 here).
            def put(i: int, v: int) -> None:
                words[i] = (v & 0xFFFF_FFFF_FFFF) | (1 << 48)
            put(0 * ZONE_WORDS + 0, hdr0)
            put(0 * ZONE_WORDS + 8 + 0, z0_w0)
            put(0 * ZONE_WORDS + 8 + 1023, z0_p0)
            put(28 * ZONE_WORDS + 8 + 1023, z28_p0)
            with bin_path.open("wb") as f:
                f.write(b"".join(struct.pack("<Q", w) for w in words))

            vvp_path = tmp_path / "os_media.vvp"
            compile_cmd = [
                str(iverilog), "-g2012", "-s", "besm6_os_media_tb",
                "-I", str(RTL), "-o", str(vvp_path),
                str(TB / "besm6_os_media.sv"),
                str(TB / "besm6_os_media_tb.sv"),
            ]
            compiled = subprocess.run(compile_cmd, cwd=ROOT,
                                      capture_output=True, text=True,
                                      timeout=120)
            self.assertEqual(compiled.returncode, 0,
                             compiled.stdout + compiled.stderr)

            run = subprocess.run(
                [str(vvp), str(vvp_path), f"+BIN={bin_path}", "+BANK=0"],
                cwd=ROOT, capture_output=True, text=True, timeout=120)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            m = re.search(r"MEDIA_TEST DONE (.*)", run.stdout)
            self.assertIsNotNone(m, run.stdout)
            line = m.group(1)

            def field(name: str) -> int:
                mm = re.search(rf"\b{name}=([0-9a-f]+)", line)
                self.assertIsNotNone(mm, line)
                return int(mm.group(1), 16)

            self.assertEqual(field("z0w0"), z0_w0, line)
            self.assertEqual(field("z0w1023"), z0_p0, line)
            self.assertEqual(field("z28w1023"), z28_p0, line)
            self.assertEqual(field("hdr0"), hdr0, line)


if __name__ == "__main__":
    unittest.main()
