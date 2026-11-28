"""Hosted E57 tape service, ported from the C# reference.

This is an explicitly hosted diagnostic service. It does not install or
execute a guest *57 handler and it is not a hardware OS boot.
"""
from pathlib import Path
import sys
import tempfile
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "harness"))
sys.path.insert(0, str(SIM / "chips"))
import dubna as D  # noqa: E402
from block_io import BlockIo, TAPE_LIBRAR_12, TAPE_MONSYS  # noqa: E402
from decoder import decode  # noqa: E402
from machine_core import BlockMachine  # noqa: E402


class BlockIoE57Tests(unittest.TestCase):
    def _machine(self, tapes_dir):
        machine = BlockMachine()
        io = BlockIo(machine, tapes_dir=tapes_dir, hosted_e57=True)
        machine.extracode = io
        return machine, io

    def _step_e57(self, machine, subcommand):
        machine.step(D.encode_half("*57", subcommand))

    def test_find_monsys_returns_unit_24(self):
        tapes = SIM / "tapes"
        machine, io = self._machine(tapes)
        io.mount_disk(24, tapes / "monsys.9", tapes, volume_id=TAPE_MONSYS)
        machine.a.clock(TAPE_MONSYS)
        self._step_e57(machine, 0o57)  # FIND
        self.assertEqual(machine.a.value, 24)
        self.assertEqual(io.unhandled, ())

    def test_assign_find_and_release_follow_c_tape_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            tapes = Path(tmp)
            (tapes / "librar.12").write_bytes(b"")
            machine, io = self._machine(tapes)

            machine.address.set_m(13, 29)
            machine.a.clock(TAPE_LIBRAR_12)
            self._step_e57(machine, 0o2000)  # ASSIGN
            self.assertEqual(machine.a.value, 29)
            self.assertEqual(io.io.mounts[29], "librar.12")

            machine.a.clock(TAPE_LIBRAR_12)
            self._step_e57(machine, 0o57)  # FIND
            self.assertEqual(machine.a.value, 29)

            machine.a.clock(1 << 42)  # bit 47 - (29 - 24)
            self._step_e57(machine, 0o4000)  # RELEASE
            self.assertEqual(machine.a.value, 0)
            self.assertNotIn(29, io.io.mounts)

            machine.a.clock(TAPE_LIBRAR_12)
            self._step_e57(machine, 0o57)  # FIND after release
            self.assertEqual(machine.a.value, 0)

    def test_e57_stays_out_of_the_default_block_support_matrix(self):
        instruction = decode(D.encode_half("*57", 0o57))
        self.assertFalse(instruction.block_supported)
        machine = BlockMachine(
            extracode=lambda *args: self.fail("default *57 reached a host callback"))
        with self.assertRaises(Exception):
            machine.step(D.encode_half("*57", 0o57))


if __name__ == "__main__":
    unittest.main()
