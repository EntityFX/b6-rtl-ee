// besm6_e64_finish_uc -- microcoded E64 *_finishPrint() finish/flush tail.
//
// Same interface and observable datapath state as besm6_e64_finish_ref.  The
// control is a 64-bit microprogram (archive/microcode/programs/e64_finish.micro)
// executed by the Phase 0 besm6_microsequencer; this module is the small
// adapter that maps micro-op fields to finish control signals and owns the
// hardwired datapath counters.
//
// Micro-op convention (Phase 1 pilot, see the .micro header):
//   * SERVICE n, r0, r0, r0 selects one adapter action (n = 1..16).
//   * Conditions ZERO/NZERO test a selected flag:
//       TEST_DIRTY      zero <=> !line_dirty
//       TEST_SKIP       zero <=> skip_lines == 0
//       TEST_SKIP_NEG   zero <=> skip_lines >= 0
//       TEST_FLDONE     zero <=> fl_idx >= fl_limit
//       TEST_LC         zero <=> line_count == 0
//       TEST_RESUME     zero <=> !finish_resume
//   * An emit is SERVICE EMIT_x followed by WAIT done.  The SERVICE loads the
//     one-entry output register; WAIT done waits for char_ready_i, so a
//     non-ready sink holds the character and eventually raises the
//     sequencer's WAIT_TIMEOUT fault instead of losing data.
//
// The ROM is an inferred read-only array initialised with $readmemh.  Change
// ROM_FILE / ROM_WORDS to use a different program image or a real ROM macro.
// The Phase 0 sequencer has a combinational ROM port, so one micro-op runs
// per clock and rom_data_i is valid in the same cycle as rom_addr_o.

`ifndef BESM6_E64_FINISH_UC_SV
`define BESM6_E64_FINISH_UC_SV

module besm6_e64_finish_uc #(
    parameter int unsigned WAIT_LIMIT = 64,
    // Used words in the assembled image (33) versus physical ROM depth,
    // rounded up to a power of two.  Unused words are HALT, so the generic
    // ROM mux has no undriven inputs.
    parameter int unsigned ROM_WORDS  = 33,
    parameter int unsigned ROM_DEPTH  = 64,
    parameter              ROM_FILE   = "archive/microcode/programs/e64_finish.hex",
    parameter logic [11:0] ENTRY_PC   = 12'd0
) (
    input  logic               clk,
    input  logic               rst,
    input  logic               clear_i,
    input  logic               start_i,

    input  logic               finish_resume_i,
    input  logic               line_dirty_i,
    input  logic [7:0]         line_limit_i,
    input  logic [7:0]         lbuf_byte_i,
    input  logic signed [31:0] skip_lines_i,
    input  logic [31:0]        line_count_i,
    input  logic [2:0]         skip_field_i,

    input  logic               char_ready_i,
    output logic [7:0]         char_o,
    output logic               char_valid_o,
    output logic [7:0]         fl_idx_o,

    output logic signed [31:0] skip_lines_o,
    output logic [31:0]        line_count_o,
    output logic               line_dirty_o,

    output logic               busy_o,
    output logic               done_o,
    output logic               finished_o,
    output logic               fault_o,
    output logic [3:0]         fault_code_o
);

    // Opcodes/conditions from archive/microcode/isa.md.
    localparam logic [3:0] OP_SERVICE = 4'd5;
    localparam logic [3:0] OP_HALT    = 4'd10;

    // Adapter service numbers; keep in sync with e64_finish.micro.
    localparam logic [6:0] SVC_TEST_DIRTY       = 7'd1;
    localparam logic [6:0] SVC_CLEAR_FL         = 7'd2;
    localparam logic [6:0] SVC_TEST_SKIP        = 7'd3;
    localparam logic [6:0] SVC_TEST_SKIP_NEG    = 7'd4;
    localparam logic [6:0] SVC_EMIT_FE          = 7'd5;
    localparam logic [6:0] SVC_EMIT_FD          = 7'd6;
    localparam logic [6:0] SVC_EMIT_LBUF        = 7'd7;
    localparam logic [6:0] SVC_SKIP_DEC         = 7'd8;
    localparam logic [6:0] SVC_SKIP_ZERO        = 7'd9;
    localparam logic [6:0] SVC_TEST_FLDONE      = 7'd10;
    localparam logic [6:0] SVC_FLUSH_END        = 7'd11;
    localparam logic [6:0] SVC_TEST_LC          = 7'd12;
    localparam logic [6:0] SVC_LC_CLR_SETSKIP   = 7'd13;
    localparam logic [6:0] SVC_TEST_RESUME      = 7'd14;
    localparam logic [6:0] SVC_SKIP_SET1        = 7'd15;
    localparam logic [6:0] SVC_FINISH           = 7'd16;

    // Test selectors (registered by the TEST_* services).
    localparam logic [2:0] T_DIRTY    = 3'd0;
    localparam logic [2:0] T_SKIP     = 3'd1;
    localparam logic [2:0] T_SKIP_NEG = 3'd2;
    localparam logic [2:0] T_FLDONE   = 3'd3;
    localparam logic [2:0] T_LC       = 3'd4;
    localparam logic [2:0] T_RESUME   = 3'd5;

    localparam logic [7:0] SEP_FE = 8'hFE;
    localparam logic [7:0] SEP_FD = 8'hFD;

    // Micro-ROM and sequencer.
    localparam logic [63:0] HALT_WORD = 64'hA000_0000_0000_0000;
    logic [63:0] rom [0:ROM_DEPTH-1];
    logic [11:0] rom_addr;
    logic [63:0] rom_data;
    logic        seq_busy;
    logic        seq_done;
    logic        seq_fault;
    logic [3:0]  seq_fault_code;
    logic [3:0]  op;
    logic [2:0]  cond;
    logic [11:0] next_pc;
    logic [3:0]  dst;
    logic [3:0]  src_a;
    logic [3:0]  src_b;
    logic [15:0] imm;
    logic [6:0]  service;
    logic [9:0]  flags;
    logic [11:0] pc;
    logic [63:0] insn;

    initial begin
        $readmemh(ROM_FILE, rom);
    end

    // Hardwired datapath state owned by this slice.
    logic signed [31:0] skip_q;
    logic [31:0]        line_count_q;
    logic [7:0]         fl_limit_q;
    logic [7:0]         fl_idx_q;
    logic               line_dirty_q;
    logic               resume_q;
    logic [2:0]         test_sel;
    logic               active_q;
    logic               finish_flag_q;

    // One-entry character output register.
    logic [7:0] out_char;
    logic       out_valid;
    wire        out_free = !out_valid || char_ready_i;

    logic test_zero;
    logic start_accept;
    logic is_service;
    logic is_emit;

    always_comb begin
        rom_data = HALT_WORD;
        if (rom_addr < 12'(ROM_DEPTH))
            rom_data = rom[rom_addr];
    end

    besm6_microsequencer #(
        .WAIT_LIMIT(WAIT_LIMIT)
    ) seq (
        .clk          (clk),
        .rst          (rst),
        .clear_i      (clear_i),
        .start_i      (start_i),
        .entry_i      (ENTRY_PC),
        .wait_limit_i (16'd0),
        .cond_zero_i  (test_zero),
        .cond_nzero_i (~test_zero),
        .cond_carry_i (1'b0),
        .cond_busy_i  (~char_ready_i),
        .cond_done_i  (char_ready_i),
        .cond_error_i (1'b0),
        .busy_o       (seq_busy),
        .done_o       (seq_done),
        .fault_o      (seq_fault),
        .fault_code_o (seq_fault_code),
        .rom_addr_o   (rom_addr),
        .rom_data_i   (rom_data),
        .op_o         (op),
        .cond_o       (cond),
        .next_o       (next_pc),
        .dst_o        (dst),
        .src_a_o      (src_a),
        .src_b_o      (src_b),
        .imm_o        (imm),
        .service_o    (service),
        .flags_o      (flags),
        .pc_o         (pc),
        .insn_o       (insn)
    );

    // Hardwired datapath state owned by this slice is declared above the
    // sequencer because the condition multiplexer feeds the sequencer inputs.

    assign start_accept = start_i && !seq_busy;
    assign is_service   = (op == OP_SERVICE);
    assign is_emit      = is_service &&
                          ((service == SVC_EMIT_FE) ||
                           (service == SVC_EMIT_FD) ||
                           (service == SVC_EMIT_LBUF));

    always_comb begin
        case (test_sel)
            T_DIRTY:    test_zero = (line_dirty_q == 1'b0);
            T_SKIP:     test_zero = (skip_q == 32'sd0);
            T_SKIP_NEG: test_zero = (skip_q >= 32'sd0);
            T_FLDONE:   test_zero = (fl_idx_q >= fl_limit_q);
            T_LC:       test_zero = (line_count_q == 32'd0);
            T_RESUME:   test_zero = ~resume_q;
            default:    test_zero = 1'b1;
        endcase
    end

    assign char_o       = out_char;
    assign char_valid_o = out_valid;
    assign fl_idx_o     = fl_idx_q;
    assign skip_lines_o = skip_q;
    assign line_count_o = line_count_q;
    assign line_dirty_o = line_dirty_q;
    assign busy_o       = seq_busy;
    assign done_o       = seq_done;
    assign finished_o   = seq_done && finish_flag_q;
    assign fault_o      = seq_fault;
    assign fault_code_o = seq_fault_code;

    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            skip_q       <= 32'sd0;
            line_count_q <= 32'd0;
            fl_limit_q   <= 8'd0;
            fl_idx_q     <= 8'd0;
            line_dirty_q <= 1'b0;
            resume_q     <= 1'b0;
            test_sel     <= T_DIRTY;
            active_q     <= 1'b0;
            finish_flag_q<= 1'b0;
            out_char     <= 8'd0;
            out_valid    <= 1'b0;
        end else if (clear_i) begin
            active_q     <= 1'b0;
            finish_flag_q<= 1'b0;
            out_valid    <= 1'b0;
        end else if (start_accept) begin
            skip_q       <= (skip_field_i != 3'd0)
                            ? ($signed({29'd0, skip_field_i}) + 32'sd1)
                            : skip_lines_i;
            line_count_q <= line_count_i;
            line_dirty_q <= line_dirty_i;
            resume_q     <= finish_resume_i;
            fl_limit_q   <= line_limit_i;
            fl_idx_q     <= 8'd0;
            test_sel     <= T_DIRTY;
            active_q     <= 1'b1;
            finish_flag_q<= 1'b0;
            out_char     <= 8'd0;
            out_valid    <= 1'b0;
        end else if (active_q) begin
            // Execute the current micro-op.  SERVICE and HALT are the only
            // opcodes that mutate adapter state; WAIT/BRANCH just steer the
            // sequencer and keep the output register stable.
            if (is_emit && out_free) begin
                case (service)
                    SVC_EMIT_FE:   out_char <= SEP_FE;
                    SVC_EMIT_FD:   out_char <= SEP_FD;
                    default: begin
                        out_char  <= lbuf_byte_i;
                        fl_idx_q  <= fl_idx_q + 8'd1;
                    end
                endcase
                out_valid <= 1'b1;
            end else if (out_valid && char_ready_i) begin
                out_valid <= 1'b0;
            end

            if (is_service) begin
                case (service)
                    SVC_TEST_DIRTY:     test_sel <= T_DIRTY;
                    SVC_CLEAR_FL:       fl_idx_q <= 8'd0;
                    SVC_TEST_SKIP:      test_sel <= T_SKIP;
                    SVC_TEST_SKIP_NEG:  test_sel <= T_SKIP_NEG;
                    SVC_SKIP_DEC:       skip_q <= skip_q - 32'sd1;
                    SVC_SKIP_ZERO:      skip_q <= 32'sd0;
                    SVC_TEST_FLDONE:    test_sel <= T_FLDONE;
                    SVC_FLUSH_END: begin
                        skip_q       <= 32'sd1;
                        line_dirty_q <= 1'b0;
                        if (fl_limit_q != 8'd0)
                            line_count_q <= line_count_q + 32'd1;
                    end
                    SVC_TEST_LC:        test_sel <= T_LC;
                    SVC_LC_CLR_SETSKIP: begin
                        line_count_q <= 32'd0;
                        skip_q       <= resume_q ? 32'sd1 : 32'sd0;
                    end
                    SVC_TEST_RESUME:    test_sel <= T_RESUME;
                    SVC_SKIP_SET1:      skip_q <= 32'sd1;
                    SVC_FINISH:         finish_flag_q <= 1'b1;
                    default:            ;  // EMIT_* handled above
                endcase
            end

            // The sequencer leaves RUN on HALT/fault; drop the local active
            // flag on the same edge so a later start can capture context.
            if (seq_fault)
                out_valid <= 1'b0;
            if (seq_done || seq_fault)
                active_q <= 1'b0;
        end
    end

endmodule

`endif
