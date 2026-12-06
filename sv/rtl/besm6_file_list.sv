// besm6_file_list -- one-write/one-read inferred BSRAM file record table.
//
// The SD/FAT boot menu needs to remember every selectable image on the card
// (up to 256 entries) without spending 20 bytes of registers per file.  A
// 256 x 160-bit table is 40,960 bits; on the Gowin 60B this is about three
// 18-Kbit BSRAM blocks, not LUTs.  The menu does not keep per-entry state in
// flip-flops.
//
// Record format (160 bits, byte 0 = bits [7:0]):
//   [87:0]    raw 8.3 name, name[0] at [7:0]
//   [119:88]  first cluster
//   [151:120] file size in bytes
//   [153:152] flags: bit0 valid, bit1 extension is .DUB
//   [159:154] reserved
//
// This is a single-port memory: the menu scans (writes) first and only reads
// while navigating/loading, so read and write never coincide.  A shared address
// mux makes the one-port intent explicit and maps to a single-port Gowin BSRAM
// (SPX9/SP).  The earlier separate read/write-address form inferred SDPX9B,
// whose reset port does not match the GW5A techmap used by the 60K flow.
`ifndef BESM6_FILE_LIST_SV
`define BESM6_FILE_LIST_SV

module besm6_file_list #(
  parameter int INDEX_W  = 8,
  parameter int RECORD_W = 160
) (
  input  logic                 clk,

  input  logic                 wr_en_i,
  input  logic [INDEX_W-1:0]   wr_idx_i,
  input  logic [RECORD_W-1:0]  wr_data_i,

  input  logic                 rd_en_i,
  input  logic [INDEX_W-1:0]   rd_idx_i,
  output logic [RECORD_W-1:0]  rd_data_o,
  output logic                 rd_valid_o
);
  localparam int DEPTH = (1 << INDEX_W);

  (* ram_style = "block" *) logic [RECORD_W-1:0] mem [0:DEPTH-1];
  logic [RECORD_W-1:0] rd_data_q;
  logic                rd_valid_q;
  logic [INDEX_W-1:0]  addr;

  // Write wins if both are presented (the menu never does).
  assign addr = wr_en_i ? wr_idx_i : rd_idx_i;

  always_ff @(posedge clk) begin
    if (wr_en_i)
      mem[addr] <= wr_data_i;
    else if (rd_en_i)
      rd_data_q <= mem[addr];

    rd_valid_q <= rd_en_i;
  end

  assign rd_data_o  = rd_data_q;
  assign rd_valid_o = rd_valid_q;

endmodule

`endif  // BESM6_FILE_LIST_SV
