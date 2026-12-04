// Address router for the BESM-6 external media port.
//
// besm6_media presents one word channel for the whole media address map:
//
//   0x00000 .. 0xBFFFF : 24 drum controllers (24 * 32768 words)
//   0xC0000 ..         : dense disk volume slots / physIo clone
//
// This router sends the drum range to besm6_drum_store (DDR3 seam in hardware,
// full behavioural model in simulation, BSRAM fallback in the prototype) and
// the remaining range to the SD-backed dense-disk store.  It is purely
// combinational: besm6_media holds a request until ready, and the selected
// backend drives ready/rdata/error.
`ifndef BESM6_MEDIA_ROUTER_SV
`define BESM6_MEDIA_ROUTER_SV

module besm6_media_router #(
  parameter int MEDIA_ADDR_W = 21,
  parameter logic [MEDIA_ADDR_W-1:0] DRUM_LIMIT = 21'hC0000,
  // When set, the whole media map (including the drum range) goes to the
  // dense SD store.  This is the buildable no-DDR3 configuration: drums are
  // backed by the same 6-byte/word SD image and page cache as disks/tapes.
  parameter bit ROUTE_DRUMS_TO_SD = 1'b0
) (
  // Upstream: besm6_media mem_rd_*/mem_wr_*.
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

  // Drum backend (besm6_drum_store or a future DDR3 wrapper).
  output logic                    drum_rd_req_o,
  output logic [MEDIA_ADDR_W-1:0] drum_rd_addr_o,
  input  logic                    drum_rd_ready_i,
  input  logic [47:0]             drum_rd_rdata_i,
  input  logic                    drum_rd_error_i,

  output logic                    drum_wr_req_o,
  output logic [MEDIA_ADDR_W-1:0] drum_wr_addr_o,
  output logic [47:0]             drum_wr_wdata_o,
  input  logic                    drum_wr_ready_i,
  input  logic                    drum_wr_error_i,

  // Dense-disk/tape backend (SD store or its simulation stub).
  output logic                    disk_rd_req_o,
  output logic [MEDIA_ADDR_W-1:0] disk_rd_addr_o,
  input  logic                    disk_rd_ready_i,
  input  logic [47:0]             disk_rd_rdata_i,
  input  logic                    disk_rd_error_i,

  output logic                    disk_wr_req_o,
  output logic [MEDIA_ADDR_W-1:0] disk_wr_addr_o,
  output logic [47:0]             disk_wr_wdata_o,
  input  logic                    disk_wr_ready_i,
  input  logic                    disk_wr_error_i
);
  logic rd_is_drum;
  logic wr_is_drum;

  assign rd_is_drum = !ROUTE_DRUMS_TO_SD && (rd_addr_i < DRUM_LIMIT);
  assign wr_is_drum = !ROUTE_DRUMS_TO_SD && (wr_addr_i < DRUM_LIMIT);

  assign drum_rd_req_o   = rd_req_i && rd_is_drum;
  assign drum_rd_addr_o  = rd_addr_i;
  assign disk_rd_req_o   = rd_req_i && !rd_is_drum;
  assign disk_rd_addr_o  = rd_addr_i;

  assign drum_wr_req_o   = wr_req_i && wr_is_drum;
  assign drum_wr_addr_o  = wr_addr_i;
  assign drum_wr_wdata_o = wr_wdata_i;
  assign disk_wr_req_o   = wr_req_i && !wr_is_drum;
  assign disk_wr_addr_o  = wr_addr_i;
  assign disk_wr_wdata_o = wr_wdata_i;

  assign rd_ready_o = rd_is_drum ? drum_rd_ready_i : disk_rd_ready_i;
  assign rd_rdata_o = rd_is_drum ? drum_rd_rdata_i : disk_rd_rdata_i;
  assign rd_error_o = rd_is_drum ? drum_rd_error_i : disk_rd_error_i;

  assign wr_ready_o = wr_is_drum ? drum_wr_ready_i : disk_wr_ready_i;
  assign wr_error_o = wr_is_drum ? drum_wr_error_i : disk_wr_error_i;
endmodule

`endif  // BESM6_MEDIA_ROUTER_SV
