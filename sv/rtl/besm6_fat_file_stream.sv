// besm6_fat_file_stream -- read-only FAT16/FAT32 file sector streamer.
//
// Given the first cluster and byte size from besm6_fat_dir_reader, this block
// follows the FAT cluster chain and emits whole 512-byte sectors on a
// valid/ready beat interface.  It is deliberately independent of the SD pin
// layer: the caller connects rd_* to a sector reader (for example
// besm6_sd_spi) and consumes beat_*.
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

  output logic         rd_req_o,
  output logic [31:0]  rd_lba_o,
  input  logic         rd_ready_i,
  input  logic [4095:0] rd_data_i,
  input  logic         rd_error_i,

  output logic         beat_valid_o,
  output logic [4095:0] beat_data_o,
  output logic         beat_last_o,
  input  logic         beat_ready_i
);
  localparam logic [3:0] ST_IDLE      = 4'd0;
  localparam logic [3:0] ST_SEC_REQ   = 4'd1;
  localparam logic [3:0] ST_SEC_WAIT  = 4'd2;
  localparam logic [3:0] ST_FAT_REQ   = 4'd3;
  localparam logic [3:0] ST_FAT_CHK   = 4'd4;
  localparam logic [3:0] ST_DONE      = 4'd5;
  localparam logic [3:0] ST_ERROR     = 4'd6;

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
  logic [31:0] fat_off_q;
  logic [31:0] rd_lba_q;
  logic [31:0] next_cluster_c;

  // Held beat.
  logic         beat_valid_q;
  logic [4095:0] beat_data_q;
  logic         beat_last_q;

  assign busy_o = (state != ST_IDLE) && (state != ST_DONE) &&
                  (state != ST_ERROR);
  assign done_o = done_q;
  assign error_o = error_q;
  assign beat_valid_o = beat_valid_q;
  assign beat_data_o  = beat_data_q;
  assign beat_last_o  = beat_last_q;
  assign rd_req_o = (state == ST_SEC_REQ) || (state == ST_FAT_REQ);
  assign rd_lba_o = rd_lba_q;

  function automatic logic [7:0] sec_byte(
    input logic [4095:0] s, input int idx);
    sec_byte = s[idx*8 +: 8];
  endfunction

  function automatic logic [31:0] sec_le32(
    input logic [4095:0] s, input int idx);
    sec_le32 = {sec_byte(s, idx + 3), sec_byte(s, idx + 2),
                sec_byte(s, idx + 1), sec_byte(s, idx)};
  endfunction

  function automatic logic [31:0] cluster_lba(
    input logic [31:0] cluster, input logic [7:0] spc,
    input logic [31:0] base, input logic [7:0] sec);
    cluster_lba = base + (cluster - 32'd2) * {24'd0, spc} + {24'd0, sec};
  endfunction

  assign next_cluster_c = fat32_q ? sec_le32(rd_data_i, fat_off_q)
                                  : {16'd0, sec_byte(rd_data_i, fat_off_q + 1),
                                            sec_byte(rd_data_i, fat_off_q)};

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
      fat_off_q        <= 32'd0;
      rd_lba_q         <= 32'd0;
      beat_valid_q     <= 1'b0;
      beat_data_q      <= 4096'd0;
      beat_last_q      <= 1'b0;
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
              rd_lba_q <= cluster_lba(first_cluster_i, sectors_per_cluster_i,
                                      data_lba_i, 8'd0);
              state    <= ST_SEC_REQ;
            end
          end
        end

        // Request one data sector.
        ST_SEC_REQ: begin
          if (rd_ready_i) begin
            if (rd_error_i) begin
              error_q <= 1'b1;
              state   <= ST_ERROR;
            end else begin
              beat_valid_q <= 1'b1;
              beat_data_q  <= rd_data_i;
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
                rd_lba_q <= cluster_lba(cur_cluster_q, spc_q, data_lba_q,
                                        sec_in_cluster_q + 8'd1);
                state    <= ST_SEC_REQ;
              end else begin
                fat_off_q <= fat32_q ? ((cur_cluster_q * 4) & 32'h1FF)
                                     : ((cur_cluster_q * 2) & 32'h1FF);
                rd_lba_q  <= fat_lba_q + (fat32_q ? ((cur_cluster_q * 4) >> 9)
                                                  : ((cur_cluster_q * 2) >> 9));
                state     <= ST_FAT_REQ;
              end
            end
          end
        end

        ST_FAT_REQ: begin
          if (rd_ready_i) begin
            if (rd_error_i) begin
              error_q <= 1'b1;
              state   <= ST_ERROR;
            end else begin
              state <= ST_FAT_CHK;
            end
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
            rd_lba_q <= cluster_lba(first_cluster_i, sectors_per_cluster_i,
                                    data_lba_i, 8'd0);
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
