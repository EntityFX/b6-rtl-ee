"""Run the directed media bench with small generated sparse fixtures."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from tests.test_besm6_service_fabric import find_iverilog


ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"


def write_sparse(path: Path, words: dict[int, int]) -> None:
    with path.open("w", encoding="ascii", newline="\n") as stream:
        for address, word in sorted(words.items()):
            # The media word is 48 bits; wide fixture literals keep their low
            # 48 bits (the readmemh word width is 48).
            stream.write(f"@{address:05X}\n{word & 0xFFFFFFFFFFFF:012X}\n")


MEDIA_FIXTURES = {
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
    # the flat disk store (slot s starts at s*294912).
    "VOLUME1": {294912: 0xB39EC0DE0001,
                294912 + 1: 0xB39EC0DE0002,
                294912 + 15: 0xB39EC0DE000F},
    "VOLUME2": {2 * 294912: 0x111122223333444,
                2 * 294912 + 1: 0x111122223333555},
}

MEDIA_PLUSARGS = [
    "+DISK_UNIT=24", "+MAP_DRUM=17", "+TAPE_ID=B6FBB3E73009",
    "+VOLUME1_ID=929CF08636D9", "+VOLUME1_RW=1",
    "+VOLUME2_ID=111122223333", "+VOLUME2_RW=0",
    "+FILE_DISC=B2F8E1B00000", "+FILE_NAME=48454C4C4F20",
    "+FILE_INDEX=1", "+FILE_BUSY_MASK=0010",
]

MEDIA_MARKERS = (
    "e70_disk_seek_noop", "e70_unmounted_disk_seek_noop",
    "e70_seek_control_in_memory",
    "e71_register_relative_output",
    "e57_floor", "e57_floor_tiny",
    "e57_floor_zero", "e57_floor_d40", "e57_floor_d56",
    "e57_floor_dneg_pos", "e57_floor_dneg_neg",
    "e57_floor_sh40_pos", "e57_floor_sh40_neg",
    "e57_floor_sh1_pos", "e57_floor_sh1_neg",
    "e57_floor_neg_int", "e57_floor_p39_pos", "e57_floor_p39_neg",
    "e57_floor_hgt39", "e57_floor_hlt39",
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
    "e57_change_status_refused",
    # File-to-volume binding and bounds.
    "e57_file_bind_open_writable", "e70_file_bind_read",
    "e70_file_bind_write", "e57_file_bind_open_readonly",
    "e57_file_bind_busy", "e57_scratch_bind_ok",
    "e70_scratch_bind_write",
    "e57_file_bind_bad_slot_absent", "e57_file_bind_bad_slot_range",
    "e57_file_bind_bad_zones_zero", "e57_file_bind_bad_zones_high",
    "e57_file_open_bad_unit_23", "e57_file_open_bad_unit_56",
    "e57_scratch_bad_unit_23", "e57_scratch_bad_unit_56",
    "e57_scratch_oversize_refused",
    "e57_file_search_missing_terminator",
    "e57_file_open_missing_terminator",
    "e57_release_file_refused", "e57_release_all_refused",
    # C# semantics: ASSIGN on a mounted unit, lazy E70 mount, wide units,
    # lenient file-zone access and attach notification.
    "e57_assign_diff_id_refused", "e57_assign_same_id_no_rebind",
    "e57_assign_m13_56_refused",
    "e70_unit56_refused",
    "e70_unit38_lazy_mount_zero", "e70_unit38_lazy_write_dropped",
    "e57_release_unit38_lazy",
    "e70_disk_after_release_lazy_zero", "e57_release_lazy_after_disk",
    "e70_file_bind_zone_read_zero", "e70_file_bind_zone_write_dropped",
    "e70_file_bind_readonly_write_dropped",
    "e70_file_bind_readonly_zone_zero", "e70_scratch_zone_zero",
    "e70_file_bind_bad_slot_no_free", "e70_file_bind_bad_zones_no_free",
    "e70_file_released_legacy_lazy_zero", "e57_release_lazy_unit27",
    "e70_file_after_release_lazy_zero", "e57_release_lazy_unit32",
    "e70_scratch_after_release_lazy_zero", "e57_release_lazy_scratch",
    "e57_config_attach_unit", "e57_release_config_unit41",
    "e57_assign_unit40", "e57_assign_unit40_same_id",
    "e57_assign_unit40_diff_id_refused", "e70_unit40_read",
    "e70_unit40_survives_diff_id",
    "e57_assign_unit55", "e70_unit55_read",
    "e57_release_unit40_unit55",
    "e70_unit55_lazy_mount_zero", "e70_unit55_lazy_write_dropped",
    "e57_find_lazy_zero", "e57_release_lazy_unit55",
    "e57_file_open_unit40_ok", "e57_release_file_unit40",
    "e57_assign_unit55_monsys", "e70_unit55_monsys_read",
    "e57_release_unit55_monsys",
    "e57_file_release_unit32",
    # Residual edge cases: C# zone/read-only parity, config detach
    # notification, explicit slot ownership and most-recent id-0 FIND.
    "e70_zone288_zero_read", "e70_zone4095_zero_read",
    "e70_zone288_write_dropped", "e70_disk_read_only_write_dropped",
    "e70_readonly_write_dropped",
    "e57_residual_config_attach", "e57_residual_config_detach_release",
    "e57_residual_find_zero_recent",
    "e57_residual_find_zero_after_release",
    "e57_residual_lazy_overlay_catalog_untouched",
    "e70_residual_lazy38", "e70_residual_lazy39",
    "e57_residual_assign_after_lazy_release",
    "e70_residual_config_readonly_write_dropped",
    # Final slot-ownership, FIND insertion-order and private-image policy.
    "e57_file_ops_release_mounts",
    "e57_ro_volume_write_trap_state",
    "e57_ro_volume_write_unchanged",
    "e57_ro_volume_read_after_trap",
    "e57_readonly_release_ro",
    "e57_find_three_recent",
    "e57_find_fallback_oldest",
    "e57_find_release_nonindexed",
    "e57_find_three_cleared",
    "e57_writable_no_free_refused",
    "e57_writable_no_absent_refused",
    "e57_dirty_source_refused",
    "e57_ro_dirty_source_refused",
    "e57_file_read_writable_slot_refused",
    "e57_file_write_shared_slot_refused",
    "e57_scratch_shared_slot_refused",
    "e57_file_read_ro_shared_ok",
)


def build_fixtures(tmp: Path) -> list[str]:
    args = []
    for name, words in MEDIA_FIXTURES.items():
        image = tmp / f"{name}.hex"
        write_sparse(image, words)
        args.append(f"+{name}={image}")
    return args


class MediaIcarusTests(unittest.TestCase):
    def _run_sim(self, vvp, args, timeout):
        """Run the simulator with a hard limit and a clear abort diagnostic."""
        try:
            run = subprocess.run(
                [str(vvp), *args],
                cwd=ROOT, capture_output=True, text=True, timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            out = (exc.stdout or "") + (exc.stderr or "")
            if isinstance(out, bytes):
                out = out.decode(errors="replace")
            self.fail(
                f"media simulation TIMEOUT after {timeout}s; "
                f"last TB state:\n{out[-4000:]}")
        out = run.stdout + run.stderr
        if run.returncode != 0:
            # 0xFFFFFFFF (-1) is Icarus aborting internally (typically host
            # resource exhaustion), not a normal $finish.  Report the exact
            # code and the last TB lines instead of a bare assertEqual.
            self.fail(
                f"media simulator aborted rc=0x{run.returncode & 0xFFFFFFFF:08X}; "
                f"last TB state:\n{out[-4000:]}")
        return out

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
            output = self._run_sim(
                vvp, [str(out), *build_fixtures(tmp), *MEDIA_PLUSARGS], 300)
        self.assertIn("MEDIA_TB PASS", output)
        self.assertNotIn("MEDIA_TB FAIL", output)
        for marker in MEDIA_MARKERS:
            self.assertIn(marker, output)

    def test_directed_media_extra_slots(self):
        """Parameterized catalog: 5 dense slots and a 22-bit media address."""
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        with tempfile.TemporaryDirectory(prefix="besm6_media_slots_") as tmp:
            tmp = Path(tmp)
            out = tmp / "media_slots.vvp"
            compiled = subprocess.run(
                [str(iverilog), "-g2012", "-DBESM6_SIM_PRELOAD", "-s",
                 "besm6_media_slots_tb", "-I", str(RTL), "-o", str(out),
                 str(RTL / "besm6_media.sv"),
                 str(TB / "besm6_ram.sv"),
                 str(TB / "besm6_media_mem_sim.sv"),
                 str(TB / "besm6_media_tb.sv"),
                 str(TB / "besm6_media_slots_tb.sv")],
                cwd=ROOT, capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            output = self._run_sim(
                vvp, [str(out), *build_fixtures(tmp), *MEDIA_PLUSARGS], 480)
        self.assertIn("MEDIA_TB PASS", output)
        self.assertNotIn("MEDIA_TB FAIL", output)
        for marker in MEDIA_MARKERS:
            self.assertIn(marker, output)
        for marker in ("e57_extra_slot4_assign", "e70_extra_slot4_read",
                       "e57_extra_slot4_find", "e57_extra_slot4_release",
                       "e70_fill_lazy_slot", "e57_release_fill_lazy_slots",
                       "e57_writable_private_copy",
                       "e57_writable_private_slot",
                       "e57_priv_first_copy0",
                       "e57_writable_private_write_a",
                       "e57_writable_private_write_b",
                       "e57_ro_on_writable_copy",
                       "e57_ro_copy_unaffected",
                       "e57_priv_slot2_free",
                       "e57_writable_private_reuse",
                       "e57_writable_private_reuse_slot",
                       "e57_writable_private_reuse_copy0",
                       "e57_writable_dirty_source_make",
                       "e57_writable_dirty_source_refused"):
            self.assertIn(marker, output)


if __name__ == "__main__":
    unittest.main()
