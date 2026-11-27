"""Targeted tests for the E70 mass-storage observe/reference NAND graph."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import mass_storage as OWNER  # noqa: E402
import mass_storage_netlist as MSN  # noqa: E402
import uvu_block as UVU  # noqa: E402
from netlist import Circuit, Logic, bus_value  # noqa: E402

APPROVED_TEMP = Path("C:/Users/sysadm/AppData/Local/Temp/opencode")
FORBIDDEN_RESOURCE_KEYS = (
    "ns", "MHz", "frequency", "gate_equivalent", "GE", "pinout",
    "tpd", "setup", "hold",
)


def fields(record, key):
    return record["fields"][key]["expected"], record["fields"][key]["observed"]


class CircuitShapeTests(unittest.TestCase):
    def test_fresh_circuit_is_real_acyclic_nand(self):
        first, second = MSN.build_circuit(), MSN.build_circuit()
        self.assertIsNot(first, second)
        self.assertIsNot(first.inputs["op0"], second.inputs["op0"])
        self.assertEqual(first.resources(), second.resources())
        self.assertEqual(len(first.inputs), 65)
        self.assertGreater(len(first.gates), 0)
        wires = [gate.y.index for gate in first.gates]
        self.assertEqual(len(wires), len(set(wires)))
        for gate in first.gates:
            self.assertLess(gate.a.index, gate.y.index)
            self.assertLess(gate.b.index, gate.y.index)
        exported = first.export()
        self.assertEqual(exported["schema"], "besm6-nand-netlist-v1")
        self.assertTrue(all(gate["type"] == "NAND2"
                            for gate in exported["gates"]))
        self.assertFalse(exported["physical_pinout_verified"])

    def test_resources_are_fresh_and_have_required_aliases(self):
        circuit = MSN.build_circuit()
        raw = circuit.resources()
        resources = MSN.resources()
        self.assertEqual(resources, MSN.resources(MSN.build_circuit()))
        self.assertEqual(resources, MSN.resources(circuit))
        self.assertEqual(resources["nand_gates"], raw["nand_gates"])
        self.assertEqual(resources["nand_gates"], len(circuit.gates))
        self.assertEqual(resources["packages"], (raw["nand_gates"] + 3) // 4)
        self.assertEqual(resources["quad_nand_packages"], raw["quad_nand_packages"])
        self.assertEqual(resources["packages"], resources["quad_nand_packages"])
        self.assertEqual(resources["unused_nand_sections"],
                         resources["packages"] * 4 - resources["nand_gates"])
        self.assertEqual(resources["depth"], raw["max_logic_depth"])
        self.assertEqual(resources["max_logic_depth"], raw["max_logic_depth"])
        self.assertEqual(resources["max_internal_input_loads"],
                         raw["max_internal_input_loads"])
        self.assertEqual(resources["part"], "K155LA3")
        self.assertEqual(resources["sections_per_package"], 4)
        for key in FORBIDDEN_RESOURCE_KEYS:
            with self.subTest(key=key):
                self.assertNotIn(key, resources)
        self.assertEqual(MSN.MassStorageNetlist().resources(), resources)
        self.assertEqual(MSN.report()["resources"], resources)
        owned = MSN.resources()
        owned["nand_gates"] = -1
        self.assertNotEqual(MSN.resources()["nand_gates"], -1)

    def test_no_host_executor_import_or_second_state_owner(self):
        for name in ("BlockIo", "DubnaIO", "block_io", "dubna", "guest_handler",
                     "execute_guest", "socket", "subprocess", "os"):
            with self.subTest(name=name):
                self.assertNotIn(name, vars(MSN))
        net = MSN.MassStorageNetlist()
        self.assertEqual(set(vars(net)), {
            "circuit", "_contract", "_compared", "_mismatches", "_cases",
            "_outcomes",
        })
        self.assertIsInstance(net.circuit, Circuit)
        for name in ("storage", "adapter", "engine", "memory", "images",
                     "handler", "machine", "executor"):
            with self.subTest(name=name):
                self.assertFalse(hasattr(net, name))
        self.assertIn("none", MSN.HOST_SERVICES)
        self.assertIn("canonical MassStorage", MSN.STATE_OWNER)
        self.assertTrue(any("real seek" in item for item in MSN.UNMODELLED))
        self.assertTrue(any("ECC" in item for item in MSN.UNMODELLED))
        self.assertIn("not executed", MSN.MassStorageNetlist().report()["guest_handler"])


class ObservationTests(unittest.TestCase):
    def test_boundaries_channel_decode_and_explicit_refusals(self):
        net = MSN.MassStorageNetlist()
        expected = {
            23: "unit", 24: "none", 39: "none", 40: "unit", 55: "unit",
            63: "unit",
        }
        for unit, refusal in expected.items():
            with self.subTest(unit=unit):
                decision = net.probe(op="disk",
                                     control=MSN.e70_control(unit, page=1))
                self.assertEqual(decision["unit"], unit)
                self.assertEqual(decision["refusal"], refusal)
                self.assertEqual(decision["unit_refusal"], int(refusal == "unit"))
        for unit, controller in ((0, 0), (1, 1), (2, None)):
            with self.subTest(drum_unit=unit):
                decision = net.probe(op="drum",
                                     control=MSN.e70_control(unit, page=1))
                self.assertEqual(decision["controller"],
                                 0 if controller is None else controller)
                self.assertEqual(decision["refusal"],
                                 "none" if controller is not None else "unit")
        for unit, channel in ((0, 0), (15, 1), (16, None)):
            with self.subTest(header_unit=unit):
                decision = net.probe(op="header", unit=unit,
                                     control=MSN.e70_control(0, zone=1))
                self.assertEqual(decision["channel"],
                                 0 if channel is None else channel)
                self.assertEqual(decision["refusal"],
                                 "none" if channel is not None else "unit")
        for kwargs, refusal in (
            (dict(op="disk", control=MSN.e70_control(24, phys_io=True)), "mapped"),
            (dict(op="disk", control=MSN.e70_control(24) | (1 << 40)), "seek"),
            (dict(op="disk", control=MSN.e70_control(24, zone=0x400)), "zone"),
            (dict(op="disk", control=MSN.e70_control(24, is_read=False),
                  read_only=1), "readonly"),
            (dict(op="disk", control=MSN.e70_control(24), media_ok=0), "missing"),
            (dict(op="header", unit=0, control=MSN.e70_control(0),
                  header_match=0), "header"),
            (dict(op="disk", control=MSN.e70_control(24), bound=0), "unbound"),
            (dict(op="tape_attach"), "tape"),
            (dict(op=12), "unknown"),
        ):
            with self.subTest(refusal=refusal):
                decision = net.probe(**kwargs)
                self.assertEqual(decision["refusal"], refusal)
                self.assertEqual(decision["accepted"], 0)
                self.assertEqual(decision["outcome"], refusal)

    def test_word_contract_and_source_backed_ready_masks(self):
        net = MSN.MassStorageNetlist()
        control = MSN.e70_control(24, zone=5, is_read=False, page=3)
        transfer = UVU.decode_e70(control)
        self.assertEqual((transfer.unit, transfer.tract, transfer.is_read,
                          transfer.mem_page), (24, 5, False, 3))
        cases = (
            (dict(op="disk", control=MSN.e70_control(24, zone=1)),
             (8, 1024, 1032, 1032, UVU.CHANNEL3_FREE)),
            (dict(op="disk", control=MSN.e70_control(32, zone=1)),
             (8, 1024, 1032, 1032, UVU.CHANNEL4_FREE)),
            (dict(op="disk", control=MSN.e70_control(24, zone=1),
                  service_only=1), (8, 0, 8, 8, UVU.CHANNEL3_FREE)),
            (dict(op="drum", control=MSN.e70_control(0, zone=1, page=1)),
             (8, 1024, 1032, 1032, UVU.DRUM1_FREE)),
            (dict(op="drum", control=MSN.e70_control(1, zone=1, page=1)),
             (8, 1024, 1032, 1032, UVU.DRUM2_FREE)),
            (dict(op="drum", control=MSN.e70_control(0, zone=4,
                                                    sect_io=True, sector=1)),
             (2, 256, 258, 258, UVU.DRUM1_FREE)),
            (dict(op="header", unit=0, control=MSN.e70_control(0, zone=1)),
             (4, 0, 4, 4, UVU.CHANNEL3_FREE)),
            (dict(op="header", unit=8, control=MSN.e70_control(0, zone=1)),
             (4, 0, 4, 4, UVU.CHANNEL4_FREE)),
        )
        for kwargs, expected in cases:
            with self.subTest(kwargs=kwargs):
                decision = net.probe(**kwargs)
                actual = (decision["service_words"], decision["data_words"],
                          decision["words_planned"], decision["words"],
                          decision["ready_bit"])
                self.assertEqual(actual, expected)

    def test_x_and_z_inputs_are_never_coerced_to_zero(self):
        circuit = MSN.build_circuit()
        inputs = MSN.make_inputs(op="disk", control=MSN.e70_control(24))
        inputs["op0"] = "X"
        raw = circuit.evaluate(inputs)
        self.assertIs(raw["op_disk"], Logic.X)
        self.assertIs(raw["op_known"], Logic.X)
        with self.assertRaises(ValueError):
            MSN.read_decision(raw)

        inputs = MSN.make_inputs(op="header", unit=0,
                                 control=MSN.e70_control(0, zone=1))
        inputs["unit_sel0"] = Logic.Z
        raw = circuit.evaluate(inputs)
        self.assertIs(raw["unit0"], Logic.X)
        with self.assertRaises(ValueError):
            bus_value(raw, "unit", MSN.UNIT_BITS)

        inputs = MSN.make_inputs(op="disk", control=MSN.e70_control(24),
                                 levels={"ctrl12": "X"})
        raw = circuit.evaluate(inputs)
        self.assertIs(raw["unit0"], Logic.X)

        inputs = MSN.make_inputs(op="disk", control=MSN.e70_control(24),
                                 levels={"media_ok": Logic.X})
        raw = circuit.evaluate(inputs)
        self.assertIs(raw["missing_refusal"], Logic.X)
        with self.assertRaises(ValueError):
            MSN.read_decision(raw)

    def test_invalid_observations_are_refused_not_skipped(self):
        for kwargs in (
            dict(unit=-1), dict(unit=64), dict(control=1 << MSN.CTRL_BITS),
            dict(service_only=2), dict(media_ok=2), dict(read_only=2),
            dict(bound=2), dict(header_match=2), dict(auto_run=2), dict(half=2),
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises((TypeError, ValueError)):
                MSN.make_inputs(**kwargs)
        for operation in ("bogus", "*77", object()):
            with self.subTest(operation=operation), self.assertRaises(
                    (TypeError, MSN.UnsupportedNetlistRequest)):
                MSN.op_code(operation)
        self.assertEqual(MSN.op_name(12), "unknown-12")
        with self.assertRaises(MSN.UnsupportedNetlistRequest):
            MSN.make_inputs(levels={"bogus_pin": "X"})
        with self.assertRaises(TypeError):
            MSN.probe(circuit=object())
        with self.assertRaises(MSN.UnsupportedNetlistRequest):
            MSN.MassStorageNetlist().compare_call(
                op="disk", control=MSN.e70_control(24),
                levels={"media_ok": "X"})


class CanonicalCrossCheckTests(unittest.TestCase):
    maxDiff = None

    def test_directed_calls_match_private_canonical_owner(self):
        original_header = OWNER.track_header_words
        net = MSN.MassStorageNetlist()
        records = {record["case"]: record for record in net.compare_directed()}
        self.assertEqual(net.report()["mismatches"], [])
        self.assertTrue(all(record["matched"] for record in records.values()))
        self.assertIs(OWNER.track_header_words, original_header)
        disk = records["disk-read"]
        self.assertEqual(fields(disk, "route"), ("disk", "disk"))
        self.assertEqual(fields(disk, "service_words"), (8, 8))
        self.assertEqual(fields(disk, "data_words"), (1024, 1024))
        self.assertEqual(fields(disk, "words"), (1032, 1032))
        self.assertEqual(fields(disk, "ready_bit"),
                         (UVU.CHANNEL3_FREE, UVU.CHANNEL3_FREE))
        self.assertEqual(fields(records["drum-sector-read"], "words"), (258, 258))
        header = records["header-channel4"]
        self.assertEqual(fields(header, "service_words"), (4, 4))
        self.assertEqual(fields(header, "data_words"), (0, 0))
        self.assertEqual(fields(header, "ready_bit"),
                         (UVU.CHANNEL4_FREE, UVU.CHANNEL4_FREE))
        readonly = records["disk-readonly-write"]
        self.assertEqual(fields(readonly, "readonly_reject"), (1, 1))
        self.assertEqual(fields(readonly, "refusal"), ("readonly", "readonly"))
        self.assertEqual(readonly["canonical"]["error"], "ReadOnlyImage")
        mismatch = records["header-mismatch"]
        self.assertEqual(fields(mismatch, "header_refusal"), (1, 1))
        self.assertEqual(mismatch["canonical"]["error"], "HeaderError")
        self.assertEqual(fields(records["disk-mapped"], "mapped_disk"), (1, 1))
        self.assertEqual(fields(records["attach_tape"], "tape_refusal"), (1, 1))
        self.assertEqual(fields(records["unbound"], "unbound_refusal"), (1, 1))

    def test_boundary_and_pseudorandom_sweeps_have_no_mismatches(self):
        net = MSN.MassStorageNetlist()
        net.compare_boundaries()
        net.compare_pseudorandom(samples=32)
        report = net.report()
        self.assertEqual(report["mismatches"], [])
        self.assertGreater(report["compared"], 5000)
        self.assertGreater(report["cases"], 80)
        for outcome in ("disk", "drum", "header", "unit", "unknown"):
            with self.subTest(outcome=outcome):
                self.assertGreater(report["outcomes"][outcome], 0)

    def test_unknown_operation_and_unit_are_explicit_refusals(self):
        net = MSN.MassStorageNetlist()
        for operation in ("unknown-12", 13, "*77", "no-such-operation"):
            with self.subTest(operation=operation):
                record = net.compare_unknown(operation)
                self.assertTrue(record["matched"])
                self.assertIn(record["graph_refusal"],
                              ("op_unknown", "UnsupportedNetlistRequest"))
                self.assertEqual(record["canonical_refusal"],
                                 "no-canonical-method")
        unit = net.probe(op="disk", control=MSN.e70_control(40))
        self.assertEqual(unit["unit_refusal"], 1)
        self.assertEqual(unit["refusal"], "unit")
        drum = net.probe(op="drum", control=MSN.e70_control(2))
        self.assertEqual(drum["unit_refusal"], 1)
        self.assertEqual(drum["refusal"], "unit")
        self.assertEqual(net.report()["mismatches"], [])

    def test_reset_and_header_patch_restore_observation_state(self):
        original_header = OWNER.track_header_words
        net = MSN.MassStorageNetlist()
        divergent = net.compare_call(op="header", unit=0, header_match=False,
                                     case="header-divergent")
        self.assertIs(OWNER.track_header_words, original_header)
        self.assertEqual(fields(divergent, "header_refusal"), (1, 1))
        reset = net.compare_reset()
        self.assertTrue(reset["matched"])
        self.assertEqual(fields(reset, "pending"), (0, 0))
        self.assertEqual(fields(reset, "transferred_words"), (0, 0))
        self.assertEqual(fields(reset, "report_timing"), ("unknown", "unknown"))
        self.assertEqual(net.report()["mismatches"], [])

    def test_biased_observation_records_mismatches(self):
        class Biased(MSN.MassStorageNetlist):
            def probe(self, **kwargs):
                decision = super().probe(**kwargs)
                if decision["route"] == "disk":
                    decision["unit"] ^= 1
                    decision["words_planned"] ^= 1
                return decision

        net = Biased()
        record = net.compare_call(op="disk", control=MSN.e70_control(24),
                                  case="biased")
        self.assertFalse(record["matched"])
        report = net.report()
        self.assertEqual({item["field"] for item in report["mismatches"]},
                         {"unit", "words_planned"})
        self.assertTrue(all(item["case"] == "biased"
                            and item["kind"] == "facade-call"
                            and item["expected"] != item["observed"]
                            for item in report["mismatches"]))
        self.assertEqual(report["compared"], len(MSN.COMPARE_FIELDS))
        json.dumps(report)

    def test_canonical_owner_is_consulted_and_no_host_file_is_opened(self):
        created = []
        real = OWNER.MassStorage

        def factory(*args, **kwargs):
            storage = real(*args, **kwargs)
            created.append(storage)
            return storage

        net = MSN.MassStorageNetlist()
        with mock.patch.object(MSN.OWNER, "MassStorage", side_effect=factory):
            with mock.patch("builtins.open",
                            side_effect=AssertionError("host file opened")):
                record = net.compare_call(op="disk",
                                          control=MSN.e70_control(24))
        self.assertTrue(record["matched"])
        self.assertEqual(len(created), 1)
        self.assertFalse(hasattr(net, "storage"))

    def test_caller_state_is_never_borrowed_or_mutated(self):
        memory = MSN._ProbeMemory()
        memory.cells[0] = 123
        storage = OWNER.MassStorage(memory.read_raw, memory.write_raw)
        storage.attach_disk(0, [0] * (2 * 1032), read_only=False)
        before_report = storage.report()
        before_cells = dict(memory.cells)
        before_reads, before_writes = memory.reads, memory.writes
        calls = []

        def forbidden(*args, **kwargs):
            calls.append((args, kwargs))
            raise AssertionError("caller-owned storage/callback was invoked")

        with mock.patch.object(memory, "read_raw", forbidden), \
                mock.patch.object(memory, "write_raw", forbidden), \
                mock.patch.object(storage, "run", forbidden):
            net = MSN.MassStorageNetlist()
            net.compare_directed()
            net.compare_boundaries()
            net.compare_pseudorandom(samples=8)
        self.assertEqual(calls, [])
        self.assertEqual(storage.report(), before_report)
        self.assertEqual(memory.cells, before_cells)
        self.assertEqual(memory.reads, before_reads)
        self.assertEqual(memory.writes, before_writes)
        self.assertEqual(net.report()["mismatches"], [])

    def test_sweeps_are_deterministic_and_reset_is_observation_only(self):
        first, second = MSN.MassStorageNetlist(), MSN.MassStorageNetlist()
        one, two = first.verify(), second.verify()
        self.assertEqual(one, two)
        self.assertEqual(one["mismatches"], [])
        self.assertGreater(one["compared"], 7000)
        self.assertGreater(one["cases"], 120)
        circuit = first.circuit
        gates = len(circuit.gates)
        self.assertIs(first.reset(), first)
        cleared = first.report()
        self.assertEqual(cleared["compared"], 0)
        self.assertEqual(cleared["mismatches"], [])
        self.assertEqual(cleared["cases"], 0)
        self.assertTrue(all(value == 0 for value in cleared["outcomes"].values()))
        self.assertIs(first.circuit, circuit)
        self.assertEqual(len(first.circuit.gates), gates)


class ReportTests(unittest.TestCase):
    def test_report_schema_shape_and_no_verified_claim(self):
        report = MSN.report()
        for key in ("schema", "block", "compared", "mismatches", "resources",
                    "assumptions", "unmodelled", "timing_status", "verified"):
            with self.subTest(key=key):
                self.assertIn(key, report)
        self.assertEqual(report["schema"], "besm6-mass-storage-netlist-v1")
        self.assertEqual(report["block"], MSN.BLOCK)
        self.assertEqual(report["compared"], 0)
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["resources"], MSN.resources())
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIs(report["verified"], False)
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertIn("canonical MassStorage", report["state_owner"])
        self.assertEqual(report["guest_handler"], "not executed")
        json.dumps(report)

    def test_export_is_deterministic_and_create_only(self):
        first, second = MSN.MassStorageNetlist(), MSN.MassStorageNetlist()
        for net in (first, second):
            net.compare_call(op="disk", control=MSN.e70_control(24))
        root = APPROVED_TEMP if APPROVED_TEMP.is_dir() else None
        with tempfile.TemporaryDirectory(dir=root) as folder:
            one = Path(folder) / "one.json"
            two = Path(folder) / "two.json"
            self.assertEqual(first.export(one), one)
            self.assertEqual(second.export(two), two)
            self.assertEqual(one.read_bytes(), two.read_bytes())
            document = json.loads(one.read_text(encoding="utf-8"))
            self.assertEqual(document["schema"], MSN.SCHEMA)
            self.assertEqual(document["report"]["schema"], MSN.SCHEMA)
            self.assertEqual(document["netlist"]["schema"],
                             "besm6-nand-netlist-v1")
            self.assertEqual(document["report"]["mismatches"], [])
            with self.assertRaises(FileExistsError):
                first.export(one)


if __name__ == "__main__":
    unittest.main()
