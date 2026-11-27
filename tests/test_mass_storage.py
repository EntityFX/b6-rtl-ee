import json
import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from disk_format import (  # noqa: E402
    FORMATTED_ZONES, MASK48, ZONE_WORDS, build_scratch_zone,
    encode_simh_image, form_number_word, track_header_words,
)
from mass_storage import (  # noqa: E402
    E70_DISK_UNIT_LIMIT, MissingImage, MassStorage, MassStorageError,
    ReadOnlyImage, UnsupportedMedium, UnsupportedUnit, UnsupportedZone,
)
from uvu_adapter import DISK_UNIT_BASE, UvuAdapterError  # noqa: E402
from uvu_block import (  # noqa: E402
    CHANNEL3_FREE, CHANNEL4_FREE, DRUM1_FREE, DRUM2_FREE,
)
from uvu_transfer import (  # noqa: E402
    DISK_FAILURE, DRUM_FAILURE, TransferError,
)

DRUM_WORDS = 256 * ZONE_WORDS


class Ram:
    def __init__(self, words=32768):
        self.words = [0] * words
        self.reads = 0
        self.writes = 0

    def read_raw(self, address):
        self.reads += 1
        return self.words[address]

    def write_raw(self, address, value):
        self.writes += 1
        self.words[address] = value


def e70_disk(unit, zone, is_read, page=1):
    control = ((unit & 0x3F) << 12) | ((page & 0x1F) << 30) | (zone & 0xFFF)
    if is_read:
        control |= 1 << 39
    return control


def e70_drum(unit, tract, is_read, page=1, sector=0, sect_io=False):
    control = ((unit & 0x3F) << 12) | (tract & 0x1F)
    control |= ((sector & 3) << 6) | ((page & 0x1F) << 30)
    if is_read:
        control |= 1 << 39
    if sect_io:
        control |= 1 << 47
    return control


def disk_image(zones=2):
    return [0] * (zones * ZONE_WORDS)


def drum_image():
    return [0] * DRUM_WORDS


class MassStorageTests(unittest.TestCase):
    def setUp(self):
        self.ram = Ram()
        self.storage = MassStorage(self.ram.read_raw, self.ram.write_raw)

    # ── disk read/write ───────────────────────────────────────────────────
    def test_disk_read_and_write_move_real_words(self):
        disk = disk_image(3)
        service = [0x500 + index for index in range(8)]
        data = [(0x600 + index) & MASK48 for index in range(1024)]
        disk[ZONE_WORDS:ZONE_WORDS + 8] = service
        disk[ZONE_WORDS + 8:ZONE_WORDS + 8 + 1024] = data
        self.storage.attach_disk(0, disk, read_only=False)

        record = self.storage.begin_e70(
            e70_disk(DISK_UNIT_BASE, 1, is_read=True, page=1))
        self.assertEqual(record["route"], "disk")
        self.assertEqual(record["engine_unit"], 0)
        self.assertEqual(record["zone"], 1)
        self.assertEqual(self.storage.ready()["disks_attached"], 1)
        self.assertFalse(self.storage.ready()["channel3_free"])
        self.assertEqual(self.storage.status()["pending"], 1)
        self.assertFalse(record["completed"])

        first = self.storage.step()
        self.assertEqual(first.memory_address, 24)
        self.assertEqual(self.ram.words[24], service[0])
        self.assertEqual(self.storage.run(), ZONE_WORDS - 1)
        self.assertEqual(self.ram.words[24:32], service)
        self.assertEqual(self.ram.words[1024:2048], data)
        self.assertTrue(record["completed"])
        self.assertEqual(record["words"], ZONE_WORDS)
        self.assertTrue(self.storage.ready()["channel3_free"])

        # A write on the other disk channel reads memory callbacks and changes
        # the media copy, not the caller's list.
        disk2 = disk_image(2)
        self.storage.attach_disk(8, disk2, read_only=False)
        service2 = [0x700 + index for index in range(8)]
        data2 = [(0x800 + index) & MASK48 for index in range(1024)]
        self.ram.words[32:40] = service2
        self.ram.words[2048:2048 + 1024] = data2
        record2 = self.storage.execute_e70(
            e70_disk(DISK_UNIT_BASE + 8, 0, is_read=False, page=2))
        self.assertEqual(record2["channel"], 1)
        stored = self.storage.snapshot_disk(8)
        self.assertEqual(stored[:8], service2)
        self.assertEqual(stored[8:8 + 1024], data2)
        self.assertIsNot(stored, disk2)
        self.assertEqual(disk2, [0] * len(disk2))
        self.assertTrue(self.storage.ready()["channel4_free"])
        self.assertEqual(self.storage.status()["transferred_words"],
                         2 * ZONE_WORDS)

    # ── drum read/write ───────────────────────────────────────────────────
    def test_drum_page_read_and_write(self):
        drum = drum_image()
        zone = 5
        service = [0x100 + index for index in range(8)]
        data = [(0x200 + index) & MASK48 for index in range(1024)]
        offset = zone * ZONE_WORDS
        drum[offset:offset + 8] = service
        drum[offset + 8:offset + 8 + 1024] = data
        self.storage.attach_drum(0, drum, read_only=False)
        self.assertTrue(self.storage.ready()["drum1_free"])

        record = self.storage.begin_e70(
            e70_drum(0, zone, is_read=True, page=1))
        self.assertEqual(record["controller"], 0)
        self.assertFalse(self.storage.ready()["drum1_free"])
        self.storage.run()
        self.assertEqual(self.ram.words[8:16], service)
        self.assertEqual(self.ram.words[1024:2048], data)
        self.assertTrue(record["completed"])
        self.assertEqual(record["words"], ZONE_WORDS)
        self.assertTrue(self.storage.ready()["drum1_free"])

        drum2 = drum_image()
        self.storage.attach_drum(1, drum2, read_only=False)
        zone2 = 3
        service2 = [0x300 + index for index in range(8)]
        data2 = [(0x400 + index) & MASK48 for index in range(1024)]
        self.ram.words[16:24] = service2
        self.ram.words[2048:2048 + 1024] = data2
        self.storage.execute_e70(
            e70_drum(1, zone2, is_read=False, page=2))
        stored = self.storage.snapshot_drum(1)
        offset2 = zone2 * ZONE_WORDS
        self.assertEqual(stored[offset2:offset2 + 8], service2)
        self.assertEqual(stored[offset2 + 8:offset2 + 8 + 1024], data2)
        self.assertTrue(self.storage.ready()["drum2_free"])

    # ── service-only ──────────────────────────────────────────────────────
    def test_service_only_reads_suppress_payload(self):
        disk = [0] * ZONE_WORDS
        service = [0xB00 + index for index in range(8)]
        disk[:8] = service
        disk[8:] = [0xB10] * (ZONE_WORDS - 8)
        self.storage.attach_disk(0, disk)  # read-only by default

        self.storage.begin_e70(
            e70_disk(DISK_UNIT_BASE, 0, is_read=True, page=1),
            service_only=True)
        self.assertEqual(self.storage.run(), 8)
        self.assertEqual(self.ram.words[24:32], service)
        self.assertEqual(self.ram.words[1024:2048], [0] * 1024)

        drum = drum_image()
        zone, sector = 4, 1
        offset = zone * ZONE_WORDS + sector * 2
        drum[offset:offset + 2] = [0xC00, 0xC01]
        self.storage.attach_drum(0, drum)
        self.storage.begin_e70(
            e70_drum(0, zone, is_read=True, page=1, sector=sector,
                     sect_io=True),
            service_only=True)
        self.assertEqual(self.storage.run(), 2)
        self.assertEqual(self.ram.words[10:12], [0xC00, 0xC01])
        self.assertEqual(self.ram.words[1024:1280], [0] * 256)
        self.assertEqual(self.storage.status()["completed_drum_transfers"], 1)

    # ── header ────────────────────────────────────────────────────────────
    def test_header_uses_disk_format_and_channel_addresses(self):
        self.storage.attach_disk(0, disk_image(2))
        expected = track_header_words(1, 1)
        self.assertEqual(self.storage.header_words(1, 1), expected)

        record = self.storage.read_header(0, 1, 1)
        self.assertTrue(record["completed"])
        self.assertEqual(record["service_address"], 28)
        self.assertEqual(record["words"], expected)
        self.assertEqual(self.ram.words[28:32], list(expected))
        self.assertEqual(record["normalized"],
                         record["engine_words"] != expected)
        self.assertEqual(self.storage.status()["completed_header_reads"], 1)

        self.storage.attach_disk(8, disk_image(2))
        expected1 = track_header_words(0, 0)
        record1 = self.storage.read_header(8, 0, 0)
        self.assertEqual(record1["service_address"], 32)
        self.assertEqual(self.ram.words[32:36], list(expected1))
        self.assertEqual(record1["words"], expected1)

    def test_header_missing_image_and_zone_raise(self):
        with self.assertRaises(MissingImage):
            self.storage.read_header(0, 0, 0)
        self.storage.attach_disk(0, disk_image(1))
        with self.assertRaises(UnsupportedZone):
            self.storage.read_header(0, 1, 0)
        with self.assertRaises(MassStorageError):
            self.storage.header_words(FORMATTED_ZONES, 0)
        self.assertEqual(self.storage.status()["pending"], 0)

    # ── read-only, missing and unsupported media ──────────────────────────
    def test_read_only_disk_and_drum_writes_raise_and_set_errors(self):
        self.storage.attach_disk(0, disk_image(1))  # read-only by default
        with self.assertRaises(ReadOnlyImage):
            self.storage.begin_e70(
                e70_disk(DISK_UNIT_BASE, 0, is_read=False))
        self.assertNotEqual(
            self.storage.errors()["disk_bits"] & DISK_FAILURE[0], 0)
        self.assertTrue(self.storage.errors()["disk_channels"][0]["failed"])
        self.assertEqual(self.storage.status()["pending"], 0)
        self.assertGreaterEqual(self.storage.errors()["count"], 1)

        self.storage.attach_drum(0, drum_image(), read_only=True)
        with self.assertRaises(ReadOnlyImage):
            self.storage.begin_e70(
                e70_drum(0, 0, is_read=False))
        self.assertNotEqual(
            self.storage.errors()["drum_bits"] & DRUM_FAILURE[0], 0)
        self.assertTrue(self.storage.errors()["drums"][0]["failed"])

    def test_missing_images_unknown_zones_and_units_raise(self):
        with self.assertRaises(UvuAdapterError):
            self.storage.begin_e70(
                e70_disk(DISK_UNIT_BASE + 2, 0, is_read=True))
        with self.assertRaises(UvuAdapterError):
            self.storage.begin_e70(e70_drum(0, 0, is_read=True))

        self.storage.attach_disk(0, disk_image(1))
        with self.assertRaises(UvuAdapterError):
            self.storage.begin_e70(
                e70_disk(DISK_UNIT_BASE, 1, is_read=True))
        self.assertEqual(self.storage.status()["pending"], 0)

        with self.assertRaises(UvuAdapterError):
            self.storage.begin_e70(
                e70_disk(E70_DISK_UNIT_LIMIT, 0, is_read=True))
        with self.assertRaises(UvuAdapterError):
            self.storage.begin_e70(e70_drum(2, 0, is_read=True))
        with self.assertRaises(MissingImage):
            self.storage.snapshot_disk(3)
        with self.assertRaises(MissingImage):
            self.storage.snapshot_drum(1)

    def test_tape_is_explicitly_unsupported(self):
        for call in (
                lambda: self.storage.attach_tape(0),
                lambda: self.storage.mount_tape(3),
                lambda: self.storage.begin_tape(0, control=0),
                lambda: self.storage.transfer_tape(0)):
            with self.assertRaises(UnsupportedMedium):
                call()
        report = self.storage.report()
        self.assertIn("tape", report["unsupported"])
        self.assertEqual(report["images"]["mounted_disks"], 0)
        self.assertEqual(report["images"]["mounted_drums"], 0)
        self.assertGreaterEqual(report["errors"]["count"], 4)

        for bad_unit in (-1, 16, 1.0, True):
            with self.assertRaises(UnsupportedUnit):
                self.storage.attach_disk(bad_unit, disk_image(1))
        for bad_controller in (-1, 2, 0.0, True):
            with self.assertRaises(UnsupportedUnit):
                self.storage.attach_drum(bad_controller, drum_image())

    # ── memory round-trip, step/run and report ────────────────────────────
    def test_memory_round_trip_and_report(self):
        self.storage.attach_disk(0, disk_image(1), read_only=False)
        service = [0xD00 + index for index in range(8)]
        data = [(index * 0x1234) & MASK48 for index in range(1024)]
        self.ram.words[24:32] = service
        self.ram.words[1024:2048] = data
        self.storage.execute_e70(
            e70_disk(DISK_UNIT_BASE, 0, is_read=False, page=1))

        self.ram.words[1024:2048] = [0] * 1024
        self.storage.execute_e70(
            e70_disk(DISK_UNIT_BASE, 0, is_read=True, page=2))
        self.assertEqual(self.ram.words[2048:3072], data)
        self.assertEqual(self.ram.words[24:32], service)
        self.assertGreater(self.ram.writes, 0)
        self.assertGreater(self.ram.reads, 0)

        report = self.storage.report()
        for key in ("images", "ready", "transfers", "errors",
                    "assumptions", "unmodelled", "timing_status"):
            self.assertIn(key, report)
        self.assertEqual(report["timing_status"], "unknown")
        self.assertEqual(report["transfers"]["count"], 2)
        self.assertEqual(report["transfers"]["completed"], 2)
        self.assertEqual(report["images"]["mounted_disks"], 1)
        self.assertFalse(report["images"]["disks"][0]["read_only"])
        self.assertEqual(report["images"]["disks"][0]["zones"], 1)
        self.assertEqual(report["errors"]["count"], 0)
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        json.dumps(report)  # report must stay JSON-serializable

    def test_step_and_run_limits_and_completion(self):
        self.storage.attach_disk(0, disk_image(1))
        record = self.storage.begin_e70(
            e70_disk(DISK_UNIT_BASE, 0, is_read=True, page=1))
        with self.assertRaises(TransferError):
            self.storage.run(max_steps=1)
        self.assertEqual(self.storage.status()["pending"], 1)
        self.assertEqual(self.storage.status()["transferred_words"], 1)
        self.assertFalse(record["completed"])
        self.assertEqual(record["words"], 0)
        self.assertGreaterEqual(self.storage.errors()["count"], 1)

        self.assertIsNotNone(self.storage.step())
        self.assertEqual(self.storage.run(), 1030)
        self.assertTrue(record["completed"])
        self.assertEqual(record["words"], ZONE_WORDS)
        self.assertTrue(record["ready_after"])
        self.assertIsNone(self.storage.step())
        self.assertEqual(self.storage.run(), 0)
        self.assertTrue(self.storage.ready()["channel3_free"])

    def test_scratch_and_simh_images_use_disk_format(self):
        media = self.storage.attach_disk(
            2, None, scratch=True, volume=3000)
        self.assertFalse(media.read_only)
        self.assertEqual(len(media.words), FORMATTED_ZONES * ZONE_WORDS)
        self.assertEqual(self.storage.snapshot_disk(2)[:ZONE_WORDS],
                         build_scratch_zone(0, 3000))

        zone = build_scratch_zone(7, 3000)
        encoded = encode_simh_image(zone)
        self.storage.attach_disk(4, encoded, read_only=True)
        self.assertEqual(self.storage.snapshot_disk(4), zone)
        self.assertTrue(self.storage.images()["disks"][1]["read_only"])

    def test_drum_scratch_image_has_full_geometry(self):
        media = self.storage.create_scratch_drum(1)
        self.assertEqual(len(media.words), DRUM_WORDS)
        self.assertEqual(media.words[0], form_number_word(0))
        self.assertFalse(media.read_only)


if __name__ == "__main__":
    unittest.main()
