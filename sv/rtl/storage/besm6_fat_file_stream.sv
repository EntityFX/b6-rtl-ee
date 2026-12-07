// besm6_fat_file_stream -- read-only FAT16/FAT32 file sector streamer.
//
// Given the first cluster and byte size from besm6_fat_dir_reader, this block
// follows the FAT cluster chain and emits whole 512-byte sectors on a
// valid/ready beat interface.  It is deliberately independent of the SD pin
// layer: the caller connects rd_* to the streaming SD engine and consumes
// beat_*.
//
// The sector is staged in an internal 512x8 BSRAM (besm6_sd_sector_buf); the
// FAT entry is read through a byte port and the data sector is handed to the
// consumer as a byte-addressed buffer window (beat_byte_addr_i ->
// beat_byte_data_o) instead of a 4096-bit beat register.
//
// The final sector is still a full 512-byte beat; beat_last_o marks it and the
// consumer uses the file size to ignore the tail padding.  Short/zero-length
// files finish immediately.  A cluster value below 2, an out-of-range value, or
// an SD/FAT read error raises error_o.
`ifndef BESM6_FAT_FILE_STREAM_SV
`define BESM6_FAT_FILE_STREAM_SV

module besm6_fat_file_stream (
  input  logic         clk,
  input  logic         rst,
  input  logic         start_i,
  input  logic [31:0]  first_cluster_i,
  input  logic [31:0]  size_bytes_i,
  input  logic [31:0]  fat_lba_i,
  input  logic [31:0]  data_lba_i,
  input  logic [7:0]   sectors_per_cluster_i,
  input  logic         fat32_i,
  output logic         busy_o,
  output logic         done_o,
  output logic         error_o,

  // SD sector-stream client.  Hold rd_req_o/rd_lba_o until rd_done_o.
  output logic         rd_req_o,
  output logic [31:0]  rd_lba_o,
  input  logic         rd_start_i,
  input  logic         rd_byte_valid_i,
  input  logic [7:0]   rd_byte_i,
  output logic         rd_byte_ready_o,
  input  logic         rd_done_i,
  input  logic         rd_error_i,

  // Data-sector beat.  beat_valid_o says the sector is staged; the consumer
  // reads bytes through beat_byte_addr_i/beat_byte_data_o and pulses
  // beat_ready_i when the whole sector has been consumed.
  output logic         beat_valid_o,
  output logic         beat_last_o,
  input  logic         beat_ready_i,
  input  logic [8:0]   beat_byte_addr_i,
  output logic [7:0]   beat_byte_data_o
);
  localparam logic [3:0] ST_IDLE      = 4'd0;
  localparam logic [3:0] ST_SEC_REQ   = 4'd1;
  localparam logic [3:0] ST_SEC_WAIT  = 4'd2;
  localparam logic [3:0] ST_FAT_REQ   = 4'd3;
  localparam logic [3:0] ST_FAT_LD    = 4'd4;
  localparam logic [3:0] ST_FAT_LD2   = 4'd5;
  localparam logic [3:0] ST_FAT_CHK   = 4'd6;
  localparam logic [3:0] ST_DONE      = 4'd7;
  localparam logic [3:0] ST_ERROR     = 4'd8;

  logic [3:0]  state;
  logic        done_q;
  logic        error_q;
  logic [31:0] cur_cluster_q;
  logic [31:0] remaining_q;
  logic [7:0]  spc_q;
  logic [7:0]  sec_in_cluster_q;
  logic [31:0] fat_lba_q;
  logic [31:0] data_lba_q;
  logic        fat32_q;
  logic [8:0]  fat_off_q;
  logic [31:0] rd_lba_q;
  logic [31:0] next_cluster_c;
  logic [31:0] start_lba_c;

  // Held beat.
  logic        beat_valid_q;
  logic        beat_last_q;

  // FAT-entry byte loader.
  logic [2:0]  ld_idx_q;
  logic [7:0]  fat_q [0:3];
  logic [8:0]  fat_byte_addr;

  // Sector buffer.
  logic [8:0]  buf_byte_addr;
  logic [7:0]  buf_byte_data;
  logic        sec_req;
  logic [31:0] sec_lba;

  assign sec_req = (state == ST_SEC_REQ) || (state == ST_FAT_REQ);
  assign sec_lba = rd_lba_q;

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
    .byte_addr_i(buf_byte_addr),
    .byte_data_o(buf_byte_data)
  );

  assign busy_o = (state != ST_IDLE) && (state != ST_DONE) &&
                  (state != ST_ERROR);
  assign done_o = done_q;
  assign error_o = error_q;
  assign beat_valid_o = beat_valid_q;
  assign beat_last_o  = beat_last_q;

  // The buffer byte port is shared: FAT-entry reads while parsing, otherwise
  // the consumer's data-sector window.
  assign fat_byte_addr = fat_off_q + {6'd0, ld_idx_q};
  assign buf_byte_addr = (state == ST_FAT_LD) ? fat_byte_addr
                                              : beat_byte_addr_i;
  assign beat_byte_data_o = buf_byte_data;

  // Sectors per cluster is validated as a non-zero power of two by the FAT
  // directory reader (bpb_ok), so cluster * spc is a variable shift rather
  // than a 32x8 multiplier.  The previous `*` was inlined at every call site,
  // i.e. four 32x8 multipliers in this block alone.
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

  function automatic logic [31:0] cluster_lba(
    input logic [31:0] cluster, input logic [7:0] spc,
    input logic [31:0] base, input logic [7:0] sec);
    cluster_lba = base + ((cluster - 32'd2) << spc_shift(spc)) +
                  {24'd0, sec};
  endfunction

  // Start-cluster LBA: one shared network for the begin and restart paths.
  assign start_lba_c = cluster_lba(first_cluster_i, sectors_per_cluster_i,
                                   data_lba_i, 8'd0);

  assign next_cluster_c = fat32_q
      ? {fat_q[3], fat_q[2], fat_q[1], fat_q[0]}
      : {16'd0, fat_q[1], fat_q[0]};

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state            <= ST_IDLE;
      done_q           <= 1'b0;
      error_q          <= 1'b0;
      cur_cluster_q    <= 32'd0;
      remaining_q      <= 32'd0;
      spc_q            <= 8'd0;
      sec_in_cluster_q <= 8'd0;
      fat_lba_q        <= 32'd0;
      data_lba_q       <= 32'd0;
      fat32_q          <= 1'b0;
      fat_off_q        <= 9'd0;
      rd_lba_q         <= 32'd0;
      beat_valid_q     <= 1'b0;
      beat_last_q      <= 1'b0;
      ld_idx_q         <= 3'd0;
    end else begin
      case (state)
        ST_IDLE: begin
          done_q  <= 1'b0;
          error_q <= 1'b0;
          if (start_i) begin
            cur_cluster_q    <= first_cluster_i;
            remaining_q      <= size_bytes_i;
            spc_q            <= sectors_per_cluster_i;
            sec_in_cluster_q <= 8'd0;
            fat_lba_q        <= fat_lba_i;
            data_lba_q       <= data_lba_i;
            fat32_q          <= fat32_i;
            if (size_bytes_i == 32'd0) begin
              done_q <= 1'b1;
              state  <= ST_DONE;
            end else if (first_cluster_i < 32'd2) begin
              error_q <= 1'b1;
              state   <= ST_ERROR;
            end else begin
              rd_lba_q <= start_lba_c;
              state    <= ST_SEC_REQ;
            end
          end
        end

        // Request one data sector; the buffer fills it in the background.
        ST_SEC_REQ: begin
          if (rd_done_i) begin
            if (rd_error_i) begin
              error_q <= 1'b1;
              state   <= ST_ERROR;
            end else begin
              beat_valid_q <= 1'b1;
              beat_last_q  <= (remaining_q <= 32'd512);
              state        <= ST_SEC_WAIT;
            end
          end
        end

        // Hold the beat until the consumer accepts it, then advance.
        ST_SEC_WAIT: begin
          if (beat_ready_i) begin
            beat_valid_q <= 1'b0;
            beat_last_q  <= 1'b0;
            if (remaining_q <= 32'd512) begin
              remaining_q <= 32'd0;
              done_q      <= 1'b1;
              state       <= ST_DONE;
            end else begin
              remaining_q <= remaining_q - 32'd512;
              if (sec_in_cluster_q + 8'd1 < spc_q) begin
                sec_in_cluster_q <= sec_in_cluster_q + 8'd1;
                // Sectors inside a cluster are contiguous.
                rd_lba_q <= rd_lba_q + 32'd1;
                state    <= ST_SEC_REQ;
              end else begin
                // 2/4-byte FAT entry: LBA byte offset>>9, in-sector offset
                // is its low 9 bits.
                fat_off_q <= fat32_q ? {cur_cluster_q[6:0], 2'b00}
                                     : {cur_cluster_q[7:0], 1'b0};
                rd_lba_q  <= fat_lba_q + (fat32_q ? (cur_cluster_q >> 7)
                                                  : (cur_cluster_q >> 8));
                state     <= ST_FAT_REQ;
              end
            end
          end
        end

        // Read the 2/4-byte FAT entry through the buffer byte port.
        ST_FAT_REQ: begin
          if (rd_done_i) begin
            if (rd_error_i) begin
              error_q <= 1'b1;
              state   <= ST_ERROR;
            end else begin
              ld_idx_q <= 3'd0;
              state    <= ST_FAT_LD;
            end
          end
        end

        ST_FAT_LD: begin
          state <= ST_FAT_LD2;
        end

        ST_FAT_LD2: begin
          fat_q[ld_idx_q[1:0]] <= buf_byte_data;
          if (ld_idx_q == (fat32_q ? 3'd3 : 3'd1)) begin
            ld_idx_q <= 3'd0;
            state    <= ST_FAT_CHK;
          end else begin
            ld_idx_q <= ld_idx_q + 3'd1;
            state    <= ST_FAT_LD;
          end
        end

        ST_FAT_CHK: begin
          if ((next_cluster_c < 32'd2) ||
              (fat32_q && (next_cluster_c >= 32'h0FFFFFF8)) ||
              (!fat32_q && (next_cluster_c >= 32'h0000FFF8))) begin
            // Premature end-of-chain: the size promised more data.
            error_q <= 1'b1;
            state   <= ST_ERROR;
          end else begin
            cur_cluster_q    <= next_cluster_c;
            sec_in_cluster_q <= 8'd0;
            rd_lba_q <= cluster_lba(next_cluster_c, spc_q, data_lba_q, 8'd0);
            state    <= ST_SEC_REQ;
          end
        end

        ST_DONE: begin
          done_q <= 1'b1;
          if (start_i) begin
            done_q  <= 1'b0;
            error_q <= 1'b0;
            state   <= ST_SEC_REQ;
            cur_cluster_q    <= first_cluster_i;
            remaining_q      <= size_bytes_i;
            spc_q            <= sectors_per_cluster_i;
            sec_in_cluster_q <= 8'd0;
            fat_lba_q        <= fat_lba_i;
            data_lba_q       <= data_lba_i;
            fat32_q          <= fat32_i;
            rd_lba_q         <= start_lba_c;
          end
        end

        ST_ERROR: begin
          error_q <= 1'b1;
          if (start_i) begin
            error_q <= 1'b0;
            done_q  <= 1'b0;
            state   <= ST_IDLE;
          end
        end

        default: state <= ST_IDLE;
      endcase
    end
  end
endmodule

`endif  // BESM6_FAT_FILE_STREAM_SV
