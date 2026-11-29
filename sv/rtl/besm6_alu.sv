// 52-bit combinational ALU with the project op codes.  Mantissa/exponent
// normalisation, rounding and multi-cycle multiplication are not included.
`ifndef BESM6_ALU_SV
`define BESM6_ALU_SV

module besm6_alu (
  input  logic [51:0]             a_i,
  input  logic [51:0]             b_i,
  input  logic                    carry_in_i,
  input  besm6_pkg::alu_op_t      op_i,
  output logic [51:0]             result_o,
  output logic                    carry_o,
  output logic                    zero_o,
  output logic                    negative_o,
  output logic                    unsupported_o
);
  import besm6_pkg::*;

  logic [51:0] b_effective;
  logic [51:0] a_effective;
  logic [52:0] add_result;

  always_comb begin
    a_effective = a_i;
    b_effective = b_i;
    case (op_i)
      ALU_SUB:    b_effective = ~b_i;
      ALU_REVSUB: begin
        a_effective = b_i;
        b_effective = ~a_i;
      end
      default: begin end
    endcase

    add_result = {1'b0, a_effective} + {1'b0, b_effective}
               + {52'b0, (op_i == ALU_SUB || op_i == ALU_REVSUB) ? 1'b1 : carry_in_i};

    unique case (op_i)
      ALU_PASS_A: result_o = a_i;
      ALU_PASS_B: result_o = b_i;
      ALU_ADD, ALU_SUB, ALU_REVSUB: result_o = add_result[51:0];
      ALU_AND:    result_o = a_i & b_i;
      ALU_OR:     result_o = a_i | b_i;
      ALU_XOR:    result_o = a_i ^ b_i;
      default:    result_o = '0;
    endcase

    carry_o = (op_i == ALU_ADD || op_i == ALU_SUB || op_i == ALU_REVSUB)
            ? add_result[52] : 1'b0;
    zero_o = ~|result_o;
    negative_o = result_o[51];
    unsupported_o = 1'b0;  // every enumerated op is defined
  end
endmodule

`endif  // BESM6_ALU_SV
