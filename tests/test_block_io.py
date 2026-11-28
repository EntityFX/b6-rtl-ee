import sys
from pathlib import Path
import tempfile
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "harness"))
sys.path.insert(0, str(SIM / "chips"))
import dubna as D  # noqa: E402
from block_io import BlockIo, TAPE_MONSYS  # noqa: E402
from machine_core import BlockMachine  # noqa: E402


class BlockIoTests(unittest.TestCase):
    def run_dub(self, name):
        job = D.parse_dub(SIM / "dubs" / name)
        machine = BlockMachine()
        machine.load_words(job.raw_words, job.trans_main or 0o1000)
        io = BlockIo(machine)
        machine.extracode = io
        machine.run(max_steps=50_000)
        return machine, io.finish()

    def test_hello_e64_output(self):
        machine, output = self.run_dub("hello.dub")
        self.assertTrue(machine.halted)
        self.assertIn("HI", output)
        # C# _e64SkipLines starts at 0; only later lines get one newline.
        self.assertFalse(output.startswith("\n"))

    def test_sum10_e64_output(self):
        machine, output = self.run_dub("sum10.dub")
        self.assertTrue(machine.halted)
        self.assertIn("0000000000000000", output)

    def test_math_e50_is_reached(self):
        machine, output = self.run_dub("math.dub")
        self.assertTrue(machine.halted)

    def test_e75_stores_a_at_effective_address(self):
        machine = BlockMachine()
        io = BlockIo(machine)
        machine.extracode = io
        machine.a.clock(0o123456)
        machine.step(D.encode_half("*75", 0o500))
        self.assertEqual(machine.memory.read_math(0o500), 0o123456)
        self.assertEqual(machine.address.get_m(14), 0o500)

    def test_e72_only_documented_noop_subcommands(self):
        machine = BlockMachine()
        io = BlockIo(machine)
        machine.extracode = io
        machine.a.clock(0o123)
        for sub in (4, 8, 0o7777):
            machine.step(D.encode_half("*72", sub))
            self.assertEqual(machine.a.value, 0o123)
        with self.assertRaises(NotImplementedError):
            io("*72", 1, machine)

    def test_e61_non_plotter_resets_a(self):
        machine = BlockMachine()
        io = BlockIo(machine)
        machine.extracode = io
        machine.a.clock(0o123456)
        machine.step(D.encode_half("*61", 0o62))
        self.assertEqual(machine.a.value, 0)
        self.assertEqual(machine.address.get_m(14), 0o62)

    def test_e61_plotter_is_explicitly_unsupported(self):
        machine = BlockMachine()
        io = BlockIo(machine)
        with self.assertRaises(NotImplementedError):
            io("*61", 0x7FFF, machine)

    def test_e76_only_documented_noop_subcommands(self):
        machine = BlockMachine()
        io = BlockIo(machine)
        machine.extracode = io
        machine.a.clock(0o123)
        for sub in (0, 1, 10, 0o7777):
            machine.step(D.encode_half("*76", sub))
            self.assertEqual(machine.a.value, 0o123)
        with self.assertRaises(NotImplementedError):
            io("*76", 2, machine)

    def test_extracode_consumes_both_halves_and_sets_logical_mode(self):
        machine = BlockMachine()
        machine.extracode = lambda name, eff, cpu: None
        machine.memory.write_math(0o1000, D.encode_half("*50", 0) << 24)
        machine.memory.write_math(0o1001, D.encode_half("stop", 0) << 24)
        machine.fetch.branch(0o1000)
        machine.step()
        self.assertEqual(machine.fetch.k, 0o1001)
        self.assertEqual(machine.fetch.half, 0)
        self.assertEqual(machine.mode, 4)

    def test_drum_unit_zero_write_read_roundtrip(self):
        machine = BlockMachine()
        for i in range(8):
            machine.memory.write_math(0o2000 + i, 0o1000 + i)
        io = BlockIo(machine)
        # unit 0, page 1 (0o2000), tract 0, write
        machine.a.clock(1 << 30)
        io("*70", 0, machine)
        for i in range(8):
            machine.memory.write_math(0o2000 + i, 0)
        # unit 0, page 1, tract 0, read (bit 39)
        machine.a.clock((1 << 30) | (1 << 39))
        io("*70", 0, machine)
        self.assertEqual([machine.read(0o2000 + i) for i in range(8)],
                         [0o1000 + i for i in range(8)])
        self.assertEqual(io.unhandled, ())

    def test_e70_transfer_keeps_raw_page_zero_word(self):
        # C# TapeImage transfers read/write IMemory directly; only operand
        # resolution turns address 0 into the zero operand.  Losing word 0 here
        # silently corrupts every later drum image loaded from page 0.
        machine, io, words = self._mount_fake_disk()
        machine.a.clock((24 << 12) | (1 << 39) | 1)  # disk 24, page 0, zone 1, read
        io("*70", 0, machine)
        self.assertEqual(machine.memory.read_math(0), words[1024])
        self.assertEqual(machine.read(0), 0)  # operand path is still zero
        machine.a.clock(16 << 12)  # drum 16, page 0, tract 0, write
        io("*70", 0, machine)
        machine.a.clock((16 << 12) | (1 << 30) | (1 << 39))  # read into page 1
        io("*70", 0, machine)
        self.assertEqual(machine.memory.read_math(0o2000), words[1024])

    def _mount_fake_disk(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        words = [zone * 0x10000 + index for zone in range(8)
                 for index in range(1024)]
        path = root / "disk.bin"
        path.write_bytes(b"".join(word.to_bytes(6, "big") for word in words))
        machine = BlockMachine()
        io = BlockIo(machine)
        io.mount_disk(24, path, root)
        return machine, io, words

    def test_physio_uses_tract_and_sector_not_zone_field(self):
        machine, io, words = self._mount_fake_disk()
        zone = 1 | (2 << 6) | (0o17 << 8)  # zone field has garbage above bits 0..7
        ctrl = ((17 << 12) | (1 << 30) | zone | (1 << 38) | (1 << 39) | (1 << 47))
        machine.a.clock(ctrl)
        io("*70", 0, machine)
        offset = 1 * 1024 + 2 * 256
        self.assertEqual([machine.read(1024 + i) for i in range(256)],
                         words[offset:offset + 256])

    def test_physio_sector_honours_paragraph_address(self):
        machine, io, words = self._mount_fake_disk()
        ctrl = ((17 << 12) | (1 << 30) | (2 << 24) | (3 << 6)
                | (1 << 38) | (1 << 39) | (1 << 47))
        machine.a.clock(ctrl)
        io("*70", 0, machine)
        offset = 3 * 256  # tract 0, sector 3
        base = (1 << 10) + (2 << 8)
        self.assertEqual([machine.memory.read_math(base + i) for i in range(256)],
                         words[offset:offset + 256])

    def test_hosted_e70_writes_physical_memory_not_the_remapped_math_page(self):
        # C# hosted services receive IHostMemory: E70's page field is a physical
        # address.  A live RP map must not redirect the transfer.
        machine, io, words = self._mount_fake_disk()
        machine.memory.mapping.set_page(31, 30)
        ctrl = ((17 << 12) | (31 << 30) | (1 << 38) | (1 << 39))
        machine.a.clock(ctrl)
        io("*70", 0, machine)
        physical = 31 * 1024
        self.assertEqual([machine.memory.read_raw(physical + i) for i in range(16)],
                         words[:16])
        self.assertEqual([machine.memory.read_raw(30 * 1024 + i) for i in range(16)],
                         [0] * 16)
        self.assertEqual(machine.memory.read_raw(physical + 1), words[1])
        self.assertNotEqual(machine.memory.read_math(physical + 1), words[1])

    def test_physio_clone_survives_e57_release_and_remount(self):
        # C# MapDrumToDisk clones disk 24 once at MONSYS boot.  E57 RELEASE and a
        # later ASSIGN of unit 24 must not replace the private physIo image.
        machine, io, words = self._mount_fake_disk()
        directory = Path(io.disk_paths[24].parent)
        empty = directory / "empty.bin"
        empty.write_bytes(bytes(1024 * 1024 * 6))
        io._release_tapes(1 << 47)  # unit 24
        io.mount_disk(24, empty, directory)
        ctrl = ((17 << 12) | (31 << 30) | (1 << 38) | (1 << 39))
        machine.a.clock(ctrl)
        io("*70", 0, machine)
        self.assertEqual([machine.memory.read_raw(31 * 1024 + i) for i in range(16)],
                         words[:16])
        self.assertNotEqual(io.mapped_disk_words[:16], [0] * 16)

    def test_e57_assign_after_release_remounts_disk_by_volume_id(self):
        # C# keeps TapeImage objects after RELEASE.  A fixture exports the MONSYS
        # image under its own name, so ASSIGN must remount that same file instead
        # of creating an empty scratch disk with the same volume id.
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        words = [zone * 0x10000 + index for zone in range(8)
                 for index in range(1024)]
        path = root / "exported-disk.bin"
        path.write_bytes(b"".join(word.to_bytes(6, "big") for word in words))
        machine = BlockMachine()
        io = BlockIo(machine)
        io.mount_disk(24, path, root, volume_id=TAPE_MONSYS)
        io._release_tapes(1 << 47)  # unit 24
        self.assertIsNone(io.io.mounts.get(24))
        self.assertNotIn(24, io.io.disk_images)
        self.assertTrue(io._mount_tape(TAPE_MONSYS, 24, False))
        self.assertEqual(io.io.mounts.get(24), path.name)
        ctrl = (1 | (2 << 30) | (24 << 12) | (1 << 39))
        machine.a.clock(ctrl)
        io("*70", 0, machine)
        offset = 1 * 1024
        self.assertEqual([machine.memory.read_raw(2048 + i) for i in range(16)],
                         words[offset:offset + 16])
        self.assertNotIn(24, io.io.disk_images)

    def test_non_physio_drum_does_not_touch_mapped_disk(self):
        machine, io, words = self._mount_fake_disk()
        before = list(io.mapped_disk_words)
        for i in range(1024):
            machine.memory.write_math(1024 + i, 0o777000 + i)
        machine.a.clock((17 << 12) | (1 << 30) | 1)  # drum 17, page 1, tract 1
        io("*70", 0, machine)
        self.assertEqual(io.drums[17].data[1024:2048],
                         [0o777000 + i for i in range(1024)])
        self.assertEqual(io.mapped_disk_words, before)

    def test_missing_callback_is_still_explicit(self):
        job = D.parse_dub(SIM / "dubs" / "hello.dub")
        machine = BlockMachine()
        machine.load_words(job.raw_words, job.trans_main or 0o1000)
        with self.assertRaises(Exception):
            machine.run(max_steps=100)


if __name__ == "__main__":
    unittest.main()
