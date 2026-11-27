"""Native I/O bridge: opt-in mapped E70, 256-word SHA gate, IRQ latch only."""

from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from machine_core import BlockMachine  # noqa: E402
from native_io_bridge import (  # noqa: E402
    DrumDiskRoute, GuestHandlerRefused, NativeIoBridge, RouteChecksumError,
    RouteFirewall, RouteSessionLocked, UnconfiguredRoute, control_sha256,
    payload_sha256,
)
from uvu_adapter import UvuAdapterError  # noqa: E402
from uvu_block import CHANNEL3_FREE  # noqa: E402
from uvu_transfer import ZONE_WORDS  # noqa: E402

FIXTURE = Path(os.environ.get("BESM6_FIXTURES_ROOT", SIM / "reports")) / "csharp-fortran"
CONTROL = 0x80C000011081
DRUM = 17
DISK = 24
ZONE = 1
SECTOR = 2
WORDS = 256
SECTOR_START = ZONE * 1024 + SECTOR * 256
EXTERNAL_VECTOR = 0x141
DISK_UNIT_BASE = 24
MASK48 = (1 << 48) - 1

MEMORY_SHA256 = "86d1184237a55ba232194a002ae689d597bea8c4d9985f5b45708b65d1ae5c71"
DISK_SHA256 = "e26a2036011bc33a2671b052ea63eaa60b6f577235cfe7080837978d1df1118b"
SECTOR_SHA256 = "71dbe8b716ceeaffb7bf99d582d1f791ea7791df60e7ecf1626b09aa87b03699"


@lru_cache(maxsize=1)
def disk_image():
    if not FIXTURE.exists() and "BESM6_FIXTURES_ROOT" not in os.environ:
        raise unittest.SkipTest("C# fixture not installed; see docs/monsys-bootstrap.md")
    fixture = json.loads((FIXTURE / "fixture.json").read_text(encoding="utf-8"))
    self_check = next(item for item in fixture["media"]
                      if item["kind"] == "Disk" and item["unit"] == DISK)
    data = (FIXTURE / self_check["file"]).read_bytes()
    assert self_check["format"] == "word48-be6"
    assert self_check["sha256"] == DISK_SHA256
    assert sha256(data).hexdigest() == DISK_SHA256
    return data


@lru_cache(maxsize=1)
def disk_words():
    data = disk_image()
    words = tuple(int.from_bytes(data[offset:offset + 6], "big")
                  for offset in range(0, len(data), 6))
    assert len(words) == 288 * 1024
    return words


def e70_disk(unit, zone, is_read, page=1):
    control = ((unit & 0x3F) << 12) | ((page & 0x1F) << 30) | (zone & 0xFFF)
    if is_read:
        control |= 1 << 39
    return control


class Ram:
    def __init__(self, words=32768):
        self.words = [0] * words

    def read_raw(self, address):
        return self.words[address]

    def write_raw(self, address, value):
        self.words[address] = value


class NativeIoBridgeTests(unittest.TestCase):
    def setUp(self):
        self.ram = Ram()
        self.machine = BlockMachine()

    def make_bridge(self, *, route=None, dense=True):
        bridge = NativeIoBridge(
            self.ram.read_raw, self.ram.write_raw, machine=self.machine,
            drum_disk_route=route)
        if dense and route is not None:
            bridge.attach_disk(
                DISK, disk_words(), read_only=True, layout="dense1024",
                sha256=DISK_SHA256)
        return bridge

    def configured_route(self, *, payload=SECTOR_SHA256, control=None):
        route = DrumDiskRoute()
        if payload is not None:
            route._payload_sha[(DRUM, ZONE, SECTOR)] = payload.lower()
        if control is not None:
            route._control_sha[(DRUM, ZONE, SECTOR)] = control.lower()
        route.map_drum_to_disk(DRUM, DISK)
        return route

    def run_steps(self, bridge, count):
        events = []
        for _ in range(count):
            events.extend(bridge.step())
        return events

    # ------------------------------------------------------- ordinary route
    def test_regular_disk_completion_latches_one_external_descriptor(self):
        disk = [0] * (2 * ZONE_WORDS)
        disk[ZONE_WORDS + 8] = 0x1234
        bridge = self.make_bridge(dense=False)
        bridge.attach_disk(0, disk, read_only=True)
        bridge.begin_e70(e70_disk(DISK_UNIT_BASE, ZONE, is_read=True, page=1))
        self.assertIsNone(bridge.pending_irq())
        executed = bridge.run(max_steps=2 * ZONE_WORDS + 16)
        self.assertGreaterEqual(executed, ZONE_WORDS)
        irq = bridge.pending_irq()
        self.assertEqual(irq["vector"], EXTERNAL_VECTOR)
        self.assertEqual(irq["source"], "peripheral")
        self.assertTrue(irq["ready_bits"] & CHANNEL3_FREE)
        self.assertEqual(irq["current_k"], self.machine.fetch.k)
        self.assertEqual(bridge.report()["completed_transfers"], 1)

    def test_bridge_only_hands_off_irq_and_never_delivers(self):
        disk = [0] * (2 * ZONE_WORDS)
        bridge = self.make_bridge(dense=False)
        bridge.attach_disk(0, disk, read_only=True)
        bridge.begin_e70(e70_disk(DISK_UNIT_BASE, ZONE, is_read=True, page=1))
        bridge.run(max_steps=2 * ZONE_WORDS + 16)

        class Supervisor:
            def __init__(self):
                self.calls = []

            def enter_external(self, current_k):
                self.calls.append(current_k)
                raise AssertionError("bridge must not enter the supervisor")

        supervisor = Supervisor()
        peek = bridge.pending_irq()
        self.assertEqual(peek, bridge.pending_irq())
        self.assertIsNot(peek, bridge.pending_irq())
        taken = bridge.take_pending_irq()
        self.assertEqual(taken, peek)
        self.assertIsNone(bridge.pending_irq())
        self.assertEqual(supervisor.calls, [])
        self.assertFalse(hasattr(bridge, "deliver"))
        self.assertIn("irq_take", [event["event"] for event in bridge.events])
        with self.assertRaises(GuestHandlerRefused):
            bridge.execute_guest_handler(EXTERNAL_VECTOR)

    # -------------------------------------------------------- mapped route
    def test_mapped_route_moves_256_words_and_latches_irq(self):
        bridge = self.make_bridge(route=self.configured_route())
        before = list(self.ram.words[:WORDS])
        transfer = bridge.begin_e70(CONTROL)
        self.assertEqual(transfer.words, WORDS)
        self.assertEqual(
            (transfer.unit, transfer.tract, transfer.sector, transfer.mem_address,
             transfer.is_read), (DRUM, ZONE, SECTOR, 0, True))
        self.assertEqual(bridge.adapter.engine.pending, 1)
        self.assertEqual(self.ram.words[:WORDS], before)
        self.assertEqual(bridge.pending_irq(), None)

        events = self.run_steps(bridge, WORDS)
        self.assertEqual(bridge.adapter.engine.pending, 0)
        self.assertEqual([event["event"] for event in events].count("dma_word"),
                         WORDS)
        expected = list(disk_words()[SECTOR_START:SECTOR_START + WORDS])
        self.assertEqual(self.ram.words[:WORDS], expected)
        self.assertEqual(self.ram.words[WORDS:WORDS + 16], [0] * 16)
        self.assertEqual(payload_sha256(self.ram.words[:WORDS]), SECTOR_SHA256)

        complete = next(event for event in events
                        if event["event"] == "transfer_complete")
        self.assertEqual(
            (complete["words"], complete["drum"], complete["disk"],
             complete["ready_bits"] & CHANNEL3_FREE),
            (WORDS, DRUM, DISK, CHANNEL3_FREE))
        irq = bridge.pending_irq()
        self.assertEqual(irq["vector"], EXTERNAL_VECTOR)
        self.assertEqual(irq["payload_sha256"], SECTOR_SHA256)
        self.assertIsNone(irq["control_sha256"])
        self.assertEqual(irq["control_status"], "unavailable")
        self.assertTrue(irq["ready_bits"] & CHANNEL3_FREE)
        self.assertEqual(bridge.report()["completed_transfers"], 1)
        self.assertFalse(bridge.report()["hardwareOsBootProven"])
        self.assertEqual(bridge.report()["timing_status"], "unknown")
        self.assertFalse(bridge.report()["mapped_route"]["verified"])
        self.assertEqual(bridge.step(), [])
        taken = bridge.take_pending_irq()
        self.assertEqual(taken, irq)
        self.assertIsNone(bridge.pending_irq())

    def test_repeated_begin_e70_is_refused_while_transfer_or_irq_is_pending(self):
        bridge = self.make_bridge(route=self.configured_route())
        bridge.begin_e70(CONTROL)
        with self.assertRaises(RouteFirewall):
            bridge.begin_e70(CONTROL)
        self.assertEqual(bridge.events[-1]["reason"],
                         "a transfer or IRQ is already pending")
        self.assertEqual(bridge.adapter.engine.pending, 1)
        self.run_steps(bridge, WORDS)
        self.assertIsNotNone(bridge.pending_irq())
        with self.assertRaises(RouteFirewall):
            bridge.begin_e70(CONTROL)
        self.assertEqual(bridge.events[-1]["reason"],
                         "a transfer or IRQ is already pending")
        self.assertEqual(bridge.report()["completed_transfers"], 1)
        self.assertEqual(bridge.pending_irq()["payload_sha256"], SECTOR_SHA256)

    def test_unconfigured_mapped_route_refuses_without_dma(self):
        bridge = self.make_bridge(dense=False)
        with self.assertRaises(UvuAdapterError) as raised:
            bridge.begin_e70(CONTROL)
        self.assertIsInstance(raised.exception, UnconfiguredRoute)
        self.assertEqual([event["event"] for event in bridge.events],
                         ["route_refused"])
        self.assertEqual(bridge.adapter.engine.pending, 0)
        self.assertEqual(bridge.adapter.transferred_words, 0)
        self.assertEqual(self.ram.words, [0] * len(self.ram.words))
        self.assertIsNone(bridge.pending_irq())
        report = bridge.report()
        self.assertIn("physIo/MapDrumToDisk(17,24) as a verified hardware passport",
                      report["unsupported"])

    def test_route_is_session_locked_to_one_drum_disk_pair(self):
        route = DrumDiskRoute(expected_sector_sha256={
            (DRUM, ZONE, SECTOR): SECTOR_SHA256})
        mapping = route.map_drum_to_disk(DRUM, DISK)
        self.assertIs(route.map_drum_to_disk(DRUM, DISK), mapping)
        with self.assertRaises(RouteSessionLocked):
            route.map_drum_to_disk(DRUM, 25)
        with self.assertRaises(RouteSessionLocked):
            route.map_drum_to_disk(16, DISK)
        self.assertIs(route.mapping, mapping)

    def test_mapped_route_firewall_rejects_unconfigured_shapes(self):
        bridge = self.make_bridge(route=self.configured_route())
        variants = (
            ("wrong drum", (CONTROL & ~(0x3F << 12)) | (18 << 12)),
            ("sector io off", CONTROL & ~(1 << 47)),
            ("seek", CONTROL | (1 << 40)),
            ("write", CONTROL & ~(1 << 39)),
        )
        for label, control in variants:
            with self.subTest(label=label):
                with self.assertRaises(RouteFirewall):
                    bridge.begin_e70(control)
                self.assertEqual(bridge.adapter.engine.pending, 0)
                self.assertEqual(self.ram.words, [0] * len(self.ram.words))
                self.assertIsNone(bridge.pending_irq())
                self.assertEqual(bridge.events[-1]["event"], "route_refused")

    def test_payload_checksum_mismatch_raises_before_dma(self):
        bridge = self.make_bridge(route=self.configured_route(payload="00" * 32))
        with self.assertRaises(RouteChecksumError):
            bridge.begin_e70(CONTROL)
        self.assertEqual(bridge.adapter.engine.pending, 0)
        self.assertEqual(self.ram.words, [0] * len(self.ram.words))
        reason = bridge.events[-1]["reason"]
        self.assertEqual(reason, "payload_sha256_mismatch")

    def test_missing_payload_checksum_is_an_explicit_refusal(self):
        route = self.configured_route(payload=None)
        bridge = self.make_bridge(route=route)
        with self.assertRaises(RouteChecksumError):
            bridge.begin_e70(CONTROL)
        self.assertEqual(bridge.events[-1]["reason"],
                         "no payload SHA256 configured")
        self.assertEqual(bridge.adapter.engine.pending, 0)

    def test_control_checksum_is_separate_from_payload(self):
        media = list(disk_words())
        first = SECTOR_START
        media[first] |= 0b10 << 48
        expected_control = sha256(bytes([2] + [0] * 255)).hexdigest()
        route = self.configured_route(control=expected_control)
        bridge = NativeIoBridge(
            self.ram.read_raw, self.ram.write_raw, machine=self.machine,
            drum_disk_route=route)
        bridge.attach_disk(
            DISK, media, read_only=True, layout="dense1024", sha256=DISK_SHA256)
        bridge.begin_e70(CONTROL)
        self.run_steps(bridge, WORDS)
        memory_word = self.ram.words[0]
        self.assertEqual((memory_word >> 48) & 3, 2)
        self.assertEqual(memory_word & MASK48, disk_words()[first])
        self.assertEqual(payload_sha256(self.ram.words[:WORDS]), SECTOR_SHA256)
        irq = bridge.pending_irq()
        self.assertEqual(irq["control_sha256"], expected_control)
        self.assertEqual(irq["control_status"], "match")
        self.assertEqual(control_sha256(media[first:first + WORDS]),
                         expected_control)

    def test_wrong_control_checksum_refuses_before_dma(self):
        bridge = self.make_bridge(route=self.configured_route(
            control="00" * 32))
        with self.assertRaises(RouteChecksumError):
            bridge.begin_e70(CONTROL)
        self.assertEqual(bridge.events[-1]["reason"],
                         "control_sha256_mismatch")
        self.assertEqual(bridge.adapter.engine.pending, 0)
        self.assertEqual(self.ram.words, [0] * len(self.ram.words))

    def test_wrong_dense_image_sha256_refuses_attachment(self):
        route = self.configured_route()
        bridge = NativeIoBridge(
            self.ram.read_raw, self.ram.write_raw, machine=self.machine,
            drum_disk_route=route)
        media = list(disk_words())
        media[SECTOR_START] ^= 1
        with self.assertRaisesRegex(ValueError, "dense disk SHA256 mismatch"):
            bridge.attach_disk(
                DISK, media, read_only=True, layout="dense1024",
                sha256=DISK_SHA256)
        self.assertEqual(bridge.adapter.engine.pending, 0)


if __name__ == "__main__":
    unittest.main()
