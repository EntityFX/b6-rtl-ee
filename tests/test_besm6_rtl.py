"""Minimal RTL checks, including optional Icarus Verilog smoke/scenario runs.

The source checks run everywhere.  Simulation tests are skipped when no Icarus
Verilog executable is found; they never claim synthesis, timing or OS boot.

The CPU-side extracode boundary is checked separately from external services:
the core/extracode scenarios expect only a clean req/done bus, guest supervisor
vectors, local *74 halt and *60/*62/*66 traps; they instantiate no
math/print/media block.  A separate optional Icarus test builds the standalone
math service testbench (directed E50 014/017 and clock-policy vectors).
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"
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
    "extracode": "besm6_extracode.sv",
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


def find_iverilog() -> tuple[Path, Path] | None:
    """Return (iverilog, vvp) from PATH, IVERILOG_BIN or a local portable copy."""
    candidates = []
    env_bin = os.environ.get("IVERILOG_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    which = shutil.which("iverilog")
    if which:
        candidates.append(Path(which).parent)
    candidates += [
        Path(tempfile.gettempdir()) / "iverilog-portable" / "app" / "bin",
        Path("C:/iverilog/bin"),
    ]
    for directory in candidates:
        iverilog = directory / ("iverilog.exe" if os.name == "nt" else "iverilog")
        vvp = directory / ("vvp.exe" if os.name == "nt" else "vvp")
        if iverilog.is_file() and vvp.is_file():
            return iverilog, vvp
    return None


# A compact core harness generated from the test so no surrogate service block
# is added to sv/rtl.  It drives the clean extracode bus and checks CPU-side
# vector/trap/halt/result publication only.
EXTRACODE_TB = r"""
module besm6_ext_tb;
  logic clk = 1'b0;
  logic rst = 1'b1;

  logic        boot_load;
  logic [14:0] boot_k;
  logic        boot_h;
  logic        clear;
  logic        privileged;
  logic        phase_fetch;
  logic        fetch_valid;
  logic [47:0] fetch_data;
  logic        fault;
  logic        completion_held;

  logic        mem_req;
  logic        mem_write;
  logic [14:0] mem_addr;
  logic [47:0] mem_wdata;
  logic        mem_ready;
  logic [47:0] mem_rdata;
  logic [49:0] store_word;
  logic [399:0] store_buffer_flat;

  logic        ext_req;
  logic [6:0]  ext_opcode;
  logic [14:0] ext_ea;
  logic [14:0] ext_m14;
  logic [47:0] ext_a_abi;
  logic        ext_done_i;
  logic [47:0] ext_a_i;
  logic        ext_a_we_i;
  logic [5:0]  ext_r_i;
  logic        ext_r_we_i;
  logic        ext_halt_i;
  logic        ext_trap_i;
  logic        ext_vector_mode;
  logic        ext_busy;
  logic        ext_done;
  logic        ext_vector_valid;
  logic [8:0]  ext_vector_addr;
  logic        ext_supervisor;
  logic        ext_privileged;
  logic [14:0] ext_return_k;
  logic        ext_return_h;

  logic        extracode_req;

  logic [14:0] fetch_addr;
  logic [6:0]  opcode;
  logic [1:0]  stage;
  logic        rpk, pvr, spop, izop, retire, hold;
  logic        valid, unsupported, trap, halted;
  logic [63:0] retired;
  logic [47:0] a, y;
  logic [5:0]  r;
  logic [14:0] k, c, ea, effective_addr;
  logic        h, c_active;
  logic [224:0] m_flat;
  logic [14:0] m14_obs;
  logic [14:0] req_ea, req_c;
  logic [6:0]  req_op;
  logic        req_cap;

  logic [47:0] mem [0:1023];
  integer i;
  integer scen;
  integer cycles;
  logic vec_seen, req_seen, done_seen, halt_seen, trap_seen, sup_seen;

  assign fetch_data = mem[fetch_addr];
  assign mem_rdata = mem[mem_addr];
  assign mem_ready = 1'b1;
  assign m14_obs = m_flat[195 +: 15];

  always #5 clk = ~clk;

  always_ff @(posedge clk) begin
    if (!rst && mem_req && mem_write) mem[mem_addr] <= mem_wdata;
  end

  // External service wrapper stand-in: no service semantics, only the req/done
  // protocol and explicit A/R results.  Halt/trap stay deasserted here.
  always_ff @(posedge clk) begin
    if (rst) begin
      ext_done_i <= 1'b0;
      ext_a_i <= 48'd0;
      ext_a_we_i <= 1'b0;
      ext_r_i <= 6'd0;
      ext_r_we_i <= 1'b0;
    end else if (ext_req && !ext_done_i) begin
      ext_done_i <= 1'b1;
      ext_a_i <= 48'h1234;
      ext_a_we_i <= 1'b1;
      ext_r_i <= 6'd5;
      ext_r_we_i <= 1'b1;
    end else if (ext_done_i) begin
      ext_done_i <= 1'b0;
      ext_a_we_i <= 1'b0;
      ext_r_we_i <= 1'b0;
    end
  end

  always_ff @(posedge clk) begin
    if (rst) begin
      vec_seen <= 1'b0;
      req_seen <= 1'b0;
      done_seen <= 1'b0;
      halt_seen <= 1'b0;
      trap_seen <= 1'b0;
      sup_seen <= 1'b0;
    end else begin
      if (ext_vector_valid) vec_seen <= 1'b1;
      if (ext_req) req_seen <= 1'b1;
      if (ext_done) done_seen <= 1'b1;
      if (halted) halt_seen <= 1'b1;
      if (trap) trap_seen <= 1'b1;
      if (ext_supervisor) sup_seen <= 1'b1;
    end
  end

  // Capture the first extracode request address and the C/ApplyC state that
  // produced it (scenario 8 checks 033 4155 + C=016 -> EA 0o4173).
  always_ff @(posedge clk) begin
    if (rst) begin
      req_ea  <= 15'd0;
      req_op  <= 7'd0;
      req_c   <= 15'd0;
      req_cap <= 1'b0;
    end else if ((ext_req || ext_vector_valid) && !req_cap) begin
      req_ea  <= ext_ea;
      req_op  <= ext_opcode;
      req_c   <= c;
      req_cap <= 1'b1;
    end
  end

  besm6_core dut (
    .clk(clk),
    .rst(rst),
    .boot_load_i(boot_load),
    .boot_k_i(boot_k),
    .boot_h_i(boot_h),
    .clear_i(clear),
    .privileged_i(privileged),
    .phase_fetch_i(phase_fetch),
    .fetch_valid_i(fetch_valid),
    .fetch_data_i(fetch_data),
    .fault_i(fault),
    .completion_held_i(completion_held),
    .ext_mem_ready_i(mem_ready),
    .ext_mem_rdata_i(mem_rdata),
    .mem_req_o(mem_req),
    .mem_write_o(mem_write),
    .mem_addr_o(mem_addr),
    .mem_wdata_o(mem_wdata),
    .store_word_o(store_word),
    .store_buffer_flat_o(store_buffer_flat),
    .ext_req_o(ext_req),
    .ext_opcode_o(ext_opcode),
    .ext_ea_o(ext_ea),
    .ext_m14_o(ext_m14),
    .ext_a_o(ext_a_abi),
    .ext_done_i(ext_done_i),
    .ext_a_i(ext_a_i),
    .ext_a_we_i(ext_a_we_i),
    .ext_r_i(ext_r_i),
    .ext_r_we_i(ext_r_we_i),
    .ext_halt_i(ext_halt_i),
    .ext_trap_i(ext_trap_i),
    .ext_vector_i(ext_vector_mode),
    .ext_busy_o(ext_busy),
    .ext_done_o(ext_done),
    .ext_vector_valid_o(ext_vector_valid),
    .ext_vector_addr_o(ext_vector_addr),
    .ext_supervisor_o(ext_supervisor),
    .ext_privileged_o(ext_privileged),
    .ext_return_k_o(ext_return_k),
    .ext_return_h_o(ext_return_h),
    .extracode_req_o(extracode_req),
    .extracode_done_i(1'b0),
    .extracode_result_i(48'd0),
    .fetch_addr_o(fetch_addr),
    .opcode_o(opcode),
    .stage_o(stage),
    .rpk_o(rpk),
    .pvr_o(pvr),
    .spop_o(spop),
    .izop_o(izop),
    .retire_o(retire),
    .hold_o(hold),
    .valid_o(valid),
    .unsupported_o(unsupported),
    .trap_o(trap),
    .halted_o(halted),
    .retired_o(retired),
    .a_o(a),
    .y_o(y),
    .r_o(r),
    .k_o(k),
    .h_o(h),
    .c_o(c),
    .c_active_o(c_active),
    .ea_o(ea),
    .effective_addr_o(effective_addr),
    .m_flat_o(m_flat)
  );

  initial begin
    for (i = 0; i < 1024; i = i + 1) mem[i] = 48'd0;
    scen = 0;
    $value$plusargs("SCEN=%d", scen);

    boot_load = 1'b0;
    boot_k = 15'o1000;
    boot_h = 1'b0;
    clear = 1'b0;
    privileged = 1'b0;
    phase_fetch = 1'b1;
    fetch_valid = 1'b0;
    fault = 1'b0;
    completion_held = 1'b0;
    ext_done_i = 1'b0;
    ext_a_i = 48'd0;
    ext_a_we_i = 1'b0;
    ext_r_i = 6'd0;
    ext_r_we_i = 1'b0;
    ext_halt_i = 1'b0;
    ext_trap_i = 1'b0;
    ext_vector_mode = 1'b0;
    cycles = 0;

    case (scen)
      0: begin  // *64 -> guest vector 0x174
        mem[15'h200] = {24'h034202, 24'h0D8000};
        mem[15'h174] = {24'h0D8000, 24'h000000};
        ext_vector_mode = 1'b1;
      end
      1: begin  // *64 -> external req/done and A/R publication
        mem[15'h200] = {24'h034202, 24'h000000};
        mem[15'h201] = {24'h0D8000, 24'h000000};
      end
      2: begin  // *60 explicit reserved trap
        mem[15'h200] = {24'h030000, 24'h000000};
      end
      3: begin  // *74 ABI halt
        mem[15'h200] = {24'h03C000, 24'h000000};
      end
      4: begin  // *20 -> fixed 0x170 vector
        mem[15'h200] = {24'h080000, 24'h0D8000};
        mem[15'h170] = {24'h0D8000, 24'h000000};
        ext_vector_mode = 1'b1;
      end
      5: begin  // *21 -> fixed 0x171 vector
        mem[15'h200] = {24'h088000, 24'h0D8000};
        mem[15'h171] = {24'h0D8000, 24'h000000};
        ext_vector_mode = 1'b1;
      end
      6: begin  // external trap terminal
        mem[15'h200] = {24'h034202, 24'h0D8000};
        ext_trap_i = 1'b1;
      end
      7: begin  // external halt terminal
        mem[15'h200] = {24'h034202, 24'h0D8000};
        ext_halt_i = 1'b1;
      end
      8: begin  // 033 4155 with C=016/ApplyC from UTC -> EA 0o4173
        privileged = 1'b1;
        mem[15'h200] = {24'h09000E, 24'h01B86D};  // UTC 016 ; 033 4155
        mem[15'h201] = {24'h0D8000, 24'h000000};  // STOP
        mem[15'h15B] = {24'h0D8000, 24'h000000};  // 0o140 + 033 vector
        mem[15'h173] = {24'h0D8000, 24'h000000};
      end
      default: begin
        mem[15'h200] = {24'h03C000, 24'h0D8000};
      end
    endcase

    repeat (3) @(posedge clk);
    rst = 1'b0;

    boot_load = 1'b1;
    @(posedge clk);
    boot_load = 1'b0;
    fetch_valid = 1'b1;

    while (!halted && cycles < 200) begin
      @(posedge clk);
      cycles = cycles + 1;
    end

    $display("EXT_SCEN=%0d HALT=%0d TRAP=%0d UNSUP=%0d VEC_SEEN=%0d REQ_SEEN=%0d DONE_SEEN=%0d HALT_SEEN=%0d TRAP_SEEN=%0d SUP_SEEN=%0d K=%0o H=%0d A=%h R=%h M14=%0o RET=%0d VEC=%0o REQ_EA=%05o REQ_OP=%03o REQ_C=%05o REQ_CAP=%0d",
             scen, halted, trap, unsupported, vec_seen, req_seen, done_seen,
             halt_seen, trap_seen, sup_seen, k, h, a, r, m14_obs, retired,
             {6'b0, ext_vector_addr}, req_ea, req_op, req_c, req_cap);
    $finish;
  end
endmodule
"""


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
            "besm6_arch_regs", "besm6_memory_if", "besm6_control",
            "besm6_extracode", "besm6_core",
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

    def test_opcode_table_and_decoder_outputs(self):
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
        self.assertIn("unsupported_o = 1'b1", self.sources["decoder"])
        self.assertIn("extracode_o = 1'b1", self.sources["decoder"])
        for port in ("valid_o", "trap_o", "halted_o", "write_memory_o",
                     "write_m_o", "write_c_o", "branch_o", "alu_op_o",
                     "m_source_o", "y_source_o"):
            self.assertIn(port, self.sources["decoder"])
        self.assertNotIn("typedef struct packed", self.sources["package"])

    def test_instance_port_names_match_module_declarations(self):
        modules = {}
        for key in ("decoder", "alu", "address", "regs", "memory", "control",
                    "extracode", "core"):
            text = self.sources[key]
            # Line comments can contain ');' (for example the PSW bit note
            # "(15'h200F, bit 13 set);").  Strip them *before* locating the
            # module header, otherwise the non-greedy match stops inside the
            # comment and silently truncates the port list.
            text = re.sub(r"//[^\n]*", "", text)
            match = re.search(r"module\s+(\w+)\s*\((.*?)\);", text, re.S)
            self.assertIsNotNone(match, key)
            body = re.sub(r"//.*", "", match.group(2))
            ports = set()
            for item in body.split(","):
                item = item.strip()
                if not item:
                    continue
                # Strip ANSI default values such as ``= 1'b0``.
                item = item.split("=")[0].strip()
                name = re.search(r"(\w+)\s*(?:\[[^\]]*\])?\s*$", item)
                self.assertIsNotNone(name, f"cannot parse port: {item}")
                ports.add(name.group(1))
            modules[match.group(1)] = ports

        instances = re.findall(r"(besm6_\w+)\s+(\w+)\s*\((.*?)\);",
                               self.sources["core"], re.S)
        self.assertEqual(len(instances), 7)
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
        self.assertIn("c_active_i ? c_i : 15'd0", address)
        self.assertIn("ea_field_i + selected_m + deferred", address)

        regs = self.sources["regs"]
        self.assertIn("always_ff @(posedge clk or posedge rst)", regs)
        self.assertIn("end else if (clear_i) begin", regs)
        self.assertIn("if (retire_i) begin", regs)
        self.assertIn("if (branch_take_i) begin", regs)
        self.assertIn("m_q[m_write_addr_i] <= m_next_i;", regs)
        self.assertIn("C/M16 is one cell", regs)
        self.assertIn("M0 has no storage", regs)
        self.assertIn("output logic [224:0]             m_flat_o", regs)

        memory = self.sources["memory"]
        self.assertIn("assign ready_o = req_i && ext_ready_i;", memory)
        self.assertIn("output logic [399:0]             store_buffer_flat_o", memory)
        self.assertIn("for (int i = 0; i < STORE_COUNT; i++)", memory)

    def test_control_and_core_keep_fetch_execute_boundary(self):
        control = self.sources["control"]
        for phase in ("ST_IDLE", "ST_PREPARED", "ST_ACTIVE", "ST_COMPLETE"):
            self.assertIn(phase, control)
        self.assertIn("spop_o && mem_ready_i", control)
        self.assertIn("!ext_busy_i", control)
        self.assertIn("ext_busy_i", control)
        self.assertIn("retired_o + 64'd1", control)
        self.assertIn("clear > retire > pvr > spop > izop > stay", control)

        core = self.sources["core"]
        for instance in ("besm6_decoder u_decoder",
                         "besm6_address_unit u_address",
                         "besm6_extracode u_extracode",
                         "besm6_control u_control",
                         "besm6_memory_if u_memory",
                         "besm6_alu u_alu",
                         "besm6_arch_regs u_regs"):
            self.assertIn(instance, core)
        self.assertIn("half_word = (stage_o == ST_IDLE) ? fetch_half : w_q;", core)
        self.assertIn("boot_load_i", core)
        self.assertIn(".w_i(fetch_half)", core)
        self.assertIn(".w_o(w_q)", core)
        self.assertIn("atx_stack", core)
        self.assertIn("((opcode != OP_VLM) || branch_take)", core)
        self.assertIn("ext_start = izop_o && d_extracode", core)
        self.assertIn("ext_req_o = ext_req", core)
        self.assertIn("branch_take_final", core)
        self.assertIn("ext_vector_addr", core)
        self.assertIn("ext_privileged_o", core)
        self.assertIn("ext_a_we", core)
        self.assertIn("ext_r_we", core)
        self.assertIn("ext_m14_o", core)
        self.assertIn("ext_halt", core)
        self.assertIn("ext_trap", core)
        self.assertIn("ext_unsupported", core)
        self.assertIn("halted_q <= 1'b1;", core)
        self.assertIn("halted_o = halted_q;", core)
        for forbidden in ("import besm6_core", "Functional S7", "ExecuteGuest",
                          "besm6_math", "besm6_print", "besm6_media",
                          "_system_extracode", "116888", "12273"):
            self.assertNotIn(forbidden, core)

    def test_extracode_boundary_is_cpu_side_only(self):
        ex = self.sources["extracode"]
        for token in (
            "OP_S74", "OP_S60", "OP_S62", "OP_S66", "OP_S20", "OP_S21",
            "OP_IJ", "OP_MOD", "OP_EXT", "OP_S33", "OP_S46", "OP_S47",
            "EX_VECTOR_BASE", "EX_VECTOR_20", "EX_VECTOR_21",
            "EX_IDLE", "EX_REQ", "EX_DONE", "m14_we_o", "return_k_o",
            "vector_valid_o", "supervisor_o", "privileged_o",
            "halt_o", "trap_o", "unsupported_o",
        ):
            self.assertIn(token, ex)
        self.assertIn(
            "assign done_o = (state_q == EX_DONE) && !halt_q && !trap_q && !unsup_q;",
            ex)
        # No local service table, math/print/media block or memory service.
        for forbidden in ("mem_req_o", "mem_write_o", "_system_extracode",
                          "HostedMath", "block_io", "116888", "12273",
                          "besm6_math", "besm6_print", "besm6_media"):
            self.assertNotIn(forbidden, ex)

    def test_optional_icarus_smoke_run(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        vvp_file = Path(tempfile.gettempdir()) / "besm6_rtl_smoke.vvp"
        sources = [RTL / name for name in MODULE_FILES.values()]
        sources += [TB / "besm6_ram.sv", TB / "besm6_tb.sv"]
        compile_run = [
            str(iverilog), "-g2012", "-s", "besm6_tb",
            "-I", str(RTL), "-o", str(vvp_file), *map(str, sources)
        ]
        compiled = subprocess.run(compile_run, cwd=ROOT, capture_output=True,
                                  text=True)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)
        outputs = {}
        for fixture, expected, retired in (
            ("smoke.mem", "A=123456789abc", 3),
            # *64 is a left-half extracode and consumes the whole word in C#;
            # the STOP in the next word is therefore the second instruction.
            ("hello.mem", "A=000000000000", 2),
            # CPU store to address 0 must be ignored by the external RAM.
            ("zero.mem", "A=123456789abc", 3),
        ):
            run = subprocess.run(
                [str(vvp), str(vvp_file),
                 f"+MEM=sv/tb/fixtures/{fixture}"],
                cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            outputs[fixture] = run.stdout
            self.assertIn("RTL_HALT", run.stdout)
            self.assertIn(f"retired={retired}", run.stdout)
            self.assertIn("K=1001 H=1", run.stdout)
            self.assertIn(expected, run.stdout)
        self.assertIn("MEM1=123456789abc", outputs["smoke.mem"])
        self.assertIn("MEM0=000000000000", outputs["zero.mem"])
        self.assertIn("MEM1=000000000000", outputs["zero.mem"])

    def test_optional_icarus_extracode_scenarios(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_ext_"))
        tb_file = tmp / "besm6_ext_tb.sv"
        tb_file.write_text(EXTRACODE_TB, encoding="utf-8")
        vvp_file = tmp / "besm6_ext_tb.vvp"
        sources = [RTL / name for name in MODULE_FILES.values()] + [tb_file]
        compile_run = [
            str(iverilog), "-g2012", "-s", "besm6_ext_tb",
            "-I", str(RTL), "-o", str(vvp_file), *map(str, sources)
        ]
        compiled = subprocess.run(compile_run, cwd=ROOT, capture_output=True,
                                  text=True)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)

        expected = {
            0: ("VEC_SEEN=1", "K=564 H=1", "TRAP=0", "REQ_SEEN=0"),
            1: ("REQ_SEEN=1", "DONE_SEEN=1", "K=1001 H=1",
                "A=000000001234", "R=05", "M14=1002", "TRAP=0"),
            # A left-half extracode consumes the whole word, so K already
            # points at the next word even for trap/halt terminals.
            2: ("TRAP=1", "K=1001 H=0", "REQ_SEEN=0"),
            3: ("HALT=1", "TRAP=0", "K=1001 H=0", "RET=1"),
            4: ("VEC_SEEN=1", "K=560 H=1", "SUP_SEEN=1"),
            5: ("VEC_SEEN=1", "K=561 H=1", "SUP_SEEN=1"),
            6: ("TRAP=1", "DONE_SEEN=0", "K=1001 H=0", "REQ_SEEN=1"),
            7: ("HALT=1", "TRAP=0", "DONE_SEEN=0", "K=1001 H=0",
                "REQ_SEEN=1"),
            # C# ModifiedInstructionAddress: 033 4155 with C=016/ApplyC
            # presents EA 0o4173 to the native I/O side.
            8: ("VEC_SEEN=1", "SUP_SEEN=1", "TRAP=0",
                "REQ_EA=04173", "REQ_OP=033", "REQ_C=00016", "REQ_CAP=1"),
        }
        for scen, fragments in expected.items():
            run = subprocess.run(
                [str(vvp), str(vvp_file), f"+SCEN={scen}"],
                cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn(f"EXT_SCEN={scen}", run.stdout)
            self.assertIn("HALT=1", run.stdout)
            for fragment in fragments:
                self.assertIn(fragment, run.stdout,
                              f"scenario {scen}: missing {fragment}\n"
                              f"{run.stdout}")

    def test_media_e57_assign_takes_unit_from_m13(self):
        """E57 ASSIGN must follow HostedStorageService.Files.cs M[13]."""
        media = (RTL / "besm6_media.sv").read_text(encoding="utf-8")
        media += "\n" + "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted((RTL / "services" / "media").glob("*.svh"))
        )
        self.assertIn("input  logic [224:0] m_flat_i = 225'd0", media)
        self.assertIn("function automatic logic [47:0] m_at", media)
        self.assertIn("m_at(m_flat_i, 13) & 7'h7F", media)
        self.assertIn("e57_m13_unit < DISK_BASE || e57_m13_unit > DISK_LAST",
                      media)
        self.assertIn("disk_unit_q  <= e57_m13_unit", media)
        self.assertIn("a_q          <= {41'd0, e57_m13_unit}", media)

    def test_media_synthesizable_path_has_no_simulation_preload(self):
        """Default besm6_media must have no arrays, initial/$readmemh/plusargs."""
        media = (RTL / "besm6_media.sv").read_text(encoding="utf-8")
        sim_mem = (TB / "besm6_media_mem_sim.sv").read_text(encoding="utf-8")
        tb = (TB / "besm6_media_tb.sv").read_text(encoding="utf-8")

        # The large inferred drum/disk registers are gone from the RTL.
        for token in ("drum_mem", "disk_mem", "$readmemh", "$fopen",
                      "$fwrite"):
            self.assertNotIn(token, media,
                             f"media storage/preload token remained: {token}")
        self.assertNotRegex(media, r"\b\w+\s*\[0:[^\]]+\]\s*;",
                            "unexpected unpacked array in synthesizable media")
        # The explicit external memory port is present with the required map.
        for port in ("mem_rd_req_o", "mem_rd_addr_o", "mem_rd_ready_i",
                     "mem_rd_rdata_i", "mem_rd_error_i",
                     "mem_wr_req_o", "mem_wr_addr_o", "mem_wr_wdata_o",
                     "mem_wr_ready_i", "mem_wr_error_i",
                     "localparam logic [20:0] DISK_BASE_ADDR",
                     "localparam logic [20:0] MEDIA_WORDS"):
            self.assertIn(port, media)

        # Only the small attachment-config plusargs stay behind the guard.
        head, guard, rest = media.partition("`ifdef BESM6_SIM_PRELOAD")
        self.assertTrue(guard, "missing guarded BESM6_SIM_PRELOAD block")
        body, guard_end, tail = rest.partition("`endif")
        self.assertTrue(guard_end, "unterminated BESM6_SIM_PRELOAD block")
        code = "\n".join(line.split("//", 1)[0]
                         for line in (head + tail).splitlines())
        for token in ("initial", "$readmemh", "$value$plusargs",
                      "$fopen", "$fwrite", "$display"):
            self.assertNotIn(token, code,
                             f"simulation-only token outside the guard: {token}")
        self.assertIn("$value$plusargs", body)
        self.assertIn("DISK_UNIT=%d", body)
        self.assertIn("MAP_DRUM=%d", body)
        self.assertNotIn("$readmemh", body)
        self.assertNotIn("drum_mem", body)

        # The simulation backing store/preload lives in the new TB model.
        self.assertIn("$readmemh", sim_mem)
        self.assertIn("$value$plusargs", sim_mem)
        self.assertIn("initial", sim_mem)
        self.assertIn("besm6_media_mem_sim u_media_mem", tb)
        self.assertIn("BESM6_SIM_PRELOAD", tb)

    def test_documentation_keeps_conservative_status(self):
        doc = (ROOT / "docs" / "rtl-status.md").read_text(encoding="utf-8")
        self.assertIn("verified=false", doc)
        self.assertIn("hardwareOsBootProven=false", doc)
        self.assertIn("timingStatus=unknown", doc)
        self.assertIn("не закрыт", doc)


class TestMathServiceIcarus(unittest.TestCase):
    """Directed E50 014/017 register-index and clock-policy vectors."""

    def test_math_testbench(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_math_"))
        vvp_file = tmp / "tb_besm6_math.vvp"
        sources = [RTL / "besm6_math.sv", TB / "tb_besm6_math.sv"]
        cmd = [str(iverilog), "-g2012", "-I", str(RTL), "-s", "tb_besm6_math",
               "-o", str(vvp_file), *map(str, sources)]
        compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True,
                                  text=True)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)
        run = subprocess.run([str(vvp), str(vvp_file)], cwd=ROOT,
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("TB_BESM6_MATH PASS", run.stdout)
        self.assertNotIn("FAIL", run.stdout)


if __name__ == "__main__":
    unittest.main()
