"""Tests for the hardware extracode path (E70 disk/drum, E74 halt)."""
import sys
import unittest
from pathlib import Path
from unittest import mock

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
sys.path.insert(0, str(SIM / "harness"))
import dubna as D  # noqa: E402
from block_io import BlockIo, DubnaIO  # noqa: E402
from hardware_io_path import (  # noqa: E402
    HardwareHalt, HardwareIoPath, UnsupportedExtracode,
)
from machine_core import BlockMachine  # noqa: E402
from uvu_adapter import UvuAdapterError  # noqa: E402
from uvu_transfer import ZONE_WORDS  # noqa: E402

MASK48 = (1 << 48) - 1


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


class HardwareIoPathTests(unittest.TestCase):
    def setUp(self):
        self.machine = BlockMachine()
        self.path = HardwareIoPath(self.machine)
        self.machine.extracode = self.path

    def step_e70(self, control, address=0):
        """Issue *70 through the real BlockMachine ABI."""
        self.machine.a.clock(control & MASK48)
        return self.machine.step(D.encode_half("*70", address))

    # ── E70 disk ──────────────────────────────────────────────────────────
    def test_e70_disk_read_moves_real_words_and_sets_ready(self):
        zone = 1
        service = [0x500 + index for index in range(8)]
        data = [0x600 + index for index in range(1024)]
        disk = [0] * (2 * ZONE_WORDS)
        disk[zone * ZONE_WORDS:zone * ZONE_WORDS + 8] = service
        disk[zone * ZONE_WORDS + 8:zone * ZONE_WORDS + 8 + 1024] = data
        self.path.attach_disk(0, disk, read_only=True)  # E70 unit 24

        result = self.step_e70(e70_disk(24, zone, is_read=True, page=1))

        self.assertFalse(result.halted)
        self.assertEqual(self.machine.address.get_m(14), 0)
        self.assertEqual(self.machine.memory.read_math(24), service[0])
        self.assertEqual(
            [self.machine.memory.read_math(24 + i)
             for i in range(8)], service)
        self.assertEqual(
            [self.machine.memory.read_math(1024 + i) for i in range(1024)],
            data)
        ready = self.path.ready()
        self.assertTrue(ready["channel3_free"])
        self.assertFalse(ready["channel4_free"])
        self.assertEqual(self.path.status()["transferred_words"], 1032)

        record = self.path.report()["transfers"][0]
        self.assertEqual(record["route"], "disk")
        self.assertEqual(record["unit"], 24)
        self.assertEqual(record["engine_unit"], 0)
        self.assertTrue(record["is_read"])
        self.assertTrue(record["completed"])
        self.assertEqual(record["words"], 1032)
        self.assertTrue(record["ready_after"])

    def test_e70_disk_write_changes_engine_media(self):
        zone = 0
        self.path.attach_disk(0, [0] * (2 * ZONE_WORDS), read_only=False)
        service = [0x700 + index for index in range(8)]
        data = [0x800 + index for index in range(1024)]
        for index, value in enumerate(service):
            self.machine.memory.write_math(24 + index, value)
        for index, value in enumerate(data):
            self.machine.memory.write_math(2048 + index, value)

        self.step_e70(e70_disk(24, zone, is_read=False, page=2))

        stored = self.path.adapter.engine.disks[0].words
        self.assertEqual(stored[zone * ZONE_WORDS:zone * ZONE_WORDS + 8],
                         service)
        self.assertEqual(
            stored[zone * ZONE_WORDS + 8:zone * ZONE_WORDS + 8 + 1024], data)
        record = self.path.report()["transfers"][0]
        self.assertFalse(record["is_read"])
        self.assertTrue(record["completed"])

    def test_e70_disk_read_keeps_raw_page_zero_word(self):
        # Raw DMA must reach mathematical address 0, unlike operand resolution.
        zone = 1
        first_data = 0x1234567
        disk = [0] * (2 * ZONE_WORDS)
        disk[zone * ZONE_WORDS + 8] = first_data
        self.path.attach_disk(0, disk, read_only=True)

        self.step_e70(e70_disk(24, zone, is_read=True, page=0))

        self.assertEqual(self.machine.memory.read_math(0), first_data)
        self.assertEqual(self.machine.read(0), 0)

    def test_e70_control_word_is_read_from_m14_memory(self):
        # The ABI effective address is the C# M16 value; nonzero means the
        # control word itself is in memory, not in A.
        zone = 1
        disk = [0] * (2 * ZONE_WORDS)
        control = e70_disk(24, zone, is_read=True, page=1)
        self.machine.memory.write_math(0o500, control)
        self.path.attach_disk(0, disk, read_only=True)

        self.step_e70(control, address=0o500)

        self.assertEqual(self.machine.address.get_m(14), 0o500)
        fixation = self.path.report()["control_words"][0]
        self.assertEqual(fixation["abi_eff"], 0o500)
        self.assertEqual(fixation["m14_cell"], 0o500)
        self.assertTrue(fixation["m14_matches_abi"])
        self.assertIn("memory", fixation["source"])
        self.assertEqual(self.path.report()["transfers"][0]["control"]["value"],
                         control)

    # ── E70 drum ──────────────────────────────────────────────────────────
    def test_e70_drum_read_uses_controller_zero(self):
        zone = 5
        service = [0x100 + index for index in range(8)]
        data = [0x200 + index for index in range(1024)]
        drum = [0] * (256 * ZONE_WORDS)
        drum[zone * ZONE_WORDS:zone * ZONE_WORDS + 8] = service
        drum[zone * ZONE_WORDS + 8:zone * ZONE_WORDS + 8 + 1024] = data
        self.path.attach_drum(0, drum, read_only=True)
        self.assertTrue(self.path.ready()["drum1_free"])

        self.step_e70(e70_drum(0, zone, is_read=True, page=1))

        self.assertEqual(
            [self.machine.memory.read_math(8 + i) for i in range(8)],
            service)
        self.assertEqual(
            [self.machine.memory.read_math(1024 + i) for i in range(1024)],
            data)
        ready = self.path.ready()
        self.assertTrue(ready["drum1_free"])
        self.assertFalse(ready["drum2_free"])
        record = self.path.report()["transfers"][0]
        self.assertEqual(record["route"], "drum")
        self.assertEqual(record["controller"], 0)
        self.assertTrue(record["completed"])

    def test_e70_drum_write_uses_controller_one(self):
        zone = 3
        self.path.attach_drum(1, [0] * (256 * ZONE_WORDS), read_only=False)
        service = [0x300 + index for index in range(8)]
        data = [0x400 + index for index in range(1024)]
        for index, value in enumerate(service):
            self.machine.memory.write_math(16 + index, value)
        for index, value in enumerate(data):
            self.machine.memory.write_math(2048 + index, value)

        self.step_e70(e70_drum(1, zone, is_read=False, page=2))

        stored = self.path.adapter.engine.drums[1].words
        self.assertEqual(stored[zone * ZONE_WORDS:zone * ZONE_WORDS + 8],
                         service)
        self.assertEqual(
            stored[zone * ZONE_WORDS + 8:zone * ZONE_WORDS + 8 + 1024], data)
        self.assertTrue(self.path.ready()["drum2_free"])
        self.assertEqual(self.path.report()["transfers"][0]["controller"], 1)

    def test_e70_drum_sector_read_moves_two_service_words(self):
        zone, sector = 4, 1
        drum = [0] * (256 * ZONE_WORDS)
        service_offset = zone * ZONE_WORDS + sector * 2
        data_offset = zone * ZONE_WORDS + 8 + sector * 256
        drum[service_offset:service_offset + 2] = [0xC00, 0xC01]
        drum[data_offset:data_offset + 256] = [0xD00 + i for i in range(256)]
        self.path.attach_drum(0, drum, read_only=True)

        self.step_e70(e70_drum(0, zone, is_read=True, page=1, sector=sector,
                               sect_io=True))

        self.assertEqual(
            [self.machine.memory.read_math(10 + i) for i in range(2)],
            [0xC00, 0xC01])
        self.assertEqual(
            [self.machine.memory.read_math(1024 + i) for i in range(256)],
            [0xD00 + i for i in range(256)])
        record = self.path.report()["transfers"][0]
        self.assertEqual(record["words"], 2 + 256)
        self.assertTrue(record["completed"])

    # ── E74 ───────────────────────────────────────────────────────────────
    def test_e74_halts_through_the_machine_abi_without_devices(self):
        result = self.machine.step(D.encode_half("*74", 0))

        self.assertTrue(result.halted)
        self.assertTrue(self.machine.halted)
        self.assertTrue(self.path.halted)
        self.assertEqual(self.path.halts, [{"name": "*74", "eff": 0}])
        self.assertEqual(self.path.report()["transfers"], [])
        self.assertEqual(self.path.report()["transferred_words"], 0)

    def test_e74_can_raise_the_csharp_style_exception(self):
        machine = BlockMachine()
        path = HardwareIoPath(machine, e74_exception=True)
        machine.extracode = path

        with self.assertRaises(HardwareHalt) as raised:
            machine.step(D.encode_half("*74", 0o123))

        self.assertEqual(raised.exception.eff, 0o123)
        self.assertTrue(machine.halted)
        self.assertEqual(path.halts, [{"name": "*74", "eff": 0o123}])

    # ── unsupported extracodes ────────────────────────────────────────────
    def test_unsupported_extracodes_are_explicit_and_do_not_fake_success(self):
        self.machine.a.clock(0o123456)
        names = ("*50", "*61", "*63", "*64", "*67", "*72", "*75", "*76",
                 "*99")
        for name in names:
            with self.assertRaises(UnsupportedExtracode) as raised:
                self.path(name, 0o42, self.machine)
            self.assertEqual(raised.exception.name, name)
            self.assertTrue(raised.exception.reason)

        self.assertEqual(self.machine.a.value, 0o123456)
        self.assertFalse(self.machine.halted)
        self.assertEqual(self.path.transfers, [])
        self.assertEqual(len(self.path.rejected_calls), len(names))
        # E64 is refused because console_io does not give the full contract.
        e64 = self.path.report()["unsupported"]["*64"]
        self.assertIn("console_io", e64)

    def test_e70_missing_media_is_an_explicit_adapter_error(self):
        with self.assertRaises(UvuAdapterError):
            self.step_e70(e70_disk(24, 0, is_read=True))
        self.assertEqual(self.path.transfers, [])
        self.assertFalse(self.path.control_words[0]["accepted"])

    # ── no host service ───────────────────────────────────────────────────
    def test_no_blockio_or_dubnaio_service_is_invoked(self):
        calls = []

        def forbidden(*args, **kwargs):
            calls.append((args, kwargs))
            raise AssertionError("a hosted block-I/O service was invoked")

        disk = [0] * ZONE_WORDS
        self.path.attach_disk(0, disk, read_only=True)
        with mock.patch.object(BlockIo, "__call__", forbidden), \
                mock.patch.object(DubnaIO, "e70", forbidden), \
                mock.patch.object(DubnaIO, "e64", forbidden):
            self.step_e70(e70_disk(24, 0, is_read=True))

        self.assertEqual(calls, [])
        import hardware_io_path as module
        self.assertNotIn("BlockIo", vars(module))
        self.assertNotIn("DubnaIO", vars(module))
        self.assertIn("none", self.path.report()["host_services"])

    # ── ready state and scheduled transfers ───────────────────────────────
    def test_ready_bits_clear_at_begin_and_set_after_run_pending(self):
        machine = BlockMachine()
        path = HardwareIoPath(machine, auto_run=False)
        machine.extracode = path
        path.attach_drum(0, [0] * (256 * ZONE_WORDS), read_only=True)
        self.assertTrue(path.ready()["drum1_free"])

        machine.a.clock(e70_drum(0, 0, is_read=True))
        machine.step(D.encode_half("*70", 0))

        self.assertEqual(path.status()["pending"], 1)
        self.assertFalse(path.ready()["drum1_free"])
        record = path.report()["transfers"][0]
        self.assertFalse(record["completed"])
        self.assertEqual(record["words"], 0)

        self.assertEqual(path.run_pending(), 1032)

        self.assertEqual(path.status()["pending"], 0)
        self.assertTrue(path.ready()["drum1_free"])
        record = path.report()["transfers"][0]
        self.assertTrue(record["completed"])
        self.assertEqual(record["words"], record["words_planned"])
        self.assertTrue(record["ready_after"])

    # ── report ────────────────────────────────────────────────────────────
    def test_report_contains_required_sections(self):
        self.path.attach_disk(0, [0] * ZONE_WORDS, read_only=True)
        self.step_e70(e70_disk(24, 0, is_read=True))

        report = self.path.report()
        self.assertEqual(report["timing_status"], "unknown")
        for key in ("supported", "unsupported", "transfers", "assumptions",
                    "unmodelled"):
            self.assertIn(key, report)
        self.assertIn("*70", report["supported"])
        self.assertIn("*74", report["supported"])
        for name in ("*64", "*50", "*61"):
            self.assertIn(name, report["unsupported"])
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertEqual(len(report["transfers"]), 1)
        self.assertEqual(report["transfer_count"], 1)
        self.assertTrue(report["control_words"][0]["m14_matches_abi"])
        self.assertIn("BlockIo/DubnaIO", report["host_services"])


if __name__ == "__main__":
    unittest.main()
