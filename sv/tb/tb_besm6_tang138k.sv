// Smoke test for the Tang Mega 138K board top.
//
// Compiled with BESM6_SIM so the SD backend is replaced by
// besm6_media_stub.  The test only exercises the PL SoC boot path: reset,
// internal boot ROM copy, boot release, UART idle, SD stub initialisation and
// the reserved paging-hook tie-offs.  It is not a card, DDR3 or timing test.
`timescale 1ns/1ps
`ifndef TB_BESM6_TANG138K_SV
`define TB_BESM6_TANG138K_SV

module tb_besm6_tang138k;
  logic clk_50m = 1'b0;
  logic dock_rst_n = 1'b0;
  logic uart_rx = 1'b1;
  logic sd_miso = 1'b1;

  // The default run uses the legacy 25 MHz stub.  Compile with
  // -DTB_TANG138K_8M33 to boot the recommended 8.33 MHz SoC profile; the
  // pixel clock stays 25 MHz in both cases.
`ifdef TB_TANG138K_8M33
  localparam int TB_SOC_CLK_DIV = 6;
  localparam int TB_CLK_HZ      = 8_333_333;
`else
  localparam int TB_SOC_CLK_DIV = 2;
  localparam int TB_CLK_HZ      = 25_000_000;
`endif

  logic uart_tx;
  logic sd_sclk, sd_mosi, sd_cs_n;
  logic [7:0] led;
  logic [13:0] ddr3_a;
  logic [2:0] ddr3_ba;
  logic ddr3_cas_n, ddr3_cke, ddr3_ck_p, ddr3_ck_n, ddr3_cs_n;
  logic ddr3_ras_n, ddr3_reset_n, ddr3_we_n, ddr3_odt;
  wire [15:0] ddr3_dq;
  wire [1:0] ddr3_dqs_p, ddr3_dqs_n;
  logic [1:0] ddr3_dm;

  logic [16:0] ext_addr;
  wire [47:0] ext_dq;
  logic [5:0] ext_be_n;
  logic ext_cs_n, ext_oe_n, ext_we_n;

  logic boot_done, boot_error, soc_halt, soc_trap;
  logic sd_init_done, sd_init_error;
  logic [15:0] pte_rdata;
  logic page_fault;
  logic [2:0] page_fault_cause;
  logic [14:0] page_fault_addr;

  logic pclk_v, hsync_v, vsync_v, de_v;
  logic [23:0] rgb_v;
  logic [1:0] page_sel_v;
  logic [2:0] tmds_d_p_v, tmds_d_n_v;
  logic tmds_clk_p_v, tmds_clk_n_v, hpd_en_v;

  integer hsync_edges;
  always @(negedge hsync_v) hsync_edges = hsync_edges + 1;

  // 50 MHz Dock oscillator (V22).  The top's clock wrapper divides it to the
  // internal SoC/pixel clocks; the boot loop counts SoC cycles.
  always #10 clk_50m = ~clk_50m;

  besm6_tang138k_top #(
    .MEM_PROFILE(0),
    .SOC_CLK_DIV(TB_SOC_CLK_DIV),
    .CLK_HZ(TB_CLK_HZ)
  ) dut (
    .clk_50m_i(clk_50m),
    .dock_rst_n_i(dock_rst_n),
    .uart_rx_i(uart_rx),
    .uart_tx_o(uart_tx),
    .sd_sclk_o(sd_sclk),
    .sd_mosi_o(sd_mosi),
    .sd_miso_i(sd_miso),
    .sd_cs_n_o(sd_cs_n),
    .key_i(3'b111),
    .ps2_clk_i(1'b1),
    .ps2_data_i(1'b1),
    .pclk_o(pclk_v),
    .hsync_o(hsync_v),
    .vsync_o(vsync_v),
    .de_o(de_v),
    .rgb_o(rgb_v),
    .page_sel_o(page_sel_v),
    .tmds_d_p_o(tmds_d_p_v),
    .tmds_d_n_o(tmds_d_n_v),
    .tmds_clk_p_o(tmds_clk_p_v),
    .tmds_clk_n_o(tmds_clk_n_v),
    .hpd_en_o(hpd_en_v),
    .led_o(led),
    .ddr3_a(ddr3_a),
    .ddr3_ba(ddr3_ba),
    .ddr3_cas_n(ddr3_cas_n),
    .ddr3_cke(ddr3_cke),
    .ddr3_ck_p(ddr3_ck_p),
    .ddr3_ck_n(ddr3_ck_n),
    .ddr3_cs_n(ddr3_cs_n),
    .ddr3_ras_n(ddr3_ras_n),
    .ddr3_reset_n(ddr3_reset_n),
    .ddr3_we_n(ddr3_we_n),
    .ddr3_odt(ddr3_odt),
    .ddr3_dq(ddr3_dq),
    .ddr3_dqs_p(ddr3_dqs_p),
    .ddr3_dqs_n(ddr3_dqs_n),
    .ddr3_dm(ddr3_dm),
    .ext_sram_addr_o(ext_addr),
    .ext_sram_dq_io(ext_dq),
    .ext_sram_be_n_o(ext_be_n),
    .ext_sram_cs_n_o(ext_cs_n),
    .ext_sram_oe_n_o(ext_oe_n),
    .ext_sram_we_n_o(ext_we_n),
    .pte_rdata_o(pte_rdata),
    .page_fault_o(page_fault),
    .page_fault_cause_o(page_fault_cause),
    .page_fault_addr_o(page_fault_addr),
    .boot_done_o(boot_done),
    .boot_error_o(boot_error),
    .soc_halt_o(soc_halt),
    .soc_trap_o(soc_trap),
    .sd_init_done_o(sd_init_done),
    .sd_init_error_o(sd_init_error)
  );

  integer cycles;
  integer failures;

  task automatic check(input logic cond, input string what);
    begin
      if (!cond) begin
        $display("TANG138K FAIL: %s", what);
        failures = failures + 1;
      end
    end
  endtask

  initial begin
    failures = 0;
    cycles = 0;
    hsync_edges = 0;
    // Hold the active-low Dock reset key through a few 50 MHz edges, then
    // release it.  The internal SoC clock follows TB_SOC_CLK_DIV; the pixel
    // clock stays 25 MHz in the stub.
    repeat (16) @(posedge clk_50m);
    dock_rst_n = 1'b1;

    // Wait for the internal ROM cold-boot copy to release the CPU.  Count
    // internal SoC cycles, not 50 MHz board edges.
    while (!boot_done && !boot_error && cycles < 20000) begin
      @(posedge dut.clk_soc);
      cycles = cycles + 1;
    end

    check(boot_done, "internal boot completed");
    check(!boot_error, "boot did not report an error");
    check(sd_init_done, "media stub reached init_done");
    check(!sd_init_error, "media stub did not report an init error");
    check(pte_rdata == 16'd0, "reserved PTE read data is tied zero");
    check(!page_fault, "reserved page fault is tied inactive");
    check(page_fault_cause == 3'd0, "reserved page fault cause is zero");
    check(page_fault_addr == 15'd0, "reserved page fault address is zero");
    check(ddr3_cs_n == 1'b1, "DDR3 pins idle in 32K BSRAM profile");
    check(ext_cs_n == 1'b1, "external SRAM pins idle in 32K BSRAM profile");
    check(led[0] == boot_done, "LED0 mirrors boot_done");

    repeat (256) @(posedge dut.clk_soc);
    // Give the internal pixel clock time to produce at least one full
    // horizontal period; no monitor or frame check is required here.
    repeat (1200) @(posedge dut.clk_pix);
    check(hsync_v !== 1'bx, "video hsync is defined");
    check(vsync_v !== 1'bx, "video vsync is defined");
    check(de_v !== 1'bx, "video de is defined");
    check(rgb_v !== 24'hxxxxxx, "video rgb is defined");
    check(hsync_edges > 0, "video hsync toggled");
    check(page_sel_v == 2'd0, "video starts on page 0");
    if (failures == 0)
      $display("TB_BESM6_TANG138K PASS (boot cycles=%0d)", cycles);
    else
      $display("TB_BESM6_TANG138K FAIL (%0d checks)", failures);
    $finish;
  end

  initial begin
    #20_000_000;
    $display("TB_BESM6_TANG138K FAIL: timeout");
    $finish;
  end
endmodule

`endif  // TB_BESM6_TANG138K_SV
