// CPU-only source list for the besm6_core synthesis/lint baseline.
//
// Paths are relative to the repository root; run all tools from there.
// Included: package, decoder, ALU, address unit, architectural registers,
// control, extracode boundary, memory interface, core.
// Excluded: machine wrapper, xc_wrapper, math/print/media services, RAM.
//
// besm6_fpu.sv is intentionally not listed: besm6_pkg.sv `include`s it
// (CPU floating-point arithmetic).  The include directory below must be
// visible to the tool, or the include will not resolve.
+incdir+sv/rtl

sv/rtl/besm6_pkg.sv
sv/rtl/besm6_decoder.sv
sv/rtl/besm6_alu.sv
sv/rtl/besm6_address_unit.sv
sv/rtl/besm6_arch_regs.sv
sv/rtl/besm6_control.sv
sv/rtl/besm6_extracode.sv
sv/rtl/besm6_memory_if.sv
sv/rtl/besm6_core.sv
