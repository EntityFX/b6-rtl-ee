"""Minimal source-level checks for the hand-written BESM-6 RTL.

There is no local SystemVerilog simulator or synthesizer.  These tests check
module structure, the canonical opcode table, control/data-path contracts and
conservative status text.  They do not claim simulation, synthesis, timing or
OS boot.
"""
from __future__ import annotations

from pathlib import Path
import re
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "sv" / "rtl"
sys.path.insert(0, str(ROOT / "tools"))
import besm6tape as bt  # noqa: E402


MODULE_FILES = {
    "package": "besm6_pkg.sv",
    "decoder": "besm6_decoder.sv",
    "alu": "besm6_alu.sv",
    "address": "besm6_address_unit.sv",
    "regs": "besm6_arch_regs.sv",
    "memory": "besm6_memory_if.sv",
    "control": "besm6_control.sv",
    "core": "besm6_core.sv",
}


def const_name(mnemonic: str) -> str:
    """Map a canonical mnemonic to the RTL localparam suffix."""
    if mnemonic.startswith("*"):
        return "OP_S" + mnemonic[1:]
    text = mnemonic.upper()
    text = text.replace("+", "_PLUS_").replace("-", "_MINUS_")
    text = text.replace("/", "_DIV_").replace("*", "_MUL_")
    return "OP_" + text


class TestBesm6Rtl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sources = {key: (RTL / name).read_text(encoding="utf-8")
                       for key, name in MODULE_FILES.items()}
        cls.all_source = "\n".join(cls.sources.values())

    def test_sources_are_structured_rtl_not_a_flat_gate_dump(self):
        for key, name in MODULE_FILES.items():
            path = RTL / name
            self.assertTrue(path.is_file(), f"missing RTL source: {path}")
            self.assertIn("`ifndef", self.sources[key])
        for module in (
            "besm6_decoder", "besm6_alu", "besm6_address_unit",
            "besm6_arch_regs", "besm6_memory_if", "besm6_control", "besm6_core",
        ):
            self.assertIn(f"module {module} (", self.all_source)
        self.assertNotIn("logic w[0:", self.all_source)
        self.assertNotIn("~(w[", self.all_source)
        self.assertNotIn("resolve_next(", self.all_source)
        self.assertFalse((ROOT / "sv" / "generated" / "composite" /
                          "besm6_gate_machine.sv").exists())
        self.assertFalse((ROOT / "tools" / "export_gate_machine_sv.py").exists())
        self.assertFalse((ROOT / "tools" /
                          "export_gate_machine_compact_sv.py").exists())

    def test_opcode_table_decoder_and_control_struct(self):
        constants = dict(
            (name, int(value))
            for name, value in re.findall(
                r"localparam logic \[OPCODE_W-1:0\] (OP_\w+)\s*=\s*7'd(\d+);",
                self.sources["package"]))
        expected = {
            const_name(name): index
            for index, name in enumerate(list(bt.SHORT) + list(bt.LONG))
        }
        self.assertEqual(len(expected), 80)
        self.assertEqual(constants, expected)

        labels = re.findall(r"\b(OP_[A-Z0-9_]+)\s*(?=,|:)",
                            self.sources["decoder"])
        self.assertEqual(len(labels), 80)
        self.assertEqual(set(labels), set(constants))
        self.assertIn("unique case (opcode_i)", self.sources["decoder"])
        self.assertIn("d.unsupported = 1'b1", self.sources["decoder"])
        self.assertIn("d.extracode = 1'b1", self.sources["decoder"])

        body = re.search(
            r"typedef struct packed \{(.*?)\}\s*decode_control_t;",
            self.sources["package"], re.S)
        self.assertIsNotNone(body)
        declared = set(re.findall(r"^\s*[A-Za-z_]\w*\s+(\w+)\s*;",
                                  body.group(1), re.M))
        for source_name, prefix in (("decoder", "d"), ("core", "decode")):
            used = set(re.findall(rf"\b{prefix}\.(\w+)\b",
                                  self.sources[source_name]))
            self.assertTrue(used)
            self.assertEqual(used - declared, set(),
                             f"undeclared {prefix} fields in {source_name}")

    def test_instance_port_names_match_module_declarations(self):
        modules = {}
        for key in ("decoder", "alu", "address", "regs", "memory", "control",
                    "core"):
            text = self.sources[key]
            match = re.search(r"module\s+(\w+)\s*\((.*?)\);", text, re.S)
            self.assertIsNotNone(match, key)
            body = re.sub(r"//.*", "", match.group(2))
            ports = set()
            for item in body.split(","):
                item = item.strip()
                if not item:
                    continue
                name = re.search(r"(\w+)\s*(?:\[[^\]]*\])?\s*$", item)
                self.assertIsNotNone(name, f"cannot parse port: {item}")
                ports.add(name.group(1))
            modules[match.group(1)] = ports

        instances = re.findall(r"(besm6_\w+)\s+(\w+)\s*\((.*?)\);",
                               self.sources["core"], re.S)
        self.assertEqual(len(instances), 6)
        for module, instance, connections in instances:
            self.assertIn(module, modules, instance)
            names = re.findall(r"\.(\w+)\s*\(", connections)
            self.assertEqual(len(names), len(set(names)),
                             f"duplicate port on {instance}")
            self.assertEqual(set(names), modules[module],
                             f"{instance} port set differs from {module}")

    def test_datapath_blocks_have_explicit_contracts(self):
        alu = self.sources["alu"]
        for op in ("ALU_PASS_A", "ALU_PASS_B", "ALU_ADD", "ALU_SUB",
                   "ALU_REVSUB", "ALU_AND", "ALU_OR", "ALU_XOR"):
            self.assertIn(op, alu)
        self.assertIn("add_result = {1'b0, a_effective} + {1'b0, b_effective}", alu)
        self.assertIn("carry_o =", alu)
        self.assertIn("zero_o =", alu)
        self.assertIn("negative_o =", alu)

        address = self.sources["address"]
        self.assertIn("4'd0:  selected_m = 15'd0;", address)
        self.assertIn("apply_c_i ? c_i : 15'd0", address)
        self.assertIn("ea_field_i + selected_m + deferred", address)

        regs = self.sources["regs"]
        self.assertIn("always_ff @(posedge clk or posedge rst)", regs)
        self.assertIn("end else if (clear_i) begin", regs)
        self.assertIn("if (retire_i) begin", regs)
        self.assertIn("if (branch_take_i) begin", regs)
        self.assertIn("m_o[m_write_addr_i] <= m_next_i;", regs)
        self.assertIn("C/M16 is one cell", regs)
        self.assertIn("M0 has no storage", regs)

        memory = self.sources["memory"]
        self.assertIn("assign ready_o = req_i && ext_ready_i;", memory)
        self.assertIn("logic [49:0]              store_buffer_o [0:7]", memory)
        self.assertIn("for (int i = 0; i < STORE_COUNT; i++)", memory)

    def test_control_and_core_keep_fetch_execute_boundary(self):
        control = self.sources["control"]
        for phase in ("ST_IDLE", "ST_PREPARED", "ST_ACTIVE", "ST_COMPLETE"):
            self.assertIn(phase, control)
        self.assertIn("spop_o && mem_ready_i", control)
        self.assertIn("izop_o && (!mem_write_i || mem_ready_i)", control)
        self.assertIn("retired_o + 64'd1", control)
        self.assertIn("clear > retire > pvr > spop > izop > stay", control)

        core = self.sources["core"]
        for instance in ("besm6_decoder u_decoder",
                         "besm6_address_unit u_address",
                         "besm6_control u_control",
                         "besm6_memory_if u_memory",
                         "besm6_alu u_alu",
                         "besm6_arch_regs u_regs"):
            self.assertIn(instance, core)
        self.assertIn("half_word = (stage_o == ST_IDLE) ? fetch_half : w_q;", core)
        self.assertIn(".w_i(fetch_half)", core)
        self.assertIn(".w_o(w_q)", core)
        self.assertIn("atx_stack", core)
        self.assertIn("((opcode != OP_VLM) || branch_take)", core)
        self.assertIn("extracode_req_o = decode.extracode && izop_o", core)
        self.assertIn("halted_q <= 1'b1;", core)
        self.assertIn("halted_o = halted_q;", core)
        for forbidden in ("import besm6_core", "Functional S7", "ExecuteGuest"):
            self.assertNotIn(forbidden, core)

    def test_documentation_keeps_conservative_status(self):
        doc = (ROOT / "docs" / "systemverilog-export.md").read_text(encoding="utf-8")
        self.assertIn("verified=false", doc)
        self.assertIn("hardwareOsBootProven=false", doc)
        self.assertIn("timingStatus=unknown", doc)
        self.assertIn("38.4% → 38.4%", doc)


if __name__ == "__main__":
    unittest.main()
