// Simulation-only behavioral model of the Gowin GW5A MULT12X12 primitive.
//
// synthesis reads the vendor cell library (cells_xtra_gw5a.v), so this file
// is only used by the DSP-branch equivalence test.  With every register
// parameter left at BYPASS (the defaults used by besm6_fpu_unit.sv) the
// primitive is a purely combinational unsigned 12x12 multiplier.
module MULT12X12 (
    output logic [23:0] DOUT,
    input  logic [11:0] A,
    input  logic [11:0] B,
    input  logic [1:0]  CLK,
    input  logic [1:0]  CE,
    input  logic [1:0]  RESET
);
    assign DOUT = A * B;
endmodule
