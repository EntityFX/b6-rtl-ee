// besm6_block_mem_sim - memory-backed 512-byte block device for simulation.
//
// This is the test model for besm6_sd_zone_store.  It implements the same
// abstract block handshake as besm6_sd_spi but stores sectors in a simulation
// array instead of talking to an SD card.  It is NOT synthesizable and is not
// part of the A200T RTL filelist.
//
// A maintenance word port packs/unpacks the media 6-byte word format using the
// same BASE_LBA/zone/sector layout as the store, so a testbench can preload a
// few media words and inspect write-back results.
`ifndef BESM6_BLOCK_MEM_SIM_SV
`define BESM6_BLOCK_MEM_SIM_SV

module besm6_block_mem_sim #(
  parameter int BLOCKS       = 10000,
  parameter int BASE_LBA     = 0,
  parameter int MEDIA_ADDR_W = 21
) (
  input  logic        clk,
  input  logic        rst,

  output logic        ready_o,
  output logic        error_o,

  input  logic        blk_rd_req_i,
  input  logic [31:0] blk_rd_lba_i,
  output logic        blk_rd_ready_o,
  output logic [4095:0] blk_rd_data_o,
  output logic        blk_rd_error_o,

  input  logic        blk_wr_req_i,
  input  logic [31:0] blk_wr_lba_i,
  input  logic [4095:0] blk_wr_data_i,
  output logic        blk_wr_ready_o,
  output logic        blk_wr_error_o,

  // Device-side word maintenance/preload port (simulation only).
  input  logic        word_we_i,
  input  logic [MEDIA_ADDR_W-1:0] word_addr_i,
  input  logic [47:0] word_wdata_i,
  output logic [47:0] word_rdata_o
);

  localparam int SECT_BYTES   = 512;
  localparam int WORD_BYTES   = 6;
  localparam int ZONE_SECTORS = 12;

  logic [4095:0] sectors [0:BLOCKS-1];

  assign ready_o = 1'b1;
  assign error_o = 1'b0;

  assign blk_rd_ready_o = blk_rd_req_i;
  assign blk_rd_error_o = blk_rd_req_i && (blk_rd_lba_i >= BLOCKS);
  assign blk_rd_data_o  = (blk_rd_lba_i < BLOCKS) ? sectors[blk_rd_lba_i]
                                                  : 4096'd0;
  assign blk_wr_ready_o = blk_wr_req_i;
  assign blk_wr_error_o = blk_wr_req_i && (blk_wr_lba_i >= BLOCKS);

  // Word maintenance port: same zone/sector/6-byte packing as the store.
  integer                  mb;
  integer unsigned         m_bytebase, m_sect, m_off, m_lba;
  logic [47:0]             m_rdata;
  logic [MEDIA_ADDR_W-1:0] m_zone;
  logic [9:0]              m_word;

  always_comb begin
    m_zone     = word_addr_i[MEDIA_ADDR_W-1:10];
    m_word     = word_addr_i[9:0];
    m_bytebase = m_word * WORD_BYTES;
    m_rdata    = 48'd0;
    for (mb = 0; mb < WORD_BYTES; mb = mb + 1) begin
      m_sect = (m_bytebase + mb) / SECT_BYTES;
      m_off  = (m_bytebase + mb) % SECT_BYTES;
      m_lba  = BASE_LBA + m_zone * ZONE_SECTORS + m_sect;
      if (m_lba < BLOCKS)
        m_rdata[mb*8 +: 8] = sectors[m_lba][m_off*8 +: 8];
    end
    word_rdata_o = m_rdata;
  end

  // Separate scratch for the sequential process.
  integer                  wi;
  integer                  wb;
  integer unsigned         w_bytebase, w_sect, w_off, w_lba;

  always_ff @(posedge clk) begin
    if (rst) begin
      for (wi = 0; wi < BLOCKS; wi = wi + 1)
        sectors[wi] <= 4096'd0;
    end else begin
      if (blk_wr_req_i && !blk_wr_error_o)
        sectors[blk_wr_lba_i] <= blk_wr_data_i;

      if (word_we_i) begin
        w_bytebase = word_addr_i[9:0] * WORD_BYTES;
        for (wb = 0; wb < WORD_BYTES; wb = wb + 1) begin
          w_sect = (w_bytebase + wb) / SECT_BYTES;
          w_off  = (w_bytebase + wb) % SECT_BYTES;
          w_lba  = BASE_LBA + word_addr_i[MEDIA_ADDR_W-1:10] *
                   ZONE_SECTORS + w_sect;
          if (w_lba < BLOCKS)
            sectors[w_lba][w_off*8 +: 8] <= word_wdata_i[wb*8 +: 8];
        end
      end
    end
  end

endmodule

`endif  // BESM6_BLOCK_MEM_SIM_SV
