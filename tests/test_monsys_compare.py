"""Unit tests for the MONSYS job-mode fixture-to-plusarg media mapping.

These tests never invoke the C# bridge or RTL.  They exercise the catalog-slot
and absolute-drum-bank rules that keep a multi-mount fixture (for example the
B examples with Disk 24 + Disk 31 + Drum 1) from silently dropping media.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from monsys_retire_compare import (  # noqa: E402
    DRUM_WORDS, plan_job_media, write_job_media)


def image_words(path: Path, count: int) -> None:
    """Write a word-aligned fake fixture image of ``count`` 48-bit words."""
    with path.open("wb") as stream:
        for index in range(count):
            stream.write((0x100000000000 + index).to_bytes(6, "big"))


def mount(kind: str, unit: int, file: str, words: int, *,
          volume_id: int = 0, read_only: bool = False) -> dict:
    return {"kind": kind, "unit": unit, "file": file, "words": words,
            "volumeId": volume_id, "readOnly": read_only}


class MediaMappingTests(unittest.TestCase):
    def make_fixture(self, tmp: Path, media: list[dict]) -> tuple[Path, Path]:
        cs_out = tmp / "csharp"
        cs_out.mkdir()
        for item in media:
            if "file" in item:
                image_words(cs_out / item["file"], item.get("words", 0))
        output = tmp / "out"
        output.mkdir()
        return cs_out, output

    def test_b_style_disk31_becomes_volume1(self):
        media = [
            mount("Disk", 24, "media-disk-24.bin", 4,
                  volume_id=0xB6FBB3E73009, read_only=True),
            mount("Disk", 31, "media-disk-31.bin", 2,
                  volume_id=0x88000000000F, read_only=True),
            mount("Drum", 1, "media-drum-1.bin", 3),
        ]
        with tempfile.TemporaryDirectory(prefix="monsys_media_") as tmp:
            tmp = Path(tmp)
            cs_out, output = self.make_fixture(tmp, media)
            args, report = write_job_media(media, cs_out, output)
            first_lines = {
                name: (output / name).read_text().splitlines()[0]
                for name in ("disk.hex", "volume1.hex", "drum1.hex")
            }

        disk = output / "disk.hex"
        volume1 = output / "volume1.hex"
        drum1 = output / "drum1.hex"
        self.assertEqual(args, [
            f"+DISK={disk}", "+TAPE_ID=B6FBB3E73009", "+DISK_RW=0",
            f"+VOLUME1={volume1}", "+VOLUME1_ID=88000000000F",
            "+VOLUME1_RW=0",
            f"+DRUM1={drum1}",
        ])
        # Disks/volumes stay relative; drums use the absolute bank address.
        self.assertEqual(first_lines["disk.hex"], "@000000")
        self.assertEqual(first_lines["volume1.hex"], "@000000")
        self.assertEqual(first_lines["drum1.hex"], "@008000")
        self.assertIn("catalog slot 1", report[1])
        self.assertIn("absolute base=0x8000", report[2])

    def test_two_extra_disks_fill_slots_1_and_2(self):
        media = [
            mount("Disk", 24, "d24.bin", 1, volume_id=0x24, read_only=True),
            mount("Disk", 30, "d30.bin", 1, volume_id=0x30, read_only=False),
            mount("Disk", 31, "d31.bin", 1, volume_id=0x31, read_only=True),
            mount("Drum", 1, "drum1.bin", 1),
            mount("Drum", 0, "drum0.bin", 1),
        ]
        with tempfile.TemporaryDirectory(prefix="monsys_media_") as tmp:
            tmp = Path(tmp)
            cs_out, output = self.make_fixture(tmp, media)
            args, _ = write_job_media(media, cs_out, output)
            drum0_line = (output / "drum0.hex").read_text().splitlines()[0]

        self.assertIn("+VOLUME1_ID=30", args)
        self.assertIn("+VOLUME1_RW=1", args)
        self.assertIn("+VOLUME2_ID=31", args)
        self.assertIn("+VOLUME2_RW=0", args)
        # Drums are emitted in bank order at absolute addresses.
        self.assertEqual(args[-2:], [f"+DRUM0={output / 'drum0.hex'}",
                                     f"+DRUM1={output / 'drum1.hex'}"])
        self.assertEqual(drum0_line, "@000000")

    def test_third_extra_disk_is_an_explicit_error(self):
        media = [
            mount("Disk", 24, "d24.bin", 1, volume_id=1),
            mount("Disk", 28, "d28.bin", 1, volume_id=28),
            mount("Disk", 30, "d30.bin", 1, volume_id=30),
            mount("Disk", 31, "d31.bin", 1, volume_id=31),
            mount("Drum", 1, "drum1.bin", 1),
        ]
        with self.assertRaisesRegex(ValueError, r"at most 2"):
            plan_job_media(media)

    def test_unsupported_drum_unit_is_rejected(self):
        media = [
            mount("Disk", 24, "d24.bin", 1, volume_id=1),
            mount("Drum", 1, "drum1.bin", 1),
            mount("Drum", 12, "drum12.bin", 1),
        ]
        with self.assertRaisesRegex(ValueError, r"not preloadable"):
            plan_job_media(media)

    def test_unknown_media_kind_is_rejected(self):
        media = [
            mount("Disk", 24, "d24.bin", 1, volume_id=1),
            mount("Drum", 1, "drum1.bin", 1),
            {"kind": "Tape", "unit": 3, "file": "tape.bin", "words": 1},
        ]
        with self.assertRaisesRegex(ValueError, r"unsupported fixture media kind"):
            plan_job_media(media)

    def test_duplicate_mount_is_rejected(self):
        media = [
            mount("Disk", 24, "d24.bin", 1, volume_id=1),
            mount("Drum", 1, "drum1.bin", 1),
            mount("Drum", 1, "drum1-again.bin", 1),
        ]
        with self.assertRaisesRegex(ValueError, r"duplicate fixture media mount"):
            plan_job_media(media)

    def test_missing_and_unaligned_images_are_rejected(self):
        media = [
            mount("Disk", 24, "d24.bin", 1, volume_id=1),
            mount("Drum", 1, "drum1.bin", 1),
        ]
        with tempfile.TemporaryDirectory(prefix="monsys_media_") as tmp:
            tmp = Path(tmp)
            cs_out, output = self.make_fixture(tmp, media)
            (cs_out / "d24.bin").unlink()
            with self.assertRaisesRegex(ValueError, r"image not found"):
                write_job_media(media, cs_out, output)

        with tempfile.TemporaryDirectory(prefix="monsys_media_") as tmp:
            tmp = Path(tmp)
            cs_out, output = self.make_fixture(tmp, media)
            (cs_out / "d24.bin").write_bytes(b"\x00" * 7)
            with self.assertRaisesRegex(ValueError, r"not a multiple of 6"):
                write_job_media(media, cs_out, output)

    def test_fixture_words_mismatch_is_rejected(self):
        media = [
            mount("Disk", 24, "d24.bin", 2, volume_id=1),
            mount("Drum", 1, "drum1.bin", 1),
        ]
        with tempfile.TemporaryDirectory(prefix="monsys_media_") as tmp:
            tmp = Path(tmp)
            cs_out, output = self.make_fixture(tmp, media)
            image_words(cs_out / "d24.bin", 1)
            with self.assertRaisesRegex(ValueError, r"declares 2"):
                write_job_media(media, cs_out, output)

    def test_oversized_image_is_rejected(self):
        media = [
            mount("Disk", 24, "d24.bin", 1, volume_id=1),
            mount("Drum", 1, "drum1.bin", DRUM_WORDS + 1),
        ]
        with tempfile.TemporaryDirectory(prefix="monsys_media_") as tmp:
            tmp = Path(tmp)
            cs_out, output = self.make_fixture(tmp, media)
            with self.assertRaisesRegex(ValueError, r"exceeds Drum capacity"):
                write_job_media(media, cs_out, output)


if __name__ == "__main__":
    unittest.main()
