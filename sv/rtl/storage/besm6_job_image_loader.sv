// besm6_job_image_loader -- copy a pre-encoded job-drum file into media words.
//
// The input is a stream of 512-byte sectors (for example the output of
// besm6_fat_file_stream for a ``*.JOB`` file).  The bytes are assembled into
// little-endian 48-bit words and written through the besm6_media external image
// port at dest_word_base_i.  This is the last stage of the FAT/menu loader:
//
//   FAT directory -> selected *.JOB -> this block -> media drum 1 (word 32768)
//
// A sector is not delivered as a 4096-bit beat.  The producer stages it in a
// 512x8 BSRAM and this block reads the bytes it needs through a 9-bit address /
// 8-bit data window (one registered read per byte).  That removes the 512:1
// byte multiplexer that used to sit behind the 4096-bit beat port.
//
// The block writes exactly word_count_i words.  If the sector stream ends in the
// middle of a word, the missing high bytes are zero-filled and the partial word
// is written; if it ends before word_count_i completes, error_o is raised.  If
// word_count_i completes before the end of the current sector, the block drains
// the rest of that sector so the producer can retire its beat, then asserts
// done_o.  Any media write error is also sticky in error_o.
`ifndef BESM6_JOB_IMAGE_LOADER_SV
`define BESM6_JOB_IMAGE_LOADER_SV

module besm6_job_image_loader (
  input  logic         clk,
  input  logic         rst,
  input  logic         start_i,
  input  logic [20:0]  dest_word_base_i,
  input  logic [31:0]  word_count_i,
  output logic         busy_o,
  output logic         done_o,
  output logic         error_o,

  // Sector beat input: the producer stages one sector and holds beat_valid_i
  // until beat_ready_o.  Bytes are read through the address/data window.
  input  logic         beat_valid_i,
  input  logic         beat_last_i,
  output logic         beat_ready_o,
  output logic [8:0]   beat_byte_addr_o,
  input  logic [7:0]   beat_byte_data_i,

  // Media image write port (single outstanding request).
  output logic         wr_req_o,
  output logic [20:0]  wr_addr_o,
  output logic [47:0]  wr_wdata_o,
  input  logic         wr_ready_i,
  input  logic         wr_error_i
);
  localparam logic [2:0] ST_IDLE  = 3'd0;
  localparam logic [2:0] ST_RD    = 3'd1;
  localparam logic [2:0] ST_FETCH = 3'd2;
  localparam logic [2:0] ST_WRITE = 3'd3;
  localparam logic [2:0] ST_DONE  = 3'd4;
  localparam logic [2:0] ST_ERROR = 3'd5;

  logic [2:0]  state;
  logic        done_q;
  logic        error_q;
  logic [20:0] base_q;
  logic [31:0] words_q;
  logic [31:0] word_idx_q;
  logic [8:0]  beat_pos_q;
  logic [2:0]  acc_count_q;
  logic [47:0] acc_q;
  logic [47:0] wdata_q;
  logic        end_seen_q;
  // Sector boundary.  The master 4096-bit loader needed an explicit
  // beat_gap_q because its beat_ready is registered while the old beat_valid
  // is still high for one more cycle.  This byte-window loader has the same
  // guard structurally: after byte 511 it sets beat_end_q and goes to ST_RD,
  // which refuses to consume until the producer has dropped beat_valid.
  logic        beat_end_q;
  logic        beat_ready_q;

  assign busy_o = (state != ST_IDLE) && (state != ST_DONE) &&
                  (state != ST_ERROR);
  assign done_o  = done_q;
  assign error_o = error_q;
  assign wr_req_o   = (state == ST_WRITE);
  assign wr_addr_o  = base_q + word_idx_q[20:0];
  assign wr_wdata_o = wdata_q;
  assign beat_ready_o = beat_ready_q;
  assign beat_byte_addr_o = beat_pos_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state        <= ST_IDLE;
      done_q       <= 1'b0;
      error_q      <= 1'b0;
      base_q       <= 21'd0;
      words_q      <= 32'd0;
      word_idx_q   <= 32'd0;
      beat_pos_q   <= 9'd0;
      acc_count_q  <= 3'd0;
      acc_q        <= 48'd0;
      wdata_q      <= 48'd0;
      end_seen_q   <= 1'b0;
      beat_end_q   <= 1'b0;
      beat_ready_q <= 1'b0;
    end else begin
      beat_ready_q <= 1'b0;
      case (state)
        ST_IDLE: begin
          done_q       <= 1'b0;
          error_q      <= 1'b0;
          if (start_i) begin
            base_q      <= dest_word_base_i;
            words_q     <= word_count_i;
            word_idx_q  <= 32'd0;
            beat_pos_q  <= 9'd0;
            acc_count_q <= 3'd0;
            acc_q       <= 48'd0;
            end_seen_q  <= 1'b0;
            beat_end_q  <= 1'b0;
            if (word_count_i == 32'd0) begin
              done_q <= 1'b1;
              state  <= ST_DONE;
            end else begin
              state <= ST_RD;
            end
          end
        end

        // Address the next byte; the buffer registers it for the next cycle.
        // beat_end_q separates two consecutive sectors: after byte 511 the
        // producer drops beat_valid and later stages the next sector.
        ST_RD: begin
          if (!beat_valid_i)
            beat_end_q <= 1'b0;
          else if (!beat_end_q)
            state <= ST_FETCH;
        end

        ST_FETCH: begin
          if (beat_valid_i && !end_seen_q) begin
            // Consume one byte.  Bytes arrive little-endian, so each new byte
            // is shifted in at the top while the accumulator shifts right:
            // after six bytes acc_q is exactly the 48-bit media word, with
            // byte 0 in [7:0].  Fixed shifts, no lane-indexed shifter.
            if (acc_count_q == 3'd5) begin
              wdata_q     <= {beat_byte_data_i, acc_q[47:8]};
              acc_q       <= 48'd0;
              acc_count_q <= 3'd0;
              state       <= ST_WRITE;
            end else begin
              acc_q       <= {beat_byte_data_i, acc_q[47:8]};
              acc_count_q <= acc_count_q + 3'd1;
              state       <= ST_RD;
            end

            if (beat_pos_q == 9'd511) begin
              beat_pos_q   <= 9'd0;
              beat_ready_q <= 1'b1;
              beat_end_q   <= 1'b1;
              if (beat_last_i) end_seen_q <= 1'b1;
            end else begin
              beat_pos_q <= beat_pos_q + 9'd1;
            end
          end else if (end_seen_q) begin
            // End of the source.  A partial trailing word is padded.
            if (acc_count_q != 3'd0) begin
              wdata_q <= acc_q;
              acc_q   <= 48'd0;
              acc_count_q <= 3'd0;
              state   <= ST_WRITE;
            end else if (word_idx_q < words_q) begin
              error_q <= 1'b1;
              state   <= ST_ERROR;
            end else begin
              done_q <= 1'b1;
              state  <= ST_DONE;
            end
          end
        end

        ST_WRITE: begin
          if (wr_ready_i) begin
            if (wr_error_i) begin
              error_q <= 1'b1;
              state   <= ST_ERROR;
            end else begin
              word_idx_q <= word_idx_q + 32'd1;
              if (word_idx_q + 32'd1 >= words_q) begin
                // All requested words are written.  If the current sector was
                // not fully consumed, retire its beat now; the board wrapper
                // also ORs done_o into beat_ready so later beats are accepted.
                if (!beat_end_q)
                  beat_ready_q <= 1'b1;
                done_q <= 1'b1;
                state  <= ST_DONE;
              end else if (end_seen_q && (acc_count_q == 3'd0) &&
                           (word_idx_q + 32'd1 < words_q) &&
                           (beat_pos_q == 9'd0)) begin
                // The padded partial word was the last available data.
                error_q <= 1'b1;
                state   <= ST_ERROR;
              end else begin
                state <= ST_RD;
              end
            end
          end
        end

        // word_count reached mid-sector: the beat is retired above (or by the
        // wrapper's done_o OR); nothing else to drain.

        ST_DONE: begin
          done_q       <= 1'b1;
          beat_ready_q <= 1'b0;
          if (start_i) begin
            done_q      <= 1'b0;
            base_q      <= dest_word_base_i;
            words_q     <= word_count_i;
            word_idx_q  <= 32'd0;
            beat_pos_q  <= 9'd0;
            acc_count_q <= 3'd0;
            acc_q       <= 48'd0;
            end_seen_q  <= 1'b0;
            beat_end_q  <= 1'b0;
            state       <= (word_count_i == 32'd0) ? ST_DONE : ST_RD;
          end
        end

        ST_ERROR: begin
          error_q      <= 1'b1;
          beat_ready_q <= 1'b0;
          if (start_i) begin
            error_q     <= 1'b0;
            done_q      <= 1'b0;
            base_q      <= dest_word_base_i;
            words_q     <= word_count_i;
            word_idx_q  <= 32'd0;
            beat_pos_q  <= 9'd0;
            acc_count_q <= 3'd0;
            acc_q       <= 48'd0;
            end_seen_q  <= 1'b0;
            beat_end_q  <= 1'b0;
            state       <= ST_RD;
          end
        end

        default: state <= ST_IDLE;
      endcase
    end
  end
endmodule

`endif  // BESM6_JOB_IMAGE_LOADER_SV
