"""Тесты инструмента образов OS Dubna.

Синтетические тесты всегда выполняются.  Проверки реальных образов
пропускаются, если каталог ``C:\\projects\\os-dubna\\BUILD\\data\\base``
(или ``OSDUBNA_IMAGES``) недоступен.
"""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest

from tools import osdubna_images as oi


IMAGE_DIR = oi.DEFAULT_IMAGE_DIR
DRUM = IMAGE_DIR / "dubdrum2.bin"
DISK9 = IMAGE_DIR / "disk9.bin"
DISK11 = IMAGE_DIR / "disk11.bin"
HAVE_REAL = DRUM.is_file() and DISK9.is_file() and DISK11.is_file()


def zone_bytes(header: list[int] | None = None,
               data: list[int] | None = None) -> bytes:
    header = list(header or [])
    data = list(data or [])
    header += [0] * (oi.HEADER_WORDS - len(header))
    data += [0] * (oi.DATA_WORDS - len(data))
    return struct.pack(f"<{oi.HEADER_WORDS}Q", *header) + \
        struct.pack(f"<{oi.DATA_WORDS}Q", *data)


def image_bytes(zones: list[bytes]) -> bytes:
    return b"".join(zones)


def make_image(path: Path, zones: int, fill: dict[int, bytes] | None = None) -> Path:
    fill = fill or {}
    path.write_bytes(image_bytes([fill.get(i, zone_bytes()) for i in range(zones)]))
    return path


class HexTests(unittest.TestCase):
    def test_format_hex_is_readmemh(self):
        text = oi.format_hex([0x1, oi.MASK48], base=0x8000)
        self.assertEqual(text.splitlines()[0], "@008000")
        self.assertEqual(text.splitlines()[1], "000000000001")
        self.assertEqual(text.splitlines()[2], "FFFFFFFFFFFF")
        base, words = oi.parse_hex_text(text)
        self.assertEqual(base, 0x8000)
        self.assertEqual(words, [1, oi.MASK48])

    def test_format_hex_strips_tags_and_uses_48_bits(self):
        text = oi.format_hex([(5 << 48) | 0x55, oi.MASK48 | (3 << 48)])
        self.assertEqual(text.splitlines()[1], "000000000055")
        self.assertEqual(text.splitlines()[2], "FFFFFFFFFFFF")

    def test_bad_hex_line_is_an_error(self):
        with self.assertRaises(oi.ImageError):
            oi.parse_hex_text("@000000\nzzzz\n")


class CollectionTests(unittest.TestCase):
    def test_45_bit_comb_roundtrip(self):
        values = [0, 1, 0o3740, (1 << 45) - 1,
                  0o1234567012345 & oi.MASK45]
        for value in values:
            self.assertEqual(oi.spread(oi.collect(value)), value)

    def test_track_header_decode(self):
        zone = 0o35  # 29: страница монитора
        track = 1
        track_index = zone * 2 + track
        cylinder, head = divmod(track_index, 10)
        iaksa = (cylinder << 20) | (head << 16)
        source_header = [
            0o7404000000000000 | (iaksa << 8),
            0o3740,
            0o0400000000037777 | (iaksa << 14),
            oi.MASK48,
        ]
        stored = [oi.collect(word & oi.MASK48) for word in source_header]
        decoded = oi.decode_track_header(stored)
        self.assertTrue(decoded.valid, decoded.reason)
        self.assertEqual(decoded.cylinder, cylinder)
        self.assertEqual(decoded.head, head)
        self.assertEqual(decoded.zone, zone)
        self.assertEqual(decoded.track, track)
        self.assertEqual(decoded.iaksa, iaksa)

    def test_random_header_is_invalid(self):
        decoded = oi.decode_track_header([0, 0, 0, 0])
        self.assertFalse(decoded.valid)


class ImageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_parse_drum_zone_and_strip_tags(self):
        header = [1, 2, (3 << 48) | 4, 5, 6, 7, 8]
        data = [(1 << 48) | 0xABC, 0xDEF, oi.MASK48 | (2 << 48)]
        path = self.root / "drum.bin"
        path.write_bytes(zone_bytes(header, data))
        image = oi.ZoneImage(path, kind="drum")
        self.assertEqual(image.zone_count, 1)
        self.assertEqual(image.sha256, oi.sha256_file(path))
        zone = image.zone(0)
        self.assertEqual(zone.header, (1, 2, 4, 5, 6, 7, 8, 0))
        self.assertEqual(zone.header_raw[2], (3 << 48) | 4)
        self.assertEqual(zone.words[:3], (0xABC, 0xDEF, oi.MASK48))
        self.assertEqual(image.data_words(0, 1)[:3], [0xABC, 0xDEF, oi.MASK48])

    def test_size_detection_and_geometry(self):
        drum = make_image(self.root / "drum.bin", oi.DRUM_ZONES)
        self.assertEqual(oi.ZoneImage(drum).kind, "drum")
        oi.ZoneImage(drum).require_geometry()
        disk = make_image(self.root / "disk.bin", oi.DISK_ZONES)
        self.assertEqual(oi.ZoneImage(disk).kind, "disk")
        oi.ZoneImage(disk).require_geometry()

    def test_bad_size_and_explicit_short_geometry(self):
        bad = self.root / "bad.bin"
        bad.write_bytes(b"x" * 100)
        with self.assertRaises(oi.ImageError):
            oi.ZoneImage(bad)
        short = make_image(self.root / "short.bin", 1)
        image = oi.ZoneImage(short, kind="drum")
        with self.assertRaises(oi.ImageError):
            image.require_geometry()

    def test_zone_bounds(self):
        image = oi.ZoneImage(make_image(self.root / "short.bin", 4), kind="drum")
        with self.assertRaises(oi.ImageError):
            image.zone(4)
        with self.assertRaises(oi.ImageError):
            image.data_words(3, 2)
        with self.assertRaises(oi.ImageError):
            list(image.iter_zones(-1, 1))

    def test_disk_logical_preblocks(self):
        self.assertEqual(oi.disk_logical_to_physical(0), 4)
        self.assertEqual(oi.disk_logical_to_physical(0o35), 4 + 29)
        with self.assertRaises(oi.ImageError):
            oi.disk_logical_to_physical(-1)

    def test_drum_mapping(self):
        self.assertEqual(oi.drum_zone_base(25), 0o240)
        self.assertEqual(oi.drum_zone_base(25), 160)
        self.assertEqual(oi.drum_zone_base(20), 0)
        self.assertEqual(oi.drum_zone_base(21), 32)
        with self.assertRaises(oi.ImageError):
            oi.drum_zone_base(19)

    def test_disk11_mapping(self):
        self.assertEqual(oi.disk11_physical("12", 0), 4)
        self.assertEqual(oi.disk11_physical("37", 0), 428)
        with self.assertRaises(oi.ImageError):
            oi.disk11_physical("12", oi.DISK11_REEL_ZONES)

    def test_export_range_and_summary(self):
        data = [0x11, 0x22, 0x33]
        path = make_image(self.root / "drum.bin", oi.DRUM_ZONES, {
            160: zone_bytes(data=data),
            161: zone_bytes(data=data),
        })
        image = oi.ZoneImage(path)
        out = self.root / "out.hex"
        item = oi.export_range(image, 160, 2, out, base=0x100)
        self.assertEqual(item["words"], 2048)
        self.assertEqual(item["source_zone_start"], 160)
        self.assertEqual(item["source_zone_end"], 161)
        self.assertEqual(item["sha256"], oi.sha256_file(out))
        base, words = oi.parse_hex_text(out.read_text(encoding="ascii"))
        self.assertEqual(base, 0x100)
        self.assertEqual(words[:3], [0x11, 0x22, 0x33])
        self.assertEqual(words[1024:1027], [0x11, 0x22, 0x33])

    def test_cli_export_logical_space(self):
        path = make_image(self.root / "disk.bin", oi.DISK_ZONES, {
            4 + 0o40: zone_bytes(data=[0xCC]),
        })
        out = self.root / "logical.hex"
        with contextlib.redirect_stdout(io.StringIO()):
            code = oi.main(["export-hex", str(path), "--start", "0o40",
                            "--count", "1", "--space", "logical",
                            "--out", str(out)])
        self.assertEqual(code, 0)
        base, words = oi.parse_hex_text(out.read_text(encoding="ascii"))
        self.assertEqual(base, 0)
        self.assertEqual(words[0], 0xCC)

    def test_export_out_of_range(self):
        image = oi.ZoneImage(make_image(self.root / "short.bin", 4), kind="drum")
        with self.assertRaises(oi.ImageError):
            oi.export_range(image, 3, 2, self.root / "out.hex")

    def test_presets_are_consistent(self):
        self.assertEqual(oi.PRESETS["dd-drum25"].start, 0o240)
        self.assertEqual(oi.PRESETS["dd-drum25"].count, 35)
        self.assertEqual(oi.PRESETS["dd-drum25-32"].count, 32)
        self.assertEqual(oi.PRESETS["ms-drum21"].start, 0)
        self.assertEqual(oi.PRESETS["ms-drum22"].start, 0o40)
        self.assertIn("disk11-lib2", oi.PRESETS)
        self.assertNotIn("disk11-lib6", oi.PRESETS)  # 0o650 = конец среза
        disk = oi.ZoneImage(make_image(self.root / "disk.bin", oi.DISK_ZONES))
        start, count = oi.preset_range(disk, oi.PRESETS["ms-drum22"])
        self.assertEqual((start, count), (4 + 0o40, 32))

    def test_cli_export_preset(self):
        path = make_image(self.root / "drum.bin", oi.DRUM_ZONES, {
            160: zone_bytes(data=[0xAA]),
        })
        out = self.root / "cli.hex"
        with contextlib.redirect_stdout(io.StringIO()):
            code = oi.main(["export-hex", str(path), "--preset", "dd-drum25",
                            "--out", str(out)])
        self.assertEqual(code, 0)
        base, words = oi.parse_hex_text(out.read_text(encoding="ascii"))
        self.assertEqual(base, 0)
        self.assertEqual(len(words), 35 * oi.DATA_WORDS)
        self.assertEqual(words[0], 0xAA)

    def test_cli_errors_return_2(self):
        out = self.root / "x.hex"
        with contextlib.redirect_stderr(io.StringIO()):
            code = oi.main(["export-hex", str(self.root / "nope.bin"),
                            "--start", "0", "--count", "1", "--out", str(out)])
        self.assertEqual(code, 2)


class BootExtractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def build_sources(self, dd_zones: int = 35) -> tuple[Path, Path]:
        drum_fill = {
            160 + i: zone_bytes(header=[0x1000 + i], data=[0xAA00 + i])
            for i in range(dd_zones)
        }
        drum = make_image(self.root / "dubdrum2.bin", oi.DRUM_ZONES, drum_fill)
        disk_fill = {
            4 + i: zone_bytes(header=[0x2000 + i], data=[0xBB00 + i])
            for i in range(64)
        }
        disk = make_image(self.root / "disk9.bin", oi.DISK_ZONES, disk_fill)
        return drum, disk

    def test_boot_extract_manifest_and_hex(self):
        drum, disk = self.build_sources()
        out = self.root / "l1"
        manifest = oi.boot_extract(drum, disk, out)
        self.assertEqual(manifest["schema"], "osdubna-l1-boot-v1")
        self.assertEqual(manifest["boot"]["drum"], 25)
        self.assertEqual(manifest["boot"]["drum_file_zone_decimal"], 160)
        self.assertEqual(manifest["boot"]["dd_zones"], 35)
        self.assertEqual({item["role"] for item in manifest["artifacts"]},
                         {"dd-drum25", "ms-drum21", "ms-drum22"})
        paths = {item["role"]: Path(item["file"]) for item in manifest["artifacts"]}
        _, dd_words = oi.parse_hex_text(paths["dd-drum25"].read_text(encoding="ascii"))
        _, ms21 = oi.parse_hex_text(paths["ms-drum21"].read_text(encoding="ascii"))
        _, ms22 = oi.parse_hex_text(paths["ms-drum22"].read_text(encoding="ascii"))
        self.assertEqual(len(dd_words), 35 * oi.DATA_WORDS)
        self.assertEqual(len(ms21), 32 * oi.DATA_WORDS)
        self.assertEqual(len(ms22), 32 * oi.DATA_WORDS)
        self.assertEqual(dd_words[0], 0xAA00)
        self.assertEqual(ms21[0], 0xBB00)
        self.assertEqual(ms22[0], 0xBB00 + 32)
        manifest_path = Path(manifest["manifestPath"])
        self.assertTrue(manifest_path.is_file())
        on_disk = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(on_disk["boot"]["entry_octal"], "1000")

    def test_boot_extract_32_zone_option(self):
        drum, disk = self.build_sources(32)
        manifest = oi.boot_extract(drum, disk, self.root / "l1", dd_zones=32)
        self.assertEqual(manifest["boot"]["dd_zones"], 32)
        item = next(x for x in manifest["artifacts"] if x["role"] == "dd-drum25")
        self.assertEqual(item["words"], 32 * oi.DATA_WORDS)
        self.assertEqual(item["source_zone_end"], 160 + 31)

    def test_bad_option(self):
        drum, disk = self.build_sources()
        with self.assertRaises(oi.ImageError):
            oi.boot_extract(drum, disk, self.root / "l1", dd_zones=33)


@unittest.skipUnless(HAVE_REAL, f"нет реальных образов в {IMAGE_DIR}")
class RealImageTests(unittest.TestCase):
    def test_sizes_and_geometry(self):
        for path, kind, zones in ((DRUM, "drum", oi.DRUM_ZONES),
                                  (DISK9, "disk", oi.DISK_ZONES),
                                  (DISK11, "disk", oi.DISK_ZONES)):
            image = oi.ZoneImage(path)
            self.assertEqual(image.kind, kind)
            self.assertEqual(image.zone_count, zones)
            image.require_geometry()
            self.assertEqual(len(image.data), zones * oi.ZONE_BYTES)

    def test_dd_drum25_zone_and_base(self):
        image = oi.ZoneImage(DRUM)
        base = oi.drum_zone_base(oi.DD_DRUM)
        self.assertEqual(base, 0o240)
        # В образе обе половины: 0o240 — чистая копия ДД, первая половина
        # могла быть изменена работой системы.
        for i in range(35):
            self.assertGreater(image.zone(base + i).nonzero_words, 0,
                               f"пустая зона ДД {i}")
        zone0 = image.zone(base)
        self.assertNotEqual(zone0.data_raw[0], 0)
        self.assertEqual(zone0.words[0], 0)
        self.assertEqual(zone0.words[1], 0o73706)

    def test_ms_octal_mapping_gap_and_monitor_page(self):
        image = oi.ZoneImage(DISK9)
        # 0o34 (28) — свободный промежуток между динамической и статической
        # частями; он действительно пуст, что подтверждает восьмеричную карту.
        gap = image.zone(oi.disk_logical_to_physical(0o34))
        self.assertEqual(gap.nonzero_words, 0)
        page = image.zone(oi.disk_logical_to_physical(oi.MS_MONITOR_PAGE_ZONE))
        self.assertGreater(page.nonzero_words, 0)
        self.assertNotEqual(page.data_raw[0] >> 48, 0)
        # Барабаны 21 и 22: все зоны, кроме свободной 0o34, непусты.
        for start, drum in ((0, 21), (0o40, 22)):
            physical = oi.disk_logical_to_physical(start)
            nonempty = sum(1 for i in range(32)
                           if image.zone(physical + i).nonzero_words)
            self.assertGreaterEqual(nonempty, 30, f"барабан {drum}")

    def test_disk_preblocks_and_disk11_reels(self):
        disk9 = oi.ZoneImage(DISK9)
        disk11 = oi.ZoneImage(DISK11)
        for image in (disk9, disk11):
            for zone_index in range(4):
                self.assertGreater(image.zone(zone_index).nonzero_words, 0,
                                   f"предблок {zone_index}")
        for reel, base in oi.DISK11_REEL_BASE.items():
            self.assertGreater(disk11.zone(base).nonzero_words, 0, reel)

    def test_disk11_library_presets(self):
        image = oi.ZoneImage(DISK11)
        for name in ("disk11-lib1", "disk11-lib12", "disk11-lib27",
                     "disk11-lib25", "disk11-lib2", "disk11-lib3",
                     "disk11-lib5"):
            preset = oi.PRESETS[name]
            start, count = oi.preset_range(image, preset)
            self.assertGreater(count, 0)
            self.assertGreater(image.zone(start).nonzero_words, 0, name)

    def test_verify_all(self):
        result = oi.verify_images(DRUM, DISK9, DISK11, dd_zones=35)
        if not result["ok"]:
            self.fail(json.dumps(result["checks"], ensure_ascii=False, indent=2))
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["sources"]), 3)

    def test_boot_extract_real_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = oi.boot_extract(DRUM, DISK9, Path(tmp))
            roles = {item["role"]: item for item in manifest["artifacts"]}
            self.assertEqual(roles["dd-drum25"]["words"], 35 * oi.DATA_WORDS)
            self.assertEqual(roles["ms-drum21"]["words"], 32 * oi.DATA_WORDS)
            self.assertEqual(roles["ms-drum22"]["words"], 32 * oi.DATA_WORDS)
            for item in manifest["artifacts"]:
                path = Path(item["file"])
                self.assertTrue(path.is_file())
                self.assertEqual(oi.sha256_file(path), item["sha256"])
                _, words = oi.parse_hex_text(path.read_text(encoding="ascii"))
                self.assertEqual(len(words), item["words"])
            on_disk = json.loads(
                Path(manifest["manifestPath"]).read_text(encoding="utf-8"))
            self.assertEqual(on_disk["boot"]["pult_control_word_octal"],
                             "01401200")


if __name__ == "__main__":
    unittest.main()
