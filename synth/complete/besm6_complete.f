// Synthesizable source list for besm6_soc_complete_top.
//
// Paths are relative to the repository root; run tools from there.
// This is the RTL half of tests/test_besm6_soc_complete.py SOURCES: the
// testbench-only media memory model (sv/tb/besm6_media_mem_sim.sv) and
// sv/tb/tb_besm6_soc_complete.sv are deliberately excluded.
//
// besm6_fpu.sv is `include`d by besm6_pkg.sv (package, not a module) and
// besm6_extracode.sv is `include`d by besm6_core.sv; both files have include
// guards, so the include directory below must stay visible to the tool.
+incdir+sv/rtl

sv/rtl/besm6_pkg.sv
sv/rtl/besm6_decoder.sv
sv/rtl/besm6_alu.sv
sv/rtl/besm6_address_unit.sv
sv/rtl/besm6_memory_if.sv
sv/rtl/besm6_control.sv
sv/rtl/besm6_arch_regs.sv
sv/rtl/besm6_extracode.sv
sv/rtl/besm6_core.sv
sv/rtl/besm6_cpu_top.sv
sv/rtl/besm6_boot_rom.sv
sv/rtl/besm6_boot_copy.sv
sv/rtl/besm6_bus.sv
sv/rtl/besm6_mem_controller.sv
sv/rtl/besm6_irq_ctrl.sv
sv/rtl/besm6_supervisor.sv
sv/rtl/besm6_mmu.sv
sv/rtl/besm6_mmu_paged.sv
sv/rtl/besm6_math.sv
sv/rtl/besm6_print.sv
sv/rtl/besm6_media.sv
sv/rtl/besm6_rtc.sv
sv/rtl/besm6_xc_wrapper.sv
sv/rtl/besm6_periph_bridge.sv
sv/rtl/besm6_uart.sv
sv/rtl/besm6_timer.sv
sv/rtl/besm6_cpu_top_pipe.sv
sv/rtl/besm6_soc_complete_top.sv
