// besm6_tmds_encoder -- DVI/HDMI TMDS 8b/10b encoder.
//
// This is an independent implementation of the two-stage coding flow in
// DVI 1.0 section 3.3.3 (Figure 3-5).  It is not a copy of the Sipeed
// cam_dvi or the Gowin DVI TX IP.  The vendor-generated DVI_TX_Top is
// encrypted and cannot be synthesized by Yosys/nextpnr; this module is
// the portable replacement for the encoder half of that block.
//
// TMDS bit order: tmds_o[0] is the first bit presented to the 10:1
// serializer (OSER10 D0), matching the Sipeed reference PHY.  The control
// code values below are the DVI codewords in that bit order:
//   ctrl 00 -> 1101010100 (tmds_o[9:0])
//   ctrl 01 -> 0010101011
//   ctrl 10 -> 0101010100
//   ctrl 11 -> 1010101011
//
// de_i=0 selects a control symbol and resets the running disparity, as
// required for the control period.  de_i=1 encodes data_i and updates the
// signed disparity accumulator.  The output is registered on clk_i.
`ifndef BESM6_TMDS_ENCODER_SV
`define BESM6_TMDS_ENCODER_SV

module besm6_tmds_encoder (
  input  logic        clk_i,
  input  logic        rst_i,
  input  logic        de_i,
  input  logic [1:0]  ctrl_i,
  input  logic [7:0]  data_i,
  output logic [9:0]  tmds_o
);

  // Count the number of ones in an 8-bit value.  The result is at most 8,
  // so a 5-bit signed type (below) holds it without sign surprises.
  function automatic logic [3:0] count_ones(input logic [7:0] value);
    integer i;
    begin
      count_ones = 4'd0;
      for (i = 0; i < 8; i = i + 1) begin
        count_ones = count_ones + {3'd0, value[i]};
      end
    end
  endfunction

  logic signed [4:0] disp_q;   // running disparity, reset in control periods
  logic signed [4:0] n1_d;     // N1(D)
  logic signed [4:0] n1_m;     // N1(q_m[7:0])
  logic signed [4:0] n0_m;     // N0(q_m[7:0])
  logic        [8:0] q_m;      // first coding stage
  logic              qm_flip;  // select XNOR (1) or XOR (0) chain
  logic        [9:0] q_out;    // second coding stage / registered output source

  // -----------------------------------------------------------------------
  // First stage: transition-minimised 9-bit q_m.
  // -----------------------------------------------------------------------
  always_comb begin
    n1_d    = count_ones(data_i);
    qm_flip = (n1_d > 5'sd4) || ((n1_d == 5'sd4) && (data_i[0] == 1'b0));

    q_m[0] = data_i[0];
    for (int i = 0; i < 7; i++) begin
      q_m[i + 1] = qm_flip ? ~(q_m[i] ^ data_i[i + 1])
                           :  (q_m[i] ^ data_i[i + 1]);
    end
    q_m[8] = ~qm_flip;

    n1_m = count_ones(q_m[7:0]);
    n0_m = 5'sd8 - n1_m;
  end

  // -----------------------------------------------------------------------
  // Second stage: DC balance and control symbols.
  // -----------------------------------------------------------------------
  always_comb begin
    if (!de_i) begin
      case (ctrl_i)
        2'b00:   q_out = 10'b1101010100;
        2'b01:   q_out = 10'b0010101011;
        2'b10:   q_out = 10'b0101010100;
        default: q_out = 10'b1010101011;
      endcase
    end else if ((disp_q == 5'sd0) || (n1_m == n0_m)) begin
      q_out[9]   = ~q_m[8];
      q_out[8]   =  q_m[8];
      q_out[7:0] =  q_m[8] ? q_m[7:0] : ~q_m[7:0];
    end else if (((disp_q > 5'sd0) && (n1_m > n0_m)) ||
                 ((disp_q < 5'sd0) && (n0_m > n1_m))) begin
      q_out[9]   = 1'b1;
      q_out[8]   = q_m[8];
      q_out[7:0] = ~q_m[7:0];
    end else begin
      q_out[9]   = 1'b0;
      q_out[8]   = q_m[8];
      q_out[7:0] = q_m[7:0];
    end
  end

  // -----------------------------------------------------------------------
  // Registered output and disparity update.
  // -----------------------------------------------------------------------
  always_ff @(posedge clk_i or posedge rst_i) begin
    if (rst_i) begin
      disp_q <= 5'sd0;
      // A legal control-00 symbol is a safe idle output.
      tmds_o <= 10'b1101010100;
    end else begin
      tmds_o <= q_out;

      if (!de_i) begin
        disp_q <= 5'sd0;
      end else if ((disp_q == 5'sd0) || (n1_m == n0_m)) begin
        if (q_m[8]) begin
          disp_q <= disp_q + (n1_m - n0_m);
        end else begin
          disp_q <= disp_q + (n0_m - n1_m);
        end
      end else if (((disp_q > 5'sd0) && (n1_m > n0_m)) ||
                   ((disp_q < 5'sd0) && (n0_m > n1_m))) begin
        if (q_m[8]) begin
          disp_q <= disp_q + (n0_m - n1_m) + 5'sd2;
        end else begin
          disp_q <= disp_q + (n0_m - n1_m);
        end
      end else begin
        if (!q_m[8]) begin
          disp_q <= disp_q + (n1_m - n0_m) - 5'sd2;
        end else begin
          disp_q <= disp_q + (n1_m - n0_m);
        end
      end
    end
  end

endmodule

`endif  // BESM6_TMDS_ENCODER_SV
