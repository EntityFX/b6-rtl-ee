"""Targeted tests for the extracode dispatch table NAND reference graph."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import extracode_dispatch as OWNER  # noqa: E402
import extracode_dispatch_netlist as EDN  # noqa: E402
import hardware_io_path as PATH  # noqa: E402
import hardware_io_profile as PROFILE  # noqa: E402
import uvu_block as UVU  # noqa: E402
from netlist import Circuit, Logic, bus_value  # noqa: E402
from supervisor_block import extracode_vector  # noqa: E402

APPROVED_TEMP = Path(
    os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")),
    "Temp", "opencode",
)

EXPLICIT_REFUSED = (
    "*50", "*51", "*52", "*53", "*54", "*55", "*56", "*57", "*60", "*61",
    "*62", "*63", "*64", "*65", "*66", "*67", "*71", "*72", "*73", "*75",
    "*76",
)
TABLE_NAMES = (
    "*50", "*51", "*52", "*53", "*54", "*55", "*56", "*57", "*60", "*61",
    "*62", "*63", "*64", "*65", "*66", "*67", "*70", "*71", "*72", "*73",
    "*74", "*75", "*76",
)
FORBIDDEN_RESOURCE_KEYS = (
    "ns", "MHz", "frequency", "gate_equivalent", "GE", "pinout",
)


class FakeMemory:
    def __init__(self, words=None):
        self.words = dict(words or {})

    def read_math(self, address):
        return self.words.get(address & EDN.MASK15, 0)

    def write_math(self, address, value):
        raise AssertionError("the reference graph must never write machine memory")


class FakeMachine:
    """Only ABI fields; no host service and no guest handler."""

    def __init__(self, a=0, m14=0, words=None):
        self.a = type("Accumulator", (), {"value": a})()
        self.address = type("Address", (), {"get_m": lambda self, index: m14})()
        self.memory = FakeMemory(words)
        self.halted = False
        self.extracode = None

    def read(self, address):
        raise AssertionError("the operand-zero lookup must not read control words")

    def snapshot(self):
        return (self.a.value, self.address.get_m(14),
                dict(self.memory.words), self.halted)


class CircuitShapeTests(unittest.TestCase):
    def test_build_circuit_is_fresh_and_acyclic_nand(self):
        first, second = EDN.build_circuit(), EDN.build_circuit()
        self.assertIsNot(first, second)
        self.assertIsNot(first.inputs["op0"], second.inputs["op0"])
        self.assertEqual(first.resources(), second.resources())
        self.assertEqual(len(first.inputs), 142)
        self.assertGreater(len(first.gates), 0)
        outputs = [gate.y.index for gate in first.gates]
        self.assertEqual(len(outputs), len(set(outputs)))
        for gate in first.gates:
            self.assertLess(gate.a.index, gate.y.index)
            self.assertLess(gate.b.index, gate.y.index)
        exported = first.export()
        self.assertEqual(exported["schema"], "besm6-nand-netlist-v1")
        self.assertTrue(all(gate["type"] == "NAND2" for gate in exported["gates"]))
        self.assertFalse(exported["physical_pinout_verified"])

    def test_resources_match_a_fresh_circuit_without_electrical_claims(self):
        circuit = EDN.build_circuit()
        raw = circuit.resources()
        resources = EDN.resources(circuit)
        self.assertEqual(resources, EDN.resources(EDN.build_circuit()))
        self.assertEqual(resources["nand_gates"], raw["nand_gates"])
        self.assertEqual(resources["nand_gates"], len(circuit.gates))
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
        for forbidden in FORBIDDEN_RESOURCE_KEYS:
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, resources)

    def test_no_second_state_owner_or_caller_reference(self):
        net = EDN.ExtracodeDispatchNetlist()
        self.assertEqual(set(vars(net)), {
            "circuit", "contract", "_compared", "_mismatches", "_cases",
            "_outcomes", "_memory_reads",
        })
        self.assertIsInstance(net.circuit, Circuit)
        for name in ("dispatch", "dispatcher", "machine", "callbacks"):
            with self.subTest(name=name):
                self.assertFalse(hasattr(net, name))


class ClassificationTests(unittest.TestCase):
    def test_name_sets_and_contract_follow_canonical_sources(self):
        self.assertEqual(EDN.TABLE_NAMES, TABLE_NAMES)
        # Netlist is a 6-bit opcode graph; long extracodes (*200/*210) remain in DISPATCH_TABLE but outside this graph.
        six_bit = tuple(n for n in OWNER.DISPATCH_TABLE if OWNER.DISPATCH_TABLE[n].opcode < (1 << EDN.OP_BITS))
        self.assertEqual(six_bit, TABLE_NAMES)
        self.assertEqual(EDN.HARDWARE_SUPPORTED_NAMES, ("*70", "*74"))
        self.assertEqual(EDN.EXPLICIT_UNSUPPORTED_NAMES, EXPLICIT_REFUSED)
        self.assertEqual(EDN.HARDWARE_SUPPORTED_NAMES,
                         tuple(sorted(set(PATH.SUPPORTED) & set(PROFILE.SUPPORTED),
                                      key=EDN.opcode)))
        contract = EDN.ExtracodeDispatchNetlist().contract
        self.assertEqual(contract["vectors_explicit"], [
            extracode_vector(EDN.opcode(name)) for name in TABLE_NAMES])
        self.assertEqual(contract["path_timing_status"], "unknown")
        self.assertEqual(contract["profile_timing_status"], "unknown")
        self.assertEqual(contract["supported"], ["*70", "*74"])
        self.assertEqual(contract["explicit_refused"], list(EXPLICIT_REFUSED))

    def test_canonical_names_and_strict_opcode_boundaries(self):
        for name in (*TABLE_NAMES, "*71", "*73", "*77"):
            with self.subTest(name=name):
                self.assertEqual(EDN.canonical_name(name), name)
                self.assertEqual(EDN.canonical_name(name[1:]), name)
                self.assertEqual(EDN.canonical_name(EDN.opcode(name)), name)
        for bad in (64, -1, "*100", "not-octal", "", True):
            with self.subTest(bad=bad), self.assertRaises((ValueError, TypeError)):
                EDN.opcode(bad)
        with self.assertRaises(ValueError):
            EDN.make_inputs(eff=1 << EDN.EFF_BITS)
        with self.assertRaises(ValueError):
            EDN.make_inputs(vector=1 << EDN.VECTOR_BITS)
        with self.assertRaises(ValueError):
            EDN.make_inputs(a=-1)
        with self.assertRaises(ValueError):
            EDN.make_inputs(callback_registered=2)
        with self.assertRaises(EDN.UnsupportedNetlistRequest):
            EDN.make_inputs(levels={"unknown_pin": "X"})
        with self.assertRaises(TypeError):
            EDN.probe(circuit=object())

    def test_table_kinds_rights_and_classification_outputs(self):
        net = EDN.ExtracodeDispatchNetlist()
        for name in TABLE_NAMES:
            with self.subTest(name=name):
                entry = OWNER.DISPATCH_TABLE[name]
                observed = net.probe(name=name)
                self.assertEqual(observed["name_known"], 1)
                self.assertEqual(observed["name_unknown"], 0)
                self.assertEqual(observed["kind_hardware"],
                                 int(entry.kind == OWNER.HARDWARE))
                self.assertEqual(observed["kind_hosted"],
                                 int(entry.kind == OWNER.HOSTED))
                self.assertEqual(observed["kind_halt"],
                                 int(entry.kind == OWNER.HALT))
                self.assertEqual(observed["kind_unsupported"],
                                 int(entry.kind == OWNER.UNSUPPORTED))
                right = int(entry.kind in (OWNER.HARDWARE, OWNER.HOSTED))
                self.assertEqual(observed["registration_right"], right)
                self.assertEqual(observed["registration_denied"], 1 - right)
                supported = int(name in EDN.HARDWARE_SUPPORTED_NAMES)
                self.assertEqual(observed["class_supported"], supported)
                self.assertEqual(observed["class_refused"], 1 - supported)
                self.assertEqual(observed["table_only"], 1 - supported)
                self.assertEqual(observed["vector_match"], 1)
                self.assertEqual(observed["vector_refusal"], 0)

    def test_explicit_refusals_and_unknown_codes_are_not_silent(self):
        net = EDN.ExtracodeDispatchNetlist()
        for name in EXPLICIT_REFUSED:
            with self.subTest(name=name):
                record = net.compare(name, eff=0, a=0)
                observed = record["fields"]
                self.assertEqual(observed["class_refused"]["observed"], 1)
                self.assertEqual(observed["class_supported"]["observed"], 0)
                self.assertEqual(record["outcome"],
                                 "refused" if name in TABLE_NAMES else "unknown")
                self.assertEqual(record["canonical"]["error"],
                                 "UnsupportedExtracode" if name in TABLE_NAMES
                                 else "UnknownExtracode")
                self.assertEqual(observed["route_refused"]["observed"],
                                 int(name in TABLE_NAMES))
                self.assertEqual(observed["route_unknown"]["observed"],
                                 int(name not in TABLE_NAMES))
        for name in ("*00", "*01", "*77"):
            with self.subTest(unknown=name):
                record = net.compare(name)
                self.assertEqual(record["outcome"], "unknown")
                self.assertEqual(record["canonical"]["error"], "UnknownExtracode")
        self.assertEqual(net.report()["mismatches"], [])

    def test_registration_rights_and_explicit_violations(self):
        net = EDN.ExtracodeDispatchNetlist()
        halted = net.compare("*74", callback_registered=1)
        self.assertEqual(halted["outcome"], "halt")
        self.assertEqual(halted["fields"]["rights_violation"]["observed"], 1)
        self.assertEqual(halted["canonical"]["registration_error"],
                         "CallbackRegistrationError")
        self.assertEqual(halted["canonical"]["status"], "halt")

        unknown = net.compare("*77", callback_registered=1)
        self.assertEqual(unknown["outcome"], "unknown")
        self.assertEqual(unknown["fields"]["rights_violation"]["observed"], 1)
        self.assertEqual(unknown["canonical"]["registration_error"],
                         "UnknownExtracode")

        hosted = net.compare("*50", eff=0, a=1, callback_registered=1)
        self.assertEqual(hosted["outcome"], "callback")
        self.assertEqual(hosted["fields"]["registration_right"]["observed"], 1)
        self.assertEqual(hosted["fields"]["class_refused"]["observed"], 1)
        self.assertEqual(hosted["canonical"]["status"], "completed")
        self.assertEqual(net.report()["mismatches"], [])

    def test_callback_completion_matches_canonical_owner(self):
        seen = []
        real_callback = EDN._inert_callback

        def counted(entry, arguments, machine):
            seen.append(entry.name)
            return real_callback(entry, arguments, machine)

        net = EDN.ExtracodeDispatchNetlist()
        with mock.patch.object(EDN, "_inert_callback", counted):
            for name in ("*70", "*50", "*72", "*75"):
                with self.subTest(name=name):
                    record = net.compare(name, eff=0, a=EDN.e70_control(24),
                                         callback_registered=1)
                    self.assertEqual(record["outcome"], "callback")
                    self.assertEqual(record["canonical"]["status"], "completed")
                    self.assertTrue(record["canonical"]["callback"].endswith(
                        "counted"))
        self.assertEqual(seen, ["*70", "*50", "*72", "*75"])
        self.assertEqual(net.report()["mismatches"], [])

    def test_halt_is_a_canonical_result_without_a_callback(self):
        net = EDN.ExtracodeDispatchNetlist()
        record = net.compare("*74", eff=0, a=0)
        self.assertEqual(record["outcome"], "halt")
        self.assertEqual(record["canonical"]["status"], "halt")
        self.assertEqual(record["canonical"]["callback"], None)
        self.assertEqual(record["fields"]["callback_registered"]["observed"], 0)
        self.assertEqual(record["fields"]["route_halt"]["observed"], 1)
        self.assertEqual(net.report()["mismatches"], [])


class BoundaryTests(unittest.TestCase):
    def test_e70_unit_boundaries_and_mapped_disk_rejection(self):
        net = EDN.ExtracodeDispatchNetlist()
        expected = {
            0: "drum", 1: "drum", 2: "unsupported", 17: "unsupported",
            23: "unsupported", 24: "disk", 25: "disk", 39: "disk",
            40: "unsupported", 55: "unsupported", 63: "unsupported",
        }
        for unit, kind in expected.items():
            with self.subTest(unit=unit):
                control = EDN.e70_control(unit)
                record = net.compare("*70", eff=0, a=control)
                fields = record["fields"]
                transfer = UVU.decode_e70(control)
                self.assertEqual(fields["unit_ok"]["observed"],
                                 int(kind != "unsupported"))
                self.assertEqual(fields["unit_refusal"]["observed"],
                                 int(kind == "unsupported"))
                self.assertEqual(fields["mapped_disk"]["observed"], 0)
                self.assertEqual(fields["mapped_disk"]["observed"],
                                 int(transfer.mapped_disk))
                self.assertEqual(fields["class_supported"]["observed"], 1)
                self.assertEqual(record["outcome"], "refused")
        for unit in (17, 24):
            with self.subTest(phys_io_unit=unit):
                control = EDN.e70_control(unit, phys_io=True)
                record = net.compare("*70", eff=0, a=control)
                fields = record["fields"]
                self.assertEqual(fields["mapped_disk"]["observed"], 1)
                self.assertEqual(fields["unit_refusal"]["observed"], 1)
                self.assertEqual(fields["mapped_disk"]["observed"],
                                 int(UVU.decode_e70(control).mapped_disk))
        self.assertEqual(net.report()["mismatches"], [])

    def test_vector_boundaries_are_explicit_for_every_table_row(self):
        net = EDN.ExtracodeDispatchNetlist()
        for name in TABLE_NAMES:
            with self.subTest(name=name):
                record = net.compare(name)
                self.assertEqual(record["fields"]["vector_match"]["observed"], 1)
                self.assertEqual(record["fields"]["vector_refusal"]["observed"], 0)
                self.assertEqual(record["canonical"]["vector"],
                                 extracode_vector(EDN.opcode(name)))
        for vector in (0x000, 0x140, 0x17F, EDN.VECTOR_LIMIT):
            for name in ("*70", "*74", "*50"):
                with self.subTest(name=name, vector=vector):
                    record = net.compare(name, vector=vector,
                                         a=EDN.e70_control(24))
                    self.assertEqual(record["fields"]["vector_match"]["observed"], 0)
                    self.assertEqual(record["fields"]["vector_refusal"]["observed"], 1)
                    self.assertEqual(record["canonical"]["vector"],
                                     OWNER.DISPATCH_TABLE[name].vector)
        self.assertEqual(net.report()["mismatches"], [])

    def test_control_word_abi_and_m14_divergence_are_recorded(self):
        net = EDN.ExtracodeDispatchNetlist()
        control = EDN.e70_control(24)
        machine = FakeMachine(a=0o123456, m14=0o500, words={0o500: control, 0: 0o777777})
        before = machine.snapshot()
        record = net.compare("*70", machine=machine)
        self.assertEqual(machine.snapshot(), before)
        self.assertEqual(record["fields"]["control"]["observed"], control)
        self.assertEqual(record["fields"]["control_from_mem"]["observed"], 1)
        self.assertEqual(record["fields"]["control_from_a"]["observed"], 0)

        from_a = FakeMachine(a=control, m14=0, words={0: 0o777777})
        record = net.compare("*70", machine=from_a)
        self.assertEqual(record["fields"]["control"]["observed"], control)
        self.assertEqual(record["fields"]["control_from_a"]["observed"], 1)
        self.assertEqual(net.report()["memory_reads"], [
            {"address": 0o500, "callback": "machine.memory.read_math"}])

        divergent = EDN.ExtracodeDispatchNetlist()
        machine = FakeMachine(a=control, m14=0o123,
                              words={0o500: control})
        record = divergent.compare("*70", eff=0o500, machine=machine)
        self.assertEqual(record["fields"]["m14_match"]["observed"], 0)
        self.assertTrue(any(item["kind"] == "m14_abi" and item["field"] == "m14"
                            and item["expected"] == 0o500 and item["observed"] == 0o123
                            for item in divergent.mismatches))

    def test_x_and_z_are_never_converted_to_zero(self):
        circuit = EDN.build_circuit()
        inputs = EDN.inputs_for("*70", eff=0, a=EDN.e70_control(24))
        inputs["op5"] = Logic.X
        inputs["callback_registered"] = 1
        raw = circuit.evaluate(inputs)
        self.assertIs(raw["route_unknown"], Logic.X)
        self.assertIs(raw["route_callback"], Logic.X)
        # op2 is zero for *70 but one for *74, so halt is a definite zero
        # even while the MSB is unknown; no unknown level is coerced to 0.
        self.assertIs(raw["route_halt"], Logic.ZERO)
        with self.assertRaises(ValueError):
            EDN.read_decision(raw)

        inputs = EDN.inputs_for("*70", eff=0, a=EDN.e70_control(24))
        inputs["eff0"] = Logic.X
        raw = circuit.evaluate(inputs)
        self.assertIs(raw["control_from_a"], Logic.X)
        self.assertIs(raw["control_from_mem"], Logic.X)

        inputs = EDN.inputs_for("*70", vector=0x178, a=EDN.e70_control(24))
        inputs["vector0"] = "Z"
        raw = circuit.evaluate(inputs)
        self.assertEqual(raw["vector_match"], Logic.X)
        self.assertEqual(raw["vector_refusal"], Logic.X)

        inputs = EDN.inputs_for("*74", a=EDN.e70_control(24))
        inputs["callback_registered"] = Logic.Z
        raw = circuit.evaluate(inputs)
        self.assertEqual(raw["rights_violation"], Logic.X)

        inputs = EDN.inputs_for("*70", a=EDN.e70_control(24))
        inputs["callback_registered"] = Logic.Z
        raw = circuit.evaluate(inputs)
        self.assertEqual(raw["route_callback"], Logic.X)

        inputs = EDN.inputs_for("*70", eff=0o500,
                                memory_word=EDN.e70_control(24))
        inputs["mem17"] = "X"
        raw = circuit.evaluate(inputs)
        with self.assertRaises(ValueError):
            bus_value(raw, "control", EDN.CTRL_BITS)

    def test_invalid_observations_are_refused_not_skipped(self):
        net = EDN.ExtracodeDispatchNetlist()
        with self.assertRaises(EDN.UnsupportedNetlistRequest):
            net.compare("*70", levels={"eff0": "X"})
        with self.assertRaises(TypeError):
            net.compare(object())
        with self.assertRaises(ValueError):
            EDN.make_inputs(a=1 << EDN.CTRL_BITS)
        with self.assertRaises(ValueError):
            EDN.make_inputs(memory_word=1 << EDN.CTRL_BITS)
        with self.assertRaises(EDN.UnsupportedNetlistRequest):
            EDN.make_inputs(levels={"op0": "X", "bogus": "X"})


class CrossCheckTests(unittest.TestCase):
    def test_directed_boundary_and_pseudorandom_sweeps_match(self):
        net = EDN.ExtracodeDispatchNetlist()
        report = net.verify()
        self.assertEqual(report["mismatches"], [])
        self.assertGreater(report["cases"], 200)
        self.assertGreater(report["compared"], 10000)
        for route in ("halt", "callback", "refused", "unknown"):
            with self.subTest(route=route):
                self.assertGreater(report["outcomes"][route], 0)

    def test_sweeps_are_deterministic_and_reset_is_observation_only(self):
        first, second = EDN.ExtracodeDispatchNetlist(), EDN.ExtracodeDispatchNetlist()
        first_report, second_report = first.verify(), second.verify()
        self.assertEqual(first_report, second_report)
        gates = len(first.circuit.gates)
        self.assertGreater(first_report["compared"], 0)
        self.assertIs(first.reset(), first)
        report = first.report()
        self.assertEqual(report["compared"], 0)
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["cases"], 0)
        self.assertEqual(len(first.circuit.gates), gates)

    def test_divergent_canonical_support_is_a_recorded_mismatch(self):
        net = EDN.ExtracodeDispatchNetlist()
        with mock.patch.dict(PATH.SUPPORTED, {"*64": "synthetic supported"}), \
                mock.patch.dict(PROFILE.SUPPORTED, {"*64": "synthetic supported"}):
            record = net.compare("*64", eff=0, a=0)
        self.assertEqual(record["outcome"], "refused")
        self.assertEqual(record["fields"]["class_supported"]["observed"], 0)
        self.assertEqual(record["fields"]["class_supported"]["expected"], 1)
        self.assertTrue(any(item["kind"] == "dispatch"
                            and item["field"] == "class_supported"
                            and item["expected"] == 1 and item["observed"] == 0
                            for item in net.mismatches))
        self.assertTrue(any(item["kind"] == "dispatch"
                            and item["field"] == "table_only"
                            and item["expected"] == 0 and item["observed"] == 1
                            for item in net.mismatches))
        report = net.report()
        self.assertEqual(report["compared"], len(EDN.COMPARE_FIELDS))
        self.assertEqual(len(report["mismatches"]), 2)

    def test_canonical_dispatcher_is_consulted_and_no_host_file_is_opened(self):
        created = []
        real = OWNER.ExtracodeDispatch

        def factory(*args, **kwargs):
            dispatcher = real(*args, **kwargs)
            created.append(dispatcher)
            return dispatcher

        net = EDN.ExtracodeDispatchNetlist()
        with mock.patch.object(EDN.OWNER, "ExtracodeDispatch", side_effect=factory):
            with mock.patch("builtins.open",
                            side_effect=AssertionError("host file was opened")):
                record = net.compare("*70", eff=0, a=EDN.e70_control(24))
        self.assertEqual(record["outcome"], "refused")
        self.assertEqual(len(created), 2)
        self.assertFalse(hasattr(net, "dispatcher"))
        for forbidden in ("BlockIo", "DubnaIO", "HardwareIoPath",
                          "HardwareIoProfile"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, vars(EDN))

    def test_report_has_observe_schema_and_exact_fresh_resources(self):
        net = EDN.ExtracodeDispatchNetlist()
        net.compare("*70", eff=0, a=EDN.e70_control(24))
        net.compare("*74")
        report = net.report()
        for key in ("schema", "block", "compared", "mismatches", "resources",
                    "assumptions", "unmodelled", "timing_status", "verified"):
            with self.subTest(key=key):
                self.assertIn(key, report)
        self.assertEqual(report["schema"], "besm6-extracode-dispatch-netlist-v1")
        self.assertEqual(report["block"], EDN.BLOCK)
        self.assertEqual(report["compared"], 2 * len(EDN.COMPARE_FIELDS))
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIs(report["verified"], False)
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertEqual(report["state_owner"], "canonical ExtracodeDispatch")
        json.dumps(report)

        raw = EDN.build_circuit().resources()
        resources = report["resources"]
        self.assertEqual(resources["nand_gates"], raw["nand_gates"])
        self.assertEqual(resources["packages"], resources["quad_nand_packages"])
        self.assertEqual(resources["depth"], raw["max_logic_depth"])
        self.assertEqual(resources["unused_nand_sections"],
                         resources["packages"] * 4 - resources["nand_gates"])

    def test_export_is_deterministic_and_create_only(self):
        first, second = EDN.ExtracodeDispatchNetlist(), EDN.ExtracodeDispatchNetlist()
        for net in (first, second):
            net.compare("*70", eff=0, a=EDN.e70_control(24))
            net.compare("*74")
        with tempfile.TemporaryDirectory(dir=APPROVED_TEMP) as folder:
            path = Path(folder) / "dispatch.json"
            self.assertEqual(first.export(path), path)
            document = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(document["schema"], EDN.SCHEMA)
            self.assertEqual(document["report"]["schema"], EDN.SCHEMA)
            self.assertEqual(document["netlist"]["schema"], "besm6-nand-netlist-v1")
            self.assertEqual(document["report"]["mismatches"], [])
            with self.assertRaises(FileExistsError):
                first.export(path)
            other = Path(folder) / "other.json"
            second.export(other)
            self.assertEqual(path.read_text(encoding="utf-8"),
                             other.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
