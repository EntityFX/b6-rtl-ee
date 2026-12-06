// Pure-RTL SPI-mode SD/MMC block device for the BESM-6 Tang 138K media path.
//
// This module owns the SD card pins and implements the SPI-mode command set
// needed by besm6_media_sd_store:
//
//   CMD0  GO_IDLE_STATE
//   CMD8  SEND_IF_COND          (SD v2 probe)
//   CMD55 + ACMD41              (initialisation)
//   CMD58 READ_OCR              (CCS / high-capacity flag)
//   CMD16 SET_BLOCKLEN 512
//   CMD17 READ_SINGLE_BLOCK
//   CMD24 WRITE_SINGLE_BLOCK
//
// The init sequence starts at <=400 kHz and switches to the fast divider only
// after ACMD41 completes.  CRC is generated for CMD0/CMD8 and fixed 0x01 for
// the other commands (SPI mode ignores it after init).  There is no FAT or
// filesystem knowledge here: sectors are raw 512-byte blocks.  The media word
// mapping (6 bytes/word, 12 sectors/zone) lives in besm6_media_sd_store.
//
// Pin mapping matches the common SD SPI header:
//   sd_sclk_o -> CLK
//   sd_mosi_o -> CMD / DI
//   sd_miso_i <- DAT0 / DO
//   sd_cs_n_o -> DAT3 / CS
// This is SPI mode only; the 1-bit SDIO/MMC native mode is not implemented.
//
// The block ports are level-handshake interfaces: assert *_req_i until the
// matching *_ready_o pulse.  Read data is valid when rd_ready_o is high and
// holds until the next request.  Errors are reported with the same pulse.
// This block contains no simulation-only code and no vendor primitive.
`ifndef BESM6_SD_SPI_SV
`define BESM6_SD_SPI_SV

// Streaming variant of the block device.  The 512-byte sector moves one byte
// per SPI byte time (~32 clk cycles at the fast divider) through a valid/ready
// handshake instead of living in a 4096-bit beat register.  The legacy
// besm6_sd_spi wrapper at the bottom of this file rebuilds the old 4096-bit
// level interface on top of this core for clients (the FAT loader and its
// tests) that want a whole sector at once.
`include "storage/besm6_sd_spi_stream.sv"

// ---------------------------------------------------------------------------
// Legacy whole-sector adapter.
//
// Keeps the original level-handshake 4096-bit ports for the FAT loader and
// its directed tests.  Read bytes are shifted into a 4096-bit register (a
// wiring-only right shift, not a 512-way write mux); write bytes are muxed
// out of the caller's beat on demand.  The media store bypasses this adapter
// and uses besm6_sd_spi_stream directly.
// ---------------------------------------------------------------------------
module besm6_sd_spi #(
  parameter int DIV_INIT_HALF = 41,
  parameter int DIV_FAST_HALF = 2,
  parameter int BYTE_TIMEOUT  = 8192,
  parameter int ACMD41_RETRIES = 1024
) (
  input  logic          clk,
  input  logic          rst,

  input  logic          start_i,
  output logic          ready_o,
  output logic          init_error_o,
  output logic          busy_o,
  output logic [7:0]    status_o,

  input  logic          rd_req_i,
  input  logic [31:0]   rd_sector_i,
  output logic          rd_ready_o,
  output logic [4095:0] rd_data_o,
  output logic          rd_error_o,

  input  logic          wr_req_i,
  input  logic [31:0]   wr_sector_i,
  input  logic [4095:0] wr_data_i,
  output logic          wr_ready_o,
  output logic          wr_error_o,

  output logic          sd_sclk_o,
  output logic          sd_mosi_o,
  input  logic          sd_miso_i,
  output logic          sd_cs_n_o
);
  logic          c_rd_req;
  logic          c_rd_start;
  logic          c_rd_byte_valid;
  logic [7:0]    c_rd_byte;
  logic          c_rd_byte_ready;
  logic          c_rd_done;
  logic          c_rd_error;
  logic          c_wr_req;
  logic          c_wr_start;
  logic          c_wr_byte_valid;
  logic [7:0]    c_wr_byte;
  logic          c_wr_byte_ready;
  logic          c_wr_done;
  logic          c_wr_error;

  logic          rd_busy_q;
  logic          rd_ready_q;
  logic          rd_error_q;
  logic [4095:0] rd_buf;

  logic          wr_busy_q;
  logic          wr_ready_q;
  logic          wr_error_q;
  logic          wr_started_q;
  logic [9:0]    wr_idx_q;

  assign c_rd_req           = rd_req_i & ~rd_busy_q;
  assign c_rd_byte_ready    = 1'b1;
  assign c_wr_req           = wr_req_i & ~wr_busy_q;
  assign c_wr_byte_valid    = wr_started_q && (wr_idx_q < 10'd512);
  assign c_wr_byte          = wr_data_i[wr_idx_q[8:0]*8 +: 8];

  besm6_sd_spi_stream #(
    .DIV_INIT_HALF(DIV_INIT_HALF),
    .DIV_FAST_HALF(DIV_FAST_HALF),
    .BYTE_TIMEOUT(BYTE_TIMEOUT),
    .ACMD41_RETRIES(ACMD41_RETRIES)
  ) u_core (
    .clk(clk),
    .rst(rst),
    .start_i(start_i),
    .ready_o(ready_o),
    .init_error_o(init_error_o),
    .busy_o(busy_o),
    .status_o(status_o),
    .rd_req_i(c_rd_req),
    .rd_sector_i(rd_sector_i),
    .rd_start_o(c_rd_start),
    .rd_byte_valid_o(c_rd_byte_valid),
    .rd_byte_o(c_rd_byte),
    .rd_byte_ready_i(c_rd_byte_ready),
    .rd_done_o(c_rd_done),
    .rd_error_o(c_rd_error),
    .wr_req_i(c_wr_req),
    .wr_sector_i(wr_sector_i),
    .wr_start_o(c_wr_start),
    .wr_byte_valid_i(c_wr_byte_valid),
    .wr_byte_i(c_wr_byte),
    .wr_byte_ready_o(c_wr_byte_ready),
    .wr_done_o(c_wr_done),
    .wr_error_o(c_wr_error),
    .sd_sclk_o(sd_sclk_o),
    .sd_mosi_o(sd_mosi_o),
    .sd_miso_i(sd_miso_i),
    .sd_cs_n_o(sd_cs_n_o)
  );

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      rd_busy_q  <= 1'b0;
      rd_ready_q <= 1'b0;
      rd_error_q <= 1'b0;
      rd_buf     <= 4096'd0;
      wr_busy_q  <= 1'b0;
      wr_ready_q <= 1'b0;
      wr_error_q <= 1'b0;
      wr_started_q <= 1'b0;
      wr_idx_q   <= 10'd0;
    end else begin
      rd_ready_q <= 1'b0;
      rd_error_q <= 1'b0;
      wr_ready_q <= 1'b0;
      wr_error_q <= 1'b0;

      if (c_rd_start)
        rd_busy_q <= 1'b1;
      if (c_rd_byte_valid) begin
        // Right shift by a byte: byte 0 lands in bits [7:0] after 512 bytes.
        rd_buf <= {c_rd_byte, rd_buf[4095:8]};
      end
      if (c_rd_done) begin
        rd_busy_q  <= 1'b0;
        rd_ready_q <= 1'b1;
        rd_error_q <= c_rd_error;
      end

      if (c_wr_start) begin
        wr_busy_q    <= 1'b1;
        wr_started_q <= 1'b1;
        wr_idx_q     <= 10'd0;
      end
      if (c_wr_byte_valid && c_wr_byte_ready)
        wr_idx_q <= wr_idx_q + 10'd1;
      if (c_wr_done) begin
        wr_busy_q    <= 1'b0;
        wr_started_q <= 1'b0;
        wr_ready_q   <= 1'b1;
        wr_error_q   <= c_wr_error;
      end
    end
  end

  assign rd_ready_o = rd_ready_q;
  assign rd_data_o  = rd_buf;
  assign rd_error_o = rd_error_q;
  assign wr_ready_o = wr_ready_q;
  assign wr_error_o = wr_error_q;
endmodule

`endif  // BESM6_SD_SPI_SV
