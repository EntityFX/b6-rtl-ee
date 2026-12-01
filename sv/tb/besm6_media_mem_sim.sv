// besm6_media_mem_sim - simulation-only backing store for besm6_media.
//
// This module is NOT part of the synthesizable media path.  It provides the
// external 48-bit word memory that besm6_media addresses through its clean
// single-outstanding read/write port, plus the historical simulation preload
// (+DRUM0/+DRUM1/+DRUM14/+DRUM16/+DRUM17/+DISK) and the device-side poke/peek
// port used by the standalone media testbench.
//
// Address map (matches besm6_media):
//   addr[20:0] = 32768 * drum_unit + word          drums 0..23
//   addr[20:0] = 21'hC0000 + 1024 * zone + word    dense disk 288 x 1024
//   addr[20:0] = 21'h108000 + 1024 * zone + word   independent physIo clone
// Total capacity: 24*32768 + 2*288*1024 = 1,376,256 words of 48 bits.
//
// The read path is combinational (ready = req, rdata valid in the same cycle);
// writes commit on the rising edge when req and ready are both high.  This is
// a functional model only: no DRAM cells, RAS/CAS, refresh or ECC.
`ifndef BESM6_MEDIA_MEM_SIM_SV
`define BESM6_MEDIA_MEM_SIM_SV

module besm6_media_mem_sim #(
  parameter int DRUM_BANKS = 24,
  parameter int DRUM_WORDS = 32768,
  parameter int DISK_ZONES = 288,
  parameter int DISK_WORDS = DISK_ZONES * 1024
) (
  input  logic         clk,
  input  logic         rst,

  // Service-side media memory port (single outstanding request per direction).
  input  logic         rd_req_i,
  input  logic [20:0]  rd_addr_i,
  output logic         rd_ready_o,
  output logic [47:0]  rd_rdata_o,
  output logic         rd_error_o,

  input  logic         wr_req_i,
  input  logic [20:0]  wr_addr_i,
  input  logic [47:0]  wr_wdata_i,
  output logic         wr_ready_o,
  output logic         wr_error_o,

  // Simulation/device-side maintenance port.  Local per-image addressing:
  // sel 0=drum0, 1=drum1, 2=disk, 3=aux drum selected by media_drum_unit_i.
  input  logic         media_we_i,
  input  logic [1:0]   media_sel_i,
  input  logic [5:0]   media_drum_unit_i,
  input  logic [18:0]  media_addr_i,
  input  logic [47:0]  media_wdata_i,
  output logic [47:0]  media_rdata_o
);

  localparam int DRUM_TOTAL  = DRUM_BANKS * DRUM_WORDS;
  localparam int MEDIA_TOTAL = DRUM_TOTAL + 2 * DISK_WORDS;
  localparam logic [20:0] DISK_BASE_ADDR = DRUM_TOTAL;
  localparam logic [20:0] PHYSIO_BASE_ADDR = DRUM_TOTAL + DISK_WORDS;

  logic [47:0] drum_mem [0:DRUM_TOTAL-1];
  logic [47:0] disk_mem [0:DISK_WORDS-1];
  logic [47:0] physio_mem [0:DISK_WORDS-1];

  logic [20:0] rd_disk_addr;
  logic [20:0] wr_disk_addr;
  logic [20:0] rd_physio_addr, wr_physio_addr;

  assign rd_disk_addr = rd_addr_i - DISK_BASE_ADDR;
  assign wr_disk_addr = wr_addr_i - DISK_BASE_ADDR;
  assign rd_physio_addr = rd_addr_i - PHYSIO_BASE_ADDR;
  assign wr_physio_addr = wr_addr_i - PHYSIO_BASE_ADDR;

  // -- service-side read port -------------------------------------------------
  assign rd_ready_o = rd_req_i;
  assign rd_error_o = rd_req_i && (rd_addr_i >= MEDIA_TOTAL);
  // Continuous assigns keep Icarus from expanding the large unpacked arrays in
  // an always_comb process.
  assign rd_rdata_o = (rd_addr_i >= MEDIA_TOTAL) ? 48'd0 :
                      (rd_addr_i < DISK_BASE_ADDR)
                          ? drum_mem[rd_addr_i[19:0]]
                           : (rd_addr_i < PHYSIO_BASE_ADDR)
                               ? disk_mem[rd_disk_addr[18:0]]
                               : physio_mem[rd_physio_addr[18:0]];

  // -- service-side write port ------------------------------------------------
  assign wr_ready_o = wr_req_i;
  assign wr_error_o = wr_req_i && (wr_addr_i >= MEDIA_TOTAL);

  always_ff @(posedge clk) begin
    if (wr_req_i && wr_ready_o && !wr_error_o) begin
      if (wr_addr_i < DISK_BASE_ADDR)
        drum_mem[wr_addr_i[19:0]] <= wr_wdata_i;
      else if (wr_addr_i < PHYSIO_BASE_ADDR)
        disk_mem[wr_disk_addr[18:0]] <= wr_wdata_i;
      else
        physio_mem[wr_physio_addr[18:0]] <= wr_wdata_i;
    end
  end

  // -- device-side maintenance port ------------------------------------------
  logic [4:0] media_drum_bank;
  logic       media_drum_ok;

  always_comb begin
    media_drum_bank = 5'd0;
    media_drum_ok   = 1'b0;
    if (media_drum_unit_i == 6'd16) begin
      media_drum_bank = 5'd16;
      media_drum_ok   = 1'b1;
    end else if (media_drum_unit_i == 6'd17) begin
      media_drum_bank = 5'd17;
      media_drum_ok   = 1'b1;
    end
  end

  wire drum_port_in_range = (media_addr_i < DRUM_WORDS);
  wire disk_port_in_range = (media_addr_i < DISK_WORDS);

  assign media_rdata_o =
      (media_sel_i == 2'd0) ? (drum_port_in_range
                               ? drum_mem[media_addr_i[14:0]] : 48'd0) :
      (media_sel_i == 2'd1) ? (drum_port_in_range
                               ? drum_mem[DRUM_WORDS + media_addr_i[14:0]]
                               : 48'd0) :
      (media_sel_i == 2'd2) ? (disk_port_in_range
                               ? disk_mem[media_addr_i] : 48'd0) :
      (media_drum_ok && drum_port_in_range)
                              ? drum_mem[media_drum_bank*DRUM_WORDS +
                                         media_addr_i[14:0]] : 48'd0;

  always_ff @(posedge clk) begin
    if (media_we_i) begin
      case (media_sel_i)
        2'd0: if (drum_port_in_range)
                drum_mem[media_addr_i[14:0]] <= media_wdata_i;
        2'd1: if (drum_port_in_range)
                drum_mem[DRUM_WORDS + media_addr_i[14:0]] <= media_wdata_i;
        2'd2: if (disk_port_in_range)
                disk_mem[media_addr_i] <= media_wdata_i;
        2'd3: if (media_drum_ok && drum_port_in_range)
                drum_mem[media_drum_bank*DRUM_WORDS +
                         media_addr_i[14:0]] <= media_wdata_i;
        default: ; // no image selected: ignored by the maintenance port
      endcase
    end
  end

  // -- simulation-only image preload -----------------------------------------
  integer init_i;
  logic [8*256-1:0] media_file;

  initial begin
    for (init_i = 0; init_i < DRUM_TOTAL; init_i = init_i + 1)
      drum_mem[init_i] = 48'd0;
    for (init_i = 0; init_i < DISK_WORDS; init_i = init_i + 1) begin
      disk_mem[init_i] = 48'd0;
      physio_mem[init_i] = 48'd0;
    end
    if ($value$plusargs("DRUM0=%s", media_file))
      $readmemh(media_file, drum_mem, 0, DRUM_WORDS-1);
    if ($value$plusargs("DRUM1=%s", media_file))
      $readmemh(media_file, drum_mem, DRUM_WORDS, 2*DRUM_WORDS-1);
    if ($value$plusargs("DRUM14=%s", media_file))
      $readmemh(media_file, drum_mem, 14*DRUM_WORDS, 15*DRUM_WORDS-1);
    if ($value$plusargs("DRUM16=%s", media_file))
      $readmemh(media_file, drum_mem, 16*DRUM_WORDS, 17*DRUM_WORDS-1);
    if ($value$plusargs("DRUM17=%s", media_file))
      $readmemh(media_file, drum_mem, 17*DRUM_WORDS, 18*DRUM_WORDS-1);
    if ($value$plusargs("DISK=%s", media_file)) begin
      $readmemh(media_file, disk_mem);
      $readmemh(media_file, physio_mem);
    end
  end

endmodule

`endif  // BESM6_MEDIA_MEM_SIM_SV
