"""Opt-in, trace-bound *70 guest-entry experiment; not an OS boot test.

The test driver explicitly bridges the decoded instruction to the isolated ABI
harness and then probes the adapter. Neither bridge is machine runtime wiring.
The synthetic guest code reads the control word, but does not implement *70.
"""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from decoder import decode  # noqa: E402
from guest_handler_harness import GuestHandlerAbiHarness  # noqa: E402
from machine_core import BlockMachine  # noqa: E402
from supervisor_block import EXTRACODE, INTERRUPT  # noqa: E402
from uvu_adapter import UvuAdapter, UvuAdapterError  # noqa: E402
from uvu_block import decode_e70  # noqa: E402

FIXTURE = Path(os.environ.get("BESM6_FIXTURES_ROOT", SIM / "reports")) / "csharp-fortran"
MEMORY_SHA256 = "86d1184237a55ba232194a002ae689d597bea8c4d9985f5b45708b65d1ae5c71"
DISK_SHA256 = "e26a2036011bc33a2671b052ea63eaa60b6f577235cfe7080837978d1df1118b"
SECTOR_SHA256 = "71dbe8b716ceeaffb7bf99d582d1f791ea7791df60e7ecf1626b09aa87b03699"
CONTROL = 0x80C000011081


class MonsysFirstE70GuestPathTest(unittest.TestCase):
    def test_bootstrap_guest_entry_and_explicit_mapped_disk_refusal(self):
        if not FIXTURE.exists() and "BESM6_FIXTURES_ROOT" not in os.environ:
            self.skipTest("C# fixture not installed; see docs/monsys-bootstrap.md")
        fixture = json.loads((FIXTURE / "fixture.json").read_text(encoding="utf-8"))
        image = (FIXTURE / fixture["memory"]["file"]).read_bytes()
        self.assertEqual(fixture["loadKind"], "hosted-monsys-bootstrap")
        self.assertEqual(fixture["memory"]["format"], "word48-be6")
        self.assertEqual(fixture["memory"]["sha256"], MEMORY_SHA256)
        self.assertEqual(sha256(image).hexdigest(), MEMORY_SHA256)
        self.assertEqual(len(image), 32768 * 6)
        disk = next(m for m in fixture["media"]
                    if m["kind"] == "Disk" and m["unit"] == 24)
        disk_image = (FIXTURE / disk["file"]).read_bytes()  # offline oracle only
        self.assertEqual((disk["format"], disk["readOnly"], disk["sha256"]),
                         ("word48-be6", True, DISK_SHA256))
        self.assertEqual(sha256(disk_image).hexdigest(), DISK_SHA256)
        # Hosted reference maps drum 17 to disk 24, zone 1, sector 2.
        sector = disk_image[(1024 + 2 * 256) * 6:(1024 + 3 * 256) * 6]
        self.assertEqual(len(sector), 256 * 6)
        self.assertEqual(sha256(sector).hexdigest(), SECTOR_SHA256)
        self.assertEqual(fixture["cpu"], {
            "k": 0o2010, "a": 0, "y": 0, "r": 0, "c": 0,
            "applyC": False, "rightHalf": False, "m": [0] * 16,
        })

        machine = BlockMachine()
        self.assertIsNone(machine.extracode)
        for address in range(32768):
            machine.memory.write_math(address, int.from_bytes(
                image[address * 6:address * 6 + 6], "big"))
        machine.fetch.branch(fixture["cpu"]["k"])
        self.assertEqual(machine.memory.read_math(0o2010), 0x1A7FFB038602)
        self.assertEqual(machine.memory.read_math(0o3002), CONTROL)

        # Execute the real first half; the following half is the first *70.
        first = machine.step()
        self.assertEqual(first.name, "vtm")
        self.assertEqual(machine.address.get_m(1), 0o77773)
        self.assertEqual((machine.fetch.k, machine.fetch.half), (0o2010, 1))
        half = machine.fetch.fetch(machine.memory.read_math)
        instruction = decode(half)
        self.assertEqual((half, instruction.name, instruction.addr, instruction.reg),
                         (0x038602, "*70", 0o3002, 0))
        self.assertFalse(machine.address.apply_c)
        eff = machine.address.effective(instruction.addr, instruction.reg)
        self.assertEqual(eff, 0o3002)

        fields = decode_e70(CONTROL)
        self.assertEqual((fields.is_read, fields.phys_io, fields.sect_io,
                          fields.unit, fields.tract, fields.sector,
                          fields.paragraph, fields.mem_address, fields.words,
                          fields.mapped_disk),
                         (True, True, True, 17, 1, 2, 0, 0, 256, True))

        # This is a test-driver bridge, not BlockMachine's normal dispatch.
        # The fixture has no MONSYS handler at 0570: install only a synthetic
        # guest XTA that reads the observed control word, not a fake *70 handler.
        self.assertEqual(machine.memory.read_math(0o570), 0)
        harness = GuestHandlerAbiHarness(machine)
        harness.install_handler_stub([(0o10 << 12) | eff], addr=0o570)
        # The fixture has no supervisor state; this is BlockMachine's default,
        # not a reconstructed MONSYS entry mode.
        self.assertEqual((machine.supervisor_block.mode,
                          machine.supervisor_block.status), (INTERRUPT, 0o2017))
        entry = harness.deliver_extracode(0o70, eff, 0o2011)
        self.assertEqual(entry["vector"], 0o570)
        self.assertEqual(entry["transfer"]["extracode_address"], 0o3002)
        self.assertEqual((entry["after"]["k"], entry["after"]["h"],
                          entry["after"]["mode"], entry["after"]["m26"]),
                         (0o570, 0, EXTRACODE, 0o2011))
        self.assertEqual(entry["after"]["m23"], 0o2013)
        # The opt-in harness now commits CpuTransfer.extracode_address to M14,
        # matching the C# E70 exec-address cell. The guest XTA indexes M0 and
        # still reads the control word from that address.
        self.assertEqual(machine.address.get_m(14), 0o3002)
        self.assertEqual(entry["after"]["m14"], 0o3002)
        guest = machine.step()
        self.assertEqual((guest.name, guest.eff), ("xta", 0o3002))
        self.assertEqual(machine.a.value, CONTROL)
        self.assertEqual((machine.fetch.k, machine.fetch.half), (0o570, 1))

        # Separately probe the actual adapter with the guest-observed value.
        # This is not a guest-issued device request or a completed transfer.
        adapter = UvuAdapter(machine.memory.read_math, machine.memory.write_math,
                             uvu_block=machine.uvu_block)
        before = [machine.memory.read_math(i) for i in range(32768)]
        with self.assertRaisesRegex(UvuAdapterError, "physIo/MapDrumToDisk"):
            adapter.begin_e70(machine.a.value)
        self.assertEqual(adapter.engine.pending, 0)
        self.assertEqual(adapter.transferred_words, 0)
        self.assertEqual([machine.memory.read_math(i) for i in range(32768)], before)
        self.assertIsNone(machine.extracode)
        self.assertEqual(machine.supervisor_block.mode, EXTRACODE)
        self.assertEqual((machine.fetch.k, machine.fetch.half), (0o570, 1))
        self.assertFalse(machine.halted)
        self.assertFalse(harness.report()["hardwareOsBootProven"])


if __name__ == "__main__":
    unittest.main()
