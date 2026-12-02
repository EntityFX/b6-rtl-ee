// Simulation-only stand-in for besm6_media_sd_store.
//
// The Tang top selects this module under `BESM6_SIM so a smoke test can run
// without an SD card or SPI model.  It is a tiny word-addressed memory (the
// low 10 address bits are used) and never drives the SD pins.  It is not part
// of any synthesis source list.
`ifndef BESM6_MEDIA_STUB_SV
`define BESM6_MEDIA_STUB_SV

module besm6_media_stub #(
  parameter int MEDIA_ADDR_W = 21
) (
  input  logic                    clk,
  input  logic                    rst,
  input  logic                    init_start_i,
  output logic                    init_done_o,
  output logic                    init_error_o,
  output logic                    busy_o,
  input  logic                    rd_req_i,
  input  logic [MEDIA_ADDR_W-1:0] rd_addr_i,
  output logic                    rd_ready_o,
  output logic [47:0]             rd_rdata_o,
  output logic                    rd_error_o,
  input  logic                    wr_req_i,
  input  logic [MEDIA_ADDR_W-1:0] wr_addr_i,
  input  logic [47:0]             wr_wdata_i,
  output logic                    wr_ready_o,
  output logic                    wr_error_o,
  input  logic                    flush_i,
  output logic                    flush_done_o,
  output logic                    sd_sclk_o,
  output logic                    sd_mosi_o,
  input  logic                    sd_miso_i,
  output logic                    sd_cs_n_o
);
  logic [47:0] mem [0:1023];
  logic [3:0]  init_cnt_q;
  logic        busy_q;
  logic        rd_ready_q;
  logic [47:0] rd_rdata_q;
  logic        wr_ready_q;
  logic        flush_done_q;
  logic        rd_pending_q;
  logic [MEDIA_ADDR_W-1:0] rd_addr_q;

  assign init_done_o  = (init_cnt_q == 4'd8);
  assign init_error_o = 1'b0;
  assign busy_o       = busy_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      init_cnt_q  <= 4'd0;
      busy_q      <= 1'b0;
      rd_ready_q  <= 1'b0;
      rd_rdata_q  <= 48'd0;
      wr_ready_q  <= 1'b0;
      flush_done_q<= 1'b0;
      rd_pending_q<= 1'b0;
      rd_addr_q   <= '0;
    end else begin
      rd_ready_q   <= 1'b0;
      wr_ready_q   <= 1'b0;
      flush_done_q <= 1'b0;
      if (init_cnt_q != 4'd8)
        init_cnt_q <= init_cnt_q + 4'd1;

      if (rd_req_i && !rd_pending_q && !busy_q) begin
        rd_pending_q <= 1'b1;
        rd_addr_q    <= rd_addr_i;
        busy_q       <= 1'b1;
      end else if (rd_pending_q) begin
        rd_rdata_q   <= mem[rd_addr_q[9:0]];
        rd_ready_q   <= 1'b1;
        rd_pending_q <= 1'b0;
        busy_q       <= 1'b0;
      end

      if (wr_req_i && !busy_q && !rd_pending_q) begin
        mem[wr_addr_i[9:0]] <= wr_wdata_i;
        wr_ready_q <= 1'b1;
      end

      if (flush_i)
        flush_done_q <= 1'b1;
    end
  end

  assign rd_ready_o = rd_ready_q;
  assign rd_rdata_o = rd_rdata_q;
  assign rd_error_o = 1'b0;
  assign wr_ready_o = wr_ready_q;
  assign wr_error_o = 1'b0;
  assign flush_done_o = flush_done_q;

  assign sd_sclk_o = 1'b0;
  assign sd_mosi_o = 1'b0;
  assign sd_cs_n_o = 1'b1;

  logic unused;
  assign unused = init_start_i ^ sd_miso_i;
endmodule

`endif  // BESM6_MEDIA_STUB_SV
