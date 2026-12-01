// Directed FPU normalisation/zero-result regression.
module tb_besm6_fpu_norm;
  logic [96:0] result, expected_zero;
  logic [47:0] prev_y;
  logic [5:0] flags;
  integer i;
  initial begin
    prev_y = 48'hA5123456789A;
    expected_zero = {1'b0, 48'hA50000000000, 48'd0};
    for (i = 0; i < 64; i = i + 1) begin
      flags = i;
      result = besm6_fpu_pkg::fpu_norm(32'h00008000, 64'sd0,
                                       48'd0, 1'b0, flags, prev_y);
      if (result !== expected_zero) $fatal(1, "underflow flags=%h", flags);
      if (!flags[0]) begin
        result = besm6_fpu_pkg::fpu_norm(32'd64, 64'sd0,
                                         48'd0, 1'b0, flags, prev_y);
        if (result !== expected_zero) $fatal(1, "normalised zero flags=%h", flags);
      end
    end
    result = besm6_fpu_pkg::fpu_norm(32'd64, 64'sd0, 48'h00123456789A,
                                     1'b0, 6'h01, prev_y);
    if (result !== {1'b0, 48'h00123456789A, 48'h800000000000})
      $fatal(1, "normalisation disabled: %h", result);
    $display("FPU_NORM PASS");
    $finish;
  end
endmodule
