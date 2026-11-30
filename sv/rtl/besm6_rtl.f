// Compile order for hand-written RTL.  No simulator/synthesizer is bundled.
//
// besm6_core.sv `include`s besm6_extracode.sv for backward compatibility with
// older component harnesses; listing it here is safe because the file has an
// include guard.
besm6_pkg.sv
besm6_decoder.sv
besm6_alu.sv
besm6_address_unit.sv
besm6_memory_if.sv
besm6_control.sv
besm6_arch_regs.sv
besm6_extracode.sv
besm6_core.sv
besm6_math.sv
besm6_print.sv
besm6_media.sv
besm6_xc_wrapper.sv
besm6_machine.sv
