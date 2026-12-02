// besm6_sd_zone_store - SD-backed external media memory for besm6_media.
//
// This module is the synthesizable replacement for the simulation-only
// besm6_media_mem_sim.  It presents the same single-outstanding read/write
// word port that besm6_media drives and maps the media word address space onto
// 512-byte SD card sectors:
//
//   media word address map (identical to besm6_media / media_mem_sim):
//     drums 0..23      : 32768 words each           (786432 words)
//     disk slots 0..2  : 294912 words each          (884736 words)
//     physIo clone     : 294912 words               (294912 words)
//     total                                           1966080 words
//
//   zone = 1024 media words = 6144 bytes = 12 SD sectors
//   sector drum area = 256 words = 1536 bytes = 3 sectors (a subrange of a
//   zone).  Words are packed 6 bytes per word across the 12 sectors exactly, so
//   a word may cross a sector boundary.
//
//   card LBA = BASE_LBA + zone * 12 + sector
//
// A two-way, fully-associative-by-tag zone cache holds two 6144-byte zones
// (the E57 ASSIGN copy alternates source and destination zones).  Reads are
// write-back cached; a dirty zone is flushed on eviction and on flush_req_i.
// A new zone is allocated on a write miss (write-allocate), and the complete
// zone is loaded before the write is acknowledged.
//
// This block never talks to a host file system.  It only drives the abstract
// block-device handshake implemented by besm6_sd_spi (real card) or by the
// memory-backed test model used in simulation.
`ifndef BESM6_SD_ZONE_STORE_SV
`define BESM6_SD_ZONE_STORE_SV

module besm6_sd_zone_store #(
  parameter int MEDIA_ADDR_W = 21,
  parameter int BASE_LBA     = 2048,
  parameter int VOLUME_SLOTS = 3,
  parameter int WAYS         = 2
) (
  input  logic        clk,
  input  logic        rst,

  // Media service word port (same contract as besm6_media_mem_sim).
  input  logic        rd_req_i,
  input  logic [MEDIA_ADDR_W-1:0] rd_addr_i,
  output logic        rd_ready_o,
  output logic [47:0] rd_rdata_o,
  output logic        rd_error_o,

  input  logic        wr_req_i,
  input  logic [MEDIA_ADDR_W-1:0] wr_addr_i,
  input  logic [47:0] wr_wdata_i,
  output logic        wr_ready_o,
  output logic        wr_error_o,

  // Abstract 512-byte block device.  blk_*_req_o is held until the matching
  // ready pulse; data/error are sampled with ready.
  input  logic        dev_error_i = 1'b0,
  output logic        blk_rd_req_o,
  output logic [31:0] blk_rd_lba_o,
  input  logic        blk_rd_ready_i,
  input  logic [4095:0] blk_rd_data_i,
  input  logic        blk_rd_error_i,
  output logic        blk_wr_req_o,
  output logic [31:0] blk_wr_lba_o,
  output logic [4095:0] blk_wr_data_o,
  input  logic        blk_wr_ready_i,
  input  logic        blk_wr_error_i,

  // Flush/status.  flush_req_i is level-sensitive; flush_done_o is a pulse.
  input  logic        flush_req_i = 1'b0,
  output logic        flush_busy_o,
  output logic        flush_done_o,
  output logic        dirty_o,
  output logic        busy_o,
  output logic        error_o
);
  localparam int DRUM_BANKS   = 24;
  localparam int DRUM_WORDS   = 32768;
  localparam int DISK_ZONES   = 288;
  localparam int DISK_WORDS   = DISK_ZONES * 1024;
  localparam int MEDIA_TOTAL  = DRUM_BANKS * DRUM_WORDS +
                                (VOLUME_SLOTS + 1) * DISK_WORDS;

  localparam int ZONE_WORDS   = 1024;
  localparam int WORD_BYTES   = 6;
  localparam int ZONE_BYTES   = ZONE_WORDS * WORD_BYTES;   // 6144
  localparam int ZONE_SECTORS = ZONE_BYTES / 512;           // 12
  localparam int TOTAL_ZONES  = MEDIA_TOTAL / ZONE_WORDS;   // 1920
  localparam int ZONE_W       = $clog2(TOTAL_ZONES);
  localparam int WAY_W        = (WAYS <= 1) ? 1 : $clog2(WAYS);

  // ---------------------------------------------------------------------
  // Storage.  Each way is a flat 6144-byte zone buffer.  Keeping bytes
  // directly makes the packed 6-byte word format exact at sector boundaries.
  // ---------------------------------------------------------------------
  logic [7:0] zbyte [0:WAYS*ZONE_BYTES-1];

  logic [ZONE_W-1:0] tag_q  [0:WAYS-1];
  logic              valid_q[0:WAYS-1];
  logic [WAYS*ZONE_SECTORS-1:0] dirty_q;
  logic [WAY_W-1:0]  last_q;

  // ---------------------------------------------------------------------
  // FSM.
  // ---------------------------------------------------------------------
  localparam logic [4:0] ST_IDLE       = 5'd0;
  localparam logic [4:0] ST_LOOK       = 5'd1;
  localparam logic [4:0] ST_FLUSH_PREP = 5'd2;
  localparam logic [4:0] ST_FLUSH_BYTE = 5'd3;
  localparam logic [4:0] ST_FLUSH_REQ  = 5'd4;
  localparam logic [4:0] ST_LOAD_REQ   = 5'd5;
  localparam logic [4:0] ST_LOAD_BYTE  = 5'd6;
  localparam logic [4:0] ST_APPLY_RD   = 5'd7;
  localparam logic [4:0] ST_APPLY_WR   = 5'd8;
  localparam logic [4:0] ST_ERROR_DONE = 5'd9;
  localparam logic [4:0] ST_FALL_SCAN  = 5'd10;

  logic [4:0]  state_q;

  logic        req_kind_q;       // 0 = read, 1 = write
  logic [MEDIA_ADDR_W-1:0] req_addr_q;
  logic [47:0] req_wdata_q;
  logic [9:0]  req_word_q;
  logic [ZONE_W-1:0] req_zone_q;
  logic        req_valid_q;

  logic [WAYS-1:0]   hit_vec;
  logic [WAY_W-1:0]  hit_way;
  logic [WAY_W-1:0]  victim_way;
  logic [WAY_W-1:0]  op_way_q;
  logic [3:0]        fa_way_q;     // flush-all scanner can run past WAYS

  logic [3:0]  flush_sec_q;
  logic [3:0]  load_sec_q;
  logic [8:0]  byte_idx_q;
  logic [4095:0] sector_shift_q;
  logic [4095:0] flush_shift_q;
  logic        flush_all_q;
  logic        flush_pending_q;
  logic        flush_done_q;

  logic        rd_hold_q;
  logic        wr_hold_q;

  assign busy_o      = (state_q != ST_IDLE);
  assign flush_busy_o= flush_pending_q | (state_q == ST_FALL_SCAN) |
                       (state_q == ST_FLUSH_PREP) |
                       (state_q == ST_FLUSH_BYTE) |
                       (state_q == ST_FLUSH_REQ);
  assign dirty_o     = |dirty_q;

  // ---------------------------------------------------------------------
  // Cache lookup and victim selection.
  // ---------------------------------------------------------------------
  integer i;
  always_comb begin
    hit_vec  = '0;
    hit_way  = '0;
    for (i = 0; i < WAYS; i = i + 1) begin
      if (valid_q[i] && (tag_q[i] == req_zone_q)) begin
        hit_vec[i] = 1'b1;
        hit_way    = i[WAY_W-1:0];
      end
    end
  end

  always_comb begin
    victim_way = '0;
    // Prefer an invalid way; otherwise take the way after the last hit.
    if (!valid_q[0]) begin
      victim_way = '0;
    end else if (WAYS > 1 && !valid_q[1]) begin
      victim_way = 1'b1;
    end else if (WAYS > 1) begin
      victim_way = ~last_q;
    end
  end

  // ---------------------------------------------------------------------
  // Word extraction from a byte zone.
  // ---------------------------------------------------------------------
  function automatic logic [47:0] zone_word(
      input int unsigned way,
      input logic [9:0] word
  );
    logic [47:0] w;
    int unsigned base;
    int unsigned b;
    begin
      base = way * ZONE_BYTES + word * WORD_BYTES;
      w = 48'd0;
      for (b = 0; b < WORD_BYTES; b = b + 1)
        w[b*8 +: 8] = zbyte[base + b];
      zone_word = w;
    end
  endfunction

  // ---------------------------------------------------------------------
  // Block request outputs (combinational request levels, held until ready).
  // ---------------------------------------------------------------------
  logic [31:0] rd_lba_c;
  logic [31:0] wr_lba_c;

  assign blk_rd_req_o  = (state_q == ST_LOAD_REQ);
  assign blk_rd_lba_o  = rd_lba_c;
  assign blk_wr_req_o  = (state_q == ST_FLUSH_REQ);
  assign blk_wr_lba_o  = wr_lba_c;
  assign blk_wr_data_o = flush_shift_q;

  // During a load the target zone is req_zone_q; during flush it is the
  // victim/FlushAll way's current tag.
  assign rd_lba_c = BASE_LBA + req_zone_q * ZONE_SECTORS + load_sec_q;
  assign wr_lba_c = BASE_LBA +
                    (flush_all_q ? tag_q[op_way_q] : tag_q[op_way_q]) *
                    ZONE_SECTORS + flush_sec_q;

  // ---------------------------------------------------------------------
  // Main sequential logic.
  // ---------------------------------------------------------------------
  integer b;
  integer unsigned boff, bsec;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state_q       <= ST_IDLE;
      req_kind_q    <= 1'b0;
      req_addr_q    <= '0;
      req_wdata_q   <= 48'd0;
      req_word_q    <= 10'd0;
      req_zone_q    <= '0;
      req_valid_q   <= 1'b0;
      op_way_q      <= '0;
      fa_way_q      <= 4'd0;
      last_q        <= '0;
      flush_sec_q   <= 4'd0;
      load_sec_q    <= 4'd0;
      byte_idx_q    <= 9'd0;
      sector_shift_q<= 4096'd0;
      flush_shift_q <= 4096'd0;
      flush_all_q   <= 1'b0;
      flush_pending_q <= 1'b0;
      flush_done_q  <= 1'b0;
      rd_hold_q     <= 1'b0;
      wr_hold_q     <= 1'b0;
      rd_ready_o    <= 1'b0;
      rd_rdata_o    <= 48'd0;
      rd_error_o    <= 1'b0;
      wr_ready_o    <= 1'b0;
      wr_error_o    <= 1'b0;
      flush_done_o  <= 1'b0;
      error_o       <= 1'b0;
      dirty_q       <= '0;
      for (int j = 0; j < WAYS; j = j + 1) begin
        tag_q[j]   <= '0;
        valid_q[j] <= 1'b0;
      end
    end else begin
      rd_ready_o   <= 1'b0;
      wr_ready_o   <= 1'b0;
      flush_done_o <= 1'b0;

      if (!rd_req_i) rd_hold_q <= 1'b0;
      if (!wr_req_i) wr_hold_q <= 1'b0;
      if (flush_req_i) flush_pending_q <= 1'b1;

      case (state_q)
        // ---------------------------------------------------------------
        ST_IDLE: begin
          if (flush_pending_q) begin
            flush_pending_q <= 1'b0;
            flush_all_q     <= 1'b1;
            fa_way_q        <= 4'd0;
            op_way_q        <= '0;
            flush_sec_q     <= 4'd0;
            state_q         <= ST_FALL_SCAN;
          end else if (rd_req_i && !rd_hold_q) begin
            req_kind_q  <= 1'b0;
            req_addr_q  <= rd_addr_i;
            req_word_q  <= rd_addr_i[9:0];
            req_zone_q  <= rd_addr_i[MEDIA_ADDR_W-1:10];
            req_valid_q <= (rd_addr_i < MEDIA_TOTAL);
            state_q     <= ST_LOOK;
          end else if (wr_req_i && !wr_hold_q) begin
            req_kind_q  <= 1'b1;
            req_addr_q  <= wr_addr_i;
            req_wdata_q <= wr_wdata_i;
            req_word_q  <= wr_addr_i[9:0];
            req_zone_q  <= wr_addr_i[MEDIA_ADDR_W-1:10];
            req_valid_q <= (wr_addr_i < MEDIA_TOTAL);
            state_q     <= ST_LOOK;
          end
        end

        // ---------------------------------------------------------------
        ST_LOOK: begin
          if (!req_valid_q) begin
            state_q <= ST_ERROR_DONE;
          end else if (|hit_vec) begin
            op_way_q <= hit_way;
            last_q   <= hit_way;
            state_q  <= req_kind_q ? ST_APPLY_WR : ST_APPLY_RD;
          end else begin
            op_way_q    <= victim_way;
            flush_sec_q <= 4'd0;
            load_sec_q  <= 4'd0;
            flush_all_q <= 1'b0;
            // Dirty eviction first, otherwise load the new zone.
            if (|(dirty_q[victim_way * ZONE_SECTORS +: ZONE_SECTORS]))
              state_q <= ST_FLUSH_PREP;
            else
              state_q <= ST_LOAD_REQ;
          end
        end

        // ---------------------------------------------------------------
        // Flush one sector of op_way (eviction or flush-all scan).
        // ---------------------------------------------------------------
        ST_FLUSH_PREP: begin
          if (dirty_q[op_way_q * ZONE_SECTORS + flush_sec_q]) begin
            flush_shift_q <= 4096'd0;
            byte_idx_q    <= 9'd0;
            state_q       <= ST_FLUSH_BYTE;
          end else begin
            if (flush_sec_q == ZONE_SECTORS-1) begin
              if (flush_all_q) begin
                // Move to the next way and continue scanning.
                fa_way_q    <= fa_way_q + 4'd1;
                op_way_q    <= op_way_q + 1'b1;
                flush_sec_q <= 4'd0;
                state_q     <= ST_FALL_SCAN;
              end else begin
                state_q <= ST_LOAD_REQ;
              end
            end else begin
              flush_sec_q <= flush_sec_q + 4'd1;
              state_q     <= ST_FLUSH_PREP;
            end
          end
        end

        ST_FLUSH_BYTE: begin
          // Insert byte 511 first so that byte 0 ends in bits [7:0] and the
          // resulting 4096-bit vector matches the block-device byte order.
          flush_shift_q <= {flush_shift_q[4087:0],
                            zbyte[op_way_q * ZONE_BYTES +
                                  flush_sec_q * 512 +
                                  (9'd511 - byte_idx_q)]};
          if (byte_idx_q == 9'd511) begin
            state_q <= ST_FLUSH_REQ;
          end else begin
            byte_idx_q <= byte_idx_q + 9'd1;
          end
        end

        ST_FLUSH_REQ: begin
          if (dev_error_i) begin
            state_q <= ST_ERROR_DONE;
          end else if (blk_wr_ready_i) begin
            if (blk_wr_error_i) begin
              state_q <= ST_ERROR_DONE;
            end else begin
              dirty_q[op_way_q * ZONE_SECTORS + flush_sec_q] <= 1'b0;
              if (flush_all_q) begin
                // Continue scanning all ways/sectors.
                if (flush_sec_q == ZONE_SECTORS-1) begin
                  fa_way_q    <= fa_way_q + 4'd1;
                  op_way_q    <= op_way_q + 1'b1;
                  flush_sec_q <= 4'd0;
                end else begin
                  flush_sec_q <= flush_sec_q + 4'd1;
                end
                state_q <= ST_FALL_SCAN;
              end else begin
                if (flush_sec_q == ZONE_SECTORS-1)
                  state_q <= ST_LOAD_REQ;
                else begin
                  flush_sec_q <= flush_sec_q + 4'd1;
                  state_q     <= ST_FLUSH_PREP;
                end
              end
            end
          end
        end

        // ---------------------------------------------------------------
        // Load a complete 12-sector zone into op_way.
        // ---------------------------------------------------------------
        ST_LOAD_REQ: begin
          if (dev_error_i) begin
            state_q <= ST_ERROR_DONE;
          end else if (blk_rd_ready_i) begin
            if (blk_rd_error_i) begin
              state_q <= ST_ERROR_DONE;
            end else begin
              sector_shift_q <= blk_rd_data_i;
              byte_idx_q     <= 9'd0;
              state_q        <= ST_LOAD_BYTE;
            end
          end
        end

        ST_LOAD_BYTE: begin
          // Block byte 0 is in bits [7:0]; shift it out first.
          zbyte[op_way_q * ZONE_BYTES + load_sec_q * 512 + byte_idx_q]
              <= sector_shift_q[7:0];
          sector_shift_q <= {8'h00, sector_shift_q[4095:8]};
          if (byte_idx_q == 9'd511) begin
            if (load_sec_q == ZONE_SECTORS-1) begin
              tag_q[op_way_q]  <= req_zone_q;
              valid_q[op_way_q]<= 1'b1;
              for (b = 0; b < ZONE_SECTORS; b = b + 1)
                dirty_q[op_way_q * ZONE_SECTORS + b] <= 1'b0;
              last_q           <= op_way_q;
              state_q          <= req_kind_q ? ST_APPLY_WR : ST_APPLY_RD;
            end else begin
              load_sec_q <= load_sec_q + 4'd1;
              state_q    <= ST_LOAD_REQ;
            end
          end else begin
            byte_idx_q <= byte_idx_q + 9'd1;
          end
        end

        // ---------------------------------------------------------------
        // Service the original request from the (now resident) zone.
        // ---------------------------------------------------------------
        ST_APPLY_RD: begin
          rd_rdata_o <= zone_word(op_way_q, req_word_q);
          rd_ready_o <= 1'b1;
          rd_error_o <= 1'b0;
          rd_hold_q  <= 1'b1;
          state_q    <= ST_IDLE;
        end

        ST_APPLY_WR: begin
          // Packed 6-byte word; mark every sector touched by the word.
          for (b = 0; b < WORD_BYTES; b = b + 1) begin
            boff = req_word_q * WORD_BYTES + b;
            bsec = boff / 512;
            zbyte[op_way_q * ZONE_BYTES + boff] <= req_wdata_q[b*8 +: 8];
            dirty_q[op_way_q * ZONE_SECTORS + bsec] <= 1'b1;
          end
          wr_ready_o <= 1'b1;
          wr_error_o <= 1'b0;
          wr_hold_q  <= 1'b1;
          state_q    <= ST_IDLE;
        end

        // ---------------------------------------------------------------
        // Flush-all scanner.  op_way_q is the current way, flush_sec_q the
        // current sector; both advance until all ways are exhausted.
        // ---------------------------------------------------------------
        ST_FALL_SCAN: begin
          if (fa_way_q >= WAYS) begin
            flush_all_q <= 1'b0;
            flush_done_q<= 1'b1;
            flush_done_o<= 1'b1;
            state_q     <= ST_IDLE;
          end else if (dirty_q[fa_way_q * ZONE_SECTORS + flush_sec_q]) begin
            op_way_q <= fa_way_q[WAY_W-1:0];
            state_q  <= ST_FLUSH_PREP;
          end else if (flush_sec_q == ZONE_SECTORS-1) begin
            fa_way_q    <= fa_way_q + 4'd1;
            flush_sec_q <= 4'd0;
          end else begin
            flush_sec_q <= flush_sec_q + 4'd1;
          end
        end

        // ---------------------------------------------------------------
        ST_ERROR_DONE: begin
          // Only a media request gets a completion pulse; a flush-all error
          // just clears the flush state and reports through error_o.
          if (!flush_all_q) begin
            if (req_kind_q) begin
              wr_ready_o <= 1'b1;
              wr_error_o <= 1'b1;
              wr_hold_q  <= 1'b1;
            end else begin
              rd_ready_o <= 1'b1;
              rd_error_o <= 1'b1;
              rd_hold_q  <= 1'b1;
            end
          end
          flush_all_q <= 1'b0;
          error_o     <= 1'b1;
          state_q     <= ST_IDLE;
        end

        default: state_q <= ST_IDLE;
      endcase
    end
  end

endmodule

`endif  // BESM6_SD_ZONE_STORE_SV
