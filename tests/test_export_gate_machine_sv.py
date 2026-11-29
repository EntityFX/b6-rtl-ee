"""Text-level tests for the v3 gate-machine SystemVerilog exporter.

No SystemVerilog simulator or synthesizer is available in this repository.
These tests only check deterministic text generation, manifest agreement and
the exported phase/capture contracts.  They do not claim that the generated
module was simulated, synthesized, placed, timed or electrically verified.
"""
from __future__ import annotations

from dataclasses import replace
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "chips"))


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


EGM = _load_module("egm_for_sv_export_tests", ROOT / "tools" / "export_gate_machine.py")
EXPORTER = _load_module(
    "export_gate_machine_sv", ROOT / "tools" / "export_gate_machine_sv.py")

import cpu_internal_netlist  # noqa: E402


GATE_LINE = re.compile(r"^w\[\d+\] = ~\(w\[\d+\] & w\[\d+\]\);$")
LINK_LINE = re.compile(r"^w\[\d+\] = w\[\d+\];$")
SCRIPT = ROOT / "tools" / "export_gate_machine_sv.py"


class TestExportGateMachineSV(unittest.TestCase):
    def _export(self, root: Path, name: str = "netlist", width: int = 4):
        result = EGM.export_slice(
            cpu_internal_netlist.build_slice(width=width), root / name)
        return result, EXPORTER.load_netlist(result.directory)

    def test_deterministic_module_name_and_port_declarations(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, netlist = self._export(Path(tmp))
            sv1 = EXPORTER.generate_sv(netlist)
            sv2 = EXPORTER.generate_sv(EXPORTER.load_netlist(result.directory))
            self.assertEqual(sv1, sv2)
            self.assertIn("module besm6_gate_machine (", sv1)

            module_start = sv1.index("module besm6_gate_machine (")
            module_header = sv1[module_start:].split(");", 1)[0]
            declarations = [
                line.strip().rstrip(",")
                for line in module_header.splitlines()[1:]
                if line.strip()
            ]
            inputs = [line for line in declarations
                      if line.startswith("input logic ")]
            outputs = [line for line in declarations
                       if line.startswith("output logic ")]
            self.assertEqual(inputs[:2], ["input logic clk", "input logic rst"])
            self.assertEqual(len(inputs), 2 + len(netlist.external_inputs))
            self.assertEqual(len(outputs), netlist.output_count)

            expected_input_names = {
                "clk", "rst",
                *(EXPORTER.sanitize_identifier(name)
                  for name in netlist.external_inputs),
            }
            self.assertEqual(
                {line[len("input logic "):] for line in inputs},
                expected_input_names,
            )
            expected_output_names = {
                EXPORTER.sanitize_identifier(port.name)
                for port in netlist.ports if port.kind == EGM.KIND_OUTPUT
            }
            self.assertEqual(
                {line[len("output logic "):] for line in outputs},
                expected_output_names,
            )

            # Hierarchical names are flattened; constants and internal-only
            # circuit inputs are not module ports.
            self.assertEqual(
                EXPORTER.sanitize_identifier("root.clear"), "root_clear")
            self.assertEqual(
                EXPORTER.sanitize_identifier("root.fetch_data0"),
                "root_fetch_data0")
            self.assertNotIn(".", module_header)
            input_port_names = {
                port.name for port in netlist.ports
                if port.kind == EGM.KIND_INPUT
            }
            for name in sorted(input_port_names - set(netlist.external_inputs)):
                self.assertNotIn(
                    f"input logic {EXPORTER.sanitize_identifier(name)}",
                    module_header,
                )
            for port in netlist.ports:
                if port.kind in (EGM.KIND_ZERO, EGM.KIND_ONE):
                    self.assertNotIn(
                        f"input logic {EXPORTER.sanitize_identifier(port.name)}",
                        module_header,
                    )

    def test_exact_statement_counts_and_csharp_phase_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, netlist = self._export(Path(tmp))
            sv = EXPORTER.generate_sv(netlist)
            lines = [line.strip() for line in sv.splitlines()]

            gate_lines = [line for line in lines if GATE_LINE.match(line)]
            link_lines = [line for line in lines if LINK_LINE.match(line)]
            capture_lines = [line for line in lines
                             if "<= resolve_next(" in line]
            reset_lines = [line for line in lines
                           if re.match(r"^q\[\d+\] <= 1'b[01x];$", line)]

            self.assertEqual(len(gate_lines), netlist.gate_count)
            self.assertEqual(len(link_lines), netlist.link_count)
            self.assertEqual(len(capture_lines), netlist.dff_count)
            self.assertEqual(len(reset_lines), netlist.dff_count)

            expected_gates = []

            def add_gate_block(block: int) -> None:
                for gate in netlist.gates:
                    if gate.block == block:
                        expected_gates.append(
                            f"w[{gate.y}] = ~(w[{gate.a}] & w[{gate.b}]);")

            for block in range(0, netlist.early_blocks):
                add_gate_block(block)
            for block in range(netlist.early_blocks, netlist.front_blocks):
                add_gate_block(block)
            # C# Evaluate uses <= BlockCount, not < BlockCount.
            for block in range(netlist.front_blocks, netlist.block_count + 1):
                add_gate_block(block)
            self.assertEqual(gate_lines, expected_gates)

            expected_links = []
            for kind in (EGM.LINK_PRE, EGM.LINK_EARLY,
                         EGM.LINK_MID, EGM.LINK_POST):
                for link in netlist.links:
                    if link.kind == kind:
                        expected_links.append(
                            f"w[{link.target}] = w[{link.source}];")
            self.assertEqual(link_lines, expected_links)

            markers = [
                "// constants and external inputs",
                "// q wire aliases from q[]",
                "// pre links",
                "// gates: early,",
                "// early links",
                "// gates: front,",
                "// mid links",
                "// gates: remaining,",
                "// post links",
            ]
            indices = [sv.index(marker) for marker in markers]
            self.assertEqual(indices, sorted(indices))
            self.assertIn(
                f"// gates: remaining, blocks {netlist.front_blocks}"
                f"..{netlist.block_count} inclusive",
                sv,
            )

    def test_resolve_function_capture_contract_and_initial_levels(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, netlist = self._export(Path(tmp))
            sv = EXPORTER.generate_sv(netlist)
            self.assertIn(
                "function automatic logic [1:0] options_mask(input logic value);",
                sv,
            )
            self.assertIn("default: options_mask = 2'b11;", sv)
            self.assertIn("function automatic logic resolve_next(", sv)
            self.assertIn("for (int ci = 0; ci < 2; ci++)", sv)
            self.assertIn("for (int hi = 0; hi < 2; hi++)", sv)
            self.assertIn("for (int li = 0; li < 2; li++)", sv)
            self.assertIn("for (int di = 0; di < 2; di++)", sv)
            self.assertIn("for (int oi = 0; oi < 2; oi++)", sv)
            self.assertIn("if (ci == 1) begin", sv)
            self.assertIn("end else if (hi == 1) begin", sv)
            self.assertIn("end else if (li == 1) begin", sv)
            self.assertIn("resolve_next = 1'bx;", sv)

            for index in range(netlist.dff_count):
                self.assertIn(f"q[{index}] <= 1'b0;", sv)
                dff = netlist.dffs[index]
                self.assertIn(
                    f"q[{index}] <= resolve_next(w[{dff.d}], w[{dff.load}], "
                    f"w[{dff.hold}], w[{dff.clear}], q[{index}]);",
                    sv,
                )

            netlist.dffs[0] = replace(netlist.dffs[0], initial=1)
            netlist.dffs[1] = replace(netlist.dffs[1], initial=2)
            changed = EXPORTER.generate_sv(netlist)
            self.assertIn("q[0] <= 1'b1;", changed)
            self.assertIn("q[1] <= 1'bx;", changed)

    def test_output_assigns_header_counts_and_status_comments(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, netlist = self._export(Path(tmp))
            sv = EXPORTER.generate_sv(netlist)
            manifest = json.loads(result.manifest.read_text(encoding="utf-8"))
            fmt = manifest["format"]

            assign_lines = [
                line.strip() for line in sv.splitlines()
                if line.strip().startswith("assign ")
            ]
            self.assertEqual(len(assign_lines), netlist.output_count)
            for port in netlist.ports:
                if port.kind == EGM.KIND_OUTPUT:
                    sv_name = EXPORTER.sanitize_identifier(port.name)
                    self.assertIn(
                        f"assign {sv_name} = w[{port.wire}];", assign_lines)

            self.assertIn(f"// source binary sha256: {fmt['binary_sha256']}", sv)
            self.assertIn(f"// manifest name: {result.manifest.name}", sv)
            for label, value in (
                ("wires", fmt["wire_count"]),
                ("gates", fmt["gate_count"]),
                ("ports", fmt["port_count"]),
                ("links", fmt["link_count"]),
                ("dff", fmt["dff_count"]),
                ("blocks", fmt["block_count"]),
                ("packages", fmt["package_count"]),
            ):
                self.assertIn(f"// {label}: {value}", sv)
            self.assertIn(f"// front_blocks: {manifest['slice']['front_blocks']}", sv)
            self.assertIn(f"// early_blocks: {manifest['slice']['early_blocks']}", sv)

            for status in (
                "// verified=false",
                "// timingStatus=unknown",
                "// guest execution not included",
                "// no primary pinout/power/timing",
            ):
                self.assertIn(status, sv)
            self.assertFalse(manifest["verified"])
            self.assertEqual(manifest["timing_status"], "unknown")

    def test_colliding_port_names_are_disambiguated(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, netlist = self._export(Path(tmp))
            external = netlist.external_inputs[0]
            external_sv = EXPORTER.sanitize_identifier(external)
            output_index = next(index for index, port in enumerate(netlist.ports)
                                if port.kind == EGM.KIND_OUTPUT)
            netlist.ports[output_index] = replace(
                netlist.ports[output_index], name=external)
            _constants, externals, outputs = EXPORTER._module_port_lists(netlist)
            input_names = {sv_name for _, sv_name, _ in externals}
            output_names = {sv_name for _, sv_name, _ in outputs}
            self.assertIn(external_sv, input_names)
            self.assertIn(f"{external_sv}_out", output_names)
            self.assertFalse(input_names & output_names)

    def test_binary_hash_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result, _ = self._export(root)
            manifest = json.loads(result.manifest.read_text(encoding="utf-8"))
            manifest["format"]["binary_sha256"] = "0" * 64
            result.manifest.write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "binary SHA-256 mismatch"):
                EXPORTER.load_netlist(result.directory)

            out = root / "rejected.sv"
            proc = subprocess.run(
                [sys.executable, "-X", "utf8", str(SCRIPT),
                 "--netlist-dir", str(result.directory), "--out", str(out)],
                cwd=str(ROOT), capture_output=True, text=True,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("binary SHA-256 mismatch", proc.stderr)
            self.assertFalse(out.exists())

    def test_cli_summary_and_overwrite_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result, netlist = self._export(root)
            out = root / "besm6_gate_machine.sv"
            summary_path = root / "summary.json"
            command = [
                sys.executable, "-X", "utf8", str(SCRIPT),
                "--netlist-dir", str(result.directory),
                "--out", str(out),
                "--summary", str(summary_path),
            ]
            proc = subprocess.run(
                command, cwd=str(ROOT), capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(out.read_text(encoding="utf-8"),
                             EXPORTER.generate_sv(netlist))

            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            manifest = json.loads(result.manifest.read_text(encoding="utf-8"))
            fmt = manifest["format"]
            self.assertEqual(summary["counts"], {
                "wires": fmt["wire_count"],
                "gates": fmt["gate_count"],
                "ports": fmt["port_count"],
                "links": fmt["link_count"],
                "dff": fmt["dff_count"],
                "blocks": fmt["block_count"],
                "packages": fmt["package_count"],
            })
            self.assertEqual(summary["source_hashes"]["binary_sha256"],
                             fmt["binary_sha256"])
            self.assertEqual(summary["source_hashes"]["generator_sources"],
                             manifest["source_hashes"])
            self.assertEqual(summary["manifest_counts"]["gate_count"],
                             fmt["gate_count"])
            self.assertEqual(summary["port_names"]["external_inputs"],
                             netlist.external_inputs)
            self.assertEqual(summary["port_names"]["sv_inputs"][:2],
                             ["clk", "rst"])
            self.assertFalse(summary["verified"])
            self.assertEqual(summary["timingStatus"], "unknown")

            before = out.read_bytes()
            denied = subprocess.run(
                command, cwd=str(ROOT), capture_output=True, text=True)
            self.assertNotEqual(denied.returncode, 0)
            self.assertIn("Refusing to overwrite", denied.stderr)
            self.assertEqual(out.read_bytes(), before)

            forced = subprocess.run(
                command + ["--force"], cwd=str(ROOT),
                capture_output=True, text=True)
            self.assertEqual(forced.returncode, 0, forced.stderr)
            self.assertEqual(out.read_text(encoding="utf-8"),
                             EXPORTER.generate_sv(netlist))


if __name__ == "__main__":
    unittest.main()
