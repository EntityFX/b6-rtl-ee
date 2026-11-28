import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "chips"))

_SPEC = importlib.util.spec_from_file_location(
    "export_gatesim_netlist", ROOT / "tools" / "export_gatesim_netlist.py")
export_gatesim_netlist = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = export_gatesim_netlist
_SPEC.loader.exec_module(export_gatesim_netlist)

import machine_netlist  # noqa: E402
from netlist import build_adder  # noqa: E402


class TestGateSimExporter(unittest.TestCase):
    @staticmethod
    def _small_blocks():
        return [{
            "id": "au.test",
            "title": "Test adder",
            "module": "tests",
            "builder_name": "build_adder",
            "status": "integrated",
            "circuits": (build_adder(3),),
        }]

    def test_binary_layout_ports_and_no_overwrite(self):
        circuit = self._small_blocks()[0]["circuits"][0]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = export_gatesim_netlist.export_blocks(self._small_blocks(), root / "out")
            data = result.binary.read_bytes()
            header = export_gatesim_netlist.HEADER.unpack_from(data)
            self.assertEqual(header[0], export_gatesim_netlist.MAGIC)
            self.assertEqual(header[1], export_gatesim_netlist.VERSION)
            self.assertEqual(header[3], len(circuit.gates))
            self.assertEqual(header[6], 7)   # a[3], b[3], cin
            self.assertEqual(header[7], 4)   # sum[3], cout
            self.assertEqual(header[8], 2)   # one zero, one one per circuit
            self.assertEqual(header[9], (len(circuit.gates) + 3) // 4)
            self.assertEqual(len(data) % 4, 0)

            gate_offset = export_gatesim_netlist.HEADER.size
            for index in range(len(circuit.gates)):
                a, b, y, block_id, circuit_id, package, section = (
                    export_gatesim_netlist.GATE.unpack_from(
                        data, gate_offset + index * export_gatesim_netlist.GATE.size))
                self.assertLess(a, header[2])
                self.assertLess(b, header[2])
                self.assertLess(y, header[2])
                self.assertEqual((block_id, circuit_id), (0, 0))
                self.assertEqual(section, index % 4 + 1)
                self.assertEqual(package, index // 4)

            manifest = json.loads(result.manifest.read_text(encoding="utf-8"))
            self.assertEqual(manifest["format"]["binary_sha256"],
                             hashlib.sha256(data).hexdigest())
            self.assertEqual(manifest["totals"]["nand_gates"], len(circuit.gates))
            self.assertFalse(manifest["verified"])
            self.assertFalse(manifest["physical_pinout_verified"])
            self.assertEqual(manifest["timing_status"], "unknown")
            with self.assertRaises(FileExistsError):
                export_gatesim_netlist.export_blocks(self._small_blocks(), root / "out")

    def test_full_registry_is_deterministic_and_matches_totals(self):
        blocks = machine_netlist.collect()
        expected = machine_netlist.summary(blocks)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = export_gatesim_netlist.export_blocks(blocks, root / "first")
            second = export_gatesim_netlist.export_blocks(
                machine_netlist.collect(), root / "second")
            self.assertEqual(first.binary.read_bytes(), second.binary.read_bytes())
            self.assertEqual(first.manifest.read_bytes(), second.manifest.read_bytes())
            self.assertEqual(first.totals["nand_gates"], expected["nand_gates"])
            self.assertEqual(first.totals["packages"], expected["packages"])
            self.assertEqual(first.totals["blocks"], expected["blocks"])


if __name__ == "__main__":
    unittest.main()
