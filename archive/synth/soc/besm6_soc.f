// SoC-slice source list for elaboration/lint.
//
// Paths are relative to the repository root; run tools from there.
// This is the CPU + bus + memory controller + boot ROM + first SoC top.
// It deliberately excludes the hosted media/print/math services and the
// machine/wrapper: those are not yet part of the integrated SoC slice.
//
// besm6_fpu.sv is included through besm6_pkg.sv; the include directory below
// must stay visible to the tool.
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
sv/rtl/besm6_cpu_top.sv
sv/rtl/besm6_boot_rom.sv
sv/rtl/besm6_bus.sv
sv/rtl/besm6_mem_controller.sv
sv/rtl/besm6_soc_top.sv
