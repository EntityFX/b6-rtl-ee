// besm6_native_soc_top -- native OS Dubna SoC slice (PIPE_CORE path).
//
// Scope
// -----
// This is the first SoC that joins the already-merged native platform blocks:
//
//   besm6_cpu_top_pipe   pipeline core with the real RP/RZ MMU
//   besm6_mem_sim128k    128K x 48 simulation memory (MEM_PROFILE=2)
//   besm6_native_io      002/033/032 privileged I/O, GRP/PRP, timer, media
//   besm6_pult           TR1..TR7, pult-9 ROM, panel request
//   besm6_os_media       TB drum/disk image backend (not synthesized)
//
// Privileged-command interfaces
// -----------------------------
// The pipeline core implements the architectural part of 002 (RP/RZ, MGRP/GRP,
// RUU, GRP read) internally.  Addresses it does not implement still use the
// legacy guest-vector tap below.  All 033/032 instructions now take the clean
// native-completion path instead:
//
//   xc_native_i = 1 makes besm6_extracode request the external req/done
//   service for OP_EXT (032) and OP_S33 (033) instead of asserting the guest
//   vector.  The core holds the instruction in EX_REQ; this SoC pulses
//   native_io.cmd_valid once with the registered opcode/EA/A, then returns
//   native_io.done/acc_out/acc_we on xc_done_i/xc_a_i/xc_a_we_i.  The core
//   commits A on reads and advances to the sequential next half on both reads
//   and writes.  The abandoned guest-vector fetch stream is flushed by the
//   core's normal extracode EX redirect.
//
// The legacy 002 tap remains for OP_MOD addresses the core does not own.  It
// still substitutes the guest-vector branch with the sequential next half and
// is mutually excluded with the 032/033 command at native_io.cmd_valid.
//
// All *ordinary* extracodes (E50..E77, E20/E21) keep the architectural
// supervisor-vector transfer (0o140 + opcode; 0o170/0o171 for E20/E21), which
// is what SIMH does when no hardware device owns the opcode.  That is why
// xc_vector_i is tied high here: with it low, besm6_extracode sends an E70
// (disk/drum) to the external req/done service, but this SoC only completes
// 032/033, so the instruction sits in EX_REQ forever and the pipeline freezes.
// xc_native_i still wins for 032/033, so those two never take the vector.
//
// Limits, deliberately not hidden
// -------------------------------
//  * 002 020..037/0100..0177/0237 are intercepted inside the core and never
//    reach the tap.  In particular the core's MGRP cannot be observed here,
//    so besm6_native_io.irq still has an all-zero mask.  GRP device bits are
//    fed to the core through grp_wired_i so 002 0237 sees devices, but the
//    interrupt mask path needs the same core ABI port.
//  * The core now exposes a full 17-bit MMU paddr (fetch_paddr_o/mem_paddr_o);
//    this SoC uses it for the bus and gates the low-memory switch panel on
//    paddr[16:15] == 0, so pages 64 and 127 reach the 128K sim memory.
//  * This module is simulation-only: besm6_mem_sim128k refuses SYNTHESIS.
`ifndef BESM6_NATIVE_SOC_TOP_SV
`define BESM6_NATIVE_SOC_TOP_SV

module besm6_native_soc_top #(
  parameter int  MEM_PROFILE  = 2,
  parameter int  MEM_WORDS    = (MEM_PROFILE >= 2) ? 131072 : 32768,
  parameter int  PHYS_ADDR_W  = (MEM_PROFILE >= 2) ? 17 : 15,
  // OS Dubna uses "set cpu ext32" and a 300 Hz interval timer.
  parameter bit  EXT32_ENABLE = 1'b1,
  parameter int  TIMER_RATE_HZ = 300,
  parameter int  TIMER_DIV    = 0,
  parameter bit  PULT_SEQUENCER = 1'b0
) (
  input  logic        clk,
  input  logic        rst,
  input  logic        clear_i,

  // External bootstrap/debug K/H load (same semantics as the CPU port).
  input  logic        ext_boot_load_i,
  input  logic [14:0] ext_boot_k_i,
  input  logic        ext_boot_h_i,

  // Optional host/debug memory write (pult "d" / checksum patch).
  input  logic        host_mem_we_i,
  input  logic [16:0] host_mem_addr_i,
  input  logic [47:0] host_mem_wdata_i,
  output logic        host_mem_busy_o,

  // Pult host/debug switch-register port and program/start controls.
  input  logic        pult_sw_we_i,
  input  logic [2:0]  pult_sw_sel_i,
  input  logic [47:0] pult_sw_data_i,
  input  logic [3:0]  pult_program_i,
  input  logic        pult_boot_start_i,
  input  logic        pult_req_button_i,
  input  logic        pult_req_clear_i,
  output logic        pult_seq_busy_o,
  output logic        pult_seq_done_o,
  output logic        pult_seq_jump_o,
  output logic [14:0] pult_seq_jump_addr_o,

  // Privileged-state seed (debug/test; the OS changes these itself).
  input  logic        psw_load_we_i = 1'b0,
  input  logic [14:0] psw_load_i = 15'd0,
  input  logic        ruu_load_we_i = 1'b0,
  input  logic [8:0]  ruu_load_i = 9'o4,

  // Console 1/2 host side.
  input  logic [7:0]  console_rx_data_i,
  input  logic [1:0]  console_rx_valid_i,
  output logic [7:0]  console_tx_data_o,
  output logic [1:0]  console_tx_unit_o,
  output logic        console_tx_we_o,

  // Bit-serial tty lines 1..24 (033 0140 output / 033 4100 input).
  input  logic [23:0] tty_in_i = 24'd0,
  output logic [23:0] tty_out_o,
  output logic        tty_out_we_o,

  // Drum/disk image port (besm6_os_media or a host wrapper).
  output logic        media_req_o,
  output logic        media_we_o,
  output logic [1:0]  media_ctrl_o,
  output logic [11:0] media_zone_o,
  output logic [10:0] media_word_o,
  output logic [47:0] media_wdata_o,
  input  logic [47:0] media_rdata_i,
  input  logic        media_ready_i,
  input  logic [3:0]  media_present_i,

  // Interval timer.  With TIMER_DIV=0 the testbench pulses timer_tick_i.
  input  logic        timer_tick_i,

  // Native interrupt/observability.
  output logic        native_irq_o,
  output logic [47:0] native_grp_o,
  output logic [23:0] native_prp_o,
  output logic        native_busy_o,
  output logic        native_done_o,
  output logic        native_illegal_o,
  output logic        native_stub_o,
  output logic        native_priv_fault_o,
  output logic        native_cmd_valid_o,
  output logic [5:0]  native_cmd_opcode_o,
  output logic [14:0] native_cmd_ea_o,
  output logic [47:0] native_cmd_acc_o,

  // Privileged-vector tap (for the TB trace).
  output logic        tap_vec_valid_o,
  output logic [8:0]  tap_vec_addr_o,
  output logic [6:0]  tap_opcode_o,
  output logic [14:0] tap_ea_o,
  output logic [47:0] tap_acc_o,
  output logic        tap_issued_o,
  output logic        tap_retire_o,
  output logic [14:0] tap_retire_k_o,
  output logic        tap_retire_h_o,
  output logic        cpu_reg002_we_o,
  output logic [7:0]  cpu_reg002_addr_o,
  output logic [47:0] cpu_reg002_data_o,

  // CPU commit/architectural observability.
  output logic        commit_o,
  output logic        halt_o,
  output logic        trap_o,
  output logic        unsupported_o,
  output logic [63:0] retired_o,
  output logic [14:0] k_o,
  output logic        h_o,
  output logic [47:0] a_o,
  output logic [6:0]  opcode_o,
  output logic [14:0] c_o,
  output logic        c_active_o,
  output logic [14:0] ea_o,
  output logic        mmu_supervisor_o,
  output logic [14:0] mmu_psw_o,
  output logic [8:0]  mmu_ruu_o,
  output logic [47:0] mmu_grp_o,
  output logic [14:0] mmu_eret_o,
  output logic        mmu_eret_valid_o,
  output logic [14:0] mmu_spsw_o,
  output logic        mmu_fault_o,
  output logic [1:0]  mmu_fault_kind_o,
  output logic [4:0]  mmu_fault_page_o,

  // Pult panel view (TR1..TR7 / pult-9 ROM) for the TB.
  output logic [47:0] panel1_o,
  output logic [47:0] panel2_o,
  output logic [47:0] panel3_o,
  output logic [47:0] panel4_o,
  output logic [47:0] panel5_o,
  output logic [47:0] panel6_o,
  output logic [47:0] panel7_o
);

  // ---------------------------------------------------------------------------
  // Pult and panel words.
  // ---------------------------------------------------------------------------
  logic [47:0] pult_tr1;
  logic [47:0] pult_tr2;
  logic [47:0] pult_tr3;
  logic [47:0] pult_tr4;
  logic [47:0] pult_tr5;
  logic [47:0] pult_tr6;
  logic [47:0] pult_tr7;
  logic [47:0] pult_rom_rdata;
  logic        pult_rom_hit;
  logic [47:0] pult_data_tr1;
  logic [47:0] pult_data_tr2;
  logic [47:0] pult_data_tr3;
  logic [47:0] pult_data_tr4;
  logic [47:0] pult_data_tr5;
  logic [47:0] pult_data_tr6;
  logic [47:0] pult_data_tr7;
  logic [47:0] pult_data_rom_rdata;
  logic        pult_data_rom_hit;
  logic        pult_panel_req;
  logic        seq_media_req;
  logic [11:0] seq_media_zone;
  logic [10:0] seq_media_word;
  logic        seq_mem_we;
  logic [16:0] seq_mem_addr;
  logic [47:0] seq_mem_wdata;
  logic        seq_mem_ready;
  logic        seq_busy;
  logic        seq_done;
  logic        seq_jump;
  logic [14:0] seq_jump_addr;
  logic [14:0] pult_boot_k;
  logic        pult_boot_h;
  logic        pult_boot_go;

  besm6_pult #(
    .BOOT_SEQUENCER(PULT_SEQUENCER),
    .START_ZONE(12'o240),
    .SEQ_JUMP_ADDR(15'o1000)
  ) u_pult (
    .clk(clk),
    .rst(rst),
    .sw_we_i(pult_sw_we_i),
    .sw_sel_i(pult_sw_sel_i),
    .sw_data_i(pult_sw_data_i),
    .tr1_o(pult_tr1),
    .tr2_o(pult_tr2),
    .tr3_o(pult_tr3),
    .tr4_o(pult_tr4),
    .tr5_o(pult_tr5),
    .tr6_o(pult_tr6),
    .tr7_o(pult_tr7),
    .panel_addr_i(3'd0),
    .panel_rdata_o(),
    .panel_hit_o(),
    .panel1_o(),
    .panel2_o(),
    .panel3_o(),
    .panel4_o(),
    .panel5_o(),
    .panel6_o(),
    .panel7_o(),
    .req_button_i(pult_req_button_i),
    .req_clear_i(pult_req_clear_i),
    .panel_req_o(pult_panel_req),
    .program_i(pult_program_i),
    .boot_start_i(pult_boot_start_i),
    .boot_k_o(pult_boot_k),
    .boot_h_o(pult_boot_h),
    .boot_go_o(pult_boot_go),
    .rom_addr_i(cpu_fetch_addr[2:0]),
    .rom_rdata_o(pult_rom_rdata),
    .rom_hit_o(pult_rom_hit),
    .seq_start_i(pult_boot_start_i),
    .seq_busy_o(seq_busy),
    .seq_done_o(seq_done),
    .seq_jump_o(seq_jump),
    .seq_jump_addr_o(seq_jump_addr),
    .seq_media_req_o(seq_media_req),
    .seq_media_zone_o(seq_media_zone),
    .seq_media_word_o(seq_media_word),
    .seq_media_rdata_i(media_rdata_i),
    .seq_media_ready_i(media_ready_i),
    .seq_mem_we_o(seq_mem_we),
    .seq_mem_addr_o(seq_mem_addr),
    .seq_mem_wdata_o(seq_mem_wdata),
    .seq_mem_ready_i(seq_mem_ready)
  );

  // A second pult supplies the data-read panel/ROM view.  Fetch and data can
  // both hit physical 1..6 in the same cycle (pult-9: fetch a bootstrap word,
  // ARX reads ROM word 6), so one ROM port cannot serve both.  Switch writes
  // and program selection are mirrored into this instance.
  besm6_pult #(
    .BOOT_SEQUENCER(1'b0),
    .START_ZONE(12'o240),
    .SEQ_JUMP_ADDR(15'o1000)
  ) u_pult_data (
    .clk(clk),
    .rst(rst),
    .sw_we_i(pult_sw_we_i),
    .sw_sel_i(pult_sw_sel_i),
    .sw_data_i(pult_sw_data_i),
    .tr1_o(pult_data_tr1),
    .tr2_o(pult_data_tr2),
    .tr3_o(pult_data_tr3),
    .tr4_o(pult_data_tr4),
    .tr5_o(pult_data_tr5),
    .tr6_o(pult_data_tr6),
    .tr7_o(pult_data_tr7),
    .panel_addr_i(3'd0),
    .panel_rdata_o(),
    .panel_hit_o(),
    .panel1_o(),
    .panel2_o(),
    .panel3_o(),
    .panel4_o(),
    .panel5_o(),
    .panel6_o(),
    .panel7_o(),
    .req_button_i(1'b0),
    .req_clear_i(1'b0),
    .panel_req_o(),
    .program_i(pult_program_i),
    .boot_start_i(1'b0),
    .boot_k_o(),
    .boot_h_o(),
    .boot_go_o(),
    .rom_addr_i(cpu_mem_addr[2:0]),
    .rom_rdata_o(pult_data_rom_rdata),
    .rom_hit_o(pult_data_rom_hit),
    .seq_start_i(1'b0),
    .seq_busy_o(),
    .seq_done_o(),
    .seq_jump_o(),
    .seq_jump_addr_o(),
    .seq_media_req_o(),
    .seq_media_zone_o(),
    .seq_media_word_o(),
    .seq_media_rdata_i(48'd0),
    .seq_media_ready_i(1'b0),
    .seq_mem_we_o(),
    .seq_mem_addr_o(),
    .seq_mem_wdata_o(),
    .seq_mem_ready_i(1'b0)
  );

  assign panel1_o = pult_tr1;
  assign panel2_o = pult_tr2;
  assign panel3_o = pult_tr3;
  assign panel4_o = pult_tr4;
  assign panel5_o = pult_tr5;
  assign panel6_o = pult_tr6;
  assign panel7_o = pult_tr7;

  // Local switch mux.  The per-address pult outputs are not used because some
  // simulators mis-elaborate a constant actual argument into an unpacked-array
  // function; the TR outputs and the direct ROM port are plain signals.
  function automatic logic [47:0] panel_tr_word(input logic [2:0] addr);
    begin
      unique case (addr)
        3'd1:    panel_tr_word = pult_tr1;
        3'd2:    panel_tr_word = pult_tr2;
        3'd3:    panel_tr_word = pult_tr3;
        3'd4:    panel_tr_word = pult_tr4;
        3'd5:    panel_tr_word = pult_tr5;
        3'd6:    panel_tr_word = pult_tr6;
        3'd7:    panel_tr_word = pult_tr7;
        default: panel_tr_word = 48'd0;
      endcase
    end
  endfunction

  function automatic logic [47:0] panel_data_tr_word(input logic [2:0] addr);
    begin
      unique case (addr)
        3'd1:    panel_data_tr_word = pult_data_tr1;
        3'd2:    panel_data_tr_word = pult_data_tr2;
        3'd3:    panel_data_tr_word = pult_data_tr3;
        3'd4:    panel_data_tr_word = pult_data_tr4;
        3'd5:    panel_data_tr_word = pult_data_tr5;
        3'd6:    panel_data_tr_word = pult_data_tr6;
        3'd7:    panel_data_tr_word = pult_data_tr7;
        default: panel_data_tr_word = 48'd0;
      endcase
    end
  endfunction

  // Program 9 overlays physical 1..6 with the hardwired ROM.  Address 7 stays
  // TR7.  Data reads (ARX 6) use the same overlay through the mirrored pult.
  wire [47:0] panel_fetch_word =
      ((pult_program_i == 4'd9) && (cpu_fetch_addr >= 15'd1) &&
       (cpu_fetch_addr <= 15'd6) && pult_rom_hit)
        ? pult_rom_rdata : panel_tr_word(cpu_fetch_addr[2:0]);
  wire [47:0] panel_data_word =
      ((pult_program_i == 4'd9) && (cpu_mem_addr >= 15'd1) &&
       (cpu_mem_addr <= 15'd6) && pult_data_rom_hit)
        ? pult_data_rom_rdata : panel_data_tr_word(cpu_mem_addr[2:0]);

  // ---------------------------------------------------------------------------
  // CPU boundary.
  // ---------------------------------------------------------------------------
  logic [14:0] cpu_fetch_addr;
  logic [16:0] cpu_fetch_paddr;
  logic        cpu_fetch_req;
  logic        cpu_fetch_ready;
  logic [47:0] cpu_fetch_data;
  logic        cpu_fetch_error;

  logic        cpu_mem_req;
  logic        cpu_mem_write;
  logic [14:0] cpu_mem_addr;
  logic [16:0] cpu_mem_paddr;
  logic [47:0] cpu_mem_wdata;
  logic [5:0]  cpu_mem_be;
  logic [1:0]  cpu_mem_size;
  logic        cpu_mem_ready;
  logic [47:0] cpu_mem_rdata;
  logic        cpu_mem_error;

  logic        cpu_xc_req;
  logic [6:0]  cpu_xc_opcode;
  logic [14:0] cpu_xc_ea;
  logic [14:0] cpu_xc_m14;
  logic [47:0] cpu_xc_a;
  logic [5:0]  cpu_xc_r;
  logic [14:0] cpu_xc_return_k;
  logic        cpu_xc_return_h;
  logic        cpu_xc_supervisor;
  logic        cpu_xc_privileged;
  logic        cpu_xc_vector_valid;
  logic [8:0]  cpu_xc_vector_addr;
  logic        cpu_reg002_we;
  logic [7:0]  cpu_reg002_addr;
  logic [47:0] cpu_reg002_data;
  logic        cpu_extvec_commit;
  logic [14:0] cpu_extvec_k;
  logic        cpu_extvec_h;

  logic        core_boot_load;
  logic [14:0] core_boot_k;
  logic        core_boot_h;
  logic        fix_load_q;
  logic [14:0] fix_k_q;
  logic        fix_h_q;

  // Boot source priority: tap repair > pult CPU start > external TB start.
  // In sequencer mode the pult loads pages itself and the TB starts the DD at
  // 1000, so the CPU must not also auto-start at physical 1.
  localparam bit USE_SEQ = PULT_SEQUENCER;
  wire pult_cpu_boot = USE_SEQ ? 1'b0 : pult_boot_go;
  assign core_boot_load = fix_load_q | pult_cpu_boot | ext_boot_load_i;
  assign core_boot_k    = fix_load_q ? fix_k_q :
                          pult_cpu_boot ? pult_boot_k : ext_boot_k_i;
  assign core_boot_h    = fix_load_q ? fix_h_q :
                          pult_cpu_boot ? pult_boot_h : ext_boot_h_i;

  // Panel access is physical and supervisor-only.
  // The switch-register panel is physical low memory only.  A 17-bit MMU
  // address with high bits set must go to DRAM, never aliases to TR1..TR7.
  wire panel_fetch_hit = cpu_fetch_req && mmu_supervisor_o &&
                         (cpu_fetch_paddr[16:15] == 2'b00) &&
                         (cpu_fetch_paddr[14:0] >= 15'd1) &&
                         (cpu_fetch_paddr[14:0] <= 15'd7);
  wire panel_data_hit  = cpu_mem_req && !cpu_mem_write && mmu_supervisor_o &&
                         (cpu_mem_paddr[16:15] == 2'b00) &&
                         (cpu_mem_paddr[14:0] >= 15'd1) &&
                         (cpu_mem_paddr[14:0] <= 15'd7);
  wire panel_write_hit = cpu_mem_req && cpu_mem_write && mmu_supervisor_o &&
                         (cpu_mem_paddr[16:15] == 2'b00) &&
                         (cpu_mem_paddr[14:0] >= 15'd1) &&
                         (cpu_mem_paddr[14:0] <= 15'd7);

  // ---------------------------------------------------------------------------
  // CPU <-> bus adaptation, with the physical panel bypass.
  // ---------------------------------------------------------------------------
  logic        bus_fetch_req;
  logic [23:0] bus_fetch_addr;
  logic        bus_fetch_ready;
  logic [47:0] bus_fetch_rdata;
  logic        bus_fetch_error;

  logic        bus_data_req;
  logic        bus_data_write;
  logic [23:0] bus_data_addr;
  logic [47:0] bus_data_wdata;
  logic [5:0]  bus_data_be;
  logic [1:0]  bus_data_size;
  logic        bus_data_ready;
  logic [47:0] bus_data_rdata;
  logic        bus_data_error;

  assign bus_fetch_req  = cpu_fetch_req && !panel_fetch_hit;
  assign bus_fetch_addr = {7'd0, cpu_fetch_paddr};
  assign cpu_fetch_ready = panel_fetch_hit ? 1'b1 : bus_fetch_ready;
  assign cpu_fetch_data  = panel_fetch_hit ? panel_fetch_word
                                           : bus_fetch_rdata;
  assign cpu_fetch_error = panel_fetch_hit ? 1'b0 : bus_fetch_error;

  assign bus_data_req   = cpu_mem_req && !panel_data_hit && !panel_write_hit;
  assign bus_data_write = cpu_mem_write;
  assign bus_data_addr  = {7'd0, cpu_mem_paddr};
  assign bus_data_wdata = cpu_mem_wdata;
  assign bus_data_be    = cpu_mem_be;
  assign bus_data_size  = cpu_mem_size;
  assign cpu_mem_ready  = (panel_data_hit || panel_write_hit)
                          ? 1'b1 : bus_data_ready;
  assign cpu_mem_rdata  = panel_data_hit ? panel_data_word
                                         : bus_data_rdata;
  assign cpu_mem_error  = (panel_data_hit || panel_write_hit)
                          ? 1'b0 : bus_data_error;

  // ---------------------------------------------------------------------------
  // Native privileged I/O.
  // ---------------------------------------------------------------------------
  logic        nat_mem_req;
  logic        nat_mem_we;
  logic [16:0] nat_mem_addr;
  logic [47:0] nat_mem_wdata;
  logic [47:0] nat_mem_rdata;
  logic        nat_mem_ready;
  logic        nat_media_req;
  logic        nat_media_we;
  logic [1:0]  nat_media_ctrl;
  logic [11:0] nat_media_zone;
  logic [10:0] nat_media_word;
  logic [47:0] nat_media_wdata;
  logic [47:0] nat_acc_out;
  // CPU external-interrupt acknowledge: the native controller drops the
  // request line for one cycle so a held GRP/MGRP cause re-arms the CPU's
  // edge latch.
  logic        native_irq_ack;
  logic        nat_acc_we;
  logic        nat_rp_we;
  logic [2:0]  nat_rp_index;
  logic [47:0] nat_rp_data;
  logic        nat_rz_we;
  logic [1:0]  nat_rz_index;
  logic [7:0]  nat_rz_data;
  logic        nat_ruu_bro, nat_ruu_pkp, nat_ruu_pkl;

  logic        tap_cmd_valid;
  logic [5:0]  tap_cmd_opcode;
  logic [14:0] tap_cmd_aex;
  logic [47:0] tap_cmd_acc;

  logic        tap_vec_seen_q;
  logic        tap_cmd_pending_q;
  logic        tap_redir_pending_q;
  logic [6:0]  tap_op_q;
  logic [14:0] tap_ea_q;
  logic [47:0] tap_a_q;
  logic        xc_cmd_valid;
  logic [5:0]  xc_cmd_opcode;
  logic [14:0] xc_cmd_aex;
  logic [47:0] xc_cmd_acc;
  logic        xc_cmd_pending_q;
  logic        xc_native_done;
  logic        core002_pending_q;
  logic [7:0]  core002_addr_q;
  logic [47:0] core002_data_q;
  logic        extvec_seen_q;
  wire         extvec_pulse = cpu_extvec_commit && !extvec_seen_q;

  // The legacy tap remains for OP_MOD (002) addresses the core does not own.
  // 032/033 no longer appear here: xc_native_i routes them through the clean
  // ext req/done service, so the CPU never asserts the guest vector for them.
  wire tap_native = cpu_xc_vector_valid &&
                    ((cpu_xc_opcode == 7'o2) ||
                     (cpu_xc_opcode == 7'o33) ||
                     (cpu_xc_opcode == 7'o32));

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      tap_vec_seen_q      <= 1'b0;
      tap_cmd_pending_q   <= 1'b0;
      tap_redir_pending_q <= 1'b0;
      tap_op_q            <= 7'd0;
      tap_ea_q            <= 15'd0;
      tap_a_q             <= 48'd0;
      core002_pending_q   <= 1'b0;
      core002_addr_q      <= 8'd0;
      core002_data_q      <= 48'd0;
      extvec_seen_q       <= 1'b0;
      tap_cmd_valid       <= 1'b0;
      tap_cmd_opcode      <= 6'd0;
      tap_cmd_aex         <= 15'd0;
      tap_cmd_acc         <= 48'd0;
      xc_cmd_valid        <= 1'b0;
      xc_cmd_opcode       <= 6'd0;
      xc_cmd_aex          <= 15'd0;
      xc_cmd_acc          <= 48'd0;
      xc_cmd_pending_q    <= 1'b0;
      fix_load_q          <= 1'b0;
      fix_k_q             <= 15'd0;
      fix_h_q             <= 1'b0;
    end else begin
      tap_cmd_valid <= 1'b0;
      xc_cmd_valid  <= 1'b0;
      fix_load_q    <= 1'b0;
      extvec_seen_q <= cpu_extvec_commit;

      // Native privileged completion (032/033): the CPU holds the
      // instruction in EX_REQ until xc_done_i.  Issue exactly one one-cycle
      // native_io command for the request, deferred while the tap or a DMA
      // owns native_io.  xc_cmd_pending_q both prevents a duplicate command
      // and gates the completion below.
      if (!cpu_xc_req) begin
        xc_cmd_pending_q <= 1'b0;
      end else if (!xc_cmd_pending_q && !native_busy_o &&
                   !tap_cmd_pending_q && !tap_cmd_valid &&
                   !core002_pending_q &&
                   ((cpu_xc_opcode == 7'o33) ||
                    (cpu_xc_opcode == 7'o32))) begin
        xc_cmd_valid     <= 1'b1;
        xc_cmd_pending_q <= 1'b1;
        xc_cmd_opcode    <= cpu_xc_opcode[5:0];
        xc_cmd_aex       <= cpu_xc_ea;
        xc_cmd_acc       <= cpu_xc_a;
      end

      // Rising edge of a native guest vector.
      if (tap_native && !tap_vec_seen_q) begin
        tap_vec_seen_q      <= 1'b1;
        tap_cmd_pending_q   <= 1'b1;
        tap_redir_pending_q <= 1'b1;
        tap_op_q            <= cpu_xc_opcode;
        tap_ea_q            <= cpu_xc_ea;
        tap_a_q             <= cpu_xc_a;
      end
      if (!cpu_xc_vector_valid)
        tap_vec_seen_q <= 1'b0;

      // One-cycle command pulse, deferred while a previous DMA or a native
      // 032/033 completion owns native_io.
      if (tap_cmd_pending_q && !native_busy_o &&
          !xc_cmd_pending_q && !xc_cmd_valid) begin
        tap_cmd_valid  <= 1'b1;
        tap_cmd_opcode <= (tap_op_q == 7'o33) ? 6'o33 :
                          (tap_op_q == 7'o32) ? 6'o32 : 6'o02;
        tap_cmd_aex    <= tap_ea_q;
        tap_cmd_acc    <= tap_a_q;
        tap_cmd_pending_q <= 1'b0;
      end

      // Mirror the core-owned 002 036/037 writes into native_io so its
      // MGRP/GRP and device interrupt mask stay coherent.  The core keeps
      // its own architectural copy; this is an additional observe-only tap.
      if (cpu_reg002_we &&
          ((cpu_reg002_addr == 8'o36) || (cpu_reg002_addr == 8'o37))) begin
        core002_pending_q <= 1'b1;
        core002_addr_q    <= cpu_reg002_addr;
        core002_data_q    <= cpu_reg002_data;
      end else if (core002_pending_q && !tap_cmd_pending_q &&
                   !tap_cmd_valid && !xc_cmd_pending_q &&
                   !xc_cmd_valid && !tap_native && !native_busy_o) begin
        tap_cmd_valid     <= 1'b1;
        tap_cmd_opcode    <= 6'o02;
        tap_cmd_aex       <= {7'd0, core002_addr_q};
        tap_cmd_acc       <= core002_data_q;
        core002_pending_q <= 1'b0;
      end

      // Replace the guest-vector branch at retire with the sequential next
      // half-word.  k_o/h_o are the retiring instruction's own K/H; the next
      // half is (K,1) for a left half and (K+1,0) for a right half.  The exact
      // vector-retire tag selects this instruction, not an older same-opcode
      // instruction.
      if (tap_redir_pending_q && extvec_pulse) begin
        fix_load_q <= 1'b1;
        fix_k_q    <= h_o ? (k_o + 15'd1) : k_o;
        fix_h_q    <= ~h_o;
        tap_redir_pending_q <= 1'b0;
      end
    end
  end

  // One native_io command stream: the 002 tap and the 032/033 native
  // completion are mutually excluded by their pending/valid handshakes above.
  wire        native_cmd_valid_w  = tap_cmd_valid | xc_cmd_valid;
  wire [5:0]  native_cmd_opcode_w = tap_cmd_valid ? tap_cmd_opcode
                                                  : xc_cmd_opcode;
  wire [14:0] native_cmd_ea_w     = tap_cmd_valid ? tap_cmd_aex
                                                  : xc_cmd_aex;
  wire [47:0] native_cmd_acc_w    = tap_cmd_valid ? tap_cmd_acc
                                                  : xc_cmd_acc;

  assign native_cmd_valid_o  = native_cmd_valid_w;
  assign native_cmd_opcode_o = native_cmd_opcode_w;
  assign native_cmd_ea_o     = native_cmd_ea_w;
  assign native_cmd_acc_o    = native_cmd_acc_w;
  // A native 032/033 completion is only valid for the command this CPU
  // actually issued, never for an older tap/DMA done pulse.
  assign xc_native_done      = native_done_o && xc_cmd_pending_q;
  assign tap_vec_valid_o     = cpu_xc_vector_valid;
  assign tap_vec_addr_o      = cpu_xc_vector_addr;
  assign tap_opcode_o        = cpu_xc_opcode;
  assign tap_ea_o            = cpu_xc_ea;
  assign tap_acc_o           = cpu_xc_a;
  assign tap_issued_o        = native_cmd_valid_w;
  assign tap_retire_o        = extvec_pulse;
  assign tap_retire_k_o      = k_o;
  assign tap_retire_h_o      = h_o;
  assign pult_seq_busy_o     = seq_busy;
  assign pult_seq_done_o     = seq_done;
  assign pult_seq_jump_o     = seq_jump;
  assign pult_seq_jump_addr_o = seq_jump_addr;
  assign cpu_reg002_we_o     = cpu_reg002_we;
  assign cpu_reg002_addr_o   = cpu_reg002_addr;
  assign cpu_reg002_data_o   = cpu_reg002_data;

  besm6_native_io #(
    .EXT32_ENABLE(EXT32_ENABLE),
    .PRINTER_PRESENT(1'b1),
    .CONSUL_PRESENT(1'b1),
    .MUX_PRESENT(1'b0),
    .TIMER_RATE_HZ(TIMER_RATE_HZ),
    .TIMER_DIV(TIMER_DIV)
  ) u_native_io (
    .clk(clk),
    .rst(rst),
    .cmd_valid(native_cmd_valid_w),
    .cmd_opcode(native_cmd_opcode_w),
    .aex(native_cmd_ea_w),
    .acc_in(native_cmd_acc_w),
    .supervisor(1'b1),
    .enable(1'b1),
    .ext32_en(1'b1),
    .acc_out(nat_acc_out),
    .acc_we(nat_acc_we),
    .grp(native_grp_o),
    .prp(native_prp_o),
    .irq(native_irq_o),
    .irq_ack_i(native_irq_ack),
    .busy(native_busy_o),
    .done(native_done_o),
    .priv_fault(native_priv_fault_o),
    .illegal(native_illegal_o),
    .stub(native_stub_o),
    .rp_we(nat_rp_we),
    .rp_index(nat_rp_index),
    .rp_data(nat_rp_data),
    .rz_we(nat_rz_we),
    .rz_index(nat_rz_index),
    .rz_data(nat_rz_data),
    .ruu_bro(nat_ruu_bro),
    .ruu_pkp(nat_ruu_pkp),
    .ruu_pkl(nat_ruu_pkl),
    .panel1_i(pult_tr1),
    .panel2_i(pult_tr2),
    .panel3_i(pult_tr3),
    .panel4_i(pult_tr4),
    .panel5_i(pult_tr5),
    .panel6_i(pult_tr6),
    .panel7_i(pult_tr7),
    .panel1_o(),
    .panel2_o(),
    .panel3_o(),
    .panel4_o(),
    .panel5_o(),
    .panel6_o(),
    .panel7_o(),
    .panel_req_i(pult_panel_req),
    .timer_tick_i(timer_tick_i),
    .mem_req(nat_mem_req),
    .mem_we(nat_mem_we),
    .mem_addr(nat_mem_addr),
    .mem_wdata(nat_mem_wdata),
    .mem_rdata(nat_mem_rdata),
    .mem_ready(nat_mem_ready),
    .media_req(nat_media_req),
    .media_we(nat_media_we),
    .media_ctrl(nat_media_ctrl),
    .media_zone(nat_media_zone),
    .media_word(nat_media_word),
    .media_wdata(nat_media_wdata),
    .media_rdata(media_rdata_i),
    .media_ready(media_ready_i),
    .media_present_i(media_present_i),
    .consul_rx_data_i(console_rx_data_i),
    .consul_rx_valid_i(console_rx_valid_i),
    .consul_tx_data_o(console_tx_data_o),
    .consul_tx_unit_o(console_tx_unit_o),
    .consul_tx_we_o(console_tx_we_o),
    .prn_ctrl_o(),
    .prn_unit_o(),
    .prn_ctrl_we_o(),
    .prn_hammer_o(),
    .prn_hammer_pos_o(),
    .prn_hammer_unit_o(),
    .prn_hammer_we_o(),
    .mux_tx_o(),
    .mux_tx_we_o(),
    .mux_rx_i(16'd0),
    .mux_rx_valid_i(1'b0),
    .tty_out_o(tty_out_o),
    .tty_out_we_o(tty_out_we_o),
    .tty_in_i(tty_in_i),
    .ready_o(),
    .ready2_o(),
    .oshm_o(),
    .tableau_o()
  );

  // The pult sequencer and native I/O share the single media port.  The
  // sequencer only runs during the page-load phase; native I/O is idle then.
  assign media_req_o   = seq_busy ? seq_media_req : nat_media_req;
  assign media_we_o    = seq_busy ? 1'b0 : nat_media_we;
  assign media_ctrl_o  = seq_busy ? 2'd1 : nat_media_ctrl;
  assign media_zone_o  = seq_busy ? seq_media_zone : nat_media_zone;
  assign media_word_o  = seq_busy ? seq_media_word : nat_media_word;
  assign media_wdata_o = seq_busy ? 48'd0 : nat_media_wdata;

  // The core's GRP read sees device bits as wired; 002 037 cannot clear them.
  wire [47:0] core_grp_wired = native_grp_o;

  // ---------------------------------------------------------------------------
  // Memory bus and controller.
  // ---------------------------------------------------------------------------
  logic        mc_req;
  logic        mc_write;
  logic [23:0] mc_addr;
  logic [47:0] mc_wdata;
  logic [5:0]  mc_be;
  logic [1:0]  mc_size;
  logic [1:0]  mc_src;
  logic        mc_ready;
  logic [47:0] mc_rdata;
  logic        mc_error;

  logic        mc_fetch_req;
  logic        mc_fetch_ready;
  logic [47:0] mc_fetch_rdata;
  logic        mc_fetch_error;
  logic        mc_data_req;
  logic        mc_data_ready;
  logic [47:0] mc_data_rdata;
  logic        mc_data_error;

  logic        host_pending_q;
  logic [16:0] host_addr_q;
  logic [47:0] host_wdata_q;

  logic        service_req;
  logic        service_write;
  logic [23:0] service_addr;
  logic [47:0] service_wdata;
  logic        service_ready;
  logic [47:0] service_rdata;
  logic        service_error;

  // Host write owns the service master until the bus completes it.
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      host_pending_q <= 1'b0;
      host_addr_q    <= 17'd0;
      host_wdata_q   <= 48'd0;
    end else if (host_mem_we_i && !host_pending_q) begin
      host_pending_q <= 1'b1;
      host_addr_q    <= host_mem_addr_i;
      host_wdata_q   <= host_mem_wdata_i;
    end else if (host_pending_q && service_ready) begin
      host_pending_q <= 1'b0;
    end
  end

  assign host_mem_busy_o = host_pending_q;

  assign service_req   = host_pending_q ? 1'b1 :
                         seq_mem_we ? 1'b1 : nat_mem_req;
  assign service_write = host_pending_q ? 1'b1 :
                         seq_mem_we ? 1'b1 : nat_mem_we;
  assign service_addr  = host_pending_q ? {7'd0, host_addr_q} :
                         seq_mem_we ? {7'd0, seq_mem_addr} :
                                      {7'd0, nat_mem_addr};
  assign service_wdata = host_pending_q ? host_wdata_q :
                         seq_mem_we ? seq_mem_wdata : nat_mem_wdata;

  assign seq_mem_ready = seq_mem_we ? service_ready : 1'b0;
  assign nat_mem_ready = (host_pending_q || seq_mem_we) ? 1'b0 : service_ready;
  assign nat_mem_rdata = service_rdata;

  besm6_bus u_bus (
    .clk(clk),
    .rst(rst),
    .refresh_req_i(1'b0),
    .refresh_ack_o(),
    .fetch_req_i(bus_fetch_req),
    .fetch_write_i(1'b0),
    .fetch_addr_i(bus_fetch_addr),
    .fetch_wdata_i(48'd0),
    .fetch_be_i(6'h3F),
    .fetch_size_i(2'd0),
    .fetch_ready_o(bus_fetch_ready),
    .fetch_rdata_o(bus_fetch_rdata),
    .fetch_error_o(bus_fetch_error),
    .data_req_i(bus_data_req),
    .data_write_i(bus_data_write),
    .data_addr_i(bus_data_addr),
    .data_wdata_i(bus_data_wdata),
    .data_be_i(bus_data_be),
    .data_size_i(bus_data_size),
    .data_ready_o(bus_data_ready),
    .data_rdata_o(bus_data_rdata),
    .data_error_o(bus_data_error),
    .service_req_i(service_req),
    .service_write_i(service_write),
    .service_addr_i(service_addr),
    .service_wdata_i(service_wdata),
    .service_be_i(6'h3F),
    .service_size_i(2'd0),
    .service_ready_o(service_ready),
    .service_rdata_o(service_rdata),
    .service_error_o(service_error),
    .mc_req_o(mc_req),
    .mc_write_o(mc_write),
    .mc_addr_o(mc_addr),
    .mc_wdata_o(mc_wdata),
    .mc_be_o(mc_be),
    .mc_size_o(mc_size),
    .mc_src_o(mc_src),
    .mc_ready_i(mc_ready),
    .mc_rdata_i(mc_rdata),
    .mc_error_i(mc_error)
  );

  assign mc_fetch_req = mc_req && (mc_src == 2'd1);
  assign mc_data_req  = mc_req && (mc_src != 2'd1);
  assign mc_ready     = (mc_src == 2'd1) ? mc_fetch_ready : mc_data_ready;
  assign mc_rdata     = (mc_src == 2'd1) ? mc_fetch_rdata : mc_data_rdata;
  assign mc_error     = (mc_src == 2'd1) ? mc_fetch_error : mc_data_error;

  logic [PHYS_ADDR_W-1:0] mem_req_addr;
  logic                   mem_req_write;
  logic [47:0]            mem_req_wdata;
  logic [5:0]             mem_req_be;
  logic                   mem_req_valid;
  logic                   mem_ready;
  logic [47:0]            mem_rdata;
  logic                   mem_error;
  logic [8:0]             page_index;
  logic                   page_fault;
  logic                   write_error;

  besm6_mem_controller #(
    .ADDR_W(PHYS_ADDR_W)
  ) u_mc (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .data_req_i(mc_data_req),
    .data_write_i(mc_write),
    .data_addr_i(mc_addr),
    .data_wdata_i(mc_wdata),
    .data_be_i(mc_be),
    .data_size_i(mc_size),
    .data_ready_o(mc_data_ready),
    .data_rdata_o(mc_data_rdata),
    .data_error_o(mc_data_error),
    .fetch_req_i(mc_fetch_req),
    .fetch_addr_i(mc_addr),
    .fetch_ready_o(mc_fetch_ready),
    .fetch_rdata_o(mc_fetch_rdata),
    .fetch_error_o(mc_fetch_error),
    .mem_req_o(mem_req_valid),
    .mem_write_o(mem_req_write),
    .mem_addr_o(mem_req_addr),
    .mem_wdata_o(mem_req_wdata),
    .mem_be_o(mem_req_be),
    .mem_ready_i(mem_ready),
    .mem_rdata_i(mem_rdata),
    .mem_error_i(mem_error),
    .page_write_protect_i(1'b0),
    .refresh_busy_i(1'b0),
    .page_index_o(page_index),
    .page_fault_o(page_fault),
    .write_error_o(write_error)
  );

  generate
    if (MEM_PROFILE >= 2) begin : g_mem128
      besm6_mem_sim128k #(
        .WORDS(MEM_WORDS),
        .ADDR_W(PHYS_ADDR_W),
        .ZERO_INIT(1'b1)
      ) u_mem (
        .clk(clk),
        .rst(rst),
        .req_i(mem_req_valid),
        .write_i(mem_req_write),
        .addr_i(mem_req_addr),
        .wdata_i(mem_req_wdata),
        .be_i(mem_req_be),
        .ready_o(mem_ready),
        .rdata_o(mem_rdata),
        .error_o(mem_error)
      );
    end else begin : g_mem32
      besm6_mem_bsram #(
        .WORDS(MEM_WORDS),
        .ADDR_W(PHYS_ADDR_W)
      ) u_mem (
        .clk(clk),
        .rst(rst),
        .req_i(mem_req_valid),
        .write_i(mem_req_write),
        .addr_i(mem_req_addr),
        .wdata_i(mem_req_wdata),
        .ready_o(mem_ready),
        .rdata_o(mem_rdata),
        .error_o(mem_error)
      );
    end
  endgenerate

  // ---------------------------------------------------------------------------
  // Pipeline core.
  // ---------------------------------------------------------------------------
  besm6_cpu_top_pipe u_cpu (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .privileged_i(1'b1),
    .boot_load_i(core_boot_load),
    .boot_k_i(core_boot_k),
    .boot_h_i(core_boot_h),

    .fetch_addr_o(cpu_fetch_addr),
    .fetch_paddr_o(cpu_fetch_paddr),
    .fetch_req_o(cpu_fetch_req),
    .fetch_ready_i(cpu_fetch_ready),
    .fetch_data_i(cpu_fetch_data),
    .fetch_error_i(cpu_fetch_error),

    .mem_req_o(cpu_mem_req),
    .mem_write_o(cpu_mem_write),
    .mem_addr_o(cpu_mem_addr),
    .mem_paddr_o(cpu_mem_paddr),
    .mem_wdata_o(cpu_mem_wdata),
    .mem_be_o(cpu_mem_be),
    .mem_size_o(cpu_mem_size),
    .mem_ready_i(cpu_mem_ready),
    .mem_rdata_i(cpu_mem_rdata),
    .mem_error_i(cpu_mem_error),

    .xc_req_o(cpu_xc_req),
    .xc_opcode_o(cpu_xc_opcode),
    .xc_ea_o(cpu_xc_ea),
    .xc_m14_o(cpu_xc_m14),
    .xc_a_o(cpu_xc_a),
    .xc_r_o(cpu_xc_r),
    .xc_return_k_o(cpu_xc_return_k),
    .xc_return_h_o(cpu_xc_return_h),
    .xc_supervisor_o(cpu_xc_supervisor),
    .xc_privileged_o(cpu_xc_privileged),
    .xc_done_i(xc_native_done),
    .xc_a_i(nat_acc_out),
    .xc_a_we_i(nat_acc_we),
    .xc_r_i(6'd0),
    .xc_r_we_i(1'b0),
    .xc_halt_i(1'b0),
    .xc_trap_i(1'b0),
    .xc_unsupported_i(1'b0),
    .xc_vector_i(1'b1),
    .xc_native_i(1'b1),
    .xc_intercept_set_i(1'b0),
    .ext_vector_valid_o(cpu_xc_vector_valid),
    .ext_vector_addr_o(cpu_xc_vector_addr),

    .irq_i(native_irq_o),
    .irq_vector_i(9'o501),
    .irq_ack_o(native_irq_ack),
    .irq_return_k_o(),
    .irq_return_h_o(),
    .irq_supervisor_o(),

    .sup_mode_o(),
    .sup_saved_flags_o(),
    .sup_m26_o(),
    .sup_m27_o(),
    .sup_status_o(),
    .sup_ret_o(),

    .psw_load_we_i(psw_load_we_i),
    .psw_load_i(psw_load_i),
    .ruu_load_we_i(ruu_load_we_i),
    .ruu_load_i(ruu_load_i),
    .grp_wired_i(core_grp_wired),
    .kernel_abi_i(1'b1),
    .mmu_psw_o(mmu_psw_o),
    .mmu_ruu_o(mmu_ruu_o),
    .mmu_supervisor_o(mmu_supervisor_o),
    .mmu_grp_o(mmu_grp_o),
    .mmu_ruu_ctrl_o(),
    .mmu_eret_o(mmu_eret_o),
    .mmu_eret_valid_o(mmu_eret_valid_o),
    .mmu_spsw_o(mmu_spsw_o),
    .mmu_fault_o(mmu_fault_o),
    .mmu_fault_kind_o(mmu_fault_kind_o),
    .mmu_fault_page_o(mmu_fault_page_o),
    .reg002_we_o(cpu_reg002_we),
    .reg002_addr_o(cpu_reg002_addr),
    .reg002_data_o(cpu_reg002_data),
    .ext_vector_commit_o(cpu_extvec_commit),
    .ext_vector_commit_k_o(cpu_extvec_k),
    .ext_vector_commit_h_o(cpu_extvec_h),

    .dbg_arm_valid_i(1'b0),
    .dbg_arm_xfer_i(15'd0),
    .dbg_arm_mode_i(2'd0),
    .dbg_arm_watch_i(15'd0),
    .dbg_arm_cont_i(15'd0),
    .dbg_prev_abort_o(),
    .dbg_fetch_armed_o(),
    .dbg_mem_armed_o(),
    .dbg_mode_o(),
    .dbg_watch_addr_o(),
    .dbg_hit_o(),
    .dbg_hit_cont_o(),

    .commit_o(commit_o),
    .halt_o(halt_o),
    .trap_o(trap_o),
    .unsupported_o(unsupported_o),
    .valid_o(),
    .hold_o(),
    .retired_o(retired_o),
    .opcode_o(opcode_o),
    .stage_o(),
    .a_o(a_o),
    .y_o(),
    .r_o(),
    .k_o(k_o),
    .h_o(h_o),
    .c_o(c_o),
    .c_active_o(c_active_o),
    .ea_o(ea_o),
    .effective_addr_o(),
    .m_flat_o()
  );

endmodule

`endif  // BESM6_NATIVE_SOC_TOP_SV
