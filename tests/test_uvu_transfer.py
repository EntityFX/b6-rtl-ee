import sys
from pathlib import Path
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from uvu_transfer import (  # noqa: E402
    CHANNEL3_FREE, DRUM1_FREE, DRUM_FAILURE, PAGE_MODE, READ_OPERATION,
    SYSTEM_DATA_ONLY, ZONE_WORDS, UvuTransferEngine, TransferError,
)


class Ram:
    def __init__(self, words=32768):
        self.words = [0] * words

    def read_raw(self, address):
        return self.words[address]

    def write_raw(self, address, value):
        self.words[address] = value


class UvuTransferTests(unittest.TestCase):
    def setUp(self):
        self.ram = Ram()
        self.engine = UvuTransferEngine(
            read_memory=self.ram.read_raw, write_memory=self.ram.write_raw)

    def test_attach_validation_and_ready_bits(self):
        with self.assertRaises(ValueError):
            self.engine.attach_disk(0, [0] * (ZONE_WORDS - 1))
        with self.assertRaises(IndexError):
            self.engine.attach_disk(16, [0] * ZONE_WORDS)
        with self.assertRaises(ValueError):
            self.engine.attach_drum(0, [0] * (256 * ZONE_WORDS - 1))

        media = [0] * (256 * ZONE_WORDS)
        self.engine.attach_drum(0, media)
        self.assertEqual(self.engine.interrupt_bits & DRUM1_FREE, DRUM1_FREE)
        self.assertIsNot(self.engine.drums[0].words, media)

    def test_drum_page_read_moves_service_then_data(self):
        media = [0] * (256 * ZONE_WORDS)
        for index in range(8):
            media[ZONE_WORDS + index] = 0x100 + index
        for index in range(1024):
            media[ZONE_WORDS + 8 + index] = 0x200 + index
        self.engine.attach_drum(0, media)
        command = PAGE_MODE | READ_OPERATION | (1 << 2) | (1024 << 2)
        self.assertTrue(self.engine.transfer_drum(0, command))
        self.assertEqual(self.engine.interrupt_bits & DRUM1_FREE, 0)
        self.assertEqual(self.engine.pending, 1)

        first = self.engine.step()
        self.assertEqual((first.memory_address, first.media_index),
                         (8, ZONE_WORDS))
        self.assertEqual(self.ram.words[8], 0x100)
        self.assertFalse(first.completed)
        self.assertEqual(self.engine.run(), 1031)
        self.assertEqual(self.ram.words[8:16],
                         [0x100 + index for index in range(8)])
        self.assertEqual(self.ram.words[1024], 0x200)
        self.assertEqual(self.ram.words[2047], 0x200 + 1023)
        self.assertEqual(self.engine.interrupt_bits & DRUM1_FREE, DRUM1_FREE)
        self.assertEqual(self.engine.status()["completed_drum_transfers"], 1)
        self.assertIsNone(self.engine.step())

    def test_drum_write_and_read_only_failure(self):
        media = [0] * (256 * ZONE_WORDS)
        self.engine.attach_drum(1, media, read_only=False)
        for index in range(2):
            self.ram.words[16 + index] = 0x300 + index
        for index in range(256):
            self.ram.words[1024 + index] = 0x400 + index
        command = (2 << 2) | (1024 << 2)  # zone 2, data address 1024
        self.assertTrue(self.engine.transfer_drum(1, command))
        self.engine.run()
        stored = self.engine.drums[1].words
        self.assertEqual(stored[2 * ZONE_WORDS:2 * ZONE_WORDS + 2],
                         [0x300, 0x301])
        self.assertEqual(stored[2 * ZONE_WORDS + 8], 0x400)
        self.assertEqual(stored[2 * ZONE_WORDS + 8 + 255], 0x400 + 255)

        readonly = [0] * (256 * ZONE_WORDS)
        self.engine.attach_drum(0, readonly, read_only=True)
        self.assertFalse(self.engine.transfer_drum(0, 0))
        self.assertEqual(self.engine.drum_errors & DRUM_FAILURE[0],
                         DRUM_FAILURE[0])

    def test_disk_page_read_and_channel_lifecycle(self):
        disk = [0] * (2 * ZONE_WORDS)
        for index in range(8):
            disk[index] = 0x500 + index
        for index in range(1024):
            disk[8 + index] = 0x600 + index
        self.engine.attach_disk(0, disk, read_only=True)
        self.engine.setup_disk(0, PAGE_MODE | READ_OPERATION | (1024 << 2))
        self.engine.control_disk(0, 0x400 | 1)
        self.assertEqual(self.engine.channels[0].unit, 0)
        self.assertEqual(self.engine.interrupt_bits & CHANNEL3_FREE,
                         CHANNEL3_FREE)
        self.assertTrue(self.engine.control_disk(0, 0x800))
        self.assertEqual(self.engine.interrupt_bits & CHANNEL3_FREE, 0)
        with self.assertRaises(TransferError):
            self.engine.control_disk(0, 0x800)
        self.engine.run()
        self.assertEqual(self.ram.words[24:32],
                         [0x500 + index for index in range(8)])
        self.assertEqual(self.ram.words[1024], 0x600)
        self.assertEqual(self.ram.words[2047], 0x600 + 1023)
        self.assertEqual(self.engine.interrupt_bits & CHANNEL3_FREE,
                         CHANNEL3_FREE)
        self.assertEqual(self.engine.status()["channels"][0]["completed"], 1)

    def test_disk_service_only_and_read_only_write_error(self):
        disk = [0x77] * (ZONE_WORDS * 2)
        self.engine.attach_disk(8, disk, read_only=True)
        self.engine.setup_disk(
            1, PAGE_MODE | READ_OPERATION | SYSTEM_DATA_ONLY | (1024 << 2))
        self.engine.control_disk(1, 0x400 | 1)  # channel 1 selects unit 8
        self.assertTrue(self.engine.control_disk(1, 0x800))
        self.engine.run()
        self.assertEqual(self.ram.words[32:40], [0x77] * 8)
        self.assertEqual(self.ram.words[1024], 0)

        self.engine.attach_disk(0, [0] * (ZONE_WORDS * 2), read_only=True)
        self.engine.setup_disk(0, PAGE_MODE)
        self.engine.control_disk(0, 0x400 | 1)
        self.assertFalse(self.engine.control_disk(0, 0x800))
        self.assertNotEqual(self.engine.disk_errors & 16, 0)

    def test_track_header_read_and_unsupported_control(self):
        self.engine.attach_disk(0, [0] * (ZONE_WORDS * 2))
        self.engine.control_disk(0, 0x400 | 1)
        self.engine.channels[0].zone = 3
        self.engine.channels[0].half = 1
        self.assertTrue(self.engine.control_disk(0, 7))
        self.engine.run()
        self.assertEqual(self.engine.status()["completed_header_reads"], 1)
        self.assertTrue(any(self.ram.words[28:32]))
        with self.assertRaises(TransferError):
            self.engine.control_disk(0, 63)

    def test_interrupt_callbacks_follow_attach_begin_complete(self):
        raised, cleared, notes = [], [], []
        engine = UvuTransferEngine(
            read_memory=self.ram.read_raw, write_memory=self.ram.write_raw,
            raise_interrupts=raised.append, clear_interrupts=cleared.append,
            notify=lambda: notes.append("notify"))
        media = [0] * (256 * ZONE_WORDS)
        engine.attach_drum(0, media)
        self.assertEqual(raised, [DRUM1_FREE])
        engine.transfer_drum(0, PAGE_MODE)
        self.assertIn(DRUM1_FREE, cleared)
        engine.run()
        self.assertEqual(raised[-1], DRUM1_FREE)
        self.assertTrue(notes)

    def test_missing_memory_callbacks_and_step_limit(self):
        engine = UvuTransferEngine()
        engine.attach_drum(0, [0] * (256 * ZONE_WORDS))
        engine.transfer_drum(0, PAGE_MODE)
        with self.assertRaises(TransferError):
            engine.step()
        engine = UvuTransferEngine(
            read_memory=self.ram.read_raw, write_memory=self.ram.write_raw)
        engine.attach_drum(0, [0] * (256 * ZONE_WORDS))
        engine.transfer_drum(0, PAGE_MODE)
        with self.assertRaises(TransferError):
            engine.run(max_steps=1)

    def test_resources_are_explicitly_logical(self):
        report = self.engine.resources()
        self.assertEqual(report["netlist"], "not built in this slice")
        self.assertIn("electrical timing", report["unmodelled"])


if __name__ == "__main__":
    unittest.main()
