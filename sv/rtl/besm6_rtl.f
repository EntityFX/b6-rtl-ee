// CPU + services/machine simulation list. Paths are relative to sv/rtl;
// consumers must resolve them against that directory, regardless of their
// working dir. This is not an aggregate board filelist: video/platform/input
// board glue has its own filelists under fpga/ and synth/.
// No simulator/synthesizer is bundled.
//
// cpu/besm6_core.sv `include`s services/besm6_extracode.sv for backward
// compatibility with older component harnesses; listing it here is safe
// because the file has an include guard.
common/besm6_pkg.sv
cpu/besm6_decoder.sv
cpu/besm6_alu.sv
cpu/besm6_address_unit.sv
cpu/besm6_memory_if.sv
cpu/besm6_control.sv
cpu/besm6_arch_regs.sv
services/besm6_extracode.sv
// Retimed pipeline FPU unit (pipeline core only; golden core does not use it).
cpu/besm6_fpu_unit.sv
cpu/besm6_core.sv
// M4b2a: four-stage pipeline core and its SoC-facing wrapper.  Both files have
// include guards and besm6_cpu_top_pipe.sv includes besm6_core_pipe.sv, so the
// explicit listing is harmless.  The machine selects one core at compile time
// with BESM6_PIPE_CORE; the golden core remains the default.
cpu/besm6_core_pipe.sv
cpu/besm6_cpu_top_pipe.sv
// Real BESM-6 RP/RZ MMU (included by besm6_core_pipe.sv; listed for direct
// module harnesses and for the SoC integration filelist).
soc/besm6_mmu_rp.sv
services/besm6_math.sv
services/besm6_print.sv
services/besm6_media.sv
soc/besm6_rtc.sv
services/besm6_xc_wrapper.sv
../tb/system/besm6_machine.sv
// Platform-agnostic text video/UI core (see docs/video-text.md).
video/besm6_video_pkg.sv
video/besm6_font8x16.sv
video/besm6_font5x10.sv
video/besm6_video_text.sv
