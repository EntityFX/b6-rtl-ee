// Auto-generated block-level timing harness for besm6_core_pipe (ECP5).
// Do not edit by hand; regenerate with synth/ecp5/gen_ooc_wrapper.ps1.
//
// Why: besm6_core_pipe exposes 1672 top-level port bits (127 ports) but an
// ECP5-85F CABGA381 package has only 205 user I/O. nextpnr therefore cannot
// place the bare core as a pin-level design.  This harness keeps the core
// unchanged inside a wrapper with only clk/rst pins: every core input is
// driven by a free-running LFSR (so no logic is constant-folded) and every
// core output is captured by a keep-marked register (so all output cones
// stay in the netlist).  It measures block-internal register-to-register
// timing, not board I/O timing.

module besm6_core_pipe_ooc (
  input logic clk,
  input logic rst
);
  localparam int ADDR_W = 15;
  localparam int WORD_W = 48;
  localparam int CNT_W  = 3;

  logic [63:0] lfsr;
  always_ff @(posedge clk) begin
    if (rst) lfsr <= 64'h0123456789ABCDEF;
    else     lfsr <= {lfsr[62:0], lfsr[63] ^ lfsr[62] ^ lfsr[60] ^ lfsr[59]};
  end

  logic  boot_load_i;
  assign boot_load_i = ({lfsr, lfsr} >> 0);
  logic [ADDR_W-1:0] boot_k_i;
  assign boot_k_i = ({lfsr, lfsr} >> 11);
  logic  boot_h_i;
  assign boot_h_i = ({lfsr, lfsr} >> 22);
  logic  clear_i;
  assign clear_i = ({lfsr, lfsr} >> 33);
  logic  completion_held_i;
  assign completion_held_i = ({lfsr, lfsr} >> 44);
  logic  fault_i;
  assign fault_i = ({lfsr, lfsr} >> 55);
  logic  xc_intercept_set_i;
  assign xc_intercept_set_i = ({lfsr, lfsr} >> 2);
  (* keep *) logic  intercept_pending_o;
  (* keep *) logic  cap_intercept_pending_o;
  (* keep *) logic  intercept_taken_o;
  (* keep *) logic  cap_intercept_taken_o;
  logic  flush_all_i;
  assign flush_all_i = ({lfsr, lfsr} >> 35);
  logic  redirect_i;
  assign redirect_i = ({lfsr, lfsr} >> 46);
  logic [ADDR_W-1:0] redirect_k_i;
  assign redirect_k_i = ({lfsr, lfsr} >> 57);
  logic  redirect_h_i;
  assign redirect_h_i = ({lfsr, lfsr} >> 4);
  logic  ext_skip_half_i;
  assign ext_skip_half_i = ({lfsr, lfsr} >> 15);
  (* keep *) logic  ext_req_o;
  (* keep *) logic  cap_ext_req_o;
  (* keep *) logic [6:0] ext_opcode_o;
  (* keep *) logic [6:0] cap_ext_opcode_o;
  (* keep *) logic [14:0] ext_ea_o;
  (* keep *) logic [14:0] cap_ext_ea_o;
  (* keep *) logic [14:0] ext_m14_o;
  (* keep *) logic [14:0] cap_ext_m14_o;
  (* keep *) logic [47:0] ext_a_o;
  (* keep *) logic [47:0] cap_ext_a_o;
  (* keep *) logic [5:0] ext_r_o;
  (* keep *) logic [5:0] cap_ext_r_o;
  logic  ext_done_i;
  assign ext_done_i = ({lfsr, lfsr} >> 28);
  logic [47:0] ext_a_i;
  assign ext_a_i = ({lfsr, lfsr} >> 39);
  logic  ext_a_we_i;
  assign ext_a_we_i = ({lfsr, lfsr} >> 50);
  logic [5:0] ext_r_i;
  assign ext_r_i = ({lfsr, lfsr} >> 61);
  logic  ext_r_we_i;
  assign ext_r_we_i = ({lfsr, lfsr} >> 8);
  logic  ext_halt_i;
  assign ext_halt_i = ({lfsr, lfsr} >> 19);
  logic  ext_trap_i;
  assign ext_trap_i = ({lfsr, lfsr} >> 30);
  logic  ext_vector_i;
  assign ext_vector_i = ({lfsr, lfsr} >> 41);
  (* keep *) logic  ext_busy_o;
  (* keep *) logic  cap_ext_busy_o;
  (* keep *) logic  ext_done_o;
  (* keep *) logic  cap_ext_done_o;
  (* keep *) logic  ext_vector_valid_o;
  (* keep *) logic  cap_ext_vector_valid_o;
  (* keep *) logic [8:0] ext_vector_addr_o;
  (* keep *) logic [8:0] cap_ext_vector_addr_o;
  (* keep *) logic  ext_supervisor_o;
  (* keep *) logic  cap_ext_supervisor_o;
  (* keep *) logic  fetch_req_o;
  (* keep *) logic  cap_fetch_req_o;
  (* keep *) logic [ADDR_W-1:0] fetch_addr_o;
  (* keep *) logic [ADDR_W-1:0] cap_fetch_addr_o;
  logic  fetch_ready_i;
  assign fetch_ready_i = ({lfsr, lfsr} >> 1);
  logic [WORD_W-1:0] fetch_data_i;
  assign fetch_data_i = ({lfsr, lfsr} >> 12);
  logic  fetch_fault_i;
  assign fetch_fault_i = ({lfsr, lfsr} >> 23);
  (* keep *) logic  data_req_o;
  (* keep *) logic  cap_data_req_o;
  (* keep *) logic  data_write_o;
  (* keep *) logic  cap_data_write_o;
  (* keep *) logic [ADDR_W-1:0] data_addr_o;
  (* keep *) logic [ADDR_W-1:0] cap_data_addr_o;
  (* keep *) logic [WORD_W-1:0] data_wdata_o;
  (* keep *) logic [WORD_W-1:0] cap_data_wdata_o;
  logic  data_ready_i;
  assign data_ready_i = ({lfsr, lfsr} >> 14);
  logic [WORD_W-1:0] data_rdata_i;
  assign data_rdata_i = ({lfsr, lfsr} >> 25);
  (* keep *) logic [49:0] store_word_o;
  (* keep *) logic [49:0] cap_store_word_o;
  (* keep *) logic [399:0] store_buffer_flat_o;
  (* keep *) logic [399:0] cap_store_buffer_flat_o;
  (* keep *) logic  store_forward_hit_o;
  (* keep *) logic  cap_store_forward_hit_o;
  logic  data_fault_i;
  assign data_fault_i = ({lfsr, lfsr} >> 5);
  logic  invalidate_valid_i;
  assign invalidate_valid_i = ({lfsr, lfsr} >> 16);
  logic [ADDR_W-1:0] invalidate_addr_i;
  assign invalidate_addr_i = ({lfsr, lfsr} >> 27);
  (* keep *) logic [ADDR_W-1:0] if_pc_k_o;
  (* keep *) logic [ADDR_W-1:0] cap_if_pc_k_o;
  (* keep *) logic  if_pc_h_o;
  (* keep *) logic  cap_if_pc_h_o;
  (* keep *) logic  if_stalled_o;
  (* keep *) logic  cap_if_stalled_o;
  (* keep *) logic  fifo_empty_o;
  (* keep *) logic  cap_fifo_empty_o;
  (* keep *) logic  fifo_full_o;
  (* keep *) logic  cap_fifo_full_o;
  (* keep *) logic [CNT_W-1:0] fifo_count_o;
  (* keep *) logic [CNT_W-1:0] cap_fifo_count_o;
  (* keep *) logic  if_id_valid_o;
  (* keep *) logic  cap_if_id_valid_o;
  (* keep *) logic [23:0] if_id_w_o;
  (* keep *) logic [23:0] cap_if_id_w_o;
  (* keep *) logic [ADDR_W-1:0] if_id_k_o;
  (* keep *) logic [ADDR_W-1:0] cap_if_id_k_o;
  (* keep *) logic  if_id_h_o;
  (* keep *) logic  cap_if_id_h_o;
  (* keep *) logic [ADDR_W-1:0] if_id_word_addr_o;
  (* keep *) logic [ADDR_W-1:0] cap_if_id_word_addr_o;
  (* keep *) logic  if_id_word_valid_o;
  (* keep *) logic  cap_if_id_word_valid_o;
  (* keep *) logic  if_id_fetch_fault_o;
  (* keep *) logic  cap_if_id_fetch_fault_o;
  (* keep *) logic [ADDR_W-1:0] if_id_pred_next_k_o;
  (* keep *) logic [ADDR_W-1:0] cap_if_id_pred_next_k_o;
  (* keep *) logic  if_id_pred_next_h_o;
  (* keep *) logic  cap_if_id_pred_next_h_o;
  (* keep *) logic  id_ex_valid_o;
  (* keep *) logic  cap_id_ex_valid_o;
  (* keep *) logic [23:0] id_ex_w_o;
  (* keep *) logic [23:0] cap_id_ex_w_o;
  (* keep *) logic [ADDR_W-1:0] id_ex_k_o;
  (* keep *) logic [ADDR_W-1:0] cap_id_ex_k_o;
  (* keep *) logic  id_ex_h_o;
  (* keep *) logic  cap_id_ex_h_o;
  (* keep *) logic  id_ex_fetch_fault_o;
  (* keep *) logic  cap_id_ex_fetch_fault_o;
  (* keep *) logic  ex_wb_valid_o;
  (* keep *) logic  cap_ex_wb_valid_o;
  (* keep *) logic [23:0] ex_wb_w_o;
  (* keep *) logic [23:0] cap_ex_wb_w_o;
  (* keep *) logic [ADDR_W-1:0] ex_wb_k_o;
  (* keep *) logic [ADDR_W-1:0] cap_ex_wb_k_o;
  (* keep *) logic  ex_wb_h_o;
  (* keep *) logic  cap_ex_wb_h_o;
  (* keep *) logic  ex_wb_fetch_fault_o;
  (* keep *) logic  cap_ex_wb_fetch_fault_o;
  (* keep *) logic  hazard_stall_id_o;
  (* keep *) logic  cap_hazard_stall_id_o;
  (* keep *) logic  hazard_stall_if_o;
  (* keep *) logic  cap_hazard_stall_if_o;
  (* keep *) logic  hazard_flush_if_id_o;
  (* keep *) logic  cap_hazard_flush_if_id_o;
  (* keep *) logic  hazard_flush_id_ex_o;
  (* keep *) logic  cap_hazard_flush_id_ex_o;
  (* keep *) logic  hazard_flush_ex_wb_o;
  (* keep *) logic  cap_hazard_flush_ex_wb_o;
  (* keep *) logic [1:0] fwd_a_o;
  (* keep *) logic [1:0] cap_fwd_a_o;
  (* keep *) logic [1:0] fwd_y_o;
  (* keep *) logic [1:0] cap_fwd_y_o;
  (* keep *) logic [1:0] fwd_r_o;
  (* keep *) logic [1:0] cap_fwd_r_o;
  (* keep *) logic [1:0] fwd_c_o;
  (* keep *) logic [1:0] cap_fwd_c_o;
  (* keep *) logic [1:0] fwd_m0_o;
  (* keep *) logic [1:0] cap_fwd_m0_o;
  (* keep *) logic [1:0] fwd_m1_o;
  (* keep *) logic [1:0] cap_fwd_m1_o;
  (* keep *) logic [63:0] retired_o;
  (* keep *) logic [63:0] cap_retired_o;
  (* keep *) logic  retire_o;
  (* keep *) logic  cap_retire_o;
  (* keep *) logic [WORD_W-1:0] a_o;
  (* keep *) logic [WORD_W-1:0] cap_a_o;
  (* keep *) logic [WORD_W-1:0] y_o;
  (* keep *) logic [WORD_W-1:0] cap_y_o;
  (* keep *) logic [5:0] r_o;
  (* keep *) logic [5:0] cap_r_o;
  (* keep *) logic [ADDR_W-1:0] k_o;
  (* keep *) logic [ADDR_W-1:0] cap_k_o;
  (* keep *) logic  h_o;
  (* keep *) logic  cap_h_o;
  (* keep *) logic [ADDR_W-1:0] c_o;
  (* keep *) logic [ADDR_W-1:0] cap_c_o;
  (* keep *) logic  c_active_o;
  (* keep *) logic  cap_c_active_o;
  (* keep *) logic [224:0] m_flat_o;
  (* keep *) logic [224:0] cap_m_flat_o;
  (* keep *) logic  pipe_unsupported_o;
  (* keep *) logic  cap_pipe_unsupported_o;
  (* keep *) logic  pipe_trap_o;
  (* keep *) logic  cap_pipe_trap_o;
  (* keep *) logic  pipe_fatal_o;
  (* keep *) logic  cap_pipe_fatal_o;
  (* keep *) logic  pipe_halted_o;
  (* keep *) logic  cap_pipe_halted_o;
  (* keep *) logic  pipe_fault_o;
  (* keep *) logic  cap_pipe_fault_o;
  (* keep *) logic [1:0] sup_mode_o;
  (* keep *) logic [1:0] cap_sup_mode_o;
  (* keep *) logic [14:0] sup_saved_flags_o;
  (* keep *) logic [14:0] cap_sup_saved_flags_o;
  (* keep *) logic [14:0] sup_m26_o;
  (* keep *) logic [14:0] cap_sup_m26_o;
  (* keep *) logic [14:0] sup_m27_o;
  (* keep *) logic [14:0] cap_sup_m27_o;
  (* keep *) logic [14:0] sup_status_o;
  (* keep *) logic [14:0] cap_sup_status_o;
  (* keep *) logic  sup_ret_o;
  (* keep *) logic  cap_sup_ret_o;
  logic  irq_i;
  assign irq_i = ({lfsr, lfsr} >> 25);
  logic [8:0] irq_vector_i;
  assign irq_vector_i = ({lfsr, lfsr} >> 36);
  (* keep *) logic  irq_ack_o;
  (* keep *) logic  cap_irq_ack_o;
  (* keep *) logic [14:0] irq_return_k_o;
  (* keep *) logic [14:0] cap_irq_return_k_o;
  (* keep *) logic  irq_return_h_o;
  (* keep *) logic  cap_irq_return_h_o;
  (* keep *) logic  irq_supervisor_o;
  (* keep *) logic  cap_irq_supervisor_o;
  logic  dbg_arm_valid_i;
  assign dbg_arm_valid_i = ({lfsr, lfsr} >> 27);
  logic [14:0] dbg_arm_xfer_i;
  assign dbg_arm_xfer_i = ({lfsr, lfsr} >> 38);
  logic [1:0] dbg_arm_mode_i;
  assign dbg_arm_mode_i = ({lfsr, lfsr} >> 49);
  logic [14:0] dbg_arm_watch_i;
  assign dbg_arm_watch_i = ({lfsr, lfsr} >> 60);
  logic [14:0] dbg_arm_cont_i;
  assign dbg_arm_cont_i = ({lfsr, lfsr} >> 7);
  (* keep *) logic [14:0] dbg_prev_abort_o;
  (* keep *) logic [14:0] cap_dbg_prev_abort_o;
  (* keep *) logic  dbg_fetch_armed_o;
  (* keep *) logic  cap_dbg_fetch_armed_o;
  (* keep *) logic  dbg_mem_armed_o;
  (* keep *) logic  cap_dbg_mem_armed_o;
  (* keep *) logic [1:0] dbg_mode_o;
  (* keep *) logic [1:0] cap_dbg_mode_o;
  (* keep *) logic [14:0] dbg_watch_addr_o;
  (* keep *) logic [14:0] cap_dbg_watch_addr_o;
  (* keep *) logic  dbg_hit_o;
  (* keep *) logic  cap_dbg_hit_o;
  (* keep *) logic [14:0] dbg_hit_cont_o;
  (* keep *) logic [14:0] cap_dbg_hit_cont_o;

  (* keep *) besm6_core_pipe u_core (
    .clk(clk),
    .rst(rst)
    ,.boot_load_i(boot_load_i)
    ,.boot_k_i(boot_k_i)
    ,.boot_h_i(boot_h_i)
    ,.clear_i(clear_i)
    ,.completion_held_i(completion_held_i)
    ,.fault_i(fault_i)
    ,.xc_intercept_set_i(xc_intercept_set_i)
    ,.intercept_pending_o(intercept_pending_o)
    ,.intercept_taken_o(intercept_taken_o)
    ,.flush_all_i(flush_all_i)
    ,.redirect_i(redirect_i)
    ,.redirect_k_i(redirect_k_i)
    ,.redirect_h_i(redirect_h_i)
    ,.ext_skip_half_i(ext_skip_half_i)
    ,.ext_req_o(ext_req_o)
    ,.ext_opcode_o(ext_opcode_o)
    ,.ext_ea_o(ext_ea_o)
    ,.ext_m14_o(ext_m14_o)
    ,.ext_a_o(ext_a_o)
    ,.ext_r_o(ext_r_o)
    ,.ext_done_i(ext_done_i)
    ,.ext_a_i(ext_a_i)
    ,.ext_a_we_i(ext_a_we_i)
    ,.ext_r_i(ext_r_i)
    ,.ext_r_we_i(ext_r_we_i)
    ,.ext_halt_i(ext_halt_i)
    ,.ext_trap_i(ext_trap_i)
    ,.ext_vector_i(ext_vector_i)
    ,.ext_busy_o(ext_busy_o)
    ,.ext_done_o(ext_done_o)
    ,.ext_vector_valid_o(ext_vector_valid_o)
    ,.ext_vector_addr_o(ext_vector_addr_o)
    ,.ext_supervisor_o(ext_supervisor_o)
    ,.fetch_req_o(fetch_req_o)
    ,.fetch_addr_o(fetch_addr_o)
    ,.fetch_ready_i(fetch_ready_i)
    ,.fetch_data_i(fetch_data_i)
    ,.fetch_fault_i(fetch_fault_i)
    ,.data_req_o(data_req_o)
    ,.data_write_o(data_write_o)
    ,.data_addr_o(data_addr_o)
    ,.data_wdata_o(data_wdata_o)
    ,.data_ready_i(data_ready_i)
    ,.data_rdata_i(data_rdata_i)
    ,.store_word_o(store_word_o)
    ,.store_buffer_flat_o(store_buffer_flat_o)
    ,.store_forward_hit_o(store_forward_hit_o)
    ,.data_fault_i(data_fault_i)
    ,.invalidate_valid_i(invalidate_valid_i)
    ,.invalidate_addr_i(invalidate_addr_i)
    ,.if_pc_k_o(if_pc_k_o)
    ,.if_pc_h_o(if_pc_h_o)
    ,.if_stalled_o(if_stalled_o)
    ,.fifo_empty_o(fifo_empty_o)
    ,.fifo_full_o(fifo_full_o)
    ,.fifo_count_o(fifo_count_o)
    ,.if_id_valid_o(if_id_valid_o)
    ,.if_id_w_o(if_id_w_o)
    ,.if_id_k_o(if_id_k_o)
    ,.if_id_h_o(if_id_h_o)
    ,.if_id_word_addr_o(if_id_word_addr_o)
    ,.if_id_word_valid_o(if_id_word_valid_o)
    ,.if_id_fetch_fault_o(if_id_fetch_fault_o)
    ,.if_id_pred_next_k_o(if_id_pred_next_k_o)
    ,.if_id_pred_next_h_o(if_id_pred_next_h_o)
    ,.id_ex_valid_o(id_ex_valid_o)
    ,.id_ex_w_o(id_ex_w_o)
    ,.id_ex_k_o(id_ex_k_o)
    ,.id_ex_h_o(id_ex_h_o)
    ,.id_ex_fetch_fault_o(id_ex_fetch_fault_o)
    ,.ex_wb_valid_o(ex_wb_valid_o)
    ,.ex_wb_w_o(ex_wb_w_o)
    ,.ex_wb_k_o(ex_wb_k_o)
    ,.ex_wb_h_o(ex_wb_h_o)
    ,.ex_wb_fetch_fault_o(ex_wb_fetch_fault_o)
    ,.hazard_stall_id_o(hazard_stall_id_o)
    ,.hazard_stall_if_o(hazard_stall_if_o)
    ,.hazard_flush_if_id_o(hazard_flush_if_id_o)
    ,.hazard_flush_id_ex_o(hazard_flush_id_ex_o)
    ,.hazard_flush_ex_wb_o(hazard_flush_ex_wb_o)
    ,.fwd_a_o(fwd_a_o)
    ,.fwd_y_o(fwd_y_o)
    ,.fwd_r_o(fwd_r_o)
    ,.fwd_c_o(fwd_c_o)
    ,.fwd_m0_o(fwd_m0_o)
    ,.fwd_m1_o(fwd_m1_o)
    ,.retired_o(retired_o)
    ,.retire_o(retire_o)
    ,.a_o(a_o)
    ,.y_o(y_o)
    ,.r_o(r_o)
    ,.k_o(k_o)
    ,.h_o(h_o)
    ,.c_o(c_o)
    ,.c_active_o(c_active_o)
    ,.m_flat_o(m_flat_o)
    ,.pipe_unsupported_o(pipe_unsupported_o)
    ,.pipe_trap_o(pipe_trap_o)
    ,.pipe_fatal_o(pipe_fatal_o)
    ,.pipe_halted_o(pipe_halted_o)
    ,.pipe_fault_o(pipe_fault_o)
    ,.sup_mode_o(sup_mode_o)
    ,.sup_saved_flags_o(sup_saved_flags_o)
    ,.sup_m26_o(sup_m26_o)
    ,.sup_m27_o(sup_m27_o)
    ,.sup_status_o(sup_status_o)
    ,.sup_ret_o(sup_ret_o)
    ,.irq_i(irq_i)
    ,.irq_vector_i(irq_vector_i)
    ,.irq_ack_o(irq_ack_o)
    ,.irq_return_k_o(irq_return_k_o)
    ,.irq_return_h_o(irq_return_h_o)
    ,.irq_supervisor_o(irq_supervisor_o)
    ,.dbg_arm_valid_i(dbg_arm_valid_i)
    ,.dbg_arm_xfer_i(dbg_arm_xfer_i)
    ,.dbg_arm_mode_i(dbg_arm_mode_i)
    ,.dbg_arm_watch_i(dbg_arm_watch_i)
    ,.dbg_arm_cont_i(dbg_arm_cont_i)
    ,.dbg_prev_abort_o(dbg_prev_abort_o)
    ,.dbg_fetch_armed_o(dbg_fetch_armed_o)
    ,.dbg_mem_armed_o(dbg_mem_armed_o)
    ,.dbg_mode_o(dbg_mode_o)
    ,.dbg_watch_addr_o(dbg_watch_addr_o)
    ,.dbg_hit_o(dbg_hit_o)
    ,.dbg_hit_cont_o(dbg_hit_cont_o)
  );

  always_ff @(posedge clk) begin
    if (rst) begin
      cap_intercept_pending_o <= '0;
      cap_intercept_taken_o <= '0;
      cap_ext_req_o <= '0;
      cap_ext_opcode_o <= '0;
      cap_ext_ea_o <= '0;
      cap_ext_m14_o <= '0;
      cap_ext_a_o <= '0;
      cap_ext_r_o <= '0;
      cap_ext_busy_o <= '0;
      cap_ext_done_o <= '0;
      cap_ext_vector_valid_o <= '0;
      cap_ext_vector_addr_o <= '0;
      cap_ext_supervisor_o <= '0;
      cap_fetch_req_o <= '0;
      cap_fetch_addr_o <= '0;
      cap_data_req_o <= '0;
      cap_data_write_o <= '0;
      cap_data_addr_o <= '0;
      cap_data_wdata_o <= '0;
      cap_store_word_o <= '0;
      cap_store_buffer_flat_o <= '0;
      cap_store_forward_hit_o <= '0;
      cap_if_pc_k_o <= '0;
      cap_if_pc_h_o <= '0;
      cap_if_stalled_o <= '0;
      cap_fifo_empty_o <= '0;
      cap_fifo_full_o <= '0;
      cap_fifo_count_o <= '0;
      cap_if_id_valid_o <= '0;
      cap_if_id_w_o <= '0;
      cap_if_id_k_o <= '0;
      cap_if_id_h_o <= '0;
      cap_if_id_word_addr_o <= '0;
      cap_if_id_word_valid_o <= '0;
      cap_if_id_fetch_fault_o <= '0;
      cap_if_id_pred_next_k_o <= '0;
      cap_if_id_pred_next_h_o <= '0;
      cap_id_ex_valid_o <= '0;
      cap_id_ex_w_o <= '0;
      cap_id_ex_k_o <= '0;
      cap_id_ex_h_o <= '0;
      cap_id_ex_fetch_fault_o <= '0;
      cap_ex_wb_valid_o <= '0;
      cap_ex_wb_w_o <= '0;
      cap_ex_wb_k_o <= '0;
      cap_ex_wb_h_o <= '0;
      cap_ex_wb_fetch_fault_o <= '0;
      cap_hazard_stall_id_o <= '0;
      cap_hazard_stall_if_o <= '0;
      cap_hazard_flush_if_id_o <= '0;
      cap_hazard_flush_id_ex_o <= '0;
      cap_hazard_flush_ex_wb_o <= '0;
      cap_fwd_a_o <= '0;
      cap_fwd_y_o <= '0;
      cap_fwd_r_o <= '0;
      cap_fwd_c_o <= '0;
      cap_fwd_m0_o <= '0;
      cap_fwd_m1_o <= '0;
      cap_retired_o <= '0;
      cap_retire_o <= '0;
      cap_a_o <= '0;
      cap_y_o <= '0;
      cap_r_o <= '0;
      cap_k_o <= '0;
      cap_h_o <= '0;
      cap_c_o <= '0;
      cap_c_active_o <= '0;
      cap_m_flat_o <= '0;
      cap_pipe_unsupported_o <= '0;
      cap_pipe_trap_o <= '0;
      cap_pipe_fatal_o <= '0;
      cap_pipe_halted_o <= '0;
      cap_pipe_fault_o <= '0;
      cap_sup_mode_o <= '0;
      cap_sup_saved_flags_o <= '0;
      cap_sup_m26_o <= '0;
      cap_sup_m27_o <= '0;
      cap_sup_status_o <= '0;
      cap_sup_ret_o <= '0;
      cap_irq_ack_o <= '0;
      cap_irq_return_k_o <= '0;
      cap_irq_return_h_o <= '0;
      cap_irq_supervisor_o <= '0;
      cap_dbg_prev_abort_o <= '0;
      cap_dbg_fetch_armed_o <= '0;
      cap_dbg_mem_armed_o <= '0;
      cap_dbg_mode_o <= '0;
      cap_dbg_watch_addr_o <= '0;
      cap_dbg_hit_o <= '0;
      cap_dbg_hit_cont_o <= '0;
    end else begin
      cap_intercept_pending_o <= intercept_pending_o;
      cap_intercept_taken_o <= intercept_taken_o;
      cap_ext_req_o <= ext_req_o;
      cap_ext_opcode_o <= ext_opcode_o;
      cap_ext_ea_o <= ext_ea_o;
      cap_ext_m14_o <= ext_m14_o;
      cap_ext_a_o <= ext_a_o;
      cap_ext_r_o <= ext_r_o;
      cap_ext_busy_o <= ext_busy_o;
      cap_ext_done_o <= ext_done_o;
      cap_ext_vector_valid_o <= ext_vector_valid_o;
      cap_ext_vector_addr_o <= ext_vector_addr_o;
      cap_ext_supervisor_o <= ext_supervisor_o;
      cap_fetch_req_o <= fetch_req_o;
      cap_fetch_addr_o <= fetch_addr_o;
      cap_data_req_o <= data_req_o;
      cap_data_write_o <= data_write_o;
      cap_data_addr_o <= data_addr_o;
      cap_data_wdata_o <= data_wdata_o;
      cap_store_word_o <= store_word_o;
      cap_store_buffer_flat_o <= store_buffer_flat_o;
      cap_store_forward_hit_o <= store_forward_hit_o;
      cap_if_pc_k_o <= if_pc_k_o;
      cap_if_pc_h_o <= if_pc_h_o;
      cap_if_stalled_o <= if_stalled_o;
      cap_fifo_empty_o <= fifo_empty_o;
      cap_fifo_full_o <= fifo_full_o;
      cap_fifo_count_o <= fifo_count_o;
      cap_if_id_valid_o <= if_id_valid_o;
      cap_if_id_w_o <= if_id_w_o;
      cap_if_id_k_o <= if_id_k_o;
      cap_if_id_h_o <= if_id_h_o;
      cap_if_id_word_addr_o <= if_id_word_addr_o;
      cap_if_id_word_valid_o <= if_id_word_valid_o;
      cap_if_id_fetch_fault_o <= if_id_fetch_fault_o;
      cap_if_id_pred_next_k_o <= if_id_pred_next_k_o;
      cap_if_id_pred_next_h_o <= if_id_pred_next_h_o;
      cap_id_ex_valid_o <= id_ex_valid_o;
      cap_id_ex_w_o <= id_ex_w_o;
      cap_id_ex_k_o <= id_ex_k_o;
      cap_id_ex_h_o <= id_ex_h_o;
      cap_id_ex_fetch_fault_o <= id_ex_fetch_fault_o;
      cap_ex_wb_valid_o <= ex_wb_valid_o;
      cap_ex_wb_w_o <= ex_wb_w_o;
      cap_ex_wb_k_o <= ex_wb_k_o;
      cap_ex_wb_h_o <= ex_wb_h_o;
      cap_ex_wb_fetch_fault_o <= ex_wb_fetch_fault_o;
      cap_hazard_stall_id_o <= hazard_stall_id_o;
      cap_hazard_stall_if_o <= hazard_stall_if_o;
      cap_hazard_flush_if_id_o <= hazard_flush_if_id_o;
      cap_hazard_flush_id_ex_o <= hazard_flush_id_ex_o;
      cap_hazard_flush_ex_wb_o <= hazard_flush_ex_wb_o;
      cap_fwd_a_o <= fwd_a_o;
      cap_fwd_y_o <= fwd_y_o;
      cap_fwd_r_o <= fwd_r_o;
      cap_fwd_c_o <= fwd_c_o;
      cap_fwd_m0_o <= fwd_m0_o;
      cap_fwd_m1_o <= fwd_m1_o;
      cap_retired_o <= retired_o;
      cap_retire_o <= retire_o;
      cap_a_o <= a_o;
      cap_y_o <= y_o;
      cap_r_o <= r_o;
      cap_k_o <= k_o;
      cap_h_o <= h_o;
      cap_c_o <= c_o;
      cap_c_active_o <= c_active_o;
      cap_m_flat_o <= m_flat_o;
      cap_pipe_unsupported_o <= pipe_unsupported_o;
      cap_pipe_trap_o <= pipe_trap_o;
      cap_pipe_fatal_o <= pipe_fatal_o;
      cap_pipe_halted_o <= pipe_halted_o;
      cap_pipe_fault_o <= pipe_fault_o;
      cap_sup_mode_o <= sup_mode_o;
      cap_sup_saved_flags_o <= sup_saved_flags_o;
      cap_sup_m26_o <= sup_m26_o;
      cap_sup_m27_o <= sup_m27_o;
      cap_sup_status_o <= sup_status_o;
      cap_sup_ret_o <= sup_ret_o;
      cap_irq_ack_o <= irq_ack_o;
      cap_irq_return_k_o <= irq_return_k_o;
      cap_irq_return_h_o <= irq_return_h_o;
      cap_irq_supervisor_o <= irq_supervisor_o;
      cap_dbg_prev_abort_o <= dbg_prev_abort_o;
      cap_dbg_fetch_armed_o <= dbg_fetch_armed_o;
      cap_dbg_mem_armed_o <= dbg_mem_armed_o;
      cap_dbg_mode_o <= dbg_mode_o;
      cap_dbg_watch_addr_o <= dbg_watch_addr_o;
      cap_dbg_hit_o <= dbg_hit_o;
      cap_dbg_hit_cont_o <= dbg_hit_cont_o;
    end
  end

endmodule
