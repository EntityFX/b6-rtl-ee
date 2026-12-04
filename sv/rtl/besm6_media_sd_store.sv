// SD-backed external media store for besm6_media mem_rd_*/mem_wr_*.
//
// This is the "pure RTL SD SPI backend" choice for the Tang Mega 138K
// profile.  besm6_media already externalises every drum/disk word through a
// single-outstanding 21-bit word port; this module gives that port a 6-byte
// per-word SD image:
//
//   word address -> byte offset = word * 6
//   one BESM media page = 1024 words = 6144 B = 12 SD sectors
//   one E70 sector      =  256 words = 1536 B =  3 SD sectors
//
// The 6-byte word is stored little-endian: byte 0 is word bit 0 (see
// ST_ACCESS), unlike the big-endian SIMH/TapeImage transport files.  The
// optional BASE_SECTOR parameter shifts the whole media map up the card so the
// FAT loader can keep an MBR/FAT partition at low LBAs.
//
// A 6144-byte page cache (twelve 512-byte sectors) is kept in inferred memory.
// Reads/writes inside the cached page are single-cycle after the first access;
// a page change triggers a dirty write-back (only modified sectors) and then a
// twelve-sector load.  The E70 software/RISC-V policy layer sees normal word
// reads/writes and remains responsible for choosing pages/sectors, dirty
// tracking at the architectural level and scheduling; this block only performs
// the raw page/sector movement.
//
// The sibling hard RISC-V AE350 option is intentionally not implemented here:
// the AE350 could own SD/FAT/swap policy through the same sector interface, but
// this PL-only path keeps the memory service self-contained and simulatable
// with a stub (see the Tang top BESM6_SIM path).
//
// Handshake: assert *_req_i until *_ready_o pulses.  ready is also asserted
// with error on a failed SD transaction.  init_start_i starts card init; the
// status outputs are observable through the board LEDs.
`ifndef BESM6_MEDIA_SD_STORE_SV
`define BESM6_MEDIA_SD_STORE_SV

module besm6_media_sd_store #(
  parameter int MEDIA_ADDR_W = 21,
  // First raw SD sector that holds media word 0.  The default 0 preserves the
  // original media-only card layout.  The FAT/menu loader layout sets this to
  // 24576 (12 MiB) so an MBR/FAT partition can live below the media map.
  parameter int BASE_SECTOR  = 0,
  // The page geometry is fixed by the BESM media format and the paging spec.
  parameter int PAGE_WORDS   = 1024,
  parameter int E70_SECTOR_WORDS = 256
) (
  input  logic                    clk,
  input  logic                    rst,

  // Card initialisation control.
  input  logic                    init_start_i,
  output logic                    init_done_o,
  output logic                    init_error_o,
  output logic                    busy_o,

  // besm6_media external media memory port.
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

  // Optional explicit write-back/invalidate (swap policy hook).
  input  logic                    flush_i,
  output logic                    flush_done_o,

  // SD SPI pins.
  output logic                    sd_sclk_o,
  output logic                    sd_mosi_o,
  input  logic                    sd_miso_i,
  output logic                    sd_cs_n_o
);
  localparam int PAGE_BYTES  = PAGE_WORDS * 6;      // 6144
  localparam int PAGE_SECTORS= PAGE_BYTES / 512;    // 12
  localparam int PAGE_W      = (MEDIA_ADDR_W > 10) ? MEDIA_ADDR_W - 10 : 1;
  localparam int SEC_IDX_W   = (PAGE_SECTORS <= 1) ? 1 : $clog2(PAGE_SECTORS);

  // Raw SD sector device.
  logic          sd_rd_req;
  logic [31:0]   sd_rd_sector;
  logic          sd_rd_ready;
  logic [4095:0] sd_rd_data;
  logic          sd_rd_error;
  logic          sd_wr_req;
  logic [31:0]   sd_wr_sector;
  logic [4095:0] sd_wr_data;
  logic          sd_wr_ready;
  logic          sd_wr_error;

  besm6_sd_spi u_sd (
    .clk(clk),
    .rst(rst),
    .start_i(init_start_i),
    .ready_o(init_done_o),
    .init_error_o(init_error_o),
    .busy_o(),
    .status_o(),
    .rd_req_i(sd_rd_req),
    .rd_sector_i(sd_rd_sector),
    .rd_ready_o(sd_rd_ready),
    .rd_data_o(sd_rd_data),
    .rd_error_o(sd_rd_error),
    .wr_req_i(sd_wr_req),
    .wr_sector_i(sd_wr_sector),
    .wr_data_i(sd_wr_data),
    .wr_ready_o(sd_wr_ready),
    .wr_error_o(sd_wr_error),
    .sd_sclk_o(sd_sclk_o),
    .sd_mosi_o(sd_mosi_o),
    .sd_miso_i(sd_miso_i),
    .sd_cs_n_o(sd_cs_n_o)
  );

  // ---------------------------------------------------------------------
  // Page cache.  One architectural media page is 12 sectors.
  // ---------------------------------------------------------------------
  logic [7:0]          page_buf [0:PAGE_BYTES-1];
  logic                cache_valid_q;
  logic [PAGE_W-1:0]   cache_page_q;
  logic [PAGE_SECTORS-1:0] cache_dirty_q;

  // Pending access latched from the word port.
  logic                    pend_write_q;
  logic [MEDIA_ADDR_W-1:0] pend_addr_q;
  logic [47:0]             pend_wdata_q;
  logic [PAGE_W-1:0]       pend_page_q;
  logic [13:0]             pend_byte_off_q;

  logic [PAGE_W-1:0]       req_page;
  logic [13:0]             req_byte_off;
  logic [PAGE_SECTORS-1:0] word_sector_mask;

  logic [31:0]             work_sector_q;
  logic [SEC_IDX_W-1:0]    work_idx_q;
  logic [4095:0]           work_buf_q;
  logic                    flush_mode_q;

  logic        rd_ready_q;
  logic [47:0] rd_rdata_q;
  logic        rd_error_q;
  logic        wr_ready_q;
  logic        wr_error_q;
  logic        flush_done_q;
  logic        op_error_q;

  localparam logic [4:0] ST_IDLE       = 5'd0;
  localparam logic [4:0] ST_CHECK      = 5'd1;
  localparam logic [4:0] ST_WB_FIND    = 5'd2;
  localparam logic [4:0] ST_WB_BUILD   = 5'd3;
  localparam logic [4:0] ST_WB_REQ     = 5'd4;
  localparam logic [4:0] ST_WB_WAIT    = 5'd5;
  localparam logic [4:0] ST_LOAD_REQ   = 5'd6;
  localparam logic [4:0] ST_LOAD_WAIT  = 5'd7;
  localparam logic [4:0] ST_ACCESS     = 5'd8;
  localparam logic [4:0] ST_FLUSH_END  = 5'd9;
  localparam logic [4:0] ST_ERROR      = 5'd10;

  logic [4:0] state;
  integer     wb_sel;

  // 6-byte byte offset inside the 6144-byte page.
  function automatic logic [13:0] word_byte_off(input logic [9:0] word);
    word_byte_off = {word, 2'b00} + {word, 1'b0};
  endfunction

  // BASE_SECTOR + 12 * page, as a raw SD sector number.
  function automatic logic [31:0] page_sector(input logic [PAGE_W-1:0] page);
    page_sector = 32'(BASE_SECTOR) + ({16'd0, page} << 3) +
                  ({16'd0, page} << 2);
  endfunction

  assign req_page      = pend_addr_q[MEDIA_ADDR_W-1:10];
  assign req_byte_off  = word_byte_off(pend_addr_q[9:0]);
  // Sectors touched by six bytes starting at req_byte_off.  A 6-byte word can
  // touch at most two sectors.
  always_comb begin
    word_sector_mask = '0;
    word_sector_mask[req_byte_off / 512] = 1'b1;
    word_sector_mask[(req_byte_off + 14'd5) / 512] = 1'b1;
  end

  assign busy_o = (state != ST_IDLE);

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state          <= ST_IDLE;
      cache_valid_q  <= 1'b0;
      cache_page_q   <= '0;
      cache_dirty_q  <= '0;
      pend_write_q   <= 1'b0;
      pend_addr_q    <= '0;
      pend_wdata_q   <= 48'd0;
      pend_page_q    <= '0;
      pend_byte_off_q<= 14'd0;
      work_sector_q  <= 32'd0;
      work_idx_q     <= '0;
      work_buf_q     <= 4096'd0;
      flush_mode_q   <= 1'b0;
      rd_ready_q     <= 1'b0;
      rd_rdata_q     <= 48'd0;
      rd_error_q     <= 1'b0;
      wr_ready_q     <= 1'b0;
      wr_error_q     <= 1'b0;
      flush_done_q   <= 1'b0;
      op_error_q     <= 1'b0;
    end else begin
      rd_ready_q   <= 1'b0;
      rd_error_q   <= 1'b0;
      wr_ready_q   <= 1'b0;
      wr_error_q   <= 1'b0;
      flush_done_q <= 1'b0;

      case (state)
        ST_IDLE: begin
          if (flush_i) begin
            flush_mode_q <= 1'b1;
            pend_write_q <= 1'b0;
            if (cache_valid_q && (cache_dirty_q != '0))
              state <= ST_WB_FIND;
            else begin
              cache_valid_q <= 1'b0;
              flush_done_q  <= 1'b1;
              state         <= ST_IDLE;
            end
          end else if (rd_req_i || wr_req_i) begin
            pend_write_q <= wr_req_i;
            pend_addr_q  <= wr_req_i ? wr_addr_i : rd_addr_i;
            pend_wdata_q <= wr_wdata_i;
            pend_page_q  <= wr_req_i ? wr_addr_i[MEDIA_ADDR_W-1:10]
                                     : rd_addr_i[MEDIA_ADDR_W-1:10];
            pend_byte_off_q <= word_byte_off(wr_req_i ? wr_addr_i[9:0]
                                                      : rd_addr_i[9:0]);
            flush_mode_q <= 1'b0;
            state        <= ST_CHECK;
          end
        end

        // Decide hit / evict+load.
        ST_CHECK: begin
          if (cache_valid_q && (cache_page_q == pend_page_q)) begin
            state <= ST_ACCESS;
          end else if (cache_valid_q && (cache_dirty_q != '0)) begin
            state <= ST_WB_FIND;
          end else begin
            // Invalidate the stale clean page and load the requested one.
            cache_valid_q <= 1'b0;
            work_idx_q    <= '0;
            state         <= ST_LOAD_REQ;
          end
        end

        // Find the first dirty sector and write it back.
        ST_WB_FIND: begin
          if (cache_dirty_q == '0) begin
            cache_valid_q <= 1'b0;
            if (flush_mode_q) begin
              flush_done_q <= 1'b1;
              state        <= ST_IDLE;
            end else begin
              work_idx_q <= '0;
              state      <= ST_LOAD_REQ;
            end
          end else begin
            // Index of the lowest set dirty bit.  A fixed loop with a
            // sentinel avoids a `break`, which Icarus 12 does not support.
            wb_sel = -1;
            for (int b = 0; b < PAGE_SECTORS; b = b + 1) begin
              if (cache_dirty_q[b] && (wb_sel < 0))
                wb_sel = b;
            end
            work_idx_q <= SEC_IDX_W'(wb_sel);
            state <= ST_WB_BUILD;
          end
        end

        // Pack one cached sector into the 4096-bit SD write beat.
        ST_WB_BUILD: begin
          for (int i = 0; i < 512; i = i + 1)
            work_buf_q[i*8 +: 8] <= page_buf[work_idx_q*512 + i];
          work_sector_q <= page_sector(cache_page_q) + {28'd0, work_idx_q};
          state         <= ST_WB_REQ;
        end

        ST_WB_REQ: begin
          if (sd_wr_ready) begin
            if (sd_wr_error) begin
              op_error_q <= 1'b1;
              state      <= ST_ERROR;
            end else begin
              cache_dirty_q[work_idx_q] <= 1'b0;
              state <= ST_WB_FIND;
            end
          end
        end

        // One-cycle wrapper around the SD write port: the request is
        // combinational in ST_WB_REQ, so just wait here for the pulse.
        ST_WB_WAIT: begin
          state <= ST_WB_FIND;
        end

        // Load twelve sectors into the page cache.
        ST_LOAD_REQ: begin
          if (sd_rd_ready) begin
            for (int i = 0; i < 512; i = i + 1)
              page_buf[work_idx_q*512 + i] <= sd_rd_data[i*8 +: 8];
            if (sd_rd_error) begin
              op_error_q <= 1'b1;
              state      <= ST_ERROR;
            end else if (work_idx_q == PAGE_SECTORS-1) begin
              cache_valid_q <= 1'b1;
              cache_page_q  <= pend_page_q;
              cache_dirty_q <= '0;
              state         <= ST_ACCESS;
            end else begin
              work_idx_q <= work_idx_q + 1'b1;
            end
          end
        end

        ST_LOAD_WAIT: begin
          state <= ST_LOAD_REQ;
        end

        // Cache hit or just-loaded page: perform the word access.
        ST_ACCESS: begin
          if (pend_write_q) begin
            for (int i = 0; i < 6; i = i + 1)
              page_buf[pend_byte_off_q + i] <= pend_wdata_q[i*8 +: 8];
            cache_dirty_q <= cache_dirty_q | word_sector_mask;
            wr_ready_q    <= 1'b1;
            if (op_error_q) wr_error_q <= 1'b1;
          end else begin
            rd_rdata_q <= {page_buf[pend_byte_off_q + 5],
                           page_buf[pend_byte_off_q + 4],
                           page_buf[pend_byte_off_q + 3],
                           page_buf[pend_byte_off_q + 2],
                           page_buf[pend_byte_off_q + 1],
                           page_buf[pend_byte_off_q + 0]};
            rd_ready_q <= 1'b1;
            if (op_error_q) rd_error_q <= 1'b1;
          end
          state <= ST_IDLE;
        end

        ST_FLUSH_END: begin
          flush_done_q <= 1'b1;
          state        <= ST_IDLE;
        end

        ST_ERROR: begin
          // Abort the in-flight card operation.  Report the pending word
          // request so besm6_media does not wait forever.
          cache_valid_q <= 1'b0;
          if (pend_write_q) begin
            wr_ready_q <= 1'b1;
            wr_error_q <= 1'b1;
          end else begin
            rd_ready_q <= 1'b1;
            rd_error_q <= 1'b1;
          end
          if (flush_mode_q) flush_done_q <= 1'b1;
          op_error_q <= 1'b0;
          state      <= ST_IDLE;
        end

        default: state <= ST_IDLE;
      endcase
    end
  end

  // The SD request lines are combinational in the request states.  The device
  // holds them until its ready pulse, so a single-cycle state is enough.
  assign sd_rd_req    = (state == ST_LOAD_REQ);
  assign sd_rd_sector = page_sector(pend_page_q) + {28'd0, work_idx_q};
  assign sd_wr_req    = (state == ST_WB_REQ);
  assign sd_wr_sector = work_sector_q;
  assign sd_wr_data   = work_buf_q;

  assign rd_ready_o = rd_ready_q;
  assign rd_rdata_o = rd_rdata_q;
  assign rd_error_o = rd_error_q;
  assign wr_ready_o = wr_ready_q;
  assign wr_error_o = wr_error_q;
  assign flush_done_o = flush_done_q;

  // Keep the latched byte offset observable for debug; it is also used by the
  // access state above.
  logic unused_off;
  assign unused_off = ^pend_byte_off_q;
endmodule

`endif  // BESM6_MEDIA_SD_STORE_SV
