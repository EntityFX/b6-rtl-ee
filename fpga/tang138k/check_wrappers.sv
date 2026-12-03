// Static-check wrappers for the three Tang memory profiles.
//
// These wrappers have no board ports: they exist only so Icarus/Yosys can
// elaborate each parameterization without a board harness.  The synthesis
// source list (besm6_tang138k.f) does not include this file.
`ifndef BESM6_TANG138K_CHECK_WRAPPERS_SV
`define BESM6_TANG138K_CHECK_WRAPPERS_SV

module besm6_tang138k_32k_check;
  besm6_tang138k_top #(
    .MEM_PROFILE(0),
    .MEM_128K_BACKEND(1)
  ) dut ();
endmodule

module besm6_tang138k_64k_check;
  besm6_tang138k_top #(
    .MEM_PROFILE(1),
    .MEM_128K_BACKEND(1)
  ) dut ();
endmodule

module besm6_tang138k_128k_sram_check;
  besm6_tang138k_top #(
    .MEM_PROFILE(2),
    .MEM_128K_BACKEND(1)
  ) dut ();
endmodule

module besm6_tang138k_128k_ddr3_check;
  besm6_tang138k_top #(
    .MEM_PROFILE(2),
    .MEM_128K_BACKEND(0)
  ) dut ();
endmodule

`endif  // BESM6_TANG138K_CHECK_WRAPPERS_SV
