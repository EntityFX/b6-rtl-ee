// video_capture_top -- additive Verilator/Icarus wrapper for the video/UI path.
//
// This module does not replace or edit the existing Icarus capture bench.  It
// instantiates the real ``besm6_tang_video_ui`` board glue, the same simulated
// debug-memory model, and the shared ``video_scene`` stimulus ROM.  The only
// extra logic is the debug-memory read model and fixed SoC observability
// values, both copied from the reference bench so the two paths see identical
// inputs.
//
// Clocking is supplied by the harness: 10 MHz SoC clk, 100 MHz pixel clk.
// Every DUT cycle is executed in both simulators.
`ifndef VIDEO_CAPTURE_TOP_SV
`define VIDEO_CAPTURE_TOP_SV

module video_capture_top #(
  parameter bit WIDE128     = 1'b1,
  parameter int H_VISIBLE   = 640,
  parameter int H_FRONT     = 16,
  parameter int H_SYNC      = 96,
  parameter int H_BACK      = 48,
  parameter int V_VISIBLE   = 480,
  parameter int V_FRONT     = 10,
  parameter int V_SYNC      = 2,
  parameter int V_BACK      = 33,
  parameter int CLK_HZ      = 10_000_000,
  parameter int VID_CLK_HZ  = 1_000_000,
  parameter int UART_BAUD   = 1_000_000,
  parameter int KEY_DEBOUNCE = 8
) (
  input  logic        clk,
  input  logic        vid_clk,
  input  logic        rst,
  input  logic [2:0]  scene_i,

  output logic        pclk_o,
  output logic        hsync_o,
  output logic        vsync_o,
  output logic        de_o,
  output logic [23:0] rgb_o,

  output logic        vid_ready_o,
  output logic [1:0]  page_sel_o,
  output logic        mem_view_o,
  output logic        print_idle_o,
  output logic        term_idle_o,
  output logic        scene_done_o
);
  // ---------------------------------------------------------------------
  // Shared scene stimulus.
  // ---------------------------------------------------------------------
  logic [7:0]  print_char_i;
  logic        print_we_i;
  logic        uart_rx_i;
  logic [8*88-1:0] menu_names_i;
  logic [7:0]  menu_job_count_i;
  logic [7:0]  menu_selected_i;
  logic [7:0]  menu_page_i;
  logic [2:0]  menu_state_i;
  logic        menu_active_i;

  video_scene #(
    .H_VISIBLE (H_VISIBLE),
    .H_FRONT   (H_FRONT),
    .H_SYNC    (H_SYNC),
    .H_BACK    (H_BACK),
    .V_VISIBLE (V_VISIBLE),
    .V_FRONT   (V_FRONT),
    .V_SYNC    (V_SYNC),
    .V_BACK    (V_BACK),
    .CLK_HZ    (CLK_HZ),
    .UART_BAUD (UART_BAUD)
  ) u_scene (
    .clk           (clk),
    .rst           (rst),
    .scene_i       (scene_i),
    .print_idle_i  (print_idle_o),
    .print_char_o  (print_char_i),
    .print_we_o    (print_we_i),
    .uart_rx_o     (uart_rx_i),
    .menu_names_o  (menu_names_i),
    .menu_count_o  (menu_job_count_i),
    .menu_selected_o(menu_selected_i),
    .menu_page_o   (menu_page_i),
    .menu_state_o  (menu_state_i),
    .menu_active_o (menu_active_i),
    .scene_done_o  (scene_done_o)
  );

  // ---------------------------------------------------------------------
  // Fixed SoC observability values (same as tb_besm6_sim_capture.sv).
  // ---------------------------------------------------------------------
  logic [63:0]  retired = 64'd10000;
  logic [47:0]  a_reg   = 48'h0123456789AB;
  logic [47:0]  y_reg   = 48'hFEDCBA987654;
  logic [47:0]  k_reg   = 48'h00000000000A;
  logic [47:0]  h_reg   = 48'h0000000000F5;
  logic [47:0]  opcode  = 48'h123456789ABC;
  logic [47:0]  pte     = 48'h00000000BEEF;
  logic [224:0] m_reg   = {15'd15, 15'd14, 15'd13, 15'd12, 15'd11,
                           15'd10, 15'd9, 15'd8, 15'd7, 15'd6,
                           15'd5, 15'd4, 15'd3, 15'd2, 15'd1};
  logic [14:0]  pc_reg  = 15'h1234;
  logic [14:0]  ea_reg  = 15'h0020;
  logic [5:0]   r_reg   = 6'h2A;
  logic [5:0]   irq_reg = 6'h05;
  logic [2:0]   stage   = 3'd3;
  logic [14:0]  c_reg   = 15'h1234;
  logic         c_active = 1'b1;
  logic         halt    = 1'b0;
  logic         trap    = 1'b0;
  logic         sd_ok   = 1'b1;
  // The reference bench only claims FAT OK for the simulated MENU snapshot.
  logic         fat_ok;
  assign fat_ok = (scene_i == 3'd1);
  logic         mmu_fault = 1'b1;
  logic         core_mode = 1'b1;

  // ---------------------------------------------------------------------
  // Idle-cycle debug-memory port (same one-cycle read model as the bench).
  // ---------------------------------------------------------------------
  localparam int MEM_WORDS  = 32768;
  localparam int MEM_ADDR_W = 15;
  logic [47:0] dbg_mem_model [0:MEM_WORDS-1];
  logic        dbg_mem_req;
  logic [16:0] dbg_mem_addr;
  logic        dbg_mem_ack_q;
  logic [47:0] dbg_mem_rdata_q;
  logic        dbg_mem_ack;
  logic [47:0] dbg_mem_rdata;

  always_ff @(posedge clk) begin
    dbg_mem_ack_q <= dbg_mem_req;
    if (dbg_mem_req)
      dbg_mem_rdata_q <= dbg_mem_model[dbg_mem_addr[MEM_ADDR_W-1:0]];
  end
  assign dbg_mem_ack   = dbg_mem_ack_q;
  assign dbg_mem_rdata = dbg_mem_rdata_q;

  initial begin
    for (int i = 0; i < MEM_WORDS; i = i + 1)
      dbg_mem_model[i] = 48'h0123456789AB + i;
  end

  logic        menu_up_o, menu_down_o, menu_page_up_o, menu_page_down_o;
  logic        menu_home_o, menu_end_o, menu_enter_o, menu_rescan_o;
  logic        menu_cancel_o;

  besm6_tang_video_ui #(
    .COMPACT_PAGES(1'b0),
    .WIDE128      (WIDE128),
    .CLK_HZ       (CLK_HZ),
    .VID_CLK_HZ   (VID_CLK_HZ),
    .UART_BAUD    (UART_BAUD),
    .KEY_DEBOUNCE (KEY_DEBOUNCE),
    .H_VISIBLE    (H_VISIBLE),
    .H_FRONT      (H_FRONT),
    .H_SYNC       (H_SYNC),
    .H_BACK       (H_BACK),
    .V_VISIBLE    (V_VISIBLE),
    .V_FRONT      (V_FRONT),
    .V_SYNC       (V_SYNC),
    .V_BACK       (V_BACK)
  ) dut (
    .clk         (clk),
    .rst         (rst),
    .retired_i   (retired),
    .a_i         (a_reg),
    .y_i         (y_reg),
    .k_i         (k_reg),
    .h_i         (h_reg),
    .opcode_i    (opcode),
    .pte_i       (pte),
    .m_i         (m_reg),
    .pc_i        (pc_reg),
    .ea_i        (ea_reg),
    .r_i         (r_reg),
    .irq_i       (irq_reg),
    .stage_i     (stage),
    .c_i         (c_reg),
    .c_active_i  (c_active),
    .halt_i      (halt),
    .trap_i      (trap),
    .sd_ok_i     (sd_ok),
    .fat_ok_i    (fat_ok),
    .mmu_fault_i (mmu_fault),
    .core_mode_i (core_mode),
    .print_char_i(print_char_i),
    .print_we_i  (print_we_i),
    .dbg_mem_req_o (dbg_mem_req),
    .dbg_mem_addr_o(dbg_mem_addr),
    .dbg_mem_ack_i (dbg_mem_ack),
    .dbg_mem_rdata_i(dbg_mem_rdata),
    .uart_rx_i   (uart_rx_i),
    .key_i       (3'b111),
    .ps2_clk_i   (1'b1),
    .ps2_data_i  (1'b1),
    .menu_names_i    (menu_names_i),
    .menu_job_count_i(menu_job_count_i),
    .menu_selected_i (menu_selected_i),
    .menu_page_i     (menu_page_i),
    .menu_state_i    (menu_state_i),
    .menu_active_i   (menu_active_i),
    .vid_clk_i   (vid_clk),
    .vid_rst_i   (rst),
    .pclk_o      (pclk_o),
    .hsync_o     (hsync_o),
    .vsync_o     (vsync_o),
    .de_o        (de_o),
    .rgb_o       (rgb_o),
    .page_sel_o  (page_sel_o),
    .mem_view_o  (mem_view_o),
    .menu_up_o       (menu_up_o),
    .menu_down_o     (menu_down_o),
    .menu_page_up_o  (menu_page_up_o),
    .menu_page_down_o(menu_page_down_o),
    .menu_home_o     (menu_home_o),
    .menu_end_o      (menu_end_o),
    .menu_enter_o    (menu_enter_o),
    .menu_rescan_o   (menu_rescan_o),
    .menu_cancel_o   (menu_cancel_o),
    .print_idle_o(print_idle_o),
    .term_idle_o (term_idle_o),
    .vid_ready_o (vid_ready_o)
  );

  // Keep the menu event bundle referenced for lint parity with the board glue.
  logic unused_menu;
  assign unused_menu = menu_up_o ^ menu_down_o ^ menu_page_up_o ^
                       menu_page_down_o ^ menu_home_o ^ menu_end_o ^
                       menu_enter_o ^ menu_rescan_o ^ menu_cancel_o;

endmodule

`endif  // VIDEO_CAPTURE_TOP_SV
