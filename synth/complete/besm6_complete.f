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

sv/rtl/common/besm6_pkg.sv
sv/rtl/cpu/besm6_decoder.sv
sv/rtl/cpu/besm6_alu.sv
sv/rtl/cpu/besm6_address_unit.sv
sv/rtl/cpu/besm6_memory_if.sv
sv/rtl/cpu/besm6_control.sv
sv/rtl/cpu/besm6_arch_regs.sv
sv/rtl/services/besm6_extracode.sv
sv/rtl/cpu/besm6_core.sv
sv/rtl/cpu/besm6_cpu_top.sv
sv/rtl/soc/besm6_boot_rom.sv
sv/rtl/soc/besm6_boot_copy.sv
sv/rtl/soc/besm6_bus.sv
sv/rtl/soc/besm6_mem_controller.sv
sv/rtl/soc/besm6_irq_ctrl.sv
sv/rtl/soc/besm6_supervisor.sv
sv/rtl/soc/besm6_mmu.sv
sv/rtl/soc/besm6_mmu_paged.sv
sv/rtl/services/besm6_math.sv
sv/rtl/services/besm6_print.sv
sv/rtl/services/besm6_media.sv
sv/rtl/soc/besm6_rtc.sv
sv/rtl/services/besm6_xc_wrapper.sv
sv/rtl/soc/besm6_periph_bridge.sv
sv/rtl/soc/besm6_uart.sv
sv/rtl/soc/besm6_timer.sv
sv/rtl/cpu/besm6_cpu_top_pipe.sv
sv/rtl/soc/besm6_soc_complete_top.sv
