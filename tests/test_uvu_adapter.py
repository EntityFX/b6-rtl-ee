import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from uvu_adapter import (  # noqa: E402
    DISK_UNIT_BASE, UvuAdapter, UvuAdapterError,
)
from uvu_block import (  # noqa: E402
    CHANNEL3_FREE, CHANNEL4_FREE, DRUM1_FREE, DRUM2_FREE,
)
from uvu_transfer import (  # noqa: E402
    DISK_FAILURE, DRUM_FAILURE, PAGE_MODE, READ_OPERATION, SYSTEM_DATA_ONLY,
    ZONE_WORDS, TransferError,
)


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


def e70_drum(unit, tract, is_read, page=1, sector=0, paragraph=0,
             sect_io=False, phys_io=False):
    control = ((unit & 0x3F) << 12) | (tract & 0x1F)
    control |= ((sector & 3) << 6) | ((paragraph & 3) << 24)
    control |= (page & 0x1F) << 30
    if is_read:
        control |= 1 << 39
    if sect_io:
        control |= 1 << 47
    if phys_io:
        control |= 1 << 38
    return control


class UvuAdapterTests(unittest.TestCase):
    def setUp(self):
        self.ram = Ram()
        self.adapter = UvuAdapter(self.ram.read_raw, self.ram.write_raw)

    # ── disk ──────────────────────────────────────────────────────────────
    def test_disk_page_read_moves_service_and_data_words(self):
        disk = [0] * (2 * ZONE_WORDS)
        zone = 1
        service = [0x500 + index for index in range(8)]
        data = [(0x600 + index) & ((1 << 48) - 1) for index in range(1024)]
        disk[zone * ZONE_WORDS:zone * ZONE_WORDS + 8] = service
        disk[zone * ZONE_WORDS + 8:zone * ZONE_WORDS + 8 + 1024] = data
        self.adapter.attach_disk(0, disk, read_only=True)

        transfer = self.adapter.begin_e70(
            e70_disk(DISK_UNIT_BASE, zone, is_read=True, page=1))
        self.assertEqual(transfer.unit, DISK_UNIT_BASE)
        self.assertEqual(self.adapter.last_route["channel"], 0)
        self.assertEqual(self.adapter.last_route["zone"], zone)
        self.assertEqual(self.adapter.status()["pending"], 1)
        self.assertFalse(self.adapter.ready()["channel3_free"])

        first = self.adapter.step()
        self.assertEqual(first.memory_address, 24)
        self.assertEqual(self.ram.words[24], service[0])
        self.assertEqual(self.adapter.run(), 1031)
        self.assertEqual(self.ram.words[24:32], service)
        self.assertEqual(self.ram.words[1024:1024 + 1024], data)
        self.assertEqual(self.adapter.transferred_words, ZONE_WORDS)
        self.assertTrue(self.adapter.ready()["channel3_free"])
        status = self.adapter.status()
        self.assertEqual(status["pending"], 0)
        self.assertEqual(status["channels"][0]["completed"], 1)
        self.assertIsNone(self.adapter.step())
        self.assertEqual(self.adapter.transferred_words, ZONE_WORDS)

    def test_disk_write_changes_the_media_and_reads_memory_callbacks(self):
        disk = [0] * (2 * ZONE_WORDS)
        self.adapter.attach_disk(0, disk, read_only=False)
        service = [0x700 + index for index in range(8)]
        data = [(0x800 + index) & ((1 << 48) - 1) for index in range(1024)]
        self.ram.words[24:32] = service
        self.ram.words[2048:2048 + 1024] = data

        self.adapter.begin_e70(
            e70_disk(DISK_UNIT_BASE, 0, is_read=False, page=2))
        self.adapter.run()
        stored = self.adapter.engine.disks[0].words
        self.assertEqual(stored[:8], service)
        self.assertEqual(stored[8:8 + 1024], data)
        self.assertIsNot(stored, disk)
        self.assertGreater(self.ram.reads, 0)
        self.assertEqual(self.adapter.transferred_words, ZONE_WORDS)
        self.assertTrue(self.adapter.ready()["channel3_free"])

    # ── drum ──────────────────────────────────────────────────────────────
    def test_drum_page_read_uses_controller_zero(self):
        drum = [0] * (256 * ZONE_WORDS)
        zone = 5
        service = [0x100 + index for index in range(8)]
        data = [(0x200 + index) & ((1 << 48) - 1) for index in range(1024)]
        drum[zone * ZONE_WORDS:zone * ZONE_WORDS + 8] = service
        drum[zone * ZONE_WORDS + 8:zone * ZONE_WORDS + 8 + 1024] = data
        self.adapter.attach_drum(0, drum, read_only=True)
        self.assertTrue(self.adapter.ready()["drum1_free"])

        self.adapter.begin_e70(
            e70_drum(0, zone, is_read=True, page=1))
        self.assertEqual(self.adapter.last_route["controller"], 0)
        self.assertFalse(self.adapter.ready()["drum1_free"])
        first = self.adapter.step()
        self.assertEqual(first.memory_address, 8)
        self.assertEqual(self.ram.words[8], service[0])
        self.adapter.run()
        self.assertEqual(self.ram.words[8:16], service)
        self.assertEqual(self.ram.words[1024:2048], data)
        self.assertTrue(self.adapter.ready()["drum1_free"])
        self.assertEqual(self.adapter.status()["completed_drum_transfers"], 1)

    def test_drum_write_uses_controller_one(self):
        drum = [0] * (256 * ZONE_WORDS)
        self.adapter.attach_drum(1, drum, read_only=False)
        zone = 3
        service = [0x300 + index for index in range(8)]
        data = [(0x400 + index) & ((1 << 48) - 1) for index in range(1024)]
        self.ram.words[16:24] = service
        self.ram.words[2048:2048 + 1024] = data

        self.adapter.begin_e70(
            e70_drum(1, zone, is_read=False, page=2))
        self.assertEqual(self.adapter.last_route["controller"], 1)
        self.adapter.run()
        stored = self.adapter.engine.drums[1].words
        self.assertEqual(stored[zone * ZONE_WORDS:zone * ZONE_WORDS + 8],
                         service)
        self.assertEqual(stored[zone * ZONE_WORDS + 8:
                                zone * ZONE_WORDS + 8 + 1024], data)
        self.assertTrue(self.adapter.ready()["drum2_free"])

    def test_drum_sector_io_encodes_sector_and_256_word_payload(self):
        drum = [0] * (256 * ZONE_WORDS)
        self.adapter.attach_drum(0, drum, read_only=False)
        zone, sector = 2, 3
        self.ram.words[14:16] = [0x910, 0x911]
        self.ram.words[1024:1280] = [0xA00 + index for index in range(256)]
        self.adapter.begin_e70(e70_drum(
            0, zone, is_read=False, page=1, sector=sector, sect_io=True))
        self.adapter.run()
        stored = self.adapter.engine.drums[0].words
        offset = zone * ZONE_WORDS + sector * 2
        self.assertEqual(stored[offset:offset + 2], [0x910, 0x911])
        data_offset = zone * ZONE_WORDS + 8 + sector * 256
        self.assertEqual(stored[data_offset], 0xA00)
        self.assertEqual(stored[data_offset + 255], 0xA00 + 255)

    # ── service only ──────────────────────────────────────────────────────
    def test_service_only_disk_read_leaves_payload_untouched(self):
        disk = [0] * ZONE_WORDS
        service = [0xB00 + index for index in range(8)]
        disk[:8] = service
        disk[8:] = [0xB10] * (ZONE_WORDS - 8)
        self.adapter.attach_disk(0, disk, read_only=True)

        self.adapter.begin_e70(
            e70_disk(DISK_UNIT_BASE, 0, is_read=True, page=1),
            service_only=True)
        self.assertEqual(self.adapter.run(), 8)
        self.assertEqual(self.ram.words[24:32], service)
        self.assertEqual(self.ram.words[1024:2048], [0] * 1024)
        self.assertEqual(self.adapter.transferred_words, 8)

    def test_service_only_drum_sector_read_moves_two_service_words(self):
        drum = [0] * (256 * ZONE_WORDS)
        zone, sector = 4, 1
        offset = zone * ZONE_WORDS + sector * 2
        drum[offset:offset + 2] = [0xC00, 0xC01]
        self.adapter.attach_drum(0, drum, read_only=True)
        self.adapter.begin_e70(
            e70_drum(0, zone, is_read=True, page=1, sector=sector,
                     sect_io=True),
            service_only=True)
        self.assertEqual(self.adapter.run(), 2)
        self.assertEqual(self.ram.words[10:12], [0xC00, 0xC01])
        self.assertEqual(self.ram.words[1024:1280], [0] * 256)

    # ── ready bits and callbacks ──────────────────────────────────────────
    def test_ready_bits_follow_attach_begin_and_complete(self):
        media = [0] * (256 * ZONE_WORDS)
        self.adapter.attach_drum(0, media, read_only=True)
        self.adapter.attach_drum(1, media, read_only=True)
        self.assertEqual(self.adapter.engine.interrupt_bits
                         & (DRUM1_FREE | DRUM2_FREE),
                         DRUM1_FREE | DRUM2_FREE)
        self.adapter.uvu_block.set_external_mask(DRUM1_FREE | DRUM2_FREE)
        self.assertEqual(self.adapter.uvu_block.pending_external(),
                         DRUM1_FREE | DRUM2_FREE)

        self.adapter.begin_e70(e70_drum(0, 0, is_read=True))
        ready = self.adapter.ready()
        self.assertFalse(ready["drum1_free"])
        self.assertTrue(ready["drum2_free"])
        self.assertEqual(self.adapter.uvu_block.pending_external(), DRUM2_FREE)
        self.adapter.run()
        self.assertTrue(self.adapter.ready()["drum1_free"])
        self.assertEqual(self.adapter.uvu_block.pending_external(),
                         DRUM1_FREE | DRUM2_FREE)

        self.adapter.attach_disk(0, [0] * ZONE_WORDS)
        self.adapter.begin_e70(
            e70_disk(DISK_UNIT_BASE, 0, is_read=True))
        self.assertFalse(self.adapter.ready()["channel3_free"])
        self.adapter.run()
        self.assertTrue(self.adapter.ready()["channel3_free"])
        self.assertFalse(self.adapter.ready()["channel4_free"])

    def test_engine_callbacks_are_visible_and_memory_is_really_used(self):
        notes = []
        adapter = UvuAdapter(self.ram.read_raw, self.ram.write_raw,
                             notify=lambda: notes.append("notify"))
        adapter.attach_drum(0, [0] * (256 * ZONE_WORDS), read_only=True)
        self.assertIn(("raise", DRUM1_FREE), adapter.events)
        adapter.begin_e70(e70_drum(0, 0, is_read=True))
        self.assertIn(("clear", DRUM1_FREE), adapter.events)
        self.assertEqual(adapter.engine.pending, 1)
        self.assertEqual(adapter.step().kind, "drum")
        self.assertEqual(adapter.transferred_words, 1)
        adapter.run()
        self.assertEqual(adapter.transferred_words, ZONE_WORDS)
        self.assertEqual(adapter.events[-1], ("raise", DRUM1_FREE))
        self.assertTrue(notes)

    # ── errors ────────────────────────────────────────────────────────────
    def test_unsupported_units_and_routes_raise(self):
        self.adapter.attach_drum(0, [0] * (256 * ZONE_WORDS))
        self.adapter.attach_disk(0, [0] * ZONE_WORDS)

        with self.assertRaises(UvuAdapterError):
            self.adapter.begin_e70(e70_drum(2, 0, is_read=True))
        with self.assertRaises(UvuAdapterError):
            # physIo + unit >= 17 is MapDrumToDisk, a C# policy.
            self.adapter.begin_e70(
                e70_drum(17, 0, is_read=True, phys_io=True))
        with self.assertRaises(UvuAdapterError):
            self.adapter.begin_e70(
                e70_disk(40, 0, is_read=True))
        with self.assertRaises(UvuAdapterError):
            self.adapter.begin_e70(
                e70_disk(56, 0, is_read=True))
        with self.assertRaises(UvuAdapterError):
            self.adapter.begin_e70(
                e70_disk(DISK_UNIT_BASE, 0, is_read=True)
                | (1 << 40))
        self.assertEqual(self.adapter.status()["pending"], 0)

    def test_read_only_disk_and_drum_writes_report_errors(self):
        self.adapter.attach_disk(0, [0] * ZONE_WORDS, read_only=True)
        with self.assertRaises(UvuAdapterError):
            self.adapter.begin_e70(
                e70_disk(DISK_UNIT_BASE, 0, is_read=False))
        self.assertEqual(self.adapter.engine.disk_errors & DISK_FAILURE[0],
                         DISK_FAILURE[0])
        self.assertEqual(self.adapter.status()["pending"], 0)

        self.adapter.attach_drum(0, [0] * (256 * ZONE_WORDS),
                                 read_only=True)
        with self.assertRaises(UvuAdapterError):
            self.adapter.begin_e70(e70_drum(0, 0, is_read=False))
        self.assertEqual(self.adapter.engine.drum_errors & DRUM_FAILURE[0],
                         DRUM_FAILURE[0])

    def test_missing_disk_and_drum_raise_instead_of_skipping(self):
        with self.assertRaises(UvuAdapterError):
            self.adapter.begin_e70(
                e70_disk(DISK_UNIT_BASE, 0, is_read=True))
        self.assertNotEqual(self.adapter.engine.disk_errors
                            & DISK_FAILURE[0], 0)
        with self.assertRaises(UvuAdapterError):
            self.adapter.begin_e70(e70_drum(0, 0, is_read=True))
        self.assertNotEqual(self.adapter.engine.drum_errors
                            & DRUM_FAILURE[0], 0)

    # ── step/run and report ───────────────────────────────────────────────
    def test_step_limit_and_report_fields(self):
        self.adapter.attach_drum(0, [0] * (256 * ZONE_WORDS),
                                 read_only=True)
        self.adapter.begin_e70(e70_drum(0, 0, is_read=True))
        with self.assertRaises(TransferError):
            self.adapter.run(max_steps=1)
        self.assertEqual(self.adapter.status()["pending"], 1)
        self.assertEqual(self.adapter.transferred_words, 1)
        self.adapter.run()

        report = self.adapter.report()
        self.assertEqual(report["timing_status"], "unknown")
        self.assertEqual(report["pending"], 0)
        self.assertEqual(report["transferred_words"], ZONE_WORDS)
        self.assertIn("channels", report)
        self.assertIn("ready", report)
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertIn("host tape/disk files and volume mounts",
                      report["unmodelled"])


if __name__ == "__main__":
    unittest.main()
