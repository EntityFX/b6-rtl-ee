"""`io.interrupt`/УВУ: логический декодер обмена и арбитраж прерываний.

Source contract: точные поля управляющего слова `*70` из
`../besm6.net/src/Besm6.Runtime/Extracodes/HostedStorageService.Transfers.cs`
(как они разобраны в `block_io.py::_drum_transfer`): бит 39 — чтение, 38 —
physIo, 47 — sectIo, 35 — rawSect, unit 6 бит со сдвига 12, tract 5 младших
бит, sector со сдвига 6, paragraph со сдвига 24, страница памяти со сдвига 30.
Клетки PRP/PRP_MASK (24 бита каждая) объявлены в `register_map.py`.

Арбитраж внешних прерываний повторяет константы
`SupervisorIoController.cs:21-42`: Channel3Free=1<<28, Channel4Free=1<<27,
TimerInterrupt=1<<39, PeripheralInterrupt=1<<36, Drum1Free/Drum2Free=1<<44/45
и wired-маски. Отображение drum 17+ на частную копию диска 24 при physIo —
политика C# `MapDrumToDisk`, а не паспортное свойство контроллера. Длительности
завершения в C# объявлены функциональными, поэтому сюда не переносятся.
Разбор портов повторяет таблицу `SupervisorIoController.cs:99-174` для выбранной
конфигурации DISPAK/SIMH: `port = aex & 04177`, регистры 30/31, порты
04003/04004, 04030/04031/04034/04035 и команды барабана/диска. Это не
паспортное описание исторического УВУ и не спецификация pinout. Блок владеет
PRP/PRP_MASK и внутренним состоянием внешних прерываний; он декодирует,
арбитрирует и наблюдает доступ к портам, но не выполняет передачу, не выдаёт
данные устройств и не подменяет гостевой обработчик экстракодов.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from address_unit import IntCell  # noqa: E402
from frontend import PackageNetlist  # noqa: E402
from netlist import Circuit, Logic, and2, bus_inputs, not1, or2  # noqa: E402
from register_map import RegisterBank  # noqa: E402

MASK15 = (1 << 15) - 1
MASK24 = (1 << 24) - 1
MASK48 = (1 << 48) - 1

E70_READ_BIT = 39
E70_PHYS_IO_BIT = 38
E70_SECT_IO_BIT = 47
E70_RAW_SECT_BIT = 35
E70_UNIT_SHIFT = 12
E70_UNIT_MASK = 0x3F
E70_TRACT_MASK = 0x1F
E70_SECTOR_SHIFT = 6
E70_PARAGRAPH_SHIFT = 24
E70_MEM_PAGE_SHIFT = 30
DRUM_UNITS = 24
MAPPED_DRUM_UNIT = 17

# SupervisorIoController.cs:21-42,113-117,176-181.
CHANNEL3_FREE = 1 << 28
CHANNEL4_FREE = 1 << 27
TIMER_INTERRUPT = 1 << 39
PERIPHERAL_INTERRUPT = 1 << 36
DRUM1_FREE = 1 << 45
DRUM2_FREE = 1 << 44
SERIAL_INTERRUPT = 1 << 18
WIRED_INTERRUPTS = (3 << 44) | (15 << 32) | (31 << 24)
WIRED_PERIPHERAL = (3 << 20) | (15 << 14)  # SupervisorIoController.cs:31

# SupervisorIoController.cs:99-174. The mask keeps bits 0..6 and bit 11:
# 0x87F == 0o4177, so ports 04003..04177 stay distinct from low ports.
PORT_MASK = 0x87F
REG_INTERRUPT_MASK = 30   # REG 036
REG_INTERRUPT_ACK = 31    # REG 037
REG_INTERRUPT_READ_ALIAS = 159  # REG 237, read only

PORT_READS = {
    2051: "channel 3 status (04003)",
    2052: "channel 4 status (04004)",
    2060: "paper reader 0 byte (04014)",
    2061: "paper reader 1 byte (04015)",
    2072: "peripheral high bits (04030)",
    2073: "ready/p printer status (04031)",
    2076: "peripheral low bits (04034)",
    2077: "disk and drum errors (04035)",
    2112: "serial input (04100)",
    2114: "disconnected card readers (04102)",
    **{port: f"tape {port - 2115} not ready (0{port:04o})"
       for port in range(2115, 2119)},
    2125: "SIMH-only unknown poll (04115)",
    2172: "console input 0 (04174)",
    2173: "console input 1 (04175)",
    2175: "disconnected display (04177)",
    127: "disconnected display read (0177)",
}
PORT_WRITES = {
    0: "printer solenoid release",
    1: "drum controller 0 transfer",
    2: "drum controller 1 transfer",
    3: "disk 0 setup",
    4: "disk 1 setup",
    **{port: f"printer strike {port - 32}" for port in range(32, 48)},
    8: "paper reader 0 control",
    9: "paper reader 1 control",
    12: "printer 0 control",
    13: "printer 1 control",
    19: "disk control 0 (023)",
    20: "disk control 1 (024)",
    24: "peripheral acknowledge (030)",
    25: "raise external interrupts (031)",
    28: "peripheral mask (034)",
    **{port: "disconnected tape motor" for port in range(64, 96)},
    96: "serial output (0140)",
    103: "power supply control, no observable effect",
    107: "named-interface extinguishing, timing unresolved",
    124: "console print 0 (0174)",
    125: "console print 1 (0175)",
    127: "disconnected display write (0177)",
}

# Ports with an explicit NAND equality output, cross-checked on every observe.
KEY_PORTS = (30, 31, 24, 25, 28, 2051, 2052)
TRANSFER_PORTS = ({1, 2, 3, 4, 8, 9, 12, 13, 19, 20, 96, 124, 125}
                  | set(range(32, 48)) | set(range(64, 96)))

EXTRACODES = ("*50", "*51", "*52", "*53", "*54", "*55", "*56", "*57", "*61",
              "*63", "*64", "*65", "*67", "*70", "*72", "*74", "*75", "*76")


class UvuError(RuntimeError):
    """An unsupported device or observation is reported, never skipped."""


@dataclass(frozen=True)
class E70Transfer:
    """One decoded exchange; fields are source-backed, routing is policy."""

    control: int
    is_read: bool
    phys_io: bool
    sect_io: bool
    raw_sect: bool
    unit: int
    tract: int
    sector: int
    paragraph: int
    mem_page: int
    mem_address: int
    words: int
    device: str
    mapped_disk: bool
    raw_valid: bool

    @property
    def unit_lt_24(self):
        return self.unit < DRUM_UNITS

    @property
    def unit_lt_17(self):
        return self.unit < MAPPED_DRUM_UNIT


@dataclass(frozen=True)
class ExtracodeObservation:
    """No transfer is performed here; the hosted service stays the executor."""

    name: str
    eff: int
    control: int | None
    control_address: int | None
    transfer: E70Transfer | None


@dataclass(frozen=True)
class PortObservation:
    """A supervisor register/device access; no device data is produced here."""

    address: int
    port: int
    name: str
    direction: str
    value: int | None
    effect: str
    source: str = "SupervisorIoController.cs:99-174"


def decode_e70(control):
    """Independent field decoder, used to cross-check the NAND network."""
    if type(control) is not int or not 0 <= control <= MASK48:
        raise ValueError("E70 control word must fit 48 bits")
    unit = (control >> E70_UNIT_SHIFT) & E70_UNIT_MASK
    is_read = bool(control & (1 << E70_READ_BIT))
    phys_io = bool(control & (1 << E70_PHYS_IO_BIT))
    sect_io = bool(control & (1 << E70_SECT_IO_BIT))
    raw_sect = bool(control & (1 << E70_RAW_SECT_BIT))
    tract = control & E70_TRACT_MASK
    sector = (control >> E70_SECTOR_SHIFT) & 3
    paragraph = (control >> E70_PARAGRAPH_SHIFT) & 3
    mem_page = (control >> E70_MEM_PAGE_SHIFT) & 0x1F
    mem_address = mem_page << 10
    if sect_io:
        mem_address += paragraph << 8
    if raw_sect and sect_io:
        raw = control & 0xFFF
        sector = raw & 3
        tract = (raw >> 2) & E70_TRACT_MASK
    mapped_disk = bool(phys_io and unit >= MAPPED_DRUM_UNIT)
    return E70Transfer(
        control=control,
        is_read=is_read,
        phys_io=phys_io,
        sect_io=sect_io,
        raw_sect=raw_sect,
        unit=unit,
        tract=tract,
        sector=sector,
        paragraph=paragraph,
        mem_page=mem_page,
        mem_address=mem_address,
        words=256 if sect_io else 1024,
        device="drum" if unit < DRUM_UNITS else "host",
        mapped_disk=mapped_disk,
        raw_valid=bool(raw_sect and sect_io),
    )


def _or_tree(c, wires):
    level = list(wires)
    while len(level) > 1:
        level = [or2(c, level[index], level[index + 1])
                 if index + 1 < len(level) else level[index]
                 for index in range(0, len(level), 2)]
    return level[0]


def _and_tree(c, wires):
    level = list(wires)
    while len(level) > 1:
        level = [and2(c, level[index], level[index + 1])
                 if index + 1 < len(level) else level[index]
                 for index in range(0, len(level), 2)]
    return level[0]


def _eq_port(c, port, port_wires, bits):
    """Equality on the bits preserved by `address & 0x87F`."""
    literals = [port_wires[bit] if (port >> bit) & 1 else not1(c, port_wires[bit])
                for bit in bits]
    return _and_tree(c, literals)


def build_uvu_circuit():
    """NAND network for E70 fields and masked peripheral/external requests."""
    c = Circuit("besm6-io-uvu")
    ctrl = c.input_bus("ctrl", 48)
    prp = c.input_bus("prp", 24)
    mask = c.input_bus("mask", 24)
    external = c.input_bus("ext", 48)
    external_mask = c.input_bus("extmask", 48)

    c.output("read", ctrl[E70_READ_BIT])
    c.output("phys_io", ctrl[E70_PHYS_IO_BIT])
    c.output("sect_io", ctrl[E70_SECT_IO_BIT])
    c.output("raw_sect", ctrl[E70_RAW_SECT_BIT])

    unit = [ctrl[E70_UNIT_SHIFT + index] for index in range(6)]
    # <24 for the drum/host split, <17 for C#'s MapDrumToDisk policy.
    lt24 = and2(c, not1(c, unit[5]), or2(c, not1(c, unit[4]), not1(c, unit[3])))
    lower4 = or2(c, or2(c, unit[3], unit[2]), or2(c, unit[1], unit[0]))
    lt17 = and2(c, not1(c, unit[5]), not1(c, and2(c, unit[4], lower4)))
    c.output("unit_lt_24", lt24)
    c.output("unit_lt_17", lt17)
    c.output("raw_valid", and2(c, ctrl[E70_RAW_SECT_BIT], ctrl[E70_SECT_IO_BIT]))
    disk_path = and2(c, ctrl[E70_PHYS_IO_BIT], not1(c, lt17))
    c.output("disk_path", disk_path)
    c.output("drum_path", not1(c, disk_path))

    pending = [and2(c, prp[index], mask[index]) for index in range(24)]
    c.output_bus("pending", pending)
    peripheral_irq = _or_tree(c, pending)
    c.output("irq", peripheral_irq)

    external_pending = [and2(c, external[index], external_mask[index])
                        for index in range(48)]
    c.output_bus("external_pending", external_pending)
    external_irq = _or_tree(c, external_pending)
    c.output("external_irq", external_irq)
    c.output("system_irq", or2(c, external_irq, peripheral_irq))

    port_wires = c.input_bus("port", 12)
    write = c.input("rw")
    bits = (*range(7), 11)
    decoded = {
        value: _eq_port(c, value, port_wires, bits)
        for value in (30, 31, 24, 25, 28, 2051, 2052)
    }
    for value, wire in decoded.items():
        c.output(f"port{value}_eq", wire)
    c.output("reg30_write", and2(c, decoded[30], write))
    c.output("reg31_write", and2(c, decoded[31], write))
    c.output("prp_ack_write", and2(c, decoded[24], write))
    c.output("irq_raise_write", and2(c, decoded[25], write))
    c.output("prp_mask_write", and2(c, decoded[28], write))
    read = not1(c, write)
    c.output("chan_status_read",
             and2(c, read, or2(c, decoded[2051], decoded[2052])))
    return c


class UvuBlock:
    """Owns peripheral interrupt cells and observes extracode control words."""

    def __init__(self, bank=None):
        self.registers = bank or RegisterBank(IntCell)
        self._prp = self.registers.register("PRP")
        self._mask = self.registers.register("PRP_MASK")
        self.circuit = build_uvu_circuit()
        self.packages = PackageNetlist(self.circuit)
        self.observations = []
        self.port_observations = []
        # C# holds these beside PRP/PRP_MASK; their physical register mapping in
        # the projected machine is not claimed by register_map.py.
        self._external = 0
        self._external_mask = 0
        self.reset()

    @staticmethod
    def _bit(outputs, name):
        level = outputs[name]
        if level not in (Logic.ZERO, Logic.ONE):
            raise ValueError(f"Output {name} is not deterministic: {level}")
        return 1 if level is Logic.ONE else 0

    def reset(self):
        self.observations = []
        self.port_observations = []
        self._external = 0
        self._external_mask = 0
        self.registers.clock({("PRP", 0): 0, ("PRP_MASK", 0): 0})
        return (self._prp.value, self._mask.value, self._external)

    @staticmethod
    def _check_device(device):
        if type(device) is not int or not 0 <= device < 24:
            raise IndexError("Peripheral device must be in 0..23")

    def raise_interrupt(self, device):
        self._check_device(device)
        self._prp.clock(self._prp.value | (1 << device))
        self.notify()

    def clear_interrupt(self, device):
        self._check_device(device)
        self._prp.clock(self._prp.value & ~(1 << device) & MASK24)
        self.notify()

    def set_mask(self, mask):
        if type(mask) is not int or not 0 <= mask <= MASK24:
            raise ValueError("Interrupt mask must fit 24 bits")
        self._mask.clock(mask)
        self.notify()

    def masked_requests(self):
        return self._prp.value & self._mask.value

    def raise_external(self, bits):
        if type(bits) is not int or not 0 <= bits <= MASK48:
            raise ValueError("External interrupt bits must fit 48 bits")
        self._external |= bits

    def drive_wired_external(self, bits, asserted):
        """Drive device-owned wired lines; guest acknowledge cannot clear them.

        C# clears ready lines when an exchange starts and raises them when it
        completes. Only the device may deassert a wired line; the guest-facing
        REG 037 acknowledge retains its existing wired-bit semantics.
        """
        if type(bits) is not int or not 0 <= bits <= MASK48 or bits & ~WIRED_INTERRUPTS:
            raise ValueError("wired external bits must be a subset of wired lines")
        if type(asserted) is not bool:
            raise TypeError("asserted must be bool")
        if asserted:
            self._external |= bits
        else:
            self._external &= ~bits & MASK48

    def set_external_mask(self, mask):
        if type(mask) is not int or not 0 <= mask <= MASK48:
            raise ValueError("External interrupt mask must fit 48 bits")
        self._external_mask = mask

    def ack_external(self, mask):
        """C# `register 31`: bits outside `mask` and wired bits are cleared."""
        if type(mask) is not int or not 0 <= mask <= MASK48:
            raise ValueError("External acknowledge mask must fit 48 bits")
        self._external &= (mask | WIRED_INTERRUPTS) & MASK48

    def pending_external(self):
        return self._external & self._external_mask

    def notify(self):
        """C# NotifyInterrupts: peripheral requests set/clear bit 36."""
        if self.masked_requests():
            self._external |= PERIPHERAL_INTERRUPT
        else:
            self._external &= ~PERIPHERAL_INTERRUPT & MASK48

    def evaluate(self, control=0, port=0, write=0):
        if type(control) is not int or not 0 <= control <= MASK48:
            raise ValueError("E70 control word must fit 48 bits")
        if type(port) is not int or not 0 <= port <= 0xFFF:
            raise ValueError("Port must fit 12 bits")
        if write not in (0, 1):
            raise ValueError("Write flag must be 0 or 1")
        inputs = dict(bus_inputs("ctrl", 48, control))
        inputs.update(bus_inputs("prp", 24, self._prp.value))
        inputs.update(bus_inputs("mask", 24, self._mask.value))
        inputs.update(bus_inputs("ext", 48, self._external))
        inputs.update(bus_inputs("extmask", 48, self._external_mask))
        inputs.update(bus_inputs("port", 12, port & PORT_MASK))
        inputs["rw"] = write
        return self.circuit.evaluate(inputs)

    def irq(self):
        return bool(self._bit(self.evaluate(), "irq"))

    def system_irq(self):
        return bool(self._bit(self.evaluate(), "system_irq"))

    def observe(self, name, eff, control=None, control_address=None):
        """Record one hosted extracode issue; no device is driven here.

        `eff` is the Python M14 value used by `BlockIo`; `control_address` is
        the C# M16 value used by `HostedStorageService.E70`. Both are recorded
        so a divergence is visible instead of being silently resolved.
        """
        if name not in EXTRACODES:
            raise UvuError(f"Extracode not known to the УВУ model: {name}")
        if type(eff) is not int or not 0 <= eff <= MASK15:
            raise ValueError("Effective address must fit 15 bits")
        if control_address is not None and (
                type(control_address) is not int
                or not 0 <= control_address <= MASK15):
            raise ValueError("Control word address must fit 15 bits")
        if name == "*70" and control is None:
            raise UvuError("*70 requires its 48-bit control word")
        transfer = decode_e70(control) if name == "*70" else None
        observation = ExtracodeObservation(
            name, eff, control, control_address, transfer)
        self.observations.append(observation)
        return observation

    def _check_port_net(self, port, write):
        if port not in KEY_PORTS:
            return
        outputs = self.evaluate(port=port, write=int(write))
        if self._bit(outputs, f"port{port}_eq") != 1:
            raise AssertionError(f"Port netlist did not decode {port:#o}")

    def decode_port(self, address, direction=None):
        """Classify a supervisor device address; unknown ports raise."""
        if type(address) is not int or not 0 <= address <= MASK48:
            raise ValueError("Device address must fit 48 bits")
        if direction not in (None, "read", "write"):
            raise ValueError("Direction must be read, write or None")
        port = address & PORT_MASK
        readable = port in PORT_READS
        writable = port in PORT_WRITES
        if not readable and not writable:
            raise UvuError(f"Unsupported supervisor device port {port:#o}")
        if direction == "read" and not readable:
            raise UvuError(f"Port {port:#o} is write-only")
        if direction == "write" and not writable:
            raise UvuError(f"Port {port:#o} is read-only")
        if direction is None:
            direction = "read/write" if readable and writable else (
                "read" if readable else "write")
        name = PORT_READS.get(port) or PORT_WRITES[port]
        effect = ("read observed; device data not produced" if readable and not writable
                  else "access observed; no transfer performed" if direction == "write"
                  else "read observed; device data not produced")
        return PortObservation(address, port, name, direction, None, effect)

    def observe_register(self, register, value=None, write=False):
        """C# registers 30/31 and the read alias 159, without guest dispatch."""
        if type(register) is not int or register < 0:
            raise ValueError("Register number must be a non-negative integer")
        if type(write) is not bool:
            raise ValueError("Write flag must be bool")
        if register == REG_INTERRUPT_MASK:
            if not write:
                raise UvuError("Register 30 is write-only")
            if type(value) is not int or not 0 <= value <= MASK48:
                raise ValueError("Register 30 value must fit 48 bits")
            self._check_port_net(register, write)
            self.set_external_mask(value)
            self.notify()
            name = "external interrupt mask (REG 036)"
            effect = "external interrupt mask loaded"
        elif register in (REG_INTERRUPT_ACK, REG_INTERRUPT_READ_ALIAS):
            if write and register == REG_INTERRUPT_READ_ALIAS:
                raise UvuError("Register 159 is read-only")
            if write:
                if type(value) is not int or not 0 <= value <= MASK48:
                    raise ValueError("Register 31 value must fit 48 bits")
                self._check_port_net(register, write)
                self.ack_external(value)
                self.notify()
                effect = "acknowledged bits cleared; wired bits survive if set"
            else:
                value = self._external
                effect = "interrupt register returned; no guest handler run"
            name = ("interrupt acknowledge (REG 037)" if register == REG_INTERRUPT_ACK
                    else "interrupt read alias (REG 237)")
        else:
            raise UvuError(f"Unsupported supervisor register {register}")
        observation = PortObservation(
            register, register, name, "write" if write else "read", value, effect,
            "SupervisorIoController.cs:99-110")
        self.port_observations.append(observation)
        return observation

    def observe_device(self, address, value=None, write=False):
        """Observe a supervisor port access; only interrupt state is driven."""
        if type(write) is not bool:
            raise ValueError("Write flag must be bool")
        direction = "write" if write else "read"
        decoded = self.decode_port(address, direction)
        if write and (type(value) is not int or not 0 <= value <= MASK48):
            raise ValueError("Written device word must fit 48 bits")
        self._check_port_net(decoded.port, write)
        effect = decoded.effect
        if write:
            if decoded.port == 24:
                wired = self._prp.value & ((value & MASK24) | WIRED_PERIPHERAL)
                self._prp.clock(wired)
                self.notify()
                effect = "peripheral acknowledge applied (030)"
            elif decoded.port == 25:
                self.raise_external((value & MASK24) << 24)
                self.notify()
                effect = "external interrupt bits raised (031)"
            elif decoded.port == 28:
                self.set_mask(value & MASK24)
                effect = "peripheral mask loaded (034)"
            elif decoded.port in TRANSFER_PORTS:
                effect = f"{decoded.name}; transfer command not executed"
        observation = PortObservation(
            address, decoded.port, decoded.name, direction, value, effect)
        self.port_observations.append(observation)
        return observation

    def resources(self):
        gates = self.circuit.resources()
        packages = self.packages.report()
        return {
            "nand_gates": gates["nand_gates"],
            "max_logic_depth": gates["max_logic_depth"],
            "packages": packages["packages"],
            "part": packages["part"],
            "unused_nand_sections": packages["unused_sections"],
            "owners": sorted(self.registers.blocks["io.interrupt"]),
            "control": {
                "E70_fields": "source-backed: HostedStorageService.Transfers.cs",
                "MapDrumToDisk": "C# policy (drum 17+ -> disk 24 clone)",
                "interrupt_bits": "source-backed: SupervisorIoController.cs:21-42",
                "port_map": "source-backed: SupervisorIoController.cs:99-174 (DISPAK/SIMH)",
                "external_register_mapping": "assumption (internal state, not GRP)",
                "handshake_timing": "unmodelled",
            },
            "unmodelled": ["data transfer", "device data reads", "guest OS handler",
                           "device timing", "pinout", "electrical BOM"],
            "scope": ("logical decoder/interrupt/port-state arbiter; "
                      "observe-only in BlockMachine"),
        }

    def export_netlist(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(self.circuit.export(), indent=2) + "\n")
        return path

    def verify(self):
        """Cross-check field extraction and arbitration against plain formulas."""
        checked = 0
        key_bits = (E70_READ_BIT, E70_PHYS_IO_BIT, E70_SECT_IO_BIT,
                    E70_RAW_SECT_BIT)
        unit_bits = tuple(E70_UNIT_SHIFT + index for index in range(6))
        for mask_value in range(1 << (len(key_bits) + len(unit_bits))):
            control = 0
            for index, bit in enumerate(key_bits + unit_bits):
                if mask_value & (1 << index):
                    control |= 1 << bit
            transfer = decode_e70(control)
            outputs = self.evaluate(control)
            expected = {
                "read": int(transfer.is_read),
                "phys_io": int(transfer.phys_io),
                "sect_io": int(transfer.sect_io),
                "raw_sect": int(transfer.raw_sect),
                "unit_lt_24": int(transfer.unit_lt_24),
                "unit_lt_17": int(transfer.unit_lt_17),
                "raw_valid": int(transfer.raw_valid),
                "disk_path": int(transfer.mapped_disk),
                "drum_path": int(not transfer.mapped_disk),
            }
            for name, value in expected.items():
                if self._bit(outputs, name) != value:
                    raise AssertionError(
                        f"{name} mismatch for {control:012x}: "
                        f"{self._bit(outputs, name)} != {value}")
                checked += 1
        saved_prp, saved_mask = self._prp.value, self._mask.value
        saved_ext, saved_ext_mask = self._external, self._external_mask
        try:
            for sample in range(256):
                prp = ((sample * 0x5B) ^ (sample >> 2)) & MASK24
                mask = ((sample * 0x2D) ^ (sample << 3)) & MASK24
                external = ((sample * 0x1F3) ^ (sample << 5)) & MASK48
                ext_mask = ((sample * 0x0D1) ^ (sample >> 1)) & MASK48
                self._prp.clock(prp)
                self._mask.clock(mask)
                self._external = external
                self._external_mask = ext_mask
                outputs = self.evaluate()
                pending = prp & mask
                for index in range(24):
                    if self._bit(outputs, f"pending{index}") != ((pending >> index) & 1):
                        raise AssertionError(f"pending{index} mismatch for {sample}")
                    checked += 1
                if self._bit(outputs, "irq") != int(pending != 0):
                    raise AssertionError(f"irq mismatch for {sample}")
                checked += 1
                pending_ext = external & ext_mask
                for index in range(48):
                    actual = self._bit(outputs, f"external_pending{index}")
                    if actual != ((pending_ext >> index) & 1):
                        raise AssertionError(
                            f"external_pending{index} mismatch for {sample}")
                    checked += 1
                if self._bit(outputs, "external_irq") != int(pending_ext != 0):
                    raise AssertionError(f"external_irq mismatch for {sample}")
                checked += 1
                expected_system = int(pending_ext != 0 or pending != 0)
                if self._bit(outputs, "system_irq") != expected_system:
                    raise AssertionError(f"system_irq mismatch for {sample}")
                checked += 1
        finally:
            self.registers.clock({("PRP", 0): saved_prp, ("PRP_MASK", 0): saved_mask})
            self._external = saved_ext
            self._external_mask = saved_ext_mask

        for address in range(1 << 12):
            port = address & PORT_MASK
            for write in (0, 1):
                outputs = self.evaluate(port=port, write=write)
                for key in KEY_PORTS:
                    name = f"port{key}_eq"
                    expected = int(port == key)
                    if self._bit(outputs, name) != expected:
                        raise AssertionError(
                            f"{name} mismatch for {port:#05o}: "
                            f"{self._bit(outputs, name)} != {expected}")
                    checked += 1
                gated = {
                    "reg30_write": port == REG_INTERRUPT_MASK,
                    "reg31_write": port == REG_INTERRUPT_ACK,
                    "prp_ack_write": port == 24,
                    "irq_raise_write": port == 25,
                    "prp_mask_write": port == 28,
                    "chan_status_read": port in (2051, 2052) and not write,
                }
                for name, active in gated.items():
                    expected = int(bool(active) and (
                        name.endswith("_read") or bool(write)))
                    if self._bit(outputs, name) != expected:
                        raise AssertionError(
                            f"{name} mismatch for {port:#05o}, rw={write}")
                    checked += 1
        return {"checked": checked, "gates": len(self.circuit.gates)}


def main():
    block = UvuBlock()
    report = {"resources": block.resources(), "verification": block.verify()}
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
