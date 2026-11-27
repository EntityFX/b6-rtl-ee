import json
import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from address_unit import IntCell  # noqa: E402
from register_map import RegisterBank  # noqa: E402
from uvu_block import (  # noqa: E402
    CHANNEL3_FREE, CHANNEL4_FREE, DRUM1_FREE, DRUM2_FREE,
    PERIPHERAL_INTERRUPT, TIMER_INTERRUPT, WIRED_INTERRUPTS, WIRED_PERIPHERAL,
    PORT_MASK, REG_INTERRUPT_ACK, REG_INTERRUPT_MASK, REG_INTERRUPT_READ_ALIAS,
    UvuBlock, UvuError, decode_e70,
)


class UvuBlockTests(unittest.TestCase):
    def setUp(self):
        self.bank = RegisterBank(IntCell)
        self.block = UvuBlock(bank=self.bank)

    def test_owns_interrupt_cells_and_source_backed_constants(self):
        self.assertIs(self.block.registers, self.bank)
        self.assertIs(self.block._prp, self.bank.register("PRP"))
        self.assertIs(self.block._mask, self.bank.register("PRP_MASK"))
        self.assertEqual(sorted(self.bank.blocks["io.interrupt"]),
                         ["PRP", "PRP_MASK"])
        self.assertEqual((CHANNEL3_FREE, CHANNEL4_FREE), (1 << 28, 1 << 27))
        self.assertEqual((DRUM1_FREE, DRUM2_FREE), (1 << 45, 1 << 44))
        self.assertEqual((TIMER_INTERRUPT, PERIPHERAL_INTERRUPT),
                         (1 << 39, 1 << 36))
        self.assertEqual(WIRED_INTERRUPTS, (3 << 44) | (15 << 32) | (31 << 24))

    def test_e70_fields_match_the_hosted_transfer_decoder(self):
        control = ((1 << 39) | (1 << 38) | (1 << 47) | (1 << 35)
                   | (30 << 12) | (0o17 << 30) | (2 << 24)
                   | (3 << 6) | 0o23)
        transfer = decode_e70(control)
        self.assertTrue(transfer.is_read)
        self.assertTrue(transfer.phys_io)
        self.assertTrue(transfer.sect_io)
        self.assertTrue(transfer.raw_sect)
        self.assertEqual(transfer.unit, 30)
        self.assertEqual(transfer.paragraph, 2)
        self.assertEqual(transfer.words, 256)
        self.assertEqual(transfer.device, "host")
        self.assertTrue(transfer.mapped_disk)
        # rawSect+sectIo overrides tract/sector from the low 12 bits.
        raw = control & 0xFFF
        self.assertEqual(transfer.tract, (raw >> 2) & 0x1F)
        self.assertEqual(transfer.sector, raw & 3)
        self.assertEqual(transfer.mem_address, (0o17 << 10) | (2 << 8))

        drum = decode_e70((16 << 12) | (1 << 39))
        self.assertEqual(drum.device, "drum")
        self.assertTrue(drum.unit_lt_24)
        self.assertTrue(drum.unit_lt_17)
        self.assertEqual(drum.words, 1024)
        self.assertFalse(drum.raw_valid)

    def test_e70_input_validation_is_explicit(self):
        with self.assertRaises(ValueError):
            decode_e70(-1)
        with self.assertRaises(ValueError):
            decode_e70(1 << 48)
        with self.assertRaises(ValueError):
            self.block.evaluate(1 << 48)

    def test_nand_netlist_and_exhaustive_cross_check(self):
        report = self.block.resources()
        self.assertEqual(report["nand_gates"], 534)
        self.assertEqual(report["max_logic_depth"], 16)
        self.assertEqual(report["packages"], 134)
        self.assertEqual(report["part"], "K155LA3")
        self.assertEqual(report["control"]["interrupt_bits"],
                         "source-backed: SupervisorIoController.cs:21-42")
        self.assertEqual(report["control"]["port_map"],
                         "source-backed: SupervisorIoController.cs:99-174 (DISPAK/SIMH)")
        self.assertEqual(report["control"]["external_register_mapping"],
                         "assumption (internal state, not GRP)")
        self.assertEqual(self.block.verify(),
                         {"checked": 134912, "gates": 534})

    def test_observe_records_both_control_addresses_without_io(self):
        machine_memory = self.bank.register("PRP").value
        control = (1 << 39) | (24 << 12)
        observation = self.block.observe("*70", 0o100, control, 0o200)
        self.assertEqual(observation.name, "*70")
        self.assertEqual((observation.eff, observation.control_address),
                         (0o100, 0o200))
        self.assertEqual(observation.transfer.unit, 24)
        self.assertEqual(self.bank.register("PRP").value, machine_memory)
        self.assertEqual(self.bank.register("PRP_MASK").value, 0)

        other = self.block.observe("*64", 0o300)
        self.assertIsNone(other.control)
        self.assertIsNone(other.transfer)
        self.assertEqual([item.name for item in self.block.observations],
                         ["*70", "*64"])

    def test_observe_rejects_unknown_extracode_and_missing_control(self):
        with self.assertRaises(UvuError):
            self.block.observe("*99", 0)
        with self.assertRaises(UvuError):
            self.block.observe("*70", 0)
        with self.assertRaises(ValueError):
            self.block.observe("*64", 1 << 15)
        with self.assertRaises(ValueError):
            self.block.observe("*70", 0, 0, 1 << 15)

    def test_interrupt_latch_mask_and_notify(self):
        self.block.raise_interrupt(5)
        self.assertFalse(self.block.irq())
        self.assertFalse(self.block.system_irq())
        self.block.set_mask(1 << 5)
        self.assertTrue(self.block.irq())
        self.assertTrue(self.block.system_irq())
        self.assertEqual(self._external() & PERIPHERAL_INTERRUPT,
                         PERIPHERAL_INTERRUPT)
        self.block.clear_interrupt(5)
        self.assertFalse(self.block.irq())
        self.assertEqual(self._external() & PERIPHERAL_INTERRUPT, 0)
        with self.assertRaises(IndexError):
            self.block.raise_interrupt(24)

    def test_external_interrupts_and_wired_acknowledge(self):
        self.block.raise_external(TIMER_INTERRUPT | CHANNEL3_FREE | WIRED_INTERRUPTS)
        self.block.set_external_mask(TIMER_INTERRUPT)
        self.assertEqual(self.block.pending_external(), TIMER_INTERRUPT)
        self.assertTrue(self.block.system_irq())
        self.block.ack_external(0)
        self.assertEqual(self._external() & TIMER_INTERRUPT, 0)
        self.assertEqual(self._external() & WIRED_INTERRUPTS, WIRED_INTERRUPTS)
        self.assertFalse(self.block.system_irq())
        with self.assertRaises(ValueError):
            self.block.raise_external(1 << 48)

    def test_system_irq_combines_peripheral_and_external_sources(self):
        self.block.raise_interrupt(3)
        self.block.set_mask(1 << 3)
        self.block.raise_external(CHANNEL4_FREE)
        self.block.set_external_mask(CHANNEL4_FREE)
        outputs = self.block.evaluate()
        self.assertEqual(self.block._bit(outputs, "irq"), 1)
        self.assertEqual(self.block._bit(outputs, "external_irq"), 1)
        self.assertEqual(self.block._bit(outputs, "system_irq"), 1)

    def test_reset_and_create_only_netlist_export(self):
        self.block.raise_interrupt(7)
        self.block.set_mask(1 << 7)
        self.block.raise_external(TIMER_INTERRUPT)
        self.block.observe("*64", 0o10)
        self.block.reset()
        self.assertEqual((self.block._prp.value, self.block._mask.value,
                          self._external()), (0, 0, 0))
        self.assertEqual(self.block.observations, [])
        self.assertEqual(self.block.port_observations, [])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "uvu.json"
            self.block.export_netlist(path)
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["name"], "besm6-io-uvu")
            self.assertFalse(payload["physical_pinout_verified"])
            with self.assertRaises(FileExistsError):
                self.block.export_netlist(path)

    def test_port_decode_uses_simh_mask_and_known_ports(self):
        self.assertEqual(PORT_MASK, 0x87F)
        # Bit 7 is dropped by `aex & 04177`: 04003 stays 04003.
        observation = self.block.decode_port(2051 | 0o200, "read")
        self.assertEqual(observation.port, 2051)
        self.assertEqual(observation.name, "channel 3 status (04003)")
        self.assertEqual(self.block.decode_port(24, "write").port, 24)
        self.assertEqual(self.block.decode_port(127, None).direction, "read/write")
        with self.assertRaises(UvuError):
            self.block.decode_port(150, "read")
        with self.assertRaises(UvuError):
            self.block.decode_port(2051, "write")
        with self.assertRaises(UvuError):
            self.block.decode_port(24, "read")
        with self.assertRaises(ValueError):
            self.block.decode_port(-1)

    def test_supervisor_register_observe_updates_interrupt_state(self):
        mask_written = self.block.observe_register(
            REG_INTERRUPT_MASK, 1 << 39, write=True)
        self.assertEqual(mask_written.name, "external interrupt mask (REG 036)")
        self.assertEqual(self.block._external_mask, 1 << 39)
        self.block.raise_external(1 << 39)
        self.assertTrue(self.block.system_irq())
        ack = self.block.observe_register(REG_INTERRUPT_ACK, 0, write=True)
        self.assertIn("wired bits survive if set", ack.effect)
        self.assertEqual(self.block._external & (1 << 39), 0)
        # Wired bits are retained, not injected by an acknowledge.
        self.assertEqual(self.block._external & WIRED_INTERRUPTS, 0)
        read = self.block.observe_register(REG_INTERRUPT_READ_ALIAS)
        self.assertEqual(read.value, self.block._external)
        self.assertEqual(read.name, "interrupt read alias (REG 237)")
        with self.assertRaises(UvuError):
            self.block.observe_register(REG_INTERRUPT_MASK)
        with self.assertRaises(UvuError):
            self.block.observe_register(REG_INTERRUPT_READ_ALIAS, 0, write=True)
        with self.assertRaises(UvuError):
            self.block.observe_register(32, 0, write=True)
        self.assertEqual([item.direction for item in self.block.port_observations],
                         ["write", "write", "read"])

    def test_device_port_observe_drives_only_interrupt_state(self):
        self.block.observe_device(28, 1 << 5, write=True)  # 034: PRP mask
        self.assertEqual(self.block._mask.value, 1 << 5)
        self.block.raise_interrupt(5)
        ack = self.block.observe_device(
            24, (1 << 5) | WIRED_PERIPHERAL, write=True)  # 030: PRP ack
        self.assertEqual(ack.effect, "peripheral acknowledge applied (030)")
        # Wired peripheral bits survive only when already latched; they are
        # never invented by the acknowledge command.
        self.assertEqual(self.block._prp.value, 1 << 5)
        self.assertTrue(self.block.irq())
        raised = self.block.observe_device(25, 1, write=True)  # 031: IRQ bits 24..47
        self.assertEqual(raised.effect, "external interrupt bits raised (031)")
        self.assertEqual(self.block._external & (1 << 24), 1 << 24)

        status = self.block.observe_device(2051, write=False)
        self.assertIsNone(status.value)
        self.assertEqual(status.effect, "read observed; device data not produced")
        drum = self.block.observe_device(1, 0o1234, write=True)
        self.assertIn("transfer command not executed", drum.effect)
        self.assertEqual(self.block._prp.value, 1 << 5)
        with self.assertRaises(UvuError):
            self.block.observe_device(150, 0, write=True)
        with self.assertRaises(UvuError):
            self.block.observe_device(2051, 0, write=True)

    def test_port_netlist_outputs_match_observed_direction(self):
        read_outputs = self.block.evaluate(port=2051, write=0)
        self.assertEqual(self.block._bit(read_outputs, "port2051_eq"), 1)
        self.assertEqual(self.block._bit(read_outputs, "chan_status_read"), 1)
        self.assertEqual(self.block._bit(read_outputs, "prp_ack_write"), 0)
        write_outputs = self.block.evaluate(port=24, write=1)
        self.assertEqual(self.block._bit(write_outputs, "port24_eq"), 1)
        self.assertEqual(self.block._bit(write_outputs, "prp_ack_write"), 1)
        self.assertEqual(self.block._bit(write_outputs, "chan_status_read"), 0)

    def _external(self):
        return self.block._external


if __name__ == "__main__":
    unittest.main()
