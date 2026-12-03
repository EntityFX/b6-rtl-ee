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
  logic clk = 1'b0;
  logic rst_btn = 1'b1;
  logic uart_rx = 1'b1;
  logic sd_miso = 1'b1;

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

  // 33 MHz board clock.
  always #15 clk = ~clk;

  besm6_tang138k_top #(
    .MEM_PROFILE(0)
  ) dut (
    .clk_33m_i(clk),
    .rst_btn_i(rst_btn),
    .uart_rx_i(uart_rx),
    .uart_tx_o(uart_tx),
    .sd_sclk_o(sd_sclk),
    .sd_mosi_o(sd_mosi),
    .sd_miso_i(sd_miso),
    .sd_cs_n_o(sd_cs_n),
    .sd_cd_n_i(1'b0),
    .sd_wp_i(1'b0),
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
    // Hold reset through a few clock edges, then release.
    repeat (16) @(posedge clk);
    rst_btn = 1'b0;

    // Wait for the internal ROM cold-boot copy to release the CPU.
    while (!boot_done && !boot_error && cycles < 20000) begin
      @(posedge clk);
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

    repeat (256) @(posedge clk);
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
