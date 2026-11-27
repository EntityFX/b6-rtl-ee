"""Targeted tests for the hardware I/O path observe/reference NAND graph."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import hardware_io_path as PATH  # noqa: E402
import hardware_io_path_netlist as HPN  # noqa: E402
import hardware_io_profile as PROFILE  # noqa: E402
import uvu_block as UVU  # noqa: E402
from netlist import Circuit, Logic, bus_value  # noqa: E402

APPROVED_TEMP = Path(
    os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")),
    "Temp", "opencode",
)
EXPLICIT_UNSUPPORTED = tuple(
    name for name in HPN.UNSUPPORTED_NAMES
    if name in PATH.UNSUPPORTED and name in PROFILE.UNSUPPORTED
)


def fields(record, key):
    return record["fields"][key]["expected"], record["fields"][key]["observed"]


class CircuitShapeTests(unittest.TestCase):
    def test_fresh_circuit_is_real_acyclic_nand(self):
        first, second = HPN.build_circuit(), HPN.build_circuit()
        self.assertIsNot(first, second)
        self.assertIsNot(first.inputs["op0"], second.inputs["op0"])
        self.assertEqual(first.resources(), second.resources())
        self.assertGreater(len(first.gates), 0)
        for gate in first.gates:
            self.assertLess(gate.a.index, gate.y.index)
            self.assertLess(gate.b.index, gate.y.index)
            self.assertNotEqual(gate.a.index, gate.y.index)
        exported = first.export()
        self.assertEqual(exported["schema"], "besm6-nand-netlist-v1")
        self.assertEqual(exported["gates"][0]["type"], "NAND2")
        self.assertFalse(exported["physical_pinout_verified"])

    def test_resources_match_fresh_circuit_and_have_no_electrical_claims(self):
        raw = HPN.build_circuit().resources()
        resources = HPN.resources()
        self.assertEqual(resources, HPN.resources(HPN.build_circuit()))
        self.assertEqual(resources["nand_gates"], raw["nand_gates"])
        self.assertEqual(resources["packages"], (raw["nand_gates"] + 3) // 4)
        self.assertEqual(resources["quad_nand_packages"], resources["packages"])
        self.assertEqual(resources["unused_nand_sections"],
                         resources["packages"] * 4 - resources["nand_gates"])
        self.assertEqual(resources["depth"], raw["max_logic_depth"])
        self.assertEqual(resources["max_logic_depth"], raw["max_logic_depth"])
        self.assertEqual(resources["max_internal_input_loads"],
                         raw["max_internal_input_loads"])
        self.assertEqual(resources["part"], "K155LA3")
        self.assertEqual(resources["sections_per_package"], 4)
        for key in ("ns", "MHz", "frequency", "gate_equivalent", "GE",
                    "pinout", "tpd", "setup", "hold"):
            self.assertNotIn(key, resources)
        self.assertEqual(HPN.HardwareIoPathNetlist().resources(), resources)

    def test_no_host_executor_or_second_state(self):
        for key in ("BlockIo", "DubnaIO", "block_io", "dubna", "drum",
                    "tape", "BlockMachine", "execute_guest"):
            self.assertNotIn(key, vars(HPN))
        self.assertIn("none", HPN.HOST_SERVICES)
        net = HPN.HardwareIoPathNetlist()
        self.assertEqual(set(vars(net)), {
            "circuit", "_contract", "_compared", "_mismatches", "_cases",
            "_outcomes", "_callbacks"})
        self.assertIsInstance(net.circuit, Circuit)
        for key in ("path", "machine", "adapter", "memory", "engine",
                    "guest", "registers"):
            self.assertFalse(hasattr(net, key))


class CircuitBehaviourTests(unittest.TestCase):
    def test_supported_unsupported_and_unknown_names(self):
        self.assertEqual(set(HPN.SUPPORTED_NAMES),
                         set(PATH.SUPPORTED) & set(PROFILE.SUPPORTED))
        self.assertEqual(HPN.UNSUPPORTED_NAMES, EXPLICIT_UNSUPPORTED)
        for name in HPN.ALL_NAMES:
            with self.subTest(name=name):
                control = HPN.e70_control(24) if name == "*70" else 0
                decision = HPN.probe(name=name, a=control)
                self.assertEqual(decision["route"],
                                 "halt" if name == "*74" else (
                                     "disk" if name == "*70" else "unsupported"))
        for name in ("*77", "*00", "*777", "EXTRA", object()):
            with self.subTest(name=name), self.assertRaises(Exception):
                HPN.make_inputs(name=name)

    def test_control_word_source_and_raw_callback_echo(self):
        control = HPN.e70_control(24, zone=1, page=1, is_read=True)
        from_a = HPN.probe(name="*70", eff=0, a=control, memory_word=0o777777)
        self.assertEqual(from_a["control"], control)
        self.assertEqual(from_a["control_from_a"], 1)
        self.assertEqual(from_a["control_from_mem"], 0)
        self.assertEqual(from_a["dma_addr"], 1 << 10)
        from_mem = HPN.probe(name="*70", eff=0o500, memory_word=control,
                             a=0o777777, m14=0o500)
        self.assertEqual(from_mem["control"], control)
        self.assertEqual(from_mem["control_from_mem"], 1)
        self.assertEqual(from_mem["m14_match"], 1)
        echoed = HPN.probe(name="*70", raw_addr=0, raw_value=(1 << 49) | 7)
        self.assertEqual(echoed["raw_addr"], 0)
        self.assertEqual(echoed["raw_value"], (1 << 49) | 7)
        self.assertEqual(echoed["dma_zero"], 1)

    def test_unit_boundaries_policy_refusals_and_ready_bits(self):
        expected = {
            0: "drum", 1: "drum", 2: "unsupported", 17: "unsupported",
            23: "unsupported", 24: "disk", 25: "disk", 39: "disk",
            40: "unsupported", 55: "unsupported", 63: "unsupported",
        }
        for unit, route in expected.items():
            with self.subTest(unit=unit):
                decision = HPN.probe(name="*70", a=HPN.e70_control(unit, page=1))
                self.assertEqual(decision["unit"], unit)
                self.assertEqual(decision["route"], route)
        mapped = HPN.probe(name="*70", a=HPN.e70_control(24, phys_io=True))
        self.assertEqual(mapped["mapped_disk"], 1)
        self.assertEqual(mapped["route"], "unsupported")
        self.assertEqual(mapped["accepted"], 0)
        seek = HPN.probe(name="*70", a=HPN.e70_control(24) | (1 << 40))
        self.assertEqual(seek["seek_reject"], 1)
        self.assertEqual(seek["route"], "unsupported")
        zone = HPN.probe(name="*70", a=HPN.e70_control(24, zone=0x400))
        self.assertEqual(zone["zone_reject"], 1)
        self.assertEqual(zone["route"], "unsupported")
        disk = HPN.probe(name="*70", a=HPN.e70_control(24, page=1))
        self.assertEqual(disk["ready_bit"], UVU.CHANNEL3_FREE)
        disk1 = HPN.probe(name="*70", a=HPN.e70_control(32, page=1))
        self.assertEqual(disk1["ready_bit"], UVU.CHANNEL4_FREE)
        drum = HPN.probe(name="*70", a=HPN.e70_control(0, page=1))
        self.assertEqual(drum["ready_bit"], UVU.DRUM1_FREE)
        drum1 = HPN.probe(name="*70", a=HPN.e70_control(1, page=1))
        self.assertEqual(drum1["ready_bit"], UVU.DRUM2_FREE)
        sector = HPN.probe(name="*70", a=HPN.e70_control(
            0, sect_io=True, raw_sect=True, sector=3, zone=1))
        self.assertEqual(sector["raw_valid"], 1)
        self.assertEqual(sector["words_planned"], 258)
        self.assertEqual(sector["sector"], 1)

    def test_x_and_z_inputs_are_never_coerced_to_zero(self):
        circuit = HPN.build_circuit()
        inputs = HPN.make_inputs(name="*70", a=HPN.e70_control(24))
        inputs["op5"] = "X"
        outputs = circuit.evaluate(inputs)
        self.assertIs(outputs["route_unsupported"], Logic.X)
        self.assertIs(outputs["route_disk"], Logic.X)
        with self.assertRaises(ValueError):
            HPN._bit(outputs, "route_unsupported")

        inputs = HPN.make_inputs(name="*70", a=HPN.e70_control(24))
        inputs["eff0"] = Logic.X
        outputs = circuit.evaluate(inputs)
        self.assertIs(outputs["control_from_a"], Logic.X)
        self.assertIs(outputs["control_from_mem"], Logic.X)
        inputs = HPN.make_inputs(name="*70", a=HPN.e70_control(24),
                                 eff=0o500, memory_word=HPN.e70_control(24))
        inputs["mem17"] = Logic.Z
        outputs = circuit.evaluate(inputs)
        self.assertIs(outputs["route_disk"], Logic.X)
        with self.assertRaises(ValueError):
            bus_value(outputs, "control", HPN.CTRL_BITS)

        inputs = HPN.make_inputs(name="*70", a=HPN.e70_control(24))
        inputs["m140"] = Logic.Z
        self.assertIs(circuit.evaluate(inputs)["m14_match"], Logic.X)
        inputs = HPN.make_inputs(name="*70", raw_addr=0, raw_value=7)
        inputs["raw_addr0"] = Logic.X
        outputs = circuit.evaluate(inputs)
        self.assertIs(outputs["raw_addr_echo0"], Logic.X)
        with self.assertRaises(ValueError):
            bus_value(outputs, "raw_addr_echo", HPN.DMA_BITS)
        with self.assertRaises(HPN.UnsupportedNetlistRequest):
            HPN.HardwareIoPathNetlist().compare_call(
                "*70", a=HPN.e70_control(24), levels={"op5": "X"})

    def test_invalid_arguments_are_refused_not_skipped(self):
        for kwargs in (dict(eff=-1), dict(eff=1 << HPN.EFF_BITS),
                       dict(a=1 << HPN.CTRL_BITS),
                       dict(memory_word=1 << HPN.CTRL_BITS),
                       dict(raw_addr=1 << HPN.DMA_BITS),
                       dict(raw_value=1 << HPN.RAW_BITS),
                       dict(bound=2), dict(m14=1 << HPN.EFF_BITS)):
            with self.subTest(kwargs=kwargs), self.assertRaises((TypeError, ValueError)):
                HPN.make_inputs(**kwargs)
        with self.assertRaises(HPN.UnsupportedNetlistRequest):
            HPN.make_inputs(name="*77")
        with self.assertRaises(TypeError):
            HPN.make_inputs(name=object())
        with self.assertRaises(HPN.UnsupportedNetlistRequest):
            HPN.make_inputs(levels={"unknown_pin": "X"})
        with self.assertRaises(TypeError):
            HPN.probe(circuit=object())
        with self.assertRaises(HPN.UnsupportedNetlistRequest):
            HPN.HardwareIoPathNetlist().compare_call("*70", media="host-file")


class CanonicalCrossCheckTests(unittest.TestCase):
    maxDiff = None

    def test_directed_calls_match_private_canonical_path(self):
        net = HPN.HardwareIoPathNetlist()
        records = {record["case"]: record for record in net.compare_directed()}
        self.assertEqual(net.report()["mismatches"], [])
        self.assertTrue(all(record["matched"] for record in records.values()))
        disk = records["disk-read"]
        self.assertEqual(fields(disk, "route"), ("disk", "disk"))
        self.assertEqual(fields(disk, "words"), (1032, 1032))
        self.assertEqual(fields(disk, "ready_bit"),
                         (UVU.CHANNEL3_FREE, UVU.CHANNEL3_FREE))
        self.assertEqual(fields(disk, "memory_write_callback"), (1, 1))
        self.assertEqual(fields(records["disk-page-zero"], "memory_address"), (0, 0))
        self.assertEqual(fields(records["control-from-memory"], "control_source"),
                         ("memory", "memory"))
        self.assertEqual(fields(records["drum-sector"], "words"), (258, 258))
        self.assertEqual(fields(records["pending"], "pending"), (1, 1))
        self.assertEqual(fields(records["halt"], "halted"), (1, 1))
        self.assertEqual(fields(records["unsupported-e64"], "refusal"),
                         ("UnsupportedExtracode", "UnsupportedExtracode"))
        self.assertEqual(fields(records["missing-media"], "refusal"),
                         ("UvuAdapterError", "UvuAdapterError"))
        self.assertEqual(fields(records["mapped-disk"], "route"),
                         ("unsupported", "unsupported"))
        self.assertEqual(fields(records["disk-seek"], "refusal"),
                         ("UvuAdapterError", "UvuAdapterError"))
        self.assertTrue(net.report()["callback_contract"]["address_zero_seen"])
        self.assertTrue(net.report()["callback_contract"]["addresses_in_range"])
        self.assertTrue(net.report()["callback_contract"]["values_in_range"])

    def test_boundary_and_pseudorandom_calls_have_no_mismatches(self):
        net = HPN.HardwareIoPathNetlist()
        net.compare_boundaries()
        net.compare_pseudorandom(samples=32)
        report = net.report()
        self.assertEqual(report["mismatches"], [])
        self.assertGreater(report["compared"], 500)
        for key in ("disk", "drum", "halt", "unsupported", "refusal"):
            self.assertGreater(report["outcomes"][key], 0)
        self.assertGreater(report["callback_contract"]["observed_calls"], 0)

    def test_m14_divergence_is_recorded_and_not_resolved(self):
        control = HPN.e70_control(24, zone=1, page=1)
        net = HPN.HardwareIoPathNetlist()
        divergent = net.compare_call("*70", eff=0o500, memory_word=control,
                                     m14=0o777, case="m14-divergent")
        self.assertEqual(divergent["m14_divergence"], 1)
        self.assertFalse(divergent["matched"])
        self.assertEqual(fields(divergent, "control"), (control, control))
        self.assertTrue(any(item["kind"] == "m14_abi"
                            and item["field"] == "m14"
                            and item["expected"] == 0o500
                            and item["observed"] == 0o777
                            for item in net.report()["mismatches"]))
        aligned = net.compare_call("*70", eff=0o500, memory_word=control,
                                   m14=0o500, case="m14-aligned")
        self.assertTrue(aligned["matched"])

    def test_unknown_call_is_refused_by_both_sides(self):
        net = HPN.HardwareIoPathNetlist()
        for name in ("*77", "*00", "*777", "EXTRA"):
            with self.subTest(name=name):
                record = net.compare_unknown(name)
                self.assertTrue(record["matched"])
                self.assertEqual(record["canonical_refusal"],
                                 "UnsupportedExtracode")
        self.assertEqual(net.report()["mismatches"], [])

    def test_mismatches_are_written_on_biased_observation(self):
        class Biased(HPN.HardwareIoPathNetlist):
            def probe(self, **kwargs):
                decision = super().probe(**kwargs)
                if decision["route"] == "disk":
                    decision["unit"] ^= 1
                    decision["words_planned"] ^= 1
                return decision

        net = Biased()
        record = net.compare_call("*70", a=HPN.e70_control(24), case="biased")
        self.assertFalse(record["matched"])
        report = net.report()
        self.assertEqual({item["field"] for item in report["mismatches"]},
                         {"unit", "words_planned"})
        self.assertTrue(all(item["case"] == "biased"
                            and item["kind"] == "path-call"
                            and item["expected"] != item["observed"]
                            for item in report["mismatches"]))
        self.assertEqual(report["compared"], len(HPN.CALL_FIELDS))
        json.dumps(report)

    def test_reset_clears_observations_but_keeps_the_graph(self):
        net = HPN.HardwareIoPathNetlist()
        circuit = net.circuit
        net.compare_call("*70", a=HPN.e70_control(24))
        self.assertGreater(net.report()["compared"], 0)
        self.assertIs(net.reset(), net)
        cleared = net.report()
        self.assertEqual(cleared["compared"], 0)
        self.assertEqual(cleared["mismatches"], [])
        self.assertEqual(cleared["cases"], 0)
        self.assertTrue(all(value == 0 for value in cleared["outcomes"].values()))
        self.assertIs(net.circuit, circuit)
        reset = net.compare_reset()
        self.assertTrue(reset["matched"])
        self.assertEqual(fields(reset, "bound"), (0, 0))
        self.assertEqual(fields(reset, "fresh_halts"), (0, 0))
        self.assertEqual(fields(reset, "halt_recorded"), (1, 1))

    def test_profile_contract_uses_private_machine_and_raw_callbacks(self):
        net = HPN.HardwareIoPathNetlist()
        record = net.compare_profile_contract()
        self.assertTrue(record["matched"])
        self.assertEqual(fields(record, "read_raw"),
                         ("machine.memory.read_math",
                          "machine.memory.read_math"))
        self.assertEqual(fields(record, "write_raw"),
                         ("machine.memory.write_math",
                          "machine.memory.write_math"))
        for key in ("attached", "read_callable", "write_callable",
                    "shared_adapter", "extracode_is_path",
                    "unattached_untouched", "caller_memory_untouched"):
            self.assertEqual(fields(record, key), (1, 1))
        contract = net.report()["cross_check"]
        self.assertEqual(contract["profile_routes"],
                         sorted(PROFILE.ROUTES))
        self.assertEqual(contract["disk_units"], [24, 39])
        self.assertEqual(contract["drum_units"], [0, 1])
        self.assertIn("*64", net.report()["unsupported"])

    def test_caller_state_and_host_services_are_untouched(self):
        machine = HPN._ProbeMachine(a=0o123456, m14=0o500,
                                    words={0o500: 0o777})
        caller = PATH.HardwareIoPath(machine)
        before = caller.report()
        before_reads = machine.memory.reads[:]
        before_writes = machine.memory.writes[:]
        calls = []

        def forbidden(*args, **kwargs):
            calls.append((args, kwargs))
            raise AssertionError("caller-owned path was invoked")

        with mock.patch.object(caller, "__call__", forbidden), \
                mock.patch.object(machine.memory, "read_math", forbidden), \
                mock.patch.object(machine.memory, "write_math", forbidden):
            net = HPN.HardwareIoPathNetlist()
            net.compare_directed()
            net.compare_boundaries()
            net.compare_pseudorandom(samples=8)
            net.compare_profile_contract()

        self.assertEqual(calls, [])
        self.assertEqual(caller.report(), before)
        self.assertEqual(machine.memory.reads, before_reads)
        self.assertEqual(machine.memory.writes, before_writes)
        self.assertEqual(net.report()["guest_handler"], "not executed")
        self.assertIn("HardwareIoPath", net.report()["state_owner"])


class ReportTests(unittest.TestCase):
    def test_report_schema_shape_and_no_verified_claim(self):
        net = HPN.HardwareIoPathNetlist()
        net.compare_call("*70", a=HPN.e70_control(24))
        report = net.report()
        for key in ("schema", "block", "compared", "mismatches", "resources",
                    "assumptions", "unmodelled", "timing_status", "verified"):
            with self.subTest(key=key):
                self.assertIn(key, report)
        self.assertEqual(report["schema"], "besm6-hardware-io-path-netlist-v1")
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIs(report["verified"], False)
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["resources"], HPN.resources(HPN.build_circuit()))
        json.dumps(report)

    def test_verify_is_deterministic_and_export_is_create_only(self):
        first, second = HPN.HardwareIoPathNetlist(), HPN.HardwareIoPathNetlist()
        one, two = first.verify(), second.verify()
        self.assertEqual(one, two)
        self.assertEqual(one["mismatches"], [])
        self.assertEqual(first.report(), second.report())
        root = APPROVED_TEMP if APPROVED_TEMP.is_dir() else None
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            path_one, path_two = Path(tmp) / "a.json", Path(tmp) / "b.json"
            self.assertEqual(first.export(path_one), path_one)
            self.assertEqual(second.export(path_two), path_two)
            self.assertEqual(path_one.read_bytes(), path_two.read_bytes())
            text = path_one.read_text(encoding="utf-8")
            self.assertIn('"schema": "besm6-hardware-io-path-netlist-v1"', text)
            self.assertIn('"timing_status": "unknown"', text)
            with self.assertRaises(FileExistsError):
                first.export(path_one)


if __name__ == "__main__":
    unittest.main()
