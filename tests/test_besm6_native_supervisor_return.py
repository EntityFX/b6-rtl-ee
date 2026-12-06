"""Directed tests for the native guest supervisor return ABI.

The C# reference (``SupervisorControl.ReturnFromInterrupt``) implements the
guest ``IJ`` instruction as a supervisor return:

* ``reg & 7 == 2`` restores ``K`` from saved M26 (extracode return word);
* ``reg & 7 == 3`` restores ``K`` from saved M27 (interrupt return word);
* every other selector restores ``K = 0``;
* ``H`` and ``ApplyC`` come from saved M23 bits 8 and 4;
* ``Mode`` comes from saved M23 bits 3:2;
* the M17 address controls come from saved M23 bits 10/1/0;
* C is not part of M23 and is deliberately left unchanged;
* the saved privilege bit is restored by the supervisor policy block.

This test drives two independent scenarios:

1. ``besm6_soc_monsys_top`` in native profile: a guest ``*63`` transfers to
   vector 0x173.  The handler executes ``IJ reg=2`` and must return to the
   saved M26 word, not to a fabricated branch target.  The continuation then
   stores a sentinel, proving real post-return execution.  The test also checks
   the saved M23/M26/status values and that the supervisor privilege bit rises
   on entry and falls on return.
2. ``besm6_cpu_top``: a pending external interrupt is accepted at the boundary
   after a ``UTC`` that installed C/ApplyC.  The handler executes ``IJ reg=3``
   and must restore K/H/ApplyC/mode/flags/privilege from M27/M23.

No native MONSYS OS job is claimed here.  The hosted profile defaults and the
existing hosted MONSYS path are untouched.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
MONSYS_TOP = RTL / "besm6_soc_monsys_top.sv"


def find_iverilog():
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


def compile_run(iverilog, vvp, sources, top, out_path):
    cmd = [str(iverilog), "-g2012", "-s", top, "-I", str(RTL),
           "-o", str(out_path), *map(str, sources)]
    compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                              timeout=300)
    if compiled.returncode != 0:
        raise AssertionError(compiled.stdout + compiled.stderr)
    run = subprocess.run([str(vvp), str(out_path)], cwd=ROOT,
                         capture_output=True, text=True, timeout=300)
    if run.returncode != 0:
        raise AssertionError(run.stdout + run.stderr)
    return run.stdout + run.stderr


# Same minimal media device-side stub used by the existing native dispatch
# gate.  These scenarios never enter a media extracode.
MEDIA_STUB = r"""
module besm6_media (
  input  logic        clk,
  input  logic        rst,
  input  logic        clear_i,
  input  logic        start_i,
  input  logic [6:0]  opcode_i,
  input  logic [14:0] ea_i,
  input  logic [14:0] m14_i,
  input  logic [47:0] a_i,
  input  logic [5:0]  r_i,
  input  logic [224:0] m_flat_i,
  output logic        busy_o,
  output logic        done_o,
  output logic [47:0] a_o,
  output logic        a_we_o,
  output logic [47:0] y_o,
  output logic        y_we_o,
  output logic [5:0]  r_o,
  output logic        r_we_o,
  output logic [14:0] m14_o,
  output logic        m14_we_o,
  output logic        halt_o,
  output logic        trap_o,
  output logic        unsupported_o,
  output logic [7:0]  char_o,
  output logic        char_we_o,
  output logic        mem_req_o,
  output logic        mem_write_o,
  output logic [14:0] mem_addr_o,
  output logic [47:0] mem_wdata_o,
  input  logic [47:0] mem_rdata_i,
  input  logic        mem_ready_i,
  input  logic        media_config_we_i,
  input  logic [5:0]  media_unit_i,
  input  logic [47:0] media_tape_id_i,
  input  logic        media_present_i,
  input  logic        media_writable_i,
  output logic        volume_query_req_o,
  output logic [1:0]  volume_query_index_o,
  input  logic        volume_query_ack_i,
  input  logic [47:0] volume_query_id_i,
  input  logic        volume_query_present_i,
  input  logic        volume_query_writable_i,
  output logic [1:0]  volume_attach_index_o,
  output logic [5:0]  volume_attach_unit_o,
  output logic        volume_attach_writable_o,
  output logic        file_req_o,
  output logic [1:0]  file_op_o,
  output logic [47:0] file_disc_o,
  output logic [47:0] file_name_o,
  output logic [5:0]  file_unit_o,
  output logic [28:0] file_index_o,
  output logic [13:0] file_zones_o,
  output logic        file_write_o,
  input  logic        file_ack_i,
  input  logic [28:0] file_offset_i,
  input  logic [5:0]  file_error_i,
  input  logic [1:0]  file_slot_i,
  input  logic        file_slot_valid_i,
  input  logic [8:0]  file_slot_zones_i,
  output logic        release_pulse_o,
  output logic [47:0] release_mask_o,
  output logic        attach_pulse_o,
  output logic [47:0] attach_mask_o,
  output logic [5:0]  attach_unit_o,
  output logic [1:0]  attach_slot_o,
  output logic        attach_writable_o,
  output logic [1:0]  attach_kind_o,
  output logic        attach_zero_o,
  input  logic [5:0]  media_probe_unit_i,
  output logic        media_probe_valid_o,
  output logic        media_probe_writable_o,
  output logic        media_probe_findable_o,
  output logic        media_probe_zero_o,
  output logic [1:0]  media_probe_slot_o,
  output logic [8:0]  media_probe_zones_o,
  output logic [47:0] media_probe_tape_id_o,
  output logic [31:0] media_valid_mask_o,
  output logic [31:0] media_writable_mask_o,
  output logic [31:0] media_findable_mask_o,
  output logic [2:0]  media_slot_owned_mask_o,
  output logic        mem_rd_req_o,
  output logic [20:0] mem_rd_addr_o,
  input  logic        mem_rd_ready_i,
  input  logic [47:0] mem_rd_rdata_i,
  input  logic        mem_rd_error_i,
  output logic        mem_wr_req_o,
  output logic [20:0] mem_wr_addr_o,
  output logic [47:0] mem_wr_wdata_o,
  input  logic        mem_wr_ready_i,
  input  logic        mem_wr_error_i
);
  assign busy_o = 1'b0;
  assign done_o = 1'b0;
  assign a_o = 48'd0;
  assign a_we_o = 1'b0;
  assign y_o = 48'd0;
  assign y_we_o = 1'b0;
  assign r_o = 6'd0;
  assign r_we_o = 1'b0;
  assign m14_o = 15'd0;
  assign m14_we_o = 1'b0;
  assign halt_o = 1'b0;
  assign trap_o = 1'b0;
  assign unsupported_o = 1'b0;
  assign char_o = 8'd0;
  assign char_we_o = 1'b0;
  assign mem_req_o = 1'b0;
  assign mem_write_o = 1'b0;
  assign mem_addr_o = 15'd0;
  assign mem_wdata_o = 48'd0;
  assign mem_rd_req_o = 1'b0;
  assign mem_rd_addr_o = 21'd0;
  assign mem_wr_req_o = 1'b0;
  assign mem_wr_addr_o = 21'd0;
  assign mem_wr_wdata_o = 48'd0;
endmodule
"""


SUPERVISOR_RETURN_TB = r"""module besm6_native_sup_soc_case (
  input  logic clk,
  input  logic rst,
  output logic halted_o,
  output logic trap_o,
  output logic unsupported_o,
  output logic [1:0]  mode_o,
  output logic [14:0] saved_flags_o,
  output logic [14:0] m26_o,
  output logic [14:0] m27_o,
  output logic [14:0] status_o,
  output logic        privileged_o,
  output logic        saved_privileged_o,
  output logic        sup_ret_o,
  output logic [14:0] k_o,
  output logic        h_o,
  output logic [14:0] c_o,
  output logic        c_active_o
);
  logic        sram_req_o, sram_write_o;
  logic [14:0] sram_addr_o;
  logic [47:0] sram_wdata_o;
  logic [5:0]  sram_be_o;
  logic        sram_ready_i, sram_error_i;
  logic [47:0] sram_rdata_i;
  logic        sram_ready_q;
  logic        halt_s, trap_s, unsupported_s;
  logic        xc_service_s, xc_vector_valid_s;
  logic [8:0]  xc_vector_s;
  logic [47:0] mem [0:32767];
  integer i;

  assign halted_o      = halt_s;
  assign trap_o        = trap_s;
  assign unsupported_o = unsupported_s;

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      sram_ready_q <= 1'b0;
    else
      sram_ready_q <= sram_req_o;
  end
  assign sram_ready_i = sram_ready_q;
  assign sram_rdata_i = mem[sram_addr_o];
  assign sram_error_i = 1'b0;
  always_ff @(posedge clk) begin
    if (!rst && sram_req_o && sram_write_o && sram_ready_i)
      mem[sram_addr_o] <= sram_wdata_o;
  end

  besm6_soc_monsys_top dut (
    .clk(clk), .rst(rst),
    .boot_enable_i(1'b0),
    .profile_hosted_i(1'b0),
    .service_present_i({80{1'b1}}),
    .sram_req_o(sram_req_o), .sram_write_o(sram_write_o),
    .sram_addr_o(sram_addr_o), .sram_wdata_o(sram_wdata_o),
    .sram_be_o(sram_be_o), .sram_ready_i(sram_ready_i),
    .sram_rdata_i(sram_rdata_i), .sram_error_i(sram_error_i),
    .halt_o(halt_s), .trap_o(trap_s), .unsupported_o(unsupported_s),
    .a_o(), .r_o(), .k_o(k_o), .h_o(h_o), .c_o(c_o), .c_active_o(c_active_o),
    .sup_privileged_o(privileged_o),
    .sup_saved_privileged_o(saved_privileged_o),
    .sup_mode_o(mode_o),
    .sup_saved_flags_o(saved_flags_o),
    .sup_m26_o(m26_o),
    .sup_m27_o(m27_o),
    .sup_status_o(status_o),
    .sup_ret_o(sup_ret_o),
    .xc_service_o(xc_service_s),
    .xc_vector_valid_o(xc_vector_valid_s),
    .xc_vector_o(xc_vector_s)
  );

  initial begin
    for (i = 0; i < 32768; i = i + 1)
      mem[i] = 48'd0;
    #1;
    // Word 0: left UTC 0o1000 (C=0x200, ApplyC=1), right *63.
    // The *63 is in the right half, so M26 must become 0x201?  No: the
    // right half advances K to 0x001 and clears H, so M26 = 0x001.
    mem[15'h000] = {24'h090200, 24'h033000};
    // Continuation at the saved M26 word 0x001: XTA 0x301 / ATX 0x302.
    mem[15'h001] = {24'h008301, 24'h000302};
    // STOP at word 0x002.
    mem[15'h002] = {24'h0D8000, 24'h000000};
    // Guest handler: IJ reg=2 in the left half; the right half is skipped.
    mem[15'h173] = {24'h2D0000, 24'h000000};
    mem[15'h301] = 48'hDEADBEEF1234;
    mem[15'h302] = 48'd0;
  end
endmodule

module besm6_native_sup_irq_case (
  input  logic clk,
  input  logic rst,
  output logic halted_o,
  output logic trap_o,
  output logic [1:0]  mode_o,
  output logic [14:0] saved_flags_o,
  output logic [14:0] m26_o,
  output logic [14:0] m27_o,
  output logic [14:0] status_o,
  output logic        irq_supervisor_o,
  output logic        sup_ret_o,
  output logic [14:0] k_o,
  output logic        h_o,
  output logic [14:0] c_o,
  output logic        c_active_o,
  output logic        priv_eff_o,
  input  logic        irq_i
);
  logic [14:0] fetch_addr_o;
  logic        fetch_req_o;
  logic        fetch_ready_i;
  logic [47:0] fetch_data_i;
  logic        fetch_error_i;
  logic        mem_req_o, mem_write_o;
  logic [14:0] mem_addr_o;
  logic [47:0] mem_wdata_o;
  logic [5:0]  mem_be_o;
  logic [1:0]  mem_size_o;
  logic        mem_ready_i, mem_error_i;
  logic [47:0] mem_rdata_i;
  logic        xc_req_o;
  logic [6:0]  xc_opcode_o;
  logic [14:0] xc_ea_o, xc_m14_o;
  logic [47:0] xc_a_o;
  logic [5:0]  xc_r_o;
  logic [14:0] xc_return_k_o;
  logic        xc_return_h_o;
  logic        xc_supervisor_o, xc_privileged_o;
  logic        xc_done_i, xc_a_we_i, xc_r_we_i;
  logic [47:0] xc_a_i;
  logic [5:0]  xc_r_i;
  logic        xc_halt_i, xc_trap_i, xc_unsupported_i, xc_vector_i;
  logic [8:0]  irq_vector_i;
  logic        irq_ack_o;
  logic [14:0] irq_return_k_o;
  logic        irq_return_h_o;
  logic        dbg_arm_valid_i, dbg_fetch_armed_o, dbg_mem_armed_o;
  logic [14:0] dbg_arm_xfer_i, dbg_arm_watch_i, dbg_arm_cont_i;
  logic [1:0]  dbg_arm_mode_i, dbg_mode_o;
  logic [14:0] dbg_prev_abort_o, dbg_watch_addr_o, dbg_hit_cont_o;
  logic        dbg_hit_o;
  logic        commit_o, halt_o, unsupported_o, valid_o, hold_o;
  logic [63:0] retired_o;
  logic [6:0]  opcode_o;
  logic [1:0]  stage_o;
  logic [47:0] a_o, y_o;
  logic [5:0]  r_o;
  logic [14:0] ea_o, effective_addr_o;
  logic [224:0] m_flat_o;
  logic [47:0] mem [0:32767];
  integer i;
  logic boot_load_q;
  logic boot_done_q;

  assign halted_o = halt_o;
  assign fetch_data_i = mem[fetch_addr_o];
  assign mem_rdata_i  = mem[mem_addr_o];
  assign fetch_ready_i = 1'b1;
  assign fetch_error_i = 1'b0;
  assign mem_ready_i   = 1'b1;
  assign mem_error_i   = 1'b0;
  assign xc_done_i = 1'b0;
  assign xc_a_i = 48'd0;
  assign xc_a_we_i = 1'b0;
  assign xc_r_i = 6'd0;
  assign xc_r_we_i = 1'b0;
  assign xc_halt_i = 1'b0;
  assign xc_trap_i = 1'b0;
  assign xc_unsupported_i = 1'b0;
  assign xc_vector_i = 1'b0;
  assign irq_vector_i = 9'o501;  // 0x141
  assign dbg_arm_valid_i = 1'b0;
  assign dbg_arm_xfer_i = 15'd0;
  assign dbg_arm_mode_i = 2'd0;
  assign dbg_arm_watch_i = 15'd0;
  assign dbg_arm_cont_i = 15'd0;
  assign priv_eff_o = dut.u_core.privileged_eff;

  // One-cycle bootstrap K/H load at 0x200, matching the native IRQ test.
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      boot_load_q <= 1'b0;
      boot_done_q <= 1'b0;
    end else if (!boot_done_q) begin
      boot_load_q <= 1'b1;
      boot_done_q <= 1'b1;
    end else begin
      boot_load_q <= 1'b0;
    end
  end

  always_ff @(posedge clk) begin
    if (!rst && mem_req_o && mem_write_o && mem_ready_i)
      mem[mem_addr_o] <= mem_wdata_o;
  end

  besm6_cpu_top dut (
    .clk(clk), .rst(rst), .clear_i(1'b0), .privileged_i(1'b0),
    .boot_load_i(boot_load_q), .boot_k_i(15'o1000), .boot_h_i(1'b0),
    .fetch_addr_o(fetch_addr_o), .fetch_req_o(fetch_req_o),
    .fetch_ready_i(fetch_ready_i), .fetch_data_i(fetch_data_i),
    .fetch_error_i(fetch_error_i),
    .mem_req_o(mem_req_o), .mem_write_o(mem_write_o),
    .mem_addr_o(mem_addr_o), .mem_wdata_o(mem_wdata_o),
    .mem_be_o(mem_be_o), .mem_size_o(mem_size_o),
    .mem_ready_i(mem_ready_i), .mem_rdata_i(mem_rdata_i),
    .mem_error_i(mem_error_i),
    .xc_req_o(xc_req_o), .xc_opcode_o(xc_opcode_o),
    .xc_ea_o(xc_ea_o), .xc_m14_o(xc_m14_o), .xc_a_o(xc_a_o),
    .xc_r_o(xc_r_o), .xc_return_k_o(xc_return_k_o),
    .xc_return_h_o(xc_return_h_o), .xc_supervisor_o(xc_supervisor_o),
    .xc_privileged_o(xc_privileged_o),
    .xc_done_i(xc_done_i), .xc_a_i(xc_a_i), .xc_a_we_i(xc_a_we_i),
    .xc_r_i(xc_r_i), .xc_r_we_i(xc_r_we_i),
    .xc_halt_i(xc_halt_i), .xc_trap_i(xc_trap_i),
    .xc_unsupported_i(xc_unsupported_i), .xc_vector_i(xc_vector_i),
    .irq_i(irq_i), .irq_vector_i(irq_vector_i), .irq_ack_o(irq_ack_o),
    .irq_return_k_o(irq_return_k_o), .irq_return_h_o(irq_return_h_o),
    .irq_supervisor_o(irq_supervisor_o),
    .sup_mode_o(mode_o), .sup_saved_flags_o(saved_flags_o),
    .sup_m26_o(m26_o), .sup_m27_o(m27_o), .sup_status_o(status_o),
    .sup_ret_o(sup_ret_o),
    .dbg_arm_valid_i(dbg_arm_valid_i), .dbg_arm_xfer_i(dbg_arm_xfer_i),
    .dbg_arm_mode_i(dbg_arm_mode_i), .dbg_arm_watch_i(dbg_arm_watch_i),
    .dbg_arm_cont_i(dbg_arm_cont_i), .dbg_prev_abort_o(dbg_prev_abort_o),
    .dbg_fetch_armed_o(dbg_fetch_armed_o), .dbg_mem_armed_o(dbg_mem_armed_o),
    .dbg_mode_o(dbg_mode_o), .dbg_watch_addr_o(dbg_watch_addr_o),
    .dbg_hit_o(dbg_hit_o), .dbg_hit_cont_o(dbg_hit_cont_o),
    .commit_o(commit_o), .halt_o(halt_o), .trap_o(trap_o),
    .unsupported_o(unsupported_o), .valid_o(valid_o), .hold_o(hold_o),
    .retired_o(retired_o), .opcode_o(opcode_o), .stage_o(stage_o),
    .a_o(a_o), .y_o(y_o), .r_o(r_o), .k_o(k_o), .h_o(h_o),
    .c_o(c_o), .c_active_o(c_active_o), .ea_o(ea_o),
    .effective_addr_o(effective_addr_o), .m_flat_o(m_flat_o)
  );

  initial begin
    for (i = 0; i < 32768; i = i + 1)
      mem[i] = 48'd0;
    #1;
    // Word 0x200: UTC 0x200 installs C=0x200 and ApplyC=1; the right-half
    // UJ 0 with ApplyC then jumps back to 0x200 after the interrupt return.
    mem[15'h200] = {24'h090200, 24'h0C0000};
    // Interrupt handler at the fixed C# external vector 0x141: IJ reg=3.
    mem[15'h141] = {24'h3D0000, 24'h000000};
  end
endmodule

module besm6_native_sup_mmu_case (
  input  logic clk,
  input  logic rst,
  output logic halted_o,
  output logic trap_o,
  output logic unsupported_o,
  output logic [1:0]  mode_o,
  output logic [14:0] saved_flags_o,
  output logic [14:0] m26_o,
  output logic [14:0] m27_o,
  output logic [14:0] status_o,
  output logic        privileged_o,
  output logic        saved_privileged_o,
  output logic        sup_ret_o,
  output logic [14:0] k_o,
  output logic        h_o,
  output logic [14:0] c_o,
  output logic        c_active_o,
  output logic [14:0] mmu_fetch_paddr_o,
  output logic [14:0] mmu_data_paddr_o,
  output logic        mmu_fetch_fault_o,
  output logic        mmu_data_fault_o,
  output logic        mmu_fault_o
);
  logic        sram_req_o, sram_write_o;
  logic [14:0] sram_addr_o;
  logic [47:0] sram_wdata_o;
  logic [5:0]  sram_be_o;
  logic        sram_ready_i, sram_error_i;
  logic [47:0] sram_rdata_i;
  logic        sram_ready_q;
  logic        halt_s, trap_s, unsupported_s;
  logic        xc_service_s, xc_vector_valid_s;
  logic [8:0]  xc_vector_s;
  logic [47:0] mem [0:32767];
  integer i;
  logic        boot_hold_q;
  logic [1:0]  mmu_prog_q;
  logic        mmu_csr_we;
  logic [5:0]  mmu_csr_addr;
  logic [12:0] mmu_csr_wdata;

  assign halted_o      = halt_s;
  assign trap_o        = trap_s;
  assign unsupported_o = unsupported_s;

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      sram_ready_q <= 1'b0;
    else
      sram_ready_q <= sram_req_o;
  end
  assign sram_ready_i = sram_ready_q;
  assign sram_rdata_i = mem[sram_addr_o];
  assign sram_error_i = 1'b0;
  always_ff @(posedge clk) begin
    if (!rst && sram_req_o && sram_write_o && sram_ready_i)
      mem[sram_addr_o] <= sram_wdata_o;
  end

  // Hold the CPU at K=0 while programming page 0 as a one-page identity map
  // with a nonzero PPN (vaddr 0..1023 -> physical 0x400..0x7FF).  The program
  // below lives at the physical addresses, so successful execution proves the
  // native handler really went through the MMU.
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      boot_hold_q   <= 1'b1;
      mmu_prog_q    <= 2'd0;
      mmu_csr_we    <= 1'b0;
      mmu_csr_addr  <= 6'd0;
      mmu_csr_wdata <= 13'h0E01;
    end else if (mmu_prog_q < 2'd2) begin
      mmu_csr_we    <= 1'b1;
      mmu_csr_addr  <= 6'd0;
      mmu_csr_wdata <= 13'h0E01;  // ppn=1, R=W=X=1, supervisor=0
      mmu_prog_q    <= mmu_prog_q + 2'd1;
    end else begin
      mmu_csr_we  <= 1'b0;
      boot_hold_q <= 1'b0;
    end
  end

  besm6_soc_monsys_top dut (
    .clk(clk), .rst(rst),
    .boot_enable_i(1'b0),
    .boot_load_i(boot_hold_q),
    .boot_k_i(15'd0), .boot_h_i(1'b0),
    .mmu_bypass_i(1'b0),
    .mmu_supervisor_i(1'b0),
    .mmu_csr_we_i(mmu_csr_we),
    .mmu_csr_addr_i(mmu_csr_addr),
    .mmu_csr_wdata_i(mmu_csr_wdata),
    .mmu_rom_en_i(1'b0), .mmu_rom_base_i(6'd0), .mmu_rom_end_i(6'd0),
    .mmu_fetch_paddr_o(mmu_fetch_paddr_o),
    .mmu_data_paddr_o(mmu_data_paddr_o),
    .mmu_fetch_fault_o(mmu_fetch_fault_o),
    .mmu_data_fault_o(mmu_data_fault_o),
    .mmu_fault_o(mmu_fault_o),
    .profile_hosted_i(1'b0),
    .service_present_i({80{1'b1}}),
    .sram_req_o(sram_req_o), .sram_write_o(sram_write_o),
    .sram_addr_o(sram_addr_o), .sram_wdata_o(sram_wdata_o),
    .sram_be_o(sram_be_o), .sram_ready_i(sram_ready_i),
    .sram_rdata_i(sram_rdata_i), .sram_error_i(sram_error_i),
    .halt_o(halt_s), .trap_o(trap_s), .unsupported_o(unsupported_s),
    .a_o(), .r_o(), .k_o(k_o), .h_o(h_o), .c_o(c_o), .c_active_o(c_active_o),
    .sup_privileged_o(privileged_o),
    .sup_saved_privileged_o(saved_privileged_o),
    .sup_mode_o(mode_o),
    .sup_saved_flags_o(saved_flags_o),
    .sup_m26_o(m26_o),
    .sup_m27_o(m27_o),
    .sup_status_o(status_o),
    .sup_ret_o(sup_ret_o),
    .xc_service_o(xc_service_s),
    .xc_vector_valid_o(xc_vector_valid_s),
    .xc_vector_o(xc_vector_s)
  );

  initial begin
    for (i = 0; i < 32768; i = i + 1)
      mem[i] = 48'd0;
    #1;
    // Virtual page 0 maps to physical page 1 (ppn=1).  Place the identical
    // program at physical 0x400 + virtual address.
    mem[15'h400] = {24'h090200, 24'h033000};  // UTC 0x200 / *63
    mem[15'h401] = {24'h008301, 24'h000302};  // XTA 0x301 / ATX 0x302
    mem[15'h402] = {24'h0D8000, 24'h000000};  // STOP
    mem[15'h573] = {24'h2D0000, 24'h000000};  // IJ reg=2 at virtual 0x173
    mem[15'h701] = 48'hDEADBEEF1234;          // virtual 0x301
    mem[15'h702] = 48'd0;                     // virtual 0x302
  end
endmodule

module tb_besm6_native_supervisor_return;
  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  logic h0, t0, u0;
  logic [1:0] mode0;
  logic [14:0] sf0, m260, m270, st0, k0;
  logic hp0, hsp0, ret0, h0bit;
  logic [14:0] c0;
  logic ap0;
  logic h1, t1;
  logic [1:0] mode1;
  logic [14:0] sf1, m261, m271, st1, k1, c1;
  logic irqsup1, ret1, h1bit, ap1, pe1;
  logic irq_i;
  logic h2, t2, u2;
  logic [1:0] mode2;
  logic [14:0] sf2, m262, m272, st2, k2, c2;
  logic hp2, hsp2, ret2, h2bit, ap2;
  logic [14:0] mfp2, mdp2;
  logic mff2, mdf2, mmuf2;
  integer errors, guard, cycles;
  logic seen_handler0, seen_ret0, priv_ok0, status_ok0;
  logic seen_handler1, seen_ret1, priv_ok1, status_ok1;
  logic seen_handler2, seen_ret2, priv_ok2, status_ok2;
  logic saw_uj;
  logic phantom_seen;
  logic        ret1_d, post_seen1, post_h1, post_ap1, post_priv1;
  logic [1:0]  post_mode1;
  logic [14:0] post_k1, post_c1, post_status1;

  besm6_native_sup_soc_case soc (
    .clk(clk), .rst(rst), .halted_o(h0), .trap_o(t0), .unsupported_o(u0),
    .mode_o(mode0), .saved_flags_o(sf0), .m26_o(m260), .m27_o(m270),
    .status_o(st0), .privileged_o(hp0), .saved_privileged_o(hsp0),
    .sup_ret_o(ret0), .k_o(k0), .h_o(h0bit), .c_o(c0), .c_active_o(ap0));

  besm6_native_sup_irq_case irq (
    .clk(clk), .rst(rst), .halted_o(h1), .trap_o(t1),
    .mode_o(mode1), .saved_flags_o(sf1), .m26_o(m261), .m27_o(m271),
    .status_o(st1), .irq_supervisor_o(irqsup1), .sup_ret_o(ret1),
    .k_o(k1), .h_o(h1bit), .c_o(c1), .c_active_o(ap1),
    .priv_eff_o(pe1), .irq_i(irq_i));

  besm6_native_sup_mmu_case mmu (
    .clk(clk), .rst(rst), .halted_o(h2), .trap_o(t2), .unsupported_o(u2),
    .mode_o(mode2), .saved_flags_o(sf2), .m26_o(m262), .m27_o(m272),
    .status_o(st2), .privileged_o(hp2), .saved_privileged_o(hsp2),
    .sup_ret_o(ret2), .k_o(k2), .h_o(h2bit), .c_o(c2), .c_active_o(ap2),
    .mmu_fetch_paddr_o(mfp2), .mmu_data_paddr_o(mdp2),
    .mmu_fetch_fault_o(mff2), .mmu_data_fault_o(mdf2),
    .mmu_fault_o(mmuf2));

  task automatic chk(input logic cond, input string msg);
    if (!cond) begin
      errors = errors + 1;
      $display("NATIVE_SUP_RETURN_FAIL %s", msg);
    end
  endtask

  always_ff @(posedge clk) begin
    if (!rst) begin
      if (mode0 == 2'd1) begin
        seen_handler0 <= 1'b1;
        if (hp0 !== 1'b1) priv_ok0 <= 1'b0;
        if (st0 !== 15'h0403) status_ok0 <= 1'b0;
      end
      if (ret0) begin
        seen_ret0 <= 1'b1;
      end
      if (mode1 == 2'd2 || irqsup1) begin
        seen_handler1 <= 1'b1;
        if (pe1 !== 1'b1) priv_ok1 <= 1'b0;
        if (st1 !== 15'h0403) status_ok1 <= 1'b0;
      end
      ret1_d <= ret1;
      if (ret1_d) begin
        post_k1 <= k1;
        post_h1 <= h1bit;
        post_c1 <= c1;
        post_ap1 <= ap1;
        post_mode1 <= mode1;
        post_status1 <= st1;
        post_priv1 <= pe1;
        post_seen1 <= 1'b1;
      end
      if (ret1) begin
        seen_ret1 <= 1'b1;
      end
      if (mode2 == 2'd1) begin
        seen_handler2 <= 1'b1;
        if (hp2 !== 1'b1) priv_ok2 <= 1'b0;
        if (st2 !== 15'h0403) status_ok2 <= 1'b0;
      end
      if (ret2)
        seen_ret2 <= 1'b1;
      // The resumed right-half UJ at word 0x200 executes with the post-fetch
      // K=0x201/H=0.  Only accept it after the IJ return snapshot.
      if (post_seen1 && commit1 && opcode1 == 7'd72 &&
          k1 == 15'o1001 && h1bit == 1'b0)
        saw_uj <= 1'b1;
      // The first post-boot commit is the core's stale-W bootstrap boundary
      // at K=0x200/H=0.  Latch it so the test asserts the IRQ after that
      // boundary but before the real UTC 0x200 retires.
      if (commit1 && opcode1 == 7'd0)
        phantom_seen <= 1'b1;
    end
  end

  // The IRQ module's internal commit/opcode are not module ports; expose the
  // needed observations through a small hierarchical alias in the TB.
  logic        commit1;
  logic [6:0]  opcode1;
  assign commit1 = irq.dut.commit_o;
  assign opcode1 = irq.dut.opcode_o;

  always @(posedge clk) begin
    if (!rst && $test$plusargs("TRACE")) begin
      if (commit1)
        $display("IRQ_COMMIT K=%0o H=%0d op=%0d C=%h AP=%0d mode=%0d flags=%h irqsup=%0d",
                 k1,h1bit,opcode1,c1,ap1,mode1,sf1,irqsup1);
      if (ret1)
        $display("IRQ_RET K=%0o H=%0d C=%h AP=%0d mode=%0d flags=%h",
                 k1,h1bit,c1,ap1,mode1,sf1);
      if (irq_i || irq.dut.u_core.irq_pending_q ||
          irq.dut.irq_ack_o)
        $display("IRQ_STATE t=%0d irq=%0d lvl=%0d pend=%0d ack=%0d take=%0d block=%0d act=%0d",
                 cycles, irq_i,
                 irq.dut.u_core.irq_level_q,
                 irq.dut.u_core.irq_pending_q,
                 irq.dut.irq_ack_o,
                 irq.dut.u_core.irq_take,
                 irq.dut.u_core.irq_block,
                 irq.dut.u_core.irq_active_q);
    end
  end

  initial begin
    errors = 0;
    cycles = 0;
    seen_handler0 = 1'b0;
    seen_ret0 = 1'b0;
    seen_handler1 = 1'b0;
    seen_ret1 = 1'b0;
    seen_handler2 = 1'b0;
    seen_ret2 = 1'b0;
    priv_ok0 = 1'b1;
    status_ok0 = 1'b1;
    priv_ok1 = 1'b1;
    status_ok1 = 1'b1;
    priv_ok2 = 1'b1;
    status_ok2 = 1'b1;
    saw_uj = 1'b0;
    phantom_seen = 1'b0;
    ret1_d = 1'b0;
    post_seen1 = 1'b0;
    post_h1 = 1'b0;
    post_ap1 = 1'b0;
    post_priv1 = 1'b0;
    post_mode1 = 2'd0;
    post_k1 = 15'd0;
    post_c1 = 15'd0;
    post_status1 = 15'd0;
    irq_i = 1'b0;

    repeat (3) @(posedge clk);
    @(negedge clk);
    rst = 1'b0;
    // The core retires a stale bootstrap boundary at K=0x200/H=0 before the
    // real first instruction.  Wait it out, then set the pending cause while
    // the real UTC 0x200 is executing; it is accepted at that UTC's RETIRE.
    wait (phantom_seen);
    @(negedge clk);
    irq_i = 1'b1;
    @(negedge clk);
    @(negedge clk);
    irq_i = 1'b0;

    guard = 0;
    while (!(h0 || t0 || u0) && guard < 8000) begin
      @(posedge clk);
      guard = guard + 1;
    end
    // Give the IRQ loop time to enter, return and retire the resumed UJ.
    repeat (1200) begin
      @(posedge clk);
      if (saw_uj && seen_ret1) guard = guard + 1;
    end
    #1;
    $display("NATIVE_SUP_RETURN soc halted=%0d trap=%0d unsup=%0d mode=%0d saved=%h m26=%h m27=%h status=%h priv=%0d saved_priv=%0d ret=%0d K=%0o H=%0d C=%h ApplyC=%0d mem302=%h",
             h0,t0,u0,mode0,sf0,m260,m270,st0,hp0,hsp0,ret0,k0,h0bit,c0,ap0,
             soc.mem[15'h302]);
    $display("NATIVE_SUP_RETURN irq halted=%0d trap=%0d mode=%0d saved=%h m26=%h m27=%h status=%h irqsup=%0d ret=%0d K=%0o H=%0d C=%h ApplyC=%0d priv_eff=%0d",
             h1,t1,mode1,sf1,m261,m271,st1,irqsup1,ret1,k1,h1bit,c1,ap1,pe1);
    $display("NATIVE_SUP_RETURN post_ret seen=%0d mode=%0d status=%h K=%0o H=%0d C=%h ApplyC=%0d priv_eff=%0d",
             post_seen1,post_mode1,post_status1,post_k1,post_h1,post_c1,
             post_ap1,post_priv1);
    $display("NATIVE_SUP_RETURN mmu halted=%0d trap=%0d unsup=%0d mode=%0d saved=%h m26=%h m27=%h status=%h priv=%0d ret=%0d K=%0o H=%0d C=%h ApplyC=%0d mem702=%h mmu_fault=%0d fetch_fault=%0d data_fault=%0d",
             h2,t2,u2,mode2,sf2,m262,m272,st2,hp2,ret2,k2,h2bit,c2,ap2,
             mmu.mem[15'h702],mmuf2,mff2,mdf2);

    chk(h0 == 1'b1, "soc case must reach STOP");
    chk(t0 == 1'b0 && u0 == 1'b0, "soc case must not trap/unsupported");
    chk(seen_handler0 == 1'b1, "soc guest handler must execute in Extracode mode");
    chk(seen_ret0 == 1'b1, "soc IJ reg=2 must assert the return strobe");
    chk(priv_ok0 == 1'b1, "soc privilege must be high inside the handler");
    chk(status_ok0 == 1'b1, "soc entry must set M17 address controls 0x403");
    chk(soc.mem[15'h302] == 48'hDEADBEEF1234,
        "continuation after IJ reg=2 must execute and store the sentinel");
    chk(mode0 == 2'd0, "soc return must restore Mathematical mode");
    chk(st0 == 15'd0, "soc return must restore M17 address controls");
    chk(sf0 == 15'd0, "soc M23 must save the extracode entry flags");
    chk(m260 == 15'h001, "soc M26 must be the next word after *63");
    chk(m270 == 15'd0, "soc M27 stays zero without an interrupt");
    chk(hp0 == 1'b0, "soc return must restore the saved privilege 0");
    chk(hsp0 == 1'b0, "soc saved privilege must record the incoming 0");
    chk(ap0 == 1'b0, "soc IJ reg=2 must restore ApplyC=0");
    chk(c0 == 15'h200, "soc IJ must leave C unchanged");

    chk(t1 == 1'b0, "irq case must not trap");
    chk(seen_handler1 == 1'b1, "irq handler must execute in Interrupt mode");
    chk(seen_ret1 == 1'b1, "irq IJ reg=3 must assert the return strobe");
    chk(priv_ok1 == 1'b1, "irq handler must run supervisor-privileged");
    chk(status_ok1 == 1'b1, "irq entry must set M17 address controls 0x403");
    chk(sf1 == 15'h0110, "irq M23 must save ApplyC=1 and H=1");
    chk(m271 == 15'h200, "irq M27 must be the interrupted K");
    chk(m261 == 15'd0, "irq M26 stays zero without an extracode");
    chk(post_seen1 == 1'b1, "irq return snapshot must be captured");
    chk(post_mode1 == 2'd0, "irq return must restore Mathematical mode");
    chk(post_status1 == 15'd0, "irq return must restore M17 address controls");
    chk(post_k1 == 15'h200 && post_h1 == 1'b1,
        "irq IJ reg=3 must restore K=0x200 H=1");
    chk(post_ap1 == 1'b1, "irq IJ reg=3 must restore ApplyC=1");
    chk(post_c1 == 15'h200, "irq IJ must leave C unchanged");
    chk(irqsup1 == 1'b0, "irq return must leave Interrupt mode");
    chk(post_priv1 == 1'b0, "irq return must drop the supervisor privilege");
    chk(saw_uj == 1'b1, "the resumed ApplyC-modified UJ must execute");

    chk(h2 == 1'b1, "mmu case must reach STOP through translated pages");
    chk(t2 == 1'b0 && u2 == 1'b0, "mmu case must not trap/unsupported");
    chk(seen_handler2 == 1'b1, "mmu guest handler must execute in Extracode mode");
    chk(seen_ret2 == 1'b1, "mmu IJ reg=2 must assert the return strobe");
    chk(priv_ok2 == 1'b1, "mmu privilege must be high inside the handler");
    chk(status_ok2 == 1'b1, "mmu entry must set M17 address controls 0x403");
    chk(mmu.mem[15'h702] == 48'hDEADBEEF1234,
        "mmu continuation must store through the translated data page");
    chk(mode2 == 2'd0, "mmu return must restore Mathematical mode");
    chk(sf2 == 15'd0, "mmu M23 must save the extracode entry flags");
    chk(m262 == 15'h001, "mmu M26 must be the next virtual word after *63");
    chk(st2 == 15'd0, "mmu return must restore M17 address controls");
    chk(hp2 == 1'b0, "mmu return must restore the saved privilege 0");
    chk(ap2 == 1'b0, "mmu IJ reg=2 must restore ApplyC=0");
    chk(c2 == 15'h200, "mmu IJ must leave C unchanged");
    chk(mmuf2 == 1'b0 && mff2 == 1'b0 && mdf2 == 1'b0,
        "mmu mapped pages must not fault");

    if (errors == 0)
      $display("TB_BESM6_NATIVE_SUPERVISOR_RETURN PASS cycles=%0d", cycles);
    else
      $display("TB_BESM6_NATIVE_SUPERVISOR_RETURN FAIL errors=%0d", errors);
    $finish;
  end

  always @(posedge clk) begin
    if (!rst) cycles = cycles + 1;
  end

  initial begin
    repeat (30000) @(posedge clk);
    $display("TB_BESM6_NATIVE_SUPERVISOR_RETURN TIMEOUT h0=%0d h1=%0d K0=%0o K1=%0o",
             h0,h1,k0,k1);
    $finish;
  end
endmodule
"""


SOURCES = [
    RTL / "besm6_pkg.sv",
    RTL / "besm6_decoder.sv",
    RTL / "besm6_alu.sv",
    RTL / "besm6_address_unit.sv",
    RTL / "besm6_memory_if.sv",
    RTL / "besm6_control.sv",
    RTL / "besm6_arch_regs.sv",
    RTL / "besm6_extracode.sv",
    RTL / "besm6_core.sv",
    RTL / "besm6_cpu_top.sv",
    RTL / "besm6_boot_rom.sv",
    RTL / "besm6_boot_copy.sv",
    RTL / "besm6_bus.sv",
    RTL / "besm6_mem_controller.sv",
    RTL / "besm6_irq_ctrl.sv",
    RTL / "besm6_supervisor.sv",
    RTL / "besm6_mmu.sv",
    RTL / "besm6_math.sv",
    RTL / "besm6_print.sv",
    RTL / "besm6_rtc.sv", RTL / "besm6_xc_wrapper.sv",
    RTL / "besm6_periph_bridge.sv",
    RTL / "besm6_uart.sv",
    RTL / "besm6_timer.sv",
    RTL / "besm6_soc_complete_top.sv",
    MONSYS_TOP,
]


class NativeSupervisorReturnSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.regs = (RTL / "besm6_arch_regs.sv").read_text(encoding="utf-8")
        cls.core = (RTL / "besm6_core.sv").read_text(encoding="utf-8")
        cls.complete = (RTL / "besm6_soc_complete_top.sv").read_text(
            encoding="utf-8")
        cls.complete += "\n" + "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted((RTL / "soc").glob("*.svh"))
        )
        cls.monsys = MONSYS_TOP.read_text(encoding="utf-8")

    def test_arch_regs_owns_the_saved_supervisor_image(self):
        for text in (
            "input  logic                     sup_ext_entry_i",
            "input  logic                     sup_ret_take_i",
            "input  logic [3:0]               sup_ret_reg_i",
            "output logic [1:0]               sup_mode_o",
            "output logic [14:0]              sup_saved_flags_o",
            "output logic [14:0]              sup_m26_o",
            "output logic [14:0]              sup_m27_o",
            "output logic [14:0]              sup_status_o",
            "sup_capture_flags = (sup_status_q & SUP_ADDRESS_CONTROLS)",
            "sup_ext_flags = sup_capture_flags & ~(15'h0100 | 15'h0030)",
            "sup_m26_q    <= k_o + {14'd0, h_o};",
            "sup_m27_q    <= k_o;",
            "k_o <= sup_ret_k;",
            "h_o <= sup_flags_q[8];",
            "c_active_o <= sup_flags_q[4];",
            "sup_mode_q   <= sup_flags_q[3:2];",
            "(sup_flags_q & SUP_ADDRESS_CONTROLS)",
        ):
            self.assertIn(text, self.regs, f"arch_regs missing {text}")

    def test_core_classifies_ij_as_return_only_in_supervisor_mode(self):
        for text in (
            "assign sup_ret_instr = (opcode == OP_IJ) && (sup_mode != 2'd0);",
            "assign sup_ret_take = retire_o && sup_ret_instr",
            "assign sup_ext_entry = retire_o && d_extracode && ext_vector_valid_eff",
            "assign ext_start = izop_o && d_extracode &&",
            "assign irq_ret_take = sup_ret_take;",
            ".sup_ext_entry_i(sup_ext_entry)",
            ".sup_ret_take_i(sup_ret_take)",
            ".sup_ret_reg_i(reg_field)",
            "assign d_operand_read = d_operand_read_raw && !sup_ret_instr;",
        ):
            self.assertIn(text, self.core, f"core missing {text}")

    def test_complete_top_restores_both_supervisor_policy_blocks(self):
        self.assertEqual(
            self.complete.count(".supervisor_ret_i(sup_ret_pulse)"), 2,
            "both the observational and wrapper supervisors must see the IJ "
            "return pulse")
        self.assertIn("assign sup_ret_o         = sup_ret_pulse;", self.complete)

    def test_monsys_top_exposes_abi_observability_with_hosted_defaults(self):
        for text in (
            "input  logic        profile_hosted_i = 1'b1",
            "input  logic [79:0] service_present_i = {80{1'b1}}",
            "output logic        sup_privileged_o",
            "output logic        sup_saved_privileged_o",
            "output logic [1:0]  sup_mode_o",
            "output logic [14:0] sup_saved_flags_o",
            "output logic [14:0] sup_m26_o",
            "output logic [14:0] sup_m27_o",
            "output logic [14:0] sup_status_o",
            "output logic        sup_ret_o",
            "input  logic        boot_load_i = 1'b0",
            "input  logic        mmu_bypass_i = 1'b1",
            "input  logic        mmu_csr_we_i = 1'b0",
            ".boot_load_i(boot_load_i)",
            ".mmu_bypass_i(mmu_bypass_i)",
            ".mmu_csr_we_i(mmu_csr_we_i)",
            ".mmu_csr_addr_i(mmu_csr_addr_i)",
            ".mmu_csr_wdata_i(mmu_csr_wdata_i)",
            "output logic [14:0] mmu_fetch_paddr_o",
            "output logic        mmu_fault_o",
        ):
            self.assertIn(text, self.monsys, f"monsys top missing {text}")


class NativeSupervisorReturnIcarusTests(unittest.TestCase):
    def test_ij_reg2_and_reg3_restore_the_guest_context(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_native_sup_return_"))
        stub = tmp / "besm6_media_stub.sv"
        stub.write_text(MEDIA_STUB, encoding="utf-8")
        tb = tmp / "tb_besm6_native_supervisor_return.sv"
        tb.write_text(SUPERVISOR_RETURN_TB, encoding="utf-8")
        sources = SOURCES + [stub, tb]
        output = compile_run(iverilog, vvp, sources,
                             "tb_besm6_native_supervisor_return",
                             tmp / "tb_besm6_native_supervisor_return.vvp")
        self.assertIn("TB_BESM6_NATIVE_SUPERVISOR_RETURN PASS", output)
        self.assertNotIn("TB_BESM6_NATIVE_SUPERVISOR_RETURN FAIL", output)
        self.assertNotIn("NATIVE_SUP_RETURN_FAIL", output)
        self.assertIn("NATIVE_SUP_RETURN soc", output)
        self.assertIn("NATIVE_SUP_RETURN irq", output)


if __name__ == "__main__":
    unittest.main()
