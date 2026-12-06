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
// Retimed pipeline FPU unit (pipeline core only; golden core does not use it).
besm6_fpu_unit.sv
besm6_core.sv
// M4b2a: four-stage pipeline core and its SoC-facing wrapper.  Both files have
// include guards and besm6_cpu_top_pipe.sv includes besm6_core_pipe.sv, so the
// explicit listing is harmless.  The machine selects one core at compile time
// with BESM6_PIPE_CORE; the golden core remains the default.
besm6_core_pipe.sv
besm6_cpu_top_pipe.sv
besm6_math.sv
besm6_print.sv
besm6_media.sv
besm6_rtc.sv
besm6_xc_wrapper.sv
besm6_machine.sv
// Platform-agnostic text video/UI core (see docs/video-text.md).
besm6_video_pkg.sv
besm6_font8x16.sv
besm6_font5x10.sv
besm6_video_text.sv
