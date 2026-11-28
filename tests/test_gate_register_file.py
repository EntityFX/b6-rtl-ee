"""Gate-level register-file / writeback slice checked against the BRZ oracle.

This is a LOGICAL slice only: it has no gate delays, no setup/hold or other
timings, no Soviet package pinout, no electrical BOM and no guest/ISA execution.
``chips/register_map.py`` remains the single register registry; RegisterBank
with IntCell is an independent oracle here and is never used for gate storage.
"""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import cpu_internal_netlist as CIN  # noqa: E402
import gate_register_file as GRF  # noqa: E402
from address_unit import IntCell  # noqa: E402
from netlist import Logic, bus_inputs, bus_value  # noqa: E402
from register_map import RegisterBank  # noqa: E402


class GateRegisterFileTests(unittest.TestCase):
    steps = 20
    read_out_offset = GRF.REGISTER_COUNT * GRF.REGISTER_BITS  # 400

    @staticmethod
    def _level_int(level):
        if level == Logic.ONE:
            return 1
        if level == Logic.ZERO:
            return 0
        raise AssertionError(f"Unexpected logic level: {level!r}")

    @staticmethod
    def _bus_value(levels):
        value = 0
        for index, level in enumerate(levels):
            if level == Logic.ONE:
                value |= 1 << index
            elif level != Logic.ZERO:
                raise AssertionError(f"Unexpected logic level at bit {index}: {level!r}")
        return value

    def test_slice_structure_is_explicit(self):
        spec = GRF.build_register_file_slice()
        self.assertEqual(spec.kind, "register_file")
        self.assertEqual(spec.width, 450)
        self.assertEqual(GRF.REGISTER_FILE_WIDTH, 450)
        self.assertEqual(len(spec.dff), 450)
        self.assertEqual(
            [name for name, _ in spec.circuits],
            ["write_decode", "read_out", "io"],
        )
        links = {kind: 0 for kind in ("pre", "mid", "post")}
        for kind, _, _ in spec.links:
            links[kind] += 1
        self.assertEqual(links, {"pre": 401, "mid": 6, "post": 450})

        names = [record["name"] for record in spec.dff]
        self.assertEqual(len(set(names)), 450)
        self.assertEqual(names[0], "brz0b0")
        self.assertEqual(names[399], "brz7b49")
        self.assertEqual(names[400], "dout0")
        self.assertEqual(names[449], "dout49")
        for word in range(GRF.REGISTER_COUNT):
            for record in spec.dff[word * 50:(word + 1) * 50]:
                self.assertEqual(record["load"], f"write_decode.we{word}")
        for record in spec.dff[self.read_out_offset:]:
            self.assertEqual(record["load"], "io.$one")
        for record in spec.dff:
            self.assertEqual(record["hold"], "io.$zero")
            self.assertEqual(record["clear"], "io.clear")
            self.assertEqual(record["initial"], 0)
            self.assertNotIn(".", record["q"])

        expected_external = (
            [f"io.addr{i}" for i in range(3)]
            + [f"io.data{bit}" for bit in range(50)]
            + ["io.write", "io.clear"]
            + [f"write_decode.a{i}" for i in range(3)]
        )
        self.assertEqual(list(spec.external_inputs), expected_external)
        self.assertEqual(set(GRF.register_file_inputs(0)), set(expected_external))

    def test_write_decode_truth_table_is_one_hot(self):
        decoder = GRF.build_register_file_slice().circuit_map()["write_decode"]
        for address in range(GRF.REGISTER_COUNT):
            for write in (0, 1):
                outputs = decoder.evaluate({
                    **bus_inputs("a", GRF.ADDRESS_BITS, address),
                    "write": write,
                })
                for word in range(GRF.REGISTER_COUNT):
                    expected = 1 if write and word == address else 0
                    self.assertEqual(
                        self._level_int(outputs[f"we{word}"]), expected,
                        f"address={address} write={write} we{word}",
                    )

    def test_read_out_mux_selects_one_of_eight_words(self):
        mux = GRF.build_register_file_slice().circuit_map()["read_out"]
        words = [((word + 1) * GRF.MIX * (word + 3)) & GRF.DATA_MASK
                 for word in range(GRF.REGISTER_COUNT)]
        for address in range(GRF.REGISTER_COUNT):
            inputs = bus_inputs("sel", GRF.ADDRESS_BITS, address)
            for word, value in enumerate(words):
                inputs.update(bus_inputs(f"w{word}b", GRF.REGISTER_BITS, value))
            outputs = mux.evaluate(inputs)
            self.assertEqual(
                bus_value(outputs, "d", GRF.REGISTER_BITS), words[address],
                f"address={address}",
            )

    def test_every_bit_matches_brz_register_bank_oracle(self):
        spec = GRF.build_register_file_slice()
        bank = RegisterBank(IntCell)
        q = None
        for step in range(self.steps):
            inputs = GRF.register_file_inputs(step)
            self.assertEqual(inputs["io.clear"], Logic.ZERO)
            address = step & (GRF.REGISTER_COUNT - 1)
            data = self._bus_value(
                [inputs[f"io.data{bit}"] for bit in range(GRF.REGISTER_BITS)])
            write = inputs["io.write"] == Logic.ONE

            previous = [bank.register("BRZ", word).value
                        for word in range(GRF.REGISTER_COUNT)]
            expected = list(previous)
            if write:
                expected[address] = data

            q = GRF.register_file_reference(spec, inputs, q)
            for word in range(GRF.REGISTER_COUNT):
                for bit in range(GRF.REGISTER_BITS):
                    index = word * GRF.REGISTER_BITS + bit
                    self.assertEqual(
                        self._level_int(q[index]), (expected[word] >> bit) & 1,
                        f"step {step} BRZ[{word}] bit {bit}",
                    )
            for bit in range(GRF.READOUT_BITS):
                self.assertEqual(
                    self._level_int(q[self.read_out_offset + bit]),
                    (previous[address] >> bit) & 1,
                    f"step {step} read-out bit {bit}",
                )

            bank.clock({("BRZ", word): expected[word]
                        for word in range(GRF.REGISTER_COUNT)})

        for word in range(GRF.REGISTER_COUNT):
            self.assertEqual(
                bank.register("BRZ", word).value,
                self._bus_value([
                    q[word * GRF.REGISTER_BITS + bit]
                    for bit in range(GRF.REGISTER_BITS)
                ]),
            )

    def test_clear_has_priority_over_write_and_data(self):
        spec = GRF.build_register_file_slice()
        q = None
        for step in range(3):
            q = GRF.register_file_reference(spec, GRF.register_file_inputs(step), q)
        self.assertTrue(any(level == Logic.ONE for level in q))

        inputs = GRF.register_file_inputs(3)
        inputs["io.write"] = Logic.ONE
        inputs["io.clear"] = Logic.ONE
        for bit in range(GRF.REGISTER_BITS):
            inputs[f"io.data{bit}"] = Logic.ONE
        q = GRF.register_file_reference(spec, inputs, q)
        self.assertTrue(all(level == Logic.ZERO for level in q))

    def test_twenty_step_trace_hash_is_reproducible(self):
        spec = GRF.build_register_file_slice()
        q = None
        hashes = []
        for step in range(self.steps):
            q = GRF.register_file_reference(spec, GRF.register_file_inputs(step), q)
            hashes.append(CIN.state_hash(q))
        self.assertEqual(len(hashes), self.steps)
        self.assertTrue(all(len(value) == 64 for value in hashes))
        # Steps 4 and 8 are no-write steps that read still-pristine zero words
        # (BRZ[4] and BRZ[0] respectively), so they repeat the previous state;
        # all other snapshots differ.
        self.assertEqual(hashes[3], hashes[4])
        self.assertEqual(hashes[7], hashes[8])
        self.assertEqual(len(set(hashes)), self.steps - 2)

        repeat = None
        repeated = []
        for step in range(self.steps):
            repeat = GRF.register_file_reference(
                spec, GRF.register_file_inputs(step), repeat)
            repeated.append(CIN.state_hash(repeat))
        self.assertEqual(hashes, repeated)
        print(f"\nregister_file 20-step state hash: {hashes[-1]}")


if __name__ == "__main__":
    unittest.main()
