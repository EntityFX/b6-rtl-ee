"""Targeted tests for the explicit hardware-extracode decode netlist."""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import extracode_decode_netlist as EDN  # noqa: E402
import hardware_io_path as PATH  # noqa: E402
import hardware_io_profile as PROFILE  # noqa: E402
import uvu_block as UVU  # noqa: E402
from netlist import Logic, bus_value  # noqa: E402

# Mirror the netlist's actual selection: the intersection of explicit
# hardware-path/profile refusals whose opcode fits the decoder's OP_BITS.
EXPLICIT_UNSUPPORTED = tuple(
    name for name in EDN.UNSUPPORTED_NAMES
    if name in PATH.UNSUPPORTED and name in PROFILE.UNSUPPORTED
)


class FakeMemory:
    def __init__(self, words=None):
        self.words = dict(words or {})
        self.reads = []
        self.writes = []

    def read_math(self, address, *args):
        self.reads.append(address)
        return self.words.get(address, 0)

    def write_math(self, address, value, *args):
        self.writes.append((address, value))


class FakeMachine:
    """Only the ABI fields the canonical hardware path uses."""

    def __init__(self, a=0, m14=0, words=None):
        self.a = type("Accumulator", (), {"value": a})()
        self.address = type("Address", (), {"get_m": lambda self, index: m14})()
        self.memory = FakeMemory(words)
        self.read_calls = []
        self.halted = False

    def read(self, address):
        self.read_calls.append(address)
        raise AssertionError("the operand-zero lookup must not read control words")


class ExtracodeDecodeNetlistTests(unittest.TestCase):
    def test_fresh_circuit_has_real_acyclic_nand_resources(self):
        first = EDN.build_circuit()
        second = EDN.build_circuit()
        self.assertIsNot(first, second)
        self.assertGreater(len(first.gates), 0)
        self.assertTrue(all(
            gate.a.index < gate.y.index and gate.b.index < gate.y.index
            for gate in first.gates))
        export = first.export()
        self.assertEqual(export["schema"], "besm6-nand-netlist-v1")
        self.assertEqual(export["gates"][0]["type"], "NAND2")
        self.assertFalse(export["physical_pinout_verified"])

        resources = EDN.resources(first)
        raw = first.resources()
        self.assertEqual(resources["nand_gates"], raw["nand_gates"])
        self.assertEqual(resources["packages"],
                         (raw["nand_gates"] + 3) // 4)
        self.assertEqual(resources["unused_nand_sections"],
                         resources["packages"] * 4 - resources["nand_gates"])
        self.assertEqual(resources["depth"], raw["max_logic_depth"])
        self.assertEqual(resources["max_internal_input_loads"],
                         raw["max_internal_input_loads"])
        self.assertEqual(resources["part"], "K155LA3")
        self.assertEqual(resources["sections_per_package"], 4)
        self.assertEqual(resources, EDN.resources(EDN.build_circuit()))

    def test_supported_and_unsupported_names_match_canonical_contract(self):
        decoder = EDN.ExtracodeDecodeNetlist()
        self.assertEqual(set(EDN.SUPPORTED_NAMES),
                         set(PATH.SUPPORTED) & set(PROFILE.SUPPORTED))
        self.assertEqual(EDN.UNSUPPORTED_NAMES, EXPLICIT_UNSUPPORTED)

        for name in EDN.SUPPORTED_NAMES:
            with self.subTest(name=name):
                control = EDN.e70_control(24) if name == "*70" else 0
                record = decoder.compare(name, eff=0, a=control)
                self.assertEqual(record["route"], record["expected_route"])
                self.assertTrue(record["matched"])

        for name in EDN.UNSUPPORTED_NAMES:
            with self.subTest(name=name):
                record = decoder.compare(name, eff=0, a=0)
                self.assertEqual(record["route"], "unsupported")
                self.assertEqual(record["expected_route"], "unsupported")
                self.assertEqual(record["expected_reason"],
                                 PATH.UNSUPPORTED[name])
                self.assertTrue(record["matched"])

        unknown = decoder.compare("*77", eff=0, a=0)
        self.assertEqual(unknown["route"], "unsupported")
        self.assertTrue(unknown["matched"])
        self.assertEqual(decoder.report()["mismatches"], [])

    def test_unit_boundaries_and_mapdrumtodisk_rejection(self):
        decoder = EDN.ExtracodeDecodeNetlist()
        expected = {
            0: "drum", 1: "drum", 2: "unsupported", 23: "unsupported",
            24: "disk", 25: "disk", 39: "disk", 40: "unsupported",
            55: "unsupported", 56: "unsupported", 63: "unsupported",
        }
        for unit, route in expected.items():
            with self.subTest(unit=unit):
                record = decoder.compare("*70", eff=0,
                                         a=EDN.e70_control(unit))
                self.assertEqual(record["unit"], unit)
                self.assertEqual(record["route"], route)
                self.assertEqual(record["expected_route"], route)
                self.assertEqual(record["netlist"]["mapped_disk"], 0)
                self.assertEqual(record["netlist"]["mapped_disk"],
                                 record["expected_uvu"]["disk_path"])
                self.assertTrue(record["matched"])

        for unit in (17, 24):
            with self.subTest(phys_io_unit=unit):
                record = decoder.compare(
                    "*70", eff=0,
                    a=EDN.e70_control(unit, phys_io=True))
                self.assertEqual(record["netlist"]["mapped_disk"], 1)
                self.assertEqual(record["expected_uvu"]["disk_path"], 1)
                self.assertEqual(record["route"], "unsupported")
                self.assertIn("physIo", record["expected_reason"])
                self.assertTrue(record["matched"])
        self.assertEqual(decoder.report()["mismatches"], [])

    def test_control_word_comes_from_raw_memory_or_a_by_abi(self):
        control = EDN.e70_control(24)
        decoder = EDN.ExtracodeDecodeNetlist()

        machine = FakeMachine(a=0o123456, m14=0o500,
                              words={0o500: control, 0: 0o777777})
        record = decoder.compare("*70", eff=0o500, machine=machine)
        self.assertEqual(machine.memory.reads, [0o500])
        self.assertEqual(machine.read_calls, [])
        self.assertEqual(record["control"], control)
        self.assertEqual(record["control_source"], "memory")
        self.assertEqual(record["memory_word"], control)
        self.assertEqual(record["expected_control"], control)

        from_a = FakeMachine(a=control, m14=0, words={0: 0o777777})
        record = decoder.compare("*70", eff=0, machine=from_a)
        self.assertEqual(from_a.memory.reads, [])
        self.assertEqual(from_a.read_calls, [])
        self.assertEqual(record["control"], control)
        self.assertEqual(record["control_source"], "A")
        self.assertEqual(record["memory_word"], 0)
        self.assertEqual(decoder.report()["memory_reads"], [{
            "address": 0o500,
            "callback": "machine.memory.read_math",
        }])
        self.assertEqual(decoder.report()["mismatches"], [])

    def test_m14_divergence_is_recorded_without_changing_selection(self):
        control = EDN.e70_control(24)
        decoder = EDN.ExtracodeDecodeNetlist()
        machine = FakeMachine(a=control, m14=0o777,
                              words={0o500: control})
        record = decoder.compare("*70", eff=0o500, machine=machine)
        self.assertEqual(record["m14_match"], 0)
        self.assertEqual(record["expected_m14_match"], 0)
        self.assertEqual(record["control"], control)
        self.assertTrue(any(
            item["kind"] == "m14_abi" and item["field"] == "m14"
            and item["netlist"] == 0o777 and item["expected"] == 0o500
            for item in decoder.mismatches))
        self.assertFalse(record["matched"])

        decoder = EDN.ExtracodeDecodeNetlist()
        aligned = FakeMachine(a=control, m14=0o500, words={0o500: control})
        record = decoder.compare("*70", eff=0o500, machine=aligned)
        self.assertEqual(record["m14_match"], 1)
        self.assertEqual(decoder.mismatches, [])
        self.assertTrue(record["matched"])

    def test_x_and_z_are_never_silently_coerced_to_zero(self):
        circuit = EDN.build_circuit()
        inputs = EDN.inputs_for("*70", 0, a=EDN.e70_control(24))
        inputs["op5"] = Logic.X
        outputs = circuit.evaluate(inputs)
        self.assertEqual(outputs["route_unsupported"], Logic.X)
        self.assertEqual(outputs["route_disk"], Logic.X)
        with self.assertRaises(ValueError):
            EDN._bit(outputs, "route_unsupported")

        inputs = EDN.inputs_for("*70", 0, a=EDN.e70_control(24))
        inputs["op5"] = Logic.Z
        outputs = circuit.evaluate(inputs)
        self.assertNotEqual(outputs["route_unsupported"], Logic.ZERO)

        inputs = EDN.inputs_for("*70", 0, a=EDN.e70_control(24))
        inputs["eff0"] = Logic.X
        outputs = circuit.evaluate(inputs)
        self.assertEqual(outputs["control_from_a"], Logic.X)
        self.assertEqual(outputs["control_from_mem"], Logic.X)

        inputs = EDN.inputs_for("*70", 0, a=EDN.e70_control(24))
        inputs["m140"] = Logic.Z
        outputs = circuit.evaluate(inputs)
        self.assertEqual(outputs["m14_match"], Logic.X)

        inputs = EDN.inputs_for("*70", 0o500, a=EDN.e70_control(24),
                                memory_word=EDN.e70_control(24))
        inputs["mem17"] = Logic.X
        outputs = circuit.evaluate(inputs)
        self.assertEqual(outputs["route_disk"], Logic.X)
        with self.assertRaises(ValueError):
            bus_value(outputs, "control", 48)

    def test_mismatch_record_captures_divergent_canonical_support(self):
        decoder = EDN.ExtracodeDecodeNetlist()
        with mock.patch.dict(PATH.SUPPORTED, {"*64": "synthetic supported"}), \
                mock.patch.dict(PROFILE.SUPPORTED,
                                {"*64": "synthetic supported"}):
            record = decoder.compare("*64", eff=0, a=0)
        self.assertEqual(record["route"], "unsupported")
        self.assertEqual(record["expected_route"], "supported-other")
        self.assertFalse(record["matched"])
        self.assertTrue(any(
            item["kind"] == "classification"
            and item["field"] == "route"
            and item["netlist"] == "unsupported"
            and item["expected"] == "supported-other"
            for item in decoder.mismatches))

        report = decoder.report()
        self.assertEqual(report["compared"], 1)
        self.assertEqual(len(report["mismatches"]), 1)
        json.dumps(report)

    def test_no_host_file_or_blockio_substitution(self):
        for symbol in ("BlockIo", "DubnaIO", "block_io", "dubna", "drum",
                       "tape"):
            with self.subTest(symbol=symbol):
                self.assertNotIn(symbol, vars(EDN))
        self.assertIn("none", EDN.HOST_SERVICES)

        decoder = EDN.ExtracodeDecodeNetlist()
        with mock.patch("builtins.open",
                        side_effect=AssertionError("host file was opened")):
            record = decoder.compare("*70", eff=0, a=EDN.e70_control(24))
        self.assertEqual(record["route"], "disk")
        self.assertEqual(decoder.memory_reads, [])

    def test_report_has_observe_schema_and_exact_resources(self):
        decoder = EDN.ExtracodeDecodeNetlist()
        decoder.compare("*70", eff=0, a=EDN.e70_control(24))
        decoder.compare("*74", eff=0, a=0)
        report = decoder.report()
        for key in ("schema", "block", "compared", "mismatches",
                    "comparisons", "resources", "assumptions", "unmodelled",
                    "timing_status", "verified"):
            with self.subTest(key=key):
                self.assertIn(key, report)
        self.assertEqual(report["schema"], EDN.SCHEMA)
        self.assertEqual(report["block"], EDN.BLOCK)
        self.assertEqual(report["compared"], 2)
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIs(report["verified"], False)
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        json.dumps(report)

        raw = EDN.build_circuit().resources()
        resources = report["resources"]
        self.assertEqual(resources["nand_gates"], raw["nand_gates"])
        self.assertEqual(resources["packages"], resources["quad_nand_packages"])
        self.assertEqual(resources["depth"], raw["max_logic_depth"])
        self.assertEqual(resources["unused_nand_sections"],
                         resources["packages"] * 4 - resources["nand_gates"])

    def test_cross_check_sources_and_unknown_timing(self):
        decoder = EDN.ExtracodeDecodeNetlist()
        contract = decoder.contract
        self.assertEqual(contract["disk_units"], [24, 39])
        self.assertEqual(contract["drum_units"], [0, 1])
        self.assertEqual(contract["mapped_disk_threshold"], 17)
        self.assertEqual(contract["uvu_extracodes"], list(UVU.EXTRACODES))
        self.assertEqual(contract["path_timing_status"], "unknown")
        self.assertEqual(contract["profile_timing_status"], "unknown")
        self.assertEqual(EDN.TIMING_STATUS, PATH.TIMING_STATUS)
        self.assertEqual(EDN.TIMING_STATUS, PROFILE.TIMING_STATUS)
        self.assertIn("*71", EDN.UNSUPPORTED_NAMES)
        self.assertNotIn("*71", UVU.EXTRACODES)
        for source in ("hardware_io_path.py", "hardware_io_profile.py",
                       "uvu_block.py", "netlist.py"):
            self.assertTrue(any(source in item
                                for item in decoder.report()["sources"]))


if __name__ == "__main__":
    unittest.main()
