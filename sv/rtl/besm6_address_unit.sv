// Architectural address unit: M0 is a constant zero, C is the M16 alias,
// ApplyC gates the deferred modifier, and the 15-bit sum wraps modulo 2^15.
`ifndef BESM6_ADDRESS_UNIT_SV
`define BESM6_ADDRESS_UNIT_SV

module besm6_address_unit (
  input  logic [14:0]        ea_field_i,
  input  logic [3:0]         reg_i,
  input  logic [14:0]        m1_i,  m2_i,  m3_i,  m4_i,
  input  logic [14:0]        m5_i,  m6_i,  m7_i,  m8_i,
  input  logic [14:0]        m9_i,  m10_i, m11_i, m12_i,
  input  logic [14:0]        m13_i, m14_i, m15_i,
  input  logic [14:0]        c_i,          // C / M16 alias
  input  logic               c_active_i,
  output logic [14:0]        effective_addr_o,
  output logic [14:0]        selected_m_o
);
  import besm6_pkg::*;

  logic [14:0] selected_m;
  logic [14:0] deferred;

  always_comb begin
    selected_m = 15'd0;
    case (reg_i)
      4'd0:  selected_m = 15'd0;
      4'd1:  selected_m = m1_i;
      4'd2:  selected_m = m2_i;
      4'd3:  selected_m = m3_i;
      4'd4:  selected_m = m4_i;
      4'd5:  selected_m = m5_i;
      4'd6:  selected_m = m6_i;
      4'd7:  selected_m = m7_i;
      4'd8:  selected_m = m8_i;
      4'd9:  selected_m = m9_i;
      4'd10: selected_m = m10_i;
      4'd11: selected_m = m11_i;
      4'd12: selected_m = m12_i;
      4'd13: selected_m = m13_i;
      4'd14: selected_m = m14_i;
      4'd15: selected_m = m15_i;
    endcase
    deferred = c_active_i ? c_i : 15'd0;
    effective_addr_o = ea_field_i + selected_m + deferred;
    selected_m_o = selected_m;
  end
endmodule

`endif  // BESM6_ADDRESS_UNIT_SV
