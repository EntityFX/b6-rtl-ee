"""Guest EXT/*33 through source-backed disk ports; all media is test-only."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "chips"))
sys.path.insert(0, str(ROOT / "harness"))
import dubna as D  # noqa: E402
from machine_core import BlockMachine, UnsupportedInstruction  # noqa: E402
from memory_control_policy import Word50Policy  # noqa: E402
from native_device_ports import NativeDevicePortError, NativeDevicePorts  # noqa: E402
from native_io_bridge import NativeIoBridge  # noqa: E402
from native_profile import NativeProfile, NativeProfileError  # noqa: E402
from supervisor_block import EXTRACODE, MATHEMATICAL  # noqa: E402
from uvu_transfer import PAGE_MODE, READ_OPERATION  # noqa: E402
from uvu_block import CHANNEL3_FREE  # noqa: E402


def command(left, right=0):
    return Word50Policy.form(D.encode_word(left, right), False, False)


def number(value):
    return Word50Policy.form(value, True, True)


class NativeDevicePortTests(unittest.TestCase):
    def make_machine(self):
        calls = []
        machine = BlockMachine(extracode=lambda *args: calls.append(args),
                               native_profile=NativeProfile)
        profile = machine.native_profile
        memory = profile.memory
        io = NativeIoBridge(memory.dma_read_word, memory.dma_write_word,
                            machine=machine, uvu_block=machine.uvu_block)
        profile.attach_io(io)
        ports = NativeDevicePorts(io)
        profile.attach_device_ports(ports)
        return machine, io, ports, calls

    def test_guest_ext_disk_dma_completion_and_synthetic_isr(self):
        machine, io, ports, calls = self.make_machine()
        memory = machine.native_profile.memory
        machine.supervisor_block.mode = EXTRACODE
        machine.supervisor_block.status = 0x40F  # block IRQ while configuring
        machine.fetch.branch(0o1000)
        media = [number(i + 17) for i in range(1032)]  # synthetic raw50 media
        io.attach_disk(0, media)

        # Actual guest instructions set up channel 0, select disk 0, and
        # start a read. Constants and ISR are synthetic test-only fixtures.
        program = {
            0o1000: command(D.encode_half("xta", 0o1303), D.encode_half("mod", 0o36)),
            0o1001: command(D.encode_half("xta", 0o1300), D.encode_half("ext", 0o3)),
            0o1002: command(D.encode_half("xta", 0o1301), D.encode_half("ext", 0o23)),
            0o1003: command(D.encode_half("xta", 0o1302), D.encode_half("ext", 0o23)),
            0o1300: number(PAGE_MODE | READ_OPERATION | (1 << 12)),
            0o1301: number(0x401),
            0o1302: number(0x800),
            0o1303: number(CHANNEL3_FREE),
            0o501: command(D.encode_half("ij", 0, 3)),
        }
        for address, raw in program.items():
            memory.write_raw(address, raw)
        self.assertEqual([machine.step().name for _ in range(8)],
                         ["xta", "mod", "xta", "ext", "xta", "ext", "xta", "ext"])
        self.assertEqual(io.adapter.engine.pending, 1)
        self.assertEqual(io.run(), 1032)  # test driver advances logical DMA beats
        self.assertEqual([memory.read_raw(0o2000 + i) for i in range(1024)], media[8:])
        self.assertEqual([memory.read_raw(24 + i) for i in range(8)], media[:8])
        self.assertIsNotNone(io.pending_irq())
        self.assertEqual((machine.fetch.k, machine.fetch.half), (0o1004, 0))
        self.assertIsNone(machine.native_profile.deliver_external_if_pending())
        machine.supervisor_block.status = 0x00F  # test driver releases gate
        self.assertEqual(machine.step().name, "<external-entry>")
        self.assertEqual(machine.fetch.k, 0o501)
        self.assertEqual(machine.address.registers.register("M27").value, 0o1004)
        self.assertEqual(machine.step().name, "ij")
        self.assertEqual((machine.fetch.k, machine.fetch.half), (0o1004, 0))
        self.assertEqual(machine.supervisor_block.mode, EXTRACODE)
        self.assertTrue(machine.native_profile.irq_delivery.snapshot()["ack_required"])
        machine.a.clock(0x800)
        with self.assertRaisesRegex(NativeDevicePortError, "acknowledgement"):
            machine.step(D.encode_half("ext", 0o23))
        self.assertEqual(io.adapter.engine.pending, 0)
        self.assertEqual(calls, [])

    def test_guest_mod_mask_and_read_do_not_acknowledge(self):
        machine, io, ports, calls = self.make_machine()
        machine.supervisor_block.mode = EXTRACODE
        machine.a.clock(CHANNEL3_FREE)
        machine.step(D.encode_half("mod", 0o36))
        io.adapter.engine._raise(CHANNEL3_FREE)  # test device raises ready
        machine.step(D.encode_half("mod", 0o237))
        self.assertTrue(machine.a.value & CHANNEL3_FREE)
        self.assertTrue(machine.uvu_block.pending_external() & CHANNEL3_FREE)
        with self.assertRaisesRegex(NativeDevicePortError, "register write"):
            ports.write_register(0o37, 0)
        self.assertEqual(calls, [])
        self.assertFalse(ports.report()["hardwareOsBootProven"])

    def test_read_status_and_refuse_unknown_or_unprivileged(self):
        machine, io, ports, calls = self.make_machine()
        machine.supervisor_block.mode = EXTRACODE
        io.adapter.engine.channels[0].status = 0o123
        machine.step(D.encode_half("*33", 0o4003))
        self.assertEqual(machine.a.value, 0o123)
        io.adapter.engine.disk_errors = 16
        io.adapter.engine.drum_errors = 64
        self.assertEqual(ports.read(0o4035), 80)
        with self.assertRaises(NativeDevicePortError):
            ports.read(0o4001)
        with self.assertRaises(NativeDevicePortError):
            ports.write(0o77, 0)
        machine.supervisor_block.mode = MATHEMATICAL
        machine.address.apply_c = True
        with self.assertRaises(UnsupportedInstruction):
            machine.step(D.encode_half("ext", 0o3))
        self.assertTrue(machine.address.apply_c)
        self.assertEqual(calls, [])

    def test_no_implicit_ports_or_second_owner(self):
        machine = BlockMachine(native_profile=NativeProfile)
        machine.supervisor_block.mode = EXTRACODE
        with self.assertRaises(UnsupportedInstruction):
            machine.step(D.encode_half("ext", 0o3))
        with self.assertRaises(UnsupportedInstruction):
            BlockMachine().step(D.encode_half("ext", 0o3))
        other, _, ports, _ = self.make_machine()
        with self.assertRaises(NativeProfileError):
            machine.native_profile.attach_device_ports(ports)
        self.assertIsNot(other, machine)

    def test_drum_port_and_pending_dma_refusal(self):
        machine, io, ports, _ = self.make_machine()
        machine.supervisor_block.mode = EXTRACODE
        raw = number(0o54321)  # synthetic raw50 media
        io.attach_drum(0, [raw] * (256 * 1032), read_only=True)
        machine.a.clock(PAGE_MODE | READ_OPERATION | (3 << 12) | (2 << 2))
        machine.step(D.encode_half("ext", 0o1))
        self.assertEqual(io.adapter.engine.pending, 1)
        with self.assertRaisesRegex(NativeDevicePortError, "pending"):
            ports.write(0o2, PAGE_MODE | READ_OPERATION)
        self.assertEqual(io.adapter.engine.pending, 1)
        self.assertEqual(io.run(), 1032)
        self.assertEqual(machine.native_profile.memory.read_raw(0o6000), raw)
        self.assertIsNotNone(io.pending_irq())
        with self.assertRaisesRegex(NativeDevicePortError, "acknowledgement"):
            ports.write(0o1, PAGE_MODE | READ_OPERATION)


if __name__ == "__main__":
    unittest.main()
