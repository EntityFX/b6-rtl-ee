// besm6_fat_dir_reader -- read-only FAT16/FAT32 root-directory enumerator.
//
// The block owns no SD pins and no filesystem cache.  It consumes a
// single-outstanding 512-byte sector-read client and emits one pulse per
// visible 8.3 file entry.
//
// The sector is not delivered as a 4096-bit beat: bytes stream into an
// internal 512x8 BSRAM (besm6_sd_sector_buf) and the parser reads the fields it
// needs one byte at a time through a registered byte port.  This keeps the
// loader path free of 4096-bit registers and 512-way byte multiplexers.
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

  // SD sector-stream client.  Hold rd_req_o/rd_lba_o until rd_done_o.
  // Connect these to besm6_sd_spi_stream through the board-level mux.
  output logic         rd_req_o,
  output logic [31:0]  rd_lba_o,
  input  logic         rd_start_i,
  input  logic         rd_byte_valid_i,
  input  logic [7:0]   rd_byte_i,
  output logic         rd_byte_ready_o,
  input  logic         rd_done_i,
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
  // Sector buffer and byte port.
  // ---------------------------------------------------------------------
  logic        sec_req;
  logic [31:0] sec_lba;
  logic [8:0]  byte_addr;
  logic [7:0]  byte_data;

  besm6_sd_sector_buf u_buf (
    .clk(clk),
    .rst(rst),
    .rd_req_i(sec_req),
    .rd_sector_i(sec_lba),
    .rd_start_i(rd_start_i),
    .rd_byte_valid_i(rd_byte_valid_i),
    .rd_byte_i(rd_byte_i),
    .rd_byte_ready_o(rd_byte_ready_o),
    .rd_done_i(rd_done_i),
    .rd_error_i(rd_error_i),
    .core_rd_req_o(rd_req_o),
    .core_rd_sector_o(rd_lba_o),
    .byte_addr_i(byte_addr),
    .byte_data_o(byte_data)
  );

  // ---------------------------------------------------------------------
  // Field loader: fixed-offset bytes of the MBR/BPB sector.
  //
  // A byte read costs two cycles (address, then registered data).  The list
  // holds exactly the fields the MBR/BPB checks need, at their sector offsets.
  // ---------------------------------------------------------------------
  localparam int FLD_N = 26;

  logic [7:0]  fld_q [0:FLD_N-1];
  logic [4:0]  ld_idx_q;

  function automatic logic [9:0] fld_addr(input logic [4:0] idx);
    case (idx)
      5'd0:  fld_addr = 10'd510;  // signature byte 1
      5'd1:  fld_addr = 10'd511;  // signature byte 2
      5'd2:  fld_addr = 10'd450;  // MBR partition type
      5'd3:  fld_addr = 10'd454;  // partition LBA byte 0
      5'd4:  fld_addr = 10'd455;
      5'd5:  fld_addr = 10'd456;
      5'd6:  fld_addr = 10'd457;
      5'd7:  fld_addr = 10'd11;   // BPB bytes/sector, low
      5'd8:  fld_addr = 10'd12;   // BPB bytes/sector, high
      5'd9:  fld_addr = 10'd0;    // jump/OEM byte (superfloppy probe)
      5'd10: fld_addr = 10'd13;   // sectors per cluster
      5'd11: fld_addr = 10'd16;   // number of FATs
      5'd12: fld_addr = 10'd17;   // root entries, low
      5'd13: fld_addr = 10'd18;   // root entries, high
      5'd14: fld_addr = 10'd14;   // reserved sectors, low
      5'd15: fld_addr = 10'd15;   // reserved sectors, high
      5'd16: fld_addr = 10'd22;   // FAT16 size, low
      5'd17: fld_addr = 10'd23;   // FAT16 size, high
      5'd18: fld_addr = 10'd36;   // FAT32 size byte 0
      5'd19: fld_addr = 10'd37;
      5'd20: fld_addr = 10'd38;
      5'd21: fld_addr = 10'd39;
      5'd22: fld_addr = 10'd44;   // FAT32 root cluster byte 0
      5'd23: fld_addr = 10'd45;
      5'd24: fld_addr = 10'd46;
      5'd25: fld_addr = 10'd47;
      default: fld_addr = 10'd0;
    endcase
  endfunction

  // Root directory entry window: 32 bytes read per entry.
  logic [7:0] ent_q [0:31];

  // FAT entry: up to four bytes at the (unaligned) FAT offset.
  logic [7:0] fat_q [0:3];

  // ---------------------------------------------------------------------
  // FSM.
  // ---------------------------------------------------------------------
  localparam logic [4:0] ST_IDLE       = 5'd0;
  localparam logic [4:0] ST_MBR_REQ    = 5'd1;
  localparam logic [4:0] ST_MBR_LD     = 5'd2;
  localparam logic [4:0] ST_MBR_LD2    = 5'd3;
  localparam logic [4:0] ST_MBR_CHK    = 5'd4;
  localparam logic [4:0] ST_BOOT_REQ   = 5'd5;
  localparam logic [4:0] ST_BOOT_LD    = 5'd6;
  localparam logic [4:0] ST_BOOT_LD2   = 5'd7;
  localparam logic [4:0] ST_BOOT_CHK   = 5'd8;
  localparam logic [4:0] ST_ROOT_START = 5'd9;
  localparam logic [4:0] ST_ROOT_REQ   = 5'd10;
  localparam logic [4:0] ST_ROOT_LD    = 5'd11;
  localparam logic [4:0] ST_ROOT_LD2   = 5'd12;
  localparam logic [4:0] ST_ROOT_PARSE = 5'd13;
  localparam logic [4:0] ST_ROOT_NEXT  = 5'd14;
  localparam logic [4:0] ST_FAT_REQ    = 5'd15;
  localparam logic [4:0] ST_FAT_LD     = 5'd16;
  localparam logic [4:0] ST_FAT_LD2    = 5'd17;
  localparam logic [4:0] ST_FAT_CHK    = 5'd18;
  localparam logic [4:0] ST_DONE       = 5'd19;
  localparam logic [4:0] ST_ERROR      = 5'd20;

  logic [4:0]  state;
  logic        done_q;
  logic        error_q;
  logic        entry_valid_q;

  logic [31:0] part_lba_q;
  logic [31:0] fat_lba_q;
  logic [31:0] data_lba_q;
  logic [31:0] root_sectors_q;
  logic [31:0] root_cluster_q;
  logic [31:0] cur_cluster_q;
  logic [31:0] root_sec_q;
  logic [8:0]  fat_off_q;
  logic [31:0] rd_lba_q;
  logic [7:0]  spc_q;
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

  // Sector request and byte address are combinational in the states that use
  // them; the buffer latches one request per arming.
  always_comb begin
    sec_req   = 1'b0;
    sec_lba   = rd_lba_q;
    byte_addr = 9'd0;
    case (state)
      ST_MBR_REQ, ST_BOOT_REQ, ST_ROOT_REQ, ST_FAT_REQ: sec_req = 1'b1;
      ST_MBR_LD, ST_BOOT_LD: byte_addr = fld_addr(ld_idx_q);
      ST_ROOT_LD:           byte_addr = {ent_idx_q[3:0], 5'd0} + {4'd0, ld_idx_q};
      ST_FAT_LD:            byte_addr = fat_off_q + {7'd0, ld_idx_q[1:0]};
      default: ;
    endcase
  end

  logic [31:0] root_lba_c;
  logic        mbr_ok;
  logic        bpb_ok;
  logic        superfloppy;
  logic [31:0] next_cluster_c;
  logic [7:0]  cur_first_c;
  logic [7:0]  cur_attr_c;
  logic [15:0] bps_c;
  logic [15:0] root_entries_c;
  logic [15:0] reserved_c;
  logic [15:0] fatsz16_c;
  logic [31:0] fatsz32_c;
  logic [31:0] fat_size_c;
  logic [31:0] fat_bytes_c;
  logic [31:0] root_secs_c;
  logic [31:0] data_lba_c;
  logic [4:0]  ld_last_c;

  assign bps_c          = {fld_q[8], fld_q[7]};
  assign root_entries_c = {fld_q[13], fld_q[12]};
  assign reserved_c     = {fld_q[15], fld_q[14]};
  assign fatsz16_c      = {fld_q[17], fld_q[16]};
  assign fatsz32_c      = {fld_q[21], fld_q[20], fld_q[19], fld_q[18]};
  assign fat_size_c     = (fatsz16_c != 16'd0) ? {16'd0, fatsz16_c}
                                               : fatsz32_c;
  // num_fats (BPB byte 16) is stable after the boot-sector parse.  One shared
  // num_fats*fat_size network feeds both the data and root LBAs, instead of a
  // second wide multiply in data_lba_c.
  assign fat_bytes_c    = mul_u8_u32(fld_q[11], fat_size_c);
  assign root_secs_c    = (({16'd0, root_entries_c} * 32) + 511) >> 9;
  assign data_lba_c     = part_lba_q + {16'd0, reserved_c} + fat_bytes_c +
                          root_secs_c;
  // num_fats is an 8-bit BPB field, normally 1 or 2.  The generic 32x8
  // multiplier mapped to a very wide mux/ALU cone in the Gowin flow; a
  // shift-add over the eight bits is smaller and is evaluated only during
  // the one-time BPB parse (root_lba_c feeds the root-directory address).
  function automatic logic [31:0] mul_u8_u32(
    input logic [7:0] a, input logic [31:0] b);
    automatic logic [31:0] acc;
    begin
      acc = 32'd0;
      for (int i = 0; i < 8; i = i + 1)
        if (a[i])
          acc = acc + (b << i);
      mul_u8_u32 = acc;
    end
  endfunction

  assign root_lba_c     = fat_lba_q + fat_bytes_c;

  assign mbr_ok = (fld_q[2] == 8'h04) || (fld_q[2] == 8'h06) ||
                  (fld_q[2] == 8'h0E) || (fld_q[2] == 8'h0B) ||
                  (fld_q[2] == 8'h0C);
  assign superfloppy = (bps_c == 16'd512) &&
                       ((fld_q[9] == 8'hEB) || (fld_q[9] == 8'hE9));
  assign bpb_ok = (bps_c == 16'd512) && (fld_q[10] != 8'd0) &&
                  ((fld_q[10] & (fld_q[10] - 8'd1)) == 8'd0) &&
                  (fld_q[11] != 8'd0);

  assign next_cluster_c = fat32_q
      ? {fat_q[3], fat_q[2], fat_q[1], fat_q[0]}
      : {16'd0, fat_q[1], fat_q[0]};

  assign cur_first_c = ent_q[0];
  assign cur_attr_c  = ent_q[11];

  assign ld_last_c = (state == ST_ROOT_LD2) ? 5'd31 :
                     (state == ST_FAT_LD2)  ? ((fat32_q ? 5'd3 : 5'd1)) :
                                              (FLD_N[4:0] - 5'd1);

  // Volume/path arithmetic uses the same expressions as the 4096-bit version.
  // bpb_ok enforces a non-zero power-of-two cluster size, so the cluster * spc
  // product is a variable shift, not a 32x8 multiplier.  This function is
  // inlined at three call sites, so it removes three multipliers.
  function automatic logic [2:0] spc_shift(input logic [7:0] spc);
    case (spc)
      8'd1:   spc_shift = 3'd0;
      8'd2:   spc_shift = 3'd1;
      8'd4:   spc_shift = 3'd2;
      8'd8:   spc_shift = 3'd3;
      8'd16:  spc_shift = 3'd4;
      8'd32:  spc_shift = 3'd5;
      8'd64:  spc_shift = 3'd6;
      8'd128: spc_shift = 3'd7;
      default: spc_shift = 3'd0;
    endcase
  endfunction

  function automatic logic [31:0] mul_spc(
    input logic [31:0] cluster, input logic [7:0] spc);
    mul_spc = (cluster - 32'd2) << spc_shift(spc);
  endfunction

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state           <= ST_IDLE;
      done_q          <= 1'b0;
      error_q         <= 1'b0;
      entry_valid_q   <= 1'b0;
      part_lba_q      <= 32'd0;
      fat_lba_q       <= 32'd0;
      data_lba_q      <= 32'd0;
      root_sectors_q  <= 32'd0;
      root_cluster_q  <= 32'd0;
      cur_cluster_q   <= 32'd0;
      root_sec_q      <= 32'd0;
      fat_off_q       <= 9'd0;
      rd_lba_q        <= 32'd0;
      spc_q           <= 8'd0;
      root_entries_q  <= 16'd0;
      fat32_q         <= 1'b0;
      ent_idx_q       <= 5'd0;
      ld_idx_q        <= 5'd0;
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
          if (rd_done_i) begin
            if (rd_error_i) begin
              state <= ST_ERROR;
            end else begin
              ld_idx_q <= 5'd0;
              state    <= ST_MBR_LD;
            end
          end
        end

        ST_MBR_LD: begin
          state <= ST_MBR_LD2;
        end

        ST_MBR_LD2: begin
          fld_q[ld_idx_q] <= byte_data;
          if (ld_idx_q == FLD_N[4:0] - 5'd1) begin
            ld_idx_q <= 5'd0;
            state    <= ST_MBR_CHK;
          end else begin
            ld_idx_q <= ld_idx_q + 5'd1;
            state    <= ST_MBR_LD;
          end
        end

        ST_MBR_CHK: begin
          if ((fld_q[0] == 8'h55) && (fld_q[1] == 8'hAA)) begin
            if (mbr_ok &&
                ({fld_q[6], fld_q[5], fld_q[4], fld_q[3]} != 32'd0)) begin
              part_lba_q <= {fld_q[6], fld_q[5], fld_q[4], fld_q[3]};
              rd_lba_q   <= {fld_q[6], fld_q[5], fld_q[4], fld_q[3]};
              state      <= ST_BOOT_REQ;
            end else if (superfloppy) begin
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
          if (rd_done_i) begin
            if (rd_error_i) begin
              state <= ST_ERROR;
            end else begin
              ld_idx_q <= 5'd0;
              state    <= ST_BOOT_LD;
            end
          end
        end

        ST_BOOT_LD: begin
          state <= ST_BOOT_LD2;
        end

        ST_BOOT_LD2: begin
          fld_q[ld_idx_q] <= byte_data;
          if (ld_idx_q == FLD_N[4:0] - 5'd1) begin
            ld_idx_q <= 5'd0;
            state    <= ST_BOOT_CHK;
          end else begin
            ld_idx_q <= ld_idx_q + 5'd1;
            state    <= ST_BOOT_LD;
          end
        end

        ST_BOOT_CHK: begin
          if (!bpb_ok) begin
            state <= ST_ERROR;
          end else begin
            spc_q          <= fld_q[10];
            root_entries_q <= root_entries_c;
            fat_lba_q      <= part_lba_q + {16'd0, reserved_c};
            data_lba_q     <= data_lba_c;
            if (fatsz16_c != 16'd0) begin
              fat32_q     <= 1'b0;
              root_cluster_q <= 32'd0;
            end else begin
              fat32_q     <= 1'b1;
              root_cluster_q <= {fld_q[25], fld_q[24], fld_q[23], fld_q[22]};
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
          if (rd_done_i) begin
            if (rd_error_i) begin
              state <= ST_ERROR;
            end else begin
              ent_idx_q <= 5'd0;
              ld_idx_q  <= 5'd0;
              state     <= ST_ROOT_LD;
            end
          end
        end

        ST_ROOT_LD: begin
          state <= ST_ROOT_LD2;
        end

        ST_ROOT_LD2: begin
          ent_q[ld_idx_q] <= byte_data;
          if (ld_idx_q == 5'd31) begin
            ld_idx_q <= 5'd0;
            state    <= ST_ROOT_PARSE;
          end else begin
            ld_idx_q <= ld_idx_q + 5'd1;
            state    <= ST_ROOT_LD;
          end
        end

        ST_ROOT_PARSE: begin
          if (cur_first_c == 8'h00) begin
            done_q <= 1'b1;
            state  <= ST_DONE;
          end else if ((cur_first_c == 8'hE5) || (cur_attr_c == 8'h0F) ||
                       (cur_attr_c[3]) || (cur_attr_c[4])) begin
            // Deleted, LFN, volume label or directory: skip.
            if (ent_idx_q == 5'd15) begin
              state <= ST_ROOT_NEXT;
            end else begin
              ent_idx_q <= ent_idx_q + 5'd1;
              ld_idx_q  <= 5'd0;
              state     <= ST_ROOT_LD;
            end
          end else begin
            entry_valid_q   <= 1'b1;
            entry_name_q    <= {ent_q[10], ent_q[9], ent_q[8], ent_q[7],
                                ent_q[6], ent_q[5], ent_q[4], ent_q[3],
                                ent_q[2], ent_q[1], ent_q[0]};
            entry_attr_q    <= cur_attr_c;
            entry_cluster_q <= {ent_q[21], ent_q[20],
                                ent_q[27], ent_q[26]};
            entry_size_q    <= {ent_q[31], ent_q[30], ent_q[29], ent_q[28]};
            if (ent_idx_q == 5'd15) begin
              state <= ST_ROOT_NEXT;
            end else begin
              ent_idx_q <= ent_idx_q + 5'd1;
              ld_idx_q  <= 5'd0;
              state     <= ST_ROOT_LD;
            end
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
              // FAT32 entries are 4 bytes at cluster*4; the LBA is the byte
              // offset >> 9 and the in-sector offset is its low 9 bits.
              fat_off_q <= {cur_cluster_q[6:0], 2'b00};
              rd_lba_q  <= fat_lba_q + (cur_cluster_q >> 7);
              state     <= ST_FAT_REQ;
            end
          end
        end

        ST_FAT_REQ: begin
          if (rd_done_i) begin
            if (rd_error_i) begin
              state <= ST_ERROR;
            end else begin
              ld_idx_q <= 5'd0;
              state    <= ST_FAT_LD;
            end
          end
        end

        ST_FAT_LD: begin
          state <= ST_FAT_LD2;
        end

        ST_FAT_LD2: begin
          fat_q[ld_idx_q[1:0]] <= byte_data;
          if (ld_idx_q == ld_last_c) begin
            ld_idx_q <= 5'd0;
            state    <= ST_FAT_CHK;
          end else begin
            ld_idx_q <= ld_idx_q + 5'd1;
            state    <= ST_FAT_LD;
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
            done_q   <= 1'b0;
            rd_lba_q <= 32'd0;
            state    <= ST_MBR_REQ;
          end
        end

        ST_ERROR: begin
          error_q <= 1'b1;
          if (start_i) begin
            error_q  <= 1'b0;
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
