// besm6_tang_vga_video -- VGA-only wrapper around the Tang text video/UI path.
//
// This is the simulation and module-level-synthesis scope for the VGA board
// work.  It contains the same glue as `besm6_tang_video_ui` (keyboard/UART
// receivers, character CDC, status/debug bundle CDC, text video core) but its
// external video interface is VGA-only:
//
//   vga_r_o[3:0], vga_g_o[3:0], vga_b_o[3:0]  -- 4-4-4 colour
//   vga_hsync_o, vga_vsync_o, vga_de_o        -- active-low syncs, DE
//
// There is deliberately no `pclk_o`, `page_sel_o`, TMDS or HPD port here.  A
// VGA monitor has no pixel-clock input, and those pins are unconstrained on
// the Dock 2x20P/camera header.  `page_sel_o` from the inner block is left
// unconnected; testbenches may observe the page through the inner hierarchy.
//
// The SoC-side inputs are the same observability/character streams used by
// the board top.  They must be synchronized to `clk`; the block owns the
// SoC-to-pixel-domain CDC.
`ifndef BESM6_TANG_VGA_VIDEO_SV
`define BESM6_TANG_VGA_VIDEO_SV

module besm6_tang_vga_video #(
  // 1 = compact single shared page (60B budget), 0 = full three-page history
  // (138K budget).  See docs/vga-board.md.
  parameter bit COMPACT_PAGES = 1'b1,
  // 1 = 128x48 grid of 5x10 cells (128-column АЦПУ page).  This is a 138K
  // option; the 5-BSRAM 60B profile must keep WIDE128=0.
  parameter bit WIDE128       = 1'b0,
  parameter int CLK_HZ        = 25_000_000,
  parameter int VID_CLK_HZ    = 25_000_000,
  parameter int UART_BAUD     = 115200,
  parameter int UART_DIV_W    = 16,
  parameter int KEY_DEBOUNCE  = 330_000,
  parameter int MEM_WORDS     = 32768,
  parameter int MEM_ADDR_W    = 15,
  // Video timing passthrough; defaults are 640x480@60.  A testbench may
  // shrink them, exactly like the standalone video testbenches.
  parameter int H_VISIBLE = 640,
  parameter int H_FRONT   = 16,
  parameter int H_SYNC    = 96,
  parameter int H_BACK    = 48,
  parameter int V_VISIBLE = 480,
  parameter int V_FRONT   = 10,
  parameter int V_SYNC    = 2,
  parameter int V_BACK    = 33
) (
  // SoC clock/reset.
  input  logic        clk,
  input  logic        rst,

  // SoC observability.
  input  logic [63:0]  retired_i,
  input  logic [47:0]  a_i,
  input  logic [47:0]  y_i,
  input  logic [47:0]  k_i,
  input  logic [47:0]  h_i,
  input  logic [47:0]  opcode_i,
  input  logic [47:0]  pte_i,
  input  logic [224:0] m_i,
  input  logic [14:0]  pc_i,
  input  logic [14:0]  ea_i = 15'd0,
  input  logic [5:0]   r_i,
  input  logic [5:0]   irq_i,
  input  logic [2:0]   stage_i,
  input  logic [14:0]  c_i,
  input  logic         c_active_i = 1'b0,
  input  logic         halt_i,
  input  logic         trap_i,
  input  logic         sd_ok_i,
  input  logic         fat_ok_i,
  input  logic         mmu_fault_i,
  input  logic         core_mode_i,

  // Print/terminal streams and board inputs.
  input  logic [7:0]   print_char_i,
  input  logic         print_we_i,
  // Idle-cycle debug memory port.  A VGA-only build without a memory backend
  // leaves ack high and data zero; the board top connects the real mux.
  output logic         dbg_mem_req_o,
  output logic [16:0]  dbg_mem_addr_o,
  input  logic         dbg_mem_ack_i = 1'b1,
  input  logic [47:0]  dbg_mem_rdata_i = 48'd0,
  input  logic         uart_rx_i,
  input  logic [2:0]   key_i,
  input  logic         ps2_clk_i,
  input  logic         ps2_data_i,

  // Pixel-clock domain.
  input  logic         vid_clk_i,
  input  logic         vid_rst_i,

  // VGA-only pixel port (12-bit colour + syncs + DE).
  output logic [3:0]   vga_r_o,
  output logic [3:0]   vga_g_o,
  output logic [3:0]   vga_b_o,
  output logic         vga_hsync_o,
  output logic         vga_vsync_o,
  output logic         vga_de_o,

  // Test/status observability (not video pins).
  output logic         print_idle_o,
  output logic         term_idle_o,
  output logic         vid_ready_o
);
  logic [23:0] rgb;
  logic        hsync;
  logic        vsync;
  logic        de;

  besm6_tang_video_ui #(
    .COMPACT_PAGES(COMPACT_PAGES),
    .WIDE128      (WIDE128),
    .CLK_HZ       (CLK_HZ),
    .VID_CLK_HZ   (VID_CLK_HZ),
    .UART_BAUD    (UART_BAUD),
    .UART_DIV_W   (UART_DIV_W),
    .KEY_DEBOUNCE (KEY_DEBOUNCE),
    .MEM_WORDS    (MEM_WORDS),
    .MEM_ADDR_W   (MEM_ADDR_W),
    .H_VISIBLE    (H_VISIBLE),
    .H_FRONT      (H_FRONT),
    .H_SYNC       (H_SYNC),
    .H_BACK       (H_BACK),
    .V_VISIBLE    (V_VISIBLE),
    .V_FRONT      (V_FRONT),
    .V_SYNC       (V_SYNC),
    .V_BACK       (V_BACK)
  ) u_ui (
    .clk         (clk),
    .rst         (rst),
    .retired_i   (retired_i),
    .a_i         (a_i),
    .y_i         (y_i),
    .k_i         (k_i),
    .h_i         (h_i),
    .opcode_i    (opcode_i),
    .pte_i       (pte_i),
    .m_i         (m_i),
    .pc_i        (pc_i),
    .ea_i        (ea_i),
    .r_i         (r_i),
    .irq_i       (irq_i),
    .stage_i     (stage_i),
    .c_i         (c_i),
    .c_active_i  (c_active_i),
    .halt_i      (halt_i),
    .trap_i      (trap_i),
    .sd_ok_i     (sd_ok_i),
    .fat_ok_i    (fat_ok_i),
    .mmu_fault_i (mmu_fault_i),
    .core_mode_i (core_mode_i),
    .print_char_i(print_char_i),
    .print_we_i  (print_we_i),
    .dbg_mem_req_o(dbg_mem_req_o),
    .dbg_mem_addr_o(dbg_mem_addr_o),
    .dbg_mem_ack_i(dbg_mem_ack_i),
    .dbg_mem_rdata_i(dbg_mem_rdata_i),
    .uart_rx_i   (uart_rx_i),
    .key_i       (key_i),
    .ps2_clk_i   (ps2_clk_i),
    .ps2_data_i  (ps2_data_i),
    // Standalone VGA wrapper: no SD/FAT loader is attached here, so the boot
    // menu stays inactive.  The Tang board top wires the real snapshot.
    .menu_names_i    ({8*88{1'b0}}),
    .menu_job_count_i(8'd0),
    .menu_selected_i (8'd0),
    .menu_page_i     (8'd0),
    .menu_state_i    (3'd0),
    .menu_active_i   (1'b0),
    .vid_clk_i   (vid_clk_i),
    .vid_rst_i   (vid_rst_i),
    // VGA has no pixel-clock pin; leave the inner pclk unconnected.
    .pclk_o      (),
    .hsync_o     (hsync),
    .vsync_o     (vsync),
    .de_o        (de),
    .rgb_o       (rgb),
    // Page selection stays internal; it is not a VGA port.
    .page_sel_o  (),
    .menu_up_o       (),
    .menu_down_o     (),
    .menu_page_up_o  (),
    .menu_page_down_o(),
    .menu_home_o     (),
    .menu_end_o      (),
    .menu_enter_o    (),
    .menu_rescan_o   (),
    .menu_cancel_o   (),
    .print_idle_o(print_idle_o),
    .term_idle_o (term_idle_o),
    .vid_ready_o (vid_ready_o)
  );

  besm6_vga_444 u_vga_444 (
    .rgb_i       (rgb),
    .hsync_i     (hsync),
    .vsync_i     (vsync),
    .de_i        (de),
    .vga_r_o     (vga_r_o),
    .vga_g_o     (vga_g_o),
    .vga_b_o     (vga_b_o),
    .vga_hsync_o (vga_hsync_o),
    .vga_vsync_o (vga_vsync_o),
    .vga_de_o    (vga_de_o)
  );

endmodule

`endif  // BESM6_TANG_VGA_VIDEO_SV
