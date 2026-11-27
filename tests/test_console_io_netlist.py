"""Targeted tests for the explicit console-I/O NAND reference graph."""
import copy
import json
import random
import re
import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from netlist import Logic  # noqa: E402
from console_io import (  # noqa: E402
    PAPER_DONE, PORT_WRITE_SERIAL_OUTPUT, PRINTER_CHARACTER, PRINTER_ZERO,
    SERIAL_INPUT_START, SERIAL_INTERRUPT, ConsoleIo,
)
from console_io_netlist import (  # noqa: E402
    ASSUMPTIONS, BLOCK, CODE_BITS, COUNT_BITS, FIFO_DEPTH, FIFO_WIDTH,
    IRQ_BITS, MAX_CHARACTER, MAX_COUNT, MAX_IN_STAGE, MAX_OUT_STAGE,
    SCHEMA, SECTIONS_PER_PACKAGE, STAGE_BITS, TIMING_STATUS, UNMODELLED,
    ConsoleIoNetlist, UnsupportedConsoleIoVector, UnsupportedFifoState,
    build_circuit, make_inputs, probe_console_io, probe_fifo, probe_paper,
    probe_printer, probe_raw, probe_serial, probe_serial_line, resources,
)


def _bus(fields, prefix, width):
    return sum(fields[f"{prefix}{i}"] << i for i in range(width))


def _observed_bus(fields, prefix, width):
    return sum(fields[f"{prefix}{i}"]["observed"] << i
               for i in range(width))


def _prefixed(snapshot, prefix):
    return {name: value for name, value in snapshot.items()
            if name.startswith(prefix)}


def _serial_input_bits(code):
    """Wire levels for one canonical seven-bit input frame on line 1."""
    return ([0]
            + [((~code) >> index) & 1 for index in range(CODE_BITS)]
            + [int(code.bit_count() % 2 == 0)]
            + [0] * 4)


def _serial_output_bits(code):
    """Wire levels for one canonical inverted output frame on line 1."""
    return ([1]
            + [((~code) >> index) & 1 for index in range(CODE_BITS)]
            + [0, 0])


def _drive_serial(net, bits):
    pulses = []
    for bit in bits:
        net.serial_write(bit << 23)
        pulses.append(net.serial_pulse())
    return pulses


class CircuitShapeTests(unittest.TestCase):
    def test_build_circuit_is_fresh_and_acyclic(self):
        first, second = build_circuit(), build_circuit()
        self.assertIsNot(first, second)
        self.assertIsNot(first.inputs["fifo_data0"], second.inputs["fifo_data0"])
        self.assertEqual(first.resources(), second.resources())
        outputs = {gate.y.index for gate in first.gates}
        self.assertEqual(len(outputs), len(first.gates))
        for gate in first.gates:
            self.assertLess(gate.a.index, gate.y.index)
            self.assertLess(gate.b.index, gate.y.index)
        exported = first.export()
        self.assertEqual(exported["schema"], "besm6-nand-netlist-v1")
        self.assertEqual(exported["timing"], "zero-delay-topological")
        self.assertFalse(exported["physical_pinout_verified"])
        self.assertTrue(all(gate["type"] == "NAND2"
                            for gate in exported["gates"]))
        self.assertTrue(first.inputs)
        self.assertTrue(first.outputs)

    def test_resources_match_gates_and_report(self):
        net = ConsoleIoNetlist()
        raw = net.circuit.resources()
        counts = resources(net.circuit)
        report_counts = net.report()["resources"]
        for key in ("nand_gates", "packages", "quad_nand_packages", "depth",
                    "max_logic_depth", "unused_nand_sections"):
            self.assertIn(key, counts)
        self.assertEqual(counts["nand_gates"], len(net.circuit.gates))
        self.assertEqual(counts["packages"], (len(net.circuit.gates) + 3) // 4)
        self.assertEqual(counts["quad_nand_packages"], counts["packages"])
        self.assertEqual(counts["part"], "K155LA3")
        self.assertEqual(counts["sections_per_package"], SECTIONS_PER_PACKAGE)
        self.assertEqual(counts["unused_nand_sections"],
                         counts["packages"] * 4 - counts["nand_gates"])
        self.assertEqual(counts["depth"], raw["max_logic_depth"])
        self.assertEqual(counts["max_logic_depth"], raw["max_logic_depth"])
        self.assertEqual(report_counts, counts)
        self.assertEqual(resources(), counts)

    def test_source_backed_constants_and_domains(self):
        self.assertEqual(SERIAL_INTERRUPT, 1 << 18)
        self.assertEqual(SERIAL_INPUT_START, 1 << 30)
        self.assertEqual(PAPER_DONE, (1 << 41, 1 << 40))
        self.assertEqual(PRINTER_CHARACTER, (1 << 47, 1 << 46))
        self.assertEqual(PRINTER_ZERO, (1 << 38, 1 << 37))
        self.assertEqual((FIFO_DEPTH, FIFO_WIDTH, COUNT_BITS, CODE_BITS),
                         (4, 8, 3, 7))
        self.assertEqual((STAGE_BITS, MAX_OUT_STAGE, MAX_IN_STAGE),
                         (4, 9, 12))
        self.assertEqual((MAX_COUNT, MAX_CHARACTER, IRQ_BITS), (4, 96, 48))


class FifoBoundaryTests(unittest.TestCase):
    def test_probe_fifo_boundaries_and_order(self):
        empty = probe_fifo()
        self.assertEqual(empty["empty"], 1)
        self.assertEqual(empty["ready"], 1)
        self.assertEqual(empty["busy"], 0)

        pushed = probe_fifo(fifo_slots=(), fifo_data=65, fifo_push=1,
                            fifo_parity=1)
        self.assertEqual(pushed["push_ok"], 1)
        self.assertEqual(pushed["overflow"], 0)
        self.assertEqual(_bus(pushed, "stored", FIFO_WIDTH), 65)
        self.assertEqual(_bus(pushed, "next_count", COUNT_BITS), 1)
        self.assertEqual(_bus(pushed, "next_slot0_", FIFO_WIDTH), 65)

        popped = probe_fifo(fifo_slots=(65, 66, 67), fifo_pop=1)
        self.assertEqual(popped["pop_ok"], 1)
        self.assertEqual(_bus(popped, "consumed", FIFO_WIDTH), 65)
        self.assertEqual(_bus(popped, "next_head", FIFO_WIDTH), 66)
        self.assertEqual(_bus(popped, "next_count", COUNT_BITS), 2)
        self.assertEqual(_bus(popped, "next_slot0_", FIFO_WIDTH), 66)
        self.assertEqual(_bus(popped, "next_slot1_", FIFO_WIDTH), 67)
        self.assertEqual(_bus(popped, "next_slot2_", FIFO_WIDTH), 0)

        full = probe_fifo(fifo_slots=(1, 2, 3, 4), fifo_push=1)
        self.assertEqual(full["full"], 1)
        self.assertEqual(full["ready"], 0)
        self.assertEqual(full["busy"], 1)
        self.assertEqual(full["push_ok"], 0)
        self.assertEqual(full["overflow"], 1)
        self.assertEqual(_bus(full, "next_count", COUNT_BITS), 4)

        underflow = probe_fifo(fifo_pop=1)
        self.assertEqual(underflow["underflow"], 1)
        self.assertEqual(underflow["refused"], 1)
        self.assertEqual(underflow["pop_ok"], 0)

        flushed = probe_fifo(fifo_slots=(1, 2, 3), fifo_flush=1)
        self.assertEqual(flushed["flush_ok"], 1)
        self.assertEqual(_bus(flushed, "flushed0_", FIFO_WIDTH), 1)
        self.assertEqual(_bus(flushed, "flushed1_", FIFO_WIDTH), 2)
        self.assertEqual(_bus(flushed, "flushed2_", FIFO_WIDTH), 3)
        self.assertEqual(_bus(flushed, "next_count", COUNT_BITS), 0)

        disconnected = probe_fifo(fifo_slots=(), fifo_push=1,
                                  fifo_connected=0)
        self.assertEqual(disconnected["refused"], 1)
        self.assertEqual(disconnected["accepted"], 0)
        self.assertEqual(disconnected["push_ok"], 0)

    def test_probe_subgraphs_are_independent(self):
        serial_emit = probe_serial(ser_connected=1, ser_pulse=1,
                                   ser_out_stage=MAX_OUT_STAGE,
                                   ser_out_acc=126)
        self.assertEqual(serial_emit["frame_emit"], 1)
        self.assertEqual(_bus(serial_emit, "frame_code", CODE_BITS), 1)

        serial_start = probe_serial(ser_connected=1, ser_pulse=1,
                                    ser_input_pending=1)
        self.assertEqual(serial_start["input_start"], 1)
        self.assertEqual(serial_start["in_bit"], 1)
        self.assertEqual(_bus(serial_start, "next_in_stage", STAGE_BITS), 1)

        serial_refused = probe_serial(ser_connected=1, ser_pulse=1,
                                      ser_out_stage=MAX_OUT_STAGE,
                                      ser_output_room=0)
        self.assertEqual(serial_refused["pulse_refused"], 1)
        self.assertEqual(serial_refused["frame_emit"], 0)
        self.assertEqual(_bus(serial_refused, "next_out_stage",
                              STAGE_BITS), MAX_OUT_STAGE)

        paper_feed = probe_paper(pap_loaded=1, pap_ready=1, pap_mode=1,
                                 pap_cmd=5, pap_data_pending=1)
        self.assertEqual(paper_feed["feed"], 1)
        self.assertEqual(paper_feed["clear_register"], 1)
        self.assertEqual(paper_feed["irq"], 1)
        self.assertEqual(_bus(paper_feed, "next_mode", 2), 2)

        paper_stopped = probe_paper(pap_loaded=1, pap_ready=1, pap_mode=0,
                                    pap_cmd=5)
        self.assertEqual(paper_stopped["refused_feed"], 1)

        printer_zero = probe_printer(prn_connected=1, prn_running=1,
                                     prn_pulse=1, prn_char=MAX_CHARACTER)
        self.assertEqual(printer_zero["zero_interrupt"], 1)
        self.assertEqual(_bus(printer_zero, "next_char", CODE_BITS), 0)
        printer_char = probe_printer(prn_connected=1, prn_running=1,
                                     prn_pulse=1, prn_char=1)
        self.assertEqual(printer_char["char_interrupt"], 1)
        self.assertEqual(_bus(printer_char, "next_char", CODE_BITS), 2)

        base = make_inputs(pap_loaded=1, pap_ready=1, pap_mode=1, pap_cmd=5,
                           pap_data_pending=1, prn_connected=1,
                           prn_running=1, prn_pulse=1, prn_char=1)
        with_serial = make_inputs(pap_loaded=1, pap_ready=1, pap_mode=1,
                                  pap_cmd=5, pap_data_pending=1,
                                  prn_connected=1, prn_running=1,
                                  prn_pulse=1, prn_char=1, ser_connected=1,
                                  ser_pulse=1, ser_input_pending=1)
        before, after = probe_raw(base), probe_raw(with_serial)
        for prefix in ("fifo_", "pap_", "prn_"):
            self.assertEqual(_prefixed(before, prefix),
                             _prefixed(after, prefix))

    def test_console_fifo_order_overflow_and_reset_crosscheck(self):
        net = ConsoleIoNetlist()
        net.run([
            ("console_connect", 0, True),
            ("console_connect", 1, True),
            ("console_in", 0, 1),
            ("console_in", 0, 65),
            ("console_in", 0, 127),
            ("console_in", 0, 0),
            ("console_in", 0, 3),
            ("console_read", 0),
            ("console_read", 0),
            ("console_read", 0),
            ("console_read", 0),
            ("console_read", 0),
            ("console_out", 0, 0x101),
            ("console_out", 0, 0xC2),
            ("console_out", 0, 67),
            ("console_out", 0, 68),
            ("console_out", 0, 69),
            ("console_drain", 0),
            ("console_connect", 0, False),
            ("console_in", 0, 7),
            ("reset",),
        ])
        report = net.report()
        self.assertEqual(report["mismatches"], [])
        self.assertGreater(report["compared"], 500)
        inputs = [case for case in net._cases
                  if case["operation"] == "console.input"]
        self.assertEqual([case["outcome"] for case in inputs],
                         ["accepted"] * 4 + ["refused", "refused"])
        self.assertEqual([case["stored"] for case in inputs[:4]],
                         [0x81, 65, 0xFF, 0])
        reads = [case["value"] for case in net._cases
                 if case["operation"] == "console.read"]
        self.assertEqual(reads, [0x81, 65, 0xFF, 0, 0])
        writes = [case for case in net._cases
                  if case["operation"] == "console.write"]
        self.assertEqual([case["outcome"] for case in writes],
                         ["accepted"] * 4 + ["refused"])
        drained = [case for case in net._cases
                   if case["operation"] == "console.drain"][0]
        self.assertEqual(drained["value"], (1, 66, 67, 68))
        self.assertEqual(net.state()["consoles"][0]["input"], ())
        self.assertEqual(net.state()["consoles"][0]["output"], ())

    def test_probe_console_io_does_not_mutate_caller(self):
        external = ConsoleIo()
        external.connect_console(0)
        external.push_console_input(0, 65)
        external.push_console_input(0, 1)
        external.write_port(0o174, 9)
        before = copy.deepcopy(external.report())

        observed = probe_console_io(external, 0)
        self.assertEqual(observed["empty"], 0)
        self.assertEqual(_bus(observed, "head", FIFO_WIDTH), 65)
        self.assertEqual(external.report(), before)

        with_override = probe_console_io(external, 0, fifo_pop=1)
        self.assertEqual(with_override["pop_ok"], 1)
        self.assertEqual(_bus(with_override, "consumed", FIFO_WIDTH), 65)
        self.assertEqual(external.report(), before)

        net = ConsoleIoNetlist()
        net.run([("console_connect", 1, True), ("console_in", 1, 2),
                 ("console_read", 1), ("reset",)])
        self.assertEqual(external.report(), before)

    def test_probe_serial_line_does_not_mutate_caller(self):
        external = ConsoleIo()
        external.connect_serial_line(1)
        external.push_serial_input(1, [65])
        external.write_port(PORT_WRITE_SERIAL_OUTPUT, 1 << 23)
        before = copy.deepcopy(external.report())

        observed = probe_serial_line(external, 1)
        self.assertEqual(observed["busy"], 1)
        self.assertEqual(observed["ready"], 0)
        self.assertEqual(observed["frame_emit"], 0)
        self.assertEqual(external.report(), before)

        with_override = probe_serial_line(external, 1, ser_wire=0,
                                          ser_pulse=1)
        self.assertEqual(with_override["input_start"], 1)
        self.assertEqual(with_override["in_bit"], 1)
        self.assertEqual(_bus(with_override, "next_in_stage", STAGE_BITS), 1)
        self.assertEqual(external.report(), before)


class PaperPrinterSerialTests(unittest.TestCase):
    def test_paper_control_modes_order_and_refusals(self):
        net = ConsoleIoNetlist()
        net.paper_control(0, 5)
        net.paper_load(0, [17, 29])
        net.paper_control(0, 5)
        net.paper_control(0, 4)
        feeds = [net.paper_control(0, 5) for _ in range(4)]
        self.assertEqual([case["register"] for case in feeds],
                         [0, 17, 29, 0])
        self.assertEqual(net.state()["paper"][0]["mode"], 3)
        end_feed = net.paper_control(0, 5)
        self.assertEqual(end_feed["outcome"], "executed")
        self.assertEqual(net.state()["paper"][0]["ready"], 0)
        refused = net.paper_control(0, 5)
        self.assertEqual(refused["outcome"], "refused")
        self.assertIn("canonical_refusal", refused)
        net.reset()
        self.assertEqual(net.report()["mismatches"], [])
        self.assertGreater(net.report()["compared"], 300)

    def test_printer_control_pulse_and_zero_boundary(self):
        net = ConsoleIoNetlist()
        self.assertEqual(net.printer_pulse(0)["outcome"], "refused")
        net.printer_connect(0)
        self.assertEqual(net.printer_control(0, 3)["outcome"], "unsupported")
        net.printer_control(0, 4)
        for _ in range(MAX_CHARACTER):
            net.printer_pulse(0)
        self.assertEqual(net.state()["printers"][0]["character"],
                         MAX_CHARACTER)
        zero = net.printer_pulse(0)
        self.assertEqual(zero["character"], 0)
        self.assertEqual(zero["fields"]["prn_zero_interrupt"]["observed"], 1)
        self.assertEqual(zero["fields"]["prn_char_interrupt"]["observed"], 0)
        net.printer_control(0, 1)
        drained = net.printer_drain(0)
        self.assertEqual(drained["fields"]["lines"]["observed"], 1)
        net.printer_control(0, 2)
        self.assertEqual(net.state()["printers"][0]["running"], 0)
        self.assertEqual(net.report()["mismatches"], [])
        self.assertGreater(net.report()["compared"], 600)

    def test_printer_output_overflow_is_recorded(self):
        net = ConsoleIoNetlist()
        net.printer_connect(0)
        records = [net.printer_control(0, 1) for _ in range(FIFO_DEPTH + 1)]
        self.assertEqual([case["outcome"] for case in records],
                         ["executed"] * FIFO_DEPTH + ["overflow"])
        self.assertEqual(records[-1]["fields"]["prn_overflow"]["observed"], 1)
        self.assertIn("canonical_refusal", records[-1])
        self.assertEqual(len(net.state()["printers"][0]["output"]),
                         FIFO_DEPTH)
        self.assertEqual(net.report()["mismatches"], [])

    def test_serial_input_bit_timing_and_start_interrupt(self):
        net = ConsoleIoNetlist()
        net.serial_connect(1)
        net.serial_push(1, [65])
        first = None
        for index, bit in enumerate(_serial_input_bits(65)):
            net.serial_write(bit << 23)
            pulse = net.serial_pulse()
            if index == 0:
                first = pulse
        self.assertEqual(first["fields"]["ser_input_start"]["observed"], 1)
        self.assertEqual(first["fields"]["ser_in_bit"]["observed"], 1)
        self.assertEqual(_observed_bus(first["fields"], "ser_next_in_stage",
                                       STAGE_BITS), 1)
        state = net.state()["serial"]
        self.assertTrue(state["idle"])
        self.assertEqual(state["lines"][0]["input_stage"], 0)
        self.assertEqual(state["lines"][0]["input"], ())
        self.assertEqual(net.report()["mismatches"], [])
        self.assertGreater(net.report()["compared"], 400)

    def test_serial_output_frame_and_overflow(self):
        net = ConsoleIoNetlist()
        net.serial_connect(1)
        bits = _serial_output_bits(65)
        refused = None
        for frame in range(FIFO_DEPTH + 1):
            for index, bit in enumerate(bits):
                net.serial_write(bit << 23)
                pulse = net.serial_pulse()
                if (frame == FIFO_DEPTH and index == len(bits) - 1):
                    refused = pulse
        self.assertEqual(net.state()["serial"]["frames"], ((1, 65),) * 4)
        self.assertEqual(refused["outcome"], "refused")
        self.assertEqual(refused["fields"]["ser_pulse_refused"]["observed"], 1)
        self.assertEqual(refused["fields"]["ser_frame_emit"]["observed"], 0)
        self.assertEqual(_observed_bus(refused["fields"], "ser_next_out_stage",
                                       STAGE_BITS), MAX_OUT_STAGE)
        self.assertIn("canonical_refusal", refused)
        drained = net.serial_drain()
        self.assertEqual(len(drained["frames"]), FIFO_DEPTH)
        self.assertEqual(drained["fields"]["fifo_flush_ok"]["observed"], 1)
        self.assertEqual(_observed_bus(drained["fields"], "fifo_next_count",
                                       COUNT_BITS), 0)
        self.assertEqual(net.state()["serial"]["frames"], ())
        self.assertEqual(net.report()["mismatches"], [])
        self.assertGreater(net.report()["compared"], 2000)


class HarnessAndValidationTests(unittest.TestCase):
    def test_make_inputs_refuses_unsupported_domains(self):
        with self.assertRaises(UnsupportedFifoState):
            make_inputs(fifo_slots=tuple(range(FIFO_DEPTH + 1)))
        with self.assertRaises(UnsupportedFifoState):
            make_inputs(fifo_count=MAX_COUNT + 1)
        with self.assertRaises(UnsupportedFifoState):
            make_inputs(fifo_data=256)
        with self.assertRaises(UnsupportedFifoState):
            make_inputs(fifo_slots=(256,))
        with self.assertRaises(UnsupportedConsoleIoVector):
            make_inputs(fifo_push=1, fifo_pop=1)
        with self.assertRaises(UnsupportedConsoleIoVector):
            make_inputs(ser_out_stage=MAX_OUT_STAGE + 1)
        with self.assertRaises(UnsupportedConsoleIoVector):
            make_inputs(ser_code=1 << CODE_BITS)
        with self.assertRaises(UnsupportedConsoleIoVector):
            make_inputs(pap_cmd=8)
        with self.assertRaises(UnsupportedConsoleIoVector):
            make_inputs(prn_char=MAX_CHARACTER + 1)
        with self.assertRaises(TypeError):
            make_inputs(fifo_data=True)
        with self.assertRaises(UnsupportedConsoleIoVector):
            make_inputs(x_level="fifo_data0", z_level="fifo_count0")
        with self.assertRaises(UnsupportedConsoleIoVector):
            make_inputs(x_level="not_an_input")
        self.assertEqual(make_inputs(), make_inputs())

    def test_x_and_z_are_explicit_refusals(self):
        circuit = build_circuit()
        unknown = make_inputs(fifo_slots=(65,), x_level="fifo_slot0_0")
        raw_x = circuit.evaluate(unknown)
        self.assertIs(raw_x["fifo_head0"], Logic.X)
        with self.assertRaises(UnsupportedConsoleIoVector):
            probe_raw(unknown, circuit=circuit)

        floating = make_inputs(fifo_slots=(65,), z_level="fifo_count0")
        raw_z = circuit.evaluate(floating)
        self.assertNotIn(raw_z["fifo_empty"], (Logic.ZERO, Logic.ONE))
        with self.assertRaises(UnsupportedConsoleIoVector):
            probe_raw(floating, circuit=circuit)

    def test_unsupported_signals_are_not_silently_skipped(self):
        unknown_map = make_inputs()
        unknown_map["mystery_signal"] = 0
        with self.assertRaises(UnsupportedConsoleIoVector):
            probe_raw(unknown_map)
        with self.assertRaises(TypeError):
            make_inputs(mystery_signal=0)
        with self.assertRaises(TypeError):
            probe_serial_line(object())

        net = ConsoleIoNetlist()
        with self.assertRaises(TypeError):
            net.run("reset")
        with self.assertRaises(UnsupportedConsoleIoVector):
            net.run([("bogus",)])
        with self.assertRaises(IndexError):
            net.console_input(2, 1)
        with self.assertRaises(IndexError):
            net.paper_control(2, 0)
        with self.assertRaises(IndexError):
            net.printer_control(2, 4)
        with self.assertRaises(IndexError):
            net.printer_pulse(2)
        with self.assertRaises(IndexError):
            net.printer_drain(2)
        with self.assertRaises(IndexError):
            net.serial_push(25, [1])
        with self.assertRaises(IndexError):
            net.serial_push(0, [1])
        with self.assertRaises(TypeError):
            net.serial_push(1, "A")
        with self.assertRaises(UnsupportedConsoleIoVector):
            net.paper_control(0, 8)
        with self.assertRaises(ValueError):
            net.printer_control(0, 16)
        self.assertEqual(net.report()["mismatches"], [])

    def test_mismatches_are_recorded_not_patched(self):
        class FlippedCircuit:
            def __init__(self, real):
                self.real = real

            def evaluate(self, inputs):
                outputs = dict(self.real.evaluate(inputs))
                outputs["fifo_ready"] = (
                    Logic.ZERO if outputs["fifo_ready"] is Logic.ONE
                    else Logic.ONE)
                return outputs

            def resources(self):
                return self.real.resources()

        net = ConsoleIoNetlist()
        net.console_connect(0)
        real = net.circuit
        net.circuit = FlippedCircuit(real)
        record = net.console_write(0, 65)
        net.circuit = real
        self.assertEqual(record["fields"]["fifo_ready"]["observed"], 0)
        mismatches = [item for item in net.report()["mismatches"]
                      if item["field"] == "fifo_ready"]
        self.assertTrue(mismatches)
        self.assertEqual(mismatches[-1]["expected"], 1)
        self.assertEqual(mismatches[-1]["observed"], 0)
        self.assertFalse(net.report()["verified"])

    def test_pseudorandom_script_is_deterministic(self):
        def script(seed):
            source = random.Random(seed)
            operations = [
                ("console_connect", 0, True),
                ("printer_connect", 0, True),
                ("serial_connect", 1, True),
                ("paper_load", 0, [17, 29, 31]),
            ]
            for _ in range(90):
                choice = source.random()
                if choice < 0.22:
                    operations.append(("console_in", source.randrange(2),
                                       source.randrange(128)))
                elif choice < 0.36:
                    operations.append(("console_read", source.randrange(2)))
                elif choice < 0.48:
                    operations.append(("console_out", source.randrange(2),
                                       source.getrandbits(12)))
                elif choice < 0.58:
                    operations.append(("console_drain", source.randrange(2)))
                elif choice < 0.68:
                    operations.append(("paper_ctrl", 0, source.choice(
                        (0, 4, 5, 5, 5, 7))))
                elif choice < 0.78:
                    operations.append(("prn_ctrl", 0, source.choice(
                        (1, 2, 4, 8, 10, 3))))
                elif choice < 0.86:
                    operations.append(("prn_pulse", 0))
                elif choice < 0.93:
                    operations.append(("serial_push", 1,
                                       [source.randrange(128)]))
                elif choice < 0.98:
                    operations.append(("serial_write",
                                       source.getrandbits(1) << 23))
                else:
                    operations.append(("serial_pulse",))
            operations.append(("reset",))
            return operations

        operations = script(20261127)
        first, second = ConsoleIoNetlist(), ConsoleIoNetlist()
        first.run(operations)
        second.run(operations)
        self.assertEqual(first.report(), second.report())
        self.assertEqual(first.report()["mismatches"], [])
        self.assertGreater(first.report()["compared"], 1000)
        self.assertEqual(first.state(), second.state())


class ReportAndExportTests(unittest.TestCase):
    def test_report_schema_and_no_unsupported_claims(self):
        net = ConsoleIoNetlist()
        net.run([("console_connect", 0, True), ("console_in", 0, 65),
                 ("console_read", 0), ("reset",)])
        report = net.report()
        for key in ("schema", "block", "compared", "mismatches", "resources",
                    "assumptions", "unmodelled", "timing_status", "verified"):
            self.assertIn(key, report)
        self.assertEqual(report["schema"], SCHEMA)
        self.assertEqual(report["block"], BLOCK)
        self.assertEqual(report["timing_status"], TIMING_STATUS)
        self.assertEqual(report["timing_status"], "unknown")
        self.assertIs(report["verified"], False)
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(report["assumptions"], list(ASSUMPTIONS))
        self.assertEqual(report["unmodelled"], list(UNMODELLED))
        self.assertEqual(report["state_owner"],
                         "ConsoleIo (private instance per netlist object)")
        self.assertEqual(report["caller_blocks"],
                         "read-only probe, never mutated")
        self.assertGreater(report["compared"], 0)
        for key in ("nand_gates", "packages", "quad_nand_packages", "depth",
                    "max_logic_depth", "unused_nand_sections"):
            self.assertIn(key, report["resources"])
        joined = " ".join(report["unmodelled"]).lower()
        for phrase in ("host files", "wrap adapters", "guest code execution",
                       "ns", "pinout", "electrical"):
            self.assertIn(phrase, joined)
        claim_text = json.dumps({key: value for key, value in report.items()
                                 if key != "unmodelled"})
        forbidden = re.compile(
            r"\b(ns|Hz|MHz|GHz|nanosecond|frequency|wall-clock|pinout|GE)\b",
            re.IGNORECASE)
        self.assertIsNone(forbidden.search(claim_text), claim_text)

    def test_export_is_create_only_and_deterministic(self):
        operations = [
            ("console_connect", 0, True),
            ("console_in", 0, 65),
            ("printer_connect", 0, True),
            ("prn_ctrl", 0, 4),
            ("prn_pulse", 0),
            ("reset",),
        ]
        first, second = ConsoleIoNetlist(), ConsoleIoNetlist()
        first.run(operations)
        second.run(operations)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "console-io-report.json"
            self.assertEqual(first.export(path), path)
            initial = path.read_text(encoding="utf-8")
            with self.assertRaises(FileExistsError):
                first.export(path)
            self.assertEqual(path.read_text(encoding="utf-8"), initial)
            other = Path(directory) / "console-io-report-2.json"
            second.export(other)
            self.assertEqual(other.read_text(encoding="utf-8"), initial)
            payload = json.loads(initial)
            self.assertEqual(payload["schema"], SCHEMA)
            self.assertEqual(payload["netlist"]["schema"],
                             "besm6-nand-netlist-v1")
            self.assertEqual(payload["mismatches"], [])


if __name__ == "__main__":
    unittest.main()
