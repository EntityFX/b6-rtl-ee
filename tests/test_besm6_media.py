"""Run the directed media bench with small generated sparse fixtures."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from tests.test_besm6_service_fabric import find_iverilog


ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "sv" / "rtl"
TB = ROOT / "sv" / "tb"


def write_sparse(path: Path, words: dict[int, int]) -> None:
    with path.open("w", encoding="ascii", newline="\n") as stream:
        for address, word in sorted(words.items()):
            # The media word is 48 bits; wide fixture literals keep their low
            # 48 bits (the readmemh word width is 48).
            stream.write(f"@{address:05X}\n{word & 0xFFFFFFFFFFFF:012X}\n")


class MediaIcarusTests(unittest.TestCase):
    def test_directed_media(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        with tempfile.TemporaryDirectory(prefix="besm6_media_") as tmp:
            tmp = Path(tmp)
            out = tmp / "media.vvp"
            compiled = subprocess.run(
                [str(iverilog), "-g2012", "-DBESM6_SIM_PRELOAD", "-s", "besm6_media_tb",
                 "-I", str(RTL), "-o", str(out), str(RTL / "besm6_media.sv"),
                 str(TB / "besm6_ram.sv"), str(TB / "besm6_media_mem_sim.sv"),
                 str(TB / "besm6_media_tb.sv")],
                cwd=ROOT, capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            fixtures = {
                "DRUM0": {i: 0xD00000000000 + i for i in range(8)},
                "DRUM1": {32768: 0x2A4E414D4581, 32769: 0x444852595354,
                          32768 + 1024: 0x272927293B9F,
                          32768 + 1179: 0x494C45CA0A0A},
                "DRUM16": {16 * 32768 + 1024: 0x161600000400,
                           16 * 32768 + 2047: 0x1616000007FF},
                "DRUM17": {17 * 32768 + 2048: 0x171700000800,
                           17 * 32768 + 3071: 0x171700000BFF},
                "DISK": {0: 0xEA0000090000, 1: 0xEE7C060C7FC1, 15: 0x00034040F71,
                         1536: 0xB6FBA9D2FC8A, 1537: 0x948BC0090113,
                         1791: 0x00C00001101D, 287 * 1024: 0x83312E864220,
                         287 * 1024 + 256: 0x45206C694354,
                         288 * 1024 - 1: 0xFFFFFF000000},
                # Dynamic catalog slots.  Volume files use absolute indexes in
                # the flat 3-slot disk store (slot s starts at s*294912).
                "VOLUME1": {294912: 0xB39EC0DE0001,
                            294912 + 1: 0xB39EC0DE0002,
                            294912 + 15: 0xB39EC0DE000F},
                "VOLUME2": {2 * 294912: 0x111122223333444,
                            2 * 294912 + 1: 0x111122223333555},
            }
            args = []
            for name, words in fixtures.items():
                image = tmp / f"{name}.hex"
                write_sparse(image, words)
                args.append(f"+{name}={image}")
            run = subprocess.run(
                [str(vvp), str(out), *args, "+DISK_UNIT=24", "+MAP_DRUM=17",
                 "+TAPE_ID=B6FBB3E73009",
                 "+VOLUME1_ID=929CF08636D9", "+VOLUME1_RW=1",
                 "+VOLUME2_ID=111122223333", "+VOLUME2_RW=0",
                 "+FILE_DISC=B2F8E1B00000", "+FILE_NAME=48454C4C4F20",
                 "+FILE_INDEX=1", "+FILE_BUSY_MASK=0010"],
                cwd=ROOT, capture_output=True, text=True, timeout=120,
            )
        output = run.stdout + run.stderr
        self.assertEqual(run.returncode, 0, output)
        self.assertIn("MEDIA_TB PASS", output)
        self.assertNotIn("MEDIA_TB FAIL", output)
        for marker in ("e70_disk_seek_noop", "e70_unmounted_disk_seek_noop",
                       "e70_seek_control_in_memory",
                       "e71_register_relative_output",
                       "e57_floor", "e57_floor_tiny",
                       "e57_assign_m13_88_alias_refused",
                       "e57_delay_noop", "e57_forex_zero",
                       "e70_physio_after_release", "e70_physio_write_after_release",
                       "e57_dynamic_assign_bemsh", "e57_missing_volume_trap",
                       "e57_multi_unit_bemsh", "e57_readonly_write_refused",
                       "e70_physio_independent_after_dynamic_switch",
                       "e57_file_search_ok", "e57_file_search_not_found",
                       "e57_file_search_no_access", "e57_file_open_ok",
                       "e57_file_open_busy", "e57_file_open_no_access",
                       "e57_scratch_ok", "e57_scratch_busy",
                       "e57_file_catalog_missing",
                       "e57_file_open_catalog_missing",
                       "e57_scratch_catalog_missing",
                       "e57_release_volume_refused",
                       "e57_change_status_refused"):
            self.assertIn(marker, output)


if __name__ == "__main__":
    unittest.main()
