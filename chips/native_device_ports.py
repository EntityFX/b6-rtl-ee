"""Opt-in guest-visible disk/drum ports over the existing УВУ engine.

Port addresses/bit masks follow C# SupervisorIoController.ReadDevice and
WriteDevice. The engine remains the single owner of channels and media; this
adapter does not implement guest extracodes, file services or OS handlers.
Logical DMA beats have no calibrated time or electrical implementation.
"""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from native_io_bridge import NativeIoBridge  # noqa: E402

MASK15 = (1 << 15) - 1
MASK48 = (1 << 48) - 1
PORT_MASK = 0x87F


class NativeDevicePortError(RuntimeError):
    """An unsupported device port or unresolved completion conflict."""


class NativeDevicePorts:
    """Data-plane access to one explicitly attached NativeIoBridge."""

    def __init__(self, io):
        if not isinstance(io, NativeIoBridge):
            raise TypeError("device ports require a NativeIoBridge")
        self.io = io

    @staticmethod
    def _port(address):
        if type(address) is not int or not 0 <= address <= MASK15:
            raise ValueError("device address must fit 15 bits")
        return address & PORT_MASK

    def read(self, address):
        port = self._port(address)
        engine = self.io.adapter.engine
        if port in (0x803, 0x804):  # 04003/04004
            return engine.channels[port - 0x803].status
        if port == 0x81D:  # 04035
            return engine.disk_errors | engine.drum_errors
        raise NativeDevicePortError(f"unsupported device read {address:o}")

    def read_register(self, register):
        if type(register) is not int or not 0 <= register <= 0x7F:
            raise ValueError("device register must fit 7 bits")
        if register == 0x1F:  # REG 037, external interrupt sources
            return self.io.adapter.uvu_block.observe_register(register).value
        raise NativeDevicePortError(f"unsupported device register read {register:o}")

    def write_register(self, register, value):
        if type(register) is not int or not 0 <= register <= 0x7F:
            raise ValueError("device register must fit 7 bits")
        if type(value) is not int or not 0 <= value <= MASK48:
            raise ValueError("device register value must fit 48 bits")
        if register == 0x1E:  # REG 036, external interrupt mask
            self.io.adapter.uvu_block.observe_register(register, value, write=True)
            return
        # REG 037 acknowledgement is deliberately refused until the IRQ
        # latch and wired source lifecycle have a complete guest protocol.
        raise NativeDevicePortError(f"unsupported device register write {register:o}")

    def write(self, address, value, *, ack_pending=False):
        port = self._port(address)
        if type(value) is not int or not 0 <= value <= MASK48:
            raise ValueError("device write value must fit 48 bits")
        if type(ack_pending) is not bool:
            raise TypeError("ack_pending must be bool")
        command = value & 0xFFFFFFFF  # C# casts Word48 to uint
        engine = self.io.adapter.engine
        starts_transfer = port in (1, 2) or (port in (0x13, 0x14) and bool(command & 0x800))
        if starts_transfer and (ack_pending or engine.pending or self.io.pending_irq() is not None):
            raise NativeDevicePortError(
                "DMA or completion pending; guest acknowledgement is not implemented")
        if port in (1, 2):
            result = engine.transfer_drum(port - 1, command)
        elif port in (3, 4):
            result = engine.setup_disk(port - 3, command)
        elif port in (0x13, 0x14):  # 023/024
            result = engine.control_disk(port - 0x13, command)
        else:
            raise NativeDevicePortError(f"unsupported device write {address:o}")
        if starts_transfer:
            # A prior mapped E70 is not the owner of a device-port request.
            self.io.last_command = None
            self.io.adapter.last_route = None
        return result

    def report(self):
        return {"scope": "native-opt-in-logical-device-ports",
                "read_ports_octal": ["4003", "4004", "4035"],
                "write_ports_octal": ["1", "2", "3", "4", "23", "24"],
                "registers": {"read": ["37"], "write": ["36"]},
                "unmodelled": ["guest interrupt acknowledgement", "timing",
                               "MONSYS handler", "device port netlist"],
                "hardwareOsBootProven": False}
