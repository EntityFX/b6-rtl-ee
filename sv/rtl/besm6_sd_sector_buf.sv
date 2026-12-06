// besm6_sd_sector_buf -- one 512-byte SD sector staged in a 512x8 BSRAM.
//
// This is the lean replacement for the loader's 4096-bit sector register.  The
// loader (FAT directory reader and file streamer) used to keep a whole sector
// in flip-flops and select bytes with a 512-way multiplexer.  Here the bytes
// are written into a single-write-port BSRAM as they arrive from
// besm6_sd_spi_stream and read back one at a time through a registered read
// port:
//
//   (* ram_style = "block" *) logic [7:0] sector_mem [0:511];
//
// The SPI byte period (~32 clk cycles at the fast divider) is far longer than
// one BSRAM access, so a byte-at-a-time consumer never stalls the card.  No
// 4096-bit register and no 512:1 byte multiplexer exist on this path.
//
// Request arming: the consumer holds rd_req_i until rd_done_o.  A single
// request must launch at most one CMD17, so the buffer arms on a low request
// and disarms when the stream enters its data phase; a request still held
// through rd_done_o therefore cannot start a second sector.
`ifndef BESM6_SD_SECTOR_BUF_SV
`define BESM6_SD_SECTOR_BUF_SV

module besm6_sd_sector_buf (
  input  logic        clk,
  input  logic        rst,

  // Sector request (hold until the core's rd_done_i / rd_error_i).
  input  logic        rd_req_i,
  input  logic [31:0] rd_sector_i,

  // Core-facing byte stream (from besm6_sd_spi_stream).
  input  logic        rd_start_i,      // data phase entered
  input  logic        rd_byte_valid_i,
  input  logic [7:0]  rd_byte_i,
  output logic        rd_byte_ready_o, // always accepting; the core paces bytes
  input  logic        rd_done_i,
  input  logic        rd_error_i,

  // Core-facing request: qualified so one block session is issued per request.
  output logic        core_rd_req_o,
  output logic [31:0] core_rd_sector_o,

  // Stored-sector byte read port (registered, one cycle after byte_addr_i).
  input  logic [8:0]  byte_addr_i,
  output logic [7:0]  byte_data_o
);
  (* ram_style = "block" *) logic [7:0] sector_mem [0:511];

  logic        armed_q;
  logic [8:0]  wr_idx_q;
  logic [7:0]  byte_data_q;

  // Canonical inferred simple-dual-port BSRAM: one write per cycle (stream
  // fill) and one registered read per cycle (sector byte access).
  always_ff @(posedge clk) begin
    if (rd_byte_valid_i)
      sector_mem[wr_idx_q] <= rd_byte_i;
    byte_data_q <= sector_mem[byte_addr_i];
  end

  assign core_rd_req_o    = rd_req_i & armed_q;
  assign core_rd_sector_o = rd_sector_i;
  assign rd_byte_ready_o  = 1'b1;
  assign byte_data_o      = byte_data_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      armed_q  <= 1'b1;
      wr_idx_q <= 9'd0;
    end else begin
      if (!rd_req_i)
        armed_q <= 1'b1;
      else if (core_rd_req_o && (rd_start_i || rd_done_i || rd_error_i))
        armed_q <= 1'b0;

      if (rd_start_i)
        wr_idx_q <= 9'd0;
      else if (rd_byte_valid_i)
        wr_idx_q <= wr_idx_q + 9'd1;
    end
  end
endmodule

`endif  // BESM6_SD_SECTOR_BUF_SV
