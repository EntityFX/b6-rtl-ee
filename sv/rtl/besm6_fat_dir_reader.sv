// besm6_fat_dir_reader -- read-only FAT16/FAT32 root-directory enumerator.
//
// The block owns no SD pins and no filesystem cache.  It consumes a simple
// single-outstanding 512-byte sector-read client (the same level handshake as
// besm6_sd_spi's rd_* port) and emits one pulse per visible 8.3 file entry.
//
// Scope:
//   * MBR partition table (types 0x04/0x06/0x0E FAT16, 0x0B/0x0C FAT32), or a
//     superfloppy boot sector at LBA 0;
//   * BPB validation (512-byte sectors, non-zero power-of-two cluster size);
//   * FAT16 fixed root directory;
//   * FAT32 root directory cluster chain (FAT table read per cluster);
//   * skips deleted entries, LFN entries, volume labels and subdirectories.
//
// It does NOT read file contents, follow non-root directory trees, parse long
// names, or write anything.  A UART menu can consume entry_valid_o and then use
// besm6_fat_file_stream with the emitted first cluster and size.
`ifndef BESM6_FAT_DIR_READER_SV
`define BESM6_FAT_DIR_READER_SV

module besm6_fat_dir_reader (
  input  logic         clk,
  input  logic         rst,
  input  logic         start_i,
  output logic         busy_o,
  output logic         done_o,
  output logic         error_o,

  // 512-byte sector-read client.  Hold rd_req_o/rd_lba_o until rd_ready_i.
  output logic         rd_req_o,
  output logic [31:0]  rd_lba_o,
  input  logic         rd_ready_i,
  input  logic [4095:0] rd_data_i,
  input  logic         rd_error_i,

  // One-cycle entry pulse.
  output logic         entry_valid_o,
  output logic [87:0]  entry_name_o,   // 11 raw bytes, name[0] at [7:0]
  output logic [7:0]   entry_attr_o,
  output logic [31:0]  entry_cluster_o,
  output logic [31:0]  entry_size_o,

  // Discovered geometry (stable after done_o).
  output logic [31:0]  part_lba_o,
  output logic [31:0]  fat_lba_o,
  output logic [31:0]  data_lba_o,
  output logic [7:0]   sectors_per_cluster_o,
  output logic         fat32_o,
  output logic [15:0]  root_entries_o,
  output logic [31:0]  root_cluster_o
);
  // ---------------------------------------------------------------------
  // Sector byte helpers (byte 0 is rd_data_i[7:0]).
  // ---------------------------------------------------------------------
  function automatic logic [7:0] sec_byte(
    input logic [4095:0] s, input int idx);
    sec_byte = s[idx*8 +: 8];
  endfunction

  function automatic logic [15:0] sec_le16(
    input logic [4095:0] s, input int idx);
    sec_le16 = {sec_byte(s, idx + 1), sec_byte(s, idx)};
  endfunction

  function automatic logic [31:0] sec_le32(
    input logic [4095:0] s, input int idx);
    sec_le32 = {sec_byte(s, idx + 3), sec_byte(s, idx + 2),
                sec_byte(s, idx + 1), sec_byte(s, idx)};
  endfunction

  function automatic logic [31:0] mul_spc(
    input logic [31:0] cluster, input logic [7:0] spc);
    mul_spc = (cluster - 32'd2) * {24'd0, spc};
  endfunction

  // ---------------------------------------------------------------------
  // FSM.
  // ---------------------------------------------------------------------
  localparam logic [3:0] ST_IDLE       = 4'd0;
  localparam logic [3:0] ST_MBR_REQ    = 4'd1;
  localparam logic [3:0] ST_MBR_CHK    = 4'd2;
  localparam logic [3:0] ST_BOOT_REQ   = 4'd3;
  localparam logic [3:0] ST_BOOT_CHK   = 4'd4;
  localparam logic [3:0] ST_ROOT_START = 4'd5;
  localparam logic [3:0] ST_ROOT_REQ   = 4'd6;
  localparam logic [3:0] ST_ROOT_PARSE = 4'd7;
  localparam logic [3:0] ST_ROOT_NEXT  = 4'd8;
  localparam logic [3:0] ST_FAT_REQ    = 4'd9;
  localparam logic [3:0] ST_FAT_CHK    = 4'd10;
  localparam logic [3:0] ST_DONE       = 4'd11;
  localparam logic [3:0] ST_ERROR      = 4'd12;

  logic [3:0]  state;
  logic        done_q;
  logic        error_q;
  logic        entry_valid_q;

  logic [31:0] part_lba_q;
  logic [31:0] fat_lba_q;
  logic [31:0] data_lba_q;
  logic [31:0] fat_size_q;
  logic [31:0] root_sectors_q;
  logic [31:0] root_cluster_q;
  logic [31:0] cur_cluster_q;
  logic [31:0] root_sec_q;
  logic [31:0] fat_sec_q;
  logic [31:0] fat_off_q;
  logic [31:0] rd_lba_q;
  logic [7:0]  spc_q;
  logic [7:0]  num_fats_q;
  logic [15:0] root_entries_q;
  logic        fat32_q;
  logic [4:0]  ent_idx_q;

  logic [87:0] entry_name_q;
  logic [7:0]  entry_attr_q;
  logic [31:0] entry_cluster_q;
  logic [31:0] entry_size_q;

  assign busy_o  = (state != ST_IDLE) && (state != ST_DONE) &&
                   (state != ST_ERROR);
  assign done_o  = done_q;
  assign error_o = error_q;

  assign part_lba_o = part_lba_q;
  assign fat_lba_o  = fat_lba_q;
  assign data_lba_o = data_lba_q;
  assign sectors_per_cluster_o = spc_q;
  assign fat32_o    = fat32_q;
  assign root_entries_o = root_entries_q;
  assign root_cluster_o = root_cluster_q;

  assign entry_valid_o = entry_valid_q;
  assign entry_name_o    = entry_name_q;
  assign entry_attr_o    = entry_attr_q;
  assign entry_cluster_o = entry_cluster_q;
  assign entry_size_o    = entry_size_q;

  assign rd_req_o = (state == ST_MBR_REQ)  || (state == ST_BOOT_REQ) ||
                    (state == ST_ROOT_REQ) || (state == ST_FAT_REQ);
  assign rd_lba_o = rd_lba_q;

  logic [31:0] root_lba_c;
  logic        mbr_ok;
  logic [7:0]  ptype_c;
  logic [31:0] next_cluster_c;
  logic [7:0]  cur_first_c;
  logic [7:0]  cur_attr_c;
  logic [31:0] fat_size_c;
  logic [31:0] root_secs_c;
  logic [31:0] data_lba_c;

  assign root_lba_c = fat_lba_q + ({24'd0, num_fats_q} * fat_size_q);
  assign next_cluster_c = sec_le32(rd_data_i, fat_off_q);
  assign cur_first_c = sec_byte(rd_data_i, ent_idx_q * 32);
  assign cur_attr_c  = sec_byte(rd_data_i, ent_idx_q * 32 + 11);
  assign fat_size_c = (sec_le16(rd_data_i, 22) != 16'd0)
                      ? {16'd0, sec_le16(rd_data_i, 22)}
                      : sec_le32(rd_data_i, 36);
  assign root_secs_c = (({16'd0, sec_le16(rd_data_i, 17)} * 32) + 511) >> 9;
  assign data_lba_c = part_lba_q + {16'd0, sec_le16(rd_data_i, 14)} +
                      (sec_byte(rd_data_i, 16) * fat_size_c) + root_secs_c;

  always_comb begin
    ptype_c = sec_byte(rd_data_i, 450);
    mbr_ok = (ptype_c == 8'h04) || (ptype_c == 8'h06) ||
             (ptype_c == 8'h0E) || (ptype_c == 8'h0B) ||
             (ptype_c == 8'h0C);
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state           <= ST_IDLE;
      done_q          <= 1'b0;
      error_q         <= 1'b0;
      entry_valid_q   <= 1'b0;
      part_lba_q      <= 32'd0;
      fat_lba_q       <= 32'd0;
      data_lba_q      <= 32'd0;
      fat_size_q      <= 32'd0;
      root_sectors_q  <= 32'd0;
      root_cluster_q  <= 32'd0;
      cur_cluster_q   <= 32'd0;
      root_sec_q      <= 32'd0;
      fat_sec_q       <= 32'd0;
      fat_off_q       <= 32'd0;
      rd_lba_q        <= 32'd0;
      spc_q           <= 8'd0;
      num_fats_q      <= 8'd0;
      root_entries_q  <= 16'd0;
      fat32_q         <= 1'b0;
      ent_idx_q       <= 5'd0;
      entry_name_q    <= 88'd0;
      entry_attr_q    <= 8'd0;
      entry_cluster_q <= 32'd0;
      entry_size_q    <= 32'd0;
    end else begin
      entry_valid_q <= 1'b0;

      case (state)
        ST_IDLE: begin
          done_q  <= 1'b0;
          error_q <= 1'b0;
          if (start_i) begin
            rd_lba_q <= 32'd0;
            state    <= ST_MBR_REQ;
          end
        end

        // -----------------------------------------------------------------
        // Sector 0: MBR or superfloppy boot sector.
        // -----------------------------------------------------------------
        ST_MBR_REQ: begin
          if (rd_ready_i) begin
            if (rd_error_i) begin
              state <= ST_ERROR;
            end else begin
              state <= ST_MBR_CHK;
            end
          end
        end

        ST_MBR_CHK: begin
          if ((sec_byte(rd_data_i, 510) == 8'h55) &&
              (sec_byte(rd_data_i, 511) == 8'hAA)) begin
            if (mbr_ok && (sec_le32(rd_data_i, 454) != 32'd0)) begin
              part_lba_q <= sec_le32(rd_data_i, 454);
              rd_lba_q   <= sec_le32(rd_data_i, 454);
              state      <= ST_BOOT_REQ;
            end else if ((sec_le16(rd_data_i, 11) == 16'd512) &&
                         (sec_byte(rd_data_i, 0) == 8'hEB ||
                          sec_byte(rd_data_i, 0) == 8'hE9)) begin
              // Superfloppy: sector 0 is the BPB itself.
              part_lba_q <= 32'd0;
              rd_lba_q   <= 32'd0;
              state      <= ST_BOOT_REQ;
            end else begin
              state <= ST_ERROR;
            end
          end else begin
            state <= ST_ERROR;
          end
        end

        // -----------------------------------------------------------------
        // BPB.
        // -----------------------------------------------------------------
        ST_BOOT_REQ: begin
          if (rd_ready_i) begin
            if (rd_error_i) state <= ST_ERROR;
            else            state <= ST_BOOT_CHK;
          end
        end

        ST_BOOT_CHK: begin
          if ((sec_le16(rd_data_i, 11) != 16'd512) ||
              (sec_byte(rd_data_i, 13) == 8'd0) ||
              ((sec_byte(rd_data_i, 13) & (sec_byte(rd_data_i, 13) - 8'd1)) != 8'd0) ||
              (sec_byte(rd_data_i, 16) == 8'd0)) begin
            state <= ST_ERROR;
          end else begin
            spc_q          <= sec_byte(rd_data_i, 13);
            num_fats_q     <= sec_byte(rd_data_i, 16);
            root_entries_q <= sec_le16(rd_data_i, 17);
            fat_lba_q      <= part_lba_q + {16'd0, sec_le16(rd_data_i, 14)};
            fat_size_q     <= fat_size_c;
            data_lba_q     <= data_lba_c;
            if (sec_le16(rd_data_i, 22) != 16'd0) begin
              fat32_q     <= 1'b0;
              root_cluster_q <= 32'd0;
            end else begin
              fat32_q     <= 1'b1;
              root_cluster_q <= sec_le32(rd_data_i, 44);
            end
            root_sectors_q <= root_secs_c;
            root_sec_q     <= 32'd0;
            ent_idx_q      <= 5'd0;
            state          <= ST_ROOT_START;
          end
        end

        // -----------------------------------------------------------------
        // Root directory.
        // -----------------------------------------------------------------
        ST_ROOT_START: begin
          root_sec_q <= 32'd0;
          ent_idx_q  <= 5'd0;
          if (!fat32_q) begin
            if (root_sectors_q == 32'd0) begin
              done_q <= 1'b1;
              state  <= ST_DONE;
            end else begin
              rd_lba_q <= root_lba_c;
              state    <= ST_ROOT_REQ;
            end
          end else begin
            cur_cluster_q <= root_cluster_q;
            if (root_cluster_q < 32'd2) begin
              done_q <= 1'b1;
              state  <= ST_DONE;
            end else begin
              rd_lba_q <= data_lba_q + mul_spc(root_cluster_q, spc_q);
              state    <= ST_ROOT_REQ;
            end
          end
        end

        ST_ROOT_REQ: begin
          if (rd_ready_i) begin
            if (rd_error_i) begin
              state <= ST_ERROR;
            end else begin
              ent_idx_q <= 5'd0;
              state     <= ST_ROOT_PARSE;
            end
          end
        end

        ST_ROOT_PARSE: begin
          if (cur_first_c == 8'h00) begin
            done_q <= 1'b1;
            state  <= ST_DONE;
          end else if ((cur_first_c == 8'hE5) || (cur_attr_c == 8'h0F) ||
                       (cur_attr_c[3]) || (cur_attr_c[4])) begin
            // Deleted, LFN, volume label or directory: skip.
            if (ent_idx_q == 5'd15) state <= ST_ROOT_NEXT;
            else ent_idx_q <= ent_idx_q + 5'd1;
          end else begin
            entry_valid_q   <= 1'b1;
            entry_name_q    <= {sec_byte(rd_data_i, ent_idx_q * 32 + 10),
                                sec_byte(rd_data_i, ent_idx_q * 32 + 9),
                                sec_byte(rd_data_i, ent_idx_q * 32 + 8),
                                sec_byte(rd_data_i, ent_idx_q * 32 + 7),
                                sec_byte(rd_data_i, ent_idx_q * 32 + 6),
                                sec_byte(rd_data_i, ent_idx_q * 32 + 5),
                                sec_byte(rd_data_i, ent_idx_q * 32 + 4),
                                sec_byte(rd_data_i, ent_idx_q * 32 + 3),
                                sec_byte(rd_data_i, ent_idx_q * 32 + 2),
                                sec_byte(rd_data_i, ent_idx_q * 32 + 1),
                                sec_byte(rd_data_i, ent_idx_q * 32)};
            entry_attr_q    <= cur_attr_c;
            entry_cluster_q <= {sec_le16(rd_data_i, ent_idx_q * 32 + 20),
                                sec_le16(rd_data_i, ent_idx_q * 32 + 26)};
            entry_size_q    <= sec_le32(rd_data_i, ent_idx_q * 32 + 28);
            if (ent_idx_q == 5'd15) state <= ST_ROOT_NEXT;
            else ent_idx_q <= ent_idx_q + 5'd1;
          end
        end

        // Advance to the next root directory sector.
        ST_ROOT_NEXT: begin
          if (!fat32_q) begin
            if (root_sec_q + 32'd1 >= root_sectors_q) begin
              done_q <= 1'b1;
              state  <= ST_DONE;
            end else begin
              root_sec_q <= root_sec_q + 32'd1;
              rd_lba_q   <= root_lba_c + root_sec_q + 32'd1;
              state      <= ST_ROOT_REQ;
            end
          end else begin
            if (root_sec_q + 32'd1 < {24'd0, spc_q}) begin
              root_sec_q <= root_sec_q + 32'd1;
              rd_lba_q   <= data_lba_q + mul_spc(cur_cluster_q, spc_q) +
                            root_sec_q + 32'd1;
              state      <= ST_ROOT_REQ;
            end else begin
              // Read this cluster's FAT entry to find the next root cluster.
              fat_sec_q <= fat_lba_q + ((cur_cluster_q * 4) >> 9);
              fat_off_q <= (cur_cluster_q * 4) & 32'h1FF;
              rd_lba_q  <= fat_lba_q + ((cur_cluster_q * 4) >> 9);
              state     <= ST_FAT_REQ;
            end
          end
        end

        ST_FAT_REQ: begin
          if (rd_ready_i) begin
            if (rd_error_i) begin
              state <= ST_ERROR;
            end else begin
              state <= ST_FAT_CHK;
            end
          end
        end

        ST_FAT_CHK: begin
          if ((next_cluster_c < 32'd2) ||
              (next_cluster_c >= 32'h0FFFFFF8)) begin
            done_q <= 1'b1;
            state  <= ST_DONE;
          end else begin
            cur_cluster_q <= next_cluster_c;
            root_sec_q    <= 32'd0;
            rd_lba_q      <= data_lba_q + mul_spc(next_cluster_c, spc_q);
            state         <= ST_ROOT_REQ;
          end
        end

        ST_DONE: begin
          done_q <= 1'b1;
          if (start_i) begin
            done_q <= 1'b0;
            rd_lba_q <= 32'd0;
            state    <= ST_MBR_REQ;
          end
        end

        ST_ERROR: begin
          error_q <= 1'b1;
          if (start_i) begin
            error_q <= 1'b0;
            rd_lba_q <= 32'd0;
            state    <= ST_MBR_REQ;
          end
        end

        default: state <= ST_IDLE;
      endcase
    end
  end
endmodule

`endif  // BESM6_FAT_DIR_READER_SV
