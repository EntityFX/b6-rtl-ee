// besm6_e64_finish_ab_tb -- self-checking A/B testbench for the E64
// finish/flush control slice.
//
// The same directed and seeded-random vectors are applied to:
//   * besm6_e64_finish_ref -- extracted hardwired reference,
//   * besm6_e64_finish_uc  -- microsequencer + adapter + micro-ROM.
//
// An independent golden model in this file computes the expected character
// stream, final skip_lines and final line_count straight from the vector.
// Each case checks ref == golden, uc == golden, and therefore ref == uc.
// Latency is reported per case (ref cycles, uc cycles, exact delta); it is
// not forced to match because microcode control and the hardwired FSM have
// different micro-op granularity.  Functional mismatches are always fatal.
//
// Sink contract: char_o is stable while char_valid_o is high and transfers
// when char_valid_o && char_ready_i.  A dead sink exercises the bounded
// WAIT_TIMEOUT path on both sides.

`timescale 1ns/1ps

module besm6_e64_finish_ab_tb;

    localparam int ROM_WORDS = 33;
    localparam int WAIT_LIMIT = 64;

    logic clk = 1'b0;
    logic rst = 1'b1;
    logic clear_i = 1'b0;
    logic start_i = 1'b0;

    logic               finish_resume_i = 1'b0;
    logic               line_dirty_i    = 1'b0;
    logic [7:0]         line_limit_i    = 8'd0;
    logic [1023:0]      lbuf_flat_i     = {1024{1'b0}};
    logic signed [31:0] skip_lines_i    = 32'sd0;
    logic [31:0]        line_count_i    = 32'd0;
    logic [2:0]         skip_field_i    = 3'd0;

    logic char_ready = 1'b1;

    logic [7:0]  ref_char;
    logic        ref_valid;
    logic [7:0]  ref_flidx;
    logic signed [31:0] ref_skip;
    logic [31:0] ref_lc;
    logic        ref_dirty;
    logic        ref_busy, ref_done, ref_finished, ref_fault;
    logic [3:0]  ref_fault_code;

    logic [7:0]  uc_char;
    logic        uc_valid;
    logic [7:0]  uc_flidx;
    logic signed [31:0] uc_skip;
    logic [31:0] uc_lc;
    logic        uc_dirty;
    logic        uc_busy, uc_done, uc_finished, uc_fault;
    logic [3:0]  uc_fault_code;

    // Hardwired line-buffer read mux, shared datapath outside both DUTs.
    wire [7:0] ref_lbuf_byte = lbuf_flat_i[{ref_flidx[6:0], 3'b000} +: 8];
    wire [7:0] uc_lbuf_byte  = lbuf_flat_i[{uc_flidx[6:0], 3'b000} +: 8];

    always #5 clk = ~clk;

    besm6_e64_finish_ref #(
        .WAIT_LIMIT(WAIT_LIMIT)
    ) ref_dut (
        .clk            (clk),
        .rst            (rst),
        .clear_i        (clear_i),
        .start_i        (start_i),
        .finish_resume_i(finish_resume_i),
        .line_dirty_i   (line_dirty_i),
        .line_limit_i   (line_limit_i),
        .lbuf_byte_i    (ref_lbuf_byte),
        .skip_lines_i   (skip_lines_i),
        .line_count_i   (line_count_i),
        .skip_field_i   (skip_field_i),
        .char_ready_i   (char_ready),
        .char_o         (ref_char),
        .char_valid_o   (ref_valid),
        .fl_idx_o       (ref_flidx),
        .skip_lines_o   (ref_skip),
        .line_count_o   (ref_lc),
        .line_dirty_o   (ref_dirty),
        .busy_o         (ref_busy),
        .done_o         (ref_done),
        .finished_o     (ref_finished),
        .fault_o        (ref_fault),
        .fault_code_o   (ref_fault_code)
    );

    besm6_e64_finish_uc #(
        .WAIT_LIMIT(WAIT_LIMIT),
        .ROM_WORDS (ROM_WORDS),
        .ROM_DEPTH (ROM_WORDS),
        .ROM_FILE  ("archive/microcode/programs/e64_finish.hex"),
        .ENTRY_PC  (12'd0)
    ) uc_dut (
        .clk            (clk),
        .rst            (rst),
        .clear_i        (clear_i),
        .start_i        (start_i),
        .finish_resume_i(finish_resume_i),
        .line_dirty_i   (line_dirty_i),
        .line_limit_i   (line_limit_i),
        .lbuf_byte_i    (uc_lbuf_byte),
        .skip_lines_i   (skip_lines_i),
        .line_count_i   (line_count_i),
        .skip_field_i   (skip_field_i),
        .char_ready_i   (char_ready),
        .char_o         (uc_char),
        .char_valid_o   (uc_valid),
        .fl_idx_o       (uc_flidx),
        .skip_lines_o   (uc_skip),
        .line_count_o   (uc_lc),
        .line_dirty_o   (uc_dirty),
        .busy_o         (uc_busy),
        .done_o         (uc_done),
        .finished_o     (uc_finished),
        .fault_o        (uc_fault),
        .fault_code_o   (uc_fault_code)
    );

    // ── character capture ────────────────────────────────────────────────
    logic [7:0] ref_chars [0:1023];
    logic [7:0] uc_chars  [0:1023];
    logic [7:0] gold_chars[0:1023];
    integer ref_n, uc_n, gold_n;
    integer errors;

    always @(posedge clk) begin
        if (!rst) begin
            if (ref_valid && char_ready) begin
                ref_chars[ref_n] = ref_char;
                ref_n = ref_n + 1;
            end
            if (uc_valid && char_ready) begin
                uc_chars[uc_n] = uc_char;
                uc_n = uc_n + 1;
            end
        end
    end

    // ── case state / vector generation ───────────────────────────────────
    logic               case_active = 1'b0;
    integer             case_dirty;
    integer             case_resume;
    integer             case_skip;
    integer             case_lc;
    integer             case_skipf;
    integer             case_lim;
    integer             ready_mode;
    integer             ready_cycle;
    logic [31:0]        rng;
    logic [31:0]        rng_ready;

    logic signed [31:0] gold_skip;
    logic [31:0]        gold_lc;

    function automatic logic [31:0] lfsr_step(input logic [31:0] s);
        lfsr_step = {s[30:0], s[31] ^ s[21] ^ s[1] ^ s[0]};
    endfunction

    // Ready generator: 0 = always ready, 1 = periodic stall, 2 = pseudo-
    // random stalls, 3 = never ready (timeout vector).
    always @(negedge clk) begin
        if (!case_active) begin
            char_ready <= 1'b1;
            ready_cycle <= 0;
            rng_ready   <= 32'hC0FF_EE01;
        end else begin
            ready_cycle <= ready_cycle + 1;
            rng_ready   <= lfsr_step(rng_ready);
            case (ready_mode)
                0: char_ready <= 1'b1;
                1: char_ready <= ((ready_cycle % 4) != 0);
                2: char_ready <= (rng_ready[2:0] != 3'b000);
                default: char_ready <= 1'b0;
            endcase
        end
    end

    task automatic clear_line;
        integer i;
        begin
            for (i = 0; i < 128; i = i + 1)
                lbuf_flat_i[i*8 +: 8] = 8'h0F;
            case_lim = 0;
        end
    endtask

    task automatic put_line_byte(input integer idx, input logic [7:0] b);
        begin
            lbuf_flat_i[idx*8 +: 8] = b;
            if (b != 8'h0F && (idx + 1) > case_lim)
                case_lim = idx + 1;
        end
    endtask

    task automatic golden_build;
        integer i;
        logic signed [31:0] s;
        logic [31:0] lc;
        logic [7:0] lim;
        begin
            gold_n = 0;
            s  = (case_skipf != 0) ? (case_skipf + 1) : case_skip;
            lc = case_lc;
            lim = case_lim[7:0];

            if (case_dirty != 0) begin
                while (s > 0) begin
                    gold_chars[gold_n] = 8'hFE;
                    gold_n = gold_n + 1;
                    s = s - 1;
                end
                if (s < 0) begin
                    gold_chars[gold_n] = 8'hFD;
                    gold_n = gold_n + 1;
                    s = 0;
                end
                for (i = 0; i < lim; i = i + 1) begin
                    gold_chars[gold_n] = lbuf_flat_i[i*8 +: 8];
                    gold_n = gold_n + 1;
                end
                s  = 1;
                if (lim != 0)
                    lc = lc + 1;
            end

            if (lc > 0) begin
                gold_chars[gold_n] = 8'hFE;
                gold_n = gold_n + 1;
                lc = 0;
                s  = (case_resume != 0) ? 1 : 0;
            end else if (case_resume != 0) begin
                s = 1;
            end

            gold_skip = s;
            gold_lc   = lc;
        end
    endtask

    task automatic fail_case(input [255:0] name, input [511:0] why);
        begin
            errors = errors + 1;
            $display("FAIL %0s: %0s", name, why);
        end
    endtask

    // Drive one vector, run until both sides finish (or fault), compare.
    task automatic run_case(input [255:0] name, input integer expect_timeout);
        integer guard;
        integer rd, ud, rf, uf;
        integer rfin, ufin;
        integer ref_cyc, uc_cyc;
        integer err0;
        integer i;
        begin
            @(negedge clk);
            ref_n = 0;
            uc_n  = 0;
            case_active = 1'b1;
            finish_resume_i = case_resume[0];
            line_dirty_i    = case_dirty[0];
            line_limit_i    = case_lim[7:0];
            skip_lines_i    = case_skip;
            line_count_i    = case_lc;
            skip_field_i    = case_skipf[2:0];
            start_i = 1'b1;

            @(negedge clk);
            start_i = 1'b0;

            rd = 0; ud = 0; rf = 0; uf = 0;
            rfin = 0; ufin = 0;
            ref_cyc = 0; uc_cyc = 0;
            guard = 0;
            while (((!rd && !rf) || (!ud && !uf)) && guard < 8000) begin
                @(negedge clk);
                if (ref_done)  rd = 1;
                if (uc_done)   ud = 1;
                if (ref_fault) rf = 1;
                if (uc_fault)  uf = 1;
                if (ref_finished) rfin = 1;
                if (uc_finished)  ufin = 1;
                if (ref_busy)  ref_cyc = ref_cyc + 1;
                if (uc_busy)   uc_cyc  = uc_cyc  + 1;
                guard = guard + 1;
            end
            @(negedge clk);
            case_active = 1'b0;
            err0 = errors;

            if (guard >= 8000) begin
                fail_case(name, "timeout waiting for done/fault");
            end else if (expect_timeout != 0) begin
                if (!rf || !uf) begin
                    fail_case(name, "expected WAIT_TIMEOUT fault on both sides");
                end else begin
                    $display("CASE %0s timeout ref_fault=1 uc_fault=1 ref_cyc=%0d uc_cyc=%0d delta=%0d PASS",
                             name, ref_cyc, uc_cyc, uc_cyc - ref_cyc);
                end
            end else begin
                if (!rd || !ud) begin
                    fail_case(name, "missing done on one side");
                end
                if (rf || uf) begin
                    $display("FAIL %0s: unexpected fault ref=%0d uc=%0d codes %0d/%0d",
                             name, rf, uf, ref_fault_code, uc_fault_code);
                    errors = errors + 1;
                end

                golden_build;

                if (ref_n != gold_n) begin
                    $display("FAIL %0s: ref char count %0d != gold %0d",
                             name, ref_n, gold_n);
                    errors = errors + 1;
                end
                if (uc_n != gold_n) begin
                    $display("FAIL %0s: uc char count %0d != gold %0d",
                             name, uc_n, gold_n);
                    errors = errors + 1;
                end
                for (i = 0; i < gold_n; i = i + 1) begin
                    if (i < ref_n && ref_chars[i] !== gold_chars[i]) begin
                        $display("FAIL %0s: ref char[%0d]=%02h != gold %02h",
                                 name, i, ref_chars[i], gold_chars[i]);
                        errors = errors + 1;
                    end
                    if (i < uc_n && uc_chars[i] !== gold_chars[i]) begin
                        $display("FAIL %0s: uc char[%0d]=%02h != gold %02h",
                                 name, i, uc_chars[i], gold_chars[i]);
                        errors = errors + 1;
                    end
                end

                if (ref_skip !== gold_skip || uc_skip !== gold_skip) begin
                    $display("FAIL %0s: skip ref=%0d uc=%0d gold=%0d",
                             name, ref_skip, uc_skip, gold_skip);
                    errors = errors + 1;
                end
                if (ref_lc !== gold_lc || uc_lc !== gold_lc) begin
                    $display("FAIL %0s: line_count ref=%0d uc=%0d gold=%0d",
                             name, ref_lc, uc_lc, gold_lc);
                    errors = errors + 1;
                end
                if (ref_dirty !== 1'b0 || uc_dirty !== 1'b0) begin
                    $display("FAIL %0s: line_dirty ref=%0d uc=%0d want 0",
                             name, ref_dirty, uc_dirty);
                    errors = errors + 1;
                end
                if (!rfin || !ufin) begin
                    $display("FAIL %0s: finished pulse missing ref=%0d uc=%0d",
                             name, rfin, ufin);
                    errors = errors + 1;
                end

                $display("CASE %0s chars=%0d skip=%0d lc=%0d ref_cyc=%0d uc_cyc=%0d delta=%0d %s",
                         name, gold_n, $signed(gold_skip), gold_lc,
                         ref_cyc, uc_cyc, uc_cyc - ref_cyc,
                         (errors == err0) ? "PASS" : "CHECK");
            end
        end
    endtask

    // ── test sequence ────────────────────────────────────────────────────
    integer k;
    integer i;
    integer lim;
    logic [31:0] v;

    initial begin
        errors = 0;
        ref_n = 0; uc_n = 0;
        rng = 32'h1234_5678;
        case_skip = 0; case_lc = 0; case_skipf = 0;
        case_dirty = 0; case_resume = 0; case_lim = 0;
        ready_mode = 0;

        rst = 1'b1;
        repeat (4) @(negedge clk);
        rst = 1'b0;
        repeat (2) @(negedge clk);

        // 1: pending non-empty line, machine-stop finish.
        clear_line;
        put_line_byte(0, 8'h2D);          // '-'
        put_line_byte(1, 8'h42);          // 'B'
        case_dirty = 1; case_resume = 0; case_skip = 0; case_lc = 0;
        case_skipf = 0; ready_mode = 0;
        run_case("pending_basic", 0);

        // 2: same line, E71 mid-run resume; skip_lines debt must be 1.
        case_resume = 1;
        run_case("pending_resume", 0);

        // 3: idle empty buffer, no dirty line, no count.
        clear_line;
        case_dirty = 0; case_skip = 0; case_lc = 0; case_resume = 0;
        case_skipf = 0; ready_mode = 0;
        run_case("idle_empty", 0);

        // 4: dirty but empty line: flush sets skip=1, line_count stays 0,
        //    so FINAL2 emits nothing and preserves the debt.
        clear_line;
        case_dirty = 1; case_skip = 0; case_lc = 0; case_resume = 0;
        case_skipf = 0;
        run_case("empty_dirty_line", 0);

        // 5/6: no dirty line, line_count>0: final newline, resume affects debt.
        clear_line;
        case_dirty = 0; case_lc = 1; case_skip = 0; case_resume = 0;
        run_case("count_only", 0);
        case_resume = 1;
        run_case("count_only_resume", 0);

        // 7: positive separator debt before the line bytes.
        clear_line;
        put_line_byte(0, 8'h41);          // 'A'
        put_line_byte(1, 8'h42);          // 'B'
        case_dirty = 1; case_skip = 2; case_lc = 0; case_resume = 0;
        case_skipf = 0;
        run_case("debt_positive", 0);

        // 8: negative debt emits one 0xFD.
        case_skip = -1;
        run_case("debt_negative", 0);

        // 9: S_FIN_SKIP charged skip_field+1 before the finish flush.
        case_skip = 0; case_skipf = 2;
        run_case("skip_field_pending", 0);

        // 10: skip_field with no dirty line is overwritten by FINAL2.
        clear_line;
        case_dirty = 0; case_lc = 1; case_skip = 0; case_skipf = 2;
        case_resume = 0;
        run_case("skip_field_overwritten", 0);

        // 11: no emit path preserves an existing debt (FINAL2 else branch).
        clear_line;
        case_dirty = 0; case_lc = 0; case_skip = 5; case_skipf = 0;
        case_resume = 0;
        run_case("debt_preserved", 0);

        // 12: debt + empty dirty line: debt consumed, flush sets 1, no FE.
        clear_line;
        case_dirty = 1; case_lc = 0; case_skip = 2; case_skipf = 0;
        case_resume = 0;
        run_case("debt_empty_line", 0);

        // 13: resume with debt but nothing to emit: debt becomes 1.
        clear_line;
        case_dirty = 0; case_lc = 0; case_skip = 2; case_resume = 1;
        case_skipf = 0;
        run_case("resume_overrides_debt", 0);

        // 14: backpressure on a longer line.
        clear_line;
        for (i = 0; i < 16; i = i + 1)
            put_line_byte(i, 8'h30 + i[7:0]);   // '0'..'?'
        case_dirty = 1; case_resume = 0; case_skip = 0; case_lc = 0;
        case_skipf = 0; ready_mode = 1;
        run_case("backpressure_periodic", 0);
        ready_mode = 2;
        run_case("backpressure_random", 0);

        // 15: dead sink: bounded WAIT_TIMEOUT on both implementations.
        clear_line;
        put_line_byte(0, 8'h58);          // 'X'
        case_dirty = 1; case_resume = 0; case_skip = 0; case_lc = 0;
        case_skipf = 0; ready_mode = 3;
        run_case("sink_timeout", 1);

        // ── seeded pseudo-random run ─────────────────────────────────────
        ready_mode = 0;
        for (k = 0; k < 30; k = k + 1) begin
            rng = lfsr_step(rng);
            v = rng;

            case_dirty  = v[0];
            case_resume = v[1];
            case_skip   = $signed({28'd0, v[5:3]}) - 32'sd3;  // -3..4
            case_lc     = v[7:6];                              // 0..3
            case_skipf  = (v[9:8] == 2'b00) ? 0 : v[9:8];      // 0..3
            ready_mode  = v[11:10] == 2'b00 ? 0 :
                          (v[11:10] == 2'b01 ? 1 : 2);

            clear_line;
            rng = lfsr_step(rng);
            lim = rng[3:0];                                    // 0..15
            for (i = 0; i < lim; i = i + 1) begin
                rng = lfsr_step(rng);
                put_line_byte(i, 8'h21 + (rng[7:0] % 8'd90));
            end

            $display("RANDOM case=%0d dirty=%0d resume=%0d skip=%0d lc=%0d skipf=%0d lim=%0d ready=%0d",
                     k, case_dirty, case_resume, case_skip, case_lc,
                     case_skipf, case_lim, ready_mode);
            run_case("random", 0);
        end

        if (errors == 0) begin
            $display("E64_FINISH_AB_TB PASS");
        end else begin
            $display("E64_FINISH_AB_TB FAIL errors=%0d", errors);
            $fatal(1, "E64_FINISH_AB_TB FAIL");
        end
        $finish;
    end

endmodule
