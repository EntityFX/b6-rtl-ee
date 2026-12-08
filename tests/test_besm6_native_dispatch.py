"""Checks for the native/hosted extracode service-dispatch boundary.

The following layers are covered:

* source structure: ``besm6_service_dispatch`` is a synthesizable policy seam
  around ``besm6_supervisor`` and exposes the profile/service-present CSRs and
  the vector/service/trap decision;
* wrapper integration: ``besm6_xc_wrapper`` includes the dispatcher, keeps the
  legacy hosted/all-present reset defaults, and consults the decision before
  entering any service FSM state;
* CPU/MONSYS integration: ``besm6_core`` accepts the wrapper's vector answer
  that arrives with ``done`` (after the extracode controller has already
  sampled the start-time mode), and ``besm6_soc_monsys_top`` exposes the
  profile/service controls and the route observability used by the proof.
* a directed Icarus testbench, ``sv/tb/tb_besm6_native_dispatch.sv``, that
  drives the wrapper through default hosted regression, explicit hosted
  service-present selection, hosted absent-service trap, native *20/*21 fixed
  vectors, a native ordinary-opcode vector, supervisor-boundary vectoring and
  unknown-opcode traps.
* a second generated directed testbench (``NATIVE_HANDLER_TB`` below) that
  runs a native *63 through ``besm6_soc_monsys_top``, branches to the guest
  vector 0x173, executes ``IJ reg=2`` as the C# ReturnFromInterrupt operation,
  returns to the saved M26 continuation, and checks that no hosted service ran.
  The same compile also proves the hosted all-present default and the hosted
  absent-service trap.  The directed interrupt/MMU ABI cases live in
  ``test_besm6_native_supervisor_return.py``.  This remains a dispatch/return
  gate proof, not an OS boot.

The dispatch test uses a local stub for ``besm6_media`` because it exercises
only system service *63 (the media subsystem is independently covered by the
wrapper/machine tests).  This keeps the routing test independent of the
media-memory refactor while still compiling the real wrapper and supervisor.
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
TB = ROOT / "sv" / "tb"
CORE = RTL / "besm6_core.sv"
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


def compile_run(iverilog, vvp, sources, top, out_path, extra=None):
    cmd = [str(iverilog), "-g2012", "-s", top, "-I", str(RTL),
           "-o", str(out_path)]
    if extra:
        cmd += list(extra)
    cmd += list(map(str, sources))
    compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                              timeout=300)
    if compiled.returncode != 0:
        raise AssertionError(compiled.stdout + compiled.stderr)
    run = subprocess.run([str(vvp), str(out_path)], cwd=ROOT,
                         capture_output=True, text=True, timeout=300)
    if run.returncode != 0:
        raise AssertionError(run.stdout + run.stderr)
    return run.stdout + run.stderr


# Minimal media stub matching the wrapper's device-side media port set.  The
# dispatch TB never enters *70/*71, so no media behavior is needed.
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


NATIVE_HANDLER_TB = r"""module besm6_monsys_native_case #(
  parameter int          CASE_ID = 0,
  parameter logic        PROFILE_HOSTED = 1'b1,
  parameter logic [79:0] SERVICES = {80{1'b1}}
) (
  input  logic clk,
  input  logic rst,
  output logic halted_o,
  output logic trap_o,
  output logic unsupported_o,
  output logic seen_vector_o,
  output logic seen_service_o,
  output logic [8:0] seen_vector_addr_o,
  output logic [14:0] k_o,
  output logic h_o,
  output logic [47:0] a_o,
  output logic [5:0] r_o,
  output logic [14:0] ea_o,
  output logic [224:0] m_flat_o,
  output logic prof_o,
  output logic [79:0] svc_bits_o,
  // Native supervisor return ABI observations (case 0 only).
  output logic [1:0] sup_mode_o,
  output logic [14:0] sup_saved_flags_o,
  output logic [14:0] sup_m26_o,
  output logic [14:0] sup_m27_o,
  output logic [14:0] sup_status_o,
  output logic sup_privileged_o,
  output logic sup_saved_privileged_o,
  output logic sup_ret_o,
  output logic [14:0] c_o,
  output logic c_active_o
);
  logic        sram_req_o, sram_write_o;
  logic [14:0] sram_addr_o;
  logic [47:0] sram_wdata_o;
  logic [5:0]  sram_be_o;
  logic        sram_ready_i, sram_error_i;
  logic [47:0] sram_rdata_i;
  logic        sram_ready_q;
  logic        halt_s, trap_s, unsupported_s;
  logic        seen_vector_s, seen_service_s;
  logic [8:0]  seen_vector_addr_s;
  logic [14:0] k_s;
  logic        h_s;
  logic [47:0] a_s;
  logic [5:0]  r_s;
  logic        xc_vector_valid_s, xc_service_s;
  logic [8:0]  xc_vector_s;
  logic        profile_mon;
  logic [79:0] service_bits_mon;
  logic [47:0] mem [0:32767];
  integer i;

  assign halted_o = halt_s;
  assign trap_o = trap_s;
  assign unsupported_o = unsupported_s;
  assign seen_vector_o = seen_vector_s;
  assign seen_service_o = seen_service_s;
  assign seen_vector_addr_o = seen_vector_addr_s;
  assign k_o = k_s;
  assign h_o = h_s;
  assign a_o = a_s;
  assign r_o = r_s;
  assign prof_o = profile_mon;
  assign svc_bits_o = service_bits_mon;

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
    .profile_hosted_i(PROFILE_HOSTED),
    .service_present_i(SERVICES),
    .sram_req_o(sram_req_o), .sram_write_o(sram_write_o),
    .sram_addr_o(sram_addr_o), .sram_wdata_o(sram_wdata_o),
    .sram_be_o(sram_be_o), .sram_ready_i(sram_ready_i),
    .sram_rdata_i(sram_rdata_i), .sram_error_i(sram_error_i),
    .halt_o(halt_s), .trap_o(trap_s), .unsupported_o(unsupported_s),
    .a_o(a_s), .r_o(r_s), .k_o(k_s), .h_o(h_s),
    .c_o(c_o), .c_active_o(c_active_o),
    .ea_o(ea_o), .m_flat_o(m_flat_o),
    .profile_hosted_o(profile_mon), .service_present_o(service_bits_mon),
    .sup_mode_o(sup_mode_o),
    .sup_saved_flags_o(sup_saved_flags_o),
    .sup_m26_o(sup_m26_o),
    .sup_m27_o(sup_m27_o),
    .sup_status_o(sup_status_o),
    .sup_privileged_o(sup_privileged_o),
    .sup_saved_privileged_o(sup_saved_privileged_o),
    .sup_ret_o(sup_ret_o),
    .xc_vector_valid_o(xc_vector_valid_s), .xc_vector_o(xc_vector_s),
    .xc_service_o(xc_service_s)
  );

  always @(posedge clk) begin
    if (!rst) begin
      if (xc_vector_valid_s) begin
        seen_vector_s      <= 1'b1;
        seen_vector_addr_s <= xc_vector_s;
      end
      if (xc_service_s)
        seen_service_s <= 1'b1;
    end
  end

  initial begin
    seen_vector_s = 1'b0;
    seen_service_s = 1'b0;
    seen_vector_addr_s = 9'd0;
    for (i = 0; i < 32768; i = i + 1)
      mem[i] = 48'd0;
    #1;
    if (CASE_ID == 0) begin
      // Word 0: left UTC 0x200 installs C/ApplyC, right *63 transfers to the
      // guest vector.  The *63 return word (M26) is 0x001.
      mem[15'h000] = {24'h090200, 24'h033000};
      // Continuation at the saved M26 word: XTA 0x301 / ATX 0x302.
      mem[15'h001] = {24'h008301, 24'h000302};
      mem[15'h002] = {24'h0D8000, 24'h000000};  // STOP
      // Guest handler: IJ reg=2, the C# ReturnFromInterrupt operation.
      mem[15'h173] = {24'h2D0000, 24'h000000};
      mem[15'h301] = 48'h0123456789AB;
      mem[15'h302] = 48'd0;
    end else if (CASE_ID == 3) begin
      // Word 0 left: E50 with EA=001 (sin).  The native sqrt+RTC policy must
      // transfer it to the guest vector 0x168; the right half is skipped.
      mem[15'h000] = {24'h028001, 24'h000000};
      mem[15'h001] = {24'h0D8000, 24'h000000};  // STOP
      // Guest handler at 0500+50 = 0x168: IJ reg=2 returns via M26.
      mem[15'h168] = {24'h2D0000, 24'h000000};
    end else begin
      mem[15'h000] = {24'h033001, 24'h000000};
      mem[15'h001] = {24'h0D8000, 24'h000000};
    end
  end
endmodule

module tb_besm6_native_handler;
  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  logic h0,t0,u0,v0,s0,h1,t1,u1,v1,s1,h2,t2,u2,v2,s2;
  logic [8:0] va0,va1,va2;
  logic [14:0] k0,k1,k2;
  logic ho0,ho1,ho2;
  logic [47:0] a0,a1,a2;
  logic [5:0] r0,r1,r2;
  logic p0,p1,p2;
  logic [79:0] sb0,sb1,sb2;
  logic [1:0] mode0;
  logic [14:0] sf0, m260, m270, st0, cc0;
  logic hp0, hsp0, ret0, ap0, seen_ret0;
  // Native entry-state capture (M32/M27/M21/M14).
  logic [14:0] ea0;
  logic [224:0] mflat0;
  logic [14:0] m14_0;
  logic        entry_seen0;
  logic [1:0]  entry_mode0;
  logic [14:0] entry_flags0, entry_m260, entry_status0, entry_m14_0;
  logic        entry_h0;
  // Case 3: native E50 EA=001 (sin) must vector to 0x168.
  logic h3,t3,u3,v3,s3;
  logic [8:0] va3;
  logic [14:0] k3;
  logic ho3;
  logic [47:0] a3;
  logic [5:0] r3;
  logic p3;
  logic [79:0] sb3;
  logic [1:0] mode3;
  logic [14:0] sf3, m263, m273, st3, cc3;
  logic hp3, hsp3, ret3, ap3;
  logic [14:0] m14_3;
  logic [224:0] mflat3;
  logic        entry_seen3;
  logic [1:0]  entry_mode3;
  logic [14:0] entry_flags3, entry_m263, entry_status3, entry_m143;
  logic        entry_h3;
  integer errors, guard;

  assign m14_0 = mflat0[195 +: 15];  // M14 (decimal) = bits [(14-1)*15 +: 15]
  assign m14_3 = mflat3[195 +: 15];

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      seen_ret0 <= 1'b0;
    else if (ret0)
      seen_ret0 <= 1'b1;
  end

  // Sample the entry state one cycle after the vector branch, while the guest
  // handler is still in Extracode mode.  The sup_* image is stable at RETIRE.
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      entry_seen0 <= 1'b0;
    end else if (!entry_seen0 && (mode0 == 2'd1) && (k0 == 15'h173)) begin
      entry_seen0  <= 1'b1;
      entry_mode0  <= mode0;
      entry_flags0 <= sf0;
      entry_m260   <= m260;
      entry_status0<= st0;
      entry_m14_0  <= m14_0;
      entry_h0     <= ho0;
    end
  end

  besm6_monsys_native_case #(.CASE_ID(0), .PROFILE_HOSTED(1'b0),
                       .SERVICES({80{1'b1}})) c0 (
    .clk(clk), .rst(rst), .halted_o(h0), .trap_o(t0),
    .unsupported_o(u0), .seen_vector_o(v0), .seen_service_o(s0),
    .seen_vector_addr_o(va0), .k_o(k0), .h_o(ho0), .a_o(a0), .r_o(r0),
    .ea_o(ea0), .m_flat_o(mflat0),
    .prof_o(p0), .svc_bits_o(sb0),
    .sup_mode_o(mode0), .sup_saved_flags_o(sf0),
    .sup_m26_o(m260), .sup_m27_o(m270), .sup_status_o(st0),
    .sup_privileged_o(hp0), .sup_saved_privileged_o(hsp0),
    .sup_ret_o(ret0), .c_o(cc0), .c_active_o(ap0));

  besm6_monsys_native_case #(.CASE_ID(1), .PROFILE_HOSTED(1'b1),
                       .SERVICES({80{1'b1}})) c1 (
    .clk(clk), .rst(rst), .halted_o(h1), .trap_o(t1),
    .unsupported_o(u1), .seen_vector_o(v1), .seen_service_o(s1),
    .seen_vector_addr_o(va1), .k_o(k1), .h_o(ho1), .a_o(a1), .r_o(r1),
    .prof_o(p1), .svc_bits_o(sb1));

  besm6_monsys_native_case #(.CASE_ID(2), .PROFILE_HOSTED(1'b1),
                       .SERVICES(80'd0)) c2 (
    .clk(clk), .rst(rst), .halted_o(h2), .trap_o(t2),
    .unsupported_o(u2), .seen_vector_o(v2), .seen_service_o(s2),
    .seen_vector_addr_o(va2), .k_o(k2), .h_o(ho2), .a_o(a2), .r_o(r2),
    .prof_o(p2), .svc_bits_o(sb2));

  besm6_monsys_native_case #(.CASE_ID(3), .PROFILE_HOSTED(1'b0),
                       .SERVICES({80{1'b1}})) c3 (
    .clk(clk), .rst(rst), .halted_o(h3), .trap_o(t3),
    .unsupported_o(u3), .seen_vector_o(v3), .seen_service_o(s3),
    .seen_vector_addr_o(va3), .k_o(k3), .h_o(ho3), .a_o(a3), .r_o(r3),
    .ea_o(), .m_flat_o(mflat3),
    .prof_o(p3), .svc_bits_o(sb3),
    .sup_mode_o(mode3), .sup_saved_flags_o(sf3),
    .sup_m26_o(m263), .sup_m27_o(m273), .sup_status_o(st3),
    .sup_privileged_o(hp3), .sup_saved_privileged_o(hsp3),
    .sup_ret_o(ret3), .c_o(cc3), .c_active_o(ap3));

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      entry_seen3 <= 1'b0;
    end else if (!entry_seen3 && (mode3 == 2'd1) && (k3 == 15'h168)) begin
      entry_seen3  <= 1'b1;
      entry_mode3  <= mode3;
      entry_flags3 <= sf3;
      entry_m263   <= m263;
      entry_status3<= st3;
      entry_m143   <= m14_3;
      entry_h3     <= ho3;
    end
  end

  task automatic chk(input logic cond, input string msg);
    if (!cond) begin
      errors = errors + 1;
      $display("NATIVE_HANDLER_FAIL %s", msg);
    end
  endtask

  initial begin
    errors = 0;
    repeat (3) @(posedge clk);
    @(negedge clk);
    rst = 1'b0;
    guard = 0;
    while (!((h0 || t0) && (h1 || t1) && (h2 || t2) && (h3 || t3)) &&
           guard < 4000) begin
      @(posedge clk);
      guard = guard + 1;
    end
    #1;
    $display("NATIVE_CASE native halted=%0d trap=%0d vec=%0d addr=%0o service=%0d K=%0o H=%0d A=%h R=%h prof=%0d svc=%h mem302=%h mode=%0d flags=%h m26=%h m27=%h status=%h priv=%0d saved_priv=%0d ret=%0d C=%h ApplyC=%0d cycles=%0d",
             h0,t0,v0,va0,s0,k0,ho0,a0,r0,p0,sb0,c0.mem[15'h302],
             mode0,sf0,m260,m270,st0,hp0,hsp0,seen_ret0,cc0,ap0,guard);
    $display("NATIVE_CASE hosted halted=%0d trap=%0d vec=%0d addr=%0o service=%0d K=%0o H=%0d A=%h R=%h prof=%0d svc=%h cycles=%0d",
             h1,t1,v1,va1,s1,k1,ho1,a1,r1,p1,sb1,guard);
    $display("NATIVE_CASE absent halted=%0d trap=%0d vec=%0d addr=%0o service=%0d K=%0o H=%0d A=%h R=%h prof=%0d svc=%h cycles=%0d",
             h2,t2,v2,va2,s2,k2,ho2,a2,r2,p2,sb2,guard);
    $display("NATIVE_CASE e50sin halted=%0d trap=%0d vec=%0d addr=%0o service=%0d K=%0o H=%0d A=%h R=%h prof=%0d svc=%h mode=%0d flags=%h m26=%h status=%h m14=%h cycles=%0d",
             h3,t3,v3,va3,s3,k3,ho3,a3,r3,p3,sb3,
             entry_mode3,entry_flags3,entry_m263,entry_status3,entry_m143,guard);

    chk(p0 == 1'b0 && sb0 == {80{1'b1}}, "native profile controls");
    chk(v0 && va0 == 9'h173, "native vector 0x173");
    chk(!s0, "native route selected no hosted service");
    chk(!t0 && !u0, "native no trap/unsupported");
    chk(h0, "native handler returned to STOP");
    chk(seen_ret0, "native IJ reg=2 return strobe");
    chk(k0 == 15'h002 && ho0 == 1'b1, "native continuation K/H");
    chk(a0 == 48'h0123456789AB, "native handler A");
    chk(r0 == 6'b000100, "native handler R logical");
    chk(c0.mem[15'h302] == 48'h0123456789AB,
        "native continuation after IJ reg=2 stored the sentinel");
    chk(mode0 == 2'd0, "native return restores Mathematical mode");
    chk(sf0 == 15'd0, "native M23 saved the extracode entry flags");
    chk(m260 == 15'h001, "native M26 is the next word after *63");
    chk(m270 == 15'd0, "native M27 stays zero without an interrupt");
    chk(st0 == 15'd0, "native return restores M17 address controls");
    chk(hp0 == 1'b0 && hsp0 == 1'b0, "native return restores privilege 0");
    chk(ap0 == 1'b0, "native IJ reg=2 restores ApplyC=0");
    chk(cc0 == 15'h200, "native IJ leaves C unchanged");

    // Native entry state sampled while the guest handler is active.  The
    // directed image runs a left-half UTC (installs C/ApplyC) then a right-half
    // *63, so the saved right-half and ApplyC must be cleared on entry.
    $display("NATIVE_ENTRY mode=%0d flags=%h m32=%h status=%h m14=%h H=%0d seen=%0d",
             entry_mode0, entry_flags0, entry_m260, entry_status0,
             entry_m14_0, entry_h0, entry_seen0);
    chk(entry_seen0, "native entry state was captured");
    chk(entry_mode0 == 2'd1, "native entry Mode is Extracode");
    chk(entry_status0 == 15'h0403, "native entry M21/PSW address controls set");
    chk(entry_flags0 == 15'd0,
        "native entry M27/SPSW clears right-half and ApplyC");
    chk(entry_m260 == 15'h001, "native entry M32/ERET is the next word");
    chk(entry_h0 == 1'b0, "native entry clears the right-half H flag");
    chk(entry_m14_0 == 15'h200, "native entry M14 equals the effective address");

    // Case 3: native E50 EA=001 (sin) routed to the guest handler.
    chk(!t3 && !u3, "E50 EA=001 no trap/unsupported");
    chk(v3 && va3 == 9'h168, "E50 EA=001 vector 0x168");
    chk(!s3, "E50 EA=001 starts no math service");
    chk(h3, "E50 EA=001 handler returned to STOP");
    chk(entry_seen3, "E50 entry state was captured");
    chk(entry_mode3 == 2'd1, "E50 entry Mode is Extracode");
    chk(entry_status3 == 15'h0403, "E50 entry M21/PSW address controls set");
    chk(entry_flags3 == 15'd0, "E50 entry M27/SPSW clears H and ApplyC");
    chk(entry_m263 == 15'h001, "E50 entry M32/ERET is the next word");
    chk(entry_h3 == 1'b0, "E50 entry clears the right-half H flag");
    chk(entry_m143 == 15'h001, "E50 entry M14 equals EA=001");

    chk(p1 == 1'b1 && sb1 == {80{1'b1}}, "hosted default profile controls");
    chk(s1, "hosted default selected service");
    chk(!v1, "hosted default selected no vector");
    chk(h1 && !t1, "hosted default completed");
    chk(a1 == 48'd206, "hosted default *63 table A");
    chk(k1 == 15'h001 && ho1 == 1'b1, "hosted default K/H");

    chk(p2 == 1'b1 && sb2 == 80'd0, "hosted absent profile controls");
    chk(t2, "hosted absent service traps");
    chk(!s2, "hosted absent starts no service");
    chk(!v2, "hosted absent selects no vector");

    if (errors == 0)
      $display("TB_BESM6_NATIVE_HANDLER PASS");
    else
      $display("TB_BESM6_NATIVE_HANDLER FAIL errors=%0d", errors);
    $finish;
  end

  initial begin
    repeat (12000) @(posedge clk);
    $display("TB_BESM6_NATIVE_HANDLER TIMEOUT h=%0d/%0d/%0d", h0,h1,h2);
    $finish;
  end
endmodule
"""


class TestDispatchSource(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dispatch = (RTL / "besm6_service_dispatch.sv").read_text(
            encoding="utf-8")
        cls.wrapper = (RTL / "besm6_xc_wrapper.sv").read_text(encoding="utf-8")
        cls.wrapper += "\n" + "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted((RTL / "services").glob("besm6_xc_*.svh"))
        )
        cls.sup = (RTL / "besm6_supervisor.sv").read_text(encoding="utf-8")
        cls.core = CORE.read_text(encoding="utf-8")
        cls.monsys = MONSYS_TOP.read_text(encoding="utf-8")
        cls.tb = (TB / "tb_besm6_native_dispatch.sv").read_text(
            encoding="utf-8")

    def test_dispatch_module_and_decision_ports(self):
        self.assertIn("module besm6_service_dispatch (", self.dispatch)
        for port in ("clk", "rst", "clear_i", "profile_hosted_i",
                     "profile_we_i", "profile_hosted_o", "service_present_i",
                     "service_present_we_i", "service_present_o",
                     "supervisor_ret_i", "privileged_o", "saved_privileged_o",
                     "xc_req_i", "xc_opcode_i", "xc_supervisor_i",
                     "xc_privileged_i", "xc_vector_valid_o", "xc_vector_o",
                     "service_select_o", "xc_trap_o"):
            self.assertRegex(self.dispatch, rf"\b{port}\b",
                             f"missing dispatch port {port}")
        self.assertIn("besm6_supervisor u_supervisor", self.dispatch)
        self.assertIn('`include "soc/besm6_supervisor.sv"', self.dispatch)

    def test_dispatch_defaults_are_legacy_hosted(self):
        self.assertIn("profile_hosted_rst_i = 1'b1", self.dispatch)
        self.assertIn("service_present_rst_i = {80{1'b1}}", self.dispatch)

    def test_supervisor_reset_values_remain_backward_compatible(self):
        self.assertIn("profile_hosted_rst_i = 1'b0", self.sup)
        self.assertIn("service_present_rst_i = 80'd0", self.sup)
        self.assertIn("profile_hosted_q  <= profile_hosted_rst_i;", self.sup)
        self.assertIn("service_present_q <= service_present_rst_i;", self.sup)

    def test_wrapper_integrates_the_dispatcher(self):
        self.assertIn('`include "services/besm6_service_dispatch.sv"', self.wrapper)
        self.assertIn("besm6_service_dispatch u_dispatch", self.wrapper)
        for port in ("profile_hosted_i", "profile_hosted_rst_i",
                     "profile_hosted_o", "service_present_i",
                     "service_present_we_i", "service_present_o",
                     "xc_supervisor_i", "xc_privileged_i",
                     "xc_vector_valid_o", "xc_vector_o", "xc_service_o"):
            self.assertRegex(self.wrapper, rf"\b{port}\b",
                             f"missing wrapper dispatch port {port}")
        self.assertIn("if (disp_service)", self.wrapper)
        self.assertIn("else if (disp_vector_valid)", self.wrapper)
        self.assertIn("d_vec_valid_q <= 1'b1;", self.wrapper)
        self.assertIn("d_vec_addr_q  <= disp_vector;", self.wrapper)
        # Native/all-present defaults keep old instantiations hosted.
        self.assertIn("input  logic        profile_hosted_i = 1'b1", self.wrapper)
        self.assertIn("service_present_i = {80{1'b1}}", self.wrapper)
        self.assertIn("profile_hosted_rst_i = 1'b1", self.wrapper)
        self.assertIn("service_present_rst_i = {80{1'b1}}", self.wrapper)

    def test_core_accepts_the_late_wrapper_vector(self):
        # The wrapper can only answer after EX_REQ, while the extracode
        # controller samples vector_mode_i at start.  The core therefore has
        # to consume the wrapper's done-time vector answer at RETIRE.
        self.assertIn("assign ext_vector_late = d_extracode && ext_done_i "
                      "&& ext_vector_i;", self.core)
        self.assertIn("ext_vector_pending_q", self.core)
        self.assertIn("assign ext_vector_valid_eff = ext_vector_valid | "
                      "ext_vector_late |", self.core)
        self.assertIn("ext_vector_valid_eff", self.core)
        self.assertIn("ext_vector_addr_eff", self.core)
        self.assertIn("(d_extracode && ext_vector_valid_eff)", self.core)
        self.assertIn("{6'b000000, ext_vector_addr_eff}", self.core)

    def test_monsys_top_exposes_controls_and_route_observability(self):
        for text in (
            "input  logic        profile_hosted_i = 1'b1",
            "input  logic [79:0] service_present_i = {80{1'b1}}",
            "output logic        profile_hosted_o",
            "output logic [79:0] service_present_o",
            "output logic        xc_service_o",
            "output logic        xc_vector_valid_o",
            "output logic [8:0]  xc_vector_o",
            ".sup_profile_hosted_i(profile_hosted_i)",
            ".sup_service_present_i(service_present_i)",
            ".profile_hosted_i(profile_hosted_i)",
            ".service_present_i(service_present_i)",
            ".xc_vector_valid_o(xc_vector_valid_o)",
            ".xc_service_o(xc_service_o)",
            "input  logic        mmu_bypass_i = 1'b1",
            ".mmu_bypass_i(mmu_bypass_i)",
        ):
            self.assertIn(text, self.monsys, f"MONSYS top missing {text}")

    def test_dispatch_has_no_host_calls(self):
        code = "\n".join(line.split("//", 1)[0]
                         for line in self.dispatch.splitlines())
        for forbidden in ("import ", "DPI", "dpi_", "$display", "$write",
                          "$fopen", "$fwrite", "$readmem", "$system",
                          "$value$plusargs"):
            self.assertNotIn(forbidden, code,
                             f"dispatch contains host call {forbidden}")
        # The TB may use $display, but stays free of plusargs/file I/O.
        for forbidden in ("$value$plusargs", "$fopen", "$fwrite", "$readmem"):
            self.assertNotIn(forbidden, self.tb,
                             f"TB contains host call {forbidden}")

    def test_tb_covers_the_required_routes(self):
        for text in ("native *20 vector", "native *21 vector",
                     "native *63 vector", "native sweep",
                     "native sweep *20 address 0x170",
                     "native sweep *21 address 0x171",
                     "absent service traps",
                     "unknown trap", "default *61 hosted service",
                     "supervisor boundary not replaced by service",
                     "TB_BESM6_NATIVE_DISPATCH PASS"):
            self.assertIn(text, self.tb, f"missing TB case {text}")

    def test_native_sweep_covers_every_extracode(self):
        # E50..E77 canonical indices are 40..63; E20/E21 are 64/65.
        self.assertIn("for (sweep_op = 40; sweep_op <= 65;",
                      self.tb)
        self.assertIn("9'h140 + sweep_op[8:0]", self.tb)
        self.assertIn("cap_vec == 9'h170", self.tb)
        self.assertIn("cap_vec == 9'h171", self.tb)


class TestDispatchIcarus(unittest.TestCase):
    def test_native_and_hosted_dispatch(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_native_"))
        stub = tmp / "besm6_media_stub.sv"
        stub.write_text(MEDIA_STUB, encoding="utf-8")
        sources = [
            RTL / "besm6_pkg.sv",
            RTL / "besm6_supervisor.sv",
            RTL / "besm6_service_dispatch.sv",
            RTL / "besm6_math.sv",
            RTL / "besm6_print.sv",
            stub,
            RTL / "besm6_rtc.sv", RTL / "besm6_xc_wrapper.sv",
            TB / "tb_besm6_native_dispatch.sv",
        ]
        output = compile_run(iverilog, vvp, sources,
                             "tb_besm6_native_dispatch",
                             tmp / "tb_besm6_native_dispatch.vvp")
        self.assertIn("TB_BESM6_NATIVE_DISPATCH PASS", output)
        self.assertNotIn("TB_BESM6_NATIVE_DISPATCH FAIL", output)
        self.assertNotIn("NATIVE_FAIL", output)
        # Native route table: E50..E77 -> 0500+opcode, E20/E21 -> 0560/0561.
        for line in (
            "NATIVE_SWEEP op=50 vector=550",   # E50  -> 0x168
            "NATIVE_SWEEP op=77 vector=577",   # E77  -> 0x17F
            "NATIVE_SWEEP op=100 vector=560",  # E20  -> 0x170
            "NATIVE_SWEEP op=101 vector=561",  # E21  -> 0x171
        ):
            self.assertIn(line, output)

    def test_native_guest_handler_returns_and_hosted_default_is_unchanged(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_native_handler_"))
        stub = tmp / "besm6_media_stub.sv"
        stub.write_text(MEDIA_STUB, encoding="utf-8")
        tb = tmp / "tb_besm6_native_handler.sv"
        tb.write_text(NATIVE_HANDLER_TB, encoding="utf-8")
        sources = [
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
            stub,
            RTL / "besm6_rtc.sv", RTL / "besm6_xc_wrapper.sv",
            RTL / "besm6_periph_bridge.sv",
            RTL / "besm6_uart.sv",
            RTL / "besm6_timer.sv",
            RTL / "besm6_soc_complete_top.sv",
            MONSYS_TOP,
            tb,
        ]
        output = compile_run(iverilog, vvp, sources,
                             "tb_besm6_native_handler",
                             tmp / "tb_besm6_native_handler.vvp",
                             extra=["-DBESM6_NATIVE_XC=1"])
        self.assertIn("TB_BESM6_NATIVE_HANDLER PASS", output)
        self.assertNotIn("TB_BESM6_NATIVE_HANDLER FAIL", output)
        self.assertNotIn("NATIVE_HANDLER_FAIL", output)
        self.assertIn("NATIVE_CASE native", output)
        self.assertIn("NATIVE_CASE hosted", output)
        self.assertIn("NATIVE_CASE absent", output)
        self.assertIn("NATIVE_CASE e50sin", output)
        e50 = next(line for line in output.splitlines()
                   if line.startswith("NATIVE_CASE e50sin "))
        self.assertIn("addr=550", e50)      # 0o550 = 0x168
        self.assertIn("service=0", e50)
        self.assertIn("mode=1", e50)
        self.assertIn("flags=0000", e50)
        self.assertIn("m26=0001", e50)
        self.assertIn("status=0403", e50)
        self.assertIn("m14=0001", e50)
        entry = next(line for line in output.splitlines()
                     if line.startswith("NATIVE_ENTRY "))
        self.assertIn("mode=1", entry)
        self.assertIn("flags=0000", entry)   # right-half and ApplyC cleared
        self.assertIn("m32=0001", entry)     # M26/ERET next word
        self.assertIn("status=0403", entry)  # M17/PSW supervisor controls
        self.assertIn("m14=0200", entry)     # M14 = effective address
        self.assertIn("H=0", entry)


if __name__ == "__main__":
    unittest.main()
