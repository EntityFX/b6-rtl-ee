import sys
from pathlib import Path
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from memory_block import (  # noqa: E402
    MemoryBlock, MappingError, StoreBuffer, PageMap, PAGE_WORDS, PAGES,
    build_mapping_circuit, mapping_inputs)
from netlist import Logic, bus_inputs, bus_value  # noqa: E402
from address_unit import AddressUnit, IntCell  # noqa: E402
from machine_core import BlockMachine  # noqa: E402
from register_map import RegisterBank  # noqa: E402


def circuit_inputs(address, pages=None, protection=0):
    """Independent vector builder: does not call memory_block.mapping_inputs."""
    pages = list(range(PAGES)) if pages is None else list(pages)
    values = bus_inputs("addr15", 15, address)
    for page, physical in enumerate(pages):
        values.update(bus_inputs(f"p{page}", 5, physical))
    values.update(bus_inputs("prot32", PAGES, protection))
    return values


class MemoryBlockTests(unittest.TestCase):
    def setUp(self):
        self.memory = MemoryBlock(lanes=32)

    def test_all_50_bits_survive(self):
        for bit in (0, 23, 24, 47, 48, 49):
            raw = 1 << bit
            self.memory.write_raw(123, raw)
            self.assertEqual(self.memory.read_raw(123), raw)

    def test_mapping_translates_mathematical_page(self):
        self.memory.mapping.set_page(1, 7)
        self.memory.write_math(1024 + 5, 0x123)
        self.assertEqual(self.memory.read_raw(7 * 1024 + 5), 0x123)
        self.assertEqual(self.memory.read_math(1024 + 5), 0x123)

    def test_protection_blocks_operand_read_and_write(self):
        self.memory.mapping.set_protected(2)
        with self.assertRaises(MappingError):
            self.memory.read_math(2 * 1024, operand=True)
        with self.assertRaises(MappingError):
            self.memory.write_math(2 * 1024, 0)
        # Instruction fetch may use a different profile; raw access stays possible.
        self.memory.write_raw(2 * 1024, 7)
        self.assertEqual(self.memory.read_raw(2 * 1024), 7)

    def test_store_buffer_keeps_physical_target_after_page_remap(self):
        buffer = StoreBuffer(capacity=2)
        self.memory.mapping.set_page(3, 9)
        physical = self.memory.mapping.translate(3 * 1024 + 4)
        self.assertTrue(buffer.enqueue(physical, 0x55))
        self.memory.mapping.set_page(3, 10)
        self.assertEqual(buffer.commit_next(self.memory), (physical, 0x55))
        self.assertEqual(self.memory.read_raw(physical), 0x55)
        self.assertEqual(self.memory.read_raw(10 * 1024 + 4), 0)

    def test_store_buffer_capacity_and_validation(self):
        buffer = StoreBuffer(capacity=1)
        self.assertTrue(buffer.enqueue(0, 1))
        self.assertFalse(buffer.enqueue(1, 2))
        for address, raw in ((-1, 0), (1 << 15, 0), (0, 1 << 50)):
            with self.assertRaises(ValueError):
                buffer.enqueue(address, raw)


class MappingCircuitTests(unittest.TestCase):
    def test_mapping_circuit_shape_is_explicit_nand(self):
        circuit = build_mapping_circuit()
        self.assertEqual(circuit.name, "besm6-memory-mapping")
        # 15 address + 32*5 page + 32 protection bits.
        self.assertEqual(len(circuit.inputs), 15 + PAGES * 5 + PAGES)
        self.assertEqual(len(circuit.outputs), 16)
        for bit in range(15):
            self.assertIn(f"physical15{bit}", circuit.outputs)
        self.assertIn("protected", circuit.outputs)
        for name in ("addr150", "addr1514", "p00", "p04", "p310", "p314",
                     "prot320", "prot3231"):
            self.assertIn(name, circuit.inputs)
        self.assertGreater(len(circuit.gates), 0)
        data = circuit.export()
        self.assertEqual(data["schema"], "besm6-nand-netlist-v1")
        self.assertEqual(len(data["gates"]), len(circuit.gates))
        self.assertFalse(data["physical_pinout_verified"])

    def test_mux_tree_selects_every_page_and_all_fields(self):
        circuit = build_mapping_circuit()
        pages = [(page * 5 + 3) % PAGES for page in range(PAGES)]  # permutation
        for page in range(PAGES):
            for offset in (0, 1, PAGE_WORDS // 2, PAGE_WORDS - 1):
                address = page * PAGE_WORDS + offset
                outputs = circuit.evaluate(circuit_inputs(address, pages, 0))
                self.assertEqual(bus_value(outputs, "physical15", 15),
                                 pages[page] * PAGE_WORDS + offset)
        # Every 5-bit value of one page field must reach the output unmangled.
        address = 15 * PAGE_WORDS + 0x2AA
        for physical in range(PAGES):
            pages[15] = physical
            outputs = circuit.evaluate(circuit_inputs(address, pages, 0))
            self.assertEqual(bus_value(outputs, "physical15", 15),
                             physical * PAGE_WORDS + 0x2AA)

    def test_protection_output_is_one_hot_selection_of_mask(self):
        circuit = build_mapping_circuit()
        for mask in (0, 1, 1 << 31, (1 << 0) | (1 << 31), 0xA5A5A5A5):
            for page in range(PAGES):
                outputs = circuit.evaluate(
                    circuit_inputs(page * PAGE_WORDS, None, mask))
                expected = bool(mask & (1 << page))
                self.assertEqual(outputs["protected"] is Logic.ONE, expected)
                self.assertEqual(outputs["protected"] is Logic.ZERO, not expected)
        # Page inputs cannot affect the protection output.
        outputs = circuit.evaluate(circuit_inputs(0x7FFF, [0] * PAGES, 1 << 0))
        self.assertIs(outputs["protected"], Logic.ZERO)
        outputs = circuit.evaluate(circuit_inputs(0x0000, [31] * PAGES, 1 << 0))
        self.assertIs(outputs["protected"], Logic.ONE)


class PageMapObservationTests(unittest.TestCase):
    def setUp(self):
        self.mapping = PageMap()

    def test_evaluate_translate_matches_fast_translate(self):
        self.mapping.set_page(5, 19)
        for address in (0, 1, 5 * PAGE_WORDS, 5 * PAGE_WORDS + 1023):
            self.assertEqual(self.mapping.evaluate_translate(address),
                             self.mapping.translate(address))
        self.assertEqual(self.mapping.evaluate_translate(5 * PAGE_WORDS + 9),
                         19 * PAGE_WORDS + 9)

    def test_evaluate_protected_accepts_address_and_page_forms(self):
        self.mapping.set_protected(0)
        self.mapping.set_protected(PAGES - 1)
        for page in range(PAGES):
            expected = page in (0, PAGES - 1)
            self.assertEqual(self.mapping.evaluate_protected(page, address_form=False),
                             expected)
            for offset in (0, PAGE_WORDS - 1):
                self.assertEqual(
                    self.mapping.evaluate_protected(page * PAGE_WORDS + offset),
                    expected)
                self.assertEqual(
                    self.mapping.evaluate_protected(page * PAGE_WORDS + offset),
                    self.mapping.is_protected(page))
        self.assertTrue(self.mapping.evaluate_protected(0, address_form=False))
        self.assertTrue(self.mapping.evaluate_protected(PAGES - 1, address_form=False))
        self.assertFalse(self.mapping.evaluate_protected(1, address_form=False))
        self.assertFalse(self.mapping.evaluate_protected(PAGES - 2, address_form=False))

    def test_circuit_observes_set_page_and_set_protected_immediately(self):
        self.assertEqual(self.mapping.evaluate_translate(7 * PAGE_WORDS + 5),
                         7 * PAGE_WORDS + 5)
        self.mapping.set_page(7, 23)
        self.assertEqual(self.mapping.evaluate_translate(7 * PAGE_WORDS + 5),
                         23 * PAGE_WORDS + 5)
        self.mapping.set_page(7, 2)
        self.assertEqual(self.mapping.evaluate_translate(7 * PAGE_WORDS + 5),
                         2 * PAGE_WORDS + 5)
        self.assertFalse(self.mapping.evaluate_protected(7, address_form=False))
        self.mapping.set_protected(7)
        self.assertTrue(self.mapping.evaluate_protected(7, address_form=False))
        self.mapping.set_protected(7, protected=False)
        self.assertFalse(self.mapping.evaluate_protected(7, address_form=False))

    def test_verify_cross_checks_all_pages_and_protection_ends(self):
        pages = [(page * 11 + 7) % PAGES for page in range(PAGES)]
        for page, physical in enumerate(pages):
            self.mapping.set_page(page, physical)
        self.mapping.set_protected(0)
        self.mapping.set_protected(PAGES - 1)
        before = self.mapping.protection
        report = self.mapping.verify()
        self.assertTrue(report["passed"])
        self.assertEqual(report["pages"], PAGES)
        self.assertEqual(report["protection_bits"], [0, PAGES - 1])
        self.assertGreaterEqual(report["checked"], PAGES * 6 * 2 + 256 * 2)
        # verify is observe-only: the real protection mask is restored.
        self.assertEqual(self.mapping.protection, before)
        for address in (0, 1, 15 * PAGE_WORDS + 1023, (1 << 15) - 1):
            self.assertEqual(self.mapping.evaluate_translate(address),
                             self.mapping.translate(address))

    def test_resources_are_derived_from_the_circuit(self):
        report = self.mapping.resources()
        gates = len(self.mapping.circuit.gates)
        self.assertEqual(report["nand_gates"], gates)
        self.assertEqual(report["packages"], (gates + 3) // 4)
        self.assertEqual(report["unused_nand_sections"], report["packages"] * 4 - gates)
        self.assertEqual(report["part"], "K155LA3")
        self.assertGreater(report["max_logic_depth"], 0)
        self.assertLess(report["max_logic_depth"], gates)
        self.assertIn("DRAM RAS/CAS/refresh", report["unmodelled"])
        self.assertNotIn("delay_ns", report)
        self.assertEqual(report["pages"], PAGES)

    def test_invalid_inputs_are_rejected(self):
        for address in (-1, 1 << 15, 1.5, "0"):
            with self.assertRaises(ValueError):
                self.mapping.evaluate_translate(address)
            with self.assertRaises(ValueError):
                self.mapping.evaluate_protected(address)
        with self.assertRaises(TypeError):
            self.mapping.evaluate_protected(0, address_form=1)
        for page in (-1, PAGES):
            with self.assertRaises(IndexError):
                self.mapping.evaluate_protected(page, address_form=False)
        with self.assertRaises(ValueError):
            mapping_inputs(0, list(range(PAGES - 1)), 0)
        with self.assertRaises(ValueError):
            mapping_inputs(0, [0] * (PAGES - 1) + [PAGES], 0)
        with self.assertRaises(ValueError):
            mapping_inputs(0, list(range(PAGES)), 1 << PAGES)
        circuit = build_mapping_circuit()
        with self.assertRaises(ValueError):
            circuit.evaluate({})
        inputs = circuit_inputs(0)
        inputs["extra"] = 0
        with self.assertRaises(ValueError):
            circuit.evaluate(inputs)


class CanonicalRegisterTests(unittest.TestCase):
    """PageMap state lives in the canonical RZ/RP cells, not in Python lists."""

    def setUp(self):
        self.bank = RegisterBank(IntCell)
        self.mapping = PageMap(bank=self.bank)

    def test_pagemap_binds_canonical_rz_rp_cells(self):
        self.assertIs(self.mapping.registers, self.bank)
        self.assertIs(self.mapping._rz, self.bank.register("RZ"))
        self.assertIs(self.mapping._rz, self.bank.blocks["memory.mapping"]["RZ"][0])
        self.assertEqual(self.bank.register("RZ").bits, 32)
        self.assertEqual(len(self.bank.blocks["memory.mapping"]["RP"]), PAGES)
        for page in range(PAGES):
            self.assertIs(self.mapping._rp[page], self.bank.register("RP", page))
            self.assertEqual(self.bank.register("RP", page).bits, 5)

    def test_set_page_and_set_protected_write_cells(self):
        self.mapping.set_page(4, 21)
        self.assertEqual(self.bank.register("RP", 4).value, 21)
        self.mapping.set_protected(4)
        self.assertEqual(self.bank.register("RZ").value, 1 << 4)
        self.mapping.set_protected(4, protected=False)
        self.assertEqual(self.bank.register("RZ").value, 0)
        self.assertEqual(self.mapping.pages[4], 21)

    def test_page_and_protection_adapters_track_cells(self):
        self.bank.register("RP", 6).clock(30)
        self.assertEqual(self.mapping.pages[6], 30)
        self.assertEqual(self.mapping.translate(6 * PAGE_WORDS + 3),
                         30 * PAGE_WORDS + 3)
        self.bank.register("RZ").clock(1 << 6)
        self.assertTrue(self.mapping.is_protected(6))
        self.assertTrue(self.mapping.evaluate_protected(6, address_form=False))
        self.mapping.protection = 1 << 7
        self.assertEqual(self.bank.register("RZ").value, 1 << 7)
        self.assertFalse(self.mapping.is_protected(6))
        self.assertTrue(self.mapping.is_protected(7))
        self.mapping.pages[8] = 12
        self.assertEqual(self.bank.register("RP", 8).value, 12)
        self.mapping.pages = list(range(PAGES))
        self.assertEqual([cell.value for cell in self.mapping._rp],
                         list(range(PAGES)))

    def test_translate_and_protection_match_nand(self):
        for page in range(PAGES):
            self.mapping.set_page(page, (page * 7 + 3) % PAGES)
        self.mapping.set_protected(1)
        self.mapping.set_protected(PAGES - 2)
        for page in range(PAGES):
            for offset in (0, 1, PAGE_WORDS - 1):
                address = page * PAGE_WORDS + offset
                self.assertEqual(self.mapping.evaluate_translate(address),
                                 self.mapping.translate(address))
                self.assertEqual(self.mapping.evaluate_protected(address),
                                 self.mapping.is_protected(page))
            self.assertEqual(
                self.mapping.evaluate_protected(page, address_form=False),
                self.mapping.is_protected(page))

    def test_verify_restores_cells(self):
        pages = [(page * 13 + 5) % PAGES for page in range(PAGES)]
        for page, physical in enumerate(pages):
            self.mapping.set_page(page, physical)
        self.mapping.set_protected(2)
        self.mapping.set_protected(PAGES - 3)
        rz_before = self.bank.register("RZ").value
        rp_before = [cell.value for cell in self.mapping._rp]
        report = self.mapping.verify()
        self.assertTrue(report["passed"])
        self.assertEqual(self.bank.register("RZ").value, rz_before)
        self.assertEqual([cell.value for cell in self.mapping._rp], rp_before)
        self.assertEqual(self.mapping.protection, rz_before)

    def test_default_pagemap_owns_canonical_cells(self):
        mapping = PageMap()
        self.assertIsInstance(mapping.registers, RegisterBank)
        self.assertEqual(mapping.pages, list(range(PAGES)))
        self.assertEqual(mapping.protection, 0)
        self.assertIn("RZ", mapping.registers.blocks["memory.mapping"])
        self.assertEqual(len(mapping.registers.blocks["memory.mapping"]["RP"]), PAGES)
        self.assertIs(mapping._rp[0], mapping.registers.register("RP", 0))
        mapping.set_page(2, 17)
        mapping.set_protected(2)
        self.assertEqual(mapping.registers.register("RP", 2).value, 17)
        self.assertEqual(mapping.registers.register("RZ").value, 1 << 2)

    def test_memoryblock_shares_supplied_bank(self):
        memory = MemoryBlock(bank=self.bank)
        self.assertIs(memory.registers, self.bank)
        self.assertIs(memory.mapping.registers, self.bank)
        self.assertIs(memory.mapping._rz, self.bank.register("RZ"))
        memory.mapping.set_page(9, 3)
        self.assertEqual(self.bank.register("RP", 9).value, 3)
        memory.mapping.set_protected(9)
        self.assertEqual(self.bank.register("RZ").value, 1 << 9)
        with self.assertRaises(MappingError):
            memory.read_math(9 * PAGE_WORDS, operand=True)
        with self.assertRaises(MappingError):
            memory.write_math(9 * PAGE_WORDS, 0)


class MachineBankIntegrationTests(unittest.TestCase):
    """A BlockMachine can host the mapping cells in its common register bank."""

    def test_blockmachine_memory_mapping_owns_rz_rp(self):
        machine = BlockMachine()
        mapping = machine.memory.mapping
        self.assertIs(machine.memory.registers, mapping.registers)
        self.assertIs(mapping._rz, mapping.registers.register("RZ"))
        self.assertEqual(len(mapping.registers.blocks["memory.mapping"]["RP"]), PAGES)

    def test_blockmachine_with_shared_bank_uses_one_set_of_cells(self):
        bank = RegisterBank(IntCell)
        machine = BlockMachine(memory=MemoryBlock(bank=bank))
        machine.address = AddressUnit(bank=bank)
        machine.attach_hardware_blocks()
        self.assertIs(machine.address.registers, bank)
        self.assertIs(machine.memory.mapping.registers, bank)
        self.assertIs(machine.memory.mapping._rz,
                      bank.blocks["memory.mapping"]["RZ"][0])
        machine.memory.mapping.set_page(3, 11)
        self.assertEqual(bank.register("RP", 3).value, 11)
        machine.memory.mapping.set_protected(3)
        self.assertEqual(bank.register("RZ").value, 1 << 3)
        self.assertTrue(machine.memory.mapping.evaluate_protected(
            3, address_form=False))


if __name__ == "__main__":
    unittest.main()
