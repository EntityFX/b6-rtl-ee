// besm6_e64_finish_ref -- standalone hardwired reference for the E64
// *_finishPrint() finish/flush tail.
//
// This module is an extraction of the state cluster around S_FINAL,
// S_FLUSH_SEP/S_FLUSH_CH/S_FLUSH_END, S_FINAL2, S_FINAL_NL and S_DONE in
// sv/rtl/besm6_print.sv (unchanged between 2269567 and 34e52e2).  It is a
// Phase 1 pilot: it is NOT instantiated in the SoC and it does not replace
// besm6_print.
//
// What is extracted (exact behaviour):
//   * S_FINAL: flush the pending line only when line_dirty is set; the
//     separator debt (skip_lines) is consumed before the line bytes.
//   * S_FLUSH_SEP: skip_lines > 0 emits 0xFE and decrements once per
//     character; skip_lines < 0 emits a single 0xFD and clears the debt.
//   * S_FLUSH_CH: emit lbuf[0 .. line_limit-1].
//   * S_FLUSH_END: skip_lines <= 1, line_count++ when the flushed line was
//     non-empty, clear the dirty flag.
//   * S_FINAL2: when line_count > 0 emit 0xFE and clear line_count;
//     skip_lines <= finish_resume ? 1 : 0.  When line_count == 0 nothing is
//     emitted and, unless finish_resume is set, skip_lines is PRESERVED
//     (this asymmetry is in besm6_print.sv and is reproduced here).
//   * S_FINAL_NL: one bubble cycle; S_DONE: finished_o + done_o pulse.
//
// What is intentionally outside this control slice (hardwired datapath,
// identical on both sides of the A/B):
//   * the 128-byte line buffer: the selected byte lbuf[fl_idx] is an input
//     and fl_idx is an output, so the read mux stays hardwired datapath,
//   * line_limit() (last non-space cell + 1, provided as an input),
//   * position/overprint and the surrounding *64 descriptor walk.
//
// skip_field_i models the S_FIN_SKIP side effect: when nonzero the pre-finish
// control has already charged skip_field+1 separator lines, so the debt is
// skip_field+1 instead of skip_lines_i.  In the reachable machine-stop path
// skip_field is zero; in the call path S_FIN_SKIP runs after the line flush,
// which is exactly the case where line_dirty is already clear here.  A dirty
// line with skip_field_i != 0 is the position == 0 leg, where S_FIN_SKIP runs
// before S_FINAL, so applying the debt at entry is exact.
//
// The character sink is modelled as a valid/ready port with a one-entry
// output register.  besm6_print has a registered char_we_o and no
// backpressure; this wrapper keeps the same one-character-per-cycle shape
// when ready is high and additionally stalls (bounded by WAIT_LIMIT) when the
// sink is not ready, so the microcoded side can be compared honestly.

`ifndef BESM6_E64_FINISH_REF_SV
`define BESM6_E64_FINISH_REF_SV

module besm6_e64_finish_ref #(
    parameter int unsigned WAIT_LIMIT = 64
) (
    input  logic               clk,
    input  logic               rst,
    input  logic               clear_i,
    input  logic               start_i,

    // Finish context, captured when start_i is accepted.
    input  logic               finish_resume_i,
    input  logic               line_dirty_i,
    input  logic [7:0]         line_limit_i,
    // Selected line-buffer byte lbuf[fl_idx]; the 128-byte buffer and its
    // read mux are hardwired datapath outside this control slice.
    input  logic [7:0]         lbuf_byte_i,
    input  logic signed [31:0] skip_lines_i,
    input  logic [31:0]        line_count_i,
    input  logic [2:0]         skip_field_i,

    // Character sink.
    input  logic               char_ready_i,
    output logic [7:0]         char_o,
    output logic               char_valid_o,
    output logic [7:0]         fl_idx_o,

    // Final datapath state (valid after done_o, and observable during the run).
    output logic signed [31:0] skip_lines_o,
    output logic [31:0]        line_count_o,
    output logic               line_dirty_o,

    output logic               busy_o,
    output logic               done_o,
    output logic               finished_o,
    output logic               fault_o,
    output logic [3:0]         fault_code_o
);

    localparam logic [4:0] ST_IDLE      = 5'd0;
    localparam logic [4:0] ST_FINAL     = 5'd1;
    localparam logic [4:0] ST_FLUSH_SEP = 5'd2;
    localparam logic [4:0] ST_FLUSH_CH  = 5'd3;
    localparam logic [4:0] ST_FLUSH_END = 5'd4;
    localparam logic [4:0] ST_FINAL2    = 5'd5;
    localparam logic [4:0] ST_FINAL_NL  = 5'd6;
    localparam logic [4:0] ST_DONE      = 5'd7;

    localparam logic [3:0] FAULT_NONE         = 4'd0;
    localparam logic [3:0] FAULT_WAIT_TIMEOUT = 4'd1;

    localparam logic [7:0]  SEP_FE   = 8'hFE;
    localparam logic [7:0]  SEP_FD   = 8'hFD;
    localparam logic [15:0] WAIT_CAP = 16'(WAIT_LIMIT);

    logic [4:0]         state;
    logic signed [31:0] skip_q;
    logic [31:0]        line_count_q;
    logic [7:0]         fl_limit_q;
    logic [7:0]         fl_idx_q;
    logic               line_dirty_q;
    logic               resume_q;

    logic [7:0]  out_char;
    logic        out_valid;
    logic [15:0] stall_count;

    wire out_free = !out_valid || char_ready_i;

    assign char_o       = out_char;
    assign char_valid_o = out_valid;
    assign fl_idx_o     = fl_idx_q;
    assign skip_lines_o = skip_q;
    assign line_count_o = line_count_q;
    assign line_dirty_o = line_dirty_q;
    assign busy_o       = (state != ST_IDLE);

    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            state        <= ST_IDLE;
            skip_q       <= 32'sd0;
            line_count_q <= 32'd0;
            fl_limit_q   <= 8'd0;
            fl_idx_q     <= 8'd0;
            line_dirty_q <= 1'b0;
            resume_q     <= 1'b0;
            out_char     <= 8'd0;
            out_valid    <= 1'b0;
            stall_count  <= 16'd0;
            done_o       <= 1'b0;
            finished_o   <= 1'b0;
            fault_o      <= 1'b0;
            fault_code_o <= FAULT_NONE;
        end else begin
            done_o  <= 1'b0;
            finished_o <= 1'b0;
            fault_o <= 1'b0;

            if (clear_i) begin
                state        <= ST_IDLE;
                out_valid    <= 1'b0;
                stall_count  <= 16'd0;
                fault_code_o <= FAULT_NONE;
            end else if (state == ST_IDLE) begin
                if (start_i) begin
                    skip_q       <= (skip_field_i != 3'd0)
                                    ? ($signed({29'd0, skip_field_i}) + 32'sd1)
                                    : skip_lines_i;
                    line_count_q <= line_count_i;
                    line_dirty_q <= line_dirty_i;
                    resume_q     <= finish_resume_i;
                    fl_limit_q   <= line_limit_i;
                    fl_idx_q     <= 8'd0;
                    out_valid    <= 1'b0;
                    stall_count  <= 16'd0;
                    fault_code_o <= FAULT_NONE;
                    state        <= ST_FINAL;
                end
            end else begin
                // A presented character is consumed on the next edge unless
                // the state loads a replacement in the same cycle.
                if (out_valid && char_ready_i)
                    out_valid <= 1'b0;

                case (state)
                    ST_FINAL: begin
                        if (line_dirty_q)
                            state <= ST_FLUSH_SEP;
                        else
                            state <= ST_FINAL2;
                    end

                    ST_FLUSH_SEP: begin
                        if (skip_q > 0) begin
                            if (out_free) begin
                                out_char    <= SEP_FE;
                                out_valid   <= 1'b1;
                                skip_q      <= skip_q - 32'sd1;
                                stall_count <= 16'd0;
                            end else if (stall_count + 16'd1 >= WAIT_CAP) begin
                                out_valid    <= 1'b0;
                                fault_o      <= 1'b1;
                                fault_code_o <= FAULT_WAIT_TIMEOUT;
                                state        <= ST_IDLE;
                            end else begin
                                stall_count <= stall_count + 16'd1;
                            end
                        end else if (skip_q < 0) begin
                            if (out_free) begin
                                out_char    <= SEP_FD;
                                out_valid   <= 1'b1;
                                skip_q      <= 32'sd0;
                                stall_count <= 16'd0;
                            end else if (stall_count + 16'd1 >= WAIT_CAP) begin
                                out_valid    <= 1'b0;
                                fault_o      <= 1'b1;
                                fault_code_o <= FAULT_WAIT_TIMEOUT;
                                state        <= ST_IDLE;
                            end else begin
                                stall_count <= stall_count + 16'd1;
                            end
                        end else begin
                            fl_idx_q    <= 8'd0;
                            stall_count <= 16'd0;
                            state       <= ST_FLUSH_CH;
                        end
                    end

                    ST_FLUSH_CH: begin
                        if (fl_idx_q < fl_limit_q) begin
                            if (out_free) begin
                                out_char    <= lbuf_byte_i;
                                out_valid   <= 1'b1;
                                fl_idx_q    <= fl_idx_q + 8'd1;
                                stall_count <= 16'd0;
                            end else if (stall_count + 16'd1 >= WAIT_CAP) begin
                                out_valid    <= 1'b0;
                                fault_o      <= 1'b1;
                                fault_code_o <= FAULT_WAIT_TIMEOUT;
                                state        <= ST_IDLE;
                            end else begin
                                stall_count <= stall_count + 16'd1;
                            end
                        end else begin
                            stall_count <= 16'd0;
                            state       <= ST_FLUSH_END;
                        end
                    end

                    ST_FLUSH_END: begin
                        skip_q       <= 32'sd1;
                        if (fl_limit_q != 8'd0)
                            line_count_q <= line_count_q + 32'd1;
                        line_dirty_q <= 1'b0;
                        stall_count  <= 16'd0;
                        state        <= ST_FINAL2;
                    end

                    ST_FINAL2: begin
                        if (line_count_q > 32'd0) begin
                            if (out_free) begin
                                out_char     <= SEP_FE;
                                out_valid    <= 1'b1;
                                line_count_q <= 32'd0;
                                skip_q       <= resume_q ? 32'sd1 : 32'sd0;
                                stall_count  <= 16'd0;
                                state        <= ST_FINAL_NL;
                            end else if (stall_count + 16'd1 >= WAIT_CAP) begin
                                out_valid    <= 1'b0;
                                fault_o      <= 1'b1;
                                fault_code_o <= FAULT_WAIT_TIMEOUT;
                                state        <= ST_IDLE;
                            end else begin
                                stall_count <= stall_count + 16'd1;
                            end
                        end else begin
                            if (resume_q)
                                skip_q <= 32'sd1;
                            stall_count <= 16'd0;
                            state       <= ST_DONE;
                        end
                    end

                    ST_FINAL_NL: begin
                        stall_count <= 16'd0;
                        state       <= ST_DONE;
                    end

                    ST_DONE: begin
                        if (!out_valid) begin
                            done_o     <= 1'b1;
                            finished_o <= 1'b1;
                            state      <= ST_IDLE;
                        end else if (!char_ready_i) begin
                            if (stall_count + 16'd1 >= WAIT_CAP) begin
                                out_valid    <= 1'b0;
                                fault_o      <= 1'b1;
                                fault_code_o <= FAULT_WAIT_TIMEOUT;
                                state        <= ST_IDLE;
                            end else begin
                                stall_count <= stall_count + 16'd1;
                            end
                        end else begin
                            stall_count <= 16'd0;
                        end
                    end

                    default: begin
                        state   <= ST_IDLE;
                        out_valid <= 1'b0;
                    end
                endcase
            end
        end
    end

endmodule

`endif
