"""Synthetic *57 -> *70 -> guest ports -> DMA -> IJ2 -> IJ2 integration.

This is a test program, not MONSYS. Media tags and vector code are synthetic;
the test driver clocks the device. No FIND/guest OS/physical boot is claimed.
"""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "chips"))
sys.path.insert(0, str(ROOT / "harness"))
import dubna as D  # noqa: E402
from machine_core import BlockMachine  # noqa: E402
from memory_control_policy import Word50Policy  # noqa: E402
from native_device_ports import NativeDevicePorts  # noqa: E402
from native_io_bridge import NativeIoBridge  # noqa: E402
from native_profile import NativeProfile  # noqa: E402
from supervisor_block import MATHEMATICAL  # noqa: E402
from uvu_block import CHANNEL3_FREE  # noqa: E402
from uvu_transfer import PAGE_MODE, READ_OPERATION  # noqa: E402


def ins(left, right=0):
    return Word50Policy.form(D.encode_word(left, right), False, False)


def num(value):
    return Word50Policy.form(value, True, True)


class NativeNestedDevicePathTests(unittest.TestCase):
    def test_nested_entries_dma_and_returns_without_host_service(self):
        host_calls = []
        machine = BlockMachine(extracode=lambda *args: host_calls.append(args),
                               native_profile=NativeProfile)
        profile = machine.native_profile
        memory = profile.memory
        io = NativeIoBridge(memory.dma_read_word, memory.dma_write_word,
                            machine=machine, uvu_block=machine.uvu_block)
        profile.attach_io(io)
        profile.attach_device_ports(NativeDevicePorts(io))
        media = [num(i + 23) for i in range(1032)]
        io.attach_disk(0, media)
        machine.supervisor_block.mode = MATHEMATICAL
        machine.supervisor_block.status = 0x00F
        machine.fetch.branch(0o2000)

        image = {
            0o2000: ins(D.encode_half("*57", 0o50)),
            0o557: ins(D.encode_half("uj", 0o1000)),
            0o570: ins(D.encode_half("uj", 0o1200)),
            0o501: ins(D.encode_half("ij", 0, 3)),
            0o1000: ins(D.encode_half("ita", 0o27), D.encode_half("ati", 0o11)),
            0o1001: ins(D.encode_half("ita", 0o32), D.encode_half("ati", 0o10)),
            0o1002: ins(D.encode_half("xta", 0o1403), D.encode_half("mod", 0o36)),
            0o1003: ins(D.encode_half("*70", 0o123)),
            0o1004: ins(D.encode_half("ita", 0o11), D.encode_half("ati", 0o27)),
            0o1005: ins(D.encode_half("ita", 0o10), D.encode_half("ati", 0o32)),
            0o1006: ins(D.encode_half("ij", 0, 2)),
            0o1200: ins(D.encode_half("xta", 0o1400), D.encode_half("ext", 0o3)),
            0o1201: ins(D.encode_half("xta", 0o1401), D.encode_half("ext", 0o23)),
            0o1202: ins(D.encode_half("xta", 0o1402), D.encode_half("ext", 0o23)),
            0o1203: ins(D.encode_half("ij", 0, 2)),
            0o1400: num(PAGE_MODE | READ_OPERATION | (2 << 12)),
            0o1401: num(0x401),
            0o1402: num(0x800),
            0o1403: num(CHANNEL3_FREE),
        }
        for address, word in image.items():
            memory.write_raw(address, word)
        expected_memory = [memory.read_raw(i) for i in range(32768)]
        expected_memory[24:32] = media[:8]
        expected_memory[0o4000:0o4000 + 1024] = media[8:]

        names = [machine.step().name for _ in range(16)]
        self.assertEqual(names, ["*57", "uj", "ita", "ati", "ita", "ati", "xta", "mod", "*70",
                                 "uj", "xta", "ext", "xta", "ext", "xta", "ext"])
        self.assertEqual(io.adapter.engine.pending, 1)
        self.assertEqual(io.run(), 1032)
        self.assertEqual([memory.read_raw(0o4000 + i) for i in range(1024)], media[8:])
        self.assertIsNotNone(io.pending_irq())
        names = [machine.step().name for _ in range(6)]
        self.assertEqual(names, ["ij", "ita", "ati", "ita", "ati", "ij"])
        self.assertEqual((machine.fetch.k, machine.fetch.half), (0o2001, 0))
        self.assertEqual(machine.supervisor_block.mode, MATHEMATICAL)
        self.assertEqual(machine.address.registers.register("M26").value, 0o2001)
        self.assertEqual([memory.read_raw(i) for i in range(32768)], expected_memory)
        self.assertEqual(io.adapter.engine.disks[0].words, media)
        # Entry samples the source/mask after the outer IJ restores M17.
        self.assertEqual(machine.step().name, "<external-entry>")
        self.assertEqual(machine.fetch.k, 0o501)
        self.assertEqual(machine.address.registers.register("M27").value, 0o2001)
        self.assertEqual(machine.step().name, "ij")  # synthetic IJ 3
        self.assertEqual((machine.fetch.k, machine.fetch.half), (0o2001, 0))
        self.assertTrue(profile.irq_delivery.snapshot()["ack_required"])
        # Guest IRQ acknowledgement is deliberately not implemented.
        self.assertIsNone(io.pending_irq())
        self.assertEqual(host_calls, [])
        self.assertFalse(profile.report()["hardwareOsBootProven"])


if __name__ == "__main__":
    unittest.main()
