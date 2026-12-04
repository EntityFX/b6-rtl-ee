// Directed test for besm6_media_router + besm6_drum_store (BSRAM fallback).
//
// Checks:
//   * drum bank 0 word 0/1 write/read;
//   * drum bank 1 (not present with BSRAM_BANKS=1) reports an explicit error;
//   * dense-disk address 0xC0000 goes to the SD stub, not the drum store;
//   * drum and disk locations do not alias each other.
`timescale 1ns/1ps

module tb_besm6_media_router;
  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  logic        rd_req;
  logic [20:0] rd_addr;
  logic        rd_ready;
  logic [47:0] rd_rdata;
  logic        rd_error;
  logic        wr_req;
  logic [20:0] wr_addr;
  logic [47:0] wr_wdata;
  logic        wr_ready;
  logic        wr_error;

  logic        drum_rd_req;
  logic [20:0] drum_rd_addr;
  logic        drum_rd_ready;
  logic [47:0] drum_rd_rdata;
  logic        drum_rd_error;
  logic        drum_wr_req;
  logic [20:0] drum_wr_addr;
  logic [47:0] drum_wr_wdata;
  logic        drum_wr_ready;
  logic        drum_wr_error;

  logic        disk_rd_req;
  logic [20:0] disk_rd_addr;
  logic        disk_rd_ready;
  logic [47:0] disk_rd_rdata;
  logic        disk_rd_error;
  logic        disk_wr_req;
  logic [20:0] disk_wr_addr;
  logic [47:0] disk_wr_wdata;
  logic        disk_wr_ready;
  logic        disk_wr_error;

  logic        sd_sclk, sd_mosi, sd_miso, sd_cs_n;
  logic        disk_init_done, disk_init_error, disk_busy, disk_flush_done;
  logic        drum_flush_done;

  besm6_media_router #(
    .MEDIA_ADDR_W(21),
    .DRUM_LIMIT(21'hC0000)
  ) u_router (
    .rd_req_i(rd_req), .rd_addr_i(rd_addr),
    .rd_ready_o(rd_ready), .rd_rdata_o(rd_rdata), .rd_error_o(rd_error),
    .wr_req_i(wr_req), .wr_addr_i(wr_addr), .wr_wdata_i(wr_wdata),
    .wr_ready_o(wr_ready), .wr_error_o(wr_error),
    .drum_rd_req_o(drum_rd_req), .drum_rd_addr_o(drum_rd_addr),
    .drum_rd_ready_i(drum_rd_ready), .drum_rd_rdata_i(drum_rd_rdata),
    .drum_rd_error_i(drum_rd_error),
    .drum_wr_req_o(drum_wr_req), .drum_wr_addr_o(drum_wr_addr),
    .drum_wr_wdata_o(drum_wr_wdata), .drum_wr_ready_i(drum_wr_ready),
    .drum_wr_error_i(drum_wr_error),
    .disk_rd_req_o(disk_rd_req), .disk_rd_addr_o(disk_rd_addr),
    .disk_rd_ready_i(disk_rd_ready), .disk_rd_rdata_i(disk_rd_rdata),
    .disk_rd_error_i(disk_rd_error),
    .disk_wr_req_o(disk_wr_req), .disk_wr_addr_o(disk_wr_addr),
    .disk_wr_wdata_o(disk_wr_wdata), .disk_wr_ready_i(disk_wr_ready),
    .disk_wr_error_i(disk_wr_error)
  );

  besm6_drum_store #(
    .MEDIA_ADDR_W(21),
    .DRUM_WORDS(32768),
    .DRUM_BANKS(24),
    .BSRAM_BANKS(1),
    .ALIAS_BANKS(1'b0)
  ) u_drum (
    .clk(clk), .rst(rst),
    .rd_req_i(drum_rd_req), .rd_addr_i(drum_rd_addr),
    .rd_ready_o(drum_rd_ready), .rd_rdata_o(drum_rd_rdata),
    .rd_error_o(drum_rd_error),
    .wr_req_i(drum_wr_req), .wr_addr_i(drum_wr_addr),
    .wr_wdata_i(drum_wr_wdata), .wr_ready_o(drum_wr_ready),
    .wr_error_o(drum_wr_error),
    .flush_i(1'b0), .flush_done_o(drum_flush_done)
  );

  besm6_media_stub u_disk (
    .clk(clk), .rst(rst),
    .init_start_i(1'b1), .init_done_o(disk_init_done),
    .init_error_o(disk_init_error), .busy_o(disk_busy),
    .rd_req_i(disk_rd_req), .rd_addr_i(disk_rd_addr),
    .rd_ready_o(disk_rd_ready), .rd_rdata_o(disk_rd_rdata),
    .rd_error_o(disk_rd_error),
    .wr_req_i(disk_wr_req), .wr_addr_i(disk_wr_addr),
    .wr_wdata_i(disk_wr_wdata), .wr_ready_o(disk_wr_ready),
    .wr_error_o(disk_wr_error),
    .flush_i(1'b0), .flush_done_o(disk_flush_done),
    .sd_sclk_o(sd_sclk), .sd_mosi_o(sd_mosi),
    .sd_miso_i(sd_miso), .sd_cs_n_o(sd_cs_n)
  );

  // Second router: drums routed to SD (the 60K/default buildable mode).
  logic        sd_rd_req, sd_wr_req;
  logic [20:0] sd_rd_addr, sd_wr_addr;
  logic [47:0] sd_wr_wdata;
  logic        sd_drum_rd_req, sd_drum_wr_req;
  logic        sd_disk_rd_req, sd_disk_wr_req;

  besm6_media_router #(
    .MEDIA_ADDR_W(21),
    .DRUM_LIMIT(21'hC0000),
    .ROUTE_DRUMS_TO_SD(1'b1)
  ) u_router_sd (
    .rd_req_i(sd_rd_req), .rd_addr_i(sd_rd_addr),
    .rd_ready_o(), .rd_rdata_o(), .rd_error_o(),
    .wr_req_i(sd_wr_req), .wr_addr_i(sd_wr_addr),
    .wr_wdata_i(sd_wr_wdata), .wr_ready_o(), .wr_error_o(),
    .drum_rd_req_o(sd_drum_rd_req), .drum_rd_addr_o(),
    .drum_rd_ready_i(1'b0), .drum_rd_rdata_i(48'd0),
    .drum_rd_error_i(1'b1),
    .drum_wr_req_o(sd_drum_wr_req), .drum_wr_addr_o(),
    .drum_wr_wdata_o(), .drum_wr_ready_i(1'b0),
    .drum_wr_error_i(1'b1),
    .disk_rd_req_o(sd_disk_rd_req), .disk_rd_addr_o(),
    .disk_rd_ready_i(1'b0), .disk_rd_rdata_i(48'd0),
    .disk_rd_error_i(1'b0),
    .disk_wr_req_o(sd_disk_wr_req), .disk_wr_addr_o(),
    .disk_wr_wdata_o(), .disk_wr_ready_i(1'b0),
    .disk_wr_error_i(1'b0)
  );

  int errors = 0;
  logic [47:0] got;

  task automatic do_write(input logic [20:0] a, input logic [47:0] d,
                          input logic exp_err);
    @(negedge clk);
    wr_req = 1'b1; wr_addr = a; wr_wdata = d;
    @(posedge clk); #1;
    if (!wr_ready) begin
      $display("FAIL: wr_ready timeout addr=%h", a);
      errors++;
    end
    if (wr_error !== exp_err) begin
      $display("FAIL: wr_error addr=%h got=%b exp=%b", a, wr_error, exp_err);
      errors++;
    end
    @(negedge clk);
    wr_req = 1'b0;
  endtask

  task automatic do_read(input logic [20:0] a, input logic [47:0] exp_d,
                         input logic exp_err);
    @(negedge clk);
    rd_req = 1'b1; rd_addr = a;
    @(posedge clk); #1;
    while (!rd_ready) begin
      @(posedge clk); #1;
    end
    got = rd_rdata;
    if (rd_error !== exp_err) begin
      $display("FAIL: rd_error addr=%h got=%b exp=%b", a, rd_error, exp_err);
      errors++;
    end
    if (!exp_err && got !== exp_d) begin
      $display("FAIL: rd_data addr=%h got=%h exp=%h", a, got, exp_d);
      errors++;
    end
    @(negedge clk);
    rd_req = 1'b0;
  endtask

  initial begin
    rd_req = 0; rd_addr = 0;
    wr_req = 0; wr_addr = 0; wr_wdata = 0;
    sd_miso = 1'b1;
    repeat (4) @(posedge clk);
    rst = 1'b0;
    repeat (4) @(posedge clk);

    // Drum bank 0.
    do_write(21'h00000, 48'h1111_2222_3333, 1'b0);
    do_write(21'h00001, 48'hAAAA_BBBB_CCCC, 1'b0);
    do_read (21'h00000, 48'h1111_2222_3333, 1'b0);
    do_read (21'h00001, 48'hAAAA_BBBB_CCCC, 1'b0);

    // Disk slot 0, zone 0, word 0 (SD stub uses the low address bits).
    do_write(21'hC0000, 48'h5555_6666_7777, 1'b0);
    do_read (21'hC0000, 48'h5555_6666_7777, 1'b0);

    // The drum bank 0 word 0 must still hold its own value.
    do_read (21'h00000, 48'h1111_2222_3333, 1'b0);

    // Bank 1 is absent in the BSRAM_BANKS=1 fallback.
    do_write(21'h08000, 48'hDEAD_BEEF_0000, 1'b1);
    do_read (21'h08000, 48'd0, 1'b1);

    // ROUTE_DRUMS_TO_SD=1: a drum address must go to the disk side.
    sd_rd_req = 1'b0; sd_wr_req = 1'b0;
    sd_rd_addr = 21'd0; sd_wr_addr = 21'd0; sd_wr_wdata = 48'd0;
    #1;
    sd_rd_req = 1'b1; sd_rd_addr = 21'h00000; #1;
    if (sd_disk_rd_req !== 1'b1 || sd_drum_rd_req !== 1'b0) begin
      $display("FAIL: ROUTE_DRUMS_TO_SD read drum=%b disk=%b",
               sd_drum_rd_req, sd_disk_rd_req);
      errors++;
    end
    sd_rd_req = 1'b0; #1;
    sd_wr_req = 1'b1; sd_wr_addr = 21'h00000; #1;
    if (sd_disk_wr_req !== 1'b1 || sd_drum_wr_req !== 1'b0) begin
      $display("FAIL: ROUTE_DRUMS_TO_SD write drum=%b disk=%b",
               sd_drum_wr_req, sd_disk_wr_req);
      errors++;
    end
    sd_wr_req = 1'b0;

    if (errors == 0) $display("PASS: media router + drum BSRAM fallback");
    else             $display("FAIL: %0d error(s)", errors);
    $finish;
  end
endmodule
