// Self-checking equivalence TB for the retimed FPU unit.
//
// For every architectural FPU opcode (0..19 plus the default FPU_NONE) this
// drives a deterministic Cartesian set of accumulator/operand/R/imm/prev_y
// values through besm6_fpu_unit and compares the unit result against the
// package-level combinational oracle `fpu_exec`.  The same values include
// zero, all-ones, saturation, maximum exponent, negative mantissas and the
// 2^39 exact-divisor / zero-divisor / tiny-divisor cases.
//
// It also checks the handshake contract:
//   * result_valid_o holds (and the result is stable) until ack_i;
//   * clear_i aborts a busy DIV without publishing a partial result;
//   * the unit accepts a new operation after an ack/clear.
//
// Final line: "FPU_UNIT_TB PASS ops=<n> checks=<n>" or a FAIL line.
`timescale 1ns/1ps

module besm6_fpu_unit_tb;
    import besm6_pkg::*;
    import besm6_fpu_pkg::*;

    logic        clk = 1'b0;
    logic        rst = 1'b1;
    logic        clear_i = 1'b0;
    logic        issue_valid = 1'b0;
    logic        issue_ready;
    logic [4:0]  op = FPU_NONE;
    logic [47:0] acc = 48'd0;
    logic [47:0] val = 48'd0;
    logic [47:0] prev_y = 48'd0;
    logic [5:0]  r = 6'd0;
    logic [14:0] imm = 15'd0;
    logic        ack = 1'b0;
    logic        result_valid;
    logic        busy;
    logic [96:0] result;

    int errors = 0;
    int checks = 0;

    // Result-valid latency in clocks from the issue edge.  lat_max[op] tracks
    // the worst case seen, so a regression of the pipelined fast/slow paths
    // (DIV > 43, PACK/UNPACK > 7, COUNT/ANX > 1, other fast > 2, MUL > 3)
    // fails the TB.
    // DIV runs one non-restoring step per clock (DIV_STEPS_PER_CYCLE=1):
    // two initialization cycles + DIV_ITERATIONS=40 grouped steps + the
    // finalize edge = 43 clocks.
    // Fast ops are a three-stage registered path (operands, prologue, norm).
    // MUL adds one stage (magnitudes, partial products, prologue, norm), so
    // its result-valid latency is one clock longer than the other fast ops.
    int lat = 0;
    int lat_max [0:19];
    int lat_last [0:19];

    function automatic int expected_lat(input logic [4:0] o);
        case (o)
            FPU_PACK, FPU_UNPACK: expected_lat = 7;
            FPU_COUNT, FPU_ANX:   expected_lat = 1;
            FPU_DIV:              expected_lat = -1;  // 1..43 (early stop)
            FPU_MUL:              expected_lat = 3;
            default:              expected_lat = 2;
        endcase
    endfunction

    logic [47:0] ra, rv, rp;
    logic [5:0]  rr;
    logic [14:0] ri;

    always #5 clk = ~clk;

    besm6_fpu_unit u_dut (
        .clk(clk),
        .rst(rst),
        .clear_i(clear_i),
        .issue_valid_i(issue_valid),
        .issue_ready_o(issue_ready),
        .op_i(op),
        .acc_i(acc),
        .val_i(val),
        .prev_y_i(prev_y),
        .r_i(r),
        .imm_i(imm),
        .ack_i(ack),
        .result_valid_o(result_valid),
        .busy_o(busy),
        .result_o(result)
    );

    task automatic tick();
        @(posedge clk);
        #1;
    endtask

    task automatic do_reset();
        rst = 1'b1;
        repeat (3) tick();
        rst = 1'b0;
        #1;
    endtask

    task automatic fail(input string what);
        $display("FPU_UNIT_TB FAIL: %0s", what);
        errors = errors + 1;
    endtask

    task automatic wait_ready();
        int guard;
        guard = 0;
        while (!issue_ready && (guard < 200)) begin
            tick();
            guard = guard + 1;
        end
        if (!issue_ready)
            fail("unit never became ready");
    endtask

    task automatic run_one(
        input logic [4:0]  op_in,
        input logic [47:0] acc_in,
        input logic [47:0] val_in,
        input logic [47:0] py_in,
        input logic [5:0]  r_in,
        input logic [14:0] imm_in
    );
        logic [96:0] expected;
        int guard;
        logic [96:0] held;

        expected = fpu_exec(op_in, acc_in, val_in, r_in, py_in, imm_in);
        wait_ready();
        @(negedge clk);
        op        = op_in;
        acc       = acc_in;
        val       = val_in;
        prev_y    = py_in;
        r         = r_in;
        imm       = imm_in;
        issue_valid = 1'b1;
        @(posedge clk);
        #1;
        issue_valid = 1'b0;

        guard = 0;
        while (!result_valid && (guard < 200)) begin
            @(posedge clk);
            #1;
            guard = guard + 1;
        end
        lat = guard;
        if (op_in < 5'd20) begin
            lat_last[op_in] = lat;
            if (lat > lat_max[op_in])
                lat_max[op_in] = lat;
            if (op_in == FPU_DIV) begin
                if ((lat < 1) || (lat > 43))
                    fail($sformatf("DIV latency %0d outside 1..43", lat));
            end else if (lat != expected_lat(op_in)) begin
                fail($sformatf("op=%0d latency=%0d expected=%0d",
                               op_in, lat, expected_lat(op_in)));
            end
        end

        if (!result_valid) begin
            fail($sformatf("no result op=%0d", op_in));
        end else begin
            checks = checks + 1;
            if (result !== expected) begin
                $display("FPU_UNIT_TB mismatch op=%0d acc=%012h val=%012h r=%02h imm=%04h py=%012h",
                         op_in, acc_in, val_in, r_in, imm_in, py_in);
                $display("  expected=%025h got=%025h", expected, result);
                errors = errors + 1;
            end

            // The result must stay stable while the consumer has not acked.
            held = result;
            repeat (2) tick();
            if (!result_valid || (result !== held))
                fail($sformatf("result not held op=%0d", op_in));
        end

        ack = 1'b1;
        tick();
        ack = 1'b0;
    endtask

    task automatic test_clear_aborts_busy();
        int guard;
        wait_ready();
        @(negedge clk);
        op = FPU_DIV;
        acc = 48'h0123456789AB;
        val = 48'h3F0000000002;
        prev_y = 48'd0;
        r = 6'd0;
        imm = 15'd0;
        issue_valid = 1'b1;
        @(posedge clk);
        #1;
        issue_valid = 1'b0;

        guard = 0;
        while (!busy && (guard < 20)) begin
            tick();
            guard = guard + 1;
        end
        if (!busy)
            fail("DIV did not enter busy");
        repeat (5) tick();
        clear_i = 1'b1;
        tick();
        clear_i = 1'b0;
        #1;
        if (result_valid)
            fail("clear_i published a partial result");
        if (busy)
            fail("clear_i did not abort busy");
        checks = checks + 1;
    endtask

    // Deterministic vector sets.
    logic [47:0] acc_vec [0:3];
    logic [47:0] val_vec [0:3];
    logic [47:0] py_vec  [0:1];
    logic [5:0]  r_vec   [0:2];
    logic [14:0] imm_vec [0:1];

    initial begin
        acc_vec[0] = 48'h000000000000;
        acc_vec[1] = 48'h0123456789AB;
        acc_vec[2] = 48'hFFFFFFFFFFFF;
        acc_vec[3] = 48'h800000000001;

        val_vec[0] = 48'h000000000000;
        val_vec[1] = 48'h3F0000000002;
        val_vec[2] = 48'h7FFFFFFFFFFF;
        val_vec[3] = 48'h7E8000000000;  // 2^39 exact divisor

        py_vec[0] = 48'h000000000000;
        py_vec[1] = 48'h0FEDCBA98765;

        r_vec[0] = 6'd0;
        r_vec[1] = R_NORM_DISABLE | R_ROUND_DISABLE;
        r_vec[2] = R_LOG | R_OVF_DISABLE;

        imm_vec[0] = 15'd0;
        imm_vec[1] = 15'd5;

        for (int o = 0; o < 20; o = o + 1) begin
            lat_max[o]  = 0;
            lat_last[o] = 0;
        end

        do_reset();
        checks = 0;

        // Full cross product for every architectural opcode, plus the default.
        for (int o = 0; o < 20; o = o + 1) begin
            for (int ai = 0; ai < 4; ai = ai + 1) begin
                for (int vi = 0; vi < 4; vi = vi + 1) begin
                    for (int ri = 0; ri < 3; ri = ri + 1) begin
                        for (int pi = 0; pi < 2; pi = pi + 1) begin
                            for (int ii = 0; ii < 2; ii = ii + 1) begin
                                run_one(o[4:0], acc_vec[ai], val_vec[vi],
                                        py_vec[pi], r_vec[ri],
                                        imm_vec[ii]);
                            end
                        end
                    end
                end
            end
        end
        // Deterministic random sweep.  Every architectural opcode is covered
        // again with fresh operands, with extra weight on the cases that most
        // stress the split fast path: both zero operands, exponent extremes,
        // negative mantissas, rounding-remainder ties, saturation words and
        // the 2^39 exact-divisor / tiny-divisor patterns.
        begin : rand_sweep
            for (int o = 0; o < 20; o = o + 1) begin
                for (int k = 0; k < 1000; k = k + 1) begin
                    ra = {$urandom, $urandom};
                    rv = {$urandom, $urandom};
                    rp = {$urandom, $urandom};
                    rr = $urandom;
                    ri = $urandom;
                    case (k % 12)
                        0: ra[47:41] = 7'h00;
                        1: ra[47:41] = 7'h7F;
                        2: rv[47:41] = 7'h00;
                        3: rv[47:41] = 7'h7F;
                        4: ra[40:0] = 41'd0;
                        5: rv[40:0] = 41'd0;
                        6: ra[40:0] = {1'b1, 40'd0};
                        7: rv[40:0] = {1'b1, 40'd0};
                        8: begin
                            ra[47:41] = 7'h3F;
                            rv[47:41] = 7'h3F;
                        end
                        9: begin
                            ra = 48'hFEFFFFFFFFFF;  // SAT
                        end
                        10: begin
                            rv = 48'h7E8000000000;  // 2^39 exact divisor
                        end
                        11: begin
                            rv = 48'h7E0000000001;  // tiny divisor
                        end
                        default: ;
                    endcase
                    run_one(o[4:0], ra, rv, rp, rr, ri);
                end
            end
        end

        // Divider range-test boundaries.  The operands are chosen (equal
        // magnitudes, so the pre-scale keeps the original mantissa) to make
        // the first non-restoring step start at rem = +/-2^39 and
        // +/- (2^39 +/- 1), the exact edge of nr_div's
        // `rem + 2^39 - 1 < 2^40 - 1` range test.
        run_one(FPU_DIV, 48'h807FFFFFFFFF, 48'h807FFFFFFFFF, py_vec[1], 6'd0, 15'd0);
        run_one(FPU_DIV, 48'h808000000000, 48'h807FFFFFFFFF, py_vec[1], 6'd0, 15'd0);
        run_one(FPU_DIV, 48'h808000000001, 48'h808000000001, py_vec[1], 6'd0, 15'd0);
        run_one(FPU_DIV, 48'h818000000001, 48'h818000000001, py_vec[1], 6'd0, 15'd0);
        run_one(FPU_DIV, 48'h818000000000, 48'h818000000000, py_vec[1], 6'd0, 15'd0);
        run_one(FPU_DIV, 48'h817FFFFFFFFF, 48'h817FFFFFFFFF, py_vec[1], 6'd0, 15'd0);

        // Default / FPU_NONE branch.
        run_one(FPU_NONE, acc_vec[1], val_vec[1], py_vec[1], 6'd0, 15'd0);

        // Handshake corner: clear while a slow operation is in flight.
        test_clear_aborts_busy();

        // Recovery after clear: one fast op and one slow DIV.
        run_one(FPU_ADD, acc_vec[1], val_vec[1], py_vec[0], 6'd0, 15'd0);
        run_one(FPU_DIV, acc_vec[1], val_vec[1], py_vec[0], 6'd0, 15'd0);

        // Result-valid latency table (clocks from issue edge).
        $display("FPU_UNIT_TB LATENCY DIV=%0d PACK=%0d UNPACK=%0d COUNT=%0d ANX=%0d fast ADD=%0d MUL=%0d",
                 lat_max[FPU_DIV], lat_max[FPU_PACK], lat_max[FPU_UNPACK],
                 lat_max[FPU_COUNT], lat_max[FPU_ANX],
                 lat_max[FPU_ADD], lat_max[FPU_MUL]);

        if (errors == 0)
            $display("FPU_UNIT_TB PASS ops=21 checks=%0d", checks);
        else
            $display("FPU_UNIT_TB FAIL errors=%0d checks=%0d", errors, checks);
        $finish;
    end

endmodule
