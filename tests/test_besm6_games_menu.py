"""Host-only checks for the games menu entry and the KOI-7 АЦПУ decoder.

No Verilator build, no P&R and no full card image: these tests cover

* the copied ``examples/games/*.dub`` sources (2048 included);
* the ``make_card.py`` job list that fills the board-top SD/FAT menu;
* ``tools/koi7_decode.py`` and the ``menu_runner`` decoder selection used by
  ``menu_runner.py``/``menu_gui.py``.

The wire-level SD/menu RTL path stays covered by the existing Icarus tests
(``test_besm6_tang_sd_menu.py``, ``test_besm6_arrow_menu.py``).
"""
from __future__ import annotations

import contextlib
import inspect
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
HYBRID = ROOT / "verilator" / "hybrid"
FPGA_LIKE = ROOT / "verilator" / "fpga_like"
for directory in (TOOLS, HYBRID, FPGA_LIKE):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))

import dub_loader_image as dl  # noqa: E402
import dub_regression as dr  # noqa: E402
import gost_decode  # noqa: E402
import koi7_decode  # noqa: E402
import make_card as mc  # noqa: E402
import menu_runner as mr  # noqa: E402


class GameFilesTests(unittest.TestCase):
    def test_games_are_copied(self):
        for rel in mc.GAME_JOBS:
            path = ROOT / rel
            self.assertTrue(path.is_file(), rel)
            self.assertGreater(path.stat().st_size, 0, rel)

    def test_2048_source_is_the_line_oriented_game(self):
        text = (ROOT / "examples/games/2048.dub").read_text(encoding="utf-8")
        self.assertIn("program game2048", text)
        self.assertIn("write (54,", text)
        self.assertIn("read (54,", text)
        self.assertIn("*execute", text)
        self.assertIn("Commands: W=up", text)

    def test_games_stay_out_of_the_batch_runner(self):
        self.assertNotIn("examples/games/2048.dub", mr.DEFAULT_JOBS)
        for rel in mc.GAME_JOBS:
            self.assertNotIn(rel, mr.DEFAULT_JOBS)
        self.assertEqual(mc.DEFAULT_JOBS,
                         mc.GAME_JOBS + mc.BASE_JOBS)
        self.assertEqual(len(mc.BASE_JOBS), 13)


class MakeCardSelectionTests(unittest.TestCase):
    def test_default_card_has_games_and_2048(self):
        jobs = mc.select_jobs(None, "", include_games=True)
        self.assertEqual(jobs, mc.DEFAULT_JOBS)
        self.assertEqual(jobs[0], "examples/games/2048.dub")
        self.assertEqual(jobs[:9], mc.GAME_JOBS)
        self.assertEqual(jobs[-13:], mc.BASE_JOBS)
        self.assertIn("examples/games/2048.dub", jobs)

    def test_no_games_keeps_the_13_examples(self):
        jobs = mc.select_jobs(None, "", include_games=False)
        self.assertEqual(jobs, mc.BASE_JOBS)
        self.assertNotIn("examples/games/2048.dub", jobs)

    def test_explicit_jobs_override_the_defaults(self):
        self.assertEqual(
            mc.select_jobs("examples/games/2048.dub", "", include_games=True),
            ["examples/games/2048.dub"])
        self.assertEqual(
            mc.select_jobs(None, "a.dub, b.dub", include_games=True),
            ["a.dub", "b.dub"])

    def test_list_jobs_cli_needs_no_output_directory(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = mc.main(["--list-jobs"])
        self.assertEqual(rc, 0)
        listed = out.getvalue().splitlines()
        self.assertEqual(listed, mc.DEFAULT_JOBS)

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = mc.main(["--list-jobs", "--no-games"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue().splitlines(), mc.BASE_JOBS)

    def test_fat_name_for_2048(self):
        # dub_loader_image derives the 8.3 name from the stem: digits are kept.
        self.assertEqual(dl.job_fat_name("2048"), "2048")
        self.assertEqual(f"{dl.job_fat_name('2048')}.JOB", "2048.JOB")
        self.assertEqual(dl.job_fat_name("adventure1"), "ADVENTUR")


class DubRegressionDiscoveryTests(unittest.TestCase):
    def test_games_excluded_from_unfiltered_batch(self):
        jobs = dr.discover_jobs("examples/**/*.dub", [], [])
        rel = [path.relative_to(ROOT).as_posix() for path in jobs]
        self.assertIn("examples/assem.dub", rel)
        self.assertFalse(any(name.startswith("examples/games/")
                             for name in rel), rel)
        self.assertEqual(len(rel), 13)

    def test_explicit_only_still_selects_the_game(self):
        jobs = dr.discover_jobs("examples/**/*.dub", ["2048"], [])
        rel = [path.relative_to(ROOT).as_posix() for path in jobs]
        self.assertEqual(rel, ["examples/games/2048.dub"])


class Koi7DecoderTests(unittest.TestCase):
    def test_ascii_range_is_identity(self):
        self.assertEqual(koi7_decode.decode_bytes(b"2048 FOR BESM-6"),
                         "2048 FOR BESM-6")
        self.assertEqual(koi7_decode.decode_bytes(b"W/A/S/D/Q: 0123456789"),
                         "W/A/S/D/Q: 0123456789")

    def test_crlf_becomes_one_newline(self):
        # The machine emits uppercase Latin; lowercase ASCII bytes would be the
        # KOI-7 Cyrillic block (covered separately).
        self.assertEqual(
            koi7_decode.decode_bytes(b"SCORE: 10\r\nMOVES: 2\r\n"),
            "SCORE: 10\nMOVES: 2\n")

    def test_cyrillic_block(self):
        # KOI-7 0x61/0x62 are Cyrillic A/B, not ASCII a/b.
        self.assertEqual(koi7_decode.decode_bytes(b"\x61\x62"),
                         "\u0410\u0411")

    def test_print_markers_and_padding(self):
        self.assertEqual(koi7_decode.decode_bytes(b"A\xfeB"), "A\nB")
        self.assertEqual(koi7_decode.decode_bytes(b"A\xfdB"), "A\fB")
        self.assertEqual(koi7_decode.decode_bytes(b"A\x00B"), "AB")

    def test_unknown_byte_is_visible(self):
        self.assertEqual(koi7_decode.decode_bytes(b"A\xffB"),
                         "A\ufffdB")
        self.assertEqual(koi7_decode.decode_bytes(b"A\x01B"),
                         "A\ufffdB")

    def test_detect_encoding(self):
        self.assertEqual(koi7_decode.detect_encoding(b"AB\xfeCD"), "gost")
        self.assertEqual(koi7_decode.detect_encoding(b"AB\xfdCD"), "gost")
        self.assertEqual(koi7_decode.detect_encoding(b"FOR BESM\r\n"), "koi7")
        self.assertEqual(koi7_decode.detect_encoding(b"FOR BESM"), "koi7")
        # No space, no LF/CR, no *64 marker: keep the old GOST default.
        self.assertEqual(koi7_decode.detect_encoding(b"ABCD"), "gost")


class MenuRunnerDecoderTests(unittest.TestCase):
    def test_render_chr_keeps_gost_default(self):
        default = inspect.signature(mr.render_chr).parameters["decode"].default
        self.assertEqual(default, "gost")

    def test_gost_mode_unchanged(self):
        # GOST 0x0F = space, 0x00 = '0', 0xFE = newline.
        self.assertEqual(mr.decode_chr_text(b"\x0f\x00\xfe", "gost"),
                         (" 0\n", "gost"))

    def test_koi7_mode(self):
        self.assertEqual(mr.decode_chr_text(b"FOR BESM\r\n", "koi7"),
                         ("FOR BESM\n", "koi7"))

    def test_auto_mode_picks_per_stream(self):
        self.assertEqual(mr.decode_chr_text(b"FOR BESM\r\n", "auto"),
                         ("FOR BESM\n", "koi7"))
        data = b"-B\xfe"
        self.assertEqual(mr.decode_chr_text(data, "auto"),
                         (gost_decode.decode_bytes(data), "gost"))

    def test_unknown_mode_rejected(self):
        with self.assertRaises(ValueError):
            mr.decode_chr_text(b"x", "latin1")

    def test_2048_banner_decodes_and_renders(self):
        # The COSY encoder stores lowercase Latin as uppercase KOI-7, so this is
        # the actual byte stream shape the game produces.
        lines = [
            " 2048 for BESM-6",
            " Commands: W=up A=left S=down D=right Q=quit",
            "",
            " Score: 0  Moves: 0",
            " Move (W/A/S/D/Q): ",
        ]
        stream = b"".join(dl.utf8_to_koi7(line) + b"\n" for line in lines)
        text, mode = mr.decode_chr_text(stream, "auto")
        self.assertEqual(mode, "koi7")
        self.assertIn("2048 FOR BESM-6", text)
        self.assertIn("COMMANDS: W=UP A=LEFT", text)
        self.assertIn("SCORE: 0", text)
        self.assertNotIn("\ufffd", text)

        try:
            from PIL import Image  # noqa: F401
        except ImportError:  # pragma: no cover - host without Pillow
            self.skipTest("Pillow is not installed")
        with tempfile.TemporaryDirectory(prefix="koi7-render-") as tmp:
            chr_path = Path(tmp) / "rtl-output.chr"
            chr_path.write_bytes(stream)
            try:
                png, rendered = mr.render_chr(chr_path, Path(tmp) / "out.png",
                                              decode="koi7")
            except OSError as exc:  # Consolas is Windows-only
                self.skipTest(f"render_chr unavailable: {exc}")
            self.assertTrue(png.is_file())
            self.assertGreater(png.stat().st_size, 0)
            self.assertEqual(rendered, text)


class MenuGuiDecodeTests(unittest.TestCase):
    def test_decode_selector_covers_the_runner_modes(self):
        try:
            import menu_gui as mg
        except ImportError as exc:  # pragma: no cover - no Tk on this host
            self.skipTest(f"tkinter unavailable: {exc}")
        self.assertEqual(set(mg.DECODE_LABELS.values()),
                         set(mr.DECODE_CHOICES))
        self.assertEqual(mg.DECODE_LABELS[mg.DEFAULT_DECODE], "gost")
        default = inspect.signature(mg.App.__init__).parameters["decode"].default
        self.assertEqual(default, mg.DEFAULT_DECODE)


if __name__ == "__main__":
    unittest.main()
