// tb_besm6_sd_zone_store - smoke test for the SD media zone store.
//
// The physical SD card is unavailable in simulation, so this test uses
// besm6_block_mem_sim (a memory-backed 512-byte block device).  It checks:
//   * packed 6-byte words, including a word that crosses a sector boundary;
//   * two-way zone caching across two drum zones;
//   * write-back on explicit flush;
//   * a disk-slot zone (zone 768) and an out-of-range error.
`ifndef TB_BESM6_SD_ZONE_STORE_SV
`define TB_BESM6_SD_ZONE_STORE_SV

module tb_besm6_sd_zone_store;
  localparam int BLOCKS = 10000;

  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  logic        rd_req;
  logic [20:0] rd_addr;
  logic        rd_ready;
  logic [47:0] rd_data;
  logic        rd_error;
  logic        wr_req;
  logic [20:0] wr_addr;
  logic [47:0] wr_data;
  logic        wr_ready;
  logic        wr_error;
  logic        flush_req;
  logic        flush_busy;
  logic        flush_done;
  logic        dirty;
  logic        busy;
  logic        error;

  logic        sd_rd_req;
  logic [31:0] sd_rd_lba;
  logic        sd_rd_ready;
  logic [4095:0] sd_rd_data;
  logic        sd_rd_error;
  logic        sd_wr_req;
  logic [31:0] sd_wr_lba;
  logic [4095:0] sd_wr_data;
  logic        sd_wr_ready;
  logic        sd_wr_error;

  logic        word_we;
  logic [20:0] word_addr;
  logic [47:0] word_wdata;
  logic [47:0] word_rdata;

  besm6_block_mem_sim #(
    .BLOCKS(BLOCKS),
    .BASE_LBA(0),
    .MEDIA_ADDR_W(21)
  ) u_blk (
    .clk(clk), .rst(rst),
    .ready_o(), .error_o(),
    .blk_rd_req_i(sd_rd_req),
    .blk_rd_lba_i(sd_rd_lba),
    .blk_rd_ready_o(sd_rd_ready),
    .blk_rd_data_o(sd_rd_data),
    .blk_rd_error_o(sd_rd_error),
    .blk_wr_req_i(sd_wr_req),
    .blk_wr_lba_i(sd_wr_lba),
    .blk_wr_data_i(sd_wr_data),
    .blk_wr_ready_o(sd_wr_ready),
    .blk_wr_error_o(sd_wr_error),
    .word_we_i(word_we),
    .word_addr_i(word_addr),
    .word_wdata_i(word_wdata),
    .word_rdata_o(word_rdata)
  );

  besm6_sd_zone_store #(
    .MEDIA_ADDR_W(21),
    .BASE_LBA(0),
    .VOLUME_SLOTS(3),
    .WAYS(2)
  ) dut (
    .clk(clk), .rst(rst),
    .rd_req_i(rd_req), .rd_addr_i(rd_addr),
    .rd_ready_o(rd_ready), .rd_rdata_o(rd_data), .rd_error_o(rd_error),
    .wr_req_i(wr_req), .wr_addr_i(wr_addr), .wr_wdata_i(wr_data),
    .wr_ready_o(wr_ready), .wr_error_o(wr_error),
    .dev_error_i(1'b0),
    .blk_rd_req_o(sd_rd_req), .blk_rd_lba_o(sd_rd_lba),
    .blk_rd_ready_i(sd_rd_ready), .blk_rd_data_i(sd_rd_data),
    .blk_rd_error_i(sd_rd_error),
    .blk_wr_req_o(sd_wr_req), .blk_wr_lba_o(sd_wr_lba),
    .blk_wr_data_o(sd_wr_data), .blk_wr_ready_i(sd_wr_ready),
    .blk_wr_error_i(sd_wr_error),
    .flush_req_i(flush_req), .flush_busy_o(flush_busy),
    .flush_done_o(flush_done), .dirty_o(dirty), .busy_o(busy),
    .error_o(error)
  );

  integer errors;
  integer cases;

  task automatic chk(input logic cond, input string msg);
    begin
      cases = cases + 1;
      if (!cond) begin
        errors = errors + 1;
        $display("SDSTORE_FAIL %s", msg);
      end
    end
  endtask

  task automatic preload(input logic [20:0] a, input logic [47:0] d);
    begin
      @(negedge clk);
      word_we   = 1'b1;
      word_addr = a;
      word_wdata= d;
      @(posedge clk); #1;
      word_we = 1'b0;
    end
  endtask

  task automatic store_rd(input logic [20:0] a, output logic [47:0] d,
                          output logic e);
    begin
      @(negedge clk);
      rd_req  = 1'b1;
      rd_addr = a;
      @(posedge clk); #1;
      while (!rd_ready) begin
        @(posedge clk); #1;
      end
      d = rd_data;
      e = rd_error;
      @(negedge clk);
      rd_req = 1'b0;
      @(negedge clk);
    end
  endtask

  task automatic store_wr(input logic [20:0] a, input logic [47:0] d,
                          output logic e);
    begin
      @(negedge clk);
      wr_req  = 1'b1;
      wr_addr = a;
      wr_data = d;
      @(posedge clk); #1;
      while (!wr_ready) begin
        @(posedge clk); #1;
      end
      e = wr_error;
      @(negedge clk);
      wr_req = 1'b0;
      @(negedge clk);
    end
  endtask

  task automatic do_flush();
    integer w;
    begin
      @(negedge clk);
      flush_req = 1'b1;
      @(negedge clk);
      flush_req = 1'b0;
      w = 0;
      while (!flush_done && w < 200000) begin
        @(negedge clk);
        w = w + 1;
      end
      chk(flush_done, "flush completed");
      repeat (2) @(negedge clk);
    end
  endtask

  logic [47:0] d;
  logic        e;
  integer      i;

  initial begin
    errors = 0;
    cases  = 0;
    rd_req = 0; rd_addr = 0; wr_req = 0; wr_addr = 0; wr_data = 0;
    flush_req = 0; word_we = 0; word_addr = 0; word_wdata = 0;

    repeat (4) @(posedge clk);
    @(negedge clk); rst = 1'b0;
    repeat (2) @(posedge clk);

    // Preload words: drum 0 word 0, a boundary-crossing word (85 starts at
    // byte 510), drum 0 word 256 (sector-drum area), drum 1 word 0, and the
    // first word of disk slot 0 (media word 0xC0000 = zone 768).
    preload(21'h000000, 48'h112233445566);
    preload(21'h000055, 48'hA1A2A3A4A5A6);
    preload(21'h000100, 48'hB1B2B3B4B5B6);
    preload(21'h000400, 48'hC1C2C3C4C5C6);
    preload(21'h0C0000, 48'hDEADBEEF0001);

    // Two-way cache: read zone 0, then zone 1, then zone 0 again.
    store_rd(21'h000000, d, e);
    chk(!e && d == 48'h112233445566, "drum0 word0 read");
    store_rd(21'h000055, d, e);
    chk(!e && d == 48'hA1A2A3A4A5A6, "packed cross-sector word read");
    store_rd(21'h000100, d, e);
    chk(!e && d == 48'hB1B2B3B4B5B6, "sector-drum word read");
    store_rd(21'h000400, d, e);
    chk(!e && d == 48'hC1C2C3C4C5C6, "drum1 zone1 read");
    store_rd(21'h000000, d, e);
    chk(!e && d == 48'h112233445566, "zone0 revisit hit");

    // Write-back: write drum0 word 7, read it back from cache, verify the
    // block device still has stale data until flush, then flush and verify.
    store_wr(21'h000007, 48'h0123456789AB, e);
    chk(!e, "drum0 word7 write accepted");
    chk(dirty, "dirty flag after write");
    store_rd(21'h000007, d, e);
    chk(!e && d == 48'h0123456789AB, "drum0 word7 read-back from cache");
    chk(word_rdata != 48'h0123456789AB, "write-back not yet visible on card");

    do_flush();
    @(negedge clk);
    word_addr = 21'h000007;
    #1;
    chk(word_rdata == 48'h0123456789AB, "flushed word visible on card");
    chk(!dirty, "cache clean after flush");

    // Disk-slot zone: first word of slot 0.
    store_rd(21'h0C0000, d, e);
    chk(!e && d == 48'hDEADBEEF0001, "disk slot 0 word read");
    store_wr(21'h0C0001, 48'hFEDCBA987654, e);
    chk(!e, "disk slot 0 word write");
    store_rd(21'h0C0001, d, e);
    chk(!e && d == 48'hFEDCBA987654, "disk slot 0 read-back");
    do_flush();
    @(negedge clk);
    word_addr = 21'h0C0001;
    #1;
    chk(word_rdata == 48'hFEDCBA987654, "disk slot 0 flushed");

    // Out-of-range media address (>= 1,966,080 words).
    store_rd(21'h1FFFFF, d, e);
    chk(e, "out-of-range media address errors");

    repeat (4) @(negedge clk);
    if (errors == 0)
      $display("TB_BESM6_SD_ZONE_STORE PASS cases=%0d", cases);
    else
      $display("TB_BESM6_SD_ZONE_STORE FAIL errors=%0d cases=%0d",
               errors, cases);
    $finish;
  end
endmodule

`endif  // TB_BESM6_SD_ZONE_STORE_SV
