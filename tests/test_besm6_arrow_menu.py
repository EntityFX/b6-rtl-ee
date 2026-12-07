"""Lean arrow-key file menu: source and 194-example host checks.

The full 194-entry RTL simulation is the explicit proof tool described in
``docs/arrow-menu.md``.  These checks keep the default suite fast: they verify
the BSRAM list/paging wiring and, when the external examples tree is present,
build the compact 194-entry FAT image and its manifest.
"""
from __future__ import annotations

import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))

import make_tang60b_sd as mk  # noqa: E402

EXAMPLES = Path(os.environ.get("BESM6_EXAMPLES_DIR",
                               r"C:\projects\besm6.net\examples"))


class ArrowMenuSourceTests(unittest.TestCase):
    def test_bsram_list_and_lean_menu(self):
        fl = (RTL / "besm6_file_list.sv").read_text(encoding="utf-8")
        self.assertIn("module besm6_file_list", fl)
        self.assertIn("RECORD_W", fl)
        self.assertIn("mem [0:DEPTH-1]", fl)
        menu = (RTL / "besm6_dub_menu.sv").read_text(encoding="utf-8")
        self.assertIn("besm6_file_list", menu)
        self.assertIn("8'd255", menu)
        self.assertIn("MSG_PAGE", menu)
        self.assertIn("PAGE_MASK", menu)
        self.assertIn("visible_names_o", menu)
        # No per-entry name register array survives in the menu.
        self.assertNotIn("slot_name_q[0:2]", menu)

    def test_arrow_paging_and_video_menu(self):
        key = (RTL / "input" / "besm6_uart_key.sv").read_text(encoding="utf-8")
        for token in ("menu_page_up_o", "menu_page_down_o", "menu_home_o",
                      "menu_end_o", "menu_up_o", "menu_down_o"):
            self.assertIn(token, key)
        ui = (RTL / "besm6_tang_video_ui.sv").read_text(encoding="utf-8")
        for token in ("menu_names_i", "menu_page_i", "menu_active_i",
                      "menu_page_up_o", "menu_end_o"):
            self.assertIn(token, ui)
        video = (RTL / "besm6_video_text.sv").read_text(encoding="utf-8")
        video += "\n" + "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted((RTL / "video").glob("*.svh"))
        )
        for token in ("menu_page_i", "PGUP/PGDN page",
                      "HOME/END first/last", "dec_at3", "menu_attr"):
            self.assertIn(token, video)
        # WIDE128 has 48 rows; the menu row ports must be six bits and the
        # visible framebuffer must be invalidated on a page switch.
        self.assertIn("menu_char(input logic [5:0] row", video)
        self.assertIn("menu_attr(input logic [5:0] row", video)
        self.assertIn("if (row <= 6'd22)", video)
        self.assertIn("6'd22:", video)
        self.assertIn("fb_page_switch", video)
        self.assertTrue((TB / "tb_besm6_video_menu.sv").is_file())
        self.assertTrue((TB / "tb_besm6_menu_194.sv").is_file())

    def test_host_mapping_is_stable(self):
        rels = ["algol.dub", "b/fibonacci.dub",
                "dhrystone-baseline-ftn.dub", "dhrystone-num10-ftn.dub"]
        mapping = mk._dub_83_map(rels)
        self.assertEqual(mapping["algol.dub"], "ALGOL")
        self.assertEqual(mapping["b/fibonacci.dub"], "BFIBON")
        self.assertEqual(mapping["dhrystone-baseline-ftn.dub"], "DHRYB")
        self.assertEqual(mapping["dhrystone-num10-ftn.dub"], "DHRY10")


class Examples194HostTests(unittest.TestCase):
    def setUp(self):
        if not EXAMPLES.is_dir():
            self.skipTest(f"{EXAMPLES} is not present")

    def _opts(self, **kw):
        base = dict(
            examples_dir=EXAMPLES,
            no_media=True,
            base_sector=4096,
            partition_lba=1,
            partition_sectors=4095,
            media_sectors=512,
        )
        base.update(kw)
        return mk.BuildOptions(**base)

    def test_194_entries_manifest_and_free_space(self):
        result = mk.build_image(self._opts())
        info = result.info
        self.assertEqual(info["dubCount"], 194)
        self.assertEqual(sum(1 for n in info["rootEntries"]
                             if n.upper().endswith(".DUB")), 194)
        self.assertIn("MANIFEST.TXT", info["rootEntries"])
        self.assertEqual(info["mediaBaseLba"], 4096)
        self.assertGreater(info["fat"]["freeBytes"], 0)
        self.assertLess(info["fat"]["rootEntriesUsed"],
                        info["fat"]["rootEntries"] + 1)
        self.assertEqual(len(info["jobs"]), 194)
        self.assertEqual(len({j["fatName"] for j in info["jobs"]}), 194)
        self.assertTrue(all(j["fatName"].endswith(".DUB")
                            for j in info["jobs"]))

    def test_default_32mib_image_fits_media_base(self):
        result = mk.build_image(self._opts(
            no_media=True, base_sector=24576, partition_lba=2048,
            partition_sectors=0, media_sectors=0, sd_size_mb=32))
        info = result.info
        self.assertEqual(info["sizeBytes"], 32 * 1024 * 1024)
        self.assertEqual(info["mediaBaseLba"], 24576)
        self.assertEqual(info["dubCount"], 194)
        self.assertGreater(info["fat"]["freeBytes"], 0)
        self.assertLessEqual(info["fat"]["rootEntriesUsed"], 512)


if __name__ == "__main__":
    unittest.main()
