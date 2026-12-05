// Direct bit-exactness check: DSP-mapped multiplier vs me_multiply.
//
// Instantiated only with -DBESM6_GOWIN_DSP and a behavioral MULT12X12 model.
// Compares the full 128-bit {high, remainder} result of besm6_fpu_mul with
// besm6_fpu_pkg::me_multiply for the edge set plus 300k deterministic-random
// operand pairs (including zero, maximum magnitude and both sign bits).
`timescale 1ns/1ps
module besm6_fpu_mul_equiv_tb;
    import besm6_pkg::*;
    import besm6_fpu_pkg::*;

    logic [47:0]  acc, val;
    logic [127:0] got;
    logic [127:0] exp;
    int errors = 0;

    logic [47:0] av [0:7];
    logic [47:0] vv [0:7];

    besm6_fpu_mul u_dut(.acc(acc), .val(val), .p(got));

    task automatic chk(input logic [47:0] a, input logic [47:0] v);
        begin
            acc = a;
            val = v;
            #1;
            exp = me_multiply(me_man(a), me_man(v));
            if (got !== exp) begin
                errors = errors + 1;
                if (errors < 10)
                    $display("MUL_EQUIV_TB MISMATCH acc=%012h val=%012h exp=%032h got=%032h",
                             a, v, exp, got);
            end
        end
    endtask

    initial begin
        av[0] = 48'h000000000000;
        av[1] = 48'h7FFFFFFFFFFF;
        av[2] = 48'h800000000001;
        av[3] = 48'hFFFFFFFFFFFF;
        av[4] = 48'h010000000001;
        av[5] = 48'h7EFFFFFFFFFF;
        av[6] = 48'h3F8000000000;
        av[7] = 48'hBF8000000000;
        vv[0] = 48'h000000000000;
        vv[1] = 48'h7FFFFFFFFFFF;
        vv[2] = 48'h800000000001;
        vv[3] = 48'hFFFFFFFFFFFF;
        vv[4] = 48'h010000000001;
        vv[5] = 48'h7EFFFFFFFFFF;
        vv[6] = 48'h3F8000000000;
        vv[7] = 48'hBF8000000000;

        for (int ai = 0; ai < 8; ai = ai + 1)
            for (int vi = 0; vi < 8; vi = vi + 1)
                chk(av[ai], vv[vi]);

        for (int k = 0; k < 300000; k = k + 1) begin
            logic [47:0] a, v;
            a = {$urandom, $urandom};
            v = {$urandom, $urandom};
            case (k % 8)
                0: a[40:0] = 41'd0;
                1: v[40:0] = 41'd0;
                2: a[40:0] = {1'b1, 40'd0};
                3: v[40:0] = {1'b1, 40'd0};
                4: a[40:0] = 41'h1FFFFFFFFFF;
                5: v[40:0] = 41'h1FFFFFFFFFF;
                6: a[47:41] = 7'h7F;
                7: v[47:41] = 7'h7F;
                default: ;
            endcase
            chk(a, v);
        end

        if (errors == 0) $display("MUL_EQUIV_TB PASS");
        else            $display("MUL_EQUIV_TB FAIL errors=%0d", errors);
        $finish;
    end
endmodule
