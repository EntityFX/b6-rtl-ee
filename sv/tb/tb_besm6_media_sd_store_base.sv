// tb_besm6_media_sd_store_base -- BASE_SECTOR is preserved.
//
// The media word address is still word 0 locally, but the raw SD sector must
// start at BASE_SECTOR (the FAT/menu layout uses 24576).
`ifndef TB_BESM6_MEDIA_SD_STORE_BASE_SV
`define TB_BESM6_MEDIA_SD_STORE_BASE_SV

module tb_besm6_media_sd_store_base;
  localparam int BASE = 24576;

  logic clk = 1'b0;
  logic rst = 1'b1;
  logic init_start_i;
  logic init_done_o, init_error_o, busy_o;
  logic rd_req_i;
  logic [20:0] rd_addr_i;
  logic rd_ready_o;
  logic [47:0] rd_rdata_o;
  logic rd_error_o;
  logic wr_req_i;
  logic [20:0] wr_addr_i;
  logic [47:0] wr_wdata_i;
  logic wr_ready_o, wr_error_o;
  logic flush_i, flush_done_o;
  logic sd_sclk_o, sd_mosi_o, sd_miso_i, sd_cs_n_o;

  integer cycles, errors;

  always #5 clk = ~clk;

  besm6_media_sd_store #(.BASE_SECTOR(BASE)) dut (
    .clk(clk), .rst(rst),
    .init_start_i(init_start_i),
    .init_done_o(init_done_o), .init_error_o(init_error_o), .busy_o(busy_o),
    .rd_req_i(rd_req_i), .rd_addr_i(rd_addr_i),
    .rd_ready_o(rd_ready_o), .rd_rdata_o(rd_rdata_o), .rd_error_o(rd_error_o),
    .wr_req_i(wr_req_i), .wr_addr_i(wr_addr_i), .wr_wdata_i(wr_wdata_i),
    .wr_ready_o(wr_ready_o), .wr_error_o(wr_error_o),
    .flush_i(flush_i), .flush_done_o(flush_done_o),
    .sd_sclk_o(sd_sclk_o), .sd_mosi_o(sd_mosi_o),
    .sd_miso_i(sd_miso_i), .sd_cs_n_o(sd_cs_n_o)
  );

  assign sd_miso_i = 1'b1;

  always @(posedge clk) if (!rst) cycles = cycles + 1;

  initial begin
    init_start_i = 1'b0;
    rd_req_i = 1'b0;
    rd_addr_i = 21'd0;
    wr_req_i = 1'b0;
    wr_addr_i = 21'd0;
    wr_wdata_i = 48'd0;
    flush_i = 1'b0;
    cycles = 0;
    errors = 0;

    repeat (3) @(posedge clk);
    rst = 1'b0;
    @(negedge clk);
    rd_req_i = 1'b1;

    wait (dut.sd_rd_req || (cycles > 1000));
    if (!dut.sd_rd_req) begin
      errors = errors + 1;
      $display("SD_BASE_ERROR no request");
    end else if (dut.sd_rd_sector !== BASE[31:0]) begin
      errors = errors + 1;
      $display("SD_BASE_ERROR sector=%0d want=%0d",
               dut.sd_rd_sector, BASE);
    end

    if (errors == 0)
      $display("TB_BESM6_MEDIA_SD_STORE_BASE PASS base=%0d cycles=%0d",
               BASE, cycles);
    else
      $display("TB_BESM6_MEDIA_SD_STORE_BASE FAIL errors=%0d", errors);
    $finish;
  end
endmodule

`endif  // TB_BESM6_MEDIA_SD_STORE_BASE_SV
