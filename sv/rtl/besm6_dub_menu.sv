// besm6_dub_menu -- FAT entry menu for the SD dub loader.
//
// This block is the policy layer between besm6_fat_dir_reader and the file
// streamer.  It collects up to three visible ``*.JOB`` root-directory entries
// and exposes a deliberately small terminal menu:
//
//   F1 / F2 / F3   select the first / second / third package
//   Enter          load the selected package (slot 0 if none is selected)
//   R              rescan the root directory
//
// The key stream comes from besm6_uart_key (SS3 or CSI function-key forms are
// both accepted there).  Menu feedback is a short ASCII message:
//
//   ``MENUn\r\n``  n packages found        ``SEL n\r\n``  slot n selected
//   ``LOAD  \r\n`` load started            ``DONE  \r\n`` load committed
//   ``ERROR \r\n`` scan/load/card error
//
// The menu does not depend on the video core.  The file geometry (FAT/data LBA,
// sectors per cluster, FAT32 flag) is owned by besm6_fat_dir_reader and only the
// selected first cluster / byte size / word count are emitted here.
//
// The word count is computed with a 32-cycle restoring divide by six, so no
// variable-width divider is inferred.  A file that ends mid-word is rounded up;
// besm6_job_image_loader zero-pads the final partial word.

`ifndef BESM6_DUB_MENU_SV
`define BESM6_DUB_MENU_SV

module besm6_dub_menu (
  input  logic        clk,
  input  logic        rst,

  // Start a scan (one-cycle pulse from the loader sequencer).
  input  logic        start_i,

  // Directory entries and status.
  input  logic        entry_valid_i,
  input  logic [87:0] entry_name_i,
  input  logic [31:0] entry_cluster_i,
  input  logic [31:0] entry_size_i,
  input  logic        scan_done_i,
  input  logic        scan_error_i,
  output logic        scan_begin_o,      // one-cycle pulse to dir_reader

  // Terminal keys.
  input  logic [2:0]  key_special_i,
  input  logic        key_special_valid_i,
  input  logic [7:0]  key_char_i,
  input  logic        key_char_valid_i,

  // Selected package and load handshake.
  output logic        load_start_o,      // one-cycle pulse
  output logic [31:0] load_cluster_o,
  output logic [31:0] load_size_o,
  output logic [31:0] load_word_count_o,
  input  logic        load_done_i,
  input  logic        load_error_i,

  // Status.
  output logic [1:0]  job_count_o,
  output logic [1:0]  selected_o,
  output logic [2:0]  state_o,
  output logic        ready_o,           // scan finished, keys accepted
  output logic        error_o,

  // UART transmit stream (8N1 bytes accepted when tx_ready_i is high).
  output logic [7:0]  tx_data_o,
  output logic        tx_valid_o,
  input  logic        tx_ready_i
);
  localparam logic [2:0] ST_IDLE  = 3'd0;
  localparam logic [2:0] ST_SCAN  = 3'd1;
  localparam logic [2:0] ST_MENU  = 3'd2;
  localparam logic [2:0] ST_DIV   = 3'd3;
  localparam logic [2:0] ST_LOAD  = 3'd4;
  localparam logic [2:0] ST_DONE  = 3'd5;
  localparam logic [2:0] ST_ERROR = 3'd6;

  localparam logic [2:0] KEY_ENTER = 3'd1;
  localparam logic [2:0] KEY_F1    = 3'd5;
  localparam logic [2:0] KEY_F2    = 3'd6;
  localparam logic [2:0] KEY_F3    = 3'd7;

  localparam logic [2:0] MSG_MENU  = 3'd0;
  localparam logic [2:0] MSG_SEL   = 3'd1;
  localparam logic [2:0] MSG_LOAD  = 3'd2;
  localparam logic [2:0] MSG_DONE  = 3'd3;
  localparam logic [2:0] MSG_ERROR = 3'd4;

  logic [2:0]  state_q;
  logic [1:0]  job_count_q;
  logic [1:0]  selected_q;
  logic        error_q;

  logic [87:0] slot_name_q [0:2];
  logic [31:0] slot_cluster_q [0:2];
  logic [31:0] slot_size_q [0:2];

  logic [31:0] div_dividend_q;
  logic [31:0] div_quot_q;
  logic [3:0]  div_rem_q;
  logic [5:0]  div_cnt_q;
  logic [4:0]  div_shifted;
  logic [31:0] div_next;
  logic [1:0]  sel_eff;
  logic        div_msb;

  logic        msg_req;
  logic [2:0]  msg_kind_q;
  logic [7:0]  msg_arg_q;

  // A short message queue decouples the menu FSM from the transmitter.  A
  // faster host can select and load before the eight-byte MENU line has left
  // the UART; queueing avoids overwriting the in-flight line.
  localparam int MSG_FIFO_DEPTH = 4;
  logic [63:0] msg_fifo_q [0:MSG_FIFO_DEPTH-1];
  logic [1:0]  msg_wr_q;
  logic [1:0]  msg_rd_q;
  logic [2:0]  msg_count_q;
  logic [63:0] tx_shift_q;
  logic [2:0]  tx_idx_q;
  logic        tx_active_q;
  // A byte was presented to besm6_uart; wait until it actually goes busy
  // before advancing the shifter.  Without this, tx_ready is still high in the
  // cycle after tx_valid and every other byte is silently dropped.
  logic        tx_pending_q;
  logic        msg_push;
  logic        msg_pop;

  assign job_count_o = job_count_q;
  assign selected_o  = selected_q;
  assign state_o     = state_q;
  assign ready_o     = (state_q == ST_MENU) || (state_q == ST_DIV) ||
                       (state_q == ST_LOAD) || (state_q == ST_DONE);
  assign error_o     = error_q;

  // Return true for an 8.3 extension of "JOB".
  function automatic logic is_job(input logic [87:0] name);
    is_job = (name[71:64] == 8'h4A) &&   // 'J'
             (name[79:72] == 8'h4F) &&   // 'O'
             (name[87:80] == 8'h42);     // 'B'
  endfunction

  function automatic logic [63:0] encode_msg(input logic [2:0] kind,
                                             input logic [7:0] arg);
    case (kind)
      MSG_MENU:  encode_msg = {8'h0A, 8'h0D, arg, 8'h20,
                               8'h55, 8'h4E, 8'h45, 8'h4D};  // "MENU x\r\n"
      MSG_SEL:   encode_msg = {8'h0A, 8'h0D, arg, 8'h20, 8'h20,
                               8'h4C, 8'h45, 8'h53};          // "SEL  x\r\n"
      MSG_LOAD:  encode_msg = {8'h0A, 8'h0D, 8'h20, 8'h20,
                               8'h44, 8'h41, 8'h4F, 8'h4C};  // "LOAD  \r\n"
      MSG_DONE:  encode_msg = {8'h0A, 8'h0D, 8'h20, 8'h20,
                               8'h45, 8'h4E, 8'h4F, 8'h44};  // "DONE  \r\n"
      default:   encode_msg = {8'h0A, 8'h0D, 8'h20, 8'h52,
                               8'h4F, 8'h52, 8'h52, 8'h45};  // "ERROR \r\n"
    endcase
  endfunction

  // Keep the single-bit select out of the always_* process (Icarus 12 does not
  // support constant single-bit selects there).
  assign div_msb = div_dividend_q[31];

  always_comb begin
    div_shifted = {div_rem_q, div_msb};
    div_next    = (div_shifted >= 5'd6) ? ((div_quot_q << 1) | 32'd1)
                                        : (div_quot_q << 1);
    sel_eff     = (selected_q < job_count_q) ? selected_q : 2'd0;
  end

  // ---------------------------------------------------------------------
  // Menu / load FSM.
  // ---------------------------------------------------------------------
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state_q        <= ST_IDLE;
      job_count_q    <= 2'd0;
      selected_q     <= 2'd0;
      error_q        <= 1'b0;
      for (int s = 0; s < 3; s = s + 1) begin
        slot_name_q[s]    <= 88'd0;
        slot_cluster_q[s] <= 32'd0;
        slot_size_q[s]    <= 32'd0;
      end
      div_dividend_q <= 32'd0;
      div_quot_q     <= 32'd0;
      div_rem_q      <= 4'd0;
      div_cnt_q      <= 6'd0;
      msg_req        <= 1'b0;
      msg_kind_q     <= MSG_MENU;
      msg_arg_q      <= 8'd0;
      scan_begin_o   <= 1'b0;
      load_start_o   <= 1'b0;
      load_cluster_o <= 32'd0;
      load_size_o    <= 32'd0;
      load_word_count_o <= 32'd0;
    end else begin
      scan_begin_o <= 1'b0;
      load_start_o <= 1'b0;
      msg_req      <= 1'b0;

      case (state_q)
        ST_IDLE: begin
          if (start_i) begin
            job_count_q <= 2'd0;
            selected_q  <= 2'd0;
            error_q     <= 1'b0;
            for (int s = 0; s < 3; s = s + 1) begin
              slot_name_q[s]    <= 88'd0;
              slot_cluster_q[s] <= 32'd0;
              slot_size_q[s]    <= 32'd0;
            end
            scan_begin_o <= 1'b1;
            state_q      <= ST_SCAN;
          end
        end

        ST_SCAN: begin
          if (entry_valid_i && is_job(entry_name_i) &&
              (entry_size_i != 32'd0) && (job_count_q < 2'd3)) begin
            slot_name_q[job_count_q]    <= entry_name_i;
            slot_cluster_q[job_count_q] <= entry_cluster_i;
            slot_size_q[job_count_q]    <= entry_size_i;
            job_count_q <= job_count_q + 2'd1;
          end

          if (scan_error_i) begin
            error_q   <= 1'b1;
            msg_req   <= 1'b1;
            msg_kind_q <= MSG_ERROR;
            msg_arg_q  <= 8'd0;
            state_q   <= ST_ERROR;
          end else if (scan_done_i) begin
            msg_req    <= 1'b1;
            msg_kind_q <= MSG_MENU;
            msg_arg_q  <= 8'h30 + {6'd0, job_count_q};
            state_q    <= ST_MENU;
          end
        end

        ST_MENU: begin
          if (key_special_valid_i) begin
            if ((key_special_i == KEY_F1) && (job_count_q >= 2'd1)) begin
              selected_q <= 2'd0;
              msg_req    <= 1'b1;
              msg_kind_q <= MSG_SEL;
              msg_arg_q  <= 8'h31;
            end else if ((key_special_i == KEY_F2) && (job_count_q >= 2'd2)) begin
              selected_q <= 2'd1;
              msg_req    <= 1'b1;
              msg_kind_q <= MSG_SEL;
              msg_arg_q  <= 8'h32;
            end else if ((key_special_i == KEY_F3) && (job_count_q >= 2'd3)) begin
              selected_q <= 2'd2;
              msg_req    <= 1'b1;
              msg_kind_q <= MSG_SEL;
              msg_arg_q  <= 8'h33;
            end else if ((key_special_i == KEY_ENTER) && (job_count_q != 2'd0)) begin
              selected_q     <= sel_eff;
              div_dividend_q <= slot_size_q[sel_eff] + 32'd5;
              div_quot_q     <= 32'd0;
              div_rem_q      <= 4'd0;
              div_cnt_q      <= 6'd0;
              state_q        <= ST_DIV;
            end
          end else if (key_char_valid_i &&
                       ((key_char_i == 8'h52) || (key_char_i == 8'h72))) begin
            job_count_q <= 2'd0;
            selected_q  <= 2'd0;
            for (int s = 0; s < 3; s = s + 1) begin
              slot_name_q[s]    <= 88'd0;
              slot_cluster_q[s] <= 32'd0;
              slot_size_q[s]    <= 32'd0;
            end
            scan_begin_o <= 1'b1;
            state_q      <= ST_SCAN;
          end
        end

        // 32-cycle restoring divide by six: word_count = (size + 5) / 6.
        ST_DIV: begin
          div_dividend_q <= div_dividend_q << 1;
          div_quot_q     <= div_next;
          div_rem_q      <= (div_shifted >= 5'd6)
                            ? ((div_shifted - 5'd6) & 4'hF)
                            : (div_shifted & 4'hF);
          if (div_cnt_q == 6'd31) begin
            load_cluster_o    <= slot_cluster_q[sel_eff];
            load_size_o       <= slot_size_q[sel_eff];
            load_word_count_o <= div_next;
            load_start_o      <= 1'b1;
            msg_req           <= 1'b1;
            msg_kind_q        <= MSG_LOAD;
            msg_arg_q         <= 8'd0;
            state_q           <= ST_LOAD;
          end else begin
            div_cnt_q <= div_cnt_q + 6'd1;
          end
        end

        ST_LOAD: begin
          if (load_done_i) begin
            msg_req    <= 1'b1;
            msg_kind_q <= MSG_DONE;
            msg_arg_q  <= 8'd0;
            state_q    <= ST_DONE;
          end else if (load_error_i) begin
            error_q    <= 1'b1;
            msg_req    <= 1'b1;
            msg_kind_q <= MSG_ERROR;
            msg_arg_q  <= 8'd0;
            state_q    <= ST_ERROR;
          end
        end

        ST_DONE: begin
          if (key_char_valid_i &&
              ((key_char_i == 8'h52) || (key_char_i == 8'h72))) begin
            job_count_q <= 2'd0;
            selected_q  <= 2'd0;
            for (int s = 0; s < 3; s = s + 1) begin
              slot_name_q[s]    <= 88'd0;
              slot_cluster_q[s] <= 32'd0;
              slot_size_q[s]    <= 32'd0;
            end
            scan_begin_o <= 1'b1;
            state_q      <= ST_SCAN;
          end
        end

        ST_ERROR: begin
          if (key_char_valid_i &&
              ((key_char_i == 8'h52) || (key_char_i == 8'h72))) begin
            error_q     <= 1'b0;
            job_count_q <= 2'd0;
            selected_q  <= 2'd0;
            for (int s = 0; s < 3; s = s + 1) begin
              slot_name_q[s]    <= 88'd0;
              slot_cluster_q[s] <= 32'd0;
              slot_size_q[s]    <= 32'd0;
            end
            scan_begin_o <= 1'b1;
            state_q      <= ST_SCAN;
          end
        end

        default: state_q <= ST_IDLE;
      endcase
    end
  end

  // ---------------------------------------------------------------------
  // UART message queue and shifter.  Eight bytes, LSB first; arg sits at
  // byte 5.  The queue keeps the MENU/SEL/LOAD/DONE lines intact even when
  // the host sends keys faster than 8N1 can drain them.
  // ---------------------------------------------------------------------
  always_comb begin
    msg_push = msg_req && (msg_count_q < 3'(MSG_FIFO_DEPTH));
    msg_pop  = !tx_active_q && (msg_count_q != 3'd0);
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      tx_data_o    <= 8'd0;
      tx_valid_o   <= 1'b0;
      tx_shift_q   <= 64'd0;
      tx_idx_q     <= 3'd0;
      tx_active_q  <= 1'b0;
      tx_pending_q <= 1'b0;
      msg_wr_q     <= 2'd0;
      msg_rd_q     <= 2'd0;
      msg_count_q  <= 3'd0;
      for (int q = 0; q < MSG_FIFO_DEPTH; q = q + 1)
        msg_fifo_q[q] <= 64'd0;
    end else begin
      tx_valid_o <= 1'b0;

      // Enqueue a completed status line.
      if (msg_push) begin
        msg_fifo_q[msg_wr_q] <= encode_msg(msg_kind_q, msg_arg_q);
        msg_wr_q             <= msg_wr_q + 2'd1;
      end

      // Load the next line when the transmitter is idle.
      if (msg_pop) begin
        tx_shift_q   <= msg_fifo_q[msg_rd_q];
        msg_rd_q     <= msg_rd_q + 2'd1;
        tx_idx_q     <= 3'd0;
        tx_active_q  <= 1'b1;
        tx_pending_q <= 1'b0;
      end else if (tx_active_q) begin
        if (!tx_pending_q && tx_ready_i) begin
          // Present one byte.  The UART latches it on the next clock edge and
          // then drops tx_ready.
          tx_data_o    <= tx_shift_q[7:0];
          tx_valid_o   <= 1'b1;
          tx_pending_q <= 1'b1;
        end else if (tx_pending_q && !tx_ready_i) begin
          // The UART has accepted the byte; advance to the next one.
          tx_shift_q   <= {8'h00, tx_shift_q[63:8]};
          tx_pending_q <= 1'b0;
          if (tx_idx_q == 3'd7)
            tx_active_q <= 1'b0;
          tx_idx_q <= tx_idx_q + 3'd1;
        end
      end

      // Single count update so a simultaneous push/pop cannot cancel out.
      msg_count_q <= msg_count_q + (msg_push ? 3'd1 : 3'd0) -
                     (msg_pop ? 3'd1 : 3'd0);
    end
  end

endmodule

`endif  // BESM6_DUB_MENU_SV
