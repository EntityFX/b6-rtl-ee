"""Tests for the opt-in hardware I/O profile (no hosted block I/O)."""
import json
import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
import hardware_io_profile as profile_module  # noqa: E402
from hardware_io_path import HardwareIoPath, UnsupportedExtracode  # noqa: E402
from machine_core import BlockMachine  # noqa: E402
from mass_storage import MassStorage  # noqa: E402
from uvu_transfer import ZONE_WORDS  # noqa: E402

MASK48 = (1 << 48) - 1
DRUM_WORDS = 256 * ZONE_WORDS

# Minimal short-extracode encoding (harness/dubna is deliberately not imported).
EXTRA_OP = {"*50": 40, "*61": 49, "*64": 52, "*70": 56, "*74": 60}


def extra_half(name, eff=0):
    eff &= 0x7FFF
    half = (EXTRA_OP[name] << 12) | (eff & 0xFFF)
    if eff & 0x7000:
        half |= 1 << 18
    return half & 0xFFFFFF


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


class HardwareIoProfileTests(unittest.TestCase):
    def setUp(self):
        self.machine = BlockMachine()
        self.profile = profile_module.HardwareIoProfile(self.machine)
        self.path = self.profile.path

    def step_e70(self, control, address=0):
        """Issue *70 through the real machine ABI (M14 is written by core)."""
        self.machine.a.clock(control & MASK48)
        return self.machine.step(extra_half("*70", address))

    # ── attachment ────────────────────────────────────────────────────────
    def test_attach_wires_both_objects_to_one_engine_and_raw_callbacks(self):
        self.assertIs(self.machine.extracode, self.path)
        self.assertIsInstance(self.path, HardwareIoPath)
        self.assertIsInstance(self.profile.storage, MassStorage)
        self.assertIs(self.path.adapter, self.profile.storage.adapter)
        self.assertIs(self.path.adapter.engine,
                      self.profile.storage.adapter.engine)
        self.assertIs(self.profile.storage.read_raw.__self__, self.machine.memory)
        self.assertIs(self.profile.storage.write_raw.__self__, self.machine.memory)
        callbacks = self.profile.report()["callbacks"]
        self.assertTrue(callbacks["read_callable"])
        self.assertTrue(callbacks["write_callable"])
        self.assertTrue(callbacks["shared_adapter"])
        self.assertEqual(callbacks["read_raw"], "machine.memory.read_math")

    def test_existing_service_is_not_silently_replaced(self):
        machine = BlockMachine()
        sentinel = lambda *args, **kwargs: None  # noqa: E731
        machine.extracode = sentinel
        with self.assertRaises(profile_module.HardwareIoProfileError):
            profile_module.HardwareIoProfile(machine)
        self.assertIs(machine.extracode, sentinel)

        explicit = profile_module.HardwareIoProfile(machine,
                                                    replace_extracode=True)
        self.assertIs(machine.extracode, explicit.path)
        self.assertIsNotNone(explicit.report()["replaced_extracode"])

    def test_unbound_profile_has_no_machine_and_never_changes_default(self):
        profile = profile_module.HardwareIoProfile()
        self.assertFalse(profile.attached)
        self.assertIsNone(profile.machine)
        self.assertIsNone(profile.path)
        self.assertIsNone(profile.storage)
        default_machine = BlockMachine()
        self.assertIsNone(default_machine.observe_modules)
        self.assertIsNone(default_machine.extracode)
        with self.assertRaises(profile_module.HardwareIoProfileError):
            profile.attach_disk(0, [0] * ZONE_WORDS)

    # ── E70 disk ──────────────────────────────────────────────────────────
    def test_disk_read_moves_real_words_through_callbacks(self):
        zone = 1
        service = [0x500 + index for index in range(8)]
        data = [0x600 + index for index in range(1024)]
        disk = [0] * (2 * ZONE_WORDS)
        disk[zone * ZONE_WORDS:zone * ZONE_WORDS + 8] = service
        disk[zone * ZONE_WORDS + 8:zone * ZONE_WORDS + 8 + 1024] = data
        self.profile.attach_disk(0, disk, read_only=True)

        result = self.step_e70(e70_disk(24, zone, is_read=True, page=1))

        self.assertFalse(result.halted)
        self.assertEqual(
            [self.machine.memory.read_math(24 + index)
             for index in range(8)], service)
        self.assertEqual(
            [self.machine.memory.read_math(1024 + index)
             for index in range(1024)], data)
        self.assertTrue(self.path.ready()["channel3_free"])
        self.assertEqual(self.path.status()["transferred_words"], 1032)
        record = self.profile.report()["transfers"][0]
        self.assertEqual(record["route"], "disk")
        self.assertEqual(record["unit"], 24)
        self.assertTrue(record["is_read"])
        self.assertTrue(record["completed"])
        self.assertEqual(record["words"], 1032)
        self.assertEqual(self.profile.report()["last_route"]["route"], "disk")

    def test_disk_write_reads_memory_and_changes_media(self):
        self.profile.attach_disk(0, [0] * ZONE_WORDS, read_only=False)
        service = [0x700 + index for index in range(8)]
        data = [(0x800 + index) & MASK48 for index in range(1024)]
        for index, value in enumerate(service):
            self.machine.memory.write_math(24 + index, value)
        for index, value in enumerate(data):
            self.machine.memory.write_math(2048 + index, value)

        self.step_e70(e70_disk(24, 0, is_read=False, page=2))

        stored = self.profile.snapshot_disk(0)
        self.assertEqual(stored[:8], service)
        self.assertEqual(stored[8:8 + 1024], data)
        record = self.profile.report()["transfers"][0]
        self.assertFalse(record["is_read"])
        self.assertTrue(record["completed"])

    def test_buffered_machine_write_is_published_before_raw_disk_write(self):
        self.profile.attach_disk(0, [0] * ZONE_WORDS, read_only=False)
        self.machine.write(24, 0o777)
        self.assertEqual(self.machine.memory.read_math(24), 0)

        self.step_e70(e70_disk(24, 0, is_read=False, page=1))

        self.assertEqual(self.machine.memory.read_math(24), 0o777)
        self.assertEqual(self.profile.snapshot_disk(0)[0], 0o777)

    # ── E70 drum ──────────────────────────────────────────────────────────
    def test_drum_read_uses_controller_zero(self):
        zone = 5
        service = [0x100 + index for index in range(8)]
        data = [0x200 + index for index in range(1024)]
        drum = [0] * DRUM_WORDS
        drum[zone * ZONE_WORDS:zone * ZONE_WORDS + 8] = service
        drum[zone * ZONE_WORDS + 8:zone * ZONE_WORDS + 8 + 1024] = data
        self.profile.attach_drum(0, drum, read_only=True)
        self.assertTrue(self.path.ready()["drum1_free"])

        self.step_e70(e70_drum(0, zone, is_read=True, page=1))

        self.assertEqual(
            [self.machine.memory.read_math(8 + index)
             for index in range(8)], service)
        self.assertEqual(
            [self.machine.memory.read_math(1024 + index)
             for index in range(1024)], data)
        self.assertTrue(self.path.ready()["drum1_free"])
        self.assertFalse(self.path.ready()["drum2_free"])
        record = self.profile.report()["transfers"][0]
        self.assertEqual(record["route"], "drum")
        self.assertEqual(record["controller"], 0)
        self.assertTrue(record["completed"])

    def test_drum_write_uses_controller_one(self):
        zone = 3
        self.profile.attach_drum(1, [0] * DRUM_WORDS, read_only=False)
        service = [0x300 + index for index in range(8)]
        data = [0x400 + index for index in range(1024)]
        for index, value in enumerate(service):
            self.machine.memory.write_math(16 + index, value)
        for index, value in enumerate(data):
            self.machine.memory.write_math(2048 + index, value)

        self.step_e70(e70_drum(1, zone, is_read=False, page=2))

        stored = self.profile.snapshot_drum(1)
        offset = zone * ZONE_WORDS
        self.assertEqual(stored[offset:offset + 8], service)
        self.assertEqual(stored[offset + 8:offset + 8 + 1024], data)
        self.assertTrue(self.path.ready()["drum2_free"])
        self.assertEqual(self.profile.report()["last_route"]["controller"], 1)

    def test_drum_sector_read_moves_two_service_words(self):
        zone, sector = 4, 1
        drum = [0] * DRUM_WORDS
        drum[zone * ZONE_WORDS + sector * 2:
             zone * ZONE_WORDS + sector * 2 + 2] = [0xC00, 0xC01]
        offset = zone * ZONE_WORDS + 8 + sector * 256
        drum[offset:offset + 256] = [0xD00 + index for index in range(256)]
        self.profile.attach_drum(0, drum, read_only=True)

        self.step_e70(e70_drum(0, zone, is_read=True, page=1, sector=sector,
                               sect_io=True))

        self.assertEqual(
            [self.machine.memory.read_math(10 + index)
             for index in range(2)], [0xC00, 0xC01])
        self.assertEqual(
            [self.machine.memory.read_math(1024 + index)
             for index in range(256)], [0xD00 + index for index in range(256)])
        self.assertEqual(self.profile.report()["transfers"][0]["words"], 258)

    # ── control word ABI ──────────────────────────────────────────────────
    def test_control_word_is_read_from_m14_cell(self):
        control = e70_disk(24, 1, is_read=True, page=1)
        decoy = e70_disk(24, 0, is_read=False, page=0)
        self.machine.memory.write_math(0o500, control)
        self.profile.attach_disk(0, [0] * (2 * ZONE_WORDS), read_only=True)

        self.machine.a.clock(decoy)
        self.machine.step(extra_half("*70", 0o500))

        self.assertEqual(self.machine.address.get_m(14), 0o500)
        fixation = self.path.control_words[0]
        self.assertEqual(fixation["abi_eff"], 0o500)
        self.assertEqual(fixation["m14_cell"], 0o500)
        self.assertTrue(fixation["m14_matches_abi"])
        self.assertIn("memory", fixation["source"])
        self.assertEqual(fixation["value"], control)
        self.assertTrue(fixation["accepted"])
        record = self.profile.report()["transfers"][0]
        self.assertEqual(record["control"]["value"], control)

    def test_eff_zero_takes_control_from_accumulator(self):
        control = e70_disk(24, 1, is_read=True, page=1)
        self.profile.attach_disk(0, [0] * (2 * ZONE_WORDS), read_only=True)

        self.step_e70(control, address=0)

        fixation = self.path.control_words[0]
        self.assertEqual(fixation["abi_eff"], 0)
        self.assertTrue(fixation["source"].startswith("A"))
        self.assertEqual(fixation["value"], control)

    def test_dma_address_zero_is_a_real_memory_cell(self):
        first_data = 0x1234567
        disk = [0] * ZONE_WORDS
        disk[8] = first_data
        self.profile.attach_disk(0, disk, read_only=True)

        self.step_e70(e70_disk(24, 0, is_read=True, page=0))

        self.assertEqual(self.machine.memory.read_math(0), first_data)
        self.assertEqual(self.machine.read(0), 0)
        self.assertEqual(self.path.control_words[0]["abi_eff"], 0)

    def test_scheduled_transfer_runs_only_on_explicit_run_pending(self):
        machine = BlockMachine()
        profile = profile_module.HardwareIoProfile(machine, auto_run=False)
        path = profile.path
        profile.attach_drum(0, [0] * DRUM_WORDS, read_only=True)

        machine.a.clock(e70_drum(0, 0, is_read=True, page=1))
        machine.step(extra_half("*70", 0))

        self.assertEqual(profile.status()["pending"], 1)
        self.assertFalse(path.report()["transfers"][0]["completed"])
        self.assertEqual(self.machine.memory.read_math(1024), 0)
        self.assertEqual(profile.run_pending(), 1032)
        self.assertEqual(profile.status()["pending"], 0)
        self.assertTrue(profile.report()["transfers"][0]["completed"])

    # ── E74 and unsupported extracodes ────────────────────────────────────
    def test_e74_halts_without_any_device_or_transfer(self):
        result = self.machine.step(extra_half("*74", 0))

        self.assertTrue(result.halted)
        self.assertTrue(self.machine.halted)
        self.assertTrue(self.path.halted)
        self.assertEqual(self.path.halts, [{"name": "*74", "eff": 0}])
        self.assertEqual(self.profile.report()["transfers"], [])
        self.assertEqual(self.profile.report()["transferred_words"], 0)
        self.assertEqual(self.profile.storage.transfers, [])

    def test_unsupported_extracodes_raise_explicitly(self):
        self.machine.a.clock(0o123456)
        for name in ("*64", "*50", "*61"):
            with self.assertRaises(UnsupportedExtracode) as raised:
                self.machine.step(extra_half(name, 0o42))
            self.assertEqual(raised.exception.name, name)
            self.assertTrue(raised.exception.reason)
        with self.assertRaises(UnsupportedExtracode) as raised:
            self.path("*99", 0o42, self.machine)
        self.assertEqual(raised.exception.name, "*99")

        self.assertEqual(self.machine.a.value, 0o123456)
        self.assertFalse(self.machine.halted)
        self.assertEqual(self.path.transfers, [])
        self.assertEqual(len(self.path.rejected_calls), 4)
        report = self.profile.report()
        for name in ("*64", "*50", "*61"):
            self.assertIn(name, report["unsupported"])

    # ── no hosted substitute ──────────────────────────────────────────────
    def test_no_blockio_or_host_modules_are_imported_or_installed(self):
        self.assertIs(self.machine.extracode, self.path)
        self.assertEqual(type(self.path).__module__, "hardware_io_path")
        self.assertNotEqual(type(self.path).__name__, "BlockIo")
        for symbol in ("BlockIo", "DubnaIO", "block_io", "dubna", "drum"):
            self.assertNotIn(symbol, vars(profile_module))
        self.assertIn("none", self.profile.report()["host_services"])

    # ── report ────────────────────────────────────────────────────────────
    def test_report_sections_and_json_serializability(self):
        unbound = profile_module.HardwareIoProfile().report()
        self.assertEqual(unbound["profile"], "hardware-io")
        self.assertFalse(unbound["attached"])
        self.assertEqual(unbound["transfers"], [])
        self.assertEqual(unbound["timing_status"], "unknown")
        for key in ("routes", "callbacks", "assumptions", "unmodelled"):
            self.assertTrue(unbound[key])
        json.dumps(unbound)

        self.profile.attach_disk(0, [0] * ZONE_WORDS, read_only=True)
        self.step_e70(e70_disk(24, 0, is_read=True, page=1))
        report = self.profile.report()

        for key in ("profile", "attached", "routes", "callbacks", "transfers",
                    "assumptions", "unmodelled"):
            self.assertIn(key, report)
        self.assertEqual(report["timing_status"], "unknown")
        self.assertTrue(report["attached"])
        self.assertEqual(report["machine"], "BlockMachine")
        self.assertEqual(report["transfer_count"], 1)
        self.assertEqual(report["storage_transfers"], 0)
        self.assertEqual(report["pending"], 0)
        self.assertIn("*70", report["supported"])
        self.assertIn("*74", report["supported"])
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertTrue(report["control_words"][0]["m14_matches_abi"])
        self.assertEqual(report["storage"]["images"]["mounted_disks"], 1)
        self.assertTrue(all(not key.startswith("_")
                            for key in report["transfers"][0]))
        json.dumps(report)


if __name__ == "__main__":
    unittest.main()
