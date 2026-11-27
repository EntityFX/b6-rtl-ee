"""Targeted tests for the УВУ transfer observe/reference NAND graph."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import uvu_transfer as ENGINE  # noqa: E402
import uvu_transfer_netlist as N  # noqa: E402
from netlist import Circuit, Logic, bus_value  # noqa: E402

APPROVED_TEMP = Path("C:/Users/sysadm/AppData/Local/Temp/opencode")


def fields(record, key):
    return record["fields"][key]["expected"], record["fields"][key]["observed"]


class CircuitShapeTests(unittest.TestCase):
    def test_fresh_circuit_is_real_acyclic_nand(self):
        first, second = N.build_circuit(), N.build_circuit()
        self.assertIsNot(first, second)
        self.assertIsNot(first.gates, second.gates)
        self.assertIsNot(first._owner, second._owner)
        self.assertEqual(set(first.inputs), set(second.inputs))
        self.assertEqual(set(first.outputs), set(second.outputs))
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
        raw = N.build_circuit().resources()
        summary = N.resources()
        self.assertEqual(summary, N.resources(N.build_circuit()))
        self.assertEqual(summary["nand_gates"], raw["nand_gates"])
        self.assertEqual(summary["packages"], (raw["nand_gates"] + 3) // 4)
        self.assertEqual(summary["quad_nand_packages"], summary["packages"])
        self.assertEqual(summary["unused_nand_sections"],
                         summary["packages"] * 4 - raw["nand_gates"])
        self.assertEqual(summary["depth"], raw["max_logic_depth"])
        self.assertEqual(summary["max_logic_depth"], raw["max_logic_depth"])
        self.assertEqual(summary["max_internal_input_loads"],
                         raw["max_internal_input_loads"])
        self.assertEqual(summary["part"], "K155LA3")
        self.assertEqual(summary["sections_per_package"], 4)
        self.assertGreater(summary["nand_gates"], 0)
        for key in ("ns", "MHz", "frequency", "gate_equivalent", "GE",
                    "pinout", "tpd", "setup", "hold"):
            self.assertNotIn(key, summary)
        self.assertEqual(N.UvuTransferNetlist().resources(), summary)

    def test_no_host_executor_or_second_state(self):
        for key in ("BlockIo", "DubnaIO", "block_io", "dubna", "BlockMachine",
                    "execute_guest", "host_file"):
            self.assertNotIn(key, vars(N))
        net = N.UvuTransferNetlist()
        self.assertEqual(set(vars(net)), {
            "circuit", "_contract", "_compared", "_mismatches", "_cases",
            "_outcomes", "_callbacks"})
        self.assertIsInstance(net.circuit, Circuit)
        for key in ("engine", "memory", "media", "ram", "channels", "guest",
                    "registers", "plan"):
            self.assertFalse(hasattr(net, key))
        self.assertIn("none", N.HOST_SERVICES)


class CircuitBehaviourTests(unittest.TestCase):
    def test_format_channel_and_unit_boundaries(self):
        disk = N.probe(format="disk", channel=0, unit=0, page=True)
        self.assertEqual(disk["format"], "disk")
        self.assertEqual(disk["route"], "disk")
        self.assertEqual(disk["refusal"], "none")
        self.assertEqual(disk["service_count"], 8)
        self.assertEqual(disk["data_count"], 1024)
        self.assertEqual(disk["words"], 1032)
        self.assertEqual(disk["service_address"], 24)
        self.assertEqual(disk["service_media"], 0)
        self.assertEqual(disk["data_media"], 8)
        self.assertEqual(disk["ready_bit"], ENGINE.CHANNEL3_FREE)

        other = N.probe(format="disk", channel=1, unit=15, page=True)
        self.assertEqual(other["unit_index"], 7)
        self.assertEqual(other["channel_index"], 1)
        self.assertEqual(other["service_address"], 32)
        self.assertEqual(other["ready_bit"], ENGINE.CHANNEL4_FREE)

        sector = N.probe(format="disk", channel=0, unit=3, page=False,
                         half=1, mem_addr=1024)
        self.assertEqual((sector["service_count"], sector["data_count"]),
                         (4, 512))
        self.assertEqual(sector["service_address"], 28)
        self.assertEqual(sector["data_address"], 1024)

        drum = N.probe(format="drum", channel=1, unit=1, page=False,
                       sector=2, mem_addr=1024)
        self.assertEqual((drum["service_count"], drum["data_count"]),
                         (2, 256))
        self.assertEqual(drum["service_address"], 20)
        self.assertEqual(drum["ready_bit"], ENGINE.DRUM2_FREE)

        header = N.probe(format="header", channel=0, unit=0, half=1)
        self.assertEqual((header["service_count"], header["data_count"]),
                         (4, 0))
        self.assertEqual(header["service_address"], 28)
        self.assertEqual(header["service_media"], 0)
        self.assertEqual(header["data_media"], 0)

        service_only = N.probe(service_only=True)
        self.assertEqual(service_only["data_count"], 0)
        self.assertEqual(service_only["words"], 8)
        self.assertEqual(service_only["memory_write_callback"], 1)
        self.assertEqual(service_only["memory_read_callback"], 0)
        write = N.probe(is_read=False)
        self.assertEqual(write["memory_read_callback"], 1)
        self.assertEqual(write["memory_write_callback"], 0)

    def test_pending_and_completion_ready_bit(self):
        pending = N.probe(format="disk", channel=0, unit=0, auto_run=False)
        self.assertEqual(pending["pending"], 1)
        self.assertEqual(pending["completed"], 0)
        self.assertEqual(pending["ready_bit"], 0)
        self.assertEqual(pending["words"], 1032)
        done = N.probe(format="drum", channel=0, unit=0, auto_run=True)
        self.assertEqual(done["pending"], 0)
        self.assertEqual(done["completed"], 1)
        self.assertEqual(done["ready_after"], 1)
        self.assertEqual(done["ready_bit"], ENGINE.DRUM1_FREE)

    def test_unknown_channel_format_and_unit_are_explicit_refusals(self):
        unknown_format = N.probe(format=3)
        self.assertEqual(unknown_format["format_unknown"], 1)
        self.assertEqual(unknown_format["route"], "unsupported")
        self.assertEqual(unknown_format["refusal"], "format_unknown")
        self.assertEqual(unknown_format["accepted"], 0)
        for name in ("tape", "host", "*70", ""):
            with self.subTest(name=name), self.assertRaises(
                    N.UnsupportedNetlistRequest):
                N.make_inputs(format=name)
        unknown_channel = N.probe(channel=2, format="drum", unit=1)
        self.assertEqual(unknown_channel["channel_unknown"], 1)
        self.assertEqual(unknown_channel["refusal"], "channel_unknown")
        self.assertEqual(unknown_channel["accepted"], 0)
        for unit, channel in ((15, 0), (7, 1), (8, 0)):
            decision = N.probe(format="disk", channel=channel, unit=unit)
            self.assertEqual(decision["unit_unknown"], 1, (unit, channel))
            self.assertEqual(decision["refusal"], "unit_unknown")
        drum_unit = N.probe(format="drum", channel=0, unit=2)
        self.assertEqual(drum_unit["unit_unknown"], 1)

    def test_x_and_z_levels_are_never_coerced_to_zero(self):
        circuit = N.build_circuit()
        inputs = N.make_inputs(format="disk", channel=0, unit=0)
        inputs["unit3"] = "X"
        outputs = circuit.evaluate(inputs)
        self.assertIs(outputs["disk_unit_ok"], Logic.X)
        self.assertIs(outputs["route_disk"], Logic.X)
        self.assertIs(outputs["unit_unknown"], Logic.X)
        with self.assertRaises(ValueError):
            N._bit(outputs, "route_disk")
        with self.assertRaises(ValueError):
            N.read_decision(outputs)

        inputs = N.make_inputs(format="disk", channel=0, unit=0)
        inputs["fmt0"] = Logic.Z
        inputs["fmt1"] = Logic.X
        outputs = circuit.evaluate(inputs)
        self.assertIs(outputs["format_unknown"], Logic.X)
        self.assertIs(outputs["fmt_disk"], Logic.X)

        inputs = N.make_inputs(format="drum", channel=0, unit=0,
                               page=False, sector=2)
        inputs["sector0"] = Logic.Z
        outputs = circuit.evaluate(inputs)
        self.assertIs(outputs["service_address1"], Logic.X)
        with self.assertRaises(ValueError):
            bus_value(outputs, "service_address", 8)

        inputs = N.make_inputs(format="disk", channel=0, unit=0,
                               page=False, half=1, raw_value=(1 << 49) | 7)
        inputs["raw_value49"] = Logic.X
        outputs = circuit.evaluate(inputs)
        self.assertIs(outputs["raw_value_echo49"], Logic.X)
        with self.assertRaises(ValueError):
            bus_value(outputs, "raw_value_echo", N.RAW_BITS)

        inputs = N.make_inputs(format="disk", channel=0, unit=0)
        inputs["mem_addr0"] = Logic.Z
        outputs = circuit.evaluate(inputs)
        self.assertIs(outputs["data_address0"], Logic.X)

    def test_invalid_arguments_are_refused_not_skipped(self):
        for kwargs in (dict(format=4), dict(channel=-1), dict(channel=4),
                       dict(unit=-1), dict(unit=16), dict(sector=4),
                       dict(mem_addr=1 << N.MEM_BITS),
                       dict(media_base=1 << N.MEDIA_BITS),
                       dict(raw_value=1 << N.RAW_BITS), dict(page=2),
                       dict(media_ok="X"), dict(auto_run=2)):
            with self.subTest(kwargs=kwargs), self.assertRaises(
                    (TypeError, ValueError)):
                N.make_inputs(**kwargs)
        with self.assertRaises(TypeError):
            N.make_inputs(format=object())
        with self.assertRaises(N.UnsupportedNetlistRequest):
            N.make_inputs(levels={"unknown_pin": "X"})
        with self.assertRaises(TypeError):
            N.make_inputs(levels=["X"])
        with self.assertRaises(TypeError):
            N.probe(circuit=object())
        with self.assertRaises(N.UnsupportedNetlistRequest):
            N.UvuTransferNetlist().compare_transfer(media="host-file")
        with self.assertRaises(N.UnsupportedNetlistRequest):
            N.UvuTransferNetlist().compare_transfer(format="tape")
        with self.assertRaises(N.UnsupportedNetlistRequest):
            N.UvuTransferNetlist().compare_transfer(format="disk", unit=15,
                                                      channel=0)


class CanonicalCrossCheckTests(unittest.TestCase):
    maxDiff = None

    def test_directed_transfers_match_private_canonical_engine(self):
        net = N.UvuTransferNetlist()
        records = {record["case"]: record for record in net.compare_directed()}
        report = net.report()
        self.assertEqual(report["mismatches"], [])
        self.assertTrue(all(record["matched"] for record in records.values()))
        disk = records["disk-page-read"]
        self.assertEqual(fields(disk, "words"), (1032, 1032))
        self.assertEqual(fields(disk, "service_media"), (1032, 1032))
        self.assertEqual(fields(disk, "data_media"), (1040, 1040))
        self.assertEqual(fields(disk, "ready_bit"),
                         (ENGINE.CHANNEL3_FREE, ENGINE.CHANNEL3_FREE))
        self.assertEqual(fields(disk, "order"), (1, 1))
        self.assertEqual(fields(records["disk-sector-read-half"], "words"),
                         (516, 516))
        self.assertEqual(fields(records["disk-page-write"], "channel"),
                         (1, 1))
        self.assertEqual(fields(records["drum-sector-read"], "service_media"),
                         (1036, 1036))
        self.assertEqual(fields(records["drum-sector-write"], "data_media"),
                         (3872, 3872))
        self.assertEqual(fields(records["header-half"], "words"), (4, 4))
        self.assertEqual(fields(records["disk-service-only"], "data_count"),
                         (0, 0))
        self.assertEqual(fields(records["pending-disk"], "pending"), (1, 1))
        self.assertEqual(fields(records["pending-disk"], "ready_bit"), (0, 0))
        self.assertEqual(fields(records["busy-disk"], "refusal"),
                         ("busy_refusal", "busy_refusal"))
        self.assertEqual(fields(records["read-only-disk-write"], "refusal"),
                         ("media_refusal", "media_refusal"))
        self.assertEqual(records["missing-drum"]["error"], "media_refusal")
        self.assertTrue(report["callback_contract"]["addresses_in_range"])
        self.assertTrue(report["callback_contract"]["values_in_range"])
        self.assertGreater(report["compared"], 500)

    def test_order_preserving_transfer_is_compared_word_by_word(self):
        net = N.UvuTransferNetlist()
        record = net.compare_transfer(
            case="order", format="drum", channel=0, unit=0, page=False,
            sector=2, zone=1, mem_addr=1024)
        self.assertTrue(record["matched"])
        service = [(12 + index, 1036 + index) for index in range(2)]
        data = [(1024 + index, 1552 + index) for index in range(256)]
        self.assertEqual(record["observed_steps"], service + data)
        expected = N.expected_plan("drum", 0, 0, False, True, False, 0, 2,
                                   1, 1024)
        self.assertEqual(expected["words"], service + data)
        self.assertEqual(fields(record, "order"), (1, 1))

    def test_boundary_and_pseudorandom_requests_have_no_mismatches(self):
        net = N.UvuTransferNetlist()
        net.compare_boundaries()
        net.compare_pseudorandom(samples=20)
        report = net.report()
        self.assertEqual(report["mismatches"], [])
        self.assertGreater(report["compared"], 500)
        for key in ("disk", "drum", "header", "refusal"):
            self.assertGreater(report["outcomes"][key], 0)

    def test_mismatches_are_written_on_biased_observation(self):
        class Biased(N.UvuTransferNetlist):
            def probe(self, **kwargs):
                decision = super().probe(**kwargs)
                decision["service_count"] ^= 1
                decision["service_media"] ^= 1
                return decision

        net = Biased()
        record = net.compare_transfer(case="biased", format="disk",
                                      channel=0, unit=0, zone=1,
                                      mem_addr=1024)
        self.assertFalse(record["matched"])
        report = net.report()
        self.assertEqual({item["field"] for item in report["mismatches"]},
                         {"service_count", "service_media"})
        self.assertTrue(all(item["case"] == "biased"
                            and item["kind"] == "transfer"
                            and item["expected"] != item["observed"]
                            for item in report["mismatches"]))
        json.dumps(report)

    def test_reset_clears_observations_but_keeps_the_graph(self):
        net = N.UvuTransferNetlist()
        circuit = net.circuit
        net.compare_transfer(format="disk", channel=0, unit=0, zone=1)
        self.assertGreater(net.report()["compared"], 0)
        self.assertIs(net.reset(), net)
        cleared = net.report()
        self.assertEqual(cleared["compared"], 0)
        self.assertEqual(cleared["mismatches"], [])
        self.assertEqual(cleared["cases"], 0)
        self.assertEqual(cleared["outcomes"], dict.fromkeys(
            cleared["outcomes"], 0))
        self.assertIs(net.circuit, circuit)
        record = net.compare_reset()
        self.assertTrue(record["matched"])
        self.assertEqual(fields(record, "canonical_pending"), (0, 0))
        self.assertEqual(fields(record, "canonical_ready"), (0, 0))
        self.assertEqual(fields(record, "refusal"),
                         ("media_refusal", "media_refusal"))

    def test_caller_owned_engine_and_callbacks_are_untouched(self):
        caller_ram = N._Ram()
        caller = ENGINE.UvuTransferEngine(read_memory=caller_ram.read_raw,
                                          write_memory=caller_ram.write_raw)
        caller.attach_disk(0, list(N._disk_media()), read_only=True)
        before = caller.status()
        before_reads, before_writes = caller_ram.reads[:], caller_ram.writes[:]
        calls = []

        def forbidden(*args, **kwargs):
            calls.append((args, kwargs))
            raise AssertionError("caller-owned callback was invoked")

        with mock.patch.object(caller, "step", forbidden), \
                mock.patch.object(caller_ram, "read_raw", forbidden), \
                mock.patch.object(caller_ram, "write_raw", forbidden):
            net = N.UvuTransferNetlist()
            net.verify()

        self.assertEqual(calls, [])
        self.assertEqual(caller.status(), before)
        self.assertEqual(caller_ram.reads, before_reads)
        self.assertEqual(caller_ram.writes, before_writes)
        self.assertEqual(net.report()["guest_handler"], "not executed")
        self.assertIn("UvuTransferEngine", net.report()["state_owner"])
        self.assertEqual(net.report()["mismatches"], [])


class ReportTests(unittest.TestCase):
    def test_report_schema_shape_and_no_verified_claim(self):
        net = N.UvuTransferNetlist()
        net.compare_transfer(format="disk", channel=0, unit=0, zone=1)
        report = net.report()
        for key in ("schema", "block", "compared", "mismatches", "resources",
                    "assumptions", "unmodelled", "timing_status", "verified"):
            self.assertIn(key, report)
        self.assertEqual(report["schema"], "besm6-uvu-transfer-netlist-v1")
        self.assertEqual(report["block"], "uvu_transfer")
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIs(report["verified"], False)
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["resources"], N.resources(N.build_circuit()))
        json.dumps(report)

    def test_verify_is_deterministic_and_export_is_create_only(self):
        first, second = N.UvuTransferNetlist(), N.UvuTransferNetlist()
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
            self.assertIn('"schema": "besm6-uvu-transfer-netlist-v1"', text)
            self.assertIn('"timing_status": "unknown"', text)
            with self.assertRaises(FileExistsError):
                first.export(path_one)


if __name__ == "__main__":
    unittest.main()
