// Gowin CLKDIV2 blackbox for read_slang elaboration.
//
// sv-elab/read_slang requires every instantiated module to be defined at
// elaboration time.  The installed Gowin `cells_xtra_gw5a.v` is read with the
// Yosys Verilog frontend as a `-lib`, which renames module parameters to
// anonymous `$pub@...` names; that is fine for parameterless primitives but
// prevents named parameter overrides and is not visible to slang anyway.
//
// This file supplies the parameterless CLKDIV2 definition to read_slang.  It
// is used only when BESM6_GOWIN_CLKDIV2 is defined (see besm6_tang_clock.sv);
// afterwards the normal `read_verilog -lib +/gowin/cells_xtra_gw5a.v` load
// replaces it with the vendor blackbox of the same port shape.  Do not add
// parameters here: the instance must not materialise parameter overrides that
// the vendor `-lib` module does not keep.
`ifndef BESM6_GOWIN_CLKDIV_BLACKBOX_SV
`define BESM6_GOWIN_CLKDIV_BLACKBOX_SV

(* blackbox *)
module CLKDIV2 (
  input  wire HCLKIN,
  input  wire RESETN,
  output wire CLKOUT
);

endmodule

// Global clock buffer.  GW5AST-138C exposes exactly one placeable BUFG in the
// OSS chipdb; nextpnr normally creates one implicitly for the input clock, so
// the board recipe defines BESM6_GOWIN_BUFG and drives the divided SoC clock
// through this explicit cell with `--vopt disable_gp_clock_routing`.
(* blackbox *)
module BUFG (
  input  wire I,
  output wire O
);

endmodule

`endif  // BESM6_GOWIN_CLKDIV_BLACKBOX_SV
