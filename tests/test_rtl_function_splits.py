"""Check text fragments and standalone SD-stream compilation after splitting.

The include fragments remain inside their owning module. These source and
Icarus checks do not replace timing, synthesis or differential verification.
"""
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

from tests.test_besm6_rtl import find_iverilog


ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "sv" / "rtl"
FRAGMENTS = {
    "services/besm6_math.sv": {
        "services/math/besm6_math_arith_functions.svh": ("hb192", "f_scale2"),
        "services/math/besm6_math_elementary_functions.svh": ("b6_to_fp", "b6_exp"),
    },
    "video/besm6_video_text.sv": {
        "video/besm6_video_number_functions.svh": ("hex_digit", "hex_at"),
    },
    "services/besm6_media.sv": {
        "services/media/besm6_media_floor_functions.svh": ("hb41_floor", "b6_floor"),
        "services/media/besm6_media_catalog_functions.svh": ("slot_of", "seq_of"),
        "services/media/besm6_media_addr_functions.svh": ("drum_bank", "m_at"),
        "services/media/besm6_media_lookup_functions.svh": ("find_unit_mask", "disk_word_addr"),
        "services/media/besm6_media_slot_functions.svh": ("slot_owned_by_any", "slot_dirty_by_any"),
    },
    "services/besm6_print.sv": {
        "services/print/besm6_print_bcd_functions.svh": ("bcd_add3", "bcd_high"),
        "services/print/besm6_print_code_functions.svh": ("itm_map", "instr_char"),
        "services/print/besm6_print_decimal_functions.svh": ("pow10_192", "dec_scale"),
    },
    "services/besm6_xc_wrapper.sv": {
        "services/besm6_xc_sys_functions.svh": ("sys63", "alltoiso"),
    },
    "soc/besm6_periph_bridge.sv": {
        "soc/besm6_periph_merge_functions.svh": ("lane_mask", "fault_entry"),
    },
    "video/besm6_video_text.sv": {
        "video/besm6_video_number_functions.svh": ("hex_digit", "hex_at"),
        "video/besm6_video_fb_functions.svh": ("fb_store", "fb_load"),
        "video/besm6_video_pg_functions.svh": ("pg_store", "pg_load"),
        "video/besm6_video_row_functions.svh": ("next_top", "cnext_top"),
        "video/besm6_video_text_functions.svh": ("gost_to_ascii", "term_to_ascii"),
        "video/besm6_video_menu_text_functions.svh": ("text_at", "menu_char"),
        "video/besm6_video_menu_functions.svh": ("menu_attr", "m_at"),
        "video/besm6_video_status_functions.svh": ("status_oct_field", "status_char"),
        "video/besm6_video_debug_functions.svh": ("debug_cpi_char", "debug_char"),
        "video/besm6_video_mem_functions.svh": ("mem_char",),
        "video/besm6_video_palette_functions.svh": ("page_pre_cell", "palette"),
    },
}


class FunctionSplitSourceTests(unittest.TestCase):
    def test_fragments_are_included_once_in_owner(self):
        for owner, fragments in FRAGMENTS.items():
            source = (RTL / owner).read_text(encoding="utf-8")
            owner_dir = (RTL / owner).parent
            # A fragment may itself be included from another fragment in the
            # same layer (for example the *77 tables inside the wrapper FSM).
            layer_text = source + "\n" + "\n".join(
                path.read_text(encoding="utf-8")
                for path in sorted(owner_dir.rglob("*.svh"))
            )
            for relative, names in fragments.items():
                with self.subTest(owner=owner, fragment=relative):
                    self.assertEqual(layer_text.count(f'`include "{relative}"'), 1)
                    fragment = (RTL / relative).read_text(encoding="utf-8")
                    self.assertNotRegex(fragment, r"(?m)^\s*(module|always|always_ff)\b")
                    self.assertNotIn("`ifndef", fragment)
                    for name in names:
                        self.assertRegex(fragment, rf"\b{re.escape(name)}\s*\(")

    def test_stream_engine_has_one_guarded_implementation(self):
        wrapper = (RTL / "storage" / "besm6_sd_spi.sv").read_text(encoding="utf-8")
        stream = (RTL / "storage" / "besm6_sd_spi_stream.sv").read_text(encoding="utf-8")
        self.assertIn('`include "storage/besm6_sd_spi_stream.sv"', wrapper)
        self.assertNotRegex(wrapper, r"(?m)^module\s+besm6_sd_spi_stream\b")
        self.assertEqual(len(re.findall(r"(?m)^module\s+besm6_sd_spi_stream\b", stream)), 1)
        self.assertIn("`ifndef BESM6_SD_SPI_STREAM_SV", stream)
        self.assertIn("`define BESM6_SD_SPI_STREAM_SV", stream)


class SdStreamCompileTests(unittest.TestCase):
    def test_engine_and_wrapper_compile_in_both_orders(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("Icarus not found; set IVERILOG_BIN")
        iverilog, _ = sim
        engine = RTL / "storage" / "besm6_sd_spi_stream.sv"
        wrapper = RTL / "storage" / "besm6_sd_spi.sv"
        cases = (("besm6_sd_spi_stream", [engine]),
                 ("besm6_sd_spi_stream", [wrapper]),
                 ("besm6_sd_spi", [engine, wrapper]),
                 ("besm6_sd_spi", [wrapper, engine]))
        with tempfile.TemporaryDirectory(prefix="besm6_sd_split_") as tmp:
            for index, (top, sources) in enumerate(cases):
                with self.subTest(top=top, sources=[p.name for p in sources]):
                    cmd = [str(iverilog), "-g2012", "-I", str(RTL), "-s", top,
                           "-o", str(Path(tmp) / f"case-{index}.vvp"),
                           *(str(source) for source in sources)]
                    result = subprocess.run(cmd, cwd=ROOT, capture_output=True,
                                            text=True, errors="replace", timeout=60)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
